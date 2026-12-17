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
        "getAccounts",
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


def test_freeze_from_db_rows_matches_in_memory_bytes_with_padded_char_and_local_tz(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """DB rows with padded CHAR values and non-UTC timestamps must freeze identically to in-memory rows."""
    from datetime import datetime, timedelta, timezone
    from typing import Any

    cet = timezone(timedelta(hours=2))

    def to_cet(val: datetime | str) -> datetime:
        parsed = datetime.fromisoformat(val) if isinstance(val, str) else val
        return parsed.astimezone(cet)

    rel = sample_release.release
    responses: list[Any] = [
        (
            rel.release_id,
            rel.dataset_id,
            rel.label,
            to_cet(rel.released_at),
            rel.licence,
            f"{rel.ars}  ",
            rel.area_name,
            rel.note,
        ),
        [
            (
                d.plan_year,
                d.kind,
                d.title,
                d.official_url,
                f"{d.sha256} ",
                d.pages,
                to_cet(d.fetched_at),
                d.tables,
                d.held_back,
            )
            for d in sample_release.documents
        ],
        [
            (
                f"{d.sha256} ",
                h.unit_slug,
                h.level,
                h.key,
                h.unit_name,
                h.statement,
                h.part,
                h.reason,
            )
            for d in sample_release.documents
            for h in d.held_back_tables
        ],
        [
            (u.plan_year, u.slug, u.level, u.key, u.code, u.name, u.parent_slug)
            for u in sample_release.units
        ],
        [
            (
                f"{a.ars}  ",
                a.plan_year,
                a.statement,
                a.unit_slug,
                a.part,
                a.position,
                a.row_no,
                a.item_no,
                a.breakdown,
                a.is_total,
                list(a.account_groups),
                a.label,
                a.column_no,
                a.kind,
                a.fiscal_year,
                a.amount_eur,
                a.check_status,
                f"{a.document_sha256} ",
                a.page,
            )
            for a in sample_release.amounts
        ],
    ]

    class _FakeCursor:
        def __init__(self, queue: list[Any]) -> None:
            self._queue = queue
            self._cur: Any = None

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, _query: str, _params: Any = None) -> _FakeCursor:
            self._cur = self._queue.pop(0)
            return self

        def fetchone(self) -> Any:
            return self._cur

        def fetchall(self) -> Any:
            return self._cur

    class _FakeConn:
        def cursor(self) -> _FakeCursor:
            return _FakeCursor(responses)

    mem_dir = tmp_path / "mem"
    db_dir = tmp_path / "db"
    freeze_release(sample_release, mem_dir, spec_path=haushalt_openapi_spec)
    conn: Any = _FakeConn()
    freeze_release(conn, db_dir, release="latest", spec_path=haushalt_openapi_spec)

    mem_files = sorted(p.relative_to(mem_dir).as_posix() for p in mem_dir.rglob("*.json"))
    db_files = sorted(p.relative_to(db_dir).as_posix() for p in db_dir.rglob("*.json"))
    assert db_files == mem_files
    for rel_path in mem_files:
        assert (db_dir / rel_path).read_bytes() == (mem_dir / rel_path).read_bytes()


def test_freeze_release_keeps_unrelated_files_when_pruning_stale_answers(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Re-freezing must prune only stale frozen JSON answers under v1/budget/, never foreign files."""
    ars = sample_release.release.ars
    out_dir = tmp_path / "release_dir"
    out_dir.mkdir()

    # Simulate release files, repository metadata and non-JSON files sharing --out.
    foreign_files = {
        out_dir / "manifest.json": b'{"release": "2026-12-17.1"}\n',
        out_dir / "amounts.csv": b"ars,plan_year\n",
        out_dir / "LICENSE.txt": b"CC-BY-4.0\n",
        out_dir / "README.md": b"Keep me\n",
        out_dir / ".git" / "config": b"[core]\n",
        out_dir / "v1" / "budget" / ".gitkeep": b"",
    }
    for path, content in foreign_files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    freeze_release(sample_release, out_dir, spec_path=haushalt_openapi_spec)

    # Re-freeze a trimmed release with sonderbudget-900 and plan 2025 removed.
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
    freeze_release(trimmed, out_dir, spec_path=haushalt_openapi_spec)

    # Stale frozen answers under v1/budget/ were pruned.
    assert not (out_dir / f"v1/budget/{ars}/plans/2026/units/sonderbudget-900.json").exists()
    assert not (out_dir / f"v1/budget/{ars}/plans/2025").exists()

    # Every unrelated file survived completely untouched.
    for path, expected_bytes in foreign_files.items():
        assert path.is_file(), f"Foreign file was deleted: {path}"
        assert path.read_bytes() == expected_bytes
