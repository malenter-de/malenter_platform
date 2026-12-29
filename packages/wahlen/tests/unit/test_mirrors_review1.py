"""Regression tests for round-1 review findings of ``wa-history-mirrors``."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen.answers import get_election, get_history, get_place, prepare_wahlen_data
from wahlen.math_rules import REASON_NOT_ON_BALLOT
from wahlen.model import (
    ContestRow,
    ElectionInput,
    NoteRow,
    OptionRow,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import PartyIdentity, PartyRegistry, load_party_registry
from wahlen.places import parse_places_config

pytestmark = pytest.mark.unit

BASE_REG = load_party_registry()


def _registry_with_local_vg() -> PartyRegistry:
    vg = PartyIdentity(
        key="fwg-muster",
        short_name="FWG",
        name="Freie Wählergemeinschaft Muster",
        kind="voter_group",
        aliases=("FWG Muster", "FWG"),
    )
    parties_by_key = {**BASE_REG.parties_by_key, vg.key: vg}
    alias_to_key = {
        **BASE_REG.alias_to_key,
        "FWG Muster": vg.key,
        "FWG": vg.key,
    }
    return PartyRegistry(
        parties_by_key=parties_by_key,
        alias_to_key=alias_to_key,
        unaligned_labels=BASE_REG.unaligned_labels,
        alliances_by_key=BASE_REG.alliances_by_key,
        member_to_alliance=BASE_REG.member_to_alliance,
        alias_rules_by_label=BASE_REG.alias_rules_by_label,
    )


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


def _make_single_election(
    helpers: Any,
    slug: str,
    election_date: date,
    options: tuple[OptionRow, ...],
    unit_votes: tuple[tuple[str, tuple[tuple[int, int], ...]], ...],
) -> ElectionInput:
    contest = ContestRow(kind="single", position=1, options=options)
    units: list[UnitRow] = []
    for num, votes in unit_votes:
        valid = sum(v for _, v in votes)
        units.append(
            UnitRow(
                area_key=helpers.invented_ars,
                number=num,
                printed_name=f"Saal {num}",
                kind="ballot_box",
                postal_mode="included",
                source_ref=f"{slug}:u{num}",
                contests=(
                    UnitContestRow(
                        contest_kind="single",
                        contest_position=1,
                        turnout=TurnoutRow(
                            entitled=valid + 100,
                            entitled_without_card=valid + 80,
                            entitled_with_card=20,
                            entitled_added=0,
                            voters=valid + 5,
                            voters_without_card=valid - 10,
                            voters_ballot_box_with_card=0,
                            voters_postal=15,
                            invalid=5,
                            valid=valid,
                        ),
                        votes=tuple(VoteRow(pos, v) for pos, v in votes),
                    ),
                ),
            )
        )
    return ElectionInput(
        slug=slug,
        kind="district_council",
        election_date=election_date,
        round=1,
        title=helpers.make_election(slug).title,
        result_status="final",
        sources=(helpers.make_source(f"src-{slug}"),),
        contests=(contest,),
        units=tuple(units),
        printed_totals=(),
        notes=(),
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


def test_voter_group_not_said_to_not_have_stood_when_prev_prints_waehlergruppen_sum(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    """Finding 1: when prev file prints 'Wählergruppen' with votes, a voter_group never says 'did not stand'."""
    reg = _registry_with_local_vg()
    pl = _places(("a", ["1"]), ("b", ["2"]))
    e_prev = _make_single_election(
        helpers,
        "kreiswahl-2008",
        date(2008, 5, 25),
        (
            OptionRow(1, "list", "CDU", "CDU", "D1"),
            OptionRow(2, "list", "SPD", "SPD", "D2"),
            OptionRow(3, "group", "Wählergruppen", "Wählergruppen", "D3"),
        ),
        (
            ("1", ((1, 120), (2, 80), (3, 40))),
            ("2", ((1, 110), (2, 90), (3, 30))),
        ),
    )
    e_curr = _make_single_election(
        helpers,
        "kreiswahl-2013",
        date(2013, 5, 26),
        (
            OptionRow(1, "list", "CDU", "CDU", "D1"),
            OptionRow(2, "list", "SPD", "SPD", "D2"),
            OptionRow(3, "list", "FWG Muster", "FWG Muster", "D3"),
            OptionRow(4, "list", "DIE LINKE", "DIE LINKE", "D4"),
        ),
        (
            ("1", ((1, 100), (2, 70), (3, 50), (4, 15))),
            ("2", ((1, 95), (2, 75), (3, 45), (4, 10))),
        ),
    )
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(e_prev, e_curr),
        places_config=pl,
        party_registry=reg,
    )
    det = get_election(data, helpers.invented_ars, "kreiswahl-2013")
    hist = get_history(data, helpers.invented_ars, "district_council")
    place_a = get_place(data, helpers.invented_ars, "a")
    wahlen_validator.validate("getElection", "/test/getElection", det)
    wahlen_validator.validate("getHistory", "/test/getHistory", hist)
    wahlen_validator.validate("getPlace", "/test/getPlace", place_a)

    # Municipality result: FWG gets printed-sum reason; DIE LINKE keeps did-not-stand.
    muni_opts = {o["party_key"]: o for o in det["result"][0]["options"]}
    fwg_reason = muni_opts["fwg-muster"]["comparison"]["reason"]
    assert fwg_reason is not None
    assert fwg_reason != REASON_NOT_ON_BALLOT.to_dict()
    assert "Wählergruppen" in fwg_reason["de"] and "Summe" in fwg_reason["de"]
    assert "voter groups" in fwg_reason["en"].lower()
    assert muni_opts["die-linke"]["comparison"]["reason"] == REASON_NOT_ON_BALLOT.to_dict()

    # Every place in getElection: same truthful distinction.
    for place_entry in det["places"]:
        p_opts = {o["party_key"]: o for o in place_entry["contests"][0]["options"]}
        assert p_opts["fwg-muster"]["comparison"]["reason"] == fwg_reason
        assert p_opts["die-linke"]["comparison"]["reason"] == REASON_NOT_ON_BALLOT.to_dict()

    # History series and place series: FWG never claims "did not stand".
    hist_fwg = next(s for s in hist["series"] if s["party"]["key"] == "fwg-muster")
    assert hist_fwg["points"][0]["comparison"]["reason"] == fwg_reason
    hist_linke = next(s for s in hist["series"] if s["party"]["key"] == "die-linke")
    assert hist_linke["points"][0]["comparison"]["reason"] == REASON_NOT_ON_BALLOT.to_dict()

    place_fwg = next(s for s in place_a["kinds"][0]["series"] if s["party"]["key"] == "fwg-muster")
    assert place_fwg["points"][0]["comparison"]["reason"] == fwg_reason
    place_linke = next(s for s in place_a["kinds"][0]["series"] if s["party"]["key"] == "die-linke")
    assert place_linke["points"][0]["comparison"]["reason"] == REASON_NOT_ON_BALLOT.to_dict()


def test_andere_and_zero_group_rules_for_missing_previous_options(
    helpers: Any,
) -> None:
    """Finding 1: 'Andere' with votes covers parties too; a zero-vote group does not mask absence."""
    reg = _registry_with_local_vg()
    pl = _places(("a", ["1"]))

    # Case A: prev prints 'Andere' with votes -> missing party DIE LINKE must not say "did not stand".
    e_andere = _make_single_election(
        helpers,
        "kreiswahl-2003",
        date(2003, 3, 2),
        (
            OptionRow(1, "list", "CDU", "CDU", "D1"),
            OptionRow(2, "list", "SPD", "SPD", "D2"),
            OptionRow(3, "group", "Andere", "Andere", "D3"),
        ),
        (("1", ((1, 150), (2, 100), (3, 25))),),
    )
    e_next = _make_single_election(
        helpers,
        "kreiswahl-2008",
        date(2008, 5, 25),
        (
            OptionRow(1, "list", "CDU", "CDU", "D1"),
            OptionRow(2, "list", "SPD", "SPD", "D2"),
            OptionRow(3, "list", "DIE LINKE", "DIE LINKE", "D3"),
            OptionRow(4, "list", "FWG Muster", "FWG Muster", "D4"),
        ),
        (("1", ((1, 130), (2, 90), (3, 20), (4, 30))),),
    )
    d_and = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(e_andere, e_next),
        places_config=pl,
        party_registry=reg,
    )
    det_and = get_election(d_and, helpers.invented_ars, "kreiswahl-2008")
    hist_and = get_history(d_and, helpers.invented_ars, "district_council")
    for pk in ("die-linke", "fwg-muster"):
        opt = next(o for o in det_and["result"][0]["options"] if o["party_key"] == pk)
        assert opt["comparison"]["reason"] != REASON_NOT_ON_BALLOT.to_dict()
        assert "Summe" in opt["comparison"]["reason"]["de"]
        s_pt = next(s for s in hist_and["series"] if s["party"]["key"] == pk)["points"][0]
        assert s_pt["comparison"]["reason"] == opt["comparison"]["reason"]

    # Case B: prev prints 'Wählergruppen' with 0 votes -> does NOT mask absence.
    e_zero = _make_single_election(
        helpers,
        "kreiswahl-2003",
        date(2003, 3, 2),
        (
            OptionRow(1, "list", "CDU", "CDU", "D1"),
            OptionRow(2, "list", "SPD", "SPD", "D2"),
            OptionRow(3, "group", "Wählergruppen", "Wählergruppen", "D3"),
        ),
        (("1", ((1, 150), (2, 100), (3, 0))),),
    )
    d_zero = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(e_zero, e_next),
        places_config=pl,
        party_registry=reg,
    )
    det_zero = get_election(d_zero, helpers.invented_ars, "kreiswahl-2008")
    fwg_zero = next(o for o in det_zero["result"][0]["options"] if o["party_key"] == "fwg-muster")
    assert fwg_zero["comparison"]["reason"] == REASON_NOT_ON_BALLOT.to_dict()


def test_intra_municipality_postal_overflow_in_prev_election_names_previous_election(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    """Finding 3: when overflow was in the previous election, the next election's reason speaks of the previous election."""
    pl = _places(("a", ["1"]), ("b", ["2"]))
    e_2009 = helpers.make_election(
        "landtagswahl-2009",
        kind="state",
        election_date=date(2009, 9, 27),
        units=(
            _bb_unit(
                helpers.invented_ars,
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
                helpers.invented_ars,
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
    e_2012 = helpers.make_election(
        "landtagswahl-2012",
        kind="state",
        election_date=date(2012, 5, 6),
        units=(
            _bb_unit(
                helpers.invented_ars,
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
                helpers.invented_ars,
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
    # 2017: separate postal district; place A has ballot-box shares published!
    e_2017 = helpers.make_election(
        "landtagswahl-2017",
        kind="state",
        election_date=date(2017, 5, 7),
        units=(
            helpers.make_unit(
                "1",
                postal_mode="separate",
                entitled=350,
                with_card=30,
                voters=180,
                invalid=2,
                valid=178,
                votes=((1, 90), (2, 88)),
                source_ref="p17:r2",
            ),
            helpers.make_unit(
                "2",
                postal_mode="separate",
                entitled=340,
                with_card=30,
                voters=190,
                invalid=2,
                valid=188,
                votes=((1, 100), (2, 88)),
                source_ref="p17:r3",
            ),
            helpers.make_unit(
                "900",
                kind="postal",
                postal_mode="postal",
                entitled=0,
                with_card=0,
                voters=55,
                invalid=1,
                valid=54,
                votes=((1, 30), (2, 24)),
                source_ref="p17:r4",
            ),
        ),
    )
    # Following election on basis="all": place A's share comparison against 2012 comes alive,
    # while its turnout series breaks with the reason for 2012's withheld turnout.
    e_2016_all = helpers.make_election(
        "landtagswahl-2016",
        kind="state",
        election_date=date(2016, 5, 8),
        units=(
            _bb_unit(
                helpers.invented_ars,
                "1",
                postal_mode="included",
                entitled=360,
                with_card=30,
                voters=240,
                voters_postal=25,
                votes=((1, 130), (2, 108)),
                source_ref="p16:r2",
            ),
            _bb_unit(
                helpers.invented_ars,
                "2",
                postal_mode="included",
                entitled=330,
                with_card=30,
                voters=220,
                voters_postal=25,
                votes=((1, 110), (2, 108)),
                source_ref="p16:r3",
            ),
        ),
    )
    data_all = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(e_2009, e_2012, e_2016_all),
        places_config=pl,
        party_registry=BASE_REG,
    )
    det_16 = get_election(data_all, helpers.invented_ars, "landtagswahl-2016")
    place_a_all = get_place(data_all, helpers.invented_ars, "a")
    wahlen_validator.validate("getElection", "/test/getElection", det_16)
    wahlen_validator.validate("getPlace", "/test/getPlace", place_a_all)

    pa_16 = next(p for p in det_16["places"] if p["slug"] == "a")
    assert pa_16["basis"] == "all"
    assert pa_16["contests"][0]["options"][0]["comparison"]["with"] == "landtagswahl-2012"
    cdu_pts_all = next(
        s["points"] for s in place_a_all["kinds"][0]["series"] if s["party"]["key"] == "cdu"
    )
    assert next(pt for pt in cdu_pts_all if pt["election"] == "landtagswahl-2012")["joined"] is True
    assert next(pt for pt in cdu_pts_all if pt["election"] == "landtagswahl-2016")["joined"] is True
    turnout_pts = place_a_all["kinds"][0]["turnout"]["points"]
    t_12 = next(pt for pt in turnout_pts if pt["election"] == "landtagswahl-2012")
    t_16 = next(pt for pt in turnout_pts if pt["election"] == "landtagswahl-2016")
    assert t_12["turnout"]["turnout_percent"] is None
    assert t_12["joined"] is False
    assert t_12["break_reason"] is not None
    assert "Briefwahlstimmen" in t_12["break_reason"]["de"]
    assert t_16["joined"] is False
    assert t_16["break_reason"] is not None
    assert "vorherigen Wahl" in t_16["break_reason"]["de"]

    # Following election on basis="ballot_box" (2017): place A gets different-basis reason,
    # never claiming 2017 shares are not calculated.
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(e_2009, e_2012, e_2017),
        places_config=pl,
        party_registry=BASE_REG,
    )
    det_17 = get_election(data, helpers.invented_ars, "landtagswahl-2017")
    place_a = get_place(data, helpers.invented_ars, "a")
    wahlen_validator.validate("getElection", "/test/getElection", det_17)
    wahlen_validator.validate("getPlace", "/test/getPlace", place_a)

    pa_17 = next(p for p in det_17["places"] if p["slug"] == "a")
    assert pa_17["basis"] == "ballot_box"
    cdu_17 = pa_17["contests"][0]["options"][0]
    assert cdu_17["share_percent"] is not None
    reason_17 = cdu_17["comparison"]["reason"]
    assert reason_17 is not None
    assert "werden für diesen Ort nicht berechnet" not in reason_17["de"]
    assert "are not calculated for this place" not in reason_17["en"]
    assert "Zählgrundlage" in reason_17["de"]
    assert "counting basis" in reason_17["en"].lower()

    # Same on /ort/a/ series point for 2017.
    cdu_series_pts = next(
        s["points"] for s in place_a["kinds"][0]["series"] if s["party"]["key"] == "cdu"
    )
    pt_17 = next(pt for pt in cdu_series_pts if pt["election"] == "landtagswahl-2017")
    assert pt_17["break_reason"] == reason_17
    assert pt_17["comparison"]["reason"] == reason_17


def test_malente_1994_1998_2003_gerda_sources_are_marked_transcribed_from_printed_reports(
    helpers: Any,
) -> None:
    """Finding 2: sh_1994/1998/2003 are 2024 transcriptions of printed reports, never office files."""
    from wahlen.instance import _parse_sources_toml as parse_sources_toml

    decls = parse_sources_toml(helpers.repo_root / "instances/malente/elections/sources.toml")
    by_id = {src.meta.id: src.meta for decl in decls for src in decl.sources}
    for sid in ("gerda-kw-1994", "gerda-kw-1998", "gerda-kw-2003"):
        meta = by_id[sid]
        assert meta.channel == "transcribed", sid
        assert meta.note is not None, sid
        assert "B VII 3/5" in meta.note.de, sid
        assert "B VII 3/5" in meta.note.en, sid
        assert "Datei des Statistischen Landesamtes" not in meta.note.de, sid
        assert "copy of the statistical office's file" not in meta.note.en.lower(), sid
