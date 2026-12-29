// Pure Europe/Berlin date-key, civil-calendar range and month-grid helpers
// for the calendar portal. Re-exported from calendar-logic.ts.

import type { CalendarDate } from "./api/types.ts";

export const BERLIN_TIME_ZONE = "Europe/Berlin";

export interface MonthCell {
	readonly dateKey: string;
	readonly dayOfMonth: number;
	readonly inCurrentMonth: boolean;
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

export const deCollator = new Intl.Collator("de");

// Every typed letter sorts and prints the same times again, and Intl is slow at it. The
// caches grow only by the times the data file holds.
const dateKeyOfIso = new Map<string, string>();
const timeOfIso = new Map<string, string>();

/** Return YYYY-MM-DD in Europe/Berlin for a Date or ISO timestamp, independent of the host timezone. */
export function getBerlinDateKey(input: Date | string): string {
	if (typeof input === "string" && DATE_KEY_RE.test(input)) {
		return input;
	}
	const known = typeof input === "string" ? dateKeyOfIso.get(input) : undefined;
	if (known !== undefined) return known;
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
	const key = `${y}-${m}-${day}`;
	if (typeof input === "string") dateKeyOfIso.set(input, key);
	return key;
}

/** Return HH:MM (24-hour) in Europe/Berlin for an ISO date-time string. */
export function getBerlinTimeHHMM(iso: string): string {
	const known = timeOfIso.get(iso);
	if (known !== undefined) return known;
	const d = new Date(iso);
	const parts = berlinTimeFmt.formatToParts(d);
	let h = "00";
	let m = "00";
	for (const p of parts) {
		if (p.type === "hour") h = p.value;
		else if (p.type === "minute") m = p.value;
	}
	const time = `${h}:${m}`;
	timeOfIso.set(iso, time);
	return time;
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
		list.sort((a, b) => {
			const aReg = a.regular === true ? 1 : 0;
			const bReg = b.regular === true ? 1 : 0;
			if (aReg !== bReg) return aReg - bReg;
			return compareDatesWithinDay(a, b);
		});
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
