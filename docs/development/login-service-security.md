# The login service: threats, protection, open points

> **Status:** 2026-12-30, for Pocket ID 3.5.0 and Anubis 1.29.1 as configured in
> [`deploy/login/`](../../deploy/login/compose.yml) · **This is our own assessment**,
> from documentation, source code and [tests](../../packages/login_service/tests/system/test_login.py).
> No independent audit of Pocket ID was found, and none was made of this set-up. A second
> AI model run read code and claims against the products' sources on 2026-12-30; its 15
> findings are worked in.

## What is to be protected

1. **That an account means something:** a person checked that whoever holds it is real.
2. **Names and mail addresses** of everyone with an account.
3. **The keys:** Pocket ID's encryption key, client secrets, the mailbox, the backup key.

## Who might attack, and what stops them

"Test" means that `just login-service-test` tries it against the running service.

| Threat | What stops it | Proof |
|---|---|---|
| Robots make accounts by the thousand | Nobody makes an account alone: the sign-up is switched off and an admin makes each one. A browser must solve a task before anything that sends a mail, and mails are limited per address | Test |
| A robot, or a person posing as another, applies | The admin who reads the application. The form is not built and needs limits of its own | `te-submit` |
| A person let in takes a misleading name | **Nothing stops it beforehand:** names are free. The id stays the same, and an admin can block | [Contract](../../spec/login/README.md), `name` |
| An application learns or shows the real name | It is told the chosen name, the organisation and the rights, nothing else; `just login-service up` sets that list again each time | Test |
| A person is moved to another mail address | The new one counts only once it is confirmed from there | Test |
| Someone claims another address to get round the limits | Pocket ID believes Anubis only, Anubis only the header the reverse proxy replaces. A solved task counts for one address | Test; the proxy itself on a host |
| Someone gives themselves a right, an organisation or admin | These are set by admins only; extra fields in a request are ignored | Test |
| Password guessing, stolen passwords, phishing | There are no passwords; a passkey works at the true address only. Confirming a sign-in for another device is switched off, as it could be asked for by a stranger | By design; test |
| Guessed or reused codes | Once, 15 minutes, five tries at once; a mailed code only in the browser that asked | Test |
| A mailbox is broken into | Whoever reads it can sign in by code. Admins cannot use mailed codes | Open point 1 |
| Finding out who has an account | Asking for a code answers the same for every address. Someone signed in who changes their own address or user name is told when it is taken; Pocket ID limits the tries | Test; open point 2 |
| The admin's interface from the internet | A door of its own; the public door denies it in every spelling tried; still needs an admin's sign-in | Test |
| Whoever comes first makes themselves admin | The public door stays shut until there is an admin, and never leads to that page | Test |
| A stolen admin key | It exists for seconds, with the public door shut; one left by a killed run is emptied by the next command. Keys for programs cannot be made at the public door; an admin could at their own | Test |
| A blocked person carries on | Sessions, codes and refresh tokens end at once, applications are told | Test |
| An application is imitated or a code intercepted | One exact callback, client secret, PKCE demanded, code valid once | Test |
| An application leaks contact details | It never gets any: none in tokens or user info | Test |
| Contact details in logs | None in the containers' logs in normal use, and no sign-in codes. **When a mail cannot be sent, Pocket ID logs the address.** Network addresses are there: 5 MB a container; in Pocket ID's audit log 30 days | Test, but for failed mails |
| Break-in through the open data or another service | A Postgres of its own in a network without a way in or out; its role is no superuser | Test |
| Break-in into a container | Read-only, no capabilities, no root, limited memory and processes | Setting |
| A lost disk, a deleted database | Encrypted backups; restore brings accounts and passkeys back, and the old database if the backup does not work. It brings back blocked people, too, so the public door stays shut | Test |
| A stolen backup | Encrypted for a key that is not on the host | Test |
| A manipulated image | Pinned by digest | Test |
| **The makers:** one person writes most of Pocket ID | Pinned versions, tests before every update, OpenID Connect so that it can be replaced; Keycloak is the runner-up | Accepted by Kyell on 2026-12-30 |

## Open points

1. **A mailed code is a single, weaker proof** (ASVS 6.3.3 asks for two factors or a
   passkey). Kyell keeps it for people without a passkey (2026-12-30), rather than adding
   passwords. `EMAIL_LOGIN_CODES` switches it off.
2. **Changing one's own address says "already in use"** for a known one. Not adjustable in
   Pocket ID; only people let in can try, and a limit slows them down.
3. **The link for a new account lives for days,** and whoever reads that mailbox first
   gets the account. An admin sees in the audit log that it was used and can block.
4. **A confirmed account nobody uses stays for ever.** A period and its clean-up are to be
   decided.
5. **Pocket ID may open connections to the internet,** which it needs for mail. A
   host's firewall can narrow that to the mail server.
6. **The connection to the database is not encrypted.** Both containers are on one host, in
   a network of their own.
7. **Nobody is alerted,** and logs stay on the host.
8. **The tests do not run in CI:** they need the four images and Podman. Until they do,
   `just login-service-test` is run by hand before every change to the service.

## Against the OWASP ASVS

[Version 5.0.0](https://github.com/OWASP/ASVS/tree/v5.0.0), level 2, the chapters that
concern a login service. "Product" is what Pocket ID documents or its source shows and we
did not test.

| Section | State | Based on |
|---|---|---|
| V6.1 documentation, V6.4 factor lifecycle | Met | This page; [login-service.md](login-service.md): lost passkey, first admin |
| V6.2 passwords | Does not apply | There are none |
| V6.3 general authentication | Met but for open point 1 | Tests on limits, default accounts, set-up |
| V6.5, V6.6 codes | Met | Tests: once, expiry, bound to the browser, limited |
| V6.7, V6.8 certificates, other identity providers | Does not apply | Neither is used |
| V7.1, V7.3 session length | Met: 24 hours at most, 20 minutes unused unless the person chose to stay signed in | Setting, product |
| V7.2, V7.4 sessions and their end | Met | Test on blocking; product |
| V7.5 list and end one's own sessions, sign in again for sensitive steps | Met | Product |
| V7.6 sessions of applications | Contract | [Contract](../../spec/login/README.md), rules 2 to 4 |
| V8 authorization | Met | Tests on rights, names, the admin's interface |
| V10.4, V10.6 the server's side of OAuth and OpenID Connect | Met | Tests: callback, PKCE, code once, short tokens, client secret; the rest product |
| V10.7 consent | Deliberately not asked: the platform's own applications only | Setting |
| V10.1 to V10.3, V10.5 the application's side | Contract; to be tested with the first application | `te-submit` |
| V12 TLS, V3.4 headers at the edge | **Open** | The host's reverse proxy |
| V13.2 between the parts | Met but for open points 5 and 6 | Tests, settings |
| V13.3 secrets | Met on a workstation; **open** on a host | Files only the service's user reads |
| V13.4 nothing exposed by accident | Met | Tests on the doors; Anubis's figures on its own loopback |
| V14 data protection | Met but for open point 4 | Tests on tokens, logs, deletion |
| V16.1 to V16.3 logging | Met | Pocket ID's audit log: who, what, when, from where, 30 days |
| V16.4 logs kept apart | **Open point 7** | |

Not looked at in detail: V1 to V5, V9, V11, V15 and V17, which are about the code of the
products.
