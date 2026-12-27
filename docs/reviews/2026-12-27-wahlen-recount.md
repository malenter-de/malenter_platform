# Recount of the released election figures, 2026-12-27

**Result: no difference.** Every published count of the 25 elections in release
`2026-12-27.1` equals the official file it comes from, read a second time by a
program that shares no code with the readers.

| What was checked | Figures | Differences |
|---|---|---|
| Counts of the municipality and of every polling and postal district, against the originals | 10,547 | 0 |
| Percentages, recomputed from the published counts, those of the places included | 12,617 | 0 |
| Places plus shared postal districts, against the municipality | 937 | 0 |
| Figures the history, turnout and place answers repeat, against the election answers | 16,548 | 0 |

The program is `packages/wahlen/tests/system/recount.py`; how to run it stands in
[packages/wahlen/README.md](../../packages/wahlen/README.md), section "Recount".
This run took every district (`--districts 0`).

## Election by election

"Rows added" means that the file prints districts only and the recount added
them up; "printed total" means that it prints the municipality's total.

| Election | Municipality from | Figures | Districts in the file | Not compared |
|---|---|---|---|---|
| `bundestagswahl-2002` | rows added | 52 | 18 |  |
| `landtagswahl-2005` | rows added | 27 | 17 |  |
| `bundestagswahl-2005` | rows added | 50 | 18 |  |
| `gemeindewahl-2008` | printed total | 10 | 0 | polling cards (not printed); districts and places (municipality only) |
| `kreiswahl-2008` | rows added | 12 | 17 |  |
| `europawahl-2009` | rows added | 62 | 18 |  |
| `landtagswahl-2009` | rows added | 31 | 17 |  |
| `bundestagswahl-2009` | rows added | 54 | 18 |  |
| `landtagswahl-2012` | rows added | 23 | 16 | polling cards, invalid (not printed, not published); valid has no column |
| `kreiswahl-2013` | 2 rows added | 9 | 2 | polling cards, invalid (not printed); valid has no column; no places |
| `bundestagswahl-2013` | rows added | 60 | 17 |  |
| `europawahl-2014` | rows added | 54 | 17 |  |
| `buergermeisterwahl-2016` | rows added | 7 | 16 | polling cards, invalid (not printed); valid has no column |
| `landtagswahl-2017` | rows added | 60 | 17 |  |
| `bundestagswahl-2017` | rows added | 60 | 17 |  |
| `kreiswahl-2018` | rows added | 12 | 16 |  |
| `gemeindewahl-2018` | printed total and rows | 32 | 16 |  |
| `europawahl-2019` | rows added | 88 | 17 |  |
| `bundestagswahl-2021` | rows added | 76 | 18 |  |
| `buergermeisterwahl-2022` | printed total and rows | 12 | 16 | polling cards (not printed) |
| `landtagswahl-2022` | rows added | 35 | 16 |  |
| `kreiswahl-2023` | rows added | 11 | 16 |  |
| `gemeindewahl-2023` | rows added | 10 | 16 |  |
| `europawahl-2024` | rows added | 74 | 17 |  |
| `bundestagswahl-2025` | rows added | 62 | 17 |  |

## What it does not cover

- The changes against the previous election: our own calculation from counts
  that were recounted.
- Second sources, but for the printed table of the municipal election of 2018.
  The check `second_source` of the load compares them.
- Council members, coming elections and direct votes. They are entered by hand
  from the sources named beside them.
