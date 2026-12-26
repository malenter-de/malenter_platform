# Calendar store contract (`termine`)

Active contract implemented by `packages/termine`, promoted from
[spec/draft/termine/README.md](draft/termine/README.md). Database table
declarations live in [spec/tables/](tables/), the neutral feed reading in
[spec/readings/event_feeds.md](readings/event_feeds.md).

## A source's declaration

`instances/<instance>/calendar/sources/<id>.toml` (the declared `id` must
match the filename stem `<id>`):

```toml
id = "kirche"
name = "Ev.-Luth. Kirchengemeinde Malente"
homepage = "https://kirche-malente.de/"
format = "ical"                  # ical | rss | tribe | destination_one | jsonld | page
address = "https://kirche-malente.de/events/?ical=1"
lane = "direct"                  # direct | proposal
every = "6h"
rank = 1                         # 1 organiser, 2 municipality, 3 tourist office, 4 collector
feeds = ["kirche"]               # at least one feed slug
default_category = "kirche"

[terms]
licence = "none stated"          # SPDX identifier, "none stated", or "per-item" (last two map to NULL in core.source.licence)
read_on = 2026-12-25
note = "..."
asked_on = 2027-01-04            # optional
answer = "..."                   # optional; what the publisher replied

[release]                        # required before lane "direct" loads events; omit while awaiting human sign-off
by = "..."
on = 2027-01-05

[rss]                            # optional, only allowed when format = "rss"
title_pattern = "..."            # optional regex with named groups for feeds encoding date/time in item titles

[quirks]                         # each with the reason in a comment
utc_is_local = false             # times labelled UTC that are local
ignore_end = false               # end times that are defaults
empty_page_text = ""             # a page with this text means: no dates now
refusal_texts = []               # a page with one of these means: refused
skip_titles = []
cancelled_prefixes = []          # "ENTFÄLLT - ": off, though the source states no status

[original]                       # may the file itself be kept in public storage?
public = false                   # true only for the exception in AGENTS.md
checked_by_hand_on = 2026-12-25  # required when public = true; omitted when not checked by hand
known_fields = []                # a field not listed here: look again first
allowed_contacts = []            # functional addresses, spelled exactly
```

A quirk is a fact about one source and stands here, never in code. Any
unknown key, unknown format, mismatched filename/`id`, empty `feeds`, or
malformed value fails naming the file. A `lane = "direct"` declaration without
`[release]` validates as pending sign-off, and the loader holds its readings
(`unreleased_direct_source`) until `[release]` is recorded.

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

## Changes

Compared with the last good reading of the same source. A field that
differs on every fetch (`DTSTAMP`) is not compared. Datetime comparisons use
UTC instants so dates in the repeated autumn DST hour stay idempotent.
Missing-state for coming dates is tracked per occurrence
(`termine.occurrence.missing_since`) so sibling records of the same event or
shortened/dropped rules never withdraw a date on its first missing reading.

| Seen | Then |
|---|---|
| New record | event and occurrences are made in lane `direct` (once `[release]` is recorded); deferred without events in lane `proposal` |
| Title, time or place differ | occurrence is updated; old value kept in `changed_from`, shown for 14 days (a second change within 14 days preserves earlier still-recent fields) |
| Source says cancelled | `cancelled` |
| Coming date missing in two good readings in a row, the later at least 6 hours after the first | `withdrawn` |
| It comes back | `confirmed` again, same identity |
| Past date missing | nothing |
| Reading not `ok`, older than the last applied reading, direct source without `[release]`, or at least three and more than half of the coming dates missing | the reading is held, nothing changes, a report is written |
| Date is listed but fails a check | it stays as it was and is reported; it is not missing |
| Date excluded by name (`EXDATE`) | `cancelled` at once; it is not missing |

**A date is found again by the slot the source lists it under** (the day and
time its rule gives, `original_starts_on` and `original_start_time`). One date
moved out of a series keeps its slot. When the whole series shifts, the slots
shift with it; the values before stand in `changed_from`.

**A past date is history.** The same identity on a coming day is a new date of
the event, not the past one moved.

A small source that takes down its only dates is not held; the two readings six
hours apart protect it. Where most dates of a larger one are really gone, a
person says so: `python -m termine load --source <id> --accept-missing`.

A rule that names more than 24 times a day, or repeats within a day, is not
unfolded; the listed date stays.

## A council meeting

The council system's `UID` is `ALLRIS-Sitzung-<n>`, and `<n>` is the number
its agenda has (`SILFDNR`). The meeting's key is that number **together with
the source** that gives it, never the number alone, because municipality and
district count separately. This pair is the only thing the calendar and the
council's dataset share: the calendar says when a meeting is, the council's
dataset what it dealt with, and neither reads the other.
