// Pure zero-arithmetic builders for the folded full table, CSV export, and
// reference-area alias formatting shared by History and Place views.
// Includes municipality (on Place) and every reference_series area named as the
// answer names it (e.g. CDU/CSU in Germany), with its counting basis.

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
import { formatCount, formatSharePercent, isoYear } from "./format.ts";
import { electionPath, KIND_SLUGS } from "./pages.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";
import { buildWideSeriesCsvHref, resolveSeriesBases, type TimelineElectionInfo } from "./series-tables.ts";

/** Format a reference-area printed-name alias with year spans whenever it changed across the series. */
export function formatReferenceAlias(
	ownShortName: string,
	points: readonly SeriesPoint[],
	locale: Locale,
): string | null {
	const tr = copy[locale].findings.trends;
	const present = points.filter((p) => p.share_percent !== null || p.votes !== null);
	if (present.length === 0) return null;

	const firstPt = present[0];
	const lastPt = present.at(-1);
	const firstOther = firstPt?.printed_name && firstPt.printed_name !== ownShortName ? firstPt.printed_name : null;
	if (firstOther && present.every((p) => p.printed_name === firstOther)) {
		return firstOther;
	}

	interface AliasSpan {
		name: string;
		firstYear: string;
		lastYear: string;
		startsAtFirst: boolean;
		endsAtLast: boolean;
	}

	const spans: AliasSpan[] = [];
	let current: AliasSpan | null = null;

	for (const pt of present) {
		const other = pt.printed_name && pt.printed_name !== ownShortName ? pt.printed_name : null;
		const yr = isoYear(pt.date);
		if (other) {
			if (current && current.name === other) {
				current.lastYear = yr;
				current.endsAtLast = pt === lastPt;
			} else {
				current = {
					name: other,
					firstYear: yr,
					lastYear: yr,
					startsAtFirst: pt === firstPt,
					endsAtLast: pt === lastPt,
				};
				spans.push(current);
			}
		} else {
			current = null;
		}
	}

	if (spans.length === 0) return null;

	return spans
		.map((span) => {
			if (span.firstYear === span.lastYear) {
				return fill(tr.aliasSingle, { year: span.firstYear, name: span.name });
			}
			if (span.startsAtFirst && !span.endsAtLast) {
				return fill(tr.aliasUntil, { year: span.lastYear, name: span.name });
			}
			if (!span.startsAtFirst && span.endsAtLast) {
				return fill(tr.aliasFrom, { year: span.firstYear, name: span.name });
			}
			return fill(tr.aliasSpan, { from: span.firstYear, to: span.lastYear, name: span.name });
		})
		.join(", ");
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
