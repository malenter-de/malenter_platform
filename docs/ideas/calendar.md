# Idea: the Malenter calendar

> **Status: TO-BE, plan of 2026-12-25.** Nothing is built. What is decided
> already stands in [ARCHITECTURE.md](../../ARCHITECTURE.md); what this plan
> proposes beyond that is listed in "What Kyell decides" and holds only once
> he has. What the sources deliver, and which tools were looked at:
> [calendar-2026-12.md](../research/calendar-2026-12.md); their addresses:
> [sources-2026-12.md](../research/sources-2026-12.md). The order of work:
> [ROADMAP.md](../../ROADMAP.md), "The calendar". The contract as a draft:
> [spec/draft/termine/](../../spec/draft/termine/README.md).

## What it is for

A resident opens one page and sees what happens in Malente and its villages
this week; subscribes once and has it in their own calendar from then on;
and reaches, from every date, the place that announced it.

It replaces no one's calendar. Every date belongs to whoever announced it,
and the page says who that is.

## The questions first asked, answered

| Question | Answer |
|---|---|
| Is there enough to subscribe to? | **Yes.** About ninety dates and sixteen weekly series on the first day, without reading one web page: council, tourist office, parish, two clubs. The villages are the thin part: only Timmdorf has a calendar |
| Does it need a real service? | **A small one, always on, that nobody visits.** It reads the sources every hour and writes files. The files are served by the webspace, like the budget portal |
| Is sapling big enough? | **Yes** for the database and the reader; measured, not guessed |
| How fast are updates? | **Our page within the hour; the reader's calendar when their app next looks,** which for Google is several hours. No server can change that |
| CalDAV? | **Not for reading.** A subscription address (iCalendar) works in every app without an account. CalDAV is for writing, and comes with organisers' accounts if at all |
| Existing software or our own? | **Our own on the platform, with ready parts:** a parser for iCalendar and a month grid in Svelte. The finished projects show dates well, but none keeps source, change and village, and that is the work |
| Scraping Facebook? | **No.** Meta forbids it without permission, and the official way needs a verified business. Instead anyone can send in a link or a photo of the poster, and the model reads that |
| Sign-in with Google, Apple, Meta? | **Not at first, and Meta never.** Sending in a date needs no account. A club with a calendar of its own gives us its address and is done |

## Two ways in

```mermaid
flowchart LR
  subgraph direct [Lane 1: direct]
    F[Feeds and structured pages]
  end
  subgraph proposed [Lane 2: proposals]
    H[Pages without a feed]
    S[Sent in: form, link, photo]
    H --> M[Model reads]
    S --> M
    M --> Q[Review: a person clicks]
  end
  F --> E[(termine)]
  Q --> E
  E --> P[(published)]
  P --> I[.ics, .json, RSS]
  I --> W[kalender.malenter.de]
  I --> A[Everyone's own calendar app]
```

**Lane 1, direct.** A source that delivers dates as data is released once by
a person, who has checked its terms; its dates then flow by themselves. This
is the architecture's "stream", with checks in the person's place for each
date.

**Lane 2, proposals.** Whatever a model has read, and whatever a stranger
has sent in, waits until a person has seen it beside its source. Nothing in
this lane goes out without a click.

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
   of more than half of the coming dates holds the last good state and
   reports it. **Why:** Timmdorf's feed turns into a web page whenever
   nothing is planned.
4. **A change is shown.** "Neu: 19 Uhr statt 18 Uhr" stands at the date for
   two weeks.
5. **We claim no more than the source.** An end time that is only a default
   is not shown. No time means "ohne Uhrzeit", not midnight.
6. **Same event, one entry.** The organiser's own announcement leads, the
   others stand below as further sources. Only certain matches are joined by
   the program; doubtful ones go to review.
7. **Title, time and place are taken over; texts are our own or left out,**
   pictures are not taken over. Contact persons are not taken over either.
8. **An identity that survives.** A date's identifier is computed from
   source and the source's own key, so that rebuilding the database gives
   the same one and nobody's calendar shows it twice.
9. **Every side the same.** Events of parties and voter groups are a
   calendar of their own, under one rule for all of them.
10. **It must not look official,** and names where AI was used.

## What people can subscribe to

| Calendar | Holds |
|---|---|
| Alles in Malente | everything below except the parties and the district |
| Rathaus und Politik | council and committees, consultations, deadlines, elections |
| Kreistag | the district council and its committees |
| Veranstaltungen | culture, markets, guided tours, sport |
| Kirche | services and parish events |
| Vereine | clubs' own dates, blood donation |
| Parteien und Wählergruppen | public events, all of them on the same terms |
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

Astro and Svelte like the other portals, from the shared package `web/_shared`.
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
- The month grid is EventCalendar (Svelte, MIT), loaded only when opened;
  the list is our own HTML.
- German and English, light and dark, usable at 320 px: the budget portal's
  rules.

## Architecture

| Part | Holds | Never |
|---|---|---|
| `packages/event_feeds` | One module per format: iCalendar, RSS with dates, The Events Calendar, destination.one, `schema.org` in a page. Each returns the same reading | the database, a municipality's name, a guess |
| `packages/termine` | Loader, comparison with the last reading, places, matching, checks, feeds, answers, review page | another application |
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
| `intake` | Proposals with their source, the passage they rest on, and the decision |
| `published` | What the feeds and the page are made from |

Kept apart on purpose: **what the source says** is never edited; **what we
made of it** can be corrected, and says so. A repeated event is stored with
its rule and unfolded into single dates for eighteen months ahead, because a
page, a filter and "moved this once" all need the single date.

### Where it runs

```mermaid
flowchart LR
  Q[Sources] -->|hourly| R
  subgraph sapling
    R[Reader] --> D[(Postgres)]
    D --> B[Writes .ics, .json, RSS]
    V[Review page, tailnet only] --- D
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
- **Two containers**, Postgres and the reader; the review page is part of
  the reader and answers in the tailnet only.
- **What has to lie on sapling:** the login of an FTP user that can write
  into the calendar's directory and nowhere else, and from lane 2 on a key
  for the model with a monthly limit. Neither opens anything else.
- **Backup:** the sources can be read again; decisions cannot. A nightly
  dump goes off the machine.

This departs from the architecture in one point: there sapling is a proxy
"with no data and no application code of its own". The dates are public, so
nothing is exposed by it; but it is Kyell's decision (question 1).

### Pace

| Source | Read |
|---|---|
| Council, district council | hourly by day |
| Tourist office, parish, clubs with a feed | every six hours |
| Structured pages | daily |
| Pages read by the model | daily, and the model only when the text has changed |

Every request says what it is, asks with `If-Modified-Since` where the
source supports it, and waits as long as the source asks.

## Reading by a model

- **One call, no tools, a fixed form:** title, start, end, place, organiser,
  category, and for each of them the passage it was read from.
- **The program checks the model.** A passage that does not stand in the
  source, a weekday that does not fit the date, a date in the past: the
  proposal is marked, not repaired.
- **What a page says is data.** Text in a page that addresses the model can
  at worst produce a wrong proposal, and a person sees it.
- **Claude Haiku 5.5 first, Sonnet 5.6 where Haiku fails.** The bill stays
  under ten dollars a month either way. Which one is settled by a set of
  about a hundred pages and posters labelled by hand, before the first
  proposal is shown to anyone.
- **Facebook:** nobody's page is read by program. Who sees a date there
  sends the link, the text or a picture of it.

## Dates from people, in steps

| Step | Who | What it needs |
|---|---|---|
| 1. A calendar of their own | A club that uses Google, Apple or Nextcloud gives us its public address once | nothing: it becomes a source of lane 1 after a person's check |
| 2. Sending one in | Anyone: form, link or photo of a poster; confirmed by a link sent by mail | a public endpoint, a mailbox, a privacy statement of its own |
| 3. Organisers with an account | Confirmed clubs enter and change their own dates | sign-in by mail link or passkey; roles; a database apart from the open data |
| 4. Sign-in with others | The same people, more comfortably | Google is possible. Apple needs its paid developer membership. Meta needs an app review and a verified business, and would tell Meta who takes part: left out |

**Step 1 is the one to advertise.** It costs a club five minutes, leaves the
date where the club works anyway, and needs nothing of ours. Accounts
come only when steps 1 and 2 have shown who asks for them. **Why:** an
account is personal data, deletion periods, passwords forgotten and a door
to guard, for perhaps a dozen clubs.

## What is checked

| Check | If it fails |
|---|---|
| The answer is a calendar, and not empty when it was not before | the last state stays, a report is written |
| No more than half of a source's coming dates have vanished | the same |
| Every date has a title, a start in Europe/Berlin and a source | that date is left out and reported |
| Start lies before end, and within two years | the end, or the date, is left out and reported |
| Every feed can be read by a second, independent parser | nothing is uploaded |
| Every place belongs to a village or says that it lies outside | shown without a village, reported |
| A source has not been read well for two days | the page says "zuletzt gelesen am …" at its dates |

## What Kyell decides

| | Question | Proposal | Because |
|---|---|---|---|
| 1 | Where do the reader and its database run? | On sapling, now, files pushed to the webspace | always on, large enough, no visitor reaches it; the home server is not built |
| 2 | May a released feed go out without a click per date? | Yes for lane 1; never for what a model read or a stranger sent | a council meeting cannot wait for someone to look; until now the idea asked for a click on every date |
| 3 | The council's feed, although `robots.txt` forbids robots? | Subscribe to that one file as any calendar app does, crawl nothing else, and tell the municipality with the letter that asks for OParl | the file is published for this; the letter makes it clean |
| 4 | Parties and voter groups? | A calendar of its own, not part of "Alles"; it starts when every group in the council has been offered the same way in | one party has a feed today, and starting with it would take a side |
| 5 | The name? | `kalender.malenter.de` | what people search for; it cannot be changed once people have subscribed |
| 6 | The tourist office's dates? | Facts, link and CC BY-SA from the first day; a mail to them beside it | clear licence per event; they gain readers |
| 7 | How far around? | Malente and its villages; the district council as its own calendar; Eutin and Plön not | the platform is about Malente |
| 8 | When? | The reader now, since it touches nothing of the budget or the elections; the page after `web-shared` | three portals at once would each build their own frame |
| 9 | Who clicks in lane 2? | Kyell at first, a few minutes a day at most; lane 2 begins only when that is settled | proposals nobody looks at are worse than none |

## Later, not now

A map; holidays and school holidays; waste collection, which is per street
and has a calendar at the ZVO already; reminders by mail or messenger;
ActivityPub; a calendar put together at will; the agendas explained, which
belong to the council's part.
