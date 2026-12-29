"""A backup brings everybody back, passkeys included. In a file of its own: it takes a while."""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING

import pytest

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

    running.sql(f"DELETE FROM users WHERE id = '{person.id}'")
    running.service.restore(backup)

    browser = running.visitor()
    assert browser.sign_in(passkey).status == 200
    tokens = running.app.redeem(running.app.authorize(browser))
    assert tokens.status == 200
    assert running.sql("SELECT count(*) FROM pg_database WHERE datname LIKE 'pocketid%'") == "1"
