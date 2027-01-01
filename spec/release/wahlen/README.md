# The files of an elections release

What `wahlen release` writes for the dataset `wahlen`. One folder per release,
named after it, never changed afterwards:

```
wahlen/<release>/                    <release> is core.release.label, e.g. 2026-12-26.1
  manifest.json                      the release, its publisher sources and every dataset file
                                     below (excluding api/) with its size and SHA-256
  LICENSE.txt                        the licence of the compilation and the terms and attribution
                                     per source/publisher (federal, state and any further publisher)
  elections.csv                      published.wahlen_election of this release, without release_id
  options.csv                        published.wahlen_option of this release, without release_id
  units.csv                          published.wahlen_unit of this release, without release_id
  turnout.csv      turnout.parquet   published.wahlen_turnout of this release, without release_id
  votes.csv        votes.parquet     published.wahlen_vote of this release, without release_id
  seats.csv                          published.wahlen_seat of this release, without release_id
  places.csv                         published.wahlen_place of this release, without release_id
  gaps.csv                           published.wahlen_gap of this release, without release_id
  dates.csv                          published.wahlen_date of this release, without release_id
  council.csv                        published.wahlen_council of this release, without release_id
  sources.csv                        published.wahlen_source of this release, without release_id
  checks.csv                         published.wahlen_check of this release, without release_id
  reference_turnout.csv              published.wahlen_reference_turnout of this release, without release_id
  references.csv                     published.wahlen_reference of this release, without release_id
  direct_votes.csv                   published.wahlen_direct_vote of this release, without release_id
  direct_vote_options.csv            published.wahlen_direct_vote_option of this release, without release_id
  direct_vote_results.csv            published.wahlen_direct_vote_result of this release, without release_id
  direct_vote_counts.csv             published.wahlen_direct_vote_count of this release, without release_id
  direct_vote_rules.csv              published.wahlen_direct_vote_rule of this release, without release_id
  council_earlier.csv                published.wahlen_council_earlier of this release, without release_id
  council_changes.csv                published.wahlen_council_change of this release, without release_id
  council_elsewhere.csv              published.wahlen_council_elsewhere of this release, without release_id
  election_notes.csv                 published.wahlen_election_note of this release, without release_id
  datapackage.json                   a Frictionless Data Package describing all twenty-three CSV files,
                                     field descriptions, units and codes from spec/tables/
  api/                               the frozen read-API answers of spec/api/wahlen.openapi.yaml,
                                     one JSON file per address, matching file-based freeze byte for byte
```

## General rules

- **CSV:** UTF-8, comma, a header line, `\n` line ends; ISO 8601 dates
  (`YYYY-MM-DD`); booleans as `true` / `false`; plain fixed-point `numeric(9,6)`
  for `printed_share` (dot decimal separator, no thousands separator, no
  scientific notation). Every table has a deterministic total row order.
- **Empty is not zero:** an empty CSV cell (`""`, `null` in Parquet and
  PostgreSQL) means the source did not state the value or the field does not
  apply to that row. Zero (`0`) means the source explicitly reported zero.
  `options.csv`, `votes.csv` and `seats.csv` publish only the active ballot
  options of each election (by the same `active_positions_map` rule that `api/`
  uses: options with at least one non-zero vote, a printed share, a non-zero
  seat count, or reported on only a subset of units). Options printed in a
  statewide or county workbook that received zero votes in every unit of this
  municipality and won no seat did not stand here and are omitted from
  `options.csv`, `votes.csv` and `seats.csv`. Within an active option, a unit
  where it did not stand has **no row** in `votes.csv`; a unit where it stood
  and received zero votes has `votes = 0`.
- **The data files are the dataset:** their columns are the table declarations
  in `spec/tables/published.wahlen_*.yaml` without `release_id`, and every
  internal foreign key is replaced by a natural key (`ars`, `election_slug`,
  `unit_key`, `place_slug`, `source_id`).
- **Parquet:** `turnout.parquet` and `votes.parquet` are Zstandard-compressed
  (`zstd`), with exact types mapped from `spec/tables/published.wahlen_turnout.yaml`
  and `spec/tables/published.wahlen_vote.yaml`, matching `turnout.csv` and
  `votes.csv` row by row and cell by cell.
- **Instance records published with the release:** `dates.csv`, `council.csv`,
  `council_changes.csv`, `council_elsewhere.csv`, `gaps.csv`,
  `direct_votes.csv`, `direct_vote_options.csv`, `direct_vote_results.csv`,
  `direct_vote_counts.csv` and `direct_vote_rules.csv` have no tables of their
  own in internal schema `wahlen`; they are read from the instance's checked
  records (`coming.toml`, `council.toml`, `gaps.toml`, `votes.toml`) at release
  time, verified against elections and gaps, and written into
  `published.wahlen_*` and the release folder. `council_earlier.csv` merges
  earlier council terms declared in `council.toml` with seat allocations from
  loaded earlier municipal council elections (primary or agreeing second
  source). An instance without one of those optional files releases empty tables
  and header-only CSV files. `dates.csv` omits coming elections already due on
  or before the release date.
- **Personal data:** `council.csv` holds public office data only — sitting
  members' names, groups, public roles, notice dates and official links, never
  an address, telephone number, e-mail address or birth year. In `options.csv`,
  a person who stood for mayor or as an independent candidate in this
  municipality appears by printed name (matching `api/`) and nothing more;
  because inactive statewide/county options are omitted, no name of a person
  who did not stand in this municipality leaves the database.
- **Originals stay with the publisher:** `sources.csv` records every file's
  `official_url`, `sha256`, `retrieved_on`, `licence` and `channel`; original
  ZIPs, workbooks, CSVs and PDFs are archived and never redistributed.
- **`api/` is the API, frozen:** every answer under `api/v1/` validates against
  `spec/api/wahlen.openapi.yaml` and matches the file-based freeze byte for byte
  for the same release label and timestamp.

## File schemas

Every column below lists its PostgreSQL/Parquet type, its unit (`—` for
dimensionless identifiers, text, dates, codes and flags), and what the value
(and an empty cell, where nullable) means.

### `elections.csv` ([`published.wahlen_election.yaml`](../../tables/published.wahlen_election.yaml))

One row per election. Key: `(ars, slug)`. Order: `(ars, election_date, round, slug)`.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `slug` | `text` | — | Stable address slug of the election, for example `bundestagswahl-2025`. |
| `kind` | `text` | — | Kind of election (`federal`, `european`, `state`, `district_council`, `municipal_council`, `mayor`, `district_administrator`, `state_referendum`, `municipal_referendum`). |
| `election_date` | `date` | — | Calendar day of the vote. |
| `round` | `smallint` | `round` | Ballot round (`1` main election, `2` run-off). |
| `title` | `text` | — | Official German name of the election. |
| `title_en` | `text` | — | English name of the election shown in answers. |
| `coverage` | `text` | — | Finest coverage available (`districts`, `municipality`, `seats_only`, `share_only`, `none`). |
| `result_status` | `text` | — | Effective status matching `api/` (`preliminary`, `final`, `corrected`, `unstated`; adopts `final` from an agreeing second source when the primary is `unstated`; each file's own status is in `sources.csv`). |
| `runs_after_slug` | `text` | — | Preceding election slug of the same kind for comparisons; empty for the first election or across a gap. |
| `primary_source_id` | `text` | — | Primary source identifier matching `sources.csv`. |
| `note_de` | `text` | — | Optional German reader note; empty when none applies. |
| `note_en` | `text` | — | Optional English reader note; empty when none applies. |
| `places_unresolved_reason_de` | `text` | — | German reason why polling districts cannot be assigned to places; empty when resolved, no districts exist, or in database rows written before migration `0046`. |
| `places_unresolved_reason_en` | `text` | — | English reason why polling districts cannot be assigned to places; empty when resolved, no districts exist, or in database rows written before migration `0046`. |
| `references_reason_de` | `text` | — | German explanation why no larger-area reference result is shown; empty when references exist or in database rows written before migration `0046`. |
| `references_reason_en` | `text` | — | English explanation why no larger-area reference result is shown; empty when references exist or in database rows written before migration `0046`. |

### `options.csv` ([`published.wahlen_option.yaml`](../../tables/published.wahlen_option.yaml))

One row per option of a contest. Key: `(ars, election_slug, contest_kind, contest_position, option_position)`. Order: same as key.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `election_slug` | `text` | — | Election slug matching `elections.csv`. |
| `contest_kind` | `text` | — | Contest kind (`first_vote`, `second_vote`, `single`, `question`). |
| `contest_position` | `smallint` | `position` | 1-based position of the contest on the ballot. |
| `contest_leads` | `boolean` | — | True for the contest shown first for this election. |
| `votes_per_voter` | `smallint` | `vote` | Votes per voter in this contest; empty when unstated by the source. |
| `question` | `text` | — | Referendum question as printed on the ballot; empty for non-referendum elections. |
| `option_position` | `smallint` | `position` | 1-based position of the option on the ballot or in the source file. |
| `option_kind` | `text` | — | Kind of option (`list`, `candidate`, `answer`, `group`). |
| `printed_name` | `text` | — | Name as printed in the source (for a mayoral candidate, the printed name and nothing more). |
| `printed_short` | `text` | — | Short name as printed; empty when the source prints none. |
| `source_column` | `text` | — | Exact column heading or label as printed in the source file. |
| `party_key` | `text` | — | Stable party or voter-group key; empty for independent candidates, answers and sum groups. |
| `party_name` | `text` | — | Current or last official name of the mapped party; empty when `party_key` is empty. |
| `party_short_name` | `text` | — | Current or last short name of the mapped party; empty when `party_key` is empty. |
| `party_kind` | `text` | — | `party` or `voter_group`; empty when `party_key` is empty. |
| `party_successor_of` | `text` | — | Predecessor party key where kept apart; empty when none applies or `party_key` is empty. |

### `places.csv` ([`published.wahlen_place.yaml`](../../tables/published.wahlen_place.yaml))

One row per place. Key: `(ars, place_slug)`. Order: `(ars, position, place_slug)`.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `place_slug` | `text` | — | Stable lowercase slug of the place used in portal addresses. |
| `area_key` | `text` | — | Natural `local` key in `core.area` (`<ars>:<place_slug>`). |
| `name` | `text` | — | Display name of the place as residents know it. |
| `position` | `smallint` | `position` | 1-based display order of the place in lists. |

### `units.csv` ([`published.wahlen_unit.yaml`](../../tables/published.wahlen_unit.yaml))

One row per counted unit of an election. Key: `(ars, election_slug, unit_key)`. Order: `(ars, election_slug, unit_position, unit_key)`.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `election_slug` | `text` | — | Election slug matching `elections.csv`. |
| `unit_key` | `text` | — | Stable natural key (`<ars>:<slug>:<polling\|postal>:<number>[:occ]` for districts, `<ars>:<slug>:part:<n>` for municipality parts, or `<ars>:<slug>:total[:occ]` for printed totals). |
| `area_key` | `text` | — | Natural key in `core.area` (same as `unit_key` for districts, `<ars>` for municipality parts and printed totals). |
| `unit_position` | `integer` | `position` | 1-based order of the unit in the primary reading. |
| `is_printed_total` | `boolean` | — | True when the source printed this row as a total rather than a district. |
| `kind` | `text` | — | Kind of unit (`ballot_box`, `postal`, `municipality_part`, `total`). |
| `postal_mode` | `text` | — | Postal coverage (`included`, `separate`, `excluded`); empty for postal units or when unstated. |
| `number` | `text` | — | Unit number as printed; empty for a municipality part or a printed total without a number. |
| `printed_name` | `text` | — | Unit name or polling room as printed; empty when unstated. |
| `place_slug` | `text` | — | Place slug matching `places.csv`; empty for postal units, municipality parts, totals or unresolved elections. |
| `place_comparable` | `boolean` | — | Whether the place assignment is comparable with the preceding election; empty when `place_slug` is empty. Covers changed boundaries only; other reasons for a break stand in the place's answer. |
| `place_break_reason_de` | `text` | — | German break reason when not comparable; empty when comparable or `place_slug` is empty. |
| `place_break_reason_en` | `text` | — | English break reason when not comparable; empty when comparable or `place_slug` is empty. |
| `place_evidence_de` | `text` | — | German evidence for the place assignment; empty when `place_slug` is empty. |
| `place_evidence_en` | `text` | — | English evidence for the place assignment; empty when `place_slug` is empty. |
| `source_ref` | `text` | — | Exact line, row or page reference inside the primary source file. |

### `turnout.csv` and `turnout.parquet` ([`published.wahlen_turnout.yaml`](../../tables/published.wahlen_turnout.yaml))

One row per unit and contest. Key: `(ars, election_slug, unit_key, contest_kind, contest_position)`. Order: same as key.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `election_slug` | `text` | — | Election slug matching `elections.csv`. |
| `unit_key` | `text` | — | Unit key matching `units.csv`. |
| `contest_kind` | `text` | — | Contest kind matching `options.csv`. |
| `contest_position` | `smallint` | `position` | 1-based position of the contest on the ballot. |
| `entitled` | `integer` | `person` | Entitled voters (A); empty when unstated (for example postal districts). |
| `entitled_without_card` | `integer` | `person` | Entitled voters without a polling card (A1); empty when unstated. |
| `entitled_with_card` | `integer` | `person` | Entitled voters with a polling card (A2); empty when unstated. |
| `entitled_added` | `integer` | `person` | Entitled voters outside the register (A3); empty when unstated. |
| `voters` | `integer` | `person` | Voters (B); empty when unstated. |
| `voters_without_card` | `integer` | `person` | Ballot-box voters without a polling card (state B1); empty when unstated. |
| `voters_with_card` | `integer` | `person` | Voters with a polling card (federal B1); empty when unstated. |
| `voters_ballot_box_with_card` | `integer` | `person` | Ballot-box voters with a polling card (state B2a); empty when unstated. |
| `voters_postal` | `integer` | `person` | Postal voters counted in this unit (state B2b); empty when unstated. |
| `invalid` | `integer` | `ballot` | Invalid ballots or votes (C); empty when unstated. |
| `valid` | `integer` | `vote` | Valid ballots or votes (D); empty when unstated. |

### `votes.csv` and `votes.parquet` ([`published.wahlen_vote.yaml`](../../tables/published.wahlen_vote.yaml))

One row per unit, contest and option. Key: `(ars, election_slug, unit_key, contest_kind, contest_position, option_position)`. Order: same as key.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `election_slug` | `text` | — | Election slug matching `elections.csv`. |
| `unit_key` | `text` | — | Unit key matching `units.csv`. |
| `contest_kind` | `text` | — | Contest kind matching `options.csv`. |
| `contest_position` | `smallint` | `position` | 1-based position of the contest on the ballot. |
| `option_position` | `smallint` | `position` | 1-based option position matching `options.csv`. |
| `votes` | `integer` | `vote` | Votes as printed; empty when the source gives a share only (`0` means stood and got zero; absent option has no row). |
| `printed_share` | `numeric(9,6)` | `percent` | Share as printed when votes are absent; empty whenever votes are given. |
| `negative_note` | `text` | — | Reader note explaining a negative printed vote count; empty for non-negative or null counts. |

### `seats.csv` ([`published.wahlen_seat.yaml`](../../tables/published.wahlen_seat.yaml))

One row per election, contest and option carrying seats. Key: `(ars, election_slug, contest_kind, contest_position, option_position)`. Order: same as key.
Rows come from the election's own result file (or an agreeing second source when every seat group maps to a single active ballot option — a second-source seat table containing a pooled sum group such as `Wählergruppen` is not written to `seats.csv` so no partial total is emitted; those seats appear in `council_earlier.csv` only for a term before the current council of an instance with `council.toml`, and otherwise only in the frozen JSON answer `api/v1/elections/<ars>/elections/<slug>.json`), or from the instance's checked `council.toml` (`[[election_group]]`, unchanged `[[group]]`, or `[[earlier]]`) when a municipal election file prints votes without seats; release stops if a `council.toml` group matches no active ballot option.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `election_slug` | `text` | — | Election slug matching `elections.csv`. |
| `contest_kind` | `text` | — | Contest kind carrying the seat allocation. |
| `contest_position` | `smallint` | `position` | 1-based contest position on the ballot. |
| `option_position` | `smallint` | `position` | 1-based option position matching `options.csv`. |
| `unit_key` | `text` | — | Unit key whose contest printed the seat table; empty for seats-only readings without units or for rows supplied by an agreeing second source or `council.toml`. |
| `regular_seats` | `smallint` | `seat` | Regular statutory seats as printed; empty when unstated. |
| `awarded_seats` | `smallint` | `seat` | Total seats awarded as printed; empty when unstated. |
| `seats` | `smallint` | `seat` | Total seats won by this option; empty when the source prints only sub-counts such as women/men. |
| `direct_seats` | `smallint` | `seat` | Direct ward seats won by this option; empty when unstated. |
| `women` | `smallint` | `seat` | Seats held by women as printed; empty when unstated. |
| `men` | `smallint` | `seat` | Seats held by men as printed; empty when unstated. |
| `source_url` | `text` | — | Official election notice or council URL when seats were backfilled from `council.toml`; empty when seats came from an election result file (primary or agreeing second source) or in database rows written before migration `0046`. |

### `gaps.csv` ([`published.wahlen_gap.yaml`](../../tables/published.wahlen_gap.yaml))

One row per documented gap from `gaps.toml`. Key: `(ars, position)`. Order: `(ars, position)`.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `position` | `integer` | `position` | 1-based deterministic order of the gap entry. |
| `kind` | `text` | — | Election kind concerned. |
| `from_date` | `date` | — | First election day covered by the gap. |
| `to_date` | `date` | — | Last election day covered by the gap. |
| `missing` | `text` | — | What is missing (`everything`, `votes`, `districts`, `places`). |
| `note_de` | `text` | — | German explanation of what is known, what is missing and who was asked. |
| `note_en` | `text` | — | English explanation of what is known, what is missing and who was asked. |
| `contest` | `text` | — | Contest affected by this gap (`first_vote`, `second_vote`, `single`, `question`); empty when the gap applies to all contests or in database rows written before migration `0046`. |

### `dates.csv` ([`published.wahlen_date.yaml`](../../tables/published.wahlen_date.yaml))

One row per upcoming election from `coming.toml`. Key: `(ars, position)`. Order: `(ars, position)`.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `position` | `integer` | `position` | 1-based chronological order matching `coming.json`. |
| `kind` | `text` | — | Kind of coming election. |
| `title_de` | `text` | — | German title of the coming election. |
| `title_en` | `text` | — | English title of the coming election. |
| `certainty` | `text` | — | Date certainty (`fixed`, `window`, `calculated`, `announced`). |
| `year` | `smallint` | `year` | Expected calendar year of the election. |
| `when_de` | `text` | — | German reader-facing timing phrase. |
| `when_en` | `text` | — | English reader-facing timing phrase. |
| `from_date` | `date` | — | Election day or start of the window; empty when `certainty` is `announced`. |
| `to_date` | `date` | — | Election day or end of the window; empty when `certainty` is `announced`. |
| `note_de` | `text` | — | Optional German explanatory note; empty when none applies. |
| `note_en` | `text` | — | Optional English explanatory note; empty when none applies. |
| `source_url` | `text` | — | Official page or statute the date follows from. |
| `checked_on` | `date` | — | Calendar day a person last checked `source_url`. |

### `council.csv` ([`published.wahlen_council.yaml`](../../tables/published.wahlen_council.yaml))

One row per sitting seat from `council.toml`. Key: `(ars, seat_position)`. Order: `(ars, seat_position)`.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `seat_position` | `smallint` | `position` | 1-based position of the seat in the current council list. |
| `election_slug` | `text` | — | Slug of the municipal election this council came from. |
| `as_of` | `date` | — | Calendar day this council composition was checked. |
| `group_name` | `text` | — | Political group the member sits with. |
| `party_key` | `text` | — | Stable party or voter-group key; empty when unmapped. |
| `member_name` | `text` | — | Public name of the sitting council member; never address, phone or mail. |
| `role_de` | `text` | — | German public office held in the council; empty for ordinary seats. |
| `role_en` | `text` | — | English public office held in the council; empty for ordinary seats. |
| `since` | `date` | — | Date of the election or official notice naming the member; empty when no notice date is at hand. |
| `since_url` | `text` | — | Official notice URL backing `since`; empty when `since` is empty. |
| `profile_url` | `text` | — | Member's public page in the council's information system; empty when none exists. |
| `source_url` | `text` | — | Official member-list URL checked on `as_of`. |

### `sources.csv` ([`published.wahlen_source.yaml`](../../tables/published.wahlen_source.yaml))

One row per file read into the release. Key: `(ars, election_slug, source_id)`. Order: `(ars, election_slug, role_order, source_id)` with `primary` before `second_source` before `reference`.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `election_slug` | `text` | — | Election slug matching `elections.csv`. |
| `source_id` | `text` | — | Stable per-file source identifier from the instance declaration. |
| `core_source_id` | `text` | — | Publisher source identifier matching `published.source.source_id`. |
| `role` | `text` | — | `primary`, `second_source`, or `reference`. |
| `publisher` | `text` | — | Name of the official publisher or returning officer. |
| `title` | `text` | — | Title of the official file read. |
| `official_url` | `text` | — | Publisher's own address of the file read. |
| `sha256` | `char(64)` | — | SHA-256 hex digest of the archived file read. |
| `retrieved_on` | `date` | — | UTC calendar date the file was fetched. |
| `licence` | `text` | — | SPDX licence identifier or declared terms of this file; empty when unstated by the publisher. |
| `channel` | `text` | — | Acquisition channel (`official`, `archived`, `mirror`, `transcribed`). |
| `result_status` | `text` | — | Result status reported by this reading (`preliminary`, `final`, `corrected`, `unstated`). |
| `reader` | `text` | — | Reader name and version that produced this reading. |
| `load_version` | `integer` | `version` | Monotonic load version number from `wahlen.load`. |
| `note_de` | `text` | — | Optional German provenance note on this source file; empty when none applies or in database rows written before migration `0046`. |
| `note_en` | `text` | — | Optional English provenance note on this source file; empty when none applies or in database rows written before migration `0046`. |

### `checks.csv` ([`published.wahlen_check.yaml`](../../tables/published.wahlen_check.yaml))

One row per check on each current reading. Key: `(ars, election_slug, source_id, name)`. Order: same as key.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `election_slug` | `text` | — | Election slug matching `elections.csv`. |
| `source_id` | `text` | — | Source identifier matching `sources.csv`. |
| `name` | `text` | — | Name of the check (`votes_equal_valid`, `ballots_equal_voters`, `voters_within_entitled`, `units_equal_total`, `second_source`, `reference_official_total`, `places_complete`, `options_mapped`, `election_kind`, `transcribed_twice`). |
| `passed` | `boolean` | — | `true` when passed, `false` when failed, empty when not compared. |
| `status` | `text` | — | Explicit check outcome (`passed`, `failed`, `not_compared`). A comparison made only in part counts as `passed`, where the answers say `partial`; `note` says what was left out. |
| `accepted` | `boolean` | — | True when a failed check was accepted by the instance with a reason. |
| `accepted_reason` | `text` | — | Instance's stated reason when `accepted` is true; empty otherwise. |
| `note` | `text` | — | Diagnostic details, mismatches or omitted comparisons; empty when none. |

### `reference_turnout.csv` ([`published.wahlen_reference_turnout.yaml`](../../tables/published.wahlen_reference_turnout.yaml))

One row per larger reference area, election, contest and counting basis. Kept
separate from `references.csv` for the same reason `turnout.csv` stands beside
`votes.csv`: turnout figures and district counts are not repeated on every
party row, and `references.csv` remains strictly additive (`SUM(votes) == valid`
when no district omitted a count). Key: `(area_key, election_slug, contest_kind, contest_position, basis)`. Order: same as key.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `area_level` | `text` | — | Level of the reference area (`country` or `state`). |
| `area_key` | `text` | — | Official key of the reference area (for example `000000000000`). |
| `area_name_de` | `text` | — | German name of the reference area. |
| `area_name_en` | `text` | — | English name of the reference area. |
| `election_slug` | `text` | — | Election slug matching `elections.csv`. |
| `contest_kind` | `text` | — | Contest kind (`first_vote`, `second_vote`, `single`, `question`). |
| `contest_position` | `smallint` | `position` | 1-based position of the contest. |
| `basis` | `text` | — | Counting basis (`all`, `ballot_box`, `postal`). |
| `districts` | `integer` | `district` | Number of district rows summed into this basis. |
| `entitled` | `integer` | `person` | Entitled voters (A); empty when unstated or omitted in any district. |
| `with_card` | `integer` | `person` | Entitled voters with a polling card (A2); empty when unstated or omitted. |
| `voters` | `integer` | `person` | Voters (B); empty when omitted in any district. |
| `voters_with_card` | `integer` | `person` | Voters with a polling card (B1); empty when omitted. |
| `invalid` | `integer` | `ballot` | Invalid ballots or votes; empty when omitted in any district. |
| `valid` | `integer` | `vote` | Valid ballots or votes; empty when omitted in any district. |
| `source_id` | `text` | — | Source identifier matching `sources.csv`. |
| `sha256` | `char(64)` | — | SHA-256 hex digest of the source file summed. |
| `reason_de` | `text` | — | Optional German note explaining an alliance sum or comparability caveat for this reference area; empty when none applies or in database rows written before migration `0046`. |
| `reason_en` | `text` | — | Optional English note explaining an alliance sum or comparability caveat for this reference area; empty when none applies or in database rows written before migration `0046`. |

### `references.csv` ([`published.wahlen_reference.yaml`](../../tables/published.wahlen_reference.yaml))

One row per larger reference area, election, contest, counting basis and
resolved option or alliance (long form, alliances summed once). Key: `(area_key, election_slug, contest_kind, contest_position, basis, option_position)`. Order: same as key.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `area_key` | `text` | — | Official key of the reference area matching `reference_turnout.csv`. |
| `election_slug` | `text` | — | Election slug matching `elections.csv`. |
| `contest_kind` | `text` | — | Contest kind (`first_vote`, `second_vote`, `single`, `question`). |
| `contest_position` | `smallint` | `position` | 1-based position of the contest. |
| `basis` | `text` | — | Counting basis (`all`, `ballot_box`, `postal`). |
| `option_position` | `smallint` | `position` | 1-based display rank within this contest and basis (most votes first). |
| `party_key` | `text` | — | Stable party key; empty for an alliance or a party-less option. |
| `alliance_key` | `text` | — | Stable alliance key when member parties are summed once; empty otherwise. |
| `printed_short` | `text` | — | Short name of the party or alliance as printed (for example `CDU/CSU`). |
| `votes` | `integer` | `vote` | Total votes across the reference area on this basis; empty when omitted in any district. |

### `direct_votes.csv` ([`published.wahlen_direct_vote.yaml`](../../tables/published.wahlen_direct_vote.yaml))

One row per municipal or state referendum or inadmissible petition from `votes.toml`. Key: `(ars, position)`. Order: `(ars, position)` (referendums newest first, then petitions newest first, matching `direct-votes.json`). Empty with header when an instance has no `votes.toml`.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `position` | `integer` | `position` | 1-based deterministic order matching `direct-votes.json`. |
| `kind` | `text` | — | `municipal_referendum`, `state_referendum` or `petition`. |
| `scope` | `text` | — | `municipality` or `state` for referendums; empty for petitions. |
| `year` | `smallint` | `year` | Calendar year of the referendum or petition decision. |
| `vote_date` | `date` | — | Calendar day of the referendum or petition decision; empty for a petition with year only. |
| `title_de` | `text` | — | German title. |
| `title_en` | `text` | — | English title. |
| `question_note_de` | `text` | — | One-sentence German summary of what the vote was about; empty for petitions. |
| `question_note_en` | `text` | — | One-sentence English summary of what the vote was about; empty for petitions. |
| `outcome` | `text` | — | Outcome or status (`accepted`, `rejected`, `quorum_missed`, `unknown`, `inadmissible`). |
| `note_de` | `text` | — | Optional German explanatory note; empty when none applies. |
| `note_en` | `text` | — | Optional English explanatory note; empty when none applies. |
| `source_url` | `text` | — | Official source page URL; empty when no official source exists. |
| `source_title_de` | `text` | — | German title of the official source; empty when `source_url` is empty. |
| `source_title_en` | `text` | — | English title of the official source; empty when `source_url` is empty. |
| `checked_on` | `date` | — | Calendar day a person last checked `source_url`; empty when omitted on a petition. |

### `direct_vote_options.csv` ([`published.wahlen_direct_vote_option.yaml`](../../tables/published.wahlen_direct_vote_option.yaml))

One row per selectable ballot choice of a direct vote. Key: `(ars, direct_vote_position, option_position)`. Order: same as key.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `direct_vote_position` | `integer` | `position` | Position matching `direct_votes.csv`. |
| `option_position` | `smallint` | `position` | 1-based printed order of the choice on the ballot. |
| `name_de` | `text` | — | German label of the choice. |
| `name_en` | `text` | — | English label of the choice. |
| `text_de` | `text` | — | German wording or explanation of the choice. |
| `text_en` | `text` | — | English wording or explanation of the choice. |

### `direct_vote_results.csv` ([`published.wahlen_direct_vote_result.yaml`](../../tables/published.wahlen_direct_vote_result.yaml))

One row per counted area of a direct vote (turnout figures and area-level source). County or state figures belong to that named area, never to the municipality. Key: `(ars, direct_vote_position, result_position)`. Order: same as key.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `direct_vote_position` | `integer` | `position` | Position matching `direct_votes.csv`. |
| `result_position` | `smallint` | `position` | 1-based order of the counted area within this direct vote. |
| `area_level` | `text` | — | Administrative level of the counted area (`municipality`, `county`, `state`). |
| `area_name_de` | `text` | — | German name of the counted area. |
| `area_name_en` | `text` | — | English name of the counted area. |
| `entitled` | `integer` | `person` | Entitled voters as printed; empty when unstated. |
| `voters` | `integer` | `person` | Voters as printed; empty when unstated. |
| `invalid` | `integer` | `ballot` | Invalid ballots as printed; empty when unstated. |
| `valid` | `integer` | `vote` | Valid ballots as printed; empty when unstated. |
| `source_url` | `text` | — | Official publication URL for this area's figures. |
| `source_title_de` | `text` | — | German title of the official publication. |
| `source_title_en` | `text` | — | English title of the official publication. |
| `source_ref` | `text` | — | Exact page or table reference in the official publication. |

### `direct_vote_counts.csv` ([`published.wahlen_direct_vote_count.yaml`](../../tables/published.wahlen_direct_vote_count.yaml))

One row per ballot option inside one counted area result of a direct vote. Key: `(ars, direct_vote_position, result_position, option_position)`. Order: same as key.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `direct_vote_position` | `integer` | `position` | Position matching `direct_votes.csv`. |
| `result_position` | `smallint` | `position` | Area result position matching `direct_vote_results.csv`. |
| `option_position` | `smallint` | `position` | Option position matching `direct_vote_options.csv`. |
| `votes` | `integer` | `vote` | Votes as printed for this option in this area; empty when unstated. |

### `direct_vote_rules.csv` ([`published.wahlen_direct_vote_rule.yaml`](../../tables/published.wahlen_direct_vote_rule.yaml))

One row per procedural step explaining how a municipal or state referendum comes about. Key: `(ars, rule_position, step_position)`. Order: same as key.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `rule_position` | `smallint` | `position` | 1-based order of the rule in `votes.toml`. |
| `step_position` | `smallint` | `position` | 1-based order of the step within the rule. |
| `level` | `text` | — | Administrative level governed by the rule (`municipality`, `state`). |
| `title_de` | `text` | — | German heading of the rule. |
| `title_en` | `text` | — | English heading of the rule. |
| `step_de` | `text` | — | German text of this procedural step. |
| `step_en` | `text` | — | English text of this procedural step. |
| `source_url` | `text` | — | Official page or statute explaining the procedure. |
| `source_title_de` | `text` | — | German title of the official source. |
| `source_title_en` | `text` | — | English title of the official source. |
| `as_of` | `date` | — | Date stated by the official source itself. |
| `checked_on` | `date` | — | Calendar day a person last checked `source_url`. |

### `council_earlier.csv` ([`published.wahlen_council_earlier.yaml`](../../tables/published.wahlen_council_earlier.yaml))

One row per political group in each earlier municipal council term shown in `council.json` (`earlier[]`), merging seat allocations from loaded earlier municipal council elections (primary or agreeing second source) with terms declared only in `council.toml`. Key: `(ars, election_slug, group_position)`. Order: newest election first, then `election_slug`, then `group_position`.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `election_slug` | `text` | — | Election slug of the earlier municipal council term. |
| `election_date` | `date` | — | Calendar day of that municipal council election. |
| `group_position` | `smallint` | `position` | 1-based display order of the group within that council term. |
| `regular_seats` | `smallint` | `seat` | Regular statutory seats of the council as printed; empty when unstated. |
| `total_seats` | `smallint` | `seat` | Total seats awarded in that council term. |
| `group_name` | `text` | — | Political group name as printed or recorded. |
| `party_key` | `text` | — | Stable party or voter-group key; empty for unseparated sum groups. |
| `seats` | `smallint` | `seat` | Total seats won by this group. |
| `direct_seats` | `smallint` | `seat` | Direct ward seats won by this group; empty when unstated. |
| `women` | `smallint` | `seat` | Seats held by women as printed; empty when unstated. |
| `men` | `smallint` | `seat` | Seats held by men as printed; empty when unstated. |
| `source_url` | `text` | — | Official election notice or result publication URL backing this council term. |

### `council_changes.csv` ([`published.wahlen_council_change.yaml`](../../tables/published.wahlen_council_change.yaml))

One row per seat change since the current municipal council election from `council.toml`. Never names a former member or a departure reason. Key: `(ars, position)`. Order: `(ars, position)` matching `council.json` (`changes[]`).

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `position` | `smallint` | `position` | 1-based order matching `council.json` (`changes[]`). |
| `election_slug` | `text` | — | Election slug of the current council term. |
| `change_date` | `date` | — | Official notice date of the seat change; empty when no notice is at hand. |
| `group_name` | `text` | — | Political group whose seat changed hands. |
| `source_url` | `text` | — | Official notice URL backing `change_date`; empty when `change_date` is empty. |
| `note_de` | `text` | — | Optional German note; empty when none applies. |
| `note_en` | `text` | — | Optional English note; empty when none applies. |

### `council_elsewhere.csv` ([`published.wahlen_council_elsewhere.yaml`](../../tables/published.wahlen_council_elsewhere.yaml))

One row per official seat-distribution link for another level of representation from `council.toml`. Key: `(ars, level)`. Order: `(ars, level_order)` (`district`, `state`, `federal`, `european`).

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `level` | `text` | — | Level of representation (`district`, `state`, `federal`, `european`). |
| `title_de` | `text` | — | German name of the body. |
| `title_en` | `text` | — | English name of the body. |
| `url` | `text` | — | Official page URL showing the body's seat distribution. |

### `election_notes.csv` ([`published.wahlen_election_note.yaml`](../../tables/published.wahlen_election_note.yaml))

One row per reader-facing bilingual note shown on an election answer (`ElectionDetail.notes[]`). Key: `(ars, election_slug, position)`. Order: same as key.

| Column | Type | Unit | Meaning (empty = null) |
|---|---|---|---|
| `ars` | `char(12)` | — | The municipality's 12-digit regional key. |
| `election_slug` | `text` | — | Election slug matching `elections.csv`. |
| `position` | `smallint` | `position` | 1-based order of the note matching `ElectionDetail.notes[]`. |
| `note_de` | `text` | — | German text of the reader-facing note. |
| `note_en` | `text` | — | English text of the reader-facing note. |
| `kind` | `text` | — | Kind of note matching `ElectionDetail.notes[].kind` (`reading`, `valid_votes_summed`, `provenance`); empty (`null`) in database rows written before migration `0050`. |

## Deploy archive (`wahlen-release.tar.gz`)

`just wahlen-release <folder>` packs a release folder into a deterministic
`wahlen-release.tar.gz` containing:

- `api/v1/...` — the validated frozen read-API JSON answers;
- `daten/...` — `manifest.json` and every open release file listed in it (the
  twenty-three CSVs, `turnout.parquet`, `votes.parquet`, `datapackage.json`,
  `LICENSE.txt`);
- `SHA256SUMS` — sorted `<sha256>  <path>` lines covering every `api/v1/...`
  and `daten/...` member.

Earlier archives that carry `api/v1/...` without `daten/` (such as
`wahlen-data-2026-12-25.1`) remain valid and continue to unpack and build.

## Versioning and address stability

- A release's label and the files under it never change once published.
- A second release writes a new `<label>` folder (`YYYY-MM-DD.<n>`) and leaves
  every earlier release untouched; a release that fails leaves nothing in
  `published.*` or on disk.
- Every release stays at its address (`/daten/wahlen/<label>/`, including its
  frozen answers under `/daten/wahlen/<label>/api/`).
- The read API's paths begin with `/v1/`. A change that breaks a client gets
  `/v2/` beside it, never in place of it.
