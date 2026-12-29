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
	PartySeries,
	PlaceDetail,
	Text,
} from "./api/client.ts";
import { csvDataHref, serializeCsv } from "./csv.ts";
import { formatPoints, formatSignedCount, isoYear } from "./format.ts";
import { electionPath, KIND_SLUGS } from "./pages.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";
import { pointsWithContest } from "./routes.ts";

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
	const dateBySlug = new Map(rawTimeline.map((e) => [e.slug, e.date]));
	const partyMap = indexParties(catalogue.parties);
	const labels = timelineColumnLabels(rawTimeline, locale);
	const timeline = rawTimeline.map((item, idx) => ({ ...item, label: labels[idx] }));
	const seriesPointByPartyAndSlug = new Map(
		contestSeries.map((s) => [s.party.key, new Map(s.points.map((pt) => [pt.election, pt]))]),
	);

	const optsFor = (slug: string): readonly OptionResult[] => {
		const detail = detailsBySlug?.get(slug);
		if (!detail) return [];
		const contests = placeSlug ? (detail.places.find((p) => p.slug === placeSlug)?.contests ?? []) : detail.result;
		return contests.find((c) => c.kind === activeContest)?.options ?? [];
	};
	const optionsBySlug = new Map<string, ReadonlyMap<string, OptionResult>>();
	for (const el of timeline) {
		const map = new Map<string, OptionResult>();
		for (const opt of optsFor(el.slug)) {
			if (opt.party_key && !map.has(opt.party_key)) map.set(opt.party_key, opt);
		}
		optionsBySlug.set(el.slug, map);
	}
	const comparisonFor = (partyKey: string, slug: string) => {
		const pt = seriesPointByPartyAndSlug.get(partyKey)?.get(slug);
		const opt = optionsBySlug.get(slug)?.get(partyKey);
		const stood =
			(pt !== undefined && (pt.share_percent !== null || pt.votes !== null)) ||
			(opt !== undefined && (opt.share_percent !== null || opt.votes !== null));
		return { stood, comp: pt?.comparison ?? opt?.comparison ?? null };
	};
	const firstHasComp = contestSeries.some((s) => {
		const { comp } = comparisonFor(s.party.key, timeline[0].slug);
		return Boolean(comp && (comp.points !== null || comp.votes !== null));
	});
	const targetTimeline = firstHasComp ? timeline : timeline.slice(1);
	if (targetTimeline.length === 0) return null;

	const firstAppearanceByParty = new Map<string, number>();
	for (const [tIdx, el] of timeline.entries()) {
		for (const s of contestSeries) {
			if (!firstAppearanceByParty.has(s.party.key) && comparisonFor(s.party.key, el.slug).stood) {
				firstAppearanceByParty.set(s.party.key, tIdx);
			}
		}
	}
	const timelineIdxBySlug = new Map(timeline.map((e, idx) => [e.slug, idx]));

	let anyNumeric = false;
	const stoodCountBySlug = new Map<string, number>();
	const columns: HistoryChangesColumn[] = targetTimeline.map((item) => {
		const stoodSet = new Set<string>();
		let comparedWithYear: string | null = null;
		for (const s of contestSeries) {
			const { stood, comp } = comparisonFor(s.party.key, item.slug);
			if (stood) stoodSet.add(s.party.key);
			if (comp && (comp.points !== null || comp.votes !== null)) {
				anyNumeric = true;
				if (!comparedWithYear && comp.with) {
					const withRef = electionBySlug.get(comp.with);
					const withDate = withRef?.date ?? dateBySlug.get(comp.with);
					comparedWithYear = withDate ? isoYear(withDate) : comp.with;
				}
			}
		}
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
			const { stood, comp } = comparisonFor(s.party.key, col.slug);
			if (!stood || !comp) {
				return {
					pointsText: t.charts.readoutNoChange,
					votesText: t.charts.readoutNoChange,
					statusWord: null,
					reasonText: null,
					rawPoints: null,
					rawVotes: null,
				};
			}
			const hasVal = comp.points !== null || comp.votes !== null;
			const reasonText = comp.reason ? comp.reason[locale] : null;
			if (!hasVal && reasonText) {
				recordReason(col.slug, col.label, s.party.short_name, reasonText);
			}
			const elIdx = timelineIdxBySlug.get(col.slug) ?? 0;
			const firstIdx = firstAppearanceByParty.get(s.party.key);
			const appearedEarlier = firstIdx !== undefined && firstIdx < elIdx;
			const statusWord = !hasVal
				? isNewPartyReason(comp.reason)
					? appearedEarlier
						? t.charts.glSlotReturned
						: t.charts.glSlotNew
					: t.charts.glSlotNotStated
				: null;
			return {
				pointsText: formatPoints(comp.points, locale),
				votesText: formatSignedCount(comp.votes, locale),
				statusWord,
				reasonText,
				rawPoints: comp.points,
				rawVotes: comp.votes,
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
		rawTimeline: pointsWithContest(params.history.turnout.points, params.history.series, params.activeContest).map(
			(pt) => ({
				slug: pt.election,
				date: pt.date,
				year: isoYear(pt.date),
			}),
		),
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
		rawTimeline: pointsWithContest(kindEntry.turnout.points, kindEntry.series, params.activeContest).map((pt) => ({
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
