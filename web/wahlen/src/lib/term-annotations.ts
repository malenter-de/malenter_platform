// Synchronous document-order glossary annotation helpers for Svelte components
// (ResultBars, LineChart). Calling these right where the component sits in an
// Astro template ensures first-use tracking follows strict DOM order across
// Astro and Svelte boundaries without arithmetic.

import { chartBreakSignature } from "./chart-breaks.ts";
import { type ChartLayoutOptions, type ChartSeriesInput, computeLineChartLayout } from "./chart-layout.ts";
import { annotateTextWithTerms, type PageTermTracker, type TermTextSegment } from "./terms.ts";
import type { BarItem } from "./view-models.ts";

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
