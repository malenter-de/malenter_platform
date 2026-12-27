# budget_pdf

Reads the partial and overall plans of a German municipal budget PDF
(Teilergebnisplan, Teilfinanzplan, Ergebnisplan and Finanzplan, in the model
forms of Schleswig-Holstein), the tables of a supplementary budget
(Nachtragshaushalt, both overall and partial plans), and the statements of
annual accounts (Jahresabschluss: Ergebnisrechnung and Finanzrechnung), fills
the core neutral reading format (`malenter.reading`, contract in
[`spec/readings/budget_reading.md`](../../spec/readings/budget_reading.md)),
and checks every printed total via `malenter.statement_checks`. It knows no
municipality and no database: what it
reads is configured nowhere, and a page it cannot place is reported, not
guessed. Why the platform parses instead of transcribing, and what the plans
look like, is in
[`docs/research/budget-2026-12.md`](../../docs/research/budget-2026-12.md),
"Measured on the plans".

## Running it

```bash
just budget-pdf ~/datasets/MALENTE_DE/HAUSHALT/2026-12-16/Finanzen/Haushaltsplan_2026.pdf
```

That is `python -m budget_pdf <pdf>... --out _workspace/budget_pdf [--state SH]`.
`--state` selects the federal state's `StateProfile` from `haushaltsrecht`
(default `SH`); an unknown state code exits 2 with a sentence naming the code
and the available profiles. A
plan of 700 pages takes about two minutes. For each document it prints the
number of tables, how their check came out (with the supplement number when
supplementary tables were read), repaired/unknown character counts and any
outlined pages, then every table that needs a person, with the reason. Exit
status 0 means every table was read whole and every total holds; 1 means at
least one table needs a person or a plan page could not be read. Pages left out
on purpose (memo pages, the project lists of `Teilfinanzplan B`) are counted in
the output and do not change the exit status.

It writes three files per document:

| File | One line per | Holds |
|---|---|---|
| `<name>.tables.csv` | table | the document's SHA-256, statement, year, the budget unit and the units above it, pages, the check's status, its differences and problems, `supplement`, `overall`, `notes`, `kind` |
| `<name>.amounts.csv` | amount | table, row, item, account groups, label, column with kind and year, the amount (whole euros for whole-euro plans; decimal EUR strings for cent plans and annual accounts), page, `part` |
| `<name>.outlined.csv` | outlined page | the document's SHA-256 and page number of every page drawn as vector curves without a usable text layer |

An item is a number of five digits or more that opens a label below a row:
the accounts a detailed plan breaks a row into, or the products of a
department's plan. `breakdown` says whether the row is the sum of its
items (`yes`) or the items merely follow a total row (`no`, for example
when a detailed partial financial plan omits numbered rows 37 to 43 and
prints the financing accounts `692xxxx`–`793xxxx` directly below row 36;
the statutory Schleswig-Holstein model forms, total rules, account groups,
product-framework patterns, chart-of-accounts entries and § 6 Abs. 1 Nr. 1
tax-overview catalogue live in [`packages/haushaltsrecht/`](../haushaltsrecht/README.md)
and are handed to the reader via its `StateProfile`). When rows 37 to 43 are printed on
the page, they are read as normal rows with their items under them and
checked by row 43's rule.

A row number the page misprints is placed only where the page leaves no
other reading: a row printed with the number of the row right above it, or
with an Excel overflow marker (`####`) in the row-number column, with the
next number missing and the one after it the next row below on the same
page, is that missing row. `notes` says so (`page 305: row 39 printed as 38`,
the general finance product in the plans 2021 and 2023; `page 233: row 13
printed as ####`, product group 553 in 2022), and the table's totals are
checked as usual, so a wrong placement would fail them. Total rows printed
without a row number (`= Erträge`,
`= Aufwendungen`, etc. in pivot-table layouts) are placed by matching their
label and position between the surrounding numbered rows, noted as
`page <p>: row <n> placed by label`, and checked by the same totals. Any
other repeated or falling row number is a problem of its table.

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
`n` (`None` / empty in CSV on yearly plans), and supports three layouts:

- **Four-column form** (`Ergebnisplan`, `Finanzplan`, `Teilergebnisplan`,
  columns 4 to 7): `bisheriger Ansatz`, `mehr`, `weniger`,
  `neuer Gesamtansatz`, all with kind `plan`, the year printed over columns 4
  and 7, and `part` set to `previous`, `more`, `less`, `new`. Empty cells in
  `more` or `less` produce no amount. Each row is checked for
  `previous + more - less = new`, and the model-form totals are checked on
  `previous` and on `new` (including both the 26-row and the 27-row partial
  result form with row 18 `Globale Minderaufwendungen`).
- **Six-column form** (`Teilfinanzplan`, columns 4 to 9): two triplets —
  `Ansatz` (`plan`, columns 4 to 6) and `Verpflichtungsermächtigungen`
  (`commitment`, columns 7 to 9) — each with `part` set to `previous`,
  `change` (signed), and `new`. Each row and triplet is checked for
  `previous + change = new`, and the model-form totals are checked on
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
model forms of Schleswig-Holstein (Muster 1 and 2). In a yearly plan, both the
overall `Ergebnisplan` and the overall `Finanzplan`, dated or with a bare
title, are read with `overall=True` and checked against Muster 1 and 2.

## Older budget plan layouts (2020 and 2022)

The plans 2020 and 2022 use bare titles (`Teilergebnisplan`, `Teilfinanzplan`,
`Ergebnisplan`, `Finanzplan`, or dated overall titles `Ergebnisplan <year>` /
`Finanzplan <year>` in 2022) and differ from the 2021/2023–2026 layout in
several ways handled from the page's own structure:

- **Columns and amounts:** the plan year is read solely from the `Haushaltsjahr`
  column heading (a bare-title page without one is skipped with `"no plan year"`).
  The 2020 layout carries no prior-year result column (columns `5` to `9` on
  result plans, `5` to `10` with `Verpflichtungsermächtigung` in column `7` on
  financial plans) and prints amounts to the cent (`41.100,00`), checked with
  zero tolerance in cents. The 2022 pivot-table layout swaps columns `1` (row
  number) and `2` (account groups), inserts an unnumbered
  `Verpflichtungsermächtigung` column between printed column numbers `6` and
  `7` on `Teilfinanzplan`, prints whole euros, leaves all-zero rows blank, and
  omits row numbers on `= ...` total rows (placed by label and position and
  recorded in `Table.notes`).
- **Negative expenses and outflows:** where a bare-title plan prints expense
  and outflow rows with a leading minus sign (`-804.779`), the reader flips
  the model form's subtracted rows (and their items) to the positive sign the
  model form's arithmetic expects. A `Verpflichtungsermächtigung` column is
  flipped only when its own outflow rows are printed negative.
- **Hidden PDF text:** white/near-white characters, characters outside the
  active PDF clipping path, and characters painted over by a subsequent opaque,
  normal-blend fill (`/ca >= 0.99`, `/BM` normal or compatible, such as hidden
  Excel header/filter cells) are skipped during text extraction; translucent
  highlights leave underlying text visible.
- **Duplicate unit headers:** a bare-title plan does not repeat a summary or
  detailed table for the same unit and statement; if the source PDF misprints a
  unit header so that a second table repeats an already-seen unit, the repeat
  is flagged as a problem (`incomplete`, naming both pages) instead of being
  silently accepted.
- **Unit levels and mapping:** instead of explicit level prefixes
  (`Produktbudget`, `Budgetgruppe`, ...), these plans print the hierarchy as
  lines of the state's product framework above the table. Standalone
  parenthesised filter lines such as `(Mehrere Elemente)` or `(Alle)` are
  skipped, and each remaining line maps to a `Unit(level, key, code, name)` in
  top-down order (`parents` then `unit`):

  | Printed header | `level` | `key` | `code` | `name` |
  |---|---|---|---|---|
  | `1 Sachbereich Hauptamt` | `Sachbereich` | `1` | `None` | `Hauptamt` |
  | `5 Budget Gemeindeorgane` (or `5 Gemeindeorgane`) | `Budget` | `5` | `None` | `Gemeindeorgane` |
  | `1.1.` / `1.1` `Innere Verwaltung` (or range `2.1.-2.4. Schulträgeraufgaben`) | `Produktbereich` | `11` (`21-24`) | `1.1` (`2.1-2.4`) | `Innere Verwaltung` |
  | `1.1.1.` / `1.1.1` `Verwaltungssteuerung und -service` | `Produktgruppe` | `111` | `1.1.1` | `Verwaltungssteuerung und -service` |
  | `1.1.1.20` `<name>` | `Produkt` | `11120` | `1.1.1.20` | `<name>` |

  Framework-numbered units carry the dotless form in `key` (`111`, `11120`, `11` /
  `21-24`) and keep the dotted product-framework code in `code` (`1.1.1`,
  `1.1.1.20`, `1.1` / `2.1-2.4`). That way the same `Produktgruppe` has the same `(level, key)` and base slug
  (`produktgruppe-111`) in 2020 and 2022 as in 2021 and 2023–2026, where those
  plans print dotless keys (`Produktgruppe 111`) and the release derives the
  dotted `code`. (In 2023–2026, products are printed under `Produktbudget` with
  a six-digit budget key and the dotted product number in `code`, whereas 2020
  and 2022 print `Produkt` directly with the framework number.)

  Overall plans (`Ergebnisplan`, `Finanzplan`) carry `overall=True` and
  `Unit("", None, None, "")` (mapped to `Gesamthaushalt` in `haushalt.load`).

## Annual accounts

An annual accounts PDF (Jahresabschluss, "ohne Teilrechnungen") closes a fiscal
year to the cent. The reader recognises `Ergebnisrechnung <year>` and
`Finanzrechnung <year>` as overall tables (`accounts=True`, `cents=True`,
`kind="annual_accounts"`) and passes over other chapters (balance sheet, notes,
management report) as well as memo (`Nachrichtlich:`) and footnote pages.

- **Columns:** previous year's result (`result`, `year - 1`, omitted on 2019's
  four-column summary), updated plan (`plan`, `year`), year's actual result
  (`result`, `year`), and carried-over authorisations (`carryover`, `year + 1`,
  where `-` on income/inflow rows produces no amount and counts as zero). The
  comparison column (`Vergleich Ansatz / Ist`) is checked (`plan - actual` on
  `Ergebnisrechnung`, `actual - plan` on `Finanzrechnung`) and never emitted as
  amounts.
- **Exact cent checks:** every total row (including sub-rows `35a`/`35b`/`35c`
  in `Finanzrechnung`), every item breakdown (including negated outflow row 20
  whose items are printed positive), and every comparison cell is checked with
  zero tolerance in cents. Omitted zero-only component rows in `Finanzrechnung`
  count as zero when the total row holds.
- **Output:** `python -m budget_pdf` names the document kind and closing year
  in its summary line (`[annual_accounts <year>]`), `<name>.tables.csv` records
  `kind`, and `<name>.amounts.csv` writes cent amounts as decimal EUR strings
  (`-380378.34`).

## Preliminary-report tax overview (§ 6 (1) no. 1 GemHVO)

`budget_pdf.tax_overview` reads the five-year table of single taxes, key
general grants and levies from the preliminary report (*Vorbericht*, "Übersicht
über die Steuereinnahmen und wichtigsten Finanzzuweisungen sowie die Umlagen",
in 1,000 EUR / TEUR), both standalone (`read_tax_overviews`) and during a
single `read_tables` pass (`Reading.tax_overviews` and
`Reading.tax_overview_unreadable`):

- **Columns by headers:** columns are located by their fiscal-year and unit
  (`in TEUR`) headers rather than by printed column numbers (which documents
  occasionally misnumber as `1 3 4 5 6 6`). Known kind heads (`Ergebnis`,
  `Ist`, `Plan`, `Ansatz`, `Soll`) are mapped to `result` / `plan`; unlabeled
  columns keep `printed_kind = None`, and any unknown column head or unit is
  recorded as a problem (`incomplete`, never guessed).
- **Lines by canonical labels:** wrapped two- and three-line labels are joined
  and matched strictly against the statutory line catalogue; any unknown or
  duplicate line label is recorded as a problem. Numbered footnotes below the
  table (such as cameral-budget notes on earlier columns) are captured verbatim.
- **Sum checks (`check_tax_overview`):** every column checks `Summe der
  allgemeinen Deckungsmittel`, `Summe der Umlagen`, and `Differenz` within
  rounding of 1,000 EUR (1 TEUR) per component line.
- **Unreadable scans:** a page carrying the § 6 Abs. 1 Nr. 1 heading without
  readable table text (for example an embedded raster image) is recorded in
  `unreadable_pages` / `tax_overview_unreadable`.

## Statutory holdings overviews (§ 6 (1) no. 13–17 GemHVO and Annex 4.4)

`budget_pdf.holdings` (`read_holdings_overviews`, `read_holdings_pages`) reads
the statutory holdings overviews attached to budget plans, supplementary
budgets and annual accounts into the core neutral handover type
[`malenter.holdings_reading.HoldingsReading`](../../spec/readings/holdings_reading.md),
driven by `StateProfile.holdings_overview_form`:

- **No organisation or municipality knowledge:** every extracted fact carries
  its verbatim `printed_name` (or `is_municipality_total=True` on Nr. 17
  municipality-wide total debt rows); matching printed names to
  `core.organisation` belongs strictly to `beteiligungen`.
- **Basis honesty (`unstated` and `basis_inferred`):** annual accounts fix
  `actual`; explicitly labelled columns/rows carry `actual` or `plan` with
  `basis_inferred=False`; plan/supplement columns or rows without a printed
  basis label carry `unstated` (never guessed as `actual`); context-inferred
  plan/position figures (such as Nr. 13 capital in a plan, unlabelled Nr. 14
  result rows of the budget year or later, or unlabelled Nr. 16 sub-table columns) set
  `basis_inferred=True`.
- **Footnotes:** footnote definitions at the foot of an overview (serving every
  sub-table on the page) are matched by marker to cells, rows and column
  headers, attaching their verbatim text to `HoldingsFact.footnote`; a marker
  used in the table without a footnote text on the page is recorded in
  `HoldingsReading.skipped`.
- **Recomputed checks and refusal of silent losses:** printed sums
  (`Gesamt I`, `Gesamt II`), loan roll-forwards and capital share ratios are
  recomputed into `HoldingsSumCheck`. Unknown or mixed monetary units,
  unparseable cell tokens and nameless numeric rows raise `ValueError`;
  unreadable raster pages (including adjacent raster overviews) and recognised
  headings yielding no facts are recorded in `HoldingsReading.skipped`.

### Outlined pages and what is not read

- **What an outlined page is:** some PDFs draw page text as filled vector
  curves instead of characters. A page is detected as outlined by what it
  draws, not by the length of its footer: at least 100 filled, unstroked
  Bézier curves and more than twice as many such curves as non-whitespace
  text-layer characters (so pages carrying longer text footers or headers such
  as `Seite 7 186`, `Seite 4 von 89` or `583 / 621` still count), unless its
  text layer already holds a written table's column-number line.
- **How outlined form pages are read:** the reader performs no OCR and hardcodes
  no font or municipality. On outlined pages, filled dark curves and
  glyph-sized rectangles (excluding table borders) are grouped into characters,
  words and lines by geometry, and each character is described by a
  scale-invariant vector shape matched with a geometric tolerance. The
  document's alphabet is learned fresh per document from known places of the
  model forms — the column-number line (`1` to `7` or `1` to `9`), sequential
  row numbers, the form's column headings, the account groups and row labels
  printed as text on the written pages of the same document, and any decoded
  word with unknown shapes that matches exactly one non-numeric word of the
  same document's text layer (its written pages: contents, preliminary report,
  form labels), letter for letter except at the unknown shapes — using only
  places where the count and order of shapes fit the known text. With that
  alphabet, outlined form pages are decoded into the same positioned word lines
  that written pages produce, so the parser and checks run unchanged; the
  alphabet is discarded when the document ends. When `read_pages` is called
  with a page subset (`numbers`), the alphabet is learned only from the
  requested pages — read the whole document to learn from all written and
  outlined pages.
- **What is reported instead of guessed:** any shape that would receive two
  different characters during learning is dropped from the alphabet and
  reported in the command's output. Any shape not in the alphabet (or
  ambiguous between two characters) becomes U+FFFD and is recorded with its
  page and place. Where that unknown shape appears only in a unit name or a row
  label, the name or label keeps U+FFFD, the unknown shape is recorded in the
  table's `notes`, and the table's status follows its arithmetic (`exact`,
  `rounding` or `failed`). An unknown shape in an amount, a row number, a
  column heading, or a unit's level, key or code remains a problem of its table
  and keeps it `incomplete` (never `exact`). Outlined pages that hold no form
  table (such as annexed enterprise plans) remain unread, are recorded in
  `Reading.outlined`, reported in the summary line, and written to
  `<name>.outlined.csv`.
- **Not read:** non-table outlined pages, the list of individual investment
  measures (`Teilfinanzplan - B. Planung einzelner Investitionsmaßnahmen`) and
  memo (`Nachrichtlich`) blocks. The pages of the last two are listed in
  `Reading.skipped` with their reason.

## What it covers

The yearly budget plans 2020 through 2026 across all three layouts (2020
cent-denominated bare-title tables, 2022 pivot-table bare-title tables with
dated overall plans, and the 2021 / 2023–2026 layout), supplementary budgets
(Nachtragshaushalt), and annual accounts (Jahresabschluss).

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
