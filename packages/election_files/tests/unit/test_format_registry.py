"""Unit tests for the declarative format registry and format-mismatch refusals."""

from __future__ import annotations

import ast
import importlib
import inspect
import sys
import types
import zipfile
from pathlib import Path

import pytest

from election_files import (
    BUILTIN_FORMATS,
    AreaRef,
    Contest,
    DocumentMeta,
    ElectionFileError,
    ElectionMeta,
    FormatSpec,
    Option,
    OptionVote,
    Reading,
    Turnout,
    Unit,
    UnitContestResult,
    all_formats,
    formats_for_file_kind,
    get_format,
    read_election_file,
    read_federal_zip,
    read_html_table,
    read_municipal_table,
    read_pcwahl_html,
    read_pcwahl_js,
    read_report_transcription,
    read_state_workbook,
    read_wahlen_sh_csv,
    reader_functions_by_module,
    register_format,
    registered_format,
    registered_format_names,
    total_federal_zip,
    unregister_format,
)

pytestmark = pytest.mark.unit


def _resolve_callable(target: str) -> object:
    mod_name, _, fn_name = target.partition(":")
    mod = importlib.import_module(mod_name)
    return getattr(mod, fn_name)


def test_every_builtin_format_declares_valid_callable_and_matching_options() -> None:
    """Every built-in registry entry points to a real callable accepting its declared options."""
    names = registered_format_names()
    assert names == {spec.name for spec in BUILTIN_FORMATS}
    assert len(all_formats()) == len(BUILTIN_FORMATS)

    for spec in BUILTIN_FORMATS:
        assert get_format(spec.name) == spec
        reader_fn = _resolve_callable(spec.reader)
        assert callable(reader_fn)
        sig = inspect.signature(reader_fn)
        for opt in spec.options:
            assert opt in sig.parameters, f"{spec.name}: reader missing declared option {opt!r}"

        if spec.needs_companion:
            assert spec.companion_kind is not None
            assert spec.companion_reader is not None
            assert spec.companion_option in spec.options
            comp_fn = _resolve_callable(spec.companion_reader)
            assert callable(comp_fn)
            comp_sig = inspect.signature(comp_fn)
            for opt in spec.companion_options:
                assert opt in comp_sig.parameters
        else:
            assert spec.companion_reader is None

        if spec.can_total_area:
            assert spec.totals_reader is not None
            assert spec.totals_area_levels
            totals_fn = _resolve_callable(spec.totals_reader)
            assert callable(totals_fn)
            totals_sig = inspect.signature(totals_fn)
            for opt in spec.totals_options:
                assert opt in totals_sig.parameters, (
                    f"{spec.name}: totals reader missing declared option {opt!r}"
                )
        else:
            assert spec.totals_reader is None
            assert not spec.totals_area_levels


def test_registry_lookup_helpers_and_dynamic_registration() -> None:
    """Formats can be looked up by kind, registered dynamically, and cleaned up."""
    assert {s.name for s in formats_for_file_kind("zip")} == {"federal_zip", "federal_kerg_zip"}
    assert {s.name for s in formats_for_file_kind("xlsx")} == {"state_workbook", "municipal_table"}
    assert {s.name for s in formats_for_file_kind("html")} == {"pcwahl_html", "html_table"}

    by_mod = reader_functions_by_module()
    assert "read_federal_zip" in by_mod["election_files.federal"]
    assert "total_federal_zip" in by_mod["election_files.federal_totals"]
    assert "read_companion_xlsx" in by_mod["election_files.wahlen_sh_companion"]
    assert "read_report_transcription" in by_mod["election_files.report_transcription"]

    with pytest.raises(ElectionFileError, match="Unknown election file format 'no_such_format'"):
        get_format("no_such_format")

    custom = FormatSpec(
        name="custom_portal_csv",
        file_kinds=("csv",),
        reader="election_files.wahlen_sh_csv:read_wahlen_sh_csv",
        options=frozenset({"key", "publisher_url"}),
    )
    with registered_format(custom):
        assert get_format("custom_portal_csv") == custom
        assert "custom_portal_csv" in registered_format_names()
        assert "custom_portal_csv" in {s.name for s in formats_for_file_kind("csv")}
    assert "custom_portal_csv" not in registered_format_names()

    register_format(custom)
    try:
        with pytest.raises(ValueError, match="already registered"):
            register_format(custom)
    finally:
        removed = unregister_format("custom_portal_csv")
        assert removed == custom


def test_readers_refuse_wrong_content_naming_both_format_and_file(tmp_path: Path) -> None:
    """When a file's content does not fit the declared format, the reader names both."""
    empty_zip = tmp_path / "wrong.zip"
    with zipfile.ZipFile(empty_zip, "w") as zf:
        zf.writestr("readme.txt", "nothing here")
    with pytest.raises(ElectionFileError, match=r"wrong\.zip.*federal_zip"):
        read_federal_zip(empty_zip)

    plain_js = tmp_path / "plain.js"
    plain_js.write_text("// not pc-wahl\n", encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"plain\.js.*pcwahl_js"):
        read_pcwahl_js(plain_js, key="031590016016")

    table_html = tmp_path / "plain_table.html"
    table_html.write_text(
        "<html><body><table><tr><td>Nothing</td></tr></table></body></html>",
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match=r"plain_table\.html.*pcwahl_html"):
        read_pcwahl_html(table_html, key="031590016016")
    with pytest.raises(ElectionFileError, match=r"plain_table\.html.*html_table"):
        read_html_table(table_html, key="031590016016")

    pcwahl_page = tmp_path / "embedded_pcwahl.html"
    pcwahl_page.write_text(
        "<html><body><script>var banz = 1; var panz = 1; var beznamen = new Array('A');"
        "var pnamen = new Array('X'); var erg = new Array(1, 1, 2);</script></body></html>",
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match=r"embedded_pcwahl\.html.*html_table"):
        read_html_table(pcwahl_page, key="031590016016")

    wrong_json = tmp_path / "other.json"
    wrong_json.write_text('{"format": "something_else", "schema_version": 1}', encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"other\.json.*report_transcription"):
        read_report_transcription(wrong_json)

    broken_json = tmp_path / "broken.json"
    broken_json.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"broken\.json") as exc_bj:
        read_report_transcription(broken_json)
    assert "report_transcription" in str(exc_bj.value)

    from openpyxl import Workbook

    comp_wb = Workbook()
    comp_ws = comp_wb.active
    assert comp_ws is not None
    comp_ws.title = "Feldbezeichnungen"
    comp_ws.append(["Bundestagswahl 2025 in Testland"])
    comp_ws.append(["Wahlkreis", "D1", "F1"])
    comp_ws.append(["1", "ALP", "ALP"])
    comp_path = tmp_path / "companion.xlsx"
    comp_wb.save(comp_path)

    # Foreign 4-column CSV with a valid companion must refuse naming both format and file.
    portal_csv = tmp_path / "portal.csv"
    portal_csv.write_text("datum;ort;partei;stimmen\n2026-05-01;Nord;A;10\n", encoding="utf-8")
    with pytest.raises(ElectionFileError) as exc_portal:
        read_wahlen_sh_csv(portal_csv, companion=comp_path)
    assert "portal.csv" in str(exc_portal.value)
    assert "wahlen_sh_csv" in str(exc_portal.value)

    # Short 2-column CSV with a valid companion must also name both format and file.
    short_csv = tmp_path / "short.csv"
    short_csv.write_text("col1;col2\n1;2\n", encoding="utf-8")
    with pytest.raises(ElectionFileError) as exc_short:
        read_wahlen_sh_csv(short_csv, companion=comp_path)
    assert "short.csv" in str(exc_short.value)
    assert "wahlen_sh_csv" in str(exc_short.value)

    # Damaged ZIP and ZIP with another CSV must name both format and file.
    damaged_zip = tmp_path / "damaged.zip"
    damaged_zip.write_bytes(b"not a zip archive")
    with pytest.raises(ElectionFileError) as exc_dzip:
        read_federal_zip(damaged_zip)
    assert "damaged.zip" in str(exc_dzip.value)
    assert "federal_zip" in str(exc_dzip.value)

    other_csv_zip = tmp_path / "other_csv.zip"
    with zipfile.ZipFile(other_csv_zip, "w") as zf:
        zf.writestr("btw25_wbz_ergebnisse.csv", "col1;col2\n1;2\n")
    with pytest.raises(ElectionFileError) as exc_ozip:
        read_federal_zip(other_csv_zip)
    assert "other_csv.zip" in str(exc_ozip.value)
    assert "federal_zip" in str(exc_ozip.value)

    # Damaged XLSX and workbook with a code row but mismatched headings.
    damaged_xlsx = tmp_path / "damaged.xlsx"
    damaged_xlsx.write_bytes(b"not an xlsx file")
    with pytest.raises(ElectionFileError) as exc_dxlsx:
        read_state_workbook(damaged_xlsx)
    assert "damaged.xlsx" in str(exc_dxlsx.value)
    assert "state_workbook" in str(exc_dxlsx.value)
    with pytest.raises(ElectionFileError) as exc_dmuni:
        read_municipal_table(damaged_xlsx)
    assert "damaged.xlsx" in str(exc_dmuni.value)
    assert "municipal_table" in str(exc_dmuni.value)

    misaligned_wb = Workbook()
    misaligned_ws = misaligned_wb.active
    assert misaligned_ws is not None
    misaligned_ws.append(["Landtagswahl 2017"])
    misaligned_ws.append(["Kennziffer", "Ort", "Foo", "Bar", "Baz", "Qux", "PartyA"])
    misaligned_ws.append(["", "", "A", "B", "C", "D", "D1"])
    misaligned_ws.append(["01055001", "Test", 100, 80, 2, 78, 78])
    misaligned_path = tmp_path / "misaligned.xlsx"
    misaligned_wb.save(misaligned_path)
    with pytest.raises(ElectionFileError) as exc_mis:
        read_state_workbook(misaligned_path)
    assert "misaligned.xlsx" in str(exc_mis.value)
    assert "state_workbook" in str(exc_mis.value)

    # HTML table of something unrelated must name both format and file.
    unrelated_html = tmp_path / "prices.html"
    unrelated_html.write_text(
        "<html><body><table>"
        "<tr><th>Artikel</th><th>Stimmen</th></tr>"
        "<tr><td>Apfel</td><td>12</td></tr>"
        "</table></body></html>",
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError) as exc_uhtml:
        read_html_table(unrelated_html, key="031590016016")
    assert "prices.html" in str(exc_uhtml.value)
    assert "html_table" in str(exc_uhtml.value)

    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["Alpha", "Beta"])
    ws.append([1, 2])
    wb_path = tmp_path / "other.xlsx"
    wb.save(wb_path)
    with pytest.raises(ElectionFileError, match=r"other\.xlsx.*state_workbook"):
        read_state_workbook(wb_path)
    with pytest.raises(ElectionFileError, match=r"other\.xlsx.*municipal_table"):
        read_municipal_table(wb_path)


def test_read_election_file_dispatches_via_registry_including_new_formats(
    tmp_path: Path,
) -> None:
    """``election_files.read_election_file`` uses the registry instead of a second hardcoded format list."""
    dispatch_path = Path(importlib.import_module("election_files.dispatch").__file__ or "")
    tree = ast.parse(dispatch_path.read_text(encoding="utf-8"))
    imported_modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            imported_modules.add(node.module)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imported_modules.add(alias.name)
    reader_modules = set(reader_functions_by_module())
    assert imported_modules.isdisjoint(reader_modules), (
        f"dispatch.py still hardcodes reader imports: {sorted(imported_modules & reader_modules)}"
    )

    mod_name = "_test_dispatch_invented_csv_reader"
    mod = types.ModuleType(mod_name)

    def _read_invented(
        path: Path,
        *,
        key: str | None = None,
        publisher_url: str | None = None,
    ) -> Reading:
        lines = path.read_text(encoding="utf-8").splitlines()
        if not lines or lines[0] != "INVENTED_FORMAT_V1":
            raise ElectionFileError(f"File {path.name!r} does not fit format 'invented_csv'")
        return Reading(
            document=DocumentMeta(
                filename=path.name,
                sha256="a" * 64,
                publisher_url=publisher_url,
            ),
            election=ElectionMeta(kind="municipal_council", year=2026),
            result_status="final",
            contests=(
                Contest(
                    kind="single",
                    position=1,
                    options=(
                        Option(
                            position=1,
                            kind="list",
                            printed_name="ALP",
                            printed_short="ALP",
                            source_column="ALP",
                        ),
                    ),
                ),
            ),
            units=(
                Unit(
                    area_key=key or "990770042042",
                    number="001",
                    printed_name="Bezirk 001",
                    kind="ballot_box",
                    postal_mode="included",
                    source_ref=f"{path.name}:line 2",
                    areas=(
                        AreaRef(
                            level="municipality",
                            key=key or "990770042042",
                            name="Musterdorf",
                        ),
                    ),
                    contests=(
                        UnitContestResult(
                            contest_kind="single",
                            contest_position=1,
                            turnout=Turnout(entitled=100, voters=80, invalid=0, valid=80),
                            votes=(OptionVote(option_position=1, votes=80),),
                        ),
                    ),
                ),
            ),
        )

    mod.read_invented = _read_invented  # type: ignore[attr-defined]
    sys.modules[mod_name] = mod
    try:
        spec = FormatSpec(
            name="invented_csv",
            file_kinds=("csv",),
            reader=f"{mod_name}:read_invented",
            options=frozenset({"key", "publisher_url"}),
        )
        csv_path = tmp_path / "invented.csv"
        csv_path.write_text("INVENTED_FORMAT_V1\n", encoding="utf-8")
        with registered_format(spec):
            reading = read_election_file(csv_path, key="990770042042")
        assert reading.document.filename == "invented.csv"
        assert len(reading.units) == 1
        assert reading.units[0].area_key == "990770042042"
    finally:
        sys.modules.pop(mod_name, None)


def test_federal_zip_refusal_on_sound_archive_names_format_once(tmp_path: Path) -> None:
    """A sound ZIP without election CSV members names ``federal_zip`` once and is not called corrupt."""
    empty_zip = tmp_path / "sound_no_csv.zip"
    with zipfile.ZipFile(empty_zip, "w") as zf:
        zf.writestr("readme.txt", "not an election")

    for reader in (read_federal_zip, total_federal_zip):
        with pytest.raises(ElectionFileError) as exc_info:
            reader(empty_zip)
        msg = str(exc_info.value)
        assert "sound_no_csv.zip" in msg
        assert msg.count("federal_zip") == 1, f"Expected format once, got: {msg!r}"
        assert "Cannot inspect ZIP archive" not in msg, f"Sound ZIP misreported as corrupt: {msg!r}"
