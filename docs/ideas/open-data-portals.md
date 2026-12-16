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
| `wahlen.malenter.de` | Election results for Malente from 2020 on, every election at every level: municipal, district, state, federal, European; down to the polling district where published |

All three are the same kind of thing, and are built alike:

1. **An open data portal:** every dataset as files to download and through
   an API, with its source, its licence and its history.
2. **A clear presentation for residents:** charts and maps, and for every
   dataset where it comes from, what it measures and how to read it. A
   number without context helps no one.

The data is CC BY 4.0, the code AGPL-3.0 (see [VISION.md](../../VISION.md), "Open").

## Interfaces

What the portals share (the data store, the APIs, the standards, the
files, MCP for AI agents, versions, how sources are added) is proposed
once for the whole platform in
[ARCHITECTURE.md](../../ARCHITECTURE.md). What is particular
to a portal stays here:

- **No sign-up for reading.** A key only if abuse ever forces rate
  limits.
- **Formats per portal:** the budget as tables (CSV, Parquet); the
  environment with places (GeoParquet, GeoJSON, OGC API - Features) and,
  for measurements the platform makes itself, OGC SensorThings; the
  elections as tables per polling district, joined to its area.

The budget has an interim analysis of its own:
[research/budget-2026-12.md](../research/budget-2026-12.md).

## Where it runs

On sapling, the Hetzner VM (`~/code/infra/hetzner_cloud`), with a
subdomain each in the zone there. The source data and how it was fetched
are recorded like any dataset in `~/code/infra/datasets`.

## Open questions

- The budget: which years exist in which form, and whether the
  municipality would publish machine-readable data itself (then
  `haushalt` links there and retires, [VISION.md](../../VISION.md),
  "Close a gap, then make way").
- The elections: the official results come from the municipality, the
  district's and the state's returning officers (Statistikamt Nord); which
  of them publish machine-readable files, and from which year on.
- The environment: which sources (the state's environment agency,
  water suppliers, the district, citizen science) and under which
  licences.
