# Research: software for the platform's one account (December 2026)

> **Status:** research note of 2026-12-29 for
> [one account for the platform](../ideas/accounts.md). Releases, licences,
> activity and security advisories were read on that day from each project's
> GitHub repository, features from its documentation at the current release.
> "Not found" means that the documentation names no such feature. What was
> tried stands under "The trial" and "Logto, tried"; everything else is read, not
> tested. "Second look", "Third look" and "Fourth look" were added on the same day, as
> Kyell named more of what matters to him. **The result is Pocket ID, with
> Keycloak as the runner-up; Kyell chose it on 2026-12-30:** the third look says why, the fourth how anyone can sign
> up. The sections before them show how it came about.
>
> **Two requirements fell away on 2027-01-02:** people may rename themselves, and nobody
> signs up alone any more ([the idea](../ideas/accounts.md)). Renaming no longer speaks
> against Rauthy and Logto. Pocket ID stays: it is built, and it tells the applications
> when somebody is blocked.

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
| **Rauthy** | yes | a mail link | an admin creates the account | address and phone, no reason | not found |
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
  applications. The third look takes that way.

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

**Authentik was the recommendation at this point.** What decided it is the lock: there it is a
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

## Second look: the most modern, and the best fit for the stack

**The recommendation stayed Authentik, with Keycloak as the runner-up.** Logto was
the one new candidate that could have displaced them. It was tried and fell on
one point: people could rename themselves.

### The new candidates

| | Release | Licence | Written in | Commits in 12 months, people with ten or more | Advisories in 12 months | What it is |
|---|---|---|---|---|---|---|
| **Better Auth** | 1.7.32 (2026-12-23) | MIT | TypeScript | 3037, 21 | 39: 4 critical, 19 high | a library with plugins, not a service |
| **Logto** | 1.47.0 (2026-12-07) | MPL-2.0 | TypeScript | 1895, 17 | 36: 1 critical, 22 high | a service with Postgres |
| **SuperTokens** | 12.6.0 (2026-12-18) | open core, paid parts | Java, with SDKs | 885, 4 | 27: 1 critical, 15 high | a core beside the app's own backend |
| **VoidAuth** | 1.19.8 (2026-12-29) | AGPL-3.0 | TypeScript | 492, 4 | 20: 1 critical, 9 high | a service with Postgres, since April 2025 |
| **FerrisKey** | 0.13.0 (2026-12-29) | Apache-2.0 | Rust, TypeScript | 895, 5 | 16: 1 critical, 9 high | a service with Postgres, since March 2025 |
| **Hanko** | 3.2.2 (2026-12-11) | AGPL-3.0 | Go | 565, 4 | 10: 1 critical, 3 high | a passkey service; not shown to be an OpenID provider |

Authentik itself is 55 % Python and 35 % TypeScript, with a little Rust, on
Postgres. Rauthy is 75 % Rust with a Svelte interface, Keycloak 92 % Java.

### What is ready-made, and what would be code of ours

"Settings" is configuration kept in the repository. The last column is a judgement
from the documentation, for Logto, Rauthy and VoidAuth also from the source, not a
measurement.

| | Application with own fields | Locked until released | Invitation | No renaming | Blocking ends sessions | Code of ours |
|---|---|---|---|---|---|---|
| **Authentik** | settings | ready-made | ready-made | settings | ready-made, the app is told | none; settings and their tests |
| **Keycloak** | settings | settings, in every flow | ready-made | settings, with the account pages off | ready-made | none; more settings, more tests |
| **Logto** | settings | settings, one rule per app | the token is ready-made; sending it and the page it opens are ours | **not possible with the settings found** | ready-made, but the app is not told | an invitation page and mail, a way to tell the app, and a fix for the name |
| **VoidAuth** | name, address and password only | ready-made | ready-made | not found; the profile page changes the name | sessions end | the application form and its storage, a change to the profile page |
| **Rauthy** | address and phone, no reason | not found | an admin creates the account | not found; only the change of address can be denied | sessions end; whether the app is told is open | the application, the release, a change to the account page |
| **Better Auth** | ours | ours, on its hooks | for organisations only | ours, a hook | ready-made | the whole service around it: every page, application, release, admin interface, rate limits, operation |
| **SuperTokens** | ours, on its overrides | ours | ours | ours | ready-made | as Better Auth, and second factors and tenants cost money |

Organisations need no feature of their own in any of them: the organisation is a
field of the account and a claim in the token.

**Where "nothing self-invented" ends is for Kyell to rule.** The proposal:

- *Inside:* settings, flows and templates of a finished service, and official
  plugins used as documented.
- *On the line:* a small page of ours that only calls the service's documented
  interface, such as Logto's invitation.
- *Outside:* code of ours that decides who gets in. With Better Auth the
  cryptography and the protocol are the library's, but the lock, the release and
  the admin's rights would be ours, and they are what must not fail here.

### State of the art

| | Authentik | Keycloak | Logto | Rauthy | Better Auth | VoidAuth |
|---|---|---|---|---|---|---|
| Passkey as the first factor, offered without a name | yes, tried | yes, tried | yes, read | yes, the variant without a name as an opt-in | yes | yes |
| Lost passkey | mail link, tried | mail link, tried | mail code, tried | mail link | mail link or code | reset link |
| Code flow with PKCE | yes | yes | yes | yes | yes, required | yes |
| DPoP | ID tokens only | yes | switched off in its source | yes | yes | not found |
| Refresh token rotation | an option | an option | yes | yes | yes | not found |
| Back-channel logout | yes, on blocking too | yes | when the person signs out; **not on blocking** | yes | yes | yes |
| On OpenID's certified list | 2026.8.0 (July 2026) | 18.0.0 (May 2022) | no | no | no | no; the library it uses is |
| Step-up for the admin | not found | yes | yes | not found; a second factor can be forced | not found | not found |
| Independent test | Cobalt 2024, Include Security 2025 | Cure53 2019, a fuzzing audit 2024, bug bounty since 2026 | none of the product found; SOC 2 for the company | Radically Open Security | not found | not found; no automated tests found either |

**What matters here:** passkeys with a safe way back, PKCE, blocking that reaches
the app at once, security releases within days, an outside test, and an admin
interface that is not on the public door.

**What does not, for now:** DPoP and refresh token rotation, because the app runs
on a server and gets no refresh token. Certification is a self-test with the
foundation's suite: good for working together, no statement about security. Step-up
is missing in Authentik; its admin pages need a door of their own in any case, and
a passkey on it.

### Logto, tried

Under the same conditions as the first two, 2026-12-29, image
`svhd/logto` 1.47.0. Its rule per app is the best lock of the three: it is asked
at the sign-in **and** at every refresh.

| Asked | Logto 1.47.0 |
|---|---|
| Application with own fields | yes; refused without them |
| Applicant locked until released | yes, by mail code and by a forced consent |
| Taking the release away | no new code, and the refresh token is refused; Authentik and Keycloak both failed here |
| Blocking | sign-in, old session and refresh refused, no session left; **the app was not told**, though it is told when a person signs out |
| Invitation with sign-up closed | makes the account; once, expires, only for its address |
| Nobody renames themselves | **no.** The account interface refused it (400), but a released person could still change name and organisation another way, and the new name stood in the token. No setting was found that stops it |
| No contact details in the token | yes |
| Guessing who has an account | known and unknown addresses looked alike; an unknown one gets a mail, too |
| Floods | 20 applications in a row accepted, six tries sent six mails |
| Contact details in logs | yes, addresses in the container's log, addresses and codes in the audit log |
| Memory at rest, database included | about 460 MB |

Passkeys, deletion and backup were not tried with Logto. The admin console has a
port of its own, which the other two do not. VoidAuth was not tried: no own fields in
the application, no automated tests found in its repository, one main author.

The renaming breaks the decision that everyone appears under their real name, and
closing it would mean changing Logto. **If Logto closes it, it is worth a new
look.**

### Does the language of the service matter?

No. It runs in its own container with its own Postgres, and every part of the
platform speaks OpenID Connect to it. The language would matter only if we changed
the service ourselves, which we do not want to. What sits in our stack is the
client:

| | Use | Why |
|---|---|---|
| SvelteKit, Astro | [`openid-client`](https://github.com/panva/openid-client) 6.9.1 | MIT, on OpenID's certified list, on top of `oauth4webapi` by the same author; the same in both frameworks, on the server |
| Python | [`Authlib`](https://github.com/authlib/authlib) 1.10.0 | BSD-3-Clause, certified in December 2026; but 32 advisories in 12 months, 2 critical, so its updates are as urgent as the service's |
| Rust | [`openidconnect`](https://github.com/ramosbugs/openidconnect-rs) 4.1.1 | MIT, one main author, not on the list; nothing in this repository needs it today |

### What each of the two gives up

- **Authentik:** the leanest and newest code. It is large, had six critical
  advisories in a year, and has no step-up for the admin.
- **Keycloak:** the simple lock. It has step-up, DPoP and the most people behind
  it, but the lock has to stand in every flow, it needs twice the memory, and it
  is Java.

## Third look: lean, and reviewed by many

Kyell named two more wishes on 2026-12-29: code that matters for security should be
reviewed as well as possible and approved by many, and the whole thing should be
lean and simple. They point to different products. **Pocket ID is the
recommendation, Keycloak the runner-up. If "reviewed by many" is a condition and
not a wish, it is Keycloak.**

### The design that changes the question

*Replaced the same day, see "Fourth look": Kyell does not want applications by mail.*

Nobody applies inside the login service. A person writes a mail, Kyell checks, and
makes the account on the product's own admin page. Every account that exists is a
released one.

| Question | Answer |
|---|---|
| Free of own code? | Yes for signing in, accounts, invitation, blocking. A contact form would be ours, a mail address is not. Reading name and groups from the token is ordinary work of the calendar with every product |
| What falls away? | The locked applicant, public sign-up, the lock that has to stand in every flow, floods of applications. That was the reason to put Pocket ID and Rauthy out, and Keycloak's weak point |
| Where do the contact details lie? | In the mailbox, not in the service with the public door. That one holds name, mail address, organisation, groups |
| How are they deleted? | By hand: a folder of its own, emptied after 30 days. No product does it, and mails also lie in the mailbox's backups |
| Organisations? | A field of the account that only the admin can set, and a claim in the token |
| The right to own calendars? | A second group |
| When does it stop being practical? | An estimate, not a measurement: with some ten minutes of a person's time per application, a handful a week is fine and more than about twenty a month is a burden. An application form can be added then, in front of the same login |

### Tried with this design

Same conditions as before. Pocket ID and Rauthy ran in containers of their own;
Keycloak was tried again only where the design changes something.

| Asked | Pocket ID 3.5.0 | Rauthy 0.38.5 | Keycloak 26.8.4 |
|---|---|---|---|
| Sign-up closed | yes | yes | yes |
| The admin makes the account, the person sets a passkey | yes, by a code or link that worked once; its expiry was not waited for | yes, by a mail link that worked once | yes, by a mail link; once and expiring in the first trial |
| Passkey in a fresh browser | yes | yes | yes |
| Without the group no code | yes | yes | not needed here, every account is released |
| Group taken away | no code, refresh refused | no code, refresh refused | no new code, but the refresh token still worked |
| **Nobody renames themselves** | **yes**, one setting | **no:** a person became "Bürgermeister", and no setting was found against it; the organisation is safe | **yes**, once name and organisation are editable by the admin only; without that the same attempt succeeded |
| Nobody grants themselves a group or reaches the admin's interface | refused | refused | not tried |
| No contact details in the token | yes | only after a setting; before it the user name was the mail address | yes, once the standard scopes are taken away |
| Blocked: refresh, old session, new sign-in | all refused | all refused | refresh and old session refused |
| Blocked: the app is told | yes | not on blocking; yes when the admin also ends the sessions | not checked |
| Lost passkey | code by mail: once, only in the browser that asked | mail link, not tried | mail link |
| Guessing who has an account | known and unknown look alike | not tried; its source answers alike | not compared |
| Floods | four mails, then refused; wrong codes refused after three | not tried | one mail for six requests |
| Mail addresses in the container's log | none | yes | in some events |
| Deleted person | no trace of the address in the database | the address stays in the event table | not tried |
| Database restored | the same passkey signs in again | not tried | not tried |
| Memory at rest, database included | 65 to 135 MB | 110 to 120 MB | about 950 MB (1350 MB in the first trial) |
| Start | 0.4 s | 0.4 s | 10 s |

Authentik took 47 s from starting database and service, and about 600 MB. A
Pocket ID restored from a dump of the *running* service waits up to 90 seconds for
the instance it believes is still alive; from a dump of the stopped one it starts at
once. Without its encryption key a backup is worthless.

### Who reviews the code

The last hundred or so merged pull requests written by people, read on GitHub on
2026-12-29. "Self-merged" is without any approval.

| | Approved by someone else | Two or more approvals | Self-merged | Reviewers | Behind it |
|---|---|---|---|---|---|
| **Keycloak** | 100 of 100 | 41 | 0 | 20 | CNCF project, Red Hat; since 2013 |
| **Logto** | 100 of 100 | 60 | 0 | 5 | a company |
| **Authentik** | 79 of 82 | 3 | 3 | 8 | Authentik Security Inc.; since 2019 |
| **Pocket ID** | 72 of 93 | 6 | 18 | 3 | volunteers; since 2024 |
| **Rauthy** | 57 of 100 | 0 | 35 | 1 | one author; since 2023 |

In both small projects the approvals are mostly the main author's, for the work of
others. Of the main author's own changes somebody else approved 6 of 26 in Pocket ID
and none of 35 in Rauthy.

| | Independent audit | Bug bounty | OpenID's certified list |
|---|---|---|---|
| **Keycloak** | Cure53 2019, a fuzzing audit 2024 | since January 2026 | 2022 |
| **Authentik** | Cure53 2023, Cobalt 2024, Include Security 2025: three high findings, two of them accepted as risk or intended | not found | July 2026 |
| **Rauthy** | Radically Open Security, code audit of six weeks in summer 2025 | not found | no |
| **Pocket ID** | **none found**, and no security policy in its repository | not found | July 2026 |

Rauthy's report was read: one elevated finding (script in a profile picture), three
low, three without a rating. All that apply to it are marked resolved but one, a
weakness in a library that its use does not touch. The use of `unsafe` was looked at
and found to be no problem.

Known users are listed by Keycloak only, among them CERN, Hitachi and the
Bundesagentur für Arbeit. The time from a report to its fix could not be measured:
GitHub does not show when a report came in.

**So on review alone the answer is Keycloak, clearly.** It is not a guarantee: it had
one critical and 21 high advisories in the last twelve months, one of them a takeover
through the lost password. Pocket ID had one critical and six high ones. The smaller
number also means fewer eyes, but there is less to look at: about 5 MB of code
against Keycloak's 59, Authentik's 16 and Rauthy's 8.

### Would Rust have prevented the holes?

No. None of the critical holes of these products in the last two years was a memory
error: they were forgotten checks, a way around a step, script in a page. Java,
Python, Go and TypeScript already keep memory safe, as Rust does. Rauthy has no
critical one; three of its four high ones let a request or a name stop the whole
service, the fourth was an empty secret. What Rust does bring is little memory, and
Pocket ID in Go has that as well.

### If the platform grows into a small social network

Posts, comments, messages, follows, reports and moderation are parts of the
platform and never of the login service. What they need from it, read in the
documentation unless the table above says tried:

| Needed | Pocket ID | Keycloak |
|---|---|---|
| An id that never changes | yes | yes |
| A person acting for several organisations | groups or a field; the choice "for whom" is the platform's | an organisation feature |
| Rights per part | groups, and who may open which app | roles, groups |
| Consent | per app; consent to rules is the platform's | per app, and terms to accept |
| Sign-in from a mobile app | yes | yes |
| "Released, blocked, renamed, deleted" reaches the apps | blocking at once by back-channel logout; the rest by SCIM, five minutes after a change | back-channel logout; the rest by asking its interface or an extension of ours |
| The person deletes the account | not found, the admin does | yes, an option |
| Export of the account's data | not found; it is four fields | not found |

Neither stands in the way.

### Why Pocket ID, and what guards it

- It does what was decided with settings alone, and was the only one to pass
  every point tried.
- It is the one that a single person can keep an overview of. Security updates are a
  new image and a start of half a second.
- It can be left again. Every app speaks OpenID Connect, and the accounts are few: names and
  organisations move over, and each person sets a new passkey. For that the platform keeps
  an id of its own for each person.

**What speaks against it:** one main author, no independent audit found, version 3 is
from this month, and earlier versions had holes that matter here, such as a refresh
token that survived blocking (April 2026). So:

- `/api/admin/` is closed at the public proxy, which its documentation intends, and
  the admin's pages are reached through the tailnet.
- No refresh tokens, no device sign-in, no self-made profile, none of the features
  that are off as delivered.
- The checks above become automated tests that run against every new version before
  it goes in.
- The service holds no phone number, no address and no reason: whoever breaks in
  finds names, organisations and mail addresses.
- What somebody posts can be taken back by the platform without the login service.

### What each choice gives up

- **Pocket ID:** many reviewers, an audit, an organisation behind it. Whoever has
  neither a passkey nor access to their mail needs the admin.
- **Keycloak:** lean and simple. At least seven times the memory, a large number of settings of
  which several are only right once changed, and as many tests for them.
- **Authentik** drops to third: its advantage was the locked applicant, which this
  design does not have. What stays is size and six critical advisories in a year.
- **Rauthy** has the audit and the Rust, but people can rename themselves, and one
  person reviews and merges.

## Fourth look: anyone may sign up, rights come after

On 2026-12-29 Kyell decided against applications by mail: signing up is an ordinary
page, open to everyone for now, as long as robots are kept out automatically and
seriously. What a person may do, such as entering dates or a calendar of their own, is
set at their account afterwards. This replaces "the design that changes the
question" above; the rest of the third look still holds. **Pocket ID stays the
recommendation and Keycloak the runner-up.**

### What keeps robots out

No single check proves a human being, so there are several, each ready-made:

| Step | Stops | From |
|---|---|---|
| 1. The browser solves a small task before the page opens, about 0.4 s and without a puzzle | programs that send forms, floods of mail | [Anubis](https://github.com/TecharoHQ/anubis) 1.29.1, MIT, on our own server, no third party asked |
| 2. A limit per address on the network | many accounts from one place | Pocket ID |
| 3. The mail address must be confirmed; until then no part of the platform opens, and after 24 hours the account is deleted | invented addresses | Pocket ID |
| 4. A passkey instead of a password | guessed and stolen passwords | Pocket ID |
| 5. **A new account may do nothing.** Rights are given by an admin | everything that got through 1 to 4 | groups in Pocket ID |

**The limit, plainly:** a robot that steers a real browser and reads a real mailbox
passes 1 to 4. The browser of our own trial is one, and it did. So nothing that a new account
can do by itself may ever be seen in public; step 5 is the wall, the others keep the
list of accounts clean.

Google's reCAPTCHA, the only check Keycloak brings along, is out: it hands every
visitor's data to Google. Authentik brings a connection to Cap, which is free and
runs on our own server; Anubis stands in front of any of the products.

### Tried

Pocket ID 3.5.0 with open sign-up and required confirmation, Anubis in front,
same conditions as before, 2026-12-29.

| Asked | Result |
|---|---|
| Twenty sign-ups by a program, also posing as a browser | all refused (401), no account, no mail |
| Sign-up in a browser: name, user name, mail address, then a passkey | yes |
| Unconfirmed address | only the account's own page; the calendar refuses |
| Confirmed address | signs in, with no right in the token |
| An admin gives a right, and takes it away | in the token at the next sign-in, and gone at the next one |
| Many sign-ups from one place, past Anubis | refused after eight |
| Unconfirmed account after its 24 hours | deleted by the hourly clean-up; the deadline was moved forward for the trial. Those still within theirs and the confirmed one stayed |
| Admin interface through the public door | refused (403) by one rule in Anubis, even with a valid key |
| Guessing who has an account | **the sign-up page tells:** "Email is already in use". Slowed by steps 1 and 2, not prevented |
| Memory | Anubis 26 MB more |

Anubis has to cover all pages, not the sign-up alone: the link on the sign-in page
opens the sign-up without loading a page, and the form then fails. The address the
calendar's server talks to stays open. Anubis is mostly one person's work as well
(159 of its commits in twelve months, the next ten); if it fails, the wall of step 5 still stands.

### What it changes

- **The name is only claimed until a right is given.** Anyone can sign up as "Landrat". Nobody sees
  it, since such an account publishes nothing. Whoever gives the right checks the
  name and corrects it, and the person cannot change it afterwards.
- **Asking for a right is a page of the platform, not of the login service:** who one
  is, for which club, which tie to the region, a phone number. That is code of ours, but
  it decides nothing: the admin sets the group in Pocket ID. It belongs to
  `te-submit`, and its data is deleted 30 days after the answer.
- **More accounts, more personal data:** also of people who never contribute. A confirmed account
  that is never used needs a period after which it goes; Pocket ID has none that was found.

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
Second look: [Better Auth](https://github.com/better-auth/better-auth),
[Logto](https://github.com/logto-io/logto) and
[its documentation](https://github.com/logto-io/docs),
[SuperTokens](https://github.com/supertokens/supertokens-core),
[VoidAuth](https://github.com/voidauth/voidauth),
[FerrisKey](https://github.com/ferriskey/ferriskey),
[Hanko](https://github.com/teamhanko/hanko);
OpenID's lists of [certified providers](https://openid.net/certification/certified-openid-providers-profiles/)
and [all implementations](https://openid.net/certification/certified-openid-connect-implementations/);
[Cure53 on Keycloak](https://webcf.waybackmachine.org/web/20210428060101/https://cure53.de/pentest-report_keycloak.pdf),
[Keycloak's fuzzing audit](https://cncf.io/blog/2024/11/19/keycloak-completes-fuzzing-audit),
[its bug bounty](https://www.keycloak.org/2026/01/bugbounty-yes-we-hack);
[Logto on security](https://logto.io/trust-and-security).
Third look: [the audit report on Rauthy](https://raw.githubusercontent.com/sebadob/rauthy/refs/heads/main/assets/security_audit_report_v0.32.pdf),
[Keycloak's security charter](https://www.keycloak.org/security-charter),
[its adopters](https://github.com/keycloak/keycloak/blob/main/ADOPTERS.md),
[Keycloak at the CNCF](https://www.cncf.io/projects/keycloak),
[the company behind Authentik](https://goauthentik.io/blog/2022-11-02-the-next-step-for-authentik/).
