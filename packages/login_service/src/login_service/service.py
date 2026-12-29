"""Starts and stops the containers, keeps their secrets, and makes and restores backups."""

from __future__ import annotations

import contextlib
import datetime as dt
import secrets
import subprocess
import urllib.parse
from collections.abc import Generator, Mapping, Sequence
from pathlib import Path

from login_service.pocket_id import Admin, PocketId, Report
from login_service.settings import Instance, Settings

BACKUP_DAYS = 30
_BACKUP_GLOB = "login-*.dump.gpg"
_SETUP_KEY = "setup_key"
# Where Pocket ID notes which of its processes run. Restored, it would wait 90 seconds for
# the one that ran when the backup was made.
_RUNNING_PROGRAM = ("francis_hosts", "francis_host_actor_types", "francis_active_actors")


class ServiceError(RuntimeError):
    """A container, a backup or a secret is not in the state a step needs."""


class Service:
    """One running login service: a Compose project and the files its settings name."""

    def __init__(
        self, settings: Settings, compose_file: Path, project: str, environ: Mapping[str, str]
    ) -> None:
        """Keeps what is needed to call Compose; starts nothing."""
        self.settings = settings
        self._command = ["podman", "compose", "--project-name", project, "-f", str(compose_file)]
        if settings.local_mail:
            self._command += ["--profile", "local"]
        self._project = project
        self._environ = {
            **environ,
            **settings.compose_env,
            "PODMAN_COMPOSE_WARNING_LOGS": "false",
        }

    # --- containers -----------------------------------------------------------------------

    def compose(self, *args: str) -> str:
        """Runs one Compose command and returns what it prints."""
        done = subprocess.run(
            [*self._command, *args],
            env=self._environ,
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode:
            raise ServiceError(f"compose {args[0]} failed:\n{done.stderr.strip()[-2000:]}")
        return done.stdout

    def _database_exists(self) -> bool:
        done = subprocess.run(
            ["podman", "volume", "exists", f"{self._project}_db_data"], check=False
        )
        return done.returncode == 0

    def up(self, instance: Instance, admin: Admin | None = None) -> Report | None:
        """Starts the service in its declared state; the public door opens last.

        Args:
            instance: the rights and applications to have.
            admin: someone to create who may administer the service.

        Returns:
            What changed, or None while there is no admin. Until then the public door stays
            shut: whoever comes first could otherwise make themselves the admin.
        """
        self._prepare_secrets()
        with self._admin_interface() as pocket_id:
            if admin:
                pocket_id.create_admin(admin)
            report = pocket_id.apply(instance, self._client_file_exists, self._keep_client_secret)
            has_admin = pocket_id.has_admin()
        if not has_admin:
            return None
        self.compose("up", "-d", "--wait")
        return report

    def sign_in_path(self, username: str) -> str:
        """Returns the path that signs this person in once, at either door."""
        output = self.compose(
            "exec", "-T", "pocket-id", "/app/pocket-id", "one-time-access-token", username
        )
        for word in output.split():
            if word.startswith(self.settings.url):
                return word.removeprefix(self.settings.url)
        raise ServiceError(f"Pocket ID gave no link for {username}")

    def down(self) -> None:
        """Stops and removes the containers; the database stays."""
        self.compose("down")

    @contextlib.contextmanager
    def _admin_interface(self) -> Generator[PocketId]:
        """Gives Pocket ID an admin key for the length of the block, with the public door shut."""
        key = secrets.token_urlsafe(48)
        self.compose("stop", "anubis")
        self._write_secret(_SETUP_KEY, key)
        try:
            self._start_pocket_id()
            yield PocketId(self.settings.admin_url, key)
        except BaseException:
            # Rather no login service than one that still takes the key.
            self._write_secret(_SETUP_KEY, "")
            with contextlib.suppress(ServiceError):
                self.compose("stop", "pocket-id")
            raise
        self._write_secret(_SETUP_KEY, "")
        self._start_pocket_id()

    def _start_pocket_id(self) -> None:
        """Starts it anew: it reads its secrets when it starts."""
        self.compose("up", "-d", "--wait", "--force-recreate", "pocket-id")

    # --- secrets --------------------------------------------------------------------------

    def _write_secret(self, name: str, value: str) -> None:
        """Writes in place: a container holds the file itself, not its name."""
        path = self.settings.secrets_dir / name
        if not path.exists():
            path.touch(mode=0o600)
        path.write_text(value, encoding="utf-8")
        # Readable for the container's own user; the folder keeps everybody else out.
        path.chmod(0o644)

    def _client_file_exists(self, client: str) -> bool:
        return (self.settings.secrets_dir / f"client_{client}").exists()

    def _keep_client_secret(self, client: str, value: str) -> None:
        path = self.settings.secrets_dir / f"client_{client}"
        path.touch(mode=0o600)
        path.write_text(value, encoding="utf-8")

    def _prepare_secrets(self) -> None:
        """Makes what is missing, once. Never replaces a secret and never prints one."""
        folder = self.settings.secrets_dir
        folder.mkdir(parents=True, exist_ok=True)
        folder.chmod(0o700)
        if not (folder / "encryption_key").exists() and self._database_exists():
            raise ServiceError(
                f"there is a database, but no secrets for it in {folder}: put them back, or "
                f"remove the volume {self._project}_db_data if nothing in it is needed"
            )
        password = secrets.token_urlsafe(32)
        made = {
            "db_owner_password": secrets.token_urlsafe(32),
            "db_password": password,
            "db_connection": (
                f"postgresql://pocketid:{urllib.parse.quote(password)}@db:5432/pocketid"
                "?sslmode=disable"
            ),
            "anubis_key": secrets.token_hex(32),
            "smtp_password": "",
            # Last: its presence says that the others are there, too.
            "encryption_key": secrets.token_urlsafe(48),
        }
        if (folder / "db_password").exists() != (folder / "db_connection").exists():
            raise ServiceError(f"db_password and db_connection belong together: {folder}")
        for name, value in made.items():
            if not (folder / name).exists():
                self._write_secret(name, value)
        # A run that was killed may have left one behind.
        self._write_secret(_SETUP_KEY, "")

    # --- backup ---------------------------------------------------------------------------

    def _in_database(self, *command: str) -> list[str]:
        return [*self._command, "exec", "-T", "db", *command]

    def backup(self, now: dt.datetime) -> Path:
        """Writes the database encrypted for the key in the settings, and drops old backups.

        The encryption key of Pocket ID is not in it: without that key a backup is worthless,
        so the two are kept apart.
        """
        key = self.settings.backup_key
        if key is None:
            raise ServiceError("no backup without LOGIN_BACKUP_KEY: it would lie there readable")
        folder = self.settings.backup_dir
        folder.mkdir(parents=True, exist_ok=True)
        folder.chmod(0o700)
        target = folder / f"login-{now:%Y%m%dT%H%M%SZ}.dump.gpg"
        partial = target.with_suffix(".partial")
        dump = self._in_database(
            *("pg_dump", "-U", "postgres", "--format=custom"),
            *(f"--exclude-table-data={table}" for table in _RUNNING_PROGRAM),
            "pocketid",
        )
        encrypt = [
            *("gpg", "--batch", "--yes", "--quiet", "--trust-model", "always"),
            *("--recipient-file", str(key), "--output", str(partial), "--encrypt"),
        ]
        try:
            self._pipe(dump, encrypt)
            partial.chmod(0o600)
            partial.replace(target)
        finally:
            partial.unlink(missing_ok=True)
        # A deleted person must not live on in backups for longer than this.
        oldest = (now - dt.timedelta(days=BACKUP_DAYS)).timestamp()
        for path in folder.glob(_BACKUP_GLOB):
            if path != target and path.stat().st_mtime < oldest:
                path.unlink()
        return target

    def restore(self, backup: Path) -> None:
        """Replaces the database by a backup and leaves the public door shut.

        The old database goes only once Pocket ID runs on the new one; if it does not, the old
        one is put back.
        """
        if not backup.is_file():
            raise ServiceError(f"no such backup: {backup}")
        if not (self.settings.secrets_dir / "encryption_key").exists():
            raise ServiceError(
                "put the encryption_key that belongs to this backup into "
                f"{self.settings.secrets_dir} first; nothing in it can be used without"
            )
        self._prepare_secrets()
        self.compose("up", "-d", "--wait", "db")
        self._sql("DROP DATABASE IF EXISTS pocketid_restored")
        self._sql("CREATE DATABASE pocketid_restored OWNER pocketid")
        self._sql("REVOKE ALL ON DATABASE pocketid_restored FROM PUBLIC")
        load = self._in_database(
            *("pg_restore", "-U", "postgres", "--dbname=pocketid_restored"),
            *("--no-owner", "--role=pocketid", "--exit-on-error", "--single-transaction"),
        )
        self._pipe(["gpg", "--batch", "--quiet", "--decrypt", str(backup)], load)
        self.compose("stop", "anubis", "pocket-id")
        self._sql("DROP DATABASE IF EXISTS pocketid_old")
        self._sql("ALTER DATABASE pocketid RENAME TO pocketid_old")
        self._sql("ALTER DATABASE pocketid_restored RENAME TO pocketid")
        try:
            self._start_pocket_id()
        except ServiceError as error:
            self.compose("stop", "pocket-id")
            self._sql("ALTER DATABASE pocketid RENAME TO pocketid_restored")
            self._sql("ALTER DATABASE pocketid_old RENAME TO pocketid")
            raise ServiceError(
                "Pocket ID does not start on this backup; the database from before is back in "
                "place. Does the encryption_key belong to the backup?"
            ) from error
        self._sql("DROP DATABASE pocketid_old")

    def _sql(self, statement: str) -> None:
        self.compose(
            *("exec", "-T", "db", "psql", "-U", "postgres", "-d", "postgres"),
            *("-v", "ON_ERROR_STOP=1", "-qc", statement),
        )

    def _pipe(self, source: Sequence[str], sink: Sequence[str]) -> None:
        """Runs `source | sink`; a failure on either side counts."""
        with subprocess.Popen(source, env=self._environ, stdout=subprocess.PIPE) as first:
            second = subprocess.run(
                sink, env=self._environ, stdin=first.stdout, capture_output=True, check=False
            )
            if first.stdout:
                first.stdout.close()
        if first.returncode or second.returncode:
            reason = second.stderr.decode(errors="replace").strip()[-500:]
            raise ServiceError(f"{source[0]} | {sink[0]} failed: {reason}")
