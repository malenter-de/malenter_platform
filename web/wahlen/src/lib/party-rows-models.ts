// Pure zero-arithmetic view-model builder for PartyRows (P2):
// - Party rows with one chosen comparison (native radio group), zero-JS default.
// - Start & Election: previous election first, then comparable reference areas.
// - Place: municipality first, then comparable reference areas, then previous election.
// - A comparison on a different counting basis is never offered.
// - One tick on the bar, one comparison figure beside it.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	ContestResult,
	ElectionDetail,
	ElectionRef,
	ElectionReference,
	OptionResult,
	Party,
} from "./api/client.ts";
import {
	buildCountingBasisModel,
	type CountingBasisModel,
	extractBallotBoxExamplePair,
	mergeReasonTexts,
} from "./counting-basis.ts";
import { buildVanishedSentence, resolveComparisonRefLabel, type SentenceModel } from "./finding-sentences.ts";
import { formatCount, formatPercent, formatSharePercent, formatSignedCount, formatSignedDecimal } from "./format.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";
import {
	type BarScaleMax,
	computePartyRowsLayout,
	type PartyRowGeometryInput,
	type PartyRowsLayout,
} from "./party-rows-layout.ts";
import type { ComparableOtherPlace } from "./place-latest-result.ts";
import { isNewPartyReason } from "./series-tables.ts";
import { annotateTextWithTerms, type PageTermTracker, type TermTextSegment } from "./terms.ts";
import { optionLookupKey } from "./view-models.ts";

export type ComparisonModeKind = "previous" | "municipality" | "reference" | "other_place";

export interface PartyRowsOtherPlaceOption {
	readonly slug: string;
	readonly name: string;
	readonly announceText: string;
}

export interface PartyComparisonMode {
	readonly id: string;
	readonly kind: ComparisonModeKind;
	readonly radioLabel: string;
	readonly columnLabel: string;
	readonly columnLabelSegments?: readonly TermTextSegment[];
	readonly captionText: string;
	readonly allianceNote: string | null;
	readonly allianceNoteSegments?: readonly TermTextSegment[];
}

export interface PartyRowComparisonCell {
	readonly status: "value" | "votes_only" | "new" | "not_stated" | "none";
	readonly primaryText: string;
	readonly secondaryText: string | null;
	readonly tickValue: number | null;
	readonly srText: string;
}

export interface PartyRowItem {
	readonly id: string;
	readonly shortName: string;
	readonly fullName: string;
	readonly isAbbreviated: boolean;
	readonly colourClass: string;
	readonly shareValue: number | null;
	readonly shareText: string;
	readonly votesText: string;
	readonly comparisons: readonly PartyRowComparisonCell[];
	readonly otherPlaceCells: readonly PartyRowComparisonCell[];
	readonly folded: boolean;
}

export interface UncomparedOptionNote {
	readonly optionName: string;
	readonly reason: string;
	readonly reasonSegments?: readonly TermTextSegment[];
}

export interface PartyRowsModel {
	readonly idPrefix: string;
	readonly barScaleMax: BarScaleMax;
	readonly layout: PartyRowsLayout;
	readonly countingBasis: CountingBasisModel;
	readonly votesPerVoterNote: string | null;
	readonly votesPerVoterSegments?: readonly TermTextSegment[];
	readonly hasPreviousComparison: boolean;
	readonly comparisonModes: readonly PartyComparisonMode[];
	readonly otherPlaces: readonly PartyRowsOtherPlaceOption[];
	readonly noComparisonReason: string | null;
	readonly noComparisonSegments?: readonly TermTextSegment[];
	readonly referencesReason: string | null;
	readonly referencesReasonSegments?: readonly TermTextSegment[];
	readonly visibleRows: readonly PartyRowItem[];
	readonly foldedRows: readonly PartyRowItem[];
	readonly foldedSummary: string | null;
	readonly uncomparedReasons: readonly UncomparedOptionNote[];
	readonly foldedUncomparedReasons: readonly UncomparedOptionNote[];
	readonly vanishedSentence: SentenceModel | null;
	readonly showPpFold: boolean;
	readonly ppFoldSegments?: readonly TermTextSegment[];
}

function formatVotesUnit(votes: number | null, locale: Locale): string {
	const te = copy[locale].election;
	if (votes === null) return te.notReported;
	const unit = votes === 1 ? te.voteSingular : te.votesUnit;
	return `${formatCount(votes, locale)}\u00A0${unit}`;
}

function formatSignedVotes(votes: number, locale: Locale): string {
	const te = copy[locale].election;
	const unit = votes === 1 || votes === -1 ? te.voteSingular : te.votesUnit;
	return `${formatSignedCount(votes, locale)}\u00A0${unit}`;
}

function formatShortName(opt: OptionResult): string {
	return opt.printed_short ?? opt.printed_name;
}

function hasExtraNewContext(reason: { de: string; en: string }): boolean {
	return /[;:,()]/.test(reason.de) || /[;:,()]/.test(reason.en);
}

function collectNoComparisonReason(contest: ContestResult, locale: Locale): string {
	let firstFallback: string | null = null;
	for (const opt of contest.options) {
		const r = opt.comparison?.reason;
		if (!r) continue;
		if (!isNewPartyReason(r)) return r[locale];
		if (firstFallback === null) firstFallback = r[locale];
	}
	if (contest.findings?.change_reason) return contest.findings.change_reason[locale];
	return firstFallback ?? copy[locale].findings.rows.noComparisonFallback;
}

function buildPreviousCell(opt: OptionResult, refLabel: string | null, locale: Locale): PartyRowComparisonCell {
	const fr = copy[locale].findings.rows;
	const cmp = opt.comparison;

	if (cmp && cmp.points !== null) {
		const signed = formatSignedDecimal(cmp.points, locale);
		const prevShare = cmp.previous_share_percent ?? null;
		const shareText = prevShare !== null ? formatPercent(prevShare, locale) : null;
		const secondaryText = !shareText
			? null
			: refLabel
				? fill(fr.cmpPreviousSub, { ref: refLabel, share: shareText })
				: fill(fr.cmpPreviousSubPlain, { share: shareText });
		const srPoints = refLabel ? fill(fr.srPointsSince, { ref: refLabel }) : fr.srPointsPlain;
		const srShare = prevShare !== null ? `, ${formatPercent(prevShare, locale)}` : "";
		return {
			status: "value",
			primaryText: signed,
			secondaryText,
			tickValue: prevShare,
			srText: `${signed} ${srPoints}${srShare}`,
		};
	}

	if (cmp && cmp.votes !== null) {
		const signed = formatSignedVotes(cmp.votes, locale);
		return {
			status: "votes_only",
			primaryText: signed,
			secondaryText: null,
			tickValue: null,
			srText: signed,
		};
	}

	if (cmp && isNewPartyReason(cmp.reason)) {
		const sub = refLabel ? fill(fr.newSubSince, { ref: refLabel }) : fr.newSubPlain;
		return {
			status: "new",
			primaryText: fr.newWord,
			secondaryText: null,
			tickValue: null,
			srText: `${fr.newWord}, ${sub}`,
		};
	}

	if (cmp?.reason) {
		return {
			status: "not_stated",
			primaryText: "–",
			secondaryText: null,
			tickValue: null,
			srText: fr.noComparisonWord,
		};
	}

	return {
		status: "none",
		primaryText: "–",
		secondaryText: null,
		tickValue: null,
		srText: fr.noComparisonWord,
	};
}

function buildAreaCell(opt: OptionResult, areaKey: string, areaName: string, locale: Locale): PartyRowComparisonCell {
	const fr = copy[locale].findings.rows;
	const shortName = formatShortName(opt);
	const ag = opt.against?.find((a) => a.area_key === areaKey);

	if (ag && ag.share_percent !== null) {
		const shareText = formatPercent(ag.share_percent, locale);
		const aliasName = ag.name && ag.name !== shortName ? ag.name : null;
		const primaryText = ag.points !== null ? formatSignedDecimal(ag.points, locale) : shareText;
		const secondaryText =
			ag.points !== null
				? aliasName
					? fill(fr.cmpAliasShareSub, { alias: aliasName, share: shareText })
					: fill(fr.cmpShareSub, { share: shareText })
				: aliasName;
		const aliasSr = aliasName ? ` ${aliasName}` : "";
		const srText =
			ag.points !== null
				? `${primaryText} ${fr.srPointsPlain}, ${areaName}${aliasSr} ${shareText}`
				: `${areaName}${aliasSr} ${shareText}`;
		return {
			status: "value",
			primaryText,
			secondaryText,
			tickValue: ag.share_percent,
			srText,
		};
	}

	return {
		status: "not_stated",
		primaryText: "–",
		secondaryText: null,
		tickValue: null,
		srText: fr.noComparisonWord,
	};
}

function buildOtherPlaceCell(
	otherOpt: OptionResult | undefined,
	otherName: string,
	locale: Locale,
): PartyRowComparisonCell {
	const fr = copy[locale].findings.rows;
	if (otherOpt && otherOpt.share_percent !== null) {
		const shareText = formatPercent(otherOpt.share_percent, locale);
		return {
			status: "value",
			primaryText: shareText,
			secondaryText: otherName,
			tickValue: otherOpt.share_percent,
			srText: `${otherName} ${shareText}`,
		};
	}
	return {
		status: "not_stated",
		primaryText: "–",
		secondaryText: otherName,
		tickValue: null,
		srText: `${otherName}: ${fr.noComparisonWord}`,
	};
}

/** Build the complete PartyRows view model and its shared bar-and-tick geometry. */
export function buildPartyRowsModel(params: {
	readonly contest: ContestResult;
	readonly areaName: string;
	readonly areaArs: string;
	readonly references: readonly ElectionReference[];
	readonly referencesReason?: { de: string; en: string } | null;
	readonly parties: readonly Party[];
	readonly elections: readonly ElectionRef[];
	readonly currentDate: string;
	readonly locale: Locale;
	readonly isPlaceResult?: boolean;
	readonly otherPlaces?: readonly ComparableOtherPlace[];
	readonly showPpFold?: boolean;
	readonly termTracker?: PageTermTracker;
	readonly detail?: ElectionDetail;
	readonly idPrefix?: string;
}): PartyRowsModel {
	const {
		contest,
		areaName,
		areaArs,
		references,
		referencesReason = null,
		parties,
		elections,
		currentDate,
		locale,
		isPlaceResult = false,
		otherPlaces = [],
		showPpFold = false,
		termTracker,
		detail,
		idPrefix,
	} = params;

	const t = copy[locale];
	const fr = t.findings.rows;
	const partyMap = indexParties(parties);
	const options = contest.options;

	const changeState = contest.findings?.change_state;
	const hasPreviousComparison =
		(changeState !== undefined && changeState !== "not_compared") ||
		options.some((o) => o.comparison && (o.comparison.points !== null || o.comparison.votes !== null));
	const comparedWith =
		contest.findings?.compared_with ?? options.find((o) => o.comparison?.with)?.comparison?.with ?? null;
	const refLabel = resolveComparisonRefLabel(comparedWith, currentDate, elections, locale);

	// Check which areas actually have comparable same-basis values in `against`.
	const hasMunicipalityComparison =
		isPlaceResult && options.some((o) => o.against?.some((a) => a.area_key === areaArs && a.share_percent !== null));

	const activeReferenceAreas: { readonly ref: ElectionReference; readonly allianceNote: string | null }[] = [];
	const allianceNotesForBasis: string[] = [];
	const seenAlliance = new Set<string>();

	for (const ref of references) {
		const hasComparable = options.some((o) =>
			o.against?.some((a) => a.area_key === ref.area.key && a.share_percent !== null),
		);
		if (!hasComparable) continue;

		const reasonTexts: string[] = [];
		for (const opt of options) {
			const ag = opt.against?.find((a) => a.area_key === ref.area.key);
			if (ag && ag.share_percent !== null && ag.reason) reasonTexts.push(ag.reason[locale]);
		}
		if (ref.reason) reasonTexts.push(ref.reason[locale]);
		const modeAlliance = mergeReasonTexts(reasonTexts);
		if (modeAlliance && !seenAlliance.has(modeAlliance)) {
			seenAlliance.add(modeAlliance);
			allianceNotesForBasis.push(modeAlliance);
		}
		activeReferenceAreas.push({ ref, allianceNote: modeAlliance });
	}

	// Build ordered comparison modes:
	// - Place: municipality first, then reference areas, then previous election.
	// - Start & Election: previous election first, then reference areas.
	const comparisonModes: PartyComparisonMode[] = [];
	const modeBuilders: ((opt: OptionResult) => PartyRowComparisonCell)[] = [];

	const addPreviousMode = () => {
		if (!hasPreviousComparison) return;
		const hasPrevPoints = options.some((o) => o.comparison && o.comparison.points !== null);
		const columnLabel = hasPrevPoints
			? refLabel
				? fill(fr.cmpColPrevPoints, { ref: refLabel })
				: fr.cmpColPrevPointsPlain
			: refLabel
				? fill(fr.cmpColPrevVotes, { ref: refLabel })
				: fr.cmpColPrevVotesPlain;
		comparisonModes.push({
			id: "previous",
			kind: "previous",
			radioLabel: refLabel ? fill(fr.cmpModeElection, { ref: refLabel }) : fr.cmpModePrevPlain,
			columnLabel,
			captionText: refLabel ? fill(fr.cmpCapPrevious, { ref: refLabel }) : fr.cmpCapPreviousPlain,
			allianceNote: null,
		});
		modeBuilders.push((opt) => buildPreviousCell(opt, refLabel, locale));
	};

	const addMunicipalityMode = () => {
		if (!hasMunicipalityComparison) return;
		const hasAreaPoints = options.some((o) => o.against?.some((a) => a.area_key === areaArs && a.points !== null));
		comparisonModes.push({
			id: `area-${areaArs}`,
			kind: "municipality",
			radioLabel: areaName,
			columnLabel: hasAreaPoints
				? fill(fr.cmpColAreaPoints, { area: areaName })
				: fill(fr.cmpColAreaShare, { area: areaName }),
			captionText: fill(fr.cmpCapArea, { area: areaName }),
			allianceNote: null,
		});
		modeBuilders.push((opt) => buildAreaCell(opt, areaArs, areaName, locale));
	};

	const addReferenceModes = () => {
		for (const { ref, allianceNote } of activeReferenceAreas) {
			const name = ref.area.name[locale];
			const hasAreaPoints = options.some((o) =>
				o.against?.some((a) => a.area_key === ref.area.key && a.points !== null),
			);
			comparisonModes.push({
				id: `area-${ref.area.key}`,
				kind: "reference",
				radioLabel: name,
				columnLabel: hasAreaPoints
					? fill(fr.cmpColAreaPoints, { area: name })
					: fill(fr.cmpColAreaShare, { area: name }),
				captionText: fill(fr.cmpCapArea, { area: name }),
				allianceNote,
			});
			modeBuilders.push((opt) => buildAreaCell(opt, ref.area.key, name, locale));
		}
	};

	const activeOtherPlaces = isPlaceResult ? otherPlaces : [];
	const otherPlaceMaps = activeOtherPlaces.map((op) => ({
		slug: op.slug,
		name: op.name,
		byKey: new Map(op.contest.options.map((o) => [optionLookupKey(o), o])),
	}));

	const addOtherPlaceMode = () => {
		if (activeOtherPlaces.length === 0) return;
		comparisonModes.push({
			id: "other-place",
			kind: "other_place",
			radioLabel: fr.cmpModeOtherPlace,
			columnLabel: fr.cmpColOtherPlace,
			captionText: fr.cmpCapOtherPlace,
			allianceNote: null,
		});
		modeBuilders.push(() => ({
			status: "none",
			primaryText: "–",
			secondaryText: null,
			tickValue: null,
			srText: fr.noComparisonWord,
		}));
	};

	if (isPlaceResult) {
		addMunicipalityMode();
		addReferenceModes();
		addPreviousMode();
		addOtherPlaceMode();
	} else {
		addPreviousMode();
		addReferenceModes();
	}

	const uncomparedReasons: UncomparedOptionNote[] = [];
	const foldedUncomparedReasons: UncomparedOptionNote[] = [];

	const mapOption = (opt: OptionResult, idx: number): PartyRowItem => {
		const shortName = formatShortName(opt);
		const cmp = opt.comparison;

		if (hasPreviousComparison && cmp && cmp.points === null && cmp.reason) {
			if (!isNewPartyReason(cmp.reason) || hasExtraNewContext(cmp.reason)) {
				const target = opt.folded ? foldedUncomparedReasons : uncomparedReasons;
				target.push({ optionName: shortName, reason: cmp.reason[locale] });
			}
		}

		const key = optionLookupKey(opt);
		return {
			id: `opt-${idx}`,
			shortName,
			fullName: opt.printed_name,
			isAbbreviated: shortName !== opt.printed_name,
			colourClass: resolvePartyColourClass(opt.party_key, partyMap),
			shareValue: opt.share_percent,
			shareText: formatSharePercent(opt.share_percent, opt.votes, locale),
			votesText: formatVotesUnit(opt.votes, locale),
			comparisons: modeBuilders.map((fn) => fn(opt)),
			otherPlaceCells: otherPlaceMaps.map((op) => buildOtherPlaceCell(op.byKey.get(key), op.name, locale)),
			folded: opt.folded,
		};
	};

	const allRows = options.map(mapOption);
	const visibleRows = allRows.filter((r) => !r.folded);
	const foldedRows = allRows.filter((r) => r.folded);

	const toGeom = (r: PartyRowItem): PartyRowGeometryInput => ({
		id: r.id,
		value: r.shareValue,
		tickValues: r.comparisons.map((c) => c.tickValue),
		otherPlaceTickValues: r.otherPlaceCells.map((c) => c.tickValue),
	});
	const layout = computePartyRowsLayout(visibleRows.map(toGeom), foldedRows.map(toGeom));

	const rest = contest.folded_rest;
	let foldedSummary: string | null = null;
	if (foldedRows.length > 0) {
		const count = rest ? rest.count : foldedRows.length;
		const share = rest && rest.share_percent !== null ? formatPercent(rest.share_percent, locale) : null;
		if (count === 1) {
			foldedSummary = share ? fill(fr.foldedSummarySingularWithShare, { share }) : fr.foldedSummarySingularCountOnly;
		} else {
			foldedSummary = share
				? fill(fr.foldedSummaryWithShare, { count: formatCount(count, locale), share })
				: fill(fr.foldedSummaryCountOnly, { count: formatCount(count, locale) });
		}
	}

	const basis = contest.turnout.basis;
	const countingBasis = buildCountingBasisModel({
		basis,
		municipalityName: areaName,
		referenceAreaNames: activeReferenceAreas.map((r) => r.ref.area.name[locale]),
		allianceNotes: allianceNotesForBasis,
		examplePair: detail ? extractBallotBoxExamplePair(detail, contest, locale) : undefined,
		locale,
		termTracker,
	});

	const votesPerVoterNote =
		contest.votes_per_voter !== null && contest.votes_per_voter > 1
			? fill(t.election.votesPerVoterNote, { count: formatCount(contest.votes_per_voter, locale) })
			: null;
	const votesPerVoterSegments =
		votesPerVoterNote && termTracker ? annotateTextWithTerms(votesPerVoterNote, termTracker) : undefined;

	// Column headers appear above the party list in DOM order, before folded/post-list notes.
	const modesWithHeaderSegments: PartyComparisonMode[] = comparisonModes.map((mode) => ({
		...mode,
		columnLabelSegments: termTracker ? annotateTextWithTerms(mode.columnLabel, termTracker) : undefined,
	}));

	const annotatedFoldedUncomparedReasons: UncomparedOptionNote[] = foldedUncomparedReasons.map((item) => ({
		...item,
		reasonSegments: termTracker ? annotateTextWithTerms(item.reason, termTracker) : undefined,
	}));

	const annotatedModes: PartyComparisonMode[] = modesWithHeaderSegments.map((mode) => ({
		...mode,
		allianceNoteSegments:
			mode.allianceNote && termTracker ? annotateTextWithTerms(mode.allianceNote, termTracker) : undefined,
	}));

	const vanishedSentence = hasPreviousComparison
		? buildVanishedSentence({
				gone: contest.findings?.gone ?? [],
				refLabel,
				locale,
				termTracker,
			})
		: null;

	const rawNoComparisonReason = !hasPreviousComparison ? collectNoComparisonReason(contest, locale) : null;
	// CountingBasis already explains without_postal and unknown counting bases once
	// at the top of the card; omit a redundant basis-restatement underneath the rows.
	const isRedundantBasisNoCmp =
		rawNoComparisonReason !== null &&
		(basis === "without_postal" || basis === "unknown") &&
		/Briefwahl|postal|Zählgrundlage|counting basis/i.test(rawNoComparisonReason);
	const noComparisonReason = isRedundantBasisNoCmp ? null : rawNoComparisonReason;
	const annotate = (text: string | null): readonly TermTextSegment[] | undefined =>
		text && termTracker ? annotateTextWithTerms(text, termTracker) : undefined;
	const noComparisonSegments = annotate(noComparisonReason);
	const resolvedReferencesReason =
		activeReferenceAreas.length === 0 && referencesReason ? referencesReason[locale] : null;
	const referencesReasonSegments = annotate(resolvedReferencesReason);
	const annotatedUncomparedReasons: UncomparedOptionNote[] = uncomparedReasons.map((item) => ({
		...item,
		reasonSegments: annotate(item.reason),
	}));
	const activeAreaKeys = new Set([
		...(hasMunicipalityComparison ? [areaArs] : []),
		...activeReferenceAreas.map((r) => r.ref.area.key),
	]);
	const hasPointsComparison =
		(hasPreviousComparison && options.some((o) => o.comparison && o.comparison.points !== null)) ||
		options.some((o) => o.against?.some((a) => activeAreaKeys.has(a.area_key) && a.points !== null));
	const effectiveShowPpFold = showPpFold && hasPointsComparison;

	return {
		idPrefix: idPrefix ?? `pr-${areaArs}-${contest.kind}`,
		barScaleMax: layout.barScaleMax,
		layout,
		countingBasis,
		votesPerVoterNote,
		votesPerVoterSegments,
		hasPreviousComparison,
		comparisonModes: annotatedModes,
		otherPlaces: activeOtherPlaces.map((op) => ({
			slug: op.slug,
			name: op.name,
			announceText: fill(fr.cmpOtherPlaceAnnounce, { place: op.name }),
		})),
		noComparisonReason,
		noComparisonSegments,
		referencesReason: resolvedReferencesReason,
		referencesReasonSegments,
		visibleRows,
		foldedRows,
		foldedSummary,
		uncomparedReasons: annotatedUncomparedReasons,
		foldedUncomparedReasons: annotatedFoldedUncomparedReasons,
		vanishedSentence,
		showPpFold: effectiveShowPpFold,
		ppFoldSegments: effectiveShowPpFold && termTracker ? annotateTextWithTerms(fr.ppFoldText, termTracker) : undefined,
	};
}
