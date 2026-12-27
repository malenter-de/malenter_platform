"""Unit tests for OpenAPI contract validation and ``haushalt.freeze``."""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from pathlib import Path

import pytest

from haushalt.answers import PublishedRelease, get_plan
from haushalt.caveats import compute_caveat_checks
from haushalt.freeze import (
    ContractValidationError,
    build_frozen_answers,
    freeze_release,
    load_contract_validator,
    main,
)
from haushaltsrecht import SCHLESWIG_HOLSTEIN

pytestmark = pytest.mark.unit


def test_every_frozen_answer_validates_against_contract(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    validator = load_contract_validator(haushalt_openapi_spec)
    assert set(validator.frozen_operations) == {
        "listBudgets",
        "getBudget",
        "listDocuments",
        "getTaxOverview",
        "getSchedules",
        "getTopics",
        "getSeries",
        "getSupplements",
        "getCaveats",
        "getComparisons",
        "getFlow",
        "getInvestments",
        "getPlan",
        "getOriginalPlan",
        "getLens",
        "getOriginalLens",
        "getUnit",
        "getAccounts",
        "getIncome",
    }

    answers = build_frozen_answers(sample_release)
    # 1 listBudgets + 1 getBudget + 1 listDocuments + 1 getTaxOverview + 1 getTopics + 1 getSeries
    # + 1 getSupplements + 1 getCaveats
    # + 2026: 1 getPlan + 2 getLens + 9 getUnit = 12
    # + 2025: 1 getPlan + 2 getLens + 1 getUnit = 4
    # + 5 getIncome (2023..2027)
    # + 4*3 comparisons/flow/investments (2023..2026) = 12
    # + 1 getSchedules = 42
    assert len(answers) == 42

    for operation_id, address, payload in answers:
        validator.validate(operation_id, address, payload)


def test_contract_validation_rejects_missing_and_extra_properties(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    validator = load_contract_validator(haushalt_openapi_spec)
    ars = sample_release.release.ars
    address = f"/v1/budget/{ars}/plans/2026"
    valid_plan = get_plan(sample_release, ars, 2026)

    missing_prop = copy.deepcopy(valid_plan)
    del missing_prop["totals"]
    with pytest.raises(ContractValidationError) as missing_exc:
        validator.validate("getPlan", address, missing_prop)
    assert missing_exc.value.address == address
    assert "totals" in missing_exc.value.fault

    extra_prop = copy.deepcopy(valid_plan)
    extra_prop["unexpected"] = 123
    with pytest.raises(ContractValidationError) as extra_exc:
        validator.validate("getPlan", address, extra_prop)
    assert extra_exc.value.address == address
    assert "unexpected" in extra_exc.value.fault


def test_freeze_release_writes_sorted_utf8_json_at_contract_paths(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    ars = sample_release.release.ars
    out_dir = tmp_path / "api"
    validator = load_contract_validator(haushalt_openapi_spec)

    written = freeze_release(sample_release, out_dir, spec_path=haushalt_openapi_spec)
    assert len(written) == 42

    rel_paths = {path.relative_to(out_dir).as_posix() for path in written}
    assert "v1/budget.json" in rel_paths
    assert f"v1/budget/{ars}.json" in rel_paths
    assert f"v1/budget/{ars}/documents.json" in rel_paths
    assert f"v1/budget/{ars}/tax-overview.json" in rel_paths
    assert f"v1/budget/{ars}/schedules.json" in rel_paths
    assert f"v1/budget/{ars}/topics.json" in rel_paths
    assert f"v1/budget/{ars}/series.json" in rel_paths
    assert f"v1/budget/{ars}/caveats.json" in rel_paths
    assert f"v1/budget/{ars}/comparisons/2026.json" in rel_paths
    assert f"v1/budget/{ars}/flow/2026.json" in rel_paths
    assert f"v1/budget/{ars}/investments/2026.json" in rel_paths
    assert f"v1/budget/{ars}/plans/2026.json" in rel_paths
    assert f"v1/budget/{ars}/plans/2026/lenses/task.json" in rel_paths
    assert f"v1/budget/{ars}/plans/2026/lenses/department.json" in rel_paths
    assert f"v1/budget/{ars}/plans/2026/units/produktbudget-55101.json" in rel_paths

    # UTF-8 umlauts preserved without ASCII escaping, keys sorted, every file valid.
    unit_text = (out_dir / f"v1/budget/{ars}/plans/2026/units/produktbudget-55101.json").read_text(
        encoding="utf-8"
    )
    assert "Grünflächen" in unit_text

    answers_by_path = {
        address.lstrip("/") + ".json": (op_id, address)
        for op_id, address, _payload in build_frozen_answers(sample_release)
    }
    for path in written:
        rel = path.relative_to(out_dir).as_posix()
        raw_text = path.read_text(encoding="utf-8")
        parsed = json.loads(raw_text)
        assert raw_text == json.dumps(parsed, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        op_id, address = answers_by_path[rel]
        validator.validate(op_id, address, parsed)


def test_freeze_release_stops_before_writing_invalid_answer(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    # A release label that breaks the contract's regex pattern must stop before writing anything.
    bad_release = replace(
        sample_release,
        release=replace(sample_release.release, label="not-a-valid-label"),
    )
    out_dir = tmp_path / "api"

    with pytest.raises(ContractValidationError) as exc_info:
        freeze_release(bad_release, out_dir, spec_path=haushalt_openapi_spec)
    assert exc_info.value.address == "/v1/budget"
    assert "not-a-valid-label" in exc_info.value.fault
    assert not out_dir.exists()


def test_freeze_cli_errors_without_database_url_or_missing_spec(
    tmp_path: Path,
    haushalt_openapi_spec: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("MALENTER_DATABASE_URL", raising=False)
    inst_dir = tmp_path / "inst"
    inst_dir.mkdir()
    (inst_dir / "instance.toml").write_text(
        'state = "SH"\n'
        'root_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "010550028028"\nname = "Gemeinde Malente"\nlevel = "municipality"\n',
        encoding="utf-8",
    )

    code_missing_url = main(
        [
            "--instance",
            str(inst_dir),
            "--release",
            "latest",
            "--out",
            str(tmp_path / "out"),
            "--spec",
            str(haushalt_openapi_spec),
        ]
    )
    assert code_missing_url == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "MALENTER_DATABASE_URL" in captured.err

    code_missing_spec = main(
        [
            "--instance",
            str(inst_dir),
            "--release",
            "latest",
            "--out",
            str(tmp_path / "out"),
            "--spec",
            str(tmp_path / "missing.yaml"),
        ]
    )
    assert code_missing_spec == 1
    assert "missing.yaml" in capsys.readouterr().err


def test_freeze_release_removes_stale_files_and_keeps_existing_on_validation_error(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    ars = sample_release.release.ars
    out_dir = tmp_path / "api"

    freeze_release(sample_release, out_dir, spec_path=haushalt_openapi_spec)
    stale_unit_file = out_dir / f"v1/budget/{ars}/plans/2026/units/sonderbudget-900.json"
    assert stale_unit_file.is_file()

    # Second release drops unit sonderbudget-900 and the entire 2025 plan.
    from haushalt.answers import compute_lens_unit_checks

    trimmed = replace(
        sample_release,
        release=replace(sample_release.release, label="2026-12-17.2"),
        documents=tuple(d for d in sample_release.documents if d.plan_year == 2026),
        units=tuple(
            u for u in sample_release.units if u.plan_year == 2026 and u.slug != "sonderbudget-900"
        ),
        amounts=tuple(
            a
            for a in sample_release.amounts
            if a.plan_year == 2026 and a.unit_slug != "sonderbudget-900"
        ),
    )
    trimmed = replace(trimmed, lens_unit_checks=compute_lens_unit_checks(trimmed))
    written = freeze_release(trimmed, out_dir, spec_path=haushalt_openapi_spec)
    expected_paths = {p.relative_to(out_dir).as_posix() for p in written}
    actual_paths = {p.relative_to(out_dir).as_posix() for p in out_dir.rglob("*") if p.is_file()}

    assert actual_paths == expected_paths
    assert not stale_unit_file.exists()
    assert not (out_dir / f"v1/budget/{ars}/plans/2025").exists()

    # A failing validation afterwards must leave the existing valid directory untouched.
    invalid = replace(trimmed, release=replace(trimmed.release, label="bad-label"))
    with pytest.raises(ContractValidationError):
        freeze_release(invalid, out_dir, spec_path=haushalt_openapi_spec)
    after_error_paths = {
        p.relative_to(out_dir).as_posix() for p in out_dir.rglob("*") if p.is_file()
    }
    assert after_error_paths == expected_paths


def test_freeze_from_db_rows_matches_in_memory_bytes_with_padded_char_and_local_tz(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """DB rows with padded CHAR values and non-UTC timestamps must freeze identically to in-memory rows."""
    from datetime import datetime, timedelta, timezone
    from typing import Any

    cet = timezone(timedelta(hours=2))

    def to_cet(val: datetime | str) -> datetime:
        parsed = datetime.fromisoformat(val) if isinstance(val, str) else val
        return parsed.astimezone(cet)

    rel = sample_release.release
    responses: list[Any] = [
        (
            rel.release_id,
            rel.dataset_id,
            rel.label,
            to_cet(rel.released_at),
            rel.licence,
            f"{rel.ars}  ",
            rel.area_name,
            rel.note,
        ),
        [
            (
                d.plan_year,
                d.kind,
                d.title,
                d.official_url,
                f"{d.sha256} ",
                d.pages,
                to_cet(d.fetched_at),
                d.tables,
                d.held_back,
            )
            for d in sample_release.documents
        ],
        [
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
            for d in sample_release.documents
            for h in d.held_back_tables
        ],
        [],
        [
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
            for u in sample_release.units
        ],
        [
            (
                f"{a.ars}  ",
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
            for a in sample_release.amounts
        ],
        [],
        [],
        [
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
            for c in sample_release.income_checks
        ],
        [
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
            for c in sample_release.flow_checks
        ],
        [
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
            for c in sample_release.investment_checks
        ],
        [
            (
                f"{c.ars} ",
                c.fiscal_year,
                c.view_basis,
                c.source_plan_year,
                c.column_role,
                list(c.whole_budget_diffs),
            )
            for c in sample_release.result_checks
        ],
        [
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
            )
            for c in sample_release.supplement_checks
        ],
        [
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
            for c in sample_release.caveat_checks
        ],
        [
            (
                f"{c.ars} ",
                c.plan_year,
                c.view,
                c.status,
                c.shared_unit_count,
                c.financial_unit_count,
            )
            for c in sample_release.lens_unit_checks
        ],
        [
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
            for c in sample_release.cash_checks
        ],
        [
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
            for c in sample_release.accounts_column_checks
        ],
        (0,),
        [],
        [],
        [
            (
                t.position,
                t.schedule,
                t.legal_reference,
                t.title,
                t.source_kind,
                t.source_plan_year,
                t.source_supplement,
                f"{t.document_sha256} ",
                list(t.pages),
                list(t.source_lines),
                t.unit_eur,
                t.is_empty_notice,
                t.empty_notice_text,
                t.check_status,
                t.check_notes,
                dict(t.footnotes) if t.footnotes else None,
            )
            for t in sample_release.schedule_tables
        ],
        [
            (
                r.position,
                r.schedule,
                r.source_kind,
                r.source_plan_year,
                r.source_supplement,
                f"{r.document_sha256} ",
                r.row_order,
                r.row_key,
                r.printed_label,
                r.section,
                r.is_total,
                r.page,
                r.source_line,
            )
            for r in sample_release.schedule_rows
        ],
        [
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
                f"{a.document_sha256} ",
                a.page,
                a.source_line,
                a.selected,
                a.footnote,
            )
            for a in sample_release.schedule_amounts
        ],
        [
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
            for c in sample_release.schedule_checks
        ],
        None,  # _load_published_population: no released population row in this unit fixture
    ]

    class _FakeCursor:
        def __init__(self, queue: list[Any]) -> None:
            self._queue = queue
            self._cur: Any = None

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, _query: str, _params: Any = None) -> _FakeCursor:
            self._cur = self._queue.pop(0)
            return self

        def fetchone(self) -> Any:
            return self._cur

        def fetchall(self) -> Any:
            return self._cur

    class _FakeConn:
        def cursor(self) -> _FakeCursor:
            return _FakeCursor(responses)

    from haushaltsrecht import SCHLESWIG_HOLSTEIN

    mem_dir = tmp_path / "mem"
    db_dir = tmp_path / "db"
    freeze_release(sample_release, mem_dir, spec_path=haushalt_openapi_spec)
    conn: Any = _FakeConn()
    freeze_release(
        conn,
        db_dir,
        release="latest",
        spec_path=haushalt_openapi_spec,
        profile=SCHLESWIG_HOLSTEIN,
    )

    mem_files = sorted(p.relative_to(mem_dir).as_posix() for p in mem_dir.rglob("*.json"))
    db_files = sorted(p.relative_to(db_dir).as_posix() for p in db_dir.rglob("*.json"))
    assert db_files == mem_files
    for rel_path in mem_files:
        assert (db_dir / rel_path).read_bytes() == (mem_dir / rel_path).read_bytes()


def test_freeze_release_keeps_unrelated_files_when_pruning_stale_answers(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Re-freezing must prune only stale frozen JSON answers under v1/budget/, never foreign files."""
    ars = sample_release.release.ars
    out_dir = tmp_path / "release_dir"
    out_dir.mkdir()

    # Simulate release files, repository metadata and non-JSON files sharing --out.
    foreign_files = {
        out_dir / "manifest.json": b'{"release": "2026-12-17.1"}\n',
        out_dir / "amounts.csv": b"ars,plan_year\n",
        out_dir / "LICENSE.txt": b"CC-BY-4.0\n",
        out_dir / "README.md": b"Keep me\n",
        out_dir / ".git" / "config": b"[core]\n",
        out_dir / "v1" / "budget" / ".gitkeep": b"",
    }
    for path, content in foreign_files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    freeze_release(sample_release, out_dir, spec_path=haushalt_openapi_spec)

    # Re-freeze a trimmed release with sonderbudget-900 and plan 2025 removed.
    from haushalt.answers import compute_lens_unit_checks

    trimmed = replace(
        sample_release,
        release=replace(sample_release.release, label="2026-12-17.2"),
        documents=tuple(d for d in sample_release.documents if d.plan_year == 2026),
        units=tuple(
            u for u in sample_release.units if u.plan_year == 2026 and u.slug != "sonderbudget-900"
        ),
        amounts=tuple(
            a
            for a in sample_release.amounts
            if a.plan_year == 2026 and a.unit_slug != "sonderbudget-900"
        ),
    )
    trimmed = replace(trimmed, lens_unit_checks=compute_lens_unit_checks(trimmed))
    freeze_release(trimmed, out_dir, spec_path=haushalt_openapi_spec)

    # Stale frozen answers under v1/budget/ were pruned.
    assert not (out_dir / f"v1/budget/{ars}/plans/2026/units/sonderbudget-900.json").exists()
    assert not (out_dir / f"v1/budget/{ars}/plans/2025").exists()

    # Every unrelated file survived completely untouched.
    for path, expected_bytes in foreign_files.items():
        assert path.is_file(), f"Foreign file was deleted: {path}"
        assert path.read_bytes() == expected_bytes


def test_freeze_validates_document_corrections_for_amend_and_refile(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Frozen answers carry Document.corrections for amends and refiles and validate against OpenAPI."""
    from haushalt.answers import CorrectionRow

    refile_corr = CorrectionRow(
        kind="refile",
        unit_slug="produktbudget-11110",
        unit_level="Produktbudget",
        unit_key="11110",
        unit_name="Steuerung",
        statement="result",
        part=1,
        page=105,
        printed_level="Produktbudget",
        printed_key="11100",
        printed_name="Falscher Titel",
        row_no=None,
        item_no=None,
        label=None,
        column_no=None,
        fiscal_year=None,
        column_kind=None,
        printed_eur=None,
        corrected_eur=None,
        note="Seite 105 druckt die Ueberschrift 11100; die Zahlen gehoeren zu 11110 Steuerung.",
    )
    amend_corr = CorrectionRow(
        kind="amend",
        unit_slug="produktbudget-11110",
        unit_level="Produktbudget",
        unit_key="11110",
        unit_name="Steuerung",
        statement="result",
        part=1,
        page=106,
        printed_level=None,
        printed_key=None,
        printed_name=None,
        row_no=24,
        item_no=None,
        label="Ertraege aus internen Leistungsbeziehungen",
        column_no=6,
        fiscal_year=2026,
        column_kind="plan",
        printed_eur=-300,
        corrected_eur=0,
        note="Im Plan stehen versehentlich -300 EUR; die Summe stimmt nur mit 0 EUR.",
    )
    amend_commitment_blank = CorrectionRow(
        kind="amend",
        unit_slug="sonderbudget-900",
        unit_level="Sonderbudget",
        unit_key="900",
        unit_name="Allgemeine Finanzen",
        statement="financial",
        part=1,
        page=210,
        printed_level=None,
        printed_key=None,
        printed_name=None,
        row_no=45,
        item_no=None,
        label="Finanzmittelbestand am Anfang des Haushaltsjahres",
        column_no=7,
        fiscal_year=None,
        column_kind="commitment",
        printed_eur=None,
        corrected_eur=-1000,
        note="Der Betrag fehlt im Druck und ergibt sich aus der Endsumme.",
    )
    docs = (
        replace(
            sample_release.documents[0],
            corrections=(refile_corr, amend_corr, amend_commitment_blank),
        ),
        *sample_release.documents[1:],
    )
    with_corrs = replace(sample_release, documents=docs)
    with_corrs = replace(with_corrs, caveat_checks=compute_caveat_checks(with_corrs))

    out_dir = tmp_path / "api"
    freeze_release(with_corrs, out_dir, spec_path=haushalt_openapi_spec)

    ars = sample_release.release.ars
    docs_json = json.loads((out_dir / f"v1/budget/{ars}/documents.json").read_text("utf-8"))
    plan_json = json.loads((out_dir / f"v1/budget/{ars}/plans/2026.json").read_text("utf-8"))
    assert docs_json["documents"][0]["corrections"] == plan_json["document"]["corrections"]
    assert len(docs_json["documents"][0]["corrections"]) == 3
    assert docs_json["documents"][1]["corrections"] == []

    first, second, third = docs_json["documents"][0]["corrections"]
    assert first["kind"] == "refile"
    assert first["printed_unit"] == {
        "slug": None,
        "level": "Produktbudget",
        "key": "11100",
        "code": None,
        "name": "Falscher Titel",
    }
    assert first["row"] is None
    assert first["column_kind"] is None
    assert first["printed_eur"] is None
    assert first["corrected_eur"] is None

    assert second["kind"] == "amend"
    assert second["printed_unit"] is None
    assert second["row"] == 24
    assert second["item"] is None
    assert second["column"] == 6
    assert second["fiscal_year"] == 2026
    assert second["column_kind"] == "plan"
    assert second["printed_eur"] == -300
    assert second["corrected_eur"] == 0

    assert third["fiscal_year"] is None
    assert third["column_kind"] == "commitment"
    assert third["printed_eur"] is None
    assert third["corrected_eur"] == -1000
    assert "note_en" not in first
    assert "note_en" not in second
    assert "note_en" not in third


def test_freeze_carries_optional_note_en_on_corrections_and_held_back_tables(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Frozen answers emit note_en when present, omit when absent, and match DB row loading."""
    from haushalt.answers import CorrectionRow, HeldBackRow

    refile_with_en = CorrectionRow(
        kind="refile",
        unit_slug="produktbudget-11110",
        unit_level="Produktbudget",
        unit_key="11110",
        unit_name="Steuerung",
        statement="result",
        part=1,
        page=105,
        printed_level="Produktbudget",
        printed_key="11100",
        printed_name="Falscher Titel",
        row_no=None,
        item_no=None,
        label=None,
        column_no=None,
        fiscal_year=None,
        column_kind=None,
        printed_eur=None,
        corrected_eur=None,
        note="Seite 105 druckt die Überschrift 11100; die Zahlen gehören zu 11110 Steuerung.",
        note_en="Page 105 prints heading 11100; the figures belong to 11110 Steuerung.",
    )
    amend_with_en = CorrectionRow(
        kind="amend",
        unit_slug="produktbudget-11110",
        unit_level="Produktbudget",
        unit_key="11110",
        unit_name="Steuerung",
        statement="result",
        part=1,
        page=106,
        printed_level=None,
        printed_key=None,
        printed_name=None,
        row_no=24,
        item_no=None,
        label="Erträge aus internen Leistungsbeziehungen",
        column_no=6,
        fiscal_year=2026,
        column_kind="plan",
        printed_eur=-300,
        corrected_eur=0,
        note="Im Plan stehen versehentlich -300 EUR; die Summe stimmt nur mit 0 EUR.",
        note_en="The plan erroneously prints -€300; totals only balance with €0.",
    )
    amend_without_en = CorrectionRow(
        kind="amend",
        unit_slug="sonderbudget-900",
        unit_level="Sonderbudget",
        unit_key="900",
        unit_name="Allgemeine Finanzen",
        statement="financial",
        part=1,
        page=210,
        printed_level=None,
        printed_key=None,
        printed_name=None,
        row_no=45,
        item_no=None,
        label="Finanzmittelbestand am Anfang des Haushaltsjahres",
        column_no=7,
        fiscal_year=None,
        column_kind="commitment",
        printed_eur=None,
        corrected_eur=-1000,
        note="Der Betrag fehlt im Druck und ergibt sich aus der Endsumme.",
    )
    held_with_en = HeldBackRow(
        unit_slug="budgetgruppe-3103",
        level="Budgetgruppe",
        key="3103",
        unit_name="Brandschutz",
        statement="result",
        part=1,
        reason="the document prints the whole budget's totals under this unit",
        note_en="The plan prints the whole municipality's totals under this unit.",
    )
    held_without_en = HeldBackRow(
        unit_slug="budgetgruppe-3104",
        level="Budgetgruppe",
        key="3104",
        unit_name="Katastrophenschutz",
        statement="financial",
        part=1,
        reason="check incomplete",
    )
    docs = (
        replace(
            sample_release.documents[0],
            held_back=2,
            held_back_tables=(held_with_en, held_without_en),
            corrections=(refile_with_en, amend_with_en, amend_without_en),
        ),
        *sample_release.documents[1:],
    )
    with_en = replace(sample_release, documents=docs)
    with_en = replace(with_en, caveat_checks=compute_caveat_checks(with_en))

    out_dir = tmp_path / "api"
    freeze_release(with_en, out_dir, spec_path=haushalt_openapi_spec)

    ars = sample_release.release.ars
    docs_json = json.loads((out_dir / f"v1/budget/{ars}/documents.json").read_text("utf-8"))
    plan_json = json.loads((out_dir / f"v1/budget/{ars}/plans/2026.json").read_text("utf-8"))
    assert docs_json["documents"][0]["corrections"] == plan_json["document"]["corrections"]
    assert (
        docs_json["documents"][0]["held_back_tables"] == plan_json["document"]["held_back_tables"]
    )

    first, second, third = docs_json["documents"][0]["corrections"]
    assert first["note_en"] == refile_with_en.note_en
    assert first["block"] is None
    assert first["total"] is None
    assert second["note_en"] == amend_with_en.note_en
    assert second["block"] == "internal"
    assert second["total"] is False
    assert "note_en" not in third
    assert third["block"] == "cash"
    assert third["total"] is False

    hb_first, hb_second = docs_json["documents"][0]["held_back_tables"]
    assert hb_first["note_en"] == held_with_en.note_en
    assert "note_en" not in hb_second

    # Also verify the OpenAPI validator accepts explicit null and rejects empty string for note_en.
    validator = load_contract_validator(haushalt_openapi_spec)
    with_null = copy.deepcopy(docs_json)
    with_null["documents"][0]["corrections"][2]["note_en"] = None
    with_null["documents"][0]["held_back_tables"][1]["note_en"] = None
    validator.validate("listDocuments", f"/v1/budget/{ars}/documents", with_null)

    with_empty = copy.deepcopy(docs_json)
    with_empty["documents"][0]["corrections"][0]["note_en"] = ""
    with pytest.raises(ContractValidationError):
        validator.validate("listDocuments", f"/v1/budget/{ars}/documents", with_empty)


# Baseline SHA-256 digests of every frozen file produced from ``sample_release``
# (an unsupplemented multi-year fixture) at commit 6385739, before whole-budget
# supplement provenance changes. Catching any drift proves unsupplemented answers
# stay byte-for-byte identical even under shared-code edits (Req 5 / L1).
_UNSUPPLEMENTED_BASELINE_SHA256: dict[str, str] = {
    "v1/budget.json": "a278915a62f4a7897015e08b149f3ea5696b3a09e7aead242942898c1bcffafd",
    "v1/budget/999990000000.json": "3e4131d1a06ec3c1c6f3665dffe0a15fa178890ec4cefd95afafec6aa362c58f",
    "v1/budget/999990000000/documents.json": "c63a2311942a027d99df37c4025db155b08c41ea4324939f7b0b86ec5eef6069",
    "v1/budget/999990000000/plans/2025.json": "30351c96be2fc367e71f48d912255a0d6cbf6bf46a1f850b07e1f09f3bc2dd52",
    "v1/budget/999990000000/plans/2025/lenses/department.json": "ec4ab6c07b32ea73bfc51672c80018f83af7d54a314374578817f22695de484b",
    "v1/budget/999990000000/plans/2025/lenses/task.json": "77f35a0fbc4e24c3abaaf4903f257e1cd7adb31b5635f9c23e927743e09c8b6e",
    "v1/budget/999990000000/plans/2025/units/produktbudget-11110.json": "d52579bbe248283765121a31de38d6e1c2001bd123ad768e40c2406569a957d7",
    "v1/budget/999990000000/plans/2026.json": "be6f6b1e3d746f6db15369220fffbedec059eaca571ab6b65974ba876b3e5faf",
    "v1/budget/999990000000/plans/2026/lenses/department.json": "850631a7cb378e12cc4ec4627ca4c9cb4becd7196e053915552fe5c8918887af",
    "v1/budget/999990000000/plans/2026/lenses/task.json": "f78b7004e7865bfb765dbf8abd4a2363782c7d706e526e0d811079449aa81645",
    "v1/budget/999990000000/plans/2026/units/budgetgruppe-100.json": "c7b13f7f832911f6d83dc15e5e432b80d8062fbde78eb292832699c2d72f5d2f",
    "v1/budget/999990000000/plans/2026/units/budgetgruppe-500.json": "dae62b2caec0a977af620d0926a126f70ddfc9598c3ff8adb27b50a11709fdb9",
    "v1/budget/999990000000/plans/2026/units/finanz-55199.json": "c36c998d52a8a09e07de6dff1eed8410fe75f32489beb1353e110fa68ad5eac4",
    "v1/budget/999990000000/plans/2026/units/produktbudget-11110.json": "e26b9b510405a19bdac2d550cc03845e92d66962d9d20be62ce4289b05ca3a7a",
    "v1/budget/999990000000/plans/2026/units/produktbudget-11120.json": "299566c8cf4bcda5927bfe250c647c79cc8413d878c75a2e29a97ff266a4779b",
    "v1/budget/999990000000/plans/2026/units/produktbudget-12101.json": "70d907e41d9a4cff4afc2357371de1dca30f33e9d411a5e0703b9a7e5751f3e7",
    "v1/budget/999990000000/plans/2026/units/produktbudget-55101.json": "8b62b38f39104dacc6903a88d8c8a7f93dcffea66052b308a671a7e78acc5ae6",
    "v1/budget/999990000000/plans/2026/units/produktgruppe-111.json": "e530d9bf128e028173ca13070238498137feffb0f056f08368127f8922194e88",
    "v1/budget/999990000000/plans/2026/units/sonderbudget-900.json": "35ffe244d384b2a41e9861c10a87ac2803c633a6f7240609a87ab5289a7d46f1",
}


def _strip_unit_relation_keys(value: object) -> object:
    if isinstance(value, dict):
        is_kind = "feeds" in value and "row" in value
        is_corr = "printed_eur" in value and "corrected_eur" in value
        return {
            k: _strip_unit_relation_keys(v)
            for k, v in value.items()
            if k
            not in (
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
            and not ((is_kind or is_corr) and k == "total")
        }
    if isinstance(value, list):
        return [_strip_unit_relation_keys(v) for v in value]
    return value


def test_unsupplemented_release_freeze_matches_baseline_hashes(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Req 5 / L1: unsupplemented frozen answers stay byte-identical to the pre-change baseline."""
    import hashlib

    ars = sample_release.release.ars
    out_dir = tmp_path / "api"
    written = freeze_release(sample_release, out_dir, spec_path=haushalt_openapi_spec)
    actual: dict[str, str] = {}
    for path in written:
        rel = path.relative_to(out_dir).as_posix()
        stripped = _strip_unit_relation_keys(json.loads(path.read_bytes()))
        re_encoded = (
            json.dumps(stripped, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        ).encode("utf-8")
        actual[rel] = hashlib.sha256(re_encoded).hexdigest()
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
    assert additive_rels.issubset(actual)
    assert {k: v for k, v in actual.items() if k not in additive_rels} == (
        _UNSUPPLEMENTED_BASELINE_SHA256
    )


def test_freeze_rejects_row_without_block_and_leaves_out_dir_untouched(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Requirement 5: a row without a statutory block aborts freeze before writing anything."""
    bad_amount = replace(sample_release.amounts[0], position=999, row_no=99)
    bad_release = replace(sample_release, amounts=(*sample_release.amounts, bad_amount))
    out_dir = tmp_path / "api"

    with pytest.raises(ValueError, match="No statutory block"):
        freeze_release(bad_release, out_dir, spec_path=haushalt_openapi_spec)
    assert not out_dir.exists()

    # Also verify _verify_answer_blocks rejects a kind or amend correction missing block.
    from haushalt.freeze import _verify_answer_blocks

    with pytest.raises(ValueError, match="missing a valid statutory block"):
        _verify_answer_blocks(
            [
                (
                    "getLens",
                    "/v1/budget/999990000000/plans/2026/lenses/task",
                    {"nodes": [{"id": "root", "kinds": [{"row": 1, "label": "Steuern"}]}]},
                )
            ],
            profile=SCHLESWIG_HOLSTEIN,
        )
    with pytest.raises(ValueError, match="missing a valid statutory block"):
        _verify_answer_blocks(
            [
                (
                    "getPlan",
                    "/v1/budget/999990000000/plans/2026",
                    {"document": {"corrections": [{"kind": "amend", "row": 1}]}},
                )
            ],
            profile=SCHLESWIG_HOLSTEIN,
        )


def test_plan_and_accounts_name_shared_kinds_identically(
    sample_release: PublishedRelease,
) -> None:
    """Requirements 1 & 2: plan and annual accounts emit identical block/plain/slug metadata."""
    from datetime import UTC, datetime

    from haushalt.answers import (
        ACCOUNTS_UNIT_SLUG,
        AmountRow,
        DocumentRow,
        UnitRow,
        get_accounts,
        get_lens,
    )

    ars = sample_release.release.ars
    sha_acc = "f" * 64
    acc_doc = DocumentRow(
        plan_year=2024,
        kind="annual_accounts",
        title="Jahresabschluss 2024",
        official_url="https://example.invalid/ja-2024.pdf",
        sha256=sha_acc,
        pages=10,
        fetched_at=datetime(2025, 6, 1, tzinfo=UTC),
        tables=1,
        held_back=0,
    )
    acc_unit = UnitRow(
        plan_year=2024,
        slug=ACCOUNTS_UNIT_SLUG,
        parent_slug=None,
        level="Jahresabschluss",
        key=None,
        code=None,
        name="Jahresabschluss 2024",
        is_whole_budget=True,
    )
    acc_rows = (
        AmountRow(
            ars=ars,
            plan_year=2024,
            statement="result",
            unit_slug=ACCOUNTS_UNIT_SLUG,
            part=1,
            position=1,
            row_no=1,
            item_no=None,
            breakdown=None,
            is_total=False,
            account_groups=("40",),
            label="Steuern und ähnliche Abgaben",
            column_no=3,
            kind="result",
            fiscal_year=2024,
            amount_eur=1000,
            check_status="exact",
            document_sha256=sha_acc,
            page=2,
        ),
        AmountRow(
            ars=ars,
            plan_year=2024,
            statement="result",
            unit_slug=ACCOUNTS_UNIT_SLUG,
            part=1,
            position=2,
            row_no=11,
            item_no=None,
            breakdown=None,
            is_total=False,
            account_groups=("50",),
            label="Personalaufwendungen",
            column_no=3,
            kind="result",
            fiscal_year=2024,
            amount_eur=800,
            check_status="exact",
            document_sha256=sha_acc,
            page=2,
        ),
        AmountRow(
            ars=ars,
            plan_year=2024,
            statement="result",
            unit_slug=ACCOUNTS_UNIT_SLUG,
            part=1,
            position=3,
            row_no=19,
            item_no=None,
            breakdown=None,
            is_total=False,
            account_groups=("46",),
            label="Finanzerträge",
            column_no=3,
            kind="result",
            fiscal_year=2024,
            amount_eur=50,
            check_status="exact",
            document_sha256=sha_acc,
            page=2,
        ),
        AmountRow(
            ars=ars,
            plan_year=2024,
            statement="result",
            unit_slug=ACCOUNTS_UNIT_SLUG,
            part=1,
            position=4,
            row_no=20,
            item_no=None,
            breakdown=None,
            is_total=False,
            account_groups=("55",),
            label="Zinsen und sonstige Finanzaufwendungen",
            column_no=3,
            kind="result",
            fiscal_year=2024,
            amount_eur=-30,
            check_status="exact",
            document_sha256=sha_acc,
            page=2,
        ),
    )
    # Also add financial rows 20 and 21 to a leaf in plan 2026 to compare plan vs accounts directly.
    plan_fin_rows = (
        replace(
            sample_release.amounts[0],
            position=90,
            row_no=20,
            is_total=False,
            label="Finanzerträge",
            amount_eur=50,
        ),
        replace(
            sample_release.amounts[0],
            position=91,
            row_no=21,
            is_total=False,
            label="Zinsen und sonstige Finanzaufwendungen",
            amount_eur=30,
        ),
    )
    combined = replace(
        sample_release,
        documents=(*sample_release.documents, acc_doc),
        units=(*sample_release.units, acc_unit),
        amounts=(*sample_release.amounts, *plan_fin_rows, *acc_rows),
    )

    tree = get_lens(combined, ars, 2026, "task")
    accounts = get_accounts(combined, ars, 2024)

    plan_by_row = {k["row"]: k for k in tree["nodes"][0]["kinds"]}
    acc_by_row = {k["row"]: k for k in accounts["result"]}
    shared_keys = ("block", "total", "plain_de", "plain_en", "slug_de", "slug_en")
    for plan_row, acc_row in ((1, 1), (11, 11), (20, 19), (21, 20)):
        assert {k: plan_by_row[plan_row][k] for k in shared_keys} == {
            k: acc_by_row[acc_row][k] for k in shared_keys
        }


def test_freeze_cli_exits_1_with_sentence_on_unknown_state(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """M1: haushalt.freeze selects the state exclusively via --instance (no --state bypass)."""
    inst_dir = tmp_path / "inst"
    inst_dir.mkdir()
    (inst_dir / "instance.toml").write_text(
        'state = "BY"\n'
        'root_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    code_inst = main(
        ["--release", "latest", "--out", str(tmp_path / "out"), "--instance", str(inst_dir)]
    )
    captured_inst = capsys.readouterr()
    assert code_inst == 1
    assert captured_inst.out == ""
    assert captured_inst.err.startswith("error:")
    assert "'BY'" in captured_inst.err
    assert "SH" in captured_inst.err

    # --state is not a second way to name the state beside instance.toml, and --instance is required.
    with pytest.raises(SystemExit) as state_exit:
        main(["--release", "latest", "--out", str(tmp_path / "out"), "--state", "BW"])
    assert state_exit.value.code == 2
    with pytest.raises(SystemExit) as missing_exit:
        main(["--release", "latest", "--out", str(tmp_path / "out")])
    assert missing_exit.value.code == 2
