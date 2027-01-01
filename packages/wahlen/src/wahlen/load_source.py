"""Resolve publisher source declarations and election archive files for loading.

Publisher source files (``sources/wahlen_*.toml`` of an instance, ``publishers/``
of the shipped catalogue) carry publisher metadata and ``[load]`` archive
listings only. Every per-file URL, SHA-256, companion workbook, licence and
election declaration stays solely in the catalogue's ``elections_*.toml`` or in
``instances/<name>/elections/sources.toml`` — never duplicated.
"""

from __future__ import annotations

import importlib.metadata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from election_files.registry import get_format
from malenter.instance import (
    InstanceConfigError,
    SourceHeader,
    field_error,
    load_instance,
    open_source_toml,
    optional_non_empty_str,
    parse_source_header,
    read_toml,
    resolve_source_toml,
)
from malenter.load import LoadError
from wahlen._sources_parse import format_declaration_source
from wahlen.catalogue import PublisherFileDecl, load_catalogue
from wahlen.instance import ElectionDecl, ElectionsInstanceConfig, ElectionSourceDecl


@dataclass(frozen=True)
class PublisherSourceConfig:
    """Validated metadata from one ``instances/<name>/sources/<id>.toml`` file."""

    toml_path: Path
    header: SourceHeader
    archive: str | None = None

    @property
    def id(self) -> str:
        """Stable source identifier written to ``core.source.id``."""
        return self.header.id

    @property
    def title(self) -> str:
        """Human-readable source title written to ``core.source.title``."""
        return self.header.title

    @property
    def publisher(self) -> str:
        """Publisher name written to ``core.source.publisher``."""
        return self.header.publisher

    @property
    def address(self) -> str:
        """Publisher address written to ``core.source.address``."""
        return self.header.address

    @property
    def licence(self) -> str | None:
        """Optional source-level licence written to ``core.source.licence``."""
        return self.header.licence

    @property
    def terms(self) -> str | None:
        """Optional terms text written to ``core.source.terms``."""
        return self.header.terms


@dataclass(frozen=True)
class ResolvedElectionFile:
    """Matched election declaration, source declaration and resolved paths on disk."""

    publisher_source: PublisherSourceConfig
    election_decl: ElectionDecl
    source_decl: ElectionSourceDecl
    file_path: Path
    companion_path: Path | None
    transcription_path: Path | None = None


def default_reader_label(source_format: str) -> str:
    """Return ``'<format> <election_files_version>'`` recorded in ``wahlen.load.reader``."""
    try:
        version = importlib.metadata.version("election_files")
    except importlib.metadata.PackageNotFoundError:
        version = "0.0.0"
    return f"{source_format} {version}"


def _find_catalogue_publisher(
    instance_dir: Path,
    source_key: str,
    *,
    catalogue_dir: Path | None,
) -> PublisherFileDecl | None:
    if not (instance_dir / "instance.toml").is_file():
        return None
    inst = load_instance(instance_dir)
    catalogue = load_catalogue(catalogue_dir)
    candidates: list[PublisherFileDecl] = list(catalogue.country.publishers)
    state_keys = sorted({inst.area.ars[:2], *(fk.ars[:2] for fk in inst.area.former_keys)})
    for state_key in state_keys:
        sec = catalogue.states.get(state_key)
        if sec is not None:
            candidates.extend(sec.publishers)
    for pub in candidates:
        if pub.id == source_key or pub.toml_path.stem == source_key:
            return pub
    return None


def load_publisher_source(
    instance_dir: Path,
    source_arg: str,
    *,
    catalogue_dir: Path | None = None,
) -> PublisherSourceConfig:
    """Load and validate a ``wahlen`` publisher TOML from the instance or shared catalogue."""
    if not source_arg or not source_arg.strip():
        msg = f"{instance_dir / 'sources'}: field 'source' must be a non-empty string"
        raise InstanceConfigError(msg)
    cleaned = source_arg.strip()
    local_path = resolve_source_toml(instance_dir, cleaned)
    cat_pub = _find_catalogue_publisher(instance_dir, cleaned, catalogue_dir=catalogue_dir)

    if local_path.is_file():
        raw = read_toml(local_path)
        header = parse_source_header(raw, local_path, dataset_id="wahlen")
        if cat_pub is not None and (
            cat_pub.id == header.id or cat_pub.toml_path.stem == local_path.stem
        ):
            raise field_error(
                local_path,
                "id",
                f"duplicate publisher id {header.id!r} "
                f"(already declared in catalogue at {cat_pub.toml_path})",
            )
        load_tbl = raw.get("load")
        archive_name: str | None = None
        if isinstance(load_tbl, dict):
            archive_name = optional_non_empty_str(load_tbl, "archive", local_path, "load.archive")
        return PublisherSourceConfig(
            toml_path=local_path,
            header=header,
            archive=archive_name,
        )

    if cat_pub is not None:
        return PublisherSourceConfig(
            toml_path=cat_pub.toml_path,
            header=cat_pub.header,
            archive=cat_pub.archive,
        )

    # Not in instance or catalogue: raise standard missing-file InstanceConfigError.
    toml_path, raw = open_source_toml(instance_dir, cleaned)
    header = parse_source_header(raw, toml_path, dataset_id="wahlen")
    return PublisherSourceConfig(toml_path=toml_path, header=header, archive=None)


def _path_ends_with(path: Path, rel_posix: str) -> bool:
    rel_parts = Path(rel_posix).parts
    if not rel_parts or len(path.parts) < len(rel_parts):
        return False
    return path.parts[-len(rel_parts) :] == rel_parts


def _declared_in(source_decl: ElectionSourceDecl, instance_root: Path) -> str:
    return format_declaration_source(source_decl.declared_in, instance_root)


def _ambiguous_file_error(
    file_path: Path, matched: Sequence[ElectionSourceDecl], instance_root: Path
) -> LoadError:
    listed = ", ".join(f"{s.meta.id} in {_declared_in(s, instance_root)}" for s in matched)
    return LoadError(
        f"{file_path}: matches multiple declarations ({listed}); "
        "pass an archive-relative path or --election-source <id>"
    )


def _resolve_companion_path(
    file_path: Path,
    source_decl: ElectionSourceDecl,
    *,
    explicit_companion: Path | None,
    instance_root: Path,
) -> Path | None:
    if explicit_companion is not None:
        if source_decl.companion is None:
            raise LoadError(
                f"{file_path.name}: --companion was passed, but source {source_decl.meta.id!r} "
                f"declares no companion workbook in {_declared_in(source_decl, instance_root)}"
            )
        if not explicit_companion.is_file():
            raise LoadError(f"{file_path.name}: companion workbook not found: {explicit_companion}")
        return explicit_companion

    if source_decl.companion is None:
        return None

    rel_file_parts = Path(source_decl.file).parts
    if _path_ends_with(file_path, source_decl.file):
        archive_root = file_path.parents[len(rel_file_parts) - 1]
        candidate = archive_root / source_decl.companion
        if candidate.is_file():
            return candidate

    sibling = file_path.parent / Path(source_decl.companion).name
    if sibling.is_file():
        return sibling

    raise LoadError(
        f"{file_path.name}: companion workbook {source_decl.companion!r} required by source "
        f"{source_decl.meta.id!r} was not found beside {file_path}"
    )


def resolve_election_file_all(
    cfg: ElectionsInstanceConfig,
    publisher_source: PublisherSourceConfig,
    file_path: Path,
    *,
    companion: Path | None = None,
    source_id: str | None = None,
) -> tuple[ResolvedElectionFile, ...]:
    """Match ``file_path`` against the merged declarations; allows multi-election report PDFs.

    When a single printed report PDF carries multiple distinct ``report_transcription``
    elections (e.g. county votes and municipal council seats in one volume) and
    ``source_id`` is omitted, returns all matching declarations in declaration order.
    Any other ambiguous match raises :class:`LoadError`.
    """
    candidates: list[tuple[ElectionDecl, ElectionSourceDecl]] = [
        (decl, src)
        for decl in cfg.elections
        for src in decl.sources
        if publisher_source.archive is None
        or src.archive is None
        or src.archive == publisher_source.archive
    ]

    if source_id is not None:
        matched = [(d, s) for d, s in candidates if s.meta.id == source_id]
        if not matched:
            raise InstanceConfigError(
                f"source id {source_id!r} is declared neither in the shared catalogue nor in "
                f"{cfg.root / 'elections' / 'sources.toml'} for publisher source "
                f"{publisher_source.id!r}"
            )
    else:
        resolved = file_path.resolve()
        matched = [
            (d, s)
            for d, s in candidates
            if _path_ends_with(file_path, s.file) or _path_ends_with(resolved, s.file)
        ]
        if not matched:
            matched = [(d, s) for d, s in candidates if Path(s.file).name == file_path.name]

    if not matched:
        raise LoadError(
            f"{file_path}: does not match any source declared in the shared catalogue or in "
            f"{cfg.root / 'elections' / 'sources.toml'} for source {publisher_source.id!r}"
        )
    if len(matched) > 1 and not all(
        get_format(s.format).allow_shared_source_file for _, s in matched
    ):
        raise _ambiguous_file_error(file_path, [s for _, s in matched], cfg.root)

    out: list[ResolvedElectionFile] = []
    for decl, source_decl in matched:
        companion_path = _resolve_companion_path(
            file_path,
            source_decl,
            explicit_companion=companion,
            instance_root=cfg.root,
        )
        transcription_path = (
            cfg.root / "elections" / source_decl.transcription
            if source_decl.transcription is not None
            else None
        )
        out.append(
            ResolvedElectionFile(
                publisher_source=publisher_source,
                election_decl=decl,
                source_decl=source_decl,
                file_path=file_path,
                companion_path=companion_path,
                transcription_path=transcription_path,
            )
        )
    return tuple(out)


def resolve_election_file(
    cfg: ElectionsInstanceConfig,
    publisher_source: PublisherSourceConfig,
    file_path: Path,
    *,
    companion: Path | None = None,
    source_id: str | None = None,
) -> ResolvedElectionFile:
    """Match ``file_path`` against the merged declarations for ``publisher_source``.

    Matches by explicit ``source_id`` when given, otherwise by archive-relative
    path suffix (and unique filename fallback) filtered by
    ``publisher_source.archive`` when declared.
    """
    matched = resolve_election_file_all(
        cfg,
        publisher_source,
        file_path,
        companion=companion,
        source_id=source_id,
    )
    if len(matched) > 1:
        raise _ambiguous_file_error(file_path, [item.source_decl for item in matched], cfg.root)
    return matched[0]


__all__ = [
    "PublisherSourceConfig",
    "ResolvedElectionFile",
    "default_reader_label",
    "load_publisher_source",
    "resolve_election_file",
    "resolve_election_file_all",
]
