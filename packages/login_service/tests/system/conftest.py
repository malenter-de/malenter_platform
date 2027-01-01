"""A login service of its own for the tests, and visitors who come through its public door.

The tests play the reverse proxy a host has in front: each visitor arrives with an address of
its own in `X-Forwarded-For`. A visitor does what a browser does -- solves the task at the
door, keeps cookies, signs with a passkey -- without being one.
"""

from __future__ import annotations

import base64
import contextlib
import gzip
import hashlib
import http.client
import itertools
import json
import os
import re
import secrets
import socket
import subprocess
import urllib.parse
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

from login_service.pocket_id import Admin
from login_service.service import Service
from login_service.settings import load_instance, load_settings

_ROOT = Path(__file__).resolve().parents[4]
_ADDRESSES = itertools.count(1)
# Stands in for an application: keeps what the login service tells it on its error output.
_LISTENER = """read -r line; length=0
while read -r header; do
  header=$(printf %s "$header" | tr -d '\\r'); [ -z "$header" ] && break
  case "$header" in [Cc]ontent-[Ll]ength:*) length=${header#*: };; esac
done
head -c "$length" >&2; echo >&2
printf 'HTTP/1.1 200 OK\\r\\nContent-Length: 0\\r\\nConnection: close\\r\\n\\r\\n'"""


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Passkey:
    """A passkey device: one key pair for one service, always with the person confirmed."""

    def __init__(self, origin: str) -> None:
        self._origin = origin
        host = urllib.parse.urlsplit(origin).hostname or ""
        self._rp_hash = hashlib.sha256(host.encode()).digest()
        self._key = ec.generate_private_key(ec.SECP256R1())
        self._id = secrets.token_bytes(32)
        self._user = ""

    def _client_data(self, kind: str, challenge: str) -> bytes:
        data = {"type": kind, "challenge": challenge, "origin": self._origin, "crossOrigin": False}
        return json.dumps(data).encode()

    def _answer(self, response: dict[str, Any]) -> dict[str, Any]:
        name = _b64(self._id)
        return {"id": name, "rawId": name, "type": "public-key", "response": response}

    def register(self, options: dict[str, Any]) -> dict[str, Any]:
        """Answers a request to create a passkey."""
        self._user = options["user"]["id"]
        point = self._key.public_key().public_numbers()
        x, y = (number.to_bytes(32) for number in (point.x, point.y))
        public = b"\xa5\x01\x02\x03\x26\x20\x01\x21\x58\x20" + x + b"\x22\x58\x20" + y
        auth = self._rp_hash + b"\x45" + bytes(4) + bytes(16) + b"\x00\x20" + self._id + public
        attestation = b"\xa3\x63fmt\x64none\x67attStmt\xa0\x68authData\x58" + bytes([len(auth)])
        client_data = self._client_data("webauthn.create", options["challenge"])
        return self._answer(
            {"clientDataJSON": _b64(client_data), "attestationObject": _b64(attestation + auth)}
        )

    def sign(self, options: dict[str, Any]) -> dict[str, Any]:
        """Answers a request to sign in."""
        client_data = self._client_data("webauthn.get", options["challenge"])
        auth = self._rp_hash + b"\x05" + bytes(4)
        signed = auth + hashlib.sha256(client_data).digest()
        return self._answer(
            {
                "clientDataJSON": _b64(client_data),
                "authenticatorData": _b64(auth),
                "signature": _b64(self._key.sign(signed, ec.ECDSA(hashes.SHA256()))),
                "userHandle": self._user,
            }
        )


@dataclass
class Answer:
    """What came back."""

    status: int
    headers: http.client.HTTPMessage
    text: str

    @property
    def json(self) -> Any:
        """The body as JSON, or None."""
        try:
            return json.loads(self.text)
        except ValueError:
            return None


@dataclass
class Visitor:
    """Someone at one of the two doors, with cookies and a network address of their own."""

    origin: str
    door: str
    address: str = field(default_factory=lambda: f"203.0.113.{next(_ADDRESSES)}")
    cookies: dict[str, str] = field(default_factory=dict)

    def request(self, method: str, path: str, body: Any = None, **headers: str) -> Answer:
        """Sends one request as a page of the service would; follows no redirect."""
        connection = http.client.HTTPConnection(self.door, timeout=20)
        sent = {
            "Host": urllib.parse.urlsplit(self.origin).netloc,
            "Origin": self.origin,
            "Sec-Fetch-Site": "same-origin",
            # Anubis turns away some visitors who do not offer this, as every browser does.
            "Accept-Encoding": "gzip",
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) test",
            "X-Forwarded-For": self.address,
            "Cookie": "; ".join(f"{name}={value}" for name, value in self.cookies.items()),
        }
        data = None
        if isinstance(body, bytes):
            data, sent["Content-Type"] = body, "application/x-www-form-urlencoded"
        elif body is not None:
            data, sent["Content-Type"] = json.dumps(body).encode(), "application/json"
        sent |= {name.replace("_", "-"): value for name, value in headers.items()}
        try:
            connection.request(method, path, data, sent)
            response = connection.getresponse()
            content = response.read()
            if response.headers.get("Content-Encoding") == "gzip":
                content = gzip.decompress(content)
            text = content.decode(errors="replace")
        finally:
            connection.close()
        for line in response.headers.get_all("Set-Cookie") or []:
            for name, morsel in SimpleCookie(line).items():
                if morsel["max-age"] == "0" or not morsel.value:
                    self.cookies.pop(name, None)
                else:
                    self.cookies[name] = morsel.value
        return Answer(response.status, response.headers, text)

    def api(self, method: str, path: str, body: Any = None) -> Answer:
        """Calls Pocket ID's interface."""
        return self.request(method, f"/api{path}", body)

    def pass_robot_check(self) -> None:
        """Solves the task Anubis sets, as a browser's script does."""
        page = self.request("GET", "/login")
        assert page.status == 401
        found = re.search(r'id="anubis_challenge"[^>]*>(.*?)</script>', page.text, re.DOTALL)
        assert found is not None
        task = json.loads(found[1])
        zeros = "0" * task["rules"]["difficulty"]
        text = task["challenge"]["randomData"]
        nonce, digest = next(
            (nonce, digest)
            for nonce in itertools.count()
            if (digest := hashlib.sha256(f"{text}{nonce}".encode()).hexdigest()).startswith(zeros)
        )
        query = urllib.parse.urlencode(
            {
                "id": task["challenge"]["id"],
                "response": digest,
                "nonce": nonce,
                "redir": f"{self.origin}/login",
                "elapsedTime": 900,
            }
        )
        passed = self.request("GET", f"/.within.website/x/cmd/anubis/api/pass-challenge?{query}")
        assert passed.status == 302

    # --- signing in -----------------------------------------------------------------------

    def use_code(self, code: str) -> Answer:
        """Signs in with a code that works once."""
        return self.api("POST", "/one-time-access-token", {"token": code})

    def add_passkey(self) -> Passkey:
        """Adds a passkey to the account this visitor is signed in to."""
        passkey = Passkey(self.origin)
        options = self.api("GET", "/webauthn/register/start").json
        done = self.api("POST", "/webauthn/register/finish", passkey.register(options))
        assert done.status == 200, done.text
        return passkey

    def sign_in(self, passkey: Passkey) -> Answer:
        """Signs in with a passkey."""
        options = self.api("GET", "/webauthn/login/start").json
        return self.api("POST", "/webauthn/login/finish", passkey.sign(options))

    def is_signed_in(self) -> bool:
        """Whether the session still counts."""
        return self.api("GET", "/users/me").status == 200


@dataclass
class App:
    """An application of the platform, seen from its server."""

    client_id: str
    secret: str
    callback: str
    anyone: Visitor

    def authorize(self, visitor: Visitor, **extra: str) -> dict[str, str]:
        """Sends a visitor to sign in; returns what the application gets back."""
        verifier = secrets.token_urlsafe(48)
        wanted = {
            "client_id": self.client_id,
            "redirect_uri": self.callback,
            "response_type": "code",
            "scope": "openid profile groups",
            "state": "state-of-the-app",
            "nonce": "nonce-of-the-app",
            "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()),
            "code_challenge_method": "S256",
        } | extra
        query = urllib.parse.urlencode({key: value for key, value in wanted.items() if value})
        url = f"{visitor.origin}/authorize?{query}"
        for _ in range(12):
            if url.startswith(self.callback):
                return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query)) | {
                    "verifier": verifier
                }
            parts = urllib.parse.urlsplit(url)
            if "error=" in parts.query:
                return {}
            if "interaction" in parts.path:
                url = self._interact(visitor, parts)
                if not url:
                    return {}
                continue
            answer = visitor.request("GET", f"{parts.path}?{parts.query}")
            if not (location := answer.headers.get("Location")):
                return {"status": str(answer.status), "text": answer.text}
            url = urllib.parse.urljoin(url, location)
        raise AssertionError("the sign-in goes round in circles")

    @staticmethod
    def _interact(visitor: Visitor, parts: urllib.parse.SplitResult) -> str:
        values = list(urllib.parse.parse_qs(parts.query).values())
        name = values[0][0] if values else parts.path.rsplit("/", 1)[-1]
        state = visitor.api("GET", f"/oidc/interactions/{name}").json
        for _ in range(6):
            step = state.get("currentStep") or next(iter(state.get("requiredSteps") or []), None)
            done = visitor.api(
                "POST",
                f"/oidc/interactions/{name}/complete",
                {"step": step, "scopes": state.get("scopes")},
            )
            if done.status != 200:
                return ""
            if done.json.get("redirectUrl"):
                return done.json["redirectUrl"]
            state = done.json["interaction"]
        return ""

    def token(self, **values: str) -> Answer:
        """Calls the token endpoint as this application."""
        form = {"client_id": self.client_id, "client_secret": self.secret} | values
        body = urllib.parse.urlencode({key: value for key, value in form.items() if value})
        return self.anyone.request("POST", "/api/oidc/token", body.encode())

    def redeem(self, back: dict[str, str], **extra: str) -> Answer:
        """Turns the code of a sign-in into tokens."""
        values = {
            "grant_type": "authorization_code",
            "code": back["code"],
            "redirect_uri": self.callback,
            "code_verifier": back["verifier"],
        }
        return self.token(**(values | extra))


@dataclass
class Person:
    """An invented account."""

    id: str
    username: str
    email: str


class KeyKeeper(Service):
    """Remembers every admin key Pocket ID was given, to try them again later."""

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self.used_keys: list[str] = []

    def _write_secret(self, name: str, value: str) -> None:
        if name == "setup_key" and value:
            self.used_keys.append(value)
        super()._write_secret(name, value)


@dataclass
class Running:
    """The service under test and everyone who has to do with it."""

    service: KeyKeeper
    project: str
    instance: Path
    public: str
    admin: Visitor
    admin_passkey: Passkey
    app: App
    mail_door: str

    def visitor(self, *, passed: bool = True, address: str | None = None) -> Visitor:
        """Someone new at the public door, by default past the robot check."""
        visitor = Visitor(self.service.settings.url, self.public)
        visitor.address = address or visitor.address
        if passed:
            visitor.pass_robot_check()
        return visitor

    def person(self, *rights: str) -> Person:
        """An account with a confirmed address and these rights."""
        username = f"person{secrets.token_hex(4)}"
        made = self.admin.api(
            "POST",
            "/admin/users",
            {
                "username": username,
                "email": f"{username}@example.test",
                "emailVerified": True,
                "firstName": "Ada",
                "lastName": "Beispiel",
                "displayName": "Ada Beispiel",
                "isAdmin": False,
                "disabled": False,
                "userGroupIds": [],
            },
        )
        assert made.status == 201, made.text
        person = Person(made.json["id"], username, made.json["email"])
        if rights:
            self.set_rights(person, *rights)
        return person

    def set_rights(self, person: Person, *rights: str) -> None:
        """What an admin does on the person's page."""
        known = self.admin.api("GET", "/admin/user-groups").json["data"]
        ids = [group["id"] for group in known if group["name"] in rights]
        assert len(ids) == len(rights)
        done = self.admin.api("PUT", f"/admin/users/{person.id}/user-groups", {"userGroupIds": ids})
        assert done.status == 200, done.text

    def code_for(self, person: Person, ttl: str = "1h") -> str:
        """A sign-in code an admin hands out."""
        made = self.admin.api(
            "POST", f"/admin/users/{person.id}/one-time-access-token", {"ttl": ttl}
        )
        assert made.status == 201, made.text
        return made.json["token"]

    def signed_in(self, person: Person) -> Visitor:
        """This person in a browser, signed in."""
        visitor = self.visitor()
        assert visitor.use_code(self.code_for(person)).status == 200
        return visitor

    def mails(self, address: str) -> list[str]:
        """The text of every mail to an address, the newest first."""
        catcher = Visitor(f"http://{self.mail_door}", self.mail_door)
        query = urllib.parse.urlencode({"query": f"to:{address}"})
        found = catcher.request("GET", f"/api/v1/search?{query}").json["messages"]
        return [
            catcher.request("GET", f"/api/v1/message/{mail['ID']}").json["Text"] for mail in found
        ]

    def sql(self, statement: str) -> str:
        """Asks the database directly, as nobody outside can."""
        return self.service.compose(
            *("exec", "-T", "db", "psql", "-U", "postgres", "-d", "pocketid", "-Atc", statement)
        ).strip()

    def told_app(self) -> str:
        """What the application was told since the start."""
        return self.logs("app")

    def logs(self, container: str) -> str:
        """Everything a container has printed."""
        done = subprocess.run(
            ["podman", "logs", f"{self.project}-{container}-1"],
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout + done.stderr


def _free_ports(count: int) -> list[int]:
    with contextlib.ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket()) for _ in range(count)]
        for each in sockets:
            each.bind(("127.0.0.1", 0))
        return [each.getsockname()[1] for each in sockets]


def _gpg_key(home: Path) -> Path:
    """Makes a key for the backups, as whoever may restore them does once."""
    home.mkdir(mode=0o700)
    environ = {**os.environ, "GNUPGHOME": str(home)}
    gpg = ["gpg", "--batch", "--quiet", "--passphrase", "", "--pinentry-mode", "loopback"]
    subprocess.run(
        [*gpg, "--quick-gen-key", "backup-test", "default", "default"], env=environ, check=True
    )
    public = home / "backup.pub"
    subprocess.run(
        [*gpg, "--output", str(public), "--export", "backup-test"], env=environ, check=True
    )
    return public


@pytest.fixture(scope="session")
def running(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Running]:
    """Starts the service as `just login-service` does, with an admin and one application."""
    if os.environ.get("MALENTER_TEST_LOGIN") != "1":
        pytest.skip("starts containers: `just login-service-test`")
    folder = tmp_path_factory.mktemp("login")
    project = f"malenter-login-test-{secrets.token_hex(3)}"
    public, admin_port, mail, app_port = _free_ports(4)
    callback = f"http://localhost:{app_port}/callback"
    env_file = folder / "env"
    env_file.write_text(
        f"""LOGIN_URL=http://localhost:{public}
LOGIN_PUBLIC_BIND=127.0.0.1:{public}
LOGIN_ADMIN_BIND=127.0.0.1:{admin_port}
LOGIN_NO_PROXY=false
LOGIN_SUBNET=10.91.{secrets.randbelow(256)}.0/24
LOGIN_LOCAL_MAIL=true
LOGIN_MAIL_BIND=127.0.0.1:{mail}
LOGIN_SMTP_HOST=mail
LOGIN_SMTP_PORT=1025
LOGIN_SMTP_TLS=none
LOGIN_SMTP_FROM=konto@example.test
LOGIN_SECRETS_DIR={folder}/secrets
LOGIN_BACKUP_DIR={folder}/backups
LOGIN_BACKUP_KEY={_gpg_key(folder / "gpg")}
""",
        encoding="utf-8",
    )
    instance = folder / "login.toml"
    instance.write_text(
        f"""title = "Muster-Konto"

[[rights]]
name = "enter-dates"
label = "Termine eintragen"

[[rights]]
name = "own-calendar"
label = "Eigener Kalender"

[[clients]]
name = "test-app"
label = "Test-Anwendung"
callback = "{callback}"
backchannel_logout = "http://app:9090/logout"
""",
        encoding="utf-8",
    )
    environ = {**os.environ, "GNUPGHOME": str(folder / "gpg")}
    settings = load_settings(env_file, _ROOT, load_instance(instance).title)
    service = KeyKeeper(settings, _ROOT / "deploy/login/compose.yml", project, environ)
    try:
        assert service.up(load_instance(instance)) is None, "nobody is an admin yet"
        with pytest.raises(ConnectionError):
            Visitor(settings.url, f"127.0.0.1:{public}").request("GET", "/")
        eva = Admin("admin", "admin@example.test", "Eva", "Beispiel")
        report = service.up(load_instance(instance), eva)
        assert report is not None
        assert report.created == report.updated == report.undeclared == ()
        admin = Visitor(settings.url, f"127.0.0.1:{admin_port}")
        path = service.sign_in_path("admin")
        assert admin.use_code(path.rsplit("/", 1)[-1]).status == 200
        passkey = admin.add_passkey()
        subprocess.run(
            [
                *("podman", "run", "--detach", "--name", f"{project}-app-1"),
                *("--network", f"{project}_door", "--network-alias", "app"),
                "docker.io/library/postgres@sha256:"
                "8b91ad9fee480dd9c050dd82285299bd6922db2a7cf19afb00fdb936ec561ce5",
                *("nc", "-lk", "-p", "9090", "-e", "sh", "-c", _LISTENER),
            ],
            check=True,
            capture_output=True,
        )
        client_id, secret = (settings.secrets_dir / "client_test-app").read_text().split()
        door = f"127.0.0.1:{public}"
        yield Running(
            service=service,
            project=project,
            instance=instance,
            public=door,
            admin=admin,
            admin_passkey=passkey,
            app=App(client_id, secret, callback, Visitor(settings.url, door)),
            mail_door=f"127.0.0.1:{mail}",
        )
    finally:
        subprocess.run(["podman", "rm", "-f", f"{project}-app-1"], check=False, capture_output=True)
        service.compose("down", "--volumes")
