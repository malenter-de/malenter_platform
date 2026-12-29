"""Sandboxed-vs-direct real-archive reading parity tests for ``wahlen``.

Verifies that reading every archived federal, state, local and GERDA kept-copy
election file behind ``malenter.sandbox`` produces the exact same neutral
``Reading`` as calling ``election_files`` directly.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import read_election_file, reading_from_json
from wahlen.cli import main as wahlen_main
from wahlen.reader import read_election_file_sandboxed

pytestmark = pytest.mark.system

MALENTE_ARS = "010550028028"


@pytest.mark.timeout(180)
def test_malente_archive_sandboxed_readings_equal_direct_readings(
    federal_archive: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Req. 4: sandboxed readings equal direct readings across the federal archive."""
    _ = sandbox_worker_if_no_bwrap
    for rel in sorted(federal_archive.rglob("*.zip")):
        direct = read_election_file(rel, key=MALENTE_ARS)
        sandboxed = read_election_file_sandboxed(rel, key=MALENTE_ARS)
        assert sandboxed == direct, str(rel)


@pytest.mark.timeout(180)
def test_malente_archive_state_sandboxed_readings_equal_direct_readings(
    statistik_nord_archive: Path,
    wahlen_sh_archive: Path,
    gerda_archive: Path,
    capsys: pytest.CaptureFixture[str],
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Req. 4: sandboxed CLI readings equal direct readings across state and GERDA archives."""
    _ = sandbox_worker_if_no_bwrap
    sn, wsh, gerda = statistik_nord_archive, wahlen_sh_archive, gerda_archive
    sn_rels = (
        "landtag-2005/Landtagswahl_2005_in_Schleswig-Holstein_Ergebnisse_der_Wahlbezirke.xlsx",
        "landtag-2009/DatenL2009Wb.xls",
        "landtag-2017/LTW2017_e_Inter_Down_5.xlsx",
        "kommunal-2008/DatenK2008Wb.xls",
        "kommunal-2018/SH-WB-Kommunalwahl-2018-endgueltige-Ergebnisse_ergänzt.xlsx",
        "kommunal-2018/Endgültige_Ergebnisse_Gemeindewahlen_SH_2018.xlsx",
    )
    wsh_pairs = (
        ("landtag-2022/ergebnis-download.csv", "landtag-2022/Feldbezeichnungen_Ltw_SH_2022.xlsx"),
        (
            "kreiswahl-2023/ergebnis-download-kreiswahl.csv",
            "kreiswahl-2023/kreiswahlen_wahlvorschlaege_feldbezeichner.xlsx",
        ),
        (
            "gemeindewahl-2023/ergebnis-download-gemeindewahl.csv",
            "gemeindewahl-2023/gemeindewahlen_wahlvorschlaege_feldbezeichner.xlsx",
        ),
        (
            "bundestag-2021/ergebnis-download-bundestagswahl_2021_sh.csv",
            "bundestag-2021/feldbezeichner_btw21-sh.xlsx",
        ),
        (
            "bundestag-2025/ergebnis-download-bundestagswahl_2025_sh.csv",
            "bundestag-2025/feldbezeichner_btw25-sh.xlsx",
        ),
        (
            "europa-2024/ergebnis-download-europawahl_2024_sh.csv",
            "europa-2024/feldbezeichnungen_export_ew24_sh_gebiet_stand_14052024.xlsx",
        ),
    )
    gerda_specs: tuple[tuple[str, str | None], ...] = (
        ("landtag/Schleswig-Holstein_1996_Landtagswahl_Infodat.xlsx", None),
        ("landtag/Schleswig-Holstein_2000_Landtagswahl.xls", None),
        ("landtag/Schleswig-Holstein_2012_Landtag.xls", None),
        ("kommunal/sh_1994.xlsx", "010"),
        ("kommunal/sh_1998.xlsx", "010"),
        ("kommunal/sh_2003.xlsx", "010"),
        ("kommunal/sh_gemeindewahlen_2013.xlsx", "010"),
    )
    state_files: list[tuple[Path, Path | None, str | None]] = [
        *((sn / rel, None, None) for rel in sn_rels),
        *((wsh / c, wsh / m, None) for c, m in wsh_pairs),
        *((gerda / rel, None, sp) for rel, sp in gerda_specs),
    ]
    for fpath, comp, sp in state_files:
        argv = ["read", str(fpath), "--key", MALENTE_ARS]
        if comp is not None:
            argv.extend(["--companion", str(comp)])
        if sp is not None:
            argv.extend(["--state-prefix", sp])
        rc = wahlen_main(argv)
        captured = capsys.readouterr()
        assert rc == 0, f"{fpath.name}: {captured.err}"
        cli_reading = reading_from_json(captured.out)
        direct_reading = read_election_file(fpath, key=MALENTE_ARS, companion=comp, state_prefix=sp)
        assert cli_reading == direct_reading, fpath.name


@pytest.mark.timeout(180)
def test_malente_archive_local_sandboxed_readings_equal_direct_readings(
    kreis_oh_archive: Path,
    kreis_ploen_archive: Path,
    malente_archive: Path,
    capsys: pytest.CaptureFixture[str],
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Req. 1: sandboxed CLI readings equal direct readings across the local archives."""
    _ = sandbox_worker_if_no_bwrap
    oh, ploen, malente = kreis_oh_archive, kreis_ploen_archive, malente_archive
    local_files = [
        oh / "2026-12-25/GW2008/malente.htm",
        oh / "2026-12-25/KW2013/wahl.html",
        ploen / "2026-12-25/ltw2012.js",
        ploen / "2026-12-25/ltw2017.js",
        malente / "2026-12-25/archiv/bw2016.js",
        malente / "2026-12-25/archiv/ergebniszusammenstellung_gemeindewahl_2018_001.pdf",
        malente
        / "2026-12-25/Wahlen/BuergermeisterWahl_2022/finales_ergebnis_der_bm-wahl_am_08.05.2022.pdf",
    ]
    for fpath in local_files:
        rc = wahlen_main(["read", str(fpath), "--key", MALENTE_ARS, "--area-name", "Malente"])
        captured = capsys.readouterr()
        assert rc == 0, f"{fpath.name}: {captured.err}"
        cli_reading = reading_from_json(captured.out)
        direct_reading = read_election_file(fpath, key=MALENTE_ARS, area_name="Malente")
        assert cli_reading == direct_reading, fpath.name


@pytest.mark.timeout(300)
def test_malente_archive_unkeyed_federal_zips_match_direct_readings(
    federal_archive: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """M1: reading whole federal ZIPs without --key behind the sandbox equals direct reading."""
    _ = sandbox_worker_if_no_bwrap
    by_name = {p.name: p for p in federal_archive.rglob("*.zip")}
    for zip_name in ("btw25_wbz.zip", "ew24_wbz.zip"):
        assert zip_name in by_name, f"missing {zip_name} in {federal_archive}"
        zip_path = by_name[zip_name]
        direct = read_election_file(zip_path, key=None)
        sandboxed = read_election_file_sandboxed(zip_path, key=None)
        assert sandboxed == direct, zip_name
