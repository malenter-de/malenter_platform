// Pure zero-arithmetic view-model builder for PlacesByParty ("So haben die
// Orte gewählt", P4). Reads `places_findings` directly from the validated
// read API — zero sorting, zero arithmetic, zero hardcoded municipality or
// reference-area names.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	Basis,
	Catalogue,
	ContestResult,
	ElectionDetail,
	OptionResult,
	PlacesContestFindings,
	PlacesPartySpread,
} from "./api/client.ts";
import { buildCountingBasisModel, type CountingBasisModel, extractBallotBoxExamplePair } from "./counting-basis.ts";
import { buildPlacesLedSentence, type SentenceModel } from "./finding-sentences.ts";
import { formatCount, formatSharePercent } from "./format.ts";
import { contestOrdinalInKind, placePath } from "./pages.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";
import {
	computePlacesByPartyLayout,
	type PlacesBarScaleMax,
	type PlacesByPartyLayout,
} from "./places-by-party-layout.ts";
import { annotateTextWithTerms, type PageTermTracker, type TermTextSegment } from "./terms.ts";
import { optionLookupKey } from "./view-models.ts";

export interface PlacesByPartyMunicipalityBar {
	readonly label: string;
	readonly shareText: string;
	readonly votesText: string | null;
	readonly value: number;
}

export interface PlacesByPartyReferenceBar {
	readonly areaKey: string;
	readonly label: string;
	readonly shareText: string;
	readonly votesText: string | null;
	readonly value: number;
}

export interface PlacesByPartyPlaceBar {
	readonly slug: string;
	readonly name: string;
	readonly href?: string;
	readonly shareText: string;
	readonly votesText: string | null;
	readonly value: number;
}

export interface PlacesByPartyMissingPlace {
	readonly slug: string;
	readonly name: string;
	readonly href?: string;
	readonly reason: string;
	readonly reasonSegments?: readonly TermTextSegment[];
}

export interface PlacesByPartyPanel {
	readonly id: string;
	readonly hashKey: string;
	readonly shortName: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly announceText: string;
	readonly municipality: PlacesByPartyMunicipalityBar | null;
	readonly municipalityReason: string | null;
	readonly municipalityReasonSegments?: readonly TermTextSegment[];
	readonly references: readonly PlacesByPartyReferenceBar[];
	readonly referencesReason: string | null;
	readonly referencesReasonSegments?: readonly TermTextSegment[];
	readonly places: readonly PlacesByPartyPlaceBar[];
	readonly missingPlaces: readonly PlacesByPartyMissingPlace[];
	readonly allianceNotes: readonly {
		readonly text: string;
		readonly segments?: readonly TermTextSegment[];
	}[];
}

export interface PlacesByPartyModel {
	readonly idPrefix: string;
	readonly heading: string;
	readonly radioLegend: string;
	readonly sentence: SentenceModel | null;
	readonly countingBasis: CountingBasisModel;
	readonly rankingBasisNote: string | null;
	readonly rankingBasisNoteSegments?: readonly TermTextSegment[];
	readonly comparisonReason: string | null;
	readonly comparisonReasonSegments?: readonly TermTextSegment[];
	readonly barScaleMax: PlacesBarScaleMax;
	readonly layout: PlacesByPartyLayout;
	readonly municipalityTickCaption: string | null;
	readonly panels: readonly PlacesByPartyPanel[];
	readonly foldedOmittedNote: string | null;
	readonly foldedOmittedSegments?: readonly TermTextSegment[];
	readonly tableFoldLabel: string;
	readonly keepTableOpen: boolean;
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

function slugifyHashToken(raw: string): string {
	const folded = raw
		.toLowerCase()
		.replaceAll("ä", "ae")
		.replaceAll("ö", "oe")
		.replaceAll("ü", "ue")
		.replaceAll("ß", "ss")
		.replace(/[^a-z0-9]+/g, "-")
		.replace(/^-+|-+$/g, "");
	return folded || "opt";
}

function formatVotesSr(votes: number | null, locale: Locale): string | null {
	if (votes === null) return null;
	const te = copy[locale].election;
	const unit = votes === 1 ? te.voteSingular : te.votesUnit;
	return `${formatCount(votes, locale)}\u00A0${unit}`;
}

/** Build the PlacesByParty view model for an election contest, or null when < 2 places exist. */
export function buildPlacesByPartyModel(params: {
	readonly detail: ElectionDetail;
	readonly activeContest: ContestResult;
	readonly activeContestIndex?: number;
	readonly catalogue: Catalogue;
	readonly locale: Locale;
	readonly linkedPlaceSlugs?: ReadonlySet<string>;
	readonly hasMultiDistrictPlace?: boolean;
	readonly isCandidateContest?: boolean;
	readonly termTracker?: PageTermTracker;
	readonly governedByBasisKind?: CountingBasisModel["kind"] | null;
}): PlacesByPartyModel | null {
	const {
		detail,
		activeContest,
		activeContestIndex,
		catalogue,
		locale,
		linkedPlaceSlugs,
		hasMultiDistrictPlace = false,
		isCandidateContest = false,
		termTracker,
		governedByBasisKind = null,
	} = params;

	if (detail.places.length < 2) return null;

	const t = copy[locale];
	const ct = t.charts;
	const fr = t.findings.rows;
	const partyMap = indexParties(catalogue.parties);
	const resolvedIdx = activeContestIndex ?? detail.result.indexOf(activeContest);
	const { ordinal } = resolvedIdx >= 0 ? contestOrdinalInKind(detail.result, resolvedIdx) : { ordinal: 1 };

	const placesFindings = findMatchingPlacesFindings(detail.places_findings, activeContest, ordinal);

	const uniquePlaceBases = new Set(detail.places.map((p) => p.basis));
	const hasMixedBases = uniquePlaceBases.size > 1 || placesFindings?.shared_basis === "mixed";
	const sharedBasis: Basis =
		!hasMixedBases && placesFindings && placesFindings.shared_basis !== "mixed"
			? placesFindings.shared_basis
			: uniquePlaceBases.has("ballot_box")
				? "ballot_box"
				: detail.places[0].basis;

	const visibleOptions = activeContest.options.filter((o) => !o.folded);
	if (visibleOptions.length === 0) return null;

	const refByKey = new Map(detail.references.map((r) => [r.area.key, r]));
	const spreads = placesFindings?.parties ?? [];
	const yardstickContest: ContestResult | null = hasMixedBases
		? null
		: sharedBasis === "ballot_box"
			? (findMatchingContest(detail.ballot_box_result, activeContest, ordinal) ?? null)
			: sharedBasis === "without_postal"
				? activeContest.turnout.basis === "without_postal"
					? activeContest
					: null
				: activeContest;
	const yardstickByKey = new Map((yardstickContest?.options ?? []).map((opt) => [optionLookupKey(opt), opt]));

	const allMunicipalityLabel = fill(ct.placesAllMunicipality, { municipality: detail.area.name });
	const detailRefReason = detail.references_reason?.[locale] ?? null;
	const contestCmpReason =
		placesFindings && !placesFindings.comparable && placesFindings.comparison_reason
			? placesFindings.comparison_reason[locale]
			: null;

	// Discover reference area names & alliance notes for the CountingBasis fold.
	const seenRefAreaNames: string[] = [];
	const seenRefKeys = new Set<string>();
	const basisAllianceNotes: string[] = [];
	const seenBasisAlliance = new Set<string>();

	for (const spread of spreads) {
		const refList = spread.ranking_references.length > 0 ? spread.ranking_references : spread.references;
		for (const ref of refList) {
			if (ref.share_percent === null || seenRefKeys.has(ref.area_key)) continue;
			const refObj = refByKey.get(ref.area_key);
			if (!refObj) continue;
			seenRefKeys.add(ref.area_key);
			seenRefAreaNames.push(refObj.area.name[locale]);
		}
	}

	const examplePair = extractBallotBoxExamplePair(detail, activeContest, locale);
	const effectiveBasisKind = hasMixedBases
		? "mixed"
		: sharedBasis === "ballot_box" || sharedBasis === "without_postal"
			? "ballot_box"
			: sharedBasis;
	const boxRenderedHere = !governedByBasisKind || effectiveBasisKind !== governedByBasisKind;

	// Build ranked panels directly from places_findings.parties (already ordered strongest-down).
	const usedHashKeys = new Set<string>();
	const rawPanels: Array<{
		id: string;
		hashKey: string;
		shortName: string;
		fullName: string;
		colourClass: string;
		announceText: string;
		municipality: PlacesByPartyMunicipalityBar | null;
		municipalityReason: string | null;
		references: PlacesByPartyReferenceBar[];
		referencesReason: string | null;
		places: PlacesByPartyPlaceBar[];
		missingPlaces: { slug: string; name: string; href?: string; reason: string }[];
		allianceNotes: string[];
	}> = [];

	const resolvePlaceHref = (slug: string): string | undefined =>
		!linkedPlaceSlugs || linkedPlaceSlugs.has(slug) ? placePath(locale, slug) : undefined;

	for (const [idx, opt] of visibleOptions.entries()) {
		const spread = findPartySpread(spreads, opt);
		if (!spread || spread.places.length === 0) continue;

		const shortName = opt.printed_short ?? opt.printed_name;
		const colourClass = resolvePartyColourClass(opt.party_key, partyMap);
		const baseToken = opt.party_key ? slugifyHashToken(opt.party_key) : slugifyHashToken(shortName);
		const hashKey = usedHashKeys.has(baseToken) ? `${baseToken}-${idx}` : baseToken;
		usedHashKeys.add(hashKey);

		const rankedPlaces: PlacesByPartyPlaceBar[] = [];
		for (const p of spread.places) {
			if (p.share_percent === null) continue;
			rankedPlaces.push({
				slug: p.slug,
				name: p.name,
				href: resolvePlaceHref(p.slug),
				shareText: formatSharePercent(p.share_percent, p.votes, locale),
				votesText: formatVotesSr(p.votes, locale),
				value: p.share_percent,
			});
		}
		if (rankedPlaces.length === 0) continue;

		const muniSrc = spread.ranking_municipality ?? spread.municipality;
		const municipality: PlacesByPartyMunicipalityBar | null =
			muniSrc && muniSrc.share_percent !== null
				? {
						label: allMunicipalityLabel,
						shareText: formatSharePercent(muniSrc.share_percent, muniSrc.votes, locale),
						votesText: formatVotesSr(muniSrc.votes, locale),
						value: muniSrc.share_percent,
					}
				: null;
		const rawMuniReason = !municipality ? (spread.ranking_municipality_reason?.[locale] ?? null) : null;
		const municipalityReason = rawMuniReason && rawMuniReason !== contestCmpReason ? rawMuniReason : null;

		const refSrcList = spread.ranking_references.length > 0 ? spread.ranking_references : spread.references;
		const muniYardstickOpt = yardstickByKey.get(optionLookupKey(opt));
		const references: PlacesByPartyReferenceBar[] = [];
		const panelAllianceNotes: string[] = [];
		const seenPanelAlliance = new Set<string>();

		for (const refEntry of refSrcList) {
			if (refEntry.share_percent === null) continue;
			const refObj = refByKey.get(refEntry.area_key);
			if (!refObj) continue;
			const areaName = refObj.area.name[locale];
			const hasAlias = Boolean(refEntry.name && refEntry.name !== shortName);
			const label = hasAlias ? `${areaName} (${refEntry.name})` : areaName;
			references.push({
				areaKey: refEntry.area_key,
				label,
				shareText: formatSharePercent(refEntry.share_percent, refEntry.votes, locale),
				votesText: formatVotesSr(refEntry.votes, locale),
				value: refEntry.share_percent,
			});
			if (hasAlias) {
				const yardAgainst = muniYardstickOpt?.against?.find((a) => a.area_key === refEntry.area_key);
				const note = yardAgainst?.reason?.[locale] ?? refObj.reason?.[locale] ?? null;
				if (note) {
					if (!seenPanelAlliance.has(note)) {
						seenPanelAlliance.add(note);
						panelAllianceNotes.push(note);
					}
					if (!seenBasisAlliance.has(note)) {
						seenBasisAlliance.add(note);
						basisAllianceNotes.push(note);
					}
				}
			}
		}

		const rawRefReason = references.length === 0 ? (spread.ranking_references_reason?.[locale] ?? null) : null;
		// Avoid repeating an election-wide references_reason already printed in PartyRows above.
		const referencesReason =
			rawRefReason &&
			rawRefReason !== detailRefReason &&
			rawRefReason !== contestCmpReason &&
			detail.references.length > 0
				? rawRefReason
				: null;

		const missingPlaces = spread.missing_places.map((mp) => ({
			slug: mp.slug,
			name: mp.name,
			href: resolvePlaceHref(mp.slug),
			reason: mp.reason[locale],
		}));

		rawPanels.push({
			id: `pbp-panel-${idx}`,
			hashKey,
			shortName,
			fullName: opt.printed_name,
			colourClass,
			announceText: fill(ct.placesAnnounceParty, { party: shortName }),
			municipality,
			municipalityReason,
			references,
			referencesReason,
			places: rankedPlaces,
			missingPlaces,
			allianceNotes: panelAllianceNotes,
		});
	}

	// When places have mixed bases yet a single known-basis subset is ranked,
	// state the ranking's own counting basis visibly so the municipality bar is never misread.
	let rankingBasisNote: string | null = null;
	if (hasMixedBases && rawPanels.length > 0) {
		const basisBySlug = new Map<string, Basis>();
		for (const p of detail.places) basisBySlug.set(p.slug, p.basis);
		for (const pe of placesFindings?.places ?? []) basisBySlug.set(pe.slug, pe.basis);
		const rankedBases = new Set<Basis>();
		for (const rp of rawPanels[0].places) {
			const b = basisBySlug.get(rp.slug);
			if (b) rankedBases.add(b);
		}
		if (rankedBases.size === 1) {
			const [onlyBasis] = rankedBases;
			const tpl =
				onlyBasis === "ballot_box"
					? ct.placesRankingBasisBallotBox
					: onlyBasis === "all"
						? ct.placesRankingBasisAll
						: onlyBasis === "without_postal"
							? ct.placesRankingBasisWithoutPostal
							: onlyBasis === "postal"
								? ct.placesRankingBasisPostal
								: null;
			if (tpl) {
				rankingBasisNote = fill(tpl, { municipality: detail.area.name });
			}
			if (onlyBasis === "ballot_box" && examplePair) {
				const exText = fill(t.findings.basis.textBallotBoxExample, {
					municipality: detail.area.name,
					party: examplePair.party,
					ballotBoxShare: examplePair.ballotBoxShare,
					totalShare: examplePair.totalShare,
				});
				if (!seenBasisAlliance.has(exText)) {
					seenBasisAlliance.add(exText);
					basisAllianceNotes.push(exText);
				}
			}
		}
	}

	// Annotate in strict DOM order: CountingBasis -> sentence -> rankingBasisNote -> comparisonReason -> panels -> foldedOmittedNote.
	const countingBasis = buildCountingBasisModel({
		basis: sharedBasis,
		hasMixedBases,
		municipalityName: detail.area.name,
		referenceAreaNames: seenRefAreaNames,
		examplePair,
		allianceNotes: basisAllianceNotes,
		locale,
		termTracker: boxRenderedHere ? termTracker : undefined,
	});

	const boxGovernsPlaces =
		(countingBasis.visible && countingBasis.kind === "ballot_box") ||
		(governedByBasisKind === "ballot_box" && countingBasis.kind === "ballot_box");

	const sentence = buildPlacesLedSentence({
		placesFindings,
		locale,
		termTracker,
		omitBasisPhrase: boxGovernsPlaces,
		electionSlug: detail.election.slug,
	});

	const rankingBasisNoteSegments =
		rankingBasisNote && termTracker ? annotateTextWithTerms(rankingBasisNote, termTracker) : undefined;

	const showAllianceInPanels = !boxRenderedHere || !countingBasis.visible;
	const comparisonReason = rawPanels.length === 0 ? contestCmpReason : null;
	const comparisonReasonSegments =
		comparisonReason && termTracker ? annotateTextWithTerms(comparisonReason, termTracker) : undefined;

	const panels: PlacesByPartyPanel[] = rawPanels.map((p) => ({
		...p,
		municipalityReasonSegments:
			p.municipalityReason && termTracker ? annotateTextWithTerms(p.municipalityReason, termTracker) : undefined,
		referencesReasonSegments:
			p.referencesReason && termTracker ? annotateTextWithTerms(p.referencesReason, termTracker) : undefined,
		missingPlaces: p.missingPlaces.map((mp) => ({
			...mp,
			reasonSegments: termTracker ? annotateTextWithTerms(mp.reason, termTracker) : undefined,
		})),
		allianceNotes: showAllianceInPanels
			? p.allianceNotes.map((text) => ({
					text,
					segments: termTracker ? annotateTextWithTerms(text, termTracker) : undefined,
				}))
			: [],
	}));

	const layout = computePlacesByPartyLayout(
		panels.map((p) => ({
			id: p.id,
			municipalityValue: p.municipality?.value ?? null,
			referenceValues: p.references.map((r) => r.value),
			placeValues: p.places.map((pl) => pl.value),
		})),
	);

	const hasMunicipalityTick = panels.some((p) => p.municipality !== null);
	const municipalityTickCaption = hasMunicipalityTick
		? fill(ct.placesTickCaption, { municipality: detail.area.name })
		: null;

	const hasFolded = activeContest.options.some((o) => o.folded);
	const foldedOmittedNote = panels.length > 0 && hasFolded ? ct.placesFoldedOmitted : null;
	const foldedOmittedSegments =
		foldedOmittedNote && termTracker ? annotateTextWithTerms(foldedOmittedNote, termTracker) : undefined;

	const radioLegend = isCandidateContest
		? ct.placesCandidateLegend
		: activeContest.options.every((o) => o.kind === "list")
			? ct.placesPartyLegend
			: ct.placesOptionLegend;

	return {
		idPrefix: `pbp-${detail.election.slug}-${activeContest.kind}`,
		heading: ct.placesHeading,
		radioLegend,
		sentence,
		countingBasis,
		rankingBasisNote,
		rankingBasisNoteSegments,
		comparisonReason,
		comparisonReasonSegments,
		barScaleMax: layout.barScaleMax,
		layout,
		municipalityTickCaption,
		panels,
		foldedOmittedNote,
		foldedOmittedSegments,
		tableFoldLabel: hasMultiDistrictPlace ? fr.placesTableFoldWithDistricts : fr.placesTableFoldPlain,
		keepTableOpen: panels.length === 0,
	};
}
