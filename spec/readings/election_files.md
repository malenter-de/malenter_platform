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
| `result_status` | `ResultStatus` | `preliminary`, `final`, `corrected`, or `unstated`, as the file states it (a repeat in another area leaves a municipality's status `unstated` with a note) |
| `contests` | `Contest[]` | Ordered contests declared by the file: `kind`, `position` (1-based), `options[]`, `votes_per_voter` (nullable), `question` (nullable) |
| `units` | `Unit[]` | Polling and postal districts read from the file |
| `printed_totals` | `Unit[]` | Same form as `units[]`, for rows the file prints as municipality or higher-level sums (including a municipality-level postal row where the file prints one beside the ballot-box total, with `kind = "postal"`, `postal_mode = null`, `number = ""`) |
| `notes` | `ReadingNote[]` | Remarks from the file's data description and anything the reader saw and could not place cleanly (`code`, `message`, nullable `source_ref`); notes are not repeated when two contest files describe the same unit |

### `election.kind`

Allowed values (matching `wahlen.election`): `federal`, `european`, `state`,
`district_council`, `municipal_council`, `mayor`, `district_administrator`,
`state_referendum`, `municipal_referendum`, or `null` when unstated by the file.

### `contests[].kind`, `position` and `options[]`

- `contest.kind`: `first_vote`, `second_vote`, `single`, or `question`.
- Contest `position`: in two-vote elections, `first_vote` is always `1` and
  `second_vote` is always `2` (even when a file carries second votes alone);
  `single` is `1`. Consumers identify contests by `kind`.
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
| `number` | `str` | District number as printed; `""` for a municipality-level row in `printed_totals[]` |
| `printed_name` | `str \| null` | District name as printed (from the file or its companion name file), or `null` when absent |
| `kind` | `UnitKind` | `ballot_box`, `postal`, or `total` |
| `postal_mode` | `PostalMode \| null` | `included`, `separate`, `excluded`, or `null` |
| `source_ref` | `str` | Exact provenance inside the file, e.g. `<member>:line <n>`, where `<n>` is the 1-based physical starting line number of the CSV record (accounting for quoted line breaks) |
| `areas` | `AreaRef[]` | Administrative and electoral areas named above or at this unit (`level`, `key`, nullable `name`) |
| `contests` | `UnitContestResult[]` | One entry per contest carried on this row: `contest_kind`, `contest_position`, `turnout`, `votes[]` |

`unit.kind` and `unit.postal_mode` together say what a figure counts (enforced
at construction and JSON validation):

| `kind` | `postal_mode` | Means |
|---|---|---|
| `ballot_box` | `included` | Polling district with its postal votes |
| `ballot_box` | `separate` | Polling district, ballot box only; postal votes are in `postal` units |
| `postal` | `null` | Postal district (in `units[]`) or municipality-level postal total (in `printed_totals[]`, `number = ""`); no one is entitled in it |
| `total` | `included` | Municipality total proven to include postal votes (equals ballot boxes plus postal rows) |
| `total` | `excluded` | Municipality total proven to exclude postal votes (either equals the municipality's ballot boxes alone with postal votes elsewhere, or stands beside a separate municipality-level postal row when the file has no ballot-box rows) |
| `total` | `null` | Municipality total whose postal-vote coverage is not stated by the file (accompanied by a `postal_mode_unstated` note) |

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

- **A reader reads and adds up nothing.** Sums are never emitted as figures;
  where rows are checked against printed totals or valid votes, it is only to
  verify column structure or postal coverage.
- **Null is not zero.** A field the file lacks is `null`; an option cell left
  empty in a unit is omitted from `votes[]`, never turned into `0`. A heading
  that is empty in every row read is omitted from `options[]` and named in an
  `empty_option_column` note.
- **Columns are located by their printed heading, never by position.** Any
  unknown structural heading stops the reading and names the heading. Option
  votes in every row read must add up to `valid` or produce a
  `votes_sum_mismatch` note; where omitting exactly one heading makes otherwise
  mismatched rows add up without breaking valid rows, that heading is no option
  and the reading stops naming it. If no row of the file adds up to `valid`,
  the reading stops and names the headings that could be the cause; a misprint
  in single rows stays a `votes_sum_mismatch` note.
- **Row widths, paired turnout and archive members are checked strictly.** A
  CSV row shorter or longer than its header, an ambiguous extra result CSV
  member, or a damaged archive fails cleanly with `ElectionFileError` (naming
  the line or member where known), and any invalid JSON input fails with
  `ReadingValidationError`. When paired rows from two contest files disagree in
  `entitled` or `voters`, both figures are kept verbatim and a
  `paired_turnout_mismatch` note names both lines and both figures.
- **A district number is not assumed unique.** Duplicate numbers within one
  municipality (across `ballot_box` and `postal`, or repeated within the same
  kind) stay separate with their `source_ref` and produce a note; nothing is
  renumbered silently.
- **Cross-unit pointers are noted, never merged.** A ballot box zeroed because
  it was counted in another district carries a `merged_ballot_box` note naming
  the receiving unit; a municipality whose postal votes sit in a shared postal
  district carries a `joint_postal_district` note naming the shared postal key
  when the file's postal-group column or a sole shared (`999`) postal district
  in the same association identifies it, and otherwise noting that the file has
  no postal row for the municipality. A municipality's own unshared postal
  district is not called joint.
- **Name attachment never guesses.** Companion-file municipality rows are
  indexed with constituency and postal group as well as administrative key;
  falling back to a shorter key attaches a name only when exactly one distinct
  name remains, otherwise the name stays `null` with an
  `ambiguous_leitband_name` note. Where rows for a constituency or state cannot
  be told apart by what the file states, they stay `null` with an
  `ambiguous_leitband_name` note. A companion-file district name is attached
  only when its unit kind matches (a polling district name is never attached to
  a postal district of the same number).
- **Official keys match on the 8-digit municipality key; missing keys are
  reported.** An 11- or 12-digit query key matches on the 8-digit municipality
  key (AGS) so municipalities whose association code changed since the election
  are still found; when the file's non-zero association digits differ from the
  query key, the reading carries a `key_association_changed` note. When a query
  key matches no rows in the file, the reading carries a `key_not_found` note
  and the CLI exits `1`.
- **No municipality, year, key or file is hardcoded in reader code.** A reader
  takes the official key it is asked for, or returns every municipality in the
  file.
- **Safe-intake ready:** a reading function takes one file path, uses no
  network, no environment variables and no write access, reads archive members
  in memory up to a caller-supplied byte limit without extracting to disk, and
  crosses boundaries as strictly validated JSON — never pickle. The member byte
  limit caps decompressed ZIP member bytes (including raw PDF bytes); memory
  expanded internally during PDF stream decoding is bounded by the outer
  sandbox's memory limit. `pdfminer.six>=20260107` loads character maps as JSON
  (never pickle) and consults `CMAP_PATH` only if a PDF names an external CMap
  (cleared by the sandbox's empty environment).
- **It never executes what it reads.** Result pages with JavaScript are read as
  text; scans are transcribed twice into CSV and compared rather than OCR'd.
