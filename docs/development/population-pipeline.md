# Population pipeline: from official workbooks to database rows

> **Status:** Normative · **Scope:** anyone configuring an instance's
> population source or loading official population workbooks into PostgreSQL

Population is a dataset of its own beside the budget
([ARCHITECTURE.md](../../ARCHITECTURE.md), "The data store"). This guide
describes how archived official population workbooks (Statistischer Bericht
A I 2, fourth quarter) are read and loaded into `bevoelkerung.population`.
Starting and migrating the database is in [database.md](database.md). Every
command reads `MALENTER_DATABASE_URL` from the environment (or the gitignored
`.env` loaded by `just`) and never takes a connection string on the command
line.

## Instance configuration

Loading population figures for an instance `instances/<name>/` uses two files:

### `instance.toml`

The required `[area]` table supplies `ars` (12-digit official regional key),
`name`, and `level` (`municipality`).

The A I 2 workbooks identify municipalities by their 8-digit Amtlicher
Gemeindeschlüssel (AGS), whereas `core.area` stores the 12-digit Amtlicher
Regionalschlüssel (ARS). In Germany's official ARS layout, digits 1-5 identify
federal state, administrative region and district, digits 6-9 identify the
municipal association (Gemeindeverband / Amt), and digits 10-12 identify the
municipality. The loader derives the 8-digit AGS by dropping digits 6-9
(`ars[:5] + ars[9:]`) and refuses any workbook where that key matches zero or
more than one record.

### `sources/<id>.toml`

A population source declaration (for example `sources/population.toml`) states
the metadata written to `core.source` and the publisher's official address per
reference date:

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | Stable source identifier written to `core.source.id`. |
| `title` | yes | Official source title. |
| `publisher` | yes | Publishing office. |
| `address` | yes | Portal or source landing page URL (`base` is accepted as fallback). |
| `licence` | no | Publisher licence identifier (for example `DL-DE-BY-2.0`). |
| `terms` | no | Terms-of-use note. |
| `[files]` `"YYYY-MM-DD" = "<url>"` | yes | Publisher's own file address per reference date, recorded in `core.document.official_url`. |

## Loading population workbooks

With `MALENTER_DATABASE_URL` set (pointing at a migrated database as a login
role permitted to `SET LOCAL ROLE malenter_loader`) and the archived `.xlsx`
files on disk, load one or more workbooks with:

```sh
just population-load \
  --instance instances/<name> \
  --source population \
  --fetched-at <ISO date or timestamp> \
  /path/to/2018-12-31/*.xlsx /path/to/2019-12-31/*.xlsx ...
```

This runs `uv run --locked python -m bevoelkerung load ...`:

1. **Reads and checks every workbook before opening a transaction.** The reader
   locates the municipality sheet and the `AGS`, `Gemeinde`, `männlich`,
   `weiblich` and `insgesamt` columns by cell content rather than fixed
   positions, reads the reference date and census continuation basis
   (`Zensus 2011`, `Zensus 2022`), and verifies `male + female == total` on
   every municipality row.
2. **Matches the instance's area and declared file URL.** Each workbook must
   contain exactly one record for the instance's derived 8-digit AGS and its
   reference date must be declared under `[files]` in `sources/<id>.toml`.
3. **Writes in one transaction as `malenter_loader`.** Inside the transaction
   the loader issues `SET LOCAL ROLE malenter_loader`, ensures `core.area`,
   upserts `core.source`, records each file in `core.document` (with
   `kind = 'population'`, SHA-256, byte size, `official_url` and `pages = NULL`),
   and writes `bevoelkerung.population`:
   - **New date:** inserts one row (`inserted`).
   - **Same file again (same SHA-256):** changes nothing (`unchanged`).
   - **Different file checksum for an already-loaded date:** records the new
     file in `core.document` and replaces the `bevoelkerung.population` row,
     updating its figures, `basis`, `document_id` and `loaded_at` (`updated`).

Exits `0` after printing one summary line per file, or `1` with
`error: <reason>` on stderr (leaving the database unchanged).

## Census break

Figures through 31 December 2021 are continued from `Zensus 2011`; figures from
31 December 2022 onward are continued from `Zensus 2022`. Each row records its
census in `bevoelkerung.population.basis` so readers and downstream views do
not silently treat both halves as one unbroken time series.

## Verifying against the archive

With `POPULATION_ARCHIVE` pointing at the archived `BEVOELKERUNG_GEMEINDEN`
directory and `MALENTER_TEST_DATABASE_URL` pointing at a PostGIS superuser URL
(or via `just test-db`), the system suite loads all eight years (2018-2025) and
verifies every date, figure and census basis:

```sh
POPULATION_ARCHIVE=~/datasets/OPENDATA_SH/BEVOELKERUNG_GEMEINDEN just test-db
```
