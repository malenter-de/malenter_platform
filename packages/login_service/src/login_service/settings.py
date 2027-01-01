"""The two files that say what the service is: a host's settings and the instance's rights."""

from __future__ import annotations

import ipaddress
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

_NAME = re.compile(r"[a-z][a-z0-9-]{1,62}")
# Tailscale's ranges: https://tailscale.com/kb/1033/ip-and-dns-addresses
_TAILNET = tuple(map(ipaddress.ip_network, ("100.64.0.0/10", "fd7a:115c:a1e0::/48")))
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_PASSED_ON = (
    "LOGIN_URL",
    "LOGIN_PUBLIC_BIND",
    "LOGIN_ADMIN_BIND",
    "LOGIN_NO_PROXY",
    "LOGIN_SUBNET",
    "LOGIN_SMTP_HOST",
    "LOGIN_SMTP_PORT",
    "LOGIN_SMTP_TLS",
    "LOGIN_SMTP_FROM",
)


class SettingsError(ValueError):
    """A settings file says something the service must not be started with."""


@dataclass(frozen=True)
class Settings:
    """What a host decides: address, doors, mail and folders. Holds no secret."""

    url: str
    admin_bind: str
    local_mail: bool
    secrets_dir: Path
    backup_dir: Path
    backup_key: Path | None
    compose_env: Mapping[str, str]

    @property
    def admin_url(self) -> str:
        """The admin's door as this machine reaches it."""
        return f"http://{self.admin_bind}"


@dataclass(frozen=True)
class Right:
    """Something an admin can allow a person to do; a group in Pocket ID."""

    name: str
    label: str


@dataclass(frozen=True)
class Client:
    """An application people sign in to."""

    name: str
    label: str
    callback: str
    backchannel_logout: str


@dataclass(frozen=True)
class Instance:
    """The state the login service is brought to."""

    title: str
    rights: tuple[Right, ...]
    clients: tuple[Client, ...]


def read_env_file(path: Path) -> dict[str, str]:
    """Reads `KEY=value` lines; comments and empty lines are left out."""
    values: dict[str, str] = {}
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator:
            raise SettingsError(f"{path}:{number}: expected KEY=value")
        values[key.strip()] = value.strip()
    return values


def _flag(values: Mapping[str, str], key: str) -> bool:
    value = values.get(key, "false")
    if value not in {"true", "false"}:
        raise SettingsError(f"{key} must be true or false, not {value!r}")
    return value == "true"


def _is_local(url: str) -> bool:
    return urlsplit(url).hostname in _LOCAL_HOSTS


def _check_web_address(url: str, what: str) -> None:
    parts = urlsplit(url)
    if parts.scheme == "https" and parts.hostname:
        return
    if parts.scheme == "http" and _is_local(url):
        return
    raise SettingsError(f"{what} must be https; http is for localhost only: {url!r}")


def _bind_address(key: str, bind: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    host, _, port = bind.rpartition(":")
    try:
        if not port.isdigit():
            raise ValueError(port)
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError as error:
        raise SettingsError(f"{key} needs an IP address and a port: {bind!r}") from error


def _check_doors(admin: str, public: str, *, no_proxy: bool) -> None:
    address = _bind_address("LOGIN_ADMIN_BIND", admin)
    if not address.is_loopback and not any(address in net for net in _TAILNET):
        raise SettingsError(f"the admin's door is for loopback or the tailnet only: {admin!r}")
    address = _bind_address("LOGIN_PUBLIC_BIND", public)
    # Whoever got past the proxy could claim any address, and the limits count by address.
    if not no_proxy and (address.is_unspecified or address.is_global):
        raise SettingsError(f"only the reverse proxy may reach LOGIN_PUBLIC_BIND: {public!r}")
    if no_proxy and not address.is_loopback:
        raise SettingsError(f"without a reverse proxy LOGIN_PUBLIC_BIND is loopback: {public!r}")


def load_settings(path: Path, root: Path, title: str) -> Settings:
    """Reads a host's settings and refuses those that would open the service up.

    Args:
        path: the settings file, `KEY=value` a line.
        root: the folder relative paths start from.
        title: what the service calls itself, from the instance.
    """
    values = read_env_file(path)
    required = (*_PASSED_ON, "LOGIN_SECRETS_DIR", "LOGIN_BACKUP_DIR")
    if missing := [key for key in required if not values.get(key)]:
        raise SettingsError(f"{path}: missing {', '.join(missing)}")

    url = values["LOGIN_URL"].rstrip("/")
    _check_web_address(url, "LOGIN_URL")
    if urlsplit(url).path:
        raise SettingsError(f"LOGIN_URL must not have a path: {url!r}")
    no_proxy = _flag(values, "LOGIN_NO_PROXY")
    if no_proxy and not _is_local(url):
        raise SettingsError("a public address needs a reverse proxy: LOGIN_NO_PROXY=false")
    _check_doors(values["LOGIN_ADMIN_BIND"], values["LOGIN_PUBLIC_BIND"], no_proxy=no_proxy)
    local_mail = _flag(values, "LOGIN_LOCAL_MAIL")
    if not _is_local(url) and (local_mail or values["LOGIN_SMTP_TLS"] == "none"):
        raise SettingsError("a public address needs real mail, sent over an encrypted connection")

    try:
        subnet = ipaddress.ip_network(values["LOGIN_SUBNET"])
    except ValueError as error:
        raise SettingsError(f"LOGIN_SUBNET: {error}") from error
    if not subnet.is_private or subnet.num_addresses < 16:
        raise SettingsError(f"LOGIN_SUBNET must be private, with 16 addresses or more: {subnet}")

    backup_key = values.get("LOGIN_BACKUP_KEY")
    secrets_dir = root / values["LOGIN_SECRETS_DIR"]
    compose_env = {key: values[key] for key in _PASSED_ON}
    compose_env |= {
        "LOGIN_URL": url,
        "LOGIN_NAME": title,
        "LOGIN_HTTPS": "true" if url.startswith("https://") else "false",
        "LOGIN_ANUBIS_IP": str(subnet[-2]),
        "LOGIN_REAL_IP_HEADER": "" if no_proxy else "X-Forwarded-For",
        "LOGIN_REDIRECT_DOMAINS": urlsplit(url).netloc,
        "LOGIN_SMTP_USER": values.get("LOGIN_SMTP_USER", ""),
        "LOGIN_SECRETS_DIR": str(secrets_dir),
    }
    if mail_bind := values.get("LOGIN_MAIL_BIND"):
        compose_env["LOGIN_MAIL_BIND"] = mail_bind
    return Settings(
        url=url,
        admin_bind=values["LOGIN_ADMIN_BIND"],
        local_mail=local_mail,
        secrets_dir=secrets_dir,
        backup_dir=root / values["LOGIN_BACKUP_DIR"],
        backup_key=root / backup_key if backup_key else None,
        compose_env=compose_env,
    )


def _entry(table: Mapping[str, Any], keys: tuple[str, ...], where: str) -> dict[str, str]:
    if set(table) != set(keys):
        raise SettingsError(f"{where}: expected exactly {', '.join(keys)}")
    for key in keys:
        if not isinstance(table[key], str) or not table[key].strip():
            raise SettingsError(f"{where}: {key} must be text")
    if not _NAME.fullmatch(table["name"]):
        raise SettingsError(f"{where}: name must be lower-case letters, digits and hyphens")
    return dict(table)


def load_instance(path: Path) -> Instance:
    """Reads the title, rights and applications an instance declares."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    if unknown := set(data) - {"title", "rights", "clients"}:
        raise SettingsError(f"{path}: unknown {', '.join(sorted(unknown))}")
    title = data.get("title")
    if not isinstance(title, str) or not title.strip():
        raise SettingsError(f"{path}: title must be text")
    rights = tuple(
        Right(**_entry(table, ("name", "label"), f"{path}: right {number}"))
        for number, table in enumerate(data.get("rights", []), start=1)
    )
    client_keys = ("name", "label", "callback", "backchannel_logout")
    clients = tuple(
        Client(**_entry(table, client_keys, f"{path}: client {number}"))
        for number, table in enumerate(data.get("clients", []), start=1)
    )
    for client in clients:
        _check_web_address(client.callback, f"{client.name}: callback")
        # Between two containers of the platform, hence http is allowed.
        if urlsplit(client.backchannel_logout).scheme not in {"http", "https"}:
            raise SettingsError(f"{client.name}: backchannel_logout must be a http(s) address")
        if "*" in client.callback:
            raise SettingsError(f"{client.name}: a callback names one address, no pattern")
    for kind, names in (
        ("right", [right.name for right in rights]),
        ("client", [client.name for client in clients]),
    ):
        if len(set(names)) != len(names):
            raise SettingsError(f"{path}: a {kind} is declared twice")
    return Instance(title=title, rights=rights, clients=clients)
