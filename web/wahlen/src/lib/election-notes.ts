// Reader-facing election notes and summed valid-votes detection for ElectionView.
// Reads `ElectionDetail.notes` directly from the frozen answer, identifies when
// `turnout.valid` was added up from reported options, and separates file/report
// provenance notes (which belong in the source fold with the files) from notes
// that change how the result itself is read.

import type { Locale } from "../shared/locales.ts";
import type { ElectionDetail } from "./api/client.ts";

const VALID_SUMMED_DE = "Summe der ausgezählten Wahlvorschläge";
const VALID_SUMMED_EN = "sum of the reported options";

// Notes that explain printed reports, table numbers, source-file coverage, or
// cross-check file availability belong in the source fold with the files.
const PROVENANCE_NOTE_RE =
	/gedruckte[rn]?\b|Statistische[rn]\s+Bericht|Sonderdienst|Tabelle\s+\d+|printed\b[\s\S]*\breport|statistical report|Table\s+\d+|Datei der Bundeswahlleiterin|file of Die Bundeswahlleiterin|zweite amtliche Datei|second official file|nicht hinterlegt|not on file/i;

// Notes that directly change how the shown result is read stay visible even if
// they mention source files or county-level scope.
const READING_CAVEAT_RE =
	/Kreistag|county council|hatte man eine Stimme|voters had one vote|mehr Briefwahlstimmen als eigene Wahlscheine|more postal votes than its own polling cards|Summe der ausgezählten Wahlvorschläge|sum of the reported options|werden daher nicht ausgewiesen|are therefore withheld|Briefwahlstimmen sind in den (?:einzelnen|jeweiligen) Wahlbezirken|Postal votes are included inside each polling district/i;

/**
 * Classify a bilingual note once across both languages so DE and EN always
 * land in the exact same group (reading caveat vs. source-fold provenance).
 */
function isProvenanceNote(note: { readonly de: string; readonly en: string }): boolean {
	if (READING_CAVEAT_RE.test(note.de) || READING_CAVEAT_RE.test(note.en)) return false;
	return PROVENANCE_NOTE_RE.test(note.de) || PROVENANCE_NOTE_RE.test(note.en);
}

export interface RenderedElectionNote {
	readonly text: string;
	readonly isValidSummed: boolean;
	readonly isProvenance: boolean;
}

export interface PartitionedElectionNotes {
	readonly readingNotes: readonly RenderedElectionNote[];
	readonly provenanceNotes: readonly RenderedElectionNote[];
}

/** Return true when a reader-facing note explains that valid votes were summed from options. */
export function isValidVotesSummedNote(note: { de: string; en: string }): boolean {
	return note.de.includes(VALID_SUMMED_DE) || note.en.toLowerCase().includes(VALID_SUMMED_EN);
}

/**
 * Return true when `detail` carries a valid-votes figure derived by summing reported options.
 * Applies election-wide because `ElectionDetail.notes` is election-level and no current release
 * mixes a summed contest with a printed sibling contest.
 */
export function hasSummedValidVotes(detail: ElectionDetail): boolean {
	const notes = detail.notes ?? [];
	return notes.some((note) => isValidVotesSummedNote(note));
}

/** Extract reader-facing notes for the active locale, preserving API order and bilingual classification. */
export function extractElectionNotes(detail: ElectionDetail, locale: Locale): RenderedElectionNote[] {
	const notes = detail.notes ?? [];
	return notes
		.filter((note) => note[locale].trim().length > 0)
		.map((note) => ({
			text: note[locale].trim(),
			isValidSummed: isValidVotesSummedNote(note),
			isProvenance: isProvenanceNote(note),
		}));
}

/**
 * Partition `detail.notes` into reading caveats (stay visible in one quiet
 * sentence) and printed-report / source-file provenance notes (moved into the
 * source fold alongside the files). Classification runs on the bilingual note
 * pair so German and English always land in the same group.
 */
export function partitionElectionNotes(detail: ElectionDetail, locale: Locale): PartitionedElectionNotes {
	const all = extractElectionNotes(detail, locale);
	const readingNotes: RenderedElectionNote[] = [];
	const provenanceNotes: RenderedElectionNote[] = [];
	for (const note of all) {
		if (note.isProvenance) {
			provenanceNotes.push(note);
		} else {
			readingNotes.push(note);
		}
	}
	return { readingNotes, provenanceNotes };
}

export interface QuietElectionNotes {
	/** The one sentence shown above the result, or null. */
	readonly visible: RenderedElectionNote | null;
	/** Everything the sentence leaves out, in full, for the source fold. */
	readonly folded: readonly RenderedElectionNote[];
}

/** First sentence of a note; an abbreviation or an ordinal such as "8. Mai" does not end it. */
function firstSentence(text: string): string {
	return text.split(/(?<=[^\d\s][^\d\s][.!?])\s+(?=\p{Lu})/u, 1)[0];
}

/**
 * Keep one sentence in sight and the rest in the source fold. Where the notice
 * about the counting basis already stands there, no second one joins it.
 */
export function quietElectionNotes(notes: PartitionedElectionNotes, basisNoticeVisible: boolean): QuietElectionNotes {
	const [first, ...others] = notes.readingNotes;
	if (!first) return { visible: null, folded: notes.provenanceNotes };
	if (basisNoticeVisible) return { visible: null, folded: [...notes.readingNotes, ...notes.provenanceNotes] };
	const sentence = firstSentence(first.text);
	const rest = sentence === first.text ? others : [first, ...others];
	return { visible: { ...first, text: sentence }, folded: [...rest, ...notes.provenanceNotes] };
}
