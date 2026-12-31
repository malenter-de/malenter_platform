"""Unit tests verifying alignment of registry, instance schema, spec and gate."""

from __future__ import annotations

import ast
import hashlib
import importlib
import importlib.util
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from election_files import (
    BUILTIN_FORMATS,
    ElectionFileError,
    FormatSpec,
    all_formats,
    reader_functions_by_module,
    registered_format,
    registered_format_names,
)
from wahlen.freeze import read_verified_election_source
from wahlen.instance import ElectionDecl, ElectionSourceDecl, known_source_formats
from wahlen.model import BilingualText, SourceMeta

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]
SPEC_PATH = REPO_ROOT / "spec" / "readings" / "election_files.md"


def _load_project_checks() -> Any:
    scripts_dir = str(REPO_ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    spec = importlib.util.spec_from_file_location(
        "project_checks_registry_test", REPO_ROOT / "scripts" / "project_checks.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _parse_spec_registered_formats(spec_path: Path) -> dict[str, tuple[str, str, str, str, str]]:
    """Return ``{format_name: (file_kinds, reader, options, companion, area_totals)}`` from spec."""
    text = spec_path.read_text(encoding="utf-8")
    in_section = False
    found: dict[str, tuple[str, str, str, str, str]] = {}
    for line in text.splitlines():
        if line.startswith("## Registered formats"):
            in_section = True
            continue
        if in_section and line.startswith("## "):
            break
        if not in_section or not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 6 or cells[0] in ("Format", "---") or cells[0].startswith("---"):
            continue
        m = re.fullmatch(r"`([^`]+)`", cells[0])
        if m is None:
            continue
        found[m.group(1)] = (cells[1], cells[2], cells[3], cells[4], cells[5])
    return found


def _backtick_tokens(cell: str) -> tuple[str, ...]:
    return tuple(re.findall(r"`([^`]+)`", cell))


def test_gate_schema_spec_and_registry_name_same_formats() -> None:
    """The gate, instance schema, reading spec (all 6 columns) and registry agree."""
    pc = _load_project_checks()

    registry_names = registered_format_names()
    assert registry_names == {spec.name for spec in BUILTIN_FORMATS}

    # Instance schema reads the registry.
    assert known_source_formats() == registry_names

    # Spec table lists the exact same format names and all 5 metadata columns.
    spec_formats = _parse_spec_registered_formats(SPEC_PATH)
    assert set(spec_formats) == registry_names
    for fmt in all_formats():
        kinds_cell, reader_cell, opts_cell, comp_cell, totals_cell = spec_formats[fmt.name]
        # Column 2: File kinds (+ source file kinds when needs_transcription)
        expected_kinds = fmt.file_kinds + (fmt.source_file_kinds or ())
        assert _backtick_tokens(kinds_cell) == expected_kinds, (
            f"{fmt.name}: spec File kinds {kinds_cell!r} != {expected_kinds!r}"
        )
        # Column 3: Reader target
        assert _backtick_tokens(reader_cell) == (fmt.reader,), (
            f"{fmt.name}: spec Reader {reader_cell!r} != {fmt.reader!r}"
        )
        # Column 4: Options
        assert frozenset(_backtick_tokens(opts_cell)) == fmt.options, (
            f"{fmt.name}: spec Options {opts_cell!r} != {fmt.options!r}"
        )
        # Column 5: Companion requirement
        if fmt.needs_companion:
            assert _backtick_tokens(comp_cell) == (fmt.companion_kind, fmt.companion_reader), (
                f"{fmt.name}: spec Companion {comp_cell!r}"
            )
        elif fmt.needs_transcription:
            assert "transcription" in comp_cell.lower()
            assert _backtick_tokens(comp_cell) == ()
        else:
            assert comp_cell == "no", f"{fmt.name}: spec Companion {comp_cell!r}"
        # Column 6: Area totals
        if fmt.can_total_area:
            assert _backtick_tokens(totals_cell) == (fmt.totals_reader, *fmt.totals_area_levels), (
                f"{fmt.name}: spec Area totals {totals_cell!r}"
            )
        else:
            assert totals_cell == "no", f"{fmt.name}: spec Area totals {totals_cell!r}"

    # Gate SAFE_INTAKE_READER_FUNCTIONS contains every reader, totals and companion function
    # from the registry, no static entry duplicates a registry module, and every gate entry
    # resolves to a real callable.
    reg_by_mod = reader_functions_by_module()
    gate_fns: dict[str, frozenset[str]] = pc.SAFE_INTAKE_READER_FUNCTIONS
    static_fns: dict[str, frozenset[str]] = pc._STATIC_SAFE_INTAKE_READER_FUNCTIONS
    overlap = set(static_fns) & set(reg_by_mod)
    assert overlap == set(), f"Stale election_files format reader in static gate table: {overlap}"
    for mod, fns in reg_by_mod.items():
        assert mod in gate_fns, f"Gate SAFE_INTAKE_READER_FUNCTIONS missing module {mod!r}"
        assert fns <= gate_fns[mod], (
            f"Gate SAFE_INTAKE_READER_FUNCTIONS[{mod!r}] missing {fns - gate_fns[mod]}"
        )
    for mod, fns in gate_fns.items():
        loaded = importlib.import_module(mod)
        for fn in fns:
            target = getattr(loaded, fn, None)
            assert callable(target), f"Gate entry {mod}:{fn} does not resolve to a callable"


def test_wahlen_package_contains_no_suffix_or_format_name_rules() -> None:
    """No module in ``wahlen`` inspects ``.suffix``, names a built-in format, or calls ``dispatch``."""
    wahlen_src = REPO_ROOT / "packages" / "wahlen" / "src" / "wahlen"
    builtin_names = registered_format_names()
    forbidden_literals = builtin_names | {f"{n}_totals" for n in builtin_names}
    for py_path in sorted(wahlen_src.rglob("*.py")):
        rel = py_path.relative_to(wahlen_src).as_posix()
        source = py_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=rel)
        suffix_attrs = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and node.attr == "suffix"
        ]
        assert suffix_attrs == [], f"{rel} still accesses .suffix on lines {suffix_attrs}"

        format_literals = [
            (node.lineno, node.value)
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and (
                node.value in forbidden_literals
                or node.value == "election_files.dispatch:read_election_file"
            )
        ]
        assert format_literals == [], (
            f"{rel} still hardcodes format or dispatch literal(s): {format_literals}"
        )

        format_defs = [
            (node.lineno, node.name)
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and any(fmt in node.name for fmt in builtin_names)
        ]
        assert format_defs == [], f"{rel} still defines format-named helper(s): {format_defs}"


def test_declared_format_mismatch_on_shared_file_kind_names_both_format_and_file(
    tmp_path: Path,
    sandbox_worker_without_bwrap: None,
) -> None:
    """When a file has a valid ending for a shared kind but wrong content, refusal names both."""
    _ = sandbox_worker_without_bwrap

    html_table_path = tmp_path / "wrong_kind.html"
    html_table_path.write_text(
        "<html><body><table><tr><td>Nothing</td></tr></table></body></html>",
        encoding="utf-8",
    )
    sha = hashlib.sha256(html_table_path.read_bytes()).hexdigest()
    src_decl = ElectionSourceDecl(
        meta=SourceMeta(
            id="src-wrong-html",
            publisher="Test Office",
            title="Wrong HTML",
            official_url="https://example.invalid/wrong_kind.html",
            sha256=sha,
            retrieved_on=date(2026, 12, 25),
            licence=None,
            channel="official",
            role="primary",
        ),
        format="pcwahl_html",
        file="wrong_kind.html",
    )
    el_decl = ElectionDecl(
        slug="gemeindewahl-2026",
        kind="municipal_council",
        election_date=date(2026, 5, 10),
        round=1,
        title=BilingualText(de="Wahl", en="Election"),
        sources=(src_decl,),
    )
    with pytest.raises(ElectionFileError) as exc_info:
        read_verified_election_source(
            el_decl,
            src_decl,
            file_path=html_table_path,
            companion_path=None,
            ars="031590016016",
            area_name="Musterhausen",
        )
    msg = str(exc_info.value)
    assert "src-wrong-html" in msg
    assert "wrong_kind.html" in msg
    assert "pcwahl_html" in msg


def test_every_registered_format_refuses_wrong_content_naming_both_through_wahlen_reader(
    tmp_path: Path,
    sandbox_worker_without_bwrap: None,
) -> None:
    """Every built-in format refuses wrong-content files via wahlen.reader naming format and file."""
    import zipfile

    from openpyxl import Workbook

    from wahlen.reader import read_election_file_sandboxed

    _ = sandbox_worker_without_bwrap

    comp_wb = Workbook()
    comp_ws = comp_wb.active
    assert comp_ws is not None
    comp_ws.title = "Feldbezeichnungen"
    comp_ws.append(["Bundestagswahl 2025 in Testland"])
    comp_ws.append(["Wahlkreis", "D1", "F1"])
    comp_ws.append(["1", "ALP", "ALP"])
    comp_path = tmp_path / "comp.xlsx"
    comp_wb.save(comp_path)

    wrong_zip = tmp_path / "wrong.zip"
    with zipfile.ZipFile(wrong_zip, "w") as zf:
        zf.writestr("btw25_wbz_ergebnisse.csv", "a;b\n1;2\n")

    wrong_xlsx = tmp_path / "wrong.xlsx"
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["Alpha", "Beta"])
    ws.append([1, 2])
    wb.save(wrong_xlsx)

    wrong_csv = tmp_path / "foreign.csv"
    wrong_csv.write_text("datum;ort;partei;stimmen\n2026-05-01;Nord;A;10\n", encoding="utf-8")

    wrong_js = tmp_path / "wrong.js"
    wrong_js.write_text("// not pc-wahl\n", encoding="utf-8")

    wrong_html = tmp_path / "wrong.html"
    wrong_html.write_text(
        "<html><body><table><tr><th>Artikel</th><th>Stimmen</th></tr>"
        "<tr><td>Apfel</td><td>12</td></tr></table></body></html>",
        encoding="utf-8",
    )

    wrong_pdf = tmp_path / "wrong.pdf"
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >>\nendobj\n",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    wrong_pdf.write_bytes(bytes(buf))

    wrong_json = tmp_path / "wrong.json"
    wrong_json.write_text('{"format": "other_tool", "schema_version": 1}', encoding="utf-8")

    cases: list[tuple[str, Path, dict[str, Any]]] = [
        ("federal_zip", wrong_zip, {}),
        ("federal_kerg_zip", wrong_zip, {"member": "ew1984_kerg.csv"}),
        ("state_workbook", wrong_xlsx, {}),
        ("municipal_table", wrong_xlsx, {}),
        ("wahlen_sh_csv", wrong_csv, {"companion": comp_path}),
        ("pcwahl_js", wrong_js, {"key": "031590016016"}),
        ("pcwahl_html", wrong_html, {"key": "031590016016"}),
        ("html_table", wrong_html, {"key": "031590016016"}),
        ("pdf_table", wrong_pdf, {"key": "031590016016"}),
        ("report_transcription", wrong_json, {}),
    ]
    assert {fmt for fmt, _, _ in cases} == registered_format_names()

    for fmt, fpath, extra_kwargs in cases:
        with pytest.raises(ElectionFileError) as exc:
            read_election_file_sandboxed(fpath, source_format=fmt, **extra_kwargs)
        msg = str(exc.value)
        assert fmt in msg, f"{fmt}: missing format name in {msg!r}"
        assert fpath.name in msg, f"{fmt}: missing filename in {msg!r}"

    # Kind mismatch also names both declared format and filename (and source id in freeze).
    with pytest.raises(ElectionFileError) as exc_kind:
        read_election_file_sandboxed(wrong_csv, source_format="federal_zip")
    assert "federal_zip" in str(exc_kind.value)
    assert "foreign.csv" in str(exc_kind.value)
    assert "Declared format" in str(exc_kind.value)


def test_standalone_read_without_format_refuses_json_and_reaches_second_csv_format(
    tmp_path: Path,
    sandbox_worker_without_bwrap: None,
) -> None:
    """Standalone read refuses .json without --format and reaches a second registered CSV format."""
    from wahlen.reader import read_election_file_sandboxed

    _ = sandbox_worker_without_bwrap

    # Standalone .json transcription files require an explicit --format declaration.
    json_path = tmp_path / "sample.json"
    json_path.write_text(
        json.dumps({"format": "election_report_transcription", "schema_version": 1}),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match=r"json.*sample\.json|sample\.json.*json"):
        read_election_file_sandboxed(json_path)

    # Registering a second CSV format makes it reachable via standalone read without --format.
    reader_dir = tmp_path / "custom_csv_pkg"
    reader_dir.mkdir()
    (reader_dir / "toy_csv_reader.py").write_text(
        """from __future__ import annotations
import csv, hashlib
from datetime import date
from pathlib import Path
from election_files.reading import (
    AreaRef, Contest, DocumentMeta, ElectionFileError, ElectionMeta,
    Option, OptionVote, Reading, Turnout, Unit, UnitContestResult,
)

def read_toy_csv(path: Path, *, key: str | None = None, publisher_url: str | None = None) -> Reading:
    rows = list(csv.DictReader(path.read_text(encoding="utf-8").splitlines(), delimiter=";"))
    if not rows or set(rows[0]) != {"unit", "entitled", "voters", "valid", "a_votes"}:
        raise ElectionFileError(f"{path.name} does not fit toy_csv")
    r = rows[0]
    area_key = key or "031590016016"
    return Reading(
        document=DocumentMeta(sha256=hashlib.sha256(path.read_bytes()).hexdigest(), filename=path.name, publisher_url=publisher_url),
        election=ElectionMeta(kind="municipal_council", election_date=date(2026, 5, 10), year=2026, round=1),
        result_status="final",
        contests=(Contest(kind="single", position=1, options=(Option(1, "list", "A", "A", "a_votes"),)),),
        units=(Unit(area_key=area_key, number=r["unit"], printed_name=None, kind="ballot_box", postal_mode="included", source_ref=f"{path.name}:line 2", areas=(AreaRef("municipality", area_key, None),), contests=(UnitContestResult("single", 1, Turnout(entitled=int(r["entitled"]), voters=int(r["voters"]), invalid=0, valid=int(r["valid"])), (OptionVote(1, int(r["a_votes"])),)),), area_key_source="read"),),
        printed_totals=(),
        notes=(),
    )
""",
        encoding="utf-8",
    )
    csv_path = tmp_path / "toy.csv"
    csv_path.write_text(
        "unit;entitled;voters;valid;a_votes\n001;100;80;80;80\n",
        encoding="utf-8",
    )
    sys.path.insert(0, str(reader_dir))
    try:
        spec = FormatSpec(
            name="toy_csv",
            file_kinds=("csv",),
            reader="toy_csv_reader:read_toy_csv",
            options=frozenset({"key", "publisher_url"}),
            extra_ro_binds=(reader_dir,),
        )
        with registered_format(spec):
            reading = read_election_file_sandboxed(csv_path, key="031590016016")
        assert reading.units[0].number == "001"
    finally:
        sys.path.remove(str(reader_dir))


def test_multi_field_constructors_use_keyword_arguments() -> None:
    """Multi-field election row/unit constructors in wahlen.model and election_files.pcwahl use keyword args."""
    checks: list[tuple[Path, frozenset[str]]] = [
        (
            REPO_ROOT / "packages" / "wahlen" / "src" / "wahlen" / "model.py",
            frozenset({"TurnoutRow", "UnitContestRow", "OptionSeatRow", "VoteRow", "NoteRow"}),
        ),
        (
            REPO_ROOT / "packages" / "wahlen" / "src" / "wahlen" / "_model_convert.py",
            frozenset({"TurnoutRow", "UnitContestRow", "OptionSeatRow", "VoteRow", "NoteRow"}),
        ),
        (
            REPO_ROOT / "packages" / "election_files" / "src" / "election_files" / "pcwahl.py",
            frozenset({"_parse_pcwahl_core", "Unit", "UnitContestResult", "ReadingNote"}),
        ),
        (
            REPO_ROOT
            / "packages"
            / "election_files"
            / "src"
            / "election_files"
            / "_pcwahl_seats.py",
            frozenset({"Unit", "UnitContestResult", "ReadingNote"}),
        ),
    ]
    for path, targets in checks:
        assert path.is_file(), f"Expected module not found: {path}"
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=path.name)
        positional: list[tuple[int, str, int]] = []
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in targets
                and node.args
            ):
                positional.append((node.lineno, node.func.id, len(node.args)))
        assert positional == [], (
            f"{path.name} passes positional arguments to multi-field constructors: {positional}"
        )
