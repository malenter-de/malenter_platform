"""End-to-end integration test for an invented municipality of another state.

Exercises the full ``election_files`` -> ``wahlen`` -> frozen JSON pipeline on
Musterhausen (Lower Saxony, ARS ``031590016016``) with:
- two postal districts in one election;
- a merged polling district with a comparability break;
- a renamed national party (``PDS`` -> ``DIE LINKE`` -> ``Die Linke``) and a
  renamed local voter group (``UWG Alt`` -> ``UWG Neu``);
- an election that cannot be resolved into places (``[[unresolved]]``);
- a second election kind (European Parliament);
- byte-identical determinism across runs and SHA-256 tamper refusal.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen.cli import main as wahlen_main

pytestmark = [pytest.mark.integration, pytest.mark.timeout(60)]


def test_invented_municipality_end_to_end_freeze_determinism_and_sha_refusal(
    tmp_path: Path,
    empty_catalogue: Path,
    wahlen_validator: ContractValidator,
    capsys: pytest.CaptureFixture[str],
    helpers: Any,
    build_invented_municipality: Callable[[Path], tuple[Path, Path]],
    sandbox_worker_if_no_bwrap: None,
) -> None:
    _ = sandbox_worker_if_no_bwrap
    INVENTED_ARS = helpers.invented_ars
    inst, archive = build_invented_municipality(tmp_path)
    out1 = tmp_path / "out1"
    out2 = tmp_path / "out2"

    assert (
        wahlen_main(
            [
                "freeze",
                "--instance",
                str(inst),
                "--catalogue",
                str(empty_catalogue),
                "--archive",
                str(archive),
                "--out",
                str(out1),
            ]
        )
        == 0
    )
    assert (
        wahlen_main(
            [
                "freeze",
                "--instance",
                str(inst),
                "--catalogue",
                str(empty_catalogue),
                "--archive",
                str(archive),
                "--out",
                str(out2),
            ]
        )
        == 0
    )

    # Determinism: exact same paths and exact same bytes
    files1 = sorted(p.relative_to(out1) for p in out1.rglob("*.json"))
    files2 = sorted(p.relative_to(out2) for p in out2.rglob("*.json"))
    assert files1 == files2
    for rel in files1:
        assert (out1 / rel).read_bytes() == (out2 / rel).read_bytes()

    base = out1 / "v1" / "elections" / INVENTED_ARS

    # Validate every file against spec/api/wahlen.openapi.yaml
    expected_ops = [
        ("listElectionAreas", "/v1/elections", out1 / "v1" / "elections.json"),
        (
            "getElections",
            f"/v1/elections/{INVENTED_ARS}",
            out1 / "v1" / "elections" / f"{INVENTED_ARS}.json",
        ),
        ("getTurnoutHistory", f"/v1/elections/{INVENTED_ARS}/turnout", base / "turnout.json"),
        ("listPlaces", f"/v1/elections/{INVENTED_ARS}/places", base / "places.json"),
        (
            "getHistory",
            f"/v1/elections/{INVENTED_ARS}/history/federal",
            base / "history" / "federal.json",
        ),
        (
            "getHistory",
            f"/v1/elections/{INVENTED_ARS}/history/european",
            base / "history" / "european.json",
        ),
        (
            "getElection",
            f"/v1/elections/{INVENTED_ARS}/elections/bundestagswahl-2013",
            base / "elections" / "bundestagswahl-2013.json",
        ),
        (
            "getElection",
            f"/v1/elections/{INVENTED_ARS}/elections/bundestagswahl-2017",
            base / "elections" / "bundestagswahl-2017.json",
        ),
        (
            "getElection",
            f"/v1/elections/{INVENTED_ARS}/elections/bundestagswahl-2021",
            base / "elections" / "bundestagswahl-2021.json",
        ),
        (
            "getElection",
            f"/v1/elections/{INVENTED_ARS}/elections/europawahl-2024",
            base / "elections" / "europawahl-2024.json",
        ),
        (
            "getPlace",
            f"/v1/elections/{INVENTED_ARS}/places/nord-sued",
            base / "places" / "nord-sued.json",
        ),
        (
            "getPlace",
            f"/v1/elections/{INVENTED_ARS}/places/westfeld",
            base / "places" / "westfeld.json",
        ),
    ]
    assert len(files1) == len(expected_ops)
    for op_id, address, file_path in expected_ops:
        wahlen_validator.validate(op_id, address, json.loads(file_path.read_text(encoding="utf-8")))

    # 1. Two postal districts in 2021
    d2021 = json.loads(
        (base / "elections" / "bundestagswahl-2021.json").read_text(encoding="utf-8")
    )
    postal_units = [u for u in d2021["units"] if u["basis"] == "postal"]
    assert [u["number"] for u in postal_units] == ["901", "902"]
    lead_all = next(c for c in d2021["result"] if c["leads"])
    lead_bb = next(c for c in d2021["ballot_box_result"] if c["leads"])
    assert lead_all["turnout"]["voters"] == 520  # 230 + 170 + 70 + 50
    assert lead_all["turnout"]["turnout_percent"] == 81.3  # 520 / 640
    assert lead_all["turnout"]["with_card_percent"] == 18.8  # 120 / 640
    assert lead_bb["turnout"]["voters"] == 400  # 230 + 170 (ballot boxes only)
    assert lead_bb["turnout"]["ballot_box_percent"] == 62.5  # 400 / 640
    assert lead_bb["turnout"]["with_card_percent"] == 18.8  # 120 / 640

    # 2. Renamed national ('DIE LINKE' -> 'Die Linke') and local ('UWG Alt' -> 'UWG Neu') parties
    linke_21 = next(o for o in lead_all["options"] if o["party_key"] == "die-linke")
    uwg_21 = next(o for o in lead_all["options"] if o["party_key"] == "uwg-musterhausen")
    assert linke_21["printed_name"] == "Die Linke"
    assert linke_21["share_percent"] == 18.7  # 97 / 518
    assert linke_21["folded"] is False
    assert linke_21["comparison"]["with"] == "bundestagswahl-2017"
    assert linke_21["comparison"]["votes"] == (40 + 35 + 12 + 10) - (20 + 20 + 30 + 15)
    assert linke_21["comparison"]["points"] == 1.7  # 97/518 - 85/498
    assert uwg_21["printed_name"] == "UWG Neu"
    assert uwg_21["comparison"]["with"] == "bundestagswahl-2017"

    hist_fed = json.loads((base / "history" / "federal.json").read_text(encoding="utf-8"))
    linke_series = next(
        s
        for s in hist_fed["series"]
        if s["party"]["key"] == "die-linke" and s["contest"] == "second_vote"
    )
    assert [p["election"] for p in linke_series["points"]] == [
        "bundestagswahl-2013",
        "bundestagswahl-2017",
        "bundestagswahl-2021",
    ]
    assert [p["joined"] for p in linke_series["points"]] == [False, True, True]
    assert [p["printed_name"] for p in linke_series["points"]] == ["PDS", None, None]

    # 3. Merged district break on nord-sued vs comparable westfeld
    ns_21 = next(p for p in d2021["places"] if p["slug"] == "nord-sued")
    wf_21 = next(p for p in d2021["places"] if p["slug"] == "westfeld")
    assert ns_21["contests"][0]["options"][0]["comparison"]["with"] is None
    assert "merged" in ns_21["contests"][0]["options"][0]["comparison"]["reason"]["en"].lower()
    assert wf_21["contests"][0]["options"][0]["comparison"]["with"] == "bundestagswahl-2017"

    ns_detail = json.loads((base / "places" / "nord-sued.json").read_text(encoding="utf-8"))
    ns_fed = next(k for k in ns_detail["kinds"] if k["kind"] == "federal")
    assert ns_fed["turnout"]["points"][1]["joined"] is False
    assert all(
        p["basis"] == "ballot_box" for s in ns_fed["municipality_series"] for p in s["points"]
    )

    # 4. Unresolved election 2013
    d2013 = json.loads(
        (base / "elections" / "bundestagswahl-2013.json").read_text(encoding="utf-8")
    )
    assert d2013["places"] == []
    places_list = json.loads((base / "places.json").read_text(encoding="utf-8"))
    assert [u["election"] for u in places_list["unresolved"]] == ["bundestagswahl-2013"]

    # 5. Tampered SHA-256 refuses the run
    (archive / "btw21.zip").write_bytes((archive / "btw21.zip").read_bytes() + b"\x00")
    capsys.readouterr()
    rc = wahlen_main(
        [
            "freeze",
            "--instance",
            str(inst),
            "--catalogue",
            str(empty_catalogue),
            "--archive",
            str(archive),
            "--out",
            str(tmp_path / "out3"),
        ]
    )
    assert rc == 1
    assert "SHA-256 mismatch" in capsys.readouterr().err
