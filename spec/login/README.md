# Signing in: what an application may rely on

> **Status:** contract, checked by `packages/login_service/tests/system` · **Scope:** every
> application of the platform that takes contributions · first user: `te-submit`

The platform has one login service. An application asks it who someone is and what they
may do, by [OpenID Connect](https://openid.net/specs/openid-connect-core-1_0.html), and
keeps no accounts, passwords or passkeys of its own. The contract names no product, so
that the service behind it can be replaced.

## How an application is known

It is declared in the instance's `login.toml`, and `just login-service up` creates it:

| Key | Holds |
|---|---|
| `name` | Lower-case letters, digits, hyphens; the file with its id and secret is `client_<name>` in the secrets folder |
| `label` | What people read when they sign in |
| `callback` | The one address people come back to: https, no pattern |
| `backchannel_logout` | Where the service reports an ended sign-in; the address inside the platform's network |

## Signing in

The authorization code flow, run by the application's server and never by the browser:

- Addresses come from `<issuer>/.well-known/openid-configuration`.
- PKCE with `S256`, a fresh `state` and a fresh `nonce` each time; a request without PKCE
  is refused.
- Scope `openid profile groups`, and nothing more. **Never `email`:** an application has
  no use for the address, and what it does not have it cannot lose.
- The client secret goes to the token endpoint only.
- The application checks signature, `iss`, `aud`, `exp` and `nonce` of the ID token with a
  maintained library, never with code of its own.

## What the ID token says

| Claim | Holds |
|---|---|
| `sub` | The person's id. Stays the same for the life of the account; the only thing an application stores to recognise someone |
| `name` | The name an admin has checked once a right was given; before that, whatever was typed at the sign-up |
| `organisation` | The organisation the person acts for; missing where there is none. Set by an admin only |
| `groups` | The rights, by `name` from `login.toml`. Empty or missing means none |

No phone number or street is in any token or answer, and no mail address, with one
exception: `preferred_username` is what the person typed as a user name, and some type their
address. An application neither uses, stores nor logs it.

## What an application must do

1. **Without the right it needs, a person can do nothing that anyone else sees.** An
   account alone proves nothing: everyone can make one, and a patient robot too. Show
   neither a name nor a text of someone without a right.
2. **Ask for the rights again before saving something or showing something not public,**
   when they are older than 15 minutes: the same request with `prompt=none` answers without
   a page. If it fails, or answers with another `sub` than the session's, the session ends
   and the person signs in again. **Why:** taking a right away ends no session, and
   somebody else may use the same browser by now.
3. **End the session when the service says so.** It sends a `logout_token` to
   `backchannel_logout` ([the standard](https://openid.net/specs/openid-connect-backchannel-1_0.html))
   when an account is blocked, deleted or signed out. Check signature, `iss`, `aud` and
   `exp`, and that it is a logout token: type `logout+jwt`, the logout event in `events`,
   no `nonce`. Then end every session of its `sub`.
4. **Keep a session of its own for 12 hours at most.** The message of rule 3 can get lost.
5. **Discard the refresh token** and the access token once the ID token is read.
6. **Take a blocked person's contributions back** where the part of the platform says so.
7. **Protect its own session:** `state`, `nonce` and the PKCE verifier belong to the browser
   that started the sign-in; a new session id after it; cookies with `Secure`, `HttpOnly`
   and `SameSite=Lax`; every form that changes something refuses requests from other sites.
8. **Hold no name in the open data** (ARCHITECTURE.md, "What stays out of that database").
