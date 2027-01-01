"""Unit tests for instance-loader wiring, freshness checks and state-rule edge guards."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import wahlen.council as council_module
from malenter.instance import InstanceConfigError
from wahlen._glance_rules import reference_latest_contest_availability
from wahlen.contest_continuations import (
    ActiveContestTransition,
    ContestContinuation,
    load_contest_continuations,
    resolve_prev_contest,
)
from wahlen.council import CouncilConfig
from wahlen.instance import load_elections_instance
from wahlen.model import (
    OptionRow,
)
from wahlen.parties import (
    AliasRule,
    PartyIdentity,
    PartyMappingError,
    build_party_registry,
    load_party_registry,
)
from wahlen.records import check_records_freshness

pytestmark = pytest.mark.unit


_COUNCIL_1990_SOURCES = """
[[election]]
slug = "gemeindewahl-1990"
kind = "municipal_council"
date = 1990-03-25
round = 1
title = { de = "Gemeindewahl 1990", en = "Municipal election 1990" }

[[election.source]]
id = "gw-1990"
format = "state_workbook"
file = "gw_1990.xlsx"
publisher = "Wahlamt"
title = "Gemeindewahl 1990"
official_url = "https://example.invalid/gw-1990.xlsx"
sha256 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
retrieved_on = 2026-12-25
licence = "CC-BY-4.0"
channel = "official"
role = "primary"
"""

_COUNCIL_1990 = """
as_of = 2026-12-25
election = "gemeindewahl-1990"
total = 2
source_url = "https://example.invalid/council"
election_notice_url = "https://example.invalid/notice.pdf"

[[group]]
name = "Grüne Liste"
seats = 1

[[group]]
name = "FRAUEN"
seats = 1

[[member]]
name = "A. Eins"
group = "Grüne Liste"

[[member]]
name = "B. Zwei"
group = "FRAUEN"
"""


def _write_minimal_instance(
    root: Path,
    *,
    ars: str = "030990001001",
    former_ars: str | None = None,
    parties_toml: str | None = None,
    election_kinds_toml: str | None = None,
    council_toml: str | None = None,
    sources_toml: str | None = None,
) -> Path:
    inst = root / "inst"
    ed = inst / "elections"
    ed.mkdir(parents=True, exist_ok=True)
    former_block = (
        f"""
[[area.former_keys]]
ars = "{former_ars}"
valid_to = 1996-12-31
evidence = "Wechsel zum 1.1.1997."
evidence_en = "Transferred on 1 Jan 1997."
"""
        if former_ars is not None
        else ""
    )
    (inst / "instance.toml").write_text(
        f"""
state = "NI"

[area]
ars = "{ars}"
name = "Heidestadt"
level = "municipality"
{former_block}
[datasets.wahlen]
title = "Wahlen"
description = "Wahlergebnisse"
licence = "CC-BY-4.0"
cadence = "yearly"
""".strip()
        + "\n",
        encoding="utf-8",
    )
    (ed / "places.toml").write_text(
        """
[[place]]
slug = "mitte"
name = "Mitte"

[[place.units]]
elections = { from = 1980-01-01 }
numbers = ["001"]
evidence = { de = "Register.", en = "Register." }
""",
        encoding="utf-8",
    )
    default_sources = """
[[election]]
slug = "landtagswahl-2022"
kind = "state"
date = 2022-05-08
round = 1
title = { de = "Landtagswahl 2022", en = "State election 2022" }

[[election.source]]
id = "ltw-2022"
format = "state_workbook"
file = "ltw_2022.xlsx"
publisher = "Wahlamt"
title = "Landtagswahl 2022"
official_url = "https://example.invalid/ltw-2022.xlsx"
sha256 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
retrieved_on = 2026-12-25
licence = "CC-BY-4.0"
channel = "official"
role = "primary"
"""
    (ed / "sources.toml").write_text(
        default_sources if sources_toml is None else sources_toml, encoding="utf-8"
    )
    if parties_toml is not None:
        (ed / "parties.toml").write_text(parties_toml, encoding="utf-8")
    if election_kinds_toml is not None:
        (ed / "election_kinds.toml").write_text(election_kinds_toml, encoding="utf-8")
    if council_toml is not None:
        (ed / "council.toml").write_text(council_toml, encoding="utf-8")
    return inst


def test_instance_loader_enforces_own_states_including_former_keys(
    tmp_path: Path,
    empty_catalogue: Path,
) -> None:
    """``load_elections_instance`` limits parties & election_kinds to current + former states."""
    # Foreign state in elections/parties.toml is refused through load_elections_instance.
    inst_foreign_party = _write_minimal_instance(
        tmp_path / "foreign_party",
        parties_toml="""
[[party]]
key = "gl-foreign"
short_name = "GLF"
name = "Grüne Liste Fremd"
kind = "voter_group"
aliases = ["Grüne Liste Fremd"]

[[alias_rules]]
label = "Grüne Liste"
key = "gl-foreign"
states = ["05"]
""",
    )
    with pytest.raises(InstanceConfigError, match="05"):
        load_elections_instance(inst_foreign_party, catalogue_dir=empty_catalogue)

    # Foreign state in elections/election_kinds.toml is refused through load_elections_instance.
    inst_foreign_kind = _write_minimal_instance(
        tmp_path / "foreign_kind",
        election_kinds_toml="""
[[contest_continuation]]
election_kind = "state"
from_contest = "single"
to_contest = "second_vote"
states = ["05"]
evidence = "Foreign state rule"
""",
    )
    with pytest.raises(InstanceConfigError, match="05"):
        load_elections_instance(inst_foreign_kind, catalogue_dir=empty_catalogue)

    # Former key state ("09") is accepted as an own state for both files; unrelated "05" still fails.
    inst_former_ok = _write_minimal_instance(
        tmp_path / "former_ok",
        ars="030990001001",
        former_ars="090990001001",
        parties_toml="""
[[party]]
key = "gl-former"
short_name = "GLF"
name = "Grüne Liste Alt"
kind = "voter_group"
aliases = ["Grüne Liste Alt"]

[[alias_rules]]
label = "Grüne Liste"
key = "gl-former"
states = ["09"]
""",
        election_kinds_toml="""
[[contest_continuation]]
election_kind = "state"
from_contest = "single"
to_contest = "second_vote"
states = ["09"]
evidence = "Former state rule"
""",
    )
    cfg = load_elections_instance(inst_former_ok, catalogue_dir=empty_catalogue)
    assert cfg.contest_continuations.rule_for("state", "single", "09") is not None


def test_instance_loader_passes_area_and_election_dates_to_council(
    tmp_path: Path,
    empty_catalogue: Path,
) -> None:
    """``load_elections_instance`` threads area and election_dates into ``load_council_config``."""
    # In state 01 with 1990 election date from sources.toml:
    # - "Grüne Liste" resolves via state 01 rule -> "grl" (needs area=inst.area)
    # - "FRAUEN" resolves via <= 1994-12-31 date rule -> "frauenpartei" (needs election_dates)
    inst_sh = _write_minimal_instance(
        tmp_path / "sh_council",
        ars="010550028099",
        sources_toml=_COUNCIL_1990_SOURCES,
        council_toml=_COUNCIL_1990,
    )
    cfg_sh = load_elections_instance(inst_sh, catalogue_dir=empty_catalogue)
    assert cfg_sh.council is not None
    by_group = {g.name: g.party_key for g in cfg_sh.council.seats.groups}
    assert by_group["Grüne Liste"] == "grl"
    assert by_group["FRAUEN"] == "frauenpartei"


@pytest.mark.parametrize(
    ("ars", "own_rule"),
    [
        ("010550028099", None),
        (
            "030990001001",
            """
[[party]]
key = "gl-eigen"
short_name = "GLE"
name = "Grüne Liste Eigen"
kind = "voter_group"
aliases = ["Grüne Liste Eigen"]

[[alias_rules]]
label = "Grüne Liste"
key = "gl-eigen"
states = ["03"]
""",
        ),
    ],
)
def test_records_freshness_reads_council_names_with_state_and_election_day(
    tmp_path: Path,
    empty_catalogue: Path,
    monkeypatch: pytest.MonkeyPatch,
    ars: str,
    own_rule: str | None,
) -> None:
    """The freshness check maps council names exactly as the instance loader does."""
    inst = _write_minimal_instance(
        tmp_path / "freshness_council",
        ars=ars,
        parties_toml=own_rule,
        sources_toml=_COUNCIL_1990_SOURCES,
        council_toml=_COUNCIL_1990,
    )
    seen: list[CouncilConfig | None] = []
    original = council_module.load_council_config

    def _spy(*args: Any, **kwargs: Any) -> CouncilConfig | None:
        seen.append(original(*args, **kwargs))
        return seen[-1]

    monkeypatch.setattr(council_module, "load_council_config", _spy)
    check_records_freshness(inst, today=date(2026, 12, 26), catalogue_dir=empty_catalogue)

    assert len(seen) == 1
    from_loader = load_elections_instance(inst, catalogue_dir=empty_catalogue).council
    assert from_loader is not None
    assert seen[0] is not None
    assert seen[0].seats == from_loader.seats
    by_group = {g.name: g.party_key for g in seen[0].seats.groups}
    assert by_group == {"Grüne Liste": "gl-eigen" if own_rule else "grl", "FRAUEN": "frauenpartei"}


def test_records_freshness_enforces_instance_own_states(tmp_path: Path) -> None:
    """``check_records_freshness`` refuses a foreign-state rule just as the instance loader does."""
    inst = _write_minimal_instance(
        tmp_path / "freshness_foreign",
        ars="030990001001",
        parties_toml="""
[[party]]
key = "gl-foreign"
short_name = "GLF"
name = "Grüne Liste Fremd"
kind = "voter_group"
aliases = ["Grüne Liste Fremd"]

[[alias_rules]]
label = "Grüne Liste"
key = "gl-foreign"
states = ["05"]
""",
    )
    with pytest.raises(InstanceConfigError, match="05"):
        check_records_freshness(inst, today=date(2026, 12, 26))


def test_overlapping_instance_rules_are_refused_for_both_names_and_ballot(tmp_path: Path) -> None:
    """Two overlapping rules inside one instance parties.toml or election_kinds.toml are refused."""
    dup_parties = tmp_path / "parties.toml"
    dup_parties.write_text(
        """
[[party]]
key = "gl-a"
short_name = "GLA"
name = "Grüne Liste A"
kind = "voter_group"
aliases = ["Grüne Liste A"]

[[party]]
key = "gl-b"
short_name = "GLB"
name = "Grüne Liste B"
kind = "voter_group"
aliases = ["Grüne Liste B"]

[[alias_rules]]
label = "Grüne Liste"
key = "gl-a"
states = ["03"]

[[alias_rules]]
label = "Grüne Liste"
key = "gl-b"
states = ["03"]
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match="overlapping"):
        load_party_registry(dup_parties, allowed_states=frozenset({"03"}))

    dup_kinds = tmp_path / "election_kinds.toml"
    dup_kinds.write_text(
        """
[[contest_continuation]]
election_kind = "state"
from_contest = "single"
to_contest = "second_vote"
states = ["03"]
evidence = "Rule 1"

[[contest_continuation]]
election_kind = "state"
from_contest = "single"
to_contest = "first_vote"
states = ["03"]
evidence = "Rule 2"
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match="overlapping"):
        load_contest_continuations(dup_kinds, allowed_states=frozenset({"03"}))


def test_other_state_hint_respects_rule_period() -> None:
    """An other-state rule whose date period does not cover election_date is not hinted."""
    reg = build_party_registry(
        [PartyIdentity("alp", "ALP", "Alpha Partei", "party", ("ALP",))],
        alias_rules=(
            AliasRule(
                label="Musterliste",
                key="alp",
                from_date=None,
                to_date=date(1990, 12, 31),
                states=("01",),
            ),
        ),
    )
    opt = OptionRow(1, "list", "Musterliste", "Musterliste", "D1")

    with pytest.raises(PartyMappingError) as inside:
        reg.for_election("state", state_prefix="03", election_date=date(1988, 5, 1)).lookup(opt)
    assert "01" in str(inside.value)

    with pytest.raises(PartyMappingError) as outside:
        reg.for_election("state", state_prefix="03", election_date=date(2000, 5, 1)).lookup(opt)
    assert "01" not in str(outside.value)


def test_resolve_prev_contest_enforces_joined_pairs_and_reference_availability_uses_per_slug_map() -> (
    None
):
    """``resolve_prev_contest`` checks ``joined_pairs`` and latest-availability uses per-slug maps."""
    tr = ActiveContestTransition(
        continuation=ContestContinuation("state", "single", "second_vote", "ev", states=("01",)),
        last_from_year=1998,
        first_to_year=2002,
        remapped_slugs=frozenset({"landtagswahl-1998"}),
        joined_pairs=frozenset({("landtagswahl-1998", "landtagswahl-2002")}),
        first_to_slugs=frozenset({"landtagswahl-2002"}),
    )
    active = {"state": tr}
    prev_map: dict[Any, str] = {"single": "prev_single"}

    assert (
        resolve_prev_contest(
            prev_map,
            "second_vote",
            "state",
            active,
            prev_slug="landtagswahl-1998",
            curr_slug="landtagswahl-2002",
        )
        == "prev_single"
    )
    assert (
        resolve_prev_contest(
            prev_map,
            "second_vote",
            "state",
            active,
            prev_slug="landtagswahl-1990",
            curr_slug="landtagswahl-1994",
        )
        is None
    )

    # reference_latest_contest_availability must respect contest_map_by_slug when contest_map is None.
    fake_rc = SimpleNamespace(
        kind="single",
        by_lookup_party={"alp": SimpleNamespace(votes=100, share_percent=50.0)},
        declared_party_keys=frozenset({"alp"}),
        group_labels=(),
    )
    fake_ref = SimpleNamespace(
        result_contests=(fake_rc,), ballot_box_contests=(), postal_contests=()
    )
    avail = reference_latest_contest_availability(
        {"landtagswahl-1994": fake_ref},
        {"second_vote": "landtagswahl-1994"},
        contest_map=None,
        contest_map_by_slug={"landtagswahl-1994": {"single": "second_vote"}},
    )
    assert avail["second_vote"].has_result is True
    assert "alp" in avail["second_vote"].parties_with_votes
