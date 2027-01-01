"""Recount frozen election answers against the originals without the project's readers.

For every election of the instance: the municipality's figures (the file's
printed total where it has one, else the district rows added up here) and five
random polling districts, compared with ``votes``, ``valid``, ``invalid``,
``voters``, ``entitled`` and ``with_card`` of the frozen answers; the shares
and percentages of those answers recomputed; the places plus the shared postal
districts added up to the municipality, and the figures the history, turnout and
place answers repeat held against the election answers (``recount_sums``).

    python packages/wahlen/tests/system/recount.py --answers <frozen folder> \
        --instance instances/malente --archive <name>=<folder> ...

``--seed`` fixes the drawn districts, ``--districts 0`` takes all of them.
Exit code 1 when a figure differs. Imports nothing of this project.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import recount_catalogue as cat_recount
import recount_kerg as kerg_recount
import recount_references as ref_recount
import recount_sources as src
import recount_sums
import recount_transcriptions as tx_recount

DEFAULT_SEED = 20261227


@dataclass
class Tally:
    """What was compared for one election, and what could not be."""

    slug: str
    basis_of_total: str = ""
    municipality: int = 0
    districts: int = 0
    drawn: list[str] = field(default_factory=list)
    of_districts: int = 0
    added_valid: int = 0
    shares: int = 0
    seats: int = 0
    not_compared: list[str] = field(default_factory=list)
    differences: list[str] = field(default_factory=list)

    @property
    def figures(self) -> int:
        return self.municipality + self.districts + self.seats

    def missing(self, what: str) -> None:
        if what not in self.not_compared:
            self.not_compared.append(what)

    def same(self, where: str, answered: object, printed: object) -> None:
        if answered != printed:
            self.differences.append(f"{self.slug} {where}: answer {answered}, original {printed}")


def compare_contest(
    tally: Tally,
    where: str,
    answer: dict,
    printed: src.Figures,
    *,
    postal: bool,
    partial: bool = False,
) -> int:
    """Compare one contest of one area; returns the number of figures compared.

    ``partial`` marks a further original that need not print every published
    figure; the primary original must print each one.
    """
    compared = 0
    turnout = answer["turnout"]
    for name in src.TURNOUT:
        said, read = turnout[name], printed.turnout.get(name)
        if read is None and name == "valid" and said is not None and printed.votes:
            read = sum(printed.votes.values())
            tally.added_valid += 1
        if read is None:
            if partial:
                continue
            if said is None:
                tally.missing(f"{name}: not printed, not published")
            else:
                tally.same(f"{where} {name}", said, "not printed")
            continue
        if said is None and postal and name in ("entitled", "with_card") and read == 0:
            continue
        tally.same(f"{where} {name}", said, read)
        compared += 1
    said_votes = {o["printed_name"]: o["votes"] for o in answer["options"]}
    for name in sorted(said_votes.keys() | {n for n, v in printed.votes.items() if v}):
        tally.same(f"{where} {name}", said_votes.get(name), printed.votes.get(name))
        compared += 1
    return compared


def _percent(part: int, whole: int) -> float:
    exact = Decimal(part) * 100 / Decimal(whole)
    return float(exact.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def check_shares(tally: Tally, where: str, contest: dict) -> None:
    """Recompute every published percentage from the published counts."""
    t = contest["turnout"]
    pairs = [
        ("turnout_percent", t["voters"], t["entitled"]),
        ("ballot_box_percent", t["voters"], t["entitled"]),
        ("with_card_percent", t["with_card"], t["entitled"]),
    ]
    for name, part, whole in pairs:
        if t[name] is not None:
            tally.same(f"{where} {name}", t[name], _percent(part, whole))
            tally.shares += 1
    for option in contest["options"]:
        if option["share_percent"] is None:
            continue
        if option["votes"] is None or not t["valid"]:
            tally.missing("a share printed without votes behind it")
            continue
        label = f"{where} {option['printed_name']} share"
        tally.same(label, option["share_percent"], _percent(option["votes"], t["valid"]))
        tally.shares += 1


def added(rows: list[src.Row], kind: str) -> src.Figures:
    """Add up district rows here; a figure one row lacks has no sum."""
    parts = [row.contests[kind] for row in rows]
    out = src.Figures()
    for name in src.TURNOUT:
        if all(name in p.turnout for p in parts):
            out.turnout[name] = sum(p.turnout[name] for p in parts)
    for name in dict.fromkeys(n for p in parts for n in p.votes):
        if all(name in p.votes for p in parts):
            out.votes[name] = sum(p.votes[name] for p in parts)
    return out


def _row_entitled(row: src.Row) -> int | None:
    vals = {fig.turnout["entitled"] for fig in row.contests.values() if "entitled" in fig.turnout}
    return next(iter(vals)) if len(vals) == 1 else None


def _unit_entitled(unit: dict) -> int | None:
    vals = {
        c["turnout"]["entitled"]
        for c in unit["contests"]
        if c["turnout"].get("entitled") is not None
    }
    return next(iter(vals)) if len(vals) == 1 else None


def _unit_of(answer: dict, row: src.Row) -> dict | None:
    candidates: list[dict] = []
    for unit in answer["units"]:
        if row.number:
            if unit["number"] == row.number and (unit["basis"] == "postal") == row.postal:
                candidates.append(unit)
        elif unit["printed_name"] == row.name:
            candidates.append(unit)
    if len(candidates) <= 1:
        return candidates[0] if candidates else None
    ent = _row_entitled(row)
    if ent is not None:
        matched = [u for u in candidates if _unit_entitled(u) == ent]
        if len(matched) == 1:
            return matched[0]
    return None


def _added_muni(rows: list[src.Row], kind: str) -> src.Figures:
    """Add up municipality rows for ``kind`` (excluding postal from entitled/with_card)."""
    non_postal = [r.contests[kind] for r in rows if not r.postal]
    all_parts = [r.contests[kind] for r in rows]
    out = src.Figures()
    for name in src.TURNOUT:
        src_parts = non_postal if name in ("entitled", "with_card") and non_postal else all_parts
        if src_parts and all(name in p.turnout for p in src_parts):
            out.turnout[name] = sum(p.turnout[name] for p in src_parts)
    for name in dict.fromkeys(n for p in all_parts for n in p.votes):
        if all(name in p.votes for p in all_parts):
            out.votes[name] = sum(p.votes[name] for p in all_parts)
    return out


def compare_election(answer: dict, source: src.Source, *, seed: int, districts: int = 5) -> Tally:
    """Compare one election's answer with what one original prints."""
    tally = Tally(answer["election"]["slug"])
    contests = {c["kind"]: c for c in answer["result"]}
    read = {k for row in (*source.districts, *source.totals) for k in row.contests}
    tally.same("contests", sorted(contests), sorted(read))
    for kind, contest in contests.items():
        if kind not in read:
            continue
        check_shares(tally, f"municipality {kind}", contest)
        total_rows = [r for r in source.totals if kind in r.contests]
        district_rows = [r for r in source.districts if kind in r.contests]
        if total_rows:
            tally.basis_of_total = "printed total"
            printed_total = (
                total_rows[0].contests[kind]
                if len(total_rows) == 1
                else _added_muni(total_rows, kind)
            )
            tally.municipality += compare_contest(
                tally, f"printed total {kind}", contest, printed_total, postal=False
            )
        if district_rows:
            tally.basis_of_total = (
                "printed total and districts added here" if total_rows else "districts added here"
            )
            tally.municipality += compare_contest(
                tally,
                f"municipality {kind}",
                contest,
                added(district_rows, kind),
                postal=False,
            )
    for contest in answer["ballot_box_result"]:
        kind = contest["kind"]
        check_shares(tally, f"ballot boxes {kind}", contest)
        bb_districts = [r for r in source.districts if not r.postal and kind in r.contests]
        bb_totals = [r for r in source.totals if not r.postal and kind in r.contests]
        if bb_districts:
            tally.municipality += compare_contest(
                tally, f"ballot boxes {kind}", contest, added(bb_districts, kind), postal=False
            )
        elif bb_totals:
            tally.municipality += compare_contest(
                tally, f"ballot boxes {kind}", contest, bb_totals[0].contests[kind], postal=False
            )
    for place in answer["places"]:
        for contest in place["contests"]:
            check_shares(tally, f"place {place['slug']} {contest['kind']}", contest)
    _compare_districts(tally, answer, source, seed=seed, districts=districts)
    return tally


def _compare_districts(
    tally: Tally, answer: dict, source: src.Source, *, seed: int, districts: int
) -> None:
    if not source.districts:
        tally.same("number of districts", len(answer["units"]), 0)
        tally.missing("districts: the original prints the municipality only")
        return
    tally.same("number of districts", len(answer["units"]), len(source.districts))
    keys = {(r.number, r.name, r.postal, _row_entitled(r) or 0): r for r in source.districts}
    if len(keys) != len(source.districts):
        tally.differences.append(f"{tally.slug}: two district rows with one key")
    tally.of_districts = len(keys)
    order = sorted(keys)
    count = len(order) if districts == 0 else min(districts, len(order))
    for key in sorted(random.Random(f"{seed}:{tally.slug}").sample(order, count)):
        row = keys[key]
        label = f"{row.number or row.name}{' (postal)' if row.postal else ''}"
        tally.drawn.append(label)
        unit = _unit_of(answer, row)
        if unit is None:
            tally.differences.append(f"{tally.slug} district {label}: not in the answer")
            continue
        said = {c["kind"]: c for c in unit["contests"]}
        tally.same(f"district {label} contests", sorted(said), sorted(row.contests))
        for kind in said.keys() & row.contests.keys():
            check_shares(tally, f"district {label} {kind}", said[kind])
            tally.districts += compare_contest(
                tally, f"district {label} {kind}", said[kind], row.contests[kind], postal=row.postal
            )


# Old reports cut their column headings; the answers write the group out.
_READABLE = {
    "GRUENE": "GRÜNE",
    "F.D.P.": "FDP",
    "WAEHLERGRUPP.": "Wählergruppen",
    "WAEHLERGRUPPEN": "Wählergruppen",
}


def compare_seats(tally: Tally, answer: dict, seats: Mapping) -> None:
    """Compare the council's seats where the original prints them."""
    published = answer["seats"]
    if published is None:
        tally.missing("seats: printed by the original, not published")
        return
    keys = {o["printed_name"]: o["party_key"] for c in answer["result"] for o in c["options"]}
    groups_by_key = {
        g["party_key"]: g for g in published["groups"] if g.get("party_key") is not None
    }
    groups_by_name = {g["name"]: g for g in published["groups"]}

    def _find_group(name: str) -> dict:
        pkey = keys.get(name)
        if pkey is not None and pkey in groups_by_key:
            return groups_by_key[pkey]
        return groups_by_name.get(_READABLE.get(name, name), {})

    for name in ("regular", "total"):
        if name in seats:
            tally.same(f"seats {name}", published[name], seats[name])
            tally.seats += 1
    by_name = seats.get("by_name", {})
    if by_name:
        nonzero = {n: c for n, c in by_name.items() if c}
        tally.same("seats group count", len(published["groups"]), len(nonzero))
        tally.seats += 1
        for name, count in nonzero.items():
            tally.same(f"seats {name}", _find_group(name).get("seats"), count)
            tally.seats += 1
    for name, direct in seats.get("direct_by_name", {}).items():
        grp = _find_group(name)
        if grp:
            tally.same(f"seats {name} direct", grp.get("direct_seats"), direct)
            tally.seats += 1
    for name, (women, men) in seats.get("women_men", {}).items():
        group = _find_group(name)
        got = (group.get("women") or 0, group.get("men") or 0)
        tally.same(f"seats {name} women/men", got, (women, men))
        tally.seats += 2


def read_original(
    path: Path,
    companion: Path | None,
    layout: dict,
    *,
    ars: str,
    transcription: Path | None = None,
) -> src.Source:
    """Read one original as the instance's layout says."""
    reader = layout["reader"]
    if reader == "report_transcription":
        if transcription is None:
            raise ValueError(f"{path.name}: transcription JSON path is not declared")
        return tx_recount.read_report_transcription(path, transcription, ars=ars)
    if reader == "federal_zip":
        return src.read_federal_zip(path, ars=ars)
    if reader == "letters":
        if path.suffix.lower() == ".xls":
            return src.read_letters(src.xls_rows(path), layout)
        return src.read_letters(next(iter(src.xlsx_sheets(path).values())), layout)
    if reader == "coded":
        if path.suffix.lower() == ".csv":
            if companion is None:
                raise ValueError(f"{path.name}: its field description is not declared")
            names = src.companion_names(companion, layout["companion"])
            return src.read_coded(src.csv_rows(path), layout, names)
        if path.suffix.lower() == ".xls":
            return src.read_coded(src.xls_rows(path), layout)
        return src.read_coded(next(iter(src.xlsx_sheets(path).values())), layout)
    if reader == "group_total":
        return src.read_group_total(next(iter(src.xlsx_sheets(path).values())), layout)
    if reader == "summary_total":
        return src.read_summary_total(next(iter(src.xlsx_sheets(path).values())), layout)
    if reader == "pcwahl":
        return src.read_pcwahl(path, layout)
    if reader == "html_total":
        return src.read_html_total(path, layout)
    if reader == "pdf_table":
        return src.parse_pdf_table(src.pdf_text(path), layout)
    raise ValueError(f"unknown reader {reader!r}")


def _verified(root: Path, name: str, sha256: str | None) -> Path:
    path = root / name
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if sha256 is not None and digest != sha256:
        raise ValueError(f"{path}: SHA-256 {digest} is not the declared {sha256}")
    return path


def recount(
    answers: Path,
    instance: Path,
    archives: Mapping[str, Path],
    *,
    seed: int = DEFAULT_SEED,
    districts: int = 5,
    catalogue_dir: Path | None = None,
) -> list[Tally]:
    """Recount every election the instance declares; one ``Tally`` each."""
    area = tomllib.loads((instance / "instance.toml").read_text("utf-8"))["area"]
    declared_elections = cat_recount.load_declared_elections(
        instance, area, catalogue_dir=catalogue_dir
    )
    layouts = tomllib.loads((instance / "elections" / "recount.toml").read_text("utf-8"))
    by_slug = {entry["slug"]: entry for entry in layouts["election"]}
    aliases, alliances, alias_rules = ref_recount.load_party_tables(instance)
    base = answers / "v1" / "elections" / area["ars"] / "elections"
    tallies: list[Tally] = []
    for election in declared_elections:
        slug = election["slug"]
        answer = json.loads((base / f"{slug}.json").read_text("utf-8"))
        layout = by_slug.get(slug)
        if layout is None:
            tally = Tally(slug)
            tally.differences.append(f"{slug}: no layout in recount.toml, nothing recounted")
            tallies.append(tally)
            continue

        def original(spec: dict, source_id: str | None, election: dict) -> src.Source:
            entry = next(
                s
                for s in election["source"]
                if (s["id"] == source_id if source_id else s["role"] == "primary")
            )
            root = archives[entry.get("archive", "default")]
            companion = None
            if "companion" in entry:
                companion = _verified(root, entry["companion"], entry.get("companion_sha256"))
            path = _verified(root, entry["file"], entry["sha256"])
            transcription = (
                instance / "elections" / entry["transcription"]
                if "transcription" in entry
                else None
            )
            return read_original(
                path, companion, spec, ars=area["ars"], transcription=transcription
            )

        primary = original(layout, None, election)
        tally = compare_election(answer, primary, seed=seed, districts=districts)
        prim_entry = next(s for s in election["source"] if s["role"] == "primary")
        prim_supplied_ref = any(
            r["source_id"] == prim_entry["id"] for r in answer.get("references", ())
        )
        if layout["reader"] == "report_transcription" and prim_supplied_ref:
            prim_path = _verified(
                archives[prim_entry.get("archive", "default")],
                prim_entry["file"],
                prim_entry["sha256"],
            )
            tx_path = instance / "elections" / prim_entry["transcription"]
            totals = tx_recount.total_report_transcription(prim_path, tx_path)
            ref_recount._compare_reference_totals(
                tally,
                answer,
                totals,
                aliases=aliases,
                alliances=alliances,
                alias_rules=alias_rules,
            )
        elif layout["reader"] == "federal_zip" and prim_supplied_ref:
            prim_path = _verified(
                archives[prim_entry.get("archive", "default")],
                prim_entry["file"],
                prim_entry["sha256"],
            )
            ref_recount.compare_references(
                tally,
                answer,
                prim_path,
                aliases=aliases,
                alliances=alliances,
                alias_rules=alias_rules,
            )
        elif layout["reader"] in ("letters", "coded") and prim_supplied_ref:
            prim_root = archives[prim_entry.get("archive", "default")]
            prim_path = _verified(prim_root, prim_entry["file"], prim_entry["sha256"])
            prim_comp = (
                _verified(prim_root, prim_entry["companion"], prim_entry.get("companion_sha256"))
                if "companion" in prim_entry
                else None
            )
            ref_recount.compare_state_references(
                tally,
                answer,
                prim_path,
                prim_comp,
                layout,
                aliases=aliases,
                alliances=alliances,
                alias_rules=alias_rules,
            )
        elif answer.get("places"):
            ref_recount.check_against(tally, answer, alliances)
        kerg_recount.recount_kerg_sources(
            tally,
            answer,
            election,
            archives,
            aliases=aliases,
            alliances=alliances,
            alias_rules=alias_rules,
        )
        if primary.seats:
            compare_seats(tally, answer, primary.seats)
        for extra in layout.get("extra", []):
            more = original(extra, extra["source"], election)
            for total in more.totals:
                for kind, printed in total.contests.items():
                    contest = next(c for c in answer["result"] if c["kind"] == kind)
                    tally.municipality += compare_contest(
                        tally,
                        f"{extra['source']} total {kind}",
                        contest,
                        printed,
                        postal=False,
                        partial=True,
                    )
            compare_seats(tally, answer, more.seats)
        tallies.append(tally)
    return tallies


def report(
    tallies: list[Tally],
    sums: list[recount_sums.Sum],
    repeats: list[recount_sums.Sum],
    *,
    seed: int,
) -> str:
    """The list of what was compared with what, and what could not be."""
    lines = [f"recount seed {seed}", ""]
    lines.append(
        "| election | municipality from | figures | districts drawn (of) | figures there | "
        "seats | shares | places: figures | not compared | differences |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    by_slug = {s.slug: s for s in sums}
    for t in tallies:
        s = by_slug.get(t.slug)
        notes = list(t.not_compared)
        if t.added_valid:
            notes.append(f"valid added up from the votes {t.added_valid}x (no column)")
        places = "" if s is None else str(s.figures)
        if s is not None:
            notes.extend(f"places: {why}" for why in s.not_compared)
        drawn = f"{', '.join(t.drawn)} ({t.of_districts})" if t.drawn else "-"
        lines.append(
            f"| {t.slug} | {t.basis_of_total} | {t.municipality} | {drawn} | {t.districts} | "
            f"{t.seats} | {t.shares} | {places} | {'; '.join(notes) or '-'} | {len(t.differences)} |"
        )
    total = sum(t.figures for t in tallies)
    lines.append("")
    lines.append(
        f"{len(tallies)} elections: {total} figures compared with the originals, "
        f"{sum(t.shares for t in tallies)} percentages recomputed, "
        f"{sum(s.figures for s in sums)} place sums checked."
    )
    lines.append(
        f"{sum(s.figures for s in repeats)} figures repeated in {len(repeats)} history, "
        "turnout and place answers held against the election answers."
    )
    differences = [d for t in tallies for d in t.differences]
    differences += [d for s in (*sums, *repeats) for d in s.differences]
    lines.append(f"{len(differences)} differences.")
    lines.extend(f"- {d}" for d in differences)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--answers", type=Path, required=True, help="frozen answers folder")
    parser.add_argument("--instance", type=Path, required=True)
    parser.add_argument(
        "--archive",
        action="append",
        required=True,
        metavar="NAME=FOLDER",
        help="folder of the originals (a bare folder for sources without an archive name)",
    )
    parser.add_argument("--catalogue", type=Path, default=None)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--districts", type=int, default=5, help="0 takes every district")
    args = parser.parse_args(argv)
    archives: dict[str, Path] = {}
    for item in args.archive:
        name, sep, folder = item.partition("=")
        archives[name if sep else "default"] = Path(folder if sep else name).expanduser()
    tallies = recount(
        args.answers,
        args.instance,
        archives,
        seed=args.seed,
        districts=args.districts,
        catalogue_dir=args.catalogue,
    )
    sums = recount_sums.check_answers(args.answers)
    repeats = recount_sums.check_repeats(args.answers, instance=args.instance)
    print(report(tallies, sums, repeats, seed=args.seed))
    failed = any(t.differences for t in tallies) or any(s.differences for s in (*sums, *repeats))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
