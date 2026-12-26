"""Unit tests for ``coming.toml`` parsing, sorting, omission, and freshness checks."""

from __future__ import annotations

import copy
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen.answers import get_coming_elections, get_council, get_direct_votes, prepare_wahlen_data
from wahlen.cli import main as wahlen_main
from wahlen.council import parse_council_config
from wahlen.freeze import default_release_meta, freeze_prepared_data
from wahlen.instance import (
    ElectionDecl,
    ElectionsInstanceConfig,
    ElectionSourceDecl,
    load_elections_instance,
)
from wahlen.model import BilingualText, ReleaseMeta
from wahlen.parties import load_party_registry
from wahlen.places import parse_places_config
from wahlen.records import (
    RecordValidationError,
    find_stale_or_past_records,
    parse_coming_config,
)

pytestmark = pytest.mark.unit


def _valid_coming_raw() -> dict[str, Any]:
    return {
        "coming": [
            {
                "kind": "european",
                "certainty": "announced",
                "year": 2029,
                "title": {"de": "Europawahl", "en": "European election"},
                "when": {"de": "Frühjahr 2029", "en": "spring 2029"},
                "source_url": "https://example.invalid/dates",
                "checked_on": date(2026, 12, 25),
            },
            {
                "kind": "federal",
                "certainty": "window",
                "from": date(2029, 1, 26),
                "to": date(2029, 3, 25),
                "title": {"de": "Bundestagswahl", "en": "Federal election"},
                "when": {"de": "Anfang 2029", "en": "early 2029"},
                "note": {"de": "Gesetzlicher Zeitraum.", "en": "Statutory window."},
                "source_url": "https://example.invalid/law",
                "checked_on": date(2026, 12, 25),
            },
            {
                "kind": "state",
                "certainty": "fixed",
                "date": date(2027, 4, 18),
                "title": {"de": "Landtagswahl", "en": "State election"},
                "when": {"de": "Sonntag, 18. April 2027", "en": "Sunday, 18 April 2027"},
                "source_url": "https://example.invalid/state",
                "checked_on": date(2026, 12, 25),
            },
            {
                "kind": "mayor",
                "certainty": "calculated",
                "from": date(2027, 12, 30),
                "to": date(2028, 7, 30),
                "title": {"de": "Bürgermeisterwahl", "en": "Mayoral election"},
                "when": {"de": "2028", "en": "2028"},
                "source_url": "https://example.invalid/mayor",
                "checked_on": date(2026, 12, 25),
            },
            {
                "kind": "municipal_council",
                "certainty": "announced",
                "year": 2027,
                "title": {"de": "Gemeindewahl", "en": "Municipal election"},
                "when": {"de": "Herbst 2027", "en": "autumn 2027"},
                "source_url": "https://example.invalid/council",
                "checked_on": date(2026, 12, 25),
            },
            {
                "kind": "district_council",
                "certainty": "fixed",
                "date": date(2027, 12, 31),
                "title": {"de": "Kreistagswahl", "en": "County council election"},
                "when": {"de": "31. Dezember 2027", "en": "31 December 2027"},
                "source_url": "https://example.invalid/district",
                "checked_on": date(2026, 12, 25),
            },
        ]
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


def test_coming_sorting_and_openapi_validation(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    cfg = parse_coming_config(_valid_coming_raw(), Path("coming.toml"))
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(),
        places_config=_empty_places(),
        party_registry=load_party_registry(),
        coming=cfg,
    )
    payload = get_coming_elections(data, helpers.invented_ars)
    wahlen_validator.validate(
        "getComingElections", f"/v1/elections/{helpers.invented_ars}/coming", payload
    )

    items = payload["coming"]
    # 2027-04-18 (state) -> 2027-12-30 (mayor) -> 2027-12-31 (district_council)
    # -> 2027 announced (municipal_council) -> 2029-01-26 (federal) -> 2029 announced (european)
    assert [i["kind"] for i in items] == [
        "state",
        "mayor",
        "district_council",
        "municipal_council",
        "federal",
        "european",
    ]
    assert items[0]["from"] == "2027-04-18"
    assert items[0]["to"] == "2027-04-18"
    assert items[0]["year"] == 2027
    assert items[0]["note"] is None
    assert items[1]["year"] == 2028
    assert items[2]["from"] == "2027-12-31"
    assert items[3]["from"] is None
    assert items[3]["to"] is None
    assert items[3]["year"] == 2027
    assert items[4]["note"] == {"de": "Gesetzlicher Zeitraum.", "en": "Statutory window."}


def test_coming_fixed_accepts_equal_from_and_to() -> None:
    raw = {
        "coming": [
            {
                "kind": "state",
                "certainty": "fixed",
                "from": date(2027, 4, 18),
                "to": date(2027, 4, 18),
                "title": {"de": "Landtagswahl", "en": "State election"},
                "when": {"de": "18. April 2027", "en": "18 April 2027"},
                "source_url": "https://example.invalid/state",
                "checked_on": date(2026, 12, 25),
            }
        ]
    }
    cfg = parse_coming_config(raw, Path("coming.toml"))
    assert cfg.entries[0].from_date == date(2027, 4, 18)
    assert cfg.entries[0].to_date == date(2027, 4, 18)
    assert cfg.entries[0].year == 2027


def test_past_coming_elections_omitted_with_single_line_notice(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    raw = {
        "coming": [
            {
                "kind": "state",
                "certainty": "fixed",
                "date": date(2026, 10, 1),
                "title": {"de": "Vergangen", "en": "Past"},
                "when": {"de": "1. Oktober 2026", "en": "1 October 2026"},
                "source_url": "https://example.invalid/past",
                "checked_on": date(2026, 12, 25),
            },
            {
                "kind": "mayor",
                "certainty": "fixed",
                "date": date(2026, 12, 25),
                "title": {"de": "Heute", "en": "Today"},
                "when": {"de": "25. Dezember 2026", "en": "25 December 2026"},
                "source_url": "https://example.invalid/today",
                "checked_on": date(2026, 12, 25),
            },
            {
                "kind": "federal",
                "certainty": "fixed",
                "date": date(2026, 12, 26),
                "title": {"de": "Morgen", "en": "Tomorrow"},
                "when": {"de": "26. Dezember 2026", "en": "26 December 2026"},
                "source_url": "https://example.invalid/tomorrow",
                "checked_on": date(2026, 12, 25),
            },
        ]
    }
    cfg = parse_coming_config(raw, Path("coming.toml"))
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(),
        places_config=_empty_places(),
        party_registry=load_party_registry(),
        coming=cfg,
    )
    out = tmp_path / "out"
    written = freeze_prepared_data(data, out)
    captured = capsys.readouterr()

    coming_path = out / "v1" / "elections" / helpers.invented_ars / "coming.json"
    assert coming_path in written
    payload = get_coming_elections(data, helpers.invented_ars)
    wahlen_validator.validate(
        "getComingElections", f"/v1/elections/{helpers.invented_ars}/coming", payload
    )
    assert [i["kind"] for i in payload["coming"]] == ["federal"]

    err_lines = [line for line in captured.err.splitlines() if line.strip()]
    assert len(err_lines) == 1
    assert "omitted 2 past coming election(s)" in err_lines[0]
    assert "state (2026-10-01)" in err_lines[0]
    assert "mayor (2026-12-25)" in err_lines[0]


@pytest.mark.parametrize(
    ("mutate", "expected_entry", "expected_fragment"),
    [
        (
            lambda r: r["coming"][0].update({"kind": "referendum_xyz"}),
            "coming[0]",
            "unknown election kind",
        ),
        (
            lambda r: r["coming"][1].update({"from": date(2029, 4, 1), "to": date(2029, 3, 1)}),
            "coming[1] (federal)",
            "after 'to'",
        ),
        (
            lambda r: (
                r["coming"][2].pop("date"),
                r["coming"][2].update({"from": date(2027, 4, 18), "to": date(2027, 4, 25)}),
            ),
            "coming[2] (state)",
            "fixed",
        ),
        (lambda r: r["coming"][2].pop("date"), "coming[2] (state)", "fixed"),
        (
            lambda r: r["coming"][2].update({"from": date(2027, 4, 18)}),
            "coming[2] (state)",
            "fixed",
        ),
        (
            lambda r: r["coming"][0].update({"date": date(2029, 5, 1)}),
            "coming[0] (european)",
            "announced",
        ),
        (
            lambda r: r["coming"][0].pop("year"),
            "coming[0] (european)",
            "requires 'year'",
        ),
        (
            lambda r: r["coming"][1].update({"year": 2028}),
            "coming[1] (federal)",
            "lies outside",
        ),
        (
            lambda r: r["coming"][1].update({"year": 2030}),
            "coming[1] (federal)",
            "lies outside",
        ),
        (
            lambda r: r["coming"][0].update({"source_url": "ftp://example.invalid/dates"}),
            "coming[0] (european)",
            "absolute http(s)",
        ),
        (
            lambda r: r["coming"][0].update({"source_url": "/relative/path"}),
            "coming[0] (european)",
            "absolute http(s)",
        ),
        (
            lambda r: r["coming"][0].update({"source_url": "https://"}),
            "coming[0] (european)",
            "absolute http(s)",
        ),
        (
            lambda r: r["coming"][0].update({"source_url": "https://bad host/path"}),
            "coming[0] (european)",
            "absolute http(s)",
        ),
        (
            lambda r: r["coming"][0].update({"source_url": "https://[bad/x"}),
            "coming[0] (european)",
            "absolute http(s)",
        ),
        (
            lambda r: r["coming"][0].update({"telephone": "+49 40 1234"}),
            "coming[0]",
            "unknown key 'telephone'",
        ),
        (
            lambda r: r.update({"extra": True}),
            "top-level",
            "unknown key 'extra'",
        ),
        (
            lambda r: r["coming"][0]["title"].update({"fr": "Élection"}),
            "coming[0] (european).title",
            "unknown key 'fr'",
        ),
    ],
)
def test_coming_validation_errors_name_file_and_entry(
    mutate: Any,
    expected_entry: str,
    expected_fragment: str,
) -> None:
    raw = copy.deepcopy(_valid_coming_raw())
    mutate(raw)
    path = Path("instances/test/elections/coming.toml")
    with pytest.raises(RecordValidationError) as exc_info:
        parse_coming_config(raw, path)
    msg = str(exc_info.value)
    assert str(path) in msg
    assert expected_entry in msg
    assert expected_fragment in msg
    assert "\n" not in msg


def test_records_freshness_threshold_120_days_and_past() -> None:
    raw = {
        "coming": [
            {
                "kind": "state",
                "certainty": "fixed",
                "date": date(2027, 6, 1),
                "title": {"de": "Landtagswahl", "en": "State election"},
                "when": {"de": "1. Juni 2027", "en": "1 June 2027"},
                "source_url": "https://example.invalid/state",
                "checked_on": date(2026, 12, 25),
            },
            {
                "kind": "european",
                "certainty": "announced",
                "year": 2026,
                "title": {"de": "Europawahl", "en": "European election"},
                "when": {"de": "2026", "en": "2026"},
                "source_url": "https://example.invalid/eu",
                "checked_on": date(2026, 12, 25),
            },
        ]
    }
    cfg = parse_coming_config(raw, Path("coming.toml"))

    # 120 days after 2026-12-25 is 2027-04-24 -> still fresh; european 2026 is past
    findings_120 = find_stale_or_past_records(cfg, None, today=date(2027, 4, 24))
    assert len(findings_120) == 1
    assert "past" in findings_120[0].format_line()
    assert "https://example.invalid/eu" in findings_120[0].format_line()

    # 121 days after 2026-12-25 is 2027-04-25 -> both are older than 120 days
    findings_121 = find_stale_or_past_records(cfg, None, today=date(2027, 4, 25))
    assert len(findings_121) == 2
    assert "121 days old" in findings_121[0].format_line()
    assert "https://example.invalid/state" in findings_121[0].format_line()


def test_malente_real_records_valid_and_cli_records(
    wahlen_validator: ContractValidator,
    capsys: pytest.CaptureFixture[str],
    helpers: Any,
) -> None:
    malente_dir = helpers.repo_root / "instances" / "malente"
    cfg = load_elections_instance(malente_dir)
    assert cfg.coming is not None
    assert cfg.council is not None
    assert cfg.votes is not None

    rel = ReleaseMeta(label="2026-12-25.1", released_at="2026-12-25T00:00:00Z", licence="CC-BY-4.0")
    data = prepare_wahlen_data(
        release=rel,
        area=cfg.area,
        elections=(),
        places_config=cfg.places,
        party_registry=cfg.parties,
        gaps=cfg.gaps,
        coming=cfg.coming,
        council=cfg.council,
    )
    coming_payload = get_coming_elections(data, cfg.area.ars)
    council_payload = get_council(data, cfg.area.ars)
    votes_payload = get_direct_votes(data, cfg.area.ars, cfg.votes)
    wahlen_validator.validate(
        "getComingElections", f"/v1/elections/{cfg.area.ars}/coming", coming_payload
    )
    wahlen_validator.validate(
        "getCouncil", f"/v1/elections/{cfg.area.ars}/council", council_payload
    )
    wahlen_validator.validate(
        "getDirectVotes", f"/v1/elections/{cfg.area.ars}/direct-votes", votes_payload
    )
    assert len(coming_payload["coming"]) == 6
    assert council_payload["seats"]["total"] == 25
    assert council_payload["seats"]["majority"] == 13
    assert len(council_payload["members"]) == 25
    assert len(council_payload["earlier"]) == 3

    # Verify Malente's direct votes and the statistical office's own published shares
    assert [v["date"] for v in votes_payload["votes"]] == [
        "2014-01-19",
        "1998-09-27",
        "1997-11-30",
    ]
    assert votes_payload["petitions"] == []
    assert [r["level"] for r in votes_payload["rules"]] == ["municipality", "state"]
    sh_98 = votes_payload["votes"][1]["results"][0]
    assert sh_98["turnout_percent"] == 76.4
    assert [o["share_percent"] for o in sh_98["options"]] == [56.4, 29.1, 14.6]
    assert sh_98["options"][0]["of_entitled_percent"] == 41.6
    sh_97 = votes_payload["votes"][2]["results"][0]
    assert sh_97["turnout_percent"] == 29.4
    assert [o["share_percent"] for o in sh_97["options"]] == [68.2, 31.8]
    assert sh_97["options"][0]["of_entitled_percent"] == 19.9

    # German public office names name the office rather than using slash forms (AGENTS.md).
    roles_de = {m["role"]["de"] for m in council_payload["members"] if m["role"] is not None}
    assert all("/" not in role for role in roles_de), f"Slash form in German roles: {roles_de}"
    assert roles_de == {
        "1. Stellvertretung im Bürgermeisteramt",
        "2. Stellvertretung im Bürgermeisteramt",
        "Vorsitz der Gemeindevertretung",
        "1. Stellvertretung im Vorsitz der Gemeindevertretung",
        "2. Stellvertretung im Vorsitz der Gemeindevertretung",
    }
    roles_en = {m["role"]["en"] for m in council_payload["members"] if m["role"] is not None}
    assert roles_en == {
        "First deputy mayor",
        "Second deputy mayor",
        "Chair of the council",
        "First deputy chair",
        "Second deputy chair",
    }

    capsys.readouterr()
    assert wahlen_main(["records", "--instance", str(malente_dir), "--today", "2026-12-26"]) == 0
    assert "current as of 2026-12-26" in capsys.readouterr().out

    # 121 days after 2026-12-26 (2027-04-26): coming, council and votes are overdue, state election is past
    assert wahlen_main(["records", "--instance", str(malente_dir), "--today", "2027-04-26"]) == 1
    out = capsys.readouterr().out
    assert "122 days old" in out
    assert "121 days old" in out
    assert "past (due by 2027-04-18)" in out
    assert "https://www.bundeswahlleiterin.de/service/wahltermine.html" in out
    assert "https://www.malente.sitzung-online.de/public/gr020?GRLFDNR=1" in out
    assert "volksentscheide" in out


def test_future_checked_on_and_as_of_do_not_move_release_date(helpers: Any) -> None:
    future_coming = parse_coming_config(
        {
            "coming": [
                {
                    "kind": "state",
                    "certainty": "fixed",
                    "date": date(2027, 4, 18),
                    "title": {"de": "Landtagswahl", "en": "State election"},
                    "when": {"de": "18. April 2027", "en": "18 April 2027"},
                    "source_url": "https://example.invalid/state",
                    "checked_on": date(2027, 12, 25),
                }
            ]
        },
        Path("coming.toml"),
    )
    future_council = parse_council_config(
        {
            "as_of": date(2028, 1, 15),
            "election": "gemeindewahl-2023",
            "total": 1,
            "source_url": "https://council.example.invalid/members",
            "group": [{"name": "CDU", "party": "cdu", "seats": 1}],
            "member": [{"name": "Ada Eins", "group": "CDU"}],
        },
        Path("council.toml"),
        party_registry=load_party_registry(),
    )
    decl = ElectionDecl(
        slug="bundestagswahl-2025",
        kind="federal",
        election_date=date(2025, 2, 23),
        round=1,
        title=BilingualText(de="Bundestagswahl 2025", en="Federal election 2025"),
        sources=(
            ElectionSourceDecl(
                meta=helpers.make_source("src-btw-2025", retrieved_on=date(2026, 12, 25)),
                format="federal_zip",
                file="btw25.zip",
            ),
        ),
    )
    cfg = ElectionsInstanceConfig(
        root=Path("instances/test"),
        area=helpers.invented_area,
        licence="CC-BY-4.0",
        elections=(decl,),
        places=_empty_places(),
        parties=load_party_registry(),
        gaps=(),
        accepted_checks=(),
        coming=future_coming,
        council=future_council,
    )
    rel = default_release_meta(cfg)
    assert rel.label == "2026-12-25.1"
    assert rel.released_at == "2026-12-25T00:00:00Z"


def test_future_checked_on_and_as_of_reported_by_records() -> None:
    future_coming = parse_coming_config(
        {
            "coming": [
                {
                    "kind": "state",
                    "certainty": "fixed",
                    "date": date(2027, 4, 18),
                    "title": {"de": "Landtagswahl", "en": "State election"},
                    "when": {"de": "18. April 2027", "en": "18 April 2027"},
                    "source_url": "https://example.invalid/state",
                    "checked_on": date(2027, 12, 25),
                }
            ]
        },
        Path("coming.toml"),
    )
    future_council = parse_council_config(
        {
            "as_of": date(2027, 12, 25),
            "election": "gemeindewahl-2023",
            "total": 1,
            "source_url": "https://council.example.invalid/members",
            "group": [{"name": "CDU", "party": "cdu", "seats": 1}],
            "member": [{"name": "Ada Eins", "group": "CDU"}],
        },
        Path("council.toml"),
        party_registry=load_party_registry(),
    )
    findings = find_stale_or_past_records(future_coming, future_council, today=date(2026, 12, 25))
    assert len(findings) == 2
    assert "future" in findings[0].format_line()
    assert "https://example.invalid/state" in findings[0].format_line()
    assert "future" in findings[1].format_line()
    assert "https://council.example.invalid/members" in findings[1].format_line()


def test_records_does_not_flag_election_on_election_day_itself() -> None:
    cfg = parse_coming_config(
        {
            "coming": [
                {
                    "kind": "state",
                    "certainty": "fixed",
                    "date": date(2027, 4, 18),
                    "title": {"de": "Landtagswahl", "en": "State election"},
                    "when": {"de": "18. April 2027", "en": "18 April 2027"},
                    "source_url": "https://example.invalid/state",
                    "checked_on": date(2027, 3, 1),
                }
            ]
        },
        Path("coming.toml"),
    )
    assert find_stale_or_past_records(cfg, None, today=date(2027, 4, 18)) == ()
    findings_after = find_stale_or_past_records(cfg, None, today=date(2027, 4, 19))
    assert len(findings_after) == 1
    assert "past" in findings_after[0].format_line()
