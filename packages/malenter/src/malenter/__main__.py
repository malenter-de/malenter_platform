"""Command-line interface for the core ``malenter`` package.

Usage::

    python -m malenter db upgrade [revision]
    python -m malenter db current [--verbose]
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from malenter import config, db


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m malenter",
        description="Core operations for the open data platform.",
    )
    subparsers = parser.add_subparsers(dest="group", required=True)

    db_parser = subparsers.add_parser("db", help="Manage database migrations.")
    db_sub = db_parser.add_subparsers(dest="db_command", required=True)

    upgrade_parser = db_sub.add_parser("upgrade", help="Migrate the database forward.")
    upgrade_parser.add_argument(
        "revision",
        nargs="?",
        default="head",
        help="Target revision (default: head).",
    )

    current_parser = db_sub.add_parser("current", help="Print the current database revision.")
    current_parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Show detailed revision information.",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``python -m malenter`` CLI.

    Args:
        argv: Argument vector without the program name; defaults to ``sys.argv[1:]``.

    Returns:
        Process exit status (``0`` on success, ``2`` on configuration error).
    """
    args = _build_parser().parse_args(argv)
    try:
        url = config.database_url()
    except config.ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.group == "db":
        if args.db_command == "upgrade":
            db.upgrade(url, args.revision)
        elif args.db_command == "current":
            db.current(url, verbose=args.verbose)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
