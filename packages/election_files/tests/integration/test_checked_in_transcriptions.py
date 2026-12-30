"""The transcriptions in this repository load, without the archives they were read from."""

import json
from pathlib import Path
from typing import Any

import pytest

from election_files import ElectionFileError, read_report_transcription

pytestmark = pytest.mark.integration

_TRANSCRIPTIONS = (
    Path(__file__).parents[4] / "instances" / "malente" / "elections" / "transcriptions"
)


def _load(name: str) -> Any:
    return json.loads((_TRANSCRIPTIONS / f"{name}.json").read_text(encoding="utf-8"))


def _write(folder: Path, document: Any) -> Path:
    file = folder / "changed.json"
    file.write_text(json.dumps(document), encoding="utf-8")
    return file


@pytest.mark.parametrize("file", sorted(_TRANSCRIPTIONS.glob("*.json")), ids=lambda f: f.stem)
def test_every_checked_in_transcription_loads(file: Path) -> None:
    assert read_report_transcription(file).contests


def test_the_transcriptions_are_found() -> None:
    assert list(_TRANSCRIPTIONS.glob("*.json"))


def test_direct_seat_on_an_option_without_seats_is_refused(tmp_path: Path) -> None:
    document = _load("gemeindewahl-1982")
    row = document["contests"][0]["rows"][0]
    row["direct_seats"]["SPD"] = None
    row["missing"]["SPD"] = "Printed as '7/'."
    row["direct_seats"]["GRL"] = 1
    with pytest.raises(ElectionFileError, match="option without seats"):
        read_report_transcription(_write(tmp_path, document))


def test_explained_gap_in_the_postal_district_row_loads(tmp_path: Path) -> None:
    document = _load("europawahl-1984")
    contest = document["contests"][0]
    row = contest["rows"][1]
    assert row["row_kind"] == "amt_total"
    column = next(h["column"] for h in contest["headings"] if h["role"] == "invalid")
    row["counts"][column] = None
    row["printed_percents"].pop(column, None)
    row["missing"] = {column: "Not legible in the scan."}
    assert read_report_transcription(_write(tmp_path, document)).contests


def test_reason_for_a_missing_direct_seat_reaches_the_notes() -> None:
    result = read_report_transcription(_TRANSCRIPTIONS / "gemeindewahl-1982.json")
    assert any("Printed as '4/'" in note.message for note in result.notes)
