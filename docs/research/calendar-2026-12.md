# Calendar: sources, tools and hosting (December 2026)

> **Status:** research note of 2026-12-25. Not legal advice. *(verified)*
> means fetched that day and read; *(unverified)* means named elsewhere and
> not checked. It answers what [calendar.md](../ideas/calendar.md) builds
> on. Addresses and licences of the sources stand in
> [sources-2026-12.md](sources-2026-12.md), "Calendars around the
> municipality" and "Clubs and villages"; only what is new or different is
> here.

## What can be subscribed to today

Each feed was fetched once *(verified)*. "Ahead" counts dates after
2026-12-25.

| Source | Ahead | Reaches | What a reader has to know |
|---|---|---|---|
| Council, `SiKalAbo.ics` | 17 | 2027-12-16 | `UID` is `ALLRIS-Sitzung-<n>`, and `<n>` is the agenda's `SILFDNR`: where an agenda is public, date and committee agreed for every one opened (7 here, 8 of the district's). Without a public agenda that address says "Keine Information verfügbar" (5 opened), so the link is given only once there is one. Holds the villages' meetings, too (8 past ones). `DTSTAMP` is the time of the export, so the file differs on every fetch. End times look like defaults (18:00 to 22:00 or 24:00) |
| District council, `SiKalAbo.ics` | 66 | 2027-12-15 | Same software, same traits, numbers of its own. A meeting that is off stays in, with "ENTFÄLLT - " before its title and no `STATUS` (3) |
| Tourist office, destination.one | 22 events: 50 single dates and 16 weekly or fortnightly series | 2027-10-21 | One event carries many intervals, past ones included; series have `freq`, `interval`, `weekdays` and mostly `repeatUntil`. Licence per event: 27 CC BY-SA, 1 CC BY-NC-ND, 1 without |
| Protestant parish, `?ical=1` | 21 | 2027-03-05 | Some services end when they begin; some take place in Bosau, outside the municipality |
| CDU Malente, `.ics` | 2 | 2027-01-16 | No `UID`; times are true UTC (compared with the page) |
| Landfrauen, RSS | 2 | 2027-01-29 | `pubDate` is the start in local time, labelled `+0000` |
| Blood donation, RSS | 9 within 10 km | | Start and end only in the title's text; refuses sapling's address (403) |
| Dorfverein Timmdorf, `.ics` | 0, later that day 13 | 2027-11-28 | 16 past ones. Answers HTML instead of a calendar while nothing is ahead; a calendar again once its dates for 2027 were entered. One yearly meeting ends a year late (2028), one monthly meeting stands as a single event of eleven months |
| Motor-Club, `.ics` | 0 | | 47 past ones, among them "Strecke gesperrt", which is no event |
| `malente.de/veranstaltungen/feed` | 0 | | Empty that day |

About ninety single dates and sixteen series without reading one web page,
the district's 66 meetings beside them. Church services stand in two
sources.

## Pages without a feed

| Source | Found | Way in |
|---|---|---|
| Heimat- und Verschönerungsverein | Modern Events Calendar, `schema.org` `Event` in the page *(verified)* | Structured, no model needed |
| SPD Malente | The Events Calendar is installed, its interface answers 403 *(verified)* | Ask; no way around the refusal |
| Bündnis 90/Die Grünen, FDP | `/termine/` as HTML *(verified)* | Proposal, or ask for a feed |
| Segler-Vereinigung, Schützenverein | `/termine/`, `/veranstaltungen/` as HTML *(verified)* | Proposal |
| Kurpark Malente | `/veranstaltungen` without a date in the HTML *(verified)* | Its events are the tourist office's |

The club register of `malente.de` names 49 clubs and few websites; 22 have
none that could be found. **For these no reader helps, only a way to send a
date in.**

## What the sources allow

- **The council's and the district's systems offer their calendar "to
  subscribe"**, with a refresh time of one hour *(verified)*. It is read as
  any calendar app reads it, at that pace.
- **Neither council calendar names a person** *(verified, every text field of
  both files read by hand, 31 and 84 events)*: titles are bodies, places are
  rooms, the description holds the date of the export and an address. The one
  contact is a functional address of the software's maker in each file's head.
  The district's file holds a meeting of a "Testgremium".
- **Facts are free, texts and pictures are not.** Title, time and place can
  be taken over; taking over a substantial part of someone's collection touches
  the database right (§ 87b UrhG) whatever the texts are. *(Updated 2026-12-28,
  Kyell: where a source gives a text with its date and is enabled for texts,
  the calendar takes it over as plain text without contacts, with source and
  licence attribution — leaving `-ND` texts out if anything had to be cut or
  stripped. Pictures stay out.)*
- **The tourist office's events are CC BY-SA**, which does not go into a
  dataset under CC BY. They keep their licence on every row.
- **Facebook.** Meta's terms, 3.2.3, forbid collecting data by automated
  means without prior permission
  ([Meta for Developers](https://developers.facebook.com/documentation/development/terms-and-policies/automated-data-collection)).
  The official way to other people's pages, Page Public Content Access,
  needs an app review and a verified business
  ([Meta](https://developers.facebook.com/docs/features-reference/page-public-content-access)).

## How fast a subscription is

The reader's app decides, not the server. Google refreshes a subscribed
address every few hours, by other accounts within 12 to 24, and offers no
setting; Apple lets the user choose; Outlook takes several hours
*(secondary sources only: vendors' help pages)*. Reading a source every
hour is therefore as fast as anyone can notice, except on our own page.

**CalDAV does not change that.** It is the protocol for calendars people
write to. A reader needs an account in the app for it, and gains nothing
over an address to subscribe to.

## Existing software

| Project | Is | Licence, last push | Verdict |
|---|---|---|---|
| [Gancio](https://gancio.org/) | A shared agenda for a town; anyone posts, also without an account; ICS, RSS, ActivityPub | AGPL-3.0; version 2 in beta | The best ready-made board. Reading many sources regularly, provenance and changes are not what it describes itself for |
| [Mobilizon](https://docs.mobilizon.org/) | Federated events and groups | not checked | A social network with accounts; more than needed |
| [eventcally](https://github.com/eventcally/eventcally) | Event calendar in Flask and Postgres, German origin *(unverified)* | MIT, 2026-12-22 | Closest in stack; worth reading before accounts for organisers are built |
| [Boudicca](https://github.com/boudicca-events/boudicca.events) | Collects events from many sites, Kotlin | GPL-3.0, 2026-12-23 | The same idea; another language, deployment undocumented ("TODO") |
| [EventCalendar](https://github.com/vkurko/calendar) | Calendar grid as a native Svelte 5 component, about 39 kB | MIT, 5.24; version 6 in beta | Usable for the month view |

None of them keeps where a date came from, what changed since and which
village it belongs to, and that is the work. What they do well, showing a
list and a month, is the small part.

## Hosting

- **sapling** *(verified, read only)*: one core, 1.9 GB of memory of which
  1.5 GB are available, 34 GB of disk free, load 0. It runs Caddy and
  Silvasonic's fleet server (about 100 MB). Nine of ten feeds above answered
  its address.
- **GitHub Actions on a schedule**: may be delayed or dropped under load, and
  is switched off after 60 days without activity in a public repository
  ([GitHub](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)).
  Good for building a site, weak as the clock of a calendar.
- **The workstation** is not always on.

## Reading by a model

Claude Haiku 5.5 costs USD 0.10 per million tokens read and 0.50 written,
Sonnet 5.6 USD 2 and 10 (price list of 2026-12-10). With ten changed pages a
day, 4,000 tokens in and 1,000 out each, that is about USD 0.30 a month with
Haiku and USD 5.40 with Sonnet. **Cost decides nothing here; accuracy does**,
and that is measured on a set of pages labelled by hand before the first
proposal is shown. Whether Haiku reads a photographed poster well enough is
part of that measurement.
