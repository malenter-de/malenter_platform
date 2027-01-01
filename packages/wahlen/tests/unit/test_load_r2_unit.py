"""Red-first unit tests for Review 2 findings (L1, L2, L4, L6, L7, L8)."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from typing import Any

import pytest

from malenter.load import LoadError
from wahlen.checks import AcceptedCheck
from wahlen.db_read import read_checks_from_db, read_election_inputs_from_db
from wahlen.load import load_election_input
from wahlen.model import BilingualText, OptionRow, VoteRow
from wahlen.parties import PartyIdentity, build_party_registry

pytestmark = pytest.mark.unit


def _decl_for(bundle_cfg: Any, source_id: str) -> Any:
    for decl in bundle_cfg.elections:
        for src in decl.sources:
            if src.meta.id == source_id:
                return src
    raise AssertionError(f"Source {source_id!r} not found")


def _table_counts(conn: Any) -> tuple[int, int, int, int, int]:
    return (
        len(conn.areas),
        len(conn.sources),
        len(conn.documents),
        len(conn.elections),
        len(conn.loads),
    )


def test_r2_l1_role_change_on_unchanged_file_creates_new_load_with_new_role(
    invented_municipality: Any,
    fake_wahlen_conn_factory: Any,
) -> None:
    """L1: reloading an unchanged file whose role changed supersedes the old role cleanly."""
    bundle = invented_municipality
    prim_decl = _decl_for(bundle.cfg, "ni-be-2024")
    conn = fake_wahlen_conn_factory()

    r1 = load_election_input(
        conn,
        bundle.referendum_primary,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=prim_decl,
        filename="be24.xlsx",
        sha256=prim_decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    assert (r1.action, r1.role, r1.version) == ("inserted", "primary", 1)

    # Same file & reader, now demoted to second_source in elections/sources.toml.
    demoted_decl = replace(prim_decl, meta=replace(prim_decl.meta, role="second_source"))
    demoted_in = replace(bundle.referendum_primary, sources=(demoted_decl.meta,))
    r2 = load_election_input(
        conn,
        demoted_in,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=demoted_decl,
        filename="be24.xlsx",
        sha256=prim_decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    assert (r2.action, r2.role, r2.version) == ("updated", "second_source", 2)
    current_loads = [ld for ld in conn.loads if ld["is_current"]]
    assert len(current_loads) == 1
    assert current_loads[0]["role"] == "second_source"
    # No primary remains, so read-back must not answer from the demoted file.
    assert read_election_inputs_from_db(conn, ars=bundle.ars) == ()


def test_r2_l2_unchanged_reload_refreshes_place_evidence_party_key_and_checks(
    invented_municipality: Any,
    fake_wahlen_conn_factory: Any,
) -> None:
    """L2: unchanged reload refreshes place_unit evidence, option.party_key and wahlen.check."""
    bundle = invented_municipality
    decl = _decl_for(bundle.cfg, "ni-be-2024")
    conn = fake_wahlen_conn_factory()

    # Load a reading whose votes_equal_valid check is accepted with an initial reason.
    bad_unit = replace(
        bundle.referendum_primary.units[2],
        contests=(
            replace(
                bundle.referendum_primary.units[2].contests[0],
                turnout=replace(bundle.referendum_primary.units[2].contests[0].turnout, valid=999),
            ),
        ),
    )
    ref_bad = replace(
        bundle.referendum_primary, units=(*bundle.referendum_primary.units[:2], bad_unit)
    )
    cfg1 = replace(
        bundle.cfg,
        accepted_checks=(
            AcceptedCheck(
                "buergerentscheid-2024",
                "votes_equal_valid",
                BilingualText("Initial reason v1.", "Initial reason v1."),
            ),
            AcceptedCheck(
                "buergerentscheid-2024",
                "ballots_equal_voters",
                BilingualText("Initial reason v1.", "Initial reason v1."),
            ),
        ),
    )
    r1 = load_election_input(
        conn,
        ref_bad,
        cfg=cfg1,
        publisher_source=bundle.publisher_source,
        source_decl=decl,
        filename="be24.xlsx",
        sha256=decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    assert r1.action == "inserted"

    # Update places.toml evidence text AND checks.toml accepted reason, reload same file.
    updated_places = tuple(
        replace(
            p,
            periods=tuple(
                replace(
                    per,
                    evidence=BilingualText("Neue Evidenz 2026.", "Updated evidence 2026."),
                )
                for per in p.periods
            ),
        )
        for p in cfg1.places.places
    )
    cfg2 = replace(
        cfg1,
        places=replace(cfg1.places, places=updated_places),
        accepted_checks=(
            AcceptedCheck(
                "buergerentscheid-2024",
                "votes_equal_valid",
                BilingualText("Revised reason v2.", "Revised reason v2."),
            ),
            AcceptedCheck(
                "buergerentscheid-2024",
                "ballots_equal_voters",
                BilingualText("Revised reason v2.", "Revised reason v2."),
            ),
        ),
    )
    r2 = load_election_input(
        conn,
        ref_bad,
        cfg=cfg2,
        publisher_source=bundle.publisher_source,
        source_decl=decl,
        filename="be24.xlsx",
        sha256=decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    assert (r2.action, r2.load_id, r2.version) == ("unchanged", r1.load_id, 1)
    ev_pairs = {(pu["evidence"], pu["evidence_en"]) for pu in conn.place_units.values()}
    assert ev_pairs == {("Neue Evidenz 2026.", "Updated evidence 2026.")}
    stored_checks = {c.name: c for c in read_checks_from_db(conn, load_id=r1.load_id)}
    assert stored_checks["votes_equal_valid"].accepted_reason == (
        "Revised reason v2. | Revised reason v2."
    )

    # Also verify option.party_key updates on unchanged reload when parties.toml changes.
    grw_decl = _decl_for(bundle.cfg, "ni-grw-2021")
    r_grw1 = load_election_input(
        conn,
        bundle.council,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=grw_decl,
        filename="grw21.xlsx",
        sha256=grw_decl.meta.sha256,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )
    assert r_grw1.action == "inserted"
    new_blm = PartyIdentity(
        key="blm-2026",
        short_name="BLM",
        name="Bürgerliste Musterhausen",
        kind="voter_group",
        aliases=("BLM", "Bürgerliste Musterhausen"),
        evidence="Renamed key in parties.toml.",
    )
    remapped_parties = build_party_registry(
        [
            *(
                p
                for k, p in bundle.cfg.parties.parties_by_key.items()
                if k != "buergerliste-musterhausen"
            ),
            new_blm,
        ],
        unaligned_labels=bundle.cfg.parties.unaligned_labels,
    )
    cfg_remap = replace(bundle.cfg, parties=remapped_parties)
    r_grw2 = load_election_input(
        conn,
        bundle.council,
        cfg=cfg_remap,
        publisher_source=bundle.publisher_source,
        source_decl=grw_decl,
        filename="grw21.xlsx",
        sha256=grw_decl.meta.sha256,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )
    assert (r_grw2.action, r_grw2.load_id) == ("unchanged", r_grw1.load_id)
    grw_cids = {c["id"] for c in conn.contests if c["load_id"] == r_grw1.load_id}
    blm_opt = next(
        o for o in conn.options if o["contest_id"] in grw_cids and o["printed_name"] == "BLM"
    )
    assert conn.parties[blm_opt["party_id"]]["key"] == "blm-2026"


def test_r2_l4_mismatched_fetched_at_or_publisher_refused(
    invented_municipality: Any,
    fake_wahlen_conn_factory: Any,
) -> None:
    """L4: loader refuses --fetched-at != retrieved_on or mismatched publisher before DB writes."""
    bundle = invented_municipality
    d1 = _decl_for(bundle.cfg, "ni-bm-2024-r1")
    conn = fake_wahlen_conn_factory()

    with pytest.raises(LoadError, match=r"fetched-at.*2026-12-31.*2026-12-25"):
        load_election_input(
            conn,
            bundle.mayor_round1,
            cfg=bundle.cfg,
            publisher_source=bundle.publisher_source,
            source_decl=d1,
            filename="bm24_r1.xlsx",
            sha256=d1.meta.sha256,
            file_bytes=1024,
            fetched_at="2026-12-31",
        )
    assert _table_counts(conn) == (0, 0, 0, 0, 0)

    wrong_pub = replace(
        bundle.publisher_source,
        header=replace(bundle.publisher_source.header, publisher="Anderes Amt"),
    )
    with pytest.raises(LoadError, match=r"publisher.*Anderes Amt"):
        load_election_input(
            conn,
            bundle.mayor_round1,
            cfg=bundle.cfg,
            publisher_source=wrong_pub,
            source_decl=d1,
            filename="bm24_r1.xlsx",
            sha256=d1.meta.sha256,
            file_bytes=1024,
            fetched_at="2026-12-25",
        )
    assert _table_counts(conn) == (0, 0, 0, 0, 0)


def test_r2_l6_l7_refused_loads_roll_back_all_tables_and_cover_two_places_and_figures(
    invented_municipality: Any,
    fake_wahlen_conn_factory: Any,
) -> None:
    """L6 & L7: refused loads roll back core+wahlen tables; district in two places and second_source figures."""
    bundle = invented_municipality
    prim_decl = _decl_for(bundle.cfg, "ni-be-2024")
    sec_decl = _decl_for(bundle.cfg, "ni-be-2024-second")
    conn = fake_wahlen_conn_factory()

    # 1. Polling district assigned to TWO places -> refused and rolls back all 5 tables.
    dup_places = list(bundle.cfg.places.places)
    # Give Süddorf district "001" too (already owned by Norddorf).
    sueddorf_idx = next(i for i, p in enumerate(dup_places) if p.slug == "sueddorf")
    sueddorf = dup_places[sueddorf_idx]
    dup_places[sueddorf_idx] = replace(
        sueddorf,
        periods=tuple(replace(per, numbers=(*per.numbers, "001")) for per in sueddorf.periods),
    )
    cfg_two_places = replace(
        bundle.cfg, places=replace(bundle.cfg.places, places=tuple(dup_places))
    )
    with pytest.raises(LoadError, match=r"two_places\.xlsx.*001"):
        load_election_input(
            conn,
            bundle.referendum_primary,
            cfg=cfg_two_places,
            publisher_source=bundle.publisher_source,
            source_decl=prim_decl,
            filename="two_places.xlsx",
            sha256=prim_decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
        )
    assert _table_counts(conn) == (0, 0, 0, 0, 0)

    # 2. Load valid primary, snapshot all 5 table counts, then fail differing second_source.
    load_election_input(
        conn,
        bundle.referendum_primary,
        cfg=bundle.cfg,
        publisher_source=bundle.publisher_source,
        source_decl=prim_decl,
        filename="be24.xlsx",
        sha256=prim_decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    before = _table_counts(conn)

    diff_unit = replace(
        bundle.referendum_second.units[2],
        contests=(
            replace(
                bundle.referendum_second.units[2].contests[0],
                votes=(VoteRow(1, votes=60), VoteRow(2, votes=49)),
            ),
        ),
    )
    diff_second = replace(
        bundle.referendum_second,
        units=(*bundle.referendum_second.units[:2], diff_unit),
    )
    with pytest.raises(LoadError) as exc_sec:
        load_election_input(
            conn,
            diff_second,
            cfg=bundle.cfg,
            publisher_source=bundle.publisher_source,
            source_decl=sec_decl,
            filename="diff_second.xlsx",
            sha256=sec_decl.meta.sha256,
            file_bytes=1024,
            fetched_at="2026-12-25",
        )
    msg = str(exc_sec.value)
    assert "diff_second.xlsx" in msg and "second_source" in msg
    assert "unit 3" in msg and "primary 59 != second 60" in msg
    assert _table_counts(conn) == before

    # 3. Unmapped option also leaves all 5 table counts unchanged.
    fed_decl = _decl_for(bundle.cfg, "ni-btw-2025")
    bad_opt = replace(
        bundle.federal_primary,
        contests=(
            replace(
                bundle.federal_primary.contests[0],
                options=(
                    *bundle.federal_primary.contests[0].options[:3],
                    OptionRow(4, "list", "Unbekannte Liste XYZ", "XYZ", "XYZ"),
                ),
            ),
        ),
    )
    with pytest.raises(LoadError, match=r"bad_opt\.zip.*Unbekannte Liste XYZ"):
        load_election_input(
            conn,
            bad_opt,
            cfg=bundle.cfg,
            publisher_source=bundle.publisher_source,
            source_decl=fed_decl,
            filename="bad_opt.zip",
            sha256=fed_decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
        )
    assert _table_counts(conn) == before


def test_r2_l8_second_sources_read_back_in_declared_order_not_load_order(
    invented_municipality: Any,
    fake_wahlen_conn_factory: Any,
) -> None:
    """L8: second_sources are returned in declared (or source_key) order, never load insertion order."""
    bundle = invented_municipality
    prim_decl = _decl_for(bundle.cfg, "ni-be-2024")
    sec_decl = _decl_for(bundle.cfg, "ni-be-2024-second")

    sha_zz = hashlib.sha256(b"zz-second").hexdigest()
    sha_aa = hashlib.sha256(b"aa-second").hexdigest()
    decl_zz = replace(sec_decl, meta=replace(sec_decl.meta, id="zz-second", sha256=sha_zz))
    decl_aa = replace(sec_decl, meta=replace(sec_decl.meta, id="aa-second", sha256=sha_aa))
    cfg_two_sec = replace(
        bundle.cfg,
        elections=tuple(
            replace(e, sources=(prim_decl, decl_zz, decl_aa))
            if e.slug == "buergerentscheid-2024"
            else e
            for e in bundle.cfg.elections
        ),
    )

    conn = fake_wahlen_conn_factory()
    load_election_input(
        conn,
        bundle.referendum_primary,
        cfg=cfg_two_sec,
        publisher_source=bundle.publisher_source,
        source_decl=prim_decl,
        filename="be24.xlsx",
        sha256=prim_decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    # Load zz-second FIRST, then aa-second SECOND.
    load_election_input(
        conn,
        replace(bundle.referendum_second, sources=(decl_zz.meta,)),
        cfg=cfg_two_sec,
        publisher_source=bundle.publisher_source,
        source_decl=decl_zz,
        filename="be24_zz.xlsx",
        sha256=sha_zz,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )
    load_election_input(
        conn,
        replace(bundle.referendum_second, sources=(decl_aa.meta,)),
        cfg=cfg_two_sec,
        publisher_source=bundle.publisher_source,
        source_decl=decl_aa,
        filename="be24_aa.xlsx",
        sha256=sha_aa,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )

    loaded = read_election_inputs_from_db(conn, ars=bundle.ars)
    assert [s.id for s in loaded[0].sources[1:]] == ["aa-second", "zz-second"]
    assert [sec.sources[0].id for sec in loaded[0].second_sources] == ["aa-second", "zz-second"]

    # Explicit declared order (zz before aa) must also be respected when passed.
    loaded_declared = read_election_inputs_from_db(
        conn,
        ars=bundle.ars,
        source_order={"buergerentscheid-2024": ("ni-be-2024", "zz-second", "aa-second")},
    )
    assert [s.id for s in loaded_declared[0].sources[1:]] == ["zz-second", "aa-second"]
    assert [sec.sources[0].id for sec in loaded_declared[0].second_sources] == [
        "zz-second",
        "aa-second",
    ]
