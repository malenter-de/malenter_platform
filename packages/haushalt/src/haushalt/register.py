"""Register or update ``core.dataset`` entries from an instance's ``instance.toml``.

Command-line interface::

    python -m haushalt.register --instance <dir>

Reads the database connection URL from :mod:`malenter.config`
(``MALENTER_DATABASE_URL``). Writing ``core.dataset`` requires the database
owner's rights; connecting as a non-owner role fails with a clear error message.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import psycopg

from haushalt.instance import DatasetConfig, InstanceConfig, InstanceConfigError, load_instance
from malenter import config, db

RegisterAction = Literal["created", "updated", "unchanged"]


class RegisterError(ValueError):
    """Raised when datasets cannot be registered in ``core.dataset``."""


@dataclass(frozen=True)
class RegisterOutcome:
    """Result of registering one dataset entry in ``core.dataset``."""

    dataset: DatasetConfig
    action: RegisterAction


@dataclass(frozen=True)
class RegisterResult:
    """Summary of one :func:`register_datasets` run."""

    outcomes: tuple[RegisterOutcome, ...]


def register_datasets(
    connection: psycopg.Connection[Any],
    instance: InstanceConfig,
) -> RegisterResult:
    """Write or update every ``[datasets.<id>]`` entry of ``instance`` in ``core.dataset``.

    Requires the database owner's privileges (write access to ``core.dataset``).
    Runs inside a single transaction so all configured datasets succeed or fail
    together.

    Args:
        connection: Open ``psycopg`` connection with database owner rights.
        instance: Validated instance configuration containing ``[datasets.<id>]``.

    Returns:
        A :class:`RegisterResult` reporting per-dataset actions.

    Raises:
        RegisterError: If ``instance`` defines no datasets or the connection
            lacks the database owner's write privileges on ``core.dataset``.
    """
    if not instance.datasets:
        msg = (
            f"{instance.root / 'instance.toml'}: no [datasets.<id>] entries configured; "
            "add at least one dataset table before registering."
        )
        raise RegisterError(msg)

    outcomes: list[RegisterOutcome] = []
    try:
        with connection.transaction(), connection.cursor() as cur:
            for dataset in instance.datasets:
                # FOR UPDATE enforces UPDATE privilege on core.dataset even when unchanged.
                existing = cur.execute(
                    """
                    SELECT title, description, licence, cadence
                    FROM core.dataset
                    WHERE id = %s
                    FOR UPDATE
                    """,
                    (dataset.id,),
                ).fetchone()
                if existing is None:
                    cur.execute(
                        """
                        INSERT INTO core.dataset (id, title, description, licence, cadence)
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        (
                            dataset.id,
                            dataset.title,
                            dataset.description,
                            dataset.licence,
                            dataset.cadence,
                        ),
                    )
                    outcomes.append(RegisterOutcome(dataset=dataset, action="created"))
                elif (
                    str(existing[0]),
                    str(existing[1]),
                    str(existing[2]),
                    str(existing[3]),
                ) != (
                    dataset.title,
                    dataset.description,
                    dataset.licence,
                    dataset.cadence,
                ):
                    cur.execute(
                        """
                        UPDATE core.dataset
                        SET title = %s, description = %s, licence = %s, cadence = %s
                        WHERE id = %s
                        """,
                        (
                            dataset.title,
                            dataset.description,
                            dataset.licence,
                            dataset.cadence,
                            dataset.id,
                        ),
                    )
                    outcomes.append(RegisterOutcome(dataset=dataset, action="updated"))
                else:
                    outcomes.append(RegisterOutcome(dataset=dataset, action="unchanged"))
    except psycopg.errors.InsufficientPrivilege as exc:
        msg = (
            "Cannot write core.dataset: registering datasets requires the database "
            f"owner's rights ({exc})."
        )
        raise RegisterError(msg) from exc

    return RegisterResult(outcomes=tuple(outcomes))


def format_register_summary(result: RegisterResult) -> str:
    """Format one operator-readable line per registered dataset."""
    return "\n".join(
        f"{outcome.dataset.id}: {outcome.action} "
        f"({outcome.dataset.licence}, {outcome.dataset.cadence}) — {outcome.dataset.title}"
        for outcome in result.outcomes
    )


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
