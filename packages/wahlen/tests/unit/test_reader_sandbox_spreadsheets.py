"""Spreadsheets, companions and exceptions through the real sandbox worker.

The archive tests cover these with real files, which CI does not have. A refusal has
to keep its type and its words on the way out of the worker, and what the caller
hands in has to arrive there.
"""

from __future__ import annotations

import hashlib
import shutil
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from openpyxl import Workbook

from election_files import ElectionFileError, UnknownColumnError, read_election_file
from malenter.intake import IntakeException
from wahlen.reader import read_election_file_sandboxed

if TYPE_CHECKING:
    from collections.abc import Sequence

pytestmark = [
    pytest.mark.unit,
    pytest.mark.timeout(60),
    pytest.mark.usefixtures("sandbox_worker_without_bwrap"),
]

REPO_ROOT = Path(__file__).resolve().parents[4]
HEADLESS_XLS = next((REPO_ROOT / "packages/election_files/tests").rglob("invented_headerless.xls"))
UNKNOWN_HEADING: Sequence[Sequence[object]] = (
    ("Landtagswahl in Testland 2017",),
    (
        "Statistische Kennziffer",
        "Gemeindename",
        "Fremd",
        "Wahlberechtigte insgesamt",
        "Wähler insgesamt",
        "Ungültige Stimmen",
        "Gültige Stimmen",
        "ALP",
    ),
    ("", "", "", "A", "B", "C", "D", "D1"),
    ("77042001", "N", 1, 300, 150, 2, 148, 148),
)
FEDERAL_CSV = (
    "Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
    "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
    "99;0;77;0042;042;000001;0;100;80;2;78;78\n"
)


def _book(path: Path, rows: Sequence[Sequence[object]]) -> Path:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Daten"
    for row in rows:
        sheet.append(list(row))
    workbook.save(path)
    return path


def _refused_alike(path: Path, **options: Any) -> None:
    with pytest.raises(ElectionFileError) as direct:
        read_election_file(path, **options)
    with pytest.raises(ElectionFileError) as sandboxed:
        read_election_file_sandboxed(path, **options)
    assert type(sandboxed.value) is type(direct.value)
    assert str(sandboxed.value) == str(direct.value)


def test_a_refused_workbook_keeps_its_error(tmp_path: Path) -> None:
    _refused_alike(_book(tmp_path / "t.xlsx", UNKNOWN_HEADING), state_prefix="990")


def test_a_refused_companion_keeps_its_error(tmp_path: Path) -> None:
    result = tmp_path / "r.csv"
    result.write_text("a;b\n1;2\n", encoding="utf-8")
    _refused_alike(result, companion=_book(tmp_path / "c.xlsx", [["nonsense"]]))


def test_an_xls_reaches_its_reader(tmp_path: Path) -> None:
    path = Path(shutil.copy(HEADLESS_XLS, tmp_path))
    with pytest.raises(ElectionFileError) as direct_declared:
        read_election_file(path, source_format="state_workbook")
    with pytest.raises(ElectionFileError) as declared:
        read_election_file_sandboxed(path, source_format="state_workbook")
    assert type(declared.value) is type(direct_declared.value)
    assert str(declared.value) == str(direct_declared.value)
    with pytest.raises(ElectionFileError) as direct_standalone:
        read_election_file(path)
    with pytest.raises(ElectionFileError) as standalone:
        read_election_file_sandboxed(path)
    assert type(standalone.value) is type(direct_standalone.value)
    assert str(standalone.value) == str(direct_standalone.value)
    assert str(declared.value) in str(standalone.value)
    assert "state_workbook:" in str(standalone.value)
    assert "municipal_table:" in str(standalone.value)


def test_the_publishers_address_arrives_for_a_zip(tmp_path: Path, helpers: Any) -> None:
    path = tmp_path / "e.zip"
    helpers.write_federal_zip(path, csv_member="ew24_wbz_ergebnisse.csv", csv_text=FEDERAL_CSV)
    url = "https://example.org/e.zip"
    assert read_election_file_sandboxed(path, publisher_url=url) == read_election_file(
        path, publisher_url=url
    )


def test_an_exception_counts_for_a_workbook(tmp_path: Path) -> None:
    path = _book(tmp_path / "t.xlsx", UNKNOWN_HEADING)
    with zipfile.ZipFile(path, "a") as archive:
        archive.writestr("xl/vbaProject.bin", b"x")
    reviewed = IntakeException(
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(), reason="reviewed"
    )
    with pytest.raises(ElectionFileError):  # the reader itself, not the check before it
        read_election_file_sandboxed(path, state_prefix="990", intake_exceptions=(reviewed,))


def test_an_exception_counts_for_a_csv_with_its_companion(tmp_path: Path) -> None:
    companion = _book(
        tmp_path / "c.xlsx",
        [["Bundestagswahl 2025 in Testland"], ["Wahlkreis", "D1", "F1"], ["1", "ALP", "ALP"]],
    )
    path = tmp_path / "r.csv"
    path.write_bytes(
        b"Wahlbezirk;Wahlbezirksart;Fremd\x07spalte;Wahlberechtigte gesamt (A);"
        b"Waehlende gesamt (B);Stimmen gueltige (D);D1\n77042001;STIMMBEZIRK;x;100;80;80;80\n"
    )
    reviewed = IntakeException(
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(), reason="reviewed"
    )
    with pytest.raises(UnknownColumnError):  # the reader itself, not the check before it
        read_election_file_sandboxed(
            path, companion=companion, state_prefix="990", intake_exceptions=(reviewed,)
        )
