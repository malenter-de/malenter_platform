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
	/Statistischen Bericht|Statistischer Bericht|Sonderdienst|Tabelle\s+\d+|statistical report|Table\s+\d+|Datei der Bundeswahlleiterin|file of Die Bundeswahlleiterin|zweite amtliche Datei|second official file|nicht hinterlegt|not on file|nicht veröffentlicht|not published|Briefwahlstimmen sind in den jeweiligen Wahlbezirken|Postal votes are included inside each polling district|gibt die amtliche Quelldatei nicht an, ob Briefwahlstimmen|official source file does not state whether postal votes/i;

// Notes that directly change how the shown result is read stay visible even if
// they mention county-level scope or summed valid votes.
const READING_CAVEAT_RE =
	/Kreistag|county council|hatte man eine Stimme|voters had one vote|mehr Briefwahlstimmen als eigene Wahlscheine|more postal votes than its own polling cards|Summe der ausgezählten Wahlvorschläge|sum of the reported options/i;

export interface RenderedElectionNote {
	readonly text: string;
	readonly isValidSummed: boolean;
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

/** Extract reader-facing notes for the active locale, preserving API order. */
export function extractElectionNotes(detail: ElectionDetail, locale: Locale): RenderedElectionNote[] {
	const notes = detail.notes ?? [];
	return notes
		.filter((note) => note[locale].trim().length > 0)
		.map((note) => ({
			text: note[locale].trim(),
			isValidSummed: isValidVotesSummedNote(note),
		}));
}

/**
 * Partition `detail.notes` into reading caveats (stay visible in one quiet
 * sentence) and printed-report / source-file provenance notes (moved into the
 * source fold alongside the files).
 */
export function partitionElectionNotes(detail: ElectionDetail, locale: Locale): PartitionedElectionNotes {
	const all = extractElectionNotes(detail, locale);
	const readingNotes: RenderedElectionNote[] = [];
	const provenanceNotes: RenderedElectionNote[] = [];
	for (const note of all) {
		if (READING_CAVEAT_RE.test(note.text)) {
			readingNotes.push(note);
		} else if (PROVENANCE_NOTE_RE.test(note.text)) {
			provenanceNotes.push(note);
		} else {
			readingNotes.push(note);
		}
	}
	return { readingNotes, provenanceNotes };
}
