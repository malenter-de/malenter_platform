"""Unit tests for municipal budget bylaw tax-rate readers (``bylaw_reader``)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from finanzstatistik.bylaw_reader import (
    BylawTaxRatesError,
    read_bylaw_pdf,
    read_bylaw_transcription,
)

pytestmark = pytest.mark.unit


def _bylaw_page_items(
    *,
    year: int = 2026,
    area_phrase: str = "der Gemeinde Musterstadt",
    rate_a: str = "515%",
    rate_b: str = "575%",
    rate_gw: str = "325%",
    label_a: str = "a) für die land- und forstwirtschaftlichen Betriebe (Grundsteuer A)",
    label_b: str = "b) für die Grundstücke (Grundsteuer B)",
    label_gw: str = "2. Gewerbesteuer",
    heading: str = "Haushaltssatzung",
    include_gw: bool = True,
) -> list[tuple[float, float, str]]:
    items: list[tuple[float, float, str]] = [
        (250.5, 560.5, heading),
        (190.5, 545.5, f"{area_phrase} für das Haushaltsjahr {year}"),
        (
            50.5,
            515.5,
            "Aufgrund § 77 der Gemeindeordnung sowie § 25 Grundsteuergesetz und "
            "§ 16 Gewerbesteuergesetz wird folgende Haushaltssatzung erlassen:",
        ),
        (260.5, 400.5, "§ 3"),
        (
            50.5,
            380.5,
            "Die Hebesätze für die Realsteuern werden nach § 25 Grundsteuergesetzt und "
            "§ 16 Gewerbesteuergestz festgesetzt:",
        ),
        (50.5, 360.5, "1. Grundsteuer"),
        (65.5, 345.5, label_a),
        (460.5, 345.5, rate_a),
        (65.5, 330.5, label_b),
        (460.5, 330.5, rate_b),
    ]
    if include_gw:
        items.extend(
            [
                (50.5, 315.5, label_gw),
                (460.5, 315.5, rate_gw),
            ]
        )
    items.extend(
        [
            (260.5, 285.5, "§ 4"),
            (50.5, 265.5, "Der Höchstbetrag beträgt 20.000 EUR."),
            (50.5, 230.5, "Ausgefertigt: Musterstadt, 13.02.2026"),
        ]
    )
    return items


def test_read_bylaw_pdf_standalone_and_embedded_plan_pages(
    tmp_path: Path,
    build_text_pdf: Any,
) -> None:
    """Reads both standalone page-1 bylaws and plan-embedded bylaws (tolerating kerning/typos)."""
    standalone = build_text_pdf(
        tmp_path / "bylaw_2026.pdf",
        pages=[
            _bylaw_page_items(
                year=2026,
                label_a="für die land- und forstwirtschaftlichen Betriebe (Grundsteuerr A)",
                rate_a="515%",
                rate_b="575%",
                rate_gw="325%",
            )
        ],
    )
    parsed = read_bylaw_pdf(standalone)
    assert parsed.fiscal_year == 2026
    assert parsed.page == 1
    assert parsed.area_name == "der Gemeinde Musterstadt"
    assert parsed.property_tax_a_rate_pct == Decimal("515.00")
    assert parsed.property_tax_b_rate_pct == Decimal("575.00")
    assert parsed.trade_tax_rate_pct == Decimal("325.00")
    assert parsed.to_indicator_values() == (
        ("bylaw_property_tax_a_rate", Decimal("515.00")),
        ("bylaw_property_tax_b_rate", Decimal("575.00")),
        ("bylaw_trade_tax_rate", Decimal("325.00")),
    )

    embedded = build_text_pdf(
        tmp_path / "plan_2021.pdf",
        pages=[
            [(200.0, 500.0, "Gemeinde Musterstadt Haushaltsplan 2021")],
            [(50.0, 500.0, "Inhaltsverzeichnis")],
            _bylaw_page_items(
                year=2021,
                area_phrase="der Gem einde Musterstadt",
                label_gw="2. Gew erbesteuer",
                rate_a="325 v.H.",
                rate_b="415,5 %",
                rate_gw="325 %",
            ),
        ],
    )
    parsed_plan = read_bylaw_pdf(embedded)
    assert parsed_plan.fiscal_year == 2021
    assert parsed_plan.page == 3
    assert parsed_plan.property_tax_a_rate_pct == Decimal("325.00")
    assert parsed_plan.property_tax_b_rate_pct == Decimal("415.50")
    assert parsed_plan.trade_tax_rate_pct == Decimal("325.00")


def test_read_bylaw_pdf_refuses_scanned_cid_supplementary_incomplete_or_ambiguous(
    tmp_path: Path,
    build_text_pdf: Any,
) -> None:
    """Scanned, CID-garbled, supplementary, incomplete, or multi-bylaw PDFs fail loudly."""
    empty_scan = build_text_pdf(tmp_path / "scan.pdf", pages=[[]])
    with pytest.raises(BylawTaxRatesError, match=r"no readable budget bylaw"):
        read_bylaw_pdf(empty_scan)

    cid_garbled = build_text_pdf(
        tmp_path / "cid.pdf",
        pages=[[(50.0, 500.0, " ".join(f"(cid:{i})" for i in range(1, 20)))]],
    )
    with pytest.raises(BylawTaxRatesError, match=r"CID-encoded"):
        read_bylaw_pdf(cid_garbled)

    supplementary = build_text_pdf(
        tmp_path / "supp.pdf",
        pages=[_bylaw_page_items(heading="1. Nachtragshaushaltssatzung")],
    )
    with pytest.raises(BylawTaxRatesError, match=r"no readable budget bylaw"):
        read_bylaw_pdf(supplementary)

    incomplete = build_text_pdf(
        tmp_path / "incomplete.pdf",
        pages=[_bylaw_page_items(include_gw=False)],
    )
    with pytest.raises(BylawTaxRatesError, match=r"missing trade_tax"):
        read_bylaw_pdf(incomplete)

    ambiguous = build_text_pdf(
        tmp_path / "two_bylaws.pdf",
        pages=[_bylaw_page_items(year=2025), _bylaw_page_items(year=2026)],
    )
    with pytest.raises(BylawTaxRatesError, match=r"multiple budget bylaw"):
        read_bylaw_pdf(ambiguous)


def test_read_bylaw_pdf_refuses_drafts_placeholder_dates_and_alternative_supplement_headings(
    tmp_path: Path,
    build_text_pdf: Any,
) -> None:
    """M3: drafts (Entwurf / placeholder date xx.xx.xxxx) and any Nachtrag heading are refused."""
    draft_date_items = _bylaw_page_items(year=2021)
    draft_date_items[2] = (
        50.5,
        515.5,
        "Aufgrund § 77 der Gemeindeordnung wird nach Beschluss der Gemeindevertretung "
        "vom xx.xx.xxxx folgende Haushaltssatzung erlassen:",
    )
    draft_date_pdf = build_text_pdf(tmp_path / "draft_date.pdf", pages=[draft_date_items])
    with pytest.raises(BylawTaxRatesError, match=r"no readable budget bylaw|draft"):
        read_bylaw_pdf(draft_date_pdf)

    entwurf_pdf = build_text_pdf(
        tmp_path / "entwurf.pdf",
        pages=[_bylaw_page_items(heading="Entwurf Haushaltssatzung")],
    )
    with pytest.raises(BylawTaxRatesError, match=r"no readable budget bylaw|draft"):
        read_bylaw_pdf(entwurf_pdf)

    alt_supp_pdf = build_text_pdf(
        tmp_path / "alt_supp.pdf",
        pages=[_bylaw_page_items(heading="1. Nachtrag zur Haushaltssatzung")],
    )
    with pytest.raises(BylawTaxRatesError, match=r"no readable budget bylaw|supplementary"):
        read_bylaw_pdf(alt_supp_pdf)


def test_read_bylaw_transcription_validates_dual_evidence_and_refuses_malformed(
    tmp_path: Path,
) -> None:
    """Transcriptions require hash, page and a second printed place as corroborating evidence."""
    header = (
        "year,ars,area_name,document_filename,document_sha256,document_bytes,page,"
        "property_tax_a_rate,property_tax_b_rate,trade_tax_rate,"
        "evidence_document,evidence_sha256,evidence_page\n"
    )
    good = tmp_path / "bylaw_scans.csv"
    good.write_text(
        header + f"2020,999950028028,Musterstadt,plan_2020.pdf,{'a' * 64},123456,2,"
        f"325,415,325,plan_2021.pdf,{'b' * 64},45\n"
        # Same PDF, different page (e.g. preliminary report inside the same plan) is also valid.
         + f"2025,999950028028,Musterstadt,plan_2025.pdf,{'c' * 64},234567,4,"
        f"515,575,325,plan_2025.pdf,{'c' * 64},60\n",
        encoding="utf-8",
    )
    rows = read_bylaw_transcription(good)
    assert [r.fiscal_year for r in rows] == [2020, 2025]
    assert rows[0].page == 2
    assert rows[0].evidence_document == "plan_2021.pdf"
    assert rows[0].evidence_page == 45
    assert rows[1].rates.property_tax_b_rate_pct == Decimal("575.00")

    # Evidence pointing to the exact same (sha256, page) as the scanned bylaw is refused.
    same_place = tmp_path / "same_place.csv"
    same_place.write_text(
        header + f"2025,999950028028,Musterstadt,plan_2025.pdf,{'c' * 64},234567,4,"
        f"515,575,325,plan_2025.pdf,{'c' * 64},4\n",
        encoding="utf-8",
    )
    with pytest.raises(BylawTaxRatesError, match=r"second-place evidence"):
        read_bylaw_transcription(same_place)

    # Missing evidence hash is refused.
    missing_ev = tmp_path / "missing_ev.csv"
    missing_ev.write_text(
        header + f"2025,999950028028,Musterstadt,plan_2025.pdf,{'c' * 64},234567,4,"
        "515,575,325,plan_2025.pdf,,60\n",
        encoding="utf-8",
    )
    with pytest.raises(BylawTaxRatesError, match=r"evidence_sha256"):
        read_bylaw_transcription(missing_ev)

    # Empty transcription (header only) is refused.
    empty = tmp_path / "empty.csv"
    empty.write_text(header, encoding="utf-8")
    with pytest.raises(BylawTaxRatesError, match=r"no data rows"):
        read_bylaw_transcription(empty)
