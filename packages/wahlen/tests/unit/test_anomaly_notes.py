"""Unit tests for Req 15 anomaly-note treatments and bilingual reader sentences."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen.answers import get_election, get_history, get_place, prepare_wahlen_data
from wahlen.checks import CheckFailureError, run_election_checks
from wahlen.math_rules import (
    REASON_AREA_KEY_MISMATCH,
    REASON_OTHER_MUNICIPALITY_POSTAL,
    REASON_POSTAL_IN_BALLOT_BOX,
)
from wahlen.model import (
    BilingualText,
    NoteRow,
    TurnoutRow,
    UnitRow,
    reading_to_election_input,
)
from wahlen.parties import load_party_registry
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


def _prep(h: Any, elections: tuple[Any, ...], pl: Any) -> Any:
    return prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=elections,
        places_config=pl,
        party_registry=REG,
    )


def _validate(v: ContractValidator, op: str, payload: dict[str, Any]) -> None:
    v.validate(op, f"/test/{op}", payload)


@pytest.mark.parametrize("code", ["postal_district_exceeds_cards", "unlinked_postal_district"])
def test_req15_postal_exceeds_cards_and_unlinked_postal_withhold_municipality_rates(
    code: str,
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    e1 = h.make_election(
        "landtagswahl-2017",
        kind="state",
        election_date=date(2017, 5, 7),
        units=(
            h.make_unit(
                "1",
                postal_mode="separate",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 60), (2, 40)),
            ),
            h.make_unit(
                "001",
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
    e2 = h.make_election(
        "landtagswahl-2022",
        kind="state",
        election_date=date(2022, 5, 8),
        units=(
            h.make_unit(
                "1",
                postal_mode="separate",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 60), (2, 40)),
                source_ref="f:row 2",
            ),
            h.make_unit(
                "001",
                kind="postal",
                postal_mode=None,
                entitled=0,
                with_card=0,
                voters=150,
                invalid=0,
                valid=150,
                votes=((1, 80), (2, 70)),
                source_ref="f:row 3",
            ),
        ),
        notes=(
            NoteRow(code=code, message="Other municipalities in postal box", source_ref="f:row 3"),
        ),
    )
    data = _prep(h, (e1, e2), pl)
    det = get_election(data, h.invented_ars, "landtagswahl-2022")
    hist = get_history(data, h.invented_ars, "state")
    _validate(wahlen_validator, "getElection", det)
    _validate(wahlen_validator, "getHistory", hist)

    res = det["result"][0]
    assert res["turnout"]["basis"] == "without_postal"
    assert res["turnout"]["turnout_percent"] is None
    assert res["turnout"]["ballot_box_percent"] is None
    assert all(o["share_percent"] is None for o in res["options"])
    assert len(det["ballot_box_result"]) == 1
    assert det["ballot_box_result"][0]["turnout"]["basis"] == "ballot_box"
    assert res["options"][0]["comparison"]["with"] is None
    assert res["options"][0]["comparison"]["reason"] == REASON_OTHER_MUNICIPALITY_POSTAL.to_dict()
    assert any("ohne Briefwahl" in n["de"] for n in det["notes"])
    if code == "postal_district_exceeds_cards":
        assert any("weiterer Gemeinden" in n["de"] for n in det["notes"])
        assert any("other municipalities" in n["en"] for n in det["notes"])
    else:
        assert any("keiner Gemeinde" in n["de"] for n in det["notes"])
        assert any("not linked unambiguously" in n["en"] for n in det["notes"])


def test_req15_collects_other_postal_votes_withholds_rates_and_allows_voters_above_entitled(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]))
    e = h.make_election(
        "landtagswahl-2022",
        kind="state",
        election_date=date(2022, 5, 8),
        units=(
            h.make_unit(
                "1",
                postal_mode=None,
                entitled=100,
                voters=140,
                invalid=0,
                valid=140,
                votes=((1, 80), (2, 60)),
                source_ref="f:row 2",
            ),
            h.make_unit(
                "2",
                postal_mode="included",
                entitled=200,
                voters=120,
                invalid=0,
                valid=120,
                votes=((1, 60), (2, 60)),
                source_ref="f:row 3",
            ),
        ),
        notes=(
            NoteRow(
                code="collects_other_postal_votes",
                message="District 1 holds postal votes beyond its own cards",
                source_ref="f:row 2",
            ),
        ),
    )
    data = _prep(h, (e,), pl)
    det = get_election(data, h.invented_ars, "landtagswahl-2022")
    _validate(wahlen_validator, "getElection", det)
    assert det["result"][0]["turnout"]["turnout_percent"] is None
    assert all(o["share_percent"] is None for o in det["result"][0]["options"])
    pa = next(p for p in det["places"] if p["slug"] == "a")
    pb = next(p for p in det["places"] if p["slug"] == "b")
    assert pa["basis"] == "unknown"
    assert pa["contests"][0]["turnout"]["turnout_percent"] is None
    assert all(o["share_percent"] is None for o in pa["contests"][0]["options"])
    assert pb["basis"] == "all"
    assert pb["contests"][0]["turnout"]["turnout_percent"] == 60.0
    assert any("Briefwahlstimmen anderer Gemeinden" in n["de"] for n in det["notes"])


def test_req15_mixed_election_kinds_filters_units_and_refuses_mismatched_unit(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    u_dc = SimpleNamespace(
        area_key=h.invented_ars,
        number="1",
        printed_name="Dorf 1",
        kind="ballot_box",
        postal_mode="included",
        source_ref="f:row 2",
        election_kind="district_council",
        contests=(
            SimpleNamespace(
                contest_kind="single",
                contest_position=1,
                turnout=TurnoutRow(
                    entitled=200,
                    entitled_with_card=10,
                    voters=100,
                    invalid=0,
                    valid=100,
                ),
                votes=(
                    SimpleNamespace(option_position=1, votes=60, printed_share=None),
                    SimpleNamespace(option_position=2, votes=40, printed_share=None),
                ),
                seats=None,
            ),
        ),
    )
    u_mc = SimpleNamespace(
        **{
            **u_dc.__dict__,
            "number": "99",
            "source_ref": "f:row 3",
            "election_kind": "municipal_council",
        }
    )
    fake_reading = SimpleNamespace(
        election=SimpleNamespace(kind=None, election_date=date(2018, 5, 6), year=2018, round=1),
        result_status="final",
        contests=(
            SimpleNamespace(
                kind="single",
                position=1,
                votes_per_voter=1,
                question=None,
                options=(
                    SimpleNamespace(
                        position=1,
                        printed_name="CDU",
                        printed_short="CDU",
                        kind="list",
                        source_column="CDU",
                    ),
                    SimpleNamespace(
                        position=2,
                        printed_name="SPD",
                        printed_short="SPD",
                        kind="list",
                        source_column="SPD",
                    ),
                ),
            ),
        ),
        units=(u_dc, u_mc),
        printed_totals=(),
        notes=(NoteRow(code="mixed_election_kinds", message="Mixed file"),),
    )
    el = reading_to_election_input(
        fake_reading,
        slug="kreiswahl-2018",
        kind="district_council",
        election_date=date(2018, 5, 6),
        round_no=1,
        title=BilingualText(de="Kreistagswahl 2018", en="County council election 2018"),
        sources=(h.make_source("sn-2018"),),
    )
    assert [u.number for u in el.units] == ["1"]
    data = _prep(h, (el,), pl)
    det = get_election(data, h.invented_ars, "kreiswahl-2018")
    _validate(wahlen_validator, "getElection", det)
    assert any("kreisfreien Städten" in n["de"] for n in det["notes"])

    bad_unit = UnitRow(
        area_key=h.invented_ars,
        number="1",
        printed_name="Dorf 1",
        kind="ballot_box",
        postal_mode="included",
        source_ref="f:row 2",
        election_kind="municipal_council",
        contests=el.units[0].contests,
    )
    bad_el = h.make_election(
        "kreiswahl-2018",
        kind="district_council",
        contests=el.contests,
        units=(bad_unit,),
    )
    with pytest.raises(CheckFailureError, match="election_kind"):
        run_election_checks(bad_el, places_config=pl, party_registry=REG)


@pytest.mark.parametrize(
    ("code", "expected_reason", "de_fragment"),
    [
        (
            "postal_voters_in_ballot_box_with_separate_postal",
            REASON_POSTAL_IN_BALLOT_BOX,
            "Briefwählerinnen und Briefwähler",
        ),
        (
            "area_key_district_mismatch",
            REASON_AREA_KEY_MISMATCH,
            "Gebietsschlüssel",
        ),
    ],
)
def test_req15_postal_in_ballot_box_and_area_key_mismatch_withhold_affected_place_comparison(
    code: str,
    expected_reason: BilingualText,
    de_fragment: str,
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]))
    e1 = h.make_election(
        "landtagswahl-2017",
        kind="state",
        election_date=date(2017, 5, 7),
        units=(
            h.make_unit("1", postal_mode="separate", source_ref="f1:r2"),
            h.make_unit("2", postal_mode="separate", source_ref="f1:r3"),
            h.make_unit(
                "001", kind="postal", postal_mode=None, entitled=0, with_card=0, source_ref="f1:r4"
            ),
        ),
    )
    e2 = h.make_election(
        "landtagswahl-2022",
        kind="state",
        election_date=date(2022, 5, 8),
        units=(
            h.make_unit("1", postal_mode="separate", source_ref="f2:r2"),
            h.make_unit("2", postal_mode="separate", source_ref="f2:r3"),
            h.make_unit(
                "001", kind="postal", postal_mode=None, entitled=0, with_card=0, source_ref="f2:r4"
            ),
        ),
        notes=(NoteRow(code=code, message="Flagged on unit 1", source_ref="f2:r2"),),
    )
    data = _prep(h, (e1, e2), pl)
    det = get_election(data, h.invented_ars, "landtagswahl-2022")
    pa_view = get_place(data, h.invented_ars, "a")
    pb_view = get_place(data, h.invented_ars, "b")
    for op, payload in (("getElection", det), ("getPlace", pa_view), ("getPlace", pb_view)):
        _validate(wahlen_validator, op, payload)

    assert any(de_fragment in n["de"] for n in det["notes"])
    pa = next(p for p in det["places"] if p["slug"] == "a")
    pb = next(p for p in det["places"] if p["slug"] == "b")
    assert pa["contests"][0]["options"][0]["comparison"]["with"] is None
    assert pa["contests"][0]["options"][0]["comparison"]["reason"] == expected_reason.to_dict()
    assert pb["contests"][0]["options"][0]["comparison"]["with"] == "landtagswahl-2017"

    pa_pts = next(s["points"] for s in pa_view["kinds"][0]["series"] if s["party"]["key"] == "cdu")
    pb_pts = next(s["points"] for s in pb_view["kinds"][0]["series"] if s["party"]["key"] == "cdu")
    assert pa_pts[1]["joined"] is False
    assert pa_pts[1]["break_reason"] == expected_reason.to_dict()
    assert pb_pts[1]["joined"] is True

    if code == "postal_voters_in_ballot_box_with_separate_postal":
        assert det["ballot_box_result"][0]["options"][0]["comparison"]["with"] is None
        assert (
            det["ballot_box_result"][0]["options"][0]["comparison"]["reason"]
            == expected_reason.to_dict()
        )
