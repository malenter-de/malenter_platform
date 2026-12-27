"""Release organisations, relations, yearly holding facts and checks into ``published.*``.

Uses :class:`malenter.release.DatasetReleaseSpec` so transactional staging,
``core.release`` / ``published.release`` / ``published.source`` orchestration,
CSV/Parquet exports, ``datapackage.json``, ``LICENSE.txt`` and ``manifest.json``
follow the platform's shared release contract.

All conflicting readings across documents remain readable in
``published.beteiligungen_fact``; ``selected`` marks the single reading shown
per ``(organisation_key, holder_key, fiscal_year, metric, basis)`` (later
actual, or later plan where no actual exists) and every multi-document
comparison is recorded in ``published.beteiligungen_check``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg

from beteiligungen.instance import load_instance_state
from haushaltsrecht import StateProfile, get_state_profile
from malenter.freeze import is_valid_uri
from malenter.instance import InstanceConfig
from malenter.organisations import load_organisations_config, periods_overlap
from malenter.release import (
    DEFAULT_PROJECT_NAME,
    DatasetReleaseSpec,
    PreparedDatasetRelease,
    ReleaseError,
    ReleaseTableExport,
    ReleaseTableSpec,
    SourceRow,
    format_dataset_release_summary,
    validate_source_row,
)
from malenter.release import render_license_text as _render_shared_license_text

DATASET_ID = "beteiligungen"

ORGANISATION_COLUMNS: tuple[str, ...] = (
    "key",
    "register_key",
    "kind",
    "kind_label_de",
    "kind_label_en",
    "name",
    "purpose_de",
    "purpose_en",
    "seat_area_key_scheme",
    "seat_area_key",
    "seat_area_name",
    "area_ars",
    "valid_from",
    "valid_to",
)

RELATION_COLUMNS: tuple[str, ...] = (
    "holder_key",
    "held_key",
    "kind",
    "share_pct",
    "capital_eur",
    "valid_from",
    "valid_to",
    "document_sha256",
    "official_url",
    "source_note",
)

FACT_COLUMNS: tuple[str, ...] = (
    "ars",
    "area_name",
    "organisation_key",
    "holder_key",
    "fiscal_year",
    "metric",
    "basis",
    "value",
    "unit",
    "precision_eur",
    "overview",
    "printed_name",
    "document_year",
    "document_kind",
    "document_title",
    "official_url",
    "document_sha256",
    "page",
    "source_line",
    "selected",
    "conflict_status",
    "basis_inferred",
    "footnote",
    "note",
)

# Public German note when a source table prints a year column without stating plan vs actual.
_UNSTATED_BASIS_NOTE_DE = (
    "Das Dokument gibt nicht an, ob es sich um einen Plan- oder einen Ist-Wert handelt."
)

CHECK_COLUMNS: tuple[str, ...] = (
    "ars",
    "check_group",
    "overview",
    "check_kind",
    "subject",
    "fiscal_year",
    "printed_value",
    "computed_value",
    "tolerance",
    "status",
    "document_sha256",
    "page",
    "source_line",
    "note",
)

_DOC_KIND_PRIORITY_ACTUAL: Mapping[str, int] = {
    "annual_accounts": 3,
    "supplementary_budget": 2,
    "budget_plan": 1,
}

_DOC_KIND_PRIORITY_PLAN: Mapping[str, int] = {
    "supplementary_budget": 3,
    "budget_plan": 2,
    "annual_accounts": 1,
}

_OVERVIEW_PRIORITY: Mapping[str, int] = {
    "annex44_overview": 3,
    "nr15_loans": 2,
    "nr16_investments": 2,
    "nr17_total_debt": 2,
    "nr13_overview": 1,
    "nr14_financial_position": 1,
}

_SELECT_LOADED_ORGS_SQL = """
    SELECT
        o.key,
        o.register_key,
        o.kind,
        o.name,
        o.purpose_de,
        o.purpose_en,
        sa.key_scheme,
        sa.key,
        sa.name,
        COALESCE(ma.ars, o.area_ars),
        o.valid_from,
        o.valid_to
    FROM core.organisation o
    JOIN core.area oa ON oa.id = o.owner_area_id
    JOIN UNNEST(%s::text[], %s::date[]) AS cfg(key, valid_from)
      ON cfg.key = o.key AND cfg.valid_from IS NOT DISTINCT FROM o.valid_from
    LEFT JOIN core.area sa ON sa.id = o.seat_area_id
    LEFT JOIN core.area ma ON ma.id = o.area_id
    WHERE oa.ars = %s
    ORDER BY o.key ASC, o.valid_from ASC NULLS FIRST
"""

_SELECT_LOADED_RELATIONS_SQL = """
    SELECT
        ho.key,
        he.key,
        r.kind,
        r.share_pct,
        r.capital_eur,
        r.valid_from,
        r.valid_to,
        d.sha256,
        d.official_url,
        r.source_note
    FROM core.organisation_relation r
    JOIN core.area oa ON oa.id = r.owner_area_id
    JOIN core.organisation ho ON ho.id = r.holder_id
    JOIN core.organisation he ON he.id = r.held_id
    LEFT JOIN core.document d ON d.id = r.document_id
    WHERE oa.ars = %s AND ho.key = ANY(%s) AND he.key = ANY(%s)
    ORDER BY ho.key ASC, he.key ASC, r.kind ASC, r.valid_from ASC NULLS FIRST
"""

_SELECT_LOADED_FACTS_SQL = """
    SELECT
        f.id,
        a.ars,
        a.name,
        o.key,
        ho.key,
        f.fiscal_year,
        f.metric,
        f.basis,
        f.value,
        f.unit,
        f.precision_eur,
        f.overview,
        f.printed_name,
        f.document_year,
        f.document_kind,
        d.title,
        d.official_url,
        d.sha256,
        f.page,
        f.source_line,
        s.id,
        s.title,
        s.publisher,
        s.address,
        s.licence,
        f.basis_inferred,
        f.footnote
    FROM beteiligungen.holding_fact f
    JOIN core.area a ON a.id = f.area_id
    JOIN core.organisation o ON o.id = f.organisation_id
    LEFT JOIN core.organisation ho ON ho.id = f.holder_organisation_id
    JOIN core.document d ON d.id = f.document_id
    JOIN core.source s ON s.id = f.source_id
    WHERE a.ars = %s
    ORDER BY
        o.key ASC,
        f.fiscal_year ASC,
        f.metric ASC,
        f.basis ASC,
        f.document_year ASC,
        d.sha256 ASC
"""

_SELECT_LOADED_CHECKS_SQL = """
    SELECT
        a.ars,
        c.overview,
        c.check_kind,
        c.subject,
        c.fiscal_year,
        c.printed_value,
        c.computed_value,
        c.tolerance,
        c.status,
        d.sha256,
        c.page,
        c.source_line,
        c.note
    FROM beteiligungen.sum_check c
    JOIN core.area a ON a.id = c.area_id
    JOIN core.document d ON d.id = c.document_id
    WHERE a.ars = %s
    ORDER BY c.overview ASC, c.check_kind ASC, c.subject ASC, d.sha256 ASC
"""

_INSERT_PUBLISHED_ORG_SQL = """
    INSERT INTO published.organisation (
        release_id, key, register_key, kind, kind_label_de, kind_label_en,
        name, purpose_de, purpose_en,
        seat_area_key_scheme, seat_area_key, seat_area_name, area_ars,
        valid_from, valid_to
    )
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
"""

_INSERT_PUBLISHED_REL_SQL = """
    INSERT INTO published.organisation_relation (
        release_id, holder_key, held_key, kind, share_pct, capital_eur,
        valid_from, valid_to, document_sha256, official_url, source_note
    )
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
"""

_INSERT_PUBLISHED_FACT_SQL = """
    INSERT INTO published.beteiligungen_fact (
        release_id, ars, area_name, organisation_key, holder_key,
        fiscal_year, metric, basis, value, unit, precision_eur,
        overview, printed_name, document_year, document_kind, document_title,
        official_url, document_sha256, page, source_line,
        selected, conflict_status, basis_inferred, footnote, note
    )
    VALUES (
        %s, %s, %s, %s, %s,
        %s, %s, %s, %s, %s, %s,
        %s, %s, %s, %s, %s,
        %s, %s, %s, %s,
        %s, %s, %s, %s, %s
    )
"""

_INSERT_PUBLISHED_CHECK_SQL = """
    INSERT INTO published.beteiligungen_check (
        release_id, ars, check_group, overview, check_kind, subject,
        fiscal_year, printed_value, computed_value, tolerance, status,
        document_sha256, page, source_line, note
    )
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
"""

_SELECT_PUBLISHED_ORGS_SQL = """
    SELECT
        key, register_key, kind, kind_label_de, kind_label_en,
        name, purpose_de, purpose_en,
        seat_area_key_scheme, seat_area_key, seat_area_name, area_ars,
        valid_from, valid_to
    FROM published.organisation
    WHERE release_id = %s
    ORDER BY key ASC, valid_from ASC NULLS FIRST
"""

_SELECT_PUBLISHED_RELS_SQL = """
    SELECT
        holder_key, held_key, kind, share_pct, capital_eur,
        valid_from, valid_to, document_sha256, official_url, source_note
    FROM published.organisation_relation
    WHERE release_id = %s
    ORDER BY holder_key ASC, held_key ASC, kind ASC, valid_from ASC NULLS FIRST
"""

_SELECT_PUBLISHED_FACTS_SQL = """
    SELECT
        ars, area_name, organisation_key, holder_key,
        fiscal_year, metric, basis, value, unit, precision_eur,
        overview, printed_name, document_year, document_kind, document_title,
        official_url, document_sha256, page, source_line,
        selected, conflict_status, basis_inferred, footnote, note
    FROM published.beteiligungen_fact
    WHERE release_id = %s
    ORDER BY
        ars ASC, organisation_key ASC, holder_key ASC NULLS FIRST,
        fiscal_year ASC, metric ASC, basis ASC, overview ASC, document_sha256 ASC
"""

_SELECT_PUBLISHED_CHECKS_SQL = """
    SELECT
        ars, check_group, overview, check_kind, subject,
        fiscal_year, printed_value, computed_value, tolerance, status,
        document_sha256, page, source_line, note
    FROM published.beteiligungen_check
    WHERE release_id = %s
    ORDER BY
        ars ASC, check_group ASC, overview ASC, check_kind ASC,
        subject ASC, document_sha256 ASC NULLS FIRST
"""


@dataclass(frozen=True)
class FactSelectionInput:
    """One loaded holding fact row prepared for cross-document conflict selection."""

    row_id: int
    ars: str
    organisation_key: str
    holder_key: str | None
    fiscal_year: int
    metric: str
    basis: str
    value: Decimal
    overview: str
    document_year: int
    document_kind: str
    document_sha256: str
    page: int | None
    source_line: int | None
    basis_inferred: bool = False


@dataclass(frozen=True)
class ConflictCheckRow:
    """One derived cross-document conflict check written into ``published.beteiligungen_check``."""

    ars: str
    subject: str
    fiscal_year: int
    selected_value: Decimal
    distinct_count: int
    status: str
    note: str


@dataclass(frozen=True)
class HoldingsReleaseResult:
    """Summary of one ``beteiligungen`` release run."""

    release_id: int
    label: str
    released_at: datetime
    released_by: str
    licence: str
    ars: str
    area_name: str
    organisations: int
    relations: int
    facts: int
    checks: int
    first_year: int | None
    last_year: int | None
    sources: tuple[SourceRow, ...]
    note: str | None
    out_dir: Path | None


@dataclass
class _ReleasePreState:
    profile: StateProfile
    allowed_org_keys: tuple[str, ...]
    allowed_org_periods: tuple[tuple[str, date | None], ...]
    selected_by_id: dict[int, bool] = field(default_factory=dict)
    conflict_status_by_id: dict[int, str] = field(default_factory=dict)
    note_by_id: dict[int, str | None] = field(default_factory=dict)
    conflict_checks: list[ConflictCheckRow] = field(default_factory=list)
    recomputed_sum_checks: dict[tuple[str, str, str, str], tuple[Decimal, str, str | None]] = field(
        default_factory=dict
    )


def evaluate_sum_check_status(
    printed_value: Decimal,
    computed_value: Decimal,
    tolerance: Decimal,
) -> str:
    """Recompute the verdict of a printed-sum check from its numbers and tolerance."""
    diff = abs(printed_value - computed_value)
    if diff == Decimal(0):
        return "exact"
    if diff <= tolerance:
        return "rounding"
    return "failed"


@dataclass(frozen=True)
class _ReleaseContext:
    sources: tuple[SourceRow, ...]
    first_year: int | None
    last_year: int | None


def _actual_drawing_order(document_year: int, document_kind: str) -> int:
    """Return a half-year-scaled ordinal for when a document is drawn up.

    A budget plan for year ``Y`` is drafted in late ``Y - 1`` (``2*Y - 2``),
    a supplementary budget for ``Y`` is adopted during ``Y`` (``2*Y - 1``),
    and annual accounts for ``Y`` are drawn up and audited in ``Y + 1``
    (``2*Y + 2``). Ranking actuals by this ordinal (with kind priority as the
    tie-break) ensures audited annual accounts of ``Y`` outrank the budget
    plans of ``Y + 1`` and ``Y + 2``, while a much later plan still beats
    older accounts and a ``Y + 1`` budget plan does not lose to a ``Y``
    supplement by kind alone.
    """
    if document_kind == "annual_accounts":
        return 2 * document_year + 2
    if document_kind == "supplementary_budget":
        return 2 * document_year - 1
    if document_kind == "budget_plan":
        return 2 * document_year - 2
    return 2 * document_year


def _selection_rank(item: FactSelectionInput) -> tuple[int, int, int, int, str, int]:
    """Return comparison key where the highest tuple wins selection.

    A figure with a printed basis label (``basis_inferred=False``) always beats
    an inferred one (``basis_inferred=True``). Among readings with equal basis
    certainty, actuals rank by when the document is drawn up
    (:func:`_actual_drawing_order`) with audited annual accounts breaking ties,
    and planned figures rank by ``document_year`` with supplementary budgets
    breaking ties over original plans.
    """
    explicit_prio = 0 if item.basis_inferred else 1
    evidence = item.page if item.page is not None else (item.source_line or 0)
    ov_prio = _OVERVIEW_PRIORITY.get(item.overview, 0)
    if item.basis == "actual":
        kind_prio = _DOC_KIND_PRIORITY_ACTUAL.get(item.document_kind, 0)
        drawn_order = _actual_drawing_order(item.document_year, item.document_kind)
        return (explicit_prio, drawn_order, kind_prio, ov_prio, item.document_sha256, evidence)
    kind_prio = _DOC_KIND_PRIORITY_PLAN.get(item.document_kind, 0)
    return (explicit_prio, item.document_year, kind_prio, ov_prio, item.document_sha256, evidence)


def _outside_period_note(
    fiscal_year: int,
    periods: Sequence[tuple[date | None, date | None]],
) -> str | None:
    """Return a German reader note when ``fiscal_year`` lies outside every validity period."""
    if not periods:
        return None
    year_start = date(fiscal_year, 1, 1)
    year_end = date(fiscal_year, 12, 31)
    if any(periods_overlap(vf, vt, year_start, year_end) for vf, vt in periods):
        return None
    # German reader-facing notes per AGENTS.md (note fields are German).
    if all(vt is not None and vt < year_start for _vf, vt in periods):
        last_to = max(vt for _vf, vt in periods if vt is not None)
        return (
            f"Das Geschäftsjahr {fiscal_year} liegt nach dem Ende des Bestehenszeitraums "
            f"der Organisation (beendet am {last_to.strftime('%d.%m.%Y')})."
        )
    if all(vf is not None and vf > year_end for vf, _vt in periods):
        first_from = min(vf for vf, _vt in periods if vf is not None)
        return (
            f"Das Geschäftsjahr {fiscal_year} liegt vor dem Beginn des Bestehenszeitraums "
            f"der Organisation (ab {first_from.strftime('%d.%m.%Y')})."
        )
    return (
        f"Das Geschäftsjahr {fiscal_year} liegt außerhalb jedes Bestehenszeitraums "
        "der Organisation."
    )


def _compose_fact_note(
    *,
    basis: str,
    fiscal_year: int,
    periods: Sequence[tuple[date | None, date | None]],
) -> str | None:
    """Combine reader-facing German notes for ``unstated`` basis and out-of-period years."""
    parts: list[str] = []
    if basis == "unstated":
        parts.append(_UNSTATED_BASIS_NOTE_DE)
    outside = _outside_period_note(fiscal_year, periods)
    if outside is not None:
        parts.append(outside)
    return " ".join(parts) if parts else None


def resolve_fact_selections(
    items: Sequence[FactSelectionInput],
) -> tuple[dict[int, bool], dict[int, str], list[ConflictCheckRow]]:
    """Select winning readings per ``(ars, organisation_key, holder_key, fiscal_year, metric)``.

    Actual and planned figures stay in separate groups. A printed ``actual`` or
    printed ``plan`` (``basis_inferred=False``) beats ``unstated`` readings in
    the same slot so ``unstated`` stays readable with ``selected=False`` and is
    compared alongside the winning group. When neither a printed ``actual`` nor
    a printed ``plan`` exists, ``unstated`` wins its own slot.
    """
    slots: dict[tuple[str, str, str | None, int, str], list[FactSelectionInput]] = defaultdict(list)
    for item in items:
        slot_key = (
            item.ars,
            item.organisation_key,
            item.holder_key,
            item.fiscal_year,
            item.metric,
        )
        slots[slot_key].append(item)

    selected_by_id: dict[int, bool] = {}
    conflict_status_by_id: dict[int, str] = {}
    conflict_checks: list[ConflictCheckRow] = []

    def _record_group(
        *,
        ars: str,
        org_key: str,
        holder_key: str | None,
        fiscal_year: int,
        metric: str,
        group_basis: str,
        winner: FactSelectionInput,
        members: Sequence[FactSelectionInput],
    ) -> None:
        distinct_values = {m.value.normalize() for m in members}
        if len(members) == 1:
            status = "single"
        elif len(distinct_values) == 1:
            status = "agrees"
        else:
            status = "differs"

        for member in members:
            selected_by_id[member.row_id] = member.row_id == winner.row_id
            conflict_status_by_id[member.row_id] = status

        if len(members) > 1:
            holder_part = f"@{holder_key}" if holder_key is not None else ""
            subject = f"{org_key}{holder_part}:{fiscal_year}:{metric}:{group_basis}"
            distinct_docs = len({m.document_sha256 for m in members})
            if distinct_docs == 1:
                subject_desc = f"{len(members)} readings in 1 document"
            else:
                subject_desc = f"{len(members)} readings across {distinct_docs} documents"
            if status == "differs":
                vals_desc = ", ".join(str(v) for v in sorted(distinct_values))
                note = (
                    f"{subject_desc} disagree ({vals_desc}); "
                    f"showing {winner.document_kind} {winner.document_year} ({winner.overview})"
                )
            else:
                note = f"{subject_desc} agree on {winner.value.normalize()}"
            conflict_checks.append(
                ConflictCheckRow(
                    ars=ars,
                    subject=subject,
                    fiscal_year=fiscal_year,
                    selected_value=winner.value,
                    distinct_count=len(distinct_values),
                    status=status,
                    note=note,
                )
            )

    for (ars, org_key, holder_key, fiscal_year, metric), slot_items in sorted(
        slots.items(),
        key=lambda kv: (kv[0][0], kv[0][1], kv[0][2] or "", kv[0][3], kv[0][4]),
    ):
        actuals = [m for m in slot_items if m.basis == "actual"]
        plans = [m for m in slot_items if m.basis == "plan"]
        unstateds = [m for m in slot_items if m.basis == "unstated"]

        has_printed_actual = any(not m.basis_inferred for m in actuals)
        has_printed_plan = any(not m.basis_inferred for m in plans)

        if actuals:
            actual_winner = max(actuals, key=_selection_rank)
            actual_members = (
                [*actuals, *unstateds] if (unstateds and has_printed_actual) else actuals
            )
            _record_group(
                ars=ars,
                org_key=org_key,
                holder_key=holder_key,
                fiscal_year=fiscal_year,
                metric=metric,
                group_basis="actual",
                winner=actual_winner,
                members=actual_members,
            )

        if plans:
            plan_winner = max(plans, key=_selection_rank)
            plan_members = (
                [*plans, *unstateds]
                if (unstateds and not has_printed_actual and has_printed_plan)
                else plans
            )
            _record_group(
                ars=ars,
                org_key=org_key,
                holder_key=holder_key,
                fiscal_year=fiscal_year,
                metric=metric,
                group_basis="plan",
                winner=plan_winner,
                members=plan_members,
            )

        if unstateds and not has_printed_actual and not has_printed_plan:
            unstated_winner = max(unstateds, key=_selection_rank)
            _record_group(
                ars=ars,
                org_key=org_key,
                holder_key=holder_key,
                fiscal_year=fiscal_year,
                metric=metric,
                group_basis="unstated",
                winner=unstated_winner,
                members=unstateds,
            )

    return selected_by_id, conflict_status_by_id, conflict_checks


def render_holdings_license_text(
    *,
    label: str,
    licence: str,
    area_name: str,
    ars: str,
    sources: Sequence[SourceRow],
    files: Sequence[str],
    project_name: str | None = None,
) -> str:
    """Render ``LICENSE.txt`` crediting every holdings source and listing all released files."""
    project_label = project_name or DEFAULT_PROJECT_NAME
    ordered = tuple(sorted(sources, key=lambda s: (s.source_id, s.title)))
    bullets = "\n".join(
        f"   - {src.publisher}, {src.title} ({src.address}"
        f"{', ' + src.licence if src.licence else ''})."
        for src in ordered
    )
    suggested_sources = "; ".join(f"{src.publisher} — {src.title}" for src in ordered)
    source_credit = (
        "Sources of the municipal holdings figures:\n"
        f"{bullets}\n"
        "   Every fact carries the publisher's official URL, the archived file SHA-256\n"
        "   and the page or line; original files are not redistributed in this release."
    )
    return _render_shared_license_text(
        dataset_id=DATASET_ID,
        label=label,
        licence=licence,
        source_credit=source_credit,
        processor_credit=(
            f"Structured and released by: {project_label}, which extracted the statutory\n"
            f"   holdings overviews for {area_name} (ARS {ars}) and verified their printed sums."
        ),
        suggested_attribution=(
            f"Municipal holdings figures: {suggested_sources}; "
            f"structured dataset released by {project_label}, release {label}."
        ),
        files=files,
    )


def _norm_org_row(row: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(row[0]),
        None if row[1] is None else str(row[1]),
        str(row[2]),
        str(row[3]),
        str(row[4]),
        str(row[5]),
        str(row[6]),
        str(row[7]),
        None if row[8] is None else str(row[8]),
        None if row[9] is None else str(row[9]),
        None if row[10] is None else str(row[10]),
        None if row[11] is None else str(row[11]).strip(),
        row[12],
        row[13],
    )


def _norm_rel_row(row: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(row[0]),
        str(row[1]),
        str(row[2]),
        None if row[3] is None else Decimal(str(row[3])),
        None if row[4] is None else int(row[4]),
        row[5],
        row[6],
        None if row[7] is None else str(row[7]).strip(),
        None if row[8] is None else str(row[8]),
        None if row[9] is None else str(row[9]),
    )


def _norm_fact_row(row: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(row[0]).strip(),
        str(row[1]),
        str(row[2]),
        None if row[3] is None else str(row[3]),
        int(row[4]),
        str(row[5]),
        str(row[6]),
        Decimal(str(row[7])),
        str(row[8]),
        None if row[9] is None else int(row[9]),
        str(row[10]),
        str(row[11]),
        int(row[12]),
        str(row[13]),
        str(row[14]),
        str(row[15]),
        str(row[16]).strip(),
        None if row[17] is None else int(row[17]),
        None if row[18] is None else int(row[18]),
        bool(row[19]),
        str(row[20]),
        bool(row[21]),
        None if row[22] is None else str(row[22]),
        None if row[23] is None else str(row[23]),
    )


def _norm_check_row(row: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(row[0]).strip(),
        str(row[1]),
        str(row[2]),
        str(row[3]),
        str(row[4]),
        None if row[5] is None else int(row[5]),
        None if row[6] is None else Decimal(str(row[6])),
        None if row[7] is None else Decimal(str(row[7])),
        None if row[8] is None else Decimal(str(row[8])),
        str(row[9]),
        None if row[10] is None else str(row[10]).strip(),
        None if row[11] is None else int(row[11]),
        None if row[12] is None else int(row[12]),
        None if row[13] is None else str(row[13]),
    )


_ORG_EXPORT = ReleaseTableExport(
    name="organisations",
    table_spec_file="published.organisation.yaml",
    file="organisations.csv",
    columns=ORGANISATION_COLUMNS,
    key=("key", "valid_from"),
    normalize_row=_norm_org_row,
    sort_key=lambda r: (str(r[0]), r[12] is not None, r[12] or date.min),
    parquet=True,
)

_REL_EXPORT = ReleaseTableExport(
    name="organisation_relations",
    table_spec_file="published.organisation_relation.yaml",
    file="organisation_relations.csv",
    columns=RELATION_COLUMNS,
    key=("holder_key", "held_key", "kind", "valid_from"),
    normalize_row=_norm_rel_row,
    sort_key=lambda r: (str(r[0]), str(r[1]), str(r[2]), r[5] is not None, r[5] or date.min),
    parquet=True,
    allow_empty=True,
)

_FACT_EXPORT = ReleaseTableExport(
    name="facts",
    table_spec_file="published.beteiligungen_fact.yaml",
    file="facts.csv",
    columns=FACT_COLUMNS,
    key=(
        "ars",
        "organisation_key",
        "holder_key",
        "fiscal_year",
        "metric",
        "basis",
        "overview",
        "document_sha256",
    ),
    normalize_row=_norm_fact_row,
    sort_key=lambda r: (
        str(r[0]),
        str(r[2]),
        str(r[3] or ""),
        int(r[4]),
        str(r[5]),
        str(r[6]),
        str(r[10]),
        str(r[16]),
    ),
    parquet=True,
)

_CHECK_EXPORT = ReleaseTableExport(
    name="checks",
    table_spec_file="published.beteiligungen_check.yaml",
    file="checks.csv",
    columns=CHECK_COLUMNS,
    key=("ars", "check_group", "overview", "check_kind", "subject", "document_sha256"),
    normalize_row=_norm_check_row,
    sort_key=lambda r: (
        str(r[0]),
        str(r[1]),
        str(r[2]),
        str(r[3]),
        str(r[4]),
        str(r[10] or ""),
    ),
    parquet=True,
    allow_empty=True,
)


def _before_transaction(instance: InstanceConfig) -> _ReleasePreState:
    org_config = load_organisations_config(instance.root / "organisations.toml")
    allowed_periods = tuple(
        sorted(
            {(org.key, org.valid_from) for org in org_config.organisations},
            key=lambda kv: (kv[0], kv[1] is not None, kv[1] or date.min),
        )
    )
    allowed_keys = tuple(sorted({key for key, _vf in allowed_periods}))
    return _ReleasePreState(
        profile=get_state_profile(load_instance_state(instance.root)),
        allowed_org_keys=allowed_keys,
        allowed_org_periods=allowed_periods,
    )


def _prepare_release(
    loaded_by_table: Mapping[str, Sequence[Sequence[Any]]],
    pre_state: _ReleasePreState | None,
) -> PreparedDatasetRelease[_ReleaseContext]:
    assert pre_state is not None
    org_rows = loaded_by_table["organisations"]
    rel_rows = loaded_by_table["organisation_relations"]
    fact_rows = loaded_by_table["facts"]
    check_rows = loaded_by_table["checks"]

    # LOW-1: verify organisations.toml and core.organisation/facts/relations are in sync.
    loaded_org_periods = {(str(r[0]), r[10]) for r in org_rows}
    missing_periods = [p for p in pre_state.allowed_org_periods if p not in loaded_org_periods]
    if missing_periods:
        desc = ", ".join(
            f"{k} (valid_from={vf.isoformat() if vf is not None else 'open'})"
            for k, vf in missing_periods
        )
        msg = (
            f"organisations.toml and core.organisation differ: missing configured period(s) "
            f"{desc}; run holdings load again before releasing."
        )
        raise ReleaseError(msg)

    published_org_keys = {str(r[0]) for r in org_rows}
    stale_fact_keys = sorted(
        {
            k
            for row in fact_rows
            for k in (str(row[3]), None if row[4] is None else str(row[4]))
            if k is not None and k not in published_org_keys
        }
    )
    stale_rel_keys = sorted(
        {k for row in rel_rows for k in (str(row[0]), str(row[1])) if k not in published_org_keys}
    )
    stale_keys = sorted(set(stale_fact_keys) | set(stale_rel_keys))
    if stale_keys:
        msg = (
            f"Loaded facts or relations reference organisation key(s) absent from "
            f"organisations.toml ({', '.join(stale_keys)}); run holdings load again before releasing."
        )
        raise ReleaseError(msg)

    periods_by_org: dict[str, list[tuple[date | None, date | None]]] = defaultdict(list)
    for org_row in org_rows:
        periods_by_org[str(org_row[0])].append((org_row[10], org_row[11]))

    sources_by_id: dict[str, SourceRow] = {}
    selection_inputs: list[FactSelectionInput] = []
    note_by_id: dict[int, str | None] = {}
    years: list[int] = []
    facts_by_doc_entity: dict[tuple[str, str, str, int], dict[str, Decimal]] = defaultdict(dict)

    for row in fact_rows:
        official_url = str(row[16])
        if not is_valid_uri(official_url):
            msg = f"Document official_url {official_url!r} is not a valid URI."
            raise ReleaseError(msg)
        source_id = str(row[20]).strip()
        if source_id not in sources_by_id:
            sources_by_id[source_id] = validate_source_row(
                source_id=source_id,
                title=str(row[21]),
                publisher=str(row[22]),
                address=str(row[23]),
                licence=None if row[24] is None else str(row[24]),
                require_licence=False,
            )
        row_id = int(row[0])
        org_key = str(row[3])
        fiscal_year = int(row[5])
        metric = str(row[6])
        basis = str(row[7])
        basis_inferred = bool(row[25])
        overview = str(row[11])
        if basis == "actual" and basis_inferred and overview != "nr16_investments":
            msg = (
                f"Loaded holdings facts still contain pre-upgrade inferred actual rows "
                f"(e.g. {org_key} {fiscal_year} {metric} in {overview}); "
                "load the holdings documents again before releasing."
            )
            raise ReleaseError(msg)
        val = Decimal(str(row[8]))
        printed_name = str(row[12])
        doc_sha = str(row[17]).strip()
        facts_by_doc_entity[(doc_sha, overview, printed_name, fiscal_year)][metric] = val
        years.append(fiscal_year)
        note_by_id[row_id] = _compose_fact_note(
            basis=basis,
            fiscal_year=fiscal_year,
            periods=periods_by_org.get(org_key, ()),
        )
        selection_inputs.append(
            FactSelectionInput(
                row_id=row_id,
                ars=str(row[1]).strip(),
                organisation_key=org_key,
                holder_key=None if row[4] is None else str(row[4]),
                fiscal_year=fiscal_year,
                metric=metric,
                basis=basis,
                value=val,
                overview=overview,
                document_year=int(row[13]),
                document_kind=str(row[14]),
                document_sha256=doc_sha,
                page=None if row[18] is None else int(row[18]),
                source_line=None if row[19] is None else int(row[19]),
                basis_inferred=basis_inferred,
            )
        )

    selected_by_id, status_by_id, conflict_checks = resolve_fact_selections(selection_inputs)
    pre_state.selected_by_id = selected_by_id
    pre_state.conflict_status_by_id = status_by_id
    pre_state.note_by_id = note_by_id
    pre_state.conflict_checks = conflict_checks

    # Recompute printed-sum check verdicts (and fact-backed computed values) inside release().
    recomputed: dict[tuple[str, str, str, str], tuple[Decimal, str, str | None]] = {}
    for row in check_rows:
        overview = str(row[1])
        check_kind = str(row[2])
        subject = str(row[3])
        fiscal_year_c = None if row[4] is None else int(row[4])
        printed_val = Decimal(str(row[5]))
        computed_val = Decimal(str(row[6]))
        tolerance = Decimal(str(row[7]))
        reader_status = str(row[8])
        doc_sha = str(row[9]).strip()
        note = None if row[12] is None else str(row[12])

        eval_val = computed_val
        recomputed_val = computed_val
        if fiscal_year_c is not None and ":" in subject:
            entity_name = subject.rsplit(":", 1)[0]
            entity_facts = facts_by_doc_entity.get((doc_sha, overview, entity_name, fiscal_year_c))
            if entity_facts is not None:
                if (
                    check_kind == "share_capital"
                    and "capital" in entity_facts
                    and "holder_capital" in entity_facts
                    and entity_facts["capital"] > Decimal(0)
                ):
                    eval_val = (entity_facts["holder_capital"] / entity_facts["capital"]) * Decimal(
                        "100"
                    )
                    recomputed_val = eval_val.quantize(Decimal("0.0001"))
                elif check_kind == "loan_rollforward" and "loans_opening" in entity_facts:
                    opening = entity_facts["loans_opening"]
                    borrowing = entity_facts.get("loans_borrowing", Decimal(0))
                    repayment = entity_facts.get("loans_repayment", Decimal(0))
                    eval_val = opening + borrowing - repayment
                    recomputed_val = eval_val

        status = evaluate_sum_check_status(printed_val, eval_val, tolerance)
        if status != reader_status or recomputed_val != computed_val:
            diag = (
                f"recomputed by release (reader reported {reader_status!r}, "
                f"computed={computed_val})"
            )
            note = f"{note}; {diag}" if note else diag
        recomputed[(doc_sha, overview, check_kind, subject)] = (recomputed_val, status, note)
    pre_state.recomputed_sum_checks = recomputed

    ordered_sources = tuple(sources_by_id[key] for key in sorted(sources_by_id))
    manifest_sources = [
        {
            "id": s.source_id,
            "title": s.title,
            "publisher": s.publisher,
            "address": s.address,
            "licence": s.licence,
        }
        for s in ordered_sources
    ]
    return PreparedDatasetRelease(
        source_rows=ordered_sources,
        manifest_extra={"sources": manifest_sources},
        context=_ReleaseContext(
            sources=ordered_sources,
            first_year=min(years) if years else None,
            last_year=max(years) if years else None,
        ),
    )


def _after_insert(
    cur: psycopg.Cursor[Any],
    release_id: int,
    _loaded_by_table: Mapping[str, Sequence[Sequence[Any]]],
    pre_state: _ReleasePreState | None,
) -> None:
    if pre_state is None or not pre_state.conflict_checks:
        return
    rows = [
        (
            release_id,
            chk.ars,
            "conflict",
            "cross_document",
            "multi_document_fact",
            chk.subject,
            chk.fiscal_year,
            chk.selected_value,
            Decimal(chk.distinct_count),
            None,
            chk.status,
            None,
            None,
            None,
            chk.note,
        )
        for chk in pre_state.conflict_checks
    ]
    cur.executemany(_INSERT_PUBLISHED_CHECK_SQL, rows)


def _make_release_spec() -> DatasetReleaseSpec[
    _ReleasePreState, _ReleaseContext, HoldingsReleaseResult
]:
    active_state: list[_ReleasePreState] = []

    def _capture_state(instance: InstanceConfig) -> _ReleasePreState:
        st = _before_transaction(instance)
        active_state.clear()
        active_state.append(st)
        return st

    def _to_org_row(release_id: int, row: Sequence[Any]) -> tuple[Any, ...]:
        profile = active_state[0].profile
        kind = str(row[2])
        return (
            release_id,
            str(row[0]),
            None if row[1] is None else str(row[1]),
            kind,
            profile.organisation_kind_label(kind, lang="de"),
            profile.organisation_kind_label(kind, lang="en"),
            str(row[3]),
            str(row[4]),
            str(row[5]),
            None if row[6] is None else str(row[6]),
            None if row[7] is None else str(row[7]),
            None if row[8] is None else str(row[8]),
            None if row[9] is None else str(row[9]).strip(),
            row[10],
            row[11],
        )

    def _to_rel_row(release_id: int, row: Sequence[Any]) -> tuple[Any, ...]:
        return (
            release_id,
            str(row[0]),
            str(row[1]),
            str(row[2]),
            None if row[3] is None else Decimal(str(row[3])),
            None if row[4] is None else int(row[4]),
            row[5],
            row[6],
            None if row[7] is None else str(row[7]).strip(),
            None if row[8] is None else str(row[8]),
            None if row[9] is None else str(row[9]),
        )

    def _to_fact_row(release_id: int, row: Sequence[Any]) -> tuple[Any, ...]:
        st = active_state[0]
        row_id = int(row[0])
        return (
            release_id,
            str(row[1]).strip(),
            str(row[2]),
            str(row[3]),
            None if row[4] is None else str(row[4]),
            int(row[5]),
            str(row[6]),
            str(row[7]),
            Decimal(str(row[8])),
            str(row[9]),
            None if row[10] is None else int(row[10]),
            str(row[11]),
            str(row[12]),
            int(row[13]),
            str(row[14]),
            str(row[15]),
            str(row[16]),
            str(row[17]).strip(),
            None if row[18] is None else int(row[18]),
            None if row[19] is None else int(row[19]),
            st.selected_by_id[row_id],
            st.conflict_status_by_id[row_id],
            bool(row[25]),
            None if row[26] is None else str(row[26]),
            st.note_by_id.get(row_id),
        )

    def _to_check_row(release_id: int, row: Sequence[Any]) -> tuple[Any, ...]:
        st = active_state[0]
        overview = str(row[1])
        check_kind = str(row[2])
        subject = str(row[3])
        doc_sha = str(row[9]).strip()
        computed_val, status, note = st.recomputed_sum_checks[
            (doc_sha, overview, check_kind, subject)
        ]
        return (
            release_id,
            str(row[0]).strip(),
            "sum",
            overview,
            check_kind,
            subject,
            None if row[4] is None else int(row[4]),
            None if row[5] is None else Decimal(str(row[5])),
            computed_val,
            None if row[7] is None else Decimal(str(row[7])),
            status,
            doc_sha,
            None if row[10] is None else int(row[10]),
            None if row[11] is None else int(row[11]),
            note,
        )

    return DatasetReleaseSpec(
        dataset_id=DATASET_ID,
        tables=(
            ReleaseTableSpec(
                export=_ORG_EXPORT,
                select_loaded_sql=_SELECT_LOADED_ORGS_SQL,
                select_loaded_params=lambda inst, st: (
                    [k for k, _vf in st.allowed_org_periods] if st is not None else [],
                    [vf for _k, vf in st.allowed_org_periods] if st is not None else [],
                    inst.area.ars,
                ),
                insert_published_sql=_INSERT_PUBLISHED_ORG_SQL,
                select_published_sql=_SELECT_PUBLISHED_ORGS_SQL,
                to_published_row=_to_org_row,
            ),
            ReleaseTableSpec(
                export=_REL_EXPORT,
                select_loaded_sql=_SELECT_LOADED_RELATIONS_SQL,
                select_loaded_params=lambda inst, st: (
                    inst.area.ars,
                    list(st.allowed_org_keys) if st is not None else [],
                    list(st.allowed_org_keys) if st is not None else [],
                ),
                insert_published_sql=_INSERT_PUBLISHED_REL_SQL,
                select_published_sql=_SELECT_PUBLISHED_RELS_SQL,
                to_published_row=_to_rel_row,
            ),
            ReleaseTableSpec(
                export=_FACT_EXPORT,
                select_loaded_sql=_SELECT_LOADED_FACTS_SQL,
                insert_published_sql=_INSERT_PUBLISHED_FACT_SQL,
                select_published_sql=_SELECT_PUBLISHED_FACTS_SQL,
                to_published_row=_to_fact_row,
                empty_rows_message=lambda ars, area_name: (
                    f"No holdings facts are loaded for area {ars} ({area_name}); "
                    "load holdings overview documents before releasing."
                ),
            ),
            ReleaseTableSpec(
                export=_CHECK_EXPORT,
                select_loaded_sql=_SELECT_LOADED_CHECKS_SQL,
                insert_published_sql=_INSERT_PUBLISHED_CHECK_SQL,
                select_published_sql=_SELECT_PUBLISHED_CHECKS_SQL,
                to_published_row=_to_check_row,
            ),
        ),
        before_transaction=_capture_state,
        prepare=_prepare_release,
        after_insert=_after_insert,
        render_license=lambda *, label, licence, area_name, ars, context, project_name, files=(): (
            render_holdings_license_text(
                label=label,
                licence=licence,
                area_name=area_name,
                ars=ars,
                sources=context.sources,
                files=files,
                project_name=project_name,
            )
        ),
        build_result=lambda *, release_id, label, released_at, released_by, licence, ars, area_name, row_counts, note, out_dir, context: (
            HoldingsReleaseResult(
                release_id=release_id,
                label=label,
                released_at=released_at,
                released_by=released_by,
                licence=licence,
                ars=ars,
                area_name=area_name,
                organisations=row_counts["organisations"],
                relations=row_counts["organisation_relations"],
                facts=row_counts["facts"],
                checks=row_counts["checks"],
                first_year=context.first_year,
                last_year=context.last_year,
                sources=context.sources,
                note=note,
                out_dir=out_dir,
            )
        ),
    )


_RELEASE_SPEC = _make_release_spec()
release = _RELEASE_SPEC.release


def format_holdings_release_summary(result: HoldingsReleaseResult) -> str:
    """Format a concise operator summary of one ``beteiligungen`` release."""
    return format_dataset_release_summary(
        label=result.label,
        release_id=result.release_id,
        rows=result.facts,
        span_start=str(result.first_year) if result.first_year is not None else "n/a",
        span_end=str(result.last_year) if result.last_year is not None else "n/a",
        source_count=len(result.sources),
        area_name=result.area_name,
        ars=result.ars,
        out_dir=result.out_dir,
    )
