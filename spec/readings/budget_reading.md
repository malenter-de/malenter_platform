# Budget and statement reading

Contract between every budget/statement format reader (`packages/budget_pdf`, `packages/kslplus`,
and future spreadsheet or CSV readers) and the application loader (`packages/haushalt`,
and future accounting applications). Defined once in the core package
(`packages/malenter/src/malenter/reading.py`) and checked by
`packages/malenter/src/malenter/statement_checks.py`.

Every format fills this same neutral shape as Python dataclasses that cross the
`malenter.sandbox` boundary as strictly validated UTF-8 JSON. Readers know no
database and no municipality; loaders and checks know no PDF or spreadsheet
reader.

## Evidence invariant

Every read row, item, or sub-row carries **exactly one** source evidence field:

- `page` (`int | None`, 1-based): PDF page number for page-based documents, or `null` for line-based files.
- `source_line` (`int | None`, 1-based): physical line or row number for CSV, spreadsheet, or other line-based files, the position of the record for files without lines of their own (JSON), or `null` for page-based documents.

Exactly one of `page` or `source_line` is a positive integer (`>= 1`); providing
both or neither is a validation error at construction time (`ValueError`).

## Top-level `Reading`

| Field | Type | Meaning |
|---|---|---|
| `tables` | `Table[]` | Statements read from the document, in document order |
| `skipped` | `(int, str)[]` | `(page_or_line, reason)` entries for pages/sections not read as a table |
| `outlined` | `int[]` | 1-based page numbers whose text is drawn as vector outlines without a decoded statement |
| `tax_overviews` | `TaxOverviewTable[]` | Preliminary-report tax overview tables (§ 6 Abs. 1 Nr. 1 GemHVO), where present |
| `tax_overview_unreadable` | `(int, str)[]` | `(page, reason)` entries for tax-overview headings without readable table text |
| `schedules` | `ScheduleTable[]` | Statutory budget schedule tables (debt, reserves, maturities, cash-flow memos, and future schedules; see [`schedule_reading.md`](schedule_reading.md)), where present |
| `schedules_unreadable` | `ScheduleUnreadable[]` | Recognised or candidate statutory schedule pages whose table text could not be read (raster scans, embedded images, undecodable coded fonts) |
| `pages` | `int` | Total number of pages in a page-based document (`0` for line-based files) |
| `source_lines` | `int` | Total number of lines in a line-based file (`0` for page-based documents) |
| `repaired` | `int` | Count of repaired font glyphs (PDF readers; `0` otherwise) |
| `unknown` | `int` | Count of unmapped glyphs (PDF readers; `0` otherwise) |
| `alphabet_size` | `int` | Count of learned outline shapes (PDF readers; `0` otherwise) |
| `dropped_shapes` | `tuple[str, ...][]` | Ambiguous outline shapes dropped during decoding (PDF readers; empty otherwise) |

## `Unit`

| Field | Type | Meaning |
|---|---|---|
| `level` | `str` | Printed level word (e.g. `Produktbudget`, `Produkt`, `Produktgruppe`); empty string on overall plans (`OVERALL_UNIT`) |
| `key` | `str \| null` | Unit's own key as printed, or `null` |
| `code` | `str \| null` | Unit's code in the state's product framework where printed, or `null` |
| `name` | `str` | Unit's name as printed |

## `Column`

| Field | Type | Meaning |
|---|---|---|
| `number` | `int` | Printed or positional 1-based column number |
| `kind` | `"result" \| "plan" \| "commitment" \| "carryover" \| null` | What the column holds (`null` when unrecognised; causes `incomplete` on load) |
| `year` | `int \| null` | Fiscal year the column covers; `null` for undated commitment columns |
| `centre` | `float` | Optional horizontal x-centre used during PDF layout parsing (default `0.0` for non-PDF readers) |
| `part` | `"previous" \| "more" \| "less" \| "new" \| "change" \| null` | Supplementary-budget column role; `null` for yearly plans and annual accounts |

## `Row`, `SubRow` and `Item`

### `Row` (model-form row)

| Field | Type | Meaning |
|---|---|---|
| `number` | `int` | Row number in the state's model form |
| `page` | `int \| null` | 1-based page number (mutually exclusive with `source_line`) |
| `source_line` | `int \| null` | 1-based file line number (mutually exclusive with `page`) |
| `groups` | `str[]` | Printed account groups beside the row |
| `words` | `str[]` | Printed label words (joined by spaces as `label`) |
| `amounts` | `dict[int, int]` | Map `column_number -> amount` (whole euros, or cents when `Table.cents` is `true`) |
| `items` | `Item[]` | Breakdown items directly below this row (accounts or products) |
| `operator` | `str \| null` | Printed sign/operator (`+`, `-`, `=`, etc.) where present |
| `comparison` | `int \| null` | Printed comparison-column value for annual accounts (checked, not stored as an amount) |
| `dashes` | `set[int]` | Column numbers printing an explicit dash (`-`) |

### `SubRow` (alphabetic sub-row of a model form, e.g. `35a`–`35e`)

| Field | Type | Meaning |
|---|---|---|
| `code` | `str` | Sub-row code matching `^\d{1,2}[a-f]$` |
| `page` | `int \| null` | 1-based page number (mutually exclusive with `source_line`) |
| `source_line` | `int \| null` | 1-based file line number (mutually exclusive with `page`) |
| `groups` | `str[]` | Printed account groups |
| `words` | `str[]` | Printed label words |
| `amounts` | `dict[int, int]` | Map `column_number -> amount` |
| `operator` | `str \| null` | Printed sign/operator where present |
| `comparison` | `int \| null` | Printed comparison-column value for annual accounts |
| `dashes` | `set[int]` | Column numbers printing an explicit dash (`-`) |

### `Item` (account or product line)

| Field | Type | Meaning |
|---|---|---|
| `number` | `str` | Printed item number (account number, product number, or legacy identifier) |
| `row` | `int \| null` | Parent model-form row number; `null` for form-free tables (`Table.form_free = true`) |
| `page` | `int \| null` | 1-based page number (mutually exclusive with `source_line`) |
| `source_line` | `int \| null` | 1-based file line number (mutually exclusive with `page`) |
| `groups` | `str[]` | Printed account groups |
| `words` | `str[]` | Printed label words |
| `amounts` | `dict[int, int]` | Map `column_number -> amount` |
| `comparison` | `int \| null` | Printed comparison-column value for annual accounts |
| `dashes` | `set[int]` | Column numbers printing an explicit dash (`-`) |
| `item_kind` | `"account" \| "product" \| "subrow" \| null` | Explicit semantic kind of the item (`account`, `product`, or `subrow`); when `null`, classified on load by the state profile's proven rule (`^\d{1,2}[a-f]$` → `subrow`, `^\d{7}$` → `account`, `^\d{5}$` → `product`). If undecidable, the item line and its amounts are left out (not stored in `haushalt.line` / `haushalt.amount`), named in `check_notes`, and the table is marked `incomplete` |
| `account` | `str \| null` | Account number when the item carries an account (`item_kind = "account"`) |
| `product` | `str \| null` | Product number when the item carries a product (`item_kind = "product"`, or a form-free row carrying both `product` and `account`) |

## `Table`

| Field | Type | Meaning |
|---|---|---|
| `statement` | `"result" \| "financial"` | Result or financial statement |
| `year` | `int` | Plan year (for plans/supplements) or closing fiscal year (for annual accounts) |
| `unit` | `Unit` | Most specific unit of this table (`OVERALL_UNIT` for overall statements) |
| `parents` | `Unit[]` | Units above `unit`, top-down |
| `columns` | `Column[]` | Ordered amount columns |
| `rows` | `dict[int, Row]` | Model-form rows keyed by row number (used when `form_free = false`) |
| `pages` | `int[]` | 1-based pages spanned by this table (empty for line-based files) |
| `source_lines` | `int[]` | 1-based file lines spanned by this table (empty for page-based documents) |
| `extra` | `Item[]` | Non-breakdown items following a model-form total row |
| `problems` | `str[]` | Reader-detected structural or arithmetic problems (forces `incomplete`) |
| `notes` | `str[]` | Non-blocking reader notes (e.g. misprinted row number placed by unambiguous context) |
| `supplement` | `int \| null` | Positive supplement number for a supplementary budget; `null` otherwise |
| `overall` | `bool` | `true` for whole-budget overall statements |
| `accounts` | `bool` | `true` for annual accounts statements |
| `cents` | `bool` | `true` when amounts are stored in exact cents (rounded half away from zero to euros on load) |
| `bare_plan` | `bool` | `true` for older bare-title layouts allowing blank all-zero rows and blank commitment columns |
| `form_free` | `bool` | `true` when the source carries no state model form (e.g. a flat list of product × account × amount in `items`) |
| `comparison_column` | `int \| null` | Printed column number of the annual-accounts comparison column |
| `subrows` | `dict[str, SubRow]` | Alphabetic sub-rows keyed by code (e.g. `"35a"`) |
| `items` | `Item[]` | Flat item lines for form-free tables (`form_free = true`) |
| `printed_totals` | `dict[int, int]` | Optional printed column totals (`column_number -> amount`) on a form-free table to verify against `sum(items)` |

## Check verdicts (`malenter.statement_checks.check`)

| Table kind | Status | Meaning | Releasable? |
|---|---|---|---|
| Model-form (`form_free = false`) | `exact` | Every model-form total, sub-row, item breakdown, comparison and supplement rule holds with zero difference | yes |
| Model-form (`form_free = false`) | `rounding` | Only differences within rounding tolerance (half a euro per term) | yes |
| Model-form (`form_free = false`) | `failed` | At least one total differs beyond rounding | no (held back) |
| Model-form (`form_free = false`) | `incomplete` | Missing row/amount/column or reader problem | no (held back) |
| Form-free (`form_free = true`) | `sums_only` | No state model form checked; at least one `printed_totals` column was supplied and every supplied total equals the sum of `items` (within rounding when whole euros, exact when cents). Covers the whole table, including any column without a printed total (which is noted as unproven in `check_notes`); never labeled `exact` | yes (never labeled `exact`) |
| Form-free (`form_free = true`) | `unchecked` | No state model form and no `printed_totals` supplied; items are syntactically valid with no reader problems, no sums proved | yes (never labeled `exact`) |
| Form-free (`form_free = true`) | `failed` | At least one supplied `printed_totals` column disagrees with the sum of `items` beyond rounding | no (held back) |
| Form-free (`form_free = true`) | `incomplete` | Any of the seven form-free completeness failures — empty `columns`, empty `items`, attached model-form `rows`, attached model-form `subrows`, a column with an unknown `kind`, a `printed_totals` entry for an undeclared column, or an item amount for an undeclared column — or non-empty `table.problems` | no (held back) |

Nothing without a checked model form is ever given `exact` or `rounding`.

A supplementary table whose columns all carry `part = "change"` states the
changes alone, without the figure before or after. It has no horizontal sum to
prove; its columns are checked like a plan's.

## Reader selection from source configuration

A budget source declaration (`instances/<instance>/sources/<id>.toml`) selects its
reader in `[load]`:

```toml
[load]
archive = "budget"
order = 10
from_state = true
reader = "budget_pdf"
```

When `[load].reader` is omitted, it defaults to `"budget_pdf"`. Unknown reader
names fail with an explicit error listing the supported readers. Every reader
runs inside `malenter.sandbox` and returns a `malenter.reading.Reading`.
