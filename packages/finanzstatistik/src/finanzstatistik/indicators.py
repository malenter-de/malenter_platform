"""Catalogue of official municipal finance indicators.

Every indicator written by the ``finanzstatistik`` readers and loader must come
from :data:`INDICATORS`. Each entry pairs a stable English ``code`` with its
unit (``EUR``, ``EUR_per_resident``, or ``percent``), German and English labels,
and the statistical publisher's own wording. Knows no municipality.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

IndicatorUnit = Literal["EUR", "EUR_per_resident", "percent"]
IndicatorSide = Literal["revenue", "neutral"]
IndicatorSourceRole = Literal["statistics", "bylaw"]
BreakKind = Literal["definition", "population_basis", "source"]

ALLOWED_UNITS: Final[frozenset[str]] = frozenset({"EUR", "EUR_per_resident", "percent"})
ALLOWED_SIDES: Final[frozenset[str]] = frozenset({"revenue", "neutral"})
ALLOWED_SOURCE_ROLES: Final[frozenset[str]] = frozenset({"statistics", "bylaw"})
ALLOWED_BREAK_KINDS: Final[frozenset[str]] = frozenset({"definition", "population_basis", "source"})

MAIN_TAX_SUBJECTS: Final[tuple[str, ...]] = (
    "property_tax_b",
    "trade_tax",
    "income_tax",
    "turnover_tax",
)
TAX_RATE_SUBJECTS: Final[tuple[str, ...]] = (
    "property_tax_b_rate",
    "property_tax_a_rate",
    "trade_tax_rate",
)


class UnknownIndicatorError(ValueError):
    """Raised when a code or source row label is not in the indicator catalogue."""


@dataclass(frozen=True)
class FinanceIndicator:
    """One official finance-statistics indicator in the platform catalogue."""

    code: str
    unit: IndicatorUnit
    label_de: str
    label_en: str
    source_wording: str
    wegweiser_label: str | None = None
    side: IndicatorSide = "neutral"
    subject: str | None = None
    primary_rank: int | None = None
    source_role: IndicatorSourceRole = "statistics"
    is_change: bool = False
    key_indicator_order: int | None = None


def _norm_label(text: str) -> str:
    return " ".join(text.split())


# German labels (label_de) and verbatim German publisher headings (source_wording,
# wegweiser_label) are kept in German because the official German statistical
# publications use those exact headings and public German pages display label_de.
INDICATORS: Final[tuple[FinanceIndicator, ...]] = (
    # --- Core-budget debt (statistical office municipality table) ---
    FinanceIndicator(
        code="debt_core_total",
        unit="EUR",
        label_de="Verschuldung im Kernhaushalt insgesamt",
        label_en="Core budget debt (total)",
        source_wording="Insgesamt – volle Euro / 1 000 Euro (Statistisches Amt)",
        subject="debt_total",
        primary_rank=1,
    ),
    FinanceIndicator(
        code="debt_core_per_resident",
        unit="EUR_per_resident",
        label_de="Verschuldung im Kernhaushalt je Einwohnerin und Einwohner",
        label_en="Core budget debt per resident",
        source_wording="Insgesamt – Betrag je Einwohner:in in Euro / pro Kopf in Euro (Statistisches Amt)",
        subject="debt_per_resident",
        primary_rank=2,
    ),
    FinanceIndicator(
        code="debt_core_yoy_pct",
        unit="percent",
        label_de="Veränderung der Verschuldung im Kernhaushalt gegenüber Vorjahr",
        label_en="Core budget debt year-on-year change",
        source_wording="Insgesamt – Veränd. gegenüber Vorjahr in % (Statistisches Amt)",
        subject="debt_yoy",
        primary_rank=1,
        is_change=True,
    ),
    FinanceIndicator(
        code="debt_non_public_total",
        unit="EUR",
        label_de="Schulden beim nicht-öffentlichen Bereich insgesamt",
        label_en="Debt to non-public sector (total)",
        source_wording=(
            "davon beim nicht-öffentlichen Bereich – insgesamt, "
            "1 000 Euro / volle Euro (Statistisches Amt)"
        ),
        subject="debt_non_public",
        primary_rank=1,
    ),
    FinanceIndicator(
        code="debt_investment_credits",
        unit="EUR",
        label_de="Investitionskredite beim nicht-öffentlichen Bereich",
        label_en="Investment credits (non-public sector)",
        source_wording=(
            "davon beim nicht-öffentlichen Bereich – davon Investitions-kredite, "
            "1 000 Euro / volle Euro (Statistisches Amt)"
        ),
    ),
    FinanceIndicator(
        code="debt_cash_credits",
        unit="EUR",
        label_de="Kassenkredite beim nicht-öffentlichen Bereich",
        label_en="Cash credits (non-public sector)",
        source_wording=(
            "davon beim nicht-öffentlichen Bereich – davon Kassen-kredite, "
            "1 000 Euro / volle Euro (Statistisches Amt)"
        ),
    ),
    FinanceIndicator(
        code="debt_cash_credits_total",
        unit="EUR",
        label_de="Kassenkredite im Kernhaushalt insgesamt",
        label_en="Cash credits (total, core budget)",
        source_wording=(
            "darunter Kassenkredite (1 000 Euro) / Summe nicht-öffentlicher und öffentlicher "
            "Kassenkredite, 1 000 Euro / volle Euro (Statistisches Amt)"
        ),
    ),
    FinanceIndicator(
        code="debt_public_sector_total",
        unit="EUR",
        label_de="Schulden beim öffentlichen Bereich insgesamt",
        label_en="Debt to public sector (total)",
        source_wording=(
            "davon beim öffentlichen Bereich – insgesamt, "
            "1 000 Euro / volle Euro (Statistisches Amt)"
        ),
    ),
    # --- Real-tax comparison (statistical report L II 7) ---
    FinanceIndicator(
        code="property_tax_a_revenue",
        unit="EUR",
        label_de="Grundsteuer A – Istaufkommen",
        label_en="Property tax A revenue",
        source_wording="Grundsteuer A – Istaufkommen in Euro (Statistisches Amt, L II 7)",
        side="revenue",
        subject="property_tax_a",
        primary_rank=1,
    ),
    FinanceIndicator(
        code="property_tax_a_rate",
        unit="percent",
        label_de="Grundsteuer A – Hebesatz",
        label_en="Property tax A assessment rate",
        source_wording="Grundsteuer A – Hebesatz in % / v.H. (Statistisches Amt, L II 7)",
        side="revenue",
        subject="property_tax_a_rate",
        primary_rank=1,
        source_role="statistics",
    ),
    FinanceIndicator(
        code="property_tax_a_base",
        unit="EUR",
        label_de="Grundsteuer A – Grundbetrag",
        label_en="Property tax A base amount",
        source_wording="Grundsteuer A – Grundbetrag in Euro (Statistisches Amt, L II 7)",
    ),
    FinanceIndicator(
        code="property_tax_b_revenue",
        unit="EUR",
        label_de="Grundsteuer B – Istaufkommen",
        label_en="Property tax B revenue",
        source_wording="Grundsteuer B – Istaufkommen in Euro (Statistisches Amt, L II 7)",
        side="revenue",
        subject="property_tax_b",
        primary_rank=1,
    ),
    FinanceIndicator(
        code="property_tax_b_rate",
        unit="percent",
        label_de="Grundsteuer B – Hebesatz",
        label_en="Property tax B assessment rate",
        source_wording="Grundsteuer B – Hebesatz in % / v.H. (Statistisches Amt, L II 7)",
        side="revenue",
        subject="property_tax_b_rate",
        primary_rank=1,
        source_role="statistics",
    ),
    FinanceIndicator(
        code="property_tax_b_base",
        unit="EUR",
        label_de="Grundsteuer B – Grundbetrag",
        label_en="Property tax B base amount",
        source_wording="Grundsteuer B – Grundbetrag in Euro (Statistisches Amt, L II 7)",
    ),
    FinanceIndicator(
        code="property_tax_b_per_resident",
        unit="EUR_per_resident",
        label_de="Grundsteuer B – Istaufkommen je Einwohnerin und Einwohner (Statistisches Amt)",
        label_en="Property tax B revenue per resident (statistical office)",
        source_wording=(
            "Grundsteuer B – Istaufkommen / Einwohnerzahl des Berichts "
            "in Euro je Einwohner:in (Statistisches Amt, L II 7)"
        ),
        side="revenue",
        subject="property_tax_b_per_resident",
        primary_rank=2,
    ),
    FinanceIndicator(
        code="trade_tax_revenue",
        unit="EUR",
        label_de="Gewerbesteuer – Istaufkommen",
        label_en="Trade tax revenue",
        source_wording="Gewerbesteuer – Istaufkommen in Euro (Statistisches Amt, L II 7)",
        side="revenue",
        subject="trade_tax",
        primary_rank=1,
    ),
    FinanceIndicator(
        code="trade_tax_rate",
        unit="percent",
        label_de="Gewerbesteuer – Hebesatz",
        label_en="Trade tax assessment rate",
        source_wording="Gewerbesteuer – Hebesatz in % / v.H. (Statistisches Amt, L II 7)",
        side="revenue",
        subject="trade_tax_rate",
        primary_rank=1,
        source_role="statistics",
    ),
    FinanceIndicator(
        code="trade_tax_base",
        unit="EUR",
        label_de="Gewerbesteuer – Grundbetrag",
        label_en="Trade tax base amount",
        source_wording="Gewerbesteuer – Grundbetrag in Euro (Statistisches Amt, L II 7)",
    ),
    FinanceIndicator(
        code="shared_taxes_share",
        unit="EUR",
        label_de="Gemeindeanteile an Gemeinschaftsteuern (Einkommen- und Umsatzsteuer)",
        label_en="Municipal share of joint taxes (income and turnover tax)",
        source_wording=(
            "Gemeindeanteile an Gemeinschaftsteuern (Einkommen- und Umsatzsteuer) in Euro "
            "(Statistisches Amt, L II 7)"
        ),
        side="revenue",
        subject="shared_taxes",
        primary_rank=1,
    ),
    FinanceIndicator(
        code="income_tax_share",
        unit="EUR",
        label_de="Gemeindeanteil an der Einkommensteuer",
        label_en="Municipal share of income tax",
        source_wording=(
            "Gemeindeanteil an der Einkommensteuer in Euro (Statistisches Amt, L II 7)"
        ),
        side="revenue",
        subject="income_tax",
        primary_rank=1,
    ),
    FinanceIndicator(
        code="turnover_tax_share",
        unit="EUR",
        label_de="Gemeindeanteil an der Umsatzsteuer",
        label_en="Municipal share of turnover tax",
        source_wording=("Gemeindeanteil an der Umsatzsteuer in Euro (Statistisches Amt, L II 7)"),
        side="revenue",
        subject="turnover_tax",
        primary_rank=1,
    ),
    FinanceIndicator(
        code="trade_tax_levy",
        unit="EUR",
        label_de="Gewerbesteuerumlage",
        label_en="Trade tax levy",
        source_wording="Gewerbesteuerumlage in Euro (Statistisches Amt, L II 7)",
        subject="trade_tax_levy",
        primary_rank=1,
    ),
    FinanceIndicator(
        code="tax_strength_total",
        unit="EUR",
        label_de="Steuereinnahmekraft insgesamt",
        label_en="Tax revenue strength (total)",
        source_wording="Steuereinnahmekraft in Euro (Statistisches Amt, L II 7)",
        side="revenue",
    ),
    FinanceIndicator(
        code="tax_strength_per_resident",
        unit="EUR_per_resident",
        label_de="Steuereinnahmekraft je Einwohnerin und Einwohner",
        label_en="Tax revenue strength per resident",
        source_wording=("Steuereinnahmekraft je Einwohner:in in Euro (Statistisches Amt, L II 7)"),
        side="revenue",
    ),
    # --- Municipal budget bylaws (Haushaltssatzung, § 3 Hebesätze) ---
    FinanceIndicator(
        code="bylaw_property_tax_a_rate",
        unit="percent",
        label_de="Grundsteuer A – Hebesatz (Haushaltssatzung)",
        label_en="Property tax A assessment rate (budget bylaw)",
        source_wording="Hebesätze für die Realsteuern – Grundsteuer A in % (Haushaltssatzung)",
        side="revenue",
        subject="property_tax_a_rate",
        primary_rank=2,
        source_role="bylaw",
    ),
    FinanceIndicator(
        code="bylaw_property_tax_b_rate",
        unit="percent",
        label_de="Grundsteuer B – Hebesatz (Haushaltssatzung)",
        label_en="Property tax B assessment rate (budget bylaw)",
        source_wording="Hebesätze für die Realsteuern – Grundsteuer B in % (Haushaltssatzung)",
        side="revenue",
        subject="property_tax_b_rate",
        primary_rank=3,
        source_role="bylaw",
    ),
    FinanceIndicator(
        code="bylaw_trade_tax_rate",
        unit="percent",
        label_de="Gewerbesteuer – Hebesatz (Haushaltssatzung)",
        label_en="Trade tax assessment rate (budget bylaw)",
        source_wording="Hebesätze für die Realsteuern – Gewerbesteuer in % (Haushaltssatzung)",
        side="revenue",
        subject="trade_tax_rate",
        primary_rank=3,
        source_role="bylaw",
    ),
    # --- Wegweiser Kommune finance indicators ---
    FinanceIndicator(
        code="current_receipts_per_resident",
        unit="EUR_per_resident",
        label_de="Einzahlungen aus laufender Verwaltungstätigkeit je Einwohnerin und Einwohner",
        label_en="Current administrative receipts per resident",
        source_wording="Einzahlungen lfd. Verwaltung (Euro je Einwohner:in)",
        wegweiser_label="Einzahlungen lfd. Verwaltung (Euro je Einwohner:in)",
        side="revenue",
    ),
    FinanceIndicator(
        code="current_payments_per_resident",
        unit="EUR_per_resident",
        label_de="Auszahlungen aus laufender Verwaltungstätigkeit je Einwohnerin und Einwohner",
        label_en="Current administrative payments per resident",
        source_wording="Auszahlungen lfd. Verwaltung (Euro je Einwohner:in)",
        wegweiser_label="Auszahlungen lfd. Verwaltung (Euro je Einwohner:in)",
    ),
    FinanceIndicator(
        code="primary_balance_per_resident",
        unit="EUR_per_resident",
        label_de="Primärsaldo je Einwohnerin und Einwohner",
        label_en="Primary balance per resident",
        source_wording="Primärsaldo (Euro je Einwohner:in)",
        wegweiser_label="Primärsaldo (Euro je Einwohner:in)",
    ),
    FinanceIndicator(
        code="financial_receipts_per_resident",
        unit="EUR_per_resident",
        label_de="Finanzeinzahlungen je Einwohnerin und Einwohner",
        label_en="Financial receipts per resident",
        source_wording="Finanzeinzahlungen (Euro je Einwohner:in)",
        wegweiser_label="Finanzeinzahlungen (Euro je Einwohner:in)",
        side="revenue",
    ),
    FinanceIndicator(
        code="financial_payments_per_resident",
        unit="EUR_per_resident",
        label_de="Finanzauszahlungen je Einwohnerin und Einwohner",
        label_en="Financial payments per resident",
        source_wording="Finanzauszahlungen (Euro je Einwohner:in)",
        wegweiser_label="Finanzauszahlungen (Euro je Einwohner:in)",
    ),
    FinanceIndicator(
        code="financial_balance_per_resident",
        unit="EUR_per_resident",
        label_de="Finanzsaldo je Einwohnerin und Einwohner",
        label_en="Financial balance per resident",
        source_wording="Finanzsaldo (Euro je Einwohner:in)",
        wegweiser_label="Finanzsaldo (Euro je Einwohner:in)",
    ),
    FinanceIndicator(
        code="state_investment_grants_per_resident",
        unit="EUR_per_resident",
        label_de="Staatliche Investitionszuweisungen je Einwohnerin und Einwohner",
        label_en="State investment grants per resident",
        source_wording="Staatliche Investitionszuweisungen (Euro je Einwohner:in)",
        wegweiser_label="Staatliche Investitionszuweisungen (Euro je Einwohner:in)",
        side="revenue",
    ),
    FinanceIndicator(
        code="capital_expenditure_per_resident",
        unit="EUR_per_resident",
        label_de="Sachinvestitionen je Einwohnerin und Einwohner",
        label_en="Capital expenditure on tangible assets per resident",
        source_wording="Sachinvestitionen (Euro je Einwohner:in)",
        wegweiser_label="Sachinvestitionen (Euro je Einwohner:in)",
        key_indicator_order=7,
    ),
    FinanceIndicator(
        code="investment_balance_per_resident",
        unit="EUR_per_resident",
        label_de="Investitionssaldo je Einwohnerin und Einwohner",
        label_en="Investment balance per resident",
        source_wording="Investitionssaldo (Euro je Einwohner:in)",
        wegweiser_label="Investitionssaldo (Euro je Einwohner:in)",
    ),
    FinanceIndicator(
        code="debt_investment_credits_per_resident",
        unit="EUR_per_resident",
        label_de="Investitionskredite je Einwohnerin und Einwohner",
        label_en="Investment credits per resident",
        source_wording="Investitionskredite (Euro je Einwohner:in)",
        wegweiser_label="Investitionskredite (Euro je Einwohner:in)",
    ),
    FinanceIndicator(
        code="debt_investment_credits_yoy_pct",
        unit="percent",
        label_de="Veränderung der Investitionskredite gegenüber Vorjahr",
        label_en="Investment credits year-on-year change",
        source_wording="Investitionskredite % zum Vorjahr (%)",
        wegweiser_label="Investitionskredite % zum Vorjahr (%)",
        is_change=True,
    ),
    FinanceIndicator(
        code="cash_flow_balance_per_resident",
        unit="EUR_per_resident",
        label_de="Finanzmittelsaldo je Einwohnerin und Einwohner",
        label_en="Overall cash-flow balance per resident",
        source_wording="Finanzmittelsaldo (Euro je Einwohner:in)",
        wegweiser_label="Finanzmittelsaldo (Euro je Einwohner:in)",
    ),
    FinanceIndicator(
        code="asset_balance_per_resident",
        unit="EUR_per_resident",
        label_de="Vermögenssaldo (nachrichtlich) je Einwohnerin und Einwohner",
        label_en="Asset transaction balance (memo item) per resident",
        source_wording="nachrichtlich: Vermögenssaldo (Euro je Einwohner:in)",
        wegweiser_label="nachrichtlich: Vermögenssaldo (Euro je Einwohner:in)",
    ),
    FinanceIndicator(
        code="debt_cash_credits_per_resident",
        unit="EUR_per_resident",
        label_de="Liquiditätskredite je Einwohnerin und Einwohner",
        label_en="Cash / liquidity credits per resident",
        source_wording="Liquiditätskredite (Euro je Einwohner:in)",
        wegweiser_label="Liquiditätskredite (Euro je Einwohner:in)",
    ),
    FinanceIndicator(
        code="debt_cash_credits_yoy_pct",
        unit="percent",
        label_de="Veränderung der Liquiditätskredite gegenüber Vorjahr",
        label_en="Cash / liquidity credits year-on-year change",
        source_wording="Liquiditätskredite % zum Vorjahr (%)",
        wegweiser_label="Liquiditätskredite % zum Vorjahr (%)",
        is_change=True,
    ),
    FinanceIndicator(
        code="wegweiser_debt_core_per_resident",
        unit="EUR_per_resident",
        label_de="Verschuldung im Kernhaushalt je Einwohnerin und Einwohner (Wegweiser Kommune)",
        label_en="Core budget debt per resident (Wegweiser Kommune)",
        source_wording="Verschuldung im Kernhaushalt (Euro je Einwohner:in)",
        wegweiser_label="Verschuldung im Kernhaushalt (Euro je Einwohner:in)",
        subject="debt_per_resident",
        primary_rank=1,
    ),
    FinanceIndicator(
        code="grundsteuer_b_per_resident",
        unit="EUR_per_resident",
        label_de="Grundsteuer B je Einwohnerin und Einwohner",
        label_en="Property tax B revenue per resident",
        source_wording="Grundsteuer B (Euro je Einwohner:in)",
        wegweiser_label="Grundsteuer B (Euro je Einwohner:in)",
        side="revenue",
        subject="property_tax_b_per_resident",
        primary_rank=1,
        key_indicator_order=2,
    ),
    FinanceIndicator(
        code="hebesatz_grundsteuer_b",
        unit="percent",
        label_de="Hebesatz Grundsteuer B",
        label_en="Property tax B assessment rate",
        source_wording="Hebesatz Grundsteuer B (v.H.)",
        wegweiser_label="Hebesatz Grundsteuer B (v.H.)",
        side="revenue",
        subject="property_tax_b_rate",
        primary_rank=2,
        source_role="statistics",
    ),
    FinanceIndicator(
        code="gewerbesteuer_net_per_resident",
        unit="EUR_per_resident",
        label_de="Gewerbesteuer (netto) je Einwohnerin und Einwohner",
        label_en="Trade tax (net) revenue per resident",
        source_wording="Gewerbesteuer (netto) (Euro je Einwohner:in)",
        wegweiser_label="Gewerbesteuer (netto) (Euro je Einwohner:in)",
        side="revenue",
        key_indicator_order=3,
    ),
    FinanceIndicator(
        code="hebesatz_gewerbesteuer",
        unit="percent",
        label_de="Hebesatz Gewerbesteuer",
        label_en="Trade tax assessment rate",
        source_wording="Hebesatz Gewerbesteuer (v.H.)",
        wegweiser_label="Hebesatz Gewerbesteuer (v.H.)",
        side="revenue",
        subject="trade_tax_rate",
        primary_rank=2,
        source_role="statistics",
    ),
    FinanceIndicator(
        code="income_tax_share_per_resident",
        unit="EUR_per_resident",
        label_de="Gemeindeanteil an der Einkommensteuer je Einwohnerin und Einwohner",
        label_en="Municipal income tax share per resident",
        source_wording="Einkommensteuer (Euro je Einwohner:in)",
        wegweiser_label="Einkommensteuer (Euro je Einwohner:in)",
        side="revenue",
    ),
    FinanceIndicator(
        code="tax_revenue_4y_avg_per_resident",
        unit="EUR_per_resident",
        label_de="Steuereinnahmen (Vierjahresdurchschnitt) je Einwohnerin und Einwohner",
        label_en="Tax revenue (4-year average) per resident",
        source_wording="Steuereinnahmen pro Einwohner:in (Euro je Einwohner:in)",
        wegweiser_label="Steuereinnahmen pro Einwohner:in (Euro je Einwohner:in)",
        side="revenue",
        key_indicator_order=1,
    ),
    FinanceIndicator(
        code="key_grants_per_resident",
        unit="EUR_per_resident",
        label_de="Schlüsselzuweisungen je Einwohnerin und Einwohner",
        label_en="Formula-based fiscal equalization grants per resident",
        source_wording="Schlüsselzuweisungen (Euro je Einwohner:in)",
        wegweiser_label="Schlüsselzuweisungen (Euro je Einwohner:in)",
        side="revenue",
        subject="key_grants_per_resident",
        primary_rank=1,
        key_indicator_order=4,
    ),
    FinanceIndicator(
        code="general_revenue_per_resident",
        unit="EUR_per_resident",
        label_de="Allgemeine Deckungsmittel je Einwohnerin und Einwohner",
        label_en="General untied revenue per resident",
        source_wording="Allgemeine Deckungsmittel (Euro je Einwohner:in)",
        wegweiser_label="Allgemeine Deckungsmittel (Euro je Einwohner:in)",
        side="revenue",
    ),
    FinanceIndicator(
        code="municipal_association_levy_per_resident",
        unit="EUR_per_resident",
        label_de="Umlage an Gemeindeverbände je Einwohnerin und Einwohner",
        label_en="Levy to municipal associations / district per resident",
        source_wording="Umlage an Gemeindeverbände (Euro je Einwohner:in)",
        wegweiser_label="Umlage an Gemeindeverbände (Euro je Einwohner:in)",
        subject="municipal_association_levy_per_resident",
        primary_rank=1,
    ),
    FinanceIndicator(
        code="available_revenue_per_resident",
        unit="EUR_per_resident",
        label_de="Verfügbare Deckungsmittel je Einwohnerin und Einwohner",
        label_en="Available general revenue after levies per resident",
        source_wording="Verfügbare Deckungsmittel (Euro je Einwohner:in)",
        wegweiser_label="Verfügbare Deckungsmittel (Euro je Einwohner:in)",
        side="revenue",
    ),
    FinanceIndicator(
        code="personnel_payments_per_resident",
        unit="EUR_per_resident",
        label_de="Personalauszahlungen je Einwohnerin und Einwohner",
        label_en="Personnel payments per resident",
        source_wording="Personalauszahlungen (Euro je Einwohner:in)",
        wegweiser_label="Personalauszahlungen (Euro je Einwohner:in)",
        key_indicator_order=5,
    ),
    FinanceIndicator(
        code="social_cost_reimbursement_per_resident",
        unit="EUR_per_resident",
        label_de="Kostenerstattung für Sozialausgaben je Einwohnerin und Einwohner",
        label_en="Reimbursement for social expenditure per resident",
        source_wording="Kostenerstattung für Sozialausgaben (Euro je Einwohner:in)",
        wegweiser_label="Kostenerstattung für Sozialausgaben (Euro je Einwohner:in)",
        side="revenue",
    ),
    FinanceIndicator(
        code="social_benefits_per_resident",
        unit="EUR_per_resident",
        label_de="Soziale Leistungen je Einwohnerin und Einwohner",
        label_en="Social transfer benefits per resident",
        source_wording="Soziale Leistungen (Euro je Einwohner:in)",
        wegweiser_label="Soziale Leistungen (Euro je Einwohner:in)",
        key_indicator_order=6,
    ),
    FinanceIndicator(
        code="youth_welfare_per_resident",
        unit="EUR_per_resident",
        label_de="Jugendhilfe je Einwohnerin und Einwohner",
        label_en="Child and youth welfare transfers per resident",
        source_wording="Jugendhilfe (Euro je Einwohner:in)",
        wegweiser_label="Jugendhilfe (Euro je Einwohner:in)",
    ),
)

DEBT_INDICATOR_CODES: Final[tuple[str, ...]] = (
    "debt_core_total",
    "debt_core_per_resident",
    "debt_core_yoy_pct",
    "debt_non_public_total",
    "debt_investment_credits",
    "debt_cash_credits",
    "debt_cash_credits_total",
    "debt_public_sector_total",
)

REAL_TAX_INDICATOR_CODES: Final[tuple[str, ...]] = (
    "property_tax_a_revenue",
    "property_tax_a_rate",
    "property_tax_a_base",
    "property_tax_b_revenue",
    "property_tax_b_rate",
    "property_tax_b_base",
    "property_tax_b_per_resident",
    "trade_tax_revenue",
    "trade_tax_rate",
    "trade_tax_base",
    "shared_taxes_share",
    "income_tax_share",
    "turnover_tax_share",
    "trade_tax_levy",
    "tax_strength_total",
    "tax_strength_per_resident",
)

BYLAW_TAX_RATE_INDICATOR_CODES: Final[tuple[str, ...]] = (
    "bylaw_property_tax_a_rate",
    "bylaw_property_tax_b_rate",
    "bylaw_trade_tax_rate",
)

INDICATOR_BY_CODE: Final[dict[str, FinanceIndicator]] = {ind.code: ind for ind in INDICATORS}

WEGWEISER_LABEL_TO_INDICATOR: Final[dict[str, FinanceIndicator]] = {
    _norm_label(ind.wegweiser_label): ind for ind in INDICATORS if ind.wegweiser_label is not None
}


def require_indicator(code: str) -> FinanceIndicator:
    """Return the catalogue entry for ``code`` or raise :class:`UnknownIndicatorError`."""
    indicator = INDICATOR_BY_CODE.get(code)
    if indicator is None:
        msg = f"Unknown finance indicator code: {code!r}"
        raise UnknownIndicatorError(msg)
    return indicator


def lookup_wegweiser_indicator(raw_label: str) -> FinanceIndicator:
    """Resolve a Wegweiser Kommune CSV row label to its catalogue entry.

    Raises:
        UnknownIndicatorError: If the row label is not declared in the catalogue,
            naming the offending row text.
    """
    normalised = _norm_label(raw_label)
    indicator = WEGWEISER_LABEL_TO_INDICATOR.get(normalised)
    if indicator is None:
        msg = f"Unknown Wegweiser indicator row: {raw_label!r}"
        raise UnknownIndicatorError(msg)
    return indicator
