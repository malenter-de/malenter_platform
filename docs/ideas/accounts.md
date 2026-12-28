# Idea: one account for the whole platform

> **Status: TO-BE, nothing built.** Kyell set the direction on 2026-12-28; what
> is decided and what is a proposal is marked below. First user: dates entered
> in the calendar ([calendar.md](calendar.md), "Dates from people").

## What it is for

Whoever reads a contribution on `malenter.de` can rely on one thing: a real
person, club or company from the region stands behind it, and someone has
checked that. Bots, agents and trolls stay out because a person decides who
gets in, not a puzzle.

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
| Which region? | As a rule a tie to the districts of Plön or Ostholstein, which the applicant gives a reason for: a registered address, or the seat of the club or company, is enough as a rule |
| Where is the personal data? | In a protected Postgres database, apart from the open data |
| How does one sign in? | With a modern login |

## How it is built (proposal)

```mermaid
flowchart LR
  P[Applicant] -->|application| A[Application form]
  A --> D[(People: protected Postgres)]
  K[Admin console, tailnet only] --- D
  K -->|released: invitation| L[Login service<br/>konto.malenter.de]
  L --- E[(Login: same Postgres, own database and role)]
  L -->|who, which permissions| C[Calendar]
  L --> B[Blog]
  L --> T[Participation]
```

**Two parts, because one of them has a public door:**

| Part | Knows | Reached from |
|---|---|---|
| **Login service**, ready-made | mail address, shown name, passkeys, groups | the internet, or nobody could sign in |
| **People**, our own and small | real name, address, phone, reason for the tie to the region, how it was checked, who decided and when | the tailnet only |

Whoever breaks into the public part finds no address, no phone number and no
reason. The application form can add an application and read none.

- **Signing in:** a passkey (fingerprint, face or device code), or a code by
  mail for whoever has none. No password exists that could be forgotten,
  guessed or stolen.
- **Standard:** OpenID Connect. Every part of the platform asks the login
  service, none keeps accounts of its own.
- **Permissions are groups:** released; own calendars; later what a part needs.
- **An account belongs to a person.** Clubs and companies are entries of their
  own, checked once; a person is released to act for them, and the club's name
  is what stands in public. **Why:** a shared account has nobody behind it, and
  a new committee needs no new account.
- **Blocking** ends every session and can take back everything the person
  entered, in every part.
- **A Postgres of its own,** not a schema beside the open data: other backups
  (encrypted), other roles, other deletion periods
  ([ARCHITECTURE.md](../../ARCHITECTURE.md), "What stays out of that database").

**Which login service?** Looked at on 2026-12-28, from the projects' own
documentation, not tried:

| | Pocket ID 3.5 | Rauthy 0.38 | Keycloak, Zitadel, Authentik |
|---|---|---|---|
| Passkey, code by mail | yes, both | yes, both | not looked at |
| Joining only by invitation | yes: a link with a use limit and an expiry date | an admin creates each account, or registration is open | not looked at |
| All data in Postgres | yes | yes | not looked at |
| Size | one container | one container, about 35 MB of memory by its own account | made for organisations with many systems |

**Pocket ID** is the proposal: an invitation is exactly its signup link, and it
does little else. Because every part speaks OpenID Connect, it can be replaced;
passkeys would then have to be registered again.

## Rules for releasing people

The platform is independent, and one person decides who may speak on it. So the
rules stand in public before the first application (proposal):

- The same questions for everyone: a real person, a tie to the region, reachable.
  **What someone thinks is no question and no reason.**
- A refusal names its reason, and can be answered.
- An application that is refused or left alone is deleted after 30 days, a person's
  details with their account.
- How a person was checked is noted in a word: known, called, visited, by letter.
  No copy of an identity card is taken.

## What the public sees

"Geprüft" beside a contribution, and the club, the company or the name the
person shows. **Open:** must a private person show their real name, or may they
choose one while the admins know who it is? The law asks for the second wherever
it can reasonably be offered (§ 19 (2) TDDDG).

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
| 1. `ac-login` | The login service and its Postgres on the platform's host, mail, backup, signing in to one test page |
| 2. `ac-people` | Application, console, release and refusal, clubs and companies, blocking, deletion |
| 3. `te-submit` | The first use: dates and calendars from released people |
| 4. later | Blog and participation. A ready-made participation platform signs people in through the same login ([ARCHITECTURE.md](../../ARCHITECTURE.md)) |
