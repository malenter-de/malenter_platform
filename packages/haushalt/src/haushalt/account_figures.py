"""Account figures from a budget portal, attached to the released plan rows.

A printed plan stops at product and row; a portal's data interface names the
accounts below. This module joins both: for every released row of a product it
sums the portal's accounts of that product and row, supplementary budgets
included, and attaches them as the row's breakdown wherever the sum *is* the
released figure. Where it is not, the adopted document's figure stands alone
and the cell is reported, so a portal can add detail to a release but never
change a total. Without loaded account figures a release is what it was.

The matching is pure; only :func:`fetch_account_documents` and
:func:`attach_account_figures` touch the database.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import psycopg

from haushalt.load import ACCOUNT_FIGURE_READERS, round_cents_half_away_from_zero

# What a portal answer is called among a release's documents: it is neither the
# adopted plan nor a supplementary budget, so nothing may select it as one.
PUBLISHED_KIND = "budget_data"
_CENTS_PER_EURO = 100
# Released rows are whole euros, account figures are cents: a row equals its
# accounts when it is their sum rounded.
_ROUNDING_CENTS = 50

type FigureKey = tuple[str, int]
type AccountKey = tuple[str, str]


@dataclass(frozen=True)
class AccountFigure:
    """One account of one product in one portal answer, in cents."""

    label: str
    source_line: int
    cents: Mapping[FigureKey, int]


@dataclass(frozen=True)
class AccountDocument:
    """One loaded portal answer: a statement of a plan or of its supplement."""

    document_id: int
    plan_year: int
    statement: str
    supplement: int | None
    sha256: str
    title: str
    official_url: str
    fetched_at: datetime
    source_date: date | None
    source_lines: int | None
    check_status: str
    figures: Mapping[AccountKey, AccountFigure]


@dataclass(frozen=True)
class ReleasedRow:
    """One released form row of a product, with the figures it carries."""

    unit_slug: str
    product: str
    statement: str
    part: int
    position: int
    row_no: int
    account_groups: tuple[str, ...]
    check_status: str
    # (kind, fiscal year) -> (column number, whole euros)
    cells: Mapping[FigureKey, tuple[int, int]]


@dataclass(frozen=True)
class AttachedCell:
    """One amount of an attached account line and where it stands."""

    column_no: int
    kind: str
    fiscal_year: int
    amount_eur: int
    document_sha256: str
    source_line: int
    supplement: int | None = None
    replaced_amount_eur: int | None = None
    replaced_document_sha256: str | None = None
    replaced_source_line: int | None = None


@dataclass(frozen=True)
class AttachedLine:
    """One account below a released row."""

    row: ReleasedRow
    product: str
    account: str
    label: str
    cells: tuple[AttachedCell, ...]


@dataclass(frozen=True)
class AccountDifference:
    """A released figure the portal's accounts do not add up to."""

    plan_year: int
    statement: str
    product: str
    account_groups: tuple[str, ...]
    kind: str
    fiscal_year: int
    released_eur: int
    accounts_cents: int

    def to_manifest_dict(self) -> dict[str, Any]:
        """Serialise this difference for ``manifest.json``."""
        return {
            "plan_year": self.plan_year,
            "statement": self.statement,
            "product": self.product,
            "account_groups": list(self.account_groups),
            "kind": self.kind,
            "fiscal_year": self.fiscal_year,
            "released_eur": self.released_eur,
            "accounts_eur": f"{self.accounts_cents / _CENTS_PER_EURO:.2f}",
        }


@dataclass(frozen=True)
class AccountFiguresSummary:
    """What a plan year's portal figures added to a release, and what they did not."""

    plan_year: int
    documents: tuple[str, ...] = ()
    lines: int = 0
    cells_matched: int = 0
    cells_without_supplement: int = 0
    differences: tuple[AccountDifference, ...] = ()
    # Loaded answers left out, each with the reason.
    left_out: tuple[str, ...] = ()

    def to_manifest_dict(self) -> dict[str, Any]:
        """Serialise this summary for ``manifest.json``."""
        return {
            "plan_year": self.plan_year,
            "documents": list(self.documents),
            "account_lines": self.lines,
            "row_figures_matched": self.cells_matched,
            "row_figures_matched_without_supplement": self.cells_without_supplement,
            "differences": [d.to_manifest_dict() for d in self.differences],
            "left_out": list(self.left_out),
        }


@dataclass
class _Matches:
    lines: list[AttachedLine] = field(default_factory=list)
    matched: int = 0
    without_supplement: int = 0
    differences: list[AccountDifference] = field(default_factory=list)


def _equals(released_eur: int, cents: int) -> bool:
    return abs(released_eur * _CENTS_PER_EURO - cents) <= _ROUNDING_CENTS


def _figure(document: AccountDocument, key: AccountKey, column: FigureKey) -> int:
    figure = document.figures.get(key)
    return 0 if figure is None else figure.cents.get(column, 0)


def _attached_cell(
    key: AccountKey,
    column: FigureKey,
    column_no: int,
    plan: AccountDocument,
    supplements: Sequence[AccountDocument],
) -> AttachedCell | None:
    """Return the account's figure in force after ``supplements``, with its evidence."""
    kind, year = column
    planned = plan.figures.get(key)
    planned_cents = _figure(plan, key, column)
    changing = [doc for doc in supplements if _figure(doc, key, column)]
    in_force = planned_cents + sum(_figure(doc, key, column) for doc in changing)
    if not changing:
        if planned is None:
            return None
        return AttachedCell(
            column_no,
            kind,
            year,
            round_cents_half_away_from_zero(planned_cents),
            plan.sha256,
            planned.source_line,
        )
    last = changing[-1]
    return AttachedCell(
        column_no,
        kind,
        year,
        round_cents_half_away_from_zero(in_force),
        last.sha256,
        last.figures[key].source_line,
        supplement=last.supplement,
        replaced_amount_eur=(
            None if planned is None else round_cents_half_away_from_zero(planned_cents)
        ),
        replaced_document_sha256=None if planned is None else plan.sha256,
        replaced_source_line=None if planned is None else planned.source_line,
    )


def match_account_figures(
    rows: Sequence[ReleasedRow],
    plan: AccountDocument,
    supplements: Sequence[AccountDocument] = (),
) -> tuple[list[AttachedLine], int, int, list[AccountDifference]]:
    """Attach the accounts of one statement to the released rows they add up to.

    A product can stand twice in a plan, under its old and its new number; the
    accounts then go, column by column, to the row that carries the figure.
    A year a printed supplement leaves untouched while the portal changes it is
    matched with the plan's accounts alone, as the released figure is the
    plan's; those cells are counted separately.

    Returns:
        ``(lines, matched figures, matched without supplement, differences)``.
    """
    out = _Matches()
    supplements = sorted(supplements, key=lambda doc: doc.supplement or 0)
    accounts_by_product: dict[str, set[str]] = defaultdict(set)
    for document in (plan, *supplements):
        for product, account in document.figures:
            accounts_by_product[product].add(account)

    groups: dict[tuple[str, tuple[str, ...]], list[ReleasedRow]] = defaultdict(list)
    for row in rows:
        groups[(row.product, row.account_groups)].append(row)

    for (product, prefixes), members in groups.items():
        keys = [
            (product, account)
            for account in sorted(accounts_by_product.get(product, ()))
            if account.startswith(prefixes)
        ]
        used: dict[int, list[tuple[FigureKey, Sequence[AccountDocument]]]] = defaultdict(list)
        for column in sorted({column for row in members for column in row.cells}):
            planned = sum(_figure(plan, key, column) for key in keys)
            change = sum(_figure(doc, key, column) for doc in supplements for key in keys)
            carrying = [
                index for index, row in enumerate(members) if row.cells.get(column, (0, 0))[1]
            ]
            released = sum(members[index].cells[column][1] for index in carrying)
            applied: Sequence[AccountDocument]
            if len(carrying) <= 1 and _equals(released, planned + change):
                applied = supplements
            elif len(carrying) <= 1 and _equals(released, planned):
                applied = ()
                out.without_supplement += 1
            else:
                out.differences.append(
                    AccountDifference(
                        plan.plan_year,
                        plan.statement,
                        product,
                        prefixes,
                        *column,
                        released,
                        planned + change,
                    )
                )
                continue
            if carrying:
                out.matched += 1
            # A zero row may still hold accounts that cancel out; it goes to the only row.
            target = carrying[0] if carrying else (0 if len(members) == 1 else None)
            if target is not None and column in members[target].cells:
                used[target].append((column, applied))
        for index, columns in sorted(used.items()):
            row = members[index]
            for key in keys:
                cells = [
                    cell
                    for column, applied in columns
                    if (cell := _attached_cell(key, column, row.cells[column][0], plan, applied))
                    is not None
                ]
                if not any(cell.amount_eur or cell.replaced_amount_eur for cell in cells):
                    continue
                figure = next(
                    doc.figures[key] for doc in (plan, *supplements) if key in doc.figures
                )
                out.lines.append(AttachedLine(row, product, key[1], figure.label, tuple(cells)))
    return out.lines, out.matched, out.without_supplement, out.differences


def fetch_account_documents(
    cur: psycopg.Cursor[Any], *, ars: str, plan_year: int
) -> tuple[list[AccountDocument], list[str]]:
    """Return the newest loaded portal answer per statement and supplement of a plan year.

    An answer whose own totals do not add up to the cent is left out; the second
    list names those with the reason.
    """
    loads = cur.execute(
        """
        SELECT DISTINCT ON (pt.statement, cl.supplement)
            pt.id, pt.statement, cl.supplement, d.id, d.sha256, d.title, d.official_url,
            d.fetched_at, d.source_date, d.source_lines, pt.check_status
        FROM haushalt.current_load cl
        JOIN core.area a ON a.id = cl.area_id
        JOIN core.document d ON d.id = cl.document_id
        JOIN haushalt.plan_table pt ON pt.load_id = cl.id
        WHERE a.ars = %s AND cl.plan_year = %s AND cl.parser = ANY(%s)
        ORDER BY pt.statement, cl.supplement, cl.loaded_at DESC, cl.id DESC
        """,
        (ars, plan_year, list(ACCOUNT_FIGURE_READERS)),
    ).fetchall()
    documents: list[AccountDocument] = []
    left_out: list[str] = []
    for load in loads:
        if load[10] != "exact":
            left_out.append(f"{load[5]}: its own totals do not add up ({load[10]})")
            continue
        cells = cur.execute(
            """
            SELECT l.product, l.account, l.label, l.source_line,
                   a.kind, a.fiscal_year, a.amount_cents
            FROM haushalt.line l
            JOIN haushalt.amount a ON a.line_id = l.id
            WHERE l.table_id = %s AND l.item_kind = 'account' AND l.product IS NOT NULL
              AND a.fiscal_year IS NOT NULL AND a.amount_cents IS NOT NULL
            ORDER BY l.position, a.column_no
            """,
            (load[0],),
        ).fetchall()
        cents: dict[AccountKey, dict[FigureKey, int]] = defaultdict(dict)
        described: dict[AccountKey, tuple[str, int]] = {}
        for product, account, label, source_line, kind, fiscal_year, amount in cells:
            key = (str(product), str(account))
            described.setdefault(key, (str(label), int(source_line)))
            cents[key][(str(kind), int(fiscal_year))] = int(amount)
        documents.append(
            AccountDocument(
                document_id=int(load[3]),
                plan_year=plan_year,
                statement=str(load[1]),
                supplement=None if load[2] is None else int(load[2]),
                sha256=str(load[4]).strip(),
                title=str(load[5]),
                official_url=str(load[6]),
                fetched_at=load[7],
                source_date=load[8],
                source_lines=None if load[9] is None else int(load[9]),
                check_status=str(load[10]),
                figures={
                    key: AccountFigure(*described[key], cents=columns)
                    for key, columns in cents.items()
                },
            )
        )
    return documents, left_out


def _fetch_released_rows(
    cur: psycopg.Cursor[Any], *, release_id: int, plan_year: int, plan_sha256s: Collection[str]
) -> list[ReleasedRow]:
    """Return the product rows of a released plan that carry no printed breakdown.

    Three plain reads, joined here: inside the release's transaction the
    database has no statistics on the rows just written, and one query joining
    them to themselves then runs for minutes.
    """
    plan = (release_id, plan_year)
    units = cur.execute(
        """
        SELECT slug, code, parent_slug FROM published.haushalt_unit
        WHERE release_id = %s AND plan_year = %s
        """,
        plan,
    ).fetchall()
    # The most detailed level only: an upper unit repeats its products.
    parents = {parent for _slug, _code, parent in units}
    products = {
        slug: "".join(char for char in str(code) if char.isdigit())
        for slug, code, _parent in units
        if code is not None and slug not in parents
    }
    tables = cur.execute(
        """
        SELECT unit_slug, statement, min(part), bool_or(item_kind = 'account')
        FROM published.haushalt_amount
        WHERE release_id = %s AND plan_year = %s
        GROUP BY unit_slug, statement
        """,
        plan,
    ).fetchall()
    # A statement the plan itself breaks down by account keeps that breakdown.
    first_part = {
        (slug, statement): part for slug, statement, part, itemised in tables if not itemised
    }
    fetched = cur.execute(
        """
        SELECT unit_slug, statement, part, position, row_no, account_groups, check_status,
               kind, fiscal_year, column_no, amount_eur
        FROM published.haushalt_amount
        WHERE release_id = %s AND plan_year = %s AND document_sha256 = ANY(%s)
          AND item_no IS NULL AND row_no IS NOT NULL AND cardinality(account_groups) > 0
          AND fiscal_year IS NOT NULL AND kind IN ('result', 'plan')
        ORDER BY statement, unit_slug, position, column_no
        """,
        (*plan, list(plan_sha256s)),
    ).fetchall()
    grouped: dict[tuple[Any, ...], dict[FigureKey, tuple[int, int]]] = defaultdict(dict)
    for slug, statement, part, position, row_no, groups, status, *cell in fetched:
        if slug not in products or first_part.get((slug, statement)) != part:
            continue
        kind, fiscal_year, column_no, amount = cell
        row_key = (slug, products[slug], statement, part, position, row_no, tuple(groups), status)
        grouped[row_key][(str(kind), int(fiscal_year))] = (int(column_no), int(amount))
    return [ReleasedRow(*row_key, cells=cells) for row_key, cells in grouped.items()]


def _make_room(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    plan_year: int,
    table: tuple[str, str, int],
    lines_after: Mapping[int, int],
) -> None:
    """Move a table's later lines down so that new ones fit below their rows."""
    unit_slug, statement, part = table
    where = "release_id = %s AND plan_year = %s AND unit_slug = %s AND statement = %s AND part = %s"
    scope = (release_id, plan_year, unit_slug, statement, part)
    steps = sorted(lines_after.items())
    # Negative first: the primary key is checked row by row, not at the end.
    for relation in ("published.haushalt_amount", "published.haushalt_dropped_item"):
        cur.execute(
            f"""
            UPDATE {relation}
            SET position = -(position + (
                SELECT COALESCE(sum(step.lines), 0)
                FROM unnest(%s::integer[], %s::integer[]) AS step(position, lines)
                WHERE step.position < {relation}.position
            ))
            WHERE {where}
            """,
            ([position for position, _count in steps], [count for _pos, count in steps], *scope),
        )
        cur.execute(
            f"UPDATE {relation} SET position = -position WHERE {where} AND position < 0",
            scope,
        )


def _insert_lines(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    ars: str,
    plan_year: int,
    lines: Sequence[AttachedLine],
) -> None:
    by_table: dict[tuple[str, str, int], list[AttachedLine]] = defaultdict(list)
    for line in lines:
        by_table[(line.row.unit_slug, line.row.statement, line.row.part)].append(line)
    values: list[tuple[Any, ...]] = []
    for table, members in by_table.items():
        members.sort(key=lambda line: (line.row.position, line.account))
        _make_room(
            cur,
            release_id=release_id,
            plan_year=plan_year,
            table=table,
            lines_after=Counter(line.row.position for line in members),
        )
        for offset, line in enumerate(members, start=1):
            row = line.row
            # Every line placed so far sits above this one, whatever its row.
            values.extend(
                (
                    release_id,
                    ars,
                    plan_year,
                    row.statement,
                    row.unit_slug,
                    row.part,
                    row.position + offset,
                    row.row_no,
                    line.account,
                    True,
                    False,
                    [],
                    line.label,
                    cell.column_no,
                    cell.kind,
                    cell.fiscal_year,
                    cell.amount_eur,
                    row.check_status,
                    cell.document_sha256,
                    cell.supplement,
                    cell.replaced_amount_eur,
                    cell.replaced_document_sha256,
                    "account",
                    line.account,
                    line.product,
                    cell.source_line,
                    cell.replaced_source_line,
                )
                for cell in line.cells
            )
    cur.executemany(
        """
        INSERT INTO published.haushalt_amount (
            release_id, ars, plan_year, statement, unit_slug, part,
            position, row_no, item_no, breakdown, is_total, account_groups, label,
            column_no, kind, fiscal_year, amount_eur,
            check_status, document_sha256, supplement,
            replaced_amount_eur, replaced_document_sha256,
            item_kind, account, product, source_line, replaced_source_line
        )
        VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
        )
        """,
        values,
    )


def attach_account_figures(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    ars: str,
    plan_year: int,
    plan_sha256s: Collection[str],
    applied_supplements: Collection[int],
) -> tuple[AccountFiguresSummary | None, tuple[int, ...]]:
    """Attach a plan year's loaded account figures to its released rows.

    A statement most of whose figures disagree is another plan's, filed under
    this year or never adopted; it is left out whole, chance hits included.

    Args:
        cur: Cursor inside the release transaction.
        release_id: The release being written; its plan rows are already in place.
        ars: The municipality's regional key.
        plan_year: The released plan year.
        plan_sha256s: Documents of the plan and its applied supplements.
        applied_supplements: Numbers of the supplements the release put in force.

    Returns:
        The summary, or ``None`` when no account figures are loaded, and the
        ``core.document`` ids of the answers used.
    """
    loaded, left_out = fetch_account_documents(cur, ars=ars, plan_year=plan_year)
    documents = [
        document
        for document in loaded
        if document.supplement is None or document.supplement in applied_supplements
    ]
    plans = {doc.statement: doc for doc in documents if doc.supplement is None}
    if not plans:
        if not left_out:
            return None, ()
        return AccountFiguresSummary(plan_year=plan_year, left_out=tuple(left_out)), ()
    rows = _fetch_released_rows(
        cur, release_id=release_id, plan_year=plan_year, plan_sha256s=plan_sha256s
    )
    lines: list[AttachedLine] = []
    differences: list[AccountDifference] = []
    matched = without_supplement = 0
    for statement, plan in sorted(plans.items()):
        found, equal, unprinted, unequal = match_account_figures(
            [row for row in rows if row.statement == statement],
            plan,
            [doc for doc in documents if doc.statement == statement and doc.supplement is not None],
        )
        if equal < len(unequal):
            left_out.append(
                f"{plan.title}: not the released plan, "
                f"{equal} of {equal + len(unequal)} figures agree"
            )
            continue
        lines.extend(found)
        differences.extend(unequal)
        matched += equal
        without_supplement += unprinted

    cited = {
        sha256
        for line in lines
        for cell in line.cells
        for sha256 in (cell.document_sha256, cell.replaced_document_sha256)
        if sha256 is not None
    }
    used = [document for document in documents if document.sha256 in cited]
    for document in used:
        cur.execute(
            """
            INSERT INTO published.haushalt_document (
                release_id, plan_year, kind, title, official_url, sha256, pages,
                fetched_at, tables, held_back, source_date, source_lines
            )
            VALUES (%s, %s, %s, %s, %s, %s, 0, %s, 1, 0, %s, %s)
            """,
            (
                release_id,
                plan_year,
                PUBLISHED_KIND,
                document.title,
                document.official_url,
                document.sha256,
                document.fetched_at,
                document.source_date,
                document.source_lines,
            ),
        )
    if lines:
        _insert_lines(cur, release_id=release_id, ars=ars, plan_year=plan_year, lines=lines)
    summary = AccountFiguresSummary(
        plan_year=plan_year,
        documents=tuple(document.sha256 for document in used),
        lines=len(lines),
        cells_matched=matched,
        cells_without_supplement=without_supplement,
        differences=tuple(differences),
        left_out=tuple(left_out),
    )
    return summary, tuple(document.document_id for document in used)
