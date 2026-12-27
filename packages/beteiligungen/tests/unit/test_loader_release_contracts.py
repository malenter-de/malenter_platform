"""Contract tests for ``beteiligungen`` loader and release SQL, roles, checks and transfer.

Drives real :func:`beteiligungen.load.load_holdings_reading`,
:func:`beteiligungen.release.release`, :func:`beteiligungen.answers.load_release`,
and :func:`beteiligungen.freeze.freeze_release` against a lightweight in-memory
scripted psycopg harness so every SQL statement, role switch, NOT NULL column,
recomputed sum check and multi-municipality transfer runs without PostgreSQL.
"""

from __future__ import annotations

import json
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
from beteiligungen.instance import HoldingsDocumentMeta, HoldingsSourceConfig, load_instance
from beteiligungen.load import load_holdings_reading, prepare_holdings_file
from beteiligungen.release import FactSelectionInput, release, resolve_fact_selections
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from haushaltsrecht import profiles as hr_profiles
from malenter.holdings_reading import HoldingsFact, HoldingsReading, HoldingsSumCheck
from malenter.load import LoadError
from malenter.organisations import OrganisationError, load_organisations_config, periods_overlap
from malenter.release import ReleaseError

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
    mig_sql = (MIGRATIONS_DIR / "0035_add_organisations_and_holdings.py").read_text(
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
        self.dataset_document_sources: dict[tuple[int, str], str] = {}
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

    def seed_extra_organisation(self, *, key: str, name: str, owner_area_id: int = 9999) -> int:
        oid = self._next_id()
        self.organisations[oid] = {
            "id": oid,
            "owner_area_id": owner_area_id,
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

        if "from core.area" in low and "where ars = any(%s)" in low:
            wanted = set(p[0])
            matches = [
                (a["ars"], a["id"])
                for a in sorted(
                    self._db.areas.values(),
                    key=lambda x: (x["valid_to"] is not None, x["id"]),
                )
                if a["ars"] in wanted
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

        if low.startswith("insert into core.dataset_document_source"):
            self._db.dataset_document_sources[(int(p[0]), str(p[1]))] = str(p[2])
            return _FakeResult([])

        if "from core.document" in low and "where sha256 = %s" in low:
            sha = p[0]
            for d in self._db.documents.values():
                if d["sha256"] == sha:
                    return _FakeResult([(d["id"], d["title"], d["official_url"])])
            return _FakeResult([])

        if "from core.document" in low and (
            "d.source_id = %s" in low or "ds.source_id = %s" in low
        ):
            if "dataset_document_source" in low:
                wanted, doc_src_id, ds_src_id, area_id = (
                    set(p[0]),
                    str(p[1]),
                    str(p[2]),
                    p[3],
                )
                ds_id = "beteiligungen"
            else:
                wanted, ds_id, ds_src_id, doc_src_id, area_id = (
                    set(p[0]),
                    "",
                    str(p[1]),
                    str(p[1]),
                    p[2],
                )
            doc_ids_for_area = {
                f["document_id"] for f in self._db.holding_facts.values() if f["area_id"] == area_id
            }
            rows = [
                (d["filename"], d["id"])
                for d in sorted(self._db.documents.values(), key=lambda x: x["id"])
                if d["filename"] in wanted
                and (
                    self._db.dataset_document_sources.get((d["id"], ds_id)) == ds_src_id
                    or d["source_id"] == doc_src_id
                    or d["id"] in doc_ids_for_area
                )
            ]
            return _FakeResult(rows)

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
            and "where owner_area_id = %s and key = %s" in low
            and "valid_from is not distinct from" not in low
            and "valid_from is distinct from" not in low
        ):
            owner_id, key = p[0], p[1]
            rows = [
                (o["id"], o["valid_from"], o["valid_to"])
                for o in self._db.organisations.values()
                if o.get("owner_area_id") == owner_id and o["key"] == key
            ]
            rows.sort(key=lambda r: (r[1] is not None, r[1] or date.min, r[0]))
            return _FakeResult(rows)

        if (
            "from core.organisation " in low
            and "where owner_area_id = %s and key = %s" in low
            and "valid_from is not distinct from" in low
        ):
            owner_id, key, vf = p[0], p[1], p[2]
            for o in self._db.organisations.values():
                if o.get("owner_area_id") == owner_id and o["key"] == key and o["valid_from"] == vf:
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
                                o.get("area_ars"),
                                o["valid_to"],
                            )
                        ]
                    )
            return _FakeResult([])

        if (
            "from core.organisation " in low
            and "where owner_area_id = %s and key = %s" in low
            and "valid_from is distinct from" in low
        ):
            owner_id, key, vf = p[0], p[1], p[2]
            vt = p[6]
            matches = [
                (o["id"], o["valid_from"], o["valid_to"])
                for o in self._db.organisations.values()
                if o.get("owner_area_id") == owner_id
                and o["key"] == key
                and o["valid_from"] != vf
                and periods_overlap(o["valid_from"], o["valid_to"], vf, vt)
            ]
            matches.sort(key=lambda r: (r[1] is not None, r[1] or date.min, r[0]))
            return _FakeResult(matches[:1])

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
            if "valid_from = %s" in low:
                (
                    rec["register_key"],
                    rec["kind"],
                    rec["name"],
                    rec["purpose_de"],
                    rec["purpose_en"],
                    rec["seat_area_id"],
                    rec["area_id"],
                    rec["area_ars"],
                    rec["valid_from"],
                    rec["valid_to"],
                ) = p[:-1]
            else:
                (
                    rec["register_key"],
                    rec["kind"],
                    rec["name"],
                    rec["purpose_de"],
                    rec["purpose_en"],
                    rec["seat_area_id"],
                    rec["area_id"],
                    rec["area_ars"],
                    rec["valid_to"],
                ) = p[:-1]
            return _FakeResult([])

        if "from core.organisation where id in" in low:
            want = set(p)
            return _FakeResult(
                [(o["id"], o["key"]) for o in self._db.organisations.values() if o["id"] in want]
            )

        if (
            "from core.organisation_relation" in low
            and "where owner_area_id = %s" in low
            and "select id, holder_id, held_id, kind, valid_from" in low
        ):
            owner_id = p[0]
            rows = [
                (r["id"], r["holder_id"], r["held_id"], r["kind"], r["valid_from"])
                for r in self._db.relations.values()
                if r.get("owner_area_id") == owner_id
            ]
            return _FakeResult(rows)

        if low.startswith("delete from core.organisation_relation where owner_area_id = %s"):
            owner_id = p[0]
            if "not (id = any(%s))" in low:
                keep_ids = set(p[1])
                self._db.relations = {
                    k: v
                    for k, v in self._db.relations.items()
                    if v.get("owner_area_id") != owner_id or v["id"] in keep_ids
                }
            else:
                self._db.relations = {
                    k: v
                    for k, v in self._db.relations.items()
                    if v.get("owner_area_id") != owner_id
                }
            return _FakeResult([])

        if "from core.organisation_relation" in low and "valid_from is not distinct from" in low:
            owner_id, holder_id, held_id, kind, vf = p[0], p[1], p[2], p[3], p[4]
            for r in self._db.relations.values():
                if (
                    r.get("owner_area_id") == owner_id
                    and r["holder_id"] == holder_id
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
            owner_id, holder_id, held_id, kind, vf = p[0], p[1], p[2], p[3], p[4]
            vt = p[8]
            matches = [
                (r["id"], r["valid_from"], r["valid_to"])
                for r in self._db.relations.values()
                if r.get("owner_area_id") == owner_id
                and r["holder_id"] == holder_id
                and r["held_id"] == held_id
                and r["kind"] == kind
                and r["valid_from"] != vf
                and periods_overlap(r["valid_from"], r["valid_to"], vf, vt)
            ]
            return _FakeResult(matches[:1])

        if "from core.organisation_relation r" in low and "r.held_id = %s" in low:
            owner_id, held_id = p[0], p[1]
            exclude_id = p[2] if "r.id <> %s" in low and len(p) > 2 else None
            out = []
            for r in self._db.relations.values():
                if r.get("owner_area_id") != owner_id:
                    continue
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
            and "owner_area_id = %s" in low
            and "key = any(%s)" in low
            and "select key, valid_from" in low
        ):
            owner_id, wanted = p[0], set(p[1])
            rows = [
                (o["key"], o["valid_from"], o["valid_to"], o["id"])
                for o in self._db.organisations.values()
                if o.get("owner_area_id") == owner_id and o["key"] in wanted
            ]
            rows.sort(key=lambda r: (r[0], r[1] is not None, r[1] or date.min, r[3]))
            return _FakeResult(rows)

        if "select count(*) from beteiligungen.holding_fact" in low:
            doc_id = p[0]
            cnt = sum(1 for f in self._db.holding_facts.values() if f["document_id"] == doc_id)
            return _FakeResult([(cnt,)])

        if "select count(*) from beteiligungen.sum_check" in low:
            doc_id = p[0]
            cnt = sum(1 for c in self._db.sum_checks.values() if c["document_id"] == doc_id)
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

        if "from core.organisation o" in low and "unnest(%s::text[], %s::date[])" in low:
            allowed_periods = set(zip(p[0], p[1], strict=True))
            has_owner_filter = "where oa.ars = %s" in low
            owner_ars = p[2] if has_owner_filter else None
            rows = []
            for o in self._db.organisations.values():
                oa = self._db.areas.get(o.get("owner_area_id"))
                if has_owner_filter and (oa is None or oa["ars"] != owner_ars):
                    continue
                if (o["key"], o["valid_from"]) not in allowed_periods:
                    continue
                sa = self._db.areas.get(o["seat_area_id"]) if o["seat_area_id"] else None
                ma = self._db.areas.get(o["area_id"]) if o["area_id"] else None
                area_ars_out = (
                    (ma["ars"] if ma else o.get("area_ars"))
                    if "coalesce(ma.ars, o.area_ars)" in low
                    else (ma["ars"] if ma else None)
                )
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
                        area_ars_out,
                        o["valid_from"],
                        o["valid_to"],
                    )
                )
            rows.sort(key=lambda r: (r[0], r[10] is not None, r[10] or date.min))
            return _FakeResult(rows)

        if "from core.organisation_relation r" in low and "join core.organisation ho" in low:
            has_owner_filter = "where oa.ars = %s" in low
            owner_ars = p[0] if has_owner_filter else None
            allowed_keys = set(p[1] if has_owner_filter else p[0])
            rows = []
            for r in self._db.relations.values():
                oa = self._db.areas.get(r.get("owner_area_id"))
                if has_owner_filter and (oa is None or oa["ars"] != owner_ars):
                    continue
                ho = self._db.organisations[r["holder_id"]]
                he = self._db.organisations[r["held_id"]]
                if ho["key"] not in allowed_keys or he["key"] not in allowed_keys:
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
            has_ars_filter = "where a.ars = %s" in low
            has_footnote = "f.footnote" in low
            ars = p[0] if has_ars_filter else None
            rows = []
            for f in self._db.holding_facts.values():
                a = self._db.areas[f["area_id"]]
                if has_ars_filter and a["ars"] != ars:
                    continue
                o = self._db.organisations[f["organisation_id"]]
                ho = (
                    self._db.organisations[f["holder_organisation_id"]]
                    if f["holder_organisation_id"]
                    else None
                )
                d = self._db.documents[f["document_id"]]
                s = self._db.sources[f["source_id"]]
                base_row: list[Any] = [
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
                    f["document_year"],
                    f["document_kind"],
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
                    bool(f.get("basis_inferred", False)),
                ]
                if has_footnote:
                    base_row.append(f.get("footnote"))
                rows.append(tuple(base_row))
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
            existing_keys = {
                (c["document_id"], c["overview"], c["check_kind"], c["subject"])
                for c in self._db.sum_checks.values()
            }
            for row in rows:
                rec = dict(zip(cols, row, strict=True))
                ukey = (rec["document_id"], rec["overview"], rec["check_kind"], rec["subject"])
                if ukey in existing_keys:
                    msg = f"UNIQUE violation on uq_sum_check_natural: {ukey!r}"
                    raise RuntimeError(msg)
                existing_keys.add(ukey)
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
    """MED-1 / LOW-5 / R4 LOW-6: migration 0035 SQL and privilege contract grant loader UPDATE/DELETE as declared."""
    import sys

    mig_sql = (MIGRATIONS_DIR / "0035_add_organisations_and_holdings.py").read_text(
        encoding="utf-8"
    )
    assert "GRANT SELECT, INSERT, UPDATE ON TABLE core.organisation TO malenter_loader" in mig_sql
    assert (
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE core.organisation_relation TO malenter_loader"
        in mig_sql
    )

    malenter_tests_dir = str(REPO_ROOT / "packages/malenter/tests")
    if malenter_tests_dir not in sys.path:
        sys.path.insert(0, malenter_tests_dir)
    from conftest import ROLE_PRIVILEGE_CONTRACT

    assert ROLE_PRIVILEGE_CONTRACT.relations["core.organisation"]["malenter_loader"] == frozenset(
        {"SELECT", "INSERT", "UPDATE"}
    )
    assert ROLE_PRIVILEGE_CONTRACT.relations["core.organisation_relation"][
        "malenter_loader"
    ] == frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"})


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
    owner_area_id = next(a["id"] for a in db.areas.values() if a["ars"] == instance2.area.ars)
    with pytest.raises(OrganisationError, match=r"above 100%"), conn.cursor() as cur:
        store_organisation_relation(
            cur,
            owner_area_id=owner_area_id,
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


def test_r2_m1_relation_removed_and_redated_in_config(tmp_path: Path) -> None:
    """R2 MED-1: removing a relation and adding valid_from to an org/relation reconcile cleanly."""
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
        sha256="1" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )
    orig_holding_id = next(o["id"] for o in db.organisations.values() if o["key"] == "holding-gmbh")

    # Scenario A: remove tochter-gmbh -> enkel-gmbh relation.
    # Scenario B: add valid_from to stadt-nord -> verbundwerk-gmbh AND to holding-gmbh.
    edited_toml = (
        _TRANSFER_ORGS_TOML.replace(
            '[[relations]]\nholder = "tochter-gmbh"\nheld = "enkel-gmbh"\nkind = "share"\nshare_pct = "75"\n',
            "",
        )
        .replace(
            '[[relations]]\nholder = "stadt-nord"\nheld = "verbundwerk-gmbh"\nkind = "share"\nshare_pct = "60"\ncapital_eur = 600000',
            '[[relations]]\nholder = "stadt-nord"\nheld = "verbundwerk-gmbh"\nkind = "share"\nshare_pct = "60"\ncapital_eur = 600000\nvalid_from = "2015-01-01"',
        )
        .replace(
            'key = "holding-gmbh"\nkind = "company"',
            'key = "holding-gmbh"\nkind = "company"\nvalid_from = "2010-01-01"',
        )
    )
    instance2, org_config2, source2 = _setup_transfer_instance(tmp_path, orgs_toml=edited_toml)
    load_holdings_reading(
        conn,
        instance=instance2,
        org_config=org_config2,
        source=source2,
        reading=reading,
        filename="plan_2025.pdf",
        sha256="1" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )

    rel = release(
        conn,
        instance2,
        released_by="tester",
        out_dir=tmp_path / "rel",
        released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
    )
    # Scenario A: deleted relation is absent from published.organisation_relation and API
    rel_pairs = {(row[1], row[2]) for row in db.published_rels}
    assert ("tochter-gmbh", "enkel-gmbh") not in rel_pairs
    tochter = get_organisation(conn, "991620000001", "tochter-gmbh", release=rel.label)
    assert tochter["relations"]["holds"] == []

    # Scenario B: re-dated relation has exactly one row with valid_from=2015-01-01
    nord_verbund_rels = [
        row for row in db.published_rels if row[1] == "stadt-nord" and row[2] == "verbundwerk-gmbh"
    ]
    assert len(nord_verbund_rels) == 1
    assert nord_verbund_rels[0][6] == date(2015, 1, 1)

    # Scenario B: re-dated organisation kept its surrogate id and updated valid_from=2010-01-01
    holding_rows = [o for o in db.organisations.values() if o["key"] == "holding-gmbh"]
    assert len(holding_rows) == 1
    assert holding_rows[0]["id"] == orig_holding_id
    assert holding_rows[0]["valid_from"] == date(2010, 1, 1)


def test_r2_m2_two_municipalities_load_release_and_answer_in_shared_database(
    tmp_path: Path,
) -> None:
    """R2 MED-2 / Req 8: two municipalities load into one shared DB without clobbering each other."""
    nord_dir = tmp_path / "nord"
    sued_dir = tmp_path / "sued"
    nord_dir.mkdir()
    sued_dir.mkdir()
    (nord_dir / "instance.toml").write_text(
        _TRANSFER_INSTANCE_TOML.format(state="SH"), encoding="utf-8"
    )
    (nord_dir / "organisations.toml").write_text(_TRANSFER_ORGS_TOML, encoding="utf-8")

    sued_instance_toml = """
state = "SH"

[area]
ars = "991620000002"
name = "Suedhausen-Muster"
level = "municipality"

[project]
name = "Transfer Test Platform"

[datasets.beteiligungen]
title = "Beteiligungen Suedhausen-Muster"
description = "Second municipality transfer test holdings dataset."
licence = "CC-BY-4.0"
cadence = "yearly"
"""
    sued_orgs_toml = """
[[organisations]]
key = "stadt-sued"
kind = "municipality"
name = "Suedhausen-Muster"
purpose_de = "Musterkommune Süd."
purpose_en = "Invented municipality South."
seat_ars = "991620000002"
area_ars = "991620000002"

[[organisations]]
key = "stadt-nord"
kind = "municipality"
name = "Nordhausen-Muster"
purpose_de = "Musterkommune Nord."
purpose_en = "Invented municipality North."
seat_ars = "991620000001"
area_ars = "991620000001"

[[organisations]]
key = "verbundwerk-gmbh"
register_key = "Amtsgericht Musterstadt HRB 1001"
kind = "company"
name = "Verbundwerk Nord-Süd GmbH"
purpose_de = "Gemeinsame Energiegesellschaft (Sicht Süd)."
purpose_en = "Joint energy utility (South view)."
seat_ars = "991620000001"
aliases = ["Verbundwerk GmbH"]

[[organisations]]
key = "holding-gmbh"
kind = "cooperative"
name = "Süd Wohnbau Holding eG"
purpose_de = "Wohnungsbaugenossenschaft Süd."
purpose_en = "Housing cooperative South."

[[relations]]
holder = "stadt-sued"
held = "verbundwerk-gmbh"
kind = "share"
share_pct = "40"
capital_eur = 400000

[[relations]]
holder = "stadt-nord"
held = "verbundwerk-gmbh"
kind = "share"
share_pct = "60"
capital_eur = 600000

[[relations]]
holder = "stadt-sued"
held = "holding-gmbh"
kind = "share"
share_pct = "100"
"""
    (sued_dir / "instance.toml").write_text(sued_instance_toml, encoding="utf-8")
    (sued_dir / "organisations.toml").write_text(sued_orgs_toml, encoding="utf-8")

    nord_inst = load_instance(nord_dir)
    nord_cfg = load_organisations_config(nord_dir / "organisations.toml")
    sued_inst = load_instance(sued_dir)
    sued_cfg = load_organisations_config(sued_dir / "organisations.toml")

    nord_src = HoldingsSourceConfig(
        id="nord_holdings",
        title="Beteiligungen Nord",
        publisher="Stadt Nordhausen-Muster",
        address="https://nord.example.invalid/finanzen",
        licence="CC-BY-4.0",
        terms=None,
        reader="budget_pdf.holdings",
        reader_target="budget_pdf.holdings:read_holdings_overviews",
        documents_by_filename={},
    )
    sued_src = HoldingsSourceConfig(
        id="sued_holdings",
        title="Beteiligungen Süd",
        publisher="Stadt Suedhausen-Muster",
        address="https://sued.example.invalid/finanzen",
        licence="CC-BY-4.0",
        terms=None,
        reader="budget_pdf.holdings",
        reader_target="budget_pdf.holdings:read_holdings_overviews",
        documents_by_filename={},
    )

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
        instance=nord_inst,
        org_config=nord_cfg,
        source=nord_src,
        reading=reading,
        filename="nord_2025.pdf",
        sha256="a" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan Nord 2025",
    )
    load_holdings_reading(
        conn,
        instance=sued_inst,
        org_config=sued_cfg,
        source=sued_src,
        reading=reading,
        filename="sued_2025.pdf",
        sha256="b" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://sued.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan Süd 2025",
    )

    rel_nord = release(
        conn,
        nord_inst,
        released_by="tester",
        out_dir=tmp_path / "rel_nord",
        released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
    )
    rel_sued = release(
        conn,
        sued_inst,
        released_by="tester",
        out_dir=tmp_path / "rel_sued",
        released_at=datetime(2026, 12, 26, 12, 5, tzinfo=UTC),
    )

    nord_holding = get_organisation(conn, "991620000001", "holding-gmbh", release=rel_nord.label)
    assert nord_holding["current"]["name"] == "Nord Holding GmbH"
    assert nord_holding["current"]["kind"] == "company"

    sued_holding = get_organisation(conn, "991620000002", "holding-gmbh", release=rel_sued.label)
    assert sued_holding["current"]["name"] == "Süd Wohnbau Holding eG"
    assert sued_holding["current"]["kind"] == "cooperative"

    sued_verbund = get_organisation(
        conn, "991620000002", "verbundwerk-gmbh", release=rel_sued.label
    )
    assert sorted(
        (r["other"]["key"], r["share_pct"]) for r in sued_verbund["relations"]["held_by"]
    ) == [("stadt-nord", "60"), ("stadt-sued", "40")]


def test_r2_l1_later_actual_beats_earlier_supplement_and_plan() -> None:
    """R2 LOW-1: for actuals, newer document_year wins first; within equal year accounts beat plan."""
    items = [
        FactSelectionInput(
            row_id=1,
            ars="991620000001",
            organisation_key="verbundwerk-gmbh",
            holder_key=None,
            fiscal_year=2023,
            metric="result",
            basis="actual",
            value=Decimal("100000"),
            overview="nr17_total_debt",
            document_year=2026,
            document_kind="supplementary_budget",
            document_sha256="1" * 64,
            page=10,
            source_line=None,
        ),
        FactSelectionInput(
            row_id=2,
            ars="991620000001",
            organisation_key="verbundwerk-gmbh",
            holder_key=None,
            fiscal_year=2023,
            metric="result",
            basis="actual",
            value=Decimal("110000"),
            overview="nr17_total_debt",
            document_year=2027,
            document_kind="budget_plan",
            document_sha256="2" * 64,
            page=12,
            source_line=None,
        ),
    ]
    selected, _status, _checks = resolve_fact_selections(items)
    assert selected[2] is True
    assert selected[1] is False


def test_r2_l2_datapackage_omits_primary_key_for_nullable_unique_keys(tmp_path: Path) -> None:
    """R2 LOW-2: datapackage.json must never declare primaryKey over nullable columns."""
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
        sha256="1" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )
    rel = release(
        conn,
        instance,
        released_by="tester",
        out_dir=tmp_path / "rel",
        released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
    )
    assert rel.out_dir is not None
    dp = json.loads((rel.out_dir / "datapackage.json").read_text(encoding="utf-8"))
    for res in dp["resources"]:
        schema = res["schema"]
        fields_by_name = {f["name"]: f for f in schema["fields"]}
        pk = schema.get("primaryKey", [])
        if isinstance(pk, str):
            pk = [pk]
        for col in pk:
            assert fields_by_name[col].get("constraints", {}).get("required") is True, (
                f"Resource {res['name']!r} declares primaryKey over nullable column {col!r}"
            )


def test_r2_l3_prepare_holdings_file_refuses_mismatched_kind_year_and_undeclared_file(
    tmp_path: Path,
) -> None:
    """R2 LOW-3: prepare_holdings_file refuses undeclared files and kind/year mismatches."""
    declared_pdf = tmp_path / "Haushaltsplan_2024.pdf"
    declared_pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")
    undeclared_pdf = tmp_path / "Other_File.pdf"
    undeclared_pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")

    source = HoldingsSourceConfig(
        id="nord_holdings",
        title="Beteiligungen Nord",
        publisher="Stadt Nordhausen-Muster",
        address="https://nord.example.invalid/finanzen",
        licence="CC-BY-4.0",
        terms=None,
        reader="budget_pdf.holdings",
        reader_target="budget_pdf.holdings:read_holdings_overviews",
        documents_by_filename={
            "Haushaltsplan_2024.pdf": HoldingsDocumentMeta(
                filename="Haushaltsplan_2024.pdf",
                kind="budget_plan",
                year=2024,
                title="Haushaltsplan 2024",
                official_url="https://nord.example.invalid/plan_2024.pdf",
            )
        },
    )

    with pytest.raises(LoadError, match=r"budget_plan 2024"):
        prepare_holdings_file(
            declared_pdf,
            source=source,
            document_kind="annual_accounts",
            document_year=2022,
            state="SH",
        )

    with pytest.raises(LoadError, match=r"Other_File\.pdf.*not declared"):
        prepare_holdings_file(
            undeclared_pdf,
            source=source,
            document_kind="budget_plan",
            document_year=2024,
            state="SH",
        )


def test_r2_l4_relation_source_document_populates_published_document_sha_and_url(
    tmp_path: Path,
) -> None:
    """R2 LOW-4: source_document on [[relations]] links core.document into published.organisation_relation."""
    orgs_with_doc = _TRANSFER_ORGS_TOML.replace(
        '[[relations]]\nholder = "stadt-nord"\nheld = "verbundwerk-gmbh"\nkind = "share"\nshare_pct = "60"\ncapital_eur = 600000',
        '[[relations]]\nholder = "stadt-nord"\nheld = "verbundwerk-gmbh"\nkind = "share"\nshare_pct = "60"\ncapital_eur = 600000\nsource_document = "plan_2025.pdf"',
    )
    instance, org_config, source = _setup_transfer_instance(tmp_path, orgs_toml=orgs_with_doc)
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
        sha256="9" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )
    rel = release(
        conn,
        instance,
        released_by="tester",
        out_dir=tmp_path / "rel",
        released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
    )
    verbund = get_organisation(conn, "991620000001", "verbundwerk-gmbh", release=rel.label)
    nord_rel = next(r for r in verbund["relations"]["held_by"] if r["other"]["key"] == "stadt-nord")
    assert nord_rel["document_sha256"] == "9" * 64
    assert nord_rel["official_url"] == "https://nord.example.invalid/plan_2025.pdf"


def test_r2_l7_loader_refuses_empty_reading(tmp_path: Path) -> None:
    """R2 LOW-7: loader refuses a reading that extracted zero facts and zero sum checks."""
    instance, org_config, source = _setup_transfer_instance(tmp_path)
    db = _InMemoryHoldingsDB()
    empty_reading = HoldingsReading(
        document_kind="annual_accounts",
        document_year=2021,
        pages=100,
        facts=(),
        sum_checks=(),
        skipped=((99, "holdings overview page has no readable text layer (raster scan)"),),
    )
    with pytest.raises(LoadError, match=r"zero holdings facts|no holdings"):
        load_holdings_reading(
            db.connection(),
            instance=instance,
            org_config=org_config,
            source=source,
            reading=empty_reading,
            filename="ja_2021.pdf",
            sha256="e" * 64,
            file_bytes=1024,
            fetched_at="2026-12-26",
            official_url="https://nord.example.invalid/ja_2021.pdf",
            document_title="Jahresabschluss 2021",
        )


def test_r3_m1_annual_accounts_outrank_next_budget_plan_for_actual() -> None:
    """R3 MED-1: annual accounts of Y (audited in Y+1) outrank budget plans of Y+1 and Y+2."""
    # Case 1 (Kurverwaltung 2023): accounts 2023 (-135,000) beats plan 2025 (-437,000)
    kur_items = [
        FactSelectionInput(
            row_id=1,
            ars="010550028028",
            organisation_key="kurverwaltung-malente",
            holder_key="gemeinde-malente",
            fiscal_year=2023,
            metric="holder_payment",
            basis="actual",
            value=Decimal("-437000"),
            overview="nr13_overview",
            document_year=2025,
            document_kind="budget_plan",
            document_sha256="1" * 64,
            page=64,
            source_line=None,
        ),
        FactSelectionInput(
            row_id=2,
            ars="010550028028",
            organisation_key="kurverwaltung-malente",
            holder_key="gemeinde-malente",
            fiscal_year=2023,
            metric="holder_payment",
            basis="actual",
            value=Decimal("-135000"),
            overview="annex44_overview",
            document_year=2023,
            document_kind="annual_accounts",
            document_sha256="2" * 64,
            page=35,
            source_line=None,
        ),
    ]
    sel, _st, chks = resolve_fact_selections(kur_items)
    assert sel[2] is True
    assert sel[1] is False
    assert chks[0].selected_value == Decimal("-135000")

    # Case 2 (Gemeindewerke AöR 2024): accounts 2024 (4,000) beats plan 2026 (44,000)
    aoer_items = [
        FactSelectionInput(
            row_id=10,
            ars="010550028028",
            organisation_key="gemeindewerke-malente-aoer",
            holder_key="gemeinde-malente",
            fiscal_year=2024,
            metric="holder_payment",
            basis="actual",
            value=Decimal("44000"),
            overview="nr13_overview",
            document_year=2026,
            document_kind="budget_plan",
            document_sha256="3" * 64,
            page=74,
            source_line=None,
        ),
        FactSelectionInput(
            row_id=11,
            ars="010550028028",
            organisation_key="gemeindewerke-malente-aoer",
            holder_key="gemeinde-malente",
            fiscal_year=2024,
            metric="holder_payment",
            basis="actual",
            value=Decimal("4000"),
            overview="annex44_overview",
            document_year=2024,
            document_kind="annual_accounts",
            document_sha256="4" * 64,
            page=38,
            source_line=None,
        ),
    ]
    sel2, _st2, chks2 = resolve_fact_selections(aoer_items)
    assert sel2[11] is True
    assert sel2[10] is False
    assert chks2[0].selected_value == Decimal("4000")

    # Case 3 (Review 2 LOW-1 preserved): plan 2026 still beats older accounts 2022
    later_plan_items = [
        FactSelectionInput(
            row_id=20,
            ars="010550028028",
            organisation_key="gemeindewerke-malente-aoer",
            holder_key=None,
            fiscal_year=2022,
            metric="result",
            basis="actual",
            value=Decimal("10000"),
            overview="annex44_overview",
            document_year=2022,
            document_kind="annual_accounts",
            document_sha256="5" * 64,
            page=30,
            source_line=None,
        ),
        FactSelectionInput(
            row_id=21,
            ars="010550028028",
            organisation_key="gemeindewerke-malente-aoer",
            holder_key=None,
            fiscal_year=2022,
            metric="result",
            basis="actual",
            value=Decimal("12000"),
            overview="nr13_overview",
            document_year=2026,
            document_kind="budget_plan",
            document_sha256="6" * 64,
            page=74,
            source_line=None,
        ),
    ]
    sel3, _st3, _chks3 = resolve_fact_selections(later_plan_items)
    assert sel3[21] is True
    assert sel3[20] is False


def test_r3_m2_holdings_loader_does_not_invent_source_date_on_core_document(
    tmp_path: Path,
) -> None:
    """R3 MED-2: holdings loader leaves core.document.source_date NULL when source declares none."""
    instance, org_config, source = _setup_transfer_instance(tmp_path)
    db = _InMemoryHoldingsDB()
    reading = HoldingsReading(
        document_kind="budget_plan",
        document_year=2027,
        pages=40,
        facts=(
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2027,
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
        filename="plan_2027.pdf",
        sha256="f" * 64,
        file_bytes=2048,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2027.pdf",
        document_title="Haushaltsplan 2027",
    )
    doc = next(iter(db.documents.values()))
    assert doc["source_date"] is None


def test_r3_l1a_moving_conversion_date_later_reloads_cleanly(tmp_path: Path) -> None:
    """R3 LOW-1a: moving a conversion date later in chronological TOML order reloads cleanly."""
    two_period_orgs = """
[[organisations]]
key = "stadt-nord"
kind = "municipality"
name = "Nordhausen-Muster"
purpose_de = "Musterkommune Nord."
purpose_en = "Invented municipality North."
seat_ars = "991620000001"
area_ars = "991620000001"

[[organisations]]
key = "stadtwerke"
kind = "municipal_enterprise"
name = "Stadtwerke Nord Eigenbetrieb"
purpose_de = "Eigenbetrieb bis zur Umwandlung."
purpose_en = "Municipal enterprise before conversion."
valid_to = "2020-12-31"

[[organisations]]
key = "stadtwerke"
kind = "public_institution"
name = "Stadtwerke Nord AöR"
purpose_de = "Anstalt öffentlichen Rechts."
purpose_en = "Public-law institution."
valid_from = "2021-01-01"
"""
    instance, org_config, source = _setup_transfer_instance(tmp_path, orgs_toml=two_period_orgs)
    db = _InMemoryHoldingsDB()
    conn = db.connection()
    reading = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=30,
        facts=(
            HoldingsFact(
                printed_name="Stadtwerke Nord AöR",
                section="IV. Kommunalunternehmen",
                fiscal_year=2025,
                metric="capital",
                basis="plan",
                value=Decimal("500000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr13_overview",
                page=12,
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
        sha256="1" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )

    moved_later = two_period_orgs.replace(
        'valid_to = "2020-12-31"', 'valid_to = "2021-06-30"'
    ).replace('valid_from = "2021-01-01"', 'valid_from = "2021-07-01"')
    inst2, cfg2, src2 = _setup_transfer_instance(tmp_path, orgs_toml=moved_later)
    load_holdings_reading(
        conn,
        instance=inst2,
        org_config=cfg2,
        source=src2,
        reading=reading,
        filename="plan_2025.pdf",
        sha256="1" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )
    periods = sorted(
        (
            (o["valid_from"], o["valid_to"])
            for o in db.organisations.values()
            if o["key"] == "stadtwerke"
        ),
        key=lambda p: (p[0] is not None, p[0] or date.min),
    )
    assert periods == [(None, date(2021, 6, 30)), (date(2021, 7, 1), None)]


def test_r3_l1b_period_removed_from_config_is_excluded_from_release(tmp_path: Path) -> None:
    """R3 LOW-1b: deleting one period of a multi-period organisation excludes it from release."""
    two_period_orgs = """
[[organisations]]
key = "stadt-nord"
kind = "municipality"
name = "Nordhausen-Muster"
purpose_de = "Musterkommune Nord."
purpose_en = "Invented municipality North."
seat_ars = "991620000001"
area_ars = "991620000001"

[[organisations]]
key = "stadtwerke"
kind = "municipal_enterprise"
name = "Stadtwerke Nord Eigenbetrieb"
purpose_de = "Eigenbetrieb bis zur Umwandlung."
purpose_en = "Municipal enterprise before conversion."
valid_to = "2020-12-31"

[[organisations]]
key = "stadtwerke"
kind = "public_institution"
name = "Stadtwerke Nord AöR"
purpose_de = "Anstalt öffentlichen Rechts."
purpose_en = "Public-law institution."
valid_from = "2021-01-01"
"""
    instance, org_config, source = _setup_transfer_instance(tmp_path, orgs_toml=two_period_orgs)
    db = _InMemoryHoldingsDB()
    conn = db.connection()
    reading = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=30,
        facts=(
            HoldingsFact(
                printed_name="Stadtwerke Nord AöR",
                section="IV. Kommunalunternehmen",
                fiscal_year=2025,
                metric="capital",
                basis="plan",
                value=Decimal("500000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr13_overview",
                page=12,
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
        sha256="1" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )

    single_period = """
[[organisations]]
key = "stadt-nord"
kind = "municipality"
name = "Nordhausen-Muster"
purpose_de = "Musterkommune Nord."
purpose_en = "Invented municipality North."
seat_ars = "991620000001"
area_ars = "991620000001"

[[organisations]]
key = "stadtwerke"
kind = "public_institution"
name = "Stadtwerke Nord AöR"
purpose_de = "Anstalt öffentlichen Rechts."
purpose_en = "Public-law institution."
valid_from = "2021-01-01"
"""
    inst2, cfg2, src2 = _setup_transfer_instance(tmp_path, orgs_toml=single_period)
    load_holdings_reading(
        conn,
        instance=inst2,
        org_config=cfg2,
        source=src2,
        reading=reading,
        filename="plan_2025.pdf",
        sha256="1" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )
    rel = release(
        conn,
        inst2,
        released_by="tester",
        out_dir=tmp_path / "rel_period",
        released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
    )
    org_detail = get_organisation(conn, "991620000001", "stadtwerke", release=rel.label)
    assert len(org_detail["periods"]) == 1
    assert org_detail["periods"][0]["valid_from"] == "2021-01-01"


def test_r3_l1c_relation_source_document_is_scoped_to_municipality_in_shared_db(
    tmp_path: Path,
) -> None:
    """R3 LOW-1c: source_document lookup never links another municipality's file with the same name."""
    instance, org_config, source = _setup_transfer_instance(tmp_path)
    db = _InMemoryHoldingsDB()
    conn = db.connection()
    nord_reading = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=30,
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
                page=12,
            ),
        ),
    )
    load_holdings_reading(
        conn,
        instance=instance,
        org_config=org_config,
        source=source,
        reading=nord_reading,
        filename="plan_2025.pdf",
        sha256="1" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan Nord 2025",
    )

    sued_dir = tmp_path / "sued"
    sued_dir.mkdir()
    (sued_dir / "instance.toml").write_text(
        _TRANSFER_INSTANCE_TOML.format(state="SH")
        .replace("991620000001", "991620000002")
        .replace("Nordhausen-Muster", "Suedhausen-Muster"),
        encoding="utf-8",
    )
    (sued_dir / "organisations.toml").write_text(
        """
[[organisations]]
key = "stadt-sued"
kind = "municipality"
name = "Suedhausen-Muster"
purpose_de = "Musterkommune Süd."
purpose_en = "Invented municipality South."
seat_ars = "991620000002"
area_ars = "991620000002"

[[organisations]]
key = "sued-werke"
kind = "company"
name = "Süd Werke GmbH"
purpose_de = "Versorgung Süd."
purpose_en = "South utility."

[[relations]]
holder = "stadt-sued"
held = "sued-werke"
kind = "share"
share_pct = "100"
source_document = "plan_2025.pdf"
""",
        encoding="utf-8",
    )
    sued_inst = load_instance(sued_dir)
    sued_cfg = load_organisations_config(sued_dir / "organisations.toml")
    sued_src = HoldingsSourceConfig(
        id="sued_holdings",
        title="Beteiligungen Süd",
        publisher="Stadt Suedhausen-Muster",
        address="https://sued.example.invalid/finanzen",
        licence="CC-BY-4.0",
        terms=None,
        reader="budget_pdf.holdings",
        reader_target="budget_pdf.holdings:read_holdings_overviews",
        documents_by_filename={},
    )
    sued_reading = HoldingsReading(
        document_kind="budget_plan",
        document_year=2026,
        pages=20,
        facts=(
            HoldingsFact(
                printed_name="Süd Werke GmbH",
                section="III. Gesellschaften",
                fiscal_year=2026,
                metric="capital",
                basis="plan",
                value=Decimal("25000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr13_overview",
                page=10,
            ),
        ),
    )
    load_holdings_reading(
        conn,
        instance=sued_inst,
        org_config=sued_cfg,
        source=sued_src,
        reading=sued_reading,
        filename="plan_2026.pdf",
        sha256="2" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://sued.example.invalid/plan_2026.pdf",
        document_title="Haushaltsplan Süd 2026",
    )
    rel_sued = release(
        conn,
        sued_inst,
        released_by="tester",
        out_dir=tmp_path / "rel_sued_doc",
        released_at=datetime(2026, 12, 26, 12, 10, tzinfo=UTC),
    )
    sued_detail = get_organisation(conn, "991620000002", "sued-werke", release=rel_sued.label)
    assert sued_detail["relations"]["held_by"][0]["document_sha256"] is None


def test_r3_l4a_share_capital_recomputation_keeps_unrounded_rounding_verdict(
    tmp_path: Path,
) -> None:
    """R3 LOW-4a: release evaluates share_capital against unrounded ratio, avoiding spurious status flips."""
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
                value=Decimal("12783000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr13_overview",
                page=20,
            ),
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="holder_capital",
                basis="plan",
                value=Decimal("1280"),
                unit="EUR",
                precision_eur=10,
                overview="nr13_overview",
                page=20,
                holder_specific=True,
            ),
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="share_pct",
                basis="plan",
                value=Decimal("0.01"),
                unit="percent",
                precision_eur=None,
                overview="nr13_overview",
                page=20,
                holder_specific=True,
            ),
        ),
        sum_checks=(
            HoldingsSumCheck(
                overview="nr13_overview",
                check_kind="share_capital",
                subject="Verbundwerk GmbH:2025",
                fiscal_year=2025,
                printed_value=Decimal("0.01"),
                computed_value=Decimal("0.0100"),
                tolerance=Decimal("0.0100"),
                status="rounding",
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
        sha256="7" * 64,
        file_bytes=2048,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )
    release(
        conn,
        instance,
        released_by="tester",
        out_dir=tmp_path / "rel_l4a",
        released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
    )
    share_chk = next(row for row in db.published_checks if row[4] == "share_capital")
    assert share_chk[10] == "rounding"
    assert share_chk[14] is None


def test_r3_l4b_single_document_multi_overview_conflict_counts_distinct_documents() -> None:
    """R3 LOW-4b: two readings from one document report '2 readings in 1 document', not '2 documents'."""
    items = [
        FactSelectionInput(
            row_id=1,
            ars="991620000001",
            organisation_key="verbundwerk-gmbh",
            holder_key=None,
            fiscal_year=2025,
            metric="loans",
            basis="plan",
            value=Decimal("500000"),
            overview="nr14_financial_position",
            document_year=2025,
            document_kind="budget_plan",
            document_sha256="7" * 64,
            page=21,
            source_line=None,
        ),
        FactSelectionInput(
            row_id=2,
            ars="991620000001",
            organisation_key="verbundwerk-gmbh",
            holder_key=None,
            fiscal_year=2025,
            metric="loans",
            basis="plan",
            value=Decimal("500000"),
            overview="nr15_loans",
            document_year=2025,
            document_kind="budget_plan",
            document_sha256="7" * 64,
            page=22,
            source_line=None,
        ),
    ]
    _sel, _st, checks = resolve_fact_selections(items)
    assert len(checks) == 1
    assert "2 readings in 1 document" in checks[0].note
    assert "2 documents" not in checks[0].note


def test_r4_l4_printed_basis_beats_inferred_basis_and_flows_into_answer(tmp_path: Path) -> None:
    """R4 LOW-4: a reading with a printed basis label beats an inferred one and basis_inferred reaches answers."""
    instance, org_config, source = _setup_transfer_instance(tmp_path)
    db = _InMemoryHoldingsDB()
    conn = db.connection()

    # Earlier document has a printed actual label (basis_inferred=False);
    # later document has an unlabelled column inferred as actual (basis_inferred=True).
    printed_reading = HoldingsReading(
        document_kind="annual_accounts",
        document_year=2023,
        pages=30,
        facts=(
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2023,
                metric="investments",
                basis="actual",
                value=Decimal("150000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr16_investments",
                page=15,
                basis_inferred=False,
            ),
        ),
    )
    inferred_reading = HoldingsReading(
        document_kind="budget_plan",
        document_year=2027,
        pages=40,
        facts=(
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2023,
                metric="investments",
                basis="actual",
                value=Decimal("120000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr16_investments",
                page=20,
                basis_inferred=True,
            ),
        ),
    )

    load_holdings_reading(
        conn,
        instance=instance,
        org_config=org_config,
        source=source,
        reading=printed_reading,
        filename="ja_2023.pdf",
        sha256="1" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/ja_2023.pdf",
        document_title="Jahresabschluss 2023",
    )
    load_holdings_reading(
        conn,
        instance=instance,
        org_config=org_config,
        source=source,
        reading=inferred_reading,
        filename="plan_2027.pdf",
        sha256="2" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2027.pdf",
        document_title="Haushaltsplan 2027",
    )

    rel = release(
        conn,
        instance,
        released_by="tester",
        out_dir=tmp_path / "rel_l4_basis",
        released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
    )
    verbund = get_organisation(conn, "991620000001", "verbundwerk-gmbh", release=rel.label)
    fact = verbund["facts"][0]
    assert fact["value"] == "150000"
    assert fact["basis_inferred"] is False
    by_sha = {r["document_sha256"]: r for r in fact["readings"]}
    assert by_sha["1" * 64]["basis_inferred"] is False
    assert by_sha["2" * 64]["basis_inferred"] is True

    written = freeze_release(
        conn, tmp_path / "api_l4_basis", release=rel.label, spec_path=SPEC_API_PATH
    )
    assert len(written) == 10


def test_r4_l1_release_refuses_when_config_differs_from_core_tables(tmp_path: Path) -> None:
    """R4 LOW-1: releasing after editing organisations.toml without reloading raises ReleaseError."""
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
        sha256="1" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )

    # Case A: rename a key in organisations.toml without reloading -> facts reference old key
    renamed_toml = _TRANSFER_ORGS_TOML.replace("verbundwerk-gmbh", "verbundwerk-neu-gmbh")
    inst_renamed, _cfg_r, _src_r = _setup_transfer_instance(tmp_path, orgs_toml=renamed_toml)
    with pytest.raises(ReleaseError, match=r"load"):
        release(
            conn,
            inst_renamed,
            released_by="tester",
            out_dir=tmp_path / "rel_stale_key",
            released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
        )

    # Case B: edit valid_from on an org in organisations.toml without reloading
    edited_period_toml = _TRANSFER_ORGS_TOML.replace(
        'key = "holding-gmbh"\nkind = "company"',
        'key = "holding-gmbh"\nkind = "company"\nvalid_from = "2018-01-01"',
    )
    inst_period, _cfg_p, _src_p = _setup_transfer_instance(tmp_path, orgs_toml=edited_period_toml)
    with pytest.raises(ReleaseError, match=r"load"):
        release(
            conn,
            inst_period,
            released_by="tester",
            out_dir=tmp_path / "rel_stale_period",
            released_at=datetime(2026, 12, 26, 12, 5, tzinfo=UTC),
        )


def test_r4_l8_reloading_checks_only_document_does_not_hit_unique_key(tmp_path: Path) -> None:
    """R4 LOW-8: reloading a document that has sum checks but zero facts clears prior sum_check rows."""
    instance, org_config, source = _setup_transfer_instance(tmp_path)
    db = _InMemoryHoldingsDB()
    conn = db.connection()
    checks_only = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=40,
        facts=(),
        sum_checks=(
            HoldingsSumCheck(
                overview="nr17_total_debt",
                check_kind="total_debt_i",
                subject="total_debt_i:2025",
                fiscal_year=2025,
                printed_value=Decimal("4000000"),
                computed_value=Decimal("4000000"),
                tolerance=Decimal("10000"),
                status="exact",
                page=33,
            ),
        ),
    )
    first = load_holdings_reading(
        conn,
        instance=instance,
        org_config=org_config,
        source=source,
        reading=checks_only,
        filename="checks_only_2025.pdf",
        sha256="8" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/checks_only_2025.pdf",
        document_title="Checks Only 2025",
    )
    assert first.action == "loaded"
    second = load_holdings_reading(
        conn,
        instance=instance,
        org_config=org_config,
        source=source,
        reading=checks_only,
        filename="checks_only_2025.pdf",
        sha256="8" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/checks_only_2025.pdf",
        document_title="Checks Only 2025",
    )
    assert second.action == "reloaded"
    assert len(db.sum_checks) == 1


def test_r4_m3_req4_behaviours_actual_vs_plan_evidence_rollforward_holder_and_nr17(
    tmp_path: Path,
) -> None:
    """R4 MED-3: kills mutants m12, m21, m11, m7, m18 and m19 for Req 4."""
    instance, org_config, source = _setup_transfer_instance(tmp_path)
    db = _InMemoryHoldingsDB()
    conn = db.connection()

    plan_2026 = HoldingsReading(
        document_kind="budget_plan",
        document_year=2026,
        pages=50,
        facts=(
            # m12: plan reading for 2025 result
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="result",
                basis="plan",
                value=Decimal("200000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr14_financial_position",
                page=21,
            ),
            # m18: holder-specific payment with page evidence (m21)
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="holder_payment",
                basis="plan",
                value=Decimal("50000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr13_overview",
                page=20,
                holder_specific=True,
            ),
            # m11: loan roll-forward terms (1000 + 250 - 100 = 1150, NOT 9999!)
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section=None,
                fiscal_year=2025,
                metric="loans_opening",
                basis="plan",
                value=Decimal("1000000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr15_loans",
                page=22,
            ),
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section=None,
                fiscal_year=2025,
                metric="loans_borrowing",
                basis="plan",
                value=Decimal("250000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr15_loans",
                page=22,
            ),
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section=None,
                fiscal_year=2025,
                metric="loans_repayment",
                basis="plan",
                value=Decimal("100000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr15_loans",
                page=22,
            ),
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section=None,
                fiscal_year=2025,
                metric="loans",
                basis="plan",
                value=Decimal("9999000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr15_loans",
                page=22,
            ),
            # m19: municipality-wide Nr. 17 total
            HoldingsFact(
                printed_name="",
                section=None,
                fiscal_year=2025,
                metric="total_debt_i",
                basis="plan",
                value=Decimal("4200000"),
                unit="EUR",
                precision_eur=10_000,
                overview="nr17_total_debt",
                page=25,
                is_municipality_total=True,
            ),
        ),
        sum_checks=(
            # Tampered loan_rollforward check claiming exact on 9,999,000 (true sum is 1,150,000!)
            HoldingsSumCheck(
                overview="nr15_loans",
                check_kind="loan_rollforward",
                subject="Verbundwerk GmbH:2025",
                fiscal_year=2025,
                printed_value=Decimal("9999000"),
                computed_value=Decimal("9999000"),
                tolerance=Decimal("1000"),
                status="exact",
                page=22,
            ),
        ),
    )
    supp_2026 = HoldingsReading(
        document_kind="supplementary_budget",
        document_year=2026,
        pages=20,
        facts=(
            # m7: supplementary budget 2026 beats budget_plan 2026 for basis="plan"
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="result",
                basis="plan",
                value=Decimal("240000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr14_financial_position",
                page=14,
            ),
        ),
    )
    accounts_2025 = HoldingsReading(
        document_kind="annual_accounts",
        document_year=2025,
        pages=0,
        source_lines=100,
        facts=(
            # m12: actual reading for same year/metric stays separate from plan; m21: source_line preserved!
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="result",
                basis="actual",
                value=Decimal("180000"),
                unit="EUR",
                precision_eur=1000,
                overview="annex44_overview",
                source_line=42,
            ),
        ),
    )

    for rdg, fn, sha, url, title in (
        (
            plan_2026,
            "plan_2026.pdf",
            "1" * 64,
            "https://nord.example.invalid/plan_2026.pdf",
            "Plan 2026",
        ),
        (
            supp_2026,
            "supp_2026.pdf",
            "2" * 64,
            "https://nord.example.invalid/supp_2026.pdf",
            "Supp 2026",
        ),
        (
            accounts_2025,
            "ja_2025.csv",
            "3" * 64,
            "https://nord.example.invalid/ja_2025.csv",
            "JA 2025",
        ),
    ):
        load_holdings_reading(
            conn,
            instance=instance,
            org_config=org_config,
            source=source,
            reading=rdg,
            filename=fn,
            sha256=sha,
            file_bytes=1024,
            fetched_at="2026-12-26",
            official_url=url,
            document_title=title,
        )

    rel = release(
        conn,
        instance,
        released_by="tester",
        out_dir=tmp_path / "rel_m3",
        released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
    )

    verbund = get_organisation(conn, "991620000001", "verbundwerk-gmbh", release=rel.label)
    facts_by_key = {(f["fiscal_year"], f["metric"], f["basis"]): f for f in verbund["facts"]}

    # m12: actual and plan remain two separate entries (never merged)
    assert (2025, "result", "actual") in facts_by_key
    assert (2025, "result", "plan") in facts_by_key
    assert facts_by_key[(2025, "result", "actual")]["value"] == "180000"
    assert facts_by_key[(2025, "result", "actual")]["conflict_status"] == "single"

    # m7: supplementary budget 2026 (240,000) beats original plan 2026 (200,000)
    assert facts_by_key[(2025, "result", "plan")]["value"] == "240000"
    assert facts_by_key[(2025, "result", "plan")]["conflict_status"] == "differs"

    # m18: holder_key preserved on holder_specific fact
    pay_fact = facts_by_key[(2025, "holder_payment", "plan")]
    assert pay_fact["holder_key"] == "stadt-nord"

    # m21: page and source_line preserved through published table into API answer
    assert pay_fact["selected"]["page"] == 20
    assert pay_fact["selected"]["source_line"] is None
    assert facts_by_key[(2025, "result", "actual")]["selected"]["page"] is None
    assert facts_by_key[(2025, "result", "actual")]["selected"]["source_line"] == 42

    # m11: loan_rollforward recomputed from stored facts -> tampered verdict flipped to failed!
    roll_chk = next(c for c in verbund["checks"] if c["check_kind"] == "loan_rollforward")
    assert roll_chk["computed_value"] == "1150000"
    assert roll_chk["status"] == "failed"

    # m19: Nr. 17 municipality total loaded, released and returned on reporting municipality
    muni = get_organisation(conn, "991620000001", "stadt-nord", release=rel.label)
    muni_facts = {(f["fiscal_year"], f["metric"], f["basis"]): f for f in muni["facts"]}
    assert muni_facts[(2025, "total_debt_i", "plan")]["value"] == "4200000"


def test_rv1_med1_foreign_municipality_org_name_does_not_lock_out_second_municipality(
    tmp_path: Path,
) -> None:
    """MED-1: A's holdings load naming co-holder B as 'Stadt ...' must not poison core.area for B."""
    nord_dir = tmp_path / "nord"
    sued_dir = tmp_path / "sued"
    nord_dir.mkdir()
    sued_dir.mkdir()

    (nord_dir / "instance.toml").write_text(
        _TRANSFER_INSTANCE_TOML.format(state="SH"), encoding="utf-8"
    )
    nord_orgs = """
[[organisations]]
key = "stadt-nord"
kind = "municipality"
name = "Gemeinde Nordhausen-Muster"
purpose_de = "Musterkommune Nord."
purpose_en = "Invented municipality North."
seat_ars = "991620000001"
area_ars = "991620000001"

[[organisations]]
key = "stadt-sued"
kind = "municipality"
name = "Stadt Suedhausen-Muster"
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
"""
    (nord_dir / "organisations.toml").write_text(nord_orgs, encoding="utf-8")

    sued_instance = """
state = "SH"

[area]
ars = "991620000002"
name = "Suedhausen-Muster"
level = "municipality"

[project]
name = "Transfer Test Platform"

[datasets.beteiligungen]
title = "Beteiligungen Suedhausen-Muster"
description = "Second municipality transfer test holdings dataset."
licence = "CC-BY-4.0"
cadence = "yearly"
"""
    sued_orgs = """
[[organisations]]
key = "stadt-sued"
kind = "municipality"
name = "Stadt Suedhausen-Muster"
purpose_de = "Musterkommune Süd."
purpose_en = "Invented municipality South."
seat_ars = "991620000002"
area_ars = "991620000002"

[[organisations]]
key = "stadt-nord"
kind = "municipality"
name = "Gemeinde Nordhausen-Muster"
purpose_de = "Musterkommune Nord."
purpose_en = "Invented municipality North."
seat_ars = "991620000001"
area_ars = "991620000001"

[[organisations]]
key = "verbundwerk-gmbh"
register_key = "Amtsgericht Musterstadt HRB 1001"
kind = "company"
name = "Verbundwerk Nord-Süd GmbH"
purpose_de = "Gemeinsame Energiegesellschaft (Sicht Süd)."
purpose_en = "Joint energy utility (South view)."
seat_ars = "991620000001"
aliases = ["Verbundwerk GmbH"]

[[relations]]
holder = "stadt-sued"
held = "verbundwerk-gmbh"
kind = "share"
share_pct = "40"
capital_eur = 400000

[[relations]]
holder = "stadt-nord"
held = "verbundwerk-gmbh"
kind = "share"
share_pct = "60"
capital_eur = 600000
"""
    (sued_dir / "instance.toml").write_text(sued_instance, encoding="utf-8")
    (sued_dir / "organisations.toml").write_text(sued_orgs, encoding="utf-8")

    nord_inst = load_instance(nord_dir)
    nord_cfg = load_organisations_config(nord_dir / "organisations.toml")
    sued_inst = load_instance(sued_dir)
    sued_cfg = load_organisations_config(sued_dir / "organisations.toml")

    nord_src = HoldingsSourceConfig(
        id="nord_holdings",
        title="Beteiligungen Nord",
        publisher="Gemeinde Nordhausen-Muster",
        address="https://nord.example.invalid/finanzen",
        licence="CC-BY-4.0",
        terms=None,
        reader="budget_pdf.holdings",
        reader_target="budget_pdf.holdings:read_holdings_overviews",
        documents_by_filename={},
    )
    sued_src = HoldingsSourceConfig(
        id="sued_holdings",
        title="Beteiligungen Süd",
        publisher="Stadt Suedhausen-Muster",
        address="https://sued.example.invalid/finanzen",
        licence="CC-BY-4.0",
        terms=None,
        reader="budget_pdf.holdings",
        reader_target="budget_pdf.holdings:read_holdings_overviews",
        documents_by_filename={},
    )

    reading = HoldingsReading(
        document_kind="annual_accounts",
        document_year=2025,
        pages=10,
        facts=(
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="capital",
                basis="actual",
                value=Decimal("1000000"),
                unit="EUR",
                precision_eur=1000,
                overview="annex44_overview",
                page=5,
            ),
        ),
    )

    db = _InMemoryHoldingsDB()
    conn = cast(Any, _FakeConnection(db))

    # 1. Nord loads FIRST (before Sued exists in core.area): must NOT create a core.area row for Sued!
    load_holdings_reading(
        conn,
        instance=nord_inst,
        org_config=nord_cfg,
        source=nord_src,
        reading=reading,
        filename="nord_ja_2025.pdf",
        sha256="a" * 64,
        file_bytes=2048,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/ja_2025.pdf",
        document_title="Jahresabschluss Nord 2025",
    )
    assert sorted(a["ars"] for a in db.areas.values()) == ["991620000001"]

    # Nord can already release and publish Sued's area_ars even before Sued loads!
    nord_rel = release(
        conn,
        nord_inst,
        released_by="tester",
        out_dir=tmp_path / "rel_nord",
        released_at=datetime(2026, 12, 26, 10, 0, tzinfo=UTC),
    )
    sued_in_nord = get_organisation(conn, "991620000001", "stadt-sued", release=nord_rel.label)
    assert sued_in_nord["current"]["area_ars"] == "991620000002"
    assert sued_in_nord["current"]["name"] == "Stadt Suedhausen-Muster"

    # 2. Sued loads SECOND with [area].name = "Suedhausen-Muster" != "Stadt Suedhausen-Muster"!
    load_holdings_reading(
        conn,
        instance=sued_inst,
        org_config=sued_cfg,
        source=sued_src,
        reading=reading,
        filename="sued_ja_2025.pdf",
        sha256="b" * 64,
        file_bytes=2048,
        fetched_at="2026-12-26",
        official_url="https://sued.example.invalid/ja_2025.pdf",
        document_title="Jahresabschluss Sued 2025",
    )
    areas_by_ars = {a["ars"]: a["name"] for a in db.areas.values()}
    assert areas_by_ars == {
        "991620000001": "Nordhausen-Muster",
        "991620000002": "Suedhausen-Muster",
    }

    sued_rel = release(
        conn,
        sued_inst,
        released_by="tester",
        out_dir=tmp_path / "rel_sued",
        released_at=datetime(2026, 12, 26, 11, 0, tzinfo=UTC),
    )
    nord_in_sued = get_organisation(conn, "991620000002", "stadt-nord", release=sued_rel.label)
    assert nord_in_sued["current"]["area_ars"] == "991620000001"
    assert nord_in_sued["current"]["name"] == "Gemeinde Nordhausen-Muster"


def test_rv1_low3_release_refuses_stale_fact_and_relation_keys_absent_from_config(
    tmp_path: Path,
) -> None:
    """LOW-3 (mutant i): release() raises ReleaseError if loaded facts or relations reference a removed key."""
    inst_dir = tmp_path / "inst"
    inst_dir.mkdir()
    (inst_dir / "instance.toml").write_text(
        _TRANSFER_INSTANCE_TOML.format(state="SH"), encoding="utf-8"
    )
    full_orgs = """
[[organisations]]
key = "stadt-nord"
kind = "municipality"
name = "Nordhausen-Muster"
purpose_de = "Musterkommune Nord."
purpose_en = "Invented municipality North."
seat_ars = "991620000001"
area_ars = "991620000001"

[[organisations]]
key = "verbundwerk-gmbh"
kind = "company"
name = "Verbundwerk GmbH"
purpose_de = "Energie."
purpose_en = "Energy."
seat_ars = "991620000001"

[[relations]]
holder = "stadt-nord"
held = "verbundwerk-gmbh"
kind = "share"
share_pct = "100"
"""
    (inst_dir / "organisations.toml").write_text(full_orgs, encoding="utf-8")
    instance = load_instance(inst_dir)
    org_config = load_organisations_config(inst_dir / "organisations.toml")
    source = HoldingsSourceConfig(
        id="nord_holdings",
        title="Beteiligungen Nord",
        publisher="Nordhausen-Muster",
        address="https://nord.example.invalid/finanzen",
        licence="CC-BY-4.0",
        terms=None,
        reader="budget_pdf.holdings",
        reader_target="budget_pdf.holdings:read_holdings_overviews",
        documents_by_filename={},
    )
    reading = HoldingsReading(
        document_kind="annual_accounts",
        document_year=2025,
        pages=5,
        facts=(
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2025,
                metric="capital",
                basis="actual",
                value=Decimal("500000"),
                unit="EUR",
                precision_eur=1000,
                overview="annex44_overview",
                page=2,
            ),
        ),
    )

    db = _InMemoryHoldingsDB()
    conn = cast(Any, _FakeConnection(db))
    load_holdings_reading(
        conn,
        instance=instance,
        org_config=org_config,
        source=source,
        reading=reading,
        filename="ja_2025.pdf",
        sha256="c" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/ja_2025.pdf",
        document_title="JA 2025",
    )

    # Now remove verbundwerk-gmbh from organisations.toml without re-loading the DB.
    trimmed_orgs = """
[[organisations]]
key = "stadt-nord"
kind = "municipality"
name = "Nordhausen-Muster"
purpose_de = "Musterkommune Nord."
purpose_en = "Invented municipality North."
seat_ars = "991620000001"
area_ars = "991620000001"
"""
    (inst_dir / "organisations.toml").write_text(trimmed_orgs, encoding="utf-8")

    with pytest.raises(ReleaseError, match="verbundwerk-gmbh"):
        release(
            conn,
            instance,
            released_by="tester",
            out_dir=tmp_path / "rel_stale",
            released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
        )


def test_rv1_low3_later_plan_year_beats_earlier_plan_year_and_period_links_match(
    tmp_path: Path,
) -> None:
    """LOW-3 (mutants r & p): later budget_plan year wins selection; facts link to matching org period."""
    inst_dir = tmp_path / "inst"
    inst_dir.mkdir()
    (inst_dir / "instance.toml").write_text(
        _TRANSFER_INSTANCE_TOML.format(state="SH"), encoding="utf-8"
    )
    orgs_toml = """
[[organisations]]
key = "stadt-nord"
kind = "municipality"
name = "Nordhausen-Muster"
purpose_de = "Musterkommune Nord."
purpose_en = "Invented municipality North."
seat_ars = "991620000001"
area_ars = "991620000001"

[[organisations]]
key = "stadtwerke"
kind = "municipal_enterprise"
name = "Stadtwerke Nord"
purpose_de = "Eigenbetrieb bis 2023."
purpose_en = "Enterprise through 2023."
seat_ars = "991620000001"
valid_to = "2023-12-31"

[[organisations]]
key = "stadtwerke"
kind = "public_institution"
name = "Stadtwerke Nord"
purpose_de = "AöR ab 2024."
purpose_en = "Institution from 2024."
seat_ars = "991620000001"
valid_from = "2024-01-01"
"""
    (inst_dir / "organisations.toml").write_text(orgs_toml, encoding="utf-8")
    instance = load_instance(inst_dir)
    org_config = load_organisations_config(inst_dir / "organisations.toml")
    source = HoldingsSourceConfig(
        id="nord_holdings",
        title="Beteiligungen Nord",
        publisher="Nordhausen-Muster",
        address="https://nord.example.invalid/finanzen",
        licence="CC-BY-4.0",
        terms=None,
        reader="budget_pdf.holdings",
        reader_target="budget_pdf.holdings:read_holdings_overviews",
        documents_by_filename={},
    )

    plan_2024 = HoldingsReading(
        document_kind="budget_plan",
        document_year=2024,
        pages=20,
        facts=(
            HoldingsFact(
                printed_name="Stadtwerke Nord",
                section="I. Sondervermögen",
                fiscal_year=2023,
                metric="result",
                basis="actual",
                value=Decimal("50000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr14_financial_position",
                page=12,
            ),
            HoldingsFact(
                printed_name="Stadtwerke Nord",
                section="IV. Anstalten",
                fiscal_year=2025,
                metric="result",
                basis="plan",
                value=Decimal("100000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr14_financial_position",
                page=12,
            ),
        ),
    )
    plan_2025 = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=20,
        facts=(
            HoldingsFact(
                printed_name="Stadtwerke Nord",
                section="IV. Anstalten",
                fiscal_year=2025,
                metric="result",
                basis="plan",
                value=Decimal("140000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr14_financial_position",
                page=14,
            ),
        ),
    )

    db = _InMemoryHoldingsDB()
    conn = cast(Any, _FakeConnection(db))
    for rdg, fn, sha, url, title in (
        (
            plan_2024,
            "plan_2024.pdf",
            "d" * 64,
            "https://nord.example.invalid/plan_2024.pdf",
            "Plan 2024",
        ),
        (
            plan_2025,
            "plan_2025.pdf",
            "e" * 64,
            "https://nord.example.invalid/plan_2025.pdf",
            "Plan 2025",
        ),
    ):
        load_holdings_reading(
            conn,
            instance=instance,
            org_config=org_config,
            source=source,
            reading=rdg,
            filename=fn,
            sha256=sha,
            file_bytes=1024,
            fetched_at="2026-12-26",
            official_url=url,
            document_title=title,
        )

    # Mutant p: 2023 fact links to the <=2023-12-31 municipal_enterprise period; 2025 fact to >=2024-01-01!
    org_by_id = db.organisations
    fact_2023 = next(f for f in db.holding_facts.values() if f["fiscal_year"] == 2023)
    fact_2025 = next(f for f in db.holding_facts.values() if f["fiscal_year"] == 2025)
    assert org_by_id[fact_2023["organisation_id"]]["kind"] == "municipal_enterprise"
    assert org_by_id[fact_2025["organisation_id"]]["kind"] == "public_institution"

    # Mutant r: later budget_plan (2025, value 140,000) beats earlier budget_plan (2024, value 100,000)!
    rel = release(
        conn,
        instance,
        released_by="tester",
        out_dir=tmp_path / "rel_plan_order",
        released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
    )
    sw = get_organisation(conn, "991620000001", "stadtwerke", release=rel.label)
    plan_2025_fact = next(
        f for f in sw["facts"] if f["fiscal_year"] == 2025 and f["basis"] == "plan"
    )
    assert plan_2025_fact["value"] == "140000"
    assert plan_2025_fact["conflict_status"] == "differs"
    assert plan_2025_fact["selected"]["document_year"] == 2025
    assert len(plan_2025_fact["readings"]) == 2


def test_bt_overviews_low9_documents_entry_without_path_raises(tmp_path: Path) -> None:
    """LOW-9: load.documents entry missing 'path' (or malformed) fails with a clear sentence."""
    from beteiligungen.instance import load_holdings_source
    from malenter.instance import InstanceConfigError

    inst_dir = tmp_path / "inst"
    (inst_dir / "sources").mkdir(parents=True)
    (inst_dir / "sources" / "holdings.toml").write_text(
        """
id = "nord_holdings"
dataset = "beteiligungen"
title = "Beteiligungen Nord"
publisher = "Nordhausen-Muster"
address = "https://nord.example.invalid/finanzen"

[load]
reader = "budget_pdf.holdings"

[[load.documents]]
title = "Haushaltsplan 2025 ohne Pfad"
official_url = "https://nord.example.invalid/plan_2025.pdf"
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"load\.documents\[0\]\.path"):
        load_holdings_source(inst_dir, "holdings")

    # Non-list load.documents also raises a clear sentence
    (inst_dir / "sources" / "holdings_bad_list.toml").write_text(
        """
id = "nord_holdings"
dataset = "beteiligungen"
title = "Beteiligungen Nord"
publisher = "Nordhausen-Muster"
address = "https://nord.example.invalid/finanzen"

[load]
reader = "budget_pdf.holdings"
documents = "not-a-list"
""",
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError, match=r"load\.documents"):
        load_holdings_source(inst_dir, "holdings_bad_list")


def test_bt_overviews_unstated_selection_beaten_by_printed_actual_and_plan() -> None:
    """Req 2: a printed actual and a printed plan beat unstated; unstated-only wins its own slot."""
    items = [
        # Case A: printed actual (2024 accounts) beats unstated (2025 plan) for 2023 equity
        FactSelectionInput(
            row_id=1,
            ars="991620000001",
            organisation_key="verbundwerk-gmbh",
            holder_key=None,
            fiscal_year=2023,
            metric="equity",
            basis="unstated",
            value=Decimal("100000"),
            overview="nr14_financial_position",
            document_year=2025,
            document_kind="budget_plan",
            document_sha256="a" * 64,
            page=10,
            source_line=None,
            basis_inferred=False,
        ),
        FactSelectionInput(
            row_id=2,
            ars="991620000001",
            organisation_key="verbundwerk-gmbh",
            holder_key=None,
            fiscal_year=2023,
            metric="equity",
            basis="actual",
            value=Decimal("115000"),
            overview="annex44_overview",
            document_year=2024,
            document_kind="annual_accounts",
            document_sha256="b" * 64,
            page=35,
            source_line=None,
            basis_inferred=False,
        ),
        # Case B: printed plan beats unstated for 2026 loans
        FactSelectionInput(
            row_id=3,
            ars="991620000001",
            organisation_key="verbundwerk-gmbh",
            holder_key=None,
            fiscal_year=2026,
            metric="loans",
            basis="unstated",
            value=Decimal("500000"),
            overview="nr14_financial_position",
            document_year=2026,
            document_kind="budget_plan",
            document_sha256="c" * 64,
            page=71,
            source_line=None,
            basis_inferred=False,
        ),
        FactSelectionInput(
            row_id=4,
            ars="991620000001",
            organisation_key="verbundwerk-gmbh",
            holder_key=None,
            fiscal_year=2026,
            metric="loans",
            basis="plan",
            value=Decimal("520000"),
            overview="nr15_loans",
            document_year=2026,
            document_kind="budget_plan",
            document_sha256="c" * 64,
            page=72,
            source_line=None,
            basis_inferred=False,
        ),
        # Case C: unstated-only for 2024 equity -> selected=True
        FactSelectionInput(
            row_id=5,
            ars="991620000001",
            organisation_key="verbundwerk-gmbh",
            holder_key=None,
            fiscal_year=2024,
            metric="equity",
            basis="unstated",
            value=Decimal("200000"),
            overview="nr14_financial_position",
            document_year=2025,
            document_kind="budget_plan",
            document_sha256="a" * 64,
            page=10,
            source_line=None,
            basis_inferred=False,
        ),
    ]
    selected_by_id, status_by_id, conflict_checks = resolve_fact_selections(items)

    # Case A: actual (2) wins over unstated (1); conflict recorded as differs
    assert selected_by_id[2] is True
    assert selected_by_id[1] is False
    assert status_by_id[2] == "differs"
    assert status_by_id[1] == "differs"

    # Case B: plan (4) wins over unstated (3); conflict recorded as differs
    assert selected_by_id[4] is True
    assert selected_by_id[3] is False
    assert status_by_id[4] == "differs"
    assert status_by_id[3] == "differs"

    # Case C: unstated-only (5) wins as single
    assert selected_by_id[5] is True
    assert status_by_id[5] == "single"

    by_subj = {c.subject: c for c in conflict_checks}
    assert "verbundwerk-gmbh:2023:equity:actual" in by_subj
    assert "verbundwerk-gmbh:2026:loans:plan" in by_subj


def test_bt_overviews_footnote_unstated_and_low8_outside_period_round_trip(tmp_path: Path) -> None:
    """Reqs 1, 2 & LOW-8: footnote, unstated note, and outside-period notes round-trip through release & freeze."""
    inst_dir = tmp_path / "inst"
    inst_dir.mkdir()
    (inst_dir / "instance.toml").write_text(
        _TRANSFER_INSTANCE_TOML.format(state="SH"), encoding="utf-8"
    )
    orgs_toml = """
[[organisations]]
key = "stadt-nord"
kind = "municipality"
name = "Nordhausen-Muster"
purpose_de = "Musterkommune Nord."
purpose_en = "Invented municipality North."
seat_ars = "991620000001"
area_ars = "991620000001"

[[organisations]]
key = "stadtwerke-eb"
kind = "municipal_enterprise"
name = "Stadtwerke Nord Eigenbetrieb"
purpose_de = "Eigenbetrieb bis 31.12.2023."
purpose_en = "Enterprise until 2023-12-31."
seat_ars = "991620000001"
valid_to = "2023-12-31"

[[organisations]]
key = "stadtwerke-aoer"
kind = "public_institution"
name = "Stadtwerke Nord AöR"
purpose_de = "AöR ab 01.01.2024."
purpose_en = "Institution from 2024-01-01."
seat_ars = "991620000001"
valid_from = "2024-01-01"

[[organisations]]
key = "pausen-gmbh"
kind = "company"
name = "Pausen GmbH"
purpose_de = "Erste Phase."
purpose_en = "First phase."
valid_from = "2018-01-01"
valid_to = "2020-12-31"

[[organisations]]
key = "pausen-gmbh"
kind = "company"
name = "Pausen GmbH"
purpose_de = "Zweite Phase."
purpose_en = "Second phase."
valid_from = "2023-01-01"
"""
    (inst_dir / "organisations.toml").write_text(orgs_toml, encoding="utf-8")
    instance = load_instance(inst_dir)
    org_config = load_organisations_config(inst_dir / "organisations.toml")
    source = HoldingsSourceConfig(
        id="nord_holdings",
        title="Beteiligungen Nord",
        publisher="Nordhausen-Muster",
        address="https://nord.example.invalid/finanzen",
        licence="CC-BY-4.0",
        terms=None,
        reader="budget_pdf.holdings",
        reader_target="budget_pdf.holdings:read_holdings_overviews",
        documents_by_filename={},
    )

    reading = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=40,
        facts=(
            # Inside period, unstated + footnote
            HoldingsFact(
                printed_name="Stadtwerke Nord Eigenbetrieb",
                section="I. Sondervermögen",
                fiscal_year=2021,
                metric="equity",
                basis="unstated",
                value=Decimal("-784000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr14_financial_position",
                page=66,
                footnote="Es handelt sich um vorläufige Werte",
            ),
            # LOW-8 after valid_to (2024 > 2023-12-31) with explicit plan
            HoldingsFact(
                printed_name="Stadtwerke Nord Eigenbetrieb",
                section="I. Sondervermögen",
                fiscal_year=2024,
                metric="loans",
                basis="plan",
                value=Decimal("0"),
                unit="EUR",
                precision_eur=1000,
                overview="nr15_loans",
                page=67,
                footnote="Auflösung zum 31.12.2023",
            ),
            # LOW-8 before valid_from (2023 < 2024-01-01) with unstated -> BOTH notes combined!
            HoldingsFact(
                printed_name="Stadtwerke Nord AöR",
                section="IV. Anstalten",
                fiscal_year=2023,
                metric="equity",
                basis="unstated",
                value=Decimal("100000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr14_financial_position",
                page=66,
            ),
            # LOW-8 inside gap between 2018-2020 and 2023+ (fiscal_year=2021)
            HoldingsFact(
                printed_name="Pausen GmbH",
                section="III. Gesellschaften",
                fiscal_year=2021,
                metric="result",
                basis="actual",
                value=Decimal("10000"),
                unit="EUR",
                precision_eur=1000,
                overview="annex44_overview",
                page=35,
            ),
            # Inside second period of Pausen GmbH (2024 >= 2023-01-01) -> note is None
            HoldingsFact(
                printed_name="Pausen GmbH",
                section="III. Gesellschaften",
                fiscal_year=2024,
                metric="result",
                basis="actual",
                value=Decimal("25000"),
                unit="EUR",
                precision_eur=1000,
                overview="annex44_overview",
                page=35,
            ),
        ),
    )

    db = _InMemoryHoldingsDB()
    conn = cast(Any, _FakeConnection(db))
    load_holdings_reading(
        conn,
        instance=instance,
        org_config=org_config,
        source=source,
        reading=reading,
        filename="plan_2025.pdf",
        sha256="f" * 64,
        file_bytes=2048,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )

    rel = release(
        conn,
        instance,
        released_by="tester",
        out_dir=tmp_path / "rel_notes",
        released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
    )
    assert rel.facts == 5

    # Freeze and validate every answer against spec/api/beteiligungen.openapi.yaml
    frozen_dir = tmp_path / "frozen"
    written = freeze_release(conn, frozen_dir, release=rel.label, spec_path=SPEC_API_PATH)
    assert len(written) == 6

    eb_payload = json.loads(
        (frozen_dir / "v1/organisations/991620000001/stadtwerke-eb.json").read_text("utf-8")
    )
    eb_facts = {(f["fiscal_year"], f["metric"]): f for f in eb_payload["facts"]}
    eq_2021 = eb_facts[(2021, "equity")]
    assert eq_2021["basis"] == "unstated"
    assert eq_2021["footnote"] == "Es handelt sich um vorläufige Werte"
    assert eq_2021["selected"]["footnote"] == "Es handelt sich um vorläufige Werte"
    assert eq_2021["note"] is not None
    assert "Plan-" in eq_2021["note"] and "Ist-" in eq_2021["note"]
    assert "31.12.2023" not in eq_2021["note"]

    loans_2024 = eb_facts[(2024, "loans")]
    assert loans_2024["footnote"] == "Auflösung zum 31.12.2023"
    assert loans_2024["note"] is not None
    assert "31.12.2023" in loans_2024["note"]
    assert "2024" in loans_2024["note"]

    aoer_payload = json.loads(
        (frozen_dir / "v1/organisations/991620000001/stadtwerke-aoer.json").read_text("utf-8")
    )
    aoer_2023 = aoer_payload["facts"][0]
    assert aoer_2023["basis"] == "unstated"
    assert aoer_2023["note"] is not None
    assert "Plan-" in aoer_2023["note"] and "01.01.2024" in aoer_2023["note"]

    pausen_payload = json.loads(
        (frozen_dir / "v1/organisations/991620000001/pausen-gmbh.json").read_text("utf-8")
    )
    pausen_facts = {f["fiscal_year"]: f for f in pausen_payload["facts"]}
    assert pausen_facts[2021]["note"] is not None
    assert "außerhalb" in pausen_facts[2021]["note"]
    assert pausen_facts[2024]["note"] is None


def test_rv1_med4_release_refuses_pre_upgrade_inferred_actual_rows(tmp_path: Path) -> None:
    """MED-4: release() refuses pre-0038 guessed actual rows outside Nr. 16 and tells operator to reload."""
    instance, org_config, source = _setup_transfer_instance(tmp_path)
    db = _InMemoryHoldingsDB()
    conn = db.connection()
    # Exactly what the pre-0038 reader wrote for an unlabelled Nr. 13 year column
    stale_reading = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=20,
        facts=(
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2023,
                metric="holder_payment",
                basis="actual",
                value=Decimal("9000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr13_overview",
                page=64,
                holder_specific=True,
                basis_inferred=True,
            ),
        ),
    )
    load_holdings_reading(
        conn,
        instance=instance,
        org_config=org_config,
        source=source,
        reading=stale_reading,
        filename="plan_2025.pdf",
        sha256="a" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )
    with pytest.raises(ReleaseError, match=r"load.*again"):
        release(
            conn,
            instance,
            released_by="tester",
            out_dir=tmp_path / "rel_stale_actual",
            released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
        )

    # A legitimate Nr. 16 subtable inferred actual (unlabelled Ist column) is still allowed
    db_ok = _InMemoryHoldingsDB()
    conn_ok = db_ok.connection()
    nr16_reading = HoldingsReading(
        document_kind="budget_plan",
        document_year=2025,
        pages=20,
        facts=(
            HoldingsFact(
                printed_name="Verbundwerk GmbH",
                section="III. Gesellschaften",
                fiscal_year=2023,
                metric="investments",
                basis="actual",
                value=Decimal("9000"),
                unit="EUR",
                precision_eur=1000,
                overview="nr16_investments",
                page=66,
                basis_inferred=True,
            ),
        ),
    )
    load_holdings_reading(
        conn_ok,
        instance=instance,
        org_config=org_config,
        source=source,
        reading=nr16_reading,
        filename="plan_2025.pdf",
        sha256="b" * 64,
        file_bytes=1024,
        fetched_at="2026-12-26",
        official_url="https://nord.example.invalid/plan_2025.pdf",
        document_title="Haushaltsplan 2025",
    )
    rel_ok = release(
        conn_ok,
        instance,
        released_by="tester",
        out_dir=tmp_path / "rel_nr16_ok",
        released_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
    )
    assert rel_ok.facts == 1


def test_rv1_med4_freeze_refuses_pre_upgrade_published_release_and_missing_columns(
    tmp_path: Path,
) -> None:
    """MED-4: load_release/freeze_release refuses stale pre-0038 releases with 'release and freeze again'."""
    import psycopg

    from beteiligungen.answers import load_release as load_pub_release

    # Case 1: release cut before 0038 now sits in an upgraded DB with inferred actual & NULL note
    db = _InMemoryHoldingsDB()
    db.published_releases[1] = {
        "release_id": 1,
        "dataset_id": "beteiligungen",
        "label": "2026-12-25.1",
        "released_at": datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
        "licence": "CC-BY-4.0",
        "ars": "991620000001",
        "area_name": "Nordhausen-Muster",
        "note": None,
    }
    db.published_sources.append(
        (
            1,
            "nord_holdings",
            "Beteiligungen",
            "Stadt Nord",
            "https://nord.example.invalid/finanzen",
            "CC-BY-4.0",
        )
    )
    db.published_orgs.append(
        (
            1,
            "stadtwerke-eb",
            None,
            "municipal_enterprise",
            "Eigenbetrieb",
            "Municipal enterprise",
            "Stadtwerke EB",
            "Zweck",
            "Purpose",
            None,
            None,
            None,
            None,
            None,
            date(2023, 12, 31),
        )
    )
    db.published_facts.append(
        (
            1,
            "991620000001",
            "Nordhausen-Muster",
            "stadtwerke-eb",
            None,
            2023,
            "holder_payment",
            "actual",
            Decimal("9000"),
            "EUR",
            1000,
            "nr13_overview",
            "Stadtwerke EB",
            2025,
            "budget_plan",
            "Haushaltsplan 2025",
            "https://nord.example.invalid/plan_2025.pdf",
            "a" * 64,
            64,
            None,
            True,
            "single",
            True,
            None,
            None,
        )
    )
    with pytest.raises(ValueError, match=r"release and freeze again"):
        freeze_release(
            db.connection(), tmp_path / "frozen_stale_1", release="latest", spec_path=SPEC_API_PATH
        )

    # Case 2: pre-0038 release carrying an out-of-period fact (2024 > valid_to 2023-12-31) with NULL note
    db.published_facts[0] = (
        1,
        "991620000001",
        "Nordhausen-Muster",
        "stadtwerke-eb",
        None,
        2024,
        "loans",
        "plan",
        Decimal("0"),
        "EUR",
        1000,
        "nr15_loans",
        "Stadtwerke EB",
        2025,
        "budget_plan",
        "Haushaltsplan 2025",
        "https://nord.example.invalid/plan_2025.pdf",
        "a" * 64,
        67,
        None,
        True,
        "single",
        False,
        None,
        None,
    )
    with pytest.raises(ValueError, match=r"release and freeze again"):
        freeze_release(
            db.connection(), tmp_path / "frozen_stale_2", release="latest", spec_path=SPEC_API_PATH
        )

    # Case 3: pre-0038 database where footnote/note columns do not yet exist (UndefinedColumn)
    class _MissingColCursor:
        def __enter__(self) -> _MissingColCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, params: Sequence[Any] | None = None) -> _FakeResult:
            low = " ".join(query.split()).lower()
            if "from published.release" in low:
                return _FakeResult(
                    [
                        (
                            1,
                            "beteiligungen",
                            "2026-12-25.1",
                            datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
                            "CC-BY-4.0",
                            "991620000001",
                            "Nordhausen-Muster",
                            None,
                        )
                    ]
                )
            if "from published.source" in low:
                return _FakeResult(
                    [
                        (
                            "nord_holdings",
                            "Beteiligungen",
                            "Stadt Nord",
                            "https://nord.example.invalid/finanzen",
                            "CC-BY-4.0",
                        )
                    ]
                )
            if "from published.beteiligungen_fact" in low:
                raise psycopg.errors.UndefinedColumn("column footnote does not exist")
            return _FakeResult([])

    class _MissingColConn:
        def cursor(self) -> _MissingColCursor:
            return _MissingColCursor()

    with pytest.raises(ValueError, match=r"release and freeze again"):
        load_pub_release(cast(Any, _MissingColConn()), "latest")


def test_rv3_low3_inferred_plan_does_not_beat_unstated() -> None:
    """RV3 LOW-3: only a printed actual or printed plan beats unstated; an inferred plan does not."""
    from beteiligungen.release import FactSelectionInput, resolve_fact_selections

    inferred_plan = FactSelectionInput(
        row_id=1,
        ars="991620000001",
        organisation_key="verbundwerk-gmbh",
        holder_key=None,
        fiscal_year=2024,
        metric="result",
        basis="plan",
        basis_inferred=True,
        value=Decimal("100000"),
        overview="nr14_financial_position",
        document_kind="budget_plan",
        document_year=2024,
        document_sha256="1" * 64,
        page=55,
        source_line=None,
    )
    unstated_row = FactSelectionInput(
        row_id=2,
        ars="991620000001",
        organisation_key="verbundwerk-gmbh",
        holder_key=None,
        fiscal_year=2024,
        metric="result",
        basis="unstated",
        basis_inferred=False,
        value=Decimal("110000"),
        overview="nr14_financial_position",
        document_kind="budget_plan",
        document_year=2025,
        document_sha256="2" * 64,
        page=55,
        source_line=None,
    )
    selected, statuses, checks = resolve_fact_selections([inferred_plan, unstated_row])
    assert selected == {1: True, 2: True}
    assert statuses == {1: "single", 2: "single"}
    assert checks == []

    printed_plan = FactSelectionInput(
        row_id=3,
        ars="991620000001",
        organisation_key="verbundwerk-gmbh",
        holder_key=None,
        fiscal_year=2024,
        metric="result",
        basis="plan",
        basis_inferred=False,
        value=Decimal("105000"),
        overview="nr14_financial_position",
        document_kind="budget_plan",
        document_year=2024,
        document_sha256="3" * 64,
        page=55,
        source_line=None,
    )
    selected_p, statuses_p, checks_p = resolve_fact_selections([printed_plan, unstated_row])
    assert selected_p == {3: True, 2: False}
    assert statuses_p == {3: "differs", 2: "differs"}
    assert len(checks_p) == 1
