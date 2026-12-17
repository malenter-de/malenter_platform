"""Unit tests for ``malenter.config``, ``malenter.db`` URL helpers and CLI errors."""

from __future__ import annotations

import pytest

from malenter import config, db
from malenter.__main__ import main


@pytest.mark.unit
def test_database_url_reads_configured_value() -> None:
    url = "postgresql+psycopg://user:secret@127.0.0.1:5433/malenter"
    assert config.database_url({"MALENTER_DATABASE_URL": url}) == url
    assert config.load_settings({"MALENTER_DATABASE_URL": f"  {url}  "}).database_url == url


@pytest.mark.unit
@pytest.mark.parametrize(
    "environ", [{}, {"MALENTER_DATABASE_URL": ""}, {"MALENTER_DATABASE_URL": "   "}]
)
def test_database_url_rejects_missing_or_blank_value(environ: dict[str, str]) -> None:
    with pytest.raises(config.ConfigError, match="MALENTER_DATABASE_URL"):
        config.database_url(environ)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "postgresql://user:p%25ss@127.0.0.1:5433/malenter",
            "postgresql+psycopg://user:p%25ss@127.0.0.1:5433/malenter",
        ),
        (
            "postgres://user:secret@127.0.0.1:5433/malenter",
            "postgresql+psycopg://user:secret@127.0.0.1:5433/malenter",
        ),
        (
            "postgresql+psycopg://user:secret@127.0.0.1:5433/malenter",
            "postgresql+psycopg://user:secret@127.0.0.1:5433/malenter",
        ),
    ],
)
def test_sqlalchemy_url_normalizes_postgresql_schemes(raw: str, expected: str) -> None:
    assert db.sqlalchemy_url(raw) == expected


@pytest.mark.unit
def test_cli_exits_with_error_naming_env_var_when_unset(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("MALENTER_DATABASE_URL", raising=False)
    exit_code = main(["db", "current"])
    captured = capsys.readouterr()

    assert exit_code == 2
    assert "MALENTER_DATABASE_URL" in captured.err
