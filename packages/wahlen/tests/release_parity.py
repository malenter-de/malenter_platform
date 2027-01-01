"""Strict bidirectional parity assertions between frozen ``api/`` answers and release CSV files."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from wahlen._release_spec import (
    COUNCIL_CHANGE_COLUMNS,
    COUNCIL_EARLIER_COLUMNS,
    COUNCIL_ELSEWHERE_COLUMNS,
    DIRECT_VOTE_COLUMNS,
    DIRECT_VOTE_COUNT_COLUMNS,
    DIRECT_VOTE_OPTION_COLUMNS,
    DIRECT_VOTE_RESULT_COLUMNS,
    DIRECT_VOTE_RULE_COLUMNS,
    ELECTION_NOTE_COLUMNS,
    GAP_COLUMNS,
)
from wahlen.findings import round_whole_percent
from wahlen.math_rules import round_percent

_GAP_API_KEYS = frozenset({"kind", "from", "to", "missing", "contest", "note"})
_TEXT_KEYS = frozenset({"de", "en"})
_EARLIER_KEYS = frozenset({"election", "date", "source_url", "seats"})
_EARLIER_SEATS_KEYS = frozenset({"total", "majority", "groups", "regular", "source_url"})
_EARLIER_GROUP_KEYS = frozenset(
    {"name", "party_key", "seats", "direct_seats", "women", "men", "seat_change"}
)


def _read_csv_checked(path: Path, expected_columns: tuple[str, ...]) -> list[dict[str, str]]:
    assert path.is_file(), f"Expected release CSV missing: {path}"
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames is not None, f"{path.name}: missing header row"
        assert tuple(reader.fieldnames) == expected_columns, (
            f"{path.name}: header mismatch {tuple(reader.fieldnames)!r} != {expected_columns!r}"
        )
        return list(reader)


def _opt_str(val: str) -> str | None:
    return val if val != "" else None


def _opt_int(val: str) -> int | None:
    return int(val) if val != "" else None


def _bilingual(de_val: str, en_val: str) -> dict[str, str] | None:
    if de_val == "" and en_val == "":
        return None
    assert de_val != "" and en_val != "", f"Half-empty bilingual pair: ({de_val!r}, {en_val!r})"
    return {"de": de_val, "en": en_val}


def assert_gaps_api_matches_csv(release_dir: Path, *, ars: str) -> None:
    """Compare every gap field in ``api/`` against ``gaps.csv``; fail if any field is dropped."""
    csv_rows = _read_csv_checked(release_dir / "gaps.csv", GAP_COLUMNS)
    api_root = release_dir / "api" / "v1" / "elections"
    catalogue = json.loads((api_root / f"{ars}.json").read_text(encoding="utf-8"))
    assert "gaps" in catalogue, "Catalogue answer missing 'gaps'"

    csv_gaps: list[dict[str, Any]] = []
    for idx, row in enumerate(csv_rows, start=1):
        assert row["ars"] == ars
        assert int(row["position"]) == idx
        csv_gaps.append(
            {
                "kind": row["kind"],
                "from": row["from_date"],
                "to": row["to_date"],
                "missing": row["missing"],
                "contest": _opt_str(row["contest"]),
                "note": {"de": row["note_de"], "en": row["note_en"]},
            }
        )

    api_gaps = catalogue["gaps"]
    for item in api_gaps:
        assert set(item.keys()) == _GAP_API_KEYS, f"Unexpected API gap keys: {sorted(item)}"
        assert set(item["note"].keys()) == _TEXT_KEYS

    def _gap_key(g: dict[str, Any]) -> tuple[str, str, str, str, str, str]:
        return (
            g["from"],
            g["kind"],
            g["to"],
            g["missing"],
            g["contest"] or "",
            g["note"]["de"],
        )

    assert sorted(api_gaps, key=_gap_key) == sorted(csv_gaps, key=_gap_key)

    history_dir = api_root / ars / "history"
    if history_dir.is_dir():
        for hist_path in sorted(history_dir.glob("*.json")):
            hist = json.loads(hist_path.read_text(encoding="utf-8"))
            kind = hist["kind"]
            for item in hist["gaps"]:
                assert set(item.keys()) == _GAP_API_KEYS
            expected_kind_gaps = [g for g in csv_gaps if g["kind"] == kind]
            assert sorted(hist["gaps"], key=_gap_key) == sorted(expected_kind_gaps, key=_gap_key)


def assert_direct_votes_api_matches_csv(release_dir: Path, *, ars: str) -> None:
    """Compare ``direct-votes.json`` against all five direct-vote CSVs; fail on any dropped field."""
    dv_rows = _read_csv_checked(release_dir / "direct_votes.csv", DIRECT_VOTE_COLUMNS)
    opt_rows = _read_csv_checked(
        release_dir / "direct_vote_options.csv", DIRECT_VOTE_OPTION_COLUMNS
    )
    res_rows = _read_csv_checked(
        release_dir / "direct_vote_results.csv", DIRECT_VOTE_RESULT_COLUMNS
    )
    cnt_rows = _read_csv_checked(release_dir / "direct_vote_counts.csv", DIRECT_VOTE_COUNT_COLUMNS)
    rule_rows = _read_csv_checked(release_dir / "direct_vote_rules.csv", DIRECT_VOTE_RULE_COLUMNS)

    dv_json_path = release_dir / "api" / "v1" / "elections" / ars / "direct-votes.json"
    if not dv_json_path.is_file():
        assert dv_rows == []
        assert opt_rows == []
        assert res_rows == []
        assert cnt_rows == []
        assert rule_rows == []
        return

    api_doc = json.loads(dv_json_path.read_text(encoding="utf-8"))
    for key in ("votes", "petitions", "rules"):
        assert key in api_doc, f"direct-votes.json missing {key!r}"

    opts_by_pos: dict[int, list[dict[str, Any]]] = {}
    for r in opt_rows:
        assert r["ars"] == ars
        vpos = int(r["direct_vote_position"])
        opts_by_pos.setdefault(vpos, []).append(
            {
                "position": int(r["option_position"]),
                "name": {"de": r["name_de"], "en": r["name_en"]},
                "text": {"de": r["text_de"], "en": r["text_en"]},
            }
        )

    counts_by_vr: dict[tuple[int, int], dict[int, int | None]] = {}
    for r in cnt_rows:
        assert r["ars"] == ars
        key = (int(r["direct_vote_position"]), int(r["result_position"]))
        counts_by_vr.setdefault(key, {})[int(r["option_position"])] = _opt_int(r["votes"])

    res_by_pos: dict[int, list[dict[str, Any]]] = {}
    for r in res_rows:
        assert r["ars"] == ars
        vpos = int(r["direct_vote_position"])
        rpos = int(r["result_position"])
        entitled = _opt_int(r["entitled"])
        voters = _opt_int(r["voters"])
        invalid = _opt_int(r["invalid"])
        valid = _opt_int(r["valid"])
        vote_opts = opts_by_pos.get(vpos, [])
        cnt_map = counts_by_vr.get((vpos, rpos), {})
        assert len(cnt_map) == len(vote_opts), (
            f"direct_vote_counts mismatch for vote {vpos} result {rpos}"
        )
        option_results = []
        for opt in vote_opts:
            opt_votes = cnt_map[opt["position"]]
            option_results.append(
                {
                    "name": opt["name"],
                    "votes": opt_votes,
                    "share_percent": round_percent(opt_votes, valid),
                    "of_entitled_percent": round_percent(opt_votes, entitled),
                }
            )
        res_by_pos.setdefault(vpos, []).append(
            {
                "area_name": {"de": r["area_name_de"], "en": r["area_name_en"]},
                "area_level": r["area_level"],
                "entitled": entitled,
                "voters": voters,
                "turnout_percent": round_percent(voters, entitled),
                "turnout_of_100": round_whole_percent(voters, entitled),
                "invalid": invalid,
                "valid": valid,
                "options": option_results,
                "source_url": r["source_url"],
                "source_title": {"de": r["source_title_de"], "en": r["source_title_en"]},
                "source_ref": r["source_ref"],
            }
        )

    csv_votes: list[dict[str, Any]] = []
    csv_petitions: list[dict[str, Any]] = []
    for idx, r in enumerate(dv_rows, start=1):
        assert r["ars"] == ars
        vpos = int(r["position"])
        assert vpos == idx
        if r["kind"] == "petition":
            assert r["outcome"] == "inadmissible"
            assert r["scope"] == ""
            assert r["question_note_de"] == "" and r["question_note_en"] == ""
            assert opts_by_pos.get(vpos, []) == []
            assert res_by_pos.get(vpos, []) == []
            csv_petitions.append(
                {
                    "year": int(r["year"]),
                    "date": _opt_str(r["vote_date"]),
                    "title": {"de": r["title_de"], "en": r["title_en"]},
                    "note": {"de": r["note_de"], "en": r["note_en"]},
                    "source_url": r["source_url"],
                    "source_title": {"de": r["source_title_de"], "en": r["source_title_en"]},
                    "checked_on": _opt_str(r["checked_on"]),
                }
            )
        else:
            assert int(r["year"]) == int(r["vote_date"][:4])
            csv_votes.append(
                {
                    "kind": r["kind"],
                    "date": r["vote_date"],
                    "title": {"de": r["title_de"], "en": r["title_en"]},
                    "question_note": {"de": r["question_note_de"], "en": r["question_note_en"]},
                    "scope": r["scope"],
                    "outcome": r["outcome"],
                    "note": _bilingual(r["note_de"], r["note_en"]),
                    "checked_on": r["checked_on"],
                    "source_url": _opt_str(r["source_url"]),
                    "source_title": _bilingual(r["source_title_de"], r["source_title_en"]),
                    "options": [
                        {"name": o["name"], "text": o["text"]} for o in opts_by_pos.get(vpos, [])
                    ],
                    "results": res_by_pos.get(vpos, []),
                }
            )

    rules_grouped: dict[int, dict[str, Any]] = {}
    for r in rule_rows:
        assert r["ars"] == ars
        rpos = int(r["rule_position"])
        entry = rules_grouped.setdefault(
            rpos,
            {
                "level": r["level"],
                "title": {"de": r["title_de"], "en": r["title_en"]},
                "steps": [],
                "source_url": r["source_url"],
                "source_title": {"de": r["source_title_de"], "en": r["source_title_en"]},
                "as_of": r["as_of"],
                "checked_on": r["checked_on"],
            },
        )
        assert int(r["step_position"]) == len(entry["steps"]) + 1
        entry["steps"].append({"de": r["step_de"], "en": r["step_en"]})
    assert sorted(rules_grouped) == list(range(1, len(rules_grouped) + 1))
    csv_rules = [rules_grouped[k] for k in sorted(rules_grouped)]

    assert api_doc["votes"] == csv_votes
    assert api_doc["petitions"] == csv_petitions
    assert api_doc["rules"] == csv_rules


def _is_unmappable_second_source_seats(
    slug: str,
    seats_api: dict[str, Any],
    lead_options: list[dict[str, str]],
    second_source_slugs: set[str],
) -> bool:
    """Return whether ``seats_api`` came from a second source with a group matching no ballot option."""
    if seats_api.get("source_url") is not None or slug not in second_source_slugs:
        return False
    party_keys = {r["party_key"] for r in lead_options if r["party_key"] != ""}
    name_counts: dict[str, int] = {}
    for r in lead_options:
        labels = {r["printed_name"].strip().casefold()}
        if r["printed_short"]:
            labels.add(r["printed_short"].strip().casefold())
        for lbl in labels:
            name_counts[lbl] = name_counts.get(lbl, 0) + 1
    unique_names = {lbl for lbl, cnt in name_counts.items() if cnt == 1}
    for grp in seats_api["groups"]:
        pkey = grp.get("party_key")
        if pkey is not None:
            if pkey not in party_keys:
                return True
        elif grp["name"].strip().casefold() not in unique_names:
            return True
    return False


def _assert_election_seats_match_csv(
    ars: str,
    slug: str,
    seats_api: dict[str, Any],
    seat_rows: list[dict[str, str]],
    opts_by_key: dict[tuple[str, str, str, str], dict[str, str]],
) -> None:
    """Join ``seats.csv`` rows with ``options.csv`` and compare every seat figure against ``api/``."""
    assert seat_rows, f"seats.csv missing rows for {slug!r}"
    urls = {_opt_str(r["source_url"]) for r in seat_rows}
    assert urls == {seats_api.get("source_url")}
    regulars = {_opt_int(r["regular_seats"]) for r in seat_rows}
    assert regulars == {seats_api.get("regular")}
    awardeds = {_opt_int(r["awarded_seats"]) for r in seat_rows}
    assert awardeds == {seats_api["total"]}

    csv_groups: list[tuple[str | None, int, int | None, int | None, int | None]] = []
    for r in seat_rows:
        assert r["ars"] == ars
        opt_key = (slug, r["contest_kind"], r["contest_position"], r["option_position"])
        assert opt_key in opts_by_key, f"seats.csv references unknown option {opt_key!r}"
        opt = opts_by_key[opt_key]
        seats_val = _opt_int(r["seats"])
        women_val = _opt_int(r["women"])
        men_val = _opt_int(r["men"])
        if seats_val is None:
            assert women_val is not None and men_val is not None, (
                f"seats.csv row {opt_key!r} has neither seats nor women+men"
            )
            eff_seats = women_val + men_val
        else:
            eff_seats = seats_val
        if eff_seats == 0:
            continue
        csv_groups.append(
            (
                _opt_str(opt["party_key"]),
                eff_seats,
                _opt_int(r["direct_seats"]),
                women_val,
                men_val,
            )
        )

    api_groups = [
        (
            g["party_key"],
            g["seats"],
            g["direct_seats"],
            g.get("women"),
            g.get("men"),
        )
        for g in seats_api["groups"]
    ]

    def _sort_key(
        item: tuple[str | None, int, int | None, int | None, int | None],
    ) -> tuple[str, int, int, int, int]:
        return (
            item[0] or "",
            item[1],
            -1 if item[2] is None else item[2],
            -1 if item[3] is None else item[3],
            -1 if item[4] is None else item[4],
        )

    assert sorted(csv_groups, key=_sort_key) == sorted(api_groups, key=_sort_key)


def assert_council_and_notes_api_matches_csv(release_dir: Path, *, ars: str) -> None:
    """Compare council extras, election notes, unresolved places and reference reasons vs CSVs."""
    api_base = release_dir / "api" / "v1" / "elections" / ars
    earlier_rows = _read_csv_checked(release_dir / "council_earlier.csv", COUNCIL_EARLIER_COLUMNS)
    change_rows = _read_csv_checked(release_dir / "council_changes.csv", COUNCIL_CHANGE_COLUMNS)
    elsewhere_rows = _read_csv_checked(
        release_dir / "council_elsewhere.csv", COUNCIL_ELSEWHERE_COLUMNS
    )
    enote_rows = _read_csv_checked(release_dir / "election_notes.csv", ELECTION_NOTE_COLUMNS)

    council_path = api_base / "council.json"
    if not council_path.is_file():
        assert earlier_rows == []
        assert change_rows == []
        assert elsewhere_rows == []
    else:
        c_api = json.loads(council_path.read_text(encoding="utf-8"))
        # Earlier councils (ignoring derived majority & seat_change).
        grouped_earlier: dict[str, dict[str, Any]] = {}
        order_earlier: list[str] = []
        for r in earlier_rows:
            assert r["ars"] == ars
            slug = r["election_slug"]
            if slug not in grouped_earlier:
                order_earlier.append(slug)
                grouped_earlier[slug] = {
                    "election": slug,
                    "date": r["election_date"],
                    "source_url": r["source_url"],
                    "total": int(r["total_seats"]),
                    "regular": _opt_int(r["regular_seats"]),
                    "groups": [],
                }
            assert int(r["group_position"]) == len(grouped_earlier[slug]["groups"]) + 1
            grouped_earlier[slug]["groups"].append(
                {
                    "name": r["group_name"],
                    "party_key": _opt_str(r["party_key"]),
                    "seats": int(r["seats"]),
                    "direct_seats": _opt_int(r["direct_seats"]),
                    "women": _opt_int(r["women"]),
                    "men": _opt_int(r["men"]),
                }
            )
        for e in c_api["earlier"]:
            assert set(e) == _EARLIER_KEYS, f"Unexpected earlier[] keys: {sorted(e)}"
            assert set(e["seats"]) <= _EARLIER_SEATS_KEYS
            for g in e["seats"]["groups"]:
                assert set(g) <= _EARLIER_GROUP_KEYS, f"Unexpected earlier group keys: {sorted(g)}"
        api_earlier = [
            {
                "election": e["election"],
                "date": e["date"],
                "source_url": e["source_url"],
                "total": e["seats"]["total"],
                "regular": e["seats"].get("regular"),
                "groups": [
                    {
                        "name": g["name"],
                        "party_key": g["party_key"],
                        "seats": g["seats"],
                        "direct_seats": g["direct_seats"],
                        "women": g.get("women"),
                        "men": g.get("men"),
                    }
                    for g in e["seats"]["groups"]
                ],
            }
            for e in c_api["earlier"]
        ]
        assert api_earlier == [grouped_earlier[s] for s in order_earlier]

        csv_changes: list[dict[str, Any]] = []
        for idx, r in enumerate(change_rows, start=1):
            assert r["ars"] == ars
            assert int(r["position"]) == idx
            assert r["election_slug"] == c_api["election"]
            csv_changes.append(
                {
                    "date": _opt_str(r["change_date"]),
                    "group": r["group_name"],
                    "source_url": _opt_str(r["source_url"]),
                    "note": _bilingual(r["note_de"], r["note_en"]),
                }
            )
        assert c_api["changes"] == csv_changes

        csv_elsewhere: list[dict[str, Any]] = []
        for r in elsewhere_rows:
            assert r["ars"] == ars
            csv_elsewhere.append(
                {
                    "level": r["level"],
                    "title": {"de": r["title_de"], "en": r["title_en"]},
                    "url": r["url"],
                }
            )
        assert c_api["elsewhere"] == csv_elsewhere

    # Unresolved places, election notes, references_reason, source.note, seat.source_url, ref.reason
    with (release_dir / "elections.csv").open(encoding="utf-8", newline="") as h:
        elecs_by_slug = {r["slug"]: r for r in csv.DictReader(h)}
    with (release_dir / "sources.csv").open(encoding="utf-8", newline="") as h:
        srcs_by_key = {(r["election_slug"], r["source_id"]): r for r in csv.DictReader(h)}
    second_source_slugs = {
        slug for (slug, _), srow in srcs_by_key.items() if srow["role"] == "second_source"
    }
    lead_opts_by_slug: dict[str, list[dict[str, str]]] = {}
    opts_by_key: dict[tuple[str, str, str, str], dict[str, str]] = {}
    with (release_dir / "options.csv").open(encoding="utf-8", newline="") as h:
        for r in csv.DictReader(h):
            opts_by_key[
                (r["election_slug"], r["contest_kind"], r["contest_position"], r["option_position"])
            ] = r
            if r["contest_leads"] == "true":
                lead_opts_by_slug.setdefault(r["election_slug"], []).append(r)
    seats_by_slug: dict[str, list[dict[str, str]]] = {}
    with (release_dir / "seats.csv").open(encoding="utf-8", newline="") as h:
        for r in csv.DictReader(h):
            seats_by_slug.setdefault(r["election_slug"], []).append(r)
    with (release_dir / "reference_turnout.csv").open(encoding="utf-8", newline="") as h:
        ref_reason_by_key: dict[tuple[str, str], dict[str, str] | None] = {}
        for r in csv.DictReader(h):
            key = (r["election_slug"], r["area_key"])
            reason = _bilingual(r["reason_de"], r["reason_en"])
            if key in ref_reason_by_key:
                assert ref_reason_by_key[key] == reason
            else:
                ref_reason_by_key[key] = reason

    places_api = json.loads((api_base / "places.json").read_text(encoding="utf-8"))
    api_unresolved = {u["election"]: u["reason"] for u in places_api["unresolved"]}
    csv_unresolved = {
        slug: reason
        for slug, r in elecs_by_slug.items()
        if (
            reason := _bilingual(r["places_unresolved_reason_de"], r["places_unresolved_reason_en"])
        )
        is not None
    }
    assert api_unresolved == csv_unresolved

    enotes_by_slug: dict[str, list[dict[str, str]]] = {}
    for r in enote_rows:
        assert r["ars"] == ars
        bucket = enotes_by_slug.setdefault(r["election_slug"], [])
        assert int(r["position"]) == len(bucket) + 1
        bucket.append({"de": r["note_de"], "en": r["note_en"]})

    assert set(elecs_by_slug) == {f.stem for f in (api_base / "elections").glob("*.json")}
    assert set(enotes_by_slug) <= set(elecs_by_slug)

    for slug, erow in elecs_by_slug.items():
        ed = json.loads((api_base / "elections" / f"{slug}.json").read_text(encoding="utf-8"))
        assert [{"de": n["de"], "en": n["en"]} for n in ed.get("notes", [])] == enotes_by_slug.get(
            slug, []
        )
        assert ed["references_reason"] == _bilingual(
            erow["references_reason_de"], erow["references_reason_en"]
        )
        for src in ed["sources"]:
            srow = srcs_by_key[(slug, src["id"])]
            assert src.get("note") == _bilingual(srow["note_de"], srow["note_en"])
        if ed["seats"] is not None:
            seat_rows = seats_by_slug.get(slug, [])
            if not seat_rows and _is_unmappable_second_source_seats(
                slug,
                ed["seats"],
                lead_opts_by_slug.get(slug, []),
                second_source_slugs,
            ):
                pass
            else:
                _assert_election_seats_match_csv(ars, slug, ed["seats"], seat_rows, opts_by_key)
        for ref in ed["references"]:
            assert ref["reason"] == ref_reason_by_key[(slug, ref["area"]["key"])]


def assert_unit_place_comparability_matches_api(
    release_dir: Path, *, ars: str
) -> list[tuple[str, str]]:
    """Compare ``places.json`` ``membership[].comparable`` with ``units.csv`` ``place_comparable``.

    ``units.csv`` ``place_comparable`` covers changed boundaries only; the one
    allowed difference is ``units.csv`` saying ``true`` while ``places.json``
    says ``false`` with a non-empty non-boundary ``break_reason`` (for example a
    merged ballot box or a break across a skipped election). Returns those
    ``(place_slug, election_slug)`` pairs so callers can verify the branch ran.
    """
    api_base = release_dir / "api" / "v1" / "elections" / ars
    places_api = json.loads((api_base / "places.json").read_text(encoding="utf-8"))
    with (release_dir / "units.csv").open(encoding="utf-8", newline="") as handle:
        units_by_pe: dict[tuple[str, str], list[dict[str, str]]] = {}
        for r in csv.DictReader(handle):
            if r["place_slug"]:
                units_by_pe.setdefault((r["place_slug"], r["election_slug"]), []).append(r)

    non_boundary_breaks: list[tuple[str, str]] = []
    for place in places_api["places"]:
        pslug = place["slug"]
        for mem in place["membership"]:
            eslug = mem["election"]
            rows = units_by_pe.get((pslug, eslug), [])
            assert rows, f"units.csv missing rows for place {pslug!r} in {eslug!r}"
            csv_flags = {r["place_comparable"] for r in rows}
            assert len(csv_flags) == 1, (
                f"Mixed place_comparable for ({pslug}, {eslug}): {csv_flags}"
            )
            csv_comp = next(iter(csv_flags)) == "true"
            csv_reasons = {(r["place_break_reason_de"], r["place_break_reason_en"]) for r in rows}
            assert len(csv_reasons) == 1
            csv_reason = _bilingual(*next(iter(csv_reasons)))
            api_comp = mem["comparable"]
            api_reason = mem["break_reason"]

            if api_comp:
                assert csv_comp, f"API comparable=True but units.csv false for ({pslug}, {eslug})"
                assert csv_reason is None
                assert api_reason is None
            elif not csv_comp:
                # Boundary break recorded in units.csv must agree with places.json.
                assert api_reason == csv_reason
            else:
                # Allowed difference: units.csv covers boundaries only; places.json
                # carries anomaly / multi-election breaks with an explicit bilingual reason.
                assert api_reason is not None
                assert api_reason["de"].strip() and api_reason["en"].strip()
                non_boundary_breaks.append((pslug, eslug))
    return non_boundary_breaks
