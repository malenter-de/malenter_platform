"""Tests proving two municipalities share one database without overwriting local parties."""

from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import format_iso_utc
from malenter.instance import InstanceConfigError, load_instance
from malenter.pipeline import compare_releases
from wahlen.parties import PartyIdentity, build_party_registry, load_national_parties
from wahlen.release import release

pytestmark = pytest.mark.unit


def _load_helper(name: str, filename: str) -> Any:
    path = Path(__file__).resolve().parents[1] / filename
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_FAKE = _load_helper("_many_muni_fake_db", "fake_wahlen_release_db.py")
_TWO = _load_helper("_many_muni_two_fixture", "two_municipalities_fixture.py")
_MIG_0049_PATH = (
    Path(__file__).resolve().parents[4]
    / "packages"
    / "malenter"
    / "src"
    / "malenter"
    / "migrations"
    / "versions"
    / "0049_scope_wahlen_parties_and_loads.py"
)


def _rel(conn: Any, inst: Any, out: Path, at: datetime, cat: Path) -> Any:
    return release(conn, inst, released_by="op", out_dir=out, released_at=at, catalogue_dir=cat)


def _assert_same(shared: Any, solo: Any) -> None:
    assert shared.out_dir is not None and solo.out_dir is not None
    _TWO.assert_releases_match_except_meta(
        shared.out_dir,
        solo.out_dir,
        shared_label=shared.label,
        solo_label=solo.label,
        shared_released_at=format_iso_utc(shared.released_at),
        solo_released_at=format_iso_utc(solo.released_at),
    )


def test_two_municipalities_load_release_and_reload_in_one_db_match_solo_releases(
    tmp_path: Path,
) -> None:
    """Shared file + reference total, two councils, and changed-content reload match solo DBs."""
    cat_dir = _TWO.build_shared_catalogue(tmp_path)
    muni_a = _TWO.build_municipality_fixture(
        tmp_path,
        tag="a",
        ars="039990001001",
        name="Musterhausen",
        place_slug="norddorf",
        place_name="Norddorf",
        local_name="Bürgerliste Musterhausen",
        local_short="BLM",
        prev_local_name="Bürgerliste Musterhausen Alt",
        prev_local_short="BLMA",
        vote_offset=10,
        catalogue_dir=cat_dir,
    )
    muni_b = _TWO.build_municipality_fixture(
        tmp_path,
        tag="b",
        ars="039990002002",
        name="Anderstadt",
        place_slug="westfeld",
        place_name="Westfeld",
        local_name="Bürgerliste Anderstadt",
        local_short="BLA",
        prev_local_name="Bürgerliste Anderstadt Alt",
        prev_local_short="BLAA",
        vote_offset=25,
        catalogue_dir=cat_dir,
    )
    inst_a, inst_b = load_instance(muni_a.instance_dir), load_instance(muni_b.instance_dir)
    ts_solo = datetime(2026, 12, 26, 9, 0, 0, tzinfo=UTC)

    solo_a_conn = _FAKE.FakeWahlenReleaseConn()
    solo_a_conn.register_dataset("wahlen", "CC-BY-4.0")
    _TWO.load_municipality(solo_a_conn, muni_a)
    solo_a = _rel(solo_a_conn, inst_a, tmp_path / "solo_a", ts_solo, cat_dir)

    solo_b_conn = _FAKE.FakeWahlenReleaseConn()
    solo_b_conn.register_dataset("wahlen", "CC-BY-4.0")
    _TWO.load_municipality(solo_b_conn, muni_b)
    solo_b = _rel(solo_b_conn, inst_b, tmp_path / "solo_b", ts_solo, cat_dir)

    shared = _FAKE.FakeWahlenReleaseConn()
    shared.register_dataset("wahlen", "CC-BY-4.0")
    _TWO.load_municipality(shared, muni_a)
    _TWO.load_municipality(shared, muni_b)
    assert len(shared.reference_loads) == 1

    rel_a1 = _rel(
        shared, inst_a, tmp_path / "shared_a1", datetime(2026, 12, 26, 10, 0, tzinfo=UTC), cat_dir
    )
    rel_b1 = _rel(
        shared, inst_b, tmp_path / "shared_b1", datetime(2026, 12, 26, 10, 5, tzinfo=UTC), cat_dir
    )

    r_fed_re, r_grw16_re, r_grw21_re = _TWO.load_municipality(shared, muni_a)
    assert (r_fed_re.action, r_grw16_re.action, r_grw21_re.action) == (
        "unchanged",
        "unchanged",
        "unchanged",
    )
    rel_b2 = _rel(
        shared, inst_b, tmp_path / "shared_b2", datetime(2026, 12, 26, 10, 10, tzinfo=UTC), cat_dir
    )
    rel_a2 = _rel(
        shared, inst_a, tmp_path / "shared_a2", datetime(2026, 12, 26, 10, 15, tzinfo=UTC), cat_dir
    )

    # Changed-content reload of A (2021 council votes + SHA changed) while B stays loaded.
    muni_a_v2 = _TWO.update_municipality_council(muni_a, vote_delta=5)
    r_fed_v2, r_grw16_v2, r_grw21_v2 = _TWO.load_municipality(shared, muni_a_v2)
    assert (r_fed_v2.action, r_grw16_v2.action, r_grw21_v2.action) == (
        "unchanged",
        "unchanged",
        "updated",
    )
    assert r_grw21_v2.version == 2
    assert len(shared.reference_loads) == 1

    _TWO.load_municipality(solo_a_conn, muni_a_v2)
    solo_a_v2 = _rel(
        solo_a_conn,
        inst_a,
        tmp_path / "solo_a_v2",
        datetime(2026, 12, 26, 9, 30, tzinfo=UTC),
        cat_dir,
    )
    solo_a_fresh_conn = _FAKE.FakeWahlenReleaseConn()
    solo_a_fresh_conn.register_dataset("wahlen", "CC-BY-4.0")
    _TWO.load_municipality(solo_a_fresh_conn, muni_a_v2)
    solo_a_fresh = _rel(solo_a_fresh_conn, inst_a, tmp_path / "solo_a_fresh", ts_solo, cat_dir)
    rel_b3 = _rel(
        shared, inst_b, tmp_path / "shared_b3", datetime(2026, 12, 26, 10, 20, tzinfo=UTC), cat_dir
    )
    rel_a3 = _rel(
        shared, inst_a, tmp_path / "shared_a3", datetime(2026, 12, 26, 10, 25, tzinfo=UTC), cat_dir
    )

    for rel_a in (rel_a1, rel_a2):
        _assert_same(rel_a, solo_a)
    _assert_same(rel_a3, solo_a_v2)
    assert rel_a3.out_dir is not None and solo_a_fresh.out_dir is not None
    assert all(
        c.identical
        for c in compare_releases({"wahlen": rel_a3.out_dir}, {"wahlen": solo_a_fresh.out_dir})
    )
    for rel_b in (rel_b1, rel_b2, rel_b3):
        _assert_same(rel_b, solo_b)


def test_party_registry_refuses_national_continuing_local() -> None:
    """A nationwide party must not declare a local party as its predecessor."""
    nat = PartyIdentity("nat-a", "NA", "National A", "party", ("NA",))
    loc_prev = PartyIdentity("loc-prev", "LP", "Local Prev", "voter_group", ("LP",))
    bad_nat = PartyIdentity(
        "nat-bad", "NB", "National Bad", "party", ("NB",), successor_of="loc-prev"
    )
    with pytest.raises(InstanceConfigError, match="nat-bad"):
        build_party_registry([nat, bad_nat], [loc_prev])


def test_party_registry_marks_scope_and_validates_predecessors() -> None:
    """Nationwide and instance parties carry ``is_local`` and valid successor links."""
    nat = PartyIdentity("nat-a", "NA", "National A", "party", ("NA",))
    loc_prev = PartyIdentity("loc-prev", "LP", "Local Prev", "voter_group", ("LP",))
    loc_next = PartyIdentity(
        "loc-next", "LN", "Local Next", "voter_group", ("LN",), successor_of="loc-prev"
    )
    loc_from_nat = PartyIdentity(
        "loc-nat", "LG", "Local From Nat", "voter_group", ("LG",), successor_of="nat-a"
    )
    reg = build_party_registry([nat], [loc_prev, loc_next, loc_from_nat])
    assert reg.parties_by_key["nat-a"].is_local is False
    assert reg.parties_by_key["loc-prev"].is_local is True
    assert reg.parties_by_key["loc-next"].is_local is True
    assert reg.parties_by_key["loc-nat"].is_local is True

    self_ref = PartyIdentity(
        "loc-self", "LS", "Self", "voter_group", ("LS",), successor_of="loc-self"
    )
    with pytest.raises(InstanceConfigError, match="cannot continue itself"):
        build_party_registry([nat], [self_ref])

    missing = PartyIdentity("loc-miss", "LM", "Miss", "voter_group", ("LM",), successor_of="ghost")
    with pytest.raises(InstanceConfigError, match="unknown successor_of"):
        build_party_registry([nat], [missing])


def test_migration_0049_national_keys_are_declared_in_national_parties_toml() -> None:
    """Every key frozen in migration 0049 is a declared nationwide key in ``national_parties.toml``."""
    spec = importlib.util.spec_from_file_location("_mig_0049_parity", _MIG_0049_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    declared = frozenset(p.key for p in load_national_parties())
    assert len(mod._NATIONAL_PARTY_KEYS) >= 176
    assert frozenset(mod._NATIONAL_PARTY_KEYS) <= declared


def test_fake_db_enforces_0049_scope_and_load_constraints() -> None:
    """In-memory fake exercises scoped party, load and municipality checks for offline SQL tests."""
    conn = _FAKE.FakeWahlenReleaseConn()
    with conn.cursor() as cur:
        a_id = cur.execute(
            "INSERT INTO core.area (level, key_scheme, key, ars, name, valid_from, valid_to) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
            ("municipality", "ars", "039990001001", "039990001001", "A", None, None),
        ).fetchone()[0]  # type: ignore[index]
        b_id = cur.execute(
            "INSERT INTO core.area (level, key_scheme, key, ars, name, valid_from, valid_to) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
            ("municipality", "ars", "039990002002", "039990002002", "B", None, None),
        ).fetchone()[0]  # type: ignore[index]
        pa_area = cur.execute(
            "INSERT INTO core.area (level, key_scheme, key, ars, name, valid_from, valid_to) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
            ("locality", "local", "039990001001:a", None, "PA", None, None),
        ).fetchone()[0]  # type: ignore[index]
        cur.execute(
            "INSERT INTO core.source (id, title, publisher, address, licence, terms) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            ("s1", "S", "P", "https://example.invalid", "CC-BY-4.0", None),
        )
        doc_id = cur.execute(
            "INSERT INTO core.document (source_id, kind, title, official_url, filename, sha256, bytes, fetched_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (
                "s1",
                "election_results",
                "D",
                "https://example.invalid/d",
                "d.csv",
                "a" * 64,
                10,
                "2026-12-25",
            ),
        ).fetchone()[0]  # type: ignore[index]

        # Scoped party upserts and successor constraints.
        nat_id = cur.execute(
            "INSERT INTO wahlen.party (owner_area_id, is_local, key, name, short_name, kind, "
            "successor_of_id, successor_is_local, successor_owner_area_id, evidence) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (None, False, "cdu", "CDU", "CDU", "party", None, None, None, "Nat."),
        ).fetchone()[0]  # type: ignore[index]
        loc_a = cur.execute(
            "INSERT INTO wahlen.party (owner_area_id, is_local, key, name, short_name, kind, "
            "successor_of_id, successor_is_local, successor_owner_area_id, evidence) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (a_id, True, "bl", "BL A", "BLA", "voter_group", None, None, None, "A."),
        ).fetchone()[0]  # type: ignore[index]
        loc_b = cur.execute(
            "INSERT INTO wahlen.party (owner_area_id, is_local, key, name, short_name, kind, "
            "successor_of_id, successor_is_local, successor_owner_area_id, evidence) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (b_id, True, "bl", "BL B", "BLB", "voter_group", None, None, None, "B."),
        ).fetchone()[0]  # type: ignore[index]
        assert loc_a != loc_b and nat_id != loc_a

        for bad_party in (
            (a_id, True, "bad1", "X", "X", "voter_group", loc_b, True, b_id, "E."),
            (a_id, True, "bad2", "X", "X", "voter_group", loc_b, True, a_id, "E."),
            (None, False, "bad3", "X", "X", "party", loc_a, True, a_id, "E."),
            (None, False, "bad4", "X", "X", "party", loc_a, False, None, "E."),
        ):
            with pytest.raises(RuntimeError):
                cur.execute(
                    "INSERT INTO wahlen.party (owner_area_id, is_local, key, name, short_name, kind, "
                    "successor_of_id, successor_is_local, successor_owner_area_id, evidence) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                    bad_party,
                )

        # Elections, loads, contests, options, units, place.
        el_a = cur.execute(
            "INSERT INTO wahlen.election (slug, kind, election_date, round, area_id, title, title_en, note_de, note_en, coverage) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            ("e1", "municipal_council", "2021-09-12", 1, a_id, "A", "A", None, None, "districts"),
        ).fetchone()[0]  # type: ignore[index]
        el_b = cur.execute(
            "INSERT INTO wahlen.election (slug, kind, election_date, round, area_id, title, title_en, note_de, note_en, coverage) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            ("e1", "municipal_council", "2021-09-12", 1, b_id, "B", "B", None, None, "districts"),
        ).fetchone()[0]  # type: ignore[index]
        with pytest.raises(RuntimeError, match="fk_wahlen_election_runs_after_same_area"):
            cur.execute("UPDATE wahlen.election SET runs_after_id = %s WHERE id = %s", (el_a, el_b))

        load_a = cur.execute(
            "INSERT INTO wahlen.load (election_id, municipality_id, document_id, source_key, version, reader, role, result_status, channel, licence, reference_error, is_current) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE) RETURNING id",
            (el_a, a_id, doc_id, "sa", 1, "r", "primary", "final", "official", "CC-BY-4.0", None),
        ).fetchone()[0]  # type: ignore[index]
        load_b = cur.execute(
            "INSERT INTO wahlen.load (election_id, municipality_id, document_id, source_key, version, reader, role, result_status, channel, licence, reference_error, is_current) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE) RETURNING id",
            (el_b, b_id, doc_id, "sb", 1, "r", "primary", "final", "official", "CC-BY-4.0", None),
        ).fetchone()[0]  # type: ignore[index]
        con_a = cur.execute(
            "INSERT INTO wahlen.contest (load_id, municipality_id, kind, position, leads, votes_per_voter, question, regular_seats, awarded_seats) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (load_a, a_id, "single", 1, True, 1, None, None, None),
        ).fetchone()[0]  # type: ignore[index]
        con_b = cur.execute(
            "INSERT INTO wahlen.contest (load_id, municipality_id, kind, position, leads, votes_per_voter, question, regular_seats, awarded_seats) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (load_b, b_id, "single", 1, True, 1, None, None, None),
        ).fetchone()[0]  # type: ignore[index]

        with pytest.raises(RuntimeError):
            cur.execute(
                "INSERT INTO wahlen.option (contest_id, load_id, municipality_id, position, kind, printed_name, printed_short, source_column, party_id, party_is_local, party_owner_area_id) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (con_a, load_a, a_id, 9, "list", "X", "X", "X", loc_b, True, b_id),
            )
        opt_a = cur.execute(
            "INSERT INTO wahlen.option (contest_id, load_id, municipality_id, position, kind, printed_name, printed_short, source_column, party_id, party_is_local, party_owner_area_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (con_a, load_a, a_id, 1, "list", "BLA", "BLA", "BLA", loc_a, True, a_id),
        ).fetchone()[0]  # type: ignore[index]
        opt_b = cur.execute(
            "INSERT INTO wahlen.option (contest_id, load_id, municipality_id, position, kind, printed_name, printed_short, source_column, party_id, party_is_local, party_owner_area_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (con_b, load_b, b_id, 1, "list", "BLB", "BLB", "BLB", loc_b, True, b_id),
        ).fetchone()[0]  # type: ignore[index]
        unit_a = cur.execute(
            "INSERT INTO wahlen.unit (load_id, municipality_id, area_id, position, is_printed_total, area_key, kind, postal_mode, election_kind, number, printed_name, source_ref) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (
                load_a,
                a_id,
                a_id,
                1,
                False,
                "039990001001",
                "ballot_box",
                "included",
                None,
                "001",
                "PA",
                "l1",
            ),
        ).fetchone()[0]  # type: ignore[index]
        unit_b = cur.execute(
            "INSERT INTO wahlen.unit (load_id, municipality_id, area_id, position, is_printed_total, area_key, kind, postal_mode, election_kind, number, printed_name, source_ref) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (
                load_b,
                b_id,
                b_id,
                1,
                False,
                "039990002002",
                "ballot_box",
                "included",
                None,
                "001",
                "PB",
                "l1",
            ),
        ).fetchone()[0]  # type: ignore[index]
        place_a = cur.execute(
            "INSERT INTO wahlen.place (municipality_id, area_id, slug, name, position) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (a_id, pa_area, "pa", "PA", 1),
        ).fetchone()[0]  # type: ignore[index]

        with pytest.raises(RuntimeError, match="fk_wahlen_turnout_contest_load"):
            cur.execute(
                "INSERT INTO wahlen.turnout (load_id, unit_id, contest_id, entitled) VALUES (%s, %s, %s, %s)",
                (load_a, unit_a, con_b, 100),
            )
        with pytest.raises(RuntimeError, match="fk_wahlen_vote_option_load"):
            cur.execute(
                "INSERT INTO wahlen.vote (load_id, unit_id, option_id, votes, printed_share, negative_note_id) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (load_a, unit_a, opt_b, 10, None, None),
            )
        with pytest.raises(RuntimeError, match="ck_wahlen_vote_has_value"):
            cur.execute(
                "INSERT INTO wahlen.vote (load_id, unit_id, option_id, votes, printed_share, negative_note_id) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (load_a, unit_a, opt_a, None, None, None),
            )
        with pytest.raises(RuntimeError, match="fk_wahlen_seat_option_load"):
            cur.execute(
                "INSERT INTO wahlen.seat (load_id, option_id, unit_id, seats, direct_seats, women, men) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (load_a, opt_b, None, 3, None, None, None),
            )
        with pytest.raises(RuntimeError, match="fk_wahlen_seat_unit_load"):
            cur.execute(
                "INSERT INTO wahlen.seat (load_id, option_id, unit_id, seats, direct_seats, women, men) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (load_a, opt_a, unit_b, 3, None, None, None),
            )
        with pytest.raises(RuntimeError, match="fk_wahlen_place_unit_unit_municipality"):
            cur.execute(
                "INSERT INTO wahlen.place_unit (municipality_id, place_id, unit_id, comparable, break_reason_de, break_reason_en, evidence, evidence_en) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (a_id, place_a, unit_b, True, None, None, "E.", "E."),
            )
        ref_id = cur.execute(
            "INSERT INTO wahlen.reference_load (election_kind, election_date, round, area_id, area_level, area_key, area_name_de, area_name_en, document_id, source_key, sha256, version, reader, result_status, is_current) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE) RETURNING id",
            (
                "federal",
                "2025-02-23",
                1,
                a_id,
                "country",
                "900000000000",
                "L",
                "C",
                doc_id,
                "r",
                "e" * 64,
                1,
                "r",
                "final",
            ),
        ).fetchone()[0]  # type: ignore[index]
        with pytest.raises(RuntimeError, match="fk_wahlen_ref_vote_turnout"):
            cur.execute(
                "INSERT INTO wahlen.reference_vote (reference_load_id, contest_kind, contest_position, basis, option_position, option_kind, printed_name, printed_short, votes) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (ref_id, "second_vote", 1, "all", 1, "list", "CDU", "CDU", 10),
            )


def test_two_municipalities_sharing_same_official_file_release_independently(
    tmp_path: Path,
) -> None:
    """Two municipalities sharing the exact same official file sha256 with distinct dates/titles both release."""
    from dataclasses import replace
    from datetime import date

    from wahlen.instance import load_elections_instance
    from wahlen.load import load_election_input

    muni_a = _TWO.build_municipality_fixture(
        tmp_path,
        tag="a",
        ars="039990001001",
        name="Musterhausen",
        place_slug="norddorf",
        place_name="Norddorf",
        local_name="Bürgerliste Musterhausen",
        local_short="BLM",
        prev_local_name="Bürgerliste Musterhausen Alt",
        prev_local_short="BLMA",
        vote_offset=10,
    )
    muni_b = _TWO.build_municipality_fixture(
        tmp_path,
        tag="b",
        ars="039990002002",
        name="Anderstadt",
        place_slug="westfeld",
        place_name="Westfeld",
        local_name="Bürgerliste Anderstadt",
        local_short="BLA",
        prev_local_name="Bürgerliste Anderstadt Alt",
        prev_local_short="BLAA",
        vote_offset=25,
    )
    fed_a_orig = next(d for d in muni_a.cfg.elections if d.slug == "bundestagswahl-2025").sources[0]
    fed_b_orig = next(d for d in muni_b.cfg.elections if d.slug == "bundestagswahl-2025").sources[0]
    shared_sha = fed_a_orig.meta.sha256
    shared_url = "https://example.invalid/shared/btw25.zip"
    p_a = muni_a.instance_dir / "elections" / "sources.toml"
    p_a.write_text(
        p_a.read_text("utf-8")
        .replace("retrieved_on = 2026-12-25", "retrieved_on = 2026-12-20", 1)
        .replace("https://example.invalid/a/btw25.zip", shared_url),
        "utf-8",
    )
    p_b = muni_b.instance_dir / "elections" / "sources.toml"
    p_b.write_text(
        p_b.read_text("utf-8")
        .replace(fed_b_orig.meta.sha256, shared_sha)
        .replace("https://example.invalid/b/btw25.zip", shared_url),
        "utf-8",
    )

    cfg_a = load_elections_instance(muni_a.instance_dir, catalogue_dir=muni_a.catalogue_dir)
    cfg_b = load_elections_instance(muni_b.instance_dir, catalogue_dir=muni_b.catalogue_dir)
    inst_a, inst_b = load_instance(muni_a.instance_dir), load_instance(muni_b.instance_dir)
    by_a = {d.slug: d.sources[0] for d in cfg_a.elections}
    by_b = {d.slug: d.sources[0] for d in cfg_b.elections}
    fed_a_in = replace(
        muni_a.federal,
        sources=(
            replace(
                muni_a.federal.sources[0], retrieved_on=date(2026, 12, 20), official_url=shared_url
            ),
        ),
    )
    fed_b_in = replace(
        muni_b.federal,
        sources=(replace(muni_b.federal.sources[0], sha256=shared_sha, official_url=shared_url),),
    )

    shared = _FAKE.FakeWahlenReleaseConn()
    shared.register_dataset("wahlen", "CC-BY-4.0")
    for cfg, pub, items in (
        (
            cfg_a,
            muni_a.publisher_source,
            [
                (fed_a_in, by_a["bundestagswahl-2025"], "btw25_shared.zip", "2026-12-20"),
                (muni_a.council_prev, by_a["gemeinderatswahl-2016"], "grw16_a.xlsx", "2026-12-25"),
                (muni_a.council, by_a["gemeinderatswahl-2021"], "grw21_a.xlsx", "2026-12-25"),
            ],
        ),
        (
            cfg_b,
            muni_b.publisher_source,
            [
                (fed_b_in, by_b["bundestagswahl-2025"], "btw25_shared.zip", "2026-12-25"),
                (muni_b.council_prev, by_b["gemeinderatswahl-2016"], "grw16_b.xlsx", "2026-12-25"),
                (muni_b.council, by_b["gemeinderatswahl-2021"], "grw21_b.xlsx", "2026-12-25"),
            ],
        ),
    ):
        for inp, decl, fname, fetched in items:
            load_election_input(
                shared,
                inp,
                cfg=cfg,
                publisher_source=pub,
                source_decl=decl,
                filename=fname,
                sha256=decl.meta.sha256,
                file_bytes=2048,
                fetched_at=fetched,
            )

    rel_a1 = _rel(
        shared,
        inst_a,
        tmp_path / "sh_a1",
        datetime(2026, 12, 26, 10, 0, tzinfo=UTC),
        muni_a.catalogue_dir,
    )
    rel_b1 = _rel(
        shared,
        inst_b,
        tmp_path / "sh_b1",
        datetime(2026, 12, 26, 10, 5, tzinfo=UTC),
        muni_b.catalogue_dir,
    )
    assert rel_a1.out_dir is not None and rel_b1.out_dir is not None
    r_reload = load_election_input(
        shared,
        fed_a_in,
        cfg=cfg_a,
        publisher_source=muni_a.publisher_source,
        source_decl=by_a["bundestagswahl-2025"],
        filename="btw25_shared.zip",
        sha256=shared_sha,
        file_bytes=2048,
        fetched_at="2026-12-20",
    )
    assert r_reload.action == "unchanged"
    rel_b2 = _rel(
        shared,
        inst_b,
        tmp_path / "sh_b2",
        datetime(2026, 12, 26, 10, 10, tzinfo=UTC),
        muni_b.catalogue_dir,
    )
    assert rel_b2.out_dir is not None
