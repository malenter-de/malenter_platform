"""Unit tests for party alias conflict checks, full-name precedence and instance state requirements."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import InstanceConfigError
from wahlen.contest_continuations import load_contest_continuations
from wahlen.model import OptionRow
from wahlen.parties import PartyMappingError, load_party_registry

pytestmark = pytest.mark.unit


def test_instance_plain_alias_contradicting_shared_state_rule_is_refused_in_that_state(
    tmp_path: Path,
    helpers: Any,
) -> None:
    """An instance plain alias or no_party contradicting a shared rule for its state must fail."""
    local_alias_path = tmp_path / "parties.toml"
    local_alias_path.write_text(
        """
[[party]]
key = "gl-ort"
short_name = "GLO"
name = "Grüne Liste Ort"
kind = "voter_group"
aliases = ["Grüne Liste"]
""",
        encoding="utf-8",
    )

    # In state 01, shared alias_rules maps "Grüne Liste" -> "grl": refusing prevents silent override.
    with pytest.raises(InstanceConfigError) as exc_same:
        load_party_registry(local_alias_path, allowed_states=frozenset({"01"}))
    msg_same = str(exc_same.value)
    assert str(local_alias_path) in msg_same
    assert "Grüne Liste" in msg_same
    assert "01" in msg_same

    # In state 03, no shared rule applies to "Grüne Liste": loads and maps to the local group.
    reg_other = load_party_registry(local_alias_path, allowed_states=frozenset({"03"}))
    opt = helpers.make_option(1, "Grüne Liste")
    assert reg_other.for_election("municipal_council", state_prefix="03").lookup(opt) == "gl-ort"

    # no_party contradicting a shared state rule for the instance's state is refused too.
    no_party_path = tmp_path / "no_party.toml"
    no_party_path.write_text(
        'no_party = ["Grüne Liste"]\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError) as exc_np:
        load_party_registry(no_party_path, allowed_states=frozenset({"01"}))
    assert str(no_party_path) in str(exc_np.value)
    assert "Grüne Liste" in str(exc_np.value)
    assert "01" in str(exc_np.value)

    # In state 03, no_party = ["Grüne Liste"] does not contradict state 01 and resolves to None.
    reg_np_other = load_party_registry(no_party_path, allowed_states=frozenset({"03"}))
    assert reg_np_other.for_election("municipal_council", state_prefix="03").lookup(opt) is None


def test_full_printed_name_takes_precedence_over_short_label_state_rule(
    tmp_path: Path,
) -> None:
    """When full printed_name matches a known alias, a state rule on printed_short must not win."""
    inst_parties = tmp_path / "parties.toml"
    inst_parties.write_text(
        """
[[party]]
key = "fp-ort"
short_name = "FPO"
name = "Freie Patrioten Ort"
kind = "voter_group"
aliases = ["Freie Patrioten Ort"]
""",
        encoding="utf-8",
    )
    reg = load_party_registry(inst_parties, allowed_states=frozenset({"01"}))
    scoped = reg.for_election(
        "municipal_council", state_prefix="01", election_date=date(2023, 5, 14)
    )

    opt_local = OptionRow(1, "list", "Freie Patrioten Ort", "FP", "D1")
    assert scoped.lookup(opt_local) == "fp-ort"

    opt_fdp = OptionRow(2, "list", "FDP", "GR", "D2")
    assert scoped.lookup(opt_fdp) == "fdp"

    # When printed_name is NOT itself a known alias, the short-label state rule still resolves.
    opt_short_only = OptionRow(3, "list", "Unbekannte Vollbezeichnung", "FP", "D3")
    assert scoped.lookup(opt_short_only) == "frauenpartei"


def test_instance_dated_alias_rule_without_states_asks_for_states(tmp_path: Path) -> None:
    """An instance alias_rule omitting states must fail with a message asking to add states."""
    parties_path = tmp_path / "parties.toml"
    parties_path.write_text(
        """
[[party]]
key = "gl-ort"
short_name = "GLO"
name = "Grüne Liste Ort"
kind = "voter_group"
aliases = ["Grüne Liste Ort"]

[[alias_rules]]
label = "Grüne Liste"
key = "gl-ort"
from = 1980-01-01
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError) as exc:
        load_party_registry(parties_path, allowed_states=frozenset({"03"}))
    msg = str(exc.value)
    assert str(parties_path) in msg
    assert "Grüne Liste" in msg
    assert "states" in msg
    assert "03" in msg


def test_other_state_hint_names_the_candidate_label_that_has_the_rule() -> None:
    """When only printed_short matches another state's rule, the hint names printed_short."""
    reg = load_party_registry().for_election(
        "state", state_prefix="03", election_date=date(1982, 3, 20)
    )
    opt = OptionRow(1, "list", "Grüne Liste Niedersachsen", "GRL", "D1")
    with pytest.raises(PartyMappingError) as exc:
        reg.lookup(opt)
    msg = str(exc.value)
    assert "'GRL' has alias rule(s) for state(s) '01' only" in msg
    assert "'Grüne Liste Niedersachsen' has alias rule(s)" not in msg


def test_identical_instance_rules_are_refused_as_already_declared_not_contradiction(
    tmp_path: Path,
) -> None:
    """Repeating a shared alias rule, flat alias or continuation says already declared + remove."""
    dup_alias_rule = tmp_path / "dup_alias_rule.toml"
    dup_alias_rule.write_text(
        """
[[alias_rules]]
label = "Grüne Liste"
key = "grl"
states = ["01"]
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError) as exc_ar:
        load_party_registry(dup_alias_rule, allowed_states=frozenset({"01"}))
    msg_ar = str(exc_ar.value)
    assert str(dup_alias_rule) in msg_ar
    assert "Grüne Liste" in msg_ar
    assert "01" in msg_ar
    assert "already declared" in msg_ar
    assert "remove" in msg_ar
    assert "contradicts" not in msg_ar

    dup_flat_alias = tmp_path / "dup_flat_alias.toml"
    dup_flat_alias.write_text(
        """
[[alias_rules]]
label = "CDU"
key = "cdu"
states = ["01"]
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError) as exc_fa:
        load_party_registry(dup_flat_alias, allowed_states=frozenset({"01"}))
    msg_fa = str(exc_fa.value)
    assert "already declared" in msg_fa
    assert "remove" in msg_fa
    assert "contradicts" not in msg_fa

    dup_cont = tmp_path / "dup_election_kinds.toml"
    dup_cont.write_text(
        """
[[contest_continuation]]
election_kind = "state"
from_contest = "single"
to_contest = "second_vote"
states = ["01"]
evidence = "Repeated shared rule"
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError) as exc_cc:
        load_contest_continuations(dup_cont, allowed_states=frozenset({"01"}))
    msg_cc = str(exc_cc.value)
    assert str(dup_cont) in msg_cc
    assert "state" in msg_cc
    assert "01" in msg_cc
    assert "already declared" in msg_cc
    assert "remove" in msg_cc
    assert "contradicts" not in msg_cc


def test_instance_no_party_contradicting_shared_alias_and_rule_contradicting_shared_no_party_fail(
    tmp_path: Path,
) -> None:
    """Instance no_party may not shadow a shared alias, nor an instance alias or rule a shared no_party."""
    plain_ezb = tmp_path / "plain_ezb.toml"
    plain_ezb.write_text(
        """
[[party]]
key = "eigene-liste"
short_name = "EL"
name = "Eigene Liste"
kind = "voter_group"
aliases = ["EzB"]
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"'EzB'.*contradicts shared no_party label"):
        load_party_registry(plain_ezb, allowed_states=frozenset({"03"}))

    np_cdu = tmp_path / "np_cdu.toml"
    np_cdu.write_text('no_party = ["CDU"]\n', encoding="utf-8")
    with pytest.raises(InstanceConfigError) as exc_cdu:
        load_party_registry(np_cdu, allowed_states=frozenset({"03"}))
    msg_cdu = str(exc_cdu.value)
    assert str(np_cdu) in msg_cdu
    assert "CDU" in msg_cdu
    assert "03" in msg_cdu

    rule_ezb = tmp_path / "rule_ezb.toml"
    rule_ezb.write_text(
        """
[[party]]
key = "eigene-liste"
short_name = "EL"
name = "Eigene Liste"
kind = "voter_group"
aliases = ["Eigene Liste"]

[[alias_rules]]
label = "EzB"
key = "eigene-liste"
states = ["03"]
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError) as exc_ezb:
        load_party_registry(rule_ezb, allowed_states=frozenset({"03"}))
    msg_ezb = str(exc_ezb.value)
    assert str(rule_ezb) in msg_ezb
    assert "EzB" in msg_ezb
    assert "03" in msg_ezb
