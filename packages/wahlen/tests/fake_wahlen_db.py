"""Compact in-memory SQL cursor double for ``wahlen`` + ``malenter`` unit tests."""

from __future__ import annotations

import re
from contextlib import nullcontext
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
VOTE_SPEC_PATH = REPO_ROOT / "spec" / "tables" / "wahlen.vote.yaml"


def _vote_share_scale() -> int | None:
    raw = yaml.safe_load(VOTE_SPEC_PATH.read_text(encoding="utf-8"))
    for col in raw["columns"]:
        if col["name"] == "printed_share":
            m = re.fullmatch(r"numeric\(\d+,(\d+)\)", str(col["type"]))
            return int(m.group(1)) if m else None
    return None


def _rec(cols: tuple[str, ...], vals: tuple[Any, ...], **extra: Any) -> dict[str, Any]:
    return {**extra, **dict(zip(cols, vals, strict=True))}


class _FakeResult:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)


class FakeWahlenConn:
    """In-memory store answering ``malenter.load``, ``malenter.areas`` and ``wahlen`` SQL."""

    def __init__(self) -> None:
        self._seq: dict[str, int] = {}
        self.areas: list[dict[str, Any]] = []
        self.area_relations: list[dict[str, Any]] = []
        self.sources: dict[str, dict[str, Any]] = {}
        self.documents: list[dict[str, Any]] = []
        self.elections: list[dict[str, Any]] = []
        self.parties: dict[str, dict[str, Any]] = {}
        self.loads: list[dict[str, Any]] = []
        self.notes: list[dict[str, Any]] = []
        self.contests: list[dict[str, Any]] = []
        self.options: list[dict[str, Any]] = []
        self.units: list[dict[str, Any]] = []
        self.turnouts: dict[tuple[int, int], tuple[Any, ...]] = {}
        self.votes: dict[tuple[int, int], dict[str, Any]] = {}
        self.seats: dict[tuple[int, int, int | None], dict[str, Any]] = {}
        self.places: list[dict[str, Any]] = []
        self.place_units: dict[tuple[int, int], dict[str, Any]] = {}
        self.checks: dict[tuple[int, str], dict[str, Any]] = {}

    def _next_id(self, table: str) -> int:
        self._seq[table] = self._seq.get(table, 0) + 1
        return self._seq[table]

    def transaction(self) -> Any:
        return nullcontext()

    def cursor(self) -> Any:
        return nullcontext(self)

    def _exec_core(self, q: str, params: tuple[Any, ...]) -> _FakeResult | None:
        if "FROM core.area WHERE key_scheme = %s AND key = %s" in q:
            return self._select_area(q, params)
        if "FROM core.area WHERE ars = %s" in q:
            return _FakeResult([(a["id"],) for a in self.areas if a["ars"] == params[0]])
        if "FROM core.area WHERE id = ANY(%s)" in q:
            ids = set(params[0])
            return _FakeResult(
                [(a["id"], a["level"], a["key"]) for a in self.areas if a["id"] in ids]
            )
        if "FROM core.area WHERE id IN (%s, %s)" in q:
            ids = set(params)
            cols = ("id", "level", "key_scheme", "key", "name")
            return _FakeResult([tuple(a[c] for c in cols) for a in self.areas if a["id"] in ids])
        if q.startswith("INSERT INTO core.area "):
            aid = self._next_id("core.area")
            vf, vt = (params[5], params[6]) if "valid_from" in q else (None, None)
            cols = ("level", "key_scheme", "key", "ars", "name")
            self.areas.append(_rec(cols, params[:5], id=aid, valid_from=vf, valid_to=vt))
            return _FakeResult([(aid,)])
        if "FROM core.area_relation" in q or q.startswith("WITH RECURSIVE"):
            if "WHERE parent_id = %s AND child_id = %s" in q:
                p, c, h, vf = params[:4]
                rows = [
                    (r["valid_from"], r["valid_to"])
                    for r in self.area_relations
                    if (r["parent_id"], r["child_id"], r["hierarchy"], r["valid_from"])
                    == (p, c, h, vf)
                ]
                return _FakeResult(rows)
            return _FakeResult([])
        if q.startswith("INSERT INTO core.area_relation "):
            cols = ("parent_id", "child_id", "hierarchy", "valid_from", "valid_to")
            self.area_relations.append(_rec(cols, params))
            return _FakeResult([])
        if q.startswith("INSERT INTO core.source "):
            cols = ("id", "title", "publisher", "address", "licence", "terms")
            self.sources[params[0]] = _rec(cols, params)
            return _FakeResult([])
        if "FROM core.document WHERE sha256 = %s" in q:
            cols = [c.strip() for c in q.split("SELECT ", 1)[1].split(" FROM", 1)[0].split(",")]
            return _FakeResult(
                [tuple(d.get(c) for c in cols) for d in self.documents if d["sha256"] == params[0]]
            )
        if q.startswith("UPDATE core.document SET "):
            doc = next(d for d in self.documents if d["id"] == params[-1])
            set_part = q.split("SET ", 1)[1].split(" WHERE", 1)[0]
            for expr, val in zip(set_part.split(","), params[:-1], strict=True):
                doc[expr.split("=")[0].strip()] = val
            return _FakeResult([])
        if q.startswith("INSERT INTO core.document "):
            did = self._next_id("core.document")
            cols = [c.strip() for c in q.split("(", 1)[1].split(")", 1)[0].split(",")]
            toks = [
                v.strip() for v in q.split("VALUES (", 1)[1].split(") RETURNING", 1)[0].split(",")
            ]
            p_iter = iter(params)
            rec: dict[str, Any] = {"id": did}
            for col, tok in zip(cols, toks, strict=True):
                rec[col] = None if tok.upper() == "NULL" else next(p_iter)
            self.documents.append(rec)
            return _FakeResult([(did,)])
        return None

    def _select_area(self, q: str, params: tuple[Any, ...]) -> _FakeResult:
        ks, key = params[0], params[1]
        rows: list[tuple[Any, ...]] = []
        full_cols = ("id", "level", "key_scheme", "key", "ars", "name", "valid_from", "valid_to")
        for a in self.areas:
            if a["key_scheme"] != ks or a["key"] != key:
                continue
            if "valid_from IS NOT DISTINCT FROM" in q:
                if a["valid_from"] == params[2]:
                    rows.append((a["id"], a["level"], a["name"], a["valid_to"]))
            elif "level <> %s" in q:
                if a["level"] != params[2]:
                    rows.append((a["id"], a["level"]))
            elif "valid_from IS DISTINCT FROM" not in q:
                on_d = params[2] if len(params) >= 3 and "valid_from <=" in q else None
                if on_d is not None and (
                    (a["valid_from"] and a["valid_from"] > on_d)
                    or (a["valid_to"] and a["valid_to"] < on_d)
                ):
                    continue
                rows.append(tuple(a[c] for c in full_cols))
        return _FakeResult(rows)

    def _exec_election(self, q: str, params: tuple[Any, ...]) -> _FakeResult | None:
        if "SELECT id, coverage FROM wahlen.election WHERE slug = %s AND area_id = %s" in q:
            return _FakeResult(
                [
                    (e["id"], e["coverage"])
                    for e in self.elections
                    if e["slug"] == params[0] and e["area_id"] == params[1]
                ]
            )
        if q.startswith("INSERT INTO wahlen.election "):
            eid = self._next_id("wahlen.election")
            cols = (
                "slug",
                "kind",
                "election_date",
                "round",
                "area_id",
                "title",
                "title_en",
                "note_de",
                "note_en",
                "coverage",
            )
            self.elections.append(_rec(cols, params, id=eid, runs_after_id=None))
            return _FakeResult([(eid,)])
        if q.startswith("UPDATE wahlen.election SET runs_after_id = %s"):
            next(x for x in self.elections if x["id"] == params[1])["runs_after_id"] = params[0]
            return _FakeResult([])
        if q.startswith("UPDATE wahlen.election SET kind = %s"):
            cols = (
                "kind",
                "election_date",
                "round",
                "title",
                "title_en",
                "note_de",
                "note_en",
                "coverage",
            )
            next(x for x in self.elections if x["id"] == params[8]).update(_rec(cols, params[:8]))
            return _FakeResult([])
        if "SELECT id, slug, election_date, round FROM wahlen.election" in q:
            es = sorted(
                (e for e in self.elections if e["area_id"] == params[0] and e["kind"] == params[1]),
                key=lambda e: (e["election_date"], e["round"], e["slug"]),
            )
            return _FakeResult([(e["id"], e["slug"], e["election_date"], e["round"]) for e in es])
        if "FROM wahlen.election WHERE area_id = %s" in q:
            es = [e for e in self.elections if e["area_id"] == params[0]]
            if "slug = ANY(%s)" in q:
                es = [e for e in es if e["slug"] in set(params[1])]
            es.sort(key=lambda e: (e["election_date"], e["round"], e["slug"]))
            cols = (
                "id",
                "slug",
                "kind",
                "election_date",
                "round",
                "title",
                "title_en",
                "note_de",
                "note_en",
            )
            return _FakeResult([tuple(e[c] for c in cols) for e in es])
        if q.startswith("INSERT INTO wahlen.party "):
            cols = ("key", "name", "short_name", "kind", "successor_of", "evidence")
            self.parties[params[0]] = _rec(cols, params)
            return _FakeResult([])
        if q.startswith("INSERT INTO wahlen.place "):
            for p in self.places:
                if p["municipality_id"] == params[0] and p["slug"] == params[2]:
                    p["name"], p["position"] = params[3], params[4]
                    return _FakeResult([(p["id"],)])
            pid = self._next_id("wahlen.place")
            cols = ("municipality_id", "area_id", "slug", "name", "position")
            self.places.append(_rec(cols, params, id=pid))
            return _FakeResult([(pid,)])
        return None

    def _exec_load(self, q: str, params: tuple[Any, ...]) -> _FakeResult | None:
        if (
            "FROM wahlen.load l JOIN core.document d ON d.id = l.document_id" in q
            and "l.source_key = %s" in q
        ):
            out: list[tuple[Any, ...]] = []
            for ld in self.loads:
                if (
                    ld["election_id"] == params[0]
                    and ld["source_key"] == params[1]
                    and ld["is_current"]
                ):
                    doc = next(d for d in self.documents if d["id"] == ld["document_id"])
                    base = (ld["id"], ld["version"], ld["reader"], ld["document_id"], doc["sha256"])
                    out.append((*base, ld["channel"], ld["licence"]) if "l.channel" in q else base)
            return _FakeResult(out)
        if q.startswith("UPDATE wahlen.load SET channel = %s, licence = %s WHERE id = %s"):
            ld = next(x for x in self.loads if x["id"] == params[2])
            ld["channel"], ld["licence"] = params[0], params[1]
            return _FakeResult([])
        if "SELECT COALESCE(MAX(version), 0) FROM wahlen.load" in q:
            vers = [
                ld["version"]
                for ld in self.loads
                if ld["election_id"] == params[0]
                and (ld["source_key"] == params[1] or ld["document_id"] == params[2])
            ]
            return _FakeResult([(max(vers) if vers else 0,)])
        if q.startswith("UPDATE wahlen.load SET is_current = false"):
            out_ids: list[tuple[Any, ...]] = []
            for ld in self.loads:
                if ld["election_id"] != params[0] or not ld["is_current"]:
                    continue
                if ld["source_key"] == params[1] or (
                    "OR role = 'primary'" in q and ld["role"] == "primary"
                ):
                    ld["is_current"] = False
                    out_ids.append((ld["id"],))
            return _FakeResult(out_ids)
        if q.startswith("INSERT INTO wahlen.load "):
            lid = self._next_id("wahlen.load")
            cols = (
                "election_id",
                "document_id",
                "source_key",
                "version",
                "reader",
                "role",
                "result_status",
                "channel",
                "licence",
            )
            self.loads.append(_rec(cols, params, id=lid, is_current=True))
            return _FakeResult([(lid,)])
        if "SELECT id FROM wahlen.load WHERE election_id = %s AND role = 'second_source'" in q:
            return _FakeResult(
                [
                    (ld["id"],)
                    for ld in self.loads
                    if ld["election_id"] == params[0]
                    and ld["role"] == "second_source"
                    and ld["is_current"]
                    and ld["source_key"] != params[1]
                ]
            )
        if (
            "SELECT id FROM wahlen.load WHERE election_id = %s AND role = 'primary' AND is_current"
            in q
        ):
            return _FakeResult(
                [
                    (ld["id"],)
                    for ld in self.loads
                    if ld["election_id"] == params[0]
                    and ld["role"] == "primary"
                    and ld["is_current"]
                ]
            )
        if "SELECT id, role FROM wahlen.load WHERE election_id = %s AND is_current" in q:
            cur = sorted(
                (ld for ld in self.loads if ld["election_id"] == params[0] and ld["is_current"]),
                key=lambda x: (0 if x["role"] == "primary" else 1, x["id"]),
            )
            return _FakeResult([(ld["id"], ld["role"]) for ld in cur])
        if "SELECT l.source_key, l.role, l.result_status, l.channel, l.licence" in q:
            ld = next(x for x in self.loads if x["id"] == params[0])
            doc = next(d for d in self.documents if d["id"] == ld["document_id"])
            src = self.sources[doc["source_id"]]
            row = (
                ld["source_key"],
                ld["role"],
                ld["result_status"],
                ld["channel"],
                ld["licence"],
                src["publisher"],
                doc["title"],
                doc["official_url"],
                doc["sha256"],
                doc["fetched_at"],
            )
            return _FakeResult([row])
        if "SELECT e.slug, e.kind, e.election_date, e.round" in q and "FROM wahlen.load l" in q:
            ld = next(x for x in self.loads if x["id"] == params[0])
            e = next(x for x in self.elections if x["id"] == ld["election_id"])
            cols = (
                "slug",
                "kind",
                "election_date",
                "round",
                "title",
                "title_en",
                "note_de",
                "note_en",
            )
            return _FakeResult([tuple(e[c] for c in cols)])
        return None

    def _exec_payload(self, q: str, params: tuple[Any, ...]) -> _FakeResult | None:
        if q.startswith("INSERT INTO wahlen.note "):
            nid = self._next_id("wahlen.note")
            cols = ("load_id", "position", "code", "message", "source_ref")
            self.notes.append(_rec(cols, params, id=nid))
            return _FakeResult([(nid,)])
        if "FROM wahlen.note WHERE load_id = %s" in q:
            ns = sorted(
                (n for n in self.notes if n["load_id"] == params[0]), key=lambda n: n["position"]
            )
            return _FakeResult([(n["code"], n["message"], n["source_ref"]) for n in ns])
        if q.startswith("INSERT INTO wahlen.contest "):
            if params[5] and any(c["load_id"] == params[0] and c["leads"] for c in self.contests):
                raise RuntimeError("uq_wahlen_contest_leads unique violation")
            cid = self._next_id("wahlen.contest")
            cols = (
                "load_id",
                "kind",
                "position",
                "votes_per_voter",
                "question",
                "leads",
                "regular_seats",
                "awarded_seats",
            )
            self.contests.append(_rec(cols, params, id=cid))
            return _FakeResult([(cid,)])
        if "FROM wahlen.contest WHERE load_id = %s" in q:
            cs = sorted(
                (c for c in self.contests if c["load_id"] == params[0]), key=lambda c: c["id"]
            )
            cols = (
                "id",
                "kind",
                "position",
                "votes_per_voter",
                "question",
                "regular_seats",
                "awarded_seats",
            )
            return _FakeResult([tuple(c[k] for k in cols) for c in cs])
        if q.startswith("INSERT INTO wahlen.option "):
            oid = self._next_id("wahlen.option")
            cols = (
                "contest_id",
                "position",
                "kind",
                "printed_name",
                "printed_short",
                "source_column",
                "party_key",
            )
            self.options.append(_rec(cols, params, id=oid))
            return _FakeResult([(oid,)])
        if "FROM wahlen.option WHERE contest_id = ANY(%s)" in q:
            cids = set(params[0])
            opts = sorted(
                (o for o in self.options if o["contest_id"] in cids),
                key=lambda o: (o["contest_id"], o["position"]),
            )
            cols = (
                "id",
                "contest_id",
                "position",
                "kind",
                "printed_name",
                "printed_short",
                "source_column",
                "party_key",
            )
            return _FakeResult([tuple(o[k] for k in cols) for o in opts])
        if q.startswith("INSERT INTO wahlen.unit "):
            uid = self._next_id("wahlen.unit")
            cols = (
                "load_id",
                "area_id",
                "position",
                "is_printed_total",
                "area_key",
                "kind",
                "postal_mode",
                "election_kind",
                "number",
                "printed_name",
                "source_ref",
            )
            self.units.append(_rec(cols, params, id=uid))
            return _FakeResult([(uid,)])
        if "FROM wahlen.unit WHERE load_id = %s" in q:
            us = sorted(
                (u for u in self.units if u["load_id"] == params[0]), key=lambda u: u["position"]
            )
            cols = (
                "id",
                "is_printed_total",
                "area_key",
                "kind",
                "postal_mode",
                "election_kind",
                "number",
                "printed_name",
                "source_ref",
            )
            return _FakeResult([tuple(u[k] for k in cols) for u in us])
        if q.startswith("INSERT INTO wahlen.turnout "):
            self.turnouts[(params[0], params[1])] = params[2:]
            return _FakeResult([])
        if "FROM wahlen.turnout WHERE unit_id = ANY(%s)" in q:
            uids = set(params[0])
            return _FakeResult(
                [(uid, cid, *vals) for (uid, cid), vals in self.turnouts.items() if uid in uids]
            )
        if q.startswith("INSERT INTO wahlen.vote "):
            share = params[3]
            scale = _vote_share_scale()
            if isinstance(share, Decimal) and scale is not None:
                share = share.quantize(Decimal(10) ** -scale)
            cols = ("unit_id", "option_id", "votes", "printed_share", "negative_note_id")
            self.votes[(params[0], params[1])] = _rec(
                cols, (params[0], params[1], params[2], share, params[4])
            )
            return _FakeResult([])
        if "FROM wahlen.vote v JOIN wahlen.option o" in q:
            uids = set(params[0])
            opt_map = {o["id"]: o for o in self.options}
            rows = sorted(
                (
                    (
                        v["unit_id"],
                        opt_map[v["option_id"]]["contest_id"],
                        opt_map[v["option_id"]]["position"],
                        v["votes"],
                        v["printed_share"],
                    )
                    for v in self.votes.values()
                    if v["unit_id"] in uids
                ),
                key=lambda r: (r[0], r[1], r[2]),
            )
            return _FakeResult(rows)
        if q.startswith("INSERT INTO wahlen.seat "):
            cols = ("load_id", "option_id", "unit_id", "seats", "direct_seats", "women", "men")
            self.seats[(params[0], params[1], params[2])] = _rec(cols, params)
            return _FakeResult([])
        if "FROM wahlen.seat s JOIN wahlen.option o" in q:
            opt_map = {o["id"]: o for o in self.options}
            cols = ("option_id", "unit_id", "seats", "direct_seats", "women", "men")
            rows = sorted(
                (
                    tuple(s[k] for k in cols)
                    for s in self.seats.values()
                    if s["load_id"] == params[0]
                ),
                key=lambda r: (opt_map[r[0]]["contest_id"], opt_map[r[0]]["position"]),
            )
            return _FakeResult(rows)
        if q.startswith("INSERT INTO wahlen.place_unit "):
            cols = (
                "place_id",
                "unit_id",
                "comparable",
                "break_reason_de",
                "break_reason_en",
                "evidence",
                "evidence_en",
            )
            self.place_units[(params[0], params[1])] = _rec(cols, params)
            return _FakeResult([])
        if q.startswith("UPDATE wahlen.place_unit SET comparable = %s"):
            comp, br_de, br_en, muni_id, place_slug, elec_id = params
            lids = {ld["id"] for ld in self.loads if ld["election_id"] == elec_id}
            uids = {u["id"] for u in self.units if u["load_id"] in lids}
            pids = {
                p["id"]
                for p in self.places
                if p["municipality_id"] == muni_id and p["slug"] == place_slug
            }
            for (pid, uid), pu in self.place_units.items():
                if pid in pids and uid in uids:
                    pu["comparable"], pu["break_reason_de"], pu["break_reason_en"] = (
                        comp,
                        br_de,
                        br_en,
                    )
            return _FakeResult([])
        if q.startswith("INSERT INTO wahlen.check "):
            cols = ("load_id", "name", "passed", "status", "accepted", "accepted_reason", "note")
            self.checks[(params[0], params[1])] = _rec(cols, params)
            return _FakeResult([])
        return None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _FakeResult:
        q = " ".join(sql.split())
        if q.startswith("SET LOCAL ROLE") or q.startswith("SELECT pg_advisory_xact_lock"):
            return _FakeResult([])
        for handler in (self._exec_core, self._exec_election, self._exec_load, self._exec_payload):
            res = handler(q, params)
            if res is not None:
                return res
        raise NotImplementedError(f"Unhandled fake SQL: {q}")
