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

_BALLOTS_DIFF_RE = re.compile(r"by ([+-]\d+)\b")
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


def ballots_voters_mismatch_reason(notes: Sequence[NoteRow]) -> BilingualText | None:
    """Format a bilingual explanation when reference rows have invalid + valid != voters."""
    mm = [n for n in notes if n.code == "ballots_voters_mismatch"]
    if not mm:
        return None
    count = len(mm)
    diffs = [int(m.group(1)) for n in mm if (m := _BALLOTS_DIFF_RE.search(n.message)) is not None]
    total_diff = sum(diffs) if len(diffs) == count else None
    row_de = "Zeile" if count == 1 else "Zeilen"
    row_en = "row" if count == 1 else "rows"
    if total_diff is None or total_diff == 0:
        return BilingualText(
            de=(
                f"In {count} {row_de} der amtlichen Datei weicht die Summe aus ungültigen und "
                "gültigen Stimmen von der Zahl der Wählerinnen und Wähler ab "
                "(Zahlen unverändert übernommen)."
            ),
            en=(
                f"In {count} {row_en} of the official file, invalid plus valid votes differ from "
                "voters (figures kept unchanged)."
            ),
        )
    mag = abs(total_diff)
    ballot_de = "Stimme" if mag == 1 else "Stimmen"
    ballot_en = "ballot" if mag == 1 else "ballots"
    if total_diff < 0:
        return BilingualText(
            de=(
                f"In {count} {row_de} der amtlichen Datei bleibt die Summe aus ungültigen und "
                f"gültigen Stimmen um insgesamt {mag} {ballot_de} hinter der Zahl der "
                "Wählerinnen und Wähler zurück (Zahlen unverändert übernommen)."
            ),
            en=(
                f"In {count} {row_en} of the official file, invalid plus valid votes fall "
                f"{mag} {ballot_en} short of voters (figures kept unchanged)."
            ),
        )
    return BilingualText(
        de=(
            f"In {count} {row_de} der amtlichen Datei übersteigt die Summe aus ungültigen und "
            f"gültigen Stimmen die Zahl der Wählerinnen und Wähler um insgesamt "
            f"{mag} {ballot_de} (Zahlen unverändert übernommen)."
        ),
        en=(
            f"In {count} {row_en} of the official file, invalid plus valid votes exceed voters "
            f"by {mag} {ballot_en} (figures kept unchanged)."
        ),
    )


def mixed_postal_contests(notes: Sequence[NoteRow]) -> frozenset[ContestKind]:
    """Return contest kinds whose reference table mixed postal-included and separate rows."""
    found: set[ContestKind] = set()
    for n in notes:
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
