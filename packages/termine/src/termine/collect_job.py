"""Two-job collection helper for ``original.public = true`` calendar sources.

Runs in two separated jobs (``read`` with ``contents: read`` and ``store`` with
``contents: write``): no original ever leaves the runner; only validated
``event_feeds`` JSON readings, a path-free ``fetch-state.json``, and a
privacy-safe report travel between jobs and onto pre-release
``termine-readings``.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from event_feeds import Reading, ReadingValidationError, reading_from_json, reading_to_json
from malenter.instance import InstanceConfigError
from malenter.load import parse_fetched_at
from termine._collect_gh import (
    DEFAULT_RELEASE_TAG,
    GREEN_STATES,
    STORE_ASSET_STATES,
    CollectJobError,
    CollectReportRow,
    collected_sources,
    download_previous_fetch_state,
    ensure_release_exists,
    format_summary_markdown,
    read_report_json,
    sanitize_fetch_state_for_handover,
    upload_release_assets,
    write_report_json,
)
from termine._collected import reading_data_is_safe
from termine.fetch import FetchError, read_fetch_report
from termine.fetch_state import (
    FetchStateError,
    load_fetch_state,
    save_fetch_state,
    write_bytes_atomic,
)
from termine.sources import CalendarSource, load_all_calendar_sources

DEFAULT_SCHEDULE_GRACE_SECONDS = 1800
_HANDOVER_ALLOWED_ENTRIES: frozenset[str] = frozenset(
    {"fetch-state.json", "report.json", "readings"}
)

__all__ = [
    "DEFAULT_RELEASE_TAG",
    "GREEN_STATES",
    "STORE_ASSET_STATES",
    "CollectJobError",
    "CollectReportRow",
    "ReadJobResult",
    "StoreJobResult",
    "collected_sources",
    "format_summary_markdown",
    "main",
    "package_handover",
    "run_read_job",
    "run_store_job",
]


@dataclass(frozen=True, slots=True)
class ReadJobResult:
    """Summary returned by :func:`run_read_job`."""

    handover_dir: Path
    rows: tuple[CollectReportRow, ...]
    packaged_readings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class StoreJobResult:
    """Summary returned by :func:`run_store_job`."""

    release_tag: str
    release_created: bool
    uploaded_assets: tuple[str, ...]
    rows: tuple[CollectReportRow, ...]
    summary_markdown: str
    ok: bool


def package_handover(
    *,
    eligible: Mapping[str, CalendarSource],
    readings_dir: Path,
    state_path: Path,
    fetch_report_path: Path,
    handover_dir: Path,
    read_failed: bool = False,
) -> ReadJobResult:
    """Package only validated readings, cleaned fetch state and report into ``handover_dir``."""
    fetched_at, fetch_outcomes = read_fetch_report(fetch_report_path)
    store = load_fetch_state(state_path)
    clean_store = sanitize_fetch_state_for_handover(store, eligible=eligible)

    if handover_dir.exists():
        shutil.rmtree(handover_dir)
    handover_readings_dir = handover_dir / "readings"
    handover_readings_dir.mkdir(parents=True, exist_ok=True)
    save_fetch_state(handover_dir / "fetch-state.json", clean_store)

    rows: list[CollectReportRow] = []
    packaged: list[str] = []
    run_ts = fetched_at.astimezone(UTC).isoformat()

    for sid, src in sorted(eligible.items()):
        outcome = fetch_outcomes.get(sid)
        if outcome is None:
            msg = f"fetch report missing outcome for collected source {sid!r}"
            raise CollectJobError(msg)
        st = clean_store.sources.get(sid)
        fallback_ts = (
            st.last_attempt_at.astimezone(UTC).isoformat()
            if st is not None and st.last_attempt_at is not None
            else run_ts
        )

        if outcome.action == "not_due":
            rows.append(
                CollectReportRow(source_id=sid, state="not_due", count=None, time=fallback_ts)
            )
            continue
        if outcome.action == "backoff":
            rows.append(
                CollectReportRow(source_id=sid, state="paused", count=None, time=fallback_ts)
            )
            continue
        if outcome.action == "host_refused":
            rows.append(CollectReportRow(source_id=sid, state="refused", count=0, time=run_ts))
            continue

        if read_failed:
            failed_state = (
                outcome.state if outcome.state in ("refused", "unreachable") else "unreadable"
            )
            rows.append(CollectReportRow(source_id=sid, state=failed_state, count=0, time=run_ts))
            continue

        reading_file = readings_dir / f"{sid}.json"
        if not reading_file.is_file():
            rows.append(CollectReportRow(source_id=sid, state="unreadable", count=0, time=run_ts))
            continue
        reading = reading_from_json(reading_file.read_text(encoding="utf-8"))
        if (
            reading.address != src.address
            or not reading_data_is_safe(reading)
            or (not src.texts and any(rec.text is not None for rec in reading.records))
        ):
            msg = f"reading validation failed for source {sid!r}"
            raise CollectJobError(msg)
        canonical = (reading_to_json(reading) + "\n").encode("utf-8")
        write_bytes_atomic(handover_readings_dir / f"{sid}.json", canonical)
        packaged.append(sid)
        rows.append(
            CollectReportRow(
                source_id=sid,
                state=reading.state,
                count=len(reading.records),
                time=reading.fetched_at.astimezone(UTC).isoformat(),
            )
        )

    write_report_json(handover_dir / "report.json", run_at=fetched_at, rows=rows)
    return ReadJobResult(
        handover_dir=handover_dir,
        rows=tuple(rows),
        packaged_readings=tuple(packaged),
    )


def _default_cli_runner(args: list[str]) -> int:
    completed = subprocess.run([sys.executable, "-m", "termine", *args], check=False)
    return completed.returncode


def run_read_job(
    *,
    instance_dir: Path,
    work_dir: Path,
    handover_dir: Path,
    release_tag: str = DEFAULT_RELEASE_TAG,
    gh_bin: str = "gh",
    as_of: datetime | None = None,
    zone: str = "Europe/Berlin",
    country: str = "DE",
    scheduled: bool = False,
    fetch_runner: Callable[[list[str]], int] | None = None,
    read_runner: Callable[[list[str]], int] | None = None,
) -> ReadJobResult:
    """Execute job ``read``: download state, run fetch+read for public sources, package handover."""
    sources = load_all_calendar_sources(instance_dir)
    eligible = collected_sources(sources)

    fetched_dir = work_dir / "fetched"
    readings_dir = work_dir / "readings"
    state_path = work_dir / "fetch-state.json"
    fetch_report_path = work_dir / "fetch-report.json"

    for folder in (fetched_dir, readings_dir):
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True, exist_ok=True)
    state_path.unlink(missing_ok=True)
    fetch_report_path.unlink(missing_ok=True)

    download_previous_fetch_state(state_path, release_tag=release_tag, gh_bin=gh_bin)

    run_fetch = fetch_runner or _default_cli_runner
    run_read = read_runner or _default_cli_runner

    fetch_args = [
        "fetch",
        "--collected-only",
        "--instance",
        str(instance_dir),
        "--out",
        str(fetched_dir),
        "--state",
        str(state_path),
        "--report",
        str(fetch_report_path),
    ]
    if scheduled:
        # GitHub starts a schedule late, and by a different delay each time.
        fetch_args.extend(["--grace-seconds", str(DEFAULT_SCHEDULE_GRACE_SECONDS)])
    if as_of is not None:
        fetch_args.extend(["--as-of", as_of.astimezone(UTC).isoformat()])
    if run_fetch(fetch_args) != 0:
        msg = "termine fetch --collected-only failed"
        raise CollectJobError(msg)

    read_args = [
        "read",
        "--instance",
        str(instance_dir),
        "--fetched",
        str(fetched_dir),
        "--out",
        str(readings_dir),
        "--zone",
        zone,
        "--country",
        country,
    ]
    read_rc = run_read(read_args)
    result = package_handover(
        eligible=eligible,
        readings_dir=readings_dir,
        state_path=state_path,
        fetch_report_path=fetch_report_path,
        handover_dir=handover_dir,
        read_failed=(read_rc != 0),
    )
    if read_rc != 0 and all(row.state in GREEN_STATES for row in result.rows):
        msg = "termine read failed"
        raise CollectJobError(msg)
    return result


def _validate_handover_readings(
    handover_dir: Path,
    *,
    eligible: Mapping[str, CalendarSource],
) -> tuple[dict[str, tuple[Path, Reading]], set[str], str | None]:
    """Validate handover layout and readings per source.

    Returns ``(validated_by_id, rejected_source_ids, fatal_structure_error)``.
    Per-source reading failures isolate only that source so ``fetch-state.json``
    and valid siblings still upload before the job exits red.
    """
    fatal_error: str | None = None
    for entry in sorted(handover_dir.iterdir()):
        if entry.name not in _HANDOVER_ALLOWED_ENTRIES:
            fatal_error = f"unexpected file in handover folder: {entry.name}"
            break
        if entry.is_symlink():
            fatal_error = f"symlink refused in handover folder: {entry.name}"
            break

    readings_dir = handover_dir / "readings"
    if fatal_error is not None or not readings_dir.exists():
        return ({}, set(), fatal_error)
    if not readings_dir.is_dir() or readings_dir.is_symlink():
        return ({}, set(), "handover 'readings' must be a directory")

    validated: dict[str, tuple[Path, Reading]] = {}
    rejected: set[str] = set()
    for entry in sorted(readings_dir.iterdir()):
        if entry.is_symlink() or not entry.is_file() or entry.suffix != ".json":
            fatal_error = f"unexpected entry in handover readings: {entry.name}"
            continue
        sid = entry.stem
        src = eligible.get(sid)
        if src is None:
            fatal_error = f"reading for undeclared or non-public source {sid!r}"
            continue
        try:
            reading = reading_from_json(entry.read_text(encoding="utf-8"))
        except OSError, UnicodeDecodeError, ReadingValidationError, ValueError, OverflowError:
            rejected.add(sid)
            continue
        if (
            not reading_data_is_safe(reading)
            or reading.address != src.address
            or (not src.texts and any(rec.text is not None for rec in reading.records))
        ):
            rejected.add(sid)
            continue
        validated[sid] = (entry, reading)
    return (validated, rejected, fatal_error)


def run_store_job(
    *,
    instance_dir: Path,
    handover_dir: Path,
    release_tag: str = DEFAULT_RELEASE_TAG,
    gh_bin: str = "gh",
    summary_path: Path | None = None,
    target: str = "main",
) -> StoreJobResult:
    """Execute job ``store``: validate readings, store assets and state on release, write summary."""
    if not handover_dir.is_dir():
        msg = f"handover directory not found: {handover_dir}"
        raise CollectJobError(msg)

    sources = load_all_calendar_sources(instance_dir)
    eligible = collected_sources(sources)

    state_path = handover_dir / "fetch-state.json"
    if not state_path.is_file() or state_path.is_symlink():
        msg = "handover missing fetch-state.json"
        raise CollectJobError(msg)
    store = load_fetch_state(state_path)
    unknown_state_ids = set(store.sources) - set(eligible)
    if unknown_state_ids:
        bad = ", ".join(sorted(unknown_state_ids))
        msg = f"fetch-state.json contains non-public or unknown source(s): {bad}"
        raise CollectJobError(msg)

    rows = read_report_json(handover_dir / "report.json", eligible=eligible)
    validated, rejected, fatal_error = _validate_handover_readings(handover_dir, eligible=eligible)

    row_by_id = {r.source_id: r for r in rows}
    for sid, (_path, reading) in list(validated.items()):
        row = row_by_id[sid]
        if row.state != reading.state or row.count != len(reading.records):
            rejected.add(sid)
            validated.pop(sid, None)

    effective_rows = tuple(
        CollectReportRow(source_id=r.source_id, state="unreadable", count=0, time=r.time)
        if r.source_id in rejected
        else r
        for r in rows
    )

    assets_to_upload: list[Path] = [state_path]
    if fatal_error is None:
        for sid in sorted(validated):
            path, reading = validated[sid]
            if reading.state in STORE_ASSET_STATES:
                assets_to_upload.append(path)

    created = ensure_release_exists(release_tag=release_tag, gh_bin=gh_bin, target=target)
    upload_release_assets(assets_to_upload, release_tag=release_tag, gh_bin=gh_bin)

    summary_md = format_summary_markdown(effective_rows)
    if summary_path is not None:
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        with summary_path.open("a", encoding="utf-8") as handle:
            handle.write(summary_md)

    if fatal_error is not None:
        raise CollectJobError(fatal_error)

    all_green = not rejected and all(row.state in GREEN_STATES for row in effective_rows)
    return StoreJobResult(
        release_tag=release_tag,
        release_created=created,
        uploaded_assets=tuple(p.name for p in assets_to_upload),
        rows=effective_rows,
        summary_markdown=summary_md,
        ok=all_green,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m termine.collect_job",
        description="Read and store validated readings for original.public = true calendar sources.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    read_p = sub.add_parser(
        "read", help="Download state, fetch+read public sources, package handover."
    )
    read_p.add_argument("--instance", type=Path, required=True)
    read_p.add_argument("--work-dir", type=Path, required=True)
    read_p.add_argument("--handover", type=Path, required=True)
    read_p.add_argument("--tag", default=DEFAULT_RELEASE_TAG)
    read_p.add_argument("--gh", default="gh")
    read_p.add_argument("--as-of", default=None)
    read_p.add_argument(
        "--scheduled",
        action="store_true",
        help="The run comes from the schedule: allow for its late starts. By hand, leave it out.",
    )
    read_p.add_argument("--zone", default="Europe/Berlin")
    read_p.add_argument("--country", default="DE")

    store_p = sub.add_parser(
        "store", help="Validate handover, upload release assets, write summary."
    )
    store_p.add_argument("--instance", type=Path, required=True)
    store_p.add_argument("--handover", type=Path, required=True)
    store_p.add_argument("--tag", default=DEFAULT_RELEASE_TAG)
    store_p.add_argument("--gh", default="gh")
    store_p.add_argument("--summary", type=Path, default=None)
    store_p.add_argument("--target", default="main")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for ``python -m termine.collect_job``."""
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "read":
            as_of = parse_fetched_at(args.as_of) if args.as_of is not None else None
            res = run_read_job(
                instance_dir=args.instance,
                work_dir=args.work_dir,
                handover_dir=args.handover,
                release_tag=args.tag,
                gh_bin=args.gh,
                as_of=as_of,
                zone=args.zone,
                country=args.country,
                scheduled=args.scheduled,
            )
            for row in res.rows:
                count_str = str(row.count) if row.count is not None else "-"
                print(
                    f"collect-read {row.source_id}: state={row.state} "
                    f"count={count_str} time={row.time}"
                )
            return 0

        res_store = run_store_job(
            instance_dir=args.instance,
            handover_dir=args.handover,
            release_tag=args.tag,
            gh_bin=args.gh,
            summary_path=args.summary,
            target=args.target,
        )
        print(res_store.summary_markdown, end="")
        return 0 if res_store.ok else 1
    except (
        CollectJobError,
        FetchError,
        FetchStateError,
        InstanceConfigError,
        ReadingValidationError,
        ValueError,
        OSError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
