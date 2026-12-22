"""Map parsed budget readings to table rows and load them transactionally.

The pure mapping layer (:func:`map_reading`, :func:`assign_slugs`) converts
``budget_pdf.plans.Reading`` dataclasses into validated rows matching
``spec/tables/haushalt.*.yaml`` without touching a database.
:func:`load_reading` writes the mapped reading into PostgreSQL in a single
all-or-nothing transaction using only the privileges of ``malenter_loader``.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from importlib import metadata
from pathlib import Path
from typing import Any

import psycopg

from budget_pdf.checks import Verdict, check
from budget_pdf.forms import totals
from budget_pdf.plans import SUBROW, Item, Reading, Row, SubRow, Table, Unit, read_tables
from budget_pdf.text import read_pages
from haushalt.instance import InstanceConfig, SourceConfig
from haushalt.tax_overview import MappedTaxOverviewTable, map_tax_overviews

ALLOWED_STATEMENTS = frozenset({"result", "financial"})
ALLOWED_AMOUNT_KINDS = frozenset({"result", "plan", "commitment", "carryover"})
ALLOWED_SUPPLEMENT_PARTS = frozenset({"previous", "more", "less", "new", "change"})
CHECK_STATUSES = ("exact", "rounding", "failed", "incomplete")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# German statutory label for the single overall unit of an annual accounts document
# (avoids colliding with plan unit slugs such as `gesamtbudget` in published tables).
ACCOUNTS_UNIT = Unit("Jahresabschluss", None, None, "Jahresabschluss")
# German statutory label for an overall budget plan table (Ergebnisplan / Finanzplan)
# whose unit on the page is empty.
OVERALL_PLAN_UNIT = Unit("Gesamthaushalt", None, None, "Gesamthaushalt")
# German statutory document titles used when a publisher's link carries no title text.
_DEFAULT_DOCUMENT_TITLES: dict[str, str] = {
    "budget_plan": "Haushaltsplan {year}",
    "annual_accounts": "Jahresabschluss {year}",
}


def resolve_document_title(
    state_title: str,
    *,
    kind: str,
    year: int | None,
    filename: str,
    supplement: int | None = None,
) -> str:
    """Resolve the document title recorded in ``core.document``.

    Uses the publisher's title when non-empty; otherwise falls back to
    ``"Haushaltsplan {year}"`` for ``budget_plan``, ``"Jahresabschluss {year}"``
    for ``annual_accounts``, or ``"{supplement}. Nachtragshaushalt {year}"`` for
    ``supplementary_budget`` when ``year`` (and ``supplement``) is known, and
    finally to the filename stem with underscores replaced by spaces.
    """
    cleaned = state_title.strip()
    if cleaned:
        return cleaned
    if kind == "supplementary_budget" and supplement is not None and year is not None:
        # German statutory fallback title for supplementary budgets.
        return f"{supplement}. Nachtragshaushalt {year}"
    template = _DEFAULT_DOCUMENT_TITLES.get(kind)
    if template is not None and year is not None:
        return template.format(year=year)
    return Path(filename).stem.replace("_", " ")


def round_cents_half_away_from_zero(cents: int) -> int:
    """Round an exact cent amount to whole euros, half away from zero.

    Examples: ``150 -> 2``, ``149 -> 1``, ``-150 -> -2``, ``-149 -> -1``.
    """
    if cents >= 0:
        return (cents + 50) // 100
    return -((-cents + 50) // 100)


class LoadError(ValueError):
    """Raised when a reading or its metadata cannot be loaded validly."""


@dataclass(frozen=True)
class MappedUnit:
    """One row for ``haushalt.unit``, ordered with every parent before its children."""

    slug: str
    level: str
    key: str | None
    code: str | None
    name: str
    parent_index: int | None


@dataclass(frozen=True)
class MappedAmount:
    """One row for ``haushalt.amount``."""

    column_no: int
    kind: str
    fiscal_year: int | None
    amount_eur: int
    amount_cents: int | None = None
    supplement_part: str | None = None


@dataclass(frozen=True)
class MappedLine:
    """One row for ``haushalt.line`` together with its amounts."""

    position: int
    row_no: int
    item_no: str | None
    breakdown: bool | None
    is_total: bool
    account_groups: tuple[str, ...]
    label: str
    page: int
    amounts: tuple[MappedAmount, ...]


@dataclass(frozen=True)
class MappedTable:
    """One row for ``haushalt.plan_table`` together with its lines."""

    unit_index: int
    statement: str
    part: int
    detailed: bool
    pages: tuple[int, ...]
    check_status: str
    check_notes: str | None
    lines: tuple[MappedLine, ...]


@dataclass(frozen=True)
class MappedReading:
    """The complete set of ``haushalt`` rows derived from one :class:`Reading`."""

    units: tuple[MappedUnit, ...]
    tables: tuple[MappedTable, ...]
    supplement: int | None = None
    tax_overviews: tuple[MappedTaxOverviewTable, ...] = ()
    tax_overview_unreadable: tuple[tuple[int, str], ...] = ()

    @property
    def line_count(self) -> int:
        """Total number of lines across all tables."""
        return sum(len(table.lines) for table in self.tables)

    @property
    def amount_count(self) -> int:
        """Total number of amounts across all lines and tables."""
        return sum(len(line.amounts) for table in self.tables for line in table.lines)

    @property
    def status_counts(self) -> dict[str, int]:
        """Number of tables per check status, in canonical order."""
        counts = Counter(table.check_status for table in self.tables)
        return {status: counts.get(status, 0) for status in CHECK_STATUSES}


@dataclass(frozen=True)
class LoadResult:
    """Summary of one committed ``haushalt.load`` run."""

    load_id: int
    area_id: int
    source_id: str
    document_id: int
    units: int
    tables: int
    lines: int
    amounts: int
    statuses: dict[str, int]
    supplement: int | None = None
    amends_load_id: int | None = None
    tax_overview_tables: int = 0
    tax_overview_unreadable: tuple[tuple[int, str], ...] = ()


def budget_pdf_version() -> str:
    """Return the installed distribution version of ``budget_pdf``."""
    return metadata.version("budget_pdf")


def sha256_file(path: Path) -> str:
    """Return a file's SHA-256 digest as lower-case hex."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_fetched_at(value: datetime | date | str) -> datetime:
    """Parse an ISO date or timestamp into a timezone-aware ``datetime``.

    Naive dates and timestamps are interpreted in UTC.

    Args:
        value: A :class:`datetime`, :class:`date`, or ISO 8601 string.

    Returns:
        A timezone-aware :class:`datetime`.

    Raises:
        LoadError: If a string cannot be parsed as an ISO date or timestamp.
    """
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC)
    if not isinstance(value, str) or not value.strip():
        msg = f"Invalid fetched_at value: {value!r}"
        raise LoadError(msg)
    text = value.strip()
    try:
        if ISO_DATE_PATTERN.fullmatch(text):
            parsed_date = date.fromisoformat(text)
            return datetime(parsed_date.year, parsed_date.month, parsed_date.day, tzinfo=UTC)
        parsed_dt = datetime.fromisoformat(text)
    except ValueError as exc:
        msg = f"Invalid ISO date or time for fetched_at: {value!r}"
        raise LoadError(msg) from exc
    return parsed_dt if parsed_dt.tzinfo is not None else parsed_dt.replace(tzinfo=UTC)


def resolve_reading_supplement(reading: Reading, *, label: str = "document") -> int | None:
    """Return the single supplement number of ``reading``, or ``None`` for a yearly plan/accounts.

    Raises:
        LoadError: If tables mix supplementary and non-supplementary tables, mix
            multiple distinct supplement numbers, or carry a non-positive number.
    """
    raw_supps = {table.supplement for table in reading.tables}
    if not raw_supps or raw_supps == {None}:
        return None
    if None in raw_supps or len(raw_supps) > 1:
        parts = ", ".join(
            "none" if value is None else str(value)
            for value in sorted(raw_supps, key=lambda v: (v is None, v or 0))
        )
        msg = f"{label}: mixes supplement numbers ({parts}); refusing to load"
        raise LoadError(msg)
    only = next(iter(raw_supps))
    if isinstance(only, bool) or not isinstance(only, int) or only < 1:
        msg = f"{label}: invalid supplement number {only!r}"
        raise LoadError(msg)
    return only


def read_pdf(path: Path) -> tuple[Reading, str, int]:
    """Read a budget PDF with ``budget_pdf`` and return ``(reading, sha256, bytes)``.

    Args:
        path: Path to the PDF file on disk.

    Returns:
        A tuple of the parsed :class:`Reading`, the file's lower-case SHA-256,
        and its size in bytes.

    Raises:
        LoadError: If ``path`` does not exist, cannot be read, carries no tables,
            or mixes supplement numbers.
    """
    if not path.is_file():
        msg = f"PDF file not found: {path}"
        raise LoadError(msg)
    file_bytes = path.stat().st_size
    digest = sha256_file(path)
    try:
        reading = read_tables(read_pages(path))
    except Exception as exc:
        msg = f"Failed to read PDF {path}: {exc}"
        raise LoadError(msg) from exc
    if not reading.tables:
        msg = f"{path}: reader read no tables ({reading.pages} pages); refusing to load"
        raise LoadError(msg)
    resolve_reading_supplement(reading, label=str(path))
    return reading, digest, file_bytes


def slugify(text: str) -> str:
    """Turn text into a slug fragment: lower case, non-[a-z0-9] runs as hyphens."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def unit_base_slug(unit: Unit) -> str:
    """Build a unit's base slug from its level and key per ``spec/tables/haushalt.unit.yaml``."""
    parts = [slugify(unit.level)]
    if unit.key:
        parts.append(slugify(unit.key))
    slug = "-".join(part for part in parts if part)
    return slug or "unit"


def _ancestor_token(unit: Unit) -> str:
    for candidate in (unit.key, unit.code, unit.name, unit.level):
        if candidate:
            token = slugify(candidate)
            if token:
                return token
    return "unit"


def assign_slugs(paths: Sequence[tuple[Unit, ...]]) -> dict[tuple[Unit, ...], str]:
    """Assign unique slugs to every distinct unit path in a load.

    Follows ``spec/tables/haushalt.unit.yaml``: level and key in lower case with
    every run of characters outside ``a-z`` and ``0-9`` replaced by a hyphen.
    When several units share the same base slug, the key of the unit directly
    above (and further ancestors if still colliding) is placed in front.

    Args:
        paths: Distinct unit chains ``(*parents, unit)`` in deterministic order.

    Returns:
        Mapping from each unit path to its unique slug.
    """
    slugs: dict[tuple[Unit, ...], str] = {path: unit_base_slug(path[-1]) for path in paths}
    depths: dict[tuple[Unit, ...], int] = dict.fromkeys(paths, 0)

    while len(set(slugs.values())) < len(paths):
        counts = Counter(slugs.values())
        progressed = False
        for path in paths:
            if counts[slugs[path]] <= 1:
                continue
            if depths[path] < len(path) - 1:
                depths[path] += 1
                ancestors = path[-(depths[path] + 1) : -1]
                prefix = [_ancestor_token(anc) for anc in ancestors]
                slugs[path] = "-".join([*prefix, unit_base_slug(path[-1])])
                progressed = True
        if not progressed:
            break

    if len(set(slugs.values())) < len(paths):
        counts = Counter(slugs.values())
        taken = {slug for slug, count in counts.items() if count == 1}
        groups: dict[str, list[tuple[Unit, ...]]] = defaultdict(list)
        for path in paths:
            if counts[slugs[path]] > 1:
                groups[slugs[path]].append(path)

        for current_slug, group_paths in groups.items():
            # Try code or name if it cleanly separates the remaining group.
            extra_candidates: list[str] = []
            for path in group_paths:
                unit = path[-1]
                extra = slugify(unit.code or "") or slugify(unit.name)
                extra_candidates.append(f"{current_slug}-{extra}" if extra else current_slug)
            if len(set(extra_candidates)) == len(group_paths) and not (
                set(extra_candidates) & taken
            ):
                for path, candidate in zip(group_paths, extra_candidates, strict=True):
                    slugs[path] = candidate
                    taken.add(candidate)
                continue

            for index, path in enumerate(group_paths, start=1):
                candidate = current_slug if index == 1 else f"{current_slug}-{index}"
                suffix = index
                while candidate in taken:
                    suffix += 1
                    candidate = f"{current_slug}-{suffix}"
                slugs[path] = candidate
                taken.add(candidate)

    return slugs


def format_check_notes(
    table: Table,
    verdict: Verdict,
    *,
    extra_notes: Sequence[str] = (),
) -> str | None:
    """Format table problems, placed rows, missing items and total differences into one note string.

    The reader's notes (rows it placed where the page misprints the number)
    are no problems: they explain an amount, and leave the status as it is.
    """
    parts: list[str] = [*table.problems, *table.notes]
    parts.extend(extra_notes)
    parts.extend(verdict.missing)
    parts.extend(
        f"row {finding.row} column {finding.column}: "
        f"printed {finding.printed}, computed {finding.computed} ({finding.source})"
        for finding in verdict.findings
    )
    return "; ".join(parts) if parts else None


def _map_table_lines(table: Table) -> tuple[tuple[MappedLine, ...], tuple[int, ...]]:
    if table.statement not in ALLOWED_STATEMENTS:
        allowed = ", ".join(sorted(ALLOWED_STATEMENTS))
        msg = f"Unsupported table statement {table.statement!r}; expected one of ({allowed})"
        raise LoadError(msg)

    form_totals = totals(
        table.statement, overall=table.overall, accounts=table.accounts, rows=table.rows
    )
    lines: list[MappedLine] = []
    unknown_kind_columns: set[int] = set()

    def build_line(
        entry: Row | Item | SubRow,
        *,
        row_no: int,
        item_no: str | None,
        breakdown: bool | None,
        is_total: bool,
    ) -> MappedLine:
        amounts: list[MappedAmount] = []
        for column in table.columns:
            if column.number not in entry.amounts:
                continue
            if column.kind is None:
                unknown_kind_columns.add(column.number)
                continue
            if column.kind not in ALLOWED_AMOUNT_KINDS:
                msg = (
                    f"Table {table.statement!r} ({table.unit.level} {table.unit.key or ''}) "
                    f"row {row_no}: column {column.number} has unsupported kind {column.kind!r}"
                )
                raise LoadError(msg)
            supplement_part: str | None = None
            if table.supplement is not None:
                if column.part is None:
                    unknown_kind_columns.add(column.number)
                    continue
                if column.part not in ALLOWED_SUPPLEMENT_PARTS:
                    msg = (
                        f"Table {table.statement!r} ({table.unit.level} {table.unit.key or ''}) "
                        f"row {row_no}: column {column.number} has unsupported supplement part "
                        f"{column.part!r}"
                    )
                    raise LoadError(msg)
                supplement_part = column.part
            raw_value = entry.amounts[column.number]
            if table.cents:
                amount_eur = round_cents_half_away_from_zero(raw_value)
                amount_cents: int | None = raw_value
            else:
                amount_eur = raw_value
                amount_cents = None
            amounts.append(
                MappedAmount(
                    column_no=column.number,
                    kind=column.kind,
                    fiscal_year=column.year,
                    amount_eur=amount_eur,
                    amount_cents=amount_cents,
                    supplement_part=supplement_part,
                )
            )
        return MappedLine(
            position=len(lines) + 1,
            row_no=row_no,
            item_no=item_no,
            breakdown=breakdown,
            is_total=is_total,
            account_groups=tuple(entry.groups),
            label=entry.label,
            page=entry.page,
            amounts=tuple(amounts),
        )

    subrows_by_row: dict[int, list[SubRow]] = {}
    for code in sorted(table.subrows):
        subrow = table.subrows[code]
        match = SUBROW.fullmatch(code)
        parent_no = int(match.group(1)) if match else 0
        subrows_by_row.setdefault(parent_no, []).append(subrow)

    def append_subrows(parent_no: int, subrows: Sequence[SubRow]) -> None:
        for subrow in subrows:
            lines.append(
                build_line(
                    subrow,
                    row_no=parent_no,
                    item_no=subrow.code,
                    breakdown=False,
                    is_total=subrow.code == "35c" or subrow.operator == "=",
                )
            )

    for row in table.rows.values():
        for parent_no in sorted(k for k in subrows_by_row if k < row.number):
            append_subrows(parent_no, subrows_by_row.pop(parent_no))
        lines.append(
            build_line(
                row,
                row_no=row.number,
                item_no=None,
                breakdown=None,
                is_total=row.number in form_totals,
            )
        )
        for item in row.items:
            lines.append(
                build_line(
                    item,
                    row_no=row.number,
                    item_no=item.number,
                    breakdown=True,
                    is_total=False,
                )
            )
        if row.number in subrows_by_row:
            append_subrows(row.number, subrows_by_row.pop(row.number))
    for parent_no in sorted(subrows_by_row):
        append_subrows(parent_no, subrows_by_row[parent_no])
    for item in table.extra:
        lines.append(
            build_line(
                item,
                row_no=item.row,
                item_no=item.number,
                breakdown=False,
                is_total=False,
            )
        )
    return tuple(lines), tuple(sorted(unknown_kind_columns))


def map_reading(reading: Reading) -> MappedReading:
    """Convert a ``budget_pdf`` :class:`Reading` into database-ready rows.

    Registers every unit and parent chain, assigns unique slugs, numbers
    multiple tables of the same unit and statement in page order, checks each
    table with :func:`budget_pdf.checks.check`, and maps every row, item and
    amount in the order of :func:`budget_pdf.export.amount_lines`.

    Args:
        reading: Parsed document reading from ``budget_pdf``.

    Returns:
        A :class:`MappedReading` ready to be inserted into ``haushalt.*``.
    """
    supplement = resolve_reading_supplement(reading)
    unit_paths: list[tuple[Unit, ...]] = []
    unit_index_by_path: dict[tuple[Unit, ...], int] = {}

    def _unit_chain(table: Table) -> tuple[Unit, ...]:
        if table.accounts:
            return (ACCOUNTS_UNIT,)
        if table.overall and not table.unit.level and not table.unit.name:
            return (OVERALL_PLAN_UNIT,)
        return (*table.parents, table.unit)

    for table in reading.tables:
        chain = _unit_chain(table)
        for length in range(1, len(chain) + 1):
            prefix = chain[:length]
            if prefix not in unit_index_by_path:
                unit_index_by_path[prefix] = len(unit_paths)
                unit_paths.append(prefix)

    slugs = assign_slugs(unit_paths)
    mapped_units = tuple(
        MappedUnit(
            slug=slugs[path],
            level=path[-1].level,
            key=path[-1].key,
            code=path[-1].code,
            name=path[-1].name,
            parent_index=unit_index_by_path[path[:-1]] if len(path) > 1 else None,
        )
        for path in unit_paths
    )

    # Number each unit's tables of a given statement in page order.
    tables_by_key: dict[tuple[int, str], list[int]] = defaultdict(list)
    for table_idx, table in enumerate(reading.tables):
        unit_idx = unit_index_by_path[_unit_chain(table)]
        tables_by_key[(unit_idx, table.statement)].append(table_idx)

    part_by_table_idx: dict[int, int] = {}
    for indices in tables_by_key.values():
        ordered = sorted(
            indices,
            key=lambda idx: (
                min(reading.tables[idx].pages) if reading.tables[idx].pages else 0,
                idx,
            ),
        )
        for part, idx in enumerate(ordered, start=1):
            part_by_table_idx[idx] = part

    mapped_tables: list[MappedTable] = []
    for table_idx, table in enumerate(reading.tables):
        unit_idx = unit_index_by_path[_unit_chain(table)]
        # Check exact cent arithmetic BEFORE rounding to whole euros in _map_table_lines.
        verdict = check(table)
        lines, unknown_kind_columns = _map_table_lines(table)
        extra_notes = [
            f"column {col_no}: unknown kind (amounts skipped)" for col_no in unknown_kind_columns
        ]
        check_status = "incomplete" if unknown_kind_columns else verdict.status
        mapped_tables.append(
            MappedTable(
                unit_index=unit_idx,
                statement=table.statement,
                part=part_by_table_idx[table_idx],
                detailed=table.detailed,
                pages=tuple(table.pages),
                check_status=check_status,
                check_notes=format_check_notes(table, verdict, extra_notes=extra_notes),
                lines=lines,
            )
        )

    mapped_tax_overviews = map_tax_overviews(reading)
    return MappedReading(
        units=mapped_units,
        tables=tuple(mapped_tables),
        supplement=supplement,
        tax_overviews=mapped_tax_overviews,
        tax_overview_unreadable=tuple(reading.tax_overview_unreadable),
    )


def _ensure_area(cur: psycopg.Cursor[Any], instance: InstanceConfig) -> int:
    area = instance.area
    existing = cur.execute(
        """
        SELECT id
        FROM core.area
        WHERE ars = %s
        ORDER BY valid_to IS NULL DESC, id ASC
        LIMIT 1
        """,
        (area.ars,),
    ).fetchone()
    if existing is not None:
        return int(existing[0])
    created = cur.execute(
        """
        INSERT INTO core.area (level, ars, name)
        VALUES (%s, %s, %s)
        RETURNING id
        """,
        (area.level, area.ars, area.name),
    ).fetchone()
    if created is None:
        msg = "INSERT INTO core.area did not return an id"
        raise RuntimeError(msg)
    return int(created[0])


def _ensure_source(cur: psycopg.Cursor[Any], source: SourceConfig) -> str:
    cur.execute(
        """
        INSERT INTO core.source (id, title, publisher, address, licence, terms)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (id) DO UPDATE
        SET title = EXCLUDED.title,
            publisher = EXCLUDED.publisher,
            address = EXCLUDED.address,
            licence = EXCLUDED.licence,
            terms = EXCLUDED.terms
        """,
        (source.id, source.title, source.publisher, source.address, source.licence, source.terms),
    )
    return source.id


def _ensure_document(
    cur: psycopg.Cursor[Any],
    *,
    source_id: str,
    kind: str,
    title: str,
    official_url: str,
    filename: str,
    sha256: str,
    file_bytes: int,
    pages: int,
    fetched_at: datetime,
    source_date: date | None = None,
) -> int:
    existing = cur.execute(
        "SELECT id, title, source_date FROM core.document WHERE sha256 = %s",
        (sha256,),
    ).fetchone()
    if existing is not None:
        doc_id = int(existing[0])
        if len(existing) < 2 or existing[1] != title:
            cur.execute(
                "UPDATE core.document SET title = %s WHERE id = %s",
                (title, doc_id),
            )
        if source_date is not None and (len(existing) < 3 or existing[2] != source_date):
            cur.execute(
                "UPDATE core.document SET source_date = %s WHERE id = %s",
                (source_date, doc_id),
            )
        return doc_id
    created = cur.execute(
        """
        INSERT INTO core.document
            (
                source_id, kind, title, official_url, filename,
                sha256, bytes, pages, fetched_at, source_date
            )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            source_id,
            kind,
            title,
            official_url,
            filename,
            sha256,
            file_bytes,
            pages,
            fetched_at,
            source_date,
        ),
    ).fetchone()
    if created is None:
        msg = "INSERT INTO core.document did not return an id"
        raise RuntimeError(msg)
    return int(created[0])


def _find_base_plan_load_id(
    cur: psycopg.Cursor[Any],
    *,
    area_id: int,
    plan_year: int,
) -> int | None:
    row = cur.execute(
        """
        SELECT cl.id
        FROM haushalt.current_load cl
        JOIN core.document d ON d.id = cl.document_id
        WHERE cl.area_id = %s
          AND cl.plan_year = %s
          AND cl.supplement IS NULL
          AND d.kind <> 'annual_accounts'
        ORDER BY cl.loaded_at DESC, cl.id DESC
        LIMIT 1
        """,
        (area_id, plan_year),
    ).fetchone()
    return None if row is None else int(row[0])


def _insert_units(cur: psycopg.Cursor[Any], load_id: int, units: Sequence[MappedUnit]) -> list[int]:
    unit_ids: list[int] = []
    for unit in units:
        parent_id = None if unit.parent_index is None else unit_ids[unit.parent_index]
        row = cur.execute(
            """
            INSERT INTO haushalt.unit (load_id, slug, level, key, code, name, parent_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (load_id, unit.slug, unit.level, unit.key, unit.code, unit.name, parent_id),
        ).fetchone()
        if row is None:
            msg = "INSERT INTO haushalt.unit did not return an id"
            raise RuntimeError(msg)
        unit_ids.append(int(row[0]))
    return unit_ids


def _insert_plan_tables(
    cur: psycopg.Cursor[Any],
    load_id: int,
    unit_ids: Sequence[int],
    tables: Sequence[MappedTable],
) -> list[int]:
    table_ids: list[int] = []
    for table in tables:
        row = cur.execute(
            """
            INSERT INTO haushalt.plan_table
                (load_id, unit_id, statement, part, detailed, pages, check_status, check_notes)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                load_id,
                unit_ids[table.unit_index],
                table.statement,
                table.part,
                table.detailed,
                list(table.pages),
                table.check_status,
                table.check_notes,
            ),
        ).fetchone()
        if row is None:
            msg = "INSERT INTO haushalt.plan_table did not return an id"
            raise RuntimeError(msg)
        table_ids.append(int(row[0]))
    return table_ids


def _insert_lines(
    cur: psycopg.Cursor[Any],
    table_ids: Sequence[int],
    tables: Sequence[MappedTable],
) -> list[tuple[int, MappedLine]]:
    line_params: list[tuple[Any, ...]] = []
    ordered_lines: list[MappedLine] = []
    for table_id, table in zip(table_ids, tables, strict=True):
        for line in table.lines:
            line_params.append(
                (
                    table_id,
                    line.position,
                    line.row_no,
                    line.item_no,
                    line.breakdown,
                    line.is_total,
                    list(line.account_groups),
                    line.label,
                    line.page,
                )
            )
            ordered_lines.append(line)

    if not line_params:
        return []

    cur.executemany(
        """
        INSERT INTO haushalt.line
            (table_id, position, row_no, item_no, breakdown, is_total, account_groups, label, page)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        line_params,
        returning=True,
    )
    line_ids: list[int] = []
    while True:
        row = cur.fetchone()
        if row is None:
            msg = "INSERT INTO haushalt.line did not return an id"
            raise RuntimeError(msg)
        line_ids.append(int(row[0]))
        if not cur.nextset():
            break

    if len(line_ids) != len(ordered_lines):
        msg = f"Expected {len(ordered_lines)} inserted line ids, got {len(line_ids)}"
        raise RuntimeError(msg)
    return list(zip(line_ids, ordered_lines, strict=True))


def _insert_amounts(
    cur: psycopg.Cursor[Any],
    inserted_lines: Sequence[tuple[int, MappedLine]],
) -> None:
    amount_params = [
        (
            line_id,
            amount.column_no,
            amount.kind,
            amount.fiscal_year,
            amount.amount_eur,
            amount.amount_cents,
            amount.supplement_part,
        )
        for line_id, line in inserted_lines
        for amount in line.amounts
    ]
    if not amount_params:
        return
    cur.executemany(
        """
        INSERT INTO haushalt.amount
            (line_id, column_no, kind, fiscal_year, amount_eur, amount_cents, supplement_part)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        amount_params,
    )


def _insert_tax_overviews(
    cur: psycopg.Cursor[Any],
    load_id: int,
    tax_overviews: Sequence[MappedTaxOverviewTable],
) -> None:
    if not tax_overviews:
        return
    for table in tax_overviews:
        row = cur.execute(
            """
            INSERT INTO haushalt.tax_overview_table
                (load_id, page, unit_eur, check_status, check_notes, footnotes)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                load_id,
                table.page,
                table.unit_eur,
                table.check_status,
                table.check_notes,
                table.footnotes_json,
            ),
        ).fetchone()
        if row is None:
            msg = "INSERT INTO haushalt.tax_overview_table did not return an id"
            raise RuntimeError(msg)
        table_id = int(row[0])
        if table.amounts:
            cur.executemany(
                """
                INSERT INTO haushalt.tax_overview_amount (
                    table_id, position, line_code, section, is_total, label,
                    column_pos, fiscal_year, printed_kind, raw_kind, footnote_marks, amount_eur
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (
                        table_id,
                        amt.position,
                        amt.line_code,
                        amt.section,
                        amt.is_total,
                        amt.label,
                        amt.column_pos,
                        amt.fiscal_year,
                        amt.printed_kind,
                        amt.raw_kind,
                        list(amt.footnote_marks),
                        amt.amount_eur,
                    )
                    for amt in table.amounts
                ],
            )


def load_reading(
    connection: psycopg.Connection[Any],
    reading: Reading,
    *,
    instance: InstanceConfig,
    source: SourceConfig,
    plan_year: int,
    filename: str,
    sha256: str,
    file_bytes: int,
    fetched_at: datetime | date | str,
    parser: str = "budget_pdf",
    parser_version: str | None = None,
) -> LoadResult:
    """Write one budget reading into PostgreSQL in a single transaction.

    Creates or reuses ``core.area`` (by ARS), ``core.source`` (by id) and
    ``core.document`` (by SHA-256), then always inserts a new ``haushalt.load``
    row along with its units, plan tables, lines and amounts. Any failure rolls
    back the entire transaction so nothing is left behind.

    Args:
        connection: Open ``psycopg`` connection (with ``malenter_loader`` rights).
        reading: Parsed reading from ``budget_pdf``.
        instance: Validated instance configuration.
        source: Validated source declaration and state file.
        plan_year: Budget year the document plans.
        filename: Original PDF filename (matched against the source state).
        sha256: Lower-case 64-character hex SHA-256 of the file.
        file_bytes: Size of the file in bytes.
        fetched_at: When the file was fetched (ISO date/time, ``date``, or ``datetime``).
        parser: Parser package name (default ``"budget_pdf"``).
        parser_version: Parser version string; defaults to the installed
            ``budget_pdf`` distribution version.

    Returns:
        A :class:`LoadResult` with the new load id and counts.

    Raises:
        DocumentNotInStateError: If ``filename`` is not known in ``source``'s state.
        LoadError: If any argument or mapped table value is invalid.
    """
    if isinstance(plan_year, bool) or not isinstance(plan_year, int) or plan_year <= 0:
        msg = f"plan_year must be a positive integer, got {plan_year!r}"
        raise LoadError(msg)
    if not SHA256_PATTERN.fullmatch(sha256):
        msg = f"sha256 must be 64 lower-case hex characters, got {sha256!r}"
        raise LoadError(msg)
    if isinstance(file_bytes, bool) or not isinstance(file_bytes, int) or file_bytes < 0:
        msg = f"file_bytes must be a non-negative integer, got {file_bytes!r}"
        raise LoadError(msg)
    if not filename or not filename.strip():
        msg = "filename must be a non-empty string"
        raise LoadError(msg)
    if not reading.tables:
        msg = f"{filename}: reader read no tables ({reading.pages} pages); refusing to load"
        raise LoadError(msg)

    fetched_dt = parse_fetched_at(fetched_at)
    state_doc = source.find_document(filename, file_bytes=file_bytes)
    if reading.document_kind == "annual_accounts":
        if state_doc.kind != "annual_accounts":
            msg = (
                f"{filename} reads as annual_accounts, but source state declares kind "
                f"{state_doc.kind!r}"
            )
            raise LoadError(msg)
        if reading.year is not None and reading.year != plan_year:
            msg = (
                f"{filename} closes fiscal year {reading.year}, but --plan-year/--fiscal-year "
                f"was {plan_year}"
            )
            raise LoadError(msg)
    elif state_doc.kind == "annual_accounts" and reading.document_kind is not None:
        msg = (
            f"source state declares {filename} as annual_accounts, but it read as "
            f"{reading.document_kind!r}"
        )
        raise LoadError(msg)
    version = budget_pdf_version() if parser_version is None else parser_version
    mapped = map_reading(reading)
    if mapped.supplement is not None and state_doc.kind == "annual_accounts":
        msg = (
            f"{filename} reads as supplementary budget {mapped.supplement}, "
            "but source state declares kind 'annual_accounts'"
        )
        raise LoadError(msg)
    if mapped.supplement is not None:
        if reading.year is not None and reading.year != plan_year:
            msg = (
                f"{filename} reads as supplementary budget {mapped.supplement} for "
                f"{reading.year}, but --plan-year was {plan_year}"
            )
            raise LoadError(msg)
        table_years = sorted({tbl.year for tbl in reading.tables if tbl.year is not None})
        mismatched_table_years = [y for y in table_years if y != plan_year]
        if mismatched_table_years:
            years_desc = ", ".join(str(y) for y in mismatched_table_years)
            msg = (
                f"{filename} reads as supplementary budget {mapped.supplement} for "
                f"{years_desc}, but --plan-year was {plan_year}"
            )
            raise LoadError(msg)
        supp_col_years = sorted(
            {
                col.year
                for tbl in reading.tables
                for col in tbl.columns
                if col.part is not None and col.year is not None
            }
        )
        if supp_col_years and plan_year not in supp_col_years:
            years_desc = ", ".join(str(y) for y in supp_col_years)
            msg = (
                f"{filename} carries supplementary budget {mapped.supplement} columns for "
                f"{years_desc}, but --plan-year was {plan_year}"
            )
            raise LoadError(msg)

    with connection.transaction(), connection.cursor() as cur:
        area_id = _ensure_area(cur, instance)
        amends_load_id: int | None = None
        if mapped.supplement is not None:
            amends_load_id = _find_base_plan_load_id(cur, area_id=area_id, plan_year=plan_year)
            if amends_load_id is None:
                msg = (
                    f"Cannot load supplement {mapped.supplement} for plan {plan_year}: "
                    f"the budget plan for {plan_year} is not loaded yet"
                )
                raise LoadError(msg)
        source_id = _ensure_source(cur, source)
        document_id = _ensure_document(
            cur,
            source_id=source_id,
            kind=state_doc.kind,
            title=resolve_document_title(
                state_doc.title,
                kind=state_doc.kind,
                year=state_doc.year if state_doc.year is not None else plan_year,
                filename=filename,
                supplement=mapped.supplement,
            ),
            official_url=state_doc.url,
            filename=filename,
            sha256=sha256,
            file_bytes=file_bytes,
            pages=reading.pages,
            fetched_at=fetched_dt,
            source_date=state_doc.source_date,
        )
        load_row = cur.execute(
            """
            INSERT INTO haushalt.load
                (document_id, area_id, plan_year, parser, parser_version, supplement, amends_load_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                document_id,
                area_id,
                plan_year,
                parser,
                version,
                mapped.supplement,
                amends_load_id,
            ),
        ).fetchone()
        if load_row is None:
            msg = "INSERT INTO haushalt.load did not return an id"
            raise RuntimeError(msg)
        load_id = int(load_row[0])

        unit_ids = _insert_units(cur, load_id, mapped.units)
        table_ids = _insert_plan_tables(cur, load_id, unit_ids, mapped.tables)
        inserted_lines = _insert_lines(cur, table_ids, mapped.tables)
        _insert_amounts(cur, inserted_lines)
        _insert_tax_overviews(cur, load_id, mapped.tax_overviews)

    return LoadResult(
        load_id=load_id,
        area_id=area_id,
        source_id=source_id,
        document_id=document_id,
        units=len(mapped.units),
        tables=len(mapped.tables),
        lines=mapped.line_count,
        amounts=mapped.amount_count,
        statuses=mapped.status_counts,
        supplement=mapped.supplement,
        amends_load_id=amends_load_id,
        tax_overview_tables=len(mapped.tax_overviews),
        tax_overview_unreadable=mapped.tax_overview_unreadable,
    )
