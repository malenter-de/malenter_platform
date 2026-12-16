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
