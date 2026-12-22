"""Unit tests for cross-source comparison checks (``finanzstatistik.compare``)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from finanzstatistik.answers import IndicatorRow
from finanzstatistik.compare import (
    CROSS_SOURCE_PAIRS,
    compare_indicator_rows,
    compare_observations,
    format_comparison_report,
    verify_tax_rate_agreement,
)

pytestmark = pytest.mark.unit


def _row(ars: str, year: int, indicator: str, value: str, source_key: str) -> IndicatorRow:
    return IndicatorRow(
        ars=ars,
        area_name="Musterstadt",
        fiscal_year=year,
        indicator=indicator,
        value=Decimal(value),
        unit="EUR_per_resident",
        source_key=source_key,
        source_title="Source",
        publisher="Publisher",
        licence="DL-DE-BY-2.0",
        official_url="https://example.invalid/file",
        sha256="a" * 64,
    )


def test_compare_observations_separates_rounding_from_real_differences() -> None:
    reports = compare_observations(
        {
            "debt_core_per_resident": {
                2020: Decimal("900.00"),
                2022: Decimal("1450.00"),
                2024: Decimal("1640.40"),
            },
            "wegweiser_debt_core_per_resident": {
                2020: Decimal("900"),
                2022: Decimal("1465"),
                2024: Decimal("1640"),
            },
            "property_tax_b_per_resident": {
                2022: Decimal("210.45"),
                2023: Decimal("215.90"),
            },
            "grundsteuer_b_per_resident": {
                2022: Decimal("210"),
                2023: Decimal("214"),
            },
        }
    )
    assert [r.pair.name for r in reports] == [p.name for p in CROSS_SOURCE_PAIRS]

    debt_rep, gb_rep, *_ = reports
    assert debt_rep.overlapping_years == (2020, 2022, 2024)
    # 2020 exact, 2024 within <= 0.50 rounding; only 2022 exceeds rounding.
    assert [c.fiscal_year for c in debt_rep.differences_above_rounding] == [2022]
    assert debt_rep.differences_above_rounding[0].difference == Decimal("-15.00")

    assert gb_rep.overlapping_years == (2022, 2023)
    assert [c.fiscal_year for c in gb_rep.differences_above_rounding] == [2023]
    assert gb_rep.differences_above_rounding[0].difference == Decimal("1.90")

    text = format_comparison_report(reports)
    assert "debt_per_resident" in text
    assert "2022: left=1450.00 right=1465 diff=-15.00" in text
    assert "2023: left=215.90 right=214 diff=+1.90" in text


def test_compare_observations_exact_rounding_boundary_is_not_reported() -> None:
    """A difference of exactly +/- 0.50 is within half-euro rounding; +/- 0.51 is reported (L4)."""
    debt_rep, *_ = compare_observations(
        {
            "debt_core_per_resident": {
                2020: Decimal("900.50"),
                2021: Decimal("900.51"),
                2022: Decimal("899.50"),
                2023: Decimal("899.49"),
            },
            "wegweiser_debt_core_per_resident": {
                2020: Decimal("900"),
                2021: Decimal("900"),
                2022: Decimal("900"),
                2023: Decimal("900"),
            },
        }
    )
    by_year = {c.fiscal_year: c for c in debt_rep.comparisons}
    assert by_year[2020].exceeds_rounding is False
    assert by_year[2021].exceeds_rounding is True
    assert by_year[2022].exceeds_rounding is False
    assert by_year[2023].exceeds_rounding is True
    assert [c.fiscal_year for c in debt_rep.differences_above_rounding] == [2021, 2023]


def test_compare_indicator_rows_refuses_ambiguous_multi_area_without_ars() -> None:
    rows = (
        _row("999950028028", 2024, "debt_core_per_resident", "1640.00", "debt"),
        _row("999950028028", 2024, "wegweiser_debt_core_per_resident", "1640.00", "ww"),
        _row("999950001001", 2024, "debt_core_per_resident", "500.00", "debt"),
    )
    with pytest.raises(ValueError, match=r"multiple areas"):
        compare_indicator_rows(rows)

    selected = compare_indicator_rows(rows, ars="999950028028")
    assert selected[0].overlapping_years == (2024,)
    assert selected[0].differences_above_rounding == ()


def test_cli_compare_subcommand_prints_cross_source_report(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``python -m finanzstatistik compare`` runs the cross-source check on a release (L6)."""
    from contextlib import nullcontext
    from datetime import UTC, datetime

    from finanzstatistik import __main__ as cli_mod
    from finanzstatistik.answers import PublishedFinanceStatsRelease
    from finanzstatistik.release import SourceInfo
    from malenter import config
    from malenter.freeze import ReleaseRow

    sample = PublishedFinanceStatsRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="finanzstatistik",
            label="2026-12-22.1",
            released_at=datetime(2026, 12, 22, 12, 0, tzinfo=UTC),
            licence="DL-DE-BY-2.0",
            ars="999950028028",
            area_name="Musterstadt",
            note=None,
        ),
        sources=(
            SourceInfo("debt", "Debt", "Pub", "https://example.invalid", "DL-DE-BY-2.0"),
            SourceInfo("ww", "WW", "Pub", "https://example.invalid", "CC0-1.0"),
        ),
        rows=(
            _row("999950028028", 2022, "debt_core_per_resident", "1450.00", "debt"),
            _row("999950028028", 2022, "wegweiser_debt_core_per_resident", "1465", "ww"),
        ),
    )
    monkeypatch.setattr(config, "database_url", lambda: "postgresql://u:p@localhost/db")
    monkeypatch.setattr(cli_mod.psycopg, "connect", lambda _url: nullcontext(object()))
    monkeypatch.setattr(
        cli_mod,
        "load_release",
        lambda _conn, release="latest": sample,
        raising=False,
    )

    rc = cli_mod.main(["compare", "--release", "latest"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "debt_per_resident" in out
    assert "2022: left=1450.00 right=1465 diff=-15.00" in out
    assert "property_tax_b_per_resident" in out


def test_verify_tax_rate_agreement_checks_exact_overlap_and_refuses_mismatch() -> None:
    """Budget-bylaw and Realsteuervergleich rates must match exactly on every overlapping year."""
    agreeing = {
        "bylaw_property_tax_a_rate": {
            2020: Decimal("325.00"),
            2024: Decimal("325.00"),
            2025: Decimal("515.00"),
        },
        "property_tax_a_rate": {2020: Decimal("325.00"), 2024: Decimal("325.00")},
        "bylaw_property_tax_b_rate": {
            2020: Decimal("415.00"),
            2024: Decimal("415.00"),
            2025: Decimal("575.00"),
        },
        "property_tax_b_rate": {2020: Decimal("415.00"), 2024: Decimal("415.00")},
        "bylaw_trade_tax_rate": {
            2020: Decimal("325.00"),
            2024: Decimal("325.00"),
            2025: Decimal("325.00"),
        },
        "trade_tax_rate": {2020: Decimal("325.00"), 2024: Decimal("325.00")},
    }
    reports = verify_tax_rate_agreement(agreeing)
    assert [r.pair.name for r in reports] == [
        "property_tax_a_rate",
        "property_tax_b_rate",
        "trade_tax_rate",
    ]
    for rep in reports:
        assert rep.overlapping_years == (2020, 2024)
        assert rep.differences_above_rounding == ()

    disagreeing = dict(agreeing)
    disagreeing["bylaw_property_tax_b_rate"] = {2020: Decimal("415.00"), 2024: Decimal("415.01")}
    with pytest.raises(ValueError, match=r"property_tax_b_rate 2024"):
        verify_tax_rate_agreement(disagreeing)
