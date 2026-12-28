// Pure zero-arithmetic view-model builders for interactive LineChart readouts,
// party/kind filter chips, and votes series across History, Place, and Turnout views.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	Catalogue,
	ContestResult,
	ElectionDetail,
	ElectionKind,
	History,
	OptionResult,
	Party,
	PartySeries,
	PlaceDetail,
	TurnoutHistory,
	TurnoutSeries,
} from "./api/client.ts";
import type { ChartSeriesInput, ChartYearTargetInput } from "./chart-types.ts";
import {
	formatCount,
	formatIsoDate,
	formatPercent,
	formatPoints,
	formatSharePercent,
	formatSignedCount,
	isoYear,
} from "./format.ts";
import { electionContestPath, electionPath, isReferendumKind } from "./pages.ts";
import { indexParties, resolveKindColourClass, resolvePartyColourClass } from "./party-colours.ts";
import { annotateTextWithTerms, type PageTermTracker, type TermTextSegment } from "./terms.ts";

export interface ReadoutRow {
	readonly key: string;
	readonly label: string;
	readonly labelSegments?: readonly TermTextSegment[];
	readonly fullName: string;
	readonly colourClass: string;
	readonly shareText: string;
	readonly votesText: string;
	readonly pointsDiffText: string;
	readonly pointsDiffSegments?: readonly TermTextSegment[];
	readonly votesDiffText: string;
	readonly subText?: string;
	readonly href?: string | null;
	readonly electionTitle?: string;
}

export interface ReadoutPanel {
	readonly key: string;
	readonly date: string;
	readonly year: string;
	readonly title: string;
	readonly metaText: string | null;
	readonly metaSegments?: readonly TermTextSegment[];
	readonly href: string | null;
	readonly rows: readonly ReadoutRow[];
	/** A folded party stood in this election, so the rows are not the whole result. */
	readonly omitsParties?: boolean;
	readonly announceShare: string;
	readonly announceVotes: string;
}

export interface ChartPartyChip {
	readonly key: string;
	readonly label: string;
	readonly fullName: string;
	readonly colourClass: string;
}

export interface InteractiveChartModel {
	readonly defaultKey: string;
	readonly targetMode: "election" | "date";
	readonly targets: readonly ChartYearTargetInput[];
	readonly panels: readonly ReadoutPanel[];
	readonly chips: readonly ChartPartyChip[];
	readonly chipFilterLabel: string;
	readonly votesSeries: readonly ChartSeriesInput[] | null;
	readonly foldedVotesSeries?: readonly ChartSeriesInput[] | null;
	readonly hasVotesSwitch: boolean;
	readonly isTurnout: boolean;
}

/** Convert PartySeries[] into absolute-votes ChartSeriesInput[], or null when no vote counts exist. */
export function partySeriesToVotesChartInput(
	seriesList: readonly PartySeries[],
	parties: readonly Party[],
	locale: Locale,
): ChartSeriesInput[] | null {
	const partyMap = indexParties(parties);
	let hasAnyVotes = false;
	const result: ChartSeriesInput[] = seriesList.map((s) => ({
		id: `${s.contest}:${s.party.key}`,
		partyKey: s.party.key,
		label: s.party.short_name,
		fullName: s.party.name,
		colourClass: resolvePartyColourClass(s.party.key, partyMap),
		points: s.points.map((pt) => {
			if (pt.votes !== null) hasAnyVotes = true;
			return {
				election: pt.election,
				date: pt.date,
				value: pt.votes,
				valueText: formatCount(pt.votes, locale),
				joined: pt.joined,
				breakReason: pt.break_reason ? pt.break_reason[locale] : null,
			};
		}),
	}));
	return hasAnyVotes ? result : null;
}

function findComparedWithYear(
	options: readonly OptionResult[],
	electionBySlug: ReadonlyMap<string, { readonly date: string }>,
): string | null {
	for (const opt of options) {
		if (opt.comparison.with && (opt.comparison.points !== null || opt.comparison.votes !== null)) {
			const ref = electionBySlug.get(opt.comparison.with);
			return ref ? isoYear(ref.date) : opt.comparison.with;
		}
	}
	return null;
}

function buildPartyReadoutRows(params: {
	readonly contestResult: ContestResult | undefined;
	readonly unfoldedSeries: readonly PartySeries[];
	readonly electionSlug: string;
	readonly partyMap: ReadonlyMap<string, Party>;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): ReadoutRow[] {
	const { contestResult, unfoldedSeries, electionSlug, partyMap, locale, termTracker } = params;
	const t = copy[locale];
	const seriesByKey = new Map(unfoldedSeries.map((s) => [s.party.key, s]));
	const seenKeys = new Set<string>();
	const rows: ReadoutRow[] = [];

	if (contestResult) {
		for (const opt of contestResult.options) {
			if (!opt.party_key || !seriesByKey.has(opt.party_key) || seenKeys.has(opt.party_key)) continue;
			seenKeys.add(opt.party_key);
			const s = seriesByKey.get(opt.party_key);
			if (!s) continue;
			const pointsDiffText =
				opt.comparison.points !== null ? formatPoints(opt.comparison.points, locale) : t.charts.readoutNoChange;
			const votesDiffText =
				opt.comparison.votes !== null ? formatSignedCount(opt.comparison.votes, locale) : t.charts.readoutNoChange;
			rows.push({
				key: s.party.key,
				label: s.party.short_name,
				fullName: s.party.name,
				colourClass: resolvePartyColourClass(s.party.key, partyMap),
				shareText: formatSharePercent(opt.share_percent, opt.votes, locale),
				votesText: formatCount(opt.votes, locale),
				pointsDiffText,
				pointsDiffSegments:
					termTracker && opt.comparison.points !== null
						? annotateTextWithTerms(pointsDiffText, termTracker)
						: undefined,
				votesDiffText,
			});
		}
	}

	for (const s of unfoldedSeries) {
		if (seenKeys.has(s.party.key)) continue;
		const pt = s.points.find((p) => p.election === electionSlug);
		if (!pt || (pt.share_percent === null && pt.votes === null)) continue;
		rows.push({
			key: s.party.key,
			label: s.party.short_name,
			fullName: s.party.name,
			colourClass: resolvePartyColourClass(s.party.key, partyMap),
			shareText: formatSharePercent(pt.share_percent, pt.votes, locale),
			votesText: formatCount(pt.votes, locale),
			pointsDiffText: t.charts.readoutNoChange,
			votesDiffText: t.charts.readoutNoChange,
		});
	}

	return rows;
}

function buildAnnouncement(
	title: string,
	metaText: string | null,
	rows: readonly ReadoutRow[],
	mode: "share" | "votes",
	locale: Locale,
): string {
	const t = copy[locale];
	const parts: string[] = [];
	if (metaText) parts.push(metaText);
	const top = rows.slice(0, 2).map((r) =>
		fill(t.charts.announceLeading, {
			party: r.label,
			value: mode === "share" ? r.shareText : `${r.votesText} ${t.charts.readoutVotesUnit}`,
		}),
	);
	if (top.length > 0) parts.push(top.join(", "));
	return fill(t.charts.announceYear, { title, summary: parts.join(". ") });
}

function buildContestInteractiveModel(params: {
	readonly unfoldedSeries: readonly PartySeries[];
	readonly foldedSeries?: readonly PartySeries[];
	readonly turnoutPoints: TurnoutSeries["points"];
	readonly activeContest: PartySeries["contest"];
	readonly selectedElectionSlug?: string;
	readonly catalogue: Catalogue;
	readonly detailsBySlug: ReadonlyMap<string, ElectionDetail> | undefined;
	readonly placeSlug?: string;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): InteractiveChartModel | null {
	const {
		unfoldedSeries,
		foldedSeries,
		turnoutPoints,
		activeContest,
		selectedElectionSlug,
		catalogue,
		detailsBySlug,
		placeSlug,
		locale,
		termTracker,
	} = params;
	if (unfoldedSeries.length === 0 || turnoutPoints.length === 0) return null;

	const t = copy[locale];
	const partyMap = indexParties(catalogue.parties);
	const electionBySlug = new Map(catalogue.elections.map((e) => [e.slug, e]));
	const votesSeries = partySeriesToVotesChartInput(unfoldedSeries, catalogue.parties, locale);
	const foldedVotesSeries =
		foldedSeries && foldedSeries.length > 0
			? partySeriesToVotesChartInput(foldedSeries, catalogue.parties, locale)
			: null;
	const chips: ChartPartyChip[] = unfoldedSeries.map((s) => ({
		key: s.party.key,
		label: s.party.short_name,
		fullName: s.party.name,
		colourClass: resolvePartyColourClass(s.party.key, partyMap),
	}));

	const targets: ChartYearTargetInput[] = turnoutPoints.map((pt) => {
		const ref = electionBySlug.get(pt.election);
		const title = ref ? ref.title[locale] : pt.election;
		return {
			key: pt.election,
			date: pt.date,
			year: isoYear(pt.date),
			ariaLabel: fill(t.charts.selectYearAria, { title }),
		};
	});

	const defaultKey =
		selectedElectionSlug && turnoutPoints.some((pt) => pt.election === selectedElectionSlug)
			? selectedElectionSlug
			: (turnoutPoints.at(-1)?.election ?? "");

	// Build panels with the default-visible panel first in DOM order (followed by
	// remaining elections newest-first) so document-order glossary term linking
	// (auditBuiltSiteGlossaryOrder) attaches first-use links to the visible panel.
	const newestFirst = turnoutPoints.slice().reverse();
	const orderedPoints = [
		...newestFirst.filter((pt) => pt.election === defaultKey),
		...newestFirst.filter((pt) => pt.election !== defaultKey),
	];
	const panels: ReadoutPanel[] = orderedPoints.map((pt) => {
		const ref = electionBySlug.get(pt.election);
		const detail = detailsBySlug?.get(pt.election);
		const title = ref ? ref.title[locale] : pt.election;
		const contestContainer = placeSlug ? detail?.places.find((p) => p.slug === placeSlug)?.contests : detail?.result;
		const contestResult = contestContainer?.find((c) => c.kind === activeContest);
		const detailContestIdx = detail ? detail.result.findIndex((c) => c.kind === activeContest) : -1;
		const href =
			detail && detailContestIdx >= 0
				? electionContestPath(locale, pt.election, detail.result, detailContestIdx)
				: ref
					? electionPath(locale, ref.slug)
					: null;

		const to = contestResult?.turnout ?? pt.turnout;
		const turnoutText =
			to.basis === "ballot_box" && to.ballot_box_percent !== null && to.ballot_box_percent !== undefined
				? fill(t.charts.readoutBallotBox, { percent: formatPercent(to.ballot_box_percent, locale) })
				: to.turnout_percent !== null
					? fill(t.charts.readoutTurnout, { percent: formatPercent(to.turnout_percent, locale) })
					: null;
		const comparedYear = contestResult ? findComparedWithYear(contestResult.options, electionBySlug) : null;
		const comparedText = comparedYear ? fill(t.charts.readoutComparedWith, { year: comparedYear }) : null;
		const metaParts = [turnoutText, comparedText].filter((x): x is string => Boolean(x));
		const metaText = metaParts.length > 0 ? metaParts.join(" · ") : null;
		const metaSegments = termTracker && metaText ? annotateTextWithTerms(metaText, termTracker) : undefined;

		const rows = buildPartyReadoutRows({
			contestResult,
			unfoldedSeries,
			electionSlug: pt.election,
			partyMap,
			locale,
			termTracker,
		});

		return {
			key: pt.election,
			date: pt.date,
			year: isoYear(pt.date),
			title,
			metaText,
			metaSegments,
			href,
			rows,
			omitsParties: (foldedSeries ?? []).some((s) =>
				s.points.some((p) => p.election === pt.election && (p.share_percent !== null || p.votes !== null)),
			),
			announceShare: buildAnnouncement(title, metaText, rows, "share", locale),
			announceVotes: buildAnnouncement(title, metaText, rows, "votes", locale),
		};
	});

	return {
		defaultKey,
		targetMode: "election",
		targets,
		panels,
		chips,
		chipFilterLabel: t.charts.partyFilterLabel,
		votesSeries,
		foldedVotesSeries,
		hasVotesSwitch: votesSeries !== null,
		isTurnout: false,
	};
}

/** Build the interactive chart model for /verlauf/<kind>/. */
export function buildHistoryInteractiveModel(params: {
	readonly history: History;
	readonly activeContest: PartySeries["contest"];
	readonly selectedElectionSlug?: string;
	readonly catalogue: Catalogue;
	readonly detailsBySlug: ReadonlyMap<string, ElectionDetail> | undefined;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): InteractiveChartModel | null {
	const unfoldedSeries = params.history.series.filter((s) => s.contest === params.activeContest && !s.folded);
	const foldedSeries = params.history.series.filter((s) => s.contest === params.activeContest && s.folded);
	return buildContestInteractiveModel({
		unfoldedSeries,
		foldedSeries,
		turnoutPoints: params.history.turnout.points,
		activeContest: params.activeContest,
		selectedElectionSlug: params.selectedElectionSlug,
		catalogue: params.catalogue,
		detailsBySlug: params.detailsBySlug,
		locale: params.locale,
		termTracker: params.termTracker,
	});
}

/** Build the interactive chart model for /ort/<slug>/. */
export function buildPlaceInteractiveModel(params: {
	readonly placeDetail: PlaceDetail;
	readonly activeKind: ElectionKind;
	readonly activeContest: PartySeries["contest"];
	readonly catalogue: Catalogue;
	readonly detailsBySlug: ReadonlyMap<string, ElectionDetail> | undefined;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): InteractiveChartModel | null {
	const kindEntry = params.placeDetail.kinds.find((k) => k.kind === params.activeKind) ?? params.placeDetail.kinds[0];
	if (!kindEntry) return null;
	const unfoldedSeries = kindEntry.series.filter((s) => s.contest === params.activeContest && !s.folded);
	const foldedSeries = kindEntry.series.filter((s) => s.contest === params.activeContest && s.folded);
	return buildContestInteractiveModel({
		unfoldedSeries,
		foldedSeries,
		turnoutPoints: kindEntry.turnout.points,
		activeContest: params.activeContest,
		catalogue: params.catalogue,
		detailsBySlug: params.detailsBySlug,
		placeSlug: params.placeDetail.slug,
		locale: params.locale,
		termTracker: params.termTracker,
	});
}

/** Build the interactive year-selection model for /wahlbeteiligung/ (turnout or postal chart). */
export function buildTurnoutInteractiveModel(params: {
	readonly turnoutHistory: TurnoutHistory;
	readonly mode: "turnout" | "postal";
	readonly catalogue: Catalogue;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): InteractiveChartModel | null {
	const { turnoutHistory, mode, catalogue, locale, termTracker } = params;
	const t = copy[locale];
	const electionSeries = turnoutHistory.series.filter((s) => !isReferendumKind(s.kind));
	const electionBySlug = new Map(catalogue.elections.map((e) => [e.slug, e]));

	interface DateEntry {
		readonly kind: ElectionKind;
		readonly point: TurnoutSeries["points"][number];
		readonly value: number;
	}

	const byDate = new Map<string, DateEntry[]>();
	const activeKinds: ElectionKind[] = [];
	const seenKinds = new Set<ElectionKind>();

	for (const s of electionSeries) {
		for (const pt of s.points) {
			const val = mode === "turnout" ? pt.turnout.turnout_percent : pt.turnout.with_card_percent;
			if (val === null) continue;
			if (!seenKinds.has(s.kind)) {
				seenKinds.add(s.kind);
				activeKinds.push(s.kind);
			}
			const list = byDate.get(pt.date) ?? [];
			list.push({ kind: s.kind, point: pt, value: val });
			byDate.set(pt.date, list);
		}
	}

	if (byDate.size === 0) return null;

	// Collect dates in chronological order by scanning catalogue (newest first -> reversed) then any extras.
	const orderedDates: string[] = [];
	const seenDates = new Set<string>();
	for (const ref of catalogue.elections.slice().reverse()) {
		if (byDate.has(ref.date) && !seenDates.has(ref.date)) {
			seenDates.add(ref.date);
			orderedDates.push(ref.date);
		}
	}
	for (const date of byDate.keys()) {
		if (!seenDates.has(date)) {
			seenDates.add(date);
			orderedDates.push(date);
		}
	}

	const defaultKey = orderedDates.at(-1) ?? "";
	const targets: ChartYearTargetInput[] = orderedDates.map((date) => {
		const entries = byDate.get(date) ?? [];
		const firstRef = entries[0] ? electionBySlug.get(entries[0].point.election) : undefined;
		const title = entries.length === 1 && firstRef ? firstRef.title[locale] : formatIsoDate(date, locale);
		return {
			key: date,
			date,
			year: isoYear(date),
			ariaLabel: fill(t.charts.selectYearAria, { title }),
		};
	});

	const chips: ChartPartyChip[] = activeKinds.map((kind) => ({
		key: `${mode}:${kind}`,
		label: t.kindsShort[kind],
		fullName: t.kinds[kind],
		colourClass: resolveKindColourClass(kind),
	}));

	const panels: ReadoutPanel[] = orderedDates
		.slice()
		.reverse()
		.map((date) => {
			const entries = byDate.get(date) ?? [];
			const dateLabel = formatIsoDate(date, locale);
			const singleRef = entries.length === 1 ? electionBySlug.get(entries[0].point.election) : undefined;
			const title = singleRef ? singleRef.title[locale] : dateLabel;
			const metaText = singleRef ? dateLabel : null;
			const singleHref = singleRef ? electionPath(locale, singleRef.slug) : null;

			const rows: ReadoutRow[] = entries.map((entry) => {
				const ref = electionBySlug.get(entry.point.election);
				const to = entry.point.turnout;
				const subText =
					mode === "turnout" && to.voters !== null && to.entitled !== null
						? fill(t.charts.readoutVotersOf, {
								voters: formatCount(to.voters, locale),
								entitled: formatCount(to.entitled, locale),
							})
						: mode === "postal" && to.with_card !== null
							? fill(t.place.withCardCount, { count: formatCount(to.with_card, locale) })
							: undefined;
				const rowHref = entries.length > 1 && ref ? electionPath(locale, ref.slug) : null;
				const rowLabel = entries.length > 1 && ref ? ref.title[locale] : t.kindsShort[entry.kind];
				return {
					key: `${mode}:${entry.kind}`,
					label: rowLabel,
					labelSegments: !rowHref && termTracker ? annotateTextWithTerms(rowLabel, termTracker) : undefined,
					fullName: ref ? ref.title[locale] : t.kinds[entry.kind],
					colourClass: resolveKindColourClass(entry.kind),
					shareText: formatPercent(entry.value, locale),
					votesText: "",
					pointsDiffText: "",
					votesDiffText: "",
					subText,
					href: rowHref,
				};
			});

			const summary = rows.map((r) => `${r.label} ${r.shareText}`).join(", ");
			const announce = fill(t.charts.announceYear, { title, summary });

			return {
				key: date,
				date,
				year: isoYear(date),
				title,
				metaText,
				href: singleHref,
				rows,
				announceShare: announce,
				announceVotes: announce,
			};
		});

	return {
		defaultKey,
		targetMode: "date",
		targets,
		panels,
		chips,
		chipFilterLabel: t.charts.kindFilterLabel,
		votesSeries: null,
		hasVotesSwitch: false,
		isTurnout: true,
	};
}
