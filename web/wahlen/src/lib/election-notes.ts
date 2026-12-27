// Reader-facing election notes and summed valid-votes detection for ElectionView.
// Reads `ElectionDetail.notes` directly from the frozen answer and identifies
// when `turnout.valid` was added up from reported options so the figure can be
// marked explicitly in both German and English.

import type { Locale } from "../shared/locales.ts";
import type { ElectionDetail } from "./api/client.ts";

const VALID_SUMMED_DE = "Summe der ausgezählten Wahlvorschläge";
const VALID_SUMMED_EN = "sum of the reported options";

export interface RenderedElectionNote {
	readonly text: string;
	readonly isValidSummed: boolean;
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
