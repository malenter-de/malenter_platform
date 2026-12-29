# The reading

What `event_feeds` returns for one fetch. Every format fills the same form;
it is plain data and is written to and read from JSON without loss.

## Fields

| Field | Type | Meaning |
|---|---|---|
| `fetched_at` | ISO 8601 datetime with offset | When the file was fetched |
| `address` | string | The address the file came from |
| `sha256` | 64-char lowercase hex string or `null` | SHA-256 of the bytes as fetched (`null` when unreachable without a body) |
| `state` | `"ok"` \| `"empty"` \| `"unreadable"` \| `"not_a_calendar"` \| `"refused"` \| `"unreachable"` | Result of fetching and reading (`empty`: calendar with no events or all events excluded by `skip_titles`; `unreadable`: calendar that lists events, none of which could be read) |
| `complete` | boolean | `false` when the answer says it is one page of several (`total_pages > 1`, a next-page link (in RSS `<atom:link rel="next">`), or an overall count above the number delivered, whether numeric or string), so what stands on later pages is never treated as vanished; `true` otherwise |
| `records[]` | array of objects | One per event (or interval) of the source |
| `records[].key` | string | Unique record identity within the file: in `destination_one` always `<id>#<start>` (for one interval as for many); in `ical` `<UID>` or `<UID>#<recurrence_id>` when `RECURRENCE-ID` is set; otherwise the source's own key or `<normalised cleaned title>\|<YYYY-MM-DD>` |
| `records[].event_key` | string | The source's own identity of the event, identical across all records belonging to the same event (`<id>` in `destination_one`, `<UID>` in `ical`, equal to `key` in all other formats) |
| `records[].title` | string | As printed, HTML entities decoded once, whitespace collapsed and stripped, truncated to 2,000 characters before contact lookup (`text_truncated`), with contacts removed |
| `records[].start` | time or date | Local time with its IANA zone, or a date alone. With `midnight_is_untimed` enabled, a single event (no rule, dates, exceptions or `recurrence_id`) that starts at 0:00 has a date alone and no end time |
| `records[].end` | time, date, or `null` | Local time with its IANA zone, a date alone, or `null` when the source gives none, sets `hideEnd`, or `ignore_end` is enabled; never invented. For whole-day events, `end` is the **inclusive last day** in every format (iCalendar's exclusive `DTEND;VALUE=DATE` is converted). For RSS title patterns, a time-only end earlier than the start rolls over to the next day when the resulting duration is at most 12 hours; otherwise `end` is `null` with `invalid_end`. In every format an end before the start is an error of the source: `end` is `null` with `invalid_end` |
| `records[].location_text` | string or `null` | Venue/address text as printed, HTML entities decoded once, whitespace collapsed, truncated to 2,000 characters before contact lookup (`text_truncated`), with contacts removed |
| `records[].url` | string or `null` | Event `http://` or `https://` URL where given; dropped with `contact_removed` if it holds a mail address or phone number, and with `invalid_url` if it is longer than 2,000 characters |
| `records[].categories_text[]` | array of strings | Category labels as printed, HTML entities decoded once, whitespace collapsed, each truncated to 2,000 characters before contact lookup (`text_truncated`), with contacts removed |
| `records[].rule` | string or `null` | Repetition as an RFC 5545 `RRULE` value (without `RRULE:` prefix); never expanded here. A source series that cannot be represented unambiguously (such as destination.one monthly or yearly by weekday without an ordinal position, or a rule whose parts cannot move with a start converted from UTC, see below) stays `null` with `unsupported_rule` while keeping the record's listed date |
| `records[].dates[]` | array of time or date | Listed additional dates (`RDATE`); never expanded here |
| `records[].exdates[]` | array of time or date | Excluded dates (`EXDATE` or source interval exceptions) |
| `records[].recurrence_id` | time, date, or `null` | `RECURRENCE-ID` identifying a single modified or cancelled occurrence of a series |
| `records[].status` | `"confirmed"` \| `"cancelled"` \| `"tentative"` \| `"unstated"` | Event status as stated or inferred from `cancelled_prefixes` |
| `records[].licence` | string or `null` | Per-event licence where the source gives one |
| `records[].text` | string or `null` (optional on reading back) | Plain description text from iCalendar `DESCRIPTION`, destination.one `texts` (`details` as `text/plain`; else `teaser` as `text/plain`; `text/html` only where no plain form exists, preferring `details` over `teaser`), RSS `<description>`, Tribe `description`, or JSON-LD `description`. HTML is converted to plain text (tags out, entities decoded once, `script` and `style` with their content removed, `p`, `br` and list items turned into line breaks), lines are trimmed, more than one empty line becomes one, contacts are visibly replaced by `[Kontakt: siehe Quelle]` (neighbouring marks collapsed to one, `contact_removed`), and text longer than 5,000 characters is cut at a word boundary with `…` (`text_truncated`). Empty or whitespace-only text is `null`. Optional when decoding JSON so readings written before this field still load as `null` |
| `notes[]` | array of objects | What the reader saw and could not place, stripped, or normalised: `{code, record, field}` |

## Time and date encoding in JSON

Every time or date field (`start`, `end`, `dates[]`, `exdates[]`,
`recurrence_id`) uses one of two lossless JSON forms:

- **Date alone:** `"YYYY-MM-DD"` (a date without a time stays a date; for
  whole-day events `end` is the inclusive last day in every format).
- **Local time with its IANA zone:** `{"at": "YYYY-MM-DDTHH:MM:SS±HH:MM", "zone": "<IANA zone>"}`:
  - A valid IANA zone named in the file is kept; Windows zone names (such as
    `W. Europe Standard Time`) are resolved via the published CLDR table
    shipped by `icalendar`; any other unknown zone produces `unknown_timezone`,
    never a guess.
  - UTC (`Z`, `UTC`, `GMT`, `+0000`, `-0000`) is converted to the zone passed
    in, unless `utc_is_local` is enabled (which also applies when a UTC
    timestamp stands beside a named zone and to `UNTIL`). When the conversion
    of a UTC `DTSTART` (written with `Z`, `TZID=UTC`, or under a UTC calendar
    zone) shifts the calendar day, unindexed `BYDAY` weekdays in `RRULE` shift
    by the same day offset; a rule with an ordinal `BYDAY`, `BYMONTHDAY`,
    `BYYEARDAY`, `BYWEEKNO`, `BYMONTH`, or `BYSETPOS` becomes `null` with
    `unsupported_rule`. `BYHOUR` or `BYMINUTE` beside any converted start does
    too.
  - iCalendar `DURATION` adds days/weeks as calendar days in the event's zone
    and sub-day components as elapsed UTC time (RFC 5545).
  - A non-existent local wall time (spring DST gap) is moved forward as RFC
    5545 specifies, with a `nonexistent_local_time` note.
  - On reading back JSON, an offset that does not match its IANA zone is
    refused.

## Notes

Each entry in `notes[]` has three fields and **never quotes the file**:

- `code`: one of the fixed note codes (`unknown_timezone`,
  `cancelled_prefix_stripped`, `contact_removed`, `text_truncated`,
  `surrogate_replaced`, `encoding_replaced`, `nonexistent_local_time`,
  `extra_rule_ignored`, `unsupported_recurrence_range`, `unsupported_exrule`,
  `unsupported_rule`, `duplicate_property`, `invalid_jsonld_block`,
  `duplicate_key`, `event_skipped_invalid`, `invalid_start`, `invalid_end`,
  `invalid_date`, `invalid_exdate`, `invalid_recurrence_id`, `invalid_rule`,
  `missing_title`, `missing_start`, `invalid_url`, `invalid_status`,
  `date_pattern_no_match`).
- `record`: 0-based integer index of the item/event in the **source** file
  (including for `duplicate_key`), or `null` for a file-level note.
- `field`: one of the fixed field names (`file`, `event`, `key`, `title`,
  `start`, `end`, `dates`, `exdates`, `recurrence_id`, `rule`, `status`,
  `location_text`, `url`, `categories_text`, `licence`, `text`).

## Rules

- **Fetching and reading are two steps.** The fetch hands over the file as it
  came with `fetched_at`, `address`, `sha256` and whether it was refused or
  unreachable; the reader opens files and never the network. A refused or
  unreachable fetch returns that state without opening a file. A `sha256` that
  does not match the bytes is an error.
- **A reader reads and decides nothing:** no village, no category of ours,
  no merging, no series expansion.
- **Contact removal is a safety net over sources maintained for the public,
  not a proof.** Organisers and contact fields are never read.
  In `title`, `location_text`, `categories_text`, and `licence`, text longer
  than 2,000 characters is truncated first (`text_truncated`), then ordinary
  mail addresses (`@`, `(at)`, `[at]`, also with `(dot)`, `[dot]`, `(punkt)`,
  `[punkt]`) and phone numbers — matched via `phonenumbers` (`Leniency.VALID`)
  for the reader's `country` option (default `"DE"`) after masking written
  dates, clock times (`HH:MM`, `HH.MM`), prices (`€`, `EUR`, `Euro`, `Cent`),
  and year-suffixed document numbers
  (`0.../YYYY`), also directly beside another number (a house number, a price,
  a second phone number) when they open with `0`, `+`, `(0`, or `(+`, plus
  local numbers following `Tel`, `Tel.`, `Telefon`, `Telefax`, or `Fax` (excluding
  bare years 1900–2099) — are removed together with their introducing word and
  leftover separators (`contact_removed`). In `text`, the same contact spans are
  visibly replaced by `[Kontakt: siehe Quelle]` (`contact_removed`, with
  neighbouring marks collapsed to one) while keeping dates, times, prices,
  years and paragraph breaks intact. Where an amount beside a currency sign can
  also be the end of a number (`04523 1234 € 5`), it counts as the number: a lost
  price does less harm than a published phone number. `text` is cleaned via two
  distinct paths
  before contact replacement: HTML sources (`destination.one` `text/html`, RSS
  `description`, `tribe`, `jsonld`, or plain sources containing a tag from the
  fixed HTML element list) parse HTML once (decoding entities once, turning
  source newlines into spaces unless the text holds no tag that breaks a line,
  `<br>` into one line break, block/list tags into
  paragraph breaks, and dropping `<script>`/`<style>` with their contents),
  while plain sources (`iCalendar` `DESCRIPTION`, `destination.one` `text/plain`
  without HTML tags) keep their line breaks and literal `<` characters and
  decode only semicolon-terminated entities once. Angle-bracketed HTTP(S) URLs
  and mail addresses are unwrapped rather than dropped so links stay and mail
  addresses leave `[Kontakt: siehe Quelle]` with `contact_removed`. After
  decoding, any tag of the fixed HTML element list is stripped until a fixed
  point (no pass cap), XML 1.0 forbidden characters (`U+FFFE`, `U+FFFF`, lone
  surrogates, C0 controls except tab/LF) are removed, and the result is cut at
  a word boundary to at most 5,000 characters with `…` (`text_truncated`). A URL holding one is dropped with
  `contact_removed` (opaque hex/UUID/hyphenated query IDs are not searched for
  phone numbers; a `wa.me` link is one); non-RFC-5545 `RRULE` parts are stripped (with
  `contact_removed` if they held a contact, else `invalid_rule`). Source keys (`UID`, `guid`, `id`, `@id`)
  are not searched for contacts: only `mailto:`, `tel:`, a value that is as a
  whole a mail address (outside an iCalendar `UID` of the form `id@host`), or
  a value that is as a whole a phone number written with `+` or with separators
  other than `-` is refused with `contact_removed` in favour of the fallback
  key; digits alone, UUIDs, and `x@host` as an iCalendar `UID` stay. Fallback
  keys are derived from the cleaned title; a title left empty after contact
  removal produces `missing_title`. No note, error message, warning, or log
  line quotes the file; parser library warnings and logging are silenced during
  reading.
- **`empty`, `unreadable`, `not_a_calendar` and `refused` are different
  answers.** Any HTML or XHTML page sent with status 200 in place of a feed is
  checked against `refusal_texts` first, then `empty_page_text` (`empty`),
  both with whitespace collapsed,
  else `not_a_calendar`. `empty` also covers a valid calendar without events or
  whose events were all excluded by `skip_titles`. `unreadable` means a valid
  calendar listed events, none of which could be read. None of these deletes a
  date. XML with an entity declaration or external entity remains an error.
- **Partial failures stay local.** A bad link, zone, or end loses only that
  field with its note; a broken entry in a comma-separated `EXDATE` or `RDATE`
  list emits its note while keeping the remaining valid dates; a bad start or
  unexpected per-event error skips only that event (`event_skipped_invalid`)
  while the remaining events are read.
  Broken alarms, zone definitions, or properties in iCalendar cost at most
  their own event; a truncated iCalendar missing `END:VCALENDAR` or containing
  any unclosed `VEVENT` (not only the last) is `not_a_calendar`, like
  truncated RSS or JSON or an RSS XML declaration with an unknown encoding
  name. Deep nesting becomes `not_a_calendar`; lone surrogates are replaced
  with U+FFFD and `surrogate_replaced`, and non-UTF-8 byte decoding
  replacement emits `encoding_replaced`.
- **Duplicate keys stay.** Two records sharing `key` both remain in `records[]`
  with a `duplicate_key` note naming the source index.
