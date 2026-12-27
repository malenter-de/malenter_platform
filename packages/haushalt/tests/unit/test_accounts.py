"""Unit tests for annual accounts answers, FiscalYear.accounts, freezing and baseline identity."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from haushalt.answers import (
    AmountRow,
    DocumentRow,
    HeldBackRow,
    ProblemError,
    PublishedRelease,
    UnitRow,
    get_budget,
    get_lens,
    get_plan,
    get_unit,
    list_budgets,
    list_documents,
)
from haushalt.freeze import freeze_release, load_contract_validator
from haushaltsrecht import SCHLESWIG_HOLSTEIN

pytestmark = pytest.mark.unit

# Exact SHA-256 digests of every frozen file produced from ``sample_release``
# before annual accounts were added (Requirement 7 byte-for-byte baseline).
_PRE_ACCOUNTS_FROZEN_SHA256: dict[str, str] = {
    "v1/budget.json": "a278915a62f4a7897015e08b149f3ea5696b3a09e7aead242942898c1bcffafd",
    "v1/budget/999990000000.json": "587c03c926cad9e8d01a9aff0e3f4bb0d69b531ab1a2e34257523fca70075dfc",
    "v1/budget/999990000000/documents.json": "7dc9626d510cff561a83042a32ef1a58bc9cd28f51e656d1012e3f3ee18098e5",
    "v1/budget/999990000000/plans/2025.json": "560be5332557a08cdb65315ef76d9da52e5f869d48424f8c4cafd5d756a43500",
    "v1/budget/999990000000/plans/2025/lenses/department.json": "ec4ab6c07b32ea73bfc51672c80018f83af7d54a314374578817f22695de484b",
    "v1/budget/999990000000/plans/2025/lenses/task.json": "77f35a0fbc4e24c3abaaf4903f257e1cd7adb31b5635f9c23e927743e09c8b6e",
    "v1/budget/999990000000/plans/2025/units/produktbudget-11110.json": "16ba24c0bacdb3a4123f8a96e07230eda34ad2a0f8758c410957dfdee3622555",
    "v1/budget/999990000000/plans/2026.json": "c101c46f0dedac7881f69936b780d013db1ed7d019fad6deb9df31045c6d65d4",
    "v1/budget/999990000000/plans/2026/lenses/department.json": "850631a7cb378e12cc4ec4627ca4c9cb4becd7196e053915552fe5c8918887af",
    "v1/budget/999990000000/plans/2026/lenses/task.json": "f78b7004e7865bfb765dbf8abd4a2363782c7d706e526e0d811079449aa81645",
    "v1/budget/999990000000/plans/2026/units/budgetgruppe-100.json": "6bfb29a8d8c01673c505a2e3c192d8d7fe2c92d7d8c6d5a78885a0d19ca27de3",
    "v1/budget/999990000000/plans/2026/units/budgetgruppe-500.json": "1724cf7bb4881549b0e7aa7902f6d4c4c95443a06ec6f587f2ff4a50d99261d4",
    "v1/budget/999990000000/plans/2026/units/finanz-55199.json": "59b95ddb659115e5fe702980048560a58c32dc22c54d2fc286d0d961aad0a869",
    "v1/budget/999990000000/plans/2026/units/produktbudget-11110.json": "b3606c0c9ec6f5f6ec5a1e500b462c301fd7871e351db6162e081ee960b85fb9",
    "v1/budget/999990000000/plans/2026/units/produktbudget-11120.json": "98cb47d2b8084538f742c5a7958e4bee054a9add50b8e2fd9be5dff1ad78e054",
    "v1/budget/999990000000/plans/2026/units/produktbudget-12101.json": "570fe75f6f76d6c38ea24bd56f135bad50b095000d4b4d4a5c0cd8f5b225fffb",
    "v1/budget/999990000000/plans/2026/units/produktbudget-55101.json": "4723e65f65e2c2c664b57c3fa23757a7e980c49a5f5100a5b125b81a2108f515",
    "v1/budget/999990000000/plans/2026/units/produktgruppe-111.json": "845ee8d974de841d6fe1398912e248315b7b656d441be7473e68e1e3651d3a5e",
    "v1/budget/999990000000/plans/2026/units/sonderbudget-900.json": "f6ae30b29bf60470e0ec7852020c4b57430dc4f8090d4d30ac459623461497dc",
}


def _encode(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def _accounts_amounts(
    ars: str,
    closing_year: int,
    sha: str,
    *,
    include_prev_in_result: bool = True,
    include_financial: bool = True,
) -> list[AmountRow]:
    """Build synthetic published annual accounts rows for ``closing_year``."""
    out: list[AmountRow] = []
    # Result statement (part 1): rows 1, 10, 11, 17, 18, 19, 20 (negative), 21, 22.
    if include_prev_in_result:
        res_cols = [
            (4, "result", closing_year - 1),
            (5, "plan", closing_year),
            (6, "result", closing_year),
            (8, "carryover", closing_year + 1),
        ]
    else:
        res_cols = [
            (4, "plan", closing_year),
            (5, "result", closing_year),
            (7, "carryover", closing_year + 1),
        ]

    # Row specs: (row_no, is_total, label, prev_val, plan_val, actual_val, carryover_val)
    result_rows: list[tuple[int, bool, str, int, int, int, int | None]] = [
        (1, False, "Steuern und ähnliche Abgaben", 950, 1100, 1050, None),
        (10, True, "Erträge", 950, 1100, 1050, None),
        (11, False, "Personalaufwendungen", 800, 900, 850, 15),
        (17, True, "Aufwendungen", 800, 900, 850, 15),
        (18, True, "Ergebnis der laufenden Verwaltungstätigkeit", 150, 200, 200, -15),
        (19, False, "Finanzerträge", 20, 30, 25, None),
        # Negative as printed in annual accounts PDF!
        (20, False, "Zinsen und sonstige Finanzaufwendungen", -50, -60, -45, 0),
        (21, True, "Finanzergebnis", -30, -30, -20, 0),
        (22, True, "Jahresergebnis", 120, 170, 180, -15),
    ]
    for pos, (row_no, is_total, label, prev_v, plan_v, act_v, carry_v) in enumerate(result_rows, 1):
        vals = (
            [prev_v, plan_v, act_v, carry_v] if include_prev_in_result else [plan_v, act_v, carry_v]
        )
        for (col_no, kind, fy), val in zip(res_cols, vals, strict=True):
            if val is None:
                continue
            out.append(
                AmountRow(
                    ars=ars,
                    plan_year=closing_year,
                    statement="result",
                    unit_slug="jahresabschluss",
                    part=1,
                    position=pos,
                    row_no=row_no,
                    item_no=None,
                    breakdown=None,
                    is_total=is_total,
                    account_groups=(),
                    label=label,
                    column_no=col_no,
                    kind=kind,
                    fiscal_year=fy,
                    amount_eur=val,
                    check_status="exact",
                    document_sha256=sha,
                    page=75,
                )
            )

    if not include_financial:
        return out

    fin_cols = [
        (4, "result", closing_year - 1),
        (5, "plan", closing_year),
        (6, "result", closing_year),
        (8, "carryover", closing_year + 1),
    ]
    fin_rows: list[tuple[int, bool, str, int, int, int, int | None]] = [
        (1, False, "Steuern und ähnliche Abgaben", 940, 1080, 1040, None),
        (9, True, "Einzahlungen aus lfd. Verwaltungstätigkeit", 940, 1080, 1040, None),
        (10, False, "Personalauszahlungen", 790, 880, 840, 0),
        (16, True, "Auszahlungen aus lfd. Verwaltungstätigkeit", 790, 880, 840, 0),
        (17, True, "Saldo aus lfd. Verwaltungstätigkeit", 150, 200, 200, 0),
        (18, False, "Investitionszuwendungen", 40, 50, 55, None),
        (26, True, "Einzahlungen aus Investitionstätigkeit", 40, 50, 55, None),
        (29, False, "Baumaßnahmen", 120, 150, 130, 20),
        (34, True, "Auszahlungen aus Investitionstätigkeit", 120, 150, 130, 20),
        (35, True, "Saldo aus Investitionstätigkeit", -80, -100, -75, -20),
        (36, True, "Finanzmittelüberschuss/-fehlbetrag", 70, 100, 125, -20),
        (37, False, "Aufnahme von Krediten für Investitionen", 100, 80, 60, None),
        # Negative as printed in annual accounts PDF!
        (40, False, "Tilgung von Krediten für Investitionen", -40, -50, -45, 0),
        (43, True, "Saldo aus Finanzierungstätigkeit", 60, 30, 15, 0),
    ]
    for pos, (row_no, is_total, label, prev_v, plan_v, act_v, carry_v) in enumerate(fin_rows, 1):
        for (col_no, kind, fy), val in zip(fin_cols, [prev_v, plan_v, act_v, carry_v], strict=True):
            if val is None:
                continue
            out.append(
                AmountRow(
                    ars=ars,
                    plan_year=closing_year,
                    statement="financial",
                    unit_slug="jahresabschluss",
                    part=1,
                    position=pos,
                    row_no=row_no,
                    item_no=None,
                    breakdown=None,
                    is_total=is_total,
                    account_groups=(),
                    label=label,
                    column_no=col_no,
                    kind=kind,
                    fiscal_year=fy,
                    amount_eur=val,
                    check_status="exact",
                    document_sha256=sha,
                    page=88,
                )
            )
    return out


def _release_with_accounts(sample_release: PublishedRelease) -> PublishedRelease:
    from haushalt.answers import AccountsCheckRow

    ars = sample_release.release.ars
    fetched = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
    sha_2024 = "d" * 64
    sha_2025 = "e" * 64
    plan_2026_sha = next(
        d.sha256
        for d in sample_release.documents
        if d.plan_year == 2026 and d.kind == "budget_plan"
    )
    doc_2024 = DocumentRow(
        plan_year=2024,
        kind="annual_accounts",
        title="Jahresabschluss 2024",
        official_url="https://example.invalid/ja-2024.pdf",
        sha256=sha_2024,
        pages=95,
        fetched_at=fetched,
        tables=2,
        held_back=0,
    )
    doc_2025 = DocumentRow(
        plan_year=2025,
        kind="annual_accounts",
        title="Jahresabschluss 2025",
        official_url="https://example.invalid/ja-2025.pdf",
        sha256=sha_2025,
        pages=90,
        fetched_at=fetched,
        tables=1,
        held_back=1,
        held_back_tables=(
            HeldBackRow(
                unit_slug="jahresabschluss",
                level="Jahresabschluss",
                key=None,
                unit_name="Jahresabschluss",
                statement="financial",
                part=1,
                reason="check failed",
            ),
        ),
    )
    extra_units = (
        UnitRow(
            plan_year=2024,
            slug="jahresabschluss",
            level="Jahresabschluss",
            key=None,
            code=None,
            name="Jahresabschluss",
            parent_slug=None,
        ),
        UnitRow(
            plan_year=2025,
            slug="jahresabschluss",
            level="Jahresabschluss",
            key=None,
            code=None,
            name="Jahresabschluss",
            parent_slug=None,
        ),
    )
    extra_amounts = (
        *_accounts_amounts(
            ars, 2024, sha_2024, include_prev_in_result=False, include_financial=True
        ),
        *_accounts_amounts(
            ars, 2025, sha_2025, include_prev_in_result=True, include_financial=False
        ),
    )
    checks = (
        AccountsCheckRow(
            fiscal_year=2025,
            check_kind="previous_year",
            other_year=2024,
            other_sha256=sha_2024,
            income_diff=0,
            expenses_diff=0,
            result_diff=0,
            unit="cents",
        ),
        AccountsCheckRow(
            fiscal_year=2024,
            check_kind="plan_comparison",
            other_year=2026,
            other_sha256=plan_2026_sha,
            income_diff=12,
            expenses_diff=-3,
            result_diff=15,
            unit="eur",
        ),
    )
    from haushalt.caveats import compute_caveat_checks
    from haushalt.income import compute_income_checks
    from haushalt.series import (
        compute_flow_checks,
        compute_investment_checks,
        compute_result_checks,
    )
    from haushalt.statement_checks import (
        compute_accounts_column_checks,
        compute_cash_checks,
    )
    from haushalt.supplements_api import compute_supplement_checks

    merged = replace(
        sample_release,
        documents=(*sample_release.documents, doc_2024, doc_2025),
        units=(*sample_release.units, *extra_units),
        amounts=(*sample_release.amounts, *extra_amounts),
        accounts_checks=checks,
    )
    return replace(
        merged,
        income_checks=compute_income_checks(merged),
        flow_checks=compute_flow_checks(merged),
        investment_checks=compute_investment_checks(merged),
        result_checks=compute_result_checks(merged),
        supplement_checks=compute_supplement_checks(merged),
        caveat_checks=compute_caveat_checks(merged),
        cash_checks=compute_cash_checks(merged),
        accounts_column_checks=compute_accounts_column_checks(merged),
    )


def test_budget_documents_and_plan_isolation_with_annual_accounts(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """Accounts appear in FiscalYear.accounts and listDocuments, while plans stay isolated."""
    ars = sample_release.release.ars
    combined = _release_with_accounts(sample_release)
    validator = load_contract_validator(haushalt_openapi_spec)

    # listBudgets lists plan years only, not accounts-only years (2024).
    budgets = list_budgets(combined)
    assert budgets["budgets"][0]["plan_years"] == [2026, 2025]
    validator.validate("listBudgets", "/v1/budget", budgets)

    # listDocuments lists both plans and annual accounts.
    docs = list_documents(combined, ars)
    kinds = {(d["plan_year"], d["kind"]) for d in docs["documents"]}
    assert (2024, "annual_accounts") in kinds
    assert (2025, "annual_accounts") in kinds
    assert (2025, "budget_plan") in kinds
    validator.validate("listDocuments", f"/v1/budget/{ars}/documents", docs)

    # Plan 2025 is completely unaffected by 2025 annual accounts sharing plan_year=2025.
    assert get_plan(combined, ars, 2025) == get_plan(sample_release, ars, 2025)
    assert get_lens(combined, ars, 2025, "task") == get_lens(sample_release, ars, 2025, "task")
    assert get_lens(combined, ars, 2025, "department") == get_lens(
        sample_release, ars, 2025, "department"
    )
    with pytest.raises(ProblemError) as exc_info:
        get_unit(combined, ars, 2025, "jahresabschluss")
    assert exc_info.value.status == 404

    # Budget.years: 2025 has NO plan actual column (best is plan 2025), yet status == "actual"
    # because 2025 annual accounts are released; financial is null because it was held back.
    budget = get_budget(combined, ars)
    validator.validate("getBudget", f"/v1/budget/{ars}", budget)
    by_year = {entry["fiscal_year"]: entry for entry in budget["years"]}

    assert by_year[2023]["accounts"] is None
    assert by_year[2026]["accounts"] is None

    y2024 = by_year[2024]
    assert y2024["status"] == "actual"
    assert y2024["accounts"]["sha256"] == "d" * 64
    assert y2024["accounts"]["totals"] == {
        "fiscal_year": 2024,
        "role": "actual",
        "figure_kind": "annual_accounts",
        "income": 1050,
        "expenses": 850,
        "result": 180,
    }
    assert y2024["accounts"]["updated_plan"] == {
        "fiscal_year": 2024,
        "role": "plan",
        "figure_kind": "planned",
        "income": 1100,
        "expenses": 900,
        "result": 170,
    }
    # Financial summary maps every statutory § 46 row (and normalises repayment -45 -> +45).
    assert y2024["accounts"]["financial"] == {
        "fiscal_year": 2024,
        "role": "actual",
        "figure_kind": "annual_accounts",
        "operating_in": 1040,
        "operating_out": 840,
        "operating": 200,
        "investing_in": 55,
        "investing_out": 130,
        "investing": -75,
        "balance": 125,
        "borrowing": 60,
        "repayment": 45,
    }

    y2025 = by_year[2025]
    assert y2025["status"] == "actual"
    assert y2025["best"]["role"] == "plan"
    assert y2025["accounts"]["sha256"] == "e" * 64
    assert y2025["accounts"]["financial"] is None


def test_get_accounts_aligns_columns_normalises_signs_and_404s_unknown_year(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """getAccounts handles 4-col/5-col alignment, sign normalisation, checks, and 404."""
    from haushalt.answers import get_accounts

    ars = sample_release.release.ars
    combined = _release_with_accounts(sample_release)
    validator = load_contract_validator(haushalt_openapi_spec)

    # 2024 has 4-col result (no 2023 prev) + 5-col financial (with 2023 prev).
    acc_2024 = get_accounts(combined, ars, 2024)
    validator.validate("getAccounts", f"/v1/budget/{ars}/accounts/2024", acc_2024)
    assert [(c["kind"], c["role"], c["fiscal_year"]) for c in acc_2024["columns"]] == [
        ("result", "actual", 2023),
        ("plan", "updated_plan", 2024),
        ("result", "actual", 2024),
        ("carryover", "carryover", 2025),
    ]
    # Result row 1 omits 2023 column -> aligned as None at index 0.
    r1 = next(k for k in acc_2024["result"] if k["row"] == 1)
    assert r1["amounts"] == [None, 1100, 1050, None]
    assert r1["items"] == []
    # Result row 20 was printed negative (-60, -45) -> normalised positive with sign=-1, feeds=21.
    r20 = next(k for k in acc_2024["result"] if k["row"] == 20)
    assert (r20["sign"], r20["feeds"], r20["amounts"], r20["items"]) == (
        -1,
        21,
        [None, 60, 45, 0],
        [],
    )
    # Financial row 40 was printed negative (-40, -50, -45) -> normalised positive with sign=-1, feeds=43.
    f40 = next(k for k in acc_2024["financial"] if k["row"] == 40)
    assert (f40["sign"], f40["feeds"], f40["amounts"], f40["items"]) == (
        -1,
        43,
        [40, 50, 45, 0],
        [],
    )
    assert acc_2024["checks"]["previous_year"] is None
    assert len(acc_2024["checks"]["plan_comparisons"]) == 1
    assert acc_2024["checks"]["plan_comparisons"][0]["plan_year"] == 2026

    # 2025 has financial held back -> financial == [], previous_year check present.
    acc_2025 = get_accounts(combined, ars, 2025)
    validator.validate("getAccounts", f"/v1/budget/{ars}/accounts/2025", acc_2025)
    assert acc_2025["financial"] == []
    assert acc_2025["checks"]["previous_year"]["prior_year"] == 2024
    assert acc_2025["checks"]["previous_year"]["matches"] is True

    # Unknown year raises 404 ProblemError.
    with pytest.raises(ProblemError) as exc_info:
        get_accounts(combined, ars, 2020)
    assert exc_info.value.status == 404
    assert exc_info.value.allowed == ("2025", "2024")


def test_freeze_release_writes_accounts_files_and_validates_all(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """freeze_release writes v1/budget/{ars}/accounts/{year}.json and validates every file."""
    ars = sample_release.release.ars
    combined = _release_with_accounts(sample_release)
    out_dir = tmp_path / "api"

    written = freeze_release(combined, out_dir, spec_path=haushalt_openapi_spec)
    rel_paths = {p.relative_to(out_dir).as_posix() for p in written}

    assert f"v1/budget/{ars}/accounts/2024.json" in rel_paths
    assert f"v1/budget/{ars}/accounts/2025.json" in rel_paths
    # jahresabschluss must never be frozen as a plan unit.
    assert not any("jahresabschluss" in rel for rel in rel_paths)
    # Total files = 20 plan/municipality + 1 topics + 1 series + 1 supplements + 1 caveats
    # + 1 schedules + 2 accounts + 5 income + 4 comparisons + 4 flow + 4 investments.
    assert len(written) == 44


def _without_corrections(value: Any) -> Any:
    """Strip additive keys added after the pre-accounts baseline."""
    if isinstance(value, dict):
        is_kind = "feeds" in value and "row" in value
        return {
            k: _without_corrections(v)
            for k, v in value.items()
            if k
            not in (
                "corrections",
                "is_whole_budget",
                "moved_to",
                "building_for",
                "block",
                "plain_de",
                "plain_en",
                "slug_de",
                "slug_en",
                "display_label",
                "label_truncated",
                "cash_effect",
                "cash_effect_code",
                "chart_source",
                "figure_kind",
                "parts_figure_kind",
                "unit_agreement_check",
                "item_kind",
                "account",
                "product",
                "source_line",
            )
            and not (is_kind and k == "total")
        }
    if isinstance(value, list):
        return [_without_corrections(v) for v in value]
    return value


def test_release_without_accounts_preserves_pre_accounts_baseline_byte_for_byte(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Requirement 7: without accounts, every frozen file except FiscalYear.accounts is byte-identical."""
    ars = sample_release.release.ars
    out_dir = tmp_path / "api"
    written = freeze_release(sample_release, out_dir, spec_path=haushalt_openapi_spec)

    rel_paths = {p.relative_to(out_dir).as_posix() for p in written}
    tax_overview_rel = f"v1/budget/{ars}/tax-overview.json"
    schedules_rel = f"v1/budget/{ars}/schedules.json"
    topics_rel = f"v1/budget/{ars}/topics.json"
    series_rel = f"v1/budget/{ars}/series.json"
    supplements_rel = f"v1/budget/{ars}/supplements.json"
    caveats_rel = f"v1/budget/{ars}/caveats.json"
    income_rels = {f"v1/budget/{ars}/income/{y}.json" for y in (2023, 2024, 2025, 2026, 2027)}
    series_year_rels = {
        f"v1/budget/{ars}/{kind}/{y}.json"
        for kind in ("comparisons", "flow", "investments")
        for y in (2023, 2024, 2025, 2026)
    }
    additive_rels = (
        {tax_overview_rel, schedules_rel, topics_rel, series_rel, supplements_rel, caveats_rel}
        | income_rels
        | series_year_rels
    )
    assert rel_paths == set(_PRE_ACCOUNTS_FROZEN_SHA256) | additive_rels

    budget_rel = f"v1/budget/{ars}.json"
    for path in written:
        rel = path.relative_to(out_dir).as_posix()
        if rel in additive_rels:
            continue
        raw = _encode(_without_corrections(json.loads(path.read_bytes())))
        if rel == budget_rel:
            parsed = json.loads(raw.decode("utf-8"))
            assert all("accounts" in y and y["accounts"] is None for y in parsed["years"])
            stripped = {
                **parsed,
                "years": [{k: v for k, v in y.items() if k != "accounts"} for y in parsed["years"]],
            }
            assert hashlib.sha256(_encode(stripped)).hexdigest() == _PRE_ACCOUNTS_FROZEN_SHA256[rel]
        else:
            assert hashlib.sha256(raw).hexdigest() == _PRE_ACCOUNTS_FROZEN_SHA256[rel], (
                f"Frozen file {rel} changed bytes"
            )


def test_freeze_from_db_rows_with_accounts_strips_padded_char64_and_matches_memory(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Loading accounts + checks via SQL (with padded CHAR(64)) matches in-memory freeze bytes."""
    combined = _release_with_accounts(sample_release)
    rel = combined.release

    class _FakeCursor:
        def __init__(self) -> None:
            self._rows: list[Any] = []
            self._one: Any = None

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _FakeCursor:
            q = " ".join(query.split())
            if "FROM published.release" in q:
                if "'bevoelkerung'" in q:
                    self._one = None
                else:
                    self._one = (
                        rel.release_id,
                        rel.dataset_id,
                        rel.label,
                        rel.released_at,
                        rel.licence,
                        f"{rel.ars} ",
                        rel.area_name,
                        rel.note,
                    )
            elif "FROM published.haushalt_document" in q:
                self._rows = [
                    (
                        d.plan_year,
                        d.kind,
                        d.title,
                        d.official_url,
                        f"{d.sha256} ",
                        d.pages,
                        d.fetched_at,
                        d.tables,
                        d.held_back,
                    )
                    for d in combined.documents
                ]
            elif "FROM published.haushalt_held_back" in q:
                self._rows = [
                    (
                        d.plan_year,
                        f"{d.sha256} ",
                        h.unit_slug,
                        h.level,
                        h.key,
                        h.unit_name,
                        h.statement,
                        h.part,
                        h.reason,
                        h.note_en,
                    )
                    for d in combined.documents
                    for h in d.held_back_tables
                ]
            elif "FROM published.haushalt_correction" in q:
                self._rows = []
            elif "FROM published.haushalt_unit" in q:
                self._rows = [
                    (
                        u.plan_year,
                        u.slug,
                        u.level,
                        u.key,
                        u.code,
                        u.name,
                        u.parent_slug,
                        u.is_whole_budget,
                        u.moved_to_year,
                        u.moved_to_key,
                        u.building_for_slug,
                    )
                    for u in combined.units
                ]
            elif "FROM published.haushalt_amount" in q:
                self._rows = [
                    (
                        f"{a.ars} ",
                        a.plan_year,
                        a.statement,
                        a.unit_slug,
                        a.part,
                        a.position,
                        a.row_no,
                        a.item_no,
                        a.breakdown,
                        a.is_total,
                        list(a.account_groups),
                        a.label,
                        a.column_no,
                        a.kind,
                        a.fiscal_year,
                        a.amount_eur,
                        a.check_status,
                        f"{a.document_sha256} ",
                        a.page,
                    )
                    for a in combined.amounts
                ]
            elif "FROM published.haushalt_accounts_check" in q:
                self._rows = [
                    (
                        c.fiscal_year,
                        c.check_kind,
                        c.other_year,
                        f"{c.other_sha256} ",
                        c.income_diff,
                        c.expenses_diff,
                        c.result_diff,
                        c.unit,
                    )
                    for c in combined.accounts_checks
                ]
            elif "FROM published.haushalt_tax_overview" in q:
                self._rows = []
            elif "FROM published.haushalt_income_check" in q:
                self._rows = [
                    (
                        f"{c.ars} ",
                        c.fiscal_year,
                        c.view_basis,
                        c.section,
                        c.slug_en,
                        c.status,
                        c.accounts_sum_eur,
                        c.printed_row_eur,
                        c.gap_eur,
                        c.unreported_count,
                    )
                    for c in combined.income_checks
                ]
            elif "FROM published.haushalt_flow_check" in q:
                self._rows = [
                    (
                        f"{c.ars} ",
                        c.fiscal_year,
                        c.view_basis,
                        c.source_kind,
                        c.source_plan_year,
                        c.column_role,
                        c.status,
                        c.root_income_eur,
                        c.income_sum_eur,
                        c.income_gap_eur,
                        c.income_tolerance_eur,
                        c.root_expenses_eur,
                        c.expenses_sum_eur,
                        c.expenses_gap_eur,
                        c.expenses_tolerance_eur,
                    )
                    for c in combined.flow_checks
                ]
            elif "FROM published.haushalt_investment_check" in q:
                self._rows = [
                    (
                        f"{c.ars} ",
                        c.fiscal_year,
                        c.view_basis,
                        c.source_kind,
                        c.source_plan_year,
                        c.column_role,
                        c.is_accounts_fallback,
                        c.status,
                        c.units_sum_eur,
                        c.root_total_eur,
                        c.undistributed_eur,
                        c.gap_eur,
                        c.unit_count,
                        list(c.whole_budget_diffs),
                    )
                    for c in combined.investment_checks
                ]
            elif "FROM published.haushalt_result_check" in q:
                self._rows = [
                    (
                        f"{c.ars} ",
                        c.fiscal_year,
                        c.view_basis,
                        c.source_plan_year,
                        c.column_role,
                        list(c.whole_budget_diffs),
                    )
                    for c in combined.result_checks
                ]
            elif "FROM published.haushalt_supplement_check" in q:
                self._rows = [
                    (
                        f"{c.ars} ",
                        c.plan_year,
                        c.supplement_count,
                        c.status,
                        c.result_overall_status,
                        c.financial_overall_status,
                        c.commitment_status,
                        c.changed_units_count,
                        c.derived_units_count,
                        c.changed_tables_count,
                        c.dropped_items_count,
                        c.tax_overview_changed_count,
                        c.tax_overview_unchanged_count,
                        list(c.tax_overview_verdicts),
                    )
                    for c in combined.supplement_checks
                ]
            elif "FROM published.haushalt_caveat_check" in q:
                self._rows = [
                    (
                        f"{c.ars} ",
                        f"{c.sha256} ",
                        c.doc_kind,
                        c.plan_year,
                        c.status,
                        c.total_corrections_count,
                        c.group_count,
                        c.root_result_affected_count,
                        c.root_result_short_changed_count,
                        c.root_financial_affected_count,
                        c.root_financial_short_changed_count,
                        c.unused_row_corrections_count,
                        c.held_back_result_count,
                        c.held_back_financial_count,
                        list(c.confirmed_complete_columns),
                    )
                    for c in combined.caveat_checks
                ]
            elif "FROM published.haushalt_lens_unit_check" in q:
                self._rows = [
                    (
                        f"{c.ars} ",
                        c.plan_year,
                        c.view,
                        c.status,
                        c.shared_unit_count,
                        c.financial_unit_count,
                    )
                    for c in combined.lens_unit_checks
                ]
            elif "FROM published.haushalt_cash_check" in q:
                self._rows = [
                    (
                        f"{c.sha256} ",
                        c.doc_kind,
                        c.plan_year,
                        c.status,
                        c.rolls_forward,
                        c.opening_unpopulated,
                        list(c.columns),
                        list(c.breaks),
                    )
                    for c in combined.cash_checks
                ]
            elif "FROM published.haushalt_accounts_column_check" in q:
                self._rows = [
                    (
                        c.fiscal_year,
                        c.column_no,
                        c.column_fiscal_year,
                        c.role,
                        c.cell_count,
                        c.nonzero_count,
                        c.filled,
                        c.reason,
                    )
                    for c in combined.accounts_column_checks
                ]
            elif "FROM published.haushalt_topic_release" in q:
                self._one = (len(combined.topics),) if combined.topics_released else None
            elif "FROM published.haushalt_topic" in q:
                self._rows = []
            elif "FROM published.haushalt_schedule_check" in q:
                self._rows = [
                    (
                        c.position,
                        c.schedule,
                        c.check_kind,
                        c.subject,
                        c.fiscal_year,
                        c.as_of_date,
                        c.status,
                        c.expected_amount,
                        c.observed_amount,
                        c.diff_amount,
                        c.tolerance,
                        c.unit,
                        c.source_kind,
                        c.source_plan_year,
                        c.source_supplement,
                        c.document_sha256,
                        c.page,
                        c.source_line,
                        c.other_schedule,
                        c.other_document_sha256,
                        c.other_page,
                        c.observed_basis,
                        c.expected_basis,
                        c.note,
                        c.note_en,
                    )
                    for c in combined.schedule_checks
                ]
            elif "FROM published.haushalt_schedule_row" in q:
                self._rows = [
                    (
                        r.position,
                        r.schedule,
                        r.source_kind,
                        r.source_plan_year,
                        r.source_supplement,
                        r.document_sha256,
                        r.row_order,
                        r.row_key,
                        r.printed_label,
                        r.section,
                        r.is_total,
                        r.page,
                        r.source_line,
                    )
                    for r in combined.schedule_rows
                ]
            elif "FROM published.haushalt_schedule_amount" in q:
                self._rows = [
                    (
                        a.position,
                        a.schedule,
                        a.row_key,
                        a.printed_label,
                        a.section,
                        a.is_total,
                        a.column_meaning,
                        a.basis,
                        a.basis_inferred,
                        a.fiscal_year,
                        a.as_of_date,
                        a.maturity_year,
                        a.maturity_open_ended,
                        a.amount,
                        a.unit,
                        a.precision_eur,
                        a.source_kind,
                        a.source_plan_year,
                        a.source_supplement,
                        a.document_sha256,
                        a.page,
                        a.source_line,
                        a.selected,
                        a.footnote,
                    )
                    for a in combined.schedule_amounts
                ]
            elif "FROM published.haushalt_schedule" in q:
                self._rows = [
                    (
                        t.position,
                        t.schedule,
                        t.legal_reference,
                        t.title,
                        t.source_kind,
                        t.source_plan_year,
                        t.source_supplement,
                        t.document_sha256,
                        list(t.pages),
                        list(t.source_lines),
                        t.unit_eur,
                        t.is_empty_notice,
                        t.empty_notice_text,
                        t.check_status,
                        t.check_notes,
                        dict(t.footnotes) if t.footnotes else None,
                    )
                    for t in combined.schedule_tables
                ]
            return self

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._rows

    class _FakeConn:
        def cursor(self) -> _FakeCursor:
            return _FakeCursor()

    mem_dir = tmp_path / "mem"
    db_dir = tmp_path / "db"
    mem_files = freeze_release(combined, mem_dir, spec_path=haushalt_openapi_spec)
    conn: Any = _FakeConn()
    db_files = freeze_release(
        conn,
        db_dir,
        release="latest",
        spec_path=haushalt_openapi_spec,
        profile=SCHLESWIG_HOLSTEIN,
    )

    mem_rel = sorted(p.relative_to(mem_dir).as_posix() for p in mem_files)
    db_rel = sorted(p.relative_to(db_dir).as_posix() for p in db_files)
    assert db_rel == mem_rel
    for rel_path in mem_rel:
        assert (db_dir / rel_path).read_bytes() == (mem_dir / rel_path).read_bytes()


def test_accounts_system_fixture_validates_instance_source_and_readings(tmp_path: Path) -> None:
    """The DB system test's synthetic instance, source state and readings pass loader validation."""
    import importlib.util

    from haushalt.instance import load_instance, load_source
    from haushalt.load import map_reading

    sys_test_path = Path(__file__).resolve().parents[1] / "system" / "test_accounts.py"
    spec = importlib.util.spec_from_file_location("_sys_test_accounts", sys_test_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    inst_dir, docs_meta = mod._setup_synthetic_instance(tmp_path)
    instance = load_instance(inst_dir)
    source = load_source(inst_dir, "budget_documents")
    assert instance.area.ars == mod.SYNTHETIC_ARS

    for filename, (_sha, size) in docs_meta.items():
        found = source.find_document(filename, file_bytes=size)
        assert found.bytes == size
    assert "Haushaltssatzung_und_Haushaltsplan_2025.pdf" in docs_meta

    r2023 = mod._synthetic_accounts_reading(
        2023,
        prev_income_cents=90_000,
        prev_expenses_cents=85_000,
        income_cents=100_040,
        expenses_cents=90_010,
    )
    r2024 = mod._synthetic_accounts_reading(
        2024,
        prev_income_cents=100_040,
        prev_expenses_cents=90_010,
        income_cents=120_050,
        expenses_cents=110_000,
        fail_financial=True,
    )
    r_plan = mod._synthetic_plan_reading(2025, actual_income_eur=1003, actual_expenses_eur=900)

    mapped_23 = map_reading(r2023, profile=SCHLESWIG_HOLSTEIN)
    assert [t.statement for t in mapped_23.tables] == ["result", "financial"]
    assert mapped_23.status_counts == {
        "exact": 2,
        "rounding": 0,
        "sums_only": 0,
        "unchecked": 0,
        "failed": 0,
        "incomplete": 0,
    }
    res_23 = mapped_23.tables[0]
    res_23_items = [
        (line.row_no, line.item_no)
        for line in res_23.lines
        if line.item_no is not None and line.breakdown is True
    ]
    assert res_23_items == [(1, "4012000"), (1, "4021000")]
    fin_23 = mapped_23.tables[1]
    sub_items = [line.item_no for line in fin_23.lines if line.item_no in ("35a", "35b", "35c")]
    assert sub_items == ["35a", "35b", "35c"]
    assert any(
        amt.kind == "carryover" and amt.amount_eur != 0
        for line in fin_23.lines
        for amt in line.amounts
    )

    mapped_24 = map_reading(r2024, profile=SCHLESWIG_HOLSTEIN)
    assert [t.statement for t in mapped_24.tables] == ["result", "financial"]
    assert [t.check_status for t in mapped_24.tables] == ["exact", "failed"]
    res_24_items = [
        (line.row_no, line.item_no)
        for line in mapped_24.tables[0].lines
        if line.item_no is not None and line.breakdown is True
    ]
    assert res_24_items == [(1, "4012000"), (1, "4021000")]

    mapped_plan = map_reading(r_plan, profile=SCHLESWIG_HOLSTEIN)
    assert mapped_plan.status_counts["exact"] == len(mapped_plan.tables)


def test_fiscal_year_stays_plan_status_when_accounts_result_is_held_back(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """Financial-only accounts (result statement held back) must not upgrade status to 'actual'."""
    ars = sample_release.release.ars
    sha_2025 = "f" * 64
    fetched = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
    doc_2025 = DocumentRow(
        plan_year=2025,
        kind="annual_accounts",
        title="Jahresabschluss 2025",
        official_url="https://example.invalid/ja-2025.pdf",
        sha256=sha_2025,
        pages=90,
        fetched_at=fetched,
        tables=1,
        held_back=1,
        held_back_tables=(
            HeldBackRow(
                unit_slug="jahresabschluss",
                level="Jahresabschluss",
                key=None,
                unit_name="Jahresabschluss",
                statement="result",
                part=1,
                reason="check failed",
            ),
        ),
    )
    unit_2025 = UnitRow(
        plan_year=2025,
        slug="jahresabschluss",
        level="Jahresabschluss",
        key=None,
        code=None,
        name="Jahresabschluss",
        parent_slug=None,
    )
    fin_only = [
        row
        for row in _accounts_amounts(ars, 2025, sha_2025, include_financial=True)
        if row.statement == "financial"
    ]
    combined = replace(
        sample_release,
        documents=(*sample_release.documents, doc_2025),
        units=(*sample_release.units, unit_2025),
        amounts=(*sample_release.amounts, *fin_only),
    )

    budget = get_budget(combined, ars)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getBudget", f"/v1/budget/{ars}", budget
    )
    by_year = {entry["fiscal_year"]: entry for entry in budget["years"]}
    assert by_year[2025]["accounts"] is not None
    assert by_year[2025]["accounts"]["totals"] == {
        "fiscal_year": 2025,
        "role": "actual",
        "figure_kind": "annual_accounts",
        "income": None,
        "expenses": None,
        "result": None,
    }
    assert by_year[2025]["accounts"]["financial"] is not None
    assert by_year[2025]["status"] == "plan"


def _accounts_item_rows(
    ars: str,
    closing_year: int,
    sha: str,
    *,
    statement: str,
    part: int,
    entries: list[tuple[int, int, str, str, int, list[tuple[int, str, int | None, int | None]]]],
) -> list[AmountRow]:
    """Build synthetic single-account AmountRows for an annual accounts statement."""
    out: list[AmountRow] = []
    for pos, row_no, item_no, label, page, col_vals in entries:
        for col_no, kind, fy, val in col_vals:
            if val is None:
                continue
            out.append(
                AmountRow(
                    ars=ars,
                    plan_year=closing_year,
                    statement=statement,
                    unit_slug="jahresabschluss",
                    part=part,
                    position=pos,
                    row_no=row_no,
                    item_no=item_no,
                    breakdown=True,
                    is_total=False,
                    account_groups=(),
                    label=label,
                    column_no=col_no,
                    kind=kind,
                    fiscal_year=fy,
                    amount_eur=val,
                    check_status="exact",
                    document_sha256=sha,
                    page=page,
                )
            )
    return out


def test_get_accounts_items_order_signs_dashes_rounding_and_row_without_items(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Accounts rows attach printed items in order, keep truncated labels, omit all-dash items, and allow 0.5 EUR/item rounding."""
    from haushalt.answers import AccountsItemsMismatch, get_accounts

    ars = sample_release.release.ars
    combined = _release_with_accounts(sample_release)
    sha_2025 = "e" * 64
    # In _release_with_accounts, 2025 result part=1 has:
    #   cols: (4, result, 2024), (5, plan, 2025), (6, result, 2025), (8, carryover, 2026)
    #   row 1:  [950, 1100, 1050, None]
    #   row 11: [800, 900, 850, 15]   (left without items!)
    #   row 19: [20, 30, 25, None]    (3 items with +1 rounding diff in 2025 -> allowed: 1 <= 1.5)
    #   row 20: [-50, -60, -45, 0]    (normalised to [50, 60, 45, 0]; items printed positive!)
    part2_items = _accounts_item_rows(
        ars,
        2025,
        sha_2025,
        statement="result",
        part=2,
        entries=[
            # Row 1: printed order 4021000 before 4012000 (not sorted by item_no!),
            # plus a truncated label kept verbatim and an item with dashes in every aligned column.
            (
                2,
                1,
                "4021000",
                "Gemeindeanteil Einkommenssteuer",
                74,
                [
                    (4, "result", 2024, 600),
                    (5, "plan", 2025, 700),
                    (6, "result", 2025, 650),
                    (8, "carryover", 2026, 0),
                ],
            ),
            (
                3,
                1,
                "4012000",
                "Grundsteuer B ... Kostenumlagen vo",
                74,
                [
                    (4, "result", 2024, 350),
                    (5, "plan", 2025, 400),
                    (6, "result", 2025, 400),
                    (8, "carryover", 2026, 0),
                ],
            ),
            # Account with a dash (None) in every column produces no AmountRow and is omitted.
            (
                4,
                1,
                "4099000",
                "Nur Striche in allen Spalten",
                74,
                [
                    (4, "result", 2024, None),
                    (5, "plan", 2025, None),
                    (6, "result", 2025, None),
                    (8, "carryover", 2026, None),
                ],
            ),
            # Row 19: 3 items summing to 26 in 2025 vs row 25 (diff +1 <= 0.5 * 3 = 1.5 -> valid rounding).
            (
                10,
                19,
                "4611000",
                "Zinsertrag A",
                82,
                [
                    (4, "result", 2024, 10),
                    (5, "plan", 2025, 10),
                    (6, "result", 2025, 9),
                    (8, "carryover", 2026, 0),
                ],
            ),
            (
                11,
                19,
                "4612000",
                "Zinsertrag B",
                82,
                [
                    (4, "result", 2024, 5),
                    (5, "plan", 2025, 10),
                    (6, "result", 2025, 9),
                    (8, "carryover", 2026, 0),
                ],
            ),
            (
                12,
                19,
                "4613000",
                "Zinsertrag C",
                82,
                [
                    (4, "result", 2024, 5),
                    (5, "plan", 2025, 10),
                    (6, "result", 2025, 8),
                    (8, "carryover", 2026, 0),
                ],
            ),
            # Row 20: negated outflow row normalised positive; items printed positive (with one dash cell).
            (
                20,
                20,
                "5511000",
                "Zinsen für Kassenkredite",
                83,
                [
                    (4, "result", 2024, 20),
                    (5, "plan", 2025, 25),
                    (6, "result", 2025, 15),
                    (8, "carryover", 2026, None),
                ],
            ),
            (
                21,
                20,
                "5517000",
                "Zinsen Kreditmarkt",
                83,
                [
                    (4, "result", 2024, 30),
                    (5, "plan", 2025, 35),
                    (6, "result", 2025, 30),
                    (8, "carryover", 2026, 0),
                ],
            ),
        ],
    )
    with_items = replace(combined, amounts=(*combined.amounts, *part2_items))
    validator = load_contract_validator(haushalt_openapi_spec)
    mismatches: list[AccountsItemsMismatch] = []

    with caplog.at_level("WARNING"):
        acc = get_accounts(with_items, ars, 2025, mismatches=mismatches)

    validator.validate("getAccounts", f"/v1/budget/{ars}/accounts/2025", acc)
    assert mismatches == []
    assert caplog.records == []

    by_row = {entry["row"]: entry for entry in acc["result"]}
    # Row 1: exact printed order, truncated label verbatim, all-dash item omitted.
    assert by_row[1]["items"] == [
        {
            "item": "4021000",
            "label": "Gemeindeanteil Einkommenssteuer",
            "display_label": "Gemeindeanteil Einkommenssteuer",
            "label_truncated": False,
            "cash_effect": None,
            "cash_effect_code": None,
            "chart_source": None,
            "page": 74,
            "source_line": None,
            "amounts": [600, 700, 650, 0],
        },
        {
            "item": "4012000",
            "label": "Grundsteuer B ... Kostenumlagen vo",
            "display_label": "Grundsteuer B ... Kostenumlagen vo",
            "label_truncated": False,
            "cash_effect": None,
            "cash_effect_code": None,
            "chart_source": None,
            "page": 74,
            "source_line": None,
            "amounts": [350, 400, 400, 0],
        },
    ]
    # Row 11: no items printed -> empty list, no warning.
    assert by_row[11]["items"] == []
    # Row 19: within 0.5 EUR/item rounding tolerance -> kept.
    assert [it["item"] for it in by_row[19]["items"]] == ["4611000", "4612000", "4613000"]
    # Row 20: matches normalised positive row, preserves dash as None.
    assert by_row[20]["amounts"] == [50, 60, 45, 0]
    assert by_row[20]["items"] == [
        {
            "item": "5511000",
            "label": "Zinsen für Kassenkredite",
            "display_label": "Zinsen für Kassenkredite",
            "label_truncated": False,
            "cash_effect": None,
            "cash_effect_code": None,
            "chart_source": None,
            "page": 83,
            "source_line": None,
            "amounts": [20, 25, 15, None],
        },
        {
            "item": "5517000",
            "label": "Zinsen Kreditmarkt",
            "display_label": "Zinsen Kreditmarkt",
            "label_truncated": False,
            "cash_effect": None,
            "cash_effect_code": None,
            "chart_source": None,
            "page": 83,
            "source_line": None,
            "amounts": [30, 35, 30, 0],
        },
    ]


def test_get_accounts_and_freeze_omit_and_report_items_failing_sum_check(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When a row's items fail the sum check, items stays empty and freeze reports row, column and diff."""
    from haushalt.answers import AccountsItemsMismatch, get_accounts

    ars = sample_release.release.ars
    combined = _release_with_accounts(sample_release)
    sha_2025 = "e" * 64
    # Row 1: exact items (kept!).
    # Row 11: 2 items summing to 852 vs row 850 in actual 2025 (diff +2 > 0.5 * 2 = 1.0 -> FAILS!).
    # Row 19: 1 item differing by +1 (diff +1 > 0.5 * 1 = 0.5 -> FAILS!).
    bad_items = _accounts_item_rows(
        ars,
        2025,
        sha_2025,
        statement="result",
        part=2,
        entries=[
            (
                2,
                1,
                "4012000",
                "Grundsteuer B",
                74,
                [
                    (4, "result", 2024, 950),
                    (5, "plan", 2025, 1100),
                    (6, "result", 2025, 1050),
                    (8, "carryover", 2026, 0),
                ],
            ),
            (
                10,
                11,
                "5011000",
                "Beamte",
                78,
                [
                    (4, "result", 2024, 300),
                    (5, "plan", 2025, 400),
                    (6, "result", 2025, 352),
                    (8, "carryover", 2026, 5),
                ],
            ),
            (
                11,
                11,
                "5012000",
                "Arbeitnehmer",
                78,
                [
                    (4, "result", 2024, 500),
                    (5, "plan", 2025, 500),
                    (6, "result", 2025, 500),
                    (8, "carryover", 2026, 10),
                ],
            ),
            (
                20,
                19,
                "4611000",
                "Zinsertrag",
                82,
                [
                    (4, "result", 2024, 20),
                    (5, "plan", 2025, 30),
                    (6, "result", 2025, 26),
                    (8, "carryover", 2026, 0),
                ],
            ),
        ],
    )
    with_bad = replace(combined, amounts=(*combined.amounts, *bad_items))

    # Direct get_accounts without collector logs warning (never silent).
    with caplog.at_level("WARNING"):
        acc = get_accounts(with_bad, ars, 2025)
    by_row = {entry["row"]: entry for entry in acc["result"]}
    assert len(by_row[1]["items"]) == 1
    assert by_row[11]["items"] == []
    assert by_row[19]["items"] == []
    assert any(
        "row 11" in rec.message and "column 6" in rec.message and "+2" in rec.message
        for rec in caplog.records
    )
    assert any(
        "row 19" in rec.message and "column 6" in rec.message and "+1" in rec.message
        for rec in caplog.records
    )

    # freeze_release validates, writes empty items for failing rows, and prints warning to stderr.
    out_dir = tmp_path / "api"
    warnings: list[AccountsItemsMismatch] = []
    freeze_release(
        with_bad,
        out_dir,
        spec_path=haushalt_openapi_spec,
        warnings=warnings,
    )
    captured = capsys.readouterr()
    assert len(warnings) == 2
    assert {(w.row, w.column, w.difference) for w in warnings} == {
        (11, 6, 2),
        (19, 6, 1),
    }
    assert "warning:" in captured.err
    assert "row 11" in captured.err and "column 6" in captured.err and "+2" in captured.err
    assert "row 19" in captured.err and "column 6" in captured.err and "+1" in captured.err

    frozen_2025 = json.loads(
        (out_dir / f"v1/budget/{ars}/accounts/2025.json").read_text(encoding="utf-8")
    )
    frozen_by_row = {entry["row"]: entry for entry in frozen_2025["result"]}
    assert len(frozen_by_row[1]["items"]) == 1
    assert frozen_by_row[11]["items"] == []
    assert frozen_by_row[19]["items"] == []


def test_get_accounts_reports_items_on_absent_row_and_in_foreign_columns(
    sample_release: PublishedRelease,
) -> None:
    """F2: items under an all-dash row or carrying amounts in foreign columns are never silently dropped."""
    from haushalt.answers import AccountsItemsMismatch, get_accounts

    ars = sample_release.release.ars
    combined = _release_with_accounts(sample_release)
    sha_2025 = "e" * 64

    # (a) Row 3 has no row amounts (all dashes), yet an item prints 700 EUR in actual 2025.
    row3_item = _accounts_item_rows(
        ars,
        2025,
        sha_2025,
        statement="result",
        part=2,
        entries=[
            (5, 3, "4211000", "Aufloesung Sonderposten", 75, [(6, "result", 2025, 700)]),
        ],
    )
    mismatches_a: list[AccountsItemsMismatch] = []
    get_accounts(
        replace(combined, amounts=(*combined.amounts, *row3_item)),
        ars,
        2025,
        mismatches=mismatches_a,
    )
    assert any(m.row == 3 and m.column == 6 and m.difference == 700 for m in mismatches_a), (
        f"Expected mismatch for absent row 3 item, got {mismatches_a}"
    )

    # (b1) Row 1 has matching items plus an item printing 5,000 EUR only in a foreign column.
    base_row1 = _accounts_item_rows(
        ars,
        2025,
        sha_2025,
        statement="result",
        part=2,
        entries=[
            (
                2,
                1,
                "4012000",
                "Grundsteuer B",
                74,
                [
                    (4, "result", 2024, 950),
                    (5, "plan", 2025, 1100),
                    (6, "result", 2025, 1050),
                    (8, "carryover", 2026, 0),
                ],
            ),
            (3, 1, "4099000", "Fremdspalten-Konto", 74, [(9, "plan", 2099, 5000)]),
        ],
    )
    mismatches_b1: list[AccountsItemsMismatch] = []
    acc_b1 = get_accounts(
        replace(combined, amounts=(*combined.amounts, *base_row1)),
        ars,
        2025,
        mismatches=mismatches_b1,
    )
    assert any(m.row == 1 and m.column == 9 and m.difference == 5000 for m in mismatches_b1), (
        f"Expected mismatch for foreign-only item, got {mismatches_b1}"
    )
    assert next(r for r in acc_b1["result"] if r["row"] == 1)["items"] == []

    # (b2) Row 1 item has valid target columns AND 5,000 EUR in a foreign column.
    mixed_foreign = _accounts_item_rows(
        ars,
        2025,
        sha_2025,
        statement="result",
        part=2,
        entries=[
            (
                2,
                1,
                "4012000",
                "Grundsteuer B",
                74,
                [
                    (4, "result", 2024, 950),
                    (5, "plan", 2025, 1100),
                    (6, "result", 2025, 1050),
                    (8, "carryover", 2026, 0),
                    (9, "plan", 2099, 5000),
                ],
            ),
        ],
    )
    mismatches_b2: list[AccountsItemsMismatch] = []
    acc_b2 = get_accounts(
        replace(combined, amounts=(*combined.amounts, *mixed_foreign)),
        ars,
        2025,
        mismatches=mismatches_b2,
    )
    assert any(m.row == 1 and m.column == 9 and m.difference == 5000 for m in mismatches_b2), (
        f"Expected mismatch for mixed foreign-column item, got {mismatches_b2}"
    )
    assert next(r for r in acc_b2["result"] if r["row"] == 1)["items"] == []


def test_get_accounts_guards_null_row_cell_non_breakdown_items_and_held_back_detailed_table(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """F6 & F3: non-zero item under null row cell fails; breakdown=False is ignored; held-back part=2 yields empty items."""
    from haushalt.answers import AccountsItemsMismatch, get_accounts

    ars = sample_release.release.ars
    combined = _release_with_accounts(sample_release)
    sha_2025 = "e" * 64
    validator = load_contract_validator(haushalt_openapi_spec)

    # F6(a): Row 1 has a null carryover cell (col 8), but item 4012000 prints 500 there.
    nonzero_on_null = _accounts_item_rows(
        ars,
        2025,
        sha_2025,
        statement="result",
        part=2,
        entries=[
            (
                2,
                1,
                "4012000",
                "Grundsteuer B",
                74,
                [
                    (4, "result", 2024, 950),
                    (5, "plan", 2025, 1100),
                    (6, "result", 2025, 1050),
                    (8, "carryover", 2026, 500),
                ],
            ),
        ],
    )
    mismatches_null: list[AccountsItemsMismatch] = []
    acc_null = get_accounts(
        replace(combined, amounts=(*combined.amounts, *nonzero_on_null)),
        ars,
        2025,
        mismatches=mismatches_null,
    )
    validator.validate("getAccounts", f"/v1/budget/{ars}/accounts/2025", acc_null)
    assert next(r for r in acc_null["result"] if r["row"] == 1)["items"] == []
    assert len(mismatches_null) == 1
    assert (
        mismatches_null[0].row,
        mismatches_null[0].column,
        mismatches_null[0].row_amount,
        mismatches_null[0].difference,
    ) == (1, 8, None, 500)

    # F6(b): Extra non-breakdown item (breakdown=False, is_total=False) on a kind row is ignored.
    non_breakdown_item = AmountRow(
        ars=ars,
        plan_year=2025,
        statement="result",
        unit_slug="jahresabschluss",
        part=1,
        position=99,
        row_no=11,
        item_no="5099000",
        breakdown=False,
        is_total=False,
        account_groups=(),
        label="Zusatzzeile",
        column_no=6,
        kind="result",
        fiscal_year=2025,
        amount_eur=500,
        check_status="exact",
        document_sha256=sha_2025,
        page=75,
    )
    mismatches_nb: list[AccountsItemsMismatch] = []
    acc_nb = get_accounts(
        replace(combined, amounts=(*combined.amounts, non_breakdown_item)),
        ars,
        2025,
        mismatches=mismatches_nb,
    )
    validator.validate("getAccounts", f"/v1/budget/{ars}/accounts/2025", acc_nb)
    assert mismatches_nb == []
    assert next(r for r in acc_nb["result"] if r["row"] == 11)["items"] == []

    # F3: Summary result part=1 is released while detailed result part=2 is held back ->
    # every result row carries items=[], held_back_tables names part=2, and no sum mismatch occurs.
    updated_docs = tuple(
        replace(
            doc,
            held_back=doc.held_back + 1,
            held_back_tables=(
                *doc.held_back_tables,
                HeldBackRow(
                    unit_slug="jahresabschluss",
                    level="Jahresabschluss",
                    key=None,
                    unit_name="Jahresabschluss",
                    statement="result",
                    part=2,
                    reason="sum mismatch in detailed result statement",
                ),
            ),
        )
        if doc.sha256 == sha_2025
        else doc
        for doc in combined.documents
    )
    mismatches_hb: list[AccountsItemsMismatch] = []
    acc_hb = get_accounts(
        replace(combined, documents=updated_docs),
        ars,
        2025,
        mismatches=mismatches_hb,
    )
    validator.validate("getAccounts", f"/v1/budget/{ars}/accounts/2025", acc_hb)
    assert mismatches_hb == []
    assert all(row["items"] == [] for row in acc_hb["result"])
    assert any(
        hb["statement"] == "result" and hb["part"] == 2
        for hb in acc_hb["document"]["held_back_tables"]
    )


def test_freeze_reports_uncarried_row_items_and_extra_part_items(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """L1: breakdown items under an uncarried row or in a part other than the chosen one are reported by freeze."""
    from haushalt.answers import AccountsItemsMismatch

    ars = sample_release.release.ars
    combined = _release_with_accounts(sample_release)
    sha_2025 = "e" * 64

    # Case 1: breakdown item under an uncarried row (row 10 is a total row, not carried in result kinds).
    uncarried_item = _accounts_item_rows(
        ars,
        2025,
        sha_2025,
        statement="result",
        part=2,
        entries=[
            (2, 10, "4999000", "Unerwartetes Summenkonto", 76, [(6, "result", 2025, 250)]),
        ],
    )
    out_uncarried = tmp_path / "uncarried"
    warnings_uncarried: list[AccountsItemsMismatch] = []
    freeze_release(
        replace(combined, amounts=(*combined.amounts, *uncarried_item)),
        out_uncarried,
        spec_path=haushalt_openapi_spec,
        warnings=warnings_uncarried,
    )
    err_uncarried = capsys.readouterr().err
    assert any(
        w.row == 10 and w.column == 6 and w.items_sum == 250 and w.reason is not None
        for w in warnings_uncarried
    ), f"Expected uncarried-row warning, got {warnings_uncarried}"
    assert "warning:" in err_uncarried and "row 10" in err_uncarried

    # Case 2: valid breakdown items in part=2 alongside extra breakdown items in part=3.
    part2_valid = _accounts_item_rows(
        ars,
        2025,
        sha_2025,
        statement="result",
        part=2,
        entries=[
            (
                2,
                1,
                "4012000",
                "Grundsteuer B",
                74,
                [
                    (4, "result", 2024, 950),
                    (5, "plan", 2025, 1100),
                    (6, "result", 2025, 1050),
                    (8, "carryover", 2026, 0),
                ],
            ),
        ],
    )
    part3_extra = _accounts_item_rows(
        ars,
        2025,
        sha_2025,
        statement="result",
        part=3,
        entries=[
            (2, 1, "4099000", "Doppelter Teil", 85, [(6, "result", 2025, 1050)]),
        ],
    )
    out_extra = tmp_path / "extra_part"
    warnings_extra: list[AccountsItemsMismatch] = []
    freeze_release(
        replace(combined, amounts=(*combined.amounts, *part2_valid, *part3_extra)),
        out_extra,
        spec_path=haushalt_openapi_spec,
        warnings=warnings_extra,
    )
    err_extra = capsys.readouterr().err
    assert any(
        w.row == 1
        and w.column == 6
        and w.reason is not None
        and "part 3" in w.reason
        and "part 2" in w.reason
        for w in warnings_extra
    ), f"Expected extra-part warning, got {warnings_extra}"
    assert "part 3" in err_extra and "part 2" in err_extra
    # Part 2's valid items still attach to row 1.
    frozen_extra = json.loads(
        (out_extra / f"v1/budget/{ars}/accounts/2025.json").read_text(encoding="utf-8")
    )
    row1 = next(r for r in frozen_extra["result"] if r["row"] == 1)
    assert [it["item"] for it in row1["items"]] == ["4012000"]


def test_get_accounts_pins_half_euro_tolerance_non_null_count_and_financial_items(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """Pin exact 0.5 EUR/item boundary, non-null item counting only, and financial statement items."""
    from haushalt.answers import AccountsItemsMismatch, get_accounts

    ars = sample_release.release.ars
    combined = _release_with_accounts(sample_release)
    sha_2025 = "e" * 64
    sha_2024 = "d" * 64
    validator = load_contract_validator(haushalt_openapi_spec)

    # (a) Exact boundary: 2 items in row 1 summing to 1051 vs row 1050 (diff +1 == 0.5 * 2 -> PASSES)
    #     and 2 items in row 11 summing to 849 vs row 850 (diff -1 == -0.5 * 2 -> PASSES).
    exact_boundary = _accounts_item_rows(
        ars,
        2025,
        sha_2025,
        statement="result",
        part=2,
        entries=[
            (
                2,
                1,
                "4012000",
                "Grundsteuer B",
                74,
                [(4, "result", 2024, 450), (5, "plan", 2025, 500), (6, "result", 2025, 501)],
            ),
            (
                3,
                1,
                "4021000",
                "Einkommensteuer",
                74,
                [(4, "result", 2024, 500), (5, "plan", 2025, 600), (6, "result", 2025, 550)],
            ),
            (
                10,
                11,
                "5011000",
                "Beamte",
                78,
                [
                    (4, "result", 2024, 300),
                    (5, "plan", 2025, 400),
                    (6, "result", 2025, 349),
                    (8, "carryover", 2026, 5),
                ],
            ),
            (
                11,
                11,
                "5012000",
                "Arbeitnehmer",
                78,
                [
                    (4, "result", 2024, 500),
                    (5, "plan", 2025, 500),
                    (6, "result", 2025, 500),
                    (8, "carryover", 2026, 10),
                ],
            ),
        ],
    )
    mismatches_ok: list[AccountsItemsMismatch] = []
    acc_ok = get_accounts(
        replace(combined, amounts=(*combined.amounts, *exact_boundary)),
        ars,
        2025,
        mismatches=mismatches_ok,
    )
    validator.validate("getAccounts", f"/v1/budget/{ars}/accounts/2025", acc_ok)
    assert mismatches_ok == []
    assert len(next(r for r in acc_ok["result"] if r["row"] == 1)["items"]) == 2
    assert len(next(r for r in acc_ok["result"] if r["row"] == 11)["items"]) == 2

    # (b) Only items with a non-null amount in that column count toward tolerance:
    #     4 items in row 1, but 2 of them have None in actual 2025 (only reported in 2024/plan),
    #     leaving 2 non-null items summing to 1052 vs 1050 (diff +2 > 0.5 * 2 = 1.0 -> FAILS,
    #     even though 0.5 * 4 = 2.0 would falsely pass if null items were counted).
    sparse_items = _accounts_item_rows(
        ars,
        2025,
        sha_2025,
        statement="result",
        part=2,
        entries=[
            (
                2,
                1,
                "4012000",
                "Grundsteuer B",
                74,
                [(4, "result", 2024, 450), (5, "plan", 2025, 500), (6, "result", 2025, 502)],
            ),
            (
                3,
                1,
                "4021000",
                "Einkommensteuer",
                74,
                [(4, "result", 2024, 500), (5, "plan", 2025, 600), (6, "result", 2025, 550)],
            ),
            (4, 1, "4031000", "Nur Vorjahr A", 74, [(4, "result", 2024, 0)]),
            (5, 1, "4032000", "Nur Vorjahr B", 74, [(4, "result", 2024, 0)]),
        ],
    )
    mismatches_sparse: list[AccountsItemsMismatch] = []
    acc_sparse = get_accounts(
        replace(combined, amounts=(*combined.amounts, *sparse_items)),
        ars,
        2025,
        mismatches=mismatches_sparse,
    )
    assert next(r for r in acc_sparse["result"] if r["row"] == 1)["items"] == []
    assert len(mismatches_sparse) == 1
    assert (
        mismatches_sparse[0].row,
        mismatches_sparse[0].column,
        mismatches_sparse[0].item_count,
        mismatches_sparse[0].difference,
    ) == (1, 6, 2, 2)

    # (c) Financial statement items (2024 financial row 1 has [940, 1080, 1040, None]):
    #     valid financial items attach cleanly and validate against the OpenAPI contract.
    fin_items = _accounts_item_rows(
        ars,
        2024,
        sha_2024,
        statement="financial",
        part=2,
        entries=[
            (
                2,
                1,
                "6012000",
                "Einzahlungen Grundsteuer B",
                90,
                [(4, "result", 2023, 400), (5, "plan", 2024, 480), (6, "result", 2024, 440)],
            ),
            (
                3,
                1,
                "6021000",
                "Einzahlungen Einkommensteuer",
                90,
                [(4, "result", 2023, 540), (5, "plan", 2024, 600), (6, "result", 2024, 600)],
            ),
        ],
    )
    mismatches_fin: list[AccountsItemsMismatch] = []
    acc_fin = get_accounts(
        replace(combined, amounts=(*combined.amounts, *fin_items)),
        ars,
        2024,
        mismatches=mismatches_fin,
    )
    validator.validate("getAccounts", f"/v1/budget/{ars}/accounts/2024", acc_fin)
    assert mismatches_fin == []
    fin_row1 = next(r for r in acc_fin["financial"] if r["row"] == 1)
    assert [it["item"] for it in fin_row1["items"]] == ["6012000", "6021000"]
    assert fin_row1["items"][0]["amounts"] == [400, 480, 440, None]

    # (d) Nearest failing boundary above count/2: 1 non-null item with diff = +1 EUR
    #     (|1| * 2 = 2 > 1 -> FAILS, pinning the strict half-euro-per-item bound).
    one_item_over = _accounts_item_rows(
        ars,
        2025,
        sha_2025,
        statement="result",
        part=2,
        entries=[
            (
                2,
                1,
                "4012000",
                "Grundsteuer B",
                74,
                [(4, "result", 2024, 950), (5, "plan", 2025, 1100), (6, "result", 2025, 1051)],
            ),
        ],
    )
    mismatches_over: list[AccountsItemsMismatch] = []
    acc_over = get_accounts(
        replace(combined, amounts=(*combined.amounts, *one_item_over)),
        ars,
        2025,
        mismatches=mismatches_over,
    )
    assert next(r for r in acc_over["result"] if r["row"] == 1)["items"] == []
    assert len(mismatches_over) == 1
    assert (
        mismatches_over[0].row,
        mismatches_over[0].column,
        mismatches_over[0].item_count,
        mismatches_over[0].difference,
    ) == (1, 6, 1, 1)
