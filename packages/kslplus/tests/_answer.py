"""An invented KSLplus answer: the form of the portal, the figures of nobody."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

FIELDS = ("ergebnisVvJ", "ansatzVJ", "ansatzPj", "fp1", "fp2", "fp3")

type Accounts = Mapping[tuple[str, int, int], tuple[float, ...]]

# (form row, product, account) -> the six columns of a plan.
RESULT_ACCOUNTS: Accounts = {
    ("1", 61100, 4011000): (1000.10, 1100, 1200, 1300, 1400, 1500),
    ("2", 21110, 4141000): (500.25, 600, 700, 700, 700, 700),
    # 0.1 + 0.2 in binary: the noise the server's sums carry.
    ("11", 21110, 5012000): (0.1 + 0.2, 400, 500, 500, 500, 500),
    ("13", 21110, 5211000): (100, 200, 300, 300, 300, 300),
    ("13", 21110, 5241000): (50, 60, 70, 70, 70, 70),
    ("14", 21110, 5711000): (10, 10, 10, 10, 10, 10),
    # Repeats the depreciation of row 14.
    ("26", 21110, 5711000): (10, 10, 10, 10, 10, 10),
}


# Total of the form -> its terms, minus those that are subtracted.
TOTALS: Mapping[int, tuple[int, ...]] = {
    10: tuple(range(1, 10)),
    17: tuple(range(11, 17)),
    18: (10, -17),
    21: (19, -20),
    22: (18, 21),
    25: (22, 23, 24),
    28: (26, -27),
    31: (29, -30),
}


def leaf(product: int, account: int, amounts: tuple[float, ...], label: str) -> dict[str, Any]:
    """Return one product and account as the portal writes it."""
    return {
        "id": "made up by the server",
        "produkt": product,
        "produktStellen": 5,
        "konto": account,
        "kontoStellen": 7,
        "bezeichnung": label,
        "unterEbenen": None,
        **dict(zip(FIELDS, amounts, strict=True)),
    }


def answer(year: int = 2026, accounts: Accounts = RESULT_ACCOUNTS) -> dict[str, Any]:
    """Return a whole result-plan answer whose totals are computed here."""
    sums: dict[int, list[float]] = {}
    rows: list[dict[str, Any]] = []
    for number in range(1, 32):
        leaves = [
            leaf(product, account, amounts, f"Konto {account}")
            for (row, product, account), amounts in accounts.items()
            if row == str(number)
        ]
        terms = TOTALS.get(number)
        sums[number] = [
            sum(entry[field] for entry in leaves)
            if terms is None
            else sum(sums[abs(term)][column] * (1 if term > 0 else -1) for term in terms)
            for column, field in enumerate(FIELDS)
        ]
        rows.append(
            {
                "zeile": str(number),
                "bezeichnung": f"Zeile {number} ({11 if number > 10 else 40})",
                "opZeichen": "+" if terms is None else "=",
                "benutzteZeilen": [str(abs(term)) for term in terms or ()],
                # A row without accounts still carries one empty branch.
                "details": {"unterEbenen": leaves or [{}]} if terms is None else None,
                **dict(zip(FIELDS, sums[number], strict=True)),
            }
        )
    return {"jahre": [year + offset for offset in range(-2, 4)], "zeilen": rows}


def write(path: Path, content: Mapping[str, Any]) -> Path:
    """Write ``content`` as the one-line JSON the portal answers with."""
    path.write_text(json.dumps(content), encoding="utf-8")
    return path
