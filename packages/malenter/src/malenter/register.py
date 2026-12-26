"""Register or update ``core.dataset`` entries from an instance's ``instance.toml``.

Command-line interface::

    python -m malenter.register --instance <dir>

Reads the database connection URL from :mod:`malenter.config`
(``MALENTER_DATABASE_URL``). Writing ``core.dataset`` requires the database
owner's rights; connecting as a non-owner role fails with a clear error message.
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol

from malenter import config, db

if TYPE_CHECKING:
    import psycopg

DATASET_CADENCES = frozenset({"yearly", "daily", "hourly", "realtime"})
SPDX_LICENCE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+-]*$")
_DATASET_FIELDS = frozenset({"title", "description", "licence", "cadence"})

RegisterAction = Literal["created", "updated", "unchanged"]


class RegisterError(ValueError):
    """Raised when datasets cannot be registered in ``core.dataset``."""


@dataclass(frozen=True)
class DatasetConfig:
    """Validated ``[datasets.<id>]`` section of an instance's ``instance.toml``."""

    id: str
    title: str
    description: str
    licence: str
    cadence: str


class DatasetInstance(Protocol):
    """Structural interface for an instance object carrying dataset declarations."""

    @property
    def root(self) -> Path:
        """Path to the instance directory containing ``instance.toml``."""
        ...

    @property
    def datasets(self) -> tuple[DatasetConfig, ...]:
        """Validated dataset entries declared in ``instance.toml``."""
        ...


@dataclass(frozen=True)
class RegisterOutcome:
    """Result of registering one dataset entry in ``core.dataset``."""

    dataset: DatasetConfig
    action: RegisterAction


@dataclass(frozen=True)
class RegisterResult:
    """Summary of one :func:`register_datasets` run."""

    outcomes: tuple[RegisterOutcome, ...]


def _require_non_empty_str(
    mapping: Mapping[str, Any],
    key: str,
    path: Path,
    field: str,
    error_type: type[ValueError],
) -> str:
    if key not in mapping:
        msg = f"{path}: field {field!r} is missing"
        raise error_type(msg)
    value = mapping[key]
    if not isinstance(value, str) or not value.strip():
        msg = f"{path}: field {field!r} must be a non-empty string"
        raise error_type(msg)
    return value.strip()


def parse_datasets(
    raw: Mapping[str, Any],
    path: Path,
    *,
    error_type: type[ValueError] = ValueError,
) -> tuple[DatasetConfig, ...]:
    """Validate the optional ``[datasets.<id>]`` tables of a parsed ``instance.toml``.

    Args:
        raw: Top-level TOML mapping parsed from ``instance.toml``.
        path: File path included in error messages.
        error_type: Exception subclass raised on validation failure.

    Returns:
        Sorted tuple of validated :class:`DatasetConfig` entries (empty when no
        ``[datasets]`` table is declared).

    Raises:
        ValueError: Or the configured ``error_type``, when any dataset entry or
            field is missing, unknown, or malformed.
    """
    if "datasets" not in raw:
        return ()

    datasets_raw = raw["datasets"]
    if not isinstance(datasets_raw, Mapping):
        msg = f"{path}: field 'datasets' must be a table"
        raise error_type(msg)

    datasets: list[DatasetConfig] = []
    for dataset_id in sorted(datasets_raw):
        if not isinstance(dataset_id, str) or not dataset_id.strip():
            msg = f"{path}: field 'datasets' keys must be non-empty strings"
            raise error_type(msg)
        entry_raw = datasets_raw[dataset_id]
        prefix = f"datasets.{dataset_id}"
        if not isinstance(entry_raw, Mapping):
            msg = f"{path}: field {prefix!r} must be a table"
            raise error_type(msg)
        unknown_fields = sorted(set(entry_raw) - _DATASET_FIELDS)
        if unknown_fields:
            msg = (
                f"{path}: field {f'{prefix}.{unknown_fields[0]}'!r} "
                f"is unknown (allowed: {', '.join(sorted(_DATASET_FIELDS))})"
            )
            raise error_type(msg)
        title = _require_non_empty_str(entry_raw, "title", path, f"{prefix}.title", error_type)
        description = _require_non_empty_str(
            entry_raw, "description", path, f"{prefix}.description", error_type
        )
        licence = _require_non_empty_str(
            entry_raw, "licence", path, f"{prefix}.licence", error_type
        )
        if not SPDX_LICENCE_PATTERN.fullmatch(licence):
            msg = (
                f"{path}: field {f'{prefix}.licence'!r} "
                f"must be an SPDX identifier (for example 'CC-BY-4.0'), got {licence!r}"
            )
            raise error_type(msg)
        cadence = _require_non_empty_str(
            entry_raw, "cadence", path, f"{prefix}.cadence", error_type
        )
        if cadence not in DATASET_CADENCES:
            allowed = ", ".join(sorted(DATASET_CADENCES))
            msg = (
                f"{path}: field {f'{prefix}.cadence'!r} must be one of ({allowed}), got {cadence!r}"
            )
            raise error_type(msg)
        datasets.append(
            DatasetConfig(
                id=dataset_id.strip(),
                title=title,
                description=description,
                licence=licence,
                cadence=cadence,
            )
        )
    return tuple(datasets)


def load_instance_datasets(instance_dir: Path) -> tuple[DatasetConfig, ...]:
    """Read and validate every ``[datasets.<id>]`` table from ``<instance_dir>/instance.toml``.

    Args:
        instance_dir: Path to the instance directory containing ``instance.toml``.

    Returns:
        Sorted tuple of validated :class:`DatasetConfig` entries.

    Raises:
        RegisterError: If ``instance.toml`` is missing, unreadable, or invalid.
    """
    path = instance_dir / "instance.toml"
    if not path.is_file():
        msg = f"Configuration file not found: {path}"
        raise RegisterError(msg)
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        msg = f"{path}: failed to parse TOML: {exc}"
        raise RegisterError(msg) from exc
    if not isinstance(raw, dict):
        msg = f"{path}: expected a TOML table at top level"
        raise RegisterError(msg)
    return parse_datasets(raw, path, error_type=RegisterError)


def register_datasets(
    connection: psycopg.Connection[Any],
    instance: DatasetInstance | Path,
) -> RegisterResult:
    """Write or update every ``[datasets.<id>]`` entry of ``instance`` in ``core.dataset``.

    Requires the database owner's privileges (write access to ``core.dataset``).
    Runs inside a single transaction so all configured datasets succeed or fail
    together.

    Args:
        connection: Open ``psycopg`` connection with database owner rights.
        instance: Validated instance configuration (carrying ``root`` and
            ``datasets``) or a path to the instance directory.

    Returns:
        A :class:`RegisterResult` reporting per-dataset actions.

    Raises:
        RegisterError: If ``instance`` defines no datasets or the connection
            lacks the database owner's write privileges on ``core.dataset``.
    """
    if isinstance(instance, Path):
        root = instance
        datasets = load_instance_datasets(instance)
    else:
        root = instance.root
        datasets = instance.datasets

    if not datasets:
        msg = (
            f"{root / 'instance.toml'}: no [datasets.<id>] entries configured; "
            "add at least one dataset table before registering."
        )
        raise RegisterError(msg)

    import psycopg

    outcomes: list[RegisterOutcome] = []
    try:
        with connection.transaction(), connection.cursor() as cur:
            for dataset in datasets:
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


def _build_parser(prog: str = "python -m malenter.register") -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Register or update core.dataset entries from an instance's instance.toml.",
    )
    parser.add_argument(
        "--instance",
        type=Path,
        required=True,
        help="Path to the instance directory (containing instance.toml).",
    )
    return parser


def run_register_cli(
    argv: Sequence[str] | None = None,
    *,
    prog: str = "python -m malenter.register",
    load_instance: Callable[[Path], DatasetInstance] | None = None,
) -> int:
    """Run a dataset registration CLI.

    Args:
        argv: Argument vector without program name; defaults to ``sys.argv[1:]``.
        prog: Program name shown in ``--help`` and usage messages.
        load_instance: Optional loader validating the full instance file before
            connecting; defaults to :func:`load_instance_datasets`.

    Returns:
        ``0`` on success, ``1`` on any configuration, privilege or database error.
    """
    import psycopg

    args = _build_parser(prog=prog).parse_args(argv)
    try:
        target: DatasetInstance | Path
        if load_instance is not None:
            target = load_instance(args.instance)
        else:
            # Validate instance.toml before opening a database connection.
            load_instance_datasets(args.instance)
            target = args.instance
        url = config.database_url()
        conninfo = db.psycopg_url(url)
        with psycopg.connect(conninfo) as conn:
            result = register_datasets(conn, target)
    except (
        config.ConfigError,
        RegisterError,
        psycopg.Error,
        OSError,
        ValueError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(format_register_summary(result))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``python -m malenter.register`` CLI.

    Args:
        argv: Argument vector without program name; defaults to ``sys.argv[1:]``.

    Returns:
        ``0`` on success, ``1`` on any configuration, privilege or database error.
    """
    return run_register_cli(argv)


if __name__ == "__main__":
    raise SystemExit(main())
