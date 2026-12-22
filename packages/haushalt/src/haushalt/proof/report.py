"""Write a proof's outcome as text: counts per year and every difference."""

from __future__ import annotations

from collections import Counter, defaultdict

from haushalt.proof.outcome import Comparison, Outcome


def _amount(value: int | None) -> str:
    return "none" if value is None else f"{value:,}"


def counts(outcome: Outcome) -> dict[int, dict[str, tuple[int, int, int, int]]]:
    """Return ``year -> check -> (compared, equal, different, not compared)``."""
    made: dict[tuple[int, str], Counter[bool]] = defaultdict(Counter)
    for item in outcome.comparisons:
        made[(item.year, item.check)][item.equal] += 1
    skipped: Counter[tuple[int, str]] = Counter()
    for (year, check, _), count in outcome.skipped.items():
        skipped[(year, check)] += count
    table: dict[int, dict[str, tuple[int, int, int, int]]] = defaultdict(dict)
    for year, check in sorted(set(made) | set(skipped)):
        equal, different = made[(year, check)][True], made[(year, check)][False]
        table[year][check] = (equal + different, equal, different, skipped[(year, check)])
    return dict(table)


def _difference_line(item: Comparison) -> str:
    cells = (
        item.check,
        item.row,
        item.column,
        "-" if item.page is None else str(item.page),
        _amount(item.printed),
        _amount(item.released),
        item.cause,
        item.detail.replace("|", "/"),
    )
    return "| " + " | ".join(cells) + " |"


def markdown(outcome: Outcome) -> str:
    """Return the tables of a proof as Markdown: per year, the counts and differences."""
    lines: list[str] = []
    for year, checks in counts(outcome).items():
        lines += [
            f"## {year}",
            "",
            "| Check | Compared | Equal | Different | Not compared |",
            "|---|---:|---:|---:|---:|",
        ]
        lines += [
            f"| {name} | {compared} | {equal} | {different} | {not_compared} |"
            for name, (compared, equal, different, not_compared) in checks.items()
        ]
        differences = [item for item in outcome.differences if item.year == year]
        if differences:
            lines += [
                "",
                "| Check | Row | Column | PDF page | Printed | Released | Cause | Entry or evidence |",
                "|---|---|---|---:|---:|---:|---|---|",
                *(_difference_line(item) for item in differences),
            ]
        reasons = [
            f"- {check}: {reason} ({count})"
            for (skipped_year, check, reason), count in sorted(outcome.skipped.items())
            if skipped_year == year
        ]
        if reasons:
            lines += ["", "Not compared:", "", *reasons]
        lines.append("")
    return "\n".join(lines)


def summary(outcome: Outcome) -> str:
    """Return the verdict for the terminal: totals, and whatever fails the proof."""
    causes = Counter(item.cause for item in outcome.differences)
    lines = [
        f"compared {len(outcome.comparisons)}, equal "
        f"{len(outcome.comparisons) - len(outcome.differences)}, "
        f"different {len(outcome.differences)}, not compared {sum(outcome.skipped.values())}"
    ]
    lines += [f"  {cause}: {count}" for cause, count in sorted(causes.items())]
    lines += [
        f"unexplained: {i.year} {i.check} row {i.row!r} column {i.column!r} page {i.page}: "
        f"printed {_amount(i.printed)}, released {_amount(i.released)}"
        for i in outcome.unexplained
    ]
    lines += [
        f"stale finding: {k.plan_year} {k.check} row {k.row!r} column {k.column!r} "
        f"printed {_amount(k.printed)} released {_amount(k.released)}"
        for k in outcome.stale
    ]
    lines += [f"nothing compared: {year} {check}" for year, check in outcome.missing]
    lines.append("proof passed" if outcome.passed else "proof FAILED")
    return "\n".join(lines)
