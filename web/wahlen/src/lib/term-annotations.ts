// Synchronous document-order glossary annotation helpers for Svelte components
// (ElectionTurnoutCard). Calling these right where the component sits in an
// Astro template ensures first-use tracking follows strict DOM order across
// Astro and Svelte boundaries without arithmetic.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { Turnout } from "./api/client.ts";
import { formatCount } from "./format.ts";
import { annotateTextWithTerms, type PageTermTracker, type TermTextSegment } from "./terms.ts";

export interface AnnotatedTurnout {
	readonly hasTurnoutFigures: boolean;
	readonly primaryLabel?: readonly TermTextSegment[];
	readonly primarySub?: readonly TermTextSegment[];
	readonly withCardLabel?: readonly TermTextSegment[];
	readonly withCardDetail?: readonly TermTextSegment[];
	readonly validLabel?: readonly TermTextSegment[];
	readonly invalidLabel?: readonly TermTextSegment[];
	readonly withoutPostalNote?: readonly TermTextSegment[];
}

/** Annotate ElectionTurnoutCard labels and notes in exact DOM order. */
export function annotateTurnout(
	turnout: Turnout | null,
	locale: Locale,
	tracker: PageTermTracker,
	options?: { readonly suppressBasisNotes?: boolean },
): AnnotatedTurnout {
	const t = copy[locale];
	const suppressBasisNotes = options?.suppressBasisNotes ?? false;
	const hasTurnoutFigures =
		turnout !== null &&
		(turnout.turnout_percent !== null ||
			turnout.ballot_box_percent !== null ||
			turnout.voters !== null ||
			turnout.with_card_percent !== null ||
			turnout.with_card !== null ||
			turnout.valid !== null ||
			turnout.invalid !== null ||
			(!suppressBasisNotes && turnout.basis === "without_postal"));
	if (!hasTurnoutFigures || !turnout) return { hasTurnoutFigures: false };

	const primaryLabel = annotateTextWithTerms(
		turnout.turnout_percent !== null
			? t.election.turnoutPercentLabel
			: turnout.ballot_box_percent !== null
				? t.election.turnoutBallotBoxLabel
				: t.election.turnoutPercentLabel,
		tracker,
	);
	const primarySub =
		(turnout.turnout_percent !== null || turnout.ballot_box_percent !== null) &&
		turnout.voters !== null &&
		turnout.entitled !== null
			? annotateTextWithTerms(
					fill(t.election.turnoutVotersOf, {
						voters: formatCount(turnout.voters, locale),
						entitled: formatCount(turnout.entitled, locale),
					}),
					tracker,
				)
			: !suppressBasisNotes &&
					turnout.turnout_percent === null &&
					turnout.ballot_box_percent === null &&
					turnout.voters !== null
				? annotateTextWithTerms(t.basisShort[turnout.basis], tracker)
				: undefined;
	const withCardLabel =
		turnout.with_card_percent !== null || turnout.with_card !== null
			? annotateTextWithTerms(t.election.turnoutWithCardLabel, tracker)
			: undefined;
	const withCardDetail =
		turnout.with_card !== null && turnout.with_card_percent !== null
			? annotateTextWithTerms(
					fill(t.election.turnoutWithCardDetail, { count: formatCount(turnout.with_card, locale) }),
					tracker,
				)
			: undefined;
	const validLabel = turnout.valid !== null ? annotateTextWithTerms(t.election.turnoutValidLabel, tracker) : undefined;
	const invalidLabel =
		turnout.invalid !== null ? annotateTextWithTerms(t.election.turnoutInvalidLabel, tracker) : undefined;
	const withoutPostalNote =
		!suppressBasisNotes && turnout.basis === "without_postal"
			? annotateTextWithTerms(t.election.turnoutWithoutPostalNote, tracker)
			: undefined;
	return {
		hasTurnoutFigures: true,
		primaryLabel,
		primarySub,
		withCardLabel,
		withCardDetail,
		validLabel,
		invalidLabel,
		withoutPostalNote,
	};
}
