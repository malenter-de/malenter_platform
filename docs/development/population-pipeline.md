# Population pipeline: from official files to a release folder with answers

> **Status:** Normative · **Scope:** anyone configuring an instance's
> population sources or running official population workbooks and
> regional-database time-series CSVs through register, load, release and freeze

Population is a dataset of its own beside the budget
([ARCHITECTURE.md](../../ARCHITECTURE.md), "The data store"). This guide
takes an operator from archived official population files — quarterly municipal
workbooks (Statistischer Bericht A I 2, fourth quarter) and, optionally, a
historical regional-database time-series CSV export — to a published release
folder and frozen read-API answers. Starting and migrating the database is in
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
| `[[area.former_keys]]` `ars`, `valid_to`, `valid_from`, `evidence`, `evidence_en` | no | Optional former 12-digit regional keys of the same municipality (`valid_to` required, `valid_from` optional, non-empty `evidence` and `evidence_en`, contiguous without overlaps or gaps); used by elections via `malenter.instance.ars_on_date`, while population continues reading `[area].ars`. A merger of several municipalities needs several keys at once and a declared sum, and is refused, not guessed. |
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

A population source declaration (for example `sources/population.toml` for A I 2
workbooks and `sources/population_history.toml` for a historical
regional-database time-series CSV) states the metadata written to `core.source`
and the publisher's official file addresses:

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | Stable source identifier written to `core.source.id` and `published.bevoelkerung_population.source_id`. |
| `dataset` | recommended (`"bevoelkerung"`) | Dataset the source file belongs to (`"bevoelkerung"`). Source files belonging to another dataset declare their own `dataset = "…"` so multi-dataset loaders skip foreign sources cleanly. |
| `format` | no (default `"workbook"`) | `"workbook"` (annual A I 2 `.xlsx` workbooks) or `"timeline_csv"` (regional-database multi-year `;`-delimited UTF-8 CSV export). |
| `title` | yes | Official source title. |
| `publisher` | yes | Publishing office (credited in `LICENSE.txt` and API answers). |
| `address` | yes | Portal or source landing page URL (`base` is accepted as fallback). |
| `licence` | no for load; required before release | Publisher licence identifier (for example `DL-DE-BY-2.0`). |
| `terms` | no | Terms-of-use note. |
| `area_name` | no (`timeline_csv` only) | Expected municipality name in the CSV header; defaults to `[area] name` from `instance.toml`. |
| `dataset` | no | `"bevoelkerung"`. Needed beside a `format`: readers of another dataset pass the file over. |
| `workbook_source` | no (`timeline_csv` only) | Companion workbook source id (e.g. `"population"`) whose declared reference dates must already be loaded in the database before the CSV can be loaded, guaranteeing overlap verification for every workbook year. |
| `[files]` | yes | For `"workbook"`: `"YYYY-MM-DD" = "<url>"` per reference date. For `"timeline_csv"`: `export = "<url>"` for the CSV export. Recorded in `core.document.official_url`. |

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

### 2. Load population workbooks (`format = "workbook"`)

```sh
just population-load \
  --instance instances/<name> \
  --source population \
  --fetched-at <ISO date or timestamp> \
  /path/to/2018-12-31/*.xlsx /path/to/2019-12-31/*.xlsx ...
```

This runs `python -m bevoelkerung load ...`:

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
   - **Same source, same file again (same SHA-256):** changes nothing (`unchanged`).
   - **Same source, different checksum for an already-loaded date:** records the
     new file in `core.document` and replaces the `bevoelkerung.population` row,
     updating its figures, `basis`, `document_id` and `loaded_at` (`updated`).
     When another population source (such as the historical time-series CSV) is
     already loaded for the same area and the corrected workbook changes
     `residents` or `basis`, the loader refuses the update unless an updated
     timeline CSV proving agreement is passed via `--verify-timeline <csv>`:
     ```sh
     just population-load \
       --instance instances/<name> \
       --source population \
       --fetched-at <ISO date or timestamp> \
       --verify-timeline /path/to/2000-2025/770 \
       /path/to/corrected_2023.xlsx
     ```
     A workbook for a year after the last one the loaded CSV covers needs no
     such proof and loads without the option. A CSV passed with it must hold the
     workbook's year; without that year the load fails.
     If the updated CSV also revised historical years (before the workbook
     years), load the updated CSV afterwards with
     `just population-load --instance instances/<name> --source population_history ...`
     so those historical rows update as well while every workbook year is
     re-verified.
   - **Different source already loaded:** verifies that both sources agree
     identically on `residents` and `basis` (rolling back on any disagreement),
     then upgrades the row to the workbook with its `male`/`female` breakdown
     and workbook `document_id` (`updated`).

Exits `0` after printing one summary line per file, or `1` with
`error: <reason>` on stderr (leaving the database unchanged).

### 3. Load a historical time-series CSV (`format = "timeline_csv"`)

```sh
just population-load \
  --instance instances/<name> \
  --source population_history \
  --fetched-at <ISO date or timestamp> \
  /path/to/2000-2025/770
```

This runs `python -m bevoelkerung load ...` for the second
source:

1. **Reads and checks the CSV before opening a transaction.** The reader
   decodes UTF-8 (with optional BOM) semicolon-delimited rows, locates the
   `Zeit`/`Anzahl` header and `Insgesamt` (plus any age-group `Anzahl` columns)
   by cell content, verifies that the age-group counts sum to `Insgesamt` on
   every row and that no calendar year is missing between the first and last
   row (nor hidden after a blank line), reads the municipality name and
   reference day/month (`31.12.`) from the header lines, and parses every
   census continuation interval from the file's own footnote
   (`Volkszählung 1987`, `Zensus 2011`, `Zensus 2022`). Age-group counts are
   used only for the row-sum check and are not stored in the population table.
2. **Matches the instance's area and declared export URL.** The CSV's area name
   must match `area_name` in `sources/population_history.toml` (or `[area] name`
   in `instance.toml`), and `[files].export` supplies `core.document.official_url`.
3. **Verifies overlap with workbooks and writes in one transaction.**
   - **Workbooks must be loaded first and covered in full when `workbook_source`
     is declared:** before any row is written, the loader checks that every
     reference date listed under `[files]` in the companion workbook source
     (2018–2025) is present both in the CSV and in `bevoelkerung.population`
     from that workbook source. Loading a CSV that omits a declared workbook
     year, or loading on a fresh database or with any declared workbook
     missing, fails with `LoadError` before writing any row.
   - **Years not yet in `bevoelkerung.population` (e.g. 2000–2017):** inserts
     one row per reference date with `male = NULL`, `female = NULL`, `basis`
     set from the footnote, and the CSV's `document_id` (`inserted`).
   - **Years already loaded from the workbook source (2018–2025):** proves that
     both sources agree identically on `residents` and `basis` — if any year
     disagrees, the entire transaction rolls back and nothing is written. When
     every overlapping year agrees, the workbook rows stay untouched with their
     `male`/`female` counts and workbook `document_id` (`verified`).
   - **Re-loading the same CSV:** historical rows stay `unchanged` and
     overlapping workbook rows stay `verified`.

### 4. Release population figures and write the dataset files

```sh
just population-release \
  --instance instances/<name> \
  --out _workspace/release \
  --released-by "<your name>" \
  --note "<what changed>"
```

This runs `python -m bevoelkerung release ...`:

- **Needs:** `bevoelkerung` registered in `core.dataset` (Step 1), at least one
  loaded row for the instance's area in `bevoelkerung.population` (Steps 2–3),
  `--released-by` set explicitly, and `MALENTER_DATABASE_URL` as a login role
  that may `SET LOCAL ROLE malenter_release`.
- **Does:** opens a single transaction as `malenter_release`, writes a new row
  in `core.release` and `published.release` with label `YYYY-MM-DD.<n>`, copies
  every source cited by the release into `published.source` and the instance's
  area's rows from `bevoelkerung.population` into
  `published.bevoelkerung_population` (recording `source_id`, `official_url`
  and `sha256` per row; migration `0013`), and atomically writes
  `<out>/bevoelkerung/<label>/` containing `population.csv`,
  `population.parquet`, `datapackage.json`, `LICENSE.txt` (crediting every
  source and publisher) and `manifest.json` (naming both the primary `source`
  and the full `sources` list;
  [spec/release/bevoelkerung/README.md](../../spec/release/bevoelkerung/README.md)).
  Earlier releases in the database and on disk are left untouched. Releasing
  when no rows exist for the area fails with an error message and writes
  nothing.
- **Person decides:** verify legal clearance and attribution terms
  ([ARCHITECTURE.md](../../ARCHITECTURE.md), "Release") before putting your
  name in `--released-by`.

### 5. Freeze read-API answers

```sh
just population-freeze \
  --release <label or latest> \
  --out _workspace/release/bevoelkerung/<label>/api
```

This runs `python -m bevoelkerung freeze ...`:

- **Needs:** a committed release in `published.*` (Step 4),
  `MALENTER_DATABASE_URL` with at least `malenter_api` rights, and the OpenAPI
  contract ([spec/api/bevoelkerung.openapi.yaml](../../spec/api/bevoelkerung.openapi.yaml);
  override with `--spec <path>` if needed).
- **Reads:** `published.release`, `published.source` and
  `published.bevoelkerung_population` only (`SELECT` under `malenter_api`), so
  `--out` may point to `<release_dir>/api` or any other directory.
- **Prints / exits:** validates every frozen answer (`listPopulationAreas` at
  `v1/population.json` and `getPopulation` at `v1/population/<ars>.json`,
  including `sources` and per-figure `source_id`, `official_url` and `sha256`)
  against the OpenAPI contract before writing, prunes stale `*.json` files
  under `<out>/v1/population/` on re-freeze, and prints
  `wrote <N> files to <out>`. Exits `0` on success, `1` with
  `error: <reason>` on stderr on any error (leaving `--out` untouched on
  validation failure).

## Census breaks

Figures across the 2000–2025 series span three census continuation bases:

- **Through 31 December 2010:** `Volkszählung 1987`
- **31 December 2011 through 31 December 2021:** `Zensus 2011`
- **31 December 2022 onward:** `Zensus 2022`

Each row records its census in `bevoelkerung.population.basis`,
`published.bevoelkerung_population.basis` and `PopulationFigure.basis` so
breaks are visible directly in the data without reading a footnote, and
downstream views do not silently treat separate census eras as one unbroken
time series.

## Verifying against PostgreSQL and the archive

With `MALENTER_TEST_DATABASE_URL` pointing at a PostGIS superuser URL (or via
`just test-db`), the system suite migrates a fresh database through migration
`0013`, registers `bevoelkerung`, loads single- and two-source inputs, verifies
overlap agreement and rollback on mismatch, releases into `published`, verifies
every file in the release folder against
[spec/release/bevoelkerung/README.md](../../spec/release/bevoelkerung/README.md),
and freezes and validates the answers under `malenter_api`:

```sh
just test-db
```

With `POPULATION_ARCHIVE` pointing at `BEVOELKERUNG_GEMEINDEN` and
`POPULATION_HISTORY_ARCHIVE` pointing at `BEVOELKERUNGSSTAND_MALENTE`, the
archive system tests verify all eight workbooks (2018–2025), all 26 historical
rows (2000–2025), exact agreement on every overlapping year, and the full
two-source load into PostgreSQL:

```sh
POPULATION_ARCHIVE=~/datasets/OPENDATA_SH/BEVOELKERUNG_GEMEINDEN \
POPULATION_HISTORY_ARCHIVE=~/datasets/OPENDATA_SH/BEVOELKERUNGSSTAND_MALENTE \
just test-db
```
