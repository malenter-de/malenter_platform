"""In-memory SQL connection double adding ``core.dataset``, ``core.release`` and ``published.*``."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

_FAKE_BASE_PATH = Path(__file__).resolve().parent / "fake_wahlen_db.py"
_spec = importlib.util.spec_from_file_location("_wahlen_fake_db_base", _FAKE_BASE_PATH)
assert _spec is not None and _spec.loader is not None
_base_mod = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _base_mod
_spec.loader.exec_module(_base_mod)

FakeWahlenConn = _base_mod.FakeWahlenConn
_FakeResult = _base_mod._FakeResult


class FakeWahlenReleaseConn(FakeWahlenConn):
    """Extends :class:`FakeWahlenConn` to run :func:`wahlen.release.release` in memory."""

    def __init__(self) -> None:
        super().__init__()
        self.datasets: dict[str, dict[str, Any]] = {}
        self.core_releases: list[dict[str, Any]] = []
        self.pub_releases: dict[int, dict[str, Any]] = {}
        self.pub_sources: list[tuple[Any, ...]] = []
        self.pub_tables: dict[str, list[tuple[Any, ...]]] = {}

    @property
    def connection(self) -> FakeWahlenReleaseConn:
        return self

    def register_dataset(self, dataset_id: str = "wahlen", licence: str = "CC-BY-4.0") -> None:
        """Register ``dataset_id`` in ``core.dataset`` for release tests."""
        self.datasets[dataset_id] = {"id": dataset_id, "licence": licence}

    def executemany(self, sql: str, params_seq: Iterable[Sequence[Any]]) -> None:
        for params in params_seq:
            self.execute(sql, tuple(params))

    def _exec_release_meta(self, q: str, params: tuple[Any, ...]) -> Any:
        if q == "SELECT 1 WHERE false":
            return _FakeResult([])
        if q == "SELECT licence FROM core.dataset WHERE id = %s":
            ds = self.datasets.get(str(params[0]))
            return _FakeResult([(ds["licence"],)] if ds is not None else [])
        if "SELECT name FROM core.area WHERE ars = %s" in q:
            matches = [a for a in self.areas if a["ars"] == params[0]]
            matches.sort(key=lambda a: (a["valid_to"] is not None, a["id"]))
            return _FakeResult([(matches[0]["name"],)] if matches else [])
        if q == "SELECT 1 FROM core.release WHERE id = %s":
            found = any(r["id"] == int(params[0]) for r in self.core_releases)
            return _FakeResult([(1,)] if found else [])
        if "SELECT label FROM core.release WHERE dataset_id = %s AND label LIKE %s" in q:
            ds_id, like_pat = str(params[0]), str(params[1])
            prefix = like_pat[:-1] if like_pat.endswith("%") else like_pat
            rows = [
                (r["label"],)
                for r in self.core_releases
                if r["dataset_id"] == ds_id and r["label"].startswith(prefix)
            ]
            return _FakeResult(rows)
        if q.startswith("INSERT INTO core.release "):
            rid = self._next_id("core.release")
            ds_id, label, rel_at, rel_by, note = params
            if any(r["dataset_id"] == ds_id and r["label"] == label for r in self.core_releases):
                raise RuntimeError("core.release unique(dataset_id, label) violation")
            self.core_releases.append(
                {
                    "id": rid,
                    "dataset_id": ds_id,
                    "label": label,
                    "released_at": rel_at,
                    "released_by": rel_by,
                    "note": note,
                }
            )
            return _FakeResult([(rid,)])
        if q.startswith("INSERT INTO published.release "):
            rid, ds_id, label, rel_at, licence, ars, area_name, note = params
            self.pub_releases[int(rid)] = {
                "release_id": int(rid),
                "dataset_id": ds_id,
                "label": label,
                "released_at": rel_at,
                "licence": licence,
                "ars": ars,
                "area_name": area_name,
                "note": note,
            }
            return _FakeResult([])
        if q == "SELECT label, released_at, licence FROM published.release WHERE release_id = %s":
            pr = self.pub_releases.get(int(params[0]))
            return _FakeResult([(pr["label"], pr["released_at"], pr["licence"])] if pr else [])
        if q.startswith("INSERT INTO published.source "):
            self.pub_sources.append(tuple(params))
            return _FakeResult([])
        if q.startswith("INSERT INTO published.wahlen_"):
            table = q.split("INSERT INTO published.", 1)[1].split(" ", 1)[0]
            self.pub_tables.setdefault(table, []).append(tuple(params))
            return _FakeResult([])
        if "FROM published.wahlen_" in q and "WHERE release_id = %s" in q:
            table = q.split("FROM published.", 1)[1].split(" ", 1)[0]
            rid = int(params[0])
            rows = [r[1:] for r in self.pub_tables.get(table, []) if int(r[0]) == rid]
            return _FakeResult(rows)
        return None

    def _current_primary_loads(self, ars: str, slugs: set[str]) -> list[tuple[Any, Any, Any]]:
        area_by_id = {a["id"]: a for a in self.areas}
        elec_by_id = {e["id"]: e for e in self.elections}
        out: list[tuple[Any, Any, Any]] = []
        for ld in self.loads:
            if ld["role"] != "primary" or not ld["is_current"]:
                continue
            elec = elec_by_id[ld["election_id"]]
            area = area_by_id[elec["area_id"]]
            if area["ars"] == ars and elec["slug"] in slugs:
                out.append((area, elec, ld))
        return out

    def _exec_loaded_queries(self, q: str, params: tuple[Any, ...]) -> Any:
        if not q.startswith("SELECT ") or (
            "WHERE a.ars = %s" not in q and "WHERE m.ars = %s" not in q
        ):
            return None
        area_by_id = {a["id"]: a for a in self.areas}
        elec_by_id = {e["id"]: e for e in self.elections}

        if "FROM wahlen.election e JOIN core.area a" in q:
            ars, slugs = str(params[0]), set(params[1])
            pairs = self._current_primary_loads(ars, slugs)
            pairs.sort(key=lambda x: (x[1]["election_date"], x[1]["round"], x[1]["slug"]))
            rows = []
            for a, e, ld in pairs:
                prev = elec_by_id.get(e["runs_after_id"]) if e["runs_after_id"] else None
                rows.append(
                    (
                        a["ars"],
                        e["slug"],
                        e["kind"],
                        e["election_date"],
                        e["round"],
                        e["title"],
                        e["title_en"],
                        e["coverage"],
                        ld["result_status"],
                        prev["slug"] if prev else None,
                        ld["source_key"],
                        e["note_de"],
                        e["note_en"],
                    )
                )
            return _FakeResult(rows)

        if "FROM wahlen.option o JOIN wahlen.contest c" in q:
            ars, slugs = str(params[0]), set(params[1])
            by_lid = {ld["id"]: (a, e) for a, e, ld in self._current_primary_loads(ars, slugs)}
            c_by_id = {c["id"]: c for c in self.contests if c["load_id"] in by_lid}
            rows = []
            for o in self.options:
                c = c_by_id.get(o["contest_id"])
                if c is None:
                    continue
                a, e = by_lid[c["load_id"]]
                pt = self.parties.get(o["party_id"]) if o.get("party_id") else None
                pred = (
                    self.parties.get(pt["successor_of_id"])
                    if pt and pt.get("successor_of_id")
                    else None
                )
                rows.append(
                    (
                        a["ars"],
                        e["slug"],
                        c["kind"],
                        c["position"],
                        c["leads"],
                        c["votes_per_voter"],
                        c["question"],
                        o["position"],
                        o["kind"],
                        o["printed_name"],
                        o["printed_short"],
                        o["source_column"],
                        pt["key"] if pt else None,
                        pt["name"] if pt else None,
                        pt["short_name"] if pt else None,
                        pt["kind"] if pt else None,
                        pred["key"] if pred else None,
                    )
                )
            rows.sort(key=lambda r: (r[1], r[2], r[3], r[7]))
            return _FakeResult(rows)

        if "FROM wahlen.place p JOIN core.area m" in q:
            ars, pslugs = str(params[0]), set(params[1])
            rows = [
                (
                    area_by_id[p["municipality_id"]]["ars"],
                    p["slug"],
                    area_by_id[p["area_id"]]["key"],
                    p["name"],
                    p["position"],
                )
                for p in self.places
                if area_by_id[p["municipality_id"]]["ars"] == ars and p["slug"] in pslugs
            ]
            rows.sort(key=lambda r: (r[4], r[1]))
            return _FakeResult(rows)

        if "FROM wahlen.unit u JOIN wahlen.load l" in q:
            ars, slugs = str(params[0]), set(params[1])
            by_lid = {ld["id"]: (a, e) for a, e, ld in self._current_primary_loads(ars, slugs)}
            pl_by_id = {p["id"]: p for p in self.places}
            pu_by_uid = {uid: pu for (_pid, uid), pu in self.place_units.items()}
            rows = []
            for u in self.units:
                if u["load_id"] not in by_lid:
                    continue
                a, e = by_lid[u["load_id"]]
                pu = pu_by_uid.get(u["id"])
                pl = pl_by_id[pu["place_id"]] if pu else None
                rows.append(
                    (
                        u["id"],
                        a["ars"],
                        e["slug"],
                        area_by_id[u["area_id"]]["key"],
                        u["position"],
                        u["is_printed_total"],
                        u["kind"],
                        u["postal_mode"],
                        u["number"],
                        u["printed_name"],
                        pl["slug"] if pl else None,
                        pu["comparable"] if pu else None,
                        pu["break_reason_de"] if pu else None,
                        pu["break_reason_en"] if pu else None,
                        pu["evidence"] if pu else None,
                        pu["evidence_en"] if pu else None,
                        u["source_ref"],
                    )
                )
            rows.sort(key=lambda r: (r[2], r[4]))
            return _FakeResult(rows)

        if "FROM wahlen.turnout t JOIN wahlen.unit u" in q:
            ars, slugs = str(params[0]), set(params[1])
            by_lid = {ld["id"]: (a, e) for a, e, ld in self._current_primary_loads(ars, slugs)}
            u_by_id = {u["id"]: u for u in self.units if u["load_id"] in by_lid}
            c_by_id = {c["id"]: c for c in self.contests if c["load_id"] in by_lid}
            rows = []
            for (uid, cid), vals in self.turnouts.items():
                if uid not in u_by_id or cid not in c_by_id:
                    continue
                u = u_by_id[uid]
                c = c_by_id[cid]
                a, e = by_lid[u["load_id"]]
                rows.append((uid, a["ars"], e["slug"], c["kind"], c["position"], *vals))
            rows.sort(key=lambda r: (r[2], u_by_id[r[0]]["position"], r[3], r[4]))
            return _FakeResult(rows)

        if "FROM wahlen.vote v JOIN wahlen.unit u" in q:
            ars, slugs = str(params[0]), set(params[1])
            by_lid = {ld["id"]: (a, e) for a, e, ld in self._current_primary_loads(ars, slugs)}
            u_by_id = {u["id"]: u for u in self.units if u["load_id"] in by_lid}
            c_by_id = {c["id"]: c for c in self.contests if c["load_id"] in by_lid}
            o_by_id = {o["id"]: o for o in self.options if o["contest_id"] in c_by_id}
            n_by_id = {n["id"]: n["message"] for n in self.notes}
            rows = []
            for v in self.votes.values():
                if v["unit_id"] not in u_by_id or v["option_id"] not in o_by_id:
                    continue
                u = u_by_id[v["unit_id"]]
                o = o_by_id[v["option_id"]]
                c = c_by_id[o["contest_id"]]
                a, e = by_lid[u["load_id"]]
                neg = n_by_id.get(v["negative_note_id"]) if v["negative_note_id"] else None
                rows.append(
                    (
                        u["id"],
                        a["ars"],
                        e["slug"],
                        c["kind"],
                        c["position"],
                        o["position"],
                        v["votes"],
                        v["printed_share"],
                        neg,
                    )
                )
            rows.sort(key=lambda r: (r[2], u_by_id[r[0]]["position"], r[3], r[4], r[5]))
            return _FakeResult(rows)

        if "FROM wahlen.seat s JOIN wahlen.option o JOIN wahlen.contest c" in q or (
            "FROM wahlen.seat s JOIN wahlen.option o" in q and "JOIN wahlen.load l" in q
        ):
            ars, slugs = str(params[0]), set(params[1])
            by_lid = {ld["id"]: (a, e) for a, e, ld in self._current_primary_loads(ars, slugs)}
            c_by_id = {c["id"]: c for c in self.contests if c["load_id"] in by_lid}
            o_by_id = {o["id"]: o for o in self.options if o["contest_id"] in c_by_id}
            rows = []
            for s in self.seats.values():
                if s["load_id"] not in by_lid or s["option_id"] not in o_by_id:
                    continue
                o = o_by_id[s["option_id"]]
                c = c_by_id[o["contest_id"]]
                a, e = by_lid[s["load_id"]]
                rows.append(
                    (
                        s["unit_id"],
                        a["ars"],
                        e["slug"],
                        c["kind"],
                        c["position"],
                        o["position"],
                        c["regular_seats"],
                        c["awarded_seats"],
                        s["seats"],
                        s["direct_seats"],
                        s["women"],
                        s["men"],
                    )
                )
            rows.sort(key=lambda r: (r[2], r[3], r[4], r[5]))
            return _FakeResult(rows)

        if "FROM wahlen.load l JOIN wahlen.election e" in q and "JOIN core.document d" in q:
            ars, slugs, skeys = str(params[0]), set(params[1]), set(params[2])
            prim_eids = {e["id"] for _a, e, _ld in self._current_primary_loads(ars, slugs)}
            doc_by_id = {d["id"]: d for d in self.documents}
            rows = []
            for ld in self.loads:
                if not ld["is_current"] or ld["election_id"] not in prim_eids:
                    continue
                if ld["source_key"] not in skeys:
                    continue
                e = elec_by_id[ld["election_id"]]
                a = area_by_id[e["area_id"]]
                doc = doc_by_id[ld["document_id"]]
                src = self.sources[ld.get("source_id", doc["source_id"])]
                rows.append(
                    (
                        a["ars"],
                        e["slug"],
                        ld["source_key"],
                        src["id"],
                        ld["role"],
                        src["publisher"],
                        ld.get("source_title", doc["title"]),
                        ld.get("official_url", doc["official_url"]),
                        doc["sha256"],
                        ld.get("fetched_at", doc["fetched_at"]),
                        ld["licence"],
                        ld["channel"],
                        ld["result_status"],
                        ld["reader"],
                        ld["version"],
                        src["title"],
                        src["address"],
                        src["licence"],
                        src["terms"],
                    )
                )
            rows.sort(key=lambda r: (r[1], 0 if r[4] == "primary" else 1, r[2]))
            return _FakeResult(rows)

        if "FROM wahlen.check ch JOIN wahlen.load l" in q:
            ars, slugs, skeys = str(params[0]), set(params[1]), set(params[2])
            prim_eids = {e["id"] for _a, e, _ld in self._current_primary_loads(ars, slugs)}
            l_by_id = {
                ld["id"]: ld
                for ld in self.loads
                if ld["is_current"] and ld["election_id"] in prim_eids and ld["source_key"] in skeys
            }
            rows = []
            for ch in self.checks.values():
                ld = l_by_id.get(ch["load_id"])
                if ld is None:
                    continue
                e = elec_by_id[ld["election_id"]]
                a = area_by_id[e["area_id"]]
                rows.append(
                    (
                        a["ars"],
                        e["slug"],
                        ld["source_key"],
                        ch["name"],
                        ch["passed"],
                        ch["status"],
                        ch["accepted"],
                        ch["accepted_reason"],
                        ch["note"],
                    )
                )
            rows.sort(key=lambda r: (r[1], r[2], r[3]))
            return _FakeResult(rows)
        return None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
        q = " ".join(sql.split())
        for handler in (self._exec_release_meta, self._exec_loaded_queries):
            res = handler(q, params)
            if res is not None:
                return res
        return super().execute(sql, params)
