"""Pure findings calculators operating on ``wahlen`` answer models.

Computes ``ContestResult.findings``, ``folded_rest``, ``History.findings``,
``PlaceDetail.kinds[].findings``, ``ReferenceSeries.findings``,
``ElectionDetail.places_findings``, ``turnout_of_100`` and council
``seat_change``. Knows no municipality, year, or party in code.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Any

from wahlen.math_rules import FOLD_THRESHOLD_PERCENT, round_percent

# Below 1,000 valid votes, a single vote changes the share by more than 0.1
# percentage points (100 / 1,000 = 0.1), moving the printed one-decimal figure.
ONE_VOTE_MATTERS_VALID_LIMIT = 1000

Row = Mapping[str, Any]
_WHOLE = Decimal("1")
_CONTEST_ORD: Mapping[str, int] = {"second_vote": 0, "single": 1, "question": 2, "first_vote": 3}
_SERIES_ORD: Mapping[str, int] = {"second_vote": 0, "single": 1, "first_vote": 2, "question": 3}


def round_whole_percent(numerator: int | None, denominator: int | None) -> int | None:
    """Compute ``numerator / denominator * 100`` rounded once, half up, to an integer."""
    if numerator is None or denominator is None or denominator <= 0:
        return None
    val = Fraction(numerator * 100, denominator)
    whole, rem = divmod(val.numerator, val.denominator)
    return whole + 1 if 2 * rem >= val.denominator else whole


def turnout_of_100(turnout: Row) -> int | None:
    """Return whole-number turnout out of 100 (half up), or ``None`` without full postal basis."""
    if turnout.get("basis") != "all" or turnout.get("turnout_percent") is None:
        return None
    voters, entitled = turnout.get("voters"), turnout.get("entitled")
    if isinstance(voters, int) and isinstance(entitled, int) and entitled > 0:
        return round_whole_percent(voters, entitled)
    return int(Decimal(str(turnout["turnout_percent"])).quantize(_WHOLE, rounding=ROUND_HALF_UP))


def _opt_label(opt: Row) -> str:
    short = opt.get("printed_short")
    return short if isinstance(short, str) and short else str(opt["printed_name"])


def _finding_opt(opt: Row) -> dict[str, Any]:
    return {
        k: opt.get(k)
        for k in ("party_key", "printed_name", "printed_short", "votes", "share_percent")
    }


def _match_key(opt: Row) -> tuple[str, str]:
    pk = opt.get("party_key")
    return ("party", pk) if isinstance(pk, str) and pk else ("name", str(opt["printed_name"]))


def _has_counted(contest: Row) -> bool:
    opts = contest.get("options", ())
    return bool(opts) and any(
        (isinstance(o.get("votes"), int) and o["votes"] > 0) or o.get("share_percent") is not None
        for o in opts
    )


def compute_folded_rest(contest: Row) -> dict[str, Any] | None:
    """Return count, exact summed votes and exact share of folded options, or ``None`` if none."""
    if not _has_counted(contest):
        return None
    opts = contest.get("options", ())
    folded = [o for o in opts if o.get("folded") is True]
    if not folded:
        return None
    all_v = [o.get("votes") for o in folded]
    votes_sum = sum(all_v) if all(isinstance(v, int) for v in all_v) else None
    suppressed = all(o.get("share_percent") is None for o in opts)
    valid = contest.get("turnout", {}).get("valid")
    share = (
        None
        if suppressed or votes_sum is None or not isinstance(valid, int) or valid <= 0
        else round_percent(votes_sum, valid)
    )
    return {"count": len(folded), "votes": votes_sum, "share_percent": share}


def _exact_diff(v1: Any, d1: Any, v2: Any, d2: Any, fallback: Any) -> Fraction:
    if (
        isinstance(v1, int)
        and isinstance(d1, int)
        and isinstance(v2, int)
        and isinstance(d2, int)
        and d1 > 0
        and d2 > 0
    ):
        return (Fraction(v1, d1) - Fraction(v2, d2)) * 100
    return Fraction(str(fallback))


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


def _exact_comp_diff(opt: Row, curr_valid: int | None, prev_c: Row | None) -> Fraction:
    comp = opt["comparison"]
    votes, delta = opt.get("votes"), comp.get("votes")
    prev_v = votes - delta if isinstance(votes, int) and isinstance(delta, int) else None
    prev_valid = None if prev_c is None else prev_c.get("turnout", {}).get("valid")
    return _exact_diff(votes, curr_valid, prev_v, prev_valid, comp["points"])


def _exact_against_diff(opt: Row, ag: Row, curr_valid: int | None, ref_c: Row | None) -> Fraction:
    if ref_c is None:
        return Fraction(str(ag["points"]))
    ro = _match_ref_option(ref_c, opt.get("party_key"), ag.get("name"))
    return _exact_diff(
        opt.get("votes"),
        curr_valid,
        None if ro is None else ro.get("votes"),
        ref_c.get("turnout", {}).get("valid"),
        ag["points"],
    )


def _rank_tied(
    entries: Sequence[tuple[Fraction, float, Row, Any]], *, reverse: bool
) -> list[tuple[Fraction, float, Row, Any]]:
    if not entries:
        return []
    ordered = sorted(
        entries,
        key=lambda x: (-x[0] if reverse else x[0], _opt_label(x[2]).casefold(), _opt_label(x[2])),
    )
    return [x for x in ordered if x[1] == ordered[0][1]]


def _against_item(o: Row, ag: Row, pts: float) -> dict[str, Any]:
    return {
        "option": _finding_opt(o),
        "against_name": ag.get("name"),
        "against_share_percent": ag.get("share_percent"),
        "points": pts,
    }


def _reaches_threshold(s1: Any, s2: Any) -> bool:
    return (s1 is not None and float(s1) >= FOLD_THRESHOLD_PERCENT) or (
        s2 is not None and float(s2) >= FOLD_THRESHOLD_PERCENT
    )


def _against_findings(
    options: Sequence[Row], valid_int: int | None, ref_map: Mapping[str, Row] | None
) -> list[dict[str, Any]]:
    keys = list(dict.fromkeys(str(a["area_key"]) for o in options for a in o.get("against", ())))
    out: list[dict[str, Any]] = []
    for ak in keys:
        ref_c = None if ref_map is None else ref_map.get(ak)
        above, below = [], []
        for o in options:
            if o.get("kind") == "group":
                continue
            ag = next((a for a in o.get("against", ()) if a["area_key"] == ak), None)
            if ag is None or ag.get("points") is None:
                continue
            if not _reaches_threshold(o.get("share_percent"), ag.get("share_percent")):
                continue
            pts = float(ag["points"])
            exact = _exact_against_diff(o, ag, valid_int, ref_c)
            if pts > 0.0:
                above.append((exact, pts, o, ag))
            elif pts < 0.0:
                below.append((exact, pts, o, ag))
        above_items = [_against_item(o, ag, p) for _, p, o, ag in _rank_tied(above, reverse=True)]
        below_items = [_against_item(o, ag, p) for _, p, o, ag in _rank_tied(below, reverse=False)]
        out.append({"area_key": ak, "most_above": above_items, "most_below": below_items})
    return out


def compute_contest_findings(
    contest: Row,
    *,
    prev_contest: Row | None = None,
    comparison_allowed: bool = True,
    ref_contests_by_area: Mapping[str, Row] | None = None,
) -> dict[str, Any] | None:
    """Compute ``ContestResult.findings`` from one serialized ``ContestResult`` dict."""
    if not _has_counted(contest):
        return None
    options: Sequence[Row] = contest["options"]
    turnout: Row = contest["turnout"]
    valid_int = turnout["valid"] if isinstance(turnout.get("valid"), int) else None

    ranked = [
        o
        for o in options
        if o.get("kind") != "group"
        and (o.get("votes") is not None or o.get("share_percent") is not None)
    ]
    most_votes: list[dict[str, Any]] = []
    if ranked:
        use_v = any(isinstance(o.get("votes"), int) for o in ranked)
        key_fn = (lambda o: o["votes"]) if use_v else (lambda o: o["share_percent"])
        top = max(key_fn(o) for o in ranked if key_fn(o) is not None)
        winners = sorted(
            (o for o in ranked if key_fn(o) == top),
            key=lambda o: (_opt_label(o).casefold(), _opt_label(o)),
        )
        most_votes = [_finding_opt(o) for o in winners]

    compared = [
        o
        for o in options
        if o.get("kind") != "group"
        and o.get("comparison", {}).get("with") is not None
        and o.get("comparison", {}).get("points") is not None
    ]
    if not compared:
        largest_gain, largest_loss, change_state, compared_with = [], [], "not_compared", None
    else:
        compared_with = str(compared[0]["comparison"]["with"])
        gains, losses = [], []
        for o in compared:
            pts = float(o["comparison"]["points"])
            if pts > 0.0:
                gains.append((_exact_comp_diff(o, valid_int, prev_contest), pts, o, None))
            elif pts < 0.0:
                losses.append((_exact_comp_diff(o, valid_int, prev_contest), pts, o, None))
        largest_gain = [
            {"option": _finding_opt(o), "points": p}
            for _, p, o, _ in _rank_tied(gains, reverse=True)
        ]
        largest_loss = [
            {"option": _finding_opt(o), "points": p}
            for _, p, o, _ in _rank_tied(losses, reverse=False)
        ]
        change_state = (
            "no_gain"
            if (not largest_gain and largest_loss)
            else "no_loss"
            if (largest_gain and not largest_loss)
            else "compared"
        )

    gone: list[dict[str, Any]] = []
    if comparison_allowed and prev_contest is not None:
        curr_keys = {o.get("party_key") for o in options if o.get("party_key") is not None}
        gone = [
            _finding_opt(po)
            for po in prev_contest.get("options", ())
            if po.get("kind") != "group"
            and po.get("party_key") not in (None, *curr_keys)
            and po.get("share_percent") is not None
            and float(po["share_percent"]) >= FOLD_THRESHOLD_PERCENT
        ]

    return {
        "most_votes": most_votes,
        "compared_with": compared_with,
        "change_state": change_state,
        "largest_gain": largest_gain,
        "largest_loss": largest_loss,
        "gone": gone,
        "against": _against_findings(options, valid_int, ref_contests_by_area),
        "one_vote_matters": valid_int is not None and 0 < valid_int < ONE_VOTE_MATTERS_VALID_LIMIT,
        "turnout_of_100": turnout_of_100(turnout),
    }


def _series_snapshot(
    slug: str, iso: str, year: int, top_two: Sequence[tuple[Row, Row]]
) -> dict[str, Any]:
    return {
        "election": slug,
        "date": iso,
        "year": year,
        "top_two": [
            {
                "party": dict(pa),
                "printed_name": pt.get("printed_name"),
                "votes": pt.get("votes"),
                "share_percent": pt.get("share_percent"),
            }
            for pa, pt in top_two
        ],
    }


def compute_series_findings(series: Sequence[Row]) -> list[dict[str, Any]]:
    """Compute per-contest findings over elections for ``History``, ``PlaceDetail`` or references."""
    by_contest: dict[str, list[Row]] = {}
    for item in series:
        by_contest.setdefault(str(item["contest"]), []).append(item)

    results: list[dict[str, Any]] = []
    for c_kind in sorted(by_contest, key=lambda c: (_SERIES_ORD.get(c, 99), c)):
        by_el: dict[str, tuple[str, list[tuple[Row, Row]]]] = {}
        compared_slugs: set[str] = set()
        for s in by_contest[c_kind]:
            party, prev_sh = s["party"], False
            for pt in s.get("points", ()):
                slug, iso = str(pt["election"]), str(pt["date"])
                if pt.get("votes") is not None or pt.get("share_percent") is not None:
                    by_el.setdefault(slug, (iso, []))[1].append((party, pt))
                comp = pt.get("comparison")
                if isinstance(comp, Mapping):
                    if comp.get("with") is not None and comp.get("points") is not None:
                        compared_slugs.add(slug)
                elif pt.get("joined") is True and pt.get("share_percent") is not None and prev_sh:
                    compared_slugs.add(slug)
                prev_sh = pt.get("share_percent") is not None
        if not by_el:
            continue

        ordered = sorted(by_el.items(), key=lambda kv: (kv[1][0], kv[0]))
        led_map: dict[str, list[dict[str, Any]]] = {}
        party_map: dict[str, Row] = {}
        snaps: list[dict[str, Any]] = []
        for slug, (iso, entries) in ordered:
            year = int(iso[:4])
            use_v = any(isinstance(pt.get("votes"), int) for _, pt in entries)

            def _score(pair: tuple[Row, Row], _v: bool = use_v) -> float:
                val = pair[1].get("votes" if _v else "share_percent")
                return float(val) if val is not None else -1.0

            ranked = sorted(
                entries,
                key=lambda p: (-_score(p), str(p[0]["short_name"]).casefold(), str(p[0]["key"])),
            )
            top = _score(ranked[0])
            leaders = [p for p in ranked if _score(p) == top]
            for party, _ in leaders:
                pk = str(party["key"])
                party_map[pk] = party
                led_map.setdefault(pk, []).append(
                    {"election": slug, "date": iso, "year": year, "tied": len(leaders) > 1}
                )
            top_two = (
                ranked
                if len(ranked) <= 2
                else [p for p in ranked if _score(p) >= _score(ranked[1])]
            )
            snaps.append(_series_snapshot(slug, iso, year, top_two))
        led = [
            {"party": dict(party_map[pk]), "count": len(els), "elections": els}
            for pk, els in sorted(
                led_map.items(),
                key=lambda kv: (
                    -len(kv[1]),
                    kv[1][0]["date"],
                    str(party_map[kv[0]]["short_name"]).casefold(),
                    kv[0],
                ),
            )
        ]
        results.append(
            {
                "contest": c_kind,
                "elections_count": len(ordered),
                "compared_elections_count": len(compared_slugs & set(by_el)),
                "led": led,
                "first": snaps[0],
                "last": snaps[-1],
            }
        )
    return results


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
    lowest, highest, place_opts = (
        _place_extremes(okey, counted) if basis != "unknown" else ([], [], [])
    )
    m_opt = muni_by_key.get(okey)
    muni_ref = (
        None
        if m_opt is None
        else {"share_percent": m_opt["share_percent"], "votes": m_opt["votes"]}
    )
    ref_entries: list[dict[str, Any]] = []
    if basis in ("all", "ballot_box") and opt.get("party_key") is not None:
        rfield = "result" if basis == "all" else "ballot_box_result"
        probe = m_opt if m_opt is not None else (place_opts[0] if place_opts else None)
        for ref in references:
            ak = str(ref["area"]["key"])
            rc = next((c for c in ref.get(rfield, ()) if c["kind"] == c_kind), None)
            if rc is None:
                continue
            ag = (
                next((a for a in probe.get("against", ()) if a["area_key"] == ak), None)
                if probe
                else None
            )
            ro = _match_ref_option(rc, opt["party_key"], None if ag is None else ag.get("name"))
            if ro is not None:
                ref_entries.append(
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
        "lowest": lowest,
        "highest": highest,
        "municipality": muni_ref,
        "references": ref_entries,
    }


def _select_muni_contest(basis: str, res_c: Row | None, bb_c: Row | None) -> Row | None:
    if basis == "ballot_box":
        return bb_c
    if basis in ("all", "without_postal") and res_c and res_c["turnout"]["basis"] == basis:
        return res_c
    return None


def _place_led_entry(plist: list[dict[str, Any]], meta: Row) -> dict[str, Any]:
    return {
        "party_key": meta.get("party_key"),
        "printed_name": meta["printed_name"],
        "printed_short": meta.get("printed_short"),
        "count": len(plist),
        "places": plist,
    }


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
            _place_led_entry(plist, led_meta[wk])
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


__all__ = [
    "ONE_VOTE_MATTERS_VALID_LIMIT",
    "annotate_council_seat_changes",
    "compute_contest_findings",
    "compute_folded_rest",
    "compute_places_findings",
    "compute_series_findings",
    "round_whole_percent",
    "turnout_of_100",
]
