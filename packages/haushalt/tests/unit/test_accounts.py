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
    return replace(
        sample_release,
        documents=(*sample_release.documents, doc_2024, doc_2025),
        units=(*sample_release.units, *extra_units),
        amounts=(*sample_release.amounts, *extra_amounts),
        accounts_checks=checks,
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
        "income": 1050,
        "expenses": 850,
        "result": 180,
    }
    assert y2024["accounts"]["updated_plan"] == {
        "fiscal_year": 2024,
        "role": "plan",
        "income": 1100,
        "expenses": 900,
        "result": 170,
    }
    # Financial repayment is normalised from negative -45 to positive +45.
    assert y2024["accounts"]["financial"]["repayment"] == 45
    assert y2024["accounts"]["financial"]["balance"] == 125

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
    # Result row 20 was printed negative (-60, -45) -> normalised positive with sign=-1, feeds=21.
    r20 = next(k for k in acc_2024["result"] if k["row"] == 20)
    assert (r20["sign"], r20["feeds"], r20["amounts"]) == (-1, 21, [None, 60, 45, 0])
    # Financial row 40 was printed negative (-40, -50, -45) -> normalised positive with sign=-1, feeds=43.
    f40 = next(k for k in acc_2024["financial"] if k["row"] == 40)
    assert (f40["sign"], f40["feeds"], f40["amounts"]) == (-1, 43, [40, 50, 45, 0])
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
    # Total files = 20 plan/municipality files + 2 accounts files.
    assert len(written) == 22


def _without_corrections(value: Any) -> Any:
    """Strip ``Document.corrections`` added after the pre-accounts baseline."""
    if isinstance(value, dict):
        return {k: _without_corrections(v) for k, v in value.items() if k != "corrections"}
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
    assert rel_paths == set(_PRE_ACCOUNTS_FROZEN_SHA256) | {tax_overview_rel}

    budget_rel = f"v1/budget/{ars}.json"
    for path in written:
        rel = path.relative_to(out_dir).as_posix()
        if rel == tax_overview_rel:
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
                    (u.plan_year, u.slug, u.level, u.key, u.code, u.name, u.parent_slug)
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
    db_files = freeze_release(conn, db_dir, release="latest", spec_path=haushalt_openapi_spec)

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

    mapped_23 = map_reading(r2023)
    assert [t.statement for t in mapped_23.tables] == ["result", "financial"]
    assert mapped_23.status_counts == {"exact": 2, "rounding": 0, "failed": 0, "incomplete": 0}
    fin_23 = mapped_23.tables[1]
    sub_items = [line.item_no for line in fin_23.lines if line.item_no in ("35a", "35b", "35c")]
    assert sub_items == ["35a", "35b", "35c"]
    assert any(
        amt.kind == "carryover" and amt.amount_eur != 0
        for line in fin_23.lines
        for amt in line.amounts
    )

    mapped_24 = map_reading(r2024)
    assert [t.statement for t in mapped_24.tables] == ["result", "financial"]
    assert [t.check_status for t in mapped_24.tables] == ["exact", "failed"]

    mapped_plan = map_reading(r_plan)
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
        "income": None,
        "expenses": None,
        "result": None,
    }
    assert by_year[2025]["accounts"]["financial"] is not None
    assert by_year[2025]["status"] == "plan"
