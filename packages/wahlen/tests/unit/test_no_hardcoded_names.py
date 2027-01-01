"""Guard test: no package code names a country, year, 12-digit ARS, or party.

Municipality, place, county and state names are enforced across all general code
by the gate's ``Area Names`` stage in ``scripts/project_checks.py``. This test
keeps the elections-specific guards that the gate does not cover: country names,
hardcoded years, 12-digit ARS keys, and party/alliance names from
``national_parties.toml``.
"""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]
WAHLEN_SRC = REPO_ROOT / "packages" / "wahlen" / "src" / "wahlen"
ELECTION_FILES_TOTALS = (
    REPO_ROOT / "packages" / "election_files" / "src" / "election_files" / "area_totals.py",
    REPO_ROOT / "packages" / "election_files" / "src" / "election_files" / "_totals_acc.py",
    REPO_ROOT / "packages" / "election_files" / "src" / "election_files" / "federal_totals.py",
    REPO_ROOT / "packages" / "election_files" / "src" / "election_files" / "state_totals.py",
    REPO_ROOT
    / "packages"
    / "election_files"
    / "src"
    / "election_files"
    / "state_workbook_totals.py",
    REPO_ROOT / "packages" / "election_files" / "src" / "election_files" / "wahlen_sh_totals.py",
)

# Party abbreviations that collide with ordinary English/German words,
# file extensions or single-letter SQL table aliases in source code.
_NATURAL_WORD_COLLISIONS = frozenset(
    {
        "v",  # V-Partei³ vs single-letter SQL alias `v.votes`
        "auf",  # AUF vs German preposition "auf"
        "pdf",  # PdF vs `.pdf` file extension
        "pass",  # PASS vs English verb "pass"
    }
)
# Official licence name contains "Deutschland" (not a reference-area check).
_ALLOWED_LICENCE_SUBSTRINGS = ("Datenlizenz Deutschland",)
# German cities not declared under instances/ or reference_areas.toml, kept from
# the former municipality guard so removing it does not weaken coverage.
_EXTRA_CITIES: tuple[str, ...] = ("kiel", "lübeck", "münchen")


def _load_registry_names() -> set[str]:
    names: set[str] = set(_EXTRA_CITIES)
    ref_raw = tomllib.loads((WAHLEN_SRC / "data" / "reference_areas.toml").read_text("utf-8"))
    country_name = ref_raw.get("country", {}).get("name", {})
    for lang in ("de", "en"):
        if isinstance(country_name.get(lang), str):
            names.add(country_name[lang].casefold())

    parties_raw = tomllib.loads((WAHLEN_SRC / "data" / "national_parties.toml").read_text("utf-8"))
    for section in ("parties", "alliances"):
        for item in parties_raw.get(section, ()):
            for field in ("key", "short_name", "name"):
                val = item.get(field)
                if isinstance(val, str):
                    cleaned = val.strip().casefold()
                    if cleaned and cleaned not in _NATURAL_WORD_COLLISIONS:
                        names.add(cleaned)
    return names


def _docstring_node_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and node.body
        ):
            first = node.body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                ids.add(id(first.value))
    return ids


def _find_violations(source: str, label: str) -> list[str]:
    forbidden_terms = sorted(_load_registry_names(), key=len, reverse=True)
    term_re = re.compile(
        r"(?<![A-Za-zÄÖÜäöüß0-9_])("
        + "|".join(re.escape(t) for t in forbidden_terms)
        + r")(?![A-Za-zÄÖÜäöüß0-9_])",
        re.IGNORECASE,
    )
    year_str_re = re.compile(r"\b(19[5-9]\d|20[0-3]\d)\b")
    ars_re = re.compile(r"\b\d{12}\b")
    tree = ast.parse(source, filename=label)
    docs = _docstring_node_ids(tree)
    violations: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant):
            continue
        if isinstance(node.value, str) and id(node) not in docs:
            cleaned_val = node.value
            for allowed in _ALLOWED_LICENCE_SUBSTRINGS:
                cleaned_val = cleaned_val.replace(allowed, "")
            for match in term_re.finditer(cleaned_val):
                violations.append(f"{label}:{node.lineno}: string names {match.group(0)!r}")
            for match in year_str_re.finditer(node.value):
                violations.append(f"{label}:{node.lineno}: string names year {match.group(0)!r}")
            for match in ars_re.finditer(node.value):
                violations.append(
                    f"{label}:{node.lineno}: string names 12-digit key {match.group(0)!r}"
                )
        elif type(node.value) is int and 1949 <= node.value <= 2035:
            violations.append(f"{label}:{node.lineno}: integer literal names year {node.value}")
    return violations


def test_no_package_code_names_municipality_state_year_or_party() -> None:
    """No Python module in ``wahlen`` or federal totals hardcodes area/state/year/party names."""
    files = [*sorted(WAHLEN_SRC.rglob("*.py")), *ELECTION_FILES_TOTALS]
    violations: list[str] = []
    for path in files:
        violations.extend(
            _find_violations(path.read_text(encoding="utf-8"), str(path.relative_to(REPO_ROOT)))
        )
    assert not violations, "\n".join(violations)


def test_guard_catches_all_registry_parties_country_and_twelve_digit_ars() -> None:
    """Guard loads every party/alliance from ``national_parties.toml`` and refuses 12-digit ARS."""
    names = _load_registry_names()
    for expected in ("volt", "die-linke", "freie-waehler", "cdu-csu", "deutschland", "germany"):
        assert expected in names, f"Registry term {expected!r} missing from guard"
    for snippet in (
        'X = "volt"',
        'X = "die-linke"',
        'X = "freie-waehler"',
        'X = "010550028028"',
        'X = "000000000000"',
        'X = "Kiel"',
        'X = "Lübeck"',
        'X = "München"',
    ):
        assert _find_violations(snippet, "<snippet>"), f"Guard missed {snippet}"
