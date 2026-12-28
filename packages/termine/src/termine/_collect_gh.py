"""GitHub Release CLI helpers and handover report codec for :mod:`termine.collect_job`."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from malenter.load import parse_fetched_at
from termine.fetch import left_out_reason
from termine.fetch_state import (
    FetchStateStore,
    SourceFetchState,
    load_fetch_state,
    write_bytes_atomic,
)
from termine.sources import CalendarSource

DEFAULT_RELEASE_TAG = "termine-readings"
DEFAULT_RELEASE_TITLE = "Calendar source readings"
DEFAULT_RELEASE_NOTES = (
    "Validated event_feeds JSON readings and fetch state for public council calendars. "
    "No original files are stored here."
)
STORE_ASSET_STATES: frozenset[str] = frozenset({"ok", "empty"})
GREEN_STATES: frozenset[str] = frozenset({"ok", "empty", "not_due", "paused"})
VALID_REPORT_STATES: frozenset[str] = frozenset(
    {"ok", "empty", "not_due", "paused", "refused", "unreachable", "unreadable", "not_a_calendar"}
)


class CollectJobError(RuntimeError):
    """Raised when the collection or release-storage job encounters an error."""


@dataclass(frozen=True, slots=True)
class CollectReportRow:
    """One privacy-safe source row in the collection handover and job summary."""

    source_id: str
    state: str
    count: int | None
    time: str


def collected_sources(sources: Mapping[str, CalendarSource]) -> dict[str, CalendarSource]:
    """Return declared released non-page sources with ``original.public = true``."""
    return {
        sid: src
        for sid, src in sorted(sources.items())
        if left_out_reason(src, collected_only=True) is None
    }


def _declared_hosts(sources: Mapping[str, CalendarSource]) -> set[str]:
    hosts: set[str] = set()
    for src in sources.values():
        host = urlsplit(src.address).hostname
        if host:
            hosts.add(host.lower())
    return hosts


def sanitize_fetch_state_for_handover(
    store: FetchStateStore,
    *,
    eligible: Mapping[str, CalendarSource],
) -> FetchStateStore:
    """Strip runner file paths, HTTP validators and non-collected entries from fetch state."""
    allowed_ids = set(eligible)
    allowed_hosts = _declared_hosts(eligible)
    clean_sources = {
        sid: SourceFetchState(
            last_attempt_at=st.last_attempt_at,
            last_ok_at=st.last_ok_at,
            etag=None,
            last_modified=None,
            sha256=st.sha256,
            state=st.state,
            payload_path=None,
            address=st.address,
        )
        for sid, st in sorted(store.sources.items())
        if sid in allowed_ids
    }
    clean_hosts = {
        host: hst for host, hst in sorted(store.hosts.items()) if host.lower() in allowed_hosts
    }
    return FetchStateStore(sources=clean_sources, hosts=clean_hosts)


def _run_gh(args: Sequence[str], *, gh_bin: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            [gh_bin, *args],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        msg = f"could not execute {gh_bin!r}: {exc.strerror or exc}"
        raise CollectJobError(msg) from exc


def _is_not_found(stderr: str) -> bool:
    low = stderr.lower()
    return "not found" in low or "404" in low or "no release" in low


def download_previous_fetch_state(
    state_path: Path,
    *,
    release_tag: str = DEFAULT_RELEASE_TAG,
    gh_bin: str = "gh",
) -> bool:
    """Download ``fetch-state.json`` from ``release_tag`` into ``state_path`` if present."""
    view = _run_gh(["release", "view", release_tag, "--json", "assets"], gh_bin=gh_bin)
    if view.returncode != 0:
        if _is_not_found(view.stderr):
            return False
        msg = f"gh release view {release_tag!r} failed (exit {view.returncode})"
        raise CollectJobError(msg)
    try:
        payload = json.loads(view.stdout)
    except json.JSONDecodeError as exc:
        msg = f"gh release view returned invalid JSON: {exc}"
        raise CollectJobError(msg) from exc
    assets = payload.get("assets", []) if isinstance(payload, dict) else []
    has_state = any(isinstance(a, dict) and a.get("name") == "fetch-state.json" for a in assets)
    if not has_state:
        return False

    state_path.parent.mkdir(parents=True, exist_ok=True)
    dl = _run_gh(
        [
            "release",
            "download",
            release_tag,
            "--pattern",
            "fetch-state.json",
            "--output",
            str(state_path),
            "--clobber",
        ],
        gh_bin=gh_bin,
    )
    if dl.returncode != 0:
        msg = f"gh release download fetch-state.json failed (exit {dl.returncode})"
        raise CollectJobError(msg)
    load_fetch_state(state_path)
    return True


def ensure_release_exists(
    *,
    release_tag: str = DEFAULT_RELEASE_TAG,
    gh_bin: str = "gh",
    target: str = "main",
) -> bool:
    """Ensure pre-release ``release_tag`` exists (never ``latest``); return True if created."""
    view = _run_gh(["release", "view", release_tag, "--json", "tagName"], gh_bin=gh_bin)
    if view.returncode == 0:
        return False
    if not _is_not_found(view.stderr):
        msg = f"gh release view {release_tag!r} failed (exit {view.returncode})"
        raise CollectJobError(msg)

    create = _run_gh(
        [
            "release",
            "create",
            release_tag,
            "--prerelease",
            "--latest=false",
            "--target",
            target,
            "--title",
            DEFAULT_RELEASE_TITLE,
            "--notes",
            DEFAULT_RELEASE_NOTES,
        ],
        gh_bin=gh_bin,
    )
    if create.returncode != 0:
        msg = f"gh release create {release_tag!r} failed (exit {create.returncode})"
        raise CollectJobError(msg)
    return True


def upload_release_assets(
    asset_paths: Sequence[Path],
    *,
    release_tag: str = DEFAULT_RELEASE_TAG,
    gh_bin: str = "gh",
) -> None:
    """Upload ``asset_paths`` to ``release_tag`` replacing matching asset names."""
    if not asset_paths:
        return
    res = _run_gh(
        ["release", "upload", release_tag, *(str(p) for p in asset_paths), "--clobber"],
        gh_bin=gh_bin,
    )
    if res.returncode != 0:
        msg = f"gh release upload {release_tag!r} failed (exit {res.returncode})"
        raise CollectJobError(msg)


def write_report_json(path: Path, *, run_at: datetime, rows: Sequence[CollectReportRow]) -> None:
    """Write ``report.json`` into the handover folder."""
    payload = {
        "version": 1,
        "run_at": run_at.astimezone(UTC).isoformat(),
        "sources": [
            {
                "source_id": r.source_id,
                "state": r.state,
                "count": r.count,
                "time": r.time,
            }
            for r in rows
        ],
    }
    raw = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    write_bytes_atomic(path, raw)


def read_report_json(
    path: Path,
    *,
    eligible: Mapping[str, CalendarSource],
) -> tuple[CollectReportRow, ...]:
    """Read and strictly validate ``report.json`` against ``eligible`` sources."""
    if not path.is_file() or path.is_symlink():
        msg = f"missing handover report: {path.name}"
        raise CollectJobError(msg)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        msg = f"could not parse {path.name}: {exc}"
        raise CollectJobError(msg) from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("sources"), list):
        msg = f"{path.name}: invalid report structure"
        raise CollectJobError(msg)
    rows: list[CollectReportRow] = []
    seen: set[str] = set()
    for item in raw["sources"]:
        if not isinstance(item, dict):
            msg = f"{path.name}: source row must be an object"
            raise CollectJobError(msg)
        sid = item.get("source_id")
        state = item.get("state")
        count = item.get("count")
        ts = item.get("time")
        if not isinstance(sid, str) or sid not in eligible:
            msg = f"{path.name}: unexpected or non-public source_id {sid!r}"
            raise CollectJobError(msg)
        if sid in seen:
            msg = f"{path.name}: duplicate source_id {sid!r}"
            raise CollectJobError(msg)
        seen.add(sid)
        if not isinstance(state, str) or state not in VALID_REPORT_STATES:
            msg = f"{path.name}: invalid state {state!r} for {sid!r}"
            raise CollectJobError(msg)
        if count is not None and (
            isinstance(count, bool) or not isinstance(count, int) or count < 0
        ):
            msg = f"{path.name}: invalid count for {sid!r}"
            raise CollectJobError(msg)
        if not isinstance(ts, str):
            msg = f"{path.name}: missing time for {sid!r}"
            raise CollectJobError(msg)
        try:
            parse_fetched_at(ts)
        except ValueError as exc:
            msg = f"{path.name}: invalid time for {sid!r}: {exc}"
            raise CollectJobError(msg) from exc
        rows.append(CollectReportRow(source_id=sid, state=state, count=count, time=ts))
    if seen != set(eligible):
        missing = ", ".join(sorted(set(eligible) - seen))
        msg = f"{path.name}: missing declared collected source(s): {missing}"
        raise CollectJobError(msg)
    rows.sort(key=lambda r: r.source_id)
    return tuple(rows)


def format_summary_markdown(rows: Sequence[CollectReportRow]) -> str:
    """Format a privacy-safe Markdown summary table holding id, state, count and time."""
    lines = [
        "## Council calendar readings",
        "",
        "| Source | State | Count | Time |",
        "| --- | --- | ---: | --- |",
    ]
    for row in rows:
        count_str = str(row.count) if row.count is not None else "-"
        lines.append(f"| `{row.source_id}` | `{row.state}` | {count_str} | `{row.time}` |")
    return "\n".join(lines) + "\n"
