"""Contract tests for ``beteiligungen`` loader and release SQL, roles, checks and transfer.

Drives real :func:`beteiligungen.load.load_holdings_reading`,
:func:`beteiligungen.release.release`, :func:`beteiligungen.answers.load_release`,
and :func:`beteiligungen.freeze.freeze_release` against a lightweight in-memory
scripted psycopg harness so every SQL statement, role switch, NOT NULL column,
recomputed sum check and multi-municipality transfer runs without PostgreSQL.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast

import pytest
import yaml

from beteiligungen import load as bt_load
from beteiligungen import release as bt_release
from beteiligungen.answers import get_organisation, list_organisation_areas, list_organisations
from beteiligungen.freeze import freeze_release
from beteiligungen.instance import HoldingsSourceConfig, load_instance
from beteiligungen.load import load_holdings_reading
from beteiligungen.release import release
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from haushaltsrecht import profiles as hr_profiles
from malenter.holdings_reading import HoldingsFact, HoldingsReading, HoldingsSumCheck
from malenter.load import LoadError
from malenter.organisations import OrganisationError, load_organisations_config

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]
SPEC_TABLES_DIR = REPO_ROOT / "spec" / "tables"
SPEC_API_PATH = REPO_ROOT / "spec" / "api" / "beteiligungen.openapi.yaml"
MIGRATIONS_DIR = REPO_ROOT / "packages/malenter/src/malenter/migrations/versions"

_DECLARED_ROLES = frozenset(
    {"malenter_owner", "malenter_loader", "malenter_release", "malenter_api"}
)

_BAVARIA_PROFILE = replace(
    SCHLESWIG_HOLSTEIN,
    code="BY",
    name_de="Bayern",
    name_en="Bavaria",
    legal_basis="BayGO / KommHV-Doppik",
    organisation_kind_labels_de=MappingProxyType(
        {
            "municipality": "Gemeinde (BayGO)",
            "municipal_enterprise": "Eigenbetrieb (Art. 88 BayGO)",
            "public_institution": "Kommunalunternehmen (AöR nach Art. 89 BayGO)",
            "company": "Kapitalgesellschaft",
            "cooperative": "Genossenschaft",
            "special_purpose_association": "Zweckverband (KommZG)",
            "special_fund": "Sondervermögen",
        }
    ),
    organisation_kind_labels_en=MappingProxyType(
        {
            "municipality": "Municipality (BayGO)",
            "municipal_enterprise": "Municipal enterprise (Art. 88 BayGO)",
            "public_institution": "Public-law municipal institution (Art. 89 BayGO)",
            "company": "Company",
            "cooperative": "Cooperative",
            "special_purpose_association": "Special-purpose association (KommZG)",
            "special_fund": "Special fund",
        }
    ),
)

_TRANSFER_INSTANCE_TOML = """
state = "{state}"

[area]
ars = "991620000001"
name = "Nordhausen-Muster"
level = "municipality"

[project]
name = "Transfer Test Platform"

[datasets.beteiligungen]
title = "Beteiligungen Nordhausen-Muster"
description = "Transfer test holdings dataset."
licence = "CC-BY-4.0"
cadence = "yearly"
"""

_TRANSFER_ORGS_TOML = """
[[organisations]]
key = "stadt-nord"
kind = "municipality"
name = "Nordhausen-Muster"
purpose_de = "Musterkommune Nord."
purpose_en = "Invented municipality North."
seat_ars = "991620000001"
area_ars = "991620000001"

[[organisations]]
key = "stadt-sued"
kind = "municipality"
name = "Suedhausen-Muster"
purpose_de = "Musterkommune Süd."
purpose_en = "Invented municipality South."
seat_ars = "991620000002"
area_ars = "991620000002"

[[organisations]]
key = "verbundwerk-gmbh"
register_key = "Amtsgericht Musterstadt HRB 1001"
kind = "company"
name = "Verbundwerk Nord-Süd GmbH"
purpose_de = "Gemeinsame Energiegesellschaft."
purpose_en = "Joint energy utility."
seat_ars = "991620000001"
aliases = ["Verbundwerk GmbH"]

[[organisations]]
key = "stadtwerke-eb"
kind = "municipal_enterprise"
name = "Stadtwerke Nord Eigenbetrieb"
purpose_de = "Eigenbetrieb bis 2023."
purpose_en = "Municipal enterprise through 2023."
seat_ars = "991620000001"
valid_to = "2023-12-31"
aliases = ["Stadtwerke EB"]

[[organisations]]
key = "stadtwerke-aoer"
kind = "public_institution"
name = "Stadtwerke Nord AöR"
purpose_de = "Kommunalunternehmen ab 2024."
purpose_en = "Public-law institution from 2024."
seat_ars = "991620000001"
valid_from = "2024-01-01"
aliases = ["Stadtwerke AöR"]

[[organisations]]
key = "holding-gmbh"
kind = "company"
name = "Nord Holding GmbH"
purpose_de = "Holding."
purpose_en = "Holding company."

[[organisations]]
key = "tochter-gmbh"
kind = "company"
name = "Nord Netz GmbH"
purpose_de = "Tochter."
purpose_en = "Subsidiary."

[[organisations]]
key = "enkel-gmbh"
kind = "company"
name = "Nord Glasfaser GmbH"
purpose_de = "Enkelgesellschaft."
purpose_en = "Second-tier subsidiary."

[[relations]]
holder = "stadt-nord"
held = "verbundwerk-gmbh"
kind = "share"
share_pct = "60"
capital_eur = 600000

[[relations]]
holder = "stadt-sued"
held = "verbundwerk-gmbh"
kind = "share"
share_pct = "40"
capital_eur = 400000

[[relations]]
holder = "stadt-nord"
held = "stadtwerke-eb"
kind = "share"
share_pct = "100"
valid_to = "2023-12-31"

[[relations]]
holder = "stadtwerke-eb"
held = "stadtwerke-aoer"
kind = "successor"
valid_from = "2024-01-01"

[[relations]]
holder = "stadt-nord"
held = "stadtwerke-aoer"
kind = "share"
share_pct = "100"
valid_from = "2024-01-01"

[[relations]]
holder = "stadt-nord"
held = "holding-gmbh"
kind = "share"
share_pct = "100"

[[relations]]
holder = "holding-gmbh"
held = "tochter-gmbh"
kind = "share"
share_pct = "100"

[[relations]]
holder = "tochter-gmbh"
held = "enkel-gmbh"
kind = "share"
share_pct = "75"
"""


def _parse_insert_columns(sql: str) -> tuple[str, list[str]]:
    match = re.search(
        r"INSERT\s+INTO\s+([a-z0-9_.]+)\s*\(([^)]+)\)",
        sql,
        flags=re.IGNORECASE | re.DOTALL,
    )
    assert match is not None, f"Could not parse INSERT SQL: {sql}"
    table = match.group(1).lower()
    cols = [col.strip().lower() for col in match.group(2).split(",")]
    return table, cols


def _required_not_null_columns(table_name: str) -> set[str]:
    spec = yaml.safe_load((SPEC_TABLES_DIR / f"{table_name}.yaml").read_text(encoding="utf-8"))
    mig_sql = (MIGRATIONS_DIR / "0033_add_organisations_and_holdings.py").read_text(
        encoding="utf-8"
    )
    default_cols = set(
        re.findall(r"^\s+([a-z_][a-z0-9_]*)\s+[^,\n]*\bDEFAULT\b", mig_sql, flags=re.MULTILINE)
    )
    required: set[str] = set()
    for col in spec["columns"]:
        if col["name"] == "id" or col["type"] == "serial":
            continue
        if col.get("nullable") is True:
            continue
        if col["name"] in default_cols:
            continue
        required.add(col["name"])
    return required


class _InMemoryHoldingsDB:
    """Minimal stateful in-memory database emulating ``core.*``, ``beteiligungen.*`` and ``published.*``."""

    def __init__(self) -> None:
        self.roles_executed: list[str] = []
        self.executed_sql: list[tuple[str, Any]] = []
        self.inserts: list[tuple[str, list[str], list[tuple[Any, ...]]]] = []

        self.areas: dict[int, dict[str, Any]] = {}
        self.sources: dict[str, dict[str, Any]] = {}
        self.documents: dict[int, dict[str, Any]] = {}
        self.organisations: dict[int, dict[str, Any]] = {}
        self.relations: dict[int, dict[str, Any]] = {}
        self.holding_facts: dict[int, dict[str, Any]] = {}
        self.sum_checks: dict[int, dict[str, Any]] = {}

        self.core_releases: dict[int, dict[str, Any]] = {}
        self.published_releases: dict[int, dict[str, Any]] = {}
        self.published_sources: list[tuple[Any, ...]] = []
        self.published_orgs: list[tuple[Any, ...]] = []
        self.published_rels: list[tuple[Any, ...]] = []
        self.published_facts: list[tuple[Any, ...]] = []
        self.published_checks: list[tuple[Any, ...]] = []

        self._seq = 1
        self.dataset_licences: dict[str, str] = {"beteiligungen": "CC-BY-4.0"}

    def _next_id(self) -> int:
        val = self._seq
        self._seq += 1
        return val

    def seed_preexisting_document_without_source_date(
        self,
        *,
        source_id: str,
        kind: str,
        title: str,
        official_url: str,
        filename: str,
        sha256: str,
        file_bytes: int,
    ) -> int:
        """Simulate a PDF already loaded by ``haushalt load`` with ``source_date = NULL``."""
        self.sources.setdefault(
            source_id,
            {
                "id": source_id,
                "title": "Budget Documents",
                "publisher": "Municipality",
                "address": official_url,
                "licence": "CC-BY-4.0",
                "terms": None,
            },
        )
        doc_id = self._next_id()
        self.documents[doc_id] = {
            "id": doc_id,
            "source_id": source_id,
            "kind": kind,
            "title": title,
            "official_url": official_url,
            "filename": filename,
            "sha256": sha256,
            "bytes": file_bytes,
            "pages": 50,
            "fetched_at": datetime(2026, 12, 16, tzinfo=UTC),
            "source_date": None,
            "source_lines": None,
        }
        return doc_id

    def seed_extra_organisation(self, *, key: str, name: str) -> int:
        oid = self._next_id()
        self.organisations[oid] = {
            "id": oid,
            "key": key,
            "register_key": None,
            "kind": "company",
            "name": name,
            "purpose_de": "Fremde Organisation.",
            "purpose_en": "Unrelated organisation.",
            "seat_area_id": None,
            "area_id": None,
            "valid_from": None,
            "valid_to": None,
        }
        return oid

    def connection(self) -> Any:
        return cast(Any, _FakeConnection(self))


class _FakeResult:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)


class _FakeTransaction:
    def __enter__(self) -> _FakeTransaction:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None


class _FakeCursor:
    def __init__(self, db: _InMemoryHoldingsDB) -> None:
        self._db = db

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def execute(self, query: str, params: Sequence[Any] | None = None) -> _FakeResult:
        sql = " ".join(query.split())
        self._db.executed_sql.append((sql, params))
        low = sql.lower()
        p = tuple(params) if params is not None else ()

        if low.startswith("set local role "):
            role = sql.split()[-1]
            self._db.roles_executed.append(role)
            if role not in _DECLARED_ROLES:
                msg = f'role "{role}" does not exist'
                raise RuntimeError(msg)
            return _FakeResult([])

        if low.startswith("select pg_advisory_xact_lock"):
            return _FakeResult([])

        if "from core.area" in low and "where key_scheme = %s and key = %s" in low:
            scheme, key = p[0], p[1]
            matches = [
                (
                    a["id"],
                    a["level"],
                    a["key_scheme"],
                    a["key"],
                    a["ars"],
                    a["name"],
                    a["valid_from"],
                    a["valid_to"],
                )
                for a in self._db.areas.values()
                if a["key_scheme"] == scheme and a["key"] == key
            ]
            return _FakeResult(matches)

        if "from core.area" in low and "where ars = %s" in low:
            ars = p[0]
            matches = [a for a in self._db.areas.values() if a["ars"] == ars]
            if "select id " in low or low.startswith("select id from"):
                return _FakeResult([(a["id"],) for a in matches])
            if "select name " in low or low.startswith("select name from"):
                return _FakeResult([(a["name"],) for a in matches])
            return _FakeResult([(a["id"],) for a in matches])

        if low.startswith("insert into core.area "):
            aid = self._db._next_id()
            self._db.areas[aid] = {
                "id": aid,
                "level": p[0],
                "key_scheme": p[1],
                "key": p[2],
                "ars": p[3],
                "name": p[4],
                "valid_from": None,
                "valid_to": None,
            }
            return _FakeResult([(aid,)])

        if low.startswith("insert into core.source"):
            self._db.sources[str(p[0])] = {
                "id": str(p[0]),
                "title": p[1],
                "publisher": p[2],
                "address": p[3],
                "licence": p[4],
                "terms": p[5],
            }
            return _FakeResult([])

        if "from core.document" in low and "where sha256 = %s" in low:
            sha = p[0]
            for d in self._db.documents.values():
                if d["sha256"] == sha:
                    return _FakeResult([(d["id"], d["title"], d["official_url"])])
            return _FakeResult([])

        if low.startswith("insert into core.document"):
            table, cols = _parse_insert_columns(sql)
            self._db.inserts.append((table, cols, [p]))
            did = self._db._next_id()
            rec = dict(zip(cols, p, strict=True))
            rec["id"] = did
            self._db.documents[did] = rec
            return _FakeResult([(did,)])

        if (
            "from core.organisation " in low
            and "where key = %s" in low
            and "valid_from is not distinct from" in low
        ):
            key, vf = p[0], p[1]
            for o in self._db.organisations.values():
                if o["key"] == key and o["valid_from"] == vf:
                    return _FakeResult(
                        [
                            (
                                o["id"],
                                o["register_key"],
                                o["kind"],
                                o["name"],
                                o["purpose_de"],
                                o["purpose_en"],
                                o["seat_area_id"],
                                o["area_id"],
                                o["valid_to"],
                            )
                        ]
                    )
            return _FakeResult([])

        if (
            "from core.organisation " in low
            and "where key = %s" in low
            and "valid_from is distinct from" in low
        ):
            return _FakeResult([])

        if low.startswith("insert into core.organisation "):
            table, cols = _parse_insert_columns(sql)
            self._db.inserts.append((table, cols, [p]))
            oid = self._db._next_id()
            rec = dict(zip(cols, p, strict=True))
            rec["id"] = oid
            self._db.organisations[oid] = rec
            return _FakeResult([(oid,)])

        if low.startswith("update core.organisation set "):
            oid = int(p[-1])
            rec = self._db.organisations[oid]
            (
                rec["register_key"],
                rec["kind"],
                rec["name"],
                rec["purpose_de"],
                rec["purpose_en"],
                rec["seat_area_id"],
                rec["area_id"],
                rec["valid_to"],
            ) = p[:-1]
            return _FakeResult([])

        if "from core.organisation where id in" in low:
            want = set(p)
            return _FakeResult(
                [(o["id"], o["key"]) for o in self._db.organisations.values() if o["id"] in want]
            )

        if "from core.organisation_relation" in low and "valid_from is not distinct from" in low:
            holder_id, held_id, kind, vf = p[0], p[1], p[2], p[3]
            for r in self._db.relations.values():
                if (
                    r["holder_id"] == holder_id
                    and r["held_id"] == held_id
                    and r["kind"] == kind
                    and r["valid_from"] == vf
                ):
                    return _FakeResult(
                        [
                            (
                                r["id"],
                                r["share_pct"],
                                r["capital_eur"],
                                r["valid_to"],
                                r["document_id"],
                                r["source_note"],
                            )
                        ]
                    )
            return _FakeResult([])

        if "from core.organisation_relation" in low and "valid_from is distinct from" in low:
            return _FakeResult([])

        if "from core.organisation_relation r" in low and "r.held_id = %s" in low:
            held_id = p[0]
            exclude_id = p[1] if "r.id <> %s" in low and len(p) > 1 else None
            out = []
            for r in self._db.relations.values():
                if exclude_id is not None and r["id"] == exclude_id:
                    continue
                if r["held_id"] == held_id and r["kind"] == "share" and r["share_pct"] is not None:
                    holder = self._db.organisations[r["holder_id"]]
                    out.append(
                        (
                            r["holder_id"],
                            holder["key"],
                            r["share_pct"],
                            r["valid_from"],
                            r["valid_to"],
                        )
                    )
            return _FakeResult(out)

        if low.startswith("update core.organisation_relation set "):
            rid = int(p[-1])
            rec = self._db.relations[rid]
            (
                rec["share_pct"],
                rec["capital_eur"],
                rec["valid_to"],
                rec["document_id"],
                rec["source_note"],
            ) = p[:-1]
            return _FakeResult([])

        if low.startswith("insert into core.organisation_relation "):
            table, cols = _parse_insert_columns(sql)
            self._db.inserts.append((table, cols, [p]))
            rid = self._db._next_id()
            rec = dict(zip(cols, p, strict=True))
            rec["id"] = rid
            self._db.relations[rid] = rec
            return _FakeResult([(rid,)])

        if (
            "from core.organisation" in low
            and "where key = any(%s)" in low
            and "select key, valid_from" in low
        ):
            wanted = set(p[0])
            rows = [
                (o["key"], o["valid_from"], o["valid_to"], o["id"])
                for o in self._db.organisations.values()
                if o["key"] in wanted
            ]
            rows.sort(key=lambda r: (r[0], r[1] is not None, r[1] or date.min, r[3]))
            return _FakeResult(rows)

        if "select count(*) from beteiligungen.holding_fact" in low:
            doc_id = p[0]
            cnt = sum(1 for f in self._db.holding_facts.values() if f["document_id"] == doc_id)
            return _FakeResult([(cnt,)])

        if low.startswith("delete from beteiligungen.holding_fact"):
            doc_id = p[0]
            self._db.holding_facts = {
                k: v for k, v in self._db.holding_facts.items() if v["document_id"] != doc_id
            }
            return _FakeResult([])

        if low.startswith("delete from beteiligungen.sum_check"):
            doc_id = p[0]
            self._db.sum_checks = {
                k: v for k, v in self._db.sum_checks.items() if v["document_id"] != doc_id
            }
            return _FakeResult([])

        # Release queries
        if "from core.dataset" in low:
            ds_id = p[0]
            lic = self._db.dataset_licences.get(ds_id)
            return _FakeResult([(lic,)] if lic is not None else [])

        if "from core.release" in low and "label like %s" in low:
            ds_id = p[0]
            return _FakeResult(
                [(r["label"],) for r in self._db.core_releases.values() if r["dataset_id"] == ds_id]
            )

        if low.startswith("insert into core.release"):
            rid = self._db._next_id()
            self._db.core_releases[rid] = {
                "id": rid,
                "dataset_id": p[0],
                "label": p[1],
                "released_at": p[2],
                "released_by": p[3],
                "note": p[4],
            }
            return _FakeResult([(rid,)])

        if low.startswith("insert into published.release"):
            self._db.published_releases[int(p[0])] = {
                "release_id": int(p[0]),
                "dataset_id": p[1],
                "label": p[2],
                "released_at": p[3],
                "licence": p[4],
                "ars": p[5],
                "area_name": p[6],
                "note": p[7] if len(p) > 7 else None,
            }
            return _FakeResult([])

        if "from core.organisation o" in low:
            allowed_keys = set(p[0]) if p else None
            rows = []
            for o in self._db.organisations.values():
                if allowed_keys is not None and o["key"] not in allowed_keys:
                    continue
                sa = self._db.areas.get(o["seat_area_id"]) if o["seat_area_id"] else None
                ma = self._db.areas.get(o["area_id"]) if o["area_id"] else None
                rows.append(
                    (
                        o["key"],
                        o["register_key"],
                        o["kind"],
                        o["name"],
                        o["purpose_de"],
                        o["purpose_en"],
                        sa["key_scheme"] if sa else None,
                        sa["key"] if sa else None,
                        sa["name"] if sa else None,
                        ma["ars"] if ma else None,
                        o["valid_from"],
                        o["valid_to"],
                    )
                )
            rows.sort(key=lambda r: (r[0], r[10] is not None, r[10] or date.min))
            return _FakeResult(rows)

        if "from core.organisation_relation r" in low and "join core.organisation ho" in low:
            allowed_keys = set(p[0]) if p else None
            rows = []
            for r in self._db.relations.values():
                ho = self._db.organisations[r["holder_id"]]
                he = self._db.organisations[r["held_id"]]
                if allowed_keys is not None and (
                    ho["key"] not in allowed_keys or he["key"] not in allowed_keys
                ):
                    continue
                doc = self._db.documents.get(r["document_id"]) if r["document_id"] else None
                rows.append(
                    (
                        ho["key"],
                        he["key"],
                        r["kind"],
                        r["share_pct"],
                        r["capital_eur"],
                        r["valid_from"],
                        r["valid_to"],
                        doc["sha256"] if doc else None,
                        doc["official_url"] if doc else None,
                        r["source_note"],
                    )
                )
            return _FakeResult(rows)

        if "from beteiligungen.holding_fact f" in low:
            ars = p[0]
            uses_source_date = "extract(year from d.source_date)" in low
            rows = []
            for f in self._db.holding_facts.values():
                a = self._db.areas[f["area_id"]]
                if a["ars"] != ars:
                    continue
                o = self._db.organisations[f["organisation_id"]]
                ho = (
                    self._db.organisations[f["holder_organisation_id"]]
                    if f["holder_organisation_id"]
                    else None
                )
                d = self._db.documents[f["document_id"]]
                src_id = f.get("source_id") or d["source_id"]
                s = self._db.sources[src_id]
                doc_year = (
                    d["source_date"].year
                    if (uses_source_date and d["source_date"] is not None)
                    else None
                    if uses_source_date
                    else f.get("document_year")
                )
                doc_kind = d["kind"] if uses_source_date else f.get("document_kind")
                rows.append(
                    (
                        f["id"],
                        a["ars"],
                        a["name"],
                        o["key"],
                        ho["key"] if ho else None,
                        f["fiscal_year"],
                        f["metric"],
                        f["basis"],
                        f["value"],
                        f["unit"],
                        f["precision_eur"],
                        f["overview"],
                        f["printed_name"],
                        doc_year,
                        doc_kind,
                        d["title"],
                        d["official_url"],
                        d["sha256"],
                        f["page"],
                        f["source_line"],
                        s["id"],
                        s["title"],
                        s["publisher"],
                        s["address"],
                        s["licence"],
                    )
                )
            return _FakeResult(rows)

        if "from beteiligungen.sum_check c" in low:
            ars = p[0]
            rows = []
            for c in self._db.sum_checks.values():
                a = self._db.areas[c["area_id"]]
                if a["ars"] != ars:
                    continue
                d = self._db.documents[c["document_id"]]
                rows.append(
                    (
                        a["ars"],
                        c["overview"],
                        c["check_kind"],
                        c["subject"],
                        c["fiscal_year"],
                        c["printed_value"],
                        c["computed_value"],
                        c["tolerance"],
                        c["status"],
                        d["sha256"],
                        c["page"],
                        c["source_line"],
                        c["note"],
                    )
                )
            return _FakeResult(rows)

        if "from published.release" in low:
            ds_id = p[0]
            matches = [r for r in self._db.published_releases.values() if r["dataset_id"] == ds_id]
            if "label = %s" in low:
                matches = [r for r in matches if r["label"] == p[1]]
            return _FakeResult(
                [
                    (
                        r["release_id"],
                        r["dataset_id"],
                        r["label"],
                        r["released_at"],
                        r["licence"],
                        r["ars"],
                        r["area_name"],
                        r["note"],
                    )
                    for r in matches
                ]
            )

        if "from published.source" in low:
            rid = int(p[0])
            return _FakeResult(
                [row[1:] for row in self._db.published_sources if int(row[0]) == rid]
            )

        if "from published.organisation" in low and "organisation_relation" not in low:
            rid = int(p[0])
            return _FakeResult([row[1:] for row in self._db.published_orgs if int(row[0]) == rid])

        if "from published.organisation_relation" in low:
            rid = int(p[0])
            return _FakeResult([row[1:] for row in self._db.published_rels if int(row[0]) == rid])

        if "from published.beteiligungen_fact" in low:
            rid = int(p[0])
            return _FakeResult([row[1:] for row in self._db.published_facts if int(row[0]) == rid])

        if "from published.beteiligungen_check" in low:
            rid = int(p[0])
            return _FakeResult([row[1:] for row in self._db.published_checks if int(row[0]) == rid])

        msg = f"Unhandled SQL in in-memory harness: {sql}"
        raise AssertionError(msg)

    def executemany(self, query: str, param_seq: Iterable[Sequence[Any]]) -> None:
        sql = " ".join(query.split())
        rows = [tuple(row) for row in param_seq]
        table, cols = _parse_insert_columns(sql)
        self._db.inserts.append((table, cols, rows))

        if table == "beteiligungen.holding_fact":
            required = _required_not_null_columns("beteiligungen.holding_fact")
            missing = required - set(cols)
            if missing:
                msg = f"NOT NULL violation on beteiligungen.holding_fact: missing {sorted(missing)}"
                raise RuntimeError(msg)
            for row in rows:
                rec = dict(zip(cols, row, strict=True))
                fid = self._db._next_id()
                rec["id"] = fid
                self._db.holding_facts[fid] = rec
            return

        if table == "beteiligungen.sum_check":
            required = _required_not_null_columns("beteiligungen.sum_check")
            missing = required - set(cols)
            if missing:
                msg = f"NOT NULL violation on beteiligungen.sum_check: missing {sorted(missing)}"
                raise RuntimeError(msg)
            for row in rows:
                rec = dict(zip(cols, row, strict=True))
                cid = self._db._next_id()
                rec["id"] = cid
                self._db.sum_checks[cid] = rec
            return

        if table == "published.source":
            self._db.published_sources.extend(rows)
            return
        if table == "published.organisation":
            self._db.published_orgs.extend(rows)
            return
        if table == "published.organisation_relation":
            self._db.published_rels.extend(rows)
            return
        if table == "published.beteiligungen_fact":
            self._db.published_facts.extend(rows)
            return
        if table == "published.beteiligungen_check":
            self._db.published_checks.extend(rows)
            return

        msg = f"Unhandled executemany target {table!r}"
        raise AssertionError(msg)


class _FakeConnection:
    def __init__(self, db: _InMemoryHoldingsDB) -> None:
        self._db = db

    def transaction(self) -> _FakeTransaction:
        return _FakeTransaction()

    def cursor(self) -> Any:
        return cast(Any, _FakeCursor(self._db))


def _setup_transfer_instance(
    tmp_path: Path, *, state: str = "SH", orgs_toml: str = _TRANSFER_ORGS_TOML
) -> tuple[Any, Any, HoldingsSourceConfig]:
    inst_dir = tmp_path / "instance"
    inst_dir.mkdir(exist_ok=True)
    (inst_dir / "instance.toml").write_text(
        _TRANSFER_INSTANCE_TOML.format(state=state), encoding="utf-8"
    )
    (inst_dir / "organisations.toml").write_text(orgs_toml, encoding="utf-8")
    instance = load_instance(inst_dir)
    org_config = load_organisations_config(inst_dir / "organisations.toml")
    source = HoldingsSourceConfig(
        id="nord_holdings",
        title="Beteiligungsübersichten Nordhausen-Muster",
        publisher="Stadt Nordhausen-Muster",
        address="https://nord.example.invalid/finanzen",
        licence="CC-BY-4.0",
        terms=None,
        reader="budget_pdf.holdings",
        reader_target="budget_pdf.holdings:read_holdings_overviews",
        documents_by_filename={},
    )
    return instance, org_config, source


def test_h1_loader_uses_declared_database_roles() -> None:
    """HIGH-1: every SET LOCAL ROLE in beteiligungen must match a role created by migrations."""
    # Parse all roles created by migrations
    migration_sql = "\n".join(
        p.read_text(encoding="utf-8") for p in sorted(MIGRATIONS_DIR.glob("*.py"))
    )
    created_roles = set(re.findall(r"CREATE ROLE\s+([a-z_]+)", migration_sql))
    assert "malenter_loader" in created_roles

    src_dir = REPO_ROOT / "packages/beteiligungen/src/beteiligungen"
    found_roles: set[str] = set()
    for py_file in sorted(src_dir.glob("*.py")):
        found_roles.update(re.findall(r"SET LOCAL ROLE\s+([a-z_]+)", py_file.read_text("utf-8")))
    assert found_roles, "expected SET LOCAL ROLE statements in beteiligungen"
    unknown = found_roles - created_roles
    assert unknown == set(), f"undeclared database role(s) used: {sorted(unknown)}"


def test_h2_loader_inserts_supply_all_required_not_null_columns(tmp_path: Path) -> None:
    """HIGH-2: loader INSERTs into beteiligungen.holding_fact and sum_check supply every NOT NULL column."""
    instance, org_config, source = _setup_transfer_instance(tmp_path)
    db = _InMemoryHoldingsDB()
    reading = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=40,
        facts=(
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="capital",
                basis="plan",
                value=Decimal("1000000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr13_overview",
                page=20,
            ),
        ),
        sum_checks=(
            HoldingsSumCheck(
                overview="nr13_overview",
                check_kind="share_capital",
                subject="Verbundwerk GmbH:2025",
                fiscal_year=2025,
                printed_value=Decimal("60"),
                computed_value=Decimal("60"),
                tolerance=Decimal("0.01"),
                status="exact",
                page=20,
            ),
        ),
    )

    load_holdings_reading(
        db.connection(),
        instance=instance,
        org_config=org_config,
        source=source,
        reading=reading,
        filename="plan_2025.pdf",
        sha256="1" * 64,
        file_bytes=2048,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )
    inserted_tables = {table for table, _cols, _rows in db.inserts}
    assert "beteiligungen.holding_fact" in inserted_tables
    assert "beteiligungen.sum_check" in inserted_tables


def test_h3_release_reads_document_year_and_kind_from_holding_fact_not_source_date(
    tmp_path: Path,
) -> None:
    """HIGH-3: release works when core.document was pre-loaded by haushalt with source_date=NULL."""
    instance, org_config, source = _setup_transfer_instance(tmp_path)
    db = _InMemoryHoldingsDB()
    sha = "a" * 64
    # Pre-seed the document as haushalt load does: source_date is NULL, different source_id!
    db.seed_preexisting_document_without_source_date(
        source_id="nord_budget_docs",
        kind="budget_plan",
        title="Haushaltsplan 2025",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        filename="plan_2025.pdf",
        sha256=sha,
        file_bytes=2048,
    )
    reading = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=40,
        facts=(
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="capital",
                basis="plan",
                value=Decimal("1000000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr13_overview",
                page=20,
            ),
        ),
    )

    load_holdings_reading(
        db.connection(),
        instance=instance,
        org_config=org_config,
        source=source,
        reading=reading,
        filename="plan_2025.pdf",
        sha256=sha,
        file_bytes=2048,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )
    assert "source_date" not in bt_release._SELECT_LOADED_FACTS_SQL.lower()
    rel = release(
        db.connection(),
        instance,
        released_by="tester",
        out_dir=tmp_path / "rel",
        released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
    )
    assert rel.facts == 1
    assert db.published_facts[0][13] == 2025
    assert db.published_facts[0][14] == "budget_plan"


def test_m1_release_filters_organisations_to_instance_config(tmp_path: Path) -> None:
    """MED-1: release publishes only organisations declared by this instance's organisations.toml."""
    instance, org_config, source = _setup_transfer_instance(tmp_path)
    db = _InMemoryHoldingsDB()
    # Unrelated or removed organisation sitting in core.organisation must not leak into release
    db.seed_extra_organisation(key="removed-or-foreign-gmbh", name="Fremde Firma GmbH")

    reading = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=40,
        facts=(
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="capital",
                basis="plan",
                value=Decimal("1000000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr13_overview",
                page=20,
            ),
        ),
    )
    load_holdings_reading(
        db.connection(),
        instance=instance,
        org_config=org_config,
        source=source,
        reading=reading,
        filename="plan_2025.pdf",
        sha256="b" * 64,
        file_bytes=2048,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )
    rel = release(
        db.connection(),
        instance,
        released_by="tester",
        out_dir=tmp_path / "rel",
        released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
    )
    published_keys = {row[1] for row in db.published_orgs}
    assert "removed-or-foreign-gmbh" not in published_keys
    assert rel.organisations == len(org_config.organisations)


def test_m1_migration_grants_update_on_core_organisations_to_loader() -> None:
    """MED-1: migration 0033 grants INSERT, UPDATE (no DELETE) on core.organisation* to malenter_loader."""
    mig = (MIGRATIONS_DIR / "0033_add_organisations_and_holdings.py").read_text(encoding="utf-8")
    assert "GRANT SELECT, INSERT, UPDATE ON TABLE core.organisation TO malenter_loader" in mig
    assert (
        "GRANT SELECT, INSERT, UPDATE ON TABLE core.organisation_relation TO malenter_loader" in mig
    )
    assert "DELETE ON TABLE core.organisation " not in mig
    assert "DELETE ON TABLE core.organisation_relation " not in mig


def test_m1_reloading_updated_organisations_config_updates_existing_rows(tmp_path: Path) -> None:
    """MED-1: setting valid_to, adding register_key, or updating share_pct succeeds on reload."""
    instance, org_config, source = _setup_transfer_instance(tmp_path)
    db = _InMemoryHoldingsDB()
    conn = db.connection()
    reading = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=40,
        facts=(
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="capital",
                basis="plan",
                value=Decimal("1000000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr13_overview",
                page=20,
            ),
        ),
    )

    load_holdings_reading(
        conn,
        instance=instance,
        org_config=org_config,
        source=source,
        reading=reading,
        filename="plan_2025.pdf",
        sha256="c" * 64,
        file_bytes=2048,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )

    # Now edit organisations.toml: add valid_to + register_key on holding-gmbh,
    # and adjust verbundwerk shares from 60/40 to 55/45 (still summing to 100%).
    updated_toml = (
        _TRANSFER_ORGS_TOML.replace(
            'key = "holding-gmbh"\nkind = "company"',
            'key = "holding-gmbh"\nregister_key = "Amtsgericht Musterstadt HRB 9999"\nkind = "company"\nvalid_to = "2026-12-31"',
        )
        .replace('share_pct = "60"', 'share_pct = "55"')
        .replace('share_pct = "40"', 'share_pct = "45"')
    )
    instance2, org_config2, source2 = _setup_transfer_instance(tmp_path, orgs_toml=updated_toml)
    load_holdings_reading(
        conn,
        instance=instance2,
        org_config=org_config2,
        source=source2,
        reading=reading,
        filename="plan_2025.pdf",
        sha256="c" * 64,
        file_bytes=2048,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )
    holding_rows = [o for o in db.organisations.values() if o["key"] == "holding-gmbh"]
    assert len(holding_rows) == 1
    assert holding_rows[0]["register_key"] == "Amtsgericht Musterstadt HRB 9999"
    assert holding_rows[0]["valid_to"] == date(2026, 12, 31)

    verbund_id = next(o["id"] for o in db.organisations.values() if o["key"] == "verbundwerk-gmbh")
    shares = sorted(
        Decimal(str(r["share_pct"]))
        for r in db.relations.values()
        if r["held_id"] == verbund_id and r["kind"] == "share"
    )
    assert shares == [Decimal("45"), Decimal("55")]

    # Updating a single share in isolation so the DB total exceeds 100% must still fail!
    from malenter.organisations import store_organisation_relation

    nord_id = next(o["id"] for o in db.organisations.values() if o["key"] == "stadt-nord")
    with pytest.raises(OrganisationError, match=r"above 100%"), conn.cursor() as cur:
        store_organisation_relation(
            cur,
            holder_id=nord_id,
            held_id=verbund_id,
            kind="share",
            share_pct=Decimal("70"),
        )


def test_m2_transfer_end_to_end_through_loader_release_and_freeze(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MED-2 / Req 3 & 8: transfer test runs through load_holdings_reading -> release -> answers -> freeze under state BY."""
    monkeypatch.setattr(
        hr_profiles,
        "STATE_PROFILES",
        MappingProxyType({**hr_profiles.STATE_PROFILES, "BY": _BAVARIA_PROFILE}),
    )
    instance, org_config, source = _setup_transfer_instance(tmp_path, state="BY")
    db = _InMemoryHoldingsDB()
    conn = db.connection()

    plan_reading = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=50,
        facts=(
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2023,
                metric="result",
                basis="actual",
                value=Decimal("120000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr13_overview",
                page=30,
            ),
            HoldingsFact(
                printed_name="Nord Glasfaser GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="investments",
                basis="plan",
                value=Decimal("300000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr16_investments",
                page=32,
            ),
        ),
    )
    accounts_reading = HoldingsReading(
        document_kind="annual_accounts",
        document_year=2024,
        pages=40,
        facts=(
            HoldingsFact(
                printed_name="Verbundwerk Nord-Süd GmbH",
                section="III. Gesellschaften",
                fiscal_year=2023,
                metric="result",
                basis="actual",
                value=Decimal("135000"),
                unit="EUR",
                precision_eur=1000,
                overview="annex44_overview",
                page=28,
            ),
        ),
    )

    load_holdings_reading(
        conn,
        instance=instance,
        org_config=org_config,
        source=source,
        reading=plan_reading,
        filename="plan_2025.pdf",
        sha256="1" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )
    load_holdings_reading(
        conn,
        instance=instance,
        org_config=org_config,
        source=source,
        reading=accounts_reading,
        filename="ja_2024.pdf",
        sha256="2" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/ja_2024.pdf",
        document_title="Jahresabschluss 2024",
    )

    rel = release(
        conn,
        instance,
        released_by="transfer-runner",
        out_dir=tmp_path / "releases",
        released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
    )
    assert rel.organisations == 8
    assert rel.relations == 8
    assert rel.facts == 3
    assert rel.checks == 1

    areas = list_organisation_areas(conn, release=rel.label)
    assert [a["ars"] for a in areas["areas"]] == ["991620000001"]
    org_list = list_organisations(conn, "991620000001", release=rel.label)
    assert len(org_list["organisations"]) == 8
    verbund = get_organisation(conn, "991620000001", "verbundwerk-gmbh", release=rel.label)
    assert len(verbund["relations"]["held_by"]) == 2
    assert verbund["facts"][0]["conflict_status"] == "differs"
    assert verbund["facts"][0]["value"] == "135000"
    assert len(verbund["facts"][0]["readings"]) == 2
    # Req 3: Bavaria state profile resolved by release() from instance.state = "BY"
    aoer = get_organisation(conn, "991620000001", "stadtwerke-aoer", release=rel.label)
    assert aoer["current"]["kind"] == "public_institution"
    assert aoer["current"]["kind_label_de"] == "Kommunalunternehmen (AöR nach Art. 89 BayGO)"
    assert aoer["current"]["kind_label_en"] == "Public-law municipal institution (Art. 89 BayGO)"

    written = freeze_release(
        conn,
        tmp_path / "api",
        release=rel.label,
        spec_path=SPEC_API_PATH,
    )
    assert len(written) == 10


def test_m3_release_recomputes_sum_check_status_and_overrides_inconsistent_reader_verdict(
    tmp_path: Path,
) -> None:
    """MED-3: release recomputes printed-sum check verdicts and never blindly trusts reader status."""
    instance, org_config, source = _setup_transfer_instance(tmp_path)
    db = _InMemoryHoldingsDB()
    conn = db.connection()

    reading = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=40,
        facts=(
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="capital",
                basis="plan",
                value=Decimal("1000000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr13_overview",
                page=31,
            ),
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="share_pct",
                basis="plan",
                value=Decimal("60"),
                unit="percent",
                precision_eur=None,
                overview="nr13_overview",
                page=31,
                holder_specific=True,
            ),
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="holder_capital",
                basis="plan",
                value=Decimal("500000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr13_overview",
                page=31,
                holder_specific=True,
            ),
            HoldingsFact(
                printed_name="",
                section=None,
                fiscal_year=2025,
                metric="total_debt_i",
                basis="plan",
                value=Decimal("4000000"),
                unit="EUR",
                precision_eur=10_000,
                overview="nr17_total_debt",
                page=33,
                is_municipality_total=True,
            ),
        ),
        sum_checks=(
            # Tampered reader check 1: printed != computed with tolerance 0, yet claims "exact"
            HoldingsSumCheck(
                overview="nr17_total_debt",
                check_kind="total_debt_i",
                subject="total_debt_i:2025",
                fiscal_year=2025,
                printed_value=Decimal("4000000"),
                computed_value=Decimal("9000000"),
                tolerance=Decimal("0"),
                status="exact",
                page=33,
            ),
            # Tampered reader check 2: share_capital claims computed_value == 60% == printed_value
            # ("exact"), but loaded facts are holder_capital=500_000 / capital=1_000_000 = 50.0000%!
            HoldingsSumCheck(
                overview="nr13_overview",
                check_kind="share_capital",
                subject="Verbundwerk GmbH:2025",
                fiscal_year=2025,
                printed_value=Decimal("60"),
                computed_value=Decimal("60"),
                tolerance=Decimal("0.05"),
                status="exact",
                page=31,
            ),
        ),
    )

    load_holdings_reading(
        conn,
        instance=instance,
        org_config=org_config,
        source=source,
        reading=reading,
        filename="plan_2025.pdf",
        sha256="3" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )
    release(
        conn,
        instance,
        released_by="tester",
        out_dir=tmp_path / "rel",
        released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
    )
    sum_checks = {row[4]: row for row in db.published_checks if row[2] == "sum"}
    assert len(sum_checks) == 2
    assert sum_checks["total_debt_i"][10] == "failed"
    assert sum_checks["share_capital"][8] == Decimal("50.0000")
    assert sum_checks["share_capital"][10] == "failed"


def test_l6_loader_refuses_duplicate_facts_and_checks_instead_of_dropping(tmp_path: Path) -> None:
    """LOW-6: duplicate facts or checks within one document raise LoadError instead of silent drop."""
    instance, org_config, source = _setup_transfer_instance(tmp_path)
    db = _InMemoryHoldingsDB()
    conn = db.connection()

    dup_fact = HoldingsFact(
        printed_name="Verbundwerk GmbH",
        section="III. Gesellschaften",
        fiscal_year=2025,
        metric="capital",
        basis="plan",
        value=Decimal("1000000"),
        unit="EUR",
        precision_eur=1000,
        overview="nr13_overview",
        page=20,
    )
    reading_dup_facts = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=40,
        facts=(dup_fact, dup_fact),
    )
    # Run with dry_run=False against the fake harness — once HIGH-1/HIGH-2 are fixed,
    # duplicate detection must raise LoadError explicitly instead of dropping silently.
    with pytest.raises(LoadError, match=r"[Dd]uplicate"):
        bt_load.load_holdings_reading(
            conn,
            instance=instance,
            org_config=org_config,
            source=source,
            reading=reading_dup_facts,
            filename="plan_dup.pdf",
            sha256="4" * 64,
            file_bytes=1024,
            fetched_at="2026-12-26",
            official_url="https://nord.example.invalid/plan_dup.pdf",
            document_title="Haushaltsplan 2025",
        )

    dup_check = HoldingsSumCheck(
        overview="nr17_total_debt",
        check_kind="total_debt_i",
        subject="total_debt_i:2025",
        fiscal_year=2025,
        printed_value=Decimal("1000"),
        computed_value=Decimal("1000"),
        tolerance=Decimal("0"),
        status="exact",
        page=20,
    )
    reading_dup_checks = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=40,
        facts=(dup_fact,),
        sum_checks=(dup_check, dup_check),
    )
    with pytest.raises(LoadError, match=r"[Dd]uplicate"):
        bt_load.load_holdings_reading(
            conn,
            instance=instance,
            org_config=org_config,
            source=source,
            reading=reading_dup_checks,
            filename="plan_dup_chk.pdf",
            sha256="5" * 64,
            file_bytes=1024,
            fetched_at="2026-12-26",
            official_url="https://nord.example.invalid/plan_dup_chk.pdf",
            document_title="Haushaltsplan 2025",
        )
