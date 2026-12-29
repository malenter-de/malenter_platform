# Election results for Malente: sources, coverage, traps

> **Status:** research note, 2026-12-25 (portal status updated 2026-12-29).
> Two agents searched independently; the figures marked **read** were read
> from the publisher's file, and the ones the plan rests on were read a
> second time. The files are archived in the dataset catalogue
> (`~/code/infra/datasets`; which entry holds what: "The archive" below).
> The elections portal is built with 60 official elections (see "What is in
> the portal" below). What is made of it:
> [wahlen-portal.md](../ideas/wahlen-portal.md).

## In short

- **Official results per polling district exist for more than forty
  years:** every Bundestag election since 1983, every European election
  since 2009, every state election since 2005, the county elections of
  2008, 2018 and 2023, the municipal elections of 2018 and 2023, the
  mayoral elections of 2016 (first ballot, preliminary) and 2022.
- **For the whole municipality** the printed reports of the statistical
  office reach back to 1972 (Bundestag), 1974 (county), 1979 (state) and
  1984 (Europe). They are scans.
- **The weak spot is the municipal election itself.** Votes are online for
  2008, 2018 and 2023 only; before that the reports print seats, not
  votes, and for 2013 there is nothing but the list of those elected. The
  municipality is the only one who can close this.
- **There is no API.** The sources are files: CSV, XLSX, HTML and PDF.
- **No machine-readable outline of a polling district** was found for any
  year.

## What is in the portal

60 official elections are declared and loaded for Malente
(`instances/malente/elections/sources.toml`), with Germany comparison
totals for Bundestag 1980–2025 and Europe 2009–2024, kept copies of the
statistical office's older Schleswig-Holstein files (state 1996, 2000,
2012; county 2013, `channel = "mirror"`), 2024 Excel transcriptions of the
printed official county reports B VII 3/5 (1994, 1998, 2003,
`channel = "transcribed"`) held by GERDA (commit `5d042a48`), and visual
transcriptions of the printed official Schleswig-Holstein statistical
reports (1954–1999, `channel = "transcribed"`, 24 elections across 19 PDFs
archived in `STATISTISCHE_BIBLIOTHEK/WAHLBERICHTE_SH`, each checked
against its PDF SHA-256, column sums and printed percentages):

- **Bundestag:** all **15 elections from 1972 to 2025** (**1972 and 1976**
  municipality ballot-box totals without postal votes from printed reports
  `B_VII_1_5_1972.pdf` and `B_VII_1_5_1976.pdf`, no Germany comparison on
  file yet; 1980 municipality total with separate postal row; polling
  districts and all nine places from **1983**, with **1990** kept
  unresolved for places because its districts follow a different numbering
  order; first votes municipality-only in 1972, 1976, 1980, 1983, 1990,
  1994 and 1998, absent from the 1987 archive, per district from 2002).
- **European Parliament:** **8 elections, 1984 to 1999 and 2009 to 2024**
  (**1984, 1989, 1994 and 1999** from printed reports
  `B_VII_5_5_1984.pdf`–`B_VII_5_5_1999.pdf`, each combining the Table 6
  municipality ballot-box row with the Table 7 *amtsfreie Gemeinde* Malente
  total and postal-voter sub-row after proving `amtsfreie Gemeinde` identity
  from matching entitled voters and exact `ballot_box + postal = amt_total`
  sums, giving both `all` and `ballot_box` results with no Germany
  comparison on file yet; 2004 remains a documented gap because its archived
  report `~/datasets/STATISTIK_NORD/WAHLEN_SH/europa-2004/B_VII_5_5_04_S.pdf`
  is not transcribed or loaded yet; 2009 to 2024 per district).
- **State parliament (Landtag):** **13 elections: 1954 and 1979 to 2022**
  (**1954** from `1226-1-7-80-9-54.pdf` with postal status unstated;
  **1979 and 1983** ballot-box municipality totals without postal votes
  from `B_VII_2_5_1979.pdf` and `B_VII_2_5_1983.pdf`; **1987, 1988 and
  1992** municipality totals including postal votes from
  `B_VII_2_5_1987.pdf`–`B_VII_2_5_1992.pdf`; 1958–1975 remains a documented
  gap; 1996 to 2022 per district, 1996 single vote, 2000 and 2012 from
  GERDA kept copies, 2012 cross-checked district-by-district against Kreis
  Plön `ltw2012.js`; postal votes included per district in 1996, 2000,
  2005, 2009, 2012 and 2022, separate in 2017; in 2012 district 001 Nüchel
  has 28 postal ballots against 27 polling cards while Malente's 745 cards
  cover all 698 postal ballots, so Malente and all 9 places stay `all`
  while Nüchel's turnout alone is withheld with the reason shown on
  Nüchel's place page and its polling-card share published). All **13 state
  elections (1954, 1979–2022)** carry Schleswig-Holstein statewide reference
  totals, compared where both sides count the same way: not for 1954, where
  the report does not say whether Malente's row or the state's summary holds
  postal votes (`basis: unknown` on both), nor for 1979 and 1983, where Malente holds none (1954 and 1979–1992 from each printed
  report's own state summary table; **1979–1992** cross-checked party by
  party against the independent retrospective columns in the subsequent
  printed reports `B_VII_2_5_1983.pdf`–`B_VII_2_5_1996.pdf`, **1996–2017**
  against the Statistikamt Nord final reports `B_VII_2_5_05_S.pdf`,
  `B_VII_2_5_09_S.pdf`, and `LTW_2017_Endgueltiger_Bericht_INTERNET.pdf`;
  **1954** and **2022** report `not_compared` because no independent second
  printed report repeating the full party table is on file;
  single-vote 1954–1996 continues into the two-vote `second_vote` line per
  `B_VII_2_5_05_S.pdf` p. 5 & Table 1.2 p. 7).
- **County council (Kreistag):** **12 elections from 1974 to 2023**
  (**1974** from `B_VII_3_5_1974.pdf`, postal status unstated; **1978,
  1982, 1986 and 1990** including postal votes from
  `B_VII_3_5_1978.pdf`–`B_VII_3_5_1990.pdf`; 1994, 1998 and 2003
  municipality totals from 2024 Excel transcriptions of printed reports
  B VII 3/5 kept by GERDA, `channel = "transcribed"`, verified on
  Malente's row against the official scans, with 2003-template
  FDP/GRÜNE/PDS headers in 1998 restored from B VII 3/5 1998 T1 pp. 66–67;
  2008 to 2023 per district, 2013 from GERDA kept office file
  `channel = "mirror"` cross-checked against Kreis Ostholstein
  `KW2013/wahl.html`).
- **Municipal council (Gemeindevertretung):** **10 loaded elections**
  (**1974, 1978, 1982, 1986, 1990, 1994 and 1998** seats-only from printed
  reports `B_VII_3_5_1974.pdf`–`B_VII_3_5_1998_T2.pdf`, feeding the
  council history back to 1974 alongside 2003 and 2013 in `council.toml`;
  2008 total + seats; 2018 and 2023 per district + seats); vote counts for
  1974–2003 and 2013 remain documented gaps.
- **Mayor:** 2016 (first ballot, preliminary) and 2022 (final), per district.

Remaining historical gaps (named in `gaps.toml`): state elections 1958–1975
(reports not archived), European election 2004 (`B_VII_5_5_04_S.pdf` is
archived under `STATISTIK_NORD/WAHLEN_SH/europa-2004/` but not transcribed or
loaded yet), municipal council votes 1974–2003 and 2013, and Germany
comparison totals for Bundestag 1972/1976 and Europe 1984–1999.

## Coverage

Figures are **entitled / voters / valid**; for Bundestag and state
elections the second vote. *Finest area:* **D** polling district, **M**
municipality, **S** seats only. *Postal:* **own** counted in one or more
postal districts of their own, **in** counted inside the polling
districts, **out** missing from the municipality's row. *State:* **read**
as above; **mirror** the statistical office's file, found only in a
research project's repository (GERDA); **listed** the official volume is
online and was not opened for its figures.

### Bundestag

| Date | Finest | Postal | Primary source | State |
|---|---|---|---|---|
| 1972-11-19 | M | out | `{SB}/SHHeft_derivate_00007643/B_VII_1_5_1972.pdf` | transcribed 7,327 / 6,040 / 6,001 |
| 1976-10-03 | M | out | `{SB}/SHHeft_derivate_00007644/B_VII_1_5_1976.pdf` | transcribed 7,473 / 5,936 / 5,885 |
| 1980-10-05 | M | own (793) | `{BWL}/bd5c49db-8d83-463b-bab4-630b418b99cf/btw80_wbz.zip` | read 7,609 / 6,794 / 6,731 |
| 1983-03-06 | D (16) | own (790) | `{BWL}/8b384f87-bad0-4b99-a7a9-88af7f5f01d3/btw83_wbz.zip` | read 7,887 / 7,134 / 7,080 |
| 1987-01-25 | D (17) | own (749) | `{BWL}/7590fb53-3965-438b-a339-d63878bf0e64/btw87_wbz.zip` | read 8,175 / 7,019 / 6,940 |
| 1990-12-02 | D (17) | own (633) | `{BWL}/f57480e9-f383-4782-9488-fae3d206a84c/btw90_wbz.zip` | read 8,329 / 6,639 / 6,584 |
| 1994-10-16 | D (17) | own (1,035) | `{BWL}/538a1f46-4407-49b4-995b-02bd9e3a8399/btw94_wbz.zip` | read 8,473 / 6,904 / 6,833 |
| 1998-09-27 | D (17) | own (1,020) | `{BWL}/e2063bc8-4827-4826-a2db-a6cae5d9cf15/btw98_wbz.zip` | read 8,509 / 7,037 / 6,925 |
| 2002-09-22 | D (17) | own (1,061) | `{BWL}/16a4f1b0-fbd6-4c79-b5a6-b2792ba6df72/btw02_wbz.zip` | read 8,532 / 6,788 / 6,734 |
| 2005-09-18 | D (17) | own (1,074) | `{BWL}/3a8aa53f-53a1-4ad9-938f-0aa52c18863d/btw05_wbz.zip` | read 8,756 / 6,862 / 6,755 |
| 2009-09-27 | D (17) | own (1,064) | `{BWL}/159344fc-d466-4d34-b432-25d7891ab09f/btw09_wbz.zip` | read 8,929 / 6,520 / 6,367 |
| 2013-09-22 | D (16) | own (1,108) | `{BWL}/0ad35576-0c4b-4fa5-85f5-284618b8fa25/btw13_wbz.zip` | read 8,832 / 6,335 / 6,265 |
| 2017-09-24 | D (16) | own (1,415) | `{BWL}/a2eef6bd-0225-447c-9943-7af0f46c94d1/btw17_wbz.zip` | read 8,958 / 6,665 / 6,618 |
| 2021-09-26 | D (16) | two own (600 + 1,577) | `{BWL}/c2cd99e6-064e-4ebc-b634-f86b5c0e14b3/btw21_wbz.zip` | read 9,051 / 6,893 / 6,822 |
| 2025-02-23 | D (16) | own (2,007) | `{BWL}/e79a7bd3-0607-4e87-9752-8e601e299e00/btw25_wbz.zip` | read 8,990 / 7,341 / 7,299 |

First votes per district begin with 2002; for 1980, 1983, 1990, 1994 and
1998 the files give them per municipality only, and 1987 lacks first votes
in the official polling-district archive. Nothing was found for 1949 to 1969.
Second source for 2005 to 2021: `{SN}/Bundestagswahlen/<year>/`; for
2025: `{WSH}/btw25/ergebnis-download-bundestagswahl_2025_sh.csv`.

### European Parliament

| Date | Finest | Postal | Primary source | State |
|---|---|---|---|---|
| 1984-06-17 | M | own (364 via Amt) | `{SB}/SHHeft_derivate_00008010/B_VII_5_5_1984.pdf` | transcribed 7,967 / 4,854 / 4,792 |
| 1989-06-18 | M | own (482 via Amt) | `{SB}/SHHeft_derivate_00008009/B_VII_5_5_1989.pdf` | transcribed 8,168 / 5,230 / 5,174 |
| 1994-06-12 | M | own (462 via Amt) | `{SB}/SHHeft_derivate_00008008/B_VII_5_5_1994.pdf` | transcribed 8,422 / 5,668 / 5,516 |
| 1999-06-13 | M | own (397 via Amt) | `{SB}/SHHeft_derivate_00008007/B_VII_5_5_1999.pdf` | transcribed 8,508 / 3,662 / 3,619 |
| 2004-06-13 | M | out | `{SN}/Statistische_Berichte/B_VII_5/B_VII_5_5_04_S.pdf`, pp. 60, 154 | read 8,633 / 3,223 / 3,176 with postal votes (row of the Amt) |
| 2009-06-07 | D (17) | own (395) | `{BWL}/e35c7261-c670-4e74-a672-d5dbeafb8946/ew09_wbz.zip` | read 8,946 / 3,370 / 3,329 |
| 2014-05-25 | D (16) | own (602) | `{BWL}/82fe3e9b-79f4-4086-8a8f-5b47e71ed058/ew14_wbz.zip` | read 8,875 / 3,794 / 3,773 |
| 2019-05-26 | D (16) | own (1,037) | `{BWL}/3e04812d-44aa-4de0-a64a-ad474b13f9c9/ew19_wbz.zip` | read 9,010 / 5,130 / 5,088 |
| 2024-06-09 | D (16) | own (1,491) | `{BWL}/8d0e36e7-d9d2-400b-80f8-1e2005983971/ew24_wbz.zip` | read 9,221 / 5,806 / 5,771 |

Nothing was found for 1979.

### State parliament (Landtag)

| Date | Finest | Postal | Primary source | State |
|---|---|---|---|---|
| 1954-09-12 | M | not stated | `{SB}/SHHeft_derivate_00009938/1226-1-7-80-9-54.pdf` | transcribed 7,234 / 6,011 / 5,912 |
| 1979-04-29 | M | out | `{SB}/SHHeft_derivate_00008893/B_VII_2_5_1979.pdf` | transcribed 7,542 / 5,773 / 5,739 |
| 1983-03-13 | M | out | `{SB}/SHHeft_derivate_00008895/B_VII_2_5_1983.pdf` | transcribed 7,826 / 6,068 / 6,046 |
| 1987-09-13 | M | in | `{SB}/SHHeft_derivate_00008894/B_VII_2_5_1987.pdf` | transcribed 8,078 / 6,435 / 6,393 |
| 1988-05-08 | M | in | `{SB}/SHHeft_derivate_00008896/B_VII_2_5_1988.pdf` | transcribed 8,069 / 6,477 / 6,412 |
| 1992-04-05 | M | in | `{SB}/SHHeft_derivate_00008897/B_VII_2_5_1992.pdf` | transcribed 8,261 / 6,029 / 5,964 |
| 1996-03-24 | D (17) | in (667) | kept copy `{GH}/state_elections/raw/Landtagswahlen/Schleswig-Holstein/Schleswig-Holstein_1996_Landtagswahl_Infodat.xlsx` (verified against `B_VII_2_5_05_S.pdf` tab. 1.2 & `B_VII_2_5_1996.pdf`) | mirror 8,448 / 6,309 / 6,242 |
| 2000-02-27 | D (17) | in (688) | kept copy `{GH}/state_elections/raw/Landtagswahlen/Schleswig-Holstein/Schleswig-Holstein_2000_Landtagswahl.xls` (verified against `B_VII_2_5_05_S.pdf` tab. 1.2) | mirror 8,505 / 6,122 / 6,034 |
| 2005-02-20 | D (17) | in (630) | `https://www.statistik-nord.de/fileadmin/Dokumente/Landtagswahl_2005_in_Schleswig-Holstein_Ergebnisse_der_Wahlbezirke.xlsx` | read 8,661 / 5,797 / 5,717 |
| 2009-09-27 | D (17) | in (1,070) | `{SN}/Landtagswahlen/2009/DatenL2009Wb.xls` | read 8,901 / 6,530 / 6,370 |
| 2012-05-06 | D (16) | in (698) | kept copy `{GH}/state_elections/raw/Landtagswahlen/Schleswig-Holstein/Schleswig-Holstein_2012_Landtag.xls`; second source `{KP}/ltw2012.js` (equal in every district) | mirror 8,885 / 5,443 / 5,354 |
| 2017-05-07 | D (16) | own (1,010) | `{SN}/Landtagswahlen/2017/endg%C3%BCltig/LTW2017_e_Inter_Down_5.xlsx` | read 9,084 / 5,784 / 5,738 |
| 2022-05-08 | D (16) | in (1,607) | `{WSH}/ltw_2022/ergebnis-download.csv` | read 9,095 / 5,600 / 5,555 |

Before 2000 there was one vote. Nothing per municipality was found for
1947, 1950 and 1958 to 1975.

### County council (Kreistag)

| Date | Finest | Postal | Primary source | State |
|---|---|---|---|---|
| 1974-03-24 | M | not stated | `{SB}/SHHeft_derivate_00008820/B_VII_3_5_1974.pdf`, p. 44 | transcribed 7,324 / 5,985 / 5,882 |
| 1978-03-05 | M | in | `{SB}/SHHeft_derivate_00008821/B_VII_3_5_1978.pdf`, pp. 72–73 | transcribed 7,486 / 6,022 / 5,901 |
| 1982-03-07 | M | in | `{SB}/SHHeft_derivate_00008819/B_VII_3_5_1982.pdf`, pp. 72–73 | transcribed 7,724 / 6,030 / 5,912 |
| 1986-03-02 | M | in | `{SB}/SHHeft_derivate_00008818/B_VII_3_5_1986.pdf`, pp. 72–73 | transcribed 8,053 / 5,714 / 5,617 |
| 1990-03-25 | M | in | `{SB}/SHHeft_derivate_00008817/B_VII_3_5_1990.pdf`, pp. 88–89 (printed pp. 84–85) | transcribed 8,220 / 5,987 / 5,878 |
| 1994-03-20 | M | in (510) | 2024 report transcription `{GH}/municipal_elections/raw/schleswig_holstein/Originals/sh_1994.xlsx` (Malente verified against `{SB}/SHHeft_derivate_00008816/B_VII_3_5_1994.pdf`, pp. 84–85) | transcribed 8,376 / 5,969 / 5,861 |
| 1998-03-22 | M | in (523) | 2024 report transcription `{GH}/municipal_elections/raw/schleswig_holstein/Originals/sh_1998.xlsx` (2003 headings restored from `{SB}/SHHeft_derivate_00008814/B_VII_3_5_1998_T1.pdf`, pp. 66–67) | transcribed 8,700 / 5,530 / 5,416 |
| 2003-03-02 | M | in (508) | 2024 report transcription `{GH}/municipal_elections/raw/schleswig_holstein/Originals/sh_2003.xlsx` (verified against `{SB}/SHHeft_derivate_00008812/B_VII_3_-_5_2003_T1.pdf`, pp. 5, 66–67) | transcribed 8,757 / 4,779 / 4,721 |
| 2008-05-25 | D (17) | in (506) | `{SN}/Kommunalwahlen/2008/DatenK2008Wb.xls` | read 9,157 / 4,652 / 4,530 |
| 2013-05-26 | D (16) | in (628) | kept copy `{GH}/municipal_elections/raw/schleswig_holstein/Originals/sh_gemeindewahlen_2013.xlsx`; second source `{KOH}/KW2013/wahl.html` (equal on municipality total) | mirror 9,163 / 4,285 / 4,198 |
| 2018-05-06 | D (16) | in | `{SN}/Kommunalwahlen/2018/SH-WB-Kommunalwahl-2018-endgueltige-Ergebnisse_erg%C3%A4nzt.xlsx` | read 9,237 / 4,306 / 4,241 |
| 2023-05-14 | D (16) | in | `{WSH}/ergebnis-download-kreiswahl.csv` | read 9,280 / 4,161 / 4,086 |

### Municipal council (Gemeindevertretung)

| Date | Finest | Postal | Primary source | State |
|---|---|---|---|---|
| 1974-03-24 | S (23) | | `{SB}/SHHeft_derivate_00008820/B_VII_3_5_1974.pdf`, p. 44 | transcribed CDU 13, SPD 7, FDP 3 |
| 1978-03-05 | S (23) | | `{SB}/SHHeft_derivate_00008821/B_VII_3_5_1978.pdf`, pp. 72–73 | transcribed CDU 12, SPD 7, FDP 4 |
| 1982-03-07 | S (23) | | `{SB}/SHHeft_derivate_00008819/B_VII_3_5_1982.pdf`, pp. 72–73 | transcribed CDU 12, SPD 7, FDP 4 |
| 1986-03-02 | S (23) | | `{SB}/SHHeft_derivate_00008818/B_VII_3_5_1986.pdf`, pp. 72–73 | transcribed CDU 11, SPD 8, F.D.P. 3, GRUENE 1 |
| 1990-03-25 | S (19) | | `{SB}/SHHeft_derivate_00008817/B_VII_3_5_1990.pdf`, pp. 88–89 (printed pp. 84–85) | transcribed CDU 8, SPD 7, F.D.P. 2, GRUENE 1, WAEHLERGRUPP. 1 |
| 1994-03-20 | S (23) | | `{SB}/SHHeft_derivate_00008816/B_VII_3_5_1994.pdf`, p. 89 (printed p. 85) | transcribed CDU 9, SPD 8, WAEHLERGRUPPEN 3, GRUENE 2, F.D.P. 1 |
| 1998-03-22 | S (23) | | `{SB}/SHHeft_derivate_00008815/B_VII_3_5_1998_T2.pdf`, pp. 71–74 (printed pp. 58–61) | transcribed CDU 10, SPD 9, F.D.P. 2, Wählergruppen 2 |
| 2003-03-02 | S (23) | | `{SB}/SHHeft_derivate_00008813/B_VII_3_-_5_2003_T2.pdf`, pp. 58–61 | read CDU 13, SPD 6, FDP 2, voter groups 2 |
| 2008-05-25 | M | in | `{KOH}/GW2008/malente.htm` | read 9,134 / 4,644 / 4,548; 27 seats |
| 2013-05-26 | those elected | | archived notice of the municipality (`{IA}/20191122003241/https://www.malente.de/docs/bekanntmachung_gemeindewahlergebnis.pdf`) | seats only |
| 2018-05-06 | D (16) | in | archived table of the municipality (`{IA}/20220302054630/https://www.malente.de/docs/ergebniszusammenstellung_gemeindewahl_2018_001.pdf`); total `{SN}/Kommunalwahlen/2018/Endg%C3%BCltige_Ergebnisse_Gemeindewahlen_SH_2018.xlsx` | read 9,228 / 4,307 / 4,246 in both; 28 seats |
| 2023-05-14 | D (16) | in (1,160) | `{WSH}/grw/ergebnis-download-gemeindewahl.csv` | read 9,264 / 4,160 / 4,062; 25 seats |

### Elections of one person

| Date | Office | Finest | Source | State |
|---|---|---|---|---|
| 2022-05-08 | Mayor | D (16) | malente.de, `finales_ergebnis_der_bm-wahl_am_08.05.2022.pdf` | read 9,260 / 5,523 / 5,398; 3,239 to 2,159 votes |
| 2016-05-29 | Mayor, first ballot | D (16) | the municipality's own result server, gone, kept by the Internet Archive: `{IA}/20220308073026/https://wahlen.malente.de/bw2016.js?v=160531185331` | read 9,192 / 4,787 / 4,764; Rönck 2,304, Witt 952, Meyer 896, Salomon 612. Headed "Vorläufiges Endergebnis", state of 2016-05-31 |
| 2016-06-19 | Mayor, run-off | none | not on that server when it was archived | gap |
| 2008-05-25 | Mayor | share only | an archived page of the municipality: 66.84 % for the one elected | gap |
| 2006-11-05 | County administrator | county only | kreis-oh.de, official notice 335.3095 | no figure for Malente |

### Direct votes on a question

**Yes, there are some, but few.**

| Date | Vote | State |
|---|---|---|
| 2014-01-19 | Bürgerentscheid in Malente on the merger of the schools of Malente and Hutzfeld | the vote is known from local reports only; no official result found |
| 1997-11-30 | Volksentscheid in Schleswig-Holstein on the Buß- und Bettag | figures of the state and of each county: [Statistische Monatshefte 1/1998](https://www.statistischebibliothek.de/mir/receive/SHAusgabe_mods_00001986), p. 19; none per municipality found |
| 1998-09-27 | Volksentscheid in Schleswig-Holstein on the spelling reform, three options | figures of the state and of each county: [Statistische Monatshefte 11/12 1998](https://www.statistischebibliothek.de/mir/receive/SHAusgabe_mods_00002010), p. 240; none per municipality found |

Two Bürgerbegehren of Malente, on the sewage works (2006/07) and on the
sports hall (2024), were held inadmissible: petitions that never became a
vote. The federation and the European Union have held no referendum in
Malente. The rules of a Bürgerentscheid are in § 16g GO: the majority must
also be between 10 and 20 percent of those entitled, by the size of the
municipality ([the state's page](https://www.schleswig-holstein.de/DE/landesregierung/themen/inneres-sicherheit-verwaltung/kommunales/Kommunalrecht/_documents/buergerrechte.html), as of 2025-08-01).

### Address prefixes

| Prefix | Address |
|---|---|
| `{BWL}` | `https://www.bundeswahlleiterin.de/dam/jcr` |
| `{WSH}` | `https://www.wahlen-sh.de` |
| `{SN}` | `https://www.statistik-nord.de/fileadmin/Dokumente/Wahlen/Schleswig-Holstein` |
| `{SB}` | `https://www.statistischebibliothek.de/mir/servlets/MCRFileNodeServlet` |
| `{KOH}` | `http://wahlen.kreis-oh.de/wahl` |
| `{KP}` | `http://wahlen.kreis-ploen.de` |
| `{IA}` | `https://web.archive.org/web` |
| `{GH}` | `https://raw.githubusercontent.com/awiedem/german_election_data/main/data` |

## The publishers

| Publisher | What it gives | Format | Terms | How long it lasts |
|---|---|---|---|---|
| **Bundeswahlleiterin** | Bundestag 1980 to 2025 and Europe 2009 to 2024 per district | one ZIP per election: CSV, a file of district names, a data description | reproduction and distribution with the source named (imprints of 1987 and 2025 read) | good |
| **Statistikamt Nord and Landeswahlleitung**, `wahlen-sh.de` | the elections since 2019 | CSV, `;`, UTF-8; the column codes in an XLSX beside it | the office's terms: with the source, unaltered; GovData names dl-de/by-2.0 for 2022 and 2025 | older portals still stand, no promise |
| **Statistikamt Nord**, `statistik-nord.de` | district files 2005 to 2021 | XLS, XLSX | the same | **files disappear:** the state election of 2012 answers 404 |
| **Statistical reports B VII**, Statistische Bibliothek | municipality figures 1972 to 2009 | PDF, before 2002 as scans | restrictive on electronic distribution, differs by volume: ask | good |
| **Kreis Ostholstein**, `wahlen.kreis-oh.de` | Bundestag 2005 to 2021, Europe 2009 to 2019, municipal election 2008 | HTML, figures in JavaScript arrays (cp1252), HTTP only | none on the pages; the county's site allows private copies only: ask | old software, may go any day |
| **Kreis Plön**, `wahlen.kreis-ploen.de` | state elections 2012 and 2017 of the shared constituency | the same software | none seen: ask | the same |
| **Gemeinde Malente** | mayor 2022, notices, the list of streets per district | PDF, some scanned | none stated: ask | older files are gone from the site |

**GERDA** (`german-elections.com`) is a compilation by researchers and no
official source. Its `raw/` folder mixes two distinct kinds of files:
(a) genuine statistical-office workbooks (`Schleswig-Holstein_1996_Landtagswahl_Infodat.xlsx`,
`Schleswig-Holstein_2000_Landtagswahl.xls`, `Schleswig-Holstein_2012_Landtag.xls`,
and `sh_gemeindewahlen_2013.xlsx`, created 2013-06-17), which are loaded as
`channel = "mirror"`; and (b) 2024 Excel transcriptions of the printed reports
`B VII 3/5` (`sh_1994.xlsx`, `sh_1998.xlsx`, `sh_2003.xlsx`, all sharing
`docProps/core.xml` created `2024-05-22` / modified `2024-08-23`), which are
loaded as `channel = "transcribed"` with Malente's row verified against the
official scans (`kommunal-1974-1998/B_VII_3_5_1994.pdf` pp. 84–85,
`kommunal-1974-1998/B_VII_3_5_1998_T1.pdf` pp. 66–67,
`kommunal-2003/B_VII_3_-_5_2003_T1.pdf` pp. 5, 66–67). Faults found in the
`raw/` folder: files named after the municipal election hold the county
election; `sh_1998.xlsx` carries the 2003 column headings (`FDP`, `GRÜNE`,
`PDS`) over the 1998 figures (`GRÜNE`, `F.D.P.`, `STATT`) and contains OCR
artefacts in other municipalities (`51 077 -` at row 72, `’44`, `36?`, `50’`,
so unkeyed reads are refused); `sh_1994.xlsx` misspells the printed column
heading `WAEHLER-GRUPPEN` as `WAELERGRUPPEN` (corrected from the scan of
`B_VII_3_5_1994.pdf` p. 85 via SHA-256-pinned heading override) and its
statewide sums differ from
`B_VII_3_-_5_2003_T1.pdf` Table 1.1 in other municipalities (entitled
2,095,095 vs 2,093,895; voters 1,476,239 vs 1,476,237; SPD 572,475 vs 572,455;
STATT 12,405 vs 11,961; voter groups 55,072 vs 55,516), while `sh_2003.xlsx`
matches Table 1.1 statewide (2,252,072 entitled, 1,226,469 voters, 1,207,975
valid). The duplicate files `sh_gemeindewahlen_1994.xlsx` (`58 05Z`) and
`sh_gemeindewahlen_1998.xlsx` (`i>204`) carry additional OCR errors and are
skipped.

Newspapers and Wikipedia supply no figure.

**A host that refuses.** `regionalstatistik.de` answers this project's
address with 403. It is not read by a program, nor through a copy
elsewhere, and would add little: its municipality tables leave the postal
votes out. The council's information system is a subject of its own:
[council-data.md](../ideas/council-data.md).

## The archive

Each source is an entry of the dataset catalogue, with address, size and
SHA-256 of every file, as served on 2026-12-25.

| Entry | Holds |
|---|---|
| `BUNDESWAHLLEITERIN/WAHLBEZIRKE` | Bundestag 1980 to 2025, Europe 2009 to 2024, per district |
| `STATISTIK_NORD/WAHLEN_SH` | the office's district tables and final reports, 2004 to 2024 |
| `WAHLEN_SH/WAHLBEZIRKE` | the result portal's CSV files and their keys, 2021 to 2025 |
| `STATISTISCHE_BIBLIOTHEK/WAHLBERICHTE_SH` | the printed reports of 1954 to 2003, before 2002 as scans (recorded 2026-12-27) |
| `KREIS_OH/WAHLEN` | the county's result pages that name Malente, 2005 to 2019 |
| `KREIS_PLOEN/LANDTAGSWAHL` | the state elections of 2012 and 2017 per district |
| `MALENTE_DE/WAHLEN` | the municipality's results, notices and street lists, 2012 to 2026 |
| `GERDA/WAHLDATEIEN_SH` | kept copies of older statistical-office SH files (state 1996, 2000, 2012; county 2013) and 2024 Excel transcriptions of printed county reports B VII 3/5 (1994, 1998, 2003), pinned to commit `5d042a48` (recorded 2026-12-29) |

## Which source for what

| Kind and time | Primary | Cross-check |
|---|---|---|
| Bundestag 1983 to 2025 | Bundeswahlleiterin | Statistikamt Nord or wahlen-sh.de, Kreis |
| Europe 2009 to 2024 | Bundeswahlleiterin | the same |
| State 1996, 2000 | GERDA kept copy (`channel = "mirror"`, marked) | printed state totals `B_VII_2_5_05_S.pdf` tab. 1.2 & `B_VII_2_5_1996.pdf` (exact match) |
| State 2005, 2009, 2017, 2022 | Statistikamt Nord, wahlen-sh.de | Kreis Ostholstein 2009, Kreis Plön 2017 |
| State 2012 | GERDA kept copy (`channel = "mirror"`, marked; carries `B2b`) | Kreis Plön `ltw2012.js` (equal in every district) |
| County 1994, 1998, 2003 | GERDA 2024 report transcription (`channel = "transcribed"`, marked; 1998 headings restored) | printed reports `B_VII_3_5_1994/1998/2003` (Malente exact match; 2003 also statewide; 1994/1998 have transcription errors in other municipalities) |
| County 2008, 2018, 2023 | Statistikamt Nord, wahlen-sh.de | Kreis 2018 |
| County 2013 | GERDA kept copy (`channel = "mirror"`, marked; 16 districts) | Kreis Ostholstein `KW2013/wahl.html` (equal on total) |
| Municipal 2018, 2023 | municipality's table, wahlen-sh.de | Statistikamt Nord |
| Municipal 2008 | Kreis Ostholstein | the report's seats |
| Everything older | reports B VII, transcribed and checked | — |

Every pair of sources that could be compared agreed, except where one of
them leaves the postal votes out (Bundestag 2013: 5,164 valid second votes
in the regional database against 6,265).

## Traps for whoever builds it

1. **"The municipality's result" is not one number.** Old reports and the
   regional database leave out the postal votes, which were counted for
   the Amt; the district files hold them in no, one or two postal
   districts. What was counted belongs beside every figure.
2. **Turnout per district is only half a figure where postal votes are
   pooled.** Those who vote by post are in the district's register and not
   among its voters. In 2025 that was 27.3 % of all voters. Bundestag,
   Europe and the state election of 2017 pool them, the others do not, so
   a line over all of them would show jumps nobody made. Postal voters also
   vote differently: in 2025 one party had 20.9 % at Malente's ballot
   boxes and 10.5 % by post. And there are more of them: 11.1 % of the
   voters in 1983, 31.6 % in 2021, 27.3 % in 2025. A district's
   ballot-box result over the years is therefore a series with a drift.
3. **The number of a polling district is not a place.** Eleven was the
   Landessportverband until 2005 and a venue in the centre from 2012 on.
   The rooms move too. And the number is not even unique in a file: in
   2025 `000001` is both the first district and the postal district, in
   1987 districts 1 and 10 both read `100000`.
4. **Keys and columns differ per file.** Malente is `010550028028`,
   `01055002802816`, `55028…` or just its name; the parties stand in
   numbered columns whose meaning changes with every election.
   In the state portal's files a district of Kreis Plön ends in `55028`
   too (`010575755028`), so Malente is matched by its whole key.
5. **Results get corrected and files vanish.** Preliminary, final and
   corrected are different states, and a hashed copy of each file is part
   of the source.
6. **What a report prints is easily misread — and embedded PDF OCR layers are unreliable.**
   The B VII volumes print the county's votes and the council's seats in one
   entry. In addition, the archived PDF scans from Statistische Bibliothek carry
   unreliable embedded OCR layers that must never be trusted (verified with
   `pdftotext` on Malente's row): `B_VII_2_5_1992.pdf` p. 54 drops Malente's
   entitled total (`8 261`, proven by `7 633 + 628 = 8 261` and
   `6 029 / 8 261 = 73.0 %`) and `7 633` completely while garbling `5 437` as
   `"54~7"`; `B_VII_2_5_1987.pdf` p. 54 garbles `5 542` as `"55~2"`;
   `B_VII_5_5_1989.pdf` p. 52 garbles `MALENTE` as `"'ALi:;-!TE"`; and
   `B_VII_5_5_1994.pdf` p. 57 turns `55 028`, `8 422`, and `5 206` into
   `"ss 028"`, `"84Z2"`, and `"SZ06"`.
   Every transcription in `instances/malente/elections/transcriptions/` was read
   visually from high-resolution page images and verified against every row sum
   and printed percentage (and for 1954, where Table C prints no percentages,
   against the Kreis Eutin column total `61,992 - 54,758 = 7,234`).
7. **Small numbers.** In the smallest district ten votes are five
   percentage points.

## Places over time

What each polling district covers was never published as a map. The
evidence for a series per village is the number of those entitled, the
rooms and the list of streets:

- **Count:** 16 districts in 1983, 17 from 1987 to 2009, 16 since 2012.
- **Eight villages keep their own district from 2005 to today,** with a
  stable number of entitled voters: Nüchel 344 to 395, Benz 318 to 337,
  Malkwitz with Söhren 335 to 362, Krummsee 318 to 329, Sieversdorf 321
  to 340, Neukirchen 333 to 338, Timmdorf 390 to 412 (number 8 until
  2009, 7 since 2012), Kreuzfeld with Drögendiek 288 to 319 (9, then 8).
- **From 1983 to 2002 the federal files give numbers only,** no names. The
  order is the same as in 2005 for 1983, 1987, 1994, 1998 and 2002; entitled
  voters in districts 1 to 9:

  | | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
  |---|---|---|---|---|---|---|---|---|---|
  | 1983 | 245 | 303 | 395 | 288 | 238 | 310 | 187 | 408 | 294 |
  | 1987 | 273 | 297 | 376 | 335 | 251 | 329 | 197 | 409 | 295 |
  | 1994 | 294 | 325 | 400 | 356 | 269 | 341 | 214 | 424 | 291 |
  | 1998 | 305 | 318 | 376 | 354 | 275 | 342 | 208 | 406 | 310 |
  | 2002 | 310 | 324 | 375 | 338 | 275 | 349 | 192 | 406 | 301 |
  | 2005 | 344 | 318 | 362 | 329 | 321 | 338 | 178 | 412 | 308 |

- **1990 is numbered differently** (298, 424, 197, 350, 367, 261, 380,
  318, 272, 347, then the larger ones). Which village is which cannot be
  told from the file, so the villages have no figure for 1990 until the
  municipality says.
- **District 7 until 2009** was a small one of its own in Neversfelde
  (about 200 entitled) and belongs to the centre's sum.
- **Bad Malente-Gremsmühlen with Neversfelde** has eight or nine districts
  whose borders were redrawn between 2009 and 2012. Its sum is one series;
  its single districts are comparable from 2012 on, when the lists of
  streets of 2012, 2013, 2016, 2017 and 2023 agree but for one street.

This is plausible, not proven. Only the municipality can say which
streets a district held before 2012; until it does, a series that reaches
further back carries that remark.

The lists of streets: 2023
(`https://www.malente.de/fileadmin/Gemeinde/Dateien/Wahlen/Gemeinde-Kreiswahl_2023/anlage_presseinformation_192023_wahlbezirkseinteilung_gemeinde_u_kreiswahl_2023.pdf`),
2012
(`{IA}/20120920075657/http://www.malente.de/docs/wahlbezirkseinteilung_landtagswahl_06_05_2012_1.pdf`).

## Voter transitions: what can be known

Nobody counts who changed from one party to another; the ballot is secret.
There are three kinds of statement, and they are not equally good:

| Statement | Basis | For Malente |
|---|---|---|
| Gains and losses of each party | two official results | exact, for every pair of comparable elections and every place |
| Published transitions | exit polls and models of the institutes, for the state or the federation | link to them; they say nothing about Malente |
| Estimated transitions from district results (ecological inference) | the pattern across many districts | sixteen districts are far too few |

- The city of Munich publishes its method and its limits: with the best
  model and 99 areas the estimates still missed the true cells by about
  10 to 20 percentage points on average
  ([method paper, 2026](https://stadt.muenchen.de/dam/jcr:b9bdb7c3-4499-4004-b041-222fe26d81a0/srw_2026_amtlich_Waehlerwanderung_Methodik.pdf)).
- Pavía and Romero (2023) find that the error of the Bayesian model more
  than doubles with few units and recommend `nslphom` for those
  ([SORT 47-1](https://ddd.uab.cat/pub/sort/sort_a2023v47n1/sort_a2023v47n1p151.pdf)).
- The state's file of 2025 holds 2,443 polling and 609 postal districts,
  the district of Ostholstein 212 and 47. An estimate is conceivable for
  Ostholstein or the constituency, not for Malente.
- **A test exists:** the split of first and second votes is a transition
  whose true table the returning officers publish for the state. A method
  that misses it is not fit for anything else.

## Coming elections

| Election | When | How sure |
|---|---|---|
| State parliament | 18 April 2027 | fixed; constituency 16, Plön-Ostholstein |
| Mayor of Malente | about 30 December 2027 to 30 July 2028 | calculated from the term, which ends on 29 August 2028 |
| Municipal and county council | a Sunday in May 2028 | not yet set |
| Bundestag | 26 January to 25 March 2029 | window by law |
| European Parliament | spring 2029 | window |

There is no official feed. The Bundeswahlleiterin's list of dates is the
best page; municipal dates come with the municipality's notices.

## Who represents Malente

The council of a municipality in Schleswig-Holstein is the
**Gemeindevertretung**, not a Gemeinderat. Elected in 2023 with 25 seats:
CDU 11, SPD 6, FWM 3, für Malente 3, FDP 2. Members who left were replaced
since; the notices are on malente.de under "Amtliche Bekanntmachungen".
One party's own page lists one member fewer than its seats, which is to be
asked.

For the other levels the official pages are good enough to be linked; each
answered on 2026-12-25:

| Level | Page |
|---|---|
| Kreistag Ostholstein | `https://www.kreis-oh.de/B%C3%BCrger-Kreis-Verwaltung/Kreistag-Politik/Kreistag-Gremien/` |
| Landtag | `https://landtag.ltsh.de/abgeordnete/fraktionen.html` |
| Bundestag | `https://www.bundestag.de/parlament/plenum/sitzverteilung` |
| European Parliament | `https://results.elections.europa.eu/de/sitze-fraktion-land/2024-2029/` |

## Whom to ask for what

| Who | For |
|---|---|
| Gemeinde Malente (election office, archive) | municipal elections before 2008 and of 2013 with votes; 2008 per district; the mayoral election of 2008, the run-off of 2016 and any before; the Bürgerentscheid of 2014; which streets each district held in which year; permission to reuse its tables; OParl switched on |
| Statistikamt Nord | its district files of the state elections of 2000 and 2012 and the county election of 2013; permission to publish figures from the B VII volumes |
| Kreis Ostholstein, Kreis Plön | permission to reuse their result servers; county elections per district before 2008; the election of the county administrator in 2006 for Malente |
| Landeswahlleitung | the referendums of 1997 and 1998 per municipality |
| Landesarchiv | results per municipality before 1972 |

## Rules to keep

- No figure from an exit poll before the polls close (§ 32 (2) BWahlG,
  the same in the state's laws). A portal with official results only
  cannot break this.
- Of elected members only what the official notice names: name, group,
  function, term. No address, no birth year, no contact.
- Whether official results are free of copyright and database right
  (§ 5, § 87b UrhG) is not settled here; the check of the sources belongs
  to the release ([ARCHITECTURE.md](../../ARCHITECTURE.md), "Release").
