"""Unit tests for the Wegweiser Kommune finances CSV reader."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from finanzstatistik.indicators import UnknownIndicatorError
from finanzstatistik.wegweiser_reader import (
    WegweiserError,
    WegweiserObservation,
    read_wegweiser_csv,
)


@pytest.mark.unit
def test_read_wegweiser_csv_parses_header_years_german_numbers_and_ka(
    tmp_path: Path,
    build_wegweiser_csv: Any,
) -> None:
    """Reader extracts municipality header, header years (not filename), German decimals and k.A."""
    # Filename deliberately carries a different year range to prove years come from the header.
    csv_path = build_wegweiser_csv(
        tmp_path / "export_1999-2000.csv",
        municipality_header="Musterstadt (im Landkreis Musterkreis)",
        column_municipality="Musterstadt",
        years=(2022, 2023, 2024),
        indicator_rows=[
            ("Einzahlungen lfd. Verwaltung (Euro je Einwohner:in)", ("1.234", "2.345", "789")),
            ("Primärsaldo (Euro je Einwohner:in)", ("-55", "0", "314")),
            ("Investitionskredite % zum Vorjahr (%)", ("k.A.", "-25,5", "18,5")),
            ("Hebesatz Grundsteuer B (v.H.)", ("k.A.", "333", "444")),
            ("Verschuldung im Kernhaushalt (Euro je Einwohner:in)", ("1.250", "1.350", "1.450")),
        ],
    )

    result = read_wegweiser_csv(csv_path)
    assert result.municipality == "Musterstadt (im Landkreis Musterkreis)"
    assert result.years == (2022, 2023, 2024)
    assert len(result.records) == 15

    by_key = {(obs.indicator, obs.fiscal_year): obs for obs in result.records}
    assert by_key[("current_receipts_per_resident", 2022)] == WegweiserObservation(
        indicator="current_receipts_per_resident",
        unit="EUR_per_resident",
        fiscal_year=2022,
        value=Decimal("1234"),
    )
    assert by_key[("primary_balance_per_resident", 2022)].value == Decimal("-55")
    assert by_key[("debt_investment_credits_yoy_pct", 2022)].value is None
    assert by_key[("debt_investment_credits_yoy_pct", 2023)].value == Decimal("-25.5")
    assert by_key[("debt_investment_credits_yoy_pct", 2024)].value == Decimal("18.5")
    assert by_key[("hebesatz_grundsteuer_b", 2022)].value is None
    assert by_key[("hebesatz_grundsteuer_b", 2024)] == WegweiserObservation(
        indicator="hebesatz_grundsteuer_b",
        unit="percent",
        fiscal_year=2024,
        value=Decimal("444"),
    )
    assert by_key[("wegweiser_debt_core_per_resident", 2024)].value == Decimal("1450")


@pytest.mark.unit
def test_read_wegweiser_csv_refuses_unknown_indicator_row_naming_the_row(
    tmp_path: Path,
    build_wegweiser_csv: Any,
) -> None:
    """An indicator row absent from the catalogue fails the read and names the offending row."""
    csv_path = build_wegweiser_csv(
        tmp_path / "unknown_row.csv",
        years=(2023, 2024),
        indicator_rows=[
            ("Grundsteuer B (Euro je Einwohner:in)", ("215", "225")),
            ("Neu eingeführter Indikator (Euro je Einwohner:in)", ("10", "20")),
        ],
    )

    with pytest.raises(UnknownIndicatorError, match=r"Neu eingeführter Indikator"):
        read_wegweiser_csv(csv_path)


@pytest.mark.unit
def test_read_wegweiser_csv_refuses_malformed_headers_numbers_and_multi_municipality_files(
    tmp_path: Path,
    build_wegweiser_csv: Any,
) -> None:
    """Malformed headers, multi-municipality columns, bad numbers and missing files fail cleanly."""
    with pytest.raises(WegweiserError, match=r"not found"):
        read_wegweiser_csv(tmp_path / "missing.csv")

    bad_num = build_wegweiser_csv(
        tmp_path / "bad_num.csv",
        years=(2024,),
        indicator_rows=[("Grundsteuer B (Euro je Einwohner:in)", ("12.34",))],
    )
    with pytest.raises(WegweiserError, match=r"12\.34"):
        read_wegweiser_csv(bad_num)

    # Multi-municipality export (different municipality labels in year headers)
    multi = tmp_path / "multi.csv"
    multi.write_bytes(
        (
            "Finanzen\r\n"
            "Musterstadt (im Landkreis Musterkreis)\r\n"
            "\r\n"
            'Indikatoren;"2024\nMusterstadt";"2024\nNachbarstadt"\r\n'
            "Grundsteuer B (Euro je Einwohner:in);215;225\r\n"
        ).encode("latin-1")
    )
    with pytest.raises(WegweiserError, match=r"multiple municipalities|duplicate year"):
        read_wegweiser_csv(multi)

    # Missing Indikatoren header row
    no_header = tmp_path / "no_header.csv"
    no_header.write_bytes(b"Finanzen\r\nMusterstadt\r\n\r\nFoo;2024\r\n")
    with pytest.raises(WegweiserError, match=r"Indikatoren"):
        read_wegweiser_csv(no_header)

    # Missing municipality header line
    no_muni = tmp_path / "no_muni.csv"
    no_muni.write_bytes(
        (
            "Finanzen\r\n"
            "\r\n"
            'Indikatoren;"2024\nMusterstadt"\r\n'
            "Grundsteuer B (Euro je Einwohner:in);215\r\n"
        ).encode("latin-1")
    )
    with pytest.raises(WegweiserError, match=r"municipality"):
        read_wegweiser_csv(no_muni)
