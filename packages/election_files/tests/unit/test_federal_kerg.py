"""Unit tests for the ``federal_kerg_zip`` national final-result archive reader."""

from __future__ import annotations

import zipfile
from datetime import date
from pathlib import Path

import pytest

from election_files import (
    ElectionFileError,
    UnknownColumnError,
    ZipLimitError,
    area_totals_from_json,
    area_totals_to_json,
    read_federal_kerg_zip,
    total_federal_kerg_zip,
)
from election_files.federal_kerg import MAX_ZIP_MEMBERS

pytestmark = pytest.mark.unit


def _make_zip(path: Path, members: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, raw in members.items():
            zf.writestr(name, raw)
    return path


_BTW_TWO_ROW = (
    "# (c) Test Office\n"
    "# \n"
    "# Wahl zum 7. Deutschen Bundestag (19. November 1972)\n"
    "# Endgültige Ergebnisse der Erst- und Zweitstimmen nach Wahlkreisen\n"
    "# \n"
    "Wahlkreis;;Land;Wahlberechtigte;Wähler;Ungültige;Ungültige;Gültige;Gültige;"
    "ALP;ALP;BVP;BVP;CVP;Übrige;;;\n"
    "Nr.;Name;;;;Erststimmen;Zweitstimmen;Erststimmen;Zweitstimmen;"
    "Erststimmen;Zweitstimmen;Erststimmen;Zweitstimmen;Zweitstimmen;Erststimmen;;;\n"
    ";;;;;;;;;;;;;;;;;\n"
    "001;Nord – Süd;SL;1000;800;10;8;790;792;400;390;380;392;10;10\n"
    "999;Bundesgebiet ohne Berlin;BUND;2000;1600;20;16;1580;1584;800;780;760;784;20;20\n"
)

_EW_SINGLE_ROW = (
    "# (c) Test Office\n"
    "# \n"
    "# Wahl der Abgeordneten zum 2. Europäischen Parlament aus der Bundesrepublik Deutschland (17. Juni 1984)\n"
    "# Endgültige Ergebnisse nach kreisfreien Städten und Landkreisen\n"
    "# \n"
    "Kreis-Nr.;Text;Wahlberechtigte;Wähler;Ungültige;Gültige;ALP;BVP;ÖKO\n"
    "01 0 01;Nordstadt;500;300;5;295;150;120;25\n"
    "999;Bundesgebiet ohne Berlin;1000;600;10;590;300;240;50\n"
)

_EW_2009_VORPERIODE = (
    "# (c) Test Office\n"
    "# \n"
    "# Wahl der Abgeordneten zum 7. Europäischen Parlament aus der Bundesrepublik Deutschland (7. Juni 2009)\n"
    "# Endgültige Ergebnisse sowie der Vorperiode nach kreisfreien Städten und Landkreisen\n"
    "# \n"
    "Nr;Gebiet;gehört;Wahlberechtigte;Wahlberechtigte;Wähler;Wähler;"
    "Ungültige;Ungültige;Gültige;Gültige;ALP;ALP;BVP;BVP;Übrige;Übrige;\n"
    ";;zu;Endgültig;Vorperiode;Endgültig;Vorperiode;"
    "Endgültig;Vorperiode;Endgültig;Vorperiode;Endgültig;Vorperiode;Endgültig;Vorperiode;Endgültig;Vorperiode;\n"
    '1001;"Nordstadt";1;500;480;300;290;5;6;295;284;150;140;145;140;;4;\n'
    '999;"Bundesgebiet";;1000;960;600;580;10;12;590;568;300;280;290;280;;8;\n'
)


def test_reads_two_row_bundestag_and_single_row_european_tables(tmp_path: Path) -> None:
    """Two-row Bundestag (with asymmetric one-vote columns) and single-row European tables parse cleanly."""
    zp = _make_zip(
        tmp_path / "kerg.zip",
        {
            "btw1972_kerg.csv": _BTW_TWO_ROW.encode("cp1252"),
            "ew1984_kerg.csv": _EW_SINGLE_ROW.encode("iso-8859-1"),
        },
    )

    btw = total_federal_kerg_zip(zp, member="btw1972_kerg.csv")
    assert btw.election.kind == "federal"
    assert btw.election.election_date == date(1972, 11, 19)
    assert btw.election.year == 1972
    assert btw.result_status == "final"
    assert btw.area_key_prefix == "999"
    assert [c.kind for c in btw.contests] == ["first_vote", "second_vote"]

    first_c, second_c = btw.contests
    assert [o.printed_name for o in first_c.options] == ["ALP", "BVP", "Übrige"]
    assert first_c.options[2].kind == "group"
    assert [o.printed_name for o in second_c.options] == ["ALP", "BVP", "CVP"]
    assert [o.kind for o in second_c.options] == ["list", "list", "list"]

    t_first = btw.totals[0].by_basis("all")
    assert (t_first.entitled, t_first.voters, t_first.invalid, t_first.valid) == (
        2000,
        1600,
        20,
        1580,
    )
    assert [(v.option_position, v.votes) for v in t_first.votes] == [(1, 800), (2, 760), (3, 20)]
    assert btw.totals[0].by_basis("ballot_box").districts == 0
    assert btw.totals[0].by_basis("postal").districts == 0

    t_second = btw.totals[1].by_basis("all")
    assert (t_second.invalid, t_second.valid) == (16, 1584)
    assert [(v.option_position, v.votes) for v in t_second.votes] == [(1, 780), (2, 784), (3, 20)]

    # Codec round-trip preserves everything losslessly.
    assert area_totals_from_json(area_totals_to_json(btw)) == btw

    ew = total_federal_kerg_zip(zp, member="ew1984_kerg.csv")
    assert ew.election.kind == "european"
    assert ew.election.election_date == date(1984, 6, 17)
    assert [c.kind for c in ew.contests] == ["single"]
    assert [o.printed_name for o in ew.contests[0].options] == ["ALP", "BVP", "ÖKO"]
    ew_all = ew.totals[0].by_basis("all")
    assert (ew_all.entitled, ew_all.voters, ew_all.invalid, ew_all.valid) == (1000, 600, 10, 590)

    # Reading entry point returns printed_totals for the requested area key.
    reading = read_federal_kerg_zip(zp, member="ew1984_kerg.csv", key="999")
    assert len(reading.printed_totals) == 1
    assert reading.printed_totals[0].printed_name == "Bundesgebiet ohne Berlin"
    assert reading.printed_totals[0].postal_mode == "included"


def test_ignores_vorperiode_columns_by_header_regardless_of_position(tmp_path: Path) -> None:
    """``Vorperiode`` columns are ignored by their sub-header even when reordered before ``Endgültig``."""
    swapped = (
        "# (c) Test Office\n"
        "# Wahl der Abgeordneten zum 7. Europäischen Parlament (7. Juni 2009)\n"
        "# Endgültige Ergebnisse sowie der Vorperiode\n"
        "Nr;Gebiet;gehört;Wahlberechtigte;Wahlberechtigte;Wähler;Wähler;"
        "Ungültige;Ungültige;Gültige;Gültige;ALP;ALP;BVP;BVP;Übrige;Übrige;\n"
        ";;zu;Vorperiode;Endgültig;Vorperiode;Endgültig;"
        "Vorperiode;Endgültig;Vorperiode;Endgültig;Vorperiode;Endgültig;Vorperiode;Endgültig;Vorperiode;Endgültig;\n"
        '999;"Bundesgebiet";;960;1000;580;600;12;10;568;590;280;300;280;290;8;;\n'
    )
    zp = _make_zip(
        tmp_path / "ew09.zip",
        {
            "ew2009_kerg.csv": _EW_2009_VORPERIODE.encode("iso-8859-1"),
            "ew2009_swapped.csv": swapped.encode("iso-8859-1"),
        },
    )
    canon = total_federal_kerg_zip(zp, member="ew2009_kerg.csv")
    reordered = total_federal_kerg_zip(zp, member="ew2009_swapped.csv")
    assert canon.totals == reordered.totals
    assert [o.printed_name for o in canon.contests[0].options] == ["ALP", "BVP"]
    assert canon.totals[0].by_basis("all").valid == 590


@pytest.mark.parametrize("enc", ["cp850", "cp437", "cp1252", "iso-8859-1", "utf-8", "utf-8-sig"])
def test_detects_and_accepts_dos_iso_and_utf8_encodings(tmp_path: Path, enc: str) -> None:
    """DOS code pages (cp850/cp437), ISO-8859-1/cp1252 and UTF-8 all decode umlauts cleanly."""
    zp = _make_zip(tmp_path / f"{enc}.zip", {"ew1984_kerg.csv": _EW_SINGLE_ROW.encode(enc)})
    auto = total_federal_kerg_zip(zp, member="ew1984_kerg.csv")
    explicit = total_federal_kerg_zip(zp, member="ew1984_kerg.csv", encoding=enc)
    assert [o.printed_name for o in auto.contests[0].options] == ["ALP", "BVP", "ÖKO"]
    assert auto.totals == explicit.totals


def test_refuses_wrong_declared_encoding_and_undecodable_umlauts(tmp_path: Path) -> None:
    """Wrong declared encoding or corrupted header umlauts are refused."""
    zp = _make_zip(
        tmp_path / "enc.zip",
        {
            "dos.csv": _EW_SINGLE_ROW.encode("cp850"),
            "iso.csv": _EW_SINGLE_ROW.encode("iso-8859-1"),
            "broken.csv": _EW_SINGLE_ROW.replace("Wähler", "W?hler").encode("iso-8859-1"),
        },
    )
    with pytest.raises(ElectionFileError, match="header umlauts"):
        total_federal_kerg_zip(zp, member="dos.csv", encoding="iso-8859-1")
    with pytest.raises(ElectionFileError, match="header umlauts"):
        total_federal_kerg_zip(zp, member="iso.csv", encoding="cp850")
    with pytest.raises(ElectionFileError, match="header umlauts"):
        total_federal_kerg_zip(zp, member="broken.csv")


def test_refuses_unknown_header_missing_or_duplicate_999_bad_sum_and_unnamed_party(
    tmp_path: Path,
) -> None:
    """Every required structural refusal fires with a clear error."""
    unknown_structural = (
        _EW_SINGLE_ROW.replace("Text;", "Text;Unbekannt;")
        .replace("Nordstadt;", "Nordstadt;x;")
        .replace("ohne Berlin;", "ohne Berlin;x;")
    )
    unknown_sub = _BTW_TWO_ROW.replace("Zweitstimmen;Erststimmen", "Drittstimmen;Erststimmen", 1)
    missing_999 = "\n".join(
        line for line in _EW_SINGLE_ROW.splitlines() if not line.startswith("999;")
    )
    duplicate_999 = _EW_SINGLE_ROW + "999;Bundesgebiet ohne Berlin;1000;600;10;590;300;240;50\n"
    bad_sum = _EW_SINGLE_ROW.replace("300;240;50", "300;240;51")
    unnamed_party = _EW_SINGLE_ROW.replace(";ÖKO", ";")
    unnamed_btw = _BTW_TWO_ROW.replace(";CVP;", ";;")

    zp = _make_zip(
        tmp_path / "errors.zip",
        {
            "unknown_structural.csv": unknown_structural.encode("iso-8859-1"),
            "unknown_sub.csv": unknown_sub.encode("cp1252"),
            "missing_999.csv": missing_999.encode("iso-8859-1"),
            "duplicate_999.csv": duplicate_999.encode("iso-8859-1"),
            "bad_sum.csv": bad_sum.encode("iso-8859-1"),
            "unnamed_party.csv": unnamed_party.encode("iso-8859-1"),
            "unnamed_btw.csv": unnamed_btw.encode("cp1252"),
        },
    )

    with pytest.raises(UnknownColumnError, match="Unbekannt"):
        total_federal_kerg_zip(zp, member="unknown_structural.csv")
    with pytest.raises(UnknownColumnError, match="Drittstimmen"):
        total_federal_kerg_zip(zp, member="unknown_sub.csv")
    with pytest.raises(ElectionFileError, match="not found"):
        total_federal_kerg_zip(zp, member="missing_999.csv")
    with pytest.raises(ElectionFileError, match="appears 2 times"):
        total_federal_kerg_zip(zp, member="duplicate_999.csv")
    with pytest.raises(ElectionFileError, match="add up to 591, expected valid votes 590"):
        total_federal_kerg_zip(zp, member="bad_sum.csv")
    with pytest.raises(ElectionFileError, match="unnamed column"):
        total_federal_kerg_zip(zp, member="unnamed_party.csv")
    with pytest.raises(ElectionFileError, match="has no name"):
        total_federal_kerg_zip(zp, member="unnamed_btw.csv")


def test_records_ballots_voters_mismatch_without_altering_figures(tmp_path: Path) -> None:
    """When invalid + valid != voters in the official table, figures stay intact with a note."""
    mismatch = _BTW_TWO_ROW.replace("16;1580;1584;", "16;1580;1580;").replace(
        "784;20;20", "780;20;20"
    )
    zp = _make_zip(tmp_path / "mm.zip", {"btw1980_kerg.csv": mismatch.encode("cp1252")})
    res = total_federal_kerg_zip(zp, member="btw1980_kerg.csv")
    assert res.totals[1].by_basis("all").valid == 1580
    assert len(res.notes) == 1
    assert res.notes[0].code == "ballots_voters_mismatch"
    assert res.notes[0].amount == -4
    assert res.notes[0].contest == "second_vote"


def test_enforces_zip_member_limits_and_unsafe_paths(tmp_path: Path) -> None:
    """ZIP member names, byte size and member count limits are enforced strictly."""
    zp = _make_zip(tmp_path / "small.zip", {"ew1984_kerg.csv": _EW_SINGLE_ROW.encode("iso-8859-1")})

    with pytest.raises(ElectionFileError, match="federal_kerg_zip"):
        total_federal_kerg_zip(zp, member=None)
    with pytest.raises(ElectionFileError, match="unsafe archive member"):
        total_federal_kerg_zip(zp, member="../ew1984_kerg.csv")
    with pytest.raises(ElectionFileError, match="not found"):
        total_federal_kerg_zip(zp, member="missing.csv")
    with pytest.raises(ZipLimitError):
        total_federal_kerg_zip(zp, member="ew1984_kerg.csv", max_member_bytes=32)

    too_many = tmp_path / "many.zip"
    with zipfile.ZipFile(too_many, "w") as zf:
        for idx in range(MAX_ZIP_MEMBERS + 1):
            zf.writestr(f"m{idx:04d}.csv", b"x")
    with pytest.raises(ZipLimitError, match="exceeding limit"):
        total_federal_kerg_zip(too_many, member="m0000.csv")
