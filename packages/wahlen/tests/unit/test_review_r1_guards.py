"""Mutation-guard tests for ``review_1.md`` M2 and M3."""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from malenter.instance import InstanceConfigError
from wahlen.answers import get_election, get_place, list_places, prepare_wahlen_data
from wahlen.checks import AcceptedCheck, AcceptedDifference, CheckFailureError, run_election_checks
from wahlen.freeze import SourceHashMismatchError, load_election_inputs_from_archive
from wahlen.instance import load_elections_instance
from wahlen.math_rules import REASON_AREA_KEY_MISMATCH
from wahlen.model import (
    BilingualText,
    ContestRow,
    NoteRow,
    OptionSeatRow,
    ReadingContradictionError,
    SeatAllocationRow,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
    reading_to_election_input,
)
from wahlen.parties import load_party_registry
from wahlen.places import parse_places_config
from wahlen.seats import extract_election_seats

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


# --- M2: Partial acceptance never hides an undeclared difference ---


def test_m2_acceptance_of_one_difference_does_not_hide_another(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]))
    p_u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 60), (2, 40)),
    )
    p_u2 = h.make_unit(
        "2",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 50), (2, 50)),
    )
    s_u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 61), (2, 39)),
    )
    s_u2 = h.make_unit(
        "2",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 49), (2, 51)),
    )
    primary = h.make_election(
        "w1", units=(p_u1, p_u2), second_sources=(h.make_election("w1", units=(s_u1, s_u2)),)
    )
    partial_acc = (
        AcceptedCheck(
            election="w1",
            check="second_source",
            reason=BilingualText("Only unit 1 accepted", "Only unit 1 accepted"),
            differences=(
                AcceptedDifference("unit 1", "second_vote", "cdu", 60, 61),
                AcceptedDifference("unit 1", "second_vote", "spd", 40, 39),
            ),
        ),
    )
    with pytest.raises(CheckFailureError) as exc_info:
        run_election_checks(
            primary, places_config=pl, party_registry=REG, accepted_checks=partial_acc
        )
    assert "unit 2" in str(exc_info.value)


# --- M3: Guard every single rule listed in review_1.md M3 ---


def test_m3_second_source_catches_postal_mismatch_missing_unit_invalid_and_one_sided_party(
    helpers: Any,
) -> None:
    h = helpers
    pl_one = _places(("a", ["1"]))
    pl_two = _places(("a", ["1"]), ("b", ["2"]))

    # 1. Wrong figure in renumbered postal district (901/902 vs 001/002)
    p_bb = h.make_unit(
        "1",
        postal_mode="separate",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 60), (2, 40)),
    )
    p_po1 = h.make_unit(
        "901",
        kind="postal",
        postal_mode=None,
        entitled=0,
        with_card=0,
        voters=30,
        invalid=0,
        valid=30,
        votes=((1, 15), (2, 15)),
    )
    s_po1 = h.make_unit(
        "001",
        kind="postal",
        postal_mode=None,
        entitled=0,
        with_card=0,
        voters=30,
        invalid=0,
        valid=30,
        votes=((1, 16), (2, 14)),
    )
    el_postal_bad = h.make_election(
        "w1",
        units=(p_bb, p_po1),
        second_sources=(h.make_election("w1", units=(p_bb, s_po1)),),
    )
    with pytest.raises(CheckFailureError, match=r"postal 901/001.*primary 15 != second 16"):
        run_election_checks(el_postal_bad, places_config=pl_one, party_registry=REG)

    # 2. Different sets of polling districts (unit 2 missing in second source)
    u2 = h.make_unit(
        "2",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 50), (2, 50)),
    )
    u1_inc = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 60), (2, 40)),
    )
    el_missing_unit = h.make_election(
        "w1", units=(u1_inc, u2), second_sources=(h.make_election("w1", units=(u1_inc,)),)
    )
    with pytest.raises(CheckFailureError, match="polling district sets differ"):
        run_election_checks(el_missing_unit, places_config=pl_two, party_registry=REG)

    # 3. Differing invalid votes caught even when valid and party votes match
    u1_inv_p = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=102,
        invalid=2,
        valid=100,
        votes=((1, 60), (2, 40)),
    )
    u1_inv_s = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=103,
        invalid=3,
        valid=100,
        votes=((1, 60), (2, 40)),
    )
    el_inv = h.make_election(
        "w1", units=(u1_inv_p,), second_sources=(h.make_election("w1", units=(u1_inv_s,)),)
    )
    with pytest.raises(CheckFailureError, match=r"invalid: primary 2 != second 3"):
        run_election_checks(el_inv, places_config=pl_one, party_registry=REG)

    # 4. Party with nonzero votes in ONLY primary or ONLY second (both complete ballots)
    c_cdu_spd = ContestRow(
        kind="second_vote", position=1, options=(h.make_option(1, "CDU"), h.make_option(2, "SPD"))
    )
    c_cdu_fdp = ContestRow(
        kind="second_vote", position=1, options=(h.make_option(1, "CDU"), h.make_option(2, "FDP"))
    )
    el_one_side_a = h.make_election(
        "w1",
        contests=(c_cdu_spd,),
        units=(u1_inc,),
        second_sources=(h.make_election("w1", contests=(c_cdu_fdp,), units=(u1_inc,)),),
    )
    with pytest.raises(CheckFailureError) as exc_a:
        run_election_checks(el_one_side_a, places_config=pl_one, party_registry=REG)
    msg_a = str(exc_a.value)
    assert "spd: primary 40 != second 0" in msg_a
    assert "fdp: primary 0 != second 40" in msg_a


def test_m3_second_source_not_compared_for_no_shared_contest_and_joint_postal(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    u_sv = h.make_unit("1", contest_kind="second_vote", postal_mode="included")
    u_fv = h.make_unit("1", contest_kind="first_vote", postal_mode="included")

    # 5. No shared contest kind -> not_compared with reason (never omitted)
    el_noshare = h.make_election(
        "w1",
        contests=(
            ContestRow(
                kind="second_vote",
                position=1,
                options=(h.make_option(1, "CDU"), h.make_option(2, "SPD")),
            ),
        ),
        units=(u_sv,),
        second_sources=(
            h.make_election(
                "w1",
                contests=(
                    ContestRow(
                        kind="first_vote",
                        position=1,
                        options=(h.make_option(1, "CDU"), h.make_option(2, "SPD")),
                    ),
                ),
                units=(u_fv,),
            ),
        ),
    )
    checks_ns = run_election_checks(el_noshare, places_config=pl, party_registry=REG)
    sec_ns = next(c for c in checks_ns if c.name == "second_source")
    assert sec_ns.passed is None and sec_ns.status == "not_compared"
    assert sec_ns.note is not None and "no shared contest kind" in sec_ns.note

    # 6. Joint postal district note -> not_compared (not passed)
    el_jp = h.make_election(
        "w1",
        units=(u_sv,),
        notes=(NoteRow(code="joint_postal_district", message="Joint postal"),),
        second_sources=(h.make_election("w1", units=(u_sv,)),),
    )
    checks_jp = run_election_checks(el_jp, places_config=pl, party_registry=REG)
    sec_jp = next(c for c in checks_jp if c.name == "second_source")
    assert sec_jp.passed is None and sec_jp.status == "not_compared"
    assert sec_jp.note is not None and "joint" in sec_jp.note.lower()


def test_m3_companion_sha256_tampering_and_votes_per_voter_validation(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
) -> None:
    h = helpers
    archive = tmp_path / "archive"
    archive.mkdir()
    csv_file = archive / "data.csv"
    comp_file = archive / "comp.xlsx"
    csv_file.write_text("a;b\n1;2\n", encoding="utf-8")
    comp_file.write_bytes(b"fake-xlsx-bytes")
    sha_csv = hashlib.sha256(csv_file.read_bytes()).hexdigest()
    wrong_comp_sha = "0" * 64

    inst = tmp_path / "muni"
    (inst / "elections").mkdir(parents=True)
    (inst / "instance.toml").write_text(
        f'[area]\nars = "{h.invented_ars}"\nname = "Musterhausen"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        '[[place]]\nslug = "a"\nname = "A"\n[[place.units]]\n'
        'elections = { from = 2000-01-01 }\nnumbers = ["1"]\nevidence = { de = "B", en = "E" }\n',
        encoding="utf-8",
    )

    # 7. Tampered companion_sha256 raises SourceHashMismatchError
    (inst / "elections" / "sources.toml").write_text(
        f"""
[[election]]
slug = "gemeindewahl-2023"
kind = "municipal_council"
date = 2023-05-14
round = 1
title = {{ de = "GW 2023", en = "MC 2023" }}

[[election.source]]
id = "s1"
format = "wahlen_sh_csv"
file = "data.csv"
companion = "comp.xlsx"
companion_sha256 = "{wrong_comp_sha}"
publisher = "Pub"
title = "GW"
official_url = "https://example.invalid/data.csv"
sha256 = "{sha_csv}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"
""",
        encoding="utf-8",
    )
    cfg = load_elections_instance(inst, catalogue_dir=empty_catalogue)
    with pytest.raises(SourceHashMismatchError, match="SHA-256 mismatch"):
        load_election_inputs_from_archive(cfg, archive)

    # 8a. votes_per_voter without votes_per_voter_source or note is refused by sources.toml parser
    (inst / "elections" / "sources.toml").write_text(
        f"""
[[election]]
slug = "gemeindewahl-2023"
kind = "municipal_council"
date = 2023-05-14
round = 1
title = {{ de = "GW 2023", en = "MC 2023" }}
votes_per_voter = 3

[[election.source]]
id = "s1"
format = "federal_zip"
file = "data.zip"
publisher = "Pub"
title = "GW"
official_url = "https://example.invalid/data.zip"
sha256 = "{sha_csv}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match="votes_per_voter_source"):
        load_elections_instance(inst, catalogue_dir=empty_catalogue)

    # 8b. File votes_per_voter contradicting declared votes_per_voter raises ReadingContradictionError
    fake_reading = SimpleNamespace(
        election=SimpleNamespace(
            kind="municipal_council", election_date=date(2023, 5, 14), year=2023, round=1
        ),
        result_status="final",
        contests=(
            SimpleNamespace(
                kind="single", position=1, votes_per_voter=1, question=None, options=()
            ),
        ),
        units=(),
        printed_totals=(),
        notes=(),
    )
    with pytest.raises(ReadingContradictionError, match="votes_per_voter"):
        reading_to_election_input(
            fake_reading,
            slug="gemeindewahl-2023",
            kind="municipal_council",
            election_date=date(2023, 5, 14),
            round_no=1,
            title=BilingualText(de="GW", en="MC"),
            sources=(h.make_source("s1"),),
            votes_per_voter=3,
        )


def test_m3_seat_sum_mismatch_instance_note_prev_refusal_and_flagged_unit_shares(
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]))

    # 9. Printed seat groups not summing to awarded raises ValueError
    opts = (h.make_option(1, "CDU"), h.make_option(2, "SPD"))
    bad_seats = SeatAllocationRow(
        regular=10,
        awarded=10,
        options=(
            OptionSeatRow(option_position=1, seats=None, women=2, men=3),  # 5
            OptionSeatRow(option_position=2, seats=None, women=1, men=2),  # 3 -> sum 8 != 10
        ),
    )
    unit_seats = UnitRow(
        area_key=h.invented_ars,
        number="",
        printed_name=None,
        kind="total",
        postal_mode="included",
        source_ref="m:r2",
        contests=(
            UnitContestRow(
                contest_kind="single",
                contest_position=1,
                turnout=TurnoutRow(entitled=200, voters=100, invalid=0, valid=100),
                votes=(VoteRow(1, 60), VoteRow(2, 40)),
                seats=bad_seats,
            ),
        ),
    )
    el_bad_seats = h.make_election(
        "gw-2018",
        kind="municipal_council",
        contests=(ContestRow(kind="single", position=1, options=opts),),
        printed_totals=(unit_seats,),
    )
    with pytest.raises(ValueError, match="does not equal printed awarded seats"):
        extract_election_seats(el_bad_seats, {("single", 1, 1): "cdu", ("single", 1, 2): "spd"})

    # 10. Instance custom note reaches ElectionDetail.notes verbatim (distinct from default county note)
    custom_note = BilingualText(
        de="Spezifischer Hinweis aus sources.toml für Ostholstein.",
        en="Specific note from sources.toml for Ostholstein.",
    )
    u_kw = h.make_unit("1", contest_kind="single", postal_mode="included")
    el_kw = reading_to_election_input(
        SimpleNamespace(
            election=SimpleNamespace(
                kind="district_council", election_date=date(2018, 5, 6), year=2018, round=1
            ),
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
            units=(u_kw,),
            printed_totals=(),
            notes=(),
        ),
        slug="kw-2018",
        kind="district_council",
        election_date=date(2018, 5, 6),
        round_no=1,
        title=BilingualText(de="KW 2018", en="CC 2018"),
        sources=(h.make_source("s1"),),
        reader_notes=(custom_note,),
    )
    data_kw = prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=(el_kw,),
        places_config=pl,
        party_registry=REG,
    )
    det_kw = get_election(data_kw, h.invented_ars, "kw-2018")
    assert det_kw["notes"] == [custom_note.to_dict()]

    # 11. Refusal on previous election breaks comparison AND marks next membership non-comparable
    e1 = h.make_election(
        "ltw-2017",
        kind="state",
        election_date=date(2017, 5, 7),
        units=(h.make_unit("1", postal_mode="included", source_ref="f1:r2"),),
        notes=(NoteRow(code="area_key_district_mismatch", message="Mismatch", source_ref="f1:r2"),),
    )
    e2 = h.make_election(
        "ltw-2022",
        kind="state",
        election_date=date(2022, 5, 8),
        units=(h.make_unit("1", postal_mode="included", source_ref="f2:r2"),),
    )
    data_prev = prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=(e1, e2),
        places_config=pl,
        party_registry=REG,
    )
    det_e2 = get_election(data_prev, h.invented_ars, "ltw-2022")
    assert det_e2["places"][0]["contests"][0]["options"][0]["comparison"]["with"] is None
    assert (
        det_e2["places"][0]["contests"][0]["options"][0]["comparison"]["reason"]
        == REASON_AREA_KEY_MISMATCH.to_dict()
    )
    pl_list = list_places(data_prev, h.invented_ars)
    m_e2 = next(m for m in pl_list["places"][0]["membership"] if m["election"] == "ltw-2022")
    assert m_e2["comparable"] is False
    assert m_e2["break_reason"] == REASON_AREA_KEY_MISMATCH.to_dict()
    p_view = get_place(data_prev, h.invented_ars, "a")
    cdu_pts = next(s["points"] for s in p_view["kinds"][0]["series"] if s["party"]["key"] == "cdu")
    assert cdu_pts[1]["joined"] is False

    # 12. Flagged unit itself (collects_other_postal_votes) has share_percent=None in detail['units']
    e_copv = h.make_election(
        "ltw-2022",
        kind="state",
        election_date=date(2022, 5, 8),
        units=(
            h.make_unit(
                "1",
                postal_mode=None,
                entitled=100,
                voters=130,
                invalid=0,
                valid=130,
                votes=((1, 70), (2, 60)),
                source_ref="f:r2",
            ),
        ),
        notes=(
            NoteRow(
                code="collects_other_postal_votes", message="Foreign postal", source_ref="f:r2"
            ),
        ),
    )
    data_copv = prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=(e_copv,),
        places_config=pl,
        party_registry=REG,
    )
    det_copv = get_election(data_copv, h.invented_ars, "ltw-2022")
    u_out = det_copv["units"][0]
    assert u_out["basis"] == "unknown"
    assert u_out["contests"][0]["turnout"]["turnout_percent"] is None
    assert all(o["share_percent"] is None for o in u_out["contests"][0]["options"])
