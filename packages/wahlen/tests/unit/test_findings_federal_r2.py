"""Regression tests for the six findings of ``findings-federal.md`` and ``Gap.contest``."""

from __future__ import annotations

import tomllib
from datetime import date
from pathlib import Path

import pytest

from malenter.freeze import ContractValidator
from malenter.instance import AreaConfig, InstanceConfigError
from wahlen.answers import get_election, get_elections
from wahlen.instance import _parse_gaps_toml
from wahlen.math_rules import gap_covering
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    GapDef,
    NoteRow,
    OptionRow,
    ReleaseMeta,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import build_party_registry, load_national_parties, load_party_registry
from wahlen.places import PlacesConfig, parse_places_config
from wahlen.prepare import prepare_wahlen_data
from wahlen.references import (
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
)

pytestmark = pytest.mark.unit

_RELEASE = ReleaseMeta("2026-12-29.1", "2026-12-29T00:00:00Z", "CC-BY-4.0")
_AREA = AreaConfig(ars="099990001001", name="Musterdorf", level="municipality")
_GERMANY = ReferenceAreaDef(
    level="country",
    key="000000000000",
    name=BilingualText(de="Deutschland", en="Germany"),
    prefix=None,
)


def _src(source_id: str) -> SourceMeta:
    return SourceMeta(
        id=source_id,
        title=f"Source {source_id}",
        publisher="Test Returning Officer",
        official_url="https://example.invalid/file.zip",
        sha256="a" * 64,
        retrieved_on=date(2026, 12, 25),
        licence="dl-de/by-2-0",
        channel="official",
        role="primary",
    )


def _one_place() -> PlacesConfig:
    return parse_places_config(
        {
            "place": [
                {
                    "slug": "ort-a",
                    "name": "Ort A",
                    "units": [
                        {
                            "elections": {"from": date(1980, 1, 1)},
                            "numbers": ["1"],
                            "evidence": {"de": "Test.", "en": "Test."},
                        }
                    ],
                }
            ]
        },
        Path("places.toml"),
    )


def _uc(
    ck: str,
    pos: int,
    entitled: int,
    voters: int,
    votes: tuple[tuple[int, int], ...],
    *,
    invalid: int = 0,
    valid: int | None = None,
) -> UnitContestRow:
    eff_valid = voters - invalid if valid is None else valid
    return UnitContestRow(
        ck,  # type: ignore[arg-type]
        pos,
        TurnoutRow(entitled=entitled, voters=voters, invalid=invalid, valid=eff_valid),
        tuple(VoteRow(p, v) for p, v in votes),
    )


# --- Finding 1: reference ballots + invalid != voters becomes a note in reference.reason ---


def test_reference_ballots_voters_mismatch_is_named_in_reason_without_changing_figures() -> None:
    """Finding 1: rows where invalid + valid != voters appear in references[].reason unchanged."""
    contest = ContestRow("second_vote", 2, (OptionRow(1, "list", "SPD", "SPD", "SPD"),))
    ref_in = ReferenceTotalInput(
        area=_GERMANY,
        election_kind="federal",
        election_date=date(1980, 10, 5),
        round=1,
        source_key="bwl-1980",
        sha256="a" * 64,
        result_status="final",
        contests=(
            ReferenceContestInput(
                "second_vote",
                2,
                (
                    ReferenceBasisInput(
                        "all",
                        2,
                        1000,
                        100,
                        800,
                        80,
                        10,
                        710,
                        (ReferenceOptionInput(1, "SPD", "SPD", "list", 710),),
                    ),
                ),
            ),
        ),
        notes=(
            NoteRow(
                "ballots_voters_mismatch",
                "Invalid (5) + valid (325) = 330 differs from voters (400) by -70 (second_vote)",
                "btw80.csv:line 10",
                amount=-70,
                contest="second_vote",
            ),
            NoteRow(
                "ballots_voters_mismatch",
                "Invalid (5) + valid (385) = 390 differs from voters (400) by -10 (second_vote)",
                "btw80.csv:line 11",
                amount=-10,
                contest="second_vote",
            ),
        ),
    )
    el = ElectionInput(
        slug="bundestagswahl-1980",
        kind="federal",
        election_date=date(1980, 10, 5),
        round=1,
        title=BilingualText(de="Bundestagswahl 1980", en="Federal election 1980"),
        result_status="final",
        contests=(contest,),
        units=(),
        printed_totals=(
            UnitRow(
                _AREA.ars,
                "",
                None,
                "total",
                "included",
                "btw80:2",
                (_uc("second_vote", 2, 100, 80, ((1, 79),), invalid=1),),
            ),
        ),
        notes=(),
        sources=(_src("bwl-1980"),),
        references=(ref_in,),
    )
    prepared = prepare_wahlen_data(
        release=_RELEASE,
        area=_AREA,
        elections=(el,),
        places_config=_one_place(),
        party_registry=load_party_registry(),
    )
    ref = get_election(prepared, _AREA.ars, "bundestagswahl-1980")["references"][0]
    assert ref["result"][0]["turnout"]["voters"] == 800
    assert ref["result"][0]["turnout"]["invalid"] == 10
    assert ref["result"][0]["turnout"]["valid"] == 710
    assert ref["reason"] is not None
    assert "80" in ref["reason"]["de"] and "2" in ref["reason"]["de"]
    assert "80" in ref["reason"]["en"] and "2" in ref["reason"]["en"]


# --- Finding 2: party-less list with printed zero column carries gone[].reason ---


def test_partyless_list_with_printed_zero_column_carries_gone_reason() -> None:
    """Finding 2: a no_party list printed with 0 votes in the current file gets gone[].reason."""
    reg = build_party_registry(load_national_parties(), unaligned_labels=frozenset({"Dorfliste"}))
    opts = (
        OptionRow(1, "list", "SPD", "SPD", "SPD"),
        OptionRow(2, "list", "Dorfliste", "Dorfliste", "Dorfliste"),
    )
    c = ContestRow("single", 1, opts)
    e18 = ElectionInput(
        "gemeindewahl-2018",
        "municipal_council",
        date(2018, 5, 6),
        1,
        BilingualText("Gemeindewahl 2018", "Municipal election 2018"),
        "final",
        (c,),
        (
            UnitRow(
                _AREA.ars,
                "1",
                "Ort A",
                "ballot_box",
                "included",
                "gw18:2",
                (_uc("single", 1, 100, 60, ((1, 50), (2, 10))),),
            ),
        ),
        (),
        (),
        (_src("gw-2018"),),
    )
    e23 = ElectionInput(
        "gemeindewahl-2023",
        "municipal_council",
        date(2023, 5, 14),
        1,
        BilingualText("Gemeindewahl 2023", "Municipal election 2023"),
        "final",
        (c,),
        (
            UnitRow(
                _AREA.ars,
                "1",
                "Ort A",
                "ballot_box",
                "included",
                "gw23:2",
                (_uc("single", 1, 100, 60, ((1, 60), (2, 0))),),
            ),
        ),
        (),
        (),
        (_src("gw-2023"),),
    )
    prepared = prepare_wahlen_data(
        release=_RELEASE,
        area=_AREA,
        elections=(e18, e23),
        places_config=_one_place(),
        party_registry=reg,
    )
    gone = get_election(prepared, _AREA.ars, "gemeindewahl-2023")["result"][0]["findings"]["gone"]
    assert len(gone) == 1
    assert gone[0]["printed_name"] == "Dorfliste"
    assert gone[0]["party_key"] is None
    assert gone[0]["reason"] is not None
    assert "keine Stimmen" in gone[0]["reason"]["de"]
    assert "No votes" in gone[0]["reason"]["en"]


# --- Finding 3: municipality gap wins over place gap on municipality ballot_box_result ---


def test_municipality_gap_wins_over_place_gap_on_ballot_box_result() -> None:
    """Finding 3: ballot_box_result is the municipality's own, so a municipality gap wins."""
    place_gap_note = BilingualText(
        "Erststimmen nur für die Gemeinde.", "First votes for municipality only."
    )
    muni_gap_note = BilingualText(
        "Bundestagswahl 1987 ohne Erststimmen.", "1987 federal election has no first votes."
    )
    gaps = (
        GapDef(
            "federal",
            date(1983, 3, 6),
            date(1998, 9, 27),
            "districts",
            place_gap_note,
            "first_vote",
        ),
        GapDef(
            "federal", date(1987, 1, 25), date(1987, 1, 25), "votes", muni_gap_note, "first_vote"
        ),
    )
    c_sec = ContestRow("second_vote", 2, (OptionRow(1, "list", "SPD", "SPD", "SPD"),))
    c_fst = ContestRow("first_vote", 1, (OptionRow(1, "candidate", "SPD", "SPD", "SPD"),))
    bb_sec = UnitRow(
        _AREA.ars,
        "1",
        "Ort A",
        "ballot_box",
        "separate",
        "s:2",
        (_uc("second_vote", 2, 100, 70, ((1, 70),)),),
    )
    po_sec = UnitRow(
        _AREA.ars,
        "901",
        "Briefwahl",
        "postal",
        None,
        "s:3",
        (_uc("second_vote", 2, 0, 10, ((1, 10),)),),
    )
    e87 = ElectionInput(
        "bundestagswahl-1987",
        "federal",
        date(1987, 1, 25),
        1,
        BilingualText("Bundestagswahl 1987", "Federal election 1987"),
        "final",
        (c_sec,),
        (bb_sec, po_sec),
        (),
        (),
        (_src("bwl-1987"),),
    )
    e90 = ElectionInput(
        "bundestagswahl-1990",
        "federal",
        date(1990, 12, 2),
        1,
        BilingualText("Bundestagswahl 1990", "Federal election 1990"),
        "final",
        (c_fst, c_sec),
        (bb_sec, po_sec),
        (
            UnitRow(
                _AREA.ars,
                "",
                None,
                "total",
                "excluded",
                "e:2",
                (_uc("first_vote", 1, 100, 70, ((1, 70),)),),
            ),
            UnitRow(
                _AREA.ars,
                "",
                None,
                "postal",
                None,
                "e:3",
                (_uc("first_vote", 1, 0, 10, ((1, 10),)),),
            ),
        ),
        (),
        (_src("bwl-1990"),),
    )
    prepared = prepare_wahlen_data(
        release=_RELEASE,
        area=_AREA,
        elections=(e87, e90),
        places_config=_one_place(),
        party_registry=load_party_registry(),
        gaps=gaps,
    )
    det = get_election(prepared, _AREA.ars, "bundestagswahl-1990")
    res_first = next(c for c in det["result"] if c["kind"] == "first_vote")
    bb_first = next(c for c in det["ballot_box_result"] if c["kind"] == "first_vote")
    assert res_first["options"][0]["comparison"]["reason"] == muni_gap_note.to_dict()
    assert bb_first["options"][0]["comparison"]["reason"] == muni_gap_note.to_dict()


# --- Finding 4: KPD carries written evidence noting one label, possibly distinct parties ---


def test_kpd_entry_documents_single_label_caveat() -> None:
    """Finding 4: KPD keeps one key with a written sentence that the label is one and parties may differ."""
    data_path = (
        Path(__file__).resolve().parents[2] / "src" / "wahlen" / "data" / "national_parties.toml"
    )
    raw = tomllib.loads(data_path.read_text(encoding="utf-8"))
    kpd = next(p for p in raw["parties"] if p["key"] == "kpd")
    ev = kpd.get("evidence", "")
    assert isinstance(ev, str) and ev.strip()
    assert "1983" in ev and "1990" in ev
    assert "may not be" in ev.lower() or "distinct" in ev.lower()


# --- Finding 5: mixed-postal reference explains why split is impossible ---


def test_reference_mixed_postal_explains_why_ballot_box_split_is_unavailable() -> None:
    """Finding 5: municipality_level_mixed_postal explains the withheld split in reason & against[]."""
    c_fst = ContestRow("first_vote", 1, (OptionRow(1, "candidate", "SPD", "SPD", "SPD"),))
    ref_in = ReferenceTotalInput(
        area=_GERMANY,
        election_kind="federal",
        election_date=date(1990, 12, 2),
        round=1,
        source_key="bwl-1990",
        sha256="a" * 64,
        result_status="final",
        contests=(
            ReferenceContestInput(
                "first_vote",
                1,
                (
                    ReferenceBasisInput(
                        "all",
                        10,
                        1000,
                        100,
                        800,
                        80,
                        10,
                        790,
                        (ReferenceOptionInput(1, "SPD", "SPD", "candidate", 790),),
                    ),
                ),
            ),
        ),
        notes=(
            NoteRow(
                "municipality_level_mixed_postal",
                "Municipality-level first_vote table mixes postal-included and separate rows; ballot_box and postal totals omitted",
                "BTW90_Erststimmen_Gemeinden.csv",
                contest="first_vote",
            ),
        ),
    )
    el = ElectionInput(
        "bundestagswahl-1990",
        "federal",
        date(1990, 12, 2),
        1,
        BilingualText("Bundestagswahl 1990", "Federal election 1990"),
        "final",
        (c_fst,),
        (),
        (
            UnitRow(
                _AREA.ars,
                "",
                None,
                "total",
                "excluded",
                "e:2",
                (_uc("first_vote", 1, 100, 70, ((1, 70),)),),
            ),
            UnitRow(
                _AREA.ars,
                "",
                None,
                "postal",
                None,
                "e:3",
                (_uc("first_vote", 1, 0, 10, ((1, 10),)),),
            ),
        ),
        (),
        (_src("bwl-1990"),),
        references=(ref_in,),
    )
    prepared = prepare_wahlen_data(
        release=_RELEASE,
        area=_AREA,
        elections=(el,),
        places_config=_one_place(),
        party_registry=load_party_registry(),
    )
    det = get_election(prepared, _AREA.ars, "bundestagswahl-1990")
    bb_first = next(c for c in det["ballot_box_result"] if c["kind"] == "first_vote")
    ag_reason = bb_first["options"][0]["against"][0]["reason"]
    assert ag_reason is not None
    assert "mischt" in ag_reason["de"].lower() and "briefwahl" in ag_reason["de"].lower()
    assert "mixes" in ag_reason["en"].lower() and "postal" in ag_reason["en"].lower()
    assert "Unterschiedliche Zählgrundlage" not in ag_reason["de"]
    ref_reason = det["references"][0]["reason"]
    assert ref_reason is not None
    assert "mischt" in ref_reason["de"].lower() and "mixes" in ref_reason["en"].lower()


# --- Finding 6: missing unit tests for gap_covering contest filter and invalid gaps.toml contest ---


def test_gap_covering_respects_contest_filter() -> None:
    """Finding 6: gap_covering must not match a first_vote gap when queried for second_vote."""
    gap = GapDef(
        "federal",
        date(1987, 1, 25),
        date(1987, 1, 25),
        "votes",
        BilingualText("Keine Erststimmen.", "No first votes."),
        "first_vote",
    )
    assert gap_covering((gap,), "federal", date(1987, 1, 25), contest="first_vote") == gap
    assert gap_covering((gap,), "federal", date(1987, 1, 25), contest="second_vote") is None
    assert gap_covering((gap,), "federal", date(1987, 1, 25), contest=None) is None


def test_parse_gaps_rejects_unknown_contest_value(tmp_path: Path) -> None:
    """Finding 6: gaps.toml refuses an unknown contest kind with InstanceConfigError."""
    p = tmp_path / "gaps.toml"
    p.write_text(
        '[[gap]]\nkind = "federal"\nfrom = 1987-01-25\nto = 1987-01-25\n'
        'missing = "votes"\ncontest = "third_vote"\nnote = { de = "DE", en = "EN" }\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match="contest"):
        _parse_gaps_toml(p)


# --- Builder list: Gap gets additive contest field (null = all) ---


def test_gap_serializes_additive_contest_field_and_validates_contract(
    wahlen_validator: ContractValidator,
) -> None:
    """Gap carries additive contest ('first_vote' or null for all) in getElections."""
    gaps = (
        GapDef(
            "federal",
            date(1987, 1, 25),
            date(1987, 1, 25),
            "votes",
            BilingualText("Keine Erststimmen.", "No first votes."),
            "first_vote",
        ),
        GapDef(
            "federal",
            date(1972, 11, 19),
            date(1976, 10, 3),
            "everything",
            BilingualText("Nur PDF.", "PDF only."),
            None,
        ),
    )
    prepared = prepare_wahlen_data(
        release=_RELEASE,
        area=_AREA,
        elections=(),
        places_config=_one_place(),
        party_registry=load_party_registry(),
        gaps=gaps,
    )
    cat = get_elections(prepared, _AREA.ars)
    wahlen_validator.validate("getElections", "/test/getElections", cat)
    by_from = {g["from"]: g for g in cat["gaps"]}
    assert by_from["1972-11-19"]["contest"] is None
    assert by_from["1987-01-25"]["contest"] == "first_vote"
