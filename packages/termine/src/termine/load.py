"""Transactional loader for validated ``event_feeds`` JSON readings into ``termine``.

Starts strictly from a validated ``event_feeds.Reading`` (parsed via
``reading_from_json``); never opens raw downloaded calendar files and never
calls ``read_file`` or ``read_bytes``. Reuses :func:`malenter.load.ensure_source`
and :class:`malenter.load.LoadError`.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

import psycopg

from event_feeds import EventRecord, Reading, reading_from_json
from malenter.load import LoadError, ensure_source
from termine._reconcile import handle_missing_records, reconcile_event_group
from termine._store import (
    LoadCounters,
    count_missing_coming,
    insert_run,
    load_existing_records,
    load_last_applied_fetched_at,
    upsert_source_record,
)
from termine.checks import (
    MIN_MISSING_TO_HOLD,
    CheckFinding,
    UnfoldedOccurrence,
    is_coming_occurrence,
)
from termine.identity import compute_public_id
from termine.licences import resolve_record_text
from termine.sources import CalendarSource
from termine.unfold import unfold_event_group


@dataclass(frozen=True, slots=True)
class LoadReport:
    """Summary and diagnostic findings of loading one reading into ``termine``."""

    run_id: int
    source_id: str
    fetched_at: datetime
    state: str
    held: bool
    held_reason: str | None
    records_in_reading: int
    ahead: int
    events_created: int
    events_updated: int
    occurrences_created: int
    occurrences_updated: int
    occurrences_withdrawn: int
    findings: tuple[CheckFinding, ...]


def _deduplicate_records(
    records: Sequence[EventRecord],
    *,
    source_id: str,
    findings: list[CheckFinding],
) -> list[tuple[int, EventRecord]]:
    seen: set[str] = set()
    unique: list[tuple[int, EventRecord]] = []
    for idx, rec in enumerate(records):
        if rec.key in seen:
            findings.append(
                CheckFinding(
                    code="duplicate_key",
                    source_id=source_id,
                    record_key=rec.key,
                    message="duplicate record key in reading; keeping first occurrence",
                )
            )
            continue
        seen.add(rec.key)
        unique.append((idx, rec))
    return unique


def load_reading(
    conn: psycopg.Connection[Any],
    reading: Reading,
    *,
    source: CalendarSource,
    http_status: int | None = None,
    zone: str = "Europe/Berlin",
    accept_missing: bool = False,
) -> LoadReport:
    """Load one validated ``event_feeds.Reading`` for ``source`` in one transaction.

    ``accept_missing`` is a person's word that most dates are really gone: the
    guard over missing dates is passed, the two readings 6 hours apart are not.

    Runs the non-``ok`` guard, single-date checks, >50% missing-coming-dates
    guard, series unfolding, change tracking, correction preservation and
    two-reading/6-hour withdrawal logic atomically.
    """
    findings: list[CheckFinding] = []
    counters = LoadCounters()

    with conn.transaction(), conn.cursor() as cur:
        ensure_source(cur, source)

        if reading.state != "ok":
            reason = f"reading state is {reading.state}"
            run_id = insert_run(
                cur,
                source_id=source.id,
                fetched_at=reading.fetched_at,
                state=reading.state,
                http_status=http_status,
                records=len(reading.records),
                ahead=0,
                held=True,
                held_reason=reason,
                raw_sha256=reading.sha256,
            )
            findings.append(
                CheckFinding(
                    code=f"reading_{reading.state}",
                    source_id=source.id,
                    record_key=None,
                    message=f"reading held: {reason}",
                )
            )
            return LoadReport(
                run_id=run_id,
                source_id=source.id,
                fetched_at=reading.fetched_at,
                state=reading.state,
                held=True,
                held_reason=reason,
                records_in_reading=len(reading.records),
                ahead=0,
                events_created=0,
                events_updated=0,
                occurrences_created=0,
                occurrences_updated=0,
                occurrences_withdrawn=0,
                findings=tuple(findings),
            )

        if source.lane == "direct" and source.release is None:
            reason = "direct source has no [release] check recorded"
            run_id = insert_run(
                cur,
                source_id=source.id,
                fetched_at=reading.fetched_at,
                state=reading.state,
                http_status=http_status,
                records=len(reading.records),
                ahead=0,
                held=True,
                held_reason=reason,
                raw_sha256=reading.sha256,
            )
            findings.append(
                CheckFinding(
                    code="unreleased_direct_source",
                    source_id=source.id,
                    record_key=None,
                    message=f"reading held: {reason}",
                )
            )
            return LoadReport(
                run_id=run_id,
                source_id=source.id,
                fetched_at=reading.fetched_at,
                state=reading.state,
                held=True,
                held_reason=reason,
                records_in_reading=len(reading.records),
                ahead=0,
                events_created=0,
                events_updated=0,
                occurrences_created=0,
                occurrences_updated=0,
                occurrences_withdrawn=0,
                findings=tuple(findings),
            )

        deduped_indexed = _deduplicate_records(
            reading.records, source_id=source.id, findings=findings
        )
        deduped = [rec for _idx, rec in deduped_indexed]
        effective_texts = {
            rec.key: resolve_record_text(rec, record_idx=idx, source=source, notes=reading.notes)
            for idx, rec in deduped_indexed
        }
        grouped: dict[str, list[EventRecord]] = defaultdict(list)
        for rec in deduped:
            grouped[rec.event_key].append(rec)

        unfolded_by_ek: dict[str, list[UnfoldedOccurrence]] = {}
        excluded_by_ek: dict[str, set[tuple[date, time | None]]] = {}
        incoming_coming_by_pub: dict[uuid.UUID, int] = {}
        excluded_by_pub: dict[uuid.UUID, set[tuple[date, time | None]]] = {}
        dropped_pubs: set[uuid.UUID] = set()
        incoming_ahead = 0

        for event_key, grp_records in grouped.items():
            occs, grp_findings, excluded = unfold_event_group(
                grp_records,
                source_id=source.id,
                as_of=reading.fetched_at,
                zone=zone,
            )
            findings.extend(grp_findings)
            unfolded_by_ek[event_key] = occs
            excluded_by_ek[event_key] = excluded
            pub_id = compute_public_id(source.id, event_key)
            excluded_by_pub[pub_id] = excluded
            if any(finding.drops_listed_date for finding in grp_findings):
                dropped_pubs.add(pub_id)
            group_coming = 0
            for occ in occs:
                if is_coming_occurrence(
                    occ.starts_on, occ.starts_at, as_of=reading.fetched_at, zone=zone
                ):
                    group_coming += 1
                    if occ.status in ("confirmed", "tentative"):
                        incoming_ahead += 1
            incoming_coming_by_pub[pub_id] = group_coming

        last_applied_at = load_last_applied_fetched_at(cur, source.id)
        if last_applied_at is not None and reading.fetched_at < last_applied_at:
            reason = (
                f"reading fetched_at ({reading.fetched_at.isoformat()}) is older than "
                f"last applied reading ({last_applied_at.isoformat()})"
            )
            run_id = insert_run(
                cur,
                source_id=source.id,
                fetched_at=reading.fetched_at,
                state=reading.state,
                http_status=http_status,
                records=len(reading.records),
                ahead=incoming_ahead,
                held=True,
                held_reason=reason,
                raw_sha256=reading.sha256,
            )
            findings.append(
                CheckFinding(
                    code="older_than_last_applied",
                    source_id=source.id,
                    record_key=None,
                    message=f"reading held: {reason}",
                )
            )
            return LoadReport(
                run_id=run_id,
                source_id=source.id,
                fetched_at=reading.fetched_at,
                state=reading.state,
                held=True,
                held_reason=reason,
                records_in_reading=len(reading.records),
                ahead=incoming_ahead,
                events_created=0,
                events_updated=0,
                occurrences_created=0,
                occurrences_updated=0,
                occurrences_withdrawn=0,
                findings=tuple(findings),
            )

        if reading.complete and source.lane == "direct" and not accept_missing:
            missing_coming, previous_coming = count_missing_coming(
                cur,
                source_id=source.id,
                as_of=reading.fetched_at,
                zone=zone,
                incoming_coming_by_public_id=incoming_coming_by_pub,
                excluded_by_public_id=excluded_by_pub,
                dropped_public_ids=dropped_pubs,
            )
            if missing_coming >= MIN_MISSING_TO_HOLD and missing_coming * 2 > previous_coming:
                reason = (
                    f"more than half of coming dates missing ({missing_coming}/{previous_coming})"
                )
                run_id = insert_run(
                    cur,
                    source_id=source.id,
                    fetched_at=reading.fetched_at,
                    state=reading.state,
                    http_status=http_status,
                    records=len(reading.records),
                    ahead=incoming_ahead,
                    held=True,
                    held_reason=reason,
                    raw_sha256=reading.sha256,
                )
                findings.append(
                    CheckFinding(
                        code="majority_missing",
                        source_id=source.id,
                        record_key=None,
                        message=f"reading held: {reason}",
                    )
                )
                return LoadReport(
                    run_id=run_id,
                    source_id=source.id,
                    fetched_at=reading.fetched_at,
                    state=reading.state,
                    held=True,
                    held_reason=reason,
                    records_in_reading=len(reading.records),
                    ahead=incoming_ahead,
                    events_created=0,
                    events_updated=0,
                    occurrences_created=0,
                    occurrences_updated=0,
                    occurrences_withdrawn=0,
                    findings=tuple(findings),
                )

        if not reading.complete:
            findings.append(
                CheckFinding(
                    code="incomplete_reading",
                    source_id=source.id,
                    record_key=None,
                    message="reading is partial (complete=false); missing-date withdrawal skipped",
                )
            )

        run_id = insert_run(
            cur,
            source_id=source.id,
            fetched_at=reading.fetched_at,
            state=reading.state,
            http_status=http_status,
            records=len(reading.records),
            ahead=incoming_ahead,
            held=False,
            held_reason=None,
            raw_sha256=reading.sha256,
        )

        existing_records = load_existing_records(cur, source.id)
        present_keys = {rec.key for rec in deduped}
        reconciled_events: dict[int, bool] = {}

        if source.lane == "proposal":
            for rec in deduped:
                upsert_source_record(
                    cur,
                    source_id=source.id,
                    rec=rec,
                    run_id=run_id,
                    fetched_at=reading.fetched_at,
                    existing=existing_records.get(rec.key),
                    include_text=source.texts,
                    effective_text=effective_texts.get(rec.key),
                )
            findings.append(
                CheckFinding(
                    code="proposal_lane_deferred",
                    source_id=source.id,
                    record_key=None,
                    message="source is in lane 'proposal'; records stored without direct events",
                )
            )
        else:
            for event_key, grp_records in grouped.items():
                event_id, has_uncovered_coming = reconcile_event_group(
                    cur,
                    source=source,
                    event_key=event_key,
                    records=grp_records,
                    unfolded=unfolded_by_ek[event_key],
                    excluded_slots=excluded_by_ek[event_key],
                    existing_records=existing_records,
                    run_id=run_id,
                    fetched_at=reading.fetched_at,
                    zone=zone,
                    complete=reading.complete,
                    lists_dropped_dates=(compute_public_id(source.id, event_key) in dropped_pubs),
                    counters=counters,
                    effective_texts=effective_texts,
                )
                if event_id is not None:
                    reconciled_events[event_id] = has_uncovered_coming

            if reading.complete:
                handle_missing_records(
                    cur,
                    existing_records=existing_records,
                    present_keys=present_keys,
                    reconciled_events=reconciled_events,
                    fetched_at=reading.fetched_at,
                    zone=zone,
                    counters=counters,
                )

    return LoadReport(
        run_id=run_id,
        source_id=source.id,
        fetched_at=reading.fetched_at,
        state=reading.state,
        held=False,
        held_reason=None,
        records_in_reading=len(reading.records),
        ahead=incoming_ahead,
        events_created=counters.events_created,
        events_updated=counters.events_updated,
        occurrences_created=counters.occurrences_created,
        occurrences_updated=counters.occurrences_updated,
        occurrences_withdrawn=counters.occurrences_withdrawn,
        findings=tuple(findings),
    )


def load_reading_json(
    conn: psycopg.Connection[Any],
    raw_json: str | bytes,
    *,
    source: CalendarSource,
    http_status: int | None = None,
    zone: str = "Europe/Berlin",
) -> LoadReport:
    """Validate JSON via ``event_feeds.reading_from_json`` and load it in one transaction."""
    reading = reading_from_json(raw_json)
    return load_reading(conn, reading, source=source, http_status=http_status, zone=zone)


def discover_reading_files(
    readings_dir: Path,
    sources: Mapping[str, CalendarSource],
    *,
    source_filter: str | None = None,
) -> list[tuple[CalendarSource, Path, Reading]]:
    """Locate and validate every reading JSON file under ``readings_dir``.

    Supports ``<readings>/<source_id>.json`` and ``<readings>/<source_id>/*.json``.
    Refuses any file or directory that does not match a declared source, and
    orders each source's readings chronologically by ``(reading.fetched_at, name)``.
    """
    if not readings_dir.is_dir():
        msg = f"Readings directory not found: {readings_dir}"
        raise LoadError(msg)
    if source_filter is not None and source_filter not in sources:
        known = ", ".join(sorted(sources))
        msg = f"Unknown calendar source {source_filter!r} (declared: {known})"
        raise LoadError(msg)

    raw_items: list[tuple[CalendarSource, Path]] = []
    for entry in sorted(readings_dir.iterdir()):
        if entry.name.startswith("."):
            continue
        if entry.is_file() and entry.suffix == ".json":
            src_id = entry.stem
            if src_id not in sources:
                msg = f"{entry}: reading file does not match any declared source id ({src_id!r})"
                raise LoadError(msg)
            if source_filter is None or src_id == source_filter:
                raw_items.append((sources[src_id], entry))
        elif entry.is_dir():
            src_id = entry.name
            if src_id not in sources:
                msg = (
                    f"{entry}: reading subfolder does not match any declared source id ({src_id!r})"
                )
                raise LoadError(msg)
            if source_filter is None or src_id == source_filter:
                for json_file in sorted(entry.glob("*.json")):
                    raw_items.append((sources[src_id], json_file))
        else:
            msg = (
                f"{entry}: unexpected entry in readings directory "
                "(expected <source_id>.json or <source_id>/)"
            )
            raise LoadError(msg)

    parsed: list[tuple[CalendarSource, Path, Reading]] = []
    for source, json_path in raw_items:
        reading = reading_from_json(json_path.read_text(encoding="utf-8"))
        parsed.append((source, json_path, reading))

    parsed.sort(key=lambda item: (item[0].id, item[2].fetched_at, item[1].name))
    return parsed


def load_readings_folder(
    conn: psycopg.Connection[Any],
    readings_dir: Path,
    *,
    sources: Mapping[str, CalendarSource],
    source_filter: str | None = None,
    zone: str = "Europe/Berlin",
) -> list[LoadReport]:
    """Validate and load every reading JSON file in ``readings_dir`` chronologically."""
    discovered = discover_reading_files(readings_dir, sources, source_filter=source_filter)
    reports: list[LoadReport] = []
    for source, _path, reading in discovered:
        reports.append(load_reading(conn, reading, source=source, zone=zone))
    return reports
