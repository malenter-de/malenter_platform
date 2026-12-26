// Pure view-model shapers for Places (/orte/) and One Place (/ort/<key>/).
// Zero arithmetic: every share, vote count, turnout percentage, break reason,
// and ordering comes straight from the validated read-API answers.

import type { FoldedTableRow } from "../components/LineChart.svelte";
import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	Basis,
	Catalogue,
	ElectionDetail,
	ElectionKind,
	Party,
	PartySeries,
	PlaceDetail,
	PlaceList,
	PlaceMembership,
	TurnoutHistory,
} from "./api/client.ts";
import type { ChartSeriesInput } from "./chart-layout.ts";
import {
	formatCount,
	formatIsoDate,
	formatPercent,
	formatSharePercent,
	isoYear,
	readableUnitNumber,
} from "./format.ts";
import { distinctSeriesContests, electionContestPath, electionPath, placePath } from "./pages.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";
import {
	buildCompareTableRows,
	buildWideSeriesCsvHref,
	type CompareTableRow,
	resolveSeriesBases,
	type TimelineElectionInfo,
	timelineColumnLabels,
} from "./series-tables.ts";
import type { StrongestEntry } from "./view-models.ts";

export type { CompareTableRow } from "./series-tables.ts";

export interface PlaceOverviewCard {
	readonly slug: string;
	readonly name: string;
	readonly href: string;
	readonly entitledText: string;
	readonly entitledInTitle: string;
	readonly entitledInYear: string;
	readonly districtsText: string;
	readonly electionsCount: number;
	readonly electionsCountText: string;
	readonly hasBreak: boolean;
}

export interface UnresolvedPlaceElection {
	readonly slug: string;
	readonly title: string;
	readonly dateLabel: string;
	readonly href: string | null;
	readonly reason: string;
}

export interface PlacesOverviewModel {
	readonly places: readonly PlaceOverviewCard[];
	readonly unresolved: readonly UnresolvedPlaceElection[];
}

export interface PairedComparisonModel {
	readonly partyKey: string;
	readonly partyShortName: string;
	readonly partyFullName: string;
	readonly colourClass: string;
	readonly series: readonly ChartSeriesInput[];
	readonly ariaLabel: string;
}

export interface PlaceSeriesModel {
	readonly kind: ElectionKind;
	readonly contest: PartySeries["contest"];
	readonly availableContests: readonly PartySeries["contest"][];
	readonly timelineDates: readonly string[];
	readonly basisLabel: string;
	readonly compareBasisLabel: string;
	readonly hasMixedBases: boolean;
	readonly usesBallotBox: boolean;
	readonly unfoldedSeries: readonly ChartSeriesInput[];
	readonly foldedSeries: readonly ChartSeriesInput[];
	readonly foldedTableColumns: readonly string[];
	readonly foldedTableColumnBases: readonly string[];
	readonly foldedTableRows: readonly FoldedTableRow[];
	readonly pairedComparisons: readonly PairedComparisonModel[];
	readonly compareTableColumns: readonly string[];
	readonly compareTableColumnBases: readonly string[];
	readonly compareTableRows: readonly CompareTableRow[];
	readonly compareCsvHref: string;
	readonly compareCsvFileName: string;
	readonly csvHref: string;
	readonly csvFileName: string;
}

export interface PlaceElectionRow {
	readonly slug: string;
	readonly href: string;
	readonly year: string;
	readonly dateLabel: string;
	readonly title: string;
	readonly kind: ElectionKind;
	readonly kindLabel: string;
	readonly contestLabel: string | null;
	readonly basis: Basis;
	readonly basisLabel: string;
	readonly primaryPercentText: string;
	readonly votersOfEntitledText: string | null;
	readonly withCardPercentText: string;
	readonly withCardCountText: string | null;
	readonly strongest: readonly StrongestEntry[];
}

export interface PlaceMembershipRow {
	readonly electionSlug: string;
	readonly electionHref: string | null;
	readonly electionTitle: string;
	readonly lastElectionSlug: string | null;
	readonly lastElectionHref: string | null;
	readonly lastElectionTitle: string | null;
	readonly year: string;
	readonly districtsText: string;
	readonly comparable: boolean;
	readonly breakReason: string | null;
	readonly evidence: string;
}

export function formatDistrictNumbers(unitNumbers: readonly string[], locale: Locale): string {
	const t = copy[locale].places;
	const readable = unitNumbers.map(readableUnitNumber).join(", ");
	const template = (unitNumbers.length === 1 ? t.districtSingular : t.districtPlural).replace(
		" {numbers}",
		"\u00A0{numbers}",
	);
	return fill(template, { numbers: readable });
}

function findLatestMembership(membership: readonly PlaceMembership[], entitledIn: string): PlaceMembership | undefined {
	return membership.find((m) => m.election === entitledIn) ?? membership.at(-1);
}

/** Build the /orte/ overview strictly preserving the order of listPlaces.places. */
export function buildPlacesOverview(placeList: PlaceList, catalogue: Catalogue, locale: Locale): PlacesOverviewModel {
	const t = copy[locale];
	const electionBySlug = new Map(catalogue.elections.map((ref) => [ref.slug, ref]));
	const places: PlaceOverviewCard[] = placeList.places.map((p) => {
		const ref = electionBySlug.get(p.entitled_in);
		const latestMem = findLatestMembership(p.membership, p.entitled_in);
		const electionsCount = p.membership.length;
		return {
			slug: p.slug,
			name: p.name,
			href: placePath(locale, p.slug),
			entitledText: formatCount(p.entitled, locale),
			entitledInTitle: ref ? ref.title[locale] : p.entitled_in,
			entitledInYear: ref ? isoYear(ref.date) : "",
			districtsText: latestMem ? formatDistrictNumbers(latestMem.unit_numbers, locale) : "",
			electionsCount,
			electionsCountText:
				electionsCount === 1
					? t.places.electionsCountSingular
					: fill(t.places.electionsCount, { count: electionsCount }),
			hasBreak: p.membership.some((m) => !m.comparable),
		};
	});

	const unresolved: UnresolvedPlaceElection[] = placeList.unresolved.map((u) => {
		const ref = electionBySlug.get(u.election);
		return {
			slug: u.election,
			title: ref ? ref.title[locale] : u.election,
			dateLabel: ref ? formatIsoDate(ref.date, locale) : "",
			href: ref ? electionPath(locale, ref.slug) : null,
			reason: u.reason[locale],
		};
	});

	return { places, unresolved };
}

/** Convert a PartySeries[] slice into LineChart ChartSeriesInput[] without arithmetic. */
export function partySeriesToChartInput(
	seriesList: readonly PartySeries[],
	parties: readonly Party[],
	locale: Locale,
): ChartSeriesInput[] {
	const partyMap = indexParties(parties);
	return seriesList.map((s) => ({
		id: `${s.contest}:${s.party.key}`,
		label: s.party.short_name,
		fullName: s.party.name,
		colourClass: resolvePartyColourClass(s.party.key, partyMap),
		points: s.points.map((pt) => ({
			election: pt.election,
			date: pt.date,
			value: pt.share_percent,
			valueText: formatSharePercent(pt.share_percent, pt.votes, locale),
			joined: pt.joined,
			breakReason: pt.break_reason ? pt.break_reason[locale] : null,
		})),
	}));
}

function summarizeSeriesBasis(
	seriesList: readonly PartySeries[],
	fallbackBases: readonly Basis[],
	locale: Locale,
): {
	basisLabel: string;
	compareBasisLabel: string;
	usesBallotBox: boolean;
} {
	const t = copy[locale];
	const bases = new Set<Basis>();
	for (const s of seriesList) {
		for (const pt of s.points) bases.add(pt.basis);
	}
	if (bases.size === 0) {
		for (const b of fallbackBases) bases.add(b);
	}
	if (bases.size === 0) {
		return { basisLabel: "", compareBasisLabel: "", usesBallotBox: false };
	}
	if (bases.size === 1) {
		const [only] = bases;
		return {
			basisLabel: t.basis[only],
			compareBasisLabel: fill(t.place.compareBasisBoth, { basis: t.basisShort[only] }),
			usesBallotBox: only === "ballot_box",
		};
	}
	return {
		basisLabel: t.election.mixedBasisLabel,
		compareBasisLabel: t.election.mixedBasisLabel,
		usesBallotBox: bases.has("ballot_box"),
	};
}

/** Build a compact folded-parties table aligned to the kind's election columns. */
export function buildFoldedSeriesTable(
	foldedList: readonly PartySeries[],
	electionsInOrder: readonly { readonly slug: string; readonly year: string; readonly label?: string }[],
	parties: readonly Party[],
	locale: Locale,
): { columns: string[]; rows: FoldedTableRow[] } {
	const partyMap = indexParties(parties);
	const columns = electionsInOrder.map((e) => e.label ?? e.year);
	const rows: FoldedTableRow[] = foldedList.map((s) => {
		const ptBySlug = new Map(s.points.map((pt) => [pt.election, pt]));
		return {
			id: `${s.contest}:${s.party.key}`,
			label: s.party.short_name,
			fullName: s.party.name,
			colourClass: resolvePartyColourClass(s.party.key, partyMap),
			cells: electionsInOrder.map((e) => {
				const pt = ptBySlug.get(e.slug);
				return {
					shareText: formatSharePercent(pt?.share_percent, pt?.votes, locale),
					votesText: formatCount(pt?.votes, locale),
				};
			}),
		};
	});
	return { columns, rows };
}

/** Build the place's active kind/contest time-series charts, paired comparisons, and CSV. */
export function buildPlaceSeriesModel(
	placeDetail: PlaceDetail,
	activeKind: ElectionKind,
	requestedContest: PartySeries["contest"] | undefined,
	parties: readonly Party[],
	locale: Locale,
): PlaceSeriesModel | null {
	const kindEntry = placeDetail.kinds.find((k) => k.kind === activeKind) ?? placeDetail.kinds[0];
	if (!kindEntry) return null;

	const t = copy[locale];
	const availableContests = distinctSeriesContests(kindEntry.series);
	const activeContest =
		requestedContest && availableContests.includes(requestedContest)
			? requestedContest
			: (availableContests[0] ?? "single");

	const contestSeries = kindEntry.series.filter((s) => s.contest === activeContest);
	const contestMuniSeries = kindEntry.municipality_series.filter((s) => s.contest === activeContest);
	const muniByPartyKey = new Map(contestMuniSeries.map((s) => [s.party.key, s]));
	const partyMap = indexParties(parties);

	const rawTimeline = kindEntry.turnout.points.map((pt) => ({
		slug: pt.election,
		date: pt.date,
		year: isoYear(pt.date),
		basis: pt.turnout.basis,
	}));
	const labels = timelineColumnLabels(rawTimeline, locale);
	const timelineElections: TimelineElectionInfo[] = rawTimeline.map((item, idx) => ({
		...item,
		label: labels[idx],
	}));
	const timelineDates = timelineElections.map((e) => e.date);

	const unfoldedRaw = contestSeries.filter((s) => !s.folded);
	const foldedRaw = contestSeries.filter((s) => s.folded);

	const unfoldedSeries = partySeriesToChartInput(unfoldedRaw, parties, locale);
	const foldedSeries = partySeriesToChartInput(foldedRaw, parties, locale);
	const foldedTable = buildFoldedSeriesTable(foldedRaw, timelineElections, parties, locale);

	const { basisLabel, compareBasisLabel, usesBallotBox } = summarizeSeriesBasis(
		contestSeries,
		timelineElections.map((e) => e.basis),
		locale,
	);
	const placeBasisSummary = resolveSeriesBases(timelineElections, contestSeries, locale);
	const compareBasisSummary = resolveSeriesBases(timelineElections, [...contestSeries, ...contestMuniSeries], locale);

	const pairedComparisons: PairedComparisonModel[] = unfoldedRaw.map((placeSeries) => {
		const colourClass = resolvePartyColourClass(placeSeries.party.key, partyMap);
		const muniSeries = muniByPartyKey.get(placeSeries.party.key);
		const lines: ChartSeriesInput[] = [
			{
				id: `place:${placeSeries.party.key}`,
				label: placeDetail.name,
				fullName: placeDetail.name,
				colourClass,
				styleIndex: 0,
				points: placeSeries.points.map((pt) => ({
					election: pt.election,
					date: pt.date,
					value: pt.share_percent,
					valueText: formatSharePercent(pt.share_percent, pt.votes, locale),
					joined: pt.joined,
					breakReason: pt.break_reason ? pt.break_reason[locale] : null,
				})),
			},
		];
		if (muniSeries) {
			lines.push({
				id: `muni:${muniSeries.party.key}`,
				label: placeDetail.area.name,
				fullName: placeDetail.area.name,
				colourClass: "compare-municipality",
				styleIndex: 1,
				points: muniSeries.points.map((pt) => ({
					election: pt.election,
					date: pt.date,
					value: pt.share_percent,
					valueText: formatSharePercent(pt.share_percent, pt.votes, locale),
					joined: pt.joined,
					breakReason: pt.break_reason ? pt.break_reason[locale] : null,
				})),
			});
		}
		return {
			partyKey: placeSeries.party.key,
			partyShortName: placeSeries.party.short_name,
			partyFullName: placeSeries.party.name,
			colourClass,
			series: lines,
			ariaLabel: fill(t.place.compareAria, {
				party: placeSeries.party.short_name,
				place: placeDetail.name,
				municipality: placeDetail.area.name,
			}),
		};
	});

	const compareTableRows = buildCompareTableRows({
		orderedPlaceSeries: [...unfoldedRaw, ...foldedRaw],
		muniByPartyKey,
		timeline: timelineElections,
		parties,
		placeName: placeDetail.name,
		municipalityName: placeDetail.area.name,
		locale,
	});

	const compareCsvHref = buildWideSeriesCsvHref({
		prefixHeaders: [t.history.colParty, t.election.csvColPartyKey, t.place.compareColLevel],
		timeline: timelineElections,
		basisSummary: compareBasisSummary,
		rows: compareTableRows.map((r) => ({
			prefixValues: [r.partyFullName, r.partyKey, r.levelLabel],
			cells: r.cells,
		})),
		locale,
	});

	const placeCsvHref = buildWideSeriesCsvHref({
		prefixHeaders: [t.history.colParty, t.election.csvColPartyKey],
		timeline: timelineElections,
		basisSummary: placeBasisSummary,
		rows: contestSeries.map((s) => {
			const bySlug = new Map(s.points.map((pt) => [pt.election, pt]));
			return {
				prefixValues: [s.party.name, s.party.key],
				cells: timelineElections.map((e) => {
					const pt = bySlug.get(e.slug);
					return {
						rawShare: pt?.share_percent ?? null,
						rawVotes: pt?.votes ?? null,
						basisLabel: pt ? t.basisShort[pt.basis] : null,
					};
				}),
			};
		}),
		locale,
	});

	const contestSuffix = activeContest === "single" ? "" : `-${activeContest}`;
	const csvFileName =
		locale === "de"
			? `ort-${placeDetail.slug}-${kindEntry.kind}${contestSuffix}.csv`
			: `place-${placeDetail.slug}-${kindEntry.kind}${contestSuffix}.csv`;
	const compareCsvFileName =
		locale === "de"
			? `vergleich-${placeDetail.slug}-${kindEntry.kind}${contestSuffix}.csv`
			: `comparison-${placeDetail.slug}-${kindEntry.kind}${contestSuffix}.csv`;

	return {
		kind: kindEntry.kind,
		contest: activeContest,
		availableContests,
		timelineDates,
		basisLabel,
		compareBasisLabel,
		hasMixedBases: placeBasisSummary.hasMixedBases || compareBasisSummary.hasMixedBases,
		usesBallotBox,
		unfoldedSeries,
		foldedSeries,
		foldedTableColumns: foldedTable.columns,
		foldedTableColumnBases: placeBasisSummary.hasMixedBases ? placeBasisSummary.columnBases : [],
		foldedTableRows: foldedTable.rows,
		pairedComparisons,
		compareTableColumns: timelineElections.map((e) => e.label),
		compareTableColumnBases: compareBasisSummary.hasMixedBases ? compareBasisSummary.columnBases : [],
		compareTableRows,
		compareCsvHref,
		compareCsvFileName,
		csvHref: placeCsvHref,
		csvFileName,
	};
}

/** Build every election row for one place (newest first, matching catalogue order). */
export function buildPlaceElectionRows(
	placeDetail: PlaceDetail,
	catalogue: Catalogue,
	detailsBySlug: ReadonlyMap<string, ElectionDetail>,
	locale: Locale,
	activeContest?: PartySeries["contest"],
): PlaceElectionRow[] {
	const t = copy[locale];
	const partyMap = indexParties(catalogue.parties);
	const rows: PlaceElectionRow[] = [];

	for (const ref of catalogue.elections) {
		const detail = detailsBySlug.get(ref.slug);
		const placeResult = detail?.places.find((p) => p.slug === placeDetail.slug);
		if (!placeResult) continue;

		const chosen =
			(activeContest ? placeResult.contests.find((c) => c.kind === activeContest) : undefined) ??
			placeResult.contests.find((c) => c.leads) ??
			placeResult.contests[0];
		if (!chosen) continue;
		const contestLabel = placeResult.contests.length > 1 ? (t.contests[chosen.kind] ?? chosen.kind) : null;
		const detailContestIdx = detail ? detail.result.findIndex((c) => c.kind === chosen.kind) : -1;
		const href =
			detail && detailContestIdx >= 0
				? electionContestPath(locale, ref.slug, detail.result, detailContestIdx)
				: electionPath(locale, ref.slug);
		const to = chosen.turnout;
		const primaryPct =
			to.basis === "ballot_box"
				? to.ballot_box_percent
				: to.basis === "all" || to.basis === "unknown"
					? to.turnout_percent
					: null;
		const votersOfEntitledText =
			to.voters !== null && to.entitled !== null
				? fill(t.place.votersOfEntitled, {
						voters: formatCount(to.voters, locale),
						entitled: formatCount(to.entitled, locale),
					})
				: null;
		const withCardCountText =
			to.with_card !== null ? fill(t.place.withCardCount, { count: formatCount(to.with_card, locale) }) : null;

		const strongest: StrongestEntry[] = chosen.options.slice(0, 3).map((opt) => ({
			label: opt.printed_short ?? opt.printed_name,
			shareText: formatSharePercent(opt.share_percent, opt.votes, locale),
			votesText: formatCount(opt.votes, locale),
			hasVotes: opt.votes !== null,
			colourClass: resolvePartyColourClass(opt.party_key, partyMap),
		}));

		rows.push({
			slug: ref.slug,
			href,
			year: isoYear(ref.date),
			dateLabel: formatIsoDate(ref.date, locale),
			title: ref.title[locale],
			kind: ref.kind,
			kindLabel: t.kindsShort[ref.kind],
			contestLabel,
			basis: to.basis,
			basisLabel: t.basisShort[to.basis],
			primaryPercentText: formatPercent(primaryPct, locale),
			votersOfEntitledText,
			withCardPercentText: formatPercent(to.with_card_percent, locale),
			withCardCountText,
			strongest,
		});
	}

	return rows;
}

function normalizedUnitsKey(unitNumbers: readonly string[]): string {
	return unitNumbers.map(readableUnitNumber).join(",");
}

/**
 * Build the membership & evidence table for one place (newest run first).
 * Consecutive comparable elections with identical normalized districts and
 * identical evidence collapse into one row naming the first and last election.
 * A row never spans a comparability break.
 */
export function buildPlaceMembershipRows(
	placeDetail: PlaceDetail,
	catalogue: Catalogue,
	locale: Locale,
): PlaceMembershipRow[] {
	const electionBySlug = new Map(catalogue.elections.map((ref) => [ref.slug, ref]));
	const runs: { first: PlaceMembership; last: PlaceMembership; unitsKey: string }[] = [];

	for (const m of placeDetail.membership) {
		const unitsKey = normalizedUnitsKey(m.unit_numbers);
		const prev = runs.at(-1);
		const canMerge =
			prev?.first.comparable &&
			m.comparable &&
			prev.unitsKey === unitsKey &&
			prev.first.evidence.de === m.evidence.de &&
			prev.first.evidence.en === m.evidence.en;
		if (canMerge) {
			prev.last = m;
		} else {
			runs.push({ first: m, last: m, unitsKey });
		}
	}

	return runs.reverse().map(({ first, last }) => {
		const firstRef = electionBySlug.get(first.election);
		const isRange = first.election !== last.election;
		const lastRef = isRange ? electionBySlug.get(last.election) : undefined;
		return {
			electionSlug: first.election,
			electionHref: firstRef ? electionPath(locale, firstRef.slug) : null,
			electionTitle: firstRef ? firstRef.title[locale] : first.election,
			lastElectionSlug: isRange ? last.election : null,
			lastElectionHref: lastRef ? electionPath(locale, lastRef.slug) : null,
			lastElectionTitle: isRange ? (lastRef ? lastRef.title[locale] : last.election) : null,
			year: firstRef ? isoYear(firstRef.date) : "",
			districtsText: formatDistrictNumbers(last.unit_numbers, locale),
			comparable: first.comparable,
			breakReason: first.break_reason ? first.break_reason[locale] : null,
			evidence: first.evidence[locale],
		};
	});
}

/** Format the municipality's polling-card share context line for a ballot-box place series. */
export function buildMunicipalityPostalContext(
	turnoutHistory: TurnoutHistory | undefined,
	activeKind: ElectionKind,
	locale: Locale,
): string | null {
	if (!turnoutHistory) return null;
	const kindSeries = turnoutHistory.series.find((s) => s.kind === activeKind);
	if (!kindSeries) return null;
	const entries = kindSeries.points
		.filter((pt) => pt.turnout.with_card_percent !== null)
		.map((pt) => `${isoYear(pt.date)}: ${formatPercent(pt.turnout.with_card_percent, locale)}`);
	if (entries.length === 0) return null;
	return entries.join(" · ");
}
