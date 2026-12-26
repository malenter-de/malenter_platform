// Pure date, timezone (Europe/Berlin), search, filter, month-grid, covering-feed,
// URL-state and URL-safety logic for the calendar portal (Requirements 5-15, 17).
// Computes no rules about dates (no repetition, no guess of an end, no joining).

import type { CalendarDate, Feed } from "./api/types.ts";

export const BERLIN_TIME_ZONE = "Europe/Berlin";

export type TimeFilter = "all" | "heute" | "wochenende" | "monat";
export type ViewMode = "liste" | "monat";

export interface CalendarFilters {
	readonly q: string;
	readonly zeit: TimeFilter;
	readonly ort: string;
	readonly art: string;
	readonly quelle: string;
}

export interface UrlViewState extends CalendarFilters {
	readonly ansicht: ViewMode;
	readonly monat: string;
	readonly tag: string;
}

export interface DayGroup {
	readonly dayKey: string;
	readonly isToday: boolean;
	readonly isTomorrow: boolean;
	readonly dates: readonly CalendarDate[];
}

export interface MonthCell {
	readonly dateKey: string;
	readonly dayOfMonth: number;
	readonly inCurrentMonth: boolean;
}

export interface CoveringFeedMatch {
	readonly feed: Feed;
	readonly feedUpcomingCount: number;
	readonly selectedCount: number;
	readonly holdsMore: boolean;
}

const DATE_KEY_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const MONTH_KEY_RE = /^(\d{4})-(\d{2})$/;

const berlinDateFmt = new Intl.DateTimeFormat("en-CA", {
	timeZone: BERLIN_TIME_ZONE,
	year: "numeric",
	month: "2-digit",
	day: "2-digit",
});

const berlinTimeFmt = new Intl.DateTimeFormat("de-DE", {
	timeZone: BERLIN_TIME_ZONE,
	hour: "2-digit",
	minute: "2-digit",
	hourCycle: "h23",
});

const deCollator = new Intl.Collator("de");

export interface PreparedDate {
	readonly date: CalendarDate;
	readonly haystack: string;
	readonly effectiveEndOn: string;
	readonly displayDay: string | null;
	readonly startTimeHHMM: string;
}

/** Return YYYY-MM-DD in Europe/Berlin for a Date or ISO timestamp, independent of the host timezone. */
export function getBerlinDateKey(input: Date | string): string {
	if (typeof input === "string" && DATE_KEY_RE.test(input)) {
		return input;
	}
	const d = typeof input === "string" ? new Date(input) : input;
	const parts = berlinDateFmt.formatToParts(d);
	let y = "";
	let m = "";
	let day = "";
	for (const p of parts) {
		if (p.type === "year") y = p.value;
		else if (p.type === "month") m = p.value;
		else if (p.type === "day") day = p.value;
	}
	return `${y}-${m}-${day}`;
}

/** Return HH:MM (24-hour) in Europe/Berlin for an ISO date-time string. */
export function getBerlinTimeHHMM(iso: string): string {
	const d = new Date(iso);
	const parts = berlinTimeFmt.formatToParts(d);
	let h = "00";
	let m = "00";
	for (const p of parts) {
		if (p.type === "hour") h = p.value;
		else if (p.type === "minute") m = p.value;
	}
	return `${h}:${m}`;
}

function parseDateKey(dateKey: string): [number, number, number] {
	const m = DATE_KEY_RE.exec(dateKey);
	if (!m) throw new Error(`Invalid date key "${dateKey}"`);
	return [Number.parseInt(m[1], 10), Number.parseInt(m[2], 10), Number.parseInt(m[3], 10)];
}

function formatUtcDateKey(date: Date): string {
	const y = String(date.getUTCFullYear()).padStart(4, "0");
	const m = String(date.getUTCMonth() + 1).padStart(2, "0");
	const d = String(date.getUTCDate()).padStart(2, "0");
	return `${y}-${m}-${d}`;
}

/** Pure civil-calendar day offset (immune to 23h/25h DST days and year turns). */
export function addDaysToDateKey(dateKey: string, deltaDays: number): string {
	const [y, m, d] = parseDateKey(dateKey);
	return formatUtcDateKey(new Date(Date.UTC(y, m - 1, d + deltaDays)));
}

/** ISO weekday: 1 = Monday .. 7 = Sunday. */
export function getIsoWeekday(dateKey: string): number {
	const [y, m, d] = parseDateKey(dateKey);
	const jsDay = new Date(Date.UTC(y, m - 1, d)).getUTCDay();
	return jsDay === 0 ? 7 : jsDay;
}

/**
 * Return the current/upcoming weekend range (Saturday..Sunday, or Sunday alone
 * when today is Sunday) in Europe/Berlin.
 */
export function getWeekendRange(todayKey: string): { startKey: string; endKey: string } {
	const wd = getIsoWeekday(todayKey);
	if (wd === 7) {
		return { startKey: todayKey, endKey: todayKey };
	}
	const satOffset = 6 - wd;
	return {
		startKey: addDaysToDateKey(todayKey, satOffset),
		endKey: addDaysToDateKey(todayKey, satOffset + 1),
	};
}

/** Return first and last YYYY-MM-DD of a YYYY-MM calendar month. */
export function getMonthRange(monthKey: string): { startKey: string; endKey: string; daysInMonth: number } {
	const m = MONTH_KEY_RE.exec(monthKey);
	if (!m) throw new Error(`Invalid month key "${monthKey}"`);
	const year = Number.parseInt(m[1], 10);
	const month = Number.parseInt(m[2], 10);
	const lastDate = new Date(Date.UTC(year, month, 0));
	const daysInMonth = lastDate.getUTCDate();
	return {
		startKey: `${m[1]}-${m[2]}-01`,
		endKey: formatUtcDateKey(lastDate),
		daysInMonth,
	};
}

/** Shift a YYYY-MM month key by `deltaMonths` (positive or negative). */
export function addMonthsToMonthKey(monthKey: string, deltaMonths: number): string {
	const m = MONTH_KEY_RE.exec(monthKey);
	if (!m) throw new Error(`Invalid month key "${monthKey}"`);
	const year = Number.parseInt(m[1], 10);
	const month = Number.parseInt(m[2], 10);
	const shifted = new Date(Date.UTC(year, month - 1 + deltaMonths, 1));
	const y = String(shifted.getUTCFullYear()).padStart(4, "0");
	const mo = String(shifted.getUTCMonth() + 1).padStart(2, "0");
	return `${y}-${mo}`;
}

/** Build a Monday-first calendar table grid (4-6 weeks x 7 days) for `monthKey`. */
export function getMonthGrid(monthKey: string): MonthCell[][] {
	const { startKey, daysInMonth } = getMonthRange(monthKey);
	const firstWeekday = getIsoWeekday(startKey); // 1=Mon .. 7=Sun
	const leadingDays = firstWeekday - 1;
	const totalCells = Math.ceil((leadingDays + daysInMonth) / 7) * 7;
	const gridStart = addDaysToDateKey(startKey, -leadingDays);
	const weeks: MonthCell[][] = [];
	for (let i = 0; i < totalCells; i += 7) {
		const row: MonthCell[] = [];
		for (let j = 0; j < 7; j += 1) {
			const dateKey = addDaysToDateKey(gridStart, i + j);
			row.push({
				dateKey,
				dayOfMonth: Number.parseInt(dateKey.slice(8, 10), 10),
				inCurrentMonth: dateKey.startsWith(`${monthKey}-`),
			});
		}
		weeks.push(row);
	}
	return weeks;
}

/** Place every date (including every day spanned by a multi-day date) into its visible month-grid cells (L5). */
export function buildMonthDayMap(
	dates: readonly CalendarDate[],
	weeks: readonly (readonly MonthCell[])[],
): Map<string, CalendarDate[]> {
	const map = new Map<string, CalendarDate[]>();
	if (weeks.length === 0) return map;
	const gridStart = weeks[0][0].dateKey;
	const lastWeek = weeks[weeks.length - 1];
	const gridEnd = lastWeek[lastWeek.length - 1].dateKey;
	for (const d of dates) {
		const endOn = getEffectiveEndOn(d);
		if (d.starts_on > gridEnd || endOn < gridStart) continue;
		const start = d.starts_on.localeCompare(gridStart) < 0 ? gridStart : d.starts_on;
		const stop = endOn.localeCompare(gridEnd) > 0 ? gridEnd : endOn;
		for (const row of weeks) {
			for (const cell of row) {
				if (cell.dateKey >= start && cell.dateKey <= stop) {
					const list = map.get(cell.dateKey);
					if (list) list.push(d);
					else map.set(cell.dateKey, [d]);
				}
			}
		}
	}
	for (const list of map.values()) {
		list.sort(compareDatesWithinDay);
	}
	return map;
}

/** True when at least one date overlaps the calendar month `monthKey`. */
export function monthHasDates(dates: readonly CalendarDate[], monthKey: string): boolean {
	const { startKey, endKey } = getMonthRange(monthKey);
	for (const d of dates) {
		if (d.starts_on <= endKey && getEffectiveEndOn(d) >= startKey) return true;
	}
	return false;
}

/**
 * Last local day of a date from explicit contract fields only (never guesses an end).
 * An `ends_at` right at midnight (`00:00` Europe/Berlin) ends the preceding day rather
 * than spilling into a second day (F12).
 */
export function getEffectiveEndOn(d: CalendarDate): string {
	if (d.ends_on && d.ends_on >= d.starts_on) {
		return d.ends_on;
	}
	if (d.ends_at) {
		let endBerlin = getBerlinDateKey(d.ends_at);
		if (endBerlin > d.starts_on && getBerlinTimeHHMM(d.ends_at) === "00:00") {
			endBerlin = addDaysToDateKey(endBerlin, -1);
		}
		if (endBerlin >= d.starts_on) return endBerlin;
	}
	return d.starts_on;
}

/** True when a date spans more than one local calendar day. */
export function isMultiDayDate(d: CalendarDate): boolean {
	return getEffectiveEndOn(d) > d.starts_on;
}

/**
 * The single day under which a date appears in the day list:
 * - null if the date has already ended (past days are omitted),
 * - todayKey if a multi-day date has already begun,
 * - otherwise its starts_on day.
 */
export function getDisplayDay(d: CalendarDate, todayKey: string): string | null {
	const endOn = getEffectiveEndOn(d);
	if (endOn < todayKey) return null;
	if (d.starts_on < todayKey) return todayKey;
	return d.starts_on;
}

/** True when date `d` overlaps the closed day range `[startKey, endKey]`. */
export function overlapsRange(d: CalendarDate, startKey: string, endKey: string): boolean {
	return d.starts_on <= endKey && getEffectiveEndOn(d) >= startKey;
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
export function buildSearchHaystack(d: CalendarDate, villageLabel?: string | null): string {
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
	return normalizeSearchText(parts.join(" "));
}

/** Sort comparator for dates within the same day: untimed ("ohne Uhrzeit") first, then ascending time, then title. */
export function compareDatesWithinDay(a: CalendarDate, b: CalendarDate): number {
	const aTime = a.starts_at ? getBerlinTimeHHMM(a.starts_at) : "";
	const bTime = b.starts_at ? getBerlinTimeHHMM(b.starts_at) : "";
	if (aTime !== bTime) {
		if (aTime === "") return -1;
		if (bTime === "") return 1;
		return aTime < bTime ? -1 : 1;
	}
	const titleCmp = deCollator.compare(a.title, b.title);
	if (titleCmp !== 0) return titleCmp;
	return a.event < b.event ? -1 : a.event > b.event ? 1 : 0;
}

/**
 * Precompute normalized search haystacks, Berlin end-dates, display days and
 * canonical sort order once per dataset load so interactive search stays < 10 ms.
 */
export function prepareDateIndex(
	dates: readonly CalendarDate[],
	todayKey: string,
	villageLabels: Readonly<Record<string, string>>,
): PreparedDate[] {
	const entries: PreparedDate[] = new Array(dates.length);
	for (let i = 0; i < dates.length; i += 1) {
		const d = dates[i];
		const effectiveEndOn = getEffectiveEndOn(d);
		const displayDay = effectiveEndOn < todayKey ? null : d.starts_on < todayKey ? todayKey : d.starts_on;
		entries[i] = {
			date: d,
			haystack: buildSearchHaystack(d, d.place?.village ? villageLabels[d.place.village] : null),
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

/** Filter a pre-indexed, pre-sorted date array in a single linear pass without Intl allocations. */
export function filterPreparedDates(
	entries: readonly PreparedDate[],
	filters: CalendarFilters,
	todayKey: string,
	includePast = false,
): PreparedDate[] {
	const tokens = filters.q.trim() ? normalizeSearchText(filters.q).split(" ").filter(Boolean) : [];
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
	const out: PreparedDate[] = [];
	for (let i = 0; i < entries.length; i += 1) {
		const entry = entries[i];
		const d = entry.date;
		if (!includePast && entry.displayDay === null) continue;
		if (rangeStart && rangeEnd && (d.starts_on > rangeEnd || entry.effectiveEndOn < rangeStart)) continue;
		if (filters.ort && d.place?.village !== filters.ort) continue;
		if (filters.art && d.category !== filters.art) continue;
		if (filters.quelle && d.source.id !== filters.quelle) continue;
		if (tokens.length > 0) {
			let matched = true;
			for (let t = 0; t < tokens.length; t += 1) {
				if (!entry.haystack.includes(tokens[t])) {
					matched = false;
					break;
				}
			}
			if (!matched) continue;
		}
		out.push(entry);
	}
	return out;
}

/** Group up to `limit` pre-sorted upcoming PreparedDate entries into day headings in O(limit). */
export function groupPreparedDatesLimited(
	entries: readonly PreparedDate[],
	todayKey: string,
	limit: number,
): DayGroup[] {
	const tomorrowKey = addDaysToDateKey(todayKey, 1);
	const groups: DayGroup[] = [];
	let currentDay = "";
	let currentDates: CalendarDate[] = [];
	let shown = 0;
	for (let i = 0; i < entries.length && shown < limit; i += 1) {
		const entry = entries[i];
		if (!entry.displayDay) continue;
		if (entry.displayDay !== currentDay) {
			if (currentDay) {
				groups.push({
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
	readonly moreMonths: string[];
	readonly totalUpcomingCount: number;
	readonly remainingUpcomingCount: number;
	/** Whole-file upcoming counts per feed slug so SSR SubscribeBox never undercounts cut feeds (M3). */
	readonly fullFeedCounts: Readonly<Record<string, number>>;
}

/**
 * Select the initial SSR window (first `maxDays` days, cutting only at a whole
 * day boundary up to `maxItems` dates so start HTML stays well under 1 MB and
 * no date is stranded in hydration props) plus every sorted YYYY-MM month key
 * that still has upcoming dates not included in `initialDates` (F1, Req 17).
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
	const totalUpcomingCount = allUpcoming.length;
	const fullFeedCounts = Object.fromEntries(countUpcomingByFeed(allUpcoming));

	const initialDates: CalendarDate[] = [];
	let includedGroupCount = 0;
	for (const group of allGroups) {
		if (group.dayKey > cutoff) break;
		if (initialDates.length > 0 && initialDates.length + group.dates.length > maxItems) break;
		initialDates.push(...group.dates);
		includedGroupCount += 1;
	}

	const remainingMonths = new Set<string>();
	for (let i = includedGroupCount; i < allGroups.length; i += 1) {
		const group = allGroups[i];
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
		moreMonths: [...remainingMonths].sort(),
		totalUpcomingCount,
		remainingUpcomingCount: totalUpcomingCount - initialDates.length,
		fullFeedCounts,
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
