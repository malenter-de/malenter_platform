"""Unit tests validating ``deploy/compose.yml`` invariants."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml


@pytest.mark.unit
def test_compose_healthcheck_probes_tcp_loopback(spec_tables_dir: Path) -> None:
    """``pg_isready`` must probe 127.0.0.1 TCP so initdb's Unix socket is never healthy."""
    compose_path = spec_tables_dir.parents[1] / "deploy" / "compose.yml"
    compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))

    # `just db-up` starts what has no profile: the database and nothing else.
    assert [n for n, svc in compose["services"].items() if not svc.get("profiles")] == ["db"]
    db_svc = compose["services"]["db"]
    assert db_svc["image"] == "docker.io/postgis/postgis:17-3.5"
    assert db_svc["ports"] == ["127.0.0.1:${MALENTER_DB_PORT:-5433}:5432"]
    assert db_svc["environment"]["POSTGRES_PASSWORD"].startswith("${POSTGRES_PASSWORD:?")

    health_cmd = " ".join(db_svc["healthcheck"]["test"])
    assert "pg_isready" in health_cmd
    assert "-h 127.0.0.1" in health_cmd or "--host=127.0.0.1" in health_cmd


@pytest.mark.unit
def test_calendar_round_runs_confined_and_takes_no_password_from_the_environment(
    spec_tables_dir: Path,
) -> None:
    """The round's container has no capability, no writable image and no login in its settings."""
    deploy = spec_tables_dir.parents[1] / "deploy"
    svc = yaml.safe_load((deploy / "compose.yml").read_text(encoding="utf-8"))["services"][
        "calendar"
    ]

    assert svc["profiles"] == ["calendar"]
    assert svc["cap_drop"] == ["ALL"]
    assert svc["read_only"] is True
    assert "no-new-privileges" in svc["security_opt"]
    assert "ports" not in svc
    # Podman keeps a container's environment on disk, so the password travels by pipe.
    assert svc["environment"]["TERMINE_FTPS_PASSWORD_FILE"] == "-"
    assert "TERMINE_FTPS_PASSWORD" not in svc["environment"]
    assert "PASSWORD" not in (deploy / "calendar" / ".env.example").read_text(
        encoding="utf-8"
    ).replace("POSTGRES_PASSWORD=change-me", "")

    image = (deploy / "Containerfile").read_text(encoding="utf-8")
    assert "\nUSER malenter\n" in image
