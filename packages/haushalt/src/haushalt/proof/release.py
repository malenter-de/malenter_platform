"""Read a release folder's files into the shape the comparison needs."""

from __future__ import annotations

import csv
import json
import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

ACCOUNTS_KIND = "annual_accounts"
SUPPLEMENT_KIND = "supplementary_budget"
COMMITMENT = "commitment"
# The result rows below the annual result are named by what they are: a
# supplement inserts one and renumbers the rest.
_RESERVE_ROW = 23
_SUB_ROW = re.compile(r"\d{1,2}[a-f]")


def account_of(row: str) -> str:
    """Return the account or product number of an item's row key, else the row itself."""
    return row.rpartition("/")[2].partition(":")[0]


@dataclass(frozen=True)
class Unit:
    """One line of ``units.csv``."""

    plan_year: int
    slug: str
    level: str
    key: str
    code: str
    parent: str


@dataclass(frozen=True)
class Value:
    """One released amount: in force, and as the plan first decided it.

    ``original_page`` is the plan's page of the original amount; it is ``None``
    for a line only a supplement has (``supplement_only=True``).
    """

    in_force: int
    original: int
    page: int | None
    supplement: str
    original_page: int | None
    supplement_only: bool = False


@dataclass(frozen=True)
class DroppedItem:
    """One original account-line cell dropped from figures in force by a supplement."""

    amount_eur: int
    page: int | None
    supplement: str


@dataclass
class Statement:
    """One released table of a unit.

    ``rows`` maps a row key to ``column number -> Value``; ``periods`` maps a
    column number to its fiscal year or ``"commitment"``.
    """

    rows: dict[str, dict[int, Value]] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)
    periods: dict[int, int | str] = field(default_factory=dict)


# (plan year, is annual accounts, unit slug, statement) -> part -> table
Key = tuple[int, bool, str, str]


@dataclass(frozen=True)
class Document:
    """One line of ``documents.csv``."""

    plan_year: int
    kind: str
    sha256: str
    title: str


@dataclass
class Release:
    """The released files: documents, units, amounts and any dropped item cells."""

    documents: list[Document]
    units: dict[tuple[int, str], Unit]
    statements: dict[Key, dict[int, Statement]]
    dropped: dict[tuple[int, str, str, int, str, int], DroppedItem] = field(default_factory=dict)
    has_dropped_list: bool = False

    def statement(
        self, year: int, slug: str, statement: str, *, accounts: bool = False, part: int = 0
    ) -> Statement | None:
        """Return one released table; ``part`` 0 is the unit's first one."""
        parts = self.statements.get((year, accounts, slug, statement))
        if not parts:
            return None
        return parts.get(part or min(parts))

    def roots(self, year: int, root_levels: Collection[str]) -> set[str]:
        """Return the slugs of the units of ``year`` that hold the whole budget."""
        return {
            unit.slug
            for (plan_year, _), unit in self.units.items()
            if plan_year == year
            and (unit.level in root_levels or (not unit.parent and not unit.key))
        }

    def overall_unit(self, year: int, root_levels: Collection[str]) -> str | None:
        """Return the slug of the unit holding the printed overall plan of ``year``."""
        return next(
            (
                unit.slug
                for (plan_year, _), unit in self.units.items()
                if plan_year == year
                and not unit.parent
                and not unit.key
                and unit.level not in root_levels
                and self._has_plan(year, unit.slug)
            ),
            None,
        )

    def _has_plan(self, year: int, slug: str) -> bool:
        return any((year, False, slug, name) in self.statements for name in ("result", "financial"))

    def leaves(self, year: int, statement: str, roots: Collection[str]) -> list[str]:
        """Return the units whose ``statement`` table no unit below them repeats.

        ``roots`` are the slugs of the whole-budget units, which are never
        leaves.
        """
        holders = {
            slug
            for plan_year, accounts, slug, name in self.statements
            if plan_year == year and not accounts and name == statement and slug not in roots
        }
        above: set[str] = set()
        for slug in holders:
            parent = self.units[(year, slug)].parent
            while parent and parent not in above:
                above.add(parent)
                parent = self.units[(year, parent)].parent
        return sorted(holders - above)


def result_row_key(row_no: int, label: str) -> str:
    """Return the key of a result-statement row, by role below the annual result."""
    if row_no >= _RESERVE_ROW:
        if label.startswith("Jahresergebnis unter"):
            return "after_reserve"
        if label.startswith("Inanspruchnahme"):
            return "reserve_use"
        if "Minderaufw" in label:
            return "global_cut"
    return str(row_no)


def _row_key(statement: str, line: Mapping[str, str]) -> str:
    item = line["item_no"]
    if item:
        if line["breakdown"] != "false":
            return f"{line['row_no']}/{item}"
        if _SUB_ROW.fullmatch(item):
            return item
        # Memo and product lines repeat a number below one row.
        return f"{line['row_no']}/{item}:{line['position']}"
    if statement == "result":
        return result_row_key(int(line["row_no"]), line["label"])
    return line["row_no"]


def _value(line: Mapping[str, str], supplements: Collection[str]) -> Value:
    in_force = int(line["amount_eur"])
    replaced = line["replaced_amount_eur"]
    page = int(line["page"]) if line["page"] else None
    supplement_only = False
    if replaced:
        original = int(replaced)
        original_page = int(line["replaced_page"]) if line["replaced_page"] else None
    elif line["supplement"] or line["document_sha256"] in supplements:
        # A supplement's own new line was not there when the plan was decided,
        # whether or not its row says which supplement it is from.
        original, original_page, supplement_only = 0, None, True
    else:
        original, original_page = in_force, page
    return Value(in_force, original, page, line["supplement"], original_page, supplement_only)


def _load_dropped_items(
    folder: Path,
) -> tuple[dict[tuple[int, str, str, int, str, int], DroppedItem], bool]:
    """Read supplement-dropped account-line cells from frozen unit API answers or CSV."""
    dropped: dict[tuple[int, str, str, int, str, int], DroppedItem] = {}
    has_list = False
    dropped_csv = folder / "dropped_items.csv"
    if dropped_csv.is_file():
        has_list = True
        for line in _rows(dropped_csv):
            item = line.get("item_no", "")
            if not item:
                continue
            key = (
                int(line["plan_year"]),
                line["unit_slug"],
                line["statement"],
                int(line["part"]),
                item,
                int(line["column_no"]),
            )
            page = int(line["page"]) if line.get("page") else None
            dropped[key] = DroppedItem(int(line["amount_eur"]), page, line.get("supplement", ""))
    api_budget = folder / "api" / "v1" / "budget"
    if api_budget.is_dir():
        unit_files = sorted(api_budget.glob("*/plans/*/units/*.json"))
        if unit_files:
            has_list = True
        for unit_file in unit_files:
            payload = json.loads(unit_file.read_text(encoding="utf-8"))
            plan_year = int(payload["plan_year"])
            slug = str(payload["unit"]["slug"])
            for tbl in payload.get("tables", []):
                statement = str(tbl["statement"])
                part = int(tbl["part"])
                columns = tbl.get("columns", [])
                for ln in tbl.get("lines", []):
                    item = ln.get("item")
                    replaced_list = ln.get("replaced")
                    amounts_list = ln.get("amounts", [])
                    if not item or not replaced_list:
                        continue
                    for col, amt, rep in zip(columns, amounts_list, replaced_list, strict=True):
                        if amt is None and isinstance(rep, dict):
                            col_no = int(col["column"])
                            page_raw = rep.get("page")
                            dropped[(plan_year, slug, statement, part, str(item), col_no)] = (
                                DroppedItem(
                                    int(rep["amount_eur"]),
                                    int(page_raw) if page_raw is not None else None,
                                    str(rep.get("supplement", "")),
                                )
                            )
    return dropped, has_list


def _rows(path: Path) -> Iterable[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        yield from csv.DictReader(handle)


def load_release(folder: Path) -> Release:
    """Read ``documents.csv``, ``units.csv`` and ``amounts.csv`` of a release folder."""
    documents = [
        Document(int(line["plan_year"]), line["kind"], line["sha256"], line["title"])
        for line in _rows(folder / "documents.csv")
    ]
    accounts_documents = {doc.sha256 for doc in documents if doc.kind == ACCOUNTS_KIND}
    supplements = {doc.sha256 for doc in documents if doc.kind == SUPPLEMENT_KIND}
    units = {
        (int(line["plan_year"]), line["slug"]): Unit(
            int(line["plan_year"]),
            line["slug"],
            line["level"],
            line["key"],
            line["code"],
            line["parent_slug"],
        )
        for line in _rows(folder / "units.csv")
    }
    statements: dict[Key, dict[int, Statement]] = {}
    for line in _rows(folder / "amounts.csv"):
        statement = line["statement"]
        key: Key = (
            int(line["plan_year"]),
            line["document_sha256"] in accounts_documents,
            line["unit_slug"],
            statement,
        )
        table = statements.setdefault(key, {}).setdefault(int(line["part"]), Statement())
        column = int(line["column_no"])
        table.periods[column] = int(line["fiscal_year"]) if line["fiscal_year"] else COMMITMENT
        row = _row_key(statement, line)
        table.labels.setdefault(row, line["label"])
        table.rows.setdefault(row, {})[column] = _value(line, supplements)
    dropped, has_dropped_list = _load_dropped_items(folder)
    return Release(documents, units, statements, dropped, has_dropped_list)
