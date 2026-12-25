"""Integration tests exercising synthetic multi-year workbooks across layout variants."""

from __future__ import annotations

import importlib
import subprocess
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from bevoelkerung import load as bev_load
from bevoelkerung.instance import load_instance, load_source
from bevoelkerung.load import (
    LoadError,
    prepare_files,
    read_population_file,
    read_timeline_file,
    verify_overlap,
)
from bevoelkerung.reader import read_timeline_csv, read_workbook
from malenter._sandbox_codec import dumps_typed, loads_typed
from malenter.intake import check_file
from malenter.sandbox import bwrap_available


def _require_bwrap() -> None:
    ok, reason = bwrap_available()
    if not ok:
        pytest.skip(f"bwrap user namespaces unavailable in this environment: {reason}")


def _install_inprocess_sandbox_if_needed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use real bwrap when available; otherwise run intake + reader + JSON codec in-process."""
    if bwrap_available()[0]:
        return

    def _run_local(
        path: Path,
        target: str,
        return_type: Any,
        *,
        kind: str | None = None,
        kwargs: dict[str, Any] | None = None,
        exceptions: Sequence[Any] = (),
        **_extra: Any,
    ) -> Any:
        check_file(path, kind=kind, exceptions=exceptions)
        mod_name, _sep, attr_name = target.partition(":")
        fn = getattr(importlib.import_module(mod_name), attr_name)
        raw = fn(path, **(kwargs or {}))
        return loads_typed(dumps_typed(raw), return_type)

    monkeypatch.setattr(bev_load, "run_reader_in_sandbox", _run_local)


@pytest.mark.integration
def test_reader_handles_both_census_eras_and_shifted_headers(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_workbook: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Synthetic workbooks covering 2018-2021 (7-digit int AGS, shifted header) and 2022-2025."""
    early = build_workbook(
        tmp_path / "early_2021.xlsx",
        quarter_label="4. Quartal 2021",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2011",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2021 nach Gemeinden und Kreisen",
        header_row_offset=1,
        rows=[
            (9001000, "STADT A", 12000, 12500, 24500),
            ("99055", "Landkreis Muster", 5000, 5200, 10200),
            ("99055001", "Gemeinde Nord", 2400, 2500, 4900),
            ("99055028", "Musterstadt", 2600, 2700, 5300),
            (None, "Musterland", 17000, 17700, 34700),
        ],
    )
    late = build_workbook(
        tmp_path / "late_2022.xlsx",
        quarter_label="4. Quartal 2022",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 30. Dezember 2022 nach Gemeinden und Kreisen",
        rows=[
            ("09001000", "STADT A", 12100, 12600, 24700),
            ("99055", "Landkreis Muster", 5100, 5300, 10400),
            ("99055001", "Gemeinde Nord", 2450, 2550, 5000),
            ("99055028", "Musterstadt", 2650, 2750, 5400),
            (1, "Musterland", 17200, 17900, 35100),
        ],
    )

    r_early = read_workbook(early)
    r_late = read_workbook(late)

    assert r_early.reference_date == date(2021, 12, 31)
    assert r_early.basis == "Zensus 2011"
    assert [rec.ags for rec in r_early.records] == ["09001000", "99055001", "99055028"]

    assert r_late.reference_date == date(2022, 12, 31)
    assert r_late.basis == "Zensus 2022"
    assert [rec.ags for rec in r_late.records] == ["09001000", "99055001", "99055028"]
    assert r_late.records[-1].total == 5400

    instance = load_instance(musterstadt_dir)
    source = load_source(musterstadt_dir, "population")
    _install_inprocess_sandbox_if_needed(monkeypatch)
    assert read_population_file(early)[0] == r_early
    assert read_population_file(late)[0] == r_late
    prepared = prepare_files([early, late], instance=instance, source=source)
    assert [(p.workbook.reference_date, p.record.total, p.official_url) for p in prepared] == [
        (date(2021, 12, 31), 5300, "https://stats.example.invalid/pop_2021.xlsx"),
        (date(2022, 12, 31), 5400, "https://stats.example.invalid/pop_2022.xlsx"),
    ]


@pytest.mark.integration
# Two fresh interpreters; five seconds are not enough on a busy machine.
@pytest.mark.timeout(60)
def test_cli_reports_missing_database_url_in_fresh_interpreter(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_workbook: Any,
) -> None:
    """In a fresh interpreter without MALENTER_DATABASE_URL, the CLI exits 1 with a clear error."""
    wb = build_workbook(
        tmp_path / "pop_2025.xlsx",
        rows=[("99055028", "Musterstadt", 500, 550, 1050)],
    )
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "bevoelkerung",
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "population",
            "--fetched-at",
            "2026-12-17",
            str(wb),
        ],
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 1
    assert run.stdout == ""
    assert "MALENTER_DATABASE_URL" in run.stderr


@pytest.mark.integration
def test_timeline_csv_and_workbooks_prepare_and_verify_overlap(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_workbook: Any,
    build_timeline_csv: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Synthetic workbooks and timeline CSV agree on overlapping years and prepare cleanly."""
    wb_2021 = build_workbook(
        tmp_path / "pop_2021.xlsx",
        quarter_label="4. Quartal 2021",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2011",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2021 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 2600, 2700, 5300)],
    )
    wb_2022 = build_workbook(
        tmp_path / "pop_2022.xlsx",
        quarter_label="4. Quartal 2022",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 30. Dezember 2022 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 2650, 2750, 5400)],
    )
    csv_rows = [
        (2010, [850, 350, 250, 1400, 1150, 1250], 5250),
        *(
            (
                year,
                [800, 340, 220, 1350, 1140, 1250 + (year - 2011) * 10],
                5100 + (year - 2011) * 10,
            )
            for year in range(2011, 2021)
        ),
        (2021, [780, 320, 240, 1160, 1300, 1500], 5300),
        (2022, [790, 310, 250, 1200, 1320, 1530], 5400),
    ]
    csv_path = build_timeline_csv(
        tmp_path / "770",
        area_name="Musterstadt",
        rows=csv_rows,
    )

    wbs = [read_workbook(wb_2021), read_workbook(wb_2022)]
    tl = read_timeline_csv(csv_path)
    instance = load_instance(musterstadt_dir)
    hist_source = load_source(musterstadt_dir, "population_history")

    verified = verify_overlap(wbs, tl, ars=instance.area.ars, expected_area_name=instance.area.name)
    assert verified == (date(2021, 12, 31), date(2022, 12, 31))

    _install_inprocess_sandbox_if_needed(monkeypatch)
    assert read_timeline_file(csv_path)[0] == tl
    prepared = prepare_files([csv_path], instance=instance, source=hist_source)
    assert len(prepared) == 13
    assert all(p.male is None and p.female is None for p in prepared)
    by_date = {p.reference_date: (p.residents, p.basis) for p in prepared}
    assert by_date[date(2010, 12, 31)] == (5250, "Volkszählung 1987")
    assert by_date[date(2011, 12, 31)] == (5100, "Zensus 2011")
    assert by_date[date(2021, 12, 31)] == (5300, "Zensus 2011")
    assert by_date[date(2022, 12, 31)] == (5400, "Zensus 2022")

    bad_csv = build_timeline_csv(
        tmp_path / "770_bad",
        area_name="Musterstadt",
        rows=[(2021, [780, 320, 240, 1160, 1300, 1501], 5301)],
    )
    with pytest.raises(LoadError, match=r"2021-12-31.*5300.*5301"):
        verify_overlap(wbs, read_timeline_csv(bad_csv), ars=instance.area.ars)


@pytest.mark.integration
def test_sandbox_population_and_timeline_parity(
    tmp_path: Path,
    build_workbook: Any,
    build_timeline_csv: Any,
) -> None:
    """Real bwrap parity: sandboxed population workbook and timeline CSV match direct reads."""
    _require_bwrap()
    wb = build_workbook(
        tmp_path / "pop_2025.xlsx",
        rows=[("99055028", "Musterstadt", 500, 550, 1050)],
    )
    csv_path = build_timeline_csv(
        tmp_path / "770",
        area_name="Musterstadt",
        rows=[(2025, [150, 100, 100, 300, 200, 200], 1050)],
    )
    assert read_population_file(wb)[0] == read_workbook(wb)
    assert read_timeline_file(csv_path)[0] == read_timeline_csv(csv_path)
