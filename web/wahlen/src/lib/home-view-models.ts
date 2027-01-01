// Pure view-model builder for HomeView.astro and its home/* sub-components.
// Preserves exact DOM-order termTracker annotation across all home cards so
// first-use glossary links stay identical while views and components never
// import generated API contract types. Zero arithmetic.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import type {
	Catalogue,
	ComingList,
	Council,
	ElectionDetail,
	ElectionKind,
	ElectionRef,
	History,
	PlaceList,
	TurnoutHistory,
} from "./api/client.ts";
import type { MarkerShape } from "./chart-types.ts";
import { buildComingViewModel, type ComingCertainty } from "./coming-models.ts";
import { buildCouncilViewModel } from "./council-models.ts";
import type { CouncilViewModel } from "./council-types.ts";
import { buildHoistedContestBasis, type CountingBasisKind, type CountingBasisModel } from "./counting-basis.ts";
import { buildFactTiles, type FactTileItem } from "./fact-tiles.ts";
import { formatIsoDate } from "./format.ts";
import { buildHomeTurnoutSummary } from "./history-view-models.ts";
import {
	contestDisplayLabel,
	distinctSeriesContests,
	electionPath,
	historyPath,
	pickLeadingContestIndex,
	placePath,
	publishedElectionKinds,
} from "./pages.ts";
import { buildPartyRowsModel, type PartyRowsModel } from "./party-rows-models.ts";
import { loadWahlenPortalConfigSync } from "./portal-config.ts";
import { buildSeatsSummaryModel, type SeatsSummaryModel } from "./seats-models.ts";
import { buildSourceNoticeModel, type SourceNoticeModel } from "./source-models.ts";
import { annotateTextWithTerms, createPageTermTracker, type TermTextSegment } from "./terms.ts";
import { buildStrongestThree, pickLeadingContest, type StrongestEntry } from "./view-models.ts";
import { buildHistoryYearsModel } from "./years-picture-models.ts";
import type { YearsPictureModel } from "./years-picture-types.ts";

export interface HomeNextElectionModel {
	readonly certainty: ComingCertainty;
	readonly title: string;
	readonly when: string;
	readonly fixedIsoDate: string | null;
}

export interface HomePlacePickItem {
	readonly slug: string;
	readonly name: string;
	readonly href: string;
}

export interface HomeLatestElectionModel {
	readonly slug: string;
	readonly href: string;
	readonly dateFormatted: string;
	readonly title: string;
	readonly contestBadgeLabel: string | null;
	readonly contestBadgeSegments: readonly TermTextSegment[] | undefined;
	readonly statusBadge: string | null;
	readonly isRound2: boolean;
	readonly coverageBadge: string | null;
	readonly places: readonly HomePlacePickItem[];
	readonly hoistedBasisModel: CountingBasisModel | null;
	readonly factTiles: readonly FactTileItem[];
	readonly partyRowsModel: PartyRowsModel | null;
	readonly seatsModel: SeatsSummaryModel | null;
	readonly seatsSummaryLine: string | null;
	readonly fullResultLabel: string;
}

export interface HomeEarlierElectionItem {
	readonly slug: string;
	readonly title: string;
	readonly href: string;
	readonly basisNote: string | null;
	readonly basisSegments: readonly TermTextSegment[] | undefined;
	readonly strongest: readonly StrongestEntry[];
	readonly seatsTotal: number | null;
}

export interface HomeEarlierElectionsModel {
	readonly items: readonly HomeEarlierElectionItem[];
}

export interface HomeTurnoutCardRow {
	readonly kind: string;
	readonly labelSegments: readonly TermTextSegment[];
	readonly lastYear: string;
	readonly of100Text: string;
	readonly barWidthPct: number;
}

export interface HomeTurnoutCardModel {
	readonly leadSegments: readonly TermTextSegment[];
	readonly rows: readonly HomeTurnoutCardRow[];
	readonly ballotBoxSegments: readonly (readonly TermTextSegment[])[];
	readonly omittedSegments: readonly (readonly TermTextSegment[])[];
}

export interface HomeTrendKindLink {
	readonly href: string;
	readonly label: string;
}

export interface HomeTrendCardModel {
	readonly heading: string;
	readonly yearsModel: YearsPictureModel;
	readonly primaryHref: string;
	readonly otherKindLinks: readonly HomeTrendKindLink[];
}

export interface HomePageModel {
	readonly municipality: string;
	readonly hasLatestSources: boolean;
	readonly nextElection: HomeNextElectionModel | null;
	readonly latestElection: HomeLatestElectionModel | null;
	readonly earlierElections: HomeEarlierElectionsModel | null;
	readonly turnoutCard: HomeTurnoutCardModel | null;
	readonly trendCard: HomeTrendCardModel | null;
	readonly councilVm: CouncilViewModel | null;
	readonly sourceModel: SourceNoticeModel | null;
	readonly releaseLicence: string;
}

export function buildHomePageModel(options: {
	readonly locale: Locale;
	readonly catalogue: Catalogue;
	readonly detailsBySlug: ReadonlyMap<string, ElectionDetail>;
	readonly historiesByKind?: ReadonlyMap<ElectionKind, History>;
	readonly placeList: PlaceList | null;
	readonly turnoutHistory: TurnoutHistory;
	readonly council: Council | null;
	readonly coming: ComingList | null;
	readonly releasePartyMarkers?: ReadonlyMap<string, MarkerShape>;
}): HomePageModel {
	const {
		locale,
		catalogue,
		detailsBySlug,
		historiesByKind,
		placeList,
		turnoutHistory,
		council,
		coming,
		releasePartyMarkers,
	} = options;
	const t = copy[locale];
	const fr = t.findings.rows;
	const tr = t.findings.trends;
	const portal = loadWahlenPortalConfigSync();
	const termTracker = createPageTermTracker(locale, "home");

	// 1. Slim next-election strip.
	let nextElection: HomeNextElectionModel | null = null;
	if (coming !== null && coming.coming.length > 0) {
		const comingVm = buildComingViewModel(coming, locale, portal.site);
		const first = comingVm.entries[0];
		if (first) {
			nextElection = {
				certainty: first.certainty,
				title: first.title,
				when: first.when,
				fixedIsoDate: first.fixedIsoDate,
			};
		}
	}

	// 2. Latest election card.
	const latestRef = catalogue.elections[0] ?? null;
	const latestDetail = latestRef ? (detailsBySlug.get(latestRef.slug) ?? null) : null;
	const leadingIndex = latestDetail ? pickLeadingContestIndex(latestDetail.result) : 0;
	const latestContest = latestDetail ? (latestDetail.result[leadingIndex] ?? null) : null;
	const latestVisibleBasisKind: CountingBasisKind | null =
		latestContest && latestContest.turnout.basis !== "all"
			? latestContest.turnout.basis === "ballot_box" || latestContest.turnout.basis === "without_postal"
				? "ballot_box"
				: "unknown"
			: null;
	const latestHistory = latestRef ? (historiesByKind?.get(latestRef.kind) ?? null) : null;
	const municipalHistory = historiesByKind?.get("municipal_council");

	let latestElection: HomeLatestElectionModel | null = null;
	if (latestRef && latestDetail) {
		const contestBadgeLabel =
			latestContest && latestDetail.result.length > 1
				? contestDisplayLabel(latestDetail.result, leadingIndex, locale)
				: null;
		const contestBadgeSegments = contestBadgeLabel ? annotateTextWithTerms(contestBadgeLabel, termTracker) : undefined;
		const hoistedBasisModel = buildHoistedContestBasis({
			contest: latestContest,
			detail: latestDetail,
			locale,
			termTracker,
		});
		const factTiles = latestContest
			? buildFactTiles({
					contest: latestContest,
					parties: catalogue.parties,
					elections: catalogue.elections,
					currentDate: latestDetail.election.date,
					areaKey: latestDetail.area.ars,
					electionSlug: latestRef.slug,
					locale,
					termTracker,
				})
			: [];
		const partyRowsModel = latestContest
			? buildPartyRowsModel({
					contest: latestContest,
					areaName: latestDetail.area.name,
					areaArs: latestDetail.area.ars,
					references: latestDetail.references,
					referencesReason: latestDetail.references_reason,
					parties: catalogue.parties,
					elections: catalogue.elections,
					currentDate: latestDetail.election.date,
					locale,
					detail: latestDetail,
					termTracker,
					idPrefix: `home-${latestRef.slug}`,
				})
			: null;
		const seatsModel =
			!partyRowsModel && latestDetail.seats
				? buildSeatsSummaryModel({
						seats: latestDetail.seats,
						parties: catalogue.parties,
						locale,
						municipalHistory,
						releasePartyMarkers,
					})
				: null;
		const seatsSummaryLine =
			!partyRowsModel && latestDetail.seats
				? fill(t.election.seatsSummary, {
						total: latestDetail.seats.total,
						majority: latestDetail.seats.majority,
					})
				: null;

		latestElection = {
			slug: latestRef.slug,
			href: electionPath(locale, latestRef.slug),
			dateFormatted: formatIsoDate(latestRef.date, locale),
			title: latestRef.title[locale],
			contestBadgeLabel,
			contestBadgeSegments,
			statusBadge:
				latestRef.result_status !== "final" ? (t.status[latestRef.result_status] ?? latestRef.result_status) : null,
			isRound2: latestRef.round === 2,
			coverageBadge: !latestContest ? (t.coverage[latestRef.coverage] ?? latestRef.coverage) : null,
			places:
				placeList && placeList.places.length > 0
					? placeList.places.map((p) => ({
							slug: p.slug,
							name: p.name,
							href: placePath(locale, p.slug),
						}))
					: [],
			hoistedBasisModel,
			factTiles,
			partyRowsModel,
			seatsModel,
			seatsSummaryLine,
			fullResultLabel: latestDetail.places.length > 0 ? fr.homeFullResultWithPlaces : t.home.fullResultLink,
		};
	}

	// 3. Earlier elections card (next in DOM order for termTracker).
	let earlierElections: HomeEarlierElectionsModel | null = null;
	if (catalogue.elections.length > 1) {
		const pickedRefs: ElectionRef[] = [];
		const seenKinds = new Set<string>(latestRef ? [latestRef.kind] : []);
		for (const ref of catalogue.elections.slice(1)) {
			if (seenKinds.has(ref.kind)) continue;
			seenKinds.add(ref.kind);
			pickedRefs.push(ref);
		}
		const shownRefs = pickedRefs.length > 0 ? pickedRefs : catalogue.elections.slice(1, 4);
		earlierElections = {
			items: shownRefs.map((ref) => {
				const detail = detailsBySlug.get(ref.slug);
				const leading = detail ? pickLeadingContest(detail) : null;
				const basisNote = leading && leading.turnout.basis !== "all" ? t.basisShort[leading.turnout.basis] : null;
				return {
					slug: ref.slug,
					title: ref.title[locale],
					href: electionPath(locale, ref.slug),
					basisNote,
					basisSegments: basisNote ? annotateTextWithTerms(basisNote, termTracker) : undefined,
					strongest: detail ? buildStrongestThree(detail, catalogue.parties, locale) : [],
					seatsTotal: detail?.seats?.total ?? null,
				};
			}),
		};
	}

	// 4. Turnout card (annotated strictly in DOM order before HomeTrendCard).
	const turnoutSummary = buildHomeTurnoutSummary(turnoutHistory, locale);
	const hasTurnout =
		turnoutSummary.rows.length > 0 ||
		turnoutSummary.ballotBoxLines.length > 0 ||
		turnoutSummary.omittedNotes.length > 0;
	const turnoutCard: HomeTurnoutCardModel | null = hasTurnout
		? {
				leadSegments: turnoutSummary.rows.length > 0 ? annotateTextWithTerms(t.home.turnoutLead, termTracker) : [],
				rows: turnoutSummary.rows.map((row) => ({
					kind: row.kind,
					labelSegments: annotateTextWithTerms(row.label, termTracker),
					lastYear: row.lastYear,
					of100Text: row.of100Text,
					barWidthPct: row.barWidthPct,
				})),
				ballotBoxSegments: turnoutSummary.ballotBoxLines.map((line) => annotateTextWithTerms(line, termTracker)),
				omittedSegments: turnoutSummary.omittedNotes.map((note) => annotateTextWithTerms(note, termTracker)),
			}
		: null;

	// 5. Years trend card.
	let trendCard: HomeTrendCardModel | null = null;
	if (latestHistory) {
		const leadingContest = distinctSeriesContests(latestHistory.series)[0] ?? "single";
		const yearsModel = buildHistoryYearsModel({
			history: latestHistory,
			activeContest: leadingContest,
			isLeadingContest: true,
			mode: "start",
			releasePartyMarkers,
			catalogue,
			detailsBySlug,
			locale,
			termTracker,
			omitLedBasisPhrase: latestVisibleBasisKind === "ballot_box",
		});
		if (yearsModel.series.length > 0) {
			const heading =
				!yearsModel.isSingleElection && yearsModel.firstYear
					? fill(tr.homeTrendHeading, { kind: t.kinds[latestHistory.kind], year: yearsModel.firstYear })
					: t.kinds[latestHistory.kind];
			const otherKindLinks: HomeTrendKindLink[] = publishedElectionKinds(catalogue)
				.filter((k) => k !== latestHistory.kind)
				.map((kind) => ({
					href: historyPath(locale, kind),
					label: t.kindsShort[kind],
				}));
			trendCard = {
				heading,
				yearsModel,
				primaryHref: historyPath(locale, latestHistory.kind),
				otherKindLinks,
			};
		}
	}

	// 6. Council card.
	const councilVm = council
		? buildCouncilViewModel(council, catalogue, locale, { municipalHistory, releasePartyMarkers })
		: null;

	// 7. Single source line with fold.
	const hasLatestSources = Boolean(latestDetail && latestDetail.sources.length > 0);
	const sourceModel =
		latestDetail && latestDetail.sources.length > 0 ? buildSourceNoticeModel(latestDetail.sources, locale) : null;

	return {
		municipality: catalogue.area.name,
		hasLatestSources,
		nextElection,
		latestElection,
		earlierElections,
		turnoutCard,
		trendCard,
		councilVm,
		sourceModel,
		releaseLicence: catalogue.release.licence,
	};
}
