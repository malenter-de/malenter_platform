"""Build the frozen read-API answers for ``haushalt`` from the ``published`` schema.

Each frozen operation declared in ``spec/api/haushalt.openapi.yaml`` has a
corresponding function here (:func:`list_budgets`, :func:`get_budget`,
:func:`list_documents`, :func:`get_plan`, :func:`get_lens`, :func:`get_unit`).
Every function accepts either a live ``psycopg`` connection (reading only
``published.*`` with ``malenter_api`` privileges) or an in-memory
:class:`PublishedRelease`, and returns plain JSON-serialisable Python data
matching the OpenAPI contract.
"""

from __future__ import annotations

import re
import tomllib
import weakref
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Any

import psycopg

from haushalt.kinds import attach_kinds, resolve_statement_leaves
from haushalt.years import fiscal_years

DATASET_ID = "haushalt"
LENSES: tuple[str, ...] = ("task", "department")

RESULT_INCOME_ROW = 10
RESULT_EXPENSES_ROW = 18
RESULT_TOTAL_ROW = 26

FINANCIAL_OPERATING_IN_ROW = 9
FINANCIAL_OPERATING_OUT_ROW = 16
FINANCIAL_OPERATING_ROW = 17
FINANCIAL_INVESTING_IN_ROW = 26
FINANCIAL_INVESTING_OUT_ROW = 34
FINANCIAL_INVESTING_ROW = 35
FINANCIAL_BALANCE_ROW = 36
FINANCIAL_BORROWING_ROW = 37
FINANCIAL_REPAYMENT_ROW = 40
_FINANCIAL_SUMMARY_ROWS = frozenset(
    {
        FINANCIAL_OPERATING_IN_ROW,
        FINANCIAL_OPERATING_OUT_ROW,
        FINANCIAL_OPERATING_ROW,
        FINANCIAL_INVESTING_IN_ROW,
        FINANCIAL_INVESTING_OUT_ROW,
        FINANCIAL_INVESTING_ROW,
        FINANCIAL_BALANCE_ROW,
        FINANCIAL_BORROWING_ROW,
        FINANCIAL_REPAYMENT_ROW,
    }
)

ROOT_NODE_ID = "root"
UNASSIGNED_NODE_ID = "unassigned"
# German display label beside "Produktbereich <digit>" and "Produktgruppe <code>" in the task lens.
UNASSIGNED_LABEL = "Nicht zugeordnet"

_CODE_PART_PATTERN = re.compile(r"^[a-z0-9]+$")
_STATEMENT_ORDER = {"result": 0, "financial": 1}


class ProblemError(LookupError):
    """Error matching the contract's RFC 9457 ``Problem`` schema.

    Attributes:
        code: Stable problem identifier (for example ``"unknown_plan_year"``).
        title: Short human-readable summary.
        detail: Explanation of what was wrong and what exists instead.
        allowed: Tuple of allowed values in string form.
        status: HTTP status code (``404`` for unknown path parameters).
        type: Problem type URI reference (default ``"about:blank"``).
    """

    def __init__(
        self,
        *,
        code: str,
        title: str,
        detail: str,
        allowed: Sequence[str] = (),
        status: int = 404,
        problem_type: str = "about:blank",
    ) -> None:
        self.code = code
        self.title = title
        self.detail = detail
        self.allowed = tuple(allowed)
        self.status = status
        self.type = problem_type
        allowed_text = ", ".join(self.allowed) if self.allowed else "(none)"
        super().__init__(f"{code}: {detail} (allowed: {allowed_text})")

    def to_dict(self) -> dict[str, Any]:
        """Serialise this error as an RFC 9457 ``Problem`` object."""
        return {
            "type": self.type,
            "title": self.title,
            "status": self.status,
            "code": self.code,
            "detail": self.detail,
            "allowed": list(self.allowed),
        }


@dataclass(frozen=True)
class ReleaseRow:
    """One row of ``published.release``."""

    release_id: int
    dataset_id: str
    label: str
    released_at: datetime | str
    licence: str
    ars: str
    area_name: str
    note: str | None = None


@dataclass(frozen=True)
class DocumentRow:
    """One row of ``published.haushalt_document``."""

    plan_year: int
    kind: str
    title: str
    official_url: str
    sha256: str
    pages: int
    fetched_at: datetime | str
    tables: int
    held_back: int


@dataclass(frozen=True)
class UnitRow:
    """One row of ``published.haushalt_unit``."""

    plan_year: int
    slug: str
    level: str
    key: str | None
    code: str | None
    name: str
    parent_slug: str | None


@dataclass(frozen=True)
class AmountRow:
    """One row of ``published.haushalt_amount``."""

    ars: str
    plan_year: int
    statement: str
    unit_slug: str
    part: int
    position: int
    row_no: int
    item_no: str | None
    breakdown: bool | None
    is_total: bool
    account_groups: tuple[str, ...]
    label: str
    column_no: int
    kind: str
    fiscal_year: int | None
    amount_eur: int
    check_status: str
    document_sha256: str
    page: int


@dataclass(frozen=True)
class PublishedRelease:
    """In-memory snapshot of one release read from ``published.*``."""

    release: ReleaseRow
    documents: tuple[DocumentRow, ...]
    units: tuple[UnitRow, ...]
    amounts: tuple[AmountRow, ...]


@dataclass(frozen=True)
class _ColumnSpec:
    column_no: int
    kind: str
    fiscal_year: int | None
    role: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "column": self.column_no,
            "kind": self.kind,
            "role": self.role,
            "fiscal_year": self.fiscal_year,
        }


@dataclass(frozen=True)
class _ResultFigures:
    fiscal_year: int
    role: str
    income: int | None
    expenses: int | None
    result: int | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "fiscal_year": self.fiscal_year,
            "role": self.role,
            "income": self.income,
            "expenses": self.expenses,
            "result": self.result,
        }


def _figures_to_dicts(figures: Sequence[_ResultFigures]) -> list[dict[str, Any]]:
    return [entry.to_dict() for entry in figures]


@dataclass(frozen=True)
class _FinancialFigures:
    fiscal_year: int | None
    role: str
    operating_in: int | None
    operating_out: int | None
    operating: int | None
    investing_in: int | None
    investing_out: int | None
    investing: int | None
    balance: int | None
    borrowing: int | None
    repayment: int | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "fiscal_year": self.fiscal_year,
            "role": self.role,
            "operating_in": self.operating_in,
            "operating_out": self.operating_out,
            "operating": self.operating,
            "investing_in": self.investing_in,
            "investing_out": self.investing_out,
            "investing": self.investing,
            "balance": self.balance,
            "borrowing": self.borrowing,
            "repayment": self.repayment,
        }


def _financial_to_dicts(figures: Sequence[_FinancialFigures]) -> list[dict[str, Any]]:
    return [entry.to_dict() for entry in figures]


@dataclass(frozen=True)
class _PlanContext:
    plan_year: int
    document: DocumentRow
    documents_by_sha: Mapping[str, DocumentRow]
    units_by_slug: Mapping[str, UnitRow]
    children_by_parent: Mapping[str | None, tuple[UnitRow, ...]]
    amounts_by_unit: Mapping[str, tuple[AmountRow, ...]]
    plan_columns: tuple[_ColumnSpec, ...]
    figure_column_keys: tuple[tuple[int, str], ...]
    unit_figures: Mapping[str, tuple[_ResultFigures, ...]]
    is_leaf: Mapping[str, bool]
    totals: tuple[_ResultFigures, ...]
    financial_column_keys: tuple[tuple[int | None, str], ...]
    own_financial: Mapping[str, tuple[_FinancialFigures, ...]]
    financial_leaves: frozenset[str]
    group_names: Mapping[str, str]


@dataclass
class _ReleaseIndex:
    documents_by_sha: dict[str, DocumentRow]
    units_by_year: dict[int, tuple[UnitRow, ...]]
    amounts_by_year_unit: dict[int, dict[str, tuple[AmountRow, ...]]]
    group_names: dict[str, str]
    plan_contexts: dict[int, _PlanContext]


_RELEASE_INDEX_CACHE: dict[int, tuple[weakref.ref[PublishedRelease], _ReleaseIndex]] = {}


def _get_release_index(data: PublishedRelease) -> _ReleaseIndex:
    obj_id = id(data)
    cached = _RELEASE_INDEX_CACHE.get(obj_id)
    if cached is not None and cached[0]() is data:
        return cached[1]

    documents_by_sha = {doc.sha256: doc for doc in data.documents}

    units_tmp: dict[int, list[UnitRow]] = defaultdict(list)
    for unit in data.units:
        units_tmp[unit.plan_year].append(unit)
    units_by_year = {year: tuple(rows) for year, rows in units_tmp.items()}

    amounts_tmp: dict[int, dict[str, list[AmountRow]]] = defaultdict(lambda: defaultdict(list))
    ars = data.release.ars
    for amount in data.amounts:
        if amount.ars == ars:
            amounts_tmp[amount.plan_year][amount.unit_slug].append(amount)
    amounts_by_year_unit = {
        year: {slug: tuple(rows) for slug, rows in by_unit.items()}
        for year, by_unit in amounts_tmp.items()
    }

    index = _ReleaseIndex(
        documents_by_sha=documents_by_sha,
        units_by_year=units_by_year,
        amounts_by_year_unit=amounts_by_year_unit,
        group_names=_release_group_names(data),
        plan_contexts={},
    )
    _RELEASE_INDEX_CACHE[obj_id] = (weakref.ref(data), index)
    weakref.finalize(data, _RELEASE_INDEX_CACHE.pop, obj_id, None)
    return index


def load_product_areas(path: Path | None = None) -> dict[str, str]:
    """Load the product-area digit-to-name table from ``product_areas.toml``.

    Args:
        path: Optional explicit TOML file path; defaults to the packaged
            ``haushalt/frameworks/product_areas.toml``.

    Returns:
        Mapping from product-area digit string (for example ``"1"``) to its
        German display name.
    """
    if path is None:
        raw_text = (
            resources.files("haushalt")
            .joinpath("frameworks", "product_areas.toml")
            .read_text(encoding="utf-8")
        )
    else:
        raw_text = path.read_text(encoding="utf-8")
    parsed = tomllib.loads(raw_text)
    if not isinstance(parsed, dict):
        msg = "product_areas.toml must contain a TOML table"
        raise ValueError(msg)

    raw_table: Any
    if "areas" in parsed and isinstance(parsed["areas"], dict):
        raw_table = parsed["areas"]
    else:
        raw_table = parsed

    result: dict[str, str] = {}
    for key, value in raw_table.items():
        if not isinstance(key, str) or not isinstance(value, str):
            msg = f"Invalid product_areas.toml entry {key!r}: expected string -> string"
            raise ValueError(msg)
        cleaned = value.strip()
        if cleaned:
            result[key.strip()] = cleaned
    return result


def _load_release_scoped(
    connection: psycopg.Connection[Any],
    release: str = "latest",
    *,
    dataset_id: str = DATASET_ID,
    include_units: bool = True,
    include_amounts: bool = True,
    plan_year: int | None = None,
) -> PublishedRelease:
    with connection.cursor() as cur:
        if release == "latest":
            rel_row = cur.execute(
                """
                SELECT release_id, dataset_id, label, released_at, licence, ars, area_name, note
                FROM published.release
                WHERE dataset_id = %s
                ORDER BY released_at DESC, release_id DESC
                LIMIT 1
                """,
                (dataset_id,),
            ).fetchone()
        else:
            rel_row = cur.execute(
                """
                SELECT release_id, dataset_id, label, released_at, licence, ars, area_name, note
                FROM published.release
                WHERE dataset_id = %s AND label = %s
                """,
                (dataset_id, release),
            ).fetchone()

        if rel_row is None:
            available_rows = cur.execute(
                """
                SELECT label
                FROM published.release
                WHERE dataset_id = %s
                ORDER BY released_at DESC, release_id DESC
                """,
                (dataset_id,),
            ).fetchall()
            allowed = tuple(str(row[0]) for row in available_rows)
            detail = (
                f"No release is available for dataset {dataset_id!r}."
                if release == "latest"
                else f"No release {release!r} exists for dataset {dataset_id!r}."
            )
            raise ProblemError(
                code="unknown_release",
                title="Unknown release",
                detail=detail,
                allowed=allowed,
            )

        release_obj = ReleaseRow(
            release_id=int(rel_row[0]),
            dataset_id=str(rel_row[1]),
            label=str(rel_row[2]),
            released_at=rel_row[3],
            licence=str(rel_row[4]),
            ars=str(rel_row[5]).strip(),
            area_name=str(rel_row[6]),
            note=None if rel_row[7] is None else str(rel_row[7]),
        )

        doc_rows = cur.execute(
            """
            SELECT plan_year, kind, title, official_url, sha256, pages, fetched_at, tables,
                   held_back
            FROM published.haushalt_document
            WHERE release_id = %s
            ORDER BY plan_year DESC, fetched_at DESC, sha256 ASC
            """,
            (release_obj.release_id,),
        ).fetchall()
        documents = tuple(
            DocumentRow(
                plan_year=int(r[0]),
                kind=str(r[1]),
                title=str(r[2]),
                official_url=str(r[3]),
                sha256=str(r[4]).strip(),
                pages=int(r[5]),
                fetched_at=r[6],
                tables=int(r[7]),
                held_back=int(r[8]),
            )
            for r in doc_rows
        )

        units: tuple[UnitRow, ...] = ()
        if include_units:
            unit_rows = cur.execute(
                """
                SELECT plan_year, slug, level, key, code, name, parent_slug
                FROM published.haushalt_unit
                WHERE release_id = %s
                ORDER BY plan_year DESC, slug ASC
                """,
                (release_obj.release_id,),
            ).fetchall()
            units = tuple(
                UnitRow(
                    plan_year=int(r[0]),
                    slug=str(r[1]),
                    level=str(r[2]),
                    key=None if r[3] is None else str(r[3]),
                    code=None if r[4] is None else str(r[4]),
                    name=str(r[5]),
                    parent_slug=None if r[6] is None else str(r[6]),
                )
                for r in unit_rows
            )

        amounts: tuple[AmountRow, ...] = ()
        if include_amounts:
            if plan_year is None:
                amount_rows = cur.execute(
                    """
                    SELECT ars, plan_year, statement, unit_slug, part, position, row_no, item_no,
                           breakdown, is_total, account_groups, label, column_no, kind,
                           fiscal_year, amount_eur, check_status, document_sha256, page
                    FROM published.haushalt_amount
                    WHERE release_id = %s
                    ORDER BY plan_year DESC, unit_slug ASC, statement ASC, part ASC, position ASC,
                             column_no ASC
                    """,
                    (release_obj.release_id,),
                ).fetchall()
            else:
                amount_rows = cur.execute(
                    """
                    SELECT ars, plan_year, statement, unit_slug, part, position, row_no, item_no,
                           breakdown, is_total, account_groups, label, column_no, kind,
                           fiscal_year, amount_eur, check_status, document_sha256, page
                    FROM published.haushalt_amount
                    WHERE release_id = %s AND plan_year = %s
                    ORDER BY plan_year DESC, unit_slug ASC, statement ASC, part ASC, position ASC,
                             column_no ASC
                    """,
                    (release_obj.release_id, plan_year),
                ).fetchall()
            amounts = tuple(
                AmountRow(
                    ars=str(r[0]).strip(),
                    plan_year=int(r[1]),
                    statement=str(r[2]),
                    unit_slug=str(r[3]),
                    part=int(r[4]),
                    position=int(r[5]),
                    row_no=int(r[6]),
                    item_no=None if r[7] is None else str(r[7]),
                    breakdown=None if r[8] is None else bool(r[8]),
                    is_total=bool(r[9]),
                    account_groups=tuple(str(g) for g in r[10]),
                    label=str(r[11]),
                    column_no=int(r[12]),
                    kind=str(r[13]),
                    fiscal_year=None if r[14] is None else int(r[14]),
                    amount_eur=int(r[15]),
                    check_status=str(r[16]),
                    document_sha256=str(r[17]).strip(),
                    page=int(r[18]),
                )
                for r in amount_rows
            )

    return PublishedRelease(
        release=release_obj,
        documents=documents,
        units=units,
        amounts=amounts,
    )


def load_release(
    connection: psycopg.Connection[Any],
    release: str = "latest",
    *,
    dataset_id: str = DATASET_ID,
) -> PublishedRelease:
    """Read one released budget snapshot from ``published.*``.

    Uses only ``SELECT`` statements against ``published.release``,
    ``published.haushalt_document``, ``published.haushalt_unit`` and
    ``published.haushalt_amount``, so it works under ``malenter_api``.

    Args:
        connection: Open ``psycopg`` connection.
        release: Release label (for example ``"2026-12-17.1"``) or ``"latest"``.
        dataset_id: Dataset identifier in ``published.release`` (default ``"haushalt"``).

    Returns:
        A :class:`PublishedRelease` holding every row of that release.

    Raises:
        ProblemError: If no matching release exists in ``published.release``.
    """
    return _load_release_scoped(
        connection,
        release=release,
        dataset_id=dataset_id,
        include_units=True,
        include_amounts=True,
        plan_year=None,
    )


def column_role(kind: str, fiscal_year: int | None, plan_year: int) -> str:
    """Map a table column's ``(kind, fiscal_year)`` to the contract's ``Role``.

    Args:
        kind: One of ``"result"``, ``"plan"``, ``"commitment"``.
        fiscal_year: Year the column applies to, or ``None`` for commitments.
        plan_year: Budget year of the plan.

    Returns:
        One of ``"actual"``, ``"previous_plan"``, ``"plan"``, ``"planning"``,
        ``"commitment"``.
    """
    if kind == "commitment":
        return "commitment"
    if kind == "result":
        return "actual"
    if kind == "plan":
        if fiscal_year is None:
            msg = "Planned column is missing a fiscal_year"
            raise ValueError(msg)
        if fiscal_year < plan_year:
            return "previous_plan"
        if fiscal_year == plan_year:
            return "plan"
        return "planning"
    msg = f"Unsupported column kind {kind!r}"
    raise ValueError(msg)


def _resolve_release(
    source: PublishedRelease | psycopg.Connection[Any],
    release: str,
    *,
    include_units: bool = True,
    include_amounts: bool = True,
    plan_year: int | None = None,
) -> PublishedRelease:
    if isinstance(source, PublishedRelease):
        return source
    return _load_release_scoped(
        source,
        release=release,
        include_units=include_units,
        include_amounts=include_amounts,
        plan_year=plan_year,
    )


def _format_datetime(value: datetime | str) -> str:
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _release_dict(rel: ReleaseRow) -> dict[str, Any]:
    return {
        "label": rel.label,
        "released_at": _format_datetime(rel.released_at),
        "licence": rel.licence,
    }


def _area_dict(rel: ReleaseRow) -> dict[str, Any]:
    return {
        "ars": rel.ars,
        "name": rel.area_name,
    }


def _document_dict(doc: DocumentRow) -> dict[str, Any]:
    return {
        "plan_year": doc.plan_year,
        "kind": doc.kind,
        "title": doc.title,
        "official_url": doc.official_url,
        "sha256": doc.sha256,
        "pages": doc.pages,
        "fetched_at": _format_datetime(doc.fetched_at),
        "tables": doc.tables,
        "held_back": doc.held_back,
    }


def _unit_ref_dict(unit: UnitRow) -> dict[str, Any]:
    return {
        "slug": unit.slug,
        "level": unit.level,
        "key": unit.key,
        "code": unit.code,
        "name": unit.name,
    }


def _node_ref_dict(*, node_id: str, kind: str, label: str) -> dict[str, Any]:
    return {
        "id": node_id,
        "kind": kind,
        "label": label,
    }


def _require_area(data: PublishedRelease, ars: str) -> None:
    if ars != data.release.ars:
        raise ProblemError(
            code="unknown_area",
            title="Unknown area",
            detail=f"No budget is released for municipality {ars!r}.",
            allowed=(data.release.ars,),
        )


def _available_plan_years(data: PublishedRelease) -> tuple[int, ...]:
    years = {doc.plan_year for doc in data.documents}
    return tuple(sorted(years, reverse=True))


def _require_plan_year(data: PublishedRelease, plan_year: int) -> None:
    years = _available_plan_years(data)
    if plan_year not in years:
        raise ProblemError(
            code="unknown_plan_year",
            title="Unknown plan year",
            detail=f"No plan of {plan_year} is released for this municipality.",
            allowed=tuple(str(year) for year in years),
        )


def _parse_framework_code(code: str | None) -> tuple[str, str | None] | None:
    """Return ``(area_code, group_code)`` from a product framework code, or ``None``.

    A valid framework code has dot-separated alphanumeric parts:
    - Three or more parts (for example ``"1.1.1"`` or ``"1.1.1.20"``) return
      the product area (``"1"``) and the three-part product group (``"1.1.1"``).
    - One or two parts (for example ``"1"`` or ``"1.2"``) return the product
      area and ``None`` so the leaf attaches directly under its area rather than
      ``unassigned``.
    """
    if code is None:
        return None
    cleaned = code.strip()
    if not cleaned:
        return None
    parts = [part.strip() for part in cleaned.split(".")]
    head = parts[:3]
    if any(not _CODE_PART_PATTERN.fullmatch(part.lower()) for part in head):
        return None
    if len(parts) < 3:
        return head[0], None
    return head[0], ".".join(head)


def _area_node_id(area_code: str) -> str:
    return f"area-{area_code.lower()}"


def _group_node_id(group_code: str) -> str:
    return f"group-{'-'.join(part.lower() for part in group_code.split('.'))}"


def _extract_table_columns(rows: Sequence[AmountRow], plan_year: int) -> tuple[_ColumnSpec, ...]:
    by_col: dict[int, tuple[str, int | None]] = {}
    for row in rows:
        existing = by_col.get(row.column_no)
        pair = (row.kind, row.fiscal_year)
        if existing is None:
            by_col[row.column_no] = pair
        elif existing != pair:
            msg = (
                f"Inconsistent column {row.column_no} metadata in table "
                f"{row.unit_slug}/{row.statement}/{row.part}: {existing} vs {pair}"
            )
            raise ValueError(msg)
    return tuple(
        _ColumnSpec(
            column_no=col_no,
            kind=kind,
            fiscal_year=fiscal_year,
            role=column_role(kind, fiscal_year, plan_year),
        )
        for col_no, (kind, fiscal_year) in sorted(by_col.items())
    )


def _extract_unit_own_figures(
    first_result_rows: Sequence[AmountRow],
    plan_year: int,
) -> tuple[_ResultFigures, ...]:
    columns = _extract_table_columns(first_result_rows, plan_year)
    summary_amounts: dict[tuple[int, int], int] = {}
    for row in first_result_rows:
        if row.item_no is not None:
            continue
        if row.row_no in (RESULT_INCOME_ROW, RESULT_EXPENSES_ROW, RESULT_TOTAL_ROW):
            summary_amounts[(row.row_no, row.column_no)] = row.amount_eur

    figures: list[_ResultFigures] = []
    for col in columns:
        if col.fiscal_year is None:
            continue
        figures.append(
            _ResultFigures(
                fiscal_year=col.fiscal_year,
                role=col.role,
                income=summary_amounts.get((RESULT_INCOME_ROW, col.column_no)),
                expenses=summary_amounts.get((RESULT_EXPENSES_ROW, col.column_no)),
                result=summary_amounts.get((RESULT_TOTAL_ROW, col.column_no)),
            )
        )
    return tuple(figures)


def _sum_figures(
    figure_lists: Sequence[Sequence[_ResultFigures]],
    column_keys: Sequence[tuple[int, str]],
) -> tuple[_ResultFigures, ...]:
    if not figure_lists or not column_keys:
        return ()

    indexed: list[dict[tuple[int, str], _ResultFigures]] = [
        {(entry.fiscal_year, entry.role): entry for entry in entries}
        for entries in figure_lists
        if entries
    ]
    if not indexed:
        return ()

    summed: list[_ResultFigures] = []
    for fiscal_year, role in column_keys:
        key = (fiscal_year, role)
        matching = [table[key] for table in indexed if key in table]
        if not matching:
            continue

        incomes = [entry.income for entry in matching if entry.income is not None]
        expenses = [entry.expenses for entry in matching if entry.expenses is not None]
        results = [entry.result for entry in matching if entry.result is not None]

        summed.append(
            _ResultFigures(
                fiscal_year=fiscal_year,
                role=role,
                income=sum(incomes) if incomes else None,
                expenses=sum(expenses) if expenses else None,
                result=sum(results) if results else None,
            )
        )
    return tuple(summed)


def _extract_unit_own_financial(
    first_financial_rows: Sequence[AmountRow],
    plan_year: int,
) -> tuple[_FinancialFigures, ...]:
    columns = _extract_table_columns(first_financial_rows, plan_year)
    summary_amounts: dict[tuple[int, int], int] = {}
    for row in first_financial_rows:
        if row.item_no is not None:
            continue
        if row.row_no in _FINANCIAL_SUMMARY_ROWS:
            summary_amounts[(row.row_no, row.column_no)] = row.amount_eur

    figures: list[_FinancialFigures] = []
    for col in columns:
        figures.append(
            _FinancialFigures(
                fiscal_year=col.fiscal_year,
                role=col.role,
                operating_in=summary_amounts.get((FINANCIAL_OPERATING_IN_ROW, col.column_no)),
                operating_out=summary_amounts.get((FINANCIAL_OPERATING_OUT_ROW, col.column_no)),
                operating=summary_amounts.get((FINANCIAL_OPERATING_ROW, col.column_no)),
                investing_in=summary_amounts.get((FINANCIAL_INVESTING_IN_ROW, col.column_no)),
                investing_out=summary_amounts.get((FINANCIAL_INVESTING_OUT_ROW, col.column_no)),
                investing=summary_amounts.get((FINANCIAL_INVESTING_ROW, col.column_no)),
                balance=summary_amounts.get((FINANCIAL_BALANCE_ROW, col.column_no)),
                borrowing=summary_amounts.get((FINANCIAL_BORROWING_ROW, col.column_no)),
                repayment=summary_amounts.get((FINANCIAL_REPAYMENT_ROW, col.column_no)),
            )
        )
    return tuple(figures)


def _sum_optional(values: Sequence[int | None]) -> int | None:
    present = [value for value in values if value is not None]
    return sum(present) if present else None


def _sum_financial(
    figure_lists: Sequence[Sequence[_FinancialFigures]],
    column_keys: Sequence[tuple[int | None, str]],
) -> tuple[_FinancialFigures, ...]:
    if not figure_lists or not column_keys:
        return ()

    indexed: list[dict[tuple[int | None, str], _FinancialFigures]] = [
        {(entry.fiscal_year, entry.role): entry for entry in entries}
        for entries in figure_lists
        if entries
    ]
    if not indexed:
        return ()

    summed: list[_FinancialFigures] = []
    for fiscal_year, role in column_keys:
        key = (fiscal_year, role)
        matching = [table[key] for table in indexed if key in table]
        if not matching:
            continue

        summed.append(
            _FinancialFigures(
                fiscal_year=fiscal_year,
                role=role,
                operating_in=_sum_optional([entry.operating_in for entry in matching]),
                operating_out=_sum_optional([entry.operating_out for entry in matching]),
                operating=_sum_optional([entry.operating for entry in matching]),
                investing_in=_sum_optional([entry.investing_in for entry in matching]),
                investing_out=_sum_optional([entry.investing_out for entry in matching]),
                investing=_sum_optional([entry.investing for entry in matching]),
                balance=_sum_optional([entry.balance for entry in matching]),
                borrowing=_sum_optional([entry.borrowing for entry in matching]),
                repayment=_sum_optional([entry.repayment for entry in matching]),
            )
        )
    return tuple(summed)


def _extra_financial_leaves_by_node(
    nodes: Sequence[Mapping[str, Any]],
    ctx: _PlanContext,
) -> dict[str, list[str]]:
    """Map off-tree plan financial leaves to their deepest non-unit host node in ``nodes``.

    In the ``department`` lens every unit is already a node so this returns ``{}``.
    In the ``task`` lens, a plan financial leaf that is not a result leaf (such as a
    financial-only unit or a container printing the sole financial plan of its
    subtree) is attributed to its framework group/area, or — when codeless — to the
    lowest common non-unit ancestor of its task-lens descendants (falling back to
    ``unassigned`` or ``root``), so both lenses always agree at the root without
    altering the task tree's node set.
    """
    present_slugs = {
        str(node["unit"]["slug"])
        for node in nodes
        if node["kind"] == "unit" and node["unit"] is not None
    }
    off_tree = [slug for slug in sorted(ctx.financial_leaves) if slug not in present_slugs]
    if not off_tree:
        return {}

    nodes_by_id: dict[str, Mapping[str, Any]] = {str(node["id"]): node for node in nodes}
    unit_node_id_by_slug: dict[str, str] = {
        str(node["unit"]["slug"]): str(node["id"])
        for node in nodes
        if node["kind"] == "unit" and node["unit"] is not None
    }

    def _ancestors_from_root(node_id: str) -> list[str]:
        chain: list[str] = []
        current: str | None = node_id
        while current is not None:
            chain.append(current)
            parent = nodes_by_id[current]["parent"]
            current = None if parent is None else str(parent)
        chain.reverse()
        return chain

    def _lca_above_units(node_ids: Sequence[str]) -> str:
        chains = [_ancestors_from_root(nid) for nid in node_ids]
        lca = ROOT_NODE_ID
        for level_ids in zip(*chains, strict=False):
            if len(set(level_ids)) == 1:
                lca = level_ids[0]
            else:
                break
        while nodes_by_id[lca]["kind"] == "unit":
            parent = nodes_by_id[lca]["parent"]
            if parent is None:
                return ROOT_NODE_ID
            lca = str(parent)
        return lca

    def _descendant_task_nodes(unit_slug: str) -> list[str]:
        found: list[str] = []
        stack = [child.slug for child in ctx.children_by_parent.get(unit_slug, ())]
        while stack:
            cur = stack.pop()
            node_id = unit_node_id_by_slug.get(cur)
            if node_id is not None:
                found.append(node_id)
            stack.extend(child.slug for child in ctx.children_by_parent.get(cur, ()))
        return found

    extra_by_node: dict[str, list[str]] = defaultdict(list)
    for slug in off_tree:
        unit = ctx.units_by_slug[slug]
        parsed = _parse_framework_code(unit.code)
        if parsed is not None:
            area_code, group_code = parsed
            if group_code is not None and _group_node_id(group_code) in nodes_by_id:
                host = _group_node_id(group_code)
            elif _area_node_id(area_code) in nodes_by_id:
                host = _area_node_id(area_code)
            else:
                host = ROOT_NODE_ID
        else:
            desc_nodes = _descendant_task_nodes(slug)
            if desc_nodes:
                host = _lca_above_units(desc_nodes)
            elif UNASSIGNED_NODE_ID in nodes_by_id:
                host = UNASSIGNED_NODE_ID
            else:
                host = ROOT_NODE_ID
        extra_by_node[host].append(slug)

    return dict(extra_by_node)


def _attach_financial(
    nodes: Sequence[Mapping[str, Any]],
    ctx: _PlanContext,
    *,
    leaf_units: Collection[str] | None = None,
    extra_leaves: Mapping[str, Sequence[str]] | None = None,
) -> list[dict[str, Any]]:
    tree = resolve_statement_leaves(
        nodes,
        ctx.own_financial,
        leaf_units=leaf_units,
        extra_leaves=extra_leaves,
    )

    attached: list[dict[str, Any]] = []
    for node in nodes:
        node_id = str(node["id"])
        if tree.has_own[node_id]:
            slug = str(node["unit"]["slug"])
            figs = ctx.own_financial[slug]
        elif tree.descendant_leaves[node_id]:
            figs = _sum_financial(
                [ctx.own_financial[leaf_slug] for leaf_slug in tree.descendant_leaves[node_id]],
                ctx.financial_column_keys,
            )
        else:
            figs = ()
        attached.append({**node, "financial": _financial_to_dicts(figs)})
    return attached


def _plan_year_expenses(
    figures: Sequence[_ResultFigures | Mapping[str, Any]],
    plan_year: int,
) -> int | None:
    for entry in figures:
        if isinstance(entry, _ResultFigures):
            if entry.role == "plan" and entry.fiscal_year == plan_year:
                return entry.expenses
        elif entry["role"] == "plan" and entry["fiscal_year"] == plan_year:
            value = entry["expenses"]
            return None if value is None else int(value)
    return None


def _sibling_sort_key(
    *,
    figures: Sequence[_ResultFigures | Mapping[str, Any]],
    label: str,
    node_id: str,
    plan_year: int,
) -> tuple[int, int, str, str, str]:
    expenses = _plan_year_expenses(figures, plan_year)
    if expenses is None:
        return (1, 0, label.casefold(), label, node_id)
    return (0, -expenses, label.casefold(), label, node_id)


def _select_plan_document(documents: Sequence[DocumentRow], plan_year: int) -> DocumentRow:
    candidates = [doc for doc in documents if doc.plan_year == plan_year]
    if not candidates:
        msg = f"No document found for plan year {plan_year}"
        raise ValueError(msg)
    candidates.sort(
        key=lambda doc: (
            0 if doc.kind == "budget_plan" else 1,
            -_sort_timestamp(doc.fetched_at),
            doc.sha256,
        )
    )
    return candidates[0]


def _sort_timestamp(value: datetime | str) -> float:
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.timestamp()


def _get_plan_context(data: PublishedRelease, plan_year: int) -> _PlanContext:
    index = _get_release_index(data)
    cached = index.plan_contexts.get(plan_year)
    if cached is not None:
        return cached
    ctx = _build_plan_context(data, plan_year)
    index.plan_contexts[plan_year] = ctx
    return ctx


def _build_plan_context(data: PublishedRelease, plan_year: int) -> _PlanContext:
    index = _get_release_index(data)
    plan_doc = _select_plan_document(data.documents, plan_year)
    documents_by_sha = index.documents_by_sha

    plan_units = index.units_by_year.get(plan_year, ())
    units_by_slug = {unit.slug: unit for unit in plan_units}

    children_map: dict[str | None, list[UnitRow]] = defaultdict(list)
    for unit in plan_units:
        if unit.parent_slug is not None and unit.parent_slug not in units_by_slug:
            msg = (
                f"Unit {unit.slug!r} in plan {plan_year} references unknown parent "
                f"{unit.parent_slug!r}"
            )
            raise ValueError(msg)
        children_map[unit.parent_slug].append(unit)
    children_by_parent = {parent: tuple(children) for parent, children in children_map.items()}

    amounts_by_unit = index.amounts_by_year_unit.get(plan_year, {})

    # Extract each unit's first result and financial tables (smallest part) and collect columns.
    first_result_by_unit: dict[str, tuple[AmountRow, ...]] = {}
    own_figures: dict[str, tuple[_ResultFigures, ...]] = {}
    plan_cols_by_no: dict[int, _ColumnSpec] = {}
    own_financial: dict[str, tuple[_FinancialFigures, ...]] = {}
    fin_col_max_no: dict[tuple[int | None, str], int] = {}

    for slug in units_by_slug:
        unit_amounts = amounts_by_unit.get(slug, ())
        result_parts: dict[int, list[AmountRow]] = defaultdict(list)
        financial_parts: dict[int, list[AmountRow]] = defaultdict(list)
        for row in unit_amounts:
            if row.statement == "result":
                result_parts[row.part].append(row)
            elif row.statement == "financial":
                financial_parts[row.part].append(row)

        if result_parts:
            first_part = min(result_parts)
            first_rows = tuple(result_parts[first_part])
            first_result_by_unit[slug] = first_rows
            own_figures[slug] = _extract_unit_own_figures(first_rows, plan_year)

            for col in _extract_table_columns(first_rows, plan_year):
                if col.column_no not in plan_cols_by_no:
                    plan_cols_by_no[col.column_no] = col

        if financial_parts:
            first_fin_part = min(financial_parts)
            first_fin_rows = tuple(financial_parts[first_fin_part])
            own_financial[slug] = _extract_unit_own_financial(first_fin_rows, plan_year)

            for col in _extract_table_columns(first_fin_rows, plan_year):
                fin_key = (col.fiscal_year, col.role)
                prev = fin_col_max_no.get(fin_key)
                if prev is None or col.column_no > prev:
                    fin_col_max_no[fin_key] = col.column_no

    plan_columns = tuple(plan_cols_by_no[col_no] for col_no in sorted(plan_cols_by_no))
    seen_keys: set[tuple[int, str]] = set()
    figure_column_keys_list: list[tuple[int, str]] = []
    for col in plan_columns:
        if col.fiscal_year is None:
            continue
        key = (col.fiscal_year, col.role)
        if key not in seen_keys:
            seen_keys.add(key)
            figure_column_keys_list.append(key)
    figure_column_keys = tuple(figure_column_keys_list)

    financial_column_keys = tuple(
        sorted(
            fin_col_max_no,
            key=lambda col_key: (
                fin_col_max_no[col_key],
                1 if col_key[0] is None else 0,
                col_key[0] or 0,
                col_key[1],
            ),
        )
    )

    # Walk bottom-up to detect cycles, identify result and financial leaves, and compute figures.
    visiting: set[str] = set()
    visited: set[str] = set()
    has_figures: dict[str, bool] = {}
    is_leaf: dict[str, bool] = {}
    has_fin_figures: dict[str, bool] = {}
    is_fin_leaf: dict[str, bool] = {}
    descendant_leaves: dict[str, tuple[str, ...]] = {}
    unit_figures: dict[str, tuple[_ResultFigures, ...]] = {}

    def _visit(slug: str) -> None:
        if slug in visited:
            return
        if slug in visiting:
            msg = f"Cycle detected in unit hierarchy involving {slug!r} (plan {plan_year})"
            raise ValueError(msg)
        visiting.add(slug)

        children = children_by_parent.get(slug, ())
        for child in children:
            _visit(child.slug)

        has_own_result = slug in first_result_by_unit
        child_has_figs = any(has_figures[child.slug] for child in children)
        has_figures[slug] = has_own_result or child_has_figs
        leaf = has_own_result and not child_has_figs
        is_leaf[slug] = leaf

        has_own_fin = slug in own_financial
        child_has_fin = any(has_fin_figures[child.slug] for child in children)
        has_fin_figures[slug] = has_own_fin or child_has_fin
        is_fin_leaf[slug] = has_own_fin and not child_has_fin

        if leaf:
            descendant_leaves[slug] = (slug,)
        else:
            leaves: list[str] = []
            for child in children:
                leaves.extend(descendant_leaves[child.slug])
            descendant_leaves[slug] = tuple(leaves)

        if has_own_result:
            unit_figures[slug] = own_figures[slug]
        elif descendant_leaves[slug]:
            unit_figures[slug] = _sum_figures(
                [own_figures[leaf_slug] for leaf_slug in descendant_leaves[slug]],
                figure_column_keys,
            )
        else:
            unit_figures[slug] = ()

        visiting.remove(slug)
        visited.add(slug)

    for slug in units_by_slug:
        _visit(slug)

    all_leaf_figures = [own_figures[slug] for slug, leaf in is_leaf.items() if leaf]
    totals = _sum_figures(all_leaf_figures, figure_column_keys)

    financial_leaves = frozenset(slug for slug, leaf in is_fin_leaf.items() if leaf)

    return _PlanContext(
        plan_year=plan_year,
        document=plan_doc,
        documents_by_sha=documents_by_sha,
        units_by_slug=units_by_slug,
        children_by_parent=children_by_parent,
        amounts_by_unit=amounts_by_unit,
        plan_columns=plan_columns,
        figure_column_keys=figure_column_keys,
        unit_figures=unit_figures,
        is_leaf=is_leaf,
        totals=totals,
        financial_column_keys=financial_column_keys,
        own_financial=own_financial,
        financial_leaves=financial_leaves,
        group_names=index.group_names,
    )


def _release_group_names(data: PublishedRelease) -> dict[str, str]:
    """Return, per framework code, the name a plan of the release prints for it.

    A plan that breaks its product groups down into products prints no unit
    for the group itself, and so no name. Another plan of the same release
    may: the newest plan that has exactly one name for a code lends it.
    """
    names: dict[str, str] = {}
    for plan_year in sorted({unit.plan_year for unit in data.units}, reverse=True):
        by_code: dict[str, set[str]] = defaultdict(set)
        for unit in data.units:
            if unit.plan_year == plan_year and unit.code:
                by_code[unit.code].add(unit.name)
        for code, found in by_code.items():
            if code not in names and len(found) == 1:
                names[code] = next(iter(found))
    return names


def _group_label(ctx: _PlanContext, group_code: str) -> str:
    matching_names = {unit.name for unit in ctx.units_by_slug.values() if unit.code == group_code}
    if len(matching_names) == 1:
        return next(iter(matching_names))
    if group_code in ctx.group_names:
        return ctx.group_names[group_code]
    # German domain fallback required by the contract/brief.
    return f"Produktgruppe {group_code}"


def _area_label(area_code: str, product_areas: Mapping[str, str]) -> str:
    name = product_areas.get(area_code, "").strip()
    if name:
        return name
    # German domain fallback required by the contract/brief.
    return f"Produktbereich {area_code}"


def _emit_preorder(
    nodes_by_id: Mapping[str, dict[str, Any]],
    children_by_id: Mapping[str, list[str]],
    plan_year: int,
) -> list[dict[str, Any]]:
    ordered: list[dict[str, Any]] = []

    def _walk(node_id: str) -> None:
        ordered.append(nodes_by_id[node_id])
        child_ids = children_by_id.get(node_id, [])
        child_ids_sorted = sorted(
            child_ids,
            key=lambda cid: _sibling_sort_key(
                figures=nodes_by_id[cid]["figures"],
                label=nodes_by_id[cid]["label"],
                node_id=cid,
                plan_year=plan_year,
            ),
        )
        for cid in child_ids_sorted:
            _walk(cid)

    _walk(ROOT_NODE_ID)
    return ordered


def _build_department_nodes(data: PublishedRelease, ctx: _PlanContext) -> list[dict[str, Any]]:
    # Root carries ctx.totals (the sum of the plan's leaves) so Plan.totals, task root and
    # department root agree in every column. Each unit with its own printed result table keeps its
    # printed figures ("for a unit as printed" in the OpenAPI contract); in non-plan-year columns
    # rounding or departmental moves may cause a printed parent to differ slightly from its leaves.
    nodes_by_id: dict[str, dict[str, Any]] = {
        ROOT_NODE_ID: {
            "id": ROOT_NODE_ID,
            "parent": None,
            "kind": "root",
            "label": data.release.area_name,
            "code": None,
            "unit": None,
            "figures": _figures_to_dicts(ctx.totals),
        }
    }
    children_by_id: dict[str, list[str]] = defaultdict(list)

    for unit in ctx.units_by_slug.values():
        parent_id = ROOT_NODE_ID if unit.parent_slug is None else unit.parent_slug
        nodes_by_id[unit.slug] = {
            "id": unit.slug,
            "parent": parent_id,
            "kind": "unit",
            "label": unit.name,
            "code": unit.code,
            "unit": _unit_ref_dict(unit),
            "figures": _figures_to_dicts(ctx.unit_figures[unit.slug]),
        }
        children_by_id[parent_id].append(unit.slug)

    return _emit_preorder(nodes_by_id, children_by_id, ctx.plan_year)


def _build_task_nodes(
    data: PublishedRelease,
    ctx: _PlanContext,
    product_areas: Mapping[str, str],
) -> list[dict[str, Any]]:
    nodes_by_id: dict[str, dict[str, Any]] = {
        ROOT_NODE_ID: {
            "id": ROOT_NODE_ID,
            "parent": None,
            "kind": "root",
            "label": data.release.area_name,
            "code": None,
            "unit": None,
            "figures": _figures_to_dicts(ctx.totals),
        }
    }
    children_by_id: dict[str, list[str]] = defaultdict(list)

    leaves_by_area_group: dict[str, dict[str, list[UnitRow]]] = defaultdict(
        lambda: defaultdict(list)
    )
    direct_leaves_by_area: dict[str, list[UnitRow]] = defaultdict(list)
    unassigned_leaves: list[UnitRow] = []

    for slug, leaf in ctx.is_leaf.items():
        if not leaf:
            continue
        unit = ctx.units_by_slug[slug]
        parsed = _parse_framework_code(unit.code)
        if parsed is None:
            unassigned_leaves.append(unit)
        else:
            area_code, group_code = parsed
            if group_code is None:
                direct_leaves_by_area[area_code].append(unit)
            else:
                leaves_by_area_group[area_code][group_code].append(unit)

    all_area_codes = sorted(set(leaves_by_area_group) | set(direct_leaves_by_area))
    for area_code in all_area_codes:
        groups = leaves_by_area_group.get(area_code, {})
        direct_leaves = direct_leaves_by_area.get(area_code, [])
        area_id = _area_node_id(area_code)
        area_leaf_figures: list[tuple[_ResultFigures, ...]] = []

        for group_code, group_leaves in groups.items():
            group_id = _group_node_id(group_code)
            group_leaf_figures = [ctx.unit_figures[unit.slug] for unit in group_leaves]
            area_leaf_figures.extend(group_leaf_figures)

            nodes_by_id[group_id] = {
                "id": group_id,
                "parent": area_id,
                "kind": "group",
                "label": _group_label(ctx, group_code),
                "code": group_code,
                "unit": None,
                "figures": _figures_to_dicts(
                    _sum_figures(group_leaf_figures, ctx.figure_column_keys)
                ),
            }
            children_by_id[area_id].append(group_id)

            for unit in group_leaves:
                nodes_by_id[unit.slug] = {
                    "id": unit.slug,
                    "parent": group_id,
                    "kind": "unit",
                    "label": unit.name,
                    "code": unit.code,
                    "unit": _unit_ref_dict(unit),
                    "figures": _figures_to_dicts(ctx.unit_figures[unit.slug]),
                }
                children_by_id[group_id].append(unit.slug)

        for unit in direct_leaves:
            area_leaf_figures.append(ctx.unit_figures[unit.slug])
            nodes_by_id[unit.slug] = {
                "id": unit.slug,
                "parent": area_id,
                "kind": "unit",
                "label": unit.name,
                "code": unit.code,
                "unit": _unit_ref_dict(unit),
                "figures": _figures_to_dicts(ctx.unit_figures[unit.slug]),
            }
            children_by_id[area_id].append(unit.slug)

        nodes_by_id[area_id] = {
            "id": area_id,
            "parent": ROOT_NODE_ID,
            "kind": "area",
            "label": _area_label(area_code, product_areas),
            "code": area_code,
            "unit": None,
            "figures": _figures_to_dicts(_sum_figures(area_leaf_figures, ctx.figure_column_keys)),
        }
        children_by_id[ROOT_NODE_ID].append(area_id)

    if unassigned_leaves:
        unassigned_figures = [ctx.unit_figures[unit.slug] for unit in unassigned_leaves]
        nodes_by_id[UNASSIGNED_NODE_ID] = {
            "id": UNASSIGNED_NODE_ID,
            "parent": ROOT_NODE_ID,
            "kind": "unassigned",
            "label": UNASSIGNED_LABEL,
            "code": None,
            "unit": None,
            "figures": _figures_to_dicts(_sum_figures(unassigned_figures, ctx.figure_column_keys)),
        }
        children_by_id[ROOT_NODE_ID].append(UNASSIGNED_NODE_ID)

        for unit in unassigned_leaves:
            nodes_by_id[unit.slug] = {
                "id": unit.slug,
                "parent": UNASSIGNED_NODE_ID,
                "kind": "unit",
                "label": unit.name,
                "code": unit.code,
                "unit": _unit_ref_dict(unit),
                "figures": _figures_to_dicts(ctx.unit_figures[unit.slug]),
            }
            children_by_id[UNASSIGNED_NODE_ID].append(unit.slug)

    return _emit_preorder(nodes_by_id, children_by_id, ctx.plan_year)


def _build_unit_tables(
    unit_amounts: Sequence[AmountRow],
    plan_year: int,
) -> list[dict[str, Any]]:
    tables_by_key: dict[tuple[str, int], list[AmountRow]] = defaultdict(list)
    for row in unit_amounts:
        tables_by_key[(row.statement, row.part)].append(row)

    tables: list[dict[str, Any]] = []
    for statement, part in sorted(
        tables_by_key,
        key=lambda key: (_STATEMENT_ORDER.get(key[0], 99), key[1]),
    ):
        rows = tables_by_key[(statement, part)]
        columns = _extract_table_columns(rows, plan_year)
        pages = sorted({row.page for row in rows})
        detailed = any(row.breakdown is True for row in rows)
        check_status = rows[0].check_status

        rows_by_position: dict[int, list[AmountRow]] = defaultdict(list)
        for row in rows:
            rows_by_position[row.position].append(row)

        lines: list[dict[str, Any]] = []
        for position in sorted(rows_by_position):
            pos_rows = rows_by_position[position]
            first = pos_rows[0]
            amounts_by_col = {r.column_no: r.amount_eur for r in pos_rows}
            lines.append(
                {
                    "row": first.row_no,
                    "item": first.item_no,
                    "breakdown": first.breakdown,
                    "total": first.is_total,
                    "groups": list(first.account_groups),
                    "label": first.label,
                    "page": first.page,
                    "amounts": [amounts_by_col.get(col.column_no) for col in columns],
                }
            )

        tables.append(
            {
                "statement": statement,
                "part": part,
                "detailed": detailed,
                "pages": pages,
                "check": check_status,
                "columns": [col.to_dict() for col in columns],
                "lines": lines,
            }
        )
    return tables


def list_budgets(
    source: PublishedRelease | psycopg.Connection[Any],
    *,
    release: str = "latest",
) -> dict[str, Any]:
    """Answer ``listBudgets`` (``GET /v1/budget``)."""
    data = _resolve_release(source, release, include_units=False, include_amounts=False)
    plan_years = list(_available_plan_years(data))
    budgets: list[dict[str, Any]] = [
        {
            "area": _area_dict(data.release),
            "plan_years": plan_years,
        }
    ]
    budgets.sort(key=lambda entry: str(entry["area"]["name"]).casefold())
    return {
        "release": _release_dict(data.release),
        "budgets": budgets,
    }


def get_budget(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    *,
    release: str = "latest",
) -> dict[str, Any]:
    """Answer ``getBudget`` (``GET /v1/budget/{ars}``)."""
    data = _resolve_release(source, release)
    _require_area(data, ars)

    plans: list[dict[str, Any]] = []
    for plan_year in _available_plan_years(data):
        ctx = _get_plan_context(data, plan_year)
        plans.append(
            {
                "plan_year": plan_year,
                "document": _document_dict(ctx.document),
                "units": len(ctx.units_by_slug),
                "totals": _figures_to_dicts(ctx.totals),
            }
        )
    return {
        "release": _release_dict(data.release),
        "area": _area_dict(data.release),
        "plans": plans,
        "years": fiscal_years(plans),
    }


def list_documents(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    *,
    release: str = "latest",
) -> dict[str, Any]:
    """Answer ``listDocuments`` (``GET /v1/budget/{ars}/documents``)."""
    data = _resolve_release(source, release, include_units=False, include_amounts=False)
    _require_area(data, ars)

    ordered_docs = sorted(
        data.documents,
        key=lambda doc: (-doc.plan_year, -_sort_timestamp(doc.fetched_at), doc.sha256),
    )
    return {
        "release": _release_dict(data.release),
        "area": _area_dict(data.release),
        "documents": [_document_dict(doc) for doc in ordered_docs],
    }


def get_plan(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    plan_year: int,
    *,
    release: str = "latest",
) -> dict[str, Any]:
    """Answer ``getPlan`` (``GET /v1/budget/{ars}/plans/{plan_year}``)."""
    data = _resolve_release(source, release, plan_year=plan_year)
    _require_area(data, ars)
    _require_plan_year(data, plan_year)

    ctx = _get_plan_context(data, plan_year)
    return {
        "release": _release_dict(data.release),
        "area": _area_dict(data.release),
        "plan_year": plan_year,
        "document": _document_dict(ctx.document),
        "units": len(ctx.units_by_slug),
        "columns": [col.to_dict() for col in ctx.plan_columns],
        "totals": _figures_to_dicts(ctx.totals),
        "lenses": list(LENSES),
    }


def get_lens(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    plan_year: int,
    lens: str,
    *,
    release: str = "latest",
    product_areas: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Answer ``getLens`` (``GET /v1/budget/{ars}/plans/{plan_year}/lenses/{lens}``)."""
    data = _resolve_release(source, release, plan_year=plan_year)
    _require_area(data, ars)
    _require_plan_year(data, plan_year)
    if lens not in LENSES:
        raise ProblemError(
            code="unknown_lens",
            title="Unknown lens",
            detail=f"Lens {lens!r} is not supported for this plan.",
            allowed=LENSES,
        )

    ctx = _get_plan_context(data, plan_year)
    if lens == "department":
        nodes = _build_department_nodes(data, ctx)
    else:
        areas_table = load_product_areas() if product_areas is None else product_areas
        nodes = _build_task_nodes(data, ctx, areas_table)

    extra_fin_leaves = _extra_financial_leaves_by_node(nodes, ctx)
    extra_fin_cols = {
        slug: tuple((entry.fiscal_year, entry.role) for entry in ctx.own_financial[slug])
        for slugs in extra_fin_leaves.values()
        for slug in slugs
    }
    nodes = _attach_financial(
        nodes,
        ctx,
        leaf_units=ctx.financial_leaves,
        extra_leaves=extra_fin_leaves,
    )
    nodes = attach_kinds(nodes, data.amounts, ars=data.release.ars, plan_year=plan_year)
    nodes = attach_kinds(
        nodes,
        data.amounts,
        ars=data.release.ars,
        plan_year=plan_year,
        statement="financial",
        leaf_units=ctx.financial_leaves,
        extra_leaves=extra_fin_leaves,
        extra_leaf_columns=extra_fin_cols,
    )

    return {
        "release": _release_dict(data.release),
        "area": _area_dict(data.release),
        "plan_year": plan_year,
        "lens": lens,
        "nodes": nodes,
    }


def get_unit(
    source: PublishedRelease | psycopg.Connection[Any],
    ars: str,
    plan_year: int,
    slug: str,
    *,
    release: str = "latest",
    product_areas: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Answer ``getUnit`` (``GET /v1/budget/{ars}/plans/{plan_year}/units/{slug}``)."""
    data = _resolve_release(source, release, plan_year=plan_year)
    _require_area(data, ars)
    _require_plan_year(data, plan_year)

    ctx = _get_plan_context(data, plan_year)
    unit = ctx.units_by_slug.get(slug)
    if unit is None:
        raise ProblemError(
            code="unknown_unit",
            title="Unknown unit",
            detail=f"No unit {slug!r} exists in plan {plan_year}.",
            allowed=tuple(sorted(ctx.units_by_slug)),
        )

    root_ref = _node_ref_dict(node_id=ROOT_NODE_ID, kind="root", label=data.release.area_name)
    unit_node_ref = _node_ref_dict(node_id=unit.slug, kind="unit", label=unit.name)

    # Department trail: root -> ancestors -> unit.
    dept_chain: list[dict[str, Any]] = []
    cursor: UnitRow | None = unit
    while cursor is not None:
        dept_chain.append(_node_ref_dict(node_id=cursor.slug, kind="unit", label=cursor.name))
        cursor = None if cursor.parent_slug is None else ctx.units_by_slug[cursor.parent_slug]
    dept_chain.reverse()
    department_trail = [root_ref, *dept_chain]

    # Task trail: root -> area -> group -> unit (or root -> unassigned -> unit) for leaves;
    # root -> unit for non-leaf units.
    if ctx.is_leaf[unit.slug]:
        parsed = _parse_framework_code(unit.code)
        if parsed is None:
            task_trail = [
                root_ref,
                _node_ref_dict(
                    node_id=UNASSIGNED_NODE_ID,
                    kind="unassigned",
                    label=UNASSIGNED_LABEL,
                ),
                unit_node_ref,
            ]
        else:
            area_code, group_code = parsed
            areas_table = load_product_areas() if product_areas is None else product_areas
            area_ref = _node_ref_dict(
                node_id=_area_node_id(area_code),
                kind="area",
                label=_area_label(area_code, areas_table),
            )
            if group_code is None:
                task_trail = [root_ref, area_ref, unit_node_ref]
            else:
                task_trail = [
                    root_ref,
                    area_ref,
                    _node_ref_dict(
                        node_id=_group_node_id(group_code),
                        kind="group",
                        label=_group_label(ctx, group_code),
                    ),
                    unit_node_ref,
                ]
    else:
        task_trail = [root_ref, unit_node_ref]

    direct_children = sorted(
        ctx.children_by_parent.get(unit.slug, ()),
        key=lambda child: _sibling_sort_key(
            figures=ctx.unit_figures[child.slug],
            label=child.name,
            node_id=child.slug,
            plan_year=plan_year,
        ),
    )

    unit_amounts = ctx.amounts_by_unit.get(unit.slug, ())
    doc = (
        ctx.documents_by_sha.get(unit_amounts[0].document_sha256, ctx.document)
        if unit_amounts
        else ctx.document
    )

    return {
        "release": _release_dict(data.release),
        "area": _area_dict(data.release),
        "plan_year": plan_year,
        "document": _document_dict(doc),
        "unit": _unit_ref_dict(unit),
        "trails": {
            "task": task_trail,
            "department": department_trail,
        },
        "children": [_unit_ref_dict(child) for child in direct_children],
        "tables": _build_unit_tables(unit_amounts, plan_year),
    }
