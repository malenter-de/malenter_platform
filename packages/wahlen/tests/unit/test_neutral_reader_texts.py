"""Guard that every bilingual reader text shipped by ``wahlen`` is area-kind neutral.

Package-shipped prose must fit a village, town, or city without knowing an
instance's ``[words]`` declaration: own area as "das Gesamtergebnis" /
"das ganze Gebiet" / area name ("the overall result" / "the whole area"),
other areas as "Kommune(n)" ("local authority" / "local authorities").
Official election-kind names remain untouched via a narrow allow-list.

Texts are discovered dynamically across all ``wahlen`` modules (module-level
objects, template tuples, bilingual reason/note functions called with sample
arguments, and AST-extracted ``BilingualText``/``ElectionNote`` string parts)
and non-catalogue TOML data files so new constants cannot slip by.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import pkgutil
import re
import textwrap
import tomllib
from pathlib import Path
from types import FunctionType
from typing import Any

import pytest

import wahlen
from wahlen.model import BilingualText, ElectionNote, NoteRow

pytestmark = pytest.mark.unit

_FORBIDDEN_RE = re.compile(
    r"(?:\w*gemeindevertret\w*|\w*gemeinde\w*|\bortsteil\w*|\bdorf\w*|\bdörf\w*"
    r"|municipalit\w*|\bmunicipal\b|\bvillage\w*)",
    re.IGNORECASE,
)

# Narrow allow-list strictly for official election-kind names.
_OFFICIAL_NAME_RE = re.compile(
    r"(?:\bGemeindewahlen\b|\bGemeindewahl\b"
    r"|\bmunicipal council elections\b|\bmunicipal council election\b"
    r"|\bmunicipal elections\b|\bmunicipal election\b"
    r"|\bmunicipal referendum\b)",
    re.IGNORECASE,
)

_SAMPLE_NOTE_ROW = NoteRow(
    code="ballots_voters_mismatch",
    message="sample",
    source_ref="row 1",
    contest="second_vote",
    amount=-2,
)
_SAMPLE_BILINGUAL = BilingualText(de="Beispieltext.", en="Sample text.")


def _strip_official_names(text: str) -> str:
    return _OFFICIAL_NAME_RE.sub("", text)


def _sample_arg_for_param(param: inspect.Parameter) -> Any:
    name = param.name
    if name in ("kind", "c_kind", "contest"):
        return "second_vote"
    if name in ("primary_basis", "own_basis"):
        return "without_postal"
    if name in ("second_basis", "other_basis"):
        return "all"
    if name in ("primary_positions", "second_positions"):
        return (1,)
    if name == "omitted_fields":
        return ("voters",)
    if name == "omitted_parties":
        return ("Partei A",)
    if name in ("stated", "reason"):
        return _SAMPLE_BILINGUAL
    if name == "items":
        return (_SAMPLE_BILINGUAL,)
    if name == "notes":
        return (_SAMPLE_NOTE_ROW,)
    if name == "contests":
        return frozenset({"second_vote"})
    if name == "area_name":
        return "Erlenhagen"
    if name == "extra":
        return None
    return "sample"


def _constructs_bilingual_literal(fn: FunctionType) -> bool:
    """Return True if ``fn`` constructs a ``BilingualText`` or ``ElectionNote`` itself."""
    if fn.__name__.startswith(("_", "parse_", "join_")):
        return False
    sig = inspect.signature(fn)
    ret_str = str(sig.return_annotation)
    if "BilingualText" not in ret_str and "ElectionNote" not in ret_str:
        return False
    try:
        src = textwrap.dedent(inspect.getsource(fn))
    except OSError:
        return False
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            callee = (
                node.func.id
                if isinstance(node.func, ast.Name)
                else (node.func.attr if isinstance(node.func, ast.Attribute) else "")
            )
            if callee in ("BilingualText", "ElectionNote"):
                return True
    return False


def _collect_from_value(
    where: str,
    val: Any,
    out: list[tuple[str, str, str]],
    seen: set[int],
) -> None:
    if isinstance(val, (BilingualText, ElectionNote)):
        if id(val) in seen:
            return
        seen.add(id(val))
        out.append((where, "de", val.de))
        out.append((where, "en", val.en))
        return
    if isinstance(val, dict):
        if id(val) in seen:
            return
        seen.add(id(val))
        if isinstance(val.get("de"), str) and isinstance(val.get("en"), str):
            out.append((where, "de", val["de"]))
            out.append((where, "en", val["en"]))
            return
        for k, v in val.items():
            _collect_from_value(f"{where}[{k!r}]", v, out, seen)
        return
    if isinstance(val, (list, tuple)):
        if id(val) in seen:
            return
        seen.add(id(val))
        if (
            len(val) == 2
            and isinstance(val[0], str)
            and isinstance(val[1], str)
            and any(tag in where.upper() for tag in ("NOTE", "TEMPLATE", "REASON"))
        ):
            out.append((where, "de", val[0].replace("{area}", "Erlenhagen")))
            out.append((where, "en", val[1].replace("{area}", "Erlenhagen")))
            return
        for i, item in enumerate(val):
            _collect_from_value(f"{where}[{i}]", item, out, seen)


def _discover_module_texts() -> tuple[list[tuple[str, str, str]], int]:
    """Walk all ``wahlen`` modules and gather bilingual constants, templates, and functions."""
    collected: list[tuple[str, str, str]] = []
    seen: set[int] = set()
    func_calls = 0

    for modinfo in pkgutil.walk_packages(wahlen.__path__, prefix="wahlen."):
        mod = importlib.import_module(modinfo.name)
        for name, val in vars(mod).items():
            if name.startswith("__"):
                continue
            if inspect.isfunction(val):
                if val.__module__ != mod.__name__:
                    continue
                if not _constructs_bilingual_literal(val):
                    continue
                sig = inspect.signature(val)
                args: list[Any] = []
                kwargs: dict[str, Any] = {}
                for p in sig.parameters.values():
                    if p.kind in (
                        inspect.Parameter.POSITIONAL_ONLY,
                        inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    ):
                        if p.default is inspect.Parameter.empty:
                            args.append(_sample_arg_for_param(p))
                    elif (
                        p.kind is inspect.Parameter.KEYWORD_ONLY
                        and p.default is inspect.Parameter.empty
                    ):
                        kwargs[p.name] = _sample_arg_for_param(p)
                result = val(*args, **kwargs)
                func_calls += 1
                if result is not None:
                    _collect_from_value(f"{mod.__name__}.{name}()", result, collected, seen)
                continue
            if isinstance(val, (BilingualText, ElectionNote, dict, list, tuple)):
                _collect_from_value(f"{mod.__name__}.{name}", val, collected, seen)

    return collected, func_calls


def _extract_string_fragments(expr: ast.expr) -> str:
    """Extract constant string fragments from a literal or f-string expression."""
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    if isinstance(expr, ast.JoinedStr):
        parts: list[str] = []
        for value in expr.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            else:
                parts.append("X")
        return "".join(parts)
    return ""


def _discover_ast_bilingual_calls() -> list[tuple[str, str, str]]:
    """Scan every ``BilingualText(...)`` and ``ElectionNote(...)`` call in ``wahlen`` source."""
    pkg_dir = Path(wahlen.__file__).resolve().parent
    collected: list[tuple[str, str, str]] = []
    for path in sorted(pkg_dir.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        rel = path.relative_to(pkg_dir).as_posix()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            callee = (
                node.func.id
                if isinstance(node.func, ast.Name)
                else (node.func.attr if isinstance(node.func, ast.Attribute) else "")
            )
            if callee not in ("BilingualText", "ElectionNote"):
                continue
            for kw in node.keywords:
                if kw.arg in ("de", "en"):
                    txt = _extract_string_fragments(kw.value)
                    if txt:
                        collected.append((f"{rel}:{node.lineno}", kw.arg, txt))
    return collected


def _discover_toml_texts() -> list[tuple[str, str, str]]:
    """Walk all non-catalogue TOML data files in ``wahlen/data`` for bilingual texts."""
    data_dir = Path(wahlen.__file__).resolve().parent / "data"
    collected: list[tuple[str, str, str]] = []
    for path in sorted(data_dir.rglob("*.toml")):
        if "catalogue" in path.parts:
            continue
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
        _collect_from_value(path.relative_to(data_dir).as_posix(), raw, collected, set())
    return collected


def test_package_shipped_bilingual_reader_texts_are_area_neutral() -> None:
    """Every bilingual reader text in ``wahlen`` fits village, town, and city alike."""
    mod_texts, func_calls = _discover_module_texts()
    ast_texts = _discover_ast_bilingual_calls()
    toml_texts = _discover_toml_texts()

    # Guard against an accidentally empty discovery scan.
    assert len(mod_texts) >= 40, f"expected >=40 module texts discovered, got {len(mod_texts)}"
    assert func_calls >= 12, f"expected >=12 bilingual functions exercised, got {func_calls}"
    assert len(ast_texts) >= 40, f"expected >=40 AST bilingual calls, got {len(ast_texts)}"
    assert len(toml_texts) >= 16, f"expected >=16 TOML bilingual entries, got {len(toml_texts)}"

    violations: list[str] = []
    seen_violations: set[tuple[str, str, str]] = set()
    for where, lang, text in (*mod_texts, *ast_texts, *toml_texts):
        cleaned = _strip_official_names(text)
        hits = [m.group(0) for m in _FORBIDDEN_RE.finditer(cleaned)]
        if hits:
            key = (where, lang, text)
            if key not in seen_violations:
                seen_violations.add(key)
                violations.append(f"{where} [{lang}] hit {hits}: {text!r}")

    assert not violations, "Non-neutral package reader texts:\n" + "\n".join(violations)
