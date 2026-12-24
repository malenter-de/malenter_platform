"""In-memory integration test for release-time flow/investment checks and old-release freeze abort."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from haushalt.freeze import freeze_release
from haushalt.instance import AreaConfig, DatasetConfig, InstanceConfig
from haushalt.load import MappedAmount, MappedLine, MappedReading, MappedTable, MappedUnit
from haushalt.release import format_release_summary, release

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

    summary = format_release_summary(res)
    assert "money-flow checks:" in summary
    assert "investment unit-sum checks:" in summary

    pub = db.to_published_release(ars=inst.area.ars, label=res.label or "2026-12-24.1")
    written = freeze_release(pub, tmp_path / "api_ok")
    rels = {p.relative_to(tmp_path / "api_ok").as_posix() for p in written}
    assert f"v1/budget/{inst.area.ars}/series.json" in rels
    assert f"v1/budget/{inst.area.ars}/comparisons/2026.json" in rels
    assert f"v1/budget/{inst.area.ars}/flow/2026.json" in rels
    assert f"v1/budget/{inst.area.ars}/investments/2026.json" in rels

    # Removing published.haushalt_flow_check rows aborts freeze with re-release/re-freeze sentence.
    saved_flow = list(db.published_flow_checks)
    db.published_flow_checks.clear()
    pub_no_flow = db.to_published_release(ars=inst.area.ars, label=res.label or "2026-12-24.1")
    with pytest.raises(ValueError, match=r"haushalt release.*haushalt freeze"):
        freeze_release(pub_no_flow, tmp_path / "api_no_flow")
    assert not (tmp_path / "api_no_flow").exists()

    # Removing published.haushalt_investment_check rows also aborts freeze.
    db.published_flow_checks.extend(saved_flow)
    db.published_investment_checks.clear()
    pub_no_inv = db.to_published_release(ars=inst.area.ars, label=res.label or "2026-12-24.1")
    with pytest.raises(ValueError, match=r"haushalt release.*haushalt freeze"):
        freeze_release(pub_no_inv, tmp_path / "api_no_inv")
    assert not (tmp_path / "api_no_inv").exists()
