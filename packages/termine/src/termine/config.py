"""Runtime environment and calendar fetch settings for ``termine``.

This module (together with ``termine.cli``) is the only place in ``termine``
that reads ``os.environ``. Credentials never appear in ``repr``, ``str``, logs
or error messages.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from malenter.config import ConfigError
from malenter.instance import (
    field_error,
    read_toml,
    reject_unknown_keys,
    require_non_empty_str,
)

FTPS_HOST_ENV = "TERMINE_FTPS_HOST"
FTPS_USER_ENV = "TERMINE_FTPS_USER"
FTPS_PASSWORD_ENV = "TERMINE_FTPS_PASSWORD"
FTPS_PASSWORD_FILE_ENV = "TERMINE_FTPS_PASSWORD_FILE"
FTPS_PORT_ENV = "TERMINE_FTPS_PORT"
FTPS_DIR_ENV = "TERMINE_FTPS_DIR"
FTPS_CA_FILE_ENV = "TERMINE_FTPS_CA_FILE"

INSTANCE_ENV = "TERMINE_INSTANCE"
STATE_DIR_ENV = "TERMINE_STATE_DIR"
ORIGINALS_DIR_ENV = "TERMINE_ORIGINALS_DIR"
READINGS_DIR_ENV = "TERMINE_READINGS_DIR"
RELEASED_BY_ENV = "TERMINE_RELEASED_BY"

DEFAULT_FETCH_TIMEOUT_SECONDS = 30.0
DEFAULT_FETCH_MAX_BYTES = 10 * 1024 * 1024
DEFAULT_FETCH_DELAY_SECONDS = 1.0
DEFAULT_FETCH_MAX_REDIRECTS = 5
DEFAULT_INITIAL_BACKOFF_SECONDS = 3600
DEFAULT_MAX_BACKOFF_SECONDS = 86400
DEFAULT_RELEASED_BY = "termine-round"

_FETCH_TOML_KEYS: frozenset[str] = frozenset(
    {
        "user_agent",
        "timeout_seconds",
        "max_bytes",
        "delay_seconds",
        "max_redirects",
        "initial_backoff_seconds",
        "max_backoff_seconds",
        "readings_address",
    }
)


@dataclass(frozen=True, slots=True)
class FtpsSettings:
    """Validated FTPS upload target settings; redacts ``password`` everywhere."""

    host: str
    user: str
    password: str
    port: int = 21
    remote_dir: str = "."
    ca_file: Path | None = None

    def __repr__(self) -> str:
        return (
            f"FtpsSettings(host={self.host!r}, user={self.user!r}, "
            f"password='***', port={self.port}, remote_dir={self.remote_dir!r}, "
            f"ca_file={self.ca_file!r})"
        )

    def __str__(self) -> str:
        return self.__repr__()


@dataclass(frozen=True, slots=True)
class FetchSettings:
    """Validated neutral fetch settings from ``<instance>/calendar/fetch.toml``."""

    user_agent: str
    timeout_seconds: float = DEFAULT_FETCH_TIMEOUT_SECONDS
    max_bytes: int = DEFAULT_FETCH_MAX_BYTES
    delay_seconds: float = DEFAULT_FETCH_DELAY_SECONDS
    max_redirects: int = DEFAULT_FETCH_MAX_REDIRECTS
    initial_backoff_seconds: int = DEFAULT_INITIAL_BACKOFF_SECONDS
    max_backoff_seconds: int = DEFAULT_MAX_BACKOFF_SECONDS
    readings_address: str | None = None


@dataclass(frozen=True, slots=True)
class RoundEnvSettings:
    """Optional path and actor defaults read from the process environment."""

    instance: Path | None
    state_dir: Path | None
    originals_dir: Path | None
    readings_dir: Path | None
    released_by: str


def _env_optional(source: Mapping[str, str], name: str) -> str | None:
    value = source.get(name, "").strip()
    return value or None


def _read_ftps_password(source: Mapping[str, str]) -> str:
    """Return the password from the environment, a file, or one line of standard input (``-``).

    A container keeps its environment on disk for as long as it exists; a mounted
    secret or a pipe leaves nothing there.
    """
    password = source.get(FTPS_PASSWORD_ENV, "")
    file_name = _env_optional(source, FTPS_PASSWORD_FILE_ENV)
    if file_name is None:
        if not password:
            msg = f"{FTPS_PASSWORD_ENV} is not set"
            raise ConfigError(msg)
        return password
    if password:
        msg = f"set only one of {FTPS_PASSWORD_ENV} and {FTPS_PASSWORD_FILE_ENV}"
        raise ConfigError(msg)
    if file_name == "-":
        line = sys.stdin.readline()
    else:
        try:
            with Path(file_name).open(encoding="utf-8") as handle:
                line = handle.readline()
        except (OSError, UnicodeDecodeError) as exc:
            msg = f"{FTPS_PASSWORD_FILE_ENV} does not point to a readable text file"
            raise ConfigError(msg) from exc
    password = line.rstrip("\r\n")
    if not password:
        msg = f"{FTPS_PASSWORD_FILE_ENV} holds no password"
        raise ConfigError(msg)
    return password


def load_ftps_settings(environ: Mapping[str, str] | None = None) -> FtpsSettings:
    """Read and validate FTPS target settings from the environment by variable name."""
    source = os.environ if environ is None else environ
    host = _env_optional(source, FTPS_HOST_ENV)
    if host is None:
        msg = f"{FTPS_HOST_ENV} is not set"
        raise ConfigError(msg)
    user = _env_optional(source, FTPS_USER_ENV)
    if user is None:
        msg = f"{FTPS_USER_ENV} is not set"
        raise ConfigError(msg)
    raw_password = _read_ftps_password(source)

    raw_port = _env_optional(source, FTPS_PORT_ENV)
    port = 21
    if raw_port is not None:
        try:
            port = int(raw_port)
        except ValueError as exc:
            msg = f"{FTPS_PORT_ENV} must be an integer port number"
            raise ConfigError(msg) from exc
        if not 1 <= port <= 65535:
            msg = f"{FTPS_PORT_ENV} must be between 1 and 65535"
            raise ConfigError(msg)

    remote_dir = _env_optional(source, FTPS_DIR_ENV) or "."
    raw_ca = _env_optional(source, FTPS_CA_FILE_ENV)
    ca_file = Path(raw_ca) if raw_ca is not None else None
    if ca_file is not None and not ca_file.is_file():
        msg = f"{FTPS_CA_FILE_ENV} does not point to an existing file"
        raise ConfigError(msg)

    return FtpsSettings(
        host=host,
        user=user,
        password=raw_password,
        port=port,
        remote_dir=remote_dir,
        ca_file=ca_file,
    )


def load_round_env_settings(environ: Mapping[str, str] | None = None) -> RoundEnvSettings:
    """Read optional round directory and actor defaults from the environment."""
    source = os.environ if environ is None else environ
    raw_inst = _env_optional(source, INSTANCE_ENV)
    raw_state = _env_optional(source, STATE_DIR_ENV)
    raw_orig = _env_optional(source, ORIGINALS_DIR_ENV)
    raw_read = _env_optional(source, READINGS_DIR_ENV)
    released_by = _env_optional(source, RELEASED_BY_ENV) or DEFAULT_RELEASED_BY
    return RoundEnvSettings(
        instance=Path(raw_inst) if raw_inst is not None else None,
        state_dir=Path(raw_state) if raw_state is not None else None,
        originals_dir=Path(raw_orig) if raw_orig is not None else None,
        readings_dir=Path(raw_read) if raw_read is not None else None,
        released_by=released_by,
    )


def _positive_float(raw: Mapping[str, object], key: str, path: Path, default: float) -> float:
    if key not in raw:
        return default
    val = raw[key]
    if isinstance(val, bool) or not isinstance(val, (int, float)) or float(val) <= 0:
        raise field_error(path, key, "must be a positive number")
    return float(val)


def _non_negative_float(raw: Mapping[str, object], key: str, path: Path, default: float) -> float:
    if key not in raw:
        return default
    val = raw[key]
    if isinstance(val, bool) or not isinstance(val, (int, float)) or float(val) < 0:
        raise field_error(path, key, "must be a non-negative number")
    return float(val)


def _positive_int(raw: Mapping[str, object], key: str, path: Path, default: int) -> int:
    if key not in raw:
        return default
    val = raw[key]
    if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
        raise field_error(path, key, "must be a positive integer")
    return val


def _non_negative_int(raw: Mapping[str, object], key: str, path: Path, default: int) -> int:
    if key not in raw:
        return default
    val = raw[key]
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise field_error(path, key, "must be a non-negative integer")
    return val


def calendar_fetch_settings_path(instance_dir: Path) -> Path:
    """Return ``<instance_dir>/calendar/fetch.toml``."""
    return instance_dir / "calendar" / "fetch.toml"


def _instance_identifying_tokens(instance_dir: Path) -> tuple[str, ...]:
    """Collect casefolded municipality, project and portal names from ``instance.toml``."""
    inst_toml = instance_dir / "instance.toml"
    if not inst_toml.is_file():
        return ()
    raw = read_toml(inst_toml)
    tokens: list[str] = []

    def _add(val: object) -> None:
        if isinstance(val, str):
            cleaned = val.strip().casefold()
            if len(cleaned) >= 3:
                tokens.append(cleaned)
                if "." in cleaned:
                    stem = cleaned.split(".", 1)[0]
                    if len(stem) >= 3:
                        tokens.append(stem)

    area = raw.get("area")
    if isinstance(area, Mapping):
        _add(area.get("name"))
    project = raw.get("project")
    if isinstance(project, Mapping):
        _add(project.get("name"))
    portals = raw.get("portals")
    if isinstance(portals, Mapping):
        for portal in portals.values():
            if isinstance(portal, Mapping):
                _add(portal.get("project_name"))
                site = portal.get("site")
                if isinstance(site, str):
                    host = urlsplit(site).hostname
                    if host:
                        _add(host)
    return tuple(dict.fromkeys(tokens))


def load_fetch_settings(instance_dir: Path) -> FetchSettings:
    """Read and strictly validate ``<instance_dir>/calendar/fetch.toml``."""
    path = calendar_fetch_settings_path(instance_dir)
    raw = read_toml(path)
    reject_unknown_keys(raw, _FETCH_TOML_KEYS, path)

    user_agent = require_non_empty_str(raw, "user_agent", path, "user_agent")
    low_ua = user_agent.casefold()
    if any(ch in user_agent for ch in ("\r", "\n", "\x00")) or any(
        tok in low_ua for tok in ("http://", "https://", "@")
    ):
        raise field_error(
            path,
            "user_agent",
            "must be a neutral single-line user agent without URLs or addresses",
        )
    for ident in _instance_identifying_tokens(instance_dir):
        if ident in low_ua:
            raise field_error(
                path,
                "user_agent",
                "must not name the instance's municipality, project or portal",
            )

    timeout_seconds = _positive_float(raw, "timeout_seconds", path, DEFAULT_FETCH_TIMEOUT_SECONDS)
    max_bytes = _positive_int(raw, "max_bytes", path, DEFAULT_FETCH_MAX_BYTES)
    delay_seconds = _non_negative_float(raw, "delay_seconds", path, DEFAULT_FETCH_DELAY_SECONDS)
    max_redirects = _non_negative_int(raw, "max_redirects", path, DEFAULT_FETCH_MAX_REDIRECTS)
    initial_backoff = _positive_int(
        raw, "initial_backoff_seconds", path, DEFAULT_INITIAL_BACKOFF_SECONDS
    )
    max_backoff = _positive_int(raw, "max_backoff_seconds", path, DEFAULT_MAX_BACKOFF_SECONDS)
    if max_backoff > DEFAULT_MAX_BACKOFF_SECONDS:
        raise field_error(
            path,
            "max_backoff_seconds",
            f"must not exceed one day ({DEFAULT_MAX_BACKOFF_SECONDS} seconds)",
        )
    if initial_backoff > max_backoff:
        raise field_error(
            path,
            "initial_backoff_seconds",
            "must not exceed max_backoff_seconds",
        )

    readings_address: str | None = None
    if "readings_address" in raw:
        candidate = require_non_empty_str(raw, "readings_address", path, "readings_address")
        if any(ch.isspace() or ch == "\x00" for ch in candidate):
            raise field_error(
                path,
                "readings_address",
                "must be an https folder URL without whitespace or control characters",
            )
        try:
            parsed_addr = urlsplit(candidate)
            _ = parsed_addr.port
        except ValueError:
            raise field_error(
                path, "readings_address", "must be a valid https folder URL"
            ) from None
        if (
            parsed_addr.scheme.lower() != "https"
            or not parsed_addr.hostname
            or parsed_addr.username is not None
            or parsed_addr.password is not None
            or parsed_addr.query
            or parsed_addr.fragment
            or not candidate.endswith("/")
        ):
            raise field_error(
                path,
                "readings_address",
                "must be an https:// folder URL ending with '/' and without credentials, query or fragment",
            )
        readings_address = candidate

    return FetchSettings(
        user_agent=user_agent,
        timeout_seconds=timeout_seconds,
        max_bytes=max_bytes,
        delay_seconds=delay_seconds,
        max_redirects=max_redirects,
        initial_backoff_seconds=initial_backoff,
        max_backoff_seconds=max_backoff,
        readings_address=readings_address,
    )
