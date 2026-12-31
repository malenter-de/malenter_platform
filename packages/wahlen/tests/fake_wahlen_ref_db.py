"""In-memory SQL handler for ``wahlen.reference_*`` tables and helpers for :mod:`fake_wahlen_db`."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
VOTE_SPEC_PATH = REPO_ROOT / "spec" / "tables" / "wahlen.vote.yaml"


def vote_share_scale() -> int | None:
    raw = yaml.safe_load(VOTE_SPEC_PATH.read_text(encoding="utf-8"))
    for col in raw["columns"]:
        if col["name"] == "printed_share":
            m = re.fullmatch(r"numeric\(\d+,(\d+)\)", str(col["type"]))
            return int(m.group(1)) if m else None
    return None


def rec_from(cols: str, vals: tuple[Any, ...], **extra: Any) -> dict[str, Any]:
    return {**extra, **dict(zip(cols.split(), vals, strict=True))}


def proj_rows(rows: list[dict[str, Any]], cols: str) -> list[tuple[Any, ...]]:
    keys = cols.split()
    return [tuple(r.get(k) for k in keys) for r in rows]


def parse_insert_cols(q: str) -> list[str]:
    """Extract the column list from an ``INSERT INTO tbl (a, b, ...) VALUES ...`` SQL string."""
    cols_part = q.split("(", 1)[1].split(")", 1)[0]
    return [c.strip() for c in cols_part.split(",") if c.strip()]


def parse_select_cols(q: str) -> list[str]:
    """Extract the projected column names from a ``SELECT a, b, ... FROM ...`` SQL string."""
    sel_part = q.split("SELECT ", 1)[1].split(" FROM ", 1)[0]
    return [c.strip().split(".")[-1] for c in sel_part.split(",") if c.strip()]


class FakeResult:
    """Minimal cursor result double."""

    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)


def init_ref_state(conn: Any) -> None:
    """Initialise reference-table storage lists on ``FakeWahlenConn``."""
    conn.reference_loads = []
    conn.reference_turnouts = []
    conn.reference_votes = []
    conn.reference_notes = []


def exec_reference_sql(conn: Any, q: str, params: tuple[Any, ...], result_cls: type[Any]) -> Any:
    """Handle SQL statements targeting ``wahlen.reference_*`` tables."""
    if "SELECT l.id, l.source_key, d.sha256, l.reference_error FROM wahlen.load l" in q:
        want_role = "reference" if "l.role = 'reference'" in q else "primary"
        rows = [
            (
                ld["id"],
                ld["source_key"],
                next(d["sha256"] for d in conn.documents if d["id"] == ld["document_id"]),
                ld.get("reference_error"),
            )
            for ld in sorted(conn.loads, key=lambda x: x["source_key"])
            if ld["election_id"] == params[0]
            and ld["role"] == want_role
            and ld["is_current"]
            and ld["source_key"] != params[1]
        ]
        return result_cls(rows)
    if (
        "FROM wahlen.reference_load WHERE election_kind = %s AND election_date = %s AND round = %s AND area_id = %s AND sha256 = %s AND is_current"
        in q
    ):
        rows = [
            (r["id"], r["sha256"], r["reader"], r["result_status"])
            for r in conn.reference_loads
            if (r["election_kind"], r["election_date"], r["round"], r["area_id"], r["sha256"])
            == params[:5]
            and r["is_current"]
        ]
        return result_cls(rows)

    if "SELECT COALESCE(MAX(version), 0) FROM wahlen.reference_load" in q:
        vers = [
            r["version"]
            for r in conn.reference_loads
            if (r["election_kind"], r["election_date"], r["round"], r["area_id"], r["sha256"])
            == params[:5]
        ]
        return result_cls([(max(vers) if vers else 0,)])

    if q.startswith("UPDATE wahlen.reference_load SET is_current = false"):
        for r in conn.reference_loads:
            if (r["election_kind"], r["election_date"], r["round"], r["area_id"], r["sha256"]) == (
                params[:5]
            ) and r["is_current"]:
                r["is_current"] = False
        return result_cls([])

    if q.startswith("INSERT INTO wahlen.reference_load "):
        cols = [
            "election_kind",
            "election_date",
            "round",
            "area_id",
            "area_level",
            "area_key",
            "area_name_de",
            "area_name_en",
            "document_id",
            "source_key",
            "sha256",
            "version",
            "reader",
            "result_status",
        ]
        rec = dict(zip(cols, params, strict=True))
        rec["id"] = conn._next_id("wahlen.reference_load")
        rec["is_current"] = True
        for existing in conn.reference_loads:
            if existing["is_current"] and (
                existing["election_kind"],
                existing["election_date"],
                existing["round"],
                existing["area_id"],
                existing["sha256"],
            ) == (
                rec["election_kind"],
                rec["election_date"],
                rec["round"],
                rec["area_id"],
                rec["sha256"],
            ):
                raise RuntimeError("uq_wahlen_reference_load_current unique violation")
        conn.reference_loads.append(rec)
        return result_cls([(rec["id"],)])

    if "FROM wahlen.reference_load rl" in q and "WHERE rl.id = %s" in q:
        cols = [
            "election_kind",
            "election_date",
            "round",
            "area_level",
            "area_key",
            "area_name_de",
            "area_name_en",
            "source_key",
            "sha256",
            "reader",
            "result_status",
        ]
        doc_by_id = {d["id"]: d for d in conn.documents}
        rows = [
            (
                *(r[c] for c in cols),
                doc_by_id.get(r["document_id"], {}).get("filename"),
            )
            for r in conn.reference_loads
            if r["id"] == params[0]
        ]
        return result_cls(rows)

    if "SELECT id FROM wahlen.reference_load WHERE election_kind = %s" in q:
        kind, el_date, rnd, sha, prefix = params
        matched = [
            r
            for r in conn.reference_loads
            if r["election_kind"] == kind
            and r["election_date"] == el_date
            and r["round"] == rnd
            and r["sha256"] == sha
            and r["is_current"]
            and (r["area_level"] == "country" or r["area_key"][:2] == prefix)
        ]
        matched.sort(key=lambda r: (0 if r["area_level"] == "country" else 1, r["area_key"]))
        return result_cls([(r["id"],) for r in matched])

    if q.startswith("INSERT INTO wahlen.reference_turnout "):
        cols = [
            "reference_load_id",
            "contest_kind",
            "contest_position",
            "basis",
            "districts",
            "entitled",
            "entitled_with_card",
            "voters",
            "voters_with_card",
            "invalid",
            "valid",
        ]
        conn.reference_turnouts.append(dict(zip(cols, params, strict=True)))
        return result_cls([])

    if "FROM wahlen.reference_turnout WHERE reference_load_id = %s" in q:
        cols = [
            "contest_kind",
            "contest_position",
            "basis",
            "districts",
            "entitled",
            "entitled_with_card",
            "voters",
            "voters_with_card",
            "invalid",
            "valid",
        ]
        rows_list = [r for r in conn.reference_turnouts if r["reference_load_id"] == params[0]]
        rows_list.sort(key=lambda r: (r["contest_position"], r["contest_kind"], r["basis"]))
        return result_cls([tuple(r[c] for c in cols) for r in rows_list])

    if q.startswith("INSERT INTO wahlen.reference_vote "):
        cols = [
            "reference_load_id",
            "contest_kind",
            "contest_position",
            "basis",
            "option_position",
            "option_kind",
            "printed_name",
            "printed_short",
            "votes",
        ]
        rec = dict(zip(cols, params, strict=True))
        t_key = (
            rec["reference_load_id"],
            rec["contest_kind"],
            rec["contest_position"],
            rec["basis"],
        )
        if not any(
            (r["reference_load_id"], r["contest_kind"], r["contest_position"], r["basis"]) == t_key
            for r in conn.reference_turnouts
        ):
            raise RuntimeError("fk_wahlen_ref_vote_turnout violation")
        conn.reference_votes.append(rec)
        return result_cls([])

    if "FROM wahlen.reference_vote WHERE reference_load_id = %s" in q:
        cols = [
            "contest_kind",
            "contest_position",
            "basis",
            "option_position",
            "option_kind",
            "printed_name",
            "printed_short",
            "votes",
        ]
        rows_list = [r for r in conn.reference_votes if r["reference_load_id"] == params[0]]
        rows_list.sort(
            key=lambda r: (
                r["contest_position"],
                r["contest_kind"],
                r["basis"],
                r["option_position"],
            )
        )
        return result_cls([tuple(r[c] for c in cols) for r in rows_list])

    if q.startswith("INSERT INTO wahlen.reference_note "):
        cols = parse_insert_cols(q)
        rec = dict(zip(cols, params, strict=True))
        rec["id"] = conn._next_id("wahlen.reference_note")
        conn.reference_notes.append(rec)
        return result_cls([])

    if "FROM wahlen.reference_note WHERE reference_load_id = %s" in q:
        cols = parse_select_cols(q)
        rows_list = [r for r in conn.reference_notes if r["reference_load_id"] == params[0]]
        rows_list.sort(key=lambda r: r["position"])
        return result_cls([tuple(r.get(c) for c in cols) for r in rows_list])

    return None


def upsert_scoped_party(conn: Any, params: tuple[Any, ...]) -> int:
    """Validate and upsert one scoped ``wahlen.party`` row in ``FakeWahlenConn``."""
    owner, is_local, key, name, short_name, kind, pred_id, pred_local, pred_owner, ev = params
    if (not is_local and owner is not None) or (is_local and owner is None):
        raise RuntimeError("ck_wahlen_party_owner_local violation")
    if pred_id is None:
        if pred_local is not None or pred_owner is not None:
            raise RuntimeError("ck_wahlen_party_successor_scope violation")
    else:
        if pred_local is None:
            raise RuntimeError("ck_wahlen_party_successor_scope violation")
        if not pred_local and pred_owner is not None:
            raise RuntimeError("ck_wahlen_party_successor_scope violation")
        if pred_local and (not is_local or pred_owner != owner):
            raise RuntimeError("ck_wahlen_party_successor_scope violation")
        pred = conn.parties.get(pred_id)
        if pred is None or pred["is_local"] != pred_local:
            raise RuntimeError("fk_wahlen_party_successor_local violation")
        if pred_owner is not None and pred["owner_area_id"] != pred_owner:
            raise RuntimeError("fk_wahlen_party_successor_owner violation")

    for pid, existing in conn.parties.items():
        if existing["owner_area_id"] == owner and existing["key"] == key:
            if pred_id == pid:
                raise RuntimeError("ck_wahlen_party_successor_not_self violation")
            existing.update(
                {
                    "name": name,
                    "short_name": short_name,
                    "kind": kind,
                    "successor_of_id": pred_id,
                    "successor_is_local": pred_local,
                    "successor_owner_area_id": pred_owner,
                    "evidence": ev,
                }
            )
            return int(pid)

    pid = conn._next_id("wahlen.party")
    if pred_id == pid:
        raise RuntimeError("ck_wahlen_party_successor_not_self violation")
    conn.parties[pid] = {
        "id": pid,
        "owner_area_id": owner,
        "is_local": is_local,
        "key": key,
        "name": name,
        "short_name": short_name,
        "kind": kind,
        "successor_of_id": pred_id,
        "successor_is_local": pred_local,
        "successor_owner_area_id": pred_owner,
        "evidence": ev,
    }
    return int(pid)


def check_option_party_scope(
    conn: Any,
    *,
    muni_id: int,
    party_id: int | None,
    party_is_local: bool | None,
    party_owner: int | None,
) -> None:
    """Validate ``ck_wahlen_option_party_scope`` and composite party FKs on ``wahlen.option``."""
    if party_id is None:
        if party_is_local is not None or party_owner is not None:
            raise RuntimeError("ck_wahlen_option_party_scope violation")
        return
    if party_is_local is None:
        raise RuntimeError("ck_wahlen_option_party_scope violation")
    if (not party_is_local and party_owner is not None) or (
        party_is_local and party_owner != muni_id
    ):
        raise RuntimeError("ck_wahlen_option_party_scope violation")
    pt = conn.parties.get(party_id)
    if pt is None or pt["is_local"] != party_is_local:
        raise RuntimeError("fk_wahlen_option_party_local violation")
    if party_owner is not None and pt["owner_area_id"] != party_owner:
        raise RuntimeError("fk_wahlen_option_party_owner violation")


def exec_seat_place_check_sql(
    conn: Any, q: str, params: tuple[Any, ...], result_cls: type[Any]
) -> Any:
    """Handle SQL statements for ``wahlen.seat``, ``wahlen.place_unit`` and ``wahlen.check``."""
    if q.startswith("INSERT INTO wahlen.seat "):
        lid, oid, uid = params[0], params[1], params[2]
        opt = next((o for o in conn.options if o["id"] == oid), None)
        if opt is None or opt["load_id"] != lid:
            raise RuntimeError("fk_wahlen_seat_option_load violation")
        if uid is not None:
            unit = next((u for u in conn.units if u["id"] == uid), None)
            if unit is None or unit["load_id"] != lid:
                raise RuntimeError("fk_wahlen_seat_unit_load violation")
        pk = (lid, oid)
        if pk in conn.seats:
            raise RuntimeError("wahlen.seat pk violation")
        conn.seats[pk] = rec_from("load_id option_id unit_id seats direct_seats women men", params)
        return result_cls([])
    if "FROM wahlen.seat s JOIN wahlen.option o" in q:
        opt_map = {o["id"]: o for o in conn.options}
        rows = sorted(
            proj_rows(
                [s for s in conn.seats.values() if s["load_id"] == params[0]],
                "option_id unit_id seats direct_seats women men",
            ),
            key=lambda r: (opt_map[r[0]]["contest_id"], opt_map[r[0]]["position"]),
        )
        return result_cls(rows)
    if q.startswith("DELETE FROM wahlen.place_unit WHERE unit_id IN"):
        uids = {u["id"] for u in conn.units if u["load_id"] == params[0]}
        conn.place_units = {k: v for k, v in conn.place_units.items() if k[1] not in uids}
        return result_cls([])
    if q.startswith("INSERT INTO wahlen.place_unit "):
        muni_id, pid, uid, comp, br_de, br_en = params[:6]
        pl = next((p for p in conn.places if p["id"] == pid), None)
        unit = next((u for u in conn.units if u["id"] == uid), None)
        if pl is None or pl["municipality_id"] != muni_id:
            raise RuntimeError("fk_wahlen_place_unit_place_municipality violation")
        if unit is None or unit["municipality_id"] != muni_id:
            raise RuntimeError("fk_wahlen_place_unit_unit_municipality violation")
        if any(k[1] == uid for k in conn.place_units):
            raise RuntimeError("wahlen.place_unit unique(unit_id) violation")
        if (comp and (br_de is not None or br_en is not None)) or (
            not comp and (not (br_de and br_de.strip()) or not (br_en and br_en.strip()))
        ):
            raise RuntimeError("ck_wahlen_place_unit_break_reason violation")
        conn.place_units[(pid, uid)] = rec_from(
            "municipality_id place_id unit_id comparable break_reason_de break_reason_en evidence evidence_en",
            params,
        )
        return result_cls([])
    if q.startswith("UPDATE wahlen.place_unit SET comparable = %s"):
        comp, br_de, br_en, muni_id, place_slug, elec_id = params
        lids = {ld["id"] for ld in conn.loads if ld["election_id"] == elec_id}
        uids = {u["id"] for u in conn.units if u["load_id"] in lids}
        pids = {
            p["id"]
            for p in conn.places
            if p["municipality_id"] == muni_id and p["slug"] == place_slug
        }
        for (pid, uid), pu in conn.place_units.items():
            if pid in pids and uid in uids:
                pu["comparable"], pu["break_reason_de"], pu["break_reason_en"] = (
                    comp,
                    br_de,
                    br_en,
                )
        return result_cls([])
    if q.startswith("DELETE FROM wahlen.check WHERE load_id = %s"):
        keep = set(params[1]) if "NOT (name = ANY(%s))" in q else set()
        conn.checks = {k: v for k, v in conn.checks.items() if k[0] != params[0] or k[1] in keep}
        return result_cls([])
    if q.startswith("INSERT INTO wahlen.check "):
        _, _, _, status, accepted, reason, _ = params
        if accepted and (status != "failed" or not (reason and reason.strip())):
            raise RuntimeError("ck_wahlen_check_accepted_reason violation")
        conn.checks[(params[0], params[1])] = rec_from(
            "load_id name passed status accepted accepted_reason note", params
        )
        return result_cls([])
    if "FROM wahlen.check WHERE load_id = %s" in q:
        cs = sorted(
            (c for c in conn.checks.values() if c["load_id"] == params[0]),
            key=lambda c: c["name"],
        )
        return result_cls(proj_rows(cs, "name passed status accepted accepted_reason note"))
    return None
