# The files of a calendar release

What `termine release` writes for the dataset `termine`. One folder per release,
named after it, never changed afterwards:

```
termine/<release>/                   <release> is core.release.label, e.g. 2026-12-26.1
  manifest.json                      the release, its released sources and every dataset
                                     file below (excluding api/) with its size and SHA-256
  LICENSE.txt                        the licence of the compilation (CC-BY-4.0), noting
                                     that rows carrying their own licence (such as CC-BY-SA-4.0)
                                     keep that licence rather than inheriting the dataset licence
  dates.csv          dates.parquet   published.termine_date of this release, without release_id
  feeds.csv          feeds.parquet   published.termine_feed of this release, without release_id
  sources.csv        sources.parquet published.termine_source of this release, without release_id
  redirects.csv      redirects.parquet
                                     published.termine_redirect of this release, without release_id
  feed_tombstones.csv feed_tombstones.parquet
                                     published.termine_feed_tombstone of this release, without release_id
  texts.csv          texts.parquet   published.termine_text of this release, without release_id
  tags.csv           tags.parquet    published.termine_tag of this release, without release_id
  datapackage.json                   a Frictionless Data Package describing the CSV files,
                                     with field descriptions and codes from spec/tables/
  api/                               the frozen JSON answers of spec/api/termine.openapi.yaml
                                     (api/v1/dates.json, api/v1/feeds.json, api/v1/sources.json)
```

- **CSV:** UTF-8, comma, a header line, `\n` line ends; ISO 8601 dates and UTC
  timestamps; an empty field for null. Every table has a deterministic total
  row order.
- **Parquet:** Zstandard-compressed (`zstd`), matching the CSV files row by row
  and cell by cell.
- **Per-row licences:** rows carrying an incompatible licence (such as
  `CC-BY-SA-4.0` or `CC-BY-NC-ND-4.0`) keep that SPDX identifier in their
  `licence` column and never inherit the dataset's own licence.
- **Only released sources:** only sources with a `[release]` entry in their
  declaration reach `published`, the release files, the feeds or any count.
- **Published feeds and files:** `termine publish` reads exclusively from
  `published.*` (under `malenter_api` rights), writes `/abo/<feed>.ics`,
  `/abo/<feed>.xml`, `/termin/<public_id>.ics`, and `/api/v1/{dates,feeds,sources}.json`,
  verifies every `.ics` with a second independent parser before handing on any
  file, and uploads only new or changed files within its contract paths.
