"""Command-line interface for ``python -m wahlen``.

Usage::

    python -m wahlen read <file> [--key <official-key>] [--area-name <name>] \\
        [--companion <field-names.xlsx>] [--state-prefix <prefix>] \\
        [--publisher-url <url>] [--max-member-bytes <n>] [--indent <n>] \\
        [--instance <name>]
    python -m wahlen load --instance <name> --source <id> --fetched-at <iso-date> \\
        [--companion <field-names.xlsx>] <file> [<file> ...]
    python -m wahlen release --instance <name> --out <folder> --released-by <name> \\
        [--note <text>] [--spec <path>]
    python -m wahlen freeze --instance <name> --archive [NAME=]<folder> [...] --out <folder> \\
        [--spec <path>] [--release-label <label>] [--released-at <iso-datetime>]
    python -m wahlen records --instance <name> [--today YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path

import psycopg

from election_files import ElectionFileError, reading_to_json
from malenter.areas import AreaError
from malenter.config import ConfigError, database_url
from malenter.db import psycopg_url
from malenter.freeze import YAML_ERROR, ContractValidationError, ProblemError
from malenter.instance import InstanceConfigError, load_instance
from malenter.intake import IntakeError, IntakeException
from malenter.load import LoadError
from malenter.release import ReleaseError
from malenter.sandbox import SandboxError
from wahlen.checks import CheckFailureError
from wahlen.freeze import freeze_instance
from wahlen.instance import check_records_freshness, resolve_instance_dir
from wahlen.load import load_election_files
from wahlen.model import ReadingContradictionError
from wahlen.parties import PartyMappingError
from wahlen.places import PlaceAssignmentError, PlaceConfigError
from wahlen.reader import read_election_file_sandboxed
from wahlen.release import format_wahlen_release_summary
from wahlen.release import release as release_elections
from wahlen.verified_sources import SourceHashMismatchError


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m wahlen",
        description="Build checked election answers and frozen read-API JSON files.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    read_p = sub.add_parser(
        "read",
        help="Read one election file inside the safe-intake sandbox and print neutral JSON.",
    )
    read_p.add_argument(
        "file",
        type=Path,
        help="Path to the election file (.zip, .csv, .xls, .xlsx, .js, .html, .htm, or .pdf).",
    )
    read_p.add_argument(
        "--format",
        dest="source_format",
        default=None,
        help="Registered election_files format name (defaults to registry lookup by file kind).",
    )
    read_p.add_argument(
        "--key",
        default=None,
        help="Official municipality key (8-digit AGS, 11-digit key, or 12-digit ARS).",
    )
    read_p.add_argument(
        "--area-name",
        default=None,
        help="Municipality or area name when a local result page covers more than one area.",
    )
    read_p.add_argument(
        "--companion",
        type=Path,
        default=None,
        help="Path to the companion field-name workbook (.xlsx) for coded CSV downloads.",
    )
    read_p.add_argument(
        "--state-prefix",
        default=None,
        help="Optional state/region digit prefix for spreadsheets with short county+municipality keys.",
    )
    read_p.add_argument(
        "--publisher-url",
        default=None,
        help="Publisher download address to record in document metadata.",
    )
    read_p.add_argument(
        "--max-member-bytes",
        type=int,
        default=None,
        help=(
            "Maximum decompressed size in bytes allowed per ZIP/XLSX member "
            "(defaults: 64 MiB for federal .zip, 128 MiB for spreadsheets)."
        ),
    )
    read_p.add_argument(
        "--indent",
        type=int,
        default=None,
        help="Optional JSON indentation width for human inspection.",
    )
    read_p.add_argument(
        "--instance",
        default=None,
        help="Optional instance directory or name for reviewed [[intake.exceptions]] entries.",
    )

    freeze_p = sub.add_parser(
        "freeze",
        help="Read archived election files, verify hashes and checks, and write frozen JSON answers.",
    )
    freeze_p.add_argument(
        "--instance",
        required=True,
        help="Instance directory path or bare instance name under instances/.",
    )
    freeze_p.add_argument(
        "--archive",
        action="append",
        required=True,
        help=(
            "Archive root folder as NAME=PATH (repeatable per publisher) or a "
            "single unnamed PATH for instances without named archive roots."
        ),
    )
    freeze_p.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Output root directory for frozen v1/elections JSON files.",
    )
    freeze_p.add_argument(
        "--spec",
        type=Path,
        default=None,
        help="Optional path to spec/api/wahlen.openapi.yaml.",
    )
    freeze_p.add_argument(
        "--release-label",
        default=None,
        help="Optional release label YYYY-MM-DD.N (defaults deterministically from source dates).",
    )
    freeze_p.add_argument(
        "--released-at",
        default=None,
        help="Optional UTC ISO-8601 timestamp (defaults deterministically from source dates).",
    )
    freeze_p.add_argument(
        "--catalogue",
        type=Path,
        default=None,
        help="Optional shared source catalogue directory (defaults to the shipped catalogue).",
    )

    records_p = sub.add_parser(
        "records",
        help="List coming-election, council or direct-votes records older than 120 days or past.",
    )
    records_p.add_argument(
        "--instance",
        required=True,
        help="Instance directory path or bare instance name under instances/.",
    )
    records_p.add_argument(
        "--catalogue",
        type=Path,
        default=None,
        help="Optional shared source catalogue directory (defaults to the shipped catalogue).",
    )
    records_p.add_argument(
        "--today",
        type=date.fromisoformat,
        default=None,
        help="Reference date YYYY-MM-DD (defaults to today in UTC).",
    )

    load_p = sub.add_parser(
        "load",
        help="Read archived election files inside the sandbox, check them and load into Postgres.",
    )
    load_p.add_argument(
        "--instance",
        required=True,
        help="Instance directory path or bare instance name under instances/.",
    )
    load_p.add_argument(
        "--source",
        required=True,
        help="Publisher source TOML id or filename stem under instances/<name>/sources/.",
    )
    load_p.add_argument(
        "--fetched-at",
        required=True,
        help="ISO date (YYYY-MM-DD) or ISO timestamp when the archived file was fetched.",
    )
    load_p.add_argument(
        "--companion",
        type=Path,
        default=None,
        help="Optional explicit companion field-name workbook (.xlsx) for a coded CSV.",
    )
    load_p.add_argument(
        "--election-source",
        default=None,
        help=(
            "Optional source id from elections/sources.toml to select one declaration "
            "(two declarations sharing one file SHA-256 are not supported yet)."
        ),
    )
    load_p.add_argument(
        "--catalogue",
        type=Path,
        default=None,
        help="Optional shared source catalogue directory (defaults to the shipped catalogue).",
    )
    load_p.add_argument(
        "files",
        nargs="+",
        type=Path,
        help="One or more archived election files (.zip, .csv, .xls, or .xlsx).",
    )

    release_p = sub.add_parser(
        "release",
        help="Release checked elections into published.wahlen_*, open files and frozen API answers.",
    )
    release_p.add_argument(
        "--instance",
        required=True,
        help="Instance directory path or bare instance name under instances/.",
    )
    release_p.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Output root directory; release files are written into <out>/wahlen/<label>/.",
    )
    release_p.add_argument(
        "--released-by",
        required=True,
        help="Name of the person releasing this version (recorded in core.release).",
    )
    release_p.add_argument(
        "--note",
        default=None,
        help="Optional release note describing what changed since the previous release.",
    )
    release_p.add_argument(
        "--spec",
        type=Path,
        default=None,
        help="Optional path to spec/api/wahlen.openapi.yaml.",
    )
    release_p.add_argument(
        "--catalogue",
        type=Path,
        default=None,
        help="Optional shared source catalogue directory (defaults to the shipped catalogue).",
    )
    return parser


def _parse_archive_args(raw_archives: Sequence[str]) -> Path | dict[str, Path]:
    named: dict[str, Path] = {}
    unnamed: list[Path] = []
    for entry in raw_archives:
        if "=" in entry:
            name, raw_path = entry.split("=", 1)
            name = name.strip()
            raw_path = raw_path.strip()
            if not name or not raw_path:
                raise ValueError(f"Invalid --archive specification {entry!r}; expected NAME=PATH")
            if name in named:
                raise ValueError(f"Duplicate --archive name {name!r}")
            named[name] = Path(raw_path).expanduser()
        else:
            unnamed.append(Path(entry).expanduser())
    if named and unnamed:
        raise ValueError(
            "Cannot mix named (--archive NAME=PATH) and unnamed (--archive PATH) roots"
        )
    if named:
        return named
    if len(unnamed) != 1:
        raise ValueError("Pass one unnamed --archive PATH or use --archive NAME=PATH for each root")
    return unnamed[0]


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``wahlen`` CLI; return 0 on success and 1 on error or stale/past records."""
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        if args.command == "read":
            intake_exceptions: tuple[IntakeException, ...] = ()
            if args.instance is not None:
                intake_exceptions = load_instance(
                    resolve_instance_dir(args.instance)
                ).intake_exceptions
            reading = read_election_file_sandboxed(
                args.file,
                source_format=args.source_format,
                key=args.key,
                area_name=args.area_name,
                companion=args.companion,
                publisher_url=args.publisher_url,
                max_member_bytes=args.max_member_bytes,
                state_prefix=args.state_prefix,
                intake_exceptions=intake_exceptions,
            )
            sys.stdout.write(reading_to_json(reading, indent=args.indent))
            sys.stdout.write("\n")
            if any(note.code == "key_not_found" for note in reading.notes):
                print(
                    f"wahlen error: official key {args.key!r} matched no rows in {args.file.name}",
                    file=sys.stderr,
                )
                return 1
            return 0
        if args.command == "freeze":
            instance_dir = resolve_instance_dir(args.instance)
            archives = _parse_archive_args(args.archive)
            written = freeze_instance(
                instance_dir,
                archives,
                args.out,
                spec_path=args.spec,
                release_label=args.release_label,
                released_at=args.released_at,
                catalogue_dir=args.catalogue,
            )
            print(f"Wrote {len(written)} frozen election answer(s) to {args.out}")
            return 0
        if args.command == "load":
            instance_dir = resolve_instance_dir(args.instance)
            conninfo = psycopg_url(database_url())
            with psycopg.connect(conninfo) as conn:
                results = load_election_files(
                    conn,
                    instance_dir=instance_dir,
                    source_id=args.source,
                    files=args.files,
                    fetched_at=args.fetched_at,
                    companion=args.companion,
                    election_source_id=args.election_source,
                    catalogue_dir=args.catalogue,
                )
            for res in results:
                print(
                    f"{res.election_slug} ({res.source_key}, {res.role}): "
                    f"{res.action} load_id={res.load_id} version={res.version}"
                )
            return 0
        if args.command == "release":
            instance_dir = resolve_instance_dir(args.instance)
            instance = load_instance(instance_dir)
            conninfo = psycopg_url(database_url())
            with psycopg.connect(conninfo) as conn:
                rel_result = release_elections(
                    conn,
                    instance,
                    released_by=args.released_by,
                    out_dir=args.out,
                    note=args.note,
                    spec_path=args.spec,
                    catalogue_dir=args.catalogue,
                )
            print(format_wahlen_release_summary(rel_result))
            return 0
        if args.command == "records":
            instance_dir = resolve_instance_dir(args.instance)
            today = args.today if args.today is not None else datetime.now(UTC).date()
            findings = check_records_freshness(
                instance_dir, today=today, catalogue_dir=args.catalogue
            )
            if findings:
                for finding in findings:
                    print(finding.format_line())
                return 1
            print(f"All election records for {instance_dir} are current as of {today.isoformat()}.")
            return 0
    except (
        AreaError,
        CheckFailureError,
        ConfigError,
        ContractValidationError,
        ElectionFileError,
        FileNotFoundError,
        InstanceConfigError,
        IntakeError,
        LoadError,
        OSError,
        PartyMappingError,
        PlaceAssignmentError,
        PlaceConfigError,
        ProblemError,
        ReadingContradictionError,
        ReleaseError,
        SandboxError,
        SourceHashMismatchError,
        ValueError,
        YAML_ERROR,
        psycopg.Error,
    ) as exc:
        print(f"wahlen error: {exc}", file=sys.stderr)
        return 1

    return 1
