# Growing the monorepo

> **Status:** Tooling — the template owns this page and a template update
> rewrites it. Versions are pinned in the files named here, never on this page.

The root `pyproject.toml` is a uv workspace (`members = ["packages/*"]`) and
carries the dev tooling and the ruff, ty and pytest configuration for the whole
tree. `just check` finds a crate and a web package by their files
(`scripts/stacks.py`), and each test tier runs their tests too; the mapping is
in the `justfile`, "Testing".

## A further Python package

```bash
mkdir -p packages/<name>/src/<name> packages/<name>/tests/{unit,integration,system}
cp packages/malenter/pyproject.toml packages/<name>/   # then rename the project
touch packages/<name>/src/<name>/__init__.py
uv sync && uv lock
```

- `packages/<name>/pyproject.toml` holds `[project]`, `[build-system]` and
  `[tool.hatch.build.targets.wheel]` only; ruff, ty and pytest stay in the root.
- The gate's Dependencies stage reads each member's `src/` against that
  member's `dependencies`; an exception is a `[tool.deptry.per_rule_ignores]`
  in the member's `pyproject.toml`, not in the root's.
- One member depends on another by name in `dependencies`, with
  `[tool.uv.sources] <other> = { workspace = true }` in its own `pyproject.toml`.
- Every tier directory ships a test, or `just test-*` exits 4.
- Additional workspace member prefixes declared in `[tool.uv.workspace]`
  (`members` minus `exclude`, e.g. `services/*`) are discovered automatically
  by `just check` and `just test-*` whenever the directory carries a
  `pyproject.toml`; add them to `[tool.ruff] src`, `per-file-ignores`, and
  `[tool.pytest.ini_options] testpaths` in the root `pyproject.toml`.

## A Rust crate and its Python binding (maturin)

```bash
cargo new --lib crates/<crate>
cargo new --lib crates/<crate>-py              # the binding, with pyo3
just update-template --data include_rust=true  # rust-toolchain.toml, the CI steps
cargo generate-lockfile                        # Cargo.lock is committed
```

- `Cargo.toml` at the root: `[workspace]`, `members = ["crates/*"]`,
  `resolver = "3"`. The gate runs `cargo fmt --all --check` and
  `cargo clippy --workspace --all-targets --locked -- -D warnings` on it.
- The binding is a Python member: `packages/<name>/pyproject.toml` with
  `build-backend = "maturin"` and `[tool.maturin]`
  `manifest-path = "../../crates/<crate>-py/Cargo.toml"`, `python-source = "src"`,
  `module-name = "<name>._native"`; an abi3 wheel sets pyo3's `abi3-py3XX`
  feature in the binding's `Cargo.toml`.
- `uv sync` builds it through cargo. After a Rust change it rebuilds only what
  `[tool.uv] cache-keys` in that member names — list the crate's `Cargo.toml`
  and `src/**/*.rs` there — or on `uv sync --reinstall-package <name>`.
- Rust unit tests (`#[cfg(test)]` in `src/`) run in `just test-unit`,
  `tests/*.rs` and the doc tests in `just test-int`.

## A web package

```bash
pnpm dlx sv create web                         # or any package with a package.json
pnpm --dir web pkg set packageManager=pnpm@$(pnpm --version)
just update-template --data include_web=true   # .node-version, the CI steps
just setup                                     # pnpm install --frozen-lockfile
```

- `web/package.json` names `packageManager` (`pnpm@<version>`): CI installs
  that release, and the gate's "Web Dependencies" stage fails without it.
- The scripts the template runs, each only where it exists:

  | Script | Run by |
  |---|---|
  | `check`, `lint`, `format:check` | `just check` |
  | `fix`, else `format` | `just fix` |
  | `test:unit` | `just test-unit` |
  | `test:e2e` | `just test-system` (and so `just ci`), never a hook |

- A Playwright browser for `test:e2e` on the CI runner is the project's setup:
  `pnpm --dir web exec playwright install --with-deps chromium` in
  `scripts/ci-setup.sh`.
- `pnpm-lock.yaml` and `pnpm-workspace.yaml` live in `web/` beside its
  `package.json`.

## Adding a dataset

A new dataset package under `packages/<name>/` (beside `bevoelkerung` and
`finanzstatistik`) plugs into the shared mechanics in
[`packages/malenter`](../packages/malenter/src/malenter/) and
[`web/_shared/src/lib/frozen.ts`](../web/_shared/src/lib/frozen.ts).
The gate stage `Shared Mechanics` in
[`scripts/project_checks.py`](../scripts/project_checks.py) refuses copies of
those mechanics across dataset packages, out of `malenter`, or across web API
clients outside `frozen.ts`.

### What a new dataset gets

| Layer | Provided by | What you reuse |
|---|---|---|
| Dataset discovery & pipeline wiring | [`malenter.datasets`](../packages/malenter/src/malenter/datasets.py), [`malenter.pipeline`](../packages/malenter/src/malenter/pipeline.py), [`malenter._archive_plugin`](../packages/malenter/src/malenter/_archive_plugin.py) | `dataset.toml` beside your modules (`spec/dataset.schema.json`) + `[project.entry-points."malenter.datasets"]` in `pyproject.toml`: `just pipeline`, `just dataset <id> <step>`, `just test-archive` and `just test-db` discover the dataset automatically with no change in `packages/malenter` |
| Instance & source config | [`malenter.instance`](../packages/malenter/src/malenter/instance.py) | `AreaConfig`, `InstanceConfig`, `InstanceConfigError`, `load_instance`, `ars_to_ags`, `open_source_toml`, `parse_source_header`, `validate_url`, `read_toml`, field validators |
| Core database upserts & file helpers | [`malenter.load`](../packages/malenter/src/malenter/load.py) | `LoadError`, `sha256_file`, `parse_fetched_at`, `validate_file_meta`, `ensure_area`, `ensure_source`, `ensure_document` |
| Area keys, lookup & relations | [`malenter.areas`](../packages/malenter/src/malenter/areas.py) | `AreaError`, `AreaRecord`, `build_constituency_key`, `build_unit_key`, `build_local_key`, `is_allowed_relation_pair`, `find_area`, `store_area`, `store_area_relation`, `store_area_with_parent` |
| Dataset registration | [`malenter.register`](../packages/malenter/src/malenter/register.py) | `python -m malenter.register --instance <dir>` reads `[datasets.<name>]` from `instance.toml` into `core.dataset` |
| Transactional release & file export | [`malenter.release`](../packages/malenter/src/malenter/release.py) and [`malenter.export`](../packages/malenter/src/malenter/export.py) | `TableReference`, `ReleaseTableExport`, `ReleaseTableSpec`, `PreparedDatasetRelease`, `DatasetReleaseSpec` (`.release()`), `write_dataset_release_files`, `validate_source_row`, `format_dataset_release_summary` — handles `SET LOCAL ROLE malenter_release`, label numbering, `core.release` / `published.release` / `published.source`, ordered multi-table insert, total row order, intra-release reference checks, CSV + optional Parquet + `datapackage.json` + `LICENSE.txt` + `manifest.json`, undeclared-file guards, and atomic staging |
| Published answers & OpenAPI freeze | [`malenter.freeze`](../packages/malenter/src/malenter/freeze.py) | `ProblemError`, `FreezeError`, `ReleaseRow`, `load_published_release_row`, `load_validated_published_sources`, `resolve_published_release`, `group_rows_by_area`, `FrozenOperation`, `FreezeSpec` (`.load_contract_validator()`, `.resolve_spec_path()`, `.build_frozen_answers()`, `.freeze_release()`) — derives addresses from the OpenAPI paths, enforces safe `[a-z0-9_-]+` + contract-pattern parameter values, rejects missing/extra handlers or duplicate addresses, and prunes strictly inside the dataset folder after validation and write |
| Command line | [`malenter.cli`](../packages/malenter/src/malenter/cli.py) | `DatasetCliSpec` (`.main()`) wires `load`, `release`, `freeze`, optional `extra_commands`, `MALENTER_DATABASE_URL`, error handling and exit codes |
| Web frozen-API client | [`web/_shared/src/lib/frozen.ts`](../web/_shared/src/lib/frozen.ts) | `assertArs`, `formatAreaLabel`, `formatAvailableAreas`, `readFrozenJsonAt`, `readOptionalSingleArsSync`, `resolveOptionalApiDir`, `resolveRequiredApiDir` |

### What a new dataset has to bring

1. **Schema & contracts** — one Alembic migration under
   `packages/malenter/src/malenter/migrations/versions/` (domain schema,
   `published.<name>_*` table, grants for `malenter_loader` / `malenter_release`
   / `malenter_api`), table declarations in `spec/tables/`, OpenAPI contract in
   `spec/api/<name>.openapi.yaml`, and a release README in `spec/release/<name>/`.
2. **Domain code in `packages/<name>/src/<name>/`** — only what is unique to the
   dataset:
   - `reader.py`: parse and verify the source's raw files.
   - `instance.py`: source-specific `SourceConfig` and `load_source()` (reusing
     `malenter.instance` for `instance.toml` and source header validation).
   - `load.py`: area matching, file preparation and domain-table upsert (reusing
     `malenter.load` for hashes, dates and `core.*`).
   - `release.py`: `ReleaseTableExport` + `ReleaseTableSpec` + `DatasetReleaseSpec`
     (SQL, row conversion, keys, total sort order, intra-release references,
     domain validation, `LICENSE.txt` attribution text) and
     `release = _RELEASE_SPEC.release`.
   - `answers.py`: read rows from `published.<name>_*` and shape the OpenAPI
     payloads (reusing `malenter.freeze` for release/source loading and area grouping).
   - `freeze.py` & `__main__.py`: declarative `FreezeSpec` (with one
     `FrozenOperation` per `x-frozen` contract operation) and `DatasetCliSpec`.
   - `dataset.toml`: declarative pipeline manifest conforming to
     [`spec/dataset.schema.json`](../spec/dataset.schema.json) (`id`, `order`,
     optional `[source]` year/kind flag rules, `[commands.load]`, optional
     `[commands.release]` and `[compare]` files in their three groups — both
     omitted for load-only datasets —, optional `[commands.register]` (with
     optional `registers_all = true` when it registers every `[datasets.<id>]`
     entry)/`freeze`/`proof`, and optional `[[test_archives]]` env keys and
     pytest fixtures).
3. **Register the dataset package (no change in `packages/malenter`)**:
   - Add an entry point in `packages/<name>/pyproject.toml`:

     ```toml
     [project.entry-points."malenter.datasets"]
     <name> = "<name>"
     ```

   - Run `uv lock && uv sync` so the package metadata exposes the entry point.
   - Add `<name>` to `ALLOWED_PACKAGE_IMPORTS` in
     [`scripts/project_checks.py`](../scripts/project_checks.py) (allowing
     `malenter`) and update `ARCHITECTURE.md` ("Allowed package imports").
   - `malenter.datasets` locates `dataset.toml` from the entry point without
     importing `<name>`, so `just pipeline`, `just dataset <name> <step>`,
     `just test-archive` and `just test-db` pick it up immediately; optional
     shorthand aliases (such as `<name>-load`) may be added in `local.just`
     delegating to `uv run --locked python -m malenter dataset <name> <step> "$@"`.
   - The `Core Dataset Names` gate stage in
     [`scripts/project_checks.py`](../scripts/project_checks.py) enforces that
     no dataset name, recipe or archive variable enters `packages/malenter/src`
     outside applied migrations.
4. **Instance configuration, web client & tests** — `[datasets.<name>]` and any
   archive key under `[archives]` in `instances/<instance>/instance.toml`,
   instance-specific source files under `instances/<instance>/sources/` with
   `dataset = "<name>"` (or shared country/state publishers under
   `packages/<name>/src/<name>/data/catalogue/{country,states/<key>}/publishers/`
   wired via `[source].sources_provider` in `dataset.toml`),
   an entry in `CONTRACTS` of
   [`web/haushalt/scripts/gen-api.mjs`](../web/haushalt/scripts/gen-api.mjs)
   to generate the TypeScript schema types plus a thin client module wired with
   `web/haushalt/src/lib/api/frozen.ts`, and unit / integration / system tests.

