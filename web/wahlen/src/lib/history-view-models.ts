// Pure view-model shapers for Over the years (/verlauf/<kind>/),
// Turnout (/wahlbeteiligung/), and Start's compact turnout summary.
// Zero arithmetic: every figure, basis, break reason, and ordering comes
// straight from the validated read-API answers.

import type { FoldedTableRow } from "../components/LineChart.svelte";
import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	Basis,
	Catalogue,
	ElectionDetail,
	ElectionKind,
	History,
	PartySeries,
	TurnoutHistory,
	TurnoutSeries,
} from "./api/client.ts";
import type { ChartSeriesInput } from "./chart-layout.ts";
import { csvDataHref, serializeCsv } from "./csv.ts";
import { hasSummedValidVotes } from "./election-notes.ts";
import { formatCount, formatGapPeriod, formatIsoDate, formatPercent, formatSharePercent, isoYear } from "./format.ts";
import { distinctSeriesContests, electionPath, isReferendumKind, KIND_SLUGS } from "./pages.ts";
import { indexParties, resolveKindColourClass, resolvePartyColourClass } from "./party-colours.ts";
import { buildFoldedSeriesTable, partySeriesToChartInput } from "./places-view-models.ts";
import { buildWideSeriesCsvHref, resolveSeriesBases, timelineColumnLabels } from "./series-tables.ts";
import { gapMissingLabel } from "./view-models.ts";

export interface HistoryElectionColumn {
	readonly slug: string;
	readonly date: string;
	readonly year: string;
	readonly label: string;
	readonly title: string;
	readonly href: string | null;
	readonly basis: Basis;
	readonly basisLabel: string;
}

export interface HistoryTableCell {
	readonly shareText: string;
	readonly votesText: string;
	readonly rawShare: number | null;
	readonly rawVotes: number | null;
	readonly basisLabel: string | null;
}

export interface HistoryTableRow {
	readonly id: string;
	readonly partyKey: string;
	readonly shortName: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly folded: boolean;
	readonly cells: readonly HistoryTableCell[];
}

export interface HistoryGapItem {
	readonly kindLabel: string;
	readonly missingLabel: string;
	readonly period: string;
	readonly note: string;
}

export interface HistoryViewModel {
	readonly kind: ElectionKind;
	readonly contest: PartySeries["contest"];
	readonly availableContests: readonly PartySeries["contest"][];
	readonly timelineDates: readonly string[];
	readonly basisLabel: string;
	readonly hasMixedBases: boolean;
	readonly unfoldedSeries: readonly ChartSeriesInput[];
	readonly foldedSeries: readonly ChartSeriesInput[];
	readonly foldedTableColumns: readonly string[];
	readonly foldedTableColumnBases: readonly string[];
	readonly foldedTableRows: readonly FoldedTableRow[];
	readonly columns: readonly HistoryElectionColumn[];
	readonly rows: readonly HistoryTableRow[];
	readonly gaps: readonly HistoryGapItem[];
	readonly csvHref: string;
	readonly csvFileName: string;
}

export interface TurnoutTableRow {
	readonly slug: string;
	readonly href: string | null;
	readonly title: string;
	readonly date: string;
	readonly dateLabel: string;
	readonly year: string;
	readonly kind: ElectionKind;
	readonly kindLabel: string;
	readonly colourClass: string;
	readonly basis: Basis;
	readonly basisLabel: string;
	readonly entitledText: string;
	readonly votersText: string;
	readonly turnoutPercentText: string;
	readonly withCardPercentText: string;
	readonly withCardCountText: string;
	readonly validText: string;
	readonly validDerived: boolean;
	readonly invalidText: string;
	readonly rawEntitled: number | null;
	readonly rawVoters: number | null;
	readonly rawTurnoutPercent: number | null;
	readonly rawWithCardPercent: number | null;
	readonly rawWithCard: number | null;
	readonly rawValid: number | null;
	readonly rawInvalid: number | null;
}

export interface TurnoutViewModel {
	readonly timelineDates: readonly string[];
	readonly turnoutSeries: readonly ChartSeriesInput[];
	readonly postalSeries: readonly ChartSeriesInput[];
	readonly kindsWithoutOverallLabels: readonly string[];
	readonly omittedTurnoutNotes: readonly string[];
	readonly rows: readonly TurnoutTableRow[];
	readonly csvHref: string;
	readonly csvFileName: string;
}

export interface HomeTurnoutItem {
	readonly kind: ElectionKind;
	readonly colourClass: string;
	readonly text: string;
}

export interface HomeTurnoutSummary {
	readonly earliestYear: string | null;
	readonly timelineDates: readonly string[];
	readonly series: readonly ChartSeriesInput[];
	readonly lastValues: readonly HomeTurnoutItem[];
}

function summarizeBasis(bases: ReadonlySet<Basis>, locale: Locale): { basisLabel: string; hasMixedBases: boolean } {
	const t = copy[locale];
	if (bases.size === 0) {
		return { basisLabel: "", hasMixedBases: false };
	}
	if (bases.size === 1) {
		const [only] = bases;
		return { basisLabel: t.basis[only], hasMixedBases: false };
	}
	return { basisLabel: t.election.mixedBasisLabel, hasMixedBases: bases.size > 1 };
}

/** Build the complete view model for /verlauf/<kind>/ (chart, full table, gaps, CSV). */
export function buildHistoryViewModel(
	history: History,
	requestedContest: PartySeries["contest"] | undefined,
	catalogue: Catalogue,
	locale: Locale,
): HistoryViewModel {
	const t = copy[locale];
	const availableContests = distinctSeriesContests(history.series);
	const activeContest =
		requestedContest && availableContests.includes(requestedContest)
			? requestedContest
			: (availableContests[0] ?? "single");

	const contestSeries = history.series.filter((s) => s.contest === activeContest);
	const electionBySlug = new Map(catalogue.elections.map((e) => [e.slug, e]));
	const partyMap = indexParties(catalogue.parties);

	const rawColumns = history.turnout.points.map((pt) => {
		const ref = electionBySlug.get(pt.election);
		return {
			slug: pt.election,
			date: pt.date,
			year: isoYear(pt.date),
			title: ref ? ref.title[locale] : pt.election,
			href: ref ? electionPath(locale, ref.slug) : null,
			basis: pt.turnout.basis,
			basisLabel: t.basisShort[pt.turnout.basis],
		};
	});
	const colLabels = timelineColumnLabels(rawColumns, locale);
	const columns: HistoryElectionColumn[] = rawColumns.map((col, idx) => ({ ...col, label: colLabels[idx] }));
	const timelineDates = columns.map((c) => c.date);

	const bases = new Set<Basis>();
	for (const s of contestSeries) {
		for (const pt of s.points) bases.add(pt.basis);
	}
	if (bases.size === 0) {
		for (const col of columns) bases.add(col.basis);
	}
	const { basisLabel, hasMixedBases } = summarizeBasis(bases, locale);
	const basisSummary = resolveSeriesBases(columns, contestSeries, locale);

	const unfoldedRaw = contestSeries.filter((s) => !s.folded);
	const foldedRaw = contestSeries.filter((s) => s.folded);
	const unfoldedSeries = partySeriesToChartInput(unfoldedRaw, catalogue.parties, locale);
	const foldedSeries = partySeriesToChartInput(foldedRaw, catalogue.parties, locale);
	const foldedTable = buildFoldedSeriesTable(foldedRaw, columns, catalogue.parties, locale);

	const rows: HistoryTableRow[] = contestSeries.map((s) => {
		const bySlug = new Map(s.points.map((pt) => [pt.election, pt]));
		return {
			id: `${s.contest}:${s.party.key}`,
			partyKey: s.party.key,
			shortName: s.party.short_name,
			fullName: s.party.name,
			colourClass: resolvePartyColourClass(s.party.key, partyMap),
			folded: s.folded,
			cells: columns.map((col) => {
				const pt = bySlug.get(col.slug);
				return {
					shareText: formatSharePercent(pt?.share_percent, pt?.votes, locale),
					votesText: formatCount(pt?.votes, locale),
					rawShare: pt?.share_percent ?? null,
					rawVotes: pt?.votes ?? null,
					basisLabel: pt ? t.basisShort[pt.basis] : null,
				};
			}),
		};
	});

	const csvHref = buildWideSeriesCsvHref({
		prefixHeaders: [t.history.colParty, t.election.csvColPartyKey],
		timeline: columns,
		basisSummary,
		rows: rows.map((r) => ({ prefixValues: [r.fullName, r.partyKey], cells: r.cells })),
		locale,
	});
	const kindSlug = KIND_SLUGS[history.kind][locale];
	const contestSuffix = activeContest === "single" ? "" : `-${activeContest}`;
	const csvFileName =
		locale === "de" ? `verlauf-${kindSlug}${contestSuffix}.csv` : `history-${kindSlug}${contestSuffix}.csv`;

	const gaps: HistoryGapItem[] = history.gaps.map((g) => ({
		kindLabel: t.kinds[g.kind],
		missingLabel: gapMissingLabel(g.kind, g.missing, locale),
		period: formatGapPeriod(g.from, g.to, locale),
		note: g.note[locale],
	}));

	return {
		kind: history.kind,
		contest: activeContest,
		availableContests,
		timelineDates,
		basisLabel,
		hasMixedBases: hasMixedBases || basisSummary.hasMixedBases,
		unfoldedSeries,
		foldedSeries,
		foldedTableColumns: foldedTable.columns,
		foldedTableColumnBases: basisSummary.hasMixedBases ? basisSummary.columnBases : [],
		foldedTableRows: foldedTable.rows,
		columns,
		rows,
		gaps,
		csvHref,
		csvFileName,
	};
}

function collectTurnoutTimelineDates(seriesList: readonly TurnoutSeries[]): string[] {
	const seen = new Set<string>();
	const out: string[] = [];
	for (const s of seriesList) {
		for (const pt of s.points) {
			if (!seen.has(pt.date)) {
				seen.add(pt.date);
				out.push(pt.date);
			}
		}
	}
	return out;
}

function buildTurnoutChartSeries(
	seriesList: readonly TurnoutSeries[],
	mode: "turnout" | "postal",
	locale: Locale,
): {
	active: ChartSeriesInput[];
	omittedKinds: { kind: ElectionKind; withoutPostal: boolean; unknownBasis: boolean }[];
} {
	const t = copy[locale];
	const active: ChartSeriesInput[] = [];
	const omittedKinds: { kind: ElectionKind; withoutPostal: boolean; unknownBasis: boolean }[] = [];

	for (const s of seriesList) {
		const pts = s.points.map((pt) => {
			const val = mode === "turnout" ? pt.turnout.turnout_percent : pt.turnout.with_card_percent;
			return {
				election: pt.election,
				date: pt.date,
				value: val,
				valueText: formatPercent(val, locale),
				joined: pt.joined,
				breakReason: pt.break_reason ? pt.break_reason[locale] : null,
			};
		});
		const hasAny = pts.some((pt) => pt.value !== null);
		if (!hasAny) {
			const withoutPostal = s.points.length > 0 && s.points.every((pt) => pt.turnout.basis === "without_postal");
			const unknownBasis = s.points.length > 0 && s.points.every((pt) => pt.turnout.basis === "unknown");
			omittedKinds.push({ kind: s.kind, withoutPostal, unknownBasis });
			continue;
		}
		active.push({
			id: `${mode}:${s.kind}`,
			label: t.kindsShort[s.kind],
			fullName: t.kinds[s.kind],
			colourClass: resolveKindColourClass(s.kind),
			points: pts,
		});
	}

	return { active, omittedKinds };
}

/** Build the complete view model for /wahlbeteiligung/ (turnout chart, postal chart, table, CSV). */
export function buildTurnoutViewModel(
	turnoutHistory: TurnoutHistory,
	catalogue: Catalogue,
	locale: Locale,
	detailsBySlug?: ReadonlyMap<string, ElectionDetail>,
): TurnoutViewModel {
	const t = copy[locale];
	const electionSeries = turnoutHistory.series.filter((s) => !isReferendumKind(s.kind));
	const timelineDates = collectTurnoutTimelineDates(electionSeries);
	const turnoutBuilt = buildTurnoutChartSeries(electionSeries, "turnout", locale);
	const postalBuilt = buildTurnoutChartSeries(electionSeries, "postal", locale);

	const pointBySlug = new Map<string, { kind: ElectionKind; point: TurnoutSeries["points"][number] }>();
	for (const s of electionSeries) {
		for (const pt of s.points) {
			pointBySlug.set(pt.election, { kind: s.kind, point: pt });
		}
	}

	const toRow = (kind: ElectionKind, pt: TurnoutSeries["points"][number]): TurnoutTableRow => {
		const ref = catalogue.elections.find((e) => e.slug === pt.election);
		const detail = detailsBySlug?.get(pt.election);
		const to = pt.turnout;
		const validDerived = Boolean(detail && to.valid !== null && hasSummedValidVotes(detail));
		return {
			slug: pt.election,
			href: ref ? electionPath(locale, ref.slug) : null,
			title: ref ? ref.title[locale] : pt.election,
			date: pt.date,
			dateLabel: formatIsoDate(pt.date, locale),
			year: isoYear(pt.date),
			kind,
			kindLabel: t.kindsShort[kind],
			colourClass: resolveKindColourClass(kind),
			basis: to.basis,
			basisLabel: t.basisShort[to.basis],
			entitledText: formatCount(to.entitled, locale),
			votersText: formatCount(to.voters, locale),
			turnoutPercentText: formatPercent(to.turnout_percent, locale),
			withCardPercentText: formatPercent(to.with_card_percent, locale),
			withCardCountText: formatCount(to.with_card, locale),
			validText: formatCount(to.valid, locale),
			validDerived,
			invalidText: formatCount(to.invalid, locale),
			rawEntitled: to.entitled,
			rawVoters: to.voters,
			rawTurnoutPercent: to.turnout_percent,
			rawWithCardPercent: to.with_card_percent,
			rawWithCard: to.with_card,
			rawValid: to.valid,
			rawInvalid: to.invalid,
		};
	};

	const rows: TurnoutTableRow[] = [];
	const seenSlugs = new Set<string>();
	for (const ref of catalogue.elections) {
		const hit = pointBySlug.get(ref.slug);
		if (!hit) continue;
		seenSlugs.add(ref.slug);
		rows.push(toRow(hit.kind, hit.point));
	}
	for (const s of electionSeries) {
		for (const pt of s.points.slice().reverse()) {
			if (seenSlugs.has(pt.election)) continue;
			seenSlugs.add(pt.election);
			rows.push(toRow(s.kind, pt));
		}
	}

	const csvHeaders = [
		t.turnout.colElection,
		t.turnout.colDate,
		t.turnout.colKind,
		t.turnout.colBasis,
		t.turnout.colEntitled,
		t.turnout.colVoters,
		`${t.turnout.colTurnout} (%)`,
		`${t.turnout.colWithCard} (%)`,
		t.turnout.colWithCard,
		t.turnout.colValid,
		t.turnout.colValidNote,
		t.turnout.colInvalid,
	];
	const csvRows = rows.map((r) => [
		r.title,
		r.date,
		r.kindLabel,
		r.basisLabel,
		r.rawEntitled,
		r.rawVoters,
		r.rawTurnoutPercent,
		r.rawWithCardPercent,
		r.rawWithCard,
		r.rawValid,
		r.validDerived ? t.election.validAddedUpNote : "",
		r.rawInvalid,
	]);

	const withoutPostalLabels = turnoutBuilt.omittedKinds.filter((k) => k.withoutPostal).map((k) => t.kinds[k.kind]);
	const unknownBasisLabels = turnoutBuilt.omittedKinds
		.filter((k) => !k.withoutPostal && k.unknownBasis)
		.map((k) => t.kinds[k.kind]);
	const otherOmittedLabels = turnoutBuilt.omittedKinds
		.filter((k) => !k.withoutPostal && !k.unknownBasis)
		.map((k) => t.kinds[k.kind]);
	const omittedTurnoutNotes: string[] = [];
	if (withoutPostalLabels.length > 0) {
		omittedTurnoutNotes.push(fill(t.turnout.withoutOverallNote, { kinds: withoutPostalLabels.join(", ") }));
	}
	if (unknownBasisLabels.length > 0) {
		omittedTurnoutNotes.push(fill(t.turnout.withheldUnknownBasisNote, { kinds: unknownBasisLabels.join(", ") }));
	}
	if (otherOmittedLabels.length > 0) {
		omittedTurnoutNotes.push(fill(t.turnout.withoutTurnoutNote, { kinds: otherOmittedLabels.join(", ") }));
	}

	return {
		timelineDates,
		turnoutSeries: turnoutBuilt.active,
		postalSeries: postalBuilt.active,
		kindsWithoutOverallLabels: turnoutBuilt.omittedKinds.map((k) => t.kinds[k.kind]),
		omittedTurnoutNotes,
		rows,
		csvHref: csvDataHref(serializeCsv({ headers: csvHeaders, rows: csvRows })),
		csvFileName: locale === "de" ? "wahlbeteiligung.csv" : "turnout.csv",
	};
}

/** Build the compact turnout preview and latest text values for Start (/). */
export function buildHomeTurnoutSummary(turnoutHistory: TurnoutHistory, locale: Locale): HomeTurnoutSummary {
	const t = copy[locale];
	const electionSeries = turnoutHistory.series.filter((s) => !isReferendumKind(s.kind));
	const timelineDates = collectTurnoutTimelineDates(electionSeries);
	const { active } = buildTurnoutChartSeries(electionSeries, "turnout", locale);

	let earliestDate: string | null = null;
	for (const s of electionSeries) {
		for (const pt of s.points) {
			if (pt.turnout.turnout_percent !== null && (earliestDate === null || pt.date < earliestDate)) {
				earliestDate = pt.date;
			}
		}
	}

	const lastValues: HomeTurnoutItem[] = [];
	for (const s of electionSeries) {
		const latest = s.points.at(-1);
		if (!latest) continue;
		const to = latest.turnout;
		const kind = t.kindsShort[s.kind];
		const year = isoYear(latest.date);
		const text =
			to.turnout_percent !== null && to.voters !== null && to.entitled !== null
				? fill(t.home.turnoutLastWithPercent, {
						kind,
						year,
						percent: formatPercent(to.turnout_percent, locale),
						voters: formatCount(to.voters, locale),
						entitled: formatCount(to.entitled, locale),
					})
				: fill(t.home.turnoutLastWithoutOverall, {
						kind,
						year,
						voters: formatCount(to.voters, locale),
						basis: t.basisShort[to.basis],
					});
		lastValues.push({
			kind: s.kind,
			colourClass: resolveKindColourClass(s.kind),
			text,
		});
	}

	return {
		earliestYear: earliestDate ? isoYear(earliestDate) : null,
		timelineDates,
		series: active,
		lastValues,
	};
}
