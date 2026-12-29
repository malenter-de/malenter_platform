"""Sandboxed reader step turning fetched calendar files into validated JSON readings.

Routes every downloaded file through ``malenter.intake`` and
``malenter.sandbox.run_reader_in_sandbox`` targeting
``event_feeds.reader:read_file`` with the source's ``[quirks]`` and ``[rss]``.
Never imports or calls ``event_feeds`` raw-file readers directly, never opens
the database, and never designs a second intake.
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from event_feeds import (
    EventFeedsError,
    Reading,
    ReadingValidationError,
    reading_from_json,
    reading_to_json,
)
from malenter.instance import InstanceConfig
from malenter.intake import IntakeError
from malenter.sandbox import (
    DEFAULT_LIMITS,
    SandboxError,
    SandboxLimits,
    SandboxUnavailableError,
    run_reader_in_sandbox,
)
from termine.fetch_state import FetchRecord, read_fetch_record, write_bytes_atomic
from termine.sources import CalendarSource

FORMAT_TO_INTAKE_KIND: Mapping[str, str] = {
    "ical": "ical",
    "rss": "rss",
    "tribe": "json",
    "destination_one": "json",
    "jsonld": "html",
}

_SANDBOX_READER_TARGET = "event_feeds.reader:read_file"


class ReadStepError(RuntimeError):
    """Raised when the read step itself cannot execute (missing folder or sandbox)."""


@dataclass(frozen=True, slots=True)
class ReadSourceOutcome:
    """Outcome of reading one fetched source through the safe-intake sandbox."""

    source_id: str
    state: str
    http_status: int | None
    reading_path: Path | None
    note: str | None = None


@dataclass(frozen=True, slots=True)
class ReadRoundResult:
    """Summary of one standalone read run."""

    fetched_dir: Path
    out_dir: Path
    outcomes: tuple[ReadSourceOutcome, ...]


def _build_reader_options(
    source: CalendarSource,
    *,
    zone: str,
    country: str,
) -> dict[str, object]:
    opts: dict[str, object] = {
        "zone": zone,
        "country": country,
        "quirks": {
            "utc_is_local": source.quirks.utc_is_local,
            "ignore_end": source.quirks.ignore_end,
            "midnight_is_untimed": source.quirks.midnight_is_untimed,
            "empty_page_text": source.quirks.empty_page_text,
            "refusal_texts": list(source.quirks.refusal_texts),
            "skip_titles": list(source.quirks.skip_titles),
            "cancelled_prefixes": list(source.quirks.cancelled_prefixes),
        },
    }
    if source.rss_title_pattern is not None:
        opts["rss_title_pattern"] = source.rss_title_pattern
    return opts


def _strip_disallowed_texts(reading: Reading, source: CalendarSource) -> Reading:
    """Drop record texts and text notes when ``source.texts`` is false."""
    if source.texts:
        return reading
    stripped_records = tuple(
        replace(rec, text=None) if rec.text is not None else rec for rec in reading.records
    )
    stripped_notes = tuple(note for note in reading.notes if note.field != "text")
    return replace(reading, records=stripped_records, notes=stripped_notes)


def _write_reading(out_dir: Path, source_id: str, reading: Reading) -> Path:
    target = out_dir / f"{source_id}.json"
    payload = reading_to_json(reading)
    # Validate round-trip before writing.
    reading_from_json(payload)
    write_bytes_atomic(target, (payload + "\n").encode("utf-8"))
    return target


def _fallback_unreadable_reading(record: FetchRecord) -> Reading:
    return Reading(
        fetched_at=record.fetched_at,
        address=record.address,
        sha256=record.sha256,
        state="unreadable",
        complete=True,
        records=(),
        notes=(),
    )


def _read_one_record(
    record: FetchRecord,
    *,
    source: CalendarSource,
    fetched_dir: Path,
    out_dir: Path,
    instance: InstanceConfig,
    zone: str,
    country: str,
    limits: SandboxLimits,
) -> ReadSourceOutcome:
    if record.state == "not_modified" and not record.file:
        return ReadSourceOutcome(
            source_id=source.id,
            state="not_modified",
            http_status=record.http_status,
            reading_path=None,
        )

    if record.state in ("refused", "unreachable", "unreadable"):
        held_state = record.state
        reading = Reading(
            fetched_at=record.fetched_at,
            address=record.address,
            sha256=record.sha256,
            state=held_state,
            complete=True,
            records=(),
            notes=(),
        )
        out_path = _write_reading(out_dir, source.id, reading)
        return ReadSourceOutcome(
            source_id=source.id,
            state=held_state,
            http_status=record.http_status,
            reading_path=out_path,
        )

    intake_kind = FORMAT_TO_INTAKE_KIND.get(source.format)
    if intake_kind is None:
        reading = _fallback_unreadable_reading(record)
        out_path = _write_reading(out_dir, source.id, reading)
        return ReadSourceOutcome(
            source_id=source.id,
            state="unreadable",
            http_status=record.http_status,
            reading_path=out_path,
            note="unsupported format",
        )

    if not record.file or "/" in record.file or "\\" in record.file or record.file in (".", ".."):
        reading = _fallback_unreadable_reading(record)
        out_path = _write_reading(out_dir, source.id, reading)
        return ReadSourceOutcome(
            source_id=source.id,
            state="unreadable",
            http_status=record.http_status,
            reading_path=out_path,
            note="missing payload file",
        )

    raw_path = (fetched_dir / record.file).resolve()
    if raw_path.parent != fetched_dir.resolve() or not raw_path.is_file():
        reading = _fallback_unreadable_reading(record)
        out_path = _write_reading(out_dir, source.id, reading)
        return ReadSourceOutcome(
            source_id=source.id,
            state="unreadable",
            http_status=record.http_status,
            reading_path=out_path,
            note="payload file not found",
        )

    fetch_dict: dict[str, object] = {
        "fetched_at": record.fetched_at.isoformat(),
        "address": record.address,
        "sha256": record.sha256,
        "state": "ok",
    }
    options = _build_reader_options(source, zone=zone, country=country)

    def _invoke_sandbox(target_path: Path, kind_name: str) -> Reading:
        raw_json = run_reader_in_sandbox(
            target_path,
            _SANDBOX_READER_TARGET,
            str,
            kind=kind_name,
            kwargs={
                "fetch": fetch_dict,
                "fmt": source.format,
                "options": options,
            },
            exceptions=instance.intake_exceptions,
            error_types=(EventFeedsError,),
            limits=limits,
        )
        return reading_from_json(raw_json)

    try:
        try:
            reading = _invoke_sandbox(raw_path, intake_kind)
        except IntakeError:
            if not source.quirks.empty_page_text or intake_kind == "html":
                raise
            # A source declaring quirks.empty_page_text may receive an HTML notice
            # when empty; verify it through malenter.intake's html gate and sandbox.
            with tempfile.TemporaryDirectory(prefix="termine-empty-html-") as tmp_dir:
                html_copy = Path(tmp_dir) / f"{source.id}.html"
                shutil.copy2(raw_path, html_copy)
                reading = _invoke_sandbox(html_copy, "html")
    except SandboxUnavailableError:
        raise
    except IntakeError:
        reading = _fallback_unreadable_reading(record)
        out_path = _write_reading(out_dir, source.id, reading)
        return ReadSourceOutcome(
            source_id=source.id,
            state="unreadable",
            http_status=record.http_status,
            reading_path=out_path,
            note="refused by safe intake",
        )
    except EventFeedsError, ReadingValidationError, SandboxError:
        reading = _fallback_unreadable_reading(record)
        out_path = _write_reading(out_dir, source.id, reading)
        return ReadSourceOutcome(
            source_id=source.id,
            state="unreadable",
            http_status=record.http_status,
            reading_path=out_path,
            note="reader failed",
        )

    reading = _strip_disallowed_texts(reading, source)
    out_path = _write_reading(out_dir, source.id, reading)
    return ReadSourceOutcome(
        source_id=source.id,
        state=reading.state,
        http_status=record.http_status,
        reading_path=out_path,
    )


def record_to_keep(new_path: Path, pending_path: Path | None) -> Path:
    """Return which of two fetch records of one source is to be read.

    The newer one, unless it brought no file and the pending one holds a file of the
    same address that no round has loaded yet.
    """
    if pending_path is None or pending_path == new_path or not pending_path.is_file():
        return new_path
    new, pending = read_fetch_record(new_path), read_fetch_record(pending_path)
    if new.file is None and pending.file is not None and pending.address == new.address:
        return pending_path
    return new_path


def read_fetched_folder(
    fetched_dir: Path,
    out_dir: Path,
    *,
    instance: InstanceConfig,
    sources: Mapping[str, CalendarSource],
    zone: str = "Europe/Berlin",
    country: str = "DE",
    limits: SandboxLimits = DEFAULT_LIMITS,
    extra_record_paths: Sequence[Path] = (),
) -> ReadRoundResult:
    """Read every ``*.fetch.json`` in ``fetched_dir`` (and any pending records) through the sandbox."""
    if not fetched_dir.is_dir():
        msg = f"Fetched folder not found: {fetched_dir}"
        raise ReadStepError(msg)
    out_dir.mkdir(parents=True, exist_ok=True)

    meta_by_source: dict[str, Path] = {}
    for meta_path in sorted(fetched_dir.glob("*.fetch.json")):
        rec = read_fetch_record(meta_path)
        meta_by_source[rec.source_id] = meta_path
    for extra_path in extra_record_paths:
        if not extra_path.is_file():
            continue
        rec = read_fetch_record(extra_path)
        fetched = meta_by_source.get(rec.source_id)
        meta_by_source[rec.source_id] = (
            extra_path if fetched is None else record_to_keep(fetched, extra_path)
        )

    outcomes: list[ReadSourceOutcome] = []
    for source_id in sorted(meta_by_source):
        meta_path = meta_by_source[source_id]
        record = read_fetch_record(meta_path)
        source = sources.get(record.source_id)
        if source is None:
            msg = f"{meta_path}: unknown calendar source {record.source_id!r}"
            raise ReadStepError(msg)
        outcome = _read_one_record(
            record,
            source=source,
            fetched_dir=meta_path.parent,
            out_dir=out_dir,
            instance=instance,
            zone=zone,
            country=country,
            limits=limits,
        )
        outcomes.append(outcome)

    return ReadRoundResult(
        fetched_dir=fetched_dir,
        out_dir=out_dir,
        outcomes=tuple(outcomes),
    )
