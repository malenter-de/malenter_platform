# Proof of the totals against the printed documents, 2026-12-22

Release checked: `haushalt` **2026-12-21.4** (plans 2020 to 2026, annual
accounts 2019 to 2025, 1st supplementary budget 2026). The documents were read
again from the archive with `pdftotext` by a reader of its own, never with
`budget_pdf`. Repeat it with
[`just budget-proof`](../development/budget-pipeline.md), which takes about
12 seconds; it exits 1 today because of E1.

Nothing in the data was changed.

## Result

| | Figures compared | Equal | Different | of which known correction | rounding | fault of the document | our error |
|---|---:|---:|---:|---:|---:|---:|---:|
| by the script | 209,260 | 208,192 | 1,068 | 104 | 355 | 592 | 17 |
| read by eye | 300 | 296 | 4 | 0 | 0 | 4 | 0 |
| together | 209,560 | 208,488 | 1,072 | 104 | 355 | 596 | 17 |

The first row is what the script counts, the second the two scanned pages it
cannot read; the tables per year below add up to the third. Every fault of a
document stands as a finding in `instances/malente/proof.toml` with its
reason, so the script fails again as soon as one of these figures, or any
other, changes.

- **Accounts 2019 to 2025:** every printed figure of both statements, account
  lines and previous-year columns included, equals the release.
- **Overall plans against the released whole:** every difference is a known
  correction.
- **Supplement 2026:** both overall plans, previous and new, equal the figures
  before and after it.
- **No printed number was unreadable.** The only pages without a text layer
  are the two overviews of plan 2020, read by eye (below).

## E. Errors of ours

### E1. Plan 2022: one unit's private-law receipts are released as public-law fees

PDF page 246, financial plan of product group 111 under Sachbereich 4 (unit
`4-11-produktgruppe-111`). Row 4 is blank in print; the figures stand in row 5
(`privatrechtliche Leistungsentgelte`), vertically centred on the line of its
account codes. The release files them under row 4 (`63 ...
Leistungsentgelte`):

| Column | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---:|---:|---:|---:|---:|---:|
| printed in row 5 | 0 | 1,198,650 | 1,112,700 | 782,000 | 802,300 | 785,600 |
| released in row 4 | 0 | 1,198,650 | 1,112,700 | 782,000 | 802,300 | 785,600 |

The page was checked on its rendered image. Totals (rows 9, 17, 36) are right,
so no arithmetic check could see it. Every sum over rows 4 and 5 of 2022 is
off by these amounts, and the portal names the wrong kind of receipt. It is the
only place in the seven plans with this layout and a blank row above.

**Proposed fix** (not applied): in `read_rows` of
`packages/budget_pdf/src/budget_pdf/plans.py` (the branch at line 1285,
`table.bare_plan and current is not None and not current.amounts`), also
require `parsed.words or not parsed.groups`: a line that carries only account
codes and amounts belongs to the row below. Tried on a copy of the package on
all seven plans, it moves exactly these six cells from row 4 to row 5 and
changes no other amount. Then add a test with this layout, load plan 2022 again
and release.

### E2. Four supplement lines lack their supplement number

`amounts.csv`, unit `produktbudget-900201`, plan 2026, financial rows 38 and
41, columns 6 and 7: `document_sha256` and `page` (137) are the supplement's,
but `supplement` is empty. All four amounts are 0, so no figure is wrong; a
reader who selects by `supplement` takes them for the plan's. **Proposed fix:**
in `packages/haushalt/src/haushalt/supplement.py`, the branch near line 2325
that adds unchanged cells of a new financing row, set `supplement` when the
cell takes the supplement's document.

## D. Errors in the documents that no correction names yet

In the order of what a reader of the portal is shown wrongly. "Every unit
figure is printed so" means the proof found each released summand on the page
it names.

### D1. Plan 2023 prints the fire brigade's financial plan twice

Budget group 3103 (PDF pages 189 to 190) prints a result plan of zeros for
2023 to 2026, because the fire brigade moved to 8101, but still a financial
plan: operating payments of 588,800 EUR, investments of 80,000 EUR and
commitments of 400,000 EUR for 2023. The overall financial plan (p. 100), the
statute (p. 3), the overview (p. 73) and Sachbereich 3's own table all leave it
out; 8101 (pp. 360 to 361) prints the same operating payments again. The
release holds both, so every sum of the leaf units' 2023 financial plans,
which the portal shows for the whole budget, counts the fire brigade twice.

**Proposed correction** (not applied; `note` and `note_en` to be written):

```toml
[[hold_back]]
plan_year = 2023
slug = "3103-produktgruppe-126"
statement = "financial"
reason = "Der Plan druckt für die nach 8101 umgezogene Feuerwehr den Teilfinanzplan ein zweites Mal (S. 189-190); der Gesamtfinanzplan (S. 100) und die Haushaltssatzung zählen ihn nicht mit."
```

### D2. Plan 2020 books an internal income as a negative expense

Unit `4-51-produktgruppe-511`, PDF page 257: row 25 (internal expenses) prints
+30,800 EUR for 2019 and 2020 in a plan that prints expenses negative, and row
24 (internal income) prints 0. The overall plan (p. 92) has internal income and
expenses of 1,285,600 and 1,280,600 EUR; the units add up to 30,800 EUR less on
both sides. The overview by product area (p. 81, scanned) counts the 30,800 EUR
as income of area 51. The units' results are unaffected.

**Proposed correction** (not applied): four `[[amend]]` entries for that unit
(`statement = "result"`, `page = 257`): row 24, columns 5 and 6, from 0 to
30800; row 25, columns 5 and 6, from -30800 to 0.

### D3. Plan 2024: the internal rent of 50,000 EUR outside the result plan

The amends of `corrections.toml` take 50,000 EUR of internal building rent out
of the overall **result** plan. The overall **financial** plan (p. 87, rows 5,
9, 12, 16, 2024 to 2027), the statute § 1 (p. 3, operating receipts and
payments) and the overviews by product area (pp. 60 and 62, column 2024) still
contain it. No overall financial plan is released for 2024, so there is nothing
to amend; the release follows the units.

The statute also gives loans of 3,558,400 EUR, the plan's investment payments,
while the financial plan (row 37, p. 88) and the general finance unit have
3,588,400 EUR.

### D4. Statute 2025 prints 0.00 for the result after the reserve

§ 1 (p. 1 of the statute's own file) states a shortfall of 2,137,350 EUR, a
use of the reserve of 0.00 and a result after it of 0.00. It is -2,137,350 EUR.

### D5. Statutes 2020 and 2021 leave the loans out of "investment and financing"

The two lines of § 1 state investment receipts and payments only (403,400 and
9,550,250 EUR for 2020; 294,400 and 9,188,150 EUR for 2021); loans and
repayment, which the wording includes and the other years' statutes add, are
missing.

### D6. Plan 2022: no partial plan prints the borrowing

Rows 37 to 43 of the financial plan (loans, repayment, cash loans) stand only
in the overall plan (p. 94). The general finance unit's pages (294 to 295) end
at the investment balance. A sum over units therefore shows no borrowing for
2022.

### D7. Plan 2021: the units' 2019 actual results do not add up

In the 2019 column the leaf units miss 41,797 EUR of other expenses (42,234
EUR of all expenses) and about 2,000 EUR of investment receipts against the
overall plan (pp. 82 to 85). The plan's own whole-budget table (p. 88)
agrees with the overall plan, and every unit figure is printed so.

### D8. The overviews of 2021 and 2022 follow other figures than the plan

- Plan 2021, column 2019 (pp. 75 to 80): a different preliminary result.
- Plan 2021, column 2019 (p. 80): the heading line of main area 6 prints 0.00
  as its operating balance, where no figure belongs; area 61 below it, the only
  one, prints 9,284,461 EUR.
- Plan 2021, column 2020: internal charges are left out (income 18,236,340
  EUR against 19,516,940 EUR of the overall plan).
- Plan 2021, column 2021: personnel expenses of areas 3 and 31-35 are 2,000
  EUR lower than the units'; the payments of areas 11, 12, 53 and 21-24 differ
  by 50 to 1,800 EUR, and area 25-29 lacks investment payments of 49,400 EUR
  that the overview of plan 2022 (p. 86) does print.
- Plan 2022, column 2020 (pp. 84 to 87): the final annual accounts 2020
  (personnel 5,266,679 EUR, as in the accounts), while the plan's own tables
  still show the preliminary result.

### D9. Columns of earlier years that the unit tables do not add up to

In the columns of actual results (2021 in plan 2023, 2022 in plan 2024, 2023 in
plan 2025, 2024 in plan 2026) and in the column of the previous plan (2022 in
plan 2023) the units do not add up to the overall plan. The overviews of plans
2023 to 2025 agree with the overall plan, so they differ from the units in the
same columns. In plan 2026, for instance, 463,300 EUR of 2024 stand under goods
and services in the overall plan and under other expenses in the units (p. 98).
Every unit figure is printed so.

## What the proof did not compare

- **Plan 2020, overviews by product area** (pp. 81 and 82) are scanned images,
  which the script reports as not compared. They were read by eye for this
  report (appendix): 15 product areas, over two years, with 4 columns on page
  81 and 6 on page 82. Of the 120 figures of income and expenses 116 equal the
  units (the 4 others are D2), of the 180 figures of payments all 180.
- **No overall financial plan is released for 2021 and 2023 to 2026:** the
  printed one is compared with the sum of the leaf units. Its rows 35a to 35f
  and 44 to 48 exist for the whole budget only and are compared with nothing.
  (Plan 2021 releases the financial plan of its whole-budget unit, printed on
  pages of its own, pp. 89 to 90; that one is compared with those pages.)
- **Account lines the supplement replaced:** where the 1st supplementary budget
  changes a unit, the release leaves the budget year of its account lines out.
  The plan's 49 figures there are listed as not compared.
- **Memo lines** (net depreciation, the hospital levy and the breakdown of
  financial assets) are not part of the release.
- **Units held back** by `corrections.toml` (2025, budget groups 3103 and 3104)
  are not in the release and not summed.
- **Supplement 2026:** unit figures are confirmed against the plan's pages, not
  against the supplement's partial plans; its overall plans are compared.

## Tables per year

"Different" counts every printed figure that is not the released one, whatever
the reason. **Cause:** a correction of `corrections.toml` (the entry named),
rounding (only actual results: each summand is released in whole euros), our
error (E1), or a fault of the document (D1 to D9). Page is the PDF page of the
printed figure. Columns are given as printed column number and year, the plan's
own year first.

### 2019

| Check | Compared | Equal | Different | Not compared |
|---|---:|---:|---:|---:|
| accounts financial | 182 | 182 | 0 | 0 |
| accounts result | 828 | 828 | 0 | 0 |

### 2020

| Check | Compared | Equal | Different | Not compared |
|---|---:|---:|---:|---:|
| accounts financial | 182 | 182 | 0 | 0 |
| accounts result | 898 | 898 | 0 | 0 |
| financial plan | 218 | 213 | 5 | 0 |
| leaf sums financial | 201 | 199 | 2 | 0 |
| leaf sums result | 120 | 116 | 4 | 0 |
| overview financial (read by eye) | 180 | 180 | 0 | 0 |
| overview result (read by eye) | 120 | 116 | 4 | 0 |
| result plan | 110 | 110 | 0 | 0 |
| statute | 9 | 7 | 2 | 0 |
| unit tables | 18,577 | 18,560 | 17 | 0 |

| Check | Row | PDF page | Column: printed → released | Cause |
|---|---|---:|---|---|
| financial plan | 35 | 94 | 7: commitment: 19,785,000 → -19,785,000 | known correction: amend 2020 Gesamthaushalt, financial p. 94 row 35 |
| financial plan | 36 | 95 | 7: commitment: 19,785,000 → -19,785,000 | known correction: amend 2020 Gesamthaushalt, financial p. 95 row 36 |
| financial plan | 44 | 95 | 7: commitment: 19,785,000 → -19,785,000 | known correction: amend 2020 Gesamthaushalt, financial p. 95 row 44 |
| financial plan | 45 | 95 | 6: 2020: none → -1,759,218 | known correction: amend 2020 Gesamthaushalt, financial p. 95 row 45 |
| financial plan | 48 | 95 | 7: commitment: 19,785,000 → -19,785,000 | known correction: amend 2020 Gesamthaushalt, financial p. 95 row 48 |
| leaf sums financial | 35 | 94 | 7: commitment: 19,785,000 → -19,785,000 | known correction: amend 2020 Gesamthaushalt, financial p. 94 row 35 |
| leaf sums financial | 36 | 95 | 7: commitment: 19,785,000 → -19,785,000 | known correction: amend 2020 Gesamthaushalt, financial p. 95 row 36 |
| leaf sums result | internal_in | 92 | 6: 2020: 1,280,600 → 1,249,800; 5: 2019: 1,285,600 → 1,254,800 | D2 |
| leaf sums result | internal_out | 92 | 6: 2020: 1,280,600 → 1,249,800; 5: 2019: 1,285,600 → 1,254,800 | D2 |
| statute | investing_financing_in | 1 | 2020: 403,400 → 9,703,400 | D5 |
| statute | investing_financing_out | 1 | 2020: 9,550,250 → 10,514,150 | D5 |
| unit tables | produktgruppe-546 result row 24 | 235 | 6: 2020: -300 → 0 | known correction: amend 2020 Produktgruppe 546, result p. 235 row 24 |
| unit tables | produktgruppe-611 result row 21 | 297 | 6: 2020: 0 → 5,000; 5: 2019: 0 → 5,000; 7: 2021: 0 → 5,000; 8: 2022: 0 → 5,000; 9: 2023: 0 → 5,000 | known correction: amend 2020 Produktgruppe 611, result p. 297 row 21 |
| unit tables | produktgruppe-612 financial row 44 | 303 | 7: commitment: 19,785,000 → 0 | known correction: amend 2020 Produktgruppe 612, financial p. 303 row 44 |
| unit tables | produktgruppe-612 result row 1 | 300 | 6: 2020: 1,000 → 0; 5: 2019: 2,500 → 0; 7: 2021: 2,500 → 0; 8: 2022: 2,500 → 0; 9: 2023: 2,500 → 0 | known correction: amend 2020 Produktgruppe 612, result p. 300 row 1 |
| unit tables | produktgruppe-612 result row 7 | 300 | 6: 2020: 0 → 1,000; 5: 2019: 0 → 2,500; 7: 2021: 0 → 2,500; 8: 2022: 0 → 2,500; 9: 2023: 0 → 2,500 | known correction: amend 2020 Produktgruppe 612, result p. 300 row 7 |

### 2021

| Check | Compared | Equal | Different | Not compared |
|---|---:|---:|---:|---:|
| accounts financial | 182 | 182 | 0 | 0 |
| accounts result | 826 | 826 | 0 | 0 |
| budget unit financial | 252 | 252 | 0 | 0 |
| budget unit result | 156 | 156 | 0 | 0 |
| financial plan | 0 | 0 | 0 | 324 |
| leaf sums financial | 258 | 241 | 17 | 66 |
| leaf sums result | 144 | 128 | 16 | 0 |
| overview financial | 271 | 208 | 63 | 0 |
| overview result | 441 | 290 | 151 | 0 |
| result plan | 132 | 132 | 0 | 0 |
| statute | 9 | 7 | 2 | 0 |
| unit tables | 31,995 | 31,995 | 0 | 0 |

| Check | Row | PDF page | Column: printed → released | Cause |
|---|---|---:|---|---|
| leaf sums financial | 4 | 84 | 4: 2019: 450,080 → 450,079 | rounding |
| leaf sums financial | 7 | 84 | 4: 2019: 687,049 → 686,673 | D7 |
| leaf sums financial | 8 | 84 | 4: 2019: 159,972 → 159,973 | rounding |
| leaf sums financial | 9 | 84 | 4: 2019: 15,824,101 → 15,823,724 | D7 |
| leaf sums financial | 10 | 84 | 4: 2019: 4,502,279 → 4,502,277 | rounding |
| leaf sums financial | 11 | 84 | 4: 2019: 195,606 → 195,607 | rounding |
| leaf sums financial | 12 | 84 | 4: 2019: 1,800,319 → 1,800,317 | rounding |
| leaf sums financial | 14 | 84 | 4: 2019: 6,587,414 → 6,587,415 | rounding |
| leaf sums financial | 16 | 84 | 4: 2019: 14,796,855 → 14,796,851 | rounding |
| leaf sums financial | 17 | 84 | 4: 2019: 1,027,246 → 1,026,871 | D7 |
| leaf sums financial | 20 | 84 | 4: 2019: 42,941 → 41,141 | D7 |
| leaf sums financial | 26 | 84 | 4: 2019: 900,740 → 898,939 | D7 |
| leaf sums financial | 29 | 84 | 4: 2019: 285,952 → 285,954 | rounding |
| leaf sums financial | 31 | 84 | 4: 2019: 1,873,191 → 1,873,192 | rounding |
| leaf sums financial | 34 | 84 | 4: 2019: 2,233,473 → 2,233,476 | rounding |
| leaf sums financial | 35 | 84 | 4: 2019: -1,332,734 → -1,334,535 | D7 |
| leaf sums financial | 36 | 85 | 4: 2019: -305,488 → -307,664 | D7 |
| leaf sums result | 4 | 82 | 4: 2019: 528,936 → 528,935 | rounding |
| leaf sums result | 6 | 82 | 4: 2019: 217,927 → 217,928 | rounding |
| leaf sums result | 7 | 82 | 4: 2019: 1,263,972 → 1,263,596 | D7 |
| leaf sums result | 10 | 82 | 4: 2019: 16,990,428 → 16,990,054 | D7 |
| leaf sums result | 11 | 82 | 4: 2019: 5,335,504 → 5,335,503 | rounding |
| leaf sums result | 12 | 82 | 4: 2019: 195,606 → 195,607 | rounding |
| leaf sums result | 13 | 82 | 4: 2019: 1,952,502 → 1,952,500 | rounding |
| leaf sums result | 14 | 82 | 4: 2019: 884,834 → 884,396 | D7 |
| leaf sums result | 15 | 82 | 4: 2019: 7,252,820 → 7,252,821 | rounding |
| leaf sums result | 16 | 82 | 4: 2019: 1,745,169 → 1,703,372 | D7 |
| leaf sums result | 17 | 82 | 4: 2019: 17,366,435 → 17,324,201 | D7 |
| leaf sums result | 18 | 82 | 4: 2019: -376,007 → -334,148 | D7 |
| leaf sums result | 19 | 82 | 4: 2019: 76,070 → 75,886 | D7 |
| leaf sums result | 21 | 82 | 4: 2019: -51,760 → -51,944 | D7 |
| leaf sums result | 22 | 82 | 4: 2019: -427,767 → -386,092 | D7 |
| leaf sums result | internal_out | 82 | 4: 2019: 1,319,553 → 1,319,554 | rounding |
| overview financial | 11 investing balance | 80 | 2019: -1,209,704 → -1,209,703 | rounding |
| overview financial | 11 investing out | 80 | 2019: 1,209,704 → 1,209,703 | rounding |
| overview financial | 11 operating balance | 80 | 2021: -2,793,100 → -2,793,050; 2020: -4,123,700 → -3,430,700; 2019: -2,683,537 → -2,683,532 | D8 |
| overview financial | 11 operating in | 80 | 2021: 1,243,150 → 1,243,200 | D8 |
| overview financial | 11 operating out | 80 | 2020: 4,192,100 → 3,499,100; 2019: 2,711,004 → 2,711,000 | D8 |
| overview financial | 12 investing balance | 80 | 2019: 177,758 → 177,759 | rounding |
| overview financial | 12 operating balance | 80 | 2021: -1,256,350 → -1,254,550; 2020: -1,133,450 → -1,049,950; 2019: -880,948 → -789,837 | D8 |
| overview financial | 12 operating in | 80 | 2021: 142,500 → 144,300; 2020: 215,100 → 203,000; 2019: 232,870 → 215,806 | D8 |
| overview financial | 12 operating out | 80 | 2020: 1,348,550 → 1,252,950; 2019: 1,113,818 → 1,005,643 | D8 |
| overview financial | 21-24 investing balance | 80 | 2020: -24,500 → -42,200 | D8 |
| overview financial | 21-24 investing out | 80 | 2020: 24,500 → 42,200 | D8 |
| overview financial | 21-24 operating balance | 80 | 2021: -2,051,050 → -2,052,850 | D8 |
| overview financial | 21-24 operating balance | 80 | 2019: -1,226,139 → -1,226,137 | rounding |
| overview financial | 21-24 operating in | 80 | 2021: 262,250 → 260,450 | D8 |
| overview financial | 21-24 operating in | 80 | 2019: 209,006 → 209,005 | rounding |
| overview financial | 21-24 operating out | 80 | 2019: 1,435,145 → 1,435,142 | rounding |
| overview financial | 25-29 investing balance | 80 | 2021: 0 → -49,400; 2020: 0 → -4,400 | D8 |
| overview financial | 25-29 investing out | 80 | 2021: 0 → 49,400; 2020: 0 → 4,400 | D8 |
| overview financial | 31-35 investing balance | 80 | 2019: -2,066 → -4,066 | D8 |
| overview financial | 31-35 investing out | 80 | 2019: 2,066 → 4,066 | D8 |
| overview financial | 31-35 operating balance | 80 | 2019: -262,748 → -262,747 | rounding |
| overview financial | 31-35 operating in | 80 | 2019: 168,731 → 168,730 | rounding |
| overview financial | 31-35 operating out | 80 | 2019: 431,479 → 431,477 | D8 |
| overview financial | 36 investing balance | 80 | 2019: 11,573 → 280,251 | D8 |
| overview financial | 36 investing out | 80 | 2019: 288,427 → 19,749 | D8 |
| overview financial | 36 operating balance | 80 | 2019: -1,093,554 → -1,093,553 | rounding |
| overview financial | 36 operating out | 80 | 2019: 1,449,816 → 1,449,814 | D8 |
| overview financial | 42 investing balance | 80 | 2019: 0 → -1,575 | D8 |
| overview financial | 42 investing out | 80 | 2019: 0 → 1,575 | D8 |
| overview financial | 42 operating balance | 80 | 2019: -117,553 → -117,551 | D8 |
| overview financial | 42 operating out | 80 | 2019: 119,295 → 119,294 | rounding |
| overview financial | 51 investing balance | 80 | 2019: 0 → -25,000 | D8 |
| overview financial | 51 investing out | 80 | 2019: 0 → 25,000 | D8 |
| overview financial | 51 operating out | 80 | 2019: 756,312 → 756,311 | rounding |
| overview financial | 53 investing balance | 80 | 2019: -37,189 → -37,188 | D8 |
| overview financial | 53 operating balance | 80 | 2021: 250,400 → 250,900; 2020: 283,300 → 232,800; 2019: 579,394 → 487,957 | D8 |
| overview financial | 53 operating in | 80 | 2021: 434,500 → 435,000; 2020: 558,600 → 559,100; 2019: 780,872 → 781,433 | D8 |
| overview financial | 53 operating out | 80 | 2020: 275,300 → 326,300; 2019: 201,478 → 293,476 | D8 |
| overview financial | 54 operating balance | 80 | 2019: -166,521 → -166,523 | D8 |
| overview financial | 54 operating out | 80 | 2019: 228,832 → 228,833 | rounding |
| overview financial | 55 operating in | 80 | 2019: 170,599 → 170,598 | rounding |
| overview financial | 55 operating out | 80 | 2019: 217,751 → 217,750 | rounding |
| overview financial | 57 operating balance | 80 | 2019: -1,610,752 → -1,610,750 | rounding |
| overview financial | 57 operating in | 80 | 2019: 20,213 → 20,214 | rounding |
| overview financial | 57 operating out | 80 | 2019: 1,630,965 → 1,630,963 | rounding |
| overview financial | 6 operating balance | 80 | 2019: 0 → 9,284,470 | D8 |
| overview financial | 61 operating balance | 80 | 2019: 9,284,461 → 9,284,470 | D8 |
| overview financial | 61 operating in | 80 | 2019: 13,749,410 → 13,749,419 | D8 |
| overview result | 1 expenses | 75 | 2020: 5,266,250 → 5,483,550; 2019: 4,799,613 → 5,402,228 | D8 |
| overview result | 1 income | 75 | 2020: 571,820 → 604,020 | D8 |
| overview result | 1 income | 75 | 2019: 856,611 → 856,610 | rounding |
| overview result | 1 personnel | 75 | 2020: 2,370,800 → 2,374,900; 2019: 2,679,230 → 2,683,250 | D8 |
| overview result | 1 result | 75 | 2020: -4,694,430 → -4,879,530; 2019: -3,943,002 → -4,545,618 | D8 |
| overview result | 11 expenses | 75 | 2020: 3,825,200 → 4,041,500; 2019: 3,476,061 → 4,075,417 | D8 |
| overview result | 11 expenses | 77 | 2020: 3,825,200 → 4,041,500; 2019: 4,075,664 → 4,075,417 | D8 |
| overview result | 11 income | 75 | 2020: 292,920 → 325,120 | D8 |
| overview result | 11 income | 75 | 2019: 500,515 → 500,514 | rounding |
| overview result | 11 income | 77 | 2020: 292,920 → 325,120 | D8 |
| overview result | 11 income | 77 | 2019: 500,515 → 500,514 | rounding |
| overview result | 11 personnel | 75 | 2020: 1,606,100 → 1,610,200; 2019: 1,738,063 → 1,742,083 | D8 |
| overview result | 11 personnel | 77 | 2020: 1,606,100 → 1,610,200; 2019: 1,738,063 → 1,742,083 | D8 |
| overview result | 11 result | 75 | 2020: -3,532,280 → -3,716,380; 2019: -2,975,546 → -3,574,903 | D8 |
| overview result | 11 result | 77 | 2020: -3,532,280 → -3,716,380; 2019: -3,575,149 → -3,574,903 | D8 |
| overview result | 12 expenses | 75 | 2020: 1,441,050 → 1,442,050; 2019: 1,323,553 → 1,326,811 | D8 |
| overview result | 12 expenses | 77 | 2020: 1,441,050 → 1,442,050 | D8 |
| overview result | 12 expenses | 77 | 2019: 1,326,812 → 1,326,811 | rounding |
| overview result | 12 result | 75 | 2020: -1,162,150 → -1,163,150; 2019: -967,456 → -970,715 | D8 |
| overview result | 12 result | 77 | 2020: -1,162,150 → -1,163,150 | D8 |
| overview result | 2 expenses | 75 | 2020: 1,688,650 → 1,696,650; 2019: 1,489,579 → 1,504,809 | D8 |
| overview result | 2 income | 75 | 2019: 231,123 → 231,124 | rounding |
| overview result | 2 personnel | 75 | 2019: 332,721 → 332,720 | rounding |
| overview result | 2 result | 75 | 2020: -1,471,950 → -1,479,950; 2019: -1,258,456 → -1,273,685 | D8 |
| overview result | 21-24 expenses | 75 | 2020: 1,652,850 → 1,660,850; 2019: 1,454,426 → 1,469,655 | D8 |
| overview result | 21-24 expenses | 77 | 2020: 1,652,850 → 1,660,850; 2019: 1,470,083 → 1,469,655 | D8 |
| overview result | 21-24 income | 75 | 2019: 231,123 → 231,124 | rounding |
| overview result | 21-24 income | 77 | 2019: 231,123 → 231,124 | rounding |
| overview result | 21-24 personnel | 75 | 2019: 332,721 → 332,720 | rounding |
| overview result | 21-24 personnel | 77 | 2019: 332,721 → 332,720 | rounding |
| overview result | 21-24 result | 75 | 2020: -1,436,150 → -1,444,150; 2019: -1,223,303 → -1,238,531 | D8 |
| overview result | 21-24 result | 77 | 2020: -1,436,150 → -1,444,150; 2019: -1,238,960 → -1,238,531 | D8 |
| overview result | 25-29 expenses | 75 | 2019: 35,153 → 35,154 | rounding |
| overview result | 25-29 expenses | 77 | 2019: 35,153 → 35,154 | rounding |
| overview result | 25-29 result | 75 | 2019: -35,153 → -35,154 | rounding |
| overview result | 25-29 result | 77 | 2019: -35,153 → -35,154 | rounding |
| overview result | 3 expenses | 75 | 2020: 4,371,900 → 4,375,900; 2019: 1,998,371 → 1,985,222 | D8 |
| overview result | 3 income | 75 | 2019: 543,744 → 543,746 | rounding |
| overview result | 3 personnel | 75 | 2021: 494,400 → 496,400; 2019: 229,221 → 234,768 | D8 |
| overview result | 3 result | 75 | 2020: -2,743,250 → -2,747,250; 2019: -1,454,627 → -1,441,476 | D8 |
| overview result | 31-35 expenses | 75 | 2019: 410,820 → 379,699 | D8 |
| overview result | 31-35 expenses | 77 | 2019: 420,820 → 379,699 | D8 |
| overview result | 31-35 income | 75 | 2019: 172,186 → 172,187 | rounding |
| overview result | 31-35 income | 77 | 2019: 172,186 → 172,187 | rounding |
| overview result | 31-35 personnel | 75 | 2021: 248,700 → 250,700; 2019: 183,547 → 189,094 | D8 |
| overview result | 31-35 personnel | 77 | 2021: 248,700 → 250,700; 2019: 183,547 → 189,094 | D8 |
| overview result | 31-35 result | 75 | 2019: -238,634 → -207,512 | D8 |
| overview result | 31-35 result | 77 | 2019: -248,634 → -207,512 | D8 |
| overview result | 36 expenses | 75 | 2020: 3,998,100 → 4,002,100; 2019: 1,587,551 → 1,605,523 | D8 |
| overview result | 36 expenses | 77 | 2020: 3,998,100 → 4,002,100 | D8 |
| overview result | 36 income | 75 | 2019: 371,558 → 371,559 | rounding |
| overview result | 36 income | 77 | 2019: 371,558 → 371,559 | rounding |
| overview result | 36 result | 75 | 2020: -2,503,800 → -2,507,800; 2019: -1,215,993 → -1,233,964 | D8 |
| overview result | 36 result | 77 | 2020: -2,503,800 → -2,507,800 | D8 |
| overview result | 36 result | 77 | 2019: -1,233,965 → -1,233,964 | rounding |
| overview result | 5 expenses | 75 | 2020: 4,661,200 → 5,712,500; 2019: 2,775,858 → 4,768,092 | D8 |
| overview result | 5 income | 75 | 2020: 1,553,470 → 2,801,870; 2019: 2,702,538 → 2,701,977 | D8 |
| overview result | 5 result | 75 | 2020: -3,107,730 → -2,910,630; 2019: -73,320 → -2,066,115 | D8 |
| overview result | 51 income | 75 | 2020: 367,370 → 398,170 | D8 |
| overview result | 51 income | 78 | 2020: 367,370 → 398,170 | D8 |
| overview result | 51 result | 75 | 2020: -1,154,530 → -1,123,730 | D8 |
| overview result | 51 result | 78 | 2020: -1,154,530 → -1,123,730 | D8 |
| overview result | 52 expenses | 75 | 2020: 12,800 → 15,800; 2019: 15,866 → 18,104 | D8 |
| overview result | 52 expenses | 77 | 2020: 12,800 → 15,800 | D8 |
| overview result | 52 income | 75 | 2019: 97,526 → 97,343 | D8 |
| overview result | 52 income | 77 | 2019: 97,526 → 97,343 | D8 |
| overview result | 52 result | 75 | 2020: 14,200 → 11,200; 2019: 81,660 → 79,239 | D8 |
| overview result | 52 result | 77 | 2020: 14,200 → 11,200; 2019: 79,422 → 79,239 | D8 |
| overview result | 53 expenses | 75 | 2020: 338,500 → 398,500; 2019: 265,484 → 377,431 | D8 |
| overview result | 53 expenses | 77 | 2020: 338,500 → 398,500 | D8 |
| overview result | 53 income | 75 | 2019: 607,029 → 606,653 | D8 |
| overview result | 53 income | 77 | 2019: 607,029 → 606,653 | D8 |
| overview result | 53 result | 75 | 2020: 222,700 → 162,700; 2019: 341,545 → 229,222 | D8 |
| overview result | 53 result | 77 | 2020: 222,700 → 162,700; 2019: 229,598 → 229,222 | D8 |
| overview result | 54 expenses | 75 | 2020: 731,200 → 1,291,500; 2019: 120,235 → 1,180,308 | D8 |
| overview result | 54 expenses | 77 | 2020: 731,200 → 1,291,500 | D8 |
| overview result | 54 income | 75 | 2019: 275,439 → 275,438 | rounding |
| overview result | 54 income | 77 | 2019: 275,439 → 275,438 | rounding |
| overview result | 54 result | 75 | 2020: -481,800 → -1,042,100; 2019: 155,203 → -904,870 | D8 |
| overview result | 54 result | 77 | 2020: -481,800 → -1,042,100 | D8 |
| overview result | 55 expenses | 75 | 2020: 275,100 → 637,100; 2019: -115,537 → 573,296 | D8 |
| overview result | 55 expenses | 77 | 2020: 275,100 → 637,100 | D8 |
| overview result | 55 expenses | 77 | 2019: 573,295 → 573,296 | rounding |
| overview result | 55 result | 75 | 2020: -80,500 → -442,500; 2019: 292,445 → -396,388 | D8 |
| overview result | 55 result | 77 | 2020: -80,500 → -442,500 | D8 |
| overview result | 55 result | 77 | 2019: -396,386 → -396,388 | rounding |
| overview result | 57 expenses | 75 | 2020: 1,781,700 → 1,847,700; 2019: 1,586,467 → 1,715,610 | D8 |
| overview result | 57 expenses | 77 | 2020: 1,781,700 → 1,847,700; 2019: 1,715,992 → 1,715,610 | D8 |
| overview result | 57 income | 75 | 2020: 153,900 → 1,371,500 | D8 |
| overview result | 57 income | 75 | 2019: 1,384,566 → 1,384,565 | rounding |
| overview result | 57 income | 77 | 2020: 153,900 → 1,371,500 | D8 |
| overview result | 57 income | 77 | 2019: 1,384,566 → 1,384,565 | rounding |
| overview result | 57 result | 75 | 2020: -1,627,800 → -476,200; 2019: -201,902 → -331,045 | D8 |
| overview result | 57 result | 77 | 2020: -1,627,800 → -476,200; 2019: -331,427 → -331,045 | D8 |
| overview result | 6 expenses | 75 | 2020: 4,423,800 → 4,498,800; 2019: 4,483,520 → 4,483,510 | D8 |
| overview result | 6 expenses | 78 | 2020: 4,423,800 → 4,498,800; 2019: 4,483,520 → 4,483,510 | D8 |
| overview result | 6 result | 75 | 2020: 9,641,300 → 9,566,300; 2019: 9,412,597 → 9,412,607 | D8 |
| overview result | 6 result | 78 | 2020: 9,641,300 → 9,566,300; 2019: 9,412,597 → 9,412,607 | D8 |
| overview result | 61 expenses | 75 | 2020: 4,423,800 → 4,498,800; 2019: 4,483,520 → 4,483,510 | D8 |
| overview result | 61 expenses | 78 | 2020: 4,423,800 → 4,498,800; 2019: 4,483,520 → 4,483,510 | D8 |
| overview result | 61 result | 75 | 2020: 9,641,300 → 9,566,300; 2019: 9,412,597 → 9,412,607 | D8 |
| overview result | 61 result | 78 | 2020: 9,641,300 → 9,566,300; 2019: 9,412,597 → 9,412,607 | D8 |
| statute | investing_financing_in | 2 | 2021: 294,400 → 9,188,150 | D5 |
| statute | investing_financing_out | 2 | 2021: 9,188,150 → 10,288,150 | D5 |

Not compared:

- financial plan: not released for the whole budget; compared as leaf sums (324)
- leaf sums financial: row 35a is printed for the whole budget only (6)
- leaf sums financial: row 35b is printed for the whole budget only (6)
- leaf sums financial: row 35c is printed for the whole budget only (6)
- leaf sums financial: row 35d is printed for the whole budget only (6)
- leaf sums financial: row 35e is printed for the whole budget only (6)
- leaf sums financial: row 35f is printed for the whole budget only (6)
- leaf sums financial: row 44 is printed for the whole budget only (6)
- leaf sums financial: row 45 is printed for the whole budget only (6)
- leaf sums financial: row 46 is printed for the whole budget only (6)
- leaf sums financial: row 47 is printed for the whole budget only (6)
- leaf sums financial: row 48 is printed for the whole budget only (6)

### 2022

| Check | Compared | Equal | Different | Not compared |
|---|---:|---:|---:|---:|
| accounts financial | 182 | 182 | 0 | 0 |
| accounts result | 886 | 886 | 0 | 0 |
| financial plan | 324 | 324 | 0 | 0 |
| leaf sums financial | 258 | 217 | 41 | 0 |
| leaf sums result | 144 | 134 | 10 | 0 |
| overview financial | 396 | 329 | 67 | 0 |
| overview result | 264 | 202 | 62 | 0 |
| result plan | 132 | 132 | 0 | 0 |
| statute | 9 | 9 | 0 | 0 |
| unit tables | 8,962 | 8,945 | 17 | 0 |

| Check | Row | PDF page | Column: printed → released | Cause |
|---|---|---:|---|---|
| leaf sums financial | 2 | 93 | 4: 2020: 6,025,030 → 6,025,031 | rounding |
| leaf sums financial | 4 | 93 | 6: 2022: 641,600 → 1,754,300; 5: 2021: 369,500 → 1,568,150; 7: 2023: 648,600 → 1,430,600; 8: 2024: 648,600 → 1,450,900; 9: 2025: 648,600 → 1,434,200 | E1 (our error) |
| leaf sums financial | 4 | 93 | 4: 2020: 399,938 → 399,939 | rounding |
| leaf sums financial | 5 | 93 | 6: 2022: 1,149,800 → 37,100; 5: 2021: 1,239,350 → 40,700; 7: 2023: 819,100 → 37,100; 8: 2024: 839,400 → 37,100; 9: 2025: 822,700 → 37,100 | E1 (our error) |
| leaf sums financial | 5 | 93 | 4: 2020: 38,669 → 38,670 | rounding |
| leaf sums financial | 9 | 93 | 4: 2020: 16,644,322 → 16,644,323 | rounding |
| leaf sums financial | 10 | 93 | 4: 2020: 4,984,136 → 4,984,137 | rounding |
| leaf sums financial | 12 | 93 | 4: 2020: 1,841,273 → 1,841,274 | rounding |
| leaf sums financial | 14 | 93 | 4: 2020: 7,429,882 → 7,429,884 | rounding |
| leaf sums financial | 16 | 93 | 4: 2020: 16,374,100 → 16,374,098 | rounding |
| leaf sums financial | 17 | 93 | 4: 2020: 270,222 → 270,223 | rounding |
| leaf sums financial | 26 | 94 | 4: 2020: 292,968 → 292,969 | rounding |
| leaf sums financial | 29 | 94 | 4: 2020: 569,050 → 569,051 | rounding |
| leaf sums financial | 34 | 94 | 4: 2020: 3,746,069 → 3,746,068 | rounding |
| leaf sums financial | 37 | 94 | 6: 2022: 4,001,200 → 0; 5: 2021: 8,893,750 → 0; 7: 2023: 10,821,400 → 0; 8: 2024: 10,784,200 → 0; 9: 2025: 12,531,900 → 0 | D6 |
| leaf sums financial | 39 | 94 | 4: 2020: 4,000,000 → 0 | D6 |
| leaf sums financial | 40 | 94 | 6: 2022: 1,528,900 → 0; 5: 2021: 1,100,000 → 0; 4: 2020: 674,917 → 0; 7: 2023: 2,013,900 → 0; 8: 2024: 2,613,900 → 0; 9: 2025: 3,063,900 → 0 | D6 |
| leaf sums financial | 42 | 94 | 4: 2020: 500,000 → 0 | D6 |
| leaf sums financial | 43 | 94 | 6: 2022: 2,472,300 → 0; 5: 2021: 7,793,750 → 0; 4: 2020: 2,825,083 → 0; 7: 2023: 8,807,500 → 0; 8: 2024: 8,170,300 → 0; 9: 2025: 9,468,000 → 0 | D6 |
| leaf sums result | 2 | 91 | 4: 2020: 6,149,484 → 6,149,485 | rounding |
| leaf sums result | 5 | 91 | 4: 2020: 38,028 → 38,029 | rounding |
| leaf sums result | 6 | 91 | 4: 2020: 124,725 → 124,726 | rounding |
| leaf sums result | 10 | 91 | 4: 2020: 16,924,503 → 16,924,504 | rounding |
| leaf sums result | 11 | 91 | 4: 2020: 4,927,040 → 4,927,041 | rounding |
| leaf sums result | 13 | 91 | 4: 2020: 1,864,356 → 1,864,354 | rounding |
| leaf sums result | 16 | 91 | 4: 2020: 1,848,539 → 1,848,538 | rounding |
| leaf sums result | 18 | 91 | 4: 2020: 716,643 → 716,646 | rounding |
| leaf sums result | 21 | 91 | 4: 2020: -117,189 → -117,190 | rounding |
| leaf sums result | 22 | 91 | 4: 2020: 599,454 → 599,456 | rounding |
| overview financial | 1 investing balance | 86 | 2020: -2,153,201 → -2,167,112 | D8 |
| overview financial | 1 investing out | 86 | 2020: 2,172,857 → 2,186,768 | D8 |
| overview financial | 1 operating balance | 86 | 2020: -3,084,684 → -3,846,462 | D8 |
| overview financial | 1 operating in | 86 | 2020: 1,286,681 → 288,894 | D8 |
| overview financial | 1 operating out | 86 | 2020: 4,371,365 → 4,135,355 | D8 |
| overview financial | 11 investing balance | 86 | 2020: -1,959,535 → -1,976,153 | D8 |
| overview financial | 11 investing out | 86 | 2020: 1,959,535 → 1,976,153 | D8 |
| overview financial | 11 operating balance | 86 | 2020: -2,015,719 → -2,888,760 | D8 |
| overview financial | 11 operating in | 86 | 2020: 1,115,675 → 117,887 | D8 |
| overview financial | 11 operating out | 86 | 2020: 3,131,394 → 3,006,646 | D8 |
| overview financial | 12 investing balance | 86 | 2020: -193,666 → -190,959 | D8 |
| overview financial | 12 investing out | 86 | 2020: 213,322 → 210,615 | D8 |
| overview financial | 12 operating balance | 86 | 2020: -1,068,965 → -957,702 | D8 |
| overview financial | 12 operating in | 86 | 2020: 171,006 → 171,007 | rounding |
| overview financial | 12 operating out | 86 | 2020: 1,239,971 → 1,128,709 | D8 |
| overview financial | 2 investing balance | 86 | 2020: 110,113 → 99,347 | D8 |
| overview financial | 2 investing in | 86 | 2020: 164,764 → 164,765 | rounding |
| overview financial | 2 investing out | 86 | 2020: 54,651 → 65,417 | D8 |
| overview financial | 2 operating balance | 86 | 2020: -1,695,891 → -1,225,139 | D8 |
| overview financial | 2 operating out | 86 | 2020: 2,007,050 → 1,536,298 | D8 |
| overview financial | 21-24 investing balance | 86 | 2020: 110,493 → 99,727 | D8 |
| overview financial | 21-24 investing in | 86 | 2020: 164,764 → 164,765 | rounding |
| overview financial | 21-24 investing out | 86 | 2020: 54,271 → 65,037 | D8 |
| overview financial | 21-24 operating balance | 86 | 2020: -1,665,231 → -1,194,479 | D8 |
| overview financial | 21-24 operating out | 86 | 2020: 1,976,390 → 1,505,638 | D8 |
| overview financial | 3 operating balance | 86 | 2020: -1,616,979 → -1,437,911 | D8 |
| overview financial | 3 operating out | 86 | 2020: 2,316,195 → 2,137,127 | D8 |
| overview financial | 31-35 operating balance | 86 | 2020: -276,073 → -143,720 | D8 |
| overview financial | 31-35 operating in | 86 | 2020: 112,676 → 112,677 | rounding |
| overview financial | 31-35 operating out | 86 | 2020: 388,750 → 256,396 | D8 |
| overview financial | 36 operating balance | 86 | 2020: -1,340,905 → -1,294,191 | D8 |
| overview financial | 36 operating out | 86 | 2020: 1,927,445 → 1,880,731 | D8 |
| overview financial | 4 operating balance | 86 | 2020: -610,035 → -501,752 | D8 |
| overview financial | 4 operating in | 86 | 2020: 154,296 → 154,297 | rounding |
| overview financial | 4 operating out | 86 | 2020: 764,331 → 656,049 | D8 |
| overview financial | 42 operating balance | 86 | 2020: -255,648 → -147,365 | D8 |
| overview financial | 42 operating out | 86 | 2020: 256,021 → 147,739 | D8 |
| overview financial | 5 investing balance | 86 | 2020: -1,190,111 → -1,133,382 | D8 |
| overview financial | 5 investing in | 86 | 2020: 89,412 → 108,548 | D8 |
| overview financial | 5 investing out | 86 | 2020: 1,279,523 → 1,241,930 | D8 |
| overview financial | 5 operating balance | 86 | 2020: -2,591,652 → -2,620,026 | D8 |
| overview financial | 5 operating in | 86 | 2020: 924,755 → 905,619 | D8 |
| overview financial | 5 operating out | 86 | 2020: 3,516,407 → 3,525,645 | D8 |
| overview financial | 51 investing balance | 86 | 2020: -469,500 → -472,808 | D8 |
| overview financial | 51 investing out | 86 | 2020: 484,500 → 487,808 | D8 |
| overview financial | 51 operating balance | 86 | 2020: -1,148,248 → -1,144,940 | D8 |
| overview financial | 51 operating out | 86 | 2020: 1,256,871 → 1,253,563 | D8 |
| overview financial | 53 investing balance | 86 | 2020: -277,383 → -225,920 | D8 |
| overview financial | 53 investing in | 86 | 2020: 0 → 1,486 | D8 |
| overview financial | 53 investing out | 86 | 2020: 277,383 → 227,406 | D8 |
| overview financial | 53 operating balance | 86 | 2020: 376,655 → 324,169 | D8 |
| overview financial | 53 operating in | 86 | 2020: 568,118 → 566,632 | D8 |
| overview financial | 53 operating out | 86 | 2020: 191,463 → 242,463 | D8 |
| overview financial | 54 investing balance | 86 | 2020: -352,463 → -343,583 | D8 |
| overview financial | 54 investing in | 86 | 2020: 4,412 → 22,062 | D8 |
| overview financial | 54 investing out | 86 | 2020: 356,875 → 365,645 | D8 |
| overview financial | 54 operating balance | 86 | 2020: -212,510 → -228,356 | D8 |
| overview financial | 54 operating in | 86 | 2020: 60,623 → 42,973 | D8 |
| overview financial | 54 operating out | 86 | 2020: 273,134 → 271,329 | D8 |
| overview financial | 55 investing balance | 86 | 2020: 0 → -31 | D8 |
| overview financial | 55 investing out | 86 | 2020: 0 → 31 | D8 |
| overview financial | 55 operating balance | 86 | 2020: -45,098 → -45,067 | D8 |
| overview financial | 55 operating out | 86 | 2020: 190,090 → 190,059 | D8 |
| overview financial | 57 investing balance | 87 | 2020: -160,766 → -161,040 | D8 |
| overview financial | 57 investing out | 87 | 2020: 160,766 → 161,040 | D8 |
| overview financial | 57 operating balance | 87 | 2020: -1,582,539 → -1,545,920 | D8 |
| overview financial | 57 operating out | 87 | 2020: 1,596,558 → 1,559,940 | D8 |
| overview result | 1 expenses | 84 | 2020: 5,673,922 → 4,169,661 | D8 |
| overview result | 1 income | 84 | 2020: 1,843,389 → 279,187 | D8 |
| overview result | 1 personnel | 84 | 2020: 2,526,247 → 2,213,582 | D8 |
| overview result | 1 result | 84 | 2020: -3,830,533 → -3,890,474 | D8 |
| overview result | 11 expenses | 84 | 2020: 4,047,322 → 3,064,132 | D8 |
| overview result | 11 income | 84 | 2020: 1,527,673 → 75,358 | D8 |
| overview result | 11 personnel | 84 | 2020: 1,669,508 → 1,486,473 | D8 |
| overview result | 11 result | 84 | 2020: -2,519,650 → -2,988,774 | D8 |
| overview result | 12 expenses | 84 | 2020: 1,626,599 → 1,105,529 | D8 |
| overview result | 12 income | 84 | 2020: 315,716 → 203,829 | D8 |
| overview result | 12 personnel | 84 | 2020: 856,739 → 727,109 | D8 |
| overview result | 12 result | 84 | 2020: -1,310,883 → -901,700 | D8 |
| overview result | 2 expenses | 84 | 2020: 2,062,520 → 1,491,085 | D8 |
| overview result | 2 income | 84 | 2020: 265,462 → 262,666 | D8 |
| overview result | 2 personnel | 84 | 2020: 340,002 → 340,003 | rounding |
| overview result | 2 result | 84 | 2020: -1,797,058 → -1,228,419 | D8 |
| overview result | 21-24 expenses | 84 | 2020: 2,031,314 → 1,460,235 | D8 |
| overview result | 21-24 income | 84 | 2020: 265,462 → 262,666 | D8 |
| overview result | 21-24 personnel | 84 | 2020: 340,002 → 340,003 | rounding |
| overview result | 21-24 result | 84 | 2020: -1,765,852 → -1,197,569 | D8 |
| overview result | 25-29 expenses | 84 | 2020: 31,206 → 30,850 | D8 |
| overview result | 25-29 result | 84 | 2020: -31,206 → -30,850 | D8 |
| overview result | 3 expenses | 84 | 2020: 2,590,049 → 2,272,149 | D8 |
| overview result | 3 income | 84 | 2020: 741,232 → 716,347 | D8 |
| overview result | 3 result | 84 | 2020: -1,848,816 → -1,555,802 | D8 |
| overview result | 31-35 expenses | 84 | 2020: 531,604 → 307,024 | D8 |
| overview result | 31-35 income | 84 | 2020: 129,947 → 113,415 | D8 |
| overview result | 31-35 result | 84 | 2020: -401,658 → -193,609 | D8 |
| overview result | 36 expenses | 84 | 2020: 2,058,444 → 1,965,125 | D8 |
| overview result | 36 income | 84 | 2020: 611,286 → 602,932 | D8 |
| overview result | 36 result | 84 | 2020: -1,447,158 → -1,362,193 | D8 |
| overview result | 4 expenses | 84 | 2020: 705,271 → 518,212 | D8 |
| overview result | 4 income | 84 | 2020: 380,813 → 380,693 | D8 |
| overview result | 4 personnel | 84 | 2020: 110,549 → 110,548 | rounding |
| overview result | 4 result | 84 | 2020: -324,459 → -137,519 | D8 |
| overview result | 42 expenses | 84 | 2020: 334,011 → 146,952 | D8 |
| overview result | 42 income | 84 | 2020: 2,411 → 2,291 | D8 |
| overview result | 42 personnel | 84 | 2020: 110,549 → 110,548 | rounding |
| overview result | 42 result | 84 | 2020: -331,601 → -144,661 | D8 |
| overview result | 5 expenses | 84 | 2020: 5,239,392 → 3,480,931 | D8 |
| overview result | 5 income | 84 | 2020: 2,455,502 → 830,523 | D8 |
| overview result | 5 personnel | 84 | 2020: 2,037,844 → 2,010,871 | D8 |
| overview result | 5 result | 84 | 2020: -2,783,890 → -2,650,408 | D8 |
| overview result | 51 expenses | 84 | 2020: 1,201,528 → 1,168,104 | D8 |
| overview result | 51 income | 84 | 2020: 154,617 → 118,141 | D8 |
| overview result | 51 personnel | 84 | 2020: 835,676 → 808,703 | D8 |
| overview result | 51 result | 84 | 2020: -1,046,911 → -1,049,963 | D8 |
| overview result | 52 expenses | 84 | 2020: 14,724 → 8,513 | D8 |
| overview result | 52 income | 84 | 2020: 27,925 → 27,924 | rounding |
| overview result | 52 result | 84 | 2020: 13,201 → 19,411 | D8 |
| overview result | 53 expenses | 84 | 2020: 436,330 → 233,393 | D8 |
| overview result | 53 income | 84 | 2020: 486,580 → 464,799 | D8 |
| overview result | 53 result | 84 | 2020: 50,250 → 231,406 | D8 |
| overview result | 54 expenses | 84 | 2020: 1,242,419 → 309,131 | D8 |
| overview result | 54 income | 84 | 2020: 321,879 → 42,822 | D8 |
| overview result | 54 result | 84 | 2020: -920,540 → -266,309 | D8 |
| overview result | 55 expenses | 84 | 2020: 606,063 → 208,288 | D8 |
| overview result | 55 income | 84 | 2020: 165,623 → 161,823 | D8 |
| overview result | 55 result | 84 | 2020: -440,440 → -46,465 | D8 |
| overview result | 57 expenses | 85 | 2020: 1,738,328 → 1,553,502 | D8 |
| overview result | 57 income | 85 | 2020: 1,298,878 → 15,014 | D8 |
| overview result | 57 result | 85 | 2020: -439,449 → -1,538,488 | D8 |
| unit tables | 4-11-produktgruppe-111 financial row 4 | 246 | 6: 2022: none → 1,112,700; 5: 2021: none → 1,198,650; 4: 2020: none → 0; 8: 2023: none → 782,000; 9: 2024: none → 802,300; 10: 2025: none → 785,600 | E1 (our error) |
| unit tables | 4-11-produktgruppe-111 financial row 5 | 246 | ?: 1,198,650 → none | E1 (our error) |
| unit tables | sachbereich-3 result row 25 | 155 | 6: 2022: 215,700 → 219,700; 5: 2021: 215,700 → 219,700; 7: 2023: 215,700 → 219,700; 8: 2024: 215,700 → 219,700; 9: 2025: 215,700 → 219,700 | known correction: amend 2022 Sachbereich 3, result p. 155 row 25 |
| unit tables | sachbereich-3 result row 26 | 155 | 6: 2022: -6,997,200 → -7,001,200; 5: 2021: -6,663,950 → -6,667,950; 7: 2023: -6,715,400 → -6,719,400; 8: 2024: -6,727,300 → -6,731,300; 9: 2025: -6,340,700 → -6,344,700 | known correction: amend 2022 Sachbereich 3, result p. 155 row 26 |

### 2023

| Check | Compared | Equal | Different | Not compared |
|---|---:|---:|---:|---:|
| accounts financial | 182 | 182 | 0 | 0 |
| accounts result | 898 | 898 | 0 | 0 |
| financial plan | 0 | 0 | 0 | 324 |
| leaf sums financial | 258 | 192 | 66 | 66 |
| leaf sums result | 144 | 132 | 12 | 0 |
| overview financial | 396 | 337 | 59 | 0 |
| overview result | 264 | 235 | 29 | 0 |
| result plan | 132 | 132 | 0 | 0 |
| statute | 9 | 5 | 4 | 0 |
| unit tables | 26,583 | 26,583 | 0 | 0 |

| Check | Row | PDF page | Column: printed → released | Cause |
|---|---|---:|---|---|
| leaf sums financial | 4 | 100 | 6: 2023: 465,800 → 473,600; 7: 2024: 479,700 → 487,700; 8: 2025: 489,400 → 497,600; 9: 2026: 499,300 → 507,700 | D1 |
| leaf sums financial | 4 | 100 | 4: 2021: 476,159 → 476,160 | rounding |
| leaf sums financial | 6 | 100 | 6: 2023: 9,500 → 15,500; 7: 2024: 9,500 → 15,500; 8: 2025: 9,500 → 15,500; 9: 2026: 9,500 → 15,500 | D1 |
| leaf sums financial | 6 | 100 | 4: 2021: 212,614 → 212,613 | rounding |
| leaf sums financial | 7 | 100 | 4: 2021: 514,601 → 514,600 | rounding |
| leaf sums financial | 9 | 100 | 6: 2023: 23,896,400 → 23,910,200; 7: 2024: 23,447,100 → 23,461,100; 8: 2025: 19,628,200 → 19,642,400; 9: 2026: 20,049,800 → 20,064,200 | D1 |
| leaf sums financial | 9 | 100 | 4: 2021: 20,311,343 → 20,311,341 | rounding |
| leaf sums financial | 10 | 100 | 6: 2023: 5,668,000 → 5,784,700; 7: 2024: 5,895,700 → 6,016,000; 8: 2025: 6,011,000 → 6,133,600; 9: 2026: 6,129,000 → 6,254,100 | D1 |
| leaf sums financial | 10 | 100 | 4: 2021: 5,075,762 → 5,075,763 | rounding |
| leaf sums financial | 12 | 100 | 6: 2023: 3,697,600 → 4,017,000; 7: 2024: 4,240,500 → 4,568,400; 8: 2025: 3,974,400 → 4,307,900; 9: 2026: 4,091,100 → 4,430,400 | D1 |
| leaf sums financial | 14 | 100 | 6: 2023: 12,962,600 → 12,967,600; 7: 2024: 13,210,700 → 13,215,900; 8: 2025: 8,820,500 → 8,825,800; 9: 2026: 8,996,600 → 9,002,000 | D1 |
| leaf sums financial | 14 | 100 | 4: 2021: 10,074,077 → 10,074,079 | rounding |
| leaf sums financial | 15 | 100 | 6: 2023: 3,354,300 → 3,502,000; 7: 2024: 2,848,200 → 3,000,400; 8: 2025: 2,913,900 → 3,069,100; 9: 2026: 2,979,800 → 3,137,900 | D1 |
| leaf sums financial | 16 | 100 | 6: 2023: 26,206,600 → 26,795,400; 7: 2024: 26,992,000 → 27,597,600; 8: 2025: 22,733,900 → 23,350,500; 9: 2026: 23,201,700 → 23,829,600 | D1 |
| leaf sums financial | 16 | 100 | 4: 2021: 20,224,493 → 20,224,494 | rounding |
| leaf sums financial | 17 | 100 | 6: 2023: -2,310,200 → -2,885,200; 7: 2024: -3,544,900 → -4,136,500; 8: 2025: -3,105,700 → -3,708,100; 9: 2026: -3,151,900 → -3,765,400 | D1 |
| leaf sums financial | 17 | 100 | 4: 2021: 86,850 → 86,849 | rounding |
| leaf sums financial | 29 | 100 | 6: 2023: 1,046,600 → 1,126,600; 7: 2024: 671,600 → 788,600; 8: 2025: 808,500 → 1,277,500; 9: 2026: 250,500 → 321,500 | D1 |
| leaf sums financial | 29 | 100 | 5: 2022: 687,000 → 324,600 | D9 |
| leaf sums financial | 34 | 100 | 6: 2023: 3,678,200 → 3,758,200; 7: 2024: 8,680,000 → 8,797,000; 8: 2025: 2,553,900 → 3,022,900; 9: 2026: 333,400 → 404,400 | D1 |
| leaf sums financial | 34 | 100 | 5: 2022: 6,060,100 → 5,697,700 | D9 |
| leaf sums financial | 34 | 100 | 4: 2021: 3,096,658 → 3,096,656 | rounding |
| leaf sums financial | 35 | 100 | 6: 2023: -3,276,400 → -3,356,400; 7: 2024: -6,891,800 → -7,008,800; 8: 2025: -1,053,900 → -1,522,900; 9: 2026: -333,400 → -404,400 | D1 |
| leaf sums financial | 35 | 100 | 5: 2022: -4,001,200 → -3,638,800 | D9 |
| leaf sums financial | 35 | 100 | 4: 2021: -2,414,105 → -2,414,103 | rounding |
| leaf sums financial | 36 | 101 | 6: 2023: -5,586,600 → -6,241,600; 7: 2024: -10,436,700 → -11,145,300; 8: 2025: -4,159,600 → -5,231,000; 9: 2026: -3,485,300 → -4,169,800 | D1 |
| leaf sums financial | 36 | 101 | 5: 2022: -6,176,600 → -5,814,200 | D9 |
| leaf sums result | 2 | 98 | 4: 2021: 8,811,117 → 8,811,115 | rounding |
| leaf sums result | 6 | 98 | 4: 2021: 163,935 → 163,614 | D9 |
| leaf sums result | 7 | 98 | 4: 2021: 1,157,103 → 1,157,104 | rounding |
| leaf sums result | 10 | 98 | 4: 2021: 21,096,101 → 21,095,780 | D9 |
| leaf sums result | 11 | 98 | 4: 2021: 5,931,889 → 5,931,890 | rounding |
| leaf sums result | 12 | 98 | 4: 2021: 127,357 → 127,356 | rounding |
| leaf sums result | 13 | 98 | 4: 2021: 2,799,070 → 2,799,071 | rounding |
| leaf sums result | 15 | 98 | 4: 2021: 9,901,276 → 9,901,277 | rounding |
| leaf sums result | 18 | 98 | 4: 2021: -1,240,653 → -1,240,972 | D9 |
| leaf sums result | 19 | 98 | 4: 2021: 1,604 → 1,414 | D9 |
| leaf sums result | 21 | 98 | 4: 2021: -118,406 → -118,596 | D9 |
| leaf sums result | 22 | 98 | 4: 2021: -1,359,060 → -1,359,568 | D9 |
| overview financial | 1 investing balance | 73 | 2023: -1,236,600 → -1,316,600 | D1 |
| overview financial | 1 investing balance | 73 | 2022: -1,748,700 → -1,494,600 | D9 |
| overview financial | 1 investing balance | 73 | 2021: -1,815,791 → -1,815,790 | rounding |
| overview financial | 1 investing out | 73 | 2023: 1,638,400 → 1,718,400 | D1 |
| overview financial | 1 investing out | 73 | 2022: 2,838,700 → 2,584,600 | D9 |
| overview financial | 1 investing out | 73 | 2021: 1,916,631 → 1,916,630 | rounding |
| overview financial | 1 operating balance | 73 | 2023: -3,899,900 → -4,474,900 | D1 |
| overview financial | 1 operating balance | 73 | 2021: -3,295,186 → -3,295,187 | rounding |
| overview financial | 1 operating in | 73 | 2023: 1,464,200 → 1,478,000 | D1 |
| overview financial | 1 operating out | 73 | 2023: 5,364,100 → 5,952,900 | D1 |
| overview financial | 1 operating out | 73 | 2021: 4,557,316 → 4,557,317 | rounding |
| overview financial | 11 investing balance | 73 | 2022: -1,476,700 → -1,398,100 | D9 |
| overview financial | 11 investing balance | 73 | 2021: -1,353,687 → -1,353,686 | rounding |
| overview financial | 11 investing out | 73 | 2022: 2,566,700 → 2,488,100 | D9 |
| overview financial | 11 investing out | 73 | 2021: 1,353,687 → 1,353,686 | rounding |
| overview financial | 11 operating balance | 73 | 2021: -2,394,506 → -2,394,507 | rounding |
| overview financial | 11 operating in | 73 | 2021: 995,293 → 995,292 | rounding |
| overview financial | 12 investing balance | 73 | 2023: -235,500 → -315,500 | D1 |
| overview financial | 12 investing balance | 73 | 2022: -272,000 → -96,500 | D9 |
| overview financial | 12 investing out | 73 | 2023: 235,500 → 315,500 | D1 |
| overview financial | 12 investing out | 73 | 2022: 272,000 → 96,500 | D9 |
| overview financial | 12 operating balance | 73 | 2023: -1,196,900 → -1,771,900 | D1 |
| overview financial | 12 operating in | 73 | 2023: 234,400 → 248,200 | D1 |
| overview financial | 12 operating out | 73 | 2023: 1,431,300 → 2,020,100 | D1 |
| overview financial | 12 operating out | 73 | 2021: 1,167,518 → 1,167,519 | rounding |
| overview financial | 2 investing balance | 73 | 2022: 900 → 98,900 | D9 |
| overview financial | 2 investing out | 73 | 2022: 118,000 → 20,000 | D9 |
| overview financial | 2 operating in | 73 | 2021: 244,846 → 244,847 | rounding |
| overview financial | 21-24 investing balance | 73 | 2022: 4,900 → 102,900 | D9 |
| overview financial | 21-24 investing out | 73 | 2022: 114,000 → 16,000 | D9 |
| overview financial | 21-24 operating in | 73 | 2021: 244,846 → 244,847 | rounding |
| overview financial | 3 investing balance | 73 | 2022: -5,000 → 0 | D9 |
| overview financial | 3 investing out | 73 | 2022: 5,000 → 0 | D9 |
| overview financial | 31-35 investing balance | 73 | 2022: -5,000 → 0 | D9 |
| overview financial | 31-35 investing out | 73 | 2022: 5,000 → 0 | D9 |
| overview financial | 31-35 operating out | 73 | 2021: 428,178 → 428,177 | rounding |
| overview financial | 36 operating balance | 73 | 2021: -1,900,468 → -1,900,469 | rounding |
| overview financial | 4 investing balance | 73 | 2022: -7,300 → -7,000 | D9 |
| overview financial | 4 investing out | 73 | 2022: 7,300 → 7,000 | D9 |
| overview financial | 4 operating out | 73 | 2021: 618,879 → 618,880 | rounding |
| overview financial | 42 investing balance | 73 | 2022: -7,300 → -7,000 | D9 |
| overview financial | 42 investing out | 73 | 2022: 7,300 → 7,000 | D9 |
| overview financial | 42 operating out | 73 | 2021: 247,619 → 247,620 | rounding |
| overview financial | 5 investing balance | 73 | 2022: -2,241,100 → -2,236,100 | D9 |
| overview financial | 5 investing balance | 73 | 2021: -597,888 → -597,887 | rounding |
| overview financial | 5 investing out | 73 | 2022: 3,091,100 → 3,086,100 | D9 |
| overview financial | 5 investing out | 73 | 2021: 1,153,060 → 1,153,059 | rounding |
| overview financial | 5 operating balance | 73 | 2021: -2,358,780 → -2,358,779 | rounding |
| overview financial | 5 operating in | 73 | 2021: 1,048,994 → 1,048,992 | rounding |
| overview financial | 5 operating out | 73 | 2021: 3,407,775 → 3,407,774 | rounding |
| overview financial | 52 operating in | 73 | 2021: 29,438 → 29,437 | rounding |
| overview financial | 53 operating in | 73 | 2021: 442,295 → 442,294 | rounding |
| overview financial | 53 operating out | 73 | 2021: 176,380 → 176,379 | rounding |
| overview financial | 55 operating balance | 73 | 2021: -46,520 → -46,519 | rounding |
| overview financial | 55 operating in | 73 | 2021: 207,996 → 207,995 | rounding |
| overview financial | 55 operating out | 73 | 2021: 254,516 → 254,515 | rounding |
| overview financial | 57 investing balance | 74 | 2022: -119,000 → -114,000 | D9 |
| overview financial | 57 investing out | 74 | 2022: 119,000 → 114,000 | D9 |
| overview financial | 57 operating in | 74 | 2021: 106,346 → 106,345 | rounding |
| overview result | 1 expenses | 71 | 2021: 6,066,065 → 6,066,066 | rounding |
| overview result | 1 income | 71 | 2021: 1,840,145 → 1,840,143 | rounding |
| overview result | 1 result | 71 | 2021: -4,225,920 → -4,225,923 | rounding |
| overview result | 11 income | 71 | 2021: 1,520,943 → 1,520,942 | rounding |
| overview result | 11 result | 71 | 2021: -2,687,356 → -2,687,358 | rounding |
| overview result | 12 income | 71 | 2021: 319,202 → 319,201 | rounding |
| overview result | 12 result | 71 | 2021: -1,538,564 → -1,538,565 | rounding |
| overview result | 3 income | 71 | 2021: 3,134,348 → 3,134,347 | rounding |
| overview result | 31-35 income | 71 | 2021: 162,737 → 162,736 | rounding |
| overview result | 31-35 result | 71 | 2021: -548,162 → -548,163 | rounding |
| overview result | 36 expenses | 71 | 2021: 4,895,977 → 4,895,976 | rounding |
| overview result | 36 result | 71 | 2021: -1,924,366 → -1,924,365 | rounding |
| overview result | 4 expenses | 71 | 2021: 664,246 → 664,247 | rounding |
| overview result | 4 result | 71 | 2021: -558,740 → -558,741 | rounding |
| overview result | 42 expenses | 71 | 2021: 314,786 → 314,787 | rounding |
| overview result | 42 result | 71 | 2021: -296,507 → -296,508 | rounding |
| overview result | 5 expenses | 71 | 2021: 5,521,566 → 5,521,564 | rounding |
| overview result | 5 income | 71 | 2021: 3,637,843 → 3,637,335 | D9 |
| overview result | 5 personnel | 71 | 2021: 2,059,264 → 2,059,265 | rounding |
| overview result | 5 result | 71 | 2021: -1,883,723 → -1,884,229 | D9 |
| overview result | 51 personnel | 71 | 2021: 771,082 → 771,083 | rounding |
| overview result | 52 income | 71 | 2021: 382,551 → 382,361 | D9 |
| overview result | 52 result | 71 | 2021: 368,426 → 368,237 | D9 |
| overview result | 54 income | 71 | 2021: 457,220 → 457,219 | rounding |
| overview result | 55 expenses | 71 | 2021: 813,759 → 813,758 | rounding |
| overview result | 55 income | 71 | 2021: 213,451 → 213,133 | D9 |
| overview result | 55 result | 71 | 2021: -600,308 → -600,625 | D9 |
| overview result | 57 income | 72 | 2021: 1,763,097 → 1,763,098 | rounding |
| overview result | 57 result | 72 | 2021: -108,894 → -108,893 | rounding |
| statute | commitments | 3 | commitment: 6,355,000 → 6,755,000 | D1 |
| statute | investing_financing_out | 3 | 2023: 4,792,000 → 4,872,000 | D1 |
| statute | operating_in | 3 | 2023: 23,896,400 → 23,910,200 | D1 |
| statute | operating_out | 3 | 2023: 26,206,600 → 26,795,400 | D1 |

Not compared:

- financial plan: not released for the whole budget; compared as leaf sums (324)
- leaf sums financial: row 35a is printed for the whole budget only (6)
- leaf sums financial: row 35b is printed for the whole budget only (6)
- leaf sums financial: row 35c is printed for the whole budget only (6)
- leaf sums financial: row 35d is printed for the whole budget only (6)
- leaf sums financial: row 35e is printed for the whole budget only (6)
- leaf sums financial: row 35f is printed for the whole budget only (6)
- leaf sums financial: row 44 is printed for the whole budget only (6)
- leaf sums financial: row 45 is printed for the whole budget only (6)
- leaf sums financial: row 46 is printed for the whole budget only (6)
- leaf sums financial: row 47 is printed for the whole budget only (6)
- leaf sums financial: row 48 is printed for the whole budget only (6)

### 2024

| Check | Compared | Equal | Different | Not compared |
|---|---:|---:|---:|---:|
| accounts financial | 182 | 182 | 0 | 0 |
| accounts result | 912 | 912 | 0 | 0 |
| financial plan | 0 | 0 | 0 | 324 |
| leaf sums financial | 258 | 221 | 37 | 66 |
| leaf sums result | 144 | 116 | 28 | 0 |
| overview financial | 396 | 330 | 66 | 0 |
| overview result | 264 | 221 | 43 | 0 |
| result plan | 132 | 116 | 16 | 0 |
| statute | 9 | 3 | 6 | 0 |
| unit tables | 26,090 | 26,058 | 32 | 0 |

| Check | Row | PDF page | Column: printed → released | Cause |
|---|---|---:|---|---|
| leaf sums financial | 2 | 87 | 4: 2022: 10,368,210 → 10,092,212 | D9 |
| leaf sums financial | 3 | 87 | 4: 2022: 2,834 → 0 | D9 |
| leaf sums financial | 4 | 87 | 4: 2022: 522,701 → 522,702 | rounding |
| leaf sums financial | 5 | 87 | 6: 2024: 2,079,100 → 2,029,100; 7: 2025: 2,053,800 → 2,003,800; 8: 2026: 2,184,300 → 2,134,300; 9: 2027: 2,214,400 → 2,164,400 | D3 |
| leaf sums financial | 5 | 87 | 4: 2022: 1,336,833 → 1,276,488 | D9 |
| leaf sums financial | 6 | 87 | 4: 2022: 201,287 → 164,351 | D9 |
| leaf sums financial | 7 | 87 | 4: 2022: 372,426 → 372,427 | rounding |
| leaf sums financial | 9 | 87 | 6: 2024: 26,553,700 → 26,503,700; 7: 2025: 26,369,400 → 26,319,400; 8: 2026: 22,488,200 → 22,438,200; 9: 2027: 22,987,400 → 22,937,400 | D3 |
| leaf sums financial | 9 | 87 | 4: 2022: 24,265,945 → 23,889,829 | D9 |
| leaf sums financial | 10 | 87 | 4: 2022: 5,005,354 → 4,959,790 | D9 |
| leaf sums financial | 11 | 87 | 4: 2022: 175,901 → 175,900 | rounding |
| leaf sums financial | 12 | 87 | 6: 2024: 5,672,300 → 5,622,300; 7: 2025: 5,583,300 → 5,533,300; 8: 2026: 5,804,500 → 5,754,500; 9: 2027: 5,883,200 → 5,833,200 | D3 |
| leaf sums financial | 12 | 87 | 4: 2022: 3,377,360 → 3,335,937 | D9 |
| leaf sums financial | 13 | 87 | 4: 2022: 161,217 → 1,326 | D9 |
| leaf sums financial | 14 | 87 | 4: 2022: 11,103,856 → 11,103,855 | rounding |
| leaf sums financial | 15 | 87 | 4: 2022: 2,198,272 → 2,198,274 | rounding |
| leaf sums financial | 16 | 87 | 6: 2024: 28,591,600 → 28,541,600; 7: 2025: 28,645,700 → 28,595,700; 8: 2026: 24,742,500 → 24,692,500; 9: 2027: 25,246,200 → 25,196,200 | D3 |
| leaf sums financial | 16 | 87 | 4: 2022: 22,021,958 → 21,775,081 | D9 |
| leaf sums financial | 17 | 87 | 4: 2022: 2,243,987 → 2,114,745 | D9 |
| leaf sums financial | 19 | 87 | 4: 2022: 105,872 → 99,250 | D9 |
| leaf sums financial | 26 | 87 | 4: 2022: 853,958 → 847,336 | D9 |
| leaf sums financial | 29 | 87 | 4: 2022: 186,646 → 74,858 | D9 |
| leaf sums financial | 34 | 87 | 4: 2022: 4,428,513 → 4,316,725 | D9 |
| leaf sums financial | 35 | 87 | 4: 2022: -3,574,555 → -3,469,389 | D9 |
| leaf sums financial | 36 | 88 | 4: 2022: -1,330,569 → -1,354,644 | D9 |
| leaf sums result | 2 | 85 | 4: 2022: 10,893,018 → 10,893,019 | rounding |
| leaf sums result | 5 | 85 | 4: 2022: 1,336,544 → 1,335,879 | D9 |
| leaf sums result | 5 | 85 | 6: 2024: 2,079,100 → 2,029,100; 7: 2025: 2,053,800 → 2,003,800; 8: 2026: 2,184,300 → 2,134,300; 9: 2027: 2,214,400 → 2,164,400 | known correction: amend 2024 Gesamthaushalt, result p. 85 row 5 |
| leaf sums result | 7 | 85 | 4: 2022: 1,325,459 → 1,325,460 | rounding |
| leaf sums result | 10 | 85 | 4: 2022: 25,849,050 → 25,848,382 | D9 |
| leaf sums result | 10 | 85 | 6: 2024: 27,211,900 → 27,161,900; 7: 2025: 26,968,200 → 26,918,200; 8: 2026: 23,063,000 → 23,013,000; 9: 2027: 23,565,200 → 23,515,200 | known correction: amend 2024 Gesamthaushalt, result p. 85 row 10 |
| leaf sums result | 11 | 85 | 4: 2022: 5,964,269 → 5,964,267 | rounding |
| leaf sums result | 12 | 85 | 4: 2022: 181,473 → 181,474 | rounding |
| leaf sums result | 13 | 85 | 6: 2024: 5,672,300 → 5,622,300; 7: 2025: 5,583,300 → 5,533,300; 8: 2026: 5,804,500 → 5,754,500; 9: 2027: 5,883,200 → 5,833,200 | known correction: amend 2024 Gesamthaushalt, result p. 85 row 13 |
| leaf sums result | 15 | 85 | 4: 2022: 11,108,459 → 11,108,457 | rounding |
| leaf sums result | 16 | 85 | 4: 2022: 2,225,091 → 2,225,093 | rounding |
| leaf sums result | 17 | 85 | 6: 2024: 30,201,800 → 30,151,800; 7: 2025: 29,970,300 → 29,920,300; 8: 2026: 26,003,800 → 25,953,800; 9: 2027: 26,437,700 → 26,387,700 | known correction: amend 2024 Gesamthaushalt, result p. 85 row 17 |
| leaf sums result | 17 | 85 | 4: 2022: 24,710,495 → 24,710,496 | rounding |
| leaf sums result | 18 | 85 | 4: 2022: 1,138,555 → 1,137,886 | D9 |
| leaf sums result | 22 | 85 | 4: 2022: 986,578 → 985,909 | D9 |
| leaf sums result | internal_out | 85 | 4: 2022: 1,315,262 → 1,315,263 | rounding |
| overview financial | 1 investing balance | 62 | 2022: -3,873,730 → -3,769,844 | D9 |
| overview financial | 1 investing out | 62 | 2022: 3,875,607 → 3,771,721 | D9 |
| overview financial | 1 operating balance | 62 | 2024: -4,153,000 → -4,163,000 | D3 |
| overview financial | 1 operating balance | 62 | 2022: -2,856,011 → -2,920,003 | D9 |
| overview financial | 1 operating in | 62 | 2024: 2,298,800 → 2,248,800 | D3 |
| overview financial | 1 operating in | 62 | 2022: 1,649,639 → 1,581,163 | D9 |
| overview financial | 1 operating out | 62 | 2024: 6,451,800 → 6,411,800 | D3 |
| overview financial | 1 operating out | 62 | 2022: 4,505,650 → 4,501,165 | D9 |
| overview financial | 11 investing balance | 62 | 2022: -3,765,495 → -3,751,731 | D9 |
| overview financial | 11 investing out | 62 | 2022: 3,765,645 → 3,751,881 | D9 |
| overview financial | 11 operating balance | 62 | 2024: -2,795,500 → -2,825,500 | D3 |
| overview financial | 11 operating balance | 62 | 2022: -1,883,545 → -1,947,537 | D9 |
| overview financial | 11 operating in | 62 | 2024: 2,065,400 → 2,015,400 | D3 |
| overview financial | 11 operating in | 62 | 2022: 1,364,680 → 1,296,205 | D9 |
| overview financial | 11 operating out | 62 | 2024: 4,860,900 → 4,840,900 | D3 |
| overview financial | 11 operating out | 62 | 2022: 3,248,225 → 3,243,741 | D9 |
| overview financial | 12 investing balance | 62 | 2022: -108,236 → -18,113 | D9 |
| overview financial | 12 investing out | 62 | 2022: 109,962 → 19,840 | D9 |
| overview financial | 12 operating balance | 62 | 2024: -1,357,500 → -1,337,500 | D3 |
| overview financial | 12 operating in | 62 | 2022: 284,959 → 284,958 | rounding |
| overview financial | 12 operating out | 62 | 2024: 1,590,900 → 1,570,900 | D3 |
| overview financial | 12 operating out | 62 | 2022: 1,257,425 → 1,257,424 | rounding |
| overview financial | 2 investing balance | 62 | 2022: -4,592 → 0 | D9 |
| overview financial | 2 investing out | 62 | 2022: 4,592 → 0 | D9 |
| overview financial | 2 operating balance | 62 | 2024: -2,437,100 → -2,427,100 | known correction: amend 2024 Budgetgruppe 3303, financial p. 186 row 17 |
| overview financial | 2 operating balance | 62 | 2022: -2,345,185 → -2,345,186 | rounding |
| overview financial | 2 operating in | 62 | 2022: 213,098 → 213,099 | rounding |
| overview financial | 2 operating out | 62 | 2024: 2,718,800 → 2,708,800 | known correction: amend 2024 Budgetgruppe 3303, financial p. 186 row 16 |
| overview financial | 21-24 investing balance | 62 | 2022: -4,592 → 0 | D9 |
| overview financial | 21-24 investing out | 62 | 2022: 4,592 → 0 | D9 |
| overview financial | 21-24 operating balance | 62 | 2024: -2,406,100 → -2,396,100 | known correction: amend 2024 Budgetgruppe 3303, financial p. 186 row 17 |
| overview financial | 21-24 operating balance | 62 | 2022: -2,315,849 → -2,315,850 | rounding |
| overview financial | 21-24 operating in | 62 | 2022: 213,098 → 213,099 | rounding |
| overview financial | 21-24 operating out | 62 | 2024: 2,687,800 → 2,677,800 | known correction: amend 2024 Budgetgruppe 3303, financial p. 186 row 16 |
| overview financial | 3 investing balance | 62 | 2022: -17,823 → -14,910 | D9 |
| overview financial | 3 investing out | 62 | 2022: 17,823 → 14,910 | D9 |
| overview financial | 3 operating balance | 62 | 2022: -2,276,213 → -2,260,955 | D9 |
| overview financial | 3 operating in | 62 | 2022: 3,501,673 → 3,471,367 | D9 |
| overview financial | 3 operating out | 62 | 2022: 5,777,886 → 5,732,321 | D9 |
| overview financial | 31-35 investing balance | 62 | 2022: -17,823 → -14,910 | D9 |
| overview financial | 31-35 investing out | 62 | 2022: 17,823 → 14,910 | D9 |
| overview financial | 31-35 operating balance | 62 | 2022: -539,274 → -524,016 | D9 |
| overview financial | 31-35 operating in | 62 | 2022: 167,053 → 136,747 | D9 |
| overview financial | 31-35 operating out | 62 | 2022: 706,328 → 660,763 | D9 |
| overview financial | 36 operating out | 62 | 2022: 5,071,559 → 5,071,558 | rounding |
| overview financial | 5 investing balance | 62 | 2022: 321,590 → 315,365 | D9 |
| overview financial | 5 investing in | 62 | 2022: 852,081 → 845,459 | D9 |
| overview financial | 5 investing out | 62 | 2022: 530,491 → 530,094 | D9 |
| overview financial | 5 operating balance | 62 | 2022: -2,459,228 → -2,459,229 | rounding |
| overview financial | 5 operating in | 62 | 2022: 1,023,475 → 986,536 | D9 |
| overview financial | 5 operating out | 62 | 2022: 3,482,703 → 3,445,766 | D9 |
| overview financial | 51 operating balance | 62 | 2022: -751,220 → -751,221 | rounding |
| overview financial | 52 operating balance | 62 | 2022: 20,193 → 20,192 | rounding |
| overview financial | 53 operating in | 62 | 2022: 342,557 → 305,619 | D9 |
| overview financial | 53 operating out | 62 | 2022: 272,090 → 235,152 | D9 |
| overview financial | 54 investing balance | 62 | 2022: 420,615 → 413,993 | D9 |
| overview financial | 54 investing in | 62 | 2022: 748,558 → 741,936 | D9 |
| overview financial | 55 operating out | 62 | 2022: 255,274 → 255,275 | rounding |
| overview financial | 57 investing balance | 63 | 2022: -396 → 0 | D9 |
| overview financial | 57 investing out | 63 | 2022: 396 → 0 | D9 |
| overview financial | 6 operating balance | 63 | 2022: 12,956,464 → 12,875,959 | D9 |
| overview financial | 6 operating in | 63 | 2022: 17,785,893 → 17,545,497 | D9 |
| overview financial | 6 operating out | 63 | 2022: 4,829,429 → 4,669,538 | D9 |
| overview financial | 61 operating balance | 63 | 2022: 12,956,464 → 12,875,959 | D9 |
| overview financial | 61 operating in | 63 | 2022: 17,785,893 → 17,545,497 | D9 |
| overview financial | 61 operating out | 63 | 2022: 4,829,429 → 4,669,538 | D9 |
| overview result | 1 expenses | 60 | 2024: 8,092,400 → 8,052,400 | D3 |
| overview result | 1 expenses | 60 | 2022: 6,601,788 → 6,601,787 | rounding |
| overview result | 1 income | 60 | 2024: 3,167,800 → 3,117,800 | D3 |
| overview result | 1 income | 60 | 2022: 2,344,258 → 2,343,592 | D9 |
| overview result | 1 personnel | 60 | 2022: 2,954,919 → 2,954,918 | rounding |
| overview result | 1 result | 60 | 2024: -4,924,600 → -4,934,600 | D3 |
| overview result | 1 result | 60 | 2022: -4,257,530 → -4,258,195 | D9 |
| overview result | 11 expenses | 60 | 2024: 6,055,600 → 6,035,600 | D3 |
| overview result | 11 income | 60 | 2024: 2,850,800 → 2,800,800 | D3 |
| overview result | 11 income | 60 | 2022: 1,760,935 → 1,760,269 | D9 |
| overview result | 11 result | 60 | 2024: -3,204,800 → -3,234,800 | D3 |
| overview result | 11 result | 60 | 2022: -3,285,758 → -3,286,424 | D9 |
| overview result | 12 expenses | 60 | 2024: 2,036,800 → 2,016,800 | D3 |
| overview result | 12 expenses | 60 | 2022: 1,555,095 → 1,555,094 | rounding |
| overview result | 12 personnel | 60 | 2022: 781,850 → 781,849 | rounding |
| overview result | 12 result | 60 | 2024: -1,719,800 → -1,699,800 | D3 |
| overview result | 12 result | 60 | 2022: -971,772 → -971,771 | rounding |
| overview result | 2 expenses | 60 | 2024: 2,818,100 → 2,808,100 | D3 |
| overview result | 2 expenses | 60 | 2022: 2,670,574 → 2,670,576 | rounding |
| overview result | 2 result | 60 | 2024: -2,523,400 → -2,513,400 | D3 |
| overview result | 2 result | 60 | 2022: -2,357,420 → -2,357,422 | rounding |
| overview result | 21-24 expenses | 60 | 2024: 2,787,100 → 2,777,100 | D3 |
| overview result | 21-24 expenses | 60 | 2022: 2,636,859 → 2,636,861 | rounding |
| overview result | 21-24 result | 60 | 2024: -2,492,400 → -2,482,400 | D3 |
| overview result | 21-24 result | 60 | 2022: -2,324,047 → -2,324,048 | rounding |
| overview result | 3 result | 60 | 2022: -2,624,505 → -2,624,504 | rounding |
| overview result | 36 result | 60 | 2022: -2,041,498 → -2,041,497 | rounding |
| overview result | 5 expenses | 60 | 2022: 5,278,597 → 5,278,598 | rounding |
| overview result | 5 income | 60 | 2022: 2,987,861 → 2,987,857 | rounding |
| overview result | 5 personnel | 60 | 2022: 2,157,213 → 2,157,212 | rounding |
| overview result | 5 result | 60 | 2022: -2,290,736 → -2,290,741 | rounding |
| overview result | 52 expenses | 60 | 2022: 10,867 → 10,866 | rounding |
| overview result | 52 income | 60 | 2022: 129,170 → 129,169 | rounding |
| overview result | 53 result | 60 | 2022: -32,799 → -32,800 | rounding |
| overview result | 55 expenses | 60 | 2022: 646,535 → 646,536 | rounding |
| overview result | 55 result | 60 | 2022: -424,066 → -424,067 | rounding |
| overview result | 57 expenses | 61 | 2022: 1,945,116 → 1,945,117 | rounding |
| overview result | 57 income | 61 | 2022: 1,577,349 → 1,577,347 | rounding |
| overview result | 57 result | 61 | 2022: -367,767 → -367,770 | rounding |
| overview result | 6 income | 61 | 2022: 17,945,072 → 17,945,073 | rounding |
| overview result | 6 result | 61 | 2022: 13,072,711 → 13,072,712 | rounding |
| overview result | 61 income | 61 | 2022: 17,945,072 → 17,945,073 | rounding |
| overview result | 61 result | 61 | 2022: 13,072,711 → 13,072,712 | rounding |
| result plan | 5 | 85 | 6: 2024: 2,079,100 → 2,029,100; 7: 2025: 2,053,800 → 2,003,800; 8: 2026: 2,184,300 → 2,134,300; 9: 2027: 2,214,400 → 2,164,400 | known correction: amend 2024 Gesamthaushalt, result p. 85 row 5 |
| result plan | 10 | 85 | 6: 2024: 27,211,900 → 27,161,900; 7: 2025: 26,968,200 → 26,918,200; 8: 2026: 23,063,000 → 23,013,000; 9: 2027: 23,565,200 → 23,515,200 | known correction: amend 2024 Gesamthaushalt, result p. 85 row 10 |
| result plan | 13 | 85 | 6: 2024: 5,672,300 → 5,622,300; 7: 2025: 5,583,300 → 5,533,300; 8: 2026: 5,804,500 → 5,754,500; 9: 2027: 5,883,200 → 5,833,200 | known correction: amend 2024 Gesamthaushalt, result p. 85 row 13 |
| result plan | 17 | 85 | 6: 2024: 30,201,800 → 30,151,800; 7: 2025: 29,970,300 → 29,920,300; 8: 2026: 26,003,800 → 25,953,800; 9: 2027: 26,437,700 → 26,387,700 | known correction: amend 2024 Gesamthaushalt, result p. 85 row 17 |
| statute | expenses | 3 | 2024: 30,669,000 → 30,619,000 | known correction: amend 2024 Gesamthaushalt, result p. 85 row 17 |
| statute | income | 3 | 2024: 27,286,100 → 27,236,100 | known correction: amend 2024 Gesamthaushalt, result p. 85 row 10 |
| statute | investing_financing_in | 3 | 2024: 3,558,400 → 3,588,400 | D3 |
| statute | loans | 3 | 2024: 3,558,400 → 3,588,400 | D3 |
| statute | operating_in | 3 | 2024: 26,553,700 → 26,503,700 | D3 |
| statute | operating_out | 3 | 2024: 28,591,600 → 28,541,600 | D3 |
| unit tables | budgetgruppe-3303 financial row 12 | 186 | 6: 2024: 444,400 → 434,400; 8: 2025: 419,800 → 409,800; 9: 2026: 542,700 → 532,700; 10: 2027: 553,400 → 543,400 | known correction: amend 2024 Budgetgruppe 3303, financial p. 186 row 12 |
| unit tables | budgetgruppe-3303 financial row 16 | 186 | 6: 2024: 922,400 → 912,400; 8: 2025: 909,100 → 899,100; 9: 2026: 1,044,000 → 1,034,000; 10: 2027: 1,067,000 → 1,057,000 | known correction: amend 2024 Budgetgruppe 3303, financial p. 186 row 16 |
| unit tables | budgetgruppe-3303 financial row 17 | 186 | 6: 2024: -808,800 → -798,800; 8: 2025: -794,300 → -784,300; 9: 2026: -927,500 → -917,500; 10: 2027: -948,400 → -938,400 | known correction: amend 2024 Budgetgruppe 3303, financial p. 186 row 17 |
| unit tables | budgetgruppe-3303 financial row 36 | 187 | 6: 2024: -985,000 → -975,000; 8: 2025: -808,800 → -798,800; 9: 2026: -942,000 → -932,000; 10: 2027: -962,900 → -952,900 | known correction: amend 2024 Budgetgruppe 3303, financial p. 187 row 36 |
| unit tables | sachbereichs-sonderbudget-3 financial row 12 | 151 | 6: 2024: 1,762,200 → 1,752,200; 8: 2025: 1,944,500 → 1,934,500; 9: 2026: 2,088,400 → 2,078,400; 10: 2027: 2,120,500 → 2,110,500 | known correction: amend 2024 Sachbereichs- / Sonderbudget 3, financial p. 151 row 12 |
| unit tables | sachbereichs-sonderbudget-3 financial row 16 | 151 | 6: 2024: 12,043,600 → 12,033,600; 8: 2025: 12,533,700 → 12,523,700; 9: 2026: 8,272,000 → 8,262,000; 10: 2027: 8,524,500 → 8,514,500 | known correction: amend 2024 Sachbereichs- / Sonderbudget 3, financial p. 151 row 16 |
| unit tables | sachbereichs-sonderbudget-3 financial row 17 | 151 | 6: 2024: -6,699,600 → -6,689,600; 8: 2025: -7,001,400 → -6,991,400; 9: 2026: -7,290,300 → -7,280,300; 10: 2027: -7,508,300 → -7,498,300 | known correction: amend 2024 Sachbereichs- / Sonderbudget 3, financial p. 151 row 17 |
| unit tables | sachbereichs-sonderbudget-3 financial row 36 | 152 | 6: 2024: -7,121,000 → -7,111,000; 8: 2025: -7,038,400 → -7,028,400; 9: 2026: -7,332,300 → -7,322,300; 10: 2027: -7,550,300 → -7,540,300 | known correction: amend 2024 Sachbereichs- / Sonderbudget 3, financial p. 152 row 36 |

Not compared:

- financial plan: not released for the whole budget; compared as leaf sums (324)
- leaf sums financial: row 35a is printed for the whole budget only (6)
- leaf sums financial: row 35b is printed for the whole budget only (6)
- leaf sums financial: row 35c is printed for the whole budget only (6)
- leaf sums financial: row 35d is printed for the whole budget only (6)
- leaf sums financial: row 35e is printed for the whole budget only (6)
- leaf sums financial: row 35f is printed for the whole budget only (6)
- leaf sums financial: row 44 is printed for the whole budget only (6)
- leaf sums financial: row 45 is printed for the whole budget only (6)
- leaf sums financial: row 46 is printed for the whole budget only (6)
- leaf sums financial: row 47 is printed for the whole budget only (6)
- leaf sums financial: row 48 is printed for the whole budget only (6)

### 2025

| Check | Compared | Equal | Different | Not compared |
|---|---:|---:|---:|---:|
| accounts financial | 141 | 141 | 0 | 0 |
| accounts result | 1,046 | 1,046 | 0 | 0 |
| financial plan | 0 | 0 | 0 | 324 |
| leaf sums financial | 258 | 238 | 20 | 66 |
| leaf sums result | 144 | 131 | 13 | 0 |
| overview financial | 396 | 363 | 33 | 0 |
| overview result | 264 | 224 | 40 | 0 |
| result plan | 144 | 144 | 0 | 0 |
| statute | 11 | 10 | 1 | 0 |
| unit tables | 27,695 | 27,695 | 0 | 0 |

| Check | Row | PDF page | Column: printed → released | Cause |
|---|---|---:|---|---|
| leaf sums financial | 4 | 96 | 4: 2023: 615,487 → 615,490 | rounding |
| leaf sums financial | 5 | 96 | 4: 2023: 1,172,786 → 1,172,787 | rounding |
| leaf sums financial | 7 | 96 | 4: 2023: 908,291 → 908,292 | rounding |
| leaf sums financial | 9 | 96 | 4: 2023: 25,891,609 → 25,891,607 | rounding |
| leaf sums financial | 10 | 96 | 4: 2023: 5,136,135 → 5,136,136 | rounding |
| leaf sums financial | 11 | 96 | 4: 2023: 162,521 → 162,522 | rounding |
| leaf sums financial | 12 | 96 | 4: 2023: 3,627,588 → 3,627,585 | rounding |
| leaf sums financial | 14 | 96 | 4: 2023: 12,848,790 → 12,848,788 | rounding |
| leaf sums financial | 15 | 96 | 4: 2023: 1,952,348 → 1,952,349 | rounding |
| leaf sums financial | 17 | 96 | 4: 2023: 1,910,463 → 1,910,462 | rounding |
| leaf sums financial | 18 | 96 | 4: 2023: 1,436,882 → 1,288,401 | D9 |
| leaf sums financial | 26 | 96 | 4: 2023: 1,509,881 → 1,361,400 | D9 |
| leaf sums financial | 27 | 96 | 4: 2023: 161,011 → 69,988 | D9 |
| leaf sums financial | 29 | 96 | 4: 2023: 506,093 → 476,700 | D9 |
| leaf sums financial | 31 | 96 | 4: 2023: 1,514,827 → 1,499,107 | D9 |
| leaf sums financial | 34 | 96 | 4: 2023: 2,181,931 → 2,045,794 | D9 |
| leaf sums financial | 35 | 96 | 4: 2023: -672,050 → -684,394 | D9 |
| leaf sums financial | 36 | 97 | 4: 2023: 1,238,413 → 1,226,068 | D9 |
| leaf sums financial | 40 | 97 | 4: 2023: 1,035,128 → 1,035,127 | D9 |
| leaf sums financial | 43 | 97 | 4: 2023: -2,535,128 → -2,535,127 | D9 |
| leaf sums result | 2 | 94 | 4: 2023: 11,502,605 → 11,501,327 | D9 |
| leaf sums result | 4 | 94 | 4: 2023: 643,418 → 643,419 | rounding |
| leaf sums result | 6 | 94 | 4: 2023: 547,551 → 547,552 | rounding |
| leaf sums result | 7 | 94 | 4: 2023: 1,280,500 → 1,273,242 | D9 |
| leaf sums result | 10 | 94 | 4: 2023: 26,276,236 → 26,267,702 | D9 |
| leaf sums result | 11 | 94 | 4: 2023: 5,501,435 → 5,501,436 | rounding |
| leaf sums result | 12 | 94 | 4: 2023: 188,116 → 188,117 | rounding |
| leaf sums result | 14 | 94 | 4: 2023: 1,625,647 → 1,625,648 | rounding |
| leaf sums result | 15 | 94 | 4: 2023: 12,525,455 → 12,525,454 | rounding |
| leaf sums result | 16 | 94 | 4: 2023: 1,918,131 → 1,910,601 | D9 |
| leaf sums result | 17 | 94 | 4: 2023: 25,701,045 → 25,693,512 | D9 |
| leaf sums result | 18 | 94 | 4: 2023: 575,191 → 574,186 | D9 |
| leaf sums result | 22 | 94 | 4: 2023: 347,895 → 346,889 | D9 |
| overview financial | 1 investing balance | 74 | 2023: -140,420 → -243,786 | D9 |
| overview financial | 1 investing in | 74 | 2023: 1,042,036 → 893,556 | D9 |
| overview financial | 1 investing out | 74 | 2023: 1,182,456 → 1,137,342 | D9 |
| overview financial | 1 operating in | 74 | 2023: 1,492,928 → 1,492,927 | rounding |
| overview financial | 11 investing balance | 74 | 2023: 50,754 → -52,612 | D9 |
| overview financial | 11 investing in | 74 | 2023: 1,042,036 → 893,556 | D9 |
| overview financial | 11 investing out | 74 | 2023: 991,282 → 946,168 | D9 |
| overview financial | 11 operating balance | 74 | 2023: -2,073,635 → -2,073,634 | rounding |
| overview financial | 12 operating balance | 74 | 2023: -1,011,459 → -1,011,460 | rounding |
| overview financial | 12 operating out | 74 | 2023: 1,301,048 → 1,301,049 | rounding |
| overview financial | 2 operating balance | 74 | 2023: -1,801,697 → -1,801,698 | rounding |
| overview financial | 2 operating out | 74 | 2023: 2,248,068 → 2,248,069 | rounding |
| overview financial | 21-24 operating balance | 74 | 2023: -1,767,006 → -1,767,007 | rounding |
| overview financial | 21-24 operating out | 74 | 2023: 2,213,377 → 2,213,378 | rounding |
| overview financial | 3 operating balance | 74 | 2023: -2,418,592 → -2,418,591 | rounding |
| overview financial | 3 operating out | 74 | 2023: 7,306,448 → 7,306,447 | rounding |
| overview financial | 31-35 operating in | 74 | 2023: 316,755 → 316,756 | rounding |
| overview financial | 31-35 operating out | 74 | 2023: 693,994 → 693,993 | rounding |
| overview financial | 4 operating out | 74 | 2023: 548,522 → 548,521 | rounding |
| overview financial | 42 operating balance | 74 | 2023: -216,562 → -216,561 | rounding |
| overview financial | 42 operating out | 74 | 2023: 216,722 → 216,721 | rounding |
| overview financial | 5 investing balance | 74 | 2023: -513,568 → -422,546 | D9 |
| overview financial | 5 investing out | 74 | 2023: 981,313 → 890,290 | D9 |
| overview financial | 5 operating balance | 74 | 2023: -1,993,003 → -1,993,004 | rounding |
| overview financial | 5 operating in | 74 | 2023: 2,106,755 → 2,106,754 | rounding |
| overview financial | 5 operating out | 74 | 2023: 4,099,759 → 4,099,758 | rounding |
| overview financial | 54 investing balance | 74 | 2023: 7,964 → 98,987 | D9 |
| overview financial | 54 investing out | 74 | 2023: 387,059 → 296,036 | D9 |
| overview financial | 55 operating out | 74 | 2023: 290,451 → 290,450 | rounding |
| overview financial | 57 operating balance | 75 | 2023: -1,675,635 → -1,675,636 | rounding |
| overview financial | 57 operating in | 75 | 2023: 296,564 → 296,563 | rounding |
| overview financial | 6 operating in | 75 | 2023: 16,760,629 → 16,760,628 | rounding |
| overview financial | 61 operating in | 75 | 2023: 16,760,629 → 16,760,628 | rounding |
| overview result | 1 income | 72 | 2023: 2,484,420 → 2,483,144 | D9 |
| overview result | 1 result | 72 | 2023: -3,747,872 → -3,749,148 | D9 |
| overview result | 11 income | 72 | 2023: 1,983,431 → 1,983,155 | D9 |
| overview result | 11 result | 72 | 2023: -2,552,073 → -2,552,348 | D9 |
| overview result | 12 income | 72 | 2023: 500,989 → 499,989 | D9 |
| overview result | 12 result | 72 | 2023: -1,195,800 → -1,196,800 | D9 |
| overview result | 2 income | 72 | 2023: 318,199 → 318,200 | rounding |
| overview result | 2 personnel | 72 | 2023: 328,631 → 328,632 | rounding |
| overview result | 21-24 income | 72 | 2023: 317,858 → 317,859 | rounding |
| overview result | 21-24 personnel | 72 | 2023: 328,631 → 328,632 | rounding |
| overview result | 21-24 result | 72 | 2023: -2,091,578 → -2,091,577 | rounding |
| overview result | 25-29 expenses | 72 | 2023: 35,259 → 35,260 | rounding |
| overview result | 3 income | 72 | 2023: 4,923,639 → 4,916,381 | D9 |
| overview result | 3 personnel | 72 | 2023: 316,915 → 316,914 | rounding |
| overview result | 3 result | 72 | 2023: -2,242,665 → -2,249,923 | D9 |
| overview result | 31-35 expenses | 72 | 2023: 815,041 → 815,040 | rounding |
| overview result | 31-35 result | 72 | 2023: -503,472 → -503,471 | rounding |
| overview result | 36 income | 72 | 2023: 4,612,070 → 4,604,812 | D9 |
| overview result | 36 result | 72 | 2023: -1,739,193 → -1,746,452 | D9 |
| overview result | 5 expenses | 72 | 2023: 6,091,909 → 6,084,407 | D9 |
| overview result | 5 income | 72 | 2023: 3,396,733 → 3,396,732 | rounding |
| overview result | 5 personnel | 72 | 2023: 2,255,749 → 2,255,750 | rounding |
| overview result | 5 result | 72 | 2023: -2,695,176 → -2,687,675 | D9 |
| overview result | 51 expenses | 72 | 2023: 1,390,024 → 1,382,524 | D9 |
| overview result | 51 income | 72 | 2023: 330,016 → 330,015 | rounding |
| overview result | 51 personnel | 72 | 2023: 849,831 → 849,832 | rounding |
| overview result | 51 result | 72 | 2023: -1,060,008 → -1,052,509 | D9 |
| overview result | 53 expenses | 72 | 2023: 484,818 → 484,817 | rounding |
| overview result | 53 result | 72 | 2023: 324,805 → 324,806 | rounding |
| overview result | 54 expenses | 72 | 2023: 1,467,653 → 1,467,652 | rounding |
| overview result | 54 income | 72 | 2023: 350,227 → 350,228 | rounding |
| overview result | 54 result | 72 | 2023: -1,117,426 → -1,117,424 | rounding |
| overview result | 55 income | 72 | 2023: 228,697 → 228,696 | rounding |
| overview result | 55 result | 72 | 2023: -403,657 → -403,658 | rounding |
| overview result | 6 expenses | 73 | 2023: 5,205,318 → 5,205,287 | D9 |
| overview result | 6 income | 73 | 2023: 16,741,785 → 16,741,784 | rounding |
| overview result | 6 result | 73 | 2023: 11,536,467 → 11,536,497 | D9 |
| overview result | 61 expenses | 73 | 2023: 5,205,318 → 5,205,287 | D9 |
| overview result | 61 income | 73 | 2023: 16,741,785 → 16,741,784 | rounding |
| overview result | 61 result | 73 | 2023: 11,536,467 → 11,536,497 | D9 |
| statute | after_reserve | 1 | 2025: 0 → -2,137,350 | D4 |

Not compared:

- financial plan: not released for the whole budget; compared as leaf sums (324)
- leaf sums financial: row 35a is printed for the whole budget only (6)
- leaf sums financial: row 35b is printed for the whole budget only (6)
- leaf sums financial: row 35c is printed for the whole budget only (6)
- leaf sums financial: row 35d is printed for the whole budget only (6)
- leaf sums financial: row 35e is printed for the whole budget only (6)
- leaf sums financial: row 35f is printed for the whole budget only (6)
- leaf sums financial: row 44 is printed for the whole budget only (6)
- leaf sums financial: row 45 is printed for the whole budget only (6)
- leaf sums financial: row 46 is printed for the whole budget only (6)
- leaf sums financial: row 47 is printed for the whole budget only (6)
- leaf sums financial: row 48 is printed for the whole budget only (6)

### 2026

| Check | Compared | Equal | Different | Not compared |
|---|---:|---:|---:|---:|
| financial plan | 0 | 0 | 0 | 324 |
| leaf sums financial | 258 | 246 | 12 | 66 |
| leaf sums result | 144 | 129 | 15 | 0 |
| overview financial | 396 | 366 | 30 | 0 |
| overview result | 264 | 234 | 30 | 0 |
| result plan | 144 | 144 | 0 | 0 |
| statute | 11 | 11 | 0 | 0 |
| supplement financial | 0 | 0 | 0 | 22 |
| supplement leaf sums financial | 86 | 86 | 0 | 0 |
| supplement leaf sums result | 48 | 48 | 0 | 0 |
| supplement result | 50 | 50 | 0 | 0 |
| unit tables | 52,959 | 52,959 | 0 | 49 |

| Check | Row | PDF page | Column: printed → released | Cause |
|---|---|---:|---|---|
| leaf sums financial | 4 | 100 | 4: 2024: 1,185,502 → 1,185,503 | rounding |
| leaf sums financial | 7 | 100 | 4: 2024: 655,506 → 655,507 | rounding |
| leaf sums financial | 8 | 100 | 4: 2024: 34,229 → 34,228 | rounding |
| leaf sums financial | 9 | 100 | 4: 2024: 25,837,362 → 25,837,364 | rounding |
| leaf sums financial | 10 | 100 | 4: 2024: 6,235,887 → 6,235,888 | rounding |
| leaf sums financial | 12 | 100 | 4: 2024: 4,973,989 → 4,973,987 | rounding |
| leaf sums financial | 14 | 100 | 4: 2024: 11,669,046 → 11,669,044 | rounding |
| leaf sums financial | 15 | 100 | 4: 2024: 3,053,036 → 3,053,033 | rounding |
| leaf sums financial | 17 | 100 | 4: 2024: -568,798 → -568,799 | rounding |
| leaf sums financial | 29 | 100 | 4: 2024: 936,110 → 936,109 | rounding |
| leaf sums financial | 35 | 100 | 4: 2024: -1,104,036 → -1,104,037 | rounding |
| leaf sums financial | 36 | 101 | 4: 2024: -1,672,835 → -1,672,834 | rounding |
| leaf sums result | 5 | 98 | 4: 2024: 1,835,146 → 1,835,147 | rounding |
| leaf sums result | 6 | 98 | 4: 2024: 285,346 → 285,348 | rounding |
| leaf sums result | 10 | 98 | 4: 2024: 27,943,544 → 27,943,547 | rounding |
| leaf sums result | 11 | 98 | 4: 2024: 7,831,710 → 7,831,711 | rounding |
| leaf sums result | 12 | 98 | 4: 2024: 146,968 → 146,967 | rounding |
| leaf sums result | 13 | 98 | 4: 2024: 5,568,403 → 5,105,096 | D9 |
| leaf sums result | 14 | 98 | 4: 2024: 1,696,662 → 1,696,659 | rounding |
| leaf sums result | 15 | 98 | 4: 2024: 12,024,918 → 12,024,917 | rounding |
| leaf sums result | 16 | 98 | 4: 2024: 2,415,537 → 2,878,839 | D9 |
| leaf sums result | 17 | 98 | 4: 2024: 29,684,199 → 29,684,196 | rounding |
| leaf sums result | 18 | 98 | 4: 2024: -1,740,655 → -1,740,653 | rounding |
| leaf sums result | 19 | 98 | 4: 2024: 35,669 → 35,668 | rounding |
| leaf sums result | 22 | 98 | 4: 2024: -2,001,170 → -2,001,169 | rounding |
| leaf sums result | internal_in | 98 | 4: 2024: 2,664,585 → 2,664,586 | rounding |
| leaf sums result | internal_out | 98 | 4: 2024: 2,664,585 → 2,664,586 | rounding |
| overview financial | 1 investing out | 79 | 2024: 597,157 → 597,156 | rounding |
| overview financial | 1 operating in | 79 | 2024: 2,363,348 → 2,363,350 | rounding |
| overview financial | 1 operating out | 79 | 2024: 6,268,479 → 6,268,477 | rounding |
| overview financial | 11 operating in | 79 | 2024: 2,033,657 → 2,033,660 | rounding |
| overview financial | 11 operating out | 79 | 2024: 4,703,627 → 4,703,625 | rounding |
| overview financial | 12 operating balance | 79 | 2024: -1,235,161 → -1,235,162 | rounding |
| overview financial | 2 operating balance | 79 | 2024: -2,451,866 → -2,451,864 | rounding |
| overview financial | 2 operating out | 79 | 2024: 2,748,780 → 2,748,779 | rounding |
| overview financial | 21-24 operating balance | 79 | 2024: -2,420,233 → -2,420,232 | rounding |
| overview financial | 21-24 operating out | 79 | 2024: 2,717,148 → 2,717,147 | rounding |
| overview financial | 25-29 operating balance | 79 | 2024: -31,633 → -31,632 | rounding |
| overview financial | 25-29 operating out | 79 | 2024: 31,633 → 31,632 | rounding |
| overview financial | 31-35 operating balance | 79 | 2024: -263,743 → -263,742 | rounding |
| overview financial | 31-35 operating in | 79 | 2024: 589,470 → 589,471 | rounding |
| overview financial | 36 operating balance | 79 | 2024: -1,841,205 → -1,841,206 | rounding |
| overview financial | 4 operating balance | 79 | 2024: -121,405 → -121,406 | rounding |
| overview financial | 42 operating balance | 79 | 2024: -222,873 → -222,874 | rounding |
| overview financial | 42 operating out | 79 | 2024: 223,033 → 223,034 | rounding |
| overview financial | 5 investing balance | 79 | 2024: -552,775 → -552,776 | rounding |
| overview financial | 5 investing in | 79 | 2024: 311,654 → 311,655 | rounding |
| overview financial | 5 investing out | 79 | 2024: 864,429 → 864,430 | rounding |
| overview financial | 5 operating balance | 79 | 2024: -3,676,990 → -3,676,992 | rounding |
| overview financial | 5 operating out | 79 | 2024: 4,776,434 → 4,776,436 | rounding |
| overview financial | 52 operating balance | 79 | 2024: 30,478 → 30,477 | rounding |
| overview financial | 52 operating out | 79 | 2024: 5,612 → 5,613 | rounding |
| overview financial | 53 operating in | 79 | 2024: 503,228 → 503,229 | rounding |
| overview financial | 54 investing in | 79 | 2024: 246,694 → 246,695 | rounding |
| overview financial | 55 operating in | 79 | 2024: 198,151 → 198,150 | rounding |
| overview financial | 55 operating out | 79 | 2024: 235,447 → 235,448 | rounding |
| overview financial | 57 operating balance | 80 | 2024: -2,117,204 → -2,117,205 | rounding |
| overview result | 1 expenses | 77 | 2024: 8,851,235 → 8,851,237 | rounding |
| overview result | 1 income | 77 | 2024: 4,093,042 → 4,093,045 | rounding |
| overview result | 1 result | 77 | 2024: -4,758,193 → -4,758,192 | rounding |
| overview result | 11 expenses | 77 | 2024: 6,716,396 → 6,716,398 | rounding |
| overview result | 11 income | 77 | 2024: 3,436,126 → 3,436,130 | rounding |
| overview result | 11 personnel | 77 | 2024: 2,858,148 → 2,858,147 | rounding |
| overview result | 11 result | 77 | 2024: -3,280,270 → -3,280,268 | rounding |
| overview result | 12 income | 77 | 2024: 656,916 → 656,915 | rounding |
| overview result | 12 result | 77 | 2024: -1,477,923 → -1,477,924 | rounding |
| overview result | 2 expenses | 77 | 2024: 2,963,753 → 2,963,752 | rounding |
| overview result | 2 income | 77 | 2024: 322,059 → 322,060 | rounding |
| overview result | 2 personnel | 77 | 2024: 387,821 → 387,822 | rounding |
| overview result | 2 result | 77 | 2024: -2,641,694 → -2,641,692 | rounding |
| overview result | 21-24 expenses | 77 | 2024: 2,932,522 → 2,932,521 | rounding |
| overview result | 21-24 personnel | 77 | 2024: 387,821 → 387,822 | rounding |
| overview result | 21-24 result | 77 | 2024: -2,610,803 → -2,610,802 | rounding |
| overview result | 25-29 result | 77 | 2024: -30,891 → -30,890 | rounding |
| overview result | 31-35 result | 77 | 2024: -408,014 → -408,013 | rounding |
| overview result | 4 expenses | 77 | 2024: 929,676 → 929,675 | rounding |
| overview result | 4 result | 77 | 2024: -127,140 → -127,139 | rounding |
| overview result | 42 expenses | 77 | 2024: 329,942 → 329,941 | rounding |
| overview result | 42 result | 77 | 2024: -329,476 → -329,475 | rounding |
| overview result | 5 expenses | 77 | 2024: 7,072,714 → 7,072,712 | rounding |
| overview result | 5 result | 77 | 2024: -3,364,962 → -3,364,960 | rounding |
| overview result | 53 income | 77 | 2024: 530,960 → 530,961 | rounding |
| overview result | 53 result | 77 | 2024: 20,600 → 20,601 | rounding |
| overview result | 55 expenses | 77 | 2024: 751,779 → 751,778 | rounding |
| overview result | 57 expenses | 78 | 2024: 2,434,517 → 2,434,516 | rounding |
| overview result | 6 result | 78 | 2024: 11,736,296 → 11,736,295 | rounding |
| overview result | 61 result | 78 | 2024: 11,736,296 → 11,736,295 | rounding |

Not compared:

- financial plan: not released for the whole budget; compared as leaf sums (324)
- leaf sums financial: row 35a is printed for the whole budget only (6)
- leaf sums financial: row 35b is printed for the whole budget only (6)
- leaf sums financial: row 35c is printed for the whole budget only (6)
- leaf sums financial: row 35d is printed for the whole budget only (6)
- leaf sums financial: row 35e is printed for the whole budget only (6)
- leaf sums financial: row 35f is printed for the whole budget only (6)
- leaf sums financial: row 44 is printed for the whole budget only (6)
- leaf sums financial: row 45 is printed for the whole budget only (6)
- leaf sums financial: row 46 is printed for the whole budget only (6)
- leaf sums financial: row 47 is printed for the whole budget only (6)
- leaf sums financial: row 48 is printed for the whole budget only (6)
- supplement financial: row 35a is not in the release files (2)
- supplement financial: row 35b is not in the release files (2)
- supplement financial: row 35c is not in the release files (2)
- supplement financial: row 35d is not in the release files (2)
- supplement financial: row 35e is not in the release files (2)
- supplement financial: row 35f is not in the release files (2)
- supplement financial: row 44 is not in the release files (2)
- supplement financial: row 45 is not in the release files (2)
- supplement financial: row 46 is not in the release files (2)
- supplement financial: row 47 is not in the release files (2)
- supplement financial: row 48 is not in the release files (2)
- unit tables: an account line's budget year, which the supplement replaced (49)

## Appendix: plan 2020, overviews by product area, read by eye

Printed figures summed over the departments, per product area; bold where the
release differs (printed → released). Expenses include personnel expenses,
which the page prints apart. The reading satisfies the pages' own totals and
the arithmetic of every row.

### Page 81, income and expenses

| Area | Income 2020 | Expenses 2020 | Personnel 2020 | Result 2020 |
|---|---:|---:|---:|---:|
| 11 | 325,120 | 4,041,500 | 1,610,200 | -3,716,380 |
| 12 | 278,900 | 1,442,050 | 764,700 | -1,163,150 |
| 21-24 | 216,700 | 1,660,850 | 403,900 | -1,444,150 |
| 25-29 | 0 | 35,800 | 0 | -35,800 |
| 31-35 | 134,350 | 373,800 | 250,000 | -239,450 |
| 36 | 1,494,300 | 4,002,100 | 82,800 | -2,507,800 |
| 41 | 200,000 | 371,300 | 0 | -171,300 |
| 42 | 600 | 173,780 | 130,000 | -173,180 |
| 51 | **398,170 → 367,370** | **1,521,900 → 1,491,100** | 946,300 | -1,123,730 |
| 52 | 27,000 | 15,800 | 0 | 11,200 |
| 53 | 561,200 | 398,500 | 0 | 162,700 |
| 54 | 249,400 | 1,291,500 | 14,600 | -1,042,100 |
| 55 | 194,600 | 637,100 | 0 | -442,500 |
| 57 | 1,371,500 | 1,847,700 | 1,314,900 | -476,200 |
| 61 | 14,065,100 | 4,498,800 | 9,100 | 9,566,300 |

| Area | Income 2019 | Expenses 2019 | Personnel 2019 | Result 2019 |
|---|---:|---:|---:|---:|
| 11 | 217,200 | 3,758,500 | 1,229,600 | -3,541,300 |
| 12 | 198,600 | 1,092,300 | 640,900 | -893,700 |
| 21-24 | 252,700 | 1,594,900 | 381,500 | -1,342,200 |
| 25-29 | 0 | 33,800 | 0 | -33,800 |
| 31-35 | 186,800 | 496,600 | 230,500 | -309,800 |
| 36 | 174,200 | 1,500,500 | 24,400 | -1,326,300 |
| 41 | 153,900 | 508,400 | 0 | -354,500 |
| 42 | 1,400 | 128,800 | 87,500 | -127,400 |
| 51 | **85,900 → 55,100** | **931,900 → 901,100** | 651,300 | -846,000 |
| 52 | 28,700 | 45,600 | 0 | -16,900 |
| 53 | 537,600 | 320,500 | 0 | 217,100 |
| 54 | 273,300 | 1,241,000 | 5,600 | -967,700 |
| 55 | 199,400 | 629,300 | 1,300 | -429,900 |
| 57 | 1,408,100 | 1,698,600 | 1,252,900 | -290,500 |
| 61 | 13,708,600 | 4,626,600 | 86,100 | 9,082,000 |

### Page 82, payments

| Area | Operating in 2020 | out | balance | Investing in | out | balance |
|---|---:|---:|---:|---:|---:|---:|
| 11 | 68,900 | 3,499,100 | -3,430,200 | 100 | 5,598,600 | -5,598,500 |
| 12 | 203,000 | 1,252,950 | -1,049,950 | 87,000 | 520,000 | -433,000 |
| 21-24 | 216,700 | 1,619,950 | -1,403,250 | 0 | 42,200 | -42,200 |
| 25-29 | 0 | 35,800 | -35,800 | 0 | 4,400 | -4,400 |
| 31-35 | 134,350 | 371,200 | -236,850 | 0 | 4,000 | -4,000 |
| 36 | 1,494,300 | 3,976,300 | -2,482,000 | 0 | 250,000 | -250,000 |
| 41 | 200,000 | 371,300 | -171,300 | 0 | 0 | 0 |
| 42 | 600 | 170,780 | -170,180 | 0 | 3,050 | -3,050 |
| 51 | 330,900 | 1,500,700 | -1,169,800 | 250,000 | 800,000 | -550,000 |
| 52 | 30,000 | 12,800 | 17,200 | 100 | 0 | 100 |
| 53 | 559,100 | 326,300 | 232,800 | 0 | 420,000 | -420,000 |
| 54 | 44,200 | 299,500 | -255,300 | 65,200 | 1,850,800 | -1,785,600 |
| 55 | 191,800 | 267,300 | -75,500 | 0 | 0 | 0 |
| 57 | 144,200 | 1,699,400 | -1,555,200 | 1,000 | 57,200 | -56,200 |
| 61 | 14,065,100 | 4,498,800 | 9,566,300 | 0 | 0 | 0 |

| Area | Operating in 2019 | out | balance | Investing in | out | balance |
|---|---:|---:|---:|---:|---:|---:|
| 11 | 71,600 | 3,285,600 | -3,214,000 | 100 | 4,083,400 | -4,083,300 |
| 12 | 186,000 | 1,157,400 | -971,400 | 209,000 | 255,400 | -46,400 |
| 21-24 | 248,100 | 1,617,500 | -1,369,400 | 140,100 | 110,900 | 29,200 |
| 25-29 | 0 | 33,800 | -33,800 | 0 | 0 | 0 |
| 31-35 | 186,800 | 491,600 | -304,800 | 0 | 2,000 | -2,000 |
| 36 | 174,200 | 1,490,500 | -1,316,300 | 300,000 | 13,400 | 286,600 |
| 41 | 153,900 | 508,400 | -354,500 | 0 | 0 | 0 |
| 42 | 1,400 | 128,800 | -127,400 | 0 | 6,200 | -6,200 |
| 51 | 55,100 | 931,900 | -876,800 | 314,800 | 756,500 | -441,700 |
| 52 | 28,700 | 42,600 | -13,900 | 0 | 0 | 0 |
| 53 | 535,400 | 228,700 | 306,700 | 3,100 | 527,400 | -524,300 |
| 54 | 61,500 | 281,600 | -220,100 | 301,200 | 1,723,500 | -1,422,300 |
| 55 | 196,500 | 269,900 | -73,400 | 0 | 5,000 | -5,000 |
| 57 | 166,800 | 1,632,600 | -1,465,800 | 17,900 | 171,100 | -153,200 |
| 61 | 13,708,600 | 4,547,600 | 9,161,000 | 0 | 0 | 0 |
