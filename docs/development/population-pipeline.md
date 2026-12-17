# Population pipeline: from official workbooks to a release folder with answers

> **Status:** Normative · **Scope:** anyone configuring an instance's
> population source or running official population workbooks through register,
> load, release and freeze

Population is a dataset of its own beside the budget
([ARCHITECTURE.md](../../ARCHITECTURE.md), "The data store"). This guide
takes an operator from archived official population workbooks (Statistischer
Bericht A I 2, fourth quarter) to a published release folder and frozen
read-API answers. Starting and migrating the database is in
[database.md](database.md). Every command reads `MALENTER_DATABASE_URL` from
the environment (or the gitignored `.env` loaded by `just`) and never takes a
connection string on the command line.

## Instance configuration

Loading, registering and releasing population figures for an instance
`instances/<name>/` uses two files:

### `instance.toml`

| Section / key | Required | Meaning |
|---|---|---|
| `[area]` `ars`, `name`, `level` | yes | 12-digit regional key (ARS), official name, and area level (`municipality`). |
| `[datasets.bevoelkerung]` `title`, `description`, `licence`, `cadence` | for `register` | Dataset catalogue entry written to `core.dataset`: title and description in the portal's language, SPDX licence identifier (e.g. `DL-DE-BY-2.0`), and cadence (`yearly`). |
| `[project]` `name` | no | Attribution name credited beside the publisher in `LICENSE.txt` (falls back to a neutral platform description when omitted). |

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
| `publisher` | yes | Publishing office (credited in `LICENSE.txt` and API answers). |
| `address` | yes | Portal or source landing page URL (`base` is accepted as fallback). |
| `licence` | no for load; required before release | Publisher licence identifier (for example `DL-DE-BY-2.0`). |
| `terms` | no | Terms-of-use note. |
| `[files]` `"YYYY-MM-DD" = "<url>"` | yes | Publisher's own file address per reference date, recorded in `core.document.official_url`. |

## Step by step

### 1. Register the dataset

```sh
just budget-register --instance instances/<name>
```

(Or directly `uv run --locked python -m malenter.register --instance instances/<name>`.)

- **Needs:** a migrated database ([database.md](database.md)),
  `[datasets.bevoelkerung]` in `instance.toml`, and `MALENTER_DATABASE_URL`
  with the **database owner's** rights (other roles cannot write
  `core.dataset`).
- **Prints / exits:** one line per `[datasets.<id>]` entry in `instance.toml`
  showing `created`, `updated` or `unchanged`, its SPDX licence, cadence and
  title. Exits `0` on success, `1` on error.
- **Person decides:** confirm the dataset's title, description, SPDX licence
  (`DL-DE-BY-2.0`) and cadence (`yearly`) before the first release.

### 2. Load population workbooks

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

### 3. Release population figures and write the dataset files

```sh
just population-release \
  --instance instances/<name> \
  --out _workspace/releases \
  --released-by "<your name>" \
  --note "<what changed>"
```

This runs `uv run --locked python -m bevoelkerung release ...`:

- **Needs:** `bevoelkerung` registered in `core.dataset` (Step 1), at least one
  loaded row for the instance's area in `bevoelkerung.population` (Step 2),
  `--released-by` set explicitly, and `MALENTER_DATABASE_URL` as a login role
  that may `SET LOCAL ROLE malenter_release`.
- **Does:** opens a single transaction as `malenter_release`, writes a new row
  in `core.release` and `published.release` with label `YYYY-MM-DD.<n>`, copies
  the instance's area's rows from `bevoelkerung.population` into
  `published.bevoelkerung_population`, and atomically writes
  `<out>/bevoelkerung/<label>/` containing `population.csv`,
  `population.parquet`, `datapackage.json`, `LICENSE.txt` (crediting the
  publisher under the source's licence) and `manifest.json`
  ([spec/release/bevoelkerung/README.md](../../spec/release/bevoelkerung/README.md)).
  Earlier releases in the database and on disk are left untouched. Releasing
  when no rows exist for the area fails with an error message and writes
  nothing.
- **Person decides:** verify legal clearance and attribution terms
  ([ARCHITECTURE.md](../../ARCHITECTURE.md), "Release") before putting your
  name in `--released-by`.

### 4. Freeze read-API answers

```sh
just population-freeze \
  --release <label or latest> \
  --out _workspace/releases/bevoelkerung/<label>/api
```

This runs `uv run --locked python -m bevoelkerung freeze ...`:

- **Needs:** a committed release in `published.*` (Step 3),
  `MALENTER_DATABASE_URL` with at least `malenter_api` rights, and the OpenAPI
  contract ([spec/api/bevoelkerung.openapi.yaml](../../spec/api/bevoelkerung.openapi.yaml);
  override with `--spec <path>` if needed).
- **Source attribution metadata:** the contract requires a `source` object
  (`title`, `publisher`, `address`, `licence`) on every answer, while
  `published.release` and `published.bevoelkerung_population` do not store
  source title, publisher or landing-page address and `malenter_api` cannot
  read `core.source`. When `--out` is `<release_dir>/api`, `freeze` reads
  `source` from the sibling `<release_dir>/manifest.json` written in Step 3,
  checks its metadata against `published.release`, verifies the SHA-256
  checksums of the release files, and compares `LICENSE.txt` byte for byte
  against the rendered attribution for `source`. When freezing to another
  directory without a sibling manifest, pass
  `--manifest <release_dir>/manifest.json`.
- **Prints / exits:** validates every frozen answer (`listPopulationAreas` at
  `v1/population.json` and `getPopulation` at `v1/population/<ars>.json`)
  against the OpenAPI contract before writing, prunes stale `*.json` files
  under `<out>/v1/population/` on re-freeze, and prints
  `wrote <N> files to <out>`. Exits `0` on success, `1` with
  `error: <reason>` on stderr on any error (leaving `--out` untouched on
  validation failure).

## Census break

Figures through 31 December 2021 are continued from `Zensus 2011`; figures from
31 December 2022 onward are continued from `Zensus 2022`. Each row records its
census in `bevoelkerung.population.basis`, `published.bevoelkerung_population.basis`
and `PopulationFigure.basis` so readers and downstream views do not silently
treat both halves as one unbroken time series.

## Verifying against PostgreSQL and the archive

With `MALENTER_TEST_DATABASE_URL` pointing at a PostGIS superuser URL (or via
`just test-db`), the system suite migrates a fresh database, registers
`bevoelkerung`, loads workbooks, releases into `published`, verifies every file
in the release folder against
[spec/release/bevoelkerung/README.md](../../spec/release/bevoelkerung/README.md),
and freezes and validates the answers under `malenter_api`:

```sh
just test-db
```

With `POPULATION_ARCHIVE` also pointing at the archived `BEVOELKERUNG_GEMEINDEN`
directory, the archive system test loads all eight years (2018-2025) and
verifies every date, figure and census basis:

```sh
POPULATION_ARCHIVE=~/datasets/OPENDATA_SH/BEVOELKERUNG_GEMEINDEN just test-db
```
