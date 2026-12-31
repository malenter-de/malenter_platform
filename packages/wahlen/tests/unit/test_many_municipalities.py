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
from wahlen.parties import PartyIdentity, build_party_registry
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


def test_two_municipalities_load_release_and_reload_in_one_db_match_solo_releases(
    tmp_path: Path,
) -> None:
    """Load A, load B, release A, release B, reload A, release B, release A match solo DBs."""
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
    inst_a = load_instance(muni_a.instance_dir)
    inst_b = load_instance(muni_b.instance_dir)

    # Solo baseline releases: each municipality in its own database.
    solo_a_conn = _FAKE.FakeWahlenReleaseConn()
    solo_a_conn.register_dataset("wahlen", "CC-BY-4.0")
    _TWO.load_municipality(solo_a_conn, muni_a)
    ts_solo = datetime(2026, 12, 26, 9, 0, 0, tzinfo=UTC)
    solo_a = release(
        solo_a_conn, inst_a, released_by="op", out_dir=tmp_path / "solo_a", released_at=ts_solo
    )

    solo_b_conn = _FAKE.FakeWahlenReleaseConn()
    solo_b_conn.register_dataset("wahlen", "CC-BY-4.0")
    _TWO.load_municipality(solo_b_conn, muni_b)
    solo_b = release(
        solo_b_conn, inst_b, released_by="op", out_dir=tmp_path / "solo_b", released_at=ts_solo
    )

    # Shared database sequence: load A, load B, release A, release B, reload A, release B, release A.
    shared = _FAKE.FakeWahlenReleaseConn()
    shared.register_dataset("wahlen", "CC-BY-4.0")
    _TWO.load_municipality(shared, muni_a)
    _TWO.load_municipality(shared, muni_b)

    rel_a1 = release(
        shared,
        inst_a,
        released_by="op",
        out_dir=tmp_path / "shared_a1",
        released_at=datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC),
    )
    rel_b1 = release(
        shared,
        inst_b,
        released_by="op",
        out_dir=tmp_path / "shared_b1",
        released_at=datetime(2026, 12, 26, 10, 5, 0, tzinfo=UTC),
    )

    # Reload A (unchanged idempotent reload), then release B again and A again.
    r_fed_re, r_grw_re = _TWO.load_municipality(shared, muni_a)
    assert r_fed_re.action == "unchanged"
    assert r_grw_re.action == "unchanged"

    rel_b2 = release(
        shared,
        inst_b,
        released_by="op",
        out_dir=tmp_path / "shared_b2",
        released_at=datetime(2026, 12, 26, 10, 10, 0, tzinfo=UTC),
    )
    rel_a2 = release(
        shared,
        inst_a,
        released_by="op",
        out_dir=tmp_path / "shared_a2",
        released_at=datetime(2026, 12, 26, 10, 15, 0, tzinfo=UTC),
    )

    for rel_a in (rel_a1, rel_a2):
        assert rel_a.out_dir is not None and solo_a.out_dir is not None
        _TWO.assert_releases_match_except_meta(
            rel_a.out_dir,
            solo_a.out_dir,
            shared_label=rel_a.label,
            solo_label=solo_a.label,
            shared_released_at=format_iso_utc(rel_a.released_at),
            solo_released_at=format_iso_utc(solo_a.released_at),
        )
    for rel_b in (rel_b1, rel_b2):
        assert rel_b.out_dir is not None and solo_b.out_dir is not None
        _TWO.assert_releases_match_except_meta(
            rel_b.out_dir,
            solo_b.out_dir,
            shared_label=rel_b.label,
            solo_label=solo_b.label,
            shared_released_at=format_iso_utc(rel_b.released_at),
            solo_released_at=format_iso_utc(solo_b.released_at),
        )


def test_party_registry_refuses_national_continuing_local() -> None:
    """A nationwide party must not declare a local party as its predecessor."""
    nat = PartyIdentity("nat-a", "NA", "National A", "party", ("NA",))
    loc_prev = PartyIdentity("loc-prev", "LP", "Local Prev", "voter_group", ("LP",))
    bad_nat = PartyIdentity(
        "nat-bad", "NB", "National Bad", "party", ("NB",), successor_of="loc-prev"
    )
    with pytest.raises(InstanceConfigError, match="nat-bad"):
        build_party_registry([nat, bad_nat], [loc_prev])
