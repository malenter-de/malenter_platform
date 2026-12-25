# Idea: the open data portals haushalt, umwelt and wahlen

> **Status: idea, 2026-12-16 (Kyell).** Nothing built. Each portal becomes
> an application of the platform, a package of this repository with its
> own subdomain ([ARCHITECTURE.md](../../ARCHITECTURE.md), "Repository
> layout"); this file is where the idea waits until then.

## Three portals, one shape

| Portal | Holds |
|---|---|
| `haushalt.malenter.de` | The municipality's budget across every year: income and spending, by area and by year, today published only as PDF |
| `umwelt.malenter.de` | Environmental data that matters locally: waters and lake levels, drinking water, biodiversity, climate, and more as it is found |
| `wahlen.malenter.de` | Election results for Malente as far back as official ones reach, every election at every level: municipal, district, state, federal, European; down to the polling district where published. Planned in [wahlen-portal.md](wahlen-portal.md) |

All three are the same kind of thing, and are built alike:

1. **An open data portal:** every dataset as files to download and through
   an API, with its source, its licence and its history.
2. **A clear presentation for residents:** charts and maps, and for every
   dataset where it comes from, what it measures and how to read it. A
   number without context helps no one.

The data is CC BY 4.0, the code MIT (see [VISION.md](../../VISION.md), "Open").

## Interfaces

What the portals share (the data store, the APIs, the standards, the
files, MCP for AI agents, versions, how sources are added) is proposed
once for the whole platform in
[ARCHITECTURE.md](../../ARCHITECTURE.md). What is particular
to a portal stays here:

- **No sign-up for reading.** A key only if abuse ever forces rate
  limits.
- **Cadence:** the budget and the elections are daily at the most; the
  environment may need hourly data and later near real time
  (ARCHITECTURE.md, "Cadence").
- **Formats per portal:** the budget as a fact table of product and
  account (CSV, Parquet, Fiscal Data Package); the
  environment with places (GeoParquet, GeoJSON, OGC API - Features) and,
  for measurements the platform makes itself, OGC SensorThings; the
  elections as tables per polling district, joined to its area.

The budget has two research notes: the analysis of Malente's PDFs,
[budget-2026-12.md](../research/budget-2026-12.md), and the data model,
earlier platforms and the presentation,
[budget-data-model-2026-12.md](../research/budget-data-model-2026-12.md).

## Where it runs

The portal pages are static, built on every release and served by
All-Inkl, each on its subdomain in the zone at Hetzner
(`~/code/infra/hetzner_cloud`); the loader, the review views and the API
run on the platform host
([ARCHITECTURE.md](../../ARCHITECTURE.md), "Where it runs"). The source data and how it was fetched
are recorded like any dataset in `~/code/infra/datasets`.

## Open questions

- The budget: which years exist in which form, and whether the
  municipality would publish machine-readable data itself (then
  `haushalt` links there and retires, [VISION.md](../../VISION.md),
  "Close a gap, then make way").
- The elections: answered in
  [elections-2026-12.md](../research/elections-2026-12.md); what is open is
  in [wahlen-portal.md](wahlen-portal.md), "What Kyell decides".
- The environment: which sources (the state's environment agency,
  water suppliers, the district, citizen science) and under which
  licences.
  The sources found so far, elections included:
  [sources-2026-12.md](../research/sources-2026-12.md).
