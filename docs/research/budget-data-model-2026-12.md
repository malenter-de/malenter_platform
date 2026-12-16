# Research: budget data, models and presentation (December 2026)

> **Status:** research note of 2026-12-16, from a session with Kyell. It
> answers three questions for `haushalt.malenter.de`: what to learn from
> earlier budget platforms, which exchange format and data structure to
> use, and how to present the budget so it looks modern and stays clear.
> *(verified)* means checked in that session against the source itself;
> everything else rests on the sources listed at the end. The first
> analysis, of Malente's PDFs, is
> [budget-2026-12.md](budget-2026-12.md); what was decided from this note
> is in [ARCHITECTURE.md](../../ARCHITECTURE.md).

## How bundeshaushalt.de is built *(verified)*

- Pages from the federal content management system "Government Site
  Builder", delivered through the German CDN Myra with one hour of
  cache.
- The interactive budget is a React application with D3; other charts
  on the site use Highcharts (commercially licensed, so no option here).
- Each click fetches a small JSON answer from an internal API
  (`/internalapi/budgetData?year=…&quota=target|actual&account=…`,
  `timeline`, `config`), each cached for an hour.
- Not daily: the planned budget 2026 carries
  `modifyDate: 23.12.2025`, actual figures exist up to 2025. Budget data
  changes a few times a year (adoption, supplementary budget, annual
  accounts).

The federal budget needs an API because it is large. A municipal budget
is a few thousand lines a year, small enough to ship whole to the
browser and drill into there without a server.

## Earlier platforms, and what they teach

| Platform | State | Lesson |
|---|---|---|
| OffenerHaushalt.de (OKF Germany) | Repository archived since October 2024, last commit a deprecation banner *(verified)*; it was a front end to the OpenSpending API, which was shut down | No central dependency on someone else's service; uploads without a shared classification cannot be compared; a treemap without explanation helps no one |
| Berlin's interactive budget (CityLAB, ODIS, Senate Department of Finance) | Built from OpenSpending and OffenerHaushalt; budget data also as Linked Open Data on GitHub since 2025 | A city can publish its own data openly; a front end alone is not enough |
| offenerhaushalt.at (KDZ, Austria) | Data of 1,327 of 2,095 municipalities, per a master's thesis | It works because the structure is law: every municipality books under VRV 2015 and reports in a fixed format (Statistik Austria's GHD interface), and an institution carries the platform |
| OpenBudgets.eu (EU H2020, 2015–2017) | Research project with an RDF model on the W3C Data Cube vocabulary | Linking classifications is right; a semantic-web stack is too heavy for this project |
| Visual Budget (Arlington, MA), Open Budget Oakland, DataMade | Open-source budget explorers, mostly from 2015–2017 | Treemap, time series and table side by side is the established pattern |
| USAspending.gov | Open-source front end, actively maintained *(verified)*, open API, a data model set by federal law | The reference for a modern look and for API and data model as one design |

Where this project can do better than the German predecessors:
provenance down to the PDF page, plan and actual side by side across all
years, plain-language explanations, versions instead of silent
corrections, API and MCP, and comparability through the binding
classifications. Where it cannot: breadth. That only comes when
municipalities deliver their data themselves.

## Exchange format and data structure

**No XÖV standard for publishing municipal budgets was found.** The
structure exists all the same: for the annual accounts statistics
(Jahresrechnungsstatistik) every municipality with double-entry
accounting reports its figures by product and account, in the product
framework (Produktrahmen) and chart of accounts (Kontenrahmen) of its
federal state, to the state statistical office. The legal basis is the
Finanz- und Personalstatistikgesetz (FPStatG), the delivery format
DatML/RAW, part of the XÖV-certified XStatistik; the states publish
record descriptions (Saxony's requires CSV).

**The data structure follows from it, a fact table at the finest level:**

| Column | Holds |
|---|---|
| area | the municipality's regional key (ARS) |
| year | the budget year |
| statement | result statement or financial statement (Ergebnis- or Finanzrechnung) |
| stage | plan, supplementary plan, actual, and the years of the medium-term financial plan |
| product | code in the state's product framework, version by year |
| account | code in the state's chart of accounts, version by year |
| amount | EUR |
| provenance | source document (its official address and SHA-256) and page, release version |

- **Only the finest level is stored**; every total is computed along the
  hierarchies of product and account.
- **The totals printed in the PDF are the parser's test:** a computed
  total that differs from the printed one marks a line read wrongly.
- **Product framework and chart of accounts are versioned code lists**,
  with crosswalks between versions and to the statistical positions.

**Exports:**

- **Fiscal Data Package 1.0** (CSV plus `datapackage.json`). Its budget
  terms map directly: phase approved, adjusted, executed is plan,
  supplementary plan, actual; functional classification is the product
  framework; economic classification is the chart of accounts.
- DCAT-AP.de for the catalogue; Linked Open Data as Berlin does it,
  later and optional.

**The way to make room** ([VISION.md](../../VISION.md)): if the
municipality exports the same table from its budget software, reading
PDFs ends. The table's description is what the project can hand to the
municipality as a template.

## Presentation

- **The everyday view first:** four headline figures with their course
  over the years (result, investment, debt per resident, tax income),
  then "where the money goes" as a zoomable icicle or treemap, easier to
  read than a sunburst.
- **Every product page shows plan against actual across the years**,
  where the gap is the story, with a text in plain language.
- **Without a server:** Astro with view transitions; Observable Plot
  rendered to SVG at build time; small Svelte islands with
  `d3-hierarchy` for the drill-down; Pagefind for search, its index built
  with the site; a preview image per product for sharing, built at build
  time; a table beside every chart.
- **Optional:** ECharts where much interaction is wanted with little
  code (heavier, less free in its look); DuckDB-WASM only for an
  "explore" page for experts (several megabytes).
- Colours and type from `arbo_design`, as on the landing page.

## Sources

- OffenerHaushalt: [repository](https://github.com/okfde/offenerhaushalt.de),
  [issue on the OpenSpending API shutdown](https://github.com/okfde/offenerhaushalt.de/issues/236)
- Berlin: [CityLAB, Berliner Haushaltsdaten](https://citylab-berlin.org/?p=26426),
  [berlin.de, Haushalt](https://www.berlin.de/sen/finanzen/haushalt/)
- Austria: [Statistik Austria, Gemeindehaushaltsdaten nach VRV 2015](https://www.statistik.at/ueber-uns/erhebungen/bund-laender-gemeinden/gemeindehaushaltsdaten-nach-vrv-2015),
  [master's thesis Vetter, FHV](https://opus.fhv.at/files/4640/Masterarbeit_Vetter_Stefanie.pdf)
- OpenBudgets.eu: [data model paper, CEUR-WS](https://ceur-ws.org/Vol-2044/paper22/paper22.html),
  [CORDIS 645833](https://cordis.europa.eu/project/id/645833/results/es)
- Fiscal Data Package: [specification](https://specs.frictionlessdata.io/fiscal-data-package/),
  [budget taxonomy](https://specs.frictionlessdata.io/fiscal-data-package--budgets)
- Statistics: [Statistik BW, Liefervereinbarung Finanzrechnung](https://www.statistik-bw.de/fileadmin/user_upload/Daten_melden/51_GFJ_Liefervereinbarung_Erhebungsteil_Finanzrechnung.pdf),
  [Statistik Berlin-Brandenburg, MD 71717](https://download.statistik-berlin-brandenburg.de/cbea104eb69160b5/5d084fd1e41e/MD_71717_2024.pdf),
  [Statistik Sachsen, Datensatzbeschreibung](https://www.statistik.sachsen.de/download/online-melden/muster_statistik-sachsen_finanzen-jahresrechnung_datensatzbeschreibung.pdf)
- Explorers: [Visual Budget](https://icos.urenio.org/applications/visual-budget/),
  [Open Budget Oakland](https://github.com/openoakland/openbudgetoakland),
  [USAspending website](https://github.com/fedspendingtransparency/usaspending-website)
