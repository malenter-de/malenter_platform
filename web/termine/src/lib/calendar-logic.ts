// Pure date, timezone (Europe/Berlin), search, filter, month-grid, covering-feed,
// URL-state and URL-safety logic for the calendar portal (Requirements 5-15, 17).
// Computes no rules about dates (no repetition, no guess of an end, no joining).

import type { CalendarDate, DateList, Feed } from "./api/types.ts";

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

/** Return today's and tomorrow's YYYY-MM-DD keys in Europe/Berlin. */
export function getTodayAndTomorrow(now: Date | string): { todayKey: string; tomorrowKey: string } {
	const todayKey = getBerlinDateKey(now);
	return { todayKey, tomorrowKey: addDaysToDateKey(todayKey, 1) };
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

/**
 * Build a Monday-first calendar table grid (4-6 weeks x 7 days) for `monthKey`.
 */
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

/**
 * Last local day of a date from explicit contract fields only (never guesses an end).
 */
export function getEffectiveEndOn(d: CalendarDate): string {
	if (d.ends_on && d.ends_on >= d.starts_on) {
		return d.ends_on;
	}
	if (d.ends_at) {
		const endBerlin = getBerlinDateKey(d.ends_at);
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

/** True when date `d` takes place on `dayKey` (including every day of a multi-day event). */
export function occursOnDay(d: CalendarDate, dayKey: string): boolean {
	return d.starts_on <= dayKey && getEffectiveEndOn(d) >= dayKey;
}

/** True when date `d` overlaps the closed day range `[startKey, endKey]`. */
export function overlapsRange(d: CalendarDate, startKey: string, endKey: string): boolean {
	return d.starts_on <= endKey && getEffectiveEndOn(d) >= startKey;
}

/**
 * Case-insensitive and umlaut-equivalent normalization (`ä` = `ae`, `ö` = `oe`,
 * `ü` = `ue`, `ß` = `ss`, combining marks stripped).
 */
export function normalizeSearchText(input: string): string {
	return input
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
		return aTime.localeCompare(bTime);
	}
	const titleCmp = a.title.localeCompare(b.title, "de");
	if (titleCmp !== 0) return titleCmp;
	return a.event.localeCompare(b.event);
}

/** Filter upcoming dates according to search text, time window, village, category and source. */
export function filterDates(
	dates: readonly CalendarDate[],
	filters: CalendarFilters,
	todayKey: string,
	options: {
		includePast?: boolean;
		haystacks?: ReadonlyMap<CalendarDate, string>;
		villageLabels?: Readonly<Record<string, string>>;
	} = {},
): CalendarDate[] {
	const tokens = normalizeSearchText(filters.q).split(" ").filter(Boolean);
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
		const monthRange = getMonthRange(todayKey.slice(0, 7));
		rangeStart = todayKey;
		rangeEnd = monthRange.endKey;
	}

	const out: CalendarDate[] = [];
	for (const d of dates) {
		if (!options.includePast && getEffectiveEndOn(d) < todayKey) continue;
		if (rangeStart && rangeEnd && !overlapsRange(d, rangeStart, rangeEnd)) continue;
		if (filters.ort && d.place?.village !== filters.ort) continue;
		if (filters.art && d.category !== filters.art) continue;
		if (filters.quelle && d.source.id !== filters.quelle) continue;
		if (tokens.length > 0) {
			const hay =
				options.haystacks?.get(d) ??
				buildSearchHaystack(d, d.place?.village ? options.villageLabels?.[d.place.village] : null);
			let matched = true;
			for (const tok of tokens) {
				if (!hay.includes(tok)) {
					matched = false;
					break;
				}
			}
			if (!matched) continue;
		}
		out.push(d);
	}
	return out;
}

/** Group upcoming dates into sorted day headings, soonest first (multi-day stands once). */
export function groupDatesByDay(dates: readonly CalendarDate[], todayKey: string): DayGroup[] {
	const tomorrowKey = addDaysToDateKey(todayKey, 1);
	const buckets = new Map<string, CalendarDate[]>();
	for (const d of dates) {
		const displayDay = getDisplayDay(d, todayKey);
		if (!displayDay) continue;
		const list = buckets.get(displayDay);
		if (list) list.push(d);
		else buckets.set(displayDay, [d]);
	}
	return [...buckets.entries()]
		.sort(([a], [b]) => a.localeCompare(b))
		.map(([dayKey, items]) => ({
			dayKey,
			isToday: dayKey === todayKey,
			isTomorrow: dayKey === tomorrowKey,
			dates: [...items].sort(compareDatesWithinDay),
		}));
}

/** Return sorted unique YYYY-MM month keys that contain upcoming dates strictly after `cutoffDayKey`. */
export function getFutureMonthKeysAfter(dates: readonly CalendarDate[], cutoffDayKey: string): string[] {
	const months = new Set<string>();
	for (const d of dates) {
		const endOn = getEffectiveEndOn(d);
		if (endOn <= cutoffDayKey) continue;
		const display = d.starts_on <= cutoffDayKey ? addDaysToDateKey(cutoffDayKey, 1) : d.starts_on;
		months.add(display.slice(0, 7));
	}
	return [...months].sort();
}

/**
 * Select the initial SSR window (first `maxDays` days, capped at `maxItems` dates
 * so start HTML stays well under 1 MB) and the sorted later month keys that get
 * static `/monat/<YYYY-MM>/` pages for no-script navigation.
 */
export function selectInitialSsrWindow(
	dates: readonly CalendarDate[],
	todayKey: string,
	maxDays = 60,
	maxItems = 200,
): { initialDates: CalendarDate[]; moreMonths: string[] } {
	const cutoff = addDaysToDateKey(todayKey, maxDays);
	const withinWindow = dates.filter((d) => {
		const day = getDisplayDay(d, todayKey);
		return day !== null && day <= cutoff;
	});
	const initialDates = withinWindow.slice(0, maxItems);
	const lastIncludedDay =
		withinWindow.length > maxItems && initialDates.length > 0
			? (getDisplayDay(initialDates[initialDates.length - 1], todayKey) ?? cutoff)
			: cutoff;
	return {
		initialDates,
		moreMonths: getFutureMonthKeysAfter(dates, lastIncludedDay),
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
): CoveringFeedMatch | null {
	if (selectedDates.length === 0 || feeds.length === 0) return null;

	const feedCounts = new Map<string, number>();
	for (const d of allUpcomingDates) {
		for (const slug of d.feeds) {
			feedCounts.set(slug, (feedCounts.get(slug) ?? 0) + 1);
		}
	}

	let best: CoveringFeedMatch | null = null;
	for (const feed of feeds) {
		let coversAll = true;
		for (const d of selectedDates) {
			if (!d.feeds.includes(feed.slug)) {
				coversAll = false;
				break;
			}
		}
		if (!coversAll) continue;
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

/** Allow strictly http:// or https:// URLs; return null for any other scheme or malformed URL. */
export function safeHttpUrl(raw: string | null | undefined): string | null {
	if (!raw) return null;
	const trimmed = raw.trim();
	if (!trimmed) return null;
	try {
		const parsed = new URL(trimmed);
		if (parsed.protocol === "http:" || parsed.protocol === "https:") {
			return parsed.href;
		}
		return null;
	} catch {
		return null;
	}
}

/** Derive a `webcal://` URL from a validated `http:`/`https:` ICS URL. */
export function toWebcalUrl(icsUrl: string): string | null {
	const safe = safeHttpUrl(icsUrl);
	if (!safe) return null;
	return safe.replace(/^https?:\/\//i, "webcal://");
}

/** Build a Google Calendar subscription link for an ICS feed URL. */
export function googleCalendarUrl(icsUrl: string): string | null {
	const webcal = toWebcalUrl(icsUrl);
	if (!webcal) return null;
	return `https://calendar.google.com/calendar/r?cid=${encodeURIComponent(webcal)}`;
}

/** Build an Outlook Web subscription link for an ICS feed URL. */
export function outlookCalendarUrl(icsUrl: string, title: string): string | null {
	const safe = safeHttpUrl(icsUrl);
	if (!safe) return null;
	return `https://outlook.live.com/calendar/0/addfromweb?url=${encodeURIComponent(safe)}&name=${encodeURIComponent(title)}`;
}

/** Extract hostname from a URL for visible host disclosure, never throwing. */
export function urlHost(url: string): string {
	try {
		return new URL(url).hostname || url;
	} catch {
		return url;
	}
}

/** Parse filter and view parameters from a URL query string. */
export function parseFilterStateFromUrl(search: string, defaultMonth: string): UrlViewState {
	const params = new URLSearchParams(search);
	const rawZeit = (params.get("zeit") ?? "").trim().toLowerCase();
	const zeit: TimeFilter = rawZeit === "heute" || rawZeit === "wochenende" || rawZeit === "monat" ? rawZeit : "all";
	const rawAnsicht = (params.get("ansicht") ?? params.get("view") ?? "").trim().toLowerCase();
	const ansicht: ViewMode = rawAnsicht === "monat" || rawAnsicht === "month" ? "monat" : "liste";
	const rawMonat = (params.get("monat") ?? "").trim();
	const monat = MONTH_KEY_RE.test(rawMonat) ? rawMonat : defaultMonth;
	const rawTag = (params.get("tag") ?? "").trim();
	const tag = DATE_KEY_RE.test(rawTag) ? rawTag : "";

	return {
		q: params.get("q") ?? "",
		zeit,
		ort: (params.get("ort") ?? "").trim(),
		art: (params.get("art") ?? "").trim(),
		quelle: (params.get("quelle") ?? "").trim(),
		ansicht,
		monat,
		tag,
	};
}

/** Serialize non-default filter and view state back into a URL query string (`""` or `"?..."`). */
export function serializeFilterStateToUrl(state: UrlViewState, defaultMonth: string): string {
	const params = new URLSearchParams();
	if (state.ansicht === "monat") params.set("ansicht", "monat");
	if (state.ansicht === "monat" && state.monat && state.monat !== defaultMonth) {
		params.set("monat", state.monat);
	}
	if (state.ansicht === "monat" && state.tag) params.set("tag", state.tag);
	if (state.q.trim()) params.set("q", state.q.trim());
	if (state.ansicht === "liste" && state.zeit !== "all") params.set("zeit", state.zeit);
	if (state.ort) params.set("ort", state.ort);
	if (state.art) params.set("art", state.art);
	if (state.quelle) params.set("quelle", state.quelle);
	const qs = params.toString();
	return qs ? `?${qs}` : "";
}

/** Runtime shape check for live-fetched `/api/v1/dates.json` so corrupt responses fall back cleanly. */
export function isValidLiveDateList(raw: unknown): raw is DateList {
	if (typeof raw !== "object" || raw === null) return false;
	const rec = raw as Record<string, unknown>;
	if (typeof rec.written_at !== "string" || typeof rec.licence !== "string" || !Array.isArray(rec.dates)) {
		return false;
	}
	for (const item of rec.dates) {
		if (typeof item !== "object" || item === null) return false;
		const d = item as Record<string, unknown>;
		if (
			typeof d.event !== "string" ||
			typeof d.title !== "string" ||
			typeof d.starts_on !== "string" ||
			!DATE_KEY_RE.test(d.starts_on) ||
			!Array.isArray(d.feeds) ||
			typeof d.source !== "object" ||
			d.source === null
		) {
			return false;
		}
	}
	return true;
}
