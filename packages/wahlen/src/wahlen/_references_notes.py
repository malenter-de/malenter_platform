"""Bilingual reference-area reason helpers derived from reading notes."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from election_files import ContestKind
from wahlen.model import BilingualText, NoteRow

REASON_REFERENCE_MIXED_POSTAL = BilingualText(
    de=(
        "Die amtliche Datei für das Vergleichsgebiet mischt für diesen Stimmtyp Zeilen "
        "mit und ohne Briefwahlstimmen; eine getrennte Ausweisung nur für Urne oder "
        "Briefwahl ist daraus nicht möglich."
    ),
    en=(
        "The official file for the comparison area mixes rows with and without postal votes "
        "for this vote type, so a separate ballot-box or postal figure cannot be derived from it."
    ),
)
REASON_REFERENCE_UNKNOWN_BASIS = BilingualText(
    de="Die Quelle des Vergleichsgebiets gibt nicht an, ob Briefwahlstimmen enthalten sind.",
    en="The comparison area's source does not state whether postal votes are included.",
)
REASON_REFERENCE_UNKNOWN_BASIS_NOTE = BilingualText(
    de=(
        "Die Quelle des Vergleichsgebiets gibt nicht an, ob Briefwahlstimmen enthalten "
        "sind; Wahlbeteiligung und Vergleiche werden daher zurückgehalten."
    ),
    en=(
        "The comparison area's source does not state whether postal votes are included; "
        "turnout and comparisons are therefore withheld."
    ),
)
REASON_NOT_IN_REFERENCE = BilingualText(
    de="Trat im Vergleichsgebiet nicht an.",
    en="Did not stand in the comparison area.",
)
REASON_REFERENCE_MISSING_FIGURE = BilingualText(
    de="Im Vergleichsgebiet fehlt mindestens eine Angabe eines Bezirks.",
    en="At least one district in the comparison area omitted a required figure.",
)
REASON_REFERENCE_CONTEST_ABSENT = BilingualText(
    de="Dieser Stimmtyp liegt für das Vergleichsgebiet nicht vor.",
    en="This vote type is not available for the comparison area.",
)
REASON_REFERENCE_OMITTED_TO_MATCH_AREA = BilingualText(
    de="Kein Eintrag im Gemeinde- oder Ortsergebnis für die Wahl dazwischen.",
    en="No entry in the municipality or place result for the election in between.",
)
REASON_DIFFERENT_AREA_BASIS = BilingualText(
    de="Unterschiedliche Zählgrundlage zwischen beiden Gebieten.",
    en="Different counting basis between the two areas.",
)
REASON_REFERENCE_AMBIGUOUS_PARTY = BilingualText(
    de="Im Vergleichsgebiet ordnen sich mehrere Spalten dieser Partei zu.",
    en="Multiple columns in the comparison area map to this party.",
)

_BALLOTS_DIFF_RE = re.compile(r"by ([+-]\d+)\b")
_BALLOTS_CONTEST_RE = re.compile(r"\((first_vote|second_vote|single)\)\s*$")
_CONTEST_ORDER = ("first_vote", "second_vote", "single")
_CONTEST_LABEL_DE: Mapping[str, str] = {
    "first_vote": "Erststimmen",
    "second_vote": "Zweitstimmen",
    "single": "Stimmen",
}
_CONTEST_LABEL_EN: Mapping[str, str] = {
    "first_vote": "first votes",
    "second_vote": "second votes",
    "single": "votes",
}


def _distinct_row_count(notes: Sequence[NoteRow]) -> int:
    refs = {n.source_ref for n in notes if n.source_ref is not None}
    no_ref = sum(1 for n in notes if n.source_ref is None)
    return len(refs) + no_ref


def _format_contest_diff_clause(contest: str | None, total_diff: int | None) -> tuple[str, str]:
    de_lbl = _CONTEST_LABEL_DE.get(contest or "", "Stimmen")
    en_lbl = _CONTEST_LABEL_EN.get(contest or "", "votes")
    if total_diff is None or total_diff == 0:
        return (de_lbl, en_lbl)
    mag = abs(total_diff)
    b_de = "Stimme" if mag == 1 else "Stimmen"
    b_en = "ballot" if mag == 1 else "ballots"
    sign = "-" if total_diff < 0 else "+"
    return (f"{de_lbl}: {sign}{mag} {b_de}", f"{en_lbl}: {sign}{mag} {b_en}")


def ballots_voters_mismatch_reason(notes: Sequence[NoteRow]) -> BilingualText | None:
    """Format a bilingual explanation when reference rows have invalid + valid != voters."""
    mm = [n for n in notes if n.code == "ballots_voters_mismatch"]
    if not mm:
        return None
    row_count = _distinct_row_count(mm)
    row_de = "Zeile" if row_count == 1 else "Zeilen"
    row_en = "row" if row_count == 1 else "rows"

    by_contest: dict[str | None, list[NoteRow]] = {}
    for n in mm:
        cm = _BALLOTS_CONTEST_RE.search(n.message)
        ck = cm.group(1) if cm is not None else None
        by_contest.setdefault(ck, []).append(n)

    ordered_contests = sorted(
        by_contest,
        key=lambda c: (_CONTEST_ORDER.index(c) if c in _CONTEST_ORDER else 99, c or ""),
    )

    if len(ordered_contests) == 1:
        ck = ordered_contests[0]
        group = by_contest[ck]
        diffs = [
            int(m.group(1)) for n in group if (m := _BALLOTS_DIFF_RE.search(n.message)) is not None
        ]
        total_diff = sum(diffs) if len(diffs) == len(group) else None
        ck_key = ck or ""
        vote_de_label = _CONTEST_LABEL_DE.get(ck_key)
        vote_de = f" bei den {vote_de_label}" if vote_de_label is not None else ""
        vote_en = _CONTEST_LABEL_EN.get(ck_key, "votes")
        if total_diff is None or total_diff == 0:
            return BilingualText(
                de=(
                    f"In {row_count} {row_de} der amtlichen Datei weicht{vote_de} die Summe aus "
                    "ungültigen und gültigen Stimmen von der Zahl der Wählerinnen und Wähler ab "
                    "(Zahlen unverändert übernommen)."
                ),
                en=(
                    f"In {row_count} {row_en} of the official file, invalid plus valid {vote_en} "
                    "differ from voters (figures kept unchanged)."
                ),
            )
        mag = abs(total_diff)
        ballot_de = "Stimme" if mag == 1 else "Stimmen"
        ballot_en = "ballot" if mag == 1 else "ballots"
        if total_diff < 0:
            return BilingualText(
                de=(
                    f"In {row_count} {row_de} der amtlichen Datei bleibt{vote_de} die Summe aus "
                    f"ungültigen und gültigen Stimmen um insgesamt {mag} {ballot_de} hinter der "
                    "Zahl der Wählerinnen und Wähler zurück (Zahlen unverändert übernommen)."
                ),
                en=(
                    f"In {row_count} {row_en} of the official file, invalid plus valid {vote_en} "
                    f"fall {mag} {ballot_en} short of voters (figures kept unchanged)."
                ),
            )
        return BilingualText(
            de=(
                f"In {row_count} {row_de} der amtlichen Datei übersteigt{vote_de} die Summe aus "
                f"ungültigen und gültigen Stimmen die Zahl der Wählerinnen und Wähler um "
                f"insgesamt {mag} {ballot_de} (Zahlen unverändert übernommen)."
            ),
            en=(
                f"In {row_count} {row_en} of the official file, invalid plus valid {vote_en} "
                f"exceed voters by {mag} {ballot_en} (figures kept unchanged)."
            ),
        )

    clauses_de: list[str] = []
    clauses_en: list[str] = []
    for ck in ordered_contests:
        group = by_contest[ck]
        diffs = [
            int(m.group(1)) for n in group if (m := _BALLOTS_DIFF_RE.search(n.message)) is not None
        ]
        total_diff = sum(diffs) if len(diffs) == len(group) else None
        c_de, c_en = _format_contest_diff_clause(ck, total_diff)
        clauses_de.append(c_de)
        clauses_en.append(c_en)
    return BilingualText(
        de=(
            f"In {row_count} {row_de} der amtlichen Datei weicht die Summe aus ungültigen und "
            "gültigen Stimmen von der Zahl der Wählerinnen und Wähler ab "
            f"({'; '.join(clauses_de)}; Zahlen unverändert übernommen)."
        ),
        en=(
            f"In {row_count} {row_en} of the official file, invalid plus valid votes differ from "
            f"voters ({'; '.join(clauses_en)}; figures kept unchanged)."
        ),
    )


def mixed_postal_contests(
    notes: Sequence[NoteRow],
    *,
    all_contests: Sequence[ContestKind] = (),
) -> frozenset[ContestKind]:
    """Return contest kinds whose reference table mixed postal-included and separate rows."""
    found: set[ContestKind] = set()
    for n in notes:
        if n.code == "mixed_postal_basis":
            found.update(all_contests)
            continue
        if n.code != "municipality_level_mixed_postal":
            continue
        for ck in ("first_vote", "second_vote", "single"):
            if ck in n.message:
                found.add(ck)
    return frozenset(found)


def mixed_postal_reference_note(contests: frozenset[ContestKind]) -> BilingualText | None:
    """Format a bilingual explanation when a reference file mixes rows with and without postal votes."""
    if not contests:
        return None
    ordered = sorted(contests)
    de_names = ", ".join(_CONTEST_LABEL_DE.get(c, c) for c in ordered)
    en_names = ", ".join(_CONTEST_LABEL_EN.get(c, c) for c in ordered)
    return BilingualText(
        de=(
            f"Die amtliche Datei mischt bei den {de_names} Zeilen mit und ohne Briefwahlstimmen; "
            "eine getrennte Ausweisung nur für Urne oder Briefwahl ist daraus nicht möglich."
        ),
        en=(
            f"The official file mixes rows with and without postal votes for {en_names}, "
            "so a separate ballot-box or postal split cannot be derived from it."
        ),
    )
