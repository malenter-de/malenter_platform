// Pure view-model shapers for Turnout (/verlauf/wahlbeteiligung/,
// /en/history/turnout/) and Start's compact turnout rows.
// Zero arithmetic: every figure, basis, break reason, and ordering comes
// straight from the validated read-API answers.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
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
import type { MarkerShape } from "./chart-types.ts";
import { csvDataHref, serializeCsv } from "./csv.ts";
import { hasSummedValidVotes } from "./election-notes.ts";
import { formatCount, formatGapPeriod, formatIsoDate, formatPercent, isoYear } from "./format.ts";
import {
	distinctSeriesContests,
	electionPath,
	historyPath,
	homePath,
	isReferendumKind,
	publishedElectionKinds,
	turnoutPath,
} from "./pages.ts";
import { TURNOUT_KIND_COLOUR_CLASS } from "./party-colours.ts";
import { buildSourceNoticeModel, type SourceNoticeModel } from "./source-models.ts";
import { createPageTermTracker, type PageTermTracker } from "./terms.ts";
import { trendMarkerShapeAt } from "./trend-marker-shapes.ts";
import { gapMissingLabel } from "./view-models.ts";
import { buildHistoryYearsModel } from "./years-picture-models.ts";
import { buildTurnoutYearsModel, extractReferenceTurnout } from "./years-picture-turnout.ts";
import type { YearsPictureModel } from "./years-picture-types.ts";

export interface TurnoutTableReferenceRow {
	readonly areaKey: string;
	readonly areaName: string;
	readonly turnoutPercentText: string;
	readonly withCardPercentText: string;
	readonly rawTurnoutPercent: number | null;
	readonly rawWithCardPercent: number | null;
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
	readonly markerShape: MarkerShape;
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
	readonly references: readonly TurnoutTableReferenceRow[];
}

export interface TurnoutSentenceItem {
	readonly text: string;
	readonly findingKey: string;
}

export interface TurnoutViewModel {
	readonly sentences: readonly string[];
	readonly sentenceItems: readonly TurnoutSentenceItem[];
	readonly yearsPicture: YearsPictureModel | null;
	readonly kindsWithoutOverallLabels: readonly string[];
	readonly omittedTurnoutNotes: readonly string[];
	readonly rows: readonly TurnoutTableRow[];
	readonly csvHref: string;
	readonly csvFileName: string;
}

export interface HomeTurnoutRow {
	readonly kind: ElectionKind;
	readonly label: string;
	readonly lastYear: string;
	readonly of100Text: string;
	readonly barWidthPct: number;
}

export interface HomeTurnoutSummary {
	readonly rows: readonly HomeTurnoutRow[];
	readonly ballotBoxLines: readonly string[];
	readonly omittedNotes: readonly string[];
}

type OmittedWhy = "withoutPostal" | "unknownBasis" | "both" | "notStated";

/** Why a kind has no overall turnout; "notStated" only where the counting basis explains nothing. */
function omittedWhy(series: TurnoutSeries): OmittedWhy {
	const bases = new Set(series.points.map((pt) => pt.turnout.basis));
	const withoutPostal = bases.delete("without_postal");
	const unknownBasis = bases.delete("unknown");
	if (bases.size > 0) return "notStated";
	if (withoutPostal && unknownBasis) return "both";
	return withoutPostal ? "withoutPostal" : unknownBasis ? "unknownBasis" : "notStated";
}

/** Build the complete view model for /verlauf/wahlbeteiligung/ (sentences, one picture, folded table, CSV). */
export function buildTurnoutViewModel(
	turnoutHistory: TurnoutHistory,
	catalogue: Catalogue,
	locale: Locale,
	detailsBySlug?: ReadonlyMap<string, ElectionDetail>,
	termTracker?: PageTermTracker,
): TurnoutViewModel {
	const t = copy[locale];
	const electionSeries = turnoutHistory.series.filter((s) => !isReferendumKind(s.kind));
	const electionBySlug = new Map(catalogue.elections.map((e) => [e.slug, e]));

	// Assign one neutral shape per election kind across the picture and table.
	const kindShapes = new Map<ElectionKind, { readonly markerShape: MarkerShape; readonly styleIndex: number }>();
	for (const [idx, s] of electionSeries.entries()) {
		if (!kindShapes.has(s.kind)) kindShapes.set(s.kind, trendMarkerShapeAt(idx));
	}

	const sentenceItems: TurnoutSentenceItem[] = [];
	const areaKey = turnoutHistory.area?.ars ?? catalogue.area?.ars ?? "municipality";
	const pushSentence = (text: string, electionSlug: string, measure: string) => {
		sentenceItems.push({
			text,
			findingKey: `finding:${areaKey}:${electionSlug}:${measure}`,
		});
	};
	const omittedKinds: { kind: ElectionKind; why: OmittedWhy }[] = [];

	for (const s of electionSeries) {
		const latestFull = [...s.points]
			.reverse()
			.find((pt) => pt.turnout.basis === "all" && pt.turnout.turnout_percent !== null);
		const latestBallotBox = [...s.points]
			.reverse()
			.find(
				(pt) =>
					(pt.turnout.basis === "ballot_box" || pt.turnout.basis === "without_postal") &&
					pt.turnout.ballot_box_percent !== null,
			);
		if (latestFull && latestFull.turnout.turnout_percent !== null) {
			const ref = electionBySlug.get(latestFull.election);
			const title = ref ? ref.title[locale] : `${t.kinds[s.kind]} ${isoYear(latestFull.date)}`;
			const pct = formatPercent(latestFull.turnout.turnout_percent, locale);
			const firstRef = extractReferenceTurnout(
				detailsBySlug?.get(latestFull.election),
				latestFull.turnout.basis,
				"turnout",
				locale,
			)[0];
			const of100 = latestFull.turnout_of_100 ?? null;
			if (of100 !== null) {
				pushSentence(
					firstRef
						? fill(t.turnout.sentenceOf100WithRef, {
								title,
								count: formatCount(of100, locale),
								percent: pct,
								area: firstRef.areaName,
								refPercent: formatPercent(firstRef.value, locale),
							})
						: fill(t.turnout.sentenceOf100, { title, count: formatCount(of100, locale), percent: pct }),
					latestFull.election,
					"turnout",
				);
			} else {
				pushSentence(
					firstRef
						? fill(t.turnout.sentencePercentWithRef, {
								title,
								percent: pct,
								area: firstRef.areaName,
								refPercent: formatPercent(firstRef.value, locale),
							})
						: fill(t.turnout.sentencePercent, { title, percent: pct }),
					latestFull.election,
					"turnout",
				);
			}
			if (
				latestBallotBox &&
				latestBallotBox.turnout.ballot_box_percent !== null &&
				latestBallotBox.date > latestFull.date
			) {
				const bbRef = electionBySlug.get(latestBallotBox.election);
				const bbTitle = bbRef ? bbRef.title[locale] : `${t.kinds[s.kind]} ${isoYear(latestBallotBox.date)}`;
				pushSentence(
					fill(t.turnout.sentenceBallotBoxOnly, {
						title: bbTitle,
						percent: formatPercent(latestBallotBox.turnout.ballot_box_percent, locale),
					}),
					latestBallotBox.election,
					"turnout_ballot_box",
				);
			}
		} else {
			omittedKinds.push({ kind: s.kind, why: omittedWhy(s) });
			if (latestBallotBox && latestBallotBox.turnout.ballot_box_percent !== null) {
				const ref = electionBySlug.get(latestBallotBox.election);
				const title = ref ? ref.title[locale] : `${t.kinds[s.kind]} ${isoYear(latestBallotBox.date)}`;
				pushSentence(
					fill(t.turnout.sentenceBallotBoxOnly, {
						title,
						percent: formatPercent(latestBallotBox.turnout.ballot_box_percent, locale),
					}),
					latestBallotBox.election,
					"turnout_ballot_box",
				);
			}
		}
	}
	const sentences = sentenceItems.map((item) => item.text);

	const omittedNotesMap: Record<OmittedWhy, string> = {
		withoutPostal: t.turnout.withoutOverallNote,
		unknownBasis: t.turnout.withheldUnknownBasisNote,
		both: t.turnout.withheldMixedBasisNote,
		notStated: t.turnout.withoutTurnoutNote,
	};
	const omittedTurnoutNotes = Object.entries(omittedNotesMap).flatMap(([why, note]) => {
		const labels = omittedKinds.filter((k) => k.why === why).map((k) => t.kinds[k.kind]);
		return labels.length > 0 ? [fill(note, { kinds: labels.join(", ") })] : [];
	});

	const yearsPicture = buildTurnoutYearsModel({
		turnoutHistory,
		kindShapes,
		omittedTurnoutNotes,
		catalogue,
		detailsBySlug,
		locale,
		termTracker,
	});

	const pointBySlug = new Map<string, { kind: ElectionKind; point: TurnoutSeries["points"][number] }>();
	for (const s of electionSeries) {
		for (const pt of s.points) {
			pointBySlug.set(pt.election, { kind: s.kind, point: pt });
		}
	}

	const toRow = (kind: ElectionKind, pt: TurnoutSeries["points"][number]): TurnoutTableRow => {
		const ref = electionBySlug.get(pt.election);
		const detail = detailsBySlug?.get(pt.election);
		const to = pt.turnout;
		const validDerived = Boolean(detail && to.valid !== null && hasSummedValidVotes(detail));
		const shapeInfo = kindShapes.get(kind) ?? trendMarkerShapeAt(0);
		const refMap = new Map<
			string,
			{ areaKey: string; areaName: string; turnoutVal: number | null; postalVal: number | null }
		>();
		for (const r of extractReferenceTurnout(detail, to.basis, "turnout", locale)) {
			refMap.set(r.areaKey, { areaKey: r.areaKey, areaName: r.areaName, turnoutVal: r.value, postalVal: null });
		}
		for (const r of extractReferenceTurnout(detail, to.basis, "postal", locale)) {
			const existing = refMap.get(r.areaKey);
			if (existing) existing.postalVal = r.value;
			else refMap.set(r.areaKey, { areaKey: r.areaKey, areaName: r.areaName, turnoutVal: null, postalVal: r.value });
		}
		const references: TurnoutTableReferenceRow[] = [...refMap.values()].map((r) => ({
			areaKey: r.areaKey,
			areaName: r.areaName,
			turnoutPercentText: formatPercent(r.turnoutVal, locale),
			withCardPercentText: formatPercent(r.postalVal, locale),
			rawTurnoutPercent: r.turnoutVal,
			rawWithCardPercent: r.postalVal,
		}));
		return {
			slug: pt.election,
			href: ref ? electionPath(locale, ref.slug) : null,
			title: ref ? ref.title[locale] : pt.election,
			date: pt.date,
			dateLabel: formatIsoDate(pt.date, locale),
			year: isoYear(pt.date),
			kind,
			kindLabel: t.kindsShort[kind],
			colourClass: TURNOUT_KIND_COLOUR_CLASS,
			markerShape: shapeInfo.markerShape,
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
			references,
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
	const csvRows = rows.flatMap((r) => [
		[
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
		],
		...r.references.map((ref) => [
			`${r.title} (${ref.areaName})`,
			r.date,
			r.kindLabel,
			r.basisLabel,
			null,
			null,
			ref.rawTurnoutPercent,
			ref.rawWithCardPercent,
			null,
			null,
			"",
			null,
		]),
	]);

	return {
		sentences,
		sentenceItems,
		yearsPicture,
		kindsWithoutOverallLabels: omittedKinds.map((k) => t.kinds[k.kind]),
		omittedTurnoutNotes,
		rows,
		csvHref: csvDataHref(serializeCsv({ headers: csvHeaders, rows: csvRows })),
		csvFileName: locale === "de" ? "wahlbeteiligung.csv" : "turnout.csv",
	};
}

/** Build the Start-page turnout bars: one bar per kind (`82 von 100`, 0–100%). */
export function buildHomeTurnoutSummary(turnoutHistory: TurnoutHistory, locale: Locale): HomeTurnoutSummary {
	const t = copy[locale];
	const electionSeries = turnoutHistory.series.filter((s) => !isReferendumKind(s.kind));

	const rows: HomeTurnoutRow[] = [];
	const omittedKindLabels: string[] = [];
	const ballotBoxLines: string[] = [];

	for (const s of electionSeries) {
		const fullPts = s.points.filter((pt) => pt.turnout.basis === "all" && pt.turnout.turnout_percent !== null);
		const bbPt = [...s.points]
			.reverse()
			.find(
				(pt) =>
					(pt.turnout.basis === "ballot_box" || pt.turnout.basis === "without_postal") &&
					pt.turnout.ballot_box_percent !== null,
			);
		if (fullPts.length === 0) {
			omittedKindLabels.push(t.kinds[s.kind]);
			if (bbPt && bbPt.turnout.ballot_box_percent !== null) {
				ballotBoxLines.push(
					fill(t.home.turnoutBallotBoxLine, {
						kind: t.kindsShort[s.kind],
						year: isoYear(bbPt.date),
						percent: formatPercent(bbPt.turnout.ballot_box_percent, locale),
					}),
				);
			}
			continue;
		}

		const lastPt = fullPts.at(-1);
		if (!lastPt || lastPt.turnout.turnout_percent === null) continue;
		if (bbPt && bbPt.turnout.ballot_box_percent !== null && bbPt.date > lastPt.date) {
			ballotBoxLines.push(
				fill(t.home.turnoutBallotBoxLine, {
					kind: t.kindsShort[s.kind],
					year: isoYear(bbPt.date),
					percent: formatPercent(bbPt.turnout.ballot_box_percent, locale),
				}),
			);
		}

		const of100 = lastPt.turnout.turnout_of_100 ?? lastPt.turnout_of_100 ?? null;
		const of100Text =
			of100 !== null
				? fill(t.findings.tiles.of100, { count: formatCount(of100, locale) })
				: formatPercent(lastPt.turnout.turnout_percent, locale);

		rows.push({
			kind: s.kind,
			label: t.kinds[s.kind],
			lastYear: isoYear(lastPt.date),
			of100Text,
			barWidthPct: lastPt.turnout.turnout_percent,
		});
	}

	const omittedNotes =
		omittedKindLabels.length > 0 ? [fill(t.home.turnoutRowsOmitted, { kinds: omittedKindLabels.join(", ") })] : [];

	return {
		rows,
		ballotBoxLines,
		omittedNotes,
	};
}

export interface HistoryKindLink {
	readonly href: string;
	readonly label: string;
	readonly current: boolean;
}

export interface HistoryContestLink {
	readonly href: string;
	readonly label: string;
}

export interface HistoryGapItem {
	readonly missingLabel: string;
	readonly period: string;
	readonly note: string;
}

export interface HistoryTrailItem {
	label: string;
	href: string;
}

export interface HistoryPageModel {
	readonly kind: string;
	readonly heading: string;
	readonly trailItems: HistoryTrailItem[];
	readonly kindLinks: readonly HistoryKindLink[];
	readonly yearsModel: YearsPictureModel;
	readonly resolvedContestLabel: string;
	readonly otherContests: readonly HistoryContestLink[];
	readonly gaps: readonly HistoryGapItem[];
	readonly sourceModel: SourceNoticeModel | null;
	readonly releaseLicence: string;
	readonly showInteractiveControls: boolean;
	readonly termTracker: PageTermTracker;
}

export function buildHistoryPageModel(options: {
	readonly locale: Locale;
	readonly catalogue: Catalogue;
	readonly history: History;
	readonly detailsBySlug?: ReadonlyMap<string, ElectionDetail>;
	readonly activeContest?: PartySeries["contest"];
	readonly defaultHistoryKind?: ElectionKind | null;
	readonly releasePartyMarkers?: ReadonlyMap<string, MarkerShape>;
}): HistoryPageModel {
	const { locale, catalogue, history, detailsBySlug, activeContest, defaultHistoryKind, releasePartyMarkers } = options;
	const t = copy[locale];
	const tr = t.findings.trends;
	const termTracker = createPageTermTracker(locale, `history-${history.kind}`);

	const availableKinds = publishedElectionKinds(catalogue);
	const availableContests = distinctSeriesContests(history.series);
	const resolvedContest =
		activeContest && availableContests.includes(activeContest) ? activeContest : (availableContests[0] ?? "single");
	const isLeadingContest = availableContests.length === 0 || resolvedContest === availableContests[0];

	const yearsModel = buildHistoryYearsModel({
		history,
		activeContest: resolvedContest,
		isLeadingContest,
		mode: "history",
		releasePartyMarkers,
		catalogue,
		detailsBySlug,
		locale,
		termTracker,
	});

	const capitalizeFirst = (s: string): string => (s.length > 0 ? `${s.slice(0, 1).toUpperCase()}${s.slice(1)}` : s);

	const heading =
		yearsModel.firstYear && yearsModel.slots.length >= 2
			? fill(tr.historyHeadingPluralSince, {
					kindsPlural: capitalizeFirst(t.kindsPlural[history.kind]),
					year: yearsModel.firstYear,
				})
			: fill(t.history.heading, { kind: t.kinds[history.kind], municipality: catalogue.area.name });

	const trailItems: HistoryTrailItem[] = [
		{ label: t.nav.home, href: homePath(locale) },
		{ label: t.nav.history, href: historyPath(locale, defaultHistoryKind ?? availableKinds[0] ?? history.kind) },
		{ label: t.kinds[history.kind], href: historyPath(locale, history.kind) },
	];

	const kindLinks: HistoryKindLink[] = availableKinds.map((kind) => ({
		href: historyPath(locale, kind),
		label: t.kindsShort[kind],
		current: kind === history.kind,
	}));

	const otherContests: HistoryContestLink[] = availableContests
		.map((contest, idx) => ({ contest, idx }))
		.filter((item) => item.contest !== resolvedContest)
		.map((item) => ({
			href: historyPath(locale, history.kind, item.contest, item.idx === 0),
			label: fill(tr.contestSwitchTo, { contest: t.contests[item.contest] ?? item.contest }),
		}));

	const gaps: HistoryGapItem[] = history.gaps.map((g) => ({
		missingLabel: gapMissingLabel(g.kind, g.missing, locale),
		period: formatGapPeriod(g.from, g.to, locale),
		note: g.note[locale],
	}));

	const showInteractiveControls =
		(!yearsModel.isSingleElection && yearsModel.series.length > 0) ||
		availableKinds.length > 0 ||
		otherContests.length > 0;

	return {
		kind: history.kind,
		heading,
		trailItems,
		kindLinks,
		yearsModel,
		resolvedContestLabel: t.contests[resolvedContest] ?? resolvedContest,
		otherContests,
		gaps,
		sourceModel: history.sources.length > 0 ? buildSourceNoticeModel(history.sources, locale) : null,
		releaseLicence: catalogue.release.licence,
		showInteractiveControls,
		termTracker,
	};
}

export interface TurnoutPageModel {
	readonly view: TurnoutViewModel;
	readonly heading: string;
	readonly trailItems: HistoryTrailItem[];
	readonly kindLinks: readonly HistoryKindLink[];
	readonly sourceModel: SourceNoticeModel | null;
	readonly releaseLicence: string;
	readonly termTracker: PageTermTracker;
}

export function buildTurnoutPageModel(options: {
	readonly locale: Locale;
	readonly catalogue: Catalogue;
	readonly turnoutHistory: TurnoutHistory;
	readonly detailsBySlug?: ReadonlyMap<string, ElectionDetail>;
	readonly defaultHistoryKind?: ElectionKind | null;
}): TurnoutPageModel {
	const { locale, catalogue, turnoutHistory, detailsBySlug, defaultHistoryKind } = options;
	const t = copy[locale];
	const termTracker = createPageTermTracker(locale, "turnout");
	const view = buildTurnoutViewModel(turnoutHistory, catalogue, locale, detailsBySlug, termTracker);
	const publishedKinds = publishedElectionKinds(catalogue);
	const heading = fill(t.turnout.heading, { municipality: catalogue.area.name });
	const trailHistoryKind = defaultHistoryKind ?? publishedKinds[0];
	const trailItems: HistoryTrailItem[] = [
		{ label: t.nav.home, href: homePath(locale) },
		...(trailHistoryKind ? [{ label: t.nav.history, href: historyPath(locale, trailHistoryKind) }] : []),
		{ label: t.turnout.navLabel, href: turnoutPath(locale) },
	];
	const kindLinks: HistoryKindLink[] = publishedKinds.map((kind) => ({
		href: historyPath(locale, kind),
		label: t.kindsShort[kind],
		current: false,
	}));

	return {
		view,
		heading,
		trailItems,
		kindLinks,
		sourceModel: turnoutHistory.sources.length > 0 ? buildSourceNoticeModel(turnoutHistory.sources, locale) : null,
		releaseLicence: catalogue.release.licence,
		termTracker,
	};
}
