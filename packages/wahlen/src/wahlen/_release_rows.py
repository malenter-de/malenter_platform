"""Row preparation, validation and licence rendering helpers for ``wahlen.release``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from election_files import ElectionKind
from malenter.freeze import is_valid_uri
from malenter.release import (
    DEFAULT_PROJECT_NAME,
    ReleaseError,
    SourceRow,
)
from malenter.release import (
    render_license_text as _render_shared_license_text,
)
from wahlen._load_db import _place_comparability_for
from wahlen._release_spec import DATASET_ID, normalize_printed_share
from wahlen.aggregate import active_positions_map
from wahlen.answers import _ELECTION_KIND_ORDER
from wahlen.answers_records import split_coming_elections
from wahlen.council import CouncilConfig
from wahlen.instance import ElectionsInstanceConfig
from wahlen.math_rules import gap_between
from wahlen.model import ElectionInput, GapDef
from wahlen.parties import PartyMappingError
from wahlen.places import PlaceAssignmentError, resolve_election_places
from wahlen.records import ComingConfig, ComingElection


@dataclass(frozen=True)
class PublisherLicenseSummary:
    """Per-publisher attribution and licence summary collected for ``LICENSE.txt`` and manifest."""

    source_id: str
    title: str
    publisher: str
    address: str
    core_licence: str | None
    terms: str | None
    file_licences: tuple[str, ...]
    has_unstated_file_licence: bool
    file_count: int

    def to_manifest_dict(self) -> dict[str, Any]:
        """Serialise publisher source summary for ``manifest.json``."""
        return {
            "id": self.source_id,
            "title": self.title,
            "publisher": self.publisher,
            "address": self.address,
            "licence": self.core_licence,
            "file_licences": list(self.file_licences),
            "file_count": self.file_count,
        }


def utc_date(value: Any) -> date:
    """Convert a ``datetime`` or ``date`` to its UTC calendar ``date``."""
    if isinstance(value, datetime):
        return value.astimezone(UTC).date() if value.tzinfo is not None else value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def build_unit_keys(unit_rows: Sequence[Sequence[Any]]) -> dict[int, str]:
    """Assign deterministic natural ``unit_key`` per ``wahlen.unit.id``."""
    unit_keys: dict[int, str] = {}
    used_per_election: dict[str, set[str]] = {}
    total_counts: dict[str, int] = {}

    for row in unit_rows:
        uid = int(row[0])
        ars = str(row[1]).strip()
        slug = str(row[2])
        area_key = str(row[3])
        kind = str(row[6])
        seen = used_per_election.setdefault(slug, set())

        if kind == "total":
            count = total_counts.get(slug, 0) + 1
            total_counts[slug] = count
            candidate = f"{ars}:{slug}:total" if count == 1 else f"{ars}:{slug}:total:{count}"
        else:
            candidate = area_key
            if candidate in seen:
                suffix = 2
                while f"{candidate}:{suffix}" in seen:
                    suffix += 1
                candidate = f"{candidate}:{suffix}"

        seen.add(candidate)
        unit_keys[uid] = candidate
    return unit_keys


def collect_publisher_sources(
    source_rows: Sequence[Sequence[Any]],
) -> tuple[tuple[SourceRow, ...], tuple[PublisherLicenseSummary, ...]]:
    """Validate source URLs and build ``published.source`` rows + per-publisher summaries."""
    meta_by_core_id: dict[str, tuple[str, str, str, str | None, str | None]] = {}
    file_licences_by_core: dict[str, set[str]] = {}
    unstated_by_core: dict[str, bool] = {}
    counts_by_core: dict[str, int] = {}

    for row in source_rows:
        source_key = str(row[2]).strip()
        core_id = str(row[3]).strip()
        publisher = str(row[5]).strip()
        official_url = str(row[7]).strip()
        file_licence = None if row[10] is None else str(row[10]).strip() or None
        core_title = str(row[15]).strip()
        core_address = str(row[16]).strip()
        core_licence = None if row[17] is None else str(row[17]).strip() or None
        core_terms = None if row[18] is None else str(row[18]).strip() or None

        if not is_valid_uri(official_url):
            raise ReleaseError(
                f"Source {source_key!r} official_url {official_url!r} is not a valid URI."
            )
        if not core_address or not is_valid_uri(core_address):
            raise ReleaseError(
                f"Publisher source {core_id!r} address {core_address!r} is not a valid URI."
            )
        if not core_title or not publisher:
            raise ReleaseError(f"Publisher source {core_id!r} has empty title or publisher.")

        if file_licence == "other-open" and core_terms is None:
            raise ReleaseError(
                f"Source {source_key!r} (publisher {core_id!r}) states licence='other-open' "
                "without declared terms on core.source; declare explicit terms before releasing."
            )
        if file_licence is None and core_licence is None and core_terms is None:
            raise ReleaseError(
                f"Source {source_key!r} (publisher {core_id!r}) has neither a declared licence "
                "nor declared terms; declare licence or terms before releasing."
            )

        entry = (core_title, publisher, core_address, core_licence, core_terms)
        existing = meta_by_core_id.get(core_id)
        if existing is not None and existing != entry:
            raise ReleaseError(f"Conflicting core.source metadata for {core_id!r}.")
        meta_by_core_id[core_id] = entry

        counts_by_core[core_id] = counts_by_core.get(core_id, 0) + 1
        lic_set = file_licences_by_core.setdefault(core_id, set())
        if file_licence is not None:
            lic_set.add(file_licence)
        else:
            unstated_by_core[core_id] = True

    pub_source_rows: list[SourceRow] = []
    summaries: list[PublisherLicenseSummary] = []
    for core_id in sorted(meta_by_core_id):
        title, publisher, address, core_licence, core_terms = meta_by_core_id[core_id]
        pub_source_rows.append(
            SourceRow(
                source_id=core_id,
                title=title,
                publisher=publisher,
                address=address,
                licence=core_licence,
            )
        )
        summaries.append(
            PublisherLicenseSummary(
                source_id=core_id,
                title=title,
                publisher=publisher,
                address=address,
                core_licence=core_licence,
                terms=core_terms,
                file_licences=tuple(sorted(file_licences_by_core.get(core_id, ()))),
                has_unstated_file_licence=unstated_by_core.get(core_id, False),
                file_count=counts_by_core[core_id],
            )
        )
    return tuple(pub_source_rows), tuple(summaries)


def verify_stored_checks_passed(check_rows: Sequence[Sequence[Any]]) -> None:
    """Refuse to release any reading carrying an unaccepted failed check in ``wahlen.check``."""
    blocking: list[str] = []
    for row in check_rows:
        slug, source_id, name, _passed, status, accepted, _reason, note = (
            str(row[1]),
            str(row[2]),
            str(row[3]),
            row[4],
            str(row[5]),
            bool(row[6]),
            row[7],
            row[8],
        )
        if status == "failed" and not accepted:
            detail = f": {note}" if note else ""
            blocking.append(f"{slug} ({source_id}) {name}{detail}")
    if blocking:
        raise ReleaseError(
            "Cannot release elections with unaccepted failed check(s): " + "; ".join(blocking)
        )


def _describe_licence_terms(summary: PublisherLicenseSummary) -> str:
    parts: list[str] = []
    seen_lics: list[str] = []
    if summary.core_licence:
        seen_lics.append(summary.core_licence)
    for lic in summary.file_licences:
        if lic not in seen_lics:
            seen_lics.append(lic)

    for lic in seen_lics:
        if lic == "other-open":
            continue
        if lic == "DL-DE-BY-2.0":
            parts.append("DL-DE-BY-2.0 (Datenlizenz Deutschland – Namensnennung 2.0)")
        elif lic == "CC-BY-4.0":
            parts.append("CC-BY-4.0 (Creative Commons Attribution 4.0 International)")
        else:
            parts.append(lic)
    if summary.terms:
        parts.append(summary.terms)
    if not parts:
        raise ReleaseError(
            f"Publisher source {summary.source_id!r} has neither declared licence nor terms."
        )
    return "; ".join(parts)


def render_wahlen_license(
    *,
    label: str,
    licence: str,
    area_name: str,
    ars: str,
    publishers: Sequence[PublisherLicenseSummary],
    project_name: str | None = None,
    files: Sequence[str] = (),
) -> str:
    """Render ``LICENSE.txt`` with per-source terms and attribution."""
    if not publishers:
        raise ReleaseError("Cannot render LICENSE.txt without at least one publisher source.")
    project_label = project_name or DEFAULT_PROJECT_NAME
    lines = ["Sources and terms per publisher:"]
    for pub in publishers:
        terms = _describe_licence_terms(pub)
        lines.append(f"   - {pub.publisher}, {pub.title} ({pub.address}) — {terms}.")
    lines.append(
        "   Each row in sources.csv records the publisher's official URL, SHA-256, retrieval date,"
    )
    lines.append(
        "   licence and channel of the archived file; original files are not redistributed."
    )
    citations = "; ".join(f"{pub.publisher} — {pub.title}" for pub in publishers)
    return _render_shared_license_text(
        dataset_id=DATASET_ID,
        label=label,
        licence=licence,
        source_credit="\n".join(lines),
        processor_credit=(
            f"Structured, checked and released by: {project_label} for {area_name} (ARS {ars})."
        ),
        suggested_attribution=(
            f"Official election results: {citations}; "
            f"structured dataset released by {project_label}, release {label}."
        ),
        files=files,
    )


def build_gap_rows(
    release_id: int,
    ars: str,
    gaps: Sequence[GapDef],
) -> list[tuple[Any, ...]]:
    """Build deterministic ``published.wahlen_gap`` insert rows from checked ``gaps.toml``."""
    ordered = sorted(gaps, key=lambda g: (g.from_date, g.kind, g.to_date, g.missing, g.note.de))
    return [
        (release_id, ars, idx, g.kind, g.from_date, g.to_date, g.missing, g.note.de, g.note.en)
        for idx, g in enumerate(ordered, start=1)
    ]


def build_date_rows(
    release_id: int,
    ars: str,
    coming: ComingConfig | None,
    *,
    as_of: date,
) -> tuple[list[tuple[Any, ...]], tuple[ComingElection, ...]]:
    """Build ``published.wahlen_date`` rows from checked ``coming.toml``, omitting due dates."""
    if coming is None:
        return [], ()
    active, omitted = split_coming_elections(coming, as_of, kind_order=_ELECTION_KIND_ORDER)
    rows = [
        (
            release_id,
            ars,
            idx,
            item.kind,
            item.title.de,
            item.title.en,
            item.certainty,
            item.year,
            item.when.de,
            item.when.en,
            item.from_date,
            item.to_date,
            None if item.note is None else item.note.de,
            None if item.note is None else item.note.en,
            item.source_url,
            item.checked_on,
        )
        for idx, item in enumerate(active, start=1)
    ]
    return rows, omitted


def build_council_rows(
    release_id: int,
    ars: str,
    council: CouncilConfig | None,
) -> list[tuple[Any, ...]]:
    """Build ``published.wahlen_council`` rows from checked ``council.toml`` (public office only)."""
    if council is None:
        return []
    party_by_group: Mapping[str, str | None] = {g.name: g.party_key for g in council.seats.groups}
    return [
        (
            release_id,
            ars,
            idx,
            council.election,
            council.as_of,
            m.group,
            party_by_group.get(m.group),
            m.name,
            None if m.role is None else m.role.de,
            None if m.role is None else m.role.en,
            m.since,
            m.since_url,
            m.profile_url,
            council.source_url,
        )
        for idx, m in enumerate(council.members, start=1)
    ]


def to_published_vote_row(
    release_id: int,
    row: Sequence[Any],
    unit_keys: Mapping[int, str],
) -> tuple[Any, ...]:
    """Convert one loaded ``wahlen.vote`` query row into a ``published.wahlen_vote`` tuple."""
    return (
        release_id,
        str(row[1]).strip(),
        str(row[2]),
        unit_keys[int(row[0])],
        str(row[3]),
        int(row[4]),
        int(row[5]),
        None if row[6] is None else int(row[6]),
        normalize_printed_share(row[7]),
        None if row[8] is None else str(row[8]),
    )


def verify_loaded_matches_instance(
    *,
    cfg: ElectionsInstanceConfig,
    inputs: Sequence[ElectionInput],
    loaded_by_table: Mapping[str, Sequence[Sequence[Any]]],
) -> None:
    """Refuse release when load-time DB links/places/parties disagree with current instance TOML."""
    # 1. Declared places (slug, name, position) must match loaded wahlen.place rows.
    expected_places = [(p.slug, p.name, pos) for pos, p in enumerate(cfg.places.places, start=1)]
    stored_places = [(str(r[1]), str(r[3]), int(r[4])) for r in loaded_by_table["places"]]
    if stored_places != expected_places:
        raise ReleaseError(
            "Stored places in database disagree with current places.toml "
            f"(stored={stored_places!r}, current={expected_places!r}); "
            "reload elections before releasing."
        )

    # 2. Predecessor links (runs_after_slug) must match current gaps.toml and declared elections.
    expected_prev_by_slug: dict[str, tuple[int, str, date] | None] = {}
    by_kind: dict[ElectionKind, list[ElectionInput]] = {}
    for inp in inputs:
        by_kind.setdefault(inp.kind, []).append(inp)
    for kind, group in by_kind.items():
        ordered = sorted(group, key=lambda e: (e.election_date, e.round, e.slug))
        prev_entry: tuple[int, str, date] | None = None
        for idx, inp in enumerate(ordered, start=1):
            if (
                prev_entry is not None
                and gap_between(cfg.gaps, kind, prev_entry[2], inp.election_date, place_level=False)
                is None
            ):
                expected_prev_by_slug[inp.slug] = prev_entry
            else:
                expected_prev_by_slug[inp.slug] = None
            prev_entry = (idx, inp.slug, inp.election_date)

    for row in loaded_by_table["elections"]:
        slug = str(row[1])
        stored_prev = None if row[9] is None else str(row[9])
        exp_prev_entry = expected_prev_by_slug.get(slug)
        exp_prev = None if exp_prev_entry is None else exp_prev_entry[1]
        if stored_prev != exp_prev:
            raise ReleaseError(
                f"Election {slug!r} stored predecessor {stored_prev!r} disagrees with current "
                f"sources.toml/gaps.toml ({exp_prev!r}); reload {slug!r} before releasing."
            )

    # 3. Unit-to-place assignments, comparability and evidence must match current places.toml.
    units_by_slug: dict[str, dict[str, tuple[Any, ...]]] = {}
    for row in loaded_by_table["units"]:
        slug = str(row[2])
        is_total = bool(row[5])
        if is_total:
            continue
        source_ref = str(row[16])
        units_by_slug.setdefault(slug, {})[source_ref] = (
            None if row[10] is None else str(row[10]),
            None if row[11] is None else bool(row[11]),
            None if row[12] is None else str(row[12]),
            None if row[13] is None else str(row[13]),
            None if row[14] is None else str(row[14]),
            None if row[15] is None else str(row[15]),
        )

    for inp in inputs:
        try:
            resolution = resolve_election_places(inp, cfg.places)
        except PlaceAssignmentError as exc:
            raise ReleaseError(
                f"Election {inp.slug!r} cannot be matched against current places.toml ({exc}); "
                f"reload {inp.slug!r} before releasing."
            ) from exc
        expected_by_ref: dict[str, tuple[Any, ...]] = {}
        prev_entry = expected_prev_by_slug.get(inp.slug)
        for rp in resolution.places:
            comp, br_de, br_en = _place_comparability_for(
                rp.place, rp.period_index, inp.slug, inp.election_date, prev_entry
            )
            val = (rp.place.slug, comp, br_de, br_en, rp.period.evidence.de, rp.period.evidence.en)
            for unit in rp.units:
                expected_by_ref[unit.source_ref] = val
        stored_map = units_by_slug.get(inp.slug, {})
        for unit in inp.units:
            exp_val = expected_by_ref.get(unit.source_ref, (None, None, None, None, None, None))
            got_val = stored_map.get(unit.source_ref, (None, None, None, None, None, None))
            if got_val != exp_val:
                raise ReleaseError(
                    f"Election {inp.slug!r} unit {unit.number or unit.source_ref!r} stored place "
                    f"assignment {got_val[0]!r} (comparable={got_val[1]!r}) disagrees with current "
                    f"places.toml ({exp_val[0]!r}, comparable={exp_val[1]!r}); "
                    f"reload {inp.slug!r} before releasing."
                )

    # 4. Option party mappings must match current parties.toml.
    opts_by_slug: dict[str, dict[tuple[str, int, int], tuple[Any, ...]]] = {}
    for row in loaded_by_table["options"]:
        slug = str(row[1])
        key = (str(row[2]), int(row[3]), int(row[7]))
        opts_by_slug.setdefault(slug, {})[key] = (
            None if row[12] is None else str(row[12]),
            None if row[13] is None else str(row[13]),
            None if row[14] is None else str(row[14]),
            None if row[15] is None else str(row[15]),
            None if row[16] is None else str(row[16]),
        )

    for inp in inputs:
        try:
            mapped = cfg.parties.map_contests(
                inp.contests,
                election=inp.slug,
                active_positions=active_positions_map(inp),
            )
        except PartyMappingError as exc:
            raise ReleaseError(
                f"Election {inp.slug!r} party mapping disagrees with current parties.toml ({exc}); "
                f"reload {inp.slug!r} before releasing."
            ) from exc
        stored_opts = opts_by_slug.get(inp.slug, {})
        for opt_key, pkey in mapped.items():
            ident = cfg.parties.parties_by_key.get(pkey) if pkey is not None else None
            exp_party = (
                (ident.key, ident.name, ident.short_name, ident.kind, ident.successor_of)
                if ident is not None
                else (None, None, None, None, None)
            )
            got_party = stored_opts.get(opt_key, (None, None, None, None, None))
            if got_party != exp_party:
                raise ReleaseError(
                    f"Election {inp.slug!r} option {opt_key} stored party {got_party[0]!r} "
                    f"disagrees with current parties.toml ({exp_party[0]!r}); "
                    f"reload {inp.slug!r} before releasing."
                )
