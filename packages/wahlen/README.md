# `wahlen`

Application package turning neutral `election_files` readings into internal
PostgreSQL tables (`wahlen.*`, migration `0033`), transactional releases into
`published.wahlen_*` (migration `0037`) with open CSV/Parquet files,
`datapackage.json`, `LICENSE.txt`, `manifest.json` and frozen read-API answers
matching [`spec/api/wahlen.openapi.yaml`](../../spec/api/wahlen.openapi.yaml)
and [`spec/release/wahlen/README.md`](../../spec/release/wahlen/README.md).

## Modules

- `wahlen.model` — plain frozen row types and reading adapter (`reading_to_election_input`).
- `wahlen.places` — `places.toml` parser (date-range `elections = { from, to }` periods and single-election `election = "<slug>"` overrides with comparability/break rules), unit-to-place assignment, break and unresolved rules.
- `wahlen.parties` — national party registry (including level-scoped alliances such as `CDU/CSU` on `level = "country"`) plus instance local voter groups (`is_local=True`, stored with `owner_area_id` in `wahlen.party`, migration `0049`) and option mapping.
- `wahlen.references` / `wahlen._official_totals` / `wahlen.references_compare` — larger-area reference registry (`data/reference_areas.toml`), official overall totals (`data/official_national_totals.toml` and per-area `data/official_totals_<area_key>.toml`), level-scoped alliance combining, `OptionResult.against[]` percentage-point comparisons (computed from exact counts, rounded half up) and `ReferenceSeries` builders.
- `wahlen.contest_continuations` — state-scoped, data-driven contest continuations (`data/election_kinds.toml` plus optional instance `elections/election_kinds.toml`), evaluating each election in its election-day state (`ars_on_date`), joining across a single-to-two-vote ballot change only where the applicable state rule (or both sides' agreeing rules on a state change) declares it, and emitting a bilingual ballot-change break note and non-comparison reason whenever no rule agrees.
- `wahlen.checks` / `wahlen.checks_second` / `wahlen.checks_second_units` / `wahlen.checks_reference` / `wahlen.checks_reasons` — arithmetic, completeness, mapping, `reference_official_total` cross-check against published official overall figures, and unit-by-unit/party-by-party `second_source` checks with explicit accepted overrides (requiring `[[accepted.difference]]` entries for `second_source`) and `not_compared` / `partial` reporting with bilingual `reason` text.
- `wahlen.math_rules` / `wahlen.anomalies` — half-up rounding, folding, shared postal-basis resolution (`resolve_postal_basis`), comparability and reading anomaly-note rules. For `merged_ballot_box` notes, partner matching reads the structured `partner_area` and `partner_number` fields directly (including district numbers with separators such as `002/1`), withholding comparison only for the merged pair rather than every ballot box of the municipality whenever the single receiving district resolves cleanly. When a single-vote source omits a separate `valid` column (such as PC-Wahl script arrays) and every option has a complete integer count not exceeding `voters`, `wahlen.aggregate` sums the option votes as `valid`, omits `votes_equal_valid`, and `wahlen.prepare` adds a bilingual note to `ElectionDetail.notes`. Where a primary file leaves `result_status` unstated and every compared `second_source` passes and states `final`, `wahlen.prepare` adopts `final`.
- `wahlen.seats` — official municipal seat extraction (regular, awarded, direct seats, women and men) without ever computing seats from votes.
- `wahlen.findings` / `wahlen._findings_places` / `wahlen._glance_rules` / `wahlen._comparison_rules` — pure headline findings and glance-view calculators operating on answer models (`ContestResult.findings` including `basis` and `change_reason`, `folded_rest`, `History.findings`, `PlaceDetail.kinds[].findings`, `ReferenceSeries.findings` with `SeriesBasis` per finding/leader and `Basis` per snapshot, `ElectionDetail.places_findings` with `shared_basis`, `comparable`, `comparison_reason`, per-place comparability entries and ranked `places` / `missing_places` plus `ranking_municipality`, `ranking_municipality_reason`, `ranking_references` and `ranking_references_reason` on the ranking's counting basis per unfolded party, required `Comparison.previous_share_percent`, three-state `PartySeries.latest_presence` (`stood`, `ended_or_absent`, `unknown`), single-home line-interruption `break_code`, answer-level bilingual `code_texts` on `History`, `PlaceDetail` and `TurnoutHistory`, required `turnout_of_100` on every `Turnout`, `TurnoutSeries.points[]` and `DirectVoteResult`, and council `seat_change`).
- `wahlen.answers` — pure answer builders for all ten frozen operations (`listElectionAreas`, `getElections`, `getElection`, `getHistory`, `getTurnoutHistory`, `listPlaces`, `getPlace`, `getComingElections`, `getCouncil`, `getDirectVotes`).
- `wahlen.records` / `wahlen.council` / `wahlen.votes` — strict readers and checks for optional `coming.toml`, `council.toml` and `votes.toml`, election seat and gap cross-checks, and 120-day/past freshness checks.
- `wahlen.catalogue` / `wahlen._catalogue_merge` / `wahlen._sources_parse` / `wahlen._instance_sources_parse` / `wahlen.pipeline_sources` — reads the shared election source catalogue under `data/catalogue/` (`country/` and `states/<two-digit-key>/`, covering official election files, shared publishers and nationwide/statewide accepted check differences), merges the country and election-day state entries with an instance's `elections/sources.toml` and `elections/checks.toml` (resolving state changes via `[[area.former_keys]]` and `ars_on_date`), sorts elections by `(date, round, slug)` and sources within an election by `(role, id)`, and supplies derived load lists to `malenter.pipeline` via `[source].sources_provider` without repeating `[[load.documents]]`.
- `wahlen.instance` — reads `instances/<name>/elections/` (optional `sources.toml`, required `places.toml`, optional `gaps.toml`, `parties.toml`, `election_kinds.toml`, `checks.toml`, `coming.toml`, `council.toml`, `votes.toml`), merges the shared catalogue automatically, and validates `[area]` (including optional `[[area.former_keys]]`) and reviewed `[[intake.exceptions]]` from `instance.toml`.
  When a municipality's regional key changed over time, `[[area.former_keys]]` in `instance.toml` declares each earlier 12-digit `ars` with its last day (`valid_to`), optional `valid_from`, and bilingual `evidence` / `evidence_en`: every election file (primary, second source and larger-area reference lookup) and state prefix uses `malenter.instance.ars_on_date` for the election date, while `core.area`, addresses, answers and releases keep the municipality's current key (each stored unit keeps the file's own `area_key`). A file that matches no rows for the key valid on election day stops loading and freezing with `AreaKeyNotFoundError`, naming the key tried, the file, the election and its date and pointing to `[[area.former_keys]]`. A merger of several municipalities needs several keys at once and a declared sum, and is refused, not guessed.
- `wahlen.reader` — runs every `election_files` reader and area-totals entry point behind `malenter.intake` and `malenter.sandbox`, selecting the reader, file kinds, options, companion workbook and totals capability from `election_files.registry` (reading companion files in a separate single-file sandbox first and handing the validated mapping as data, and refusing `--companion` on formats whose registry entry sets `needs_companion=False` so `wahlen read` matches `wahlen load` and `wahlen freeze`).
- `wahlen.load` / `wahlen.load_source` — transactional loader into schema `wahlen` (including shared `wahlen.reference_*` tables keyed by election, reference area and source SHA-256, municipality-scoped local parties in `wahlen.party`, and composite-FK load/municipality scoping enforced by migration `0049`) as `malenter_loader` using the shared sandboxed reading path, `malenter.load` and `malenter.areas`, running all checks (including cross-source and `reference_official_total` checks) before commit, preserving earlier load versions and storing accepted red checks with their reasons.
- `wahlen.db_read` — reads current loaded elections and matching shared `wahlen.reference_*` rows back from `wahlen.*` into plain `ElectionInput` structures (preserving `None`, zero vs absent options, notes, seats, second sources and reference totals) and freezes validated JSON answers (`freeze_from_db`) identical to file-based freezing.
- `wahlen.release` — transactional release via `malenter.release.DatasetReleaseSpec` into `published.wahlen_*` (including references, direct votes, council extras and election notes), exporting all twenty-three CSVs, `turnout.parquet`, `votes.parquet`, `datapackage.json`, per-publisher `LICENSE.txt`, `manifest.json`, and validated frozen `api/` answers from the database (matching file-based freeze byte for byte).
- `wahlen.freeze` / `python -m wahlen` — `read` inspects one election file inside the sandbox and emits neutral JSON, `load` loads archived election files into PostgreSQL (`just wahlen-load`), `release` publishes a new version into `published.wahlen_*` and writes the release folder (`just wahlen-data-release`), `freeze` verifies SHA-256 (including companion workbooks), runs checks/OpenAPI validation and exports deterministic JSON across named per-publisher archive roots (reading up to four files side by side), and `records` checks record freshness and past dates.

## Shared source catalogue (`packages/wahlen/src/wahlen/data/catalogue/`)

Official files whose contents are the same for every municipality of Germany or
a federal state are declared once in `packages/wahlen/src/wahlen/data/catalogue/`
and inherited by every municipality instance automatically (with election-day
state selection via `ars_on_date` when `[[area.former_keys]]` crosses a state
border):

- `country/` — nationwide files (`elections_federal.toml`,
  `elections_european.toml`), nationwide accepted check differences
  (`checks.toml`), and nationwide publishers (`publishers/wahlen_*.toml`).
- `states/<two-digit-key>/` — statewide files split by kind
  (`elections_federal.toml`, `elections_european.toml`, `elections_state.toml`,
  `elections_district.toml`, `elections_municipal.toml`), optional statewide
  `checks.toml`, and statewide publishers (`publishers/wahlen_*.toml`).

### Adding a new official file after an election (one edit)

After archiving the official file in `~/code/infra/datasets`:

- For a **country-wide** file (e.g. a new `btw*_wbz.zip` or `ew*_wbz.zip`): add
  one `[[election]]` / `[[election.source]]` entry in
  `packages/wahlen/src/wahlen/data/catalogue/country/elections_federal.toml` (or
  `elections_european.toml`). No instance `sources.toml` and no
  `[[load.documents]]` list needs editing: every municipality inherits the file,
  and `just pipeline` derives its load step automatically from the catalogue.
- For a **statewide** file (e.g. a new state, county or `wahlen-sh.de` file):
  add one `[[election]]` / `[[election.source]]` entry in
  `packages/wahlen/src/wahlen/data/catalogue/states/<two-digit-key>/elections_<kind>.toml`.
  Only if an archive contains extra files that are intentionally never loaded
  (not companion workbooks, which follow automatically from `companion`), record
  them under `[[load.skipped]]` in that publisher's TOML under `publishers/`.
- For a **municipality- or county-only** file (mayoral election, local PDF,
  county second source): add it in `instances/<name>/elections/sources.toml`
  under `[[election]]` (new local election) or `[[addition]]` /
  `[[addition.source]]` (local file attached to a catalogue election).

## Instance configuration (`instances/<name>/elections/`)

Every municipality instance declares only what is its own under
`instances/<name>/elections/` (beside `instances/<name>/instance.toml`):

- **`sources.toml`** (optional when the shared catalogue already provides active
  elections):
  - `[[election]]` — one table per election owned solely by the instance
    (slug must not collide with the catalogue):
    - `slug`, `kind`, `date` (`YYYY-MM-DD`), `round` (`1` or `2`, default `1`),
      `title = { de = "...", en = "..." }`, optional `note = { de = "...", en = "...", kind = "reading" | "valid_votes_summed" | "provenance" }`
      (`kind` optional, defaults to `"reading"`; unknown values are refused with file and field), `votes_per_voter`
      and `votes_per_voter_source`, plus `[[election.source]]`.
  - `[[addition]]` — add instance-owned fields or local files to a catalogue
    election by `slug`: optional `title`, `note` (same optional `kind`, default `"reading"`), `votes_per_voter`,
    `votes_per_voter_source`, and `[[addition.source]]`. Changing shared
    election identity (`kind`, `date`, `round`) is refused.
    A new source here or under `[[election]]` may name a file the catalogue
    already holds for another election, with the same `sha256` and
    `official_url`; naming it again for the same election is refused.
  - `[[source_addition]]` — add instance-owned fields to a catalogue file by
    `id`: optional `transcription` (activates a shared `report_transcription`
    PDF with this municipality's rows), `note`, `role` (e.g. demoting a
    statewide file to `"second_source"` when adding a local primary),
    `area_name`, `area_key`, or `encoding`. Changing shared file facts
    (`sha256`, `companion_sha256`, `official_url`, `retrieved_on`, `file`,
    `format`, `archive`, `publisher`, `title`, `licence`, `channel`, `member`,
    `companion`, `state_prefix`) is refused.
  - `[[without]]` — omit a catalogue election (`slug = "..."`) or catalogue
    source (`id = "..."`) with a required bilingual `reason = { de = "...", en = "..." }`,
    so nothing disappears silently. Excluded files (and any companion workbook)
    become skipped pipeline entries carrying that reason so shared archives stay
    clean without downloading excluded files. Catalogue files that stay dormant
    for an instance (untranscribed `report_transcription` PDFs and
    reference-only files without an active primary) are exposed on
    `ElectionsInstanceConfig.dormant_sources`, logged on `wahlen.catalogue`, and
    shown as skipped entries in `just pipeline --plan` — naming every election
    sharing a file and noting when an archive is not configured in
    `instance.toml [archives]` without making optional dormant archives
    mandatory.
  - Within every active election, `sources` are ordered deterministically by
    `(role, id)` (`primary`, then `second_source`, then `reference`), and
    elections are ordered by `(date, round, slug)`. Two primary sources for one
    election without a decision are refused.
  - `[[election.source]]` / `[[addition.source]]` fields:
    - `id` (unique across catalogue and instance), `format` (any format registered in
      `election_files.registry`, see [`spec/readings/election_files.md`](../../spec/readings/election_files.md)),
      optional `archive` (named publisher root passed via
      `--archive <name>=<dir>`), `file` (relative path under the archive root).
    - Optional `member` (required for multi-member archive formats whose registry
      entry sets `needs_member = True`, e.g. `federal_kerg_zip`), optional
      `area_key` (e.g. `"999"`), and optional `encoding`.
    - Optional `area_name` (area name passed to multi-area local readers; defaults to the instance's `[area].name`).
    - Optional `companion` and `companion_sha256` (64 lowercase hex digits;
      `companion` is required for `format = "wahlen_sh_csv"`, and both keys
      must be set together).
    - Optional `state_prefix` (for workbooks whose area key omits the state
      prefix).
    - `publisher`, `title`, `official_url`, `sha256` (64 lowercase hex digits),
      `retrieved_on` (`YYYY-MM-DD`), optional `licence`, `channel`
      (`"official"`, `"archived"`, `"mirror"`, `"transcribed"`), `role`
      (`"primary"`, `"second_source"`, or `"reference"`), and optional bilingual
      `note = { de = "...", en = "..." }` (optional `kind`, defaults to `"provenance"`,
      unknown values refused with file and field; provenance note serialized to
      OpenAPI `Source.note`, e.g. why a kept copy or transcription is used and
      which official figure it agrees with). A `role = "reference"` source
      supplies the reference area when the primary carries none for that area,
      or serves as the official total for `reference_official_total` when the
      primary already summed that reference area from districts.
- **`places.toml`** (required):
  - `[[place]]` — `slug`, `name`, and `[[place.units]]` entries with either
    `elections = { from = YYYY-MM-DD, to = YYYY-MM-DD }` (optional `to`) or a
    single-election override `election = "<slug>"`, `numbers = [...]` and/or
    `match = [{ number = "...", entitled = <int> }]` (disambiguates duplicate
    polling-district numbers in one file by exact `(number, entitled)` pair;
    bare `numbers`, missing `match`, or identical `(number, entitled)` pairs
    fail), bilingual `evidence = { de = "...", en = "..." }`, and optional
    `comparable_with_next` (`bool`) with `break_reason = { de = "...", en = "..." }`.
  - Optional `[[unresolved]]` — `election = "<slug>"`, `reason = { de = "...", en = "..." }`
    for elections whose districts cannot be mapped to places (omits `places_complete`
    from `checks[]` because no place assignment is verified).
- **`parties.toml`** (optional; same tables apply in package data `data/national_parties.toml`):
  - `[[parties]]` (or `[[party]]`) — local voter groups or extra parties with
    `key`, `short_name`, `name`, `kind` (`"party"` or `"voter_group"`),
    optional `aliases = [...]`, and optional `evidence` citing renames/mergers.
  - Optional `[[alliances]]` — `key`, `printed_short`, `name`, `members = [...]`,
    bilingual `reason`, plus optional `default_member` and
    `state_members = { "<2-digit state prefix>" = "<member key>" }` resolving a
    printed alliance column (such as `CDU/CSU`) to the standing member party
    per state while keeping the alliance intact for nationwide references.
  - Optional `[[alias_rules]]` — date- and/or state-scoped overrides (`label`,
    `key`, at least one of `from`, `to`, or `states = ["<2-digit state key>", ...]`,
    optional `evidence`). Lookup tries the full printed name before the short
    label; for each candidate, a matching rule naming `states` precedes an
    unscoped rule, which precedes flat aliases and `no_party`. A reading
    without a state (e.g. a nationwide file) matches no rule with `states`. Two
    rules for one label are refused where both period and state overlap. In an
    instance `parties.toml`, every `[[alias_rules]]` entry must declare
    `states` within the instance's own state(s), and neither `[[alias_rules]]`,
    plain `aliases`, nor `no_party` may contradict a shared alias or shared
    rule applicable to the instance's state(s); repeating an already-declared
    shared rule is refused as a duplicate with advice to remove it. When an
    unmapped label has a rule for other states only, `PartyMappingError` says
    so and names the file to add it to.
  - Optional `no_party = [...]` — printed labels that intentionally have no
    party identity.
- **`election_kinds.toml`** (optional; same table applies in package data
  `data/election_kinds.toml`):
  - `[[contest_continuation]]` — declares when an earlier single-vote contest
    continues into a later two-vote contest (`election_kind`, `from_contest`,
    `to_contest`, optional `states = ["<2-digit state key>", ...]`, and
    non-empty `evidence`). A rule naming `states` applies only to elections in
    one of those states and takes precedence over an unscoped rule; an election
    whose state has no matching rule (or a state-changing municipality whose
    before/after states do not agree on the same `to_contest`) is never joined
    silently and instead stays separate with a bilingual reader note explaining
    the ballot change and that the two are not compared. Two rules for the same
    `(election_kind, from_contest)` with overlapping states are refused; an
    instance `election_kinds.toml` must declare `states` within the instance's
    own state(s), may not contradict a shared rule, and repeating an
    already-declared shared rule is refused as a duplicate with advice to
    remove it.
- **`gaps.toml`** (optional):
  - `[[gap]]` — `kind`, `from` (`YYYY-MM-DD`), `to` (`YYYY-MM-DD`), `missing`
    (`"everything"`, `"votes"`, `"districts"` or `"places"`), optional
    `contest` (`"first_vote"`, `"second_vote"`, `"single"`, `"question"`;
    serialized to OpenAPI `Gap.contest`, `null` means all contests), and
    `note = { de = "...", en = "..." }`.
- **Package reference data (`data/reference_areas.toml`)**:
  - `[country]`, `[[states]]`, `[election_kind_reference.<kind>]`, and optional
    `[[reference_notes]]` (`area_key`, `election_kind`, optional `from` / `to`,
    optional `area_name = { de = "...", en = "..." }` period display-name
    override, bilingual `note`) attaching historical territorial or
    electoral-rule notes to `ElectionReference.reason`.
- **`checks.toml`** (optional; inherits nationwide/statewide acceptances from
  `data/catalogue/{country,states/<key>}/checks.toml`):
  - `[[accepted]]` — `election`, `check`, `reason = { de = "...", en = "..." }`.
    Nationwide/statewide check differences live in the catalogue; instance
    `checks.toml` holds only acceptances about this municipality's own units.
    An instance may declare an `[[accepted]]` for the same `(election, check)`
    as the catalogue when both declare non-empty, disjoint
    `[[accepted.difference]]` targets (overlapping targets or blanket
    duplicates are refused); optional `[[without]]` with `election`, `check`
    and bilingual `reason` omits a catalogue acceptance explicitly.
    The reason is a text for readers; the database and the released
    `checks.csv` hold both languages in one column, `German | English`.
  - For `check = "second_source"`, and for `check = "reference_official_total"`
    of an election with a `role = "reference"` source, a bare `reason` is
    refused: every concrete difference must be declared under
    `[[accepted.difference]]` with `unit`, `contest`, `field`, `primary` (`int`
    or non-empty `str`), `second` (`int` or non-empty `str`), and optional
    `source` (matching the second or reference source's `id`) and `reason`.
    String values cover structural differences such as a missing polling
    district (`unit = "units"`, `field = "unit_set"`, `primary = "2"`,
    `second = "none"`). A contest missing from the official table, or a table
    that cannot be read, is never accepted.
- **`coming.toml`**, **`council.toml`**, **`votes.toml`** (optional) —
  documented in [docs/development/elections-records.md](../../docs/development/elections-records.md).

## Usage

```bash
uv run --locked python -m wahlen read <file> \
  [--key <official-key>] [--area-name <area-name>] [--companion <field-names.xlsx>] [--instance instances/malente]

uv run --locked python -m wahlen load \
  --instance instances/malente \
  --source wahlen_bundeswahlleiterin \
  --fetched-at 2026-12-25 \
  ~/datasets/BUNDESWAHLLEITERIN/WAHLBEZIRKE/bundestag-2025/btw25_wbz.zip

uv run --locked python -m wahlen freeze \
  --instance instances/malente \
  --archive bundeswahlleiterin=~/datasets/BUNDESWAHLLEITERIN/WAHLBEZIRKE \
  --archive statistik_nord=~/datasets/STATISTIK_NORD/WAHLEN_SH \
  --archive gerda=~/datasets/GERDA/WAHLDATEIEN_SH \
  --archive wahlen_sh=~/datasets/WAHLEN_SH/WAHLBEZIRKE \
  --archive kreis_oh=~/datasets/KREIS_OH/WAHLEN \
  --archive kreis_ploen=~/datasets/KREIS_PLOEN/LANDTAGSWAHL \
  --archive malente_de=~/datasets/MALENTE_DE/WAHLEN \
  --out _workspace/wahlen_api

uv run --locked python -m wahlen release \
  --instance instances/malente \
  --out _workspace/releases \
  --released-by <name>

uv run --locked python -m wahlen records --instance instances/malente
```

Or via `just wahlen-data-release --instance instances/malente --out _workspace/releases --released-by <name>` (and `just elections-freeze --instance instances/malente --archive bundeswahlleiterin=<folder> --archive statistik_nord=<folder> --archive wahlen_sh=<folder> --out <folder>` for file-based freezing; for instances without named archive roots, a single `--archive <folder>` still works).
Operator guide for maintaining `coming.toml`, `council.toml` and `votes.toml`:
[docs/development/elections-records.md](../../docs/development/elections-records.md).

## Recount

`tests/system/recount.py` checks frozen answers against the originals with other
means than `election_files`, and imports nothing of this project: `zipfile`,
`csv` and `xml` for the archives and workbooks, `xls2csv` (catdoc) for `.xls`,
`pdftotext` for PDFs. For every election it compares the municipality's figures
(the printed total where the file has one, else the district rows added up) and
five polling districts drawn with a fixed, printed seed: votes, valid, invalid,
voters, entitled and polling cards. It recomputes the published percentages,
adds the places and shared postal districts up to the municipality, holds the
figures the history, turnout and place answers repeat against the election
answers, independently sums the federal archives for the reference areas
(including alliances, `against[]` percentage-point differences and
`reference_series`), and lists
what it could not compare. It exits 1 on a difference. How each original is laid
out stands in the instance's `elections/recount.toml`, so a new election needs an
entry there. Not recounted: second sources other than a printed total named in
that file, council members, coming elections, direct votes.

```bash
just elections-freeze --instance instances/malente --archive <name>=<folder> ... --out <answers>
uv run --locked python packages/wahlen/tests/system/recount.py --answers <answers> \
  --instance instances/malente \
  --archive bundeswahlleiterin=~/datasets/BUNDESWAHLLEITERIN/WAHLBEZIRKE \
  --archive statistik_nord=~/datasets/STATISTIK_NORD/WAHLEN_SH \
  --archive gerda=~/datasets/GERDA/WAHLDATEIEN_SH \
  --archive wahlen_sh=~/datasets/WAHLEN_SH/WAHLBEZIRKE \
  --archive kreis_oh=~/datasets/KREIS_OH/WAHLEN \
  --archive kreis_ploen=~/datasets/KREIS_PLOEN/LANDTAGSWAHL \
  --archive malente_de=~/datasets/MALENTE_DE/WAHLEN
```

`--districts 0` takes every district, `--seed` draws others.
