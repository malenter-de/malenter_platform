// Pure search, filter, day-grouping, covering-feed, and SSR-window logic for
// the calendar portal. Re-exports date-keys and url-safety helpers so callers
// keep one import point. Computes no rules about dates.

import type { CalendarDate, EventText, Feed, Tag } from "./api/types.ts";
import {
	addDaysToDateKey,
	addMonthsToMonthKey,
	buildMonthDayMap,
	compareDatesWithinDay,
	deCollator,
	getBerlinDateKey,
	getBerlinTimeHHMM,
	getDisplayDay,
	getEffectiveEndOn,
	getIsoWeekday,
	getMonthGrid,
	getMonthRange,
	getWeekendRange,
	isMultiDayDate,
	LOCAL_TIME_ZONE,
	type MonthCell,
	monthHasDates,
	overlapsRange,
} from "./date-keys.ts";
import {
	buildRegularEventSummaries,
	groupUpcomingByEventId,
	isRegularDate,
	isRegularException,
	type RegularEventSummary,
} from "./regular-events.ts";

export type TimeFilter = "all" | "heute" | "wochenende" | "monat";
export type ViewMode = "liste" | "monat";

export interface CalendarFilters {
	readonly q: string;
	readonly zeit: TimeFilter;
	readonly ort: string;
	readonly art: string;
	readonly quelle: string;
	readonly thema?: readonly string[];
}

export interface UrlViewState extends CalendarFilters {
	readonly thema: readonly string[];
	readonly ansicht: ViewMode;
	readonly monat: string;
	readonly tag: string;
	readonly regelmaessig?: boolean;
}

export interface DayGroup {
	readonly groupKey: string;
	readonly dayKey: string;
	readonly isToday: boolean;
	readonly isTomorrow: boolean;
	readonly dates: readonly CalendarDate[];
}

export interface CoveringFeedMatch {
	readonly feed: Feed;
	readonly feedUpcomingCount: number;
	readonly selectedCount: number;
	readonly holdsMore: boolean;
}

export interface PreparedDate {
	readonly date: CalendarDate;
	readonly titleHaystack: string;
	readonly haystack: string;
	readonly textHaystack: string;
	readonly effectiveEndOn: string;
	readonly displayDay: string | null;
	readonly startTimeHHMM: string;
}

/**
 * Case-insensitive and umlaut-equivalent normalization (`ä` = `ae`, `ö` = `oe`,
 * `ü` = `ue`, `ß` = `ss`, combining marks stripped). Normalizes to NFC first so
 * decomposed NFD umlauts (e.g. `a\u0308`) match umlaut and ASCII spellings alike (L1).
 */
export function normalizeSearchText(input: string): string {
	return input
		.normalize("NFC")
		.toLowerCase()
		.replaceAll("ä", "ae")
		.replaceAll("ö", "oe")
		.replaceAll("ü", "ue")
		.replaceAll("ß", "ss")
		.normalize("NFD")
		.replace(/[\u0300-\u036f]/g, "")
		.replace(/\s+/g, " ")
		.trim();
}

/** Precompute a single normalized search haystack per CalendarDate for O(n) fast search. */
export function buildSearchHaystack(
	d: CalendarDate,
	villageLabel?: string | null,
	tagMap?: ReadonlyMap<string, Tag>,
): string {
	const parts: string[] = [d.title, d.source.name];
	if (d.place) {
		parts.push(d.place.name);
		if (d.place.address) parts.push(d.place.address);
		if (d.place.village) parts.push(d.place.village);
	}
	if (villageLabel) parts.push(villageLabel);
	if (d.organiser) parts.push(d.organiser);
	for (const fs of d.further_sources) {
		parts.push(fs.name);
	}
	if (d.tags) {
		for (const slug of d.tags) {
			parts.push(slug);
			const meta = tagMap?.get(slug);
			if (meta) {
				parts.push(meta.name.de, meta.name.en);
			}
		}
	}
	return normalizeSearchText(parts.join(" "));
}

/**
 * Precompute normalized search haystacks, Europe/Berlin end-dates, display days and
 * canonical sort order once per dataset load so interactive search stays < 10 ms.
 * Each unique event description text is normalized once regardless of series length.
 */
export function prepareDateIndex(
	dates: readonly CalendarDate[],
	todayKey: string,
	villageLabels: Readonly<Record<string, string>>,
	texts?: readonly EventText[],
	tags?: readonly Tag[],
): PreparedDate[] {
	const normalizedTexts = new Map<string, string>();
	if (texts) {
		for (let i = 0; i < texts.length; i += 1) {
			const entry = texts[i];
			if (entry.text) {
				normalizedTexts.set(entry.event, normalizeSearchText(entry.text));
			}
		}
	}
	const tagMap = tags && tags.length > 0 ? new Map(tags.map((t) => [t.slug, t])) : undefined;
	const entries: PreparedDate[] = new Array(dates.length);
	for (let i = 0; i < dates.length; i += 1) {
		const d = dates[i];
		const effectiveEndOn = getEffectiveEndOn(d);
		const displayDay = effectiveEndOn < todayKey ? null : d.starts_on < todayKey ? todayKey : d.starts_on;
		entries[i] = {
			date: d,
			titleHaystack: normalizeSearchText(d.title),
			haystack: buildSearchHaystack(d, d.place?.village ? villageLabels[d.place.village] : null, tagMap),
			textHaystack: normalizedTexts.get(d.event) ?? "",
			effectiveEndOn,
			displayDay,
			startTimeHHMM: d.starts_at ? getBerlinTimeHHMM(d.starts_at) : "",
		};
	}
	entries.sort((a, b) => {
		const aDay = a.displayDay ?? a.date.starts_on;
		const bDay = b.displayDay ?? b.date.starts_on;
		if (aDay !== bDay) return aDay < bDay ? -1 : 1;
		if (a.startTimeHHMM !== b.startTimeHHMM) {
			if (a.startTimeHHMM === "") return -1;
			if (b.startTimeHHMM === "") return 1;
			return a.startTimeHHMM < b.startTimeHHMM ? -1 : 1;
		}
		const titleCmp = deCollator.compare(a.date.title, b.date.title);
		if (titleCmp !== 0) return titleCmp;
		return a.date.event < b.date.event ? -1 : a.date.event > b.date.event ? 1 : 0;
	});
	return entries;
}

/**
 * Filter a pre-indexed, pre-sorted date array in a single linear pass without Intl allocations.
 * When a search query is active, matches words in title, metadata and description text,
 * ranking title hits strictly before non-title hits while preserving chronological order within each tier.
 */
export function filterPreparedDates(
	entries: readonly PreparedDate[],
	filters: CalendarFilters,
	todayKey: string,
	includePast = false,
): PreparedDate[] {
	const tokens = filters.q.trim() ? normalizeSearchText(filters.q).split(" ").filter(Boolean) : [];
	const selectedTags = filters.thema && filters.thema.length > 0 ? new Set(filters.thema) : null;
	let rangeStart: string | null = null;
	let rangeEnd: string | null = null;
	if (filters.zeit === "heute") {
		rangeStart = todayKey;
		rangeEnd = todayKey;
	} else if (filters.zeit === "wochenende") {
		const wk = getWeekendRange(todayKey);
		rangeStart = wk.startKey;
		rangeEnd = wk.endKey;
	} else if (filters.zeit === "monat") {
		rangeStart = todayKey;
		rangeEnd = getMonthRange(todayKey.slice(0, 7)).endKey;
	}
	const matchesSelectedTags = (d: CalendarDate): boolean => {
		if (!selectedTags) return true;
		const eventTags = d.tags;
		if (!eventTags || eventTags.length === 0) return false;
		for (let k = 0; k < eventTags.length; k += 1) {
			if (selectedTags.has(eventTags[k])) return true;
		}
		return false;
	};
	if (tokens.length === 0) {
		const out: PreparedDate[] = [];
		for (let i = 0; i < entries.length; i += 1) {
			const entry = entries[i];
			const d = entry.date;
			if (!includePast && entry.displayDay === null) continue;
			if (rangeStart && rangeEnd && (d.starts_on > rangeEnd || entry.effectiveEndOn < rangeStart)) continue;
			if (filters.ort && d.place?.village !== filters.ort) continue;
			if (filters.art && d.category !== filters.art) continue;
			if (filters.quelle && d.source.id !== filters.quelle) continue;
			if (!matchesSelectedTags(d)) continue;
			out.push(entry);
		}
		return out;
	}
	const allTitleMatches: PreparedDate[] = [];
	const someTitleMatches: PreparedDate[] = [];
	const otherMatches: PreparedDate[] = [];
	for (let i = 0; i < entries.length; i += 1) {
		const entry = entries[i];
		const d = entry.date;
		if (!includePast && entry.displayDay === null) continue;
		if (rangeStart && rangeEnd && (d.starts_on > rangeEnd || entry.effectiveEndOn < rangeStart)) continue;
		if (filters.ort && d.place?.village !== filters.ort) continue;
		if (filters.art && d.category !== filters.art) continue;
		if (filters.quelle && d.source.id !== filters.quelle) continue;
		if (!matchesSelectedTags(d)) continue;
		let matched = true;
		let titleHits = 0;
		for (let t = 0; t < tokens.length; t += 1) {
			const tok = tokens[t];
			if (entry.titleHaystack.includes(tok)) {
				titleHits += 1;
			} else if (!entry.haystack.includes(tok) && !entry.textHaystack.includes(tok)) {
				matched = false;
				break;
			}
		}
		if (!matched) continue;
		if (titleHits === tokens.length) allTitleMatches.push(entry);
		else if (titleHits > 0) someTitleMatches.push(entry);
		else otherMatches.push(entry);
	}
	if (someTitleMatches.length === 0 && otherMatches.length === 0) return allTitleMatches;
	if (allTitleMatches.length === 0 && someTitleMatches.length === 0) return otherMatches;
	return [...allTitleMatches, ...someTitleMatches, ...otherMatches];
}

/** `name`, and `name#2`, `name#3` ... for each further time the same name is asked for. */
function numbered(seen: Map<string, number>, name: string): string {
	const n = (seen.get(name) ?? 0) + 1;
	seen.set(name, n);
	return n === 1 ? name : `${name}#${n}`;
}

/**
 * Dates with a key that names the date and not its object: when the data file arrives with
 * the same dates, their cards stay on the page, and with them the keyboard focus. Two dates
 * of one event in the same slot are told apart by their order.
 */
export function keyedDates(dates: readonly CalendarDate[]): { readonly key: string; readonly date: CalendarDate }[] {
	const seen = new Map<string, number>();
	return dates.map((date) => ({
		key: numbered(seen, `${date.event}|${date.starts_on}|${date.starts_at ?? ""}`),
		date,
	}));
}

/** Group up to `limit` pre-sorted upcoming PreparedDate entries into day headings in O(limit). */
export function groupPreparedDatesLimited(
	entries: readonly PreparedDate[],
	todayKey: string,
	limit: number,
): DayGroup[] {
	const tomorrowKey = addDaysToDateKey(todayKey, 1);
	const groups: DayGroup[] = [];
	// A search sorts by hits, so a day can come more than once.
	const seenDays = new Map<string, number>();
	let currentDay = "";
	let currentDates: CalendarDate[] = [];
	let shown = 0;
	for (let i = 0; i < entries.length && shown < limit; i += 1) {
		const entry = entries[i];
		if (!entry.displayDay) continue;
		if (entry.displayDay !== currentDay) {
			if (currentDay) {
				groups.push({
					groupKey: numbered(seenDays, currentDay),
					dayKey: currentDay,
					isToday: currentDay === todayKey,
					isTomorrow: currentDay === tomorrowKey,
					dates: currentDates,
				});
			}
			currentDay = entry.displayDay;
			currentDates = [entry.date];
		} else {
			currentDates.push(entry.date);
		}
		shown += 1;
	}
	if (currentDay) {
		groups.push({
			groupKey: numbered(seenDays, currentDay),
			dayKey: currentDay,
			isToday: currentDay === todayKey,
			isTomorrow: currentDay === tomorrowKey,
			dates: currentDates,
		});
	}
	return groups;
}

/** Count upcoming dates per feed slug once per dataset load. */
export function countUpcomingByFeed(allUpcomingDates: readonly CalendarDate[]): Map<string, number> {
	const counts = new Map<string, number>();
	for (let i = 0; i < allUpcomingDates.length; i += 1) {
		const slugs = allUpcomingDates[i].feeds;
		for (let j = 0; j < slugs.length; j += 1) {
			const slug = slugs[j];
			counts.set(slug, (counts.get(slug) ?? 0) + 1);
		}
	}
	return counts;
}

export interface InitialSsrWindow {
	readonly initialDates: CalendarDate[];
	readonly initialRegularSummaries: readonly RegularEventSummary[];
	readonly moreMonths: string[];
	readonly totalUpcomingCount: number;
	readonly totalRegularEventCount: number;
	readonly remainingUpcomingCount: number;
	/** Every coming date, regular ones included. */
	readonly totalDateCount: number;
	/** Every date after the window's last day, regular ones included: what the month links lead to. */
	readonly laterDateCount: number;
	/** Whole-file upcoming counts per feed slug so SSR SubscribeBox never undercounts cut feeds (M3). */
	readonly fullFeedCounts: Readonly<Record<string, number>>;
	/** Whole-file upcoming tag slugs so SSR Thema filter matches live hydration without CLS. */
	readonly fullUpcomingTagSlugs: readonly string[];
}

/**
 * Select the initial SSR window (first `maxDays` days, cutting only at a whole
 * day boundary up to `maxItems` non-regular/exception dates so start HTML stays
 * well under 1 MB and no date is stranded in hydration props), plus summaries of
 * all regular events (so SSR shows the exact same block without layout shift)
 * and every sorted YYYY-MM month key that holds a date after the window's last
 * day, regular dates included: without script the month pages are the way to
 * each of them (F1, Req 11, 17).
 */
export function selectInitialSsrWindow(
	dates: readonly CalendarDate[],
	todayKey: string,
	maxDays = 60,
	maxItems = 60,
): InitialSsrWindow {
	const cutoff = addDaysToDateKey(todayKey, maxDays);
	const prepared = prepareDateIndex(dates, todayKey, {});
	const allGroups = groupPreparedDatesLimited(prepared, todayKey, prepared.length);
	const allUpcoming = allGroups.flatMap((g) => g.dates);
	const fullFeedCounts = Object.fromEntries(countUpcomingByFeed(allUpcoming));
	const upcomingTagSlugSet = new Set<string>();
	const regularUpcoming: CalendarDate[] = [];
	for (let i = 0; i < prepared.length; i += 1) {
		const entry = prepared[i];
		if (entry.displayDay === null) continue;
		const d = entry.date;
		if (d.tags) {
			for (const slug of d.tags) {
				upcomingTagSlugSet.add(slug);
			}
		}
		if (isRegularDate(d)) {
			regularUpcoming.push(d);
		}
	}

	const regularByEvent = groupUpcomingByEventId(regularUpcoming);
	const initialRegularSummaries = buildRegularEventSummaries(regularUpcoming, regularByEvent, todayKey);
	const activeRegularIds = new Set(initialRegularSummaries.map((s) => s.event));
	const listUpcomingPrepared: PreparedDate[] = [];
	for (let i = 0; i < prepared.length; i += 1) {
		const entry = prepared[i];
		if (entry.displayDay === null) continue;
		const d = entry.date;
		if (!isRegularDate(d) || isRegularException(d, todayKey) || !activeRegularIds.has(d.event)) {
			listUpcomingPrepared.push(entry);
		}
	}
	const listGroups = groupPreparedDatesLimited(listUpcomingPrepared, todayKey, listUpcomingPrepared.length);
	const totalUpcomingCount = listUpcomingPrepared.length;

	const initialListDates: CalendarDate[] = [];
	let lastWindowDay = cutoff;
	let previousDay = todayKey;
	for (const group of listGroups) {
		if (group.dayKey > cutoff) break;
		if (initialListDates.length > 0 && initialListDates.length + group.dates.length > maxItems) {
			lastWindowDay = previousDay;
			break;
		}
		initialListDates.push(...group.dates);
		previousDay = group.dayKey;
	}

	// Include regular dates up to the window's last day (always covering the next 7 days for
	// "Heute"/"Wochenende", then whole days up to maxItems) so those views and ?regelmaessig=1
	// stay complete before dates.json arrives or when fetches fail, while HTML stays < 1 MB.
	const includedSet = new Set<CalendarDate>(initialListDates);
	const nearCutoff = addDaysToDateKey(todayKey, 7);
	let lastRegularDay = nearCutoff;
	if (lastWindowDay > nearCutoff) lastRegularDay = lastWindowDay;
	const extraRegularPrepared: PreparedDate[] = [];
	for (let i = 0; i < prepared.length; i += 1) {
		const entry = prepared[i];
		if (entry.displayDay === null || entry.displayDay > lastRegularDay) continue;
		if (isRegularDate(entry.date) && !includedSet.has(entry.date)) {
			extraRegularPrepared.push(entry);
		}
	}
	const extraRegularGroups = groupPreparedDatesLimited(extraRegularPrepared, todayKey, extraRegularPrepared.length);
	const extraRegularDates: CalendarDate[] = [];
	for (const group of extraRegularGroups) {
		const isNear = group.dayKey <= nearCutoff;
		if (!isNear && extraRegularDates.length > 0 && extraRegularDates.length + group.dates.length > maxItems) {
			break;
		}
		extraRegularDates.push(...group.dates);
	}
	const initialDates = [...initialListDates, ...extraRegularDates];

	const remainingMonths = new Set<string>();
	let laterDateCount = 0;
	for (const group of allGroups) {
		if (group.dayKey <= lastWindowDay) continue;
		laterDateCount += group.dates.length;
		remainingMonths.add(group.dayKey.slice(0, 7));
		for (const d of group.dates) {
			const endMonth = getEffectiveEndOn(d).slice(0, 7);
			if (endMonth > group.dayKey.slice(0, 7)) {
				remainingMonths.add(endMonth);
			}
		}
	}

	return {
		initialDates,
		initialRegularSummaries,
		moreMonths: [...remainingMonths].sort(),
		totalUpcomingCount,
		totalRegularEventCount: initialRegularSummaries.length,
		remainingUpcomingCount: totalUpcomingCount - initialListDates.length,
		totalDateCount: allUpcoming.length,
		laterDateCount,
		fullFeedCounts,
		fullUpcomingTagSlugs: [...upcomingTagSlugSet],
	};
}

/**
 * Find the smallest feed that holds every date in `selectedDates`, strictly by
 * reading `d.feeds` (never by inferring a rule from category/village/source).
 */
export function findSmallestCoveringFeed(
	selectedDates: readonly CalendarDate[],
	allUpcomingDates: readonly CalendarDate[],
	feeds: readonly Feed[],
	precomputedFeedCounts?: ReadonlyMap<string, number>,
): CoveringFeedMatch | null {
	if (selectedDates.length === 0 || feeds.length === 0) return null;

	// Intersect candidate feed slugs across selectedDates with early exit.
	const candidates = new Set<string>(selectedDates[0].feeds);
	for (let i = 1; i < selectedDates.length && candidates.size > 0; i += 1) {
		const slugs = selectedDates[i].feeds;
		for (const slug of candidates) {
			if (!slugs.includes(slug)) candidates.delete(slug);
		}
	}
	if (candidates.size === 0) return null;

	const feedCounts = precomputedFeedCounts ?? countUpcomingByFeed(allUpcomingDates);
	let best: CoveringFeedMatch | null = null;
	for (const feed of feeds) {
		if (!candidates.has(feed.slug)) continue;
		const count = feedCounts.get(feed.slug) ?? feed.ahead;
		const candidate: CoveringFeedMatch = {
			feed,
			feedUpcomingCount: count,
			selectedCount: selectedDates.length,
			holdsMore: count > selectedDates.length,
		};
		if (
			!best ||
			candidate.feedUpcomingCount < best.feedUpcomingCount ||
			(candidate.feedUpcomingCount === best.feedUpcomingCount &&
				(candidate.feed.ahead < best.feed.ahead ||
					(candidate.feed.ahead === best.feed.ahead && candidate.feed.slug.localeCompare(best.feed.slug) < 0)))
		) {
			best = candidate;
		}
	}
	return best;
}

export {
	fetchValidDateList,
	googleCalendarUrl,
	isValidLiveDateList,
	outlookCalendarUrl,
	parseFilterStateFromUrl,
	safeHttpUrl,
	serializeFilterStateToUrl,
	toWebcalUrl,
	urlHost,
} from "./url-safety.ts";
export {
	addDaysToDateKey,
	addMonthsToMonthKey,
	buildMonthDayMap,
	compareDatesWithinDay,
	getBerlinDateKey,
	getBerlinTimeHHMM,
	getDisplayDay,
	getEffectiveEndOn,
	getIsoWeekday,
	getMonthGrid,
	getMonthRange,
	getWeekendRange,
	isMultiDayDate,
	LOCAL_TIME_ZONE,
	type MonthCell,
	monthHasDates,
	overlapsRange,
};
