// Pure zero-arithmetic helper extracting the latest election result for a place
// within its active election kind and contest, paired with the municipality's
// contest on the same counting basis.

import type { Locale } from "../shared/locales.ts";
import type {
	Catalogue,
	ContestResult,
	ElectionDetail,
	ElectionKind,
	PartySeries,
	PlaceDetail,
	PlaceResult,
} from "./api/client.ts";
import { electionContestPath, electionPath } from "./pages.ts";

export interface PlaceLatestResult {
	readonly detail: ElectionDetail;
	readonly placeResult: PlaceResult;
	readonly placeContest: ContestResult;
	readonly municipalityContest: ContestResult | null;
	readonly electionHref: string;
}

/** Find the newest election of `kind` containing `placeDetail`, plus matching municipality contest on the same basis. */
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
		const electionHref =
			detailIdx >= 0
				? electionContestPath(locale, detail.election.slug, detail.result, detailIdx)
				: electionPath(locale, detail.election.slug);

		return {
			detail,
			placeResult,
			placeContest,
			municipalityContest,
			electionHref,
		};
	}

	return null;
}
