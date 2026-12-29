// Pure zero-arithmetic view-model builder for PlacesStripChart ("So verschieden
// haben die Orte gewählt", Concept 3.5, 3.8, 3.9). Uses `places_findings`,
// `references`, and `against` directly from the read API — zero sorting, zero
// arithmetic, zero hardcoded municipality or reference-area names.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	Basis,
	Catalogue,
	ContestResult,
	ElectionDetail,
	OptionResult,
	PlaceResult,
	PlacesContestFindings,
	PlacesPartySpread,
} from "./api/client.ts";
import { buildCountingBasisModel, type CountingBasisModel } from "./counting-basis.ts";
import { buildPlacesLedSentence, formatSpreadEndpoints, type SentenceModel } from "./finding-sentences.ts";
import { formatCount, formatSharePercent } from "./format.ts";
import { contestOrdinalInKind } from "./pages.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";
import type { ReferenceMarkShape } from "./party-rows-layout.ts";
import type { StripDotInput, StripReferenceMarkInput, StripRowInput } from "./places-strip-layout.ts";
import { annotateTextWithTerms, type PageTermTracker, type TermTextSegment } from "./terms.ts";
import { optionLookupKey } from "./view-models.ts";

export interface StripPlaceSummaryItem {
	readonly rowId: string;
	readonly shortName: string;
	readonly colourClass: string;
	readonly shareText: string;
	readonly votesText: string;
	readonly hasVotes: boolean;
}

export interface StripPlaceOption {
	readonly slug: string;
	readonly name: string;
	readonly summaryItems: readonly StripPlaceSummaryItem[];
	readonly announceText: string;
}

export interface StripLegendArea {
	readonly areaKey: string;
	readonly name: string;
	readonly shape: ReferenceMarkShape;
}

export interface PlacesStripModel {
	readonly idPrefix: string;
	readonly heading: string;
	readonly sentence: SentenceModel | null;
	readonly countingBasis: CountingBasisModel;
	readonly municipalityLegendLabel: string | null;
	readonly hasMunicipalityStroke: boolean;
	readonly referenceAreas: readonly StripLegendArea[];
	readonly chartAriaLabel: string;
	readonly defaultPlaceSlug: string;
	readonly places: readonly StripPlaceOption[];
	readonly rows: readonly StripRowInput[];
	readonly foldedOmittedNote: string | null;
	readonly foldedOmittedSegments?: readonly TermTextSegment[];
	readonly tableFoldLabel: string;
}

function findMatchingContest(
	contests: readonly ContestResult[],
	target: ContestResult,
	ordinalInKind = 1,
): ContestResult | undefined {
	const sameKind = contests.filter((c) => c.kind === target.kind);
	if (sameKind.length <= 1) return sameKind[0];
	if (target.question !== null) {
		const byQuestion = sameKind.find((c) => c.question === target.question);
		if (byQuestion) return byQuestion;
	}
	const seen: ContestResult[] = [];
	for (const item of sameKind) {
		if (seen.push(item) === ordinalInKind) return item;
	}
	return sameKind[0];
}

function findMatchingPlacesFindings(
	findingsList: readonly PlacesContestFindings[] | undefined,
	contest: ContestResult,
	ordinal = 1,
): PlacesContestFindings | null {
	if (!findingsList || findingsList.length === 0) return null;
	const sameKind = findingsList.filter((item) => item.contest === contest.kind);
	if (sameKind.length <= 1) return sameKind[0] ?? null;
	const seen: PlacesContestFindings[] = [];
	for (const item of sameKind) {
		if (seen.push(item) === ordinal) return item;
	}
	return sameKind[0] ?? null;
}

function findPartySpread(spreads: readonly PlacesPartySpread[], opt: OptionResult): PlacesPartySpread | undefined {
	if (opt.party_key) {
		const byKey = spreads.find((s) => s.party_key === opt.party_key);
		if (byKey) return byKey;
	}
	return spreads.find((s) => s.printed_name === opt.printed_name);
}

/** Build the PlacesStripChart view model for an election contest, or null when < 2 places exist. */
export function buildPlacesStripModel(params: {
	readonly detail: ElectionDetail;
	readonly activeContest: ContestResult;
	readonly activeContestIndex?: number;
	readonly catalogue: Catalogue;
	readonly locale: Locale;
	readonly defaultPlaceSlug?: string;
	readonly hasMultiDistrictPlace?: boolean;
	readonly termTracker?: PageTermTracker;
}): PlacesStripModel | null {
	const {
		detail,
		activeContest,
		activeContestIndex,
		catalogue,
		locale,
		defaultPlaceSlug = "",
		hasMultiDistrictPlace = false,
		termTracker,
	} = params;

	if (detail.places.length < 2) return null;

	const t = copy[locale];
	const ct = t.charts;
	const fr = t.findings.rows;
	const partyMap = indexParties(catalogue.parties);
	const resolvedIdx = activeContestIndex ?? detail.result.indexOf(activeContest);
	const { ordinal } = resolvedIdx >= 0 ? contestOrdinalInKind(detail.result, resolvedIdx) : { ordinal: 1 };

	const uniquePlaceBases = new Set(detail.places.map((p) => p.basis));
	const hasMixedBases = uniquePlaceBases.size > 1;
	const sharedBasis: Basis = uniquePlaceBases.has("ballot_box") ? "ballot_box" : detail.places[0].basis;

	const yardstickContest: ContestResult | null = hasMixedBases
		? null
		: sharedBasis === "ballot_box"
			? (findMatchingContest(detail.ballot_box_result, activeContest, ordinal) ?? null)
			: sharedBasis === "without_postal"
				? activeContest.turnout.basis === "without_postal"
					? activeContest
					: null
				: activeContest;

	const visibleOptions = activeContest.options.filter((o) => !o.folded);
	if (visibleOptions.length === 0) return null;

	const placesFindings = findMatchingPlacesFindings(detail.places_findings, activeContest, ordinal);
	const sentence = buildPlacesLedSentence({ placesFindings, locale, termTracker });

	const refByKey = new Map(detail.references.map((r) => [r.area.key, r]));
	const spreads = placesFindings?.parties ?? [];

	// Discover larger reference areas actually present on this strip's basis.
	const seenRefKeys = new Set<string>();
	for (const spread of spreads) {
		for (const ref of spread.references) {
			if (ref.share_percent !== null && refByKey.has(ref.area_key)) {
				seenRefKeys.add(ref.area_key);
			}
		}
	}
	if (seenRefKeys.size === 0 && yardstickContest) {
		for (const opt of visibleOptions) {
			const matchY = yardstickContest.options.find((o) => optionLookupKey(o) === optionLookupKey(opt));
			for (const ag of matchY?.against ?? []) {
				if (ag.area_key !== detail.area.ars && ag.share_percent !== null && refByKey.has(ag.area_key)) {
					seenRefKeys.add(ag.area_key);
				}
			}
		}
	}

	const referenceAreas: StripLegendArea[] = [];
	for (const ref of detail.references) {
		if (!seenRefKeys.has(ref.area.key)) continue;
		referenceAreas.push({
			areaKey: ref.area.key,
			name: ref.area.name[locale],
			shape: referenceAreas.length === 0 ? "triangle" : "diamond",
		});
	}
	const legendAreaByKey = new Map(referenceAreas.map((a) => [a.areaKey, a]));

	const allianceNotes: string[] = [];
	const placeContestBySlug = new Map<string, ReadonlyMap<string, OptionResult>>();
	for (const place of detail.places as readonly PlaceResult[]) {
		const pc = findMatchingContest(place.contests, activeContest, ordinal);
		placeContestBySlug.set(place.slug, new Map((pc?.options ?? []).map((opt) => [optionLookupKey(opt), opt])));
	}
	const yardstickByKey = new Map((yardstickContest?.options ?? []).map((opt) => [optionLookupKey(opt), opt]));

	const rows: StripRowInput[] = [];
	const summaryAcc = new Map<string, StripPlaceSummaryItem[]>(detail.places.map((p) => [p.slug, []]));

	for (const [idx, opt] of visibleOptions.entries()) {
		const key = optionLookupKey(opt);
		const rowId = `strip-row-${idx}`;
		const shortName = opt.printed_short ?? opt.printed_name;
		const colourClass = resolvePartyColourClass(opt.party_key, partyMap);
		const dots: StripDotInput[] = [];

		for (const place of detail.places as readonly PlaceResult[]) {
			const match = placeContestBySlug.get(place.slug)?.get(key);
			if (!match || match.share_percent === null) continue;
			const shareText = formatSharePercent(match.share_percent, match.votes, locale);
			const votesText =
				match.votes !== null
					? `${formatCount(match.votes, locale)}\u00A0${match.votes === 1 ? t.election.voteSingular : t.election.votesUnit}`
					: t.election.notReported;
			dots.push({
				placeSlug: place.slug,
				placeName: place.name,
				value: match.share_percent,
				shareText,
				votesText,
				hasVotes: match.votes !== null,
				ariaLabel: fill(ct.stripDotAria, { place: place.name, party: shortName, share: shareText }),
			});
			summaryAcc.get(place.slug)?.push({
				rowId,
				shortName,
				colourClass,
				shareText,
				votesText,
				hasVotes: match.votes !== null,
			});
		}

		if (dots.length === 0) continue;

		const spread = findPartySpread(spreads, opt);
		const muniMatch = yardstickByKey.get(key);
		const municipalityValue = spread?.municipality?.share_percent ?? muniMatch?.share_percent ?? null;
		const municipalityVotes = spread?.municipality?.votes ?? muniMatch?.votes ?? null;
		const municipalityShareText =
			municipalityValue !== null ? formatSharePercent(municipalityValue, municipalityVotes, locale) : null;

		const referenceMarks: StripReferenceMarkInput[] = [];
		for (const area of referenceAreas) {
			const spreadRef = spread?.references.find((r) => r.area_key === area.areaKey);
			const yardAgainst = muniMatch?.against?.find((a) => a.area_key === area.areaKey);
			const refVal = spreadRef?.share_percent ?? yardAgainst?.share_percent ?? null;
			const refName = spreadRef?.name ?? yardAgainst?.name ?? null;
			if (refVal === null) continue;
			const refPartyLabel = refName && refName !== shortName ? ` ${refName}` : "";
			if (refName && refName !== shortName) {
				const refObj = refByKey.get(area.areaKey);
				if (yardAgainst?.reason) allianceNotes.push(yardAgainst.reason[locale]);
				else if (refObj?.reason) allianceNotes.push(refObj.reason[locale]);
			}
			const shareStr = formatSharePercent(refVal, spreadRef?.votes ?? null, locale);
			referenceMarks.push({
				areaKey: area.areaKey,
				areaName: area.name,
				shape: legendAreaByKey.get(area.areaKey)?.shape ?? "triangle",
				value: refVal,
				label: `${area.name}${refPartyLabel} ${shareStr}`,
			});
		}

		const headerParts: string[] = [];
		if (municipalityShareText) headerParts.push(`${detail.area.name} ${municipalityShareText}`);
		for (const refMark of referenceMarks) headerParts.push(refMark.label);
		const headerRightText = headerParts.length > 0 ? headerParts.join(" · ") : null;

		const lowestText =
			spread && spread.lowest.length > 0
				? fill(fr.stripLowest, { items: formatSpreadEndpoints(spread.lowest, locale) })
				: null;
		const highestText =
			spread && spread.highest.length > 0
				? fill(fr.stripHighest, { items: formatSpreadEndpoints(spread.highest, locale) })
				: null;

		rows.push({
			id: rowId,
			shortName,
			fullName: opt.printed_name,
			colourClass,
			municipalityValue,
			municipalityShareText,
			referenceMarks,
			lowestText,
			highestText,
			headerRightText,
			dots,
		});
	}

	if (rows.length === 0) return null;

	const countingBasis = buildCountingBasisModel({
		basis: sharedBasis,
		hasMixedBases,
		municipalityName: detail.area.name,
		referenceAreaNames: referenceAreas.map((a) => a.name),
		allianceNotes,
		locale,
		termTracker,
	});

	const places: StripPlaceOption[] = (detail.places as readonly PlaceResult[]).map((place) => {
		const items = summaryAcc.get(place.slug) ?? [];
		const summary = items
			.map((it) =>
				it.hasVotes ? `${it.shortName} ${it.shareText} (${it.votesText})` : `${it.shortName} ${it.shareText}`,
			)
			.join(", ");
		return {
			slug: place.slug,
			name: place.name,
			summaryItems: items,
			announceText: fill(ct.stripAnnouncePlace, { place: place.name, summary }),
		};
	});

	const resolvedDefault = places.some((p) => p.slug === defaultPlaceSlug) ? defaultPlaceSlug : "";
	const hasMunicipalityStroke = yardstickContest !== null && rows.some((r) => r.municipalityValue !== null);
	const hasFolded = activeContest.options.some((o) => o.folded);
	const foldedOmittedNote = hasFolded ? ct.stripFoldedOmitted : null;
	const foldedOmittedSegments =
		foldedOmittedNote && termTracker ? annotateTextWithTerms(foldedOmittedNote, termTracker) : undefined;

	return {
		idPrefix: `strip-${detail.election.slug}-${activeContest.kind}`,
		heading: ct.stripHeading,
		sentence,
		countingBasis,
		municipalityLegendLabel: hasMunicipalityStroke
			? fill(fr.legendMunicipality, { municipality: detail.area.name })
			: null,
		hasMunicipalityStroke,
		referenceAreas,
		chartAriaLabel: fill(ct.stripChartAria, { parties: rows.map((r) => r.shortName).join(", ") }),
		defaultPlaceSlug: resolvedDefault,
		places,
		rows,
		foldedOmittedNote,
		foldedOmittedSegments,
		tableFoldLabel: hasMultiDistrictPlace ? fr.stripTableFoldWithDistricts : fr.stripTableFoldPlain,
	};
}
