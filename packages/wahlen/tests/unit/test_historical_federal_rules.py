"""Unit tests for historical federal election rules (1980-1998).

Covers state-scoped alliance resolution (CDU/CSU -> cdu in SH, csu in Bavaria,
cdu-csu for nationwide Germany reference), date-scoped alias rules (DIE GRAUEN
1990 vs 2009, FRAUEN 1987/1990 vs 2002), duplicate polling-district number
disambiguation by (number, entitled), municipality-only total+postal
aggregation, historical reference scope notes, and contest-scoped gaps.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from malenter.instance import AreaConfig, InstanceConfigError
from wahlen.answers import get_election, get_history
from wahlen.instance import _parse_gaps_toml
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    GapDef,
    OptionRow,
    ReleaseMeta,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import (
    AliasRule,
    build_party_registry,
    load_national_parties,
    load_party_registry,
)
from wahlen.places import PlaceAssignmentError, parse_places_config, resolve_election_places
from wahlen.prepare import prepare_wahlen_data
from wahlen.references import (
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
    load_reference_registry,
)
from wahlen.references_compare import prepare_reference

pytestmark = pytest.mark.unit


def _src(source_id: str) -> SourceMeta:
    return SourceMeta(
        id=source_id,
        title=f"Source {source_id}",
        publisher="Test",
        official_url="https://example.invalid/file.zip",
        sha256="a" * 64,
        retrieved_on=date(2026, 12, 25),
        licence="dl-de/by-2-0",
        channel="official",
        role="primary",
    )


def _federal_1980_election(*, ars: str, slug: str = "bundestagswahl-1980") -> ElectionInput:
    """Synthetic municipality-only election with combined CDU/CSU column and total+postal rows."""
    opts = (
        OptionRow(1, "list", "CDU/CSU", "CDU/CSU", "CDU/CSU"),
        OptionRow(2, "list", "SPD", "SPD", "SPD"),
    )
    contest = ContestRow("second_vote", 1, opts)
    total_row = UnitRow(
        area_key=ars,
        kind="total",
        postal_mode="excluded",
        number="",
        printed_name="Gemeinde",
        source_ref="file.csv:2",
        contests=(
            UnitContestRow(
                "second_vote",
                1,
                TurnoutRow(entitled=1000, voters=700, invalid=10, valid=690),
                (VoteRow(1, 390), VoteRow(2, 300)),
            ),
        ),
    )
    postal_row = UnitRow(
        area_key=ars,
        kind="postal",
        postal_mode="separate",
        number="",
        printed_name="Briefwahl",
        source_ref="file.csv:3",
        contests=(
            UnitContestRow(
                "second_vote",
                1,
                TurnoutRow(entitled=0, voters=100, invalid=0, valid=100),
                (VoteRow(1, 60), VoteRow(2, 40)),
            ),
        ),
    )
    ref_reg = load_reference_registry()
    ref_in = ReferenceTotalInput(
        area=ref_reg.country,
        election_kind="federal",
        election_date=date(1980, 10, 5),
        round=1,
        source_key="bwl-1980",
        sha256="a" * 64,
        result_status="final",
        contests=(
            ReferenceContestInput(
                contest_kind="second_vote",
                contest_position=1,
                bases=(
                    ReferenceBasisInput(
                        basis="all",
                        districts=100,
                        entitled=10000,
                        entitled_with_card=None,
                        voters=8000,
                        voters_with_card=None,
                        invalid=100,
                        valid=7900,
                        options=(
                            ReferenceOptionInput(1, "CDU/CSU", "CDU/CSU", "list", 3555),
                            ReferenceOptionInput(2, "SPD", "SPD", "list", 4345),
                        ),
                    ),
                ),
            ),
        ),
    )
    return ElectionInput(
        slug=slug,
        kind="federal",
        election_date=date(1980, 10, 5),
        round=1,
        title=BilingualText(de="Bundestagswahl 1980", en="Bundestag election 1980"),
        result_status="final",
        contests=(contest,),
        units=(),
        printed_totals=(total_row, postal_row),
        notes=(),
        sources=(_src("bwl-1980"),),
        references=(ref_in,),
    )


def test_cdu_csu_resolves_by_state_and_stays_alliance_for_germany() -> None:
    """CDU/CSU resolves to cdu in SH, csu in Bavaria, and cdu-csu for Germany comparison."""
    reg = load_party_registry()
    opt = OptionRow(1, "list", "CDU/CSU", "CDU/CSU", "CDU/CSU")
    assert reg.for_election("federal", state_prefix="01").lookup(opt) == "cdu"
    assert reg.for_election("federal", state_prefix="09").lookup(opt) == "csu"
    assert reg.for_election("federal", state_prefix=None).lookup(opt) == "cdu-csu"

    # Full prepare + answers for an invented Bavarian municipality ("091620000000"):
    bavaria_area = AreaConfig(ars="091620000000", name="Musterstadt", level="municipality")
    el = _federal_1980_election(ars=bavaria_area.ars)
    places = parse_places_config({"place": []}, Path("places.toml"))
    prepared = prepare_wahlen_data(
        release=ReleaseMeta(
            label="v-test", released_at="2026-12-29T00:00:00Z", licence="CC-BY-4.0"
        ),
        area=bavaria_area,
        elections=(el,),
        places_config=places,
        party_registry=reg,
    )
    detail = get_election(prepared, bavaria_area.ars, el.slug)

    # Municipality-only total + postal aggregated cleanly to basis="all" (entitled=1000, voters=800, valid=790).
    result_c = detail["result"][0]
    assert result_c["turnout"]["basis"] == "all"
    assert result_c["turnout"]["entitled"] == 1000
    assert result_c["turnout"]["voters"] == 800
    assert result_c["turnout"]["valid"] == 790
    assert detail["ballot_box_result"][0]["turnout"]["voters"] == 700

    # CDU/CSU resolved to CSU in Bavaria and compared against Germany's CDU/CSU alliance.
    csu_opt = next(o for o in result_c["options"] if o["party_key"] == "csu")
    assert csu_opt["votes"] == 450
    assert len(csu_opt["against"]) == 1
    assert csu_opt["against"][0]["area_key"] == "000000000000"
    assert csu_opt["against"][0]["name"] == "CDU/CSU"
    assert csu_opt["against"][0]["share_percent"] == 45.0
    assert csu_opt["against"][0]["points"] == 12.0

    # Germany reference carries both pre-reunification scope note and CDU/CSU alliance note.
    ref_reason = detail["references"][0]["reason"]
    assert ref_reason is not None
    assert "West German" in ref_reason["en"]
    assert "CDU/CSU" in ref_reason["en"]

    # Reference series for CSU contains the Germany CDU/CSU point.
    hist = get_history(prepared, bavaria_area.ars, "federal")
    ref_series = hist["reference_series"][0]["series"]
    csu_ref = next(s for s in ref_series if s["party"]["key"] == "csu")
    assert csu_ref["points"][0]["share_percent"] == 45.0
    assert csu_ref["points"][0]["printed_name"] == "CDU/CSU"


def test_date_scoped_alias_rules_separate_graue_and_frauen_parties() -> None:
    """DIE GRAUEN and FRAUEN/Frauen resolve to distinct party keys by election date."""
    reg = load_party_registry()
    opt_grauen = OptionRow(1, "list", "DIE GRAUEN", "DIE GRAUEN", "DIE GRAUEN")
    assert (
        reg.for_election("federal", election_date=date(1990, 12, 2)).lookup(opt_grauen) == "graue"
    )
    assert (
        reg.for_election("european", election_date=date(2009, 6, 7)).lookup(opt_grauen)
        == "die-grauen-generationspartei"
    )

    opt_frauen_upper = OptionRow(2, "list", "FRAUEN", "FRAUEN", "FRAUEN")
    opt_frauen_mixed = OptionRow(3, "list", "Frauen", "Frauen", "Frauen")
    assert (
        reg.for_election("federal", election_date=date(1987, 1, 25)).lookup(opt_frauen_upper)
        == "frauenpartei"
    )
    assert (
        reg.for_election("federal", election_date=date(1990, 12, 2)).lookup(opt_frauen_mixed)
        == "frauenpartei"
    )
    assert (
        reg.for_election("federal", election_date=date(2002, 9, 22)).lookup(opt_frauen_upper)
        == "die-frauen"
    )

    with pytest.raises(InstanceConfigError, match="overlapping alias rules"):
        build_party_registry(
            load_national_parties(),
            alias_rules=(
                AliasRule("DIE GRAUEN", "graue", None, date(2008, 6, 1)),
                AliasRule("DIE GRAUEN", "die-grauen-generationspartei", date(2008, 1, 1), None),
            ),
        )


def test_duplicate_district_number_disambiguated_by_entitled_match() -> None:
    """Explicit match=[{number, entitled}] resolves duplicate district numbers; bare numbers fail."""
    contest = ContestRow("second_vote", 1, (OptionRow(1, "list", "SPD", "SPD", "SPD"),))
    u1 = UnitRow(
        area_key="010550028028",
        kind="ballot_box",
        postal_mode="separate",
        number="100000",
        printed_name="Wahlbezirk 100000",
        source_ref="btw87.csv:10",
        contests=(
            UnitContestRow(
                "second_vote",
                1,
                TurnoutRow(entitled=273, voters=200, invalid=2, valid=198),
                (VoteRow(1, 198),),
            ),
        ),
    )
    u2 = UnitRow(
        area_key="010550028028",
        kind="ballot_box",
        postal_mode="separate",
        number="100000",
        printed_name="Wahlbezirk 100000",
        source_ref="btw87.csv:20",
        contests=(
            UnitContestRow(
                "second_vote",
                1,
                TurnoutRow(entitled=712, voters=500, invalid=5, valid=495),
                (VoteRow(1, 495),),
            ),
        ),
    )
    el = ElectionInput(
        slug="bundestagswahl-1987",
        kind="federal",
        election_date=date(1987, 1, 25),
        round=1,
        title=BilingualText(de="Bundestagswahl 1987", en="Bundestag election 1987"),
        result_status="final",
        contests=(contest,),
        units=(u1, u2),
        printed_totals=(),
        notes=(),
        sources=(_src("bwl-1987"),),
    )
    ev = {"de": "Plausibel.", "en": "Plausible."}
    good_cfg = parse_places_config(
        {
            "place": [
                {
                    "slug": "dorf-a",
                    "name": "Dorf A",
                    "units": [
                        {
                            "election": "bundestagswahl-1987",
                            "match": [{"number": "100000", "entitled": 273}],
                            "evidence": ev,
                        }
                    ],
                },
                {
                    "slug": "zentrum",
                    "name": "Zentrum",
                    "units": [
                        {
                            "election": "bundestagswahl-1987",
                            "match": [{"number": "100000", "entitled": 712}],
                            "evidence": ev,
                        }
                    ],
                },
            ]
        },
        Path("places.toml"),
    )
    res = resolve_election_places(el, good_cfg)
    assert [(p.place.slug, [u.source_ref for u in p.units]) for p in res.places] == [
        ("dorf-a", ["btw87.csv:10"]),
        ("zentrum", ["btw87.csv:20"]),
    ]

    # Bare number without match must fail on duplicate unit number.
    bad_cfg = parse_places_config(
        {
            "place": [
                {
                    "slug": "dorf-a",
                    "name": "Dorf A",
                    "units": [
                        {"election": "bundestagswahl-1987", "numbers": ["100000"], "evidence": ev}
                    ],
                },
            ]
        },
        Path("places.toml"),
    )
    with pytest.raises(PlaceAssignmentError, match="duplicate"):
        resolve_election_places(el, bad_cfg)


def test_historical_reference_scope_notes_by_period() -> None:
    """Reference scope notes attach for pre-1990-10-03 and 1990-12-02, not 1994+."""
    ref_reg = load_reference_registry()
    reg = load_party_registry()

    def _ref_for(el_date: date) -> ReferenceTotalInput:
        return ReferenceTotalInput(
            area=ref_reg.country,
            election_kind="federal",
            election_date=el_date,
            round=1,
            source_key="bwl",
            sha256="b" * 64,
            result_status="final",
            contests=(
                ReferenceContestInput(
                    "second_vote",
                    1,
                    (
                        ReferenceBasisInput(
                            "all",
                            10,
                            1000,
                            None,
                            800,
                            None,
                            10,
                            790,
                            (ReferenceOptionInput(1, "SPD", "SPD", "list", 790),),
                        ),
                    ),
                ),
            ),
        )

    r87 = prepare_reference(
        _ref_for(date(1987, 1, 25)),
        reg,
        scope_notes=ref_reg.scope_notes_for("000000000000", "federal", date(1987, 1, 25)),
    )
    assert r87.reason is not None and "ten West German states" in r87.reason.en

    r90 = prepare_reference(
        _ref_for(date(1990, 12, 2)),
        reg,
        scope_notes=ref_reg.scope_notes_for("000000000000", "federal", date(1990, 12, 2)),
    )
    assert r90.reason is not None and "separate five-percent thresholds" in r90.reason.en

    r94 = prepare_reference(
        _ref_for(date(1994, 10, 16)),
        reg,
        scope_notes=ref_reg.scope_notes_for("000000000000", "federal", date(1994, 10, 16)),
    )
    assert r94.reason is None


def test_contest_scoped_gap_breaks_only_missing_contest() -> None:
    """A first_vote gap in 1987 breaks first_vote series 1983->1990, not second_vote series."""
    reg = load_party_registry()
    area = AreaConfig(ars="010550028028", name="Malente", level="municipality")
    places = parse_places_config({"place": []}, Path("places.toml"))
    gap_note = BilingualText(de="1987 ohne Erststimmen.", en="1987 lacks first votes.")
    gap = GapDef(
        kind="federal",
        from_date=date(1987, 1, 25),
        to_date=date(1987, 1, 25),
        missing="votes",
        note=gap_note,
        contest="first_vote",
    )

    def _el(slug: str, d: date, *, has_first: bool, has_dkp_second: bool) -> ElectionInput:
        contests: list[ContestRow] = [
            ContestRow(
                "second_vote",
                1,
                (
                    OptionRow(1, "list", "SPD", "SPD", "SPD"),
                    OptionRow(2, "list", "DKP", "DKP", "DKP"),
                ),
            )
        ]
        u_contests: list[UnitContestRow] = [
            UnitContestRow(
                "second_vote",
                1,
                TurnoutRow(entitled=100, voters=80, invalid=0, valid=80),
                (VoteRow(1, 70 if has_dkp_second else 80), VoteRow(2, 10 if has_dkp_second else 0)),
            )
        ]
        if has_first:
            contests.append(
                ContestRow(
                    "first_vote",
                    2,
                    (OptionRow(1, "candidate", "SPD", "SPD", "SPD"),),
                )
            )
            u_contests.append(
                UnitContestRow(
                    "first_vote",
                    2,
                    TurnoutRow(entitled=100, voters=80, invalid=0, valid=80),
                    (VoteRow(1, 80),),
                )
            )
        return ElectionInput(
            slug=slug,
            kind="federal",
            election_date=d,
            round=1,
            title=BilingualText(de=slug, en=slug),
            result_status="final",
            contests=tuple(contests),
            units=(),
            printed_totals=(
                UnitRow(
                    area_key=area.ars,
                    kind="total",
                    postal_mode="included",
                    number="",
                    printed_name="Total",
                    source_ref=f"{slug}.csv:2",
                    contests=tuple(u_contests),
                ),
            ),
            sources=(_src(slug),),
            notes=(),
        )

    prepared = prepare_wahlen_data(
        release=ReleaseMeta(
            label="v-test", released_at="2026-12-29T00:00:00Z", licence="CC-BY-4.0"
        ),
        area=area,
        elections=(
            _el("btw-1983", date(1983, 3, 6), has_first=True, has_dkp_second=True),
            _el("btw-1987", date(1987, 1, 25), has_first=False, has_dkp_second=False),
            _el("btw-1990", date(1990, 12, 2), has_first=True, has_dkp_second=True),
        ),
        places_config=places,
        party_registry=reg,
        gaps=(gap,),
    )
    series = get_history(prepared, area.ars, "federal")["series"]

    spd_first = next(
        s for s in series if s["party"]["key"] == "spd" and s["contest"] == "first_vote"
    )
    assert spd_first["points"][1]["joined"] is False
    assert spd_first["points"][1]["break_reason"] == gap_note.to_dict()

    # DKP stood in 1983 and 1990 second_vote (0 in 1987): must NOT get the 1987 first_vote gap note.
    dkp_second = next(
        s for s in series if s["party"]["key"] == "dkp" and s["contest"] == "second_vote"
    )
    assert dkp_second["points"][1]["joined"] is False
    assert dkp_second["points"][1]["break_reason"] != gap_note.to_dict()


def test_parse_gaps_optional_contest_field(tmp_path: Path) -> None:
    """gaps.toml accepts optional contest='first_vote' and rejects unknown contest kinds."""
    p = tmp_path / "gaps.toml"
    p.write_text(
        '[[gap]]\nkind = "federal"\nfrom = 1987-01-25\nto = 1987-01-25\n'
        'missing = "votes"\ncontest = "first_vote"\n'
        'note = { de = "DE", en = "EN" }\n',
        encoding="utf-8",
    )
    gaps = _parse_gaps_toml(p)
    assert len(gaps) == 1
    assert gaps[0].contest == "first_vote"
    assert gaps[0].to_dict()["contest"] == "first_vote"
