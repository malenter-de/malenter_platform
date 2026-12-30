"""Pure place-spread and council seat-change helpers for ``wahlen.findings``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction
from typing import Any

from wahlen._glance_rules import (
    REASON_MUNICIPALITY_DIFFERENT_BASIS,
    REASON_NO_REFERENCE_AREA,
    REASON_OPTION_NOT_IN_MUNICIPALITY,
    REASON_OPTION_NOT_IN_PLACE,
    REASON_OPTION_NOT_IN_REFERENCE,
    REASON_PLACE_CONTEST_ABSENT,
    REASON_PLACE_MISSING_FIGURE,
    REASON_PLACES_DIFFERENT_BASIS,
    REASON_PLACES_SINGLE_PLACE,
    REASON_PLACES_UNKNOWN_BASIS,
    REASON_REFERENCE_DIFFERENT_BASIS,
    SeriesBasis,
    exact_option_share,
    summarize_basis,
)
from wahlen.math_rules import REASON_NO_PARTY_IDENTITY
from wahlen.model import Basis, BilingualText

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


def _place_missing_ref(place: Row, reason: Mapping[str, str]) -> dict[str, Any]:
    return {
        "slug": place["slug"],
        "name": place["name"],
        "reason": {"de": str(reason["de"]), "en": str(reason["en"])},
    }


def _place_contest_for(place: Row, contest_kind: str) -> Row | None:
    return next((c for c in place.get("contests", ()) if c["kind"] == contest_kind), None)


def evaluate_places_shared_basis(
    places: Sequence[Row],
    contest_kind: str,
    *,
    place_refusals: Mapping[str, BilingualText] | None = None,
) -> tuple[SeriesBasis, bool, dict[str, str] | None, list[dict[str, Any]]]:
    """Evaluate whether places of ``contest_kind`` share one comparable counting basis.

    Returns ``(shared_basis, comparable, comparison_reason, place_entries)`` where
    ``place_entries`` follows the places' own order and states each place's basis,
    comparability flag, and bilingual refusal reason (when incomparable).
    """
    # Classify each place individually first; uncounted or refused places never
    # poison ``shared_basis`` for the counted places.
    pre: list[tuple[str, str, Basis, dict[str, str] | None]] = []
    counted_bases: list[Basis] = []
    known_basis_counts: dict[Basis, int] = {}
    first_refusal: dict[str, str] | None = None

    for pl in places:
        slug = str(pl["slug"])
        name = str(pl["name"])
        pc = _place_contest_for(pl, contest_kind)
        if pc is None:
            reason_d = REASON_PLACE_CONTEST_ABSENT.to_dict()
            pre.append((slug, name, pl["basis"], reason_d))
            if first_refusal is None:
                first_refusal = reason_d
            continue
        pl_basis: Basis = pc["turnout"]["basis"]
        refusal = None if place_refusals is None else place_refusals.get(slug)
        if refusal is not None:
            reason_d = refusal.to_dict()
            pre.append((slug, name, pl_basis, reason_d))
            if first_refusal is None:
                first_refusal = reason_d
            continue
        has_any_share = any(o.get("share_percent") is not None for o in pc.get("options", ()))
        if not has_any_share:
            reason_d = REASON_PLACE_MISSING_FIGURE.to_dict()
            pre.append((slug, name, pl_basis, reason_d))
            if first_refusal is None:
                first_refusal = reason_d
            continue
        counted_bases.append(pl_basis)
        if pl_basis == "unknown":
            reason_d = REASON_PLACES_UNKNOWN_BASIS.to_dict()
            pre.append((slug, name, pl_basis, reason_d))
            if first_refusal is None:
                first_refusal = reason_d
            continue
        known_basis_counts[pl_basis] = known_basis_counts.get(pl_basis, 0) + 1
        pre.append((slug, name, pl_basis, None))

    if counted_bases:
        shared_basis = summarize_basis(counted_bases)
    else:
        fallback_bases = [
            pc["turnout"]["basis"]
            for pl in places
            if (pc := _place_contest_for(pl, contest_kind)) is not None
        ]
        shared_basis = summarize_basis(fallback_bases)

    entries: list[dict[str, Any]] = []
    for slug, name, pl_basis, pre_reason in pre:
        if pre_reason is not None:
            entries.append(
                {
                    "slug": slug,
                    "name": name,
                    "basis": pl_basis,
                    "comparable": False,
                    "reason": pre_reason,
                }
            )
            continue
        if known_basis_counts.get(pl_basis, 0) >= 2:
            entries.append(
                {
                    "slug": slug,
                    "name": name,
                    "basis": pl_basis,
                    "comparable": True,
                    "reason": None,
                }
            )
            continue
        lone_reason = (
            REASON_PLACES_DIFFERENT_BASIS.to_dict()
            if shared_basis == "mixed"
            else REASON_PLACES_SINGLE_PLACE.to_dict()
        )
        entries.append(
            {
                "slug": slug,
                "name": name,
                "basis": pl_basis,
                "comparable": False,
                "reason": lone_reason,
            }
        )

    if shared_basis == "mixed":
        return shared_basis, False, REASON_PLACES_DIFFERENT_BASIS.to_dict(), entries
    if shared_basis == "unknown":
        return shared_basis, False, REASON_PLACES_UNKNOWN_BASIS.to_dict(), entries
    comparable_count = sum(1 for e in entries if e["comparable"])
    if comparable_count >= 2:
        return shared_basis, True, None, entries
    if sum(known_basis_counts.values()) == 1:
        return shared_basis, False, REASON_PLACES_SINGLE_PLACE.to_dict(), entries
    return (
        shared_basis,
        False,
        first_refusal or REASON_PLACE_MISSING_FIGURE.to_dict(),
        entries,
    )


def _resolve_ranking_basis(place_entries: Sequence[Row]) -> Basis | None:
    """Return the single known basis for ranked places, or ``None`` when none can be chosen.

    When exactly one known basis has two or more comparable places, that basis is used even
    if another place counted differently (that other place is listed in ``missing_places``).
    When a single counted place exists on one known basis (``REASON_PLACES_SINGLE_PLACE``),
    it still carries its figure on that basis rather than being reported as missing.
    """
    comp_bases = {
        e["basis"] for e in place_entries if e.get("comparable") and e.get("basis") != "unknown"
    }
    if len(comp_bases) == 1:
        return next(iter(comp_bases))
    if len(comp_bases) > 1:
        return None
    single_dict = REASON_PLACES_SINGLE_PLACE.to_dict()
    single_bases = {
        e["basis"]
        for e in place_entries
        if e.get("reason") == single_dict and e.get("basis") != "unknown"
    }
    if len(single_bases) == 1:
        return next(iter(single_bases))
    return None


def rank_places_for_option(
    okey: tuple[str, str],
    *,
    places: Sequence[Row],
    place_entries: Sequence[Row],
    contest_kind: str,
    contest_comparable: bool,
    comparison_reason: Mapping[str, str] | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Rank places for one option from largest exact share down; ties keep places' own order.

    Places without a comparable figure are returned in ``missing_places`` with a
    bilingual reason in the places' own order, never as zero.
    """
    present: list[tuple[Fraction, int, dict[str, Any]]] = []
    missing: list[dict[str, Any]] = []
    fallback_reason = comparison_reason or REASON_PLACE_MISSING_FIGURE.to_dict()
    ranking_basis = _resolve_ranking_basis(place_entries)
    single_dict = REASON_PLACES_SINGLE_PLACE.to_dict()

    for idx, (pl, entry) in enumerate(zip(places, place_entries, strict=True)):
        if ranking_basis is None:
            missing.append(_place_missing_ref(pl, entry.get("reason") or fallback_reason))
            continue
        eligible = (
            entry.get("comparable")
            or (not contest_comparable and entry.get("reason") == single_dict)
        ) and entry.get("basis") == ranking_basis
        if not eligible:
            missing.append(_place_missing_ref(pl, entry.get("reason") or fallback_reason))
            continue
        pc = _place_contest_for(pl, contest_kind)
        if pc is None:
            missing.append(_place_missing_ref(pl, REASON_PLACE_CONTEST_ABSENT.to_dict()))
            continue
        po = next((o for o in pc.get("options", ()) if _match_key(o) == okey), None)
        if po is None:
            missing.append(_place_missing_ref(pl, REASON_OPTION_NOT_IN_PLACE.to_dict()))
            continue
        if po.get("share_percent") is None:
            missing.append(_place_missing_ref(pl, REASON_PLACE_MISSING_FIGURE.to_dict()))
            continue
        sh = float(po["share_percent"])
        exact = exact_option_share(po.get("votes"), pc["turnout"].get("valid"), sh)
        present.append((exact, idx, _place_share_ref(pl, po)))

    present.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in present], missing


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
        sh = float(po["share_percent"])
        exact = exact_option_share(po.get("votes"), pc["turnout"].get("valid"), sh)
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


def _match_references_on_basis(
    opt: Row,
    c_kind: str,
    basis: str,
    references: Sequence[Row],
    probe: Row | None,
) -> list[dict[str, Any]]:
    refs_out: list[dict[str, Any]] = []
    if basis not in ("all", "ballot_box") or opt.get("party_key") is None:
        return refs_out
    rfield = "result" if basis == "all" else "ballot_box_result"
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
            refs_out.append(
                {
                    "area_key": ak,
                    "name": ro["printed_short"],
                    "share_percent": ro["share_percent"],
                    "votes": ro["votes"],
                }
            )
    return refs_out


def _ranking_references_reason(
    opt: Row,
    c_kind: str,
    ranking_basis: Basis | None,
    references: Sequence[Row],
    references_reason: Mapping[str, str] | None,
    comparison_reason: Mapping[str, str] | None,
    ranking_refs_out: Sequence[Row],
) -> dict[str, str] | None:
    if ranking_refs_out:
        return None
    if ranking_basis is None:
        return (
            dict(comparison_reason)
            if comparison_reason is not None
            else REASON_REFERENCE_DIFFERENT_BASIS.to_dict()
        )
    if not references:
        return (
            {"de": str(references_reason["de"]), "en": str(references_reason["en"])}
            if isinstance(references_reason, Mapping)
            and "de" in references_reason
            and "en" in references_reason
            else REASON_NO_REFERENCE_AREA.to_dict()
        )
    if opt.get("party_key") is None:
        return REASON_NO_PARTY_IDENTITY.to_dict()
    if ranking_basis not in ("all", "ballot_box"):
        return REASON_REFERENCE_DIFFERENT_BASIS.to_dict()
    rfield = "result" if ranking_basis == "all" else "ballot_box_result"
    has_ref_contest = any(c["kind"] == c_kind for ref in references for c in ref.get(rfield, ()))
    if not has_ref_contest:
        return REASON_REFERENCE_DIFFERENT_BASIS.to_dict()
    return REASON_OPTION_NOT_IN_REFERENCE.to_dict()


def _place_party_spread(
    opt: Row,
    c_kind: str,
    basis: str,
    counted: Sequence[tuple[Row, Row]],
    muni_by_key: Mapping[tuple[str, str], Row],
    references: Sequence[Row],
    *,
    all_places: Sequence[Row],
    place_entries: Sequence[Row],
    ranking_basis: Basis | None,
    contest_comparable: bool,
    comparison_reason: Mapping[str, str] | None,
    shared_muni_by_key: Mapping[tuple[str, str], Row] | None,
    references_reason: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    okey = _match_key(opt)
    lo, hi, p_opts = _place_extremes(okey, counted) if basis != "unknown" else ([], [], [])
    ranked_places, missing_places = rank_places_for_option(
        okey,
        places=all_places,
        place_entries=place_entries,
        contest_kind=c_kind,
        contest_comparable=contest_comparable,
        comparison_reason=comparison_reason,
    )
    mo = muni_by_key.get(okey)
    muni_ref = None if mo is None else {"share_percent": mo["share_percent"], "votes": mo["votes"]}
    probe = mo if mo is not None else (p_opts[0] if p_opts else None)
    refs_out = _match_references_on_basis(opt, c_kind, basis, references, probe)

    if ranking_basis is None:
        ranking_muni_ref: dict[str, Any] | None = None
        ranking_muni_reason: dict[str, str] | None = (
            dict(comparison_reason)
            if comparison_reason is not None
            else REASON_MUNICIPALITY_DIFFERENT_BASIS.to_dict()
        )
        ranking_refs_out: list[dict[str, Any]] = []
    else:
        smo = None if shared_muni_by_key is None else shared_muni_by_key.get(okey)
        if smo is not None:
            ranking_muni_ref = {"share_percent": smo["share_percent"], "votes": smo["votes"]}
            ranking_muni_reason = None
        else:
            ranking_muni_ref = None
            ranking_muni_reason = (
                REASON_MUNICIPALITY_DIFFERENT_BASIS.to_dict()
                if shared_muni_by_key is None
                else REASON_OPTION_NOT_IN_MUNICIPALITY.to_dict()
            )
        shared_probe = smo if smo is not None else probe
        ranking_refs_out = _match_references_on_basis(
            opt, c_kind, ranking_basis, references, shared_probe
        )
    ranking_refs_reason = _ranking_references_reason(
        opt,
        c_kind,
        ranking_basis,
        references,
        references_reason,
        comparison_reason,
        ranking_refs_out,
    )

    return {
        "party_key": opt.get("party_key"),
        "printed_name": opt["printed_name"],
        "printed_short": opt.get("printed_short"),
        "places": ranked_places,
        "missing_places": missing_places,
        "ranking_municipality": ranking_muni_ref,
        "ranking_municipality_reason": ranking_muni_reason,
        "ranking_references": ranking_refs_out,
        "ranking_references_reason": ranking_refs_reason,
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


def compute_places_findings(
    detail: Row,
    *,
    place_refusals: Mapping[str, BilingualText] | None = None,
) -> list[dict[str, Any]]:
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
        shared_basis, contest_comparable, comparison_reason, place_entries = (
            evaluate_places_shared_basis(places, c_kind, place_refusals=place_refusals)
        )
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
        bb_c = bb_map.get(c_kind)
        muni_c = _select_muni_contest(basis, res_c, bb_c)
        ranking_basis = _resolve_ranking_basis(place_entries)
        shared_muni_c = (
            _select_muni_contest(ranking_basis, res_c, bb_c) if ranking_basis is not None else None
        )
        src = res_c if res_c is not None else (muni_c if muni_c is not None else shared_muni_c)
        unfolded = [o for o in src["options"] if not o.get("folded")] if src is not None else []
        muni_by_key = {_match_key(o): o for o in muni_c["options"]} if muni_c is not None else {}
        shared_muni_by_key = (
            {_match_key(o): o for o in shared_muni_c["options"]}
            if shared_muni_c is not None
            else None
        )
        raw_refs_reason = detail.get("references_reason")
        refs_reason = raw_refs_reason if isinstance(raw_refs_reason, Mapping) else None
        out.append(
            {
                "contest": c_kind,
                "basis": basis,
                "shared_basis": shared_basis,
                "comparable": contest_comparable,
                "comparison_reason": comparison_reason,
                "places": place_entries,
                "places_count": len(counted),
                "led": led,
                "parties": [
                    _place_party_spread(
                        o,
                        c_kind,
                        basis,
                        counted,
                        muni_by_key,
                        refs,
                        all_places=places,
                        place_entries=place_entries,
                        ranking_basis=ranking_basis,
                        contest_comparable=contest_comparable,
                        comparison_reason=comparison_reason,
                        shared_muni_by_key=shared_muni_by_key,
                        references_reason=refs_reason,
                    )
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
