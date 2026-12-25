"""In-memory integration test proving ``release()`` aborts on dead topics without PostgreSQL (Review 1 L3)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from haushalt.instance import AreaConfig, DatasetConfig, InstanceConfig, TopicConfig
from haushalt.load import MappedAmount, MappedLine, MappedReading, MappedTable, MappedUnit
from haushalt.release import release
from haushalt.topics import TopicsValidationError, build_topics_answer
from haushaltsrecht import SCHLESWIG_HOLSTEIN

from .test_supplement_2026 import _InMemoryReleaseDB

pytestmark = pytest.mark.integration


def _minimal_mapped_plan(plan_year: int = 2026) -> MappedReading:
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

    def _lines(page: int) -> tuple[MappedLine, ...]:
        rows = (
            (1, False, ("40",), "Steuern", 100_000),
            (10, True, (), "Ordentliche Erträge", 100_000),
            (11, False, ("50",), "Personalaufwendungen", 100_000),
            (18, True, (), "Ordentliche Aufwendungen", 100_000),
            (19, True, (), "Ergebnis der laufenden Verwaltungstätigkeit", 0),
            (26, True, (), "Jahresergebnis", 0),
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

    table_root = MappedTable(
        unit_index=0,
        statement="result",
        part=1,
        detailed=False,
        pages=(5,),
        check_status="exact",
        check_notes=None,
        lines=_lines(5),
    )
    table_leaf = MappedTable(
        unit_index=1,
        statement="result",
        part=1,
        detailed=False,
        pages=(20,),
        check_status="exact",
        check_notes=None,
        lines=_lines(20),
    )
    return MappedReading(
        units=(unit_root, unit_leaf),
        tables=(table_root, table_leaf),
    )


def test_review_1_l3_release_aborts_on_dead_topic_and_double_exposes_missing_marker(
    tmp_path: Path,
) -> None:
    """Review 1 L3: ``release(..., topics=(dead,))`` fails before commit without a DB; missing marker fails freeze."""
    inst = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000001", name="Musterdorf", level="municipality"),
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
            _minimal_mapped_plan(2026),
        )
    ]
    dead_topic = TopicConfig(
        id="ghost",
        name_de="Geisterthema",
        name_en="Ghost topic",
        codes=("9.9.9",),
    )

    db_dead = _InMemoryReleaseDB(area_name=inst.area.name, loads=loads)
    with pytest.raises(TopicsValidationError, match=r"ghost.*9\.9\.9"):
        release(
            db_dead,  # type: ignore[arg-type]
            inst,
            released_by="test",
            out_dir=tmp_path / "dead",
            topics=(dead_topic,),
        )
    assert db_dead.published_topics == []
    assert db_dead.published_topic_releases == []

    # Without a topic release marker in the in-memory double, topics_released must be False
    # and build_topics_answer(require_released=True) must refuse to freeze.
    db_ok = _InMemoryReleaseDB(area_name=inst.area.name, loads=loads)
    live_topic = TopicConfig(
        id="verwaltung",
        name_de="Verwaltung",
        name_en="Administration",
        codes=("1.1.1",),
    )
    res = release(
        db_ok,  # type: ignore[arg-type]
        inst,
        released_by="test",
        out_dir=tmp_path / "ok",
        topics=(live_topic,),
    )
    assert len(db_ok.published_topic_releases) == 1
    db_ok.published_topic_releases.clear()
    pub_no_marker = db_ok.to_published_release(ars=inst.area.ars, label=res.label or "test")
    assert pub_no_marker.topics_released is False
    with pytest.raises(ValueError, match=r"release.*freeze`? again"):
        build_topics_answer(pub_no_marker, inst.area.ars, require_released=True)
