"""Unit tests verifying every refusal of a declared source names format, file and source id."""

from __future__ import annotations

import hashlib
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from openpyxl import Workbook

from election_files import (
    ElectionFileError,
    FormatSpec,
    ReadingValidationError,
    UnknownColumnError,
    all_formats,
)
from malenter.intake import IntakeError
from wahlen.freeze import read_verified_election_source
from wahlen.instance import ElectionDecl, ElectionSourceDecl
from wahlen.model import BilingualText, SourceMeta

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]

_HTML_ERROR_PAGE = "<html><body><h1>404 Not Found</h1><p>Moved permanently.</p></body></html>\n"


def _make_companion(path: Path) -> tuple[Path, str]:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Feldbezeichnungen"
    ws.append(["Bundestagswahl 2025 in Testland"])
    ws.append(["Wahlkreis", "D1", "F1"])
    ws.append(["1", "ALP", "ALP"])
    wb.save(path)
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def _make_decls(
    *,
    source_id: str,
    fmt: str,
    filename: str,
    sha256: str,
    companion: str | None = None,
    companion_sha256: str | None = None,
    transcription: str | None = None,
    state_prefix: str | None = None,
) -> tuple[ElectionDecl, ElectionSourceDecl]:
    src = ElectionSourceDecl(
        meta=SourceMeta(
            id=source_id,
            publisher="Test Office",
            title="Test Election",
            official_url=f"https://example.invalid/{filename}",
            sha256=sha256,
            retrieved_on=date(2026, 12, 25),
            licence=None,
            channel="official",
            role="primary",
        ),
        format=fmt,
        file=filename,
        companion=companion,
        companion_sha256=companion_sha256,
        transcription=transcription,
        state_prefix=state_prefix,
    )
    el = ElectionDecl(
        slug="testwahl-2026",
        kind="municipal_council",
        election_date=date(2026, 5, 10),
        round=1,
        title=BilingualText(de="Testwahl", en="Test election"),
        sources=(src,),
    )
    return el, src


@pytest.mark.parametrize("spec", all_formats(), ids=lambda s: s.name)
def test_declared_source_html_error_page_names_source_format_and_file(
    spec: FormatSpec,
    tmp_path: Path,
    sandbox_worker_without_bwrap: None,
) -> None:
    """Every registered format refuses an HTML error page naming source id, format and file."""
    _ = sandbox_worker_without_bwrap

    ext = (spec.source_file_kinds or spec.file_kinds)[0]
    file_path = tmp_path / f"moved_page.{ext}"
    file_path.write_text(_HTML_ERROR_PAGE, encoding="utf-8")
    file_sha = hashlib.sha256(file_path.read_bytes()).hexdigest()

    comp_path: Path | None = None
    comp_name: str | None = None
    comp_sha: str | None = None
    if spec.needs_companion:
        comp_path, comp_sha = _make_companion(tmp_path / "companion.xlsx")
        comp_name = comp_path.name

    trans_path: Path | None = None
    trans_name: str | None = None
    if spec.needs_transcription:
        trans_path = tmp_path / "moved_transcription.json"
        trans_path.write_text(_HTML_ERROR_PAGE, encoding="utf-8")
        trans_name = trans_path.name

    sid = f"src-{spec.name}"
    el_decl, src_decl = _make_decls(
        source_id=sid,
        fmt=spec.name,
        filename=file_path.name,
        sha256=file_sha,
        companion=comp_name,
        companion_sha256=comp_sha,
        transcription=trans_name,
    )

    with pytest.raises((ElectionFileError, IntakeError)) as exc_info:
        read_verified_election_source(
            el_decl,
            src_decl,
            file_path=file_path,
            companion_path=comp_path,
            transcription_path=trans_path,
            ars="990770042042",
            area_name="Musterhausen",
        )
    msg = str(exc_info.value)
    assert sid in msg, f"{spec.name}: missing source id in {msg!r}"
    assert spec.name in msg, f"{spec.name}: missing format name in {msg!r}"
    assert file_path.name in msg, f"{spec.name}: missing declared filename in {msg!r}"


def test_declared_source_unknown_column_preserves_type_and_names_source_format_and_file(
    tmp_path: Path,
    sandbox_worker_without_bwrap: None,
) -> None:
    """UnknownColumnError keeps type, heading and member while naming source, format and file."""
    _ = sandbox_worker_without_bwrap

    # 1. federal_zip with one extra column
    fed_zip = tmp_path / "btw25_extra.zip"
    with zipfile.ZipFile(fed_zip, "w") as zf:
        zf.writestr(
            "btw25_wbz_ergebnisse.csv",
            (
                "Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;CDU;Neuland\n"
                "99;0;77;0042;042;000001;0;100;80;2;78;78;999\n"
                "99;0;77;0042;042;000002;0;100;80;2;78;78;0\n"
            ),
        )
    el_fed, src_fed = _make_decls(
        source_id="src-fed-unk",
        fmt="federal_zip",
        filename=fed_zip.name,
        sha256=hashlib.sha256(fed_zip.read_bytes()).hexdigest(),
    )
    with pytest.raises(UnknownColumnError) as exc_fed:
        read_verified_election_source(
            el_fed,
            src_fed,
            file_path=fed_zip,
            companion_path=None,
            ars="990770042042",
        )
    assert type(exc_fed.value) is UnknownColumnError
    assert exc_fed.value.heading == "Neuland"
    assert exc_fed.value.member == "btw25_wbz_ergebnisse.csv"
    assert "src-fed-unk" in str(exc_fed.value)
    assert "federal_zip" in str(exc_fed.value)
    assert fed_zip.name in str(exc_fed.value)

    # 2. state_workbook with one extra column
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Daten"
    ws.append(["Landtagswahl in Testland 2017"])
    ws.append(
        [
            "Statistische Kennziffer",
            "Gemeindename",
            "Neuland",
            "Wahlberechtigte insgesamt",
            "Wähler insgesamt",
            "Ungültige Stimmen",
            "Gültige Stimmen",
            "ALP",
        ]
    )
    ws.append(["", "", "", "A", "B", "C", "D", "D1"])
    ws.append(["77042001", "Musterhausen", 1, 300, 150, 2, 148, 148])
    state_xlsx = tmp_path / "state_extra.xlsx"
    wb.save(state_xlsx)
    el_st, src_st = _make_decls(
        source_id="src-state-unk",
        fmt="state_workbook",
        filename=state_xlsx.name,
        sha256=hashlib.sha256(state_xlsx.read_bytes()).hexdigest(),
        state_prefix="990",
    )
    with pytest.raises(UnknownColumnError) as exc_st:
        read_verified_election_source(
            el_st,
            src_st,
            file_path=state_xlsx,
            companion_path=None,
            ars="990770042042",
        )
    assert type(exc_st.value) is UnknownColumnError
    assert exc_st.value.heading == "Neuland"
    assert exc_st.value.member == f"{state_xlsx.name}:Daten"
    assert "src-state-unk" in str(exc_st.value)
    assert "state_workbook" in str(exc_st.value)
    assert state_xlsx.name in str(exc_st.value)

    # 3. wahlen_sh_csv with one extra column
    comp_path, comp_sha = _make_companion(tmp_path / "comp_unk.xlsx")
    portal_csv = tmp_path / "portal_extra.csv"
    portal_csv.write_text(
        "Wahlbezirk;Wahlbezirksart;Neuland;Wahlberechtigte gesamt (A);"
        "Waehlende gesamt (B);Stimmen gueltige (D);D1\n"
        "77042001;STIMMBEZIRK;x;100;80;80;80\n",
        encoding="utf-8",
    )
    el_csv, src_csv = _make_decls(
        source_id="src-csv-unk",
        fmt="wahlen_sh_csv",
        filename=portal_csv.name,
        sha256=hashlib.sha256(portal_csv.read_bytes()).hexdigest(),
        companion=comp_path.name,
        companion_sha256=comp_sha,
        state_prefix="990",
    )
    with pytest.raises(UnknownColumnError) as exc_csv:
        read_verified_election_source(
            el_csv,
            src_csv,
            file_path=portal_csv,
            companion_path=comp_path,
            ars="990770042042",
        )
    assert type(exc_csv.value) is UnknownColumnError
    assert exc_csv.value.heading == "Neuland"
    assert exc_csv.value.member == portal_csv.name
    assert "src-csv-unk" in str(exc_csv.value)
    assert "wahlen_sh_csv" in str(exc_csv.value)
    assert portal_csv.name in str(exc_csv.value)


def test_declared_source_validation_error_preserves_type_and_names_source_format_and_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ReadingValidationError stays catchable and names source id, format and file."""
    import wahlen.freeze as freeze_mod

    js_path = tmp_path / "broken_val.js"
    js_path.write_text("// stub\n", encoding="utf-8")
    el_decl, src_decl = _make_decls(
        source_id="src-val-err",
        fmt="pcwahl_js",
        filename=js_path.name,
        sha256=hashlib.sha256(js_path.read_bytes()).hexdigest(),
    )

    def _raise_val(*_a: Any, **_kw: Any) -> Any:
        raise ReadingValidationError("note.partner_number must be non-empty")

    monkeypatch.setattr(freeze_mod, "read_election_file_sandboxed", _raise_val)
    with pytest.raises(ReadingValidationError) as exc_val:
        read_verified_election_source(
            el_decl,
            src_decl,
            file_path=js_path,
            companion_path=None,
            ars="990770042042",
            area_name="Musterhausen",
        )
    assert type(exc_val.value) is ReadingValidationError
    assert "src-val-err" in str(exc_val.value)
    assert "pcwahl_js" in str(exc_val.value)
    assert js_path.name in str(exc_val.value)


def test_standalone_read_without_format_reports_every_tried_format_in_order(
    tmp_path: Path,
    sandbox_worker_without_bwrap: None,
) -> None:
    """Without --format, multi-format kinds list every tried format's reason in registry order."""
    from wahlen.reader import read_election_file_sandboxed

    _ = sandbox_worker_without_bwrap

    # 1. html_table with invalid + valid != voters: both pcwahl_html and html_table reasons appear.
    bad_html = tmp_path / "bad_sum.html"
    bad_html.write_text(
        """<html><body>
        <h1>Gemeindewahl 2008 Musterhausen</h1>
        <p>Endergebnis</p>
        <table>
            <tr><th>Partei</th><th>Stimmen</th><th>Anteil</th></tr>
            <tr><td>Wahlberechtigte</td><td>100</td><td></td></tr>
            <tr><td>Wähler</td><td>50</td><td>50,0 %</td></tr>
            <tr><td>Ungültige Stimmen</td><td>2</td><td></td></tr>
            <tr><td>Gültige Stimmen</td><td>40</td><td></td></tr>
            <tr><td>CDU</td><td>25</td><td></td></tr>
            <tr><td>SPD</td><td>15</td><td></td></tr>
        </table></body></html>""",
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError) as exc_html:
        read_election_file_sandboxed(bad_html, key="990770042042", area_name="Musterhausen")
    html_msg = str(exc_html.value)
    assert "pcwahl_html" in html_msg
    assert "html_table" in html_msg
    assert html_msg.index("pcwahl_html") < html_msg.index("html_table")
    assert "column_sum_mismatch" in html_msg

    # 2. municipal_table workbook with negative seat count: both state_workbook and municipal_table appear.
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Tabelle1"
    ws.append(["Kommunalwahl 2018"])
    ws.append(["Endgültige Ergebnisse der Gemeindewahlen"])
    ws.append([])
    ws.append(["", "", "", "", "", "", "", "", "", "", "", "", "", 1, "CDU", "Partei"])
    ws.append(
        [
            "Lfd. Nr",
            "Ämterschlüssel",
            "Gemeinde / Amt",
            "Gemeindekennziffer",
            "Gemeindename",
            "Regulär zu vergebende Sitze nach § 8 GKWG",
            "Tatsächlich vergebene Sitze",
            "Gemeindegrößenklasse",
            "Wahlberechtigte",
            "Wähler insgesamt",
            "darunter Briefwähler",
            "ungültige Stimmen",
            "gültige Stimmen",
            "Stimmen",
            "Mandate Frauen",
            "Mandate Männer",
        ]
    )
    ws.append(
        [
            1,
            7705,
            "Musterhausen",
            99077042,
            "Musterhausen",
            11,
            11,
            "bis 10.000",
            200,
            100,
            20,
            2,
            98,
            98,
            -1,
            5,
        ]
    )
    bad_muni = tmp_path / "bad_muni.xlsx"
    wb.save(bad_muni)
    with pytest.raises(ElectionFileError) as exc_muni:
        read_election_file_sandboxed(bad_muni, key="990770042042")
    muni_msg = str(exc_muni.value)
    assert "state_workbook" in muni_msg
    assert "municipal_table" in muni_msg
    assert muni_msg.index("state_workbook") < muni_msg.index("municipal_table")
    assert "negative" in muni_msg.lower() or "mandate" in muni_msg.lower()

    # 3. Single-format kind (.zip -> federal_zip only): its reason stands alone.
    bad_zip = tmp_path / "solo.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("readme.txt", "not an election")
    with pytest.raises(ElectionFileError) as exc_zip:
        read_election_file_sandboxed(bad_zip)
    zip_msg = str(exc_zip.value)
    assert "federal_zip" in zip_msg
    assert "no registered format" not in zip_msg
