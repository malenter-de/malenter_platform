"""Row preparation, validation and licence rendering helpers for ``wahlen.release``."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from malenter.freeze import is_valid_uri
from malenter.release import (
    DEFAULT_PROJECT_NAME,
    ReleaseError,
    SourceRow,
)
from malenter.release import (
    render_license_text as _render_shared_license_text,
)
from wahlen._release_spec import DATASET_ID, normalize_printed_share
from wahlen.answers import _ELECTION_KIND_ORDER
from wahlen.answers_records import split_coming_elections
from wahlen.council import CouncilConfig
from wahlen.model import GapDef
from wahlen.records import ComingConfig, ComingElection

_LOG = logging.getLogger(__name__)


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
    part_counts: dict[str, int] = {}

    for row in unit_rows:
        uid = int(row[0])
        ars = str(row[1]).strip()
        slug = str(row[2])
        area_key = str(row[3])
        kind = str(row[6])
        prints_municipality = bool(row[5]) and not str(row[8] or "").strip()
        seen = used_per_election.setdefault(slug, set())

        if kind == "total" or prints_municipality:
            count = total_counts.get(slug, 0) + 1
            total_counts[slug] = count
            candidate = f"{ars}:{slug}:total" if count == 1 else f"{ars}:{slug}:total:{count}"
        elif kind == "municipality_part":
            count = part_counts.get(slug, 0) + 1
            part_counts[slug] = count
            candidate = f"{ars}:{slug}:part:{count}"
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

        if file_licence in ("other-open", "other-closed") and core_terms is None:
            raise ReleaseError(
                f"Source {source_key!r} (publisher {core_id!r}) states licence={file_licence!r} "
                "without declared terms in core.source; declare terms in "
                f"sources/{core_id}.toml and reload with `just wahlen-load` before releasing."
            )
        if file_licence is None and core_licence is None and core_terms is None:
            raise ReleaseError(
                f"Source {source_key!r} (publisher {core_id!r}) has neither a declared licence "
                f"nor declared terms in core.source; declare licence or terms in "
                f"sources/{core_id}.toml and reload with `just wahlen-load` before releasing."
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
        if lic in ("other-open", "other-closed"):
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
            f"Publisher source {summary.source_id!r} has neither declared licence nor terms "
            "in core.source; declare terms and reload with `just wahlen-load` before releasing."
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
        terms = _describe_licence_terms(pub).rstrip(".")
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
    ordered = sorted(
        gaps,
        key=lambda g: (g.from_date, g.kind, g.to_date, g.missing, g.contest or "", g.note.de),
    )
    return [
        (
            release_id,
            ars,
            idx,
            g.kind,
            g.from_date,
            g.to_date,
            g.missing,
            g.note.de,
            g.note.en,
            g.contest,
        )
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


def build_reference_rows(
    release_id: int,
    prepared_data: Any,
) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    """Build ``published.wahlen_reference_turnout`` and ``published.wahlen_reference`` rows."""
    turnout_rows: list[tuple[Any, ...]] = []
    option_rows: list[tuple[Any, ...]] = []
    for pe in prepared_data.elections:
        slug = pe.election.slug
        for ref in pe.references:
            for rc in (*ref.result_contests, *ref.ballot_box_contests, *ref.postal_contests):
                turnout_rows.append(
                    (
                        release_id,
                        ref.area.level,
                        ref.area.key,
                        ref.area.name.de,
                        ref.area.name.en,
                        slug,
                        rc.kind,
                        rc.position,
                        rc.basis,
                        rc.districts,
                        rc.turnout["entitled"],
                        rc.turnout["with_card"],
                        rc.turnout["voters"],
                        rc.voters_with_card,
                        rc.turnout["invalid"],
                        rc.turnout["valid"],
                        ref.source_id,
                        ref.sha256,
                        None if ref.reason is None else ref.reason.de,
                        None if ref.reason is None else ref.reason.en,
                    )
                )
                for idx, opt in enumerate(rc.options, start=1):
                    option_rows.append(
                        (
                            release_id,
                            ref.area.key,
                            slug,
                            rc.kind,
                            rc.position,
                            rc.basis,
                            idx,
                            opt.party_key,
                            opt.alliance_key,
                            opt.printed_short,
                            opt.votes,
                        )
                    )
    return turnout_rows, option_rows


def build_council_backfilled_seat_rows(
    release_id: int,
    ars: str,
    prepared_data: Any,
    active_options: Sequence[Sequence[Any]],
    existing_seat_slugs: frozenset[str],
) -> list[tuple[Any, ...]]:
    """Build ``published.wahlen_seat`` rows for seats supplied by a second source or ``council.toml``."""
    opt_positions_by_slug: dict[str, dict[tuple[str, int], set[int]]] = {}
    for r in active_options:
        slug, c_kind, c_pos, opt_pos = str(r[1]), str(r[2]), int(r[3]), int(r[7])
        opt_positions_by_slug.setdefault(slug, {}).setdefault((c_kind, c_pos), set()).add(opt_pos)

    rows: list[tuple[Any, ...]] = []
    for pe in prepared_data.elections:
        slug = pe.election.slug
        if pe.seats is None or slug in existing_seat_slugs:
            continue
        lead_agg = next((c for c in pe.result_contests if c.leads), None)
        if lead_agg is None:
            continue
        c_kind, c_pos = lead_agg.contest.kind, lead_agg.contest.position
        valid_positions = opt_positions_by_slug.get(slug, {}).get((c_kind, c_pos), set())
        if not valid_positions:
            continue
        pos_by_party = {
            opt.party_key: opt.option.position
            for opt in lead_agg.options
            if opt.party_key is not None and opt.option.position in valid_positions
        }
        pos_by_name: dict[str, int | None] = {}
        for opt in lead_agg.options:
            if opt.option.position not in valid_positions:
                continue
            labels = {opt.option.printed_name.strip().casefold()}
            if opt.option.printed_short:
                labels.add(opt.option.printed_short.strip().casefold())
            for lbl in labels:
                if lbl in pos_by_name and pos_by_name[lbl] != opt.option.position:
                    pos_by_name[lbl] = None
                else:
                    pos_by_name[lbl] = opt.option.position
        from_council_toml = pe.seats.source_url is not None
        seen_pos: set[int] = set()
        election_rows: list[tuple[Any, ...]] = []
        omitted = False
        for group in pe.seats.groups:
            pos = (
                pos_by_party.get(group.party_key)
                if group.party_key is not None
                else pos_by_name.get(group.name.strip().casefold())
            )
            if pos is None:
                if not from_council_toml:
                    _LOG.warning(
                        "Omitting second-source seat rows in seats.csv for %r: "
                        "second-source seat group %r matches no single active ballot option "
                        "(for example a pooled sum group). These seats appear in "
                        "council_earlier.csv only for a term before the current council of an "
                        "instance with council.toml; otherwise only the frozen JSON answer "
                        "(api/v1/elections/%s/elections/%s.json) carries them.",
                        slug,
                        group.name,
                        ars,
                        slug,
                    )
                    omitted = True
                    break
                raise ReleaseError(
                    f"Cannot write seats.csv for {slug!r}: council.toml group {group.name!r} "
                    "matches no active ballot option; name the ballot option or set 'party' "
                    "in council.toml."
                )
            if pos in seen_pos:
                origin = "council.toml group" if from_council_toml else "second-source seat group"
                raise ReleaseError(
                    f"Cannot write seats.csv for {slug!r}: {origin} {group.name!r} "
                    f"duplicates ballot option position {pos} already matched by another group."
                )
            seen_pos.add(pos)
            election_rows.append(
                (
                    release_id,
                    ars,
                    slug,
                    c_kind,
                    c_pos,
                    pos,
                    None,
                    pe.seats.regular,
                    pe.seats.total,
                    group.seats,
                    group.direct_seats,
                    group.women,
                    group.men,
                    pe.seats.source_url,
                )
            )
        if not omitted:
            rows.extend(election_rows)
    return rows
