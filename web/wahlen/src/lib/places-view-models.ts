// Pure view-model shapers for Places (/orte/) and One Place (/ort/<key>/).
// Zero arithmetic: every share, vote count, turnout percentage, break reason,
// and ordering comes straight from the validated read-API answers.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import type {
	Basis,
	Catalogue,
	ElectionDetail,
	ElectionKind,
	PartySeries,
	PlaceDetail,
	PlaceList,
	PlaceMembership,
} from "./api/client.ts";
import { buildCountingBasisModel, type CountingBasisModel, extractBallotBoxExamplePair } from "./counting-basis.ts";
import { buildPlacesLedSentence, type SentenceModel } from "./finding-sentences.ts";
import {
	formatCount,
	formatIsoDate,
	formatPercent,
	formatSharePercent,
	isoYear,
	readableUnitNumber,
} from "./format.ts";
import { electionContestPath, electionPath, pickLeadingContestIndex, placePath } from "./pages.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";
import { createPageTermTracker, type PageTermTracker } from "./terms.ts";
import type { StrongestEntry } from "./view-models.ts";

export interface PlaceOverviewCard {
	readonly slug: string;
	readonly name: string;
	readonly href: string;
	readonly entitledText: string;
	readonly entitledInTitle: string;
	readonly entitledInYear: string;
	readonly districtsText: string;
	readonly electionsCount: number;
	readonly electionsCountText: string;
	readonly hasBreak: boolean;
}

export interface UnresolvedPlaceElection {
	readonly slug: string;
	readonly title: string;
	readonly dateLabel: string;
	readonly href: string | null;
	readonly reason: string;
}

export interface PlacesOverviewModel {
	readonly places: readonly PlaceOverviewCard[];
	readonly unresolved: readonly UnresolvedPlaceElection[];
}

export interface PlaceElectionRow {
	readonly slug: string;
	readonly href: string;
	readonly year: string;
	readonly dateLabel: string;
	readonly title: string;
	readonly kind: ElectionKind;
	readonly kindLabel: string;
	readonly contestLabel: string | null;
	readonly basis: Basis;
	readonly basisLabel: string;
	readonly primaryPercentText: string;
	readonly votersOfEntitledText: string | null;
	readonly turnoutReason: string | null;
	readonly withCardPercentText: string;
	readonly withCardCountText: string | null;
	readonly strongest: readonly StrongestEntry[];
}

export interface PlaceMembershipRow {
	readonly electionSlug: string;
	readonly electionHref: string | null;
	readonly electionTitle: string;
	readonly lastElectionSlug: string | null;
	readonly lastElectionHref: string | null;
	readonly lastElectionTitle: string | null;
	readonly year: string;
	readonly districtsText: string;
	readonly comparable: boolean;
	readonly breakReason: string | null;
	readonly evidence: string;
}

export function formatDistrictNumbers(unitNumbers: readonly string[], locale: Locale): string {
	const t = copy[locale].places;
	const readable = unitNumbers.map(readableUnitNumber).join(", ");
	const template = (unitNumbers.length === 1 ? t.districtSingular : t.districtPlural).replace(
		" {numbers}",
		"\u00A0{numbers}",
	);
	return fill(template, { numbers: readable });
}

function findLatestMembership(membership: readonly PlaceMembership[], entitledIn: string): PlaceMembership | undefined {
	return membership.find((m) => m.election === entitledIn) ?? membership.at(-1);
}

/** Build the /orte/ overview strictly preserving the order of listPlaces.places. */
export function buildPlacesOverview(placeList: PlaceList, catalogue: Catalogue, locale: Locale): PlacesOverviewModel {
	const t = copy[locale];
	const electionBySlug = new Map(catalogue.elections.map((ref) => [ref.slug, ref]));
	const places: PlaceOverviewCard[] = placeList.places.map((p) => {
		const ref = electionBySlug.get(p.entitled_in);
		const latestMem = findLatestMembership(p.membership, p.entitled_in);
		const electionsCount = p.membership.length;
		return {
			slug: p.slug,
			name: p.name,
			href: placePath(locale, p.slug),
			entitledText: formatCount(p.entitled, locale),
			entitledInTitle: ref ? ref.title[locale] : p.entitled_in,
			entitledInYear: ref ? isoYear(ref.date) : "",
			districtsText: latestMem ? formatDistrictNumbers(latestMem.unit_numbers, locale) : "",
			electionsCount,
			electionsCountText:
				electionsCount === 1
					? t.places.electionsCountSingular
					: fill(t.places.electionsCount, { count: electionsCount }),
			hasBreak: p.membership.some((m) => !m.comparable),
		};
	});

	const unresolved: UnresolvedPlaceElection[] = placeList.unresolved.map((u) => {
		const ref = electionBySlug.get(u.election);
		return {
			slug: u.election,
			title: ref ? ref.title[locale] : u.election,
			dateLabel: ref ? formatIsoDate(ref.date, locale) : "",
			href: ref ? electionPath(locale, ref.slug) : null,
			reason: u.reason[locale],
		};
	});

	return { places, unresolved };
}

export interface PlacesPageModel {
	readonly overview: PlacesOverviewModel;
	readonly heading: string;
	readonly latestPlacesSentence: SentenceModel | null;
	readonly latestPlacesTitle: string | null;
	readonly basisModel: CountingBasisModel | null;
	readonly termTracker: PageTermTracker;
}

export function buildPlacesPageModel(options: {
	readonly placeList: PlaceList;
	readonly catalogue: Catalogue;
	readonly detailsBySlug?: ReadonlyMap<string, ElectionDetail>;
	readonly locale: Locale;
}): PlacesPageModel {
	const { placeList, catalogue, detailsBySlug, locale } = options;
	const t = copy[locale];
	const overview = buildPlacesOverview(placeList, catalogue, locale);
	const heading = fill(t.places.heading, { municipality: catalogue.area.name });
	const termTracker = createPageTermTracker(locale, "places");

	let latestPlacesSentence: SentenceModel | null = null;
	let latestPlacesTitle: string | null = null;
	let basisModel: CountingBasisModel | null = null;
	if (detailsBySlug) {
		for (const ref of catalogue.elections) {
			const detail = detailsBySlug.get(ref.slug);
			if (!detail || detail.places.length === 0 || !detail.places_findings?.length) continue;
			const leading = detail.result[pickLeadingContestIndex(detail.result)];
			const pf =
				(leading ? detail.places_findings.find((item) => item.contest === leading.kind) : undefined) ??
				detail.places_findings[0];
			if (!pf) continue;
			const model =
				pf.basis === "all"
					? null
					: buildCountingBasisModel({
							basis: pf.basis,
							municipalityName: detail.area.name,
							examplePair: extractBallotBoxExamplePair(detail, { kind: pf.contest }, locale),
							locale,
							termTracker,
						});
			const sent = buildPlacesLedSentence({
				placesFindings: pf,
				locale,
				termTracker,
				omitBasisPhrase: Boolean(model?.visible && model.kind === "ballot_box"),
				electionSlug: ref.slug,
			});
			if (sent) {
				latestPlacesSentence = sent;
				latestPlacesTitle = ref.title[locale];
				basisModel = model;
				break;
			}
		}
	}

	return {
		overview,
		heading,
		latestPlacesSentence,
		latestPlacesTitle,
		basisModel,
		termTracker,
	};
}

/** Build every election row for one place (newest first, matching catalogue order). */
export function buildPlaceElectionRows(
	placeDetail: PlaceDetail,
	catalogue: Catalogue,
	detailsBySlug: ReadonlyMap<string, ElectionDetail>,
	locale: Locale,
	activeContest?: PartySeries["contest"],
): PlaceElectionRow[] {
	const t = copy[locale];
	const partyMap = indexParties(catalogue.parties);
	const rows: PlaceElectionRow[] = [];

	for (const ref of catalogue.elections) {
		const detail = detailsBySlug.get(ref.slug);
		const placeResult = detail?.places.find((p) => p.slug === placeDetail.slug);
		if (!placeResult) continue;

		const chosen =
			(activeContest ? placeResult.contests.find((c) => c.kind === activeContest) : undefined) ??
			placeResult.contests.find((c) => c.leads) ??
			placeResult.contests[0];
		if (!chosen) continue;
		const contestLabel = placeResult.contests.length > 1 ? (t.contests[chosen.kind] ?? chosen.kind) : null;
		const detailContestIdx = detail ? detail.result.findIndex((c) => c.kind === chosen.kind) : -1;
		const href =
			detail && detailContestIdx >= 0
				? electionContestPath(locale, ref.slug, detail.result, detailContestIdx)
				: electionPath(locale, ref.slug);
		const to = chosen.turnout;
		const primaryPct =
			to.basis === "ballot_box" ? to.ballot_box_percent : to.basis === "all" ? to.turnout_percent : null;
		const turnoutReason = primaryPct === null && to.turnout_reason ? to.turnout_reason[locale] : null;
		const votersOfEntitledText =
			to.voters !== null && to.entitled !== null
				? fill(t.place.votersOfEntitled, {
						voters: formatCount(to.voters, locale),
						entitled: formatCount(to.entitled, locale),
					})
				: null;
		const withCardCountText =
			to.with_card !== null ? fill(t.place.withCardCount, { count: formatCount(to.with_card, locale) }) : null;

		const strongest: StrongestEntry[] = chosen.options.slice(0, 3).map((opt) => ({
			label: opt.printed_short ?? opt.printed_name,
			shareText: formatSharePercent(opt.share_percent, opt.votes, locale),
			votesText: formatCount(opt.votes, locale),
			hasVotes: opt.votes !== null,
			colourClass: resolvePartyColourClass(opt.party_key, partyMap),
		}));

		rows.push({
			slug: ref.slug,
			href,
			year: isoYear(ref.date),
			dateLabel: formatIsoDate(ref.date, locale),
			title: ref.title[locale],
			kind: ref.kind,
			kindLabel: t.kindsShort[ref.kind],
			contestLabel,
			basis: to.basis,
			basisLabel: t.basisShort[to.basis],
			primaryPercentText: formatPercent(primaryPct, locale),
			votersOfEntitledText,
			turnoutReason,
			withCardPercentText: formatPercent(to.with_card_percent, locale),
			withCardCountText,
			strongest,
		});
	}

	return rows;
}

function normalizedUnitsKey(unitNumbers: readonly string[]): string {
	return unitNumbers.map(readableUnitNumber).join(",");
}

/**
 * Build the membership & evidence table for one place (newest run first).
 * Consecutive comparable elections with identical normalized districts and
 * identical evidence collapse into one row naming the first and last election.
 * A row never spans a comparability break.
 */
export function buildPlaceMembershipRows(
	placeDetail: PlaceDetail,
	catalogue: Catalogue,
	locale: Locale,
): PlaceMembershipRow[] {
	const electionBySlug = new Map(catalogue.elections.map((ref) => [ref.slug, ref]));
	const runs: { first: PlaceMembership; last: PlaceMembership; unitsKey: string }[] = [];

	for (const m of placeDetail.membership) {
		const unitsKey = normalizedUnitsKey(m.unit_numbers);
		const prev = runs.at(-1);
		const canMerge =
			prev?.first.comparable &&
			m.comparable &&
			prev.unitsKey === unitsKey &&
			prev.first.evidence.de === m.evidence.de &&
			prev.first.evidence.en === m.evidence.en;
		if (canMerge) {
			prev.last = m;
		} else {
			runs.push({ first: m, last: m, unitsKey });
		}
	}

	return runs.reverse().map(({ first, last }) => {
		const firstRef = electionBySlug.get(first.election);
		const isRange = first.election !== last.election;
		const lastRef = isRange ? electionBySlug.get(last.election) : undefined;
		return {
			electionSlug: first.election,
			electionHref: firstRef ? electionPath(locale, firstRef.slug) : null,
			electionTitle: firstRef ? firstRef.title[locale] : first.election,
			lastElectionSlug: isRange ? last.election : null,
			lastElectionHref: lastRef ? electionPath(locale, lastRef.slug) : null,
			lastElectionTitle: isRange ? (lastRef ? lastRef.title[locale] : last.election) : null,
			year: firstRef ? isoYear(firstRef.date) : "",
			districtsText: formatDistrictNumbers(last.unit_numbers, locale),
			comparable: first.comparable,
			breakReason: first.break_reason ? first.break_reason[locale] : null,
			evidence: first.evidence[locale],
		};
	});
}
