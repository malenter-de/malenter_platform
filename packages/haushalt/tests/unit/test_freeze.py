"""Unit tests for OpenAPI contract validation and ``haushalt.freeze``."""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from pathlib import Path

import pytest

from haushalt.answers import PublishedRelease, get_plan
from haushalt.freeze import (
    ContractValidationError,
    build_frozen_answers,
    freeze_release,
    load_contract_validator,
    main,
)

pytestmark = pytest.mark.unit


def test_every_frozen_answer_validates_against_contract(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    validator = load_contract_validator(haushalt_openapi_spec)
    assert set(validator.frozen_operations) == {
        "listBudgets",
        "getBudget",
        "listDocuments",
        "getPlan",
        "getLens",
        "getUnit",
    }

    answers = build_frozen_answers(sample_release)
    # 1 listBudgets + 1 getBudget + 1 listDocuments
    # + 2026: 1 getPlan + 2 getLens + 9 getUnit = 12
    # + 2025: 1 getPlan + 2 getLens + 1 getUnit = 4
    assert len(answers) == 19

    for operation_id, address, payload in answers:
        validator.validate(operation_id, address, payload)


def test_contract_validation_rejects_missing_and_extra_properties(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
) -> None:
    validator = load_contract_validator(haushalt_openapi_spec)
    ars = sample_release.release.ars
    address = f"/v1/budget/{ars}/plans/2026"
    valid_plan = get_plan(sample_release, ars, 2026)

    missing_prop = copy.deepcopy(valid_plan)
    del missing_prop["totals"]
    with pytest.raises(ContractValidationError) as missing_exc:
        validator.validate("getPlan", address, missing_prop)
    assert missing_exc.value.address == address
    assert "totals" in missing_exc.value.fault

    extra_prop = copy.deepcopy(valid_plan)
    extra_prop["unexpected"] = 123
    with pytest.raises(ContractValidationError) as extra_exc:
        validator.validate("getPlan", address, extra_prop)
    assert extra_exc.value.address == address
    assert "unexpected" in extra_exc.value.fault


def test_freeze_release_writes_sorted_utf8_json_at_contract_paths(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    ars = sample_release.release.ars
    out_dir = tmp_path / "api"
    validator = load_contract_validator(haushalt_openapi_spec)

    written = freeze_release(sample_release, out_dir, spec_path=haushalt_openapi_spec)
    assert len(written) == 19

    rel_paths = {path.relative_to(out_dir).as_posix() for path in written}
    assert "v1/budget.json" in rel_paths
    assert f"v1/budget/{ars}.json" in rel_paths
    assert f"v1/budget/{ars}/documents.json" in rel_paths
    assert f"v1/budget/{ars}/plans/2026.json" in rel_paths
    assert f"v1/budget/{ars}/plans/2026/lenses/task.json" in rel_paths
    assert f"v1/budget/{ars}/plans/2026/lenses/department.json" in rel_paths
    assert f"v1/budget/{ars}/plans/2026/units/produktbudget-55101.json" in rel_paths

    # UTF-8 umlauts preserved without ASCII escaping, keys sorted, every file valid.
    unit_text = (out_dir / f"v1/budget/{ars}/plans/2026/units/produktbudget-55101.json").read_text(
        encoding="utf-8"
    )
    assert "Grünflächen" in unit_text

    answers_by_path = {
        address.lstrip("/") + ".json": (op_id, address)
        for op_id, address, _payload in build_frozen_answers(sample_release)
    }
    for path in written:
        rel = path.relative_to(out_dir).as_posix()
        raw_text = path.read_text(encoding="utf-8")
        parsed = json.loads(raw_text)
        assert raw_text == json.dumps(parsed, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        op_id, address = answers_by_path[rel]
        validator.validate(op_id, address, parsed)


def test_freeze_release_stops_before_writing_invalid_answer(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    # A release label that breaks the contract's regex pattern must stop before writing anything.
    bad_release = replace(
        sample_release,
        release=replace(sample_release.release, label="not-a-valid-label"),
    )
    out_dir = tmp_path / "api"

    with pytest.raises(ContractValidationError) as exc_info:
        freeze_release(bad_release, out_dir, spec_path=haushalt_openapi_spec)
    assert exc_info.value.address == "/v1/budget"
    assert "not-a-valid-label" in exc_info.value.fault
    assert not out_dir.exists()


def test_freeze_cli_errors_without_database_url_or_missing_spec(
    tmp_path: Path,
    haushalt_openapi_spec: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("MALENTER_DATABASE_URL", raising=False)

    code_missing_url = main(
        [
            "--release",
            "latest",
            "--out",
            str(tmp_path / "out"),
            "--spec",
            str(haushalt_openapi_spec),
        ]
    )
    assert code_missing_url == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "MALENTER_DATABASE_URL" in captured.err

    code_missing_spec = main(
        [
            "--release",
            "latest",
            "--out",
            str(tmp_path / "out"),
            "--spec",
            str(tmp_path / "missing.yaml"),
        ]
    )
    assert code_missing_spec == 1
    assert "missing.yaml" in capsys.readouterr().err


def test_freeze_release_removes_stale_files_and_keeps_existing_on_validation_error(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    ars = sample_release.release.ars
    out_dir = tmp_path / "api"

    freeze_release(sample_release, out_dir, spec_path=haushalt_openapi_spec)
    stale_unit_file = out_dir / f"v1/budget/{ars}/plans/2026/units/sonderbudget-900.json"
    assert stale_unit_file.is_file()

    # Second release drops unit sonderbudget-900 and the entire 2025 plan.
    trimmed = replace(
        sample_release,
        release=replace(sample_release.release, label="2026-12-17.2"),
        documents=tuple(d for d in sample_release.documents if d.plan_year == 2026),
        units=tuple(
            u for u in sample_release.units if u.plan_year == 2026 and u.slug != "sonderbudget-900"
        ),
        amounts=tuple(
            a
            for a in sample_release.amounts
            if a.plan_year == 2026 and a.unit_slug != "sonderbudget-900"
        ),
    )
    written = freeze_release(trimmed, out_dir, spec_path=haushalt_openapi_spec)
    expected_paths = {p.relative_to(out_dir).as_posix() for p in written}
    actual_paths = {p.relative_to(out_dir).as_posix() for p in out_dir.rglob("*") if p.is_file()}

    assert actual_paths == expected_paths
    assert not stale_unit_file.exists()
    assert not (out_dir / f"v1/budget/{ars}/plans/2025").exists()

    # A failing validation afterwards must leave the existing valid directory untouched.
    invalid = replace(trimmed, release=replace(trimmed.release, label="bad-label"))
    with pytest.raises(ContractValidationError):
        freeze_release(invalid, out_dir, spec_path=haushalt_openapi_spec)
    after_error_paths = {
        p.relative_to(out_dir).as_posix() for p in out_dir.rglob("*") if p.is_file()
    }
    assert after_error_paths == expected_paths
