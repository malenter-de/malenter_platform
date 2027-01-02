"""The few calls to Pocket ID's admin interface the platform needs, and nothing it can do itself."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from login_service.settings import Client, Instance

_TIMEOUT_S = 15

# What applications are told about a person, in place of Pocket ID's own list: that one sends
# first and last name and the user name, and builds `name` from the first two.
_TOLD_POLICY = "Chosen name, organisation and rights"


def _told(claim: str, source: str, value: str, scope: str) -> dict[str, Any]:
    return {
        "claimName": claim,
        "sourceType": source,
        "sourceValue": value,
        "scope": [scope],
        "accessToken": False,
        "idToken": True,
        "userInfo": True,
    }


_TOLD_CLAIMS = [
    _told("name", "user_field", "display_name", "profile"),
    _told("organisation", "custom_claim", "organisation", "profile"),
    _told("groups", "user_field", "groups", "groups"),
]


class PocketIdError(RuntimeError):
    """Pocket ID refused a call. Carries the status and the reason, never what was sent."""


@dataclass(frozen=True)
class Admin:
    """Someone who is to administer the service."""

    username: str
    email: str
    first_name: str
    last_name: str


@dataclass(frozen=True)
class Report:
    """What bringing the service to its declared state changed, and what it found beside it."""

    created: tuple[str, ...]
    updated: tuple[str, ...]
    undeclared: tuple[str, ...]


class PocketId:
    """Talks to the admin's door with the key that exists only while settings are applied."""

    def __init__(self, admin_url: str, key: str) -> None:
        """Keeps the address of the admin's door and the key for it."""
        self._base = f"{admin_url}/api/admin"
        self._key = key

    def _call(self, method: str, path: str, body: Any = None) -> Any:
        request = urllib.request.Request(
            self._base + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={"X-API-Key": self._key, "Content-Type": "application/json"},
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=_TIMEOUT_S) as response:
                text = response.read()
        except urllib.error.HTTPError as error:
            try:
                reason = json.loads(error.read()).get("detail", "")
            except ValueError:
                reason = ""
            raise PocketIdError(f"{method} {path}: {error.code} {reason}".rstrip()) from None
        return json.loads(text) if text else None

    def _all(self, path: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        page = 1
        while True:
            query = urllib.parse.urlencode({"pagination[page]": page, "pagination[limit]": 100})
            answer = self._call("GET", f"{path}?{query}")
            items += answer["data"]
            if page >= answer["pagination"]["totalPages"]:
                return items
            page += 1

    def has_admin(self) -> bool:
        """Whether someone exists who can administer the service."""
        return any(user["isAdmin"] and not user["disabled"] for user in self._all("/users"))

    def create_admin(self, admin: Admin) -> None:
        """Creates an account that may administer the service."""
        self._call(
            "POST",
            "/users",
            {
                "username": admin.username,
                "email": admin.email,
                "emailVerified": True,
                "firstName": admin.first_name,
                "lastName": admin.last_name,
                "displayName": f"{admin.first_name} {admin.last_name}",
                "isAdmin": True,
                "disabled": False,
                "userGroupIds": [],
            },
        )

    def apply(
        self,
        instance: Instance,
        has_secret: Callable[[str], bool],
        keep_secret: Callable[[str, str], None],
    ) -> Report:
        """Creates or corrects rights, applications and what these are told about a person.

        Deletes nothing, reports what is extra.

        Args:
            instance: what is declared.
            has_secret: whether an application's secret is still there; if not, it gets a new one.
            keep_secret: takes an application's name and its new secret; the only place the
                secret goes.
        """
        created: list[str] = []
        updated: list[str] = []
        groups = {group["name"]: group for group in self._all("/user-groups")}
        for right in instance.rights:
            wanted = {"name": right.name, "friendlyName": right.label}
            known = groups.pop(right.name, None)
            if known is None:
                self._call("POST", "/user-groups", wanted)
                created.append(f"right {right.name}")
            elif known["friendlyName"] != right.label:
                self._call("PUT", f"/user-groups/{known['id']}", wanted)
                updated.append(f"right {right.name}")

        # Before the applications, so that none is ever told more.
        told = {"name": _TOLD_POLICY, "isDefault": True, "claimMappings": _TOLD_CLAIMS}
        policies = {policy["name"]: policy for policy in self._all("/claim-mapping-policies")}
        if (policy := policies.get(_TOLD_POLICY)) is None:
            self._call("POST", "/claim-mapping-policies", told)
            created.append("what applications are told")
        elif not _matches(self._call("GET", f"/claim-mapping-policies/{policy['id']}"), told):
            self._call("PUT", f"/claim-mapping-policies/{policy['id']}", told)
            updated.append("what applications are told")

        # An application is known by its label: Pocket ID has no other name for it.
        clients = {client["name"]: client for client in self._all("/clients")}
        for client in instance.clients:
            wanted = _client_body(client)
            known = clients.pop(client.label, None)
            if known is None:
                answer = self._call("POST", "/clients", wanted)
                keep_secret(client.name, f"{answer['id']}\n{self._secret(answer)}\n")
                created.append(f"client {client.name}")
                continue
            if not _matches(self._call("GET", f"/clients/{known['id']}"), wanted):
                self._call("PATCH", f"/clients/{known['id']}", wanted)
                updated.append(f"client {client.name}")
            if not has_secret(client.name):
                keep_secret(client.name, f"{known['id']}\n{self._secret(known)}\n")
                updated.append(f"secret of client {client.name}")
        undeclared = [f"right {name}" for name in groups] + [f"client {name}" for name in clients]
        return Report(tuple(created), tuple(updated), tuple(undeclared))

    def _secret(self, client: Mapping[str, Any]) -> str:
        if made := (client.get("createdSecret") or {}).get("secret"):
            return made
        return self._call("POST", f"/clients/{client['id']}/secrets", {})["secret"]


def _client_body(client: Client) -> dict[str, Any]:
    """What every application gets: a secret, PKCE, one callback, short access tokens."""
    return {
        "name": client.label,
        "callbackURLs": [client.callback],
        "logoutCallbackURLs": [],
        "backchannelLogoutURL": client.backchannel_logout,
        "isPublic": False,
        "pkceEnabled": True,
        "deviceCodeEnabled": False,
        # The platform's own applications; who signs in to one has chosen to.
        "skipConsent": True,
        # Everyone may sign in; what a person may do there is their rights.
        "isGroupRestricted": False,
        "accessTokenDurationMinutes": 5,
        # Pocket ID always sends a refresh token along; no application keeps it.
        "refreshTokenDurationMinutes": 5,
    }


def _matches(known: Mapping[str, Any], wanted: Mapping[str, Any]) -> bool:
    return all(known.get(key) == value for key, value in wanted.items())
