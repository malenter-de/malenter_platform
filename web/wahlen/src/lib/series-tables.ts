// Shared basis-aware CSV and comparison-table builders for time-series views
// (places, place-vs-municipality comparison, and municipality history).
// Zero arithmetic: every figure, basis label, and ordering comes directly from
// validated read-API answers.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import type { Basis, Party, PartySeries } from "./api/client.ts";
import { csvDataHref, serializeCsv } from "./csv.ts";
import { formatCount, formatSharePercent } from "./format.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";

export interface TimelineElectionInfo {
	readonly slug: string;
	readonly date: string;
	readonly year: string;
	readonly label: string;
	readonly basis: Basis;
}

/** Build unique column labels for a timeline (year alone, or date when a year repeats). */
export function timelineColumnLabels(
	items: readonly { readonly date: string; readonly year: string }[],
	locale: Locale,
): string[] {
	const seenYears = new Set<string>();
	const duplicateYears = new Set<string>();
	for (const item of items) {
		if (seenYears.has(item.year)) duplicateYears.add(item.year);
		else seenYears.add(item.year);
	}
	return items.map((item) => {
		if (!duplicateYears.has(item.year)) return item.year;
		const [y, m, d] = item.date.split("-");
		if (!y || !m || !d) return item.date;
		return locale === "de" ? `${d}.${m}.${y}` : item.date;
	});
}

export interface CompareTableCell {
	readonly shareText: string;
	readonly votesText: string;
	readonly rawShare: number | null;
	readonly rawVotes: number | null;
	readonly basisLabel: string | null;
}

export interface CompareTableRow {
	readonly id: string;
	readonly partyKey: string;
	readonly partyShortName: string;
	readonly partyFullName: string;
	readonly colourClass: string;
	readonly folded: boolean;
	readonly level: "place" | "municipality";
	readonly levelLabel: string;
	readonly cells: readonly CompareTableCell[];
}

export interface SeriesBasisSummary {
	readonly hasMixedBases: boolean;
	readonly singleBasisShort: string;
	readonly columnBases: readonly string[];
}

/** Resolve per-election counting bases across a timeline and its party series. */
export function resolveSeriesBases(
	timeline: readonly TimelineElectionInfo[],
	seriesList: readonly PartySeries[],
	locale: Locale,
): SeriesBasisSummary {
	const t = copy[locale];
	const pointBasisBySlug = new Map<string, Basis>();
	const allBases = new Set<Basis>();

	for (const s of seriesList) {
		for (const pt of s.points) {
			allBases.add(pt.basis);
			if (!pointBasisBySlug.has(pt.election)) {
				pointBasisBySlug.set(pt.election, pt.basis);
			}
		}
	}
	if (allBases.size === 0) {
		for (const e of timeline) allBases.add(e.basis);
	}

	const columnBases = timeline.map((e) => t.basisShort[pointBasisBySlug.get(e.slug) ?? e.basis]);
	const hasMixedBases = allBases.size > 1;
	const singleBasisShort = hasMixedBases
		? t.election.mixedBasisLabel
		: allBases.size === 1
			? t.basisShort[[...allBases][0]]
			: "";

	return { hasMixedBases, singleBasisShort, columnBases };
}

/** Build a CSV data URI for wide year-column party series, always including counting basis. */
export function buildWideSeriesCsvHref(params: {
	readonly prefixHeaders: readonly string[];
	readonly timeline: readonly TimelineElectionInfo[];
	readonly basisSummary: SeriesBasisSummary;
	readonly rows: readonly {
		readonly prefixValues: readonly (string | number | null)[];
		readonly cells: readonly {
			readonly rawShare: number | null;
			readonly rawVotes: number | null;
			readonly basisLabel?: string | null;
		}[];
	}[];
	readonly locale: Locale;
}): string {
	const t = copy[params.locale];
	const basisCol = t.election.csvColBasis;
	const votesUnit = t.election.votesUnit;

	const headers = params.basisSummary.hasMixedBases
		? [
				...params.prefixHeaders,
				...params.timeline.flatMap((e) => [`${e.label} (%)`, `${e.label} (${votesUnit})`, `${e.label} (${basisCol})`]),
			]
		: [
				...params.prefixHeaders,
				...params.timeline.flatMap((e) => [`${e.label} (%)`, `${e.label} (${votesUnit})`]),
				basisCol,
			];

	const csvRows = params.rows.map((r) =>
		params.basisSummary.hasMixedBases
			? [
					...r.prefixValues,
					...r.cells.flatMap((c, idx) => [
						c.rawShare,
						c.rawVotes,
						c.basisLabel ?? params.basisSummary.columnBases[idx],
					]),
				]
			: [...r.prefixValues, ...r.cells.flatMap((c) => [c.rawShare, c.rawVotes]), params.basisSummary.singleBasisShort],
	);

	return csvDataHref(serializeCsv({ headers, rows: csvRows }));
}

/** Build comparison table rows (unfolded and folded) pairing place and municipality. */
export function buildCompareTableRows(params: {
	readonly orderedPlaceSeries: readonly PartySeries[];
	readonly muniByPartyKey: ReadonlyMap<string, PartySeries>;
	readonly timeline: readonly TimelineElectionInfo[];
	readonly parties: readonly Party[];
	readonly placeName: string;
	readonly municipalityName: string;
	readonly locale: Locale;
}): CompareTableRow[] {
	const t = copy[params.locale];
	const partyMap = indexParties(params.parties);
	const rows: CompareTableRow[] = [];

	const buildCells = (series: PartySeries): CompareTableCell[] => {
		const bySlug = new Map(series.points.map((pt) => [pt.election, pt]));
		return params.timeline.map((e) => {
			const pt = bySlug.get(e.slug);
			return {
				shareText: formatSharePercent(pt?.share_percent, pt?.votes, params.locale),
				votesText: formatCount(pt?.votes, params.locale),
				rawShare: pt?.share_percent ?? null,
				rawVotes: pt?.votes ?? null,
				basisLabel: pt ? t.basisShort[pt.basis] : null,
			};
		});
	};

	for (const placeSeries of params.orderedPlaceSeries) {
		const colourClass = resolvePartyColourClass(placeSeries.party.key, partyMap);
		rows.push({
			id: `cmp-place:${placeSeries.party.key}`,
			partyKey: placeSeries.party.key,
			partyShortName: placeSeries.party.short_name,
			partyFullName: placeSeries.party.name,
			colourClass,
			folded: placeSeries.folded,
			level: "place",
			levelLabel: params.placeName,
			cells: buildCells(placeSeries),
		});
		const muniSeries = params.muniByPartyKey.get(placeSeries.party.key);
		if (muniSeries) {
			rows.push({
				id: `cmp-muni:${muniSeries.party.key}`,
				partyKey: muniSeries.party.key,
				partyShortName: muniSeries.party.short_name,
				partyFullName: muniSeries.party.name,
				colourClass: "compare-municipality",
				folded: placeSeries.folded,
				level: "municipality",
				levelLabel: params.municipalityName,
				cells: buildCells(muniSeries),
			});
		}
	}

	return rows;
}
