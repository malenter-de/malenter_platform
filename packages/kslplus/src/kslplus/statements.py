"""Read one KSLplus statement answer into the neutral budget reading.

KSLplus answers ``GetHaushaltsSummeByProdukt`` with the rows of the state's
model form and, below each row, a tree whose leaves are one product and one
account each. The answer names neither its state nor its kind, so both are
handed in and checked against the years it carries.

The reading holds one overall table in cents. Every row keeps its accounts as
items, so ``malenter.statement_checks`` proves both the form's totals and that
the accounts below a row add up to it. A supplementary budget's answer holds
the changes only; its columns carry ``part="change"``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from malenter.reading import OVERALL_UNIT, Column, Item, Reading, Row, SubRow, Table

# Field of the answer, what it holds, and its year relative to the plan year.
_PLAN_FIELDS: tuple[tuple[str, str, int], ...] = (
    ("ergebnisVvJ", "result", -2),
    ("ansatzVJ", "plan", -1),
    ("ansatzPj", "plan", 0),
    ("fp1", "plan", 1),
    ("fp2", "plan", 2),
    ("fp3", "plan", 3),
)
_YEARS_COVERED = tuple(offset for _field, _kind, offset in _PLAN_FIELDS)
_ROW_CODE = re.compile(r"^(\d{1,2})([a-f]?)$")
_GROUPS = re.compile(r"\(([^()]*)\)\s*$")
_GROUP = re.compile(r"\d{2,3}")
# First digit of an account in the municipal chart of accounts.
_STATEMENT_BY_CLASS = {"4": "result", "5": "result", "6": "financial", "7": "financial"}
# The server adds binary floats; what is left beyond a cent must be noise.
_NOISE_CENTS = Decimal("0.01")


class KslplusError(ValueError):
    """Raised when an answer is not the statement it was declared to be."""


@dataclass(frozen=True)
class _Leaf:
    line: int
    product: str
    account: str
    label: str
    amounts: dict[int, int]


def _cents(value: object, context: str) -> int:
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int | Decimal):
        msg = f"{context}: expected a number, got {value!r}"
        raise KslplusError(msg)
    cents = Decimal(value) * 100
    rounded = cents.to_integral_value()
    if abs(cents - rounded) > _NOISE_CENTS:
        msg = f"{context}: {value} is no amount in cents"
        raise KslplusError(msg)
    return int(rounded)


def _amounts(
    node: Mapping[str, Any], columns: tuple[tuple[int, str], ...], context: str
) -> dict[int, int]:
    return {number: _cents(node.get(field), f"{context} {field}") for number, field in columns}


def _tree_leaves(node: Mapping[str, Any]) -> Iterator[Mapping[str, Any]]:
    children = node.get("unterEbenen")
    if children:
        for child in children:
            yield from _tree_leaves(child)
    else:
        yield node


def _account_groups(label: str) -> list[str]:
    """Return the account groups a label closes with, e.g. ``(441,442,446)``."""
    match = _GROUPS.search(label)
    if match is None or "Zeile" in match.group(1):  # German: "row", a total's formula
        return []
    return _GROUP.findall(match.group(1))


class _Reader:
    """Numbers the records of one answer and turns its rows into table rows."""

    def __init__(self, columns: tuple[tuple[int, str], ...]) -> None:
        self.columns = columns
        self.lines = 0
        self.classes: set[str] = set()
        self.seen: set[tuple[str, str]] = set()

    def _next_line(self) -> int:
        self.lines += 1
        return self.lines

    def leaves(self, row: Mapping[str, Any], code: str) -> list[_Leaf]:
        details = row.get("details")
        if not details:
            return []
        found: list[_Leaf] = []
        for node in _tree_leaves(details):
            context = f"row {code}"
            account, product = node.get("konto"), node.get("produkt")
            if not account or not product:
                if any(_amounts(node, self.columns, context).values()):
                    msg = f"{context}: an amount names no product and account"
                    raise KslplusError(msg)
                continue  # An empty placeholder below a row without accounts.
            line = self._next_line()
            account = str(account).zfill(int(node.get("kontoStellen") or 0))
            product = str(product).zfill(int(node.get("produktStellen") or 0))
            context = f"row {code} product {product} account {account}"
            found.append(
                _Leaf(
                    line,
                    product,
                    account,
                    str(node.get("bezeichnung") or "").strip(),
                    _amounts(node, self.columns, context),
                )
            )
        return found


def _read_columns(year: int, years: object, *, supplement: bool) -> list[Column]:
    expected = [year + offset for offset in _YEARS_COVERED]
    if years != expected:
        msg = f"the answer covers {years}, a plan of {year} covers {expected}"
        raise KslplusError(msg)
    # A supplementary budget changes the plan year and the planning after it; what
    # its answer repeats of earlier years is not part of the supplement.
    return [
        Column(number, kind, year + offset, part="change" if supplement else None)
        for number, (_field, kind, offset) in enumerate(_PLAN_FIELDS, start=1)
        if not supplement or offset >= 0
    ]


def read_statement(path: Path, *, kind: str, year: int, supplement: int | None = None) -> Reading:
    """Read one archived answer of ``GetHaushaltsSummeByProdukt``.

    Args:
        path: The archived JSON answer.
        kind: ``budget_plan`` or ``supplementary_budget``, as the source declares it.
        year: The plan year of the state the answer belongs to.
        supplement: Number of the supplementary budget; required for that kind.

    Returns:
        A reading with one overall table in cents. ``source_line`` is the
        1-based position of a record (a form row or an account) in the answer.

    Raises:
        KslplusError: If the answer does not match its declaration or its shape.
    """
    if kind not in {"budget_plan", "supplementary_budget"}:
        msg = f"cannot read kind {kind!r}; expected budget_plan or supplementary_budget"
        raise KslplusError(msg)
    if (kind == "supplementary_budget") != (supplement is not None):
        msg = f"kind {kind!r} does not fit supplement number {supplement!r}"
        raise KslplusError(msg)
    answer = json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)
    if not isinstance(answer, dict) or not isinstance(answer.get("zeilen"), list):
        msg = "the answer holds no list of form rows"
        raise KslplusError(msg)

    columns = _read_columns(year, answer.get("jahre"), supplement=supplement is not None)
    fields = tuple((column.number, _PLAN_FIELDS[column.number - 1][0]) for column in columns)
    reader = _Reader(fields)
    rows: dict[int, Row] = {}
    subrows: dict[str, SubRow] = {}
    skipped: list[tuple[int, str]] = []
    left_out: set[str] = set()
    for raw in answer["zeilen"]:
        code = str(raw.get("zeile") or "")
        match = _ROW_CODE.fullmatch(code)
        if match is None:
            msg = f"unknown row code {code!r}"
            raise KslplusError(msg)
        line = reader._next_line()
        label = str(raw.get("bezeichnung") or "").strip()
        leaves = reader.leaves(raw, code)
        accounts = {(leaf.product, leaf.account) for leaf in leaves}
        if (accounts and accounts <= reader.seen) or left_out & set(
            raw.get("benutzteZeilen") or ()
        ):
            # A memo row repeats accounts of an earlier row ("davon", net depreciation).
            left_out.add(code)
            skipped.append((line, f"memo row {code} repeats accounts already read"))
            continue
        if accounts & reader.seen or len(accounts) != len(leaves):
            msg = f"row {code}: an account stands below two rows"
            raise KslplusError(msg)
        reader.seen |= accounts
        reader.classes |= {leaf.account[0] for leaf in leaves}
        amounts = _amounts(raw, fields, f"row {code}")
        operator = raw.get("opZeichen") or None
        if match.group(2):
            if leaves and any(any(leaf.amounts.values()) for leaf in leaves):
                skipped.extend((leaf.line, f"account below sub-row {code}") for leaf in leaves)
            subrows[code] = SubRow(
                code,
                groups=_account_groups(label),
                words=[label],
                amounts=amounts,
                operator=operator,
                source_line=line,
            )
            continue
        number = int(match.group(1))
        if number in rows:
            msg = f"row {code} stands twice"
            raise KslplusError(msg)
        rows[number] = Row(
            number,
            groups=_account_groups(label),
            words=[label],
            amounts=amounts,
            operator=operator,
            source_line=line,
            items=[
                Item(
                    leaf.account,
                    number,
                    words=[leaf.label],
                    amounts=leaf.amounts,
                    source_line=leaf.line,
                    item_kind="account",
                    account=leaf.account,
                    product=leaf.product,
                )
                for leaf in leaves
            ],
        )

    statements = {_STATEMENT_BY_CLASS.get(first) for first in reader.classes}
    if len(statements) != 1 or None in statements:
        msg = f"accounts of the classes {sorted(reader.classes)} make no single statement"
        raise KslplusError(msg)
    table = Table(
        statement=str(statements.pop()),
        year=year,
        unit=OVERALL_UNIT,
        parents=[],
        columns=columns,
        rows=rows,
        subrows=subrows,
        supplement=supplement,
        overall=True,
        cents=True,
        source_lines=[1],
    )
    return Reading(tables=[table], skipped=skipped, source_lines=reader.lines)
