// Reader-facing election notes and summed valid-votes detection for ElectionView.
// Reads `ElectionDetail.notes[].kind` directly from the frozen answer without
// inspecting note sentences.

import type { Locale } from "../shared/locales.ts";
import type { ElectionDetail, ElectionNoteKind } from "./api/client.ts";

export interface RenderedElectionNote {
	readonly kind: ElectionNoteKind;
	readonly text: string;
	readonly isValidSummed: boolean;
	readonly isProvenance: boolean;
}

export interface PartitionedElectionNotes {
	readonly readingNotes: readonly RenderedElectionNote[];
	readonly provenanceNotes: readonly RenderedElectionNote[];
}

/** Return true when a reader-facing note carries kind `valid_votes_summed`. */
export function isValidVotesSummedNote(note: { readonly kind: ElectionNoteKind }): boolean {
	return note.kind === "valid_votes_summed";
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

/** Extract reader-facing notes for the active locale, preserving API order and declared kind. */
export function extractElectionNotes(detail: ElectionDetail, locale: Locale): RenderedElectionNote[] {
	const notes = detail.notes ?? [];
	return notes
		.filter((note) => note[locale].trim().length > 0)
		.map((note) => ({
			kind: note.kind,
			text: note[locale].trim(),
			isValidSummed: isValidVotesSummedNote(note),
			isProvenance: note.kind === "provenance",
		}));
}

/**
 * Partition `detail.notes` into reading caveats (stay visible in one quiet
 * sentence) and printed-report / source-file provenance notes (moved into the
 * source fold alongside the files), strictly by `note.kind`.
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
