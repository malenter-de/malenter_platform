# malenter_platform

> The open data platform behind malenter.de: sources, loader, API and MCP for the budget, council, calendar, elections and environment of Malente

**Author:** Kyell Jensen

## 🚀 Quickstart

This project is built with [uv](https://github.com/astral-sh/uv) and [just](https://github.com/casey/just).

```bash
# 1. Install dependencies
just setup

# 2. Start Jupyter Lab or run tools

# IMPORTANT: Always use `just lab` so that notebooks run in the isolated .venv
# and imports from src/ work smoothly! Its first run installs Jupyter, the
# `notebook` group in pyproject.toml, which `just setup` leaves out.
just lab
just lint
```

## 📂 Structure

- `packages/malenter/` - The first Python package of the uv workspace ([docs/monorepo.md](docs/monorepo.md) adds more, a crate, a web app)
- `notebooks/` - Jupyter notebooks for exploration
- `data/` - Contains `raw/` and `test/` data (content is gitignored)

## 🧪 Quality checks

```bash
just fix      # format and autofix lint issues
just check    # lockfile, formatting, linting, typing
just test     # unit + integration tests
just ci       # full local CI (runs all tests)
just push     # just ci on a clean tree, then push and mark the commit as proved
```
## 🗄️ Workspace (Generated Data)


Intermediate data (Parquet, DuckDB, plots) is stored in **`_workspace/`** inside this
repository. This directory is gitignored — it is never committed and is fully regenerable.

```
_workspace/
├── output/
│   ├── figures/   ← Generated plots (PNG, PDF)
│   └── tables/    ← Generated Typst tables
└── ...           ← Parquet, DuckDB intermediate files
```

To wipe and rebuild:

```bash
just nuke
just setup
```



