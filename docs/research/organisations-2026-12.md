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
  (12 files, fiscal years 2016–2029; `licence` on the source is left unset /
  `null`, matching `budget_documents.toml`, because the municipality's PDFs
  carry no open-licence notice; our own released dataset remains `CC-BY-4.0`):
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
    cleanly.
  - **Annual accounts 2019–2021
    (`Jahresabschluss_2019/2020/2021_ohne_Teilrechnungen.pdf`):** do not carry a
    machine-readable text-layer `Anhang 4.4` holdings overview (their annex
    pages 88–92, 92–96 and 98–100 carry undecodable glyph maps or blank/raster
    pages). They are therefore omitted from `holdings_overviews.toml`. From the
    historical columns of budget plans 2020–2023 (and `Anhang 4.4` of accounts
    2022), 2019–2021 actuals are available for loans (`Nr. 15`), holder
    payments (`Nr. 13`), and municipality-wide total debt (`Nr. 17`), plus 2021
    actual results; there are no readable printed actual `result` figures
    before 2021 and no readable printed actual `capital` or `share_pct` figures
    before 2022 (the first readable annual accounts).
  - **1st supplementary budget 2025:** contains no `§ 6 Abs. 1 Nr. 13–17`
    holdings overviews and is omitted from `holdings_overviews.toml`.

## Organisations declared in `instances/malente/organisations.toml` *(verified 2026-12-26)*

Every canonical name and every purpose statement in `organisations.toml` comes
directly from the archived PDFs cited below. Where no page in the archive states
a business remit, `purpose_de` / `purpose_en` is restricted strictly to the
organisation's kind and statutory section.

| Key | Kind | Canonical name and archive citation | Printed aliases / typos in archived PDFs | Purpose citation & holding relation |
|---|---|---|---|---|
| `gemeinde-malente` | `municipality` | `Gemeinde Malente` (`ARS 010550028028`; `Haushaltsplan_2024.pdf` p. 54, `Jahresabschluss_2025_ohne_Teilrechnungen.pdf` p. 35) | `Malente` | Reporting municipality and holder of the holdings below |
| `kurverwaltung-malente` | `municipal_enterprise` | `Kurverwaltung Malente` (`Haushaltsplan_2024.pdf` p. 15, p. 58; `Haushaltsplan_2026.pdf` p. 74) | `Kurverwaltung` | Purpose (`Haushaltsplan_2024.pdf` p. 15): tasks associated with spa operations; dissolved on 31 December 2023 and transferred into the municipal budget (`Jahresabschluss_2024_ohne_Teilrechnungen.pdf` p. 38 fn. 2; `Jahresabschluss_2025_ohne_Teilrechnungen.pdf` p. 35 fn. 2). Section I, 100 % share, 350,000 EUR capital; `valid_to = 2023-12-31`, `successor -> gemeinde-malente` from `2024-01-01` |
| `gemeindewerke-malente-aoer` | `public_institution` | `Gemeindewerke Malente AöR` (`Haushaltsplan_2024.pdf` p. 15) | `Gemeindewerke Malente AÖR`, `Gemeindewerke AöR`, `Gemeindewerke AÖR` | Purpose (`Haushaltsplan_2024.pdf` p. 15): water supply, energy supply, electricity grid operation, energy certificates, advice and development of e-mobility charging stations. Section IV (`§ 106a GO SH`), 100 % share, 1,300,000 EUR capital (`Jahresabschluss_2025_ohne_Teilrechnungen.pdf` p. 35) |
| `gemeindewerke-malente-gmbh` | `company` | `Gemeindewerke Malente GmbH` (`Haushaltsplan_2024.pdf` p. 15, p. 54; `Jahresabschluss_2025_ohne_Teilrechnungen.pdf` p. 35) | `Gemeindewerke GmbH` | Purpose (`Haushaltsplan_2024.pdf` p. 15): supplying customers with electricity, gas, heat and energy services and operating the corresponding supply networks. Section III, 100 % share, 25,000 EUR capital |
| `mats-gmbh` | `company` | `Malente Tourismus & Service GmbH` (`Haushaltsplan_2024.pdf` p. 15; `Jahresabschluss_2025_ohne_Teilrechnungen.pdf` p. 35) | `MaTS GmbH` | Purpose (`Haushaltsplan_2024.pdf` p. 15; `Haushaltsplan_2026.pdf` p. 58): operates Tourist Information Malente, offers tourism services (accommodation booking, ticket and event sales) and administers the spa levy. Section III, 100 % share, 25,000 EUR capital |
| `zweckverband-ostholstein` | `special_purpose_association` | `Zweckverband Ostholstein` (`Haushaltsplan_2024.pdf` pp. 38, 54; `Jahresabschluss_2025_ohne_Teilrechnungen.pdf` pp. 20, 35) | — | Purpose (`Haushaltsplan_2024.pdf` p. 38; `Haushaltsplan_2026.pdf` p. 48): association to which Malente transferred wastewater disposal (`Abwasserbeseitigung`). `membership` (Section II, `II. Zweckverbände`), 3.4 % share, 680,000 EUR capital |
| `bau-und-siedlungsgenossenschaft-eutin` | `cooperative` | `Bau- und Siedlungsgenossenschaft Eutin eG` (balance-sheet list of holdings/loans: `Jahresabschluss_2022_ohne_Teilrechnungen.pdf` p. 38, `Jahresabschluss_2023_ohne_Teilrechnungen.pdf` p. 20, `Jahresabschluss_2024_ohne_Teilrechnungen.pdf` p. 22, `Jahresabschluss_2025_ohne_Teilrechnungen.pdf` p. 20) | `Bau- und Siedlungsgenossenschaft Eutin` | No purpose text in archive; `purpose_de`/`purpose_en` kept to kind + Section III (`Jahresabschluss_2025_ohne_Teilrechnungen.pdf` p. 35). 0.39 % share, 9,880 EUR capital |
| `wohnungsbaugesellschaft-ostholstein` | `company` | `Wohnungsbaugesellschaft Ostholstein mbH` (`Jahresabschluss_2022_ohne_Teilrechnungen.pdf` pp. 38, 54; `Jahresabschluss_2023_ohne_Teilrechnungen.pdf` pp. 20, 36; `Jahresabschluss_2024_ohne_Teilrechnungen.pdf` p. 22; `Jahresabschluss_2025_ohne_Teilrechnungen.pdf` pp. 20, 35) | `Wohnungsbaugesellschaft Ostholstein mgH`, `Wohungsbaugesellschaft Ostholstein mgH` | No purpose text in archive; `purpose_de`/`purpose_en` kept to kind + Section III (`Jahresabschluss_2025_ohne_Teilrechnungen.pdf` p. 35). 1.63 % share, 15,400 EUR capital |
| `wankendorfer-baugenossenschaft` | `cooperative` | `Wankendorfer Baugenossenschaft für Schleswig-Holstein eG` (`Jahresabschluss_2025_ohne_Teilrechnungen.pdf` p. 35, Annex 4.4 Section III Nr. 3; `Wankendorfer Baugenossenschaft e.G.` on `Jahresabschluss_2022` p. 38, `Jahresabschluss_2023` p. 20, `Jahresabschluss_2024` p. 22, `Jahresabschluss_2025` p. 20) | `Wankendorfer Baugenossenschaft e.G.`, `Siedlungsbaugenossenschaft Wankendorf`, `Siedlungsbauggenossenschaft Wankendorf` | No purpose text in archive; `purpose_de`/`purpose_en` kept to kind + Section III (`Jahresabschluss_2025_ohne_Teilrechnungen.pdf` p. 35). 0.01 % share, 1,280 EUR capital |
| `volksbank-eutin` | `cooperative` | `Volksbank Eutin Raiffeisenbank eG` (`Haushaltsplan_2024.pdf` p. 54; `Volksbank Eutin Raiffeisenbank e.G.` on `Jahresabschluss_2022` pp. 18, 19, 38; `Jahresabschluss_2023` p. 20; `Jahresabschluss_2024` p. 22; `Jahresabschluss_2025` p. 20) | `Volksbank Eutin`, `Volksbank Eutin Raiffeisenbank e.G.` | No purpose text in archive; `purpose_de`/`purpose_en` kept to kind + Section III (`Jahresabschluss_2025_ohne_Teilrechnungen.pdf` p. 35). 0.0012 % share, 100 EUR capital |

## Explicitly unverified items and operational notes

- **Commercial / cooperative register keys (`register_key`):** none of the 12
  archived municipal PDFs print court names or `HRA`/`HRB`/`GnR` numbers. All
  `register_key` fields in `instances/malente/organisations.toml` are therefore
  left unset (`null`) until verified directly against the official
  Handelsregister / Genossenschaftsregister *(unverified)*.
- **Seat areas of regional minority holdings:** `zweckverband-ostholstein`,
  `bau-und-siedlungsgenossenschaft-eutin`, `wohnungsbaugesellschaft-ostholstein`,
  `wankendorfer-baugenossenschaft`, and `volksbank-eutin` are seated outside
  Malente (district of Ostholstein / Schleswig-Holstein), so `seat_ars` is left
  unset (`null`) until external seat municipalities are added to `core.area`
  *(verified 2026-12-26)*.
- **Core-table retention on config edits (`LOW-8`):** `malenter_loader` holds
  no `DELETE` privilege on `core.organisation` (so foreign keys from historical
  `holding_fact` rows stay valid). Merging two periods in `organisations.toml`
  into one leaves the unused older row in `core.organisation`, while `release()`
  filters strictly to the configured `(key, valid_from)` periods and refuses to
  release if `organisations.toml` and `core.organisation` are out of sync. A
  `seat_ars` not present in `core.area` or a `source_document` not yet loaded
  for the municipality resolves to `NULL` until that area or document is loaded.
