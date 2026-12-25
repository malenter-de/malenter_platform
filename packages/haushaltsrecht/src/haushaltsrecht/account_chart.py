"""Schleswig-Holstein municipal chart-of-accounts rules (VV-Kontenrahmen SH).

Single source of truth for account-level semantics derived from the state's
chart of accounts (`02_Kontenrahmen_2023_S-H.pdf`, named in
`docs/research/sources-2026-12.md`; the PDF itself is not in this repository,
so group titles in `source` are marked unchecked against that document):

1. Non-cash accounts (release of provisions, special items, write-ups,
   depreciation, capitalised own work, allocations to provisions) and
   internal charges (internal rent, internal cost allocations), each carrying
   its `source` string and a stable machine `cash_effect_code`.
2. Expansions for unambiguous printed abbreviations (such as "EÖB Korrektur",
   "P.-Ausweise", "Umlaufverm.", "Aufl. o. Herabs. ...") and detection of
   50-character budget-software truncations marked with "…" without guessing.
3. Statutory account-group identification for the district levy (Kontenart
   `5372`, Allgemeine Umlagen an Kreise / Kreisumlage), never matching by words
   in a printed label.

Strictly keyed by state chart-of-accounts number/prefix — never names a
municipality, a year, a page, or a unit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

AccountCashEffect = Literal["non_cash", "internal"]

CHART_DOC = (
    "Kontenrahmen SH (02_Kontenrahmen_2023_S-H.pdf — Gruppentitel nicht am Dokument geprüft)"
)

# Statutory Kontenart prefix for general district levies (Kreisumlage,
# VV-Kontenrahmen SH Kontenart 5372, e.g. account 5372000).
DISTRICT_LEVY_ACCOUNT_PREFIX = "5372"


@dataclass(frozen=True)
class AccountLabelExpansion:
    """One unambiguous printed abbreviation and its written-out German wording."""

    match: re.Pattern[str]
    replacement: str


@dataclass(frozen=True)
class AccountChartEntry:
    """One entry of the Schleswig-Holstein chart-of-accounts reference table."""

    prefix: str
    source: str
    cash_effect: AccountCashEffect | None = None
    cash_effect_code: str | None = None
    label_expansions: tuple[AccountLabelExpansion, ...] = ()
    truncated_label_pattern: re.Pattern[str] | None = None


_EOB_CORRECTION_EXPANSION = AccountLabelExpansion(
    match=re.compile(r"\bEÖB\s+Korrektur\b"),
    replacement="Eröffnungsbilanz-Korrektur",
)

# German labels and regex patterns stay German because they match printed
# German municipal budgets and the Schleswig-Holstein chart of accounts.
ACCOUNT_CHART_ENTRIES: tuple[AccountChartEntry, ...] = (
    # --- Income: grants and allocations (41xx) ---
    AccountChartEntry(
        prefix="4146",
        source=f"{CHART_DOC}: Kontenklasse 4, Kontenart 4146",
        truncated_label_pattern=re.compile(r"\bvon sonst$"),
    ),
    AccountChartEntry(
        prefix="4148",
        source=f"{CHART_DOC}: Kontenklasse 4, Kontenart 4148",
        truncated_label_pattern=re.compile(r"\bvon übrig$"),
    ),
    AccountChartEntry(
        prefix="416",
        source=(
            f"{CHART_DOC}: Kontenklasse 4, Kontengruppe 416 "
            "(Erträge aus der Auflösung von Sonderposten aus Zuwendungen — nicht zahlungswirksam)"
        ),
        cash_effect="non_cash",
        cash_effect_code="release_special_grants",
        label_expansions=(_EOB_CORRECTION_EXPANSION,),
    ),
    # --- Income: public-law fees & contributions (43xx) ---
    AccountChartEntry(
        prefix="43113",
        source=(
            f"{CHART_DOC}: Kontenklasse 4, Kontenart 4311 "
            "(Verwaltungsgebühren, Unterkonto Bürgerbüro/Personalausweise)"
        ),
        label_expansions=(
            AccountLabelExpansion(
                match=re.compile(r"\bP\.-Ausweise\b"),
                replacement="Personalausweise",
            ),
        ),
    ),
    AccountChartEntry(
        prefix="437",
        source=(
            f"{CHART_DOC}: Kontenklasse 4, Kontengruppe 437 "
            "(Erträge aus der Auflösung von Sonderposten aus Beiträgen — nicht zahlungswirksam)"
        ),
        cash_effect="non_cash",
        cash_effect_code="release_special_contributions",
    ),
    # --- Income: private-law charges & internal rent (44xx) ---
    AccountChartEntry(
        prefix="4411009",
        source=(
            f"{CHART_DOC}: Kontenklasse 4, Kontenart 4411 "
            "(Mieten und Pachten; Unterkonto 4411009 verwaltungsinterne Vermietung — "
            "interne Verrechnung)"
        ),
        cash_effect="internal",
        cash_effect_code="internal_rent_income",
    ),
    AccountChartEntry(
        prefix="4482",
        source=f"{CHART_DOC}: Kontenklasse 4, Kontenart 4482",
        truncated_label_pattern=re.compile(r"\bKostenumlagen vo$"),
    ),
    AccountChartEntry(
        prefix="4484",
        source=f"{CHART_DOC}: Kontenklasse 4, Kontenart 4484",
        truncated_label_pattern=re.compile(r"\bKostenumlagen vo$"),
    ),
    AccountChartEntry(
        prefix="4485",
        source=f"{CHART_DOC}: Kontenklasse 4, Kontenart 4485 (Erstattungen verbundener Unternehmen)",
        label_expansions=(
            AccountLabelExpansion(
                match=re.compile(r"^Erstattung Verb\.?\s*Unternehmen\b", re.IGNORECASE),
                replacement="Erstattung verbundener Unternehmen",
            ),
        ),
    ),
    # --- Income: other ordinary income (45xx) ---
    AccountChartEntry(
        prefix="4541",
        source=f"{CHART_DOC}: Kontenklasse 4, Kontenart 4541",
        truncated_label_pattern=re.compile(r"\bu\.\s*Gebäu$"),
    ),
    AccountChartEntry(
        prefix="4542",
        source=(
            f"{CHART_DOC}: Kontenklasse 4, Kontenart 4542 "
            "(Erträge aus der Veräußerung von beweglichen Sachen)"
        ),
        label_expansions=(
            AccountLabelExpansion(
                match=re.compile(
                    r"^Ertr\.\s*aus der Veräußer\.\s*von bew\.\s*Sachen\b", re.IGNORECASE
                ),
                replacement="Erträge aus der Veräußerung von beweglichen Sachen",
            ),
        ),
    ),
    AccountChartEntry(
        prefix="4543",
        source=(
            f"{CHART_DOC}: Kontenklasse 4, Kontenart 4543 "
            "(Erträge aus der Veräußerung von beweglichen Sachen)"
        ),
        label_expansions=(
            AccountLabelExpansion(
                match=re.compile(
                    r"^Ertr\.\s*aus der Veräußer\.\s*von bew\.\s*Sachen\b", re.IGNORECASE
                ),
                replacement="Erträge aus der Veräußerung von beweglichen Sachen",
            ),
        ),
    ),
    AccountChartEntry(
        prefix="4551",
        source=(
            f"{CHART_DOC}: Kontenklasse 4, Kontenart 4551 "
            "(Erträge aus der Veräußerung von Finanzanlagen)"
        ),
        label_expansions=(
            AccountLabelExpansion(
                match=re.compile(
                    r"^Erträge aus der Veräußer\.\s*von Finanzanlagen$", re.IGNORECASE
                ),
                replacement="Erträge aus der Veräußerung von Finanzanlagen",
            ),
        ),
    ),
    AccountChartEntry(
        prefix="4565",
        source=f"{CHART_DOC}: Kontenklasse 4, Kontenart 4565",
        truncated_label_pattern=re.compile(r"\bu\.\s*Steuererst$"),
    ),
    AccountChartEntry(
        prefix="457",
        source=(
            f"{CHART_DOC}: Kontenklasse 4, Kontengruppe 457 "
            "(Erträge aus der Auflösung von sonstigen Sonderposten — nicht zahlungswirksam)"
        ),
        cash_effect="non_cash",
        cash_effect_code="release_special_other",
        label_expansions=(_EOB_CORRECTION_EXPANSION,),
    ),
    AccountChartEntry(
        prefix="4581",
        source=(
            f"{CHART_DOC}: Kontenklasse 4, Kontenart 4581 "
            "(Erträge aus Zuschreibungen — nicht zahlungswirksam)"
        ),
        cash_effect="non_cash",
        cash_effect_code="write_up_assets",
        label_expansions=(_EOB_CORRECTION_EXPANSION,),
    ),
    AccountChartEntry(
        prefix="4582",
        source=(
            f"{CHART_DOC}: Kontenklasse 4, Kontenart 4582 "
            "(Erträge aus der Auflösung oder Herabsetzung von Rückstellungen — "
            "nicht zahlungswirksam)"
        ),
        cash_effect="non_cash",
        cash_effect_code="release_provisions",
        label_expansions=(
            AccountLabelExpansion(
                match=re.compile(
                    r"^Erträge aus der Aufl\.\s*o\.\s*Herabs\.\s*v\.\s*Verb\.\s*für im HJ empf\.\s*Lief\.?\s*u\.\s*Leist\.?$",
                    re.IGNORECASE,
                ),
                replacement=(
                    "Erträge aus der Auflösung oder Herabsetzung von Verbindlichkeiten "
                    "für im Haushaltsjahr empfangene Lieferungen und Leistungen"
                ),
            ),
            AccountLabelExpansion(
                match=re.compile(
                    r"^Erträge aus der Auflösung oder Herabsetzung der ATZ$",
                    re.IGNORECASE,
                ),
                replacement=(
                    "Erträge aus der Auflösung oder Herabsetzung der Altersteilzeitrückstellung"
                ),
            ),
        ),
    ),
    AccountChartEntry(
        prefix="4583",
        source=(
            f"{CHART_DOC}: Kontenklasse 4, Kontenart 4583 "
            "(Erträge aus der Auflösung von Wertberichtigungen — nicht zahlungswirksam)"
        ),
        cash_effect="non_cash",
        cash_effect_code="release_allowances",
    ),
    # --- Income: capitalised own work, inventory, internal allocations (47xx, 48xx) ---
    AccountChartEntry(
        prefix="471",
        source=(
            f"{CHART_DOC}: Kontenklasse 4, Kontengruppe 471 "
            "(Aktivierte Eigenleistungen — nicht zahlungswirksam)"
        ),
        cash_effect="non_cash",
        cash_effect_code="capitalised_own_work",
    ),
    AccountChartEntry(
        prefix="472",
        source=(
            f"{CHART_DOC}: Kontenklasse 4, Kontengruppe 472 "
            "(Bestandsveränderungen — nicht zahlungswirksam)"
        ),
        cash_effect="non_cash",
        cash_effect_code="inventory_change",
    ),
    AccountChartEntry(
        prefix="48",
        source=(
            f"{CHART_DOC}: Kontenklasse 4, Kontengruppe 48 "
            "(Erträge aus internen Leistungsbeziehungen — interne Verrechnung)"
        ),
        cash_effect="internal",
        cash_effect_code="internal_general",
    ),
    # --- Expenses: non-cash provisions (505x-507x) ---
    AccountChartEntry(
        prefix="505",
        source=(
            f"{CHART_DOC}: Kontenklasse 5, Kontengruppe 505 "
            "(Zuführungen zu Pensionsrückstellungen — nicht zahlungswirksam)"
        ),
        cash_effect="non_cash",
        cash_effect_code="alloc_pension_provisions",
    ),
    AccountChartEntry(
        prefix="506",
        source=(
            f"{CHART_DOC}: Kontenklasse 5, Kontengruppe 506 "
            "(Zuführungen zu Beihilferückstellungen — nicht zahlungswirksam)"
        ),
        cash_effect="non_cash",
        cash_effect_code="alloc_medical_provisions",
        label_expansions=(
            AccountLabelExpansion(
                match=re.compile(r"\bfür Besch\.$"),
                replacement="für Beschäftigte",
            ),
        ),
    ),
    AccountChartEntry(
        prefix="507",
        source=(
            f"{CHART_DOC}: Kontenklasse 5, Kontengruppe 507 "
            "(Zuführungen zu Altersteilzeitrückstellungen — nicht zahlungswirksam)"
        ),
        cash_effect="non_cash",
        cash_effect_code="alloc_retirement_provisions",
        label_expansions=(
            AccountLabelExpansion(
                match=re.compile(r"\bfür Besch\.$"),
                replacement="für Beschäftigte",
            ),
        ),
    ),
    # --- Expenses: goods & services, internal rent (52xx) ---
    AccountChartEntry(
        prefix="5231009",
        source=(
            f"{CHART_DOC}: Kontenklasse 5, Kontenart 5231 "
            "(Mieten und Pachten; Unterkonto 5231009 verwaltungsinterne Anmietung — "
            "interne Verrechnung)"
        ),
        cash_effect="internal",
        cash_effect_code="internal_rent_expense",
    ),
    AccountChartEntry(
        prefix="5261",
        source=(
            f"{CHART_DOC}: Kontenklasse 5, Kontenart 5261 "
            "(Besondere Aufwendungen für Beschäftigte, Dienst- und Schutzkleidung)"
        ),
        label_expansions=(
            AccountLabelExpansion(
                match=re.compile(r"\bDienst-u\.\s*Schutzkleidung\b"),
                replacement="Dienst- und Schutzkleidung",
            ),
        ),
    ),
    AccountChartEntry(
        prefix="5262",
        source=f"{CHART_DOC}: Kontenklasse 5, Kontenart 5262 (Aus- und Fortbildung)",
        label_expansions=(
            AccountLabelExpansion(
                match=re.compile(r"\bInhouse-Sem\.$"),
                replacement="Inhouse-Seminare",
            ),
        ),
    ),
    AccountChartEntry(
        prefix="5291",
        source=(
            f"{CHART_DOC}: Kontenklasse 5, Kontenart 5291 "
            "(Aufwendungen für sonstige Dienstleistungen)"
        ),
        label_expansions=(
            AccountLabelExpansion(
                match=re.compile(r"\bSchul-\s*u\.\s*Lehrausflüge\b"),
                replacement="Schul- und Lehrausflüge",
            ),
        ),
    ),
    # --- Expenses: statutory levies (53xx) ---
    AccountChartEntry(
        prefix=DISTRICT_LEVY_ACCOUNT_PREFIX,
        source=(
            f"{CHART_DOC}: Kontenklasse 5, Kontenart 5372 "
            "(Allgemeine Umlagen an Kreise / Kreisumlage)"
        ),
    ),
    # --- Expenses: other ordinary expenses (54xx) ---
    AccountChartEntry(
        prefix="5429",
        source=f"{CHART_DOC}: Kontenklasse 5, Kontenart 5429 (Sonstige Aufwendungen)",
        label_expansions=(
            AccountLabelExpansion(
                match=re.compile(r"\bSonst\.\s*Mitgliedsbeiträge\b"),
                replacement="Sonstige Mitgliedsbeiträge",
            ),
            AccountLabelExpansion(
                match=re.compile(r"\bext\.\s*Begleitung\b"),
                replacement="externe Begleitung",
            ),
            AccountLabelExpansion(
                match=re.compile(r"\bWohn-u\.\s*Zuzugsinitiative\b"),
                replacement="Wohn- und Zuzugsinitiative",
            ),
        ),
    ),
    AccountChartEntry(
        prefix="5452",
        source=(
            f"{CHART_DOC}: Kontenklasse 5, Kontenart 5452 "
            "(Erstattungen von Aufwendungen an Kreis/Gemeinden)"
        ),
        label_expansions=(
            AccountLabelExpansion(
                match=re.compile(r"^Erstattungen Aufwendungen an Kreis/Gem\.(?:\s+|$)"),
                replacement="Erstattungen von Aufwendungen an Kreis und Gemeinden ",
            ),
        ),
    ),
    AccountChartEntry(
        prefix="547",
        source=(
            f"{CHART_DOC}: Kontenklasse 5, Kontengruppe 547 "
            "(Wertveränderungen — nicht zahlungswirksam)"
        ),
        cash_effect="non_cash",
        cash_effect_code="asset_value_adjustment",
        label_expansions=(
            AccountLabelExpansion(
                match=re.compile(r"\bUmlaufverm\.$"),
                replacement="Umlaufvermögen",
            ),
            _EOB_CORRECTION_EXPANSION,
        ),
    ),
    AccountChartEntry(
        prefix="5494",
        source=(
            f"{CHART_DOC}: Kontenklasse 5, Kontenart 5494 "
            "(Aufwendungen aus der Zuführung zu Rückstellungen — nicht zahlungswirksam)"
        ),
        cash_effect="non_cash",
        cash_effect_code="alloc_provisions",
        label_expansions=(
            AccountLabelExpansion(
                match=re.compile(r"^Aufw\.\s*aus der Zuführung\b"),
                replacement="Aufwendungen aus der Zuführung",
            ),
        ),
    ),
    AccountChartEntry(
        prefix="5498",
        source=(
            f"{CHART_DOC}: Kontenklasse 5, Kontenart 5498 "
            "(Aufwendungen aus der Zuführung zu Sonderposten — nicht zahlungswirksam)"
        ),
        cash_effect="non_cash",
        cash_effect_code="alloc_special_items",
        label_expansions=(
            AccountLabelExpansion(
                match=re.compile(r"^Aufw\.\s*aus der Zuführung\b"),
                replacement="Aufwendungen aus der Zuführung",
            ),
            _EOB_CORRECTION_EXPANSION,
        ),
    ),
    # --- Expenses: financial interest (55xx) ---
    AccountChartEntry(
        prefix="5516",
        source=f"{CHART_DOC}: Kontenklasse 5, Kontenart 5516",
        truncated_label_pattern=re.compile(r"(?:^|\s)öffentlichen Sonderr$"),
    ),
    # --- Expenses: depreciation & amortisation (57xx) ---
    AccountChartEntry(
        prefix="57",
        source=(
            f"{CHART_DOC}: Kontenklasse 5, Kontengruppe 57 "
            "(Bilanzielle Abschreibungen — nicht zahlungswirksam)"
        ),
        cash_effect="non_cash",
        cash_effect_code="depreciation",
        label_expansions=(
            AccountLabelExpansion(
                match=re.compile(r"^Abschreibungen auf geleist\.\s*Zuwendungen \(ARAP\)$", re.I),
                replacement=(
                    "Abschreibungen auf geleistete Zuwendungen (aktiver Rechnungsabgrenzungsposten)"
                ),
            ),
            _EOB_CORRECTION_EXPANSION,
        ),
    ),
    # --- Expenses: internal cost allocations (58xx) ---
    AccountChartEntry(
        prefix="58",
        source=(
            f"{CHART_DOC}: Kontenklasse 5, Kontengruppe 58 "
            "(Aufwendungen aus internen Leistungsbeziehungen — interne Verrechnung)"
        ),
        cash_effect="internal",
        cash_effect_code="internal_general",
    ),
)

_TRUNCATED_LABEL_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    entry.truncated_label_pattern
    for entry in ACCOUNT_CHART_ENTRIES
    if entry.truncated_label_pattern is not None
)

_HYPHEN_CONJ_RE = re.compile(r"([^\W\d_])-(und|oder)\b", re.UNICODE)
_OPEN_PAREN_RE = re.compile(r"([^\W\d_])\((?![ens]\)|er\)|innen\))", re.UNICODE)
_MULTI_SPACE_RE = re.compile(r"\s{2,}")


def normalize_printed_label(text: str) -> str:
    """Normalise missing spaces carried over from printed labels."""
    out = _HYPHEN_CONJ_RE.sub(r"\1- \2", text.strip())
    out = _OPEN_PAREN_RE.sub(r"\1 (", out)
    return _MULTI_SPACE_RE.sub(" ", out)


@dataclass(frozen=True)
class AccountChartInfo:
    """Resolved chart-of-accounts classification for one account code."""

    cash_effect: AccountCashEffect | None
    cash_effect_code: str | None
    chart_source: str | None


@dataclass(frozen=True)
class FormattedAccountLabel:
    """Written-out display label and chart metadata for one account or line."""

    display_label: str | None
    label_truncated: bool
    cash_effect: AccountCashEffect | None
    cash_effect_code: str | None
    chart_source: str | None


def _matching_entries(
    item_code: str | None,
    entries: tuple[AccountChartEntry, ...] = ACCOUNT_CHART_ENTRIES,
) -> list[AccountChartEntry]:
    clean = (item_code or "").strip()
    if not clean:
        return []
    matches = [entry for entry in entries if clean.startswith(entry.prefix)]
    matches.sort(key=lambda entry: len(entry.prefix), reverse=True)
    return matches


def is_district_levy_account(
    item_code: str | None,
    *,
    prefix: str = DISTRICT_LEVY_ACCOUNT_PREFIX,
) -> bool:
    """Return whether ``item_code`` belongs to statutory Kontenart 5372 (Kreisumlage)."""
    clean = (item_code or "").strip()
    return clean.isdigit() and clean.startswith(prefix)


def lookup_account_chart(
    item_code: str | None,
    *,
    entries: tuple[AccountChartEntry, ...] = ACCOUNT_CHART_ENTRIES,
) -> AccountChartInfo:
    """Look up cash-effect classification and citation by account number (longest prefix)."""
    matches = _matching_entries(item_code, entries=entries)
    for entry in matches:
        if entry.cash_effect is not None:
            return AccountChartInfo(
                cash_effect=entry.cash_effect,
                cash_effect_code=entry.cash_effect_code,
                chart_source=entry.source,
            )
    return AccountChartInfo(
        cash_effect=None,
        cash_effect_code=None,
        chart_source=matches[0].source if matches else None,
    )


def format_account_label(
    item_code: str | None,
    printed_label: str,
    *,
    entries: tuple[AccountChartEntry, ...] = ACCOUNT_CHART_ENTRIES,
) -> FormattedAccountLabel:
    """Format an account or table line's display label and resolve chart metadata.

    - Empty printed labels return ``display_label=None`` so clients render a
      localised unnamed-account placeholder.
    - Known unambiguous abbreviations are expanded from ``entries``.
    - Labels cut off at the 50-character field limit end with ``"…"`` with
      ``label_truncated=True``, never guessing missing words.
    """
    info = lookup_account_chart(item_code, entries=entries)
    trimmed = printed_label.strip()
    code = (item_code or "").strip()
    if not trimmed:
        return FormattedAccountLabel(
            display_label=None,
            label_truncated=False,
            cash_effect=info.cash_effect,
            cash_effect_code=info.cash_effect_code,
            chart_source=info.chart_source,
        )

    matches = _matching_entries(code, entries=entries)
    current = trimmed
    is_truncated = False
    for entry in matches:
        for exp in entry.label_expansions:
            if exp.match.search(current):
                current = exp.match.sub(exp.replacement, current).strip()
        if (
            not is_truncated
            and entry.truncated_label_pattern is not None
            and entry.truncated_label_pattern.search(current)
        ):
            is_truncated = True

    # Lines without an account number still get the same "…" marking when their
    # printed label reaches the 50-character field cut-off (>= 48 chars) and
    # matches a known cut-off suffix.
    if not is_truncated and not code and len(current) >= 48:
        trunc_patterns = tuple(
            e.truncated_label_pattern for e in entries if e.truncated_label_pattern is not None
        )
        is_truncated = any(pattern.search(current) for pattern in trunc_patterns)

    normalized = normalize_printed_label(current)
    final_label = f"{normalized}…" if is_truncated and not normalized.endswith("…") else normalized
    return FormattedAccountLabel(
        display_label=final_label,
        label_truncated=is_truncated,
        cash_effect=info.cash_effect,
        cash_effect_code=info.cash_effect_code,
        chart_source=info.chart_source,
    )
