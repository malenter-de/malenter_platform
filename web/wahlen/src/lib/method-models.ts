// Dynamic view model for /methode/ and /en/method/.
// Collects publishers present in the release and resolves real portal links
// demonstrating every methodological rule on the active municipality's pages.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { Catalogue, DirectVotes, ElectionDetail, ElectionKind, PlaceDetail, PlaceList } from "./api/client.ts";
import { hasSummedValidVotes } from "./election-notes.ts";
import { formatCount } from "./format.ts";
import {
	dataPath,
	directVotesPath,
	electionPath,
	electionsPath,
	glossaryPath,
	historyPath,
	placePath,
	placesPath,
	publishedElectionKinds,
	turnoutPath,
} from "./pages.ts";

export interface MethodLink {
	readonly href: string;
	readonly label: string;
}

export interface MethodSectionModel {
	readonly id: string;
	readonly heading: string;
	readonly paragraphs: readonly string[];
	readonly extraLine?: string | null;
	readonly links: readonly MethodLink[];
}

export interface MethodViewModel {
	readonly sections: readonly MethodSectionModel[];
	readonly publishers: readonly string[];
}

export interface MethodModelInput {
	readonly locale: Locale;
	readonly catalogue: Catalogue;
	readonly detailsBySlug: ReadonlyMap<string, ElectionDetail>;
	readonly placeList: PlaceList | null;
	readonly placesBySlug: ReadonlyMap<string, PlaceDetail>;
	readonly directVotes: DirectVotes | null;
}

function collectPublishers(detailsBySlug: ReadonlyMap<string, ElectionDetail>): string[] {
	const out: string[] = [];
	const seen = new Set<string>();
	for (const detail of detailsBySlug.values()) {
		for (const src of detail.sources) {
			if (!seen.has(src.publisher)) {
				seen.add(src.publisher);
				out.push(src.publisher);
			}
		}
	}
	return out;
}

function findElection(
	catalogue: Catalogue,
	detailsBySlug: ReadonlyMap<string, ElectionDetail>,
	predicate: (detail: ElectionDetail) => boolean,
): ElectionDetail | null {
	for (const ref of catalogue.elections) {
		const detail = detailsBySlug.get(ref.slug);
		if (detail && predicate(detail)) return detail;
	}
	return null;
}

/** Build the sections and live portal example links for /methode/ and /en/method/. */
export function buildMethodViewModel(input: MethodModelInput): MethodViewModel {
	const { locale, catalogue, detailsBySlug, placeList, placesBySlug, directVotes } = input;
	const t = copy[locale];
	const m = t.method;
	const publishers = collectPublishers(detailsBySlug);

	const newestDetail = catalogue.elections[0] ? (detailsBySlug.get(catalogue.elections[0].slug) ?? null) : null;
	const secondSourceDetail = findElection(
		catalogue,
		detailsBySlug,
		(d) => d.sources.some((s) => s.role === "second_source") || d.checks.some((c) => c.name === "second_source"),
	);
	const summedValidDetail = findElection(catalogue, detailsBySlug, (d) => hasSummedValidVotes(d));
	const ballotBoxDetail = findElection(
		catalogue,
		detailsBySlug,
		(d) => d.ballot_box_result.length > 0 && d.places.some((p) => p.basis === "ballot_box"),
	);
	const withheldTurnoutDetail = findElection(catalogue, detailsBySlug, (d) =>
		d.result.some(
			(c) =>
				(c.turnout.basis === "unknown" || c.turnout.basis === "without_postal") && c.turnout.turnout_percent === null,
		),
	);
	const comparisonDetail = findElection(catalogue, detailsBySlug, (d) =>
		d.result.some((c) => c.options.some((o) => o.comparison.with !== null)),
	);
	const smallShareDetail =
		findElection(catalogue, detailsBySlug, (d) =>
			d.result.some((c) => c.options.some((o) => o.folded && o.votes !== null && o.votes > 0)),
		) ?? newestDetail;

	// Prefer a place with a comparability break or multiple districts for the places section.
	const examplePlace = (() => {
		const entries = placeList?.places ?? [];
		for (const entry of entries) {
			const detail = placesBySlug.get(entry.slug);
			if (detail?.membership.some((row) => !row.comparable)) return entry;
		}
		for (const entry of entries) {
			const detail = placesBySlug.get(entry.slug);
			if (detail?.membership.some((row) => row.unit_numbers.length > 1)) return entry;
		}
		return entries[0] ?? null;
	})();

	const publishedKinds: ElectionKind[] = publishedElectionKinds(catalogue);
	const primaryKind = publishedKinds[0] ?? null;

	const sourcesLinks: MethodLink[] = [{ href: dataPath(locale), label: m.sources.linkDataLabel }];
	if (newestDetail) {
		sourcesLinks.push({
			href: `${electionPath(locale, newestDetail.election.slug)}#quelle`,
			label: fill(m.sources.linkElectionLabel, { title: newestDetail.election.title[locale] }),
		});
	}

	const checksLinks: MethodLink[] = [];
	const checkTarget = secondSourceDetail ?? newestDetail;
	if (checkTarget) {
		checksLinks.push({
			href: `${electionPath(locale, checkTarget.election.slug)}#method-heading`,
			label: fill(secondSourceDetail ? m.checks.linkSecondSourceLabel : m.checks.linkFallbackLabel, {
				title: checkTarget.election.title[locale],
			}),
		});
	}
	if (summedValidDetail) {
		checksLinks.push({
			href: electionPath(locale, summedValidDetail.election.slug),
			label: fill(m.checks.linkSummedValidLabel, { title: summedValidDetail.election.title[locale] }),
		});
	}

	const placesLinks: MethodLink[] = [];
	if (placeList) {
		placesLinks.push({ href: placesPath(locale), label: m.places.linkPlacesLabel });
	}
	if (examplePlace) {
		placesLinks.push({
			href: `${placePath(locale, examplePlace.slug)}#membership-heading`,
			label: fill(m.places.linkPlaceMembershipLabel, { place: examplePlace.name }),
		});
	}

	const postalLinks: MethodLink[] = [{ href: turnoutPath(locale), label: m.postal.linkTurnoutLabel }];
	if (ballotBoxDetail) {
		postalLinks.push({
			href: electionPath(locale, ballotBoxDetail.election.slug),
			label: fill(m.postal.linkBallotBoxLabel, { title: ballotBoxDetail.election.title[locale] }),
		});
	}
	if (withheldTurnoutDetail) {
		postalLinks.push({
			href: electionPath(locale, withheldTurnoutDetail.election.slug),
			label: fill(m.postal.linkWithheldLabel, { title: withheldTurnoutDetail.election.title[locale] }),
		});
	}

	const comparisonsLinks: MethodLink[] = [];
	if (primaryKind) {
		comparisonsLinks.push({
			href: historyPath(locale, primaryKind),
			label: fill(m.comparisons.linkHistoryLabel, { kind: t.kinds[primaryKind] }),
		});
	}
	if (comparisonDetail) {
		comparisonsLinks.push({
			href: electionPath(locale, comparisonDetail.election.slug),
			label: fill(m.comparisons.linkElectionComparisonLabel, { title: comparisonDetail.election.title[locale] }),
		});
	}
	if (examplePlace) {
		comparisonsLinks.push({
			href: `${placePath(locale, examplePlace.slug)}#compare-heading`,
			label: fill(m.comparisons.linkPlaceCompareLabel, { place: examplePlace.name }),
		});
	}

	const roundingLinks: MethodLink[] = [];
	if (smallShareDetail) {
		roundingLinks.push({
			href: electionPath(locale, smallShareDetail.election.slug),
			label: fill(m.rounding.linkElectionLabel, { title: smallShareDetail.election.title[locale] }),
		});
	}
	roundingLinks.push({ href: dataPath(locale), label: m.rounding.linkDataLabel });

	const gapCount = catalogue.gaps.length;
	const unresolvedCount = placeList?.unresolved.length ?? 0;
	const gapSummaryParts: string[] = [
		gapCount === 0
			? m.missing.gapsCountNone
			: gapCount === 1
				? m.missing.gapsCountOne
				: fill(m.missing.gapsCountLine, { count: formatCount(gapCount, locale) }),
	];
	if (unresolvedCount === 1) {
		gapSummaryParts.push(m.missing.unresolvedOne);
	} else if (unresolvedCount > 1) {
		gapSummaryParts.push(fill(m.missing.unresolvedLine, { count: formatCount(unresolvedCount, locale) }));
	}

	const missingLinks: MethodLink[] = [
		{
			href: gapCount > 0 ? `${electionsPath(locale)}#gaps-heading` : electionsPath(locale),
			label: m.missing.linkGapsLabel,
		},
	];
	if (placeList && unresolvedCount > 0) {
		missingLinks.push({
			href: `${placesPath(locale)}#unresolved-heading`,
			label: m.missing.linkUnresolvedLabel,
		});
	}
	if (directVotes) {
		missingLinks.push({
			href: directVotesPath(locale),
			label: m.missing.linkDirectVotesLabel,
		});
	}

	const sections: MethodSectionModel[] = [
		{
			id: m.sources.id,
			heading: m.sources.heading,
			paragraphs: m.sources.paragraphs,
			extraLine: publishers.length > 0 ? `${m.sources.publishersLead} ${publishers.join(", ")}.` : null,
			links: sourcesLinks,
		},
		{
			id: m.checks.id,
			heading: m.checks.heading,
			paragraphs: m.checks.paragraphs,
			links: checksLinks,
		},
		{
			id: m.places.id,
			heading: m.places.heading,
			paragraphs: m.places.paragraphs,
			links: placesLinks,
		},
		{
			id: m.postal.id,
			heading: m.postal.heading,
			paragraphs: m.postal.paragraphs,
			links: postalLinks,
		},
		{
			id: m.comparisons.id,
			heading: m.comparisons.heading,
			paragraphs: m.comparisons.paragraphs,
			links: comparisonsLinks,
		},
		{
			id: m.rounding.id,
			heading: m.rounding.heading,
			paragraphs: m.rounding.paragraphs,
			links: roundingLinks,
		},
		{
			id: m.missing.id,
			heading: m.missing.heading,
			paragraphs: m.missing.paragraphs,
			extraLine: gapSummaryParts.join(" "),
			links: missingLinks,
		},
		{
			id: m.independent.id,
			heading: m.independent.heading,
			paragraphs: [m.independent.body],
			links: [
				{ href: glossaryPath(locale), label: m.independent.linkGlossaryLabel },
				{ href: dataPath(locale), label: m.independent.linkDataLabel },
			],
		},
	];

	return { sections, publishers };
}
