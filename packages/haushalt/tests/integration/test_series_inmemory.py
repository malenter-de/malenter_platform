"""In-memory integration test for release-time flow/investment checks and old-release freeze abort."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from haushalt.freeze import freeze_release
from haushalt.instance import Amend, AreaConfig, DatasetConfig, HoldBack, InstanceConfig
from haushalt.load import MappedAmount, MappedLine, MappedReading, MappedTable, MappedUnit
from haushalt.release import format_release_summary, release
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter.freeze import ProblemError

from .test_supplement_2026 import _InMemoryReleaseDB

pytestmark = pytest.mark.integration


def _plan_with_financial(plan_year: int = 2026) -> MappedReading:
    unit_root = MappedUnit(
        slug="gesamtbudget",
        level="Gesamtbudget",
        key=None,
        code=None,
        name="Gesamtbudget",
        parent_index=None,
    )
    unit_leaf = MappedUnit(
        slug="produktbudget-11101",
        level="Produktbudget",
        key="11101",
        code="1.1.1",
        name="Gremien und Verwaltung",
        parent_index=0,
    )

    def _result_lines(page: int) -> tuple[MappedLine, ...]:
        rows = (
            (1, False, ("40",), "Steuern", 100_000),
            (10, True, (), "Ordentliche Erträge", 100_000),
            (11, False, ("50",), "Personalaufwendungen", 80_000),
            (18, True, (), "Ordentliche Aufwendungen", 80_000),
            (19, True, (), "Ergebnis der laufenden Verwaltungstätigkeit", 20_000),
            (26, True, (), "Jahresergebnis", 20_000),
        )
        return tuple(
            MappedLine(
                position=idx,
                row_no=row_no,
                item_no=None,
                breakdown=None,
                is_total=is_total,
                account_groups=groups,
                label=label,
                page=page,
                amounts=(
                    MappedAmount(
                        column_no=1,
                        kind="plan",
                        fiscal_year=plan_year,
                        amount_eur=amt,
                    ),
                ),
            )
            for idx, (row_no, is_total, groups, label, amt) in enumerate(rows)
        )

    def _financial_lines(page: int) -> tuple[MappedLine, ...]:
        rows = (
            (1, False, ("60",), "Steuern", 100_000),
            (9, True, (), "Einzahlungen lfd.", 100_000),
            (10, False, ("70",), "Personalauszahlungen", 80_000),
            (16, True, (), "Auszahlungen lfd.", 80_000),
            (17, True, (), "Saldo lfd.", 20_000),
            (18, False, ("68",), "Investitionszuwendungen", 10_000),
            (26, True, (), "Einzahlungen Investitionen", 10_000),
            (29, False, ("78",), "Baumaßnahmen", 40_000),
            (34, True, (), "Auszahlungen Investitionen", 40_000),
            (35, True, (), "Saldo Investitionen", -30_000),
            (36, True, (), "Finanzmittelüberschuss/-fehlbetrag", -10_000),
        )
        return tuple(
            MappedLine(
                position=idx,
                row_no=row_no,
                item_no=None,
                breakdown=None,
                is_total=is_total,
                account_groups=groups,
                label=label,
                page=page,
                amounts=(
                    MappedAmount(
                        column_no=1,
                        kind="plan",
                        fiscal_year=plan_year,
                        amount_eur=amt,
                    ),
                ),
            )
            for idx, (row_no, is_total, groups, label, amt) in enumerate(rows)
        )

    return MappedReading(
        units=(unit_root, unit_leaf),
        tables=(
            MappedTable(
                unit_index=0,
                statement="result",
                part=1,
                detailed=False,
                pages=(5,),
                check_status="exact",
                check_notes=None,
                lines=_result_lines(5),
            ),
            MappedTable(
                unit_index=1,
                statement="result",
                part=1,
                detailed=False,
                pages=(20,),
                check_status="exact",
                check_notes=None,
                lines=_result_lines(20),
            ),
            MappedTable(
                unit_index=0,
                statement="financial",
                part=1,
                detailed=False,
                pages=(6,),
                check_status="exact",
                check_notes=None,
                lines=_financial_lines(6),
            ),
            MappedTable(
                unit_index=1,
                statement="financial",
                part=1,
                detailed=False,
                pages=(21,),
                check_status="exact",
                check_notes=None,
                lines=_financial_lines(21),
            ),
        ),
    )


def test_release_stores_flow_and_investment_checks_and_missing_rows_abort_freeze(
    tmp_path: Path,
) -> None:
    """release() persists both check tables, summary reports them, and missing rows abort freeze."""
    inst = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000011", name="Musterdorf", level="municipality"),
        root_levels=("Gesamtbudget",),
        datasets=(
            DatasetConfig(
                id="haushalt",
                title="Haushalt",
                description="Test",
                licence="CC-BY-4.0",
                cadence="yearly",
            ),
        ),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )
    loads = [
        (
            1,
            2026,
            "budget_plan",
            "Haushaltsplan 2026",
            "a" * 64,
            30,
            date(2026, 1, 15),
            None,
            None,
            _plan_with_financial(2026),
        )
    ]

    db = _InMemoryReleaseDB(area_name=inst.area.name, loads=loads)
    res = release(
        db,  # type: ignore[arg-type]
        inst,
        released_by="test",
        out_dir=tmp_path / "rel",
        topics=(),
    )
    assert res.released, format_release_summary(res)
    assert len(res.flow_checks) == 1
    assert res.flow_checks[0].status == "ok"
    assert len(res.investment_checks) == 1
    assert res.investment_checks[0].status == "exact"
    assert res.investment_checks[0].units_sum_eur == 40_000
    assert len(res.result_checks) == 1
    assert res.result_checks[0].whole_budget_diffs == ()

    summary = format_release_summary(res)
    assert "money-flow checks:" in summary
    assert "investment unit-sum checks:" in summary
    assert "whole-budget result checks:" in summary

    pub = db.to_published_release(ars=inst.area.ars, label=res.label or "2026-12-24.1")
    written = freeze_release(pub, tmp_path / "api_ok")
    rels = {p.relative_to(tmp_path / "api_ok").as_posix() for p in written}
    assert f"v1/budget/{inst.area.ars}/series.json" in rels
    assert f"v1/budget/{inst.area.ars}/comparisons/2026.json" in rels
    assert f"v1/budget/{inst.area.ars}/flow/2026.json" in rels
    assert f"v1/budget/{inst.area.ars}/investments/2026.json" in rels
    assert f"v1/budget/{inst.area.ars}/caveats.json" in rels

    # Removing published.haushalt_flow_check rows aborts freeze with re-release/re-freeze sentence.
    saved_flow = list(db.published_flow_checks)
    db.published_flow_checks.clear()
    pub_no_flow = db.to_published_release(ars=inst.area.ars, label=res.label or "2026-12-24.1")
    with pytest.raises(ValueError, match=r"haushalt release.*haushalt freeze"):
        freeze_release(pub_no_flow, tmp_path / "api_no_flow")
    assert not (tmp_path / "api_no_flow").exists()

    # Removing published.haushalt_investment_check rows also aborts freeze.
    db.published_flow_checks.extend(saved_flow)
    saved_inv = list(db.published_investment_checks)
    db.published_investment_checks.clear()
    pub_no_inv = db.to_published_release(ars=inst.area.ars, label=res.label or "2026-12-24.1")
    with pytest.raises(ValueError, match=r"haushalt release.*haushalt freeze"):
        freeze_release(pub_no_inv, tmp_path / "api_no_inv")
    assert not (tmp_path / "api_no_inv").exists()

    # Removing published.haushalt_result_check rows also aborts freeze.
    db.published_investment_checks.extend(saved_inv)
    saved_res = list(db.published_result_checks)
    db.published_result_checks.clear()
    pub_no_res = db.to_published_release(ars=inst.area.ars, label=res.label or "2026-12-24.1")
    with pytest.raises(ValueError, match=r"haushalt release.*haushalt freeze"):
        freeze_release(pub_no_res, tmp_path / "api_no_res")
    assert not (tmp_path / "api_no_res").exists()

    # Removing published.haushalt_supplement_check rows also aborts freeze.
    db.published_result_checks.extend(saved_res)
    saved_supp = list(db.published_supplement_checks)
    db.published_supplement_checks.clear()
    pub_no_supp = db.to_published_release(ars=inst.area.ars, label=res.label or "2026-12-24.1")
    with pytest.raises(ValueError, match=r"haushalt release.*haushalt freeze"):
        freeze_release(pub_no_supp, tmp_path / "api_no_supp")
    assert not (tmp_path / "api_no_supp").exists()

    # Removing published.haushalt_caveat_check rows also aborts freeze.
    db.published_supplement_checks.extend(saved_supp)
    saved_cav = list(db.published_caveat_checks)
    db.published_caveat_checks.clear()
    pub_no_cav = db.to_published_release(ars=inst.area.ars, label=res.label or "2026-12-24.1")
    with pytest.raises(ProblemError, match=r"published\.haushalt_caveat_check"):
        freeze_release(pub_no_cav, tmp_path / "api_no_cav")
    assert not (tmp_path / "api_no_cav").exists()

    # Removing published.haushalt_schedule_check rows also aborts freeze (pre-0039 release).
    db.published_caveat_checks.extend(saved_cav)
    db.published_schedule_checks.clear()
    pub_no_sched = db.to_published_release(ars=inst.area.ars, label=res.label or "2026-12-24.1")
    with pytest.raises(ProblemError, match=r"published\.haushalt_schedule_check"):
        freeze_release(pub_no_sched, tmp_path / "api_no_sched")
    assert not (tmp_path / "api_no_sched").exists()


def test_release_and_summary_record_whole_budget_result_and_financial_diffs(
    tmp_path: Path,
) -> None:
    """A release whose overall plan differs from its units stores and reports both halves."""
    import json

    unit_root = MappedUnit(
        slug="gesamtbudget",
        level="Gesamtbudget",
        key=None,
        code=None,
        name="Gesamtbudget",
        parent_index=None,
    )
    unit_leaf = MappedUnit(
        slug="produktbudget-11101",
        level="Produktbudget",
        key="11101",
        code="1.1.1",
        name="Gremien und Verwaltung",
        parent_index=0,
    )

    def _res_lines(page: int, *, actual_exp: int) -> tuple[MappedLine, ...]:
        rows = (
            (1, False, ("40",), "Steuern", 100_000, 100_000),
            (10, True, (), "Ordentliche Erträge", 100_000, 100_000),
            (11, False, ("50",), "Personalaufwendungen", actual_exp, 80_000),
            (18, True, (), "Ordentliche Aufwendungen", actual_exp, 80_000),
            (
                19,
                True,
                (),
                "Ergebnis der laufenden Verwaltungstätigkeit",
                100_000 - actual_exp,
                20_000,
            ),
            (26, True, (), "Jahresergebnis", 100_000 - actual_exp, 20_000),
        )
        return tuple(
            MappedLine(
                position=idx,
                row_no=row_no,
                item_no=None,
                breakdown=None,
                is_total=is_total,
                account_groups=groups,
                label=label,
                page=page,
                amounts=(
                    MappedAmount(column_no=1, kind="result", fiscal_year=2024, amount_eur=act_amt),
                    MappedAmount(column_no=2, kind="plan", fiscal_year=2026, amount_eur=plan_amt),
                ),
            )
            for idx, (row_no, is_total, groups, label, act_amt, plan_amt) in enumerate(rows)
        )

    def _fin_lines(page: int, *, borrowing: int | None = None) -> tuple[MappedLine, ...]:
        rows: list[tuple[int, bool, tuple[str, ...], str, int]] = [
            (1, False, ("60",), "Steuern", 100_000),
            (9, True, (), "Einzahlungen lfd.", 100_000),
            (10, False, ("70",), "Personalauszahlungen", 80_000),
            (16, True, (), "Auszahlungen lfd.", 80_000),
            (17, True, (), "Saldo lfd.", 20_000),
            (18, False, ("68",), "Investitionszuwendungen", 10_000),
            (26, True, (), "Einzahlungen Investitionen", 10_000),
            (29, False, ("78",), "Baumaßnahmen", 40_000),
            (34, True, (), "Auszahlungen Investitionen", 40_000),
            (35, True, (), "Saldo Investitionen", -30_000),
            (36, True, (), "Finanzmittelüberschuss/-fehlbetrag", -10_000),
        ]
        if borrowing is not None:
            rows.extend(
                [
                    (37, False, ("69",), "Kreditaufnahme", borrowing),
                    (43, True, (), "Finanzierungsmittel", borrowing),
                    (44, True, (), "Änderung des Finanzmittelbestandes", -10_000 + borrowing),
                ]
            )
        return tuple(
            MappedLine(
                position=idx,
                row_no=row_no,
                item_no=None,
                breakdown=None,
                is_total=is_total,
                account_groups=groups,
                label=label,
                page=page,
                amounts=(MappedAmount(column_no=1, kind="plan", fiscal_year=2026, amount_eur=amt),),
            )
            for idx, (row_no, is_total, groups, label, amt) in enumerate(rows)
        )

    reading = MappedReading(
        units=(unit_root, unit_leaf),
        tables=(
            MappedTable(
                unit_index=0,
                statement="result",
                part=1,
                detailed=False,
                pages=(5,),
                check_status="exact",
                check_notes=None,
                lines=_res_lines(5, actual_exp=122_234),
            ),
            MappedTable(
                unit_index=1,
                statement="result",
                part=1,
                detailed=False,
                pages=(20,),
                check_status="exact",
                check_notes=None,
                lines=_res_lines(20, actual_exp=80_000),
            ),
            MappedTable(
                unit_index=0,
                statement="financial",
                part=1,
                detailed=False,
                pages=(6,),
                check_status="exact",
                check_notes=None,
                lines=_fin_lines(6, borrowing=20_000),
            ),
            MappedTable(
                unit_index=1,
                statement="financial",
                part=1,
                detailed=False,
                pages=(21,),
                check_status="exact",
                check_notes=None,
                lines=_fin_lines(21),
            ),
        ),
    )

    inst = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000011", name="Musterdorf", level="municipality"),
        root_levels=("Gesamtbudget",),
        datasets=(
            DatasetConfig(
                id="haushalt",
                title="Haushalt",
                description="Test",
                licence="CC-BY-4.0",
                cadence="yearly",
            ),
        ),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )
    db = _InMemoryReleaseDB(
        area_name=inst.area.name,
        loads=[
            (
                1,
                2026,
                "budget_plan",
                "Haushaltsplan 2026",
                "b" * 64,
                30,
                date(2026, 1, 15),
                None,
                None,
                reading,
            )
        ],
    )
    res = release(db, inst, released_by="test", out_dir=tmp_path / "rel", topics=())  # type: ignore[arg-type]
    assert res.released, format_release_summary(res)

    res_2024 = next(
        c for c in res.result_checks if c.fiscal_year == 2024 and c.view_basis == "default"
    )
    assert any(
        d["measure"] == "expenses" and d["diff_eur"] == 42_234 for d in res_2024.whole_budget_diffs
    )
    inv_2026 = next(
        c for c in res.investment_checks if c.fiscal_year == 2026 and c.view_basis == "default"
    )
    assert any(
        d["field"] == "borrowing" and d["diff_eur"] == 20_000 for d in inv_2026.whole_budget_diffs
    )

    summary = format_release_summary(res)
    assert "whole-budget financial diffs: 1" in summary
    assert "borrowing" in summary
    assert "whole-budget result checks:" in summary
    assert "42234 EUR" in summary

    pub = db.to_published_release(ars=inst.area.ars, label=res.label or "2026-12-24.1")
    api_dir = tmp_path / "api"
    freeze_release(pub, api_dir)
    cmp_2024 = json.loads(
        (api_dir / f"v1/budget/{inst.area.ars}/comparisons/2024.json").read_text("utf-8")
    )
    assert any(
        d["measure"] == "expenses" and d["diff_eur"] == 42_234
        for d in cmp_2024["default"]["whole_budget_result_diffs"]
    )
    inv_2026_json = json.loads(
        (api_dir / f"v1/budget/{inst.area.ars}/investments/2026.json").read_text("utf-8")
    )
    assert any(
        d["field"] == "borrowing" and d["diff_eur"] == 20_000
        for d in inv_2026_json["default"]["whole_budget_financial_diffs"]
    )


def test_release_with_correction_and_withheld_table_freezes_from_published_rows(
    tmp_path: Path,
) -> None:
    """The caveat counts the release stored are found again in the published rows alone."""
    inst = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000012", name="Musterdorf", level="municipality"),
        root_levels=("Gesamtbudget",),
        datasets=(
            DatasetConfig(
                id="haushalt",
                title="Haushalt",
                description="Test",
                licence="CC-BY-4.0",
                cadence="yearly",
            ),
        ),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )
    mapped = _plan_with_financial(2026)
    # An amended table is checked again as a whole, so the leaf prints every row of the form.
    leaf_result = mapped.tables[1]
    printed = {line.row_no: line for line in leaf_result.lines}
    template = leaf_result.lines[0]
    lines = tuple(
        replace(
            printed.get(row_no, replace(template, account_groups=(), label=f"Zeile {row_no}")),
            position=row_no - 1,
            row_no=row_no,
            amounts=(
                replace(
                    template.amounts[0],
                    amount_eur=90_000
                    if row_no == 11
                    else printed[row_no].amounts[0].amount_eur
                    if row_no in printed
                    else 20_000
                    if row_no == 23
                    else 0,
                ),
            ),
        )
        for row_no in range(1, 27)
    )
    mapped = replace(
        mapped,
        tables=(
            mapped.tables[0],
            replace(leaf_result, lines=lines, check_status="incomplete"),
            *mapped.tables[2:],
        ),
    )
    loads = [
        (
            1,
            2026,
            "budget_plan",
            "Haushaltsplan 2026",
            "a" * 64,
            30,
            date(2026, 1, 15),
            None,
            None,
            mapped,
        )
    ]
    db = _InMemoryReleaseDB(area_name=inst.area.name, loads=loads)
    res = release(
        db,  # type: ignore[arg-type]
        inst,
        released_by="test",
        out_dir=tmp_path / "rel",
        topics=(),
        corrections=(
            Amend(
                plan_year=2026,
                statement="result",
                level="Produktbudget",
                key="11101",
                page=20,
                row=11,
                column=1,
                printed=90_000,
                corrected=80_000,
                note="Druckfehler",
            ),
            HoldBack(
                plan_year=2026,
                reason="Test",
                level="Produktbudget",
                key="11101",
                statement="financial",
            ),
        ),
    )
    assert res.released, format_release_summary(res)
    assert res.caveat_checks[0].total_corrections_count == 1
    assert res.caveat_checks[0].held_back_financial_count == 1

    pub = db.to_published_release(ars=inst.area.ars, label=res.label or "2026-12-24.1")
    freeze_release(pub, tmp_path / "api")


def test_release_writes_schedules_and_checks_csv_matching_datapackage(tmp_path: Path) -> None:
    """Findings 1 & 3: schedules.csv and schedule_checks.csv align with datapackage.json and column values."""
    import csv
    import json
    from decimal import Decimal

    from haushalt.schedules import (
        MappedScheduleAmount,
        MappedScheduleRow,
        MappedScheduleSumCheck,
        MappedScheduleTable,
    )

    inst = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000013", name="Musterdorf", level="municipality"),
        root_levels=("Gesamtbudget",),
        datasets=(
            DatasetConfig(
                id="haushalt",
                title="Haushalt",
                description="Test",
                licence="CC-BY-4.0",
                cadence="yearly",
            ),
        ),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )
    sched_tbl = MappedScheduleTable(
        schedule="loans_nr2",
        legal_reference="§ 6 Abs. 1 Nr. 2 GemHVO SH",
        title="Übersicht über die Verbindlichkeiten aus Krediten",
        pages=(14,),
        source_lines=(),
        unit_eur=1000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="failed",
        check_notes="Printed total off by 1000",
        footnotes_json=None,
        rows=(
            MappedScheduleRow(
                position=1,
                row_key="loans_closing",
                printed_label="Stand am 31.12.",
                section=None,
                is_total=False,
                page=14,
                source_line=None,
                amounts=(
                    MappedScheduleAmount(
                        column_meaning="closing_stock",
                        basis="plan",
                        basis_inferred=False,
                        fiscal_year=2026,
                        as_of_date=date(2026, 12, 31),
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
        sum_checks=(
            MappedScheduleSumCheck(
                check_kind="rollforward",
                subject="rollforward:2026",
                fiscal_year=2026,
                printed_value=Decimal("20000000"),
                computed_value=Decimal("19999000"),
                tolerance=Decimal("1000"),
                status="failed",
                page=14,
                source_line=None,
                note=None,
            ),
        ),
    )
    mapped = replace(_plan_with_financial(2026), schedules=(sched_tbl,))
    db = _InMemoryReleaseDB(
        area_name=inst.area.name,
        loads=[
            (
                1,
                2026,
                "budget_plan",
                "Haushaltsplan 2026",
                "c" * 64,
                30,
                date(2026, 1, 15),
                None,
                None,
                mapped,
            )
        ],
    )
    out_dir = tmp_path / "rel"
    res = release(db, inst, released_by="test", out_dir=out_dir, topics=())  # type: ignore[arg-type]
    assert res.released, format_release_summary(res)
    assert res.out_dir is not None
    rel_dir = res.out_dir

    dp = json.loads((rel_dir / "datapackage.json").read_text(encoding="utf-8"))
    dp_fields = {r["path"]: [f["name"] for f in r["schema"]["fields"]] for r in dp["resources"]}
    assert "schedules.csv" in dp_fields
    assert "schedule_checks.csv" in dp_fields

    for fname in ("schedules.csv", "schedule_checks.csv"):
        with (rel_dir / fname).open(encoding="utf-8", newline="") as fh:
            raw_rows = list(csv.reader(fh))
        for row in raw_rows[1:]:
            assert len(row) == len(raw_rows[0]), (
                f"{fname}: row length {len(row)} != {len(raw_rows[0])}"
            )
        assert raw_rows[0] == dp_fields[fname]
        assert "release_id" not in raw_rows[0]
        assert raw_rows[0][0] == "ars"

    with (rel_dir / "schedule_checks.csv").open(encoding="utf-8", newline="") as fh:
        chk_dicts = list(csv.DictReader(fh))
    sum_row = next(r for r in chk_dicts if r["check_kind"] == "printed_sum")
    assert sum_row["observed_basis"] == ""
    assert sum_row["expected_basis"] == ""
    assert "Gedruckter Wert" in sum_row["note"]
    assert "Printed value" in sum_row["note_en"]


def test_release_writes_schedule_tables_csv_with_metadata_and_empty_notices(tmp_path: Path) -> None:
    """Finding 10: release exports schedule_tables.csv with titles, units, statuses, empty notices, and footnotes."""
    import csv
    import json
    from decimal import Decimal

    from haushalt.schedules import (
        MappedScheduleAmount,
        MappedScheduleRow,
        MappedScheduleTable,
    )

    inst = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000014", name="Musterdorf", level="municipality"),
        root_levels=("Gesamtbudget",),
        datasets=(
            DatasetConfig(
                id="haushalt",
                title="Haushalt",
                description="Test",
                licence="CC-BY-4.0",
                cadence="yearly",
            ),
        ),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )
    loans_tbl = MappedScheduleTable(
        schedule="loans_nr2",
        legal_reference="§ 6 Abs. 1 Nr. 2 GemHVO SH",
        title="Übersicht über die Verbindlichkeiten aus Krediten",
        pages=(14, 15),
        source_lines=(),
        unit_eur=1000,
        is_empty_notice=False,
        empty_notice_text=None,
        check_status="exact",
        check_notes=None,
        footnotes_json=json.dumps({"1": "Ohne innere Darlehen"}, ensure_ascii=False),
        rows=(
            MappedScheduleRow(
                position=1,
                row_key="loans_closing",
                printed_label="Stand am 31.12.",
                section=None,
                is_total=False,
                page=14,
                source_line=None,
                amounts=(
                    MappedScheduleAmount(
                        column_meaning="closing_stock",
                        basis="plan",
                        basis_inferred=False,
                        fiscal_year=2026,
                        as_of_date=date(2026, 12, 31),
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("20000000"),
                        unit="EUR",
                        precision_eur=1000,
                        footnote_marks=("1",),
                        page=14,
                        source_line=None,
                    ),
                ),
            ),
        ),
        sum_checks=(),
    )
    empty_tbl = MappedScheduleTable(
        schedule="reserves_nr4",
        legal_reference="§ 6 Abs. 1 Nr. 4 GemHVO SH",
        title="Rücklagenübersicht",
        pages=(28,),
        source_lines=(),
        unit_eur=None,
        is_empty_notice=True,
        empty_notice_text="Fehlanzeige",
        check_status="empty_notice",
        check_notes=None,
        footnotes_json=None,
        rows=(),
        sum_checks=(),
    )
    mapped = replace(_plan_with_financial(2026), schedules=(loans_tbl, empty_tbl))
    db = _InMemoryReleaseDB(
        area_name=inst.area.name,
        loads=[
            (
                1,
                2026,
                "budget_plan",
                "Haushaltsplan 2026",
                "d" * 64,
                30,
                date(2026, 1, 15),
                None,
                None,
                mapped,
            )
        ],
    )
    out_dir = tmp_path / "rel"
    res = release(db, inst, released_by="test", out_dir=out_dir, topics=())  # type: ignore[arg-type]
    assert res.released, format_release_summary(res)
    assert res.out_dir is not None
    rel_dir = res.out_dir

    dp = json.loads((rel_dir / "datapackage.json").read_text(encoding="utf-8"))
    dp_fields = {r["path"]: [f["name"] for f in r["schema"]["fields"]] for r in dp["resources"]}
    manifest = json.loads((rel_dir / "manifest.json").read_text(encoding="utf-8"))
    manifest_paths = {f["path"] for f in manifest["files"]}

    assert "schedule_tables.csv" in dp_fields
    assert "schedule_tables.csv" in manifest_paths
    assert (rel_dir / "schedule_tables.csv").is_file()

    with (rel_dir / "schedule_tables.csv").open(encoding="utf-8", newline="") as fh:
        raw_rows = list(csv.reader(fh))
    assert raw_rows[0] == dp_fields["schedule_tables.csv"]
    assert "release_id" not in raw_rows[0]

    with (rel_dir / "schedule_tables.csv").open(encoding="utf-8", newline="") as fh:
        tbl_dicts = {r["schedule"]: r for r in csv.DictReader(fh)}

    assert tbl_dicts["loans_nr2"]["title"] == "Übersicht über die Verbindlichkeiten aus Krediten"
    assert tbl_dicts["loans_nr2"]["pages"] == "14 15"
    assert tbl_dicts["loans_nr2"]["unit_eur"] == "1000"
    assert tbl_dicts["loans_nr2"]["is_empty_notice"] == "false"
    assert tbl_dicts["loans_nr2"]["check_status"] == "exact"
    assert json.loads(tbl_dicts["loans_nr2"]["footnotes"]) == {"1": "Ohne innere Darlehen"}

    assert tbl_dicts["reserves_nr4"]["title"] == "Rücklagenübersicht"
    assert tbl_dicts["reserves_nr4"]["is_empty_notice"] == "true"
    assert tbl_dicts["reserves_nr4"]["empty_notice_text"] == "Fehlanzeige"
    assert tbl_dicts["reserves_nr4"]["check_status"] == "empty_notice"
    assert tbl_dicts["reserves_nr4"]["footnotes"] == ""


def test_release_refuses_pre_0039_loads_with_load_release_freeze_hint(tmp_path: Path) -> None:
    """Finding 11: cutting a release from loads predating migration 0039 raises ReleaseError."""
    from haushalt.release import ReleaseError
    from haushalt.schedules import SCHEDULE_CHECK_REFREEZE_HINT

    inst = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000015", name="Musterdorf", level="municipality"),
        root_levels=("Gesamtbudget",),
        datasets=(
            DatasetConfig(
                id="haushalt",
                title="Haushalt",
                description="Test",
                licence="CC-BY-4.0",
                cadence="yearly",
            ),
        ),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )
    mapped = _plan_with_financial(2026)

    # Pre-0039 load: 19-column row from haushalt.current_load with schedules_unreadable = NULL.
    db_pre = _InMemoryReleaseDB(
        area_name=inst.area.name,
        loads=[
            (
                1,
                2026,
                "budget_plan",
                "Haushaltsplan 2026",
                "e" * 64,
                30,
                date(2026, 1, 15),
                None,
                None,
                mapped,
            )
        ],
    )
    db_pre._load_meta = [(*meta, None, None) for meta in db_pre._load_meta]

    with pytest.raises(ReleaseError) as exc_info:
        release(db_pre, inst, released_by="test", out_dir=tmp_path / "rel-pre", topics=())  # type: ignore[arg-type]
    assert SCHEDULE_CHECK_REFREEZE_HINT in str(exc_info.value)
    assert "just budget-load" in str(exc_info.value)
    assert "just budget-release" in str(exc_info.value)
    assert "just budget-freeze" in str(exc_info.value)
    assert not db_pre.published_schedule_checks

    # Post-0039 load with schedules_unreadable = [] succeeds even if no schedules are present.
    db_post = _InMemoryReleaseDB(
        area_name=inst.area.name,
        loads=[
            (
                1,
                2026,
                "budget_plan",
                "Haushaltsplan 2026",
                "f" * 64,
                30,
                date(2026, 1, 15),
                None,
                None,
                mapped,
            )
        ],
    )
    db_post._load_meta = [(*meta, None, []) for meta in db_post._load_meta]
    res_post = release(db_post, inst, released_by="test", out_dir=tmp_path / "rel-post", topics=())  # type: ignore[arg-type]
    assert res_post.released, format_release_summary(res_post)


def test_release_checks_loans_against_financial_statement_including_planning_years_and_accounts(
    tmp_path: Path,
) -> None:
    """Review 5 Finding 5: release compares borrowing/redemption against rows 37 & 40 for budget, planning, and accounts years."""
    from decimal import Decimal

    from haushalt.schedules import (
        MappedScheduleAmount,
        MappedScheduleRow,
        MappedScheduleTable,
    )

    inst = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000016", name="Musterdorf", level="municipality"),
        root_levels=("Gesamtbudget",),
        datasets=(
            DatasetConfig(
                id="haushalt",
                title="Haushalt",
                description="Test",
                licence="CC-BY-4.0",
                cadence="yearly",
            ),
        ),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )

    def _plan_with_financing(
        plan_year: int,
        *,
        borr_by_yr: dict[int, int],
        red_by_yr: dict[int, int],
        sched_borr: dict[int, str],
        sched_red: dict[int, str],
    ) -> MappedReading:
        base = _plan_with_financial(plan_year)
        extra_fin_lines = (
            MappedLine(
                position=100,
                row_no=37,
                item_no=None,
                breakdown=None,
                is_total=False,
                account_groups=("692",),
                label="Einzahlungen aus der Aufnahme von Krediten für Investitionen",
                page=6,
                amounts=tuple(
                    MappedAmount(
                        column_no=idx + 1,
                        kind="plan",
                        fiscal_year=fy,
                        amount_eur=val,
                    )
                    for idx, (fy, val) in enumerate(sorted(borr_by_yr.items()))
                ),
            ),
            MappedLine(
                position=101,
                row_no=40,
                item_no=None,
                breakdown=None,
                is_total=False,
                account_groups=("792",),
                label="Auszahlungen für die Tilgung von Krediten für Investitionen",
                page=6,
                amounts=tuple(
                    MappedAmount(
                        column_no=idx + 1,
                        kind="plan",
                        fiscal_year=fy,
                        amount_eur=-abs(val),
                    )
                    for idx, (fy, val) in enumerate(sorted(red_by_yr.items()))
                ),
            ),
        )
        new_tables = tuple(
            replace(t, lines=(*t.lines, *extra_fin_lines))
            if (t.unit_index == 0 and t.statement == "financial")
            else t
            for t in base.tables
        )
        loans_tbl = MappedScheduleTable(
            schedule="loans_nr2",
            legal_reference="§ 6 Abs. 1 Nr. 2 GemHVO SH",
            title="Übersicht über die Verbindlichkeiten aus Krediten",
            pages=(31,),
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
                    row_key="loans_borrowing",
                    printed_label="+ Kreditaufnahmen",
                    section=None,
                    is_total=False,
                    page=31,
                    source_line=None,
                    amounts=tuple(
                        MappedScheduleAmount(
                            column_meaning="inflow",
                            basis="plan",
                            basis_inferred=False,
                            fiscal_year=fy,
                            as_of_date=None,
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal(val),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=31,
                            source_line=None,
                        )
                        for fy, val in sorted(sched_borr.items())
                    ),
                ),
                MappedScheduleRow(
                    position=2,
                    row_key="loans_repayment",
                    printed_label="- Tilgung",
                    section=None,
                    is_total=False,
                    page=31,
                    source_line=None,
                    amounts=tuple(
                        MappedScheduleAmount(
                            column_meaning="outflow",
                            basis="plan",
                            basis_inferred=False,
                            fiscal_year=fy,
                            as_of_date=None,
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal(val),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=31,
                            source_line=None,
                        )
                        for fy, val in sorted(sched_red.items())
                    ),
                ),
            ),
            sum_checks=(),
        )
        return replace(base, tables=new_tables, schedules=(loans_tbl,))

    plan_2024 = _plan_with_financing(
        2024,
        borr_by_yr={2024: 2_000_000},
        red_by_yr={2024: 1_000_000},
        sched_borr={2024: "2000000"},
        sched_red={2024: "1000000"},
    )
    # Plan 2026 also prints 2024 as actual (superseding 2024 plan in selected_rows),
    # plus 2026 budget year (exact) and 2027 planning year (borrowing differs by +500k).
    plan_2026 = _plan_with_financing(
        2026,
        borr_by_yr={2026: 5_000_000, 2027: 8_000_000},
        red_by_yr={2026: 1_200_000, 2027: 1_500_000},
        sched_borr={2026: "5000000", 2027: "8500000"},
        sched_red={2026: "1200000", 2027: "1500000"},
    )
    # Add a 2024 actual row into Plan 2026's loans_nr2 so Plan 2024's 2024 plan row is non-selected
    p26_loans = plan_2026.schedules[0]
    p26_loans = replace(
        p26_loans,
        rows=(
            replace(
                p26_loans.rows[0],
                amounts=(
                    MappedScheduleAmount(
                        column_meaning="inflow",
                        basis="actual",
                        basis_inferred=False,
                        fiscal_year=2024,
                        as_of_date=None,
                        maturity_year=None,
                        maturity_open_ended=False,
                        amount=Decimal("1800000"),
                        unit="EUR",
                        precision_eur=1000,
                        footnote_marks=(),
                        page=31,
                        source_line=None,
                    ),
                    *p26_loans.rows[0].amounts,
                ),
            ),
            p26_loans.rows[1],
        ),
    )
    plan_2026 = replace(plan_2026, schedules=(p26_loans,))

    db = _InMemoryReleaseDB(
        area_name=inst.area.name,
        loads=[
            (
                1,
                2024,
                "budget_plan",
                "Haushaltsplan 2024",
                "1" * 64,
                30,
                date(2024, 1, 15),
                None,
                None,
                plan_2024,
            ),
            (
                2,
                2026,
                "budget_plan",
                "Haushaltsplan 2026",
                "2" * 64,
                30,
                date(2026, 1, 15),
                None,
                None,
                plan_2026,
            ),
        ],
    )
    res = release(db, inst, released_by="test", out_dir=tmp_path / "rel-fs", topics=())  # type: ignore[arg-type]
    assert res.released, format_release_summary(res)

    pub = db.to_published_release(ars=inst.area.ars, label=res.label or "2026-12-27.1")
    borr_chks = [c for c in pub.schedule_checks if c.check_kind == "financial_statement_borrowing"]
    red_chks = [c for c in pub.schedule_checks if c.check_kind == "financial_statement_redemption"]

    # Budget year 2026 checked
    assert any(c.fiscal_year == 2026 and c.status == "exact" for c in borr_chks), borr_chks
    assert any(c.fiscal_year == 2026 and c.status == "exact" for c in red_chks), red_chks
    # Planning year 2027 checked (borrowing diff +500k stored as check, redemption exact)
    assert any(
        c.fiscal_year == 2027 and c.status == "diff" and c.diff_amount == Decimal("500000")
        for c in borr_chks
    ), borr_chks
    assert any(c.fiscal_year == 2027 and c.status == "exact" for c in red_chks), red_chks
    # Plan 2024's own 2024 plan borrowing held against Plan 2024's financial plan even with 2024 actual present
    assert any(
        c.fiscal_year == 2024
        and c.source_plan_year == 2024
        and c.observed_basis == "plan"
        and c.status == "exact"
        for c in borr_chks
    ), borr_chks


def test_release_checks_supplement_and_accounts_debt_flows_against_own_financial_statement(
    tmp_path: Path,
) -> None:
    """Review 1 M1: supplement Nr. 2 checks against haushalt_supplement_overall; plan & accounts against their own statements."""
    from decimal import Decimal

    from haushalt.schedules import (
        MappedScheduleAmount,
        MappedScheduleRow,
        MappedScheduleTable,
    )

    inst = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000017", name="Musterdorf", level="municipality"),
        root_levels=("Gesamtbudget",),
        datasets=(
            DatasetConfig(
                id="haushalt",
                title="Haushalt",
                description="Test",
                licence="CC-BY-4.0",
                cadence="yearly",
            ),
        ),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )

    def _overall_result(
        yr: int, page: int, *, kind: str = "plan", overall: bool = True
    ) -> tuple[MappedLine, ...]:
        rows = (
            (
                (1, False, ("40",), "Steuern", 100_000),
                (10, True, (), "Ordentliche Erträge", 100_000),
                (11, False, ("50",), "Personalaufwendungen", 80_000),
                (17, True, (), "Ordentliche Aufwendungen", 80_000),
                (18, True, (), "Ergebnis der laufenden Verwaltungstätigkeit", 20_000),
                (22, True, (), "Jahresergebnis", 20_000),
            )
            if overall
            else (
                (1, False, ("40",), "Steuern", 100_000),
                (10, True, (), "Ordentliche Erträge", 100_000),
                (11, False, ("50",), "Personalaufwendungen", 80_000),
                (18, True, (), "Ordentliche Aufwendungen", 80_000),
                (19, True, (), "Ergebnis der laufenden Verwaltungstätigkeit", 20_000),
                (23, True, (), "Jahresergebnis vor Rücklagen", 20_000),
                (26, True, (), "Jahresergebnis", 20_000),
            )
        )
        return tuple(
            MappedLine(
                position=idx,
                row_no=rn,
                item_no=None,
                breakdown=None,
                is_total=is_tot,
                account_groups=groups,
                label=lbl,
                page=page,
                amounts=(MappedAmount(1, kind, yr, amt),),
            )
            for idx, (rn, is_tot, groups, lbl, amt) in enumerate(rows, start=1)
        )

    def _overall_financial(
        yr: int,
        page: int,
        *,
        borr_by_yr: dict[int, int],
        red_by_yr: dict[int, int],
        kind: str = "plan",
    ) -> tuple[MappedLine, ...]:
        base_rows = (
            (1, False, ("60",), "Steuern", 100_000),
            (9, True, (), "Einzahlungen lfd.", 100_000),
            (10, False, ("70",), "Personalauszahlungen", 80_000),
            (16, True, (), "Auszahlungen lfd.", 80_000),
            (17, True, (), "Saldo lfd.", 20_000),
            (18, False, ("68",), "Investitionszuwendungen", 10_000),
            (26, True, (), "Einzahlungen Investitionen", 10_000),
            (29, False, ("78",), "Baumaßnahmen", 40_000),
            (34, True, (), "Auszahlungen Investitionen", 40_000),
            (35, True, (), "Saldo Investitionen", -30_000),
            (36, True, (), "Finanzmittelüberschuss/-fehlbetrag", -10_000),
        )
        lines = [
            MappedLine(
                position=idx,
                row_no=rn,
                item_no=None,
                breakdown=None,
                is_total=is_tot,
                account_groups=groups,
                label=lbl,
                page=page,
                amounts=(MappedAmount(1, kind, yr, amt),),
            )
            for idx, (rn, is_tot, groups, lbl, amt) in enumerate(base_rows, start=1)
        ]
        lines.append(
            MappedLine(
                position=100,
                row_no=37,
                item_no=None,
                breakdown=None,
                is_total=False,
                account_groups=("692",),
                label="Aufnahme von Krediten für Investitionen",
                page=page,
                amounts=tuple(
                    MappedAmount(idx + 1, kind, fy, val)
                    for idx, (fy, val) in enumerate(sorted(borr_by_yr.items()))
                ),
            )
        )
        lines.append(
            MappedLine(
                position=101,
                row_no=40,
                item_no=None,
                breakdown=None,
                is_total=False,
                account_groups=("792",),
                label="Tilgung von Krediten für Investitionen",
                page=page,
                amounts=tuple(
                    MappedAmount(idx + 1, kind, fy, -abs(val))
                    for idx, (fy, val) in enumerate(sorted(red_by_yr.items()))
                ),
            )
        )
        return tuple(lines)

    def _loans_table(
        page: int,
        *,
        borr: dict[int, tuple[str, str]],
        red: dict[int, tuple[str, str]],
        unit_eur: int = 1000,
    ) -> MappedScheduleTable:
        return MappedScheduleTable(
            schedule="loans_nr2",
            legal_reference="§ 6 Abs. 1 Nr. 2 GemHVO SH",
            title="Übersicht über die Verbindlichkeiten aus Krediten",
            pages=(page,),
            source_lines=(),
            unit_eur=unit_eur,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes_json=None,
            rows=(
                MappedScheduleRow(
                    position=1,
                    row_key="loans_borrowing",
                    printed_label="+ Kreditaufnahmen",
                    section=None,
                    is_total=False,
                    page=page,
                    source_line=None,
                    amounts=tuple(
                        MappedScheduleAmount(
                            column_meaning="inflow",
                            basis=basis,
                            basis_inferred=False,
                            fiscal_year=fy,
                            as_of_date=None,
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal(val),
                            unit="EUR",
                            precision_eur=unit_eur,
                            footnote_marks=(),
                            page=page,
                            source_line=None,
                        )
                        for fy, (basis, val) in sorted(borr.items())
                    ),
                ),
                MappedScheduleRow(
                    position=2,
                    row_key="loans_repayment",
                    printed_label="- Tilgung",
                    section=None,
                    is_total=False,
                    page=page,
                    source_line=None,
                    amounts=tuple(
                        MappedScheduleAmount(
                            column_meaning="outflow",
                            basis=basis,
                            basis_inferred=False,
                            fiscal_year=fy,
                            as_of_date=None,
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal(val),
                            unit="EUR",
                            precision_eur=unit_eur,
                            footnote_marks=(),
                            page=page,
                            source_line=None,
                        )
                        for fy, (basis, val) in sorted(red.items())
                    ),
                ),
            ),
            sum_checks=(),
        )

    plan_2026 = MappedReading(
        units=(
            MappedUnit("gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None),
            MappedUnit("gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None),
            MappedUnit("produktbudget-11101", "Produktbudget", "11101", "1.1.1", "Verwaltung", 1),
        ),
        tables=(
            MappedTable(
                0, "result", 1, False, (5,), "exact", None, _overall_result(2026, 5, overall=True)
            ),
            MappedTable(
                0,
                "financial",
                1,
                False,
                (6,),
                "exact",
                None,
                _overall_financial(
                    2026,
                    6,
                    borr_by_yr={2026: 14_084_100, 2027: 20_000_000},
                    red_by_yr={2026: 1_634_700, 2027: 1_700_000},
                ),
            ),
            MappedTable(
                1,
                "result",
                1,
                False,
                (10,),
                "exact",
                None,
                _overall_result(2026, 10, overall=False),
            ),
            MappedTable(
                1,
                "financial",
                1,
                False,
                (11,),
                "exact",
                None,
                _overall_financial(
                    2026,
                    11,
                    borr_by_yr={2026: 14_084_100, 2027: 20_000_000},
                    red_by_yr={2026: 1_634_700, 2027: 1_700_000},
                ),
            ),
            MappedTable(
                2,
                "result",
                1,
                False,
                (20,),
                "exact",
                None,
                _overall_result(2026, 20, overall=False),
            ),
            MappedTable(
                2,
                "financial",
                1,
                False,
                (21,),
                "exact",
                None,
                _overall_financial(
                    2026,
                    21,
                    borr_by_yr={2026: 14_084_100},
                    red_by_yr={2026: 1_634_700},
                ),
            ),
        ),
        schedules=(
            _loans_table(
                31,
                borr={
                    2025: ("actual", "3245000"),
                    2026: ("plan", "14084000"),
                    2027: ("plan", "20000000"),
                },
                red={
                    2025: ("actual", "1100000"),
                    2026: ("plan", "1635000"),
                    2027: ("plan", "1700000"),
                },
            ),
        ),
    )

    # 1st supplement 2026 amends row 37 (14,084,100 -> 4,688,000) and row 40 (-1,634,700 -> -1,467,700)
    # for 2026 only (no 2027 column in overall financial plan), while Nr. 2 updates 2026 & 2027.
    def _supp_res_lines(page: int, *, overall: bool) -> tuple[MappedLine, ...]:
        rows = (
            (
                (1, False, ("40",), "Steuern", 100_000),
                (10, True, (), "Ordentliche Erträge", 100_000),
                (11, False, ("50",), "Personalaufwendungen", 80_000),
                (17, True, (), "Ordentliche Aufwendungen", 80_000),
                (18, True, (), "Ergebnis der laufenden Verwaltungstätigkeit", 20_000),
                (22, True, (), "Jahresergebnis", 20_000),
            )
            if overall
            else (
                (1, False, ("40",), "Steuern", 100_000),
                (10, True, (), "Ordentliche Erträge", 100_000),
                (11, False, ("50",), "Personalaufwendungen", 80_000),
                (18, True, (), "Ordentliche Aufwendungen", 80_000),
                (19, True, (), "Ergebnis der laufenden Verwaltungstätigkeit", 20_000),
                (23, True, (), "Jahresergebnis vor Rücklagen", 20_000),
                (26, True, (), "Jahresergebnis", 20_000),
            )
        )
        return tuple(
            MappedLine(
                position=idx,
                row_no=rn,
                item_no=None,
                breakdown=None,
                is_total=is_tot,
                account_groups=groups,
                label=lbl,
                page=page,
                amounts=(
                    MappedAmount(1, "plan", 2026, amt, supplement_part="previous"),
                    MappedAmount(4, "plan", 2026, amt, supplement_part="new"),
                ),
            )
            for idx, (rn, is_tot, groups, lbl, amt) in enumerate(rows, start=1)
        )

    supp_fin_lines = tuple(
        MappedLine(
            position=idx,
            row_no=rn,
            item_no=None,
            breakdown=None,
            is_total=is_tot,
            account_groups=groups,
            label=lbl,
            page=30,
            amounts=(
                MappedAmount(1, "plan", 2026, prev_v, supplement_part="previous"),
                MappedAmount(4, "plan", 2026, new_v, supplement_part="new"),
            ),
        )
        for idx, (rn, is_tot, groups, lbl, prev_v, new_v) in enumerate(
            (
                (1, False, ("60",), "Steuern", 100_000, 100_000),
                (9, True, (), "Einzahlungen lfd.", 100_000, 100_000),
                (10, False, ("70",), "Personalauszahlungen", 80_000, 80_000),
                (16, True, (), "Auszahlungen lfd.", 80_000, 80_000),
                (17, True, (), "Saldo lfd.", 20_000, 20_000),
                (18, False, ("68",), "Investitionszuwendungen", 10_000, 10_000),
                (26, True, (), "Einzahlungen Investitionen", 10_000, 10_000),
                (29, False, ("78",), "Baumaßnahmen", 40_000, 40_000),
                (34, True, (), "Auszahlungen Investitionen", 40_000, 40_000),
                (35, True, (), "Saldo Investitionen", -30_000, -30_000),
                (36, True, (), "Finanzmittelüberschuss/-fehlbetrag", -10_000, -10_000),
                (37, False, ("692",), "Aufnahme von Krediten", 14_084_100, 4_688_000),
                (40, False, ("792",), "Tilgung von Krediten", -1_634_700, -1_467_700),
            ),
            start=1,
        )
    )
    supp_2026 = MappedReading(
        units=(
            MappedUnit("gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None),
            MappedUnit("produktbudget-11101", "Produktbudget", "11101", "1.1.1", "Verwaltung", 0),
        ),
        tables=(
            MappedTable(
                0, "result", 1, False, (28,), "exact", None, _supp_res_lines(28, overall=True)
            ),
            MappedTable(0, "financial", 1, False, (30,), "exact", None, supp_fin_lines),
            MappedTable(
                1, "result", 1, False, (32,), "exact", None, _supp_res_lines(32, overall=False)
            ),
            MappedTable(1, "financial", 1, False, (33,), "exact", None, supp_fin_lines),
        ),
        supplement=1,
        schedules=(
            _loans_table(
                14,
                borr={
                    2025: ("actual", "3245000"),
                    2026: ("plan", "4688000"),
                    2027: ("plan", "25000000"),
                },
                red={
                    2025: ("actual", "1100000"),
                    2026: ("plan", "1468000"),
                    2027: ("plan", "1900000"),
                },
            ),
        ),
    )

    acc_result_lines = tuple(
        MappedLine(
            position=idx,
            row_no=rn,
            item_no=None,
            breakdown=None,
            is_total=is_tot,
            account_groups=groups,
            label=lbl,
            page=10,
            amounts=(
                MappedAmount(5, "plan", 2025, amt),
                MappedAmount(6, "result", 2025, amt),
            ),
        )
        for idx, (rn, is_tot, groups, lbl, amt) in enumerate(
            (
                (1, False, ("40",), "Steuern", 100_000),
                (10, True, (), "Erträge", 100_000),
                (11, False, ("50",), "Personalaufwendungen", 80_000),
                (17, True, (), "Aufwendungen", 80_000),
                (18, True, (), "Ergebnis der laufenden Verwaltungstätigkeit", 20_000),
                (19, False, ("46",), "Finanzerträge", 0),
                (20, False, ("55",), "Zinsen und sonstige Finanzaufwendungen", 0),
                (21, True, (), "Finanzergebnis", 0),
                (22, True, (), "Jahresergebnis", 20_000),
            ),
            start=1,
        )
    )
    acc_fin_lines = tuple(
        MappedLine(
            position=idx,
            row_no=rn,
            item_no=None,
            breakdown=None,
            is_total=is_tot,
            account_groups=groups,
            label=lbl,
            page=12,
            amounts=(
                MappedAmount(5, "plan", 2025, amt),
                MappedAmount(6, "result", 2025, amt),
            ),
        )
        for idx, (rn, is_tot, groups, lbl, amt) in enumerate(
            (
                (1, False, ("60",), "Steuern", 100_000),
                (9, True, (), "Einzahlungen lfd.", 100_000),
                (10, False, ("70",), "Personalauszahlungen", 80_000),
                (16, True, (), "Auszahlungen lfd.", 80_000),
                (17, True, (), "Saldo lfd.", 20_000),
                (18, False, ("68",), "Investitionszuwendungen", 10_000),
                (26, True, (), "Einzahlungen Investitionen", 10_000),
                (29, False, ("78",), "Baumaßnahmen", 40_000),
                (34, True, (), "Auszahlungen Investitionen", 40_000),
                (35, True, (), "Saldo Investitionen", -30_000),
                (36, True, (), "Finanzmittelüberschuss/-fehlbetrag", -10_000),
                (37, False, ("692",), "Aufnahme von Krediten für Investitionen", 3_000_000),
                (40, False, ("792",), "Tilgung von Krediten für Investitionen", -1_100_000),
                (43, True, (), "Saldo aus Finanzierungstätigkeit", 1_900_000),
            ),
            start=1,
        )
    )
    # Annual accounts carry no loans_nr2 table (Nr. 2 stands only in plans/supplements);
    # the audited financial statement rows 37 & 40 are the reference for actual-year Nr. 2 flows.
    acc_2025 = MappedReading(
        units=(
            MappedUnit("jahresabschluss", "Jahresabschluss", None, None, "Jahresabschluss", None),
        ),
        tables=(
            MappedTable(0, "result", 1, False, (10,), "exact", None, acc_result_lines),
            MappedTable(0, "financial", 1, False, (12,), "exact", None, acc_fin_lines),
        ),
        schedules=(),
    )

    plan_2025 = MappedReading(
        units=(
            MappedUnit("gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None),
            MappedUnit("gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None),
            MappedUnit("produktbudget-11101", "Produktbudget", "11101", "1.1.1", "Verwaltung", 1),
        ),
        tables=(
            MappedTable(
                0, "result", 1, False, (5,), "exact", None, _overall_result(2025, 5, overall=True)
            ),
            MappedTable(
                0,
                "financial",
                1,
                False,
                (6,),
                "exact",
                None,
                _overall_financial(
                    2025,
                    6,
                    borr_by_yr={2025: 3_500_000},
                    red_by_yr={2025: 1_000_000},
                ),
            ),
            MappedTable(
                1,
                "result",
                1,
                False,
                (10,),
                "exact",
                None,
                _overall_result(2025, 10, overall=False),
            ),
            MappedTable(
                1,
                "financial",
                1,
                False,
                (11,),
                "exact",
                None,
                _overall_financial(
                    2025,
                    11,
                    borr_by_yr={2025: 3_500_000},
                    red_by_yr={2025: 1_000_000},
                ),
            ),
            MappedTable(
                2,
                "result",
                1,
                False,
                (20,),
                "exact",
                None,
                _overall_result(2025, 20, overall=False),
            ),
            MappedTable(
                2,
                "financial",
                1,
                False,
                (21,),
                "exact",
                None,
                _overall_financial(
                    2025,
                    21,
                    borr_by_yr={2025: 3_500_000},
                    red_by_yr={2025: 1_000_000},
                ),
            ),
        ),
        schedules=(
            _loans_table(
                31,
                borr={2025: ("plan", "3500000")},
                red={2025: ("plan", "1000000")},
            ),
        ),
    )

    plan25_sha = "4" * 64
    plan_sha = "1" * 64
    supp_sha = "2" * 64
    acc_sha = "3" * 64
    db = _InMemoryReleaseDB(
        area_name=inst.area.name,
        loads=[
            (
                4,
                2025,
                "budget_plan",
                "Haushaltsplan 2025",
                plan25_sha,
                60,
                date(2025, 1, 15),
                None,
                None,
                plan_2025,
            ),
            (
                1,
                2025,
                "annual_accounts",
                "Jahresabschluss 2025",
                acc_sha,
                50,
                date(2026, 6, 15),
                None,
                None,
                acc_2025,
            ),
            (
                2,
                2026,
                "budget_plan",
                "Haushaltsplan 2026",
                plan_sha,
                60,
                date(2026, 1, 15),
                None,
                None,
                plan_2026,
            ),
            (
                3,
                2026,
                "supplementary_budget",
                "1. Nachtragshaushalt 2026",
                supp_sha,
                40,
                date(2026, 12, 2),
                1,
                2,
                supp_2026,
            ),
        ],
    )
    res = release(db, inst, released_by="test", out_dir=tmp_path / "rel-supp-fs", topics=())  # type: ignore[arg-type]
    assert res.released, format_release_summary(res)
    assert any(
        s.plan_year == 2026 and s.supplement == 1 for p in res.plans for s in p.applied_supplements
    ), format_release_summary(res)

    pub = db.to_published_release(ars=inst.area.ars, label=res.label or "2026-12-27.1")
    borr_chks = [c for c in pub.schedule_checks if c.check_kind == "financial_statement_borrowing"]
    red_chks = [c for c in pub.schedule_checks if c.check_kind == "financial_statement_redemption"]

    # Zero false diffs on any plan-year flow check (plan 2025, plan 2026, or 1st supplement 2026)
    assert [
        c for c in (*borr_chks, *red_chks) if c.observed_basis == "plan" and c.status == "diff"
    ] == [], (borr_chks, red_chks)
    # 1st supplement 2026 checked against its own haushalt_supplement_overall (4,688,000 / 1,467,700)
    assert any(
        c.source_supplement == 1
        and c.fiscal_year == 2026
        and c.status == "exact"
        and c.expected_amount == Decimal("4688000")
        and c.other_document_sha256 == supp_sha
        for c in borr_chks
    ), borr_chks
    assert any(
        c.source_supplement == 1
        and c.fiscal_year == 2026
        and c.status == "rounding"
        and c.expected_amount == Decimal("1467700")
        and c.other_document_sha256 == supp_sha
        for c in red_chks
    ), red_chks
    # Original plan 2026 checked against its own 2026 & 2027 financial plan (14,084,100 & 20,000,000)
    assert any(
        c.source_supplement is None
        and c.fiscal_year == 2026
        and c.status == "rounding"
        and c.expected_amount == Decimal("14084100")
        and c.other_document_sha256 == plan_sha
        for c in borr_chks
    ), borr_chks
    assert any(
        c.source_supplement is None
        and c.fiscal_year == 2027
        and c.status == "exact"
        and c.expected_amount == Decimal("20000000")
        for c in borr_chks
    ), borr_chks
    # Review 2 M1: actual-year Nr. 2 row printed in a budget plan/supplement IS held against the
    # audited annual accounts financial statement (borrowing diff +245,000; redemption exact).
    assert any(
        c.source_kind == "supplementary_budget"
        and c.observed_basis == "actual"
        and c.expected_basis == "actual"
        and c.fiscal_year == 2025
        and c.status == "diff"
        and c.expected_amount == Decimal("3000000")
        and c.observed_amount == Decimal("3245000")
        and c.diff_amount == Decimal("245000")
        and c.other_document_sha256 == acc_sha
        for c in borr_chks
    ), borr_chks
    assert any(
        c.source_kind == "supplementary_budget"
        and c.observed_basis == "actual"
        and c.expected_basis == "actual"
        and c.fiscal_year == 2025
        and c.status == "exact"
        and c.expected_amount == Decimal("1100000")
        and c.other_document_sha256 == acc_sha
        for c in red_chks
    ), red_chks
