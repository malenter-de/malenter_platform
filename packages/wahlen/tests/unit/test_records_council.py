"""Unit tests for ``council.toml`` parsing, strict checks, privacy rules, and seat cross-checks."""

from __future__ import annotations

import copy
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.freeze import ContractValidator
from wahlen.answers import get_council, get_election, get_history, prepare_wahlen_data
from wahlen.council import (
    parse_council_config,
    validate_council_seats_against_elections,
)
from wahlen.model import SeatGroupRow, SeatsRow, compute_majority
from wahlen.parties import load_party_registry
from wahlen.places import parse_places_config
from wahlen.records import RecordValidationError, find_stale_or_past_records

pytestmark = pytest.mark.unit


def _valid_council_raw() -> dict[str, Any]:
    return {
        "as_of": date(2026, 12, 25),
        "election": "gemeindewahl-2023",
        "total": 5,
        "source_url": "https://council.example.invalid/members",
        "election_notice_url": "https://town.example.invalid/notice-2023.pdf",
        "group": [
            {"name": "CDU", "party": "cdu", "seats": 2, "direct_seats": 2},
            {"name": "SPD", "party": "spd", "seats": 2, "direct_seats": 1},
            {"name": "Bürgerliste", "seats": 1, "direct_seats": 0},
        ],
        "election_group": [
            {"name": "CDU", "party": "cdu", "seats": 2, "direct_seats": 2},
            {"name": "SPD", "party": "spd", "seats": 2, "direct_seats": 1},
            {"name": "Bürgerliste", "seats": 1, "direct_seats": 0},
        ],
        "member": [
            {
                "name": "Ada Eins",
                "group": "CDU",
                "role": {"de": "Vorsitzende", "en": "Chair"},
                "since": date(2023, 5, 14),
                "since_url": "https://town.example.invalid/notice-2023.pdf",
                "profile_url": "https://council.example.invalid/person/1",
            },
            {
                "name": "Ben Zwei",
                "group": "CDU",
                "profile_url": "https://council.example.invalid/person/2",
            },
            {
                "name": "Clara Drei",
                "group": "SPD",
                "role": {"de": "Stellv. Vorsitzende", "en": "Deputy chair"},
                "since": date(2023, 5, 14),
                "since_url": "https://town.example.invalid/notice-2023.pdf",
            },
            {
                "name": "Dirk Vier",
                "group": "SPD",
                "since": date(2025, 3, 1),
                "since_url": "https://town.example.invalid/notice-2025.pdf",
                "profile_url": "https://council.example.invalid/person/4",
            },
            {
                "name": "Eva Fünf",
                "group": "Bürgerliste",
                "since": date(2023, 5, 14),
                "since_url": "https://town.example.invalid/notice-2023.pdf",
                "profile_url": "https://council.example.invalid/person/5",
            },
        ],
        "change": [
            {
                "group": "CDU",
                "note": {
                    "de": "Ein Sitz wurde neu besetzt; Bekanntmachung liegt nicht vor.",
                    "en": "One seat was refilled; notice is not at hand.",
                },
            },
            {
                "date": date(2025, 3, 1),
                "group": "SPD",
                "source_url": "https://town.example.invalid/notice-2025.pdf",
            },
        ],
        "earlier": [
            {
                "election": "gemeindewahl-2013",
                "date": date(2013, 5, 26),
                "total": 5,
                "source_url": "https://town.example.invalid/notice-2013.pdf",
                "groups": [
                    {"name": "CDU", "party": "cdu", "seats": 3},
                    {"name": "SPD", "party": "spd", "seats": 2},
                ],
            },
            {
                "election": "gemeindewahl-2018",
                "date": date(2018, 5, 6),
                "total": 5,
                "source_url": "https://town.example.invalid/notice-2018.pdf",
                "groups": [
                    {"name": "CDU", "party": "cdu", "seats": 2, "direct_seats": 2},
                    {"name": "SPD", "party": "spd", "seats": 2, "direct_seats": 1},
                    {"name": "Bürgerliste", "seats": 1, "direct_seats": 0},
                ],
            },
        ],
        "elsewhere": [
            {
                "level": "federal",
                "title": {"de": "Bundestag", "en": "Bundestag"},
                "url": "https://example.invalid/bundestag",
            },
            {
                "level": "district",
                "title": {"de": "Kreistag", "en": "County council"},
                "url": "https://example.invalid/district",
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
                            "elections": {"from": date(2010, 1, 1)},
                            "numbers": ["1"],
                            "evidence": {"de": "Beleg", "en": "e"},
                        }
                    ],
                }
            ]
        },
        Path("places.toml"),
    )


def test_council_answer_majority_ordering_and_openapi(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    reg = load_party_registry()
    cfg = parse_council_config(_valid_council_raw(), Path("council.toml"), party_registry=reg)
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(),
        places_config=_empty_places(),
        party_registry=reg,
        council=cfg,
    )
    payload = get_council(data, helpers.invented_ars)
    wahlen_validator.validate(
        "getCouncil", f"/v1/elections/{helpers.invented_ars}/council", payload
    )

    assert payload["source_url"] == "https://council.example.invalid/members"
    assert payload["seats"]["total"] == 5
    assert payload["seats"]["majority"] == 3
    assert payload["seats"]["groups"][2]["party_key"] is None

    # Member without since and member without profile_url
    ben = next(m for m in payload["members"] if m["name"] == "Ben Zwei")
    assert ben["since"] is None
    assert ben["since_url"] is None
    clara = next(m for m in payload["members"] if m["name"] == "Clara Drei")
    assert clara["profile_url"] is None
    assert clara["role"] == {"de": "Stellv. Vorsitzende", "en": "Deputy chair"}

    # Changes: dated newest first, undated after dated
    assert [c["group"] for c in payload["changes"]] == ["SPD", "CDU"]
    assert payload["changes"][0]["date"] == "2025-03-01"
    assert payload["changes"][0]["note"] is None
    assert payload["changes"][1]["date"] is None
    assert payload["changes"][1]["source_url"] is None
    assert payload["changes"][1]["note"] is not None

    # Earlier: newest first, each with date, source_url, computed majority
    assert [e["election"] for e in payload["earlier"]] == [
        "gemeindewahl-2018",
        "gemeindewahl-2013",
    ]
    assert payload["earlier"][0]["seats"]["majority"] == 3
    assert payload["earlier"][1]["date"] == "2013-05-26"
    # Even-total majority is total // 2 + 1 (not (total + 1) // 2)
    assert compute_majority(30) == 16
    assert compute_majority(6) == 4
    assert compute_majority(2) == 2

    # Elsewhere: canonical level order
    assert [e["level"] for e in payload["elsewhere"]] == ["district", "federal"]


@pytest.mark.parametrize(
    ("mutate", "expected_entry", "expected_fragment"),
    [
        # Members per group unlike seats of group
        (
            lambda r: r["member"].pop(),
            "group (Bürgerliste)",
            "declares 1 seat(s) but lists 0 member(s)",
        ),
        # Groups' seats unlike total (top-level and earlier)
        (lambda r: r.update({"total": 6}), "council", "does not equal total 6"),
        (
            lambda r: r["earlier"][0].update({"total": 9}),
            "earlier[0] (gemeindewahl-2013)",
            "does not equal total 9",
        ),
        # Member of unknown group
        (
            lambda r: r["member"][0].update({"group": "Grüne"}),
            "member[0] (Ada Eins)",
            "unknown group 'Grüne'",
        ),
        # Change of unknown group
        (
            lambda r: r["change"][1].update({"group": "Grüne"}),
            "change[1] (Grüne)",
            "unknown group 'Grüne'",
        ),
        # Member twice (including whitespace/case difference)
        (
            lambda r: (r["member"][1].update({"name": "  ada   EINS "}),),
            "member[1]",
            "listed more than once",
        ),
        # Change without date and without note
        (
            lambda r: r["change"][0].pop("note"),
            "change[0] (CDU)",
            "neither 'date' nor 'note'",
        ),
        # Change with date but no source_url
        (
            lambda r: r["change"][1].pop("source_url"),
            "change[1] (SPD)",
            "sets 'date' without 'source_url'",
        ),
        # Change with source_url but no date
        (
            lambda r: r["change"][0].update({"source_url": "https://town.example.invalid/x.pdf"}),
            "change[0] (CDU)",
            "sets 'source_url' without 'date'",
        ),
        # Member since without since_url and vice versa
        (
            lambda r: r["member"][0].pop("since_url"),
            "member[0] (Ada Eins)",
            "sets 'since' without 'since_url'",
        ),
        (
            lambda r: r["member"][1].update({"since_url": "https://town.example.invalid/x.pdf"}),
            "member[1] (Ben Zwei)",
            "sets 'since_url' without 'since'",
        ),
        # Non-http(s) URLs
        (
            lambda r: r.update({"source_url": "mailto:rat@example.invalid"}),
            "council",
            "absolute http(s)",
        ),
        (
            lambda r: r["earlier"][0].update({"source_url": "relative/file.pdf"}),
            "earlier[0] (gemeindewahl-2013)",
            "absolute http(s)",
        ),
        (
            lambda r: r["elsewhere"][0].update({"url": "javascript:alert(1)"}),
            "elsewhere[0] (federal)",
            "absolute http(s)",
        ),
        # profile_url on another host than member list
        (
            lambda r: r["member"][0].update({"profile_url": "https://other.example.invalid/p/1"}),
            "member[0] (Ada Eins)",
            "differs from member list host",
        ),
        # profile_url on different port than member list
        (
            lambda r: r["member"][0].update(
                {"profile_url": "https://council.example.invalid:8443/p/1"}
            ),
            "member[0] (Ada Eins)",
            "differs from member list host",
        ),
        # Unknown keys in every table: contact details, computed fields, group/earlier/elsewhere
        (
            lambda r: r["member"][0].update({"telephone": "+49 40 123"}),
            "member[0]",
            "unknown key 'telephone'",
        ),
        (
            lambda r: r["member"][0].update({"address": "Hauptstr. 1"}),
            "member[0]",
            "unknown key 'address'",
        ),
        (
            lambda r: r["member"][0].update({"email": "a@example.invalid"}),
            "member[0]",
            "unknown key 'email'",
        ),
        (
            lambda r: r["member"][0].update({"birth_year": 1970}),
            "member[0]",
            "unknown key 'birth_year'",
        ),
        (lambda r: r.update({"majority": 3}), "council", "unknown key 'majority'"),
        (
            lambda r: r["group"][0].update({"chair": "Ada"}),
            "group[0]",
            "unknown key 'chair'",
        ),
        (
            lambda r: r["earlier"][0].update({"note": "extra"}),
            "earlier[0]",
            "unknown key 'note'",
        ),
        (
            lambda r: r["earlier"][0]["groups"][0].update({"extra": 1}),
            "earlier[0] (gemeindewahl-2013).groups[0]",
            "unknown key 'extra'",
        ),
        (
            lambda r: r["elsewhere"][0].update({"extra": "x"}),
            "elsewhere[0]",
            "unknown key 'extra'",
        ),
        # Unknown party key in group
        (
            lambda r: r["group"][0].update({"party": "no-such-party"}),
            "group[0] (CDU)",
            "unknown party key",
        ),
    ],
)
def test_council_validation_checks_stop_with_one_sentence(
    mutate: Any,
    expected_entry: str,
    expected_fragment: str,
) -> None:
    raw = copy.deepcopy(_valid_council_raw())
    mutate(raw)
    path = Path("instances/test/elections/council.toml")
    with pytest.raises(RecordValidationError) as exc_info:
        parse_council_config(raw, path, party_registry=load_party_registry())
    msg = str(exc_info.value)
    assert str(path) in msg
    assert expected_entry in msg
    assert expected_fragment in msg
    assert "\n" not in msg


@pytest.mark.parametrize(
    "forbidden_key",
    [
        "reason",
        "cause",
        "departure_reason",
        "resignation",
        "resigned",
        "death",
        "deceased",
        "former_member",
        "predecessor",
        "replaced_member",
        "left_by",
    ],
)
def test_departure_reason_and_former_member_keys_are_refused(forbidden_key: str) -> None:
    path = Path("instances/test/elections/council.toml")
    raw_change = copy.deepcopy(_valid_council_raw())
    raw_change["change"][1][forbidden_key] = "redacted"
    with pytest.raises(RecordValidationError, match=f"unknown key {forbidden_key!r}"):
        parse_council_config(raw_change, path, party_registry=load_party_registry())

    raw_member = copy.deepcopy(_valid_council_raw())
    raw_member["member"][0][forbidden_key] = "redacted"
    with pytest.raises(RecordValidationError, match=f"unknown key {forbidden_key!r}"):
        parse_council_config(raw_member, path, party_registry=load_party_registry())


def test_seats_twice_check_agreement_absence_and_mismatch(
    wahlen_validator: ContractValidator,
    helpers: Any,
) -> None:
    reg = load_party_registry()
    council = parse_council_config(_valid_council_raw(), Path("council.toml"), party_registry=reg)

    # 1. Election absent from release -> no fault
    validate_council_seats_against_elections(council, ())

    # 2. Election present without seats -> no fault
    el_no_seats = helpers.make_election(
        "gemeindewahl-2023",
        kind="municipal_council",
        election_date=date(2023, 5, 14),
    )
    validate_council_seats_against_elections(council, (el_no_seats,))

    # 3. Election present with matching seats (including label alias matching via party_key)
    matching_seats = SeatsRow(
        total=5,
        majority=compute_majority(5),
        groups=(
            SeatGroupRow(
                name="Christlich Demokratische Union", party_key="cdu", seats=2, direct_seats=2
            ),
            SeatGroupRow(name="SPD", party_key="spd", seats=2, direct_seats=None),
            SeatGroupRow(name="Bürgerliste", party_key=None, seats=1, direct_seats=0),
        ),
    )
    el_matching = helpers.make_election(
        "gemeindewahl-2023",
        kind="municipal_council",
        election_date=date(2023, 5, 14),
    )
    el_matching = copy.replace(el_matching, seats=matching_seats)
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(el_matching,),
        places_config=_empty_places(),
        party_registry=reg,
        council=council,
    )
    detail = get_election(data, helpers.invented_ars, "gemeindewahl-2023")
    history = get_history(data, helpers.invented_ars, "municipal_council")
    wahlen_validator.validate(
        "getElection", f"/v1/elections/{helpers.invented_ars}/elections/gemeindewahl-2023", detail
    )
    wahlen_validator.validate(
        "getHistory", f"/v1/elections/{helpers.invented_ars}/history/municipal_council", history
    )
    assert detail["seats"]["total"] == 5
    assert detail["seats"]["majority"] == 3
    assert detail["election"]["coverage"] == "seats_only"
    assert len(history["seats"]) == 1

    # 4. Mismatching seat count on current council stops freeze
    wrong_group_seats = SeatsRow(
        total=5,
        majority=3,
        groups=(
            SeatGroupRow(name="CDU", party_key="cdu", seats=3, direct_seats=2),
            SeatGroupRow(name="SPD", party_key="spd", seats=1, direct_seats=1),
            SeatGroupRow(name="Bürgerliste", party_key=None, seats=1, direct_seats=0),
        ),
    )
    el_wrong = copy.replace(el_matching, seats=wrong_group_seats)
    with pytest.raises(RecordValidationError, match=r"council\.toml.*gemeindewahl-2023"):
        prepare_wahlen_data(
            release=helpers.test_release,
            area=helpers.invented_area,
            elections=(el_wrong,),
            places_config=_empty_places(),
            party_registry=reg,
            council=council,
        )

    # 5. Mismatching direct seats stops freeze
    wrong_direct = SeatsRow(
        total=5,
        majority=3,
        groups=(
            SeatGroupRow(name="CDU", party_key="cdu", seats=2, direct_seats=1),
            SeatGroupRow(name="SPD", party_key="spd", seats=2, direct_seats=1),
            SeatGroupRow(name="Bürgerliste", party_key=None, seats=1, direct_seats=0),
        ),
    )
    with pytest.raises(RecordValidationError, match="direct seat"):
        validate_council_seats_against_elections(
            council, (copy.replace(el_matching, seats=wrong_direct),)
        )

    # 6. Mismatch on total alone (same group rows) and on group set alone (same total)
    wrong_total_only = SeatsRow(total=6, majority=3, groups=matching_seats.groups)
    with pytest.raises(RecordValidationError, match="council total seats"):
        validate_council_seats_against_elections(
            council, (copy.replace(el_matching, seats=wrong_total_only),)
        )

    wrong_group_set = SeatsRow(
        total=5,
        majority=3,
        groups=(
            SeatGroupRow(name="CDU", party_key="cdu", seats=2, direct_seats=2),
            SeatGroupRow(name="SPD", party_key="spd", seats=2, direct_seats=1),
            SeatGroupRow(name="Freie Liste", party_key=None, seats=1, direct_seats=0),
        ),
    )
    with pytest.raises(RecordValidationError, match="council seat groups differ"):
        validate_council_seats_against_elections(
            council, (copy.replace(el_matching, seats=wrong_group_set),)
        )

    # 7. Mismatch on earlier council stops freeze too
    wrong_earlier = copy.replace(
        helpers.make_election(
            "gemeindewahl-2013",
            kind="municipal_council",
            election_date=date(2013, 5, 26),
        ),
        seats=SeatsRow(
            total=6,
            majority=4,
            groups=(
                SeatGroupRow(name="CDU", party_key="cdu", seats=4),
                SeatGroupRow(name="SPD", party_key="spd", seats=2),
            ),
        ),
    )
    with pytest.raises(RecordValidationError, match="earlier \\(gemeindewahl-2013\\)"):
        validate_council_seats_against_elections(council, (wrong_earlier,))


def test_council_as_of_freshness_threshold() -> None:
    council = parse_council_config(
        _valid_council_raw(), Path("council.toml"), party_registry=load_party_registry()
    )
    assert find_stale_or_past_records(None, council, today=date(2027, 4, 24)) == ()
    findings = find_stale_or_past_records(None, council, today=date(2027, 4, 25))
    assert len(findings) == 1
    assert "121 days old" in findings[0].format_line()
    assert "https://council.example.invalid/members" in findings[0].format_line()


def test_seat_comparison_names_missing_party_key_on_same_group_name(helpers: Any) -> None:
    reg = load_party_registry()
    council = parse_council_config(_valid_council_raw(), Path("council.toml"), party_registry=reg)
    el = copy.replace(
        helpers.make_election(
            "gemeindewahl-2023",
            kind="municipal_council",
            election_date=date(2023, 5, 14),
        ),
        seats=SeatsRow(
            total=5,
            majority=3,
            groups=(
                SeatGroupRow(name="CDU", party_key="cdu", seats=2, direct_seats=2),
                SeatGroupRow(name="SPD", party_key="spd", seats=2, direct_seats=1),
                SeatGroupRow(
                    name="Bürgerliste",
                    party_key="buergerliste-test",
                    seats=1,
                    direct_seats=0,
                ),
            ),
        ),
    )
    with pytest.raises(RecordValidationError) as exc_info:
        validate_council_seats_against_elections(council, (el,))
    msg = str(exc_info.value)
    assert "council.toml" in msg
    assert "Bürgerliste" in msg
    assert "party" in msg
    assert "buergerliste-test" in msg
    assert "only in council" not in msg


def test_profile_url_accepts_explicit_default_port() -> None:
    reg = load_party_registry()
    raw = copy.deepcopy(_valid_council_raw())
    raw["member"][0]["profile_url"] = "https://council.example.invalid:443/person/1"
    cfg = parse_council_config(raw, Path("council.toml"), party_registry=reg)
    assert cfg.members[0].profile_url == "https://council.example.invalid:443/person/1"

    raw_http = copy.deepcopy(_valid_council_raw())
    raw_http["source_url"] = "http://council.example.invalid/members"
    for member in raw_http["member"]:
        if "profile_url" in member:
            member["profile_url"] = member["profile_url"].replace("https://", "http://")
    raw_http["member"][0]["profile_url"] = "http://council.example.invalid:80/person/1"
    cfg_http = parse_council_config(raw_http, Path("council.toml"), party_registry=reg)
    assert cfg_http.members[0].profile_url == "http://council.example.invalid:80/person/1"
