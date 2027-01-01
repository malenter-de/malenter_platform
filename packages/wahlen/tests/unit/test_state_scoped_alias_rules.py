"""Unit tests for state-scoped party alias rules and election-day state lookup."""

from __future__ import annotations

import importlib.util
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import AreaConfig, FormerAreaKey, InstanceConfigError
from wahlen.council import parse_council_config
from wahlen.model import ContestRow
from wahlen.parties import (
    AliasRule,
    PartyIdentity,
    PartyMappingError,
    build_party_registry,
    load_party_registry,
)

pytestmark = pytest.mark.unit


def _load_recount_references() -> Any:
    path = Path(__file__).resolve().parents[1] / "system" / "recount_references.py"
    sys_dir = str(path.parent)
    if sys_dir not in sys.path:
        sys.path.insert(0, sys_dir)
    spec = importlib.util.spec_from_file_location("_test_recount_references", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize(
    ("label", "election_date", "expected_key"),
    [
        ("Grüne Liste", date(1979, 4, 29), "grl"),
        ("GRL", date(1979, 4, 29), "grl"),
        ("DGL", date(1983, 3, 13), "dgl"),
        ("Grüne Demokraten", date(1983, 3, 13), "dgl"),
        ("GR", date(1983, 3, 13), "gruene"),
        ("FP", date(1983, 3, 13), "frauenpartei"),
        ("Z.", date(2022, 5, 8), "zukunft-sh"),
        ("Arbeitnehmer", date(1989, 6, 18), "arbeitnehmer-europa"),
        ("Autonome Liste", date(1994, 6, 12), "autonome"),
        ("STATT", date(1998, 3, 22), "statt-partei"),
        ("DSP", date(2005, 2, 20), "dsp"),
        ("IPD", date(2009, 9, 27), "ipd"),
        ("MUD", date(2012, 5, 6), "mud"),
        ("VERBRAUCHERSCHUTZPARTEI", date(2008, 5, 25), "verbraucherschutzpartei"),
        ("DLVH", date(1996, 3, 24), "dlvh"),
        ("F.D.P", date(1994, 3, 20), "fdp"),
        ("MUENDIGE BUERGER", date(1984, 6, 17), "muendige-buerger"),
        ("OEKO-UNION", date(1989, 6, 18), "oeko-union"),
        ("SHB", date(1954, 9, 12), "shb"),
    ],
)
def test_single_state_generic_alias_resolves_in_its_state_and_is_refused_elsewhere(
    helpers: Any,
    label: str,
    election_date: date,
    expected_key: str,
) -> None:
    """Generic aliases proven only in one state resolve there and fail elsewhere or nationwide."""
    registry = load_party_registry()
    opt = helpers.make_option(1, label)

    own_state = registry.for_election("state", state_prefix="01", election_date=election_date)
    assert own_state.lookup(opt) == expected_key

    other_state = registry.for_election("state", state_prefix="03", election_date=election_date)
    with pytest.raises(PartyMappingError) as exc_other:
        other_state.lookup(opt)
    msg_other = str(exc_other.value)
    assert "01" in msg_other
    assert "03" in msg_other
    assert "parties.toml" in msg_other
    assert exc_other.value.unmapped == (label,)

    nationwide = registry.for_election("federal", state_prefix=None, election_date=election_date)
    with pytest.raises(PartyMappingError) as exc_nat:
        nationwide.lookup(opt)
    msg_nat = str(exc_nat.value)
    assert "01" in msg_nat
    assert "no state" in msg_nat
    assert "parties.toml" in msg_nat


@pytest.mark.parametrize(
    ("label", "expected_key"),
    [
        ("SSW", "ssw"),
        ("WSH", "wsh"),
        ("S-H-P", "s-h-p"),
        ("FW-SH", "freie-waehler"),
        ("Z.SH", "zukunft-sh"),
        ("ARB.", "arbeitnehmer-europa"),
        ("Autonome", "autonome"),
    ],
)
def test_state_naming_and_nationwide_aliases_stay_available_everywhere(
    helpers: Any,
    label: str,
    expected_key: str,
) -> None:
    """Aliases naming their state or proven in nationwide files keep working without state scope."""
    registry = load_party_registry()
    opt = helpers.make_option(1, label)
    assert registry.for_election("federal", state_prefix=None).lookup(opt) == expected_key
    assert registry.for_election("state", state_prefix="03").lookup(opt) == expected_key


@pytest.mark.parametrize(
    "bad_states_toml",
    [
        "states = []",
        'states = "01"',
        'states = ["1"]',
        'states = ["010"]',
        'states = ["SH"]',
        'states = ["00"]',
        'states = ["01", "01"]',
    ],
)
def test_invalid_states_on_alias_rule_is_refused(tmp_path: Path, bad_states_toml: str) -> None:
    """``alias_rules.states`` must be a non-empty, duplicate-free list of 2-digit non-zero keys."""
    p = tmp_path / "parties.toml"
    p.write_text(
        f"""
[[party]]
key = "gl-test"
short_name = "GL"
name = "Grüne Liste Test"
kind = "party"
aliases = ["Grüne Liste Test"]

[[alias_rules]]
label = "Grüne Liste"
key = "gl-test"
{bad_states_toml}
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match="states"):
        load_party_registry(p)


def test_alias_rule_without_dates_or_states_is_refused(tmp_path: Path) -> None:
    """An alias rule must declare at least one of ``from``, ``to``, or ``states``."""
    p = tmp_path / "parties.toml"
    p.write_text(
        """
[[party]]
key = "gl-test"
short_name = "GL"
name = "Grüne Liste Test"
kind = "party"
aliases = ["Grüne Liste Test"]

[[alias_rules]]
label = "Grüne Liste"
key = "gl-test"
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"from.*to.*states"):
        load_party_registry(p)


def test_alias_rule_overlap_checks_both_period_and_state(helpers: Any) -> None:
    """Two rules for one label are refused only when period AND same-scope state overlap."""
    p_a = PartyIdentity("pa", "PA", "Party A", "party", ("Party A",))
    p_b = PartyIdentity("pb", "PB", "Party B", "party", ("Party B",))

    # Disjoint states with overlapping period: allowed.
    reg_disjoint = build_party_registry(
        [p_a, p_b],
        alias_rules=(
            AliasRule("GL", "pa", states=("01",)),
            AliasRule("GL", "pb", states=("03",)),
        ),
    )
    opt = helpers.make_option(1, "GL")
    assert reg_disjoint.for_election("state", state_prefix="01").lookup(opt) == "pa"
    assert reg_disjoint.for_election("state", state_prefix="03").lookup(opt) == "pb"

    # Same state with disjoint periods: allowed.
    reg_periods = build_party_registry(
        [p_a, p_b],
        alias_rules=(
            AliasRule("GL", "pa", to_date=date(1990, 12, 31), states=("03",)),
            AliasRule("GL", "pb", from_date=date(1991, 1, 1), states=("03",)),
        ),
    )
    assert (
        reg_periods.for_election("state", state_prefix="03", election_date=date(1990, 5, 1)).lookup(
            opt
        )
        == "pa"
    )
    assert (
        reg_periods.for_election("state", state_prefix="03", election_date=date(1994, 5, 1)).lookup(
            opt
        )
        == "pb"
    )

    # Overlapping state and overlapping period: refused, naming label and state.
    with pytest.raises(InstanceConfigError, match=r"GL.*02"):
        build_party_registry(
            [p_a, p_b],
            alias_rules=(
                AliasRule("GL", "pa", states=("01", "02")),
                AliasRule("GL", "pb", states=("02", "03")),
            ),
        )

    # Two unscoped rules with overlapping period: refused.
    with pytest.raises(InstanceConfigError, match=r"GL.*all states"):
        build_party_registry(
            [p_a, p_b],
            alias_rules=(
                AliasRule("GL", "pa", to_date=date(1995, 12, 31)),
                AliasRule("GL", "pb", from_date=date(1995, 1, 1)),
            ),
        )


def test_state_scoped_alias_rule_takes_precedence_over_unscoped_rule(helpers: Any) -> None:
    """When both a state-scoped rule and an unscoped rule match, the state-scoped rule wins."""
    p_nat = PartyIdentity("p-nat", "PN", "Nationwide Party", "party", ("Nationwide Party",))
    p_st = PartyIdentity("p-st", "PS", "State Party", "party", ("State Party",))
    reg = build_party_registry(
        [p_nat, p_st],
        alias_rules=(
            AliasRule("LISTE", "p-nat", from_date=date(1980, 1, 1)),
            AliasRule("LISTE", "p-st", from_date=date(1980, 1, 1), states=("03",)),
        ),
    )
    opt = helpers.make_option(1, "LISTE")
    d = date(1990, 5, 1)
    assert reg.for_election("state", state_prefix="03", election_date=d).lookup(opt) == "p-st"
    assert reg.for_election("state", state_prefix="05", election_date=d).lookup(opt) == "p-nat"
    assert reg.for_election("federal", state_prefix=None, election_date=d).lookup(opt) == "p-nat"


def test_map_contests_names_other_states_and_file_on_unmapped_label(helpers: Any) -> None:
    """``map_contests`` surfaces the other-states hint and file path in ``PartyMappingError``."""
    reg = load_party_registry()
    contest = ContestRow(
        kind="single",
        position=1,
        options=(helpers.make_option(1, "CDU"), helpers.make_option(2, "Grüne Liste")),
    )
    with pytest.raises(PartyMappingError) as exc_info:
        reg.for_election("state", state_prefix="03", election_date=date(1982, 3, 21)).map_contests(
            (contest,), election="landtagswahl-1982"
        )
    msg = str(exc_info.value)
    assert "landtagswahl-1982" in msg
    assert "Grüne Liste" in msg
    assert "01" in msg
    assert "03" in msg
    assert "parties.toml" in msg


def test_instance_alias_rule_for_own_state_succeeds_and_contradictions_fail(
    tmp_path: Path,
    helpers: Any,
) -> None:
    """An instance may add an alias rule for its own state, but never contradict shared rules."""
    # Valid instance rule for state 03 ("Grüne Liste" is shared only for 01).
    ok_path = tmp_path / "ok_parties.toml"
    ok_path.write_text(
        """
[[party]]
key = "gl-musterland"
short_name = "GL"
name = "Grüne Liste Musterland"
kind = "party"
aliases = ["Grüne Liste Musterland"]

[[alias_rules]]
label = "Grüne Liste"
key = "gl-musterland"
states = ["03"]
evidence = "Official state 03 report."
""",
        encoding="utf-8",
    )
    reg = load_party_registry(ok_path, allowed_states=frozenset({"03"}))
    opt = helpers.make_option(1, "Grüne Liste")
    assert reg.for_election("state", state_prefix="03").lookup(opt) == "gl-musterland"
    assert reg.for_election("state", state_prefix="01").lookup(opt) == "grl"

    # Contradicts shared state-scoped rule (same state 01): refused with file, label, state.
    dup_sh = tmp_path / "dup_sh.toml"
    dup_sh.write_text(
        """
[[party]]
key = "other-grl"
short_name = "OGRL"
name = "Other GRL"
kind = "party"
aliases = ["Other GRL"]

[[alias_rules]]
label = "Grüne Liste"
key = "other-grl"
states = ["01"]
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError) as exc_sh:
        load_party_registry(dup_sh, allowed_states=frozenset({"01"}))
    assert str(dup_sh) in str(exc_sh.value)
    assert "Grüne Liste" in str(exc_sh.value)
    assert "01" in str(exc_sh.value)

    # Contradicts shared unscoped rule ("FRAUEN" to 1994-12-31): refused with file, label, state.
    dup_nat_rule = tmp_path / "dup_nat_rule.toml"
    dup_nat_rule.write_text(
        """
[[party]]
key = "other-frauen"
short_name = "OF"
name = "Other Frauen"
kind = "party"
aliases = ["Other Frauen"]

[[alias_rules]]
label = "FRAUEN"
key = "other-frauen"
to = 1994-12-31
states = ["03"]
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError) as exc_nat:
        load_party_registry(dup_nat_rule, allowed_states=frozenset({"03"}))
    assert str(dup_nat_rule) in str(exc_nat.value)
    assert "FRAUEN" in str(exc_nat.value)
    assert "03" in str(exc_nat.value)

    # Contradicts shared flat alias ("CDU"): refused with file, label, state.
    dup_flat = tmp_path / "dup_flat.toml"
    dup_flat.write_text(
        """
[[party]]
key = "other-cdu"
short_name = "OCDU"
name = "Other CDU"
kind = "party"
aliases = ["Other CDU"]

[[alias_rules]]
label = "CDU"
key = "other-cdu"
states = ["03"]
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError) as exc_flat:
        load_party_registry(dup_flat, allowed_states=frozenset({"03"}))
    assert str(dup_flat) in str(exc_flat.value)
    assert "CDU" in str(exc_flat.value)
    assert "03" in str(exc_flat.value)

    # Declares a state outside the instance's own states: refused with file, label, state.
    foreign_st = tmp_path / "foreign_st.toml"
    foreign_st.write_text(
        """
[[party]]
key = "gl-foreign"
short_name = "GLF"
name = "Grüne Liste Foreign"
kind = "party"
aliases = ["Grüne Liste Foreign"]

[[alias_rules]]
label = "Grüne Liste"
key = "gl-foreign"
states = ["09"]
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError) as exc_for:
        load_party_registry(foreign_st, allowed_states=frozenset({"03"}))
    assert str(foreign_st) in str(exc_for.value)
    assert "Grüne Liste" in str(exc_for.value)
    assert "09" in str(exc_for.value)


def test_council_groups_use_election_day_date_and_state() -> None:
    """``council.toml`` current and earlier terms scope party lookup to election-day state/date."""
    registry = load_party_registry()
    area = AreaConfig(
        ars="039990001001",
        name="Grenzdorf",
        level="municipality",
        former_keys=(
            FormerAreaKey(
                ars="019990001001",
                valid_to=date(1995, 12, 31),
                evidence="Gebietswechsel",
                evidence_en="State change",
            ),
        ),
    )
    raw: dict[str, Any] = {
        "as_of": date(2024, 1, 1),
        "election": "gemeinderatswahl-2023",
        "total": 2,
        "source_url": "https://example.invalid/council",
        "group": [
            {"name": "CDU", "seats": 1},
            {"name": "Bürgerliste Grenzdorf", "seats": 1},
        ],
        "member": [
            {"name": "Alex Eins", "group": "CDU"},
            {"name": "Berta Zwei", "group": "Bürgerliste Grenzdorf"},
        ],
        "earlier": [
            {
                "election": "gemeinderatswahl-1990",
                "date": date(1990, 5, 6),
                "source_url": "https://example.invalid/council-1990",
                "total": 3,
                "groups": [
                    {"name": "FRAUEN", "seats": 1},
                    {"name": "DIE GRAUEN", "seats": 1},
                    {"name": "Grüne Liste", "seats": 1},
                ],
            }
        ],
    }
    cfg = parse_council_config(raw, Path("council.toml"), party_registry=registry, area=area)
    # In 2023 Grenzdorf is in state 03 -> an unknown local group stays None.
    curr_groups = {g.name: g.party_key for g in cfg.seats.groups}
    assert curr_groups["CDU"] == "cdu"
    assert curr_groups["Bürgerliste Grenzdorf"] is None

    # In 1990 Grenzdorf was in state 01 -> date-scoped rules AND state 01 rule apply.
    earlier_groups = {g.name: g.party_key for g in cfg.earlier[0].seats.groups}
    assert earlier_groups["FRAUEN"] == "frauenpartei"
    assert earlier_groups["DIE GRAUEN"] == "graue"
    assert earlier_groups["Grüne Liste"] == "grl"

    # A council group in state 03 whose label has an alias rule for state 01 only must not
    # silently become None; it raises PartyMappingError naming label, states and target file.
    raw_other_state = {
        **raw,
        "group": [{"name": "CDU", "seats": 1}, {"name": "Grüne Liste", "seats": 1}],
        "member": [
            {"name": "Alex Eins", "group": "CDU"},
            {"name": "Berta Zwei", "group": "Grüne Liste"},
        ],
    }
    with pytest.raises(PartyMappingError) as exc_info:
        parse_council_config(
            raw_other_state, Path("council.toml"), party_registry=registry, area=area
        )
    msg = str(exc_info.value)
    assert "Grüne Liste" in msg
    assert "'01'" in msg
    assert "'03'" in msg
    assert "parties.toml" in msg


def test_recount_references_independently_enforces_state_scoped_alias_rules(
    tmp_path: Path,
) -> None:
    """Independent ``recount_references`` reads ``states`` and applies state-before-unscoped."""
    ref_mod = _load_recount_references()
    inst = tmp_path / "inst"
    (inst / "elections").mkdir(parents=True)
    aliases, _alliances, alias_rules = ref_mod.load_party_tables(inst)

    assert (
        ref_mod._lookup_alias(
            aliases,
            "Grüne Liste",
            "state",
            election_date=date(1979, 4, 29),
            state_prefix="01",
            alias_rules=alias_rules,
        )
        == "grl"
    )
    assert (
        ref_mod._lookup_alias(
            aliases,
            "Grüne Liste",
            "state",
            election_date=date(1979, 4, 29),
            state_prefix="03",
            alias_rules=alias_rules,
        )
        is None
    )
    assert (
        ref_mod._lookup_alias(
            aliases,
            "Grüne Liste",
            "federal",
            election_date=date(1979, 4, 29),
            state_prefix=None,
            alias_rules=alias_rules,
        )
        is None
    )
    # State-scoped rule overrides unscoped rule when both match.
    custom_rules = {
        "TESTL": [
            ("nat-key", date(1980, 1, 1), None, None),
            ("state-key", date(1980, 1, 1), None, ("03",)),
        ]
    }
    assert (
        ref_mod._lookup_alias(
            {},
            "TESTL",
            "state",
            election_date=date(1990, 5, 1),
            state_prefix="03",
            alias_rules=custom_rules,
        )
        == "state-key"
    )
    assert (
        ref_mod._lookup_alias(
            {},
            "TESTL",
            "state",
            election_date=date(1990, 5, 1),
            state_prefix="05",
            alias_rules=custom_rules,
        )
        == "nat-key"
    )
