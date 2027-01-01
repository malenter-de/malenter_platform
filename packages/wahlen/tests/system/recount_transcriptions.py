"""Independent reader of ``report_transcription`` JSONs for ``recount.py``.

Reads archived report PDFs (SHA-256 verification only) and transcription JSON
files with Python's standard library alone — imports nothing from this project.
Recomputes every row total, party sum, printed percentage, and Amt equivalence
check directly from the JSON before handing figures to ``recount.py``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import recount_sources as src

_TURNOUT_ROLES = {
    "entitled": "entitled",
    "entitled_with_card": "with_card",
    "voters": "voters",
    "invalid": "invalid",
    "valid": "valid",
}


def _check_printed_percents(
    where: str,
    counts: Mapping[str, int | None],
    printed: Mapping[str, str],
    role_of: Mapping[str, str],
) -> None:
    ent = next((counts.get(c) for c, r in role_of.items() if r == "entitled"), None)
    vot = next((counts.get(c) for c, r in role_of.items() if r == "voters"), None)
    val = next((counts.get(c) for c, r in role_of.items() if r == "valid"), None)
    for col, raw_pct in printed.items():
        num = counts.get(col)
        if num is None:
            raise ValueError(f"{where}: printed percent {raw_pct!r} for null count {col!r}")
        role = role_of.get(col)
        if role in ("entitled_without_card", "entitled_with_card", "entitled_added", "voters"):
            denom = ent
        elif role in ("voters_with_card", "invalid", "valid"):
            denom = vot
        elif role == "option":
            denom = val
        else:
            continue
        if denom is None or denom <= 0:
            raise ValueError(f"{where}: missing denominator for percent {col!r}")
        norm = raw_pct.strip().replace(",", ".")
        exp_val = Decimal(norm)
        dp = len(norm.split(".")[1]) if "." in norm else 0
        quant = Decimal("1") if dp == 0 else Decimal("1." + "0" * dp)
        exact = Decimal(num) * 100 / Decimal(denom)
        rounded = exact.quantize(quant, rounding=ROUND_HALF_UP)
        if rounded != exp_val:
            raise ValueError(
                f"{where} {col}: printed percent {raw_pct!r} differs from {rounded} ({num}/{denom})"
            )


def _check_and_extract_figures(
    where: str,
    counts: Mapping[str, int | None],
    printed_percents: Mapping[str, str],
    headings: list[dict[str, Any]],
) -> src.Figures:
    role_of = {h["column"]: h["role"] for h in headings}
    turnout: dict[str, int] = {}
    votes: dict[str, int] = {}
    for h in headings:
        col = h["column"]
        val = counts.get(col)
        if val is None:
            continue
        if h["role"] in _TURNOUT_ROLES:
            turnout[_TURNOUT_ROLES[h["role"]]] = int(val)
        elif h["role"] == "option":
            votes[col] = int(val)
    ent = turnout.get("entitled")
    vot = turnout.get("voters")
    inv = turnout.get("invalid")
    val_v = turnout.get("valid")
    if ent is not None and vot is not None and vot > ent:
        raise ValueError(f"{where}: voters {vot} > entitled {ent}")
    if vot is not None and inv is not None and val_v is not None and inv + val_v != vot:
        raise ValueError(f"{where}: invalid {inv} + valid {val_v} != voters {vot}")
    if val_v is not None and votes and sum(votes.values()) != val_v:
        raise ValueError(f"{where}: option sum {sum(votes.values())} != valid {val_v}")
    # Once the present option columns are proven to sum to valid, a dash (null) option cell is 0.
    if val_v is not None and sum(votes.values()) == val_v:
        for h in headings:
            if h["role"] == "option" and h["column"] not in votes:
                votes[h["column"]] = 0
    _check_printed_percents(where, counts, printed_percents, role_of)
    return src.Figures(turnout=turnout, votes=votes)


def _verify_report_pdf(pdf_path: Path, report: Mapping[str, Any]) -> None:
    expected_file = report["file"]
    if pdf_path.name != expected_file:
        raise ValueError(f"{pdf_path.name}: expected report file {expected_file!r}")
    digest = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    if digest != report["sha256"]:
        raise ValueError(f"{pdf_path.name}: SHA-256 {digest} != {report['sha256']}")


def read_report_transcription(pdf_path: Path, transcription_path: Path, *, ars: str) -> src.Source:
    """Independently read and verify a ``report_transcription`` JSON against its PDF."""
    doc = json.loads(transcription_path.read_text("utf-8"))
    _verify_report_pdf(pdf_path, doc["report"])
    source = src.Source()
    bb_contests: dict[str, src.Figures] = {}
    postal_contests: dict[str, src.Figures] = {}
    total_contests: dict[str, src.Figures] = {}
    for contest in doc["contests"]:
        kind = contest["kind"]
        headings = contest["headings"]
        rows = [r for r in contest["rows"] if r.get("area_key") == ars]
        by_kind = {r["row_kind"]: r for r in rows}
        if "municipality_seats" in by_kind:
            row = by_kind["municipality_seats"]
            total_col = next(h["column"] for h in headings if h["role"] == "seats_total")
            opt_cols = [h["column"] for h in headings if h["role"] == "seats_option"]
            raw_seats = row["seats"]
            total = int(raw_seats[total_col])
            seats_map = {c: int(raw_seats[c]) for c in opt_cols if raw_seats.get(c) is not None}
            if sum(seats_map.values()) != total:
                raise ValueError(
                    f"{transcription_path.name}: seats sum {sum(seats_map.values())} != {total}"
                )
            raw_direct = row.get("direct_seats") or {}
            direct_map = {c: int(raw_direct[c]) for c in opt_cols if raw_direct.get(c) is not None}
            direct_total = raw_direct.get(total_col)
            if direct_total is not None and sum(direct_map.values()) == int(direct_total):
                for c in seats_map:
                    if c not in direct_map:
                        direct_map[c] = 0
            source.seats = {
                "total": total,
                "by_name": seats_map,
                "direct_by_name": direct_map,
            }
            continue
        if {"municipality_ballot_box", "amt_total", "amt_postal"} <= by_kind.keys():
            bb_fig = _check_and_extract_figures(
                f"{transcription_path.name}:{kind}:bb",
                by_kind["municipality_ballot_box"]["counts"],
                by_kind["municipality_ballot_box"].get("printed_percents", {}),
                headings,
            )
            po_fig = _check_and_extract_figures(
                f"{transcription_path.name}:{kind}:postal",
                by_kind["amt_postal"]["counts"],
                by_kind["amt_postal"].get("printed_percents", {}),
                headings,
            )
            tot_fig = _check_and_extract_figures(
                f"{transcription_path.name}:{kind}:amt_total",
                by_kind["amt_total"]["counts"],
                by_kind["amt_total"].get("printed_percents", {}),
                headings,
            )
            if bb_fig.turnout.get("entitled") != tot_fig.turnout.get("entitled"):
                raise ValueError(
                    f"{transcription_path.name}: ballot-box entitled != amt_total entitled"
                )
            for tname in ("voters", "invalid", "valid"):
                if bb_fig.turnout.get(tname, 0) + po_fig.turnout.get(
                    tname, 0
                ) != tot_fig.turnout.get(tname, 0):
                    raise ValueError(
                        f"{transcription_path.name}: bb + postal != amt_total for {tname}"
                    )
            for opt in tot_fig.votes:
                if bb_fig.votes.get(opt, 0) + po_fig.votes.get(opt, 0) != tot_fig.votes[opt]:
                    raise ValueError(
                        f"{transcription_path.name}: bb + postal != amt_total for option {opt!r}"
                    )
            bb_contests[kind] = bb_fig
            postal_contests[kind] = po_fig
        else:
            row = by_kind.get("municipality_total") or by_kind.get("municipality_ballot_box")
            if row is None:
                raise ValueError(f"{transcription_path.name}:{kind}: no municipality row for {ars}")
            total_contests[kind] = _check_and_extract_figures(
                f"{transcription_path.name}:{kind}:{row['row_kind']}",
                row["counts"],
                row.get("printed_percents", {}),
                headings,
            )
    if bb_contests and postal_contests:
        source.totals.append(src.Row("", "ballot_box", False, bb_contests))
        source.totals.append(src.Row("", "postal", True, postal_contests))
    elif total_contests:
        source.totals.append(src.Row("", "total", False, total_contests))
    return source


def total_report_transcription(
    pdf_path: Path, transcription_path: Path
) -> dict[str, dict[str, src.Figures]]:
    """Read and independently verify ``reference_tables`` from a ``report_transcription`` JSON."""
    doc = json.loads(transcription_path.read_text("utf-8"))
    _verify_report_pdf(pdf_path, doc["report"])
    out: dict[str, dict[str, src.Figures]] = {
        "all": {},
        "ballot_box": {},
        "postal": {},
        "unknown": {},
    }
    mode_to_basis = {"included": "all", "excluded": "ballot_box", "unknown": "unknown"}
    for ref in doc.get("reference_tables", ()):
        kind = ref["contest_kind"]
        basis = mode_to_basis[ref["postal_mode"]]
        fig = _check_and_extract_figures(
            f"{transcription_path.name}:ref:{ref['area_key']}:{kind}",
            ref["counts"],
            ref.get("printed_percents", {}),
            ref["headings"],
        )
        out[basis][kind] = fig
    return out
