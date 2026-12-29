# AGENTS.md

What applies in this repository. Tools and versions are pinned in the files
that define them — `pyproject.toml`, `.python-version`, `justfile`,
`scripts/check.py` — and are not restated here. Run `just check`, the static
gate, before every commit.

👤 **Human?** Read **[README.md](README.md)** for overview and quick start.

**Commit default:** execute — atomic commits and their push without asking
(Kyell, 2026-12-16).

## 1. What this project is

The open data platform behind `malenter.de`: sources, loader, API and MCP
for the budget, council, calendar, elections and environment of Malente,
and the home of the whole project's vision, roadmap, architecture and
ideas. The landing page itself is `~/code/web/malenter.de`, a site of its
own ([ARCHITECTURE.md](ARCHITECTURE.md), "Repository layout").

- **Built so far:** `malenter` (`discover`, `db` with its
  migrations, and shared instance, load, release, freeze and CLI mechanics);
  [`haushaltsrecht`](packages/haushaltsrecht/README.md) (state municipal budget
  law — model forms, row semantics, product framework, chart of accounts, code
  rules, one profile per state);
  [`budget_pdf`](packages/budget_pdf/README.md) (reads plans,
  supplementary budgets and pages drawn as outlines using the state profile it
  is given; checks every total);
  [`kslplus`](packages/kslplus/README.md) (pure reader for a KSLplus budget
  portal's answers: every account of a plan or supplementary budget);
  [`election_files`](packages/election_files/README.md) (pure reader for
  official federal, state, county, municipal and `wahlen-sh.de` election files
  into the neutral JSON reading);
  [`event_feeds`](packages/event_feeds/README.md) (pure reader for calendars
  and event lists into the neutral JSON reading);
  [`termine`](packages/termine/README.md) (calendar schema, source declarations,
  transactional reading loader, series unfolding, single-date checks, places,
  categories, cross-source matching, corrections, source status,
  `published.termine_*` release, frozen API answers, independently verified
  `.ics`/RSS feeds and atomic contract-scoped upload);
  [`login_service`](packages/login_service/README.md) (runs the ready-made login service of
  `deploy/login/`: start, declared rights, encrypted backup; on no host yet);
  `haushalt` (load, register, release, freeze, answers);
  [`beteiligungen`](packages/beteiligungen/README.md) (organisations,
  relations, yearly holding facts from statutory overviews, printed-sum and
  cross-document conflict checks, release, answers and freeze against
  `spec/api/beteiligungen.openapi.yaml`); `bevoelkerung`
  and `finanzstatistik` (load, release, freeze, answers);
  [`wahlen`](packages/wahlen/README.md) (internal `wahlen` schema, transactional
  loader, DB read-back, pipeline wiring, places, parties, checks, answers,
  freeze, and `published.wahlen_*` release with CSV/Parquet/manifest and frozen
  `api/`); the budget portal
  `web/haushalt/` (live as a prototype at `haushalt.malenter.de` with frozen
  answers); the elections portal `web/wahlen/` (Start, All elections, One
  election, Places, One place, Over the years, Turnout, Council, Dates with
  `.ics`, Direct votes, Data, Ask AI `/ki-fragen/` and `/en/ask-ai/`, Method,
  Glossary, plain-text AI briefs `/wahlen-kompakt.txt` / `/wahlen-<part>.txt`
  and English twins, `/aktuell.json`, fixed `/daten/wahlen/aktuell/` rewrite,
  `/llms.txt`, `/en/llms.txt`, and `/openapi.yaml`, against
  `spec/api/wahlen.openapi.yaml`); and the deploy
  workflow `.github/workflows/haushalt.yml`. A running
  API server, the MCP server and the other datasets of
  [ARCHITECTURE.md](ARCHITECTURE.md) are still the plan; a decision in it
  is Kyell's, and the commit that changes one changes the document with
  it.
- **An application package depends on the core package `malenter`,
  never on another application.** **Why:** each application is to be
  retired on its own once the municipality offers the same
  ([VISION.md](VISION.md), "Close a gap, then make way").
- **Package code names no municipality.** Malente is configuration
  under `instances/malente/`. **Why:** the code is to serve any
  municipality, cloned or in a shared database
  ([ARCHITECTURE.md](ARCHITECTURE.md), "One platform, many
  municipalities").
- **No code names a machine, and nothing is built smaller for one.** A
  service runs as a container and reads the addresses of the others
  from its configuration; which host carries it today is
  ARCHITECTURE.md, "Where it runs". **Why:** the platform is to move
  whole to one large VM by a dump and the same compose file, and a
  design bent to a small machine would have to be bent back first
  (Kyell, 2026-12-17).
- **Nothing leaves the internal database but a released dataset
  version**, and no one outside the platform connects to it, agents
  included. **Why:** some sources are not cleared when first read, and
  what has gone out cannot be called back (ARCHITECTURE.md, "Release").
- **Originals are archived, never served.** Every document a source
  delivers (a PDF, an export) is kept unchanged with its SHA-256 and the
  address it came from, but no page, file or API of the platform hands
  it out. A reader who wants the original follows a link to the
  publisher's own address, with a notice that it leaves malenter.de.
  **Why:** the project may lack the right to redistribute an original,
  and the download traffic belongs to the official way (Kyell,
  2026-12-16).
  **One exception** (Kyell, 2026-12-25): the original meeting calendars of the
  municipality and the district may lie in this public repository's GitHub
  storage, once checked to name no person. **Why:** a GitHub job fetches them,
  and what it keeps is public; without the exception it would have to throw the
  original away. Minutes, papers and other calendars stay out.
- **Licences:** code MIT (`LICENSE`), as in every repository of the
  project; data CC BY 4.0 (Kyell, 2026-12-16).
- **Text in German on public pages writes both forms out**
  ("Bürgerinnen und Bürger"), as the landing page's `AGENTS.md` says.

## 2. Stack

The tools and their versions are in `pyproject.toml`; ty's rules are
`[tool.ty]` there and its targets `TYPE_TARGETS` in `scripts/project_checks.py`.
Choices those files do not explain:

- **polars, not pandas.** ruff refuses the `pandas` import (TID251); an
  exception carries its reason as `# noqa: TID251 <why>`.
- **ty is the one type checker** the gate runs; the editor's Pylance only
  navigates.
- **A dependency is declared where it is imported.** The gate's Dependencies
  stage (deptry) holds each package's `dependencies` against its imports; an
  exception is a name with its reason under `[tool.deptry.per_rule_ignores]`
  in that package's `pyproject.toml`.
- Every filesystem path is a `pathlib.Path` (ruff's PTH rules).

| Item | Value |
|---|---|
| Python | a uv workspace, one member per package under `packages/` |

## 3. Verbs

The same in every repository built from this template; `just --list` has more.

| Verb | Does |
|---|---|
| `just setup` | build the venv, wire the git hooks |
| `just check` | the static gate, stacks at once; a stage whose inputs are unchanged since it passed is skipped (`--full` runs all) |
| `just fix` | format and apply the safe lint fixes |
| `just test` | unit + integration (`test-unit`, `test-int`, `test-system` one tier each); `just test <path>...` only the Python tests under the paths |
| `just ci` | `check`, then every test tier (CI: `ci-push`, `ci-rest`); `just push` runs it on a clean tree, pushes and marks the commit, so GitHub skips its full job |
| `just update-template` | the next template release, base layer and overlays |

The template owns `justfile`, `scripts/*.py` and `scripts/git-hooks/`, and an
update overwrites them: this project's own recipes go into `local.just` — its
own steps inside a verb into the hooks there (`setup-local`, `fix-local`,
`test-<tier>-local`, `nuke-local`, named in `justfile`) —, its own gate stages
into `scripts/project_checks.py`, its CI runner setup into `scripts/ci-setup.sh`.

## 4. Conventions

- **English** for code, comments, docs, configs and commit messages, and Google
  style for docstrings. Another language only where this file names it, each
  place with a comment saying why.
- **Commits** follow Conventional Commits as `@commitlint/config-conventional`
  checks them; the `commit-msg` hook enforces it.
- **Tests:** every test carries exactly one tier marker and lives in the
  matching directory under its package's `tests/` — `unit` (no network, local I/O under 1 MB,
  under a second), `integration` (real files or checked-in data, never the
  network), `system` (the full pipeline, end to end).
  The portal's tests sort themselves (`web/haushalt/scripts/run-tests.mjs`):
  a file that builds the site or opens a browser runs with the integration
  tier, every other one with `unit`.
- **Configuration** is read and validated at the entry point — `config.py`,
  `cli.py`, `__main__.py` — and passed down as arguments; ruff refuses
  `os.environ` anywhere else (TID251).
- **Physical quantities** follow DIN ISO 80000 and always carry their unit; a
  specification figure comes from the datasheet itself and names its source.
- **Names** come from the glossary where one exists; a processing stage is
  named after what it did to the data, never after a borrowed paradigm
  (Bronze/Silver/Gold, Data Lake).

## 5. Project structure

| Path | Purpose |
|---|---|
| `packages/<name>/` | One Python package each — `pyproject.toml`, `src/<name>/`, `tests/` (unit / integration / system); first: `malenter` |
| `crates/` | Rust, a Cargo workspace (`Cargo.toml` at the root); a Python binding is a `packages/` member built by maturin |
| `web/` | The web app, a pnpm package (`web/package.json`) |
| `deploy/` | Container and Compose files for running it |
| `docs/monorepo.md` | How a member, a crate or the web package is added |
| `scripts/` | Build and lifecycle scripts, called from the `justfile` |
| `docs/development/` | Developer guidelines |
| `LOGBOOK.md` | Dated incidents — what went wrong, how it was diagnosed |
| `VISION.md`, `ROADMAP.md`, `ARCHITECTURE.md` | Why, when, and how the platform is built |
| `docs/ideas/` | One idea per part of the platform, until it is built |
| `docs/research/` | Dated research notes; facts marked verified or unverified |
| `_workspace/` | Generated data (gitignored, fully regenerable) |

**Data constraint:** never copy or download raw input data (measurements, exports,
photographs, third-party datasets) into this repository or into `_workspace/`. Generated output (Parquet caches, plots) goes to the workspace.

## See Also

- **[README.md](README.md)** — project overview, quick start
- **[docs/STRUCTURE.md](docs/STRUCTURE.md)** — where documentation belongs
