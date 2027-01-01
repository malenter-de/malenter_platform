// Pure view-model builder for ElectionView.astro and ElectionMethodSection.astro.
// Turns read-API answers into plain display props so views and components never
// import generated contract types. Zero arithmetic.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import type {
	Catalogue,
	ContestResult,
	Council,
	ElectionDetail,
	ElectionRef,
	History,
	PlaceList,
} from "./api/client.ts";
import type { MarkerShape } from "./chart-types.ts";
import { buildHoistedContestBasis, type CountingBasisModel } from "./counting-basis.ts";
import { resolveElectionHistoryLink } from "./election-nav.ts";
import {
	hasSummedValidVotes,
	partitionElectionNotes,
	quietElectionNotes,
	type RenderedElectionNote,
} from "./election-notes.ts";
import { buildFactTiles, type FactTileItem } from "./fact-tiles.ts";
import { formatCount, formatIsoDate, formatPercent, isoYear } from "./format.ts";
import {
	contestDisplayLabel,
	electionContestPath,
	electionPath,
	electionsPath,
	homePath,
	isReferendumKind,
	pickLeadingContestIndex,
} from "./pages.ts";
import { buildPartyRowsModel, type PartyRowsModel } from "./party-rows-models.ts";
import { buildPlacesByPartyModel, type PlacesByPartyModel } from "./places-by-party-models.ts";
import { loadWahlenPortalConfigSync } from "./portal-config.ts";
import { buildSeatsSummaryModel, type SeatsSummaryModel } from "./seats-models.ts";
import { buildSourceNoticeModel, type SourceNoticeModel } from "./source-models.ts";
import { annotateTextWithTerms, createPageTermTracker, type PageTermTracker, type TermTextSegment } from "./terms.ts";
import {
	buildElectionTitleIndex,
	buildOverallResultsCsv,
	buildPlacesTable,
	buildSeatsCsv,
	type PlacesTableModel,
	pickContest,
} from "./view-models.ts";

export interface ElectionCheckDisplayItem {
	readonly label: string;
	readonly reasonText: string | null;
	readonly reasonForeignLang: boolean;
}

export interface ElectionMethodSectionModel {
	readonly sourceModel: SourceNoticeModel;
	readonly releaseLicence: string;
	readonly hasChecks: boolean;
	readonly checksSummary: string;
	readonly failedChecks: readonly ElectionCheckDisplayItem[];
	readonly partialChecks: readonly ElectionCheckDisplayItem[];
	readonly notComparedChecks: readonly ElectionCheckDisplayItem[];
	readonly passedCheckLabelsText: string | null;
	readonly methodBody: string;
	readonly showComparisonNote: boolean;
	readonly provenanceNotes: readonly RenderedElectionNote[];
	readonly placesEmptyNote: string | null;
}

export interface ElectionContestSwitchItem {
	readonly href: string;
	readonly label: string;
	readonly current: boolean;
}

export interface ElectionPageModel {
	readonly slug: string;
	readonly dateFormatted: string;
	readonly areaName: string;
	readonly title: string;
	readonly statusBadge: string | null;
	readonly isRound2: boolean;
	readonly coverageBadge: string | null;
	readonly currentYear: string;
	readonly prevHref: string | null;
	readonly prevShortLabel: string | null;
	readonly nextHref: string | null;
	readonly nextShortLabel: string | null;
	readonly historyLink: { readonly href: string; readonly label: string } | null;
	readonly showDirectVotesLink: boolean;
	readonly trailItems: { label: string; href: string }[];
	readonly hasActiveContest: boolean;
	readonly activeContestTitleSegments: readonly TermTextSegment[];
	readonly contestSwitchItems: readonly ElectionContestSwitchItem[];
	readonly contestQuestion: string | null;
	readonly hoistedBasisModel: CountingBasisModel | null;
	readonly readingNote: RenderedElectionNote | null;
	readonly readingNoteSegments: readonly TermTextSegment[] | null;
	readonly factTiles: readonly FactTileItem[];
	readonly partyRowsModel: PartyRowsModel | null;
	readonly votersFallbackSegments: readonly TermTextSegment[] | undefined;
	readonly withCardSegments: readonly TermTextSegment[] | undefined;
	readonly ballotsSegments: readonly TermTextSegment[] | undefined;
	readonly validAddedUp: boolean;
	readonly fallbackCsv: { readonly csvHref: string; readonly csvFileName: string } | null;
	readonly seatsModel: SeatsSummaryModel | null;
	readonly seatsSummaryLine: string | null;
	readonly seatsMunicipalNote: string | null;
	readonly seatsMunicipalNoteSegments: readonly TermTextSegment[] | undefined;
	readonly seatsCsv: { readonly csvHref: string; readonly csvFileName: string } | null;
	readonly placesModel: PlacesTableModel | null;
	readonly placesByPartyModel: PlacesByPartyModel | null;
	readonly isCandidateContest: boolean;
	readonly missingYardstickSegments: readonly TermTextSegment[] | undefined;
	readonly csvIncludesFoldedSegments: readonly TermTextSegment[] | undefined;
	readonly methodSection: ElectionMethodSectionModel;
	readonly termTracker: PageTermTracker;
}

type CheckItem = ElectionDetail["checks"][number];

function buildMethodSectionModel(options: {
	readonly locale: Locale;
	readonly detail: ElectionDetail;
	readonly activeContest: ContestResult | null;
	readonly placesModel: PlacesTableModel | null;
	readonly hasUnresolvedDistricts: boolean;
	readonly provenanceNotes: readonly RenderedElectionNote[];
	readonly placesEmptyNote: string | null;
}): ElectionMethodSectionModel {
	const { locale, detail, activeContest, placesModel, hasUnresolvedDistricts, provenanceNotes, placesEmptyNote } =
		options;
	const t = copy[locale];

	const isNotComparedCheck = (check: CheckItem): boolean => check.status === "not_compared" || check.passed === null;
	const isPartialCheck = (check: CheckItem): boolean =>
		!isNotComparedCheck(check) &&
		(check.status === "partial" || (check.passed === true && Boolean(check.reason || check.note)));
	const passedChecks = detail.checks.filter((c) => !isNotComparedCheck(c) && !isPartialCheck(c) && c.passed === true);
	const partialChecks = detail.checks.filter(isPartialCheck);
	const failedChecks = detail.checks.filter((c) => !isNotComparedCheck(c) && c.passed === false);
	const notComparedChecks = detail.checks.filter(isNotComparedCheck);

	const toDisplayCheck = (check: CheckItem): ElectionCheckDisplayItem => ({
		label: t.election.checkNames[check.name] ?? check.name,
		reasonText: check.reason ? check.reason[locale] : check.note ? check.note : null,
		reasonForeignLang: !check.reason && Boolean(check.note) && locale === "de",
	});

	let checksSummary: string;
	if (failedChecks.length === 0) {
		if (partialChecks.length === 0 && notComparedChecks.length === 0) {
			checksSummary = fill(t.election.checksPassed, { count: detail.checks.length });
		} else if (partialChecks.length > 0 && notComparedChecks.length === 0) {
			checksSummary =
				passedChecks.length > 0
					? fill(t.election.checksPassedWithPartial, {
							passed: passedChecks.length,
							count: detail.checks.length,
							partial: partialChecks.length,
						})
					: fill(t.election.checksOnlyPartial, {
							partial: partialChecks.length,
							count: detail.checks.length,
						});
		} else if (partialChecks.length === 0) {
			checksSummary =
				passedChecks.length > 0
					? fill(t.election.checksPassedWithNotCompared, {
							passed: passedChecks.length,
							count: detail.checks.length,
							notCompared: notComparedChecks.length,
						})
					: fill(t.election.checksOnlyNotCompared, {
							notCompared: notComparedChecks.length,
							count: detail.checks.length,
						});
		} else {
			checksSummary =
				passedChecks.length > 0
					? fill(t.election.checksPassedWithPartialAndNotCompared, {
							passed: passedChecks.length,
							count: detail.checks.length,
							partial: partialChecks.length,
							notCompared: notComparedChecks.length,
						})
					: fill(t.election.checksPartialAndNotCompared, {
							partial: partialChecks.length,
							count: detail.checks.length,
							notCompared: notComparedChecks.length,
						});
		}
	} else if (partialChecks.length === 0 && notComparedChecks.length === 0) {
		checksSummary = fill(t.election.checksFailed, { failed: failedChecks.length, count: detail.checks.length });
	} else if (partialChecks.length > 0 && notComparedChecks.length === 0) {
		checksSummary = fill(t.election.checksFailedWithPartial, {
			failed: failedChecks.length,
			count: detail.checks.length,
			partial: partialChecks.length,
		});
	} else if (partialChecks.length === 0) {
		checksSummary = fill(t.election.checksFailedWithNotCompared, {
			failed: failedChecks.length,
			count: detail.checks.length,
			notCompared: notComparedChecks.length,
		});
	} else {
		checksSummary = fill(t.election.checksFailedWithPartialAndNotCompared, {
			failed: failedChecks.length,
			count: detail.checks.length,
			partial: partialChecks.length,
			notCompared: notComparedChecks.length,
		});
	}

	const methodBody = !activeContest
		? detail.seats
			? t.election.methodSeatsOnlyNote
			: t.election.methodNoFiguresNote
		: detail.election.coverage === "share_only"
			? t.election.methodShareOnlyNote
			: placesModel
				? placesModel.hasMixedBases
					? t.election.methodMixedPlacesNote
					: placesModel.basis === "without_postal"
						? t.election.methodWithoutPostalNote
						: placesModel.basis === "ballot_box"
							? placesModel.missingYardstickNote
								? t.election.methodBallotBoxNoYardstickNote
								: t.election.methodBallotBoxNote
							: placesModel.basis === "unknown"
								? t.election.methodUnknownPlacesNote
								: t.election.methodAllNote
				: hasUnresolvedDistricts
					? activeContest.turnout.basis === "without_postal"
						? t.election.methodUnresolvedWithoutPostalNote
						: t.election.methodUnresolvedPlacesNote
					: activeContest.turnout.basis === "without_postal"
						? t.election.methodWithoutPostalNote
						: activeContest.turnout.basis === "unknown"
							? t.election.methodMunicipalityUnknownNote
							: t.election.methodMunicipalityAllNote;

	return {
		sourceModel: buildSourceNoticeModel(detail.sources, locale),
		releaseLicence: detail.release.licence,
		hasChecks: detail.checks.length > 0,
		checksSummary,
		failedChecks: failedChecks.map(toDisplayCheck),
		partialChecks: partialChecks.map(toDisplayCheck),
		notComparedChecks: notComparedChecks.map(toDisplayCheck),
		passedCheckLabelsText:
			passedChecks.length > 0
				? `${passedChecks.map((chk) => t.election.checkNames[chk.name] ?? chk.name).join(", ")}.`
				: null,
		methodBody,
		showComparisonNote: activeContest !== null,
		provenanceNotes,
		placesEmptyNote,
	};
}

export function buildElectionPageModel(options: {
	readonly locale: Locale;
	readonly catalogue: Catalogue;
	readonly detail: ElectionDetail;
	readonly history?: History;
	readonly placeList?: PlaceList;
	readonly contestKind?: ContestResult["kind"];
	readonly contestIndex?: number;
	readonly council?: Council | null;
	readonly hasDirectVotes?: boolean;
	readonly releasePartyMarkers?: ReadonlyMap<string, MarkerShape>;
}): ElectionPageModel {
	const {
		locale,
		catalogue,
		detail,
		history,
		placeList,
		contestKind,
		contestIndex,
		council = null,
		hasDirectVotes = false,
		releasePartyMarkers,
	} = options;
	const t = copy[locale];
	const termTracker = createPageTermTracker(locale, `election-${detail.election.slug}`);
	const validAddedUp = hasSummedValidVotes(detail);

	const activeContest = pickContest(detail, contestKind, contestIndex);
	const activeIndex = activeContest
		? (contestIndex ?? detail.result.indexOf(activeContest))
		: pickLeadingContestIndex(detail.result);
	const titleIndex = buildElectionTitleIndex(catalogue.elections, locale);
	const linkedPlaceSlugs = new Set((placeList?.places ?? []).map((p) => p.slug));
	const placesModel = activeContest
		? buildPlacesTable(detail, activeContest, catalogue.parties, locale, activeIndex, linkedPlaceSlugs)
		: null;
	const fallbackCsv =
		activeContest && !placesModel ? buildOverallResultsCsv(detail, activeContest, locale, activeIndex) : null;
	const seatsCsv = detail.seats ? buildSeatsCsv(detail, locale) : null;
	const portal = loadWahlenPortalConfigSync();
	const hasUnits = detail.units.length > 0;
	const hasUnresolvedDistricts = hasUnits && detail.election.coverage === "districts";
	const hasMultiDistrictPlace = detail.places.some((p) => p.unit_numbers.length > 1);
	const isCandidateContest =
		activeContest !== null &&
		activeContest.options.length > 0 &&
		activeContest.options.every((opt) => opt.kind === "candidate");

	const currentYear = isoYear(detail.election.date);
	const prevRef = detail.previous ? catalogue.elections.find((e) => e.slug === detail.previous) : undefined;
	const nextRef = detail.next ? catalogue.elections.find((e) => e.slug === detail.next) : undefined;
	// Two rounds in one year are told apart by the round, so the line stays short.
	const shortLabel = (ref: ElectionRef | undefined, slug: string | null | undefined): string | null => {
		if (!ref) return slug ? (titleIndex.get(slug) ?? slug) : null;
		const year = isoYear(ref.date);
		if (year !== currentYear) return year;
		if (ref.round === detail.election.round) return ref.title[locale];
		return ref.round === 2 ? t.elections.roundSecond : t.elections.roundFirst;
	};
	const prevShortLabel = shortLabel(prevRef, detail.previous);
	const nextShortLabel = shortLabel(nextRef, detail.next);

	const isRef = isReferendumKind(detail.election.kind);
	const historyLink = !isRef ? resolveElectionHistoryLink({ detail, activeContest, history, council, locale }) : null;

	const trailItems = [
		{ label: t.nav.home, href: homePath(locale) },
		{ label: t.nav.elections, href: electionsPath(locale) },
		{ label: detail.election.title[locale], href: electionPath(locale, detail.election.slug) },
	];

	const turnout = activeContest?.turnout ?? null;

	// Annotate running text strictly in DOM order so first-use glossary linking matches <main>.
	const hoistedBasisModel = buildHoistedContestBasis({ contest: activeContest, detail, locale, termTracker });

	const { visible: readingNote, folded: foldedNotes } = quietElectionNotes(
		partitionElectionNotes(detail, locale),
		Boolean(hoistedBasisModel?.visible),
	);
	const readingNoteSegments = readingNote ? annotateTextWithTerms(readingNote.text, termTracker) : null;

	const factTiles = activeContest
		? buildFactTiles({
				contest: activeContest,
				parties: catalogue.parties,
				elections: catalogue.elections,
				currentDate: detail.election.date,
				areaKey: detail.area.ars,
				electionSlug: detail.election.slug,
				locale,
				termTracker,
			})
		: [];
	const hasTurnoutTile = factTiles.some((tile) => tile.kind === "turnout");

	const partyRowsModel = activeContest
		? buildPartyRowsModel({
				contest: activeContest,
				areaName: detail.area.name,
				areaArs: detail.area.ars,
				references: detail.references,
				referencesReason: detail.references_reason,
				parties: catalogue.parties,
				elections: catalogue.elections,
				currentDate: detail.election.date,
				locale,
				detail,
				showPpFold: true,
				termTracker,
				idPrefix: `el-${detail.election.slug}-${activeContest.kind}`,
			})
		: null;

	// Compact secondary turnout figures that do not duplicate the turnout tile.
	const votersFallbackText =
		turnout && !hasTurnoutTile && turnout.voters !== null
			? fill(t.election.turnoutVotersOnly, { voters: formatCount(turnout.voters, locale) })
			: null;
	const withCardText =
		turnout && turnout.with_card_percent !== null
			? fill(t.election.turnoutWithCardSentence, { percent: formatPercent(turnout.with_card_percent, locale) })
			: turnout && turnout.with_card !== null
				? fill(t.election.turnoutWithCardCountOnly, { count: formatCount(turnout.with_card, locale) })
				: null;
	const ballotsText =
		turnout && turnout.invalid !== null && turnout.valid !== null
			? fill(t.election.turnoutInvalidSentence, {
					invalid: formatCount(turnout.invalid, locale),
					valid: formatCount(turnout.valid, locale),
				})
			: turnout && turnout.invalid !== null
				? fill(t.election.turnoutInvalidOnly, { invalid: formatCount(turnout.invalid, locale) })
				: turnout && turnout.valid !== null
					? fill(t.election.turnoutValidOnly, { valid: formatCount(turnout.valid, locale) })
					: null;

	const votersFallbackSegments = votersFallbackText
		? annotateTextWithTerms(votersFallbackText, termTracker)
		: undefined;
	const withCardSegments = withCardText ? annotateTextWithTerms(withCardText, termTracker) : undefined;
	const ballotsSegments = ballotsText ? annotateTextWithTerms(ballotsText, termTracker) : undefined;

	const seatsMunicipalNote =
		detail.seats && detail.election.kind === "municipal_council" ? (portal.seatsMunicipalNote?.[locale] ?? null) : null;
	const seatsMunicipalNoteSegments = seatsMunicipalNote
		? annotateTextWithTerms(seatsMunicipalNote, termTracker)
		: undefined;

	const seatsModel = detail.seats
		? buildSeatsSummaryModel({
				seats: detail.seats,
				parties: catalogue.parties,
				locale,
				municipalHistory: detail.election.kind === "municipal_council" ? history : undefined,
				releasePartyMarkers,
			})
		: null;
	const seatsSummaryLine = detail.seats
		? fill(t.election.seatsSummary, {
				total: detail.seats.total,
				majority: detail.seats.majority,
			})
		: null;

	const placesByPartyModel =
		activeContest && placesModel
			? buildPlacesByPartyModel({
					detail,
					activeContest,
					activeContestIndex: activeIndex,
					catalogue,
					locale,
					linkedPlaceSlugs,
					hasMultiDistrictPlace,
					isCandidateContest,
					termTracker,
					governedByBasisKind: hoistedBasisModel?.visible ? hoistedBasisModel.kind : null,
				})
			: null;

	const missingYardstickSegments = placesModel?.missingYardstickNote
		? annotateTextWithTerms(placesModel.missingYardstickNote, termTracker)
		: undefined;
	const csvIncludesFoldedSegments = placesModel?.csvIncludesFolded
		? annotateTextWithTerms(t.election.csvIncludesFoldedNote, termTracker)
		: undefined;

	const placesEmptyNote =
		// Without any place the method sentence in the same fold already says so.
		!placesModel && activeContest && detail.places.length > 0 ? t.election.placesEmptyContest : null;

	const activeContestTitle =
		detail.result.length > 1 && activeContest
			? `${t.election.resultHeading} · ${contestDisplayLabel(detail.result, activeIndex, locale)}`
			: t.election.resultHeading;
	const activeContestTitleSegments = annotateTextWithTerms(activeContestTitle, termTracker);

	const contestSwitchItems: ElectionContestSwitchItem[] =
		detail.result.length > 1
			? detail.result.map((_contest, idx) => ({
					href: electionContestPath(locale, detail.election.slug, detail.result, idx),
					label: contestDisplayLabel(detail.result, idx, locale),
					current: idx === activeIndex,
				}))
			: [];

	const methodSection = buildMethodSectionModel({
		locale,
		detail,
		activeContest,
		placesModel,
		hasUnresolvedDistricts,
		provenanceNotes: foldedNotes,
		placesEmptyNote,
	});

	return {
		slug: detail.election.slug,
		dateFormatted: formatIsoDate(detail.election.date, locale),
		areaName: detail.area.name,
		title: detail.election.title[locale],
		statusBadge:
			detail.election.result_status !== "final"
				? (t.status[detail.election.result_status] ?? detail.election.result_status)
				: null,
		isRound2: detail.election.round === 2,
		coverageBadge: !activeContest ? (t.coverage[detail.election.coverage] ?? detail.election.coverage) : null,
		currentYear,
		prevHref: detail.previous ? electionPath(locale, detail.previous) : null,
		prevShortLabel,
		nextHref: detail.next ? electionPath(locale, detail.next) : null,
		nextShortLabel,
		historyLink,
		showDirectVotesLink: isRef && hasDirectVotes,
		trailItems,
		hasActiveContest: activeContest !== null,
		activeContestTitleSegments,
		contestSwitchItems,
		contestQuestion: activeContest?.question ?? null,
		hoistedBasisModel,
		readingNote,
		readingNoteSegments,
		factTiles,
		partyRowsModel,
		votersFallbackSegments,
		withCardSegments,
		ballotsSegments,
		validAddedUp,
		fallbackCsv,
		seatsModel,
		seatsSummaryLine,
		seatsMunicipalNote,
		seatsMunicipalNoteSegments,
		seatsCsv,
		placesModel,
		placesByPartyModel,
		isCandidateContest,
		missingYardstickSegments,
		csvIncludesFoldedSegments,
		methodSection,
		termTracker,
	};
}
