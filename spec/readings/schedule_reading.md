# Statutory schedule reading

Contract between every format reader for statutory budget schedules (such as
`packages/budget_pdf/src/budget_pdf/schedules.py`, or future spreadsheet / CSV
readers) and the application loader (`packages/haushalt`). Defined once in the
core package (`packages/malenter/src/malenter/schedule_reading.py`).

Readers are handed positioned pages (or lines) and the state's statutory
schedule forms from `StateProfile` (`haushaltsrecht`) and return this neutral
shape as UTF-8 JSON across `malenter.sandbox`. A reader knows **no
municipality**, **no fixed year**, **no fixed page**, and **no database**.

This is the single handover path for statutory schedules that are neither
budget statement plans nor annual-accounts statements (debt, reserves,
maturities, cash-flow memos, and future investment-project, grant, balance-sheet
and staffing schedules). Where another reader (such as `budget_pdf.holdings`
for `beteiligungen`) needs a schedule page covered by this contract (for
example § 6 Abs. 1 Nr. 17 GemHVO), both share the one schedule table reader.

## Evidence invariant

Every `ScheduleRow`, `ScheduleCheck`, and `ScheduleUnreadable` carries **exactly
one** source evidence field:

- `page` (`int | None`, 1-based): PDF page number for page-based documents, or `null` for line-based files.
- `source_line` (`int | None`, 1-based): physical line or row number for line-based files, or `null` for page-based documents.

Providing both or neither raises `ValueError` at construction time.

## Top-level `ScheduleReading`

| Field | Type | Meaning |
|---|---|---|
| `tables` | `ScheduleTable[]` | Parsed statutory schedule tables in document order |
| `unreadable` | `ScheduleUnreadable[]` | Recognised or candidate schedule pages whose table text could not be read (raster scans, embedded images, undecodable coded fonts) |
| `pages` | `int` | Total number of pages in a page-based document (`0` for line-based files) |
| `source_lines` | `int` | Total number of lines in a line-based file (`0` for page-based documents) |

## `ScheduleTable`

| Field | Type | Meaning |
|---|---|---|
| `schedule` | `str` | Statutory schedule key declared on `StateProfile` (for example `loans_nr2`, `total_debt_nr17`, `liabilities_maturity`, `credit_like_nr9`, `ve_maturities`, `reserves_provisions_nr4`, `equity_reserves_5yr`, `debt_overview_report`, `third_party_funds_memo`, `cash_flow_memo`) |
| `legal_reference` | `str` | Legal reference declared on `StateProfile` |
| `title` | `str` | Printed schedule heading/title |
| `pages` | `int[]` | 1-based PDF pages spanned by this table (empty for line-based files) |
| `source_lines` | `int[]` | 1-based file lines spanned by this table (empty for page-based documents) |
| `unit_eur` | `int \| null` | Default monetary unit scale in euros (`1`, `1000`, `1000000`), or `null` when mixed/non-monetary |
| `is_empty_notice` | `bool` | `true` when the page prints a statutory empty notice (`Fehlanzeige`) instead of rows |
| `empty_notice_text` | `str \| null` | Verbatim empty-notice text when `is_empty_notice = true` |
| `rows` | `ScheduleRow[]` | Neutral extracted amount cells in printed order |
| `checks` | `ScheduleCheck[]` | Recomputed arithmetic checks for every printed sum and roll-forward in the table |
| `footnotes` | `dict[str, str]` | Footnote markers mapped to verbatim footnote text printed below the table |
| `problems` | `str[]` | Reader-detected structural or completeness problems |
| `notes` | `str[]` | Non-blocking reader notes |
| `check_status` | `"exact" \| "rounding" \| "failed" \| "incomplete" \| "unchecked" \| "empty_notice"` | Overall arithmetic and completeness verdict for this schedule table (`unchecked` when the table carries rows or printed headers without any printed total to prove; `empty_notice` only when the page prints a statutory empty notice such as `Fehlanzeige`) |

## `ScheduleRow`

| Field | Type | Meaning |
|---|---|---|
| `schedule` | `str` | Statutory schedule key from `StateProfile` |
| `row_key` | `str` | Stable semantic row key from `StateProfile` (or deterministic item slug for dynamic schedules such as lease contracts) |
| `printed_label` | `str \| null` | Row or column label as printed on the page, or `null` when a column header cannot be assembled safely without fragments |
| `row_order` | `int` | 1-based printed order of the row within the schedule |
| `is_total` | `bool` | Whether the row is a printed total or subtotal |
| `column_meaning` | `str` | Semantic meaning of the column (`opening_stock`, `closing_stock`, `stock_at_date`, `inflow`, `outflow`, `addition`, `withdrawal`, `change`, `change_pct`, `plan`, `actual`, `maturity_lt_1y`, `maturity_1_5y`, `maturity_gt_5y`, `maturity_year`, `per_resident_printed`, `carryover_authorisation`, `memo_borrowing`) |
| `basis` | `"actual" \| "plan" \| "unstated" \| "supplement_previous" \| "supplement_change" \| "supplement_new" \| null` | Basis of the figure (`unstated` when a non-accounts document prints a year without a plan/actual label), or `null` where not applicable |
| `basis_inferred` | `bool` | `true` when `basis` was inferred from explicit document structure rather than printed on the row/column |
| `fiscal_year` | `int \| null` | Fiscal year the figure refers to (`null` when not tied to one fiscal year) |
| `as_of_date` | `str \| null` | ISO date `YYYY-MM-DD` when the column prints a balance date (for example `2025-12-31` or `2026-01-01`), or `null` |
| `maturity_year` | `int \| null` | Target maturity year for commitment-maturity schedules, or `null` |
| `maturity_open_ended` | `bool` | `true` for open-ended maturity columns such as `2030ff` |
| `amount` | `str` (exact decimal) | Exact decimal value scaled to `unit` |
| `unit` | `"EUR" \| "EUR_per_resident" \| "percent" \| "FTE"` | Unit of `amount` |
| `precision_eur` | `int \| null` | Source rounding step in euros (`1`, `1000`, `10000`, etc.), or `null` for non-monetary units |
| `page` | `int \| null` | 1-based PDF page (or first page of an undecodable coded-font span; mutually exclusive with `source_line`) |
| `page_end` | `int \| null` | Optional 1-based end page when an undecodable coded-font span cannot be narrowed to one page; `null` for a single page |
| `source_line` | `int \| null` | 1-based file line (mutually exclusive with `page`) |
| `section` | `str \| null` | Optional section heading under which the row stands |
| `footnote_marks` | `str[]` | Footnote markers attached to the row or column |

## `ScheduleCheck`

| Field | Type | Meaning |
|---|---|---|
| `schedule` | `str` | Statutory schedule key checked |
| `check_kind` | `"rollforward" \| "vertical_sum" \| "horizontal_sum" \| "total_debt_i" \| "total_debt_ii" \| "yoy_change"` | Arithmetic rule checked |
| `subject` | `str` | Deterministic key naming the checked row, column, or year |
| `fiscal_year` | `int \| null` | Fiscal year checked, where applicable |
| `printed_value` | `str` (exact decimal) | Printed total or change value |
| `computed_value` | `str` (exact decimal) | Value recomputed from printed component rows/columns |
| `tolerance` | `str` (exact decimal) | Allowed rounding tolerance for the table's printed precision |
| `status` | `"exact" \| "rounding" \| "failed"` | Arithmetic check verdict |
| `page` | `int \| null` | 1-based PDF page (or first page of an undecodable coded-font span; mutually exclusive with `source_line`) |
| `page_end` | `int \| null` | Optional 1-based end page when an undecodable coded-font span cannot be narrowed to one page; `null` for a single page |
| `source_line` | `int \| null` | 1-based file line (mutually exclusive with `page`) |
| `note` | `str \| null` | Optional diagnostic note |

## `ScheduleUnreadable`

| Field | Type | Meaning |
|---|---|---|
| `schedule` | `str` | Schedule key whose heading matched, or `unknown` for an undecodable/scanned candidate page |
| `reason` | `str` | Plain reason why the page could not be read |
| `page` | `int \| null` | 1-based PDF page (or first page of an undecodable coded-font span; mutually exclusive with `source_line`) |
| `page_end` | `int \| null` | Optional 1-based end page when an undecodable coded-font span cannot be narrowed to one page; `null` for a single page |
| `source_line` | `int \| null` | 1-based file line (mutually exclusive with `page`) |
