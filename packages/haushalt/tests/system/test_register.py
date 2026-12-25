"""System tests for ``python -m haushalt.register`` against PostgreSQL."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import psycopg
import pytest

from haushalt.instance import load_instance
from haushalt.register import RegisterError, register_datasets
from malenter import db

pytestmark = pytest.mark.system


def _write_instance(
    root: Path,
    *,
    title: str = "Haushalt Musterstadt",
    description: str = "Municipal budget plans of Musterstadt",
    licence: str = "CC-BY-4.0",
    cadence: str = "yearly",
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "instance.toml").write_text(
        (
            'state = "SH"\nroot_levels = ["Gesamtbudget"]\n\n'
            "[area]\n"
            'ars = "999990000000"\n'
            'name = "Musterstadt"\n'
            'level = "municipality"\n\n'
            "[datasets.haushalt]\n"
            f'title = "{title}"\n'
            f'description = "{description}"\n'
            f'licence = "{licence}"\n'
            f'cadence = "{cadence}"\n'
        ),
        encoding="utf-8",
    )
    return root


# Two fresh interpreters; five seconds are not enough on a busy machine.
@pytest.mark.timeout(60)
def test_register_cli_reports_missing_database_url_in_fresh_interpreter(tmp_path: Path) -> None:
    """Even without Postgres, ``python -m haushalt.register`` reports missing config cleanly."""
    inst_dir = _write_instance(tmp_path / "inst")
    run = subprocess.run(
        [sys.executable, "-m", "haushalt.register", "--instance", str(inst_dir)],
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 1
    assert run.stdout == ""
    assert "MALENTER_DATABASE_URL" in run.stderr


@pytest.mark.timeout(30)
def test_register_requires_owner_rights_and_creates_updates_core_dataset(
    database_url: str,
    cli_database_env: dict[str, str],
    tmp_path: Path,
) -> None:
    """``haushalt.register`` rejects non-owner roles and creates/updates ``core.dataset`` as owner."""
    db.upgrade(database_url, "head")
    inst_dir = _write_instance(tmp_path / "inst")
    instance = load_instance(inst_dir)

    # Non-owner roles (loader, release, api) must fail with a clear owner-rights error.
    for role in ("malenter_loader", "malenter_release", "malenter_api"):
        with psycopg.connect(database_url) as conn:
            conn.execute(f"SET ROLE {role}")
            conn.commit()
            with pytest.raises(RegisterError, match=r"owner"):
                register_datasets(conn, instance)

    # Running as database owner creates the row.
    first = subprocess.run(
        [sys.executable, "-m", "haushalt.register", "--instance", str(inst_dir)],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert first.returncode == 0, first.stderr
    assert first.stderr == ""
    assert "haushalt: created" in first.stdout

    with psycopg.connect(database_url) as conn:
        row = conn.execute(
            "SELECT id, title, description, licence, cadence FROM core.dataset WHERE id = 'haushalt'"
        ).fetchone()
        assert row == (
            "haushalt",
            "Haushalt Musterstadt",
            "Municipal budget plans of Musterstadt",
            "CC-BY-4.0",
            "yearly",
        )

    # Re-running unchanged prints unchanged.
    second = subprocess.run(
        [sys.executable, "-m", "haushalt.register", "--instance", str(inst_dir)],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert second.returncode == 0, second.stderr
    assert "haushalt: unchanged" in second.stdout

    # Even when the row is unchanged, non-owner roles still fail with owner-rights error.
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        with pytest.raises(RegisterError, match=r"owner"):
            register_datasets(conn, instance)

    # Updating instance.toml updates core.dataset.
    _write_instance(
        inst_dir,
        title="Haushaltsplaene Musterstadt",
        description="Updated municipal budget plans",
    )
    third = subprocess.run(
        [sys.executable, "-m", "haushalt.register", "--instance", str(inst_dir)],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert third.returncode == 0, third.stderr
    assert "haushalt: updated" in third.stdout

    with psycopg.connect(database_url) as conn:
        updated_row = conn.execute(
            "SELECT id, title, description, licence, cadence FROM core.dataset WHERE id = 'haushalt'"
        ).fetchone()
        assert updated_row == (
            "haushalt",
            "Haushaltsplaene Musterstadt",
            "Updated municipal budget plans",
            "CC-BY-4.0",
            "yearly",
        )
