// Canonical URL paths, slugs and navigation helpers for the elections portal.
// Re-exported by src/lib/pages.ts so every caller has one single source of truth.

import type { Locale } from "web-shared/locales";
import type { GlossaryTermId } from "../copy/glossary-de.ts";
import { copy } from "../copy/index.ts";
import type { Catalogue, ContestResult, ElectionKind, History, PartySeries } from "./api/client.ts";
import { loadWahlenWordsSync } from "./portal-config.ts";

export type { GlossaryTermId };

const activeWords = loadWahlenWordsSync();

export type ViewKind =
	| "home"
	| "elections"
	| "election"
	| "places"
	| "place"
	| "history"
	| "turnout"
	| "council"
	| "dates"
	| "directVotes"
	| "data"
	| "method"
	| "glossary"
	| "askAi";
export type HeaderNavKey = "elections" | "places" | "history" | "council" | "dates";
export type NavKey = "home" | HeaderNavKey | "directVotes" | "data" | "method" | "glossary" | "askAi";

export type BriefFixedTopic = "overview" | "places" | "turnout" | "council" | "terms" | "gaps";
export type BriefTopicId = BriefFixedTopic | `kind:${ElectionKind}`;

/** Return true for direct-vote referendum kinds, which are not election kinds. */
export function isReferendumKind(kind: ElectionKind): boolean {
	return kind === "state_referendum" || kind === "municipal_referendum";
}

export const KIND_SLUGS: Record<ElectionKind, Record<Locale, string>> = {
	federal: { de: "bundestag", en: "federal" },
	european: { de: "europa", en: "european" },
	state: { de: "landtag", en: "state" },
	district_council: { de: "kreistag", en: "district-council" },
	municipal_council: { de: activeWords.de.municipality.slug, en: activeWords.en.council.slug },
	mayor: { de: "buergermeister", en: "mayor" },
	district_administrator: { de: "landrat", en: "district-administrator" },
	state_referendum: { de: "volksentscheid", en: "state-referendum" },
	municipal_referendum: {
		de: "buergerentscheid",
		en: `${activeWords.en.municipality.adjective
			.trim()
			.toLowerCase()
			.replace(/[^a-z0-9]+/g, "-")}-referendum`,
	},
};

export const CONTEST_SLUGS: Record<ContestResult["kind"], Record<Locale, string>> = {
	first_vote: { de: "erststimme", en: "first-vote" },
	second_vote: { de: "zweitstimme", en: "second-vote" },
	single: { de: "ergebnis", en: "result" },
	question: { de: "frage", en: "question" },
};

const SERIES_CONTEST_PRECEDENCE: readonly PartySeries["contest"][] = ["second_vote", "single", "first_vote"];

const HOME_ROUTES: Readonly<Record<Locale, string>> = { de: "/", en: "/en/" };
const ELECTIONS_ROUTES: Readonly<Record<Locale, string>> = { de: "/wahlen/", en: "/en/elections/" };
const PLACES_ROUTES: Readonly<Record<Locale, string>> = { de: "/orte/", en: "/en/places/" };
const HISTORY_INDEX_ROUTES: Readonly<Record<Locale, string>> = { de: "/verlauf/", en: "/en/history/" };
const TURNOUT_ROUTES: Readonly<Record<Locale, string>> = {
	de: "/verlauf/wahlbeteiligung/",
	en: "/en/history/turnout/",
};
const COUNCIL_ROUTES: Readonly<Record<Locale, string>> = {
	de: `/${activeWords.de.council.slug}/`,
	en: `/en/${activeWords.en.council.slug}/`,
};
const DATES_ROUTES: Readonly<Record<Locale, string>> = { de: "/termine/", en: "/en/dates/" };
const DIRECT_VOTES_ROUTES: Readonly<Record<Locale, string>> = { de: "/abstimmungen/", en: "/en/direct-votes/" };
const DATA_ROUTES: Readonly<Record<Locale, string>> = { de: "/daten/", en: "/en/data/" };
const METHOD_ROUTES: Readonly<Record<Locale, string>> = { de: "/methode/", en: "/en/method/" };
const GLOSSARY_ROUTES: Readonly<Record<Locale, string>> = { de: "/glossar/", en: "/en/glossary/" };
const ASK_AI_ROUTES: Readonly<Record<Locale, string>> = { de: "/ki-fragen/", en: "/en/ask-ai/" };
const ICS_PATHS: Readonly<Record<Locale, string>> = { de: "/termine/wahlen.ics", en: "/en/dates/elections.ics" };
const LLMS_PATHS: Readonly<Record<Locale, string>> = { de: "/llms.txt", en: "/en/llms.txt" };
export const OPENAPI_PATH = "/openapi.yaml";
export const AKTUELL_JSON_PATH = "/aktuell.json";
export const LATEST_DATASET_PREFIX = "/daten/wahlen/aktuell/";
export const LATEST_API_PREFIX = "/daten/wahlen/aktuell/api";

const BRIEF_FIXED_PARTS: Readonly<Record<BriefFixedTopic, Readonly<Record<Locale, string>>>> = {
	overview: { de: "kompakt", en: "brief" },
	places: { de: "orte", en: "places" },
	turnout: { de: "wahlbeteiligung", en: "turnout" },
	council: { de: activeWords.de.council.slug, en: activeWords.en.council.briefSlug },
	terms: { de: "begriffe", en: "terms" },
	gaps: { de: "luecken", en: "gaps" },
};

export const AI_APP_LINKS = [
	{ id: "chatgpt", name: "ChatGPT", url: "https://chatgpt.com/" },
	{ id: "gemini", name: "Gemini", url: "https://gemini.google.com/" },
	{ id: "claude", name: "Claude", url: "https://claude.ai/" },
] as const;

/** Static top-level route table: only views that exist today are registered here. */
export const STATIC_ROUTES: Readonly<Partial<Record<NavKey, Readonly<Record<Locale, string>>>>> = {
	home: HOME_ROUTES,
	elections: ELECTIONS_ROUTES,
	places: PLACES_ROUTES,
	history: HISTORY_INDEX_ROUTES,
	council: COUNCIL_ROUTES,
	dates: DATES_ROUTES,
	directVotes: DIRECT_VOTES_ROUTES,
	data: DATA_ROUTES,
	method: METHOD_ROUTES,
	glossary: GLOSSARY_ROUTES,
	askAi: ASK_AI_ROUTES,
};

const HEADER_NAV_ORDER: readonly HeaderNavKey[] = ["elections", "places", "history", "council", "dates"];

export function headerNavItems(
	locale: Locale,
	available?: Readonly<Partial<Record<HeaderNavKey, boolean>>>,
	historyHref?: string,
): Array<{ key: HeaderNavKey; href: string; label: string }> {
	const t = copy[locale];
	const items: Array<{ key: HeaderNavKey; href: string; label: string }> = [];
	for (const key of HEADER_NAV_ORDER) {
		if (available && available[key] === false) continue;
		const route = STATIC_ROUTES[key];
		if (!route) continue;
		const href = key === "history" && historyHref ? historyHref : route[locale];
		items.push({ key, href, label: t.nav[key] });
	}
	return items;
}

/** Return the non-referendum election kind with the most recent election date in the release. */
export function latestHistoryKind(
	catalogue: Catalogue,
	historiesByKind?: ReadonlyMap<ElectionKind, History>,
): ElectionKind | null {
	let bestKind: ElectionKind | null = null;
	let bestDate = "";
	for (const ref of catalogue.elections) {
		if (isReferendumKind(ref.kind)) continue;
		if (historiesByKind && !historiesByKind.has(ref.kind)) continue;
		if (bestKind === null || ref.date > bestDate) {
			bestKind = ref.kind;
			bestDate = ref.date;
		}
	}
	if (bestKind !== null) return bestKind;
	const published = publishedElectionKinds(catalogue);
	if (historiesByKind) {
		return published.find((k) => historiesByKind.has(k)) ?? null;
	}
	return published[0] ?? null;
}

export function councilPath(locale: Locale): string {
	return COUNCIL_ROUTES[locale];
}

export function datesPath(locale: Locale): string {
	return DATES_ROUTES[locale];
}

export function directVotesPath(locale: Locale): string {
	return DIRECT_VOTES_ROUTES[locale];
}

export function icsPath(locale: Locale): string {
	return ICS_PATHS[locale];
}

/** Route param for Astro's `[...calendar].ics.ts` endpoint (without leading slash or `.ics`). */
export function icsRouteParam(locale: Locale): string {
	return ICS_PATHS[locale].replace(/^\/+/, "").replace(/\.ics$/, "");
}

export function dataPath(locale: Locale): string {
	return DATA_ROUTES[locale];
}

export function methodPath(locale: Locale): string {
	return METHOD_ROUTES[locale];
}

export function glossaryPath(locale: Locale): string {
	return GLOSSARY_ROUTES[locale];
}

export function glossaryAnchor(locale: Locale, id: GlossaryTermId): string {
	return `${GLOSSARY_ROUTES[locale]}#${id}`;
}

export function askAiPath(locale: Locale): string {
	return ASK_AI_ROUTES[locale];
}

export function briefFixedPart(locale: Locale, topic: BriefFixedTopic): string {
	return BRIEF_FIXED_PARTS[topic][locale];
}

export function briefKindPart(locale: Locale, kind: ElectionKind): string {
	return KIND_SLUGS[kind][locale];
}

export function briefPartRoute(locale: Locale, part: string): string {
	return locale === "de" ? `/wahlen-${part}.txt` : `/en/elections-${part}.txt`;
}

export function briefOverviewPath(locale: Locale): string {
	return briefPartRoute(locale, briefFixedPart(locale, "overview"));
}

export function llmsPath(locale: Locale): string {
	return LLMS_PATHS[locale];
}

/** Route param for Astro's `[...llms].txt.ts` endpoint (without leading slash or `.txt`). */
export function llmsRouteParam(locale: Locale): string {
	return LLMS_PATHS[locale].replace(/^\/+/, "").replace(/\.txt$/, "");
}

export function datasetPrefixRoute(releaseLabel: string): string {
	return `/daten/wahlen/${releaseLabel}/`;
}

export function datasetFileRoute(releaseLabel: string, fileName: string): string {
	return `/daten/wahlen/${releaseLabel}/${fileName}`;
}

export function frozenApiPrefixRoute(releaseLabel: string): string {
	return `/daten/wahlen/${releaseLabel}/api`;
}

export function frozenApiPath(releaseLabel: string, operationPath: string): string {
	const normalized = operationPath.startsWith("/") ? operationPath : `/${operationPath}`;
	return `${frozenApiPrefixRoute(releaseLabel)}${normalized}.json`;
}

export function frozenApiUrl(site: URL | string | undefined, releaseLabel: string, operationPath: string): string {
	const rel = frozenApiPath(releaseLabel, operationPath);
	return site ? new URL(rel, site).href : rel;
}

export function latestFrozenApiPath(operationPath: string): string {
	const normalized = operationPath.startsWith("/") ? operationPath : `/${operationPath}`;
	return `${LATEST_API_PREFIX}${normalized}.json`;
}

export function latestFrozenApiUrl(site: URL | string | undefined, operationPath: string): string {
	const rel = latestFrozenApiPath(operationPath);
	return site ? new URL(rel, site).href : rel;
}

export function homePath(locale: Locale): string {
	return HOME_ROUTES[locale];
}

export function electionsPath(locale: Locale): string {
	return ELECTIONS_ROUTES[locale];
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

/**
 * The elections that held ``contest``. An election whose figures belong to other contests only
 * had no such vote (one-vote ballots have no first votes), so nobody can have missed it.
 */
export function pointsWithContest<P extends { readonly election: string }>(
	points: readonly P[],
	series: readonly PartySeries[],
	contest: PartySeries["contest"],
): P[] {
	const electionsOf = (own: boolean): Set<string> =>
		new Set(
			series
				.filter((s) => (s.contest === contest) === own)
				.flatMap((s) => s.points.filter((p) => p.share_percent !== null || p.votes !== null).map((p) => p.election)),
		);
	const withFigures = electionsOf(true);
	const elsewhere = electionsOf(false);
	return points.filter((p) => withFigures.has(p.election) || !elsewhere.has(p.election));
}

/**
 * The notes of a kind: when a continuation rule remapped an earlier contest
 * onto one line (marked by ``source_contest``), only that continued contest
 * shows the note so sibling contests (such as first votes) stay clean; when no
 * continuation remapped any line (an unjoined ballot-structure break), every
 * contest carries the break note. A contest with figures both before and after a
 * remapped election has such a break inside its own line, so it shows the notes too.
 */
export function seriesContestNotes<N>(
	notes: readonly N[] | undefined,
	series: readonly PartySeries[],
	contest: PartySeries["contest"],
): readonly N[] {
	const hasAnyContinuation = series.some((s) => s.points.some((p) => p.source_contest !== undefined));
	if (!hasAnyContinuation) return notes ?? [];
	const continued = series.some((s) => s.contest === contest && s.points.some((p) => p.source_contest !== undefined));
	if (continued) return notes ?? [];
	if (contest === "single" && series.some((s) => s.contest === "single")) return notes ?? [];
	const remapped = series.flatMap((s) => s.points.filter((p) => p.source_contest !== undefined).map((p) => p.date));
	const own = series
		.filter((s) => s.contest === contest)
		.flatMap((s) => s.points.filter((p) => p.share_percent !== null || p.votes !== null).map((p) => p.date));
	if (remapped.some((day) => own.some((d) => d < day) && own.some((d) => d > day))) return notes ?? [];
	return [];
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

/** Compute a stable URL segment for one election in a history timeline (4-digit year, or slug on same-year collision). */
export function historyYearToken(
	points: readonly { readonly election: string; readonly date: string }[],
	electionSlug: string,
): string {
	const seenYears = new Set<string>();
	const duplicateYears = new Set<string>();
	let targetYear: string | null = null;
	for (const pt of points) {
		const year = pt.date.slice(0, 4);
		if (seenYears.has(year)) duplicateYears.add(year);
		else seenYears.add(year);
		if (pt.election === electionSlug) targetYear = year;
	}
	if (!targetYear || duplicateYears.has(targetYear)) return electionSlug;
	return targetYear;
}

export function historyPath(
	locale: Locale,
	kind: ElectionKind,
	contest?: PartySeries["contest"],
	isLeadingContest = true,
): string {
	const base = locale === "de" ? `/verlauf/${KIND_SLUGS[kind].de}/` : `/en/history/${KIND_SLUGS[kind].en}/`;
	const contestPart = contest && !isLeadingContest ? `${CONTEST_SLUGS[contest][locale]}/` : "";
	return `${base}${contestPart}`;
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

/** Collect non-referendum ElectionKinds that actually have published elections (and thus a history answer). */
export function publishedElectionKinds(catalogue: Catalogue): ElectionKind[] {
	const present = new Set<ElectionKind>();
	for (const e of catalogue.elections) {
		if (!isReferendumKind(e.kind)) present.add(e.kind);
	}
	return (Object.keys(KIND_SLUGS) as ElectionKind[]).filter((k) => present.has(k));
}
