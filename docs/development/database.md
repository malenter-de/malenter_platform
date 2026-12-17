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

## Running the database tests

`just test-db` starts a throwaway container on a free loopback port, waits
until it accepts connections, runs
`just test-system packages/malenter packages/haushalt` against it and removes
the container afterwards whether the tests pass or fail.

To run the same tests against an existing server, pass a superuser connection
URL in `MALENTER_TEST_DATABASE_URL`:

```sh
MALENTER_TEST_DATABASE_URL="postgresql://postgres:<password>@127.0.0.1:5433/postgres" \
  just test-system packages/malenter packages/haushalt
```

Each test creates a fresh database with a random name and drops it on
teardown. When `MALENTER_TEST_DATABASE_URL` is unset, the database system
tests skip so `just test-system` never fails for want of a running server.
