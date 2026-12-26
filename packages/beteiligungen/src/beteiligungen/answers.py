"""Build the read-API answers for ``beteiligungen`` solely from ``published.*``.

Every operation declared in ``spec/api/beteiligungen.openapi.yaml`` has a
corresponding function here (:func:`list_organisation_areas`,
:func:`list_organisations`, :func:`get_organisation`). Database reads touch
only ``published.release``, ``published.source``, ``published.organisation``,
``published.organisation_relation``, ``published.beteiligungen_fact`` and
``published.beteiligungen_check``, so they run under ``malenter_api``.

Relations are always returned from both sides (``holds``, ``held_by``,
``successors``, ``predecessors``), actual and planned figures stay strictly
apart, and conflicting readings remain readable alongside ``selected``.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import psycopg

from beteiligungen.release import DATASET_ID
from malenter.freeze import (
    ProblemError,
    ReleaseRow,
    area_dict,
    load_published_release_row,
    load_validated_published_sources,
    release_dict,
    resolve_published_release,
)
from malenter.organisations import periods_overlap
from malenter.release import SourceRow

__all__ = [
    "PublishedCheckRow",
    "PublishedFactRow",
    "PublishedHoldingsRelease",
    "PublishedOrganisationRow",
    "PublishedRelationRow",
    "get_organisation",
    "list_organisation_areas",
    "list_organisations",
    "load_release",
]


@dataclass(frozen=True)
class PublishedOrganisationRow:
    """One validity period row of ``published.organisation``."""

    key: str
    register_key: str | None
    kind: str
    kind_label_de: str
    kind_label_en: str
    name: str
    purpose_de: str
    purpose_en: str
    seat_area_key_scheme: str | None
    seat_area_key: str | None
    seat_area_name: str | None
    area_ars: str | None
    valid_from: date | None
    valid_to: date | None


@dataclass(frozen=True)
class PublishedRelationRow:
    """One directed relation row of ``published.organisation_relation``."""

    holder_key: str
    held_key: str
    kind: str
    share_pct: Decimal | None
    capital_eur: int | None
    valid_from: date | None
    valid_to: date | None
    document_sha256: str | None
    official_url: str | None
    source_note: str | None


@dataclass(frozen=True)
class PublishedFactRow:
    """One released reading row of ``published.beteiligungen_fact``."""

    ars: str
    area_name: str
    organisation_key: str
    holder_key: str | None
    fiscal_year: int
    metric: str
    basis: str
    value: Decimal
    unit: str
    precision_eur: int | None
    overview: str
    printed_name: str
    document_year: int
    document_kind: str
    document_title: str
    official_url: str
    document_sha256: str
    page: int | None
    source_line: int | None
    selected: bool
    conflict_status: str
    basis_inferred: bool = False
    footnote: str | None = None
    note: str | None = None


@dataclass(frozen=True)
class PublishedCheckRow:
    """One release-time check row of ``published.beteiligungen_check``."""

    ars: str
    check_group: str
    overview: str
    check_kind: str
    subject: str
    fiscal_year: int | None
    printed_value: Decimal | None
    computed_value: Decimal | None
    tolerance: Decimal | None
    status: str
    document_sha256: str | None
    page: int | None
    source_line: int | None
    note: str | None


@dataclass(frozen=True)
class PublishedHoldingsRelease:
    """In-memory snapshot of one ``beteiligungen`` release read from ``published.*``."""

    release: ReleaseRow
    organisations: tuple[PublishedOrganisationRow, ...]
    relations: tuple[PublishedRelationRow, ...]
    facts: tuple[PublishedFactRow, ...]
    checks: tuple[PublishedCheckRow, ...]
    sources: tuple[SourceRow, ...]


def _fmt_decimal(value: Decimal | None) -> str | None:
    if value is None:
        return None
    normalized = value.normalize()
    text = format(normalized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _fmt_date(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


def _parse_opt_date(raw: Any) -> date | None:
    if raw is None:
        return None
    return raw if isinstance(raw, date) else date.fromisoformat(str(raw))


def load_release(
    connection: psycopg.Connection[Any],
    release: str = "latest",
    *,
    dataset_id: str = DATASET_ID,
) -> PublishedHoldingsRelease:
    """Read one released ``beteiligungen`` snapshot strictly from ``published.*``."""
    with connection.cursor() as cur:
        rel_obj = load_published_release_row(cur, dataset_id, release)
        raw_sources = load_validated_published_sources(cur, rel_obj, (), require_licence=False)

        raw_orgs = cur.execute(
            """
            SELECT
                key, register_key, kind, kind_label_de, kind_label_en,
                name, purpose_de, purpose_en,
                seat_area_key_scheme, seat_area_key, seat_area_name, area_ars,
                valid_from, valid_to
            FROM published.organisation
            WHERE release_id = %s
            ORDER BY key ASC, valid_from ASC NULLS FIRST
            """,
            (rel_obj.release_id,),
        ).fetchall()

        raw_rels = cur.execute(
            """
            SELECT
                holder_key, held_key, kind, share_pct, capital_eur,
                valid_from, valid_to, document_sha256, official_url, source_note
            FROM published.organisation_relation
            WHERE release_id = %s
            ORDER BY holder_key ASC, held_key ASC, kind ASC, valid_from ASC NULLS FIRST
            """,
            (rel_obj.release_id,),
        ).fetchall()

        try:
            raw_facts = cur.execute(
                """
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
                """,
                (rel_obj.release_id,),
            ).fetchall()
        except psycopg.errors.UndefinedColumn as exc:
            msg = (
                "published.beteiligungen_fact is missing footnote/note columns in this database; "
                "run database migrations, release and freeze again."
            )
            raise ValueError(msg) from exc

        try:
            raw_checks = cur.execute(
                """
                SELECT
                    ars, check_group, overview, check_kind, subject,
                    fiscal_year, printed_value, computed_value, tolerance, status,
                    document_sha256, page, source_line, note
                FROM published.beteiligungen_check
                WHERE release_id = %s
                ORDER BY
                    ars ASC, check_group ASC, overview ASC, check_kind ASC,
                    subject ASC, document_sha256 ASC NULLS FIRST
                """,
                (rel_obj.release_id,),
            ).fetchall()
        except psycopg.errors.UndefinedTable as exc:
            msg = (
                "published.beteiligungen_check is missing in this database; "
                "run database migrations, release and freeze again."
            )
            raise ValueError(msg) from exc

    orgs = tuple(
        PublishedOrganisationRow(
            key=str(r[0]),
            register_key=None if r[1] is None else str(r[1]),
            kind=str(r[2]),
            kind_label_de=str(r[3]),
            kind_label_en=str(r[4]),
            name=str(r[5]),
            purpose_de=str(r[6]),
            purpose_en=str(r[7]),
            seat_area_key_scheme=None if r[8] is None else str(r[8]),
            seat_area_key=None if r[9] is None else str(r[9]),
            seat_area_name=None if r[10] is None else str(r[10]),
            area_ars=None if r[11] is None else str(r[11]).strip(),
            valid_from=_parse_opt_date(r[12]),
            valid_to=_parse_opt_date(r[13]),
        )
        for r in raw_orgs
    )
    rels = tuple(
        PublishedRelationRow(
            holder_key=str(r[0]),
            held_key=str(r[1]),
            kind=str(r[2]),
            share_pct=None if r[3] is None else Decimal(str(r[3])),
            capital_eur=None if r[4] is None else int(r[4]),
            valid_from=_parse_opt_date(r[5]),
            valid_to=_parse_opt_date(r[6]),
            document_sha256=None if r[7] is None else str(r[7]).strip(),
            official_url=None if r[8] is None else str(r[8]),
            source_note=None if r[9] is None else str(r[9]),
        )
        for r in raw_rels
    )
    facts = tuple(
        PublishedFactRow(
            ars=str(r[0]).strip(),
            area_name=str(r[1]),
            organisation_key=str(r[2]),
            holder_key=None if r[3] is None else str(r[3]),
            fiscal_year=int(r[4]),
            metric=str(r[5]),
            basis=str(r[6]),
            value=Decimal(str(r[7])),
            unit=str(r[8]),
            precision_eur=None if r[9] is None else int(r[9]),
            overview=str(r[10]),
            printed_name=str(r[11]),
            document_year=int(r[12]),
            document_kind=str(r[13]),
            document_title=str(r[14]),
            official_url=str(r[15]),
            document_sha256=str(r[16]).strip(),
            page=None if r[17] is None else int(r[17]),
            source_line=None if r[18] is None else int(r[18]),
            selected=bool(r[19]),
            conflict_status=str(r[20]),
            basis_inferred=bool(r[21]),
            footnote=None if r[22] is None else str(r[22]),
            note=None if r[23] is None else str(r[23]),
        )
        for r in raw_facts
    )
    checks = tuple(
        PublishedCheckRow(
            ars=str(r[0]).strip(),
            check_group=str(r[1]),
            overview=str(r[2]),
            check_kind=str(r[3]),
            subject=str(r[4]),
            fiscal_year=None if r[5] is None else int(r[5]),
            printed_value=None if r[6] is None else Decimal(str(r[6])),
            computed_value=None if r[7] is None else Decimal(str(r[7])),
            tolerance=None if r[8] is None else Decimal(str(r[8])),
            status=str(r[9]),
            document_sha256=None if r[10] is None else str(r[10]).strip(),
            page=None if r[11] is None else int(r[11]),
            source_line=None if r[12] is None else int(r[12]),
            note=None if r[13] is None else str(r[13]),
        )
        for r in raw_checks
    )

    periods_by_org: dict[str, list[tuple[date | None, date | None]]] = defaultdict(list)
    for org in orgs:
        periods_by_org[org.key].append((org.valid_from, org.valid_to))
    for fact in facts:
        if fact.basis == "actual" and fact.basis_inferred and fact.overview != "nr16_investments":
            msg = (
                f"Release {rel_obj.label} predates the holdings overview upgrade "
                f"(inferred actual {fact.organisation_key} {fact.fiscal_year} {fact.metric} "
                f"in {fact.overview}); reload holdings documents, then release and freeze again."
            )
            raise ValueError(msg)
        if fact.basis == "unstated" and fact.note is None:
            msg = (
                f"Release {rel_obj.label} lacks the reader note on unstated fact "
                f"{fact.organisation_key} {fact.fiscal_year} {fact.metric}; "
                "release and freeze again."
            )
            raise ValueError(msg)
        org_periods = periods_by_org.get(fact.organisation_key, ())
        if org_periods and fact.note is None:
            yr_start = date(fact.fiscal_year, 1, 1)
            yr_end = date(fact.fiscal_year, 12, 31)
            if not any(periods_overlap(vf, vt, yr_start, yr_end) for vf, vt in org_periods):
                msg = (
                    f"Release {rel_obj.label} lacks the out-of-period reader note on "
                    f"{fact.organisation_key} {fact.fiscal_year} {fact.metric}; "
                    "release and freeze again."
                )
                raise ValueError(msg)

    return PublishedHoldingsRelease(
        release=rel_obj,
        organisations=orgs,
        relations=rels,
        facts=facts,
        checks=checks,
        sources=tuple(raw_sources),
    )


def _areas_in_release(data: PublishedHoldingsRelease) -> dict[str, str]:
    areas: dict[str, str] = {}
    for fact in data.facts:
        areas[fact.ars] = fact.area_name
    if not areas and data.release.ars:
        areas[data.release.ars] = data.release.area_name
    return areas


def _period_dict(org: PublishedOrganisationRow) -> dict[str, Any]:
    seat = (
        {
            "key_scheme": org.seat_area_key_scheme,
            "key": org.seat_area_key,
            "name": org.seat_area_name,
        }
        if org.seat_area_key_scheme is not None and org.seat_area_key is not None
        else None
    )
    return {
        "key": org.key,
        "register_key": org.register_key,
        "kind": org.kind,
        "kind_label_de": org.kind_label_de,
        "kind_label_en": org.kind_label_en,
        "name": org.name,
        "purpose_de": org.purpose_de,
        "purpose_en": org.purpose_en,
        "seat_area": seat,
        "area_ars": org.area_ars,
        "valid_from": _fmt_date(org.valid_from),
        "valid_to": _fmt_date(org.valid_to),
    }


def _current_period(periods: list[PublishedOrganisationRow]) -> PublishedOrganisationRow:
    active = [p for p in periods if p.valid_to is None]
    if active:
        return max(active, key=lambda p: p.valid_from or date.min)
    return max(periods, key=lambda p: (p.valid_to or date.min, p.valid_from or date.min))


def _org_ref(org: PublishedOrganisationRow) -> dict[str, Any]:
    return {
        "key": org.key,
        "name": org.name,
        "kind": org.kind,
        "kind_label_de": org.kind_label_de,
        "kind_label_en": org.kind_label_en,
    }


def _relation_sides_for_key(
    key: str,
    relations: tuple[PublishedRelationRow, ...],
    current_by_key: dict[str, PublishedOrganisationRow],
) -> dict[str, list[dict[str, Any]]]:
    holds: list[dict[str, Any]] = []
    held_by: list[dict[str, Any]] = []
    successors: list[dict[str, Any]] = []
    predecessors: list[dict[str, Any]] = []

    def _entry(other_key: str, rel: PublishedRelationRow) -> dict[str, Any]:
        return {
            "other": _org_ref(current_by_key[other_key]),
            "kind": rel.kind,
            "share_pct": _fmt_decimal(rel.share_pct),
            "capital_eur": rel.capital_eur,
            "valid_from": _fmt_date(rel.valid_from),
            "valid_to": _fmt_date(rel.valid_to),
            "document_sha256": rel.document_sha256,
            "official_url": rel.official_url,
            "source_note": rel.source_note,
        }

    for rel in relations:
        if rel.holder_key == key and rel.held_key in current_by_key:
            target_list = successors if rel.kind == "successor" else holds
            target_list.append(_entry(rel.held_key, rel))
        if rel.held_key == key and rel.holder_key in current_by_key:
            target_list = predecessors if rel.kind == "successor" else held_by
            target_list.append(_entry(rel.holder_key, rel))

    return {
        "holds": holds,
        "held_by": held_by,
        "successors": successors,
        "predecessors": predecessors,
    }


def _check_dict(chk: PublishedCheckRow) -> dict[str, Any]:
    return {
        "check_group": chk.check_group,
        "overview": chk.overview,
        "check_kind": chk.check_kind,
        "subject": chk.subject,
        "fiscal_year": chk.fiscal_year,
        "printed_value": _fmt_decimal(chk.printed_value),
        "computed_value": _fmt_decimal(chk.computed_value),
        "tolerance": _fmt_decimal(chk.tolerance),
        "status": chk.status,
        "document_sha256": chk.document_sha256,
        "page": chk.page,
        "source_line": chk.source_line,
        "note": chk.note,
    }


def _source_dict(src: SourceRow) -> dict[str, Any]:
    return {
        "id": src.source_id,
        "title": src.title,
        "publisher": src.publisher,
        "address": src.address,
        "licence": src.licence,
    }


def _reading_dict(fact: PublishedFactRow) -> dict[str, Any]:
    return {
        "basis": fact.basis,
        "value": _fmt_decimal(fact.value) or "0",
        "unit": fact.unit,
        "precision_eur": fact.precision_eur,
        "overview": fact.overview,
        "printed_name": fact.printed_name,
        "document_year": fact.document_year,
        "document_kind": fact.document_kind,
        "document_title": fact.document_title,
        "official_url": fact.official_url,
        "document_sha256": fact.document_sha256,
        "page": fact.page,
        "source_line": fact.source_line,
        "selected": fact.selected,
        "basis_inferred": fact.basis_inferred,
        "footnote": fact.footnote,
        "note": fact.note,
    }


def _group_organisations(
    data: PublishedHoldingsRelease,
) -> tuple[dict[str, list[PublishedOrganisationRow]], dict[str, PublishedOrganisationRow]]:
    by_key: dict[str, list[PublishedOrganisationRow]] = defaultdict(list)
    for row in data.organisations:
        by_key[row.key].append(row)
    current_by_key = {k: _current_period(v) for k, v in by_key.items()}
    return by_key, current_by_key


def list_organisation_areas(
    source_data: PublishedHoldingsRelease | psycopg.Connection[Any],
    *,
    release: str = "latest",
) -> dict[str, Any]:
    """Answer ``listOrganisationAreas`` (``GET /v1/organisations``)."""
    data = resolve_published_release(source_data, PublishedHoldingsRelease, load_release, release)
    areas = _areas_in_release(data)
    return {
        "release": release_dict(data.release),
        "areas": [area_dict(ars, areas[ars]) for ars in sorted(areas)],
    }


def list_organisations(
    source_data: PublishedHoldingsRelease | psycopg.Connection[Any],
    ars: str,
    *,
    release: str = "latest",
) -> dict[str, Any]:
    """Answer ``listOrganisations`` (``GET /v1/organisations/{ars}``)."""
    data = resolve_published_release(source_data, PublishedHoldingsRelease, load_release, release)
    areas = _areas_in_release(data)
    if ars not in areas:
        raise ProblemError(
            code="unknown_area",
            title="Unknown area",
            detail=f"Release {data.release.label} holds no organisations for area {ars!r}.",
            allowed=sorted(areas),
        )

    by_key, current_by_key = _group_organisations(data)
    facts_by_org: dict[str, list[PublishedFactRow]] = defaultdict(list)
    for fact in data.facts:
        if fact.ars == ars:
            facts_by_org[fact.organisation_key].append(fact)

    organisations: list[dict[str, Any]] = []
    for key in sorted(by_key):
        periods = by_key[key]
        org_facts = facts_by_org.get(key, [])
        selected_facts = [f for f in org_facts if f.selected]
        years = sorted({f.fiscal_year for f in selected_facts})
        organisations.append(
            {
                "key": key,
                "current": _period_dict(current_by_key[key]),
                "periods": [_period_dict(p) for p in periods],
                "relations": _relation_sides_for_key(key, data.relations, current_by_key),
                "fact_count": len(selected_facts),
                "years": years,
            }
        )

    area_checks = [_check_dict(c) for c in data.checks if c.ars == ars]
    return {
        "release": release_dict(data.release),
        "area": area_dict(ars, areas[ars]),
        "organisations": organisations,
        "checks": area_checks,
        "sources": [_source_dict(s) for s in data.sources],
    }


def get_organisation(
    source_data: PublishedHoldingsRelease | psycopg.Connection[Any],
    ars: str,
    key: str,
    *,
    release: str = "latest",
) -> dict[str, Any]:
    """Answer ``getOrganisation`` (``GET /v1/organisations/{ars}/{key}``)."""
    data = resolve_published_release(source_data, PublishedHoldingsRelease, load_release, release)
    areas = _areas_in_release(data)
    if ars not in areas:
        raise ProblemError(
            code="unknown_area",
            title="Unknown area",
            detail=f"Release {data.release.label} holds no organisations for area {ars!r}.",
            allowed=sorted(areas),
        )

    by_key, current_by_key = _group_organisations(data)
    if key not in by_key:
        raise ProblemError(
            code="unknown_organisation",
            title="Unknown organisation",
            detail=f"Release {data.release.label} holds no organisation with key {key!r}.",
            allowed=sorted(by_key),
        )

    org_facts = [f for f in data.facts if f.ars == ars and f.organisation_key == key]
    slots: dict[tuple[int, str, str | None], list[PublishedFactRow]] = defaultdict(list)
    docs_by_sha: dict[str, dict[str, Any]] = {}
    for fact in org_facts:
        slots[(fact.fiscal_year, fact.metric, fact.holder_key)].append(fact)
        if fact.document_sha256 not in docs_by_sha:
            docs_by_sha[fact.document_sha256] = {
                "sha256": fact.document_sha256,
                "title": fact.document_title,
                "kind": fact.document_kind,
                "year": fact.document_year,
                "official_url": fact.official_url,
            }

    grouped: dict[tuple[int, str, str, str | None], list[PublishedFactRow]] = {}
    for (fy, metric, holder_key), slot_rows in slots.items():
        by_basis: dict[str, list[PublishedFactRow]] = defaultdict(list)
        for row in slot_rows:
            by_basis[row.basis].append(row)
        unstated_rows = by_basis.get("unstated", [])
        if unstated_rows and not any(r.selected for r in unstated_rows):
            # Beaten unstated readings stay readable alongside the winning explicit basis group.
            target_basis: str | None = None
            if any(not r.basis_inferred for r in by_basis.get("actual", ())):
                target_basis = "actual"
            elif any(not r.basis_inferred for r in by_basis.get("plan", ())):
                target_basis = "plan"
            elif "actual" in by_basis:
                target_basis = "actual"
            elif "plan" in by_basis:
                target_basis = "plan"
            if target_basis is not None:
                by_basis[target_basis].extend(unstated_rows)
                del by_basis["unstated"]
        for basis, members in by_basis.items():
            grouped[(fy, metric, basis, holder_key)] = members

    yearly_facts: list[dict[str, Any]] = []
    for (fy, metric, basis, holder_key), members in sorted(
        grouped.items(),
        key=lambda kv: (kv[0][0], kv[0][1], kv[0][2], kv[0][3] or ""),
    ):
        selected_rows = [m for m in members if m.selected]
        chosen = selected_rows[0] if selected_rows else members[-1]
        ordered_readings = sorted(
            members,
            key=lambda m: (
                not m.selected,
                -m.document_year,
                m.document_kind,
                m.overview,
                m.document_sha256,
            ),
        )
        yearly_facts.append(
            {
                "fiscal_year": fy,
                "metric": metric,
                "basis": basis,
                "basis_inferred": chosen.basis_inferred,
                "holder_key": holder_key,
                "value": _fmt_decimal(chosen.value) or "0",
                "unit": chosen.unit,
                "precision_eur": chosen.precision_eur,
                "conflict_status": chosen.conflict_status,
                "footnote": chosen.footnote,
                "note": chosen.note,
                "selected": _reading_dict(chosen),
                "readings": [_reading_dict(m) for m in ordered_readings],
            }
        )

    # Include conflict checks for this organisation plus sum checks from documents citing it
    org_printed_names = {f.printed_name for f in org_facts if f.printed_name}
    is_reporting_muni = current_by_key[key].area_ars == ars
    org_checks: list[dict[str, Any]] = []
    for chk in data.checks:
        if chk.ars != ars:
            continue
        if (
            chk.check_group == "conflict"
            and (chk.subject.startswith(f"{key}:") or chk.subject.startswith(f"{key}@"))
        ) or (
            chk.check_group == "sum"
            and (
                (is_reporting_muni and chk.overview == "nr17_total_debt")
                or any(chk.subject.startswith(f"{pname}:") for pname in org_printed_names)
            )
        ):
            org_checks.append(_check_dict(chk))

    documents = sorted(
        docs_by_sha.values(),
        key=lambda d: (int(d["year"]), str(d["kind"]), str(d["sha256"])),
    )

    return {
        "release": release_dict(data.release),
        "area": area_dict(ars, areas[ars]),
        "key": key,
        "current": _period_dict(current_by_key[key]),
        "periods": [_period_dict(p) for p in by_key[key]],
        "relations": _relation_sides_for_key(key, data.relations, current_by_key),
        "facts": yearly_facts,
        "checks": org_checks,
        "documents": documents,
        "sources": [_source_dict(s) for s in data.sources],
    }
