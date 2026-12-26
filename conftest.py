"""What every package's tests share: time limits that follow the machine, failures GitHub shows.

`scripts/tiers.py` stretches the `--timeout` of a run by how busy the machine
is and hands the factor on as TIERS_TIMEOUT_FACTOR. A limit a test sets itself
(`@pytest.mark.timeout`) replaces that one, so without this it stood still and
failed on a busy machine without a fault.

On GitHub a failed test also becomes an annotation of the run: anyone can read
those, while the log needs a login.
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


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    """Name each failed test in an annotation when GitHub runs the tests."""
    if not os.environ.get("GITHUB_ACTIONS"):  # noqa: TID251 -- set by the runner
        return
    for outcome in ("failed", "error"):
        for report in terminalreporter.stats.get(outcome, []):
            text = f"{report.nodeid}\n{report.longreprtext[-1500:]}"
            encoded = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
            terminalreporter.write_line(f"::error title=pytest::{encoded}")
