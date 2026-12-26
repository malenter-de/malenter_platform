"""Command-line interface for the ``beteiligungen`` application package.

Usage::

    python -m beteiligungen load --instance <dir> --source <id> \\
        --fetched-at <ISO date or time> \\
        (--plan-year YYYY | --supplement-year YYYY | --accounts-year YYYY) \\
        <file>...
    python -m beteiligungen release --instance <dir> --out <dir> \\
        --released-by <name> [--note <text>]
    python -m beteiligungen freeze --release <label|latest> --out <dir> \\
        [--spec <path>]

Delegates argument parsing, database setup and error handling to
:mod:`malenter.cli`, reading ``MALENTER_DATABASE_URL`` through
:mod:`malenter.config` and nowhere else.
"""

from __future__ import annotations

import argparse
from typing import Any

from beteiligungen.freeze import DEFAULT_SPEC_PATH, freeze_release
from beteiligungen.instance import load_holdings_source
from beteiligungen.load import HoldingsLoadResult, load_prepared, prepare_files
from beteiligungen.release import DATASET_ID, format_holdings_release_summary, release
from malenter.cli import DatasetCliSpec
from malenter.organisations import OrganisationError


def format_summary(result: HoldingsLoadResult) -> str:
    """Render one summary line for a loaded holdings overview document."""
    skipped_note = f", {len(result.skipped_pages)} skipped page(s)" if result.skipped_pages else ""
    return (
        f"{result.filename} ({result.document_kind} {result.document_year}): {result.action} "
        f"({result.facts_loaded} fact(s), {result.sum_checks_loaded} sum check(s)"
        f"{skipped_note}, document {result.document_id})"
    )


def _configure_load_parser(load_parser: argparse.ArgumentParser) -> None:
    group = load_parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--plan-year",
        type=int,
        default=None,
        help="Budget plan year when loading a budget_plan PDF.",
    )
    group.add_argument(
        "--supplement-year",
        type=int,
        default=None,
        help="Budget year when loading a supplementary_budget PDF.",
    )
    group.add_argument(
        "--accounts-year",
        type=int,
        default=None,
        help="Closing fiscal year when loading an annual_accounts PDF.",
    )


def _prepare_file_kwargs(args: argparse.Namespace) -> dict[str, Any]:
    if args.plan_year is not None:
        return {"document_kind": "budget_plan", "document_year": args.plan_year}
    if args.supplement_year is not None:
        return {"document_kind": "supplementary_budget", "document_year": args.supplement_year}
    return {"document_kind": "annual_accounts", "document_year": args.accounts_year}


_CLI_SPEC = DatasetCliSpec(
    prog="python -m beteiligungen",
    description="Load, release and freeze municipal organisations and holdings figures.",
    dataset_id=DATASET_ID,
    default_spec_path=DEFAULT_SPEC_PATH,
    load_help="Read one or more holdings overview PDFs in the sandbox and load them into the database.",
    load_files_help="One or more budget plan, supplementary budget or annual accounts PDFs.",
    missing_file_label="Holdings document",
    release_help="Release organisations, relations, yearly holding facts and checks into published.",
    freeze_help="Write frozen organisations and holdings read-API answers as validated UTF-8 JSON.",
    freeze_release_example="2026-12-26.1",
    load_source=load_holdings_source,
    prepare_files=prepare_files,
    load_prepared=load_prepared,
    format_load_summary=format_summary,
    release_fn=release,
    format_release_summary=format_holdings_release_summary,
    freeze_release_fn=freeze_release,
    configure_load_parser=_configure_load_parser,
    prepare_file_kwargs=_prepare_file_kwargs,
    caught_exceptions=(OrganisationError,),
)

main = _CLI_SPEC.main


if __name__ == "__main__":
    raise SystemExit(main())
