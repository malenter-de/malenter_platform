// Synchronous document-order glossary annotation helpers for Svelte components
// (ResultBars, LineChart). Calling these right where the component sits in an
// Astro template ensures first-use tracking follows strict DOM order across
// Astro and Svelte boundaries without arithmetic.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { Turnout } from "./api/client.ts";
import { chartBreakSignature } from "./chart-breaks.ts";
import { type ChartLayoutOptions, type ChartSeriesInput, computeLineChartLayout } from "./chart-layout.ts";
import { formatCount } from "./format.ts";
import { annotateTextWithTerms, type PageTermTracker, type TermTextSegment } from "./terms.ts";
import type { BarItem } from "./view-models.ts";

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
export function annotateTurnout(turnout: Turnout | null, locale: Locale, tracker: PageTermTracker): AnnotatedTurnout {
	const t = copy[locale];
	const hasTurnoutFigures =
		turnout !== null &&
		(turnout.turnout_percent !== null ||
			turnout.ballot_box_percent !== null ||
			turnout.voters !== null ||
			turnout.with_card_percent !== null ||
			turnout.with_card !== null ||
			turnout.valid !== null ||
			turnout.invalid !== null ||
			turnout.basis === "without_postal");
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
			: turnout.turnout_percent === null && turnout.ballot_box_percent === null && turnout.voters !== null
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
		turnout.basis === "without_postal"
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

export interface AnnotatedBarItem extends BarItem {
	readonly comparisonTextSegments?: readonly TermTextSegment[];
	readonly comparisonReasonSegments?: readonly TermTextSegment[];
}

export interface LineChartBreakAnnotations {
	readonly breaksHeadingSegments?: readonly TermTextSegment[];
	readonly ownReasonSegments: Readonly<Record<number, readonly TermTextSegment[]>>;
	readonly foldedReasonSegments: Readonly<Record<number, readonly TermTextSegment[]>>;
}

const BREAK_PROBE_OPTS: ChartLayoutOptions = {
	width: 680,
	height: 284,
	padLeft: 34,
	padRight: 224,
	padTop: 28,
	padBottom: 32,
	minLabelGap: 18,
	minTickGap: 36,
};

/**
 * Annotate comparison lines and comparison-reason sentences on BarItem entries
 * in ResultBars's rendered order (visible bars first, folded bars second).
 */
export function annotateBarItems(items: readonly BarItem[], tracker: PageTermTracker): readonly AnnotatedBarItem[] {
	const visible = items.filter((item) => !item.folded);
	const folded = items.filter((item) => item.folded);
	const textSegmentsById = new Map<string, readonly TermTextSegment[]>();
	const reasonSegmentsById = new Map<string, readonly TermTextSegment[]>();

	for (const group of [visible, folded]) {
		for (const item of group) {
			if (item.comparisonText) {
				textSegmentsById.set(item.id, annotateTextWithTerms(item.comparisonText, tracker));
			} else if (item.comparisonReason) {
				reasonSegmentsById.set(item.id, annotateTextWithTerms(item.comparisonReason, tracker));
			}
		}
	}

	return items.map((item) => {
		const comparisonTextSegments = textSegmentsById.get(item.id);
		const comparisonReasonSegments = reasonSegmentsById.get(item.id);
		if (!comparisonTextSegments && !comparisonReasonSegments) return item;
		return {
			...item,
			...(comparisonTextSegments ? { comparisonTextSegments } : {}),
			...(comparisonReasonSegments ? { comparisonReasonSegments } : {}),
		};
	});
}

export interface AnnotateLineChartBreaksInput {
	readonly series: readonly ChartSeriesInput[];
	readonly foldedSeries?: readonly ChartSeriesInput[];
	readonly compact?: boolean;
	readonly timelineDates?: readonly string[];
	readonly sharedBreaksId?: string;
	readonly sharedBreakSignature?: string;
	readonly breaksHeading?: string;
	readonly tracker: PageTermTracker;
}

/**
 * Annotate LineChart's break heading and break reasons in exact DOM order
 * (main breaks panel first, folded breaks list second), skipping own breaks
 * whenever the chart delegates to a shared breaks panel.
 */
export function annotateLineChartBreaks(input: AnnotateLineChartBreaksInput): LineChartBreakAnnotations {
	const {
		series,
		foldedSeries = [],
		compact = false,
		timelineDates,
		sharedBreaksId,
		sharedBreakSignature,
		breaksHeading = "",
		tracker,
	} = input;

	const ownBreaks = computeLineChartLayout(series, { ...BREAK_PROBE_OPTS, timelineDates }).breaks;
	const ownSig = chartBreakSignature(ownBreaks);
	const usesSharedBreaks = Boolean(
		sharedBreaksId && sharedBreakSignature && ownSig.length > 0 && ownSig === sharedBreakSignature,
	);

	let breaksHeadingSegments: readonly TermTextSegment[] | undefined;
	const ownReasonSegments: Record<number, readonly TermTextSegment[]> = {};

	if (!usesSharedBreaks && ownBreaks.length > 0) {
		if (breaksHeading) {
			breaksHeadingSegments = annotateTextWithTerms(breaksHeading, tracker);
		}
		for (const brk of ownBreaks) {
			ownReasonSegments[brk.number] = annotateTextWithTerms(brk.reason, tracker);
		}
	}

	const foldedReasonSegments: Record<number, readonly TermTextSegment[]> = {};
	if (!compact && foldedSeries.length > 0 && foldedSeries.length <= 8) {
		const foldedBreaks = computeLineChartLayout(foldedSeries, { ...BREAK_PROBE_OPTS, timelineDates }).breaks;
		for (const brk of foldedBreaks) {
			foldedReasonSegments[brk.number] = annotateTextWithTerms(brk.reason, tracker);
		}
	}

	return {
		breaksHeadingSegments,
		ownReasonSegments,
		foldedReasonSegments,
	};
}
