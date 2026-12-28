"""Independent reference-area recounting for ``recount.py``.

Reads federal ZIP archives with ``zipfile`` + ``csv`` and party/alliance tables
with ``tomllib`` — imports nothing from this project.
"""

from __future__ import annotations

import csv
import io
import re
import tomllib
import zipfile
from collections.abc import Mapping
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import recount_sources as src


def _percent(part: int, whole: int) -> float:
    exact = Decimal(part) * 100 / Decimal(whole)
    return float(exact.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _diff_percent(a_part: int, a_whole: int, b_part: int, b_whole: int) -> float:
    exact = (Decimal(a_part) * 100 / Decimal(a_whole)) - (Decimal(b_part) * 100 / Decimal(b_whole))
    val = float(exact.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    return 0.0 if val == 0.0 else val


def _norm_label(text: str) -> str:
    return " ".join(text.split()).casefold()


def _clean_label(text: str) -> str:
    return " ".join(text.split())


def load_party_tables(
    instance: Path,
) -> tuple[
    dict[str, list[tuple[str, tuple[str, ...] | None, str]]],
    dict[str, tuple[str, tuple[str, ...]]],
]:
    """Read party aliases (preserving case and optional ``election_kinds``) and alliances."""
    aliases: dict[str, list[tuple[str, tuple[str, ...] | None, str]]] = {}
    alliances: dict[str, tuple[str, tuple[str, ...]]] = {}
    nat_path = (
        Path(__file__).resolve().parents[2] / "src" / "wahlen" / "data" / "national_parties.toml"
    )
    for p_path in (nat_path, instance / "elections" / "parties.toml"):
        if not p_path.is_file():
            continue
        raw = tomllib.loads(p_path.read_text("utf-8"))
        for entry in (*raw.get("parties", ()), *raw.get("party", ())):
            key = entry["key"]
            ek = tuple(entry["election_kinds"]) if entry.get("election_kinds") else None
            for label in (entry.get("short_name"), entry.get("name"), *entry.get("aliases", ())):
                if label:
                    cl = _clean_label(label)
                    aliases.setdefault(cl.casefold(), []).append((key, ek, cl))
        for al in raw.get("alliances", ()):
            alliances[al["key"]] = (al["printed_short"], tuple(al["members"]))
    return aliases, alliances


def _lookup_alias(
    aliases: Mapping[str, list[tuple[str, tuple[str, ...] | None, str]]],
    label: str,
    election_kind: str,
) -> str | None:
    cl = _clean_label(label)
    candidates = aliases.get(cl.casefold(), [])
    for exact in (True, False):
        for key, kinds, orig in candidates:
            if exact and orig != cl:
                continue
            if kinds is not None and election_kind in kinds:
                return key
        for key, kinds, orig in candidates:
            if exact and orig != cl:
                continue
            if kinds is None:
                return key
    return None


def total_federal_zip(path: Path) -> dict[str, dict[str, src.Figures]]:
    """Sum every district row of a federal ``*_wbz.zip`` by basis (``all``, ``ballot_box``, ``postal``)."""
    turnout_sum: dict[tuple[str, str], dict[str, int]] = {}
    turnout_missing: dict[tuple[str, str], set[str]] = {}
    votes_sum: dict[tuple[str, str], dict[str, int]] = {}
    votes_missing: dict[tuple[str, str], set[str]] = {}
    with zipfile.ZipFile(path) as archive:
        members = [
            name
            for name in archive.namelist()
            if name.lower().endswith(".csv") and "leitband" not in name.lower()
        ]
        for member in members:
            text = src.decode(archive.read(member))
            separator = "\t" if text.count("\t") > text.count(";") else ";"
            reader = csv.reader(io.StringIO(text, newline=""), delimiter=separator)
            header: list[str] | None = None
            for raw_row in reader:
                if "Land" in raw_row and "Gemeinde" in raw_row:
                    header = [src.clean(cell) for cell in raw_row]
                    break
            if header is None:
                continue
            land_idx = header.index("Land")
            bez_idx = header.index("Bezirksart") if "Bezirksart" in header else None
            shared_idx = {
                name: next(i for i, h in enumerate(header) if re.fullmatch(pattern, h))
                for name, pattern in src._FEDERAL.items()
            }
            columns = src._federal_contests(header, member)
            col_idx = [
                (
                    kind,
                    header.index(inv_h),
                    header.index(val_h),
                    [(opt_name, header.index(opt_h)) for opt_name, opt_h in opts.items()],
                )
                for kind, (inv_h, val_h, opts) in columns.items()
            ]
            for cells in reader:
                if land_idx >= len(cells) or not cells[land_idx].strip().isdigit():
                    continue
                postal = (
                    bez_idx is not None and bez_idx < len(cells) and cells[bez_idx].strip() == "5"
                )
                bases = ("all", "postal") if postal else ("all", "ballot_box")
                shared_vals = {
                    name: src.whole(cells[i]) if i < len(cells) else None
                    for name, i in shared_idx.items()
                }
                for kind, inv_i, val_i, opt_indices in col_idx:
                    inv_v = src.whole(cells[inv_i]) if inv_i < len(cells) else None
                    val_v = src.whole(cells[val_i]) if val_i < len(cells) else None
                    parsed_opts = [
                        (name, src.whole(cells[i]) if i < len(cells) else None)
                        for name, i in opt_indices
                    ]
                    present_sum = sum(v for _, v in parsed_opts if v is not None)
                    verified_zero = val_v is not None and present_sum == val_v
                    for basis in bases:
                        key = (basis, kind)
                        ts = turnout_sum.setdefault(key, {})
                        tm = turnout_missing.setdefault(key, set())
                        vs = votes_sum.setdefault(key, {})
                        vm = votes_missing.setdefault(key, set())
                        if not postal:
                            for tname in ("entitled", "with_card"):
                                tv = shared_vals[tname]
                                if tv is None:
                                    tm.add(tname)
                                else:
                                    ts[tname] = ts.get(tname, 0) + tv
                        for tname, tv in (
                            ("voters", shared_vals["voters"]),
                            ("invalid", inv_v),
                            ("valid", val_v),
                        ):
                            if tv is None:
                                tm.add(tname)
                            else:
                                ts[tname] = ts.get(tname, 0) + tv
                        for oname, ov in parsed_opts:
                            if ov is None:
                                if not verified_zero:
                                    vm.add(oname)
                            else:
                                vs[oname] = vs.get(oname, 0) + ov
    out: dict[str, dict[str, src.Figures]] = {"all": {}, "ballot_box": {}, "postal": {}}
    for (basis, kind), ts in turnout_sum.items():
        tm = turnout_missing[(basis, kind)]
        vs = votes_sum[(basis, kind)]
        vm = votes_missing[(basis, kind)]
        out[basis][kind] = src.Figures(
            turnout={k: v for k, v in ts.items() if k not in tm},
            votes={k: v for k, v in vs.items() if k not in vm},
        )
    return out


def compare_references(
    tally: Any,
    answer: dict[str, Any],
    path: Path,
    *,
    aliases: Mapping[str, list[tuple[str, tuple[str, ...] | None, str]]],
    alliances: Mapping[str, tuple[str, tuple[str, ...]]],
) -> None:
    """Independently sum a federal ZIP and recount ``references[]`` and ``against[]``."""
    totals = total_federal_zip(path)
    election_kind = answer["election"]["kind"]
    member_to_alliance = {m: ak for ak, (_, members) in alliances.items() for m in members}
    for ref in answer.get("references", ()):
        area_key = ref["area"]["key"]
        for basis, field_name in (("all", "result"), ("ballot_box", "ballot_box_result")):
            by_kind = totals.get(basis, {})
            for contest in ref.get(field_name, ()):
                kind = contest["kind"]
                if kind not in by_kind:
                    tally.differences.append(f"{tally.slug} ref {area_key} {basis} {kind}: missing")
                    continue
                printed = by_kind[kind]
                t = contest["turnout"]
                for name in src.TURNOUT:
                    said, read = t[name], printed.turnout.get(name)
                    if read is None and said is None:
                        continue
                    tally.same(f"ref {area_key} {basis} {kind} {name}", said, read)
                    tally.municipality += 1
                for pname, part, whole in (
                    ("turnout_percent", t["voters"], t["entitled"]),
                    ("ballot_box_percent", t["voters"], t["entitled"]),
                    ("with_card_percent", t["with_card"], t["entitled"]),
                ):
                    if t[pname] is not None:
                        tally.same(
                            f"ref {area_key} {basis} {kind} {pname}",
                            t[pname],
                            _percent(part, whole),
                        )
                        tally.shares += 1
                raw_by_key: dict[str, int] = {}
                unmapped_votes: dict[str, int] = {}
                for col, votes in printed.votes.items():
                    if votes == 0:
                        continue
                    pkey = _lookup_alias(aliases, col, election_kind)
                    if pkey is not None:
                        raw_by_key[pkey] = raw_by_key.get(pkey, 0) + votes
                    else:
                        unmapped_votes[col] = unmapped_votes.get(col, 0) + votes
                expected_opts: dict[tuple[str | None, str | None, str | None], int] = {}
                used_alliances: set[str] = set()
                for pkey, votes in raw_by_key.items():
                    ak = member_to_alliance.get(pkey)
                    if ak is not None:
                        members = alliances[ak][1]
                        standing = [m for m in members if raw_by_key.get(m, 0) > 0]
                        if len(standing) >= 2:
                            if ak not in used_alliances:
                                used_alliances.add(ak)
                                expected_opts[(None, ak, None)] = sum(
                                    raw_by_key[m] for m in standing
                                )
                            continue
                    expected_opts[(pkey, None, None)] = votes
                for col, votes in unmapped_votes.items():
                    expected_opts[(None, None, col)] = votes
                said_opts: dict[tuple[str | None, str | None, str | None], dict[str, Any]] = {}
                for o in contest["options"]:
                    if o["party_key"] is not None or o["alliance_key"] is not None:
                        said_opts[(o["party_key"], o["alliance_key"], None)] = o
                    else:
                        said_opts[(None, None, o["printed_short"])] = o
                for okey in sorted(
                    said_opts.keys() | expected_opts.keys(),
                    key=lambda x: (x[0] or "", x[1] or "", x[2] or ""),
                ):
                    opt = said_opts.get(okey)
                    said_v = None if opt is None else opt["votes"]
                    tally.same(
                        f"ref {area_key} {basis} {kind} {okey[0] or okey[1] or okey[2]}",
                        said_v,
                        expected_opts.get(okey),
                    )
                    tally.municipality += 1
                    if opt is not None and opt["share_percent"] is not None and t["valid"]:
                        tally.same(
                            f"ref {area_key} {basis} {kind} {opt['printed_short']} share",
                            opt["share_percent"],
                            _percent(opt["votes"], t["valid"]),
                        )
                        tally.shares += 1
    check_against(tally, answer, alliances)


def check_against(
    tally: Any,
    answer: dict[str, Any],
    alliances: Mapping[str, tuple[str, tuple[str, ...]]],
) -> None:
    """Recompute every ``OptionResult.against[]`` percentage-point difference."""
    member_to_alliance = {m: ak for ak, (_, members) in alliances.items() for m in members}
    muni_ars = answer["area"]["ars"]
    ref_lookup: dict[tuple[str, str, str], dict[str, Any]] = {}
    for c in answer["result"]:
        ref_lookup[(muni_ars, c["kind"], c["turnout"]["basis"])] = c
    for c in answer["ballot_box_result"]:
        ref_lookup[(muni_ars, c["kind"], c["turnout"]["basis"])] = c
    for ref in answer.get("references", ()):
        ak = ref["area"]["key"]
        for c in ref["result"]:
            ref_lookup[(ak, c["kind"], c["turnout"]["basis"])] = c
        for c in ref["ballot_box_result"]:
            ref_lookup[(ak, c["kind"], c["turnout"]["basis"])] = c

    def _check_contest_against(where: str, contest: dict[str, Any]) -> None:
        own_valid = contest["turnout"]["valid"]
        basis = contest["turnout"]["basis"]
        kind = contest["kind"]
        for opt in contest["options"]:
            for ag in opt.get("against", ()):
                if ag["points"] is None:
                    continue
                target = ref_lookup.get((ag["area_key"], kind, basis))
                if target is None or not target["turnout"]["valid"] or not own_valid:
                    tally.differences.append(
                        f"{tally.slug} {where} {opt['printed_name']} against {ag['area_key']}: no matching basis"
                    )
                    continue
                pkey = opt["party_key"]
                al_key = None if ag["area_key"] == muni_ars else member_to_alliance.get(pkey or "")
                t_opt = next(
                    (
                        o
                        for o in target["options"]
                        if o.get("party_key") == pkey
                        or (al_key is not None and o.get("alliance_key") == al_key)
                    ),
                    None,
                )
                if t_opt is None or t_opt["votes"] is None or opt["votes"] is None:
                    tally.differences.append(
                        f"{tally.slug} {where} {opt['printed_name']} against {ag['area_key']}: option missing"
                    )
                    continue
                exp_share = _percent(t_opt["votes"], target["turnout"]["valid"])
                exp_pts = _diff_percent(
                    opt["votes"], own_valid, t_opt["votes"], target["turnout"]["valid"]
                )
                label = f"{where} {opt['printed_name']} against {ag['area_key']}"
                tally.same(f"{label} share", ag["share_percent"], exp_share)
                tally.same(f"{label} points", ag["points"], exp_pts)
                tally.shares += 2

    for c in answer["result"]:
        _check_contest_against(f"municipality {c['kind']}", c)
    for c in answer["ballot_box_result"]:
        _check_contest_against(f"ballot boxes {c['kind']}", c)
    for place in answer["places"]:
        for c in place["contests"]:
            _check_contest_against(f"place {place['slug']} {c['kind']}", c)
