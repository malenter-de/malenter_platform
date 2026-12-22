# Proof-reading of the corrections, 2026-12-22

Claude Sonnet 5.6, an AI model, read every entry of
`instances/malente/corrections.toml` against the original documents, by
Kyell's order. **No person has checked the entries or this report.**

## Result

- **No entry is wrong or unproven.** No value, unit, code or pairing was
  changed and none was turned into a hold-back.
- Every visible text (`note`, `note_en`, the hold-back `reason`) was
  rewritten in plain language. The three `[[assign]]` entries have only an
  English `note_en`, which no portal page shows.
- No narrower entry would do: each `[[amend]]` names one cell, each
  `[[refile]]` one table, and each hold-back the two statements of one budget
  group, both of which print the whole budget.
- ¹ One page reference was wrong: both hold-backs cited the plan 2025's
  overviews on pages 77 and 80. The rows are on pages 77–78 and 81; page 80
  stops before them. The comments above the entries had the same error and
  also named pages 82 and 86 of the plan 2026 for 82–83 and 86.
- One comment claimed more than the documents print: the annual accounts 2024
  confirm rows 5 and 10 of the overall result plan, not row 17.
- "Internal building rent", which the old notes stated as the cause of the
  2024 differences, is printed nowhere in the plan. The notes no longer say it;
  the comment calls it a reading.

## How

Each page an entry names was rendered with `pdftoppm` and read as a picture.
Sums over many partial plans (² and ³) were computed from the released data
2026-12-21.4, not added up page by page: the loader reads each of those tables
with its printed totals checked. The 2022 sum was also read by eye on the
twelve pages that print a non-zero row 25.

Not re-checked by eye: that the 2026 supplement's changes over all partial
plans add up to its overall plan (claimed in the two `[[supplement_unit]]`
reasons for every row). The integration test `test_supplement_2026.py` covers
it. That test and the two others that read the original documents with these
corrections applied passed on 2026-12-22 (`BUDGET_PDF_ARCHIVE` set to the
archive of 2026-12-16).

² All leaf partial result plans of the plan 2024 add up to the corrected
value of rows 5, 10, 13 and 17 in each column 2024 to 2027 (the two finance
products without a table of their own through Sachbereich 9's).

³ After the amendments, row 12 of the partial financial plan equals row 13 of
the partial result plan in all 58 units that print both (52 budget groups, 6 departments), in every
column 2024 to 2027. Before them only budget group 3303 and Sachbereich 3
differed. For 2025 to 2027 this is the only evidence: no later document
repeats those planning years.

⁴ An assignment is a classification, not a printed figure. Each unit also
holds civil protection (1.2.8), which therefore counts under fire protection:
0.15 percent of the 2024 budget and 1.3 percent of 2026's; the plan 2025 does
not print the share.

## Entries

Pages are pages of the PDF file. P20 to P26 are the budget plans, S26 the
first part of the 1st supplementary budget 2026, JA24 the annual accounts
2024. *reworded*: the entry and its values are confirmed, its text was
rewritten. No entry is *confirmed* with its text untouched, *changed* or
*held back*, and none went unchecked.

| Id | Entry | Page looked at | Verdict | Evidence pages |
|---|---|---|---|---|
| H1 | 2025, budget group 3103, both statements held back | P25 179, 210, 211 | reworded ¹ | P25 77, 81, 176; P26 82, 86; P25 375 |
| H2 | 2025, budget group 3104, both statements held back | P25 180, 212, 213 | reworded ¹ | P25 78, 81, 176; P26 83, 86; P25 375 |
| R1 | 2022, result table to Produktgruppe 122 | P22 105 | reworded | P22 80, 99, 102, 106–107 |
| R2 | 2022, result table to Produktgruppe 546 | P22 230 | reworded | P22 82, 155, 227, 231 |
| R3 | 2022, result table to Produktgruppe 573 | P22 236 | reworded | P22 82, 155, 227, 237 |
| A01 | 2022 result, 3, row 25 col 5: 215,700 → 219,700 | P22 155 | reworded | P22 91, 99, 119, 242; leaf plans 161, 164, 170, 176, 203, 212, 215, 224, 227, 230, 233, 236 |
| A02 | 2022 result, 3, row 26 col 5: -6,663,950 → -6,667,950 | P22 155 | reworded | P22 91, 99, 119, 242; leaf plans 161, 164, 170, 176, 203, 212, 215, 224, 227, 230, 233, 236; 80 |
| A03 | 2022 result, 3, row 25 col 6: 215,700 → 219,700 | P22 155 | reworded | P22 91, 99, 119, 242; leaf plans 161, 164, 170, 176, 203, 212, 215, 224, 227, 230, 233, 236 |
| A04 | 2022 result, 3, row 26 col 6: -6,997,200 → -7,001,200 | P22 155 | reworded | P22 91, 99, 119, 242; leaf plans 161, 164, 170, 176, 203, 212, 215, 224, 227, 230, 233, 236 |
| A05 | 2022 result, 3, row 25 col 7: 215,700 → 219,700 | P22 155 | reworded | P22 91, 99, 119, 242; leaf plans 161, 164, 170, 176, 203, 212, 215, 224, 227, 230, 233, 236 |
| A06 | 2022 result, 3, row 26 col 7: -6,715,400 → -6,719,400 | P22 155 | reworded | P22 91, 99, 119, 242; leaf plans 161, 164, 170, 176, 203, 212, 215, 224, 227, 230, 233, 236 |
| A07 | 2022 result, 3, row 25 col 8: 215,700 → 219,700 | P22 155 | reworded | P22 91, 99, 119, 242; leaf plans 161, 164, 170, 176, 203, 212, 215, 224, 227, 230, 233, 236 |
| A08 | 2022 result, 3, row 26 col 8: -6,727,300 → -6,731,300 | P22 155 | reworded | P22 91, 99, 119, 242; leaf plans 161, 164, 170, 176, 203, 212, 215, 224, 227, 230, 233, 236 |
| A09 | 2022 result, 3, row 25 col 9: 215,700 → 219,700 | P22 155 | reworded | P22 91, 99, 119, 242; leaf plans 161, 164, 170, 176, 203, 212, 215, 224, 227, 230, 233, 236 |
| A10 | 2022 result, 3, row 26 col 9: -6,340,700 → -6,344,700 | P22 155 | reworded | P22 91, 99, 119, 242; leaf plans 161, 164, 170, 176, 203, 212, 215, 224, 227, 230, 233, 236 |
| A11 | 2020 result, 546, row 24 col 6: -300 → 0 | P20 235 | reworded | P21 162 |
| A12 | 2020 result, 611, row 21 col 5: 0 → 5,000 | P20 297 | reworded | P20 296, 297 |
| A13 | 2020 result, 611, row 21 col 6: 0 → 5,000 | P20 297 | reworded | P20 296, 297; P21 298 |
| A14 | 2020 result, 611, row 21 col 7: 0 → 5,000 | P20 297 | reworded | P20 296, 297 |
| A15 | 2020 result, 611, row 21 col 8: 0 → 5,000 | P20 297 | reworded | P20 296, 297 |
| A16 | 2020 result, 611, row 21 col 9: 0 → 5,000 | P20 297 | reworded | P20 296, 297 |
| A17 | 2020 result, 612, row 1 col 5: 2,500 → 0 | P20 300 | reworded | P20 301 |
| A18 | 2020 result, 612, row 7 col 5: 0 → 2,500 | P20 300 | reworded | P20 301 |
| A19 | 2020 result, 612, row 1 col 6: 1,000 → 0 | P20 300 | reworded | P20 301; P21 299 |
| A20 | 2020 result, 612, row 7 col 6: 0 → 1,000 | P20 300 | reworded | P20 301; P21 299 |
| A21 | 2020 result, 612, row 1 col 7: 2,500 → 0 | P20 300 | reworded | P20 301 |
| A22 | 2020 result, 612, row 7 col 7: 0 → 2,500 | P20 300 | reworded | P20 301 |
| A23 | 2020 result, 612, row 1 col 8: 2,500 → 0 | P20 300 | reworded | P20 301 |
| A24 | 2020 result, 612, row 7 col 8: 0 → 2,500 | P20 300 | reworded | P20 301 |
| A25 | 2020 result, 612, row 1 col 9: 2,500 → 0 | P20 300 | reworded | P20 301 |
| A26 | 2020 result, 612, row 7 col 9: 0 → 2,500 | P20 300 | reworded | P20 301 |
| A27 | 2020 financial, 612, row 44 col 7: 19,785,000 → 0 | P20 303 | reworded | P20 94, 301, 302 |
| A28 | 2020 financial, whole budget, row 45 col 6: blank → -1,759,218 | P20 95 | reworded | P20 95 (rows 44, 48) |
| A29 | 2020 financial, whole budget, row 35 col 7: 19,785,000 → -19,785,000 | P20 94 | reworded | P20 94 |
| A30 | 2020 financial, whole budget, row 36 col 7: 19,785,000 → -19,785,000 | P20 95 | reworded | P20 93–95 |
| A31 | 2020 financial, whole budget, row 44 col 7: 19,785,000 → -19,785,000 | P20 95 | reworded | P20 93–95 |
| A32 | 2020 financial, whole budget, row 48 col 7: 19,785,000 → -19,785,000 | P20 95 | reworded | P20 93–95 |
| A33 | 2024 result, whole budget, row 5 col 6: 2,079,100 → 2,029,100 | P24 85 | reworded | partial-plan sum ²; P24 65–67, 95, 185, 272, 302; P25 94; JA24 75 |
| A34 | 2024 result, whole budget, row 10 col 6: 27,211,900 → 27,161,900 | P24 85 | reworded | partial-plan sum ²; P24 65–67, 95, 185, 272, 302; P25 94; JA24 75, 46; P24 3 |
| A35 | 2024 result, whole budget, row 13 col 6: 5,672,300 → 5,622,300 | P24 85 | reworded | partial-plan sum ²; P24 65–67, 95, 185, 272, 302 |
| A36 | 2024 result, whole budget, row 17 col 6: 30,201,800 → 30,151,800 | P24 85 | reworded | partial-plan sum ²; P24 65–67, 95, 185, 272, 302; P25 94; P24 3 |
| A37 | 2024 result, whole budget, row 5 col 7: 2,053,800 → 2,003,800 | P24 85 | reworded | partial-plan sum ² |
| A38 | 2024 result, whole budget, row 10 col 7: 26,968,200 → 26,918,200 | P24 85 | reworded | partial-plan sum ² |
| A39 | 2024 result, whole budget, row 13 col 7: 5,583,300 → 5,533,300 | P24 85 | reworded | partial-plan sum ² |
| A40 | 2024 result, whole budget, row 17 col 7: 29,970,300 → 29,920,300 | P24 85 | reworded | partial-plan sum ² |
| A41 | 2024 result, whole budget, row 5 col 8: 2,184,300 → 2,134,300 | P24 85 | reworded | partial-plan sum ² |
| A42 | 2024 result, whole budget, row 10 col 8: 23,063,000 → 23,013,000 | P24 85 | reworded | partial-plan sum ² |
| A43 | 2024 result, whole budget, row 13 col 8: 5,804,500 → 5,754,500 | P24 85 | reworded | partial-plan sum ² |
| A44 | 2024 result, whole budget, row 17 col 8: 26,003,800 → 25,953,800 | P24 85 | reworded | partial-plan sum ² |
| A45 | 2024 result, whole budget, row 5 col 9: 2,214,400 → 2,164,400 | P24 85 | reworded | partial-plan sum ² |
| A46 | 2024 result, whole budget, row 10 col 9: 23,565,200 → 23,515,200 | P24 85 | reworded | partial-plan sum ² |
| A47 | 2024 result, whole budget, row 13 col 9: 5,883,200 → 5,833,200 | P24 85 | reworded | partial-plan sum ² |
| A48 | 2024 result, whole budget, row 17 col 9: 26,437,700 → 26,387,700 | P24 85 | reworded | partial-plan sum ² |
| A49 | 2024 financial, 3, row 12 col 6: 1,762,200 → 1,752,200 | P24 151 | reworded | P24 150; P25 204, 205; row 12 = result row 13 in all budget units ³ |
| A50 | 2024 financial, 3, row 16 col 6: 12,043,600 → 12,033,600 | P24 151 | reworded | P24 150; P25 204, 205; row 12 = result row 13 in all budget units ³ |
| A51 | 2024 financial, 3, row 17 col 6: -6,699,600 → -6,689,600 | P24 151 | reworded | P24 150; P25 204, 205; row 12 = result row 13 in all budget units ³ |
| A52 | 2024 financial, 3, row 36 col 6: -7,121,000 → -7,111,000 | P24 152 | reworded | P24 150; P25 204, 205; row 12 = result row 13 in all budget units ³ |
| A53 | 2024 financial, 3, row 12 col 8: 1,944,500 → 1,934,500 | P24 151 | reworded | P24 150; row 12 = result row 13 in all budget units ³ |
| A54 | 2024 financial, 3, row 16 col 8: 12,533,700 → 12,523,700 | P24 151 | reworded | P24 150; row 12 = result row 13 in all budget units ³ |
| A55 | 2024 financial, 3, row 17 col 8: -7,001,400 → -6,991,400 | P24 151 | reworded | P24 150; row 12 = result row 13 in all budget units ³ |
| A56 | 2024 financial, 3, row 36 col 8: -7,038,400 → -7,028,400 | P24 152 | reworded | P24 150; row 12 = result row 13 in all budget units ³ |
| A57 | 2024 financial, 3, row 12 col 9: 2,088,400 → 2,078,400 | P24 151 | reworded | P24 150; row 12 = result row 13 in all budget units ³ |
| A58 | 2024 financial, 3, row 16 col 9: 8,272,000 → 8,262,000 | P24 151 | reworded | P24 150; row 12 = result row 13 in all budget units ³ |
| A59 | 2024 financial, 3, row 17 col 9: -7,290,300 → -7,280,300 | P24 151 | reworded | P24 150; row 12 = result row 13 in all budget units ³ |
| A60 | 2024 financial, 3, row 36 col 9: -7,332,300 → -7,322,300 | P24 152 | reworded | P24 150; row 12 = result row 13 in all budget units ³ |
| A61 | 2024 financial, 3, row 12 col 10: 2,120,500 → 2,110,500 | P24 151 | reworded | P24 150; row 12 = result row 13 in all budget units ³ |
| A62 | 2024 financial, 3, row 16 col 10: 8,524,500 → 8,514,500 | P24 151 | reworded | P24 150; row 12 = result row 13 in all budget units ³ |
| A63 | 2024 financial, 3, row 17 col 10: -7,508,300 → -7,498,300 | P24 151 | reworded | P24 150; row 12 = result row 13 in all budget units ³ |
| A64 | 2024 financial, 3, row 36 col 10: -7,550,300 → -7,540,300 | P24 152 | reworded | P24 150; row 12 = result row 13 in all budget units ³ |
| A65 | 2024 financial, 3303, row 12 col 6: 444,400 → 434,400 | P24 186 | reworded | P24 185; P25 226, 227; row 12 = result row 13 in all budget units ³ |
| A66 | 2024 financial, 3303, row 16 col 6: 922,400 → 912,400 | P24 186 | reworded | P24 185; P25 226, 227; row 12 = result row 13 in all budget units ³ |
| A67 | 2024 financial, 3303, row 17 col 6: -808,800 → -798,800 | P24 186 | reworded | P24 185; P25 226, 227; row 12 = result row 13 in all budget units ³ |
| A68 | 2024 financial, 3303, row 36 col 6: -985,000 → -975,000 | P24 187 | reworded | P24 185; P25 226, 227; row 12 = result row 13 in all budget units ³ |
| A69 | 2024 financial, 3303, row 12 col 8: 419,800 → 409,800 | P24 186 | reworded | P24 185; row 12 = result row 13 in all budget units ³ |
| A70 | 2024 financial, 3303, row 16 col 8: 909,100 → 899,100 | P24 186 | reworded | P24 185; row 12 = result row 13 in all budget units ³ |
| A71 | 2024 financial, 3303, row 17 col 8: -794,300 → -784,300 | P24 186 | reworded | P24 185; row 12 = result row 13 in all budget units ³ |
| A72 | 2024 financial, 3303, row 36 col 8: -808,800 → -798,800 | P24 187 | reworded | P24 185; row 12 = result row 13 in all budget units ³ |
| A73 | 2024 financial, 3303, row 12 col 9: 542,700 → 532,700 | P24 186 | reworded | P24 185; row 12 = result row 13 in all budget units ³ |
| A74 | 2024 financial, 3303, row 16 col 9: 1,044,000 → 1,034,000 | P24 186 | reworded | P24 185; row 12 = result row 13 in all budget units ³ |
| A75 | 2024 financial, 3303, row 17 col 9: -927,500 → -917,500 | P24 186 | reworded | P24 185; row 12 = result row 13 in all budget units ³ |
| A76 | 2024 financial, 3303, row 36 col 9: -942,000 → -932,000 | P24 187 | reworded | P24 185; row 12 = result row 13 in all budget units ³ |
| A77 | 2024 financial, 3303, row 12 col 10: 553,400 → 543,400 | P24 186 | reworded | P24 185; row 12 = result row 13 in all budget units ³ |
| A78 | 2024 financial, 3303, row 16 col 10: 1,067,000 → 1,057,000 | P24 186 | reworded | P24 185; row 12 = result row 13 in all budget units ³ |
| A79 | 2024 financial, 3303, row 17 col 10: -948,400 → -938,400 | P24 186 | reworded | P24 185; row 12 = result row 13 in all budget units ³ |
| A80 | 2024 financial, 3303, row 36 col 10: -962,900 → -952,900 | P24 187 | reworded | P24 185; row 12 = result row 13 in all budget units ³ |
| G1 | 2024, unit 8 → code 1.2.6.00 | P24 302–304 | reworded ⁴ | P24 78, 159, 305; P23 90, 359, 363 |
| G2 | 2025, unit 8101 → code 1.2.6.00 | P25 375, 378, 379 | reworded ⁴ | P24 302, 305; P25 37, 38, 92 |
| G3 | 2026, unit 810101 → code 1.2.6.00 | P26 567, 570, 571 | reworded ⁴ | P26 26, 28, 94, 95; P25 375; P24 78 |
| S1 | 2026 supplement 1, result, product 12600 → 810101 | S26 45 | reworded | P26 26, 28, 69, 567; S26 19, 26, 27 |
| S2 | 2026 supplement 1, financial, product 12600 → 810101 | S26 92, 93 | reworded | P26 69, 570, 571; S26 19, 29–31 |

## Found elsewhere, not corrected

None of these has an entry; each is for Kyell or a later package.

1. Plan 2024, overall **financial** plan (PDF page 87): rows 5 and 12 print
   the same 50,000 EUR too much (2,079,100 and 5,672,300 EUR in 2024), and
   the totals of rows 9 and 16 with them. The platform does not publish that
   table. The § 4 financial overviews (from page 68) carry the older state
   too, as the finding on the 50,000 EUR describes.
2. Plan 2024, budget bylaw (PDF page 3): its totals of income, expenses and
   payments are the higher ones. The result is unaffected.
3. Plan 2025, Sachbereich 3 (PDF page 176): the 2023 actual column of row 7
   prints 286,178 EUR, the sum of its partial plans is 278,920 EUR. Income and
   result differ by the same amount. Plan columns agree.
4. Plan 2025, Sonderbudget 8 (PDF pages 374 and 375): the 2023 actual column
   of income differs by 1,000 EUR between the department and budget group
   8101 (58,007 and 57,007 EUR).
5. Plan 2022, preliminary report (PDF page 80): Sachbereich 3 shows 1,600 EUR
   less deficit than its partial plan in 2022 to 2025, because the overview
   lists the mini pitch (4.2.4.30) under Sachbereich 4. Not an error in the
   figures.

## Everyday topics (`topics.toml`)

Every code and unit name reaches units of the topic it stands for, and no
word leads to an unrelated one. Nothing was changed, since each change would
change what a topic's total includes.

| Topic | Verdict | Remark |
|---|---|---|
| kinderbetreuung | right | "Tagespflege" reaches the daycare units; the plans show no spending of their own on day carers, and in German the word also means day care for the elderly. |
| schulen | right | "Sporthalle" reaches the two school sports halls, not the sports hall at Ringstraße (4.2.4). |
| feuerwehr | right, one gap | The fire water ponds (1.1.1.83 Löschteiche, 79,400 EUR in 2026) are not part of the topic. Worth adding. |
| baden-und-schwimmen | right | |
| tourismus-und-kur | right | "Kurabgabe" reaches the spa units; the levy itself is booked by the spa enterprise, not in the municipal budget. |
| steuern | right | |
| kreisumlage | right | "Amtsumlage" occurs only in the name of the shared account group; Malente pays none. |
| zinsen | right | |
| strassen | right | |
