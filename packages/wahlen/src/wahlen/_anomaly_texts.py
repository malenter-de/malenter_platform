"""Bilingual refusal reasons and reader notes for reading anomalies in ``wahlen``."""

from __future__ import annotations

from collections.abc import Sequence

from wahlen.model import BilingualText

_VOTER_GROUP_SUM_LABELS = frozenset(
    {"wählergruppen", "waelergruppen", "waehlergruppen", "waehler-gruppen"}
)
_SINGLE_CANDIDATE_SUM_LABELS = frozenset(
    {
        "einzelbewerber",
        "einzelbewerber/-in",
        "einzelbewerber/-innen",
        "einzelbewerber/in",
        "einzelbewerber:in",
        "einzelbewerber:innen",
        "einzelbewerber/einzelbewerberinnen",
        "ezb",
        "ezb2",
    }
)
_GENERAL_OTHER_SUM_LABELS = frozenset({"andere", "sonstige", "übrige", "uebrige"})

REASON_PREV_VOTER_GROUPS_SUM_ONLY = BilingualText(
    de="Die Datei der vorherigen Wahl weist Wählergruppen nur als Summe aus.",
    en="The previous election's file prints voter groups only as a combined total.",
)
REASON_PREV_SINGLE_CANDIDATES_SUM_ONLY = BilingualText(
    de="Die Datei der vorherigen Wahl weist Einzelbewerbungen nur als Summe aus.",
    en="The previous election's file prints independent candidates only as a combined total.",
)
REASON_PREV_OTHER_SUM_ONLY = BilingualText(
    de="Die Datei der vorherigen Wahl fasst weitere Wahlvorschläge nur als Summe zusammen.",
    en="The previous election's file prints other options only as a combined total.",
)
REASON_INTERVENING_VOTER_GROUPS_SUM_ONLY = BilingualText(
    de="Eine Wahl dazwischen weist Wählergruppen nur als Summe aus.",
    en="An intervening election prints voter groups only as a combined total.",
)
REASON_INTERVENING_SINGLE_CANDIDATES_SUM_ONLY = BilingualText(
    de="Eine Wahl dazwischen weist Einzelbewerbungen nur als Summe aus.",
    en="An intervening election prints independent candidates only as a combined total.",
)
REASON_INTERVENING_OTHER_SUM_ONLY = BilingualText(
    de="Eine Wahl dazwischen fasst weitere Wahlvorschläge nur als Summe zusammen.",
    en="An intervening election prints other options only as a combined total.",
)
REASON_PREV_INTRA_MUNICIPALITY_POSTAL_OVERFLOW = BilingualText(
    de=(
        "In der vorherigen Wahl weist mindestens ein Wahlbezirk dieses Ortes mehr "
        "Briefwahlstimmen als eigene Wahlscheine aus; die Wahlbeteiligung "
        "wurde dort nicht berechnet."
    ),
    en=(
        "In the previous election, at least one polling district of this place recorded "
        "more postal votes than its own polling cards; turnout was withheld there."
    ),
)

REASON_OTHER_MUNICIPALITY_POSTAL = BilingualText(
    de=(
        "Briefwahlstimmen anderer Gemeinden sind enthalten; "
        "Anteile und Wahlbeteiligung werden nicht berechnet."
    ),
    en=(
        "Postal votes from other municipalities are included; "
        "shares and turnout are not calculated."
    ),
)
REASON_INTRA_MUNICIPALITY_POSTAL_OVERFLOW = BilingualText(
    de=(
        "Mindestens ein Wahlbezirk dieses Ortes weist mehr Briefwahlstimmen als eigene "
        "Wahlscheine aus; die Wahlbeteiligung wird für diesen Ort nicht berechnet."
    ),
    en=(
        "At least one polling district of this place records more postal votes than its own "
        "polling cards; turnout is not calculated for this place."
    ),
)
REASON_POSTAL_IN_BALLOT_BOX = BilingualText(
    de=(
        "Ein Urnenwahlbezirk enthält trotz eigener Briefwahlbezirke "
        "auch Briefwählerinnen und Briefwähler."
    ),
    en="A ballot-box district also records postal voters despite separate postal districts.",
)
REASON_AREA_KEY_MISMATCH = BilingualText(
    de="Gebietsschlüssel und Wahlbezirksnummer weichen in der Quelldatei voneinander ab.",
    en="The area key and polling district number disagree in the source file.",
)
REASON_INCLUDED_WITH_POSTAL = BilingualText(
    de=(
        "Widersprüchliche Briefwahlangabe: Wahlbezirke sind als einschließlich Briefwahl "
        "markiert, daneben gibt es eigene Briefwahlbezirke."
    ),
    en=(
        "Conflicting postal-vote accounting: polling districts are marked as including "
        "postal votes alongside separate postal districts."
    ),
)
REASON_MIXED_POSTAL_WITHOUT_POSTAL = BilingualText(
    de=(
        "Uneinheitliche Briefwahlangabe: Wahlbezirke mit und ohne Briefwahl ohne "
        "gesonderten Briefwahlbezirk."
    ),
    en=(
        "Mixed postal-vote accounting: polling districts marked included alongside "
        "districts marked separate without a postal district."
    ),
)

READER_NOTE_POSTAL_EXCEEDS_CARDS = BilingualText(
    de=(
        "Der Briefwahlbezirk in der Quelldatei enthält Briefwahlstimmen weiterer Gemeinden. "
        "Das Gemeindeergebnis weist daher nur die Urnenstimmen (ohne Briefwahl) aus; "
        "Wahlbeteiligung und Stimmenanteile für die Gesamtgemeinde werden nicht berechnet."
    ),
    en=(
        "The postal district in the source file contains postal votes from other municipalities. "
        "The municipality result therefore shows ballot-box votes only (without postal votes); "
        "overall turnout and vote shares are not calculated."
    ),
)
READER_NOTE_UNLINKED_POSTAL = BilingualText(
    de=(
        "Der Briefwahlbezirk in der Quelldatei ist keiner Gemeinde eindeutig zugeordnet. "
        "Das Gemeindeergebnis weist daher nur die Urnenstimmen (ohne Briefwahl) aus; "
        "Wahlbeteiligung und Stimmenanteile für die Gesamtgemeinde werden nicht berechnet."
    ),
    en=(
        "The postal district in the source file is not linked unambiguously to a municipality. "
        "The municipality result therefore shows ballot-box votes only (without postal votes); "
        "overall turnout and vote shares are not calculated."
    ),
)
READER_NOTE_OTHER_MUNICIPALITY_POSTAL = READER_NOTE_POSTAL_EXCEEDS_CARDS
READER_NOTE_COLLECTS_OTHER_POSTAL = BilingualText(
    de=(
        "Mindestens ein Wahlbezirk in der Quelldatei enthält Briefwahlstimmen anderer Gemeinden. "
        "Wahlbeteiligung und Stimmenanteile werden für die betroffenen Ergebnisse nicht berechnet."
    ),
    en=(
        "At least one polling district in the source file contains postal votes from other "
        "municipalities. Turnout and vote shares are not calculated for the affected results."
    ),
)
READER_NOTE_INTRA_MUNICIPALITY_POSTAL_OVERFLOW = BilingualText(
    de=(
        "Mindestens ein Wahlbezirk weist mehr Briefwahlstimmen als eigene Wahlscheine aus, "
        "während die Wahlscheine der gesamten Gemeinde alle Briefwahlstimmen abdecken. "
        "Das Gemeindeergebnis und alle Orte umfassen die Briefwahlstimmen; für den betroffenen "
        "Ort wird die Wahlbeteiligung wegen der höheren Zahl an Briefwahlstimmen nicht "
        "berechnet, die Stimmenanteile und Vergleiche bleiben ausgewiesen."
    ),
    en=(
        "At least one polling district records more postal votes than its own polling cards, "
        "while the municipality's total polling cards cover all postal votes. The municipality "
        "result and all places include postal votes; turnout is withheld for the affected "
        "place because postal votes exceed its own polling cards, while vote shares and "
        "comparisons remain shown."
    ),
)
READER_NOTE_MIXED_ELECTION_KINDS = BilingualText(
    de=(
        "Die amtliche Quelldatei fasst Gemeindewahlen in kreisfreien Städten und Kreiswahlen "
        "in den Kreisen zusammen; ausgewertet werden nur die Wahlbezirke dieser Wahlart."
    ),
    en=(
        "The official source file combines municipal council elections in independent cities "
        "with county council elections in counties; only districts of this election kind "
        "are included here."
    ),
)
READER_NOTE_POSTAL_IN_BALLOT_BOX = BilingualText(
    de=(
        "Mindestens ein Urnenwahlbezirk weist trotz eigener Briefwahlbezirke auch "
        "Briefwählerinnen und Briefwähler aus; Urnenvergleiche für betroffene Bezirke "
        "unterbleiben."
    ),
    en=(
        "At least one ballot-box district records postal voters despite separate postal "
        "districts; ballot-box comparisons for affected districts are withheld."
    ),
)
READER_NOTE_AREA_KEY_MISMATCH = BilingualText(
    de=(
        "Bei mindestens einem Wahlbezirk weichen Gebietsschlüssel und Wahlbezirksnummer in "
        "der Quelldatei voneinander ab; Vergleiche für betroffene Orte unterbleiben."
    ),
    en=(
        "In at least one polling district the area key and district number disagree in the "
        "source file; comparisons for affected places are withheld."
    ),
)
READER_NOTE_UNSTATED_POSTAL_MODE = BilingualText(
    de=(
        "Bei mindestens einem Wahlbezirk gibt die amtliche Quelldatei nicht an, ob "
        "Briefwahlstimmen enthalten sind. Wahlbeteiligung, ein gesondertes Urnenergebnis "
        "und Vergleiche mit anderen Wahlen werden daher nicht ausgewiesen."
    ),
    en=(
        "For at least one polling district the official source file does not state whether "
        "postal votes are included. Overall turnout, a separate ballot-box result, and "
        "comparisons with other elections are therefore withheld."
    ),
)
READER_NOTE_INCLUDED_WITH_POSTAL = BilingualText(
    de=(
        "Die Quelldatei weist Wahlbezirke einschließlich Briefwahl und zugleich gesonderte "
        "Briefwahlbezirke aus. Alle gezählten Stimmen sind enthalten; Wahlbeteiligung, "
        "ein gesondertes Urnenergebnis und Vergleiche mit anderen Wahlen werden wegen der "
        "widersprüchlichen Briefwahlangabe nicht ausgewiesen."
    ),
    en=(
        "The source file marks polling districts as including postal votes while also "
        "listing separate postal districts. All counted votes are kept; overall turnout, "
        "a separate ballot-box result, and comparisons with other elections are withheld "
        "due to the conflicting postal-vote accounting."
    ),
)
READER_NOTE_MIXED_POSTAL_WITHOUT_POSTAL = BilingualText(
    de=(
        "Die Quelldatei weist nebeneinander Wahlbezirke mit und ohne Briefwahl aus, "
        "enthält aber keinen gesonderten Briefwahlbezirk. Wahlbeteiligung, ein "
        "gesondertes Urnenergebnis und Vergleiche mit anderen Wahlen werden daher nicht "
        "ausgewiesen."
    ),
    en=(
        "The source file mixes polling districts marked as including postal votes with "
        "districts marked as separate, without a separate postal district. Overall "
        "turnout, a separate ballot-box result, and comparisons with other elections are "
        "therefore withheld."
    ),
)


def previous_election_refusal_reason(reason: BilingualText) -> BilingualText:
    """Adapt a current-election refusal reason when the anomaly belonged to the previous election."""
    if reason == REASON_INTRA_MUNICIPALITY_POSTAL_OVERFLOW:
        return REASON_PREV_INTRA_MUNICIPALITY_POSTAL_OVERFLOW
    return reason


def printed_sum_reason_for_missing_option(
    prev_group_labels: Sequence[str],
    *,
    party_kind: str | None = None,
    option_kind: str | None = None,
) -> BilingualText | None:
    """Return a printed-sum refusal reason when an earlier file pooled options of this kind."""
    norm = {" ".join(lbl.strip().split()).casefold() for lbl in prev_group_labels}
    if party_kind == "voter_group" and (norm & _VOTER_GROUP_SUM_LABELS):
        return REASON_PREV_VOTER_GROUPS_SUM_ONLY
    if option_kind == "candidate" and (norm & _SINGLE_CANDIDATE_SUM_LABELS):
        return REASON_PREV_SINGLE_CANDIDATES_SUM_ONLY
    if norm & _GENERAL_OTHER_SUM_LABELS:
        return REASON_PREV_OTHER_SUM_ONLY
    return None


def intervening_sum_reason_for_missing_option(
    group_labels: Sequence[str],
    *,
    party_kind: str | None = None,
    option_kind: str | None = None,
) -> BilingualText | None:
    """Return a bilingual reason when an intervening election pooled options into a sum row."""
    norm = {" ".join(lbl.strip().split()).casefold() for lbl in group_labels}
    if party_kind == "voter_group" and (norm & _VOTER_GROUP_SUM_LABELS):
        return REASON_INTERVENING_VOTER_GROUPS_SUM_ONLY
    if option_kind == "candidate" and (norm & _SINGLE_CANDIDATE_SUM_LABELS):
        return REASON_INTERVENING_SINGLE_CANDIDATES_SUM_ONLY
    if norm & _GENERAL_OTHER_SUM_LABELS:
        return REASON_INTERVENING_OTHER_SUM_ONLY
    return None
