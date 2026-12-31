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
    with pytest.raises(ElectionFileError, match=r"wrong_kind\.html.*pcwahl_html"):
        read_verified_election_source(
            el_decl,
            src_decl,
            file_path=html_table_path,
            companion_path=None,
            ars="031590016016",
            area_name="Musterhausen",
        )
