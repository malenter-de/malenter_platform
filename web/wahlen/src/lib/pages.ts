// Single list of pages for the elections portal (Requirement 4).
// German and English address, title, description and view of every page come
// from one entry; src/pages/[...route].astro renders all of them so no page
// file ever exists twice.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	Catalogue,
	ContestResult,
	ElectionDetail,
	ElectionKind,
	History,
	PartySeries,
	PlaceDetail,
	PlaceList,
	TurnoutHistory,
} from "./api/client.ts";
import { formatIsoDate } from "./format.ts";

export type ViewKind =
	| "home"
	| "elections"
	| "election"
	| "places"
	| "place"
	| "history"
	| "turnout"
	| "council"
	| "dates";
export type HeaderNavKey = "elections" | "places" | "council";
export type NavKey = "home" | HeaderNavKey | "dates";

export const KIND_SLUGS: Record<ElectionKind, Record<Locale, string>> = {
	federal: { de: "bundestag", en: "federal" },
	european: { de: "europa", en: "european" },
	state: { de: "landtag", en: "state" },
	district_council: { de: "kreistag", en: "district-council" },
	municipal_council: { de: "gemeinde", en: "municipal-council" },
	mayor: { de: "buergermeister", en: "mayor" },
	district_administrator: { de: "landrat", en: "district-administrator" },
	state_referendum: { de: "volksentscheid", en: "state-referendum" },
	municipal_referendum: { de: "buergerentscheid", en: "municipal-referendum" },
};

export const CONTEST_SLUGS: Record<ContestResult["kind"], Record<Locale, string>> = {
	first_vote: { de: "erststimme", en: "first-vote" },
	second_vote: { de: "zweitstimme", en: "second-vote" },
	single: { de: "ergebnis", en: "result" },
	question: { de: "frage", en: "question" },
};

const SERIES_CONTEST_PRECEDENCE: readonly PartySeries["contest"][] = ["second_vote", "single", "first_vote"];

export interface PageDefinition {
	readonly id: string;
	readonly view: ViewKind;
	readonly navKey: NavKey;
	readonly paths: Readonly<Record<Locale, string>>;
	readonly titles: Readonly<Record<Locale, string | undefined>>;
	readonly descriptions: Readonly<Record<Locale, string>>;
	readonly filterKind?: ElectionKind;
	readonly electionSlug?: string;
	readonly placeSlug?: string;
	readonly seriesKind?: ElectionKind;
	readonly contestKind?: ContestResult["kind"];
	readonly contestIndex?: number;
}

const HOME_ROUTES: Readonly<Record<Locale, string>> = { de: "/", en: "/en/" };
const ELECTIONS_ROUTES: Readonly<Record<Locale, string>> = { de: "/wahlen/", en: "/en/elections/" };
const PLACES_ROUTES: Readonly<Record<Locale, string>> = { de: "/orte/", en: "/en/places/" };
const TURNOUT_ROUTES: Readonly<Record<Locale, string>> = { de: "/wahlbeteiligung/", en: "/en/turnout/" };
const COUNCIL_ROUTES: Readonly<Record<Locale, string>> = { de: "/gemeindevertretung/", en: "/en/municipal-council/" };
const DATES_ROUTES: Readonly<Record<Locale, string>> = { de: "/termine/", en: "/en/dates/" };
const ICS_PATHS: Readonly<Record<Locale, string>> = { de: "/termine/wahlen.ics", en: "/en/dates/elections.ics" };

/** Static top-level route table: only views that exist today are registered here. */
export const STATIC_ROUTES: Readonly<Partial<Record<NavKey, Readonly<Record<Locale, string>>>>> = {
	home: HOME_ROUTES,
	elections: ELECTIONS_ROUTES,
	places: PLACES_ROUTES,
	council: COUNCIL_ROUTES,
	dates: DATES_ROUTES,
};

/** Planned header navigation entries, filtered to pages that actually exist. */
const HEADER_NAV_ORDER: readonly HeaderNavKey[] = ["elections", "places", "council"];

export function headerNavItems(
	locale: Locale,
	available?: Readonly<Partial<Record<HeaderNavKey, boolean>>>,
): Array<{ key: HeaderNavKey; href: string; label: string }> {
	const t = copy[locale];
	const items: Array<{ key: HeaderNavKey; href: string; label: string }> = [];
	for (const key of HEADER_NAV_ORDER) {
		if (available && available[key] === false) continue;
		const route = STATIC_ROUTES[key];
		if (!route) continue;
		items.push({ key, href: route[locale], label: t.nav[key] });
	}
	return items;
}

export function councilPath(locale: Locale): string {
	return COUNCIL_ROUTES[locale];
}

export function datesPath(locale: Locale): string {
	return DATES_ROUTES[locale];
}

export function icsPath(locale: Locale): string {
	return ICS_PATHS[locale];
}

/** Route param for Astro's `[...calendar].ics.ts` endpoint (without leading slash or `.ics`). */
export function icsRouteParam(locale: Locale): string {
	return ICS_PATHS[locale].replace(/^\/+/, "").replace(/\.ics$/, "");
}

export function homePath(locale: Locale): string {
	return HOME_ROUTES[locale];
}

export function electionsPath(locale: Locale, kind?: ElectionKind): string {
	const base = ELECTIONS_ROUTES[locale];
	if (!kind) return base;
	return `${base}${KIND_SLUGS[kind][locale]}/`;
}

export function placesPath(locale: Locale): string {
	return PLACES_ROUTES[locale];
}

export function turnoutPath(locale: Locale): string {
	return TURNOUT_ROUTES[locale];
}

export function distinctSeriesContests(series: readonly PartySeries[]): PartySeries["contest"][] {
	const present = new Set<PartySeries["contest"]>();
	for (const s of series) present.add(s.contest);
	return SERIES_CONTEST_PRECEDENCE.filter((c) => present.has(c));
}

export function placePath(
	locale: Locale,
	slug: string,
	kind?: ElectionKind,
	isDefaultKind = true,
	contest?: PartySeries["contest"],
	isLeadingContest = true,
): string {
	const base = locale === "de" ? `/ort/${slug}/` : `/en/place/${slug}/`;
	const kindPart = kind && !isDefaultKind ? `${KIND_SLUGS[kind][locale]}/` : "";
	const contestPart = contest && !isLeadingContest ? `${CONTEST_SLUGS[contest][locale]}/` : "";
	return `${base}${kindPart}${contestPart}`;
}

export function historyPath(
	locale: Locale,
	kind: ElectionKind,
	contest?: PartySeries["contest"],
	isLeadingContest = true,
): string {
	const base = locale === "de" ? `/verlauf/${KIND_SLUGS[kind].de}/` : `/en/history/${KIND_SLUGS[kind].en}/`;
	if (!contest || isLeadingContest) return base;
	return `${base}${CONTEST_SLUGS[contest][locale]}/`;
}

export function pickLeadingContestIndex(contests: readonly ContestResult[]): number {
	const idx = contests.findIndex((c) => c.leads);
	if (idx >= 0) return idx;
	return 0;
}

export function contestOrdinalInKind(
	contests: readonly ContestResult[],
	targetIndex: number,
): { ordinal: number; totalOfKind: number } {
	const target = contests[targetIndex];
	if (!target) return { ordinal: 1, totalOfKind: 0 };
	const seen: number[] = [];
	let ordinal = 1;
	for (const [idx, c] of contests.entries()) {
		if (c.kind === target.kind) {
			const pos = seen.push(idx);
			if (idx === targetIndex) ordinal = pos;
		}
	}
	return { ordinal, totalOfKind: seen.length };
}

export function contestDisplayLabel(contests: readonly ContestResult[], contestIndex: number, locale: Locale): string {
	const contest = contests[contestIndex];
	if (!contest) return "";
	const base = copy[locale].contests[contest.kind] ?? contest.kind;
	const { ordinal, totalOfKind } = contestOrdinalInKind(contests, contestIndex);
	return totalOfKind > 1 ? `${base} ${ordinal}` : base;
}

export function contestRouteSlug(contests: readonly ContestResult[], contestIndex: number, locale: Locale): string {
	const contest = contests[contestIndex];
	if (!contest) return "";
	const base = CONTEST_SLUGS[contest.kind][locale];
	const { ordinal, totalOfKind } = contestOrdinalInKind(contests, contestIndex);
	return totalOfKind > 1 ? `${base}-${ordinal}` : base;
}

export function electionPath(
	locale: Locale,
	slug: string,
	contestKind?: ContestResult["kind"],
	isLeading = true,
): string {
	const base = locale === "de" ? `/wahl/${slug}/` : `/en/election/${slug}/`;
	if (!contestKind || isLeading) return base;
	return `${base}${CONTEST_SLUGS[contestKind][locale]}/`;
}

export function electionContestPath(
	locale: Locale,
	slug: string,
	contests: readonly ContestResult[],
	contestIndex: number,
): string {
	const base = locale === "de" ? `/wahl/${slug}/` : `/en/election/${slug}/`;
	const leadingIndex = pickLeadingContestIndex(contests);
	if (contestIndex === leadingIndex || !contests[contestIndex]) return base;
	return `${base}${contestRouteSlug(contests, contestIndex, locale)}/`;
}

/** Convert a leading/trailing-slashed path into Astro's [...route] param value. */
export function pathToRouteParam(pathname: string): string | undefined {
	const trimmed = pathname.replace(/^\/+|\/+$/g, "");
	return trimmed.length === 0 ? undefined : trimmed;
}

/** Collect every ElectionKind present in elections or gaps, preserving contract enum order. */
export function activeElectionKinds(catalogue: Catalogue): ElectionKind[] {
	const present = new Set<ElectionKind>();
	for (const e of catalogue.elections) present.add(e.kind);
	for (const g of catalogue.gaps) present.add(g.kind);
	return (Object.keys(KIND_SLUGS) as ElectionKind[]).filter((k) => present.has(k));
}

/** Collect ElectionKinds that actually have published elections (and thus a history answer). */
export function publishedElectionKinds(catalogue: Catalogue): ElectionKind[] {
	const present = new Set<ElectionKind>();
	for (const e of catalogue.elections) present.add(e.kind);
	return (Object.keys(KIND_SLUGS) as ElectionKind[]).filter((k) => present.has(k));
}

export interface BuildPageListExtras {
	readonly placeList?: PlaceList;
	readonly placesBySlug?: ReadonlyMap<string, PlaceDetail>;
	readonly historiesByKind?: ReadonlyMap<ElectionKind, History>;
	readonly turnoutHistory?: TurnoutHistory;
	readonly hasCouncil?: boolean;
	readonly hasComing?: boolean;
}

/**
 * Build the complete, single list of pages (German + English per entry) for
 * the active catalogue and its loaded frozen read-API answers.
 */
export function buildPageList(
	catalogue: Catalogue,
	detailsBySlug: ReadonlyMap<string, ElectionDetail>,
	extras: BuildPageListExtras = {},
): PageDefinition[] {
	const municipality = catalogue.area.name;
	const pages: PageDefinition[] = [
		{
			id: "home",
			view: "home",
			navKey: "home",
			paths: { de: homePath("de"), en: homePath("en") },
			titles: { de: undefined, en: undefined },
			descriptions: {
				de: fill(copy.de.meta.homeDescription, { municipality }),
				en: fill(copy.en.meta.homeDescription, { municipality }),
			},
		},
		{
			id: "elections",
			view: "elections",
			navKey: "elections",
			paths: { de: electionsPath("de"), en: electionsPath("en") },
			titles: {
				de: fill(copy.de.elections.heading, { municipality }),
				en: fill(copy.en.elections.heading, { municipality }),
			},
			descriptions: {
				de: fill(copy.de.meta.electionsDescription, { municipality }),
				en: fill(copy.en.meta.electionsDescription, { municipality }),
			},
		},
	];

	for (const kind of activeElectionKinds(catalogue)) {
		pages.push({
			id: `elections:${kind}`,
			view: "elections",
			navKey: "elections",
			filterKind: kind,
			paths: { de: electionsPath("de", kind), en: electionsPath("en", kind) },
			titles: {
				de: fill(copy.de.elections.headingKind, { kind: copy.de.kinds[kind], municipality }),
				en: fill(copy.en.elections.headingKind, { kind: copy.en.kinds[kind], municipality }),
			},
			descriptions: {
				de: fill(copy.de.meta.electionsKindDescription, { kind: copy.de.kinds[kind], municipality }),
				en: fill(copy.en.meta.electionsKindDescription, { kind: copy.en.kinds[kind], municipality }),
			},
		});
	}

	const describeElection = (
		locale: Locale,
		title: string,
		date: string,
		detail: ElectionDetail | undefined,
	): string => {
		const m = copy[locale].meta;
		const hasVotes = (detail?.result.length ?? 0) > 0;
		const hasPlaces = (detail?.places.length ?? 0) > 0;
		const hasSeats = detail?.seats !== null && detail?.seats !== undefined;
		const tpl = hasVotes
			? hasPlaces
				? m.electionDescription
				: m.electionDescriptionNoPlaces
			: hasSeats
				? m.electionDescriptionSeatsOnly
				: m.electionDescriptionBasic;
		return fill(tpl, { title, date: formatIsoDate(date, locale), municipality });
	};

	for (const ref of catalogue.elections) {
		const detail = detailsBySlug.get(ref.slug);
		const contests = detail?.result ?? [];
		const leadingIndex = pickLeadingContestIndex(contests);
		const leading = contests[leadingIndex];

		pages.push({
			id: `election:${ref.slug}`,
			view: "election",
			navKey: "elections",
			electionSlug: ref.slug,
			contestKind: leading?.kind,
			contestIndex: leading ? leadingIndex : undefined,
			paths: { de: electionPath("de", ref.slug), en: electionPath("en", ref.slug) },
			titles: { de: ref.title.de, en: ref.title.en },
			descriptions: {
				de: describeElection("de", ref.title.de, ref.date, detail),
				en: describeElection("en", ref.title.en, ref.date, detail),
			},
		});

		for (const [idx, contest] of contests.entries()) {
			if (idx === leadingIndex) continue;
			const labelDe = contestDisplayLabel(contests, idx, "de");
			const labelEn = contestDisplayLabel(contests, idx, "en");
			pages.push({
				id: `election:${ref.slug}:${contest.kind}:${idx}`,
				view: "election",
				navKey: "elections",
				electionSlug: ref.slug,
				contestKind: contest.kind,
				contestIndex: idx,
				paths: {
					de: electionContestPath("de", ref.slug, contests, idx),
					en: electionContestPath("en", ref.slug, contests, idx),
				},
				titles: {
					de: `${ref.title.de} – ${labelDe}`,
					en: `${ref.title.en} – ${labelEn}`,
				},
				descriptions: {
					de: describeElection("de", `${ref.title.de} (${labelDe})`, ref.date, detail),
					en: describeElection("en", `${ref.title.en} (${labelEn})`, ref.date, detail),
				},
			});
		}
	}

	if (extras.placeList) {
		pages.push({
			id: "places",
			view: "places",
			navKey: "places",
			paths: { de: placesPath("de"), en: placesPath("en") },
			titles: {
				de: fill(copy.de.places.heading, { municipality }),
				en: fill(copy.en.places.heading, { municipality }),
			},
			descriptions: {
				de: fill(copy.de.meta.placesDescription, { municipality }),
				en: fill(copy.en.meta.placesDescription, { municipality }),
			},
		});

		for (const entry of extras.placeList.places) {
			const detail = extras.placesBySlug?.get(entry.slug);
			const kinds = detail?.kinds ?? [];
			const defaultKind = kinds[0]?.kind;

			if (kinds.length === 0) {
				pages.push({
					id: `place:${entry.slug}`,
					view: "place",
					navKey: "places",
					placeSlug: entry.slug,
					paths: { de: placePath("de", entry.slug), en: placePath("en", entry.slug) },
					titles: { de: entry.name, en: entry.name },
					descriptions: {
						de: fill(copy.de.meta.placeDescription, { place: entry.name, municipality }),
						en: fill(copy.en.meta.placeDescription, { place: entry.name, municipality }),
					},
				});
				continue;
			}

			for (const [kIdx, kindEntry] of kinds.entries()) {
				const isDefaultKind = kIdx === 0 || kindEntry.kind === defaultKind;
				const contests = distinctSeriesContests(kindEntry.series);
				const leadingContest = contests[0];

				pages.push({
					id: isDefaultKind ? `place:${entry.slug}` : `place:${entry.slug}:${kindEntry.kind}`,
					view: "place",
					navKey: "places",
					placeSlug: entry.slug,
					seriesKind: kindEntry.kind,
					contestKind: leadingContest,
					paths: {
						de: placePath("de", entry.slug, kindEntry.kind, isDefaultKind),
						en: placePath("en", entry.slug, kindEntry.kind, isDefaultKind),
					},
					titles: {
						de: isDefaultKind ? entry.name : `${entry.name} – ${copy.de.kinds[kindEntry.kind]}`,
						en: isDefaultKind ? entry.name : `${entry.name} – ${copy.en.kinds[kindEntry.kind]}`,
					},
					descriptions: {
						de: fill(copy.de.meta.placeDescription, { place: entry.name, municipality }),
						en: fill(copy.en.meta.placeDescription, { place: entry.name, municipality }),
					},
				});

				for (const contest of contests.slice(1)) {
					pages.push({
						id: `place:${entry.slug}:${kindEntry.kind}:${contest}`,
						view: "place",
						navKey: "places",
						placeSlug: entry.slug,
						seriesKind: kindEntry.kind,
						contestKind: contest,
						paths: {
							de: placePath("de", entry.slug, kindEntry.kind, isDefaultKind, contest, false),
							en: placePath("en", entry.slug, kindEntry.kind, isDefaultKind, contest, false),
						},
						titles: {
							de: `${entry.name} – ${copy.de.kinds[kindEntry.kind]} (${copy.de.contests[contest]})`,
							en: `${entry.name} – ${copy.en.kinds[kindEntry.kind]} (${copy.en.contests[contest]})`,
						},
						descriptions: {
							de: fill(copy.de.meta.placeDescription, { place: entry.name, municipality }),
							en: fill(copy.en.meta.placeDescription, { place: entry.name, municipality }),
						},
					});
				}
			}
		}
	}

	if (extras.historiesByKind) {
		for (const kind of publishedElectionKinds(catalogue)) {
			const history = extras.historiesByKind.get(kind);
			if (!history) continue;
			const contests = distinctSeriesContests(history.series);
			const leadingContest = contests[0];

			pages.push({
				id: `history:${kind}`,
				view: "history",
				navKey: "elections",
				seriesKind: kind,
				contestKind: leadingContest,
				paths: { de: historyPath("de", kind), en: historyPath("en", kind) },
				titles: {
					de: fill(copy.de.history.heading, { kind: copy.de.kinds[kind], municipality }),
					en: fill(copy.en.history.heading, { kind: copy.en.kinds[kind], municipality }),
				},
				descriptions: {
					de: fill(copy.de.meta.historyDescription, { kind: copy.de.kinds[kind], municipality }),
					en: fill(copy.en.meta.historyDescription, { kind: copy.en.kinds[kind], municipality }),
				},
			});

			for (const contest of contests.slice(1)) {
				pages.push({
					id: `history:${kind}:${contest}`,
					view: "history",
					navKey: "elections",
					seriesKind: kind,
					contestKind: contest,
					paths: {
						de: historyPath("de", kind, contest, false),
						en: historyPath("en", kind, contest, false),
					},
					titles: {
						de: `${fill(copy.de.history.heading, { kind: copy.de.kinds[kind], municipality })} – ${copy.de.contests[contest]}`,
						en: `${fill(copy.en.history.heading, { kind: copy.en.kinds[kind], municipality })} – ${copy.en.contests[contest]}`,
					},
					descriptions: {
						de: fill(copy.de.meta.historyDescription, { kind: copy.de.kinds[kind], municipality }),
						en: fill(copy.en.meta.historyDescription, { kind: copy.en.kinds[kind], municipality }),
					},
				});
			}
		}
	}

	if (extras.turnoutHistory) {
		pages.push({
			id: "turnout",
			view: "turnout",
			navKey: "elections",
			paths: { de: turnoutPath("de"), en: turnoutPath("en") },
			titles: {
				de: fill(copy.de.turnout.heading, { municipality }),
				en: fill(copy.en.turnout.heading, { municipality }),
			},
			descriptions: {
				de: fill(copy.de.meta.turnoutDescription, { municipality }),
				en: fill(copy.en.meta.turnoutDescription, { municipality }),
			},
		});
	}

	if (extras.hasCouncil) {
		pages.push({
			id: "council",
			view: "council",
			navKey: "council",
			paths: { de: councilPath("de"), en: councilPath("en") },
			titles: {
				de: fill(copy.de.council.heading, { municipality }),
				en: fill(copy.en.council.heading, { municipality }),
			},
			descriptions: {
				de: fill(copy.de.meta.councilDescription, { municipality }),
				en: fill(copy.en.meta.councilDescription, { municipality }),
			},
		});
	}

	if (extras.hasComing) {
		pages.push({
			id: "dates",
			view: "dates",
			navKey: "dates",
			paths: { de: datesPath("de"), en: datesPath("en") },
			titles: {
				de: fill(copy.de.dates.heading, { municipality }),
				en: fill(copy.en.dates.heading, { municipality }),
			},
			descriptions: {
				de: fill(copy.de.meta.datesDescription, { municipality }),
				en: fill(copy.en.meta.datesDescription, { municipality }),
			},
		});
	}

	return pages;
}
