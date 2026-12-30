"""Pure place-spread and council seat-change helpers for ``wahlen.findings``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction
from typing import Any

Row = Mapping[str, Any]
_CONTEST_ORD: Mapping[str, int] = {"second_vote": 0, "single": 1, "question": 2, "first_vote": 3}


def _opt_label(opt: Row) -> str:
    short = opt.get("printed_short")
    return short if isinstance(short, str) and short else str(opt["printed_name"])


def _match_key(opt: Row) -> tuple[str, str]:
    pk = opt.get("party_key")
    return ("party", pk) if isinstance(pk, str) and pk else ("name", str(opt["printed_name"]))


def _match_ref_option(rc: Row, party_key: Any, ref_name: Any) -> Row | None:
    opts = rc.get("options", ())
    return next((r for r in opts if party_key and r.get("party_key") == party_key), None) or next(
        (
            r
            for r in opts
            if ref_name and ref_name in (r.get("printed_short"), r.get("printed_name"))
        ),
        None,
    )


def _place_share_ref(place: Row, opt: Row) -> dict[str, Any]:
    return {
        "slug": place["slug"],
        "name": place["name"],
        "share_percent": opt["share_percent"],
        "votes": opt["votes"],
    }


def _place_extremes(
    okey: tuple[str, str], counted: Sequence[tuple[Row, Row]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[Row]]:
    pts: list[tuple[Fraction, float, Row, Row]] = []
    place_opts: list[Row] = []
    for pl, pc in counted:
        po = next((o for o in pc["options"] if _match_key(o) == okey), None)
        if po is None or po.get("share_percent") is None:
            continue
        place_opts.append(po)
        sh, pv, pval = float(po["share_percent"]), po.get("votes"), pc["turnout"].get("valid")
        exact = (
            Fraction(pv, pval)
            if isinstance(pv, int) and isinstance(pval, int) and pval > 0
            else Fraction(str(sh))
        )
        pts.append((exact, sh, pl, po))
    if not pts:
        return [], [], place_opts
    lo = sorted(pts, key=lambda x: (x[0], str(x[2]["name"]).casefold(), str(x[2]["slug"])))
    hi = sorted(pts, key=lambda x: (-x[0], str(x[2]["name"]).casefold(), str(x[2]["slug"])))
    return (
        [_place_share_ref(pl, po) for _, sh, pl, po in lo if sh == lo[0][1]],
        [_place_share_ref(pl, po) for _, sh, pl, po in hi if sh == hi[0][1]],
        place_opts,
    )


def _place_party_spread(
    opt: Row,
    c_kind: str,
    basis: str,
    counted: Sequence[tuple[Row, Row]],
    muni_by_key: Mapping[tuple[str, str], Row],
    references: Sequence[Row],
) -> dict[str, Any]:
    okey = _match_key(opt)
    lo, hi, p_opts = _place_extremes(okey, counted) if basis != "unknown" else ([], [], [])
    mo = muni_by_key.get(okey)
    muni_ref = None if mo is None else {"share_percent": mo["share_percent"], "votes": mo["votes"]}
    refs_out: list[dict[str, Any]] = []
    if basis in ("all", "ballot_box") and opt.get("party_key") is not None:
        rfield = "result" if basis == "all" else "ballot_box_result"
        probe = mo if mo is not None else (p_opts[0] if p_opts else None)
        for ref in references:
            ak = str(ref["area"]["key"])
            rc = next(
                (
                    c
                    for c in ref.get(rfield, ())
                    if c["kind"] == c_kind and c["turnout"]["basis"] == basis
                ),
                None,
            )
            if rc is None:
                continue
            ag = (
                next((a for a in probe.get("against", ()) if a["area_key"] == ak), None)
                if probe
                else None
            )
            ro = _match_ref_option(rc, opt["party_key"], None if ag is None else ag.get("name"))
            if ro is not None:
                refs_out.append(
                    {
                        "area_key": ak,
                        "name": ro["printed_short"],
                        "share_percent": ro["share_percent"],
                        "votes": ro["votes"],
                    }
                )
    return {
        "party_key": opt.get("party_key"),
        "printed_name": opt["printed_name"],
        "printed_short": opt.get("printed_short"),
        "lowest": lo,
        "highest": hi,
        "municipality": muni_ref,
        "references": refs_out,
    }


def _select_muni_contest(basis: str, res_c: Row | None, bb_c: Row | None) -> Row | None:
    if basis == "ballot_box":
        return bb_c
    if basis in ("all", "without_postal") and res_c and res_c["turnout"]["basis"] == basis:
        return res_c
    return None


def compute_places_findings(detail: Row) -> list[dict[str, Any]]:
    """Compute ``ElectionDetail.places_findings`` from a serialized ``ElectionDetail`` dict."""
    places: Sequence[Row] = detail.get("places", ())
    if not places:
        return []
    kinds = sorted(
        {str(c["kind"]) for p in places for c in p.get("contests", ())},
        key=lambda k: (_CONTEST_ORD.get(k, 99), k),
    )
    res_map = {str(c["kind"]): c for c in detail.get("result", ())}
    bb_map = {str(c["kind"]): c for c in detail.get("ballot_box_result", ())}
    refs: Sequence[Row] = detail.get("references", ())
    out: list[dict[str, Any]] = []
    for c_kind in kinds:
        counted = [
            (pl, pc)
            for pl in places
            if (pc := next((c for c in pl.get("contests", ()) if c["kind"] == c_kind), None))
            and (f := pc.get("findings"))
            and f.get("most_votes")
        ]
        if not counted:
            continue
        bases = {str(pc["turnout"]["basis"]) for _, pc in counted}
        basis = next(iter(bases)) if len(bases) == 1 else "unknown"
        led_pl: dict[tuple[str, str], list[dict[str, Any]]] = {}
        led_meta: dict[tuple[str, str], Row] = {}
        for pl, pc in counted:
            ws = pc["findings"]["most_votes"]
            for w in ws:
                wk = _match_key(w)
                led_meta.setdefault(wk, w)
                led_pl.setdefault(wk, []).append(
                    {"slug": pl["slug"], "name": pl["name"], "tied": len(ws) > 1}
                )
        led = [
            {
                "party_key": led_meta[wk].get("party_key"),
                "printed_name": led_meta[wk]["printed_name"],
                "printed_short": led_meta[wk].get("printed_short"),
                "count": len(plist),
                "places": plist,
            }
            for wk, plist in sorted(
                led_pl.items(),
                key=lambda kv: (
                    -len(kv[1]),
                    kv[1][0]["slug"],
                    _opt_label(led_meta[kv[0]]).casefold(),
                    _opt_label(led_meta[kv[0]]),
                ),
            )
        ]
        res_c = res_map.get(c_kind)
        muni_c = _select_muni_contest(basis, res_c, bb_map.get(c_kind))
        src = res_c if res_c is not None else muni_c
        unfolded = [o for o in src["options"] if not o.get("folded")] if src is not None else []
        muni_by_key = {_match_key(o): o for o in muni_c["options"]} if muni_c is not None else {}
        out.append(
            {
                "contest": c_kind,
                "basis": basis,
                "places_count": len(counted),
                "led": led,
                "parties": [
                    _place_party_spread(o, c_kind, basis, counted, muni_by_key, refs)
                    for o in unfolded
                ],
            }
        )
    return out


def annotate_council_seat_changes(council_payload: dict[str, Any]) -> dict[str, Any]:
    """Attach ``seat_change`` to every group in ``Council.seats`` and ``Council.earlier[].seats``."""
    chain = [*reversed(council_payload.get("earlier", [])), {"seats": council_payload["seats"]}]
    for idx, entry in enumerate(chain):
        groups: list[dict[str, Any]] = entry["seats"]["groups"]
        if idx == 0:
            for g in groups:
                g["seat_change"] = None
            continue
        prev = chain[idx - 1]["seats"]["groups"]
        prev_unsep = any(pg.get("party_key") is None for pg in prev)
        prev_by_key = {
            str(pg["party_key"]): int(pg["seats"]) for pg in prev if pg.get("party_key") is not None
        }
        for g in groups:
            pk = g.get("party_key")
            g["seat_change"] = (
                None
                if pk is None
                else int(g["seats"]) - prev_by_key[pk]
                if pk in prev_by_key
                else None
                if prev_unsep
                else int(g["seats"])
            )
    return council_payload
