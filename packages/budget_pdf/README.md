# budget_pdf

Reads the partial plans of a German municipal budget PDF (Teilergebnisplan
and Teilfinanzplan, in the model forms of Schleswig-Holstein) and the tables
of a supplementary budget (Nachtragshaushalt, both overall and partial plans),
and checks every printed total against its rows. It knows no municipality:
what it reads is configured nowhere, and a page it cannot place is reported,
not guessed. Why the platform parses instead of transcribing, and what the
plans look like, is in
[`docs/research/budget-2026-12.md`](../../docs/research/budget-2026-12.md),
"Measured on the plans".

## Running it

```bash
just budget-pdf ~/datasets/MALENTE_DE/HAUSHALT/2026-12-16/Finanzen/Haushaltsplan_2026.pdf
```

That is `python -m budget_pdf <pdf>... --out _workspace/budget_pdf`. A
plan of 700 pages takes about two minutes. For each document it prints the
number of tables, how their check came out (with the supplement number when
supplementary tables were read), repaired/unknown character counts and any
outlined pages, then every table that needs a person, with the reason. Exit
status 0 means every table was read whole and every total holds; 1 means at
least one table needs a person or a plan page was skipped.

It writes three files per document:

| File | One line per | Holds |
|---|---|---|
| `<name>.tables.csv` | table | the document's SHA-256, statement, year, the budget unit and the units above it, pages, the check's status, its differences and problems, `supplement`, `overall` |
| `<name>.amounts.csv` | amount | table, row, item, account groups, label, column with kind and year, the amount in whole euros, page, `part` |
| `<name>.outlined.csv` | outlined page | the document's SHA-256 and page number of every page drawn as vector curves without a usable text layer |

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

## Supplementary budgets

A supplementary budget (Nachtragshaushalt) amends a year's plan. The reader
recognises a supplementary table by its title, `<plan> <year> - <n>.Nachtrag`
(with or without a blank after the dash or full stop), sets `supplement` to
`n` (`None` / empty in CSV on yearly plans), and supports two layouts:

- **Four-column form** (`Ergebnisplan`, `Finanzplan`, `Teilergebnisplan`,
  columns 4 to 7): `bisheriger Ansatz`, `mehr`, `weniger`,
  `neuer Gesamtansatz`, all with kind `plan`, the year printed over columns 4
  and 7, and `part` set to `previous`, `more`, `less`, `new`. Empty cells in
  `more` or `less` produce no amount. Each row is checked for
  `previous + more - less = new`, and the model-form totals are checked on
  `previous` and on `new`.
- **Three-line form** (`Teilfinanzplan`, column numbers `4, 5, 6` through
  `16, 17, 18`): each printed column (`Ansatz`, `Verpfl.Erm.`, `Planung`)
  yields three columns with `part` set to `previous`, `change` (signed), and
  `new` from the row marks `a)`, `b)`, `c)`. An omitted `b)` line produces no
  amount. Each row and printed column is checked for `previous + change = new`,
  and the model-form totals are checked on `previous` and on `new`.

Overall supplementary plans (`Ergebnisplan` and `Finanzplan` with a
`- <n>.Nachtrag` suffix) have `overall` set to `True` (`yes` in CSV) and an
empty unit `Unit("", None, None, "")`, and are checked against the overall
model forms of Schleswig-Holstein (Muster 1 and 2). Yearly overall plans stay
unread.

### Outlined pages and what is not read

- **Outlined pages (`outlined`):** some PDFs draw page text as vector curves
  instead of characters. A page with at most 5 non-whitespace characters (a
  bare page number) and at least 100 Bézier curves (excluding straight table
  lines and rectangles) is recorded in `Reading.outlined`, reported with its
  count and page numbers in the command's summary line, and written to
  `<name>.outlined.csv`. Pages drawn as curves that also carry a longer text
  footer or header (more than 5 non-whitespace characters, such as
  `Seite 4 von 89` or `583 / 621`, as on annexed enterprise plans) are not
  counted under this threshold. The reader performs no text recognition (OCR).
- **Not read:** outlined pages, the list of individual investment measures
  (`Teilfinanzplan - B. Planung einzelner Investitionsmaßnahmen`), yearly
  overall plans, and non-integer memo or third-party rows (`35a`–`35f`,
  `Nachrichtlich`).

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
