# Finance-statistics pipeline: from official files to a release folder with answers

> **Status:** Normative · **Scope:** anyone configuring an instance's official
> finance-statistics sources or running core-budget debt tables (PDF and XLSX),
> Realsteuervergleich tables (XLSX and verified PDF transcription), municipal
> budget bylaw tax rates (PDF and dual-evidenced scan transcription) and
> Wegweiser Kommune exports through register, load, release and freeze

Official finance statistics form a dataset of their own (`finanzstatistik`)
beside the municipality's own budget and population
([ARCHITECTURE.md](../../ARCHITECTURE.md), "The data store"). The figures are
compiled by external statistical bodies from municipal accounts and are never
mixed into `haushalt.*`; because statistical definitions, coverage, reporting
dates and census population bases differ, they can differ from the
municipality's own budget plans and annual accounts — and two independent
statistical sources can differ from one another as well. Starting and migrating
the database is documented in [database.md](database.md). Every command reads
`MALENTER_DATABASE_URL` from the environment (or the gitignored `.env` loaded
by `just`) and never takes a connection string on the command line.

## Instance configuration

Registering, loading and releasing official finance statistics for an instance
`instances/<name>/` uses `instance.toml`, one source file per statistical
publication under `instances/<name>/sources/<id>.toml`, and (where scanned
historical PDF tables exist without a text layer) an arithmetically checked
transcription CSV beside the source file.

### `instance.toml`

| Section / key | Required | Meaning |
|---|---|---|
| `[area]` `ars`, `name`, `level` | yes | 12-digit regional key (ARS), official name, and area level (`municipality`), as in [population-pipeline.md](population-pipeline.md). |
| `[[area.former_keys]]` `ars`, `valid_to`, `valid_from`, `evidence`, `evidence_en` | no | Optional former 12-digit regional keys of the same municipality, as in [population-pipeline.md](population-pipeline.md); finance statistics continues reading `[area].ars`. |
| `[datasets.finanzstatistik]` `title`, `description`, `licence`, `cadence` | for `register` | Dataset catalogue entry written to `core.dataset`: title and description in the portal's language, stricter SPDX licence identifier across the mixed sources (`DL-DE-BY-2.0` when combining `DL-DE-BY-2.0` and `CC0-1.0`), and cadence (`yearly`). |
| `[project]` `name` | no | Attribution name credited beside the publishers in `LICENSE.txt` (falls back to a neutral platform description when omitted). |

### `sources/<id>.toml`

Ten source `format` values are supported:

| `format` | Files accepted | `[files]` layout |
|---|---|---|
| `"debt_table"` | Both `.pdf` (2009–2020) and `.xlsx` (2021+) core-budget debt municipality tables, dispatched by suffix | `"YYYY" = "<url>"` per fiscal year |
| `"debt_xlsx"` | `.xlsx` core-budget debt tables only | `"YYYY" = "<url>"` per fiscal year |
| `"debt_pdf"` | `.pdf` core-budget debt tables only | `"YYYY" = "<url>"` per fiscal year |
| `"realsteuer_table"` | Both `.xlsx` (2012+) Realsteuervergleich L II 7 workbooks and `.csv` verified scanned-PDF transcriptions (2004–2011), dispatched by suffix | `"YYYY" = "<url>"` per fiscal year |
| `"realsteuer_xlsx"` | `.xlsx` Realsteuervergleich workbooks only | `"YYYY" = "<url>"` per fiscal year |
| `"realsteuer_csv"` | `.csv` verified Realsteuervergleich transcriptions only | `"YYYY" = "<url>"` per fiscal year |
| `"bylaw_table"` | Both `.pdf` (standalone `Haushaltssatzung` or plan-embedded bylaw with readable text) and `.csv` dual-evidenced scanned-bylaw transcriptions, dispatched by suffix | `"YYYY" = "<url>"` per fiscal year |
| `"bylaw_pdf"` | `.pdf` municipal budget bylaws with readable text only | `"YYYY" = "<url>"` per fiscal year |
| `"bylaw_csv"` | `.csv` dual-evidenced scanned-bylaw transcriptions only | `"YYYY" = "<url>"` per fiscal year |
| `"wegweiser_csv"` | Wegweiser Kommune multi-year Latin-1 CSV export | `export = "<url>"` (and optionally `definitions = "<url>"`) |

Common fields in `sources/<id>.toml`:

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | Stable source identifier written to `core.source.id` and `finanzstatistik.indicator.source_id`. |
| `dataset` | recommended (`"finanzstatistik"`) | Dataset the source file belongs to (`"finanzstatistik"`). Source files under `sources/` belonging to another dataset declare their own `dataset = "…"` (for example `"bevoelkerung"` or `"haushalt"`) and are skipped by `load_all_sources`. |
| `format` | yes | One of the ten formats above. |
| `title` | yes | Official publication title. |
| `publisher` | yes | Publishing body. |
| `address` | yes | Publisher or portal landing page URL (`base` accepted as fallback). |
| `licence` | no for load; required before release | SPDX licence identifier (e.g. `DL-DE-BY-2.0`, `CC0-1.0`). |
| `terms` | no | Terms-of-use note. |
| `state_code` | required for state-internal keys (`Schlüssel für Gem./Gv.`, district+municipality) | 2-digit federal state code (e.g. `"01"`) verified against `instance.toml`'s `area.ars[:2]` so a state-internal table cannot be loaded against another state's instance. |
| `area_name` | required for `wegweiser_csv` | Exact municipality header line expected in the Wegweiser CSV (e.g. `"<Name> (im Landkreis <District>)"`). Because the CSV carries no regional key, the loader refuses any file whose header names another area. |
| `[files]` | yes | Official publisher URLs recorded in `core.document.official_url`. Multi-year debt PDFs (e.g. 2009/2010) declare the same URL under both years. |
| `[[breaks]]` | no | Document-proven series breaks: `fiscal_year` (first year on the new basis), `kind` (`definition`, `population_basis`, or `source`), `indicators` (list of catalogue codes), `text_de` and `text_en` (one plain sentence each). |

## Step by step

### 1. Register the dataset

```sh
just budget-register --instance instances/<name>
```

(Or directly `uv run --locked python -m malenter.register --instance instances/<name>`.)

- **Needs:** a migrated database ([database.md](database.md), through migration
  `0016` for `published.finanzstatistik_break` and nullable `page`),
  `[datasets.finanzstatistik]` in
  `instance.toml`, and `MALENTER_DATABASE_URL` with the **database owner's**
  rights (other roles cannot write `core.dataset`).
- **Prints / exits:** one line per `[datasets.<id>]` entry in `instance.toml`
  showing `created`, `updated` or `unchanged`, its SPDX licence, cadence and
  title. Exits `0` on success, `1` on error.

### 2. Load core-budget debt tables (`debt_table`: 2009–2020 PDFs and 2021–2024 XLSXs)

```sh
just finance-stats-load \
  --instance instances/malente \
  --source core_budget_debt \
  --fetched-at 2026-12-18 \
  ~/datasets/OPENDATA_SH/SCHULDEN_KERNHAUSHALTE/2009-2010/*.pdf \
  ~/datasets/OPENDATA_SH/SCHULDEN_KERNHAUSHALTE/2011/*.pdf \
  ~/datasets/OPENDATA_SH/SCHULDEN_KERNHAUSHALTE/2012/*.pdf \
  ~/datasets/OPENDATA_SH/SCHULDEN_KERNHAUSHALTE/2013/*.pdf \
  ~/datasets/OPENDATA_SH/SCHULDEN_KERNHAUSHALTE/2014/*.pdf \
  ~/datasets/OPENDATA_SH/SCHULDEN_KERNHAUSHALTE/2015/*.pdf \
  ~/datasets/OPENDATA_SH/SCHULDEN_KERNHAUSHALTE/2016/*.pdf \
  ~/datasets/OPENDATA_SH/SCHULDEN_KERNHAUSHALTE/2017/*.pdf \
  ~/datasets/OPENDATA_SH/SCHULDEN_KERNHAUSHALTE/2018/*.pdf \
  ~/datasets/OPENDATA_SH/SCHULDEN_KERNHAUSHALTE/2019/*.pdf \
  ~/datasets/OPENDATA_SH/SCHULDEN_KERNHAUSHALTE/2020/*.pdf \
  ~/datasets/OPENDATA_SH/SCHULDEN_KERNHAUSHALTE/2021/*.xlsx \
  ~/datasets/OPENDATA_SH/SCHULDEN_KERNHAUSHALTE/2022/*.xlsx \
  ~/datasets/OPENDATA_SH/SCHULDEN_KERNHAUSHALTE/2023/*.xlsx \
  ~/datasets/OPENDATA_SH/SCHULDEN_KERNHAUSHALTE/2024/*.xlsx
```

This runs `python -m finanzstatistik load ...`:

1. **Reads and checks every PDF and XLSX before opening a transaction.**
   - **PDF reader (`debt_pdf_reader.py`, 2009–2020):** locates year blocks
     (including combined two-year tables such as 2009/2010), every column
     header and its currency unit (`1 000 Euro` vs `volle Euro`) strictly by
     header text rather than fixed column positions — handling column swaps
     between `darunter Kassenkredite` and `davon beim nicht-öffentlichen /
     öffentlichen Bereich` across editions — and refuses any unknown column
     head. Scales `1 000 Euro` amounts to whole euros (keeping the source
     precision in `source_wording`) and checks `non_public_total +
     public_sector_total == total` within one displayed thousand-euro unit.
   - **XLSX reader (`debt_reader.py`, 2021+):** locates the municipality table
     sheet, merged headers and unit by cell content. For workbooks that report
     only debt to the non-public sector without an overall `Insgesamt` block
     (2021), it emits only the three matching non-public indicators
     (`debt_non_public_total`, `debt_investment_credits`, `debt_cash_credits`)
     and leaves 2021 absent from `debt_core_total`, `debt_core_per_resident`,
     `debt_core_yoy_pct`, and `debt_public_sector_total`; `debt_non_public_total`
     provides an unbroken 2012–2024 bridge.
2. **Matches the instance's area by regional key.** From the 12-digit ARS in
   `instance.toml` the loader derives the 8-digit AGS (`ars[:5] + ars[9:]`).
   For state-internal 8-digit `Schlüssel für Gem./Gv.` keys (excluding district
   administrations `xxx00100` and association administrations `xxx999xx`), the
   source must declare `state_code` matching `ars[:2]`, and the loader matches
   `key[:6] == ags[2:]`. For `AGS` tables it matches the full 8-digit AGS.
3. **Writes atomically as `malenter_loader`.** Inside one transaction it issues
   `SET LOCAL ROLE malenter_loader`, ensures `core.area` and `core.source`,
   records each file in `core.document` (`kind = 'finance_statistics'`,
   SHA-256, byte size, `official_url`, `pages = NULL`), and writes
   `finanzstatistik.indicator` (idempotent when document, indicator set, units,
   values and page are unchanged; replaces a source's year rows whenever the
   checksum, indicator set, unit, value or page changes — so correcting a
   transcription CSV and re-running `load` rewrites the year in place).

### 3. Load Realsteuervergleich L II 7 tables (`realsteuer_table`: 2004–2011 transcription and 2012–2024 XLSXs)

```sh
just finance-stats-load \
  --instance instances/malente \
  --source real_tax_comparison \
  --fetched-at 2026-12-22 \
  instances/malente/sources/real_tax_comparison_2004_2011.csv \
  ~/datasets/OPENDATA_SH/REALSTEUERVERGLEICH/2012/*.xlsx \
  ~/datasets/OPENDATA_SH/REALSTEUERVERGLEICH/2013/*.xlsx \
  ~/datasets/OPENDATA_SH/REALSTEUERVERGLEICH/2014/*.xlsx \
  ~/datasets/OPENDATA_SH/REALSTEUERVERGLEICH/2015/*.xlsx \
  ~/datasets/OPENDATA_SH/REALSTEUERVERGLEICH/2016/*.xlsx \
  ~/datasets/OPENDATA_SH/REALSTEUERVERGLEICH/2017/*.xlsx \
  ~/datasets/OPENDATA_SH/REALSTEUERVERGLEICH/2018/*.xlsx \
  ~/datasets/OPENDATA_SH/REALSTEUERVERGLEICH/2019/*.xlsx \
  ~/datasets/OPENDATA_SH/REALSTEUERVERGLEICH/2020/*.xlsx \
  ~/datasets/OPENDATA_SH/REALSTEUERVERGLEICH/2021/*.xlsx \
  ~/datasets/OPENDATA_SH/REALSTEUERVERGLEICH/2022/*.xlsx \
  ~/datasets/OPENDATA_SH/REALSTEUERVERGLEICH/2023/*.xlsx \
  ~/datasets/OPENDATA_SH/REALSTEUERVERGLEICH/2024/*.xlsx
```

1. **Transcription CSV loader (`read_real_tax_transcription`, 2004–2011):** reads
   an instance's checked-in transcription CSV for scanned PDF years. Each row
   carries the original PDF's filename, SHA-256, byte size and page range,
   matches `instance.area.ars`, and is refused if any arithmetic check fails
   (`revenue ≈ base × rate / 100` within 2 EUR, `ga + gb + gw == real_total`,
   `capacity_total + shares - levy == strength`, and all three printed
   per-resident figures). Each year is recorded in `core.document` with its own
   original PDF SHA-256 and publisher `official_url`.
2. **XLSX workbook reader (`read_real_tax_workbook`, 2012–2024):** locates the
   municipality sheet (`Tab.5.3`, `Tab.6`, `Tab. 6`) and every column strictly
   by header text (refusing unknown columns), tracks independent cities and
   2-/3-digit district heading rows, accepts revised-value markers (`r `),
   verifies every arithmetic check on every municipality row, derives
   `property_tax_b_per_resident` using the row's own resident count, and emits
   both combined `shared_taxes_share` and separate `income_tax_share` /
   `turnover_tax_share`.

### 4. Load municipal budget bylaw tax rates (`bylaw_table`: 2020–2026 PDFs)

```sh
just finance-stats-load \
  --instance instances/malente \
  --source budget_bylaw_tax_rates \
  --fetched-at 2026-12-16 \
  ~/datasets/MALENTE_DE/HAUSHALT/2026-12-16/Finanzen/haushaltssatzung2020.pdf \
  ~/datasets/MALENTE_DE/HAUSHALT/2026-12-16/Aktuelles/Amtl._Bekanntmachungen/2021/27.12.2021/haushaltssatzung_bekanntmachung.pdf \
  ~/datasets/MALENTE_DE/HAUSHALT/2026-12-16/Finanzen/Haushaltssatzung_2022.pdf \
  ~/datasets/MALENTE_DE/HAUSHALT/2026-12-16/Finanzen/Haushaltssatzung_Gemeinde_Malente_fuer_das_Haushaltsjahr_2023.pdf \
  ~/datasets/MALENTE_DE/HAUSHALT/2026-12-16/Satzungen/Finanzen_Steuern/Haushaltssatzung_Gemeinde_Malente_fuer_das_Haushaltsjahr_2024.pdf \
  ~/datasets/MALENTE_DE/HAUSHALT/2026-12-16/Finanzen/Haushaltssatzung_2025_01.pdf \
  ~/datasets/MALENTE_DE/HAUSHALT/2026-12-16/Finanzen/Haushaltssatzung_2026.pdf
```

1. **PDF bylaw reader (`read_bylaw_pdf`):** scans the opening pages of either
   a standalone enacted `Haushaltssatzung` PDF or a full `Haushaltsplan` PDF,
   locates the non-supplementary `Haushaltssatzung … für das Haushaltsjahr
   YYYY` heading and its `Hebesätze` section strictly by printed wording and
   visual row alignment, matches the municipality name against the instance,
   extracts all three assessment rates (`bylaw_property_tax_a_rate`,
   `bylaw_property_tax_b_rate`, `bylaw_trade_tax_rate`), and records both the
   document's SHA-256 and the 1-based PDF `page` in `finanzstatistik.indicator`
   (migration `0016`). Scanned, CID-garbled, draft (including placeholder
   resolution dates such as `xx.xx.xxxx`), supplementary or incomplete PDFs are
   refused.
2. **Dual-evidenced transcription CSV (`read_bylaw_transcription`):** when a
   municipality's bylaw page exists only as a scan without readable text, an
   instance may provide a UTF-8 CSV transcription declaring the scanned PDF's
   `document_filename`, `document_sha256`, `document_bytes` and `page` **plus**
   a second printed place (`evidence_document`, `evidence_sha256`,
   `evidence_page`, such as the preliminary report or next plan). Rows lacking
   valid second-place evidence are refused; a year without evidence stays
   absent. Correcting a value or page in the CSV and re-running `load` updates
   the stored rows even though the scanned PDF's SHA-256 is unchanged.
3. **Overlap check against official real-tax statistics:** whenever both the
   municipality's budget bylaws and Realsteuervergleich L II 7 cover the same
   fiscal year (2020–2024 for Malente), `load` reports any tax-rate
   disagreement as a warning (so correcting both sources for an overlapping
   year never deadlocks) and `release` refuses to publish until property tax A,
   property tax B and trade tax rates agree with `0` tolerance.
4. **Shared `core.document` rows and moved addresses:** when a bylaw PDF or
   transcription references a full `Haushaltsplan` PDF whose SHA-256 is already
   registered in `core.document` under another source (such as `haushalt`), the
   loader reuses that existing `core.document` row untouched provided its
   `official_url` matches (a differing `official_url` on a foreign source's
   document is refused). When the publisher moves an unchanged file registered
   under the **same** source, updating `[files]` and reloading updates
   `core.document.official_url` in place. Each `finanzstatistik.indicator` row
   still carries its own `source_id` and `page`.

### 5. Load a Wegweiser Kommune CSV export (`wegweiser_csv`: 2006–2024)

```sh
just finance-stats-load \
  --instance instances/malente \
  --source wegweiser_finances \
  --fetched-at 2026-12-18 \
  ~/datasets/WEGWEISER_KOMMUNE/FINANZEN_MALENTE/2026-12-18/*.csv
```

1. **Verifies area, header years and indicator catalogue.** Decodes Latin-1
   semicolon-delimited rows, checks the municipality header against
   `area_name`, reads years from the `Indikatoren` header, maps every row label
   through `indicators.py`, and refuses unknown rows.
2. **Skips `k.A.` cells and writes transactionally.** Only non-null values are
   written; re-loading the same CSV is a no-op; loading a revised CSV replaces
   that source's rows for every year present in the file.

### 6. Release finance-statistics figures and write the dataset files

```sh
just finance-stats-release \
  --instance instances/malente \
  --out _workspace/release \
  --released-by "<your name>" \
  --note "<what changed>"
```

This runs `python -m finanzstatistik release ...`:

- **Needs:** `finanzstatistik` registered in `core.dataset` (Step 1), at least
  one loaded row for the instance's area in `finanzstatistik.indicator`, every
  source declaring a valid SPDX `licence` and URI `address`, `--released-by`
  set explicitly, and `MALENTER_DATABASE_URL` allowed to `SET LOCAL ROLE
  malenter_release`. Releasing an older state without the new debt PDFs or
  Realsteuer files continues to work unchanged.
- **Does:** opens a single transaction as `malenter_release`, writes a new row
  in `core.release` and `published.release` (`YYYY-MM-DD.<n>`), copies every
  source used into `published.source`, copies the area's rows into
  `published.finanzstatistik_indicator`, writes every declared `[[breaks]]`
  entry whose `fiscal_year` falls inside `(first_year, last_year]` of a
  released `(ars, indicator, source_key)` series into
  `published.finanzstatistik_break`, computes and stores the area's
  release-time history verification summary (primary series selections,
  verified tax-rate overlap years and transition year, break count and
  non-public-only debt years) in `published.finanzstatistik_history_check`
  (migration `0026`), and atomically writes
  `<out>/finanzstatistik/<label>/` (`indicators.csv`, `indicators.parquet`,
  `datapackage.json`, `LICENSE.txt` and `manifest.json`;
  [spec/release/finanzstatistik/README.md](../../spec/release/finanzstatistik/README.md)).

### 7. Freeze read-API answers

```sh
just finance-stats-freeze \
  --release <label or latest> \
  --out _workspace/release/finanzstatistik/<label>/api
```

- **Needs:** a committed release in `published.*` (Step 5),
  `MALENTER_DATABASE_URL` with at least `malenter_api` rights, and
  [spec/api/finanzstatistik.openapi.yaml](../../spec/api/finanzstatistik.openapi.yaml).
- **Reads:** `published.release`, `published.source`,
  `published.finanzstatistik_indicator`, `published.finanzstatistik_break`
  and `published.finanzstatistik_history_check`
  only (`SELECT` under `malenter_api`).
- **Writes:** contract-validated `v1/finance-stats.json` and
  `v1/finance-stats/<ars>.json` carrying exact `value_exact` (and integer
  `value_cents` for euro amounts alongside deprecated `value`), publisher
  file lists in `sources[].files`, optional `breaks`, per-series `summary`
  (extrema, gaps, comparable spans and unbroken tail), and area-level
  `history` verified against `published.finanzstatistik_history_check`
  (aborting freeze if the check row is missing or stale).

## Cross-source comparison check

When two sources measure the same concept — core-budget debt per resident
(`debt_core_per_resident` vs `wegweiser_debt_core_per_resident`), property tax
B revenue per resident (`property_tax_b_per_resident` vs
`grundsteuer_b_per_resident`), and the three real-tax assessment rates
(`bylaw_property_tax_a_rate` vs `property_tax_a_rate`,
`bylaw_property_tax_b_rate` vs `property_tax_b_rate`, `bylaw_trade_tax_rate` vs
`trade_tax_rate`) — each source keeps its own indicator series.
`finanzstatistik.compare` (`compare_observations`, `compare_indicator_rows`,
`verify_tax_rate_agreement`, `format_comparison_report`) compares per-resident
euro pairs against whole-euro rounding (`<= 0.50 EUR`) and real-tax assessment
rate pairs for exact agreement (`0 percent` tolerance). `load`
warns about any disagreement on overlapping tax-rate years, and `release`
refuses it. Run the full
comparison report directly against any committed release under `malenter_api`:

```sh
just finance-stats-compare --release latest
```

## Finance indicator catalogue

Every row written to `finanzstatistik.indicator` carries one of the 57 codes
declared in `packages/finanzstatistik/src/finanzstatistik/indicators.py` (8
from the core-budget debt table, 16 from the Realsteuervergleich L II 7 report,
3 from the municipality's budget bylaws, and 30 from Wegweiser Kommune;
overlapping concepts across sources keep distinct codes).

| Code | Unit | English label | German label | Source wording |
|---|---|---|---|---|
| `debt_core_total` | `EUR` | Core budget debt (total) | Verschuldung im Kernhaushalt insgesamt | Insgesamt – volle Euro / 1 000 Euro (Statistisches Amt) |
| `debt_core_per_resident` | `EUR_per_resident` | Core budget debt per resident | Verschuldung im Kernhaushalt je Einwohnerin und Einwohner | Insgesamt – Betrag je Einwohner:in in Euro / pro Kopf in Euro (Statistisches Amt) |
| `debt_core_yoy_pct` | `percent` | Core budget debt year-on-year change | Veränderung der Verschuldung im Kernhaushalt gegenüber Vorjahr | Insgesamt – Veränd. gegenüber Vorjahr in % (Statistisches Amt) |
| `debt_non_public_total` | `EUR` | Debt to non-public sector (total) | Schulden beim nicht-öffentlichen Bereich insgesamt | davon beim nicht-öffentlichen Bereich – insgesamt, 1 000 Euro / volle Euro (Statistisches Amt) |
| `debt_investment_credits` | `EUR` | Investment credits (non-public sector) | Investitionskredite beim nicht-öffentlichen Bereich | davon beim nicht-öffentlichen Bereich – davon Investitions-kredite, 1 000 Euro / volle Euro (Statistisches Amt) |
| `debt_cash_credits` | `EUR` | Cash credits (non-public sector) | Kassenkredite beim nicht-öffentlichen Bereich | davon beim nicht-öffentlichen Bereich – davon Kassen-kredite, 1 000 Euro / volle Euro (Statistisches Amt) |
| `debt_cash_credits_total` | `EUR` | Cash credits (total, core budget) | Kassenkredite im Kernhaushalt insgesamt | darunter Kassenkredite (1 000 Euro) / Summe nicht-öffentlicher und öffentlicher Kassenkredite, 1 000 Euro / volle Euro (Statistisches Amt) |
| `debt_public_sector_total` | `EUR` | Debt to public sector (total) | Schulden beim öffentlichen Bereich insgesamt | davon beim öffentlichen Bereich – insgesamt, 1 000 Euro / volle Euro (Statistisches Amt) |
| `property_tax_a_revenue` | `EUR` | Property tax A revenue | Grundsteuer A – Istaufkommen | Grundsteuer A – Istaufkommen in Euro (Statistisches Amt, L II 7) |
| `property_tax_a_rate` | `percent` | Property tax A assessment rate | Grundsteuer A – Hebesatz | Grundsteuer A – Hebesatz in % / v.H. (Statistisches Amt, L II 7) |
| `property_tax_a_base` | `EUR` | Property tax A base amount | Grundsteuer A – Grundbetrag | Grundsteuer A – Grundbetrag in Euro (Statistisches Amt, L II 7) |
| `property_tax_b_revenue` | `EUR` | Property tax B revenue | Grundsteuer B – Istaufkommen | Grundsteuer B – Istaufkommen in Euro (Statistisches Amt, L II 7) |
| `property_tax_b_rate` | `percent` | Property tax B assessment rate | Grundsteuer B – Hebesatz | Grundsteuer B – Hebesatz in % / v.H. (Statistisches Amt, L II 7) |
| `property_tax_b_base` | `EUR` | Property tax B base amount | Grundsteuer B – Grundbetrag | Grundsteuer B – Grundbetrag in Euro (Statistisches Amt, L II 7) |
| `property_tax_b_per_resident` | `EUR_per_resident` | Property tax B revenue per resident (statistical office) | Grundsteuer B – Istaufkommen je Einwohnerin und Einwohner (Statistisches Amt) | Grundsteuer B – Istaufkommen / Einwohnerzahl des Berichts in Euro je Einwohner:in (Statistisches Amt, L II 7) |
| `trade_tax_revenue` | `EUR` | Trade tax revenue | Gewerbesteuer – Istaufkommen | Gewerbesteuer – Istaufkommen in Euro (Statistisches Amt, L II 7) |
| `trade_tax_rate` | `percent` | Trade tax assessment rate | Gewerbesteuer – Hebesatz | Gewerbesteuer – Hebesatz in % / v.H. (Statistisches Amt, L II 7) |
| `trade_tax_base` | `EUR` | Trade tax base amount | Gewerbesteuer – Grundbetrag | Gewerbesteuer – Grundbetrag in Euro (Statistisches Amt, L II 7) |
| `shared_taxes_share` | `EUR` | Municipal share of joint taxes (income and turnover tax) | Gemeindeanteile an Gemeinschaftsteuern (Einkommen- und Umsatzsteuer) | Gemeindeanteile an Gemeinschaftsteuern (Einkommen- und Umsatzsteuer) in Euro (Statistisches Amt, L II 7) |
| `income_tax_share` | `EUR` | Municipal share of income tax | Gemeindeanteil an der Einkommensteuer | Gemeindeanteil an der Einkommensteuer in Euro (Statistisches Amt, L II 7) |
| `turnover_tax_share` | `EUR` | Municipal share of turnover tax | Gemeindeanteil an der Umsatzsteuer | Gemeindeanteil an der Umsatzsteuer in Euro (Statistisches Amt, L II 7) |
| `trade_tax_levy` | `EUR` | Trade tax levy | Gewerbesteuerumlage | Gewerbesteuerumlage in Euro (Statistisches Amt, L II 7) |
| `tax_strength_total` | `EUR` | Tax revenue strength (total) | Steuereinnahmekraft insgesamt | Steuereinnahmekraft in Euro (Statistisches Amt, L II 7) |
| `tax_strength_per_resident` | `EUR_per_resident` | Tax revenue strength per resident | Steuereinnahmekraft je Einwohnerin und Einwohner | Steuereinnahmekraft je Einwohner:in in Euro (Statistisches Amt, L II 7) |
| `bylaw_property_tax_a_rate` | `percent` | Property tax A assessment rate (budget bylaw) | Grundsteuer A – Hebesatz (Haushaltssatzung) | Hebesätze für die Realsteuern – Grundsteuer A in % (Haushaltssatzung) |
| `bylaw_property_tax_b_rate` | `percent` | Property tax B assessment rate (budget bylaw) | Grundsteuer B – Hebesatz (Haushaltssatzung) | Hebesätze für die Realsteuern – Grundsteuer B in % (Haushaltssatzung) |
| `bylaw_trade_tax_rate` | `percent` | Trade tax assessment rate (budget bylaw) | Gewerbesteuer – Hebesatz (Haushaltssatzung) | Hebesätze für die Realsteuern – Gewerbesteuer in % (Haushaltssatzung) |
| `current_receipts_per_resident` | `EUR_per_resident` | Current administrative receipts per resident | Einzahlungen aus laufender Verwaltungstätigkeit je Einwohnerin und Einwohner | Einzahlungen lfd. Verwaltung (Euro je Einwohner:in) |
| `current_payments_per_resident` | `EUR_per_resident` | Current administrative payments per resident | Auszahlungen aus laufender Verwaltungstätigkeit je Einwohnerin und Einwohner | Auszahlungen lfd. Verwaltung (Euro je Einwohner:in) |
| `primary_balance_per_resident` | `EUR_per_resident` | Primary balance per resident | Primärsaldo je Einwohnerin und Einwohner | Primärsaldo (Euro je Einwohner:in) |
| `financial_receipts_per_resident` | `EUR_per_resident` | Financial receipts per resident | Finanzeinzahlungen je Einwohnerin und Einwohner | Finanzeinzahlungen (Euro je Einwohner:in) |
| `financial_payments_per_resident` | `EUR_per_resident` | Financial payments per resident | Finanzauszahlungen je Einwohnerin und Einwohner | Finanzauszahlungen (Euro je Einwohner:in) |
| `financial_balance_per_resident` | `EUR_per_resident` | Financial balance per resident | Finanzsaldo je Einwohnerin und Einwohner | Finanzsaldo (Euro je Einwohner:in) |
| `state_investment_grants_per_resident` | `EUR_per_resident` | State investment grants per resident | Staatliche Investitionszuweisungen je Einwohnerin und Einwohner | Staatliche Investitionszuweisungen (Euro je Einwohner:in) |
| `capital_expenditure_per_resident` | `EUR_per_resident` | Capital expenditure on tangible assets per resident | Sachinvestitionen je Einwohnerin und Einwohner | Sachinvestitionen (Euro je Einwohner:in) |
| `investment_balance_per_resident` | `EUR_per_resident` | Investment balance per resident | Investitionssaldo je Einwohnerin und Einwohner | Investitionssaldo (Euro je Einwohner:in) |
| `debt_investment_credits_per_resident` | `EUR_per_resident` | Investment credits per resident | Investitionskredite je Einwohnerin und Einwohner | Investitionskredite (Euro je Einwohner:in) |
| `debt_investment_credits_yoy_pct` | `percent` | Investment credits year-on-year change | Veränderung der Investitionskredite gegenüber Vorjahr | Investitionskredite % zum Vorjahr (%) |
| `cash_flow_balance_per_resident` | `EUR_per_resident` | Overall cash-flow balance per resident | Finanzmittelsaldo je Einwohnerin und Einwohner | Finanzmittelsaldo (Euro je Einwohner:in) |
| `asset_balance_per_resident` | `EUR_per_resident` | Asset transaction balance (memo item) per resident | Vermögenssaldo (nachrichtlich) je Einwohnerin und Einwohner | nachrichtlich: Vermögenssaldo (Euro je Einwohner:in) |
| `debt_cash_credits_per_resident` | `EUR_per_resident` | Cash / liquidity credits per resident | Liquiditätskredite je Einwohnerin und Einwohner | Liquiditätskredite (Euro je Einwohner:in) |
| `debt_cash_credits_yoy_pct` | `percent` | Cash / liquidity credits year-on-year change | Veränderung der Liquiditätskredite gegenüber Vorjahr | Liquiditätskredite % zum Vorjahr (%) |
| `wegweiser_debt_core_per_resident` | `EUR_per_resident` | Core budget debt per resident (Wegweiser Kommune) | Verschuldung im Kernhaushalt je Einwohnerin und Einwohner (Wegweiser Kommune) | Verschuldung im Kernhaushalt (Euro je Einwohner:in) |
| `grundsteuer_b_per_resident` | `EUR_per_resident` | Property tax B revenue per resident | Grundsteuer B je Einwohnerin und Einwohner | Grundsteuer B (Euro je Einwohner:in) |
| `hebesatz_grundsteuer_b` | `percent` | Property tax B assessment rate | Hebesatz Grundsteuer B | Hebesatz Grundsteuer B (v.H.) |
| `gewerbesteuer_net_per_resident` | `EUR_per_resident` | Trade tax (net) revenue per resident | Gewerbesteuer (netto) je Einwohnerin und Einwohner | Gewerbesteuer (netto) (Euro je Einwohner:in) |
| `hebesatz_gewerbesteuer` | `percent` | Trade tax assessment rate | Hebesatz Gewerbesteuer | Hebesatz Gewerbesteuer (v.H.) |
| `income_tax_share_per_resident` | `EUR_per_resident` | Municipal income tax share per resident | Gemeindeanteil an der Einkommensteuer je Einwohnerin und Einwohner | Einkommensteuer (Euro je Einwohner:in) |
| `tax_revenue_4y_avg_per_resident` | `EUR_per_resident` | Tax revenue (4-year average) per resident | Steuereinnahmen (Vierjahresdurchschnitt) je Einwohnerin und Einwohner | Steuereinnahmen pro Einwohner:in (Euro je Einwohner:in) |
| `key_grants_per_resident` | `EUR_per_resident` | Formula-based fiscal equalization grants per resident | Schlüsselzuweisungen je Einwohnerin und Einwohner | Schlüsselzuweisungen (Euro je Einwohner:in) |
| `general_revenue_per_resident` | `EUR_per_resident` | General untied revenue per resident | Allgemeine Deckungsmittel je Einwohnerin und Einwohner | Allgemeine Deckungsmittel (Euro je Einwohner:in) |
| `municipal_association_levy_per_resident` | `EUR_per_resident` | Levy to municipal associations / district per resident | Umlage an Gemeindeverbände je Einwohnerin und Einwohner | Umlage an Gemeindeverbände (Euro je Einwohner:in) |
| `available_revenue_per_resident` | `EUR_per_resident` | Available general revenue after levies per resident | Verfügbare Deckungsmittel je Einwohnerin und Einwohner | Verfügbare Deckungsmittel (Euro je Einwohner:in) |
| `personnel_payments_per_resident` | `EUR_per_resident` | Personnel payments per resident | Personalauszahlungen je Einwohnerin und Einwohner | Personalauszahlungen (Euro je Einwohner:in) |
| `social_cost_reimbursement_per_resident` | `EUR_per_resident` | Reimbursement for social expenditure per resident | Kostenerstattung für Sozialausgaben je Einwohnerin und Einwohner | Kostenerstattung für Sozialausgaben (Euro je Einwohner:in) |
| `social_benefits_per_resident` | `EUR_per_resident` | Social transfer benefits per resident | Soziale Leistungen je Einwohnerin und Einwohner | Soziale Leistungen (Euro je Einwohner:in) |
| `youth_welfare_per_resident` | `EUR_per_resident` | Child and youth welfare transfers per resident | Jugendhilfe je Einwohnerin und Einwohner | Jugendhilfe (Euro je Einwohner:in) |

## Verifying against PostgreSQL and the archive

With `MALENTER_TEST_DATABASE_URL` pointing at a PostGIS superuser URL (or via
`just test-db`), the system suite migrates a fresh database through revision
`0016`, verifies schema and role privileges (including
`published.finanzstatistik_break` and nullable `page`), tests loading,
idempotency, replacement and rollback under `malenter_loader`, registers
`finanzstatistik`, releases into `published`, verifies every file in the
release folder against
[spec/release/finanzstatistik/README.md](../../spec/release/finanzstatistik/README.md),
and freezes and validates the answers (including `breaks` and `page`) under
`malenter_api`:

```sh
just test-db
```

With `FINANZSTATISTIK_ARCHIVE` also pointing at the datasets root
(`~/datasets`), the archive system test reads and loads all four archived
sources across their full histories — debt 2009–2020 PDFs and 2021–2024 XLSXs,
Realsteuervergleich 2004–2011 verified transcription and 2012–2024 XLSXs,
municipal budget bylaw PDFs 2020–2026 (with exact 2020–2024 tax-rate overlap
agreement), and Wegweiser Kommune 2006–2024 — verifies the cross-source
comparison check, cuts a release with breaks and PDF page provenance, and
freezes contract-validated JSON:

```sh
FINANZSTATISTIK_ARCHIVE=~/datasets just test-db
```
