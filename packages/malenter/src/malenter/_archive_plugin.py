"""Pytest plugin selecting tests that request one of the declared archive fixtures.

Loaded via ``pytest -p malenter._archive_plugin packages`` by
``just test-archive`` so no fixed list of test files lives in code and every
test requesting a fixture in :data:`ARCHIVE_FIXTURES` (including
PostgreSQL-backed archive tests) is discovered dynamically. A new dataset that
introduces another archive fixture adds its name to :data:`ARCHIVE_FIXTURES`
and its environment variable to :data:`malenter.pipeline.TEST_ARCHIVE_ENV_KEYS`.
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
