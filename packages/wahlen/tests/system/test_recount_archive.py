"""Every published figure of the elections, recounted from the originals without our readers.

Freezes ``instances/malente`` from the six archives and runs ``recount.py`` over
the answers: all elections with the fixed seed's five districts, then every
district, then the places against the municipality. Skipped where an archive
variable is unset, or ``xls2csv`` or ``pdftotext`` is missing.
"""

from __future__ import annotations

import importlib
import shutil
import sys
from pathlib import Path

import pytest

from wahlen.freeze import freeze_instance

sys.path.insert(0, str(Path(__file__).resolve().parent))
recount = importlib.import_module("recount")
sums = importlib.import_module("recount_sums")

pytestmark = pytest.mark.system

MALENTE_INSTANCE = Path(__file__).resolve().parents[4] / "instances" / "malente"


@pytest.mark.timeout(300)
def test_recount_of_every_election_finds_no_difference(
    federal_archive: Path,
    statistik_nord_archive: Path,
    wahlen_sh_archive: Path,
    kreis_oh_archive: Path,
    kreis_ploen_archive: Path,
    malente_archive: Path,
    gerda_archive: Path,
    statistische_bibliothek_archive: Path,
    bundeswahlleiterin_laender_archive: Path,
    tmp_path: Path,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    for tool in ("xls2csv", "pdftotext"):
        if shutil.which(tool) is None:
            pytest.skip(f"{tool} is not installed")
    archives = {
        "bundeswahlleiterin": federal_archive,
        "bundeswahlleiterin_laender": bundeswahlleiterin_laender_archive,
        "statistik_nord": statistik_nord_archive,
        "wahlen_sh": wahlen_sh_archive,
        "kreis_oh": kreis_oh_archive,
        "kreis_ploen": kreis_ploen_archive,
        "malente_de": malente_archive,
        "gerda": gerda_archive,
        "statistische_bibliothek": statistische_bibliothek_archive,
    }
    out = tmp_path / "frozen"
    freeze_instance(MALENTE_INSTANCE, archives, out)

    place_sums = sums.check_answers(out)
    repeats = sums.check_repeats(out)
    drawn = recount.recount(out, MALENTE_INSTANCE, archives)
    print(recount.report(drawn, place_sums, repeats, seed=recount.DEFAULT_SEED))
    every = recount.recount(out, MALENTE_INSTANCE, archives, districts=0)

    assert len(drawn) == len(every) == 61
    assert [d for t in (*drawn, *every) for d in t.differences] == []
    assert [d for s in (*place_sums, *repeats) for d in s.differences] == []
    assert all(s.figures for s in repeats)
    assert all(t.figures for t in drawn)
    assert all(len(t.drawn) == min(5, t.of_districts) for t in drawn)
    assert sum(s.figures for s in place_sums) > 900
