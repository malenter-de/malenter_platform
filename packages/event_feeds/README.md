# event_feeds

Pure, offline reader for calendar files of multiple formats. Converts raw
downloaded bytes or a local file into one lossless, strictly typed `Reading`
contract (`spec/readings/event_feeds.md`).

## What it reads

- **Formats:**
  - `ical` — iCalendar (`.ics`) via `icalendar` (events, zones, `RRULE`,
    `RDATE`, `EXDATE`, `RECURRENCE-ID`, `STATUS`, `CATEGORIES`, `LOCATION`,
    `URL`).
  - `rss` — RSS 2.0 XML via a hardened `xml.parsers.expat` parser (no external
    entities, no entity expansion), reading `pubDate` or a caller-supplied
    `rss_title_pattern`.
  - `tribe` — The Events Calendar WordPress REST API JSON (including pagination
    detection via `total_pages`, `total`, `next_rest_url`).
  - `destination_one` — destination.one REST API JSON (multi-interval items,
    series converted to RFC 5545 `RRULE`, per-event licence, pagination
    detection via `overallcount`).
  - `jsonld` — `schema.org` `Event` objects embedded in HTML via
    `<script type="application/ld+json">` using `beautifulsoup4`.
- **Quirks (caller-configured, never switched by source name or URL):**
  `utc_is_local`, `ignore_end`, `midnight_is_untimed`, `empty_page_text`,
  `refusal_texts`, `skip_titles`, `cancelled_prefixes`.
- **Safety and privacy:**
  - Size limit enforced before parsing (`max_bytes`).
  - SHA-256 verification against fetch metadata before parsing.
  - Refused and unreachable fetches return their state without opening a file.
  - XML rejects external entities and entity expansion.
  - Organisers and contact fields are never read. Descriptions are read into
    `records[].text` as plain text (HTML stripped, entities decoded once,
    `script`/`style` removed, paragraph/list line breaks kept, word-truncated
    to 5,000 characters). Contact removal is a safety net over sources
    maintained for the public, not a proof: phone numbers are matched via
    `phonenumbers` (`Leniency.VALID`, configurable via `--country`, default
    `DE`) plus one local-number pattern for `Tel`/`Telefon`/`Fax`/`Telefax`,
    and ordinary mail addresses (`@`, `(at)`, `[at]`) are stripped from
    `title`, `location_text`, `categories_text` and `licence` and visibly
    replaced by `[Kontakt: siehe Quelle]` in `text` (neighbouring marks
    collapsed to one; dates, times, prices and years preserved).
  - Parser library warnings and logging are silenced during reading; no note,
    error message, warning, or log quotes content from the input file.

## What it leaves out

- Format `page` (unstructured HTML pages without structured event markup) is
  not read here; requesting `page` raises `UnsupportedFormatError`.
- No network access, no database access, no dependency on `malenter`.
- No recurrence expansion (`rule`, `dates`, `exdates`, and `recurrence_id` are
  preserved as given).
- No village/place resolution, category mapping, or cross-source deduplication.

## Command line

```bash
python -m event_feeds read <file> --format <format> [--zone Europe/Berlin] \
  [--country DE] [--utc-is-local] [--ignore-end] [--empty-page-text TEXT] \
  [--refusal-text TEXT ...] [--skip-title TITLE ...] \
  [--cancelled-prefix PREFIX ...] [--rss-title-pattern REGEX] \
  [--max-bytes N] [--fetched-at ISO] [--address URL] [--sha256 HEX] \
  [--fetch-state ok|refused|unreachable]
```
