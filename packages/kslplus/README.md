# kslplus

Reads the budget answers of the KSLplus portal (KSL Softwerk GmbH) into the
platform's neutral [budget reading](../../spec/readings/budget_reading.md).
Knows no municipality, no address and no database: it is handed an archived
JSON answer and what the source declares about it.

| Reads | Gives |
|---|---|
| `GetHaushaltsSummeByProdukt` with `summenTyp` 3 (result plan) or 4 (financial plan) | One overall table in cents: the rows of the model form, and below each row its accounts with their product |

- **Kinds:** `budget_plan` and `supplementary_budget`. A supplementary
  budget's answer holds the changes only, so its columns carry
  `part = "change"`. Annual accounts and interim reports have other columns
  and are refused.
- **The answer does not say which state it is.** Kind, plan year and
  supplement number are handed in; the years the answer covers are checked
  against them.
- **`source_line`** is the position of a record in the answer, form rows and
  accounts counted in one sequence. The ids in the answer are made up by the
  server at every request and are not used.
- **Memo rows** that repeat accounts of earlier rows (net depreciation) are
  skipped and listed in `Reading.skipped`.
- **Amounts** arrive as binary floats; what is off a full cent by more than
  noise is refused.

What the portal holds, for which years, and how it compares with the printed
plans: [docs/research/sources-2026-12.md](../../docs/research/sources-2026-12.md#the-budget-portals-data-interface-kslplus).
