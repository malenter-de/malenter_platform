"""In-memory round-trip unit tests exercising real ``wahlen`` load and DB read-back code.

Reproduces and guards M2 (out-of-order ``place_unit`` comparability),
M3 (metadata refresh on reload), L1 (all-null round-trip), L6
(``printed_share`` verbatim decimal precision), and L9 (seats-only readings)
directly in ``just test`` without requiring a live PostgreSQL server.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from wahlen.db_read import read_election_inputs_from_db
from wahlen.load import load_election_input
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    OptionRow,
    SeatGroupRow,
    SeatsRow,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)

pytestmark = pytest.mark.unit


def _decl_for(cfg: Any, source_id: str) -> Any:
    for decl in cfg.elections:
        for src in decl.sources:
            if src.meta.id == source_id:
                return src
    raise AssertionError(source_id)


def _sueddorf_place_unit_state(conn: Any, slug: str) -> tuple[bool, str | None, str | None]:
    elec = next(e for e in conn.elections if e["slug"] == slug)
    load_ids = {ld["id"] for ld in conn.loads if ld["election_id"] == elec["id"]}
    unit_ids = {u["id"] for u in conn.units if u["load_id"] in load_ids}
    place_id = next(p["id"] for p in conn.places if p["slug"] == "sueddorf")
    matches = [
        pu for (pid, uid), pu in conn.place_units.items() if pid == place_id and uid in unit_ids
    ]
    assert len(matches) == 1
    pu = matches[0]
    return pu["comparable"], pu["break_reason_de"], pu["break_reason_en"]


def test_m2_place_unit_comparability_independent_of_load_order(
    invented_municipality: Any,
    fake_wahlen_conn_factory: Any,
) -> None:
    """M2: loading round 2 before round 1 yields identical place_unit comparability and breaks."""
    bundle = invented_municipality
    d1 = _decl_for(bundle.cfg, "ni-bm-2024-r1")
    d2 = _decl_for(bundle.cfg, "ni-bm-2024-r2")

    conn_fwd = fake_wahlen_conn_factory()
    load_election_input(
        conn_fwd,
        bundle.mayor_round1,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=d1,
        filename="bm24_r1.xlsx",
        sha256=d1.meta.sha256,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )
    load_election_input(
        conn_fwd,
        bundle.mayor_round2,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=d2,
        filename="bm24_r2.xlsx",
        sha256=d2.meta.sha256,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )

    conn_rev = fake_wahlen_conn_factory()
    load_election_input(
        conn_rev,
        bundle.mayor_round2,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=d2,
        filename="bm24_r2.xlsx",
        sha256=d2.meta.sha256,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )
    load_election_input(
        conn_rev,
        bundle.mayor_round1,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=d1,
        filename="bm24_r1.xlsx",
        sha256=d1.meta.sha256,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )

    fwd_r2 = _sueddorf_place_unit_state(conn_fwd, "buergermeisterwahl-2024-stichwahl")
    rev_r2 = _sueddorf_place_unit_state(conn_rev, "buergermeisterwahl-2024-stichwahl")
    assert fwd_r2[0] is False and fwd_r2[1] and fwd_r2[2]
    assert rev_r2 == fwd_r2


def test_m3_reloading_unchanged_file_propagates_updated_source_metadata(
    invented_municipality: Any,
    fake_wahlen_conn_factory: Any,
) -> None:
    """M3: corrected official_url, title, licence and channel reach DB on unchanged reload."""
    bundle = invented_municipality
    d1 = _decl_for(bundle.cfg, "ni-bm-2024-r1")
    conn = fake_wahlen_conn_factory()

    r1 = load_election_input(
        conn,
        bundle.mayor_round1,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=d1,
        filename="bm24_r1.xlsx",
        sha256=d1.meta.sha256,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )
    assert r1.action == "inserted"

    updated_meta = SourceMeta(
        id=d1.meta.id,
        publisher=d1.meta.publisher,
        title="Bürgermeisterwahl 2024 – korrigierter Titel",
        official_url="https://example.invalid/ni/moved/bm24_r1.xlsx",
        sha256=d1.meta.sha256,
        retrieved_on=d1.meta.retrieved_on,
        licence="CC-BY-4.0",
        channel="archived",
        role=d1.meta.role,
    )
    r2 = load_election_input(
        conn,
        bundle.mayor_round1,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=replace(d1, meta=updated_meta),
        filename="bm24_r1.xlsx",
        sha256=d1.meta.sha256,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )
    assert r2.action == "unchanged"

    loaded = read_election_inputs_from_db(conn, ars=bundle.ars)
    assert len(loaded) == 1
    src = loaded[0].sources[0]
    assert src.official_url == "https://example.invalid/ni/moved/bm24_r1.xlsx"
    assert src.title == "Bürgermeisterwahl 2024 – korrigierter Titel"
    assert src.licence == "CC-BY-4.0"
    assert src.channel == "archived"


def test_l1_and_l6_all_nullable_fields_and_printed_share_roundtrip_verbatim(
    invented_municipality: Any,
    fake_wahlen_conn_factory: Any,
) -> None:
    """L1 & L6: every nullable figure stays None and printed_share returns exact printed decimals."""
    bundle = invented_municipality
    d1 = _decl_for(bundle.cfg, "ni-grw-2021")
    decl_no_lic = replace(d1, meta=replace(d1.meta, licence=None))

    null_election = ElectionInput(
        slug="gemeinderatswahl-2021",
        kind="municipal_council",
        election_date=date(2021, 9, 12),
        round=1,
        title=BilingualText("Gemeinderatswahl 2021", "Municipal council election 2021"),
        result_status="unstated",
        contests=(
            ContestRow(
                kind="single",
                position=1,
                votes_per_voter=None,
                question=None,
                options=(
                    OptionRow(1, "list", "CDU", None, "CDU %"),
                    OptionRow(2, "list", "SPD", None, "SPD %"),
                ),
            ),
        ),
        units=(),
        printed_totals=(
            UnitRow(
                area_key=bundle.ars,
                number="",
                printed_name=None,
                kind="total",
                postal_mode=None,
                source_ref="share.xlsx:row 1",
                election_kind=None,
                contests=(
                    UnitContestRow(
                        contest_kind="single",
                        contest_position=1,
                        turnout=TurnoutRow(),
                        votes=(
                            VoteRow(option_position=1, votes=None, printed_share="12.5"),
                            VoteRow(option_position=2, votes=None, printed_share="34.567"),
                        ),
                    ),
                ),
            ),
        ),
        notes=(),
        sources=(decl_no_lic.meta,),
    )

    conn = fake_wahlen_conn_factory()
    load_election_input(
        conn,
        null_election,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=decl_no_lic,
        filename="share.xlsx",
        sha256=decl_no_lic.meta.sha256,
        file_bytes=512,
        fetched_at="2026-12-25",
    )
    loaded = read_election_inputs_from_db(conn, ars=bundle.ars)
    assert loaded == (null_election,)


def test_l9_seats_only_reading_persists_and_reads_back_identically(
    invented_municipality: Any,
    fake_wahlen_conn_factory: Any,
) -> None:
    """L9: seats-only readings (no units) write wahlen.seat with unit_id=NULL and round-trip."""
    bundle = invented_municipality
    d1 = _decl_for(bundle.cfg, "ni-grw-2021")

    seats_only = ElectionInput(
        slug="gemeinderatswahl-2021",
        kind="municipal_council",
        election_date=date(2021, 9, 12),
        round=1,
        title=BilingualText("Gemeinderatswahl 2021", "Municipal council election 2021"),
        result_status="final",
        contests=(
            ContestRow(
                kind="single",
                position=1,
                votes_per_voter=3,
                options=(
                    OptionRow(1, "list", "CDU", "CDU", "CDU"),
                    OptionRow(2, "list", "SPD", "SPD", "SPD"),
                    OptionRow(3, "list", "BLM", "BLM", "BLM"),
                ),
            ),
        ),
        units=(),
        printed_totals=(),
        notes=(),
        sources=(d1.meta,),
        seats=SeatsRow(
            total=21,
            majority=11,
            regular=19,
            groups=(
                SeatGroupRow(name="CDU", party_key="cdu", seats=10, direct_seats=6, women=4, men=6),
                SeatGroupRow(name="SPD", party_key="spd", seats=7, direct_seats=3, women=3, men=4),
                SeatGroupRow(
                    name="BLM",
                    party_key="buergerliste-musterhausen",
                    seats=4,
                    direct_seats=None,
                    women=2,
                    men=2,
                ),
            ),
        ),
    )

    conn = fake_wahlen_conn_factory()
    load_election_input(
        conn,
        seats_only,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=d1,
        filename="seats_only.xlsx",
        sha256=d1.meta.sha256,
        file_bytes=512,
        fetched_at="2026-12-25",
    )
    assert len(conn.seats) == 3
    assert all(s["unit_id"] is None for s in conn.seats.values())
    loaded = read_election_inputs_from_db(conn, ars=bundle.ars)
    assert loaded == (seats_only,)
