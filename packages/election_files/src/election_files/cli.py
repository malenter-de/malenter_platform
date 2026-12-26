"""Command-line entry point for ``election-files``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from election_files.codec import reading_to_json
from election_files.dispatch import read_election_file
from election_files.reading import ElectionFileError


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="election-files",
        description="Read official German election files into a neutral JSON reading.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    read_cmd = sub.add_parser("read", help="Read one election file and print its reading as JSON.")
    read_cmd.add_argument(
        "file",
        type=Path,
        help="Path to the election file (.zip, .csv, .xls, or .xlsx).",
    )
    read_cmd.add_argument(
        "--key",
        default=None,
        help="Official municipality key (8-digit AGS, 11-digit key, or 12-digit ARS).",
    )
    read_cmd.add_argument(
        "--companion",
        type=Path,
        default=None,
        help="Path to the companion field-name workbook (.xlsx) for coded CSV downloads.",
    )
    read_cmd.add_argument(
        "--publisher-url",
        default=None,
        help="Publisher download address to record in document metadata.",
    )
    read_cmd.add_argument(
        "--max-member-bytes",
        type=int,
        default=None,
        help=(
            "Maximum decompressed size in bytes allowed per ZIP/XLSX member "
            "(defaults: 64 MiB for federal .zip, 128 MiB for spreadsheets)."
        ),
    )
    read_cmd.add_argument(
        "--indent",
        type=int,
        default=None,
        help="Optional JSON indentation width for human inspection.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Parse CLI arguments, read the requested file and emit JSON to stdout."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "read":
        try:
            reading = read_election_file(
                args.file,
                key=args.key,
                companion=args.companion,
                publisher_url=args.publisher_url,
                max_member_bytes=args.max_member_bytes,
            )
        except ElectionFileError as exc:
            sys.stderr.write(f"error: {exc}\n")
            return 1
        sys.stdout.write(reading_to_json(reading, indent=args.indent))
        sys.stdout.write("\n")
        if any(note.code == "key_not_found" for note in reading.notes):
            sys.stderr.write(
                f"error: official key {args.key!r} matched no rows in {args.file.name}\n"
            )
            return 1
        return 0
    parser.error(f"Unknown command: {args.command}")
    return 2
