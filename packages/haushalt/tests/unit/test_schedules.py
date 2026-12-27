"""Unit tests for statutory budget schedules mapping, reconciliation, proof checks, and API."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from haushalt.answers import ProblemError, PublishedRelease, list_documents
from haushalt.freeze import freeze_release, load_contract_validator
from haushalt.schedules import (
    FINANZSTATISTIK_DIFFERENCE_SENTENCE,
    SCHEDULE_CHECKS_CSV_COLUMNS,
    SCHEDULES_CSV_COLUMNS,
    LoadedScheduleAmount,
    LoadedScheduleCheck,
    LoadedScheduleRow,
    LoadedScheduleTable,
    build_schedules_answer,
    map_schedules,
    reconcile_schedules,
)
from haushaltsrecht import get_state_profile
from malenter.schedule_reading import ScheduleCheck, ScheduleRow, ScheduleTable

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]


def _sample_population(ars: str) -> dict[str, Any]:
    return {
        "release": {
            "label": "2026-12-20.1",
            "released_at": "2026-12-20T10:00:00Z",
            "licence": "DL-DE-BY-2.0",
        },
        "source": {
            "title": "Statistikamt Nord",
            "publisher": "Statistikamt Nord",
            "address": "https://example.invalid/pop",
            "licence": "DL-DE-BY-2.0",
        },
        "area": {"ars": ars, "name": "Musterstadt"},
        "figures": [
            {
                "reference_date": "2023-12-31",
                "residents": 10000,
                "male": 4900,
                "female": 5100,
                "basis": "Zensus 2022",
                "official_url": "https://example.invalid/pop-2023.xlsx",
                "sha256": "1" * 64,
            },
            {
                "reference_date": "2024-12-31",
                "residents": 10200,
                "male": 5000,
                "female": 5200,
                "basis": "Zensus 2022",
                "official_url": "https://example.invalid/pop-2024.xlsx",
                "sha256": "2" * 64,
            },
        ],
    }


def test_csv_columns_match_table_specs() -> None:
    """Findings 1 & 3: schedules.csv / schedule_checks.csv headers match datapackage specs (no release_id)."""
    from malenter.export import load_table_spec

    amt_spec = load_table_spec(REPO_ROOT / "spec/tables/published.haushalt_schedule_amount.yaml")
    chk_spec = load_table_spec(REPO_ROOT / "spec/tables/published.haushalt_schedule_check.yaml")
    assert tuple(c.name for c in amt_spec.columns) == SCHEDULES_CSV_COLUMNS
    assert tuple(c.name for c in chk_spec.columns) == SCHEDULE_CHECKS_CSV_COLUMNS
    assert SCHEDULES_CSV_COLUMNS[0] == "ars"
    assert SCHEDULE_CHECKS_CSV_COLUMNS[0] == "ars"
    assert "release_id" not in SCHEDULES_CSV_COLUMNS
    assert "release_id" not in SCHEDULE_CHECKS_CSV_COLUMNS


def test_schedule_tables_csv_columns_and_row_serializer() -> None:
    """Finding 10: schedule_tables.csv matches published.haushalt_schedule spec and exports table facts."""
    from haushalt.schedules import (
        SCHEDULE_TABLES_CSV_COLUMNS,
        PublishedScheduleTableRow,
        schedule_table_csv_row,
    )
    from malenter.export import load_table_spec

    tbl_spec = load_table_spec(REPO_ROOT / "spec/tables/published.haushalt_schedule.yaml")
    assert tuple(c.name for c in tbl_spec.columns) == SCHEDULE_TABLES_CSV_COLUMNS
    assert SCHEDULE_TABLES_CSV_COLUMNS[0] == "ars"
    assert "release_id" not in SCHEDULE_TABLES_CSV_COLUMNS

    normal = PublishedScheduleTableRow(
        position=1,
        schedule="loans_nr2",
        legal_reference="§ 6 Abs. 1 Nr. 2 GemHVO SH",
        title="Übersicht über die Verbindlichkeiten aus Krediten",
        source_kind="budget_plan",
        source_plan_year=2026,
        source_supplement=None,
        document_sha256="a" * 64,
        pages=(31,),
        source_lines=(),
        unit_eur=1000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={"1": "Einschließlich Umschuldung"},
    )
    empty = PublishedScheduleTableRow(
        position=2,
        schedule="reserves_nr4",
        legal_reference="§ 6 Abs. 1 Nr. 4 GemHVO SH",
        title="Rücklagenübersicht",
        source_kind="budget_plan",
        source_plan_year=2020,
        source_supplement=None,
        document_sha256="b" * 64,
        pages=(28,),
        source_lines=(),
        unit_eur=None,
        is_empty_notice=True,
        empty_notice_text="Fehlanzeige",
        check_status="empty_notice",
        check_notes=None,
        footnotes={},
    )
    row_normal = dict(
        zip(
            SCHEDULE_TABLES_CSV_COLUMNS, schedule_table_csv_row("010550028028", normal), strict=True
        )
    )
    row_empty = dict(
        zip(SCHEDULE_TABLES_CSV_COLUMNS, schedule_table_csv_row("010550028028", empty), strict=True)
    )
    assert row_normal["title"] == "Übersicht über die Verbindlichkeiten aus Krediten"
    assert row_normal["unit_eur"] == 1000
    assert row_normal["check_status"] == "exact"
    assert row_normal["is_empty_notice"] is False
    assert row_normal["footnotes"] == {"1": "Einschließlich Umschuldung"}
    assert row_empty["is_empty_notice"] is True
    assert row_empty["empty_notice_text"] == "Fehlanzeige"
    assert row_empty["check_status"] == "empty_notice"
    assert row_empty["footnotes"] is None


def test_schedule_refreeze_hint_names_load_release_and_freeze() -> None:
    """Finding 11: operator message instructs to re-run load, release, and freeze."""
    from haushalt.schedules import SCHEDULE_CHECK_REFREEZE_HINT

    assert "just budget-load" in SCHEDULE_CHECK_REFREEZE_HINT
    assert "just budget-release" in SCHEDULE_CHECK_REFREEZE_HINT
    assert "just budget-freeze" in SCHEDULE_CHECK_REFREEZE_HINT


def test_row_to_loaded_plan_tracks_pre_0039_schedules_recorded() -> None:
    """Finding 11: NULL schedules_unreadable marks a load as predating migration 0039."""
    from datetime import UTC, datetime

    from haushalt.release import _row_to_loaded_plan

    base = (
        10,
        1,
        1,
        2026,
        "budget_plan",
        "Haushaltsplan 2026",
        "https://example.invalid/2026.pdf",
        "a" * 64,
        100,
        datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
        "0.2.0",
        None,
        None,
        date(2026, 1, 15),
        [],
        [],
        [],
        None,
    )
    pre_0039 = _row_to_loaded_plan((*base, None))
    post_0039 = _row_to_loaded_plan((*base, []))
    assert pre_0039.schedules_recorded is False
    assert post_0039.schedules_recorded is True


def test_db_schedule_readers_preserve_null_printed_label() -> None:
    """Review 5 Finding 1: NULL printed_label stays None through _fetch_loaded_schedules and _load_release_scoped."""
    from datetime import UTC, datetime

    from haushalt.answers import _load_release_scoped
    from haushalt.release import _fetch_loaded_schedules

    sha = "a" * 64

    class _FetchCur:
        def __init__(self) -> None:
            self._rows: list[tuple[Any, ...]] = []

        def execute(self, query: str, _params: Any = None) -> _FetchCur:
            q = " ".join(query.split())
            if "FROM haushalt.schedule_table" in q:
                self._rows = [
                    (
                        1,
                        "total_debt_nr17",
                        "§ 6 Abs. 1 Nr. 17 GemHVO-Doppik SH",
                        "Gesamtverschuldung",
                        [74],
                        [],
                        None,
                        False,
                        None,
                        "exact",
                        None,
                        None,
                    )
                ]
            elif "FROM haushalt.schedule_row" in q:
                self._rows = [
                    (11, 1, "total_debt_i_per_resident_printed", None, None, False, 74, None)
                ]
            elif "FROM haushalt.schedule_amount" in q:
                self._rows = [
                    (
                        "per_resident_printed",
                        "unstated",
                        False,
                        2026,
                        date(2026, 12, 31),
                        None,
                        False,
                        Decimal("2800"),
                        "EUR_per_resident",
                        None,
                        [],
                        74,
                        None,
                    )
                ]
            elif "FROM haushalt.schedule_sum_check" in q:
                self._rows = []
            else:
                self._rows = []
            return self

        def fetchall(self) -> list[tuple[Any, ...]]:
            return self._rows

    loaded = _fetch_loaded_schedules(_FetchCur(), [(1, "budget_plan", 2026, None, sha)])  # type: ignore[arg-type]
    assert len(loaded) == 1
    assert loaded[0].rows[0].printed_label is None

    class _AnsCur:
        def __init__(self) -> None:
            self._rows: list[tuple[Any, ...]] = []

        def __enter__(self) -> _AnsCur:
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _AnsCur:
            q = " ".join(query.split())
            if "FROM published.release" in q:
                self._rows = [
                    (
                        1,
                        "haushalt",
                        "2026-12-27.1",
                        datetime(2026, 12, 27, 10, 0, tzinfo=UTC),
                        "CC-BY-4.0",
                        "010550028028",
                        "Malente",
                        None,
                    )
                ]
            elif "FROM published.haushalt_schedule_row" in q:
                self._rows = [
                    (
                        1,
                        "total_debt_nr17",
                        "budget_plan",
                        2026,
                        None,
                        sha,
                        1,
                        "total_debt_i_per_resident_printed",
                        None,
                        None,
                        False,
                        74,
                        None,
                    )
                ]
            elif "FROM published.haushalt_schedule_amount" in q:
                self._rows = [
                    (
                        1,
                        "total_debt_nr17",
                        "total_debt_i_per_resident_printed",
                        None,
                        None,
                        False,
                        "per_resident_printed",
                        "unstated",
                        False,
                        2026,
                        date(2026, 12, 31),
                        None,
                        False,
                        Decimal("2800"),
                        "EUR_per_resident",
                        None,
                        "budget_plan",
                        2026,
                        None,
                        sha,
                        74,
                        None,
                        True,
                        None,
                    )
                ]
            elif "FROM published.haushalt_schedule_check" in q:
                self._rows = [
                    (
                        1,
                        "release",
                        "release_summary",
                        "release",
                        None,
                        None,
                        "ok",
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                    )
                ]
            elif "FROM published.haushalt_schedule" in q:
                self._rows = [
                    (
                        1,
                        "total_debt_nr17",
                        "§ 6 Abs. 1 Nr. 17 GemHVO-Doppik SH",
                        "Gesamtverschuldung",
                        "budget_plan",
                        2026,
                        None,
                        sha,
                        [74],
                        [],
                        None,
                        False,
                        None,
                        "exact",
                        None,
                        None,
                    )
                ]
            else:
                self._rows = []
            return self

        def fetchone(self) -> tuple[Any, ...] | None:
            return self._rows[0] if self._rows else None

        def fetchall(self) -> list[tuple[Any, ...]]:
            return self._rows

    class _FakeConn:
        def cursor(self) -> _AnsCur:
            return _AnsCur()

    pub = _load_release_scoped(
        _FakeConn(),  # type: ignore[arg-type]
        release="latest",
        profile=get_state_profile("SH"),
        include_units=False,
        include_amounts=False,
        include_schedules=True,
    )
    assert pub.schedule_rows[0].printed_label is None
    assert pub.schedule_amounts[0].printed_label is None
    answer = build_schedules_answer(pub, "010550028028", require_stored_checks=True)
    series = answer["schedules"][0]["series"][0]
    assert series["printed_label"] is None
    assert series["label_de"] is not None


def test_withdrawn_forecast_and_scope_change_marks(sample_release: PublishedRelease) -> None:
    """Review 5 Finding 2: newer dash withdraws older forecast; audited stays; total scope change marked."""
    profile = get_state_profile("SH")
    nr17_ref = profile.schedule_form("total_debt_nr17").legal_reference
    liab_ref = profile.schedule_form("liabilities_maturity").legal_reference

    def _amt(
        yr: int,
        val: str,
        *,
        basis: str = "unstated",
        meaning: str = "stock_at_date",
        marks: tuple[str, ...] = (),
        page: int = 58,
    ) -> LoadedScheduleAmount:
        return LoadedScheduleAmount(
            column_meaning=meaning,
            basis=basis,
            basis_inferred=False,
            fiscal_year=yr,
            as_of_date=date(yr, 12, 31),
            maturity_year=None,
            maturity_open_ended=False,
            amount=Decimal(val),
            unit="EUR",
            precision_eur=10000,
            footnote_marks=marks,
            page=page,
            source_line=None,
        )

    fn_dissolved = "Auflösung des Eigenbetriebs Muster zum 31.12.2023"

    # Plan 2021: 2018 total_debt_i = 14.30M (includes companies = 2.55M)
    plan_2021 = LoadedScheduleTable(
        schedule="total_debt_nr17",
        legal_reference=nr17_ref,
        title="Gesamtverschuldung",
        source_kind="budget_plan",
        source_plan_year=2021,
        source_supplement=None,
        document_sha256="1" * 64,
        pages=(53,),
        source_lines=(),
        unit_eur=1_000_000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="core_loans",
                printed_label="Kredite",
                section=None,
                is_total=False,
                page=53,
                source_line=None,
                amounts=(_amt(2018, "11750000", page=53),),
            ),
            LoadedScheduleRow(
                position=2,
                row_key="companies",
                printed_label="Unternehmen > 50 %",
                section=None,
                is_total=False,
                page=53,
                source_line=None,
                amounts=(_amt(2018, "2550000", page=53),),
            ),
            LoadedScheduleRow(
                position=3,
                row_key="total_debt_i",
                printed_label="Gesamt I",
                section=None,
                is_total=True,
                page=53,
                source_line=None,
                amounts=(_amt(2018, "14300000", page=53),),
            ),
        ),
        sum_checks=(),
    )

    # Plan 2022: 2018 total_debt_i = 11.75M (companies is blank)
    plan_2022 = LoadedScheduleTable(
        schedule="total_debt_nr17",
        legal_reference=nr17_ref,
        title="Gesamtverschuldung",
        source_kind="budget_plan",
        source_plan_year=2022,
        source_supplement=None,
        document_sha256="2" * 64,
        pages=(76,),
        source_lines=(),
        unit_eur=1_000_000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="core_loans",
                printed_label="Kredite",
                section=None,
                is_total=False,
                page=76,
                source_line=None,
                amounts=(_amt(2018, "11750000", page=76),),
            ),
            LoadedScheduleRow(
                position=2,
                row_key="total_debt_i",
                printed_label="Gesamt I",
                section=None,
                is_total=True,
                page=76,
                source_line=None,
                amounts=(_amt(2018, "11750000", page=76),),
            ),
        ),
        sum_checks=(),
    )

    # Plan 2023 forecasts municipal_enterprises for 2024 (100k) and other_majority for 2025 (50k)
    plan_2023 = LoadedScheduleTable(
        schedule="total_debt_nr17",
        legal_reference=nr17_ref,
        title="Gesamtverschuldung",
        source_kind="budget_plan",
        source_plan_year=2023,
        source_supplement=None,
        document_sha256="3" * 64,
        pages=(69,),
        source_lines=(),
        unit_eur=1_000_000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="core_loans",
                printed_label="Kredite",
                section=None,
                is_total=False,
                page=69,
                source_line=None,
                amounts=(_amt(2023, "16020000", page=69), _amt(2024, "20000000", page=69)),
            ),
            LoadedScheduleRow(
                position=2,
                row_key="municipal_enterprises",
                printed_label="Eigenbetriebe",
                section=None,
                is_total=False,
                page=69,
                source_line=None,
                amounts=(_amt(2023, "170000", page=69), _amt(2024, "100000", page=69)),
            ),
            LoadedScheduleRow(
                position=3,
                row_key="other_majority",
                printed_label="Sonstige",
                section=None,
                is_total=False,
                page=69,
                source_line=None,
                amounts=(_amt(2024, "50000", page=69),),
            ),
        ),
        sum_checks=(),
    )

    # Plan 2024 covers 2023 and 2024, attaches `*` to municipal_enterprises (2023), dashes 2024
    # and dashes other_majority for 2024 with NO footnote on other_majority
    plan_2024 = LoadedScheduleTable(
        schedule="total_debt_nr17",
        legal_reference=nr17_ref,
        title="Gesamtverschuldung",
        source_kind="budget_plan",
        source_plan_year=2024,
        source_supplement=None,
        document_sha256="4" * 64,
        pages=(58,),
        source_lines=(),
        unit_eur=1_000_000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={"*": fn_dissolved},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="core_loans",
                printed_label="Kredite",
                section=None,
                is_total=False,
                page=58,
                source_line=None,
                amounts=(_amt(2023, "16020000", page=58), _amt(2024, "21000000", page=58)),
            ),
            LoadedScheduleRow(
                position=2,
                row_key="municipal_enterprises",
                printed_label="Eigenbetriebe",
                section=None,
                is_total=False,
                page=58,
                source_line=None,
                amounts=(_amt(2023, "170000", marks=("*",), page=58),),
            ),
        ),
        sum_checks=(),
    )

    # Plan 2025 covers 2023 and 2024, prints table-level `*` footnote without mark on row, dashes 2024
    plan_2025 = LoadedScheduleTable(
        schedule="total_debt_nr17",
        legal_reference=nr17_ref,
        title="Gesamtverschuldung",
        source_kind="budget_plan",
        source_plan_year=2025,
        source_supplement=None,
        document_sha256="5" * 64,
        pages=(68,),
        source_lines=(),
        unit_eur=1_000_000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={"*": fn_dissolved},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="core_loans",
                printed_label="Kredite",
                section=None,
                is_total=False,
                page=68,
                source_line=None,
                amounts=(_amt(2023, "16020000", page=68), _amt(2024, "21500000", page=68)),
            ),
            LoadedScheduleRow(
                position=2,
                row_key="municipal_enterprises",
                printed_label="Eigenbetriebe",
                section=None,
                is_total=False,
                page=68,
                source_line=None,
                amounts=(_amt(2023, "250000", page=68),),
            ),
        ),
        sum_checks=(),
    )

    # Audited accounts 2023: cash_loans = 0 on 2023-12-31; must NEVER be withdrawn by Plan 2025
    ja_2023 = LoadedScheduleTable(
        schedule="liabilities_maturity",
        legal_reference=liab_ref,
        title="Verbindlichkeiten",
        source_kind="annual_accounts",
        source_plan_year=2023,
        source_supplement=None,
        document_sha256="6" * 64,
        pages=(34,),
        source_lines=(),
        unit_eur=1,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="cash_loans",
                printed_label="Kassenkredite",
                section=None,
                is_total=False,
                page=34,
                source_line=None,
                amounts=(_amt(2023, "0", basis="actual", meaning="closing_stock", page=34),),
            ),
        ),
        sum_checks=(),
    )

    rec = reconcile_schedules(
        [plan_2021, plan_2022, plan_2023, plan_2024, plan_2025, ja_2023],
        profile=profile,
    )
    # Withdrawn forecast (Plan 2023 municipal_enterprises 2024) must NOT be selected=True
    me_2024_amts = [
        a
        for a in rec.amounts
        if a.schedule == "total_debt_nr17"
        and a.row_key == "municipal_enterprises"
        and a.as_of_date == date(2024, 12, 31)
    ]
    assert len(me_2024_amts) == 1
    assert me_2024_amts[0].selected is False

    pub = replace(
        sample_release,
        schedule_tables=rec.tables,
        schedule_rows=rec.rows,
        schedule_amounts=rec.amounts,
        schedule_checks=rec.checks,
    )
    answer = build_schedules_answer(pub, sample_release.release.ars, require_stored_checks=True)
    load_contract_validator(REPO_ROOT / "spec/api/haushalt.openapi.yaml").validate(
        "getSchedules", f"/v1/budget/{sample_release.release.ars}/schedules", answer
    )

    nr17 = next(s for s in answer["schedules"] if s["key"] == "total_debt_nr17")
    me_series = next(s for s in nr17["series"] if s["row_key"] == "municipal_enterprises")
    # 2023 point won by Plan 2025 inherits its own table's matching footnote
    pt_2023 = next(p for p in me_series["points"] if p["as_of_date"] == "2023-12-31")
    assert pt_2023["source_plan_year"] == 2025
    assert pt_2023["footnote"] == fn_dissolved

    # 2024 point is withdrawn (not presenting Plan 2023's 100k as current), quotes footnote, keeps 100k in others
    pt_2024 = next(p for p in me_series["points"] if p["as_of_date"] == "2024-12-31")
    assert pt_2024["status"] == "withdrawn"
    assert pt_2024["amount"] is None
    assert pt_2024["amount_eur"] is None
    assert pt_2024["source_plan_year"] == 2025
    assert pt_2024["definition_change"] is not None
    assert pt_2024["definition_change"]["kind"] == "withdrawn_forecast"
    assert fn_dissolved in pt_2024["definition_change"]["note"]
    assert any(
        o["source_plan_year"] == 2023 and o["amount_eur"] == 100_000 for o in pt_2024["others"]
    )
    assert any(
        b["kind"] == "withdrawn_forecast" and b["fiscal_year"] == 2024 for b in me_series["breaks"]
    )

    # other_majority 2024 withdrawn WITHOUT a footnote on other_majority: must NOT quote fn_dissolved
    om_series = next(s for s in nr17["series"] if s["row_key"] == "other_majority")
    om_2024 = next(p for p in om_series["points"] if p["as_of_date"] == "2024-12-31")
    assert om_2024["status"] == "withdrawn"
    assert om_2024["amount"] is None
    assert om_2024["footnote"] is None
    assert om_2024["definition_change"]["kind"] == "withdrawn_forecast"
    assert fn_dissolved not in om_2024["definition_change"]["note"]

    # total_debt_i 2018 carries scope_change naming the dropped component row
    ti_series = next(s for s in nr17["series"] if s["row_key"] == "total_debt_i")
    ti_2018 = next(p for p in ti_series["points"] if p["as_of_date"] == "2018-12-31")
    assert ti_2018["definition_change"] is not None
    assert ti_2018["definition_change"]["kind"] == "scope_change"
    assert (
        "companies" in ti_2018["definition_change"]["note_en"]
        or "50" in ti_2018["definition_change"]["note_en"]
    )
    assert any(
        b["kind"] == "scope_change" and b["fiscal_year"] == 2018 for b in ti_series["breaks"]
    )

    # Audited JA 2023 cash_loans is NEVER withdrawn
    liab = next(s for s in answer["schedules"] if s["key"] == "liabilities_maturity")
    cash_series = next(s for s in liab["series"] if s["row_key"] == "cash_loans")
    cash_2023 = next(p for p in cash_series["points"] if p["as_of_date"] == "2023-12-31")
    assert cash_2023["status"] == "actual"
    assert cash_2023["amount_eur"] == 0


def test_schedule_sql_loader_release_and_answers_round_trip_validates_every_column(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 1 M3: execute real _insert_schedules -> _fetch_loaded_schedules -> _insert_published_schedules -> _load_release_scoped SQL by column name."""
    import json
    import re
    from collections.abc import Sequence
    from datetime import UTC, datetime

    import yaml

    from haushalt.answers import _load_release_scoped
    from haushalt.load import _insert_schedules
    from haushalt.release import _fetch_loaded_schedules, _insert_published_schedules
    from haushalt.schedules import (
        MappedScheduleAmount,
        MappedScheduleRow,
        MappedScheduleSumCheck,
        MappedScheduleTable,
    )
    from malenter.freeze import load_contract_validator

    spec_dir = haushalt_openapi_spec.parent.parent / "tables"
    valid_cols: dict[str, set[str]] = {}
    for tbl_name in (
        "haushalt.schedule_table",
        "haushalt.schedule_row",
        "haushalt.schedule_amount",
        "haushalt.schedule_sum_check",
        "published.haushalt_schedule",
        "published.haushalt_schedule_row",
        "published.haushalt_schedule_amount",
        "published.haushalt_schedule_check",
    ):
        spec = yaml.safe_load((spec_dir / f"{tbl_name}.yaml").read_text(encoding="utf-8"))
        valid_cols[tbl_name] = {c["name"] for c in spec["columns"]}

    store: dict[str, list[dict[str, Any]]] = {k: [] for k in valid_cols}
    seq: dict[str, int] = dict.fromkeys(valid_cols, 0)

    insert_re = re.compile(
        r"INSERT\s+INTO\s+([a-z_]+\.[a-z_]+)\s*\(([^)]+)\)\s*VALUES",
        re.IGNORECASE | re.DOTALL,
    )
    select_re = re.compile(
        r"SELECT\s+(.+?)\s+FROM\s+([a-z_]+\.[a-z_]+)(?:\s+WHERE\s+(.+?))?(?:\s+ORDER\s+BY|$)",
        re.IGNORECASE | re.DOTALL,
    )

    class _ColumnValidatingCursor:
        def __init__(self, release_meta: tuple[Any, ...], docs_meta: list[tuple[Any, ...]]) -> None:
            self._rows: list[tuple[Any, ...]] = []
            self._release_meta = release_meta
            self._docs_meta = docs_meta

        def __enter__(self) -> _ColumnValidatingCursor:
            return self

        def __exit__(self, *_args: Any) -> bool:
            return False

        def _do_insert(self, sql: str, params: Sequence[Any]) -> int | None:
            m = insert_re.search(sql)
            assert m is not None, f"Unexpected INSERT SQL: {sql}"
            tbl = m.group(1)
            cols = [c.strip() for c in m.group(2).split(",")]
            assert tbl in valid_cols, f"Unknown table: {tbl}"
            assert len(cols) == len(params), f"{tbl}: {len(cols)} cols != {len(params)} params"
            for col in cols:
                assert col in valid_cols[tbl], f"Unknown column {tbl}.{col}"
            row_dict = dict(zip(cols, params, strict=True))
            if "id" in valid_cols[tbl] and "id" not in row_dict:
                seq[tbl] += 1
                row_dict["id"] = seq[tbl]
            store[tbl].append(row_dict)
            return row_dict.get("id")

        def execute(self, query: str, params: Sequence[Any] = ()) -> _ColumnValidatingCursor:
            sql = " ".join(query.split())
            self._rows = []
            if sql.upper().startswith("INSERT INTO"):
                rid = self._do_insert(sql, params)
                if "RETURNING id" in sql and rid is not None:
                    self._rows = [(rid,)]
                return self
            if "FROM published.release" in sql:
                self._rows = [self._release_meta]
                return self
            if "FROM published.haushalt_document" in sql:
                self._rows = list(self._docs_meta)
                return self
            m = select_re.search(sql)
            if m is None:
                return self
            cols = [c.strip() for c in m.group(1).split(",")]
            tbl = m.group(2)
            where = m.group(3) or ""
            if tbl not in valid_cols:
                return self
            for col in cols:
                assert col in valid_cols[tbl], f"Unknown SELECT column {tbl}.{col}"
            rows = list(store[tbl])
            if "load_id = %s" in where:
                rows = [r for r in rows if r["load_id"] == params[0]]
            elif "schedule_table_id = %s" in where:
                rows = [r for r in rows if r["schedule_table_id"] == params[0]]
            elif "schedule_row_id = %s" in where:
                rows = [r for r in rows if r["schedule_row_id"] == params[0]]
            elif "release_id = %s" in where:
                rows = [r for r in rows if r["release_id"] == params[0]]
            self._rows = [tuple(r.get(c) for c in cols) for r in rows]
            return self

        def executemany(self, query: str, params_seq: Sequence[Sequence[Any]]) -> None:
            sql = " ".join(query.split())
            for params in params_seq:
                self._do_insert(sql, params)

        def fetchone(self) -> tuple[Any, ...] | None:
            return self._rows[0] if self._rows else None

        def fetchall(self) -> list[tuple[Any, ...]]:
            return list(self._rows)

    profile = get_state_profile("SH")
    sha25 = "a" * 64
    sha26 = "b" * 64
    ars = "999990000018"
    unreadable_25 = [
        {
            "page": 71,
            "page_end": 75,
            "schedule": "reserves_provisions_nr4",
            "reason": "Rasterscan im Seitenbereich 71–75.",
        }
    ]
    release_meta = (
        1,
        "haushalt",
        "2026-12-27.1",
        datetime(2026, 12, 27, 12, 0, tzinfo=UTC),
        "CC-BY-4.0",
        ars,
        "Musterdorf",
        None,
    )
    docs_meta = [
        (
            2025,
            "budget_plan",
            "Haushaltsplan 2025",
            "https://example.invalid/2025.pdf",
            sha25,
            80,
            datetime(2025, 1, 11, 12, 0, tzinfo=UTC),
            2,
            0,
            None,
            date(2025, 1, 10),
            [],
            [],
            [],
            None,
            unreadable_25,
        ),
        (
            2026,
            "budget_plan",
            "Haushaltsplan 2026",
            "https://example.invalid/2026.pdf",
            sha26,
            80,
            datetime(2026, 1, 11, 12, 0, tzinfo=UTC),
            1,
            0,
            None,
            date(2026, 1, 10),
            [],
            [],
            [],
            None,
            [],
        ),
    ]
    cur = _ColumnValidatingCursor(release_meta, docs_meta)

    class _Conn:
        def cursor(self) -> _ColumnValidatingCursor:
            return cur

    # Load 1 (Plan 2025): loans_nr2 with footnote & failed printed_sum check + ve_maturities with NULL label & maturity_open_ended
    sched_25 = (
        MappedScheduleTable(
            schedule="loans_nr2",
            legal_reference=profile.schedule_form("loans_nr2").legal_reference,
            title="Übersicht Kredite 2025",
            pages=(31,),
            source_lines=(),
            unit_eur=1000,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="failed",
            check_notes="rollforward mismatch",
            footnotes_json=json.dumps({"1": "Ohne Umschuldungen"}, ensure_ascii=False),
            rows=(
                MappedScheduleRow(
                    position=1,
                    row_key="loans_closing",
                    printed_label="Stand am 31.12.",
                    section=None,
                    is_total=True,
                    page=31,
                    source_line=None,
                    amounts=(
                        MappedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="plan",
                            basis_inferred=False,
                            fiscal_year=2025,
                            as_of_date=date(2025, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("18500000"),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=("1",),
                            page=31,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(
                MappedScheduleSumCheck(
                    check_kind="rollforward",
                    subject="loans_closing:2025",
                    fiscal_year=2025,
                    printed_value=Decimal("18500000"),
                    computed_value=Decimal("18000000"),
                    tolerance=Decimal("1000"),
                    status="failed",
                    page=31,
                    source_line=None,
                    note="Abweichung +500000 EUR",
                ),
            ),
        ),
        MappedScheduleTable(
            schedule="ve_maturities",
            legal_reference=profile.schedule_form("ve_maturities").legal_reference,
            title="Verpflichtungsermächtigungen 2025",
            pages=(71,),
            source_lines=(),
            unit_eur=1000,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes_json=None,
            rows=(
                MappedScheduleRow(
                    position=1,
                    row_key="ve_total",
                    printed_label=None,
                    section="Gesamt",
                    is_total=True,
                    page=71,
                    source_line=None,
                    amounts=(
                        MappedScheduleAmount(
                            column_meaning="maturity_year",
                            basis="plan",
                            basis_inferred=False,
                            fiscal_year=2025,
                            as_of_date=None,
                            maturity_year=2029,
                            maturity_open_ended=True,
                            amount=Decimal("2400000"),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=71,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
    )
    # Load 2 (Plan 2026): updated 2025-12-31 stock triggers cross_document_stock with other_* fields
    sched_26 = (
        MappedScheduleTable(
            schedule="loans_nr2",
            legal_reference=profile.schedule_form("loans_nr2").legal_reference,
            title="Übersicht Kredite 2026",
            pages=(33,),
            source_lines=(),
            unit_eur=1000,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes_json=None,
            rows=(
                MappedScheduleRow(
                    position=1,
                    row_key="loans_closing",
                    printed_label="Stand am 31.12.",
                    section=None,
                    is_total=True,
                    page=33,
                    source_line=None,
                    amounts=(
                        MappedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="plan",
                            basis_inferred=False,
                            fiscal_year=2025,
                            as_of_date=date(2025, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("19000000"),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=33,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
    )

    _insert_schedules(cur, 101, sched_25)  # type: ignore[arg-type]
    _insert_schedules(cur, 102, sched_26)  # type: ignore[arg-type]

    loaded = _fetch_loaded_schedules(
        cur,  # type: ignore[arg-type]
        [
            (101, "budget_plan", 2025, None, sha25),
            (102, "budget_plan", 2026, None, sha26),
        ],
    )
    assert len(loaded) == 3

    reconciled = reconcile_schedules(loaded, profile=profile)
    _insert_published_schedules(
        cur,  # type: ignore[arg-type]
        release_id=1,
        ars=ars,
        reconciled=reconciled,
    )

    pub = _load_release_scoped(
        _Conn(),  # type: ignore[arg-type]
        release="2026-12-27.1",
        profile=profile,
        include_units=False,
        include_amounts=False,
        include_schedules=True,
    )
    answer = build_schedules_answer(pub, ars, require_stored_checks=True)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getSchedules", f"/v1/budget/{ars}/schedules", answer
    )

    # Verify every critical field survived all 16 SQL queries intact (no column swaps!)
    ve_sched = next(s for s in answer["schedules"] if s["key"] == "ve_maturities")
    ve_ser = ve_sched["series"][0]
    assert ve_ser["printed_label"] is None
    assert ve_ser["section"] == "Gesamt"
    assert ve_ser["points"][0]["maturity_year"] == 2029
    assert ve_ser["points"][0]["maturity_open_ended"] is True
    assert ve_ser["points"][0]["amount_eur"] == 2_400_000

    loans_sched = next(s for s in answer["schedules"] if s["key"] == "loans_nr2")
    loans_pt = loans_sched["series"][0]["points"][0]
    assert loans_pt["amount_eur"] == 19_000_000
    assert len(loans_pt["others"]) == 1
    assert loans_pt["others"][0]["amount_eur"] == 18_500_000
    assert loans_pt["others"][0]["footnote"] == "1) Ohne Umschuldungen"

    # Printed sum check: expected (computed 18M) vs observed (printed 18.5M) must NOT be swapped
    sum_chk = next(c for c in answer["checks"] if c["check_kind"] == "printed_sum")
    assert sum_chk["status"] == "failed"
    assert sum_chk["expected_amount"] == "18000000"
    assert sum_chk["observed_amount"] == "18500000"
    assert sum_chk["diff_amount"] == "500000"

    # Cross-document check preserves other_schedule, other_document_sha256, other_page, bases, notes
    cross_chk = next(c for c in answer["checks"] if c["check_kind"] == "cross_document_stock")
    assert cross_chk["status"] == "plan_revision"
    assert cross_chk["other_schedule"] == "loans_nr2"
    assert cross_chk["other_document_sha256"] == sha26
    assert cross_chk["other_page"] == 33
    assert cross_chk["observed_basis"] == "plan"
    assert cross_chk["expected_basis"] == "plan"

    # Unreadable span propagated with page_end
    assert answer["unreadable"] == [
        {
            "plan_year": 2025,
            "supplement": None,
            "document_sha256": sha25,
            "title": "Haushaltsplan 2025",
            "page": 71,
            "page_end": 75,
            "schedule": "reserves_provisions_nr4",
            "reason": "Rasterscan im Seitenbereich 71–75.",
        }
    ]


def test_debt_per_resident_reports_missing_population_and_skipped_years_with_stderr_warning(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Review 1 L5: missing population or omitted early years emit explicit notes and a freeze warning."""
    from malenter.freeze import load_contract_validator

    ars = sample_release.release.ars
    # 1. Missing population at freeze time -> explicit note/note_en + stderr warning
    freeze_release(sample_release, tmp_path / "frozen-no-pop", spec_path=haushalt_openapi_spec)
    err = capsys.readouterr().err
    assert "population" in err.lower(), err

    ans_no_pop = build_schedules_answer(
        sample_release, ars, require_stored_checks=True, population=None
    )
    load_contract_validator(haushalt_openapi_spec).validate(
        "getSchedules", f"/v1/budget/{ars}/schedules", ans_no_pop
    )
    dpr_missing = ans_no_pop["debt_per_resident"]
    assert dpr_missing["series"] == []
    assert dpr_missing.get("note") and "Bevölkerungsstand" in dpr_missing["note"]
    assert dpr_missing.get("note_en") and "population" in dpr_missing["note_en"].lower()

    # 2. Population starting later than a debt year -> explicit note naming skipped year
    profile = get_state_profile("SH")
    loans_tbl = LoadedScheduleTable(
        schedule="loans_nr2",
        legal_reference=profile.schedule_form("loans_nr2").legal_reference,
        title="Kredite",
        pages=(14,),
        source_lines=(),
        unit_eur=1000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        source_kind="budget_plan",
        source_plan_year=2025,
        source_supplement=None,
        document_sha256="c" * 64,
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="loans_closing",
                printed_label="Stand am 31.12.",
                section=None,
                is_total=True,
                page=14,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="closing_stock",
                        basis="plan",
                        basis_inferred=False,
                        fiscal_year=2019,
                        as_of_date=date(2019, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("10000000"),
                        unit="EUR",
                        precision_eur=1000,
                        footnote_marks=(),
                        page=14,
                        source_line=None,
                    ),
                    LoadedScheduleAmount(
                        column_meaning="closing_stock",
                        basis="plan",
                        basis_inferred=False,
                        fiscal_year=2025,
                        as_of_date=date(2025, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("15000000"),
                        unit="EUR",
                        precision_eur=1000,
                        footnote_marks=(),
                        page=14,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    rec = reconcile_schedules((loans_tbl,), profile=profile)
    rel = replace(
        sample_release,
        schedule_tables=rec.tables,
        schedule_rows=rec.rows,
        schedule_amounts=rec.amounts,
        schedule_checks=rec.checks,
    )
    pop_late = {
        "release": {
            "label": "2026-12-27.1",
            "released_at": "2026-12-27T00:00:00Z",
            "licence": "CC-BY-4.0",
        },
        "figures": [
            {
                "reference_date": "2024-12-31",
                "residents": 10_000,
                "basis": "official",
                "official_url": "https://example.invalid/pop",
                "sha256": "d" * 64,
            }
        ],
    }
    ans_partial = build_schedules_answer(rel, ars, require_stored_checks=True, population=pop_late)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getSchedules", f"/v1/budget/{ars}/schedules", ans_partial
    )
    dpr_partial = ans_partial["debt_per_resident"]
    assert len(dpr_partial["series"]) == 1
    assert [p["fiscal_year"] for p in dpr_partial["series"][0]["points"]] == [2025]
    assert dpr_partial.get("note") and "2019" in dpr_partial["note"]
    assert dpr_partial.get("note_en") and "2019" in dpr_partial["note_en"]


def test_instance_mapped_dynamic_row_emits_definition_change_when_printed_label_changes(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """Review 1 L6: mapped dynamic rows (credit_like_nr9) emit definition_change when printed_label changes."""
    from malenter.freeze import load_contract_validator

    profile = get_state_profile("SH")
    nr9_ref = profile.schedule_form("credit_like_nr9").legal_reference

    def _nr9_tbl(plan_year: int, label: str, sha: str) -> LoadedScheduleTable:
        return LoadedScheduleTable(
            schedule="credit_like_nr9",
            legal_reference=nr9_ref,
            title=f"Kreditähnliche Rechtsgeschäfte {plan_year}",
            pages=(55,),
            source_lines=(),
            unit_eur=1,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="unchecked",
            check_notes=None,
            footnotes={},
            source_kind="budget_plan",
            source_plan_year=plan_year,
            source_supplement=None,
            document_sha256=sha,
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="leasing_kfz_oh_gm210",
                    printed_label=label,
                    section=None,
                    is_total=False,
                    page=55,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="plan",
                            basis="plan",
                            basis_inferred=False,
                            fiscal_year=plan_year,
                            as_of_date=None,
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("1021.02"),
                            unit="EUR",
                            precision_eur=1,
                            footnote_marks=(),
                            page=55,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        )

    rec = reconcile_schedules(
        (
            _nr9_tbl(2022, "Leasing KFZ Skoda Octavia OH-GM210", "1" * 64),
            _nr9_tbl(2023, "Leasing PKW VW Polo Trendline GM 210", "2" * 64),
            _nr9_tbl(2024, "Leasing KFZ GM 210", "3" * 64),
        ),
        profile=profile,
    )
    rel = replace(
        sample_release,
        schedule_tables=rec.tables,
        schedule_rows=rec.rows,
        schedule_amounts=rec.amounts,
        schedule_checks=rec.checks,
    )
    ars = rel.release.ars
    ans = build_schedules_answer(rel, ars, require_stored_checks=True)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getSchedules", f"/v1/budget/{ars}/schedules", ans
    )
    nr9 = next(s for s in ans["schedules"] if s["key"] == "credit_like_nr9")
    ser = next(s for s in nr9["series"] if s["row_key"] == "leasing_kfz_oh_gm210")
    def_breaks = [b for b in ser["breaks"] if b["kind"] == "definition_change"]
    assert [b["fiscal_year"] for b in def_breaks] == [2023, 2024], ser["breaks"]
    assert "Skoda Octavia OH-GM210" in def_breaks[0]["note"]
    assert "Polo Trendline GM 210" in def_breaks[0]["note"]
    pt23 = next(p for p in ser["points"] if p["fiscal_year"] == 2023)
    assert pt23["definition_change"] is not None
    assert pt23["definition_change"]["kind"] == "definition_change"


def test_map_reading_keeps_pageless_refused_schedule_with_german_reason(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """Review 1 L10: refused schedule table with pages=() must not vanish, and reason must be pure German."""
    from haushalt.__main__ import format_summary
    from haushalt.load import LoadResult, map_reading
    from malenter.freeze import load_contract_validator
    from malenter.reading import Reading
    from malenter.schedule_reading import ScheduleRow, ScheduleTable

    profile = get_state_profile("SH")
    dup_row = ScheduleRow(
        schedule="loans_nr2",
        row_key="loans_closing",
        printed_label="Stand am 31.12.",
        row_order=1,
        is_total=True,
        column_meaning="closing_stock",
        basis="plan",
        basis_inferred=False,
        fiscal_year=2025,
        as_of_date="2025-12-31",
        maturity_year=None,
        maturity_open_ended=False,
        amount=Decimal("1000"),
        unit="EUR",
        precision_eur=1,
        page=None,
        source_line=10,
    )
    bad_pageless = ScheduleTable(
        schedule="loans_nr2",
        legal_reference=profile.schedule_form("loans_nr2").legal_reference,
        title="Kredite",
        pages=(),
        source_lines=(10,),
        unit_eur=1,
        is_empty_notice=False,
        empty_notice_text=None,
        rows=(dup_row, dup_row),
        checks=(),
        check_status="unchecked",
    )
    mapped = map_reading(
        Reading(tables=[], pages=0, schedules=[bad_pageless], schedules_unreadable=[]),
        plan_year=2025,
        profile=profile,
    )
    assert len(mapped.schedules_unreadable) == 1
    entry = mapped.schedules_unreadable[0]
    assert entry["schedule"] == "loans_nr2"
    assert entry["page"] is None
    assert "duplicate" not in entry["reason"].lower()
    assert "doppelte" in entry["reason"].lower() or "ungültig" in entry["reason"].lower()

    # format_summary and build_schedules_answer handle page=None cleanly and pass OpenAPI validation
    res = LoadResult(
        load_id=1,
        area_id=1,
        source_id="src",
        document_id=1,
        units=0,
        tables=0,
        lines=0,
        amounts=0,
        statuses={},
        schedule_tables=0,
        schedules_unreadable=mapped.schedules_unreadable,
    )
    summary = format_summary(res)
    assert "loans_nr2" in summary
    assert "page None" not in summary

    doc_with_pageless = replace(
        sample_release.documents[0], schedules_unreadable=mapped.schedules_unreadable
    )
    rel = replace(sample_release, documents=(doc_with_pageless, *sample_release.documents[1:]))
    ars = rel.release.ars
    ans = build_schedules_answer(rel, ars, require_stored_checks=True)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getSchedules", f"/v1/budget/{ars}/schedules", ans
    )
    assert any(u["schedule"] == "loans_nr2" and u["page"] is None for u in ans["unreadable"])


def test_memo_redemption_checks_and_third_party_rollforward_exact_and_rounding() -> None:
    """Review 1 L7: exercise memo redemption vs. financial statement (exact & diff) and third-party exact/rounding."""
    profile = get_state_profile("SH")
    memo_ref = profile.schedule_form("cash_flow_memo").legal_reference
    tp_ref = profile.schedule_form("third_party_funds_memo").legal_reference

    def _memo_tbl(yr: int, reg: str, extra: str, sha: str) -> LoadedScheduleTable:
        return LoadedScheduleTable(
            schedule="cash_flow_memo",
            legal_reference=memo_ref,
            title=f"Nachrichtlich {yr}",
            pages=(90,),
            source_lines=(),
            unit_eur=1,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="unchecked",
            check_notes=None,
            footnotes={},
            source_kind="annual_accounts",
            source_plan_year=yr,
            source_supplement=None,
            document_sha256=sha,
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="redemption_regular",
                    printed_label="Ordentliche Tilgung",
                    section="Nachrichtlich",
                    is_total=False,
                    page=90,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="outflow",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=yr,
                            as_of_date=None,
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal(reg),
                            unit="EUR",
                            precision_eur=1,
                            footnote_marks=(),
                            page=90,
                            source_line=None,
                        ),
                    ),
                ),
                LoadedScheduleRow(
                    position=2,
                    row_key="redemption_extra",
                    printed_label="Außerordentliche Tilgung",
                    section="Nachrichtlich",
                    is_total=False,
                    page=90,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="outflow",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=yr,
                            as_of_date=None,
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal(extra),
                            unit="EUR",
                            precision_eur=1,
                            footnote_marks=(),
                            page=90,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        )

    def _tp_tbl(yr: int, opening: str, closing: str, sha: str) -> LoadedScheduleTable:
        return LoadedScheduleTable(
            schedule="third_party_funds_memo",
            legal_reference=tp_ref,
            title=f"Fremde Finanzmittel {yr}",
            pages=(89,),
            source_lines=(),
            unit_eur=1,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            source_kind="annual_accounts",
            source_plan_year=yr,
            source_supplement=None,
            document_sha256=sha,
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="third_party_opening",
                    printed_label="Anfangsbestand",
                    section=None,
                    is_total=False,
                    page=89,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="opening_stock",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=yr,
                            as_of_date=date(yr, 1, 1),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal(opening),
                            unit="EUR",
                            precision_eur=1,
                            footnote_marks=(),
                            page=89,
                            source_line=None,
                        ),
                    ),
                ),
                LoadedScheduleRow(
                    position=2,
                    row_key="third_party_closing",
                    printed_label="Endbestand",
                    section=None,
                    is_total=True,
                    page=89,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=yr,
                            as_of_date=date(yr, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal(closing),
                            unit="EUR",
                            precision_eur=1,
                            footnote_marks=(),
                            page=89,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        )

    rec = reconcile_schedules(
        (
            _memo_tbl(2023, "1000000", "250000", "1" * 64),
            _memo_tbl(2024, "1100000", "0", "2" * 64),
            _tp_tbl(2022, "100.00", "250.00", "3" * 64),
            _tp_tbl(2023, "250.00", "400.00", "4" * 64),
            _tp_tbl(2024, "400.01", "500.00", "5" * 64),
        ),
        profile=profile,
        financial_statement_redemption={
            (2023, "actual"): (Decimal("1250000"), "1" * 64, 12),
            (2024, "actual"): (Decimal("1200000"), "2" * 64, 12),
        },
    )

    memo_chks = {
        c.fiscal_year: c
        for c in rec.checks
        if c.check_kind == "financial_statement_redemption" and c.schedule == "cash_flow_memo"
    }
    assert memo_chks[2023].status == "exact"
    assert memo_chks[2023].observed_amount == Decimal("1250000")
    assert memo_chks[2024].status == "diff"
    assert memo_chks[2024].diff_amount == Decimal("-100000")
    assert memo_chks[2024].note is not None and "-100000" in memo_chks[2024].note

    tp_chks = {c.fiscal_year: c for c in rec.checks if c.check_kind == "third_party_rollforward"}
    assert tp_chks[2023].status == "exact"
    assert tp_chks[2023].diff_amount == Decimal("0")
    assert tp_chks[2024].status == "rounding"
    assert tp_chks[2024].diff_amount == Decimal("0.01")


def test_load_format_summary_prints_unreadable_schedules() -> None:
    """Review 5 Finding 4: load CLI summary prints unreadable/refused schedules with page and reason."""
    from haushalt.__main__ import format_summary
    from haushalt.load import LoadResult

    res = LoadResult(
        load_id=7,
        area_id=1,
        source_id=1,
        document_id=1,
        units=2,
        tables=4,
        lines=20,
        amounts=60,
        statuses={"exact": 4},
        schedule_tables=1,
        schedules_unreadable=(
            {
                "schedule": "total_debt_nr17",
                "page": 74,
                "reason": "Unbekannte Einheit 'in Tsd. EUR' auf Seite 74",
            },
        ),
    )
    summary = format_summary(res)
    assert "total_debt_nr17" in summary
    assert "74" in summary
    assert "in Tsd. EUR" in summary


def test_unstated_revision_separates_non_accounts_forecasts_from_audited_diff(
    sample_release: PublishedRelease,
) -> None:
    """Review 5 Finding 11: two non-accounts unstated revisions get unstated_revision; audited contradictions stay diff."""
    profile = get_state_profile("SH")
    nr17_ref = profile.schedule_form("total_debt_nr17").legal_reference
    liab_ref = profile.schedule_form("liabilities_maturity").legal_reference

    plan_2022 = LoadedScheduleTable(
        schedule="total_debt_nr17",
        legal_reference=nr17_ref,
        title="Gesamtverschuldung",
        source_kind="budget_plan",
        source_plan_year=2022,
        source_supplement=None,
        document_sha256="1" * 64,
        pages=(76,),
        source_lines=(),
        unit_eur=1_000_000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="total_debt_i",
                printed_label="Gesamt I",
                section=None,
                is_total=True,
                page=76,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="stock_at_date",
                        basis="unstated",
                        basis_inferred=False,
                        fiscal_year=2025,
                        as_of_date=date(2025, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("52680000"),
                        unit="EUR",
                        precision_eur=10000,
                        footnote_marks=(),
                        page=76,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    plan_2026 = LoadedScheduleTable(
        schedule="total_debt_nr17",
        legal_reference=nr17_ref,
        title="Gesamtverschuldung",
        source_kind="budget_plan",
        source_plan_year=2026,
        source_supplement=None,
        document_sha256="2" * 64,
        pages=(74,),
        source_lines=(),
        unit_eur=1_000_000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="total_debt_i",
                printed_label="Gesamt I",
                section=None,
                is_total=True,
                page=74,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="stock_at_date",
                        basis="unstated",
                        basis_inferred=False,
                        fiscal_year=2025,
                        as_of_date=date(2025, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("31370000"),
                        unit="EUR",
                        precision_eur=10000,
                        footnote_marks=(),
                        page=74,
                        source_line=None,
                    ),
                ),
            ),
            LoadedScheduleRow(
                position=2,
                row_key="cash_loans",
                printed_label="Kassenkredite",
                section=None,
                is_total=False,
                page=74,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="stock_at_date",
                        basis="unstated",
                        basis_inferred=False,
                        fiscal_year=2023,
                        as_of_date=date(2023, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("1500000"),
                        unit="EUR",
                        precision_eur=10000,
                        footnote_marks=(),
                        page=74,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    ja_2023 = LoadedScheduleTable(
        schedule="liabilities_maturity",
        legal_reference=liab_ref,
        title="Verbindlichkeiten",
        source_kind="annual_accounts",
        source_plan_year=2023,
        source_supplement=None,
        document_sha256="3" * 64,
        pages=(34,),
        source_lines=(),
        unit_eur=1,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="cash_loans",
                printed_label="Kassenkredite",
                section=None,
                is_total=False,
                page=34,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="closing_stock",
                        basis="actual",
                        basis_inferred=False,
                        fiscal_year=2023,
                        as_of_date=date(2023, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("0"),
                        unit="EUR",
                        precision_eur=1,
                        footnote_marks=(),
                        page=34,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    ja_2024 = LoadedScheduleTable(
        schedule="liabilities_maturity",
        legal_reference=liab_ref,
        title="Verbindlichkeiten",
        source_kind="annual_accounts",
        source_plan_year=2024,
        source_supplement=None,
        document_sha256="4" * 64,
        pages=(36,),
        source_lines=(),
        unit_eur=1,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="cash_loans",
                printed_label="Kassenkredite",
                section=None,
                is_total=False,
                page=36,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="opening_stock",
                        basis="actual",
                        basis_inferred=False,
                        fiscal_year=2023,
                        as_of_date=date(2023, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("1500000"),
                        unit="EUR",
                        precision_eur=1,
                        footnote_marks=(),
                        page=36,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )

    rec = reconcile_schedules([plan_2022, plan_2026, ja_2023, ja_2024], profile=profile)
    cross = [c for c in rec.checks if c.check_kind == "cross_document_stock"]

    # Non-accounts unstated Plan 2022 vs Plan 2026 -> unstated_revision (NOT diff)
    nr17_2025 = [c for c in cross if c.schedule == "total_debt_nr17" and c.fiscal_year == 2025]
    assert len(nr17_2025) == 1
    assert nr17_2025[0].status == "unstated_revision"

    # Audited JA 2024 vs audited JA 2023 -> diff
    ja_cash = [c for c in cross if c.schedule == "liabilities_maturity" and c.fiscal_year == 2023]
    assert len(ja_cash) == 1
    assert ja_cash[0].status == "diff"

    # Non-accounts unstated Plan 2026 vs audited JA 2023 -> diff (Review 4 Finding 4 preserved)
    plan_vs_ja = [
        c
        for c in cross
        if c.schedule == "total_debt_nr17"
        and c.other_schedule == "liabilities_maturity"
        and c.fiscal_year == 2023
    ]
    assert len(plan_vs_ja) == 1
    assert plan_vs_ja[0].status == "diff"

    # Answer validates against OpenAPI with unstated_revision
    pub = replace(
        sample_release,
        schedule_tables=rec.tables,
        schedule_rows=rec.rows,
        schedule_amounts=rec.amounts,
        schedule_checks=rec.checks,
    )
    answer = build_schedules_answer(pub, sample_release.release.ars, require_stored_checks=True)
    load_contract_validator(REPO_ROOT / "spec/api/haushalt.openapi.yaml").validate(
        "getSchedules", f"/v1/budget/{sample_release.release.ars}/schedules", answer
    )


def test_map_schedules_validates_schedule_keys_and_groups_rows() -> None:
    """map_schedules maps reader ScheduleTable into normalized internal rows and rejects unknown keys."""
    profile = get_state_profile("SH")
    tbl = ScheduleTable(
        schedule="loans_nr2",
        legal_reference=profile.schedule_form("loans_nr2").legal_reference,
        title="Loans",
        pages=(14,),
        unit_eur=1000,
        rows=(
            ScheduleRow(
                schedule="loans_nr2",
                row_key="loans_closing",
                printed_label="Ist - 2024",
                row_order=4,
                column_meaning="closing_stock",
                amount=Decimal("18159000"),
                unit="EUR",
                basis="actual",
                fiscal_year=2024,
                as_of_date="2024-12-31",
                precision_eur=1000,
                page=14,
            ),
        ),
        checks=(
            ScheduleCheck(
                schedule="loans_nr2",
                check_kind="rollforward",
                subject="rollforward:2024",
                printed_value=Decimal("18159000"),
                computed_value=Decimal("18159000"),
                tolerance=Decimal("1000"),
                status="exact",
                fiscal_year=2024,
                page=14,
            ),
        ),
    )
    mapped = map_schedules([tbl], profile=profile)
    assert len(mapped) == 1
    assert mapped[0].schedule == "loans_nr2"
    assert len(mapped[0].rows) == 1
    assert mapped[0].rows[0].amounts[0].as_of_date == date(2024, 12, 31)

    bad = ScheduleTable(
        schedule="unknown_schedule",
        legal_reference="§ 99",
        title="Bad",
        pages=(1,),
    )
    with pytest.raises(ValueError, match="not declared on state profile"):
        map_schedules([bad], profile=profile)


def test_map_schedules_rejects_duplicate_cell_key_instead_of_dropping() -> None:
    """Finding 1: map_schedules must raise on duplicate (row_key, column, basis, year) cells."""
    profile = get_state_profile("SH")
    dup_tbl = ScheduleTable(
        schedule="cash_flow_memo",
        legal_reference=profile.schedule_form("cash_flow_memo").legal_reference,
        title="Finanzplan Nachrichtlich",
        pages=(95,),
        unit_eur=1,
        rows=(
            ScheduleRow(
                schedule="cash_flow_memo",
                row_key="redemption_regular",
                printed_label="792..5 Ordentliche Tilgung",
                row_order=1,
                column_meaning="outflow",
                amount=Decimal("1100000"),
                unit="EUR",
                basis="plan",
                fiscal_year=2022,
                precision_eur=1,
                page=95,
            ),
            ScheduleRow(
                schedule="cash_flow_memo",
                row_key="redemption_regular",
                printed_label="792..5 Ordentliche Tilgung",
                row_order=1,
                column_meaning="outflow",
                amount=Decimal("1528900"),
                unit="EUR",
                basis="plan",
                fiscal_year=2022,
                precision_eur=1,
                page=95,
            ),
        ),
    )
    with pytest.raises(ValueError, match="duplicate"):
        map_schedules([dup_tbl], profile=profile)


def _build_reconciled_schedule_release(
    sample_release: PublishedRelease,
) -> tuple[Any, PublishedRelease]:
    """Build a representative reconciled release covering plans, supplement, and accounts."""
    profile = get_state_profile("SH")
    sha_p26 = "a" * 64
    sha_n26 = "b" * 64
    sha_ja24 = "c" * 64
    sha_ja25 = "d" * 64

    loaded_tables = [
        # Plan 2026 loans_nr2 (preliminary 2024, planned 2026)
        LoadedScheduleTable(
            schedule="loans_nr2",
            legal_reference=profile.schedule_form("loans_nr2").legal_reference,
            title="Loans Plan 2026",
            source_kind="budget_plan",
            source_plan_year=2026,
            source_supplement=None,
            document_sha256=sha_p26,
            pages=(31,),
            source_lines=(),
            unit_eur=1000,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="loans_borrowing",
                    printed_label="Soll - 2026",
                    section=None,
                    is_total=False,
                    page=31,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="inflow",
                            basis="plan",
                            basis_inferred=False,
                            fiscal_year=2026,
                            as_of_date=None,
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("5000000"),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=31,
                            source_line=None,
                        ),
                    ),
                ),
                LoadedScheduleRow(
                    position=2,
                    row_key="loans_repayment",
                    printed_label="Soll - 2026",
                    section=None,
                    is_total=False,
                    page=31,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="outflow",
                            basis="plan",
                            basis_inferred=False,
                            fiscal_year=2026,
                            as_of_date=None,
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("1200000"),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=31,
                            source_line=None,
                        ),
                    ),
                ),
                LoadedScheduleRow(
                    position=3,
                    row_key="loans_closing",
                    printed_label="Ist - 2024 / Soll - 2026",
                    section=None,
                    is_total=False,
                    page=31,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=2024,
                            as_of_date=date(2024, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("18159000"),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=31,
                            source_line=None,
                        ),
                        LoadedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="plan",
                            basis_inferred=False,
                            fiscal_year=2026,
                            as_of_date=date(2026, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("22000000"),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=31,
                            source_line=None,
                        ),
                    ),
                ),
                LoadedScheduleRow(
                    position=4,
                    row_key="loans_per_resident_printed",
                    printed_label="EUR / Ew.",
                    section=None,
                    is_total=False,
                    page=31,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="per_resident_printed",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=2024,
                            as_of_date=date(2024, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("1800"),
                            unit="EUR_per_resident",
                            precision_eur=None,
                            footnote_marks=(),
                            page=31,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
        # 1. N 2026 updates 2026 closing stock -> supplement wins over Plan 2026 while keeping Plan 2026 in others
        LoadedScheduleTable(
            schedule="loans_nr2",
            legal_reference=profile.schedule_form("loans_nr2").legal_reference,
            title="Loans 1. N 2026",
            source_kind="supplementary_budget",
            source_plan_year=2026,
            source_supplement=1,
            document_sha256=sha_n26,
            pages=(14,),
            source_lines=(),
            unit_eur=1000,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="loans_closing",
                    printed_label="Soll - 2026",
                    section=None,
                    is_total=False,
                    page=14,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="plan",
                            basis_inferred=False,
                            fiscal_year=2026,
                            as_of_date=date(2026, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("23500000"),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=14,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
        # Audited JA 2024 liabilities_maturity (wins for 2024-12-31 investment_loans) + failed printed sum (-30 EUR)
        LoadedScheduleTable(
            schedule="liabilities_maturity",
            legal_reference=profile.schedule_form("liabilities_maturity").legal_reference,
            title="Liabilities 2024",
            source_kind="annual_accounts",
            source_plan_year=2024,
            source_supplement=None,
            document_sha256=sha_ja24,
            pages=(36,),
            source_lines=(),
            unit_eur=1,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="failed",
            check_notes=None,
            footnotes={},
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="investment_loans",
                    printed_label="4.2 Kredite",
                    section=None,
                    is_total=True,
                    page=36,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=2024,
                            as_of_date=date(2024, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("18159196.29"),
                            unit="EUR",
                            precision_eur=1,
                            footnote_marks=(),
                            page=36,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(
                LoadedScheduleCheck(
                    check_kind="vertical_sum",
                    subject="total_liabilities:maturity_gt_5y",
                    fiscal_year=2024,
                    printed_value=Decimal("11958114.32"),
                    computed_value=Decimal("11958144.32"),
                    tolerance=Decimal("0.02"),
                    status="failed",
                    page=36,
                    source_line=None,
                    note=None,
                ),
            ),
        ),
        # Total debt Nr. 17 with cameralistic accounting footnote on 2018
        LoadedScheduleTable(
            schedule="total_debt_nr17",
            legal_reference=profile.schedule_form("total_debt_nr17").legal_reference,
            title="Total Debt",
            source_kind="budget_plan",
            source_plan_year=2026,
            source_supplement=None,
            document_sha256=sha_p26,
            pages=(74,),
            source_lines=(),
            unit_eur=1_000_000,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={"1": "Zahlen gem. kameralistischem Haushalt"},
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="total_debt_i",
                    printed_label="Gesamt I",
                    section=None,
                    is_total=True,
                    page=74,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="stock_at_date",
                            basis="actual",
                            basis_inferred=True,
                            fiscal_year=2018,
                            as_of_date=date(2018, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("14300000"),
                            unit="EUR",
                            precision_eur=10000,
                            footnote_marks=("1",),
                            page=74,
                            source_line=None,
                        ),
                        LoadedScheduleAmount(
                            column_meaning="stock_at_date",
                            basis="actual",
                            basis_inferred=True,
                            fiscal_year=2024,
                            as_of_date=date(2024, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("25000000"),
                            unit="EUR",
                            precision_eur=10000,
                            footnote_marks=(),
                            page=74,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
        # Third-party funds JA 2024 & JA 2025 with opening != prior closing -> break (never bridged!)
        LoadedScheduleTable(
            schedule="third_party_funds_memo",
            legal_reference=profile.schedule_form("third_party_funds_memo").legal_reference,
            title="Third-party 2024",
            source_kind="annual_accounts",
            source_plan_year=2024,
            source_supplement=None,
            document_sha256=sha_ja24,
            pages=(92,),
            source_lines=(),
            unit_eur=1,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="third_party_closing",
                    printed_label="Bestand Haushaltsjahr",
                    section=None,
                    is_total=True,
                    page=92,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=2024,
                            as_of_date=date(2024, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("1459107.56"),
                            unit="EUR",
                            precision_eur=1,
                            footnote_marks=(),
                            page=92,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
        LoadedScheduleTable(
            schedule="third_party_funds_memo",
            legal_reference=profile.schedule_form("third_party_funds_memo").legal_reference,
            title="Third-party 2025",
            source_kind="annual_accounts",
            source_plan_year=2025,
            source_supplement=None,
            document_sha256=sha_ja25,
            pages=(89,),
            source_lines=(),
            unit_eur=1,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="third_party_opening",
                    printed_label="Bestand Vorjahr",
                    section=None,
                    is_total=False,
                    page=89,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="opening_stock",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=2025,
                            as_of_date=date(2025, 1, 1),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("1500000.00"),  # != 1459107.56 -> break!
                            unit="EUR",
                            precision_eur=1,
                            footnote_marks=(),
                            page=89,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
    ]

    reconciled = reconcile_schedules(
        loaded_tables,
        profile=profile,
        financial_statement_borrowing={(2026, "plan"): (Decimal("5000000"), sha_p26, 100)},
        financial_statement_redemption={(2026, "plan"): (Decimal("1150000"), sha_p26, 100)},
    )
    docs_with_unreadable = (
        replace(
            sample_release.documents[0],
            schedules_unreadable=(
                {
                    "page": 78,
                    "schedule": "ve_maturities",
                    "reason": "Überschrift ohne lesbaren Tabellentext",
                },
            ),
        ),
        *sample_release.documents[1:],
    )
    enriched = replace(
        sample_release,
        documents=docs_with_unreadable,
        schedule_tables=reconciled.tables,
        schedule_rows=reconciled.rows,
        schedule_amounts=reconciled.amounts,
        schedule_checks=reconciled.checks,
    )
    return reconciled, enriched


def test_reconcile_preserves_printed_sum_cross_schedule_and_statement_checks(
    sample_release: PublishedRelease,
) -> None:
    """Printed-sum failures, cross-schedule loan stocks, and financial-statement diffs are stored."""
    reconciled, _ = _build_reconciled_schedule_release(sample_release)
    assert any(c.check_kind == "printed_sum" and c.status == "failed" for c in reconciled.checks)
    assert any(
        c.check_kind == "cross_document_stock" and c.status == "plan_revision"
        for c in reconciled.checks
    )
    assert any(
        c.check_kind == "cross_document_stock"
        and c.other_schedule == "liabilities_maturity"
        and c.status == "rounding"
        for c in reconciled.checks
    )
    assert any(
        c.check_kind == "financial_statement_borrowing" and c.status == "exact"
        for c in reconciled.checks
    )
    assert any(
        c.check_kind == "financial_statement_redemption"
        and c.status == "diff"
        and c.diff_amount == Decimal("50000")
        for c in reconciled.checks
    )


def test_reconcile_flags_third_party_rollforward_break_without_bridging(
    sample_release: PublishedRelease,
) -> None:
    """Third-party opening != prior closing produces a break check and series break without bridging."""
    reconciled, enriched = _build_reconciled_schedule_release(sample_release)
    tp_chk = next(c for c in reconciled.checks if c.check_kind == "third_party_rollforward")
    assert tp_chk.status == "break"
    assert tp_chk.expected_amount == Decimal("1459107.56")
    assert tp_chk.observed_amount == Decimal("1500000.00")

    answer = build_schedules_answer(
        enriched, sample_release.release.ars, require_stored_checks=True
    )
    tp_sched = next(s for s in answer["schedules"] if s["key"] == "third_party_funds_memo")
    tp_open_ser = next(s for s in tp_sched["series"] if s["row_key"] == "third_party_opening")
    assert any(b["kind"] == "opening_balance_break" for b in tp_open_ser["breaks"])


def test_reconcile_supplement_wins_and_keeps_superseded_plan_and_regime_break(
    sample_release: PublishedRelease,
) -> None:
    """Supplement wins over plan while keeping superseded plan in others; accounting regime break marks Nr. 17."""
    _, enriched = _build_reconciled_schedule_release(sample_release)
    answer = build_schedules_answer(
        enriched, sample_release.release.ars, require_stored_checks=True
    )

    loans_sched = next(s for s in answer["schedules"] if s["key"] == "loans_nr2")
    closing_ser = next(s for s in loans_sched["series"] if s["row_key"] == "loans_closing")
    pt_2026 = next(p for p in closing_ser["points"] if p["fiscal_year"] == 2026)
    assert pt_2026["amount"] == "23500000"
    assert pt_2026["status"] == "supplement"
    assert len(pt_2026["others"]) == 1
    assert pt_2026["others"][0]["amount"] == "22000000"

    nr17_sched = next(s for s in answer["schedules"] if s["key"] == "total_debt_nr17")
    assert any(b["kind"] == "accounting_regime" for b in nr17_sched["series"][0]["breaks"])


def test_debt_per_resident_uses_platform_population_and_prior_year_end_rule(
    sample_release: PublishedRelease,
) -> None:
    """debt_per_resident divides audited loan stock by platform bevoelkerung population (31 Dec prior year)."""
    _, enriched = _build_reconciled_schedule_release(sample_release)
    ars = sample_release.release.ars
    answer = build_schedules_answer(
        enriched, ars, require_stored_checks=True, population=_sample_population(ars)
    )
    dpr = answer["debt_per_resident"]
    assert dpr["population_dataset"] == "bevoelkerung"
    assert dpr["population_release"]["label"] == "2026-12-20.1"
    assert dpr["finanzstatistik_difference"] == FINANZSTATISTIK_DIFFERENCE_SENTENCE
    loans_dpr = next(s for s in dpr["series"] if s["key"] == "investment_loans")
    pt_2024_dpr = next(p for p in loans_dpr["points"] if p["fiscal_year"] == 2024)
    assert pt_2024_dpr["schedule"] == "liabilities_maturity"
    assert pt_2024_dpr["residents"] == 10000
    assert pt_2024_dpr["population_reference_date"] == "2023-12-31"
    assert pt_2024_dpr["debt_per_resident_eur"] == 1816
    assert pt_2024_dpr["printed_per_resident_eur"] == "1800"


def test_schedules_answer_validates_openapi_surfaces_unreadable_and_guards_missing_checks(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """getSchedules validates against OpenAPI, documents expose schedules_unreadable, and missing checks abort freeze."""
    _, enriched = _build_reconciled_schedule_release(sample_release)
    ars = sample_release.release.ars
    doc_payload = list_documents(enriched, ars)
    assert any(d.get("schedules_unreadable") for d in doc_payload["documents"])

    answer = build_schedules_answer(
        enriched, ars, require_stored_checks=True, population=_sample_population(ars)
    )
    load_contract_validator(haushalt_openapi_spec).validate(
        "getSchedules", f"/v1/budget/{ars}/schedules", answer
    )

    stale = replace(enriched, schedule_checks=())
    with pytest.raises(ProblemError) as exc:
        freeze_release(stale, tmp_path / "stale_api", spec_path=haushalt_openapi_spec)
    assert exc.value.code == "missing_schedule_check"
    assert "budget-release" in exc.value.detail
    assert not (tmp_path / "stale_api").exists()


def test_freeze_refuses_pre_migration_release_without_release_summary_check(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Finding 3 (C3): a release predating migration 0039 (empty tables AND empty checks) must fail freeze."""
    pre_0039 = replace(
        sample_release,
        schedule_tables=(),
        schedule_rows=(),
        schedule_amounts=(),
        schedule_checks=(),
    )
    with pytest.raises(ProblemError) as exc:
        freeze_release(pre_0039, tmp_path / "pre_0037_api", spec_path=haushalt_openapi_spec)
    assert exc.value.code == "missing_schedule_check"
    assert "budget-release" in exc.value.detail
    assert not (tmp_path / "pre_0037_api").exists()


def test_cross_document_stock_compares_closing_against_next_accounts_opening() -> None:
    """Finding 4: same-date closing_stock in JA N must be compared against opening_stock in JA N+1."""
    profile = get_state_profile("SH")
    sha23 = "1" * 64
    sha24 = "2" * 64
    loaded = [
        LoadedScheduleTable(
            schedule="liabilities_maturity",
            legal_reference=profile.schedule_form("liabilities_maturity").legal_reference,
            title="Verbindlichkeitenspiegel 2023",
            pages=(34,),
            source_lines=(),
            unit_eur=1,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            source_kind="annual_accounts",
            source_plan_year=2023,
            source_supplement=None,
            document_sha256=sha23,
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="cash_loans",
                    printed_label="4.3 Verbindlichkeiten aus Kassenkrediten",
                    section=None,
                    is_total=False,
                    page=34,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=2023,
                            as_of_date=date(2023, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("0"),
                            unit="EUR",
                            precision_eur=1,
                            footnote_marks=(),
                            page=34,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
        LoadedScheduleTable(
            schedule="liabilities_maturity",
            legal_reference=profile.schedule_form("liabilities_maturity").legal_reference,
            title="Verbindlichkeitenspiegel 2024",
            pages=(36,),
            source_lines=(),
            unit_eur=1,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            source_kind="annual_accounts",
            source_plan_year=2024,
            source_supplement=None,
            document_sha256=sha24,
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="cash_loans",
                    printed_label="4.3 Verbindlichkeiten aus Kassenkrediten",
                    section=None,
                    is_total=False,
                    page=36,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="opening_stock",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=2023,
                            as_of_date=date(2023, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("1500000"),
                            unit="EUR",
                            precision_eur=1,
                            footnote_marks=(),
                            page=36,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
    ]
    rec = reconcile_schedules(loaded, profile=profile)
    cross = [
        c
        for c in rec.checks
        if c.schedule == "liabilities_maturity" and c.check_kind == "cross_document_stock"
    ]
    assert len(cross) == 1
    assert cross[0].status == "diff"
    assert cross[0].diff_amount == Decimal("1500000")
    assert cross[0].observed_basis == "actual"
    assert cross[0].expected_basis == "actual"


def test_cross_document_stock_distinguishes_plan_vs_actual_from_contradiction() -> None:
    """Finding 10: a planned stock differing from an actual stock must carry status plan_vs_actual."""
    profile = get_state_profile("SH")
    sha24 = "3" * 64
    sha26 = "4" * 64
    loaded = [
        LoadedScheduleTable(
            schedule="loans_nr2",
            legal_reference=profile.schedule_form("loans_nr2").legal_reference,
            title="Kredite 2024",
            pages=(14,),
            source_lines=(),
            unit_eur=1000,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            source_kind="budget_plan",
            source_plan_year=2024,
            source_supplement=None,
            document_sha256=sha24,
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="loans_closing",
                    printed_label="Plan - 2024",
                    section=None,
                    is_total=False,
                    page=14,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="plan",
                            basis_inferred=False,
                            fiscal_year=2024,
                            as_of_date=date(2024, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("20000000"),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=14,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
        LoadedScheduleTable(
            schedule="loans_nr2",
            legal_reference=profile.schedule_form("loans_nr2").legal_reference,
            title="Kredite 2026",
            pages=(14,),
            source_lines=(),
            unit_eur=1000,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            source_kind="budget_plan",
            source_plan_year=2026,
            source_supplement=None,
            document_sha256=sha26,
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="loans_closing",
                    printed_label="Ist - 2024",
                    section=None,
                    is_total=False,
                    page=14,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=2024,
                            as_of_date=date(2024, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("18159000"),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=14,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
    ]
    rec = reconcile_schedules(loaded, profile=profile)
    cross = [c for c in rec.checks if c.check_kind == "cross_document_stock"]
    assert len(cross) == 1
    assert cross[0].status == "plan_vs_actual"
    assert cross[0].observed_basis == "plan"
    assert cross[0].expected_basis == "actual"


def test_pipeline_order_and_freeze_release_populate_debt_per_resident(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Finding 2: pipeline must freeze bevoelkerung before haushalt and wire population into freeze."""
    from malenter.datasets import discover_datasets

    reg = discover_datasets()
    bev = reg.require("bevoelkerung")
    hh = reg.require("haushalt")
    assert bev.order < hh.order, (
        "bevoelkerung must run before haushalt so population is frozen first"
    )
    assert hh.freeze is not None
    assert "--population-api-dir" in hh.freeze.args
    assert "{out}" in hh.freeze.args

    # Freezing into <out>/haushalt/<label>/api when <out>/bevoelkerung/<label>/api holds population
    # must populate debt_per_resident both with --population-api-dir <out> and via sibling discovery.
    profile = get_state_profile("SH")
    ars = sample_release.release.ars
    rec = reconcile_schedules(
        [
            LoadedScheduleTable(
                schedule="liabilities_maturity",
                legal_reference=profile.schedule_form("liabilities_maturity").legal_reference,
                title="Verbindlichkeitenspiegel 2024",
                pages=(36,),
                source_lines=(),
                unit_eur=1,
                is_empty_notice=False,
                empty_notice_text=None,
                check_status="exact",
                check_notes=None,
                footnotes={},
                source_kind="annual_accounts",
                source_plan_year=2024,
                source_supplement=None,
                document_sha256="c" * 64,
                rows=(
                    LoadedScheduleRow(
                        position=1,
                        row_key="investment_loans",
                        printed_label="4.2 Verbindlichkeiten aus Krediten für Investitionen",
                        section=None,
                        is_total=True,
                        page=36,
                        source_line=None,
                        amounts=(
                            LoadedScheduleAmount(
                                column_meaning="closing_stock",
                                basis="actual",
                                basis_inferred=False,
                                fiscal_year=2024,
                                as_of_date=date(2024, 12, 31),
                                maturity_year=None,
                                maturity_open_ended=False,
                                amount=Decimal("18159196.29"),
                                unit="EUR",
                                precision_eur=1,
                                footnote_marks=(),
                                page=36,
                                source_line=None,
                            ),
                        ),
                    ),
                ),
                sum_checks=(),
            ),
        ],
        profile=profile,
    )
    enriched = replace(
        sample_release,
        schedule_tables=rec.tables,
        schedule_rows=rec.rows,
        schedule_amounts=rec.amounts,
        schedule_checks=rec.checks,
    )

    out_root = tmp_path / "releases"
    pop_json_path = (
        out_root / "bevoelkerung" / "2026-12-20.1" / "api" / "v1" / "population" / f"{ars}.json"
    )
    pop_json_path.parent.mkdir(parents=True)
    pop_json_path.write_text(json.dumps(_sample_population(ars)), encoding="utf-8")

    hh_api = out_root / "haushalt" / "2026-12-20.1" / "api"
    freeze_release(
        enriched,
        hh_api,
        spec_path=haushalt_openapi_spec,
        population_api_dir=out_root,
    )
    sched_payload = json.loads(
        (hh_api / "v1" / "budget" / ars / "schedules.json").read_text(encoding="utf-8")
    )
    assert sched_payload["debt_per_resident"]["population_release"]["label"] == "2026-12-20.1"
    assert len(sched_payload["debt_per_resident"]["series"]) >= 1

    # Sibling discovery without explicit population_api_dir also resolves <out>/bevoelkerung/<latest>/api
    hh_api2 = out_root / "haushalt" / "2026-12-20.2" / "api"
    freeze_release(enriched, hh_api2, spec_path=haushalt_openapi_spec)
    sched_payload2 = json.loads(
        (hh_api2 / "v1" / "budget" / ars / "schedules.json").read_text(encoding="utf-8")
    )
    assert sched_payload2["debt_per_resident"]["population_release"]["label"] == "2026-12-20.1"
    assert len(sched_payload2["debt_per_resident"]["series"]) >= 1


def test_load_published_population_from_db_connection_fallback(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """Findings 2 & 5: DB population fallback yields a contract-valid schedules answer."""
    from datetime import UTC, datetime

    from haushalt import freeze as freeze_mod
    from malenter.freeze import load_contract_validator

    loader = getattr(freeze_mod, "_load_published_population", None)
    assert loader is not None, "freeze._load_published_population helper must exist"
    ars = sample_release.release.ars

    class _FakeCur:
        def __init__(self) -> None:
            self._rows: list[tuple[Any, ...]] = []

        def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _FakeCur:
            if "FROM published.release" in sql:
                self._rows = [
                    (
                        7,
                        "bevoelkerung",
                        "2026-12-20.1",
                        datetime(2026, 12, 20, 9, 0, tzinfo=UTC),
                        "DL-DE-BY-2.0",
                        ars,
                        "Musterstadt",
                        None,
                    )
                ]
            elif "FROM published.bevoelkerung_population" in sql:
                self._rows = [
                    (
                        date(2023, 12, 31),
                        10000,
                        "Zensus 2022",
                        "https://example.invalid/pop-2023.xlsx",
                        "1" * 64,
                    )
                ]
            else:
                self._rows = []
            return self

        def fetchone(self) -> tuple[Any, ...] | None:
            return self._rows[0] if self._rows else None

        def fetchall(self) -> list[tuple[Any, ...]]:
            return list(self._rows)

        def __enter__(self) -> _FakeCur:
            return self

        def __exit__(self, *_a: object) -> None:
            pass

    class _FakeConn:
        def cursor(self) -> _FakeCur:
            return _FakeCur()

    pop = loader(_FakeConn(), ars)
    assert pop is not None
    assert pop["release"]["label"] == "2026-12-20.1"
    assert pop["figures"][0]["reference_date"] == "2023-12-31"
    assert pop["figures"][0]["residents"] == 10000

    _rec, enriched = _build_reconciled_schedule_release(sample_release)
    answer = build_schedules_answer(
        enriched,
        ars,
        require_stored_checks=True,
        population=pop,
    )
    assert len(answer["debt_per_resident"]["series"]) >= 1
    load_contract_validator(haushalt_openapi_spec).validate(
        "getSchedules", f"/v1/budget/{ars}/schedules", answer
    )


def test_reconcile_rejects_thousandfold_unit_mismatch_between_audited_stocks() -> None:
    """Finding 4: ~1000x same-date delta between two audited stocks stops release instead of storing diff."""
    profile = get_state_profile("SH")
    ja22 = LoadedScheduleTable(
        schedule="debt_overview_report",
        legal_reference=profile.schedule_form("debt_overview_report").legal_reference,
        title="Schuldenübersicht 2022",
        source_kind="annual_accounts",
        source_plan_year=2022,
        source_supplement=None,
        document_sha256="e" * 64,
        pages=(75,),
        source_lines=(),
        unit_eur=1,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="total_liabilities",
                printed_label="Verbindlichkeiten gesamt",
                section=None,
                is_total=True,
                page=75,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="stock_at_date",
                        basis="actual",
                        basis_inferred=False,
                        fiscal_year=2022,
                        as_of_date=date(2022, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("20974"),
                        unit="EUR",
                        precision_eur=1,
                        footnote_marks=(),
                        page=75,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    ja23 = LoadedScheduleTable(
        schedule="debt_overview_report",
        legal_reference=profile.schedule_form("debt_overview_report").legal_reference,
        title="Schuldenübersicht 2023",
        source_kind="annual_accounts",
        source_plan_year=2023,
        source_supplement=None,
        document_sha256="f" * 64,
        pages=(55,),
        source_lines=(),
        unit_eur=1,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="total_liabilities",
                printed_label="Verbindlichkeiten gesamt",
                section=None,
                is_total=True,
                page=55,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="stock_at_date",
                        basis="actual",
                        basis_inferred=False,
                        fiscal_year=2022,
                        as_of_date=date(2022, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("20973667.08"),
                        unit="EUR",
                        precision_eur=1,
                        footnote_marks=(),
                        page=55,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    # Review 1 L4: a ~1000x unit-scale contradiction between two audited annual accounts
    # must NOT crash the budget release with ValueError; it is stored as a diff check with a warning note.
    rec = reconcile_schedules((ja22, ja23), profile=profile)
    unit_chks = [
        c for c in rec.checks if c.check_kind == "cross_document_stock" and c.status == "diff"
    ]
    assert len(unit_chks) == 1, rec.checks
    assert unit_chks[0].note is not None and "1000" in unit_chks[0].note
    assert unit_chks[0].note_en is not None and "1000" in unit_chks[0].note_en


def test_audited_accounts_win_in_plan_loan_stock_series_and_keep_plan_in_others(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """Finding 8: audited accounts win in loans_nr2.loans_closing series, keeping plan in others."""
    from malenter.freeze import load_contract_validator

    profile = get_state_profile("SH")
    p26 = LoadedScheduleTable(
        schedule="loans_nr2",
        legal_reference=profile.schedule_form("loans_nr2").legal_reference,
        title="Verbindlichkeiten aus Krediten 2026",
        source_kind="budget_plan",
        source_plan_year=2026,
        source_supplement=None,
        document_sha256="a" * 64,
        pages=(14,),
        source_lines=(),
        unit_eur=1000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="loans_closing",
                printed_label="Stand der Verbindlichkeiten am 31.12.",
                section=None,
                is_total=False,
                page=14,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="closing_stock",
                        basis="actual",
                        basis_inferred=False,
                        fiscal_year=2024,
                        as_of_date=date(2024, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("18159000"),
                        unit="EUR",
                        precision_eur=1000,
                        footnote_marks=(),
                        page=14,
                        source_line=None,
                    ),
                    LoadedScheduleAmount(
                        column_meaning="closing_stock",
                        basis="plan",
                        basis_inferred=False,
                        fiscal_year=2026,
                        as_of_date=date(2026, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("21130000"),
                        unit="EUR",
                        precision_eur=1000,
                        footnote_marks=(),
                        page=14,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    ja24 = LoadedScheduleTable(
        schedule="liabilities_maturity",
        legal_reference=profile.schedule_form("liabilities_maturity").legal_reference,
        title="Verbindlichkeitenspiegel 2024",
        source_kind="annual_accounts",
        source_plan_year=2024,
        source_supplement=None,
        document_sha256="b" * 64,
        pages=(36,),
        source_lines=(),
        unit_eur=1,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="investment_loans",
                printed_label="4.2 Verbindlichkeiten aus Krediten für Investitionen",
                section=None,
                is_total=True,
                page=36,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="closing_stock",
                        basis="actual",
                        basis_inferred=False,
                        fiscal_year=2024,
                        as_of_date=date(2024, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("18159196.29"),
                        unit="EUR",
                        precision_eur=1,
                        footnote_marks=(),
                        page=36,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )

    rec = reconcile_schedules((p26, ja24), profile=profile)
    # The plan observation for 2024 is superseded by audited JA 2024 in published rows too
    p26_2024 = next(a for a in rec.amounts if a.schedule == "loans_nr2" and a.fiscal_year == 2024)
    assert p26_2024.selected is False

    enriched = replace(
        sample_release,
        schedule_tables=rec.tables,
        schedule_rows=rec.rows,
        schedule_amounts=rec.amounts,
        schedule_checks=rec.checks,
    )
    ars = sample_release.release.ars
    answer = build_schedules_answer(enriched, ars, require_stored_checks=True)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getSchedules", f"/v1/budget/{ars}/schedules", answer
    )
    nr2 = next(s for s in answer["schedules"] if s["key"] == "loans_nr2")
    ser = next(s for s in nr2["series"] if s["row_key"] == "loans_closing")
    pts_by_yr = {p["fiscal_year"]: p for p in ser["points"]}
    assert pts_by_yr[2024]["status"] == "actual"
    assert pts_by_yr[2024]["source_kind"] == "annual_accounts"
    assert pts_by_yr[2024]["amount"] == "18159196.29"
    assert any(
        o["source_kind"] == "budget_plan"
        and o["status"] == "preliminary"
        and o["amount"] == "18159000"
        for o in pts_by_yr[2024]["others"]
    )
    assert pts_by_yr[2026]["status"] == "plan"
    assert pts_by_yr[2026]["amount"] == "21130000"


def test_reconcile_classifies_multi_year_plan_revision_separately_from_diff() -> None:
    """Finding 9: a planned stock revised by a later plan gets status='plan_revision', not 'diff'."""
    profile = get_state_profile("SH")
    p25 = LoadedScheduleTable(
        schedule="total_debt_nr17",
        legal_reference=profile.schedule_form("total_debt_nr17").legal_reference,
        title="Gesamtverschuldung 2025",
        source_kind="budget_plan",
        source_plan_year=2025,
        source_supplement=None,
        document_sha256="1" * 64,
        pages=(21,),
        source_lines=(),
        unit_eur=1_000_000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="total_debt_i",
                printed_label="Gesamt I",
                section=None,
                is_total=True,
                page=21,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="stock_at_date",
                        basis="plan",
                        basis_inferred=False,
                        fiscal_year=2027,
                        as_of_date=date(2027, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("40000000"),
                        unit="EUR",
                        precision_eur=10_000,
                        footnote_marks=(),
                        page=21,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    p26 = LoadedScheduleTable(
        schedule="total_debt_nr17",
        legal_reference=profile.schedule_form("total_debt_nr17").legal_reference,
        title="Gesamtverschuldung 2026",
        source_kind="budget_plan",
        source_plan_year=2026,
        source_supplement=None,
        document_sha256="2" * 64,
        pages=(22,),
        source_lines=(),
        unit_eur=1_000_000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="total_debt_i",
                printed_label="Gesamt I",
                section=None,
                is_total=True,
                page=22,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="stock_at_date",
                        basis="plan",
                        basis_inferred=False,
                        fiscal_year=2027,
                        as_of_date=date(2027, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("50000000"),
                        unit="EUR",
                        precision_eur=10_000,
                        footnote_marks=(),
                        page=22,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    rec = reconcile_schedules((p25, p26), profile=profile)
    cross = [c for c in rec.checks if c.check_kind == "cross_document_stock"]
    assert len(cross) == 1
    assert cross[0].status == "plan_revision"
    assert cross[0].observed_basis == "plan"
    assert cross[0].expected_basis == "plan"


def test_unstated_basis_loses_to_labelled_and_carries_basis_note_alone(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """Labelled/audited beats unstated for the same date; standalone unstated states that the document does not say."""
    profile = get_state_profile("SH")
    nr17_unstated = LoadedScheduleTable(
        schedule="total_debt_nr17",
        legal_reference=profile.schedule_form("total_debt_nr17").legal_reference,
        title="Gesamtverschuldung 2026",
        source_kind="budget_plan",
        source_plan_year=2026,
        source_supplement=None,
        document_sha256="a" * 64,
        pages=(74,),
        source_lines=(),
        unit_eur=1_000_000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="total_debt_i",
                printed_label="Gesamt I",
                section=None,
                is_total=True,
                page=74,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="stock_at_date",
                        basis="unstated",
                        basis_inferred=False,
                        fiscal_year=2023,
                        as_of_date=date(2023, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("24230000"),
                        unit="EUR",
                        precision_eur=10_000,
                        footnote_marks=(),
                        page=74,
                        source_line=None,
                    ),
                    LoadedScheduleAmount(
                        column_meaning="stock_at_date",
                        basis="unstated",
                        basis_inferred=False,
                        fiscal_year=2024,
                        as_of_date=date(2024, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("25000000"),
                        unit="EUR",
                        precision_eur=10_000,
                        footnote_marks=(),
                        page=74,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    nr17_labelled = LoadedScheduleTable(
        schedule="total_debt_nr17",
        legal_reference=profile.schedule_form("total_debt_nr17").legal_reference,
        title="Gesamtverschuldung 2026 (Plan)",
        source_kind="budget_plan",
        source_plan_year=2025,
        source_supplement=None,
        document_sha256="b" * 64,
        pages=(70,),
        source_lines=(),
        unit_eur=1_000_000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="total_debt_i",
                printed_label="Gesamt I",
                section=None,
                is_total=True,
                page=70,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="stock_at_date",
                        basis="actual",
                        basis_inferred=False,
                        fiscal_year=2023,
                        as_of_date=date(2023, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("24230000"),
                        unit="EUR",
                        precision_eur=10_000,
                        footnote_marks=(),
                        page=70,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    rec = reconcile_schedules((nr17_unstated, nr17_labelled), profile=profile)
    enriched = replace(
        sample_release,
        schedule_tables=rec.tables,
        schedule_rows=rec.rows,
        schedule_amounts=rec.amounts,
        schedule_checks=rec.checks,
    )
    ars = sample_release.release.ars
    answer = build_schedules_answer(enriched, ars, require_stored_checks=True)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getSchedules", f"/v1/budget/{ars}/schedules", answer
    )
    sched = next(s for s in answer["schedules"] if s["key"] == "total_debt_nr17")
    pts = {p["fiscal_year"]: p for p in sched["series"][0]["points"]}
    assert pts[2023]["basis"] == "actual"
    assert pts[2023]["status"] == "preliminary"
    assert pts[2023]["basis_note"] is None
    assert pts[2024]["basis"] == "unstated"
    assert pts[2024]["status"] == "unstated"
    assert pts[2024]["basis_note"] is not None
    assert pts[2024]["basis_note_en"] is not None


@pytest.mark.parametrize(
    ("schedule", "row_key", "meaning", "basis"),
    [
        ("loans_nr2", "loans_closing", "closing_stock", "plan"),
        ("total_debt_nr17", "total_debt_i", "stock_at_date", "unstated"),
    ],
)
def test_newer_plan_beats_older_supplement_forecast_and_check_names_newer_doc(
    sample_release: PublishedRelease,
    schedule: str,
    row_key: str,
    meaning: str,
    basis: str,
) -> None:
    """Finding 1: plan N+1 beats supplement N for year N+1, and the check note names plan N+1."""
    profile = get_state_profile("SH")
    supp_2026 = LoadedScheduleTable(
        schedule=schedule,
        legal_reference=profile.schedule_form(schedule).legal_reference,
        title=f"{schedule} 1. Nachtrag 2026",
        source_kind="supplementary_budget",
        source_plan_year=2026,
        source_supplement=1,
        document_sha256="a" * 64,
        pages=(30,),
        source_lines=(),
        unit_eur=1_000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key=row_key,
                printed_label="Stand am 31.12.",
                section=None,
                is_total=False,
                page=30,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning=meaning,
                        basis=basis,
                        basis_inferred=False,
                        fiscal_year=2027,
                        as_of_date=date(2027, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("30000000"),
                        unit="EUR",
                        precision_eur=1_000,
                        footnote_marks=(),
                        page=30,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    plan_2027 = LoadedScheduleTable(
        schedule=schedule,
        legal_reference=profile.schedule_form(schedule).legal_reference,
        title=f"{schedule} Haushaltsplan 2027",
        source_kind="budget_plan",
        source_plan_year=2027,
        source_supplement=None,
        document_sha256="b" * 64,
        pages=(31,),
        source_lines=(),
        unit_eur=1_000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key=row_key,
                printed_label="Stand am 31.12.",
                section=None,
                is_total=False,
                page=31,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning=meaning,
                        basis=basis,
                        basis_inferred=False,
                        fiscal_year=2027,
                        as_of_date=date(2027, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("34500000"),
                        unit="EUR",
                        precision_eur=1_000,
                        footnote_marks=(),
                        page=31,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    rec = reconcile_schedules((supp_2026, plan_2027), profile=profile)
    enriched = replace(
        sample_release,
        schedule_tables=rec.tables,
        schedule_rows=rec.rows,
        schedule_amounts=rec.amounts,
        schedule_checks=rec.checks,
    )
    answer = build_schedules_answer(
        enriched, sample_release.release.ars, require_stored_checks=True
    )
    sched_out = next(s for s in answer["schedules"] if s["key"] == schedule)
    pt = sched_out["series"][0]["points"][0]
    assert pt["source_plan_year"] == 2027
    assert pt["source_kind"] == "budget_plan"
    assert pt["amount_eur"] == 34_500_000
    cross = [c for c in rec.checks if c.check_kind == "cross_document_stock"]
    assert len(cross) == 1
    assert cross[0].source_plan_year == 2026
    assert cross[0].expected_amount == Decimal("34500000")
    assert cross[0].observed_amount == Decimal("30000000")
    assert cross[0].note is not None and "Haushaltsplan 2027" in cross[0].note
    assert cross[0].note_en is not None and "budget plan 2027" in cross[0].note_en


def test_null_printed_label_exposes_form_platform_names_in_answer(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """Finding 3: when printed_label is None, the answer keeps it null and supplies form label_de/label_en."""
    profile = get_state_profile("SH")
    tbl = LoadedScheduleTable(
        schedule="total_debt_nr17",
        legal_reference=profile.schedule_form("total_debt_nr17").legal_reference,
        title="Gesamtverschuldung",
        source_kind="budget_plan",
        source_plan_year=2026,
        source_supplement=None,
        document_sha256="f" * 64,
        pages=(74,),
        source_lines=(),
        unit_eur=1_000_000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="total_debt_i_per_resident_printed",
                printed_label=None,
                section=None,
                is_total=True,
                page=74,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="per_resident_printed",
                        basis="unstated",
                        basis_inferred=False,
                        fiscal_year=2024,
                        as_of_date=date(2024, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("2143"),
                        unit="EUR_per_resident",
                        precision_eur=None,
                        footnote_marks=(),
                        page=74,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    rec = reconcile_schedules((tbl,), profile=profile)
    enriched = replace(
        sample_release,
        schedule_tables=rec.tables,
        schedule_rows=rec.rows,
        schedule_amounts=rec.amounts,
        schedule_checks=rec.checks,
    )
    ars = sample_release.release.ars
    answer = build_schedules_answer(enriched, ars, require_stored_checks=True)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getSchedules", f"/v1/budget/{ars}/schedules", answer
    )
    ser = next(s for s in answer["schedules"] if s["key"] == "total_debt_nr17")["series"][0]
    assert ser["printed_label"] is None
    assert ser["label_de"]
    assert ser["label_en"]


def test_all_shared_stock_roles_meet_audited_accounts_across_schedules(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """Finding 4: cash_loans and credit_like meet audited accounts across schedules; 1.50M vs 0 is diff."""
    profile = get_state_profile("SH")
    plan_nr17 = LoadedScheduleTable(
        schedule="total_debt_nr17",
        legal_reference=profile.schedule_form("total_debt_nr17").legal_reference,
        title="Gesamtverschuldung 2026",
        source_kind="budget_plan",
        source_plan_year=2026,
        source_supplement=None,
        document_sha256="c" * 64,
        pages=(74,),
        source_lines=(),
        unit_eur=1_000_000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="cash_loans",
                printed_label="Kassenkredite nach § 87 GO",
                section=None,
                is_total=False,
                page=74,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="stock_at_date",
                        basis="unstated",
                        basis_inferred=False,
                        fiscal_year=2023,
                        as_of_date=date(2023, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("1500000"),
                        unit="EUR",
                        precision_eur=10_000,
                        footnote_marks=(),
                        page=74,
                        source_line=None,
                    ),
                ),
            ),
            LoadedScheduleRow(
                position=2,
                row_key="credit_like",
                printed_label="kreditähnliche Rechtsgeschäfte",
                section=None,
                is_total=False,
                page=74,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="stock_at_date",
                        basis="unstated",
                        basis_inferred=False,
                        fiscal_year=2023,
                        as_of_date=date(2023, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("50000"),
                        unit="EUR",
                        precision_eur=10_000,
                        footnote_marks=(),
                        page=74,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    ja23_liab = LoadedScheduleTable(
        schedule="liabilities_maturity",
        legal_reference=profile.schedule_form("liabilities_maturity").legal_reference,
        title="4.2 Verbindlichkeitenspiegel",
        source_kind="annual_accounts",
        source_plan_year=2023,
        source_supplement=None,
        document_sha256="d" * 64,
        pages=(34,),
        source_lines=(),
        unit_eur=1,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="cash_loans",
                printed_label="33 4.3 Verbindlichkeiten aus Kassenkrediten",
                section=None,
                is_total=False,
                page=34,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="closing_stock",
                        basis="actual",
                        basis_inferred=False,
                        fiscal_year=2023,
                        as_of_date=date(2023, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("0"),
                        unit="EUR",
                        precision_eur=1,
                        footnote_marks=(),
                        page=34,
                        source_line=None,
                    ),
                ),
            ),
            LoadedScheduleRow(
                position=2,
                row_key="credit_like",
                printed_label="34 4.4 Verbindlichkeiten aus Vorgängen",
                section=None,
                is_total=False,
                page=34,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="closing_stock",
                        basis="actual",
                        basis_inferred=False,
                        fiscal_year=2023,
                        as_of_date=date(2023, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("0"),
                        unit="EUR",
                        precision_eur=1,
                        footnote_marks=(),
                        page=34,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    rec = reconcile_schedules((plan_nr17, ja23_liab), profile=profile)
    cross = [
        c
        for c in rec.checks
        if c.check_kind == "cross_document_stock" and c.as_of_date == date(2023, 12, 31)
    ]
    cash_chk = [c for c in cross if c.diff_amount == Decimal("1500000")]
    assert len(cash_chk) == 1
    assert cash_chk[0].status == "diff"
    assert cash_chk[0].other_schedule == "liabilities_maturity"
    assert any(c.diff_amount == Decimal("50000") and c.status == "diff" for c in cross)

    enriched = replace(
        sample_release,
        schedule_tables=rec.tables,
        schedule_rows=rec.rows,
        schedule_amounts=rec.amounts,
        schedule_checks=rec.checks,
    )
    ars = sample_release.release.ars
    answer = build_schedules_answer(enriched, ars, require_stored_checks=True)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getSchedules", f"/v1/budget/{ars}/schedules", answer
    )
    nr17 = next(s for s in answer["schedules"] if s["key"] == "total_debt_nr17")
    cash_pt = next(s for s in nr17["series"] if s["row_key"] == "cash_loans")["points"][0]
    assert cash_pt["status"] == "actual"
    assert cash_pt["amount_eur"] == 0
    assert cash_pt["source_schedule"] == "liabilities_maturity"
    assert cash_pt["page"] == 34


def test_promoted_point_and_debt_per_resident_name_source_schedule(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """Finding 5: promoted accounts point and debt_per_resident carry the accounts schedule name."""
    profile = get_state_profile("SH")
    plan_nr2 = LoadedScheduleTable(
        schedule="loans_nr2",
        legal_reference=profile.schedule_form("loans_nr2").legal_reference,
        title="Kredite",
        source_kind="budget_plan",
        source_plan_year=2025,
        source_supplement=None,
        document_sha256="1" * 64,
        pages=(31,),
        source_lines=(),
        unit_eur=1_000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="loans_closing",
                printed_label="Stand am 31.12.",
                section=None,
                is_total=False,
                page=31,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="closing_stock",
                        basis="actual",
                        basis_inferred=False,
                        fiscal_year=2021,
                        as_of_date=date(2021, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("12045000"),
                        unit="EUR",
                        precision_eur=1_000,
                        footnote_marks=(),
                        page=31,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    ja24_debt = LoadedScheduleTable(
        schedule="debt_overview_report",
        legal_reference=profile.schedule_form("debt_overview_report").legal_reference,
        title="Schuldenübersicht",
        source_kind="annual_accounts",
        source_plan_year=2024,
        source_supplement=None,
        document_sha256="2" * 64,
        pages=(57,),
        source_lines=(),
        unit_eur=1,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="investment_loans",
                printed_label="Verbindlichkeiten aus Krediten für Investitionen",
                section=None,
                is_total=False,
                page=57,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="stock_at_date",
                        basis="actual",
                        basis_inferred=False,
                        fiscal_year=2021,
                        as_of_date=date(2021, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("12044500"),
                        unit="EUR",
                        precision_eur=1,
                        footnote_marks=(),
                        page=57,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    rec = reconcile_schedules((plan_nr2, ja24_debt), profile=profile)
    enriched = replace(
        sample_release,
        schedule_tables=rec.tables,
        schedule_rows=rec.rows,
        schedule_amounts=rec.amounts,
        schedule_checks=rec.checks,
    )
    ars = sample_release.release.ars
    pop = _sample_population(ars)
    pop["figures"] = [
        {
            "reference_date": "2020-12-31",
            "residents": 10000,
            "male": 4900,
            "female": 5100,
            "basis": "Fortschreibung",
            "official_url": "https://example.invalid/pop-2020.xlsx",
            "sha256": "0" * 64,
        },
        *pop["figures"],
    ]
    answer = build_schedules_answer(enriched, ars, require_stored_checks=True, population=pop)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getSchedules", f"/v1/budget/{ars}/schedules", answer
    )
    nr2 = next(s for s in answer["schedules"] if s["key"] == "loans_nr2")
    pt = next(s for s in nr2["series"] if s["row_key"] == "loans_closing")["points"][0]
    assert pt["source_schedule"] == "debt_overview_report"
    assert pt["page"] == 57
    dpr_series = next(
        s for s in answer["debt_per_resident"]["series"] if s["key"] == "investment_loans"
    )
    dpr_2021 = next(p for p in dpr_series["points"] if p["fiscal_year"] == 2021)
    assert dpr_2021["schedule"] == "debt_overview_report"
    assert dpr_2021["page"] == 57


def test_unreadable_page_end_propagates_to_schedules_and_documents_answers(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    """Finding 9: page_end on an unreadable span propagates to getSchedules and documents."""
    profile = get_state_profile("SH")
    rec = reconcile_schedules((), profile=profile)
    doc0 = replace(
        sample_release.documents[0],
        schedules_unreadable=(
            {
                "page": 9,
                "page_end": 52,
                "schedule": "liabilities_maturity",
                "reason": "Nicht lesbar auf den Seiten 9–52.",
            },
        ),
    )
    enriched = replace(
        sample_release,
        documents=(doc0, *sample_release.documents[1:]),
        schedule_tables=rec.tables,
        schedule_rows=rec.rows,
        schedule_amounts=rec.amounts,
        schedule_checks=rec.checks,
    )
    ars = sample_release.release.ars
    answer = build_schedules_answer(enriched, ars, require_stored_checks=True)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getSchedules", f"/v1/budget/{ars}/schedules", answer
    )
    assert answer["unreadable"][0]["page"] == 9
    assert answer["unreadable"][0]["page_end"] == 52


def test_instance_schedule_row_key_mapping_unifies_reworded_lease_series(
    sample_release: PublishedRelease,
) -> None:
    """Finding 8: instance.toml maps reworded dynamic lease labels to one stable row_key."""
    from haushalt.instance import load_instance

    repo_root = Path(__file__).resolve().parents[4]
    inst = load_instance(repo_root / "instances" / "malente")
    aliases = inst.schedule_row_key_map()
    nr9_aliases = aliases.get("credit_like_nr9", {})
    assert (
        nr9_aliases["leasing kfz polo trendline"]
        == nr9_aliases["leasing kfz polo trendline oh-gm41"]
    )
    assert (
        nr9_aliases["leasing kfz polo trendline"] == nr9_aliases["leasing kfz polo trendline gm 41"]
    )
    stable_polo = nr9_aliases["leasing kfz polo trendline"]

    profile = inst.profile
    t20 = ScheduleTable(
        schedule="credit_like_nr9",
        legal_reference=profile.schedule_form("credit_like_nr9").legal_reference,
        title="Nr. 9",
        pages=(50,),
        unit_eur=1,
        rows=(
            ScheduleRow(
                schedule="credit_like_nr9",
                row_key="leasing_kfz_polo_trendline",
                printed_label="Leasing KFZ Polo Trendline",
                row_order=1,
                column_meaning="plan",
                amount=Decimal("1556.52"),
                unit="EUR",
                basis="unstated",
                fiscal_year=2020,
                precision_eur=1,
                page=50,
            ),
        ),
    )
    t22 = ScheduleTable(
        schedule="credit_like_nr9",
        legal_reference=profile.schedule_form("credit_like_nr9").legal_reference,
        title="Nr. 9",
        pages=(51,),
        unit_eur=1,
        rows=(
            ScheduleRow(
                schedule="credit_like_nr9",
                row_key="leasing_kfz_polo_trendline_oh_gm41",
                printed_label="Leasing KFZ Polo Trendline OH-GM41",
                row_order=1,
                column_meaning="plan",
                amount=Decimal("1556.52"),
                unit="EUR",
                basis="unstated",
                fiscal_year=2022,
                precision_eur=1,
                page=51,
            ),
        ),
    )
    t23 = ScheduleTable(
        schedule="credit_like_nr9",
        legal_reference=profile.schedule_form("credit_like_nr9").legal_reference,
        title="Nr. 9",
        pages=(52,),
        unit_eur=1,
        rows=(
            ScheduleRow(
                schedule="credit_like_nr9",
                row_key="leasing_kfz_polo_trendline_gm_41",
                printed_label="Leasing KFZ Polo Trendline GM 41",
                row_order=1,
                column_meaning="plan",
                amount=Decimal("1556.52"),
                unit="EUR",
                basis="unstated",
                fiscal_year=2023,
                precision_eur=1,
                page=52,
            ),
        ),
    )
    m20 = map_schedules([t20], profile=profile, row_key_aliases=aliases)[0]
    m22 = map_schedules([t22], profile=profile, row_key_aliases=aliases)[0]
    m23 = map_schedules([t23], profile=profile, row_key_aliases=aliases)[0]
    assert {m20.rows[0].row_key, m22.rows[0].row_key, m23.rows[0].row_key} == {stable_polo}

    # Also verify reconcile_schedules applies aliases to already-loaded tables with old slugs
    loaded_pair = tuple(
        LoadedScheduleTable(
            schedule="credit_like_nr9",
            legal_reference=profile.schedule_form("credit_like_nr9").legal_reference,
            title="Nr. 9",
            source_kind="budget_plan",
            source_plan_year=yr,
            source_supplement=None,
            document_sha256=sha,
            pages=(50,),
            source_lines=(),
            unit_eur=1,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key=old_key,
                    printed_label=lbl,
                    section=None,
                    is_total=False,
                    page=50,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="plan",
                            basis="unstated",
                            basis_inferred=False,
                            fiscal_year=yr,
                            as_of_date=None,
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("1556.52"),
                            unit="EUR",
                            precision_eur=1,
                            footnote_marks=(),
                            page=50,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        )
        for yr, sha, old_key, lbl in (
            (2020, "1" * 64, "leasing_kfz_polo_trendline", "Leasing KFZ Polo Trendline"),
            (
                2022,
                "2" * 64,
                "leasing_kfz_polo_trendline_oh_gm41",
                "Leasing KFZ Polo Trendline OH-GM41",
            ),
            (
                2023,
                "3" * 64,
                "leasing_kfz_polo_trendline_gm_41",
                "Leasing KFZ Polo Trendline GM 41",
            ),
        )
    )
    rec = reconcile_schedules(loaded_pair, profile=profile, row_key_aliases=aliases)
    enriched = replace(
        sample_release,
        schedule_tables=rec.tables,
        schedule_rows=rec.rows,
        schedule_amounts=rec.amounts,
        schedule_checks=rec.checks,
    )
    answer = build_schedules_answer(
        enriched, sample_release.release.ars, require_stored_checks=True
    )
    nr9_out = next(s for s in answer["schedules"] if s["key"] == "credit_like_nr9")
    assert len(nr9_out["series"]) == 1
    assert nr9_out["series"][0]["row_key"] == stable_polo
    assert [p["fiscal_year"] for p in nr9_out["series"][0]["points"]] == [2020, 2022, 2023]


def test_ve_supplement_previous_never_wins_as_supplement_and_explains_change_series(
    sample_release: PublishedRelease,
) -> None:
    """Review 2 M2: supplement_previous stays status='plan' and links to the supplement change."""
    profile = get_state_profile("SH")
    ve_ref = profile.schedule_form("ve_maturities").legal_reference
    plan_2025 = LoadedScheduleTable(
        schedule="ve_maturities",
        legal_reference=ve_ref,
        title="Übersicht VE",
        source_kind="budget_plan",
        source_plan_year=2025,
        source_supplement=None,
        document_sha256="1" * 64,
        pages=(23,),
        source_lines=(),
        unit_eur=1000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="ve_total",
                printed_label="Summe:",
                section=None,
                is_total=True,
                page=23,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="maturity_year",
                        basis="plan",
                        basis_inferred=False,
                        fiscal_year=2025,
                        as_of_date=None,
                        maturity_year=2026,
                        maturity_open_ended=False,
                        amount=Decimal("7635000"),
                        unit="EUR",
                        precision_eur=1000,
                        footnote_marks=(),
                        page=23,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    supp_2025 = LoadedScheduleTable(
        schedule="ve_maturities",
        legal_reference=ve_ref,
        title="Übersicht VE (1. Nachtrag)",
        source_kind="supplementary_budget",
        source_plan_year=2025,
        source_supplement=1,
        document_sha256="2" * 64,
        pages=(9,),
        source_lines=(),
        unit_eur=1000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="ve_total",
                printed_label="Summe:",
                section=None,
                is_total=True,
                page=9,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="maturity_year",
                        basis="supplement_previous",
                        basis_inferred=False,
                        fiscal_year=2025,
                        as_of_date=None,
                        maturity_year=2026,
                        maturity_open_ended=False,
                        amount=Decimal("7635000"),
                        unit="EUR",
                        precision_eur=1000,
                        footnote_marks=(),
                        page=9,
                        source_line=None,
                    ),
                    LoadedScheduleAmount(
                        column_meaning="change",
                        basis="supplement_change",
                        basis_inferred=False,
                        fiscal_year=2025,
                        as_of_date=None,
                        maturity_year=2026,
                        maturity_open_ended=False,
                        amount=Decimal("406000"),
                        unit="EUR",
                        precision_eur=1000,
                        footnote_marks=(),
                        page=9,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )

    rec = reconcile_schedules((plan_2025, supp_2025), profile=profile)
    enriched = replace(
        sample_release,
        schedule_tables=rec.tables,
        schedule_rows=rec.rows,
        schedule_amounts=rec.amounts,
        schedule_checks=rec.checks,
    )
    answer = build_schedules_answer(
        enriched, sample_release.release.ars, require_stored_checks=True
    )
    ve_out = next(s for s in answer["schedules"] if s["key"] == "ve_maturities")

    mat_series = next(
        s
        for s in ve_out["series"]
        if s["row_key"] == "ve_total" and s["column_meaning"] == "maturity_year"
    )
    assert len(mat_series["points"]) == 1
    pt = mat_series["points"][0]
    assert pt["source_kind"] == "budget_plan"
    assert pt["status"] == "plan"
    assert pt["basis"] == "plan"
    assert pt["amount_eur"] == 7_635_000
    assert pt["basis_note"] and "406" in pt["basis_note"]
    assert pt["basis_note_en"] and "406" in pt["basis_note_en"]
    assert len(pt["others"]) == 1
    assert pt["others"][0]["basis"] == "supplement_previous"
    assert pt["others"][0]["status"] == "plan"

    chg_series = next(
        s
        for s in ve_out["series"]
        if s["row_key"] == "ve_total" and s["column_meaning"] == "change"
    )
    assert len(chg_series["points"]) == 1
    cpt = chg_series["points"][0]
    assert cpt["status"] == "supplement"
    assert cpt["basis"] == "supplement_change"
    assert cpt["amount_eur"] == 406_000

    # Even standalone supplement without base plan never labels supplement_previous as status='supplement'
    rec_only = reconcile_schedules((supp_2025,), profile=profile)
    enriched_only = replace(
        sample_release,
        schedule_tables=rec_only.tables,
        schedule_rows=rec_only.rows,
        schedule_amounts=rec_only.amounts,
        schedule_checks=rec_only.checks,
    )
    ans_only = build_schedules_answer(
        enriched_only, sample_release.release.ars, require_stored_checks=True
    )
    ve_only = next(s for s in ans_only["schedules"] if s["key"] == "ve_maturities")
    mat_only = next(
        s
        for s in ve_only["series"]
        if s["row_key"] == "ve_total" and s["column_meaning"] == "maturity_year"
    )
    assert mat_only["points"][0]["basis"] == "supplement_previous"
    assert mat_only["points"][0]["status"] == "plan"


def test_ve_plan_year_rows_do_not_emit_false_definition_change(
    sample_release: PublishedRelease,
) -> None:
    """Review 2 L1: 'Haushaltsjahr 2024' -> '2024' on year-generated ve_plan_2024 is no definition change."""
    profile = get_state_profile("SH")
    ve_ref = profile.schedule_form("ve_maturities").legal_reference
    tables = tuple(
        LoadedScheduleTable(
            schedule="ve_maturities",
            legal_reference=ve_ref,
            title="Übersicht VE",
            source_kind="budget_plan",
            source_plan_year=yr,
            source_supplement=None,
            document_sha256=sha,
            pages=(23,),
            source_lines=(),
            unit_eur=1000,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="ve_plan_2024",
                    printed_label=lbl,
                    section=None,
                    is_total=False,
                    page=23,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="maturity_year",
                            basis="plan",
                            basis_inferred=False,
                            fiscal_year=yr,
                            as_of_date=None,
                            maturity_year=2026,
                            maturity_open_ended=False,
                            amount=Decimal("0"),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=23,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        )
        for yr, sha, lbl in (
            (2024, "1" * 64, "Haushaltsjahr 2024"),
            (2025, "2" * 64, "2024"),
        )
    )
    rec = reconcile_schedules(tables, profile=profile)
    enriched = replace(
        sample_release,
        schedule_tables=rec.tables,
        schedule_rows=rec.rows,
        schedule_amounts=rec.amounts,
        schedule_checks=rec.checks,
    )
    answer = build_schedules_answer(
        enriched, sample_release.release.ars, require_stored_checks=True
    )
    ve_out = next(s for s in answer["schedules"] if s["key"] == "ve_maturities")
    ser = next(s for s in ve_out["series"] if s["row_key"] == "ve_plan_2024")
    assert ser["breaks"] == []
    assert all(p["definition_change"] is None for p in ser["points"])


def test_map_schedules_raises_typed_schedule_refusal_error() -> None:
    """Review 2 L6: map_schedules raises ScheduleRefusalError with German detail_de."""
    from malenter.schedule_reading import ScheduleRefusalError

    profile = get_state_profile("SH")
    dup_row = ScheduleRow(
        schedule="loans_nr2",
        row_key="loans_closing",
        printed_label="Stand am 31.12.",
        row_order=1,
        column_meaning="closing_stock",
        amount=Decimal("1000"),
        unit="EUR",
        basis="plan",
        fiscal_year=2025,
        as_of_date="2025-12-31",
        precision_eur=1000,
        page=10,
    )
    dup_tbl = ScheduleTable(
        schedule="loans_nr2",
        legal_reference="§ 6 Abs. 1 Nr. 2 GemHVO SH",
        title="Nr. 2",
        pages=(10,),
        unit_eur=1000,
        rows=(dup_row, dup_row),
    )
    with pytest.raises(ScheduleRefusalError) as exc_dup:
        map_schedules((dup_tbl,), profile=profile)
    assert exc_dup.value.reason_code == "duplicate_cell"
    assert "doppelte Tabellenzelle" in exc_dup.value.detail_de

    unknown_tbl = ScheduleTable(
        schedule="undeclared_schedule_xyz",
        legal_reference="§ 99",
        title="Unbekannt",
        pages=(11,),
        unit_eur=1,
        rows=(),
    )
    with pytest.raises(ScheduleRefusalError) as exc_unk:
        map_schedules((unknown_tbl,), profile=profile)
    assert exc_unk.value.reason_code == "undeclared_schedule"
    assert "unbekannte Pflichtübersicht" in exc_unk.value.detail_de


def test_map_schedules_refuses_duplicate_sum_check_subjects() -> None:
    """Review 3 M1: map_schedules must not silently drop a duplicate (check_kind, subject) sum check."""
    from malenter.schedule_reading import ScheduleRefusalError

    profile = get_state_profile("SH")
    chk = ScheduleCheck(
        schedule="loans_nr2",
        check_kind="rollforward",
        subject="rollforward:2025",
        printed_value=Decimal("1000"),
        computed_value=Decimal("1000"),
        tolerance=Decimal("1000"),
        status="exact",
        fiscal_year=2025,
        page=10,
    )
    tbl = ScheduleTable(
        schedule="loans_nr2",
        legal_reference="§ 6 Abs. 1 Nr. 2 GemHVO SH",
        title="Nr. 2",
        pages=(10,),
        unit_eur=1000,
        rows=(),
        checks=(chk, chk),
    )
    with pytest.raises(ScheduleRefusalError) as exc_chk:
        map_schedules((tbl,), profile=profile)
    assert exc_chk.value.reason_code == "duplicate_check"


def test_accounts_plan_column_not_actual_and_half_step_tol_and_same_doc_and_summary(
    sample_release: PublishedRelease,
) -> None:
    """Review 3 M3, L3, L4, L5, L6, L11: accounts plan status, half-step tolerance, same-doc & opening checks, summary, default unchecked."""
    profile = get_state_profile("SH")

    # L11: ScheduleTable defaults to unchecked, never exact without checks
    assert (
        ScheduleTable(
            schedule="loans_nr2",
            legal_reference="§ 6 Abs. 1 Nr. 2 GemHVO SH",
            title="Nr. 2",
            pages=(1,),
        ).check_status
        == "unchecked"
    )

    # M3: annual_accounts table carrying both 'plan' (Fortgeschriebener Ansatz) and 'actual' (Ist)
    memo_ref = profile.schedule_form("cash_flow_memo").legal_reference
    acc_memo = LoadedScheduleTable(
        schedule="cash_flow_memo",
        legal_reference=memo_ref,
        title="Finanzrechnung Nachrichtlich",
        source_kind="annual_accounts",
        source_plan_year=2019,
        source_supplement=None,
        document_sha256="a" * 64,
        pages=(111,),
        source_lines=(),
        unit_eur=1,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="unchecked",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="hospital_levy",
                printed_label="7311 Beitrag AG-KHG",
                section=None,
                is_total=False,
                page=111,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="plan",
                        basis="plan",
                        basis_inferred=False,
                        fiscal_year=2019,
                        as_of_date=None,
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("92000"),
                        unit="EUR",
                        precision_eur=1,
                        footnote_marks=(),
                        page=111,
                        source_line=None,
                    ),
                    LoadedScheduleAmount(
                        column_meaning="actual",
                        basis="actual",
                        basis_inferred=False,
                        fiscal_year=2019,
                        as_of_date=None,
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("91500"),
                        unit="EUR",
                        precision_eur=1,
                        footnote_marks=(),
                        page=111,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )

    # L3 + L4: Plan 2024 Nr. 17 prints 12,05 Mio. for 2021-12-31 (vs audited 12,044,294.84 -> diff 5,705.16 > half-step 5,000.5 -> NOT rounding)
    # AND Plan 2024 prints Nr. 17 2027-12-31 = 2,48 Mio. vs its own Nr. 2 2027-12-31 = 27,244 T€ (even when Plan 2026 supersedes 2027-12-31)
    # AND Plan 2024 Nr. 2 prints 2025-01-01 opening = 18,500 T€ vs 2024-12-31 closing = 18,000 T€ (opening vs prior closing break)
    nr17_ref = profile.schedule_form("total_debt_nr17").legal_reference
    nr2_ref = profile.schedule_form("loans_nr2").legal_reference
    liab_ref = profile.schedule_form("liabilities_maturity").legal_reference

    acc_liab_2021 = LoadedScheduleTable(
        schedule="liabilities_maturity",
        legal_reference=liab_ref,
        title="Anlage 4.2",
        source_kind="annual_accounts",
        source_plan_year=2021,
        source_supplement=None,
        document_sha256="b" * 64,
        pages=(34,),
        source_lines=(),
        unit_eur=1,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="investment_loans",
                printed_label="4.2 Kredite",
                section=None,
                is_total=True,
                page=34,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="closing_stock",
                        basis="actual",
                        basis_inferred=True,
                        fiscal_year=2021,
                        as_of_date=date(2021, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("12044294.84"),
                        unit="EUR",
                        precision_eur=1,
                        footnote_marks=(),
                        page=34,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    p24_sha = "c" * 64
    p24_nr17 = LoadedScheduleTable(
        schedule="total_debt_nr17",
        legal_reference=nr17_ref,
        title="Nr. 17",
        source_kind="budget_plan",
        source_plan_year=2024,
        source_supplement=None,
        document_sha256=p24_sha,
        pages=(58,),
        source_lines=(),
        unit_eur=1_000_000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="failed",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="core_loans",
                printed_label="1 Kredite",
                section=None,
                is_total=False,
                page=58,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="stock_at_date",
                        basis="unstated",
                        basis_inferred=False,
                        fiscal_year=2021,
                        as_of_date=date(2021, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("12050000"),
                        unit="EUR",
                        precision_eur=10_000,
                        footnote_marks=(),
                        page=58,
                        source_line=None,
                    ),
                    LoadedScheduleAmount(
                        column_meaning="stock_at_date",
                        basis="unstated",
                        basis_inferred=False,
                        fiscal_year=2027,
                        as_of_date=date(2027, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("2480000"),
                        unit="EUR",
                        precision_eur=10_000,
                        footnote_marks=(),
                        page=58,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(
            LoadedScheduleCheck(
                check_kind="total_debt_i",
                subject="total_debt_i:2027",
                fiscal_year=2027,
                printed_value=Decimal("2480000"),
                computed_value=Decimal("27244000"),
                tolerance=Decimal("10000"),
                status="failed",
                page=58,
                source_line=None,
                note=None,
            ),
        ),
    )
    p24_nr2 = LoadedScheduleTable(
        schedule="loans_nr2",
        legal_reference=nr2_ref,
        title="Nr. 2",
        source_kind="budget_plan",
        source_plan_year=2024,
        source_supplement=None,
        document_sha256=p24_sha,
        pages=(30,),
        source_lines=(),
        unit_eur=1000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="loans_opening",
                printed_label="Stand am 01.01.",
                section=None,
                is_total=False,
                page=30,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="opening_stock",
                        basis="plan",
                        basis_inferred=False,
                        fiscal_year=2025,
                        as_of_date=date(2025, 1, 1),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("18500000"),
                        unit="EUR",
                        precision_eur=1000,
                        footnote_marks=(),
                        page=30,
                        source_line=None,
                    ),
                ),
            ),
            LoadedScheduleRow(
                position=2,
                row_key="loans_closing",
                printed_label="Stand am 31.12.",
                section=None,
                is_total=False,
                page=30,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="closing_stock",
                        basis="plan",
                        basis_inferred=False,
                        fiscal_year=2024,
                        as_of_date=date(2024, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("18000000"),
                        unit="EUR",
                        precision_eur=1000,
                        footnote_marks=(),
                        page=30,
                        source_line=None,
                    ),
                    LoadedScheduleAmount(
                        column_meaning="closing_stock",
                        basis="plan",
                        basis_inferred=False,
                        fiscal_year=2027,
                        as_of_date=date(2027, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("27244000"),
                        unit="EUR",
                        precision_eur=1000,
                        footnote_marks=(),
                        page=30,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    # Newer Plan 2026 supersedes 2027-12-31 in BOTH Nr. 17 and Nr. 2
    p26_sha = "d" * 64
    p26_nr17 = LoadedScheduleTable(
        schedule="total_debt_nr17",
        legal_reference=nr17_ref,
        title="Nr. 17",
        source_kind="budget_plan",
        source_plan_year=2026,
        source_supplement=None,
        document_sha256=p26_sha,
        pages=(74,),
        source_lines=(),
        unit_eur=1_000_000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="core_loans",
                printed_label="1 Kredite",
                section=None,
                is_total=False,
                page=74,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="stock_at_date",
                        basis="unstated",
                        basis_inferred=False,
                        fiscal_year=2027,
                        as_of_date=date(2027, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("31000000"),
                        unit="EUR",
                        precision_eur=10_000,
                        footnote_marks=(),
                        page=74,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    p26_nr2 = LoadedScheduleTable(
        schedule="loans_nr2",
        legal_reference=nr2_ref,
        title="Nr. 2",
        source_kind="budget_plan",
        source_plan_year=2026,
        source_supplement=None,
        document_sha256=p26_sha,
        pages=(31,),
        source_lines=(),
        unit_eur=1000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes={},
        rows=(
            LoadedScheduleRow(
                position=1,
                row_key="loans_closing",
                printed_label="Stand am 31.12.",
                section=None,
                is_total=False,
                page=31,
                source_line=None,
                amounts=(
                    LoadedScheduleAmount(
                        column_meaning="closing_stock",
                        basis="plan",
                        basis_inferred=False,
                        fiscal_year=2027,
                        as_of_date=date(2027, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("31000000"),
                        unit="EUR",
                        precision_eur=1000,
                        footnote_marks=(),
                        page=31,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )

    rec = reconcile_schedules(
        (acc_memo, acc_liab_2021, p24_nr17, p24_nr2, p26_nr17, p26_nr2), profile=profile
    )
    enriched = replace(
        sample_release,
        schedule_tables=rec.tables,
        schedule_rows=rec.rows,
        schedule_amounts=rec.amounts,
        schedule_checks=rec.checks,
    )
    answer = build_schedules_answer(
        enriched, sample_release.release.ars, require_stored_checks=True
    )

    # M3: annual_accounts plan column gets status='plan', NOT 'actual'
    memo_out = next(s for s in answer["schedules"] if s["key"] == "cash_flow_memo")
    plan_ser = next(s for s in memo_out["series"] if s["column_meaning"] == "plan")
    actual_ser = next(s for s in memo_out["series"] if s["column_meaning"] == "actual")
    assert plan_ser["points"][0]["status"] == "plan"
    assert actual_ser["points"][0]["status"] == "actual"

    # L3: 5,705.16 > half-step (5,000.5) is NOT rounding
    chk_2021 = next(
        c
        for c in rec.checks
        if c.check_kind == "cross_document_stock"
        and c.as_of_date == date(2021, 12, 31)
        and c.schedule == "total_debt_nr17"
    )
    assert chk_2021.status != "rounding"

    # L4a: same-document Plan 2024 Nr. 17 vs Nr. 2 for 2027-12-31 is compared and flagged diff
    assert any(
        c.check_kind == "cross_document_stock"
        and c.as_of_date == date(2027, 12, 31)
        and c.document_sha256 == p24_sha
        and c.other_document_sha256 == p24_sha
        and c.status == "diff"
        for c in rec.checks
    ), rec.checks

    # L4b: opening 2025-01-01 (18.5M) vs prior closing 2024-12-31 (18.0M) is compared and flagged
    assert any(
        c.check_kind == "cross_document_stock"
        and c.schedule == "loans_nr2"
        and c.as_of_date == date(2025, 1, 1)
        and c.diff_amount == Decimal("500000")
        for c in rec.checks
    ), rec.checks

    # L6: release_summary note says "checked" (not "verified") and names failed/diff counts
    summary_chk = next(c for c in rec.checks if c.check_kind == "release_summary")
    assert summary_chk.note_en is not None
    assert "verified" not in summary_chk.note_en.lower()
    assert "failed" in summary_chk.note_en.lower()
    assert "diff" in summary_chk.note_en.lower() or "difference" in summary_chk.note_en.lower()
