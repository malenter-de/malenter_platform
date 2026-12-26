"""Unit tests for ``wahlen.answers`` and ``wahlen.math_rules``."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen.answers import (
    get_election,
    get_elections,
    get_history,
    get_place,
    get_turnout_history,
    list_election_areas,
    list_places,
    prepare_wahlen_data,
)
from wahlen.freeze import build_frozen_answers
from wahlen.math_rules import (
    is_option_folded,
    is_series_folded,
    round_diff_percent,
    round_percent,
)
from wahlen.model import ContestRow, NoteRow
from wahlen.parties import load_party_registry
from wahlen.places import PlacesConfig, parse_places_config

pytestmark = pytest.mark.unit


def _simple_places() -> PlacesConfig:
    return parse_places_config(
        {
            "place": [
                {
                    "slug": "dorf-a",
                    "name": "Dorf A",
                    "units": [
                        {
                            "elections": {"from": date(2013, 1, 1), "to": date(2017, 12, 31)},
                            "numbers": ["1"],
                            "evidence": {"de": "Wahlverzeichnis 2017", "en": "2017 register"},
                            "comparable_with_next": False,
                            "break_reason": {
                                "de": "Grenze 2021 verschoben.",
                                "en": "Boundary redrawn in 2021.",
                            },
                        },
                        {
                            "elections": {"from": date(2021, 1, 1)},
                            "numbers": ["1"],
                            "evidence": {"de": "Wahlverzeichnis 2021", "en": "2021 register"},
                        },
                    ],
                },
                {
                    "slug": "dorf-b",
                    "name": "Dorf B",
                    "units": [
                        {
                            "elections": {"from": date(2013, 1, 1)},
                            "numbers": ["2"],
                            "evidence": {"de": "Unveränderter Ortsteil", "en": "Stable village"},
                        }
                    ],
                },
            ]
        },
        Path("places.toml"),
    )


def test_rounding_half_up_once_and_folded_rule() -> None:
    assert round_percent(225, 10000) == 2.3
    assert round_percent(235, 10000) == 2.4
    assert round_percent(5, 10000) == 0.1
    assert round_percent(4, 10000) == 0.0
    assert round_percent(None, 100) is None
    assert round_percent(10, 0) is None
    # Single rounding: 1/3 = 33.333...% minus 1/6 = 16.666...% = 16.666...% -> 16.7
    assert round_diff_percent(1, 3, 1, 6) == 16.7
    assert round_diff_percent(100, 1000, 1125, 10000) == -1.3
    assert round_diff_percent(50, 100, 50, 100) == 0.0

    assert is_option_folded("list", 4.9) is True
    assert is_option_folded("list", 5.0) is False
    assert is_option_folded("list", None) is True
    assert is_option_folded("group", 25.0) is True

    assert is_series_folded([2.1, 4.9, None]) is True
    assert is_series_folded([2.1, 5.0, 3.2]) is False


def test_never_compares_across_basis_break_or_kind(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    INVENTED_AREA = helpers.invented_area
    INVENTED_ARS = helpers.invented_ars
    TEST_RELEASE = helpers.test_release
    make_election = helpers.make_election
    make_option = helpers.make_option
    make_unit = helpers.make_unit
    places = _simple_places()
    reg = load_party_registry()

    # 2017 federal: separate postal -> result basis='all', places basis='ballot_box'
    e2017 = make_election(
        "bundestagswahl-2017",
        kind="federal",
        election_date=date(2017, 9, 24),
        units=(
            make_unit(
                "1",
                postal_mode="separate",
                entitled=200,
                voters=120,
                invalid=0,
                valid=120,
                votes=((1, 70), (2, 50)),
            ),
            make_unit(
                "2",
                postal_mode="separate",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 60), (2, 40)),
            ),
            make_unit(
                "901",
                kind="postal",
                postal_mode=None,
                entitled=0,
                with_card=0,
                voters=80,
                invalid=0,
                valid=80,
                votes=((1, 50), (2, 30)),
            ),
        ),
    )
    # 2021 federal: ballot_box with postal_mode='included' -> result basis='all', places basis='all'!
    # Notice: place basis changed ballot_box -> all AND dorf-a has a break!
    e2021 = make_election(
        "bundestagswahl-2021",
        kind="federal",
        election_date=date(2021, 9, 26),
        units=(
            make_unit(
                "1",
                postal_mode="included",
                entitled=200,
                voters=150,
                invalid=0,
                valid=150,
                votes=((1, 90), (2, 60)),
            ),
            make_unit(
                "2",
                postal_mode="included",
                entitled=200,
                voters=140,
                invalid=0,
                valid=140,
                votes=((1, 80), (2, 60)),
            ),
        ),
    )
    # 2024 european: different election kind!
    eu2024 = make_election(
        "europawahl-2024",
        kind="european",
        election_date=date(2024, 6, 9),
        contests=(
            ContestRow(
                kind="single", position=1, options=(make_option(1, "CDU"), make_option(2, "SPD"))
            ),
        ),
        units=(
            make_unit(
                "1",
                contest_kind="single",
                postal_mode="separate",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 55), (2, 45)),
            ),
            make_unit(
                "2",
                contest_kind="single",
                postal_mode="separate",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 50), (2, 50)),
            ),
            make_unit(
                "901",
                kind="postal",
                contest_kind="single",
                postal_mode=None,
                entitled=0,
                with_card=0,
                voters=50,
                invalid=0,
                valid=50,
                votes=((1, 30), (2, 20)),
            ),
        ),
    )
    # 2025 federal: separate without postal -> result basis='without_postal' (differs from 2021 'all'!)
    e2025 = make_election(
        "bundestagswahl-2025",
        kind="federal",
        election_date=date(2025, 2, 23),
        units=(
            make_unit(
                "1",
                postal_mode="separate",
                entitled=200,
                voters=110,
                invalid=0,
                valid=110,
                votes=((1, 60), (2, 50)),
            ),
            make_unit(
                "2",
                postal_mode="separate",
                entitled=200,
                voters=110,
                invalid=0,
                valid=110,
                votes=((1, 60), (2, 50)),
            ),
        ),
    )

    data = prepare_wahlen_data(
        release=TEST_RELEASE,
        area=INVENTED_AREA,
        elections=(e2017, e2021, eu2024, e2025),
        places_config=places,
        party_registry=reg,
    )

    # Validate every generated answer against spec/api/wahlen.openapi.yaml
    for op_id, address, payload in build_frozen_answers(data):
        wahlen_validator.validate(op_id, address, payload)

    # 1. Never compare between kinds: europawahl-2024 has previous=None
    eu_detail = get_election(data, INVENTED_ARS, "europawahl-2024")
    assert eu_detail["previous"] is None
    assert eu_detail["result"][0]["options"][0]["comparison"]["with"] is None
    turnout_hist = get_turnout_history(data, INVENTED_ARS)
    assert [s["kind"] for s in turnout_hist["series"]] == ["federal", "european"]

    # 2. Never compare across basis:
    # - 2021 places (basis='all') vs 2017 places (basis='ballot_box') refused on dorf-b
    d2021 = get_election(data, INVENTED_ARS, "bundestagswahl-2021")
    assert d2021["ballot_box_result"] == []  # postal_mode='included' -> empty
    dorf_b_2021 = next(p for p in d2021["places"] if p["slug"] == "dorf-b")
    assert dorf_b_2021["contests"][0]["options"][0]["comparison"]["with"] is None
    assert "basis" in dorf_b_2021["contests"][0]["options"][0]["comparison"]["reason"]["en"].lower()

    # - 2025 municipality result (basis='without_postal') vs 2021 (basis='all') refused
    d2025 = get_election(data, INVENTED_ARS, "bundestagswahl-2025")
    assert d2025["result"][0]["turnout"]["basis"] == "without_postal"
    assert d2025["result"][0]["turnout"]["turnout_percent"] is None
    assert d2025["result"][0]["options"][0]["comparison"]["with"] is None
    assert d2025["result"][0]["options"][0]["comparison"]["reason"] is not None

    # 3. Never compare across a place break (even when basis matches):
    hist = get_history(data, INVENTED_ARS, "federal")
    cdu_pts = next(s["points"] for s in hist["series"] if s["party"]["key"] == "cdu")
    assert [p["election"] for p in cdu_pts] == [
        "bundestagswahl-2017",
        "bundestagswahl-2021",
        "bundestagswahl-2025",
    ]
    assert cdu_pts[1]["joined"] is True  # 2017 all -> 2021 all
    assert cdu_pts[2]["joined"] is False  # 2021 all -> 2025 without_postal

    # Check place break on dorf-a when both elections have the SAME basis='ballot_box'
    e2021_bb = make_election(
        "bundestagswahl-2021",
        kind="federal",
        election_date=date(2021, 9, 26),
        units=(
            make_unit(
                "1",
                postal_mode="separate",
                entitled=200,
                voters=120,
                invalid=0,
                valid=120,
                votes=((1, 66), (2, 54)),
            ),
            make_unit(
                "2",
                postal_mode="separate",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 55), (2, 45)),
            ),
            make_unit(
                "901",
                kind="postal",
                postal_mode=None,
                entitled=0,
                with_card=0,
                voters=80,
                invalid=0,
                valid=80,
                votes=((1, 45), (2, 35)),
            ),
        ),
    )
    data_bb = prepare_wahlen_data(
        release=TEST_RELEASE,
        area=INVENTED_AREA,
        elections=(e2017, e2021_bb),
        places_config=places,
        party_registry=reg,
    )
    d2021_bb = get_election(data_bb, INVENTED_ARS, "bundestagswahl-2021")
    dorf_a_21 = next(p for p in d2021_bb["places"] if p["slug"] == "dorf-a")
    dorf_b_21 = next(p for p in d2021_bb["places"] if p["slug"] == "dorf-b")
    # dorf-a has a break -> refused with break_reason
    assert dorf_a_21["contests"][0]["options"][0]["comparison"]["with"] is None
    assert (
        "Boundary redrawn" in dorf_a_21["contests"][0]["options"][0]["comparison"]["reason"]["en"]
    )
    # dorf-b has NO break and same basis -> compared!
    assert dorf_b_21["contests"][0]["options"][0]["comparison"]["with"] == "bundestagswahl-2017"
    assert dorf_b_21["contests"][0]["options"][0]["comparison"]["votes"] == -5
    # PlaceDetail: municipality_series uses ballot_box basis, dorf-a 2021 point joined=False
    pd_a = get_place(data_bb, INVENTED_ARS, "dorf-a")
    wahlen_validator.validate("getPlace", f"/v1/elections/{INVENTED_ARS}/places/dorf-a", pd_a)
    fed_a = pd_a["kinds"][0]
    assert fed_a["series"][0]["points"][1]["joined"] is False
    assert "Boundary redrawn" in fed_a["series"][0]["points"][1]["break_reason"]["en"]
    assert all(
        p["basis"] == "ballot_box" for s in fed_a["municipality_series"] for p in s["points"]
    )


def test_followup_anomalies_null_total_counted_with_other_and_joint_postal(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    INVENTED_AREA = helpers.invented_area
    INVENTED_ARS = helpers.invented_ars
    TEST_RELEASE = helpers.test_release
    make_election = helpers.make_election
    make_unit = helpers.make_unit
    places = parse_places_config(
        {
            "place": [
                {
                    "slug": "dorf-a",
                    "name": "Dorf A",
                    "units": [
                        {
                            "elections": {"from": date(2000, 1, 1)},
                            "numbers": ["1"],
                            "evidence": {"de": "Beleg", "en": "e"},
                        }
                    ],
                },
                {
                    "slug": "dorf-b",
                    "name": "Dorf B",
                    "units": [
                        {
                            "elections": {"from": date(2000, 1, 1)},
                            "numbers": ["2"],
                            "evidence": {"de": "Beleg", "en": "e"},
                        }
                    ],
                },
            ]
        },
        Path("places.toml"),
    )
    reg = load_party_registry()

    # Case 1: Two totals with postal_mode=None -> basis='unknown', NEVER compared even with each other
    t1 = make_election(
        "bundestagswahl-2002",
        election_date=date(2002, 9, 22),
        printed_totals=(
            make_unit(
                "",
                kind="total",
                postal_mode=None,
                entitled=400,
                voters=300,
                invalid=0,
                valid=300,
                votes=((1, 160), (2, 140)),
            ),
        ),
    )
    t2 = make_election(
        "bundestagswahl-2005",
        election_date=date(2005, 9, 18),
        printed_totals=(
            make_unit(
                "",
                kind="total",
                postal_mode=None,
                entitled=400,
                voters=310,
                invalid=0,
                valid=310,
                votes=((1, 170), (2, 140)),
            ),
        ),
    )
    data_null = prepare_wahlen_data(
        release=TEST_RELEASE,
        area=INVENTED_AREA,
        elections=(t1, t2),
        places_config=places,
        party_registry=reg,
    )
    for op_id, addr, payload in build_frozen_answers(data_null):
        wahlen_validator.validate(op_id, addr, payload)
    det_t2 = get_election(data_null, INVENTED_ARS, "bundestagswahl-2005")
    assert det_t2["result"][0]["turnout"]["basis"] == "unknown"
    assert det_t2["result"][0]["turnout"]["turnout_percent"] is None
    assert det_t2["result"][0]["options"][0]["comparison"]["with"] is None
    hist_null = get_history(data_null, INVENTED_ARS, "federal")
    assert hist_null["series"][0]["points"][1]["joined"] is False

    # Case 2: Ballot box counted with another + joint postal district note
    u1_ref = "file.csv:line 2"
    e_prev = make_election(
        "bundestagswahl-2017",
        election_date=date(2017, 9, 24),
        units=(
            make_unit(
                "1",
                postal_mode="separate",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 50), (2, 50)),
            ),
            make_unit(
                "2",
                postal_mode="separate",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 60), (2, 40)),
            ),
            make_unit(
                "901",
                kind="postal",
                postal_mode=None,
                entitled=0,
                with_card=0,
                voters=50,
                invalid=0,
                valid=50,
                votes=((1, 25), (2, 25)),
            ),
        ),
    )
    e_anom = make_election(
        "bundestagswahl-2021",
        election_date=date(2021, 9, 26),
        units=(
            make_unit(
                "1",
                source_ref=u1_ref,
                postal_mode="separate",
                entitled=200,
                voters=0,
                invalid=0,
                valid=0,
                votes=((1, 0), (2, 0)),
            ),
            make_unit(
                "2",
                postal_mode="separate",
                entitled=200,
                voters=140,
                invalid=0,
                valid=140,
                votes=((1, 80), (2, 60)),
            ),
        ),
        notes=(
            NoteRow(
                code="merged_ballot_box",
                message="Ballot box 1 was counted with another district.",
                source_ref=u1_ref,
            ),
            NoteRow(
                code="joint_postal_district",
                message="Postal votes stand under a joint district's key.",
                source_ref=None,
            ),
        ),
    )
    data_anom = prepare_wahlen_data(
        release=TEST_RELEASE,
        area=INVENTED_AREA,
        elections=(e_prev, e_anom),
        places_config=places,
        party_registry=reg,
    )
    for op_id, addr, payload in build_frozen_answers(data_anom):
        wahlen_validator.validate(op_id, addr, payload)

    det_anom = get_election(data_anom, INVENTED_ARS, "bundestagswahl-2021")
    # Joint postal: municipality result is without_postal, turnout_percent=None, never compared!
    assert det_anom["result"][0]["turnout"]["basis"] == "without_postal"
    assert det_anom["result"][0]["turnout"]["turnout_percent"] is None
    assert det_anom["result"][0]["options"][0]["comparison"]["with"] is None
    assert (
        "joint postal" in det_anom["result"][0]["options"][0]["comparison"]["reason"]["en"].lower()
    )
    # Counted-with-other without naming a partner refuses every ballot-box place in that election!
    da = next(p for p in det_anom["places"] if p["slug"] == "dorf-a")
    db = next(p for p in det_anom["places"] if p["slug"] == "dorf-b")
    assert da["contests"][0]["options"][0]["comparison"]["with"] is None
    assert (
        "counted together" in da["contests"][0]["options"][0]["comparison"]["reason"]["en"].lower()
    )
    assert db["contests"][0]["options"][0]["comparison"]["with"] is None
    assert (
        "counted together" in db["contests"][0]["options"][0]["comparison"]["reason"]["en"].lower()
    )
    assert list_election_areas(data_anom)["areas"][0]["ars"] == INVENTED_ARS
    assert len(get_elections(data_anom, INVENTED_ARS)["elections"]) == 2
    pl = list_places(data_anom, INVENTED_ARS)
    da_mem = next(p["membership"] for p in pl["places"] if p["slug"] == "dorf-a")
    assert da_mem[1]["comparable"] is False
