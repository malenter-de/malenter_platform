"""Real-archive proof tests for municipalities with unstated postal_mode (M1).

Freezes the three Schleswig-Holstein municipalities identified in review 2
against the real Statistik Nord and wahlen-sh.de archives and verifies that
unstated postal modes produce ``basis="unknown"``, no ``ballot_box_result``,
a bilingual reader note, and no comparison or joined history line.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from malenter.freeze import ContractValidator
from wahlen.freeze import freeze_instance
from wahlen.math_rules import READER_NOTE_UNSTATED_POSTAL_MODE, REASON_UNKNOWN_BASIS

pytestmark = pytest.mark.system

_SN_2009_SHA = "633e3d8aad2faf011622b3ebd7ff0505b80648f77a796243c725e189a6cfd5c4"
_SN_2017_SHA = "01c9114ac3ba375e87d8e207c39110720371d436fe3b9e61a33de43dbd5963eb"
_WSH_2022_SHA = "b3b7bbf2780493a0788ce0abf845cb8179c2034fddc80069c1b9e79ba4aa902c"
_WSH_2022_COMP_SHA = "5f98aa222ffeddbfc978e41c88c9bda139c56a838c2758f0d15e21572dfc5ecf"


def _write_temp_instance(
    root: Path,
    *,
    ars: str,
    name: str,
    sources_toml: str,
    unresolved_slugs: tuple[str, ...],
) -> None:
    elections_dir = root / "elections"
    elections_dir.mkdir(parents=True, exist_ok=True)
    (root / "instance.toml").write_text(
        f'state = "SH"\n\n[area]\nars = "{ars}"\nname = "{name}"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (elections_dir / "sources.toml").write_text(sources_toml, encoding="utf-8")
    unresolved_blocks = "\n\n".join(
        f'[[unresolved]]\nelection = "{slug}"\n'
        'reason = { de = "Prüfinstanz ohne Ortsteile.", en = "Test instance without places." }'
        for slug in unresolved_slugs
    )
    (elections_dir / "places.toml").write_text(unresolved_blocks + "\n", encoding="utf-8")
    (elections_dir / "gaps.toml").write_text("", encoding="utf-8")


_ELECTION_2009 = f"""
[[election]]
slug = "landtagswahl-2009"
kind = "state"
date = 2009-09-27
round = 1
title = {{ de = "Landtagswahl 2009", en = "State election 2009" }}

[[election.source]]
id = "sn-ltw-2009"
archive = "statistik_nord"
format = "state_workbook"
file = "landtag-2009/DatenL2009Wb.xls"
publisher = "Statistik Nord"
title = "Landtagswahl 2009"
official_url = "https://www.statistik-nord.de/fileadmin/Dokumente/Wahlen/Schleswig-Holstein/Landtagswahlen/2009/DatenL2009Wb.xls"
sha256 = "{_SN_2009_SHA}"
retrieved_on = 2026-12-25
licence = "other-open"
channel = "official"
role = "primary"
"""

_ELECTION_2017 = f"""
[[election]]
slug = "landtagswahl-2017"
kind = "state"
date = 2017-05-07
round = 1
title = {{ de = "Landtagswahl 2017", en = "State election 2017" }}

[[election.source]]
id = "sn-ltw-2017"
archive = "statistik_nord"
format = "state_workbook"
file = "landtag-2017/LTW2017_e_Inter_Down_5.xlsx"
publisher = "Statistik Nord"
title = "Landtagswahl 2017"
official_url = "https://www.statistik-nord.de/fileadmin/Dokumente/Wahlen/Schleswig-Holstein/Landtagswahlen/2017/endg%C3%BCltig/LTW2017_e_Inter_Down_5.xlsx"
sha256 = "{_SN_2017_SHA}"
retrieved_on = 2026-12-25
licence = "other-open"
channel = "official"
role = "primary"
"""

_ELECTION_2022 = f"""
[[election]]
slug = "landtagswahl-2022"
kind = "state"
date = 2022-05-08
round = 1
title = {{ de = "Landtagswahl 2022", en = "State election 2022" }}

[[election.source]]
id = "wsh-ltw-2022"
archive = "wahlen_sh"
format = "wahlen_sh_csv"
file = "landtag-2022/ergebnis-download.csv"
companion = "landtag-2022/Feldbezeichnungen_Ltw_SH_2022.xlsx"
companion_sha256 = "{_WSH_2022_COMP_SHA}"
publisher = "Statistik Nord (wahlen-sh.de)"
title = "Landtagswahl 2022"
official_url = "https://www.wahlen-sh.de/ltw_2022/ergebnis-download.csv"
sha256 = "{_WSH_2022_SHA}"
retrieved_on = 2026-12-25
licence = "DL-DE-BY-2.0"
channel = "official"
role = "primary"
"""


@pytest.mark.timeout(180)
def test_real_archive_unstated_postal_mode_municipalities_freeze_as_unknown(
    optional_state_archives: tuple[Path, Path] | None,
    tmp_path: Path,
    wahlen_validator: ContractValidator,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """M1: real SH municipalities with unstated districts never publish without_postal or compare."""
    _ = sandbox_worker_if_no_bwrap
    if optional_state_archives is None:
        pytest.skip(
            "ELECTION_FILES_STATISTIK_NORD_ARCHIVE and ELECTION_FILES_WAHLEN_SH_ARCHIVE "
            "must both be set"
        )
    sn_archive, wsh_archive = optional_state_archives
    archives = {"statistik_nord": sn_archive, "wahlen_sh": wsh_archive}

    # 1) 010560002002 (state 2022: 4 included, 1 unstated)
    inst_1 = tmp_path / "inst_010560002002"
    out_1 = tmp_path / "out_010560002002"
    _write_temp_instance(
        inst_1,
        ars="010560002002",
        name="Gemeinde 010560002002",
        sources_toml=_ELECTION_2022,
        unresolved_slugs=("landtagswahl-2022",),
    )
    freeze_instance(inst_1, archives, out_1)
    d1 = json.loads(
        (out_1 / "v1/elections/010560002002/elections/landtagswahl-2022.json").read_text(
            encoding="utf-8"
        )
    )
    wahlen_validator.validate(
        "getElection", "/v1/elections/010560002002/elections/landtagswahl-2022", d1
    )
    assert all(c["turnout"]["basis"] == "unknown" for c in d1["result"])
    assert all(c["turnout"]["turnout_percent"] is None for c in d1["result"])
    assert all(c["turnout"]["ballot_box_percent"] is None for c in d1["result"])
    assert d1["ballot_box_result"] == []
    assert READER_NOTE_UNSTATED_POSTAL_MODE.to_dict() in d1.get("notes", [])

    # 2) 01056028 / 010560000028 (state 2009: 2 included, 1 unstated)
    inst_2 = tmp_path / "inst_010560000028"
    out_2 = tmp_path / "out_010560000028"
    _write_temp_instance(
        inst_2,
        ars="010560000028",
        name="Gemeinde 01056028",
        sources_toml=_ELECTION_2009,
        unresolved_slugs=("landtagswahl-2009",),
    )
    freeze_instance(inst_2, archives, out_2)
    d2 = json.loads(
        (out_2 / "v1/elections/010560000028/elections/landtagswahl-2009.json").read_text(
            encoding="utf-8"
        )
    )
    wahlen_validator.validate(
        "getElection", "/v1/elections/010560000028/elections/landtagswahl-2009", d2
    )
    assert all(c["turnout"]["basis"] == "unknown" for c in d2["result"])
    assert all(c["turnout"]["turnout_percent"] is None for c in d2["result"])
    assert all(c["turnout"]["ballot_box_percent"] is None for c in d2["result"])
    assert d2["ballot_box_result"] == []
    assert READER_NOTE_UNSTATED_POSTAL_MODE.to_dict() in d2.get("notes", [])

    # 3) 010540108108 (state 2017 and 2022: unstated in both -> never compared, never joined)
    inst_3 = tmp_path / "inst_010540108108"
    out_3 = tmp_path / "out_010540108108"
    _write_temp_instance(
        inst_3,
        ars="010540108108",
        name="Gemeinde 010540108108",
        sources_toml=_ELECTION_2017 + "\n" + _ELECTION_2022,
        unresolved_slugs=("landtagswahl-2017", "landtagswahl-2022"),
    )
    freeze_instance(inst_3, archives, out_3)
    d3_22 = json.loads(
        (out_3 / "v1/elections/010540108108/elections/landtagswahl-2022.json").read_text(
            encoding="utf-8"
        )
    )
    hist_3 = json.loads(
        (out_3 / "v1/elections/010540108108/history/state.json").read_text(encoding="utf-8")
    )
    wahlen_validator.validate(
        "getElection", "/v1/elections/010540108108/elections/landtagswahl-2022", d3_22
    )
    wahlen_validator.validate("getHistory", "/v1/elections/010540108108/history/state", hist_3)
    assert all(c["turnout"]["basis"] == "unknown" for c in d3_22["result"])
    assert d3_22["ballot_box_result"] == []
    assert READER_NOTE_UNSTATED_POSTAL_MODE.to_dict() in d3_22.get("notes", [])
    lead_22 = next(c for c in d3_22["result"] if c["leads"])
    for opt in lead_22["options"]:
        assert opt["comparison"]["with"] is None
        assert opt["comparison"]["points"] is None
        assert opt["comparison"]["reason"] == REASON_UNKNOWN_BASIS.to_dict()

    cdu_pts = next(
        s["points"]
        for s in hist_3["series"]
        if s["party"]["key"] == "cdu" and s["contest"] == "second_vote"
    )
    assert [p["basis"] for p in cdu_pts] == ["unknown", "unknown"]
    assert [p["joined"] for p in cdu_pts] == [False, False]
    assert cdu_pts[1]["break_reason"] == REASON_UNKNOWN_BASIS.to_dict()
