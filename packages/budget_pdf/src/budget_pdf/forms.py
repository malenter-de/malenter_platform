"""The model forms of Schleswig-Holstein's partial plans: which rows are totals.

Every total row is a sum or a difference of other rows, the same in every
column. The reader needs to know which rows are totals, because a total is
never broken down into items; the check recomputes them.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    """A total row: the rows it adds and the rows it subtracts.

    An optional rule applies only where its total row is printed: the
    financing rows 37 to 43 appear in the financial plan of the general
    finance product in some years, and nowhere else.
    """

    total: int
    plus: tuple[int, ...]
    minus: tuple[int, ...] = ()
    optional: bool = False

    @property
    def terms(self) -> tuple[int, ...]:
        """Every row the total is computed from."""
        return self.plus + self.minus

    @property
    def tolerance(self) -> int:
        """The largest difference rounding can explain: half a euro per term, and the total's own."""
        return (len(self.terms) + 1) // 2


def span(first: int, last: int) -> tuple[int, ...]:
    """Return the row numbers from first to last, both included."""
    return tuple(range(first, last + 1))


# The model forms of Schleswig-Holstein, as the plans 2021 to 2026 print them.
# Row 17 of the result plan ("davon Verfügungsmittel") is part of row 16 and
# in no total.
RULES = {
    "result": (
        Rule(10, span(1, 9)),
        Rule(18, span(11, 16)),
        Rule(19, (10,), (18,)),
        Rule(22, (20,), (21,)),
        Rule(23, (19, 22)),
        Rule(26, (23, 24), (25,)),
    ),
    "financial": (
        Rule(9, span(1, 8)),
        Rule(16, span(10, 15)),
        Rule(17, (9,), (16,)),
        Rule(26, span(18, 25)),
        Rule(34, span(27, 33)),
        Rule(35, (26,), (34,)),
        Rule(36, (17, 35)),
        Rule(43, (37, 38, 39), (40, 41, 42), optional=True),
    ),
}


# Statutory account-group prefixes (Kontengruppen) of the financial plan's
# optional financing block (rows 37 to 42, Muster 2 / 4 of Schleswig-Holstein).
# Detailed partial plans whose software omits rows 37 to 43 print these
# account items directly below row 36.
FINANCING_ACCOUNT_GROUPS: dict[str, int] = {
    "692": 37,
    "695": 38,
    "693": 39,
    "792": 40,
    "795": 41,
    "793": 42,
}

# Statutory German row labels of rows 37 to 42 (Muster 2 / 4 of
# Schleswig-Holstein), used when a partial plan prints only the financing
# account items below row 36 without printing the numbered row lines.
FINANCING_ROW_LABELS: dict[int, str] = {
    37: "Aufnahme von Krediten für Investitionen und Investitionsförderungsmaßnahmen",
    38: "Einzahlungen aus Rückflüssen von Darlehen aus der Anlage liquider Mittel",
    39: "Aufnahme von Kassenkrediten (ohne Kontokorrent)",
    40: "Tilgung von Krediten für Investitionen und Investitionsförderungsmaßnahmen",
    41: "Auszahlungen aus der Gewährung von Darlehen zur Anlage liquider Mittel",
    42: "Tilgung von Kassenkrediten (ohne Kontokorrent)",
}


def financing_row_for_account(item_no: str | None) -> int | None:
    """Return the financial-plan row (37..42) for a financing account number, or None.

    Matches six-to-eight-digit account numbers whose three-digit account-group
    prefix belongs to the statutory financing block (``692``, ``695``, ``693``,
    ``792``, ``795``, ``793``). Five-digit product numbers are ignored.
    """
    if item_no is None or len(item_no) < 6 or not item_no.isdigit():
        return None
    return FINANCING_ACCOUNT_GROUPS.get(item_no[:3])


# 27-row partial result plan variant: inserts row 18 ("Globale
# Minderaufwendungen nach § 26 Abs. 1 Satz 3 GemHVO", account group 59,
# subtracted in row 19), shifting rows 18..26 down by one to 19..27.
PARTIAL_RESULT_27 = (
    Rule(10, span(1, 9)),
    Rule(19, span(11, 16), (18,)),
    Rule(20, (10,), (19,)),
    Rule(23, (21,), (22,)),
    Rule(24, (20, 23)),
    Rule(27, (24, 25), (26,)),
)


# The overall plans (Muster 1 and 2 of Schleswig-Holstein).
# The overall result plan omits row 17 ("davon Verfügungsmittel"), shifting
# rows 17 to 22 up by one. Depending on the year it closes at row 24 (reserve
# drawdown in 23: "Zeilen 22 und 23") or at row 25 (global expense reduction
# in 23, account group 59, and reserve drawdown in 24, account group 49:
# "Zeile 22 abzgl. Zeile 23 und 24", i.e. 22 - 23 + 24; row 23 is 0 in the
# 2026 archived supplement, so this sign follows the printed formula and has
# not yet been observed on a non-zero real document).
OVERALL_RESULT_BASE = (
    Rule(10, span(1, 9)),
    Rule(17, span(11, 16)),
    Rule(18, (10,), (17,)),
    Rule(21, (19,), (20,)),
    Rule(22, (18, 21)),
)
OVERALL_FINANCIAL = (
    *RULES["financial"],
    Rule(44, (36, 43), optional=True),
    Rule(48, (44, 45, 47), (46,), optional=True),
)


# The overall annual accounts statements (Jahresabschluss: Ergebnisrechnung and
# Finanzrechnung). Outflow rows printed with a leading `-` carry a trailing
# minus sign in the PDF (result row 20; financial rows 35b, 40, 41, 42, 46), so
# their totals add the signed row values.
ACCOUNTS_RESULT_BASE = (
    Rule(10, span(1, 9)),
    Rule(17, span(11, 16)),
    Rule(18, (10,), (17,)),
    Rule(21, (19, 20)),
    Rule(22, (18, 21)),
)
ACCOUNTS_FINANCIAL = (
    Rule(9, span(1, 8)),
    Rule(16, span(10, 15)),
    Rule(17, (9,), (16,)),
    Rule(26, span(18, 25)),
    Rule(34, span(27, 33)),
    Rule(35, (26,), (34,)),
    Rule(36, (17, 35)),
    Rule(43, (37, 38, 39, 40, 41, 42), optional=True),
    Rule(44, (36, 43), optional=True),
    Rule(48, (44, 45, 46, 47), optional=True),
)


def rules(
    statement: str,
    *,
    overall: bool = False,
    accounts: bool = False,
    rows: Collection[int] | None = None,
) -> tuple[Rule, ...]:
    """Return the total rules for a partial, overall or annual-accounts statement."""
    if accounts:
        if statement == "financial":
            return ACCOUNTS_FINANCIAL
        if statement == "result":
            closing = (
                Rule(25, (22, 24), (23,))
                if rows is not None and 25 in rows
                else Rule(24, (22, 23), optional=True)
            )
            return (*ACCOUNTS_RESULT_BASE, closing)
        raise KeyError(statement)
    if not overall:
        if statement == "result" and rows is not None and 27 in rows:
            return PARTIAL_RESULT_27
        if statement == "financial" and rows is not None and 44 in rows:
            return (*RULES["financial"], Rule(44, (36, 43), optional=True))
        return RULES[statement]
    if statement == "financial":
        return OVERALL_FINANCIAL
    if statement == "result":
        closing = (
            Rule(25, (22, 24), (23,))
            if rows is not None and 25 in rows
            else Rule(24, (22, 23), optional=True)
        )
        return (*OVERALL_RESULT_BASE, closing)
    raise KeyError(statement)


def totals(
    statement: str,
    *,
    overall: bool = False,
    accounts: bool = False,
    rows: Collection[int] | None = None,
) -> set[int]:
    """Return the numbers of the total rows of a statement's form."""
    return {rule.total for rule in rules(statement, overall=overall, accounts=accounts, rows=rows)}


def expense_rows(
    statement: str,
    *,
    overall: bool = False,
    rows: Collection[int] | None = None,
) -> set[int]:
    """Return the expense or outflow row numbers that some layouts print negative.

    These are the subtracted terms of the form's rules together with the
    component rows that sum into a subtracted total (plus row 17 `davon
    Verfügungsmittel` on partial result plans).
    """
    if statement == "financial":
        return {10, 11, 12, 13, 14, 15, 16, 27, 28, 29, 30, 31, 32, 33, 34, 40, 41, 42, 46}
    if statement == "result":
        if overall:
            extra = {23} if rows is not None and 25 in rows else set()
            return {11, 12, 13, 14, 15, 16, 17, 20} | extra
        if rows is not None and 27 in rows:
            return {11, 12, 13, 14, 15, 16, 17, 18, 19, 22, 26}
        return {11, 12, 13, 14, 15, 16, 17, 18, 21, 25}
    raise KeyError(statement)


def place_unnumbered_total(
    statement: str,
    label: str,
    previous: int,
    following: int | None,
    existing: Collection[int],
    *,
    overall: bool = False,
) -> int | None:
    """Place a total row printed without a row number using its label and position.

    Returns the form row number when both the printed label and the position
    between `previous` and `following` uniquely identify a total row that has
    not yet been read, or None otherwise.
    """
    if overall:
        return None
    low = " ".join(label.lower().split())
    if statement == "result":
        candidates: tuple[tuple[int, int, bool], ...] = (
            (10, 0, low == "erträge" or low.startswith("erträge (")),
            (18, 11, low == "aufwendungen" or low.startswith("aufwendungen (")),
            (19, 17, "ergebnis" in low and "laufenden verwaltungstätigkeit" in low),
            (22, 20, "finanzergebnis" in low),
            (23, 21, "ergebnis vor berücksichtigung" in low),
            (26, 24, low == "ergebnis" or low.startswith("ergebnis (")),
        )
    elif statement == "financial":
        candidates = (
            (9, 0, "einzahlungen aus" in low and "verwaltungstätigkeit" in low),
            (16, 10, "auszahlungen aus" in low and "verwaltungstätigkeit" in low),
            (17, 15, "saldo aus laufender verwaltungstätigkeit" in low),
            (
                26,
                18,
                "investiven einzahlungen" in low or "einzahlungen aus investitionstätigkeit" in low,
            ),
            (
                34,
                27,
                "investiven auszahlungen" in low or "auszahlungen aus investitionstätigkeit" in low,
            ),
            (35, 33, "saldo aus investitionstätigkeit" in low),
            (36, 34, "finanzmittelüberschuss" in low),
        )
    else:
        return None
    for row_no, min_prev, matched in candidates:
        if not matched or row_no in existing:
            continue
        if min_prev <= previous < row_no and (following is None or row_no < following):
            return row_no
    return None
