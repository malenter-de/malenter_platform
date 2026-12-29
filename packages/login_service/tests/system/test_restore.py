"""A backup brings everybody back, passkeys included. In a file of its own: it takes a while."""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from login_service.service import ServiceError
from login_service.settings import load_instance

if TYPE_CHECKING:
    from .conftest import Running


@pytest.mark.system
@pytest.mark.timeout(240)
def test_a_backup_brings_everybody_back(running: Running) -> None:
    person = running.person("enter-dates")
    passkey = running.signed_in(person).add_passkey()
    backup = running.service.backup(dt.datetime.now(dt.UTC))
    content = backup.read_bytes()
    assert b"PGDMP" not in content
    assert person.email.encode() not in content
    assert backup.stat().st_mode & 0o077 == 0

    # With another key nothing in a backup can be read: the database must survive the attempt.
    key = running.service.settings.secrets_dir / "encryption_key"
    right_key = key.read_text()
    key.write_text("x" * 64)
    with pytest.raises(ServiceError, match="database from before is back"):
        running.service.restore(backup)
    key.write_text(right_key)

    running.sql(f"DELETE FROM users WHERE id = '{person.id}'")
    running.service.restore(backup)
    with pytest.raises(ConnectionError):
        running.visitor()
    # An application whose secret is lost gets a new one.
    secret_file = running.service.settings.secrets_dir / "client_test-app"
    secret_file.unlink()
    running.service.up(load_instance(running.instance))
    running.app.client_id, running.app.secret = secret_file.read_text().split()

    browser = running.visitor()
    assert browser.sign_in(passkey).status == 200
    tokens = running.app.redeem(running.app.authorize(browser))
    assert tokens.status == 200
    assert running.sql("SELECT count(*) FROM pg_database WHERE datname LIKE 'pocketid%'") == "1"
