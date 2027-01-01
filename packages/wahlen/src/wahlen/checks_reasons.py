"""Bilingual reader-facing reasons for ``second_source`` check outcomes (L4).

Turns structured comparison gaps (missing contests, mismatched bases,
municipality-total-only comparisons, pooled postal sums, omitted figures or
options) into plain German and English sentences without developer IDs or
internal field names.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from wahlen.model import BilingualText

_CONTEST_LABELS: Mapping[str, tuple[str, str]] = {
    "first_vote": ("Erststimme", "First vote"),
    "second_vote": ("Zweitstimme", "Second vote"),
    "single": ("Ergebnis", "Result"),
    "question": ("Abstimmung", "Question"),
}

_FIELD_LABELS: Mapping[str, tuple[str, str]] = {
    "entitled": ("Wahlberechtigte", "entitled voters"),
    "voters": ("Wählerinnen und Wähler", "voters"),
    "invalid": ("ungültige Stimmen", "invalid votes"),
    "valid": ("gültige Stimmen", "valid votes"),
}

_BASIS_LABELS: Mapping[str, tuple[str, str]] = {
    "all": ("Urne und Brief", "ballot box and post"),
    "ballot_box": ("Urne ohne Briefwahl", "ballot box only"),
    "postal": ("Briefwahl", "postal votes"),
    "without_postal": ("ohne Briefwahl", "without postal votes"),
    "unknown": ("Briefwahl unklar", "postal votes unstated"),
}


def _contest_labels(kind: str) -> tuple[str, str]:
    return _CONTEST_LABELS.get(kind, (kind, kind))


def _basis_labels(basis: str) -> tuple[str, str]:
    return _BASIS_LABELS.get(basis, (basis, basis))


def reason_no_shared_contest() -> BilingualText:
    """Bilingual reason when primary and second source share no contest kind."""
    return BilingualText(
        de="Haupt- und Zweitquelle enthalten keine gemeinsame Stimmart.",
        en="Primary and second source share no vote type.",
    )


def reason_contest_position_mismatch(
    kind: str,
    primary_positions: Sequence[int],
    second_positions: Sequence[int],
) -> BilingualText:
    """Bilingual reason when a contest kind sits at different positions in primary vs second."""
    c_de, c_en = _contest_labels(kind)
    p_str = ", ".join(str(p) for p in primary_positions)
    s_str = ", ".join(str(s) for s in second_positions)
    return BilingualText(
        de=f"{c_de}: abweichende Position zwischen Hauptquelle ({p_str}) und Zweitquelle ({s_str}).",
        en=f"{c_en}: different contest position between primary source ({p_str}) and second source ({s_str}).",
    )


def reason_absent_in_second(kind: str) -> BilingualText:
    """Bilingual reason when a primary contest is absent in the second source."""
    c_de, c_en = _contest_labels(kind)
    return BilingualText(
        de=f"{c_de}: fehlt in der Zweitquelle.",
        en=f"{c_en}: absent in the second source.",
    )


def reason_absent_in_primary(kind: str) -> BilingualText:
    """Bilingual reason when a second-source contest is absent in the primary source."""
    c_de, c_en = _contest_labels(kind)
    return BilingualText(
        de=f"{c_de}: fehlt in der Hauptquelle.",
        en=f"{c_en}: absent in the primary source.",
    )


def reason_joint_postal(kind: str) -> BilingualText:
    """Bilingual reason when a joint or cross-authority postal district blocks comparison."""
    c_de, c_en = _contest_labels(kind)
    return BilingualText(
        de=f"{c_de}: gemeinsamer oder kommunenübergreifender Briefwahlbezirk.",
        en=f"{c_en}: joint postal district or shared across local authorities.",
    )


def reason_unknown_basis(kind: str) -> BilingualText:
    """Bilingual reason when at least one source has an unknown postal counting basis."""
    c_de, c_en = _contest_labels(kind)
    return BilingualText(
        de=f"{c_de}: Zählgrundlage der Briefwahl ist unklar.",
        en=f"{c_en}: postal-vote counting basis is unstated.",
    )


def reason_different_basis(kind: str, primary_basis: str, second_basis: str) -> BilingualText:
    """Bilingual reason when primary and second source use different counting bases."""
    c_de, c_en = _contest_labels(kind)
    pb_de, pb_en = _basis_labels(primary_basis)
    sb_de, sb_en = _basis_labels(second_basis)
    return BilingualText(
        de=f"{c_de}: unterschiedliche Zählgrundlage (Hauptquelle: {pb_de}; Zweitquelle: {sb_de}).",
        en=f"{c_en}: different counting basis (primary source: {pb_en}; second source: {sb_en}).",
    )


def reason_no_comparable_figures(kind: str) -> BilingualText:
    """Bilingual reason when a shared contest has no comparable figures."""
    c_de, c_en = _contest_labels(kind)
    return BilingualText(
        de=f"{c_de}: keine vergleichbaren Zahlen vorhanden.",
        en=f"{c_en}: no comparable figures available.",
    )


def reason_municipality_total_only(kind: str) -> BilingualText:
    """Bilingual reason when comparison ran on the overall result without polling districts."""
    c_de, c_en = _contest_labels(kind)
    return BilingualText(
        de=f"{c_de}: Abgleich nur für das Gesamtergebnis (Wahlbezirke nicht verglichen).",
        en=f"{c_en}: compared at overall result only (polling districts not compared).",
    )


def reason_postal_total_only(kind: str) -> BilingualText:
    """Bilingual reason when postal districts were compared only as their combined total."""
    c_de, c_en = _contest_labels(kind)
    return BilingualText(
        de=f"{c_de}: Briefwahlbezirke nur als Summe verglichen.",
        en=f"{c_en}: postal districts compared as total only.",
    )


def reason_omitted_items(
    kind: str,
    omitted_fields: Sequence[str],
    omitted_parties: Sequence[str],
) -> BilingualText | None:
    """Bilingual reason listing omitted turnout figures and/or options in one contest."""
    parts_de: list[str] = []
    parts_en: list[str] = []
    if omitted_fields:
        f_de = ", ".join(_FIELD_LABELS.get(f, (f, f))[0] for f in omitted_fields)
        f_en = ", ".join(_FIELD_LABELS.get(f, (f, f))[1] for f in omitted_fields)
        parts_de.append(f"Angaben: {f_de}")
        parts_en.append(f"figures: {f_en}")
    if omitted_parties:
        p_list = ", ".join(omitted_parties)
        parts_de.append(f"Wahlvorschläge: {p_list}")
        parts_en.append(f"options: {p_list}")
    if not parts_de:
        return None
    c_de, c_en = _contest_labels(kind)
    return BilingualText(
        de=f"{c_de}: nicht verglichen ({'; '.join(parts_de)}).",
        en=f"{c_en}: not compared ({'; '.join(parts_en)}).",
    )


def join_bilingual_reasons(items: Sequence[BilingualText]) -> BilingualText | None:
    """Deduplicate and join reader-facing bilingual check reasons."""
    unique = list(dict.fromkeys(items))
    if not unique:
        return None
    return BilingualText(
        de=" ".join(item.de for item in unique),
        en=" ".join(item.en for item in unique),
    )


def reason_accepted_failure(
    stated: BilingualText,
    *,
    extra: BilingualText | None = None,
) -> BilingualText:
    """Bilingual reader-facing reason for a reviewed and accepted check failure."""
    base = BilingualText(
        de=f"Abweichung geprüft und freigegeben: {stated.de}",
        en=f"Difference reviewed and accepted: {stated.en}",
    )
    if extra is None:
        return base
    joined = join_bilingual_reasons([base, extra])
    return base if joined is None else joined


__all__ = [
    "join_bilingual_reasons",
    "reason_absent_in_primary",
    "reason_absent_in_second",
    "reason_accepted_failure",
    "reason_contest_position_mismatch",
    "reason_different_basis",
    "reason_joint_postal",
    "reason_municipality_total_only",
    "reason_no_comparable_figures",
    "reason_no_shared_contest",
    "reason_omitted_items",
    "reason_postal_total_only",
    "reason_unknown_basis",
]
