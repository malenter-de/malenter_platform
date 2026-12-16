# budget_pdf

Reads the partial plans of a German municipal budget PDF (Teilergebnisplan
and Teilfinanzplan, in the model forms of Schleswig-Holstein) and checks
every printed total against its rows. It knows no municipality: what it
reads is configured nowhere, and a page it cannot place is reported, not
guessed. Why the platform parses instead of transcribing, and what the
plans look like, is in
[`docs/research/budget-2026-12.md`](../../docs/research/budget-2026-12.md),
"Measured on the plans".

## Running it

```bash
just budget-pdf ~/datasets/MALENTE_DE/HAUSHALT/2026-12-16/Finanzen/Haushaltsplan_2026.pdf
```

That is `python -m budget_pdf <pdf>... --out _workspace/budget_pdf`. A
plan of 700 pages takes about two minutes. For each document it prints the
number of tables and how their check came out, then every table that needs
a person, with the reason. Exit status 0 means every table was read whole
and every total holds; 1 means at least one table needs a person.

It writes two files per document:

| File | One line per | Holds |
|---|---|---|
| `<name>.tables.csv` | table | the document's SHA-256, statement, year, the budget unit and the units above it, pages, the check's status, its differences and problems |
| `<name>.amounts.csv` | amount | table, row, item, account groups, label, column with kind and year, the amount in whole euros, page |

An item is a number of five digits or more that opens a label below a row:
the accounts a detailed plan breaks a row into, or the products of a
department's plan. `breakdown` says whether the row is the sum of its
items (`yes`) or the items merely follow a total row (`no`, the loans and
repayments of the general finance product).

The check's status:

| Status | Means |
|---|---|
| `exact` | every total equals the sum of its rows, and every row the sum of its items |
| `rounding` | some differ by no more than rounding explains: half a euro per term |
| `failed` | a total differs by more; the table needs a person |
| `incomplete` | a row, an amount or a column could not be read, or the page contradicts itself; the table needs a person |

## What it covers

The layout of the plans 2021 and 2023 to 2026, every budget level they
print. The plan 2020 (another program, amounts in cents) and the plan 2022
(Excel pivot tables) need adapters of their own.

Fonts embedded without a ToUnicode map are repaired with the glyph map of
the full font, `src/budget_pdf/glyphs/<family>.json`. `just glyph-maps`
writes the maps from the fonts installed on the machine; a new family
goes into `FONTS` in `scripts/glyph_maps.py`.

## Tests

The tests build their pages and PDFs themselves (`tests/conftest.py`):
the originals are archived, never served, so no page of a real plan is in
the repository. One system test reads the archived plans and passes only
when no total fails and the tables needing a person are exactly the ones
it names:

```bash
BUDGET_PDF_ARCHIVE=~/datasets/MALENTE_DE/HAUSHALT/2026-12-16 just test-system packages/budget_pdf
```
