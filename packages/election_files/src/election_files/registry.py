"""Declarative registry of supported election-file formats.

Adding a new publisher's file format means writing one pure reader module and
registering one :class:`FormatSpec` entry here. Downstream consumers (the
instance schema, sandboxed reader calls, freeze, loader, reference totals,
documentation checks and the safe-intake gate) read this registry instead of
maintaining separate format lists or suffix/content rules.
"""

from __future__ import annotations

import threading
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from election_files.reading import ElectionFileError

_LOCK = threading.RLock()


def _validate_target(target: str, field: str) -> tuple[str, str]:
    module_name, sep, func_name = target.partition(":")
    if not sep or not module_name.strip() or not func_name.strip():
        raise ValueError(f"{field} must be 'module:callable', got {target!r}")
    return module_name.strip(), func_name.strip()


@dataclass(frozen=True)
class FormatSpec:
    """Declarative metadata for one registered election-file format.

    Attributes:
        name: Canonical format name declared in ``elections/sources.toml``.
        file_kinds: Intake file kind(s) accepted for the file passed to
            ``reader`` (e.g. ``("zip",)``, ``("xls", "xlsx")``, ``("csv",)``).
        reader: Dotted entry point ``"module:callable"`` returning ``Reading``.
        options: Keyword option names accepted by ``reader`` (excluding ``path``).
        needs_companion: Whether reading requires a companion file.
        companion_kind: Intake file kind of the companion file when required.
        companion_reader: Dotted entry point ``"module:callable"`` reading the
            companion file into a plain-data structure for ``reader``.
        companion_option: Keyword argument name passing the pre-read companion
            data to ``reader`` and ``totals_reader``.
        companion_options: Keyword option names accepted by ``companion_reader``.
        needs_transcription: Whether the declared archive file is a report whose
            checked JSON transcription is read by ``reader`` instead.
        source_file_kinds: Intake file kind(s) of the archived source file when
            ``needs_transcription`` is True (e.g. ``("pdf",)``).
        totals_reader: Optional dotted entry point ``"module:callable"``
            returning ``AreaTotals`` when the format can total a larger area.
        totals_options: Keyword option names accepted by ``totals_reader``.
        totals_area_levels: Reference area levels this format can total
            (for example ``("country",)`` or ``("state",)``).
        accepts_default_area_name: Whether the instance's municipality name is
            passed as ``area_name`` when the source declares no override.
        large_unkeyed: Whether unkeyed whole-file reads need elevated sandbox
            memory and output limits.
        allow_shared_source_file: Whether multiple election declarations may
            share one archived source file path.
        needs_member: Whether the source declaration must name an archive
            member (such as one CSV inside a multi-election ZIP archive).
        extra_ro_binds: Extra read-only directories exposed to the sandbox
            worker when the reader module lives outside installed packages
            (used for test-registered formats).
    """

    name: str
    file_kinds: tuple[str, ...]
    reader: str
    options: frozenset[str] = frozenset({"key", "publisher_url"})
    needs_companion: bool = False
    companion_kind: str | None = None
    companion_reader: str | None = None
    companion_option: str | None = None
    companion_options: frozenset[str] = frozenset()
    needs_transcription: bool = False
    source_file_kinds: tuple[str, ...] | None = None
    totals_reader: str | None = None
    totals_options: frozenset[str] = frozenset()
    totals_area_levels: tuple[str, ...] = ()
    accepts_default_area_name: bool = False
    large_unkeyed: bool = False
    allow_shared_source_file: bool = False
    needs_member: bool = False
    extra_ro_binds: tuple[Path, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("FormatSpec.name must be a non-empty string")
        if not self.file_kinds or not all(
            isinstance(k, str) and k.strip() for k in self.file_kinds
        ):
            raise ValueError(f"FormatSpec({self.name!r}).file_kinds must be non-empty strings")
        _validate_target(self.reader, f"FormatSpec({self.name!r}).reader")
        if self.needs_companion:
            if not self.companion_kind or not self.companion_reader or not self.companion_option:
                raise ValueError(
                    f"FormatSpec({self.name!r}) with needs_companion=True requires "
                    "companion_kind, companion_reader and companion_option"
                )
            _validate_target(self.companion_reader, f"FormatSpec({self.name!r}).companion_reader")
        if self.needs_transcription and not self.source_file_kinds:
            raise ValueError(
                f"FormatSpec({self.name!r}) with needs_transcription=True requires source_file_kinds"
            )
        if self.totals_reader is not None:
            _validate_target(self.totals_reader, f"FormatSpec({self.name!r}).totals_reader")
            if not self.totals_area_levels:
                raise ValueError(
                    f"FormatSpec({self.name!r}) with totals_reader requires totals_area_levels"
                )

    @property
    def can_total_area(self) -> bool:
        """Return whether this format provides an area-totals reader."""
        return self.totals_reader is not None

    @property
    def totals_reader_tag(self) -> str:
        """Return the reader label tag recorded for area-totals loads."""
        return f"{self.name}_totals"

    def reader_entry_points(self) -> tuple[tuple[str, str], ...]:
        """Return all ``(module, function)`` pairs opened by this format."""
        targets = [self.reader]
        if self.companion_reader is not None:
            targets.append(self.companion_reader)
        if self.totals_reader is not None:
            targets.append(self.totals_reader)
        return tuple(_validate_target(t, "target") for t in targets)


BUILTIN_FORMATS: tuple[FormatSpec, ...] = (
    FormatSpec(
        name="federal_zip",
        file_kinds=("zip",),
        reader="election_files.federal:read_federal_zip",
        options=frozenset({"key", "publisher_url", "max_member_bytes"}),
        totals_reader="election_files.federal_totals:total_federal_zip",
        totals_options=frozenset({"area_key_prefix", "publisher_url", "max_member_bytes"}),
        totals_area_levels=("country",),
        large_unkeyed=True,
    ),
    FormatSpec(
        name="federal_kerg_zip",
        file_kinds=("zip",),
        reader="election_files.federal_kerg:read_federal_kerg_zip",
        options=frozenset({"member", "key", "encoding", "publisher_url", "max_member_bytes"}),
        needs_member=True,
        totals_reader="election_files.federal_kerg:total_federal_kerg_zip",
        totals_options=frozenset(
            {"member", "area_key", "encoding", "publisher_url", "max_member_bytes"}
        ),
        totals_area_levels=("country",),
        allow_shared_source_file=True,
    ),
    FormatSpec(
        name="state_workbook",
        file_kinds=("xls", "xlsx"),
        reader="election_files.state_workbook:read_state_workbook",
        options=frozenset({"key", "publisher_url", "max_member_bytes", "state_prefix"}),
        totals_reader="election_files.state_workbook_totals:total_state_workbook",
        totals_options=frozenset(
            {"area_key_prefix", "publisher_url", "max_member_bytes", "state_prefix"}
        ),
        totals_area_levels=("state",),
    ),
    FormatSpec(
        name="municipal_table",
        file_kinds=("xls", "xlsx"),
        reader="election_files.municipal_table:read_municipal_table",
        options=frozenset({"key", "publisher_url", "max_member_bytes", "state_prefix"}),
    ),
    FormatSpec(
        name="wahlen_sh_csv",
        file_kinds=("csv",),
        reader="election_files.wahlen_sh_csv:read_wahlen_sh_csv",
        options=frozenset(
            {"key", "publisher_url", "max_member_bytes", "state_prefix", "companion_map"}
        ),
        needs_companion=True,
        companion_kind="xlsx",
        companion_reader="election_files.wahlen_sh_companion:read_companion_xlsx",
        companion_option="companion_map",
        companion_options=frozenset({"max_member_bytes"}),
        totals_reader="election_files.wahlen_sh_totals:total_wahlen_sh_csv",
        totals_options=frozenset(
            {
                "area_key_prefix",
                "publisher_url",
                "max_member_bytes",
                "state_prefix",
                "companion_map",
            }
        ),
        totals_area_levels=("state",),
    ),
    FormatSpec(
        name="pcwahl_js",
        file_kinds=("js",),
        reader="election_files.pcwahl:read_pcwahl_js",
        options=frozenset({"key", "area_name", "publisher_url"}),
        accepts_default_area_name=True,
    ),
    FormatSpec(
        name="pcwahl_html",
        file_kinds=("html",),
        reader="election_files.pcwahl:read_pcwahl_html",
        options=frozenset({"key", "area_name", "publisher_url"}),
        accepts_default_area_name=True,
    ),
    FormatSpec(
        name="html_table",
        file_kinds=("html",),
        reader="election_files.html_table:read_html_table",
        options=frozenset({"key", "area_name", "publisher_url"}),
        accepts_default_area_name=True,
    ),
    FormatSpec(
        name="pdf_table",
        file_kinds=("pdf",),
        reader="election_files.pdf_table:read_pdf_table",
        options=frozenset({"key", "area_name", "publisher_url"}),
        accepts_default_area_name=True,
    ),
    FormatSpec(
        name="report_transcription",
        file_kinds=("json",),
        reader="election_files.report_transcription:read_report_transcription",
        options=frozenset(
            {"key", "publisher_url", "expected_report_sha256", "expected_report_filename"}
        ),
        needs_transcription=True,
        source_file_kinds=("pdf",),
        totals_reader="election_files.report_transcription:total_report_transcription",
        totals_options=frozenset(
            {
                "area_key_prefix",
                "publisher_url",
                "expected_report_sha256",
                "expected_report_filename",
            }
        ),
        totals_area_levels=("state",),
        allow_shared_source_file=True,
    ),
)

_REGISTRY: dict[str, FormatSpec] = {spec.name: spec for spec in BUILTIN_FORMATS}


def all_formats() -> tuple[FormatSpec, ...]:
    """Return every registered format specification in registration order."""
    with _LOCK:
        return tuple(_REGISTRY.values())


def registered_format_names() -> frozenset[str]:
    """Return the set of all currently registered format names."""
    with _LOCK:
        return frozenset(_REGISTRY.keys())


def get_format(name: str) -> FormatSpec:
    """Look up a registered format by ``name`` or raise :class:`ElectionFileError`."""
    with _LOCK:
        spec = _REGISTRY.get(name)
        if spec is None:
            known = ", ".join(sorted(_REGISTRY))
            raise ElectionFileError(f"Unknown election file format {name!r} (registered: {known})")
        return spec


def formats_for_file_kind(file_kind: str) -> tuple[FormatSpec, ...]:
    """Return all registered formats accepting ``file_kind``."""
    needle = file_kind.lower()
    with _LOCK:
        return tuple(spec for spec in _REGISTRY.values() if needle in spec.file_kinds)


def reader_functions_by_module() -> dict[str, frozenset[str]]:
    """Return ``{module_name: frozenset({func_name, ...})}`` for every registered reader."""
    grouped: dict[str, set[str]] = {}
    for spec in all_formats():
        for mod, fn in spec.reader_entry_points():
            grouped.setdefault(mod, set()).add(fn)
    return {mod: frozenset(fns) for mod, fns in sorted(grouped.items())}


def register_format(spec: FormatSpec, *, replace: bool = False) -> None:
    """Register a :class:`FormatSpec` (raises ``ValueError`` on duplicate unless ``replace=True``)."""
    with _LOCK:
        if spec.name in _REGISTRY and not replace:
            raise ValueError(f"Election format {spec.name!r} is already registered")
        _REGISTRY[spec.name] = spec


def unregister_format(name: str) -> FormatSpec:
    """Remove a registered format by ``name`` and return it."""
    with _LOCK:
        if name not in _REGISTRY:
            raise KeyError(f"Election format {name!r} is not registered")
        return _REGISTRY.pop(name)


@contextmanager
def registered_format(spec: FormatSpec, *, replace: bool = False) -> Generator[FormatSpec]:
    """Temporarily register ``spec`` for the duration of a ``with`` block (for tests)."""
    with _LOCK:
        previous = _REGISTRY.get(spec.name)
        if previous is not None and not replace:
            raise ValueError(f"Election format {spec.name!r} is already registered")
        _REGISTRY[spec.name] = spec
    try:
        yield spec
    finally:
        with _LOCK:
            if previous is None:
                _REGISTRY.pop(spec.name, None)
            else:
                _REGISTRY[spec.name] = previous


__all__ = [
    "BUILTIN_FORMATS",
    "FormatSpec",
    "all_formats",
    "formats_for_file_kind",
    "get_format",
    "reader_functions_by_module",
    "register_format",
    "registered_format",
    "registered_format_names",
    "unregister_format",
]
