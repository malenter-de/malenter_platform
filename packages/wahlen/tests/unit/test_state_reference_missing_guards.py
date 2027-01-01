"""Guard unit tests for missing contests and extra parties in official state total checks."""

from __future__ import annotations

from datetime import date

import pytest

from election_files import ContestKind, ElectionKind
from wahlen.checks_reference import evaluate_reference_official_totals
from wahlen.model import BilingualText
from wahlen.parties import PartyIdentity, PartyRegistry, build_party_registry
from wahlen.references import (
    OfficialExpectedTotal,
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
)

pytestmark = pytest.mark.unit

SAMPLE_STATE = ReferenceAreaDef(
    level="state",
    key="910000000000",
    name=BilingualText(de="Musterland", en="Sample State"),
    prefix="91",
)


def _registry() -> PartyRegistry:
    return build_party_registry(
        [
            PartyIdentity("alp", "ALP", "Alpha Partei", "party", ("ALP",)),
            PartyIdentity("blp", "BLP", "Beta Partei", "party", ("BLP",)),
            PartyIdentity("clp", "CLP", "Gamma Partei", "party", ("CLP",)),
        ],
        unaligned_labels=frozenset({"Wählergruppen", "Einzelbewerber"}),
    )


def test_official_totals_fails_on_missing_contest_and_extra_party_in_file() -> None:
    """Missing contest in file and extra party absent from official table both fail the check."""
    reg = _registry()
    ref_missing_contest = ReferenceTotalInput(
        area=SAMPLE_STATE,
        election_kind="state",
        election_date=date(2020, 5, 10),
        round=1,
        source_key="src-ltw-2020",
        sha256="a" * 64,
        result_status="final",
        contests=(
            ReferenceContestInput(
                "first_vote",
                1,
                (
                    ReferenceBasisInput(
                        "all",
                        4,
                        2000,
                        300,
                        1010,
                        300,
                        10,
                        1000,
                        (
                            ReferenceOptionInput(1, "ALP", "ALP", "candidate", 600),
                            ReferenceOptionInput(2, "BLP", "BLP", "candidate", 400),
                        ),
                    ),
                ),
            ),
        ),
        reader="state_workbook_totals 0.1.0",
        filename="ltw_2020.xlsx",
    )
    cat_two: dict[tuple[str, ElectionKind, int, ContestKind], OfficialExpectedTotal] = {
        ("910000000000", "state", 2020, "first_vote"): OfficialExpectedTotal(
            area_key="910000000000",
            election_kind="state",
            year=2020,
            contest_kind="first_vote",
            official_url=None,
            report="Report_2020.pdf",
            page=7,
            sha256="b" * 64,
            entitled=2000,
            voters=1010,
            invalid=10,
            valid=1000,
            votes_by_party={"alp": 600, "blp": 400},
        ),
        ("910000000000", "state", 2020, "second_vote"): OfficialExpectedTotal(
            area_key="910000000000",
            election_kind="state",
            year=2020,
            contest_kind="second_vote",
            official_url=None,
            report="Report_2020.pdf",
            page=7,
            sha256="b" * 64,
            entitled=2000,
            voters=1010,
            invalid=10,
            valid=1000,
            votes_by_party={"alp": 550, "blp": 450},
        ),
    }
    miss_out = evaluate_reference_official_totals(
        [ref_missing_contest], party_registry=reg, official_totals=cat_two
    )
    assert miss_out is not None and miss_out.status == "failed" and miss_out.passed is False
    assert miss_out.note is not None and "missing contest 'second_vote'" in miss_out.note

    ref_extra_party = ReferenceTotalInput(
        area=SAMPLE_STATE,
        election_kind="state",
        election_date=date(2020, 5, 10),
        round=1,
        source_key="src-ltw-2020",
        sha256="a" * 64,
        result_status="final",
        contests=(
            ReferenceContestInput(
                "single",
                1,
                (
                    ReferenceBasisInput(
                        "all",
                        4,
                        2000,
                        300,
                        1010,
                        300,
                        10,
                        1000,
                        (
                            ReferenceOptionInput(1, "ALP", "ALP", "list", 600),
                            ReferenceOptionInput(2, "BLP", "BLP", "list", 350),
                            ReferenceOptionInput(3, "CLP", "CLP", "list", 50),
                        ),
                    ),
                ),
            ),
        ),
        reader="state_workbook_totals 0.1.0",
        filename="ltw_2020.xlsx",
    )
    cat_no_clp: dict[tuple[str, ElectionKind, int, ContestKind], OfficialExpectedTotal] = {
        ("910000000000", "state", 2020, "single"): OfficialExpectedTotal(
            area_key="910000000000",
            election_kind="state",
            year=2020,
            contest_kind="single",
            official_url=None,
            report="Report_2020.pdf",
            page=7,
            sha256="b" * 64,
            entitled=2000,
            voters=1010,
            invalid=10,
            valid=1000,
            votes_by_party={"alp": 600, "blp": 350},
        ),
    }
    extra_out = evaluate_reference_official_totals(
        [ref_extra_party], party_registry=reg, official_totals=cat_no_clp
    )
    assert extra_out is not None and extra_out.status == "failed" and extra_out.passed is False
    assert extra_out.note is not None and "party clp: got 50, official None" in extra_out.note
