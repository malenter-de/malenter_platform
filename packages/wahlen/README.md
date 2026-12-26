# `wahlen`

Application package turning neutral `election_files` readings into checked
read-API answers matching [`spec/api/wahlen.openapi.yaml`](../../spec/api/wahlen.openapi.yaml),
without requiring a database.

## Modules

- `wahlen.model` — plain frozen row types and reading adapter (`reading_to_election_input`).
- `wahlen.places` — `places.toml` parser (date-range `elections = { from, to }` periods and single-election `election = "<slug>"` overrides with comparability/break rules), unit-to-place assignment, break and unresolved rules.
- `wahlen.parties` — national party registry plus instance local voter groups and option mapping.
- `wahlen.checks` / `wahlen.checks_second` — arithmetic, completeness, mapping and unit-by-unit/party-by-party `second_source` checks with accepted-reason overrides and `not_compared` reporting.
- `wahlen.math_rules` / `wahlen.anomalies` — half-up rounding, folding, basis, comparability and reading anomaly-note rules.
- `wahlen.seats` — official municipal seat extraction (regular, awarded, direct seats, women and men) without ever computing seats from votes.
- `wahlen.answers` — pure answer builders for all ten frozen operations (`listElectionAreas`, `getElections`, `getElection`, `getHistory`, `getTurnoutHistory`, `listPlaces`, `getPlace`, `getComingElections`, `getCouncil`, `getDirectVotes`).
- `wahlen.records` / `wahlen.council` / `wahlen.votes` — strict readers and checks for optional `coming.toml`, `council.toml` and `votes.toml`, election seat and gap cross-checks, and 120-day/past freshness checks.
- `wahlen.instance` — reads `instances/<name>/elections/` (`sources.toml`, `places.toml`, `gaps.toml` and optional `parties.toml`, `checks.toml`, `coming.toml`, `council.toml`, `votes.toml`) plus reviewed `[[intake.exceptions]]` from `instance.toml`.
- `wahlen.reader` — runs every `election_files` reader behind `malenter.intake` and `malenter.sandbox` (reading coded CSV companions in a separate single-file sandbox first and handing the validated mapping as data).
- `wahlen.freeze` / `python -m wahlen` — `read` inspects one election file inside the sandbox and emits neutral JSON, `freeze` verifies SHA-256 (including companion workbooks), runs checks/OpenAPI validation and exports deterministic JSON across named per-publisher archive roots (reading up to four files side by side), and `records` checks record freshness and past dates.

## Usage

```bash
uv run --locked python -m wahlen read <file> \
  [--key <official-key>] [--companion <field-names.xlsx>] [--instance instances/malente]

uv run --locked python -m wahlen freeze \
  --instance instances/malente \
  --archive bundeswahlleiterin=~/datasets/BUNDESWAHLLEITERIN/WAHLBEZIRKE \
  --archive statistik_nord=~/datasets/STATISTIK_NORD/WAHLEN_SH \
  --archive wahlen_sh=~/datasets/WAHLEN_SH/WAHLBEZIRKE \
  --out _workspace/wahlen_api

uv run --locked python -m wahlen records --instance instances/malente
```

Or via `just elections-freeze --instance instances/malente --archive bundeswahlleiterin=<folder> --archive statistik_nord=<folder> --archive wahlen_sh=<folder> --out <folder>` (for instances without named archive roots, a single `--archive <folder>` still works).
Operator guide for maintaining `coming.toml`, `council.toml` and `votes.toml`:
[docs/development/elections-records.md](../../docs/development/elections-records.md).
