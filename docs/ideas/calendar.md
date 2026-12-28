# Idea: the Malenter calendar

> **Status: partially built (`event_feeds` readers, `termine` store, places,
> categories, matching across sources, `published.termine_*` release, frozen
> API answers, verified `.ics`/RSS feeds and contract-scoped upload, the
> `web/termine` static page, the containerised round `termine-round`, and the
> scheduled council collection workflow `.github/workflows/termine-sources.yml`
> exist; storing originals, live host operation/health (`te-run`) and proposals
> remain TO-BE).** Kyell
> answered its design questions on 2026-12-25; they stand in "What is decided",
> with what is still open. What the sources deliver, and which tools were looked
> at: [calendar-2026-12.md](../research/calendar-2026-12.md); their addresses:
> [sources-2026-12.md](../research/sources-2026-12.md). The order of work:
> [ROADMAP.md](../../ROADMAP.md), "The calendar". Active contracts:
> [spec/termine.md](../../spec/termine.md),
> [spec/api/termine.openapi.yaml](../../spec/api/termine.openapi.yaml) and
> [spec/readings/event_feeds.md](../../spec/readings/event_feeds.md); remaining
> draft contracts: [spec/draft/termine/](../../spec/draft/termine/README.md).

## What it is for

A resident opens one page and sees what happens in Malente and its villages
this week; subscribes once and has it in their own calendar from then on;
and reaches, from every date, the place that announced it.

It replaces no one's calendar. Every date belongs to whoever announced it,
and the page says who that is.

## The questions first asked, answered

| Question | Answer |
|---|---|
| Is there enough to subscribe to? | **Yes.** About ninety dates and sixteen weekly series on the first day, without reading one web page: council, tourist office, parish, two clubs. The villages are the thin part: their council meetings stand in the council's calendar, and beyond that only Timmdorf has one |
| Does it need a real service? | **A small one, always on, that nobody visits.** It takes in the sources' answers every few hours and writes files. The files are served by the webspace, like the budget portal |
| Is sapling big enough? | **Yes** for the reader and the calendar's own data; measured, not guessed |
| How fast are updates? | **Our page within a few hours; the reader's calendar when their app next looks,** which for Google is several hours more. No server can change that |
| CalDAV? | **Not for reading.** A subscription address (iCalendar) works in every app without an account. CalDAV is for writing, and released people enter their dates on a page |
| Existing software or our own? | **Our own on the platform, with ready parts:** a parser for iCalendar, and a month table of our own in Svelte. The finished projects show dates well, but none keeps source, change and village, and that is the work |
| Scraping Facebook? | **No.** Meta forbids it without permission, and the official way needs a verified business. A released person enters the date instead |
| Sign-in with Google, Apple, Meta? | **No.** Who enters dates is released once by an admin and signs in with a code by mail ("Dates from people"). A club with a calendar of its own gives us its address and is done |

## Two ways in

```mermaid
flowchart LR
  subgraph direct [Lane 1: direct]
    F[Feeds and structured pages]
  end
  subgraph proposed [Lane 2: proposals]
    H[Pages without a feed]
    H --> M[Model reads]
    M --> Q[Release: console or API]
  end
  F --> E[(termine)]
  S[Entered by released people] --> E
  Q --> E
  E --> P[(published)]
  P --> I[.ics, .json, RSS]
  I --> W[kalender.malenter.de]
  I --> A[Everyone's own calendar app]
```

**Lane 1, direct.** A calendar kept by an official body, a club or a party
is checked once, when it is added: the right address, readable, its terms
noted. Its dates then flow by themselves and nobody confirms them (Kyell,
2026-12-25). This is the architecture's "stream". **Why:** whoever keeps a
calendar for the public is trusted to keep it well, and a council meeting
cannot wait for someone to look.

**Lane 2, proposals.** Whatever a model has read waits until it is released
beside its source ("Releasing").

**People** are released once, not each of their dates ("Dates from people").

A date never changes lanes by itself. An organiser whose dates were right
for a while can be moved to lane 1 by a person.

## Rules of the calendar

1. **Every date names its source** and links to it: who announced it, where,
   when we last read it.
2. **A date that vanishes is not deleted.** If a coming date is missing in
   two good readings in a row, it is marked "steht nicht mehr in der Quelle"
   and sent to subscribers as cancelled. **Why:** someone may be on their
   way; an entry that silently disappears tells them nothing.
3. **A broken source changes nothing.** An empty answer, an error or a loss
   of more than half of the coming dates, three at least, holds the last good state and
   reports it. **Why:** Timmdorf's feed turns into a web page whenever
   nothing is planned.
4. **A change is shown.** "Neu: 19 Uhr statt 18 Uhr" stands at the date for
   two weeks.
5. **We claim no more than the source.** An end time that is only a default
   is not shown. No time means "ohne Uhrzeit", not midnight.
6. **Same event, one entry.** The organiser's own announcement leads, the
   others stand below as further sources. Only certain matches are joined by
   the program; doubtful ones stay two entries and are listed in the console.
7. **Title, time, place and — where enabled for a source — its text are taken over**
   as plain text without contact details, always naming source and licence
   (decided by Kyell, 2026-12-28). Pictures are still not taken over.
   `summary` stays a short text of our own. Contact persons are not taken over
   either.
8. **An identity that survives.** A date's identifier is computed from
   source and the source's own key, so that rebuilding the database gives
   the same one and nobody's calendar shows it twice.
9. **Every side the same.** Public events of parties and voter groups are
   shown like all others, each named as theirs. Who has a calendar is in from
   the first day; the others are asked by mail and come in the same way.
10. **It must not look official,** and names where AI was used.

## What people can subscribe to

| Calendar | Holds |
|---|---|
| Alles in Malente | everything below except the district |
| Rathaus und Politik | council and committees, consultations, deadlines, elections |
| Kreistag | the district council and its committees |
| Veranstaltungen | culture, markets, guided tours, sport |
| Kirche | services and parish events |
| Vereine | clubs' own dates, blood donation |
| Parteien und Wählergruppen | public events, on the same terms for all |
| One per village | everything that takes place there |

A fixed list, because each is a file that lies ready. A subscription put
together at will ("sport in Timmdorf") needs a server that answers, and
comes with the running API.

| Way out | For |
|---|---|
| iCalendar, `https://` and `webcal://` | every calendar app; buttons for Apple, Google and Outlook, and the plain address to copy |
| One `.ics` per date | "add this one" |
| RSS | "what is new", also for club pages and digital notice boards |
| JSON and `/openapi.yaml` | programs, and our own page |
| `schema.org/Event` in each date's page | search engines |
| `llms.txt`, later the MCP server | agents |

**The address is a promise.** It stays on people's phones for years. It
carries the portal's own name and never that of a machine.

## The page

Astro and Svelte like the other portals, importing shared tokens, fonts and
frame components from `web/haushalt/src/` through `web/termine/src/shared/`
(like `web/wahlen`).
A list by day is the main view, because most people come with a phone and
the question "what is on?"; the month is the second one.

```text
┌──────────────────────────────────────────────────────────────┐
│ Malenter · Kalender              Termine  Abonnieren  Melden │
├──────────────────────────────────────────────────────────────┤
│ Was ist los in Malente?                                      │
│ [ Suchen …                    ]  Heute  Wochenende  Monat ▦  │
│ Ort: alle ▾   Art: alle ▾                      46 Termine    │
│                                                              │
│ Dienstag, 12. Januar                                         │
│  18:00  Hauptausschuss                          Rathaus      │
│         Klönzimmer · Bad Malente                             │
│         Tagesordnung ›                                       │
│                                                              │
│ Montag, 18. Januar                                           │
│  18:00  Kult-Kino                               Vereine      │
│         Landfrauen Malente                                   │
│                                                              │
│ [ Diese Auswahl abonnieren ]                                 │
└──────────────────────────────────────────────────────────────┘
```

- **Search and filters run in the browser** over one small file; a whole
  year of Malente is a few hundred dates. The choice stands in the address,
  so it can be shared, and no cookie is set.
- **"Diese Auswahl abonnieren"** offers the calendar that fits the filter
  best, and says so when it holds more than what is shown.
- **Without script** the page shows the list as built the last time.
- **Every date has a page of its own**, with place, source, last reading,
  changes, `.ics`, and the way to report a mistake.
- The month grid is a real HTML table of our own (no calendar library, because a
  table does it and the page stays small); the list is our own HTML too.
- German and English, light and dark, usable at 320 px: the budget portal's
  rules.

## Architecture

| Part | Holds | Never |
|---|---|---|
| `packages/event_feeds` | One module per format: iCalendar, RSS with dates, The Events Calendar, destination.one, `schema.org` in a page. Each returns the same reading | the database, a municipality's name, a guess |
| `packages/termine` | Loader, comparison with the last reading, places, matching, checks, feeds, answers, the console and its API | another application |
| `packages/termine`, module `extract` | Page, mail or picture in, proposals out | a tool, a decision, a way to publish |
| `instances/malente/calendar/` | `sources/*.toml`, `places.toml`, `categories.toml`, `feeds.toml` | dates |
| `web/termine` | The portal | arithmetic, a rule about dates |

The sources do not stand under `instances/malente/sources/`: the weekly
watch of documents reads everything there and expects something else.

### Persistence

**Postgres, the platform's own schemas**, no second kind of store:

| Schema | Holds |
|---|---|
| `termine` | What each source said at each reading (`source_record`), the event we make of it (`event`), its single dates (`occurrence`), which record stands behind which event (`event_record`), places, organisers, the log of readings |
| `intake` | Proposals with their source, the passage they rest on, and the decision, in one table for every dataset |
| `published` | What the feeds and the page are made from |

Kept apart on purpose: **what the source says** is never edited; **what we
made of it** can be corrected, and says so. A repeated event is stored with
its rule and unfolded into single dates for eighteen months ahead, because a
page, a filter and "moved this once" all need the single date.

### Where it runs

```mermaid
flowchart LR
  Q[Sources] -->|fetch, a job of its own| R
  subgraph sapling
    R[Reader] --> D[(Postgres)]
    D --> B[Writes .ics, .json, RSS]
    V[Console and its API, tailnet only] --- D
  end
  B -->|only what changed| W[Webspace All-Inkl<br/>kalender.malenter.de]
  G[GitHub Actions<br/>builds the pages] --> W
  W --> U[Visitors and calendar apps]
```

- **The clock and the database are on sapling, the public door is the
  webspace.** The reader pushes files; no visitor and no calendar app ever
  reaches sapling. If sapling is away, everything stays readable and is only
  not renewed.
- **The same compose file and the same migrations as the platform.** Moving
  to the home server or a large VM later is a dump, a copy and a change of
  one address, and no subscriber notices.
- **Two containers**, Postgres and the reader; the console is part of the
  reader and answers in the tailnet only.
- **What has to lie on sapling:** the login of an FTP user that can write
  into the calendar's directory and nowhere else, and from lane 2 on a key
  for the model with a monthly limit. Neither opens anything else.
- **Backup:** the sources can be read again; decisions cannot. A nightly
  dump goes off the machine.

**The database is one definition in, for now, two places** (agreed with the
elections part, 2026-12-25; the rule stands in
[ARCHITECTURE.md](../../ARCHITECTURE.md), "The data store"). The workstation
holds what is loaded and released by hand from the archive; sapling holds
what has to run round the clock, the calendar and its proposals. The
calendar shares two keys with other datasets:

- **A council meeting** is named by its source and the number that source
  gives it. The calendar says when a meeting is, the council's dataset what
  it dealt with ([council-data.md](council-data.md)).
- **Elections to come** are kept by the elections part alone. The calendar
  reads their published answer like any other source, and has no election
  dates until there is one.

**Who fetches is a setting of the deployment,** at every stage: the machine
that reads, another one, or a scheduled job. Fetching and reading are two
steps with a file between them, and the reading step has no network. Until the
home server stands:

- **The two council calendars** are fetched and read in one scheduled GitHub job
  of this repository (`.github/workflows/termine-sources.yml`). For now it
  stores **only the validated readings and fetch state** as assets of
  pre-release `termine-readings`, and keeps **no original** (no original leaves
  the runner); the round collects the readings via `readings_address` in
  `calendar/fetch.toml`. `known_fields` and `allowed_contacts` stay as they are
  and guard the storing of originals once that is built.
- **Every other calendar is not fetched there**, because its original may name
  people and everything a public repository keeps is public. Which machine
  fetches them is settled with `te-run`.
- **Pages for a model** wait for the home server: a proposal needs its source
  beside it.

**The search for persons:** `ORGANIZER`, `ATTENDEE`, `CONTACT`, mail addresses
and phone numbers, in free text too. A find keeps the original out and reports
the source; the reading, which holds none of these, still goes on. An address of
an office or of the software's maker is let through by its exact spelling in the
source's declaration. Names in free text are not found by a program, so a person
looks through a file once before its source is let in, and again when a field
appears that was not there before.

### Pace

| Source | Read |
|---|---|
| Council, district council | every three hours by day (six runs between 04 and 20 UTC in `.github/workflows/termine-sources.yml`, with 30 minutes of scheduler-drift grace), one request at a time; the round collects the finished readings at most once per `every` |
| Tourist office, parish, clubs with a feed | every six hours |
| Structured pages | daily |
| Pages read by the model | daily, and the model only when the text has changed |

Every request says that a program reads, and names neither person nor
project nor address: the neutral user agent of the platform's other sources.
It asks with `If-Modified-Since` where the source supports it, and waits as
long as the source asks.

**Of the council's system and the district's the calendar reads the
subscription only,** the file each offers to calendar apps. Agendas, papers
and minutes are the council part's.

## Reading by a model

- **Not built for now** ([ROADMAP.md](../../ROADMAP.md), "Without a model for
  now"): lane 1 runs without it.
- **One call, no tools, a fixed form:** title, start, end, place, organiser,
  category, and for each of them the passage it was read from.
- **The program checks the model.** A passage that does not stand in the
  source, a weekday that does not fit the date, a date in the past: the
  proposal is marked, not repaired.
- **What a page says is data.** Text in a page that addresses the model can
  at worst produce a wrong proposal, and it is released by someone else.
- **Claude Haiku 5.5 first, Sonnet 5.6 where Haiku fails.** The bill stays
  under ten dollars a month either way. Which one is settled by a set of
  about a hundred pages and posters labelled by hand, before the first
  proposal is shown to anyone.
- **Facebook:** nobody's page is read by program. Who sees a date there
  sends the link, the text or a picture of it.

## Releasing

**One set of operations, two ways to use it** (Kyell, 2026-12-25): a console
for a person, and the same operations as an API with an OpenAPI document for
an agent.

| Operation | Does |
|---|---|
| list, read | Proposals that wait, each with its source, the passage every value rests on, and what the program's checks found |
| decide | Release as it is, release with corrections, reject, or join with an event that exists |
| undo | Take back any decision; a date that was out goes to subscribers as cancelled |
| correct | Set a field of an event against its source, shown as our correction |

**No password and no account.** The console listens on sapling's loopback
only, and Tailscale's own proxy serves it to the tailnet, as it does for the
other console there. The proxy says who is asking in a header it sets itself
and strips from whatever comes in
([Tailscale](https://tailscale.com/kb/1312/serve)); the one login allowed
stands in the machine's configuration, never in this repository. Phone and
laptop are in the tailnet already. A change is accepted only from the
console's own address, so that no other page open in the same browser can
make one.

**An agent decides under the same rules as a person, and two more:**

- **Only clear cases:** every check of the program passed, the source is a
  public page, no likely duplicate. Anything else is left for a person. **Why:**
  a page can be written to talk a model round.
- **Never the reading that made it.** The agent sees source and proposal
  afresh, not the first model's reasons.

Who decided, a person or an agent, is kept with the decision and can be
filtered in the console. First an agent works when Kyell tells it to; whether
one runs by itself after each reading is decided when the labelled set shows
how often it is wrong.

Released people never reach the console; they enter their dates on a page of
their own ("Dates from people").

The table of proposals is made for every dataset; the console is built for
the calendar and moves into the core package on the day the council's dataset
uses it. Whether an agent may release there, too, is that dataset's question.

## Dates from people

**Entering is easy, and only people an admin knows can do it** (Kyell,
2026-12-28). Bots, agents and trolls are kept out by a person who knows the
applicant, not by a puzzle: no program tells an agent from a resident.

| Who | Gets in by | May |
|---|---|---|
| Admin, at first Kyell alone | the console, in the tailnet | invite, release, refuse, block; everything below |
| A released person | an admin's invitation, or an application with personal contact details that an admin releases, once | enter, change and cancel their own dates, which appear without another click |
| A released person with the calendar permission | an admin sets it for that person | also add calendars of their own, which are then read like any other source |
| Anyone else | | apply; nothing they send appears anywhere |

- **No other roles.** Nobody but an admin invites, releases or vouches.
- **An invitation is for one person, once,** and expires unused.
- **No password:** a code by mail, and the device stays signed in.
- **Blocking a person** ends their access at once and can take back all their
  dates and calendars in one step; dates that were out go to subscribers as
  cancelled.
- **The program still checks what is entered,** as it does for every source
  ("What is checked"). A calendar's address may not lead into a private
  network, and its dates are shown before it is added.
- **Public is the club or "privat",** never the name of a private person.

**Personal data rests in the protected backend only:** a database of its own,
apart from the open data, reached through the tailnet, in no release, no log
and no public file. The form needs a public door; what stands behind that
door keeps no contact details in a readable form and cannot read the backend.
An application that is refused or left alone is deleted after 30 days, a
person's details with their access (proposal). Before the first application:
a privacy statement of its own.

A club with a public calendar needs none of this: it gives us the address
once, an admin checks it, and it is a source of lane 1. It stays the first
way to advertise, because the date stays where the club works anyway. Sign-in
with Google, Apple or Meta is left out.

## What is checked

| Check | If it fails |
|---|---|
| The answer is a calendar, and not empty when it was not before | the last state stays, a report is written |
| No more than half of a source's coming dates, three at least, have vanished | the same; a person can accept it |
| Every date has a title, a start in Europe/Berlin and a source | that date is left out and reported |
| Start lies before end, and within two years | the end, or the date, is left out and reported |
| The end lies no more than 30 days after the start | the end is left out and reported; it is mostly a wrong year, or a series entered as one long event |
| Every feed can be read by a second, independent parser | nothing is uploaded |
| Every place belongs to a village or says that it lies outside | shown without a village, reported; a date outside is shown where a club, a parish or an authority lists its own |
| A source has not been read well for two days | the page says "zuletzt gelesen am …" at its dates |

## What is decided

By Kyell on 2026-12-25, unless it says otherwise.

| | Question | Answer |
|---|---|---|
| 1 | Where does the reader run? | On sapling, now; files pushed to the webspace. Its database has to fit the budget's and the elections' ("Where it runs") |
| 2 | Does a date from a calendar need a click? | No: calendars that official bodies and clubs keep themselves are trusted |
| 3 | The council's calendar? | Subscribed to |
| 4 | Parties and voter groups? | Shown directly as far as they have a calendar; the others are asked by mail later |
| 5 | The name? | `kalender.malenter.de` |
| 6 | Who may enter dates? (2026-12-28) | People an admin invited or released once, with their contact details; own calendars with a permission of their own. No other roles ("Dates from people") |
| 7 | Who releases proposals? | Kyell in a console, and an agent through its API; the login as simple as it can be ("Releasing") |

Three proposals stand without an objection and hold until there is one:

| | Question | Proposal |
|---|---|---|
| 8 | The tourist office's dates? | Facts, link and CC BY-SA from the first day; a mail to them beside it |
| 9 | How far around? | Malente and its villages; the district council as its own calendar; Eutin and Plön not |
| 10 | In what order? | The reader first, since it touches nothing of the budget or the elections; the page after `web-shared` |

**Open:** which machine fetches the other calendars until the home server
stands, and whether an agent may release by itself after each reading. The
second would change a principle of [VISION.md](../../VISION.md), "AI suggests, a person
decides".

## Later, not now

A map; holidays and school holidays; waste collection, which is per street
and has a calendar at the ZVO already; reminders by mail or messenger;
ActivityPub; a calendar put together at will; the agendas explained, which
belong to the council's part.
