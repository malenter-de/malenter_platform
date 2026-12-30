// Pure zero-arithmetic builders for the folded full table, CSV export, and
// deduplicated comparability-break list shared by History and Place trend views
// (Requirement 8 and finding L1: includes municipality and every reference_series
// area named as the answer names it, with its counting basis).

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	Basis,
	Catalogue,
	ContestResult,
	ElectionDetail,
	ElectionKind,
	OptionResult,
	PartySeries,
	ReferenceSeries,
	SeriesPoint,
} from "./api/client.ts";
import type { ChartSeriesInput } from "./chart-types.ts";
import { formatCount, formatSharePercent, isoYear } from "./format.ts";
import { electionPath, KIND_SLUGS } from "./pages.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";
import { isBallotBoxOnly } from "./series-finding-sentences.ts";
import { buildWideSeriesCsvHref, resolveSeriesBases, type TimelineElectionInfo } from "./series-tables.ts";
import { annotateTextWithTerms, type PageTermTracker, type TermTextSegment } from "./terms.ts";
import { formatReferenceAlias } from "./trend-notes-models.ts";
import type { TrendPointGeometryInput } from "./trend-panels-layout.ts";
import type { TrendAllInOneChip, TrendElectionStep, TrendPanelItem } from "./trend-panels-types.ts";

export { collectFewElectionReasons, formatReferenceAlias, type TrendFewElectionReason } from "./trend-notes-models.ts";

export function summarizeSeriesBases(
	seriesList: readonly PartySeries[],
	fallbackBases: readonly Basis[],
): { basis: Basis; hasMixed: boolean } {
	const set = new Set<Basis>();
	for (const s of seriesList) {
		for (const pt of s.points) set.add(pt.basis);
	}
	if (set.size === 0) {
		for (const b of fallbackBases) set.add(b);
	}
	if (set.size === 0) return { basis: "unknown", hasMixed: false };
	// One sentence speaks for all elections: it may name the ballot box only when every one of them counts there.
	const bases = [...set];
	return { basis: bases.find((b) => !isBallotBoxOnly(b)) ?? bases[0], hasMixed: set.size > 1 };
}

export function orderSeriesByLatestContest(
	contestSeries: readonly PartySeries[],
	latestContest: ContestResult | undefined,
): PartySeries[] {
	if (!latestContest || latestContest.options.length === 0) return [...contestSeries];
	const byPartyKey = new Map(contestSeries.map((s) => [s.party.key, s]));
	const ordered: PartySeries[] = [];
	const seen = new Set<string>();
	for (const opt of latestContest.options) {
		if (!opt.party_key || seen.has(opt.party_key)) continue;
		const match = byPartyKey.get(opt.party_key);
		if (!match) continue;
		seen.add(opt.party_key);
		ordered.push(match);
	}
	for (const s of contestSeries) {
		if (!seen.has(s.party.key)) {
			seen.add(s.party.key);
			ordered.push(s);
		}
	}
	return ordered;
}

export function toGeometryPoints(points: readonly SeriesPoint[], locale: Locale): TrendPointGeometryInput[] {
	return points.map((pt) => ({
		key: pt.election,
		date: pt.date,
		value: pt.share_percent,
		valueText:
			pt.share_percent !== null
				? formatSharePercent(pt.share_percent, pt.votes, locale)
						.replace(/\u00A0%$/, "")
						.replace(/%$/, "")
				: "",
		joined: pt.joined,
	}));
}

export function buildFallbackOptionIndex(
	timelineInfo: readonly TimelineElectionInfo[],
	contest: PartySeries["contest"],
	detailsBySlug: ReadonlyMap<string, ElectionDetail> | undefined,
	placeSlug?: string,
): Map<string, ReadonlyMap<string, OptionResult>> {
	const out = new Map<string, ReadonlyMap<string, OptionResult>>();
	if (!detailsBySlug) return out;
	for (const el of timelineInfo) {
		const detail = detailsBySlug.get(el.slug);
		const contests = placeSlug
			? (detail?.places.find((p) => p.slug === placeSlug)?.contests ?? [])
			: (detail?.result ?? []);
		const c = contests.find((item) => item.kind === contest);
		if (!c) continue;
		const m = new Map<string, OptionResult>();
		for (const opt of c.options) {
			if (opt.party_key && !m.has(opt.party_key)) m.set(opt.party_key, opt);
		}
		out.set(el.slug, m);
	}
	return out;
}

export function buildTrendTableNote(endedMovedCount: number, foldedCount: number, locale: Locale): string | null {
	const tr = copy[locale].findings.trends;
	if (endedMovedCount > 0 && foldedCount > 0) {
		if (endedMovedCount === 1 && foldedCount === 1) return tr.endedAndFoldedBothSingular;
		if (endedMovedCount === 1) {
			return fill(tr.endedAndFoldedEndedSingular, { folded: formatCount(foldedCount, locale) });
		}
		if (foldedCount === 1) {
			return fill(tr.endedAndFoldedFoldedSingular, { ended: formatCount(endedMovedCount, locale) });
		}
		return fill(tr.endedAndFolded, {
			ended: formatCount(endedMovedCount, locale),
			folded: formatCount(foldedCount, locale),
		});
	}
	if (endedMovedCount > 0) {
		return endedMovedCount === 1
			? tr.endedOnlySingular
			: fill(tr.endedOnlyPlural, { count: formatCount(endedMovedCount, locale) });
	}
	if (foldedCount > 0) {
		return foldedCount === 1
			? tr.foldedOnlySingular
			: fill(tr.foldedOnlyPlural, { count: formatCount(foldedCount, locale) });
	}
	return null;
}

export function buildTrendSteps(
	timelineInfo: readonly TimelineElectionInfo[],
	panels: readonly TrendPanelItem[],
	locale: Locale,
): TrendElectionStep[] {
	const tr = copy[locale].findings.trends;
	return timelineInfo.map((el) => {
		const topShare = panels
			.slice(0, 2)
			.map((p) => {
				const cap = p.captions.find((c) => c.key === el.slug);
				return cap ? `${p.shortName} ${cap.shareText}` : "";
			})
			.filter(Boolean)
			.join(", ");
		const topChange = panels
			.slice(0, 2)
			.map((p) => {
				const cap = p.captions.find((c) => c.key === el.slug);
				return cap ? `${p.shortName} ${cap.changeText}` : "";
			})
			.filter(Boolean)
			.join(", ");
		return {
			key: el.slug,
			date: el.date,
			year: el.year,
			label: el.label,
			announceShare: fill(tr.announceYear, { year: el.label, summary: topShare }),
			announceChange: fill(tr.announceYear, { year: el.label, summary: topChange }),
		};
	});
}

export interface TrendBreakReasonItem {
	readonly key: string;
	readonly period: string;
	readonly labels: readonly string[];
	readonly isShared: boolean;
	readonly reason: string;
	readonly reasonSegments?: readonly TermTextSegment[];
}

export interface TrendTableColumn {
	readonly slug: string;
	readonly date: string;
	readonly year: string;
	readonly label: string;
	readonly href: string | null;
	readonly basisLabel: string;
}

export interface TrendTableCell {
	readonly shareText: string;
	readonly votesText: string;
	readonly rawShare: number | null;
	readonly rawVotes: number | null;
	readonly basisLabel: string | null;
}

export interface TrendTableRow {
	readonly id: string;
	readonly partyKey: string;
	readonly shortName: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly folded: boolean;
	readonly level: "own" | "municipality" | "reference";
	readonly areaLabel: string;
	readonly basisLabel: string;
	readonly cells: readonly TrendTableCell[];
}

export interface TrendTableModel {
	readonly columns: readonly TrendTableColumn[];
	readonly hasMixedBases: boolean;
	readonly hasMultipleAreas: boolean;
	readonly rows: readonly TrendTableRow[];
	readonly csvHref: string;
	readonly csvFileName: string;
}

/** Collect and deduplicate comparability breaks across own, municipality, and reference lines. */
export function collectSeriesBreaks(
	entries: readonly { readonly label: string; readonly points: readonly SeriesPoint[] }[],
	locale: Locale,
	termTracker?: PageTermTracker,
): TrendBreakReasonItem[] {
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
			if (pt.share_percent === null) {
				if (prevPlaced !== null && pt.break_reason) {
					pendingReason ??= pt.break_reason[locale];
					pendingDate ??= pt.date;
				}
				continue;
			}
			if (prevPlaced !== null && (!pt.joined || pendingReason !== null)) {
				const reason = pt.break_reason ? pt.break_reason[locale] : pendingReason;
				if (reason) record(entryIdx, prevPlaced.date, pt.date, reason, entry.label);
			}
			pendingReason = null;
			pendingDate = null;
			prevPlaced = pt;
		}
		if (prevPlaced !== null && pendingReason !== null && pendingDate !== null) {
			record(entryIdx, prevPlaced.date, pendingDate, pendingReason, entry.label);
		}
	}

	const entryDateSpans = entries.map((entry) => {
		const dates = entry.points.filter((p) => p.share_percent !== null).map((p) => p.date);
		const last = dates.at(-1);
		return dates.length > 0 && last ? { first: dates[0], last } : null;
	});

	return [...acc.entries()].map(([key, item]) => {
		const fromY = isoYear(item.fromDate);
		const toY = isoYear(item.toDate);
		let hasSpanning = false;
		let allSpanningBroke = true;
		for (const [idx, span] of entryDateSpans.entries()) {
			if (span !== null && span.first <= item.fromDate && span.last >= item.toDate) {
				hasSpanning = true;
				if (!item.entryIndices.has(idx)) {
					allSpanningBroke = false;
					break;
				}
			}
		}
		return {
			key,
			period: fromY === toY ? fromY : `${fromY}–${toY}`,
			labels: item.labels,
			isShared: hasSpanning && allSpanningBroke,
			reason: item.reason,
			reasonSegments: termTracker ? annotateTextWithTerms(item.reason, termTracker) : undefined,
		};
	});
}

/** Build the folded full table and RFC 4180 CSV carrying own, municipality, and reference rows with counting basis. */
export function buildTrendTableModel(params: {
	readonly isPlace: boolean;
	readonly kind: ElectionKind;
	readonly contest: PartySeries["contest"];
	readonly ownAreaName: string;
	readonly municipalityName: string;
	readonly placeSlug?: string;
	readonly orderedSeries: readonly PartySeries[];
	readonly municipalitySeries: readonly PartySeries[];
	readonly referenceSeries: readonly ReferenceSeries[];
	readonly timelineInfo: readonly TimelineElectionInfo[];
	readonly catalogue: Catalogue;
	readonly locale: Locale;
}): TrendTableModel {
	const {
		isPlace,
		kind,
		contest,
		ownAreaName,
		municipalityName,
		placeSlug,
		orderedSeries,
		municipalitySeries,
		referenceSeries,
		timelineInfo,
		catalogue,
		locale,
	} = params;

	const t = copy[locale];
	const tr = t.findings.trends;
	const partyMap = indexParties(catalogue.parties);
	const electionBySlug = new Map(catalogue.elections.map((e) => [e.slug, e]));
	const muniByPartyKey = new Map(municipalitySeries.map((s) => [s.party.key, s]));

	const allSeriesForBasis: PartySeries[] = [...orderedSeries, ...municipalitySeries];
	for (const rs of referenceSeries) {
		for (const s of rs.series) {
			if (s.contest === contest) allSeriesForBasis.push(s);
		}
	}
	const basisSummary = resolveSeriesBases(timelineInfo, allSeriesForBasis, locale);

	const columns: TrendTableColumn[] = timelineInfo.map((el, idx) => {
		const ref = electionBySlug.get(el.slug);
		return {
			slug: el.slug,
			date: el.date,
			year: el.year,
			label: el.label,
			href: ref ? electionPath(locale, ref.slug) : null,
			basisLabel: basisSummary.columnBases[idx] ?? t.basisShort[el.basis],
		};
	});

	const rowBasisSummary = (series: PartySeries): string => {
		const bases = new Set<Basis>(series.points.map((p) => p.basis));
		if (bases.size === 0) return basisSummary.singleBasisShort;
		if (bases.size === 1) return t.basisShort[[...bases][0]];
		return t.election.mixedBasisLabel;
	};

	const buildCells = (series: PartySeries): TrendTableCell[] => {
		const bySlug = new Map(series.points.map((p) => [p.election, p]));
		return timelineInfo.map((el) => {
			const pt = bySlug.get(el.slug);
			return {
				shareText: formatSharePercent(pt?.share_percent, pt?.votes, locale),
				votesText: formatCount(pt?.votes, locale),
				rawShare: pt?.share_percent ?? null,
				rawVotes: pt?.votes ?? null,
				basisLabel: pt ? t.basisShort[pt.basis] : null,
			};
		});
	};

	const refMapsAll = referenceSeries.map((rs) => ({
		areaKey: rs.area.key,
		areaName: rs.area.name[locale],
		byParty: new Map(rs.series.filter((s) => s.contest === contest).map((s) => [s.party.key, s])),
	}));

	const rows: TrendTableRow[] = [];
	let hasMultipleAreas = false;

	for (const s of orderedSeries) {
		const colourClass = resolvePartyColourClass(s.party.key, partyMap);
		rows.push({
			id: `tbl-own:${s.party.key}`,
			partyKey: s.party.key,
			shortName: s.party.short_name,
			fullName: s.party.name,
			colourClass,
			folded: s.folded,
			level: "own",
			areaLabel: ownAreaName,
			basisLabel: rowBasisSummary(s),
			cells: buildCells(s),
		});

		if (isPlace) {
			const mSeries = muniByPartyKey.get(s.party.key);
			if (mSeries?.points.some((p) => p.share_percent !== null || p.votes !== null)) {
				hasMultipleAreas = true;
				rows.push({
					id: `tbl-muni:${s.party.key}`,
					partyKey: s.party.key,
					shortName: s.party.short_name,
					fullName: s.party.name,
					colourClass: "compare-municipality",
					folded: s.folded,
					level: "municipality",
					areaLabel: municipalityName,
					basisLabel: rowBasisSummary(mSeries),
					cells: buildCells(mSeries),
				});
			}
		}

		for (const refMap of refMapsAll) {
			const rSeries = refMap.byParty.get(s.party.key);
			if (!rSeries?.points.some((p) => p.share_percent !== null || p.votes !== null)) continue;
			hasMultipleAreas = true;
			const distinctAlias = formatReferenceAlias(s.party.short_name, rSeries.points, locale);
			const areaLabel = distinctAlias ? `${refMap.areaName} (${distinctAlias})` : refMap.areaName;
			rows.push({
				id: `tbl-ref:${refMap.areaKey}:${s.party.key}`,
				partyKey: s.party.key,
				shortName: s.party.short_name,
				fullName: s.party.name,
				colourClass: "party-neutral",
				folded: s.folded,
				level: "reference",
				areaLabel,
				basisLabel: rowBasisSummary(rSeries),
				cells: buildCells(rSeries),
			});
		}
	}

	const prefixHeaders = hasMultipleAreas
		? [t.history.colParty, t.election.csvColPartyKey, tr.colArea]
		: [t.history.colParty, t.election.csvColPartyKey];
	const csvHref = buildWideSeriesCsvHref({
		prefixHeaders,
		timeline: timelineInfo,
		basisSummary,
		rows: rows.map((r) => ({
			prefixValues: hasMultipleAreas ? [r.fullName, r.partyKey, r.areaLabel] : [r.fullName, r.partyKey],
			cells: r.cells,
		})),
		locale,
	});
	const kindSlug = KIND_SLUGS[kind][locale];
	const contestSuffix = contest === "single" ? "" : `-${contest}`;
	const csvFileName = placeSlug
		? locale === "de"
			? `ort-${placeSlug}-${kindSlug}${contestSuffix}.csv`
			: `place-${placeSlug}-${kindSlug}${contestSuffix}.csv`
		: locale === "de"
			? `verlauf-${kindSlug}${contestSuffix}.csv`
			: `history-${kindSlug}${contestSuffix}.csv`;

	return {
		columns,
		hasMixedBases: basisSummary.hasMixedBases,
		hasMultipleAreas,
		rows,
		csvHref,
		csvFileName,
	};
}

/** Build the All-in-one chart series and party chips from resolved panels. */
export function buildAllInOneData(params: {
	readonly panelSeries: readonly PartySeries[];
	readonly panels: readonly TrendPanelItem[];
	readonly shapes: readonly { readonly styleIndex: number }[];
	readonly partyMap: ReadonlyMap<string, import("./api/client.ts").Party>;
	readonly locale: Locale;
}): { readonly allInOneSeries: ChartSeriesInput[]; readonly allInOneChips: TrendAllInOneChip[] } {
	const { panelSeries, panels, shapes, partyMap, locale } = params;
	const allInOneSeries: ChartSeriesInput[] = panelSeries.map((ps, idx) => ({
		id: `all:${ps.contest}:${ps.party.key}`,
		partyKey: ps.party.key,
		label: ps.party.short_name,
		fullName: ps.party.name,
		colourClass: resolvePartyColourClass(ps.party.key, partyMap),
		styleIndex: shapes[idx].styleIndex,
		points: ps.points.map((pt) => ({
			election: pt.election,
			date: pt.date,
			value: pt.share_percent,
			valueText: formatSharePercent(pt.share_percent, pt.votes, locale),
			joined: pt.joined,
			breakReason: pt.break_reason ? pt.break_reason[locale] : null,
		})),
	}));
	const allInOneChips: TrendAllInOneChip[] = panels.map((p) => ({
		key: p.partyKey,
		label: p.shortName,
		fullName: p.fullName,
		colourClass: p.colourClass,
		markerShape: p.markerShape,
	}));
	return { allInOneSeries, allInOneChips };
}
