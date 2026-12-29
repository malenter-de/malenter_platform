# malenter_platform

> The open data platform behind [malenter.de](https://malenter.de): the
> budget, the council, local dates, elections and environmental data of
> Malente, as open data, through APIs and clearly explained.

**Status (2026-12-22):** The first application is live as a prototype at
[haushalt.malenter.de](https://haushalt.malenter.de): budget plans 2020
to 2026, the annual accounts 2019 to 2025 and the 1st supplementary
budget 2026, in German and English. Beside the pages it serves the
released datasets of the budget, the population and the official finance
statistics under `/daten/` (files and frozen read-API answers),
`/openapi.yaml` and `/llms.txt`. The landing page lives in its own
repository at [malenter.de](https://malenter.de).

- **Built:** `packages/malenter/` (database and its migrations,
  shared instance, load, release, freeze and CLI mechanics,
  `malenter.discover`),
  [`packages/haushaltsrecht/`](packages/haushaltsrecht/README.md) (state
  municipal budget law — model forms, row semantics, product framework, chart
  of accounts, code rules, one `StateProfile` per state),
  [`packages/budget_pdf/`](packages/budget_pdf/README.md) (reads budget
  plans, supplementary budgets and pages drawn as outlines using the
  `StateProfile` it is given; checks every total),
  [`packages/kslplus/`](packages/kslplus/README.md) (reads the single accounts
  a KSLplus budget portal answers with), `packages/haushalt/` (load,
  register, release, freeze, answers), `packages/bevoelkerung/` and
  `packages/finanzstatistik/` (load, release, answers), the budget portal
  `web/haushalt/`, its deploy and its daily check
  ([docs/development/deploy.md](docs/development/deploy.md)).
  The platform's login service is in `packages/login_service/` and `deploy/login/`
  and runs on a workstation only
  ([docs/development/login-service.md](docs/development/login-service.md)).
- **Not built yet:** a running API server, the MCP server, the other
  datasets of the vision (council, calendar, elections, environment),
  balance sheets, the overall plans of the yearly plans, and database
  tests in CI.

Why it exists: [VISION.md](VISION.md); what comes:
[ROADMAP.md](ROADMAP.md); how it is built:
[ARCHITECTURE.md](ARCHITECTURE.md); the parts one by one:
[docs/ideas/](docs/ideas/).

**Author:** Kyell Jensen · **Licence:** code MIT, data CC BY 4.0

## Quickstart

This repository is operated through [just](https://github.com/casey/just)
(with [uv](https://github.com/astral-sh/uv) for Python and pnpm for the
web packages). Reading or loading downloaded files (budget PDFs, official
workbooks/CSVs and proof checks) also requires
[bubblewrap](https://github.com/containers/bubblewrap) (`bwrap`, installed via
`sudo dnf install bubblewrap` on Fedora or `sudo apt install bubblewrap` on
Debian/Ubuntu) with unprivileged user namespaces enabled.

```bash
# 1. Build the virtual environment, install web dependencies and wire git hooks
just setup

# 2. List every recipe available in this repository
just --list
```

## Guides

How to run the database, pipelines, sources and tests:

- [docs/development/database.md](docs/development/database.md) — start, migrate and test the local Postgres + PostGIS database
- [docs/development/budget-pipeline.md](docs/development/budget-pipeline.md) — from budget PDF to release folder and frozen API answers
- [docs/development/population-pipeline.md](docs/development/population-pipeline.md) — from official population workbooks to a release folder with answers
- [docs/development/sources.md](docs/development/sources.md) — check sources and archive originals
- [docs/development/testing.md](docs/development/testing.md) — test tiers, markers and database tests
- [docs/development/commit.md](docs/development/commit.md) — commit conventions

## Structure

- `packages/` — Python uv workspace: `malenter` (core), `haushaltsrecht` (state municipal budget law), `budget_pdf` (PDF reader), `kslplus` (budget-portal reader), `election_files` (election-file reader), `event_feeds` (calendar and event-list reader), `haushalt` (budget pipeline), `bevoelkerung` (population pipeline), `finanzstatistik` (official finance-statistics pipeline), `termine` (calendar storage and checks); see [docs/monorepo.md](docs/monorepo.md)
- `web/haushalt/` — static Astro budget portal for `haushalt.malenter.de`
- `instances/malente/` — municipality configuration, source definitions and public `corrections.toml`
- `spec/` — database table declarations, OpenAPI contracts and release folder specifications
- `deploy/` — container and Compose files for the local database
- `docs/` — architecture, ideas, research notes and development guides

## Quality checks

```bash
just fix      # format and apply safe lint fixes
just check    # static gate (lockfile, formatting, linting, typing, dependencies)
just test     # unit + integration tests
just ci       # static gate and all test tiers
just push     # just ci on a clean tree, then push and mark the commit as proved
```

## Workspace (generated data)

Generated output (such as `budget_pdf` CSV exports or release folders)
goes to `_workspace/`, which is gitignored and fully regenerable. To wipe
and rebuild the environment:

```bash
just nuke
just setup
```
