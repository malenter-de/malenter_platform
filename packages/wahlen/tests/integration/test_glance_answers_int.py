"""Integration tests verifying frozen glance-view answers end to end.

Uses the invented Lower Saxony municipality (Musterhausen) with real archived
ZIP files, verifying OpenAPI contract validation, basis per finding, previous
share beside comparison, ranked places per party, shared-basis comparability,
``latest_presence``, ``code_texts``, ``break_code``, ``change_reason``, and
``turnout_of_100``.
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
    empty_catalogue: Path,
    build_invented_municipality: Callable[[Path], tuple[Path, Path]],
    helpers: Any,
    sandbox_worker_if_no_bwrap: None,
) -> None:
    """Freeze Musterhausen end to end and verify every glance-view field against the contract."""
    inst, archive = build_invented_municipality(tmp_path / "src")
    out_dir = tmp_path / "frozen"
    written = freeze_instance(inst, archive, out_dir, catalogue_dir=empty_catalogue)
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
            assert opt["comparison"]["previous_share_percent"] is None

    # Units are never compared -> previous_share_percent is null with a reason on every unit option.
    for unit in d21["units"]:
        for c in unit["contests"]:
            assert c["turnout"]["turnout_of_100"] is None
            for opt in c["options"]:
                assert opt["comparison"]["previous_share_percent"] is None
                assert opt["comparison"]["reason"] is not None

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

    # 2. History (federal) & PlaceDetail (nord-sued): basis per finding, latest_presence, code_texts.
    hist_fed = json.loads((api_root / "history" / "federal.json").read_text("utf-8"))
    f_2nd = next(f for f in hist_fed["findings"] if f["contest"] == "second_vote")
    assert f_2nd["basis"] == "all"
    assert f_2nd["first"]["basis"] == "all"
    assert f_2nd["last"]["basis"] == "all"
    assert all(leader["basis"] == "all" for leader in f_2nd["led"])
    assert all(s["latest_presence"] == "stood" for s in hist_fed["series"])
    assert set(hist_fed["code_texts"]["latest_presence"]) == {"stood", "ended_or_absent", "unknown"}

    # Place nord-sued has a place_break at 2021 in both party series and turnout series.
    pl_ns = json.loads((api_root / "places" / "nord-sued.json").read_text("utf-8"))
    fed_kind = next(k for k in pl_ns["kinds"] if k["kind"] == "federal")
    assert fed_kind["findings"][0]["basis"] == "ballot_box"
    cdu_s = next(
        s
        for s in fed_kind["series"]
        if s["party"]["key"] == "cdu" and s["contest"] == "second_vote"
    )
    assert cdu_s["latest_presence"] == "stood"
    assert "break_code" not in cdu_s["points"][0]
    assert cdu_s["points"][1]["break_code"] == "place_break"
    assert cdu_s["points"][1]["break_reason"] is not None
    assert fed_kind["turnout"]["points"][1]["break_code"] == "place_break"

    # European history has only one election (2024): uniform basis, latest_presence=stood, no break_code.
    hist_eu = json.loads((api_root / "history" / "european.json").read_text("utf-8"))
    assert hist_eu["findings"][0]["basis"] == "all"
    assert hist_eu["findings"][0]["elections_count"] == 1
    assert all(s["latest_presence"] == "stood" for s in hist_eu["series"])
    assert all("break_code" not in pt for s in hist_eu["series"] for pt in s["points"])

    # 3. Frozen-instance invariant: latest_presence matches each area's actual latest-election votes.
    elections_by_slug = {
        (el := json.loads(p.read_text("utf-8")))["election"]["slug"]: el
        for p in sorted((api_root / "elections").glob("*.json"))
    }
    _assert_frozen_latest_presence_invariant(api_root, elections_by_slug)


def _has_positive_votes(opt: dict[str, Any]) -> bool:
    votes = opt.get("votes")
    if isinstance(votes, int):
        return votes > 0
    share = opt.get("share_percent")
    return isinstance(share, (int, float)) and share > 0


def _assert_frozen_latest_presence_invariant(
    api_root: Path, elections_by_slug: dict[str, dict[str, Any]]
) -> None:
    """Assert latest_presence on every frozen PartySeries matches that area's latest-election result."""
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for el in elections_by_slug.values():
        by_kind.setdefault(el["election"]["kind"], []).append(el)
    for els in by_kind.values():
        els.sort(key=lambda e: (e["election"]["date"], e["election"]["slug"]))

    def _latest_for(kind: str, contest: str) -> dict[str, Any] | None:
        latest = None
        for el in by_kind.get(kind, ()):
            if any(c["kind"] == contest and c["options"] for c in el["result"]):
                latest = el
        return latest

    def _muni_state(latest: dict[str, Any] | None, contest: str, pk: str) -> str:
        if latest is None:
            return "unknown"
        cs = [c for c in latest["result"] if c["kind"] == contest]
        if not cs:
            return "unknown"
        return (
            "stood"
            if any(
                o.get("party_key") == pk and _has_positive_votes(o)
                for c in cs
                for o in c["options"]
            )
            else "ended_or_absent"
        )

    def _place_state(latest: dict[str, Any] | None, place_slug: str, contest: str, pk: str) -> str:
        if latest is None:
            return "unknown"
        pl = next((p for p in latest["places"] if p["slug"] == place_slug), None)
        if pl is None:
            return "unknown"
        cs = [c for c in pl["contests"] if c["kind"] == contest]
        if not cs:
            return "unknown"
        return (
            "stood"
            if any(
                o.get("party_key") == pk and _has_positive_votes(o)
                for c in cs
                for o in c["options"]
            )
            else "ended_or_absent"
        )

    def _ref_state(latest: dict[str, Any] | None, area_key: str, contest: str, pk: str) -> str:
        if latest is None:
            return "unknown"
        ref = next((r for r in latest["references"] if r["area"]["key"] == area_key), None)
        if ref is None:
            return "unknown"
        cs = [c for c in (*ref["result"], *ref["ballot_box_result"]) if c["kind"] == contest]
        if not cs:
            return "unknown"
        return (
            "stood"
            if any(
                o.get("party_key") == pk and _has_positive_votes(o)
                for c in cs
                for o in c["options"]
            )
            else "ended_or_absent"
        )

    for p in sorted((api_root / "history").glob("*.json")):
        hist = json.loads(p.read_text("utf-8"))
        kind = hist["kind"]
        for s in hist["series"]:
            latest = _latest_for(kind, s["contest"])
            assert s["latest_presence"] == _muni_state(latest, s["contest"], s["party"]["key"])
        for rs in hist["reference_series"]:
            ak = rs["area"]["key"]
            for s in rs["series"]:
                latest = _latest_for(kind, s["contest"])
                assert s["latest_presence"] == _ref_state(
                    latest, ak, s["contest"], s["party"]["key"]
                )
                for prev_pt, curr_pt in zip(s["points"], s["points"][1:], strict=False):
                    if curr_pt.get("break_code") == "different_basis":
                        assert prev_pt["basis"] != curr_pt["basis"] or "unknown" in (
                            prev_pt["basis"],
                            curr_pt["basis"],
                        )

    for p in sorted((api_root / "places").glob("*.json")):
        pl = json.loads(p.read_text("utf-8"))
        slug = pl["slug"]
        for k in pl["kinds"]:
            kind = k["kind"]
            for s in k["series"]:
                latest = _latest_for(kind, s["contest"])
                assert s["latest_presence"] == _place_state(
                    latest, slug, s["contest"], s["party"]["key"]
                )
            for s in k["municipality_series"]:
                latest = _latest_for(kind, s["contest"])
                assert s["latest_presence"] == _muni_state(latest, s["contest"], s["party"]["key"])
            for rs in k["reference_series"]:
                ak = rs["area"]["key"]
                for s in rs["series"]:
                    latest = _latest_for(kind, s["contest"])
                    assert s["latest_presence"] == _ref_state(
                        latest, ak, s["contest"], s["party"]["key"]
                    )
                    for prev_pt, curr_pt in zip(s["points"], s["points"][1:], strict=False):
                        if curr_pt.get("break_code") == "different_basis":
                            assert prev_pt["basis"] != curr_pt["basis"] or "unknown" in (
                                prev_pt["basis"],
                                curr_pt["basis"],
                            )
