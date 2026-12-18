# Finance-statistics pipeline: from official files to a release folder with answers

> **Status:** Normative · **Scope:** anyone configuring an instance's official
> finance-statistics sources or running core-budget debt workbooks and
> Wegweiser Kommune exports through register, load, release and freeze

Official finance statistics form a dataset of their own (`finanzstatistik`)
beside the municipality's own budget and population
([ARCHITECTURE.md](../../ARCHITECTURE.md), "The data store"). The figures are
compiled by external statistical bodies from municipal accounts and are never
mixed into `haushalt.*`; because statistical definitions, coverage and rounding
differ, they can differ from the municipality's own budget plans and annual
accounts. Starting and migrating the database is documented in
[database.md](database.md). Every command reads `MALENTER_DATABASE_URL` from
the environment (or the gitignored `.env` loaded by `just`) and never takes a
connection string on the command line.

## Instance configuration

Registering, loading and releasing official finance statistics for an instance
`instances/<name>/` uses `instance.toml` and one source file per statistical
publication under `instances/<name>/sources/`:

### `instance.toml`

| Section / key | Required | Meaning |
|---|---|---|
| `[area]` `ars`, `name`, `level` | yes | 12-digit regional key (ARS), official name, and area level (`municipality`), as in [population-pipeline.md](population-pipeline.md). |
| `[datasets.finanzstatistik]` `title`, `description`, `licence`, `cadence` | for `register` | Dataset catalogue entry written to `core.dataset`: title and description in the portal's language, stricter SPDX licence identifier across the mixed sources (`DL-DE-BY-2.0` when combining `DL-DE-BY-2.0` and `CC0-1.0`), and cadence (`yearly`). |
| `[project]` `name` | no | Attribution name credited beside the publishers in `LICENSE.txt` (falls back to a neutral platform description when omitted). |

### `sources/<id>.toml`

Two source formats are supported (`format`):

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | Stable source identifier written to `core.source.id` and `finanzstatistik.indicator.source_id`. |
| `format` | yes | `"debt_xlsx"` (annual core-budget debt municipality table) or `"wegweiser_csv"` (Wegweiser Kommune multi-year CSV export). |
| `title` | yes | Official publication title. |
| `publisher` | yes | Publishing body. |
| `address` | yes | Publisher or portal landing page URL (`base` accepted as fallback). |
| `licence` | no for load; required before release | SPDX licence identifier (e.g. `DL-DE-BY-2.0`, `CC0-1.0`). |
| `terms` | no | Terms-of-use note. |
| `state_code` | required for `debt_xlsx` with `Schlüssel für Gem./Gv.` keys | 2-digit federal state code (e.g. `"01"`) verified against `instance.toml`'s `area.ars[:2]` so a state-internal table cannot be loaded against another state's instance. |
| `area_name` | required for `wegweiser_csv` | Exact municipality header line expected in the Wegweiser CSV (e.g. `"<Name> (im Landkreis <District>)"`). Because the CSV carries no regional key, the loader refuses any file whose header names another area. |
| `[files]` | yes | For `debt_xlsx`: `"YYYY" = "<url>"` per fiscal year. For `wegweiser_csv`: `export = "<url>"` (and optionally `definitions = "<url>"` for the indicator definitions PDF). Written to `core.document.official_url`. |

## Step by step

### 1. Register the dataset

```sh
just budget-register --instance instances/<name>
```

(Or directly `uv run --locked python -m malenter.register --instance instances/<name>`.)

- **Needs:** a migrated database ([database.md](database.md)),
  `[datasets.finanzstatistik]` in `instance.toml`, and `MALENTER_DATABASE_URL`
  with the **database owner's** rights (other roles cannot write
  `core.dataset`).
- **Prints / exits:** one line per `[datasets.<id>]` entry in `instance.toml`
  showing `created`, `updated` or `unchanged`, its SPDX licence, cadence and
  title. Exits `0` on success, `1` on error.
- **Person decides:** confirm the dataset's title, description, stricter SPDX
  licence (`DL-DE-BY-2.0`) and cadence (`yearly`) before the first release.

### 2. Load core-budget debt workbooks (`debt_xlsx`)

```sh
just finance-stats-load \
  --instance instances/<name> \
  --source core_budget_debt \
  --fetched-at <ISO date or timestamp> \
  /path/to/2021/*.xlsx /path/to/2022/*.xlsx /path/to/2023/*.xlsx /path/to/2024/*.xlsx
```

This runs `uv run --locked python -m finanzstatistik load ...`:

1. **Reads and checks every workbook before opening a transaction.** The reader
   locates the municipality table sheet, its multi-row merged header block,
   columns and currency unit (`1 000 Euro` vs `volle Euro`) by cell content
   rather than fixed coordinates. For workbooks that report only debt to the
   non-public sector without an overall `Insgesamt` block (such as 2021), it
   loads only the three matching non-public indicators
   (`debt_non_public_total`, `debt_investment_credits`, `debt_cash_credits`)
   and emits no `debt_core_total` or `debt_core_per_resident`. Blank amount
   cells are refused (only documented dashes `-`/`–` and `'0'` count as zero).
2. **Scales thousands to whole euros and checks internal sums.** Every row's
   `investment_credits + cash_credits == non_public_total` and
   `non_public_total + public_sector_total == total` must hold exactly in
   `volle Euro` tables and within one displayed thousand-euro unit (`<= 1 000`
   EUR) in `1 000 Euro` tables (matching the statistical office's documented
   independent rounding of totals and components).
3. **Matches the instance's area by regional key.** From the 12-digit ARS in
   `instance.toml` the loader derives the 8-digit AGS (`ars[:5] + ars[9:]`).
   For workbooks carrying a state-internal 8-digit `Schlüssel für Gem./Gv.`
   key (3-digit region/district + 3-digit municipality + 2-digit association
   code, excluding district administrations `xxx00100` and association
   administrations `xxx999xx`), the source must declare `state_code` matching
   `ars[:2]`, and the loader matches the 6-digit district+municipality prefix
   `ags[2:]`. For workbooks carrying an `AGS` column, it matches the full
   8-digit AGS. Zero or multiple matches fail the load.
4. **Writes atomically as `malenter_loader`.** Inside one transaction it issues
   `SET LOCAL ROLE malenter_loader`, ensures `core.area` and `core.source`,
   records each file in `core.document` (`kind = 'finance_statistics'`,
   SHA-256, byte size, `official_url`, `pages = NULL`), and writes
   `finanzstatistik.indicator`:
   - **New year for this source:** inserts all non-null indicators (`inserted`).
   - **Same file again (identical SHA-256):** leaves existing rows and
     `loaded_at` untouched (`unchanged`).
   - **Different file checksum for an already-loaded year:** registers the new
     document and replaces all rows of `(area_id, source_id, fiscal_year)`
     (`updated`), leaving other years and other sources untouched.

### 3. Load a Wegweiser Kommune CSV export (`wegweiser_csv`)

```sh
just finance-stats-load \
  --instance instances/<name> \
  --source wegweiser_finances \
  --fetched-at <ISO date or timestamp> \
  /path/to/finanzen_<municipality>_2006-2024.csv
```

1. **Verifies area, header years and indicator catalogue.** The reader decodes
   Latin-1 semicolon-delimited rows, reads the municipality name from the
   header block above `Indikatoren` (and refuses files naming any area other
   than the source's `area_name`, or multi-municipality exports), reads the
   fiscal years from the `Indikatoren` column headers (never from the
   filename), parses German number formatting (`.` thousands separator, `,`
   decimal comma, `k.A.` as `None`), and maps every row label through
   `packages/finanzstatistik/src/finanzstatistik/indicators.py`. Any unknown row
   label fails the load and names the offending row.
2. **Skips `k.A.` cells and writes transactionally.** Only non-null values are
   written to `finanzstatistik.indicator`. Re-loading the same CSV is a no-op;
   loading a revised CSV with a different SHA-256 replaces that source's rows
   for every year present in the file (removing any indicator that turned into
   `k.A.`).

### 4. Release finance-statistics figures and write the dataset files

```sh
just finance-stats-release \
  --instance instances/<name> \
  --out _workspace/releases \
  --released-by "<your name>" \
  --note "<what changed>"
```

This runs `uv run --locked python -m finanzstatistik release ...`:

- **Needs:** `finanzstatistik` registered in `core.dataset` (Step 1), at least
  one loaded row for the instance's area in `finanzstatistik.indicator`
  (Steps 2–3), every source declaring a valid SPDX `licence` and URI `address`,
  `--released-by` set explicitly, and `MALENTER_DATABASE_URL` as a login role
  that may `SET LOCAL ROLE malenter_release`.
- **Does:** opens a single transaction as `malenter_release`, writes a new row
  in `core.release` and `published.release` with label `YYYY-MM-DD.<n>`, copies
  every source used into `published.source` and the instance's area's rows from
  `finanzstatistik.indicator` into `published.finanzstatistik_indicator`, and
  atomically writes `<out>/finanzstatistik/<label>/` containing
  `indicators.csv`, `indicators.parquet`, `datapackage.json`, `LICENSE.txt`
  (naming every source and its licence — crediting attribution-requiring
  sources such as `DL-DE-BY-2.0` and naming `CC0-1.0` sources while noting that
  CC0 requires no credit) and `manifest.json`
  ([spec/release/finanzstatistik/README.md](../../spec/release/finanzstatistik/README.md)).
  Earlier releases in the database and on disk are left untouched. Releasing
  when no rows exist for the area fails with an error message and writes
  nothing.
- **Person decides:** verify legal clearance and attribution terms
  ([ARCHITECTURE.md](../../ARCHITECTURE.md), "Release") before putting your
  name in `--released-by`.

### 5. Freeze read-API answers

```sh
just finance-stats-freeze \
  --release <label or latest> \
  --out _workspace/releases/finanzstatistik/<label>/api
```

This runs `uv run --locked python -m finanzstatistik freeze ...`:

- **Needs:** a committed release in `published.*` (Step 4),
  `MALENTER_DATABASE_URL` with at least `malenter_api` rights, and the OpenAPI
  contract ([spec/api/finanzstatistik.openapi.yaml](../../spec/api/finanzstatistik.openapi.yaml);
  override with `--spec <path>` if needed).
- **Reads:** `published.release`, `published.source` and
  `published.finanzstatistik_indicator` only (`SELECT` under `malenter_api`),
  so `--out` may point to `<release_dir>/api` or any other directory.
- **Prints / exits:** validates every frozen answer (`listFinanceStatsAreas` at
  `v1/finance-stats.json` and `getFinanceStats` at
  `v1/finance-stats/<ars>.json`) against the OpenAPI contract before writing,
  prunes stale `*.json` files under `<out>/v1/finance-stats/` on re-freeze, and
  prints `wrote <N> files to <out>`. Exits `0` on success, `1` with
  `error: <reason>` on stderr on any error (leaving `--out` untouched on
  validation failure).

## Finance indicator catalogue

Every row written to `finanzstatistik.indicator` carries one of the 37 codes
declared in `packages/finanzstatistik/src/finanzstatistik/indicators.py` (7
from the statistical office's core-budget debt table and 30 from Wegweiser
Kommune; the two sources use separate codes — `debt_core_per_resident` and
`wegweiser_debt_core_per_resident` — because their methodologies and population
denominators differ).

| Code | Unit | English label | German label | Source wording |
|---|---|---|---|---|
| `debt_core_total` | `EUR` | Core budget debt (total) | Verschuldung im Kernhaushalt insgesamt | Insgesamt – volle Euro / 1 000 Euro (Statistisches Amt) |
| `debt_core_per_resident` | `EUR_per_resident` | Core budget debt per resident | Verschuldung im Kernhaushalt je Einwohnerin und Einwohner | Insgesamt – Betrag je Einwohner:in in Euro / pro Kopf in Euro (Statistisches Amt) |
| `debt_core_yoy_pct` | `percent` | Core budget debt year-on-year change | Veränderung der Verschuldung im Kernhaushalt gegenüber Vorjahr | Insgesamt – Veränd. gegenüber Vorjahr in % (Statistisches Amt) |
| `debt_non_public_total` | `EUR` | Debt to non-public sector (total) | Schulden beim nicht-öffentlichen Bereich insgesamt | davon beim nicht-öffentlichen Bereich – insgesamt (Statistisches Amt) |
| `debt_investment_credits` | `EUR` | Investment credits (non-public sector) | Investitionskredite beim nicht-öffentlichen Bereich | davon beim nicht-öffentlichen Bereich – davon Investitions-kredite (Statistisches Amt) |
| `debt_cash_credits` | `EUR` | Cash credits (non-public sector) | Kassenkredite beim nicht-öffentlichen Bereich | davon beim nicht-öffentlichen Bereich – davon Kassen-kredite (Statistisches Amt) |
| `debt_public_sector_total` | `EUR` | Debt to public sector (total) | Schulden beim öffentlichen Bereich insgesamt | davon beim öffentlichen Bereich – insgesamt (Statistisches Amt) |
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
`0009`, verifies schema and role privileges, tests loading, idempotency,
replacement and rollback under `malenter_loader`, registers `finanzstatistik`,
releases into `published`, verifies every file in the release folder against
[spec/release/finanzstatistik/README.md](../../spec/release/finanzstatistik/README.md),
and freezes and validates the answers under `malenter_api`:

```sh
just test-db
```

With `FINANZSTATISTIK_ARCHIVE` also pointing at the datasets root
(`~/datasets`), the archive system test loads the 2021–2024 debt workbooks and
the Wegweiser export and verifies the 2024 core-budget debt figures (and that
2021 emits only the three matching non-public indicators):

```sh
FINANZSTATISTIK_ARCHIVE=~/datasets just test-db
```
