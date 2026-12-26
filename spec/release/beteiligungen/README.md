# The files of a holdings release (`beteiligungen`)

What `release` writes for the dataset `beteiligungen`. One folder per release,
named after it, never changed afterwards:

```
beteiligungen/<release>/                 <release> is core.release.label, e.g. 2026-12-26.1
  manifest.json                          the release, its source(s) and every dataset file
                                         below (excluding api/) with its size and SHA-256
  LICENSE.txt                            the licence of the data and how to credit every publisher
  organisations.csv   organisations.parquet
                                         published.organisation of this release, without release_id
  organisation_relations.csv   organisation_relations.parquet
                                         published.organisation_relation of this release, without release_id
  facts.csv   facts.parquet              published.beteiligungen_fact of this release, without release_id
  checks.csv   checks.parquet            published.beteiligungen_check of this release, without release_id
  datapackage.json                       Frictionless Data Package describing every CSV file with
                                         field descriptions and units from spec/tables/
  api/                                   frozen read-API answers for this release, one JSON file
                                         per x-frozen: true address in spec/api/beteiligungen.openapi.yaml
```

- **CSV:** UTF-8, comma, a header line, `\n` line ends; ISO 8601 dates
  (`YYYY-MM-DD`); an empty field for null. Rows are deterministically ordered.
- **Parquet:** Zstandard-compressed (`zstd`), matching the CSV files row by row.
- **`api/` is the API, frozen:** `api/v1/organisations.json`,
  `api/v1/organisations/{ars}.json`, and `api/v1/organisations/{ars}/{key}.json`.
- **Originals stay with the publisher:** every fact row names `official_url`,
  `document_sha256` and `page` or `source_line`; original PDFs are never
  redistributed.
