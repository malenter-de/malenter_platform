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
        conn.reference_votes.append(dict(zip(cols, params, strict=True)))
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
        cols = (
            [
                "reference_load_id",
                "position",
                "code",
                "message",
                "source_ref",
                "partner_area",
                "partner_number",
                "amount",
                "contest",
            ]
            if len(params) == 9
            else ["reference_load_id", "position", "code", "message", "source_ref"]
        )
        rec = dict(zip(cols, params, strict=True))
        rec["id"] = conn._next_id("wahlen.reference_note")
        conn.reference_notes.append(rec)
        return result_cls([])

    if "FROM wahlen.reference_note WHERE reference_load_id = %s" in q:
        rows_list = [r for r in conn.reference_notes if r["reference_load_id"] == params[0]]
        rows_list.sort(key=lambda r: r["position"])
        return result_cls(
            [
                (
                    r["code"],
                    r["message"],
                    r["source_ref"],
                    r.get("partner_area"),
                    r.get("partner_number"),
                    r.get("amount"),
                    r.get("contest"),
                )
                for r in rows_list
            ]
        )

    return None
