"""Unit tests for ``votes.toml`` parsing, strict checks, answer building and freshness."""

from __future__ import annotations

import copy
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import ContractValidator, ProblemError
from wahlen.answers import get_direct_votes, prepare_wahlen_data
from wahlen.freeze import build_frozen_answers, freeze_prepared_data
from wahlen.model import BilingualText, GapDef
from wahlen.parties import load_party_registry
from wahlen.places import parse_places_config
from wahlen.records import RecordValidationError, find_stale_or_past_records
from wahlen.votes import parse_votes_config, validate_votes_against_gaps

pytestmark = pytest.mark.unit

REF_TODAY = date(2026, 12, 26)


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


def _valid_votes_raw() -> dict[str, Any]:
    return {
        "vote": [
            {
                "kind": "state_referendum",
                "date": date(1998, 9, 27),
                "title": {"de": "Volksentscheid Reform", "en": "State referendum on reform"},
                "question_note": {
                    "de": "Ob die alte Regelung gilt.",
                    "en": "Whether the old rule applies.",
                },
                "scope": "state",
                "outcome": "accepted",
                "note": {"de": "Erfolgreich.", "en": "Succeeded."},
                "checked_on": date(2026, 12, 26),
                "source_url": "https://state.example.invalid/referendums",
                "source_title": {"de": "Land: Volksentscheide", "en": "State: Referendums"},
                "option": [
                    {
                        "name": {"de": "Vorschlag A", "en": "Proposal A"},
                        "text": {"de": "Alte Regelung.", "en": "Old rule."},
                    },
                    {
                        "name": {"de": "Vorschlag B", "en": "Proposal B"},
                        "text": {"de": "Neue Regelung.", "en": "New rule."},
                    },
                    {
                        "name": {"de": "Ablehnung beider", "en": "Reject both"},
                        "text": {"de": "Weder A noch B.", "en": "Neither A nor B."},
                    },
                ],
                "result": [
                    {
                        "area_name": {"de": "Musterland", "en": "Musterland"},
                        "area_level": "state",
                        "entitled": 2000,
                        "voters": 1500,
                        "invalid": 50,
                        "valid": 1450,
                        "votes": [800, 450, 200],
                        "source_url": "https://stats.example.invalid/1998",
                        "source_title": {"de": "Statistik 1998", "en": "Statistics 1998"},
                        "source_ref": "S. 12, Tabelle 1",
                    },
                    {
                        "area_name": {"de": "Musterkreis", "en": "Musterkreis County"},
                        "area_level": "county",
                        "entitled": 200,
                        "voters": 150,
                        "invalid": 5,
                        "valid": 145,
                        "votes": [80, 45, 20],
                        "source_url": "https://stats.example.invalid/1998",
                        "source_title": {"de": "Statistik 1998", "en": "Statistics 1998"},
                        "source_ref": "S. 12, Tabelle 1",
                    },
                ],
            },
            {
                "kind": "municipal_referendum",
                "date": date(2019, 5, 12),
                "title": {"de": "Bürgerentscheid Halle", "en": "Municipal referendum on hall"},
                "question_note": {
                    "de": "Ob die Halle gebaut wird.",
                    "en": "Whether the hall is built.",
                },
                "scope": "municipality",
                "outcome": "rejected",
                "checked_on": date(2026, 12, 26),
                "source_url": "https://town.example.invalid/votes/2019",
                "source_title": {"de": "Gemeinde: Bekanntmachung", "en": "Municipality: Notice"},
                "option": [
                    {"name": {"de": "Ja", "en": "Yes"}, "text": {"de": "Bau.", "en": "Build."}},
                    {
                        "name": {"de": "Nein", "en": "No"},
                        "text": {"de": "Kein Bau.", "en": "Do not build."},
                    },
                ],
                "result": [
                    {
                        "area_name": {"de": "Musterhausen", "en": "Musterhausen"},
                        "area_level": "municipality",
                        "valid": 500,
                        "votes": [200, 300],
                        "source_url": "https://town.example.invalid/votes/2019",
                        "source_title": {
                            "de": "Gemeinde: Bekanntmachung",
                            "en": "Municipality: Notice",
                        },
                        "source_ref": "Bekanntmachung Nr. 4",
                    }
                ],
            },
            {
                "kind": "municipal_referendum",
                "date": date(2014, 1, 19),
                "title": {"de": "Bürgerentscheid Schule", "en": "Municipal referendum on school"},
                "question_note": {
                    "de": "Ob die Schulen zusammengelegt werden.",
                    "en": "Whether the schools are merged.",
                },
                "scope": "municipality",
                "outcome": "unknown",
                "note": {
                    "de": "Kein amtliches Ergebnis veröffentlicht.",
                    "en": "No official result published.",
                },
                "checked_on": date(2026, 12, 26),
            },
        ],
        "petition": [
            {
                "year": 2020,
                "title": {"de": "Bürgerbegehren Markt", "en": "Petition on market square"},
                "note": {
                    "de": "Wegen Fristversäumnis unzulässig.",
                    "en": "Inadmissible because the deadline passed.",
                },
                "source_url": "https://town.example.invalid/petitions/2020",
                "source_title": {"de": "Niederschrift 2020", "en": "Minutes 2020"},
            },
            {
                "date": date(2024, 3, 14),
                "title": {"de": "Bürgerbegehren Bad", "en": "Petition on pool"},
                "note": {
                    "de": "Betraf den Haushalt und war unzulässig.",
                    "en": "Concerned the budget and was inadmissible.",
                },
                "source_url": "https://town.example.invalid/petitions/2024",
                "source_title": {"de": "Beschluss 2024", "en": "Resolution 2024"},
                "checked_on": date(2026, 12, 26),
            },
            {
                "year": 2024,
                "title": {"de": "Bürgerbegehren Park", "en": "Petition on park"},
                "note": {
                    "de": "Unzulässig mangels Kostendeckung.",
                    "en": "Inadmissible for lack of funding proposal.",
                },
                "source_url": "https://town.example.invalid/petitions/2024-park",
                "source_title": {"de": "Beschluss Park", "en": "Park resolution"},
            },
        ],
        "rule": [
            {
                "level": "municipality",
                "title": {"de": "So kommt ein Bürgerentscheid zustande", "en": "Municipal rules"},
                "steps": [
                    {"de": "Schritt eins.", "en": "Step one."},
                    {"de": "Schritt zwei.", "en": "Step two."},
                ],
                "source_url": "https://state.example.invalid/municipal-rules",
                "source_title": {"de": "Land: Bürgerrechte", "en": "State: Civic rights"},
                "as_of": date(2025, 8, 1),
                "checked_on": date(2026, 12, 26),
            },
            {
                "level": "state",
                "title": {"de": "So kommt ein Volksentscheid zustande", "en": "State rules"},
                "steps": [{"de": "Volksinitiative.", "en": "Popular initiative."}],
                "source_url": "https://state.example.invalid/state-rules",
                "source_title": {"de": "Land: Verfahren", "en": "State: Procedures"},
                "as_of": date(2025, 8, 1),
                "checked_on": date(2026, 12, 26),
            },
        ],
    }


def _matching_gap() -> GapDef:
    return GapDef(
        kind="municipal_referendum",
        from_date=date(2014, 1, 19),
        to_date=date(2014, 1, 19),
        missing="everything",
        note=BilingualText(
            de="Bürgerentscheid 2014: kein amtliches Ergebnis.",
            en="2014 municipal referendum: no official result.",
        ),
    )


def test_direct_votes_sorting_rounding_nulls_and_openapi(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    cfg = parse_votes_config(_valid_votes_raw(), Path("votes.toml"), today=REF_TODAY)
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(),
        places_config=_empty_places(),
        party_registry=load_party_registry(),
        gaps=(_matching_gap(),),
    )
    payload = get_direct_votes(data, helpers.invented_ars, cfg)
    wahlen_validator.validate(
        "getDirectVotes", f"/v1/elections/{helpers.invented_ars}/direct-votes", payload
    )

    # Votes newest first; gaps are not repeated in direct-votes
    assert "gaps" not in payload
    assert [v["date"] for v in payload["votes"]] == ["2019-05-12", "2014-01-19", "1998-09-27"]

    # Vote with partial figures (2019): missing counts stay null, never 0
    v_partial = payload["votes"][0]
    assert v_partial["note"] is None
    res_partial = v_partial["results"][0]
    assert res_partial["area_level"] == "municipality"
    assert res_partial["entitled"] is None
    assert res_partial["voters"] is None
    assert res_partial["invalid"] is None
    assert res_partial["turnout_percent"] is None
    assert res_partial["valid"] == 500
    assert res_partial["options"][0] == {
        "name": {"de": "Ja", "en": "Yes"},
        "votes": 200,
        "share_percent": 40.0,
        "of_entitled_percent": None,
    }
    assert res_partial["options"][1]["share_percent"] == 60.0
    assert res_partial["options"][1]["of_entitled_percent"] is None

    # Vote without source (2014): null source, empty options and results
    v_unknown = payload["votes"][1]
    assert v_unknown["outcome"] == "unknown"
    assert v_unknown["source_url"] is None
    assert v_unknown["source_title"] is None
    assert v_unknown["options"] == []
    assert v_unknown["results"] == []

    # Vote with 3 options and two area levels (1998): shares rounded half up
    v_full = payload["votes"][2]
    assert len(v_full["options"]) == 3
    assert [r["area_level"] for r in v_full["results"]] == ["state", "county"]
    st = v_full["results"][0]
    assert st["turnout_percent"] == 75.0
    assert [o["share_percent"] for o in st["options"]] == [55.2, 31.0, 13.8]
    assert [o["of_entitled_percent"] for o in st["options"]] == [40.0, 22.5, 10.0]

    # Petitions newest first (dated before undated within the same year)
    assert [(p["year"], p["date"]) for p in payload["petitions"]] == [
        (2024, "2024-03-14"),
        (2024, None),
        (2020, None),
    ]
    assert payload["petitions"][0]["checked_on"] == "2026-12-26"
    assert payload["petitions"][1]["checked_on"] is None

    # Rules keep file order
    assert [r["level"] for r in payload["rules"]] == ["municipality", "state"]
    assert len(payload["rules"][0]["steps"]) == 2


def test_direct_votes_result_without_option_votes_yields_null_never_zero(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    raw = copy.deepcopy(_valid_votes_raw())
    raw["vote"][1]["result"][0].pop("votes")
    raw["vote"][1]["result"][0]["entitled"] = 1000
    raw["vote"][1]["result"][0]["voters"] = 510
    cfg = parse_votes_config(raw, Path("votes.toml"), today=REF_TODAY)
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(),
        places_config=_empty_places(),
        party_registry=load_party_registry(),
        gaps=(_matching_gap(),),
    )
    payload = get_direct_votes(data, helpers.invented_ars, cfg)
    wahlen_validator.validate(
        "getDirectVotes", f"/v1/elections/{helpers.invented_ars}/direct-votes", payload
    )
    res = payload["votes"][0]["results"][0]
    assert res["turnout_percent"] == 51.0
    assert res["invalid"] is None
    assert all(
        opt["votes"] is None and opt["share_percent"] is None and opt["of_entitled_percent"] is None
        for opt in res["options"]
    )


def test_get_direct_votes_raises_when_missing_and_freeze_omits_it(
    tmp_path: Path,
    helpers: Any,
) -> None:
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(),
        places_config=_empty_places(),
        party_registry=load_party_registry(),
    )
    with pytest.raises(ProblemError) as exc_info:
        get_direct_votes(data, helpers.invented_ars, None)
    assert exc_info.value.code == "no_direct_votes"

    answers = build_frozen_answers(data, votes=None)
    assert all(op_id != "getDirectVotes" for op_id, _, _ in answers)
    written = freeze_prepared_data(data, tmp_path / "out", votes=None)
    assert not any(p.name == "direct-votes.json" for p in written)


@pytest.mark.parametrize(
    ("mutate", "expected_entry", "expected_fragment"),
    [
        # Unknown keys at every level, including hand-written shares
        (lambda r: r.update({"extra": 1}), "top-level", "unknown key 'extra'"),
        (lambda r: r["vote"][0].update({"foo": "bar"}), "vote[0]", "unknown key 'foo'"),
        (
            lambda r: r["vote"][0]["option"][0].update({"share": 50}),
            "vote[0] (state_referendum, 1998-09-27).option[0]",
            "unknown key 'share'",
        ),
        (
            lambda r: r["vote"][0]["result"][0].update({"share_percent": 55.2}),
            "vote[0] (state_referendum, 1998-09-27).result[0]",
            "unknown key 'share_percent'",
        ),
        (
            lambda r: r["vote"][0]["result"][0].update({"turnout_percent": 75.0}),
            "vote[0] (state_referendum, 1998-09-27).result[0]",
            "unknown key 'turnout_percent'",
        ),
        (lambda r: r["petition"][0].update({"extra": True}), "petition[0]", "unknown key 'extra'"),
        (lambda r: r["rule"][0].update({"extra": "x"}), "rule[0]", "unknown key 'extra'"),
        # Dates in the future
        (
            lambda r: r["vote"][0].update({"date": date(2026, 12, 27)}),
            "vote[0] (state_referendum, 2026-12-27)",
            "is in the future",
        ),
        (
            lambda r: r["vote"][0].update({"checked_on": date(2026, 12, 27)}),
            "vote[0] (state_referendum, 1998-09-27)",
            "is in the future",
        ),
        (
            lambda r: r["petition"][1].update({"date": date(2026, 12, 27)}),
            "petition[1] (2026-12-27)",
            "is in the future",
        ),
        (
            lambda r: r["petition"][0].update({"year": 2027}),
            "petition[0] (2027)",
            "is in the future",
        ),
        (
            lambda r: r["petition"][1].update({"checked_on": date(2026, 12, 27)}),
            "petition[1] (2024-03-14)",
            "is in the future",
        ),
        (
            lambda r: r["rule"][0].update({"as_of": date(2026, 12, 27)}),
            "rule[0] (municipality)",
            "is in the future",
        ),
        (
            lambda r: r["rule"][0].update({"checked_on": date(2026, 12, 27)}),
            "rule[0] (municipality)",
            "is in the future",
        ),
        # Duplicate kind and date
        (
            lambda r: r["vote"].append(copy.deepcopy(r["vote"][0])),
            "vote[3] (state_referendum, 1998-09-27)",
            "duplicates kind 'state_referendum' on 1998-09-27",
        ),
        # Arithmetic failures
        (
            lambda r: r["vote"][0]["result"][0].update({"valid": 1449, "invalid": 51}),
            "vote[0] (state_referendum, 1998-09-27).result[0] (state: Musterland)",
            "valid votes (1449) do not equal the sum of option votes (1450)",
        ),
        (
            lambda r: r["vote"][0]["result"][0].update({"voters": 1501}),
            "vote[0] (state_referendum, 1998-09-27).result[0] (state: Musterland)",
            "voters (1501) do not equal valid (1450) + invalid (50)",
        ),
        (
            lambda r: r["vote"][0]["result"][0].update({"entitled": 1499}),
            "vote[0] (state_referendum, 1998-09-27).result[0] (state: Musterland)",
            "voters (1500) exceed entitled voters (1499)",
        ),
        (
            lambda r: r["vote"][0]["result"][0].update({"votes": [800, 450, 190, 10]}),
            "vote[0] (state_referendum, 1998-09-27).result[0] (state: Musterland)",
            "option that does not exist",
        ),
        (
            lambda r: (
                r["vote"][0]["option"].clear(),
                r["vote"][0]["result"][0].update({"votes": [1450]}),
            ),
            "vote[0] (state_referendum, 1998-09-27).result[0] (state: Musterland)",
            "option that does not exist",
        ),
        (
            lambda r: r["vote"][0]["result"][0].update({"votes": [800, 650]}),
            "vote[0] (state_referendum, 1998-09-27).result[0] (state: Musterland)",
            "does not match 3 option(s)",
        ),
        (
            lambda r: r["vote"][1]["result"][0].update({"votes": []}),
            "vote[1] (municipal_referendum, 2019-05-12).result[0] (municipality: Musterhausen)",
            "must be non-empty",
        ),
        # Vote without official source rules
        (
            lambda r: r["vote"][2].update({"outcome": "rejected"}),
            "vote[2] (municipal_referendum, 2014-01-19)",
            "must be 'unknown'",
        ),
        (
            lambda r: r["vote"][2].pop("note"),
            "vote[2] (municipal_referendum, 2014-01-19)",
            "requires a bilingual 'note'",
        ),
        (
            lambda r: r["vote"][0].pop("source_title"),
            "vote[0] (state_referendum, 1998-09-27)",
            "sets 'source_url' without 'source_title'",
        ),
        (
            lambda r: r["vote"][0].pop("source_url"),
            "vote[0] (state_referendum, 1998-09-27)",
            "sets 'source_title' without 'source_url'",
        ),
        # Petition date/year consistency & URL checks
        (
            lambda r: r["petition"][0].pop("year"),
            "petition[0]",
            "requires either 'date' or 'year'",
        ),
        (
            lambda r: r["petition"][1].update({"year": 2023}),
            "petition[1]",
            "does not match date year (2024)",
        ),
        (
            lambda r: r["rule"][0].update({"source_url": "ftp://example.invalid/rules"}),
            "rule[0] (municipality)",
            "absolute http(s)",
        ),
        (
            lambda r: r["rule"][0].update({"steps": []}),
            "rule[0] (municipality)",
            "non-empty list",
        ),
    ],
)
def test_votes_validation_rejects_invalid_entries_with_one_sentence(
    mutate: Any,
    expected_entry: str,
    expected_fragment: str,
) -> None:
    raw = copy.deepcopy(_valid_votes_raw())
    mutate(raw)
    path = Path("instances/test/elections/votes.toml")
    with pytest.raises(RecordValidationError) as exc_info:
        parse_votes_config(raw, path, today=REF_TODAY)
    msg = str(exc_info.value)
    assert str(path) in msg
    assert expected_entry in msg
    assert expected_fragment in msg
    assert "\n" not in msg


def test_unknown_vote_without_matching_gap_stops_freeze_naming_both_files(helpers: Any) -> None:
    path = Path("instances/test/elections/votes.toml")
    cfg = parse_votes_config(_valid_votes_raw(), path, today=REF_TODAY)

    # Wrong kind or wrong date must not satisfy the check
    wrong_kind_gap = GapDef(
        kind="state_referendum",
        from_date=date(2014, 1, 19),
        to_date=date(2014, 1, 19),
        missing="everything",
        note=BilingualText(de="Falsch.", en="Wrong."),
    )
    wrong_date_gap = GapDef(
        kind="municipal_referendum",
        from_date=date(2014, 1, 20),
        to_date=date(2014, 1, 20),
        missing="everything",
        note=BilingualText(de="Falsch.", en="Wrong."),
    )

    for bad_gaps in ((), (wrong_kind_gap,), (wrong_date_gap,)):
        with pytest.raises(RecordValidationError) as exc_info:
            validate_votes_against_gaps(cfg, bad_gaps)
        msg = str(exc_info.value)
        assert "votes.toml" in msg
        assert "gaps.toml" in msg
        assert "municipal_referendum" in msg
        assert "2014-01-19" in msg

    # Also stops get_direct_votes / build_frozen_answers
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(),
        places_config=_empty_places(),
        party_registry=load_party_registry(),
        gaps=(),
    )
    with pytest.raises(RecordValidationError) as exc_info:
        build_frozen_answers(data, votes=cfg)
    assert "gaps.toml" in str(exc_info.value)


def test_votes_freshness_120_day_and_future_checks() -> None:
    cfg = parse_votes_config(_valid_votes_raw(), Path("votes.toml"), today=REF_TODAY)
    # Current at 0 days and at exactly 120 days (2026-12-26 + 120 days = 2027-04-25)
    # Note: rule.as_of is 2025-08-01 (> 120 days old) and must NOT trigger a finding
    assert find_stale_or_past_records(None, None, cfg, today=date(2026, 12, 26)) == ()
    assert find_stale_or_past_records(None, None, cfg, today=date(2027, 4, 25)) == ()

    # 121 days later (2027-04-26): 3 votes + 1 petition with checked_on + 2 rules = 6 findings
    findings = find_stale_or_past_records(None, None, cfg, today=date(2027, 4, 26))
    assert len(findings) == 6
    assert all("121 days old" in f.format_line() for f in findings)
    # Vote without official source formats cleanly without a trailing dash
    no_src = next(f for f in findings if "2014-01-19" in f.entry)
    assert not no_src.format_line().endswith("— ")
    assert "—" not in no_src.format_line()
    # Rule finding carries its official page
    rule_finding = next(f for f in findings if f.entry.startswith("rule[0]"))
    assert "https://state.example.invalid/municipal-rules" in rule_finding.format_line()

    # Future checked_on detected when today precedes checked_on
    future_findings = find_stale_or_past_records(None, None, cfg, today=date(2026, 12, 25))
    assert len(future_findings) == 6
    assert all("in the future" in f.format_line() for f in future_findings)
