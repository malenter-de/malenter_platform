"""Pure findings calculators operating on ``wahlen`` answer models.

Computes ``ContestResult.findings``, ``folded_rest``, ``History.findings``,
``PlaceDetail.kinds[].findings``, ``ReferenceSeries.findings``,
``ElectionDetail.places_findings``, ``turnout_of_100`` and council
``seat_change``. Knows no municipality, year, or party in code.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction
from typing import Any

from wahlen._findings_places import (
    _match_key,
    _match_ref_option,
    _opt_label,
    annotate_council_seat_changes,
    compute_places_findings,
    evaluate_places_shared_basis,
    rank_places_for_option,
)
from wahlen._glance_rules import (
    LatestContestAvailability,
    LatestPresence,
    SeriesBasis,
    build_code_texts,
    canonical_contest_kind,
    classify_latest_presence,
    exact_option_share,
    latest_contest_availability_from_slices,
    latest_election_by_contest,
    previous_share_percent,
    reference_latest_contest_availability,
    resolve_change_reason,
    round_whole_percent,
    summarize_basis,
    turnout_of_100,
)
from wahlen.math_rules import (
    FOLD_THRESHOLD_PERCENT,
    reason_zero_or_not_on_ballot_current,
    round_percent,
)
from wahlen.model import Basis, BilingualText

# Below 1,000 valid votes, a single vote changes the share by more than 0.1
# percentage points (100 / 1,000 = 0.1), moving the printed one-decimal figure.
ONE_VOTE_MATTERS_VALID_LIMIT = 1000

Row = Mapping[str, Any]
_SERIES_ORD: Mapping[str, int] = {"second_vote": 0, "single": 1, "first_vote": 2, "question": 3}


def _finding_opt(opt: Row) -> dict[str, Any]:
    return {
        k: opt.get(k)
        for k in ("party_key", "printed_name", "printed_short", "votes", "share_percent")
    }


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
    if all(isinstance(x, int) for x in (v1, d1, v2, d2)) and d1 > 0 and d2 > 0:
        return (Fraction(v1, d1) - Fraction(v2, d2)) * 100
    return Fraction(str(fallback))


def _exact_comp_diff(opt: Row, curr_valid: int | None, prev_c: Row | None) -> Fraction:
    comp, votes = opt["comparison"], opt.get("votes")
    delta = comp.get("votes")
    prev_v = votes - delta if isinstance(votes, int) and isinstance(delta, int) else None
    return _exact_diff(
        votes,
        curr_valid,
        prev_v,
        None if prev_c is None else prev_c["turnout"].get("valid"),
        comp["points"],
    )


def _exact_against_diff(opt: Row, ag: Row, curr_valid: int | None, ref_c: Row | None) -> Fraction:
    ro = None if ref_c is None else _match_ref_option(ref_c, opt.get("party_key"), ag.get("name"))
    return _exact_diff(
        opt.get("votes"),
        curr_valid,
        None if ro is None else ro.get("votes"),
        None if ref_c is None else ref_c["turnout"].get("valid"),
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
    change_refusal: BilingualText | None = None,
    ref_contests_by_area: Mapping[str, Row] | None = None,
    curr_declared_party_keys: frozenset[str] = frozenset(),
    curr_declared_printed_names: frozenset[str] = frozenset(),
    area_name: str | None = None,
    names_persons: bool = False,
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
        change_reason: dict[str, str] | None = resolve_change_reason(
            options, contest_refusal=change_refusal
        )
    else:
        compared_with = str(compared[0]["comparison"]["with"])
        change_reason = None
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
        curr_keys = {_match_key(o) for o in options if o.get("kind") != "group"}
        for po in prev_contest.get("options", ()):
            if po.get("kind") == "group":
                continue
            pk = po.get("party_key")
            if pk is None and (names_persons or po.get("kind") == "candidate"):
                continue
            if _match_key(po) in curr_keys:
                continue
            if (
                po.get("share_percent") is None
                or float(po["share_percent"]) < FOLD_THRESHOLD_PERCENT
            ):
                continue
            item = _finding_opt(po)
            is_declared = (isinstance(pk, str) and pk in curr_declared_party_keys) or (
                pk is None
                and str(po.get("printed_name", "")).strip().casefold()
                in curr_declared_printed_names
            )
            item["reason"] = (
                reason_zero_or_not_on_ballot_current(area_name).to_dict() if is_declared else None
            )
            gone.append(item)

    return {
        "basis": turnout.get("basis", "unknown"),
        "most_votes": most_votes,
        "compared_with": compared_with,
        "change_state": change_state,
        "change_reason": change_reason,
        "largest_gain": largest_gain,
        "largest_loss": largest_loss,
        "gone": gone,
        "against": _against_findings(options, valid_int, ref_contests_by_area),
        "one_vote_matters": valid_int is not None and 0 < valid_int < ONE_VOTE_MATTERS_VALID_LIMIT,
        "turnout_of_100": turnout_of_100(turnout),
    }


def _series_entry_id(pa: Row | None, pt: Row) -> tuple[str, str]:
    return ("party", str(pa["key"])) if pa is not None else ("name", str(pt["printed_name"]))


def _series_entry_label(pa: Row | None, pt: Row) -> str:
    return str(pa["short_name"]) if pa is not None else str(pt["printed_name"])


def _series_snapshot(
    slug: str, iso: str, year: int, basis: Basis, top_two: Sequence[tuple[Row | None, Row]]
) -> dict[str, Any]:
    return {
        "election": slug,
        "date": iso,
        "year": year,
        "basis": basis,
        "top_two": [
            {
                "party": None if pa is None else dict(pa),
                "printed_name": pt.get("printed_name"),
                "votes": pt.get("votes"),
                "share_percent": pt.get("share_percent"),
            }
            for pa, pt in top_two
        ],
    }


def _collect_series_bucket(
    series_items: Sequence[Row], ext_items: Sequence[Row] | None
) -> tuple[dict[str, tuple[str, Basis, list[tuple[Row | None, Row]]]], set[str]]:
    by_el: dict[str, tuple[str, Basis, list[tuple[Row | None, Row]]]] = {}
    basis_from_series: dict[str, Basis] = {}
    compared: set[str] = set()
    for s in series_items:
        party, prev_sh = s["party"], False
        for pt in s.get("points", ()):
            slug, iso = str(pt["election"]), str(pt["date"])
            pt_basis: Basis = pt.get("basis", "unknown")
            basis_from_series.setdefault(slug, pt_basis)
            if ext_items is None and (
                pt.get("votes") is not None or pt.get("share_percent") is not None
            ):
                by_el.setdefault(slug, (iso, pt_basis, []))[2].append((party, pt))
            comp = pt.get("comparison")
            if isinstance(comp, Mapping):
                if comp.get("with") is not None and comp.get("points") is not None:
                    compared.add(slug)
            elif pt.get("joined") is True and pt.get("share_percent") is not None and prev_sh:
                compared.add(slug)
            prev_sh = pt.get("share_percent") is not None
    if ext_items is not None:
        for ce in ext_items:
            slug, iso = str(ce["election"]), str(ce["date"])
            ce_basis: Basis = ce.get("basis") or basis_from_series.get(slug, "unknown")
            for opt in ce.get("options", ()):
                if opt.get("votes") is not None or opt.get("share_percent") is not None:
                    by_el.setdefault(slug, (iso, ce_basis, []))[2].append((opt.get("party"), opt))
    return by_el, compared


def _distinct_printed_name(pa: Row | None, pt: Row) -> str | None:
    raw = pt.get("printed_name")
    if not isinstance(raw, str) or not raw:
        return None
    if pa is None:
        return raw
    norm = raw.strip().casefold()
    if norm in (str(pa["short_name"]).strip().casefold(), str(pa["name"]).strip().casefold()):
        return None
    return raw


def _leader_entry(meta: tuple[Row | None, str], els: list[dict[str, Any]]) -> dict[str, Any]:
    pa, name = meta
    leader_basis: SeriesBasis = summarize_basis([e["basis"] for e in els])
    if pa is None:
        return {
            "party": None,
            "printed_name": name,
            "count": len(els),
            "basis": leader_basis,
            "elections": els,
        }
    names = {e.get("printed_name") for e in els}
    shared = next(iter(names)) if len(names) == 1 else None
    entry: dict[str, Any] = {
        "party": dict(pa),
        "count": len(els),
        "basis": leader_basis,
        "elections": els,
    }
    if isinstance(shared, str):
        entry["printed_name"] = shared
    return entry


def compute_series_findings(
    series: Sequence[Row],
    *,
    contest_entries: Sequence[Row] | None = None,
) -> list[dict[str, Any]]:
    """Compute per-contest findings over elections for ``History``, ``PlaceDetail`` or references."""
    by_contest: dict[str, list[Row]] = {}
    for item in series:
        by_contest.setdefault(str(item["contest"]), []).append(item)
    ext_by_contest: dict[str, list[Row]] = {}
    if contest_entries is not None:
        for item in contest_entries:
            ext_by_contest.setdefault(str(item["contest"]), []).append(item)

    results: list[dict[str, Any]] = []
    for c_kind in sorted(
        set(by_contest) | set(ext_by_contest), key=lambda c: (_SERIES_ORD.get(c, 99), c)
    ):
        ext_items = None if contest_entries is None else ext_by_contest.get(c_kind, ())
        by_el, compared_slugs = _collect_series_bucket(by_contest.get(c_kind, ()), ext_items)
        if not by_el:
            continue
        ordered = sorted(by_el.items(), key=lambda kv: (kv[1][0], kv[0]))
        series_basis = summarize_basis([el_basis for _, (_, el_basis, _) in ordered])
        led_map: dict[tuple[str, str], list[dict[str, Any]]] = {}
        meta_map: dict[tuple[str, str], tuple[Row | None, str]] = {}
        snaps: list[dict[str, Any]] = []
        for slug, (iso, el_basis, entries) in ordered:
            year = int(iso[:4])
            key_field = (
                "votes"
                if any(isinstance(pt.get("votes"), int) for _, pt in entries)
                else "share_percent"
            )

            def _score(pair: tuple[Row | None, Row], _kf: str = key_field) -> float:
                val = pair[1].get(_kf)
                return float(val) if val is not None else -1.0

            ranked = sorted(
                entries,
                key=lambda p: (
                    -_score(p),
                    _series_entry_label(p[0], p[1]).casefold(),
                    _series_entry_id(p[0], p[1]),
                ),
            )
            top = _score(ranked[0])
            leaders = [p for p in ranked if _score(p) == top]
            for pa, pt in leaders:
                eid = _series_entry_id(pa, pt)
                meta_map.setdefault(eid, (pa, _series_entry_label(pa, pt)))
                el_entry: dict[str, Any] = {
                    "election": slug,
                    "date": iso,
                    "year": year,
                    "basis": el_basis,
                    "tied": len(leaders) > 1,
                }
                el_printed = _distinct_printed_name(pa, pt)
                if el_printed is not None:
                    el_entry["printed_name"] = el_printed
                led_map.setdefault(eid, []).append(el_entry)
            top_two = (
                ranked
                if len(ranked) <= 2
                else [p for p in ranked if _score(p) >= _score(ranked[1])]
            )
            snaps.append(_series_snapshot(slug, iso, year, el_basis, top_two))
        led = [
            _leader_entry(meta_map[eid], els)
            for eid, els in sorted(
                led_map.items(),
                key=lambda kv: (
                    -len(kv[1]),
                    kv[1][0]["date"],
                    meta_map[kv[0]][1].casefold(),
                    kv[0],
                ),
            )
        ]
        results.append(
            {
                "contest": c_kind,
                "basis": series_basis,
                "elections_count": len(ordered),
                "compared_elections_count": len(compared_slugs & set(by_el)),
                "led": led,
                "first": snaps[0],
                "last": snaps[-1],
            }
        )
    return results


__all__ = [
    "ONE_VOTE_MATTERS_VALID_LIMIT",
    "LatestContestAvailability",
    "LatestPresence",
    "SeriesBasis",
    "annotate_council_seat_changes",
    "build_code_texts",
    "canonical_contest_kind",
    "classify_latest_presence",
    "compute_contest_findings",
    "compute_folded_rest",
    "compute_places_findings",
    "compute_series_findings",
    "evaluate_places_shared_basis",
    "exact_option_share",
    "latest_contest_availability_from_slices",
    "latest_election_by_contest",
    "previous_share_percent",
    "rank_places_for_option",
    "reference_latest_contest_availability",
    "resolve_change_reason",
    "round_whole_percent",
    "summarize_basis",
    "turnout_of_100",
]
