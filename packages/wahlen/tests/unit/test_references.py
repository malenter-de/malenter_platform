"""Unit tests for reference areas, alliances, official totals check, and rounding."""

from __future__ import annotations

from datetime import date

import pytest

from wahlen.checks import AcceptedCheck, CheckFailureError, run_election_checks
from wahlen.checks_reference import evaluate_reference_official_totals
from wahlen.math_rules import round_diff_percent
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    OptionRow,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import PartyAlliance, PartyIdentity, build_party_registry, load_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig
from wahlen.references import (
    OfficialExpectedTotal,
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
    load_official_national_totals,
    load_reference_registry,
)
from wahlen.references_compare import prepare_reference

pytestmark = pytest.mark.unit


def _sample_ref_input(
    *,
    area_key: str = "900000000000",
    election_date: date = date(2025, 2, 23),
    a_votes: int | None = 100,
    b_votes: int | None = 80,
    c_votes: int | None = 20,
    valid: int | None = 200,
) -> ReferenceTotalInput:
    area = ReferenceAreaDef(
        level="country",
        key=area_key,
        name=BilingualText(de="Testland", en="Testland"),
    )
    opts = (
        ReferenceOptionInput(1, "Partei A", "A", "list", a_votes),
        ReferenceOptionInput(2, "Partei B", "B", "list", b_votes),
        ReferenceOptionInput(3, "Partei C", "C", "list", c_votes),
    )
    basis_all = ReferenceBasisInput(
        basis="all",
        districts=4,
        entitled=300,
        entitled_with_card=50,
        voters=210,
        voters_with_card=60,
        invalid=10,
        valid=valid,
        options=opts,
    )
    basis_bb = ReferenceBasisInput(
        basis="ballot_box",
        districts=2,
        entitled=300,
        entitled_with_card=50,
        voters=160,
        voters_with_card=10,
        invalid=10,
        valid=150,
        options=(
            ReferenceOptionInput(1, "Partei A", "A", "list", 70),
            ReferenceOptionInput(2, "Partei B", "B", "list", 60),
            ReferenceOptionInput(3, "Partei C", "C", "list", 20),
        ),
    )
    return ReferenceTotalInput(
        area=area,
        election_kind="federal",
        election_date=election_date,
        round=1,
        source_key="ref-src",
        sha256="a" * 64,
        result_status="final",
        contests=(ReferenceContestInput("second_vote", 2, (basis_all, basis_bb)),),
    )


def test_reference_registry_rules_and_second_municipality_without_config() -> None:
    """Package data maps election kinds and derives states from municipality ARS."""
    reg = load_reference_registry()
    assert reg.country.level == "country"
    assert len(reg.country.key) == 12
    assert len(reg.states_by_prefix) == 16

    # Two arbitrary municipalities in different states get references without instance config.
    area1, reason1 = reg.expected_for("federal", "010550028028")
    area2, reason2 = reg.expected_for("european", "091620000000")
    assert area1 == reg.country and reason1 is None
    assert area2 == reg.country and reason2 is None

    st1, st_reason1 = reg.expected_for("state", "010550028028")
    st2, st_reason2 = reg.expected_for("state", "091620000000")
    assert st1 is not None and st2 is not None and st1.key != st2.key
    assert st_reason1 is not None and st_reason2 is not None

    local_area, local_reason = reg.expected_for("municipal_council", "010550028028")
    assert local_area is None
    assert local_reason is not None
    assert (
        local_reason.de
        == "Für eine Gemeindewahl gibt es kein Ergebnis für ganz Deutschland: Jede Gemeinde wählt ihre eigene Vertretung."
    )


def test_alliance_combines_only_when_two_members_stand_and_preserves_null() -> None:
    """Alliance sums once when >= 2 members stand; single-member state keeps party alone; null stays null."""
    p_a = PartyIdentity("partei-a", "A", "Partei A", "party", ("A",))
    p_b = PartyIdentity("partei-b", "B", "Partei B", "party", ("B",))
    p_c = PartyIdentity("partei-c", "C", "Partei C", "party", ("C",))
    al = PartyAlliance(
        key="a-b",
        printed_short="A/B",
        name="Partei A / Partei B",
        members=("partei-a", "partei-b"),
        reason=BilingualText(de="A und B zusammen.", en="A and B together."),
    )
    reg = build_party_registry([p_a, p_b, p_c], alliances=[al])

    # Both members > 0 -> summed once into alliance
    prepared = prepare_reference(_sample_ref_input(a_votes=100, b_votes=80, c_votes=20), reg)
    opts = prepared.result_contests[0].options
    assert len(opts) == 2
    assert opts[0].party_key is None
    assert opts[0].alliance_key == "a-b"
    assert opts[0].printed_short == "A/B"
    assert opts[0].votes == 180
    assert opts[0].share_percent == 90.0
    assert prepared.result_contests[0].by_lookup_party["partei-a"] is opts[0]
    assert prepared.result_contests[0].by_lookup_party["partei-b"] is opts[0]

    # Only one member stands (e.g., single-state slice where B has 0) -> no alliance
    single_state = prepare_reference(
        _sample_ref_input(a_votes=100, b_votes=0, c_votes=20, valid=120), reg
    )
    s_opts = single_state.result_contests[0].options
    assert [o.party_key for o in s_opts] == ["partei-a", "partei-c"]
    assert all(o.alliance_key is None for o in s_opts)

    # Missing figure on one alliance member -> alliance total is None, never smaller
    missing_member = prepare_reference(
        _sample_ref_input(a_votes=100, b_votes=None, c_votes=20, valid=200), reg
    )
    m_al = next(o for o in missing_member.result_contests[0].options if o.alliance_key == "a-b")
    assert m_al.votes is None
    assert m_al.share_percent is None


def test_national_party_registry_declares_alliance_and_official_totals_cover_ten_elections() -> (
    None
):
    """National package data declares alliances and official totals (10 compared; 2009 absent)."""
    reg = load_party_registry()
    assert len(reg.alliances_by_key) >= 1
    official = load_official_national_totals()
    assert len(official) == 10
    # European 2009 intentionally has no official total entry -> yields not_compared
    country_key = load_reference_registry().country.key
    assert (country_key, "european", 2009) not in official


def test_reference_official_total_check_pass_fail_accepted_and_not_compared() -> None:
    """Official total cross-check passes, blocks on mismatch unless accepted, and marks missing as not_compared."""
    ref = _sample_ref_input()
    expected_ok = {
        ("900000000000", "federal", 2025): OfficialExpectedTotal(
            area_key="900000000000",
            election_kind="federal",
            year=2025,
            contest_kind="second_vote",
            official_url="https://example.invalid/official",
            entitled=300,
            voters=210,
            invalid=10,
            valid=200,
            votes_by_party={"partei-a": 100, "partei-b": 80, "partei-c": 20},
        )
    }
    p_a = PartyIdentity("partei-a", "A", "Partei A", "party", ("A",))
    p_b = PartyIdentity("partei-b", "B", "Partei B", "party", ("B",))
    p_c = PartyIdentity("partei-c", "C", "Partei C", "party", ("C",))
    reg = build_party_registry([p_a, p_b, p_c])
    ok_out = evaluate_reference_official_totals(
        (ref,), party_registry=reg, official_totals=expected_ok
    )
    assert ok_out is not None and ok_out.passed is True and ok_out.status == "passed"

    nc_out = evaluate_reference_official_totals((ref,), party_registry=reg, official_totals={})
    assert nc_out is not None and nc_out.passed is None and nc_out.status == "not_compared"
    assert nc_out.reason is not None

    expected_bad = {
        ("900000000000", "federal", 2025): OfficialExpectedTotal(
            area_key="900000000000",
            election_kind="federal",
            year=2025,
            contest_kind="second_vote",
            official_url="https://example.invalid/official",
            entitled=300,
            voters=210,
            invalid=10,
            valid=200,
            votes_by_party={"partei-a": 101, "partei-b": 79, "partei-c": 20},
        )
    }
    election = ElectionInput(
        slug="test-2025",
        kind="federal",
        election_date=date(2025, 2, 23),
        round=1,
        title=BilingualText(de="Test 2025", en="Test 2025"),
        result_status="final",
        contests=(
            ContestRow(
                "second_vote",
                2,
                (
                    OptionRow(1, "list", "Partei A", "A", "A"),
                    OptionRow(2, "list", "Partei C", "C", "C"),
                ),
            ),
        ),
        units=(
            UnitRow(
                area_key="910010001001",
                number="001",
                printed_name=None,
                kind="ballot_box",
                postal_mode="included",
                source_ref="line 2",
                contests=(
                    UnitContestRow(
                        "second_vote",
                        2,
                        TurnoutRow(entitled=100, voters=60, invalid=0, valid=60),
                        (VoteRow(1, 40), VoteRow(2, 20)),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(
            SourceMeta(
                id="ref-src",
                publisher="Test",
                title="Test",
                official_url="https://example.invalid/ref",
                sha256="a" * 64,
                retrieved_on=date(2026, 1, 1),
                licence="CC-BY-4.0",
                channel="official",
                role="primary",
            ),
        ),
        references=(ref,),
    )
    places_cfg = PlacesConfig(
        places=(
            PlaceDef(
                slug="ort",
                name="Ort",
                periods=(
                    PlacePeriod(
                        from_date=date(2020, 1, 1),
                        to_date=None,
                        numbers=("001",),
                        evidence=BilingualText(de="Test", en="Test"),
                        comparable_with_next=True,
                        break_reason=None,
                    ),
                ),
            ),
        ),
        unresolved=(),
    )
    with pytest.raises(CheckFailureError, match="reference_official_total"):
        run_election_checks(
            election,
            places_config=places_cfg,
            party_registry=reg,
            official_totals=expected_bad,
        )
    accepted = (
        AcceptedCheck(
            election="test-2025",
            check="reference_official_total",
            reason=BilingualText(de="Bekannter Unterschied.", en="Known difference."),
        ),
    )
    checks = run_election_checks(
        election,
        places_config=places_cfg,
        party_registry=reg,
        accepted_checks=accepted,
        official_totals=expected_bad,
    )
    ref_chk = next(c for c in checks if c.name == "reference_official_total")
    assert ref_chk.passed is False and ref_chk.status == "failed" and ref_chk.reason is not None


def test_points_rounding_ties_half_up_and_from_exact_counts() -> None:
    """Percentage-point differences round half up away from zero from exact counts (never pre-rounded)."""
    # Exact tie +0.05 pp -> +0.1 (away from zero)
    assert round_diff_percent(1001, 2000, 1000, 2000) == 0.1
    # Exact tie -0.05 pp -> -0.1 (away from zero)
    assert round_diff_percent(1000, 2000, 1001, 2000) == -0.1
    # Normalise -0.0 to 0.0
    assert str(round_diff_percent(1000, 100000, 1001, 100000)) == "0.0"
    # Pre-rounded shares would give 10.1 - 10.0 = 0.1, but exact diff is 10.06 - 10.04 = 0.02 -> 0.0!
    assert round_diff_percent(1006, 10000, 1004, 10000) == 0.0


@pytest.mark.parametrize(
    ("field_name", "override"),
    [
        ("entitled", 301),
        ("voters", 211),
        ("invalid", 11),
        ("valid", 201),
    ],
)
def test_reference_official_total_check_catches_every_turnout_field_mismatch(
    field_name: str,
    override: int,
) -> None:
    """Every turnout field (entitled, voters, invalid, valid) fails the official-total check."""
    ref = _sample_ref_input()
    kwargs = {
        "area_key": "900000000000",
        "election_kind": "federal",
        "year": 2025,
        "contest_kind": "second_vote",
        "official_url": "https://example.invalid/official",
        "entitled": 300,
        "voters": 210,
        "invalid": 10,
        "valid": 200,
        "votes_by_party": {"partei-a": 100, "partei-b": 80, "partei-c": 20},
    }
    kwargs[field_name] = override
    p_a = PartyIdentity("partei-a", "A", "Partei A", "party", ("A",))
    p_b = PartyIdentity("partei-b", "B", "Partei B", "party", ("B",))
    p_c = PartyIdentity("partei-c", "C", "Partei C", "party", ("C",))
    reg = build_party_registry([p_a, p_b, p_c])
    expected = {("900000000000", "federal", 2025): OfficialExpectedTotal(**kwargs)}  # type: ignore[arg-type]
    outcome = evaluate_reference_official_totals(
        (ref,), party_registry=reg, official_totals=expected
    )
    assert outcome is not None
    assert outcome.passed is False
    assert outcome.status == "failed"
    assert outcome.note is not None and f"{field_name}: got" in outcome.note


def test_place_counted_with_other_refuses_comparison_against_municipality_and_country() -> None:
    """A place counted with another ballot box refuses comparison against both municipality and country."""
    from malenter.instance import AreaConfig
    from wahlen.answers import get_election, prepare_wahlen_data
    from wahlen.math_rules import REASON_COUNTED_WITH_OTHER
    from wahlen.model import NoteRow, ReleaseMeta

    p_a = PartyIdentity("partei-a", "A", "Partei A", "party", ("A",))
    p_b = PartyIdentity("partei-b", "B", "Partei B", "party", ("B",))
    p_c = PartyIdentity("partei-c", "C", "Partei C", "party", ("C",))
    reg = build_party_registry([p_a, p_b, p_c])
    ref = _sample_ref_input(a_votes=100, b_votes=80, c_votes=20, valid=200)
    election = ElectionInput(
        slug="test-2025",
        kind="federal",
        election_date=date(2025, 2, 23),
        round=1,
        title=BilingualText(de="Test 2025", en="Test 2025"),
        result_status="final",
        contests=(
            ContestRow(
                "second_vote",
                2,
                (
                    OptionRow(1, "list", "Partei A", "A", "A"),
                    OptionRow(2, "list", "Partei B", "B", "B"),
                ),
            ),
        ),
        units=(
            UnitRow(
                area_key="910010001001",
                number="001",
                printed_name=None,
                kind="ballot_box",
                postal_mode="separate",
                source_ref="line 2",
                contests=(
                    UnitContestRow(
                        "second_vote",
                        2,
                        TurnoutRow(entitled=100, voters=60, invalid=0, valid=60),
                        (VoteRow(1, 40), VoteRow(2, 20)),
                    ),
                ),
            ),
            UnitRow(
                area_key="910010001001",
                number="901",
                printed_name=None,
                kind="postal",
                postal_mode="separate",
                source_ref="line 3",
                contests=(
                    UnitContestRow(
                        "second_vote",
                        2,
                        TurnoutRow(entitled=0, voters=40, invalid=0, valid=40),
                        (VoteRow(1, 20), VoteRow(2, 20)),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(
            NoteRow(
                code="merged_ballot_box",
                message="Unit 001 counted together with another district.",
                source_ref="line 2",
            ),
        ),
        sources=(
            SourceMeta(
                id="ref-src",
                publisher="Test",
                title="Test",
                official_url="https://example.invalid/ref",
                sha256="a" * 64,
                retrieved_on=date(2026, 1, 1),
                licence="CC-BY-4.0",
                channel="official",
                role="primary",
            ),
        ),
        references=(ref,),
    )
    places_cfg = PlacesConfig(
        places=(
            PlaceDef(
                slug="ort",
                name="Ort",
                periods=(
                    PlacePeriod(
                        from_date=date(2020, 1, 1),
                        to_date=None,
                        numbers=("001",),
                        evidence=BilingualText(de="Bezirk 001.", en="District 001."),
                        comparable_with_next=True,
                        break_reason=None,
                    ),
                ),
            ),
        ),
        unresolved=(),
    )
    data = prepare_wahlen_data(
        release=ReleaseMeta(
            label="2026-01-01.1",
            released_at="2026-01-01T00:00:00Z",
            licence="CC-BY-4.0",
        ),
        area=AreaConfig(ars="910010001001", name="Testdorf", level="municipality"),
        elections=(election,),
        places_config=places_cfg,
        party_registry=reg,
        official_totals={},
    )
    detail = get_election(data, "910010001001", "test-2025")
    place_entry = detail["places"][0]
    for opt in place_entry["contests"][0]["options"]:
        against_by_area = {a["area_key"]: a for a in opt["against"]}
        assert set(against_by_area) == {"910010001001", "900000000000"}
        for key in ("910010001001", "900000000000"):
            entry = against_by_area[key]
            assert entry["points"] is None
            assert entry["share_percent"] is None
            assert entry["reason"] == REASON_COUNTED_WITH_OTHER.to_dict()
