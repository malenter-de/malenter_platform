// Pure zero-arithmetic helper extracting the latest election result for a place
// within its active election kind and contest, paired with the municipality's
// contest and other places counted on the exact same known basis.

import type { Locale } from "../shared/locales.ts";
import type {
	Catalogue,
	ContestResult,
	ElectionDetail,
	ElectionKind,
	PartySeries,
	PlaceDetail,
	PlaceResult,
	PlacesContestFindings,
} from "./api/client.ts";
import { contestOrdinalInKind, electionContestPath, electionPath } from "./pages.ts";

export interface ComparableOtherPlace {
	readonly slug: string;
	readonly name: string;
	readonly contest: ContestResult;
}

export interface PlaceLatestResult {
	readonly detail: ElectionDetail;
	readonly placeResult: PlaceResult;
	readonly placeContest: ContestResult;
	readonly municipalityContest: ContestResult | null;
	readonly comparableOtherPlaces: readonly ComparableOtherPlace[];
	readonly electionHref: string;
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

/**
 * Collect other places of the same election counted on the exact same known
 * counting basis as `currentPlaceSlug`, respecting `places_findings` refusals
 * and omitting places without counted share figures.
 */
export function collectComparableOtherPlaces(params: {
	readonly detail: ElectionDetail;
	readonly currentPlaceSlug: string;
	readonly placeContest: ContestResult;
	readonly ordinal?: number;
}): ComparableOtherPlace[] {
	const { detail, currentPlaceSlug, placeContest, ordinal = 1 } = params;
	const currentBasis = placeContest.turnout.basis;
	// Unknown counting basis is never compared, not even with another unknown.
	if (currentBasis === "unknown") return [];
	if (!placeContest.options.some((o) => o.share_percent !== null)) return [];

	const placesFindings = findMatchingPlacesFindings(detail.places_findings, placeContest, ordinal);
	const entryBySlug = new Map((placesFindings?.places ?? []).map((e) => [e.slug, e]));
	const selfEntry = entryBySlug.get(currentPlaceSlug);
	if (selfEntry && !selfEntry.comparable) return [];

	const out: ComparableOtherPlace[] = [];
	for (const other of detail.places) {
		if (other.slug === currentPlaceSlug) continue;
		const otherContest = findMatchingContest(other.contests, placeContest, ordinal);
		if (!otherContest) continue;
		if (otherContest.turnout.basis !== currentBasis) continue;
		if (!otherContest.options.some((o) => o.share_percent !== null)) continue;

		const otherEntry = entryBySlug.get(other.slug);
		if (otherEntry && (!otherEntry.comparable || otherEntry.basis !== currentBasis)) continue;

		out.push({
			slug: other.slug,
			name: other.name,
			contest: otherContest,
		});
	}
	return out;
}

/** Find the newest election of `kind` containing `placeDetail`, plus same-basis municipality & other places. */
export function pickLatestPlaceResultForKind(params: {
	readonly placeDetail: PlaceDetail;
	readonly kind: ElectionKind;
	readonly activeContest?: PartySeries["contest"];
	readonly catalogue: Catalogue;
	readonly detailsBySlug: ReadonlyMap<string, ElectionDetail>;
	readonly locale: Locale;
}): PlaceLatestResult | null {
	const { placeDetail, kind, activeContest, catalogue, detailsBySlug, locale } = params;

	for (const ref of catalogue.elections) {
		if (ref.kind !== kind) continue;
		const detail = detailsBySlug.get(ref.slug);
		if (!detail) continue;
		const placeResult = detail.places.find((p) => p.slug === placeDetail.slug);
		if (!placeResult || placeResult.contests.length === 0) continue;

		const placeContest =
			(activeContest ? placeResult.contests.find((c) => c.kind === activeContest) : undefined) ??
			placeResult.contests.find((c) => c.leads) ??
			placeResult.contests[0];
		if (!placeContest || placeContest.options.length === 0) continue;

		const muniPool = placeContest.turnout.basis === "ballot_box" ? detail.ballot_box_result : detail.result;
		const muniMatch = muniPool.find((c) => c.kind === placeContest.kind) ?? null;
		const municipalityContest = muniMatch && muniMatch.turnout.basis === placeContest.turnout.basis ? muniMatch : null;

		const detailIdx = detail.result.findIndex((c) => c.kind === placeContest.kind);
		const { ordinal } = detailIdx >= 0 ? contestOrdinalInKind(detail.result, detailIdx) : { ordinal: 1 };
		const electionHref =
			detailIdx >= 0
				? electionContestPath(locale, detail.election.slug, detail.result, detailIdx)
				: electionPath(locale, detail.election.slug);

		const comparableOtherPlaces = collectComparableOtherPlaces({
			detail,
			currentPlaceSlug: placeDetail.slug,
			placeContest,
			ordinal,
		});

		return {
			detail,
			placeResult,
			placeContest,
			municipalityContest,
			comparableOtherPlaces,
			electionHref,
		};
	}

	return null;
}
