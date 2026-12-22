# The files of a population release

What `release` writes for the dataset `bevoelkerung`. One folder per release,
named after it, never changed afterwards:

```
bevoelkerung/<release>/              <release> is core.release.label, e.g. 2026-12-17.1
  manifest.json                      the release, its source(s) (`source` and `sources`) and every
                                     dataset file below (excluding api/) with its size and SHA-256
  LICENSE.txt                        the licence of the data (DL-DE-BY-2.0) and how to credit every
                                     publisher/source
  population.csv   population.parquet
                                     published.bevoelkerung_population of this release, without release_id
  datapackage.json                   a Frictionless Data Package describing population.csv,
                                     field descriptions and units from spec/tables/
  api/                               the answers of the application's read API for this release,
                                     one JSON file per address, written by the API's own code
```

- **CSV:** UTF-8, comma, a header line, `\n` line ends; ISO 8601 dates
  (`YYYY-MM-DD`); an empty field for null. Rows are ordered by `ars`,
  then `reference_date`, ascending.
- **The data files are the dataset:** their columns are the table
  declaration in `spec/tables/published.bevoelkerung_population.yaml`,
  and whoever builds on the data builds on them.
- **Parquet:** Zstandard-compressed (`zstd`), with exact types
  mapped from `spec/tables/published.bevoelkerung_population.yaml`
  (`reference_date` as `date`, `residents`/`male`/`female` as `int32`),
  matching `population.csv` row by row and cell by cell.
- **`api/` is the API, frozen:** every answer the read API gives for
  this release, stored under the path of its address. A client reading
  these files and a client asking a running API get the same bytes, so
  `spec/api/bevoelkerung.openapi.yaml` is the one contract of both
  ([ARCHITECTURE.md](../../../ARCHITECTURE.md), "Interfaces").
- **Originals stay with the publisher:** every row carries the source
  identifier (`source_id`), the publisher's `official_url` and the `sha256`
  of the file that was read; the original files themselves are not
  redistributed.

## Versioning and address stability

- A release's label and the files under it never change once published.
- Every release stays at its address (`/daten/bevoelkerung/<label>/`,
  including its frozen answers under `/daten/bevoelkerung/<label>/api/`).
- The read API's paths begin with `/v1/`. A change that breaks a client
  gets `/v2/` beside it, never in place of it.
