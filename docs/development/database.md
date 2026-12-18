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
  to that role; revision `0004` adds `bevoelkerung` and revision `0009` adds
  `finanzstatistik` the same way. Any later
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
| `malenter_owner` | `public`, owns `core`, `haushalt`, `bevoelkerung`, `finanzstatistik`, `intake`, `published` | Owns every object in the six platform schemas; carries the `ALTER DEFAULT PRIVILEGES` rules for future tables and sequences. |
| `malenter_loader` | `public`, `core`, `haushalt`, `bevoelkerung`, `finanzstatistik`, `intake` | `SELECT` on all of `core`; `INSERT` only on `core.area` (with `USAGE, SELECT` on `core.area_id_seq`, no `UPDATE`/`DELETE`); `SELECT, INSERT, UPDATE, DELETE` on `core.source`, `core.document` (with `core.document_id_seq`) and all tables/views in `haushalt`, `bevoelkerung` (including `bevoelkerung.population` and its sequence), `finanzstatistik` (including `finanzstatistik.indicator` and its sequence) and `intake` (with their sequences). Read-only on `core.dataset` and `core.release`; no access to `published`. |
| `malenter_release` | `public`, `core`, `haushalt`, `bevoelkerung`, `finanzstatistik`, `published` | `SELECT` on `core`, `haushalt`, `bevoelkerung` and `finanzstatistik`; `SELECT, INSERT, UPDATE, DELETE` on `core.release` (with `core.release_id_seq`) and all tables in `published` (including `published.bevoelkerung_population` and `published.finanzstatistik_indicator`, with their sequences). No access to `intake`. |
| `malenter_api` | `published` only | `SELECT` on tables in `published` (including `published.bevoelkerung_population` and `published.finanzstatistik_indicator`), nothing elsewhere, and no `TEMPORARY` table creation. |

## Changes outside the platform schemas

The database is meant for the platform alone; do not run `just db-migrate`
against a database shared with another application. Beyond the six schemas
`core`, `haushalt`, `bevoelkerung`, `finanzstatistik`, `intake` and `published`, a migration makes these changes:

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

## Loading a budget plan

With `MALENTER_DATABASE_URL` set (pointing at the database as a role with
`malenter_loader` rights) and the schema migrated, load a budget PDF with:

```sh
just budget-load \
  --instance instances/<name> \
  --source <id> \
  --plan-year <year> \
  --fetched-at <ISO date or time> \
  path/to/Haushaltsplan_<year>.pdf
```

This runs `uv run --locked python -m haushalt load ...`, parses the PDF with
`budget_pdf`, matches the file against `instances/<name>/sources/<id>.state.json`,
and writes the reading in one transaction. Loading the same document again
creates a new `haushalt.load` row while leaving earlier loads untouched;
`haushalt.current_load` advances to the new load. Every parsed table is stored
regardless of its check status (`exact`, `rounding`, `failed`, `incomplete`);
the release decides what is published.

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
  --out _workspace/releases \
  --released-by "<your name>" \
  --note "Initial release"
```

`--released-by` is required: who released is said, never guessed.

This runs `uv run --locked python -m haushalt.release ...` inside a single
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
released and `1` otherwise.

## Running the database tests

`just test-db` starts a throwaway container on a free loopback port, waits
until it accepts connections, runs
`just test-system packages/malenter packages/haushalt packages/bevoelkerung packages/finanzstatistik`
against it and removes the container afterwards whether the tests pass or fail.
Loading population workbooks is documented in
[population-pipeline.md](population-pipeline.md), and loading official finance
statistics in [finance-stats-pipeline.md](finance-stats-pipeline.md).

To run the same tests against an existing server, pass a superuser connection
URL in `MALENTER_TEST_DATABASE_URL`:

```sh
MALENTER_TEST_DATABASE_URL="postgresql://malenter:<password>@127.0.0.1:5433/postgres" \
  just test-system packages/malenter packages/haushalt packages/bevoelkerung packages/finanzstatistik
```

Each test creates a fresh database with a random name and drops it on
teardown. When `MALENTER_TEST_DATABASE_URL` is unset, the database system
tests skip so `just test-system` never fails for want of a running server.
