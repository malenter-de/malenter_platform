# Research: software for the platform's one account (December 2026)

> **Status:** research note of 2026-12-29 for
> [one account for the platform](../ideas/accounts.md). Releases, licences,
> activity and security advisories were read on that day from each project's
> GitHub repository, features from its documentation at the current release.
> "Not found" means that the documentation names no such feature. What was
> tried stands under "The trial"; everything else is read, not tested.

## The candidates

| | Release | Licence | Commits in 12 months, people with ten or more | Advisories in 12 months | Postgres |
|---|---|---|---|---|---|
| **Authentik** | 2026.11.1 (2026-12-17) | MIT, a part under an enterprise licence | 6323, 21 | 35: 6 critical, 24 high | yes |
| **Keycloak** | 26.8.4 (2026-12-21) | Apache-2.0 | 3772, 50 | 66: 1 critical, 21 high | yes |
| **Zitadel** | 4.23.2 (2026-12-22) | AGPL-3.0 | 1034, 19 | 67: 8 critical, 36 high | yes |
| **Kanidm** | 1.12.4 (2026-12-15) | MPL-2.0 | 386, 3 | 10: 1 critical, 3 high | **no**, SQLite only |
| **Ory Kratos and Hydra** | 26.2.0 (2026-03-20) | Apache-2.0 | 404 and 210, 11 and 8 | 1 high each | yes |
| **Rauthy** | 0.38.5 (2026-12-23) | Apache-2.0 | 619, 9 | 16: 4 high | yes |
| **Pocket ID** | 3.5.0 (2026-12-27) | BSD-2-Clause | 1401, 6 | 19: 1 critical, 6 high | yes |

The number of advisories measures how much is looked at and published as much as
how much is wrong, and the projects count differently (Keycloak's are GitHub's
reviewed list for `keycloak-services`, the others' their own; Kanidm's,
Rauthy's and Pocket ID's are all they ever published). What it does say: each of
them needs its security releases within days.

## What the decisions ask for

| | Passkey | Code by mail as the sign-in | Invitation | Application with own fields | Locked until released |
|---|---|---|---|---|---|
| **Authentik** | yes | yes | yes, once and with an expiry | yes | yes, "create users as inactive" |
| **Keycloak** | yes | **not found**; a mail link for a lost passkey | yes, a link that expires | yes | not ready-made; put together from its flows |
| **Zitadel** | yes | as a second step | yes | not found | not found |
| **Kanidm** | yes | not found | | not found | not found |
| **Ory** | yes | yes | yes | yes | not found; brings no pages, they are built by whoever uses it |
| **Rauthy** | yes | only beside a password | an admin creates the account | address and phone, no reason | not found |
| **Pocket ID** | yes, no passwords at all | yes | yes | not found | not found; an app can be limited to a group |

## Who is out, and why

- **Kanidm:** no Postgres, and its project rules it out for good.
- **Ory:** no free release since March 2026. Its own documentation calls the free
  builds suited to deployments where "CVE patching is not required".
- **Zitadel:** neither the application nor the release, and eight critical
  advisories in a year, several of them account takeovers without a sign-in.
- **Rauthy and Pocket ID:** small, modern and well kept, but one person writes most
  of Pocket ID and about two fifths of Rauthy. Application and release would be code of ours, which was decided
  against. Pocket ID is the way back if the platform ever does without
  applications.

**Shortlist: Authentik and Keycloak.**

## The trial

On 2026-12-29 on the workstation: both in rootless containers without
capabilities, published on loopback only, each with a Postgres 18 of its own, a
mail catcher, invented people and a small stand-in for the calendar as the
OpenID Connect client. A script played the people, a headless Chrome with a
virtual device the passkeys.

| Asked | Authentik 2026.11.1 | Keycloak 26.8.4 |
|---|---|---|
| Application with own fields | yes | yes; it ends on an error page, whose text can be changed |
| Applicant locked until released | yes: the account is inactive, and every door tried was shut | **only where the lock is built in.** With the lock in sign-in and application alone, the way for a lost passkey gave a locked applicant a valid token. Shut once the lock stood there, too |
| Release | the account is switched on and joins a group | a role is given |
| Passkey, in a fresh browser | yes | yes |
| Sign-in without a passkey | code or link by mail; the link worked once | the mail link for a lost passkey; it worked once |
| Invitation | once, expires; the admin sets the name, the invited person cannot change it | the same link was refused the second time and after its expiry; the admin makes the account first |
| Nobody renames themselves | **not as delivered:** a released person became "Bürgermeister". Refused after three settings were switched off | the name is either missing from the application or open to change; safe only with the account pages switched off |
| Nobody grants themselves a permission | refused (403) | not tried |
| Name, organisation and permissions in the token, no contact details | yes | yes, once the standard scopes are taken away |
| Blocking | refresh refused, no new code, no session left, the app is told | refresh refused, no new code; one session stayed listed, whether the app is told was not checked |
| Taking the release away without blocking | no new code, but **the refresh token still worked** | the same |
| Guessing who has an account | the **code** page shows it; the **link** page looked the same for a released, a locked and an unknown address | not compared |
| Floods | 20 applications in a row accepted; six sign-in tries sent six mails; after six wrong codes the right one was refused, too | 20 applications in a row accepted; six requests sent one mail |
| Contact details in logs | **yes:** the event log keeps every mail whole, with its code, and the containers print it | yes, the address in some events |
| Memory at rest, database included, no limit set | about 600 MB | about 1350 MB |

Not tried: deleting a person, backup and restore, the admin pages behind a door
of their own, load, accessibility of the pages. They belong to `ac-login`.

## What follows

**Authentik is the recommendation.** What decides it is the lock: there it is a
state of the account, and one switch shuts every door. In Keycloak it is a rule
that has to stand in every flow, and a flow forgotten is a way in, as the trial
showed. Mail link, invitation and application are ready-made as well.

**What speaks against it:** six critical advisories in a year against Keycloak's
one, and a part of the product under an enterprise licence. Nothing used in the
trial needed that licence; the ready-made "access requests" with reviewers do.

**What it takes in either case, now known:**

- Security releases go in within days, by themselves or with an alarm.
- Sign-in by mail **link**, not code, so that nobody can find out who has an account.
- The settings for changing name, address and user name off, and a test for it.
- The app gets no refresh token, and "take the release away" always means "block".
- The event log is kept short, and mails and codes stay out of the container's log.
- Limits for applications and mails in the reverse proxy: neither product brings
  one for applications.

Sources: the repositories
[goauthentik/authentik](https://github.com/goauthentik/authentik),
[keycloak/keycloak](https://github.com/keycloak/keycloak),
[zitadel/zitadel](https://github.com/zitadel/zitadel),
[kanidm/kanidm](https://github.com/kanidm/kanidm),
[ory/kratos](https://github.com/ory/kratos), [ory/hydra](https://github.com/ory/hydra),
[ory/docs](https://github.com/ory/docs),
[sebadob/rauthy](https://github.com/sebadob/rauthy),
[pocket-id/pocket-id](https://github.com/pocket-id/pocket-id) and
[its website](https://github.com/pocket-id/website), with their security advisories;
[GitHub's advisory database](https://github.com/advisories?query=keycloak-services).
