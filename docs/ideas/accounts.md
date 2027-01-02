# Idea: one account for the whole platform

> **Status: the login service is built and tested, on a workstation only.** Kyell set the
> direction on 2026-12-28 and chose the software on 2026-12-30. No host runs it, and the
> pages that use it are still to come. What is decided and what is a proposal is marked
> below. On 2027-01-02 he changed who gets an account and which name is shown.
> How it is run: [login-service.md](../development/login-service.md). First user: dates entered
> in the calendar ([calendar.md](calendar.md), "Dates from people").

## What it is for

Whoever reads a contribution on `malenter.de` can rely on one thing: a real
person, club or company from the region stands behind it, and
someone has checked that. The platform is meant as a counterweight to social
networks that harm democracy: who posts here is known to be real and answers for
it (Kyell). The name shown may be one the person chose. Bots, agents and trolls
stay out because a person decides who gets in, not a puzzle.

**Reading never needs an account.** No page, feed, file or answer of the API
asks for one.

## What is decided

By Kyell, 2026-12-28, changed where a later date stands.

| Question | Answer |
|---|---|
| For what? | One account for every part that takes contributions: the calendar first, later a blog, opinions, participation |
| Who gets one? | Only whoever an admin believes to be a real person, let in one by one (2027-01-02; before that everyone who signed up) |
| How? | By an application on a form online, or by an admin's invitation to someone they know. Nobody makes an account alone (2027-01-02) |
| Who may contribute? | Only whoever has been given the right to, such as dates or a calendar of their own. Rights are set at the account: real, confirmed people, clubs and companies |
| Who gives rights? | Admins only, at first Kyell alone. No vouching, no roles in between |
| Which name is shown? | The one the person chooses, and they may change it. **No duty to use the real name** (2027-01-02; before that always the real one). For an organisation its name, which an admin sets, and the person who keeps the account only if they want |
| Which region? | A tie to the district of Plön or Ostholstein, which whoever asks for a right gives a reason for. Ideally home or seat in the municipality of Malente, or in one next to it with a legitimate interest in Malente |
| Built or ready-made? | Ready-made, tested free software for signing in, accounts and all that belongs to them; nothing of it is invented here |
| Where does it run? | From the start as a service of its own in containers, up to modern security demands and tested intensively |
| Where is the personal data? | In a protected Postgres database, apart from the open data |
| How does one sign in? | With a passkey, or a code by mail for whoever has none. No password, with or without TOTP (2026-12-30): it can be guessed, stolen and phished, and resetting it would rest on the mailbox anyway |
| With which software? | Pocket ID, with Anubis in front against robots (2026-12-30) |

## How it is built

```mermaid
flowchart LR
  P[Anyone] -->|application| F[Form of the platform]
  F --> K[Admin, tailnet only]
  K -->|account, rights, block| L[Login service<br/>konto.malenter.de]
  L -->|link by mail, once| A[Person let in]
  A -->|passkey| L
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
- **Applying** happens on a page of the platform, without an account: who one is, mail
  address, phone, for which organisation, the reason for the tie to the region, what one
  wants to contribute. The browser solves a small task without a puzzle. Nothing of it
  appears anywhere, and no account exists yet.
- **Letting someone in:** the admin checks whether the person is real, makes the account
  in the login service and has it send a link that works once. The person opens it and
  makes a passkey. The link proves the mail address.
- **An invitation is the same without the form:** the admin makes the account for
  someone they know.
- **The account alone shows nothing in public.** What a person may contribute is a right,
  which the admin can set in the same step.
- **Rights are groups:** enter dates; own calendars; later what a part needs.
- **An account belongs to a person,** who is released to act for an organisation;
  the organisation's name is what stands in public. **Why:** a shared account has
  nobody behind it, and a new committee needs no new account.
- **The name shown is the person's own choice,** and is not checked. What is checked is
  that a real person stands behind the account; the account's id stays the same whatever
  the name. **Posing as someone else,** or as an office one does not hold, is a reason to
  block. An organisation's name is set by an admin only.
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
settings only, and did what was asked in the trials. Its price is that one person
writes most of it, few review it, and no independent audit was found. Keycloak is the best
reviewed by far, at seven times the memory or more and with many more settings. The service asks for no more than it needs, and nobody keeps a copy of an identity
card.

## Rules for letting people in

The platform is independent, and one person decides who may speak on it. So the
rules stand in public before the first person is let in (proposal):

- The same questions for everyone: a real person, a tie to the region, reachable. Who
  applies says who they are; that name is for the check and is not shown.
  **What someone thinks is no question and no reason.**
- A refusal names its reason, and can be answered.
- What someone wrote in an application is deleted 30 days after the answer; what the
  login service knows goes with the account.
- How a person was checked is noted in a word: known, called, visited, by letter.
- **Open:** whether the checked real name is kept for the admin alone after those 30
  days. Without it nobody can say later who stands behind a chosen name, only that
  somebody was checked; with it, one more list of names has to be protected.

## What the public sees

"Echte Person, geprüft" beside a contribution, with the name the person chose, or
the organisation's name. The mark must not read as if the name itself had been
checked. Reading stays anonymous.

**Whoever is threatened and must not be found** can post under a chosen name. An
admin still learns who they are when they apply.

## Questions for a lawyer

Collected for Kyell, answered by nobody yet. The first four before the first account of a
stranger, the last before opinions and polls:

1. § 19 (2) TDDDG asks a provider to offer use under a pseudonym where that is technically
   possible and reasonable. The platform shows chosen names since 2027-01-02. May it ask
   for the real one in the application, and for how long may it keep it?
2. What must the privacy statement of the login service say, and does the task a browser
   solves before the application and the sign-in need a mention or consent (§ 25 TDDDG)?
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
| 2. `ac-login` | Built on 2026-12-30, [for a workstation](../development/login-service.md); the host is open: accounts made by an admin (2027-01-02, before that open sign-up), the check against robots, sign-in, rights, blocking, deletion, mail, backup |
| 3. `te-submit` | The first use: the form to apply for an account, then dates and calendars from whoever was let in with that right |
| 4. later | Blog and participation. A ready-made participation platform signs people in through the same login ([ARCHITECTURE.md](../../ARCHITECTURE.md)) |
