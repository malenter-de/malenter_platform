"""What a settings file may not say, and what an instance may declare."""

from __future__ import annotations

from pathlib import Path

import pytest

from login_service.settings import SettingsError, load_instance, load_settings

_LOCAL = {
    "LOGIN_URL": "http://localhost:8470",
    "LOGIN_PUBLIC_BIND": "127.0.0.1:8470",
    "LOGIN_ADMIN_BIND": "127.0.0.1:8471",
    "LOGIN_NO_PROXY": "true",
    "LOGIN_SUBNET": "10.90.77.0/24",
    "LOGIN_LOCAL_MAIL": "true",
    "LOGIN_SMTP_HOST": "mail",
    "LOGIN_SMTP_PORT": "1025",
    "LOGIN_SMTP_TLS": "none",
    "LOGIN_SMTP_FROM": "konto@example.test",
    "LOGIN_SECRETS_DIR": "secrets",
    "LOGIN_BACKUP_DIR": "backups",
}
_PUBLIC = _LOCAL | {
    "LOGIN_URL": "https://konto.example.test",
    "LOGIN_ADMIN_BIND": "100.64.0.7:8471",
    "LOGIN_NO_PROXY": "false",
    "LOGIN_LOCAL_MAIL": "false",
    "LOGIN_SMTP_TLS": "tls",
}


def _file(folder: Path, values: dict[str, str]) -> Path:
    path = folder / "env"
    path.write_text("# comment\n\n" + "\n".join(f"{k}={v}" for k, v in values.items()))
    return path


@pytest.mark.unit
def test_local_settings(tmp_path: Path) -> None:
    settings = load_settings(_file(tmp_path, _LOCAL), tmp_path, "Konto")
    assert settings.admin_url == "http://127.0.0.1:8471"
    assert settings.secrets_dir == tmp_path / "secrets"
    assert settings.backup_key is None
    assert settings.compose_env["LOGIN_NAME"] == "Konto"
    assert settings.compose_env["LOGIN_HTTPS"] == "false"
    assert settings.compose_env["LOGIN_REDIRECT_DOMAINS"] == "localhost:8470"
    assert settings.compose_env["LOGIN_ANUBIS_IP"] == "10.90.77.254"


@pytest.mark.unit
def test_public_settings(tmp_path: Path) -> None:
    settings = load_settings(_file(tmp_path, _PUBLIC), tmp_path, "Konto")
    assert settings.compose_env["LOGIN_HTTPS"] == "true"
    assert not settings.local_mail


@pytest.mark.unit
@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"LOGIN_URL": "http://konto.example.test"}, "must be https"),
        ({"LOGIN_URL": "https://konto.example.test/login"}, "path"),
        ({"LOGIN_ADMIN_BIND": "0.0.0.0:8471"}, "tailnet only"),
        ({"LOGIN_ADMIN_BIND": "[::]:8471"}, "tailnet only"),
        ({"LOGIN_ADMIN_BIND": "8.8.8.8:8471"}, "tailnet only"),
        ({"LOGIN_ADMIN_BIND": "10.0.0.4:8471"}, "tailnet only"),
        ({"LOGIN_PUBLIC_BIND": "0.0.0.0:8470"}, "only the reverse proxy"),
        ({"LOGIN_PUBLIC_BIND": "8.8.8.8:8470"}, "only the reverse proxy"),
        ({"LOGIN_ADMIN_BIND": "8471"}, "IP address"),
        ({"LOGIN_NO_PROXY": "true"}, "reverse proxy"),
        ({"LOGIN_NO_PROXY": "yes"}, "true or false"),
        ({"LOGIN_LOCAL_MAIL": "true"}, "real mail"),
        ({"LOGIN_SMTP_TLS": "none"}, "encrypted"),
        ({"LOGIN_SUBNET": "8.8.8.0/24"}, "private"),
        ({"LOGIN_SUBNET": "10.0.0.0/30"}, "16 addresses"),
        ({"LOGIN_SMTP_FROM": ""}, "missing LOGIN_SMTP_FROM"),
    ],
)
def test_public_settings_that_would_open_the_service_up(
    tmp_path: Path, change: dict[str, str], reason: str
) -> None:
    with pytest.raises(SettingsError, match=reason):
        load_settings(_file(tmp_path, _PUBLIC | change), tmp_path, "Konto")


@pytest.mark.unit
def test_a_line_without_a_value_is_named(tmp_path: Path) -> None:
    path = tmp_path / "env"
    path.write_text("LOGIN_URL\n")
    with pytest.raises(SettingsError, match=":1: expected KEY=value"):
        load_settings(path, tmp_path, "Konto")


_CLIENT = """
[[clients]]
name = "calendar"
label = "Kalender"
callback = "{callback}"
backchannel_logout = "{logout}"
"""


@pytest.mark.unit
def test_an_instance(tmp_path: Path) -> None:
    path = tmp_path / "login.toml"
    client = _CLIENT.format(
        callback="https://kalender.example.test/callback", logout="http://calendar:8000/logout"
    )
    path.write_text(
        'title = "Konto"\n[[rights]]\nname = "enter-dates"\nlabel = "Termine"\n' + client
    )
    instance = load_instance(path)
    assert instance.title == "Konto"
    assert [right.name for right in instance.rights] == ["enter-dates"]
    assert instance.clients[0].backchannel_logout == "http://calendar:8000/logout"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ('[[rights]]\nname = "A B"\nlabel = "x"', "lower-case"),
        ('[[rights]]\nname = "a-b"', "exactly name, label"),
        ('[[rights]]\nname = "a-b"\nlabel = " "', "must be text"),
        ('[[rights]]\nname = "ab"\nlabel = "x"\n' * 2, "declared twice"),
        ('[people]\nname = "x"', "unknown people"),
        (_CLIENT.format(callback="http://a.example.test/c", logout="http://a:1/l"), "https"),
        (_CLIENT.format(callback="https://*.example.test/c", logout="http://a:1/l"), "pattern"),
        (_CLIENT.format(callback="https://a.example.test/c", logout="ftp://a/l"), "http"),
    ],
)
def test_an_instance_that_is_refused(tmp_path: Path, text: str, reason: str) -> None:
    path = tmp_path / "login.toml"
    path.write_text('title = "Konto"\n' + text)
    with pytest.raises(SettingsError, match=reason):
        load_instance(path)


@pytest.mark.unit
@pytest.mark.parametrize("text", ["", 'title = " "', "title = 3"])
def test_an_instance_needs_a_title(tmp_path: Path, text: str) -> None:
    path = tmp_path / "login.toml"
    path.write_text(text)
    with pytest.raises(SettingsError, match="title must be text"):
        load_instance(path)


@pytest.mark.unit
def test_without_a_proxy_only_this_machine_reaches_the_public_door(tmp_path: Path) -> None:
    values = _LOCAL | {"LOGIN_PUBLIC_BIND": "192.168.1.5:8470"}
    with pytest.raises(SettingsError, match="is loopback"):
        load_settings(_file(tmp_path, values), tmp_path, "Konto")
