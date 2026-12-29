// Shared basis-aware CSV and comparison-table builders for time-series views
// (places, place-vs-municipality comparison, and municipality history).
// Zero arithmetic: every figure, basis label, and ordering comes directly from
// validated read-API answers.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import type {
	Basis,
	Catalogue,
	ElectionDetail,
	ElectionKind,
	History,
	OptionResult,
	Party,
	PartySeries,
	PlaceDetail,
	Text,
} from "./api/client.ts";
import { csvDataHref, serializeCsv } from "./csv.ts";
import { formatCount, formatPoints, formatSharePercent, formatSignedCount, isoYear } from "./format.ts";
import { electionPath, KIND_SLUGS } from "./pages.ts";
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

// Conservative classification: only unambiguous "did not stand / first time"
// reasons get the short "neu" / "new" label. Ambiguous reasons such as
// "keine Stimmen ... oder nicht angetreten" ("no votes ... or did not stand")
// stay "keine Angabe" / "not stated" so the short label never over-claims.
const NEW_PARTY_DE_RE = /^(?:trat\b[^\n]*\bnicht\s+an|erstmals\s+angetreten)\b/i;
const NEW_PARTY_EN_RE = /^(?:did\s+not\s+stand|stood\s+for\s+the\s+first\s+time|first\s+time)\b/i;
const PLAIN_NEW_PARTY_DE_RE = /^(?:trat\s+bei\s+der\s+[^.,;:\n]+\s+nicht\s+an|erstmals\s+angetreten)\.?$/i;
const PLAIN_NEW_PARTY_EN_RE =
	/^(?:did\s+not\s+stand\s+(?:in|at)\s+the\s+[^.,;:\n]+|stood\s+for\s+the\s+first\s+time)\.?$/i;
const AMBIGUOUS_ZERO_RE = /\bkeine\s+stimmen\b|\bno\s+votes\b/i;

/** Whether an API comparison.reason unambiguously states the party did not stand previously. */
export function isNewPartyReason(reason: Text | null | undefined): boolean {
	if (!reason) return false;
	if (AMBIGUOUS_ZERO_RE.test(reason.de) || AMBIGUOUS_ZERO_RE.test(reason.en)) return false;
	return NEW_PARTY_DE_RE.test(reason.de.trim()) || NEW_PARTY_EN_RE.test(reason.en.trim());
}

/** Whether a new-party reason says nothing beyond "did not stand in that previous election". */
export function isPlainNewPartyReason(reason: Text | null | undefined): boolean {
	if (!isNewPartyReason(reason) || !reason) return false;
	return PLAIN_NEW_PARTY_DE_RE.test(reason.de.trim()) && PLAIN_NEW_PARTY_EN_RE.test(reason.en.trim());
}

export interface HistoryChangesColumn {
	readonly slug: string;
	readonly label: string;
	readonly comparedWithYear: string | null;
	readonly href: string | null;
}

export interface HistoryChangesCell {
	readonly pointsText: string;
	readonly votesText: string;
	readonly statusWord: string | null;
	readonly reasonText: string | null;
	readonly rawPoints: number | null;
	readonly rawVotes: number | null;
}

export interface HistoryChangesRow {
	readonly id: string;
	readonly partyKey: string;
	readonly shortName: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly folded: boolean;
	readonly cells: readonly HistoryChangesCell[];
}

export interface HistoryChangesReasonItem {
	readonly key: string;
	readonly year: string;
	readonly partyLabels: readonly string[];
	readonly isShared: boolean;
	readonly reason: string;
}

export interface HistoryChangesTableModel {
	readonly columns: readonly HistoryChangesColumn[];
	readonly rows: readonly HistoryChangesRow[];
	readonly reasons: readonly HistoryChangesReasonItem[];
	readonly csvHref: string;
	readonly csvFileName: string;
}

function buildChangesTableModel(params: {
	readonly contestSeries: readonly PartySeries[];
	readonly rawTimeline: readonly { readonly slug: string; readonly date: string; readonly year: string }[];
	readonly activeContest: PartySeries["contest"];
	readonly kind: ElectionKind;
	readonly catalogue: Catalogue;
	readonly detailsBySlug: ReadonlyMap<string, ElectionDetail> | undefined;
	readonly placeSlug?: string;
	readonly locale: Locale;
}): HistoryChangesTableModel | null {
	const { contestSeries, rawTimeline, activeContest, kind, catalogue, detailsBySlug, placeSlug, locale } = params;
	const t = copy[locale];
	if (contestSeries.length === 0 || rawTimeline.length === 0) return null;

	const electionBySlug = new Map(catalogue.elections.map((e) => [e.slug, e]));
	const partyMap = indexParties(catalogue.parties);
	const labels = timelineColumnLabels(rawTimeline, locale);
	const timeline = rawTimeline.map((item, idx) => ({ ...item, label: labels[idx] }));

	const optsFor = (slug: string): readonly OptionResult[] => {
		const detail = detailsBySlug?.get(slug);
		if (!detail) return [];
		const contests = placeSlug ? (detail.places.find((p) => p.slug === placeSlug)?.contests ?? []) : detail.result;
		return contests.find((c) => c.kind === activeContest)?.options ?? [];
	};
	const firstHasComp = optsFor(timeline[0].slug).some(
		(o) => o.comparison.points !== null || o.comparison.votes !== null,
	);
	const targetTimeline = firstHasComp ? timeline : timeline.slice(1);
	if (targetTimeline.length === 0) return null;

	const firstAppearanceByParty = new Map<string, number>();
	for (const [tIdx, el] of timeline.entries()) {
		for (const opt of optsFor(el.slug)) {
			if (!opt.party_key) continue;
			if ((opt.share_percent !== null || opt.votes !== null) && !firstAppearanceByParty.has(opt.party_key)) {
				firstAppearanceByParty.set(opt.party_key, tIdx);
			}
		}
	}
	const timelineIdxBySlug = new Map(timeline.map((e, idx) => [e.slug, idx]));

	let anyNumeric = false;
	const optionsBySlug = new Map<string, ReadonlyMap<string, OptionResult>>();
	const stoodCountBySlug = new Map<string, number>();
	const columns: HistoryChangesColumn[] = targetTimeline.map((item) => {
		const opts = optsFor(item.slug);
		const map = new Map<string, OptionResult>();
		const stoodSet = new Set<string>();
		let comparedWithYear: string | null = null;
		for (const opt of opts) {
			if (opt.party_key && !map.has(opt.party_key)) {
				map.set(opt.party_key, opt);
				if (opt.share_percent !== null || opt.votes !== null) stoodSet.add(opt.party_key);
			}
			if (opt.comparison.points !== null || opt.comparison.votes !== null) {
				anyNumeric = true;
				if (!comparedWithYear && opt.comparison.with) {
					const withRef = electionBySlug.get(opt.comparison.with);
					comparedWithYear = withRef ? isoYear(withRef.date) : opt.comparison.with;
				}
			}
		}
		optionsBySlug.set(item.slug, map);
		stoodCountBySlug.set(item.slug, stoodSet.size);
		const ref = electionBySlug.get(item.slug);
		return {
			slug: item.slug,
			label: item.label,
			comparedWithYear,
			href: ref ? electionPath(locale, ref.slug) : null,
		};
	});

	if (!anyNumeric) return null;

	const reasonAcc = new Map<
		string,
		{ key: string; slug: string; year: string; reason: string; partyLabels: string[] }
	>();
	const recordReason = (slug: string, year: string, partyLabel: string, reasonText: string) => {
		const k = `${slug}|${reasonText}`;
		const existing = reasonAcc.get(k);
		if (existing) {
			if (!existing.partyLabels.includes(partyLabel)) existing.partyLabels.push(partyLabel);
		} else {
			reasonAcc.set(k, { key: k, slug, year, reason: reasonText, partyLabels: [partyLabel] });
		}
	};

	const rows: HistoryChangesRow[] = contestSeries.map((s) => ({
		id: `chg:${s.contest}:${s.party.key}`,
		partyKey: s.party.key,
		shortName: s.party.short_name,
		fullName: s.party.name,
		colourClass: resolvePartyColourClass(s.party.key, partyMap),
		folded: s.folded,
		cells: columns.map((col) => {
			const opt = optionsBySlug.get(col.slug)?.get(s.party.key);
			if (!opt || (opt.share_percent === null && opt.votes === null)) {
				return {
					pointsText: t.charts.readoutNoChange,
					votesText: t.charts.readoutNoChange,
					statusWord: null,
					reasonText: null,
					rawPoints: null,
					rawVotes: null,
				};
			}
			const hasVal = opt.comparison.points !== null || opt.comparison.votes !== null;
			const reasonText = opt.comparison.reason ? opt.comparison.reason[locale] : null;
			if (!hasVal && reasonText) {
				recordReason(col.slug, col.label, s.party.short_name, reasonText);
			}
			const elIdx = timelineIdxBySlug.get(col.slug) ?? 0;
			const firstIdx = firstAppearanceByParty.get(s.party.key);
			const appearedEarlier = firstIdx !== undefined && firstIdx < elIdx;
			const statusWord = !hasVal
				? isNewPartyReason(opt.comparison.reason)
					? appearedEarlier
						? t.charts.glSlotReturned
						: t.charts.glSlotNew
					: t.charts.glSlotNotStated
				: null;
			return {
				pointsText: formatPoints(opt.comparison.points, locale),
				votesText: formatSignedCount(opt.comparison.votes, locale),
				statusWord,
				reasonText,
				rawPoints: opt.comparison.points,
				rawVotes: opt.comparison.votes,
			};
		}),
	}));

	const reasons: HistoryChangesReasonItem[] = [];
	for (const col of columns) {
		const stoodCount = stoodCountBySlug.get(col.slug) ?? 0;
		for (const item of reasonAcc.values()) {
			if (item.slug !== col.slug) continue;
			reasons.push({
				key: item.key,
				year: item.year,
				partyLabels: item.partyLabels,
				isShared: stoodCount > 1 && item.partyLabels.length >= stoodCount,
				reason: item.reason,
			});
		}
	}

	const headers = [
		t.history.colParty,
		t.election.csvColPartyKey,
		...columns.flatMap((c) => [
			`${c.label} (${t.charts.changesCsvPointsUnit})`,
			`${c.label} (${t.charts.changesCsvVotesUnit})`,
		]),
	];
	const csvRows = rows.map((r) => [r.fullName, r.partyKey, ...r.cells.flatMap((c) => [c.rawPoints, c.rawVotes])]);
	const kindSlug = KIND_SLUGS[kind][locale];
	const contestSuffix = activeContest === "single" ? "" : `-${activeContest}`;
	const csvFileName = placeSlug
		? locale === "de"
			? `ort-veraenderungen-${placeSlug}-${kindSlug}${contestSuffix}.csv`
			: `place-changes-${placeSlug}-${kindSlug}${contestSuffix}.csv`
		: locale === "de"
			? `verlauf-veraenderungen-${kindSlug}${contestSuffix}.csv`
			: `history-changes-${kindSlug}${contestSuffix}.csv`;

	return {
		columns,
		rows,
		reasons,
		csvHref: csvDataHref(serializeCsv({ headers, rows: csvRows })),
		csvFileName,
	};
}

/** Build the folded election-to-election changes table and its CSV for /verlauf/<kind>/. */
export function buildHistoryChangesTableModel(params: {
	readonly history: History;
	readonly activeContest: PartySeries["contest"];
	readonly catalogue: Catalogue;
	readonly detailsBySlug: ReadonlyMap<string, ElectionDetail> | undefined;
	readonly locale: Locale;
}): HistoryChangesTableModel | null {
	return buildChangesTableModel({
		contestSeries: params.history.series.filter((s) => s.contest === params.activeContest),
		rawTimeline: params.history.turnout.points.map((pt) => ({
			slug: pt.election,
			date: pt.date,
			year: isoYear(pt.date),
		})),
		activeContest: params.activeContest,
		kind: params.history.kind,
		catalogue: params.catalogue,
		detailsBySlug: params.detailsBySlug,
		locale: params.locale,
	});
}

/** Build the folded election-to-election changes table and its CSV for /ort/<slug>/. */
export function buildPlaceChangesTableModel(params: {
	readonly placeDetail: PlaceDetail;
	readonly activeKind: ElectionKind;
	readonly activeContest: PartySeries["contest"];
	readonly catalogue: Catalogue;
	readonly detailsBySlug: ReadonlyMap<string, ElectionDetail> | undefined;
	readonly locale: Locale;
}): HistoryChangesTableModel | null {
	const kindEntry = params.placeDetail.kinds.find((k) => k.kind === params.activeKind) ?? params.placeDetail.kinds[0];
	if (!kindEntry) return null;
	return buildChangesTableModel({
		contestSeries: kindEntry.series.filter((s) => s.contest === params.activeContest),
		rawTimeline: kindEntry.turnout.points.map((pt) => ({
			slug: pt.election,
			date: pt.date,
			year: isoYear(pt.date),
		})),
		activeContest: params.activeContest,
		kind: kindEntry.kind,
		catalogue: params.catalogue,
		detailsBySlug: params.detailsBySlug,
		placeSlug: params.placeDetail.slug,
		locale: params.locale,
	});
}
