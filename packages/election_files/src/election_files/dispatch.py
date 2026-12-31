"""Registry-backed format dispatcher for ``election_files``."""

from __future__ import annotations

import importlib
import inspect
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from election_files.headerless import HeaderlessLayout
from election_files.local_common import DEFAULT_LOCAL_LIMITS, LocalReaderLimits, refusal
from election_files.reading import ElectionFileError, Reading
from election_files.registry import FormatSpec, formats_for_file_kind, get_format

_PDF_MAGIC = b"%PDF-"
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ZIP_MAGICS = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
_SAMPLE_BYTES = 65_536

_SUFFIX_FILE_KINDS: dict[str, str] = {
    ".zip": "zip",
    ".xls": "xls",
    ".xlsx": "xlsx",
    ".csv": "csv",
    ".json": "json",
    ".html": "html",
    ".htm": "html",
    ".js": "js",
    ".pdf": "pdf",
}

_HTML_MARKERS = ("<!doctype html", "<html", "<table", "<body", "<script")


def _detect_file_kind(path: Path) -> str | None:
    """Classify ``path`` into an intake file kind without hardcoding format rules."""
    with path.open("rb") as handle:
        head = handle.read(8)
    suffix = path.suffix.lower()

    if head.startswith(_PDF_MAGIC):
        return "pdf"
    if head.startswith(_OLE2_MAGIC):
        return "xls"
    if head.startswith(_ZIP_MAGICS):
        if suffix == ".xlsx":
            return "xlsx"
        if suffix == ".zip":
            return "zip"
        with path.open("rb") as handle:
            sample = handle.read(_SAMPLE_BYTES)
        return "xlsx" if b"xl/workbook.xml" in sample or b"[Content_Types].xml" in sample else "zip"

    # Sniff text-based formats before suffix routing so HTML/JS tables saved under
    # misleading extensions (such as Excel HTML saved as .xls or .dat) still reach
    # the formats registered for their actual content kind.
    if b"\x00" not in head:
        with path.open("rb") as handle:
            sample = handle.read(_SAMPLE_BYTES)
        if b"\x00" not in sample:
            text = sample.decode("utf-8", errors="ignore").lstrip("\ufeff \t\r\n")
            low = text.lower()
            if any(marker in low for marker in _HTML_MARKERS):
                return "html"
            if text.startswith("{") and (suffix == ".json" or '"format"' in text):
                return "json"
            if suffix == ".js" or (
                suffix not in {".csv", ".tsv", ".txt", ".docx"}
                and ("var " in low or "new array" in low)
            ):
                return "js"

    return _SUFFIX_FILE_KINDS.get(suffix)


def _resolve_reader_callable(target: str) -> Callable[..., Reading]:
    module_name, _, func_name = target.partition(":")
    mod = importlib.import_module(module_name)
    fn = getattr(mod, func_name)
    assert callable(fn)
    return fn  # type: ignore[return-value]


def _invoke_spec_reader(
    spec: FormatSpec,
    path: Path,
    available: Mapping[str, Any],
) -> Reading:
    reader_fn = _resolve_reader_callable(spec.reader)
    params = inspect.signature(reader_fn).parameters
    kwargs: dict[str, Any] = {}
    for name, val in available.items():
        if name not in params:
            continue
        if name in {"max_member_bytes", "limits"} and val is None:
            continue
        if name in {"companion", "companion_map"} and val is None:
            continue
        kwargs[name] = val
    return reader_fn(path, **kwargs)


def read_election_file(
    path: Path,
    *,
    source_format: str | None = None,
    key: str | None = None,
    area_name: str | None = None,
    companion: Path | None = None,
    companion_map: Mapping[str, Any] | object | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int | None = None,
    state_prefix: str | None = None,
    extra_headerless_layouts: Mapping[str, HeaderlessLayout] | None = None,
    limits: LocalReaderLimits | None = None,
) -> Reading:
    """Read an election file by consulting :mod:`election_files.registry`.

    When ``source_format`` is given, the exact registered reader for that format
    is called. Otherwise the file's content kind is detected and every format
    registered for that kind in :mod:`election_files.registry` is tried in
    registration order (preferring formats whose companion requirement matches
    whether a companion was provided).
    """
    if not path.is_file():
        raise refusal("file_not_found", path.name, "election file not found")

    eff_limits = DEFAULT_LOCAL_LIMITS if limits is None else limits
    available: dict[str, Any] = {
        "key": key,
        "area_name": area_name,
        "companion": companion,
        "companion_map": companion_map,
        "publisher_url": publisher_url,
        "max_member_bytes": max_member_bytes,
        "state_prefix": state_prefix,
        "extra_headerless_layouts": extra_headerless_layouts,
        "limits": eff_limits,
    }

    if source_format is not None:
        return _invoke_spec_reader(get_format(source_format), path, available)

    file_kind = _detect_file_kind(path)
    candidates = list(formats_for_file_kind(file_kind)) if file_kind is not None else []
    if not candidates:
        raise refusal(
            "unsupported_format",
            path.name,
            f"Unsupported election file format for {path.name!r} (extension {path.suffix!r}): "
            f"no registered format matches file kind {file_kind!r}",
        )

    has_companion = companion is not None or companion_map is not None
    ordered = [s for s in candidates if s.needs_companion == has_companion] + [
        s for s in candidates if s.needs_companion != has_companion
    ]

    errors: list[tuple[str, ElectionFileError]] = []
    for spec in ordered:
        try:
            return _invoke_spec_reader(spec, path, available)
        except ElectionFileError as exc:
            if type(exc) is not ElectionFileError or len(ordered) == 1:
                raise
            errors.append((spec.name, exc))

    if len(errors) == 1:
        raise errors[0][1]
    details = "; ".join(f"{name}: {err}" for name, err in errors)
    raise ElectionFileError(
        f"{path.name}: no registered format for file kind {file_kind!r} fit ({details})"
    )
