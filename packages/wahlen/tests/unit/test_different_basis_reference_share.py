"""Unit tests for ``OptionResult.against[]`` when counting bases differ."""

from __future__ import annotations

from datetime import date

import pytest

from wahlen._references_notes import (
    REASON_DIFFERENT_AREA_BASIS,
    REASON_NOT_IN_REFERENCE,
    REASON_REFERENCE_MISSING_FIGURE,
    REASON_REFERENCE_UNKNOWN_BASIS,
)
from wahlen.aggregate import AggContest, AggOption
from wahlen.model import Basis, BilingualText, ContestRow, OptionRow
from wahlen.parties import load_party_registry
from wahlen.references import (
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
)
from wahlen.references_compare import build_against_for_option, prepare_reference

pytestmark = pytest.mark.unit


def _make_agg_contest(
    *,
    basis: Basis,
    options: tuple[tuple[int, str, str | None, int | None, float | None], ...],
    valid: int | None = 1000,
) -> AggContest:
    opt_rows = tuple(
        OptionRow(
            position=pos,
            kind="list",
            printed_name=short,
            printed_short=short,
            source_column=short,
        )
        for pos, short, _pkey, _votes, _share in options
    )
    contest = ContestRow(kind="second_vote", position=1, options=opt_rows)
    agg_opts = tuple(
        AggOption(
            option=opt_row,
            party_key=pkey,
            votes=votes,
            share_percent=share,
        )
        for opt_row, (_pos, _short, pkey, votes, share) in zip(opt_rows, options, strict=True)
    )
    by_party = {o.party_key: o for o in agg_opts if o.party_key is not None}
    return AggContest(
        contest=contest,
        basis=basis,
        leads=True,
        turnout={
            "basis": basis,
            "entitled": 1200,
            "voters": 1020,
            "invalid": 20,
            "valid": valid,
            "turnout_percent": None,
            "turnout_of_100": None,
            "ballot_box_percent": None,
            "with_card": None,
            "with_card_percent": None,
        },
        valid=valid,
        options=agg_opts,
        by_party=by_party,
    )


def _country_ref(
    *,
    basis: str = "all",
    cdu_votes: int | None = 600,
    csu_votes: int | None = 400,
    spd_votes: int | None = 800,
    fdp_votes: int | None = 200,
    valid: int | None = 2000,
) -> ReferenceTotalInput:
    area = ReferenceAreaDef(
        level="country",
        key="000000000000",
        name=BilingualText(de="Musterland", en="Sample Country"),
    )
    opts = (
        ReferenceOptionInput(1, "CDU", "CDU", "list", cdu_votes),
        ReferenceOptionInput(2, "CSU", "CSU", "list", csu_votes),
        ReferenceOptionInput(3, "SPD", "SPD", "list", spd_votes),
        ReferenceOptionInput(4, "FDP", "F.D.P.", "list", fdp_votes),
    )
    return ReferenceTotalInput(
        area=area,
        election_kind="federal",
        election_date=date(1976, 10, 3),
        round=1,
        source_key="ref-src",
        sha256="a" * 64,
        result_status="final",
        contests=(
            ReferenceContestInput(
                contest_kind="second_vote",
                contest_position=1,
                bases=(
                    ReferenceBasisInput(
                        basis=basis,  # type: ignore[arg-type]
                        districts=1,
                        entitled=2500,
                        entitled_with_card=None,
                        voters=2050,
                        voters_with_card=None,
                        invalid=50,
                        valid=valid,
                        options=opts,
                    ),
                ),
            ),
        ),
    )


def test_without_postal_carries_reference_name_share_reason_and_alliance_with_null_points() -> None:
    """When municipality is ``without_postal`` and reference is ``all``, carry share without points."""
    reg = load_party_registry()
    ref = prepare_reference(_country_ref(), reg)
    agg = _make_agg_contest(
        basis="without_postal",
        options=(
            (1, "CDU", "cdu", 500, 50.0),
            (2, "SPD", "spd", 400, 40.0),
            (3, "DKP", "dkp", 100, 10.0),
        ),
    )

    cdu_ag = build_against_for_option(agg.options[0], agg, references=(ref,))[0]
    assert cdu_ag["area_key"] == "000000000000"
    assert cdu_ag["name"] == "CDU/CSU"
    assert cdu_ag["share_percent"] == 50.0
    assert cdu_ag["points"] is None
    assert cdu_ag["reason"] is not None
    assert REASON_DIFFERENT_AREA_BASIS.de in cdu_ag["reason"]["de"]
    assert REASON_DIFFERENT_AREA_BASIS.en in cdu_ag["reason"]["en"]
    assert "CDU/CSU" in cdu_ag["reason"]["de"]
    assert "CDU/CSU" in cdu_ag["reason"]["en"]

    spd_ag = build_against_for_option(agg.options[1], agg, references=(ref,))[0]
    assert spd_ag["name"] == "SPD"
    assert spd_ag["share_percent"] == 40.0
    assert spd_ag["points"] is None
    assert spd_ag["reason"] == REASON_DIFFERENT_AREA_BASIS.to_dict()

    # Party that did not stand in the reference area keeps null.
    dkp_ag = build_against_for_option(agg.options[2], agg, references=(ref,))[0]
    assert dkp_ag["name"] is None
    assert dkp_ag["share_percent"] is None
    assert dkp_ag["points"] is None
    assert dkp_ag["reason"] == REASON_NOT_IN_REFERENCE.to_dict()


def test_other_refusals_keep_null_share_percent() -> None:
    """Withheld figures, unknown reference basis and ballot_box vs all keep ``share_percent: None``."""
    reg = load_party_registry()
    ref = prepare_reference(_country_ref(), reg)
    agg_wp = _make_agg_contest(
        basis="without_postal",
        options=((1, "SPD", "spd", 400, 40.0),),
    )

    # Own figure withheld / anomaly refusal keeps null.
    own_refusal = BilingualText(
        de="Stimmenanteile werden nicht berechnet.", en="Shares are withheld."
    )
    withheld_ag = build_against_for_option(
        agg_wp.options[0], agg_wp, references=(ref,), own_refusal=own_refusal
    )[0]
    assert withheld_ag["name"] is None
    assert withheld_ag["share_percent"] is None
    assert withheld_ag["points"] is None
    assert withheld_ag["reason"] == own_refusal.to_dict()

    # Reference figure missing keeps null share_percent.
    ref_missing = prepare_reference(_country_ref(spd_votes=None), reg)
    missing_ag = build_against_for_option(agg_wp.options[0], agg_wp, references=(ref_missing,))[0]
    assert missing_ag["share_percent"] is None
    assert missing_ag["points"] is None
    assert missing_ag["reason"] == REASON_REFERENCE_MISSING_FIGURE.to_dict()

    # Unknown reference basis keeps null.
    ref_unknown = prepare_reference(_country_ref(basis="unknown"), reg)
    unk_ag = build_against_for_option(agg_wp.options[0], agg_wp, references=(ref_unknown,))[0]
    assert unk_ag["name"] is None
    assert unk_ag["share_percent"] is None
    assert unk_ag["points"] is None
    assert unk_ag["reason"] == REASON_REFERENCE_UNKNOWN_BASIS.to_dict()

    # Place / ballot_box result beside an all-votes-only reference keeps null.
    agg_bb = _make_agg_contest(
        basis="ballot_box",
        options=((1, "SPD", "spd", 400, 40.0),),
    )
    bb_ag = build_against_for_option(agg_bb.options[0], agg_bb, references=(ref,))[0]
    assert bb_ag["name"] is None
    assert bb_ag["share_percent"] is None
    assert bb_ag["points"] is None
    assert bb_ag["reason"] == REASON_DIFFERENT_AREA_BASIS.to_dict()
