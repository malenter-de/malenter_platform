"""Unit tests reproducing and guarding review_2 findings for ``wahlen``."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import AreaConfig
from wahlen.answers import get_council, get_election, get_history, get_place, prepare_wahlen_data
from wahlen.checks import AcceptedCheck
from wahlen.council import CouncilChange, CouncilConfig, parse_council_config
from wahlen.model import BilingualText, ContestRow, SeatGroupRow, SeatsRow
from wahlen.parties import load_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig
from wahlen.records import RecordValidationError
from wahlen.references import (
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
    load_reference_registry,
)

pytestmark = pytest.mark.unit


def _one_place_cfg() -> PlacesConfig:
    return PlacesConfig(
        places=(
            PlaceDef(
                slug="mitte",
                name="Mitte",
                periods=(
                    PlacePeriod(
                        from_date=date(2015, 1, 1),
                        to_date=None,
                        numbers=("001",),
                        evidence=BilingualText(de="Bezirk 001.", en="District 001."),
                        comparable_with_next=True,
                        break_reason=None,
                    ),
                ),
            ),
        ),
        unresolved=(),
    )


@pytest.mark.parametrize(
    ("sum_label", "raw_kind"),
    [
        ("Einzelbewerber", "candidate"),
        ("Wählergruppen", "list"),
    ],
)
def test_printed_sum_group_never_leads_history_or_place_findings(
    helpers: Any,
    sum_label: str,
    raw_kind: Any,
) -> None:
    """Review 2 Finding 1A: printed residual sums never enter history or place series findings."""
    reg = load_party_registry()
    opts = (
        helpers.make_option(1, sum_label, printed_short=sum_label, kind=raw_kind),
        helpers.make_option(2, "CDU"),
        helpers.make_option(3, "SPD"),
    )
    e1 = helpers.make_election(
        "gemeindewahl-2018",
        kind="municipal_council",
        election_date=date(2018, 5, 6),
        contests=(ContestRow(kind="single", position=1, options=opts),),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="single",
                postal_mode="included",
                entitled=2000,
                voters=1000,
                invalid=0,
                valid=1000,
                votes=((1, 500), (2, 300), (3, 200)),
            ),
        ),
    )
    e2 = helpers.make_election(
        "gemeindewahl-2023",
        kind="municipal_council",
        election_date=date(2023, 5, 14),
        contests=(ContestRow(kind="single", position=1, options=opts),),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="single",
                postal_mode="included",
                entitled=2000,
                voters=1000,
                invalid=0,
                valid=1000,
                votes=((1, 500), (2, 300), (3, 200)),
            ),
        ),
    )
    ars = "039990009040"
    data = prepare_wahlen_data(
        area=AreaConfig(ars=ars, name="Summendorf", level="municipality"),
        elections=(e1, e2),
        party_registry=reg,
        places_config=_one_place_cfg(),
        release=helpers.test_release,
    )

    detail = get_election(data, ars, "gemeindewahl-2023")
    assert [o["party_key"] for o in detail["result"][0]["findings"]["most_votes"]] == ["cdu"]
    sum_opt = next(o for o in detail["result"][0]["options"] if o["printed_name"] == sum_label)
    assert sum_opt["kind"] == "group"

    hist = get_history(data, ars, "municipal_council")
    hf = hist["findings"][0]
    assert [
        ((None if x["party"] is None else x["party"]["key"]), x["count"]) for x in hf["led"]
    ] == [("cdu", 2)]
    assert [None if x["party"] is None else x["party"]["key"] for x in hf["first"]["top_two"]] == [
        "cdu",
        "spd",
    ]
    assert [None if x["party"] is None else x["party"]["key"] for x in hf["last"]["top_two"]] == [
        "cdu",
        "spd",
    ]

    pl = get_place(data, ars, "mitte")
    pf = next(k for k in pl["kinds"] if k["kind"] == "municipal_council")["findings"][0]
    assert [
        ((None if x["party"] is None else x["party"]["key"]), x["count"]) for x in pf["led"]
    ] == [("cdu", 2)]
    assert [None if x["party"] is None else x["party"]["key"] for x in pf["first"]["top_two"]] == [
        "cdu",
        "spd",
    ]
    assert [None if x["party"] is None else x["party"]["key"] for x in pf["last"]["top_two"]] == [
        "cdu",
        "spd",
    ]


@pytest.mark.parametrize(
    ("group_label", "raw_kind"),
    [
        ("Übrige", "group"),
        ("Einzelbewerber", "candidate"),
    ],
)
def test_reference_group_option_never_leads_or_enters_top_two(
    helpers: Any,
    group_label: str,
    raw_kind: Any,
) -> None:
    """Review 2 Finding 1B: reference group/residual options never lead or enter top_two."""
    reg = load_party_registry()
    ref_area = load_reference_registry().country
    muni_opts = (helpers.make_option(1, "CDU"), helpers.make_option(2, "SPD"))

    def _ref_total(el_date: date, filename: str) -> ReferenceTotalInput:
        ref_opts = (
            ReferenceOptionInput(1, group_label, group_label, raw_kind, 120),
            ReferenceOptionInput(2, "CDU", "CDU", "list", 100),
            ReferenceOptionInput(3, "SPD", "SPD", "list", 80),
        )
        basis_in = ReferenceBasisInput(
            basis="all",
            districts=2,
            entitled=600,
            entitled_with_card=0,
            voters=300,
            voters_with_card=0,
            invalid=0,
            valid=300,
            options=ref_opts,
        )
        return ReferenceTotalInput(
            area=ref_area,
            election_kind="federal",
            election_date=el_date,
            round=1,
            source_key=f"src-{filename}",
            sha256="a" * 64,
            result_status="final",
            contests=(
                ReferenceContestInput(
                    contest_kind="second_vote",
                    contest_position=1,
                    bases=(basis_in,),
                ),
            ),
            notes=(),
            reader="test",
            filename=filename,
        )

    e1 = replace(
        helpers.make_election(
            "bundestagswahl-2021",
            kind="federal",
            election_date=date(2021, 9, 26),
            contests=(ContestRow(kind="second_vote", position=1, options=muni_opts),),
            units=(
                helpers.make_unit(
                    "001",
                    contest_kind="second_vote",
                    postal_mode="included",
                    entitled=200,
                    voters=100,
                    invalid=0,
                    valid=100,
                    votes=((1, 60), (2, 40)),
                ),
            ),
        ),
        references=(_ref_total(date(2021, 9, 26), "btw21.zip"),),
    )
    e2 = replace(
        helpers.make_election(
            "bundestagswahl-2025",
            kind="federal",
            election_date=date(2025, 2, 23),
            contests=(ContestRow(kind="second_vote", position=1, options=muni_opts),),
            units=(
                helpers.make_unit(
                    "001",
                    contest_kind="second_vote",
                    postal_mode="included",
                    entitled=200,
                    voters=100,
                    invalid=0,
                    valid=100,
                    votes=((1, 55), (2, 45)),
                ),
            ),
        ),
        references=(_ref_total(date(2025, 2, 23), "btw25.zip"),),
    )
    ars = "039990009041"
    data = prepare_wahlen_data(
        area=AreaConfig(ars=ars, name="Refsummendorf", level="municipality"),
        elections=(e1, e2),
        party_registry=reg,
        places_config=_one_place_cfg(),
        release=helpers.test_release,
        accepted_checks=(
            AcceptedCheck(
                election="bundestagswahl-2021",
                check="reference_official_total",
                reason=BilingualText(de="Test", en="Test"),
            ),
            AcceptedCheck(
                election="bundestagswahl-2025",
                check="reference_official_total",
                reason=BilingualText(de="Test", en="Test"),
            ),
        ),
    )

    hist = get_history(data, ars, "federal")
    rf = hist["reference_series"][0]["findings"][0]
    assert [
        ((None if x["party"] is None else x["party"]["key"]), x["count"]) for x in rf["led"]
    ] == [("cdu", 2)]
    assert [None if x["party"] is None else x["party"]["key"] for x in rf["first"]["top_two"]] == [
        "cdu",
        "spd",
    ]
    assert [None if x["party"] is None else x["party"]["key"] for x in rf["last"]["top_two"]] == [
        "cdu",
        "spd",
    ]

    pl = get_place(data, ars, "mitte")
    rpf = next(k for k in pl["kinds"] if k["kind"] == "federal")["reference_series"][0]["findings"][
        0
    ]
    assert [
        ((None if x["party"] is None else x["party"]["key"]), x["count"]) for x in rpf["led"]
    ] == [("cdu", 2)]
    assert [None if x["party"] is None else x["party"]["key"] for x in rpf["first"]["top_two"]] == [
        "cdu",
        "spd",
    ]
    assert [None if x["party"] is None else x["party"]["key"] for x in rpf["last"]["top_two"]] == [
        "cdu",
        "spd",
    ]


def test_midterm_change_without_election_group_stops_with_clear_error(helpers: Any) -> None:
    """Review 2 Finding 2: [[change]] without [[election_group]] stops loading and prepare."""
    reg = load_party_registry()
    notice_url = "https://wechselort.example.invalid/notice-2023.pdf"
    council_url = "https://wechselort.example.invalid/rat"
    raw_changed: dict[str, Any] = {
        "as_of": date(2025, 1, 15),
        "election": "gemeindewahl-2023",
        "total": 5,
        "source_url": council_url,
        "election_notice_url": notice_url,
        "group": [
            {"name": "CDU", "party": "cdu", "seats": 3},
            {"name": "SPD", "party": "spd", "seats": 2},
        ],
        "member": [
            {"name": "M1", "group": "CDU"},
            {"name": "M2", "group": "CDU"},
            {"name": "M3", "group": "CDU"},
            {"name": "M4", "group": "SPD"},
            {"name": "M5", "group": "SPD"},
        ],
        "change": [
            {
                "date": date(2024, 6, 1),
                "group": "CDU",
                "source_url": "https://wechselort.example.invalid/change-2024.pdf",
            }
        ],
    }
    with pytest.raises(RecordValidationError, match="election_group"):
        parse_council_config(raw_changed, Path("council.toml"), party_registry=reg)

    opts = (helpers.make_option(1, "CDU"), helpers.make_option(2, "SPD"))
    gw23 = helpers.make_election(
        "gemeindewahl-2023",
        kind="municipal_council",
        election_date=date(2023, 5, 14),
        contests=(ContestRow(kind="single", position=1, options=opts),),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="single",
                postal_mode="included",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 45), (2, 55)),
            ),
        ),
    )
    direct_cfg = CouncilConfig(
        path=Path("council.toml"),
        as_of=date(2025, 1, 15),
        election="gemeindewahl-2023",
        source_url=council_url,
        election_notice_url=notice_url,
        seats=SeatsRow(
            total=5,
            majority=3,
            groups=(
                SeatGroupRow(name="CDU", party_key="cdu", seats=3, direct_seats=None),
                SeatGroupRow(name="SPD", party_key="spd", seats=2, direct_seats=None),
            ),
        ),
        members=(),
        changes=(
            CouncilChange(
                change_date=date(2024, 6, 1),
                group="CDU",
                source_url="https://wechselort.example.invalid/change-2024.pdf",
                note=None,
            ),
        ),
        earlier=(),
        elsewhere=(),
        election_seats=None,
    )
    ars = "039990009042"
    with pytest.raises(RecordValidationError, match="election_group"):
        prepare_wahlen_data(
            area=AreaConfig(ars=ars, name="Wechselort", level="municipality"),
            elections=(gw23,),
            party_registry=reg,
            places_config=_one_place_cfg(),
            council=direct_cfg,
            release=helpers.test_release,
        )

    # Without any [[change]], [[group]] counts as unchanged election-day seats and cites notice_url.
    raw_unchanged = {k: v for k, v in raw_changed.items() if k != "change"}
    unchanged_cfg = parse_council_config(raw_unchanged, Path("council.toml"), party_registry=reg)
    data_unchanged = prepare_wahlen_data(
        area=AreaConfig(ars=ars, name="Wechselort", level="municipality"),
        elections=(gw23,),
        party_registry=reg,
        places_config=_one_place_cfg(),
        council=unchanged_cfg,
        release=helpers.test_release,
    )
    detail_unchanged = get_election(data_unchanged, ars, "gemeindewahl-2023")
    assert detail_unchanged["seats"]["source_url"] == notice_url
    assert [(g["party_key"], g["seats"]) for g in detail_unchanged["seats"]["groups"]] == [
        ("cdu", 3),
        ("spd", 2),
    ]

    # With [[change]] and [[election_group]], election gets election_group and council gets group.
    raw_with_eg = {
        **raw_changed,
        "election_group": [
            {"name": "CDU", "party": "cdu", "seats": 2},
            {"name": "SPD", "party": "spd", "seats": 3},
        ],
    }
    eg_cfg = parse_council_config(raw_with_eg, Path("council.toml"), party_registry=reg)
    data_eg = prepare_wahlen_data(
        area=AreaConfig(ars=ars, name="Wechselort", level="municipality"),
        elections=(gw23,),
        party_registry=reg,
        places_config=_one_place_cfg(),
        council=eg_cfg,
        release=helpers.test_release,
    )
    detail_eg = get_election(data_eg, ars, "gemeindewahl-2023")
    council_eg = get_council(data_eg, ars)
    assert detail_eg["seats"]["source_url"] == notice_url
    assert [(g["party_key"], g["seats"]) for g in detail_eg["seats"]["groups"]] == [
        ("cdu", 2),
        ("spd", 3),
    ]
    assert [(g["party_key"], g["seats"]) for g in council_eg["seats"]["groups"]] == [
        ("cdu", 3),
        ("spd", 2),
    ]


def test_reference_leader_and_top_two_preserve_alliance_printed_name(helpers: Any) -> None:
    """Review 2 Finding 3 & 8: alliance name (CDU/CSU) stays on led[].elections[], led[] and top_two."""
    reg = load_party_registry()
    ref_area = load_reference_registry().country
    muni_opts = (helpers.make_option(1, "CDU"), helpers.make_option(2, "SPD"))

    def _ref(el_date: date, filename: str, *, with_csu: bool) -> ReferenceTotalInput:
        opts = [
            ReferenceOptionInput(1, "CDU", "CDU", "list", 100),
            ReferenceOptionInput(2, "SPD", "SPD", "list", 80),
        ]
        if with_csu:
            opts.append(ReferenceOptionInput(3, "CSU", "CSU", "list", 40))
        valid = sum(o.votes or 0 for o in opts)
        return ReferenceTotalInput(
            area=ref_area,
            election_kind="federal",
            election_date=el_date,
            round=1,
            source_key=f"src-{filename}",
            sha256="b" * 64,
            result_status="final",
            contests=(
                ReferenceContestInput(
                    contest_kind="second_vote",
                    contest_position=1,
                    bases=(
                        ReferenceBasisInput(
                            basis="all",
                            districts=2,
                            entitled=valid * 2,
                            entitled_with_card=0,
                            voters=valid,
                            voters_with_card=0,
                            invalid=0,
                            valid=valid,
                            options=tuple(opts),
                        ),
                    ),
                ),
            ),
            notes=(),
            reader="test",
            filename=filename,
        )

    def _fed(slug: str, dt: date, ref_in: ReferenceTotalInput) -> Any:
        return replace(
            helpers.make_election(
                slug,
                kind="federal",
                election_date=dt,
                contests=(ContestRow(kind="second_vote", position=1, options=muni_opts),),
                units=(
                    helpers.make_unit(
                        "001",
                        contest_kind="second_vote",
                        postal_mode="included",
                        entitled=200,
                        voters=100,
                        invalid=0,
                        valid=100,
                        votes=((1, 60), (2, 40)),
                    ),
                ),
            ),
            references=(ref_in,),
        )

    ars = "039990009043"
    acc = (
        AcceptedCheck(
            election="bundestagswahl-2021",
            check="reference_official_total",
            reason=BilingualText(de="Test", en="Test"),
        ),
        AcceptedCheck(
            election="bundestagswahl-2025",
            check="reference_official_total",
            reason=BilingualText(de="Test", en="Test"),
        ),
    )
    # 1. Both elections carry CDU/CSU alliance: led, led.elections and top_two all name "CDU/CSU".
    data_both = prepare_wahlen_data(
        area=AreaConfig(ars=ars, name="Allianzort", level="municipality"),
        elections=(
            _fed(
                "bundestagswahl-2021",
                date(2021, 9, 26),
                _ref(date(2021, 9, 26), "b21.zip", with_csu=True),
            ),
            _fed(
                "bundestagswahl-2025",
                date(2025, 2, 23),
                _ref(date(2025, 2, 23), "b25.zip", with_csu=True),
            ),
        ),
        party_registry=reg,
        places_config=_one_place_cfg(),
        release=helpers.test_release,
        accepted_checks=acc,
    )
    for rf in (
        get_history(data_both, ars, "federal")["reference_series"][0]["findings"][0],
        next(k for k in get_place(data_both, ars, "mitte")["kinds"] if k["kind"] == "federal")[
            "reference_series"
        ][0]["findings"][0],
    ):
        assert rf["led"][0]["party"]["key"] == "cdu"
        assert rf["led"][0].get("printed_name") == "CDU/CSU"
        assert [e.get("printed_name") for e in rf["led"][0]["elections"]] == ["CDU/CSU", "CDU/CSU"]
        assert rf["first"]["top_two"][0]["printed_name"] == "CDU/CSU"
        assert rf["last"]["top_two"][0]["printed_name"] == "CDU/CSU"

    # 2. Mixed: 2021 alliance "CDU/CSU", 2025 CDU alone -> per-election printed_name distinguishes them.
    data_mix = prepare_wahlen_data(
        area=AreaConfig(ars=ars, name="Allianzort", level="municipality"),
        elections=(
            _fed(
                "bundestagswahl-2021",
                date(2021, 9, 26),
                _ref(date(2021, 9, 26), "b21.zip", with_csu=True),
            ),
            _fed(
                "bundestagswahl-2025",
                date(2025, 2, 23),
                _ref(date(2025, 2, 23), "b25.zip", with_csu=False),
            ),
        ),
        party_registry=reg,
        places_config=_one_place_cfg(),
        release=helpers.test_release,
        accepted_checks=acc,
    )
    rf_mix = get_history(data_mix, ars, "federal")["reference_series"][0]["findings"][0]
    assert rf_mix["led"][0].get("printed_name") is None
    assert [e.get("printed_name") for e in rf_mix["led"][0]["elections"]] == ["CDU/CSU", None]
    assert rf_mix["first"]["top_two"][0]["printed_name"] == "CDU/CSU"
    assert rf_mix["last"]["top_two"][0]["printed_name"] is None
