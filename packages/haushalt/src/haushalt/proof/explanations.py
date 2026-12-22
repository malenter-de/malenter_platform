"""Say why a released figure may differ from the printed one.

Two sources explain a difference, both reviewed files of the instance:
``corrections.toml``, whose amends change a released amount on purpose, and
``proof.toml``, which names the places where a document contradicts itself
and no correction applies.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

FINDING_CAUSES = ("document", "rounding")
_FINDING_FIELDS = frozenset({"plan_year", "check", "row", "cause", "reason", "cells"})
_CELL_FIELDS = frozenset({"column", "printed", "released"})
_SKIP_FIELDS = frozenset({"plan_year", "check", "reason"})


class ProofConfigError(ValueError):
    """Raised when ``proof.toml`` is malformed."""


@dataclass(frozen=True)
class Known:
    """One cell a reviewed finding expects to differ, with both values pinned."""

    plan_year: int
    check: str
    row: str
    column: str
    printed: int | None
    released: int | None
    cause: str
    reason: str


@dataclass(frozen=True)
class Explanations:
    """The instance's ``proof.toml``."""

    known: tuple[Known, ...] = ()
    not_compared: Mapping[tuple[int, str], str] | None = None


def _fields(entry: Mapping[str, Any], allowed: frozenset[str], where: str) -> None:
    unknown = set(entry) - allowed
    if unknown:
        raise ProofConfigError(f"{where}: unknown field(s) {', '.join(sorted(unknown))}")


def load_explanations(path: Path) -> Explanations:
    """Read ``proof.toml``; a missing file explains nothing.

    Raises:
        ProofConfigError: If an entry misses a field or names an unknown one.
    """
    if not path.is_file():
        return Explanations(not_compared={})
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    _fields(data, frozenset({"finding", "not_compared"}), str(path))
    known: list[Known] = []
    skipped: dict[tuple[int, str], str] = {}
    try:
        for number, entry in enumerate(data.get("finding", []), start=1):
            where = f"{path}: finding {number}"
            _fields(entry, _FINDING_FIELDS, where)
            cause = entry.get("cause", "document")
            if cause not in FINDING_CAUSES or not str(entry["reason"]).strip():
                raise ProofConfigError(f"{where}: needs a reason and a cause of {FINDING_CAUSES}")
            for cell in entry["cells"]:
                _fields(cell, _CELL_FIELDS, where)
                known.append(
                    Known(
                        int(entry["plan_year"]),
                        str(entry["check"]),
                        str(entry["row"]),
                        str(cell["column"]),
                        cell.get("printed"),
                        cell.get("released"),
                        cause,
                        str(entry["reason"]),
                    )
                )
        for entry in data.get("not_compared", []):
            _fields(entry, _SKIP_FIELDS, f"{path}: not_compared")
            skipped[(int(entry["plan_year"]), str(entry["check"]))] = str(entry["reason"])
    except KeyError as error:
        raise ProofConfigError(f"{path}: missing field {error}") from error
    return Explanations(tuple(known), skipped)
