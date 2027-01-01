"""Unit tests for the neutral ``Reading`` dataclasses and lossless JSON codec."""

from __future__ import annotations

import dataclasses
from datetime import date
from pathlib import Path

import pytest

from election_files import (
    SCHEMA_VERSION,
    AreaRef,
    Contest,
    DocumentMeta,
    ElectionMeta,
    Option,
    OptionSeat,
    OptionVote,
    Reading,
    ReadingNote,
    ReadingValidationError,
    SeatAllocation,
    Turnout,
    Unit,
    UnitContestResult,
    reading_from_dict,
    reading_from_json,
    reading_to_dict,
    reading_to_json,
)

pytestmark = pytest.mark.unit

SAMPLE_SHA = "a" * 64


def _sample_reading() -> Reading:
    return Reading(
        document=DocumentMeta(
            sha256=SAMPLE_SHA,
            filename="sample_archive.zip",
            publisher_url="https://example.invalid/elections/sample_archive.zip",
        ),
        election=ElectionMeta(
            kind="federal",
            election_date=date(2025, 2, 23),
            year=2025,
            round=1,
        ),
        result_status="final",
        contests=(
            Contest(
                kind="first_vote",
                position=1,
                votes_per_voter=1,
                options=(
                    Option(1, "candidate", "ALP", "ALP", "ALP - Erststimmen"),
                    Option(2, "group", "Übrige", "Übrige", "Übrige - Erststimmen"),
                ),
            ),
            Contest(
                kind="second_vote",
                position=2,
                options=(Option(1, "list", "ALP", "ALP", "ALP - Zweitstimmen"),),
            ),
        ),
        units=(
            Unit(
                area_key="990770042042",
                number="000001",
                printed_name="Rathaus Nord",
                kind="ballot_box",
                postal_mode="separate",
                source_ref="results.csv:line 6",
                areas=(
                    AreaRef("state", "99", "Testland"),
                    AreaRef("municipality", "990770042042", "Neuburg am See"),
                ),
                contests=(
                    UnitContestResult(
                        contest_kind="first_vote",
                        contest_position=1,
                        turnout=Turnout(
                            entitled=500,
                            entitled_without_card=420,
                            entitled_with_card=80,
                            entitled_added=0,
                            voters=350,
                            voters_with_card=3,
                            invalid=4,
                            valid=346,
                        ),
                        votes=(OptionVote(1, votes=340), OptionVote(2, votes=6)),
                    ),
                    UnitContestResult(
                        contest_kind="second_vote",
                        contest_position=2,
                        turnout=Turnout(entitled=500, voters=350, invalid=2, valid=348),
                        votes=(OptionVote(1, votes=348),),
                    ),
                ),
            ),
            Unit(
                area_key="990770042042",
                number="000901",
                printed_name=None,
                kind="postal",
                postal_mode=None,
                source_ref="results.csv:line 7",
                areas=(AreaRef("municipality", "990770042042", "Neuburg am See"),),
                contests=(
                    UnitContestResult(
                        contest_kind="second_vote",
                        contest_position=2,
                        turnout=Turnout(voters=75, valid=75),
                        votes=(OptionVote(1, votes=None, printed_share="100.00"),),
                    ),
                ),
            ),
        ),
        printed_totals=(
            Unit(
                area_key="990770042042",
                number="",
                printed_name=None,
                kind="total",
                postal_mode="included",
                source_ref="totals.csv:line 6",
                areas=(AreaRef("municipality", "990770042042", "Neuburg am See"),),
                contests=(
                    UnitContestResult(
                        contest_kind="first_vote",
                        contest_position=1,
                        turnout=Turnout(entitled=500, voters=425, valid=420),
                        votes=(OptionVote(1, votes=414), OptionVote(2, votes=6)),
                    ),
                ),
            ),
        ),
        notes=(
            ReadingNote(code="adjusted_figures", message="Adjusted.", source_ref="hinweise.pdf"),
        ),
    )


def test_lossless_json_round_trip() -> None:
    original = _sample_reading()
    encoded = reading_to_json(original)
    decoded = reading_from_json(encoded)
    assert decoded == original
    assert decoded.election.election_date == date(2025, 2, 23)
    assert decoded.units[0].contests[1].turnout.entitled_without_card is None
    assert decoded.units[1].postal_mode is None
    assert decoded.units[1].contests[0].votes[0].printed_share == "100.00"


def test_dataclasses_are_frozen() -> None:
    reading = _sample_reading()
    with pytest.raises(dataclasses.FrozenInstanceError):
        reading.result_status = "preliminary"  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        reading.units[0].number = "999"  # type: ignore[misc]


def test_unit_kind_and_postal_mode_invariants() -> None:
    with pytest.raises(ReadingValidationError, match="postal unit must have postal_mode=None"):
        Unit("99077042", "901", None, "postal", "included", "a.csv:line 2", (), ())
    # Contract allows postal_mode=None on ballot_box when columns do not decide it.
    unstated_bb = Unit("99077042", "001", None, "ballot_box", None, "a.csv:line 2", (), ())
    assert unstated_bb.postal_mode is None
    with pytest.raises(ReadingValidationError, match="ballot_box unit requires postal_mode"):
        Unit("99077042", "001", None, "ballot_box", "excluded", "a.csv:line 2", (), ())
    with pytest.raises(ReadingValidationError, match="total unit requires postal_mode"):
        Unit("99077042", "", None, "total", "separate", "a.csv:line 2", (), ())
    # Contract allows postal_mode=None on a total when the file does not state it (M1).
    unstated_total = Unit("99077042", "", None, "total", None, "a.csv:line 2", (), ())
    assert unstated_total.postal_mode is None

    # A Reading carrying a ballot_box or total with postal_mode=None MUST carry
    # a postal_mode_unstated note.
    unstated_bb = Unit("99077042", "001", None, "ballot_box", None, "a.csv:line 2", (), ())
    with pytest.raises(ReadingValidationError, match="postal_mode_unstated"):
        Reading(
            document=DocumentMeta(sha256=SAMPLE_SHA, filename="a.csv"),
            election=ElectionMeta(kind="state", year=2022),
            result_status="final",
            contests=(),
            units=(unstated_bb,),
        )
    ok = Reading(
        document=DocumentMeta(sha256=SAMPLE_SHA, filename="a.csv"),
        election=ElectionMeta(kind="state", year=2022),
        result_status="final",
        contests=(),
        units=(unstated_bb,),
        notes=(
            ReadingNote(
                code="postal_mode_unstated",
                message="columns do not decide it",
                source_ref="a.csv:line 2",
            ),
        ),
    )
    assert ok.units[0].postal_mode is None

    # L2: one postal_mode_unstated note excuses only the unit whose source_ref matches.
    second_bb = Unit("99077042", "002", None, "ballot_box", None, "a.csv:line 3", (), ())
    with pytest.raises(ReadingValidationError, match=r"a\.csv:line 3"):
        Reading(
            document=DocumentMeta(sha256=SAMPLE_SHA, filename="a.csv"),
            election=ElectionMeta(kind="state", year=2022),
            result_status="final",
            contests=(),
            units=(unstated_bb, second_bb),
            notes=(
                ReadingNote(
                    code="postal_mode_unstated",
                    message="columns do not decide it",
                    source_ref="a.csv:line 2",
                ),
            ),
        )
    ok_both = Reading(
        document=DocumentMeta(sha256=SAMPLE_SHA, filename="a.csv"),
        election=ElectionMeta(kind="state", year=2022),
        result_status="final",
        contests=(),
        units=(unstated_bb, second_bb),
        notes=(
            ReadingNote(
                code="postal_mode_unstated",
                message="columns do not decide it",
                source_ref="a.csv:line 2",
            ),
            ReadingNote(
                code="collects_other_postal_votes",
                message="collects postal votes from sister districts",
                source_ref="a.csv:line 3",
            ),
        ),
    )
    assert len(ok_both.units) == 2


def test_seats_and_unit_election_kind_round_trip_and_validation() -> None:
    seats = SeatAllocation(
        regular=23,
        awarded=25,
        options=(OptionSeat(option_position=1, women=3, men=8),),
    )
    unit = Unit(
        area_key="990770042042",
        number="",
        printed_name=None,
        kind="total",
        postal_mode="included",
        source_ref="Tabelle1:row 6",
        areas=(AreaRef("municipality", "990770042042", "Neuburg am See"),),
        contests=(
            UnitContestResult(
                contest_kind="single",
                contest_position=1,
                turnout=Turnout(
                    entitled=500,
                    voters=300,
                    voters_without_card=220,
                    voters_ballot_box_with_card=5,
                    voters_postal=75,
                    invalid=4,
                    valid=296,
                ),
                votes=(OptionVote(1, votes=296),),
                seats=seats,
            ),
        ),
        election_kind="municipal_council",
    )
    reading = Reading(
        document=DocumentMeta(sha256=SAMPLE_SHA, filename="table.xlsx"),
        election=ElectionMeta(kind=None, year=2023),
        result_status="final",
        contests=(Contest("single", 1, (Option(1, "list", "ALP", "ALP", "ALP"),)),),
        units=(),
        printed_totals=(unit,),
    )
    assert reading_from_json(reading_to_json(reading)) == reading

    with pytest.raises(ReadingValidationError, match="at least one of seats"):
        OptionSeat(option_position=1)
    with pytest.raises(ReadingValidationError, match=r"contradicts reading election\.kind"):
        Reading(
            document=DocumentMeta(sha256=SAMPLE_SHA, filename="mixed.xlsx"),
            election=ElectionMeta(kind="district_council"),
            result_status="final",
            contests=(Contest("single", 1, (Option(1, "list", "ALP", "ALP", "ALP"),)),),
            units=(unit,),
        )


def test_strict_type_validation_rejects_bool_as_int_and_bad_values() -> None:
    with pytest.raises(ReadingValidationError, match="must be int"):
        Turnout(entitled=True)
    with pytest.raises(ReadingValidationError, match="must be >= 0"):
        Turnout(voters=-1)
    with pytest.raises(ReadingValidationError, match="64 lowercase hex"):
        DocumentMeta(sha256="not-a-sha", filename="x.zip")
    with pytest.raises(ReadingValidationError, match="either votes or printed_share"):
        OptionVote(option_position=1, votes=None, printed_share=None)
    # Negative printed vote count is preserved verbatim in OptionVote for source glitches.
    neg = OptionVote(option_position=1, votes=-125)
    assert neg.votes == -125


def test_json_decoder_rejects_unknown_keys_bad_types_and_dangling_refs() -> None:
    payload = reading_to_dict(_sample_reading())
    assert SCHEMA_VERSION == 4
    assert payload["schema_version"] == 4
    old_ver = dict(payload, schema_version=2)
    with pytest.raises(ReadingValidationError, match="Unsupported schema_version"):
        reading_from_dict(old_ver)

    # Older v3 readings whose notes omit the four structured fields remain readable.
    v3_payload = dict(
        payload,
        schema_version=3,
        notes=[{"code": "adjusted_figures", "message": "Adjusted.", "source_ref": "hinweise.pdf"}],
    )
    decoded_v3 = reading_from_dict(v3_payload)
    assert decoded_v3.notes == (
        ReadingNote(code="adjusted_figures", message="Adjusted.", source_ref="hinweise.pdf"),
    )

    extra = dict(payload, unexpected=123)
    with pytest.raises(ReadingValidationError, match="unknown key"):
        reading_from_dict(extra)

    missing = dict(payload)
    del missing["notes"]
    with pytest.raises(ReadingValidationError, match="missing key"):
        reading_from_dict(missing)

    bad_bool = reading_to_dict(_sample_reading())
    bad_bool["units"][0]["contests"][0]["turnout"]["entitled"] = False
    with pytest.raises(ReadingValidationError, match="must be int"):
        reading_from_dict(bad_bool)

    bad_date = reading_to_dict(_sample_reading())
    bad_date["election"]["election_date"] = "23.02.2025"
    with pytest.raises(ReadingValidationError, match="ISO YYYY-MM-DD"):
        reading_from_dict(bad_date)

    dangling_opt = reading_to_dict(_sample_reading())
    dangling_opt["units"][0]["contests"][0]["votes"].append(
        {"option_position": 99, "votes": 1, "printed_share": None}
    )
    with pytest.raises(ReadingValidationError, match="unknown option_position 99"):
        reading_from_dict(dangling_opt)

    with pytest.raises(ReadingValidationError, match="Invalid reading JSON"):
        reading_from_json("{not json")


def test_municipality_part_and_supplied_area_key_validation() -> None:
    part = Unit(
        area_key="990770042042",
        number="",
        printed_name="Neuburg GW WK 1 bis 4",
        kind="municipality_part",
        postal_mode=None,
        source_ref="wahl.html:line 50",
        areas=(),
        contests=(),
        area_key_source="supplied",
    )
    with pytest.raises(ReadingValidationError, match="postal_mode_unstated"):
        Reading(
            document=DocumentMeta(sha256=SAMPLE_SHA, filename="wahl.html"),
            election=ElectionMeta(kind="district_council", year=2013),
            result_status="final",
            contests=(),
            units=(part,),
            notes=(ReadingNote("source_remark", "Area key supplied by caller."),),
        )
    with pytest.raises(ReadingValidationError, match="supplied area key"):
        Reading(
            document=DocumentMeta(sha256=SAMPLE_SHA, filename="wahl.html"),
            election=ElectionMeta(kind="district_council", year=2013),
            result_status="final",
            contests=(),
            units=(part,),
            notes=(ReadingNote("postal_mode_unstated", "Not stated.", "wahl.html:line 50"),),
        )
    ok = Reading(
        document=DocumentMeta(sha256=SAMPLE_SHA, filename="wahl.html"),
        election=ElectionMeta(kind="district_council", year=2013),
        result_status="final",
        contests=(),
        units=(part,),
        notes=(
            ReadingNote("source_remark", "Area key supplied by caller."),
            ReadingNote("postal_mode_unstated", "Not stated.", "wahl.html:line 50"),
        ),
    )
    assert reading_from_json(reading_to_json(ok)) == ok


def test_package_never_imports_pickle() -> None:
    src_dir = Path(__file__).resolve().parents[2] / "src" / "election_files"
    for py_file in sorted(src_dir.rglob("*.py")):
        source = py_file.read_text(encoding="utf-8")
        assert "import pickle" not in source
        assert "from pickle" not in source
