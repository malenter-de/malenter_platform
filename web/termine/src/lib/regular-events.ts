// Pure helpers for separating regular calendar events from the day list,
// promoting 14-day exceptions, compacting Heute/Wochenende lines, ordering
// month views, and formatting singular/plural hit counts.

import type { Locale } from "../shared/locales.ts";
import type { CalendarDate } from "./api/types.ts";
import { addDaysToDateKey, compareDatesWithinDay, deCollator, getEffectiveEndOn } from "./date-keys.ts";
import { formatRegularRhythm } from "./regular-rhythm.ts";

export const REGULAR_EXCEPTION_DAYS = 14;

export interface RegularEventSummary {
	readonly event: string;
	readonly title: string;
	readonly place: CalendarDate["place"];
	readonly source: CalendarDate["source"];
	readonly tags: readonly string[];
	readonly nextDate: CalendarDate;
	readonly nextThreeDates: readonly CalendarDate[];
	readonly rhythm: Readonly<Record<Locale, string>>;
}

/** True when a date belongs to a regular event. */
export function isRegularDate(d: CalendarDate): boolean {
	return d.regular === true;
}

/**
 * Requirement 6: a regular event's date within the next 14 days that is
 * cancelled, withdrawn or moved stands in the list as a card of its own, too.
 */
export function isRegularException(d: CalendarDate, todayKey: string): boolean {
	if (!isRegularDate(d)) return false;
	if (getEffectiveEndOn(d) < todayKey) return false;
	const isExceptionKind = d.status === "cancelled" || d.status === "withdrawn" || d.change !== null;
	if (!isExceptionKind) return false;
	const cutoff = addDaysToDateKey(todayKey, REGULAR_EXCEPTION_DAYS);
	if (d.starts_on <= cutoff) return true;
	const oldDay = d.change?.starts_on ?? null;
	return oldDay !== null && oldDay >= todayKey && oldDay <= cutoff;
}

/**
 * Order dates within a day for month grids and month archive pages (Requirement 8):
 * non-regular dates first, regular dates after them, each group sorted by time then title.
 */
export function orderMonthDayDates(dates: readonly CalendarDate[]): CalendarDate[] {
	return [...dates].sort((a, b) => {
		const aReg = isRegularDate(a) ? 1 : 0;
		const bReg = isRegularDate(b) ? 1 : 0;
		if (aReg !== bReg) return aReg - bReg;
		return compareDatesWithinDay(a, b);
	});
}

/**
 * Split one day's dates for "Heute" and "Wochenende" (Requirements 6 & 7):
 * full cards for non-regular dates and 14-day regular exceptions, compact lines
 * after them for normal regular dates.
 */
export function splitDayForCompactView(
	dates: readonly CalendarDate[],
	todayKey: string,
): { cards: CalendarDate[]; compactRegular: CalendarDate[] } {
	const cards: CalendarDate[] = [];
	const compactRegular: CalendarDate[] = [];
	for (let i = 0; i < dates.length; i += 1) {
		const d = dates[i];
		if (!isRegularDate(d) || isRegularException(d, todayKey)) {
			cards.push(d);
		} else {
			compactRegular.push(d);
		}
	}
	return { cards, compactRegular };
}

/** Count full cards and distinct compact regular events for Heute/Wochenende hit counts. */
export function countCompactViewItems(
	dates: readonly CalendarDate[],
	todayKey: string,
): { cards: number; regularEvents: number } {
	let cards = 0;
	const ids = new Set<string>();
	for (let i = 0; i < dates.length; i += 1) {
		const d = dates[i];
		if (!isRegularDate(d) || isRegularException(d, todayKey)) {
			cards += 1;
		} else {
			ids.add(d.event);
		}
	}
	return { cards, regularEvents: ids.size };
}

/** Group upcoming dates by event id in a single linear pass. */
export function groupUpcomingByEventId(dates: readonly CalendarDate[]): Map<string, CalendarDate[]> {
	const map = new Map<string, CalendarDate[]>();
	for (let i = 0; i < dates.length; i += 1) {
		const d = dates[i];
		if (!isRegularDate(d)) continue;
		let list = map.get(d.event);
		if (!list) {
			list = [];
			map.set(d.event, list);
		}
		list.push(d);
	}
	return map;
}

type RhythmTexts = RegularEventSummary["rhythm"];
const rhythmCache = new WeakMap<readonly CalendarDate[], { readonly todayKey: string; readonly texts: RhythmTexts }>();

/**
 * The rhythm of an event in both languages, worked out once per list of its dates: it does
 * not depend on search or filters, and reading Europe/Berlin times for every date at every typed
 * letter is what a slow device feels.
 */
function rhythmTexts(eventDates: readonly CalendarDate[], todayKey: string): RhythmTexts {
	const known = rhythmCache.get(eventDates);
	if (known?.todayKey === todayKey) return known.texts;
	const texts = {
		de: formatRegularRhythm(eventDates, todayKey, "de"),
		en: formatRegularRhythm(eventDates, todayKey, "en"),
	};
	rhythmCache.set(eventDates, { todayKey, texts });
	return texts;
}

/**
 * Collapse filtered regular dates into one sorted summary per regular event
 * (Requirements 4, 5, 9, 17). Sorted by next date, then title.
 */
export function buildRegularEventSummaries(
	filteredRegularDates: readonly CalendarDate[],
	allRegularByEvent: ReadonlyMap<string, readonly CalendarDate[]>,
	todayKey: string,
): RegularEventSummary[] {
	if (filteredRegularDates.length === 0) return [];
	const grouped = new Map<string, CalendarDate[]>();
	for (let i = 0; i < filteredRegularDates.length; i += 1) {
		const d = filteredRegularDates[i];
		let list = grouped.get(d.event);
		if (!list) {
			list = [];
			grouped.set(d.event, list);
		}
		list.push(d);
	}

	const summaries: RegularEventSummary[] = [];
	for (const [eventId, matched] of grouped) {
		const activeMatched = matched.filter((d) => d.status !== "cancelled" && d.status !== "withdrawn");
		if (activeMatched.length === 0) continue;
		const nextDate = activeMatched[0];
		const nextThreeDates: CalendarDate[] = [];
		const seenDays = new Set<string>();
		for (let i = 0; i < activeMatched.length && nextThreeDates.length < 3; i += 1) {
			const cand = activeMatched[i];
			if (!seenDays.has(cand.starts_on)) {
				seenDays.add(cand.starts_on);
				nextThreeDates.push(cand);
			}
		}
		const rhythmDates = allRegularByEvent.get(eventId) ?? activeMatched;
		summaries.push({
			event: eventId,
			title: nextDate.title,
			place: nextDate.place,
			source: nextDate.source,
			tags: nextDate.tags ?? [],
			nextDate,
			nextThreeDates,
			rhythm: rhythmTexts(rhythmDates, todayKey),
		});
	}

	summaries.sort((a, b) => {
		if (a.nextDate.starts_on !== b.nextDate.starts_on) {
			return a.nextDate.starts_on < b.nextDate.starts_on ? -1 : 1;
		}
		const titleCmp = deCollator.compare(a.title, b.title);
		if (titleCmp !== 0) return titleCmp;
		return a.event < b.event ? -1 : a.event > b.event ? 1 : 0;
	});
	return summaries;
}

export interface HitCountOptions {
	readonly locale: Locale;
	readonly otherCount: number;
	readonly regularEventCount: number;
	readonly windowed?: { readonly shown: number; readonly total: number } | null;
}

export interface HitCountParts {
	readonly main: string;
	/** "und 3 regelmäßige Angebote"; empty where `main` says it all. */
	readonly rest: string;
}

/**
 * Format the list hit count with exact singular/plural forms in DE and EN (Requirement 10):
 * e.g. "99 Termine und 3 regelmäßige Angebote" / "1 Termin und 1 regelmäßiges Angebot".
 */
export function formatRegularHitCount(opts: HitCountOptions): string {
	const { main, rest } = regularHitCountParts(opts);
	return rest ? `${main} ${rest}` : main;
}

/**
 * The hit count in two parts, so that a narrow screen can give each its own line: the
 * length of the first part changes when the data file arrives, and wrapping would move
 * the list below.
 */
export function regularHitCountParts(opts: HitCountOptions): HitCountParts {
	const { locale, otherCount, regularEventCount, windowed = null } = opts;
	const conjunction = locale === "de" ? "und" : "and";
	const numLocale = locale === "de" ? "de-DE" : "en-GB";

	const regularPart =
		regularEventCount <= 0
			? ""
			: locale === "de"
				? regularEventCount === 1
					? "1 regelmäßiges Angebot"
					: `${regularEventCount.toLocaleString(numLocale)} regelmäßige Angebote`
				: regularEventCount === 1
					? "1 regular event"
					: `${regularEventCount.toLocaleString(numLocale)} regular events`;

	if (windowed) {
		const shownStr = windowed.shown.toLocaleString(numLocale);
		const totalStr = windowed.total.toLocaleString(numLocale);
		const base = locale === "de" ? `${shownStr} von ${totalStr} Terminen` : `${shownStr} of ${totalStr} dates`;
		return { main: base, rest: regularPart && `${conjunction} ${regularPart}` };
	}

	const otherPart =
		otherCount === 1
			? locale === "de"
				? "1 Termin"
				: "1 date"
			: locale === "de"
				? `${otherCount.toLocaleString(numLocale)} Termine`
				: `${otherCount.toLocaleString(numLocale)} dates`;
	if (regularEventCount <= 0) {
		return { main: otherCount === 0 ? (locale === "de" ? "Keine Termine" : "No dates") : otherPart, rest: "" };
	}
	if (otherCount === 0) return { main: regularPart, rest: "" };
	return { main: otherPart, rest: `${conjunction} ${regularPart}` };
}
