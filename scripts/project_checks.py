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
import importlib.util
import json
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
    ("readFile", re.compile(r"\breadFile(?:Sync)?\s*\(")),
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
        "web/haushalt/src/lib/api/instance.ts",
        "readFile",
    ): "Single instance-file module reading instance.toml",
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


_PORTAL_DOMAIN_RE = re.compile(r"malenter\.de", re.IGNORECASE)

# Directories and individual files that must hold no literal portal domain;
# portal addresses belong in instances/<name>/instance.toml under [portal].
_PORTAL_DOMAIN_SCAN_DIRS: tuple[str, ...] = (
    "web/haushalt/src",
    "web/haushalt/scripts",
    "web/wahlen/src",
    "web/wahlen/scripts",
    "packages",
    ".github/workflows",
)
_PORTAL_DOMAIN_SCAN_FILES: tuple[str, ...] = (
    "web/haushalt/astro.config.mjs",
    "web/wahlen/astro.config.mjs",
    "scripts/check-live.sh",
)
_PORTAL_DOMAIN_SKIP_DIR_NAMES = frozenset({"__pycache__", "node_modules", ".astro", "dist"})

# Files permitted to mention the portal domain on purpose, keyed by
# repo-relative path -> reason. Stale entries fail the gate so this list may
# only shrink.
ALLOWED_PORTAL_DOMAIN_EXCEPTIONS: dict[str, str] = {}


def _iter_portal_domain_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for rel_dir in _PORTAL_DOMAIN_SCAN_DIRS:
        base = root / rel_dir
        if not base.is_dir():
            continue
        for candidate in sorted(base.rglob("*")):
            if not candidate.is_file():
                continue
            rel_parts = candidate.relative_to(root).parts
            if any(part in _PORTAL_DOMAIN_SKIP_DIR_NAMES for part in rel_parts):
                continue
            files.append(candidate)
    for rel_file in _PORTAL_DOMAIN_SCAN_FILES:
        candidate = root / rel_file
        if candidate.is_file():
            files.append(candidate)
    return files


def find_portal_domain_violations(
    root: Path = PROJECT_ROOT,
    *,
    allowed_files: Mapping[str, str] = ALLOWED_PORTAL_DOMAIN_EXCEPTIONS,
) -> list[str]:
    """Return every literal portal-domain violation found under ``root``.

    Refuses ``malenter.de`` in ``web/haushalt/src``, ``web/haushalt/scripts``,
    ``web/haushalt/astro.config.mjs``, ``packages/``, ``scripts/check-live.sh``,
    and ``.github/workflows/`` unless explicitly justified in ``allowed_files``.
    Stale allowlist entries fail the gate so the list may only shrink.
    """
    violations: list[str] = []
    for rel_path, reason in allowed_files.items():
        if not reason.strip():
            violations.append(f"ALLOWED_PORTAL_DOMAIN_EXCEPTIONS[{rel_path!r}] has an empty reason")

    matched_allowlist: set[str] = set()
    for file_path in _iter_portal_domain_files(root):
        try:
            text = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        rel_path = file_path.relative_to(root).as_posix()
        for lineno, line in enumerate(text.splitlines(), start=1):
            if _PORTAL_DOMAIN_RE.search(line) is None:
                continue
            if rel_path in allowed_files:
                matched_allowlist.add(rel_path)
            else:
                violations.append(
                    f"{rel_path}:{lineno}: literal portal domain belongs in "
                    "instances/<name>/instance.toml under [portal]"
                )

    for stale_path in sorted(set(allowed_files) - matched_allowlist):
        violations.append(
            f"stale ALLOWED_PORTAL_DOMAIN_EXCEPTIONS entry {stale_path!r} — "
            "remove it so the list only shrinks"
        )

    return violations


def check_portal_domain() -> None:
    """Gate stage refusing literal portal domains outside instance configuration."""
    violations = find_portal_domain_violations(PROJECT_ROOT)
    if violations:
        print("portal domain hardcoded outside instances/<name>/instance.toml [portal]:")
        for violation in violations:
            print(f"  {violation}")
        sys.exit(1)


_FORM_ROW_MAX = 48
_SUBROW_CODE_RE = re.compile(r"^([1-9]\d?)[a-f]$")
_SQL_ROW_NO_LITERAL_RE = re.compile(
    r"\brow_no\s*(?:=|!=|<>|<|>|<=|>=|\bIN\b|\bNOT\s+IN\b|\bBETWEEN\b)\s*"
    r"(?:\(\s*\d|\bANY\s*\(\s*(?:ARRAY\s*\[\s*\d|'?\{\s*\d)|\d)",
    re.IGNORECASE,
)
_ROW_IDENT_RE = re.compile(r"^(?:row|rows|row_no|rn|prn|rno|number|subrow|.*_row|.*_row_no|.*_rn)$")
_ROW_CONST_NAME_RE = re.compile(
    r"(?:^|_)(?:row|rows|total|totals|outflow|outflows|financing|summable|"
    r"statute_terms|overview_columns|negated|reserve|last_row|of_which|whole_only)(?:$|_)",
    re.IGNORECASE,
)
_ROW_MAP_NAME_RE = re.compile(
    r"(?:by_row|cash|fin_rows|res_rows|fin_by_key|res_by_key|"
    r"supp_fin|supp_res|explicit_cells|leaf_rows|eff)",
    re.IGNORECASE,
)
_ROW_CONTAINER_CALLS = frozenset({"set", "frozenset", "tuple", "list", "dict", "range"})

# Files under packages/haushalt/src permitted to list or compare model-form row
# numbers on purpose, keyed by repo-relative path -> reason. Stale entries fail
# the gate so this list may only shrink.
ALLOWED_FORM_ROW_EXCEPTIONS: dict[str, str] = {}


def _is_form_row_int(value: object, *, min_value: int = 1) -> bool:
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    return min_value <= value <= _FORM_ROW_MAX


def _is_subrow_code_str(value: object) -> bool:
    if not isinstance(value, str):
        return False
    match = _SUBROW_CODE_RE.fullmatch(value)
    return match is not None and 1 <= int(match.group(1)) <= _FORM_ROW_MAX


def _is_form_row_str(value: object, *, min_value: int = 1) -> bool:
    if _is_subrow_code_str(value):
        return True
    return isinstance(value, str) and value.isdigit() and min_value <= int(value) <= _FORM_ROW_MAX


def _contains_subrow_literal(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant):
        return _is_subrow_code_str(node.value)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return any(_contains_subrow_literal(elt) for elt in node.elts)
    if isinstance(node, ast.IfExp):
        return _contains_subrow_literal(node.body) or _contains_subrow_literal(node.orelse)
    if isinstance(node, ast.Call):
        fn_name = node.func.id if isinstance(node.func, ast.Name) else None
        if fn_name in _ROW_CONTAINER_CALLS:
            return any(_contains_subrow_literal(arg) for arg in node.args)
    return False


def _contains_form_row_literal(
    node: ast.AST,
    *,
    min_value: int = 1,
    bindings: Mapping[str, list[ast.expr]] | None = None,
    _seen: frozenset[str] = frozenset(),
) -> bool:
    if isinstance(node, ast.Name) and bindings is not None and node.id not in _seen:
        next_seen = _seen | {node.id}
        return any(
            _contains_form_row_literal(rhs, min_value=min_value, bindings=bindings, _seen=next_seen)
            for rhs in bindings.get(node.id, ())
        )
    if isinstance(node, ast.Constant):
        return _is_form_row_int(node.value, min_value=min_value) or _is_form_row_str(
            node.value, min_value=1
        )
    if isinstance(node, ast.IfExp):
        return _contains_form_row_literal(
            node.body, min_value=min_value, bindings=bindings, _seen=_seen
        ) or _contains_form_row_literal(
            node.orelse, min_value=min_value, bindings=bindings, _seen=_seen
        )
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return any(
            _contains_form_row_literal(elt, min_value=1, bindings=bindings, _seen=_seen)
            for elt in node.elts
        )
    if isinstance(node, ast.Dict):
        return any(
            (
                key is not None
                and _contains_form_row_literal(key, min_value=1, bindings=bindings, _seen=_seen)
            )
            or _contains_form_row_literal(val, min_value=1, bindings=bindings, _seen=_seen)
            for key, val in zip(node.keys, node.values, strict=True)
        )
    if isinstance(node, ast.Starred):
        return _contains_form_row_literal(node.value, min_value=1, bindings=bindings, _seen=_seen)
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
        return _contains_form_row_literal(
            node.elt, min_value=1, bindings=bindings, _seen=_seen
        ) or any(
            _contains_form_row_literal(gen.iter, min_value=1, bindings=bindings, _seen=_seen)
            for gen in node.generators
        )
    if isinstance(node, ast.DictComp):
        return (
            _contains_form_row_literal(node.key, min_value=1, bindings=bindings, _seen=_seen)
            or _contains_form_row_literal(node.value, min_value=1, bindings=bindings, _seen=_seen)
            or any(
                _contains_form_row_literal(gen.iter, min_value=1, bindings=bindings, _seen=_seen)
                for gen in node.generators
            )
        )
    if isinstance(node, ast.Call):
        fn_name = node.func.id if isinstance(node.func, ast.Name) else None
        if fn_name == "range":
            return any(
                isinstance(arg, ast.Constant)
                and not isinstance(arg.value, bool)
                and isinstance(arg.value, int)
                and 1 <= arg.value <= _FORM_ROW_MAX + 1
                for arg in node.args
            )
        if fn_name in _ROW_CONTAINER_CALLS:
            return any(
                _contains_form_row_literal(arg, min_value=1, bindings=bindings, _seen=_seen)
                for arg in node.args
            )
    return False


def _pattern_contains_form_row_literal(
    pattern: ast.pattern,
    *,
    bindings: Mapping[str, list[ast.expr]],
) -> bool:
    if isinstance(pattern, ast.MatchValue):
        return _contains_form_row_literal(pattern.value, min_value=1, bindings=bindings)
    if isinstance(pattern, ast.MatchOr):
        return any(
            _pattern_contains_form_row_literal(p, bindings=bindings) for p in pattern.patterns
        )
    if isinstance(pattern, ast.MatchAs):
        return pattern.pattern is not None and _pattern_contains_form_row_literal(
            pattern.pattern, bindings=bindings
        )
    if isinstance(pattern, ast.MatchSequence):
        return any(
            _pattern_contains_form_row_literal(p, bindings=bindings) for p in pattern.patterns
        )
    return False


def _is_row_expr(node: ast.AST) -> bool:
    if isinstance(node, ast.Name):
        return _ROW_IDENT_RE.fullmatch(node.id) is not None
    if isinstance(node, ast.Attribute):
        if _ROW_IDENT_RE.fullmatch(node.attr) is not None:
            return True
        return node.attr == "code" and _is_row_expr(node.value)
    if isinstance(node, ast.Subscript):
        return (
            isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, str)
            and _ROW_IDENT_RE.fullmatch(node.slice.value) is not None
        )
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name) and node.func.id in {"int", "str"} and node.args:
            return _is_row_expr(node.args[0])
        if (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
            and _ROW_IDENT_RE.fullmatch(node.args[0].value) is not None
        ):
            return True
    return False


def _is_bare_row_key_expr(node: ast.AST) -> bool:
    """Return whether ``node`` is a scalar form-row literal or conditional over form-row literals."""
    if isinstance(node, ast.Constant):
        return _is_form_row_int(node.value, min_value=1) or _is_form_row_str(
            node.value, min_value=1
        )
    if isinstance(node, ast.IfExp):
        return _is_bare_row_key_expr(node.body) or _is_bare_row_key_expr(node.orelse)
    return False


def _node_ident_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


_WEB_ROW_1_TO_48 = r"(?:[1-9]|[1-3]\d|4[0-8])"
_WEB_ROW_2_TO_48 = r"(?:[2-9]|[1-3]\d|4[0-8])"
_WEB_ROW_IDENT = r"(?:row|rowNo|row_no|[a-z][A-Za-z0-9]*Row(?:No|Num|Number)?)"
_WEB_ROW_ACCESS = rf"(?:(?:\?\.|\.)(?:row|rowNo|row_no)|\b{_WEB_ROW_IDENT})"
_WEB_ROW_TARGET = rf"(?:[A-Za-z_$][\w$]*(?:\?\.|\.))?{_WEB_ROW_IDENT}\b"

# Intentional web Form Rows exceptions, keyed by (repo-relative path, rule name)
# -> reason. Stale entries fail the gate so this list may only shrink.
ALLOWED_WEB_FORM_ROW_EXCEPTIONS: dict[tuple[str, str], str] = {
    (
        "web/haushalt/src/lib/corrections.ts",
        "internal-charges-label-regex",
    ): "CORRECTION_GLOSSARY_PATTERNS scans free-text German correction notes to link glossary terms, never classifies table rows",
}

# Patterns forbidden under web/*/src/** so model-form row numbers, feeds
# constants, row-keyed maps, and printed-label row regexes stay in the API
# (backed by budget_pdf.state_forms) and never return to the portal.
_WEB_FORM_ROW_LINE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "feeds-const",
        re.compile(r"\b(?:ACCOUNTS_)?FEEDS_[A-Z0-9_]+\b"),
    ),
    (
        "feeds-property",
        re.compile(
            rf"(?:(?:\?\.|\.)feeds\b|\[\s*[\"'`]feeds[\"'`]\s*\]|\bfeedsFilter\b|\bfeeds\s*(?:===?|!==?)\s*{_WEB_ROW_1_TO_48}\b)"
        ),
    ),
    (
        "form-row-const",
        re.compile(
            rf"(?:\b[A-Z][A-Z0-9_]*_ROWS?\b|\b(?:const|let|var)\s+[a-z][A-Za-z0-9]*Row(?:s|No|Num|Number)?\b)\s*(?::[^=]+)?=\s*"
            rf"(?:{_WEB_ROW_1_TO_48}\b|new\s+Set\s*\(\s*\[\s*{_WEB_ROW_1_TO_48}\b|\[\s*{_WEB_ROW_1_TO_48}\b)"
        ),
    ),
    (
        "row-number-comparison",
        re.compile(
            rf"(?:{_WEB_ROW_ACCESS}\s*(?:===?|!==?)\s*{_WEB_ROW_1_TO_48}\b"
            rf"|\b{_WEB_ROW_1_TO_48}\s*(?:===?|!==?)\s*{_WEB_ROW_TARGET}"
            rf"|{_WEB_ROW_ACCESS}\s*(?:<=|>=|<|>)\s*{_WEB_ROW_2_TO_48}\b"
            rf"|\b{_WEB_ROW_2_TO_48}\s*(?:<=|>=|<|>)\s*{_WEB_ROW_TARGET})"
        ),
    ),
    (
        "row-literal-set-or-array",
        re.compile(
            rf"(?:\browFilter\s*:\s*(?:new\s+Set\s*\(\s*)?\[\s*{_WEB_ROW_1_TO_48}\b"
            rf"|new\s+Set\s*\(\s*\[\s*{_WEB_ROW_1_TO_48}\b[^\]]*\]\s*\)\s*\.has\s*\([^)]*{_WEB_ROW_ACCESS}"
            rf"|\[\s*{_WEB_ROW_1_TO_48}(?:\s*,\s*{_WEB_ROW_1_TO_48})*\s*\]\s*\.includes\s*\([^)]*{_WEB_ROW_ACCESS})"
        ),
    ),
    (
        "row-literal-call-arg",
        re.compile(
            rf"\b[a-z][A-Za-z0-9]*(?:Kind(?!sBySign)|Row)[A-Za-z0-9]*\s*\([^)\n]*(?:\(|,)\s*{_WEB_ROW_1_TO_48}\s*(?:,|\))"
        ),
    ),
    (
        "row-keyed-kind-symbol",
        re.compile(
            r"\b(?:FIXED_INCOME_KIND_SLUGS|PLAIN_INCOME_KIND_LABELS|PLAIN_EXPENSE_KIND_LABELS|"
            r"plainIncomeKindLabel|plainExpenseKindLabel)\b"
        ),
    ),
    (
        "other-income-label-regex",
        re.compile(
            r"(?:/[^/\n]*|\bnew\s+RegExp\s*\([^\n]*|\.(?:includes|indexOf|startsWith|endsWith)\s*\([^\n]*)"
            r"(?:sonstige|übrige)[^\n]*ertr(?:\[äa\]|\[aä\]|ä|a)ge",
            re.IGNORECASE,
        ),
    ),
    (
        "internal-charges-label-regex",
        re.compile(
            r"(?:/[^/\n]*|\bnew\s+RegExp\s*\([^\n]*|\.(?:includes|indexOf|startsWith|endsWith)\s*\([^\n]*)"
            r"interne(?:\[n\]\?|\[n\]|n\?|n)?(?:\s|\\s[+*]?)+leistungsbeziehungen",
            re.IGNORECASE,
        ),
    ),
    (
        "row-label-regex",
        re.compile(
            r"(?:(?:/[^/\n]*|\bnew\s+RegExp\s*\([^\n]*)"
            r"(?:zinsen|steuern|zuwendungen|personalaufwend|versorgungsaufwend|"
            r"abschreibungen|transferaufwend|leistungsentgelte|kostenerstattungen|"
            r"finanzanlagen|jahres(?:ergebnis|überschuss|fehlbetrag))"
            r"[^\n]*\.\s*test\s*\([^)\n]*\blabel\b"
            r"|\blabel\b\s*\.\s*match\s*\(\s*/[^/\n]*"
            r"(?:zinsen|steuern|zuwendungen|personalaufwend|versorgungsaufwend|"
            r"abschreibungen|transferaufwend|leistungsentgelte|kostenerstattungen|"
            r"finanzanlagen|jahres(?:ergebnis|überschuss|fehlbetrag))[^/\n]*/"
            r"|\blabel\b(?:\s*\.\s*(?:to(?:Locale)?(?:Lower|Upper)Case|trim)\s*\(\s*\))*"
            r"\s*\.\s*(?:includes|indexOf|startsWith|endsWith)\s*\(\s*[\"'`][^\"'`\n]*"
            r"(?:zinsen|steuern|zuwendungen|personalaufwend|versorgungsaufwend|"
            r"abschreibungen|transferaufwend|leistungsentgelte|kostenerstattungen|"
            r"finanzanlagen|jahres(?:ergebnis|überschuss|fehlbetrag)))",
            re.IGNORECASE,
        ),
    ),
)

_WEB_ROW_ENUM_RE = re.compile(
    rf"\benum\s+[A-Za-z0-9_]*(?:Row|Kind)[A-Za-z0-9_]*\s*\{{[^}}]*=\s*{_WEB_ROW_1_TO_48}\b",
    re.DOTALL,
)
_WEB_NUMERIC_MAP_DECL_RE = re.compile(
    rf"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*"
    rf"new\s+Map\s*(?:<[^>]+>)?\s*\(\s*\[\s*\[\s*{_WEB_ROW_1_TO_48}\b"
)

_WEB_ROW_SWITCH_RE = re.compile(
    rf"\bswitch\s*\([^)]*{_WEB_ROW_ACCESS}[^)]*\)\s*\{{[^}}]*\bcase\s+{_WEB_ROW_1_TO_48}\s*:",
    re.DOTALL,
)
_WEB_EXPLAIN_KINDS_MAP_RE = re.compile(r"\bkinds\s*:\s*\{")
_WEB_ROW_KEYED_MAP_RE = re.compile(
    rf"(?:(?:KIND|ROW|SLUG|LABEL|EXPLAIN)[A-Z0-9_]*\s*(?::[^=]+)?"
    rf"|(?:Record|Partial<\s*Record)\s*<\s*number\b[^>]*>)\s*=\s*\{{[\s\S]{{0,400}}?"
    rf'(?:["\']?{_WEB_ROW_1_TO_48}["\']?\s*:)',
)
_WEB_NUMERIC_SCALAR_DECL_RE = re.compile(
    rf"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*({_WEB_ROW_1_TO_48})\b(?!\s*[.\d])"
)
_WEB_ROW_LABEL_REGEX_DECL_RE = re.compile(
    r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*"
    r"(?:/[^/\n]*|\bnew\s+RegExp\s*\([^\n]*)"
    r"(?:zinsen|steuern|zuwendungen|personalaufwend|versorgungsaufwend|"
    r"abschreibungen|transferaufwend|leistungsentgelte|kostenerstattungen|"
    r"finanzanlagen|jahres(?:ergebnis|überschuss|fehlbetrag))",
    re.IGNORECASE,
)
_WEB_NUMERIC_SET_DECL_RE = re.compile(
    rf"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*"
    rf"(?:new\s+Set\s*\(\s*\[\s*{_WEB_ROW_1_TO_48}\b[^\]]*\]\s*\)|\[\s*{_WEB_ROW_1_TO_48}(?:\s*,\s*{_WEB_ROW_1_TO_48})*\s*\])"
)
_WEB_NUMERIC_OBJ_DECL_RE = re.compile(
    rf"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*\{{\s*"
    rf'(?:["\']?{_WEB_ROW_1_TO_48}["\']?\s*:)'
)


def _scan_web_form_row_violations(
    root: Path,
    allowed_files: Mapping[str, str],
    matched_allowlist: set[str],
    allowed_web_exceptions: Mapping[tuple[str, str], str],
    matched_web_allowlist: set[tuple[str, str]],
) -> list[str]:
    """Scan ``web/*/src/**`` for hardcoded model-form row numbers, feeds and label regexes."""
    violations: list[str] = []
    for file_path in _iter_web_unit_source_files(root):
        try:
            raw_text = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        rel_path = file_path.relative_to(root).as_posix()
        code_text = _strip_js_comments_preserving_lines(raw_text)
        is_explain_copy_file = "/src/copy/explain-" in rel_path

        file_hits: list[tuple[int, str]] = []
        for lineno, line in enumerate(code_text.splitlines(), start=1):
            for rule_name, pattern in _WEB_FORM_ROW_LINE_PATTERNS:
                if pattern.search(line) is not None:
                    file_hits.append((lineno, rule_name))

        # Track file-local scalar integer bindings 1..48 compared against a row variable.
        scalar_bindings: dict[str, int] = {}
        for m in _WEB_NUMERIC_SCALAR_DECL_RE.finditer(code_text):
            name = m.group(1)
            val = int(m.group(2))
            scalar_bindings[name] = max(scalar_bindings.get(name, 0), val)
        for name, val in sorted(scalar_bindings.items()):
            escaped = re.escape(name)
            eq_re = re.compile(
                rf"(?:{_WEB_ROW_ACCESS}\s*(?:===?|!==?)\s*\b{escaped}\b"
                rf"|\b{escaped}\b\s*(?:===?|!==?)\s*{_WEB_ROW_TARGET})"
            )
            for match in eq_re.finditer(code_text):
                lineno = code_text.count("\n", 0, match.start()) + 1
                file_hits.append((lineno, "row-number-comparison"))
            if val >= 2:
                ord_re = re.compile(
                    rf"(?:{_WEB_ROW_ACCESS}\s*(?:<=|>=|<|>)\s*\b{escaped}\b"
                    rf"|\b{escaped}\b\s*(?:<=|>=|<|>)\s*{_WEB_ROW_TARGET})"
                )
                for match in ord_re.finditer(code_text):
                    lineno = code_text.count("\n", 0, match.start()) + 1
                    file_hits.append((lineno, "row-number-comparison"))

        # Track file-local statutory row-heading regexes tested against a label.
        row_label_regex_names = {
            m.group(1) for m in _WEB_ROW_LABEL_REGEX_DECL_RE.finditer(code_text)
        }
        for name in sorted(row_label_regex_names):
            escaped = re.escape(name)
            use_re = re.compile(
                rf"(?:\b{escaped}\b\s*\.\s*test\s*\([^)\n]*\blabel\b"
                rf"|\blabel\b\s*\.\s*match\s*\(\s*\b{escaped}\b)"
            )
            for match in use_re.finditer(code_text):
                lineno = code_text.count("\n", 0, match.start()) + 1
                file_hits.append((lineno, "row-label-regex"))

        # Track file-local Set/Array literals of row numbers 1..48 used with .has(row)/.includes(row).
        numeric_set_names = {m.group(1) for m in _WEB_NUMERIC_SET_DECL_RE.finditer(code_text)}
        for name in sorted(numeric_set_names):
            use_re = re.compile(
                rf"\b{re.escape(name)}\s*\.\s*(?:has|includes)\s*\([^)\n]*{_WEB_ROW_ACCESS}"
            )
            for match in use_re.finditer(code_text):
                lineno = code_text.count("\n", 0, match.start()) + 1
                file_hits.append((lineno, "row-literal-set-or-array"))

        # Track file-local object literals with numeric row keys 1..48 indexed by a row variable.
        numeric_obj_names = {m.group(1) for m in _WEB_NUMERIC_OBJ_DECL_RE.finditer(code_text)}
        for name in sorted(numeric_obj_names):
            use_re = re.compile(rf"\b{re.escape(name)}\s*\[\s*(?:String\s*\()?\s*{_WEB_ROW_TARGET}")
            for match in use_re.finditer(code_text):
                lineno = code_text.count("\n", 0, match.start()) + 1
                file_hits.append((lineno, "row-keyed-kind-map"))

        for match in _WEB_ROW_SWITCH_RE.finditer(code_text):
            lineno = code_text.count("\n", 0, match.start()) + 1
            file_hits.append((lineno, "row-number-switch"))

        for match in _WEB_ROW_ENUM_RE.finditer(code_text):
            lineno = code_text.count("\n", 0, match.start()) + 1
            file_hits.append((lineno, "form-row-const"))

        numeric_map_names = {m.group(1) for m in _WEB_NUMERIC_MAP_DECL_RE.finditer(code_text)}
        for name in sorted(numeric_map_names):
            use_re = re.compile(
                rf"\b{re.escape(name)}\s*\.\s*(?:get|has)\s*\([^)\n]*{_WEB_ROW_ACCESS}"
            )
            for match in use_re.finditer(code_text):
                lineno = code_text.count("\n", 0, match.start()) + 1
                file_hits.append((lineno, "row-keyed-kind-map"))

        if is_explain_copy_file:
            for match in _WEB_EXPLAIN_KINDS_MAP_RE.finditer(code_text):
                lineno = code_text.count("\n", 0, match.start()) + 1
                file_hits.append((lineno, "explain-row-kinds-map"))

        for match in _WEB_ROW_KEYED_MAP_RE.finditer(code_text):
            lineno = code_text.count("\n", 0, match.start()) + 1
            file_hits.append((lineno, "row-keyed-kind-map"))

        if not file_hits:
            continue
        if rel_path in allowed_files:
            matched_allowlist.add(rel_path)
            continue
        seen_hits: set[tuple[int, str]] = set()
        for lineno, rule_name in sorted(file_hits):
            allow_key = (rel_path, rule_name)
            if allow_key in allowed_web_exceptions:
                matched_web_allowlist.add(allow_key)
                continue
            if (lineno, rule_name) in seen_hits:
                continue
            seen_hits.add((lineno, rule_name))
            violations.append(
                f"{rel_path}:{lineno}: web {rule_name}; read row blocks, totals, plain names and "
                "slugs from the API"
            )
    return violations


def _expected_row_meta_payload() -> dict[str, object]:
    """Load canonical row-spec metadata from ``packages/budget_pdf/src/budget_pdf/state_forms.py``."""
    state_forms_path = PROJECT_ROOT / "packages/budget_pdf/src/budget_pdf/state_forms.py"
    spec = importlib.util.spec_from_file_location("_gate_state_forms", state_forms_path)
    if spec is None or spec.loader is None:
        msg = f"Unable to load {state_forms_path}"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
        payload = module.row_specs_payload()
    finally:
        sys.modules.pop(spec.name, None)
    return payload


def _check_web_row_meta_sync(root: Path) -> list[str]:
    """Verify ``web/haushalt/tests/helpers/row-meta.json`` matches ``budget_pdf.state_forms``."""
    meta_path = root / "web/haushalt/tests/helpers/row-meta.json"
    if not meta_path.is_file():
        return []
    try:
        actual = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"web/haushalt/tests/helpers/row-meta.json: unreadable JSON ({exc})"]
    expected = _expected_row_meta_payload()
    if actual != expected:
        return [
            "web/haushalt/tests/helpers/row-meta.json: out of sync with "
            "packages/budget_pdf/src/budget_pdf/state_forms.py; regenerate with "
            "`uv run python web/haushalt/scripts/gen-row-meta.py`"
        ]
    return []


def find_form_row_violations(
    root: Path = PROJECT_ROOT,
    *,
    allowed_files: Mapping[str, str] = ALLOWED_FORM_ROW_EXCEPTIONS,
    allowed_web_exceptions: Mapping[tuple[str, str], str] = ALLOWED_WEB_FORM_ROW_EXCEPTIONS,
) -> list[str]:
    """Return every hardcoded model-form row violation under backend and web sources.

    Model-form row numbers, totals, mappings, financing accounts and word
    catalogues belong in ``packages/budget_pdf/src/budget_pdf/state_forms.py``
    and reach the portal via the read API's ``block``, ``total``, plain names
    and slugs. Neither ``packages/haushalt/src`` nor ``web/*/src/**`` may
    hardcode model-form row numbers, ``FEEDS_*`` constants, row-keyed maps, or
    printed-label row regexes unless justified in ``allowed_files`` or
    ``allowed_web_exceptions``. Stale allowlist entries fail the gate so both
    lists may only shrink.
    """
    violations: list[str] = []
    for rel_path, reason in allowed_files.items():
        if not reason.strip():
            violations.append(f"ALLOWED_FORM_ROW_EXCEPTIONS[{rel_path!r}] has an empty reason")
    for key, reason in allowed_web_exceptions.items():
        if not reason.strip():
            violations.append(f"ALLOWED_WEB_FORM_ROW_EXCEPTIONS[{key!r}] has an empty reason")

    matched_allowlist: set[str] = set()
    matched_web_allowlist: set[tuple[str, str]] = set()
    haushalt_src = root / "packages" / "haushalt" / "src"
    if haushalt_src.is_dir():
        for py_file in sorted(haushalt_src.rglob("*.py")):
            rel_path = py_file.relative_to(root).as_posix()
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel_path)
            assigned_values: dict[str, list[ast.expr]] = {}
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign):
                    for tgt in node.targets:
                        if isinstance(tgt, ast.Name):
                            assigned_values.setdefault(tgt.id, []).append(node.value)
                elif (
                    isinstance(node, ast.AnnAssign)
                    and isinstance(node.target, ast.Name)
                    and node.value is not None
                ):
                    assigned_values.setdefault(node.target.id, []).append(node.value)

            file_hits: list[tuple[int, str]] = []

            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    if _SQL_ROW_NO_LITERAL_RE.search(node.value):
                        file_hits.append((node.lineno, "hardcoded SQL row_no literal"))
                elif isinstance(node, ast.Compare):
                    left = node.left
                    for op, comp in zip(node.ops, node.comparators, strict=True):
                        min_val = 1 if isinstance(op, (ast.Eq, ast.NotEq, ast.In, ast.NotIn)) else 2
                        if _contains_subrow_literal(left) or _contains_subrow_literal(comp):
                            file_hits.append(
                                (node.lineno, f"sub-row comparison ({ast.unparse(node)})")
                            )
                        elif (
                            _is_row_expr(left)
                            and _contains_form_row_literal(
                                comp, min_value=min_val, bindings=assigned_values
                            )
                        ) or (
                            _is_row_expr(comp)
                            and _contains_form_row_literal(
                                left, min_value=min_val, bindings=assigned_values
                            )
                        ):
                            file_hits.append(
                                (node.lineno, f"row-number comparison ({ast.unparse(node)})")
                            )
                        elif (
                            isinstance(op, (ast.In, ast.NotIn))
                            and isinstance(left, ast.Tuple)
                            and left.elts
                            and _is_bare_row_key_expr(left.elts[0])
                        ):
                            file_hits.append(
                                (node.lineno, f"row-number tuple membership ({ast.unparse(node)})")
                            )
                        left = comp
                elif isinstance(node, ast.Match) and _is_row_expr(node.subject):
                    for case in node.cases:
                        if _pattern_contains_form_row_literal(
                            case.pattern, bindings=assigned_values
                        ):
                            file_hits.append(
                                (
                                    case.pattern.lineno,
                                    f"row-number match case ({ast.unparse(case.pattern)})",
                                )
                            )
                elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    val = node.value
                    if val is not None:
                        for tgt in targets:
                            name = _node_ident_name(tgt)
                            if (
                                name
                                and _ROW_CONST_NAME_RE.search(name)
                                and _contains_form_row_literal(
                                    val, min_value=1, bindings=assigned_values
                                )
                            ):
                                file_hits.append(
                                    (node.lineno, f"row-number constant/list {name!r}")
                                )
                elif isinstance(node, (ast.List, ast.Tuple, ast.Set)):
                    # Flag bare sequences/sets holding form-row string literals ("9".."48"
                    # or sub-rows like "35c") even outside named constants; keep short
                    # column-header tokens like ["1", "2"] allowed.
                    if any(
                        isinstance(elt, ast.Constant) and _is_form_row_str(elt.value, min_value=9)
                        for elt in node.elts
                    ):
                        file_hits.append(
                            (node.lineno, f"row-number string literal list ({ast.unparse(node)})")
                        )
                elif isinstance(node, ast.For):
                    if _is_row_expr(node.target) and _contains_form_row_literal(
                        node.iter, min_value=1, bindings=assigned_values
                    ):
                        file_hits.append(
                            (
                                node.lineno,
                                f"row-number loop ({ast.unparse(node.target)} in {ast.unparse(node.iter)})",
                            )
                        )
                elif isinstance(node, ast.comprehension):
                    if _is_row_expr(node.target) and _contains_form_row_literal(
                        node.iter, min_value=1, bindings=assigned_values
                    ):
                        file_hits.append(
                            (
                                getattr(node.target, "lineno", 0),
                                f"row-number comprehension ({ast.unparse(node.target)} in {ast.unparse(node.iter)})",
                            )
                        )
                elif isinstance(node, ast.Call):
                    for kw in node.keywords:
                        if (
                            kw.arg is not None
                            and _ROW_IDENT_RE.fullmatch(kw.arg) is not None
                            and _contains_form_row_literal(
                                kw.value, min_value=1, bindings=assigned_values
                            )
                        ):
                            file_hits.append(
                                (
                                    node.lineno,
                                    f"row-number keyword argument ({kw.arg}={ast.unparse(kw.value)})",
                                )
                            )
                    if (
                        isinstance(node.func, ast.Attribute)
                        and node.func.attr == "get"
                        and node.args
                    ):
                        key_arg = node.args[0]
                        recv = node.func.value
                        rname = _node_ident_name(recv)
                        if isinstance(recv, ast.Dict) and any(
                            key is not None and _contains_form_row_literal(key, min_value=1)
                            for key in recv.keys
                        ):
                            file_hits.append(
                                (
                                    node.lineno,
                                    f"row-number dict-literal lookup ({ast.unparse(node)})",
                                )
                            )
                        elif isinstance(key_arg, ast.Tuple) and any(
                            _is_bare_row_key_expr(part) for part in key_arg.elts
                        ):
                            file_hits.append(
                                (node.lineno, f"row-number tuple lookup ({ast.unparse(node)})")
                            )
                        elif (
                            rname
                            and _ROW_MAP_NAME_RE.search(rname)
                            and _contains_form_row_literal(
                                key_arg, min_value=1, bindings=assigned_values
                            )
                        ):
                            file_hits.append(
                                (node.lineno, f"row-number lookup ({ast.unparse(node)})")
                            )
                elif isinstance(node, ast.Subscript):
                    recv = node.value
                    rname = _node_ident_name(recv)
                    sl = node.slice
                    if isinstance(recv, ast.Dict) and any(
                        key is not None and _contains_form_row_literal(key, min_value=1)
                        for key in recv.keys
                    ):
                        file_hits.append(
                            (
                                node.lineno,
                                f"row-number dict-literal subscript ({ast.unparse(node)})",
                            )
                        )
                    elif (
                        rname != "Literal"
                        and isinstance(sl, ast.Tuple)
                        and sl.elts
                        and _is_bare_row_key_expr(sl.elts[0])
                    ) or (
                        rname
                        and _ROW_MAP_NAME_RE.search(rname)
                        and (
                            (
                                isinstance(sl, ast.Constant)
                                and _is_form_row_int(sl.value, min_value=2)
                            )
                            or (
                                isinstance(sl, ast.Tuple)
                                and _contains_form_row_literal(sl, min_value=1)
                            )
                        )
                    ):
                        file_hits.append(
                            (node.lineno, f"row-number subscript ({ast.unparse(node)})")
                        )

            if not file_hits:
                continue
            if rel_path in allowed_files:
                matched_allowlist.add(rel_path)
                continue
            seen_hits: set[tuple[int, str]] = set()
            for lineno, detail in sorted(file_hits):
                if (lineno, detail) in seen_hits:
                    continue
                seen_hits.add((lineno, detail))
                violations.append(
                    f"{rel_path}:{lineno}: {detail}; take rows by meaning from "
                    "budget_pdf.state_forms"
                )

    violations.extend(
        _scan_web_form_row_violations(
            root,
            allowed_files,
            matched_allowlist,
            allowed_web_exceptions,
            matched_web_allowlist,
        )
    )
    violations.extend(_check_web_row_meta_sync(root))

    for stale_path in sorted(set(allowed_files) - matched_allowlist):
        violations.append(
            f"stale ALLOWED_FORM_ROW_EXCEPTIONS entry {stale_path!r} — "
            "remove it so the list only shrinks"
        )
    for stale_key in sorted(set(allowed_web_exceptions) - matched_web_allowlist):
        violations.append(
            f"stale ALLOWED_WEB_FORM_ROW_EXCEPTIONS entry {stale_key[0]} "
            f"({stale_key[1]!r}) — remove it so the list only shrinks"
        )

    return violations


def check_form_rows() -> None:
    """Gate stage refusing hardcoded model-form row numbers in backend and web sources."""
    violations = find_form_row_violations(PROJECT_ROOT)
    if violations:
        print("model-form row numbers hardcoded outside budget_pdf.state_forms:")
        for violation in violations:
            print(f"  {violation}")
        sys.exit(1)


_WEB_UNIT_SCAN_SUFFIXES = frozenset({".ts", ".js", ".mjs", ".astro", ".svelte"})
_WEB_UNIT_SKIP_DIR_NAMES = frozenset({"__pycache__", "node_modules", ".astro", "dist"})

# Removed client-side unit-classification and level-formatting heuristics that
# must never return under web/*/src/**. Each tuple is
# (rule name, regex, skip_in_copy, skip_in_glossary_terms).
_UNIT_HEURISTIC_CODE_PATTERNS: tuple[tuple[str, re.Pattern[str], bool, bool], ...] = (
    (
        "moved-unit-symbol",
        re.compile(r"\b(?:MOVED_UNIT_PATTERN|parseMovedUnitReference)\b"),
        False,
        False,
    ),
    (
        "moved-unit-label-regex",
        re.compile(
            r"(?:\\{1,2}b|/)ab(?:\s|\\{1,2}s[+*]?)+\(?(?:\\{1,2}d(?:\{4\}|\+)|\[0-9\](?:\{4\}|\+)|20\\{1,2}d\{2\}|20\[0-9\]\{2\})",
            re.IGNORECASE,
        ),
        False,
        False,
    ),
    (
        "building-twin-symbol",
        re.compile(
            r"\b(?:BUILDING_LABEL_RE|isCentralPropertyCode|isBuildingUnitTwin|BuildingTwinCandidate)\b"
        ),
        False,
        False,
    ),
    (
        "building-label-regex",
        re.compile(
            r"(?:geb\[äa\]ude|gebäud|gebaeud|liegenschaft|immobili|hochbau|grundst\[üu\]ck|grundstück)",
            re.IGNORECASE,
        ),
        True,
        False,
    ),
    (
        "central-property-code-heuristic",
        re.compile(
            r"""(?:\^1\\\.1\\\.1|["'`]1\.1\.1\.?["'`])""",
        ),
        True,
        False,
    ),
    (
        "whole-budget-string-check",
        re.compile(
            r"""["'`/]\^?(?:Gesamthaushalt|gesamthaushalt|Gesamtbudget|gesamtbudget)\$?["'`/]""",
        ),
        True,
        False,
    ),
    (
        "framework-code-reconstructor",
        re.compile(r"(?:\bformatFrameworkKeyAsCode\b|\$\{[^}]+\[0\]\}\.\$\{[^}]+\[1\]\})"),
        True,
        False,
    ),
    (
        "level-word-literal-or-map",
        re.compile(
            r"""(?:["'`][^"'`]*(?:Produktbudget|Budgetgruppe|Teilhaushalt|Sachbereich|Sonderbudget)[^"'`]*["'`]|\b(?:Produktbudget|Budgetgruppe|Teilhaushalt|Sachbereich|Sonderbudget)\s*:)""",
        ),
        True,
        True,
    ),
    (
        "level-word-code-dispatch",
        re.compile(
            r"""(?:(?:===?|!==?|\bcase\s+)\s*["'`](?:Produktbereich|Produktgruppe|Produkt)["'`]|["'`](?:Produktbereich|Produktgruppe|Produkt)["'`]\s*(?:===?|!==?)|(?:["'`])?\b(?:Produktbereich|Produktgruppe|Produkt)(?:["'`])?\s*:)""",
        ),
        True,
        True,
    ),
    (
        "copy-level-plain-names",
        re.compile(
            r"""(?:\blevelPlainNames\b|["']?(?:Produktbudget|Budgetgruppe|Teilhaushalt|Sachbereich)["']?\s*:|(?i:Welcher\s+Sachbereich\s+verantwortet))""",
        ),
        False,
        False,
    ),
    (
        "general-finance-product-code",
        re.compile(
            r"""(?:\b(?:TAX_TRANSFER_CODE_PREFIX|GENERAL_FINANCE_CODE_PREFIX|GENERAL_FINANCE_TAX_TRANSFER_PREFIX|GENERAL_FINANCE_MANAGEMENT_PREFIX)\b|\^?6\\?\.1\\?\.[12]\b)""",
        ),
        False,
        False,
    ),
    (
        "district-levy-label-match",
        re.compile(
            r"""(?:/[^/\n]*kreisumlage[^/\n]*/|\bnew\s+RegExp\s*\([^\n]*kreisumlage|\.(?:includes|indexOf|startsWith|endsWith)\s*\(\s*["'`][^"'`\n]*kreisumlage|(?:===?|!==?)\s*["'`][^"'`\n]*kreisumlage|["'`][^"'`\n]*kreisumlage[^"'`\n]*["'`]\s*(?:===?|!==?)|\bcase\s+["'`][^"'`\n]*kreisumlage)""",
            re.IGNORECASE,
        ),
        True,
        True,
    ),
    (
        "account-chart-table",
        re.compile(
            r"""(?:\b(?:ACCOUNT_CHART_ENTRIES|lookupAccountChart|formatChartAccountLabel|EOB_CORRECTION_EXPANSION|TRUNCATED_LABEL_PATTERNS|netAccountCorrectionPairs|summarizeCashEffectDominance|CORRECTION_LABEL_SUFFIX_RE)\b|02_Kontenrahmen|\bKontenrahmen\s+SH\b|EÖB[^\n]{0,20}Korrektur[^\n]{0,40}Berichtigung|Berichtigung\|Storno)""",
        ),
        False,
        False,
    ),
    (
        "topics-toml-read",
        re.compile(
            r"""(?:["'`][^"'`\n]*topics\.toml["'`]|\b(?:parseTopicsToml|readInstanceTopicsFile|loadTopics|HAUSHALT_TOPICS_FILE)\b)""",
        ),
        True,
        True,
    ),
    (
        "topics-client-aggregation",
        re.compile(
            r"""\b(?:resolveTopicParts|collectTopicMatchedNodes|extractTopicAccountParts|validateTopicsAgainstTrees|validateTopicItemsAgainstDetails|buildAccountLinesSupplementNotice|resolveQuestionCodeNodes|findTopNodeByCodes)\b""",
        ),
        True,
        True,
    ),
    (
        "tax-overview-client-fallback",
        re.compile(
            r"""\b(?:resolveAcceptedTaxOverviewRow|resolveTaxOverviewPartialRow|resolveTaxOverviewKnownAccountsForRow|resolveAcceptedTaxOverviewRowAccounts|findSupplementTaxOverviewObservation)\b""",
        ),
        True,
        True,
    ),
    (
        "series-client-logic",
        re.compile(
            r"""\b(?:extractFlowData|extractAccountsFlowData|sortIncomeKinds|resolveRootFinancial|readUnitInvestingOut|resolveNodeFigure|resolveYearBefore|collectTrendNodes|hasTrendRowForYear|readTaskNodeFigure|readTaskNodeExpenses|computeTrendNewestYearNote|yearHasBasis|findPlanBasisColumn|wholeBudgetResultDiffNotice|wholeBudgetFinancialDiffNotice|findPrintedWholeNodes|isPlanColumnConfirmedComplete|planColumnResultHeldBackCount|nodeResultHeldBackCount|nodeColumnResultHeldBackCount|nodeResultCorrections|nodeResultTotalCorrections|accountsResultCorrections|descendantCorrectedUnits|correctionAffectsTotal|feedsAncestorSum|rolesMatchBasis)\b""",
        ),
        True,
        True,
    ),
    (
        "supplements-client-logic",
        re.compile(
            r"""\b(?:isWithinTaxOverviewPrecision|indexKnownTaxOverviewAccountsByRow|prepareSupplementPageModel|buildResultTotalsSupplementNotice|buildFinancialTotalsSupplementNotice|buildChildrenSupplementNotice|buildKindsSupplementNotice|buildUnitTableSupplementNotice|buildUnitChartSupplementNotice|buildInvestmentUnitsSupplementNotice|hasResultSupplementChanges|SupplementBundle)\b""",
        ),
        True,
        True,
    ),
)

_COPY_DEPT_ROOT_HEADING_RE = re.compile(
    r"\bdepartment\s*:\s*\{(?:[^{}]|\{[^{}]*\})*\brootHeading\b",
    re.DOTALL,
)

# Patterns forbidden strictly inside web/*/src/lib/income.ts (scanned over the
# full multi-line file text) so account netting, cash-effect dominance, and
# account-amount summing stay in the backend (`packages/haushalt/src/haushalt/income.py`).
_INCOME_CLIENT_AGGREGATION_RE = re.compile(
    r"(?:\b(?:netAccountCorrectionPairs|summarizeCashEffectDominance|sumAmounts|partitionRingSlices)\b"
    r"|\bd3\.sum\s*\("
    r"|\+\s*[A-Za-z_$][\w$]*(?:\[[^\]]+\])?\.(?:amount|amount_eur|original_amount_eur)\b"
    r"|[A-Za-z_$][\w$]*(?:\[[^\]]+\])?\.(?:amount|amount_eur|original_amount_eur)\s*\+"
    r"|\+=\s*[A-Za-z_$][\w$]*(?:\[[^\]]+\])?\.(?:amount|amount_eur|original_amount_eur)\b"
    r"|\.reduce\s*\([\s\S]{0,160}?\.(?:amount|amount_eur|original_amount_eur)\b"
    r"|\.map\s*\([\s\S]{0,120}?\)\s*\.reduce\s*\("
    r"|\bfor\s*\(\s*(?:const|let|var)\s+[A-Za-z_$][\w$]*\s+(?:of|=)[\s\S]{0,160}?\+=\s*[A-Za-z_$][\w$]*)",
)

# Patterns forbidden across every file under web/*/src/** (not only income.ts)
# so summing over getIncome account/unit/kind arrays cannot move beside income.ts.
_INCOME_ACCOUNTS_SUM_ANYWHERE_RE = re.compile(
    r"(?:\b(?:accounts|netted_accounts|other_units|dropped_original_accounts|all_dropped_original_accounts)"
    r"\s*(?:\?\.)?\s*(?:\.(?:filter|map)\s*\((?:[^()]|\([^()]*\))*\)\s*)*\.reduce\s*\("
    r"|\b(?:accounts|netted_accounts|other_units|dropped_original_accounts|all_dropped_original_accounts)"
    r"\s*(?:\?\.)?\s*\.forEach\s*\([\s\S]{0,160}?\+="
    r"|\b[A-Za-z_$][\w$]*\s*(?:\?\.)?\s*\.kinds\s*(?:\?\.)?\s*(?:\.(?:filter|map)\s*\((?:[^()]|\([^()]*\))*\)\s*)*(?:\.reduce\s*\(|\.forEach\s*\([\s\S]{0,160}?\+=)"
    r"|\b(?:d3\.sum|sumAmounts)\s*\([^);]{0,160}\.(?:accounts|netted_accounts|other_units|dropped_original_accounts|all_dropped_original_accounts|kinds)\b"
    r"|\bfor\s*\(\s*(?:const|let|var)\s+[A-Za-z_$][\w$]*\s+of\s+[^\n)]*\.(?:accounts|netted_accounts|other_units|dropped_original_accounts|all_dropped_original_accounts)\b[\s\S]{0,160}?\+=)",
)

# Behavioural/structural patterns forbidden across web/*/src/** so topic totals,
# subsidies, code-matched sums, and financial-block interest sums stay in
# packages/haushalt/src/haushalt/topics.py instead of reappearing under new names.
_TOPICS_CLIENT_AGGREGATION_RE = re.compile(
    r"(?:\b(?:parts|years|entries|dropped_original_items)\s*(?:\?\.)?\s*(?:\.(?:filter|map)\s*\((?:[^()]|\([^()]*\))*\)\s*)*(?:\.reduce\s*\(|\.forEach\s*\([\s\S]{0,160}?\+=)"
    r"|\b(?:d3\.sum|sumAmounts)\s*\([^);]{0,160}\b(?:parts|years|entries|dropped_original_items)\b"
    r"|\bfor\s*\(\s*(?:const|let|var)\s+(?:[A-Za-z_$][\w$]*|\{[^}]+\})\s+of\s+[^\n)]*\b(?:parts|years|entries|dropped_original_items)\b[\s\S]{0,160}?\+="
    r"|\bfor\s*\(\s*(?:const|let|var)\s+[A-Za-z_$][\w$]*\s+of\s+[A-Za-z_$][\w$]*\s*\)[\s\S]{0,160}?\+=\s*[A-Za-z_$][\w$]*(?:\?\.)?\.(?:expenses_eur|income_eur|amount_eur|own_income_eur|subsidy_eur|original_amount_eur)\b"
    r"|\bfor\s*\(\s*(?:const|let|var)\s+\{[^}]*\b(?:expenses_eur|income_eur|amount_eur|own_income_eur|subsidy_eur|original_amount_eur)\b[^}]*\}\s+of\s+[A-Za-z_$][\w$]*\s*\)[\s\S]{0,160}?\+="
    r"|\.(?:amount_eur|expenses_eur)(?:\s*\?\?\s*0)?\s*\)?\s*-\s*\(?[A-Za-z_$][\w$]*(?:\?\.)?\.(?:own_income_eur|income_eur)\b"
    r"|\bcodes\s*(?:\?\.)?\s*\.(?:some|includes|every)\s*\([\s\S]{0,200}?(?:\.reduce\s*\(|\+=)"
    r"|\bnodes\s*(?:\?\.)?\s*\.filter\s*\([\s\S]{0,200}?\bcode\b[\s\S]{0,120}?\)\s*\.reduce\s*\("
    r"|\bfor\s*\(\s*(?:const|let|var)\s+[A-Za-z_$][\w$]*\s+of\s+[^\n)]*\.(?:kinds|result)\b[\s\S]{0,240}?[\"']financial[\"'][\s\S]{0,240}?\.sign\s*===?\s*-?1[\s\S]{0,160}?\+=)",
)

# Behavioural/structural patterns forbidden across web/*/src/** so cross-year
# node matching, investment unit summing/root checks, and money-flow euro
# reconciliation stay in packages/haushalt/src/haushalt/series.py instead of
# reappearing under new names.
_SERIES_CLIENT_AGGREGATION_RE = re.compile(
    r"(?:\.reduce\s*\([\s\S]{0,160}?\.investing_out\b"
    r"|\+=\s*[A-Za-z_$][\w$]*(?:\?\.)?\.investing_out\b"
    r"|\b(?:d3\.sum|sumAmounts)\s*\([^;]{0,160}\.investing_out\b"
    r"|\b(?:view\s*(?:\?\.)?\s*)?units\s*(?:\?\.)?\s*(?:\.(?:filter|map)\s*\((?:[^()]|\([^()]*\))*\)\s*)*(?:\.reduce\s*\(|\.forEach\s*\([\s\S]{0,160}?\+=)"
    r"|\b(?:d3\.sum|sumAmounts)\s*\([^);]{0,160}\bunits\b"
    r"|\bfor\s*\(\s*(?:const|let|var)\s+(?:[A-Za-z_$][\w$]*|\{[^}]+\})\s+of\s+[^\n)]*\.units\b[\s\S]{0,160}?\+="
    r"|\b(?:rootTotal|pageTotal|rootInvestingOut)\b\s*-\s*\b(?:unitsSum|unitSum)\b"
    r"|\b(?:unitsSum|unitSum)\b\s*(?:-|<=|>=|<|>|===?|!==?)\s*\b(?:rootTotal|pageTotal|rootInvestingOut)\b"
    r"|\b(?:left_items|right_areas|right_expense_kinds|incomeKinds|expenseKinds)\s*(?:\?\.)?\s*(?:\.(?:filter|map)\s*\((?:[^()]|\([^()]*\))*\)\s*)*(?:\.reduce\s*\(|\.forEach\s*\([\s\S]{0,160}?\+=)"
    r"|\b(?:d3\.sum|sumAmounts)\s*\([^);]{0,160}\b(?:left_items|right_areas|right_expense_kinds|incomeKinds|expenseKinds)\b"
    r"|\bfor\s*\(\s*(?:const|let|var)\s+(?:[A-Za-z_$][\w$]*|\{[^}]+\})\s+of\s+[^\n)]*\b(?:left_items|right_areas|right_expense_kinds|incomeKinds|expenseKinds)\b[\s\S]{0,160}?\+="
    r"|\b(?:incomeKindsSum|areasExpensesSum|expenseKindsSum)\b"
    r"|Math\.abs\s*\(\s*(?:[A-Za-z_$][\w$]*)?(?:Sum|sum)[\w$]*\s*-\s*(?:[A-Za-z_$][\w$]*)?(?:Root|root|Printed|printed)[\w$]*\s*\)"
    r"|Math\.abs\s*\(\s*(?:[A-Za-z_$][\w$]*)?(?:Root|root|Printed|printed)[\w$]*\s*-\s*(?:[A-Za-z_$][\w$]*)?(?:Sum|sum)[\w$]*\s*\)"
    r"|\b(?:plansByYear|snapshots)\s*\.\s*get\s*\([^)\n]+\)\s*(?:\?\.|\.)\s*taskIndex\s*(?:\?\.|\.)\s*byId\s*\.\s*get\s*\()",
)

# Catch `t = t + x` / `t = x + t` (including property accumulators `s.t = s.t + x`)
# inside for-of / forEach / indexed for loops over API arrays or summing API numeric fields
# (review_series L5, review_1 M4, review_2 L3).
_LOOP_REASSIGN_SUM_RE = re.compile(
    r"(?:"
    r"(?:\bfor\s*\(\s*(?:const|let|var)\s+(?:[A-Za-z_$][\w$]*|\{[^}]+\})\s+of\s+[^\n)]*\b(?:units|left_items|right_areas|right_expense_kinds|incomeKinds|expenseKinds|parts|years|entries|accounts|netted_accounts|other_units)\b"
    r"|\b(?:units|left_items|right_areas|right_expense_kinds|incomeKinds|expenseKinds|parts|years|entries|accounts|netted_accounts|other_units)\s*(?:\?\.)?\s*\.forEach\s*\()"
    r"[\s\S]{0,1200}?\b(?P<acc>[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*)\s*=\s*(?:(?P=acc)\s*\+|[^;\n]+\+\s*(?P=acc)\b)"
    r"|\bfor\s*\(\s*(?:const|let|var)\s+(?:[A-Za-z_$][\w$]*|\{[^}]+\})\s+of\s+[^\n)]+\)"
    r"[\s\S]{0,1200}?(?:\b(?P<acc2>[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*)\s*=\s*(?:(?P=acc2)\s*\+[^;\n]*|\S[^;\n]*\+\s*(?P=acc2)\b)|\+=)"
    r"[^;\n]*\b(?:amount_eur|expenses_eur|income_eur|own_income_eur|subsidy_eur|original_amount_eur|investing_out|investing_in|borrowing|repayment)\b"
    r"|\bfor\s*\(\s*(?:let|var)\s+[A-Za-z_$][\w$]*\s*=[^;\n]+;[^;\n]+;[^)\n]+\)"
    r"[\s\S]{0,1200}?(?:\b(?P<acc3>[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*)\s*=\s*(?:(?P=acc3)\s*\+[^;\n]*|\S[^;\n]*\+\s*(?P=acc3)\b)|\+=)"
    r"[^;\n]*\b(?:amount_eur|expenses_eur|income_eur|own_income_eur|subsidy_eur|original_amount_eur|investing_out|investing_in|borrowing|repayment)\b"
    r")"
)

# File-local binding trackers for two-step cross-plan node lookups:
# `const snap = plansByYear.get(...); ... snap.taskIndex.byId.get(...)` and
# `const idx = snapshots.get(y)?.taskIndex; ... idx?.byId.get(...)` (review_series L5, review_1 M4).
_SNAP_LOOKUP_BINDING_RE = re.compile(
    r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:plansByYear|snapshots)\s*\.\s*get\s*\("
)
_TASK_INDEX_BINDING_RE = re.compile(
    r"(?:\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:plansByYear|snapshots)\s*\.\s*get\s*\([^)\n]+\)\s*(?:\?\.|\.)\s*taskIndex\b"
    r"|\b(?:const|let|var)\s+\{[^}]*\btaskIndex(?:\s*:\s*([A-Za-z_$][\w$]*))?[^}]*\}\s*=\s*(?:plansByYear|snapshots)\s*\.\s*get\s*\()"
)

_REPLACED_NUMERIC_FIELDS = (
    r"(?:income|expenses|result|operating_in|operating_out|operating|"
    r"investing_in|investing_out|investing|balance|borrowing|repayment|amount_eur)"
)

# Behavioural/structural patterns forbidden across web/*/src/** so supplement
# before/after diffing, dropped-account detection, preliminary-report rounding
# checks, tax-overview account indexing, and original-plan comparisons stay in
# packages/haushalt/src/haushalt/supplements_api.py (review_1 M4).
_SUPPLEMENTS_CLIENT_AGGREGATION_RE = re.compile(
    r"(?:Math\.abs\s*\([^)\n]+\)\s*<=\s*[A-Za-z_$][\w$.]*(?:precision|Precision|rounding|Rounding)[\w$]*"
    r"|\b(?:precisionEur|precision_eur)\s*>\s*1\s*&&\s*Math\.abs\s*\("
    r"|\b[A-Za-z_$][\w$]*\s*(?:\?\.|\.)\s*replaced\s*(?:\?\.|\.)?\s*(?:\[|(?:length|some|map|forEach|filter|find|every|reduce)\b)"
    r"|\bfor\s*\(\s*(?:const|let|var)\s+(?:[A-Za-z_$][\w$]*|\{[^}]+\})\s+of\s+[^\n)]*\.replaced\b"
    r"|\.replaced\s*(?:\?\.|\.)\s*"
    + _REPLACED_NUMERIC_FIELDS
    + r"\b[\s\S]{0,120}?(?:!==?|===?|-\s*[A-Za-z_$])"
    r"|(?:!==?|===?|-)\s*[A-Za-z_$][\w$]*\s*(?:\?\.|\.)\s*replaced\s*(?:\?\.|\.)\s*"
    + _REPLACED_NUMERIC_FIELDS
    + r"\b"
    r"|\b(?!(?:if|while|for|switch|catch|return)\b)[A-Za-z_$][\w$]*\s*\(\s*(?:[^()\n]*,\s*)?[A-Za-z_$][\w$.?]*\s*(?:\?\.|\.)\s*replaced\b(?!\s*(?:\?\.|\.)\s*(?:supplement|page|supplement_page|document_sha256|supplement_document_sha256|derived)\b)\s*(?:,|\))"
    r"|\bfor\s*\(\s*(?:const|let|var)\s+(?:[A-Za-z_$][\w$]*|\{[^}]+\})\s+of\s+[^\n)]*\.known_accounts\b[\s\S]{0,200}?\.set\s*\("
    r"|(?:^|[^.])\b(?:originalPlan|originalTaskTree|originalDeptTree|origTaskIndex|origDeptIndex|origRootNode)\b)",
)

# File-local binding trackers for comparing figures against a variable bound to `*.replaced`
# or `*.replaced.<numeric_field>`, including object destructuring (review_1 M4, review_2 L3).
_REPLACED_OBJ_BINDING_RE = re.compile(
    r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*[^;\n]*\.replaced\b(?!\s*(?:\?\.|\.)\s*(?:supplement|page|supplement_page|document_sha256|supplement_document_sha256|derived)\b)"
)
_REPLACED_OBJ_DESTRUCT_RE = re.compile(
    r"\b(?:const|let|var)\s+\{[^}]*\breplaced(?:\s*:\s*([A-Za-z_$][\w$]*))?[^}]*\}\s*="
)
_REPLACED_FIELD_BINDING_RE = re.compile(
    r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*[^;\n]*\.replaced\s*(?:\?\.|\.)\s*"
    + _REPLACED_NUMERIC_FIELDS
    + r"\b"
)
_REPLACED_FIELD_DESTRUCT_RE = re.compile(
    r"\b(?:const|let|var)\s+\{([^}]+)\}\s*=\s*[^;\n]*\.replaced\b"
)
_DESTRUCT_NUMERIC_FIELD_ITEM_RE = re.compile(
    r"\b(" + _REPLACED_NUMERIC_FIELDS + r")(?:\s*:\s*([A-Za-z_$][\w$]*))?\b"
)

_SUPPLEMENTS_DEPRECATED_API_CALL_RE = re.compile(r"\b(?:getOriginalPlan|getOriginalLens)\s*\(")

# Removed client-side caveats/held-back scoping and counting helpers (hh-arch-caveats).
# Must stay deleted across every file under web/*/src/** (no re-export, no allowlist).
_CAVEATS_REMOVED_HELPERS_RE = re.compile(
    r"\b(?:"
    r"getDocumentCorrections|isOverallBudgetCorrection|overallResultCorrectionsForColumn"
    r"|columnKindMatchesRole|correctionTouchesColumn|unitTableCorrections"
    r"|unitResultCorrectionsForColumn|unitMovedAwayRefiles"
    r"|getResultHeldBackTables|getFinancialHeldBackTables|countHeldBackBreakdown"
    r"|wholeResultHeldBackCount|unitResultHeldBackCount|unitFinancialHeldBackCount"
    r")\b"
)

# Behavioural/structural patterns forbidden across web/*/src/** so correction
# scoping, refile cancellation, unused-row filtering, held-back table counting,
# and source-based figure_kind classification stay in packages/haushalt/src/haushalt/caveats.py.
_CAVEATS_CLIENT_SCOPING_RE = re.compile(
    r"(?:\.held_back_tables\b"
    r"|\b[A-Za-z_$][\w$]*(?:Doc|doc|document)\s*(?:\?\.|\.)\s*corrections\s*(?:\?\.)?\s*\.(?:filter|some|every|find|reduce|forEach|map|length)\b"
    r"|\bfor\s*\(\s*(?:const|let|var)\s+(?:[A-Za-z_$][\w$]*|\{[^}]+\})\s+of\s+[^\n)]*(?:Doc|doc|document)\s*(?:\?\.|\.)\s*corrections\b"
    r"|\.(?:filter|some|every|find)\s*\([\s\S]{0,160}?\bis_whole_budget\b"
    r"|\.column_kind\s*(?:===?|!==?)\s*[\"'](?:result|plan)[\"']"
    r"|\bfiscal_year\s*(?:<|<=|>|>=)\s*(?:new\s+Date|20\d\d)\b"
    r"|\b(?:isPreliminary|preliminaryResult)\b[\s\S]{0,80}?(?:fiscal_year|fiscalYear|currentYear)\b)"
)

# Removed client-side finance-statistics / history / census / CSV / lens-fallback helpers
# (hh-arch-history). Must stay deleted across every file under web/*/src/**.
_HISTORY_REMOVED_HELPERS_RE = re.compile(
    r"\b(?:"
    r"getFinanceStatsSourceFiles"
    r"|REVENUE_INDICATOR_CODES|KEY_INDICATOR_CODES|STAT_TAX_RATE_PAIRS|WEGWEISER_TAX_RATE_PAIRS"
    r"|CENSUS_YEAR_PATTERNS|extractCensusYears|detectFinanceStatsCensusBreaks"
    r"|selectPrimaryDebtPerResidentSeries|isSeriesAllZero"
    r"|computeUnbrokenTail|findMidSeriesGaps|extractAccountClosingAmount"
    r"|findLastUnbrokenTaxRateChange|unitFinancialNode"
    r")\b"
)

# Behavioural/structural patterns forbidden across web/*/src/** (outside src/copy/)
# so finance-statistics primary-series selection, history summaries, census-year
# extraction, publisher CSV reading, budget account-number extraction, and cross-lens
# financial fallbacks stay in packages/{finanzstatistik,bevoelkerung,haushalt}.
_HISTORY_CLIENT_HEURISTICS_RE = re.compile(
    r"(?:"
    # Hardcoded finance-statistics indicator codes (primary series is data in indicators.py)
    r"\b(?:wegweiser_debt_core_per_resident|debt_core_per_resident|debt_core_total"
    r"|debt_non_public_total|debt_core_yoy_pct|bylaw_property_tax_a_rate"
    r"|bylaw_property_tax_b_rate|bylaw_trade_tax_rate|hebesatz_grundsteuer_b"
    r"|hebesatz_gewerbesteuer|property_tax_b_revenue|trade_tax_revenue"
    r"|shared_taxes_share|income_tax_share|turnover_tax_share"
    r"|municipal_association_levy_per_resident|district_levy_rate)\b"
    # Regex guessing of indicator, tax-rate, or YoY names
    r"|property_tax_b\|grundsteuer_b|trade_tax\|gewerbesteuer|\(\?:[\^]_?\)yoy"
    # Reading indicators.csv in portal code (publisher URLs come from getFinanceStats sources[].files)
    r"|\b(?:readFile|readFileSync|path\.join|path\.resolve)\s*\([^)\n]*indicators\.csv"
    # Hardcoded municipal account codes for tax/grant/levy history (comes from getSeries)
    r"|[\"'](?:4012000|4013000|4021000|4022000|4111000|5372000|5341000)[\"']"
    # Cross-lens financial fallback in Unit.astro (both lenses agree via haushalt_lens_unit_check)
    r"|\bdept(?:Unit)?Node\s*(?:\?\.|\.)\s*financial\b"
    # Regex extraction of census years from population basis or indicator source_wording
    r"|\.(?:basis|source_wording)\s*(?:\?\.|\.)\s*match\s*\([^)\n]*(?:zensus|volkszählung|census)"
    # Source-key comparison in portal to choose or pair series (roles live in history.debt)
    r"|\.source_key\s*(?:===?|!==?)"
    r")",
    re.IGNORECASE,
)

# Intentional exceptions under web/*/src/**, keyed by
# (repo-relative path, rule name) -> reason. Stale entries fail the gate so
# this list may only shrink.
ALLOWED_UNIT_HEURISTICS_EXCEPTIONS: dict[tuple[str, str], str] = {
    (
        "web/haushalt/src/views/Home.astro",
        "supplements-client-aggregation",
    ): "Headline newest-plan card formats inline '(ursprünglich …)' from getBudget best.totals.replaced",
    (
        "web/haushalt/src/lib/investments.ts",
        "supplements-client-aggregation",
    ): "prepareInvestmentsTable formats inline '(ursprünglich …)' from getInvestments figures.replaced",
    (
        "web/haushalt/src/lib/questions.ts",
        "supplements-client-aggregation",
    ): "Q4 headline formats before/after sentence from inline totals.replaced and figures.replaced",
    (
        "web/haushalt/src/lib/view-helpers.ts",
        "supplements-client-aggregation",
    ): "formatResultHeroSummary formats inline '(ursprünglich …)' strip tags from replaced",
}


def _strip_js_comments_preserving_lines(text: str) -> str:
    """Blank out block comments and full-line ``//`` comments while keeping line numbers."""
    # Replace /* ... */ with equivalent newline count so line numbers match.
    no_block = re.sub(
        r"/\*[\s\S]*?\*/",
        lambda m: "\n" * m.group(0).count("\n"),
        text,
    )
    cleaned_lines: list[str] = []
    for line in no_block.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("//") or stripped.startswith("<!--"):
            cleaned_lines.append("")
        else:
            cleaned_lines.append(line)
    return "\n".join(cleaned_lines)


def _iter_web_unit_source_files(root: Path) -> list[Path]:
    files: list[Path] = []
    web_root = root / "web"
    if not web_root.is_dir():
        return files
    for src_dir in sorted(web_root.glob("*/src")):
        if not src_dir.is_dir():
            continue
        for candidate in sorted(src_dir.rglob("*")):
            if not candidate.is_file():
                continue
            if candidate.suffix not in _WEB_UNIT_SCAN_SUFFIXES:
                continue
            if candidate.name.endswith(".d.ts"):
                continue
            rel_parts = candidate.relative_to(root).parts
            if any(part in _WEB_UNIT_SKIP_DIR_NAMES for part in rel_parts):
                continue
            files.append(candidate)
    return files


def find_unit_heuristics_violations(
    root: Path = PROJECT_ROOT,
    *,
    allowed_exceptions: Mapping[tuple[str, str], str] = ALLOWED_UNIT_HEURISTICS_EXCEPTIONS,
) -> list[str]:
    """Return every unit-heuristic or hardcoded-level violation under ``web/*/src/**``.

    Moved units (``UnitRef.moved_to``), building-beside-task relations
    (``UnitRef.building_for``), whole-budget flags (``is_whole_budget``), and
    dotted printed codes (``printed_unit.code``) come from the API; plain level
    names and department root headings come from ``instance.toml``. No web
    source module may guess them from labels, codes or hardcoded level words
    unless justified in ``allowed_exceptions``. Stale allowlist entries fail
    the gate so the list may only shrink.
    """
    violations: list[str] = []
    for key, reason in allowed_exceptions.items():
        if not reason.strip():
            violations.append(f"ALLOWED_UNIT_HEURISTICS_EXCEPTIONS[{key!r}] has an empty reason")

    matched_allowlist: set[tuple[str, str]] = set()
    for file_path in _iter_web_unit_source_files(root):
        try:
            raw_text = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        rel_path = file_path.relative_to(root).as_posix()
        code_text = _strip_js_comments_preserving_lines(raw_text)
        is_copy_file = "/src/copy/" in rel_path
        is_glossary_terms_file = rel_path.endswith("/src/lib/terms.ts")
        is_income_lib_file = rel_path.endswith("/src/lib/income.ts")

        agg_regex = (
            _INCOME_CLIENT_AGGREGATION_RE
            if is_income_lib_file
            else _INCOME_ACCOUNTS_SUM_ANYWHERE_RE
        )
        if not is_copy_file:
            for agg_match in agg_regex.finditer(code_text):
                rule_name = "income-client-aggregation"
                allow_key = (rel_path, rule_name)
                if allow_key in allowed_exceptions:
                    matched_allowlist.add(allow_key)
                else:
                    lineno = code_text.count("\n", 0, agg_match.start()) + 1
                    violations.append(
                        f"{rel_path}:{lineno}: forbidden {rule_name!r}; compute account "
                        "netting, cash-effect dominance, and sums in packages/haushalt/src/haushalt/income.py"
                    )
            for topic_match in _TOPICS_CLIENT_AGGREGATION_RE.finditer(code_text):
                rule_name = "topics-client-aggregation"
                allow_key = (rel_path, rule_name)
                if allow_key in allowed_exceptions:
                    matched_allowlist.add(allow_key)
                else:
                    lineno = code_text.count("\n", 0, topic_match.start()) + 1
                    violations.append(
                        f"{rel_path}:{lineno}: forbidden {rule_name!r}; compute topic "
                        "parts, totals, subsidies, and interest sums in packages/haushalt/src/haushalt/topics.py"
                    )
            for series_match in _SERIES_CLIENT_AGGREGATION_RE.finditer(code_text):
                rule_name = "series-client-aggregation"
                allow_key = (rel_path, rule_name)
                if allow_key in allowed_exceptions:
                    matched_allowlist.add(allow_key)
                else:
                    lineno = code_text.count("\n", 0, series_match.start()) + 1
                    violations.append(
                        f"{rel_path}:{lineno}: forbidden {rule_name!r}; compute cross-year "
                        "matching, investment sums/checks, and money-flow reconciliation in "
                        "packages/haushalt/src/haushalt/series.py"
                    )
            for loop_match in _LOOP_REASSIGN_SUM_RE.finditer(code_text):
                rule_name = "series-client-aggregation"
                allow_key = (rel_path, rule_name)
                if allow_key in allowed_exceptions:
                    matched_allowlist.add(allow_key)
                else:
                    lineno = code_text.count("\n", 0, loop_match.start()) + 1
                    violations.append(
                        f"{rel_path}:{lineno}: forbidden {rule_name!r}; do not sum API "
                        "arrays in client loops (`t = t + ...`)"
                    )
            for supp_match in _SUPPLEMENTS_CLIENT_AGGREGATION_RE.finditer(code_text):
                rule_name = "supplements-client-aggregation"
                allow_key = (rel_path, rule_name)
                if allow_key in allowed_exceptions:
                    matched_allowlist.add(allow_key)
                else:
                    lineno = code_text.count("\n", 0, supp_match.start()) + 1
                    violations.append(
                        f"{rel_path}:{lineno}: forbidden {rule_name!r}; compute supplement "
                        "before/after diffs, dropped accounts, and rounding checks in "
                        "packages/haushalt/src/haushalt/supplements_api.py"
                    )
            for orig_match in _SUPPLEMENTS_DEPRECATED_API_CALL_RE.finditer(code_text):
                rule_name = "supplements-deprecated-original-api"
                allow_key = (rel_path, rule_name)
                if allow_key in allowed_exceptions:
                    matched_allowlist.add(allow_key)
                else:
                    lineno = code_text.count("\n", 0, orig_match.start()) + 1
                    violations.append(
                        f"{rel_path}:{lineno}: forbidden {rule_name!r}; read "
                        "getSupplements instead of removed getOriginalPlan/getOriginalLens"
                    )
            for cav_sym_match in _CAVEATS_REMOVED_HELPERS_RE.finditer(code_text):
                rule_name = "caveats-removed-helpers"
                allow_key = (rel_path, rule_name)
                if allow_key in allowed_exceptions:
                    matched_allowlist.add(allow_key)
                else:
                    lineno = code_text.count("\n", 0, cav_sym_match.start()) + 1
                    violations.append(
                        f"{rel_path}:{lineno}: forbidden {rule_name!r} "
                        f"({cav_sym_match.group(0)}); read precomputed getCaveats answers "
                        "instead of removed client-side caveat scoping/counting helpers"
                    )
            for cav_scope_match in _CAVEATS_CLIENT_SCOPING_RE.finditer(code_text):
                rule_name = "caveats-client-scoping"
                allow_key = (rel_path, rule_name)
                if allow_key in allowed_exceptions:
                    matched_allowlist.add(allow_key)
                else:
                    lineno = code_text.count("\n", 0, cav_scope_match.start()) + 1
                    violations.append(
                        f"{rel_path}:{lineno}: forbidden {rule_name!r}; compute correction "
                        "scoping, refile cancellation, held-back counts, and figure_kind in "
                        "packages/haushalt/src/haushalt/caveats.py"
                    )
            for hist_sym_match in _HISTORY_REMOVED_HELPERS_RE.finditer(code_text):
                rule_name = "history-removed-helpers"
                allow_key = (rel_path, rule_name)
                if allow_key in allowed_exceptions:
                    matched_allowlist.add(allow_key)
                else:
                    lineno = code_text.count("\n", 0, hist_sym_match.start()) + 1
                    violations.append(
                        f"{rel_path}:{lineno}: forbidden {rule_name!r} "
                        f"({hist_sym_match.group(0)}); read precomputed history, census, "
                        "series, and unit financial answers from the APIs"
                    )
            for hist_heur_match in _HISTORY_CLIENT_HEURISTICS_RE.finditer(code_text):
                rule_name = "history-client-heuristics"
                allow_key = (rel_path, rule_name)
                if allow_key in allowed_exceptions:
                    matched_allowlist.add(allow_key)
                else:
                    lineno = code_text.count("\n", 0, hist_heur_match.start()) + 1
                    violations.append(
                        f"{rel_path}:{lineno}: forbidden {rule_name!r} "
                        f"({hist_heur_match.group(0)}); keep indicator selection, census "
                        "years, source file URLs, tax/levy extraction, and lens unit figures "
                        "in packages/{finanzstatistik,bevoelkerung,haushalt}"
                    )
            rep_vars = {m.group(1) for m in _REPLACED_OBJ_BINDING_RE.finditer(code_text)} | {
                m.group(1) or "replaced" for m in _REPLACED_OBJ_DESTRUCT_RE.finditer(code_text)
            }
            for rep_var in sorted(rep_vars):
                rep_cmp_re = re.compile(
                    rf"(?:(?:!==?|===?|-)\s*{re.escape(rep_var)}\s*(?:\?\.|\.)\s*{_REPLACED_NUMERIC_FIELDS}\b"
                    rf"|\b{re.escape(rep_var)}\s*(?:\?\.|\.)\s*{_REPLACED_NUMERIC_FIELDS}\b[\s\S]{{0,120}}?(?:!==?|===?|-\s*[A-Za-z_$])"
                    rf"|\b{re.escape(rep_var)}\s*(?:\?\.|\.)\s*{_REPLACED_NUMERIC_FIELDS}\b(?:\s*,|\s*\))"
                    rf"|\b{re.escape(rep_var)}\s*\[)"
                )
                for rep_match in rep_cmp_re.finditer(code_text):
                    rule_name = "supplements-client-aggregation"
                    allow_key = (rel_path, rule_name)
                    if allow_key in allowed_exceptions:
                        matched_allowlist.add(allow_key)
                    else:
                        lineno = code_text.count("\n", 0, rep_match.start()) + 1
                        violations.append(
                            f"{rel_path}:{lineno}: forbidden {rule_name!r}; do not compare "
                            "figures against `.replaced` in the portal — read getSupplements"
                        )
            rf_vars = {m.group(1) for m in _REPLACED_FIELD_BINDING_RE.finditer(code_text)}
            for d_match in _REPLACED_FIELD_DESTRUCT_RE.finditer(code_text):
                for item_match in _DESTRUCT_NUMERIC_FIELD_ITEM_RE.finditer(d_match.group(1)):
                    rf_vars.add(item_match.group(2) or item_match.group(1))
            for rf_var in sorted(rf_vars):
                rf_cmp_re = re.compile(
                    rf"(?:(?:!==?|===?|-)\s*{re.escape(rf_var)}\b|\b{re.escape(rf_var)}\b\s*(?:!==?|===?|-))"
                )
                for rf_match in rf_cmp_re.finditer(code_text):
                    rule_name = "supplements-client-aggregation"
                    allow_key = (rel_path, rule_name)
                    if allow_key in allowed_exceptions:
                        matched_allowlist.add(allow_key)
                    else:
                        lineno = code_text.count("\n", 0, rf_match.start()) + 1
                        violations.append(
                            f"{rel_path}:{lineno}: forbidden {rule_name!r}; do not compare "
                            "figures against `.replaced` in the portal — read getSupplements"
                        )
            for snap_var in sorted(
                {m.group(1) for m in _SNAP_LOOKUP_BINDING_RE.finditer(code_text)}
            ):
                use_re = re.compile(
                    rf"\b{re.escape(snap_var)}\s*(?:\?\.|\.)\s*taskIndex\s*(?:\?\.|\.)\s*byId\s*\.\s*get\s*\("
                )
                for use_match in use_re.finditer(code_text):
                    rule_name = "series-client-aggregation"
                    allow_key = (rel_path, rule_name)
                    if allow_key in allowed_exceptions:
                        matched_allowlist.add(allow_key)
                    else:
                        lineno = code_text.count("\n", 0, use_match.start()) + 1
                        violations.append(
                            f"{rel_path}:{lineno}: forbidden {rule_name!r}; compute cross-year "
                            "matching, investment sums/checks, and money-flow reconciliation in "
                            "packages/haushalt/src/haushalt/series.py"
                        )
            for idx_var in sorted(
                {
                    m.group(1) or m.group(2) or "taskIndex"
                    for m in _TASK_INDEX_BINDING_RE.finditer(code_text)
                }
            ):
                idx_use_re = re.compile(
                    rf"\b{re.escape(idx_var)}\s*(?:\?\.|\.)\s*byId\s*\.\s*get\s*\("
                )
                for idx_match in idx_use_re.finditer(code_text):
                    rule_name = "series-client-aggregation"
                    allow_key = (rel_path, rule_name)
                    if allow_key in allowed_exceptions:
                        matched_allowlist.add(allow_key)
                    else:
                        lineno = code_text.count("\n", 0, idx_match.start()) + 1
                        violations.append(
                            f"{rel_path}:{lineno}: forbidden {rule_name!r}; compute cross-year "
                            "matching, investment sums/checks, and money-flow reconciliation in "
                            "packages/haushalt/src/haushalt/series.py"
                        )

        for lineno, line in enumerate(code_text.splitlines(), start=1):
            for rule_name, pattern, skip_in_copy, skip_in_terms in _UNIT_HEURISTIC_CODE_PATTERNS:
                if is_copy_file and skip_in_copy:
                    continue
                if is_glossary_terms_file and skip_in_terms:
                    continue
                if pattern.search(line) is None:
                    continue
                allow_key = (rel_path, rule_name)
                if allow_key in allowed_exceptions:
                    matched_allowlist.add(allow_key)
                else:
                    violations.append(
                        f"{rel_path}:{lineno}: forbidden unit/level heuristic {rule_name!r}; "
                        "read unit relations, flags, printed codes and level names from the API "
                        "or instance.toml"
                    )

        if is_copy_file:
            match = _COPY_DEPT_ROOT_HEADING_RE.search(code_text)
            if match is not None:
                rule_name = "copy-department-root-heading"
                allow_key = (rel_path, rule_name)
                if allow_key in allowed_exceptions:
                    matched_allowlist.add(allow_key)
                else:
                    lineno = code_text.count("\n", 0, match.start()) + 1
                    violations.append(
                        f"{rel_path}:{lineno}: forbidden {rule_name!r}; department root "
                        "headings belong in instance.toml under [framework.department_heading]"
                    )

    for stale_key in sorted(set(allowed_exceptions) - matched_allowlist):
        violations.append(
            f"stale ALLOWED_UNIT_HEURISTICS_EXCEPTIONS entry {stale_key[0]} "
            f"({stale_key[1]!r}) — remove it so the list only shrinks"
        )

    return violations


def check_unit_heuristics() -> None:
    """Gate stage refusing label/code unit heuristics and hardcoded level names in web/."""
    violations = find_unit_heuristics_violations(PROJECT_ROOT)
    if violations:
        print("unit heuristics or hardcoded level names found under web/*/src/:")
        for violation in violations:
            print(f"  {violation}")
        sys.exit(1)


_WAHLEN_SHARED_IMPORT_RE = re.compile(
    r"""(?:"""
    r"""\bfrom\s+["']([^"']+)["']"""
    r"""|\bimport\s+["']([^"']+)["']"""
    r"""|\bimport\s*\(\s*["']([^"']+)["']"""
    r"""|\bnew\s+URL\s*\(\s*["']([^"']+)["']"""
    r"""|@import\s+(?:url\(\s*)?["']?([^"')\s;]+)["']?\s*\)?"""
    r"""|\burl\(\s*["']?([^"')\s]+)["']?\s*\)"""
    r"""|///\s*<reference\s+path=["']([^"']+)["']"""
    r""")"""
)
_WAHLEN_IMPORT_META_GLOB_RE = re.compile(r"\bimport\.meta\.glob\s*\(([\s\S]*?)\)")
_QUOTED_STRING_RE = re.compile(r"""["']([^"']+)["']""")
_WAHLEN_SKIP_DIRS = frozenset({"node_modules", ".astro", "dist"})
_WAHLEN_CODE_SUFFIXES = frozenset({".ts", ".js", ".mjs", ".astro", ".svelte", ".css"})

_STYLE_BLOCK_RE = re.compile(r"<style\b[^>]*>[\s\S]*?</style>", re.IGNORECASE)
_HTML_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_ASTRO_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n|\Z)")
_SVELTE_SCRIPT_RE = re.compile(r"<script\b[^>]*>([\s\S]*?)</script>", re.IGNORECASE)

_JS_NON_VALUE_KEYWORDS = frozenset(
    {
        "return",
        "throw",
        "case",
        "in",
        "of",
        "instanceof",
        "typeof",
        "void",
        "delete",
        "new",
        "await",
        "yield",
        "import",
        "export",
        "from",
        "as",
        "else",
        "do",
        "try",
        "const",
        "let",
        "var",
        "function",
        "if",
        "for",
        "while",
        "switch",
        "type",
        "interface",
    }
)
_JS_COMPOUND_ARITH_OPS = frozenset({"+=", "-=", "*=", "/=", "%=", "**=", "++", "--"})
_JS_BINARY_ARITH_OPS = frozenset({"+", "-", "*", "/", "%", "**"})
_JS_FORBIDDEN_METHODS = frozenset({"reduce", "reduceRight", "sort"})
_JS_FORBIDDEN_SUM_CALLS = frozenset({"sumAmounts"})


def _strip_style_blocks_preserving_lines(text: str) -> str:
    return _STYLE_BLOCK_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)


def _strip_html_comments_preserving_lines(text: str) -> str:
    return _HTML_COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)


def _iter_wahlen_import_specs(text: str) -> list[tuple[int, str]]:
    """Return (lineno, specifier) for every static, dynamic, glob, URL or CSS import."""
    hits: list[tuple[int, str]] = []
    for match in _WAHLEN_SHARED_IMPORT_RE.finditer(text):
        spec = next(g for g in match.groups() if g is not None)
        lineno = text.count("\n", 0, match.start()) + 1
        hits.append((lineno, spec))
    for glob_match in _WAHLEN_IMPORT_META_GLOB_RE.finditer(text):
        base_offset = glob_match.start(1)
        for str_match in _QUOTED_STRING_RE.finditer(glob_match.group(1)):
            lineno = text.count("\n", 0, base_offset + str_match.start()) + 1
            hits.append((lineno, str_match.group(1)))
    return hits


def find_wahlen_shared_import_violations(root: Path = PROJECT_ROOT) -> list[str]:
    """Refuse cross-package imports into web/haushalt outside web/wahlen/src/shared/."""
    violations: list[str] = []
    wahlen_src = root / "web/wahlen/src"
    if not wahlen_src.is_dir():
        return violations
    wahlen_root = (root / "web/wahlen").resolve()
    haushalt_src = (root / "web/haushalt/src").resolve()
    shared_dir = (wahlen_src / "shared").resolve()

    for file_path in sorted(wahlen_src.rglob("*")):
        if not file_path.is_file() or file_path.suffix not in _WAHLEN_CODE_SUFFIXES:
            continue
        if any(part in _WAHLEN_SKIP_DIRS for part in file_path.relative_to(root).parts):
            continue
        rel_path = file_path.relative_to(root).as_posix()
        in_shared = shared_dir in file_path.resolve().parents
        try:
            text = _strip_js_comments_preserving_lines(file_path.read_text(encoding="utf-8"))
        except UnicodeDecodeError:
            continue
        for lineno, spec in _iter_wahlen_import_specs(text):
            if not spec.startswith("."):
                continue
            probe = spec.split("*", 1)[0] or spec
            resolved = (file_path.parent / probe).resolve()
            inside_wahlen = resolved == wahlen_root or wahlen_root in resolved.parents
            if inside_wahlen:
                continue
            if not in_shared:
                violations.append(
                    f"{rel_path}:{lineno}: cross-package import {spec!r} must go through web/wahlen/src/shared/"
                )
            elif not (resolved == haushalt_src or haushalt_src in resolved.parents):
                violations.append(
                    f"{rel_path}:{lineno}: shared boundary import {spec!r} must target web/haushalt/src/"
                )
    return violations


def check_wahlen_shared_imports() -> None:
    """Gate stage refusing imports from web/haushalt outside web/wahlen/src/shared/."""
    violations = find_wahlen_shared_import_violations(PROJECT_ROOT)
    if violations:
        print("shared-boundary violations in web/wahlen/src/:")
        for violation in violations:
            print(f"  {violation}")
        sys.exit(1)


def _extract_js_segments(raw_text: str, suffix: str) -> list[tuple[int, str, bool]]:
    """Extract (start_line, code_segment, allow_jsx) chunks of JS/TS from a source file."""
    if suffix in {".ts", ".js", ".mjs"}:
        return [(1, raw_text, False)]
    cleaned = _strip_html_comments_preserving_lines(_strip_style_blocks_preserving_lines(raw_text))
    segments: list[tuple[int, str, bool]] = []
    if suffix == ".astro":
        fm = _ASTRO_FRONTMATTER_RE.match(cleaned)
        if fm:
            segments.append((2, fm.group(1), False))
            body = cleaned[fm.end() :]
            body_start = cleaned.count("\n", 0, fm.end()) + 1
        else:
            body = cleaned
            body_start = 1
        segments.extend(
            (ln, expr, True) for ln, expr in _extract_brace_expressions(body, body_start)
        )
    elif suffix == ".svelte":
        for match in _SVELTE_SCRIPT_RE.finditer(cleaned):
            start_line = cleaned.count("\n", 0, match.start(1)) + 1
            segments.append((start_line, match.group(1), False))
        template = _SVELTE_SCRIPT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), cleaned)
        segments.extend((ln, expr, False) for ln, expr in _extract_brace_expressions(template, 1))
    return segments


def _extract_brace_expressions(template: str, base_line: int) -> list[tuple[int, str]]:
    """Extract top-level `{...}` JS expressions from an Astro or Svelte template."""
    segments: list[tuple[int, str]] = []
    i = 0
    n = len(template)
    line = base_line
    while i < n:
        ch = template[i]
        if ch == "\n":
            line += 1
            i += 1
            continue
        if ch != "{":
            i += 1
            continue
        start_line = line
        start_idx = i + 1
        depth = 1
        i += 1
        while i < n and depth > 0:
            c = template[i]
            if c == "\n":
                line += 1
            elif c in {'"', "'", "`"}:
                quote = c
                i += 1
                while i < n:
                    qc = template[i]
                    if qc == "\n":
                        line += 1
                    if qc == "\\":
                        i += 2
                        continue
                    if qc == quote:
                        break
                    i += 1
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    expr = template[start_idx:i].strip()
                    # Strip Svelte control prefixes (#if, :else if, #each, @const, etc.)
                    if expr.startswith(("#if ", ":else if ", "#each ", "@const ", "#key ")):
                        expr = expr.split(None, 1)[1]
                    elif expr.startswith(("/if", "/each", ":else", "/key")):
                        expr = ""
                    if expr:
                        segments.append((start_line, expr))
                    break
            i += 1
        i += 1
    return segments


_HTML_VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "source",
        "track",
        "wbr",
    }
)


def _tokenize_js(
    code: str, start_line: int, *, allow_jsx: bool = False
) -> list[tuple[str, str, int]]:
    """Tokenize JS/TS code into (kind, value, lineno) tuples for arithmetic auditing."""
    tokens: list[tuple[str, str, int]] = []
    i = 0
    n = len(code)
    line = start_line
    template_brace_stack: list[int] = []
    # Stack of JSX contexts when allow_jsx=True:
    # "tag" = inside <tag ...>, "void_tag" = inside <link/meta/input ...>,
    # "children" = inside <tag>...</tag>, "expr" = inside {...} within JSX.
    jsx_stack: list[str] = []

    def _prev_ends_value() -> bool:
        if not tokens:
            return False
        kind, val, _ = tokens[-1]
        if kind in {"NUM", "STR", "POST_BANG"}:
            return True
        if kind == "IDENT":
            return val not in _JS_NON_VALUE_KEYWORDS
        return kind == "PUNCT" and val in {")", "]"}

    def _skip_template_chunk() -> None:
        nonlocal i, line
        while i < n:
            c = code[i]
            if c == "\n":
                line += 1
                i += 1
            elif c == "\\":
                if i + 1 < n and code[i + 1] == "\n":
                    line += 1
                i += 2
            elif c == "`":
                i += 1
                tokens.append(("STR", "`...`", line))
                return
            elif c == "$" and i + 1 < n and code[i + 1] == "{":
                i += 2
                template_brace_stack.append(0)
                tokens.append(("PUNCT", "${", line))
                return
            else:
                i += 1
        tokens.append(("STR", "`...`", line))

    while i < n:
        ch = code[i]
        if ch in " \t\r":
            i += 1
            continue
        if ch == "\n":
            line += 1
            i += 1
            continue
        # Line comment
        if ch == "/" and i + 1 < n and code[i + 1] == "/":
            i += 2
            while i < n and code[i] != "\n":
                i += 1
            continue
        # Block comment
        if ch == "/" and i + 1 < n and code[i + 1] == "*":
            i += 2
            while i + 1 < n and not (code[i] == "*" and code[i + 1] == "/"):
                if code[i] == "\n":
                    line += 1
                i += 1
            i += 2
            continue
        # Strings
        if ch in {'"', "'"}:
            quote = ch
            tok_line = line
            i += 1
            while i < n:
                c = code[i]
                if c == "\n":
                    line += 1
                if c == "\\":
                    i += 2
                    continue
                if c == quote:
                    i += 1
                    break
                i += 1
            tokens.append(("STR", quote, tok_line))
            continue
        # Template literal start
        if ch == "`":
            i += 1
            _skip_template_chunk()
            continue
        # Track braces inside template `${...}`
        if ch == "{" and template_brace_stack:
            template_brace_stack[-1] += 1
            tokens.append(("PUNCT", "{", line))
            i += 1
            continue
        if ch == "}" and template_brace_stack:
            if template_brace_stack[-1] == 0:
                template_brace_stack.pop()
                tokens.append(("PUNCT", "}", line))
                i += 1
                _skip_template_chunk()
                continue
            template_brace_stack[-1] -= 1
            tokens.append(("PUNCT", "}", line))
            i += 1
            continue
        # JSX / HTML handling inside Astro template expressions
        if allow_jsx and not template_brace_stack:
            jsx_mode = jsx_stack[-1] if jsx_stack else None
            if jsx_mode == "children":
                if ch == "{":
                    jsx_stack.append("expr")
                    tokens.append(("PUNCT", "{", line))
                    i += 1
                    continue
                if ch == "<":
                    if i + 1 < n and code[i + 1] == "/":
                        # Closing tag </tag>
                        i += 2
                        while i < n and code[i] != ">":
                            if code[i] == "\n":
                                line += 1
                            i += 1
                        if i < n:
                            i += 1
                        jsx_stack.pop()
                        tokens.append(("JSX_PUNCT", "</>", line))
                        continue
                    if i + 1 < n and (code[i + 1].isalpha() or code[i + 1] == ">"):
                        tag_end = i + 1
                        while tag_end < n and (code[tag_end].isalnum() or code[tag_end] == "-"):
                            tag_end += 1
                        tag_name = code[i + 1 : tag_end].lower()
                        jsx_stack.append("void_tag" if tag_name in _HTML_VOID_TAGS else "tag")
                        tokens.append(("JSX_PUNCT", "<", line))
                        i += 1
                        continue
                # Plain HTML text inside JSX element
                if ch == "\n":
                    line += 1
                i += 1
                continue
            if jsx_mode in {"tag", "void_tag"}:
                if ch == "/" and i + 1 < n and code[i + 1] == ">":
                    jsx_stack.pop()
                    tokens.append(("JSX_PUNCT", "/>", line))
                    i += 2
                    continue
                if ch == ">":
                    if jsx_mode == "void_tag":
                        jsx_stack.pop()
                    else:
                        jsx_stack[-1] = "children"
                    tokens.append(("JSX_PUNCT", ">", line))
                    i += 1
                    continue
                if ch == "{":
                    jsx_stack.append("expr")
                    tokens.append(("PUNCT", "{", line))
                    i += 1
                    continue
                if ch.isalpha() or ch in "_$":
                    tok_line = line
                    start = i
                    while i < n and (code[i].isalnum() or code[i] in "_$-:"):
                        i += 1
                    tokens.append(("JSX_ATTR", code[start:i], tok_line))
                    continue
            if jsx_mode == "expr":
                if ch == "{":
                    jsx_stack.append("js_brace")
                    tokens.append(("PUNCT", "{", line))
                    i += 1
                    continue
                if ch == "}":
                    jsx_stack.pop()
                    tokens.append(("PUNCT", "}", line))
                    i += 1
                    continue
            if jsx_mode == "js_brace":
                if ch == "{":
                    jsx_stack.append("js_brace")
                    tokens.append(("PUNCT", "{", line))
                    i += 1
                    continue
                if ch == "}":
                    jsx_stack.pop()
                    tokens.append(("PUNCT", "}", line))
                    i += 1
                    continue
            if (
                jsx_mode in {None, "expr", "js_brace"}
                and ch == "<"
                and i + 1 < n
                and (code[i + 1].isalpha() or code[i + 1] == ">")
                and not _prev_ends_value()
            ):
                tag_end = i + 1
                while tag_end < n and (code[tag_end].isalnum() or code[tag_end] == "-"):
                    tag_end += 1
                tag_name = code[i + 1 : tag_end].lower()
                jsx_stack.append("void_tag" if tag_name in _HTML_VOID_TAGS else "tag")
                tokens.append(("JSX_PUNCT", "<", line))
                i += 1
                continue
        # Regex literal vs division operator
        if ch == "/" and not _prev_ends_value():
            tok_line = line
            i += 1
            in_class = False
            while i < n:
                c = code[i]
                if c == "\n":
                    line += 1
                    break
                if c == "\\":
                    i += 2
                    continue
                if c == "[":
                    in_class = True
                elif c == "]":
                    in_class = False
                elif c == "/" and not in_class:
                    i += 1
                    while i < n and code[i].isalpha():
                        i += 1
                    break
                i += 1
            tokens.append(("REGEX", "/.../", tok_line))
            continue
        # Numbers
        if ch.isdigit() or (ch == "." and i + 1 < n and code[i + 1].isdigit()):
            tok_line = line
            start = i
            while i < n and (code[i].isalnum() or code[i] in "._"):
                i += 1
            tokens.append(("NUM", code[start:i], tok_line))
            continue
        # Identifiers
        if ch.isalpha() or ch in "_$":
            tok_line = line
            start = i
            while i < n and (code[i].isalnum() or code[i] in "_$"):
                i += 1
            tokens.append(("IDENT", code[start:i], tok_line))
            continue
        # Multi-character operators
        three = code[i : i + 3]
        if three in {"===", "!==", "**=", ">>>", "..."}:
            tokens.append(("OP", three, line))
            i += 3
            continue
        two = code[i : i + 2]
        if two in {
            "=>",
            "==",
            "!=",
            "<=",
            ">=",
            "&&",
            "||",
            "??",
            "?.",
            "**",
            "++",
            "--",
            "+=",
            "-=",
            "*=",
            "/=",
            "%=",
            "<<",
            ">>",
        }:
            tokens.append(("OP", two, line))
            i += 2
            continue
        if ch == "!":
            kind = "POST_BANG" if _prev_ends_value() else "OP"
            tokens.append((kind, "!", line))
            i += 1
            continue
        if ch in "+-*/%":
            tokens.append(("OP", ch, line))
            i += 1
            continue
        tokens.append(("PUNCT", ch, line))
        i += 1
    return tokens


def _find_token_arithmetic_violations(
    tokens: list[tuple[str, str, int]],
    rel_path: str,
) -> list[str]:
    """Inspect a JS/TS token stream and flag any client-side arithmetic."""
    violations: list[str] = []
    n = len(tokens)
    for idx, (kind, val, lineno) in enumerate(tokens):
        if kind == "OP" and val in _JS_COMPOUND_ARITH_OPS:
            violations.append(
                f"{rel_path}:{lineno}: forbidden arithmetic (compound/update {val!r}); "
                "every share, sum, change and comparison comes from the read API"
            )
            continue
        if kind == "OP" and val in _JS_BINARY_ARITH_OPS:
            prev = tokens[idx - 1] if idx > 0 else None
            if prev is None:
                continue
            prev_kind, prev_val, _ = prev
            # `import * as x` / `export * from` is namespace syntax, not multiplication.
            if val == "*" and prev_kind == "IDENT" and prev_val in {"import", "export"}:
                continue
            ends_value = (
                prev_kind in {"NUM", "STR", "POST_BANG"}
                or (prev_kind == "IDENT" and prev_val not in _JS_NON_VALUE_KEYWORDS)
                or (prev_kind == "PUNCT" and prev_val in {")", "]"})
            )
            if ends_value:
                violations.append(
                    f"{rel_path}:{lineno}: forbidden arithmetic (binary operator {val!r}); "
                    "every share, sum, change and comparison comes from the read API"
                )
            continue
        if kind == "IDENT" and val == "Math":
            if (
                idx + 3 < n
                and tokens[idx + 1][1] == "."
                and tokens[idx + 2][0] == "IDENT"
                and tokens[idx + 3][1] == "("
            ):
                violations.append(
                    f"{rel_path}:{lineno}: forbidden arithmetic (Math.{tokens[idx + 2][1]}); "
                    "every share, sum, change and comparison comes from the read API"
                )
            continue
        if kind == "IDENT" and val == "d3":
            if (
                idx + 3 < n
                and tokens[idx + 1][1] == "."
                and tokens[idx + 2][1] == "sum"
                and tokens[idx + 3][1] == "("
            ):
                violations.append(
                    f"{rel_path}:{lineno}: forbidden arithmetic (d3.sum); "
                    "every share, sum, change and comparison comes from the read API"
                )
            continue
        if kind == "IDENT" and val in _JS_FORBIDDEN_SUM_CALLS:
            if idx + 1 < n and tokens[idx + 1][1] == "(":
                violations.append(
                    f"{rel_path}:{lineno}: forbidden arithmetic ({val}); "
                    "every share, sum, change and comparison comes from the read API"
                )
            continue
        if kind == "IDENT" and val in _JS_FORBIDDEN_METHODS:
            prev_val = tokens[idx - 1][1] if idx > 0 else ""
            next_val = tokens[idx + 1][1] if idx + 1 < n else ""
            if prev_val in {".", "?."} and next_val == "(":
                violations.append(
                    f"{rel_path}:{lineno}: forbidden arithmetic (.{val}); "
                    "every share, sum, change and comparison comes from the read API"
                )
    return violations


def find_wahlen_arithmetic_violations(root: Path = PROJECT_ROOT) -> list[str]:
    """Refuse client-side arithmetic (sums, shares, changes, Math.*, sorts) in web/wahlen/src/."""
    violations: list[str] = []
    wahlen_src = root / "web/wahlen/src"
    if not wahlen_src.is_dir():
        return violations
    for file_path in sorted(wahlen_src.rglob("*")):
        if not file_path.is_file() or file_path.suffix not in _WEB_UNIT_SCAN_SUFFIXES:
            continue
        if file_path.name.endswith(".d.ts"):
            continue
        if any(part in _WAHLEN_SKIP_DIRS for part in file_path.relative_to(root).parts):
            continue
        rel_path = file_path.relative_to(root).as_posix()
        try:
            raw_text = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for start_line, segment, allow_jsx in _extract_js_segments(raw_text, file_path.suffix):
            tokens = _tokenize_js(segment, start_line, allow_jsx=allow_jsx)
            violations.extend(_find_token_arithmetic_violations(tokens, rel_path))
    return violations


def check_wahlen_no_arithmetic() -> None:
    """Gate stage refusing arithmetic on election figures in web/wahlen/src/."""
    violations = find_wahlen_arithmetic_violations(PROJECT_ROOT)
    if violations:
        print("client-side arithmetic found in web/wahlen/src/:")
        for violation in violations:
            print(f"  {violation}")
        sys.exit(1)


STAGES: list[tuple[str, Callable[[], int | None]]] = [
    ("Shared Mechanics", check_shared_mechanics),
    ("Portal Domain", check_portal_domain),
    ("Form Rows", check_form_rows),
    ("Unit Heuristics", check_unit_heuristics),
    ("Wahlen Shared Imports", check_wahlen_shared_imports),
    ("Wahlen No Arithmetic", check_wahlen_no_arithmetic),
]
STAGE_GROUPS: dict[str, str] = {
    "Shared Mechanics": "repo",
    "Portal Domain": "repo",
    "Form Rows": "repo",
    "Unit Heuristics": "repo",
    "Wahlen Shared Imports": "repo",
    "Wahlen No Arithmetic": "repo",
}
STAGE_INPUTS: dict[str, list[str]] = {
    "Shared Mechanics": [
        "scripts/project_checks.py",
        "packages/*/src/**/*.py",
        "web/*/src/lib/api/*.ts",
    ],
    "Portal Domain": [
        "scripts/project_checks.py",
        "web/haushalt/src/**",
        "web/haushalt/scripts/**",
        "web/haushalt/astro.config.mjs",
        "web/wahlen/src/**",
        "web/wahlen/scripts/**",
        "web/wahlen/astro.config.mjs",
        "packages/**",
        "scripts/check-live.sh",
        ".github/workflows/**",
    ],
    "Form Rows": [
        "scripts/project_checks.py",
        "packages/budget_pdf/src/budget_pdf/state_forms.py",
        "packages/haushalt/src/**/*.py",
        "web/*/src/**",
        "web/haushalt/tests/helpers/row-meta.json",
    ],
    "Unit Heuristics": [
        "scripts/project_checks.py",
        "web/*/src/**",
    ],
    "Wahlen Shared Imports": [
        "scripts/project_checks.py",
        "web/wahlen/src/**",
    ],
    "Wahlen No Arithmetic": [
        "scripts/project_checks.py",
        "web/wahlen/src/**",
    ],
}
TYPE_TARGETS: list[Path] = []
TYPST_HANDWRITTEN_EXTRA: list[Path] = []
MAIL_ADDRESSES: dict[str, str] = {}
MAIL_ADDRESS_PATHS: dict[str, str] = {}
