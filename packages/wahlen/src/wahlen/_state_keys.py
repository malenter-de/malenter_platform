"""Shared validation helpers for two-digit German state keys in rule tables."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from malenter.instance import field_error

_STATE_KEY_RE = re.compile(r"^\d{2}$")


def parse_optional_states(
    raw_val: Any,
    path: Path,
    field_name: str,
) -> tuple[str, ...] | None:
    """Parse an optional non-empty, duplicate-free list of two-digit non-zero state keys."""
    if raw_val is None:
        return None
    if not isinstance(raw_val, list) or not raw_val:
        raise field_error(
            path,
            field_name,
            "must be a non-empty list of two-digit state keys",
        )
    parsed: list[str] = []
    seen: set[str] = set()
    for idx, val in enumerate(raw_val):
        if not isinstance(val, str) or not _STATE_KEY_RE.fullmatch(val) or val == "00":
            raise field_error(
                path,
                f"{field_name}[{idx}]",
                f"must be a two-digit non-zero state key, got {val!r}",
            )
        if val in seen:
            raise field_error(
                path,
                field_name,
                f"must not contain duplicate state key {val!r}",
            )
        seen.add(val)
        parsed.append(val)
    return tuple(parsed)


def same_scope_state_overlap(
    first: tuple[str, ...] | None,
    second: tuple[str, ...] | None,
) -> tuple[str, ...] | None:
    """Return overlapping state keys when two rules share a scope level, else ``None``.

    Returns ``()`` when both rules are unscoped (apply to all states), a non-empty
    tuple of overlapping state keys when both are state-scoped and share at least
    one state, and ``None`` when they are disjoint or one is state-scoped while
    the other is unscoped (where the state-scoped rule takes precedence).
    """
    if first is None and second is None:
        return ()
    if first is not None and second is not None:
        shared = tuple(sorted(set(first) & set(second)))
        return shared if shared else None
    return None


def contradicts_shared_states(
    shared_states: tuple[str, ...] | None,
    instance_states: tuple[str, ...] | None,
) -> tuple[str, ...] | None:
    """Return overlapping state keys when an instance rule contradicts a shared rule."""
    if shared_states is None:
        return () if instance_states is None else tuple(sorted(instance_states))
    if instance_states is None:
        return tuple(sorted(shared_states))
    shared = tuple(sorted(set(shared_states) & set(instance_states)))
    return shared if shared else None


def format_states_label(states: tuple[str, ...] | None) -> str:
    """Format a state tuple for diagnostic messages."""
    if not states:
        return "all states"
    joined = ", ".join(repr(s) for s in states)
    return f"state(s) {joined}"


__all__ = [
    "contradicts_shared_states",
    "format_states_label",
    "parse_optional_states",
    "same_scope_state_overlap",
]
