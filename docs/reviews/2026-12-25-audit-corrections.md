# Audit of the corrections, 2026-12-25

Claude Opus 5.6, an AI model, compared every entry of
`instances/malente/corrections.toml` with the printed pages and recomputed its
evidence, by Kyell's order. **No person has checked the entries or this report.**

## Summary

- **162 entries: 80 right, 82 right but badly explained, 0 wrong, 0 not provable.** No
  released figure changes. 89 texts changed (78 amends, 7 groups, 4 tax entries): the 82
  (76, 3, 3) and 7 of the right ones, which gained a source or a clearer phrase.
- **"Misprint" was the wrong name for the 50,000 EUR of 2024.** The plan holds two
  sets of figures, and the council adopted the higher one. We show the lower one, and
  the notice now says so. **Whether that is right is a decision (question 1).**
- The fire brigade's 56 zeros of 2023 are proven cell by cell. No money disappears:
  budget group 8101 contains every amount, investments included.
- The trade tax levy of 275,000 EUR was the figure of the time, not an error.
- Proof of the 140 amends: 22 inside their own table, the other 118 by another table
  of the same document; 35 of all by another document too. None by inference (d).
- Never listed: about 5,100 row amounts of the plans 2020 and 2022 lose a printed minus sign,
  and the annual accounts are rounded from cents. Both right; the method page now says so.

## How it was checked

- **Pages as pictures:** every page that prints an amended cell or a refiled table,
  the tax overviews, one held-back table, and the pages of the civil protection
  share. The other pages were read from their text layer, which agreed with the
  picture on every page seen both ways.
- **Recomputed:** a reader written for this audit takes the word positions from
  `pdftotext -tsv` and uses nothing of `budget_pdf`, `haushalt` or their tests.
  It is now part of
  [`test_correction_evidence.py`](../../packages/haushalt/tests/integration/test_correction_evidence.py). The one
  exception there: the supplement 2026 draws its partial plans as shapes, so that
  test takes three pages from `budget_pdf`. They were compared with the picture.
- **Every amount of a plan's rows** (not the accounts below them) in the live
  release 2026-12-25.2 was compared with that reading, plans 2020 to 2026. The
  reading has gaps of its own, see "Where it ends".
- **Strength of a proof:** (a) arithmetic inside the same table, (b) another
  table of the same document, (c) another official document, (d) inference only.

P20 is the plan 2020, JA24 the annual accounts 2024, S26 the 1st supplementary
budget 2026. Page numbers are pages of the PDF file.

## Questions for Kyell

1. **Plan 2024: which figure is the plan?** For 2024 the budget bylaw sets
   27,286,100 EUR of income and 30,669,000 EUR of expenses. We show figures that
   are 50,000 EUR lower on both sides.
   - *Reading A, as released:* the lower set. Its parts add up to the whole, and
     the municipality's later documents name it as the budget of 2024.
   - *Reading B:* the higher set, because the council adopted it. Then the 16
     entries go, and the whole no longer equals the sum of its parts.
   - Recommendation: stay with A, as long as the notice names the bylaw.
2. **Plan 2023: is a 0 the right sign for 3103?** The unit's own result plan and
   investment list print 0, so 0 is what the document says elsewhere. The
   alternative is to hold the columns back, which the release cannot do for
   single columns. Recommendation: keep the 0.

## Plan 2024: 50,000 EUR in the overall result plan (16 amends)

**Printed.** Page 85 gives 27,211,900 EUR of income and 30,201,800 EUR of
expenses for 2024. All 58 partial plans together give 50,000 EUR less on both
sides, in every year from 2024 to 2027. The result is the same.

**Is it an error?** No figure on page 85 is misprinted: the table adds up, and it
agrees with the bylaw (page 3), the overall financial plan (page 87) and the
overviews (pages 60–62 and 65–70). The partial plans agree with one another and
with the list of products (pages 76–78). The document holds two sets of figures.
Which is the older one it does not say; "stale export" and "internal rent" were
our reading and are gone from the texts.

**Why the lower one.** Strength (b) for all four years, (c) for 2024:

- The plan 2025 (page 94) prints 27,161,900 and 30,151,800 EUR as the budget of
  2024. Every partial plan of 2024 stands in it with the same totals, the
  two budget groups held back there aside.
- The annual accounts 2024 (page 75) print 27,161,900 EUR of planned income.
- New: they confirm the expenses too. Planned expenses and interest are
  30,733,579.59 + 522,587.42 EUR. Less the 637,167.01 EUR carried over from 2023
  (accounts 2023, page 74), that is 30,619,000.00 EUR: the lower set to the cent.
  The bylaw has 30,669,000 EUR.

**Against it.** The bylaw is the binding text. The plan 2025 itself still uses the
higher set once: its page 63 gives 865,400 EUR for fire protection in 2024, which
fits only expenses 20,000 EUR higher. For 2025 to 2027 no later document can
confirm either set, because the figures were planned anew.

**Changed.** Title, reason and all 16 notes. The group's reason now names the
bylaw; before, only the notes on income and expenses of 2024 did. The group text
called the difference a misprint.

## Plan 2024: 10,000 EUR in two financial plans (32 amends)

**Printed.** Sachbereich 3 (pages 151–152) and budget group 3303 (pages 186–187)
print 10,000 EUR more for goods and services than their own result plans (pages
150 and 185). In all other units the two rows are equal in every year.

**We show** the lower amount and the totals that follow from it. Strength (b); for
2024 also (c), since the plan 2025 (pages 204–205 and 226–227) prints exactly our
four totals. A second proof was not known before: only with the lower amount do
the partial plans give the balance printed in the overall financial plan.

**Against it.** This is the same second set of figures as above, not a slip of the
printer. The group's title no longer says "misprint". The notes are right.

## Plan 2023: the fire brigade's old financial plan (56 amends)

**Printed.** The plan lists the fire brigade under budget group 8101 (pages
359–362) but prints a second financial plan under the former group 3103 (pages
189–190).

**Is "printed twice" proven for each cell?**

- *Current payments* (rows 4 to 17): 36 cells, all equal in 8101 to the euro.
- *Commitments* (400,000 EUR): equal in 8101. Added up over all units, the
  commitments exceed the bylaw's 6,355,000 EUR by exactly 400,000 EUR.
- *Investments* (80,000 / 117,000 / 469,000 / 71,000 EUR): **not** the same
  amounts. 8101 prints 225,000 / 177,000 / 524,000 / 126,000 EUR. The investment
  overview (page 33) settles it by account: 3103 lacks the two collective items,
  85,000 + 60,000 EUR in 2023, 60,000, 55,000 and 55,000 EUR after it. The rest
  is 3103's amount to the euro.
- *All cells together:* the 60 partial plans exceed the overall plan (pages
  100–101) by 3103's amounts in every row and year, and by nothing else.

**We show** 0 EUR under 3103, as its own result plan (page 188) and investment
list (page 191) do. Strength (b); for 2023 also (c): the plan 2024 prints 0 for
3103 and the money under Budget 8.

**Against it.** The overview by budget group (pages 80–81) puts the payments of
2023 under 3103 and 0 under 8101. Nobody had noted that; the reader is now told.

**Changed.** The four notes on commitments cited the overall financial plan, which
has no commitment column. The notes on investments did not say that 8101 contains
the amount. All page numbers now say that they count PDF pages.

## Plan 2022: 4,000 EUR in Sachbereich 3 (10 amends)

**Printed.** Page 155 gives 215,700 EUR of internal expenses for 2021 to 2025. The
27 partial plans below give 219,700 EUR; all other rows agree to the euro.

**We show** 219,700 EUR and the results that follow. Strength (b): all units
together give the overall plan (page 91) only with this figure. Also (c): the plan
2023 (page 177) prints it for 2022, the plan 2021 (pages 154–155) for 2021.

**Against it.** The preliminary report (page 80) gives a result for 2022 that is
1,600 EUR better. It lists the mini pitch under Sachbereich 4, which explains the
difference exactly.

## Plan 2020: product groups 511, 612, 611 and 546 (20 amends)

- **511, 30,800 EUR in the wrong row.** The amount stands under internal expenses
  without the minus sign this plan prints there, and the printed result adds it.
  So it is income. Two proofs were not cited: the plan of Sachbereich 4 (page 247)
  counts it as income (b), and the plan 2021 (page 258) prints 30,800 EUR of
  income and 0 EUR of expenses for 2020 (c).
- **612, late-payment fees in the tax row.** The account below row 7 and the
  financial plan (page 301) show where they belong. The overall plan's taxes
  (page 92) are those of 611 alone, so 612 must have 0.
- **611, interest of 0 EUR.** The account below and the next total print 5,000 EUR
  in all five columns. The overall plan's interest needs them too.
- **546, 300 EUR twice.** The printed result fits only without the first 300 EUR.
- **Against them:** nothing found.

## Plan 2020: missing minus signs and two more cells (6 amends)

- **Four balances of 19,785,000 EUR.** Receipts of 0 less payments of 19,785,000
  EUR cannot be positive (a). New: the plans of Sachbereich 3 and 4 print the
  minus sign (pages 152 and 249), and their sum is exactly our figure (b). The
  closing balance in this column has no meaning of its own; its note says so.
- **612, row 44.** The page prints the whole municipality's 19,785,000 EUR, though
  the unit has no commitments. Strength (a).
- **Opening balance 2020, blank.** The closing balance of 2019 fills it, and the
  printed closing balance of 2020 confirms it to the cent. Strength (a).

## Refiled and held-back tables (5 entries)

- **Three result plans of 2022** (pages 105, 230, 236) repeat a neighbour's
  heading. The financial plan on the next page names the unit, and the preliminary
  report (pages 80 and 82) prints its results in all six years. Strength (b).
- **Two budget groups of 2025** (3103, 3104) print the whole budget: every cell
  equals the overall plans. The overviews of the plans 2025 and 2026 print 0 for them. Nothing could be
  corrected cell by cell, so holding back is right.

## Fire brigade: codes and the supplement (5 entries)

- **Code 1.2.6.00.** The plan 2024 prints it itself (page 78): 858,300 of 859,600
  EUR. For 2025 and 2026 the comparison column continues the unit to the euro.
  Civil protection (1.2.8) is inside: 1,300 EUR in 2024, 11,500 EUR in 2026.
- **The 11,500 EUR of civil protection.** The unit's deficit in the plan 2026 is
  881,500 EUR (page 567). The plan gives 870,000 EUR for fire protection alone
  (page 69), and the supplement starts from the same 870,000 EUR (S26 45). The
  rows differ by 700 EUR of wages and 10,800 EUR of goods and services. Strength
  (b) and (c). All ten derived amounts were recomputed and are right.

## Tax overviews (4 entries)

- **Trade tax levy 2019: 275,000 against 263,597 EUR.** Not an error. The plan
  2021 prints a result for 2019 (page 298) that still contains 275,133 EUR; the
  accounts closed lower. The entries change no figure, they record the difference,
  and the notes now say that no error is proven.
- **Supplement 2026, column 2024.** Headed "Ergebnis", it repeats the column "Plan
  2024" of the plan 2025 (page 28) in every line, sums included; 12 of 13 accounts
  differ from the accounts 2024. Reading it as a plan is right. Strength (c).
- **"Ergebinis" in the plan 2025.** A real misprint. The note said that all figures
  match the accounts 2022; 13 lines can be compared with one account, and those do.

## Corrections nobody listed

| What we do | Where | Right? | Is the reader told? |
|---|---|---|---|
| Expenses printed with a minus sign are shown without it | plans 2020 and 2022, about 5,100 row amounts and the accounts below them | yes, every one equals the print but for the sign | no; one sentence added to the method page |
| Cents rounded to euros | annual accounts 2019 to 2025, 1,217 row amounts and 2,241 accounts with cents; plan 2020, 9 row amounts | yes, half a euro away from zero | it was told wrongly: the method page said that these documents print whole euros; corrected |
| A row whose number is printed as `####` is filed as 13 | P22 233 | yes: its position between 12 and 14 and the total prove it | no; the name of the row is right |
| A row numbered 38 for the second time is filed as 39 | P21 305, P23 373, S26 137 | yes: name and total prove it | no; the name of the row is right |
| Characters of a font without a character map are decoded | plan 2026 | yes, all 52,183 row amounts read again | not needed |
| Columns of the tax overviews without a heading are read as result or plan | plans 2020, 2021, 2023 and 2024, 20 columns (P20 12, P21 15, P23 24, P24 22) | yes, by comparison with the annual accounts; a test holds each one | no |
| Tables drawn as shapes, without text, are read by the form of each character | supplement 2026, the partial plans on pages 32 to 137 | yes for the fire brigade's three pages, compared with the picture; the rest rests on totals that add up | no |
| Blank cells are released as 0 | a few cells, P20 296, P21 305, P23 373, P26 596 | yes, the totals hold | no |
| Sums of departments that a supplement does not print | supplements 2025 and 2026, 161 amounts | yes, all recomputed | yes, "berechnet" |
| Amounts for fire and civil protection together | supplement 2026, 10 amounts | yes | yes, with a note |
| Borrowing filed under the unit that holds it | supplement 2025, 2 amounts | yes (page 21) | yes, "berechnet" |
| Whole-budget totals are sums of the partial plans | all plans | yes | yes, method page |

**`proof.toml`.** Its findings on sums of partial plans were recomputed and hold.
Four reasons spoke of "internal rent", which the plan does not print; reworded.
These differences are explained to us, not in every case to the reader.

One known fault of ours is confirmed as fixed: the receipts on page 246 of the
plan 2022 now stand in row 5.

## The check that stays

`test_correction_evidence.py` runs where the archive is at hand. It names no unit,
page or figure, so it holds for entries to come:

- every amend must quote its page, leave all totals of its table true, contradict
  no plan that agreed before, and repair a printed contradiction itself. A total
  is proven with its parts, a part never by its total;
- cash at the end of a year must be the cash at the start of the next;
- a table that adds up as printed also needs the next year's plan for the plan's own
  year, unless the other statement proves the amount; another planned year needs the
  same correction in the own year;
- results of an earlier year are never amended to match a sum;
- an entry that changes nothing fails, and so does one that does not itself close
  the gap it claims to close;
- a unit set to 0 must be 0 throughout and contained in another unit;
- the civil protection share must hold row by row, in both statements;
- an assigned code must stand in the plan's list of products under the unit itself,
  with nearly its whole result, or continue the unit of the year before;
- hold-backs and refiles have a test each.

The tests forge entries to show that this works: a changed amount alone, an amount
moved together with all its totals, one moved between two rows or two units, and a
correction put on the wrong side of a sum. The reviews of this package found such
forgeries that passed; they fail now. All 140 real amends meet the stricter rules,
so no entry had to be excepted.

**Where it ends.** The test proves the entries that exist and finds a wrong or an
unproven one. It is no defence against a set of entries built to deceive it. For
commitments it asks for no second document. The third review (Gemini) named gaps that
the directing session left open on purpose, because no entry of today rests on them:

- its reader misses the totals of the partial financial plans of 2022, which are
  printed without a number, and shifts columns on some of those pages; `budget_pdf`
  reads and checks them, and `just budget-proof` compares them;
- it splits one table of the plan 2024 whose two pages are bound in the wrong
  order (233, 234), and drops the row printed as `####`;
- for a refile and an assigned code it does not test the `slug`, the statement and
  the level of the entry.

Whoever adds an entry of one of these kinds closes the gap first.

The tax-overview entries were already tested in `test_tax_overview_archive.py`.

## Not checked

- The accounts below the rows of the plans, except where an entry rests on them.
- The annual accounts 2019 to 2025 as released, except the figures quoted here.
- The findings of `proof.toml` on overviews and bylaws, except the bylaws of 2023
  and 2024 and the figures quoted here. `just budget-proof` could not run: the
  package held only a part of the release.
- The supplement tables line by line, except the fire brigade's.
- The tables of the supplement 2026 that are drawn as shapes, except the fire
  brigade's.
- Tables that are missing or held back for other reasons.

## All entries

Amends in the order of the file. "Unit" is the key; "row / column" as printed.
A page without a letter is the page of the entry's own document.

| # | Plan | Unit | Page | Row / column | Printed → ours | Proof | Evidence | Text |
|---|---|---|---|---|---|---|---|---|
| A1 | 2022 result | 3 | 155 | 25 / 5 | 215,700 → 219,700 | b, c | P22 158–238, 91, 80; P21 154–155 | kept |
| A2 | 2022 result | 3 | 155 | 26 / 5 | -6,663,950 → -6,667,950 | b, c | P22 158–238, 91, 80; P21 154–155 | kept |
| A3 | 2022 result | 3 | 155 | 25 / 6 | 215,700 → 219,700 | b, c | P22 158–238, 91; P23 177 | kept, plan 2023 added |
| A4 | 2022 result | 3 | 155 | 26 / 6 | -6,997,200 → -7,001,200 | b, c | P22 158–238, 91; P23 177 | kept, plan 2023 added |
| A5 | 2022 result | 3 | 155 | 25 / 7 | 215,700 → 219,700 | b | P22 158–238, 91 | kept |
| A6 | 2022 result | 3 | 155 | 26 / 7 | -6,715,400 → -6,719,400 | b | P22 158–238, 91 | kept |
| A7 | 2022 result | 3 | 155 | 25 / 8 | 215,700 → 219,700 | b | P22 158–238, 91 | kept |
| A8 | 2022 result | 3 | 155 | 26 / 8 | -6,727,300 → -6,731,300 | b | P22 158–238, 91 | kept |
| A9 | 2022 result | 3 | 155 | 25 / 9 | 215,700 → 219,700 | b | P22 158–238, 91 | kept |
| A10 | 2022 result | 3 | 155 | 26 / 9 | -6,340,700 → -6,344,700 | b | P22 158–238, 91 | kept |
| A11 | 2020 result | 546 | 235 | 24 / 6 | -300 → 0 | a, b, c | P20 235, 92; P21 162 | kept |
| A12 | 2020 result | 4/511 | 257 | 24 / 5 | 0 → 30,800 | b | P20 247, 92, 81 | rewritten: ambiguous page numbers, hard to follow |
| A13 | 2020 result | 4/511 | 257 | 25 / 5 | -30,800 → 0 | b | P20 247, 92, 81 | rewritten: ambiguous page numbers, hard to follow |
| A14 | 2020 result | 4/511 | 257 | 24 / 6 | 0 → 30,800 | b, c | P20 247, 92, 81; P21 258 | rewritten: ambiguous page numbers, hard to follow |
| A15 | 2020 result | 4/511 | 257 | 25 / 6 | -30,800 → 0 | b, c | P20 247, 92, 81; P21 258 | rewritten: ambiguous page numbers, hard to follow |
| A16 | 2020 result | 611 | 297 | 21 / 5 | 0 → 5,000 | a, b | P20 297, 92 | kept |
| A17 | 2020 result | 611 | 297 | 21 / 6 | 0 → 5,000 | a, b, c | P20 297, 92; P21 298 | kept |
| A18 | 2020 result | 611 | 297 | 21 / 7 | 0 → 5,000 | a, b | P20 297, 92 | kept |
| A19 | 2020 result | 611 | 297 | 21 / 8 | 0 → 5,000 | a, b | P20 297, 92 | kept |
| A20 | 2020 result | 611 | 297 | 21 / 9 | 0 → 5,000 | a, b | P20 297, 92 | kept |
| A21 | 2020 result | 612 | 300 | 1 / 5 | 2,500 → 0 | a, b | P20 300, 301, 92 | kept |
| A22 | 2020 result | 612 | 300 | 7 / 5 | 0 → 2,500 | a, b | P20 300, 301, 92 | kept |
| A23 | 2020 result | 612 | 300 | 1 / 6 | 1,000 → 0 | a, b, c | P20 300, 301, 92; P21 299 | kept |
| A24 | 2020 result | 612 | 300 | 7 / 6 | 0 → 1,000 | a, b, c | P20 300, 301, 92; P21 299 | kept |
| A25 | 2020 result | 612 | 300 | 1 / 7 | 2,500 → 0 | a, b | P20 300, 301, 92 | kept |
| A26 | 2020 result | 612 | 300 | 7 / 7 | 0 → 2,500 | a, b | P20 300, 301, 92 | kept |
| A27 | 2020 result | 612 | 300 | 1 / 8 | 2,500 → 0 | a, b | P20 300, 301, 92 | kept |
| A28 | 2020 result | 612 | 300 | 7 / 8 | 0 → 2,500 | a, b | P20 300, 301, 92 | kept |
| A29 | 2020 result | 612 | 300 | 1 / 9 | 2,500 → 0 | a, b | P20 300, 301, 92 | kept |
| A30 | 2020 result | 612 | 300 | 7 / 9 | 0 → 2,500 | a, b | P20 300, 301, 92 | kept |
| A31 | 2020 financial | 612 | 303 | 44 / 7 | 19,785,000 → 0 | a | P20 301–303, 94 | kept |
| A32 | 2020 financial | whole budget | 95 | 45 / 6 | blank → -1,759,218 | a | P20 95 | kept |
| A33 | 2020 financial | whole budget | 94 | 35 / 7 | 19,785,000 → -19,785,000 | a, b | P20 94–95, 152, 249 | kept |
| A34 | 2020 financial | whole budget | 95 | 36 / 7 | 19,785,000 → -19,785,000 | a, b | P20 94–95, 152, 249 | kept |
| A35 | 2020 financial | whole budget | 95 | 44 / 7 | 19,785,000 → -19,785,000 | a, b | P20 94–95, 152, 249 | kept |
| A36 | 2020 financial | whole budget | 95 | 48 / 7 | 19,785,000 → -19,785,000 | a, b | P20 94–95, 152, 249 | kept |
| A37 | 2023 financial | 3103/126 | 189 | 4 / 6 | 7,800 → 0 | b, c | P23 360, 100, 178, 188; P24 159–161, 303–304 | rewritten: shorter, page numbers unclear |
| A38 | 2023 financial | 3103/126 | 189 | 4 / 8 | 8,000 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A39 | 2023 financial | 3103/126 | 189 | 4 / 9 | 8,200 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A40 | 2023 financial | 3103/126 | 189 | 4 / 10 | 8,400 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A41 | 2023 financial | 3103/126 | 189 | 6 / 6 | 6,000 → 0 | b, c | P23 360, 100, 178, 188; P24 159–161, 303–304 | rewritten: shorter, page numbers unclear |
| A42 | 2023 financial | 3103/126 | 189 | 6 / 8 | 6,000 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A43 | 2023 financial | 3103/126 | 189 | 6 / 9 | 6,000 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A44 | 2023 financial | 3103/126 | 189 | 6 / 10 | 6,000 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A45 | 2023 financial | 3103/126 | 189 | 9 / 6 | 13,800 → 0 | b, c | P23 360, 100, 178, 188; P24 159–161, 303–304 | rewritten: shorter, page numbers unclear |
| A46 | 2023 financial | 3103/126 | 189 | 9 / 8 | 14,000 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A47 | 2023 financial | 3103/126 | 189 | 9 / 9 | 14,200 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A48 | 2023 financial | 3103/126 | 189 | 9 / 10 | 14,400 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A49 | 2023 financial | 3103/126 | 189 | 10 / 6 | 116,700 → 0 | b, c | P23 360, 100, 178, 188; P24 159–161, 303–304 | rewritten: shorter, page numbers unclear |
| A50 | 2023 financial | 3103/126 | 189 | 10 / 8 | 120,300 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A51 | 2023 financial | 3103/126 | 189 | 10 / 9 | 122,600 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A52 | 2023 financial | 3103/126 | 189 | 10 / 10 | 125,100 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A53 | 2023 financial | 3103/126 | 189 | 12 / 6 | 319,400 → 0 | b, c | P23 360, 100, 178, 188; P24 159–161, 303–304 | rewritten: shorter, page numbers unclear |
| A54 | 2023 financial | 3103/126 | 189 | 12 / 8 | 327,900 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A55 | 2023 financial | 3103/126 | 189 | 12 / 9 | 333,500 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A56 | 2023 financial | 3103/126 | 189 | 12 / 10 | 339,300 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A57 | 2023 financial | 3103/126 | 189 | 14 / 6 | 5,000 → 0 | b, c | P23 360, 100, 178, 188; P24 159–161, 303–304 | rewritten: shorter, page numbers unclear |
| A58 | 2023 financial | 3103/126 | 189 | 14 / 8 | 5,200 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A59 | 2023 financial | 3103/126 | 189 | 14 / 9 | 5,300 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A60 | 2023 financial | 3103/126 | 189 | 14 / 10 | 5,400 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A61 | 2023 financial | 3103/126 | 189 | 15 / 6 | 147,700 → 0 | b, c | P23 360, 100, 178, 188; P24 159–161, 303–304 | rewritten: shorter, page numbers unclear |
| A62 | 2023 financial | 3103/126 | 189 | 15 / 8 | 152,200 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A63 | 2023 financial | 3103/126 | 189 | 15 / 9 | 155,200 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A64 | 2023 financial | 3103/126 | 189 | 15 / 10 | 158,100 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A65 | 2023 financial | 3103/126 | 189 | 16 / 6 | 588,800 → 0 | b, c | P23 360, 100, 178, 188; P24 159–161, 303–304 | rewritten: shorter, page numbers unclear |
| A66 | 2023 financial | 3103/126 | 189 | 16 / 8 | 605,600 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A67 | 2023 financial | 3103/126 | 189 | 16 / 9 | 616,600 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A68 | 2023 financial | 3103/126 | 189 | 16 / 10 | 627,900 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A69 | 2023 financial | 3103/126 | 189 | 17 / 6 | -575,000 → 0 | b, c | P23 360, 100, 178, 188; P24 159–161, 303–304 | rewritten: shorter, page numbers unclear |
| A70 | 2023 financial | 3103/126 | 189 | 17 / 8 | -591,600 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A71 | 2023 financial | 3103/126 | 189 | 17 / 9 | -602,400 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A72 | 2023 financial | 3103/126 | 189 | 17 / 10 | -613,500 → 0 | b | P23 360, 100, 178, 188 | rewritten: shorter, page numbers unclear |
| A73 | 2023 financial | 3103/126 | 189 | 29 / 6 | 80,000 → 0 | b, c | P23 33, 360–361, 100–101, 178–179; P24 159–161, 303–304 | rewritten: did not say 8101 contains it |
| A74 | 2023 financial | 3103/126 | 189 | 29 / 7 | 400,000 → 0 | b | P23 360, 178–179, 3 | rewritten: cited a page without a commitment column |
| A75 | 2023 financial | 3103/126 | 189 | 29 / 8 | 117,000 → 0 | b | P23 33, 360–361, 100–101, 178–179 | rewritten: did not say 8101 contains it |
| A76 | 2023 financial | 3103/126 | 189 | 29 / 9 | 469,000 → 0 | b | P23 33, 360–361, 100–101, 178–179 | rewritten: did not say 8101 contains it |
| A77 | 2023 financial | 3103/126 | 189 | 29 / 10 | 71,000 → 0 | b | P23 33, 360–361, 100–101, 178–179 | rewritten: did not say 8101 contains it |
| A78 | 2023 financial | 3103/126 | 190 | 34 / 6 | 80,000 → 0 | b, c | P23 33, 360–361, 100–101, 178–179; P24 159–161, 303–304 | rewritten: did not say 8101 contains it |
| A79 | 2023 financial | 3103/126 | 190 | 34 / 7 | 400,000 → 0 | b | P23 361, 178–179, 3 | rewritten: cited a page without a commitment column |
| A80 | 2023 financial | 3103/126 | 190 | 34 / 8 | 117,000 → 0 | b | P23 33, 360–361, 100–101, 178–179 | rewritten: did not say 8101 contains it |
| A81 | 2023 financial | 3103/126 | 190 | 34 / 9 | 469,000 → 0 | b | P23 33, 360–361, 100–101, 178–179 | rewritten: did not say 8101 contains it |
| A82 | 2023 financial | 3103/126 | 190 | 34 / 10 | 71,000 → 0 | b | P23 33, 360–361, 100–101, 178–179 | rewritten: did not say 8101 contains it |
| A83 | 2023 financial | 3103/126 | 190 | 35 / 6 | -80,000 → 0 | b, c | P23 33, 360–361, 100–101, 178–179; P24 159–161, 303–304 | rewritten: did not say 8101 contains it |
| A84 | 2023 financial | 3103/126 | 190 | 35 / 7 | -400,000 → 0 | b | P23 361, 178–179, 3 | rewritten: cited a page without a commitment column |
| A85 | 2023 financial | 3103/126 | 190 | 35 / 8 | -117,000 → 0 | b | P23 33, 360–361, 100–101, 178–179 | rewritten: did not say 8101 contains it |
| A86 | 2023 financial | 3103/126 | 190 | 35 / 9 | -469,000 → 0 | b | P23 33, 360–361, 100–101, 178–179 | rewritten: did not say 8101 contains it |
| A87 | 2023 financial | 3103/126 | 190 | 35 / 10 | -71,000 → 0 | b | P23 33, 360–361, 100–101, 178–179 | rewritten: did not say 8101 contains it |
| A88 | 2023 financial | 3103/126 | 190 | 36 / 6 | -655,000 → 0 | b, c | P23 33, 360–361, 100–101, 178–179; P24 159–161, 303–304 | rewritten: did not say 8101 contains it |
| A89 | 2023 financial | 3103/126 | 190 | 36 / 7 | -400,000 → 0 | b | P23 361, 178–179, 3 | rewritten: cited a page without a commitment column |
| A90 | 2023 financial | 3103/126 | 190 | 36 / 8 | -708,600 → 0 | b | P23 33, 360–361, 100–101, 178–179 | rewritten: did not say 8101 contains it |
| A91 | 2023 financial | 3103/126 | 190 | 36 / 9 | -1,071,400 → 0 | b | P23 33, 360–361, 100–101, 178–179 | rewritten: did not say 8101 contains it |
| A92 | 2023 financial | 3103/126 | 190 | 36 / 10 | -684,500 → 0 | b | P23 33, 360–361, 100–101, 178–179 | rewritten: did not say 8101 contains it |
| A93 | 2024 result | whole budget | 85 | 5 / 6 | 2,079,100 → 2,029,100 | b, c | P24 92–315; P25 94; JA24 75 | rewritten: named an error, is a second set of figures |
| A94 | 2024 result | whole budget | 85 | 10 / 6 | 27,211,900 → 27,161,900 | b, c | P24 92–315; P25 94; JA24 75 | rewritten: named an error, is a second set of figures |
| A95 | 2024 result | whole budget | 85 | 13 / 6 | 5,672,300 → 5,622,300 | b, c | P24 92–315; P25 96 | rewritten: named an error, is a second set of figures |
| A96 | 2024 result | whole budget | 85 | 17 / 6 | 30,201,800 → 30,151,800 | b, c | P24 92–315; P25 94; JA24 75 less JA23 74 | rewritten: named an error, is a second set of figures |
| A97 | 2024 result | whole budget | 85 | 5 / 7 | 2,053,800 → 2,003,800 | b | P24 92–315 | rewritten: named an error, is a second set of figures |
| A98 | 2024 result | whole budget | 85 | 10 / 7 | 26,968,200 → 26,918,200 | b | P24 92–315 | rewritten: named an error, is a second set of figures |
| A99 | 2024 result | whole budget | 85 | 13 / 7 | 5,583,300 → 5,533,300 | b | P24 92–315 | rewritten: named an error, is a second set of figures |
| A100 | 2024 result | whole budget | 85 | 17 / 7 | 29,970,300 → 29,920,300 | b | P24 92–315 | rewritten: named an error, is a second set of figures |
| A101 | 2024 result | whole budget | 85 | 5 / 8 | 2,184,300 → 2,134,300 | b | P24 92–315 | rewritten: named an error, is a second set of figures |
| A102 | 2024 result | whole budget | 85 | 10 / 8 | 23,063,000 → 23,013,000 | b | P24 92–315 | rewritten: named an error, is a second set of figures |
| A103 | 2024 result | whole budget | 85 | 13 / 8 | 5,804,500 → 5,754,500 | b | P24 92–315 | rewritten: named an error, is a second set of figures |
| A104 | 2024 result | whole budget | 85 | 17 / 8 | 26,003,800 → 25,953,800 | b | P24 92–315 | rewritten: named an error, is a second set of figures |
| A105 | 2024 result | whole budget | 85 | 5 / 9 | 2,214,400 → 2,164,400 | b | P24 92–315 | rewritten: named an error, is a second set of figures |
| A106 | 2024 result | whole budget | 85 | 10 / 9 | 23,565,200 → 23,515,200 | b | P24 92–315 | rewritten: named an error, is a second set of figures |
| A107 | 2024 result | whole budget | 85 | 13 / 9 | 5,883,200 → 5,833,200 | b | P24 92–315 | rewritten: named an error, is a second set of figures |
| A108 | 2024 result | whole budget | 85 | 17 / 9 | 26,437,700 → 26,387,700 | b | P24 92–315 | rewritten: named an error, is a second set of figures |
| A109 | 2024 financial | 3 | 151 | 12 / 6 | 1,762,200 → 1,752,200 | b, c | P24 150, 87–88; P25 204–205 | kept |
| A110 | 2024 financial | 3 | 151 | 16 / 6 | 12,043,600 → 12,033,600 | b, c | P24 150, 87–88; P25 204–205 | kept |
| A111 | 2024 financial | 3 | 151 | 17 / 6 | -6,699,600 → -6,689,600 | b, c | P24 150, 87–88; P25 204–205 | kept |
| A112 | 2024 financial | 3 | 152 | 36 / 6 | -7,121,000 → -7,111,000 | b, c | P24 150, 87–88; P25 204–205 | kept |
| A113 | 2024 financial | 3 | 151 | 12 / 8 | 1,944,500 → 1,934,500 | b | P24 150, 87–88 | kept |
| A114 | 2024 financial | 3 | 151 | 16 / 8 | 12,533,700 → 12,523,700 | b | P24 150, 87–88 | kept |
| A115 | 2024 financial | 3 | 151 | 17 / 8 | -7,001,400 → -6,991,400 | b | P24 150, 87–88 | kept |
| A116 | 2024 financial | 3 | 152 | 36 / 8 | -7,038,400 → -7,028,400 | b | P24 150, 87–88 | kept |
| A117 | 2024 financial | 3 | 151 | 12 / 9 | 2,088,400 → 2,078,400 | b | P24 150, 87–88 | kept |
| A118 | 2024 financial | 3 | 151 | 16 / 9 | 8,272,000 → 8,262,000 | b | P24 150, 87–88 | kept |
| A119 | 2024 financial | 3 | 151 | 17 / 9 | -7,290,300 → -7,280,300 | b | P24 150, 87–88 | kept |
| A120 | 2024 financial | 3 | 152 | 36 / 9 | -7,332,300 → -7,322,300 | b | P24 150, 87–88 | kept |
| A121 | 2024 financial | 3 | 151 | 12 / 10 | 2,120,500 → 2,110,500 | b | P24 150, 87–88 | kept |
| A122 | 2024 financial | 3 | 151 | 16 / 10 | 8,524,500 → 8,514,500 | b | P24 150, 87–88 | kept |
| A123 | 2024 financial | 3 | 151 | 17 / 10 | -7,508,300 → -7,498,300 | b | P24 150, 87–88 | kept |
| A124 | 2024 financial | 3 | 152 | 36 / 10 | -7,550,300 → -7,540,300 | b | P24 150, 87–88 | kept |
| A125 | 2024 financial | 3303 | 186 | 12 / 6 | 444,400 → 434,400 | b, c | P24 185, 87–88; P25 226–227 | kept |
| A126 | 2024 financial | 3303 | 186 | 16 / 6 | 922,400 → 912,400 | b, c | P24 185, 87–88; P25 226–227 | kept |
| A127 | 2024 financial | 3303 | 186 | 17 / 6 | -808,800 → -798,800 | b, c | P24 185, 87–88; P25 226–227 | kept |
| A128 | 2024 financial | 3303 | 187 | 36 / 6 | -985,000 → -975,000 | b, c | P24 185, 87–88; P25 226–227 | kept |
| A129 | 2024 financial | 3303 | 186 | 12 / 8 | 419,800 → 409,800 | b | P24 185, 87–88 | kept |
| A130 | 2024 financial | 3303 | 186 | 16 / 8 | 909,100 → 899,100 | b | P24 185, 87–88 | kept |
| A131 | 2024 financial | 3303 | 186 | 17 / 8 | -794,300 → -784,300 | b | P24 185, 87–88 | kept |
| A132 | 2024 financial | 3303 | 187 | 36 / 8 | -808,800 → -798,800 | b | P24 185, 87–88 | kept |
| A133 | 2024 financial | 3303 | 186 | 12 / 9 | 542,700 → 532,700 | b | P24 185, 87–88 | kept |
| A134 | 2024 financial | 3303 | 186 | 16 / 9 | 1,044,000 → 1,034,000 | b | P24 185, 87–88 | kept |
| A135 | 2024 financial | 3303 | 186 | 17 / 9 | -927,500 → -917,500 | b | P24 185, 87–88 | kept |
| A136 | 2024 financial | 3303 | 187 | 36 / 9 | -942,000 → -932,000 | b | P24 185, 87–88 | kept |
| A137 | 2024 financial | 3303 | 186 | 12 / 10 | 553,400 → 543,400 | b | P24 185, 87–88 | kept |
| A138 | 2024 financial | 3303 | 186 | 16 / 10 | 1,067,000 → 1,057,000 | b | P24 185, 87–88 | kept |
| A139 | 2024 financial | 3303 | 186 | 17 / 10 | -948,400 → -938,400 | b | P24 185, 87–88 | kept |
| A140 | 2024 financial | 3303 | 187 | 36 / 10 | -962,900 → -952,900 | b | P24 185, 87–88 | kept |

| # | Entry | Page | Verdict | Proof | Text |
|---|---|---|---|---|---|
| R1 | refile 2022, to 1.2.2 | 105 | right | b: P22 106–107, 80 | kept |
| R2 | refile 2022, to 5.4.6 | 230 | right | b, c: P22 231–232, 82; P21 162 | kept |
| R3 | refile 2022, to 5.7.3 | 236 | right | b: P22 237–238, 82 | kept |
| H1 | hold-back 2025, 3103 | 179, 210–211 | right | b, c: P25 94, 96, 77, 81; P26 82, 86 | kept |
| H2 | hold-back 2025, 3104 | 180, 212–213 | right | b, c: P25 94, 96, 78, 81; P26 83, 86 | kept |
| G1 | code 2024, unit 8 | 302 | right | b, c: P24 78, 305; P23 359, 363 | kept |
| G2 | code 2025, unit 8101 | 375 | right | b, c: P25 92; P24 302 | kept |
| G3 | code 2026, unit 810101 | 567 | right | b, c: P26 26, 28, 94–95; P25 375 | kept |
| S1 | supplement 2026, result | S26 45 | right | b, c: P26 69, 567 | kept |
| S2 | supplement 2026, financial | S26 92–93 | right | b, c: P26 69, 570–571 | kept |
| T1 | column 2022 in plan 2025 | 28 | right | c: JA22 92, 97 | rewritten: claimed all figures |
| T2 | column 2024 in supplement 2026 | S26 12 | right | c: P25 28, P26 29, JA24 77, 83 | kept in substance, simpler |
| T3 | levy 2019 in plan 2020 | 12 | right, no error of the plan | c: JA19 100, P21 298, P23 24 | rewritten |
| T4 | levy 2019 in plan 2021 | 15 | right, no error of the plan | c: JA19 100, P21 298, P23 24 | rewritten |
| C1 | group `plan-2024-overall-50000` | 85 | figure right, name wrong | see above | rewritten |
| C2 | group `plan-2024-sb3-10000` | 151, 186 | figure right, name wrong | see above | rewritten |
| C3 | group `plan-2023-pg126-retired` | 189 | right, incomplete | see above | rewritten |
| C4 | group `plan-2022-sb3-4000` | 155 | right | see above | kept, sources added |
| C5 | group `plan-2020-pg511-internal-swap` | 257 | right | see above | one phrase clearer |
| C6 | group `plan-2020-pg612-income-swap` | 300 | right | see above | names the fees |
| C7 | group `plan-2020-financial-sign` | 94 | right | see above | kept, sources added |
| C8 | group `plan-2020-pg611-interest` | 297 | right | see above | kept |
