"""Unit tests for the Schleswig-Holstein chart-of-accounts table in ``haushaltsrecht.account_chart``."""

from __future__ import annotations

import pytest

from haushaltsrecht.account_chart import (
    ACCOUNT_CHART_ENTRIES,
    DISTRICT_LEVY_ACCOUNT_PREFIX,
    format_account_label,
    is_district_levy_account,
    lookup_account_chart,
)

pytestmark = pytest.mark.unit


def test_chart_entries_carry_unchecked_pdf_source_and_valid_metadata() -> None:
    """Every chart entry names 02_Kontenrahmen_2023_S-H.pdf without municipality names or § refs."""
    assert len(ACCOUNT_CHART_ENTRIES) >= 20
    prefixes: set[str] = set()
    for entry in ACCOUNT_CHART_ENTRIES:
        assert entry.prefix.isdigit()
        assert entry.prefix not in prefixes
        prefixes.add(entry.prefix)
        assert "02_Kontenrahmen_2023_S-H.pdf" in entry.source
        assert "nicht am Dokument geprüft" in entry.source
        assert "§" not in entry.source
        if entry.cash_effect is not None:
            assert entry.cash_effect in ("non_cash", "internal")
            assert entry.cash_effect_code is not None and len(entry.cash_effect_code) > 0
        else:
            assert entry.cash_effect_code is None


@pytest.mark.parametrize(
    ("code", "expected_effect", "expected_code"),
    [
        ("4411009", "internal", "internal_rent_income"),
        ("5231009", "internal", "internal_rent_expense"),
        ("4811000", "internal", "internal_general"),
        ("5811000", "internal", "internal_general"),
        ("4161000", "non_cash", "release_special_grants"),
        ("4371000", "non_cash", "release_special_contributions"),
        ("4571000", "non_cash", "release_special_other"),
        ("4581000", "non_cash", "write_up_assets"),
        ("4582000", "non_cash", "release_provisions"),
        ("4583000", "non_cash", "release_allowances"),
        ("4711000", "non_cash", "capitalised_own_work"),
        ("4721000", "non_cash", "inventory_change"),
        ("5051000", "non_cash", "alloc_pension_provisions"),
        ("5061000", "non_cash", "alloc_medical_provisions"),
        ("5071000", "non_cash", "alloc_retirement_provisions"),
        ("5471000", "non_cash", "asset_value_adjustment"),
        ("5494000", "non_cash", "alloc_provisions"),
        ("5498000", "non_cash", "alloc_special_items"),
        ("5711000", "non_cash", "depreciation"),
        ("4021000", None, None),
    ],
)
def test_lookup_account_chart_cash_effects(
    code: str,
    expected_effect: str | None,
    expected_code: str | None,
) -> None:
    info = lookup_account_chart(code)
    assert info.cash_effect == expected_effect
    assert info.cash_effect_code == expected_code
    if expected_effect is not None:
        assert info.chart_source is not None


@pytest.mark.parametrize(
    ("code", "printed", "expected"),
    [
        (
            "4485000",
            "Erstattung Verb. Unternehmen (KV)",
            "Erstattung verbundener Unternehmen (KV)",
        ),
        (
            "4582000",
            "Erträge aus der Aufl. o. Herabs. v. Verb. für im HJ empf. Lief. u. Leist.",
            "Erträge aus der Auflösung oder Herabsetzung von Verbindlichkeiten für im Haushaltsjahr empfangene Lieferungen und Leistungen",
        ),
        (
            "4582001",
            "Erträge aus der Auflösung oder Herabsetzung der ATZ",
            "Erträge aus der Auflösung oder Herabsetzung der Altersteilzeitrückstellung",
        ),
        ("4311300", "Verwaltungsgebühren P.-Ausweise", "Verwaltungsgebühren Personalausweise"),
        (
            "5061000",
            "Zuführung Beihilferückstellung für Besch.",
            "Zuführung Beihilferückstellung für Beschäftigte",
        ),
        ("5261000", "Dienst-u. Schutzkleidung", "Dienst- und Schutzkleidung"),
        ("5262000", "Fortbildung Inhouse-Sem.", "Fortbildung Inhouse-Seminare"),
        ("5291000", "Schul- u. Lehrausflüge", "Schul- und Lehrausflüge"),
        ("5429000", "Sonst. Mitgliedsbeiträge", "Sonstige Mitgliedsbeiträge"),
        (
            "5452000",
            "Erstattungen Aufwendungen an Kreis/Gem. Amt",
            "Erstattungen von Aufwendungen an Kreis und Gemeinden Amt",
        ),
        ("5471000", "Wertveränderungen Umlaufverm.", "Wertveränderungen Umlaufvermögen"),
        (
            "5711000",
            "Abschreibungen auf geleist. Zuwendungen (ARAP)",
            "Abschreibungen auf geleistete Zuwendungen (aktiver Rechnungsabgrenzungsposten)",
        ),
        (
            "4161000",
            "Auflösung Sonderposten EÖB Korrektur",
            "Auflösung Sonderposten Eröffnungsbilanz-Korrektur",
        ),
        ("4599999", "Sonderposten Eigenbezeichnung XYZ", "Sonderposten Eigenbezeichnung XYZ"),
    ],
)
def test_format_account_label_expansions(code: str, printed: str, expected: str) -> None:
    formatted = format_account_label(code, printed)
    assert formatted.display_label == expected
    assert formatted.label_truncated is False


@pytest.mark.parametrize(
    ("code", "printed"),
    [
        ("4146000", "Zuweisungen und Zuschüsse für lfd. Zwecke von sonst"),
        ("4148000", "Zuweisungen und Zuschüsse für lfd. Zwecke von übrig"),
        ("4482000", "Erstattungen von Aufwendungen aus Kostenumlagen vo"),
        ("4484000", "Erstattungen von Aufwendungen aus Kostenumlagen vo"),
        ("4541000", "Erträge aus der Veräußerung von Grundstücken u. Gebäu"),
        ("4565000", "Erträge aus der Erstattung von Steuern u. Steuererst"),
        ("5516000", "Zinsaufwendungen an den sonstigen öffentlichen Sonderr"),
    ],
)
def test_format_account_label_marks_50_char_truncations_without_guessing(
    code: str, printed: str
) -> None:
    res = format_account_label(code, printed)
    assert res.label_truncated is True
    assert res.display_label is not None and res.display_label.endswith("…")

    # Itemless long line (>= 48 chars) gets the same ellipsis marking; short line does not.
    itemless = format_account_label(None, printed)
    assert itemless.label_truncated is True
    assert itemless.display_label is not None and itemless.display_label.endswith("…")


def test_format_account_label_handles_short_itemless_and_empty_labels() -> None:
    short_itemless = format_account_label("", "Beiträge von sonst")
    assert short_itemless.label_truncated is False
    assert short_itemless.display_label == "Beiträge von sonst"

    empty = format_account_label("4162001", "   ")
    assert empty.display_label is None
    assert empty.label_truncated is False
    assert empty.cash_effect == "non_cash"
    assert empty.cash_effect_code == "release_special_grants"


def test_district_levy_identified_strictly_by_account_number() -> None:
    assert DISTRICT_LEVY_ACCOUNT_PREFIX == "5372"
    assert is_district_levy_account("5372000") is True
    assert is_district_levy_account("5372100") is True
    assert is_district_levy_account("5371000") is False
    assert is_district_levy_account("5373000") is False
    assert is_district_levy_account("5341000") is False
    assert is_district_levy_account("") is False
    assert is_district_levy_account(None) is False
    assert is_district_levy_account("Kreisumlage") is False


def test_tax_overview_kreisumlage_entry_matches_district_levy_account() -> None:
    """L7: state_forms tax-overview kreisumlage account and account_chart prefix stay in sync."""
    from haushaltsrecht.state_forms import TAX_OVERVIEW_CATALOGUE

    entry = next((item for item in TAX_OVERVIEW_CATALOGUE if item.code == "kreisumlage"), None)
    assert entry is not None and entry.account is not None
    assert is_district_levy_account(entry.account) is True
