"""What the login service must do and refuse, through its real doors (docs/development/login-service-security.md)."""

from __future__ import annotations

import json
import re
import subprocess
import time
from base64 import b64encode, urlsafe_b64decode
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from .conftest import Running, Visitor

pytestmark = [pytest.mark.system, pytest.mark.timeout(60)]


def _claims(token: str) -> dict[str, Any]:
    """Reads what a token says, without checking who signed it."""
    part = token.split(".")[1]
    return json.loads(urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def _eventually(check: Callable[[], bool], seconds: float = 10) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.2)
    return check()


def _sign_up(visitor: Visitor, username: str, **extra: object) -> int:
    form = {
        "username": username,
        "email": f"{username}@example.test",
        "firstName": "Nora",
        "lastName": "Beispiel",
    }
    return visitor.api("POST", "/signup", form | extra).status


# --- getting an account -------------------------------------------------------------------


def test_a_program_that_skips_the_task_gets_no_account_and_no_mail(running: Running) -> None:
    robot = running.visitor(passed=False)
    assert _sign_up(robot, "robot") == 401
    assert (
        robot.api("POST", "/one-time-access-email", {"email": "admin@example.test"}).status == 401
    )
    assert running.sql("SELECT count(*) FROM users WHERE username = 'robot'") == "0"
    assert running.mails("robot@example.test") == []


def test_nobody_makes_an_account_without_an_admin(running: Running) -> None:
    visitor = running.visitor()
    assert _sign_up(visitor, "nora") == 403
    assert _sign_up(visitor, "nora", token="guessed", isAdmin=True) == 403
    assert running.sql("SELECT count(*) FROM users WHERE username = 'nora'") == "0"
    assert running.mails("nora@example.test") == []


def test_who_was_let_in_gets_a_link_by_mail_and_makes_a_passkey(running: Running) -> None:
    person = running.person()
    sent = running.admin.api(
        "POST", f"/admin/users/{person.id}/one-time-access-email", {"ttl": "168h"}
    )
    assert sent.status == 204, sent.text
    assert _eventually(lambda: bool(running.mails(person.email)))
    found = re.search(r"/lc/(\S+)", running.mails(person.email)[0])
    assert found is not None
    code = found[1].split("?")[0]

    browser = running.visitor()
    assert browser.use_code(code).status == 200
    passkey = browser.add_passkey()
    assert running.visitor().use_code(code).status in {400, 401}

    other_browser = running.visitor()
    assert other_browser.sign_in(passkey).status == 200
    tokens = running.app.redeem(running.app.authorize(other_browser)).json
    assert _claims(tokens["id_token"]).get("groups", []) == []


def test_mails_from_one_address_are_limited_whatever_it_claims(running: Running) -> None:
    def ask(visitor: Visitor, **headers: str) -> int:
        form = {"email": "nobody@example.test"}
        return visitor.request("POST", "/api/one-time-access-email", form, **headers).status

    first = running.visitor()
    answers = [ask(first) for _ in range(12)]
    assert answers[0] == 204
    assert answers[-1] == 429
    # The reverse proxy replaces X-Forwarded-For; X-Real-IP may still be the visitor's own.
    assert ask(first, X_Real_IP="198.51.100.7") == 429
    assert ask(running.visitor()) == 204


def test_a_solved_task_counts_for_one_address_only(running: Running) -> None:
    solver = running.visitor()
    assert solver.request("GET", "/login").status == 200
    accomplice = running.visitor(passed=False)
    accomplice.cookies = dict(solver.cookies)
    for forged in ({}, {"X_Real_IP": solver.address}):
        assert accomplice.request("GET", "/login", **forged).status == 401


# --- codes --------------------------------------------------------------------------------


def test_a_code_works_once_and_only_until_it_expires(running: Running) -> None:
    person = running.person()
    code = running.code_for(person)
    assert running.visitor().use_code(code).status == 200
    assert running.visitor().use_code(code).status in {400, 401}

    late = running.code_for(person, ttl="2s")
    time.sleep(2.5)
    assert running.visitor().use_code(late).status in {400, 401}


def test_a_code_by_mail_works_only_in_the_browser_that_asked(running: Running) -> None:
    person = running.person()
    asking = running.visitor()
    assert asking.api("POST", "/one-time-access-email", {"email": person.email}).status == 204
    assert _eventually(lambda: bool(running.mails(person.email)))
    found = re.search(r"/lc/(\S+)", running.mails(person.email)[0])
    assert found is not None
    code = found[1].split("?")[0]
    assert running.visitor().use_code(code).status in {400, 401}
    assert asking.use_code(code).status == 200


def test_asking_for_a_code_does_not_tell_who_has_an_account(running: Running) -> None:
    known = running.person().email
    answers = [
        running.visitor().api("POST", "/one-time-access-email", {"email": address})
        for address in (known, "nobody@example.test")
    ]
    assert answers[0].status == answers[1].status == 204
    assert answers[0].text == answers[1].text


def test_guessing_codes_is_limited(running: Running) -> None:
    guesser = running.visitor()
    answers = [guesser.use_code(f"wrong{number}").status for number in range(8)]
    assert answers[-1] == 429


# --- rights -------------------------------------------------------------------------------


def test_a_right_shows_in_the_token_and_leaves_it_without_a_new_sign_in(running: Running) -> None:
    person = running.person("enter-dates")
    browser = running.signed_in(person)
    first = running.app.redeem(running.app.authorize(browser)).json
    assert _claims(first["id_token"])["groups"] == ["enter-dates"]

    running.set_rights(person)
    # What an application does before it saves something (spec/login/README.md).
    again = running.app.redeem(running.app.authorize(browser, prompt="none")).json
    assert _claims(again["id_token"]).get("groups", []) == []


def test_a_person_changes_their_name_but_not_their_rights(running: Running) -> None:
    person = running.person()
    browser = running.signed_in(person)
    group = running.admin.api("GET", "/admin/user-groups").json["data"][0]["id"]
    profile = {
        "username": person.username,
        "email": person.email,
        "firstName": "Ada",
        "lastName": "Beispiel",
        "displayName": "Seeadler",
    }
    extra = {"isAdmin": True, "userGroupIds": [group]}

    assert browser.api("PUT", "/users/me", profile | extra).status == 200
    after = browser.api("GET", "/users/me").json
    assert after["displayName"] == "Seeadler"
    assert after["isAdmin"] is False
    assert after.get("userGroups", []) == []
    said = _claims(running.app.redeem(running.app.authorize(browser)).json["id_token"])
    assert said["sub"] == person.id
    assert said["name"] == "Seeadler"

    # Past Anubis, too, the interface refuses someone who is no admin.
    inside = running.signed_in(person)
    inside.door = running.admin.door
    assert inside.is_signed_in()
    rights = inside.api("PUT", f"/admin/users/{person.id}/user-groups", {"userGroupIds": [group]})
    assert rights.status == 403
    assert inside.api("GET", "/admin/users").status == 403
    claim = [{"key": "organisation", "value": "Gemeinde"}]
    assert inside.api("PUT", f"/admin/custom-claims/user/{person.id}", claim).status == 403


def test_a_new_mail_address_counts_only_once_it_is_confirmed(running: Running) -> None:
    person = running.person()
    browser = running.signed_in(person)
    other = f"new-{person.email}"
    profile = {
        "username": person.username,
        "email": other,
        "firstName": "Ada",
        "lastName": "Beispiel",
        "displayName": "Ada Beispiel",
    }
    assert browser.api("PUT", "/users/me", profile).status == 200
    assert browser.api("GET", "/users/me").json["email"] == person.email

    assert _eventually(lambda: bool(running.mails(other)))
    link = re.search(r"verify-email\S*?token=([\w-]+)", running.mails(other)[0])
    assert link is not None
    assert browser.api("POST", "/users/me/verify-email", {"token": link[1]}).status == 204
    assert browser.api("GET", "/users/me").json["email"] == other


@pytest.mark.parametrize(
    "path",
    [
        *("/api/admin/users", "//api/admin/users", "/api//admin/users", "/%61pi/admin/users"),
        *("/api/x/../admin/users", "/api/%61dmin/users", "/api/admin/users%0A"),
        *("/api/signup/setup", "/signup/setup", "/api/api-keys"),
    ],
)
def test_the_public_door_never_leads_to_the_admins_interface(running: Running, path: str) -> None:
    visitor = running.visitor()
    visitor.cookies |= running.admin.cookies
    answer = visitor.request("GET", path)
    assert answer.status in {301, 307, 308, 403, 404, 500}
    assert "@example.test" not in answer.text


def test_a_line_break_does_not_open_the_admins_interface(running: Running) -> None:
    visitor = running.visitor()
    visitor.cookies |= running.admin.cookies
    person = running.person()
    # Pocket ID reads `~` and base64 as an id, and base64 may hold line breaks.
    name = b64encode(person.id.encode()).decode().rstrip("=")
    assert running.admin.request("GET", f"/api/admin/users/~{name}%0A/groups").status == 200
    assert visitor.request("GET", f"/api/admin/users/~{name}%0A/groups").status == 403


def test_nobody_makes_a_key_for_programs_or_signs_in_another_device(running: Running) -> None:
    browser = running.signed_in(running.person())
    key = {"name": "robot", "expiresAt": "2099-01-01T00:00:00Z"}
    assert browser.api("POST", "/api-keys", key).status == 403
    assert browser.api("POST", "/device-login/requests", {}).status in {400, 403, 404}


def test_the_setup_key_is_gone_once_the_service_runs(running: Running) -> None:
    assert (running.service.settings.secrets_dir / "setup_key").read_text() == ""
    stranger = running.visitor(passed=False)
    stranger.door = running.admin.door
    assert running.service.used_keys
    for key in ("", *running.service.used_keys):
        assert stranger.request("GET", "/api/admin/users", X_API_Key=key).status == 401


# --- sessions -----------------------------------------------------------------------------


def test_blocking_ends_sessions_and_tells_the_application(running: Running) -> None:
    person = running.person("enter-dates")
    browser = running.signed_in(person)
    passkey = browser.add_passkey()
    tokens = running.app.redeem(running.app.authorize(browser))
    assert tokens.status == 200
    spare_code = running.code_for(person)

    blocked = running.admin.api("PATCH", f"/admin/users/{person.id}", {"disabled": True})
    assert blocked.status == 200

    assert not browser.is_signed_in()
    renewed = running.app.token(
        grant_type="refresh_token", refresh_token=tokens.json["refresh_token"]
    )
    assert renewed.status in {400, 401}
    assert "code" not in running.app.authorize(browser, prompt="none")
    assert running.visitor().sign_in(passkey).status in {400, 401, 403}
    assert running.visitor().use_code(spare_code).status in {400, 401, 403}

    def told() -> bool:
        tokens = re.findall(r"logout_token=([\w.-]+)", running.told_app())
        return any(_claims(token)["sub"] == person.id for token in tokens)

    assert _eventually(told)


def test_a_deleted_person_leaves_no_contact_details(running: Running) -> None:
    person = running.person()
    running.signed_in(person)
    # Pocket ID wants an admin's passkey again before it deletes someone.
    options = running.admin.api("GET", "/webauthn/login/start").json
    confirmed = running.admin.api(
        "POST", "/webauthn/reauthenticate", running.admin_passkey.sign(options)
    )
    assert confirmed.status in {200, 204}, confirmed.text
    assert running.admin.api("DELETE", f"/admin/users/{person.id}").status == 204
    dump = running.service.compose(
        "exec", "-T", "db", "pg_dump", "-U", "postgres", "--data-only", "pocketid"
    )
    assert person.email not in dump


# --- the application's side ---------------------------------------------------------------


def test_tokens_hold_the_chosen_name_and_nothing_else_about_the_person(running: Running) -> None:
    person = running.person("enter-dates")
    organisation = [{"key": "organisation", "value": "Dorfverein Beispiel"}]
    done = running.admin.api("PUT", f"/admin/custom-claims/user/{person.id}", organisation)
    assert done.status == 200
    browser = running.signed_in(person)
    names = {"firstName": "Ada", "lastName": "Beispielfrau", "displayName": "Seeadler"}
    profile = {"username": person.username, "email": person.email} | names
    assert browser.api("PUT", "/users/me", profile).status == 200
    tokens = running.app.redeem(running.app.authorize(browser)).json
    said = _claims(tokens["id_token"])
    assert said["sub"] == person.id
    assert said["name"] == "Seeadler"
    assert said["organisation"] == "Dorfverein Beispiel"
    assert said["nonce"] == "nonce-of-the-app"
    assert said["aud"] in (running.app.client_id, [running.app.client_id])
    assert tokens["expires_in"] <= 300
    info = running.app.anyone.request(
        "GET", "/api/oidc/userinfo", Authorization=f"Bearer {tokens['access_token']}"
    )
    assert info.status == 200
    for text in (json.dumps(said), json.dumps(_claims(tokens["access_token"])), info.text):
        for hidden in ("@", "Ada", "Beispielfrau", person.username):
            assert hidden not in text


def test_an_application_gets_nothing_with_half_a_proof(running: Running) -> None:
    browser = running.signed_in(running.person())
    app = running.app
    for wrong in ({"code_verifier": "x" * 64}, {"code_verifier": ""}, {"client_secret": "wrong"}):
        assert app.redeem(app.authorize(browser), **wrong).status in {400, 401}
    back = app.authorize(browser)
    assert app.redeem(back).status == 200
    assert app.redeem(back).status == 400
    for wrong in (
        {"code_challenge": "", "code_challenge_method": ""},
        {"redirect_uri": f"{app.callback}/elsewhere"},
        {"redirect_uri": "https://example.test/callback"},
        {"response_type": "token"},
    ):
        assert "code" not in app.authorize(browser, **wrong)


# --- what is kept -------------------------------------------------------------------------


def test_logs_hold_no_contact_details_and_no_codes(running: Running) -> None:
    person = running.person()
    code = running.code_for(person)
    # As a link is opened: without having passed the robot check yet, then with it.
    running.visitor(passed=False).request("GET", f"/lc/{code}")
    visitor = running.visitor()
    visitor.request("GET", f"/lc/{code}")
    visitor.request("GET", f"/login/alternative/code?code={code}")
    assert visitor.use_code(code).status == 200
    written = "".join(running.logs(name) for name in ("pocket-id", "anubis", "db"))
    assert written
    for secret in ("@example.test", code, running.app.secret):
        assert secret not in written


def test_the_database_is_out_of_reach(running: Running) -> None:
    network = f"{running.project}_data"
    inspect = ["podman", "network", "inspect", network, "--format", "{{.Internal}}"]
    done = subprocess.run(inspect, capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "true"
    try_it = ["podman", "exec", f"{running.project}-app-1", "nc", "-z", "-w", "2"]
    assert subprocess.run([*try_it, "pocket-id", "1411"], check=False).returncode == 0
    assert subprocess.run([*try_it, "db", "5432"], check=False).returncode != 0
    ports = running.service.compose("ps", "--format", "{{.Service}} {{.Ports}}")
    line = next(line for line in ports.splitlines() if line.startswith("db"))
    assert "->" not in line
    role = running.sql(
        "SELECT rolsuper, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname = 'pocketid'"
    )
    assert role == "f|f|f"
