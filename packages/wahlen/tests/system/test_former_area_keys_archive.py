"""Real-archive system test for a municipality whose regional key changed in November 2016.

Skipped cleanly when ``ELECTION_FILES_FEDERAL_ARCHIVE`` is unset. Uses a
temporary test fixture (not a checked-in instance) covering the real federal
archives before and after the November 2016 key change (former 12-digit key
``031520012012`` through ``2016-10-31``, current ``031590016016`` from
``2016-11-01``).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from malenter.freeze import ContractValidator
from malenter.load import sha256_file
from wahlen.freeze import freeze_instance, load_election_inputs_from_archive
from wahlen.instance import load_elections_instance
from wahlen.model import AreaKeyNotFoundError

pytestmark = pytest.mark.system

# Real municipality whose district key changed on 1 November 2016 (kept strictly
# in this archive system-test fixture, never in package code or instances/).
_FORMER_ARS = "031520012012"
_CURRENT_ARS = "031590016016"
_AREA_NAME = "Göttingen, Stadt"


def _write_archive_fixture(
    root: Path,
    federal_archive: Path,
    *,
    include_former_keys: bool,
) -> tuple[Path, str, str]:
    btw13_rel = "bundestag-2013/btw13_wbz.zip"
    btw17_rel = "bundestag-2017/btw17_wbz.zip"
    btw13_path = federal_archive / btw13_rel
    btw17_path = federal_archive / btw17_rel
    if not btw13_path.is_file() or not btw17_path.is_file():
        pytest.skip(f"Expected federal archives missing: {btw13_path}, {btw17_path}")

    sha13 = sha256_file(btw13_path)
    sha17 = sha256_file(btw17_path)

    inst = root / ("fixture_with_former" if include_former_keys else "fixture_without_former")
    (inst / "elections").mkdir(parents=True)

    former_block = (
        f"""
[[area.former_keys]]
ars = "{_FORMER_ARS}"
valid_to = 2016-10-31
evidence = "Fusion der Landkreise Göttingen und Osterode am Harz zum 1. November 2016."
evidence_en = "Merger of districts Göttingen and Osterode am Harz effective 1 November 2016."
"""
        if include_former_keys
        else ""
    )

    (inst / "instance.toml").write_text(
        f"""
state = "NI"

[area]
ars = "{_CURRENT_ARS}"
name = "{_AREA_NAME}"
level = "municipality"
{former_block}
[datasets.wahlen]
title = "Wahlen"
description = "Wahlergebnisse."
licence = "CC-BY-4.0"
cadence = "yearly"
""".strip()
        + "\n",
        encoding="utf-8",
    )

    (inst / "elections" / "places.toml").write_text(
        """
[[unresolved]]
election = "bundestagswahl-2013"
reason = { de = "Kein Ortsteil-Verzeichnis in diesem Test.", en = "No place mapping in this test." }

[[unresolved]]
election = "bundestagswahl-2017"
reason = { de = "Kein Ortsteil-Verzeichnis in diesem Test.", en = "No place mapping in this test." }
""".strip()
        + "\n",
        encoding="utf-8",
    )

    (inst / "elections" / "sources.toml").write_text(
        f"""
[[election]]
slug = "bundestagswahl-2013"
kind = "federal"
date = 2013-09-22
round = 1
title = {{ de = "Bundestagswahl 2013", en = "Federal election 2013" }}

[[election.source]]
id = "bwl-btw-2013"
format = "federal_zip"
file = "{btw13_rel}"
publisher = "Die Bundeswahlleiterin"
title = "Bundestagswahl 2013"
official_url = "https://www.bundeswahlleiterin.de/bundestagswahlen/2013/ergebnisse.html"
sha256 = "{sha13}"
retrieved_on = 2025-12-25
licence = "DL-DE-BY-2.0"
channel = "official"
role = "primary"

[[election]]
slug = "bundestagswahl-2017"
kind = "federal"
date = 2017-09-24
round = 1
title = {{ de = "Bundestagswahl 2017", en = "Federal election 2017" }}

[[election.source]]
id = "bwl-btw-2017"
format = "federal_zip"
file = "{btw17_rel}"
publisher = "Die Bundeswahlleiterin"
title = "Bundestagswahl 2017"
official_url = "https://www.bundeswahlleiterin.de/bundestagswahlen/2017/ergebnisse.html"
sha256 = "{sha17}"
retrieved_on = 2025-12-25
licence = "DL-DE-BY-2.0"
channel = "official"
role = "primary"
""".strip()
        + "\n",
        encoding="utf-8",
    )
    return inst, btw13_rel, btw17_rel


@pytest.mark.timeout(120)
def test_real_federal_archive_municipality_across_november_2016_key_change(
    federal_archive: Path,
    tmp_path: Path,
    empty_catalogue: Path,
    wahlen_validator: ContractValidator,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Read and freeze 2013 (former key) and 2017 (current key) from real federal archives."""
    _ = sandbox_worker_if_no_bwrap
    inst, _, _ = _write_archive_fixture(tmp_path, federal_archive, include_former_keys=True)

    cfg = load_elections_instance(inst, catalogue_dir=empty_catalogue)
    inputs = load_election_inputs_from_archive(cfg, federal_archive)
    by_slug = {inp.slug: inp for inp in inputs}
    assert {u.area_key for u in by_slug["bundestagswahl-2013"].units} == {_FORMER_ARS}
    assert {u.area_key for u in by_slug["bundestagswahl-2017"].units} == {_CURRENT_ARS}

    out_dir = tmp_path / "frozen"
    written = freeze_instance(inst, federal_archive, out_dir, catalogue_dir=empty_catalogue)
    assert written

    base = out_dir / "v1" / "elections" / _CURRENT_ARS
    overview = json.loads(
        (out_dir / "v1" / "elections" / f"{_CURRENT_ARS}.json").read_text("utf-8")
    )
    wahlen_validator.validate("getElections", f"/v1/elections/{_CURRENT_ARS}", overview)
    assert [e["slug"] for e in overview["elections"]] == [
        "bundestagswahl-2017",
        "bundestagswahl-2013",
    ]

    btw13 = json.loads((base / "elections" / "bundestagswahl-2013.json").read_text("utf-8"))
    btw17 = json.loads((base / "elections" / "bundestagswahl-2017.json").read_text("utf-8"))
    wahlen_validator.validate(
        "getElection", f"/v1/elections/{_CURRENT_ARS}/elections/bundestagswahl-2013", btw13
    )
    wahlen_validator.validate(
        "getElection", f"/v1/elections/{_CURRENT_ARS}/elections/bundestagswahl-2017", btw17
    )
    assert btw17["previous"] == "bundestagswahl-2013"
    assert [r["area"]["key"] for r in btw13["references"]] == ["000000000000"]
    assert [r["area"]["key"] for r in btw17["references"]] == ["000000000000"]
    cdu_17 = next(o for o in btw17["result"][0]["options"] if o["party_key"] == "cdu")
    assert cdu_17["comparison"]["with"] == "bundestagswahl-2013"
    assert cdu_17["comparison"]["points"] is not None
    assert any(
        a["area_key"] == "000000000000" and a["points"] is not None for a in cdu_17["against"]
    )

    hist = json.loads((base / "history" / "federal.json").read_text("utf-8"))
    wahlen_validator.validate("getHistory", f"/v1/elections/{_CURRENT_ARS}/history/federal", hist)
    assert [rs["area"]["key"] for rs in hist["reference_series"]] == ["000000000000"]

    # Without [[area.former_keys]], freezing fails with a named AreaKeyNotFoundError.
    inst_missing, _, _ = _write_archive_fixture(
        tmp_path, federal_archive, include_former_keys=False
    )
    with pytest.raises(AreaKeyNotFoundError) as exc_info:
        freeze_instance(
            inst_missing,
            federal_archive,
            tmp_path / "frozen_missing",
            catalogue_dir=empty_catalogue,
        )
    msg = str(exc_info.value)
    assert _CURRENT_ARS in msg
    assert "btw13_wbz.zip" in msg
    assert "bundestagswahl-2013" in msg
    assert "2013-09-22" in msg
    assert "[[area.former_keys]]" in msg
