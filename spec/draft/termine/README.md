# Draft: the contract of the calendar

> **Status: TO-BE, draft of 2026-12-25.** No code follows what remains in this
> draft. The table tests read `spec/tables/*.yaml` only; a declaration
> moves there in the commit of the migration that creates it. What has moved
> is deleted here, and the folder goes with the last one. What it is for:
> [calendar.md](../../../docs/ideas/calendar.md).

| Path | Holds |
|---|---|
| `tables/intake.proposal.yaml` | Proposals that wait to be released, for any dataset (the `termine.*` tables moved to [spec/tables/](../../tables/)) |
| `termine.openapi.yaml` | What is public: the files the page and other programs read |
| `console.openapi.yaml` | What releases proposals: for the console and for an agent, in the tailnet only |
| this file | A source's declaration, identity, changes, the feeds, the files (the reading moved to [spec/readings/event_feeds.md](../../readings/event_feeds.md)) |

## The reading

Moved to **[spec/readings/event_feeds.md](../../readings/event_feeds.md)**.

## A source's declaration

`instances/<instance>/calendar/sources/<id>.toml`:

```toml
id = "kirche"
name = "Ev.-Luth. Kirchengemeinde Malente"
homepage = "https://kirche-malente.de/"
format = "ical"                  # ical | rss | tribe | destination_one | jsonld | page
address = "https://kirche-malente.de/events/?ical=1"
lane = "direct"                  # direct | proposal
every = "6h"
rank = 1                         # 1 organiser, 2 municipality, 3 tourist office, 4 collector
feeds = ["kirche"]
default_category = "kirche"

[terms]
licence = "none stated"
read_on = 2026-12-25
note = "..."
asked_on = 2027-01-04            # optional; the answer goes beside it

[release]                        # the one check when a source is added; its
by = "..."                       # dates need none (lane "direct")
on = 2027-01-05

[quirks]                         # each with the reason in a comment
utc_is_local = false             # times labelled UTC that are local
ignore_end = false               # end times that are defaults
empty_page_text = ""             # a page with this text means: no dates now
refusal_texts = []               # a page with one of these means: refused
skip_titles = []
cancelled_prefixes = []          # "ENTFÄLLT - ": off, though the source states no status

[original]                       # may the file itself be kept in public storage?
public = false                   # true only for the exception in AGENTS.md
checked_by_hand_on = 2026-12-25  # by a person or the directing session
known_fields = []                # a field not listed here: look again first
allowed_contacts = []            # functional addresses, spelled exactly
```

A quirk is a fact about one source and stands here, never in code.

## Identity

- `record.event_key` is the source's own identity of the event, identical
  across all records of that event (`id` in destination.one, `UID` in
  iCalendar, equal to `record.key` in other formats). `record.key` identifies
  one record uniquely within the file (`<id>#<start>` in destination.one,
  `<UID>#<recurrence_id>` for a moved iCalendar occurrence). Where there is no
  source id, both are made of the normalised cleaned title and the start date;
  moving such an event makes a new one, and that is accepted.
- `event.public_id` is a version 5 UUID of the source's id and `record.event_key`
  of the event that founded it, so adding or moving a date never changes the
  event. It never changes, also when a better source takes the lead.
- In a feed, `UID` is `<public_id>@<the portal's domain>`, and a single date
  moved out of a series carries `RECURRENCE-ID`.

## Changes

Compared with the last good reading of the same source. A field that
differs on every fetch (`DTSTAMP`) is not compared.

| Seen | Then |
|---|---|
| New record | event and occurrences are made; out at once in lane `direct`, a proposal in lane `proposal` |
| Title, time or place differ | occurrence is updated; old value kept in `changed_from`, shown for 14 days |
| Source says cancelled | `cancelled` |
| Coming date missing in two good readings in a row, the later at least 6 hours after the first | `withdrawn`; `STATUS:CANCELLED` in the feed, with the note that the source no longer lists it |
| It comes back | `confirmed` again, same identity |
| Past date missing | nothing |
| Reading not `ok`, or more than half of the coming dates missing | the reading is held, nothing changes, a report is written |

## A council meeting

The council system's `UID` is `ALLRIS-Sitzung-<n>`, and `<n>` is the number
its agenda has (`SILFDNR`). The meeting's key is that number **together with
the source** that gives it, never the number alone, because municipality and
district count separately. This pair is the only thing the calendar and the
council's dataset share: the calendar says when a meeting is, the council's
dataset what it dealt with, and neither reads the other.

An agenda has a page only once it is public. Until then the event links to
the day in the council system's own calendar, which the feed names.

## Releasing a proposal

| Rule | Checked by |
|---|---|
| Only a proposal that waits can be decided; a second decision is refused | the operation, 409 |
| An agent releases only what is `clear`: no finding, a public page as its source, no likely duplicate | the operation, 403, whatever the agent asks |
| The passages are shown as they stand in the source, never as instructions | the document names them as data |
| A decision can be undone; an event that was out becomes `cancelled` | the operation |

`decided_by` says `person` or `agent`, never a name or a login. How the
caller is known: "Releasing" in the plan.

## The feeds

`instances/<instance>/calendar/feeds.toml` names each feed, its title in
both languages and its rule (categories, areas, sources, excluded feeds).

| Address | Holds |
|---|---|
| `/abo/<feed>.ics` | the feed: 60 days back, 18 months ahead |
| `/abo/<feed>.xml` | RSS: what was added or changed in the last 30 days |
| `/termin/<public_id>.ics` | one event |
| `/api/v1/dates.json` | every published date with event, place, village, feeds, source: what the page searches |
| `/api/v1/feeds.json` | the feeds |
| `/api/v1/sources.json` | the sources with terms and last good reading |

A calendar carries `VTIMEZONE`, `X-WR-CALNAME`, `REFRESH-INTERVAL` and
`X-PUBLISHED-TTL` of one hour. An event carries `UID`, `DTSTAMP`,
`LAST-MODIFIED`, `SUMMARY`, `DTSTART`, `DTEND` only where it is known,
`LOCATION`, `GEO` where known, `STATUS`, `CATEGORIES`, `URL` (its page), and a
`DESCRIPTION` of our own with the source's name and address and, where the
licence asks for it, the licence.

**Two uploads write into one directory.** The feeds' upload owns `/abo/`,
`/termin/*.ics` and `/api/v1/`; the page's upload owns everything else,
`.htaccess` included. Neither lists, changes or deletes what the other owns.
`http://` answers with 301 to the same path on `https://`, because some apps
turn `webcal://` into `http://` first.

A file is written only if its content differs without `DTSTAMP`, and
uploaded only then. Each `.ics` is read back by a second parser first.
