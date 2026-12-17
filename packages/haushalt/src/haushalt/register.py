"""Register or update ``core.dataset`` entries from an instance's ``instance.toml``.

Command-line interface::

    python -m haushalt.register --instance <dir>

Delegates the dataset registration logic to :mod:`malenter.register` while
validating the full instance file through :func:`haushalt.instance.load_instance`.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

import psycopg

from haushalt.instance import InstanceConfigError, load_instance
from malenter import config, db
from malenter.register import (
    RegisterAction,
    RegisterError,
    RegisterOutcome,
    RegisterResult,
    format_register_summary,
    register_datasets,
)

__all__ = [
    "RegisterAction",
    "RegisterError",
    "RegisterOutcome",
    "RegisterResult",
    "format_register_summary",
    "main",
    "register_datasets",
]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m haushalt.register",
        description="Register or update core.dataset entries from an instance's instance.toml.",
    )
    parser.add_argument(
        "--instance",
        type=Path,
        required=True,
        help="Path to the instance directory (containing instance.toml).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``python -m haushalt.register`` CLI.

    Args:
        argv: Argument vector without program name; defaults to ``sys.argv[1:]``.

    Returns:
        ``0`` on success, ``1`` on any configuration, privilege or database error.
    """
    args = _build_parser().parse_args(argv)
    try:
        instance = load_instance(args.instance)
        url = config.database_url()
        conninfo = db.psycopg_url(url)
        with psycopg.connect(conninfo) as conn:
            result = register_datasets(conn, instance)
    except (
        config.ConfigError,
        InstanceConfigError,
        RegisterError,
        psycopg.Error,
        OSError,
        ValueError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(format_register_summary(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
