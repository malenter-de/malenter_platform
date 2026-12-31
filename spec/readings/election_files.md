# Election file reading

Contract between every reader in `packages/election_files` and any downstream
loader (`packages/wahlen`). Every format (federal polling-district ZIPs, state
workbooks, county result pages, municipal tables, checked transcriptions)
produces this same neutral shape as frozen Python dataclasses and as JSON
validated against those types.

## Registered formats

Every supported publisher format is declared once in
`election_files.registry` (`FormatSpec`). Downstream consumers — the instance
schema (`wahlen.instance`), the sandboxed call (`wahlen.reader`), freeze and
loader (`wahlen.freeze`, `wahlen.load`), reference totals (`wahlen._freeze_refs`)
and the safe-intake gate (`scripts/project_checks.py`) — read this table.
Adding a publisher's format means writing one pure reader and one registry
entry; when a file does not fit its declared format, the reader refuses it with
a message naming both the declared format and the file. If the new reader
imports a file-parsing library directly (such as `zipfile`, `openpyxl`,
`pdfminer` or `html.parser`), its module is also added by hand to
`SAFE_INTAKE_READER_MODULES` in `scripts/project_checks.py` as a human review
point.

| Format | File kinds | Reader | Options | Companion | Area totals |
|---|---|---|---|---|---|
| `federal_zip` | `zip` | `election_files.federal:read_federal_zip` | `key`, `max_member_bytes`, `publisher_url` | no | `election_files.federal_totals:total_federal_zip` (`country`) |
| `federal_kerg_zip` | `zip` | `election_files.federal_kerg:read_federal_kerg_zip` | `encoding`, `key`, `max_member_bytes`, `member`, `publisher_url` | no (`member` required) | `election_files.federal_kerg:total_federal_kerg_zip` (`country`) |
| `state_workbook` | `xls`, `xlsx` | `election_files.state_workbook:read_state_workbook` | `key`, `max_member_bytes`, `publisher_url`, `state_prefix` | no | `election_files.state_workbook_totals:total_state_workbook` (`state`) |
| `municipal_table` | `xls`, `xlsx` | `election_files.municipal_table:read_municipal_table` | `key`, `max_member_bytes`, `publisher_url`, `state_prefix` | no | no |
| `wahlen_sh_csv` | `csv` | `election_files.wahlen_sh_csv:read_wahlen_sh_csv` | `companion_map`, `key`, `max_member_bytes`, `publisher_url`, `state_prefix` | `xlsx` (`election_files.wahlen_sh_companion:read_companion_xlsx`) | `election_files.wahlen_sh_totals:total_wahlen_sh_csv` (`state`) |
| `pcwahl_js` | `js` | `election_files.pcwahl:read_pcwahl_js` | `area_name`, `key`, `publisher_url` | no | no |
| `pcwahl_html` | `html` | `election_files.pcwahl:read_pcwahl_html` | `area_name`, `key`, `publisher_url` | no | no |
| `html_table` | `html` | `election_files.html_table:read_html_table` | `area_name`, `key`, `publisher_url` | no | no |
| `pdf_table` | `pdf` | `election_files.pdf_table:read_pdf_table` | `area_name`, `key`, `publisher_url` | no | no |
| `report_transcription` | `json` (source `pdf`) | `election_files.report_transcription:read_report_transcription` | `expected_report_filename`, `expected_report_sha256`, `key`, `publisher_url` | no (transcription JSON) | `election_files.report_transcription:total_report_transcription` (`state`) |

## Top-level fields

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | `int` (`4`) | Version of the neutral reading JSON contract (v2 added `unit.election_kind`, split `turnout` fields, `seats`, typed constituency levels, and per-unit `source_ref` validation for unstated `postal_mode`; v3 added `unit.area_key_source` and `UnitKind` `municipality_part`; v4 adds optional structured fields `partner_area`, `partner_number`, `amount` and `contest` on `ReadingNote`; v3 payloads without those four keys remain readable) |
| `document` | `DocumentMeta` | `sha256` (64-char lowercase hex), `filename` (basename), `publisher_url` (nullable string) |
| `election` | `ElectionMeta` | `kind`, `election_date` (ISO 8601 `YYYY-MM-DD` or null), `year` (integer or null), `round` (positive integer or null), as far as the file states them; the source declaration fills the rest and a contradiction is an error |
| `result_status` | `ResultStatus` | `preliminary`, `final`, `corrected`, or `unstated`, as the file states it (a repeat in another area leaves a municipality's status `unstated` with a note) |
| `contests` | `Contest[]` | Ordered contests declared by the file: `kind`, `position` (1-based), `options[]`, `votes_per_voter` (nullable), `question` (nullable) |
| `units` | `Unit[]` | Polling and postal districts read from the file |
| `printed_totals` | `Unit[]` | Same form as `units[]`, for rows the file prints as municipality or higher-level sums (including a municipality-level postal row where the file prints one beside the ballot-box total, with `kind = "postal"`, `postal_mode = null`, `number = ""`) |
| `notes` | `ReadingNote[]` | Remarks from the file's data description (`source_remark`), companion text boxes (`companion_remark`), headerless layout provenance (`headerless_layout`), special polling districts (`special_district`), and anything else the reader saw and could not place cleanly (`code`, `message`, nullable `source_ref`, plus optional structured fact fields `partner_area`, `partner_number`, `amount`, `contest` so downstream domains never parse `message` text); notes are not repeated when two contest files describe the same unit |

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
| `area_key` | `str` | Official municipality key derived from the file's key columns (8-digit AGS, 11-digit key with 3-digit association, or 12-digit ARS), a higher-level area key (such as a 2-digit state code or 5-digit county code) for a higher-level summary row in `printed_totals[]`, or the caller-supplied regional key when the source file carries none (indicated by `area_key_source = "supplied"`) |
| `area_key_source` | `AreaKeySource` | `"read"` when `area_key` was read from the file's own key columns, or `"supplied"` when the file carries no regional key and the caller handed in the area key (accompanied by a `source_remark` note stating the supplied area key) |
| `number` | `str` | District number as printed; `""` for a municipality-level row in `printed_totals[]`, a `municipality_part` unit, or a district whose source file prints no district number |
| `printed_name` | `str \| null` | District or unit name as printed (from the file or its companion name file), or `null` when absent |
| `kind` | `UnitKind` | `ballot_box`, `postal`, `municipality_part`, or `total` |
| `postal_mode` | `PostalMode \| null` | `included`, `separate`, `excluded`, or `null` |
| `election_kind` | `ElectionKind \| null` | Election kind for this unit when a file mixes election kinds by area (such as independent cities holding `municipal_council` inside a county file holding `district_council`), or `null` when identical to `election.kind` |
| `source_ref` | `str` | Exact provenance inside the file, e.g. `<member>:line <n>` for CSV (1-based physical starting line number, accounting for quoted line breaks) or `<sheet>:row <n>` for workbooks |
| `areas` | `AreaRef[]` | Administrative and electoral areas named above or at this unit (`level`, `key`, nullable `name`). Standard levels: `state`, `region`, `district`, `association`, `municipality`, `federal_constituency`, `state_constituency`, `county_constituency`, `ward`. `association.key` is the 9-digit ARS association key where the file carries an ARS, or the 7-digit statistical `SS0KKAA` key where the file carries a 2-digit (`AA`) or 4-digit (`KKAA`, including cross-county associations) `Ämterschlüssel`; codes with `AA = 00` (such as independent cities `0100`) carry no `association`. Federal, state and county constituencies always carry their own distinct level (`federal_constituency`, `state_constituency`, `county_constituency`) and none is dropped when a file prints more than one; each holds the constituency number alone as printed (stripping only leading state/county prefixes in composite codes), with any printed label placed in `name` |
| `contests` | `UnitContestResult[]` | One entry per contest carried on this row: `contest_kind`, `contest_position`, `turnout`, `votes[]`, `seats` |

When a file mixes election kinds by area (for example, county files that hold
`municipal_council` in independent cities / kreisfreie Städte and
`district_council` in county municipalities), `election.kind` is `null` whenever
units of more than one kind are emitted, each emitted unit sets
`unit.election_kind` explicitly, and `notes[]` carries a `mixed_election_kinds`
note. A mixed file never labels all units with a single kind.

`unit.kind` and `unit.postal_mode` together say what a figure counts (enforced
at construction and JSON validation):

| `kind` | `postal_mode` | Means |
|---|---|---|
| `ballot_box` | `included` | Polling district with its postal votes |
| `ballot_box` | `separate` | Polling district, ballot box only; postal votes are in `postal` units (where a source row still prints `voters_postal > 0` alongside separate postal district(s) for the same area, `postal_mode` stays `separate` and a `postal_voters_in_ballot_box_with_separate_postal` note names the figure) |
| `ballot_box` | `null` | Polling district whose postal-vote coverage cannot be decided from the file's columns (accompanied by a `postal_mode_unstated` note with the unit's `source_ref`; where exactly one collecting district stands in the same municipality, the note names it), or whose own columns contradict "with its postal votes" (`voters_postal > entitled_with_card + entitled_added` or `voters > entitled`, accompanied by a `collects_other_postal_votes` note with the unit's `source_ref` naming the figures; nothing is redistributed) |
| `postal` | `null` | Postal district (in `units[]`) or municipality-level postal total (in `printed_totals[]`, `number = ""`); no one is entitled in it |
| `municipality_part` | `included` | Combined polling districts forming part of a municipality (such as county-election sub-units `"<Municipality> GW WK 1 bis 4"`) proven to include their postal votes; never labelled `ballot_box` and never summed by the reader |
| `municipality_part` | `separate` | Combined polling districts forming part of a municipality, ballot boxes only, with postal votes in separate `postal` unit(s) |
| `municipality_part` | `excluded` | Combined polling districts forming part of a municipality proven to exclude postal votes |
| `municipality_part` | `null` | Combined polling districts forming part of a municipality whose postal-vote coverage cannot be decided from the file's columns (accompanied by a `postal_mode_unstated` or `collects_other_postal_votes` note with the unit's `source_ref`) |
| `total` | `included` | Municipality total proven to include postal votes (equals ballot boxes plus postal rows, or carries a printed postal sub-count) |
| `total` | `excluded` | Municipality total proven to exclude postal votes (either equals the municipality's ballot boxes alone with postal votes elsewhere, or stands beside a separate municipality-level postal row when the file has no ballot-box rows) |
| `total` | `null` | Municipality total whose postal-vote coverage is not stated by the file (accompanied by a `postal_mode_unstated` note with the unit's `source_ref`) |

### `turnout`, `votes[]` and `seats`

- `turnout` holds non-negative integers or `null`: `entitled` (A),
  `entitled_without_card` (A1), `entitled_with_card` (A2), `entitled_added`
  (A3), `voters` (B), `voters_without_card` (ballot-box voters without polling
  card, state `B1`), `voters_with_card` (total voters with polling card, federal
  `B1`), `voters_ballot_box_with_card` (ballot-box voters with polling card,
  state `B2a`), `voters_postal` (postal voters counted in this row, state `B2b`
  or `darunter Briefwähler`), `invalid` (C / E), `valid` (D / F). Readers never
  add `B2a + B2b` to synthesize `voters_with_card`; absent columns stay `null`.
- Each item in `votes[]` carries `option_position` (1-based, referring to the
  contest's `options[]`), `votes` (integer as printed, or `null`; a negative
  count printed by a source is preserved verbatim and recorded in `notes[]`
  with `negative_vote_count`),
  and `printed_share` (decimal string or `null`, only where the source prints a
  share without vote counts).
- `seats` is `null` when the file prints no seat allocation, or a
  `SeatAllocation` carrying `regular` (regular council seats by statute,
  non-negative integer or `null`), `awarded` (total seats actually awarded,
  non-negative integer or `null`), and `options[]`. Each item in
  `seats.options[]` is an `OptionSeat` with `option_position` (1-based,
  referring to the contest's `options[]`), `seats` (printed total seats for this
  option, or `null`; never computed by summing `women + men`), `direct_seats`
  (non-negative integer or `null`), `women` (non-negative integer or `null`),
  and `men` (non-negative integer or `null`); at least one of those four seat
  counts must be non-null.

## Rules every reader keeps

- **A reader reads and adds up nothing.** Sums are never emitted as figures;
  where rows are checked against printed totals or valid votes, it is only to
  verify column structure or postal coverage.
- **Null is not zero.** A field the file lacks is `null`; an option cell left
  empty in a unit is omitted from `votes[]`, never turned into `0`. A heading
  that has neither votes nor seats in any row read is omitted from `options[]`
  and named in an `empty_option_column` note; an option that carries printed
  seats with an empty votes cell stays in `options[]` and `seats.options[]`.
- **Columns are located by their printed heading, never by position.** Any
  unknown or duplicate structural/coded heading stops the reading and names the
  heading. The sole exception is historical files published without any heading
  row: each such file is accepted only when its SHA-256 digest matches a layout
  declared as data (recording the official description document and page it was
  taken from in a `headerless_layout` note, plus any `source_remark`), the sum
  of option votes agrees with printed valid votes, and every declared
  `expected_totals` column sum across all rows equals the printed state total
  (a single mismatch stops the reading with `ElectionFileError`); any other
  headerless file is refused with `ElectionFileError`. Where a headerless
  layout declares `text_encoding_repair = "cp850_from_cp1252"`, mojibake text
  columns are decoded by one deterministic rule and any undecodable string is
  omitted (`null`) rather than guessed. In headed statistical-office workbooks
  that print letter codes `A`–`D` for turnout and uncoded party headings to the
  right of `D`, option columns are read by their printed headings after `D`.
  In grouped municipality summary workbooks (multi-row banners with `Gemeinde`
  `Nr.`/`Name`, `Wahlberechtigte`, `Wählerinnen/Wähler` including `Briefwahl`,
  `Ungültige`/`Gültige`, and `Von den gültigen Stimmen entfallen auf ...`),
  dashes (`-`, `–`, `—`, `_`) are `null`, text-formatted integers are parsed
  strictly, `KK GGG` keys match strictly by key (`state_prefix`), a repeated
  `Nr.` column must match column 0 on every row, residual sums (`Wählergruppen`,
  `Andere`) become `group` options, and any SHA-256-pinned heading correction
  (`summary_header_overrides.json`) verifies each raw heading before renaming
  and records a `source_remark` note. Option votes in every row read must
  add up to `valid` or produce a `votes_sum_mismatch` note (including when a row
  carries option votes beside a blank `valid` cell); where omitting
  exactly one heading makes otherwise mismatched rows add up without breaking
  valid rows, that heading is no option and the reading stops naming it. If no
  row of the file adds up to `valid`, the reading stops and names the headings
  that could be the cause; a misprint in single rows stays a
  `votes_sum_mismatch` note (also when filtering by `--key`).
- **Coded columns (`D1`, `F1`, ...) are resolved by code from a companion file,
  never by position.** Where the companion scopes codes per constituency, county
  or municipality, each row is resolved against its own scope. A code that
  carries votes (including `0`) and has no name in the companion stops the
  reading with `ElectionFileError`; a code that is empty in every row read and
  has no name in the companion is omitted with an `unmapped_empty_code_column`
  note. When a companion assigns the same code to multiple independent
  candidates (all of kind `candidate`) within one scope, they become one option
  of kind `group` whose `printed_name` joins all printed names in the
  companion's order (`"; "`), accompanied by a `shared_option_code` note naming
  the code and all candidates; a repeated code whose entries have different
  kinds or repeat a party/list stops the reading with `ElectionFileError`. Empty
  cells mean no candidate on the ballot (omitted from `votes[]`), while `0`
  means zero votes (kept in `votes[]`).
- **Multiple votes per voter.** `contest.votes_per_voter` is populated only when
  explicitly stated by the file, otherwise `null`. Valid votes exceeding voters
  is permitted in multi-vote contests and is not treated as an error.
- **Spreadsheets (`.xls` and `.xlsx`, including Strict Open XML)** are read
  with `python-calamine` without executing formulas or macros. Trailing empty
  columns beyond the filled range are ignored. A non-integer floating-point
  value in an integer column, a formula in a read data cell (including any
  formula cell omitting the optional XML `r` cell-reference attribute), an Excel
  error value (`#REF!`, `#N/A`, `#DIV/0!`, etc. — OOXML `t="e"` or BIFF
  `BOOLERR` error cell), an `.xlsx` worksheet whose XML metadata cannot be
  inspected (such as a missing workbook XML, missing relationship, or mismatched
  worksheet ZIP member name), a damaged file, an unsupported or mismatched file
  extension, an invalid title date, a shifted/misaligned merged heading (in
  `.xlsx`, Strict Open XML `.xlsx`, and `.xls`), an option column whose only
  text comes from a heading spanning multiple option codes, or a repeated option
  name within one contest stops the reading with `ElectionFileError` naming the
  file and location. Special polling districts (`Sonderwahlbezirke`, district
  numbers starting with `8`) are marked with a `special_district` note; printed
  source remarks (`Hinweis:`) and companion text boxes are preserved with
  `source_remark` and `companion_remark`. When a statistical-office workbook or
  municipal table contains additional non-empty worksheets beyond the first,
  each unread non-empty sheet is recorded in `notes[]` with
  `extra_sheet_ignored` naming the sheet. When a municipal table encounters a
  printed summary row (such as `… gesamt`), it checks whether the row carries
  spreadsheet formulas: if it does, the row is skipped with a
  `skipped_formula_total` note naming the skipped row and its `source_ref`; if
  it carries plain values without formulas, it is emitted in `printed_totals[]`
  as a `total` unit.
- **Row widths, paired turnout and archive members are checked strictly.** A
  CSV row shorter or longer than its header, an ambiguous extra result CSV
  member, or a damaged archive fails cleanly with `ElectionFileError` (naming
  the line or member where known), and any invalid JSON input fails with
  `ReadingValidationError`. When paired rows from two contest files disagree in
  `entitled` or `voters`, both figures are kept verbatim and a
  `paired_turnout_mismatch` note names both lines and both figures.
- **A district number is not assumed unique.** Duplicate numbers within one
  municipality (across `ballot_box` and `postal`, recorded with
  `duplicate_unit_number_across_kinds`, or repeated within the same kind,
  recorded with `duplicate_unit_number`) stay separate with their `source_ref`
  and produce a note; nothing is renumbered silently.
- **Cross-unit pointers are noted, never merged.** A ballot box zeroed because
  it was counted in another district carries a `merged_ballot_box` note naming
  the receiving unit and setting `partner_area` and `partner_number` directly
  when a single receiving unit is known (leaving `partner_number` null when the
  receiving row prints no district number, and accepting district numbers with
  separators such as `002/1` so downstream comparability withholds only the
  merged pair rather than every ballot box); a municipality whose postal votes
  sit in a shared postal
  district carries a `joint_postal_district` note naming the shared postal key
  when the file's postal-group column, administrative union
  (`Verwaltungsgemeinschaft`), or a sole shared (`999`) postal district
  in the same association identifies it, and otherwise noting that the file does
  not name the postal district. A postal row (or group of postal rows sharing a
  key) whose postal voters exceed the polling cards
  (`entitled_with_card + entitled_added`) of the municipalities linked to it is
  never filed as a single municipality's own postal district: it stays a joint
  postal district and carries a `postal_district_exceeds_cards` note naming both
  figures, without guessing which other municipalities share it. Where the file
  itself already assigns such a postal row to one municipality (by its own key
  or name), it keeps its place under that municipality and carries a
  `postal_district_exceeds_cards` note naming both figures and stating that the
  file assigns it there rather than calling it a joint postal district. Where a
  postal row (or group of postal rows sharing a key) has no municipality linked
  to it in the file, it has nothing to exceed: instead of
  `postal_district_exceeds_cards` against `0`, it stays a joint postal district
  and carries an `unlinked_postal_district` note stating that no municipality is
  linked to it. Where the file itself assigns such an unlinked postal row to one
  municipality, it keeps its place under that municipality and carries an
  `unlinked_postal_district` note stating that the file assigns it there rather
  than calling it a joint postal district. Both rules apply across workbook and
  portal CSV readers. Where a file
  carries postal districts, a `postal_mode_unstated` note never claims "no
  separate postal unit" as a fact and instead states that the file does not name
  the postal district. A municipality's own unshared postal district is not
  called joint.
- **Name attachment never guesses.** Companion-file municipality rows are
  indexed with constituency and postal group as well as administrative key;
  falling back to a shorter key attaches a name only when exactly one distinct
  name remains, otherwise the name stays `null` with an
  `ambiguous_leitband_name` note. Where rows for a constituency or state cannot
  be told apart by what the file states, they stay `null` with an
  `ambiguous_leitband_name` note. A companion-file district name is attached
  only when its unit kind matches (a polling district name is never attached to
  a postal district of the same number).
- **Election kind is never guessed from a shared law column.** When a headed
  workbook omits a title naming the election kind, `election.kind` stays `null`
  with an `election_kind_unstated` note so the instance declaration supplies it.
- **Official keys match on the whole 8-digit municipality key, never a suffix;
  missing keys are reported.** An 11- or 12-digit query key matches on the
  8-digit municipality key (AGS) so municipalities whose association code
  changed since the election are still found, while distinct counties whose
  trailing digits happen to match (such as `010575755028` vs `010550028028`)
  never collide; in readers whose source file carries comparable ARS
  association codes (federal ZIPs and portal CSVs with 12-/14-digit ARS keys),
  when the file's non-zero association digits differ from the query key, the
  reading carries a `key_association_changed` note (statistical-office workbooks
  carry 2- or 4-digit statistical `Ämterschlüssel` codes that are not directly
  comparable to ARS association digits). Where a
  source appends a 2-digit constituency/ward suffix to a 12-digit ARS (14-digit
  key), the 12-digit ARS is extracted for municipality matching and the suffix
  is preserved as an electoral area. When a ballot-box row carries both a
  numeric official area key and a statistical district number (`KKGGGNNN`):
  - if the county digits disagree (for example, a municipality administered by
    an association in another county), the administering association is kept in
    `areas[]` and for pooled postal-district lookup, the municipality key uses
    the district number's county (`area_key` becomes the 8-digit AGS) so votes
    are never filed under another county's municipality, and the row carries an
    `area_key_district_mismatch` note naming both printed values;
  - if the county digits agree and an association-level key (`…000` with
    non-zero association) stands beside a ballot-box district number carrying a
    municipality code, the municipality digits are filled from the district
    number;
  - if the county digits agree and a non-zero municipality code in the area key
    disagrees with the district number's municipality digits, the area key is
    kept and the row carries an `area_key_district_mismatch` note naming both
    printed values.
  When a query key matches no rows in the file, the reading carries a
  `key_not_found` note and the CLI exits `1`.
- **No municipality, year, key or file is hardcoded in reader code.** A reader
  takes the official key it is asked for, or returns every municipality in the
  file.
- **Safe-intake ready:** a reading function takes one file path, uses no
  network, no environment variables and no write access, reads archive members
  in memory up to a caller-supplied byte limit without extracting to disk, and
  crosses boundaries as strictly validated JSON — never pickle. For ZIP-based
  archives (`.zip` and `.xlsx`, including companion workbooks), the member
  count and both the declared and streamed decompressed size of **every**
  member (including `xl/sharedStrings.xml`) are checked against the caller's
  limit before any spreadsheet library opens the file; no caller limit is
  silently doubled (defaults: 64 MiB for federal ZIPs, 128 MiB for
  spreadsheets, 1,000 members). Memory expanded internally during PDF stream
  decoding is bounded by the outer sandbox's memory limit. `pdfminer.six>=20260107`
  loads character maps as JSON (never pickle) and consults `CMAP_PATH` only if
  a PDF names an external CMap (cleared by the sandbox's empty environment).
- **It never executes what it reads.** Result pages with JavaScript are read as
  text; scans are transcribed twice into CSV and compared rather than OCR'd.

## Local result pages and municipal tables

County result pages (JavaScript data files and HTML pages embedding the same
arrays), spreadsheet-exported HTML tables, and PDF election tables carry no
regional key and follow a **strict allowlist** derived from the eight archived
files (`ltw2012.js`, `ltw2017.js`, `bw2016.js`, `KW2013/wahl.html`,
`KW2018/wahl.html`, `GW2008/malente.htm`,
`ergebniszusammenstellung_gemeindewahl_2018_001.pdf`, and
`finales_ergebnis_der_bm-wahl_am_08.05.2022.pdf`). Because those files are
pinned by SHA-256, adopting a new publishing construct is a human decision;
constructs outside what the real files use are refused by rule name and place
rather than guessed.

### Accepted constructs per format (verified against the eight archived files)

- **PC-Wahl JavaScript and embedded HTML (`ltw2012.js`, `ltw2017.js`,
  `bw2016.js`, `KW2013/wahl.html`, `KW2018/wahl.html`):**
  - *Script literals:* decimal integers without leading zeros (`0` or
    `[1-9]\d*`, optional leading `-`; leading-zero literals such as `060` are
    refused), strings (UTF-16 surrogate pairs valid; unpaired surrogates
    refused), `true`/`false`, and `new Array(...)` containing either literal
    values (2+ items or 1 string) or the empty-array form `new Array(0)` used
    for empty group arrays in `bw2016.js` (`new Array(n)` with a single
    non-zero number is refused because JavaScript allocates `n` empty slots).
    An optional trailing entry in `erg` or `zwerg` must be the sentinel `0`;
    any non-zero extra entry is refused. Needed assignments cannot be continued
    onto the next line with an operator or call (`.`, `+`, `-`, `(`, `[`), and
    dynamic script constructs (`eval(...)`, `Function(...)`, `window[...]`) are
    refused.
  - *Embedded-HTML elements:* `html`, `head`, `title`, `meta`, `body`,
    `script`, `table`, `tr`, `td`, `a`, `img`, `font`, `form`, `select`,
    `option`. Only inline JavaScript `<script>` bodies (empty or JS MIME `type`)
    and `<select><option value=g>` labels are read; `<template>`, `<noscript>`,
    `<details>`, `<dialog>`, `<noframes>`, and non-JavaScript `<script type>`
    are refused; no external `src` or URL is followed.
- **Spreadsheet-exported HTML tables (`GW2008/malente.htm`):**
  - *Elements:* strict allowlist of document and table markup (`html`, `head`,
    `title`, `meta`, `<link>` with `rel` in `File-List`, `Edit-Time-Data`,
    `OLE-Object-Data`, or `stylesheet` noted without fetching; any other
    `<link rel>` is refused, `style`, `body`, `table`, `col`,
    `colgroup`, `thead`, `tbody`, `tfoot`, `tr`, `td`, `th`, `caption`, `span`,
    `b`, `i`, `strong`, `em`, `u`, `small`, `sup`, `sub`, `br`, `p`, `div`,
    `h1`–`h6`, `font`; `<script>` and `<iframe>` are ignored non-content
    containers). Every other element (`<details>`, `<dialog>`, `<template>`,
    `<embed>`, `<frame>`, `<datalist>`, `<audio>`, `<noframes>`, `<del>`, …)
    and hiding/background attributes (`hidden`, `aria-hidden="true"`,
    `bgcolor`) are refused with `[unsupported_style]`.
  - *`<style>` rules:* only `@page` at-rules; only simple tag (`table`, `tr`,
    `col`, `br`, `td`, `th`, …) or single-class (`.style0`, `.xl24`, …)
    selectors; only non-hiding, non-positioning formatting declarations
    (`color: windowtext` or dark/saturated ink disjoint from allowed
    backgrounds, transparent/white/light-pastel `background` /
    `background-color`, `font-family`, non-zero `font-size`, `font-style`,
    `font-weight`, `border*`, non-negative `margin*`, `padding*`, `text-align`,
    `text-decoration` excluding `line-through`, `vertical-align`,
    `white-space`, `mso-*`). Any other at-rule (`@media`, `@supports`,
    `@layer`, `@charset`, `@import`, `@namespace`), complex selector, dark
    background, `line-through`, or hiding/moving property (`display`,
    `visibility`, `opacity`, `clip`, `clip-path`, `position`, `overflow`,
    `text-indent`, `transform`, `font-size: 0`, `font: 0`, white or
    transparent ink) ends the reading with `[unsupported_style]`, the
    property/construct, and the line.
  - *Inline `style`:* only an empty `<tr height=0 style="display:none">` (the
    empty Excel column-width placeholder row in `GW2008/malente.htm`) is
    accepted as a skipped row; no cell is ever dropped from a row that is read.
    All other inline styles follow the same allowlist (`<col>` allows only
    non-zero `width` and `mso-*`); any hiding, moving, dark background,
    `line-through`, or white/transparent colour property ends the reading with
    `[unsupported_style]`, the property, and the line.
- **PDF election tables (`ergebniszusammenstellung_gemeindewahl_2018_001.pdf`,
  `finales_ergebnis_der_bm-wahl_am_08.05.2022.pdf`):**
  - *Content-stream operators:* strictly enforced allowlist (`BDC` excluding
    `/OC` optional-content layers, `BMC`, `BT`, `EMC`, `ET`, `G`, `J`, `Q`,
    `S`, `TJ`, `Tj`, `Tc`, `Tf`, `Tm`, `Td`, `TD`, `T*`, `W`, `W*`, `c`, `cm`,
    `f`, `f*`, `g`, `gs`, `h`, `j`, `l`, `m`, `n`, `q`, `re`, `rg`, `RG`, `w`)
    with default fill render mode (`0 Tr`) and `DeviceGray`/`DeviceRGB`
    colours. Any unlisted operator (such as `sh`, `k`, `cs`, `Tz`, `Ts`, `'`),
    optional-content layer (`/OC`), non-default render mode (`Tr != 0`), or
    unsupported colour space (such as `/Separation`, `/DeviceCMYK`, or `/Lab`)
    ends the reading by rule name and page.
  - *Graphics state (`ExtGState`):* only keys `Type`, `BM` (`/Normal`), `ca`
    (`1`), and `CA` (`1`); any other key (such as `/SMask`), blend mode, or
    opacity ends the reading with `[unsupported_graphics_state]`.
  - *Paint order, ink contrast, and stream integrity:* shaded row/header
    backgrounds painted *before* text are accepted; any fill or thick stroke
    (`linewidth > 2.5`) painted *after* text it overlaps ends the reading with
    `[covered_text]`, page, and place; white text or text matching its
    background fill ends the reading with `[unsupported_text_color]`; only
    uncompressed or single-`FlateDecode` streams (checked across page contents,
    fonts, and `/ToUnicode` CMaps up to `max_pdf_stream_bytes` while
    decompressing) are accepted — any other or chained filter ends with
    `[unsupported_pdf_filter]`, an oversized stream ends with
    `[pdf_stream_size_limit]`, and corrupted `FlateDecode` streams or
    `pdfminer` data-loss warnings end the reading with
    `[corrupted_pdf_stream]`.
  - *XObjects and annotations:* neither archived PDF contains Form XObjects,
    Image XObjects, or page annotations (`/Annots`); any Form XObject ends the
    reading with `[unsupported_form_object]`, any Image XObject with
    `[unsupported_image_object]`, and any page annotation with
    `[unsupported_pdf_annotation]` (naming page and object where applicable).

### Rules for local readers

- **Format selection by content, never by filename.** A reader is chosen from
  what the file contains (PDF header, HTML table structure, or PC-Wahl script
  arrays), never from its filename, a year, or a municipality name.
- **Caller-supplied regional keys and area names.** Because these formats carry
  no official regional key, the caller passes the area's official key (`key`,
  plus `area_name` whenever passing a municipality key to a PC-Wahl page, or
  when selecting one municipality from a multi-municipality page). Omitting
  `key` (or passing a municipality key to a PC-Wahl page without `area_name`)
  stops the reading with `ElectionFileError`. Every unit read from a keyless file carries
  `area_key_source = "supplied"` and a `source_remark` note stating that the
  area key was supplied. A total row keeps its printed label as `printed_name`
  (never overwritten by the caller's `area_name`); when `area_name` is handed
  in, a `source_remark` note records it as caller-supplied. On a multi-area
  PC-Wahl page, if an unselected unit mentions the caller's `area_name` outside
  the leading position, the reading stops with `[ambiguous_area_unit]`.
- **State of the result.** Only a text that *is* a state (matching pure state
  wording such as `Vorläufiges Endergebnis`, `Vorläufiges Ergebnis`,
  `Zwischenergebnis` -> `preliminary`; `Endergebnis`, `Endgültiges Ergebnis`
  -> `final`; `Berichtigtes Ergebnis` / `Berichtigt` -> `corrected`) sets
  `result_status`; a prose sentence that merely mentions a status word stays a
  note. The text of one HTML heading element (across `<br>` or inline tags) or
  of PDF heading lines directly below each other is joined first. Where a page
  carries multiple state statements or a heading (`zw`/`origzw`) and flag
  (`vorl`, `about` `Status:`), all must agree; any disagreement leaves
  `result_status = "unstated"` and records a `source_remark` note
  (`Result status conflict: ...`) naming both values.
- **Shares are never read as votes; column sums must equal printed totals;
  repeated turnout rows must agree.** Every printed percentage share (whether
  in a paired `in %` row, an inline turnout/share column, or a summary
  `wbges`/`grwbet` field) is recomputed from the read vote counts and rounded
  with commercial half-up rounding to the file's own decimal precision; any
  difference records a `source_remark` note (`Share mismatch ...`) naming both
  the printed and recomputed figures. Where a table prints a total row, every
  numeric column's sum across its data rows must equal the printed total or the
  reading stops with `ElectionFileError`. In HTML tables, a second turnout row
  of the same kind carrying a different count stops the reading with
  `[duplicate_turnout_row]`.
- **PC-Wahl JavaScript and embedded-HTML array layout.** No script is ever
  executed; a literal-only tokenizer accepts only the literals listed above in
  needed assignments, refusing any other expression (such as a function call,
  operator, octal literal, or single-number `new Array(n)`) by variable name
  and 1-based line number. The layout of the PC-Wahl arrays was verified
  directly from the shared rendering scripts `wahlen.js` (PC-Wahl-Internetmodul
  v1.0.15, 137 lines) and `pcwahl.js` (PC-Wahl HTML-Modul v3, 1 line):
  - **Row stride and column order:** `wahlen.js` line 39 (`function f73`:
    `k=h*(f56()+2); for(h=0;h<f56()+2;h++) akterg[h]+=f55(h+k)`) and
    `pcwahl.js` line 1 (offset 6973, `function fnc27`:
    `bezdif=(beznr-1)*(fnc12()+2)`). Each of the `banz` units occupies
    `panz + 2` integers in `erg` (with an optional trailing sentinel `0`
    ignored by `1..banz`): slots `0 .. panz - 1` hold the option vote counts in
    the exact order of `pnamen[0 .. panz - 1]`, slot `panz` holds `voters`
    (`Wähler/innen`; `wahlen.js` line 94 `y=akterg[f56()]`, `pcwahl.js` line 1
    offset 14437 `akterg[fnc12()]`), and slot `panz + 1` holds `entitled`
    (`Wahlberechtigte`; `wahlen.js` line 94 `v=akterg[f56()+1]`, `pcwahl.js`
    line 1 offset 14437 `akterg[fnc12()+1]`). Valid and invalid votes are not
    stored in `erg` (`wahlen.js` line 43 and `pcwahl.js` line 1 offset 8850
    compute valid votes via `sum()`), so `turnout.valid` and `turnout.invalid`
    stay `null` (readers add up nothing).
  - **First and second votes:** `wahlen.js` line 34 (`f55`/`f56`: `_C9 ? zwerg :
    erg`, `_C9 ? zwpanz : panz`) and line 115 (`male`), and `pcwahl.js` line 1
    (offsets 4017, 4094, 26357): when `zwerg` and `zwpanz` are present, `erg` /
    `pnamen` / `panz` carries `first_vote` (`position = 1`) and `zwerg` /
    `zwpnamen` / `zwpanz` carries `second_vote` (`position = 2`); otherwise
    `erg` carries `single` (`position = 1`).
  - **Postal units and reporting mask:** `wahlen.js` line 54 and `pcwahl.js`
    line 1 (offset 15320) identify postal districts by `entitled == 0`
    (`akterg[panz+1] == 0`); such rows become `kind = "postal"`,
    `postal_mode = null`. When `erf` is non-empty (`wahlen.js` line 39 &
    line 100 `f155`), `"0"` marks an unreported district (omitted) and `"1"`
    advances the packed row index in `erg`/`zwerg`.
  - **Groups and seats:** `wahlen.js` line 41 (`f77`) and `pcwahl.js` line 1
    (offset 7916, `fnc31`) map 1-based group `g` to 1-based unit indices
    `gdata[gidx[g-1] .. gidx[g] - 1]`, with group labels from `befnamen` /
    `befnr` (JS data files) or `<select><option value=g>` (embedded HTML
    pages). When `mitsitz == true` and `sitze` is present (`wahlen.js` line 37
    `f66`, `pcwahl.js` line 1 offset 5670 `fnc22`), `sitze[0 .. panz - 1]`
    holds the whole-election seat allocation per option (emitted as a
    seats-only `printed_totals` row when reading the whole file or a
    single-municipality file, never synthesizing vote sums).
- **Spreadsheet-exported HTML tables.** Parsed strictly with Python's standard
  library `html.parser` without following any URL or evaluating any script,
  style, or frame. Every line above the table header that is not a bare title,
  pure state, or the printed municipality heading becomes a `source_remark`
  note (no hint-word drop list). Only the real-file constructs listed above are
  accepted; all other hiding, positioning, colour, selector, or at-rule
  constructs are refused with `[unsupported_style]`.
- **PDF election tables.** Read with `pdfminer.six` at character-position
  level, accepting only the real-file paint constructs listed above. Column
  assignment is strictly geometric (vertical grid lines where present,
  otherwise header column x-intervals bounded by the main table's extent): any
  cell that straddles two columns or falls ambiguously between columns ends the
  reading with `ElectionFileError`. Side charts or summary boxes outside the
  main table's horizontal extent (repeating totals in another order) are never
  read as data rows; all non-table remarks and side-box text are preserved as
  notes so no text on a page is lost silently.
- **Pre-parse limits and refusal formatting.** Every HTML, JavaScript, and PDF
  reader enforces explicit limits on file size, line length, token count, row
  count, column count, nesting depth, CSS rule count, and styled element count.
  Every refusal names the violated rule and its location in the file, and one
  central formatter ensures no refusal repeats more than 80 characters of file
  content in total across all excerpts, numbers, and snippets.

## Area totals (`AreaTotals`)

The rule **"a reader reads and adds up nothing"** holds for every `Reading`
reader. Beside `Reading`, `packages/election_files` provides a separate type
`AreaTotals` and entry points `total_federal_zip(path, *, area_key_prefix=None,
...)`, `total_state_workbook(path, *, area_key_prefix=None, state_prefix=None,
...)`, and `total_wahlen_sh_csv(path, *, companion=..., area_key_prefix=None,
state_prefix=None, ...)` for summing a federal polling-district ZIP archive or
statewide polling-district workbook/CSV **inside the sandbox** and returning
totals only. All three share one accumulator, null-handling, option-sum, and
basis-split module (`_totals_acc.py`).

**Why this exists beside `Reading`:** one federal archive holds ~85,000–95,000
polling and postal districts across Germany (and a statewide polling-district
file holds ~2,500–3,000 districts across a state); serializing every row as
neutral `Reading` JSON produces megabytes to hundreds of megabytes of output,
whereas summing inside the sandbox returns a few kilobytes of validated totals
well below 2 GiB and 30 s per file. Each totals entry point reuses the exact
header, key, companion, integer-parsing, and postal-district rules of its
matching `Reading` reader; nothing is parsed a second way, and no area name,
state, year, or party is hardcoded.

### Top-level fields (`AreaTotals`, `schema_version = 2`)

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | `int` (`2`) | Version of the `AreaTotals` JSON contract (v2 adds optional structured fact fields `partner_area`, `partner_number`, `amount`, `contest` on `ReadingNote`; v1 payloads remain readable) |
| `document` | `DocumentMeta` | `sha256`, `filename`, `publisher_url` |
| `election` | `ElectionMeta` | `kind`, `election_date`, `year`, `round` |
| `result_status` | `ResultStatus` | `preliminary`, `final`, `corrected`, or `unstated` |
| `area_key_prefix` | `str \| null` | Caller-supplied 1–12 digit key prefix (`null` = whole file, e.g. `"01"` = one state) |
| `contests` | `Contest[]` | Ordered contests declared by the file (`first_vote`, `second_vote`, `single`) |
| `totals` | `ContestTotals[]` | Per contest, `BasisTotals` entries in order: `all`, `ballot_box`, `postal` (plus `unknown` when a printed higher-area summary does not state postal-vote coverage; empty `[]` when a state-reader file covers only one municipality or county) |
| `notes` | `ReadingNote[]` | Remarks from the archive/file description plus any missing-figure, empty-cell, basis-split, or sub-state coverage notes |

Each `BasisTotals` holds `basis` (`all`, `ballot_box`, `postal`, or `unknown`), `districts`
(row count), `entitled`, `entitled_with_card`, `voters`, `voters_with_card`,
`invalid`, `valid`, and `votes[]` (`option_position`, `votes`).

### Rules, basis splitting and sub-state files

- **`Bezirksart` 0, 5, 6 and 8 (federal ZIPs):** per the Bundeswahlleiterin's
  *Hinweise zur Wahlbezirksstatistik* inside every archive (e.g.
  `btw25_wbz_hinweise.pdf`, `ew24_hinweise_wbz.pdf`, `btw02_Hinweise_Wbz.pdf`),
  `"0"` is `Urnenwahlbezirk`, `"5"` is `Briefwahlbezirk`, `"6"` is
  `Sonderwahlbezirk` (special ballot-box stations in hospitals, nursing homes
  and institutions; the notes explicitly warn that not all municipalities mark
  them separately from `"0"`), and `"8"` is `Bezirk für Wahlberechtigte ohne
  nähere Angaben` (usually holding only entitled voters, and in `ew24_wbz.zip`
  lines 65078 and 67804 carrying 480 and 281 voters of whom 443 and 273 voted
  without a polling card — physically possible only at a ballot box).
  Accordingly, `"5"` maps to `postal` and `"0"`, `"6"`, `"8"` (matching
  `district_kind_and_mode`) map to `ballot_box`.
- **Basis splitting in state workbooks and coded CSVs:** `ballot_box` and
  `postal` totals are emitted only when every non-postal row in the matched
  file is cleanly separated from postal votes (`all == ballot_box + postal`).
  When polling districts include their postal votes (`postal_included_in_ballot_boxes`),
  when a file mixes postal-included polling districts with separate postal
  districts (`mixed_postal_basis`), or when the file does not state separate
  bases (`unsplit_postal_basis`), `ballot_box` and `postal` are omitted (zero
  districts, `null` counts) and the matching note explains why; `all` stays
  complete and checked.
- **Sub-state files:** when `total_state_workbook` or `total_wahlen_sh_csv` is
  asked for whole-file or state-level (`<= 2`-digit prefix) totals on a file
  that covers only one municipality or one county (or uses a county/municipality
  companion), it emits `totals = []` with a `sub_state_coverage_only` note
  stating the single covered area.
- **Null is never smaller:** if any matched district leaves a turnout column
  empty, the affected total in that basis and in `all` is `null` with a
  `missing_turnout_figure` note. If an option cell is left blank and the
  remaining non-negative options in that row already sum to printed `valid`,
  the blank cell is mathematically proven zero (not on ballot / unprinted zero)
  and recorded in an `empty_option_cell_verified_zero` note; otherwise (missing
  `valid`, or present options sum below `valid`), that option's total becomes
  `null` with a `missing_option_votes` note.
- **Checked before returning:** every row with no missing option cells must
  satisfy `sum(options) == valid` (and rows with empty option cells may never
  exceed `valid`), printed `entitled` and `voters` totals are checked against
  their printed parts (`A1 + A2 + A3 == A`, `B1 + B2a + B2b == B`, letting
  postal rows whose parts are all empty or zero pass), headerless layouts check
  every declared `expected_totals` column sum against the printed total, and
  every split contest must satisfy `all == ballot_box + postal` for `districts`,
  every turnout count, and every option vote count; any violation raises
  `ElectionFileError`.

## Printed-report transcriptions (`report_transcription`)

Where an official election result survives only as a scanned printed report
(typically with a defective or absent text layer), each election is recorded as
one JSON transcription file (`format = "report_transcription"`,
`schema_version = 1`) beside the instance's configuration, while the official
PDF report itself stays registered as the source and its SHA-256 is verified
against the archive.

`read_report_transcription(path, *, key=None, publisher_url=None, expected_report_sha256=None, expected_report_filename=None)`
turns a transcription into a standard `Reading`; `total_report_transcription(path, *, area_key_prefix=None, ...)`
extracts higher-area summaries from `reference_tables[]` as `AreaTotals`. Both
know no municipality, state, year, or party.

### Top-level fields (`report_transcription`, `schema_version = 1`)

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | `int` (`1`) | Contract version |
| `format` | `str` (`"report_transcription"`) | Content-detected format tag |
| `report` | `object` | `file`, `sha256` (64-hex of the PDF), `title`, `publisher`, `table`, `pdf_pages[]` (1-based), `printed_pages[]`, `pdf_page_count` (total PDF page count, positive integer `>= max(pdf_pages)`) |
| `election` | `object` | `kind`, `election_date` (ISO), `year`, `round`, `result_status` |
| `evidence` | `object` | Optional verbatim quotes + pages proving `election_kind`, `postal` (`basis`: `included` \| `excluded` \| `unknown` + `reason`), and `amt_equivalence` |
| `contests[]` | `object[]` | `kind`, `position`, ordered `headings[]` (`column`, `role`, optional `option_kind`), and `rows[]` |
| `reference_tables[]` | `object[]` | Optional higher-area summary tables (`area_key`, `printed_name`, `contest_kind`, `contest_position`, `postal_mode`: `included` \| `excluded` \| `unknown`, `postal_reason` (required when `unknown`), `table`, `pdf_pages[]`, `printed_pages[]`, `headings[]`, `counts`, `prints_percents` (default `true`), `percents_reason` (required when `prints_percents = false`), `prints_turnout_percent` (default `true`), `turnout_percent_reason` (required when `prints_turnout_percent = false`), `printed_percents`, `missing`, `remarks[]`) |

Supported `row_kind` values in `contests[].rows[]`:

- `municipality_total`: one municipality row (`postal_mode` = `included`,
  `excluded`, or `null` when `evidence.postal.basis == "unknown"`).
- Split-table triad (`municipality_ballot_box`, `amt_total`, `amt_postal`): used
  when a report prints an independent municipality without postal votes in a
  municipality table and with postal votes plus an explicit postal sub-row in an
  association (`Amt`) table. Requires `evidence.amt_equivalence`; emits the
  ballot-box row (`kind = "total"`, `postal_mode = "excluded"`) and the postal
  sub-row (`kind = "postal"`, `postal_mode = null`) only after verifying that
  entitled counts match identically and `ballot_box + postal == amt_total` on
  every count column.
- `municipality_seats`: seats-only municipal council row (`seats`, optional
  `direct_seats`); emits `SeatAllocation` with `votes = ()` and empty `Turnout`.

### Proof checks (every failure raises `ElectionFileError`)

- `report.sha256` and `report.file` match the registered PDF source when supplied.
- Every page cited anywhere in the transcription (`report.pdf_pages`,
  `rows[].pdf_pages`, `reference_tables[].pdf_pages`, and `evidence.*.pdf_page`)
  must lie within `1..report.pdf_page_count`, and every row's `pdf_pages` must
  be a subset of `report.pdf_pages`.
- County (`district_council`) and municipal (`municipal_council`) transcriptions
  must carry `evidence.election_kind` with a verbatim `quote` and a positive
  `pdf_page`.
- Row `counts` / `seats` / `direct_seats` keys match `headings[]` in exact printed order.
- Turnout parts (`A1 + A2 + A3 == A`, `B1 + B2a + B2b == B` or `B1 + B2 == B`,
  and `B2a + B2b == B2` whenever voters-with-card sub-columns are printed),
  `voters <= entitled` (non-postal rows), `voters_postal <= voters`,
  `voters_with_card <= voters`, `invalid + valid == voters`, and
  `sum(option votes) == valid`. Whenever the page prints a column for a
  turnout or ballot figure (`entitled`, `entitled_without_card`,
  `entitled_with_card`, `voters_without_card`, `invalid`, `voters_postal`, or
  an unproven `entitled_added`, `voters_with_card`, or
  `voters_ballot_box_with_card`), a `null` value requires a column-specific
  explanation in `missing["<column>"]` (unrelated row `remarks` never excuse
  a missing figure; unknown or non-null keys in `missing` are refused). When a
  part of a turnout sum (`entitled_added`, `voters_ballot_box_with_card`, or
  `voters_postal`) or a split-table cell is `null` with an explanation in
  `missing`, exact equality relaxes to `known parts <= total`; when a
  percentage's denominator is `null` with an explanation in `missing`, the
  printed percentage is kept as syntax-checked with an audit note rather than
  refused.
- Split-table triads (`municipality_ballot_box`, `amt_total`, `amt_postal`)
  verify identical entitled counts (including parts) and
  `ballot_box + postal == amt_total` across every voter, turnout-part,
  ballot, and option column.
- For seat tables: `sum(option seats) == seats_total`, `direct_seats <= seats`
  per option. Omitting the entire `direct_seats` object (`null`) requires
  `missing["direct_seats"]`; when `direct_seats` is printed, a `null` total or
  a `null` direct-seat count on an option that won seats requires a
  column-specific explanation in `missing["<column>"]` (unrelated row `remarks`
  never excuse a missing direct seat, and stale keys in `missing` are refused).
  Unprinted zeros (such as `"7/"` with nothing behind the slash) are stored as
  `null` with their `missing["<column>"]` reason in the JSON file;
  `derive_proven_zero_direct_seats` derives `0` in the emitted `SeatAllocation`
  only when the printed `direct_seats` total equals the sum of printed non-null
  option direct seats. When the printed total does not prove zero (missing
  total or sum below total), unprinted direct seats stay `null`; sums above
  total or unreachable totals refuse the load.
- Unless a vote row or reference table explicitly sets `prints_percents = false`
  together with a dedicated non-empty `percents_reason` (unrelated row
  `remarks` never excuse omitting percentages; setting `percents_reason` when
  `prints_percents` is `true` is refused; emits a `no_printed_percents` note
  stating the reason and that figures without a column sum are unchecked by row
  percentages), `printed_percents` must be non-empty, must include the printed
  turnout percentage on non-postal rows
  with `entitled > 0` (unless `prints_turnout_percent = false` together with a
  dedicated non-empty `turnout_percent_reason`; unrelated row `remarks` never
  excuse omitting the turnout percentage, and setting `turnout_percent_reason`
  when `prints_turnout_percent` is `true` or `prints_percents` is `false` is
  refused), must cover every non-null option whose share rounds to `>= 0.1 %`
  (`2000 * count >= valid`), and every entry must agree with
  `count * 100 / denominator` rounded half-up to the printed number of decimal
  places.
- Each `reference_tables[]` entry must declare `postal_mode` (`included` ->
  populates `basis = "all"`; `excluded` -> populates `basis = "ballot_box"`
  only, with `postal_excluded_in_reference`, never `basis = "all"`;
  `unknown` -> requires a non-empty `postal_reason`, populates `basis = "unknown"`
  only with a `postal_mode_unstated` note, leaves `all`/`ballot_box`/`postal`
  empty, and is never treated as a comparable basis).
- Nothing is computed or stored in the JSON file; any failure refuses the load.
