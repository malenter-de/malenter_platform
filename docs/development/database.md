# Database: start, migrate and test

> **Status:** Normative · **Scope:** anyone running the local database,
> migrations or database tests

The platform's database runs in a container described by
[deploy/compose.yml](../../deploy/compose.yml), bound to `127.0.0.1` only
([ARCHITECTURE.md](../../ARCHITECTURE.md), "The data store"). The table
contracts live in [spec/tables/](../../spec/tables/).

## Starting and stopping the database

1. Copy [deploy/.env.example](../../deploy/.env.example) to `deploy/.env`
   (gitignored) and set `POSTGRES_PASSWORD`. Compose refuses to start without
   it.
2. Start the container and wait until it is ready:

   ```sh
   just db-up
   ```

3. Stop the container while keeping its data volume:

   ```sh
   just db-down
   ```

## Migrating

1. Export `MALENTER_DATABASE_URL` (or put it in the gitignored `.env` at the
   repository root, which `just` loads) pointing to the database as its
   superuser:

   ```sh
   export MALENTER_DATABASE_URL="postgresql://malenter:<password>@127.0.0.1:5433/malenter"
   ```

2. Apply all pending migrations:

   ```sh
   just db-migrate
   ```

   `uv run python -m malenter db upgrade` runs the same command directly, and
   `uv run python -m malenter db current` prints the revision currently
   applied.

### Numbering a migration

Several sessions write into one linear chain. A migration gets its number when
its branch is merged into `main`, not when it is begun; whoever comes second
sets theirs on the new head and renumbers. A database that serves (sapling's)
is migrated from `main` only.

### Who runs migrations

- **Every migration is run by a database superuser** (such as `malenter` in
  the Compose setup). Alembic stores its revision state in
  `public.alembic_version`, which belongs to the migrating superuser rather
  than `malenter_owner`, so a non-superuser login role cannot run
  `just db-migrate` directly.
- **Schema objects in revisions after `0003`** must be created as
  `malenter_owner`. Revision `0003` transfers ownership of `core`, `haushalt`,
  `intake` and `published` (and all tables, views and sequences in them) to
  `malenter_owner` and binds `ALTER DEFAULT PRIVILEGES FOR ROLE malenter_owner`
  to that role; revision `0004` adds `bevoelkerung`, revision `0009` adds
  `finanzstatistik`, revision `0028` adds `termine`, and revision `0033` adds
  `wahlen` and revision `0035` adds `beteiligungen` the same way. Any later
  revision that creates a table, view or sequence in
  those schemas wraps that DDL in `SET LOCAL ROLE malenter_owner;` and
  `RESET ROLE;` inside its `upgrade()`: new objects are owned by
  `malenter_owner` and inherit the default privileges regardless of which
  superuser connects, and `RESET ROLE` restores the superuser before Alembic
  updates `public.alembic_version`.

## Roles and privileges

The migrations maintain four `NOLOGIN` roles (see
[ARCHITECTURE.md](../../ARCHITECTURE.md), "Release"). After revision `0002`,
their rights are pinned table by table in the database test suite:

| Role | Schemas (`USAGE`) | Table and sequence rights |
|---|---|---|
| `malenter_owner` | `public`, owns `core`, `haushalt`, `bevoelkerung`, `finanzstatistik`, `beteiligungen`, `termine`, `wahlen`, `intake`, `published` | Owns every object in the platform schemas; carries the `ALTER DEFAULT PRIVILEGES` rules for future tables and sequences. |
| `malenter_loader` | `public`, `core`, `haushalt`, `bevoelkerung`, `finanzstatistik`, `beteiligungen`, `termine`, `wahlen`, `intake` | `SELECT` on all of `core` (including `core.area_level`); `INSERT` only on `core.area` (with `USAGE, SELECT` on `core.area_id_seq`) and `core.area_relation` (no `UPDATE`/`DELETE` on either); `SELECT, INSERT, UPDATE` (no `DELETE`) on `core.organisation` (with `core.organisation_id_seq`); `SELECT, INSERT, UPDATE, DELETE` on `core.organisation_relation` (with `core.organisation_relation_id_seq`), `core.source`, `core.document` (with `core.document_id_seq`), `core.dataset_document_source` and all tables/views in `haushalt`, `bevoelkerung`, `finanzstatistik`, `beteiligungen`, `termine`, `wahlen` and `intake` (with their sequences, including `wahlen.party_id_seq` for municipality-scoped local parties in `wahlen.party`). Read-only on `core.area_level`, `core.dataset` and `core.release`; no access to `published`. |
| `malenter_release` | `public`, `core`, `haushalt`, `bevoelkerung`, `finanzstatistik`, `beteiligungen`, `termine`, `wahlen`, `published` | `SELECT` on `core`, `haushalt`, `bevoelkerung`, `finanzstatistik`, `beteiligungen`, `termine` and `wahlen`; `SELECT, INSERT, UPDATE, DELETE` on `core.release` (with `core.release_id_seq`) and all tables in `published` (including `published.organisation`, `published.organisation_relation`, `published.beteiligungen_fact`, `published.beteiligungen_check`, `published.bevoelkerung_population`, `published.finanzstatistik_indicator`, `published.termine_*` and `published.wahlen_*`, with their sequences). No access to `intake`. |
| `malenter_api` | `published` only | `SELECT` on tables in `published` (including `published.organisation`, `published.organisation_relation`, `published.beteiligungen_fact`, `published.beteiligungen_check`, `published.termine_*` and `published.wahlen_*`), nothing elsewhere, and no `TEMPORARY` table creation. |

## Changes outside the platform schemas

The database is meant for the platform alone; do not run `just db-migrate`
against a database shared with another application. Beyond the eight schemas
`core`, `haushalt`, `bevoelkerung`, `finanzstatistik`, `termine`, `wahlen`, `intake` and `published`, a migration makes these changes:

- Installs the `postgis` extension in `public` and creates the four
  cluster-wide `NOLOGIN` roles (`malenter_owner`, `malenter_loader`,
  `malenter_release`, `malenter_api`). Both stay in place on `downgrade base`.
- Stores Alembic's revision table (`alembic_version`) in `public`.
- Revokes `PUBLIC` privileges on every non-system schema in the database
  (`public`, plus PostGIS schemas such as `topology`, `tiger` and `tiger_data`
  when present) and revokes `TEMPORARY` on the database from `PUBLIC`, while
  granting `USAGE` on `public` only to `malenter_owner`, `malenter_loader` and
  `malenter_release` so `malenter_api` cannot inherit access outside
  `published`.
- On `downgrade base` from revision `0003` or later, revision `0003`'s
  downgrade revokes those `public` grants from the platform roles and restores
  **only** `USAGE` on `public` and `TEMPORARY` on the database to PostgreSQL's
  defaults for `PUBLIC` — prior ACLs are not snapshotted and `PUBLIC` rights on
  other schemas (such as `topology`, `tiger` or `tiger_data`) are not restored.
  Because revision `0001` is immutable, stopping at `0002` after downgrading
  from `0003` leaves `PUBLIC` (and therefore `malenter_api`) with `USAGE` on
  `public` and `TEMPORARY` until upgraded back to `0003`; conversely,
  downgrading a database that never reached `0003` straight to `base` leaves
  revision `0001`'s `PUBLIC` revocations in place.

## Rebuilding an empty database (`just pipeline`)

The local PostgreSQL database has no separate dump-based backup: **rebuilding
an empty database from the archived originals and the instance files is its
backup**. Every document loaded into `haushalt`, `bevoelkerung`,
`finanzstatistik` and `wahlen`, its archive path, its `fetched_at` date, its
load order and every archived file left out on purpose (with its `skip_reason`)
is declared in the instance directory (`instances/<name>/instance.toml`
(`[archives]`), `instances/<name>/sources/budget_documents.state.json`, the
instance's `sources/*.toml` files, and `instances/<name>/elections/sources.toml`)
together with shared package catalogues (for `wahlen`,
`packages/wahlen/src/wahlen/data/catalogue/{country,states/<key>}/`). Nothing
is kept only in memory or in code.

### Dry run (`--plan`)

Inspect the exact sequence of commands without touching the database or writing
any file:

```sh
just pipeline --instance instances/<name> --plan
```

Before printing or running a single step, `just pipeline` checks every archive
folder in both directions: a listed document absent from the archive or an
archived document absent from the instance list aborts immediately (a database
without an election or document it should hold is worse than a stop).

### Full rebuild into an empty database

After a real loss, `just db-up` starts an empty database. `just db-down` and
`just db-up` do **not**: the volume keeps the data, and a load on top of old rows
proves nothing. To rehearse the rebuild, create a second database on the same
server (`create database malenter_rebuild`) and drop it afterwards.

Rehearsed on 2026-12-23 (before `wahlen` joined the pipeline): 71 steps in
about seven minutes, all four CSV files byte-identical to the releases of the
time. With `wahlen` wired in with its release command, `--plan` schedules 102
steps (the 71 existing steps plus 30 `wahlen-load` steps and 1
`wahlen-data-release` step, and `--compare` checks `wahlen`'s content and
check CSVs alongside the other datasets).

The rebuild restores the documents' content, not the history of releases:
`core.release` starts again at `<today>.1`, and the earlier releases with their
labels are the GitHub releases. Do not publish a rebuilt release under a label
that is already taken there.

Export `MALENTER_DATABASE_URL` pointing
at it as its superuser, and write to a **fresh** `--out` directory (an empty
database numbers its first release of the day `<today>.1`, so pointing `--out`
at `_workspace/release` when today's `.1` already exists there is refused
before the first load):

```sh
just pipeline \
  --instance instances/<name> \
  --out /var/tmp/malenter-rebuild \
  --released-by "<your name>" \
  --note "Full rebuild from archived originals"
```

Default archive folders come from `[archives]` in
`instances/<name>/instance.toml` (each dataset key points to its dataset root,
so later archived version folders sit beside earlier ones). Override the
datasets root with `--archive-root <dir>` or individual archive folders with
repeatable `--archive <key>=<dir>`.

`just pipeline` discovers installed datasets from their `dataset.toml`
manifests (`malenter.datasets` entry points, without importing any application
or reader package) and chains their declared commands in order — no second
loader, no publishing:

1. `just db-migrate` (applies all migrations to `MALENTER_DATABASE_URL`).
2. Dataset registration: every active dataset's declared `[commands.register]`
   step (for example `just budget-register`, which sets `registers_all = true`
   and registers every `[datasets.<id>]` entry in `core.dataset`), plus
   `just dataset-register` (`python -m malenter.register`) whenever an active
   dataset declares no register command of its own and no active register
   command sets `registers_all = true`.
3. Every declared load command (such as `budget-load`, `population-load`,
   `finance-stats-load`, `wahlen-load`) in `(source.order, document.order)` order (plans
   before their supplements, population workbooks before the historical
   timeline CSV, primary election files before `wahlen-sh.de` second sources).
4. Each active dataset's declared optional release, freeze, and proof commands
   in manifest `order` (for example `budget-release --require-complete`,
   `budget-freeze` and `budget-proof` for `haushalt`; `population-release` and
   `population-freeze` for `bevoelkerung`; `finance-stats-release` and
   `finance-stats-freeze` for `finanzstatistik`; `wahlen-data-release` for
   `wahlen`, which exports both the open files and the frozen `api/` folder). A
   dataset that omits `[commands.release]` is loaded normally, noted in one line
   of `--plan`, and omitted from release and `--compare` so live rebuilds and
   `--compare` finish cleanly for the released datasets.

If a source file under `instances/<name>/sources/*.toml` names an unknown
dataset or one whose package is not installed, `just pipeline` reports that
source file and skips it (accounting for files it lists in any shared archive),
runs every known dataset to the end, prints the skipped datasets first in its
summary (and at the top of `--plan`), and exits `1`.

If any step of a known dataset exits non-zero — including `budget-release
--require-complete` when any loaded plan is left unreleased or a supplementary
budget is held back — `just pipeline` stops immediately, prints the document's
name (for load steps) and the single `just ...` command that repeats that step.
Warnings emitted on `stderr` by succeeding steps are forwarded to `stderr`. It
never creates a GitHub release or uploads anything.

### Verifying byte-for-byte identity (`--compare`)

Pass `--compare <release folder>` (repeatable) to compare the newly written
release CSVs — `amounts.csv` (and `units.csv`), `population.csv`,
`indicators.csv`, and for `wahlen` the ten core CSVs plus the eleven
`when_in_baseline` CSVs (the two older reference files `reference_turnout.csv`
and `references.csv`, together with the nine tables added by migration `0046`)
whenever present in the baseline — byte by byte against an earlier release:
either a release root containing
`<dataset>/<label>/` for every active dataset, one or more single-dataset
release folders (e.g. `_workspace/release/haushalt/<label>`), or explicit
`<dataset>=<folder>` arguments:

```sh
just pipeline \
  --instance instances/<name> \
  --out /var/tmp/malenter-rebuild \
  --released-by "<your name>" \
  --compare _workspace/release
```

With a release root, every active dataset must have a baseline there (a missing
dataset fails rather than passing silently). Every matching file is reported as
byte-identical together with its baseline path; on any mismatch,
`just pipeline` prints the file name, 1-based line number, byte offset and
differing lines and exits `1`.

### Adding a new document (one entry in one file)

For a new official country-wide or statewide election file, archive the file
in `~/code/infra/datasets` and add **one entry in one file** under
`packages/wahlen/src/wahlen/data/catalogue/{country,states/<two-digit-key>}/elections_<kind>.toml`
(or under `instances/<name>/elections/sources.toml` for a municipality- or
county-only file); `just pipeline` derives every election load step and
companion workbook automatically without repeating `[[load.documents]]`.

For a budget plan, supplementary budget or annual accounts document of a
further year (for example `2027`), archive the new version folder in the
budget dataset catalogue (for example
`2027-02-20/Finanzen/Haushaltsplan_2027.pdf` inside `MALENTE_DE/HAUSHALT`,
see [sources.md](sources.md)) and add **one entry in one file** — `documents[]`
in `instances/<name>/sources/budget_documents.state.json` (either by running
`python -m malenter.discover --update` and adding `archive_path`, `fetched_at`
and `order`, or by appending the entry directly):

```json
{
  "url": "https://www.example.invalid/Finanzen/Haushaltsplan_2027.pdf",
  "title": "",
  "found_on": "https://www.example.invalid/finanzen",
  "kind": "budget_plan",
  "year": 2027,
  "bytes": 31000000,
  "last_modified": "Mon, 15 Feb 2027 10:00:00 GMT",
  "etag": null,
  "archive_path": "2027-02-20/Finanzen/Haushaltsplan_2027.pdf",
  "fetched_at": "2027-02-20",
  "order": 17
}
```

Because `[archives].budget` points to the budget dataset root, `archive_path`
starts with the version folder (`2027-02-20/...`) and no existing entry needs
to move. Subsequent `malenter.discover --update` runs preserve `archive_path`,
`fetched_at`, `order` and `skip_reason` on unchanged entries — including
archived documents the publisher later removes (`withdrawn: true`). When a
publisher replaces a document at the **same** address, `--update` preserves the
previously archived version as a `withdrawn: true` entry with `skip_reason` and
emits a fresh active entry without `archive_path` so the old file is never
silently loaded under the new metadata; add `archive_path`, `fetched_at` and
`order` to the new entry after archiving the new version, and both entries
survive subsequent `--update` runs. An archived document that is intentionally
not loaded (such as an official notice, annex-only PDF, or superseded version)
carries `archive_path` and `skip_reason` instead of `fetched_at` and `order`.

For `[files]` sources (`population.toml`, `population_history.toml`,
`core_budget_debt.toml`, `real_tax_comparison.toml`, `wegweiser_finances.toml`),
add the publisher URL under `[files]` and one `[[load.documents]]` entry
(`path` + `fetched_at`, or `path` + `skip_reason`) in that same source TOML
file. A standalone budget bylaw archived inside the shared budget dataset also
gets a `skip_reason` entry in `budget_documents.state.json` beside its `[files]`
and `[[load.documents]]` entries in `budget_bylaw_tax_rates.toml`.

## Loading a budget plan

With `MALENTER_DATABASE_URL` set (pointing at the database as a role with
`malenter_loader` rights) and the schema migrated, load an archived budget
document with:

```sh
just budget-load \
  --instance instances/<name> \
  --source <id> \
  --plan-year <year> \
  --fetched-at <ISO date or time> \
  path/to/Haushaltsplan_<year>.pdf
```

This runs `python -m haushalt load ...`, dispatches the file to the sandboxed
reader configured under `[load].reader` in `instances/<name>/sources/<id>.toml`
(default `budget_pdf`) to produce the core neutral reading format
([`spec/readings/budget_reading.md`](../../spec/readings/budget_reading.md)),
matches the file against `instances/<name>/sources/<id>.state.json`, checks that
`--plan-year` matches a year carried by the reading (refusing a mismatched year
before writing anything), and writes the reading in one transaction. Loading the
same document again under the same `--plan-year` creates a new `haushalt.load`
row while leaving earlier loads untouched; `haushalt.current_load` keeps the
newest load per `(document_id, plan_year)`. For a two-year budget document
(*Doppelhaushalt*) carrying two plan years in one file, run `budget-load` once
for each `--plan-year` (the load summary notes the remaining plan year(s) in the
document); both loads then stand side by side in `haushalt.current_load` and in
every released `published.haushalt_*` table. Every table is stored regardless of
its check status (`exact`, `rounding`, `sums_only`, `unchecked`, `failed`,
`incomplete`); if an item omits `item_kind` and cannot be classified by the
state profile's rule, that item's line and amounts are left out (not stored in
`haushalt.line` or `haushalt.amount`), named in `haushalt.plan_table.check_notes`,
and the table is marked `incomplete`. Form-free readings receive `sums_only` or
`unchecked` (never `exact`), and the release decides what is published.

If upgrading from revision `0031` to `0032` aborts because an existing
`core.document` carries pre-`0032` `haushalt.load` rows under more than one
`plan_year` (a superseded wrong-year load from before two-year budgets), inspect
its loads as the database owner (`SELECT id, plan_year, loaded_at FROM
haushalt.load WHERE document_id = <id> ORDER BY loaded_at, id`) and delete the
superseded wrong-year load. The foreign keys do not cascade, so its rows go from
the innermost table outwards, in one transaction:

<!-- wrong-year-load:begin -->
```sql
BEGIN;
DELETE FROM haushalt.amount WHERE line_id IN (
    SELECT l.id FROM haushalt.line l
    JOIN haushalt.plan_table t ON t.id = l.table_id
    WHERE t.load_id = :load_id);
DELETE FROM haushalt.line WHERE table_id IN (
    SELECT id FROM haushalt.plan_table WHERE load_id = :load_id);
DELETE FROM haushalt.plan_table WHERE load_id = :load_id;
DELETE FROM haushalt.unit WHERE load_id = :load_id;
DELETE FROM haushalt.load WHERE id = :load_id;
COMMIT;
```
<!-- wrong-year-load:end -->

A foreign-key error on the last statement means that a supplementary budget was
loaded on top of this load (`amends_load_id`); that load goes first, the same
way. The current load and `published.*` stay untouched. Then re-run
`just db-migrate`.

## Releasing budget plans

With `MALENTER_DATABASE_URL` set (pointing at the database as a login role that
may `SET LOCAL ROLE malenter_release` — for example the database owner or a
member of `malenter_release`) and `haushalt` registered in `core.dataset`
(`just budget-register --instance instances/<name>`, see
[budget-pipeline.md](budget-pipeline.md)), release the checked current
loads of an instance with:

```sh
just budget-release \
  --instance instances/<name> \
  --out _workspace/release \
  --released-by "<your name>" \
  --note "Initial release"
```

`--released-by` is required: who released is said, never guessed.

This runs `python -m haushalt.release ...` inside a single
transaction after switching to `SET LOCAL ROLE malenter_release` so the release
cannot write to `haushalt.*` or `core.*` beyond `core.release`. For each loaded
plan year it takes the latest current load, leaves out tables whose check is
`failed` or `incomplete` as well as any reviewed `[[hold_back]]` entries in
`instances/<name>/corrections.toml`, checks that every parent unit's result
totals equal the sum of its leaves, and writes `core.release` and `published.*`
for every passing plan. Plans that do not add up stay out and are reported with
their offending units.

Once the database transaction commits, the dataset files (`amounts.csv`,
`units.csv`, `documents.csv`, `LICENSE.txt` and `manifest.json`) are placed
under `<out>/haushalt/<label>/` (see
[spec/release/haushalt/README.md](../../spec/release/haushalt/README.md)). A
second release creates a new release label (`YYYY-MM-DD.<counter>`) and leaves
earlier releases untouched. The command exits `0` when at least one plan was
released and `1` otherwise; with `--require-complete`, which `just pipeline`
passes, it also exits `1` when a plan or a supplementary budget was left out.

## Running the database tests

`just test-db` starts a throwaway container on a free loopback port, waits
until it accepts connections, runs
`just test-system packages/malenter` together with every installed dataset
package discovered by `python -m malenter datasets --packages`
against it and removes the container afterwards whether the tests pass or fail.
Loading population workbooks is documented in
[population-pipeline.md](population-pipeline.md), official finance
statistics in [finance-stats-pipeline.md](finance-stats-pipeline.md), and
election files (`just wahlen-load --instance instances/<name> --source <id>
--fetched-at <date> <file>`) in [packages/wahlen/README.md](../../packages/wahlen/README.md).

On GitHub the `full` job of `ci.yml` runs them too: `scripts/ci-setup.sh`
starts the same container there, and a database test without a server fails in
that job instead of being skipped.

To run the same tests against an existing server, pass a superuser connection
URL in `MALENTER_TEST_DATABASE_URL`:

```sh
MALENTER_TEST_DATABASE_URL="postgresql://malenter:<password>@127.0.0.1:5433/postgres" \
  just test-system packages/malenter packages/haushalt packages/bevoelkerung packages/finanzstatistik
```

Each test creates a fresh database with a random name and drops it on
teardown. When `MALENTER_TEST_DATABASE_URL` is unset, the database system
tests skip so `just test-system` never fails for want of a running server.

## Running the archive tests (`just test-archive`)

Tests that read the real archived PDFs, workbooks and CSV exports are skipped
during `just test` when the archive environment variables are unset. To run
them against the instance's default archive folders from `instance.toml`
(`[archives]`):

```sh
just test-archive
```

`just test-archive` sets every archive environment variable declared under
`[[test_archives]]` in the installed dataset packages' `dataset.toml` manifests
from `[archives]`, fails immediately (red, never a skip) if any archive folder
is missing, and dynamically selects every test under `packages/` requesting one
of the declared archive fixtures via `malenter._archive_plugin`. A new dataset
that adds another archive fixture declares it in its own `dataset.toml`
(`[[test_archives]]`) and registers its `malenter.datasets` entry point — no
change in `packages/malenter` is needed. The PostgreSQL-backed
archive tests skip when `MALENTER_TEST_DATABASE_URL` is unset; export
`MALENTER_TEST_DATABASE_URL` (pointing at a superuser URL) to run them as well.
Pass `--instance instances/<name>` when a checkout holds multiple instances, or
forward pytest arguments after `--`.
