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
texts = false                    # optional, default false; take over plain description texts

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
midnight_is_untimed = false      # a start at 0:00 that means: no time given
empty_page_text = ""             # a page with this text means: no dates now
refusal_texts = []               # a page with one of these means: refused
skip_titles = []                 # whole titles that are no dates of this calendar, compared without case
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
| Description text differs (`texts = true`) | `termine.source_record.text`, `termine.event.text` and `termine.event.text_updated_at` (`.ics` `LAST-MODIFIED`) are updated; `SEQUENCE`, `changed_from` ("Geändert"), and RSS `pubDate`/membership are not affected (including on the first load with texts) |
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

## Places, categories and tags

All three files under `instances/<instance>/calendar/` are optional; without
them the calendar runs without place lookup, category rules or tags.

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

### `tags.toml`

`instances/<instance>/calendar/tags.toml` declares the instance's ordered topic
tags and fixed rules that assign zero, one or several tags to an event:

```toml
[[tag]]
slug = "musik"
name = { de = "Musik", en = "Music" }
source_categories = ["Live Musik"]     # optional; equal after normalisation
title_words = ["konzert"]              # optional; whole word or several in a row
title_parts = ["musik", "konzert"]     # optional; piece within a word (>= 4 letters)
categories = []                        # optional; slugs from categories.toml
not_title = ["ausschuss"]              # optional; words or parts keeping this tag away
```

Validation refuses unknown keys, duplicate or malformed tag slugs, missing
German/English names, empty/blank rule strings, `title_parts` entries with
fewer than four letters or whitespace/multiple tokens, and `categories` entries
naming a category not declared in `categories.toml` (when `categories.toml` is
present), naming both the file and the entry.

A tag applies when at least one positive rule (`source_categories`,
`title_words`, `title_parts` or `categories`) hits and no `not_title` entry
hits. Case, umlauts (`ä`/`ae`, `ö`/`oe`, `ü`/`ue`, `ß`/`ss`), combining
diacritics and typographic quotes make no difference; matching runs in linear
time over the title. Assigned tags are stored on `termine.event.tags` in
`tags.toml` order. Without `tags.toml`, nothing receives tags from rules.

Joined events carry the union of the tags of all their sources together, in
`tags.toml` order. A person's editorial correction can set `termine.event.tags`
(`corrections.py`, recording `"tags"` in `termine.event.corrected`), and wins
over the rules and joined-source tag union. Tag computation runs during `match`
(after category assignment and cross-source joining). Only slugs declared in
`tags.toml` (and therefore present in `published.termine_tag`) are released
into `published.termine_date.tags`, `dates.json` and `.ics` `CATEGORIES`; an
editorial slug that `tags.toml` no longer declares (or when `tags.toml` is
absent) stays on `termine.event` until cleared and is omitted from published
outputs and portal displays so no tag is ever shown without a declared name. A
change of tags alone is
not a reader-visible event change: `termine.event.updated_at`, `.ics`
`LAST-MODIFIED`, `SEQUENCE`, `changed_from` and RSS `pubDate`/membership stay
unchanged. `match`'s report and the end-of-round report count shown events with
and without tags and hits per tag, never event titles.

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
regular = true                   # optional boolean, default true; false leaves regular events out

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
missing German/English titles or descriptions, non-boolean `regular`,
references to undeclared categories, areas, sources or feeds, self-exclusion,
cycles in `exclude_feeds`, and any source whose `feeds` list contains no feed
able to match its `default_category`. A feed matches an occurrence when every
non-empty positive selector (`categories`, `areas`, `sources`) matches (or all
occurrences when none is set), `regular = false` is not violated by a regular
event, no feed listed in `exclude_feeds` matches, and
— for `group = "all"` feeds — the source's own `feeds` declaration lists that
feed's slug (so a district source with `feeds = ["kreistag"]` never enters
`alles` even if a category rule reclassifies one of its items).

### Regular events

An event is **regular** when the shown event has at least `8` active distinct
local days (`REGULAR_MIN_DATES = 8`) in the database — past dates the database
still knows included, `withdrawn` and `cancelled` dates excluded, two dates on
one day counted as one day — and the median distance between consecutive active
days is at most `8` days (`REGULAR_MAX_MEDIAN_GAP_DAYS = 8`). Counting past
dates keeps a series regular until its last date so it does not spill into the
main list during its final weeks; fortnightly courses, monthly evenings and
single dates are not regular. Joined events are judged by the shown event.

The flag is computed during `release`, stored in `published.termine_date.regular`
(the same value on every published date of a shown event, including cancelled
or withdrawn occurrences of a regular event), and emitted in `dates.json` as an
optional boolean `regular` so portals and feeds deployed apart stay compatible.
Becoming or ceasing to be regular is not a reader-visible event change:
`updated_at` and `.ics` `LAST-MODIFIED` stay unchanged on untouched dates. When
an event becomes regular, its dates leave a feed with `regular = false` without
emitting `STATUS:CANCELLED` (they are not cancelled) and keep their `SEQUENCE`
on the remaining feeds. If the event later stops being regular and its dates
return to a feed they had left, the store raises each returning date's
`SEQUENCE` (shared across feeds, since each published date carries one
`SEQUENCE`); dates that were never in that feed before keep their `SEQUENCE`.
The release report counts regular events and their published dates, never
titles.

### Release gating and `published.termine_*`

- Only sources carrying a `[release]` table in their declaration are published;
  without `[release]`, nothing of the source reaches `published.source`,
  `published.termine_*`, any generated file or any count. Taking `[release]`
  back removes the source's rows on the next release and removes its managed
  files on the next upload.
- Releases write `published.termine_date`, `published.termine_feed`,
  `published.termine_source`, `published.termine_redirect`,
  `published.termine_feed_tombstone`, `published.termine_text` and
  `published.termine_tag` through `malenter.release` under `malenter_release`;
  the read API, `malenter.freeze`, and feed publishing read exclusively from
  `published.*` under `malenter_api` rights and never touch `termine.*`. A
  change of `tags.toml` alone leads to a new release in `round`, like a change
  of `feeds.toml`.

### Published files

| Address | Holds |
|---|---|
| `/abo/<feed>.ics` | the feed: 60 days back, 18 months ahead |
| `/abo/<feed>.xml` | RSS 2.0: what was added or changed in the last 30 days |
| `/termin/<public_id>.ics` | one event with all its published dates (for a joined event's `public_id`, holds the shown event's dates under their own `UID`) |
| `/api/v1/dates.json` | every published date with event, place, village, feeds, optional `regular`, optional `tags`, source, further sources, change, licence, optional `redirects` pairs, optional per-event `texts` entries, and optional top-level `tags` list |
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
- **A date that changes its feeds, not its content:** entering a feed that the
  previous release already had makes the date news in it (`updated_at` is
  renewed). Entering a feed that release did not have does not: a new feed holds
  its dates from the first file on, its RSS only those that changed in the last
  30 days anyway, and nothing moves in the feeds beside it. A date that comes back to a feed it once stood in raises
  its `SEQUENCE`, whatever took it out, because a calendar client may still
  hold it as cancelled.
- **Properties:** `DTSTAMP`, `LAST-MODIFIED`, `SEQUENCE`, `SUMMARY`, `DTSTART`,
  `DTEND` only where known (exclusive `+1 day` for multi-day `VALUE=DATE`),
  `LOCATION`, `GEO` where known, `STATUS`, `CATEGORIES` (holding the event's
  category and the German names of its tags, in `tags.toml` order), `URL` (the event's
  portal page `/termin/<public_id>/`; a council meeting links to its
  `source.url` in the council system because agenda-publication status is not
  yet tracked by the calendar dataset), and `DESCRIPTION` carrying the event's
  plain text (where present) before our own bilingual lines naming the source
  and address, every joined source with its name and address, details link, and
  the licence where required. RSS items likewise include the event's plain text
  before our own lines (source, details, licence), and every rendered RSS file
  is parsed back as XML before publishing.
- **Description texts (`texts` and `-ND` licences):** when a source sets
  `texts = false` (the default), its record text enters neither the database
  nor `content_sha256`. When `texts = true`, the plain text is stored on
  `termine.source_record` and `termine.event` and published once per shown
  event in `published.termine_text` and the optional top-level `texts` list of
  `dates.json` (`{event, text, source, licence, may_excerpt}`). A joined event
  shows the leading source's text; if it has none, the text of the first
  further released source that has one, naming that source and its record
  licence. **A text under a no-derivatives licence (`-ND`, in any spelling or
  Creative Commons URL) or any stated licence that is not recognised fails
  closed and is shown whole and unchanged or not at all:** if a contact was
  taken out (`contact_removed`) or the text was cut (`text_truncated`), it is
  left out, and `may_excerpt` is `false` so list views omit the excerpt while
  the event page prints it whole; turning HTML or white space into plain text
  is no change in this sense. A change of the text alone (the first load
  included) updates `text_updated_at` and `.ics` `LAST-MODIFIED`, raises
  `SEQUENCE` for nobody, never triggers `"Geändert"`, and brings no date into
  RSS feeds or changes any RSS `pubDate`.
- **Places:** every date's place comes solely from `termine.get_occurrence_places`.
  A `not_found` result emits the printed text as `LOCATION` and as `place.name`
  in `dates.json`, with no address, no village, no `GEO`, no village-feed
  membership, and never the event's place. **Who holds a date
  decides, not where it is:** a date at a place declared `outside = true` is
  published with `place.outside` where the source is an organiser's or an
  authority's own calendar (`rank` 1 or 2), such as a club's outing, and is not
  published where a tourist office or a collector lists it (`rank` 3 or 4). An
  unknown place is shown and reported until `places.toml` names it.
- **Titles left out:** an event whose title stands in its source's
  `skip_titles` is not published from the next release on, though it was read
  before, and does not go out as cancelled.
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
  never receives the dataset's licence (`CC-BY-4.0`). A text without a stated
  licence (`texts[].licence` is `null`) is not covered by the dataset's licence
  either: the event page says so beside the text's source.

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

## Fetching, reading and one round

### Fetch settings (`calendar/fetch.toml`)

`instances/<instance>/calendar/fetch.toml` holds the neutral fetch settings for
an instance's calendar sources:

```toml
user_agent = "Mozilla/5.0 (compatible; source-watcher/1.0)"
timeout_seconds = 30.0          # optional; per-request timeout
max_bytes = 10485760            # optional; streaming response size cap (10 MiB)
delay_seconds = 1.0             # optional; pause between consecutive requests to the same host
max_redirects = 5               # optional; maximum redirect hops within https + declared host
initial_backoff_seconds = 3600  # optional; first refusal pause (1 hour)
max_backoff_seconds = 86400     # optional; maximum refusal pause (1 day)
readings_address = "https://.../releases/download/termine-readings/"  # optional; https folder URL
```

`user_agent` is required, must be neutral (no URL, e-mail address, control
character, person, or project/municipality name), and unknown keys are refused
naming the file. When set, `readings_address` must be an `https://` folder URL
ending with `/` (no credentials, query or fragment); without it, sources with
`original.public = true` stay left out in `round`.

### Fetch step (`python -m termine fetch`)

Fetch opens no database and holds no upload login. For each declared source in
`calendar/sources/*.toml`:

- **Left out:** by default, a source without `[release]`, with `format = "page"`,
  or with `original.public = true` is not fetched; the report names each left-out
  source and why. Passing `--collected-only` inverts the `original.public`
  filter so only released, non-`page` sources with `original.public = true` are
  fetched from their declared addresses (leaving every other source out). An
  optional `--report <path>` writes a privacy-safe JSON summary of the fetch
  outcomes (source ids, actions, states, HTTP statuses, timestamp).
- **Cadence (`every`):** a source whose last attempt in the fetch state is
  newer than `now - every` (allowing a default timer-jitter grace window of up
  to 60 seconds, capped at 10% of `every`, or an explicit `--grace-seconds`
  capped at 25% of `every`) is not asked.
- **Transport:** requests run strictly over IPv4 with the configured neutral
  `User-Agent`, one request per host at a time, with ASCII `If-None-Match`
  (`ETag`) and `If-Modified-Since` (`Last-Modified`) sent only when the
  source's declared `address` matches the stored address and the cached payload
  file on disk still matches its recorded SHA-256, a total wall-clock time
  limit across connect, TLS handshake, response headers, redirects, and body
  reads, a streaming size limit, and redirects followed only when the target is
  well-formed and stays on `https://` and on the source's declared host and
  port (a malformed `Location` or unexpected per-source header/transport error
  marks only that source `unreachable`). Non-ASCII validator headers are
  dropped and `Retry-After` parses ASCII decimal digits or HTTP dates only.
- **Refusal and host backoff:** HTTP status decides first: an HTTP refusal
  status (`401`, `403`, `429`, `451`, or `503` with `Retry-After`) ends every
  further request to that host in the round and doubles its pause before
  reading the body, whatever happens to the body; a slow or broken body on any
  other status preserves that HTTP status in the outcome. A response body
  matching any string in the source's `[quirks].refusal_texts` via
  `event_feeds.has_refusal_marker` (`decode_for_scan`, collapsing whitespace
  and resolving HTML/JSON escapes) likewise ends every further request to that
  host in the round and doubles its pause up to one day (`86400` seconds). The
  pause is persisted in the fetch state and outlives the round; a clean `200`
  (without refusal text) or `304` clears the host's backoff.
- **Output:** each fetched source writes `<id>.fetch.json` (timestamp, address,
  SHA-256, state, HTTP status, `ETag`, `Last-Modified`, and saved file name
  when a payload was written) and its raw payload file (`<id>.ics`, `<id>.rss`,
  `<id>.json`, or `<id>.html`) into the output folder. On `304 Not Modified`,
  the verified cached payload is materialized into the output folder so the
  reading step can re-read it with the new timestamp.

### Sandboxed reading (`python -m termine read`)

Every fetched payload with `state = "ok"` — and every `state = "not_modified"`
record whose verified cached payload was materialized — is read through
`malenter.intake` (registered kinds `ical`, `rss`, `json`, and `html`, each
validated via the shared text checks of `malenter._intake_text` with per-kind
size limits and leading-byte checks, refusing `<!DOCTYPE` and `<!ENTITY` in RSS
in any spelling or encoding) and `malenter.sandbox.run_reader_in_sandbox`
targeting `event_feeds.reader:read_file` with the source's `[quirks]` and
`[rss]` settings. When a source declares `[quirks].empty_page_text` and the
primary format intake rejects an HTML empty notice, the reader re-checks that
file through `malenter.intake` (`kind = "html"`) and the sandbox so
`event_feeds` can classify it as `empty`. Re-reading on `304` ensures a `304`
counts as a fresh reading (keeping the source non-stale and completing 6-hour
withdrawals) and retries files that were previously `unreadable`. A file that
fails intake or reading produces a held `unreadable` reading so the loader
keeps the last good dates and reports the source. A missing or unusable `bwrap`
sandbox aborts the `read` step.

### FTPS upload and first-upload check

- **FTPS (`FtpsUploader`):** implements `termine.upload.FileUploader` over
  explicit FTPS (`AUTH TLS`, `PBSZ 0`, `PROT P`), verifying both certificate
  and hostname and encrypting the data channel, reusing one connection per run.
  Any path rejected by `is_owned_feed_path` raises `UploadScopeError` before a
  connection is opened. Writes go whole to a deterministic sibling temporary
  file (`.<name>.tmp`) and rename atomically, so a recovery run leaves no
  temporary files behind. Host, user and password come from settings by name;
  the password never appears in CLI arguments, logs, or error messages.
- **First upload:** before the first verified upload to a portal, the uploader
  checks that `http://` on the portal answers with HTTP `301` to the exact same
  path on `https://`, and that a probe `.ics` on `https://` is served with HTTP
  `200` and media type `text/calendar` (using a fixed owned temporary path
  `abo/probe-check.ics` when the target webspace is still empty, and deleting
  it afterwards). Passing `--first-upload` is allowed until one live upload has
  completed (`last_uploaded_release_id` recorded in `round-state.json`) — dry
  runs and failed upload attempts do not block retrying it — and records that
  the check was skipped. After one live upload has completed, subsequent live
  uploads refuse `--first-upload` and run the portal readiness check (failing
  with exit `16` if the portal is not yet live).

### Scheduled collection job (`python -m termine.collect_job` / `.github/workflows/termine-sources.yml`)

For sources declared with `original.public = true` and `[release]`, a scheduled
workflow on `main` (every three hours and `workflow_dispatch`, one
non-cancelling concurrency group) fetches and reads those sources and publishes
only their validated readings and fetch state. The sources are asked by day
only: GitHub starts a schedule hours late, so job `daytime` looks at the clock,
and a scheduled run that starts outside 04–20 UTC ends there, asking nobody.
The other two jobs:

- **Job `read` (`contents: read`):** loads the previous `fetch-state.json` from
  release `termine-readings` (when present), runs `python -m termine fetch
  --collected-only` (with `--grace-seconds 1800`, a 30-minute jitter grace, capped
  at 25% of `every`, when the schedule started it, so a delayed run does not cause
  the next three-hour slot to be skipped; a run by hand gets none and asks nobody
  before `every` is over) and
  `python -m termine read` inside `bwrap` for sources with
  `original.public = true` and nothing else, and packages only the validated
  readings, cleaned `fetch-state.json` (no runner file paths), and privacy-safe
  run report into a 1-day Actions artifact. **No original leaves the runner** —
  none in an artifact, cache, release, log or summary.
- **Job `store` (`contents: write`, the only job with write permission):**
  validates every reading with the strict `event_feeds` codec, confirms its
  source is declared with `original.public = true` (and `[release]`,
  non-`page`) and that `reading.address` equals the declared `address`, ensures
  the lasting pre-release `termine-readings` (`--prerelease --latest=false`)
  exists, uploads `<source_id>.json` only when `state` is `ok` or `empty`, and
  always uploads `fetch-state.json` (including when a source refused or failed,
  so host backoff pauses and `every` timestamps persist across runs).
- **Exit and summary:** the summary table lists `id`, `state`, `count` and
  `time` (never titles, texts, names or addresses). The job exits `0` when
  every collected source is `ok`, `empty`, `not_due` or `paused`, and `1` when
  any source was newly `refused`, `unreachable`, `unreadable` or
  `not_a_calendar`, after storing `fetch-state.json` and writing the summary.

### Collected readings and per-source isolation in `round`

- **Collecting:** when `readings_address` is set in `calendar/fetch.toml`, the
  round's `fetch` step requests `<readings_address><source_id>.json` for every
  released, non-`page` source with `original.public = true` at most once per
  `every`, with the same `user_agent`, `timeout_seconds`, `max_bytes`,
  `delay_seconds`, `max_redirects` and host refusal backoff. Redirects across
  hosts (such as GitHub release downloads) are followed over `https://` only,
  up to `max_redirects`. Without `readings_address`, these sources stay
  `left_out`.
- **Validation and freshness:** a collected or `--readings` file is loaded only
  if its size is within `max_bytes`, the strict `event_feeds` codec accepts it
  (with valid UTF-8 text, no NUL bytes or lone surrogates, and non-overflowing
  timestamps), its `address` equals the source's declared `address`, and its
  `fetched_at` is not more than 5 minutes in the future (`<= as_of + 5m`). A
  collected reading must additionally be strictly newer than the last `ok` or
  `empty` reading recorded in `termine.run` for that source (an older or equal
  collected reading is reported as `not_newer`, which is no error and changes
  nothing); `--readings` files use `load_reading`'s existing comparison against
  the last applied reading so a manual reading still applies after a failed
  fetch.
- **One bad file holds one source:** a missing (`missing`), damaged
  (`damaged`), oversized (`oversized`), foreign (`foreign` — mismatched
  `address` or undeclared filename/entry in `--readings`), or future-dated
  (`future`) reading, whether collected or passed with `--readings`, holds only
  that source and is reported with its source id and kind; every other source
  proceeds and the round exits `0`. A bad `--readings` file never throws away what
  the round has read or collected of the same source itself, and an entry there
  that is no `.json` file holds nothing.

### One round (`python -m termine round` / `just termine-round`)

Runs the seven steps in order under both an exclusive non-blocking file lock
(`round.lock`) and a session-level PostgreSQL advisory lock keyed by the
municipality's `ars`: `fetch`, `read`, `load`, `match`, `release`, `publish`,
`upload`. `--state-dir` (`TERMINE_STATE_DIR`) and `--originals-dir`
(`TERMINE_ORIGINALS_DIR`) are required and have no default under wipeable
`_workspace/`. For live rounds (without `--dry-run`), `TERMINE_FTPS_*`
settings are validated before any step runs (exit `1` naming the missing
variable). Passing `--out` without `--dry-run` is rejected with exit `1` before
opening the database or lock. Pre-built readings in `--readings` are loaded
identically alongside fetched readings. Pending fetch records are persisted
per source as each source finishes fetching (dropping any record whose source
was removed or became left out, reported in one line naming only the source
id), pending release markers are saved before loading any reading (cleared only
when a clean load changes nothing and it was not previously set), and the last
released configuration fingerprint and per-folder `--dry-run` upload markers
are persisted in `round-state.json` so a round interrupted during `fetch` or
after `fetch`, `load`, `match`, or `release` recovers cleanly on the next run.

| Exit code | Meaning |
|---|---|
| `0` | Round completed |
| `1` | Configuration, argument (`--out` without `--dry-run`), or unreachable database error |
| `2` | Another round already holds the file or database lock |
| `10` | Step `fetch` failed |
| `11` | Step `read` failed |
| `12` | Step `load` failed |
| `13` | Step `match` failed |
| `14` | Step `release` failed |
| `15` | Step `publish` failed (build, OpenAPI validation, or `.ics` verification) |
| `16` | Step `upload` failed (first-upload portal check or FTPS upload) |

A failed step stops the round immediately with its name and exit code; nothing
after it runs and the last good published files remain in place. A round with
no changes creates no new release and uploads nothing. `--dry-run` runs every
step except the portal check and FTPS upload and writes the verified bundle
into a local folder, tracked per target folder so a dry run into a new folder
always populates it. The end-of-round report lists every source's state, count
of coming dates, time of the last good reading, whether it was fetched or
collected (`via=fetched` / `via=collected`, or `left_out=<reason>` when left
out), any held bad-reading findings (source id and kind), tag counts (events
with/without tags and hits per tag, never titles), one line for the
release, and one line for the upload; error lines strip PostgreSQL
`DETAIL:`/`Failing row contains` dumps, `.ics` verification payloads, and
arbitrary foreign exception text so no event title, person name,
street/e-mail/URL address, or password appears in the log.
