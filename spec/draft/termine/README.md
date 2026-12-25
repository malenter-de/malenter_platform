# Draft: the contract of the calendar

> **Status: TO-BE, draft of 2026-12-25.** No code follows it and no test
> reads it. The table tests read `spec/tables/*.yaml` only; a declaration
> moves there in the commit of the migration that creates it. What has moved
> is deleted here, and the folder goes with the last one. What it is for:
> [calendar.md](../../../docs/ideas/calendar.md). The OpenAPI document is
> written when Kyell has answered its nine questions, because the feeds and
> the answers depend on them.

| Path | Holds |
|---|---|
| `tables/termine.*.yaml` | The internal schema |
| `tables/intake.termine_proposal.yaml` | Work that waits for a person |
| this file | The reading a reader hands over, a source's declaration, identity, changes, the feeds, the files |

## The reading

What `event_feeds` returns for one fetch. Every format fills the same form;
it is plain data and can be written as JSON.

| Field | Meaning |
|---|---|
| `fetched_at`, `address`, `sha256` | Of the file as it came |
| `state` | `ok`, `empty` (a valid calendar without dates), `not_a_calendar`, `refused`, `unreachable` |
| `records[]` | One per event of the source |
| `records[].key` | The source's own key; where it has none, built as "Identity" says |
| `records[].title`, `location_text`, `url`, `categories_text[]` | As printed, white space aside |
| `records[].start`, `end` | Local time with its zone, or a date alone; `end` is null when the source gives none |
| `records[].rule`, `dates[]` | The repetition as RFC 5545 rule, or the listed dates |
| `records[].status` | `confirmed`, `cancelled`, `tentative`, `unstated` |
| `records[].licence` | Where the source gives one per event |
| `notes[]` | What the reader saw and could not place |

- **A reader reads and decides nothing:** no village, no category of ours,
  no merging.
- **It returns no description and no contact.** They are not taken over, so
  they are not carried along.
- **`empty` and `not_a_calendar` are different answers.** Which of them is
  normal for a source stands in its declaration.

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

[release]                        # without it nothing of this source goes out
by = "..."
on = 2027-01-05

[quirks]                         # each with the reason in a comment
utc_is_local = false             # times labelled UTC that are local
ignore_end = false               # end times that are defaults
not_a_calendar_means_empty = false
skip_titles = []
```

A quirk is a fact about one source and stands here, never in code.

## Identity

- `record.key` is the source's `UID` or id. Where there is none, it is made
  of the normalised title and the start date; moving such an event makes a
  new one, and that is accepted.
- `event.public_id` is a version 5 UUID of the source's id and the key of
  the record that founded the event. It never changes, also when a better
  source takes the lead.
- In a feed, `UID` is `<public_id>@<the portal's domain>`, and a single date
  moved out of a series carries `RECURRENCE-ID`.

## Changes

Compared with the last good reading of the same source. A field that
differs on every fetch (`DTSTAMP`) is not compared.

| Seen | Then |
|---|---|
| New record | event and occurrences are made; out at once in lane `direct` |
| Title, time or place differ | occurrence is updated; old value kept in `changed_from`, shown for 14 days |
| Source says cancelled | `cancelled` |
| Coming date missing in two good readings in a row, the later at least 6 hours after the first | `withdrawn`; `STATUS:CANCELLED` in the feed, with the note that the source no longer lists it |
| It comes back | `confirmed` again, same identity |
| Past date missing | nothing |
| Reading not `ok`, or more than half of the coming dates missing | the reading is held, nothing changes, a report is written |

## The feeds

`instances/<instance>/calendar/feeds.toml` names each feed, its title in
both languages and its rule (categories, areas, sources, excluded feeds).

| Address | Holds |
|---|---|
| `/abo/<feed>.ics` | the feed: 60 days back, 18 months ahead |
| `/abo/<feed>.xml` | RSS: what was added or changed in the last 30 days |
| `/termin/<public_id>.ics` | one event |
| `/api/dates.json` | every published date with event, place, village, feeds, source: what the page searches |
| `/api/feeds.json` | the feeds |
| `/api/sources.json` | the sources with terms and last good reading |

A calendar carries `VTIMEZONE`, `X-WR-CALNAME`, `REFRESH-INTERVAL` and
`X-PUBLISHED-TTL` of one hour. An event carries `UID`, `DTSTAMP`,
`LAST-MODIFIED`, `SUMMARY`, `DTSTART`, `DTEND` only where it is known,
`LOCATION`, `GEO` where known, `STATUS`, `CATEGORIES`, `URL` (its page), and a
`DESCRIPTION` of our own with the source's name and address and, where the
licence asks for it, the licence.

A file is written only if its content differs without `DTSTAMP`, and
uploaded only then. Each `.ics` is read back by a second parser first.
