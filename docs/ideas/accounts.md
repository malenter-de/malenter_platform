# Idea: one account for the whole platform

> **Status: TO-BE, nothing built.** Kyell set the direction on 2026-12-28; what
> is decided and what is a proposal is marked below. First user: dates entered
> in the calendar ([calendar.md](calendar.md), "Dates from people").

## What it is for

Whoever reads a contribution on `malenter.de` can rely on one thing: a real
person, club or company from the region stands behind it with their name, and
someone has checked that. The platform is meant as a counterweight to social
networks that harm democracy: it is not anonymous, on purpose, and who posts
here answers for it (Kyell). Bots, agents and trolls stay out because a person
decides who gets in, not a puzzle.

**Reading never needs an account.** No page, feed, file or answer of the API
asks for one.

## What is decided

By Kyell, 2026-12-28.

| Question | Answer |
|---|---|
| For what? | One account for every part that takes contributions: the calendar first, later a blog, opinions, participation |
| Who gets one? | Real, confirmed people, clubs and companies only |
| How? | An admin invites, or releases an application with personal contact details, once |
| Who may invite and release? | Admins only, at first Kyell alone. No vouching, no roles in between |
| Which name is shown? | Always the real one. For an organisation its name, and the person who keeps the account only if they want |
| Which region? | A tie to the district of Plön or Ostholstein, which the applicant gives a reason for. Ideally home or seat in the municipality of Malente, or in one next to it with a legitimate interest in Malente |
| Built or ready-made? | Ready-made, tested free software for signing in, accounts and all that belongs to them; nothing of it is invented here |
| Where does it run? | From the start as a service of its own in containers, up to modern security demands and tested intensively |
| Where is the personal data? | In a protected Postgres database, apart from the open data |
| How does one sign in? | With a modern login |

## How it is built (proposal)

```mermaid
flowchart LR
  P[Applicant] -->|application or invitation| L[Login service<br/>konto.malenter.de]
  K[Admin, tailnet only] -->|release, refuse, block| L
  L --- D[(Postgres of its own)]
  L -->|who, which organisation, which permissions| C[Calendar]
  L --> B[Blog]
  L --> T[Participation]
```

- **Signing in:** a passkey (fingerprint, face or device code), or a code by
  mail for whoever has none. No password exists that could be forgotten,
  guessed or stolen.
- **Standard:** OpenID Connect. Every part of the platform asks the login
  service, none keeps accounts of its own, and the service can be replaced.
- **An application** is an account that exists and is locked: name, address,
  phone, mail, the reason for the tie to the region. An admin unlocks it, once.
- **Permissions are groups:** released; own calendars; later what a part needs.
- **An account belongs to a person,** who is released to act for an organisation;
  the organisation's name is what stands in public. **Why:** a shared account has
  nobody behind it, and a new committee needs no new account.
- **The name shown is the name checked:** nobody changes it but an admin.
- **Blocking** ends every session and can take back everything the person
  entered, in every part.
- **The admin's pages answer in the tailnet only,** the sign-in pages in public.
- **A Postgres of its own,** not a schema beside the open data: other backups
  (encrypted), other roles, other deletion periods
  ([ARCHITECTURE.md](../../ARCHITECTURE.md), "What stays out of that database").
- **A name is part of a contribution, not of the open data:** it stands on the page
  and goes when the contribution goes, and is in no download. **Why:** what lies in
  other people's copies nobody can delete.

**Which software?** Looked at on 2026-12-28 in the projects' own documentation,
not tried:

| | Authentik 2026.11 | Pocket ID 3.5 | Rauthy 0.38 | Keycloak 26.8 |
|---|---|---|---|---|
| Passkey, code by mail | yes, both | yes, both | yes, both | to be looked at |
| Invitation | yes | yes | an admin creates the account | to be looked at |
| Application with fields of our own | yes, its forms are put together in the console | no | no | to be looked at |
| Locked until an admin releases | yes ("create users as inactive") | no | no | to be looked at |
| Blocking ends the sessions | yes | not found | not found | to be looked at |
| Data in Postgres | yes | yes | yes | yes |
| Needs | 2 CPU cores, 2 GB of memory | little | about 35 MB of memory | to be looked at |

Not looked at yet: Zitadel, Kanidm, Ory.

**Authentik** is the proposal: it brings the application and the release, which
with the two small ones would be code of ours. Its price is size, and that the
contact details lie in the service that has the public door. So it asks for no
more than the check needs, and keeps no copy of an identity card. Decided after a
trial on the workstation with invented people, Keycloak and whatever else holds
up on paper beside it, that goes through every line of "What is decided".

## Rules for releasing people

The platform is independent, and one person decides who may speak on it. So the
rules stand in public before the first application (proposal):

- The same questions for everyone: a real person with their real name, a tie to the
  region, reachable.
  **What someone thinks is no question and no reason.**
- A refusal names its reason, and can be answered.
- An application that is refused or left alone is deleted after 30 days, a person's
  details with their account.
- How a person was checked is noted in a word: known, called, visited, by letter.

## What the public sees

"Geprüft" beside a contribution, with the person's real name or the
organisation's. Reading stays anonymous.

**To be checked by a lawyer before the first account:** § 19 (2) TDDDG asks a
provider to offer use under a pseudonym where that is technically possible and
reasonable. The case for real names is the purpose itself, and that reading, the
greater part of the use, needs no name.

**Whoever is threatened and must not be found** cannot post under these rules, or
only through an organisation.

## Before it starts

- **A host that is always on,** with a public reverse proxy, and mail that
  arrives.
- **A privacy statement of its own,** deletion periods, and contracts with whoever
  hosts the data and sends the mail.
- **Before opinions and polls, not before the calendar:** what a named person thinks
  about politics is specially protected (Art. 9 GDPR). It needs express consent and
  an assessment beforehand, and a secret vote has to be stored so that nobody, the
  admins included, can see who voted how. This part is checked by a lawyer.

## In what order

| Step | Builds |
|---|---|
| 1. `ac-trial` | Authentik and Keycloak in containers on the workstation, invented people, the list above; the choice |
| 2. `ac-login` | The chosen one with its Postgres on the platform's host: sign-in, application, release, organisations, blocking, deletion, mail, backup |
| 3. `te-submit` | The first use: dates and calendars from released people |
| 4. later | Blog and participation. A ready-made participation platform signs people in through the same login ([ARCHITECTURE.md](../../ARCHITECTURE.md)) |
