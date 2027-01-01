"""The checked-in files the service is started from."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from login_service.settings import load_instance, load_settings

_ROOT = Path(__file__).resolve().parents[4]
_FOLDER = _ROOT / "deploy/login"


@pytest.mark.integration
def test_the_example_settings_start_a_local_service() -> None:
    settings = load_settings(_FOLDER / ".env.example", _ROOT, "Konto")
    assert settings.local_mail
    assert settings.secrets_dir.is_relative_to(_ROOT / "_workspace")


@pytest.mark.integration
def test_every_instance_file_is_valid() -> None:
    files = sorted(_ROOT.glob("instances/*/login.toml"))
    assert files
    assert all(load_instance(path).rights for path in files)


@pytest.mark.integration
def test_images_are_pinned_and_no_secret_stands_in_the_environment() -> None:
    text = (_FOLDER / "compose.yml").read_text(encoding="utf-8")
    images = re.findall(r"^\s+image: (.+)$", text, re.MULTILINE)
    assert len(images) == 4
    assert all(re.search(r"@sha256:[0-9a-f]{64}$", image) for image in images)
    secret_names = re.findall(
        r"^\s+(\w*(?:PASSWORD|KEY|KEY_HEX|SECRET|CONNECTION_STRING)\w*):", text, re.MULTILINE
    )
    assert len(secret_names) == 6
    assert all(name.endswith("_FILE") for name in secret_names)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("path", "action"),
    [
        ("/api/admin/users", "DENY"),
        ("//api//admin", "DENY"),
        ("/api/signup/setup", "DENY"),
        ("/signup/setup", "DENY"),
        ("/api/api-keys", "DENY"),
        ("/api/admin/users/~eA\n/user-groups", "DENY"),
        ("/", "CHALLENGE"),
        ("/login", "CHALLENGE"),
        ("/signup", "CHALLENGE"),
        ("/api/signup", "CHALLENGE"),
        ("/api/one-time-access-email", "CHALLENGE"),
        ("/authorize", "CHALLENGE"),
        ("/api/oidc/token", "ALLOW"),
        ("/.well-known/openid-configuration", "ALLOW"),
    ],
)
def test_the_first_rule_of_the_public_door_that_fits(path: str, action: str) -> None:
    text = (_FOLDER / "anubis-policy.yaml").read_text(encoding="utf-8")
    rules = re.findall(r"path_regex: (.+)\n\s+action: (\w+)", text)
    assert next(found for pattern, found in rules if re.search(pattern, path)) == action
