"""What every package's tests share: a test's own time limit follows the machine.

`scripts/tiers.py` stretches the `--timeout` of a run by how busy the machine
is and hands the factor on as TIERS_TIMEOUT_FACTOR. A limit a test sets itself
(`@pytest.mark.timeout`) replaces that one, so without this it stood still and
failed on a busy machine without a fault.
"""

from __future__ import annotations

import os

import pytest


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Stretch every limit a test sets for itself by the run's factor."""
    factor = float(os.environ.get("TIERS_TIMEOUT_FACTOR") or 1)  # noqa: TID251 -- set by tiers.py
    if factor <= 1:
        return
    for item in items:
        marker = item.get_closest_marker("timeout")
        if marker is not None and marker.args and marker.args[0]:
            limit = pytest.mark.timeout(marker.args[0] * factor, *marker.args[1:], **marker.kwargs)
            item.add_marker(limit, append=False)
