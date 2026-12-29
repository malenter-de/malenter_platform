"""Command-line entry point: ``python -m event_feeds read <file> --format <format>``."""

from __future__ import annotations

import argparse
import hashlib
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from event_feeds.errors import EventFeedsError, SizeLimitError
from event_feeds.models import DEFAULT_MAX_BYTES
from event_feeds.reader import read_file


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m event_feeds")
    subparsers = parser.add_subparsers(dest="command", required=True)

    read_parser = subparsers.add_parser("read", help="Read one calendar file and print JSON")
    read_parser.add_argument("file", help="Path to the calendar file")
    read_parser.add_argument("--format", dest="fmt", required=True, help="Calendar format")
    read_parser.add_argument("--zone", default="Europe/Berlin", help="Target IANA time zone")
    read_parser.add_argument(
        "--country",
        default="DE",
        help="ISO 3166-1 alpha-2 country code for phone matching (default: DE)",
    )
    read_parser.add_argument(
        "--utc-is-local",
        action="store_true",
        help="Treat UTC-labelled times as local wall-clock times in --zone",
    )
    read_parser.add_argument(
        "--ignore-end",
        action="store_true",
        help="Drop end times from every event",
    )
    read_parser.add_argument(
        "--midnight-is-untimed",
        action="store_true",
        help="Read a single event's start at 0:00 as a date without a time",
    )
    read_parser.add_argument(
        "--empty-page-text",
        default="",
        help="Text marking a non-calendar response as empty",
    )
    read_parser.add_argument(
        "--refusal-text",
        action="append",
        default=[],
        help="Text marking a response as refused (repeatable)",
    )
    read_parser.add_argument(
        "--skip-title",
        action="append",
        default=[],
        help="Event title to skip (repeatable)",
    )
    read_parser.add_argument(
        "--cancelled-prefix",
        action="append",
        default=[],
        help="Title prefix marking an event as cancelled (repeatable)",
    )
    read_parser.add_argument(
        "--rss-title-pattern",
        default=None,
        help="Regex with named groups to extract dates/times from RSS item titles",
    )
    read_parser.add_argument(
        "--max-bytes",
        type=int,
        default=DEFAULT_MAX_BYTES,
        help="Maximum allowed input size in bytes",
    )
    read_parser.add_argument(
        "--fetched-at",
        default=None,
        help="ISO 8601 fetch timestamp with offset (default: current UTC time)",
    )
    read_parser.add_argument(
        "--address",
        default="",
        help="Source address recorded in the reading",
    )
    read_parser.add_argument(
        "--sha256",
        default=None,
        help="Expected SHA-256 hex digest (default: computed from the file when state is ok)",
    )
    read_parser.add_argument(
        "--fetch-state",
        default="ok",
        choices=("ok", "refused", "unreachable"),
        help="Fetch outcome state",
    )
    return parser


def _hash_bounded(path: Path, max_bytes: int) -> str:
    if path.stat().st_size > max_bytes:
        raise SizeLimitError("input exceeds maximum byte limit")
    with path.open("rb") as fh:
        raw = fh.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise SizeLimitError("input exceeds maximum byte limit")
    return hashlib.sha256(raw).hexdigest()


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return an exit status code."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    fetched_at = args.fetched_at or datetime.now(UTC).isoformat()
    file_path = Path(args.file)

    try:
        sha256 = args.sha256
        if sha256 is None and args.fetch_state == "ok":
            sha256 = _hash_bounded(file_path, args.max_bytes)

        fetch: dict[str, object] = {
            "fetched_at": fetched_at,
            "address": args.address,
            "sha256": sha256,
            "state": args.fetch_state,
        }
        options: dict[str, object] = {
            "zone": args.zone,
            "country": args.country,
            "quirks": {
                "utc_is_local": bool(args.utc_is_local),
                "ignore_end": bool(args.ignore_end),
                "midnight_is_untimed": bool(args.midnight_is_untimed),
                "empty_page_text": args.empty_page_text,
                "refusal_texts": list(args.refusal_text),
                "skip_titles": list(args.skip_title),
                "cancelled_prefixes": list(args.cancelled_prefix),
            },
            "rss_title_pattern": args.rss_title_pattern,
            "max_bytes": args.max_bytes,
        }
        result_json = read_file(str(file_path), fetch, args.fmt, options)
        print(result_json)
    except EventFeedsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except OSError:
        print("error: could not open input file", file=sys.stderr)
        return 1
    except Exception:
        print("error: unexpected error while reading calendar file", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
