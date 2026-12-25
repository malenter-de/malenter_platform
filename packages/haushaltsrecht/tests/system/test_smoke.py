"""System smoke test for haushaltsrecht in a fresh Python interpreter."""

from __future__ import annotations

import subprocess
import sys

import pytest

pytestmark = pytest.mark.system


def test_fresh_interpreter_loads_sh_profile_without_pdf_or_db_modules() -> None:
    """Installing and importing haushaltsrecht pulls in neither PDF nor database stacks."""
    code = (
        "import sys, haushaltsrecht; "
        "p = haushaltsrecht.get_state_profile('SH'); "
        "assert p.code == 'SH'; "
        "forbidden = {'pdfminer', 'psycopg', 'sqlalchemy', 'alembic', 'budget_pdf', 'haushalt'}; "
        "loaded = forbidden & set(sys.modules); "
        "assert not loaded, f'unexpected modules: {sorted(loaded)}'; "
        "print(p.code)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "SH"
