"""Unit tests verifying structured note fields round-trip through SQL INSERT and SELECT."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from wahlen.checks import AcceptedCheck
from wahlen.db_read import read_election_inputs_from_db
from wahlen.load import load_election_input
from wahlen.model import BilingualText, NoteRow
from wahlen.references import (
    ReferenceAreaDef,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
)

pytestmark = pytest.mark.unit


def test_fake_db_projects_sql_note_columns_and_roundtrips_all_note_fields(
    invented_municipality: Any,
    fake_wahlen_conn_factory: Any,
) -> None:
    """Fake DB projects only SQL-selected note columns and load/read preserves all 7 fields."""
    conn = fake_wahlen_conn_factory()

    # 1. Verify FakeWahlenConn projects the exact columns named in SELECT on both note tables
    #    so dropping a column from production SELECT SQL cannot hide behind a hardcoded 7-tuple.
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO wahlen.note "
            "(load_id, position, code, message, source_ref, partner_area, partner_number, amount, contest) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (1, 1, "merged_ballot_box", "m", "f:1", "031590016016", "002", -5, "first_vote"),
        )
        short_note = cur.execute(
            "SELECT code, message, source_ref FROM wahlen.note WHERE load_id = %s ORDER BY position ASC",
            (1,),
        ).fetchall()
        assert short_note == [("merged_ballot_box", "m", "f:1")]

        cur.execute(
            "INSERT INTO wahlen.reference_note "
            "(reference_load_id, position, code, message, source_ref, partner_area, partner_number, amount, contest) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (1, 1, "ballots_voters_mismatch", "r", "f:2", None, None, -12, "first_vote"),
        )
        short_ref = cur.execute(
            "SELECT code, message, source_ref FROM wahlen.reference_note "
            "WHERE reference_load_id = %s ORDER BY position ASC",
            (1,),
        ).fetchall()
        assert short_ref == [("ballots_voters_mismatch", "r", "f:2")]

    # 2. Full load -> read round-trip of wahlen.note and wahlen.reference_note structured fields.
    conn2 = fake_wahlen_conn_factory()
    bundle = invented_municipality
    src_decl = next(
        s for decl in bundle.cfg.elections for s in decl.sources if s.meta.id == "ni-btw-2025"
    )
    expected_notes = (
        NoteRow(
            code="merged_ballot_box",
            message="rewritten merge prose",
            source_ref="btw25.csv:line 2",
            partner_area=bundle.ars,
            partner_number="002",
        ),
        NoteRow(
            code="votes_sum_mismatch",
            message="rewritten mismatch prose",
            source_ref="btw25.csv:line 3",
            amount=-3,
            contest="first_vote",
        ),
    )
    expected_ref_notes = (
        NoteRow(
            code="ballots_voters_mismatch",
            message="rewritten ref mismatch prose",
            source_ref="btw25.csv:line 99",
            amount=-80,
            contest="first_vote",
        ),
        NoteRow(
            code="municipality_level_mixed_postal",
            message="rewritten mixed postal prose",
            source_ref="btw25.csv",
            contest="first_vote",
        ),
    )
    ref_input = ReferenceTotalInput(
        area=ReferenceAreaDef(
            level="country",
            key="000000000000",
            name=bundle.federal_primary.title,
        ),
        election_kind=bundle.federal_primary.kind,
        election_date=bundle.federal_primary.election_date,
        round=bundle.federal_primary.round,
        source_key=src_decl.meta.id,
        sha256=src_decl.meta.sha256,
        result_status=bundle.federal_primary.result_status,
        contests=(
            ReferenceContestInput(
                contest_kind="first_vote",
                contest_position=1,
                bases=(
                    ReferenceBasisInput(
                        basis="all",
                        districts=2,
                        entitled=300,
                        entitled_with_card=50,
                        voters=200,
                        voters_with_card=40,
                        invalid=2,
                        valid=198,
                        options=(
                            ReferenceOptionInput(
                                option_position=1,
                                printed_name="CDU",
                                printed_short="CDU",
                                option_kind="list",
                                votes=100,
                            ),
                            ReferenceOptionInput(
                                option_position=2,
                                printed_name="SPD",
                                printed_short="SPD",
                                option_kind="list",
                                votes=98,
                            ),
                        ),
                    ),
                ),
            ),
        ),
        notes=expected_ref_notes,
        reader="federal_zip_totals 0.1.0",
        filename="btw25_wbz.zip",
    )
    inp = replace(
        bundle.federal_primary,
        notes=(*bundle.federal_primary.notes, *expected_notes),
        references=(ref_input,),
    )
    cfg = replace(
        bundle.cfg,
        accepted_checks=(
            *bundle.cfg.accepted_checks,
            AcceptedCheck(
                election="bundestagswahl-2025",
                check="reference_official_total",
                reason=BilingualText(de="Synthetischer Test.", en="Synthetic test."),
            ),
        ),
    )
    res = load_election_input(
        conn2,
        inp,
        cfg=cfg,
        publisher_source=bundle.publisher_source,
        source_decl=src_decl,
        filename="btw25_wbz.zip",
        sha256=src_decl.meta.sha256,
        file_bytes=2048,
        fetched_at="2026-12-25",
    )
    assert res.action == "inserted"

    read_back = read_election_inputs_from_db(conn2, ars=bundle.ars)
    assert len(read_back) == 1
    got = read_back[0]
    assert got.notes == inp.notes
    for got_note, want_note in zip(got.notes, inp.notes, strict=True):
        assert (
            got_note.code,
            got_note.message,
            got_note.source_ref,
            got_note.partner_area,
            got_note.partner_number,
            got_note.amount,
            got_note.contest,
        ) == (
            want_note.code,
            want_note.message,
            want_note.source_ref,
            want_note.partner_area,
            want_note.partner_number,
            want_note.amount,
            want_note.contest,
        )

    assert len(got.references) == 1
    assert got.references[0].notes == expected_ref_notes
    for got_rn, want_rn in zip(got.references[0].notes, expected_ref_notes, strict=True):
        assert (
            got_rn.code,
            got_rn.message,
            got_rn.source_ref,
            got_rn.partner_area,
            got_rn.partner_number,
            got_rn.amount,
            got_rn.contest,
        ) == (
            want_rn.code,
            want_rn.message,
            want_rn.source_ref,
            want_rn.partner_area,
            want_rn.partner_number,
            want_rn.amount,
            want_rn.contest,
        )
