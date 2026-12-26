"""Regression tests for independent review round 6 findings (M1, M2, L1-L5)."""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import ElectionFileError, read_election_file

from ._xlsx_helper import write_minimal_xlsx

pytestmark = pytest.mark.integration

_TITLE = "Endgültige Ergebnisse der Kommunalwahlen in Testland 2018"
_BASE_MERGES = ["D2:G2", "H2:K2", "L2:M2", "N2:P2"]


def _party_wb_rows(
    names: list[str],
    group: str = "Von den gültigen Stimmen entfallen auf",
) -> list[list[object]]:
    n = len(names)
    return [
        [_TITLE],
        [
            "Statistische Kennziffer",
            "Kreis",
            "Gemeindename",
            "Wahlberechtigte",
            "",
            "",
            "",
            "Wähler/-innen",
            "",
            "",
            "",
            "Stimmen",
            "",
            group,
            *[""] * (n - 1),
        ],
        [
            "",
            "",
            "",
            "ohne Sperrvermerk",
            "mit Sperrvermerk",
            "nach § 16 GKWO",
            "insgesamt",
            "Stimmabgabevermerk",
            "mit Wahlschein",
            "Briefwähler",
            "insgesamt",
            "Ungültige",
            "Gültige",
            *names,
        ],
        [
            "",
            "",
            "",
            "A1",
            "A2",
            "A3",
            "A",
            "B1",
            "B2a",
            "B2b",
            "B",
            "C",
            "D",
            *[f"D{i + 1}" for i in range(n)],
        ],
        ["77042001", "K", "Neuburg", 260, 40, 0, 300, 140, 0, 35, 175, 2, 173, 100, 50, 23],
    ]


def test_m1_control_valid_party_headings(tmp_path: Path) -> None:
    p = write_minimal_xlsx(
        tmp_path / "control.xlsx",
        [("S", _party_wb_rows(["ALP", "BVP", "CVP"]), _BASE_MERGES, None)],
    )
    reading = read_election_file(p, state_prefix="990")
    assert [o.printed_name for o in reading.contests[0].options] == ["ALP", "BVP", "CVP"]


def test_party_heading_moved_one_right(tmp_path: Path) -> None:
    """M1: empty option heading under multi-option group merge must be refused."""
    p = write_minimal_xlsx(
        tmp_path / "moved_right.xlsx",
        [("S", _party_wb_rows(["", "ALP", "CVP"]), _BASE_MERGES, None)],
    )
    with pytest.raises(ElectionFileError):
        read_election_file(p, state_prefix="990")


def test_party_heading_merged_over_neighbour(tmp_path: Path) -> None:
    """M1: party heading merged horizontally over neighbour option code must be refused."""
    p = write_minimal_xlsx(
        tmp_path / "merged_over.xlsx",
        [("S", _party_wb_rows(["ALP", "", "CVP"]), [*_BASE_MERGES, "N3:O3"], None)],
    )
    with pytest.raises(ElectionFileError):
        read_election_file(p, state_prefix="990")


def test_two_columns_same_party(tmp_path: Path) -> None:
    """M1: duplicate option name within one contest must be refused."""
    p = write_minimal_xlsx(
        tmp_path / "dup_party.xlsx",
        [("S", _party_wb_rows(["ALP", "ALP", "CVP"]), _BASE_MERGES, None)],
    )
    with pytest.raises(ElectionFileError):
        read_election_file(p, state_prefix="990")


def test_party_heading_moved_in_xls(tmp_path: Path) -> None:
    """M1: moved option heading under unmerged group banner in .xls must be refused."""
    from ..fixtures.make_xls_fixture import write_biff8_xls

    p = write_biff8_xls(tmp_path / "moved.xls", "S", _party_wb_rows(["", "ALP", "CVP"]))
    with pytest.raises(ElectionFileError):
        read_election_file(p, state_prefix="990")
