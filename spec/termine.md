# Calendar store and publishing contract (`termine`)

Active contract implemented by `packages/termine`, promoted from
[spec/draft/termine/README.md](draft/termine/README.md). Database table
declarations live in [spec/tables/](tables/), the neutral feed reading in
[spec/readings/event_feeds.md](readings/event_feeds.md), the public file API in
[spec/api/termine.openapi.yaml](api/termine.openapi.yaml), and the release file
layout in [spec/release/termine/README.md](release/termine/README.md).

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
note = "..."                     # internal operator note (never published)
note_de = "..."                  # German reader terms shown in sources.json (required when [release] is set)
note_en = "..."                  # English reader terms shown in sources.json (required when [release] is set)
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
  event. Each source keeps its own event row and its own lasting `public_id`;
  it never changes. When two sources report the same event, the subordinate
  event sets `termine.event.joined_into` to the leading event: shown is the
  leading event with its own `public_id`, and the joined event's `public_id`
  serves as an address leading to it.
- `termine.event_record.leads` and `matched_by` apply within one source only
  (linking master, interval and override records of that source to its event).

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

## Places and categories

Both files under `instances/<instance>/calendar/` are optional; without them
the calendar runs without place lookup or category rules.

### `places.toml`

`instances/<instance>/calendar/places.toml` declares known venues loaded into
`termine.place`:

```toml
[[place]]
slug = "rathaus"
name = "Rathaus"
aliases = ["Rathaus, Bahnhofstr. 1"]   # optional; compared after normalising
address = "Bahnhofstr. 1, 99999 Neubach" # optional
area = "altbach"                       # exactly one of: area, outside = true, area_open = true
```

Validation refuses any unknown key, duplicate `slug`, spelling colliding
between two places after normalising, invalid `area`/`outside`/`area_open`
combination (must be exactly one of `area`, `outside = true`, or
`area_open = true`), or an `area` not known in `core.area`, naming both the
file and the entry. Where the file exists, `match` first validates that `[area]` and any localities
declared under `[[area.localities]]` in `instance.toml` do not conflict with
existing `core.area` rows (on both live runs and `--dry-run`, naming
`instance.toml` and the entry on conflict) and seeds missing localities into
`core.area` and `core.area_relation` (idempotently; skipped without writes on
`--dry-run`).
`match` inserts or updates declared places in `termine.place` with
`declared = true` and never deletes existing `termine.place` rows; rows no
longer declared in `places.toml` are marked `declared = false` so lookups
without the instance files ignore them. A place with `area_open = true` is
stored with `area_id = NULL` and `outside = false` and reported until its
village is established.

A date's printed `location_text` decides its place under one shared rule used
by `match`'s report, `status`, and `termine.get_occurrence_places`:
- empty printed text gives the event's place;
- when `event.place_id` is protected in `event.corrected`, text equal after
  normalising to the event's leading printed place gives the event's place;
- text matching a declared (`declared = true`) place's `name` or `aliases`
  strictly by equality after normalising gives that place (the event's place or
  another declared place; no substring or partial guessing);
- anything else is `not_found` (`place_id = NULL`, keeps its `printed_text`, no
  village, and is reported with its count of coming dates).

An event receives the place shared by most of its dates that print one
(`event.place_id`); an event without a source record keeps the place it has. A
single date at another declared place carries its own `occurrence.place_id`.
Because a single date at an unmatched venue also stores
`occurrence.place_id = NULL`, `termine.get_occurrence_places` returns per
occurrence its resolved `place_id`, its `printed_text`, and `not_found = true`
when that date's printed venue is unknown so `te-publish` never displays the
event's venue or village in its place.

### `categories.toml`

`instances/<instance>/calendar/categories.toml` declares the instance's
categories and optional ordered mapping rules from a source's own
`categories_text`:

```toml
[[category]]
slug = "kirche"
name = { de = "Kirche", en = "Church" }

[[rule]]                               # optional, evaluated in file order
match = "Gottesdienste"                # compared after normalising
category = "kirche"
```

Validation refuses unknown keys, duplicate category slugs, and any rule or
source `default_category` naming an undeclared category. The first matching
`[[rule]]` entry in file order wins; otherwise the source's `default_category`
applies. Neither place matching nor category mapping ever overwrites a field
listed in `termine.event.corrected`.

## Normalising and matching across sources

Title normalisation (`normalize_title`) and place normalisation
(`normalize_place`) apply Unicode NFC, unify dash variants to `-`, unify quote
variants to `"` or `'`, collapse whitespace runs to one space, case-fold, and
strip non-bracket punctuation at both ends without dropping words, numbers or
brackets.

- **Certain join (`joined_into`):** two events of different sources whose
  normalised titles are equal, whose place is the same (same `place_id`; when
  both lack one, equal non-empty normalised `location_text`), and where every
  coming date of the joined event matches a date of the leading event (same
  day and same start, compared with the leader's present day/time or its
  `original_*` slot, whatever the date's status; two date-only occurrences on
  the same day match, timed vs date-only do not). A new join requires at least
  one coming date.
- **Never joined:** an event into another of the same source, or two council
  meetings (`council_meeting` set or keys of the form `ALLRIS-Sitzung-<n>`),
  whether directly or under a shared third-party leader. Two events of one
  source may join the same leader: single dates of a series that another source
  lists as one.
- **A single date elsewhere:** the place compared is the event's. Where the
  leader holds one date of a series at another venue, a source that still lists
  the usual one joins all the same, as it does when the leader moved the time;
  shown is what the leader says.
- **Who leads:** lowest `rank`, then `source_id`, then `event_key`. An event
  whose coming dates are all `withdrawn` does not lead while another could; an
  event cancelled by its source does. Candidates are compared with leaders
  only, in that order, joining the first leader that fits; the result is
  independent of loading order and never chains (`joined_into` never points to
  itself or to a joined event).
- **Existing joins:** a join whose events have no coming date any more stays as
  it is. A past event joined into a still-active leader stays with that leader
  while title and place still match, and follows the leader if the leader joins
  a better source that also covers its dates. Any previous join that is cleared
  to `NULL` or replaced by another leader is reported as undone.
- **Likely duplicates (reported, not stored):** shown events of different
  sources (not two council systems) sharing a coming day where either the
  place is the same and start or title differs; or title and start match and
  one side has no place (or has only an unresolved printed place while the
  other has a declared `place_id`); or everything matches the certain-join rule
  except the other event has a coming date the leader lacks. A pair that would
  meet the certain-join rule but is refused because a third-party leader
  already holds another council meeting is also listed with its own reason;
  two events of one source and two council meetings compared with each other
  alone stay unlisted.
- **Commands and `updated_at`:** `python -m termine match --instance <path>`
  runs place sync, place/category assignment and cross-source matching in one
  transaction (`--dry-run` changes nothing and prints the same report;
  `--as-of` only judges which dates are coming, `updated_at` gets the real time).
  `python -m termine load` runs `match` at its end unless `--no-match` is
  passed, using the newest `fetched_at` among applied readings (ignoring held
  readings). Repeating `match` changes nothing, `updated_at` included; only a
  reader-visible change (place, category, join made or undone — on the leading
  event as well) updates `termine.event.updated_at`, and neither `load` nor
  `match` ever moves `termine.event.updated_at` backwards. `status` reports the number of shown events, joined events,
  and places not found.


## The feeds and publishing

### `feeds.toml`

`instances/<instance>/calendar/feeds.toml` names every feed, its group, its
title and description in both languages, and its inclusion/exclusion rules:

```toml
[[feed]]
slug = "alles"
group = "all"                    # all | topic | village
title = { de = "Alles in Neubach", en = "All in Neubach" }
description = { de = "...", en = "..." }
exclude_feeds = ["kreistag"]     # optional; evaluated in topological order (cycles refused)

[[feed]]
slug = "rathaus"
group = "topic"
title = { de = "Rathaus und Politik", en = "Town hall and politics" }
description = { de = "...", en = "..." }
categories = ["rathaus"]         # optional; slugs from categories.toml

[[feed]]
slug = "altbach"
group = "village"
title = { de = "Altbach", en = "Altbach" }
description = { de = "...", en = "..." }
areas = ["altbach"]              # optional; village slugs from instance.toml [[area.localities]]
sources = []                     # optional; source ids from calendar/sources/*.toml
```

Validation refuses unknown keys, duplicate slugs, invalid slugs or groups,
missing German/English titles or descriptions, references to undeclared
categories, areas, sources or feeds, self-exclusion, cycles in
`exclude_feeds`, and any source whose `feeds` list contains no feed able to
match its `default_category`. A feed matches an occurrence when every
non-empty positive selector (`categories`, `areas`, `sources`) matches (or all
occurrences when none is set), no feed listed in `exclude_feeds` matches, and
— for `group = "all"` feeds — the source's own `feeds` declaration lists that
feed's slug (so a district source with `feeds = ["kreistag"]` never enters
`alles` even if a category rule reclassifies one of its items).

### Release gating and `published.termine_*`

- Only sources carrying a `[release]` table in their declaration are published;
  without `[release]`, nothing of the source reaches `published.source`,
  `published.termine_*`, any generated file or any count. Taking `[release]`
  back removes the source's rows on the next release and removes its managed
  files on the next upload.
- Releases write `published.termine_date`, `published.termine_feed`,
  `published.termine_source`, `published.termine_redirect` and
  `published.termine_feed_tombstone` through `malenter.release` under
  `malenter_release`; the read API, `malenter.freeze`, and feed publishing read
  exclusively from `published.*` under `malenter_api` rights and never touch
  `termine.*`.

### Published files

| Address | Holds |
|---|---|
| `/abo/<feed>.ics` | the feed: 60 days back, 18 months ahead |
| `/abo/<feed>.xml` | RSS 2.0: what was added or changed in the last 30 days |
| `/termin/<public_id>.ics` | one event with all its published dates (for a joined event's `public_id`, holds the shown event's dates under their own `UID`) |
| `/api/v1/dates.json` | every published date with event, place, village, feeds, source, further sources, change, licence and optional `redirects` pairs |
| `/api/v1/feeds.json` | the feeds with upcoming counts |
| `/api/v1/sources.json` | the released sources with terms, last good reading, staleness and upcoming counts |

JSON files are validated against [spec/api/termine.openapi.yaml](api/termine.openapi.yaml).

### iCalendar format, identity, places, joins and licences

- **Calendar header:** `VTIMEZONE` (for the instance timezone, default
  `Europe/Berlin`), `X-WR-CALNAME`, `REFRESH-INTERVAL;VALUE=DURATION:PT1H`, and
  `X-PUBLISHED-TTL:PT1H`. Long lines are folded by UTF-8 bytes (max 75 octets
  per physical line, never splitting a multi-byte character), with CRLF line
  endings and RFC 5545 text escaping.
- **Identity and updates:** every date carries a `UID` of its own,
  `<public_id>-<slot>@<portal domain>`: the event, and the slot its source first
  listed the date under (`20270401T190000`, or `20270401` for a date without a
  time). The domain comes from `[portals.termine].site`. Series are unfolded, so
  no `VEVENT` carries `RRULE` or `RECURRENCE-ID`. **Why:** dates that share a
  `UID` need a master with a rule; without one, several calendar programs drop
  them or show the first alone. A moved date keeps its slot, therefore its
  `UID`, and increments `SEQUENCE`; a date does not change when its event gains
  a second one. A `withdrawn` date goes out as `STATUS:CANCELLED` with a higher
  `SEQUENCE` and a note in `DESCRIPTION` that the source no longer lists it.
- **New to a subscriber:** a date that is published for the first time, or again
  after a join was undone, is as new as the release, however long ago its source
  changed it (`LAST-MODIFIED`, RSS). A series that reaches the far edge of the
  feed's window is no news.
- **Properties:** `DTSTAMP`, `LAST-MODIFIED`, `SEQUENCE`, `SUMMARY`, `DTSTART`,
  `DTEND` only where known (exclusive `+1 day` for multi-day `VALUE=DATE`),
  `LOCATION`, `GEO` where known, `STATUS`, `CATEGORIES`, `URL` (the event's
  portal page `/termin/<public_id>/`; a council meeting links to its
  `source.url` in the council system because agenda-publication status is not
  yet tracked by the calendar dataset), and a bilingual `DESCRIPTION` of our
  own naming the source and address, every joined source with its name and
  address, and the licence where required.
- **Places:** every date's place comes solely from `termine.get_occurrence_places`.
  A `not_found` result emits the printed text as `LOCATION` and as `place.name`
  in `dates.json`, with no address, no village, no `GEO`, no village-feed
  membership, and never the event's place.
- **Joined events:** an event with `joined_into` is never published as an entry
  of its own in any feed or JSON list. The shown event names every joined
  released source with its name and address in `dates.json` (`further_sources`)
  and in `DESCRIPTION`. The joined event's `public_id` stays an address:
  `/termin/<joined public_id>.ics` holds the shown event's dates under their
  own `UID`, and `dates.json` includes the optional `redirects` pair
  `{"from": "<joined public_id>", "to": "<shown public_id>"}`. When a
  previously published occurrence disappears from a feed because its event was
  joined, it goes out in that feed as `STATUS:CANCELLED` with a higher
  `SEQUENCE` for as long as its date remains inside the feed's window,
  **unless** the shown event is present in that same feed with the same start
  (in which case the duplicate cancellation is suppressed). Undoing a join
  publishes both events again under their own `public_id` with a higher
  `SEQUENCE` than the cancellation so subscribers revive the existing entry
  rather than seeing a duplicate.
- **Licences:** every event whose row or source carries an explicit licence
  keeps that licence on the row and in `DESCRIPTION` / RSS whenever attribution
  or share-alike applies. A row under `CC-BY-SA-4.0` or `CC-BY-NC-ND-4.0`
  never receives the dataset's licence (`CC-BY-4.0`).

### Verification and upload

- **Second independent parser:** before any file of a publish run is written or
  uploaded, every `.ics` file is read back by an independent iCalendar parser
  and compared against the expected events (count, `UID`,
  start, end, status, summary, description, location, sequence). A single
  difference aborts the run and hands on no file.
- **Change detection:** a file is written and uploaded only if its content
  differs without `DTSTAMP` (for `.ics`) or without `written_at` (for `.json`);
  a second run without changes writes and uploads nothing.
- **Two uploads write into one directory:** the feeds' upload owns `/abo/`,
  `/termin/*.ics` and `/api/v1/`; the page's upload owns everything else,
  `.htaccess` included. Uploads write whole files under a temporary name and
  rename atomically, refuse symlinks within owned paths, never touch paths
  outside the owned prefixes, and never delete any file that this program did
  not previously write. What it wrote before is what the target's own state
  file (`--state`) names, written before the first file goes out and again at
  the end, so an interrupted run is known too. Without a state file it is
  derived from every other `published.termine_*` release of the same
  municipality, not from the last alone: a release whose publish run was
  skipped or aborted leaves older files on the target. A retracted source or a
  removed feed therefore loses its files on the next upload that succeeds.
  The web host answers
  `http://` with 301 to the same path on `https://`, because some apps turn
  `webcal://` into `http://` first (a hosting/web-server rule outside
  `packages/termine`).
