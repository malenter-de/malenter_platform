"""Unit tests for cross-source comparison checks (``finanzstatistik.compare``)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from finanzstatistik.answers import IndicatorRow, PublishedFinanceStatsRelease, SeriesBreakRow
from finanzstatistik.compare import (
    CROSS_SOURCE_PAIRS,
    check_break_text_amounts,
    check_release_break_amounts,
    compare_indicator_rows,
    compare_observations,
    extract_break_amount_pairs,
    extract_break_amounts,
    extract_break_rate_changes,
    find_unrecognised_break_numbers,
    format_comparison_report,
    verify_tax_rate_agreement,
)
from finanzstatistik.instance import load_all_sources
from finanzstatistik.release import SourceInfo
from malenter.freeze import ReleaseRow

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


def test_extract_and_check_break_text_amounts_on_synthetic_release() -> None:
    """Break-amount checker extracts DE/EN amounts and catches drift against released values."""
    de_tsd = "Ab 2010 entfallen 1.234 Tsd. Euro der insgesamt 4.567 Tsd. Euro auf Kassenkredite."
    en_tsd = "From 2010, 1,234 of the 4,567 thousand EUR total are cash credits."
    assert extract_break_amounts(de_tsd, "de") == (Decimal("1234000"), Decimal("4567000"))
    assert extract_break_amounts(en_tsd, "en") == (Decimal("1234000"), Decimal("4567000"))

    de_eur = "Ab 2010 entfallen 111 von 333 Euro je Einwohnerin und Einwohner auf Kredite."
    en_eur = "From 2010, 111 of the 333 EUR per resident are liquidity credits."
    assert extract_break_amounts(de_eur, "de") == (Decimal("111"), Decimal("333"))
    assert extract_break_amounts(en_eur, "en") == (Decimal("111"), Decimal("333"))

    # Years without a currency unit are never mistaken for amounts.
    assert extract_break_amounts("Ab 2013 gilt der Zensus 2011 statt 1987.", "de") == ()
    assert extract_break_amounts("From 2013 onward, the 2011 census replaces 1987.", "en") == ()

    values = {
        ("demo_debt", 2010): (Decimal("1234000"), Decimal("4567000")),
        ("demo_ww", 2010): (Decimal("111"), Decimal("333")),
    }
    assert (
        check_break_text_amounts(
            [
                ("demo_debt", 2010, de_tsd, en_tsd),
                ("demo_ww", 2010, de_eur, en_eur),
            ],
            values,
        )
        == ()
    )

    # Perturbed amount is caught.
    bad_de = "Ab 2010 entfallen 1.234 Tsd. Euro der insgesamt 4.568 Tsd. Euro auf Kassenkredite."
    bad_en = "From 2010, 1,234 of the 4,568 thousand EUR total are cash credits."
    mismatches = check_break_text_amounts([("demo_debt", 2010, bad_de, bad_en)], values)
    assert len(mismatches) == 1
    assert mismatches[0].amount == Decimal("4568000")

    # Mismatched DE vs EN amounts are caught.
    drift = check_break_text_amounts([("demo_debt", 2010, de_tsd, bad_en)], values)
    assert len(drift) == 1
    assert "different amounts" in drift[0].reason


def test_checked_in_instance_break_texts_agree_between_de_and_en() -> None:
    """Every checked-in instance's [[breaks]] entries cite the same amounts in DE and EN."""
    repo_root = Path(__file__).resolve().parents[4]
    instances_root = repo_root / "instances"
    checked = 0
    for inst_dir in sorted(instances_root.iterdir()):
        if not (inst_dir / "instance.toml").is_file():
            continue
        for source in load_all_sources(inst_dir).values():
            for brk in source.breaks:
                checked += 1
                assert find_unrecognised_break_numbers(brk.text_de, "de") == (), (
                    f"{source.toml_path} ({brk.fiscal_year}): unrecognised DE numbers in {brk.text_de!r}"
                )
                assert find_unrecognised_break_numbers(brk.text_en, "en") == (), (
                    f"{source.toml_path} ({brk.fiscal_year}): unrecognised EN numbers in {brk.text_en!r}"
                )
                assert extract_break_rate_changes(brk.text_de, "de") == (
                    extract_break_rate_changes(brk.text_en, "en")
                ), f"{source.toml_path} ({brk.fiscal_year}): DE and EN rate changes differ"
                de_amounts = [a.normalize() for a in extract_break_amounts(brk.text_de, "de")]
                en_amounts = [a.normalize() for a in extract_break_amounts(brk.text_en, "en")]
                assert de_amounts == en_amounts, (
                    f"{source.toml_path} ({brk.fiscal_year}): DE amounts {de_amounts} != EN {en_amounts}"
                )
                for part, total in extract_break_amount_pairs(brk.text_de, "de"):
                    assert part <= total, (
                        f"{source.toml_path} ({brk.fiscal_year}): part {part} > total {total}"
                    )
                for part, total in extract_break_amount_pairs(brk.text_en, "en"):
                    assert part <= total, (
                        f"{source.toml_path} ({brk.fiscal_year}): part {part} > total {total}"
                    )
    assert checked > 0


def test_check_break_text_amounts_catches_swapped_pairs_and_unrelated_indicators() -> None:
    """Swapped DE/EN order, inverted part/total, or amounts from unrelated indicators fail (L4)."""
    # 1. DE and EN list the same two numbers in opposite order.
    de_ok = "Ab 2010 entfallen 1.234 Tsd. Euro der insgesamt 4.567 Tsd. Euro auf Kassenkredite."
    en_swapped = "From 2010, 4,567 of the 1,234 thousand EUR total are cash credits."
    values = {("demo_debt", 2010): (Decimal("1234000"), Decimal("4567000"))}
    assert check_break_text_amounts([("demo_debt", 2010, de_ok, en_swapped)], values) != ()

    # 2. Both languages swap part and total (part > total).
    de_swapped = (
        "Ab 2010 entfallen 4.567 Tsd. Euro der insgesamt 1.234 Tsd. Euro auf Kassenkredite."
    )
    assert check_break_text_amounts([("demo_debt", 2010, de_swapped, en_swapped)], values) != ()

    de_eur_swapped = "Ab 2010 entfallen 333 von 111 Euro je Einwohnerin und Einwohner auf Kredite."
    en_eur_swapped = "From 2010, 333 of the 111 EUR per resident are liquidity credits."
    eur_values = {("demo_ww", 2010): (Decimal("111"), Decimal("333"))}
    assert (
        check_break_text_amounts(
            [("demo_ww", 2010, de_eur_swapped, en_eur_swapped)],
            eur_values,
        )
        != ()
    )

    # 3. Amounts match only unrelated indicators of the same source and year, not the break's own.
    release_meta = ReleaseRow(
        release_id=1,
        dataset_id="finanzstatistik",
        label="2026-12-22.1",
        released_at=datetime(2026, 12, 22, 12, 0, tzinfo=UTC),
        licence="DL-DE-BY-2.0",
        ars="999950028028",
        area_name="Musterstadt",
        note=None,
    )
    en_ok = "From 2010, 1,234 of the 4,567 thousand EUR total are cash credits."
    unrelated_release = PublishedFinanceStatsRelease(
        release=release_meta,
        sources=(
            SourceInfo("demo_debt", "Debt", "Pub", "https://example.invalid", "DL-DE-BY-2.0"),
        ),
        rows=(
            _row("999950028028", 2010, "debt_core_total", "7770000", "demo_debt"),
            _row("999950028028", 2010, "debt_cash_credits_total", "1234000", "demo_debt"),
            _row("999950028028", 2010, "debt_non_public_total", "4567000", "demo_debt"),
        ),
        breaks=(
            SeriesBreakRow(
                ars="999950028028",
                indicator="debt_core_total",
                source_key="demo_debt",
                fiscal_year=2010,
                kind="definition",
                text_de=de_ok,
                text_en=en_ok,
            ),
        ),
    )
    assert check_release_break_amounts(unrelated_release) != ()

    # When the total matches the break's declared indicator and the part matches another
    # indicator of the same source and year, the check passes.
    valid_release = PublishedFinanceStatsRelease(
        release=release_meta,
        sources=(
            SourceInfo("demo_debt", "Debt", "Pub", "https://example.invalid", "DL-DE-BY-2.0"),
        ),
        rows=(
            _row("999950028028", 2010, "debt_core_total", "4567000", "demo_debt"),
            _row("999950028028", 2010, "debt_cash_credits_total", "1234000", "demo_debt"),
        ),
        breaks=(
            SeriesBreakRow(
                ars="999950028028",
                indicator="debt_core_total",
                source_key="demo_debt",
                fiscal_year=2010,
                kind="definition",
                text_de=de_ok,
                text_en=en_ok,
            ),
            SeriesBreakRow(
                ars="999950028028",
                indicator="debt_core_per_resident",
                source_key="demo_debt",
                fiscal_year=2010,
                kind="definition",
                text_de=de_ok,
                text_en=en_ok,
            ),
        ),
    )
    assert check_release_break_amounts(valid_release) == ()


def test_extract_and_check_break_amounts_handles_alternate_units_and_rejects_unrecognised_numbers() -> (
    None
):
    """Alternate currency units are recognised, and any unrecognised non-year number fails (L4)."""
    assert extract_break_amounts("Ab 2010 gelten 1,5 Millionen Euro.", "de") == (
        Decimal("1500000"),
    )
    assert extract_break_amounts("Ab 2010 gelten 1.234 TEUR.", "de") == (Decimal("1234000"),)
    assert extract_break_amounts("Ab 2010 gelten 1.234 T€.", "de") == (Decimal("1234000"),)
    assert extract_break_amounts("Ab 2010 gelten 1.234 Tausend Euro.", "de") == (
        Decimal("1234000"),
    )
    assert extract_break_amounts("From 2010, EUR 1,234k apply.", "en") == (Decimal("1234000"),)
    assert extract_break_amounts("From 2010, 1.5 million EUR apply.", "en") == (Decimal("1500000"),)

    # An unrecognised unit with a non-year number must never pass silently even when both
    # languages omit a known unit.
    unknown_de = "Ab 2010 entfallen 1.234 XEUR auf Kassenkredite."
    unknown_en = "From 2010, 1,234 XEUR are cash credits."
    mismatches = check_break_text_amounts(
        [("demo_debt", 2010, unknown_de, unknown_en)],
        {("demo_debt", 2010): (Decimal("1234000"),)},
    )
    assert mismatches != ()
    assert any("unrecognised" in m.reason.lower() for m in mismatches)

    # Four-digit calendar years alone stay accepted.
    years_de = "Ab 2013 gilt der Zensus 2011 statt 1987."
    years_en = "From 2013 onward, the 2011 census replaces 1987."
    assert check_break_text_amounts([("demo_debt", 2013, years_de, years_en)], {}) == ()


def test_check_release_compares_changed_rates_with_the_years_before_and_after() -> None:
    """A text naming a rise from one rate to another is held against both released years."""

    def release(de: str, en: str) -> PublishedFinanceStatsRelease:
        codes = ("bylaw_property_tax_a_rate", "bylaw_property_tax_b_rate")
        return PublishedFinanceStatsRelease(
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
                SourceInfo("demo", "Bylaws", "Pub", "https://example.invalid", "DL-DE-BY-2.0"),
            ),
            rows=(
                _row("999950028028", 2024, codes[0], "325.00", "demo"),
                _row("999950028028", 2025, codes[0], "515.00", "demo"),
                _row("999950028028", 2024, codes[1], "415.00", "demo"),
                _row("999950028028", 2025, codes[1], "575.00", "demo"),
            ),
            breaks=tuple(
                SeriesBreakRow(
                    ars="999950028028",
                    indicator=code,
                    source_key="demo",
                    fiscal_year=2025,
                    kind="definition",
                    text_de=de,
                    text_en=en,
                )
                for code in codes
            ),
        )

    de = "2025 stieg A von 325 auf 515 Prozent und B von 415 auf 575 Prozent."
    en = "In 2025, A rose from 325 to 515 percent and B from 415 to 575 percent."
    assert check_release_break_amounts(release(de, en)) == ()
    # The same wrong rate in both languages, a wrong rate before, a change left out.
    for old, new in (("575", "600"), ("415", "425")):
        assert check_release_break_amounts(release(de.replace(old, new), en.replace(old, new)))
    assert check_release_break_amounts(
        release("2025 stieg A von 325 auf 515 Prozent.", "In 2025, A rose from 325 to 515 percent.")
    )
    # One language only.
    assert check_release_break_amounts(release(de, en.replace("575", "600")))
    # A percentage in any other sentence is not checked, and so is refused.
    assert find_unrecognised_break_numbers("Ab 2025 gelten 575 Prozent.", "de") == ("575",)
