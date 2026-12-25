# The files of a finance-statistics release

What `release` writes for the dataset `finanzstatistik`. One folder per
release, named after it, never changed afterwards:

```
finanzstatistik/<release>/           <release> is core.release.label, e.g. 2026-12-18.1
  manifest.json                      the release, its sources and every dataset file below
                                     (excluding api/) with its size and SHA-256
  LICENSE.txt                        the dataset licence (stricter of the sources' licences,
                                     e.g. DL-DE-BY-2.0) and per-source credits (naming CC0-1.0
                                     and CC-PDM-1.0 sources as well, noting no credit is
                                     required for them)
  indicators.csv   indicators.parquet
                                     published.finanzstatistik_indicator of this release,
                                     without release_id
  datapackage.json                   a Frictionless Data Package describing indicators.csv,
                                     field descriptions from spec/tables/
  api/                               the answers of the application's read API for this release,
                                     one JSON file per address, written by the API's own code
```

- **CSV:** UTF-8, comma, a header line, `\n` line ends; decimal `value`
  in plain fixed-point form (`numeric(18,2)`, dot decimal separator, no
  thousands separator, no scientific notation); an empty field for null.
  Rows are ordered by `ars`, `fiscal_year`, `indicator`, `source_key`,
  ascending.
- **The data files are the dataset:** their columns are the table
  declaration in `spec/tables/published.finanzstatistik_indicator.yaml`,
  and whoever builds on the data builds on them.
- **Parquet:** Zstandard-compressed (`zstd`), with exact types mapped
  from `spec/tables/published.finanzstatistik_indicator.yaml`
  (`fiscal_year` as `int32`, `value` as `decimal(18, 2)`), matching
  `indicators.csv` row by row and cell by cell.
- **Mixed licences:** a release may combine sources under different
  licences (for example `DL-DE-BY-2.0`, `CC0-1.0` and `CC-PDM-1.0`). Each row
  in `indicators.csv` and `indicators.parquet` records its own source's SPDX
  licence in `licence`; `LICENSE.txt` names every source and its licence
  (crediting attribution-requiring sources and naming `CC0-1.0` and
  `CC-PDM-1.0` sources for provenance while noting that neither requires
  credit); the dataset-level licence in `manifest.json` and `datapackage.json`
  is the stricter licence declared in `core.dataset`.
- **`api/` is the API, frozen:** every answer the read API gives for
  this release, stored under the path of its address. A client reading
  these files and a client asking a running API get the same bytes, so
  `spec/api/finanzstatistik.openapi.yaml` is the one contract of both
  ([ARCHITECTURE.md](../../../ARCHITECTURE.md), "Interfaces"). Each
  series carries an additive `breaks` list populated from
  `published.finanzstatistik_break` when a released span crosses a
  document-proven methodological, population-basis or source break,
  exact fixed-point `value_exact` (and integer `value_cents` for euro
  amounts alongside deprecated `value`), publisher file lists in
  `sources[].files`, per-series `summary` (first, newest, highest,
  lowest, interior gaps, comparable spans, unbroken tail and step
  changes), and area-level `history` selections backed by the
  release-time check stored in `published.finanzstatistik_history_check`
  (migration `0026`). `finanzstatistik.freeze` refuses a release missing
  `published.finanzstatistik_history_check`, and the portal refuses to
  build from a frozen folder lacking `history` or `sources[].files`.
- **Originals stay with the publisher:** every row carries the
  publisher's `official_url`, the `sha256` of the file that was read, and
  (where the figure came from a single PDF page, such as a municipal budget
  bylaw) its 1-based `page`; the original workbooks, PDFs and CSV exports are
  not redistributed.

## Versioning and address stability

- A release's label and the files under it never change once published.
- Every release stays at its address (`/daten/finanzstatistik/<label>/`,
  including its frozen answers under `/daten/finanzstatistik/<label>/api/`).
- The read API's paths begin with `/v1/`. A change that breaks a client
  gets `/v2/` beside it, never in place of it.
