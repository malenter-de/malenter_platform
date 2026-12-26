# `wahlen`

Application package turning neutral `election_files` readings into internal
PostgreSQL tables (`wahlen.*`, migration `0033`), transactional releases into
`published.wahlen_*` (migration `0034`) with open CSV/Parquet files,
`datapackage.json`, `LICENSE.txt`, `manifest.json` and frozen read-API answers
matching [`spec/api/wahlen.openapi.yaml`](../../spec/api/wahlen.openapi.yaml)
and [`spec/release/wahlen/README.md`](../../spec/release/wahlen/README.md).

## Modules

- `wahlen.model` — plain frozen row types and reading adapter (`reading_to_election_input`).
- `wahlen.places` — `places.toml` parser (date-range `elections = { from, to }` periods and single-election `election = "<slug>"` overrides with comparability/break rules), unit-to-place assignment, break and unresolved rules.
- `wahlen.parties` — national party registry plus instance local voter groups and option mapping.
- `wahlen.checks` / `wahlen.checks_second` — arithmetic, completeness, mapping and unit-by-unit/party-by-party `second_source` checks with explicit accepted overrides (requiring `[[accepted.difference]]` entries for `second_source`) and `not_compared` / partial-comparison reporting.
- `wahlen.math_rules` / `wahlen.anomalies` — half-up rounding, folding, shared postal-basis resolution (`resolve_postal_basis`), comparability and reading anomaly-note rules.
- `wahlen.seats` — official municipal seat extraction (regular, awarded, direct seats, women and men) without ever computing seats from votes.
- `wahlen.answers` — pure answer builders for all ten frozen operations (`listElectionAreas`, `getElections`, `getElection`, `getHistory`, `getTurnoutHistory`, `listPlaces`, `getPlace`, `getComingElections`, `getCouncil`, `getDirectVotes`).
- `wahlen.records` / `wahlen.council` / `wahlen.votes` — strict readers and checks for optional `coming.toml`, `council.toml` and `votes.toml`, election seat and gap cross-checks, and 120-day/past freshness checks.
- `wahlen.instance` — reads `instances/<name>/elections/` (`sources.toml`, `places.toml`, `gaps.toml` and optional `parties.toml`, `checks.toml`, `coming.toml`, `council.toml`, `votes.toml`) plus reviewed `[[intake.exceptions]]` from `instance.toml`.
- `wahlen.reader` — runs every `election_files` reader behind `malenter.intake` and `malenter.sandbox` (reading coded CSV companions in a separate single-file sandbox first and handing the validated mapping as data).
- `wahlen.load` / `wahlen.load_source` — transactional loader into schema `wahlen` as `malenter_loader` using the shared sandboxed reading path, `malenter.load` and `malenter.areas`, running all checks (including cross-source checks) before commit, preserving earlier load versions and storing accepted red checks with their reasons.
- `wahlen.db_read` — reads current loaded elections back from `wahlen.*` into plain `ElectionInput` structures (preserving `None`, zero vs absent options, notes, seats and second sources) and freezes validated JSON answers (`freeze_from_db`) identical to file-based freezing.
- `wahlen.release` — transactional release via `malenter.release.DatasetReleaseSpec` into `published.wahlen_*`, exporting the twelve CSVs, `turnout.parquet`, `votes.parquet`, `datapackage.json`, per-publisher `LICENSE.txt`, `manifest.json`, and validated frozen `api/` answers from the database (matching file-based freeze byte for byte).
- `wahlen.freeze` / `python -m wahlen` — `read` inspects one election file inside the sandbox and emits neutral JSON, `load` loads archived election files into PostgreSQL (`just wahlen-load`), `release` publishes a new version into `published.wahlen_*` and writes the release folder (`just wahlen-data-release`), `freeze` verifies SHA-256 (including companion workbooks), runs checks/OpenAPI validation and exports deterministic JSON across named per-publisher archive roots (reading up to four files side by side), and `records` checks record freshness and past dates.

## Instance configuration (`instances/<name>/elections/`)

Every municipality instance declares its election metadata and overrides under
`instances/<name>/elections/` (beside `instances/<name>/instance.toml`):

- **`sources.toml`** (required):
  - `[[election]]` — one table per election:
    - `slug`, `kind`, `date` (`YYYY-MM-DD`), `round` (`1` or `2`, default `1`),
      `title = { de = "...", en = "..." }`.
    - Optional `note = { de = "...", en = "..." }` (reader-facing bilingual note).
    - Optional `votes_per_voter` (`int >= 1`) and `votes_per_voter_source`
      (statutory citation; required alongside or in place of `note` whenever
      `votes_per_voter` is set).
  - `[[election.source]]` — one or more files per election (exactly one with
    `role = "primary"`, any number with `role = "second_source"`):
    - `id` (unique across the instance), `format` (`"federal_zip"`,
      `"state_workbook"`, `"municipal_table"` or `"wahlen_sh_csv"`),
      optional `archive` (named publisher root passed via
      `--archive <name>=<dir>`), `file` (relative path under the archive root).
    - Optional `companion` and `companion_sha256` (64 lowercase hex digits;
      `companion` is required for `format = "wahlen_sh_csv"`, and both keys
      must be set together).
    - Optional `state_prefix` (for workbooks whose area key omits the state
      prefix).
    - `publisher`, `title`, `official_url`, `sha256` (64 lowercase hex digits),
      `retrieved_on` (`YYYY-MM-DD`), optional `licence`, `channel`
      (`"official"`, `"archived"`, `"mirror"`, `"transcribed"`), `role`
      (`"primary"` or `"second_source"`).
- **`places.toml`** (required):
  - `[[place]]` — `slug`, `name`, and `[[place.units]]` entries with either
    `elections = { from = YYYY-MM-DD, to = YYYY-MM-DD }` (optional `to`) or a
    single-election override `election = "<slug>"`, `numbers = [...]`,
    bilingual `evidence = { de = "...", en = "..." }`, and optional
    `comparable_with_next` (`bool`) with `break_reason = { de = "...", en = "..." }`.
  - Optional `[[unresolved]]` — `election = "<slug>"`, `reason = { de = "...", en = "..." }`
    for elections whose districts cannot be mapped to places.
- **`parties.toml`** (optional):
  - `[[parties]]` (or `[[party]]`) — local voter groups or extra parties with
    `key`, `short_name`, `name`, `kind` (`"party"` or `"voter_group"`), and
    optional `aliases = [...]`.
  - Optional `no_party = [...]` — printed labels that intentionally have no
    party identity.
- **`gaps.toml`** (optional):
  - `[[gap]]` — `kind`, `from` (`YYYY-MM-DD`), `to` (`YYYY-MM-DD`), `missing`
    (`"everything"`, `"votes"`, `"districts"` or `"places"`), and
    `note = { de = "...", en = "..." }`.
- **`checks.toml`** (optional):
  - `[[accepted]]` — `election`, `check`, `reason`.
  - For `check = "second_source"`, a bare `reason` is refused: every concrete
    difference must be declared under `[[accepted.difference]]` with `unit`,
    `contest`, `field`, `primary` (`int` or non-empty `str`), `second` (`int`
    or non-empty `str`), and optional `source` (matching the second source's
    `id`) and `reason`. String values cover structural differences such as a
    missing polling district (`unit = "units"`, `field = "unit_set"`,
    `primary = "2"`, `second = "none"`).
- **`coming.toml`**, **`council.toml`**, **`votes.toml`** (optional) —
  documented in [docs/development/elections-records.md](../../docs/development/elections-records.md).

## Usage

```bash
uv run --locked python -m wahlen read <file> \
  [--key <official-key>] [--companion <field-names.xlsx>] [--instance instances/malente]

uv run --locked python -m wahlen load \
  --instance instances/malente \
  --source wahlen_bundeswahlleiterin \
  --fetched-at 2026-12-25 \
  ~/datasets/BUNDESWAHLLEITERIN/WAHLBEZIRKE/bundestag-2025/btw25_wbz.zip

uv run --locked python -m wahlen freeze \
  --instance instances/malente \
  --archive bundeswahlleiterin=~/datasets/BUNDESWAHLLEITERIN/WAHLBEZIRKE \
  --archive statistik_nord=~/datasets/STATISTIK_NORD/WAHLEN_SH \
  --archive wahlen_sh=~/datasets/WAHLEN_SH/WAHLBEZIRKE \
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
