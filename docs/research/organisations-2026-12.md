# Research: municipal holdings and organisations of Malente (December 2026)

> **Status:** research note of 2026-12-26. Statements marked *(verified 2026-12-26)*
> were checked directly against the archived municipal PDFs under
> `MALENTE_DE/HAUSHALT` (`2026-12-16`). Statements marked *(unverified)* were
> not verified against an external primary register (for example the commercial
> register). Feeds `instances/malente/organisations.toml`,
> `instances/malente/sources/holdings_overviews.toml`, and the `beteiligungen`
> dataset ([ARCHITECTURE.md](../../ARCHITECTURE.md), "Organisations").

## Statutory sources in the archive *(verified 2026-12-26)*

Under Schleswig-Holstein municipal budget law (`§ 6 Abs. 1 Nr. 13–17 GemHVO SH`
and `Anhang 4.4` of the annual accounts), Malente publishes five budget-plan
overviews and one annual-accounts overview of its municipal holdings:

- **Readable PDFs loaded by `instances/malente/sources/holdings_overviews.toml`**
  (12 files, 1,049 extracted facts, 218 recomputed sum checks, fiscal years
  2016–2029):
  - Budget plans 2020–2026 (`haushaltsplan_2020.pdf`, `Haushaltsplan_2021.pdf`
    through `Haushaltsplan_2026.pdf`).
  - 1st supplementary budget 2026
    (`1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2026_Seite_1-236.pdf`).
  - Annual accounts 2022–2025
    (`Jahresabschluss_2022_ohne_Teilrechnungen.pdf` through
    `Jahresabschluss_2025_ohne_Teilrechnungen.pdf`).
- **Archive gaps (not silently ignored):**
  - **Budget plan 2022 (`Haushaltsplan_2022.pdf`):** pages 73 and 75 are
    embedded raster scans without a readable text layer; `budget_pdf.holdings`
    records both pages in `HoldingsReading.skipped`. Pages 74 and 76 still read
    cleanly (39 facts, 13 sum checks).
  - **Annual accounts 2019–2021
    (`Jahresabschluss_2019/2020/2021_ohne_Teilrechnungen.pdf`):** do not carry a
    machine-readable text-layer `Anhang 4.4` holdings overview (their annex
    pages 88–92, 92–96 and 98–100 carry undecodable glyph maps or blank/raster
    pages). They are therefore omitted from `holdings_overviews.toml`; 2019–2021
    actual figures are still captured from the historical actual columns of
    budget plans 2020–2023.
  - **1st supplementary budget 2025:** contains no `§ 6 Abs. 1 Nr. 13–17`
    holdings overviews and is omitted from `holdings_overviews.toml`.

## Organisations declared in `instances/malente/organisations.toml`

Every organisation printed in the 12 readable PDFs is listed below with its
provenance.

| Key | Kind | Canonical name *(verified 2026-12-26 unless noted)* | Printed aliases / typos in archived PDFs *(verified 2026-12-26)* | Holding relation in PDFs *(verified 2026-12-26)* |
|---|---|---|---|---|
| `gemeinde-malente` | `municipality` | Gemeinde Malente (`ARS 010550028028`) | `Malente` | Reporting municipality and holder of the holdings below |
| `kurverwaltung-malente` | `municipal_enterprise` | Kurverwaltung Malente | `Kurverwaltung` | 100 % share, 350,000 EUR capital; `valid_to = 2023-12-31`, `successor -> gemeinde-malente` from `2024-01-01` (Annual Accounts 2024, Annex 4.4 fn. 2: dissolved on 31 December 2023 and transferred into the core municipal budget) |
| `gemeindewerke-malente-aoer` | `public_institution` | Gemeindewerke Malente AöR | `Gemeindewerke Malente AÖR`, `Gemeindewerke AöR`, `Gemeindewerke AÖR` | 100 % share, 1,300,000 EUR capital (Section IV, `§ 106a GO SH`) |
| `gemeindewerke-malente-gmbh` | `company` | Gemeindewerke Malente GmbH | `Gemeindewerke GmbH` | 100 % share, 25,000 EUR capital (Section III) |
| `mats-gmbh` | `company` | Malente Tourismus & Service GmbH | `MaTS GmbH` | 100 % share, 25,000 EUR capital (Section III) |
| `zweckverband-ostholstein` | `special_purpose_association` | Zweckverband Ostholstein | — | `membership` (Section II, `II. Zweckverbände`), 3.4 % share, 680,000 EUR capital in plans 2024–2026 and accounts 2022–2025 |
| `bau-und-siedlungsgenossenschaft-eutin` | `cooperative` | Bau- und Siedlungsgenossenschaft Eutin eG *(legal-form suffix `eG` unverified in municipal tables; PDF prints without `eG`)* | `Bau- und Siedlungsgenossenschaft Eutin` | 0.39 % share, 9,880 EUR capital (plan 2026 / accounts 2025) |
| `wohnungsbaugesellschaft-ostholstein` | `company` | Wohnungsbaugesellschaft Ostholstein mbH *(municipal tables print `mgH`, an obvious typo for `mbH`)* | `Wohnungsbaugesellschaft Ostholstein mgH`, `Wohungsbaugesellschaft Ostholstein mgH` | 1.63 % share, 15,400 EUR capital |
| `wankendorfer-baugenossenschaft` | `cooperative` | Wankendorfer Baugenossenschaft für Schleswig-Holstein eG *(canonical name from public cooperative registry, unverified against Handelsregister; municipal tables print historical name `Siedlungsbaugenossenschaft Wankendorf`)* | `Siedlungsbaugenossenschaft Wankendorf`, `Siedlungsbauggenossenschaft Wankendorf` | 0.01 % share, 1,280 EUR capital |
| `volksbank-eutin` | `cooperative` | Volksbank Eutin Raiffeisenbank eG *(full cooperative name unverified against Genossenschaftsregister; municipal tables print `Volksbank Eutin`)* | `Volksbank Eutin` | 0.0012 % share, 100 EUR capital |

## Explicitly unverified items

- **Commercial / cooperative register keys (`register_key`):** none of the 12
  archived municipal PDFs print court names or `HRA`/`HRB`/`GnR` numbers. All
  `register_key` fields in `instances/malente/organisations.toml` are therefore
  left unset (`null`) until verified directly against the official
  Handelsregister / Genossenschaftsregister *(unverified)*.
- **Organisation purpose summaries (`purpose_de`, `purpose_en`):** the short
  bilingual descriptions in `instances/malente/organisations.toml` summarise the
  remit described in Malente's archived budget preliminary reports and annual
  accounts; they are not verbatim commercial-register objects *(unverified
  against register extracts)*.
- **Seat areas of regional minority holdings:** `zweckverband-ostholstein`,
  `bau-und-siedlungsgenossenschaft-eutin`, `wohnungsbaugesellschaft-ostholstein`,
  `wankendorfer-baugenossenschaft`, and `volksbank-eutin` are seated outside
  Malente (district of Ostholstein / Schleswig-Holstein), so `seat_ars` is left
  unset (`null`) until external seat municipalities are added to `core.area`
  *(verified 2026-12-26)*.
