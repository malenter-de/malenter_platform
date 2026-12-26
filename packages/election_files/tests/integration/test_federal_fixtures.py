"""Integration tests for all five invented federal election forms and the CLI."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from election_files import (
    Turnout,
    read_federal_zip,
    reading_from_json,
    reading_to_json,
)
from election_files.cli import main as cli_main

pytestmark = pytest.mark.integration

INVENTED_ARS = "990770042042"
INVENTED_AGS = "99077042"
INVENTED_KEY11 = "99077000042"
NEIGHBOUR_ARS = "990770099099"
MakeZip = Callable[[str, dict[str, bytes]], Path]


def test_form_1983_municipality_first_votes_notes_and_key_filtering(form_1983_zip: Path) -> None:
    reading = read_federal_zip(form_1983_zip, key=INVENTED_ARS)

    assert reading.election.kind == "federal"
    assert reading.election.year == 1983
    assert reading.election.election_date is None
    assert reading.result_status == "final"
    assert [c.kind for c in reading.contests] == ["first_vote", "second_vote"]

    # Second votes are polling/postal districts; first votes are printed totals only.
    assert len(reading.units) == 3
    assert [(u.number, u.kind, u.postal_mode) for u in reading.units] == [
        ("000010", "ballot_box", "separate"),
        ("000020", "ballot_box", "separate"),
        ("999990", "postal", None),
    ]
    assert len(reading.printed_totals) == 2
    assert [(u.number, u.kind, u.postal_mode) for u in reading.printed_totals] == [
        ("", "total", "excluded"),
        ("", "postal", None),
    ]

    # Absent A1/A3/B1 columns stay None (never 0).
    t0 = reading.units[0].contests[0].turnout
    assert t0.entitled == 260
    assert t0.entitled_with_card == 32
    assert t0.entitled_without_card is None
    assert t0.entitled_added is None
    assert t0.voters_with_card is None

    # Leitband area names attached.
    areas = {a.level: a.name for a in reading.units[0].areas}
    assert areas["municipality"] == "NEUBURG AM SEE"
    assert areas["district"] == "SEELANDKREIS (901)"
    assert areas["federal_constituency"] == "SEELAND - NORD"

    # Data-description remark on adjusted figures carried as a note.
    assert any(
        n.code == "adjusted_figures" and "rechnerischen Methoden" in n.message
        for n in reading.notes
    )
    assert reading_from_json(reading_to_json(reading)) == reading

    # Without key: returns both Neuburg am See and Altdorf.
    all_reading = read_federal_zip(form_1983_zip, key=None)
    assert {u.area_key for u in all_reading.units} == {INVENTED_AGS, "99077099"}


def test_form_1990_combined_vg_column_and_duplicate_district_numbers(form_1990_zip: Path) -> None:
    reading = read_federal_zip(form_1990_zip, key=INVENTED_KEY11)

    assert reading.election.kind == "federal"
    assert reading.election.year == 1990
    assert reading.result_status == "final"

    # Both 100000 ballot-box rows stay apart with their own line numbers; nothing renumbered.
    ballot_boxes = [u for u in reading.units if u.kind == "ballot_box"]
    assert [u.number for u in ballot_boxes] == ["100000", "100000"]
    assert ballot_boxes[0].source_ref != ballot_boxes[1].source_ref
    assert ballot_boxes[0].contests[0].turnout == Turnout(
        entitled=310,
        entitled_without_card=267,
        entitled_with_card=40,
        entitled_added=3,
        voters=215,
        voters_with_card=11,
        invalid=2,
        valid=213,
    )
    assert ballot_boxes[1].contests[0].turnout.entitled == 290
    postal = next(u for u in reading.units if u.kind == "postal")
    assert postal.contests[0].turnout == Turnout(
        entitled=0,
        entitled_without_card=0,
        entitled_with_card=0,
        entitled_added=0,
        voters=75,
        voters_with_card=75,
        invalid=1,
        valid=74,
    )
    assert any(n.code == "duplicate_unit_number" and "100000" in n.message for n in reading.notes)
    assert any(n.code == "turnout_breakdown_deviation" for n in reading.notes)

    # Erststimmen (even with dummy Wahlbezirk='000000') land in printed_totals, not units.
    assert len(reading.printed_totals) == 2
    assert all(u.number == "" for u in reading.printed_totals)
    assert reading_from_json(reading_to_json(reading)) == reading


def test_form_1998_cp1252_two_postal_districts_solo_first_total_and_null_vote(
    form_1998_zip: Path,
) -> None:
    reading = read_federal_zip(form_1998_zip, key=INVENTED_ARS)

    assert reading.election.year == 1998
    # Two postal districts stay two.
    postal = [u for u in reading.units if u.kind == "postal"]
    assert [u.number for u in postal] == ["000901", "000902"]
    assert all(u.postal_mode is None for u in postal)

    # Empty vote cell for option 3 ('ödp') in postal district 000901 is omitted, never 0.
    votes_901 = {v.option_position: v.votes for v in postal[0].contests[0].votes}
    assert votes_901 == {1: 25, 2: 24}
    assert 3 not in votes_901

    # Solo Erststimmen row becomes a printed total with postal_mode='included'.
    assert len(reading.printed_totals) == 1
    assert reading.printed_totals[0].kind == "total"
    assert reading.printed_totals[0].postal_mode == "included"
    assert reading.printed_totals[0].contests[0].turnout.voters == 520

    # cp1252 umlauts decoded cleanly.
    option_names = [o.printed_name for o in reading.contests[1].options]
    assert option_names == ["ALP", "GRÜNE", "ödp"]
    assert reading_from_json(reading_to_json(reading)) == reading


def test_form_ew09_utf16_tabs_unpadded_keys_and_leitband(form_ew09_zip: Path) -> None:
    reading = read_federal_zip(form_ew09_zip, key=INVENTED_ARS)

    assert reading.election.kind == "european"
    assert reading.election.year == 2009
    assert [c.kind for c in reading.contests] == ["single"]
    assert len(reading.units) == 2
    assert reading.units[0].area_key == INVENTED_ARS
    assert reading.units[0].number == "1"
    assert reading.units[0].contests[0].turnout == Turnout(
        entitled=400,
        entitled_without_card=353,
        entitled_with_card=40,
        entitled_added=7,
        voters=190,
        voters_with_card=14,
        invalid=2,
        valid=188,
    )
    assert reading.units[1].kind == "postal"
    assert reading.units[1].number == "901"
    assert reading.units[1].contests[0].turnout == Turnout(
        entitled=0,
        entitled_without_card=0,
        entitled_with_card=0,
        entitled_added=0,
        voters=35,
        voters_with_card=35,
        invalid=1,
        valid=34,
    )

    areas = {a.level: a.name for a in reading.units[0].areas}
    assert areas == {
        "state": "Testland",
        "district": "Seelandkreis",
        "association": "Amt Neuburg",
        "municipality": "Neuburg am See",
    }
    assert reading_from_json(reading_to_json(reading)) == reading


def test_form_2025_combined_votes_duplicate_number_across_kinds_and_district_name(
    form_2025_zip: Path,
) -> None:
    reading = read_federal_zip(form_2025_zip, key=INVENTED_ARS)

    assert reading.election.kind == "federal"
    assert reading.election.year == 2025
    assert reading.result_status == "final"
    assert [c.kind for c in reading.contests] == ["first_vote", "second_vote"]

    assert len(reading.units) == 2
    bb, po = reading.units
    assert (bb.number, bb.kind, bb.postal_mode) == ("000001", "ballot_box", "separate")
    assert (po.number, po.kind, po.postal_mode) == ("000001", "postal", None)
    assert bb.source_ref != po.source_ref
    assert bb.printed_name == "Rathaus Nord"
    assert po.printed_name is None
    assert [c.contest_kind for c in bb.contests] == ["first_vote", "second_vote"]
    assert bb.contests[0].turnout == Turnout(
        entitled=500,
        entitled_without_card=375,
        entitled_with_card=120,
        entitled_added=5,
        voters=310,
        voters_with_card=19,
        invalid=4,
        valid=306,
    )
    assert bb.contests[1].turnout == Turnout(
        entitled=500,
        entitled_without_card=375,
        entitled_with_card=120,
        entitled_added=5,
        voters=310,
        voters_with_card=19,
        invalid=2,
        valid=308,
    )
    assert po.contests[0].turnout == Turnout(
        entitled=0,
        entitled_without_card=0,
        entitled_with_card=0,
        entitled_added=0,
        voters=115,
        voters_with_card=115,
        invalid=1,
        valid=114,
    )
    assert po.contests[1].turnout == Turnout(
        entitled=0,
        entitled_without_card=0,
        entitled_with_card=0,
        entitled_added=0,
        voters=115,
        voters_with_card=115,
        invalid=3,
        valid=112,
    )
    assert any(
        n.code == "duplicate_unit_number_across_kinds" and "000001" in n.message
        for n in reading.notes
    )
    assert reading_from_json(reading_to_json(reading)) == reading


def test_leitband_district_names_attached_when_present(make_zip: MakeZip) -> None:
    archive = make_zip(
        "leitband_wbz.zip",
        {
            "EW09_Wbz_Ergebnisse.csv": (
                "Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
                "99;0;77;0042;042;000001;0;100;80;2;78;78\n"
            ).encode("utf-8-sig"),
            "EW09_Leitband.csv": (
                "Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;Name\n"
                "99;0;77;0042;042;000001;0;Schule am Markt\n"
            ).encode("utf-8-sig"),
        },
    )
    reading = read_federal_zip(archive, key=INVENTED_ARS)
    assert reading.units[0].printed_name == "Schule am Markt"


def test_cli_read_prints_validated_json_and_handles_errors(
    form_2025_zip: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli_main(["read", str(form_2025_zip), "--key", INVENTED_ARS])
    assert code == 0
    captured = capsys.readouterr()
    parsed = reading_from_json(captured.out)
    assert parsed.election.year == 2025
    assert len(parsed.units) == 2

    # Subprocess execution of the console script / python -m entry point.
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "election_files",
            "read",
            str(form_2025_zip),
            "--key",
            NEIGHBOUR_ARS,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0
    sub_reading = reading_from_json(proc.stdout)
    assert len(sub_reading.units) == 1
    assert sub_reading.units[0].printed_name == "Dorfgemeinschaftshaus"

    # Also exercise the installed `election-files` console script directly.
    script_bin = Path(sys.executable).parent / "election-files"
    proc_bin = subprocess.run(
        [str(script_bin), "read", str(form_2025_zip), "--key", INVENTED_ARS],
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc_bin.returncode == 0
    assert reading_from_json(proc_bin.stdout) == parsed

    # Error path returns exit code 1 with message on stderr.
    err_code = cli_main(["read", str(form_2025_zip), "--key", "bad"])
    assert err_code == 1
    err_out = capsys.readouterr()
    assert "error:" in err_out.err


def test_read_requires_no_write_access_in_directory(tmp_path: Path, form_2025_zip: Path) -> None:
    ro_dir = tmp_path / "readonly"
    ro_dir.mkdir()
    archive = ro_dir / form_2025_zip.name
    archive.write_bytes(form_2025_zip.read_bytes())
    archive.chmod(0o444)
    ro_dir.chmod(0o555)
    try:
        reading = read_federal_zip(archive, key=INVENTED_ARS)
        assert len(reading.units) == 2
    finally:
        ro_dir.chmod(0o755)
        archive.chmod(0o644)
