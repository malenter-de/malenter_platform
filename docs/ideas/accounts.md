# Idea: one account for the whole platform

> **Status: the login service is built and tested, on a workstation only.** Kyell set the
> direction on 2026-12-28 and chose the software on 2026-12-30. No host runs it, and the
> pages that use it are still to come. What is decided and what is a proposal is marked
> below. How it is run: [login-service.md](../development/login-service.md). First user: dates entered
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

By Kyell, 2026-12-28, changed where a later date stands.

| Question | Answer |
|---|---|
| For what? | One account for every part that takes contributions: the calendar first, later a blog, opinions, participation |
| Who gets one? | For now everyone who signs up, as long as robots are kept out automatically (2026-12-29) |
| How? | On an ordinary sign-up page, not by mail (2026-12-29) |
| Who may contribute? | Only whoever has been given the right to, such as dates or a calendar of their own. Rights are set at the account: real, confirmed people, clubs and companies |
| Who gives rights? | Admins only, at first Kyell alone. No vouching, no roles in between |
| Which name is shown? | Always the real one. For an organisation its name, and the person who keeps the account only if they want |
| Which region? | A tie to the district of Plön or Ostholstein, which whoever asks for a right gives a reason for. Ideally home or seat in the municipality of Malente, or in one next to it with a legitimate interest in Malente |
| Built or ready-made? | Ready-made, tested free software for signing in, accounts and all that belongs to them; nothing of it is invented here |
| Where does it run? | From the start as a service of its own in containers, up to modern security demands and tested intensively |
| Where is the personal data? | In a protected Postgres database, apart from the open data |
| How does one sign in? | With a passkey, or a code by mail for whoever has none. No password, with or without TOTP (2026-12-30): it can be guessed, stolen and phished, and resetting it would rest on the mailbox anyway |
| With which software? | Pocket ID, with Anubis in front against robots (2026-12-30) |

## How it is built

```mermaid
flowchart LR
  P[Anyone] -->|sign-up, passkey| W[Check against robots]
  W --> L[Login service<br/>konto.malenter.de]
  P -->|asks for a right| C
  K[Admin, tailnet only] -->|rights, block| L
  L --- D[(Postgres of its own)]
  L -->|who, which organisation, which permissions| C[Calendar]
  L --> B[Blog]
  L --> T[Participation]
```

- **Signing in:** a passkey (fingerprint, face or device code), or a link or code by
  mail for whoever has none. The page that sends it must not show who has an account,
  as Authentik's did in the trial. No password exists that could be forgotten,
  guessed or stolen.
- **Standard:** OpenID Connect. Every part of the platform asks the login
  service, none keeps accounts of its own, and the service can be replaced.
- **Signing up** is open: name, user name, mail address, a passkey. The browser solves a
  small task without a puzzle, the address has to be confirmed, and an account that is
  not confirmed is deleted after 24 hours.
- **A new account may do nothing but exist.** No check proves a human being, so nothing
  a new account does is seen by anybody. That is what keeps robots harmless.
- **Asking for a right** happens on a page of the platform: who one is, for which
  organisation, phone, the reason for the tie to the region. The admin checks it, corrects
  the name if need be, and sets the right at the account.
- **Rights are groups:** enter dates; own calendars; later what a part needs.
- **An account belongs to a person,** who is released to act for an organisation;
  the organisation's name is what stands in public. **Why:** a shared account has
  nobody behind it, and a new committee needs no new account.
- **The name shown is the name checked,** when the first right is given. From sign-up on nobody
  changes it but an admin.
- **Blocking** ends every session and can take back everything the person
  entered, in every part.
- **The admin's pages answer in the tailnet only,** the sign-in pages in public.
- **A Postgres of its own,** not a schema beside the open data: other backups
  (encrypted), other roles, other deletion periods
  ([ARCHITECTURE.md](../../ARCHITECTURE.md), "What stays out of that database").
- **A name is part of a contribution, not of the open data:** it stands on the page
  and goes when the contribution goes, and is in no download. **Why:** what lies in
  other people's copies nobody can delete.

**Which software?** Thirteen were compared and five tried on 2026-12-29 with
invented people; the tables, the trials and what they found are in
[the research note](../research/accounts-2026-12.md). **Kyell chose Pocket ID on
2026-12-30;** Keycloak is what it would be replaced by. Pocket ID is lean, needs
settings only, and did what was asked in the trials; its sign-up page does tell whether an
address has an account. Its price is that one person
writes most of it, few review it, and no independent audit was found. Keycloak is the best
reviewed by far, at seven times the memory or more and with many more settings. The service asks for no more than it needs, and nobody keeps a copy of an identity
card.

## Rules for giving rights

The platform is independent, and one person decides who may speak on it. So the
rules stand in public before the first right is given (proposal):

- The same questions for everyone: a real person with their real name, a tie to the
  region, reachable.
  **What someone thinks is no question and no reason.**
- A refusal names its reason, and can be answered.
- What someone wrote to ask for a right is deleted 30 days after the answer; what the
  login service knows goes with the account.
- How a person was checked is noted in a word: known, called, visited, by letter.

## What the public sees

"Geprüft" beside a contribution, with the person's real name or the
organisation's. Reading stays anonymous.

**Whoever is threatened and must not be found** cannot post under these rules, or
only through an organisation.

## Questions for a lawyer

Collected for Kyell, answered by nobody yet. The first four before the first account of a
stranger, the last before opinions and polls:

1. § 19 (2) TDDDG asks a provider to offer use under a pseudonym where that is technically
   possible and reasonable. May the platform ask for real names? The case for it is the
   purpose itself, and that reading, the greater part of the use, needs no name.
2. What must the privacy statement of the login service say, and does the task a browser
   solves before the sign-up need a mention or consent (§ 25 TDDDG)?
3. Which contracts are needed with whoever hosts the data and sends the mail (Art. 28
   GDPR)?
4. How long may an account stay that nobody uses, how long the audit log with network
   addresses (now 30 days) and the backups (now 30 days)?
5. What does Art. 9 GDPR ask for where people named by name write about politics or vote?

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
| 1. `ac-trial` | Done on 2026-12-29: [five tried](../research/accounts-2026-12.md), Pocket ID chosen |
| 2. `ac-login` | Built on 2026-12-30, [for a workstation](../development/login-service.md); the host is open: open sign-up, the check against robots, sign-in, rights, blocking, deletion, mail, backup |
| 3. `te-submit` | The first use: a page to ask for a right, then dates and calendars from whoever has it |
| 4. later | Blog and participation. A ready-made participation platform signs people in through the same login ([ARCHITECTURE.md](../../ARCHITECTURE.md)) |
