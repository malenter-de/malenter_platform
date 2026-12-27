"""Places plus the shared postal districts against the municipality, on frozen answers.

A sum is only a statement where both sides count the same ballots: against the
municipality's result, the places and every postal district; against its
ballot-box result, the places alone. Where that does not hold, the election and
the reason are listed. Imports nothing of this project.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

_FIGURES = ("entitled", "with_card", "voters", "invalid", "valid")
# A postal district has no register of its own: these are null there, not missing.
_NOT_POSTAL = ("entitled", "with_card")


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
        fits = (basis == "all" and (bases == {"all"} or (bases == {"ballot_box"} and postal))) or (
            basis == "unknown" and bases == {"unknown"}
        )
        if fits:
            _compare(outcome, kind, whole, parts(kind, with_postal=True))
        else:
            outcome.missing(f"{kind}: municipality basis {basis}, places {sorted(bases)}")
    for whole in answer["ballot_box_result"]:
        if bases == {"ballot_box"}:
            kind = whole["kind"]
            _compare(outcome, f"{kind} ballot boxes", whole, parts(kind, with_postal=False))
        else:
            outcome.missing(f"ballot boxes: places are {sorted(bases)}")
    return outcome


def check_answers(answers: Path) -> list[Sum]:
    """Add up the places of every frozen election below ``answers``."""
    files = sorted((answers / "v1" / "elections").glob("*/elections/*.json"))
    return [check_election(json.loads(path.read_text("utf-8"))) for path in files]
