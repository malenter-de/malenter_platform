"""Verify committed web fixture answers match their Python generator (L5)."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]
GEN_SCRIPT = REPO_ROOT / "web/haushalt/scripts/gen-fixture-income.py"
FIXTURE_API_DIRS = (
    REPO_ROOT / "web/haushalt/tests/fixture/api",
    REPO_ROOT / "web/haushalt/tests/fixture-accounts/api",
    REPO_ROOT / "web/haushalt/tests/fixture-multi/api",
    REPO_ROOT / "web/haushalt/tests/fixture-taxes/api",
)


def _load_generator():
    spec = importlib.util.spec_from_file_location("_test_gen_fixture_income", GEN_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.modules.pop(spec.name, None)
    return mod


@pytest.mark.parametrize(
    "fixture_api_dir",
    FIXTURE_API_DIRS,
    ids=[p.parent.name for p in FIXTURE_API_DIRS],
)
def test_committed_fixture_answers_match_generator(tmp_path: Path, fixture_api_dir: Path) -> None:
    """L5: regenerating into a temp dir must produce identical parsed JSON to committed fixtures."""
    mod = _load_generator()
    # Copy the whole fixture root (including optional sibling topics.toml) so the generator
    # sees the exact same inputs as when regenerating in place.
    fixture_root = fixture_api_dir.parent
    tmp_root = tmp_path / fixture_root.name
    shutil.copytree(fixture_root, tmp_root)
    tmp_api = tmp_root / "api"

    state_override = None if (tmp_root / "instance.toml").is_file() else "SH"
    mod.enrich_api_dir(tmp_api, validate=True, state=state_override)

    committed_files = {
        p.relative_to(fixture_api_dir).as_posix(): p
        for p in sorted(fixture_api_dir.rglob("*.json"))
    }
    generated_files = {
        p.relative_to(tmp_api).as_posix(): p for p in sorted(tmp_api.rglob("*.json"))
    }

    assert set(committed_files) == set(generated_files), (
        f"{fixture_root.name}: file set mismatch: "
        f"missing={sorted(set(generated_files) - set(committed_files))}, "
        f"extra={sorted(set(committed_files) - set(generated_files))}"
    )

    diffs: list[str] = []
    for rel, committed_path in committed_files.items():
        committed_data = json.loads(committed_path.read_text(encoding="utf-8"))
        generated_data = json.loads(generated_files[rel].read_text(encoding="utf-8"))
        if committed_data != generated_data:
            diffs.append(rel)

    assert not diffs, (
        f"{fixture_root.name}: committed fixture answers drift from generator: {diffs}"
    )


def test_review_1_l6_committed_fixtures_cover_nonempty_topics() -> None:
    """Review 1 L6: at least one committed fixture ``topics.json`` must hold real topics so L5 guards topic figures."""
    non_empty = 0
    for api_dir in FIXTURE_API_DIRS:
        for tp_file in sorted(api_dir.rglob("topics.json")):
            data = json.loads(tp_file.read_text(encoding="utf-8"))
            if data.get("topics"):
                non_empty += 1
    assert non_empty >= 1, (
        "L6: every committed fixture topics.json holds an empty topics list; "
        "add at least one fixture with real topics so test_fixture_sync guards topic figures"
    )


def test_gen_fixture_income_rejects_missing_state_instead_of_assuming_sh(tmp_path: Path) -> None:
    """L4: gen-fixture-income.py must never silently assume SH when instance.toml lacks state."""
    mod = _load_generator()

    # 1. instance.toml present without `state` key -> must fail.
    fixture_root = REPO_ROOT / "web/haushalt/tests/fixture"
    missing_key_root = tmp_path / "missing-key"
    shutil.copytree(fixture_root, missing_key_root)
    inst_path = missing_key_root / "instance.toml"
    stripped = "\n".join(
        line
        for line in inst_path.read_text(encoding="utf-8").splitlines()
        if not line.strip().startswith("state")
    )
    inst_path.write_text(stripped + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="state"):
        mod.enrich_api_dir(missing_key_root / "api", validate=False)

    # 2. No instance.toml and no explicit state -> must fail.
    no_inst_root = tmp_path / "no-instance"
    shutil.copytree(fixture_root / "api", no_inst_root / "api")
    with pytest.raises(ValueError, match="state"):
        mod.enrich_api_dir(no_inst_root / "api", validate=False)
