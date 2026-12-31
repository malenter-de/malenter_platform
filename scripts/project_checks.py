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
import tomllib
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from common import PROJECT_ROOT

# Packages under packages/ that are not dataset application packages:
# malenter owns the shared mechanics; haushaltsrecht owns state budget law;
# budget_pdf, kslplus, election_files and event_feeds are pure readers.
_NON_APPLICATION_PACKAGES = frozenset(
    {"malenter", "budget_pdf", "kslplus", "haushaltsrecht", "election_files", "event_feeds"}
)

# Readers that hand over malenter.reading tables and may import nothing else of malenter.
_HANDOVER_READER_PACKAGES = frozenset({"budget_pdf", "kslplus"})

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
    ): "Thin dataset-specific public wrapper forwarding indicator_rows/sources to malenter.release.write_dataset_release_files",
    (
        "packages/finanzstatistik/src/finanzstatistik/release.py",
        "format_release_summary",
    ): "Thin dataset-specific public wrapper formatting FinanceStatsReleaseResult via malenter.release.format_dataset_release_summary",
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


def _exact_lcs_length(first: str, second: str) -> int:
    """Compute exact LCS length via bit-parallel Allison-Dix using C-speed big ints."""
    if len(first) > len(second):
        first, second = second, first
    if not first:
        return 0
    masks: dict[str, int] = {}
    for idx, ch in enumerate(first):
        masks[ch] = masks.get(ch, 0) | (1 << idx)
    all_ones = (1 << len(first)) - 1
    state = all_ones
    for ch in second:
        u = state & masks.get(ch, 0)
        state = ((state + u) | (state - u)) & all_ones
    return len(first) - state.bit_count()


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
    by_name: dict[str, list[tuple[str, str, int, int, ast.AST]]] = collections.defaultdict(list)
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
                    by_name[node.name].append(("malenter", rel_path, node.lineno, line_count, node))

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
                        (pkg_dir.name, rel_path, node.lineno, line_count, node)
                    )

    for name, entries in sorted(by_name.items()):
        if len({entry[0] for entry in entries}) < 2:
            continue
        seen: list[tuple[str, str, int, int, str]] = []
        for pkg, rel_path, lineno, line_count, node in entries:
            dump = ast.dump(node)
            if pkg == "malenter":
                seen.append((pkg, rel_path, lineno, line_count, dump))
                continue
            best_sim = 0.0
            best_peer: str | None = None
            for peer_pkg, peer_rel, peer_line, _peer_len, peer_dump in seen:
                if peer_pkg == pkg:
                    continue
                total_len = len(dump) + len(peer_dump)
                if (
                    total_len == 0
                    or (2 * min(len(dump), len(peer_dump)) / total_len) < _AST_SIMILARITY_THRESHOLD
                ):
                    continue
                # Every SequenceMatcher matching is a common subsequence, so
                # 2 * LCS / (|a| + |b|) is an exact upper bound on ratio().
                if (2 * _exact_lcs_length(dump, peer_dump) / total_len) < _AST_SIMILARITY_THRESHOLD:
                    continue
                matcher = difflib.SequenceMatcher(None, dump, peer_dump, autojunk=False)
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
            seen.append((pkg, rel_path, lineno, line_count, dump))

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
    "web/termine/src",
    "web/termine/scripts",
    "packages",
    ".github/workflows",
)
_PORTAL_DOMAIN_SCAN_FILES: tuple[str, ...] = (
    "web/haushalt/astro.config.mjs",
    "web/wahlen/astro.config.mjs",
    "web/termine/astro.config.mjs",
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
_FRAMEWORK_REGEX_RE = re.compile(r"\[1-6\](?:\\\.|\[0-9\]|\\d|\{)")
_ACCOUNT_PREFIX_RE = re.compile(r"^[4-7]\d{2,3}$")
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
        if node.attr == "total":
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
# (backed by haushaltsrecht.state_forms) and never return to the portal.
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


_WEB_FORM_ROW_LINE_QUICK_TOKENS: dict[str, tuple[str, ...]] = {
    "feeds-const": ("feeds",),
    "feeds-property": ("feeds",),
    "form-row-const": ("row",),
    "row-number-comparison": ("row",),
    "row-literal-set-or-array": ("row",),
    "row-literal-call-arg": ("kind", "row"),
    "row-keyed-kind-symbol": ("kind",),
    "other-income-label-regex": ("sonstige", "übrige"),
    "internal-charges-label-regex": ("leistungsbeziehungen",),
    "row-label-regex": ("label",),
}
_WEB_FORM_ROW_LINE_PREFILTERS: tuple[
    tuple[str, re.Pattern[str], re.Pattern[str], tuple[str, ...]], ...
] = tuple(
    (
        name,
        pat,
        re.compile(pat.pattern, pat.flags | re.MULTILINE),
        _WEB_FORM_ROW_LINE_QUICK_TOKENS.get(name, ()),
    )
    for name, pat in _WEB_FORM_ROW_LINE_PATTERNS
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
        rel_path = file_path.relative_to(root).as_posix()
        try:
            raw_text = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        code_text = _strip_js_comments_preserving_lines(raw_text)
        lower_text = code_text.lower()
        is_explain_copy_file = "/src/copy/explain-" in rel_path

        file_hits: list[tuple[int, str]] = []
        lines: list[str] | None = None
        for rule_name, pattern, prefilter, quick_tokens in _WEB_FORM_ROW_LINE_PREFILTERS:
            # CalendarDate.feeds in termine.openapi.yaml names iCalendar feed slugs,
            # not budget account-to-row feeds; every other Form Rows rule applies.
            if rel_path.startswith("web/termine/") and rule_name == "feeds-property":
                continue
            if quick_tokens and not any(tok in lower_text for tok in quick_tokens):
                continue
            if prefilter.search(code_text) is None:
                continue
            if lines is None:
                lines = code_text.splitlines()
            for lineno, line in enumerate(lines, start=1):
                if pattern.search(line) is not None:
                    file_hits.append((lineno, rule_name))

        # Track file-local scalar integer bindings 1..48 compared against a row variable.
        if "row" in lower_text:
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
        if "label" in lower_text:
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
        if "row" in lower_text:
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
                use_re = re.compile(
                    rf"\b{re.escape(name)}\s*\[\s*(?:String\s*\()?\s*{_WEB_ROW_TARGET}"
                )
                for match in use_re.finditer(code_text):
                    lineno = code_text.count("\n", 0, match.start()) + 1
                    file_hits.append((lineno, "row-keyed-kind-map"))

            if "switch" in code_text:
                for match in _WEB_ROW_SWITCH_RE.finditer(code_text):
                    lineno = code_text.count("\n", 0, match.start()) + 1
                    file_hits.append((lineno, "row-number-switch"))

            if "new" in code_text and "Map" in code_text:
                numeric_map_names = {
                    m.group(1) for m in _WEB_NUMERIC_MAP_DECL_RE.finditer(code_text)
                }
                for name in sorted(numeric_map_names):
                    use_re = re.compile(
                        rf"\b{re.escape(name)}\s*\.\s*(?:get|has)\s*\([^)\n]*{_WEB_ROW_ACCESS}"
                    )
                    for match in use_re.finditer(code_text):
                        lineno = code_text.count("\n", 0, match.start()) + 1
                        file_hits.append((lineno, "row-keyed-kind-map"))

        if "enum" in code_text:
            for match in _WEB_ROW_ENUM_RE.finditer(code_text):
                lineno = code_text.count("\n", 0, match.start()) + 1
                file_hits.append((lineno, "form-row-const"))

        if is_explain_copy_file:
            for match in _WEB_EXPLAIN_KINDS_MAP_RE.finditer(code_text):
                lineno = code_text.count("\n", 0, match.start()) + 1
                file_hits.append((lineno, "explain-row-kinds-map"))

        if any(tok in code_text for tok in ("KIND", "ROW", "SLUG", "LABEL", "EXPLAIN", "Record")):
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


def _expected_row_meta_payload() -> dict[str, dict[str, dict[str, object]]]:
    """Load canonical row-spec metadata from ``haushaltsrecht.SCHLESWIG_HOLSTEIN``."""
    src_dir = str(PROJECT_ROOT / "packages/haushaltsrecht/src")
    added = src_dir not in sys.path
    if added:
        sys.path.insert(0, src_dir)
    try:
        mod = importlib.import_module("haushaltsrecht")
        return mod.SCHLESWIG_HOLSTEIN.row_specs_payload()
    finally:
        if added and src_dir in sys.path:
            sys.path.remove(src_dir)


def _check_web_row_meta_sync(root: Path) -> list[str]:
    """Verify ``web/haushalt/tests/helpers/row-meta.json`` matches ``haushaltsrecht.state_forms``."""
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
            "packages/haushaltsrecht/src/haushaltsrecht/state_forms.py; regenerate with "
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
    catalogues belong in ``packages/haushaltsrecht/src/haushaltsrecht/state_forms.py``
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
    for py_root in (
        root / "packages" / "haushalt" / "src",
        root / "packages" / "budget_pdf" / "src",
    ):
        if not py_root.is_dir():
            continue
        for py_file in sorted(py_root.rglob("*.py")):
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
                            isinstance(comp, ast.Constant)
                            and not isinstance(comp.value, bool)
                            and comp.value == _FORM_ROW_MAX
                        ) or (
                            isinstance(left, ast.Constant)
                            and not isinstance(left.value, bool)
                            and left.value == _FORM_ROW_MAX
                        ):
                            file_hits.append(
                                (node.lineno, f"hardcoded max form row ({ast.unparse(node)})")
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
                    call_name = _node_ident_name(node.func)
                    if (
                        call_name == "Finding"
                        and node.args
                        and isinstance(node.args[0], ast.Constant)
                        and _is_form_row_int(node.args[0].value, min_value=1)
                    ):
                        file_hits.append(
                            (
                                node.lineno,
                                f"hardcoded Finding row literal ({ast.unparse(node)})",
                            )
                        )
                    if (
                        isinstance(node.func, ast.Attribute)
                        and node.func.attr in {"compile", "match", "fullmatch", "search"}
                        and node.args
                        and isinstance(node.args[0], ast.Constant)
                        and isinstance(node.args[0].value, str)
                        and _FRAMEWORK_REGEX_RE.search(node.args[0].value)
                    ):
                        file_hits.append(
                            (
                                node.lineno,
                                f"hardcoded product-framework regex ({ast.unparse(node)})",
                            )
                        )
                    if (
                        isinstance(node.func, ast.Attribute)
                        and node.func.attr == "startswith"
                        and node.args
                    ):
                        prefix_arg = node.args[0]
                        prefix_strs: list[str] = []
                        if isinstance(prefix_arg, ast.Constant) and isinstance(
                            prefix_arg.value, str
                        ):
                            prefix_strs.append(prefix_arg.value)
                        elif isinstance(prefix_arg, ast.Tuple):
                            prefix_strs.extend(
                                elt.value
                                for elt in prefix_arg.elts
                                if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                            )
                        if any(_ACCOUNT_PREFIX_RE.fullmatch(s) for s in prefix_strs):
                            file_hits.append(
                                (
                                    node.lineno,
                                    f"hardcoded account-prefix literal ({ast.unparse(node)})",
                                )
                            )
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
                    "haushaltsrecht.state_forms"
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
        print("model-form row numbers hardcoded outside haushaltsrecht.state_forms:")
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


_UNIT_HEURISTIC_LOWER_QUICK_TOKENS: dict[str, tuple[str, ...]] = {
    "building-label-regex": ("geb", "liegenschaft", "immobili", "hochbau", "grundst"),
    "district-levy-label-match": ("kreisumlage",),
    "level-word-code-dispatch": ("produkt",),
    "level-word-literal-or-map": (
        "produkt",
        "budgetgruppe",
        "teilhaushalt",
        "sachbereich",
        "gesamtbudget",
        "gesamthaushalt",
        "sonderbudget",
    ),
    "copy-level-plain-names": (
        "levelplainnames",
        "produktbudget",
        "budgetgruppe",
        "teilhaushalt",
        "sachbereich",
    ),
    "general-finance-product-code": ("6", "general_finance", "tax_transfer"),
    "account-chart-table": (
        "account_chart_entries",
        "lookupaccountchart",
        "formatchartaccountlabel",
        "eob_correction_expansion",
        "truncated_label_patterns",
        "netaccountcorrectionpairs",
        "summarizecasheffectdominance",
        "correction_label_suffix_re",
        "kontenrahmen",
        "eöb",
        "berichtigung",
    ),
    "topics-toml-read": ("topics",),
}
_UNIT_HEURISTIC_CODE_PREFILTERS: tuple[
    tuple[str, re.Pattern[str], re.Pattern[str], bool, bool, tuple[str, ...]], ...
] = tuple(
    (
        name,
        pat,
        re.compile(pat.pattern, pat.flags | re.MULTILINE),
        skip_copy,
        skip_terms,
        _UNIT_HEURISTIC_LOWER_QUICK_TOKENS.get(name, ()),
    )
    for name, pat, skip_copy, skip_terms in _UNIT_HEURISTIC_CODE_PATTERNS
)


_INCOME_ANYWHERE_QUICK_TOKENS: tuple[str, ...] = (
    "accounts",
    "other_units",
    "kinds",
)
_TOPICS_AGG_QUICK_TOKENS: tuple[str, ...] = (
    "reduce",
    "+=",
    "d3.sum",
    "sumAmounts",
    "income_eur",
)
_SERIES_AGG_DIRECT_TOKENS: tuple[str, ...] = (
    "investing_out",
    "unitsSum",
    "unitSum",
    "incomeKindsSum",
    "areasExpensesSum",
    "expenseKindsSum",
    "Math.abs",
    "taskIndex",
)
_SERIES_AGG_SUM_TOKENS: tuple[str, ...] = (
    "reduce",
    "+=",
    "d3.sum",
    "sumAmounts",
)
_SUPPLEMENTS_AGG_QUICK_TOKENS: tuple[str, ...] = (
    "replaced",
    "Math.abs",
    "precisionEur",
    "precision_eur",
    "known_accounts",
    "originalPlan",
    "originalTaskTree",
    "originalDeptTree",
    "origTaskIndex",
    "origDeptIndex",
    "origRootNode",
)
_CAVEATS_SCOPE_QUICK_TOKENS: tuple[str, ...] = (
    "held_back_tables",
    "corrections",
    "is_whole_budget",
    "column_kind",
    "fiscal_year",
    "fiscalYear",
    "currentYear",
)


_JS_REGEX_PREFIX_KEYWORDS: frozenset[str] = frozenset(
    {
        "return",
        "case",
        "throw",
        "in",
        "of",
        "typeof",
        "void",
        "delete",
        "yield",
        "await",
        "else",
        "do",
        "new",
    }
)
_JS_REGEX_PREFIX_CHARS: frozenset[str] = frozenset("=([{,;:?!&|^~+-*%<>\n")


def _can_start_js_regex(out: list[str]) -> bool:
    """Return True when the preceding non-space token allows a JS regex literal."""
    idx = len(out) - 1
    while idx >= 0 and out[idx] in " \t\r":
        idx -= 1
    if idx < 0:
        return True
    ch = out[idx]
    if ch in _JS_REGEX_PREFIX_CHARS:
        return True
    if ch.isalnum() or ch in "_$":
        end = idx + 1
        while idx >= 0 and (out[idx].isalnum() or out[idx] in "_$"):
            idx -= 1
        word = "".join(out[idx + 1 : end])
        return word in _JS_REGEX_PREFIX_KEYWORDS
    return False


def _strip_js_comments_preserving_lines(text: str) -> str:
    """Blank out JS/TS block and line comments without breaking strings or regexes."""
    out: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""

        # Block comment: preserve newline count so line numbers stay exact.
        if ch == "/" and nxt == "*":
            end = text.find("*/", i + 2)
            if end == -1:
                out.append("\n" * text[i:].count("\n"))
                break
            out.append("\n" * text[i : end + 2].count("\n"))
            i = end + 2
            continue

        # Line comment: drop until newline.
        if ch == "/" and nxt == "/":
            end = text.find("\n", i + 2)
            if end == -1:
                break
            i = end
            continue

        # Single- or double-quoted string literal.
        if ch in ("'", '"'):
            quote = ch
            start = i
            i += 1
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    i += 2
                    continue
                if c == quote:
                    i += 1
                    break
                if c == "\n":
                    break
                i += 1
            out.extend(text[start:i])
            continue

        # Template literal (may span lines).
        if ch == "`":
            start = i
            i += 1
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    i += 2
                    continue
                if c == "`":
                    i += 1
                    break
                i += 1
            out.extend(text[start:i])
            continue

        # Regular expression literal (cannot start with // or /*, handled above).
        if ch == "/" and _can_start_js_regex(out):
            start = i
            i += 1
            in_class = False
            closed = False
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    i += 2
                    continue
                if c == "\n":
                    break
                if c == "[":
                    in_class = True
                elif c == "]":
                    in_class = False
                elif c == "/" and not in_class:
                    i += 1
                    while i < n and text[i].isalpha():
                        i += 1
                    closed = True
                    break
                i += 1
            if closed:
                out.extend(text[start:i])
                continue
            # Not a valid single-line regex literal (e.g. division); rewind.
            out.append("/")
            i = start + 1
            continue

        out.append(ch)
        i += 1

    stripped = "".join(out)
    cleaned_lines: list[str] = []
    for line in stripped.splitlines():
        if line.lstrip().startswith("<!--"):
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
        rel_path = file_path.relative_to(root).as_posix()
        try:
            raw_text = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        code_text = _strip_js_comments_preserving_lines(raw_text)
        lower_text = code_text.lower()
        is_copy_file = "/src/copy/" in rel_path
        is_glossary_terms_file = rel_path.endswith("/src/lib/terms.ts")
        is_income_lib_file = rel_path.endswith("/src/lib/income.ts")

        agg_regex = (
            _INCOME_CLIENT_AGGREGATION_RE
            if is_income_lib_file
            else _INCOME_ACCOUNTS_SUM_ANYWHERE_RE
        )
        if not is_copy_file:
            if is_income_lib_file or (
                any(tok in code_text for tok in _INCOME_ANYWHERE_QUICK_TOKENS)
                and any(tok in code_text for tok in _SERIES_AGG_SUM_TOKENS)
            ):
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
            if any(tok in code_text for tok in _TOPICS_AGG_QUICK_TOKENS):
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
            if any(tok in code_text for tok in _SERIES_AGG_DIRECT_TOKENS) or any(
                tok in code_text for tok in _SERIES_AGG_SUM_TOKENS
            ):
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
            if "+" in code_text and ("for" in code_text or "forEach" in code_text):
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
            if any(tok in code_text for tok in _SUPPLEMENTS_AGG_QUICK_TOKENS):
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
            if any(tok in code_text for tok in _CAVEATS_SCOPE_QUICK_TOKENS):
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

        lines: list[str] | None = None
        for (
            rule_name,
            pattern,
            prefilter,
            skip_in_copy,
            skip_in_terms,
            quick_tokens,
        ) in _UNIT_HEURISTIC_CODE_PREFILTERS:
            if is_copy_file and skip_in_copy:
                continue
            if is_glossary_terms_file and skip_in_terms:
                continue
            if quick_tokens and not any(tok in lower_text for tok in quick_tokens):
                continue
            if prefilter.search(code_text) is None:
                continue
            if lines is None:
                lines = code_text.splitlines()
            for lineno, line in enumerate(lines, start=1):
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
    r"""|\bimport\s*\(\s*["'`]([^"'`]+)["'`]"""
    r"""|\bnew\s+URL\s*\(\s*["'`]([^"'`]+)["'`]"""
    r"""|@import\s+(?:url\(\s*)?["']?([^"')\s;]+)["']?\s*\)?"""
    r"""|\burl\(\s*["']?([^"')\s]+)["']?\s*\)"""
    r"""|///\s*<reference\s+path=["']([^"']+)["']"""
    r""")"""
)
_WAHLEN_IMPORT_META_GLOB_RE = re.compile(r"\bimport\.meta\.glob\s*\(([\s\S]*?)\)")
_QUOTED_STRING_RE = re.compile(r"""["']([^"']+)["']""")
# A path into the budget portal in any string, such as a bundler's alias.
_WAHLEN_HAUSHALT_PATH_RE = re.compile(r"""["'`]((?:\.{1,2}/)+haushalt(?:/[^"'`]*)?)["'`]""")
_WAHLEN_SKIP_DIRS = frozenset({"node_modules", ".astro", "dist"})
_WAHLEN_CODE_SUFFIXES = frozenset({".ts", ".js", ".mjs", ".astro", ".svelte", ".css"})
_WAHLEN_HAUSHALT_PKG_RE = re.compile(r"^(?:@[^/]+/)?haushalt(?:/|$)")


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


def find_portal_shared_import_violations(
    package: str,
    root: Path = PROJECT_ROOT,
) -> list[str]:
    """Refuse cross-package imports into web/haushalt outside ``web/<package>/src/shared/``."""
    violations: list[str] = []
    pkg_dir = root / "web" / package
    if not pkg_dir.is_dir():
        return violations
    pkg_root = pkg_dir.resolve()
    haushalt_src = (root / "web/haushalt/src").resolve()
    shared_dir = (pkg_dir / "src/shared").resolve()
    allowed_browser_helper = f"web/{package}/tests/helpers/chrome.mjs"

    for file_path in sorted(pkg_dir.rglob("*")):
        if not file_path.is_file() or file_path.suffix not in _WAHLEN_CODE_SUFFIXES:
            continue
        rel_pkg = file_path.relative_to(pkg_dir)
        if any(part in _WAHLEN_SKIP_DIRS for part in rel_pkg.parts):
            continue
        rel_path = file_path.relative_to(root).as_posix()
        if rel_path == allowed_browser_helper:
            continue
        in_tests = rel_pkg.parts[0] == "tests"
        in_shared = shared_dir in file_path.resolve().parents
        try:
            text = _strip_js_comments_preserving_lines(file_path.read_text(encoding="utf-8"))
        except UnicodeDecodeError:
            continue
        specs = _iter_wahlen_import_specs(text)
        if not in_shared and not in_tests:
            found = set(specs)
            for path_match in _WAHLEN_HAUSHALT_PATH_RE.finditer(text):
                hit = (text.count("\n", 0, path_match.start()) + 1, path_match.group(1))
                if hit not in found:
                    violations.append(
                        f"{rel_path}:{hit[0]}: path {hit[1]!r} into the budget portal must go through "
                        f"web/{package}/src/shared/"
                    )
        for lineno, spec in specs:
            if _WAHLEN_HAUSHALT_PKG_RE.match(spec):
                if not in_shared:
                    violations.append(
                        f"{rel_path}:{lineno}: package import {spec!r} must go through web/{package}/src/shared/"
                    )
                continue
            if not spec.startswith("."):
                continue
            probe = spec.split("*", 1)[0] or spec
            resolved = (file_path.parent / probe).resolve()
            inside_pkg = resolved == pkg_root or pkg_root in resolved.parents
            if inside_pkg:
                continue
            if not in_shared:
                violations.append(
                    f"{rel_path}:{lineno}: cross-package import {spec!r} must go through web/{package}/src/shared/"
                )
            elif not (resolved == haushalt_src or haushalt_src in resolved.parents):
                violations.append(
                    f"{rel_path}:{lineno}: shared boundary import {spec!r} must target web/haushalt/src/"
                )
    return violations


def find_wahlen_shared_import_violations(root: Path = PROJECT_ROOT) -> list[str]:
    """Refuse cross-package imports into web/haushalt outside web/wahlen/src/shared/."""
    return find_portal_shared_import_violations("wahlen", root)


def check_wahlen_shared_imports() -> None:
    """Gate stage refusing imports from web/haushalt outside web/wahlen/src/shared/."""
    violations = find_wahlen_shared_import_violations(PROJECT_ROOT)
    if violations:
        print("shared-boundary violations in web/wahlen/:")
        for violation in violations:
            print(f"  {violation}")
        sys.exit(1)


_MAX_LINES_PACKAGES = ("election_files", "wahlen")
_MAX_LINES_WEB_PACKAGES = ("termine",)
_MAX_LINES_WEB_SUFFIXES = frozenset({".ts", ".js", ".mjs", ".astro", ".svelte", ".css"})
_MAX_LINES_WEB_SKIP_DIRS = frozenset({"node_modules", "dist", ".astro"})
_MAX_FILE_LINES = 600


def find_file_length_violations(root: Path = PROJECT_ROOT) -> list[str]:
    """Return any source or test file above 600 lines in packages subject to the line cap."""
    violations: list[str] = []
    for pkg in _MAX_LINES_PACKAGES:
        pkg_dir = root / "packages" / pkg
        if not pkg_dir.is_dir():
            continue
        for path in sorted(pkg_dir.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            line_count = len(path.read_text(encoding="utf-8").splitlines())
            if line_count > _MAX_FILE_LINES:
                rel = path.relative_to(root).as_posix()
                violations.append(f"{rel}: {line_count} lines (limit {_MAX_FILE_LINES})")
    for web_pkg in _MAX_LINES_WEB_PACKAGES:
        web_dir = root / "web" / web_pkg
        if not web_dir.is_dir():
            continue
        for path in sorted(web_dir.rglob("*")):
            if not path.is_file() or path.suffix not in _MAX_LINES_WEB_SUFFIXES:
                continue
            rel_parts = path.relative_to(web_dir).parts
            if any(part in _MAX_LINES_WEB_SKIP_DIRS for part in rel_parts):
                continue
            line_count = len(path.read_text(encoding="utf-8").splitlines())
            if line_count > _MAX_FILE_LINES:
                rel = path.relative_to(root).as_posix()
                violations.append(f"{rel}: {line_count} lines (limit {_MAX_FILE_LINES})")
    return violations


def check_termine_shared_boundary() -> None:
    """Gate stage enforcing the single shared-import boundary for ``web/termine``."""
    violations = find_portal_shared_import_violations("termine", PROJECT_ROOT)
    if violations:
        print("shared-boundary violations in web/termine/:")
        for violation in violations:
            print(f"  {violation}")
        sys.exit(1)


def check_file_length() -> None:
    """Gate stage enforcing the 600-line file cap on packages starting with the elections portal."""
    violations = find_file_length_violations(PROJECT_ROOT)
    if violations:
        print(f"files exceeding {_MAX_FILE_LINES} lines:")
        for violation in violations:
            print(f"  {violation}")
        sys.exit(1)


# Allowed workspace package-to-package imports for every package under
# packages/. Must stay in lockstep with ARCHITECTURE.md ("Allowed package
# imports"). Every package under packages/ must be listed here.
ALLOWED_PACKAGE_IMPORTS: dict[str, frozenset[str]] = {
    "malenter": frozenset(),
    "haushaltsrecht": frozenset(),
    "budget_pdf": frozenset({"haushaltsrecht", "malenter"}),
    "kslplus": frozenset({"malenter"}),
    "election_files": frozenset(),
    "event_feeds": frozenset(),
    "haushalt": frozenset({"malenter", "haushaltsrecht"}),
    "beteiligungen": frozenset({"malenter", "haushaltsrecht"}),
    "bevoelkerung": frozenset({"malenter"}),
    "finanzstatistik": frozenset({"malenter"}),
    "termine": frozenset({"malenter", "event_feeds"}),
    "wahlen": frozenset({"malenter", "election_files"}),
}

# Core handover modules that pure reader packages (budget_pdf, kslplus) may import
# from malenter. Readers must never import malenter.db, malenter.config,
# malenter.load, malenter.sandbox, or any other platform module.
ALLOWED_READER_CORE_MODULES: frozenset[str] = frozenset(
    {
        "malenter.reading",
        "malenter.statement_checks",
        "malenter.holdings_reading",
        "malenter.schedule_reading",
    }
)

# Temporary cross-package imports left on purpose, keyed by
# (repo-relative path, target package) -> reason. Shrink-only: empty since
# hh-core-handover; stale entries fail the gate.
ALLOWED_PACKAGE_IMPORT_EXCEPTIONS: dict[tuple[str, str], str] = {}

# Exact reader symbols allowed under each ALLOWED_PACKAGE_IMPORT_EXCEPTIONS
# entry, keyed by (repo-relative path, target package) -> frozenset of
# "module.symbol" names. Shrink-only: empty since hh-core-handover.
ALLOWED_PACKAGE_IMPORT_EXCEPTION_SYMBOLS: dict[tuple[str, str], frozenset[str]] = {}

# Pure types, errors, and state lookup that packages outside haushaltsrecht may
# import from the top-level haushaltsrecht package. State-specific constants
# (SCHLESWIG_HOLSTEIN, STATE_PROFILES) and internal law submodules (state_forms,
# forms, account_chart, profiles) stay behind StateProfile.
ALLOWED_HAUSHALTSRECHT_PUBLIC_IMPORTS: frozenset[str] = frozenset(
    {
        "AccountChartInfo",
        "FormRowSpec",
        "FormattedAccountLabel",
        "HoldingsOverviewForm",
        "InvalidFrameworkCodeError",
        "RowBlock",
        "Rule",
        "ScheduleColumnSpec",
        "ScheduleRowSpec",
        "ScheduleSumRule",
        "StateProfile",
        "StatutoryScheduleForm",
        "TaxOverviewLineSpec",
        "UnknownStateError",
        "get_state_profile",
    }
)

# Relocated state-law files/directories that moved into packages/haushaltsrecht
# and must not reappear as second copies or re-exports.
_RELOCATED_STATE_LAW_PATHS: tuple[str, ...] = (
    "packages/budget_pdf/src/budget_pdf/state_forms.py",
    "packages/budget_pdf/src/budget_pdf/account_chart.py",
    "packages/budget_pdf/src/budget_pdf/forms.py",
    "packages/haushalt/src/haushalt/frameworks",
)

# Relocated core handover modules that moved into packages/malenter and must
# not reappear in reader packages as second copies or re-exports.
_RELOCATED_HANDOVER_PATHS: tuple[str, ...] = ("packages/budget_pdf/src/budget_pdf/checks.py",)

# Core handover models and check functions owned by malenter.reading and
# malenter.statement_checks. Reader packages must import them from malenter,
# never define second copies.
CORE_HANDOVER_SYMBOLS: frozenset[str] = frozenset(
    {
        "Column",
        "Finding",
        "Item",
        "Reading",
        "Row",
        "ScheduleCheck",
        "ScheduleReading",
        "ScheduleRow",
        "ScheduleTable",
        "ScheduleUnreadable",
        "SubRow",
        "Table",
        "TaxOverviewColumn",
        "TaxOverviewLine",
        "TaxOverviewReading",
        "TaxOverviewTable",
        "Unit",
        "Verdict",
        "check",
        "check_tax_overview",
    }
)


def _collect_dynamic_import_aliases(tree: ast.AST) -> tuple[set[str], set[str], set[str]]:
    """Return ``(direct_fns, sys_aliases, sys_modules_aliases)`` for ``tree``."""
    direct_fns: set[str] = {"__import__", "import_module", "find_spec", "resolve_name"}
    sys_aliases: set[str] = {"sys"}
    sys_modules_aliases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "sys":
                    sys_aliases.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module in {"importlib", "importlib.util"}:
                for alias in node.names:
                    if alias.name in {"import_module", "find_spec", "__import__"}:
                        direct_fns.add(alias.asname or alias.name)
            elif node.module == "builtins":
                for alias in node.names:
                    if alias.name == "__import__":
                        direct_fns.add(alias.asname or alias.name)
            elif node.module == "pkgutil":
                for alias in node.names:
                    if alias.name == "resolve_name":
                        direct_fns.add(alias.asname or alias.name)
            elif node.module == "sys":
                for alias in node.names:
                    if alias.name == "modules":
                        sys_modules_aliases.add(alias.asname or alias.name)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            rhs = node.value
            is_dyn_fn = (isinstance(rhs, ast.Name) and rhs.id in direct_fns) or (
                isinstance(rhs, ast.Attribute)
                and rhs.attr in {"import_module", "find_spec", "__import__", "resolve_name"}
            )
            if is_dyn_fn:
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        direct_fns.add(tgt.id)
            elif (
                isinstance(rhs, ast.Attribute)
                and rhs.attr == "modules"
                and isinstance(rhs.value, ast.Name)
                and rhs.value.id in sys_aliases
            ):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        sys_modules_aliases.add(tgt.id)
    return direct_fns, sys_aliases, sys_modules_aliases


def _is_sys_modules_expr(
    node: ast.AST, *, sys_aliases: set[str], sys_modules_aliases: set[str]
) -> bool:
    if isinstance(node, ast.Name) and node.id in sys_modules_aliases:
        return True
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "modules"
        and isinstance(node.value, ast.Name)
        and node.value.id in sys_aliases
    )


def _dynamic_import_target(
    node: ast.Call,
    *,
    direct_fns: set[str],
    sys_aliases: set[str],
    sys_modules_aliases: set[str],
) -> str | None:
    """Return the static module name string of a dynamic import call, if any."""
    func = node.func
    is_dynamic = (isinstance(func, ast.Name) and func.id in direct_fns) or (
        isinstance(func, ast.Attribute)
        and func.attr in {"import_module", "find_spec", "__import__", "resolve_name"}
    )
    if is_dynamic:
        raw: str | None = None
        if (
            node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            raw = node.args[0].value
        else:
            for kw in node.keywords:
                if (
                    kw.arg == "name"
                    and isinstance(kw.value, ast.Constant)
                    and isinstance(kw.value.value, str)
                ):
                    raw = kw.value.value
                    break
        return raw.split(":", 1)[0] if raw else None
    if (
        isinstance(func, ast.Attribute)
        and func.attr in {"get", "pop", "setdefault"}
        and _is_sys_modules_expr(
            func.value, sys_aliases=sys_aliases, sys_modules_aliases=sys_modules_aliases
        )
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    ):
        return node.args[0].value
    return None


_DYNAMIC_IMPORT_QUICK_TOKENS: tuple[str, ...] = (
    "import_module",
    "find_spec",
    "__import__",
    "resolve_name",
    "modules",
)


def _iter_imported_entries(
    tree: ast.AST,
    *,
    source: str | None = None,
) -> list[tuple[int, str, str, str | None]]:
    """Collect ``(lineno, top_pkg, full_module, imported_name_or_none)`` across the AST."""
    has_dynamic = source is None or any(tok in source for tok in _DYNAMIC_IMPORT_QUICK_TOKENS)
    found: list[tuple[int, str, str, str | None]] = []
    if not has_dynamic:
        # Fast single-pass static import walk: avoids visiting expression nodes
        # on files that cannot contain dynamic imports or sys.modules lookups.
        stack: list[ast.AST] = [tree]
        while stack:
            node = stack.pop()
            if isinstance(node, ast.Import):
                for alias in node.names:
                    found.append((node.lineno, alias.name.split(".", 1)[0], alias.name, None))
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    top = node.module.split(".", 1)[0]
                    for alias in node.names:
                        found.append((node.lineno, top, node.module, alias.name))
            else:
                for attr in ("body", "orelse", "finalbody", "handlers", "cases"):
                    children = getattr(node, attr, None)
                    if isinstance(children, list):
                        stack.extend(children)
        return found

    direct_fns, sys_aliases, sys_modules_aliases = _collect_dynamic_import_aliases(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((node.lineno, alias.name.split(".", 1)[0], alias.name, None))
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                top = node.module.split(".", 1)[0]
                for alias in node.names:
                    found.append((node.lineno, top, node.module, alias.name))
        elif isinstance(node, ast.Call):
            target = _dynamic_import_target(
                node,
                direct_fns=direct_fns,
                sys_aliases=sys_aliases,
                sys_modules_aliases=sys_modules_aliases,
            )
            if target:
                found.append((node.lineno, target.split(".", 1)[0], target, None))
        elif (
            isinstance(node, ast.Subscript)
            and _is_sys_modules_expr(
                node.value, sys_aliases=sys_aliases, sys_modules_aliases=sys_modules_aliases
            )
            and isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, str)
        ):
            target = node.slice.value
            found.append((node.lineno, target.split(".", 1)[0], target, None))
    return found


def _module_name_from_src_path(rel_path: str, pkg: str) -> str | None:
    prefix = f"packages/{pkg}/src/"
    if not rel_path.startswith(prefix) or not rel_path.endswith(".py"):
        return None
    mod = rel_path[len(prefix) : -3].replace("/", ".")
    if mod.endswith(".__init__"):
        mod = mod[: -len(".__init__")]
    return mod


def _collect_excepted_module_aliases(
    tree: ast.AST,
    *,
    own_mod: str | None,
    is_pkg_init: bool,
    excepted_mods: Mapping[str, Mapping[str, str]],
) -> tuple[dict[str, str], list[tuple[int, str, str]]]:
    """Return ``(alias_to_module, relative_symbol_imports)`` for excepted modules in ``tree``.

    Follows ``import pkg.mod [as alias]``, ``from pkg import mod [as alias]``,
    relative ``from . import mod [as alias]``, simple alias assignments
    (``m = alias``), and relative ``from .mod import sym`` / ``from .mod import *``.
    """
    mod_aliases: dict[str, str] = {}
    rel_symbol_imports: list[tuple[int, str, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in excepted_mods:
                    mod_aliases[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.ImportFrom):
            resolved = _resolve_import_from_module(node, own_mod=own_mod, is_pkg_init=is_pkg_init)
            if not resolved:
                continue
            for alias in node.names:
                if alias.name == "*":
                    if resolved in excepted_mods:
                        rel_symbol_imports.append((node.lineno, resolved, "*"))
                    continue
                candidate = f"{resolved}.{alias.name}"
                if candidate in excepted_mods:
                    mod_aliases[alias.asname or alias.name] = candidate
                elif node.level > 0 and resolved in excepted_mods:
                    rel_symbol_imports.append((node.lineno, resolved, alias.name))
    # Propagate simple variable aliases (e.g. ``m = hl``) until fixed point.
    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                rhs_chain = _attr_chain(node.value)
                if rhs_chain is None or rhs_chain not in mod_aliases:
                    continue
                target_mod = mod_aliases[rhs_chain]
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id not in mod_aliases:
                        mod_aliases[tgt.id] = target_mod
                        changed = True
    return mod_aliases, rel_symbol_imports


def find_package_import_violations(
    root: Path = PROJECT_ROOT,
    *,
    allowed_imports: Mapping[str, frozenset[str]] = ALLOWED_PACKAGE_IMPORTS,
    allowed_exceptions: Mapping[tuple[str, str], str] = ALLOWED_PACKAGE_IMPORT_EXCEPTIONS,
    allowed_exception_symbols: Mapping[
        tuple[str, str], frozenset[str]
    ] = ALLOWED_PACKAGE_IMPORT_EXCEPTION_SYMBOLS,
) -> list[str]:
    """Return every package-import boundary violation found under ``root``.

    Checks:
    1. Every package under ``packages/`` is declared in ``allowed_imports`` and
       no stale or unknown package appears in the table.
    2. Relocated state-law and core handover modules/directories do not reappear
       at their old locations in ``budget_pdf`` or ``haushalt``, and reader
       packages do not redefine core handover symbols from ``malenter.reading``
       or ``malenter.statement_checks``.
    3. Every Python file under ``packages/<pkg>/src/`` imports only workspace
       packages listed for ``<pkg>`` in ``allowed_imports`` (including imports
       inside functions, methods, classes, ``TYPE_CHECKING`` blocks, and static
       or aliased ``importlib.import_module`` / ``find_spec`` / ``__import__``
       calls), unless explicitly justified in ``allowed_exceptions`` (and, when
       pinned in ``allowed_exception_symbols``, importing only the declared
       symbols). Transitive access via an excepted module's imports or module
       aliases (``import pkg.mod as m; m.Sym``, ``getattr(m, "Sym")``) is also
       refused.
    4. Packages outside ``haushaltsrecht`` may import only pure types, errors,
       and ``get_state_profile`` from top-level ``haushaltsrecht`` — never
       state-specific globals (``SCHLESWIG_HOLSTEIN``), wildcard imports, or
       internal law submodules (``haushaltsrecht.state_forms``, ``.forms``,
       ``.account_chart``, ``.profiles``).
    5. Pure reader packages (``budget_pdf``, ``kslplus``) may import only
       ``malenter.reading`` and ``malenter.statement_checks`` from
       ``malenter`` — never ``malenter.db``, ``malenter.config``,
       ``malenter.sandbox``, or bare/wildcard ``malenter``.
    6. Every entry in ``allowed_exceptions`` has a non-empty reason and still
       matches a real import, so the exception list may only shrink.
    """
    violations: list[str] = []

    for key, reason in allowed_exceptions.items():
        if not reason.strip():
            violations.append(f"ALLOWED_PACKAGE_IMPORT_EXCEPTIONS[{key!r}] has an empty reason")

    for rel_path in _RELOCATED_STATE_LAW_PATHS:
        if (root / rel_path).exists():
            violations.append(
                f"{rel_path}: relocated state-law module/directory must live only in "
                "packages/haushaltsrecht (no second copy or re-export)"
            )

    for rel_path in _RELOCATED_HANDOVER_PATHS:
        if (root / rel_path).exists():
            violations.append(
                f"{rel_path}: relocated core handover module must live only in "
                "packages/malenter (no second copy or re-export)"
            )

    packages_dir = root / "packages"
    discovered: set[str] = set()
    if packages_dir.is_dir():
        for pkg_dir in sorted(packages_dir.iterdir()):
            if (
                not pkg_dir.is_dir()
                or pkg_dir.name.startswith(".")
                or pkg_dir.name == "__pycache__"
            ):
                continue
            if (pkg_dir / "src").is_dir() or (pkg_dir / "pyproject.toml").is_file():
                discovered.add(pkg_dir.name)

    for pkg in sorted(discovered - set(allowed_imports)):
        violations.append(
            f"packages/{pkg}: package is not declared in ALLOWED_PACKAGE_IMPORTS "
            "(update scripts/project_checks.py and ARCHITECTURE.md)"
        )
    for pkg in sorted(set(allowed_imports) - discovered):
        violations.append(
            f"ALLOWED_PACKAGE_IMPORTS[{pkg!r}]: package does not exist under packages/"
        )

    all_known_packages = discovered | set(allowed_imports)
    for pkg, targets in sorted(allowed_imports.items()):
        for target in sorted(targets):
            if target == pkg:
                violations.append(f"ALLOWED_PACKAGE_IMPORTS[{pkg!r}]: package must not list itself")
            elif target not in discovered:
                violations.append(
                    f"ALLOWED_PACKAGE_IMPORTS[{pkg!r}]: unknown target package {target!r}"
                )

    matched_exceptions: set[tuple[str, str]] = set()
    matched_exception_symbols: dict[tuple[str, str], set[str]] = {}
    excepted_reexported_names: dict[tuple[str, str], dict[str, str]] = {}
    for (exc_rel_path, exc_target), pinned_symbols in allowed_exception_symbols.items():
        parts = exc_rel_path.split("/")
        if len(parts) >= 4 and parts[0] == "packages" and parts[2] == "src":
            exc_pkg = parts[1]
            exc_mod = _module_name_from_src_path(exc_rel_path, exc_pkg)
            if exc_mod:
                bucket = excepted_reexported_names.setdefault((exc_pkg, exc_mod), {})
                for qual in pinned_symbols:
                    bucket[qual.rsplit(".", 1)[-1]] = exc_target
    # Also inspect actual imports of every excepted file so transitive access
    # (``import pkg.mod as m; m.Sym``) is caught even without a separate symbol pin.
    for exc_rel_path, exc_target in allowed_exceptions:
        parts = exc_rel_path.split("/")
        if len(parts) < 4 or parts[0] != "packages" or parts[2] != "src":
            continue
        exc_pkg = parts[1]
        exc_mod = _module_name_from_src_path(exc_rel_path, exc_pkg)
        exc_file = root / exc_rel_path
        if not exc_mod or not exc_file.is_file():
            continue
        exc_tree = ast.parse(exc_file.read_text(encoding="utf-8"), filename=exc_rel_path)
        bucket = excepted_reexported_names.setdefault((exc_pkg, exc_mod), {})
        for node in ast.walk(exc_tree):
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                if node.module.split(".", 1)[0] == exc_target:
                    for alias in node.names:
                        if alias.name != "*":
                            bucket[alias.asname or alias.name] = exc_target
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".", 1)[0] == exc_target:
                        bound = alias.asname or alias.name.split(".", 1)[0]
                        bucket[bound] = exc_target

    for pkg in sorted(discovered):
        src_dir = packages_dir / pkg / "src"
        if not src_dir.is_dir():
            continue
        allowed = allowed_imports.get(pkg, frozenset())
        allowed_desc = ", ".join(sorted(allowed)) if allowed else "none"
        pkg_excepted_mods: dict[str, dict[str, str]] = {
            exc_mod: names
            for (exc_pkg, exc_mod), names in excepted_reexported_names.items()
            if exc_pkg == pkg
        }
        for py_file in sorted(src_dir.rglob("*.py")):
            if "__pycache__" in py_file.parts:
                continue
            rel_path = py_file.relative_to(root).as_posix()
            source_text = py_file.read_text(encoding="utf-8")
            tree = ast.parse(source_text, filename=rel_path)
            if pkg in _HANDOVER_READER_PACKAGES:
                for top_node in tree.body:
                    if (
                        isinstance(top_node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                        and top_node.name in CORE_HANDOVER_SYMBOLS
                    ):
                        violations.append(
                            f"{rel_path}:{top_node.lineno}: defines {top_node.name!r}, "
                            "which belongs in malenter.reading or malenter.statement_checks"
                        )
            for lineno, target, full_module, symbol in _iter_imported_entries(
                tree, source=source_text
            ):
                if target == pkg and symbol is not None:
                    reexports = excepted_reexported_names.get((pkg, full_module))
                    if reexports and (symbol == "*" or symbol in reexports):
                        origin_pkgs = (
                            sorted(set(reexports.values()))
                            if symbol == "*"
                            else [reexports[symbol]]
                        )
                        for origin_pkg in origin_pkgs:
                            if (
                                origin_pkg not in allowed
                                and (rel_path, origin_pkg) not in allowed_exceptions
                            ):
                                violations.append(
                                    f"{rel_path}:{lineno}: forbidden transitive import of "
                                    f"{symbol!r} (from {origin_pkg!r}) via excepted module "
                                    f"{full_module!r}"
                                )
                    continue
                if target not in all_known_packages or target == pkg:
                    continue
                if target in allowed:
                    if target == "haushaltsrecht":
                        if full_module != "haushaltsrecht":
                            violations.append(
                                f"{rel_path}:{lineno}: direct import from {full_module!r} "
                                "bypasses StateProfile; read state rules through a handed StateProfile"
                            )
                        elif symbol is None or symbol == "*":
                            violations.append(
                                f"{rel_path}:{lineno}: bare or wildcard import of 'haushaltsrecht' "
                                "bypasses StateProfile; import StateProfile or get_state_profile explicitly"
                            )
                        elif symbol not in ALLOWED_HAUSHALTSRECHT_PUBLIC_IMPORTS:
                            violations.append(
                                f"{rel_path}:{lineno}: importing {symbol!r} from 'haushaltsrecht' "
                                "bypasses StateProfile; read state rules through a handed StateProfile"
                            )
                    elif pkg in _HANDOVER_READER_PACKAGES and target == "malenter":
                        allowed_direct = (
                            full_module in ALLOWED_READER_CORE_MODULES and symbol != "*"
                        )
                        allowed_submod = (
                            full_module == "malenter"
                            and symbol is not None
                            and f"malenter.{symbol}" in ALLOWED_READER_CORE_MODULES
                        )
                        if not (allowed_direct or allowed_submod):
                            desc = f"{full_module}.{symbol}" if symbol else full_module
                            allowed_mods = ", ".join(sorted(ALLOWED_READER_CORE_MODULES))
                            violations.append(
                                f"{rel_path}:{lineno}: reader {pkg!r} may import only "
                                f"{allowed_mods} from 'malenter', not {desc!r}"
                            )
                    continue
                exc_key = (rel_path, target)
                if exc_key in allowed_exceptions:
                    pinned_symbols = allowed_exception_symbols.get(exc_key)
                    if pinned_symbols is not None:
                        qualified = f"{full_module}.{symbol}" if symbol else None
                        if (
                            symbol is None
                            or symbol == "*"
                            or qualified is None
                            or qualified not in pinned_symbols
                        ):
                            desc = qualified or full_module
                            violations.append(
                                f"{rel_path}:{lineno}: unpinned import {desc!r} from {target!r} "
                                "under handover exception (only declared reader symbols are allowed)"
                            )
                            continue
                        matched_exception_symbols.setdefault(exc_key, set()).add(qualified)
                    matched_exceptions.add(exc_key)
                else:
                    violations.append(
                        f"{rel_path}:{lineno}: forbidden import of workspace package {target!r} "
                        f"from {pkg!r} (allowed: {allowed_desc})"
                    )

            # L4: follow attribute access and relative imports through excepted module aliases.
            if pkg_excepted_mods:
                own_mod = _module_name_from_src_path(rel_path, pkg)
                is_pkg_init = py_file.name == "__init__.py" and own_mod == pkg
                mod_aliases, rel_symbol_imports = _collect_excepted_module_aliases(
                    tree,
                    own_mod=own_mod,
                    is_pkg_init=is_pkg_init,
                    excepted_mods=pkg_excepted_mods,
                )
                for lineno, target_mod, sym in rel_symbol_imports:
                    reexports = pkg_excepted_mods[target_mod]
                    if sym == "*" or sym in reexports:
                        origin_pkgs = (
                            sorted(set(reexports.values())) if sym == "*" else [reexports[sym]]
                        )
                        for origin_pkg in origin_pkgs:
                            if (
                                origin_pkg not in allowed
                                and (rel_path, origin_pkg) not in allowed_exceptions
                            ):
                                violations.append(
                                    f"{rel_path}:{lineno}: forbidden transitive import of {sym!r} "
                                    f"(from {origin_pkg!r}) via excepted module {target_mod!r}"
                                )
                if mod_aliases:
                    for node in ast.walk(tree):
                        if isinstance(node, ast.Attribute):
                            base_chain = _attr_chain(node.value)
                            if base_chain is None or base_chain not in mod_aliases:
                                continue
                            target_mod = mod_aliases[base_chain]
                            reexports = pkg_excepted_mods[target_mod]
                            if node.attr in reexports:
                                origin_pkg = reexports[node.attr]
                                if (
                                    origin_pkg not in allowed
                                    and (rel_path, origin_pkg) not in allowed_exceptions
                                ):
                                    violations.append(
                                        f"{rel_path}:{node.lineno}: forbidden transitive attribute "
                                        f"access {base_chain}.{node.attr} (from {origin_pkg!r}) "
                                        f"via excepted module {target_mod!r}"
                                    )
                        elif (
                            isinstance(node, ast.Call)
                            and isinstance(node.func, ast.Name)
                            and node.func.id == "getattr"
                            and len(node.args) >= 2
                            and isinstance(node.args[1], ast.Constant)
                            and isinstance(node.args[1].value, str)
                        ):
                            base_chain = _attr_chain(node.args[0])
                            attr_name = node.args[1].value
                            if base_chain is None or base_chain not in mod_aliases:
                                continue
                            target_mod = mod_aliases[base_chain]
                            reexports = pkg_excepted_mods[target_mod]
                            if attr_name in reexports:
                                origin_pkg = reexports[attr_name]
                                if (
                                    origin_pkg not in allowed
                                    and (rel_path, origin_pkg) not in allowed_exceptions
                                ):
                                    violations.append(
                                        f"{rel_path}:{node.lineno}: forbidden transitive getattr "
                                        f"access {base_chain}.{attr_name} (from {origin_pkg!r}) "
                                        f"via excepted module {target_mod!r}"
                                    )

    for stale_key in sorted(set(allowed_exceptions) - matched_exceptions):
        violations.append(
            f"stale ALLOWED_PACKAGE_IMPORT_EXCEPTIONS entry {stale_key[0]} "
            f"({stale_key[1]!r}) — remove it so the list only shrinks"
        )
    for exc_key, pinned_symbols in sorted(allowed_exception_symbols.items()):
        if exc_key not in allowed_exceptions:
            continue
        seen = matched_exception_symbols.get(exc_key, set())
        for stale_symbol in sorted(pinned_symbols - seen):
            violations.append(
                f"stale ALLOWED_PACKAGE_IMPORT_EXCEPTION_SYMBOLS entry {stale_symbol!r} "
                f"for {exc_key[0]} ({exc_key[1]!r}) — remove it so the list only shrinks"
            )

    return violations


def check_package_imports() -> None:
    """Gate stage enforcing allowed workspace package-to-package imports."""
    violations = find_package_import_violations(PROJECT_ROOT)
    if violations:
        print("forbidden or undeclared workspace package imports found:")
        for violation in violations:
            print(f"  {violation}")
        sys.exit(1)


# Downloaded-file format parsers that may only be imported by declared reader
# modules (plus stdlib zipfile inside malenter.intake for the structural check).
DOWNLOADED_FILE_PARSER_PACKAGES: frozenset[str] = frozenset(
    {
        "pdfminer",
        "openpyxl",
        "xlrd",
        "pypdf",
        "pypdf2",
        "fitz",
        "pymupdf",
        "pypdfium2",
        "pdfplumber",
        "xlwings",
        "calamine",
        "python_calamine",
        "fastexcel",
        "odf",
        "zipfile",
    }
)

# Declared reader modules allowed to import downloaded-file parsers.
SAFE_INTAKE_READER_MODULES: frozenset[str] = frozenset(
    {
        "packages/budget_pdf/src/budget_pdf/text.py",
        "packages/budget_pdf/src/budget_pdf/outlines.py",
        "packages/bevoelkerung/src/bevoelkerung/reader.py",
        "packages/finanzstatistik/src/finanzstatistik/debt_reader.py",
        "packages/finanzstatistik/src/finanzstatistik/debt_pdf_reader.py",
        "packages/finanzstatistik/src/finanzstatistik/realsteuer_reader.py",
        "packages/finanzstatistik/src/finanzstatistik/bylaw_reader.py",
        "packages/finanzstatistik/src/finanzstatistik/wegweiser_reader.py",
        "packages/election_files/src/election_files/excel_io.py",
        "packages/election_files/src/election_files/federal.py",
        "packages/election_files/src/election_files/federal_kerg.py",
        "packages/election_files/src/election_files/federal_totals.py",
        "packages/election_files/src/election_files/html_grid.py",
        "packages/election_files/src/election_files/html_table.py",
        "packages/election_files/src/election_files/pcwahl.py",
        "packages/election_files/src/election_files/pcwahl_extract.py",
        "packages/election_files/src/election_files/pdf_extract.py",
        "packages/election_files/src/election_files/pdf_table.py",
        "packages/election_files/src/election_files/zip_io.py",
    }
)

# Parser imports allowed in the intake checker (which runs inside the bwrap
# sandbox worker, never in the parent process), keyed by (rel_path, pkg) -> reason.
SAFE_INTAKE_CHECKER_IMPORTS: dict[tuple[str, str], str] = {
    (
        "packages/malenter/src/malenter/intake.py",
        "zipfile",
    ): "Inspects ZIP/XLSX structure and bomb ratios inside the bwrap worker",
    (
        "packages/malenter/src/malenter/intake.py",
        "pdfminer",
    ): "Walks every PDF xref/object inside the bwrap worker using the reader's own library so intake and reader agree",
}

# The sandbox helper and its worker (invoked inside bwrap).
SAFE_INTAKE_SANDBOX_HELPER_FILES: frozenset[str] = frozenset(
    {
        "packages/malenter/src/malenter/sandbox.py",
        "packages/malenter/src/malenter/_sandbox_worker.py",
    }
)


def _load_election_files_registry_readers() -> dict[str, frozenset[str]]:
    """Collect every reader, totals and companion function from ``election_files.registry``."""
    ef_src = str(PROJECT_ROOT / "packages" / "election_files" / "src")
    if ef_src not in sys.path:
        sys.path.insert(0, ef_src)
    from election_files.registry import reader_functions_by_module

    return reader_functions_by_module()


def _merge_reader_function_tables(
    *tables: Mapping[str, frozenset[str]],
) -> dict[str, frozenset[str]]:
    merged: dict[str, set[str]] = {}
    for table in tables:
        for mod, fns in table.items():
            merged.setdefault(mod, set()).update(fns)
    return {mod: frozenset(fns) for mod, fns in sorted(merged.items())}


# Non-registry reader functions (other packages plus low-level election_files helpers
# that open or parse incoming files directly).
_STATIC_SAFE_INTAKE_READER_FUNCTIONS: dict[str, frozenset[str]] = {
    "budget_pdf.text": frozenset({"read_pages"}),
    "budget_pdf.plans": frozenset({"read_document"}),
    "budget_pdf.holdings": frozenset({"read_holdings_overviews"}),
    "budget_pdf.schedules": frozenset({"read_schedules"}),
    "budget_pdf.__main__": frozenset({"inspect_document"}),
    "kslplus.statements": frozenset({"read_statement"}),
    "bevoelkerung.reader": frozenset({"read_workbook", "read_timeline_csv"}),
    "finanzstatistik.debt_reader": frozenset({"read_debt_workbook"}),
    "finanzstatistik.debt_pdf_reader": frozenset({"read_debt_pdf"}),
    "finanzstatistik.realsteuer_reader": frozenset(
        {"read_real_tax_workbook", "read_real_tax_transcription"}
    ),
    "finanzstatistik.bylaw_reader": frozenset({"read_bylaw_pdf", "read_bylaw_transcription"}),
    "finanzstatistik.wegweiser_reader": frozenset({"read_wegweiser_csv"}),
    "election_files.dispatch": frozenset({"read_election_file"}),
    "election_files.excel_io": frozenset({"read_workbook_sheets", "verify_spreadsheet_magic"}),
    "election_files.html_grid": frozenset({"extract_html_grid"}),
    "election_files.pcwahl_extract": frozenset({"PcWahlHtmlExtractor"}),
    "election_files.pcwahl_tokenizer": frozenset({"tokenize_js", "parse_pcwahl_assignments"}),
    "election_files.pdf_extract": frozenset({"extract_pdf_geometry"}),
    "election_files.state_totals": frozenset({"total_state_workbook", "total_wahlen_sh_csv"}),
    "election_files.xls_formulas": frozenset({"inspect_xls_formulas", "inspect_xls_metadata"}),
}

# Reader functions that open a downloaded file from disk and must only be
# called inside malenter's sandbox helper (keyed by defining module).
# Format readers, area-totals readers and companion readers of ``election_files``
# are populated dynamically from ``election_files.registry``.
SAFE_INTAKE_READER_FUNCTIONS: dict[str, frozenset[str]] = _merge_reader_function_tables(
    _STATIC_SAFE_INTAKE_READER_FUNCTIONS,
    _load_election_files_registry_readers(),
)

# Shrink-only exceptions for modules that still import a downloaded-file parser
# or call a reader outside malenter.sandbox, keyed by (repo-relative path, rule
# target) -> reason. Stale entries fail the gate so this list may only shrink.
ALLOWED_SAFE_INTAKE_EXCEPTIONS: dict[tuple[str, str], str] = {
    (
        "packages/budget_pdf/src/budget_pdf/__main__.py",
        "budget_pdf.text.read_pages",
    ): "Standalone reader-package developer CLI (budget_pdf imports only malenter.reading and malenter.statement_checks, never malenter.sandbox); user-facing 'just budget-pdf' runs sandboxed via 'python -m haushalt read'",
}

_SUBPROCESS_CALL_NAMES = frozenset(
    {"run", "Popen", "check_output", "check_call", "call", "system", "popen"}
)


def _is_subprocess_exec_call(node: ast.Call) -> bool:
    """Return whether ``node`` invokes a subprocess/os command-execution API."""
    func = node.func
    if isinstance(func, ast.Attribute):
        return (
            func.attr in _SUBPROCESS_CALL_NAMES
            or func.attr.startswith("exec")
            or func.attr.startswith("spawn")
        )
    if isinstance(func, ast.Name):
        return func.id in _SUBPROCESS_CALL_NAMES
    return False


def _node_mentions_pdftotext(node: ast.AST) -> bool:
    """Return whether any string literal inside ``node`` names ``pdftotext``."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            text = sub.value.strip()
            if text == "pdftotext" or text.startswith("pdftotext ") or text.endswith("/pdftotext"):
                return True
    return False


def _attr_chain(node: ast.AST) -> str | None:
    """Return dotted attribute chain ``a.b.c`` for Name/Attribute trees, else ``None``."""
    parts: list[str] = []
    cur: ast.AST = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        return ".".join(reversed(parts))
    return None


def _resolve_import_from_module(
    node: ast.ImportFrom, *, own_mod: str | None, is_pkg_init: bool
) -> str | None:
    if node.level == 0:
        return node.module
    if not own_mod:
        return None
    pkg_parts = own_mod.split(".") if is_pkg_init else own_mod.split(".")[:-1]
    ascend = node.level - 1
    if ascend > len(pkg_parts):
        return None
    base = pkg_parts[: len(pkg_parts) - ascend]
    if node.module:
        return ".".join([*base, *node.module.split(".")])
    return ".".join(base)


def _collect_reader_bindings(
    import_nodes: list[ast.Import | ast.ImportFrom],
    *,
    reader_functions: Mapping[str, frozenset[str]],
    own_mod: str | None = None,
    is_pkg_init: bool = False,
) -> tuple[dict[str, str], dict[str, set[str]], list[tuple[int, str]]]:
    """Return ``(direct_fn_aliases, module_aliases_to_fn_names, wildcard_reader_imports)``."""
    by_pkg: dict[str, set[str]] = collections.defaultdict(set)
    for mod, fns in reader_functions.items():
        by_pkg[mod.split(".", 1)[0]].update(fns)

    fn_aliases: dict[str, str] = {}
    mod_aliases: dict[str, set[str]] = {}
    star_imports: list[tuple[int, str]] = []
    for node in import_nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name
                if alias.name in reader_functions:
                    mod_aliases[bound] = set(reader_functions[alias.name])
                elif alias.name in by_pkg:
                    mod_aliases[bound] = set(by_pkg[alias.name])
        elif isinstance(node, ast.ImportFrom):
            mod = _resolve_import_from_module(node, own_mod=own_mod, is_pkg_init=is_pkg_init)
            if not mod:
                continue
            for alias in node.names:
                if alias.name == "*":
                    if mod in reader_functions or mod in by_pkg:
                        star_imports.append((node.lineno, mod))
                    continue
                bound = alias.asname or alias.name
                if (mod in reader_functions and alias.name in reader_functions[mod]) or (
                    mod in by_pkg and alias.name in by_pkg[mod]
                ):
                    fn_aliases[bound] = f"{mod}.{alias.name}"
                else:
                    submod = f"{mod}.{alias.name}"
                    if submod in reader_functions:
                        mod_aliases[bound] = set(reader_functions[submod])
    return fn_aliases, mod_aliases, star_imports


def _collect_polars_excel_bindings(
    import_nodes: list[ast.Import | ast.ImportFrom],
) -> tuple[set[str], set[str]]:
    """Return ``(polars_module_aliases, read_excel_fn_aliases)`` from a module's imports."""
    mod_aliases: set[str] = set()
    fn_aliases: set[str] = set()
    for node in import_nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "polars" or alias.name.startswith("polars."):
                    mod_aliases.add(alias.asname or alias.name)
        elif (
            isinstance(node, ast.ImportFrom)
            and node.level == 0
            and node.module
            and (node.module == "polars" or node.module.startswith("polars."))
        ):
            for alias in node.names:
                if alias.name == "read_excel":
                    fn_aliases.add(alias.asname or alias.name)
                elif alias.name == "io" and node.module == "polars":
                    mod_aliases.add(alias.asname or alias.name)
    return mod_aliases, fn_aliases


def find_safe_intake_violations(
    root: Path = PROJECT_ROOT,
    *,
    parser_packages: frozenset[str] = DOWNLOADED_FILE_PARSER_PACKAGES,
    reader_modules: frozenset[str] = SAFE_INTAKE_READER_MODULES,
    checker_imports: Mapping[tuple[str, str], str] = SAFE_INTAKE_CHECKER_IMPORTS,
    sandbox_helper_files: frozenset[str] = SAFE_INTAKE_SANDBOX_HELPER_FILES,
    reader_functions: Mapping[str, frozenset[str]] = SAFE_INTAKE_READER_FUNCTIONS,
    allowed_exceptions: Mapping[tuple[str, str], str] = ALLOWED_SAFE_INTAKE_EXCEPTIONS,
) -> list[str]:
    """Return every safe-intake boundary violation found under ``root``.

    Checks:
    1. Downloaded-file parsers (``pdfminer``, ``openpyxl``, ``zipfile``, etc.)
       are imported only by declared reader modules (plus ``zipfile`` and
       ``pdfminer`` inside ``malenter/intake.py``, which runs inside the bwrap
       worker), unless justified in the shrink-only ``allowed_exceptions`` list.
    2. ``pdftotext`` is never invoked directly via ``subprocess``/``os`` outside
       the sandbox helper.
    3. No reader function is called directly outside its own reader package or
       the sandbox helper.
    4. Every entry in ``checker_imports`` and ``allowed_exceptions`` carries a
       non-empty reason and still matches a real import so the exception list
       may only shrink.
    """
    violations: list[str] = []
    for key, reason in checker_imports.items():
        if not reason.strip():
            violations.append(f"SAFE_INTAKE_CHECKER_IMPORTS[{key!r}] has an empty reason")
    for key, reason in allowed_exceptions.items():
        if not reason.strip():
            violations.append(f"ALLOWED_SAFE_INTAKE_EXCEPTIONS[{key!r}] has an empty reason")

    matched_exceptions: set[tuple[str, str]] = set()
    packages_dir = root / "packages"
    if not packages_dir.is_dir():
        return violations

    all_reader_fn_names: set[str] = {fn for fns in reader_functions.values() for fn in fns}
    quick_tokens: tuple[str, ...] = (
        *sorted(parser_packages),
        "pdftotext",
        *sorted(all_reader_fn_names),
        "read_excel",
        "import *",
        "importlib",
        "__import__",
        "resolve_name",
        "sys.modules",
    )

    for pkg_dir in sorted(packages_dir.iterdir()):
        if not pkg_dir.is_dir() or pkg_dir.name.startswith("."):
            continue
        src_dir = pkg_dir / "src"
        if not src_dir.is_dir():
            continue
        for py_file in sorted(src_dir.rglob("*.py")):
            if "__pycache__" in py_file.parts:
                continue
            rel_path = py_file.relative_to(root).as_posix()
            source = py_file.read_text(encoding="utf-8")
            if not any(tok in source for tok in quick_tokens):
                continue
            tree = ast.parse(source, filename=rel_path)

            import_nodes: list[ast.Import | ast.ImportFrom] = []
            call_nodes: list[ast.Call] = []
            name_nodes: list[ast.Name] = []
            attr_nodes: list[ast.Attribute] = []
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    import_nodes.append(node)
                elif isinstance(node, ast.Call):
                    call_nodes.append(node)
                elif isinstance(node, ast.Name):
                    name_nodes.append(node)
                elif isinstance(node, ast.Attribute):
                    attr_nodes.append(node)

            # 1. Downloaded-file parser imports
            for lineno, top_pkg, _full_mod, _symbol in _iter_imported_entries(tree):
                if top_pkg not in parser_packages:
                    continue
                if rel_path in reader_modules:
                    continue
                exc_key = (rel_path, top_pkg)
                if exc_key in checker_imports:
                    continue
                if exc_key in allowed_exceptions:
                    matched_exceptions.add(exc_key)
                else:
                    violations.append(
                        f"{rel_path}:{lineno}: downloaded-file parser {top_pkg!r} may only be "
                        "imported by declared reader modules"
                    )

            # 2. Direct pdftotext subprocess execution outside sandbox helper
            # (covers both inline lists and variable-built command lists like the removed proof/text.py).
            if (
                rel_path not in sandbox_helper_files
                and "pdftotext" in source
                and _node_mentions_pdftotext(tree)
            ):
                for call_node in call_nodes:
                    if _is_subprocess_exec_call(call_node):
                        violations.append(
                            f"{rel_path}:{call_node.lineno}: direct invocation of 'pdftotext' "
                            "bypasses malenter.sandbox; use run_command_in_sandbox"
                        )

            # 3. Direct or indirect references to reader functions & polars.read_excel
            # outside reader modules & sandbox helper
            if rel_path in reader_modules or rel_path in sandbox_helper_files:
                continue

            polars_mod_aliases, polars_excel_fn_aliases = _collect_polars_excel_bindings(
                import_nodes
            )
            for name_node in name_nodes:
                if isinstance(name_node.ctx, ast.Load) and name_node.id in polars_excel_fn_aliases:
                    violations.append(
                        f"{rel_path}:{name_node.lineno}: 'polars.read_excel' may only be used "
                        "inside declared reader modules; route downloaded workbooks through "
                        "run_reader_in_sandbox"
                    )
            for attr_node in attr_nodes:
                base_chain = _attr_chain(attr_node.value)
                if (
                    attr_node.attr == "read_excel"
                    and base_chain is not None
                    and base_chain in polars_mod_aliases
                ):
                    violations.append(
                        f"{rel_path}:{attr_node.lineno}: 'polars.read_excel' may only be used "
                        "inside declared reader modules; route downloaded workbooks through "
                        "run_reader_in_sandbox"
                    )
            for call_node in call_nodes:
                if (
                    isinstance(call_node.func, ast.Name)
                    and call_node.func.id == "getattr"
                    and len(call_node.args) >= 2
                    and isinstance(call_node.args[1], ast.Constant)
                    and call_node.args[1].value == "read_excel"
                    and _attr_chain(call_node.args[0]) in polars_mod_aliases
                ):
                    violations.append(
                        f"{rel_path}:{call_node.lineno}: 'polars.read_excel' may only be used "
                        "inside declared reader modules; route downloaded workbooks through "
                        "run_reader_in_sandbox"
                    )

            own_mod = _module_name_from_src_path(rel_path, pkg_dir.name)
            own_pkg = pkg_dir.name
            is_pkg_init = py_file.name == "__init__.py" and own_mod == own_pkg
            fn_aliases, mod_aliases, star_imports = _collect_reader_bindings(
                import_nodes,
                reader_functions=reader_functions,
                own_mod=own_mod,
                is_pkg_init=is_pkg_init,
            )
            if not is_pkg_init:
                for lineno, star_mod in star_imports:
                    if (
                        own_mod is not None
                        and own_mod in reader_functions
                        and not own_mod.endswith(".__main__")
                        and star_mod.split(".", 1)[0] == own_pkg
                    ):
                        continue
                    violations.append(
                        f"{rel_path}:{lineno}: wildcard import from reader module {star_mod!r} "
                        "outside malenter.sandbox; route downloaded files through "
                        "run_reader_in_sandbox"
                    )
                for name_node in name_nodes:
                    if not isinstance(name_node.ctx, ast.Load):
                        continue
                    if name_node.id not in fn_aliases:
                        continue
                    qual = fn_aliases[name_node.id]
                    target_pkg = qual.split(".", 1)[0]
                    # A declared library reader module (such as budget_pdf.plans,
                    # not a __main__ CLI) may compose its own package's low-level reader.
                    if (
                        own_mod in reader_functions
                        and not own_mod.endswith(".__main__")
                        and target_pkg == own_pkg
                    ):
                        continue
                    if own_mod and qual.startswith(f"{own_mod}."):
                        continue
                    exc_key = (rel_path, qual)
                    if exc_key in allowed_exceptions:
                        matched_exceptions.add(exc_key)
                    else:
                        violations.append(
                            f"{rel_path}:{name_node.lineno}: direct reference to reader {qual!r} "
                            "outside malenter.sandbox; route downloaded files through "
                            "run_reader_in_sandbox"
                        )
                for attr_node in attr_nodes:
                    base_chain = _attr_chain(attr_node.value)
                    if (
                        base_chain is not None
                        and base_chain in mod_aliases
                        and attr_node.attr in mod_aliases[base_chain]
                    ):
                        qual_attr = f"{base_chain}.{attr_node.attr}"
                        exc_key = (rel_path, qual_attr)
                        if exc_key in allowed_exceptions:
                            matched_exceptions.add(exc_key)
                        else:
                            violations.append(
                                f"{rel_path}:{attr_node.lineno}: direct reference to reader "
                                f"{base_chain}.{attr_node.attr!r} outside malenter.sandbox; "
                                "route downloaded files through run_reader_in_sandbox"
                            )
                    elif (
                        isinstance(attr_node.value, ast.Call)
                        and attr_node.attr in all_reader_fn_names
                    ):
                        violations.append(
                            f"{rel_path}:{attr_node.lineno}: dynamic direct reference to reader "
                            f"{attr_node.attr!r} outside malenter.sandbox; "
                            "route downloaded files through run_reader_in_sandbox"
                        )
                for call_node in call_nodes:
                    if (
                        isinstance(call_node.func, ast.Name)
                        and call_node.func.id == "getattr"
                        and len(call_node.args) >= 2
                        and isinstance(call_node.args[1], ast.Constant)
                        and isinstance(call_node.args[1].value, str)
                    ):
                        base_chain = _attr_chain(call_node.args[0])
                        attr_name = call_node.args[1].value
                        if (
                            base_chain is not None
                            and base_chain in mod_aliases
                            and attr_name in mod_aliases[base_chain]
                        ):
                            violations.append(
                                f"{rel_path}:{call_node.lineno}: dynamic getattr reference to reader "
                                f"{base_chain}.{attr_name!r} outside malenter.sandbox; "
                                "route downloaded files through run_reader_in_sandbox"
                            )

    for stale_key in sorted(set(allowed_exceptions) - matched_exceptions):
        violations.append(
            f"stale ALLOWED_SAFE_INTAKE_EXCEPTIONS entry {stale_key[0]} "
            f"({stale_key[1]!r}) — remove it so the list only shrinks"
        )

    return violations


def check_safe_intake() -> None:
    """Gate stage enforcing that parsers live only in readers and readers run via the sandbox."""
    violations = find_safe_intake_violations(PROJECT_ROOT)
    if violations:
        print("safe-intake boundary violations found:")
        for violation in violations:
            print(f"  {violation}")
        sys.exit(1)


def _collect_dataset_tokens(
    root: Path,
    *,
    extra_names: Sequence[str] = (),
) -> tuple[str, ...]:
    """Collect dataset names, recipes and archive env vars declared under ``root``."""
    tokens: set[str] = {name.strip() for name in extra_names if name.strip()}

    packages_dir = root / "packages"
    if packages_dir.is_dir():
        for pkg_dir in sorted(packages_dir.iterdir()):
            if (
                not pkg_dir.is_dir()
                or pkg_dir.name.startswith(".")
                or pkg_dir.name == "__pycache__"
            ):
                continue
            if pkg_dir.name not in _NON_APPLICATION_PACKAGES and (
                (pkg_dir / "src").is_dir() or (pkg_dir / "pyproject.toml").is_file()
            ):
                tokens.add(pkg_dir.name)
            for manifest in sorted(pkg_dir.glob("src/*/dataset.toml")):
                try:
                    raw = tomllib.loads(manifest.read_text(encoding="utf-8"))
                except OSError, tomllib.TOMLDecodeError:
                    continue
                if isinstance(raw.get("id"), str) and raw["id"].strip():
                    tokens.add(raw["id"].strip())
                cmds = raw.get("commands")
                if isinstance(cmds, Mapping):
                    for cmd in cmds.values():
                        if isinstance(cmd, Mapping):
                            recipe = cmd.get("recipe")
                            if isinstance(recipe, str) and recipe.strip():
                                tokens.add(recipe.strip())
                test_archives = raw.get("test_archives")
                if isinstance(test_archives, list):
                    for ta in test_archives:
                        if isinstance(ta, Mapping):
                            env = ta.get("env")
                            if isinstance(env, str) and env.strip():
                                tokens.add(env.strip())

    instances_dir = root / "instances"
    if instances_dir.is_dir():
        for inst_toml in sorted(instances_dir.glob("*/instance.toml")):
            try:
                raw = tomllib.loads(inst_toml.read_text(encoding="utf-8"))
            except OSError, tomllib.TOMLDecodeError:
                continue
            ds_table = raw.get("datasets")
            if isinstance(ds_table, Mapping):
                for ds_id in ds_table:
                    if isinstance(ds_id, str) and ds_id.strip():
                        tokens.add(ds_id.strip())
        for src_toml in sorted(instances_dir.glob("*/sources/*.toml")):
            try:
                raw = tomllib.loads(src_toml.read_text(encoding="utf-8"))
            except OSError, tomllib.TOMLDecodeError:
                continue
            ds_id = raw.get("dataset")
            if isinstance(ds_id, str) and ds_id.strip():
                tokens.add(ds_id.strip())

    return tuple(sorted(tokens, key=lambda item: (-len(item), item)))


def find_core_dataset_name_violations(
    root: Path = PROJECT_ROOT,
    *,
    extra_names: Sequence[str] = (),
) -> list[str]:
    """Refuse any dataset name, recipe or archive env var in ``packages/malenter/src`` outside migrations."""
    tokens = _collect_dataset_tokens(root, extra_names=extra_names)
    if not tokens:
        return []
    pattern = re.compile(
        r"(?<![A-Za-z0-9])(?:" + "|".join(re.escape(tok) for tok in tokens) + r")(?![A-Za-z0-9])",
        re.IGNORECASE,
    )
    core_src = root / "packages" / "malenter" / "src"
    if not core_src.is_dir():
        return []

    violations: list[str] = []
    for file_path in sorted(core_src.rglob("*")):
        if not file_path.is_file():
            continue
        rel = file_path.relative_to(core_src)
        if "__pycache__" in rel.parts or "migrations" in rel.parts:
            continue
        try:
            text = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        rel_path = file_path.relative_to(root).as_posix()
        for lineno, line in enumerate(text.splitlines(), start=1):
            match = pattern.search(line)
            if match is not None:
                violations.append(
                    f"{rel_path}:{lineno}: dataset-specific name {match.group(0)!r} "
                    "belongs in that dataset's dataset.toml, not in packages/malenter/src"
                )
    return violations


def check_core_dataset_names() -> None:
    """Gate stage refusing dataset names in ``packages/malenter/src`` outside migrations."""
    violations = find_core_dataset_name_violations(PROJECT_ROOT)
    if violations:
        print("dataset names found in packages/malenter/src outside applied migrations:")
        for violation in violations:
            print(f"  {violation}")
        sys.exit(1)


_SCHEDULE_READER_REL = "packages/budget_pdf/src/budget_pdf/schedules.py"
_TABLE_PRIMITIVES_REL = "packages/budget_pdf/src/budget_pdf/_table_primitives.py"

# Function names that belong exclusively in budget_pdf.schedules so there is
# only one Nr. 17 / statutory-schedule reader in the entire repository.
_SCHEDULE_READER_EXCLUSIVE_FUNCS: frozenset[str] = frozenset(
    {
        "_parse_nr17",
        "_parse_nr17_horizontal",
        "_parse_nr17_transposed",
        "_sum_check_nr17",
        "parse_nr17_schedule_page",
        "read_schedules",
        "read_schedules_pages",
    }
)

# Statutory schedule legal references and state-specific heading phrases that
# belong solely in packages/haushaltsrecht/src/haushaltsrecht/schedule_forms.py.
_FORBIDDEN_SCHEDULE_FORM_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("§ 6 Abs. 1 Nr. 2", re.compile(r"§\s*6\s*Abs\.\s*1\s*Nr\.\s*2\b", re.IGNORECASE)),
    ("§ 6 Abs. 1 Nr. 4", re.compile(r"§\s*6\s*Abs\.\s*1\s*Nr\.\s*4\b", re.IGNORECASE)),
    ("§ 6 Abs. 1 Nr. 9", re.compile(r"§\s*6\s*Abs\.\s*1\s*Nr\.\s*9\b", re.IGNORECASE)),
    ("§ 6 Abs. 1 Nr. 17", re.compile(r"§\s*6\s*Abs\.\s*1\s*Nr\.\s*17\b", re.IGNORECASE)),
    ("§ 1 Abs. 2 Nr. 4", re.compile(r"§\s*1\s*Abs\.\s*2\s*Nr\.\s*4\b", re.IGNORECASE)),
    ("§ 51 Abs. 3 Nr. 3", re.compile(r"§\s*51\s*Abs\.\s*3\s*Nr\.\s*3\b", re.IGNORECASE)),
    ("Verbindlichkeitenspiegel", re.compile(r"\bVerbindlichkeitenspiegel\b", re.IGNORECASE)),
    ("Rücklagenentwicklung", re.compile(r"\bRücklagenentwicklung\b", re.IGNORECASE)),
    ("Schuldenübersicht", re.compile(r"\bSchuldenübersicht\b", re.IGNORECASE)),
    ("Fremde Finanzmittel", re.compile(r"\bFremde\s+Finanzmittel\b", re.IGNORECASE)),
    ("kameral", re.compile(r"\bkameral", re.IGNORECASE)),
)

# Shrink-only allowlist for Schedule Forms violations: (rel_path, rule_name) -> reason.
ALLOWED_SCHEDULE_FORM_EXCEPTIONS: dict[tuple[str, str], str] = {
    (
        "packages/haushalt/src/haushalt/answers.py",
        "kameral",
    ): "Pre-existing tax_overview cameralistic-regime break wording (outside hh-debt); shrink-only.",
    (
        "packages/haushalt/src/haushalt/tax_overview.py",
        "kameral",
    ): "Pre-existing tax_overview cameralistic-regime basis classifier (outside hh-debt); shrink-only.",
}


_HOLDINGS_READER_REL = "packages/budget_pdf/src/budget_pdf/holdings.py"


def _schedule_form_reader_literals() -> tuple[tuple[str, re.Pattern[str]], ...]:
    """Collect state-form keys, codes, and tokens that must never appear in schedules.py."""
    from haushaltsrecht.schedule_forms import SH_STATUTORY_SCHEDULE_FORMS

    layout_names = {form.layout.lower() for form in SH_STATUTORY_SCHEDULE_FORMS.values()}
    literals: set[str] = set()
    for form in SH_STATUTORY_SCHEDULE_FORMS.values():
        if form.key.lower() not in layout_names:
            literals.add(form.key.lower())
        if form.dynamic_row_key_prefix and form.dynamic_row_key_prefix != "plan_":
            literals.add(form.dynamic_row_key_prefix.lower())
        for tok in (
            *form.supplement_heading_tokens,
            *form.open_ended_year_tokens,
            *form.continuation_stop_tokens,
            *form.empty_notice_tokens,
            *form.exclude_tokens,
        ):
            if len(tok) >= 4:
                literals.add(tok.lower())
        for tok, scale in form.unit_scale_tokens:
            if scale > 1 and len(tok) >= 4:
                literals.add(tok.lower())
        if form.memo_section_name and len(form.memo_section_name) >= 4:
            literals.add(form.memo_section_name.lower())
        for row in form.rows:
            if len(row.key) >= 6:
                literals.add(row.key.lower())
            if row.semantic_role and len(row.semantic_role) >= 6:
                literals.add(row.semantic_role.lower())
            if row.code and len(row.code) >= 3 and not row.code.isdigit():
                literals.add(row.code.lower())
            for tok in row.label_tokens:
                if len(tok) >= 6:
                    literals.add(tok.lower())

    compiled: list[tuple[str, re.Pattern[str]]] = []
    for lit in sorted(literals):
        esc = re.escape(lit)
        if lit.endswith("_"):
            pat = re.compile(rf"(?<![a-z0-9äöüß_]){esc}")
        else:
            pat = re.compile(rf"(?<![a-z0-9äöüß_]){esc}(?![a-z0-9äöüß_])")
        compiled.append((lit, pat))
    return tuple(compiled)


def _schedule_form_keys_patterns() -> tuple[tuple[str, re.Pattern[str]], ...]:
    """Collect state-form schedule keys that must not be hardcoded in holdings.py."""
    from haushaltsrecht.schedule_forms import SH_STATUTORY_SCHEDULE_FORMS

    return tuple(
        (
            k.lower(),
            re.compile(rf"(?<![a-z0-9äöüß_]){re.escape(k.lower())}(?![a-z0-9äöüß_])"),
        )
        for k in sorted(SH_STATUTORY_SCHEDULE_FORMS)
    )


def _iter_runtime_string_values(tree: ast.AST, docstring_ids: set[int]) -> list[tuple[int, str]]:
    """Return ``(lineno, text)`` for every non-docstring string literal and f-string template."""
    out: list[tuple[int, str]] = []
    joined_part_ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            parts: list[str] = []
            for v in node.values:
                if isinstance(v, ast.Constant) and isinstance(v.value, str):
                    joined_part_ids.add(id(v))
                    parts.append(v.value)
                else:
                    parts.append(" ")
            template = "".join(parts)
            if template.strip():
                out.append((node.lineno, template))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstring_ids
            and id(node) not in joined_part_ids
        ):
            out.append((node.lineno, node.value))
    return out


def _docstring_constant_ids(tree: ast.AST) -> set[int]:
    """Return ``id()`` of AST string constants serving as module/class/function docstrings."""
    ids: set[int] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and node.body
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
            and isinstance(node.body[0].value.value, str)
        ):
            ids.add(id(node.body[0].value))
    return ids


def find_schedule_form_violations(
    root: Path = PROJECT_ROOT,
    *,
    allowed_exceptions: Mapping[tuple[str, str], str] = ALLOWED_SCHEDULE_FORM_EXCEPTIONS,
) -> list[str]:
    """Refuse duplicate Nr. 17/schedule parsers and state-law schedule definitions outside haushaltsrecht."""
    violations: list[str] = []
    for key, reason in allowed_exceptions.items():
        if not reason.strip():
            violations.append(f"ALLOWED_SCHEDULE_FORM_EXCEPTIONS[{key!r}] has an empty reason")

    matched_allowlist: set[tuple[str, str]] = set()
    reader_form_literals = _schedule_form_reader_literals()
    form_key_patterns = _schedule_form_keys_patterns()
    packages_dir = root / "packages"
    if packages_dir.is_dir():
        # 1. Refuse a second Nr. 17 or schedule parser anywhere outside budget_pdf/schedules.py
        # (including nested functions and class methods).
        for py_file in sorted(packages_dir.glob("*/src/**/*.py")):
            rel_path = py_file.relative_to(root).as_posix()
            if rel_path == _SCHEDULE_READER_REL:
                continue
            try:
                tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel_path)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if (
                    isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.name in _SCHEDULE_READER_EXCLUSIVE_FUNCS
                ):
                    allow_key = (rel_path, node.name)
                    if allow_key in allowed_exceptions:
                        matched_allowlist.add(allow_key)
                    else:
                        violations.append(
                            f"{rel_path}:{node.lineno}: defines {node.name!r} outside "
                            f"{_SCHEDULE_READER_REL}; keep one shared statutory schedule reader"
                        )

        # 1b. Refuse duplicate definitions or redundant re-exports of symbols defined in
        # budget_pdf/_table_primitives.py anywhere else inside budget_pdf.
        prim_path = root / _TABLE_PRIMITIVES_REL
        if prim_path.is_file():
            try:
                prim_tree = ast.parse(
                    prim_path.read_text(encoding="utf-8"), filename=_TABLE_PRIMITIVES_REL
                )
            except SyntaxError:
                prim_tree = None
            if prim_tree is not None:
                prim_defs: set[str] = {
                    node.name
                    for node in prim_tree.body
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                }
                bpdf_dir = packages_dir / "budget_pdf" / "src" / "budget_pdf"
                if bpdf_dir.is_dir():
                    for py_file in sorted(bpdf_dir.rglob("*.py")):
                        rel_path = py_file.relative_to(root).as_posix()
                        if rel_path == _TABLE_PRIMITIVES_REL:
                            continue
                        try:
                            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel_path)
                        except SyntaxError:
                            continue
                        for node in ast.walk(tree):
                            if (
                                isinstance(
                                    node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                                )
                                and node.name in prim_defs
                            ):
                                violations.append(
                                    f"{rel_path}:{node.lineno}: duplicates {node.name!r} from "
                                    f"{_TABLE_PRIMITIVES_REL}; import the shared helper instead"
                                )
                            elif (
                                isinstance(node, ast.ImportFrom)
                                and node.module is not None
                                and node.module.endswith("_table_primitives")
                            ):
                                for alias in node.names:
                                    if alias.asname == alias.name:
                                        violations.append(
                                            f"{rel_path}:{node.lineno}: re-exports {alias.name!r} "
                                            f"from {_TABLE_PRIMITIVES_REL}; import directly without re-export"
                                        )

        # 2. Refuse hardcoded statutory schedule headings/legal refs in budget_pdf or haushalt,
        # and refuse state-form row codes / label tokens inside budget_pdf/schedules.py itself.
        for pkg in ("budget_pdf", "haushalt"):
            src_dir = packages_dir / pkg / "src" / pkg
            if not src_dir.is_dir():
                continue
            for py_file in sorted(src_dir.rglob("*.py")):
                rel_path = py_file.relative_to(root).as_posix()
                text = py_file.read_text(encoding="utf-8")
                try:
                    tree = ast.parse(text, filename=rel_path)
                except SyntaxError:
                    continue
                docstring_ids = _docstring_constant_ids(tree)
                for lineno, raw_val in _iter_runtime_string_values(tree, docstring_ids):
                    # Unescape regex-escaped dots (`792\.\.5`) so regex literals cannot hide codes
                    norm_val = raw_val.replace(r"\.", ".")
                    for label, pattern in _FORBIDDEN_SCHEDULE_FORM_PATTERNS:
                        if pattern.search(norm_val) is None:
                            continue
                        allow_key = (rel_path, label)
                        if allow_key in allowed_exceptions:
                            matched_allowlist.add(allow_key)
                        else:
                            violations.append(
                                f"{rel_path}:{lineno}: hardcodes statutory schedule rule "
                                f"{label!r}; read it from haushaltsrecht.StateProfile.schedule_forms"
                            )
                    if rel_path == _SCHEDULE_READER_REL:
                        low_val = norm_val.lower()
                        for form_lit, lit_re in reader_form_literals:
                            if lit_re.search(low_val) is not None:
                                violations.append(
                                    f"{rel_path}:{lineno}: hardcodes state-form literal "
                                    f"{form_lit!r}; read it from haushaltsrecht.StateProfile.schedule_forms"
                                )
                        if re.search(r"\bmalente\b", low_val) is not None:
                            violations.append(
                                f"{rel_path}:{lineno}: hardcodes municipality name 'Malente'; "
                                "keep schedule reader municipality-agnostic"
                            )
                    elif rel_path == _HOLDINGS_READER_REL:
                        low_val = norm_val.lower()
                        for form_key, key_re in form_key_patterns:
                            if key_re.search(low_val) is not None:
                                violations.append(
                                    f"{rel_path}:{lineno}: hardcodes state-form key "
                                    f"{form_key!r}; look up the form by layout on StateProfile.schedule_forms"
                                )
                    elif pkg == "budget_pdf" and rel_path not in {
                        "packages/budget_pdf/src/budget_pdf/plans.py",
                        "packages/budget_pdf/src/budget_pdf/accounts.py",
                        "packages/budget_pdf/src/budget_pdf/outlines.py",
                        "packages/budget_pdf/src/budget_pdf/tax_overview.py",
                        "packages/budget_pdf/src/budget_pdf/text.py",
                        "packages/budget_pdf/src/budget_pdf/_table_primitives.py",
                    }:
                        low_val = norm_val.lower()
                        for form_lit, lit_re in reader_form_literals:
                            if lit_re.search(low_val) is not None:
                                violations.append(
                                    f"{rel_path}:{lineno}: hardcodes state-form literal "
                                    f"{form_lit!r}; read it from haushaltsrecht.StateProfile.schedule_forms"
                                )
                if rel_path == _SCHEDULE_READER_REL:
                    for node in ast.walk(tree):
                        if (
                            isinstance(node, ast.Constant)
                            and type(node.value) is int
                            and (2018 <= node.value <= 2035 or node.value == 1_000_000)
                        ):
                            violations.append(
                                f"{rel_path}:{node.lineno}: hardcodes fixed year or million unit "
                                f"integer {node.value}; derive years from documents and units from StateProfile"
                            )

    for stale_key in sorted(set(allowed_exceptions) - matched_allowlist):
        violations.append(
            f"stale ALLOWED_SCHEDULE_FORM_EXCEPTIONS entry {stale_key[0]} ({stale_key[1]!r}) — "
            "remove it so the list only shrinks"
        )
    return violations


_COMPONENT_IMPORT_CODE_SUFFIXES = frozenset(
    {".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".astro", ".svelte", ".css"}
)
_COMPONENT_IMPORT_SKIP_DIRS = frozenset({"node_modules", ".astro", "dist"})
_COMPONENT_REQUIRE_RE = re.compile(r"""\brequire\s*\(\s*["'`]([^"'`]+)["'`]\s*\)""")
_COMPONENT_JSDOC_BLOCK_RE = re.compile(r"/\*\*[\s\S]*?\*/")
_COMPONENT_JSDOC_IMPORT_RE = re.compile(
    r"""(?:\bimport\s*\(\s*["']([^"']+)["']\s*\)|@import\b[^\n*]*\bfrom\s+["']([^"']+)["'])"""
)
# Pure neutral helpers reachable from web/haushalt/src/components/. Every file
# in this set is itself scanned so no transitive import of api/ or a dataset
# module can slip through a helper.
_COMPONENT_NEUTRAL_HELPER_PATHS: frozenset[str] = frozenset(
    {
        "web/haushalt/src/lib/text.ts",
        "web/haushalt/src/lib/label-rows.ts",
        "web/haushalt/src/lib/colours.ts",
        "web/haushalt/src/lib/licences.ts",
        "web/haushalt/src/lib/search-core.js",
        "web/haushalt/src/lib/search-core.d.ts",
        "web/haushalt/src/i18n/locales.ts",
    }
)
_STATEMENT_SHAPE_PATH = "web/haushalt/src/lib/statement.ts"
_COMPONENT_ALLOWED_EXTERNAL_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*(?:/[A-Za-z0-9._-]+)*$")

# Files under web/haushalt/src/components/ temporarily permitted to import a
# dataset module or API type, keyed by repo-relative path -> reason. Stale
# entries fail the gate so this list may only shrink.
ALLOWED_COMPONENT_IMPORT_EXCEPTIONS: dict[str, str] = {}


def _resolve_haushalt_import_rel(root: Path, file_path: Path, spec: str) -> str | None:
    """Resolve a relative or alias import inside ``web/haushalt`` to a repo-relative POSIX path."""
    root_resolved = root.resolve()
    probe = spec.split("?", 1)[0].split("#", 1)[0]
    if probe.startswith("."):
        target = (file_path.parent / probe).resolve()
    elif probe.startswith(("/", "~/", "@/")):
        trimmed = probe.lstrip("/~@")
        if trimmed.startswith("src/"):
            target = (root_resolved / "web/haushalt" / trimmed).resolve()
        else:
            target = (root_resolved / "web/haushalt/src" / trimmed).resolve()
    else:
        return None
    try:
        return target.relative_to(root_resolved).as_posix()
    except ValueError:
        return target.as_posix()


def _is_allowed_component_target(
    rel_target: str,
    *,
    allow_components_and_styles: bool,
    allow_statement_shape: bool,
) -> bool:
    """Return whether a resolved repo-relative import target is permitted."""
    if allow_components_and_styles and (
        rel_target.startswith("web/haushalt/src/components/")
        or rel_target.startswith("web/haushalt/src/styles/")
    ):
        return True
    allowed = set(_COMPONENT_NEUTRAL_HELPER_PATHS)
    if allow_statement_shape:
        allowed.add(_STATEMENT_SHAPE_PATH)
    if rel_target in allowed:
        return True
    # Also permit extensionless TS/JS imports pointing to an allowed neutral helper.
    return any(f"{rel_target}{ext}" in allowed for ext in (".ts", ".js", ".d.ts"))


def find_component_import_violations(
    root: Path = PROJECT_ROOT,
    *,
    allowed_exceptions: Mapping[str, str] = ALLOWED_COMPONENT_IMPORT_EXCEPTIONS,
) -> list[str]:
    """Refuse API-type and dataset-module imports in ``web/haushalt/src/components/``, ``statement.ts`` and neutral helpers.

    Components may import only ``src/lib/statement.ts``, pure neutral helpers
    (``text``, ``label-rows``, ``colours``, ``licences``, ``search-core``,
    ``i18n/locales``), shared styles, standard external packages (such as
    ``d3-scale`` or ``d3-shape``), and other components. ``src/lib/statement.ts``
    and every allowed neutral helper may import only pure neutral helpers.
    """
    violations: list[str] = []
    for rel_path, reason in allowed_exceptions.items():
        if not reason.strip():
            violations.append(
                f"ALLOWED_COMPONENT_IMPORT_EXCEPTIONS[{rel_path!r}] has an empty reason"
            )

    matched_exceptions: set[str] = set()
    scan_targets: list[tuple[Path, bool, bool]] = []
    components_dir = root / "web/haushalt/src/components"
    if components_dir.is_dir():
        for file_path in sorted(components_dir.rglob("*")):
            if not file_path.is_file() or file_path.suffix not in _COMPONENT_IMPORT_CODE_SUFFIXES:
                continue
            rel_parts = file_path.relative_to(components_dir).parts
            if any(part in _COMPONENT_IMPORT_SKIP_DIRS for part in rel_parts):
                continue
            scan_targets.append((file_path, True, True))

    statement_file = root / _STATEMENT_SHAPE_PATH
    if statement_file.is_file():
        scan_targets.append((statement_file, False, False))

    for helper_rel in sorted(_COMPONENT_NEUTRAL_HELPER_PATHS):
        helper_file = root / helper_rel
        if helper_file.is_file():
            scan_targets.append((helper_file, False, False))

    for file_path, allow_components_and_styles, allow_statement_shape in scan_targets:
        rel_path = file_path.relative_to(root).as_posix()
        try:
            raw_text = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        code_text = _strip_js_comments_preserving_lines(raw_text)
        specs = _iter_wahlen_import_specs(code_text)
        for req_match in _COMPONENT_REQUIRE_RE.finditer(code_text):
            lineno = code_text.count("\n", 0, req_match.start()) + 1
            specs.append((lineno, req_match.group(1)))
        for block_match in _COMPONENT_JSDOC_BLOCK_RE.finditer(raw_text):
            block_start = block_match.start()
            for jsdoc_match in _COMPONENT_JSDOC_IMPORT_RE.finditer(block_match.group(0)):
                spec = next(g for g in jsdoc_match.groups() if g is not None)
                lineno = raw_text.count("\n", 0, block_start + jsdoc_match.start()) + 1
                specs.append((lineno, spec))

        file_violations: list[str] = []
        for lineno, spec in sorted(specs):
            # Ignore CSS data/hash URLs (e.g. url(#clip) or url(data:...))
            if spec.startswith(("#", "data:", "http://", "https://")):
                continue
            rel_target = _resolve_haushalt_import_rel(root, file_path, spec)
            if rel_target is not None:
                if _is_allowed_component_target(
                    rel_target,
                    allow_components_and_styles=allow_components_and_styles,
                    allow_statement_shape=allow_statement_shape,
                ):
                    continue
                file_violations.append(
                    f"{rel_path}:{lineno}: forbidden import {spec!r} (resolves to {rel_target!r}); "
                    "components may import only src/lib/statement.ts, neutral helpers, styles and other components"
                )
            elif not _COMPONENT_ALLOWED_EXTERNAL_RE.match(spec) or spec.startswith(
                ("haushalt/", "@haushalt/", "src/")
            ):
                file_violations.append(
                    f"{rel_path}:{lineno}: forbidden non-external import {spec!r}; "
                    "components may import only src/lib/statement.ts, neutral helpers, styles and other components"
                )

        if file_violations:
            if rel_path in allowed_exceptions:
                matched_exceptions.add(rel_path)
            else:
                violations.extend(file_violations)

    for stale_path in sorted(set(allowed_exceptions) - matched_exceptions):
        violations.append(
            f"stale ALLOWED_COMPONENT_IMPORT_EXCEPTIONS entry {stale_path!r} — "
            "remove it so the list only shrinks"
        )

    return violations


def check_component_imports() -> None:
    """Gate stage refusing API-type and dataset-module imports in web/haushalt/src/components/."""
    violations = find_component_import_violations(PROJECT_ROOT)
    if violations:
        print("forbidden dataset or API imports found in web/haushalt/src/components/:")
        for violation in violations:
            print(f"  {violation}")
        sys.exit(1)


# Intentional Holdings Overviews exceptions keyed by (repo-relative path, rule name) -> reason.
# Stale entries fail the gate so this list may only shrink.
ALLOWED_HOLDINGS_OVERVIEW_EXCEPTIONS: dict[tuple[str, str], str] = {}

_UNLABELLED_ACTUAL_INFERENCE_RE = re.compile(
    r"\b(?:unlabelled_actual_lag_years|_default_unlabelled_basis)\b"
)
_HAND_BUILT_PUBLISHED_ROW_NAMES = frozenset(
    {
        "PublishedOrganisationRow",
        "PublishedRelationRow",
        "PublishedFactRow",
        "PublishedCheckRow",
        "PublishedHoldingsRelease",
    }
)


def _collect_instance_entity_names(root: Path) -> tuple[str, ...]:
    """Read municipality and organisation names/aliases dynamically from ``instances/``."""
    names: set[str] = set()
    instances_dir = root / "instances"
    if not instances_dir.is_dir():
        return ()
    for inst_toml in sorted(instances_dir.glob("*/instance.toml")):
        try:
            raw = tomllib.loads(inst_toml.read_text(encoding="utf-8"))
        except OSError, tomllib.TOMLDecodeError:
            continue
        area = raw.get("area")
        if isinstance(area, Mapping):
            area_name = area.get("name")
            if isinstance(area_name, str) and len(area_name.strip()) >= 4:
                names.add(area_name.strip())
    for orgs_toml in sorted(instances_dir.glob("*/organisations.toml")):
        try:
            raw = tomllib.loads(orgs_toml.read_text(encoding="utf-8"))
        except OSError, tomllib.TOMLDecodeError:
            continue
        orgs = raw.get("organisations")
        if not isinstance(orgs, list):
            continue
        for entry in orgs:
            if not isinstance(entry, Mapping):
                continue
            for field_name in ("name",):
                val = entry.get(field_name)
                if isinstance(val, str) and len(val.strip()) >= 6:
                    names.add(val.strip())
            aliases = entry.get("aliases")
            if isinstance(aliases, list):
                for alias in aliases:
                    if isinstance(alias, str) and len(alias.strip()) >= 6:
                        names.add(alias.strip())
    return tuple(sorted(names, key=lambda item: (-len(item), item)))


def _record_holdings_hit(
    *,
    rel_path: str,
    lineno: int,
    rule: str,
    detail: str,
    allowed_exceptions: Mapping[tuple[str, str], str],
    matched_allowlist: set[tuple[str, str]],
    violations: list[str],
) -> None:
    key = (rel_path, rule)
    if key in allowed_exceptions:
        matched_allowlist.add(key)
        return
    violations.append(f"{rel_path}:{lineno}: {rule}: {detail}")


def find_holdings_overview_violations(
    root: Path = PROJECT_ROOT,
    *,
    allowed_exceptions: Mapping[tuple[str, str], str] = ALLOWED_HOLDINGS_OVERVIEW_EXCEPTIONS,
) -> list[str]:
    """Refuse holdings-overview regressions removed by ``bt-overviews``.

    Guards five invariants:
    - no ``unlabelled_actual_lag_years`` or ``_default_unlabelled_basis`` inference;
    - no direct ``_parse_german_decimal`` calls outside ``_parse_cell_decimal`` in ``holdings.py``;
    - no source-grepping (``read_text`` / ``getsource``) in ``test_holdings.py``;
    - no hand-built ``Published*Row`` snapshots in ``test_transfer.py``;
    - no instance municipality or organisation names in ``holdings.py`` or ``beteiligungen/src``.
    """
    violations: list[str] = []
    for key, reason in allowed_exceptions.items():
        if not reason.strip():
            violations.append(f"ALLOWED_HOLDINGS_OVERVIEW_EXCEPTIONS[{key!r}] has an empty reason")
    matched_allowlist: set[tuple[str, str]] = set()

    # 1. Removed unlabelled-actual inference symbols in haushaltsrecht, budget_pdf, beteiligungen
    for pkg in ("haushaltsrecht", "budget_pdf", "beteiligungen"):
        src_dir = root / "packages" / pkg / "src"
        if not src_dir.is_dir():
            continue
        for py_file in sorted(src_dir.rglob("*.py")):
            rel_path = py_file.relative_to(root).as_posix()
            for lineno, line in enumerate(
                py_file.read_text(encoding="utf-8").splitlines(), start=1
            ):
                m = _UNLABELLED_ACTUAL_INFERENCE_RE.search(line)
                if m is not None:
                    _record_holdings_hit(
                        rel_path=rel_path,
                        lineno=lineno,
                        rule="unlabelled-actual-inference",
                        detail=f"removed symbol {m.group(0)!r}; unlabelled year columns must emit basis='unstated'",
                        allowed_exceptions=allowed_exceptions,
                        matched_allowlist=matched_allowlist,
                        violations=violations,
                    )

    # 2. Direct _parse_german_decimal calls + renamed year-lag/inferred-actual patterns in holdings.py
    holdings_py = root / "packages/budget_pdf/src/budget_pdf/holdings.py"
    if holdings_py.is_file():
        rel_path = holdings_py.relative_to(root).as_posix()
        tree = ast.parse(holdings_py.read_text(encoding="utf-8"), filename=rel_path)

        def _is_doc_year_sub(node: ast.AST) -> bool:
            return (
                isinstance(node, ast.BinOp)
                and isinstance(node.op, ast.Sub)
                and isinstance(node.left, ast.Name)
                and node.left.id == "document_year"
            )

        def _walk_holdings(node: ast.AST, fn_name: str | None) -> None:
            current_fn = (
                node.name if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else fn_name
            )
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fn_strings = {
                    sub.value
                    for sub in ast.walk(node)
                    if isinstance(sub, ast.Constant) and isinstance(sub.value, str)
                }
                if "actual" in fn_strings:
                    for sub in ast.walk(node):
                        if isinstance(sub, ast.Compare) and (
                            _is_doc_year_sub(sub.left)
                            or any(_is_doc_year_sub(c) for c in sub.comparators)
                        ):
                            _record_holdings_hit(
                                rel_path=rel_path,
                                lineno=sub.lineno,
                                rule="unlabelled-actual-inference",
                                detail="comparing a year against document_year - N to infer 'actual' is forbidden; emit basis='unstated'",
                                allowed_exceptions=allowed_exceptions,
                                matched_allowlist=matched_allowlist,
                                violations=violations,
                            )
            if isinstance(node, ast.Call):
                call_name = _node_ident_name(node.func)
                if call_name == "_parse_german_decimal" and current_fn not in {
                    "_parse_cell_decimal",
                    "_parse_german_decimal",
                }:
                    _record_holdings_hit(
                        rel_path=rel_path,
                        lineno=node.lineno,
                        rule="silent-decimal-drop",
                        detail="call _parse_cell_decimal so unparseable cell tokens raise instead of dropping silently",
                        allowed_exceptions=allowed_exceptions,
                        matched_allowlist=matched_allowlist,
                        violations=violations,
                    )
                if call_name == "HoldingsFact" and current_fn != "_parse_nr16_subtables":
                    kw_map = {kw.arg: kw.value for kw in node.keywords if kw.arg is not None}
                    basis_node = kw_map.get("basis")
                    inf_node = kw_map.get("basis_inferred")
                    if (
                        isinstance(basis_node, ast.Constant)
                        and basis_node.value == "actual"
                        and isinstance(inf_node, ast.Constant)
                        and inf_node.value is True
                    ):
                        _record_holdings_hit(
                            rel_path=rel_path,
                            lineno=node.lineno,
                            rule="unlabelled-actual-inference",
                            detail="HoldingsFact(basis='actual', basis_inferred=True) is forbidden outside _parse_nr16_subtables",
                            allowed_exceptions=allowed_exceptions,
                            matched_allowlist=matched_allowlist,
                            violations=violations,
                        )
            for child in ast.iter_child_nodes(node):
                _walk_holdings(child, current_fn)

        _walk_holdings(tree, None)

    # 3. Source-grepping tests in test_holdings.py
    test_holdings = root / "packages/budget_pdf/tests/unit/test_holdings.py"
    if test_holdings.is_file():
        rel_path = test_holdings.relative_to(root).as_posix()
        tree = ast.parse(test_holdings.read_text(encoding="utf-8"), filename=rel_path)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"read_text", "getsource"}
            ):
                _record_holdings_hit(
                    rel_path=rel_path,
                    lineno=node.lineno,
                    rule="source-grep-test",
                    detail=f"call to .{node.func.attr}(); assert reader behaviour instead of grepping source",
                    allowed_exceptions=allowed_exceptions,
                    matched_allowlist=matched_allowlist,
                    violations=violations,
                )

    # 4. Hand-built published rows in test_transfer.py
    test_transfer = root / "packages/beteiligungen/tests/unit/test_transfer.py"
    if test_transfer.is_file():
        rel_path = test_transfer.relative_to(root).as_posix()
        tree = ast.parse(test_transfer.read_text(encoding="utf-8"), filename=rel_path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                cname = _node_ident_name(node.func)
                if cname in _HAND_BUILT_PUBLISHED_ROW_NAMES:
                    _record_holdings_hit(
                        rel_path=rel_path,
                        lineno=node.lineno,
                        rule="hand-built-transfer-rows",
                        detail=f"direct {cname}(...) in transfer test; drive real release() instead",
                        allowed_exceptions=allowed_exceptions,
                        matched_allowlist=matched_allowlist,
                        violations=violations,
                    )

    # 5. Instance municipality/organisation names in holdings.py or beteiligungen/src
    entity_names = _collect_instance_entity_names(root)
    if entity_names:
        entity_re = re.compile(
            r"(?<![A-Za-z0-9ÄÖÜäöüß])(?:"
            + "|".join(re.escape(n) for n in entity_names)
            + r")(?![A-Za-z0-9ÄÖÜäöüß])",
            re.IGNORECASE,
        )
        targets: list[Path] = []
        if holdings_py.is_file():
            targets.append(holdings_py)
        bt_src = root / "packages/beteiligungen/src"
        if bt_src.is_dir():
            targets.extend(sorted(bt_src.rglob("*.py")))
        for py_file in targets:
            rel_path = py_file.relative_to(root).as_posix()
            for lineno, line in enumerate(
                py_file.read_text(encoding="utf-8").splitlines(), start=1
            ):
                m = entity_re.search(line)
                if m is not None:
                    _record_holdings_hit(
                        rel_path=rel_path,
                        lineno=lineno,
                        rule="instance-name",
                        detail=f"instance entity name {m.group(0)!r} belongs under instances/, not package code",
                        allowed_exceptions=allowed_exceptions,
                        matched_allowlist=matched_allowlist,
                        violations=violations,
                    )

    for stale_key in sorted(set(allowed_exceptions) - matched_allowlist):
        violations.append(
            f"stale ALLOWED_HOLDINGS_OVERVIEW_EXCEPTIONS entry {stale_key[0]} "
            f"({stale_key[1]!r}) — remove it so the list only shrinks"
        )
    return violations


def check_schedule_forms() -> None:
    """Gate stage enforcing one statutory schedule reader and state-law schedule forms in haushaltsrecht."""
    violations = find_schedule_form_violations(PROJECT_ROOT)
    if violations:
        print("statutory schedule form or parser boundary violated:")
        for violation in violations:
            print(f"  {violation}")
        sys.exit(1)


def check_holdings_overviews() -> None:
    """Gate stage refusing holdings-overview regressions removed by ``bt-overviews``."""
    violations = find_holdings_overview_violations(PROJECT_ROOT)
    if violations:
        print("holdings-overview guard violations found:")
        for violation in violations:
            print(f"  {violation}")
        sys.exit(1)


STAGES: list[tuple[str, Callable[[], int | None]]] = [
    ("Shared Mechanics", check_shared_mechanics),
    ("Portal Domain", check_portal_domain),
    ("Form Rows", check_form_rows),
    ("Schedule Forms", check_schedule_forms),
    ("Unit Heuristics", check_unit_heuristics),
    ("Package Imports", check_package_imports),
    ("Safe Intake", check_safe_intake),
    ("Core Dataset Names", check_core_dataset_names),
    ("Holdings Overviews", check_holdings_overviews),
    ("File Length", check_file_length),
    ("Wahlen Shared Imports", check_wahlen_shared_imports),
    ("Termine Shared Boundary", check_termine_shared_boundary),
    ("Component Imports", check_component_imports),
]
STAGE_GROUPS: dict[str, str] = {
    "Shared Mechanics": "repo",
    "Portal Domain": "repo",
    "Form Rows": "repo",
    "Schedule Forms": "repo",
    "Unit Heuristics": "repo",
    "Package Imports": "repo",
    "Safe Intake": "repo",
    "Core Dataset Names": "repo",
    "Holdings Overviews": "repo",
    "File Length": "repo",
    "Wahlen Shared Imports": "repo",
    "Termine Shared Boundary": "repo",
    "Component Imports": "repo",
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
        "web/termine/src/**",
        "web/termine/scripts/**",
        "web/termine/astro.config.mjs",
        "packages/**",
        "scripts/check-live.sh",
        ".github/workflows/**",
    ],
    "Form Rows": [
        "scripts/project_checks.py",
        "packages/haushaltsrecht/src/haushaltsrecht/state_forms.py",
        "packages/haushaltsrecht/src/haushaltsrecht/profiles.py",
        "packages/haushalt/src/**/*.py",
        "packages/budget_pdf/src/**/*.py",
        "web/*/src/**",
        "web/haushalt/tests/helpers/row-meta.json",
    ],
    "Schedule Forms": [
        "scripts/project_checks.py",
        "packages/haushaltsrecht/src/haushaltsrecht/schedule_forms.py",
        "packages/*/src/**/*.py",
    ],
    "Unit Heuristics": [
        "scripts/project_checks.py",
        "web/*/src/**",
    ],
    "Package Imports": [
        "scripts/project_checks.py",
        "packages/*/pyproject.toml",
        "packages/*/src/**",
    ],
    "Safe Intake": [
        "scripts/project_checks.py",
        "packages/*/src/**/*.py",
    ],
    "Core Dataset Names": [
        "scripts/project_checks.py",
        "packages/malenter/src/**",
        "packages/*/src/*/dataset.toml",
        "instances/*/instance.toml",
        "instances/*/sources/*.toml",
    ],
    "Holdings Overviews": [
        "scripts/project_checks.py",
        "packages/haushaltsrecht/src/**/*.py",
        "packages/budget_pdf/src/budget_pdf/holdings.py",
        "packages/budget_pdf/tests/unit/test_holdings.py",
        "packages/beteiligungen/src/**/*.py",
        "packages/beteiligungen/tests/unit/test_transfer.py",
        "instances/*/instance.toml",
        "instances/*/organisations.toml",
    ],
    "File Length": [
        "scripts/project_checks.py",
        "packages/election_files/**/*.py",
        "packages/wahlen/**/*.py",
        "web/termine/src/**",
        "web/termine/scripts/**",
        "web/termine/tests/**",
    ],
    "Termine Shared Boundary": [
        "scripts/project_checks.py",
        "web/termine/**",
    ],
    "Wahlen Shared Imports": [
        "scripts/project_checks.py",
        "web/wahlen/**",
    ],
    "Component Imports": [
        "scripts/project_checks.py",
        "web/haushalt/src/components/**",
        "web/haushalt/src/lib/statement.ts",
        *sorted(_COMPONENT_NEUTRAL_HELPER_PATHS),
    ],
}
TYPE_TARGETS: list[Path] = []
TYPST_HANDWRITTEN_EXTRA: list[Path] = []
MAIL_ADDRESSES: dict[str, str] = {}
MAIL_ADDRESS_PATHS: dict[str, str] = {}
