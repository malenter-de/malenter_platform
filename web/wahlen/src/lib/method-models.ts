// Dynamic view model for /methode/ and /en/method/.
// Collects publishers present in the release and resolves real portal links
// demonstrating every methodological rule on the active municipality's pages.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	Catalogue,
	DirectVotes,
	ElectionDetail,
	ElectionKind,
	PlaceDetail,
	PlaceList,
	TurnoutHistory,
} from "./api/client.ts";
import { hasSummedValidVotes } from "./election-notes.ts";
import { formatCount, formatPercent, isoYear } from "./format.ts";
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
import { buildPlacesOverview, type UnresolvedPlaceElection } from "./places-view-models.ts";

export interface MethodLink {
	readonly href: string;
	readonly label: string;
}

export interface MethodPostalShareRow {
	readonly kind: ElectionKind;
	readonly kindLabel: string;
	readonly line: string;
}

export interface MethodSectionModel {
	readonly id: string;
	readonly heading: string;
	readonly paragraphs: readonly string[];
	readonly checkCoverageLead?: string | null;
	readonly checkItems?: readonly string[];
	readonly afterCheckParagraphs?: readonly string[];
	readonly extraLine?: string | null;
	readonly extraLineLinkTerms?: boolean;
	readonly postalShareRows?: readonly MethodPostalShareRow[];
	readonly postalSharesLead?: string | null;
	readonly unresolvedElections?: readonly UnresolvedPlaceElection[];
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
	readonly turnoutHistory?: TurnoutHistory;
}

const CANONICAL_CHECK_ORDER: readonly string[] = [
	"votes_equal_valid",
	"ballots_equal_voters",
	"voters_within_entitled",
	"units_equal_total",
	"places_complete",
	"options_mapped",
	"second_source",
];

const SUM_CHECK_NAMES: readonly string[] = ["votes_equal_valid", "ballots_equal_voters", "voters_within_entitled"];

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

function collectElectionsByCheck(
	catalogue: Catalogue,
	detailsBySlug: ReadonlyMap<string, ElectionDetail>,
): ReadonlyMap<string, readonly ElectionDetail[]> {
	const byName = new Map<string, ElectionDetail[]>();
	for (const ref of catalogue.elections) {
		const detail = detailsBySlug.get(ref.slug);
		if (!detail) continue;
		const seenForElection = new Set<string>();
		for (const chk of detail.checks) {
			if (chk.status === "not_compared" || chk.passed === null) continue;
			if (seenForElection.has(chk.name)) continue;
			seenForElection.add(chk.name);
			const bucket = byName.get(chk.name);
			if (bucket) {
				bucket.push(detail);
			} else {
				byName.set(chk.name, [detail]);
			}
		}
	}
	return byName;
}

function collectMatchingElections(
	catalogue: Catalogue,
	detailsBySlug: ReadonlyMap<string, ElectionDetail>,
	predicate: (detail: ElectionDetail) => boolean,
): ElectionDetail[] {
	const matched: ElectionDetail[] = [];
	for (const ref of catalogue.elections) {
		const detail = detailsBySlug.get(ref.slug);
		if (detail && predicate(detail)) matched.push(detail);
	}
	return matched;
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
	const { locale, catalogue, detailsBySlug, placeList, placesBySlug, directVotes, turnoutHistory } = input;
	const t = copy[locale];
	const m = t.method;
	const publishers = collectPublishers(detailsBySlug);

	const newestDetail = catalogue.elections[0] ? (detailsBySlug.get(catalogue.elections[0].slug) ?? null) : null;
	const totalElections = catalogue.elections.length;
	const electionsByCheck = collectElectionsByCheck(catalogue, detailsBySlug);
	const secondSourceElections = electionsByCheck.get("second_source") ?? [];
	const unitsTotalElections = electionsByCheck.get("units_equal_total") ?? [];
	const firstSumCheckElection = (() => {
		if (unitsTotalElections[0]) return unitsTotalElections[0];
		for (const name of SUM_CHECK_NAMES) {
			const matched = electionsByCheck.get(name);
			if (matched?.[0]) return matched[0];
		}
		return null;
	})();
	const summedValidElections = collectMatchingElections(catalogue, detailsBySlug, (d) => hasSummedValidVotes(d));
	const formatCheckScope = (count: number): string =>
		fill(totalElections === 1 ? m.checks.scopeSingleTotal : m.checks.scopeMany, {
			count: formatCount(count, locale),
			total: formatCount(totalElections, locale),
		});

	const orderedCheckNames: string[] = [...CANONICAL_CHECK_ORDER];
	for (const name of electionsByCheck.keys()) {
		if (!orderedCheckNames.includes(name)) orderedCheckNames.push(name);
	}
	const checkItems: string[] = [];
	if (totalElections > 0) {
		for (const name of orderedCheckNames) {
			const matched = electionsByCheck.get(name);
			if (!matched || matched.length === 0) continue;
			const label = m.checks.checkLabels[name] ?? t.election.checkNames[name] ?? name;
			checkItems.push(
				fill(totalElections === 1 ? m.checks.checkCoverageSingleTotal : m.checks.checkCoverageLine, {
					label,
					count: formatCount(matched.length, locale),
					total: formatCount(totalElections, locale),
				}),
			);
		}
	}

	const afterCheckParagraphs: string[] = [];
	if (secondSourceElections.length > 0) {
		afterCheckParagraphs.push(
			fill(m.checks.secondSourceParagraph, { scope: formatCheckScope(secondSourceElections.length) }),
		);
	}
	if (summedValidElections.length > 0) {
		afterCheckParagraphs.push(
			fill(m.checks.summedValidParagraph, { scope: formatCheckScope(summedValidElections.length) }),
		);
	}

	const ballotBoxDetail = findElection(
		catalogue,
		detailsBySlug,
		(d) => d.ballot_box_result.length > 0 && d.places.some((p) => p.basis === "ballot_box"),
	);
	const hasPooledPostal =
		findElection(
			catalogue,
			detailsBySlug,
			(d) =>
				d.ballot_box_result.length > 0 ||
				d.places.some((p) => p.basis === "ballot_box") ||
				d.units.some((u) => u.basis === "postal"),
		) !== null;
	const hasAllPostalInDistricts =
		findElection(catalogue, detailsBySlug, (d) => d.places.some((p) => p.basis === "all")) !== null;
	const withheldTurnoutDetail = findElection(catalogue, detailsBySlug, (d) =>
		d.result.some(
			(c) =>
				(c.turnout.basis === "unknown" || c.turnout.basis === "without_postal") && c.turnout.turnout_percent === null,
		),
	);

	const postalParagraphs: string[] = [];
	if (hasPooledPostal) {
		postalParagraphs.push(hasAllPostalInDistricts ? m.postal.pooledMixedIntro : m.postal.pooledOnlyIntro);
		postalParagraphs.push(m.postal.pooledTurnout);
		postalParagraphs.push(m.postal.pooledYardstick);
	} else {
		postalParagraphs.push(m.postal.noPooledParagraph);
	}
	if (withheldTurnoutDetail !== null) {
		postalParagraphs.push(m.postal.withheldParagraph);
	}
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
	const seenCheckHrefs = new Set<string>();
	const addCheckLink = (href: string, label: string) => {
		if (seenCheckHrefs.has(href)) return;
		seenCheckHrefs.add(href);
		checksLinks.push({ href, label });
	};
	if (secondSourceElections[0]) {
		addCheckLink(
			`${electionPath(locale, secondSourceElections[0].election.slug)}#method-heading`,
			fill(m.checks.linkSecondSourceLabel, { title: secondSourceElections[0].election.title[locale] }),
		);
	}
	if (unitsTotalElections[0]) {
		addCheckLink(
			`${electionPath(locale, unitsTotalElections[0].election.slug)}#method-heading`,
			fill(m.checks.linkUnitsTotalLabel, { title: unitsTotalElections[0].election.title[locale] }),
		);
	} else if (firstSumCheckElection) {
		addCheckLink(
			`${electionPath(locale, firstSumCheckElection.election.slug)}#method-heading`,
			fill(m.checks.linkSumCheckLabel, { title: firstSumCheckElection.election.title[locale] }),
		);
	}
	if (summedValidElections[0]) {
		addCheckLink(
			electionPath(locale, summedValidElections[0].election.slug),
			fill(m.checks.linkSummedValidLabel, { title: summedValidElections[0].election.title[locale] }),
		);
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
	if (directVotes) {
		missingLinks.push({
			href: directVotesPath(locale),
			label: m.missing.linkDirectVotesLabel,
		});
	}
	const unresolvedElections = placeList ? buildPlacesOverview(placeList, catalogue, locale).unresolved : [];

	const postalShareRows: MethodPostalShareRow[] = [];
	if (turnoutHistory) {
		for (const series of turnoutHistory.series) {
			const entries = series.points
				.filter((pt) => pt.turnout.with_card_percent !== null)
				.map((pt) => `${isoYear(pt.date)}: ${formatPercent(pt.turnout.with_card_percent, locale)}`);
			if (entries.length > 0) {
				postalShareRows.push({
					kind: series.kind,
					kindLabel: t.kinds[series.kind],
					line: entries.join(" · "),
				});
			}
		}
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
			paragraphs: [m.checks.introParagraph],
			checkCoverageLead: checkItems.length > 0 ? m.checks.coverageLead : null,
			checkItems,
			afterCheckParagraphs,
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
			paragraphs: postalParagraphs,
			postalShareRows: postalShareRows.length > 0 ? postalShareRows : undefined,
			postalSharesLead:
				postalShareRows.length > 0 ? fill(m.postal.postalSharesLead, { municipality: catalogue.area.name }) : null,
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
			extraLineLinkTerms: true,
			unresolvedElections: unresolvedElections.length > 0 ? unresolvedElections : undefined,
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
