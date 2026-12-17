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

    assert list(compose["services"]) == ["db"]
    db_svc = compose["services"]["db"]
    assert db_svc["image"] == "docker.io/postgis/postgis:17-3.5"
    assert db_svc["ports"] == ["127.0.0.1:${MALENTER_DB_PORT:-5433}:5432"]
    assert db_svc["environment"]["POSTGRES_PASSWORD"].startswith("${POSTGRES_PASSWORD:?")

    health_cmd = " ".join(db_svc["healthcheck"]["test"])
    assert "pg_isready" in health_cmd
    assert "-h 127.0.0.1" in health_cmd or "--host=127.0.0.1" in health_cmd
