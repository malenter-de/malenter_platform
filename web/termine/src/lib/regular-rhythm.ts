// Pure bilingual rhythm formatting for regular calendar events (Requirement 5).
// Derives human-readable rhythm phrases strictly from coming dates in Europe/Berlin.

import type { Locale } from "../shared/locales.ts";
import type { CalendarDate } from "./api/types.ts";
import { addDaysToDateKey, getBerlinDateKey, getBerlinTimeHHMM, getIsoWeekday } from "./date-keys.ts";

const FAR_AHEAD_DAYS = 14;

const DE_WEEKDAYS: Readonly<Record<number, string>> = {
	1: "montags",
	2: "dienstags",
	3: "mittwochs",
	4: "donnerstags",
	5: "freitags",
	6: "samstags",
	7: "sonntags",
};

const EN_WEEKDAYS: Readonly<Record<number, string>> = {
	1: "Mondays",
	2: "Tuesdays",
	3: "Wednesdays",
	4: "Thursdays",
	5: "Fridays",
	6: "Saturdays",
	7: "Sundays",
};

const DE_MONTHS: readonly string[] = [
	"Januar",
	"Februar",
	"März",
	"April",
	"Mai",
	"Juni",
	"Juli",
	"August",
	"September",
	"Oktober",
	"November",
	"Dezember",
];

const EN_MONTHS: readonly string[] = [
	"January",
	"February",
	"March",
	"April",
	"May",
	"June",
	"July",
	"August",
	"September",
	"October",
	"November",
	"December",
];

const EN_SHORT_MONTHS: readonly string[] = [
	"Jan",
	"Feb",
	"Mar",
	"Apr",
	"May",
	"Jun",
	"Jul",
	"Aug",
	"Sep",
	"Oct",
	"Nov",
	"Dec",
];

function parseDateParts(dateKey: string): [number, number, number] {
	const [y, m, d] = dateKey.split("-").map((v) => Number.parseInt(v, 10));
	return [y, m, d];
}

function parseHHMM(hhmm: string): [number, number] {
	const [h, m] = hhmm.split(":").map((v) => Number.parseInt(v, 10));
	return [h, m];
}

function formatDePoint(hhmm: string): string {
	const [h, m] = parseHHMM(hhmm);
	return m === 0 ? String(h) : `${h}:${String(m).padStart(2, "0")}`;
}

function to12Hour(hhmm: string): { text: string; period: "am" | "pm" } {
	const [h, m] = parseHHMM(hhmm);
	const period: "am" | "pm" = h < 12 ? "am" : "pm";
	const h12 = h % 12 === 0 ? 12 : h % 12;
	const text = m === 0 ? String(h12) : `${h12}:${String(m).padStart(2, "0")}`;
	return { text, period };
}

function formatTimeSignature(sig: string, locale: Locale): string {
	if (!sig) return "";
	const [start, end] = sig.split("-");
	if (locale === "de") {
		if (end) return `${formatDePoint(start)}–${formatDePoint(end)} Uhr`;
		return `${formatDePoint(start)} Uhr`;
	}
	const s = to12Hour(start);
	if (!end) return `${s.text} ${s.period}`;
	const e = to12Hour(end);
	if (s.period === e.period) {
		return `${s.text}–${e.text} ${e.period}`;
	}
	return `${s.text} ${s.period}–${e.text} ${e.period}`;
}

function extractTimeSignature(d: CalendarDate): string {
	if (!d.starts_at) return "";
	const start = getBerlinTimeHHMM(d.starts_at);
	if (d.ends_at) {
		const endDay = getBerlinDateKey(d.ends_at);
		const end = getBerlinTimeHHMM(d.ends_at);
		const sameDay = endDay === d.starts_on;
		const endsAtMidnight = end === "00:00" && endDay === addDaysToDateKey(d.starts_on, 1);
		if ((sameDay || endsAtMidnight) && end !== start) {
			return `${start}-${end}`;
		}
	}
	return start;
}

function joinList(items: readonly string[], locale: Locale): string {
	if (items.length === 0) return "";
	if (items.length === 1) return items[0];
	const conj = locale === "de" ? " und " : " and ";
	if (items.length === 2) return `${items[0]}${conj}${items[1]}`;
	return `${items.slice(0, -1).join(", ")}${conj}${items[items.length - 1]}`;
}

function formatWeekdayPhrase(weekdays: readonly number[], locale: Locale): string {
	const names = locale === "de" ? DE_WEEKDAYS : EN_WEEKDAYS;
	if (weekdays.length === 7) {
		return locale === "de" ? "täglich" : "daily";
	}
	if (weekdays.length === 6) {
		const present = new Set(weekdays);
		for (let wd = 1; wd <= 7; wd += 1) {
			if (!present.has(wd)) {
				return locale === "de" ? `täglich außer ${names[wd]}` : `daily except ${names[wd]}`;
			}
		}
	}
	if (
		weekdays.length === 5 &&
		weekdays[0] === 1 &&
		weekdays[1] === 2 &&
		weekdays[2] === 3 &&
		weekdays[3] === 4 &&
		weekdays[4] === 5
	) {
		return locale === "de" ? "montags bis freitags" : "Mondays to Fridays";
	}
	return joinList(
		weekdays.map((wd) => names[wd]),
		locale,
	);
}

/** Format a YYYY-MM-DD day compactly for "nächster: 31.12." / "next: 31 Dec". */
export function formatNextShortDate(dateKey: string, locale: Locale): string {
	const [_y, m, d] = parseDateParts(dateKey);
	if (locale === "de") {
		return `${String(d).padStart(2, "0")}.${String(m).padStart(2, "0")}.`;
	}
	return `${d} ${EN_SHORT_MONTHS[m - 1] ?? ""}`;
}

/** Format the far-ahead prefix ("ab 27. März" / "from 27 March", adding year only when different). */
export function formatFromDate(dateKey: string, todayKey: string, locale: Locale): string {
	const [y, m, d] = parseDateParts(dateKey);
	const [todayYear] = parseDateParts(todayKey);
	const yearSuffix = y !== todayYear ? ` ${y}` : "";
	if (locale === "de") {
		return `ab ${d}. ${DE_MONTHS[m - 1] ?? ""}${yearSuffix}`;
	}
	return `from ${d} ${EN_MONTHS[m - 1] ?? ""}${yearSuffix}`;
}

/**
 * Format a regular event's rhythm in words strictly from its coming dates.
 *
 * Examples (DE / EN):
 * - "donnerstags 8–12 Uhr" / "Thursdays 8 am–12 pm"
 * - "mittwochs und samstags 14:30–15:30 Uhr" / "Wednesdays and Saturdays 2:30–3:30 pm"
 * - "mittwochs 14:30 Uhr, samstags 11 Uhr" / "Wednesdays 2:30 pm, Saturdays 11 am"
 * - times varying within a weekday: weekdays alone
 * - 5+ weekdays: "täglich außer montags", "montags bis freitags", "täglich", else the weekdays
 * - next date > 14 days ahead: appends ", ab 27. März" / ", from 27 March"
 */
export function formatRegularRhythm(upcomingDates: readonly CalendarDate[], todayKey: string, locale: Locale): string {
	if (upcomingDates.length === 0) return "";
	const active = upcomingDates.filter((d) => d.status !== "cancelled" && d.status !== "withdrawn");
	const source = active.length > 0 ? active : upcomingDates;

	const timesByWeekday = new Map<number, Set<string>>();
	let earliestDay = source[0].starts_on;
	for (let i = 0; i < source.length; i += 1) {
		const d = source[i];
		if (d.starts_on < earliestDay) earliestDay = d.starts_on;
		const wd = getIsoWeekday(d.starts_on);
		let set = timesByWeekday.get(wd);
		if (!set) {
			set = new Set<string>();
			timesByWeekday.set(wd, set);
		}
		set.add(extractTimeSignature(d));
	}

	const weekdays = [...timesByWeekday.keys()].sort((a, b) => a - b);
	const weekdayPhrase = formatWeekdayPhrase(weekdays, locale);

	let anyVariesWithinDay = false;
	const singleTimeByDay = new Map<number, string>();
	const distinctTimes = new Set<string>();
	for (const wd of weekdays) {
		const set = timesByWeekday.get(wd);
		if (set?.size !== 1) {
			anyVariesWithinDay = true;
			break;
		}
		const only = [...set][0];
		singleTimeByDay.set(wd, only);
		distinctTimes.add(only);
	}

	let base: string;
	if (anyVariesWithinDay) {
		base = weekdayPhrase;
	} else if (distinctTimes.size === 1) {
		const onlyTime = [...distinctTimes][0];
		const formattedTime = formatTimeSignature(onlyTime, locale);
		base = formattedTime ? `${weekdayPhrase} ${formattedTime}` : weekdayPhrase;
	} else if (weekdays.length >= 5) {
		base = weekdayPhrase;
	} else {
		// Group weekdays that share the same time signature while preserving weekday order.
		const groups: { weekdays: number[]; sig: string }[] = [];
		const bySig = new Map<string, { weekdays: number[]; sig: string }>();
		for (const wd of weekdays) {
			const sig = singleTimeByDay.get(wd) ?? "";
			let grp = bySig.get(sig);
			if (!grp) {
				grp = { weekdays: [], sig };
				bySig.set(sig, grp);
				groups.push(grp);
			}
			grp.weekdays.push(wd);
		}
		base = groups
			.map((grp) => {
				const wdText = formatWeekdayPhrase(grp.weekdays, locale);
				const timeText = formatTimeSignature(grp.sig, locale);
				return timeText ? `${wdText} ${timeText}` : wdText;
			})
			.join(", ");
	}

	const cutoff14 = addDaysToDateKey(todayKey, FAR_AHEAD_DAYS);
	if (earliestDay > cutoff14) {
		return `${base}, ${formatFromDate(earliestDay, todayKey, locale)}`;
	}
	return base;
}
