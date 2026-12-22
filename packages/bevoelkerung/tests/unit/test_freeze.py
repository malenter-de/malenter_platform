"""Unit tests for ``bevoelkerung.freeze`` contract validation, JSON export and CLI."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from bevoelkerung import __main__ as cli_mod
from bevoelkerung.answers import (
    PopulationRow,
    PublishedPopulationRelease,
)
from bevoelkerung.freeze import (
    build_frozen_answers,
    freeze_release,
    load_contract_validator,
)
from bevoelkerung.release import SourceInfo
from malenter.freeze import ContractValidationError, ReleaseRow

pytestmark = pytest.mark.unit

OPENAPI_SPEC = Path(__file__).resolve().parents[4] / "spec" / "api" / "bevoelkerung.openapi.yaml"

SAMPLE_SOURCE = SourceInfo(
    id="musterland_population",
    title="Bevölkerung der Gemeinden im Musterland",
    publisher="Statistisches Landesamt Musterland",
    address="https://opendata.example.invalid",
    licence="DL-DE-BY-2.0",
)

SAMPLE_HISTORY_SOURCE = SourceInfo(
    id="musterland_population_timeline",
    title="Bevölkerungsstand nach Altersgruppen in Musterstadt am 31.12.",
    publisher="Statistisches Landesamt Musterland",
    address="https://opendata.example.invalid",
    licence="DL-DE-BY-2.0",
)


def _sample_release() -> PublishedPopulationRelease:
    return PublishedPopulationRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="bevoelkerung",
            label="2026-12-17.1",
            released_at=datetime(2026, 12, 17, 14, 30, tzinfo=UTC),
            licence="DL-DE-BY-2.0",
            ars="990550028028",
            area_name="Musterstadt",
            note="Initial release",
        ),
        source=SAMPLE_SOURCE,
        rows=(
            PopulationRow(
                ars="990550028028",
                area_name="Musterstadt",
                reference_date=date(2021, 12, 31),
                residents=1000,
                male=490,
                female=510,
                basis="Zensus 2011",
                official_url="https://stats.example.invalid/pop_2021.xlsx",
                sha256="a" * 64,
            ),
            PopulationRow(
                ars="990550028028",
                area_name="Musterstadt",
                reference_date=date(2025, 12, 31),
                residents=1050,
                male=500,
                female=550,
                basis="Zensus 2022",
                official_url="https://stats.example.invalid/pop_2025.xlsx",
                sha256="c" * 64,
            ),
        ),
    )


def test_freeze_release_writes_validated_sorted_json_and_prunes_stale_only(tmp_path: Path) -> None:
    validator = load_contract_validator(OPENAPI_SPEC)
    assert set(validator.frozen_operations) == {"listPopulationAreas", "getPopulation"}

    sample = _sample_release()
    answers = build_frozen_answers(sample)
    assert [addr for _, addr, _ in answers] == ["/v1/population", "/v1/population/990550028028"]

    out_dir = tmp_path / "api"
    # Pre-seed an unrelated file and a stale area file under v1/population/.
    unrelated = out_dir / "README.md"
    stale_area = out_dir / "v1" / "population" / "990550099099.json"
    unrelated.parent.mkdir(parents=True, exist_ok=True)
    stale_area.parent.mkdir(parents=True, exist_ok=True)
    unrelated.write_text("keep\n", encoding="utf-8")
    stale_area.write_text("{}\n", encoding="utf-8")

    written = freeze_release(sample, out_dir, spec_path=OPENAPI_SPEC)
    assert {p.relative_to(out_dir).as_posix() for p in written} == {
        "v1/population.json",
        "v1/population/990550028028.json",
    }
    assert unrelated.is_file()
    assert not stale_area.exists()

    for path in written:
        raw = path.read_text(encoding="utf-8")
        parsed = json.loads(raw)
        assert raw == json.dumps(parsed, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        assert "Bevölkerung" in raw  # UTF-8 umlauts preserved without ASCII escaping


def test_freeze_release_refuses_invalid_answer_without_writing(tmp_path: Path) -> None:
    bad = replace(
        _sample_release(),
        release=replace(_sample_release().release, label="bad-label"),
    )
    out_dir = tmp_path / "api"
    with pytest.raises(ContractValidationError) as exc_info:
        freeze_release(bad, out_dir, spec_path=OPENAPI_SPEC)
    assert exc_info.value.address == "/v1/population"
    assert not out_dir.exists()


def test_freeze_release_works_into_any_directory_from_published_alone_without_manifest(
    tmp_path: Path,
) -> None:
    """``freeze_release`` reads ``published.source`` and writes into any directory with no manifest (Req 8)."""
    sample = _sample_release()
    rel = replace(sample.release, licence="CC-BY-4.0")
    source = replace(SAMPLE_SOURCE, licence="DL-DE-BY-2.0")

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
                    (
                        "musterland_population",
                        source.title,
                        source.publisher,
                        source.address,
                        source.licence,
                    )
                ]
            elif "FROM published.bevoelkerung_population" in q:
                self._all = [
                    (
                        r.ars,
                        r.area_name,
                        r.reference_date,
                        r.residents,
                        r.male,
                        r.female,
                        r.basis,
                        r.official_url,
                        r.sha256,
                        r.source_id,
                    )
                    for r in sample.rows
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
    standalone_out = tmp_path / "any" / "standalone" / "folder"
    written = freeze_release(conn, standalone_out, release="latest", spec_path=OPENAPI_SPEC)
    assert {p.relative_to(standalone_out).as_posix() for p in written} == {
        "v1/population.json",
        "v1/population/990550028028.json",
    }
    area_list = json.loads((standalone_out / "v1" / "population.json").read_text("utf-8"))
    assert area_list["release"]["licence"] == "CC-BY-4.0"
    assert area_list["source"] == source.to_dict()


def test_freeze_cli_errors_cleanly_without_database_url_missing_spec_or_removed_manifest_flag(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("MALENTER_DATABASE_URL", raising=False)
    rc_no_url = cli_mod.main(
        [
            "freeze",
            "--release",
            "latest",
            "--out",
            str(tmp_path / "out"),
            "--spec",
            str(OPENAPI_SPEC),
        ]
    )
    assert rc_no_url == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "MALENTER_DATABASE_URL" in captured.err

    rc_no_spec = cli_mod.main(
        [
            "freeze",
            "--release",
            "latest",
            "--out",
            str(tmp_path / "out"),
            "--spec",
            str(tmp_path / "missing.yaml"),
        ]
    )
    assert rc_no_spec == 1
    assert "missing.yaml" in capsys.readouterr().err

    # --manifest was removed once published.source entered the database (Req 8).
    with pytest.raises(SystemExit) as bad_flag:
        cli_mod.main(
            [
                "freeze",
                "--release",
                "latest",
                "--out",
                str(tmp_path / "out"),
                "--manifest",
                str(tmp_path / "manifest.json"),
            ]
        )
    assert bad_flag.value.code == 2


def test_freeze_release_validates_two_source_release(tmp_path: Path) -> None:
    """Freezing a two-source release writes valid JSON carrying ``sources`` and ``source_id``."""
    multi = PublishedPopulationRelease(
        release=_sample_release().release,
        source=SAMPLE_SOURCE,
        sources=(SAMPLE_SOURCE, SAMPLE_HISTORY_SOURCE),
        rows=(
            PopulationRow(
                ars="990550028028",
                area_name="Musterstadt",
                reference_date=date(2000, 12, 31),
                residents=960,
                male=None,
                female=None,
                basis="Volkszählung 1987",
                official_url="https://region.example.invalid/detail_timelineexport/999/",
                sha256="d" * 64,
                source_id="musterland_population_timeline",
            ),
            PopulationRow(
                ars="990550028028",
                area_name="Musterstadt",
                reference_date=date(2025, 12, 31),
                residents=1050,
                male=500,
                female=550,
                basis="Zensus 2022",
                official_url="https://stats.example.invalid/pop_2025.xlsx",
                sha256="c" * 64,
                source_id="musterland_population",
            ),
        ),
    )
    out_dir = tmp_path / "multi_api"
    written = freeze_release(multi, out_dir, spec_path=OPENAPI_SPEC)
    assert len(written) == 2
    pop = json.loads((out_dir / "v1" / "population" / "990550028028.json").read_text("utf-8"))
    assert pop["sources"] == [
        SAMPLE_SOURCE.to_entry_dict(),
        SAMPLE_HISTORY_SOURCE.to_entry_dict(),
    ]
    assert [f["source_id"] for f in pop["figures"]] == [
        "musterland_population_timeline",
        "musterland_population",
    ]
