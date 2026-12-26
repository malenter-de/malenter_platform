"""Command-line interface for the ``bevoelkerung`` application package.

Usage::

    python -m bevoelkerung load --instance <dir> --source <id> \\
        --fetched-at <ISO date or time> [--verify-timeline <csv>] <file>...
    python -m bevoelkerung release --instance <dir> --out <dir> \\
        --released-by <name> [--note <text>]
    python -m bevoelkerung freeze --release <label|latest> --out <dir> \\
        [--spec <path>]

Delegates argument parsing, database setup and error handling to
:mod:`malenter.cli`, reading ``MALENTER_DATABASE_URL`` through
:mod:`malenter.config` and nowhere else. Exits ``0`` on success and ``1`` on
any error, printing the reason to ``stderr``.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from bevoelkerung.freeze import DEFAULT_SPEC_PATH, freeze_release
from bevoelkerung.instance import load_instance, load_source
from bevoelkerung.load import (
    PopulationLoadResult,
    load_prepared,
    prepare_files,
    read_timeline_file,
)
from bevoelkerung.reader import WorkbookError
from bevoelkerung.release import DATASET_ID, format_release_summary, release
from malenter.cli import DatasetCliSpec


def format_summary(result: PopulationLoadResult) -> str:
    """Render one summary line for a loaded population file."""
    return (
        f"{result.reference_date.isoformat()}: {result.action} "
        f"({result.residents} residents, {result.basis}, document {result.document_id})"
    )


def _configure_load_parser(load_parser: argparse.ArgumentParser) -> None:
    load_parser.add_argument(
        "--verify-timeline",
        type=Path,
        default=None,
        help=(
            "Updated regional-database timeline CSV proving agreement when a corrected "
            "workbook changes residents or basis while a second source is loaded."
        ),
    )


def _prepare_load_kwargs(args: argparse.Namespace) -> dict[str, Any]:
    if args.verify_timeline is None:
        return {"verify_timeline": None, "verify_timeline_name": None}
    instance = load_instance(args.instance)
    timeline, _digest, _size = read_timeline_file(
        args.verify_timeline,
        intake_exceptions=instance.intake_exceptions,
    )
    return {
        "verify_timeline": timeline,
        "verify_timeline_name": args.verify_timeline.name,
    }


_CLI_SPEC = DatasetCliSpec(
    prog="python -m bevoelkerung",
    description="Load official municipal population statistics into the open data platform database.",
    dataset_id=DATASET_ID,
    default_spec_path=DEFAULT_SPEC_PATH,
    load_help="Read one or more population workbooks or time-series CSVs and load them into the database.",
    load_files_help=(
        "One or more official population .xlsx workbooks or regional-database CSV exports to read and load."
    ),
    missing_file_label="Population file",
    release_help="Release loaded population figures into published and write the dataset files.",
    freeze_help="Write frozen population read-API answers as validated UTF-8 JSON files.",
    freeze_release_example="2026-12-17.1",
    load_source=load_source,
    prepare_files=prepare_files,
    load_prepared=load_prepared,
    format_load_summary=format_summary,
    release_fn=release,
    format_release_summary=format_release_summary,
    freeze_release_fn=freeze_release,
    configure_load_parser=_configure_load_parser,
    prepare_load_kwargs=_prepare_load_kwargs,
    caught_exceptions=(WorkbookError,),
)


main = _CLI_SPEC.main


if __name__ == "__main__":
    raise SystemExit(main())
