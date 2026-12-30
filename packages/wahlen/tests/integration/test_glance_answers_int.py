"""Integration tests verifying frozen glance-view answers end to end.

Uses the invented Lower Saxony municipality (Musterhausen) with real archived
ZIP files, verifying OpenAPI contract validation, basis per finding, previous
share beside comparison, ranked places per party, shared-basis comparability,
``stood_in_latest``, ``break_code``, ``change_reason``, and ``turnout_of_100``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from wahlen.freeze import freeze_instance

pytestmark = pytest.mark.integration


def test_invented_municipality_frozen_glance_answers(
    tmp_path: Path,
    build_invented_municipality: Callable[[Path], tuple[Path, Path]],
    helpers: Any,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Freeze Musterhausen end to end and verify every glance-view field against the contract."""
    inst, archive = build_invented_municipality(tmp_path / "src")
    out_dir = tmp_path / "frozen"
    written = freeze_instance(inst, archive, out_dir)
    assert written

    ars = helpers.invented_ars
    api_root = out_dir / "v1" / "elections" / ars

    # 1. ElectionDetail 2021: compared with 2017, municipality & places carry previous_share_percent,
    #    turnout_of_100, basis, change_reason, shared_basis, comparable, and ranked places.
    d21 = json.loads((api_root / "elections" / "bundestagswahl-2021.json").read_text("utf-8"))
    res_2nd = next(c for c in d21["result"] if c["kind"] == "second_vote")
    assert res_2nd["turnout"]["basis"] == "all"
    assert res_2nd["turnout"]["turnout_of_100"] == res_2nd["findings"]["turnout_of_100"]
    assert isinstance(res_2nd["turnout"]["turnout_of_100"], int)
    assert res_2nd["findings"]["basis"] == "all"
    assert res_2nd["findings"]["change_state"] != "not_compared"
    assert res_2nd["findings"]["change_reason"] is None
    for opt in res_2nd["options"]:
        if opt["comparison"]["points"] is not None:
            assert isinstance(opt["comparison"]["previous_share_percent"], float)
        else:
            assert "previous_share_percent" not in opt["comparison"]

    # Units are never compared -> no previous_share_percent on any unit option.
    for unit in d21["units"]:
        for c in unit["contests"]:
            assert c["turnout"]["turnout_of_100"] is None
            for opt in c["options"]:
                assert "previous_share_percent" not in opt["comparison"]

    # Place nord-sued has a boundary break from 2017 -> 2021 (not_compared with bilingual change_reason).
    nord_sued = next(p for p in d21["places"] if p["slug"] == "nord-sued")
    ns_2nd = next(c for c in nord_sued["contests"] if c["kind"] == "second_vote")
    assert ns_2nd["findings"]["basis"] == "ballot_box"
    assert ns_2nd["findings"]["change_state"] == "not_compared"
    assert ns_2nd["findings"]["change_reason"] is not None
    assert "2021" in ns_2nd["findings"]["change_reason"]["en"]

    # Place westfeld is comparable from 2017 -> 2021 (few votes < 1,000 -> one_vote_matters=True).
    westfeld = next(p for p in d21["places"] if p["slug"] == "westfeld")
    wf_2nd = next(c for c in westfeld["contests"] if c["kind"] == "second_vote")
    assert wf_2nd["findings"]["one_vote_matters"] is True
    assert wf_2nd["findings"]["basis"] == "ballot_box"
    assert wf_2nd["findings"]["change_state"] != "not_compared"
    assert wf_2nd["findings"]["change_reason"] is None
    assert all(
        isinstance(o["comparison"]["previous_share_percent"], float)
        for o in wf_2nd["options"]
        if o["comparison"]["points"] is not None
    )

    # Places findings on shared ballot_box basis, ranked descending.
    pf_2nd = next(pf for pf in d21["places_findings"] if pf["contest"] == "second_vote")
    assert pf_2nd["shared_basis"] == "ballot_box"
    assert pf_2nd["comparable"] is True
    assert pf_2nd["comparison_reason"] is None
    assert [p["slug"] for p in pf_2nd["places"]] == ["nord-sued", "westfeld"]
    assert all(p["comparable"] for p in pf_2nd["places"])
    for party in pf_2nd["parties"]:
        shares = [p["share_percent"] for p in party["places"]]
        assert shares == sorted(shares, reverse=True)
        assert party["missing_places"] == []

    # 2. History (federal) & PlaceDetail (nord-sued): basis per finding, stood_in_latest, break_code.
    hist_fed = json.loads((api_root / "history" / "federal.json").read_text("utf-8"))
    f_2nd = next(f for f in hist_fed["findings"] if f["contest"] == "second_vote")
    assert f_2nd["basis"] == "all"
    assert f_2nd["first"]["basis"] == "all"
    assert f_2nd["last"]["basis"] == "all"
    assert all(leader["basis"] == "all" for leader in f_2nd["led"])
    assert all(s["stood_in_latest"] is True for s in hist_fed["series"])

    # Place nord-sued has a place_break at 2021 in both party series and turnout series.
    pl_ns = json.loads((api_root / "places" / "nord-sued.json").read_text("utf-8"))
    fed_kind = next(k for k in pl_ns["kinds"] if k["kind"] == "federal")
    assert fed_kind["findings"][0]["basis"] == "ballot_box"
    cdu_s = next(
        s
        for s in fed_kind["series"]
        if s["party"]["key"] == "cdu" and s["contest"] == "second_vote"
    )
    assert cdu_s["stood_in_latest"] is True
    assert "break_code" not in cdu_s["points"][0]
    assert cdu_s["points"][1]["break_code"] == "place_break"
    assert cdu_s["points"][1]["break_reason"] is not None
    assert fed_kind["turnout"]["points"][1]["break_code"] == "place_break"

    # European history has only one election (2024): uniform basis, stood_in_latest=True, no break_code.
    hist_eu = json.loads((api_root / "history" / "european.json").read_text("utf-8"))
    assert hist_eu["findings"][0]["basis"] == "all"
    assert hist_eu["findings"][0]["elections_count"] == 1
    assert all(s["stood_in_latest"] is True for s in hist_eu["series"])
    assert all("break_code" not in pt for s in hist_eu["series"] for pt in s["points"])
