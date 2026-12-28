// Pure zero-arithmetic view-model builder for "So verschieden haben die Orte gewählt"
// (horizontal dot strip per party with municipality stroke on the same counting basis,
// selectable by dropdown or tapping a dot). Used on /wahl/<slug>/ and /ort/<place>/.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	Basis,
	Catalogue,
	ContestResult,
	ElectionDetail,
	ElectionKind,
	OptionResult,
	PartySeries,
	PlaceDetail,
	PlaceResult,
} from "./api/client.ts";
import { formatCount, formatSharePercent } from "./format.ts";
import { contestDisplayLabel, contestOrdinalInKind, electionContestPath, pickLeadingContestIndex } from "./pages.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";
import type { StripDotInput, StripRowInput } from "./places-strip-layout.ts";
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

export interface StripPlacesTableCell {
	readonly rowId: string;
	readonly shareText: string;
	readonly votesText: string;
	readonly hasVotes: boolean;
}

export interface StripPlacesTableRow {
	readonly slug: string;
	readonly name: string;
	readonly nameSegments?: readonly TermTextSegment[];
	readonly isCurrentPlace: boolean;
	readonly isYardstick: boolean;
	readonly basisLabel: string;
	readonly basisSegments?: readonly TermTextSegment[];
	readonly cells: readonly StripPlacesTableCell[];
}

export interface StripPlacesTableFold {
	readonly toggleLabel: string;
	readonly ariaLabel: string;
	readonly showBasisColumn: boolean;
	readonly columns: readonly {
		readonly id: string;
		readonly shortName: string;
		readonly fullName: string;
		readonly colourClass: string;
	}[];
	readonly yardstickRow: StripPlacesTableRow | null;
	readonly rows: readonly StripPlacesTableRow[];
}

export interface PlacesStripModel {
	readonly idPrefix: string;
	readonly heading: string;
	readonly subHeading: string | null;
	readonly subHeadingSegments?: readonly TermTextSegment[];
	readonly electionHref: string | null;
	readonly electionTitle: string | null;
	readonly basisLabel: string;
	readonly leadText: string;
	readonly leadSegments?: readonly TermTextSegment[];
	readonly legendStrokeText: string | null;
	readonly legendStrokeSegments?: readonly TermTextSegment[];
	readonly hasMunicipalityStroke: boolean;
	readonly chartAriaLabel: string;
	readonly defaultPlaceSlug: string;
	readonly places: readonly StripPlaceOption[];
	readonly rows: readonly StripRowInput[];
	readonly foldedOmittedNote: string | null;
	readonly foldedOmittedSegments?: readonly TermTextSegment[];
	readonly postalBelowNote: string | null;
	readonly postalBelowSegments?: readonly TermTextSegment[];
	readonly placesTableFold: StripPlacesTableFold | null;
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

function resolveStripLead(
	basis: Basis,
	hasMixedBases: boolean,
	hasYardstick: boolean,
	showElectionContext: boolean,
	municipality: string,
	locale: Locale,
): string {
	const ct = copy[locale].charts;
	if (hasMixedBases) return showElectionContext ? ct.stripLeadMixedPlace : ct.stripLeadMixed;
	if (basis === "ballot_box") {
		return fill(hasYardstick ? ct.stripLeadBallotBox : ct.stripLeadBallotBoxNoYardstick, { municipality });
	}
	if (basis === "all") return fill(ct.stripLeadAll, { municipality });
	if (basis === "without_postal") {
		return fill(hasYardstick ? ct.stripLeadWithoutPostal : ct.stripLeadWithoutPostalNoYardstick, { municipality });
	}
	return fill(ct.stripLeadUnknown, { municipality });
}

/** Build the PlacesStripChart view model for an election contest, or null when < 2 places exist. */
export function buildPlacesStripModel(params: {
	readonly detail: ElectionDetail;
	readonly activeContest: ContestResult;
	readonly activeContestIndex?: number;
	readonly catalogue: Catalogue;
	readonly locale: Locale;
	readonly defaultPlaceSlug?: string;
	readonly showElectionContext?: boolean;
	readonly showPostalBelowNote?: boolean;
	readonly termTracker?: PageTermTracker;
}): PlacesStripModel | null {
	const {
		detail,
		activeContest,
		activeContestIndex,
		catalogue,
		locale,
		defaultPlaceSlug = "",
		showElectionContext = false,
		showPostalBelowNote = false,
		termTracker,
	} = params;

	if (detail.places.length < 2) return null;

	const t = copy[locale];
	const ct = t.charts;
	const partyMap = indexParties(catalogue.parties);
	const resolvedIdx = activeContestIndex ?? detail.result.indexOf(activeContest);
	const { ordinal } = resolvedIdx >= 0 ? contestOrdinalInKind(detail.result, resolvedIdx) : { ordinal: 1 };

	const uniquePlaceBases = new Set(detail.places.map((p) => p.basis));
	const hasMixedBases = uniquePlaceBases.size > 1;
	const sharedBasis: Basis = uniquePlaceBases.has("ballot_box") ? "ballot_box" : detail.places[0].basis;

	// Never compare ballot-box places with municipality total; never show a single yardstick on mixed bases.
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
			const votesText = formatCount(match.votes, locale);
			dots.push({
				placeSlug: place.slug,
				placeName: place.name,
				value: match.share_percent,
				shareText,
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

		const muniMatch = yardstickByKey.get(key);
		const municipalityValue = muniMatch?.share_percent ?? null;
		const municipalityShareText =
			municipalityValue !== null ? formatSharePercent(municipalityValue, muniMatch?.votes, locale) : null;

		rows.push({
			id: rowId,
			shortName,
			fullName: opt.printed_name,
			colourClass,
			municipalityValue,
			municipalityShareText,
			dots,
		});
	}

	if (rows.length === 0) return null;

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

	const subHeading = showElectionContext
		? detail.result.length > 1 && resolvedIdx >= 0
			? fill(ct.stripSubElection, {
					title: detail.election.title[locale],
					contest: contestDisplayLabel(detail.result, resolvedIdx, locale),
				})
			: detail.election.title[locale]
		: null;
	const subHeadingSegments = subHeading && termTracker ? annotateTextWithTerms(subHeading, termTracker) : undefined;
	const electionHref =
		showElectionContext && resolvedIdx >= 0
			? electionContestPath(locale, detail.election.slug, detail.result, resolvedIdx)
			: null;

	const resolvedDefault = places.some((p) => p.slug === defaultPlaceSlug) ? defaultPlaceSlug : "";
	const hasMunicipalityStroke = yardstickContest !== null;
	const leadText = resolveStripLead(
		sharedBasis,
		hasMixedBases,
		hasMunicipalityStroke,
		showElectionContext,
		detail.area.name,
		locale,
	);
	const leadSegments = termTracker ? annotateTextWithTerms(leadText, termTracker) : undefined;

	const legendStrokeText = hasMunicipalityStroke
		? fill(ct.stripLegendStroke, { municipality: detail.area.name, basis: t.basisShort[sharedBasis] })
		: null;
	const legendStrokeSegments =
		legendStrokeText && termTracker ? annotateTextWithTerms(legendStrokeText, termTracker) : undefined;

	const hasFolded = activeContest.options.some((o) => o.folded);
	const foldedOmittedNote = hasFolded
		? showElectionContext
			? ct.stripFoldedOmittedPlace
			: ct.stripFoldedOmitted
		: null;
	const foldedOmittedSegments =
		foldedOmittedNote && termTracker ? annotateTextWithTerms(foldedOmittedNote, termTracker) : undefined;

	const hasPostalUnits = detail.units.some((u) => u.basis === "postal");
	const postalBelowNote = showPostalBelowNote && hasPostalUnits ? ct.stripPostalBelowNote : null;
	const postalBelowSegments =
		postalBelowNote && termTracker ? annotateTextWithTerms(postalBelowNote, termTracker) : undefined;

	// On /ort/<place>/ there is no PlacesTable below; attach a folded all-places
	// table inside the card so every dot's share is readable without script and in print.
	let placesTableFold: StripPlacesTableFold | null = null;
	if (showElectionContext) {
		const columns = rows.map((r) => ({
			id: r.id,
			shortName: r.shortName,
			fullName: r.fullName,
			colourClass: r.colourClass,
		}));
		const yardstickLabel =
			hasMunicipalityStroke && legendStrokeText
				? fill(sharedBasis === "ballot_box" ? t.election.yardstickBallotBox : t.election.yardstickTotal, {
						municipality: detail.area.name,
					})
				: null;
		const yardstickRow: StripPlacesTableRow | null =
			yardstickLabel !== null
				? {
						slug: "__yardstick__",
						name: yardstickLabel,
						nameSegments: termTracker ? annotateTextWithTerms(yardstickLabel, termTracker) : undefined,
						isCurrentPlace: false,
						isYardstick: true,
						basisLabel: t.basisShort[sharedBasis],
						basisSegments:
							hasMixedBases && termTracker ? annotateTextWithTerms(t.basisShort[sharedBasis], termTracker) : undefined,
						cells: rows.map((r) => {
							const opt = visibleOptions.find((o) => (o.printed_short ?? o.printed_name) === r.shortName);
							const muniMatch = opt ? yardstickByKey.get(optionLookupKey(opt)) : undefined;
							return {
								rowId: r.id,
								shareText: r.municipalityShareText ?? ct.readoutNoChange,
								votesText: muniMatch && muniMatch.votes !== null ? formatCount(muniMatch.votes, locale) : "",
								hasVotes: Boolean(muniMatch && muniMatch.votes !== null),
							};
						}),
					}
				: null;

		const placeRows: StripPlacesTableRow[] = (detail.places as readonly PlaceResult[]).map((place) => {
			const byRow = new Map((summaryAcc.get(place.slug) ?? []).map((item) => [item.rowId, item]));
			const bLabel = t.basisShort[place.basis];
			return {
				slug: place.slug,
				name: place.name,
				isCurrentPlace: place.slug === resolvedDefault,
				isYardstick: false,
				basisLabel: bLabel,
				basisSegments: hasMixedBases && termTracker ? annotateTextWithTerms(bLabel, termTracker) : undefined,
				cells: rows.map((r) => {
					const item = byRow.get(r.id);
					return {
						rowId: r.id,
						shareText: item ? item.shareText : ct.readoutNoChange,
						votesText: item ? item.votesText : "",
						hasVotes: item ? item.hasVotes : false,
					};
				}),
			};
		});

		placesTableFold = {
			toggleLabel: ct.stripPlacesTableToggle,
			ariaLabel: ct.stripPlacesTableAria,
			showBasisColumn: hasMixedBases,
			columns,
			yardstickRow,
			rows: placeRows,
		};
	}

	return {
		idPrefix: `strip-${detail.election.slug}-${activeContest.kind}`,
		heading: ct.stripHeading,
		subHeading,
		subHeadingSegments,
		electionHref,
		electionTitle: showElectionContext ? detail.election.title[locale] : null,
		basisLabel: hasMixedBases ? t.election.mixedBasisLabel : t.basisShort[sharedBasis],
		leadText,
		leadSegments,
		legendStrokeText,
		legendStrokeSegments,
		hasMunicipalityStroke,
		chartAriaLabel: fill(ct.stripChartAria, { parties: rows.map((r) => r.shortName).join(", ") }),
		defaultPlaceSlug: resolvedDefault,
		places,
		rows,
		foldedOmittedNote,
		foldedOmittedSegments,
		postalBelowNote,
		postalBelowSegments,
		placesTableFold,
	};
}

/**
 * Pick the chronologically latest election containing the place (>= 2 places).
 * When `activeKind` is omitted (default on `/ort/<place>/`), searches across all
 * election kinds by election date so the picture always reflects the latest
 * election regardless of kind ordering.
 */
export function pickLatestPlaceStripElection(
	placeDetail: PlaceDetail,
	activeKind: ElectionKind | undefined,
	activeContest: PartySeries["contest"] | undefined,
	detailsBySlug: ReadonlyMap<string, ElectionDetail>,
): { detail: ElectionDetail; contest: ContestResult; contestIndex: number } | null {
	const candidateSlugs = new Set<string>();
	if (activeKind) {
		const kindEntry = placeDetail.kinds.find((k) => k.kind === activeKind);
		for (const pt of kindEntry?.turnout.points ?? []) candidateSlugs.add(pt.election);
	} else {
		for (const kindEntry of placeDetail.kinds) {
			for (const pt of kindEntry.turnout.points) candidateSlugs.add(pt.election);
		}
		for (const m of placeDetail.membership) candidateSlugs.add(m.election);
	}

	let best: ElectionDetail | null = null;
	for (const slug of candidateSlugs) {
		const detail = detailsBySlug.get(slug);
		if (!detail || detail.places.length < 2) continue;
		if (!detail.places.some((p) => p.slug === placeDetail.slug)) continue;
		if (
			!best ||
			detail.election.date > best.election.date ||
			(detail.election.date === best.election.date && detail.election.slug > best.election.slug)
		) {
			best = detail;
		}
	}
	if (!best) return null;

	const exactIdx = activeContest ? best.result.findIndex((c) => c.kind === activeContest) : -1;
	const contestIndex = exactIdx >= 0 ? exactIdx : pickLeadingContestIndex(best.result);
	const contest = best.result[contestIndex];
	return contest ? { detail: best, contest, contestIndex } : null;
}
