"""Unit tests for the Realsteuervergleich XLSX and transcription CSV readers."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from finanzstatistik.realsteuer_reader import (
    RealTaxError,
    read_real_tax_transcription,
    read_real_tax_workbook,
)

pytestmark = pytest.mark.unit


def _synthetic_xlsx_row(
    *,
    key: str = "028",
    name: str = "Musterstadt",
    residents: int = 10000,
    ga_rate: int = 300,
    ga_base: int = 20000,
    gb_rate: int = 400,
    gb_base: int = 300000,
    gw_rate: int = 350,
    gw_base: int = 420000,
    inc_share: int = 2500000,
    vat_share: int = 160000,
    levy: int = 200000,
    cap_total: int = 2850000,
    cap_trade: int = 1600000,
    gb_rev_override: Any = None,
) -> tuple[Any, ...]:
    ga_rev = ga_base * ga_rate // 100
    gb_rev = gb_base * gb_rate // 100 if gb_rev_override is None else gb_rev_override
    gw_rev = gw_base * gw_rate // 100
    real_total = ga_rev + (gb_base * gb_rate // 100) + gw_rev
    strength = cap_total + inc_share + vat_share - levy
    pr_total = round(real_total / residents, 2)
    pr_cap = round(cap_total / residents, 2)
    pr_strength = round(strength / residents, 2)
    return (
        key,
        name,
        ga_rev,
        ga_rate,
        ga_base,
        gb_rev,
        gb_rate,
        gb_base,
        gw_rev,
        gw_rate,
        gw_base,
        real_total,
        cap_total,
        cap_trade,
        inc_share,
        vat_share,
        levy,
        strength,
        pr_total,
        pr_cap,
        pr_strength,
        residents,
    )


def _write_transcription_csv(path: Path, rows: list[dict[str, str]]) -> Path:
    cols = [
        "year",
        "ars",
        "name",
        "document_filename",
        "document_sha256",
        "document_bytes",
        "pages",
        "ga",
        "ga_rate",
        "ga_base",
        "gb",
        "gb_rate",
        "gb_base",
        "gw",
        "gw_rate",
        "gw_base",
        "real_total",
        "shares",
        "levy",
        "capacity_total",
        "capacity_trade",
        "strength",
        "per_res_total",
        "per_res_capacity",
        "per_res_strength",
        "residents",
    ]
    lines = [",".join(cols)]
    for row in rows:
        lines.append(",".join(row[c] for c in cols))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _valid_transcription_row(**overrides: str) -> dict[str, str]:
    base = {
        "year": "2008",
        "ars": "999950028028",
        "name": "Musterstadt",
        "document_filename": "L_II_7_j08_S.pdf",
        "document_sha256": "a" * 64,
        "document_bytes": "1234567",
        "pages": "24-25",
        "ga": "60000",
        "ga_rate": "300",
        "ga_base": "20000",
        "gb": "1200000",
        "gb_rate": "400",
        "gb_base": "300000",
        "gw": "1470000",
        "gw_rate": "350",
        "gw_base": "420000",
        "real_total": "2730000",
        "shares": "2660000",
        "levy": "200000",
        "capacity_total": "2850000",
        "capacity_trade": "1600000",
        "strength": "5310000",
        "per_res_total": "273.00",
        "per_res_capacity": "285.00",
        "per_res_strength": "531.00",
        "residents": "10000",
    }
    base.update(overrides)
    return base


def test_read_real_tax_workbook_parses_cities_districts_and_revised_markers(
    tmp_path: Path,
    build_real_tax_workbook: Any,
) -> None:
    city_row = _synthetic_xlsx_row(key="001", name="Kreisfreie Stadt", residents=50000)
    district_hdr = ("055", "Kreis Musterkreis", *(None,) * 20)
    # Revised value with leading 'r ' marker (as in corrected L II 7 editions).
    mun_row = _synthetic_xlsx_row(key="028", name="Musterstadt", gb_rev_override="r 1 200 000")

    xlsx = build_real_tax_workbook(
        tmp_path / "realsteuer_2022.xlsx",
        year=2022,
        rows=[city_row, district_hdr, mun_row],
    )
    wb = read_real_tax_workbook(xlsx)
    assert wb.fiscal_year == 2022
    assert wb.key_kind == "district_mun"
    assert [r.key for r in wb.records] == ["001000", "055028"]

    rec = wb.records[1]
    assert rec.name == "Musterstadt"
    assert rec.gb_revenue_eur == Decimal("1200000")
    assert rec.property_tax_b_per_resident_eur == Decimal("120.00")
    assert rec.shared_taxes_share_eur == Decimal("2660000")
    assert rec.income_tax_share_eur == Decimal("2500000")
    assert rec.turnover_tax_share_eur == Decimal("160000")
    assert rec.tax_strength_total_eur == Decimal("5310000")
    assert rec.tax_strength_per_resident_eur == Decimal("531.00")

    indicators = dict(rec.to_indicator_values())
    assert len(indicators) == 16
    assert indicators["property_tax_b_per_resident"] == Decimal("120.00")
    assert indicators["shared_taxes_share"] == Decimal("2660000")


def test_read_real_tax_workbook_refuses_unknown_header_and_bad_sum(
    tmp_path: Path,
    build_real_tax_workbook: Any,
) -> None:
    bad_head = build_real_tax_workbook(
        tmp_path / "bad_head.xlsx",
        year=2022,
        extra_header_col="Unbekannte Steuer",
        rows=[("55", "Kreis Musterkreis", *(None,) * 20), _synthetic_xlsx_row()],
    )
    with pytest.raises(RealTaxError, match=r"unrecognised|unbekannte steuer"):
        read_real_tax_workbook(bad_head)

    # Break real_total by 500 EUR
    broken = list(_synthetic_xlsx_row())
    broken[11] = int(broken[11]) + 500
    bad_sum = build_real_tax_workbook(
        tmp_path / "bad_sum.xlsx",
        year=2022,
        rows=[("55", "Kreis Musterkreis", *(None,) * 20), tuple(broken)],
    )
    with pytest.raises(RealTaxError, match=r"real_total|sum"):
        read_real_tax_workbook(bad_sum)


def test_read_real_tax_transcription_validates_all_checks_and_metadata(tmp_path: Path) -> None:
    good = _write_transcription_csv(tmp_path / "good.csv", [_valid_transcription_row()])
    rows = read_real_tax_transcription(good)
    assert len(rows) == 1
    row = rows[0]
    assert row.fiscal_year == 2008
    assert row.ars == "999950028028"
    assert row.document_sha256 == "a" * 64
    assert row.pages == "24-25"
    assert row.record.income_tax_share_eur is None
    assert row.record.turnover_tax_share_eur is None
    assert row.record.shared_taxes_share_eur == Decimal("2660000")
    # 14 indicators (no separate income/turnover split in 2004-2011 scanned PDFs).
    assert len(row.record.to_indicator_values()) == 14


@pytest.mark.parametrize(
    ("overrides", "pattern"),
    [
        ({"document_sha256": "not-a-sha"}, r"sha256"),
        ({"pages": "bad-pages"}, r"pages"),
        (
            {"ga": "60010", "real_total": "2730010", "per_res_total": "273.00"},
            r"property tax A.*base.*rate",
        ),
        (
            {"gb": "1200010", "real_total": "2730010", "per_res_total": "273.00"},
            r"property tax B.*base.*rate",
        ),
        (
            {"gw": "1470010", "real_total": "2730010", "per_res_total": "273.00"},
            r"trade tax.*base.*rate",
        ),
        ({"real_total": "2730099"}, r"real_total|sum"),
        ({"strength": "5310005", "per_res_strength": "531.00"}, r"strength"),
        ({"per_res_total": "273.99"}, r"real_total per resident"),
        ({"per_res_capacity": "285.99"}, r"capacity per resident"),
        ({"per_res_strength": "531.99"}, r"strength per resident"),
    ],
)
def test_read_real_tax_transcription_refuses_broken_row(
    tmp_path: Path,
    overrides: dict[str, str],
    pattern: str,
) -> None:
    bad = _write_transcription_csv(tmp_path / "bad.csv", [_valid_transcription_row(**overrides)])
    with pytest.raises(RealTaxError, match=pattern):
        read_real_tax_transcription(bad)


def test_read_real_tax_workbook_refuses_dot_marker_instead_of_zero(
    tmp_path: Path,
    build_real_tax_workbook: Any,
) -> None:
    """A '.' cell means 'unknown or secret' in the legend and must not silently become 0 (L3)."""
    dot_row = list(_synthetic_xlsx_row())
    # Set gb_rate (index 6) and gb_base (index 7) to '.' while leaving revenue printed.
    dot_row[6] = "."
    dot_row[7] = "."
    xlsx = build_real_tax_workbook(
        tmp_path / "dot_marker.xlsx",
        year=2022,
        rows=[("55", "Kreis Musterkreis", *(None,) * 20), tuple(dot_row)],
    )
    with pytest.raises(RealTaxError, match=r"invalid number"):
        read_real_tax_workbook(xlsx)
