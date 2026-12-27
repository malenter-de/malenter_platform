"""PostgreSQL end-to-end system test for statutory schedules: load -> release -> freeze -> getSchedules.

Runs against a live PostGIS/PostgreSQL database when ``MALENTER_TEST_DATABASE_URL``
is set (skips cleanly otherwise via the shared ``database_url`` fixture).
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from haushalt.answers import load_release
from haushalt.freeze import freeze_release
from haushalt.instance import load_instance, load_source
from haushalt.load import load_reading
from haushalt.release import release
from haushalt.schedules import build_schedules_answer
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter import db
from malenter.reading import Reading
from malenter.schedule_reading import (
    ScheduleCheck,
    ScheduleRow,
    ScheduleTable,
    ScheduleUnreadable,
)

from .test_release import _build_valid_plan_reading, _create_test_instance, _seed_dataset

pytestmark = pytest.mark.system


def test_load_release_freeze_schedules_end_to_end_matches_reading(
    database_url: str,
    tmp_path: Path,
) -> None:
    """Review 1 M3: load two schedule tables through PostgreSQL, release, freeze, and verify getSchedules."""
    db.upgrade(database_url)
    inst_dir = _create_test_instance(tmp_path / "instance")
    instance = load_instance(inst_dir)
    source = load_source(inst_dir, "musterstadt_budget_documents")

    base_2025 = _build_valid_plan_reading(2025, multiplier=1)
    base_2026 = _build_valid_plan_reading(2026, multiplier=1)

    loans_2025 = ScheduleTable(
        schedule="loans_nr2",
        legal_reference=SCHLESWIG_HOLSTEIN.schedule_form("loans_nr2").legal_reference,
        title="Übersicht über die Verbindlichkeiten aus Krediten 2025",
        pages=(31,),
        unit_eur=1000,
        is_empty_notice=False,
        empty_notice_text=None,
        rows=(
            ScheduleRow(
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
                amount=Decimal("18500000"),
                unit="EUR",
                precision_eur=1000,
                page=31,
                footnote_marks=("1",),
            ),
        ),
        checks=(
            ScheduleCheck(
                schedule="loans_nr2",
                check_kind="rollforward",
                subject="loans_closing:2025",
                fiscal_year=2025,
                printed_value=Decimal("18500000"),
                computed_value=Decimal("18000000"),
                tolerance=Decimal("1000"),
                status="failed",
                page=31,
                note="Abweichung +500000 EUR",
            ),
        ),
        check_status="failed",
        notes=("rollforward mismatch",),
        footnotes={"1": "Ohne Umschuldungen"},
    )
    ve_2025 = ScheduleTable(
        schedule="ve_maturities",
        legal_reference=SCHLESWIG_HOLSTEIN.schedule_form("ve_maturities").legal_reference,
        title="Verpflichtungsermächtigungen 2025",
        pages=(71,),
        unit_eur=1000,
        is_empty_notice=False,
        empty_notice_text=None,
        rows=(
            ScheduleRow(
                schedule="ve_maturities",
                row_key="ve_total",
                printed_label=None,
                row_order=1,
                is_total=True,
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
                page=71,
                section="Gesamt",
            ),
        ),
        checks=(),
        check_status="unchecked",
    )
    loans_2026 = ScheduleTable(
        schedule="loans_nr2",
        legal_reference=SCHLESWIG_HOLSTEIN.schedule_form("loans_nr2").legal_reference,
        title="Übersicht über die Verbindlichkeiten aus Krediten 2026",
        pages=(33,),
        unit_eur=1000,
        is_empty_notice=False,
        empty_notice_text=None,
        rows=(
            ScheduleRow(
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
                amount=Decimal("19000000"),
                unit="EUR",
                precision_eur=1000,
                page=33,
            ),
        ),
        checks=(),
        check_status="unchecked",
    )

    reading_2025 = Reading(
        tables=base_2025.tables,
        pages=80,
        schedules=[loans_2025, ve_2025],
        schedules_unreadable=[
            ScheduleUnreadable(
                schedule="reserves_provisions_nr4",
                page=71,
                page_end=75,
                reason="Rasterscan im Seitenbereich 71–75.",
            ),
        ],
    )
    reading_2026 = Reading(
        tables=base_2026.tables,
        pages=80,
        schedules=[loans_2026],
        schedules_unreadable=[],
    )

    sha25 = hashlib.sha256(b"plan-2025-schedules-db-test").hexdigest()
    sha26 = hashlib.sha256(b"plan-2026-schedules-db-test").hexdigest()

    with psycopg.connect(database_url, autocommit=True) as conn:
        _seed_dataset(conn)
        load_reading(
            conn,
            reading_2025,
            instance=instance,
            source=source,
            plan_year=2025,
            filename="Haushaltsplan_2025.pdf",
            sha256=sha25,
            file_bytes=1000,
            fetched_at=datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
        )
        load_reading(
            conn,
            reading_2026,
            instance=instance,
            source=source,
            plan_year=2026,
            filename="Haushaltsplan_2026.pdf",
            sha256=sha26,
            file_bytes=2000,
            fetched_at=datetime(2026, 12, 16, 12, 5, tzinfo=UTC),
        )

    with psycopg.connect(database_url) as conn:
        rel_result = release(
            conn,
            instance,
            released_by="System Test",
            out_dir=tmp_path / "release",
            topics=(),
        )
        assert rel_result.released and rel_result.label is not None

        pub = load_release(conn, release=rel_result.label, profile=SCHLESWIG_HOLSTEIN)
        answer = build_schedules_answer(
            pub,
            instance.area.ars,
            require_stored_checks=True,
        )
        frozen_dir = tmp_path / "frozen"
        freeze_release(conn, frozen_dir, release=rel_result.label, profile=SCHLESWIG_HOLSTEIN)

    frozen_answer = json.loads(
        (frozen_dir / "v1" / "budget" / instance.area.ars / "schedules.json").read_text(
            encoding="utf-8"
        )
    )
    assert frozen_answer == answer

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
    assert loans_pt["others"][0]["amount_eur"] == 18_500_000
    assert loans_pt["others"][0]["footnote"] == "1) Ohne Umschuldungen"

    sum_chk = next(c for c in answer["checks"] if c["check_kind"] == "printed_sum")
    assert sum_chk["status"] == "failed"
    assert sum_chk["expected_amount"] == "18000000"
    assert sum_chk["observed_amount"] == "18500000"

    cross_chk = next(c for c in answer["checks"] if c["check_kind"] == "cross_document_stock")
    assert cross_chk["status"] == "plan_revision"
    assert cross_chk["other_schedule"] == "loans_nr2"
    assert cross_chk["other_document_sha256"] == sha26
    assert cross_chk["other_page"] == 33

    assert any(
        u["schedule"] == "reserves_provisions_nr4" and u["page"] == 71 and u["page_end"] == 75
        for u in answer["unreadable"]
    )
