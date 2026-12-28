"""Privacy-safe round reporting, error sanitization and CLI subparsers for ``termine.round``."""

from __future__ import annotations

import argparse
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import psycopg

from malenter.config import ConfigError
from malenter.freeze import FreezeError, ProblemError
from malenter.instance import InstanceConfigError
from malenter.load import LoadError
from malenter.release import ReleaseError
from malenter.sandbox import SandboxUnavailableError
from termine._collected import BadReadingFinding, CollectRoundResult
from termine.fetch import FetchError, FetchRoundResult
from termine.fetch_state import FetchStateError
from termine.ftps import FtpsUploadError
from termine.ics_verify import IcsVerificationError
from termine.load import LoadReport
from termine.probe import PortalCheckError
from termine.read import ReadRoundResult, ReadStepError
from termine.release import TermineReleaseResult
from termine.sources import CalendarSource
from termine.status import SourceStatus
from termine.upload import UploadReport

EXIT_LOCK = 3  # not 2: argparse ends with 2 on a wrong option
STEP_EXIT_CODES: Mapping[str, int] = {
    "fetch": 10,
    "read": 11,
    "load": 12,
    "match": 13,
    "release": 14,
    "publish": 15,
    "upload": 16,
}


class RoundLockError(RuntimeError):
    """Raised when another round already holds the exclusive round lock."""


class RoundStepError(RuntimeError):
    """Raised when one of the seven round steps fails."""

    def __init__(self, step: str, detail: str) -> None:
        self.step = step
        self.exit_code = STEP_EXIT_CODES[step]
        self.detail = detail
        super().__init__(f"step '{step}' failed: {detail}")


@dataclass(frozen=True, slots=True)
class SourceRoundReport:
    """Privacy-safe per-source summary line for the end-of-round report."""

    source_id: str
    state: str
    ahead: int
    last_good_at: datetime | None
    left_out_reason: str | None = None
    mode: Literal["fetched", "collected", "left_out"] = "fetched"


@dataclass(frozen=True, slots=True)
class RoundReport:
    """Complete result of one calendar round."""

    as_of: datetime
    dry_run: bool
    first_upload_skipped_check: bool
    sources: tuple[SourceRoundReport, ...]
    release_created: TermineReleaseResult | None
    upload_report: UploadReport | None
    release_skipped: bool
    upload_skipped: bool
    dropped_pending_sources: tuple[str, ...] = ()
    bad_readings: tuple[BadReadingFinding, ...] = ()
    events_with_tags: int = 0
    events_without_tags: int = 0
    tag_hits: tuple[tuple[str, int], ...] = ()


_SAFE_OPERATIONAL_ERRORS = (
    ConfigError,
    FtpsUploadError,
    PortalCheckError,
    FetchError,
    FetchStateError,
    ReadStepError,
    SandboxUnavailableError,
    InstanceConfigError,
    ReleaseError,
    ProblemError,
    FreezeError,
    LoadError,
    RoundLockError,
)
_PG_STRIP_RE = re.compile(
    r"(?is)(?:\bDETAIL\s*:|\bCONTEXT\s*:|\bHINT\s*:|\bQUERY\s*:|\bLINE\s+\d+\s*:|"
    r"Failing row contains\b|Key\s*\([^)]*\)\s*=).*$"
)
_ICS_ACTUAL_RE = re.compile(r"(?is):\s*actual=.*$")


def sanitize_error_detail(exc: BaseException, *, secrets_to_scrub: tuple[str, ...] = ()) -> str:
    """Format a compact privacy-safe error description without row data, titles or secrets."""
    name = type(exc).__name__
    if isinstance(exc, IcsVerificationError):
        raw = _ICS_ACTUAL_RE.sub("", str(exc))
        text = f"{name}: {raw}"
    elif isinstance(exc, _SAFE_OPERATIONAL_ERRORS):
        raw = _PG_STRIP_RE.sub("", _ICS_ACTUAL_RE.sub("", str(exc)))
        text = f"{name}: {raw}"
    elif isinstance(exc, psycopg.Error):
        diag = getattr(exc, "diag", None)
        primary = getattr(diag, "message_primary", None) if diag is not None else None
        raw = str(primary) if primary else str(exc)
        raw = _PG_STRIP_RE.sub("", raw).strip()
        text = f"{name}: {raw}" if raw else name
    elif isinstance(exc, OSError):
        text = f"{name}: {exc.strerror}" if exc.strerror else name
    else:
        # Never forward arbitrary foreign exception text that may embed event titles or addresses.
        text = name

    for secret in secrets_to_scrub:
        if secret:
            text = text.replace(secret, "[redacted]")
    return " ".join(text.splitlines()).strip()[:300]


def build_source_reports(
    sources: Mapping[str, CalendarSource],
    fetch_res: FetchRoundResult,
    read_res: ReadRoundResult,
    load_reports: list[LoadReport],
    statuses: tuple[SourceStatus, ...],
    *,
    collect_res: CollectRoundResult | None = None,
    bad_readings: tuple[BadReadingFinding, ...] = (),
    not_newer_sources: frozenset[str] = frozenset(),
) -> tuple[SourceRoundReport, ...]:
    """Assemble per-source privacy-safe report rows from fetch, collect, read, load and status."""
    fetch_by_id = {o.source_id: o for o in fetch_res.outcomes}
    collect_by_id = {o.source_id: o for o in (collect_res.outcomes if collect_res else ())}
    read_by_id = {o.source_id: o for o in read_res.outcomes}
    load_by_id: dict[str, LoadReport] = {rep.source_id: rep for rep in load_reports}
    bad_by_id: dict[str, str] = {f.source_id: f.kind for f in bad_readings}
    status_by_id = {st.source_id: st for st in statuses}

    rows: list[SourceRoundReport] = []
    for sid in sorted(sources):
        fo = fetch_by_id.get(sid)
        co = collect_by_id.get(sid)
        ro = read_by_id.get(sid)
        lr = load_by_id.get(sid)
        st = status_by_id.get(sid)

        if co is not None:
            mode: Literal["fetched", "collected", "left_out"] = "collected"
            left_out = None
        elif fo is not None and fo.action == "left_out":
            mode = "left_out"
            left_out = fo.reason
        else:
            mode = "fetched"
            left_out = None

        if sid in bad_by_id:
            state = f"{bad_by_id[sid]}(held)"
        elif lr is not None:
            state = f"{lr.state}(held)" if lr.held else lr.state
        elif sid in not_newer_sources:
            state = "not_newer"
        elif ro is not None:
            state = ro.state
        elif co is not None:
            state = co.state
        elif fo is not None:
            state = fo.state
        elif st is not None and st.last_state is not None:
            state = st.last_state
        else:
            state = "never"

        rows.append(
            SourceRoundReport(
                source_id=sid,
                state=state,
                ahead=st.ahead if st is not None else 0,
                last_good_at=st.last_good_at if st is not None else None,
                left_out_reason=left_out,
                mode=mode,
            )
        )
    return tuple(rows)


def format_round_report(report: RoundReport) -> str:
    """Format the end-of-round report without titles, persons, addresses or secrets."""
    lines: list[str] = []
    for dropped_sid in report.dropped_pending_sources:
        lines.append(f"dropped pending record: {dropped_sid}")
    for finding in report.bad_readings:
        lines.append(f"bad reading {finding.source_id}: kind={finding.kind}")
    for src in report.sources:
        good = src.last_good_at.astimezone(UTC).isoformat() if src.last_good_at else "-"
        extra = f" left_out={src.left_out_reason}" if src.left_out_reason else f" via={src.mode}"
        lines.append(
            f"source {src.source_id}: state={src.state} ahead={src.ahead} last_good={good}{extra}"
        )

    if report.tag_hits or report.events_with_tags or report.events_without_tags:
        hits_part = (
            " (" + ", ".join(f"{slug}={count}" for slug, count in report.tag_hits) + ")"
            if report.tag_hits
            else ""
        )
        lines.append(
            f"tags: with_tags={report.events_with_tags} "
            f"without_tags={report.events_without_tags}{hits_part}"
        )

    if report.release_created is not None:
        rel = report.release_created
        lines.append(
            f"release: created {rel.label} id={rel.release_id} "
            f"dates={rel.dates} regular_events={rel.regular_events} "
            f"regular_dates={rel.regular_dates} feeds={rel.feeds} sources={rel.sources}"
        )
    else:
        lines.append("release: skipped (no changes)")

    if report.upload_skipped or report.upload_report is None:
        mode = "dry-run " if report.dry_run else ""
        lines.append(f"upload: {mode}skipped (no changes)")
    else:
        up = report.upload_report
        mode = "dry-run " if report.dry_run else ""
        note = " (first-upload check skipped)" if report.first_upload_skipped_check else ""
        lines.append(
            f"upload: {mode}uploaded={len(up.uploaded)} skipped={len(up.skipped)} "
            f"deleted={len(up.deleted)}{note}"
        )
    return "\n".join(lines)


def register_round_subparsers(subparsers: argparse._SubParsersAction[Any]) -> None:
    """Attach the ``fetch``, ``read`` and ``round`` subcommands to ``termine.cli``."""
    fetch_p = subparsers.add_parser(
        "fetch", help="Fetch eligible due calendar sources over IPv4 without opening a database."
    )
    fetch_p.add_argument("--instance", type=Path, required=True, help="Instance directory.")
    fetch_p.add_argument("--out", type=Path, required=True, help="Folder for fetched payloads.")
    fetch_p.add_argument("--state", type=Path, required=True, help="Persistent fetch-state JSON.")
    fetch_p.add_argument("--as-of", default=None, help="Optional ISO 8601 timestamp.")
    fetch_p.add_argument(
        "--collected-only",
        action="store_true",
        help="Fetch only released non-page sources with original.public = true.",
    )
    fetch_p.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Optional path for a privacy-safe JSON summary of fetch outcomes.",
    )
    fetch_p.add_argument(
        "--grace-seconds",
        type=int,
        default=None,
        help="Optional cadence jitter grace in seconds (capped at 25%% of every).",
    )

    read_p = subparsers.add_parser(
        "read", help="Read fetched files through malenter.intake and malenter.sandbox."
    )
    read_p.add_argument("--instance", type=Path, required=True, help="Instance directory.")
    read_p.add_argument("--fetched", type=Path, required=True, help="Folder written by fetch.")
    read_p.add_argument("--out", type=Path, required=True, help="Folder for reading JSON files.")
    read_p.add_argument("--zone", default="Europe/Berlin", help="Local IANA timezone.")
    read_p.add_argument("--country", default="DE", help="ISO country code for contact checks.")

    round_p = subparsers.add_parser(
        "round", help="Run one locked round: fetch, read, load, match, release, publish, upload."
    )
    round_p.add_argument("--instance", type=Path, default=None, help="Instance directory.")
    round_p.add_argument("--state-dir", type=Path, default=None, help="State directory.")
    round_p.add_argument("--originals-dir", type=Path, default=None, help="Originals directory.")
    round_p.add_argument("--readings", type=Path, default=None, help="Pre-built readings folder.")
    round_p.add_argument("--dry-run", action="store_true", help="Write verified files to --out.")
    round_p.add_argument("--out", type=Path, default=None, help="Output folder for --dry-run.")
    round_p.add_argument(
        "--first-upload", action="store_true", help="Skip first-upload portal readiness check."
    )
    round_p.add_argument("--released-by", default=None, help="Release actor identifier.")
    round_p.add_argument("--zone", default="Europe/Berlin", help="Local IANA timezone.")
    round_p.add_argument("--country", default="DE", help="ISO country code for contact checks.")
    round_p.add_argument("--as-of", default=None, help="Optional ISO 8601 timestamp.")
    round_p.add_argument("--spec", type=Path, default=None, help="Optional OpenAPI spec path.")
