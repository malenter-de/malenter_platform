// Finding the same contest again in another list of one election's answer: at a
// place, in the polling-station result, in the findings on the places. One
// owner, so the election page and the place page cannot pick different ones.

import type { Basis, ContestResult, PlaceResult, PlacesContestFindings } from "./api/client.ts";

/** The contest of the same kind; several votes on one day are told apart by question, then by order. */
export function findMatchingContest(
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

export function findMatchingPlacesFindings(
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
 * The counting bases of the places that have a figure in this contest. A place
 * without one is not counted differently, so it must not make a page say so.
 */
export function countedPlaceBases(
	places: readonly PlaceResult[],
	contest: ContestResult,
	ordinal = 1,
): ReadonlySet<Basis> {
	const counted = places.filter((place) =>
		findMatchingContest(place.contests, contest, ordinal)?.options.some((o) => o.share_percent !== null),
	);
	return new Set(counted.map((place) => place.basis));
}
