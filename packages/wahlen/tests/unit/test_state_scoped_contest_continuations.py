"""Unit tests for state-scoped contest continuations and unjoined ballot-change breaks."""

from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path

import pytest

from malenter.instance import AreaConfig, FormerAreaKey, InstanceConfigError
from wahlen.answers import get_election, get_history, get_place, prepare_wahlen_data
from wahlen.contest_continuations import (
    ContestContinuation,
    ContestContinuationRegistry,
    build_contest_continuations,
    load_contest_continuations,
)
from wahlen.freeze import freeze_prepared_data
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    OptionRow,
    ReleaseMeta,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import PartyIdentity, build_party_registry
from wahlen.places import PlaceDef, PlacePeriod, PlacesConfig
from wahlen.references import (
    ElectionKindReferenceRule,
    ReferenceAreaDef,
    ReferenceRegistry,
)

pytestmark = pytest.mark.unit

OTHER_STATE_AREA = AreaConfig(ars="039990001001", name="Heidestadt", level="municipality")
OTHER_STATE_REF = ReferenceAreaDef(
    level="state",
    key="030000000000",
    name=BilingualText(de="Niedersachsen", en="Lower Saxony"),
    prefix="03",
)
COUNTRY_REF = ReferenceAreaDef(
    level="country",
    key="000000000000",
    name=BilingualText(de="Deutschland", en="Germany"),
)


def _registry():
    return build_party_registry(
        [
            PartyIdentity("alp", "ALP", "Alpha Partei", "party", ("ALP",)),
            PartyIdentity("blp", "BLP", "Beta Partei", "party", ("BLP",)),
        ]
    )


def _places_cfg() -> PlacesConfig:
    ev = BilingualText(de="Testbeleg", en="Test evidence")
    return PlacesConfig(
        places=(
            PlaceDef(
                "mitte",
                "Heidestadt-Mitte",
                (PlacePeriod(date(1985, 1, 1), None, ("001",), ev, True, None),),
            ),
        ),
        unresolved=(),
    )


def _ref_reg() -> ReferenceRegistry:
    return ReferenceRegistry(
        country=COUNTRY_REF,
        states_by_prefix={"03": OTHER_STATE_REF},
        rules_by_kind={"state": ElectionKindReferenceRule(level="state")},
    )


def _src(year: int) -> SourceMeta:
    return SourceMeta(
        id=f"src-ltw-{year}",
        title=f"Landtagswahl {year}",
        publisher="Landeswahlleitung",
        official_url=f"https://example.invalid/ltw-{year}",
        retrieved_on=date(2026, 1, 1),
        licence="CC BY 4.0",
        sha256="b" * 64,
        role="primary",
        channel="official",
    )


def _single_election(year: int, *, votes: tuple[int, int], area_key: str) -> ElectionInput:
    opts = (
        OptionRow(1, "list", "ALP", "ALP", "D1"),
        OptionRow(2, "list", "BLP", "BLP", "D2"),
    )
    return ElectionInput(
        slug=f"landtagswahl-{year}",
        kind="state",
        election_date=date(year, 3, 20),
        round=1,
        title=BilingualText(de=f"Landtagswahl {year}", en=f"State Election {year}"),
        result_status="final",
        contests=(ContestRow("single", 1, opts),),
        units=(
            UnitRow(
                area_key=area_key,
                number="001",
                printed_name="Heidestadt-Mitte",
                kind="ballot_box",
                postal_mode="included",
                source_ref="s:1",
                contests=(
                    UnitContestRow(
                        "single",
                        1,
                        TurnoutRow(entitled=200, voters=sum(votes), invalid=0, valid=sum(votes)),
                        (VoteRow(1, votes[0]), VoteRow(2, votes[1])),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(_src(year),),
    )


def _two_vote_election(year: int, *, votes: tuple[int, int], area_key: str) -> ElectionInput:
    f_opts = (
        OptionRow(1, "candidate", "ALP", "ALP", "D1"),
        OptionRow(2, "candidate", "BLP", "BLP", "D2"),
    )
    s_opts = (
        OptionRow(1, "list", "ALP", "ALP", "F1"),
        OptionRow(2, "list", "BLP", "BLP", "F2"),
    )
    return ElectionInput(
        slug=f"landtagswahl-{year}",
        kind="state",
        election_date=date(year, 3, 20),
        round=1,
        title=BilingualText(de=f"Landtagswahl {year}", en=f"State Election {year}"),
        result_status="final",
        contests=(ContestRow("first_vote", 1, f_opts), ContestRow("second_vote", 2, s_opts)),
        units=(
            UnitRow(
                area_key=area_key,
                number="001",
                printed_name="Heidestadt-Mitte",
                kind="ballot_box",
                postal_mode="included",
                source_ref="s:1",
                contests=(
                    UnitContestRow(
                        "first_vote",
                        1,
                        TurnoutRow(entitled=200, voters=sum(votes), invalid=0, valid=sum(votes)),
                        (VoteRow(1, votes[0]), VoteRow(2, votes[1])),
                    ),
                    UnitContestRow(
                        "second_vote",
                        2,
                        TurnoutRow(entitled=200, voters=sum(votes), invalid=0, valid=sum(votes)),
                        (VoteRow(1, votes[0]), VoteRow(2, votes[1])),
                    ),
                ),
            ),
        ),
        printed_totals=(),
        notes=(),
        sources=(_src(year),),
    )


def _prepare(
    elections: list[ElectionInput],
    *,
    area: AreaConfig = OTHER_STATE_AREA,
    cont_reg: ContestContinuationRegistry | None = None,
):
    return prepare_wahlen_data(
        release=ReleaseMeta("2026-01-01.1", "2026-01-01T00:00:00Z", "CC BY 4.0"),
        area=area,
        elections=elections,
        places_config=_places_cfg(),
        party_registry=_registry(),
        reference_registry=_ref_reg(),
        official_totals={},
        contest_continuations=cont_reg,
    )


def test_other_state_without_continuation_rule_breaks_instead_of_joining_silently() -> None:
    """A state without a declared continuation rule must not join single into second_vote."""
    elections = [
        _single_election(1994, votes=(60, 40), area_key=OTHER_STATE_AREA.ars),
        _two_vote_election(1998, votes=(55, 45), area_key=OTHER_STATE_AREA.ars),
    ]
    data = _prepare(elections)

    hist = get_history(data, OTHER_STATE_AREA.ars, "state")
    assert {s["contest"] for s in hist["series"]} == {"single", "second_vote", "first_vote"}
    assert "notes" in hist and len(hist["notes"]) == 1
    assert "1994" in hist["notes"][0]["de"] and "1998" in hist["notes"][0]["de"]
    assert "nicht miteinander verglichen" in hist["notes"][0]["de"]
    assert "1994" in hist["notes"][0]["en"] and "1998" in hist["notes"][0]["en"]
    assert "not compared" in hist["notes"][0]["en"]

    a94 = get_election(data, OTHER_STATE_AREA.ars, "landtagswahl-1994")
    assert {**hist["notes"][0], "kind": "reading"} in a94["notes"]

    a98 = get_election(data, OTHER_STATE_AREA.ars, "landtagswahl-1998")
    sec98 = next(c for c in a98["result"] if c["kind"] == "second_vote")
    assert sec98["options"][0]["comparison"]["with"] is None
    assert sec98["options"][0]["comparison"]["reason"] == hist["notes"][0]
    assert sec98["findings"]["change_state"] == "not_compared"
    assert sec98["findings"]["change_reason"] == hist["notes"][0]
    assert {**hist["notes"][0], "kind": "reading"} in a98["notes"]

    place = get_place(data, OTHER_STATE_AREA.ars, "mitte")
    st_kind = next(k for k in place["kinds"] if k["kind"] == "state")
    assert {s["contest"] for s in st_kind["series"]} == {"single", "second_vote", "first_vote"}
    assert hist["notes"][0] in st_kind["notes"]


@pytest.mark.parametrize(
    ("bad_states", "pattern"),
    [
        ("states = []", "non-empty"),
        ('states = "03"', "list"),
        ('states = ["3"]', "two-digit"),
        ('states = ["00"]', "two-digit"),
        ('states = ["03", "03"]', "duplicate"),
    ],
)
def test_invalid_states_on_contest_continuation_are_refused(
    tmp_path: Path, bad_states: str, pattern: str
) -> None:
    """Malformed, empty, zero or duplicate states on [[contest_continuation]] fail loudly."""
    cfg = tmp_path / "election_kinds.toml"
    cfg.write_text(
        f"""
[[contest_continuation]]
election_kind = "state"
from_contest = "single"
to_contest = "second_vote"
{bad_states}
evidence = "Official state statistical report"
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=pattern):
        load_contest_continuations(cfg, allowed_states=frozenset({"03"}))


def test_continuation_overlap_and_precedence() -> None:
    """Overlapping state rules fail; disjoint states pass; state-scoped precedes unscoped."""
    with pytest.raises(InstanceConfigError, match="overlap"):
        build_contest_continuations(
            [
                ContestContinuation("state", "single", "second_vote", "ev 1", states=("03",)),
                ContestContinuation("state", "single", "first_vote", "ev 2", states=("03", "04")),
            ]
        )

    reg = build_contest_continuations(
        [
            ContestContinuation("state", "single", "second_vote", "global ev", states=None),
            ContestContinuation("state", "single", "first_vote", "state 03 ev", states=("03",)),
            ContestContinuation("state", "single", "second_vote", "state 04 ev", states=("04",)),
        ]
    )
    assert reg.rule_for("state", "single", "03").to_contest == "first_vote"
    assert reg.rule_for("state", "single", "04").to_contest == "second_vote"
    assert reg.rule_for("state", "single", "05").to_contest == "second_vote"
    assert reg.rule_for("state", "single", None).to_contest == "second_vote"


def test_instance_election_kinds_allows_own_state_and_refuses_foreign_or_contradiction(
    tmp_path: Path,
) -> None:
    """Instance election_kinds.toml works for own state, rejects foreign states and contradictions."""
    own_file = tmp_path / "election_kinds.toml"
    own_file.write_text(
        """
[[contest_continuation]]
election_kind = "state"
from_contest = "single"
to_contest = "second_vote"
states = ["03"]
evidence = "Landeswahlgesetz Musterbeleg"
""",
        encoding="utf-8",
    )
    reg = load_contest_continuations(own_file, allowed_states=frozenset({"03"}))
    assert reg.rule_for("state", "single", "03") is not None
    assert reg.rule_for("state", "single", "03").to_contest == "second_vote"
    assert reg.rule_for("state", "single", "01") is not None

    # Foreign state is refused with file, kind and state.
    foreign = tmp_path / "foreign.toml"
    foreign.write_text(
        """
[[contest_continuation]]
election_kind = "state"
from_contest = "single"
to_contest = "second_vote"
states = ["05"]
evidence = "Foreign state attempt"
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError) as exc_foreign:
        load_contest_continuations(foreign, allowed_states=frozenset({"03"}))
    assert "foreign.toml" in str(exc_foreign.value)
    assert "state" in str(exc_foreign.value)
    assert "05" in str(exc_foreign.value)

    # Instance rule without states is refused (would apply to foreign states).
    unscoped = tmp_path / "unscoped.toml"
    unscoped.write_text(
        """
[[contest_continuation]]
election_kind = "state"
from_contest = "single"
to_contest = "second_vote"
evidence = "Missing states"
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match="states"):
        load_contest_continuations(unscoped, allowed_states=frozenset({"03"}))

    # Contradicting a shared rule for an overlapping own state is refused with file, kind and state.
    conflict = tmp_path / "conflict.toml"
    conflict.write_text(
        """
[[contest_continuation]]
election_kind = "state"
from_contest = "single"
to_contest = "first_vote"
states = ["01"]
evidence = "Contradicts shipped state 01 rule"
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError) as exc_conflict:
        load_contest_continuations(conflict, allowed_states=frozenset({"01"}))
    assert "conflict.toml" in str(exc_conflict.value)
    assert "state" in str(exc_conflict.value)
    assert "01" in str(exc_conflict.value)


def test_state_changing_municipality_joins_only_when_both_sides_agree() -> None:
    """A municipality that changed state joins across the change only when both states agree."""
    border_area = AreaConfig(
        ars="039990001001",
        name="Grenzort",
        level="municipality",
        former_keys=(
            FormerAreaKey(
                ars="019990001001",
                valid_from=None,
                valid_to=date(1996, 12, 31),
                evidence="Wechsel zum 1.1.1997",
                evidence_en="Transferred on 1 Jan 1997",
            ),
        ),
    )
    elections = [
        _single_election(1994, votes=(60, 40), area_key="019990001001"),
        _two_vote_election(1998, votes=(55, 45), area_key="039990001001"),
    ]

    # Case 1: state 01 has rule (single -> second_vote), state 03 has none -> BREAK.
    data_one_side = _prepare(elections, area=border_area)
    hist_one = get_history(data_one_side, border_area.ars, "state")
    assert {s["contest"] for s in hist_one["series"]} == {"single", "second_vote", "first_vote"}
    assert "notes" in hist_one and "not compared" in hist_one["notes"][0]["en"]

    # Case 2: state 01 maps single -> second_vote, state 03 maps single -> first_vote -> BREAK.
    disagree_reg = build_contest_continuations(
        [
            ContestContinuation("state", "single", "second_vote", "state 01", states=("01",)),
            ContestContinuation("state", "single", "first_vote", "state 03", states=("03",)),
        ]
    )
    data_disagree = _prepare(elections, area=border_area, cont_reg=disagree_reg)
    hist_disagree = get_history(data_disagree, border_area.ars, "state")
    assert {s["contest"] for s in hist_disagree["series"]} == {
        "single",
        "second_vote",
        "first_vote",
    }
    assert "notes" in hist_disagree and "not compared" in hist_disagree["notes"][0]["en"]

    # Case 3: both state 01 and state 03 map single -> second_vote -> JOINED.
    agree_reg = build_contest_continuations(
        [
            ContestContinuation("state", "single", "second_vote", "state 01", states=("01",)),
            ContestContinuation("state", "single", "second_vote", "state 03", states=("03",)),
        ]
    )
    data_agree = _prepare(elections, area=border_area, cont_reg=agree_reg)
    hist_agree = get_history(data_agree, border_area.ars, "state")
    assert {s["contest"] for s in hist_agree["series"]} == {"second_vote", "first_vote"}
    a98_agree = get_election(data_agree, border_area.ars, "landtagswahl-1998")
    sec98 = next(c for c in a98_agree["result"] if c["kind"] == "second_vote")
    assert sec98["options"][0]["comparison"]["with"] == "landtagswahl-1994"


def test_recount_sums_respects_state_scoped_continuations_and_former_keys(tmp_path: Path) -> None:
    """Independent recount_sums.py honours states, instance election_kinds.toml and former_keys."""
    mod_path = Path(__file__).resolve().parents[1] / "system" / "recount_sums.py"
    spec = importlib.util.spec_from_file_location("recount_sums_test", mod_path)
    assert spec is not None and spec.loader is not None
    rs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rs)

    inst = tmp_path / "inst"
    (inst / "elections").mkdir(parents=True)
    (inst / "instance.toml").write_text(
        """
[area]
ars = "039990001001"
name = "Heidestadt"
level = "municipality"

[[area.former_keys]]
ars = "019990001001"
valid_to = 1996-12-31
evidence = "Wechsel"
evidence_en = "Change"
""",
        encoding="utf-8",
    )
    (inst / "elections" / "election_kinds.toml").write_text(
        """
[[contest_continuation]]
election_kind = "state"
from_contest = "single"
to_contest = "second_vote"
states = ["03"]
evidence = "Instance rule"
""",
        encoding="utf-8",
    )
    rules_shipped_only = rs._load_contest_continuations(None)
    contests = [{"kind": "single", "turnout": {}, "options": []}]
    # Shipped rule matches state 01 but not state 03.
    assert (
        rs._match_contest(contests, "second_vote", "state", rules_shipped_only, state_prefix="01")
        is not None
    )
    assert (
        rs._match_contest(contests, "second_vote", "state", rules_shipped_only, state_prefix="03")
        is None
    )
    # With instance election_kinds.toml, state 03 matches too; former_keys resolves 1994 -> "01".
    rules_with_inst = rs._load_contest_continuations(inst)
    assert (
        rs._match_contest(contests, "second_vote", "state", rules_with_inst, state_prefix="03")
        is not None
    )
    fks = rs._load_former_keys(inst)
    assert rs._state_on_date("039990001001", "1994-03-20", fks) == "01"
    assert rs._state_on_date("039990001001", "1998-03-20", fks) == "03"


def test_recount_sums_flags_unauthorized_join_when_state_continuation_rule_is_absent(
    tmp_path: Path,
) -> None:
    """check_repeats flags a moved source_contest or cross-ballot comparison lacking a state rule."""
    mod_path = Path(__file__).resolve().parents[1] / "system" / "recount_sums.py"
    spec = importlib.util.spec_from_file_location("recount_sums_check_test", mod_path)
    assert spec is not None and spec.loader is not None
    rs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rs)

    state03_rule = build_contest_continuations(
        (
            ContestContinuation(
                election_kind="state",
                from_contest="single",
                to_contest="second_vote",
                states=("03",),
                evidence="State 03 rule",
            ),
        )
    )
    data = _prepare(
        [
            _single_election(1994, votes=(60, 40), area_key=OTHER_STATE_AREA.ars),
            _two_vote_election(1998, votes=(70, 30), area_key=OTHER_STATE_AREA.ars),
        ],
        cont_reg=state03_rule,
    )
    out_dir = tmp_path / "frozen"
    freeze_prepared_data(data, out_dir)

    inst = tmp_path / "inst"
    (inst / "elections").mkdir(parents=True)
    (inst / "instance.toml").write_text(
        '[area]\nars = "039990001001"\nname = "Heidestadt"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    ek_path = inst / "elections" / "election_kinds.toml"
    ek_path.write_text(
        '[[contest_continuation]]\nelection_kind = "state"\nfrom_contest = "single"\n'
        'to_contest = "second_vote"\nstates = ["03"]\nevidence = "State 03 rule"\n',
        encoding="utf-8",
    )

    with_rule = {o.slug: o.differences for o in rs.check_repeats(out_dir, instance=inst)}
    assert all(not diffs for diffs in with_rule.values()), with_rule

    # Remove the state-03 rule while keeping the joined answers: recount must flag the silent join.
    ek_path.unlink()
    without_rule = {o.slug: o.differences for o in rs.check_repeats(out_dir, instance=inst)}
    assert without_rule["history/state"], "history/state must flag unauthorized ballot join"
    assert without_rule["places/mitte"], "places/mitte must flag unauthorized ballot join"

    # Also when 1994 was in state 01 (has shipped rule) and 1998 in state 03 (no rule):
    # cross-ballot comparison across states without both sides agreeing must be flagged.
    (inst / "instance.toml").write_text(
        '[area]\nars = "039990001001"\nname = "Heidestadt"\nlevel = "municipality"\n\n'
        '[[area.former_keys]]\nars = "019990001001"\nvalid_to = 1996-12-31\n'
        'evidence = "Wechsel"\nevidence_en = "Change"\n',
        encoding="utf-8",
    )
    border_no_03 = {o.slug: o.differences for o in rs.check_repeats(out_dir, instance=inst)}
    assert border_no_03["history/state"], (
        "history/state must flag cross-ballot comparison when right side lacks rule"
    )
