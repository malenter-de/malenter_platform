"""`just login-service <step>`: runs the platform's login service (docs/development/login-service.md)."""

from __future__ import annotations

import argparse
import datetime as dt
import os
import signal
import sys
from collections.abc import Sequence
from pathlib import Path

from login_service.pocket_id import Admin, PocketIdError
from login_service.service import Service, ServiceError
from login_service.settings import Instance, SettingsError, load_instance, load_settings

_FOLDER = Path("deploy/login")
_PROJECT = "malenter-login"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="just login-service", description=__doc__)
    parser.add_argument("--instance", type=Path, required=True, help="its folder")
    steps = parser.add_subparsers(dest="step", required=True)
    steps.add_parser("up", help="start it, in the state the instance declares")
    admin = steps.add_parser("admin", help="create an admin, start everything, print their link")
    for name in ("username", "email", "first_name", "last_name"):
        admin.add_argument(name)
    link = steps.add_parser("link", help="sign an admin in without a passkey: once, at either door")
    link.add_argument("username")
    steps.add_parser("status", help="what runs")
    steps.add_parser("down", help="stop it; the database stays")
    steps.add_parser("backup", help="write an encrypted backup")
    restore = steps.add_parser("restore", help="replace the database by a backup")
    restore.add_argument("file", type=Path)
    return parser


def _up(service: Service, instance: Instance, admin: Admin | None = None) -> int:
    report = service.up(instance, admin)
    if report is None:
        print("There is no admin yet, so the public door stays shut. Create one:")
        print("  just login-service admin <username> <mail address> <first name> <last name>")
        return 1
    for word, items in (
        ("created", report.created),
        ("updated", report.updated),
        ("not declared, left alone", report.undeclared),
    ):
        if items:
            print(f"{word}: {', '.join(items)}")
    print(f"The login service runs at {service.settings.url}")
    return 0


def _print_link(service: Service, username: str) -> None:
    path = service.sign_in_path(username)
    print("Signs in once, within an hour, at one of the two:")
    print(f"  to add a passkey:  {service.settings.url}{path}")
    print(f"  to administer:     {service.settings.admin_url}{path}")


def _run(args: argparse.Namespace) -> int:
    root = Path.cwd()
    env_file = _FOLDER / ".env"
    if not env_file.exists():
        env_file = _FOLDER / ".env.example"
    instance = load_instance(args.instance / "login.toml")
    settings = load_settings(env_file, root, instance.title)
    service = Service(settings, root / _FOLDER / "compose.yml", _PROJECT, dict(os.environ))
    match args.step:
        case "up":
            return _up(service, instance)
        case "admin":
            _up(
                service,
                instance,
                Admin(args.username, args.email, args.first_name, args.last_name),
            )
            _print_link(service, args.username)
        case "link":
            _print_link(service, args.username)
        case "status":
            print(service.compose("ps"), end="")
        case "down":
            service.down()
        case "backup":
            print(service.backup(dt.datetime.now(dt.UTC)))
        case "restore":
            service.restore(args.file)
            print("Restored; the public door is shut. Whoever was blocked, deleted or lost a right")
            print("since the backup has it all back. Put that right, then: just login-service up")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Runs one step; a refusal is one line, not a traceback."""
    args = _parser().parse_args(argv)
    # Ended from outside, it still has to take the admin key away.
    for number in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, lambda received, _: sys.exit(128 + received))
    try:
        return _run(args)
    except (SettingsError, ServiceError, PocketIdError) as error:
        print(f"login-service: {error}", file=sys.stderr)
        return 1
