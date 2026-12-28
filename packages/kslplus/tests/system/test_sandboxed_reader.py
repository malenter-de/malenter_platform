"""The reader runs as the loader runs it: in the sandbox, on a file."""

from __future__ import annotations

from pathlib import Path

import pytest

from _answer import answer, write
from malenter.reading import Reading
from malenter.sandbox import SandboxError, run_reader_in_sandbox

pytestmark = pytest.mark.system


def _run(path: Path, year: int) -> Reading:
    return run_reader_in_sandbox(
        path,
        "kslplus.statements:read_statement",
        Reading,
        kind="json",
        kwargs={"kind": "budget_plan", "year": year, "supplement": None},
    )


def test_answer_is_read_in_the_sandbox(tmp_path: Path) -> None:
    reading = _run(write(tmp_path / "answer.json", answer()), 2026)
    assert reading.tables[0].rows[13].items[0].account == "5211000"


def test_a_refusal_reaches_the_caller(tmp_path: Path) -> None:
    path = write(tmp_path / "answer.json", answer())
    with pytest.raises(SandboxError, match="covers"):
        _run(path, 2025)
