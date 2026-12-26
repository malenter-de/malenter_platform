"""Additional unit tests for ``votes.toml`` partial counts, option counts, kind/scope and mutants."""

from __future__ import annotations

import copy
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen.answers import get_direct_votes, prepare_wahlen_data
from wahlen.cli import main as wahlen_main
from wahlen.model import BilingualText, GapDef
from wahlen.parties import load_party_registry
from wahlen.places import parse_places_config
from wahlen.records import RecordValidationError
from wahlen.votes import parse_votes_config

pytestmark = pytest.mark.unit

REF_TODAY = date(2026, 12, 26)


def _base_votes_raw() -> dict[str, Any]:
    return {
        "vote": [
            {
                "kind": "state_referendum",
                "date": date(1998, 9, 27),
                "title": {"de": "Volksentscheid", "en": "State referendum"},
                "question_note": {"de": "Frage.", "en": "Question."},
                "scope": "state",
                "outcome": "accepted",
                "checked_on": date(2026, 12, 26),
                "source_url": "https://state.example.invalid/referendums",
                "source_title": {"de": "Land", "en": "State"},
                "option": [
                    {"name": {"de": "Ja", "en": "Yes"}, "text": {"de": "Dafür.", "en": "For."}},
                    {
                        "name": {"de": "Nein", "en": "No"},
                        "text": {"de": "Dagegen.", "en": "Against."},
                    },
                ],
                "result": [
                    {
                        "area_name": {"de": "Musterland", "en": "Musterland"},
                        "area_level": "state",
                        "entitled": 1000,
                        "voters": 600,
                        "invalid": 20,
                        "valid": 580,
                        "votes": [380, 200],
                        "source_url": "https://stats.example.invalid/1998",
                        "source_title": {"de": "Statistik", "en": "Statistics"},
                        "source_ref": "S. 1",
                    }
                ],
            },
            {
                "kind": "municipal_referendum",
                "date": date(2014, 1, 19),
                "title": {"de": "Bürgerentscheid", "en": "Municipal referendum"},
                "question_note": {"de": "Frage.", "en": "Question."},
                "scope": "municipality",
                "outcome": "unknown",
                "note": {"de": "Unbekannt.", "en": "Unknown."},
                "checked_on": date(2026, 12, 26),
            },
        ],
        "rule": [
            {
                "level": "state",
                "title": {"de": "Volksentscheid", "en": "State rule"},
                "steps": [{"de": "Schritt A.", "en": "Step A."}],
                "source_url": "https://state.example.invalid/state-rules",
                "source_title": {"de": "Land", "en": "State"},
                "as_of": date(2025, 8, 1),
                "checked_on": date(2026, 12, 26),
            },
            {
                "level": "municipality",
                "title": {"de": "Bürgerentscheid", "en": "Municipal rule"},
                "steps": [{"de": "Schritt B.", "en": "Step B."}],
                "source_url": "https://state.example.invalid/municipal-rules",
                "source_title": {"de": "Land", "en": "State"},
                "as_of": date(2025, 8, 1),
                "checked_on": date(2026, 12, 26),
            },
        ],
    }


def _empty_places() -> Any:
    return parse_places_config(
        {
            "place": [
                {
                    "slug": "ort-a",
                    "name": "Ort A",
                    "units": [
                        {
                            "elections": {"from": date(2020, 1, 1)},
                            "numbers": ["1"],
                            "evidence": {"de": "Beleg", "en": "e"},
                        }
                    ],
                }
            ]
        },
        Path("places.toml"),
    )


def _replace_result(raw: dict[str, Any], counts: dict[str, Any]) -> None:
    res = raw["vote"][0]["result"][0]
    for key in ("entitled", "voters", "invalid", "valid", "votes"):
        res.pop(key, None)
    res.update(counts)


@pytest.mark.parametrize(
    ("mutate", "expected_entry", "expected_fragment"),
    [
        # L2: partial count plausibility when intermediate numbers are missing
        (
            lambda r: _replace_result(r, {"entitled": 100, "valid": 500, "votes": [200, 300]}),
            "vote[0] (state_referendum, 1998-09-27).result[0] (state: Musterland)",
            "exceed entitled voters (100)",
        ),
        (
            lambda r: _replace_result(r, {"entitled": 100, "invalid": 101}),
            "vote[0] (state_referendum, 1998-09-27).result[0] (state: Musterland)",
            "invalid votes (101) exceed entitled voters (100)",
        ),
        (
            lambda r: _replace_result(r, {"entitled": 100, "valid": 70, "invalid": 31}),
            "vote[0] (state_referendum, 1998-09-27).result[0] (state: Musterland)",
            "valid (70) + invalid (31) exceed entitled voters (100)",
        ),
        (
            lambda r: _replace_result(r, {"voters": 100, "votes": [60, 50]}),
            "vote[0] (state_referendum, 1998-09-27).result[0] (state: Musterland)",
            "option votes (110) exceed voters (100)",
        ),
        (
            lambda r: _replace_result(r, {"entitled": 100, "votes": [60, 50]}),
            "vote[0] (state_referendum, 1998-09-27).result[0] (state: Musterland)",
            "option votes (110) exceed entitled voters (100)",
        ),
        (
            lambda r: _replace_result(r, {"voters": 100, "invalid": 30, "votes": [40, 40]}),
            "vote[0] (state_referendum, 1998-09-27).result[0] (state: Musterland)",
            "option votes (80) + invalid (30) do not equal voters (100)",
        ),
        (
            lambda r: _replace_result(r, {"entitled": 100, "invalid": 30, "votes": [40, 40]}),
            "vote[0] (state_referendum, 1998-09-27).result[0] (state: Musterland)",
            "option votes (80) + invalid (30) exceed entitled voters (100)",
        ),
        # L3: surviving mutants (no-source result, duplicate area, valid > voters, invalid > voters)
        (
            lambda r: r["vote"][1].update(
                {
                    "option": copy.deepcopy(r["vote"][0]["option"]),
                    "result": copy.deepcopy(r["vote"][0]["result"]),
                }
            ),
            "vote[1] (municipal_referendum, 2014-01-19)",
            "has no official source and must not declare result entries",
        ),
        (
            lambda r: r["vote"][0]["result"].append(
                {
                    **copy.deepcopy(r["vote"][0]["result"][0]),
                    "area_name": {"de": "  musterland ", "en": "Musterland"},
                }
            ),
            "vote[0] (state_referendum, 1998-09-27).result[1] (state: musterland)",
            "duplicates area",
        ),
        (
            lambda r: _replace_result(r, {"voters": 100, "valid": 101}),
            "vote[0] (state_referendum, 1998-09-27).result[0] (state: Musterland)",
            "valid votes (101) exceed voters (100)",
        ),
        (
            lambda r: _replace_result(r, {"voters": 100, "invalid": 101}),
            "vote[0] (state_referendum, 1998-09-27).result[0] (state: Musterland)",
            "invalid votes (101) exceed voters (100)",
        ),
        # L4: vote with results must have at least two options
        (
            lambda r: (
                r["vote"][0]["option"].clear(),
                r["vote"][0]["result"][0].pop("votes"),
            ),
            "vote[0] (state_referendum, 1998-09-27)",
            "requires at least 2 options",
        ),
        (
            lambda r: (
                r["vote"][0]["option"].pop(),
                r["vote"][0]["result"][0].update({"votes": [580]}),
            ),
            "vote[0] (state_referendum, 1998-09-27)",
            "requires at least 2 options",
        ),
        # L6: kind and scope must agree
        (
            lambda r: r["vote"][0].update({"scope": "municipality"}),
            "vote[0] (state_referendum, 1998-09-27)",
            "kind 'state_referendum' requires scope 'state', got 'municipality'",
        ),
        (
            lambda r: r["vote"][1].update({"scope": "state"}),
            "vote[1] (municipal_referendum, 2014-01-19)",
            "kind 'municipal_referendum' requires scope 'municipality', got 'state'",
        ),
    ],
)
def test_votes_strict_plausibility_options_and_scope_checks(
    mutate: Any,
    expected_entry: str,
    expected_fragment: str,
) -> None:
    raw = copy.deepcopy(_base_votes_raw())
    mutate(raw)
    path = Path("instances/test/elections/votes.toml")
    with pytest.raises(RecordValidationError) as exc_info:
        parse_votes_config(raw, path, today=REF_TODAY)
    msg = str(exc_info.value)
    assert str(path) in msg
    assert expected_entry in msg
    assert expected_fragment in msg
    assert "\n" not in msg


def test_votes_edge_cases_equal_voters_entitled_same_day_kinds_and_rule_order(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    raw = copy.deepcopy(_base_votes_raw())
    # Boundary: voters == entitled -> 100.0% turnout is accepted
    _replace_result(
        raw, {"entitled": 500, "voters": 500, "invalid": 0, "valid": 500, "votes": [300, 200]}
    )
    # Two different kinds on the exact same date are accepted
    raw["vote"].append(
        {
            "kind": "municipal_referendum",
            "date": date(1998, 9, 27),
            "title": {"de": "Bürgerentscheid am selben Tag", "en": "Same-day municipal referendum"},
            "question_note": {"de": "Lokale Frage.", "en": "Local question."},
            "scope": "municipality",
            "outcome": "rejected",
            "checked_on": date(2026, 12, 26),
            "source_url": "https://town.example.invalid/1998",
            "source_title": {"de": "Gemeinde", "en": "Municipality"},
        }
    )
    cfg = parse_votes_config(raw, Path("votes.toml"), today=REF_TODAY)
    gap = GapDef(
        kind="municipal_referendum",
        from_date=date(2014, 1, 19),
        to_date=date(2014, 1, 19),
        missing="everything",
        note=BilingualText(de="Fehlt.", en="Missing."),
    )
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(),
        places_config=_empty_places(),
        party_registry=load_party_registry(),
        gaps=(gap,),
    )
    payload = get_direct_votes(data, helpers.invented_ars, cfg)
    wahlen_validator.validate(
        "getDirectVotes", f"/v1/elections/{helpers.invented_ars}/direct-votes", payload
    )

    same_day = [v for v in payload["votes"] if v["date"] == "1998-09-27"]
    assert {v["kind"] for v in same_day} == {"municipal_referendum", "state_referendum"}
    state_vote = next(v for v in same_day if v["kind"] == "state_referendum")
    assert state_vote["results"][0]["turnout_percent"] == 100.0

    # L5: rules preserve file order (state before municipality, NOT alphabetical)
    assert [r["level"] for r in payload["rules"]] == ["state", "municipality"]


def test_records_cli_lists_future_votes_date_instead_of_crashing(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """L3 (records.py:547): ``wahlen records`` reports a future date on stdout rather than aborting."""
    inst = tmp_path / "demo"
    (inst / "elections").mkdir(parents=True)
    (inst / "elections" / "votes.toml").write_text(
        """
[[rule]]
level = "state"
title = { de = "Volksentscheid", en = "State rule" }
steps = [{ de = "Schritt.", en = "Step." }]
source_url = "https://state.example.invalid/rules"
source_title = { de = "Land", en = "State" }
as_of = 2025-08-01
checked_on = 2099-01-01
""",
        encoding="utf-8",
    )
    capsys.readouterr()
    rc = wahlen_main(["records", "--instance", str(inst), "--today", "2026-12-26"])
    captured = capsys.readouterr()
    assert rc == 1
    assert captured.err == ""
    assert "2099-01-01 is in the future" in captured.out
    assert "https://state.example.invalid/rules" in captured.out
