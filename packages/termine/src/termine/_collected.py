"""Collected-reading HTTP fetcher and per-source validator for ``termine.round``."""

from __future__ import annotations

import hashlib
import re
import ssl
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import psycopg

from event_feeds import EventTime, LocalDateTime, Reading, ReadingValidationError, reading_from_json
from malenter.load import LoadError
from termine._fetch_http import keep_prev_state, parse_retry_after
from termine._fetch_transport import (
    REFUSAL_STATUSES,
    build_ipv4_client,
    effective_port,
    fetch_one_url,
)
from termine._store import load_last_loaded_fetched_at
from termine.config import FetchSettings
from termine.fetch import left_out_reason
from termine.fetch_state import (
    SourceFetchState,
    clear_host_backoff,
    is_host_paused,
    is_source_due,
    load_fetch_state,
    record_host_refusal,
    save_fetch_state,
    write_bytes_atomic,
)
from termine.sources import CalendarSource

FUTURE_GRACE = timedelta(minutes=5)
BadReadingKind = Literal["missing", "damaged", "oversized", "foreign", "future"]
_SAFE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


@dataclass(frozen=True, slots=True)
class BadReadingFinding:
    """Privacy-safe finding for one held bad reading (source id and kind only)."""

    source_id: str
    kind: BadReadingKind


@dataclass(frozen=True, slots=True)
class CollectedSourceOutcome:
    """Outcome of checking or fetching one collected reading from ``readings_address``."""

    source_id: str
    action: str
    state: str
    http_status: int | None = None
    reading_path: Path | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class CollectRoundResult:
    """Summary of collecting readings for ``original.public = true`` sources in a round."""

    fetched_at: datetime
    outcomes: tuple[CollectedSourceOutcome, ...]


def safe_report_source_id(name: str) -> str:
    """Return ``name`` if it is a safe source-id slug, else ``<invalid-name>``."""
    return name if _SAFE_ID_RE.fullmatch(name) is not None else "<invalid-name>"


def collect_readings(
    sources: Mapping[str, CalendarSource],
    *,
    settings: FetchSettings,
    out_dir: Path,
    state_path: Path,
    as_of: datetime | None = None,
    verify: bool | ssl.SSLContext = True,
    sleep_fn: Callable[[float], None] = time.sleep,
    on_file_written: Callable[[str, Path], None] | None = None,
) -> CollectRoundResult:
    """Fetch ``<readings_address><source_id>.json`` for released ``original.public = true`` sources."""
    now = (as_of if as_of is not None else datetime.now(UTC)).astimezone(UTC)
    if settings.readings_address is None:
        return CollectRoundResult(fetched_at=now, outcomes=())

    eligible = {
        sid: src
        for sid, src in sorted(sources.items())
        if left_out_reason(src, collected_only=True) is None
    }
    if not eligible:
        return CollectRoundResult(fetched_at=now, outcomes=())

    out_dir.mkdir(parents=True, exist_ok=True)
    store = load_fetch_state(state_path)
    parsed_base = urlsplit(settings.readings_address)
    base_host = (parsed_base.hostname or "").lower()
    base_port = effective_port("https", parsed_base.port)

    outcomes: list[CollectedSourceOutcome] = []
    refused_hosts_in_round: set[str] = set()
    requested_hosts_in_round: set[str] = set()

    client, deadline_box = build_ipv4_client(settings, verify=verify)
    with client:
        for sid, src in eligible.items():
            if base_host in refused_hosts_in_round:
                outcomes.append(
                    CollectedSourceOutcome(
                        source_id=sid,
                        action="host_refused",
                        state="refused",
                        reason="host refused earlier in round",
                    )
                )
                continue

            host_state = store.hosts.get(base_host)
            if is_host_paused(host_state, now=now):
                assert host_state is not None and host_state.backoff_until is not None
                outcomes.append(
                    CollectedSourceOutcome(
                        source_id=sid,
                        action="backoff",
                        state="refused",
                        reason=f"host paused until {host_state.backoff_until.isoformat()}",
                    )
                )
                continue

            prev_source = store.sources.get(sid)
            if not is_source_due(prev_source, src.every, now=now):
                outcomes.append(
                    CollectedSourceOutcome(
                        source_id=sid,
                        action="not_due",
                        state="not_due",
                        reason=f"not due (every {src.every})",
                    )
                )
                continue

            if base_host in requested_hosts_in_round and settings.delay_seconds > 0:
                sleep_fn(settings.delay_seconds)
            requested_hosts_in_round.add(base_host)

            target_url = f"{settings.readings_address}{sid}.json"
            try:
                kind, http_status, body, resp_headers, detail = fetch_one_url(
                    client,
                    deadline_box,
                    target_url,
                    declared_host=base_host,
                    declared_port=base_port,
                    etag=None,
                    last_modified=None,
                    max_bytes=settings.max_bytes,
                    max_redirects=settings.max_redirects,
                    timeout_seconds=settings.timeout_seconds,
                    now=now,
                    allow_cross_host_redirects=True,
                )
            except Exception:
                kind, http_status, body, resp_headers, detail = (
                    "unreachable",
                    None,
                    None,
                    {},
                    "unexpected fetch error",
                )

            retry_after = parse_retry_after(resp_headers.get("retry-after"), now=now)
            is_refusal = (
                kind == "refused_status"
                or http_status in REFUSAL_STATUSES
                or (http_status == 503 and retry_after is not None)
            )
            if is_refusal:
                refused_hosts_in_round.add(base_host)
                updated_backoff = record_host_refusal(
                    store,
                    base_host,
                    now=now,
                    initial_pause_seconds=settings.initial_backoff_seconds,
                    max_pause_seconds=settings.max_backoff_seconds,
                    retry_after_seconds=retry_after,
                )
                store.sources[sid] = keep_prev_state(prev_source, now=now, state="refused")
                save_fetch_state(state_path, store)
                outcomes.append(
                    CollectedSourceOutcome(
                        source_id=sid,
                        action="collected",
                        state="refused",
                        http_status=http_status,
                        reason=f"refused (pause {updated_backoff.pause_seconds}s)",
                    )
                )
                continue

            if kind == "ok" and body is not None:
                clear_host_backoff(store, base_host)
                reading_path = out_dir / f"{sid}.json"
                write_bytes_atomic(reading_path, body)
                sha = hashlib.sha256(body).hexdigest()
                store.sources[sid] = SourceFetchState(
                    last_attempt_at=now,
                    last_ok_at=now,
                    etag=None,
                    last_modified=None,
                    sha256=sha,
                    state="ok",
                    payload_path=str(reading_path.resolve()),
                    address=target_url,
                )
                save_fetch_state(state_path, store)
                if on_file_written is not None:
                    on_file_written(sid, reading_path)
                outcomes.append(
                    CollectedSourceOutcome(
                        source_id=sid,
                        action="collected",
                        state="ok",
                        http_status=http_status,
                        reading_path=reading_path,
                    )
                )
                continue

            if kind == "size_exceeded":
                fail_state = "oversized"
            elif kind == "http_error" and http_status in (404, 410):
                fail_state = "missing"
            else:
                fail_state = "unreachable"

            store.sources[sid] = keep_prev_state(prev_source, now=now, state=fail_state)
            save_fetch_state(state_path, store)
            outcomes.append(
                CollectedSourceOutcome(
                    source_id=sid,
                    action="collected",
                    state=fail_state,
                    http_status=http_status,
                    reason=detail,
                )
            )

    save_fetch_state(state_path, store)
    return CollectRoundResult(fetched_at=now, outcomes=tuple(outcomes))


def _is_valid_text(val: str | None) -> bool:
    if val is None:
        return True
    if "\x00" in val:
        return False
    try:
        val.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _is_valid_event_time(val: EventTime | None) -> bool:
    if not isinstance(val, LocalDateTime):
        return True
    try:
        val.at.astimezone(UTC)
    except OverflowError, ValueError, OSError:
        return False
    return True


def reading_data_is_safe(reading: Reading) -> bool:
    """Return False when a codec-accepted reading contains NUL, lone surrogates or overflowing timestamps."""
    try:
        reading.fetched_at.astimezone(UTC)
    except OverflowError, ValueError, OSError:
        return False
    if not _is_valid_text(reading.address) or not _is_valid_text(reading.sha256):
        return False
    for rec in reading.records:
        for text in (
            rec.key,
            rec.event_key,
            rec.title,
            rec.location_text,
            rec.url,
            rec.rule,
            rec.licence,
            *rec.categories_text,
        ):
            if not _is_valid_text(text):
                return False
        for ev_time in (rec.start, rec.end, rec.recurrence_id, *rec.dates, *rec.exdates):
            if not _is_valid_event_time(ev_time):
                return False
    return True


def validate_reading_file(
    path: Path,
    *,
    source: CalendarSource,
    max_bytes: int,
    now: datetime,
) -> tuple[Reading | None, BadReadingKind | None]:
    """Validate one collected or ``--readings`` JSON file against size, codec, address and time."""
    try:
        if path.is_symlink() and not path.exists():
            return (None, "missing")
        if not path.exists():
            return (None, "missing")
        if not path.is_file():
            return (None, "damaged")
        size = path.stat().st_size
    except OSError:
        return (None, "missing")

    if size > max_bytes:
        return (None, "oversized")

    try:
        with path.open("rb") as handle:
            raw_bytes = handle.read(max_bytes + 1)
    except OSError:
        return (None, "damaged")
    if len(raw_bytes) > max_bytes:
        return (None, "oversized")
    try:
        text = raw_bytes.decode("utf-8")
        reading = reading_from_json(text)
    except UnicodeDecodeError, ReadingValidationError, ValueError, OverflowError:
        return (None, "damaged")

    if not reading_data_is_safe(reading):
        return (None, "damaged")

    if reading.address != source.address:
        return (None, "foreign")

    try:
        fetched_utc = reading.fetched_at.astimezone(UTC)
    except OverflowError, ValueError, OSError:
        return (None, "damaged")

    if fetched_utc > now.astimezone(UTC) + FUTURE_GRACE:
        return (None, "future")

    return (reading, None)


def scan_external_readings_dir(
    readings_dir: Path,
    *,
    sources: Mapping[str, CalendarSource],
    max_bytes: int,
    now: datetime,
) -> tuple[dict[str, list[Reading]], list[BadReadingFinding]]:
    """Inspect ``--readings`` isolating any bad file to its own source.

    Returns ``(valid_by_source, findings)``. Any source with at least one bad
    file is removed from ``valid_by_source`` so one bad file holds that source
    alone while every other source proceeds.
    """
    valid_by_source: dict[str, list[Reading]] = {}
    findings: list[BadReadingFinding] = []
    held_sources: set[str] = set()

    for entry in sorted(readings_dir.iterdir()):
        if entry.name.startswith("."):
            continue
        is_json_file = entry.suffix == ".json" and (entry.is_file() or entry.is_symlink())
        if is_json_file:
            sid = entry.stem
            src = sources.get(sid)
            if src is None:
                findings.append(
                    BadReadingFinding(source_id=safe_report_source_id(sid), kind="foreign")
                )
                continue
            reading, bad_kind = validate_reading_file(
                entry, source=src, max_bytes=max_bytes, now=now
            )
            if bad_kind is not None or reading is None:
                findings.append(BadReadingFinding(source_id=sid, kind=bad_kind or "damaged"))
                held_sources.add(sid)
            else:
                valid_by_source.setdefault(sid, []).append(reading)
            continue

        if entry.is_dir():
            sid = entry.name
            src = sources.get(sid)
            if src is None:
                findings.append(
                    BadReadingFinding(source_id=safe_report_source_id(sid), kind="foreign")
                )
                continue
            children = [c for c in sorted(entry.iterdir()) if not c.name.startswith(".")]
            if not children:
                findings.append(BadReadingFinding(source_id=sid, kind="missing"))
                held_sources.add(sid)
                continue
            for child in children:
                if child.suffix != ".json" or child.is_dir():
                    findings.append(BadReadingFinding(source_id=sid, kind="foreign"))
                    held_sources.add(sid)
                    continue
                reading, bad_kind = validate_reading_file(
                    child, source=src, max_bytes=max_bytes, now=now
                )
                if bad_kind is not None or reading is None:
                    findings.append(BadReadingFinding(source_id=sid, kind=bad_kind or "damaged"))
                    held_sources.add(sid)
                else:
                    valid_by_source.setdefault(sid, []).append(reading)
            continue

        findings.append(
            BadReadingFinding(source_id=safe_report_source_id(entry.stem), kind="foreign")
        )

    for bad_sid in held_sources:
        valid_by_source.pop(bad_sid, None)
    for readings in valid_by_source.values():
        readings.sort(key=lambda r: r.fetched_at.astimezone(UTC))
    return (valid_by_source, findings)


def prepare_external_readings(
    conn: psycopg.Connection[Any],
    *,
    sources: Mapping[str, CalendarSource],
    collect_res: CollectRoundResult,
    pending_collected: Mapping[str, str],
    readings_dir: Path | None,
    max_bytes: int,
    now: datetime,
    ensure_idle: Callable[[psycopg.Connection[Any]], None],
) -> tuple[
    list[tuple[CalendarSource, Reading, int | None]],
    tuple[BadReadingFinding, ...],
    frozenset[str],
]:
    """Validate collected and ``--readings`` files, isolating bad files and filtering ``not_newer``."""
    findings: list[BadReadingFinding] = []
    held_sources: set[str] = set()
    collected_candidates: dict[str, list[tuple[Reading, int | None]]] = {}
    manual_candidates: dict[str, list[Reading]] = {}

    collect_paths: dict[str, tuple[Path, int | None]] = {}
    for sid, path_str in sorted(pending_collected.items()):
        if path_str and sid in sources:
            collect_paths[sid] = (Path(path_str), None)

    for outcome in collect_res.outcomes:
        if outcome.state in ("missing", "oversized"):
            kind: BadReadingKind = "missing" if outcome.state == "missing" else "oversized"
            findings.append(BadReadingFinding(source_id=outcome.source_id, kind=kind))
            held_sources.add(outcome.source_id)
            collect_paths.pop(outcome.source_id, None)
        elif outcome.reading_path is not None:
            collect_paths[outcome.source_id] = (outcome.reading_path, outcome.http_status)

    for sid, (path, http_status) in sorted(collect_paths.items()):
        if sid in held_sources:
            continue
        src = sources.get(sid)
        if src is None:
            continue
        reading, bad_kind = validate_reading_file(path, source=src, max_bytes=max_bytes, now=now)
        if bad_kind is not None or reading is None:
            findings.append(BadReadingFinding(source_id=sid, kind=bad_kind or "damaged"))
            held_sources.add(sid)
        else:
            collected_candidates.setdefault(sid, []).append((reading, http_status))

    if readings_dir is not None:
        if not readings_dir.is_dir():
            msg = f"Readings directory not found: {readings_dir}"
            raise LoadError(msg)
        ext_valid, ext_findings = scan_external_readings_dir(
            readings_dir, sources=sources, max_bytes=max_bytes, now=now
        )
        for finding in ext_findings:
            findings.append(finding)
            if finding.source_id in sources:
                held_sources.add(finding.source_id)
        for sid, readings_list in ext_valid.items():
            if sid in held_sources:
                continue
            manual_candidates.setdefault(sid, []).extend(readings_list)

    to_load: list[tuple[CalendarSource, Reading, int | None]] = []
    not_newer: set[str] = set()

    for sid, items in sorted(collected_candidates.items()):
        if sid in held_sources:
            continue
        src = sources[sid]
        items.sort(key=lambda pair: pair[0].fetched_at.astimezone(UTC))
        with conn.cursor() as cur:
            last_loaded = load_last_loaded_fetched_at(cur, sid)
        ensure_idle(conn)
        latest_utc = last_loaded.astimezone(UTC) if last_loaded is not None else None
        kept: list[tuple[Reading, int | None]] = []
        for reading, http_status in items:
            rec_utc = reading.fetched_at.astimezone(UTC)
            if latest_utc is not None and rec_utc <= latest_utc:
                continue
            latest_utc = rec_utc
            kept.append((reading, http_status))
        if not kept:
            not_newer.add(sid)
        else:
            for reading, http_status in kept:
                to_load.append((src, reading, http_status))

    for sid, manual_list in sorted(manual_candidates.items()):
        if sid in held_sources:
            continue
        src = sources[sid]
        for reading in sorted(manual_list, key=lambda r: r.fetched_at.astimezone(UTC)):
            to_load.append((src, reading, None))

    return (to_load, tuple(findings), frozenset(not_newer))
