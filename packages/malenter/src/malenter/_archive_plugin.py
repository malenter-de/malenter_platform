"""Pytest plugin selecting tests that request one of the declared archive fixtures.

Loaded via ``pytest -p malenter._archive_plugin packages`` by
``just test-archive`` so no fixed list of test files lives in code and every
test requesting a fixture declared under ``[[test_archives]]`` in an installed
package's ``dataset.toml`` (including PostgreSQL-backed archive tests) is
discovered dynamically without importing any application package.
"""

from __future__ import annotations

from typing import Any

from malenter.datasets import archive_fixtures as _discover_archive_fixtures


def archive_fixtures() -> frozenset[str]:
    """Return every archive fixture declared by installed ``malenter.datasets`` entries."""
    return _discover_archive_fixtures()


def __getattr__(name: str) -> Any:
    if name == "ARCHIVE_FIXTURES":
        return archive_fixtures()
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)


def pytest_collection_modifyitems(config: Any, items: list[Any]) -> None:
    """Keep only test items whose fixture list includes at least one archive fixture."""
    declared = archive_fixtures()
    selected: list[Any] = []
    deselected: list[Any] = []
    for item in items:
        fixturenames = set(getattr(item, "fixturenames", ()))
        if declared & fixturenames:
            selected.append(item)
        else:
            deselected.append(item)
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = selected
