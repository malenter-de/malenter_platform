"""Evidence-block validation and note emission for printed-report transcriptions.

Kept separate from :mod:`election_files.report_transcription` so evidence checks
stay isolated from core row parsing. Knows no municipality, state, year, or
party.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from election_files._report_transcription_checks import (
    check_pdf_page_bound,
    opt_nonneg_int,
    opt_str,
    req_mapping,
    req_str,
)
from election_files.reading import ElectionFileError, ReadingNote


def extract_evidence_notes(
    evidence: Mapping[str, Any],
    *,
    report_file: str,
    pdf_page_count: int,
    notes: list[ReadingNote],
) -> tuple[str | None, str | None, bool, bool]:
    """Validate evidence blocks, emit remark notes, and return postal/amt/election_kind flags."""
    postal_basis: str | None = None
    postal_reason: str | None = None
    has_amt_evidence = False
    has_election_kind_evidence = False

    if "election_kind" in evidence and evidence["election_kind"] is not None:
        ek_ctx = f"{report_file}:evidence.election_kind"
        ek = req_mapping(evidence["election_kind"], ctx=ek_ctx)
        quote = req_str(ek, "quote", ctx=ek_ctx)
        pdf_p = opt_nonneg_int(ek.get("pdf_page"), ctx=f"{ek_ctx}.pdf_page")
        if not pdf_p:
            raise ElectionFileError(f"{report_file}: evidence.election_kind requires pdf_page")
        check_pdf_page_bound(pdf_p, pdf_page_count=pdf_page_count, ctx=f"{ek_ctx}.pdf_page")
        has_election_kind_evidence = True
        notes.append(
            ReadingNote(
                code="source_remark",
                message=f"Election kind evidence: {quote}",
                source_ref=f"{report_file}:pdf p.{pdf_p}",
            )
        )

    if "postal" in evidence and evidence["postal"] is not None:
        po_ctx = f"{report_file}:evidence.postal"
        po = req_mapping(evidence["postal"], ctx=po_ctx)
        postal_basis = req_str(po, "basis", ctx=po_ctx)
        if postal_basis not in ("included", "excluded", "unknown"):
            raise ElectionFileError(
                f"{report_file}: evidence.postal.basis must be included, excluded, or unknown"
            )
        postal_reason = opt_str(po, "reason", ctx=po_ctx)
        quote = opt_str(po, "quote", ctx=po_ctx)
        pdf_p = opt_nonneg_int(po.get("pdf_page"), ctx=f"{po_ctx}.pdf_page")
        if pdf_p is not None:
            check_pdf_page_bound(pdf_p, pdf_page_count=pdf_page_count, ctx=f"{po_ctx}.pdf_page")
        if postal_basis == "unknown" and not postal_reason:
            raise ElectionFileError(
                f"{report_file}: evidence.postal with basis 'unknown' requires a non-empty reason"
            )
        if postal_basis in ("included", "excluded") and not (quote and pdf_p):
            raise ElectionFileError(
                f"{report_file}: evidence.postal with basis {postal_basis!r} requires "
                "quote and pdf_page"
            )
        ref = f"{report_file}:pdf p.{pdf_p}" if pdf_p else report_file
        notes.append(
            ReadingNote(
                code="source_remark",
                message=f"Postal basis ({postal_basis}): {postal_reason or quote}",
                source_ref=ref,
            )
        )

    if "amt_equivalence" in evidence and evidence["amt_equivalence"] is not None:
        ae_ctx = f"{report_file}:evidence.amt_equivalence"
        ae = req_mapping(evidence["amt_equivalence"], ctx=ae_ctx)
        quote = req_str(ae, "quote", ctx=ae_ctx)
        pdf_p = opt_nonneg_int(ae.get("pdf_page"), ctx=f"{ae_ctx}.pdf_page")
        if not pdf_p:
            raise ElectionFileError(f"{report_file}: evidence.amt_equivalence requires pdf_page")
        check_pdf_page_bound(pdf_p, pdf_page_count=pdf_page_count, ctx=f"{ae_ctx}.pdf_page")
        has_amt_evidence = True
        notes.append(
            ReadingNote(
                code="source_remark",
                message=f"Amt equivalence: {quote}",
                source_ref=f"{report_file}:pdf p.{pdf_p}",
            )
        )

    return postal_basis, postal_reason, has_amt_evidence, has_election_kind_evidence
