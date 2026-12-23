"""Pytest plugin selecting every test that requests an archive fixture.

Loaded via ``pytest -p malenter._archive_plugin packages`` by
``just test-archive`` so no fixed list of test files lives in code and every
archive-reading test (including PostgreSQL-backed archive tests and any new
archive test added later) is discovered automatically.
"""

from __future__ import annotations

from typing import Any

ARCHIVE_FIXTURES: frozenset[str] = frozenset(
    {
        "archive",
        "population_archive",
        "population_history_archive",
        "finanzstatistik_archive",
    }
)


def pytest_collection_modifyitems(config: Any, items: list[Any]) -> None:
    """Keep only test items whose fixture list includes at least one archive fixture."""
    selected: list[Any] = []
    deselected: list[Any] = []
    for item in items:
        fixturenames = set(getattr(item, "fixturenames", ()))
        if ARCHIVE_FIXTURES & fixturenames:
            selected.append(item)
        else:
            deselected.append(item)
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = selected
