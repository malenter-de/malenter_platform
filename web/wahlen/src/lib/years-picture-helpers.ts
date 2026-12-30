// Pure zero-arithmetic helpers for YearsPicture model building:
// series-point projection, comparability-break collection, and reading subtitle
// formatting directly from validated read-API answers.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { CodeTexts, OptionResult, Party, PartySeries, SeriesPoint, TurnoutSeries } from "./api/client.ts";
import { formatIsoDate, formatPercent, formatSharePercent, formatSignedDecimal, isoYear } from "./format.ts";
import { resolvePartyColourClass } from "./party-colours.ts";
import { annotateTextWithTerms, type PageTermTracker } from "./terms.ts";
import type { YearsGapExplanation, YearsPointInput, YearsReadingRow } from "./years-picture-types.ts";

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
			? `${dateText} · ${fill(tr.readingBallotBoxTurnoutShort, { percent: pct })}`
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

export interface BuildFoldedRowsParams {
	readonly slotKey: string;
	readonly foldedSeries: readonly PartySeries[];
	readonly foldedPointMaps: ReadonlyMap<string, ReadonlyMap<string, SeriesPoint>>;
	readonly elOptions: readonly OptionResult[];
	readonly shownPartyKeys: ReadonlySet<string>;
	readonly hasMunicipalityLine: boolean;
	readonly muniPointMaps: ReadonlyMap<string, ReadonlyMap<string, SeriesPoint>>;
	readonly hasPrimaryRef: boolean;
	readonly refPointMaps: ReadonlyMap<string, ReadonlyMap<string, SeriesPoint>> | null;
	readonly fallbackOptions: ReadonlyMap<string, OptionResult> | undefined;
	readonly partyMap: ReadonlyMap<string, Party>;
	readonly locale: Locale;
}

export function buildFoldedReadingRows(params: BuildFoldedRowsParams): YearsReadingRow[] {
	const {
		slotKey,
		foldedSeries,
		foldedPointMaps,
		elOptions,
		shownPartyKeys,
		hasMunicipalityLine,
		muniPointMaps,
		hasPrimaryRef,
		refPointMaps,
		fallbackOptions,
		partyMap,
		locale,
	} = params;

	const foldedByKey = new Map(foldedSeries.map((s) => [s.party.key, s]));
	const seenKeys = new Set<string>();
	const out: YearsReadingRow[] = [];

	const pushFromSeries = (ps: PartySeries) => {
		const partyKey = ps.party.key;
		if (seenKeys.has(partyKey) || shownPartyKeys.has(partyKey)) return;
		const ownPt = foldedPointMaps.get(partyKey)?.get(slotKey);
		if (!ownPt || (ownPt.share_percent === null && ownPt.votes === null)) return;
		seenKeys.add(partyKey);

		const comp = ownPt.comparison ?? fallbackOptions?.get(partyKey)?.comparison;
		const changeText = comp && comp.points !== null ? formatSignedDecimal(comp.points, locale) : "–";
		const muniPt = hasMunicipalityLine ? muniPointMaps.get(partyKey)?.get(slotKey) : undefined;
		const secondaryText =
			hasMunicipalityLine && muniPt && muniPt.share_percent !== null
				? formatSharePercent(muniPt.share_percent, muniPt.votes, locale)
				: hasMunicipalityLine
					? "–"
					: null;
		const refPt = refPointMaps?.get(partyKey)?.get(slotKey);
		const referenceText = hasPrimaryRef
			? refPt && refPt.share_percent !== null
				? formatSharePercent(refPt.share_percent, refPt.votes, locale)
				: "–"
			: null;
		const referenceAlias =
			hasPrimaryRef &&
			refPt &&
			refPt.share_percent !== null &&
			refPt.printed_name &&
			refPt.printed_name !== ps.party.short_name
				? refPt.printed_name
				: null;

		out.push({
			id: `${slotKey}:folded:${partyKey}`,
			label: ps.party.short_name,
			fullName: ps.party.name,
			colourClass: resolvePartyColourClass(partyKey, partyMap),
			markerShape: "circle",
			shareText: formatSharePercent(ownPt.share_percent, ownPt.votes, locale),
			changeText,
			secondaryText,
			referenceText,
			referenceAlias,
			rawShare: ownPt.share_percent,
		});
	};

	for (const [idx, opt] of elOptions.entries()) {
		if (opt.kind === "group") continue;
		if (opt.party_key && shownPartyKeys.has(opt.party_key)) continue;
		if (opt.party_key && foldedByKey.has(opt.party_key)) {
			const ps = foldedByKey.get(opt.party_key);
			if (ps) pushFromSeries(ps);
			continue;
		}
		if (!opt.folded || (opt.share_percent === null && opt.votes === null)) continue;
		if (opt.party_key) {
			if (seenKeys.has(opt.party_key)) continue;
			seenKeys.add(opt.party_key);
		}
		const optLabel = opt.printed_short ?? opt.printed_name;
		out.push({
			id: `${slotKey}:folded-opt-${idx}`,
			label: optLabel,
			fullName: opt.printed_name,
			colourClass: resolvePartyColourClass(opt.party_key, partyMap),
			markerShape: "circle",
			shareText: formatSharePercent(opt.share_percent, opt.votes, locale),
			changeText: opt.comparison.points !== null ? formatSignedDecimal(opt.comparison.points, locale) : "–",
			secondaryText: hasMunicipalityLine ? "–" : null,
			referenceText: hasPrimaryRef ? "–" : null,
			referenceAlias: null,
			rawShare: opt.share_percent,
		});
	}

	for (const ps of foldedSeries) {
		pushFromSeries(ps);
	}
	return out;
}
