# Holdings overview reading

Contract between every format reader for statutory municipal holdings overviews
(such as `packages/budget_pdf/src/budget_pdf/holdings.py`, or a future CSV /
spreadsheet reader) and the application loader (`packages/beteiligungen`).
Defined once in the core package (`packages/malenter/src/malenter/holdings_reading.py`).

Readers are handed the state's overview form definition from `StateProfile`
(`haushaltsrecht`) and return this neutral shape as JSON across
`malenter.sandbox`. A reader knows **no organisation**, **no municipality**,
and **no database**: it records the exact `printed_name` each row or column
prints, and leaves matching printed names to `core.organisation` strictly to
the loader.

## Evidence invariant

Every `HoldingsFact` and `HoldingsSumCheck` carries **exactly one** source
evidence field:

- `page` (`int | None`, 1-based): PDF page number for page-based documents, or `null` for line-based files.
- `source_line` (`int | None`, 1-based): physical line or row number for line-based files, or `null` for PDFs.

Providing both or neither raises `ValueError` at construction time.

## Top-level `HoldingsReading`

| Field | Type | Meaning |
|---|---|---|
| `document_kind` | `"budget_plan" \| "supplementary_budget" \| "annual_accounts"` | Kind of document read |
| `document_year` | `int` | Plan year or closing fiscal year of the document |
| `facts` | `HoldingsFact[]` | Extracted yearly holding facts in document order |
| `sum_checks` | `HoldingsSumCheck[]` | Recomputed printed-sum checks (`Gesamt I`, `Gesamt II`, loan roll-forward, capital share ratio) |
| `skipped` | `(int, str)[]` | `(page_or_line, reason)` for unreadable pages (raster scans, blank pages, undecodable glyphs) or recognised overview headings whose table yielded no facts |
| `pages` | `int` | Total number of pages in a page-based document (`0` for line-based files) |
| `source_lines` | `int` | Total number of lines in a line-based file (`0` for page-based documents) |

## `HoldingsFact`

| Field | Type | Meaning |
|---|---|---|
| `printed_name` | `str` | Organisation name printed in the table with leading list numbers (`1)`) and trailing footnote markers (`*`, `1)`) stripped (empty string only when `is_municipality_total = true`) |
| `section` | `str \| null` | Section heading under which the organisation appeared (e.g. `I. Sondervermögen`), or `null` |
| `fiscal_year` | `int` | Fiscal year the figure refers to |
| `metric` | `str` | One of `capital`, `holder_capital`, `share_pct`, `result`, `holder_payment`, `equity`, `loans`, `loans_opening`, `loans_borrowing`, `loans_repayment`, `investments`, `total_debt_core`, `total_debt_cash`, `total_debt_i`, `total_debt_ii` |
| `basis` | `"actual" \| "plan" \| "unstated"` | Actual result (`actual`), plan/forecast (`plan`), or `unstated` when a plan or supplement prints a year column or row without a basis label |
| `value` | `str` (exact decimal) | Exact decimal value in `unit` (`EUR` scaled by the table's printed unit header, or exact percentage for `percent`) |
| `unit` | `"EUR" \| "percent"` | Unit of `value` |
| `precision_eur` | `int \| null` | Source rounding step in euros derived from table scale and printed decimals (`1`, `10`, `100`, `1000`, `10000`, etc.; `1` when printed in exact euros or cents), or `null` for `percent` |
| `overview` | `str` | One of `nr13_overview`, `nr14_financial_position`, `nr15_loans`, `nr16_investments`, `nr17_total_debt`, `annex44_overview` |
| `page` | `int \| null` | 1-based PDF page (mutually exclusive with `source_line`) |
| `source_line` | `int \| null` | 1-based file line (mutually exclusive with `page`) |
| `is_municipality_total` | `bool` | `true` for municipality-wide rows (Nr. 17 total debt) that the loader binds to the reporting municipality organisation |
| `holder_specific` | `bool` | `true` when the metric is specific to the reporting holder (`holder_capital`, `share_pct`, `holder_payment`) |
| `basis_inferred` | `bool` | `true` when `basis` (`actual` or `plan`) was inferred from document context or column position rather than printed explicitly on the table or fixed by annual accounts; `false` when printed, fixed by annual accounts, or `basis` is `unstated` |
| `footnote` | `str \| null` | Verbatim footnote text(s) printed on the overview table for the figure's cell, row or column (joined with `"; "` when multiple apply), or `null` when unmarked |

## `HoldingsSumCheck`

| Field | Type | Meaning |
|---|---|---|
| `overview` | `str` | Overview table checked |
| `check_kind` | `"total_debt_i" \| "total_debt_ii" \| "loan_rollforward" \| "share_capital"` | Arithmetic rule checked |
| `subject` | `str` | Deterministic key naming the checked row/column |
| `fiscal_year` | `int \| null` | Fiscal year the checked row belongs to |
| `printed_value` | `str` (exact decimal) | Value as printed |
| `computed_value` | `str` (exact decimal) | Value recomputed from printed component terms |
| `tolerance` | `str` (exact decimal) | Rounding tolerance allowed for the table's printed precision |
| `status` | `"exact" \| "rounding" \| "failed"` | Check outcome |
| `page` | `int \| null` | 1-based PDF page (mutually exclusive with `source_line`) |
| `source_line` | `int \| null` | 1-based file line (mutually exclusive with `page`) |
| `note` | `str \| null` | Optional diagnostic note |
