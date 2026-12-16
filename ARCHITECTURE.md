# Architecture

> **Status: TO-BE, proposal of 2026-12-16.** Nothing built beyond the
> repository itself. It gathers what the applications behind
> `malenter.de` need in common, so that the first one is built on a base
> the others can share. Each point becomes a decision when the first
> application needs it; the open ones are listed at the end. The
> applications are described in [docs/ideas/](docs/ideas/), the reason
> for all of it in [VISION.md](VISION.md).

## Repository layout

Decided 2026-12-16 (Kyell): **two repositories**, each from the house
template that fits it.

| Repository | Template | Holds |
|---|---|---|
| `~/code/web/malenter.de` | `copier_site_plain` + `arbo_site_kit` | The landing page at `malenter.de`, nothing else. Static, deployed by FTP to All-Inkl. |
| `~/code/apps/malenter_platform` (this one) | `copier_repo`, kind `monorepo` | Everything behind the subdomains: vision, roadmap, architecture and ideas of the whole project; the data platform; the applications |

Inside this repository, a uv workspace under `packages/`:

| Package | Holds |
|---|---|
| `malenter` | The core: the `core` schema and the column declarations, the loader, versions, snapshots, the job table |
| one per application (`haushalt`, `rat`, `termine`, `wahlen`, `umwelt`) | Its domain schema, its API routes, its review views; added when the application is built |
| later `api`, `mcp` | The served interfaces, once two applications share them |

Sources are directories `sources/<id>/` (see "Sources as plugins").

- **An application depends on the core, never on another application.**
  **Why:** the applications are to stay separable: one can be retired
  when the municipality offers the same thing itself, without touching
  the others.
- **Every application keeps its own subdomain and, once it processes
  personal data, its own privacy statement** (the landing page's
  `AGENTS.md`, "The platform").

**Why two and not one:** `copier_site_plain` owns the root of its
repository (its workflows, hooks and gate), so a site cannot live in a
subdirectory of another repository; and the landing page is deployed
somewhere else (All-Inkl) than the platform (sapling). **Why not one
per application:** the applications share one database schema, one
loader and one server; a shared schema over several repositories has no
single owner for its migrations.

`copier_repo`'s monorepo carries one web package, `web/`. Whether the
public frontends live there (as one pnpm workspace) or as sites of their
own from `copier_site_plain` is an open decision (below).

## What the base has to carry

- **Several applications, one body of data.** Budget, council, calendar,
  elections and environment each get a subdomain, but their questions
  cross: turnout per polling district beside spending per village, a
  council decision beside the budget line it changed. The data is built
  so that these joins work from the start.
- **Open by default.** Everything in the data store is public and
  readable without an account. Personal data lives elsewhere (see
  "What stays out").
- **Three kinds of reader, served equally:** residents (pages, charts,
  maps), programs (REST, files, standards) and AI agents (MCP, `llms.txt`,
  self-describing interfaces). An agent is a first-class reader, not an
  afterthought.
- **Every number traces back to its source:** where it was fetched, when,
  under which licence, and which version of a record it is.
- **Others can add sources.** A new source arrives as a pull request on
  GitHub, written by a person or by their agent, and is merged after
  review.

## The layers

```
sources (council system, feeds, PDFs, state portal, ...)
  │  one plugin per source: fetch → raw files (immutable, hashed)
  ▼                         transform → rows against a declared table
loader (the core: validates, versions, loads)
  ▼
Postgres + PostGIS        one database, one schema per domain + `core`
  ├─ REST + OpenAPI       programs, the applications' own frontends
  ├─ standards            OParl, OGC API Features, DCAT-AP.de, iCalendar
  ├─ MCP server           AI agents
  └─ file snapshots       CSV, Parquet, GeoParquet, GeoJSON
  ▼
frontends, one per subdomain
```

## The data store

**One Postgres database with PostGIS for all open data**, one schema per
domain and one shared schema:

| Schema | Holds |
|---|---|
| `core` | What every domain refers to: the areas, the sources, the dataset catalogue, the versions |
| `haushalt`, `rat`, `termine`, `wahlen`, `umwelt` | One domain each; a table refers to `core` for its area, its source and its time |
| `intake` | Work in progress that is never published: proposals waiting for review (the calendar's), failed loads, scraper state |

**The joins come from shared keys, not from the shared database.** The
`core` tables are the most important decision of the platform:

- **Areas** with geometry and a validity period: the municipality, its
  villages, its polling districts, and whatever other division a source
  uses. A polling district that was redrawn in 2023 is two rows, each
  valid for its years. Every domain table names its area by a `core` key,
  never by a name of its own.
- **The official municipality key (AGS) in every table from the first
  one**, even while there is only Malente. **Why:** if the platform ever
  carries a second municipality, the AGS column is the whole of the
  multi-tenancy that open data needs; added later, it is a migration of
  every table.
- **Sources:** address, licence, terms of use, how often read, who looks
  after it.
- **The dataset catalogue:** one row per dataset with title, description,
  licence, source, coverage in space and time. The DCAT-AP.de feed, the
  `search_datasets` tool and the portal pages are all generated from it.

**Versions:** records are never overwritten. A correction is a new
version with the time it was loaded and the source file it came from;
"current" is a view. A published snapshot is a file under a URL derived
from its content hash, so a link to it never changes meaning.

**One declaration describes every column.** Per table a YAML file names
each column with description, unit, allowed codes and source. From it
come the migration's `COMMENT ON` statements (so an agent reading the
database over SQL sees them), the field descriptions in the OpenAPI
document, the metadata of every Parquet field and the data dictionary
page. **Why:** a description written four times drifts four ways; this
is the pattern `arbosphere` already runs (`spec/tables/`, checked by its
gate).

**Roles:** an owner role for migrations, a loader role that writes
domain schemas, and a public read-only role that sees views only, with a
statement timeout and a row limit. `intake` is granted to no reader.

## What stays out of that database

| Part | Where | Why |
|---|---|---|
| **Participation** (accounts, votes, signatures, petitions) | An existing participation platform in its own database: Decidim, CONSUL Democracy or adhocracy+ | Personal data with deletion periods, identity checks, moderation and a different threat model. These platforms are used by German municipalities and bring all of it, multi-tenancy included (Decidim hosts several organisations). Results flow back as aggregates into the open data. |
| **Editorial content** ("voices from local politics", explanations, news) | Markdown in the frontend's repository (Astro content collections) | Content, not data: versioned in git, changed by pull request, in the stack the landing page already has. |
| **Discussion** | Not built: the participation platform's debates, or GitHub Discussions | The cost of a discussion page is moderation, not code. |
| **The calendar's dates** | **In the open data store** (`termine`), published as iCalendar feeds and through the API | Public meeting dates are open data. Only the review queue of AI proposals is internal, in `intake`. |
| **Secrets and accounts of the operators** | `secret-session` and Bitwarden, by the house rules | Nothing that can change something is stored beside the data. |

A tenant model is needed for participation only, and only once more than
one municipality or association administers its own. Open data needs the
AGS column and nothing more.

## Sources as plugins

A source is a directory `sources/<id>/` in the platform repository:

- `source.toml`: address, licence, terms of use and where they were read,
  how often it is fetched, the tables it fills, who looks after it.
- `fetch()`: downloads the raw files and stores them unchanged with their
  SHA-256. A source with a feed (iCalendar, RSS, CKAN, OParl) is read as
  a feed, not scraped.
- `transform()`: turns raw files into rows of a declared table. Its
  output is validated against the declaration; a row that does not fit
  fails with the column and the reason.
- Tests run on recorded raw files, without network.

The rules that make contributions from strangers and their agents safe:

- **A plugin never touches the database and never sees a credential.**
  The core loads what a plugin returns. A plugin runs in a container that
  reaches only the hosts its `source.toml` declares.
- **A new source for an existing table and a new table are two different
  reviews.** The first is checked by the gate and a reviewer; the second
  changes the shared schema and needs Kyell's decision.
- **The legal check stays with a person:** licence, terms of use, the
  database right (§ 87b UrhG) and personal data in the source.
- **Built for agents to contribute:** `just new-source` lays out the
  directory, the repository's `AGENTS.md` says how a source is written,
  and every gate finding names the file, the line and the fix. An agent
  that can read the finding can finish the pull request without asking.

## Loading and jobs

- **The pipeline is the same for every source:** fetch → raw file with
  hash → transform → validate → load as a new version → refresh the
  affected snapshots and catalogue rows.
- **Jobs live in Postgres** (a job table with claim and lease, or a
  library on Postgres such as Procrastinate); no second service for a
  queue. Fetches run on the schedule in `source.toml`.
- **AI extraction proposes, a person decides.** Where a language model
  reads unstructured input (the calendar), its output lands in `intake`
  with the source beside it and reaches a public table only by a person's
  click. The site names where AI is used.

## Interfaces

### REST and OpenAPI

FastAPI with Pydantic, one OpenAPI document per application, committed
and checked by the gate against the code. Every operation has an id, a
summary, a description, examples, and its error responses as RFC 9457
problem details. Every error says what to do instead: an unknown code
lists the allowed ones, an unknown column names the existing ones. The
document declares its authentication even when reading needs none, and a
breaking-change check (`oasdiff` against `main`) runs in CI. Filtering,
paging and stable identifiers per dataset and per record.

### Standards, so existing tools work

| Domain | Standard | Note |
|---|---|---|
| Council | **OParl** | Malente's council system has OParl but does not serve it. The platform serves what it reads from the council system as OParl, so tools such as Meine-Stadt-Transparent work on it unchanged. |
| Geodata | **OGC API – Features** | Served by **pygeoapi** from PostGIS, not built by hand. |
| Measuring stations | **OGC SensorThings API** | Only for measurements the platform itself makes; data that the state already publishes (lake levels) is linked, not served again. |
| Catalogue | **DCAT-AP.de** | Generated from `core`, so the datasets can be listed on GovData and the state's open data portal. |
| Dates | **iCalendar** | One feed per audience. |

### Files

Each dataset as CSV (for everyone), Parquet (for analysis), GeoParquet and
GeoJSON (anything with a place), with field metadata from the declaration
and a licence file beside it. Snapshots lie in object storage under
content-hash URLs; DuckDB can query them over HTTP without downloading
them whole.

### MCP for agents

One MCP server for the whole platform, reading only at first:

| Tool | Does |
|---|---|
| `search_datasets(query, area?, period?)` | Searches the catalogue |
| `describe_dataset(id)` | Columns with descriptions and units, licence, source, coverage, a few sample rows |
| `query(sql)` | Read-only SQL on the public views, with timeout and row limit |
| `get_area(name or key)` | Resolves a village, a polling district or a municipality to its `core` key and geometry |
| A few domain tools | Where a question is frequent and SQL is clumsy: the next meetings of a committee, the agenda of a meeting, a budget line across years |

The tool descriptions come from the same declaration as everything else.
Errors return as tool errors with the fix in the text. Write tools
(proposing a date, reporting an error in a record) come later, and what
they write lands in `intake` for review.

### Being found

Every subdomain has an `llms.txt` that names its datasets, its OpenAPI
document and the MCP endpoint, and pages with `schema.org/Dataset`. The
temporary block on crawlers and AI agents (the landing page's `AGENTS.md`, "Before the site
goes live") ends at launch.

## Stack

| Part | Proposal |
|---|---|
| Database | PostgreSQL with PostGIS |
| Backend, loader, plugins, MCP | Python: FastAPI, Pydantic, the official MCP SDK, DuckDB and Polars for transforms and snapshots |
| Geodata service | pygeoapi |
| Frontends | Astro, as the landing page; interactive parts as Svelte islands, or SvelteKit where an application is mostly interactive; charts and maps with `arbo_design` and MapLibre |
| Types in the frontend | Generated from the OpenAPI document (`openapi-typescript`), never written by hand |
| Hosting | sapling at Hetzner, object storage for snapshots |
| Repository | See "Repository layout" |

Rust has no part yet. It enters only where a measured hot path in Python
misses its budget, as a Python package built with PyO3 and maturin, the
rule `arbosphere` follows.

## Patterns to take from arbosphere

`~/code/apps/arbosphere` already runs much of this; take the patterns,
not a dependency on that application:

- the column declaration and what is generated from it (`spec/tables/`);
- a wrapper that refuses a route without id, description and problem
  codes (`operation()` in the server's `http/operations.py`);
- problem details with stable codes and the allowed values in the error;
- the Parquet and GeoParquet writers with unit and code list per field;
- snapshots under content-hash URLs with a manifest;
- the job table with claim and lease;
- the MCP adapter's design (`spec/features/ft-75-mcp-adapter.md`):
  task-level tools generated from the OpenAPI document, what an agent
  writes is a proposal.

## Open decisions

1. **Where the public frontends live:** in `web/` of this repository,
   one pnpm workspace with a package per subdomain, or as sites of their
   own from `copier_site_plain`, static on All-Inkl beside the landing
   page and reading the API on sapling. The review and upload views of
   the operators are server-rendered from the application package
   (Jinja and htmx, as the budget analysis proposes) either way.
2. **Which participation platform**, and whether it is hosted by the
   project or by a provider.
3. **Domain:** `malenter.de` for Malente alone, or a wider name such as
   `kommunal-digital.de` with one subdomain per municipality. The AGS in
   every table keeps both open.
4. **Read-only SQL for agents:** on the live database through the public
   role, or on DuckDB over the published snapshots, which keeps every
   query off the database.
5. **Which application comes first.** The council (OParl from the
   council system's stable pages) has the most reachable data; the budget
   needs its PDFs read first.
