# Open sources for Malente and its villages (December 2026)

> **Status:** research note of 2026-12-16, from a session with Kyell.
> Not legal advice. *(verified)* means fetched in that session and found to
> deliver data; *(unverified)* means named by a catalogue or a page but not
> fetched. It answers the open "which sources" questions of
> [calendar.md](../ideas/calendar.md) and
> [open-data-portals.md](../ideas/open-data-portals.md); a source the
> platform reads becomes a TOML under `instances/malente/sources/`
> ([sources.md](../development/sources.md)).

Identifiers used below: municipality key (AGS) `01055028`, regional key
(ARS) `010550028028`, OSM relation 382435, DWD warning cell `801055028`,
postcode 23714. **Sielbeck belongs to Eutin**, not Malente, and
"Neukirchen Ostermade" in the bathing-water list is another Neukirchen.

## What Malente publishes itself

The municipality runs no open data portal and offers no documented API.
Its budget portal answers in JSON all the same, down to the single
account: [KSLplus](#the-budget-portals-data-interface-kslplus). Everything
else below is a feed of its website or council system, or someone else's
data that covers it.

| Source | Address | Format | Notes |
|---|---|---|---|
| Council meetings, subscription *(verified)* | `https://www.malente.sitzung-online.de/public/ics/SiKalAbo.ics` | iCalendar | ALLRIS net 4.1.7 (CC e-gov); 17 meetings ahead on 2026-12-25; `X-PUBLISHED-TTL` one hour ([calendar-2026-12.md](calendar-2026-12.md)) |
| Coming meetings *(verified)* | `https://www.malente.sitzung-online.de/public/rss/sifuture` | RSS 2.0 | Room, time, link to the agenda |
| Agenda, item, document *(verified)* | `/public/to010?SILFDNR=<id>`, `/public/vo020?VOLFDNR=<id>`, `/public/wicket/resource/org.apache.wicket.Application/doc<id>.pdf` | HTML, PDF | Stable numeric ids; a PDF loads without a session |
| Council OParl | `/public/oparl/system` | — | HTTP 500, not 404: the module seems installed but not running. Asking the municipality to have CC e-gov enable it is the cleanest route to the council data |
| News, including official notices *(verified)* | `https://www.malente.de/nachrichten/feed` | Atom | 705 entries back to 2020-09 (1.4 MB) |
| Events *(verified)* | `https://www.malente.de/veranstaltungen/feed`; iCalendar link on `/veranstaltungen` | Atom, iCalendar | One entry (a council meeting); the iCalendar URL carries a TYPO3 `cHash`, take it from the page |
| Town map | `/ortsplan`; `?eID=map-address-groups`, `?eID=map-marker-icons` | HTML, JSON | About 80 places in the HTML; the JSON holds categories and icons only |
| Budget, statutes, jobs, tenders | `/buergerservice-politik/rathaus/finanzen`, `/ortsrecht-und-satzungen`, `/stellenausschreibungen`, `/ausschreibungen-vergaben` | PDF, HTML | Budget already watched: [budget-2026-12.md](budget-2026-12.md) |
| Appointment booking | `malente.communicetime.de` | HTML | `robots.txt` disallows everything; not read further |

`malente.de` has no `robots.txt` and its imprint states no terms of reuse
(checked 2026-12-16). Satzungen and official notices are public domain
under § 5 UrhG; for council papers and minutes that is disputed, and
minutes carry personal data.

## Budget history before 2020

The finance page reaches back to the budget plan 2020 and the annual
accounts 2019 (`instances/malente/sources/budget_documents.state.json`).
The municipality never put an older plan online: its earlier site's
finance pages (archived 2020 and 2023) link 2020 as the first plan.
What exists for earlier years, checked 2026-12-17:

| Source | Address | Years | What it holds | Licence |
|---|---|---|---|---|
| Wegweiser Kommune, finance indicators *(verified)* | `https://www.wegweiser-kommune.de/data-api/rest/export/finanzen+malente+2006-2024+tabelle.csv` (Latin-1, `;`) | 2006–2024 | 30 indicators (26 in EUR per inhabitant, 4 rates/changes in %): current revenue and spending, investment, debt in the core budget (including liquidity credits from 2010), liquidity credits, Grundsteuer B and Gewerbesteuer with their rates, income tax share, key allocations, district levy, personnel; census population bases switch in 2013 and 2022 (the export footer names 2011, but the 2011–2012 figures still divide by the 1987-based count; `finanzen_indikatoren.pdf` maps both cameralistic and double-entry accounts without a 2019 break) | CC0 |
| Old malente.de, Internet Archive *(verified)* | `https://web.archive.org/web/2023id_/http://www.malente.de/docs/<file>` with `haushaltssatzung_2010.pdf`, `haushaltssatzung_2012.pdf`, `haushaltsatzung_2013.pdf`, `i_nachtragshaushaltssatzung_der_gemeinde_malente_fr_das_haushaltsjahr_2011.pdf`, `ii_nachtragshaushaltssatzung_der_gemeinde_malente_fr_das_haushaltsjahr_2012.pdf`, `jahresabschluss_2008_kurverwaltung.pdf`, `jahresabschluss_2008_gemeindewerke.pdf` | 2008–2013 | Budget statutes with their totals (still cameral: Verwaltungshaushalt 2010 income EUR 11,747,800, spending EUR 14,810,900), credits, tax rates, posts; the notices of the 2008 accounts of Kurverwaltung and Gemeindewerke. `haushaltssatzung_2011_1.pdf` and `1_nachtragshaushaltssatzung_2009.pdf` are listed but not retrievable | § 5 UrhG (official notices) |
| Old malente.de, later files *(verified)* | Same prefix: `haushaltsplan_2020.pdf`, `hh-plan_2021_endfassung_001.pdf`, `haushaltsplan_2022_gesamt.pdf` | 2020–2022 | Other editions of plans the finance page has today (0.9–1 MB against 6–21 MB) | — |
| Kommunaler Finanzausgleich, Land SH *(verified)* | `https://transparenz.schleswig-holstein.de/api/3/action/package_search?q=Finanzausgleich%20Schl%C3%BCsselzuweisungen`, annexes `…anlage_03.2_steuerkraft_gemeinden.pdf` and `…anlage_04.2_gem.-schlsselzuw._gemeinden.pdf` | 2020–2026 | Per municipality: inhabitants, tax capacity, key allocations (row `55028 Malente`) | CC BY-ND 4.0 |
| Statistikamt Nord, Realsteuervergleich (series L II 7) *(verified: 2004–2024)* | `https://www.statistik-nord.de/fileadmin/Dokumente/Statistische_Berichte/wirtschaft_und_finanzen/L_II_7_j_S/L_II_7_j04_S.pdf` … `j11_S.pdf` (scanned PDF tables, Malente on pp. 24–25) and `L_II_7_j_12_SH.xlsx` … `L_II_7_j24_SH.xlsx` ([below](#budget-data-as-data)) | 2004–2024 | Per municipality: property tax A & B and trade tax (revenue, rate, base amount), municipal shares of shared taxes (combined 2004–2011; income and turnover tax split from 2012), trade tax levy, tax revenue strength total and per resident, residents (30 June; 2016 uses 31.12.2015; census bases switch in 2013 and 2024). Archived as `OPENDATA_SH/REALSTEUERVERGLEICH`; 2004–2011 loaded via arithmetically checked transcription (`instances/malente/sources/real_tax_comparison_2004_2011.csv`), 2012–2024 read from XLSX | dl-de/by-2.0 |
| Gemeinde Malente, budget bylaws (`Haushaltssatzungen`, § 3 Hebesätze) *(verified: 2020–2026)* | Standalone promulgated bylaw PDFs listed in `instances/malente/sources/budget_bylaw_tax_rates.toml` (`haushaltssatzung2020.pdf`, `haushaltssatzung_bekanntmachung.pdf` [2021], `Haushaltssatzung_2022.pdf`, `Haushaltssatzung_…_2023.pdf`, `Haushaltssatzung_…_2024.pdf`, `Haushaltssatzung_2025_01.pdf`, `Haushaltssatzung_2026.pdf`; all page 1 Unicode text) | 2020–2026 | Enacted real-tax assessment rates: 380 / 425 / 380 % (2020–2024, exact match with L II 7), then 540 / 600 / 380 % from 2025 (`Haushaltsplan_2025.pdf` p. 47 and `Haushaltsplan_2026.pdf` p. 50 give the 17.10.2024 decision and rates; p. 60 and p. 66 cite `VO/21/2024/0153`; `Jahresabschluss_2025_ohne_Teilrechnungen.pdf` p. 48 attributes the 2025 revenue rise to the `Grundsteuerreform`, while no archived PDF yet states the new tax base directly). Archived as `MALENTE_DE/HAUSHALT` | CC-PDM-1.0 (§ 5 Abs. 1 UrhG) |
| Statistikamt Nord, municipal debt *(verified: 2009–2024)* | `https://www.statistik-nord.de/fileadmin/Dokumente/Erhebungen/%C3%96ffentliche_Finanzen/Gemeindetabelle_2009_2010.pdf` … `Gemeindetabelle-Schulden-der-kommunalen-Kernhaushalte-in-SH-2020.pdf` (PDF with text) and 2021–2024 XLSX ([below](#budget-data-as-data)); older series L III 1 on `statistischebibliothek.de` back to 2004 | 2009–2024 (archived; 2004 on in L III 1) | Core-budget debt per municipality (key `05502849`): total, cash credits (included from 2010), non-public and public parts (from 2012), per resident (census bases switch in 2013 and 2024; 2016 uses 31.12.2015 population). 2021 XLSX covers only `beim nicht-öffentlichen Bereich` and stays absent from total debt (bridged by `debt_non_public_total`). Archived as `OPENDATA_SH/SCHULDEN_KERNHAUSHALTE` | dl-de/by-2.0 |
| Statistikamt Nord, Finanzausgleich (series L II 9) *(unverified)* | `epub.sub.uni-hamburg.de`, e.g. `…/2016/52581/pdf/L_II_9_j15_SH.pdf` | 2015 on | Tax capacity and key allocations; the host refused our requests (403) | — |
| Regionaldatenbank Deutschland (regionalstatistik.de) *(verified)* | Statistic 71517, cash results per municipality ([below](#budget-data-as-data)) | 2014 confirmed | Gross revenue and spending in eight to nine columns; blocks our address (403) | dl-de/by-2.0 |

Partly reached: the old council system (ALLRIS 3) at
`www.malente.de/bi/` and `/buergerinformationssystem/`, archived
2013–2023. One snapshot of its list of council papers,
`https://web.archive.org/web/20190825165106id_/https://www.malente.de/bi/vo040.asp`,
is retrievable *(verified)*: 50 papers from March to August 2019, among
them the 2nd supplementary budget statute 2019 (`VOLFDNR` 348), the 2018
annual result (346), the consolidation concept (349) and the budget
report as of 2019-04-30 (325). None of the eight budget papers has a
page of its own in the archive's index (exact lookups of
`vo020.asp?VOLFDNR=<n>`, 2026-12-17). Listings of `/bi/*` by prefix
still failed with 503 or 504 that day while exact addresses answered,
so older drafts and their attachments (`getfile.asp`, `do027.asp`)
remain unverified; try the CDX listing again.

The 2008 accounts of the Kurverwaltung and the Gemeindewerke are notices
only; the full accounts of the municipal companies would be in the
Unternehmensregister, not searched. Anything older or more detailed has
to be asked for: [Budget data as data](#budget-data-as-data) says of
whom.

## Budget data as data

Malente publishes its budget as PDF and, since the budget portal, as
the data behind that portal; it also reports part of the figures every
year. Checked 2026-12-17, the portal on 2026-12-28; not legal advice.

### The budget portal's data interface (KSLplus)

Asked for CSV or Excel files, the finance office answered on 2026-12-28
that none are planned and the PDFs stay, and pointed to the portal
linked in the council paper `VO/21/2026/0368-01`:
`https://app.kslplus.de/?kunde=163&gemeinde=1&jahr=2027&plantyp=1&planstufe=5`
(KSL Softwerk GmbH). The page loads its figures as JSON from
`https://api.kslplus.de/api/api/`, without a login. Archived whole as
`KSLPLUS/HAUSHALT_MALENTE` in the dataset catalogue; its record lists
every request with method, path and body *(verified)*.

A state is a year, a `plantyp` and a `planstufe`. All of these carry
`oeffentlich: true`:

| `plantyp` | States | Fiscal years the columns cover |
|---|---|---|
| 1 plan | 2025: one draft, in truth the first of 2026; 2026: four drafts; 2027: five drafts, the last of 2026-10-06 | the plan year; the year before, as planned and as booked when the state was drawn up; the result two years before; three years of financial planning |
| 2 supplementary budget | 2026, the changes only | 2026 to 2029 |
| 3 annual accounts | 2024, 2025 | results 2021 to 2025, with the balance sheet |
| 4 interim report | 2024: one; 2025: three; 2026: four, the last of 2026-12-18 | the running year: budget, booked, available, forecast |

- **Depth.** Product (five digits) by account (seven digits), for the
  result and the finance budget, some rows with the office's own
  explanation; investments by measure; commitment appropriations;
  loans and debt service. The PDF plans stop at product by row of the
  model form, and the PDF accounts come "ohne Teilrechnungen". The
  draft 2027 has 107 products and 998 account rows, 311 explained.
- **Used as.** The single accounts of plan 2026 and its supplementary
  budget (`instances/malente/sources/kslplus_budget.toml`); the PDFs stay
  loaded as proof and backup (ARCHITECTURE.md, "Sources").
- **Checked against the adopted PDFs.** Accounts of plan 2026
  (`planstufe` 4) plus the supplementary budget add up to nearly every
  printed row of every product; the annual results 2021 to 2025 equal
  the PDF accounts to the cent. The rows that differ are named by each
  release. Known causes: the PDF plan 2026 prints the disaster control
  (`12810`) inside the fire brigade (`12600`), and the financial plan
  books the burial forest (`55310`) under the cemeteries (`55300`);
  for 2024 three products split goods and other expenses differently.
- **What it does not hold.** Any plan before 2026: the one state filed
  under 2025 ("Entwurf vom 21.08.2025") is the first draft of 2026, equal in
  every figure. Also missing: the supplementary budget 2025, statutes with
  tax rates and credit limits, the staff plan, the preliminary report, the
  notes to the accounts.
- **Which state was adopted is not said.** The adopted plan 2026 is
  still called "Entwurf für Finanzausschuss (Modell 6)"; only the
  statute's totals show that it is the one.
- **What kind of interface.** HTTP with JSON, described by an OpenAPI
  file (`KSLPlusAPI1`, v1) beside it: the web application's own backend,
  not an open-data interface. It also knows operations that write, for
  the office's staff. The archive uses only the reading calls the public
  page itself makes, many of them `POST` with a filter as body; no other
  call was tried, and none may be.
- **It can go away.** Nobody promises the interface to third parties. The
  portal's links offer the plans; the annual accounts and interim reports
  are marked public but reached only by changing the address, and the
  office calls a view of the accounts "perspektivisch angedacht". No
  licence is stated. The row ids are made up by the server, so compare
  figures, never bytes.


**What the municipality reports.** Under the Finanz- und
Personalstatistikgesetz (FPStatG) it sends the Statistikamt Nord its
cash results and its annual accounts. The annual accounts
(Jahresrechnungsstatistik) go as an ASCII file, mailed as an attachment
in a record layout the office prescribes: receipts and payments of the
Finanzrechnung by product and account *(verified:*
`https://statistik-nord.de/fileadmin/Dokumente/Erhebungen/Jahresrechnungsstatistik/03_Hinweise_doppisch.pdf`,
*chart of accounts* `…/02_Kontenrahmen_2023_S-H.pdf`*)*. Plan figures
are in no statistic; only the municipality has them. The Kreis as
supervisory authority receives the plan as a document *(unverified)*.

### Open without a request

| Source | Address | Years | What it holds for Malente | Licence |
|---|---|---|---|---|
| Statistikamt Nord, Realsteuervergleich as XLSX *(verified: 2012–2024)* | `https://www.statistik-nord.de/fileadmin/Dokumente/Statistische_Berichte/wirtschaft_und_finanzen/L_II_7_j_S/L_II_7_j_12_SH.xlsx` … `L_II_7_j22_SH.xlsx`, then `https://www.statistik-nord.de/fileadmin/Dokumente/L_II_7_j23_SH.xlsx` and `L_II_7_j24_SH.xlsx`. The file names vary (`j_12`, `j18`, `j_15_SH_Korrektur`, `j19_SH_Korrektur`); GovData and Open Data SH list them all (`OPENDATA_SH/REALSTEUERVERGLEICH`) | 2012–2024 | Table "Realsteueristaufkommen … nach Gemeinden" (Tab. 5.3 in 2012–2018, Tab. 6 from 2019), row `028 Malente` below district `55`: Grundsteuer A and B and Gewerbesteuer, each with revenue, rate and base amount; shares of income and turnover tax; trade tax levy; tax revenue strength; inhabitants. 2024: Grundsteuer B EUR 1,831,739 at 425 %, Gewerbesteuer EUR 2,007,957 at 380 % | dl-de/by-2.0 (Open Data SH) |
| Statistikamt Nord, debt of the core budgets as PDF and XLSX *(verified: 2009–2024)* | `Gemeindetabelle_2009_2010.pdf` … `Gemeindetabelle-Schulden-der-kommunalen-Kernhaushalte-in-SH-2020.pdf` and 2021–2024 XLSX (`2024_Gemeindetabelle-Schulden-der-kommunalen-Kernhaushalte-in_SH_-volle_Euro-.xlsx`; `OPENDATA_SH/SCHULDEN_KERNHAUSHALTE`) | 2009–2024 | Key `05502849`: debt in total (2009–2020, 2022–2024), cash credits, non-public (unbroken 2012–2024, bridging 2021 non-public-only XLSX) and public parts, change on the year before, per inhabitant. 2024: EUR 19,659,197, EUR 1,803 per inhabitant | dl-de/by-2.0 (Open Data SH) |
| Regionaldatenbank Deutschland, cash results *(verified from another network)* | `https://www.regionalstatistik.de/genesisws/downloader/01/tables/71517-01-03-5_01.csv` (gross revenue) and `…/71517-02-03-5_01.csv` (gross spending); `01` is the state. Statistic 71517 has no deeper table for municipalities | Header year 2014; others unconfirmed | Row `01055028;Malente`, eight to nine columns: administrative and capital budget, taxes, general allocations, fees, personnel, material costs, investment, repayment. 2014: revenue EUR 12,435,646, spending EUR 13,626,940 | dl-de/by-2.0 |
| Wegweiser Kommune | See [Budget history before 2020](#budget-history-before-2020) | 2006–2024 | 30 indicators (26 per inhabitant, 4 rates/changes in %) | CC0 |

The XLSX files are print reports, one a year, with header rows over
several lines; they parse cleanly but are downloads, not an API.
regionalstatistik.de answers our address with 403 on every path, in a
browser too; the files came through a fetch from another network. Its
API needs a free account.

### Held by an office, not published

| Holder | What it holds | How to get it |
|---|---|---|
| Statistikamt Nord, Sachgebiet 142 (Finanzen) | Malente's annual accounts by product and account, every year in one layout; its cash results | Ask informally for the municipality's results as a file; the contact is in the Hinweise named above. § 15 FPStatG allows publishing results "auf der Ebene der Erhebungseinheit", so statistical secrecy (§ 16 BStatG) does not bar it (`https://www.gesetze-im-internet.de/fpstatg/BJNR021190992.html`). Not checked: whether the office charges for a special evaluation, and which freedom of information act binds this joint institution of Hamburg and Schleswig-Holstein |
| Gemeinde Malente | The delivery files it mailed to the office; plan figures and results before the states of [KSLplus](#the-budget-portals-data-interface-kslplus) by product and account in its finance software | Asked informally on 2026-12-17; the answer of 2026-12-28 plans no files and points to KSLplus. A request under the IZG-SH stays open, see below. Not known: which finance software it runs, and how long it keeps old delivery files |
| Kreis Ostholstein, Kommunalaufsicht | The budget statute and plan as submitted | Nothing to gain: a document, not data *(unverified)* |

### Asking the municipality under the IZG-SH

Read on 2026-12-17: the statute as printed in the ULD's Praxisreihe 7
(`https://www.datenschutzzentrum.de/uploads/praxisreihe/Praxisreihe-7-Informationszugang.pdf`),
the cost ordinance of 2025-01-14 (GVOBl. 2025/12,
`https://verkuendungsportal.schleswig-holstein.de/home/gvobl/veroeffentlichungen/2025/2025-12_Januar24`),
the ULD's activity report 44, chapter 12
(`https://www.datenschutzzentrum.de/tb/tb44/kap12.html`) and its note on
costs (`https://www.datenschutzzentrum.de/artikel/857-Bemessung-der-Kosten-nach-dem-IZG-SH.html`).

- **The claim.** Anyone has access to the information a municipality
  holds, without giving a reason (§ 3); figures and data "in
  Datenverarbeitungsform" count (§ 2 (1)). What a database yields with
  its built-in functions counts as held; new programming or an
  evaluation is not owed (report 44, 12.3, citing the OVG Schleswig and
  ECJ C-491/15 P).
- **Form and time.** The municipality follows the kind of access asked
  for unless it has important reasons; another kind is a refusal it
  must justify (§ 5 (1), § 6 (1)). One month, two for extensive cases
  with the reasons given within the first (§ 5 (2)). The decision is an
  administrative act: objection, then the Verwaltungsgericht (§ 7). The
  Landesbeauftragte für Informationszugang (ULD) mediates free of
  charge (§ 14).
- **Format and reuse.** Once access is granted the Datennutzungsgesetz
  applies: every requested format that exists (§ 7 (1)), any purpose
  (§ 4), no database right (§ 2 (5)). It grants no access itself
  (§ 1 (2)).
- **Costs.** Simple electronic information is free, also with fewer
  than ten copies (tariff 1.1); the ULD takes 30 to 45 minutes of work
  as simple. Above that EUR 30–350 for extensive information, at most
  EUR 700 per request; several requests in one application are charged
  apart (§ 2 of the ordinance). The municipality may waive costs for
  equity or public interest (§ 4) and has to announce foreseeable costs
  beforehand; a refusal costs nothing. An objection or a lawsuit can
  cost; not checked.
- **What the municipality can answer.** Strongest: information already
  published in an easily accessible way may be pointed to (§ 5 (1)
  sentence 3). That covers what the PDFs show, not the delivery files
  and not the depth by product and account. "Not held in that format"
  fails for the delivery files; for an export of plan figures it
  depends on whether the software has one. Statistical secrecy
  (§ 10 no. 3) protects those who report, not the municipality's own
  figures. "Data not yet processed" (§ 9 (2) no. 4) fits a running year
  at most.
- **Practice.** FragDenStaat lists the municipality as public body
  7187 (`https://fragdenstaat.de/api/v1/request/?public_body=7187`);
  its three requests of 2025 fell asleep unanswered. The one objection
  (Beanstandung) the ULD raised in the period of report 44 was against
  Malente, for refusing statements on a draft Bebauungsplan; the
  municipality sued against it. Requests elsewhere for "the budget plan
  as CSV" mostly ended with the PDF or a pointer to it (Ahrensburg
  147773, Stadt Pinneberg 32149, Amt Mittelangeln 25755; the numbers
  are FragDenStaat request ids, `…/api/v1/request/<id>/`). Excel files
  came from Niedersachsen (24972) and Sachsen-Anhalt (24975). Rudersberg
  (187777) announced EUR 100 and Heidelberg (27234) EUR 381.60, and the
  requesters withdrew. Nobody in that sample of about 25 asked for the
  statistics delivery file.
- **So ask for** the delivery files of the Jahresrechnungsstatistik as
  sent, for every year still held; second, as part of the same matter,
  the standard export of plan figures; electronic delivery, notice of
  costs beforehand, and a waiver for the public purpose.

## Calendars around the municipality

| Source | Address | Format | Coverage | Licence |
|---|---|---|---|---|
| Tourist events, Tourismuszentrale Holsteinische Schweiz via destination.one *(verified)* | `https://meta.et4.de/rest.ashx/search/?experience=holsteinischeschweiz&type=Event&template=ET2014A.json&q=city:Malente&limit=500` (lighter: `ET2014A_LIGHT.json`) | JSON, no key | 38 events in Malente (172 in the whole experience); `district` filled only for Malente-Zentrum and Malkwitz | Per item: CC BY-SA 4.0 for 36 of 38, one CC BY-NC-ND; images carry their own. No published terms for keyless use |
| Tourist events, state tourism database (TA.SH) *(unverified)* | `https://opendata.schleswig-holstein.de/dataset/a7a32f11-6249-463b-aa28-bb6b229c2d8a/resource/51c3176f-f552-4be9-9a7d-1d3191f2e5a8/download/events.json.gz` | JSON, daily | Statewide; per entry `mediaLicense` | "other-open", texts and images under various CC licences. The legally cleanest route for tourist events; the portal refused our connections that day |
| Waste collection, ZVO *(verified)* | `https://www.zvo.com/api/wastecollectionNEW/calendar/cities?year=2027` → `districts?year=2027&city=54` → `streets?…&district=<id>` → `housenumbers?…&street=<id>` → `calendar/dates/<id>` (JSON) or `calendar/ical/<id>` (iCalendar) | JSON, iCalendar | All 16 localities, down to the house number; 2027 only (`year=2026` is empty) | None stated; undocumented, read from the site's widget script. The older API (`/api/wastecollection/…`, POST) is what Home Assistant's `waste_collection_schedule` uses |
| Protestant parish Malente *(verified)* | `https://kirche-malente.de/events/?ical=1`; `/wp-json/tribe/events/v1/events` | iCalendar, JSON | 25 events to 2027-03 | None stated. Services also appear in destination.one: deduplicate |
| District council Ostholstein *(verified)* | `https://www.kreis-oh.sitzung-online.de/public/ics/SiKalAbo.ics`, `/public/rss/sifuture` | iCalendar, RSS | 84 meetings to 2027-12; OParl HTTP 500 as in Malente | — |
| District press *(verified)* | `https://www.kreis-oh.de/media/rss/AktuellePressemitteilungen_1.xml` | RSS | Districtwide | — |
| Gemeindewerke Malente *(verified)* | `https://gemeindewerke-malente.de/feed/`, `/wp-json/wp/v2/ladestation` | RSS, JSON | 3 posts, 5 charging stations; no calendar | — |
| unser-malente-2030.de *(verified)* | `/feed/` | RSS | News only | — |
| 5-Seen-Fahrt | `5-seen-fahrt.de/5-seen-fahrt/` | HTML | Timetable as tables; its events are in destination.one | — |
| Kirchenkreis Ostholstein | `https://www.nordkirche.de/api/v1/events` | JSON | HTTP 401: needs a token from the Nordkirche (NAPI) | — |

Not found: evangelische-termine.de has nothing for Malente; Kurpark
Malente has no calendar of its own (it links the tourist office); no
machine-readable opening hours anywhere.

## Clubs and villages

The municipality's club register,
`https://www.malente.de/leben-erleben/freizeit-aktivitaeten/vereine-verbaende`,
lists 49 clubs on one page, without categories: each is a
`div.address-group--item` with `data-address-uid`, its fields in
`aria-label` attributes. Only 10 name a website; searching found 13 more.
`https://www.malente.de/?eID=addresses-digital-map&pid=8,958` *(verified)*
returns the town map's 81 addresses as JSON (name, street, coordinates,
`www`, `addressgroup`), but only the 17 clubs with coordinates (group
324). The register also carries private contacts' names, phones and
mail addresses: take name and website only.

| Club or village | Address | Format | Seen 2026-12-16 |
|---|---|---|---|
| Dorfverein Schönes Timmdorf *(verified)* | `https://timmdorf.de/wp-json/tribe/events/v1/events?start_date=2020-01-01`; `/events/list/?ical=1&eventDisplay=past` | JSON, iCalendar (The Events Calendar) | 28 events 2023–2026, none ahead; `/events/?ical=1` returns HTML while none are ahead |
| CDU Malente *(verified)* | `https://www.cdu-malente.de/views/view/termine/panel_pane_1/ics` | iCalendar | 2 events, next 2027-01-09; no `UID`, no `LOCATION`; `Crawl-delay: 10` |
| Landfrauen Malente (Neversfelde) *(verified)* | `https://www.landfrauen-malente.de/veranstaltungen?format=feed&type=rss` | RSS (iCagenda) | 2 events, next 2027-01-18; `pubDate` is the event start in local time labelled +0000 |
| MC Motor-Club Malente *(verified)* | `https://motocrossmalente.com/wp-json/r34icspro/v5/ics/fc670a734986aef751b705de7320244d3596a695` | iCalendar (ICS Calendar Pro) | 47 events; two weekly or monthly series (club evening, track closed), one-off dates for 2027 not yet in |
| Blood donation, DRK-Blutspendedienst Nord-Ost *(verified)* | `https://www.blutspende-nordost.de/blutspendetermine/termine.rss?radius=10&term=23714`; per event `/blutspendetermine/termine/<id>/ical.ics` | RSS, iCalendar | 8 within 10 km, one in Malente, next 2027-02-19 |
| TSV Benz-Nüchel, football *(verified)* | `https://www.fussball.de/ajax.team.matchplan/-/mode/PAGE/team-id/02M4I4Q8NC000000VS5489B2VTKNAG5C` | HTML fragment | 8 matches, next 2027-03-12; fussball.de has no API or iCalendar, scores are font-obfuscated; TSV Malente's team ids not yet looked up |
| DLRG Malente | `https://malente.dlrg.de/die-ortsgruppe/termine/termine.json?ce=1259394` | JSON (FullCalendar) | Works, empty |
| Dorfschaft Benz | WordPress with EventON | — | 503 maintenance; `/wp-json/wp/v2/ajde_events` gives titles without dates |
| Heimat- und Verschönerungsverein | WordPress with Modern Events Calendar | JSON-LD | `/wp-json/wp/v2/mec-events` without dates; dates only in each page's schema.org `Event` |

HTML only, no feed: TSV Malente, Segler-Vereinigung (SVMG), Tennisclub
RW, Schützenverein, Ostholsteiner Reiterverein, Kreisjägerschaft Eutin,
TSV Dörfergemeinschaft (Malkwitz), AWO, BUND, SoVD, DRK Ortsverein,
Kinderschutzbund, Wildpark, Schienenverkehr Malente-Lütjenburg, VHS
Eutin (course search filters by place), the volunteer fire brigades
(Bad Malente-Gremsmühlen, Timmdorf, Nüchel, Kreuzfeld). Several of
these run WordPress with a working REST API: a calendar plugin there
would give a feed at once, worth asking for. No website found for 22
entries, among them the Verschönerungsvereine of Kreuzfeld, Krummsee,
Malkwitz, Neukirchen, Nüchel and Sieversdorf; `malkwitz.de` and
`sieversdorf.de` answer 403, `buergerbus-malente.de` is parked.

Of the 16 localities only Timmdorf has a calendar of its own; for the
rest, the village is a field to derive from the place of each event (the
ZVO calendar and destination.one's `district` name some of them).

## Lake levels and other waters

The Landesamt für Umwelt (LfU) publishes every gauge as daily means since
1984-11, in cm above the gauge datum (PNP, in m NHN in the master list),
CC BY 4.0, as datasets "Wasserstand Pegel …" on the state portal.
`https://hsi-sh.de/pegel/download/<id>_w_messwerte.csv` is the data
(`;`, columns `Zeit[MEZ];wasserstand;wasserstand_status;valueType`, the
newest days `null` until checked); `https://hsi-sh.de/pegel/od/<id>_w_messwerte.json`
only describes it. `https://hsi-sh.de/pegel/hsidata/<id>W.txt` holds the
last seven days hourly; it is the HSI app's own path, no licence stated.
The master list of every gauge with UTM coordinates and active dates is
`https://hsi-sh.de/pegel/stamm_csv/pegel_stammdaten.csv`.

| Gauge | Id | Water | Daily CSV, newest value *(verified)* | Hourly |
|---|---|---|---|---|
| Kellersee | 114084 | Kellersee | 2026-12-15, 2441 cm (PNP −0.010 m) | yes, to 2026-12-16 |
| Dieksee | 114020 | Dieksee | 2026-12-07 | stale since 2026-11-19 |
| Behler See | 114237 | Behler See (Timmdorf) | 2026-12-07 | no |
| Sieversdorf | 114524 | Malenter Au | 2026-12-15; discharge (Q) daily to 2026-04 | yes, to 2026-12-16 |
| Ukleisee | 114226 | Ukleisee (Eutin side) | 2026-12-13 | no |
| Gr. Eutiner See | 114081 | Großer Eutiner See | 2026-12-15 | yes |
| Kl. Eutiner See | 114080 | Kleiner Eutiner See | 2026-12-07 | no |
| Grebin | 114296 | Schmarkau | 2026-12-07 | no |
| Eutin Neumühle | 114605 | Schwentine | 2026-12-07 | no |
| Tresdorfer See | 114508 | Tresdorfer See | 2026-12-13 | no |
| Neukirchener See | 114487 | Neukirchener See | closed 2022-05-31 | — |
| Gr. Benzer See | 114476 | Großer Benzer See | closed 2012 (last value 2011-11-13) | — |
| Malente | 114223 | Malenter Au | closed 1987 | — |

Krummsee (114470, closed 2006), Kl. Benzer See, Schwonausee and
Schierensee are in the master list as closed gauges without data.

## Environment

| Source | Address | Coverage | Licence |
|---|---|---|---|
| Bathing waters SH *(verified)* | `https://efi2.schleswig-holstein.de/bg/opendata/v_badegewaesser_odata.csv`, `v_proben_odata.csv`, `v_einstufung_odata.csv`, `v_badesaison_odata.csv`, `v_infrastruktur_odata.csv` (`\|`-separated, Latin-1) | DESH_PR_0106 Dieksee, 0107 Kellersee Malente, 0108 Behler See Timmdorf, 0109 Neukirchener See, 0110 Gr. Benzer See Benz, 0111 Krummsee; nearby 0103 Kellersee Fissau, 0113 Kellersee Sielbeck. All "ausgezeichnet" 2022–2025 | CC BY 4.0 |
| Groundwater *(verified)* | `https://umweltanwendungen.schleswig-holstein.de/GrundwasserChemie/ganglinie_download.php?inst_id=10&ortnr=100007029&von=&bis=` (Neversfelde F1; F2 is `100007030`) | 1999 on, six-hourly, about nine months behind | dl-de/by-2.0 |
| LfU Umweltatlas WFS *(verified)* | `https://umweltgeodienste.schleswig-holstein.de/WFS_UWAT` (WFS 2.0, `outputFormat=application/geo+json`) | 141 layers; in Malente's box: `nsg_5000`, `ffh_5000`, `lsg`, `spa_5000`, `naturpark`, `seen` (the Digitales Seenverzeichnis), `seen_wrrl`, `seen_chemie`, `gwmn`, `wsg_zonen`, `ueberschwemm` | CC BY 4.0 |
| Lake chemistry | `https://umweltanwendungen.schleswig-holstein.de/db/dbnuis?thema=seenprobenneu&seenummer=0178` (Kellersee; Dieksee is 0061) | HTML tables only; samples to 2026-07 | — |
| Flood hazard maps 2019 *(unverified)* | `https://opendata.schleswig-holstein.de/data/melund_wasser/HWGK_HWRK_2019_Flusshochwasser.zip` | Statewide | per portal |
| Biotope mapping SH4 *(unverified)* | `https://opendata.schleswig-holstein.de/data/lfu51/SH4_BKSH_Linien_gesamt.zip` | Statewide, SHP | CC BY 4.0 |
| Weather, DWD via Bright Sky *(verified)* | `https://api.brightsky.dev/current_weather?lat=54.17&lon=10.55`, `/weather`, `/alerts` (returns "Gemeinde Malente"), `/radar` | Point | DWD terms, attribution |
| DWD forecast and warnings *(verified)* | MOSMIX point P0348 MALENTE: `https://opendata.dwd.de/weather/local_forecasts/mos/MOSMIX_L/single_stations/P0348/kml/MOSMIX_L_LATEST_P0348.kmz`; WFS `https://maps.dwd.de/geoserver/dwd/ows` with `typeName=dwd:Warnungen_Gemeinden` and `CQL_FILTER=WARNCELLID=801055028` | Municipality | DWD |
| DWD climate stations | Malente-Bad Gremsmühlen 03145 closed; nearest active Dörnick 06163 (12.9 km), Süsel-Kesdorf 19995 (precipitation) | — | DWD |
| Pollen, UV *(verified)* | `https://opendata.dwd.de/climate_environment/health/alerts/s31fg.json`, `uvi.json` | Region "Geest, SH und HH" | DWD |
| Air quality, UBA *(verified)* | `https://luftdaten.umweltbundesamt.de/api/air-data/v4/airquality/json?…&station=1535` (v3 ends 2027-02-01) | Eutin DESH036 delivers nothing; nearest with data Bornhöved (22 km) | Attribution |

## Geodata, statistics, energy

| Source | Address | Coverage | Licence |
|---|---|---|---|
| ALKIS buildings and parcels, LVermGeo OpenGBD *(verified)* | `https://dienste.gdi-sh.de/WFS_SH_ALKIS_vereinf_OpenGBD?Request=GetFeature&Service=WFS&Version=2.0.0&gemeindeschluessel=01055028&StoredQuery_ID=GetGebByGemeinde` (also `GetFlstByGemeinde`); Atom feed `…/Atom_SH_ALKIS_vereinf_OpenGBD_01055028.xml` | 11,884 buildings, GML only | CC BY 4.0, "© GeoBasis-DE/LVermGeo SH" |
| Orthophotos, DGM1, LoD2, DTK *(verified)* | `https://geodaten.schleswig-holstein.de/gaialight-sh/_apps/dladownload/`; WMS `https://service.gdi-sh.de/WMS_SH_DOP20col_OpenGBD` | Statewide; Malente flown 2023 | CC BY 4.0 |
| Kreis Ostholstein ArcGIS *(verified)* | `https://service.kreis-oh.de/arcgis/rest/services?f=json`: `Bauleitplanung_Internet/FeatureServer` (115 Bebauungspläne for 01055028, wind, PV, land-use plans), `Internet_Karte` (natural monuments, LSG) | District | Public, **no licence stated** |
| Bebauungsplan archive *(verified)* | `http://service.kreis-oh.de/planarchiv/index.php?ort=01055028` | About 310 PDF and JPG files | — |
| Monument list Kreis Ostholstein *(unverified)* | State portal series "Denkmalliste Kreis Ostholstein", e.g. `…/resource/398d3d21-885d-483a-9ab0-7a50f3156c3d/download/kreis-ostholstein.json` | District, CSV/JSON, many versions | per portal |
| Statistikamt Nord, 8 datasets "… in Malente" *(verified)* | State portal, `q=Malente` | Population, housing, land use, business | dl-de/by-2.0 |
| Wegweiser Kommune *(verified)* | `https://www.wegweiser-kommune.de/data-api/rest/export/demografische-entwicklung+malente+2017-2024+tabelle.csv` | Municipality | CC0 |
| Destatis Gemeindeverzeichnis *(verified)* | `AuszugGV3QAktuell.xlsx` | 69.07 km², 10,842 inhabitants (2025-12-31) | dl-de/by-2.0 |
| Zensus 2022 *(verified)* | Grid: `https://www.destatis.de/static/DE/zensus/gitterdaten/Zensus2022_Bevoelkerungszahl.zip`; database API needs a free account | 100 m grid | dl-de/by-2.0 |
| Regionaldatenbank Deutschland (regionalstatistik.de) *(verified from another network)* | CSV per table and state: `https://www.regionalstatistik.de/genesisws/downloader/01/tables/<table>_01.csv`; GENESIS API with a free account | Blocks our address (403, in a browser too); tables at depth "Gemeinden" carry Malente as `01055028` | dl-de/by-2.0 |
| Marktstammdatenregister *(verified)* | Bulk `https://download.marktstammdatenregister.de/Gesamtdatenexport_<date>_<version>.zip` (3.4 GB, daily); per municipality (web UI's endpoint) `…/MaStR/Einheit/EinheitJson/GetErweiterteOeffentlicheEinheitStromerzeugung?…&filter=Gemeindeschlüssel~eq~'01055028'` | 1,288 generating units with coordinates | dl-de/by-2.0 |
| OpenStreetMap | Overpass, relation 382435 | Everything mapped | ODbL |

## Mobility, elections, administration

| Source | Address | Coverage | Licence |
|---|---|---|---|
| Timetables NAH.SH *(verified)* | State portal dataset "Fahrplandaten"; mirror `https://www.connect-info.net/opendata/gtfs/nah.sh/rjqfrkqhgu` | GTFS, daily: 38 stops `de:01055:52xx`, station `de:01055:5261` "Bad Malente-Gremsmühlen", RE83/RB84, Autokraft buses 543–545 and 3 | CC BY 4.0, "nah.sh" |
| Real time *(verified)* | `https://realtime.gtfs.de/realtime-free.pb` | GTFS-RT, Malente trips unconfirmed | CC BY-SA 4.0 |
| Charging points, BNetzA *(verified)* | `https://data.bundesnetzagentur.de/…/Ladesaeulenregister_BNetzA_<date>.csv` | 43 points in 23714 | CC BY 4.0 |
| Road works, LBV.SH *(verified)* | `https://dienste.gdi-sh.de/WFS_SH_Baustelleninformationen` (`Baustelleninformationen:Baustellenpunkte_SH`) | GML; e.g. "Malente, Dorfstr. (L55)" | CC BY 4.0 |
| Election results *(verified)*, all of them in [elections-2026-12.md](elections-2026-12.md) | `https://www.wahlen-sh.de/grw/ergebnis-download-gemeindewahl.csv`, `/ergebnis-download-kreiswahl.csv`, `/btw25/ergebnis-download-bundestagswahl_2025_sh.csv`, `/ew24_sh/ergebnis-download-europawahl_2024_sh.csv`; column keys in the `feldbezeichner` XLSX beside them | 16–17 polling-district rows each; key `010550028028` in the municipal and the European file, others elsewhere | Statistikamt Nord's terms, with the source; GovData names dl-de/by-2.0 for 2022 and 2025 |
| Services, offices, opening hours (PVOG) *(verified)* | `https://pvog.fitko.net/suchdienst/api/v8beta1/servicedescriptions?ars=010550028028&q=<term>&page=0&size=5&useArsHierarchy=true`; `/v6beta1/organisationunits/<id>/detail` | The source of malente.de's "Was erledige ich wo"; `q` required, `size` ≥ 5 | None stated for third parties |
| EU tenders, TED *(verified)* | `POST https://api.ted.europa.eu/v3/notices/search`, `buyer-name~"Malente"` | 18 notices 2017–2026 (Gemeinde, Gemeindewerke) | EU reuse |
| Day-care centres *(verified)* | `https://www.kitaportal-sh.de/api/einrichtungen` | 10 in Malente with hours and fees | The portal's internal API, no terms |

## How to use them

- **Clear to republish:** CC BY, CC0, dl-de/by and ODbL sources, with
  attribution; CC BY-SA event texts only as CC BY-SA, which the platform's
  CC BY 4.0 data cannot absorb (keep them apart or write our own summary
  and link, as [calendar.md](../ideas/calendar.md) plans).
- **Ask first:** the undocumented endpoints (ZVO, PVOG, Kita-Portal,
  hourly HSI values, the Kreis ArcGIS without licence) and every club
  site. One mail to the operator settles it.
- **Be slow:** opendata.schleswig-holstein.de refused all connections
  after about 35 quick API calls on 2026-12-16; GovData's CKAN
  (`https://ckan.govdata.de/api/3/action/package_search`) mirrors its
  catalogue.
