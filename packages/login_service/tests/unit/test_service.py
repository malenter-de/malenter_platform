"""The order in which the service opens and closes, without a container."""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
from typing import Any

import pytest

from login_service.pocket_id import PocketId
from login_service.service import Service, ServiceError
from login_service.settings import Client, Instance, Right, Settings

_INSTANCE = Instance(
    title="Konto",
    rights=(Right("enter-dates", "Termine eintragen"),),
    clients=(Client("calendar", "Kalender", "https://k.example.test/c", "http://calendar:1/l"),),
)


class _Recorder(Service):
    """Notes what Compose would be told, and what the setup key held at that moment."""

    def __init__(self, folder: Path) -> None:
        settings = Settings(
            url="http://localhost:1",
            admin_bind="127.0.0.1:2",
            local_mail=False,
            secrets_dir=folder / "secrets",
            backup_dir=folder / "backups",
            backup_key=None,
            compose_env={},
        )
        super().__init__(settings, folder / "compose.yml", "unit-test", {})
        self.steps: list[tuple[str, bool]] = []
        self.has_database = False

    def compose(self, *args: str) -> str:
        key = self.settings.secrets_dir / "setup_key"
        self.steps.append((" ".join(args), key.exists() and bool(key.read_text())))
        return ""

    def _database_exists(self) -> bool:
        return self.has_database


@pytest.fixture
def answers(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What Pocket ID's interface would answer; `calls` collects what it was asked."""
    state: dict[str, Any] = {"users": [], "groups": [], "clients": [], "policies": [], "calls": []}

    def call(self: PocketId, method: str, path: str, body: Any = None) -> Any:
        state["calls"].append((method, path.split("?")[0], body))
        page = {"totalPages": 1}
        match method, path.split("?")[0]:
            case "GET", "/users":
                return {"data": state["users"], "pagination": page}
            case "GET", "/user-groups":
                return {"data": state["groups"], "pagination": page}
            case "GET", "/clients":
                return {"data": state["clients"], "pagination": page}
            case "GET", "/claim-mapping-policies":
                return {"data": state["policies"], "pagination": page}
            case "GET", "/claim-mapping-policies/p1":
                return state["policies"][0]
            case "GET", _:
                return state["clients"][0]
            case "POST", "/clients":
                return {"id": "id-1", "createdSecret": {"secret": "s" * 32}}
            case "POST", "/clients/id-1/secrets":
                return {"secret": "n" * 32}
        return {}

    monkeypatch.setattr(PocketId, "_call", call)
    return state


@pytest.mark.unit
def test_without_an_admin_the_public_door_stays_shut(
    tmp_path: Path, answers: dict[str, Any]
) -> None:
    service = _Recorder(tmp_path)
    assert service.up(_INSTANCE) is None
    commands = [command for command, _ in service.steps]
    assert commands[0] == "stop anubis"
    assert "up -d --wait" not in commands


@pytest.mark.unit
def test_the_key_is_gone_before_the_public_door_opens(
    tmp_path: Path, answers: dict[str, Any]
) -> None:
    answers["users"] = [{"isAdmin": True, "disabled": False}]
    service = _Recorder(tmp_path)
    report = service.up(_INSTANCE)
    assert report is not None
    assert report.created == ("right enter-dates", "what applications are told", "client calendar")
    start = "up -d --wait --force-recreate pocket-id"
    assert service.steps[1:] == [(start, True), (start, False), ("up -d --wait", False)]
    kept = service.settings.secrets_dir / "client_calendar"
    assert kept.read_text().split() == ["id-1", "s" * 32]
    assert kept.stat().st_mode & 0o077 == 0


@pytest.mark.unit
def test_a_failure_leaves_no_key_behind(
    tmp_path: Path, answers: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object) -> None:
        raise ServiceError("no")

    monkeypatch.setattr(PocketId, "apply", fail)
    service = _Recorder(tmp_path)
    with pytest.raises(ServiceError, match="no"):
        service.up(_INSTANCE)
    assert service.steps[-1] == ("stop pocket-id", False)


@pytest.mark.unit
def test_a_changed_label_is_corrected_and_extras_are_only_named(
    tmp_path: Path, answers: dict[str, Any]
) -> None:
    answers["users"] = [{"isAdmin": True, "disabled": False}]
    answers["groups"] = [
        {"id": "g1", "name": "enter-dates", "friendlyName": "Old"},
        {"id": "g2", "name": "forgotten", "friendlyName": "Forgotten"},
    ]
    answers["clients"] = [{"id": "id-1", "name": "Kalender", "pkceEnabled": False}]
    told = {"id": "p1", "name": "Chosen name, organisation and rights", "isDefault": False}
    answers["policies"] = [told]
    service = _Recorder(tmp_path)
    service._prepare_secrets()
    service._keep_client_secret("calendar", "kept")
    report = service.up(_INSTANCE)
    assert report is not None
    assert report.updated == ("right enter-dates", "what applications are told", "client calendar")
    assert report.undeclared == ("right forgotten",)
    changes = [(method, path) for method, path, _ in answers["calls"] if method != "GET"]
    assert changes == [
        ("PUT", "/user-groups/g1"),
        ("PUT", "/claim-mapping-policies/p1"),
        ("PATCH", "/clients/id-1"),
    ]


@pytest.mark.unit
def test_secrets_are_made_once_and_never_for_a_database_that_has_others(
    tmp_path: Path, answers: dict[str, Any]
) -> None:
    service = _Recorder(tmp_path)
    service.up(_INSTANCE)
    folder = service.settings.secrets_dir
    assert folder.stat().st_mode & 0o077 == 0
    before = {path.name: path.read_text() for path in folder.iterdir()}
    service.has_database = True
    service.up(_INSTANCE)
    assert {path.name: path.read_text() for path in folder.iterdir()} == before

    (folder / "encryption_key").unlink()
    with pytest.raises(ServiceError, match="put them back"):
        service.up(_INSTANCE)


@pytest.mark.unit
def test_no_readable_backup_is_made(tmp_path: Path) -> None:
    with pytest.raises(ServiceError, match="LOGIN_BACKUP_KEY"):
        _Recorder(tmp_path).backup(dt.datetime.now(dt.UTC))


@pytest.mark.unit
def test_old_backups_go(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service = _Recorder(tmp_path)
    object.__setattr__(service.settings, "backup_key", tmp_path / "key.pub")
    now = dt.datetime(2026, 12, 30, 12, tzinfo=dt.UTC)
    folder = service.settings.backup_dir
    folder.mkdir()
    for name, age in (("login-old.dump.gpg", 31), ("login-new.dump.gpg", 29), ("notes", 99)):
        (folder / name).write_text("x")
        moment = (now - dt.timedelta(days=age)).timestamp()
        os.utime(folder / name, (moment, moment))

    def pipe(source: list[str], sink: list[str]) -> None:
        Path(sink[sink.index("--output") + 1]).write_text("encrypted")

    monkeypatch.setattr(service, "_pipe", pipe)
    made = service.backup(now)
    assert sorted(path.name for path in folder.iterdir()) == [
        "login-20261230T120000Z.dump.gpg",
        "login-new.dump.gpg",
        "notes",
    ]
    assert made.stat().st_mode & 0o077 == 0


@pytest.mark.unit
def test_a_lost_client_secret_is_replaced(tmp_path: Path, answers: dict[str, Any]) -> None:
    answers["users"] = [{"isAdmin": True, "disabled": False}]
    service = _Recorder(tmp_path)
    service.up(_INSTANCE)
    kept = service.settings.secrets_dir / "client_calendar"
    kept.unlink()
    body = next(
        body for method, path, body in answers["calls"] if (method, path) == ("POST", "/clients")
    )
    answers["clients"] = [{"id": "id-1", **body}]
    report = service.up(_INSTANCE)
    assert report is not None
    assert "secret of client calendar" in report.updated
    assert kept.read_text().split() == ["id-1", "n" * 32]


@pytest.mark.unit
def test_a_key_left_by_a_killed_run_is_emptied(tmp_path: Path) -> None:
    service = _Recorder(tmp_path)
    service._prepare_secrets()
    key = service.settings.secrets_dir / "setup_key"
    key.write_text("left behind")
    service._prepare_secrets()
    assert key.read_text() == ""


@pytest.mark.unit
def test_a_restore_needs_the_key_of_its_backup(tmp_path: Path) -> None:
    backup = tmp_path / "backup"
    backup.touch()
    service = _Recorder(tmp_path)
    with pytest.raises(ServiceError, match="encryption_key"):
        service.restore(backup)
    assert service.steps == []
