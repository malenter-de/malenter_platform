# Idea: the Malenter calendar

> **Status: idea, 2026-12-16 (Kyell).** Nothing built. It becomes an
> application of the platform, a package of this repository with its own
> subdomain ([ARCHITECTURE.md](../../ARCHITECTURE.md), "Repository
> layout"); this file is where the idea waits until then.
> Where its dates are stored and how they go out is part of the
> platform proposal, [ARCHITECTURE.md](../../ARCHITECTURE.md).

## What it is for

Meetings of the municipal council, events and deadlines from Malente and
its villages, in one place and to subscribe to, instead of spread across
notice boards, newspapers and social media.

## How dates come in

1. **Scrapers on known sources:** the pages that already publish dates —
   the council information system, the municipality, the tourist office,
   clubs, churches, the villages. One scraper per source, each with its
   address, how often it is read, and its terms of use. A source that
   offers a feed (iCalendar, RSS) is read as a feed, not scraped.
2. **A small language model reads what came in** and proposes calendar
   entries: title, start and end, place, village, category, a short
   description in our own words, and the link to the source. A small,
   cheap model is enough for this extraction (Claude Haiku, or Sonnet
   where Haiku is not reliable enough).
3. **A person decides — human in the loop.** Each proposal is shown with
   its source beside it; one click takes it into the calendar, another
   discards it. Nothing reaches the calendar without that click.

What the site says about it: the AI suggests, a person checks every
entry, and the site names where AI is used (the landing page's "In the
open" list).

## How it goes out

Subscribable calendars, one per audience:

| Calendar | Holds |
|---|---|
| Politics and town hall | council and committee meetings, consultations, deadlines |
| Events | culture, clubs, markets, sport |
| One per village | every date in that village, whatever its category |

To be decided when it is built: an **iCalendar feed** (`.ics`, opened as
`webcal://`) is what every calendar app subscribes to, read-only, with
no account; **CalDAV** is the protocol for calendars people also write
to, and needs a server and usually a sign-in. For read-only subscription
the feed is the simpler and more universal way; a CalDAV server can come
later if people are to add dates themselves.

## Open questions

- Which sources, and do their terms allow automated reading? The
  sources found so far, with their formats and licences:
  [sources-2026-12.md](../research/sources-2026-12.md).
- Event descriptions are someone else's text: we write our own short
  summary and link to the source rather than copy it.
- Personal data in dates (an organiser's name and phone) — taken over
  only where the source publishes it for that purpose; the application's
  own privacy statement says so.
