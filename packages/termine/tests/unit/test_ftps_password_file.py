"""The FTPS password can come from a file or from standard input, not only from the environment."""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from malenter.config import ConfigError
from termine.config import load_ftps_settings

pytestmark = pytest.mark.unit

BASE = {"TERMINE_FTPS_HOST": "ftp.example.org", "TERMINE_FTPS_USER": "feeds"}


def test_password_is_read_from_a_file_without_its_line_end(tmp_path: Path) -> None:
    secret = tmp_path / "password"
    secret.write_text(" pa ss#1 \n", encoding="utf-8")
    settings = load_ftps_settings({**BASE, "TERMINE_FTPS_PASSWORD_FILE": str(secret)})
    assert settings.password == " pa ss#1 "


def test_dash_reads_one_line_from_standard_input(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("from-a-pipe\nnot this\n"))
    settings = load_ftps_settings({**BASE, "TERMINE_FTPS_PASSWORD_FILE": "-"})
    assert settings.password == "from-a-pipe"


@pytest.mark.parametrize("content", ["", "\n"])
def test_an_empty_password_file_is_refused(tmp_path: Path, content: str) -> None:
    secret = tmp_path / "password"
    secret.write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError, match="TERMINE_FTPS_PASSWORD_FILE"):
        load_ftps_settings({**BASE, "TERMINE_FTPS_PASSWORD_FILE": str(secret)})


def test_a_missing_password_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="TERMINE_FTPS_PASSWORD_FILE"):
        load_ftps_settings({**BASE, "TERMINE_FTPS_PASSWORD_FILE": str(tmp_path / "none")})


def test_both_settings_at_once_are_refused_without_naming_the_password(tmp_path: Path) -> None:
    secret = tmp_path / "password"
    secret.write_text("one\n", encoding="utf-8")
    env = {
        **BASE,
        "TERMINE_FTPS_PASSWORD": "geheim-zwei",
        "TERMINE_FTPS_PASSWORD_FILE": str(secret),
    }
    with pytest.raises(ConfigError, match="only one") as caught:
        load_ftps_settings(env)
    assert "geheim-zwei" not in str(caught.value)
