# The files of a budget release

What `release` writes for the dataset `haushalt`. One folder per release,
named after it, never changed afterwards:

```
haushalt/<release>/                  <release> is core.release.label, e.g. 2026-12-17.1
  manifest.json                      the release and every file below with its size and SHA-256
  LICENSE.txt                        the licence of the data (CC BY 4.0) and how to credit it
  amounts.csv   amounts.parquet      published.haushalt_amount of this release, without release_id
  units.csv                          published.haushalt_unit, without release_id
  documents.csv                      published.haushalt_document, without release_id
  datapackage.json                   a Frictionless Data Package describing the three CSV files,
                                     field descriptions from spec/tables/
  api/                               the answers of the application's read API for this release,
                                     one JSON file per address, written by the API's own code
```

- **CSV:** UTF-8, comma, a header line, `\n` line ends; arrays joined by
  a space; booleans `true` and `false`; an empty field for null.
- **The data files are the dataset:** their columns are the table
  declarations in `spec/tables/published.haushalt_*.yaml`, and whoever
  builds on the data builds on them.
- **`api/` is the API, frozen:** every answer the read API gives for
  this release, stored under the path of its address. The portal is
  built from these files and a client of the running API gets the same
  bytes, so the OpenAPI document is the one contract of both
  ([ARCHITECTURE.md](../../../ARCHITECTURE.md), "Interfaces").
- Only tables whose check is `exact` or `rounding` are in a release.

## Versioning and address stability

- A release's label and the files under it never change once published.
- Every release stays at its address (`/daten/<label>/`, including its
  frozen answers under `/daten/<label>/api/`).
- The read API's paths begin with `/v1/`. A change that breaks a client
  gets `/v2/` beside it, never in place of it.
