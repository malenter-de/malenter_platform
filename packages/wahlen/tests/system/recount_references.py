"""Independent reference-area recounting for ``recount.py``.

Reads federal ZIP archives and statewide workbook/CSV originals with stdlib
modules + ``recount_sources`` and party/alliance tables with ``tomllib`` —
imports nothing from this project.
"""

from __future__ import annotations

import csv
import io
import re
import tomllib
import zipfile
from collections.abc import Mapping
from datetime import date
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
    dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]],
    dict[str, list[tuple[str, date | None, date | None]]],
]:
    """Read party aliases (preserving case and optional ``election_kinds``), alliances, and date-scoped rules."""
    aliases: dict[str, list[tuple[str, tuple[str, ...] | None, str]]] = {}
    alliances: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {}
    alias_rules: dict[str, list[tuple[str, date | None, date | None]]] = {}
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
            levels = tuple(al.get("levels", ("country",)))
            alliances[al["key"]] = (al["printed_short"], tuple(al["members"]), levels)
        for rule in raw.get("alias_rules", ()):
            lbl = _clean_label(rule["label"])
            fd = rule.get("from")
            td = rule.get("to")
            from_d = fd if isinstance(fd, date) else (date.fromisoformat(str(fd)) if fd else None)
            to_d = td if isinstance(td, date) else (date.fromisoformat(str(td)) if td else None)
            alias_rules.setdefault(lbl, []).append((rule["key"], from_d, to_d))
    return aliases, alliances, alias_rules


def _lookup_alias(
    aliases: Mapping[str, list[tuple[str, tuple[str, ...] | None, str]]],
    label: str,
    election_kind: str,
    *,
    election_date: date | None = None,
    alias_rules: Mapping[str, list[tuple[str, date | None, date | None]]] | None = None,
) -> str | None:
    cl = _clean_label(label)
    if election_date is not None and alias_rules:
        for key, from_d, to_d in alias_rules.get(cl, ()):
            if (from_d is None or election_date >= from_d) and (
                to_d is None or election_date <= to_d
            ):
                return key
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
    """Sum every district/municipality row of a federal ``*_wbz.zip`` by basis (``all``, ``ballot_box``, ``postal``)."""
    turnout_sum: dict[tuple[str, str], dict[str, int]] = {}
    turnout_missing: dict[tuple[str, str], set[str]] = {}
    votes_sum: dict[tuple[str, str], dict[str, int]] = {}
    votes_missing: dict[tuple[str, str], set[str]] = {}
    muni_level_kinds: set[str] = set()
    district_level_kinds: set[str] = set()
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
                if "Land" in raw_row and (
                    "Gemeinde" in raw_row or "Verbandsgemeinde und Gemeinde" in raw_row
                ):
                    header = [src.clean(cell) for cell in raw_row]
                    break
            if header is None:
                continue
            land_idx = header.index("Land")
            bez_idx = header.index("Bezirksart") if "Bezirksart" in header else None
            is_muni_member = "gemeinden" in member.lower() or "Wahlbezirk" not in header
            shared_idx = {
                name: next((i for i, h in enumerate(header) if re.fullmatch(pattern, h)), None)
                for name, pattern in src._FEDERAL.items()
            }
            columns = src._federal_contests(header, member)
            for k in columns:
                (muni_level_kinds if is_muni_member else district_level_kinds).add(k)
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
                    name: src.whole(cells[i]) if i is not None and i < len(cells) else None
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
                        if basis == "all" or not postal:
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
    # Drop impure ballot_box/postal buckets on municipality-level files whose postal total
    # disagrees with a paired district-level file in the same archive.
    if muni_level_kinds and district_level_kinds:
        ref_postal_voters = next(
            (
                turnout_sum.get(("postal", k), {}).get("voters")
                for k in sorted(district_level_kinds)
                if turnout_sum.get(("postal", k), {}).get("voters") is not None
            ),
            None,
        )
        if ref_postal_voters is not None:
            for mk in muni_level_kinds:
                m_postal = turnout_sum.get(("postal", mk), {}).get("voters")
                if m_postal != ref_postal_voters:
                    turnout_sum.pop(("ballot_box", mk), None)
                    turnout_sum.pop(("postal", mk), None)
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


def total_state_file(
    path: Path,
    companion: Path | None,
    layout: Mapping[str, Any],
) -> dict[str, dict[str, src.Figures]]:
    """Sum every polling-district row of a statewide ``letters`` or ``coded`` original."""
    reader = layout["reader"]
    if reader == "letters":
        rows = (
            src.xls_rows(path)
            if path.suffix.lower() == ".xls"
            else next(iter(src.xlsx_sheets(path).values()))
        )
        num_idx = src.column_index(layout["number"])
        shared_idx: dict[str, int | None] = {
            k: src.column_index(v) for k, v in layout["turnout"].items()
        }
        contests = [
            (
                c["kind"],
                src.column_index(c["invalid"]),
                src.column_index(c["valid"]),
                [(name, src.column_index(c["first"]) + i) for i, name in enumerate(c["options"])],
            )
            for c in layout["contest"]
        ]
        postal_spec: tuple[int, str] | None = None
        ent_col_l = shared_idx["entitled"]
        assert ent_col_l is not None
        data_rows = [
            r
            for r in rows
            if src._cell(r, num_idx).strip().isdigit()
            and src.whole(src._cell(r, ent_col_l)) is not None
        ]
    elif reader == "coded":
        if path.suffix.lower() == ".csv":
            if companion is None:
                raise ValueError(f"{path.name}: its field description is not declared")
            names: dict[str, str] | None = src.companion_names(companion, layout["companion"])
            rows = src.csv_rows(path)
        elif path.suffix.lower() == ".xls":
            names = None
            rows = src.xls_rows(path)
        else:
            names = None
            rows = next(iter(src.xlsx_sheets(path).values()))
        start = next(i for i, r in enumerate(rows) if layout["turnout"]["entitled"] in r)
        codes = [code.strip() for code in rows[start]]
        title = [src.clean(cell) for cell in rows[layout.get("header_row", start)]]

        def _at(label: str) -> int:
            return codes.index(label) if label in codes else title.index(label)

        shared_idx = {k: codes.index(v) for k, v in layout["turnout"].items()}
        postal_spec = (
            (_at(layout["postal"]["column"]), layout["postal"]["contains"])
            if "postal" in layout
            else None
        )
        contests = []
        for contest in layout["contest"]:
            options: list[tuple[str, int]] = []
            for i, code in enumerate(codes):
                if not re.fullmatch(f"{contest['option_prefix']}\\d+", code):
                    continue
                if names is None:
                    label = src.clean(
                        src._cell(rows[layout["name_row"]], i).split("\nErststimmen")[0]
                    )
                    label = label.removesuffix(" Erststimmen").removesuffix(" Zweitstimmen")
                else:
                    label = names.get(code, code)
                options.append((label, i))
            contests.append(
                (
                    contest["kind"],
                    codes.index(contest["invalid"]),
                    codes.index(contest["valid"]),
                    options,
                )
            )
        ent_col = shared_idx["entitled"]
        assert ent_col is not None
        data_rows = [r for r in rows[start + 1 :] if src.whole(src._cell(r, ent_col)) is not None]
    else:
        raise ValueError(f"unsupported state reference reader {reader!r}")

    turnout_sum: dict[tuple[str, str], dict[str, int]] = {}
    turnout_missing: dict[tuple[str, str], set[str]] = {}
    votes_sum: dict[tuple[str, str], dict[str, int]] = {}
    votes_missing: dict[tuple[str, str], set[str]] = {}
    for cells in data_rows:
        postal = postal_spec is not None and postal_spec[1] in src._cell(cells, postal_spec[0])
        bases = ("all", "postal") if postal else ("all", "ballot_box")
        shared_vals = {
            name: src.whole(src._cell(cells, i)) if i is not None else None
            for name, i in shared_idx.items()
        }
        for kind, inv_i, val_i, opt_indices in contests:
            inv_v = src.whole(src._cell(cells, inv_i))
            val_v = src.whole(src._cell(cells, val_i))
            parsed_opts = [(name, src.whole(src._cell(cells, i))) for name, i in opt_indices]
            present_sum = sum(v for _, v in parsed_opts if v is not None)
            verified_zero = val_v is not None and present_sum == val_v
            for basis in bases:
                key = (basis, kind)
                ts = turnout_sum.setdefault(key, {})
                tm = turnout_missing.setdefault(key, set())
                vs = votes_sum.setdefault(key, {})
                vm = votes_missing.setdefault(key, set())
                if basis == "all" or not postal:
                    for tname in ("entitled", "with_card"):
                        tv = shared_vals.get(tname)
                        if tv is None:
                            tm.add(tname)
                        else:
                            ts[tname] = ts.get(tname, 0) + tv
                for tname, tv in (
                    ("voters", shared_vals.get("voters")),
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


def _compare_reference_totals(
    tally: Any,
    answer: dict[str, Any],
    totals: Mapping[str, Mapping[str, src.Figures]],
    *,
    aliases: Mapping[str, list[tuple[str, tuple[str, ...] | None, str]]],
    alliances: Mapping[str, tuple[str, tuple[str, ...], tuple[str, ...]]],
    alias_rules: Mapping[str, list[tuple[str, date | None, date | None]]] | None = None,
) -> None:
    """Compare independently summed ``totals`` against ``answer['references']`` and ``against[]``."""
    election_kind = answer["election"]["kind"]
    election_date = date.fromisoformat(answer["election"]["date"])
    member_to_alliance = {m: ak for ak, (_, members, _) in alliances.items() for m in members}
    for ref in answer.get("references", ()):
        area_key = ref["area"]["key"]
        area_level = ref["area"]["level"]
        for field_name in ("result", "ballot_box_result"):
            for contest in ref.get(field_name, ()):
                basis = contest["turnout"]["basis"]
                by_kind = totals.get(basis, {})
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
                    pkey = _lookup_alias(
                        aliases,
                        col,
                        election_kind,
                        election_date=election_date,
                        alias_rules=alias_rules,
                    )
                    if pkey is not None:
                        raw_by_key[pkey] = raw_by_key.get(pkey, 0) + votes
                    else:
                        unmapped_votes[col] = unmapped_votes.get(col, 0) + votes
                expected_opts: dict[tuple[str | None, str | None, str | None], int] = {}
                used_alliances: set[str] = set()
                for pkey, votes in raw_by_key.items():
                    if pkey in alliances and area_level in alliances[pkey][2]:
                        used_alliances.add(pkey)
                        expected_opts[(None, pkey, None)] = votes
                        continue
                    ak = member_to_alliance.get(pkey)
                    if ak is not None and area_level in alliances[ak][2]:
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


def compare_references(
    tally: Any,
    answer: dict[str, Any],
    path: Path,
    *,
    aliases: Mapping[str, list[tuple[str, tuple[str, ...] | None, str]]],
    alliances: Mapping[str, tuple[str, tuple[str, ...], tuple[str, ...]]],
    alias_rules: Mapping[str, list[tuple[str, date | None, date | None]]] | None = None,
) -> None:
    """Independently sum a federal ZIP and recount ``references[]`` and ``against[]``."""
    totals = total_federal_zip(path)
    _compare_reference_totals(
        tally, answer, totals, aliases=aliases, alliances=alliances, alias_rules=alias_rules
    )


def compare_state_references(
    tally: Any,
    answer: dict[str, Any],
    path: Path,
    companion: Path | None,
    layout: Mapping[str, Any],
    *,
    aliases: Mapping[str, list[tuple[str, tuple[str, ...] | None, str]]],
    alliances: Mapping[str, tuple[str, tuple[str, ...], tuple[str, ...]]],
    alias_rules: Mapping[str, list[tuple[str, date | None, date | None]]] | None = None,
) -> None:
    """Independently sum a statewide workbook/CSV and recount ``references[]`` and ``against[]``."""
    totals = total_state_file(path, companion, layout)
    _compare_reference_totals(
        tally, answer, totals, aliases=aliases, alliances=alliances, alias_rules=alias_rules
    )


def check_against(
    tally: Any,
    answer: dict[str, Any],
    alliances: Mapping[str, tuple[str, tuple[str, ...], tuple[str, ...]]],
) -> None:
    """Recompute every ``OptionResult.against[]`` percentage-point difference."""
    member_to_alliance = {m: ak for ak, (_, members, _) in alliances.items() for m in members}
    muni_ars = answer["area"]["ars"]
    ref_level_by_key = {
        ref["area"]["key"]: ref["area"]["level"] for ref in answer.get("references", ())
    }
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
                cand_al = None if ag["area_key"] == muni_ars else member_to_alliance.get(pkey or "")
                ref_level = ref_level_by_key.get(ag["area_key"])
                al_key = (
                    cand_al if cand_al is not None and ref_level in alliances[cand_al][2] else None
                )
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
