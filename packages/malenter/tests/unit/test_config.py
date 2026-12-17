"""Unit tests for ``malenter.config``, ``malenter.db`` URL helpers and CLI errors."""

from __future__ import annotations

import inspect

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
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "postgresql+psycopg://user:p%25ss@127.0.0.1:5433/malenter",
            "postgresql://user:p%25ss@127.0.0.1:5433/malenter",
        ),
        (
            "postgres://user:secret@127.0.0.1:5433/malenter",
            "postgresql://user:secret@127.0.0.1:5433/malenter",
        ),
        (
            "postgresql://user:secret@127.0.0.1:5433/malenter",
            "postgresql://user:secret@127.0.0.1:5433/malenter",
        ),
    ],
)
def test_psycopg_url_normalizes_postgresql_schemes(raw: str, expected: str) -> None:
    assert db.psycopg_url(raw) == expected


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


@pytest.mark.unit
def test_cli_rejects_downgrade_without_revision(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[tuple[str, str]] = []
    monkeypatch.setenv("MALENTER_DATABASE_URL", "postgresql://u:p@127.0.0.1:5433/malenter")
    monkeypatch.setattr(db, "downgrade", lambda url, rev="base": called.append((url, rev)))

    with pytest.raises(SystemExit) as exc_info:
        main(["db", "downgrade"])

    assert exc_info.value.code == 2
    assert called == []


@pytest.mark.unit
def test_cli_rejects_database_url_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MALENTER_DATABASE_URL", "postgresql://u:p@127.0.0.1:5433/malenter")
    monkeypatch.setattr(db, "current", lambda *_args, **_kwargs: None)
    with pytest.raises(SystemExit) as exc_info:
        main(["db", "current", "--database-url", "postgresql://u:p@127.0.0.1:5433/malenter"])

    assert exc_info.value.code == 2


@pytest.mark.unit
def test_db_downgrade_requires_explicit_revision() -> None:
    sig = inspect.signature(db.downgrade)
    assert sig.parameters["revision"].default is inspect.Parameter.empty
