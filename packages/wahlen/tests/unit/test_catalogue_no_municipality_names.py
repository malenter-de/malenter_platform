"""Guard test: no shared catalogue file names any municipality declared in ``instances/``."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]
INSTANCES_DIR = REPO_ROOT / "instances"
CATALOGUE_DIR = REPO_ROOT / "packages" / "wahlen" / "src" / "wahlen" / "data" / "catalogue"


def _collect_instance_municipality_terms(instances_dir: Path) -> tuple[str, ...]:
    """Read municipality names, folder names, ARS keys and localities from ``instances/``."""
    terms: set[str] = set()
    if not instances_dir.is_dir():
        return ()
    for inst_dir in sorted(instances_dir.iterdir()):
        if not inst_dir.is_dir():
            continue
        inst_toml = inst_dir / "instance.toml"
        if not inst_toml.is_file():
            continue
        terms.add(inst_dir.name.strip())
        raw = tomllib.loads(inst_toml.read_text(encoding="utf-8"))
        area = raw.get("area")
        if isinstance(area, dict):
            name = area.get("name")
            if isinstance(name, str) and name.strip():
                terms.add(name.strip())
            ars = area.get("ars")
            if isinstance(ars, str) and ars.strip():
                terms.add(ars.strip())
            for fk in area.get("former_keys", ()):
                if isinstance(fk, dict):
                    fk_ars = fk.get("ars")
                    if isinstance(fk_ars, str) and fk_ars.strip():
                        terms.add(fk_ars.strip())
            for loc in area.get("localities", ()):
                if isinstance(loc, dict):
                    loc_name = loc.get("name")
                    if isinstance(loc_name, str) and loc_name.strip():
                        terms.add(loc_name.strip())
                    loc_slug = loc.get("slug")
                    if isinstance(loc_slug, str) and loc_slug.strip():
                        terms.add(loc_slug.strip())
    return tuple(sorted((t for t in terms if t), key=lambda s: (-len(s), s.casefold())))


def _iter_toml_strings(value: Any, prefix: str = "") -> Iterable[tuple[str, str]]:
    if isinstance(value, str):
        yield prefix, value
    elif isinstance(value, dict):
        for k, v in value.items():
            child = f"{prefix}.{k}" if prefix else str(k)
            yield from _iter_toml_strings(v, child)
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            child = f"{prefix}[{idx}]"
            yield from _iter_toml_strings(item, child)


def find_municipality_mentions(
    catalogue_dir: Path,
    terms: Iterable[str],
    *,
    relative_to: Path = REPO_ROOT,
) -> list[str]:
    """Return every match of ``terms`` inside TOML values or lines under ``catalogue_dir``."""
    ordered = sorted({t for t in terms if t}, key=lambda s: (-len(s), s.casefold()))
    if not ordered:
        return []
    term_patterns = [
        re.escape(t)
        + (r"s?" if t[-1].isalpha() and t[-1].casefold() not in ("s", "ß", "x", "z") else "")
        for t in ordered
    ]
    pattern = re.compile(
        r"(?<![A-Za-zÄÖÜäöüß0-9_])(" + "|".join(term_patterns) + r")(?![A-Za-zÄÖÜäöüß0-9_])",
        re.IGNORECASE,
    )
    violations: list[str] = []
    for path in sorted(catalogue_dir.rglob("*.toml")):
        try:
            label = path.relative_to(relative_to).as_posix()
        except ValueError:
            label = str(path)
        raw_text = path.read_text(encoding="utf-8")
        parsed = tomllib.loads(raw_text)
        seen_in_values: set[str] = set()
        for field_path, text in _iter_toml_strings(parsed):
            for match in pattern.finditer(text):
                token = match.group(0)
                seen_in_values.add(token.casefold())
                violations.append(f"{label} ({field_path}): names {token!r}")
        for lineno, line in enumerate(raw_text.splitlines(), start=1):
            stripped = line.lstrip()
            if not stripped.startswith("#"):
                continue
            for match in pattern.finditer(stripped):
                violations.append(f"{label}:{lineno} (comment): names {match.group(0)!r}")
    return violations


def test_shared_catalogue_names_no_instance_municipality() -> None:
    """No text in the shared catalogue names any municipality declared under ``instances/``."""
    terms = _collect_instance_municipality_terms(INSTANCES_DIR)
    assert terms, "Expected at least one municipality under instances/"
    violations = find_municipality_mentions(CATALOGUE_DIR, terms)
    assert not violations, "\n".join(violations)


def test_catalogue_municipality_guard_catches_injected_name(tmp_path: Path) -> None:
    """Guard fails on bare, possessive and German genitive mentions in values or comments."""
    terms = _collect_instance_municipality_terms(INSTANCES_DIR)
    assert terms
    sample_term = terms[0]
    genitive_term = next(
        t for t in terms if t.isalpha() and t[-1].casefold() not in ("s", "ß", "x", "z")
    )
    cat_dir = tmp_path / "catalogue"
    cat_dir.mkdir()
    bad_file = cat_dir / "publisher.toml"
    bad_file.write_text(
        f"# Note mentioning {sample_term}\n"
        f'terms = "Verified on {sample_term}\'s rows."\n'
        f'genitive = "Geprüft an {genitive_term}s Zeilen."\n',
        encoding="utf-8",
    )
    hits = find_municipality_mentions(cat_dir, terms, relative_to=tmp_path)
    assert any("(terms)" in hit for hit in hits), f"Expected value hit, got {hits}"
    assert any("(genitive)" in hit for hit in hits), f"Expected German genitive hit, got {hits}"
    assert any("(comment)" in hit for hit in hits), f"Expected comment hit, got {hits}"
