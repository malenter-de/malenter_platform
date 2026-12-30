// Pure zero-arithmetic helpers for YearsPicture model building:
// series-point projection, comparability-break collection, and reading subtitle
// formatting directly from validated read-API answers.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { CodeTexts, SeriesPoint, TurnoutSeries } from "./api/client.ts";
import { formatIsoDate, formatPercent, formatSharePercent, isoYear } from "./format.ts";
import { annotateTextWithTerms, type PageTermTracker } from "./terms.ts";
import type { YearsGapExplanation, YearsPointInput } from "./years-picture-types.ts";

export function toYearsPoints(points: readonly SeriesPoint[], locale: Locale): YearsPointInput[] {
	return points.map((pt) => ({
		slotKey: pt.election,
		date: pt.date,
		value: pt.share_percent,
		valueText: pt.share_percent !== null ? formatSharePercent(pt.share_percent, pt.votes, locale) : "",
		joined: pt.joined,
	}));
}

function resolveBreakText(pt: SeriesPoint, codeTexts: CodeTexts | undefined, locale: Locale): string | null {
	const direct = pt.break_reason?.[locale]?.trim();
	if (direct) return direct;
	if (pt.break_code && codeTexts) {
		const fromCode = codeTexts.line_breaks[pt.break_code]?.[locale]?.trim();
		if (fromCode) return fromCode;
	}
	return null;
}

export function collectYearsBreaks(
	entries: readonly { readonly label: string; readonly points: readonly SeriesPoint[] }[],
	codeTexts: CodeTexts | undefined,
	locale: Locale,
	termTracker?: PageTermTracker,
): YearsGapExplanation[] {
	const tr = copy[locale].findings.trends;
	const acc = new Map<
		string,
		{ fromDate: string; toDate: string; reason: string; labels: string[]; entryIndices: Set<number> }
	>();
	const record = (entryIdx: number, fromDate: string, toDate: string, reason: string, label: string) => {
		const k = `${fromDate}|${toDate}|${reason}`;
		const hit = acc.get(k);
		if (hit) {
			if (!hit.labels.includes(label)) hit.labels.push(label);
			hit.entryIndices.add(entryIdx);
		} else {
			acc.set(k, { fromDate, toDate, reason, labels: [label], entryIndices: new Set([entryIdx]) });
		}
	};

	for (const [entryIdx, entry] of entries.entries()) {
		let prevPlaced: SeriesPoint | null = null;
		let pendingReason: string | null = null;
		let pendingDate: string | null = null;

		for (const pt of entry.points) {
			const reason = resolveBreakText(pt, codeTexts, locale);
			if (pt.share_percent === null) {
				if (prevPlaced !== null && reason) {
					pendingReason ??= reason;
					pendingDate ??= pt.date;
				}
				continue;
			}
			if (prevPlaced !== null && (!pt.joined || pendingReason !== null)) {
				const finalReason = reason ?? pendingReason;
				if (finalReason) record(entryIdx, prevPlaced.date, pt.date, finalReason, entry.label);
			}
			pendingReason = null;
			pendingDate = null;
			prevPlaced = pt;
		}
		if (prevPlaced !== null && pendingReason !== null && pendingDate !== null) {
			record(entryIdx, prevPlaced.date, pendingDate, pendingReason, entry.label);
		}
	}

	const entrySpans = entries.map((entry) => {
		const dates = entry.points.filter((p) => p.share_percent !== null).map((p) => p.date);
		const last = dates.at(-1);
		return dates.length > 0 && last ? { first: dates[0], last } : null;
	});

	return [...acc.entries()].map(([key, item]) => {
		const fromY = isoYear(item.fromDate);
		const toY = isoYear(item.toDate);
		let hasSpanning = false;
		let allSpanningBroke = true;
		for (const [idx, span] of entrySpans.entries()) {
			if (span !== null && span.first <= item.fromDate && span.last >= item.toDate) {
				hasSpanning = true;
				if (!item.entryIndices.has(idx)) {
					allSpanningBroke = false;
					break;
				}
			}
		}
		const period = fromY === toY ? fromY : fill(tr.periodRange, { from: fromY, to: toY });
		return {
			key,
			period,
			labels: item.labels,
			isShared: hasSpanning && allSpanningBroke,
			text: item.reason,
			segments: termTracker ? annotateTextWithTerms(item.reason, termTracker) : undefined,
		};
	});
}

export function formatReadingSubtitle(
	date: string,
	turnoutPt: TurnoutSeries["points"][number] | undefined,
	locale: Locale,
	omitBallotBoxPhrase = false,
): string {
	const tr = copy[locale].findings.trends;
	const dateText = formatIsoDate(date, locale);
	const to = turnoutPt?.turnout;
	if (!to) return dateText;
	if (to.basis === "all" && to.turnout_percent !== null) {
		return `${dateText} · ${fill(tr.readingTurnout, { percent: formatPercent(to.turnout_percent, locale) })}`;
	}
	if (to.basis === "ballot_box" && to.ballot_box_percent !== null) {
		const pct = formatPercent(to.ballot_box_percent, locale);
		return omitBallotBoxPhrase
			? `${dateText} · ${pct}`
			: `${dateText} · ${fill(tr.readingBallotBoxTurnout, { percent: pct })}`;
	}
	if (to.basis === "ballot_box" || to.basis === "without_postal") {
		return omitBallotBoxPhrase ? dateText : `${dateText} · ${tr.readingBallotBoxOnly}`;
	}
	if (to.basis === "unknown") {
		return `${dateText} · ${tr.readingBasisUnknown}`;
	}
	return dateText;
}
