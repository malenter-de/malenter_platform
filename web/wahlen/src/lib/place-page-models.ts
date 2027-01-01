// Pure view-model builder for PlaceView.astro and its place/* sub-components.
// Turns read-API answers into plain display props so views and components
// never import generated contract types. Zero arithmetic.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import type {
	Catalogue,
	ElectionDetail,
	ElectionKind,
	PartySeries,
	PlaceDetail,
	PlaceList,
	Source,
} from "./api/client.ts";
import type { MarkerShape } from "./chart-types.ts";
import { buildHoistedContestBasis, type CountingBasisModel } from "./counting-basis.ts";
import { buildFactTiles, type FactTileItem } from "./fact-tiles.ts";
import { buildOneVoteSentence, type SentenceModel } from "./finding-sentences.ts";
import { formatCount, isoYear } from "./format.ts";
import { distinctSeriesContests, homePath, placePath, placesPath, seriesContestNotes } from "./pages.ts";
import { buildPartyRowsModel, type PartyRowsModel } from "./party-rows-models.ts";
import { pickLatestPlaceResultForKind } from "./place-latest-result.ts";
import {
	buildPlaceElectionRows,
	buildPlaceMembershipRows,
	formatDistrictNumbers,
	type PlaceElectionRow,
	type PlaceMembershipRow,
} from "./places-view-models.ts";
import { buildSourceNoticeModel, type SourceNoticeModel } from "./source-models.ts";
import { annotateTextWithTerms, createPageTermTracker, type PageTermTracker, type TermTextSegment } from "./terms.ts";
import { buildPlaceYearsModel } from "./years-picture-models.ts";
import type { YearsPictureModel } from "./years-picture-types.ts";

export interface PlaceSwitchOption {
	readonly href: string;
	readonly name: string;
	readonly current: boolean;
}

export interface PlaceKindChip {
	readonly href: string;
	readonly label: string;
	readonly current: boolean;
}

export interface PlaceHeaderModel {
	readonly name: string;
	readonly entitledMetaSegments: readonly TermTextSegment[] | undefined;
	readonly switcherPlaces: readonly PlaceSwitchOption[];
	readonly kindChips: readonly PlaceKindChip[];
}

export interface PlaceContestSwitchItem {
	readonly href: string;
	readonly label: string;
	readonly current: boolean;
}

export interface PlaceLatestCardModel {
	readonly electionSlug: string | null;
	readonly electionTitle: string | null;
	readonly electionHref: string | null;
	readonly contestSwitchItems: readonly PlaceContestSwitchItem[];
	readonly hoistedBasisModel: CountingBasisModel | null;
	readonly factTiles: readonly FactTileItem[];
	readonly partyRowsModel: PartyRowsModel | null;
	readonly smallVotesSentence: SentenceModel | null;
	readonly withheldTurnoutReason: readonly TermTextSegment[] | undefined;
}

export interface PlaceYearsCardModel {
	readonly heading: string;
	readonly yearsModel: YearsPictureModel;
	readonly contestNoteTexts: readonly string[];
}

export interface PlacePageModel {
	readonly slug: string;
	readonly name: string;
	readonly trailItems: { label: string; href: string }[];
	readonly header: PlaceHeaderModel;
	readonly latest: PlaceLatestCardModel;
	readonly years: PlaceYearsCardModel | null;
	readonly electionsFoldSummary: string;
	readonly shownElectionRows: readonly PlaceElectionRow[];
	readonly sourceModel: SourceNoticeModel | null;
	readonly releaseLicence: string;
	readonly membershipRows: readonly PlaceMembershipRow[];
	readonly showInteractiveControls: boolean;
	readonly termTracker: PageTermTracker;
}

export function buildPlacePageModel(options: {
	readonly locale: Locale;
	readonly catalogue: Catalogue;
	readonly detailsBySlug: ReadonlyMap<string, ElectionDetail>;
	readonly placeList: PlaceList;
	readonly placeDetail: PlaceDetail;
	readonly activeKind?: ElectionKind;
	readonly activeContest?: PartySeries["contest"];
	readonly kindExtraKeys?: readonly string[];
	readonly releasePartyMarkers?: ReadonlyMap<string, MarkerShape>;
}): PlacePageModel {
	const {
		locale,
		catalogue,
		detailsBySlug,
		placeList,
		placeDetail,
		activeKind,
		activeContest,
		kindExtraKeys,
		releasePartyMarkers,
	} = options;
	const t = copy[locale];
	const tr = t.findings.trends;
	const termTracker = createPageTermTracker(locale, `place-${placeDetail.slug}`);

	const summaryEntry = placeList.places.find((p) => p.slug === placeDetail.slug);
	const latestElectionRef = summaryEntry
		? catalogue.elections.find((e) => e.slug === summaryEntry.entitled_in)
		: undefined;
	const latestMembership = summaryEntry
		? (placeDetail.membership.find((m) => m.election === summaryEntry.entitled_in) ?? placeDetail.membership.at(-1))
		: placeDetail.membership.at(-1);

	const entitledMetaLine =
		summaryEntry && latestMembership
			? fill(t.place.entitledMeta, {
					entitled: formatCount(summaryEntry.entitled, locale),
					year: latestElectionRef ? isoYear(latestElectionRef.date) : summaryEntry.entitled_in,
					districts: formatDistrictNumbers(latestMembership.unit_numbers, locale),
				})
			: null;

	const defaultKind = placeDetail.kinds[0]?.kind;
	const resolvedKind = activeKind ?? defaultKind;
	const activeKindEntry = resolvedKind
		? (placeDetail.kinds.find((k) => k.kind === resolvedKind) ?? placeDetail.kinds[0])
		: undefined;
	const availableContests = activeKindEntry ? distinctSeriesContests(activeKindEntry.series) : [];
	const resolvedContest =
		activeContest && availableContests.includes(activeContest) ? activeContest : (availableContests[0] ?? "single");
	const contestNotes = seriesContestNotes(activeKindEntry?.notes, activeKindEntry?.series ?? [], resolvedContest);

	const latestResult = resolvedKind
		? pickLatestPlaceResultForKind({
				placeDetail,
				kind: resolvedKind,
				activeContest: resolvedContest,
				catalogue,
				detailsBySlug,
				locale,
			})
		: null;

	const allElectionRows = buildPlaceElectionRows(placeDetail, catalogue, detailsBySlug, locale, resolvedContest);
	const kindElectionRows = resolvedKind ? allElectionRows.filter((r) => r.kind === resolvedKind) : allElectionRows;
	const shownElectionRows = kindElectionRows.length > 0 ? kindElectionRows : allElectionRows;
	const electionsFoldSummary =
		resolvedKind && kindElectionRows.length > 0
			? fill(tr.placeElectionsFold, {
					kindsPlural: t.kindsPlural[resolvedKind],
					place: placeDetail.name,
					count: formatCount(shownElectionRows.length, locale),
				})
			: fill(tr.placeAllElectionsFold, {
					place: placeDetail.name,
					count: formatCount(shownElectionRows.length, locale),
				});

	const membershipRows = buildPlaceMembershipRows(placeDetail, catalogue, locale);

	const trailItems = [
		{ label: t.nav.home, href: homePath(locale) },
		{ label: t.nav.places, href: placesPath(locale) },
		{ label: placeDetail.name, href: placePath(locale, placeDetail.slug) },
	];

	const isDefaultActiveKind = resolvedKind === defaultKind;

	// Annotate running text strictly in DOM order so glossary first-use linking stays exact.
	const entitledMetaSegments = entitledMetaLine ? annotateTextWithTerms(entitledMetaLine, termTracker) : undefined;

	const hoistedBasisModel = latestResult
		? buildHoistedContestBasis({
				contest: latestResult.placeContest,
				detail: latestResult.detail,
				locale,
				termTracker,
			})
		: null;

	const factTiles = latestResult
		? buildFactTiles({
				contest: latestResult.placeContest,
				parties: catalogue.parties,
				elections: catalogue.elections,
				currentDate: latestResult.detail.election.date,
				areaKey: placeDetail.slug,
				electionSlug: latestResult.detail.election.slug,
				locale,
				termTracker,
			})
		: [];
	const hasTurnoutTile = factTiles.some((tile) => tile.kind === "turnout");

	const latestPartyRowsModel = latestResult
		? buildPartyRowsModel({
				contest: latestResult.placeContest,
				areaName: latestResult.detail.area.name,
				areaArs: latestResult.detail.area.ars,
				references: latestResult.detail.references,
				referencesReason: latestResult.detail.references_reason,
				parties: catalogue.parties,
				elections: catalogue.elections,
				currentDate: latestResult.detail.election.date,
				locale,
				isPlaceResult: true,
				otherPlaces: latestResult.comparableOtherPlaces,
				detail: latestResult.detail,
				termTracker,
				idPrefix: `pl-${placeDetail.slug}-${latestResult.detail.election.slug}-${latestResult.placeContest.kind}`,
			})
		: null;

	const smallVotesSentence = latestResult
		? buildOneVoteSentence({
				oneVoteMatters: latestResult.placeContest.findings?.one_vote_matters ?? false,
				validVotes: latestResult.placeContest.turnout.valid,
				placeName: placeDetail.name,
				locale,
				termTracker,
			})
		: null;

	const withheldTurnoutReason =
		latestResult && !hasTurnoutTile && latestResult.placeContest.turnout.turnout_reason
			? annotateTextWithTerms(latestResult.placeContest.turnout.turnout_reason[locale], termTracker)
			: undefined;

	const hoistedGovernsBallotBox = Boolean(hoistedBasisModel?.visible && hoistedBasisModel.kind === "ballot_box");
	const yearsModel = resolvedKind
		? buildPlaceYearsModel({
				placeDetail,
				activeKind: resolvedKind,
				activeContest: resolvedContest,
				isLeadingContest: availableContests.length === 0 || resolvedContest === availableContests[0],
				kindExtraKeys,
				releasePartyMarkers,
				catalogue,
				detailsBySlug,
				locale,
				termTracker,
				omitLedBasisPhrase: hoistedGovernsBallotBox,
			})
		: null;

	const trendHeading = yearsModel
		? `${
				yearsModel.firstYear
					? fill(tr.placeTrendHeadingSince, { place: placeDetail.name, year: yearsModel.firstYear })
					: fill(tr.placeTrendHeadingPlain, { place: placeDetail.name })
			}${availableContests.length > 1 ? ` · ${t.contests[resolvedContest] ?? resolvedContest}` : ""}`
		: "";

	// Strictly kind-scoped sources: only elections of the active kind.
	const activeKindSources: Source[] = [];
	const seenSourceKeys = new Set<string>();
	for (const row of kindElectionRows) {
		const elDetail = detailsBySlug.get(row.slug);
		for (const src of elDetail?.sources ?? []) {
			const k = `${src.sha256}|${src.official_url}`;
			if (seenSourceKeys.has(k)) continue;
			seenSourceKeys.add(k);
			activeKindSources.push(src);
		}
	}
	const shownSources = activeKindSources.length > 0 ? activeKindSources : placeDetail.sources;
	const showInteractiveControls = Boolean(
		(yearsModel && !yearsModel.isSingleElection && yearsModel.series.length > 0) ||
			(latestPartyRowsModel && latestPartyRowsModel.otherPlaces.length > 0) ||
			placeDetail.kinds.length > 1 ||
			availableContests.length > 1,
	);

	const header: PlaceHeaderModel = {
		name: placeDetail.name,
		entitledMetaSegments,
		switcherPlaces:
			placeList.places.length > 1
				? placeList.places.map((other) => ({
						href: placePath(locale, other.slug),
						name: other.name,
						current: other.slug === placeDetail.slug,
					}))
				: [],
		kindChips:
			placeDetail.kinds.length > 1 && resolvedKind
				? placeDetail.kinds.map((entry, idx) => ({
						href: placePath(locale, placeDetail.slug, entry.kind, idx === 0),
						label: t.kindsShort[entry.kind],
						current: entry.kind === resolvedKind,
					}))
				: [],
	};

	const contestSwitchItems: PlaceContestSwitchItem[] =
		availableContests.length > 1 && resolvedKind
			? availableContests.map((contest, idx) => ({
					href: placePath(locale, placeDetail.slug, resolvedKind, isDefaultActiveKind, contest, idx === 0),
					label: t.contests[contest] ?? contest,
					current: contest === resolvedContest,
				}))
			: [];

	const latest: PlaceLatestCardModel = {
		electionSlug: latestResult ? latestResult.detail.election.slug : null,
		electionTitle: latestResult ? latestResult.detail.election.title[locale] : null,
		electionHref: latestResult ? latestResult.electionHref : null,
		contestSwitchItems,
		hoistedBasisModel,
		factTiles,
		partyRowsModel: latestPartyRowsModel,
		smallVotesSentence,
		withheldTurnoutReason,
	};

	const years: PlaceYearsCardModel | null =
		yearsModel && yearsModel.series.length > 0
			? {
					heading: trendHeading,
					yearsModel,
					contestNoteTexts: contestNotes.map((note) => note[locale]),
				}
			: null;

	return {
		slug: placeDetail.slug,
		name: placeDetail.name,
		trailItems,
		header,
		latest,
		years,
		electionsFoldSummary,
		shownElectionRows,
		sourceModel: shownSources.length > 0 ? buildSourceNoticeModel(shownSources, locale) : null,
		releaseLicence: catalogue.release.licence,
		membershipRows,
		showInteractiveControls,
		termTracker,
	};
}
