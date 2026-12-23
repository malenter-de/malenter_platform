"""Unit tests for the project's own gate stages in ``scripts/project_checks.py``."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]


def _load_project_checks() -> ModuleType:
    scripts_dir = REPO_ROOT / "scripts"
    import sys

    added = str(scripts_dir) not in sys.path
    if added:
        sys.path.insert(0, str(scripts_dir))
    try:
        spec = importlib.util.spec_from_file_location(
            "_test_project_checks", scripts_dir / "project_checks.py"
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        if added:
            sys.path.remove(str(scripts_dir))


def test_shared_mechanics_stage_passes_on_repository() -> None:
    mod = _load_project_checks()
    assert mod.find_shared_mechanics_violations(REPO_ROOT) == []
    stage_names = [name for name, _fn in mod.STAGES]
    assert "Shared Mechanics" in stage_names
    assert "Shared Mechanics" in mod.STAGE_INPUTS


def test_shared_mechanics_stage_goes_red_on_python_duplicate_and_malenter_owned_symbol(
    tmp_path: Path,
) -> None:
    mod = _load_project_checks()
    pkg_a = tmp_path / "packages/alpha/src/alpha"
    pkg_b = tmp_path / "packages/beta/src/beta"
    pkg_a.mkdir(parents=True)
    pkg_b.mkdir(parents=True)

    duplicate_fn = (
        "def compute_helper(values: list[int]) -> int:\n"
        "    total = 0\n"
        "    for item in values:\n"
        "        total += item * 2\n"
        "    return total\n"
    )
    (pkg_a / "work.py").write_text(duplicate_fn, encoding="utf-8")
    (pkg_b / "work.py").write_text(
        duplicate_fn + "\ndef sha256_file(path: str) -> str:\n    return path\n",
        encoding="utf-8",
    )

    violations = mod.find_shared_mechanics_violations(
        tmp_path,
        allowed_py_duplicates={},
        allowed_web_exceptions={},
    )
    assert any("compute_helper" in v and "AST similarity" in v for v in violations)
    assert any("sha256_file" in v and "packages/malenter" in v for v in violations)


def test_shared_mechanics_stage_goes_red_on_copy_from_malenter(tmp_path: Path) -> None:
    mod = _load_project_checks()
    core_dir = tmp_path / "packages/malenter/src/malenter"
    app_dir = tmp_path / "packages/alpha/src/alpha"
    core_dir.mkdir(parents=True)
    app_dir.mkdir(parents=True)

    shared_fn = (
        "def ensure_custom_entity(values: list[int]) -> int:\n"
        "    total = 0\n"
        "    for item in values:\n"
        "        total += item + 1\n"
        "    return total\n"
    )
    (core_dir / "shared.py").write_text(shared_fn, encoding="utf-8")
    (app_dir / "shared.py").write_text(shared_fn, encoding="utf-8")

    violations = mod.find_shared_mechanics_violations(
        tmp_path,
        allowed_py_duplicates={},
        allowed_web_exceptions={},
    )
    assert any(
        "packages/alpha/src/alpha/shared.py" in v and "ensure_custom_entity" in v
        for v in violations
    )


def test_shared_mechanics_stage_goes_red_on_web_api_duplication(tmp_path: Path) -> None:
    mod = _load_project_checks()
    api_dir = tmp_path / "web/portal/src/lib/api"
    api_dir.mkdir(parents=True)
    (api_dir / "frozen.ts").write_text("export const ARS_PATTERN = /^[0-9]{12}$/;\n", "utf-8")
    (api_dir / "dataset.ts").write_text(
        (
            "const ARS_PATTERN = /^[0-9]{12}$/;\n"
            "function assertArs(ars: string): void { if (!ARS_PATTERN.test(ars)) throw new Error(); }\n"
            "function formatAreaLabel(ars: string): string { return ars; }\n"
        ),
        encoding="utf-8",
    )

    violations = mod.find_shared_mechanics_violations(
        tmp_path,
        allowed_py_duplicates={},
        allowed_web_exceptions={},
    )
    assert any("dataset.ts" in v and "ARS_PATTERN" in v for v in violations)
    assert any("dataset.ts" in v and "assertArs" in v for v in violations)
    assert any("dataset.ts" in v and "formatAreaLabel" in v for v in violations)


def test_shared_mechanics_stage_checks_topics_and_index_ts(tmp_path: Path) -> None:
    mod = _load_project_checks()
    api_dir = tmp_path / "web/portal/src/lib/api"
    api_dir.mkdir(parents=True)
    (api_dir / "frozen.ts").write_text("export const ARS_PATTERN = /^[0-9]{12}$/;\n", "utf-8")
    snippet = "function assertArs(ars: string): void { if (!ars) throw new Error(); }\n"
    (api_dir / "topics.ts").write_text(snippet, "utf-8")
    (api_dir / "index.ts").write_text(snippet, "utf-8")

    violations = mod.find_shared_mechanics_violations(
        tmp_path,
        allowed_py_duplicates={},
        allowed_web_exceptions={},
    )
    assert any("topics.ts" in v and "assertArs" in v for v in violations)
    assert any("index.ts" in v and "assertArs" in v for v in violations)


def test_shared_mechanics_stage_goes_red_on_read_file_sync(tmp_path: Path) -> None:
    mod = _load_project_checks()
    api_dir = tmp_path / "web/portal/src/lib/api"
    api_dir.mkdir(parents=True)
    (api_dir / "frozen.ts").write_text("export const ARS_PATTERN = /^[0-9]{12}$/;\n", "utf-8")
    (api_dir / "extra.ts").write_text(
        'import { readFileSync } from "node:fs";\nexport const raw = readFileSync("a.toml", "utf8");\n',
        encoding="utf-8",
    )

    violations = mod.find_shared_mechanics_violations(
        tmp_path,
        allowed_py_duplicates={},
        allowed_web_exceptions={},
    )
    assert any("extra.ts" in v and "readFile" in v for v in violations)


def test_shared_mechanics_stage_goes_red_on_stale_allowlist_entry(tmp_path: Path) -> None:
    mod = _load_project_checks()
    violations = mod.find_shared_mechanics_violations(
        tmp_path,
        allowed_py_duplicates={("packages/alpha/src/alpha/x.py", "gone"): "old reason"},
        allowed_web_exceptions={("web/portal/src/lib/api/x.ts", "readFile"): "old reason"},
    )
    assert any("stale ALLOWED_PY_DUPLICATES" in v and "gone" in v for v in violations)
    assert any("stale ALLOWED_WEB_API_EXCEPTIONS" in v and "readFile" in v for v in violations)


def test_shared_mechanics_allowlists_cannot_grow_past_pinned_keys() -> None:
    """Pin the maximum allowed exception keys so both allowlists may only shrink."""
    mod = _load_project_checks()
    pinned_py = {
        ("packages/haushalt/src/haushalt/release.py", "_populate_release_dir"),
        ("packages/haushalt/src/haushalt/release.py", "_stage_release_files"),
        ("packages/finanzstatistik/src/finanzstatistik/release.py", "write_release_files"),
        ("packages/finanzstatistik/src/finanzstatistik/release.py", "format_release_summary"),
        ("packages/finanzstatistik/src/finanzstatistik/debt_reader.py", "_norm_cell"),
        ("packages/finanzstatistik/src/finanzstatistik/debt_reader.py", "_cell_at"),
        ("packages/finanzstatistik/src/finanzstatistik/realsteuer_reader.py", "_cell_at"),
    }
    pinned_web = {
        ("web/haushalt/src/lib/api/client.ts", "JSON.parse"),
        ("web/haushalt/src/lib/api/client.ts", "readFile"),
        ("web/haushalt/src/lib/api/finance-stats.ts", "readFile"),
        ("web/haushalt/src/lib/api/instance.ts", "readFile"),
    }
    assert set(mod.ALLOWED_PY_DUPLICATES) <= pinned_py
    assert set(mod.ALLOWED_WEB_API_EXCEPTIONS) <= pinned_web


def test_portal_domain_stage_passes_on_repository() -> None:
    mod = _load_project_checks()
    assert mod.find_portal_domain_violations(REPO_ROOT) == []
    stage_names = [name for name, _fn in mod.STAGES]
    assert "Portal Domain" in stage_names
    assert "Portal Domain" in mod.STAGE_INPUTS
    assert set(mod.ALLOWED_PORTAL_DOMAIN_EXCEPTIONS) == set()


def test_portal_domain_stage_goes_red_on_literal_in_every_guarded_location(
    tmp_path: Path,
) -> None:
    mod = _load_project_checks()
    # Construct the forbidden domain dynamically so this test file itself stays clean.
    forbidden = "malenter" + ".de"
    targets = [
        "web/haushalt/src/i18n/routes.ts",
        "web/haushalt/scripts/check-llms-urls.mjs",
        "web/haushalt/astro.config.mjs",
        "packages/haushalt/src/haushalt/example.py",
        "scripts/check-live.sh",
        ".github/workflows/live.yml",
    ]
    for rel in targets:
        file_path = tmp_path / rel
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(f'const url = "https://haushalt.{forbidden}";\n', encoding="utf-8")

    violations = mod.find_portal_domain_violations(tmp_path, allowed_files={})
    for rel in targets:
        assert any(rel in v for v in violations), f"expected violation for {rel}, got {violations}"


def test_portal_domain_stage_goes_red_on_stale_allowlist_entry(tmp_path: Path) -> None:
    mod = _load_project_checks()
    violations = mod.find_portal_domain_violations(
        tmp_path,
        allowed_files={"web/haushalt/src/gone.ts": "stale reason"},
    )
    assert any("stale ALLOWED_PORTAL_DOMAIN_EXCEPTIONS" in v and "gone.ts" in v for v in violations)


def test_portal_domain_stage_scans_checkout_under_dist_parent(tmp_path: Path) -> None:
    """Skip directories apply relative to root, never to parent directories above it."""
    mod = _load_project_checks()
    forbidden = "malenter" + ".de"
    repo_root = tmp_path / "dist" / "checkout"
    bad_file = repo_root / "web/haushalt/src/example.ts"
    bad_file.parent.mkdir(parents=True)
    bad_file.write_text(f'const url = "https://haushalt.{forbidden}";\n', encoding="utf-8")

    # A genuine dist/ directory inside the checkout must still be skipped.
    built_file = repo_root / "web/haushalt/src/dist/built.ts"
    built_file.parent.mkdir(parents=True)
    built_file.write_text(f'const url = "https://haushalt.{forbidden}";\n', encoding="utf-8")

    violations = mod.find_portal_domain_violations(repo_root, allowed_files={})
    assert any("web/haushalt/src/example.ts" in v for v in violations), (
        f"expected violation under dist/checkout parent, got {violations}"
    )
    assert not any("web/haushalt/src/dist/built.ts" in v for v in violations)
