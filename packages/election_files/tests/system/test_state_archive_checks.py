"""Additional archive proof checks for CLI defaults, key/district consistency and associations.

Skipped when ``ELECTION_FILES_STATISTIK_NORD_ARCHIVE`` or
``ELECTION_FILES_WAHLEN_SH_ARCHIVE`` is unset.
"""

from __future__ import annotations

import io
import tomllib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from election_files import cli, reading_from_json

pytestmark = pytest.mark.system

REPO_ROOT = Path(__file__).resolve().parents[4]
INSTANCE_TOML = REPO_ROOT / "instances" / "malente" / "instance.toml"


def _load_instance_ars() -> str:
    data = tomllib.loads(INSTANCE_TOML.read_text(encoding="utf-8"))
    ars = data["area"]["ars"]
    assert isinstance(ars, str) and len(ars) == 12
    return ars


def _archive_files(sn: Path, wsh: Path) -> list[tuple[str, Path, Path | None]]:
    return [
        (
            "state-2005",
            sn
            / "landtag-2005/Landtagswahl_2005_in_Schleswig-Holstein_Ergebnisse_der_Wahlbezirke.xlsx",
            None,
        ),
        ("state-2009", sn / "landtag-2009/DatenL2009Wb.xls", None),
        ("state-2017", sn / "landtag-2017/LTW2017_e_Inter_Down_5.xlsx", None),
        (
            "state-2022",
            wsh / "landtag-2022/ergebnis-download.csv",
            wsh / "landtag-2022/Feldbezeichnungen_Ltw_SH_2022.xlsx",
        ),
        ("county-2008", sn / "kommunal-2008/DatenK2008Wb.xls", None),
        (
            "county-2018",
            sn / "kommunal-2018/SH-WB-Kommunalwahl-2018-endgueltige-Ergebnisse_ergänzt.xlsx",
            None,
        ),
        (
            "county-2023",
            wsh / "kreiswahl-2023/ergebnis-download-kreiswahl.csv",
            wsh / "kreiswahl-2023/kreiswahlen_wahlvorschlaege_feldbezeichner.xlsx",
        ),
        (
            "municipal-2018",
            sn / "kommunal-2018/Endgültige_Ergebnisse_Gemeindewahlen_SH_2018.xlsx",
            None,
        ),
        (
            "municipal-2023",
            wsh / "gemeindewahl-2023/ergebnis-download-gemeindewahl.csv",
            wsh / "gemeindewahl-2023/gemeindewahlen_wahlvorschlaege_feldbezeichner.xlsx",
        ),
        (
            "federal-2021",
            wsh / "bundestag-2021/ergebnis-download-bundestagswahl_2021_sh.csv",
            wsh / "bundestag-2021/feldbezeichner_btw21-sh.xlsx",
        ),
        (
            "federal-2025",
            wsh / "bundestag-2025/ergebnis-download-bundestagswahl_2025_sh.csv",
            wsh / "bundestag-2025/feldbezeichner_btw25-sh.xlsx",
        ),
        (
            "europe-2024",
            wsh / "europa-2024/ergebnis-download-europawahl_2024_sh.csv",
            wsh / "europa-2024/feldbezeichnungen_export_ew24_sh_gebiet_stand_14052024.xlsx",
        ),
    ]


@pytest.mark.timeout(120)
def test_cli_reads_all_archive_files_with_documented_default(
    statistik_nord_archive: Path,
    wahlen_sh_archive: Path,
) -> None:
    """Reproduce H1: CLI must read all 12 archive files (incl. Municipal 2018) with default flags."""
    ars = _load_instance_ars()
    for label, fpath, comp in _archive_files(statistik_nord_archive, wahlen_sh_archive):
        argv = ["read", str(fpath), "--key", ars]
        if comp is not None:
            argv.extend(["--companion", str(comp)])
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli.main(argv)
        assert rc == 0, f"{label}: CLI exited {rc}: {err.getvalue()}"
        reading = reading_from_json(out.getvalue())
        assert reading.units or reading.printed_totals, f"{label}: empty CLI output"
