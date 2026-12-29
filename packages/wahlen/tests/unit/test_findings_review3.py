"""Unit tests for the three Review 3 findings (Req. 0).

Covers:
- Finding 1: on a ballot of persons, party-less options are never listed in ``gone[]``.
- Finding 2: ``gone[]`` entries carry an additive ``reason`` distinguishing options
  printed in the current source file with zero votes from options absent from it.
- Finding 3: four previously untested rules in ``findings.py`` and
  ``references_compare.py``.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from malenter.freeze import load_contract_validator
from malenter.instance import AreaConfig
from wahlen.answers import get_election, prepare_wahlen_data
from wahlen.findings import compute_contest_findings, compute_series_findings
from wahlen.freeze import DEFAULT_SPEC_PATH
from wahlen.model import BilingualText, ContestRow
from wahlen.parties import load_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig
from wahlen.references import (
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
)
from wahlen.references_compare import (
    REASON_REFERENCE_AMBIGUOUS_PARTY,
    build_against_for_option,
    build_reference_series,
    prepare_reference,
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
                        from_date=date(2000, 1, 1),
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


def test_finding1_person_ballot_partyless_option_never_listed_in_gone(helpers: Any) -> None:
    """Review 3 Finding 1: name spelling is no identity on a ballot of persons."""
    reg = load_party_registry()
    e1 = helpers.make_election(
        "buergermeisterwahl-2016",
        kind="mayor",
        election_date=date(2016, 5, 29),
        contests=(
            ContestRow(
                kind="single",
                position=1,
                options=(
                    helpers.make_option(1, "Mustermann, Tanja", kind="candidate"),
                    helpers.make_option(2, "Beispiel, Alex", kind="candidate"),
                ),
            ),
        ),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="single",
                postal_mode="included",
                entitled=2000,
                voters=1000,
                invalid=0,
                valid=1000,
                votes=((1, 484), (2, 516)),
            ),
        ),
    )
    e2 = helpers.make_election(
        "buergermeisterwahl-2022",
        kind="mayor",
        election_date=date(2022, 5, 8),
        contests=(
            ContestRow(
                kind="single",
                position=1,
                options=(
                    helpers.make_option(1, "Mustermann", kind="candidate"),
                    helpers.make_option(2, "Neu, Kim", kind="candidate"),
                ),
            ),
        ),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="single",
                postal_mode="included",
                entitled=2000,
                voters=1000,
                invalid=0,
                valid=1000,
                votes=((1, 400), (2, 600)),
            ),
        ),
    )
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=AreaConfig(ars="039990001001", name="Musterstadt", level="municipality"),
        elections=(e1, e2),
        places_config=_one_place_cfg(),
        party_registry=reg,
    )
    detail = get_election(data, "039990001001", "buergermeisterwahl-2022")
    assert detail["result"][0]["findings"]["gone"] == []
    assert detail["places"][0]["contests"][0]["findings"]["gone"] == []

    # On a candidate contest with mapped parties + an independent candidate,
    # only the vanished mapped party enters gone[]; the party-less candidate does not.
    no_comp = {"with": None, "points": None, "votes": None, "reason": None}
    turnout = {
        "basis": "all",
        "entitled": 1000,
        "voters": 500,
        "valid": 500,
        "invalid": 0,
        "turnout_percent": 50.0,
    }
    prev_c = {
        "kind": "first_vote",
        "leads": False,
        "votes_per_voter": 1,
        "turnout": turnout,
        "options": [
            {
                "party_key": "cdu",
                "kind": "candidate",
                "printed_name": "CDU",
                "printed_short": "CDU",
                "votes": 300,
                "share_percent": 60.0,
                "folded": False,
                "comparison": no_comp,
                "against": [],
            },
            {
                "party_key": "fdp",
                "kind": "candidate",
                "printed_name": "FDP",
                "printed_short": "FDP",
                "votes": 100,
                "share_percent": 20.0,
                "folded": False,
                "comparison": no_comp,
                "against": [],
            },
            {
                "party_key": None,
                "kind": "candidate",
                "printed_name": "EzB 1",
                "printed_short": "EzB 1",
                "votes": 100,
                "share_percent": 20.0,
                "folded": False,
                "comparison": no_comp,
                "against": [],
            },
        ],
    }
    curr_c = {
        "kind": "first_vote",
        "leads": False,
        "votes_per_voter": 1,
        "turnout": turnout,
        "options": [
            {
                "party_key": "cdu",
                "kind": "candidate",
                "printed_name": "CDU",
                "printed_short": "CDU",
                "votes": 500,
                "share_percent": 100.0,
                "folded": False,
                "comparison": no_comp,
                "against": [],
            },
        ],
    }
    findings = compute_contest_findings(curr_c, prev_contest=prev_c, comparison_allowed=True)
    assert findings is not None
    assert [o["party_key"] for o in findings["gone"]] == ["fdp"]


def test_finding2_gone_distinguishes_declared_zero_from_absent_ballot(helpers: Any) -> None:
    """Review 3 Finding 2: gone[] carries whether the current file printed a zero-vote column."""
    reg = load_party_registry()
    e1 = helpers.make_election(
        "landtagswahl-2017",
        kind="state",
        election_date=date(2017, 5, 7),
        contests=(
            ContestRow(
                kind="second_vote",
                position=2,
                options=(
                    helpers.make_option(1, "CDU"),
                    helpers.make_option(2, "SPD"),
                    helpers.make_option(3, "FDP"),
                    helpers.make_option(4, "GRÜNE"),
                ),
            ),
        ),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="second_vote",
                contest_position=2,
                postal_mode="included",
                entitled=100,
                voters=60,
                invalid=0,
                valid=60,
                votes=((1, 30), (2, 20), (3, 6), (4, 4)),
            ),
        ),
    )
    # In 2022, FDP is printed in the file with 0 votes; GRÜNE is not in the file at all.
    e2 = helpers.make_election(
        "landtagswahl-2022",
        kind="state",
        election_date=date(2022, 5, 8),
        contests=(
            ContestRow(
                kind="second_vote",
                position=2,
                options=(
                    helpers.make_option(1, "CDU"),
                    helpers.make_option(2, "SPD"),
                    helpers.make_option(3, "FDP"),
                ),
            ),
        ),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="second_vote",
                contest_position=2,
                postal_mode="included",
                entitled=100,
                voters=60,
                invalid=0,
                valid=60,
                votes=((1, 35), (2, 25), (3, 0)),
            ),
        ),
    )
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=AreaConfig(ars="039990001001", name="Musterstadt", level="municipality"),
        elections=(e1, e2),
        places_config=_one_place_cfg(),
        party_registry=reg,
    )
    detail = get_election(data, "039990001001", "landtagswahl-2022")
    validator = load_contract_validator(DEFAULT_SPEC_PATH)
    validator.validate(
        "getElection", "/v1/elections/039990001001/elections/landtagswahl-2022", detail
    )

    gone_by_key = {o["party_key"]: o for o in detail["result"][0]["findings"]["gone"]}
    assert set(gone_by_key) == {"fdp", "gruene"}
    # FDP was printed with 0 votes in 2022 -> cannot tell zero votes from not standing.
    assert gone_by_key["fdp"]["reason"] is not None
    assert "Musterstadt" in gone_by_key["fdp"]["reason"]["de"]
    assert "oder nicht angetreten" in gone_by_key["fdp"]["reason"]["de"]
    assert "No votes in Musterstadt" in gone_by_key["fdp"]["reason"]["en"]
    assert "or did not stand" in gone_by_key["fdp"]["reason"]["en"]
    # GRÜNE was absent from the 2022 file -> known not on ballot -> reason is None.
    assert gone_by_key["gruene"]["reason"] is None


def test_finding3_leader_printed_name_only_when_shared_across_all_led_elections() -> None:
    """Review 3 Finding 3 (findings.py:336): top-level printed_name only if every led election shares it."""
    cdu = {"key": "cdu", "short_name": "CDU", "name": "CDU", "kind": "party"}
    spd = {"key": "spd", "short_name": "SPD", "name": "SPD", "kind": "party"}

    # Mixed: CDU leads once as "CDU/CSU" and once as "CDU" (None distinct name) -> no top-level printed_name.
    mixed = [
        {
            "party": cdu,
            "contest": "second_vote",
            "folded": False,
            "points": [
                {
                    "election": "btw-1990",
                    "date": "1990-12-02",
                    "basis": "all",
                    "votes": 500,
                    "share_percent": 50.0,
                    "printed_name": "CDU/CSU",
                    "joined": False,
                    "break_reason": None,
                },
                {
                    "election": "btw-1994",
                    "date": "1994-10-16",
                    "basis": "all",
                    "votes": 600,
                    "share_percent": 60.0,
                    "printed_name": None,
                    "joined": True,
                    "break_reason": None,
                },
            ],
        },
        {
            "party": spd,
            "contest": "second_vote",
            "folded": False,
            "points": [
                {
                    "election": "btw-1990",
                    "date": "1990-12-02",
                    "basis": "all",
                    "votes": 500 - 100,
                    "share_percent": 40.0,
                    "printed_name": None,
                    "joined": False,
                    "break_reason": None,
                },
                {
                    "election": "btw-1994",
                    "date": "1994-10-16",
                    "basis": "all",
                    "votes": 400,
                    "share_percent": 40.0,
                    "printed_name": None,
                    "joined": True,
                    "break_reason": None,
                },
            ],
        },
    ]
    res_mixed = compute_series_findings(mixed)
    assert len(res_mixed) == 1
    leader = res_mixed[0]["led"][0]
    assert leader["party"]["key"] == "cdu"
    assert "printed_name" not in leader
    assert leader["elections"][0]["printed_name"] == "CDU/CSU"
    assert "printed_name" not in leader["elections"][1]

    # Uniform: CDU leads every time as "CDU/CSU" -> top-level printed_name IS "CDU/CSU".
    uniform = [
        {
            **mixed[0],
            "points": [
                mixed[0]["points"][0],
                {**mixed[0]["points"][1], "printed_name": "CDU/CSU"},
            ],
        },
        mixed[1],
    ]
    res_uniform = compute_series_findings(uniform)
    assert res_uniform[0]["led"][0]["printed_name"] == "CDU/CSU"


def test_finding3_series_findings_ordered_by_date_not_slug() -> None:
    """Review 3 Finding 3 (findings.py:365): first/last follow election date even when slugs sort opposite."""
    cdu = {"key": "cdu", "short_name": "CDU", "name": "CDU", "kind": "party"}
    series = [
        {
            "party": cdu,
            "contest": "single",
            "folded": False,
            "points": [
                {
                    "election": "wahl-z-alt",
                    "date": "2017-05-07",
                    "basis": "all",
                    "votes": 300,
                    "share_percent": 60.0,
                    "printed_name": None,
                    "joined": False,
                    "break_reason": None,
                },
                {
                    "election": "wahl-a-neu",
                    "date": "2022-05-08",
                    "basis": "all",
                    "votes": 400,
                    "share_percent": 80.0,
                    "printed_name": None,
                    "joined": True,
                    "break_reason": None,
                },
            ],
        }
    ]
    res = compute_series_findings(series)
    assert res[0]["first"]["election"] == "wahl-z-alt"
    assert res[0]["last"]["election"] == "wahl-a-neu"


def test_finding3_reference_ambiguous_party_reason(helpers: Any) -> None:
    """Review 3 Finding 3 (references_compare.py:456): two reference columns mapping to one party return ambiguous reason."""
    reg = load_party_registry()
    country = ReferenceAreaDef(
        level="country",
        key="000000000000",
        name=BilingualText(de="Bund", en="Country"),
    )
    # Two columns ("PDS" and "DIE LINKE") both map to die-linke with >0 votes.
    ref_in = ReferenceTotalInput(
        area=country,
        election_kind="federal",
        election_date=date(2005, 9, 18),
        round=1,
        source_key="ref-src",
        sha256="a" * 64,
        result_status="final",
        contests=(
            ReferenceContestInput(
                contest_kind="second_vote",
                contest_position=2,
                bases=(
                    ReferenceBasisInput(
                        basis="all",
                        districts=10,
                        entitled=10000,
                        entitled_with_card=0,
                        voters=8000,
                        voters_with_card=0,
                        invalid=0,
                        valid=8000,
                        options=(
                            ReferenceOptionInput(1, "SPD", "SPD", "list", 5000),
                            ReferenceOptionInput(2, "PDS", "PDS", "list", 2000),
                            ReferenceOptionInput(3, "DIE LINKE", "DIE LINKE", "list", 1000),
                        ),
                    ),
                ),
            ),
        ),
    )
    prep_ref = prepare_reference(ref_in, reg)
    e1 = helpers.make_election(
        "bundestagswahl-2005",
        kind="federal",
        election_date=date(2005, 9, 18),
        contests=(
            ContestRow(
                kind="second_vote",
                position=2,
                options=(
                    helpers.make_option(1, "SPD"),
                    helpers.make_option(2, "Die Linke"),
                ),
            ),
        ),
        units=(
            helpers.make_unit(
                "001",
                contest_kind="second_vote",
                contest_position=2,
                postal_mode="included",
                entitled=1000,
                voters=500,
                invalid=0,
                valid=500,
                votes=((1, 400), (2, 100)),
            ),
        ),
    )
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=AreaConfig(ars="039990001001", name="Musterstadt", level="municipality"),
        elections=(e1,),
        places_config=_one_place_cfg(),
        party_registry=reg,
    )
    contest = data.elections[0].result_contests[0]
    linke_opt = next(o for o in contest.options if o.party_key == "die-linke")
    against = build_against_for_option(linke_opt, contest, references=(prep_ref,))
    assert len(against) == 1
    assert against[0]["points"] is None
    assert against[0]["reason"] == REASON_REFERENCE_AMBIGUOUS_PARTY.to_dict()


def test_finding3_reference_series_alliance_picks_municipal_member() -> None:
    """Review 3 Finding 3 (references_compare.py:279): a Bavarian municipality gets CSU, not CDU, on CDU/CSU."""
    reg = load_party_registry()
    country = ReferenceAreaDef(
        level="country",
        key="000000000000",
        name=BilingualText(de="Bund", en="Country"),
    )
    ref_in = ReferenceTotalInput(
        area=country,
        election_kind="federal",
        election_date=date(2025, 2, 23),
        round=1,
        source_key="ref-src",
        sha256="b" * 64,
        result_status="final",
        contests=(
            ReferenceContestInput(
                contest_kind="second_vote",
                contest_position=2,
                bases=(
                    ReferenceBasisInput(
                        basis="all",
                        districts=10,
                        entitled=10000,
                        entitled_with_card=0,
                        voters=8000,
                        voters_with_card=0,
                        invalid=0,
                        valid=8000,
                        options=(
                            ReferenceOptionInput(1, "CDU", "CDU", "list", 3000),
                            ReferenceOptionInput(2, "CSU", "CSU", "list", 2000),
                            ReferenceOptionInput(3, "SPD", "SPD", "list", 3000),
                        ),
                    ),
                ),
            ),
        ),
    )
    prep_ref = prepare_reference(ref_in, reg)
    ref_series = build_reference_series(
        [
            (
                "bundestagswahl-2025",
                "federal",
                date(2025, 2, 23),
                (("second_vote", "all"),),
                prep_ref,
            )
        ],
        area=country,
        party_registry=reg,
        all_dates_of_kind=(date(2025, 2, 23),),
        # Bavarian municipality: CSU and SPD stand locally, never CDU.
        allowed_party_contests=frozenset({("csu", "second_vote"), ("spd", "second_vote")}),
    )
    findings = ref_series["findings"]
    assert len(findings) == 1
    assert findings[0]["led"][0]["party"]["key"] == "csu"
    assert findings[0]["led"][0]["printed_name"] == "CDU/CSU"
    assert findings[0]["first"]["top_two"][0]["party"]["key"] == "csu"
