"""Command-line interface for ``python -m wahlen``.

Usage::

    python -m wahlen freeze --instance <name> --archive <folder> --out <folder> \\
        [--spec <path>] [--release-label <label>] [--released-at <iso-datetime>]
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from election_files import ElectionFileError
from malenter.freeze import YAML_ERROR, ContractValidationError
from malenter.instance import InstanceConfigError
from wahlen.checks import CheckFailureError
from wahlen.freeze import SourceHashMismatchError, freeze_instance
from wahlen.instance import resolve_instance_dir
from wahlen.model import ReadingContradictionError
from wahlen.parties import PartyMappingError
from wahlen.places import PlaceAssignmentError, PlaceConfigError


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m wahlen",
        description="Build checked election answers and frozen read-API JSON files.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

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
        type=Path,
        required=True,
        help="Archive root folder holding the declared election files.",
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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``wahlen`` CLI; return 0 on success and 1 on error."""
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        if args.command == "freeze":
            instance_dir = resolve_instance_dir(args.instance)
            written = freeze_instance(
                instance_dir,
                args.archive,
                args.out,
                spec_path=args.spec,
                release_label=args.release_label,
                released_at=args.released_at,
            )
            print(f"Wrote {len(written)} frozen election answer(s) to {args.out}")
            return 0
    except (
        CheckFailureError,
        ContractValidationError,
        ElectionFileError,
        FileNotFoundError,
        InstanceConfigError,
        PartyMappingError,
        PlaceAssignmentError,
        PlaceConfigError,
        ReadingContradictionError,
        SourceHashMismatchError,
        ValueError,
        YAML_ERROR,
    ) as exc:
        print(f"wahlen error: {exc}", file=sys.stderr)
        return 1

    return 1
