// Single registry of all calendar portal pages (Requirement 4).
// German and English address, title, description and view come from one entry;
// src/pages/[...slug].astro renders every locale from this list so no page
// file exists twice.

import type { Locale } from "../shared/locales.ts";

export type StaticPageKey = "home" | "subscribe" | "sources";
export type PageView = "home" | "subscribe" | "sources" | "event" | "month" | "redirect";

export interface StaticPageEntry {
	readonly key: StaticPageKey;
	readonly view: Exclude<PageView, "event" | "month">;
	readonly paths: Readonly<Record<Locale, string>>;
	readonly titles: Readonly<Record<Locale, string>>;
	readonly descriptions: Readonly<Record<Locale, string>>;
	readonly navLabel: Readonly<Record<Locale, string>>;
}

/** One list of static pages: German and English address, title, description and view in one entry. */
export const PAGES: readonly StaticPageEntry[] = [
	{
		key: "home",
		view: "home",
		paths: { de: "/", en: "/en/" },
		titles: { de: "", en: "" },
		descriptions: {
			de: "Alle kommenden Termine in {municipality} und seinen Ortsteilen – nach Tag, durchsuchbar, als Monatsansicht und zum Abonnieren.",
			en: "All upcoming dates in {municipality} and its villages — by day, searchable, as a month grid and ready to subscribe to.",
		},
		navLabel: { de: "Termine", en: "Dates" },
	},
	{
		key: "subscribe",
		view: "subscribe",
		paths: { de: "/abonnieren/", en: "/en/subscribe/" },
		titles: { de: "Kalender abonnieren", en: "Subscribe to calendars" },
		descriptions: {
			de: "iCalendar- und RSS-Adressen für Apple, Google, Outlook und jede Kalender-App.",
			en: "iCalendar and RSS addresses for Apple, Google, Outlook and every calendar app.",
		},
		navLabel: { de: "Abonnieren", en: "Subscribe" },
	},
	{
		key: "sources",
		view: "sources",
		paths: { de: "/quellen/", en: "/en/sources/" },
		titles: { de: "Quellen", en: "Sources" },
		descriptions: {
			de: "Welche Veranstalterinnen, Veranstalter und Stellen Termine liefern, unter welchen Bedingungen und wann jede Quelle zuletzt gelesen wurde.",
			en: "Which organisers and bodies provide dates, under which terms, and when each source was last read.",
		},
		navLabel: { de: "Quellen", en: "Sources" },
	},
] as const;

export const PAGE_BY_KEY: Readonly<Record<StaticPageKey, StaticPageEntry>> = Object.fromEntries(
	PAGES.map((entry) => [entry.key, entry]),
) as Record<StaticPageKey, StaticPageEntry>;

/** Convert a leading/trailing-slash path into Astro's [...slug] param (undefined for "/"). */
export function pathToSlugParam(pathname: string): string | undefined {
	const trimmed = pathname.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? undefined : trimmed;
}

/** Route for a single event page in the given locale. */
export function eventRoute(locale: Locale, eventId: string): string {
	return locale === "de" ? `/termin/${eventId}/` : `/en/event/${eventId}/`;
}

/** Per-locale alternates for a single event page. */
export function eventAlternates(eventId: string): Record<Locale, string> {
	return {
		de: eventRoute("de", eventId),
		en: eventRoute("en", eventId),
	};
}

/** Route for the `.ics` download of one event. */
export function eventIcsRoute(eventId: string): string {
	return `/termin/${eventId}.ics`;
}

/** Route for a static month continuation page (no-script access beyond the first 60 days). */
export function monthArchiveRoute(locale: Locale, monthKey: string): string {
	return locale === "de" ? `/monat/${monthKey}/` : `/en/month/${monthKey}/`;
}

/** Per-locale alternates for a static month archive page. */
export function monthArchiveAlternates(monthKey: string): Record<Locale, string> {
	return {
		de: monthArchiveRoute("de", monthKey),
		en: monthArchiveRoute("en", monthKey),
	};
}
