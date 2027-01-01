"""Shared election source catalogue loader and publisher lookup.

Reads official election declarations, accepted check differences and publisher
files organized by coverage under ``packages/wahlen/src/wahlen/data/catalogue/``:

- ``country/`` — nationwide files, accepted checks and publishers.
- ``states/<two-digit-key>/`` — statewide files, accepted checks and publishers.

Knows no municipality, state, party or year.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from malenter.instance import (
    AreaConfig,
    InstanceConfigError,
    SourceHeader,
    field_error,
    optional_non_empty_str,
    parse_source_header,
    read_toml,
    reject_unknown_keys,
    require_non_empty_str,
)
from wahlen._sources_parse import (
    CheckExclusion,
    ElectionDecl,
    election_sort_key,
    parse_catalogue_elections_file,
    parse_checks_file,
)
from wahlen.checks import AcceptedCheck

_STATE_KEY_RE = re.compile(r"^\d{2}$")
_SKIPPED_ENTRY_KEYS = frozenset({"path", "skip_reason"})


def default_catalogue_dir() -> Path:
    """Return the shipped source catalogue directory inside ``packages/wahlen``."""
    return Path(__file__).resolve().parent / "data" / "catalogue"


@dataclass(frozen=True)
class PublisherFileDecl:
    """Validated publisher declaration from a catalogue or instance ``sources/`` TOML."""

    toml_path: Path
    header: SourceHeader
    archive: str | None
    order: int | None
    skipped: tuple[tuple[str, str], ...]
    coverage: str  # "country", "state", or "instance"
    state_key: str | None = None

    @property
    def id(self) -> str:
        """Stable source identifier written to ``core.source.id``."""
        return self.header.id


@dataclass(frozen=True)
class CatalogueSection:
    """Elections, accepted checks and publishers for one coverage area."""

    coverage: str
    state_key: str | None
    elections: tuple[ElectionDecl, ...]
    election_paths: Mapping[str, Path]
    source_paths: Mapping[str, Path]
    accepted_checks: tuple[AcceptedCheck, ...]
    check_paths: Mapping[tuple[str, str], Path]
    publishers: tuple[PublisherFileDecl, ...]


@dataclass(frozen=True)
class SourceCatalogue:
    """Complete parsed election catalogue (country plus all available states)."""

    root: Path
    country: CatalogueSection
    states: Mapping[str, CatalogueSection]


def _parse_skipped_entries(
    load_tbl: Mapping[str, Any],
    toml_path: Path,
    *,
    forbid_load_documents: bool,
) -> tuple[tuple[str, str], ...]:
    if forbid_load_documents and "documents" in load_tbl:
        raise field_error(
            toml_path,
            "load.documents",
            "must not repeat election files here (declare loaded files in the catalogue or "
            "elections/sources.toml, and intentionally skipped archive files under [[load.skipped]])",
        )
    raw_skipped = load_tbl.get("skipped", [])
    if not isinstance(raw_skipped, list):
        raise field_error(toml_path, "load.skipped", "must be a list of tables")
    entries: list[tuple[str, str]] = []
    seen_paths: set[str] = set()
    for idx, item in enumerate(raw_skipped):
        prefix = f"load.skipped[{idx}]"
        if not isinstance(item, Mapping):
            raise field_error(toml_path, prefix, "must be a table")
        reject_unknown_keys(item, _SKIPPED_ENTRY_KEYS, toml_path, prefix)
        rel_path = require_non_empty_str(item, "path", toml_path, f"{prefix}.path")
        reason = require_non_empty_str(item, "skip_reason", toml_path, f"{prefix}.skip_reason")
        if rel_path in seen_paths:
            raise field_error(toml_path, f"{prefix}.path", f"duplicate skipped path {rel_path!r}")
        seen_paths.add(rel_path)
        entries.append((rel_path, reason))
    return tuple(entries)


def parse_publisher_toml(
    toml_path: Path,
    *,
    coverage: str,
    state_key: str | None = None,
    require_archive: bool = False,
    require_order: bool = False,
    forbid_load_documents: bool = False,
) -> PublisherFileDecl:
    """Parse and validate one elections publisher TOML file."""
    raw = read_toml(toml_path)
    header = parse_source_header(raw, toml_path, dataset_id="wahlen")
    load_tbl = raw.get("load")
    archive: str | None = None
    order: int | None = None
    skipped: tuple[tuple[str, str], ...] = ()
    if load_tbl is not None:
        if not isinstance(load_tbl, Mapping):
            raise field_error(toml_path, "load", "must be a table")
        archive = optional_non_empty_str(load_tbl, "archive", toml_path, "load.archive")
        raw_order = load_tbl.get("order")
        if raw_order is not None:
            if isinstance(raw_order, bool) or not isinstance(raw_order, int) or raw_order <= 0:
                raise field_error(
                    toml_path, "load.order", f"must be a positive integer, got {raw_order!r}"
                )
            order = raw_order
        skipped = _parse_skipped_entries(
            load_tbl, toml_path, forbid_load_documents=forbid_load_documents
        )
    if require_archive and archive is None:
        raise field_error(toml_path, "load.archive", "is required for a publisher source")
    if require_order and order is None:
        raise field_error(toml_path, "load.order", "is required for a publisher source")
    return PublisherFileDecl(
        toml_path=toml_path,
        header=header,
        archive=archive,
        order=order,
        skipped=skipped,
        coverage=coverage,
        state_key=state_key,
    )


def _load_section(
    section_dir: Path,
    *,
    coverage: str,
    state_key: str | None,
) -> CatalogueSection:
    if not section_dir.is_dir():
        return CatalogueSection(
            coverage=coverage,
            state_key=state_key,
            elections=(),
            election_paths={},
            source_paths={},
            accepted_checks=(),
            check_paths={},
            publishers=(),
        )

    elections: list[ElectionDecl] = []
    election_paths: dict[str, Path] = {}
    source_paths: dict[str, Path] = {}

    for toml_path in sorted(section_dir.glob("elections*.toml")):
        for decl in parse_catalogue_elections_file(toml_path):
            if decl.slug in election_paths:
                raise field_error(
                    toml_path,
                    "election.slug",
                    f"duplicate election slug {decl.slug!r} "
                    f"(already declared in {election_paths[decl.slug]})",
                )
            election_paths[decl.slug] = toml_path
            for src in decl.sources:
                if src.meta.id in source_paths:
                    raise field_error(
                        toml_path,
                        "election.source.id",
                        f"duplicate source id {src.meta.id!r} "
                        f"(already declared in {source_paths[src.meta.id]})",
                    )
                source_paths[src.meta.id] = toml_path
            elections.append(decl)

    checks_path = section_dir / "checks.toml"
    accepted_checks, _ = parse_checks_file(checks_path, allow_without=False)
    check_paths = {(acc.election, acc.check): checks_path for acc in accepted_checks}

    publishers_dir = section_dir / "publishers"
    publishers: list[PublisherFileDecl] = []
    seen_pub_ids: dict[str, Path] = {}
    if publishers_dir.is_dir():
        for pub_path in sorted(publishers_dir.glob("*.toml")):
            pub = parse_publisher_toml(
                pub_path,
                coverage=coverage,
                state_key=state_key,
                require_archive=True,
                require_order=True,
                forbid_load_documents=True,
            )
            if pub.id in seen_pub_ids:
                raise field_error(
                    pub_path,
                    "id",
                    f"duplicate publisher id {pub.id!r} (already declared in {seen_pub_ids[pub.id]})",
                )
            seen_pub_ids[pub.id] = pub_path
            publishers.append(pub)

    return CatalogueSection(
        coverage=coverage,
        state_key=state_key,
        elections=tuple(sorted(elections, key=election_sort_key)),
        election_paths=election_paths,
        source_paths=source_paths,
        accepted_checks=accepted_checks,
        check_paths=check_paths,
        publishers=tuple(publishers),
    )


def load_catalogue(catalogue_dir: Path | None = None) -> SourceCatalogue:
    """Load and validate a source catalogue (defaults to the shipped package catalogue)."""
    root = default_catalogue_dir() if catalogue_dir is None else catalogue_dir
    country = _load_section(root / "country", coverage="country", state_key=None)

    seen_source_ids: dict[str, Path] = dict(country.source_paths)
    seen_pub_ids: dict[str, Path] = {p.id: p.toml_path for p in country.publishers}
    country_by_slug = {e.slug: e for e in country.elections}

    states: dict[str, CatalogueSection] = {}
    states_root = root / "states"
    if states_root.is_dir():
        for child in sorted(states_root.iterdir()):
            if not child.is_dir():
                continue
            if not _STATE_KEY_RE.fullmatch(child.name):
                raise InstanceConfigError(
                    f"{child}: state catalogue folder name must be a 2-digit state key, "
                    f"got {child.name!r}"
                )
            sec = _load_section(child, coverage="state", state_key=child.name)
            for decl in sec.elections:
                decl_path = sec.election_paths[decl.slug]
                if decl.slug in country_by_slug:
                    c_decl = country_by_slug[decl.slug]
                    if decl.kind != c_decl.kind:
                        raise field_error(
                            decl_path,
                            "election.kind",
                            f"election {decl.slug!r} disagrees with country catalogue "
                            f"({decl.kind!r} vs {c_decl.kind!r})",
                        )
                    if decl.election_date != c_decl.election_date:
                        raise field_error(
                            decl_path,
                            "election.date",
                            f"election {decl.slug!r} disagrees with country catalogue "
                            f"({decl.election_date.isoformat()} vs {c_decl.election_date.isoformat()})",
                        )
                    if decl.round != c_decl.round:
                        raise field_error(
                            decl_path,
                            "election.round",
                            f"election {decl.slug!r} disagrees with country catalogue "
                            f"({decl.round} vs {c_decl.round})",
                        )
                for src in decl.sources:
                    if src.meta.id in seen_source_ids:
                        raise field_error(
                            decl_path,
                            "election.source.id",
                            f"duplicate source id {src.meta.id!r} "
                            f"(already declared in {seen_source_ids[src.meta.id]})",
                        )
                    seen_source_ids[src.meta.id] = decl_path
            for pub in sec.publishers:
                if pub.id in seen_pub_ids:
                    raise field_error(
                        pub.toml_path,
                        "id",
                        f"duplicate publisher id {pub.id!r} "
                        f"(already declared in {seen_pub_ids[pub.id]})",
                    )
                seen_pub_ids[pub.id] = pub.toml_path
            states[child.name] = sec

    return SourceCatalogue(root=root, country=country, states=states)


def list_applicable_publishers(
    area: AreaConfig,
    *,
    instance_dir: Path,
    catalogue_dir: Path | None = None,
    forbid_instance_load_documents: bool = False,
) -> tuple[PublisherFileDecl, ...]:
    """Return every country, relevant-state and instance ``wahlen`` publisher declaration."""
    catalogue = load_catalogue(catalogue_dir)
    by_id: dict[str, PublisherFileDecl] = {}
    for pub in catalogue.country.publishers:
        by_id[pub.id] = pub
    state_keys = sorted({area.ars[:2], *(fk.ars[:2] for fk in area.former_keys)})
    for state_key in state_keys:
        sec = catalogue.states.get(state_key)
        if sec is None:
            continue
        for pub in sec.publishers:
            by_id[pub.id] = pub

    sources_dir = instance_dir / "sources"
    if sources_dir.is_dir():
        for toml_path in sorted(sources_dir.glob("*.toml")):
            raw: Mapping[str, Any] = read_toml(toml_path)
            if raw.get("dataset") != "wahlen":
                continue
            pub = parse_publisher_toml(
                toml_path,
                coverage="instance",
                forbid_load_documents=forbid_instance_load_documents,
            )
            if pub.id in by_id:
                raise field_error(
                    toml_path,
                    "id",
                    f"duplicate publisher id {pub.id!r} "
                    f"(already declared in catalogue at {by_id[pub.id].toml_path})",
                )
            by_id[pub.id] = pub

    return tuple(sorted(by_id.values(), key=lambda p: (p.order is None, p.order or 0, p.id)))


__all__ = [
    "CatalogueSection",
    "CheckExclusion",
    "PublisherFileDecl",
    "SourceCatalogue",
    "default_catalogue_dir",
    "list_applicable_publishers",
    "load_catalogue",
    "parse_publisher_toml",
]
