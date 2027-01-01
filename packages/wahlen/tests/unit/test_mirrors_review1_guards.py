"""Guard tests for Finding 5 of ``wa-history-mirrors`` review 1."""

from __future__ import annotations

import importlib.util
import json
import sys
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import load_instance
from wahlen.checks import run_election_checks
from wahlen.instance import load_elections_instance
from wahlen.load import load_election_input
from wahlen.math_rules import gap_between
from wahlen.model import (
    BilingualText,
    ElectionNote,
    GapDef,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import load_party_registry
from wahlen.places import parse_places_config
from wahlen.release import release

pytestmark = pytest.mark.unit

REG = load_party_registry()


def _load_fake_release_conn_cls() -> type[Any]:
    path = Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py"
    spec = importlib.util.spec_from_file_location("_wahlen_fake_release_db_r1", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.FakeWahlenReleaseConn


def _places(*groups: tuple[str, list[str]]) -> Any:
    return parse_places_config(
        {
            "place": [
                {
                    "slug": slug,
                    "name": slug.title(),
                    "units": [
                        {
                            "elections": {"from": date(1990, 1, 1)},
                            "numbers": nums,
                            "evidence": {"de": f"Beleg für {slug}", "en": f"Evidence for {slug}"},
                        }
                    ],
                }
                for slug, nums in groups
            ]
        },
        Path("places.toml"),
    )


def _included_unit(ars: str, number: str, *, votes: tuple[tuple[int, int], ...]) -> UnitRow:
    valid = sum(v for _, v in votes)
    return UnitRow(
        area_key=ars,
        number=number,
        printed_name=f"Saal {number}",
        kind="ballot_box",
        postal_mode="included",
        source_ref=f"p:u{number}",
        contests=(
            UnitContestRow(
                contest_kind="second_vote",
                contest_position=1,
                turnout=TurnoutRow(
                    entitled=300,
                    entitled_without_card=270,
                    entitled_with_card=30,
                    entitled_added=0,
                    voters=valid + 4,
                    voters_without_card=valid - 16,
                    voters_ballot_box_with_card=0,
                    voters_postal=20,
                    invalid=4,
                    valid=valid,
                ),
                votes=tuple(VoteRow(pos, v) for pos, v in votes),
            ),
        ),
    )


def test_gap_between_prefers_municipality_gap_over_earlier_place_gap() -> None:
    """Finding 5: gap_between lets a municipality gap win even when a place gap appears first."""
    place_gap = GapDef(
        kind="federal",
        from_date=date(1987, 1, 25),
        to_date=date(1987, 1, 25),
        missing="districts",
        note=BilingualText(de="Ortslücke", en="Place gap"),
        contest="first_vote",
    )
    muni_gap = GapDef(
        kind="federal",
        from_date=date(1987, 1, 25),
        to_date=date(1987, 1, 25),
        missing="votes",
        note=BilingualText(de="Gemeindelücke 1987", en="Municipality gap 1987"),
        contest="first_vote",
    )
    gaps = (place_gap, muni_gap)
    hit_place = gap_between(
        gaps,
        "federal",
        date(1983, 3, 6),
        date(1990, 12, 2),
        place_level=True,
        contest="first_vote",
    )
    assert hit_place == muni_gap

    hit_muni = gap_between(
        gaps,
        "federal",
        date(1983, 3, 6),
        date(1990, 12, 2),
        place_level=False,
        contest="first_vote",
    )
    assert hit_muni == muni_gap

    # When only the place gap exists, place_level=True returns it and place_level=False ignores it.
    assert (
        gap_between(
            (place_gap,),
            "federal",
            date(1983, 3, 6),
            date(1990, 12, 2),
            place_level=True,
            contest="first_vote",
        )
        == place_gap
    )
    assert (
        gap_between(
            (place_gap,),
            "federal",
            date(1983, 3, 6),
            date(1990, 12, 2),
            place_level=False,
            contest="first_vote",
        )
        is None
    )


def test_second_source_local_included_cross_refuses_postal_mixed_and_total_only(
    helpers: Any,
) -> None:
    """Finding 5: every guard of local_included_cross keeps non-matching second sources uncompared."""
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]))
    p_units = (
        _included_unit(h.invented_ars, "1", votes=((1, 100), (2, 80))),
        _included_unit(h.invented_ars, "2", votes=((1, 110), (2, 90))),
    )

    # Guard 1 (not s_postal): second source has unstated ballot boxes PLUS a separate postal unit.
    sec_with_postal = replace(
        h.make_election(
            "landtagswahl-2012",
            kind="state",
            election_date=date(2012, 5, 6),
            units=(
                h.make_unit(
                    "1",
                    postal_mode=None,
                    entitled=300,
                    with_card=30,
                    voters=164,
                    invalid=4,
                    valid=160,
                    votes=((1, 90), (2, 70)),
                    source_ref="s:u1",
                ),
                h.make_unit(
                    "2",
                    postal_mode=None,
                    entitled=300,
                    with_card=30,
                    voters=184,
                    invalid=4,
                    valid=180,
                    votes=((1, 100), (2, 80)),
                    source_ref="s:u2",
                ),
                h.make_unit(
                    "900",
                    kind="postal",
                    postal_mode="postal",
                    entitled=0,
                    with_card=0,
                    voters=40,
                    invalid=0,
                    valid=40,
                    votes=((1, 20), (2, 20)),
                    source_ref="s:p",
                ),
            ),
        ),
        sources=(h.make_source("sec-postal", role="second_source"),),
    )
    prim_postal = h.make_election(
        "landtagswahl-2012",
        kind="state",
        election_date=date(2012, 5, 6),
        units=p_units,
        second_sources=(sec_with_postal,),
    )
    chk1 = next(
        c
        for c in run_election_checks(prim_postal, places_config=pl, party_registry=REG)
        if c.name == "second_source"
    )
    assert chk1.passed is None
    assert chk1.status == "not_compared"

    # Guard 2 (all postal_mode is None): second source mixes 'separate' and None ballot boxes.
    sec_mixed_mode = replace(
        h.make_election(
            "landtagswahl-2012",
            kind="state",
            election_date=date(2012, 5, 6),
            units=(
                h.make_unit(
                    "1",
                    postal_mode="separate",
                    entitled=300,
                    with_card=30,
                    voters=184,
                    invalid=4,
                    valid=180,
                    votes=((1, 100), (2, 80)),
                    source_ref="s:u1",
                ),
                h.make_unit(
                    "2",
                    postal_mode=None,
                    entitled=300,
                    with_card=30,
                    voters=204,
                    invalid=4,
                    valid=200,
                    votes=((1, 110), (2, 90)),
                    source_ref="s:u2",
                ),
            ),
        ),
        sources=(h.make_source("sec-mixed", role="second_source"),),
    )
    prim_mixed = h.make_election(
        "landtagswahl-2012",
        kind="state",
        election_date=date(2012, 5, 6),
        units=p_units,
        second_sources=(sec_mixed_mode,),
    )
    chk2 = next(
        c
        for c in run_election_checks(prim_mixed, places_config=pl, party_registry=REG)
        if c.name == "second_source"
    )
    assert chk2.passed is None
    assert chk2.status == "not_compared"

    # Guard 3 (bool(s_bb) or bool(s_part)): second source carries only a printed total with postal_mode=None.
    sec_total_only = replace(
        h.make_election(
            "landtagswahl-2012",
            kind="state",
            election_date=date(2012, 5, 6),
            units=(),
            printed_totals=(
                h.make_unit(
                    "",
                    kind="total",
                    postal_mode=None,
                    entitled=600,
                    with_card=60,
                    voters=388,
                    invalid=8,
                    valid=380,
                    votes=((1, 210), (2, 170)),
                    source_ref="s:tot",
                ),
            ),
        ),
        sources=(h.make_source("sec-tot", role="second_source"),),
    )
    prim_total = h.make_election(
        "landtagswahl-2012",
        kind="state",
        election_date=date(2012, 5, 6),
        units=p_units,
        second_sources=(sec_total_only,),
    )
    chk3 = next(
        c
        for c in run_election_checks(prim_total, places_config=pl, party_registry=REG)
        if c.name == "second_source"
    )
    assert chk3.passed is None
    assert chk3.status == "not_compared"


def test_release_emits_declared_source_notes_in_frozen_api_answers(
    tmp_path: Path,
    invented_municipality: Any,
) -> None:
    """Finding 5: release() forwards declared Source.note through read_election_inputs_from_db into api/."""
    bundle = invented_municipality
    note_de = "Aus einer aufbewahrten Kopie gelesen; mit dem Bericht abgeglichen."
    note_en = "Read from a kept copy; checked against the printed report."

    # Narrow Musterhausen sources.toml to the single municipal election with a mirror source note.
    sources_toml = bundle.instance_dir / "elections" / "sources.toml"
    raw = sources_toml.read_text(encoding="utf-8")
    # Keep only the gemeindewahl-2021 declaration and attach channel="mirror" + note.
    marker = f'slug = "{bundle.council.slug}"'
    idx = raw.index(marker)
    block_start = raw.rindex("[[election]]", 0, idx)
    grw_block = raw[block_start:].replace('channel = "official"', 'channel = "mirror"', 1)
    grw_block = grw_block.rstrip() + f'\nnote = {{ de = "{note_de}", en = "{note_en}" }}\n'
    sources_toml.write_text(grw_block, encoding="utf-8")

    cfg = load_elections_instance(bundle.instance_dir, catalogue_dir=bundle.catalogue_dir)
    src_decl = cfg.elections[0].sources[0]
    assert src_decl.meta.note == ElectionNote(de=note_de, en=note_en, kind="provenance")

    fake_conn_cls = _load_fake_release_conn_cls()
    conn = fake_conn_cls()
    conn.register_dataset("wahlen", "CC-BY-4.0")
    grw_input = replace(bundle.council, sources=(src_decl.meta,))
    res = load_election_input(
        conn,
        grw_input,
        cfg=cfg,
        publisher_source=bundle.publisher_source,
        source_decl=src_decl,
        filename="grw21.xlsx",
        sha256=src_decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    assert res.action == "inserted"

    out_dir = tmp_path / "release_out"
    rel = release(
        conn,
        load_instance(bundle.instance_dir),
        out_dir=out_dir,
        released_by="Test",
        released_at=datetime(2026, 12, 29, 12, 0, tzinfo=UTC),
        catalogue_dir=bundle.catalogue_dir,
    )
    assert rel.out_dir is not None
    grw_json = (
        rel.out_dir
        / "api"
        / "v1"
        / "elections"
        / cfg.area.ars
        / "elections"
        / f"{bundle.council.slug}.json"
    )
    payload = json.loads(grw_json.read_text(encoding="utf-8"))
    assert payload["sources"][0]["channel"] == "mirror"
    assert payload["sources"][0]["note"] == {"de": note_de, "en": note_en}
