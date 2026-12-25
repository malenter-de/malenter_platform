"""Unit tests for ``finanzstatistik.freeze`` contract validation, JSON export and CLI."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from finanzstatistik import __main__ as cli_mod
from finanzstatistik.answers import IndicatorRow, PublishedFinanceStatsRelease, SeriesBreakRow
from finanzstatistik.freeze import (
    build_frozen_answers,
    freeze_release,
    load_contract_validator,
)
from finanzstatistik.history import HistoryCheckRow
from finanzstatistik.release import SourceInfo
from malenter import config
from malenter.freeze import ContractValidationError, ProblemError, ReleaseRow

pytestmark = pytest.mark.unit

OPENAPI_SPEC = Path(__file__).resolve().parents[4] / "spec" / "api" / "finanzstatistik.openapi.yaml"

SAMPLE_DEBT_SOURCE = SourceInfo(
    key="musterland_core_budget_debt",
    title="Schulden der kommunalen Kernhaushalte im Musterland (Gemeindetabelle)",
    publisher="Statistisches Landesamt Musterland",
    address="https://opendata.example.invalid",
    licence="DL-DE-BY-2.0",
)

SAMPLE_WEGWEISER_SOURCE = SourceInfo(
    key="wegweiser_finances",
    title="Wegweiser Kommune – Finanzen",
    publisher="Bertelsmann Stiftung",
    address="https://www.wegweiser-kommune.de",
    licence="CC0-1.0",
)


def _sample_release() -> PublishedFinanceStatsRelease:
    return PublishedFinanceStatsRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="finanzstatistik",
            label="2026-12-18.1",
            released_at=datetime(2026, 12, 18, 14, 30, tzinfo=UTC),
            licence="DL-DE-BY-2.0",
            ars="999950028028",
            area_name="Musterstadt",
            note="Initial release",
        ),
        sources=(SAMPLE_DEBT_SOURCE, SAMPLE_WEGWEISER_SOURCE),
        rows=(
            IndicatorRow(
                ars="999950028028",
                area_name="Musterstadt",
                fiscal_year=2024,
                indicator="debt_core_total",
                value=Decimal("16400000.00"),
                unit="EUR",
                source_key=SAMPLE_DEBT_SOURCE.key,
                source_title=SAMPLE_DEBT_SOURCE.title,
                publisher=SAMPLE_DEBT_SOURCE.publisher,
                licence=SAMPLE_DEBT_SOURCE.licence,
                official_url="https://stats.example.invalid/debt_2024.xlsx",
                sha256="a" * 64,
            ),
            IndicatorRow(
                ars="999950028028",
                area_name="Musterstadt",
                fiscal_year=2024,
                indicator="hebesatz_grundsteuer_b",
                value=Decimal("444.00"),
                unit="percent",
                source_key=SAMPLE_WEGWEISER_SOURCE.key,
                source_title=SAMPLE_WEGWEISER_SOURCE.title,
                publisher=SAMPLE_WEGWEISER_SOURCE.publisher,
                licence=SAMPLE_WEGWEISER_SOURCE.licence,
                official_url="https://wegweiser.example.invalid/export.csv",
                sha256="b" * 64,
            ),
        ),
        history_checks=(
            HistoryCheckRow(
                ars="999950028028",
                status="ok",
                indicator_count=2,
                primary_debt_per_resident_code=None,
                primary_debt_total_code="debt_core_total",
                tax_rate_series_count=1,
                tax_rate_overlap_years=(),
                tax_rate_transition_year=None,
                break_count=0,
                non_public_only_years=(),
            ),
        ),
    )


def test_freeze_release_writes_validated_sorted_json_and_prunes_stale_only(tmp_path: Path) -> None:
    validator = load_contract_validator(OPENAPI_SPEC)
    assert set(validator.frozen_operations) == {"listFinanceStatsAreas", "getFinanceStats"}

    sample = _sample_release()
    answers = build_frozen_answers(sample)
    assert [addr for _, addr, _ in answers] == [
        "/v1/finance-stats",
        "/v1/finance-stats/999950028028",
    ]

    out_dir = tmp_path / "api"
    unrelated = out_dir / "README.md"
    stale_area = out_dir / "v1" / "finance-stats" / "999950099099.json"
    unrelated.parent.mkdir(parents=True, exist_ok=True)
    stale_area.parent.mkdir(parents=True, exist_ok=True)
    unrelated.write_text("keep\n", encoding="utf-8")
    stale_area.write_text("{}\n", encoding="utf-8")

    written = freeze_release(sample, out_dir, spec_path=OPENAPI_SPEC)
    assert {p.relative_to(out_dir).as_posix() for p in written} == {
        "v1/finance-stats.json",
        "v1/finance-stats/999950028028.json",
    }
    assert unrelated.is_file()
    assert not stale_area.exists()

    for path in written:
        raw = path.read_text(encoding="utf-8")
        parsed = json.loads(raw)
        assert raw == json.dumps(parsed, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        assert "Wegweiser Kommune – Finanzen" in raw


def test_freeze_release_refuses_invalid_answer_without_writing(tmp_path: Path) -> None:
    bad = replace(
        _sample_release(),
        release=replace(_sample_release().release, label="bad-label"),
    )
    out_dir = tmp_path / "api"
    with pytest.raises(ContractValidationError) as exc_info:
        freeze_release(bad, out_dir, spec_path=OPENAPI_SPEC)
    assert exc_info.value.address == "/v1/finance-stats"
    assert not out_dir.exists()


def test_freeze_release_works_into_any_directory_from_published_alone(tmp_path: Path) -> None:
    sample = _sample_release()
    rel = sample.release

    class _FakeCur:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FakeCur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _FakeCur:
            q = " ".join(query.split())
            if "FROM published.release" in q:
                self._one = (
                    rel.release_id,
                    rel.dataset_id,
                    rel.label,
                    rel.released_at,
                    rel.licence,
                    rel.ars,
                    rel.area_name,
                    rel.note,
                )
            elif "FROM published.source" in q:
                self._all = [
                    (s.key, s.title, s.publisher, s.address, s.licence) for s in sample.sources
                ]
            elif "FROM published.finanzstatistik_indicator" in q:
                self._all = [
                    (
                        r.ars,
                        r.area_name,
                        r.fiscal_year,
                        r.indicator,
                        r.value,
                        r.unit,
                        r.source_key,
                        r.source_title,
                        r.publisher,
                        r.licence,
                        r.official_url,
                        r.sha256,
                    )
                    for r in sample.rows
                ]
            elif "FROM published.finanzstatistik_break" in q:
                self._all = [
                    (
                        b.ars,
                        b.indicator,
                        b.source_key,
                        b.fiscal_year,
                        b.kind,
                        b.text_de,
                        b.text_en,
                    )
                    for b in sample.breaks
                ]
            elif "FROM published.finanzstatistik_history_check" in q:
                self._all = [
                    (
                        c.ars,
                        c.status,
                        c.indicator_count,
                        c.primary_debt_per_resident_code,
                        c.primary_debt_total_code,
                        c.tax_rate_series_count,
                        list(c.tax_rate_overlap_years),
                        c.tax_rate_transition_year,
                        c.break_count,
                        list(c.non_public_only_years),
                    )
                    for c in sample.history_checks
                ]
            return self

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        def cursor(self) -> _FakeCur:
            return _FakeCur()

    conn: Any = _FakeConn()
    standalone_out = tmp_path / "standalone" / "api"
    written = freeze_release(conn, standalone_out, release="latest", spec_path=OPENAPI_SPEC)
    assert {p.relative_to(standalone_out).as_posix() for p in written} == {
        "v1/finance-stats.json",
        "v1/finance-stats/999950028028.json",
    }
    area_list = json.loads((standalone_out / "v1" / "finance-stats.json").read_text("utf-8"))
    assert area_list["release"]["licence"] == "DL-DE-BY-2.0"
    assert area_list["sources"] == [s.to_dict() for s in sample.sources]

    # Freezing a release with breaks validates against OpenAPI and writes the breaks array.
    with_breaks = replace(
        sample,
        breaks=(
            SeriesBreakRow(
                ars="999950028028",
                indicator="debt_core_total",
                source_key=SAMPLE_DEBT_SOURCE.key,
                fiscal_year=2024,
                kind="definition",
                text_de="Neue Definition ab 2024.",
                text_en="New definition from 2024.",
            ),
        ),
        history_checks=(replace(sample.history_checks[0], break_count=1),),
    )
    breaks_out = tmp_path / "with_breaks_api"
    freeze_release(with_breaks, breaks_out, spec_path=OPENAPI_SPEC)
    stats_json = json.loads(
        (breaks_out / "v1" / "finance-stats" / "999950028028.json").read_text("utf-8")
    )
    assert stats_json["indicators"][0]["breaks"][0]["kind"] == "definition"

    # Missing stored history checks abort freeze_release before writing any file.
    missing_checks = replace(sample, history_checks=())
    missing_out = tmp_path / "missing_checks_api"
    with pytest.raises(ProblemError) as exc_info:
        freeze_release(missing_checks, missing_out, spec_path=OPENAPI_SPEC)
    assert exc_info.value.code == "missing_history_checks"
    assert "release and freeze" in exc_info.value.detail.lower()
    assert not missing_out.exists()


def test_release_and_freeze_cli_errors_cleanly(
    tmp_path: Path,
    musterstadt_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as missing_actor:
        cli_mod.main(["release", "--instance", str(musterstadt_dir), "--out", str(tmp_path)])
    assert missing_actor.value.code == 2
    assert "--released-by" in capsys.readouterr().err

    def fail_db_url() -> str:
        msg = "MALENTER_DATABASE_URL is not set"
        raise config.ConfigError(msg)

    monkeypatch.setattr(config, "database_url", fail_db_url)
    rc_rel = cli_mod.main(
        [
            "release",
            "--instance",
            str(musterstadt_dir),
            "--out",
            str(tmp_path),
            "--released-by",
            "tester",
        ]
    )
    assert rc_rel == 1
    assert "MALENTER_DATABASE_URL" in capsys.readouterr().err

    rc_freeze = cli_mod.main(
        [
            "freeze",
            "--release",
            "latest",
            "--out",
            str(tmp_path / "api"),
            "--spec",
            str(OPENAPI_SPEC),
        ]
    )
    assert rc_freeze == 1
    assert "MALENTER_DATABASE_URL" in capsys.readouterr().err

    rc_no_spec = cli_mod.main(
        [
            "freeze",
            "--release",
            "latest",
            "--out",
            str(tmp_path / "api"),
            "--spec",
            str(tmp_path / "missing.yaml"),
        ]
    )
    assert rc_no_spec == 1
    assert "missing.yaml" in capsys.readouterr().err
