"""PostgreSQL system tests for ``wahlen`` idempotency, versioning and pre-commit checks.

Skipped cleanly when ``MALENTER_TEST_DATABASE_URL`` is unset; runs against a
fresh throwaway PostGIS database under ``just test-db`` and in the GitHub
``full`` job.
"""

from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import date
from typing import Any

import psycopg
import pytest

from malenter import db
from malenter.load import LoadError
from wahlen.checks import AcceptedCheck
from wahlen.db_read import read_checks_from_db, read_election_inputs_from_db
from wahlen.load import load_election_input
from wahlen.model import BilingualText, OptionRow, SourceMeta, VoteRow

pytestmark = pytest.mark.system


def _decl_for(bundle_cfg: Any, source_id: str) -> Any:
    for decl in bundle_cfg.elections:
        for src in decl.sources:
            if src.meta.id == source_id:
                return src
    raise AssertionError(f"Source {source_id!r} not found")


@pytest.mark.timeout(60)
def test_db_idempotency_versioning_and_second_source_order(
    database_url: str,
    invented_municipality: Any,
) -> None:
    """Req. 3: idempotent reload, new SHA-256 & reader bump keep old version, second_source order."""
    db.upgrade(database_url, "head")
    bundle = invented_municipality
    ni_ars = bundle.ars
    prim_decl = _decl_for(bundle.cfg, "ni-be-2024")
    sec_decl = _decl_for(bundle.cfg, "ni-be-2024-second")

    with psycopg.connect(database_url) as conn:
        # Load second_source FIRST — never becomes primary.
        r_sec = load_election_input(
            conn,
            bundle.referendum_second,
            cfg=bundle.cfg,
            publisher_source=bundle.publisher_source,
            source_decl=sec_decl,
            filename="be24_second.xlsx",
            sha256=sec_decl.meta.sha256,
            file_bytes=1024,
            fetched_at="2026-12-25",
        )
        assert (r_sec.role, r_sec.action, r_sec.version) == ("second_source", "inserted", 1)
        assert read_election_inputs_from_db(conn, ars=ni_ars) == ()

        # Load primary AFTER second_source — triggers second_source cross-check on both!
        r_p1 = load_election_input(
            conn,
            bundle.referendum_primary,
            cfg=bundle.cfg,
            publisher_source=bundle.publisher_source,
            source_decl=prim_decl,
            filename="be24.xlsx",
            sha256=prim_decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
            reader="state_workbook 0.1.0",
        )
        assert (r_p1.role, r_p1.action, r_p1.version) == ("primary", "inserted", 1)
        with conn.cursor() as cur:
            prim_checks = {c.name: c for c in read_checks_from_db(cur, load_id=r_p1.load_id)}
            sec_checks = {c.name: c for c in read_checks_from_db(cur, load_id=r_sec.load_id)}
        assert prim_checks["second_source"].passed is True
        assert sec_checks["second_source"].passed is True

        # Identical SHA-256 + identical reader -> unchanged, no new load row.
        r_same = load_election_input(
            conn,
            bundle.referendum_primary,
            cfg=bundle.cfg,
            publisher_source=bundle.publisher_source,
            source_decl=prim_decl,
            filename="be24.xlsx",
            sha256=prim_decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
            reader="state_workbook 0.1.0",
        )
        assert (r_same.action, r_same.load_id, r_same.version) == ("unchanged", r_p1.load_id, 1)

        # Newer reader version -> version 2 becomes current; version 1 stays intact.
        r_p2 = load_election_input(
            conn,
            bundle.referendum_primary,
            cfg=bundle.cfg,
            publisher_source=bundle.publisher_source,
            source_decl=prim_decl,
            filename="be24.xlsx",
            sha256=prim_decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
            reader="state_workbook 0.2.0",
        )
        assert (r_p2.action, r_p2.version) == ("updated", 2)

        # New SHA-256 (corrected file) -> version 3 becomes current; versions 1 and 2 stay intact.
        new_sha = hashlib.sha256(b"corrected-be24").hexdigest()
        corr_decl = replace(
            prim_decl,
            meta=replace(prim_decl.meta, sha256=new_sha, retrieved_on=date(2026, 12, 26)),
        )
        r_p3 = load_election_input(
            conn,
            bundle.referendum_primary,
            cfg=bundle.cfg,
            publisher_source=bundle.publisher_source,
            source_decl=corr_decl,
            filename="be24_korr.xlsx",
            sha256=new_sha,
            file_bytes=2050,
            fetched_at="2026-12-26",
            reader="state_workbook 0.2.0",
        )
        assert (r_p3.action, r_p3.version) == ("updated", 3)

        rows = conn.execute(
            """
            SELECT version, is_current, (SELECT count(*) FROM wahlen.unit u WHERE u.load_id = l.id)
            FROM wahlen.load l
            WHERE l.role = 'primary'
            ORDER BY version ASC
            """
        ).fetchall()
        assert rows == [(1, False, 3), (2, False, 3), (3, True, 3)]


def _db_table_counts(conn: psycopg.Connection[Any]) -> tuple[int, int, int, int, int]:
    tables = ("core.area", "core.source", "core.document", "wahlen.election", "wahlen.load")
    counts: list[int] = []
    for t in tables:
        row = conn.execute(f"SELECT count(*) FROM {t}").fetchone()
        assert row is not None
        counts.append(int(row[0]))
    return (counts[0], counts[1], counts[2], counts[3], counts[4])


@pytest.mark.timeout(60)
def test_db_checks_stop_load_and_accepted_red_check_stored(
    database_url: str,
    invented_municipality: Any,
) -> None:
    """Req. 4: red checks roll back all tables with file/unit/figures; accepted checks commit."""
    db.upgrade(database_url, "head")
    bundle = invented_municipality
    prim_decl = _decl_for(bundle.cfg, "ni-be-2024")
    sec_decl = _decl_for(bundle.cfg, "ni-be-2024-second")

    with psycopg.connect(database_url) as conn:
        baseline = _db_table_counts(conn)

        # 1. Wrong vote sum -> rolls back completely; error names file, unit and figures.
        bad_unit = replace(
            bundle.referendum_primary.units[2],
            contests=(
                replace(
                    bundle.referendum_primary.units[2].contests[0],
                    turnout=replace(
                        bundle.referendum_primary.units[2].contests[0].turnout, valid=999
                    ),
                ),
            ),
        )
        bad_sum = replace(
            bundle.referendum_primary,
            units=(*bundle.referendum_primary.units[:2], bad_unit),
        )
        with pytest.raises(LoadError) as exc_sum:
            load_election_input(
                conn,
                bad_sum,
                cfg=bundle.cfg,
                publisher_source=bundle.publisher_source,
                source_decl=prim_decl,
                filename="bad_sum.xlsx",
                sha256=prim_decl.meta.sha256,
                file_bytes=2048,
                fetched_at="2026-12-25",
            )
        msg_sum = str(exc_sum.value)
        assert "bad_sum.xlsx" in msg_sum and "003" in msg_sum and "999" in msg_sum
        assert _db_table_counts(conn) == baseline

        # 2a. Polling district belonging to no place -> rolls back completely.
        stray_unit = replace(
            bundle.referendum_primary.units[2], number="099", source_ref="stray.xlsx:row 9"
        )
        bad_place = replace(
            bundle.referendum_primary, units=(*bundle.referendum_primary.units, stray_unit)
        )
        with pytest.raises(LoadError, match=r"bad_place\.xlsx.*099"):
            load_election_input(
                conn,
                bad_place,
                cfg=bundle.cfg,
                publisher_source=bundle.publisher_source,
                source_decl=prim_decl,
                filename="bad_place.xlsx",
                sha256=prim_decl.meta.sha256,
                file_bytes=2048,
                fetched_at="2026-12-25",
            )
        assert _db_table_counts(conn) == baseline

        # 2b. Polling district assigned to two places -> rolls back completely.
        dup_places = list(bundle.cfg.places.places)
        sued_idx = next(i for i, p in enumerate(dup_places) if p.slug == "sueddorf")
        dup_places[sued_idx] = replace(
            dup_places[sued_idx],
            periods=tuple(
                replace(per, numbers=(*per.numbers, "001")) for per in dup_places[sued_idx].periods
            ),
        )
        cfg_dup = replace(bundle.cfg, places=replace(bundle.cfg.places, places=tuple(dup_places)))
        with pytest.raises(LoadError, match=r"two_places\.xlsx.*001"):
            load_election_input(
                conn,
                bundle.referendum_primary,
                cfg=cfg_dup,
                publisher_source=bundle.publisher_source,
                source_decl=prim_decl,
                filename="two_places.xlsx",
                sha256=prim_decl.meta.sha256,
                file_bytes=2048,
                fetched_at="2026-12-25",
            )
        assert _db_table_counts(conn) == baseline

        # 3. Unmapped ballot option -> rolls back completely.
        fed_decl = _decl_for(bundle.cfg, "ni-btw-2025")
        bad_opt_contest = replace(
            bundle.federal_primary.contests[0],
            options=(
                *bundle.federal_primary.contests[0].options[:3],
                OptionRow(4, "list", "Unbekannte Liste XYZ", "XYZ", "XYZ"),
            ),
        )
        bad_opt = replace(bundle.federal_primary, contests=(bad_opt_contest,))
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
        assert _db_table_counts(conn) == baseline

        # 4. Accepted red check -> commits and stores accepted=True + accepted_reason.
        cfg_accept = replace(
            bundle.cfg,
            accepted_checks=(
                AcceptedCheck(
                    election="buergerentscheid-2024",
                    check="votes_equal_valid",
                    reason=BilingualText(
                        "Official print misprints valid total as 999 in unit 003.",
                        "Official print misprints valid total as 999 in unit 003.",
                    ),
                ),
                AcceptedCheck(
                    election="buergerentscheid-2024",
                    check="ballots_equal_voters",
                    reason=BilingualText(
                        "Official print misprints valid total as 999 in unit 003.",
                        "Official print misprints valid total as 999 in unit 003.",
                    ),
                ),
            ),
        )
        res_acc = load_election_input(
            conn,
            bad_sum,
            cfg=cfg_accept,
            publisher_source=bundle.publisher_source,
            source_decl=prim_decl,
            filename="accepted_bad_sum.xlsx",
            sha256=prim_decl.meta.sha256,
            file_bytes=2048,
            fetched_at="2026-12-25",
        )
        with conn.cursor() as cur:
            stored = {c.name: c for c in read_checks_from_db(cur, load_id=res_acc.load_id)}
        assert stored["votes_equal_valid"].passed is False
        assert stored["votes_equal_valid"].status == "failed"
        assert stored["votes_equal_valid"].accepted is True
        assert stored["votes_equal_valid"].accepted_reason == " | ".join(
            ["Official print misprints valid total as 999 in unit 003."] * 2
        )
        after_primary = _db_table_counts(conn)

        # 5. Differing second_source against stored primary -> rolls back all tables; names figures.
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
        msg_sec = str(exc_sec.value)
        assert "diff_second.xlsx" in msg_sec and "second_source" in msg_sec
        assert "unit 3" in msg_sec and "primary 59 != second 60" in msg_sec
        assert _db_table_counts(conn) == after_primary


@pytest.mark.timeout(60)
def test_db_out_of_order_load_refreshes_place_unit_and_metadata_propagates(
    database_url: str,
    invented_municipality: Any,
) -> None:
    """M2 & M3: reverse-order load updates place_unit breaks; metadata refresh updates DB."""
    db.upgrade(database_url, "head")
    bundle = invented_municipality
    d1 = _decl_for(bundle.cfg, "ni-bm-2024-r1")
    d2 = _decl_for(bundle.cfg, "ni-bm-2024-r2")

    with psycopg.connect(database_url) as conn:
        # Load round 2 first, then round 1 -> Süddorf break must be present on round 2.
        load_election_input(
            conn,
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
        pu_row = conn.execute(
            """
            SELECT pu.comparable, pu.break_reason_de, pu.break_reason_en
            FROM wahlen.place_unit pu
            JOIN wahlen.place p ON p.id = pu.place_id
            JOIN wahlen.unit u ON u.id = pu.unit_id
            JOIN wahlen.load l ON l.id = u.load_id
            JOIN wahlen.election e ON e.id = l.election_id
            WHERE e.slug = 'buergermeisterwahl-2024-stichwahl' AND p.slug = 'sueddorf'
            """
        ).fetchone()
        assert pu_row is not None and pu_row[0] is False and pu_row[1] and pu_row[2]

        # Reload with updated URL, title, licence and channel (same SHA-256).
        updated_meta = SourceMeta(
            id=d1.meta.id,
            publisher=d1.meta.publisher,
            title="Bürgermeisterwahl 2024 – korrigiert",
            official_url="https://example.invalid/ni/moved/bm24_r1.xlsx",
            sha256=d1.meta.sha256,
            retrieved_on=d1.meta.retrieved_on,
            licence="CC-BY-4.0",
            channel="archived",
            role=d1.meta.role,
        )
        r_upd = load_election_input(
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
        assert r_upd.action == "unchanged"
        reloaded = read_election_inputs_from_db(
            conn, ars=bundle.ars, election_slugs=("buergermeisterwahl-2024",)
        )
        src = reloaded[0].sources[0]
        assert src.official_url == "https://example.invalid/ni/moved/bm24_r1.xlsx"
        assert src.title == "Bürgermeisterwahl 2024 – korrigiert"
        assert src.licence == "CC-BY-4.0"
        assert src.channel == "archived"


@pytest.mark.timeout(60)
def test_db_m1_reload_with_changed_reading_creates_new_version(
    database_url: str,
    invented_municipality: Any,
) -> None:
    """M1 (db): reloading same SHA-256 and reader with changed reading creates version 2."""
    db.upgrade(database_url, "head")
    bundle = invented_municipality
    grw_decl = _decl_for(bundle.cfg, "ni-grw-2021")

    with psycopg.connect(database_url) as conn:
        r1 = load_election_input(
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
        assert (r1.action, r1.version) == ("inserted", 1)

        changed_vpv = replace(
            bundle.council,
            contests=tuple(replace(c, votes_per_voter=4) for c in bundle.council.contests),
        )
        r2 = load_election_input(
            conn,
            changed_vpv,
            cfg=bundle.cfg,
            publisher_source=bundle.publisher_source,
            source_decl=grw_decl,
            filename="grw21.xlsx",
            sha256=grw_decl.meta.sha256,
            file_bytes=1024,
            fetched_at="2026-12-25",
        )
        assert (r2.action, r2.version) == ("updated", 2)
        loaded = read_election_inputs_from_db(
            conn, ars=bundle.ars, election_slugs=("gemeinderatswahl-2021",)
        )
        assert loaded[0].contests[0].votes_per_voter == 4
        vers = conn.execute(
            "SELECT version, is_current FROM wahlen.load ORDER BY version ASC"
        ).fetchall()
        assert vers == [(1, False), (2, True)]
