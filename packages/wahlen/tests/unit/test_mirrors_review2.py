"""Regression and guard tests for round-2 review findings of ``wa-history-mirrors``."""

from __future__ import annotations

import importlib.util
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from wahlen._anomaly_texts import (
    REASON_PREV_SINGLE_CANDIDATES_SUM_ONLY,
    REASON_PREV_VOTER_GROUPS_SUM_ONLY,
    printed_sum_reason_for_missing_option,
)
from wahlen._references_notes import (
    REASON_REFERENCE_MIXED_POSTAL,
    ballots_voters_mismatch_reason,
)
from wahlen.anomalies import inspect_anomalies
from wahlen.answers import get_election, get_place, prepare_wahlen_data
from wahlen.db_read import read_election_inputs_from_db
from wahlen.instance import load_elections_instance
from wahlen.load import load_election_input
from wahlen.math_rules import REASON_NOT_ON_BALLOT
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    NoteRow,
    OptionRow,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)
from wahlen.parties import PartyIdentity, PartyRegistry, load_party_registry
from wahlen.places import parse_places_config
from wahlen.references import (
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
)

pytestmark = pytest.mark.unit

BASE_REG = load_party_registry()


def _load_fake_release_conn_cls() -> type[Any]:
    path = Path(__file__).resolve().parents[1] / "fake_wahlen_release_db.py"
    spec = importlib.util.spec_from_file_location("_wahlen_fake_release_db_r2", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.FakeWahlenReleaseConn


def _places(*groups: tuple[str, list[str]]) -> Any:
    return parse_places_config(
        {
            "place": [
                {
                    "slug": slug,
                    "name": slug.title(),
                    "units": [
                        {
                            "elections": {"from": date(1990, 1, 1)},
                            "numbers": nums,
                            "evidence": {"de": f"Beleg für {slug}", "en": f"Evidence for {slug}"},
                        }
                    ],
                }
                for slug, nums in groups
            ]
        },
        Path("places.toml"),
    )


def _registry_with_local_vg() -> PartyRegistry:
    vg = PartyIdentity(
        key="fwg-muster",
        short_name="FWG",
        name="Freie Wählergemeinschaft Muster",
        kind="voter_group",
        aliases=("FWG Muster", "FWG"),
    )
    return PartyRegistry(
        parties_by_key={**BASE_REG.parties_by_key, vg.key: vg},
        alias_to_key={**BASE_REG.alias_to_key, "FWG Muster": vg.key, "FWG": vg.key},
        unaligned_labels=BASE_REG.unaligned_labels,
        alliances_by_key=BASE_REG.alliances_by_key,
        member_to_alliance=BASE_REG.member_to_alliance,
        alias_rules_by_label=BASE_REG.alias_rules_by_label,
    )


def test_ballots_voters_mismatch_counts_distinct_rows_and_does_not_sum_across_contests() -> None:
    """Finding 4: multi-contest mismatches count distinct rows and never add ballots across votes."""
    two_rows_both_votes = (
        NoteRow(
            "ballots_voters_mismatch",
            "Invalid (5) + valid (325) = 330 differs from voters (400) by -70 (first_vote)",
            "btw80.csv:line 10",
        ),
        NoteRow(
            "ballots_voters_mismatch",
            "Invalid (5) + valid (325) = 330 differs from voters (400) by -70 (second_vote)",
            "btw80.csv:line 10",
        ),
        NoteRow(
            "ballots_voters_mismatch",
            "Invalid (5) + valid (385) = 390 differs from voters (400) by -10 (first_vote)",
            "btw80.csv:line 11",
        ),
        NoteRow(
            "ballots_voters_mismatch",
            "Invalid (5) + valid (385) = 390 differs from voters (400) by -10 (second_vote)",
            "btw80.csv:line 11",
        ),
    )
    multi = ballots_voters_mismatch_reason(two_rows_both_votes)
    assert multi is not None
    assert "In 2 Zeilen" in multi.de
    assert "In 2 rows" in multi.en
    assert "160" not in multi.de and "160" not in multi.en
    assert "Erststimmen" in multi.de and "Zweitstimmen" in multi.de
    assert "first votes" in multi.en and "second votes" in multi.en
    assert "80" in multi.de and "80" in multi.en

    single_contest = (
        NoteRow(
            "ballots_voters_mismatch",
            "Invalid (5) + valid (325) = 330 differs from voters (400) by -70 (first_vote)",
            "btw80.csv:line 10",
        ),
        NoteRow(
            "ballots_voters_mismatch",
            "Invalid (5) + valid (385) = 390 differs from voters (400) by -10 (first_vote)",
            "btw80.csv:line 11",
        ),
    )
    one = ballots_voters_mismatch_reason(single_contest)
    assert one is not None
    assert "In 2 Zeilen" in one.de and "Erststimmen" in one.de and "80" in one.de
    assert "In 2 rows" in one.en and "first votes" in one.en and "80" in one.en


def test_history_series_ignores_zero_vote_group_as_printed_sum(helpers: Any) -> None:
    """Finding 1 (round 3): group with 0 votes in place A and 40 in B must not mask A's absence."""
    reg = _registry_with_local_vg()
    pl = _places(("a", ["1"]), ("b", ["2"]))

    def _unit(num: str, slug: str, votes: tuple[tuple[int, int], ...]) -> UnitRow:
        valid = sum(v for _, v in votes)
        tr = TurnoutRow(
            entitled=valid + 100,
            entitled_without_card=valid + 80,
            entitled_with_card=20,
            entitled_added=0,
            voters=valid + 5,
            voters_without_card=valid - 10,
            voters_ballot_box_with_card=0,
            voters_postal=15,
            invalid=5,
            valid=valid,
        )
        return UnitRow(
            area_key=helpers.invented_ars,
            number=num,
            printed_name=f"Saal {num}",
            kind="ballot_box",
            postal_mode="included",
            source_ref=f"{slug}:u{num}",
            contests=(UnitContestRow("single", 1, tr, tuple(VoteRow(p, v) for p, v in votes)),),
        )

    e_prev = ElectionInput(
        slug="kreiswahl-2003",
        kind="district_council",
        election_date=date(2003, 3, 2),
        round=1,
        title=helpers.make_election("kreiswahl-2003").title,
        result_status="final",
        sources=(helpers.make_source("src-kreiswahl-2003"),),
        contests=(
            ContestRow(
                "single",
                1,
                (
                    OptionRow(1, "list", "CDU", "CDU", "D1"),
                    OptionRow(2, "list", "SPD", "SPD", "D2"),
                    OptionRow(3, "group", "Wählergruppen", "Wählergruppen", "D3"),
                ),
            ),
        ),
        units=(
            _unit("1", "kreiswahl-2003", ((1, 150), (2, 100), (3, 0))),
            _unit("2", "kreiswahl-2003", ((1, 140), (2, 110), (3, 40))),
        ),
        printed_totals=(),
        notes=(),
    )
    e_curr = ElectionInput(
        slug="kreiswahl-2008",
        kind="district_council",
        election_date=date(2008, 5, 25),
        round=1,
        title=helpers.make_election("kreiswahl-2008").title,
        result_status="final",
        sources=(helpers.make_source("src-kreiswahl-2008"),),
        contests=(
            ContestRow(
                "single",
                1,
                (
                    OptionRow(1, "list", "CDU", "CDU", "D1"),
                    OptionRow(2, "list", "SPD", "SPD", "D2"),
                    OptionRow(3, "list", "FWG Muster", "FWG Muster", "D3"),
                ),
            ),
        ),
        units=(
            _unit("1", "kreiswahl-2008", ((1, 130), (2, 90), (3, 20))),
            _unit("2", "kreiswahl-2008", ((1, 120), (2, 95), (3, 30))),
        ),
        printed_totals=(),
        notes=(),
    )
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(e_prev, e_curr),
        places_config=pl,
        party_registry=reg,
    )
    # Place A (0 votes for Wählergruppen in 2003) -> REASON_NOT_ON_BALLOT in place series AND election
    place_a = get_place(data, helpers.invented_ars, "a")
    dc_a = next(k for k in place_a["kinds"] if k["kind"] == "district_council")
    fwg_a = next(s for s in dc_a["series"] if s["party"]["key"] == "fwg-muster")
    assert fwg_a["points"][0]["comparison"]["reason"] == REASON_NOT_ON_BALLOT.to_dict()

    det = get_election(data, helpers.invented_ars, "kreiswahl-2008")
    el_pa = next(p for p in det["places"] if p["slug"] == "a")
    el_fwg_a = next(o for o in el_pa["contests"][0]["options"] if o["party_key"] == "fwg-muster")
    assert el_fwg_a["comparison"]["reason"] == REASON_NOT_ON_BALLOT.to_dict()

    # Contrast: Place B (40 votes for Wählergruppen in 2003) -> voter-groups printed-sum reason
    place_b = get_place(data, helpers.invented_ars, "b")
    dc_b = next(k for k in place_b["kinds"] if k["kind"] == "district_council")
    fwg_b = next(s for s in dc_b["series"] if s["party"]["key"] == "fwg-muster")
    assert fwg_b["points"][0]["comparison"]["reason"] == REASON_PREV_VOTER_GROUPS_SUM_ONLY.to_dict()


def test_single_candidate_printed_sum_reason_triggers_for_candidates_only() -> None:
    """Finding 7.2: EzB/Einzelbewerber sum triggers for candidate options and not list options."""
    assert (
        printed_sum_reason_for_missing_option(
            ("EzB",),
            party_kind="party",
            option_kind="candidate",
        )
        == REASON_PREV_SINGLE_CANDIDATES_SUM_ONLY
    )
    assert (
        printed_sum_reason_for_missing_option(
            ("Einzelbewerber",),
            party_kind=None,
            option_kind="candidate",
        )
        == REASON_PREV_SINGLE_CANDIDATES_SUM_ONLY
    )
    assert (
        printed_sum_reason_for_missing_option(
            ("EzB",),
            party_kind="party",
            option_kind="list",
        )
        is None
    )


def test_intra_municipality_overflow_requires_voters_within_entitled_and_counts_entitled_added(
    helpers: Any,
) -> None:
    """Finding 7.3 & 7.4: muni_voters <= muni_entitled and entitled_added (A3) are both enforced."""

    def _u(
        num: str,
        *,
        postal_mode: Any,
        entitled: int,
        with_card: int,
        added: int,
        voters: int,
        postal: int,
        ref: str,
    ) -> UnitRow:
        return UnitRow(
            area_key=helpers.invented_ars,
            number=num,
            printed_name=f"Saal {num}",
            kind="ballot_box",
            postal_mode=postal_mode,
            source_ref=ref,
            contests=(
                UnitContestRow(
                    "second_vote",
                    1,
                    TurnoutRow(
                        entitled=entitled,
                        entitled_without_card=entitled - with_card - added,
                        entitled_with_card=with_card,
                        entitled_added=added,
                        voters=voters,
                        voters_without_card=voters - postal,
                        voters_ballot_box_with_card=0,
                        voters_postal=postal,
                        invalid=0,
                        valid=voters,
                    ),
                    (VoteRow(1, voters),),
                ),
            ),
        )

    # 7.3: sum(B2b)=26 <= sum(A2)=30, BUT sum(B)=210 > sum(A)=200 -> NOT intra-municipality!
    units_over_entitled = (
        _u(
            "1",
            postal_mode=None,
            entitled=100,
            with_card=10,
            added=0,
            voters=120,
            postal=11,
            ref="f:r1",
        ),
        _u(
            "2",
            postal_mode="included",
            entitled=100,
            with_card=20,
            added=0,
            voters=90,
            postal=15,
            ref="f:r2",
        ),
    )
    anom_over = inspect_anomalies(
        (NoteRow("collects_other_postal_votes", "11 > 10", "f:r1"),),
        units_over_entitled,
    )
    assert anom_over.has_intra_municipality_postal_overflow is False
    assert anom_over.has_collects_other_postal is True

    # 7.4: sum(A2)=30 < sum(B2b)=37 <= sum(A2+A3)=40, sum(B)=390 <= sum(A)=600 -> intra-municipality!
    units_with_added = (
        _u(
            "1",
            postal_mode=None,
            entitled=300,
            with_card=20,
            added=10,
            voters=200,
            postal=25,
            ref="f:r1",
        ),
        _u(
            "2",
            postal_mode="included",
            entitled=300,
            with_card=10,
            added=0,
            voters=190,
            postal=12,
            ref="f:r2",
        ),
    )
    anom_added = inspect_anomalies(
        (NoteRow("collects_other_postal_votes", "25 > 20", "f:r1"),),
        units_with_added,
    )
    assert anom_added.has_intra_municipality_postal_overflow is True
    assert anom_added.has_collects_other_postal is False


def test_db_read_attaches_note_to_second_source(invented_municipality: Any) -> None:
    """Finding 7.5: read_election_inputs_from_db attaches source_notes to second_sources too."""
    bundle = invented_municipality
    cfg = load_elections_instance(bundle.instance_dir)
    fed_decl = next(d for d in cfg.elections if d.slug == bundle.federal_primary.slug)
    prim_src_decl = next(s for s in fed_decl.sources if s.meta.role == "primary")
    sec_src_decl = next(s for s in fed_decl.sources if s.meta.role == "second_source")

    conn = _load_fake_release_conn_cls()()
    conn.register_dataset("wahlen", "CC-BY-4.0")
    load_election_input(
        conn,
        replace(bundle.federal_primary, sources=(prim_src_decl.meta,)),
        cfg=cfg,
        publisher_source=bundle.publisher_source,
        source_decl=prim_src_decl,
        filename="btw25_wbz.zip",
        sha256=prim_src_decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    load_election_input(
        conn,
        replace(bundle.federal_second, sources=(sec_src_decl.meta,)),
        cfg=cfg,
        publisher_source=bundle.publisher_source,
        source_decl=sec_src_decl,
        filename="btw25_second.xlsx",
        sha256=sec_src_decl.meta.sha256,
        file_bytes=1024,
        fetched_at="2026-12-25",
    )
    sec_note = BilingualText(
        de="Zweitquellen-Hinweis aus der Instanz.",
        en="Second-source provenance note from instance.",
    )
    loaded = read_election_inputs_from_db(
        conn,
        ars=cfg.area.ars,
        source_notes={sec_src_decl.meta.id: sec_note},
    )
    assert len(loaded) == 1
    assert len(loaded[0].second_sources) == 1
    assert loaded[0].second_sources[0].sources[0].note == sec_note


def test_mixed_postal_reference_reason_applies_only_to_mixed_contest(helpers: Any) -> None:
    """Finding 7.6: municipality_level_mixed_postal on first_vote must not label second_vote as mixed."""
    pl = _places(("a", ["1"]))
    opts = (
        OptionRow(1, "list", "CDU", "CDU", "D1"),
        OptionRow(2, "list", "SPD", "SPD", "D2"),
    )
    c1 = ContestRow("first_vote", 1, opts)
    c2 = ContestRow("second_vote", 2, opts)
    u_bb = UnitRow(
        area_key=helpers.invented_ars,
        number="1",
        printed_name="Saal 1",
        kind="ballot_box",
        postal_mode="separate",
        source_ref="e:u1",
        contests=(
            UnitContestRow(
                "first_vote",
                1,
                TurnoutRow(200, 180, 20, 0, 140, 140, 0, 0, 2, 138),
                (VoteRow(1, 80), VoteRow(2, 58)),
            ),
            UnitContestRow(
                "second_vote",
                2,
                TurnoutRow(200, 180, 20, 0, 140, 140, 0, 0, 2, 138),
                (VoteRow(1, 75), VoteRow(2, 63)),
            ),
        ),
    )
    u_post = UnitRow(
        area_key=helpers.invented_ars,
        number="900",
        printed_name="Briefwahl",
        kind="postal",
        postal_mode="postal",
        source_ref="e:p",
        contests=(
            UnitContestRow(
                "first_vote",
                1,
                TurnoutRow(0, 0, 0, 0, 20, 0, 0, 20, 0, 20),
                (VoteRow(1, 12), VoteRow(2, 8)),
            ),
            UnitContestRow(
                "second_vote",
                2,
                TurnoutRow(0, 0, 0, 0, 20, 0, 0, 20, 0, 20),
                (VoteRow(1, 10), VoteRow(2, 10)),
            ),
        ),
    )
    ref_in = ReferenceTotalInput(
        area=ReferenceAreaDef(
            key="000000000000",
            level="country",
            name=BilingualText(de="Deutschland", en="Germany"),
            prefix="",
        ),
        election_kind="federal",
        election_date=date(1994, 10, 16),
        round=1,
        source_key="bwl-1994",
        sha256="b" * 64,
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
                        (
                            ReferenceOptionInput(1, "CDU", "CDU", "list", 400),
                            ReferenceOptionInput(2, "SPD", "SPD", "list", 390),
                        ),
                    ),
                ),
            ),
            ReferenceContestInput(
                "second_vote",
                2,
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
                        (
                            ReferenceOptionInput(1, "CDU", "CDU", "list", 410),
                            ReferenceOptionInput(2, "SPD", "SPD", "list", 380),
                        ),
                    ),
                ),
            ),
        ),
        notes=(
            NoteRow(
                "municipality_level_mixed_postal",
                "first_vote mixes municipality rows with and without postal votes",
                None,
            ),
        ),
    )
    el = ElectionInput(
        slug="bundestagswahl-1994",
        kind="federal",
        election_date=date(1994, 10, 16),
        round=1,
        title=helpers.make_election("bundestagswahl-1994").title,
        result_status="final",
        sources=(helpers.make_source("bwl-1994"),),
        contests=(c1, c2),
        units=(u_bb, u_post),
        printed_totals=(),
        notes=(),
        references=(ref_in,),
    )
    data = prepare_wahlen_data(
        release=helpers.test_release,
        area=helpers.invented_area,
        elections=(el,),
        places_config=pl,
        party_registry=BASE_REG,
    )
    det = get_election(data, helpers.invented_ars, "bundestagswahl-1994")
    # Ballot-box place compares against Germany reference that only has basis='all'.
    pa = det["places"][0]
    by_kind = {c["kind"]: c for c in pa["contests"]}
    ref_first = next(
        a for a in by_kind["first_vote"]["options"][0]["against"] if a["area_key"] == "000000000000"
    )
    ref_second = next(
        a
        for a in by_kind["second_vote"]["options"][0]["against"]
        if a["area_key"] == "000000000000"
    )
    assert ref_first["reason"] == REASON_REFERENCE_MIXED_POSTAL.to_dict()
    assert ref_second["reason"] != REASON_REFERENCE_MIXED_POSTAL.to_dict()
