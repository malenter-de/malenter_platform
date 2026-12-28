"""Command-line interface for the ``termine`` calendar storage package.

Subcommands:
- ``fetch``: fetch eligible calendar sources over IPv4 without DB or upload login.
- ``read``: read fetched files through ``malenter.intake`` and ``malenter.sandbox``.
- ``load``: validate and load a folder of ``event_feeds`` reading JSON files,
  then run ``match`` unless ``--no-match`` is given.
- ``match``: load places/categories, assign places and categories, and join
  matching events across sources in one transaction.
- ``status``: show the state of all declared calendar sources and match counts.
- ``release`` / ``freeze`` / ``publish``: release, freeze and sync feeds.
- ``round``: run one full locked round (fetch -> read -> load -> match ->
  release -> publish -> upload) with per-step exit codes.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import psycopg

from event_feeds import ReadingValidationError
from malenter import config, db
from malenter.freeze import ContractValidationError, FreezeError, ProblemError
from malenter.instance import InstanceConfigError, load_instance
from malenter.load import LoadError, parse_fetched_at
from malenter.release import ReleaseError
from malenter.sandbox import SandboxUnavailableError
from termine._round_helpers import register_round_subparsers, sanitize_error_detail
from termine.catalog import (
    load_optional_categories,
    load_optional_places,
    validate_source_categories,
)
from termine.config import load_fetch_settings, load_ftps_settings, load_round_env_settings
from termine.fetch import FetchError, fetch_sources, write_fetch_report
from termine.freeze import freeze_release
from termine.ics_verify import IcsVerificationError
from termine.load import LoadReport, discover_reading_files, load_reading
from termine.match import format_match_report, match_instance
from termine.publish import publish_release
from termine.read import ReadStepError, read_fetched_folder
from termine.release import format_release_summary
from termine.release import release as release_calendar
from termine.round import (
    EXIT_LOCK,
    RoundLockError,
    RoundStepError,
    format_round_report,
    run_round,
)
from termine.rules import JoinInvariantError
from termine.sources import load_all_calendar_sources
from termine.status import (
    format_sources_status,
    get_calendar_summary,
    get_sources_status,
    statuses_to_json,
)
from termine.tags import load_optional_tags, validate_tags_against_categories
from termine.upload import LocalFolderUploader, UploadScopeError


def _validate_zone(zone: str) -> str:
    try:
        ZoneInfo(zone)
    except ZoneInfoNotFoundError, ValueError, OSError:
        msg = f"Invalid IANA timezone: {zone!r}"
        raise ValueError(msg) from None
    return zone


def build_parser() -> argparse.ArgumentParser:
    """Build the ``argparse.ArgumentParser`` for ``python -m termine``."""
    parser = argparse.ArgumentParser(
        prog="python -m termine",
        description="Load calendar readings, match places and events, and inspect source status.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    load_parser = subparsers.add_parser(
        "load",
        help="Validate and load a folder of event_feeds reading JSON files.",
    )
    load_parser.add_argument(
        "--instance",
        type=Path,
        required=True,
        help="Path to the instance directory (containing instance.toml and calendar/sources/).",
    )
    load_parser.add_argument(
        "--readings",
        type=Path,
        required=True,
        help="Folder containing <source_id>.json or <source_id>/*.json reading files.",
    )
    load_parser.add_argument(
        "--source",
        default=None,
        help="Optional single source id to load from the folder.",
    )
    load_parser.add_argument(
        "--zone",
        default="Europe/Berlin",
        help="Expected IANA local timezone for single-date checks (default: Europe/Berlin).",
    )
    load_parser.add_argument(
        "--accept-missing",
        action="store_true",
        help="Apply a reading of --source although most of its coming dates are gone.",
    )
    load_parser.add_argument(
        "--no-match",
        action="store_true",
        help="Skip running place/category assignment and cross-source matching at the end.",
    )

    match_parser = subparsers.add_parser(
        "match",
        help="Sync places/categories and match events across sources in one transaction.",
    )
    match_parser.add_argument(
        "--instance",
        type=Path,
        required=True,
        help="Path to the instance directory (containing instance.toml and calendar/).",
    )
    match_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Change nothing in the database and print the same report.",
    )
    match_parser.add_argument(
        "--as-of",
        default=None,
        help="Optional ISO 8601 timestamp used to evaluate coming dates.",
    )
    match_parser.add_argument(
        "--zone",
        default="Europe/Berlin",
        help="Local IANA timezone for date-only coming checks (default: Europe/Berlin).",
    )

    status_parser = subparsers.add_parser(
        "status",
        help="Show the latest reading state, coming-date and match counts for each calendar source.",
    )
    status_parser.add_argument(
        "--instance",
        type=Path,
        required=True,
        help="Path to the instance directory (containing instance.toml and calendar/sources/).",
    )
    status_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Output source status as JSON.",
    )
    status_parser.add_argument(
        "--as-of",
        default=None,
        help="Optional ISO 8601 timestamp used to count coming dates and staleness.",
    )
    status_parser.add_argument(
        "--zone",
        default="Europe/Berlin",
        help="Local IANA timezone for date-only coming checks (default: Europe/Berlin).",
    )

    release_parser = subparsers.add_parser(
        "release",
        help="Release cleared calendar sources into published.termine_* and dataset files.",
    )
    release_parser.add_argument(
        "--instance",
        type=Path,
        required=True,
        help="Path to the instance directory.",
    )
    release_parser.add_argument(
        "--released-by",
        required=True,
        help="Name or identifier of the person or job recording this release.",
    )
    release_parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional root directory where <out>/termine/<label>/ dataset files are written.",
    )
    release_parser.add_argument("--note", default=None, help="Optional release note.")
    release_parser.add_argument(
        "--as-of",
        default=None,
        help="Optional ISO 8601 timestamp for the 60d/18m window and staleness checks.",
    )
    release_parser.add_argument(
        "--zone",
        default="Europe/Berlin",
        help="Local IANA timezone (default: Europe/Berlin).",
    )

    freeze_parser = subparsers.add_parser(
        "freeze",
        help="Write OpenAPI-validated frozen JSON answers from published.termine_*.",
    )
    freeze_parser.add_argument(
        "--release",
        default="latest",
        help="Release label to freeze, or 'latest' (default: latest).",
    )
    freeze_parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Output root directory (writes api/v1/{dates,feeds,sources}.json).",
    )
    freeze_parser.add_argument(
        "--spec",
        type=Path,
        default=None,
        help="Optional path to termine.openapi.yaml.",
    )

    publish_parser = subparsers.add_parser(
        "publish",
        help="Build, verify and sync .ics, .xml and .json files from published.termine_*.",
    )
    publish_parser.add_argument(
        "--instance",
        type=Path,
        default=None,
        help="Optional instance directory to scope release selection to that municipality (ars).",
    )
    publish_parser.add_argument(
        "--release",
        default="latest",
        help="Release label to publish, or 'latest' (default: latest).",
    )
    publish_parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Target directory for contract-scoped atomic sync.",
    )
    publish_parser.add_argument(
        "--state",
        type=Path,
        default=None,
        help=(
            "Optional local file naming what the target holds, for stale-file removal; one per "
            "target. Without it, every other published.termine_* release is consulted."
        ),
    )
    publish_parser.add_argument(
        "--spec",
        type=Path,
        default=None,
        help="Optional path to termine.openapi.yaml.",
    )
    publish_parser.add_argument(
        "--zone",
        default="Europe/Berlin",
        help="Local IANA timezone for VTIMEZONE and DTSTART/DTEND (default: Europe/Berlin).",
    )
    publish_parser.add_argument(
        "--as-of",
        default=None,
        help="Optional ISO 8601 timestamp for RSS 30-day window.",
    )
    register_round_subparsers(subparsers)
    return parser


def format_load_report(report: LoadReport) -> str:
    """Format one operator-readable summary line (plus findings) for a loaded reading."""
    status_word = f"held ({report.held_reason})" if report.held else "applied"
    header = (
        f"{report.source_id} [{report.fetched_at.isoformat()}]: state={report.state} "
        f"{status_word} records={report.records_in_reading} ahead={report.ahead} "
        f"events=+{report.events_created}/~{report.events_updated} "
        f"occ=+{report.occurrences_created}/~{report.occurrences_updated}/"
        f"-{report.occurrences_withdrawn} findings={len(report.findings)}"
    )
    if not report.findings:
        return header
    lines = [header]
    for finding in report.findings:
        key_part = f" [{finding.record_key}]" if finding.record_key else ""
        lines.append(f"  report {finding.code}{key_part}: {finding.message}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``python -m termine`` CLI, returning 0 on success or 1 on error."""
    args = build_parser().parse_args(argv)
    try:
        if args.command == "fetch":
            if args.grace_seconds is not None and args.grace_seconds < 0:
                msg = "--grace-seconds must be a non-negative integer"
                raise ValueError(msg)
            as_of = parse_fetched_at(args.as_of) if args.as_of is not None else None
            sources = load_all_calendar_sources(args.instance)
            fetch_settings = load_fetch_settings(args.instance)
            res = fetch_sources(
                sources,
                settings=fetch_settings,
                out_dir=args.out,
                state_path=args.state,
                as_of=as_of,
                collected_only=args.collected_only,
                grace_seconds=args.grace_seconds,
            )
            if args.report is not None:
                write_fetch_report(args.report, res)
            for o in res.outcomes:
                extra = f" ({o.reason})" if o.reason else ""
                print(f"fetch {o.source_id}: action={o.action} state={o.state}{extra}")
            return 0

        if args.command == "read":
            zone = _validate_zone(args.zone)
            instance = load_instance(args.instance)
            sources = load_all_calendar_sources(args.instance)
            read_res = read_fetched_folder(
                args.fetched,
                args.out,
                instance=instance,
                sources=sources,
                zone=zone,
                country=args.country,
            )
            for ro in read_res.outcomes:
                extra = f" ({ro.note})" if ro.note else ""
                print(f"read {ro.source_id}: state={ro.state}{extra}")
            return 0

        if args.command == "round":
            if args.out is not None and not args.dry_run:
                msg = "--out requires --dry-run"
                raise ValueError(msg)
            zone = _validate_zone(args.zone)
            env_defaults = load_round_env_settings()
            inst_dir = args.instance if args.instance is not None else env_defaults.instance
            if inst_dir is None:
                msg = "--instance (or TERMINE_INSTANCE) is required"
                raise ValueError(msg)
            state_dir = args.state_dir if args.state_dir is not None else env_defaults.state_dir
            if state_dir is None:
                msg = "--state-dir (or TERMINE_STATE_DIR) is required"
                raise config.ConfigError(msg)
            originals_dir = (
                args.originals_dir if args.originals_dir is not None else env_defaults.originals_dir
            )
            if originals_dir is None:
                msg = "--originals-dir (or TERMINE_ORIGINALS_DIR) is required"
                raise config.ConfigError(msg)
            readings_dir = args.readings if args.readings is not None else env_defaults.readings_dir
            released_by = (
                args.released_by if args.released_by is not None else env_defaults.released_by
            )
            as_of = parse_fetched_at(args.as_of) if args.as_of is not None else None
            url = config.database_url()
            conninfo = db.psycopg_url(url)
            with psycopg.connect(conninfo) as conn:
                report = run_round(
                    conn,
                    instance_dir=inst_dir,
                    state_dir=state_dir,
                    originals_dir=originals_dir,
                    readings_dir=readings_dir,
                    dry_run=args.dry_run,
                    dry_run_out=args.out,
                    first_upload=args.first_upload,
                    released_by=released_by,
                    zone=zone,
                    country=args.country,
                    as_of=as_of,
                    spec_path=args.spec,
                    ftps_settings_loader=load_ftps_settings,
                )
            print(format_round_report(report))
            return 0

        if args.command == "freeze":
            url = config.database_url()
            conninfo = db.psycopg_url(url)
            with psycopg.connect(conninfo) as conn:
                written = freeze_release(conn, args.out, release=args.release, spec_path=args.spec)
            print(f"froze {len(written)} file(s) to {args.out}")
            return 0

        zone = _validate_zone(args.zone)
        if args.command == "publish":
            as_of = parse_fetched_at(args.as_of) if args.as_of is not None else None
            ars = load_instance(args.instance).area.ars if args.instance is not None else None
            url = config.database_url()
            conninfo = db.psycopg_url(url)
            with psycopg.connect(conninfo) as conn:
                _bundle, report = publish_release(
                    conn,
                    LocalFolderUploader(args.out),
                    release=args.release,
                    ars=ars,
                    as_of=as_of,
                    zone=zone,
                    spec_path=args.spec,
                    state_path=args.state,
                )
            print(
                f"published to {args.out}: uploaded={len(report.uploaded)} "
                f"skipped={len(report.skipped)} deleted={len(report.deleted)}"
            )
            return 0

        if args.command == "load" and args.accept_missing and args.source is None:
            msg = "--accept-missing needs --source: it is decided for one source at a time"
            raise ValueError(msg)
        instance = load_instance(args.instance)

        if args.command == "release":
            as_of = parse_fetched_at(args.as_of) if args.as_of is not None else None
            url = config.database_url()
            conninfo = db.psycopg_url(url)
            with psycopg.connect(conninfo) as conn:
                result = release_calendar(
                    conn,
                    instance,
                    released_by=args.released_by,
                    out_dir=args.out,
                    note=args.note,
                    as_of=as_of,
                    zone=zone,
                )
            print(format_release_summary(result))
            return 0

        sources = load_all_calendar_sources(args.instance)

        if args.command == "load":
            # Validate every reading and instance file before opening a database connection.
            discovered = discover_reading_files(
                args.readings,
                sources,
                source_filter=args.source,
            )
            places = categories = tags = None
            if not args.no_match:
                places = load_optional_places(instance.root)
                categories = load_optional_categories(instance.root)
                tags = load_optional_tags(instance.root)
                validate_source_categories(sources, categories)
                validate_tags_against_categories(tags, categories)
            url = config.database_url()
            conninfo = db.psycopg_url(url)
            with psycopg.connect(conninfo) as conn:
                if not discovered:
                    print("no reading files found")
                reports: list[LoadReport] = []
                for source, _path, reading in discovered:
                    report = load_reading(
                        conn,
                        reading,
                        source=source,
                        zone=zone,
                        accept_missing=args.accept_missing,
                    )
                    reports.append(report)
                    print(format_load_report(report))
                if not args.no_match:
                    applied_fetched = [r.fetched_at for r in reports if not r.held]
                    match_as_of = max(applied_fetched) if applied_fetched else None
                    match_rep = match_instance(
                        conn,
                        instance=instance,
                        sources=sources,
                        places=places,
                        categories=categories,
                        tags=tags,
                        as_of=match_as_of,
                        zone=zone,
                    )
                    print(format_match_report(match_rep))
        elif args.command == "match":
            as_of = parse_fetched_at(args.as_of) if args.as_of is not None else None
            url = config.database_url()
            conninfo = db.psycopg_url(url)
            with psycopg.connect(conninfo) as conn:
                match_rep = match_instance(
                    conn,
                    instance=instance,
                    sources=sources,
                    as_of=as_of,
                    updated_at=datetime.now(UTC),
                    zone=zone,
                    dry_run=args.dry_run,
                )
            print(format_match_report(match_rep))
        elif args.command == "status":
            as_of = parse_fetched_at(args.as_of) if args.as_of is not None else None
            url = config.database_url()
            conninfo = db.psycopg_url(url)
            with psycopg.connect(conninfo) as conn:
                statuses = get_sources_status(conn, sources, as_of=as_of, zone=zone)
                summary = get_calendar_summary(conn, as_of=as_of, zone=zone)
            if args.as_json:
                print(statuses_to_json(statuses))
            else:
                print(format_sources_status(statuses, summary=summary))
    except RoundLockError as exc:
        print(f"error [lock]: {exc}", file=sys.stderr)
        return EXIT_LOCK
    except RoundStepError as exc:
        print(f"error [{exc.step}]: {exc.detail}", file=sys.stderr)
        return exc.exit_code
    except psycopg.OperationalError as exc:
        # Without an SQLSTATE no server answered, and the message holds its address.
        detail = "database unreachable" if exc.sqlstate is None else sanitize_error_detail(exc)
        print(f"error: {detail}", file=sys.stderr)
        return 1
    except (
        config.ConfigError,
        ContractValidationError,
        FetchError,
        FreezeError,
        IcsVerificationError,
        InstanceConfigError,
        JoinInvariantError,
        LoadError,
        ProblemError,
        ReadStepError,
        ReadingValidationError,
        ReleaseError,
        SandboxUnavailableError,
        UploadScopeError,
        psycopg.Error,
        OSError,
        ValueError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
