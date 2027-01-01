"""Failing-first reproduction tests for review-2 findings M1, M2, L1 and L2."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen.answers import get_election, get_history, prepare_wahlen_data
from wahlen.checks import CheckFailureError, run_election_checks
from wahlen.instance import _parse_checks_toml
from wahlen.math_rules import REASON_UNKNOWN_BASIS
from wahlen.model import ContestRow, NoteRow, TurnoutRow, UnitContestRow, UnitRow, VoteRow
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


def _prep(h: Any, elections: tuple[Any, ...], pl: Any, **kwargs: Any) -> Any:
    return prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=elections,
        places_config=pl,
        party_registry=REG,
        **kwargs,
    )


# --- M1: Districts with unstated postal_mode=None must resolve to basis="unknown" ---


@pytest.mark.parametrize(
    ("case_name", "modes", "with_postal"),
    [
        ("all_unstated", (None,), False),
        ("mixed_included_and_unstated", ("included", "included", None, "included"), False),
        ("mixed_separate_and_unstated", ("separate", None), True),
    ],
)
def test_m1_unstated_postal_mode_gives_unknown_basis_no_bb_and_reader_note(
    case_name: str,
    modes: tuple[Any, ...],
    with_postal: bool,
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    _ = case_name
    h = helpers
    pl = _places(*((f"p{i}", [str(i)]) for i in range(1, len(modes) + 1)))
    units: list[UnitRow] = [
        h.make_unit(
            str(i),
            postal_mode=mode,
            entitled=200,
            voters=120,
            invalid=2,
            valid=118,
            votes=((1, 60), (2, 58)),
        )
        for i, mode in enumerate(modes, start=1)
    ]
    if with_postal:
        units.append(
            h.make_unit(
                "901",
                kind="postal",
                postal_mode=None,
                entitled=0,
                with_card=0,
                voters=40,
                invalid=0,
                valid=40,
                votes=((1, 22), (2, 18)),
            )
        )
    el = h.make_election(
        "landtagswahl-2022",
        kind="state",
        election_date=date(2022, 5, 8),
        units=tuple(units),
        notes=(NoteRow("postal_mode_unstated", "Postal mode not stated.", units[-1].source_ref),),
    )
    det = get_election(_prep(h, (el,), pl), h.invented_ars, "landtagswahl-2022")
    wahlen_validator.validate("getElection", "/test/getElection", det)

    t = det["result"][0]["turnout"]
    assert t["basis"] == "unknown"
    assert t["turnout_percent"] is None
    assert t["ballot_box_percent"] is None
    assert det["ballot_box_result"] == []
    notes = det.get("notes", [])
    assert notes, "Expected a bilingual reader note when a district has unstated postal_mode"
    assert any("briefwahl" in n["de"].lower() and "postal" in n["en"].lower() for n in notes)


def test_m1_two_unstated_elections_are_not_compared_and_not_joined(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("dorf", ["1"]))
    e17 = h.make_election(
        "landtagswahl-2017",
        kind="state",
        election_date=date(2017, 5, 7),
        units=(
            h.make_unit(
                "1",
                postal_mode=None,
                entitled=200,
                voters=120,
                invalid=0,
                valid=120,
                votes=((1, 50), (2, 70)),
            ),
        ),
    )
    e22 = h.make_election(
        "landtagswahl-2022",
        kind="state",
        election_date=date(2022, 5, 8),
        units=(
            h.make_unit(
                "1",
                postal_mode=None,
                entitled=200,
                voters=130,
                invalid=0,
                valid=130,
                votes=((1, 75), (2, 55)),
            ),
        ),
    )
    data = _prep(h, (e17, e22), pl)
    d22 = get_election(data, h.invented_ars, "landtagswahl-2022")
    hist = get_history(data, h.invented_ars, "state")
    wahlen_validator.validate("getElection", "/test/getElection", d22)
    wahlen_validator.validate("getHistory", "/test/getHistory", hist)

    assert d22["result"][0]["turnout"]["basis"] == "unknown"
    assert d22["ballot_box_result"] == []
    comp = d22["result"][0]["options"][0]["comparison"]
    assert comp["with"] is None
    assert comp["reason"] == REASON_UNKNOWN_BASIS.to_dict()

    cdu_pts = next(s["points"] for s in hist["series"] if s["party"]["key"] == "cdu")
    assert [p["basis"] for p in cdu_pts] == ["unknown", "unknown"]
    assert [p["joined"] for p in cdu_pts] == [False, False]
    assert cdu_pts[1]["break_reason"] == REASON_UNKNOWN_BASIS.to_dict()


# --- M2: Partial second-source comparisons must state uncompared parties, figures and level ---


def test_m2_second_source_turnout_only_names_uncompared_parties_and_level(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=120,
        invalid=2,
        valid=118,
        votes=((1, 60), (2, 58)),
    )
    sec_tot = h.make_unit(
        "",
        kind="total",
        postal_mode="included",
        entitled=200,
        voters=120,
        invalid=2,
        valid=118,
        votes=(),
    )
    second = h.make_election("w1", units=(sec_tot,))
    primary = h.make_election("w1", units=(u1,), second_sources=(second,))
    checks = run_election_checks(primary, places_config=pl, party_registry=REG)
    sec = next(c for c in checks if c.name == "second_source")
    assert sec.passed is True
    assert sec.note is not None
    assert "cdu" in sec.note and "spd" in sec.note
    assert "overall result" in sec.note.lower() and "district" in sec.note.lower()


def test_m2_second_source_missing_one_party_names_it(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=120,
        invalid=2,
        valid=118,
        votes=((1, 60), (2, 58)),
    )
    sec_u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=120,
        invalid=2,
        valid=118,
        votes=((1, 60),),
    )
    second = h.make_election("w1", units=(sec_u1,))
    primary = h.make_election("w1", units=(u1,), second_sources=(second,))
    checks = run_election_checks(primary, places_config=pl, party_registry=REG)
    sec = next(c for c in checks if c.name == "second_source")
    assert sec.passed is True
    assert sec.note is not None
    assert "spd" in sec.note
    assert "cdu" not in sec.note


def test_m2_second_source_total_only_vs_districts_names_level(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]))
    p_u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=100,
        voters=60,
        invalid=1,
        valid=59,
        votes=((1, 30), (2, 29)),
    )
    p_u2 = h.make_unit(
        "2",
        postal_mode="included",
        entitled=100,
        voters=60,
        invalid=1,
        valid=59,
        votes=((1, 30), (2, 29)),
    )
    s_tot = h.make_unit(
        "",
        kind="total",
        postal_mode="included",
        entitled=200,
        voters=120,
        invalid=2,
        valid=118,
        votes=((1, 60), (2, 58)),
    )
    second = h.make_election("w1", units=(s_tot,))
    primary = h.make_election("w1", units=(p_u1, p_u2), second_sources=(second,))
    checks = run_election_checks(primary, places_config=pl, party_registry=REG)
    sec = next(c for c in checks if c.name == "second_source")
    assert sec.passed is True
    assert sec.note is not None
    assert "overall result" in sec.note.lower()
    assert "district" in sec.note.lower()


def test_m2_second_source_missing_turnout_figure_names_figure(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    p_u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=120,
        invalid=2,
        valid=118,
        votes=((1, 60), (2, 58)),
    )
    s_u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=120,
        invalid=None,
        valid=118,
        votes=((1, 60), (2, 58)),
    )
    second = h.make_election("w1", units=(s_u1,))
    primary = h.make_election("w1", units=(p_u1,), second_sources=(second,))
    checks = run_election_checks(primary, places_config=pl, party_registry=REG)
    sec = next(c for c in checks if c.name == "second_source")
    assert sec.passed is True
    assert sec.note is not None
    assert "invalid" in sec.note


# --- L1: checks.toml accepts a missing district (unit_set) with its reason ---


def test_l1_unit_missing_in_second_source_can_be_accepted_by_checks_toml(
    tmp_path: Path,
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]))
    p_u1 = h.make_unit("1", postal_mode="included")
    p_u2 = h.make_unit("2", postal_mode="included")
    s_u1 = h.make_unit("1", postal_mode="included")
    second = h.make_election("w1", units=(s_u1,))
    primary = h.make_election("w1", units=(p_u1, p_u2), second_sources=(second,))

    checks_toml = tmp_path / "checks.toml"
    checks_toml.write_text(
        """
[[accepted]]
election = "w1"
check = "second_source"
reason = { de = "Der Sonderbezirk 2 fehlt in der Zweitquelle.", en = "Special district 2 is absent from the second source." }

[[accepted.difference]]
unit = "units"
contest = "second_vote"
field = "unit_set"
primary = "2"
second = "none"
""".strip()
        + "\n",
        encoding="utf-8",
    )
    accepted = _parse_checks_toml(checks_toml)
    checks = run_election_checks(
        primary,
        places_config=pl,
        party_registry=REG,
        accepted_checks=accepted,
    )
    sec = next(c for c in checks if c.name == "second_source")
    assert sec.passed is False
    assert sec.note is not None
    assert "Special district 2 is absent" in sec.note


# --- L2: Contests in second_source are matched by (kind, position) ---


def test_l2_second_source_compares_all_questions_by_kind_and_position(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    q1 = ContestRow(
        kind="question",
        position=1,
        question="Question 1?",
        options=(
            h.make_option(1, "Ja", kind="answer"),
            h.make_option(2, "Nein", kind="answer"),
        ),
    )
    q2 = ContestRow(
        kind="question",
        position=2,
        question="Question 2?",
        options=(
            h.make_option(1, "Ja", kind="answer"),
            h.make_option(2, "Nein", kind="answer"),
        ),
    )
    p_unit = UnitRow(
        area_key=h.invented_ars,
        number="1",
        printed_name="Dorf 1",
        kind="ballot_box",
        postal_mode="included",
        source_ref="p:r1",
        contests=(
            UnitContestRow(
                contest_kind="question",
                contest_position=1,
                turnout=TurnoutRow(entitled=200, voters=100, invalid=0, valid=100),
                votes=(VoteRow(1, 60), VoteRow(2, 40)),
            ),
            UnitContestRow(
                contest_kind="question",
                contest_position=2,
                turnout=TurnoutRow(entitled=200, voters=100, invalid=0, valid=100),
                votes=(VoteRow(1, 50), VoteRow(2, 50)),
            ),
        ),
    )
    s_unit = UnitRow(
        area_key=h.invented_ars,
        number="1",
        printed_name="Dorf 1",
        kind="ballot_box",
        postal_mode="included",
        source_ref="s:r1",
        contests=(
            UnitContestRow(
                contest_kind="question",
                contest_position=1,
                turnout=TurnoutRow(entitled=200, voters=100, invalid=0, valid=100),
                votes=(VoteRow(1, 10), VoteRow(2, 90)),
            ),
            UnitContestRow(
                contest_kind="question",
                contest_position=2,
                turnout=TurnoutRow(entitled=200, voters=100, invalid=0, valid=100),
                votes=(VoteRow(1, 50), VoteRow(2, 50)),
            ),
        ),
    )
    second = h.make_election(
        "buergerentscheid-2024",
        kind="municipal_referendum",
        contests=(q1, q2),
        units=(s_unit,),
    )
    primary = h.make_election(
        "buergerentscheid-2024",
        kind="municipal_referendum",
        contests=(q1, q2),
        units=(p_unit,),
        second_sources=(second,),
    )
    with pytest.raises(CheckFailureError) as exc_info:
        run_election_checks(primary, places_config=pl, party_registry=REG)
    assert "second_source" in str(exc_info.value)
    assert "question#1" in str(exc_info.value)
