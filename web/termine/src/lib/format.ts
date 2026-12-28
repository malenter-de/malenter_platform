// Pure formatting helpers for Europe/Berlin dates, labels, changes and schema.org/Event JSON-LD.

import type { Locale } from "../shared/locales.ts";
import { localeInfo } from "../shared/locales.ts";
import type { CalendarDate, Change, EventText, Feed, Source, Tag } from "./api/types.ts";
import {
	addDaysToDateKey,
	BERLIN_TIME_ZONE,
	getBerlinDateKey,
	getBerlinTimeHHMM,
	getEffectiveEndOn,
	isMultiDayDate,
	safeHttpUrl,
} from "./calendar-logic.ts";

function utcNoonFromDateKey(dateKey: string): Date {
	const [y, m, d] = dateKey.split("-").map((v) => Number.parseInt(v, 10));
	return new Date(Date.UTC(y, m - 1, d, 12, 0, 0));
}

const fmtCache = new Map<string, Intl.DateTimeFormat>();

function getCachedFormatter(key: string, intlLocale: string, options: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
	let fmt = fmtCache.get(key);
	if (!fmt) {
		fmt = new Intl.DateTimeFormat(intlLocale, options);
		fmtCache.set(key, fmt);
	}
	return fmt;
}

/** Format a YYYY-MM-DD day key as a heading ("Freitag, 15. Mai" or with year if different). */
export function formatDayHeading(dateKey: string, locale: Locale, referenceYear?: number): string {
	const date = utcNoonFromDateKey(dateKey);
	const year = Number.parseInt(dateKey.slice(0, 4), 10);
	const showYear = referenceYear !== undefined && year !== referenceYear;
	const fmt = getCachedFormatter(`dayHeading:${locale}:${showYear ? 1 : 0}`, localeInfo[locale].intlLocale, {
		timeZone: "UTC",
		weekday: "long",
		day: "numeric",
		month: "long",
		...(showYear ? { year: "numeric" } : {}),
	});
	return fmt.format(date);
}

/** Format a YYYY-MM-DD day key compactly ("Mo., 18. Mai" / "Mon, 18 May", plus year if needed). */
export function formatShortDay(dateKey: string, locale: Locale, referenceYear?: number): string {
	const date = utcNoonFromDateKey(dateKey);
	const year = Number.parseInt(dateKey.slice(0, 4), 10);
	const showYear = referenceYear !== undefined && year !== referenceYear;
	const fmt = getCachedFormatter(`shortDay:${locale}:${showYear ? 1 : 0}`, localeInfo[locale].intlLocale, {
		timeZone: "UTC",
		weekday: "short",
		day: "numeric",
		month: "short",
		...(showYear ? { year: "numeric" } : {}),
	});
	return fmt.format(date);
}

/** Format a YYYY-MM-DD day key with full year ("15. Mai 2026" / "15 May 2026"). */
export function formatFullDate(dateKey: string, locale: Locale): string {
	const date = utcNoonFromDateKey(dateKey);
	return getCachedFormatter(`fullDate:${locale}`, localeInfo[locale].intlLocale, {
		timeZone: "UTC",
		day: "numeric",
		month: "long",
		year: "numeric",
	}).format(date);
}

/** Format a YYYY-MM month key as "Mai 2026" / "May 2026". */
export function formatMonthHeading(monthKey: string, locale: Locale): string {
	const [y, m] = monthKey.split("-").map((v) => Number.parseInt(v, 10));
	const date = new Date(Date.UTC(y, m - 1, 15, 12, 0, 0));
	return getCachedFormatter(`monthHeading:${locale}`, localeInfo[locale].intlLocale, {
		timeZone: "UTC",
		month: "long",
		year: "numeric",
	}).format(date);
}

/** Format an ISO date-time timestamp in Europe/Berlin ("15. Mai 2026, 10:00 Uhr" / "15 May 2026, 10:00"). */
export function formatDateTimeBerlin(iso: string, locale: Locale): string {
	const d = new Date(iso);
	if (Number.isNaN(d.getTime())) return iso;
	const datePart = formatFullDate(getBerlinDateKey(d), locale);
	const timePart = getBerlinTimeHHMM(iso);
	return locale === "de" ? `${datePart}, ${timePart} Uhr` : `${datePart}, ${timePart}`;
}

/** Format the time label of a date ("18:00", "18:00–20:00", or "ohne Uhrzeit" / "no time given"). */
export function formatDateTimeRange(d: CalendarDate, locale: Locale): string {
	if (!d.starts_at) {
		return locale === "de" ? "ohne Uhrzeit" : "no time given";
	}
	const startTime = getBerlinTimeHHMM(d.starts_at);
	if (d.ends_at) {
		const endBerlin = getBerlinDateKey(d.ends_at);
		const endTime = getBerlinTimeHHMM(d.ends_at);
		const sameDay = endBerlin === d.starts_on;
		const endsAtMidnight = endTime === "00:00" && endBerlin === addDaysToDateKey(d.starts_on, 1);
		if ((sameDay || endsAtMidnight) && endTime !== startTime) {
			return `${startTime}–${endTime}`;
		}
	}
	return startTime;
}

/** Format the multi-day end phrase ("bis Mo., 18. Mai" / "until Mon, 18 May"), or null for single-day dates. */
export function formatMultiDayUntil(d: CalendarDate, locale: Locale, referenceYear?: number): string | null {
	if (!isMultiDayDate(d)) return null;
	const endOn = getEffectiveEndOn(d);
	const endLabel = formatShortDay(endOn, locale, referenceYear);
	return locale === "de" ? `bis ${endLabel}` : `until ${endLabel}`;
}

const KNOWN_CATEGORY_LABELS: Readonly<Record<string, Record<Locale, string>>> = {
	rathaus: { de: "Rathaus und Politik", en: "Council and politics" },
	kreistag: { de: "Kreistag", en: "District council" },
	veranstaltungen: { de: "Veranstaltungen", en: "Events" },
	kirche: { de: "Kirche", en: "Church" },
	vereine: { de: "Vereine", en: "Clubs and associations" },
	parteien: { de: "Parteien und Wählergruppen", en: "Parties and voter groups" },
	kultur: { de: "Kultur", en: "Culture" },
	sport: { de: "Sport", en: "Sport" },
};

/** Resolve a readable category label from topic feeds or known slugs, falling back to title-cased slug. */
export function formatCategoryLabel(slug: string, locale: Locale, feeds?: readonly Feed[]): string {
	const fromFeed = feeds?.find((f) => f.group === "topic" && f.slug === slug);
	if (fromFeed) return fromFeed.title[locale];
	const known = KNOWN_CATEGORY_LABELS[slug];
	if (known) return known[locale];
	return slug
		.split("-")
		.filter(Boolean)
		.map((part) => part.charAt(0).toUpperCase() + part.slice(1))
		.join(" ");
}

/** Build a lookup map of tag slug -> Tag metadata from `DateList.tags`. */
export function buildTagMap(tags?: readonly Tag[]): ReadonlyMap<string, Tag> {
	const map = new Map<string, Tag>();
	if (!tags) return map;
	for (const tag of tags) {
		map.set(tag.slug, tag);
	}
	return map;
}

/** Format a tag slug using `DateList.tags` metadata or a clean title-cased fallback. */
export function formatTagLabel(slug: string, locale: Locale, tagMap?: ReadonlyMap<string, Tag>): string {
	const entry = tagMap?.get(slug);
	if (entry) return entry.name[locale];
	return slug
		.split("-")
		.filter(Boolean)
		.map((part) => part.charAt(0).toUpperCase() + part.slice(1))
		.join(" ");
}

/** Build the filtered list URL for one tag slug in the active locale. */
export function tagFilterRoute(locale: Locale, slug: string): string {
	const base = locale === "de" ? "/" : "/en/";
	return `${base}?thema=${encodeURIComponent(slug)}`;
}

/** Build a lookup map of village slug -> display name from village feeds. */
export function buildVillageLabelMap(feeds: readonly Feed[], locale: Locale): Record<string, string> {
	const map: Record<string, string> = {};
	for (const feed of feeds) {
		if (feed.group === "village") {
			map[feed.slug] = feed.title[locale];
		}
	}
	return map;
}

/** Format a village slug using village feed titles or a clean fallback. */
export function formatVillageLabel(
	slug: string | null | undefined,
	villageLabels: Readonly<Record<string, string>>,
): string {
	if (!slug) return "";
	if (villageLabels[slug]) return villageLabels[slug];
	return slug
		.split("-")
		.filter(Boolean)
		.map((part) => part.charAt(0).toUpperCase() + part.slice(1))
		.join(" ");
}

export interface FormattedChangeItem {
	readonly field: "date" | "time" | "place";
	readonly label: string;
	readonly oldValue: string;
	readonly newValue: string;
}

const FIELD_LABELS: Readonly<Record<string, Record<Locale, string>>> = {
	title: { de: "Titel", en: "title" },
	starts_on: { de: "Datum", en: "date" },
	starts_at: { de: "Uhrzeit", en: "start time" },
	ends_at: { de: "Endzeit", en: "end time" },
	ends_on: { de: "Enddatum", en: "end date" },
	place: { de: "Ort", en: "place" },
	organiser: { de: "Veranstaltende", en: "organiser" },
	category: { de: "Art", en: "category" },
	tags: { de: "Themen", en: "topics" },
	status: { de: "Status", en: "status" },
};

/** Localize contract field names listed in `CalendarDate.corrected`. */
export function formatCorrectedFields(fields: readonly string[], locale: Locale): string {
	return fields.map((f) => FIELD_LABELS[f]?.[locale] ?? f).join(", ");
}

/** Build structured old-vs-new change items so UI renders old value struck through AND named in words. */
export function describeChange(d: CalendarDate, change: Change, locale: Locale): FormattedChangeItem[] {
	const items: FormattedChangeItem[] = [];
	if (change.starts_on && change.starts_on !== d.starts_on) {
		items.push({
			field: "date",
			label: locale === "de" ? "Datum" : "Date",
			oldValue: formatFullDate(change.starts_on, locale),
			newValue: formatFullDate(d.starts_on, locale),
		});
	}
	if (change.starts_at) {
		const oldTime = getBerlinTimeHHMM(change.starts_at);
		const newTime = d.starts_at ? getBerlinTimeHHMM(d.starts_at) : locale === "de" ? "ohne Uhrzeit" : "no time given";
		if (oldTime !== newTime) {
			items.push({
				field: "time",
				label: locale === "de" ? "Uhrzeit" : "Time",
				oldValue: locale === "de" ? `${oldTime} Uhr` : oldTime,
				newValue: d.starts_at && locale === "de" ? `${newTime} Uhr` : newTime,
			});
		}
	}
	if (change.place) {
		const newPlace = d.place?.name ?? (locale === "de" ? "ohne Ortsangabe" : "no place given");
		if (change.place !== newPlace) {
			items.push({
				field: "place",
				label: locale === "de" ? "Ort" : "Place",
				oldValue: change.place,
				newValue: newPlace,
			});
		}
	}
	return items;
}

/** Build schema.org/Event JSON-LD for an event detail page. */
export function buildEventJsonLd(
	occurrences: readonly CalendarDate[],
	canonicalUrl: string,
	source: Source | undefined,
	eventText?: EventText | null,
): Record<string, unknown> {
	const primary = occurrences[0];
	const statusMap: Record<CalendarDate["status"], string> = {
		confirmed: "https://schema.org/EventScheduled",
		tentative: "https://schema.org/EventScheduled",
		cancelled: "https://schema.org/EventCancelled",
		withdrawn: "https://schema.org/EventCancelled",
	};

	const toSingleEvent = (d: CalendarDate): Record<string, unknown> => {
		const obj: Record<string, unknown> = {
			"@type": "Event",
			name: d.title,
			startDate: d.starts_at ?? d.starts_on,
			eventStatus: statusMap[d.status],
			eventAttendanceMode: "https://schema.org/OfflineEventAttendanceMode",
			url: canonicalUrl,
		};
		if (d.ends_at) obj.endDate = d.ends_at;
		else if (d.ends_on) obj.endDate = d.ends_on;
		const descParts = [d.summary, eventText?.text].filter((v): v is string => Boolean(v?.trim()));
		if (descParts.length > 0) obj.description = descParts.join("\n\n");
		if (d.place) {
			obj.location = {
				"@type": "Place",
				name: d.place.name,
				...(d.place.address ? { address: d.place.address } : {}),
			};
		}
		if (d.organiser) {
			obj.organizer = { "@type": "Organization", name: d.organiser };
		}
		const safeSrc = safeHttpUrl(d.source.url) ?? safeHttpUrl(source?.homepage);
		if (safeSrc) obj.sameAs = safeSrc;
		return obj;
	};

	const root = toSingleEvent(primary);
	return {
		"@context": "https://schema.org",
		...root,
		...(occurrences.length > 1 ? { subEvent: occurrences.slice(1).map(toSingleEvent) } : {}),
	};
}

/** Return localized weekday headers, Monday first (short + full accessible name). */
export function getWeekdayHeaders(locale: Locale): { short: string; full: string }[] {
	// 2026-05-11 is a Monday.
	const shortFmt = new Intl.DateTimeFormat(localeInfo[locale].intlLocale, {
		timeZone: BERLIN_TIME_ZONE,
		weekday: "short",
	});
	const longFmt = new Intl.DateTimeFormat(localeInfo[locale].intlLocale, {
		timeZone: BERLIN_TIME_ZONE,
		weekday: "long",
	});
	const out: { short: string; full: string }[] = [];
	for (let i = 0; i < 7; i += 1) {
		const d = new Date(Date.UTC(2026, 4, 11 + i, 12, 0, 0));
		out.push({
			short: shortFmt.format(d).replace(/\.$/, ""),
			full: longFmt.format(d),
		});
	}
	return out;
}
