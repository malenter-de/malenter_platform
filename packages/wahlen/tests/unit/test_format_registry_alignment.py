"""Unit tests verifying alignment of registry, instance schema, spec and gate."""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from election_files import (
    BUILTIN_FORMATS,
    ElectionFileError,
    all_formats,
    reader_functions_by_module,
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


def _parse_spec_registered_formats(spec_path: Path) -> dict[str, str]:
    """Return ``{format_name: reader_target}`` from ``## Registered formats`` in spec."""
    text = spec_path.read_text(encoding="utf-8")
    in_section = False
    found: dict[str, str] = {}
    row_re = re.compile(r"^\|\s*`([^`]+)`\s*\|\s*[^|]+\|\s*`([^`]+)`\s*\|")
    for line in text.splitlines():
        if line.startswith("## Registered formats"):
            in_section = True
            continue
        if in_section and line.startswith("## "):
            break
        if in_section and (m := row_re.match(line)):
            found[m.group(1)] = m.group(2)
    return found


def test_gate_schema_spec_and_registry_name_same_formats() -> None:
    """The gate, instance schema, reading spec and registry agree on every format and reader."""
    pc = _load_project_checks()

    registry_names = registered_format_names()
    assert registry_names == {spec.name for spec in BUILTIN_FORMATS}

    # Instance schema reads the registry.
    assert known_source_formats() == registry_names

    # Spec table lists the exact same format names and reader targets.
    spec_formats = _parse_spec_registered_formats(SPEC_PATH)
    assert set(spec_formats) == registry_names
    for fmt in all_formats():
        assert spec_formats[fmt.name] == fmt.reader

    # Gate SAFE_INTAKE_READER_FUNCTIONS contains every reader, totals and companion function
    # from the registry, and no stale election_files format reader outside the registry.
    reg_by_mod = reader_functions_by_module()
    gate_fns: dict[str, frozenset[str]] = pc.SAFE_INTAKE_READER_FUNCTIONS
    for mod, fns in reg_by_mod.items():
        assert mod in gate_fns, f"Gate SAFE_INTAKE_READER_FUNCTIONS missing module {mod!r}"
        assert fns <= gate_fns[mod], (
            f"Gate SAFE_INTAKE_READER_FUNCTIONS[{mod!r}] missing {fns - gate_fns[mod]}"
        )


def test_wahlen_reader_and_freeze_contain_no_suffix_dispatch_rules() -> None:
    """Neither ``wahlen.reader`` nor ``wahlen.freeze`` inspects ``.suffix`` to choose a reader."""
    wahlen_src = REPO_ROOT / "packages" / "wahlen" / "src" / "wahlen"
    for filename in ("reader.py", "freeze.py", "_freeze_refs.py"):
        source = (wahlen_src / filename).read_text(encoding="utf-8")
        tree = ast.parse(source, filename=filename)
        suffix_attrs = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and node.attr == "suffix"
        ]
        assert suffix_attrs == [], f"{filename} still accesses .suffix on lines {suffix_attrs}"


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
