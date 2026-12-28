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
  tax_overview.csv                   published.haushalt_tax_overview, without release_id (written when present)
  schedule_tables.csv                published.haushalt_schedule, without release_id (written when present)
  schedules.csv                      published.haushalt_schedule_amount, without release_id (written when present)
  schedule_checks.csv                published.haushalt_schedule_check, without release_id (written when present)
  datapackage.json                   a Frictionless Data Package describing the CSV files,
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
- Only tables whose check is `exact`, `rounding`, `sums_only` or `unchecked`
  are in a release (`exact` and `rounding` for state model-form tables;
  `sums_only` when a form-free reading passed its printed column sums;
  `unchecked` when a form-free reading carried no printed totals to prove —
  nothing without a checked model form is ever released as `exact`).
- **Evidence (`page` or `source_line`) and typed items (`item_kind`, `account`,
  `product`):** every released row in `amounts.csv`, `amounts.parquet`, and
  the API answers carries both `page` (1-based PDF page) and `source_line`
  (1-based line number in a line-based source file such as CSV or a
  spreadsheet); exactly one of them is set for every direct reading (both are
  empty only for derived upper-unit or overall-attribution supplement sums).
  Every item row carries `item_kind` (`account`, `product`, or `subrow`),
  `account` (when `item_kind = account`), and `product` (when
  `item_kind = product` or when a form-free row carries a product beside an
  account); `item_no` stays for backward compatibility and is marked
  deprecated.
- **Two-year budgets:** one document (`sha256`) may be loaded and released for
  two plan years side by side (`haushalt.current_load` keeps the latest load
  per `(document_id, plan_year)`, and `published.haushalt_document` keys on
  `(release_id, plan_year, sha256)`).
- **`manifest.json`** follows [`manifest.schema.json`](manifest.schema.json):
  it lists every file with its byte size and SHA-256, `held_back` (every table
  left out because its check did not pass or a reviewed `[[hold_back]]` entry
  named it, plus optional `note_en`, and any loaded supplementary budget held
  back in full with its `plan_year`, `supplement`, `document`, `title`, and
  `reason`), when any reviewed `[[refile]]` entry moved
  a misprinted table to another unit in this release, `refiled` (each with
  `plan_year`, `page`, `statement`, `from_unit`, `to_unit`, `reason`, reader
  `note`, and optional `note_en`), when any reviewed `[[amend]]` entry
  corrected a proven misprint, `amended` (each with `plan_year`, `document`,
  `page`, `unit`, `statement`, `row`, `item`, `column`, `fiscal_year`,
  `printed`, `corrected`, reader `note`, and optional `note_en`), when any
  reviewed `[[assign]]` entry gave a product-framework code to a unit whose plan
  prints none, `assigned` (each with `plan_year`, `unit`, `code`, `reason`, and
  optional `note_en`), when any supplementary budget was applied into figures
  in force, `supplements` (each with `plan_year`, `supplement`, `document`,
  `title`, `source_date`, and `dropped_items`), and, when any reviewed
  `[[supplement_unit]]` entry paired a supplement partial plan with a plan
  unit, `supplement_units` (including optional reader `note` / `note_en`,
  `unamended_rows`, and every `partial_delta` cell under `derived_cells`).
- **Supplementary budgets (`supplementary_budget`) and figures in force:**
  when one or more supplementary budgets pass all release checks for a plan
  year, every figure of that plan year in the release is the figure **in
  force** (the original plan updated by the applied supplementary budgets in
  order):
  - In `documents.csv`, each applied supplementary budget appears as its own
    row with `kind = supplementary_budget`, `supplement` set to its positive
    supplement number (`1` for the 1st supplementary budget), and `source_date`
    set to the source's document date when known (empty when unknown). For
    yearly plans and annual accounts, `supplement` is empty.
  - In `amounts.csv` (and `amounts.parquet`), unchanged cells keep their
    original plan `document_sha256` and `page` with empty `supplement`,
    `replaced_*`, and `supplement_derived` columns. Every cell changed by an
    applied supplementary budget holds the figure in force in `amount_eur`,
    sets `document_sha256` to the supplement document, sets `page` to the
    printed supplement page (or empty for intermediate upper-unit sums and
    overall-financing leaf attributions where no unit supplement page prints
    that figure), sets `supplement` to the supplement
    number, sets `supplement_derived` to `partial_delta` (when derived as
    `plan + (new - previous)` via a reviewed `partial = true` pairing),
    `upper_sum` (when summed from leaves in force for an intermediate upper
    unit), or `overall_attribution` (when an overall financial-plan financing
    row 37–43 is attributed to the sole financial leaf carrying financing
    activity) and empty when printed verbatim in the supplement, and records the
    plan as first decided in `replaced_amount_eur`, `replaced_document_sha256`,
    and `replaced_page`. Plan items below a row whose amount changed and that
    the supplement reprints without them (or extra financing items replaced by
    explicit rows 37–43) are omitted from `amounts.csv` / `amounts.parquet`
    (counted in `manifest.json["supplements"][*]["dropped_items"]`), while
    items below rows reprinted unchanged stay in force; the omitted item cells
    are preserved in `published.haushalt_dropped_item` so `getUnit` carries
    `null` in `amounts` alongside their original amount and provenance in
    `replaced`. Printed overall result and financial rows (`new` column) from
    each applied supplementary budget are preserved in
    `published.haushalt_supplement_overall` rather than added to `amounts.csv`,
    `amounts.parquet`, or `units.csv`, so CSV/Parquet consumers never gain
    duplicate whole-budget financial rows while frozen API answers can verify
    whole-budget totals and cite their printed pages.
  - In `api/`, every standard endpoint (`getBudget`, `getPlan`, `getLens`,
    `getUnit`) returns figures in force with `replaced` provenance on changed
    figures (including `derived: true` whenever `supplement_derived` is set,
    `supplement_page: null` for every derived figure: summed intermediate upper
    units, a partial pairing's units and unconfirmed aggregates, and dropped plan items on `getUnit` with `amounts[i] = null`
    and `replaced[i]` naming the original item amount), `supplements` on
    plan/unit views (omitted when none apply), and `YearSource.supplement` on
    `Budget.years`. For whole-budget totals (`Plan.totals`,
    `PlanSummary.totals`, `Budget.years`, and the `figures` and `financial`
    of every lens root and every `gesamthaushalt` unit node), every changed
    figure is checked field by field against the supplement's printed overall
    plan: when all changed figures match, `derived` is omitted and
    `supplement_page` is the first page among those changed rows (and `page`
    follows the same field-by-field check against the original plan's own
    overall tables, staying `null` where that table was not read or not
    released); if any changed figure is missing or differs, `derived: true`
    and `supplement_page: null` stay. Each changed row in `kinds` and
    `financial_kinds` of the lens root and `gesamthaushalt` unit node is
    checked against its own printed overall row by the same rule (mapping
    partial result rows 20/21 to overall rows 19/20; kinds without an overall
    row or differing from it stay as today). Intermediate levels and units
    below the whole budget keep `derived` as before. Where changed
    figures in `ReplacedResultFigures` or `ReplacedFinancialFigures` span
    several pages, `page` and `supplement_page` name the first of them. The
    plan as first decided stays readable via the frozen `getOriginalPlan`
    (`/v1/budget/{ars}/plans/{plan_year}/original`) and `getOriginalLens`
    (`/v1/budget/{ars}/plans/{plan_year}/original/lenses/{lens}`) answers,
    reproducing all original totals, node figures, and row-level kinds, while
    `getUnit` (`amounts` + `replaced`) reproduces every original unit row and
    item. Non-supplemented plan years remain unchanged.
- **Annual accounts (`annual_accounts`):** released alongside budget plans in
  the same files, with unchanged columns:
  - In `documents.csv`, each annual accounts PDF is a row with
    `kind = annual_accounts` and `plan_year` set to the fiscal year it closes
    (for example `2024`).
  - In `units.csv`, each annual accounts document carries one overall unit
    (`slug = jahresabschluss`, `level = Jahresabschluss`, `parent_slug` empty).
  - In `amounts.csv` (and `amounts.parquet`), its passing `result` and
    `financial` tables appear with `plan_year` set to the closing year,
    `unit_slug = jahresabschluss`, `document_sha256` pointing to the accounts
    row in `documents.csv`, `amount_eur` rounded independently half away from
    zero from the exact cents checked in the PDF (so rounded euro cells of an
    `exact` accounts table may differ from the sum of rounded component rows
    by rounding; exact cents stay in internal `haushalt.amount.amount_cents`),
    and `kind` holding `result` (previous-year and closing-year actuals),
    `plan` (updated plan / *fortgeschriebener Ansatz*), or `carryover`
    (authorisations carried over into `closing_year + 1`). The printed
    comparison column is checked during reading and not emitted.
  - Annual accounts preserve the PDF's printed signs (outflow rows printed
    negative in the overall forms — result row 20 and financial rows `35b`,
    40–42, 46 — stay negative in `amounts.csv`) and use the overall-form row
    numbers (`10` ordinary income, `17` ordinary expenses, `22` annual result,
    rather than partial-plan rows `10`, `18`, `26`).
  - Financial third-party cash-flow sub-rows (`35a` inflows, `35b` outflows,
    `35c` balance, which enters row `36`) appear right after row `35` with
    `row_no = 35`, `item_no = 35a` / `35b` / `35c`, `breakdown = false`, and
    `is_total = true` on `35c`.
  - Where a municipality's opening double-entry annual accounts document prints
    `0,00` across the entire previous-year column (no prior double-entry year
    exists), those printed zero amounts are preserved faithfully in
    `amounts.csv` (`kind = result`, `fiscal_year = plan_year - 1`) and
    `getAccounts` rather than dropped silently.
  - In `api/`, `getAccounts` (`v1/budget/{ars}/accounts/{fiscal_year}.json`)
    uses `AccountsKindFigures` for `result` and `financial`, attaching each
    row's single accounts (`AccountsItem`: `item`, `label` as read from the
    document including any printed truncation, `page`, `amounts` aligned to
    `columns` with the row's sign rule) in printed order under `items` (always
    present in answers frozen from now on; older frozen answers lack it).
    `items` is empty where no single accounts are printed for that row, where
    the detailed table carrying them was held back (named in
    `document.held_back_tables`), or where the items do not add up to the row
    within half a euro per item; accounts with a dash in every column are
    omitted. Each row's items are verified per column against the row total
    (including orphan items on absent rows and non-zero amounts in foreign
    columns); where they do not add up, `items` stays empty for that row and
    the freeze reports the row, column and difference on `stderr`. Non-accounts
    answers keep `KindFigures` unchanged.
- **Preliminary-report tax overview (`tax_overview.csv` and `getTaxOverview`):**
  every budget plan and supplementary budget may include the statutory
  preliminary-report table of taxes, key financial grants and levies
  (section 6 (1) no. 1 GemHVO, in 1,000 EUR). When present:
  - `tax_overview.csv` exports `published.haushalt_tax_overview` without
    `release_id`: every passing observation across all released plans and
    supplementary budgets, plus any annual-accounts single-account override
    (`precision_eur = 1`, `source_kind = annual_accounts`) where a printed
    result column differed from released annual accounts by more than
    1,000 EUR rounding, and any section subtotal or balance recomputed after
    such an override (`precision_eur = 1`, `source_kind = calculated`,
    `document_sha256` and `page` null, citing every contributing source in
    `calculated_sources` / `sources`). Exactly one row per `(line_code, fiscal_year)` carries
    `selected = true` (newest verified result, else newest plan/supplement);
    every other observation stays with `selected = false`.
  - Applied `[[tax_overview_column]]` corrections and annual-accounts
    overrides are stored in `published.haushalt_tax_overview_correction` and
    listed in `manifest.json` under `tax_overview_corrections` and
    `tax_overview_accounts_diffs`.
  - In `api/`, `getTaxOverview` (`/v1/budget/{ars}/tax-overview.json`) serves
    the canonical line-by-year series with non-selected observations under
    `others`, structural breaks (such as cameral-budget figures before
    double-entry adoption) under `breaks`, and all applied corrections under
    `corrections`.
- **Curated everyday topics (`getTopics`):**
  validated topic definitions from `instances/<name>/topics.toml` are stored per
  release in `published.haushalt_topic_release` and `published.haushalt_topic`
  (any dead `codes`, `unit_names`, or `items` selector aborts `haushalt release`
  before commit). In `api/`, `getTopics` (`/v1/budget/{ars}/topics.json`)
  delivers the computed per-year topic totals, original plan amounts, own
  income and municipal subsidy, deduplicated parts with structured qualifiers,
  composition changes, comparable core series, account breakdowns (sharing the
  preliminary-report tax-overview fallback with `getIncome`), per-item
  multi-year courses, and net interest figures. `haushalt.freeze` refuses to
  freeze a release missing `published.haushalt_topic_release`, and the portal
  refuses to build from a frozen folder missing `topics.json`.
- **Cross-year series, comparisons, money flow, and investments (`getSeries`,
  `getComparisons`, `getFlow`, `getInvestments`):**
  during `haushalt release`, the euro reconciliation check of the whole-budget
  money flow, the sum check of investment units against the whole-budget root
  (together with printed-overall vs unit-sum financial differences), and the
  printed-overall vs unit-sum result-plan differences (`whole_budget_diffs`)
  are computed and persisted in `published.haushalt_flow_check`,
  `published.haushalt_investment_check` (migration `0021`), and
  `published.haushalt_result_check` (migration `0022`). In `api/`, `getSeries`
  (`/v1/budget/{ars}/series.json`) delivers the multi-year series for every
  trackable task-lens node (`root`, `area`, `group`) with gaps, breaks,
  newest-year status, child part sparklines, multi-year investments, and
  explicit unit links — individual units are never silently matched across
  plans by code, key, slug, or name; `getComparisons`
  (`/v1/budget/{ars}/comparisons/{fiscal_year}.json`) delivers same-year
  other-basis and previous-year comparisons, scoped held-back counts, scoped
  result corrections, descendant corrected unit slugs, and the stored
  printed-overall vs unit-sum result differences (`whole_budget_result_diffs`)
  for every node and lens; `getFlow`
  (`/v1/budget/{ars}/flow/{fiscal_year}.json`) delivers the whole-budget money
  flow streams, effective `held_back_count`, and the stored `FlowCheck`; and
  `getInvestments` (`/v1/budget/{ars}/investments/{fiscal_year}.json`) delivers
  whole-budget financial figures, leaf investment units, the stored
  `InvestmentUnitsCheck`, and `whole_budget_financial_diffs`. `haushalt.freeze`
  refuses to freeze a release missing rows in `published.haushalt_flow_check`,
  `published.haushalt_investment_check`, `published.haushalt_result_check`, or
  `published.haushalt_supplement_check`, and the portal refuses to build from
  a frozen folder missing any of these answers or their check fields.
- **Supplementary budgets (`getSupplements`):** during `haushalt release`,
  per-plan-year supplementary-budget verification checks (whole-budget
  printed-overall vs derived status, changed unit and table counts, dropped
  single accounts, and preliminary-report rounding-precision checks) are
  computed and persisted in `published.haushalt_supplement_check` (migration
  `0024`) and named in the release summary. In `api/`, `getSupplements`
  (`/v1/budget/{ars}/supplements.json`) delivers the stored `checks`, complete
  before-and-after comparisons per plan, unit and table (including every
  changed line, every dropped account, preliminary-report rounding outcomes,
  and printed pages), per-lens node and kind notices, and multi-year overview,
  trend and income-kind supplement entries. `getOriginalPlan` and
  `getOriginalLens` remain frozen for backward compatibility and are marked
  deprecated in the contract. `haushalt.freeze` refuses a release missing
  `published.haushalt_supplement_check`, and the portal refuses to build from
  a frozen folder missing `supplements.json` or its check fields.
- **Caveats, correction groups, figure kinds, and withheld tables (`getCaveats`):**
  during `haushalt release`, per-document caveat verification checks (correction
  group counts, whole-budget total and short-form impact counts under the
  canonical short-form rounding rule, unused-row correction counts, held-back
  result/financial table counts, and confirmed-complete columns) are computed
  and persisted in `published.haushalt_caveat_check` (migration `0025`), and
  explicit `[[correction_group]]` metadata from `corrections.toml` is copied
  into `published.haushalt_correction`. In `api/`, `getCaveats`
  (`/v1/budget/{ars}/caveats.json`) delivers the stored `checks`, grouped
  corrections and unused-row corrections per document, per-measure printed vs
  shown impacts and `changes_short_form` per lens node, unit, annual accounts
  document, and multi-year series point, and every withheld table lacking from
  each total; every figure carries `figure_kind` (`planned`,
  `preliminary_result`, `annual_accounts`, `financial_planning`) derived
  strictly from source document kind and column role. `haushalt.freeze` refuses
  a release missing `published.haushalt_caveat_check`, and the portal refuses
  to build from a frozen folder missing `caveats.json` or its check fields.
- **Cross-lens unit agreement and budget tax/levy history (`getLens`,
  `getSeries`):** during `haushalt release`, every unit node present in
  both `task` and `department` lenses is verified to carry identical
  result and financial figures and kinds; any disagreement aborts the
  release before commit, and the passing summary is persisted in
  `published.haushalt_lens_unit_check` (migration `0026`) and carried on
  `LensTree.unit_agreement_check`. `haushalt.freeze` refuses a release
  missing `published.haushalt_lens_unit_check`. In `api/`, `getSeries`
  also carries `tax_and_levy_history` across released preliminary reports
  and annual accounts so portals join municipal budget history with
  external finance statistics by regional key and fiscal year without
  reading individual annual-accounts files.
- **Cash roll-forward, accounts column checks, proven zeroed tables, and
  unreadable pages (`getPlan`, `getBudget`, `getAccounts`, `getUnit`,
  `getCaveats`, `listDocuments`):** during `haushalt release`, per-document
  cash roll-forward and post-supplement original-plan basis checks are
  persisted in `published.haushalt_cash_check` (migration `0029`), annual
  accounts column population checks flagging unfilled all-zero result
  columns are persisted in `published.haushalt_accounts_column_check`,
  proven table-level zero replacements (`[[zero_table]]` in
  `corrections.toml`) are recorded in `published.haushalt_correction`
  (`kind = 'zero_table'`, one row per table with printed totals) and
  `manifest.json` (`zeroed_tables`), and load-time unreadable pages
  (`tax_overview_unreadable`, `skipped_pages`, `outlined_pages`) are
  persisted on `published.haushalt_document` and listed in `manifest.json`
  alongside any omitted failed/incomplete tax overviews (`tax_overview_omitted`).
  `haushalt.freeze` refuses a release missing `published.haushalt_cash_check`
  or `published.haushalt_accounts_column_check`, and the portal refuses to
  build from frozen answers lacking them.
- **Statutory schedules (`schedule_tables.csv`, `schedules.csv`,
  `schedule_checks.csv`, and `getSchedules`):** statutory schedules outside the core result/financial
  statements (loans § 6 (1) no. 2, total municipal debt no. 17, liabilities
  by remaining term annex 4.2, credit-like leases no. 9, commitment maturities
  § 1 (2) no. 4, reserves/special items/provisions no. 4, five-year equity and
  reserves, accounts-report debt overview, third-party money held, and
  cash-flow memo redemption split) live in their own tables
  (`published.haushalt_schedule`, `published.haushalt_schedule_row`,
  `published.haushalt_schedule_amount`, and `published.haushalt_schedule_check`,
  migration `0039`) and never enter `amounts.csv`, `amounts.parquet`, or
  existing statement answers. Every printed sum and roll-forward is
  recomputed, same-date stocks are compared across all documents printing
  them (audited annual accounts win `selected = true` over preliminary plan
  figures while keeping the other readable), borrowing and redemption are
  compared against the released financial statement, and third-party-money
  opening balances are checked against the prior year's closing balance
  without bridging gaps. Unreadable schedule pages (scans, embedded images,
  undecodable coded fonts) are persisted on `published.haushalt_document`
  (`schedules_unreadable`) and listed in `manifest.json` (`schedules_unreadable`).
  When schedules are present, `schedule_tables.csv`, `schedules.csv`, and
  `schedule_checks.csv` are exported alongside `datapackage.json`. In `api/`,
  `getSchedules` (`/v1/budget/{ars}/schedules.json`) returns every schedule with oldest-first
  series per row key, stored checks, unreadable pages, and the
  `debt_per_resident` section citing the platform's population answer
  (`GET /v1/population/{ars}`). `haushalt.release` refuses to cut a release
  from pre-0039 loads lacking `schedules_unreadable` (`schedules_unreadable IS
  NULL`), `haushalt.freeze` refuses a release missing the `release_summary`
  marker in `published.haushalt_schedule_check` (both instructing the operator
  to load, release, and freeze again), and the portal refuses to build from a
  frozen folder missing `schedules.json` or its checks.
- **Single accounts from a budget portal** stand in `amounts.csv` as item rows
  (`item_no`, `account`, `product`) below the row they add up to, with the
  portal file's SHA-256 and `source_line`; `documents.csv` lists that file with
  the kind `budget_data`. They never change a row figure, and rows they do not
  add up to are named in `manifest.json` (`account_figures`).

## Versioning and address stability

- A release's label and the files under it never change once published.
- Every release stays at its address (`/daten/<label>/`, including its
  frozen answers under `/daten/<label>/api/`).
- The read API's paths begin with `/v1/`. A change that breaks a client
  gets `/v2/` beside it, never in place of it.
