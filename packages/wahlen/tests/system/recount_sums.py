"""Checks within the frozen answers: sums of places, and figures said twice.

Places plus the shared postal districts against the municipality.

A sum is only a statement where both sides count the same ballots: against the
municipality's result, the places and every postal district; against its
ballot-box result, the places alone. Where that does not hold, the election and
the reason are listed.

The history, turnout and place answers repeat figures of the election answers,
which the recount holds against the originals; each repeated figure must be that
figure. Imports nothing of this project.
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

_FIGURES = ("entitled", "with_card", "voters", "invalid", "valid")
# A postal district has no register of its own: these are null there, not missing.
_NOT_POSTAL = ("entitled", "with_card")
_ELECTION_KINDS_TOML = (
    Path(__file__).resolve().parents[2] / "src" / "wahlen" / "data" / "election_kinds.toml"
)


def _load_contest_continuations(
    instance: Path | None = None,
) -> list[tuple[str, str, str, tuple[str, ...] | None]]:
    """Return ``(election_kind, to_contest, from_contest, states)`` rules from data and instance."""
    paths = [_ELECTION_KINDS_TOML]
    if instance is not None:
        paths.append(instance / "elections" / "election_kinds.toml")
    rules: list[tuple[str, str, str, tuple[str, ...] | None]] = []
    for path in paths:
        if not path.is_file():
            continue
        raw = tomllib.loads(path.read_text("utf-8"))
        for entry in raw.get("contest_continuation", ()):
            st = tuple(entry["states"]) if entry.get("states") is not None else None
            rules.append((entry["election_kind"], entry["to_contest"], entry["from_contest"], st))
    return rules


def _load_former_keys(instance: Path | None) -> list[tuple[date | None, date, str]]:
    if instance is None or not (instance / "instance.toml").is_file():
        return []
    area = tomllib.loads((instance / "instance.toml").read_text("utf-8")).get("area", {})
    out: list[tuple[date | None, date, str]] = []
    for fk in area.get("former_keys", ()):
        vf = fk.get("valid_from")
        vt = fk["valid_to"]
        d_from = vf if isinstance(vf, date) else (date.fromisoformat(str(vf)) if vf else None)
        d_to = vt if isinstance(vt, date) else date.fromisoformat(str(vt))
        out.append((d_from, d_to, str(fk["ars"]).strip()))
    return out


def _state_on_date(
    current_ars: str,
    election_date: str | None,
    former_keys: list[tuple[date | None, date, str]],
) -> str | None:
    if election_date and former_keys:
        ed = date.fromisoformat(election_date)
        for d_from, d_to, ars in former_keys:
            if (d_from is None or ed >= d_from) and ed <= d_to:
                return ars[:2] or None
    return current_ars[:2] or None


def _has_continuation_rule(
    election_kind: str | None,
    to_contest: str,
    from_contest: str,
    continuations: list[tuple[str, str, str, tuple[str, ...] | None]],
    *,
    state_prefix: str | None = None,
) -> bool:
    """Return True when ``continuations`` authorizes ``from_contest -> to_contest`` for ``state_prefix``."""
    if election_kind is None:
        return False
    for require_states in (True, False):
        matched_targets: list[str] = []
        for ek, to_c, from_c, states in continuations:
            if ek != election_kind or from_c != from_contest:
                continue
            if (states is not None) != require_states:
                continue
            if states is not None and (state_prefix is None or state_prefix not in states):
                continue
            matched_targets.append(to_c)
        if matched_targets:
            return to_contest in matched_targets
    return False


def _match_contest(
    contests: list[dict],
    contest_kind: str,
    election_kind: str | None,
    continuations: list[tuple[str, str, str, tuple[str, ...] | None]],
    *,
    state_prefix: str | None = None,
) -> dict | None:
    direct = next((c for c in contests if c["kind"] == contest_kind), None)
    if direct is not None:
        return direct
    if election_kind is not None:
        for require_states in (True, False):
            for ek, to_c, from_c, states in continuations:
                if ek != election_kind or to_c != contest_kind:
                    continue
                if (states is not None) != require_states:
                    continue
                if states is not None and (state_prefix is None or state_prefix not in states):
                    continue
                found = next((c for c in contests if c["kind"] == from_c), None)
                if found is not None:
                    return found
    return None


@dataclass
class Sum:
    """The outcome for one election."""

    slug: str
    figures: int = 0
    not_compared: list[str] = field(default_factory=list)
    differences: list[str] = field(default_factory=list)

    def missing(self, why: str) -> None:
        if why not in self.not_compared:
            self.not_compared.append(why)


def _values(contest: dict) -> dict[str, int | None]:
    out = {name: contest["turnout"][name] for name in _FIGURES}
    out.update({f"option {o['printed_name']}": o["votes"] for o in contest["options"]})
    return out


def _compare(outcome: Sum, label: str, whole: dict, parts: list[tuple[dict, bool]]) -> None:
    wanted = _values(whole)
    read = [(_values(contest), postal) for contest, postal in parts]
    for name, said in wanted.items():
        summands = [v.get(name) for v, postal in read if not (postal and name in _NOT_POSTAL)]
        if said is None and all(v is None for v in summands):
            continue
        if said is None or any(v is None for v in summands):
            outcome.missing(f"{label} {name}: a part or the whole is not published")
            continue
        outcome.figures += 1
        if sum(summands) != said:
            outcome.differences.append(
                f"{outcome.slug} {label} {name}: places add up to {sum(summands)}, "
                f"the municipality has {said}"
            )


def check_election(answer: dict) -> Sum:
    """Add up the places of one ``getElection`` answer."""
    outcome = Sum(answer["election"]["slug"])
    if not answer["places"]:
        outcome.missing("no places (the source prints no district, or none is assigned)")
        return outcome
    boxes = [u["number"] for u in answer["units"] if u["basis"] != "postal"]
    assigned = [n for place in answer["places"] for n in place["unit_numbers"]]
    if sorted(boxes) != sorted(assigned):
        outcome.differences.append(
            f"{outcome.slug}: places hold districts {sorted(assigned)}, the answer {sorted(boxes)}"
        )
    postal = [u for u in answer["units"] if u["basis"] == "postal"]
    bases = {place["basis"] for place in answer["places"]}

    def parts(kind: str, *, with_postal: bool) -> list[tuple[dict, bool]]:
        found = [(c, False) for p in answer["places"] for c in p["contests"] if c["kind"] == kind]
        if with_postal:
            found += [(c, True) for u in postal for c in u["contests"] if c["kind"] == kind]
        return found

    for whole in answer["result"]:
        kind, basis = whole["kind"], whole["turnout"]["basis"]
        place_parts = parts(kind, with_postal=True)
        if not any(not is_postal for _, is_postal in place_parts):
            outcome.missing(f"{kind}: places do not carry this contest")
            continue
        fits = (basis == "all" and (bases == {"all"} or (bases == {"ballot_box"} and postal))) or (
            basis == "unknown" and bases == {"unknown"}
        )
        if fits:
            _compare(outcome, kind, whole, place_parts)
        elif basis == "without_postal" and bases <= {"ballot_box", "without_postal"}:
            _compare(outcome, kind, whole, parts(kind, with_postal=False))
        else:
            outcome.missing(f"{kind}: municipality basis {basis}, places {sorted(bases)}")
    for whole in answer["ballot_box_result"]:
        kind = whole["kind"]
        bb_parts = parts(kind, with_postal=False)
        if not bb_parts:
            outcome.missing(f"{kind} ballot boxes: places do not carry this contest")
            continue
        if bases == {"ballot_box"}:
            _compare(outcome, f"{kind} ballot boxes", whole, bb_parts)
        else:
            outcome.missing(f"ballot boxes: places are {sorted(bases)}")
    return outcome


def check_answers(answers: Path) -> list[Sum]:
    """Add up the places of every frozen election below ``answers``."""
    files = sorted((answers / "v1" / "elections").glob("*/elections/*.json"))
    return [check_election(json.loads(path.read_text("utf-8"))) for path in files]


# --- Figures the other answers repeat -----------------------------------------


def _same(outcome: Sum, label: str, said: object, source: object) -> None:
    if said is None and source is None:
        return
    outcome.figures += 1
    if said != source:
        outcome.differences.append(f"{label}: says {said}, the election answer {source}")


def _check_ballot_join(
    outcome: Sum,
    where: str,
    *,
    line_contest: str,
    point: dict,
    src_by_slug: dict[str, str],
    election_kind: str | None,
    continuations: list[tuple[str, str, str, tuple[str, ...] | None]],
    state_of,
) -> None:
    """Flag any moved ``source_contest`` or cross-ballot comparison lacking state rules."""
    st = None if state_of is None else state_of(point["election"])
    src_contest = point.get("source_contest") or line_contest
    if src_contest != line_contest and not _has_continuation_rule(
        election_kind, line_contest, src_contest, continuations, state_prefix=st
    ):
        outcome.differences.append(
            f"{where}: source_contest {src_contest!r} moved onto {line_contest!r} "
            f"without continuation rule for state {st!r}"
        )
    cmp_with = (point.get("comparison") or {}).get("with")
    if cmp_with is not None and cmp_with in src_by_slug:
        prev_src = src_by_slug[cmp_with]
        if prev_src != src_contest:
            prev_st = None if state_of is None else state_of(cmp_with)
            ok_prev = _has_continuation_rule(
                election_kind, src_contest, prev_src, continuations, state_prefix=prev_st
            )
            ok_curr = _has_continuation_rule(
                election_kind, src_contest, prev_src, continuations, state_prefix=st
            )
            if not (ok_prev and ok_curr):
                outcome.differences.append(
                    f"{where}: cross-ballot comparison {cmp_with} ({prev_src!r}) -> "
                    f"{point['election']} ({src_contest!r}) without agreeing rules "
                    f"for states ({prev_st!r}, {st!r})"
                )


def _series(
    outcome: Sum,
    label: str,
    series: list[dict],
    contests_of,
    *,
    election_kind: str | None = None,
    continuations: list[tuple[str, str, str, tuple[str, ...] | None]] | None = None,
    state_of=None,
) -> None:
    """Party series against the options of the contests ``contests_of(election)`` returns."""
    cont = [] if continuations is None else continuations
    for line in series:
        key = line["party"]["key"]
        src_by_slug = {
            pt["election"]: pt.get("source_contest") or line["contest"] for pt in line["points"]
        }
        for point in line["points"]:
            st = None if state_of is None else state_of(point["election"])
            where = f"{label} {point['election']} {line['contest']} {key}"
            _check_ballot_join(
                outcome,
                where,
                line_contest=line["contest"],
                point=point,
                src_by_slug=src_by_slug,
                election_kind=election_kind,
                continuations=cont,
                state_of=state_of,
            )
            matched = _match_contest(
                contests_of(point["election"]),
                line["contest"],
                election_kind,
                cont,
                state_prefix=st,
            )
            option = (
                next((o for o in matched["options"] if o["party_key"] == key), {})
                if matched is not None
                else {}
            )
            _same(outcome, f"{where} votes", point["votes"], option.get("votes"))
            _same(outcome, f"{where} share", point["share_percent"], option.get("share_percent"))


def _reference_series(
    outcome: Sum,
    label: str,
    ref_series_list: list[dict],
    refs_of,
    *,
    election_kind: str | None = None,
    continuations: list[tuple[str, str, str, tuple[str, ...] | None]] | None = None,
    state_of=None,
) -> None:
    """Reference series against ``ElectionDetail.references[]`` on the matching basis."""
    cont = [] if continuations is None else continuations
    for entry in ref_series_list:
        area_key = entry["area"]["key"]
        for line in entry["series"]:
            key = line["party"]["key"]
            src_by_slug = {
                pt["election"]: pt.get("source_contest") or line["contest"] for pt in line["points"]
            }
            for point in line["points"]:
                contests = refs_of(point["election"], area_key, point["basis"])
                st = None if state_of is None else state_of(point["election"])
                where = f"{label} ref {area_key} {point['election']} {line['contest']} {key}"
                _check_ballot_join(
                    outcome,
                    where,
                    line_contest=line["contest"],
                    point=point,
                    src_by_slug=src_by_slug,
                    election_kind=election_kind,
                    continuations=cont,
                    state_of=state_of,
                )
                matched = _match_contest(
                    contests, line["contest"], election_kind, cont, state_prefix=st
                )
                option = (
                    next(
                        (
                            o
                            for o in matched["options"]
                            if o["party_key"] == key
                            or (
                                o.get("alliance_key") is not None
                                and point.get("printed_name") == o.get("printed_short")
                            )
                        ),
                        {},
                    )
                    if matched is not None
                    else {}
                )
                where = f"{label} ref {area_key} {point['election']} {line['contest']} {key}"
                _same(outcome, f"{where} votes", point["votes"], option.get("votes"))
                _same(
                    outcome,
                    f"{where} share",
                    point["share_percent"],
                    option.get("share_percent"),
                )


def _turnouts(outcome: Sum, label: str, points: list[dict], contests_of) -> None:
    for point in points:
        lead = next((c for c in contests_of(point["election"]) if c["leads"]), None)
        source = {} if lead is None else lead["turnout"]
        for name, said in point["turnout"].items():
            _same(outcome, f"{label} {point['election']} {name}", said, source.get(name))


def check_repeats(answers: Path, *, instance: Path | None = None) -> list[Sum]:
    """Hold history, turnout and place answers against the election answers."""
    outcomes: list[Sum] = []
    continuations = _load_contest_continuations(instance)
    former_keys = _load_former_keys(instance)
    for area in sorted(p for p in (answers / "v1" / "elections").iterdir() if p.is_dir()):

        def load(path: Path) -> dict:
            return json.loads(path.read_text("utf-8"))

        elections = {p.stem: load(p) for p in sorted((area / "elections").glob("*.json"))}

        def state_of(
            slug: str, elections: dict = elections, area_ars: str = area.name
        ) -> str | None:
            el_date = elections.get(slug, {}).get("election", {}).get("date")
            return _state_on_date(area_ars, el_date, former_keys)

        def municipality(slug: str, elections: dict = elections) -> list[dict]:
            return elections[slug]["result"]

        def ref_contests(
            slug: str, area_key: str, basis: str, elections: dict = elections
        ) -> list[dict]:
            ref = next(
                (r for r in elections[slug].get("references", ()) if r["area"]["key"] == area_key),
                None,
            )
            if ref is None:
                return []
            if basis == "ballot_box":
                return ref["ballot_box_result"]
            if basis == "all":
                return ref["result"]
            return []

        for path in sorted((area / "history").glob("*.json")):
            history, outcome = load(path), Sum(f"history/{path.stem}")
            el_kind = history.get("kind")
            _series(
                outcome,
                outcome.slug,
                history["series"],
                municipality,
                election_kind=el_kind,
                continuations=continuations,
                state_of=state_of,
            )
            _reference_series(
                outcome,
                outcome.slug,
                history.get("reference_series", ()),
                ref_contests,
                election_kind=el_kind,
                continuations=continuations,
                state_of=state_of,
            )
            _turnouts(outcome, outcome.slug, history["turnout"]["points"], municipality)
            for entry in history["seats"]:
                _same(
                    outcome,
                    f"{outcome.slug} {entry['election']} seats",
                    entry["seats"],
                    elections[entry["election"]]["seats"],
                )
            outcomes.append(outcome)
        outcome = Sum("turnout")
        for series in load(area / "turnout.json")["series"]:
            _turnouts(outcome, outcome.slug, series["points"], municipality)
        outcomes.append(outcome)
        for path in sorted((area / "places").glob("*.json")):
            outcomes.append(_check_place(load(path), elections, continuations, state_of))
        outcome = Sum("places")
        for place in load(area / "places.json")["places"]:
            here = _place(elections[place["entitled_in"]], place["slug"])
            lead = next(c for c in here["contests"] if c["leads"])
            _same(
                outcome,
                f"places {place['slug']} entitled",
                place["entitled"],
                lead["turnout"]["entitled"],
            )
        outcomes.append(outcome)
    return outcomes


def _place(answer: dict, slug: str) -> dict:
    return next((p for p in answer["places"] if p["slug"] == slug), {"contests": [], "basis": None})


def _check_place(
    place: dict,
    elections: dict,
    continuations: list[tuple[str, str, str, tuple[str, ...] | None]] | None = None,
    state_of=None,
) -> Sum:
    slug = place["slug"]
    outcome = Sum(f"places/{slug}")

    def here(election: str) -> list[dict]:
        return _place(elections[election], slug)["contests"]

    def around(election: str) -> list[dict]:
        answer = elections[election]
        boxes = _place(answer, slug)["basis"] == "ballot_box" and answer["ballot_box_result"]
        return answer["ballot_box_result"] if boxes else answer["result"]

    def ref_for_place(election: str, area_key: str, basis: str) -> list[dict]:
        place_basis = _place(elections[election], slug)["basis"]
        if basis != place_basis:
            return []
        ref = next(
            (r for r in elections[election].get("references", ()) if r["area"]["key"] == area_key),
            None,
        )
        if ref is None:
            return []
        if basis == "ballot_box":
            return ref["ballot_box_result"]
        if basis == "all":
            return ref["result"]
        return []

    for kind in place["kinds"]:
        el_kind = kind.get("kind")
        _series(
            outcome,
            outcome.slug,
            kind["series"],
            here,
            election_kind=el_kind,
            continuations=continuations,
            state_of=state_of,
        )
        _series(
            outcome,
            f"{outcome.slug} municipality",
            kind["municipality_series"],
            around,
            election_kind=el_kind,
            continuations=continuations,
            state_of=state_of,
        )
        _reference_series(
            outcome,
            outcome.slug,
            kind.get("reference_series", ()),
            ref_for_place,
            election_kind=el_kind,
            continuations=continuations,
            state_of=state_of,
        )
        _turnouts(outcome, outcome.slug, kind["turnout"]["points"], here)
    return outcome
