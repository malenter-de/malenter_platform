"""Unit tests for mirrored source notes, intra-municipality postal overflow, and second_source."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen._anomaly_texts import (
    REASON_INTRA_MUNICIPALITY_POSTAL_OVERFLOW,
    REASON_PREV_SINGLE_CANDIDATES_SUM_ONLY,
    REASON_PREV_VOTER_GROUPS_SUM_ONLY,
    printed_sum_reason_for_missing_option,
)
from wahlen.answers import get_election, get_history, prepare_wahlen_data
from wahlen.checks import CheckFailureError, run_election_checks
from wahlen.instance import _parse_sources_toml as parse_sources_toml
from wahlen.math_rules import (
    READER_NOTE_COLLECTS_OTHER_POSTAL,
    READER_NOTE_INTRA_MUNICIPALITY_POSTAL_OVERFLOW,
    REASON_OTHER_MUNICIPALITY_POSTAL,
)
from wahlen.model import (
    BilingualText,
    ElectionNote,
    NoteRow,
    OptionRow,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import is_printed_sum_group_label, load_party_registry
from wahlen.places import parse_places_config

pytestmark = pytest.mark.unit

REG = load_party_registry()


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


def _bb_unit(
    ars: str,
    number: str,
    *,
    postal_mode: Any,
    entitled: int,
    with_card: int,
    voters: int,
    voters_postal: int,
    votes: tuple[tuple[int, int], ...],
    source_ref: str,
) -> UnitRow:
    valid = sum(v for _, v in votes)
    return UnitRow(
        area_key=ars,
        number=number,
        printed_name=f"Saal {number}",
        kind="ballot_box",
        postal_mode=postal_mode,
        source_ref=source_ref,
        contests=(
            UnitContestRow(
                contest_kind="second_vote",
                contest_position=1,
                turnout=TurnoutRow(
                    entitled=entitled,
                    entitled_without_card=entitled - with_card,
                    entitled_with_card=with_card,
                    entitled_added=0,
                    voters=voters,
                    voters_without_card=voters - voters_postal,
                    voters_ballot_box_with_card=0,
                    voters_postal=voters_postal,
                    invalid=voters - valid,
                    valid=valid,
                ),
                votes=tuple(VoteRow(pos, v) for pos, v in votes),
            ),
        ),
    )


def test_source_note_parsed_and_emitted_in_contract_valid_answer(
    tmp_path: Path,
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    h = helpers
    note = BilingualText(
        de="Aus einer bei GERDA aufbewahrten Kopie gelesen; stimmt mit dem Bericht überein.",
        en="Read from a kept copy at GERDA; agrees with the printed report.",
    )
    src_toml = tmp_path / "sources.toml"
    src_toml.write_text(
        f"""
[[election]]
slug = "landtagswahl-2000"
kind = "state"
date = 2000-02-27
round = 1
title = {{ de = "Landtagswahl 2000", en = "State election 2000" }}

[[election.source]]
id = "gerda-ltw-2000"
format = "state_workbook"
file = "landtag/ltw_2000.xls"
publisher = "Statistisches Landesamt"
title = "Landtagswahl 2000 (aufbewahrte Kopie)"
official_url = "https://github.com/example/repo/blob/deadbeef/ltw_2000.xls"
sha256 = "{"a" * 64}"
retrieved_on = 2026-12-29
channel = "mirror"
role = "primary"
note = {{ de = "{note.de}", en = "{note.en}" }}
""",
        encoding="utf-8",
    )
    decls = parse_sources_toml(src_toml)
    src_meta = decls[0].sources[0].meta
    assert isinstance(src_meta, SourceMeta)
    assert src_meta.channel == "mirror"
    assert src_meta.note == ElectionNote(de=note.de, en=note.en, kind="provenance")

    pl = _places(("a", ["1"]))
    el = replace(
        h.make_election(
            "landtagswahl-2000",
            kind="state",
            election_date=date(2000, 2, 27),
            units=(h.make_unit("1", postal_mode="included"),),
        ),
        sources=(src_meta,),
    )
    data = prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=(el,),
        places_config=pl,
        party_registry=REG,
    )
    det = get_election(data, h.invented_ars, "landtagswahl-2000")
    wahlen_validator.validate("getElection", "/test/getElection", det)
    assert det["sources"][0]["channel"] == "mirror"
    assert det["sources"][0]["note"] == note.to_dict()


def test_intra_municipality_postal_overflow_keeps_municipality_all_and_withholds_only_place(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    """When one district has B2b > A2 but municipality sum(B2b) <= sum(A2), municipality stays 'all'."""
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]))
    e_prev = h.make_election(
        "landtagswahl-2009",
        kind="state",
        election_date=date(2009, 9, 27),
        units=(
            _bb_unit(
                h.invented_ars,
                "1",
                postal_mode="included",
                entitled=300,
                with_card=30,
                voters=200,
                voters_postal=25,
                votes=((1, 110), (2, 88)),
                source_ref="p09:r2",
            ),
            _bb_unit(
                h.invented_ars,
                "2",
                postal_mode="included",
                entitled=400,
                with_card=40,
                voters=260,
                voters_postal=35,
                votes=((1, 140), (2, 118)),
                source_ref="p09:r3",
            ),
        ),
    )
    # District 1: A2=27, B2b=28 (+1 over own cards); District 2: A2=31, B2b=29.
    # Municipality total: sum(A2)=58 >= sum(B2b)=57, sum(B)=453 <= sum(A)=686.
    e_curr = h.make_election(
        "landtagswahl-2012",
        kind="state",
        election_date=date(2012, 5, 6),
        units=(
            _bb_unit(
                h.invented_ars,
                "1",
                postal_mode=None,
                entitled=362,
                with_card=27,
                voters=234,
                voters_postal=28,
                votes=((1, 120), (2, 110)),
                source_ref="p12:r2",
            ),
            _bb_unit(
                h.invented_ars,
                "2",
                postal_mode="included",
                entitled=324,
                with_card=31,
                voters=219,
                voters_postal=29,
                votes=((1, 100), (2, 115)),
                source_ref="p12:r3",
            ),
        ),
        notes=(
            NoteRow(
                code="collects_other_postal_votes",
                message="District 1 has voters_postal=28 > cards=27",
                source_ref="p12:r2",
            ),
        ),
    )
    data = prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=(e_prev, e_curr),
        places_config=pl,
        party_registry=REG,
    )
    det = get_election(data, h.invented_ars, "landtagswahl-2012")
    hist = get_history(data, h.invented_ars, "state")
    wahlen_validator.validate("getElection", "/test/getElection", det)
    wahlen_validator.validate("getHistory", "/test/getHistory", hist)

    # Municipality stays basis="all" with turnout, shares, and comparison vs 2009.
    res = det["result"][0]
    assert res["turnout"]["basis"] == "all"
    assert res["turnout"]["turnout_percent"] == 66.0
    assert all(o["share_percent"] is not None for o in res["options"])
    assert res["options"][0]["comparison"]["with"] == "landtagswahl-2009"

    # True intra-municipality reader note (never falsely claiming other municipalities).
    assert READER_NOTE_INTRA_MUNICIPALITY_POSTAL_OVERFLOW.to_dict() in det["notes"]
    assert READER_NOTE_COLLECTS_OTHER_POSTAL.to_dict() not in det["notes"]

    # Place A (district 1) keeps basis="all" with shares, card share (27/362=7.5%) and
    # comparison live, withholding turnout alone with turnout_reason.
    # Place B stays basis="all" with turnout, card share, shares, and comparison.
    pa = next(p for p in det["places"] if p["slug"] == "a")
    pb = next(p for p in det["places"] if p["slug"] == "b")
    assert pa["basis"] == "all"
    assert pa["contests"][0]["turnout"]["turnout_percent"] is None
    assert pa["contests"][0]["turnout"]["with_card_percent"] == 7.5
    assert (
        pa["contests"][0]["turnout"]["turnout_reason"]
        == REASON_INTRA_MUNICIPALITY_POSTAL_OVERFLOW.to_dict()
    )
    assert all(o["share_percent"] is not None for o in pa["contests"][0]["options"])
    assert pa["contests"][0]["options"][0]["comparison"]["with"] == "landtagswahl-2009"
    assert pb["basis"] == "all"
    assert pb["contests"][0]["turnout"]["turnout_percent"] == 67.6
    assert pb["contests"][0]["turnout"]["with_card_percent"] == 9.6
    assert "turnout_reason" not in pb["contests"][0]["turnout"]
    assert pb["contests"][0]["options"][0]["comparison"]["with"] == "landtagswahl-2009"

    # Finding 5: units[] matches places[] — district 1 withholds turnout with reason while
    # keeping with_card_percent and option shares live; district 2 keeps turnout live.
    u1 = next(u for u in det["units"] if u["number"] == "1")
    u2 = next(u for u in det["units"] if u["number"] == "2")
    assert u1["basis"] == "all"
    assert u1["contests"][0]["turnout"]["turnout_percent"] is None
    assert u1["contests"][0]["turnout"]["with_card_percent"] == 7.5
    assert (
        u1["contests"][0]["turnout"]["turnout_reason"]
        == REASON_INTRA_MUNICIPALITY_POSTAL_OVERFLOW.to_dict()
    )
    assert all(o["share_percent"] is not None for o in u1["contests"][0]["options"])
    assert u2["basis"] == "all"
    assert u2["contests"][0]["turnout"]["turnout_percent"] == 67.6
    assert u2["contests"][0]["turnout"]["with_card_percent"] == 9.6
    assert "turnout_reason" not in u2["contests"][0]["turnout"]

    # Contrast: when municipality sum(B2b) > sum(A2), municipality STILL withholds rates!
    e_cross = h.make_election(
        "landtagswahl-2012",
        kind="state",
        election_date=date(2012, 5, 6),
        units=(
            _bb_unit(
                h.invented_ars,
                "1",
                postal_mode=None,
                entitled=362,
                with_card=27,
                voters=234,
                voters_postal=60,
                votes=((1, 120), (2, 110)),
                source_ref="p12:r2",
            ),
            _bb_unit(
                h.invented_ars,
                "2",
                postal_mode="included",
                entitled=324,
                with_card=31,
                voters=219,
                voters_postal=29,
                votes=((1, 100), (2, 115)),
                source_ref="p12:r3",
            ),
        ),
        notes=(
            NoteRow(
                code="collects_other_postal_votes",
                message="District 1 has voters_postal=60 > cards=27",
                source_ref="p12:r2",
            ),
        ),
    )
    d_cross = prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=(e_prev, e_cross),
        places_config=pl,
        party_registry=REG,
    )
    det_cross = get_election(d_cross, h.invented_ars, "landtagswahl-2012")
    assert det_cross["result"][0]["turnout"]["basis"] == "unknown"
    assert det_cross["result"][0]["turnout"]["turnout_percent"] is None
    assert READER_NOTE_COLLECTS_OTHER_POSTAL.to_dict() in det_cross["notes"]
    assert det_cross["places"][0]["basis"] == "unknown"
    assert (
        det_cross["places"][0]["contests"][0]["options"][0]["comparison"]["reason"]
        == REASON_OTHER_MUNICIPALITY_POSTAL.to_dict()
    )


def test_second_source_compares_included_primary_against_pcwahl_ballot_box_and_parts(
    helpers: Any,
) -> None:
    """Included primary compares unit-by-unit vs PC-Wahl ballot_box and at total vs parts."""
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]))
    p_u1 = _bb_unit(
        h.invented_ars,
        "1",
        postal_mode=None,
        entitled=362,
        with_card=27,
        voters=234,
        voters_postal=28,
        votes=((1, 120), (2, 110)),
        source_ref="p:r2",
    )
    p_u2 = _bb_unit(
        h.invented_ars,
        "2",
        postal_mode="included",
        entitled=324,
        with_card=31,
        voters=219,
        voters_postal=29,
        votes=((1, 100), (2, 115)),
        source_ref="p:r3",
    )
    s_u1 = h.make_unit(
        "1",
        postal_mode=None,
        entitled=362,
        with_card=None,
        voters=234,
        invalid=None,
        valid=None,
        votes=((1, 120), (2, 110)),
        source_ref="s:r2",
    )
    s_u2 = h.make_unit(
        "2",
        postal_mode=None,
        entitled=324,
        with_card=None,
        voters=219,
        invalid=None,
        valid=None,
        votes=((1, 100), (2, 115)),
        source_ref="s:r3",
    )
    sec_match = replace(
        h.make_election(
            "landtagswahl-2012",
            kind="state",
            election_date=date(2012, 5, 6),
            units=(s_u1, s_u2),
        ),
        sources=(h.make_source("kp-2012", role="second_source"),),
    )
    prim = h.make_election(
        "landtagswahl-2012",
        kind="state",
        election_date=date(2012, 5, 6),
        units=(p_u1, p_u2),
        notes=(NoteRow("collects_other_postal_votes", "28 > 27", "p:r2"),),
        second_sources=(sec_match,),
    )
    checks = run_election_checks(prim, places_config=pl, party_registry=REG)
    sec_c = next(c for c in checks if c.name == "second_source")
    assert sec_c.passed is True

    # A 1-vote difference in district 1 MUST fail second_source red!
    s_u1_bad = h.make_unit(
        "1",
        postal_mode=None,
        entitled=362,
        with_card=None,
        voters=234,
        invalid=None,
        valid=None,
        votes=((1, 121), (2, 109)),
        source_ref="s:r2",
    )
    sec_bad = replace(
        h.make_election(
            "landtagswahl-2012",
            kind="state",
            election_date=date(2012, 5, 6),
            units=(s_u1_bad, s_u2),
        ),
        sources=(h.make_source("kp-2012", role="second_source"),),
    )
    prim_bad = h.make_election(
        "landtagswahl-2012",
        kind="state",
        election_date=date(2012, 5, 6),
        units=(p_u1, p_u2),
        notes=(NoteRow("collects_other_postal_votes", "28 > 27", "p:r2"),),
        second_sources=(sec_bad,),
    )
    with pytest.raises(CheckFailureError, match="second_source"):
        run_election_checks(prim_bad, places_config=pl, party_registry=REG)

    # Municipality-part second source (2013 form): compares at municipality total (partial).
    s_part = h.make_unit(
        "",
        kind="municipality_part",
        postal_mode=None,
        entitled=686,
        with_card=None,
        voters=453,
        invalid=None,
        valid=None,
        votes=((1, 220), (2, 225)),
        source_ref="s:part1",
    )
    sec_part = replace(
        h.make_election(
            "kreiswahl-2013",
            kind="district_council",
            election_date=date(2013, 5, 26),
            units=(s_part,),
        ),
        sources=(h.make_source("koh-2013", role="second_source"),),
    )
    prim_part = h.make_election(
        "kreiswahl-2013",
        kind="district_council",
        election_date=date(2013, 5, 26),
        units=(
            _bb_unit(
                h.invented_ars,
                "1",
                postal_mode="included",
                entitled=362,
                with_card=30,
                voters=234,
                voters_postal=28,
                votes=((1, 120), (2, 110)),
                source_ref="p:r2",
            ),
            p_u2,
        ),
        second_sources=(sec_part,),
    )
    checks_part = run_election_checks(prim_part, places_config=pl, party_registry=REG)
    sec_p = next(c for c in checks_part if c.name == "second_source")
    assert sec_p.passed is True
    assert sec_p.status == "partial"


@pytest.mark.parametrize(
    ("label", "expected_reason", "party_kind", "option_kind"),
    [
        ("Wählergruppen", REASON_PREV_VOTER_GROUPS_SUM_ONLY, "voter_group", "list"),
        ("WAELERGRUPPEN", REASON_PREV_VOTER_GROUPS_SUM_ONLY, "voter_group", "list"),
        ("WAEHLER-GRUPPEN", REASON_PREV_VOTER_GROUPS_SUM_ONLY, "voter_group", "list"),
        ("Einzelbewerber", REASON_PREV_SINGLE_CANDIDATES_SUM_ONLY, None, "candidate"),
        ("Einzelbewerber/-in", REASON_PREV_SINGLE_CANDIDATES_SUM_ONLY, None, "candidate"),
        ("Einzelbewerber/-innen", REASON_PREV_SINGLE_CANDIDATES_SUM_ONLY, None, "candidate"),
        ("Einzelbewerber/in", REASON_PREV_SINGLE_CANDIDATES_SUM_ONLY, None, "candidate"),
        ("Einzelbewerber:in", REASON_PREV_SINGLE_CANDIDATES_SUM_ONLY, None, "candidate"),
        ("Einzelbewerber:innen", REASON_PREV_SINGLE_CANDIDATES_SUM_ONLY, None, "candidate"),
        ("Andere", None, "party", "list"),
    ],
)
def test_residual_sum_group_spellings_agreed_across_parties_and_anomaly_texts(
    label: str,
    expected_reason: BilingualText | None,
    party_kind: Any,
    option_kind: Any,
) -> None:
    """Finding 5: every residual sum spelling is recognised by parties, registry, and anomaly texts."""
    assert is_printed_sum_group_label(label) is True
    assert REG.lookup(OptionRow(1, "list", label, label, label)) is None
    got = printed_sum_reason_for_missing_option(
        (label,),
        party_kind=party_kind,
        option_kind=option_kind,
    )
    if expected_reason is None:
        assert got is not None
    else:
        assert got == expected_reason
    if label == "WAEHLER-GRUPPEN":
        assert label in REG.unaligned_labels
