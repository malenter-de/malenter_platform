# Election file reading

Contract between every reader in `packages/election_files` and any downstream
loader (`packages/wahlen`). Every format (federal polling-district ZIPs, state
workbooks, county result pages, municipal tables, checked transcriptions)
produces this same neutral shape as frozen Python dataclasses and as JSON
validated against those types.

## Top-level fields

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | `int` (`1`) | Version of the neutral reading JSON contract |
| `document` | `DocumentMeta` | `sha256` (64-char lowercase hex), `filename` (basename), `publisher_url` (nullable string) |
| `election` | `ElectionMeta` | `kind`, `election_date` (ISO 8601 `YYYY-MM-DD` or null), `year` (integer or null), `round` (positive integer or null), as far as the file states them; the source declaration fills the rest and a contradiction is an error |
| `result_status` | `ResultStatus` | `preliminary`, `final`, `corrected`, or `unstated`, as the file states it |
| `contests` | `Contest[]` | Ordered contests declared by the file: `kind`, `position` (1-based), `options[]`, `votes_per_voter` (nullable), `question` (nullable) |
| `units` | `Unit[]` | Polling and postal districts read from the file |
| `printed_totals` | `Unit[]` | Same form as `units[]`, for rows the file prints as municipality or higher-level sums (never district rows) |
| `notes` | `ReadingNote[]` | Remarks from the file's data description and anything the reader saw and could not place cleanly (`code`, `message`, nullable `source_ref`) |

### `election.kind`

Allowed values (matching `wahlen.election`): `federal`, `european`, `state`,
`district_council`, `municipal_council`, `mayor`, `district_administrator`,
`state_referendum`, `municipal_referendum`, or `null` when unstated by the file.

### `contests[].kind` and `options[]`

- `contest.kind`: `first_vote`, `second_vote`, `single`, or `question`.
- Each `option` carries `position` (1-based integer), `kind` (`list`,
  `candidate`, `answer`, or `group`), `printed_name` (non-empty string),
  `printed_short` (nullable string), and `source_column` (exact column heading
  or label as printed in the file).
- `group` marks an aggregated residual column printed by the source itself
  (such as `Übrige`, `Sonstige`, `WGr/EB`).

### `units[]` and `printed_totals[]`

Each entry is a `Unit`:

| Field | Type | Meaning |
|---|---|---|
| `area_key` | `str` | Official municipality key derived from the file's key columns (8-digit AGS, 11-digit key with 3-digit association, or 12-digit ARS) |
| `number` | `str` | District number as printed; `""` for a municipality total |
| `printed_name` | `str \| null` | District name as printed (from the file or its companion name file), or `null` when absent |
| `kind` | `UnitKind` | `ballot_box`, `postal`, or `total` |
| `postal_mode` | `PostalMode \| null` | `included`, `separate`, `excluded`, or `null` |
| `source_ref` | `str` | Exact provenance inside the file, e.g. `<member>:line <n>` |
| `areas` | `AreaRef[]` | Administrative and electoral areas named above or at this unit (`level`, `key`, nullable `name`) |
| `contests` | `UnitContestResult[]` | One entry per contest carried on this row: `contest_kind`, `contest_position`, `turnout`, `votes[]` |

`unit.kind` and `unit.postal_mode` together say what a figure counts (enforced
at construction and JSON validation):

| `kind` | `postal_mode` | Means |
|---|---|---|
| `ballot_box` | `included` | Polling district with its postal votes |
| `ballot_box` | `separate` | Polling district, ballot box only; postal votes are in `postal` units |
| `postal` | `null` | Postal district; no one is entitled in it |
| `total` | `included` | Municipality total including postal votes |
| `total` | `excluded` | Municipality total without postal votes |

### `turnout` and `votes[]`

- `turnout` holds non-negative integers or `null`: `entitled` (A),
  `entitled_without_card` (A1), `entitled_with_card` (A2), `entitled_added`
  (A3), `voters` (B), `voters_with_card` (B1), `invalid` (C), `valid` (D).
- Each item in `votes[]` carries `option_position` (1-based, referring to the
  contest's `options[]`), `votes` (integer as printed, or `null`; a negative
  count printed by a source is preserved verbatim and recorded in `notes[]`),
  and `printed_share` (decimal string or `null`, only where the source prints a
  share without vote counts).

## Rules every reader keeps

- **A reader reads and adds up nothing.** Sums are for checking downstream.
- **Null is not zero.** A field the file lacks is `null`; an option cell left
  empty in a unit is omitted from `votes[]`, never turned into `0`.
- **Columns are located by their printed heading, never by position.** Any
  unknown structural heading stops the reading and names the heading.
- **A district number is not assumed unique.** Duplicate numbers within one
  municipality (across `ballot_box` and `postal`, or repeated within the same
  kind) stay separate with their `source_ref` and produce a note; nothing is
  renumbered silently.
- **No municipality, year, key or file is hardcoded in reader code.** A reader
  takes the official key it is asked for, or returns every municipality in the
  file.
- **Safe-intake ready:** a reading function takes one file path, uses no
  network, no environment variables and no write access, reads archive members
  in memory up to a caller-supplied byte limit without extracting to disk, and
  crosses boundaries as strictly validated JSON — never pickle.
- **It never executes what it reads.** Result pages with JavaScript are read as
  text; scans are transcribed twice into CSV and compared rather than OCR'd.
