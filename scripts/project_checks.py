"""The project's own stages of the quality gate. Rendered once, never updated.

scripts/check.py is the template's and is overwritten by every template
update; this file is the project's and is never touched again after the
scaffold. Whatever the gate has to check that only this project knows -- a
vendored building block, a data catalogue, an import boundary -- goes here, so
check.py stays byte-identical to the template's and an update never has to
merge around it.

Names check.py reads, every one optional:

    STAGES                   (name, callable) pairs, run right after
                             "Docs Integrity"; a stage prints what is wrong and
                             calls sys.exit(1), or returns to pass. One named
                             "Docs Integrity" replaces the template's stage
    STAGE_GROUPS             {stage name: group}: the group a stage runs in,
                             default "project". Groups run at the same time
                             (python, rust, web, typst, repo, project); a stage
                             that reads what another writes joins its group
    STAGE_INPUTS             {stage name: [glob, ...]}: the files a stage reads,
                             its own code outside scripts/ included; while
                             none changed since it passed, it is skipped. No
                             entry, no skip. `**` spans directories
    TYPE_TARGETS             paths ty checks; empty means the default, src/
    TYPST_HANDWRITTEN_EXTRA  hand-written Typst outside main.typ, config.typ
                             and chapters/, for the "Typst Format Check"
    MAIL_ADDRESSES           {address: reason}: the e-mail addresses that may
                             stand in this repository, for "Mail Addresses";
                             "*@domain" approves every address of a domain
    MAIL_ADDRESS_PATHS       {glob: reason}: files that hold addresses by
                             nature (a mailbox catalogue) and are not read

`make_cmd_runner` in check.py wraps a subprocess into a stage the same way.
Both dicts may name a template stage too.
"""

from __future__ import annotations

import ast
import collections
import difflib
import re
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from common import PROJECT_ROOT

# Packages under packages/ that are not dataset application packages:
# malenter owns the shared mechanics; budget_pdf is a pure document reader.
_NON_APPLICATION_PACKAGES = frozenset({"malenter", "budget_pdf"})

# Similarity threshold matching the review's AST duplication audit (kiss_dup.py).
_AST_SIMILARITY_THRESHOLD = 0.80

# Shared dataset mechanics owned by packages/malenter. No dataset application
# package may define a top-level function or class with any of these names
# (importing and re-exporting from malenter is fine).
MALENTER_OWNED_SYMBOLS: frozenset[str] = frozenset(
    {
        "AreaConfig",
        "InstanceConfigError",
        "LoadError",
        "sha256_file",
        "parse_fetched_at",
        "_ensure_area",
        "_ensure_source",
        "_ensure_document",
        "_read_toml",
        "_resolve_source_toml",
        "_field_error",
        "_require_non_empty_str",
        "_optional_non_empty_str",
        "_validate_url",
        "_populate_release_dir",
        "_stage_release_files",
    }
)

# Remaining cross-package AST duplicates or malenter-owned symbol names left on
# purpose, keyed by (repo-relative path, symbol name) -> reason. Stale entries
# fail the gate so this list may only shrink.
ALLOWED_PY_DUPLICATES: dict[tuple[str, str], str] = {
    (
        "packages/haushalt/src/haushalt/release.py",
        "_populate_release_dir",
    ): "Multi-table budget release run stays in haushalt (hh-arch-shared req 2)",
    (
        "packages/haushalt/src/haushalt/release.py",
        "_stage_release_files",
    ): "Multi-table budget release run stays in haushalt (hh-arch-shared req 2)",
    (
        "packages/finanzstatistik/src/finanzstatistik/release.py",
        "write_release_files",
    ): "Thin dataset-specific public wrapper forwarding indicator_rows/sources to malenter.release.write_table_release_files",
    (
        "packages/finanzstatistik/src/finanzstatistik/release.py",
        "format_release_summary",
    ): "Thin dataset-specific public wrapper formatting FinanceStatsReleaseResult via malenter.release.format_table_release_summary",
    (
        "packages/finanzstatistik/src/finanzstatistik/debt_reader.py",
        "_norm_cell",
    ): "4-line openpyxl cell normalisation helper specific to xlsx readers (malenter does not depend on openpyxl)",
    (
        "packages/finanzstatistik/src/finanzstatistik/debt_reader.py",
        "_cell_at",
    ): "2-line bounds-checked row indexing helper specific to xlsx readers (malenter does not depend on openpyxl)",
    (
        "packages/finanzstatistik/src/finanzstatistik/realsteuer_reader.py",
        "_cell_at",
    ): "2-line bounds-checked row indexing helper specific to xlsx readers (malenter does not depend on openpyxl)",
}

# Patterns that belong in web/*/src/lib/api/frozen.ts and must not be
# duplicated across dataset API clients.
_WEB_API_FORBIDDEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ARS_PATTERN", re.compile(r"\bconst\s+ARS_PATTERN\b")),
    ("assertArs", re.compile(r"\bfunction\s+assertArs\b")),
    ("formatAreaLabel", re.compile(r"\bfunction\s+formatAreaLabel\b")),
    ("JSON.parse", re.compile(r"\bJSON\.parse\s*\(")),
    ("readFile", re.compile(r"\breadFile\s*\(")),
)

# Intentional web API exceptions, keyed by (repo-relative path, pattern name)
# -> reason. Stale entries fail the gate so this list may only shrink.
ALLOWED_WEB_API_EXCEPTIONS: dict[tuple[str, str], str] = {
    (
        "web/haushalt/src/lib/api/client.ts",
        "JSON.parse",
    ): "Parses haushalt's cached manifest.json including haushalt-specific assigned framework codes",
    (
        "web/haushalt/src/lib/api/client.ts",
        "readFile",
    ): "Reads manifest.json (with stat cache) and OpenAPI YAML specs for the data page",
    (
        "web/haushalt/src/lib/api/finance-stats.ts",
        "readFile",
    ): "Reads indicators.csv beside FINANZSTATISTIK_API_DIR to collect per-source publisher file URLs",
    (
        "web/haushalt/src/lib/api/instance.ts",
        "readFile",
    ): "Reads instance.toml for English area names; goes when topics.ts finds the file through it",
    (
        "web/haushalt/src/lib/api/topics.ts",
        "readFile",
    ): "Reads instance.toml and topics.toml to load curated budget topic definitions",
}


def find_shared_mechanics_violations(
    root: Path = PROJECT_ROOT,
    *,
    allowed_py_duplicates: Mapping[tuple[str, str], str] = ALLOWED_PY_DUPLICATES,
    allowed_web_exceptions: Mapping[tuple[str, str], str] = ALLOWED_WEB_API_EXCEPTIONS,
) -> list[str]:
    """Return every shared-mechanics duplication violation found under ``root``.

    Checks:
    1. No Python dataset application package defines a top-level function or
       class owned by ``packages/malenter``.
    2. No two Python dataset application packages define top-level functions or
       classes of the same name with AST similarity >= 0.80, except entries
       explicitly justified in ``allowed_py_duplicates``.
    3. No web API client under ``web/*/src/lib/api/*.ts`` (outside
       ``frozen.ts``) re-implements frozen-API mechanics, except entries
       explicitly justified in ``allowed_web_exceptions``.
    4. Every entry in either allowlist has a non-empty reason and still matches
       a real file/pattern, so the allowlists may only shrink.
    """
    violations: list[str] = []

    for key, reason in allowed_py_duplicates.items():
        if not reason.strip():
            violations.append(f"ALLOWED_PY_DUPLICATES[{key!r}] has an empty reason")
    for key, reason in allowed_web_exceptions.items():
        if not reason.strip():
            violations.append(f"ALLOWED_WEB_API_EXCEPTIONS[{key!r}] has an empty reason")

    packages_dir = root / "packages"
    by_name: dict[str, list[tuple[str, str, int, int, str]]] = collections.defaultdict(list)
    matched_py_allowlist: set[tuple[str, str]] = set()
    if packages_dir.is_dir():
        # Index malenter first (excluding migrations) so any dataset package
        # copying shared mechanics out of malenter is flagged on the first copy.
        core_src = packages_dir / "malenter" / "src" / "malenter"
        if core_src.is_dir():
            for py_file in sorted(core_src.rglob("*.py")):
                if "migrations" in py_file.parts:
                    continue
                rel_path = py_file.relative_to(root).as_posix()
                tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel_path)
                for node in tree.body:
                    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        continue
                    line_count = (node.end_lineno or node.lineno) - node.lineno + 1
                    by_name[node.name].append(
                        ("malenter", rel_path, node.lineno, line_count, ast.dump(node))
                    )

        for pkg_dir in sorted(packages_dir.iterdir()):
            if not pkg_dir.is_dir() or pkg_dir.name in _NON_APPLICATION_PACKAGES:
                continue
            src_pkg = pkg_dir / "src" / pkg_dir.name
            if not src_pkg.is_dir():
                continue
            for py_file in sorted(src_pkg.rglob("*.py")):
                rel_path = py_file.relative_to(root).as_posix()
                tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel_path)
                for node in tree.body:
                    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        continue
                    if node.name in MALENTER_OWNED_SYMBOLS:
                        allow_key = (rel_path, node.name)
                        if allow_key in allowed_py_duplicates:
                            matched_py_allowlist.add(allow_key)
                        else:
                            violations.append(
                                f"{rel_path}:{node.lineno}: defines {node.name!r}, "
                                "which belongs in packages/malenter"
                            )
                    line_count = (node.end_lineno or node.lineno) - node.lineno + 1
                    by_name[node.name].append(
                        (pkg_dir.name, rel_path, node.lineno, line_count, ast.dump(node))
                    )

    for name, entries in sorted(by_name.items()):
        if len({entry[0] for entry in entries}) < 2:
            continue
        seen: list[tuple[str, str, int, int, str]] = []
        for entry in entries:
            pkg, rel_path, lineno, line_count, dump = entry
            if pkg == "malenter":
                seen.append(entry)
                continue
            best_sim = 0.0
            best_peer: str | None = None
            for peer_pkg, peer_rel, peer_line, _peer_len, peer_dump in seen:
                if peer_pkg == pkg:
                    continue
                matcher = difflib.SequenceMatcher(None, dump, peer_dump, autojunk=False)
                # Two cheap upper bounds first: ratio() is quadratic, and most
                # pairs of one name differ too much to need it.
                if (
                    min(matcher.real_quick_ratio(), matcher.quick_ratio())
                    < _AST_SIMILARITY_THRESHOLD
                ):
                    continue
                sim = matcher.ratio()
                if sim > best_sim:
                    best_sim = sim
                    best_peer = f"{peer_rel}:{peer_line}"
            if best_sim >= _AST_SIMILARITY_THRESHOLD:
                allow_key = (rel_path, name)
                if allow_key in allowed_py_duplicates:
                    matched_py_allowlist.add(allow_key)
                else:
                    violations.append(
                        f"{rel_path}:{lineno}: {name!r} ({line_count} lines) duplicates "
                        f"{best_peer} (AST similarity {best_sim:.2f} >= "
                        f"{_AST_SIMILARITY_THRESHOLD:.2f}); share it in packages/malenter"
                    )
            seen.append(entry)

    for stale_key in sorted(set(allowed_py_duplicates) - matched_py_allowlist):
        violations.append(
            f"stale ALLOWED_PY_DUPLICATES entry {stale_key[0]} ({stale_key[1]!r}) — "
            "remove it so the list only shrinks"
        )

    matched_web_allowlist: set[tuple[str, str]] = set()
    web_root = root / "web"
    if web_root.is_dir():
        for ts_file in sorted(web_root.glob("*/src/lib/api/*.ts")):
            if ts_file.name == "frozen.ts" or ts_file.name.endswith(".d.ts"):
                continue
            rel_path = ts_file.relative_to(root).as_posix()
            text = ts_file.read_text(encoding="utf-8")
            for pattern_name, pattern in _WEB_API_FORBIDDEN_PATTERNS:
                if pattern.search(text) is None:
                    continue
                allow_key = (rel_path, pattern_name)
                if allow_key in allowed_web_exceptions:
                    matched_web_allowlist.add(allow_key)
                else:
                    violations.append(
                        f"{rel_path}: duplicates shared web API mechanic {pattern_name!r}; "
                        "use src/lib/api/frozen.ts instead"
                    )

    for stale_key in sorted(set(allowed_web_exceptions) - matched_web_allowlist):
        violations.append(
            f"stale ALLOWED_WEB_API_EXCEPTIONS entry {stale_key[0]} ({stale_key[1]!r}) — "
            "remove it so the list only shrinks"
        )

    return violations


def check_shared_mechanics() -> None:
    """Gate stage refusing duplicated dataset mechanics across packages and web API clients."""
    violations = find_shared_mechanics_violations(PROJECT_ROOT)
    if violations:
        print("shared dataset mechanics duplicated outside packages/malenter or frozen.ts:")
        for violation in violations:
            print(f"  {violation}")
        sys.exit(1)


STAGES: list[tuple[str, Callable[[], int | None]]] = [
    ("Shared Mechanics", check_shared_mechanics),
]
STAGE_GROUPS: dict[str, str] = {
    "Shared Mechanics": "repo",
}
STAGE_INPUTS: dict[str, list[str]] = {
    "Shared Mechanics": [
        "scripts/project_checks.py",
        "packages/*/src/**/*.py",
        "web/*/src/lib/api/*.ts",
    ],
}
TYPE_TARGETS: list[Path] = []
TYPST_HANDWRITTEN_EXTRA: list[Path] = []
MAIL_ADDRESSES: dict[str, str] = {}
MAIL_ADDRESS_PATHS: dict[str, str] = {}
