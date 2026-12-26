// RFC 5545 iCalendar (.ics) generator for fixed coming election dates.
// Pure string formatting: zero arithmetic, deterministic for a given release
// (DTSTAMP comes from release.released_at), CRLF line endings, RFC 5545 text
// escaping, and UTF-8 75-octet line folding without splitting code points.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { ComingList } from "./api/client.ts";
import { urlHost } from "./portal-config.ts";
import { isArchiveHost } from "./source-links.ts";

const CRLF = "\r\n";
const MAX_LINE_OCTETS = 75;
const UTF8 = new TextEncoder();

/** Escape TEXT values according to RFC 5545 section 3.3.11. */
export function escapeIcsText(value: string): string {
	return value
		.replaceAll("\\", "\\\\")
		.replaceAll("\r\n", "\\n")
		.replaceAll("\r", "\\n")
		.replaceAll("\n", "\\n")
		.replaceAll(";", "\\;")
		.replaceAll(",", "\\,");
}

/**
 * Fold a single logical iCalendar content line so every physical line is at
 * most 75 UTF-8 octets (RFC 5545 section 3.1), never splitting a code point.
 */
export function foldIcsLine(line: string): string {
	const segments: string[] = [];
	let chars: string[] = [];
	let octets: number[] = [];

	for (const ch of line) {
		const encoded = UTF8.encode(ch);
		const candidate = [...octets, ...encoded];
		if (candidate.length > MAX_LINE_OCTETS && chars.length > 0) {
			segments.push(chars.join(""));
			chars = [" ", ch];
			octets = [0x20, ...encoded];
		} else {
			chars.push(ch);
			octets = candidate;
		}
	}

	segments.push(chars.join(""));
	return segments.join(CRLF);
}

/** Format an ISO 8601 date (`YYYY-MM-DD`) as RFC 5545 DATE (`YYYYMMDD`). */
export function isoDateToIcsDate(isoDate: string): string {
	if (!/^\d{4}-\d{2}-\d{2}$/.test(isoDate)) {
		throw new Error(`Invalid ISO date for iCalendar: "${isoDate}".`);
	}
	return isoDate.replaceAll("-", "");
}

/** Format an ISO 8601 date-time (`release.released_at`) as UTC `DTSTAMP`. */
export function releaseTimestampToDtStamp(releasedAt: string): string {
	const parsed = new Date(releasedAt);
	if (Number.isNaN(parsed.getTime())) {
		throw new Error(`Invalid release timestamp for iCalendar DTSTAMP: "${releasedAt}".`);
	}
	return parsed
		.toISOString()
		.replace(/\.\d{3}Z$/, "Z")
		.replaceAll("-", "")
		.replaceAll(":", "");
}

/** Build a stable UID from election kind, fixed date, portal host, and optional same-day ordinal. */
export function buildEventUid(kind: string, fixedDate: string, host: string, ordinal = 1): string {
	return ordinal > 1 ? `${kind}-${fixedDate}-${ordinal}@${host}` : `${kind}-${fixedDate}@${host}`;
}

export interface BuildComingIcsOptions {
	readonly coming: ComingList;
	readonly locale: Locale;
	readonly siteOrigin: string;
	readonly datesPagePath: string;
}

/**
 * Build a complete RFC 5545 VCALENDAR string for `coming`.
 * Only entries with `certainty === "fixed"` and a non-null `from` date become
 * all-day VEVENTs; when none are fixed, emits a valid empty VCALENDAR.
 */
export function buildComingIcs({ coming, locale, siteOrigin, datesPagePath }: BuildComingIcsOptions): string {
	const t = copy[locale].dates;
	const host = urlHost(siteOrigin);
	const datesPageUrl = new URL(datesPagePath, siteOrigin).href;
	const dtStamp = releaseTimestampToDtStamp(coming.release.released_at);
	const calName = fill(t.icsCalendarName, { municipality: coming.area.name });
	const langTag = locale.toUpperCase();

	const lines: string[] = [
		"BEGIN:VCALENDAR",
		"VERSION:2.0",
		`PRODID:-//${host}//Wahlen//${langTag}`,
		"CALSCALE:GREGORIAN",
		"METHOD:PUBLISH",
		`NAME:${escapeIcsText(calName)}`,
		`X-WR-CALNAME:${escapeIcsText(calName)}`,
	];

	let hasEvent = false;
	const seenUidKeys = new Map<string, number[]>();
	for (const entry of coming.coming) {
		if (entry.certainty !== "fixed" || entry.from === null) continue;
		hasEvent = true;

		const uidKey = `${entry.kind}|${entry.from}`;
		const occurrences = seenUidKeys.get(uidKey) ?? [];
		occurrences.push(0);
		seenUidKeys.set(uidKey, occurrences);

		const sourceTemplate = isArchiveHost(entry.source_url) ? t.icsDescArchivedSource : t.icsDescSource;
		const descriptionParts = [
			fill(t.icsDescMunicipality, { municipality: coming.area.name }),
			fill(t.icsDescPage, { url: datesPageUrl }),
			fill(sourceTemplate, { url: entry.source_url }),
		];
		if (entry.note !== null) {
			descriptionParts.push(entry.note[locale]);
		}

		lines.push(
			"BEGIN:VEVENT",
			`UID:${buildEventUid(entry.kind, entry.from, host, occurrences.length)}`,
			`DTSTAMP:${dtStamp}`,
			`DTSTART;VALUE=DATE:${isoDateToIcsDate(entry.from)}`,
			"DURATION:P1D",
			"TRANSP:TRANSPARENT",
			`SUMMARY:${escapeIcsText(entry.title[locale])}`,
			`LOCATION:${escapeIcsText(coming.area.name)}`,
			`URL:${datesPageUrl}`,
			`DESCRIPTION:${escapeIcsText(descriptionParts.join("\n"))}`,
			"END:VEVENT",
		);
	}

	// RFC 5545 section 3.6 requires at least one component inside VCALENDAR.
	// When no election day is fixed yet, include a minimal Etc/UTC VTIMEZONE so
	// strict parsers accept the calendar while it still carries zero VEVENTs.
	if (!hasEvent) {
		lines.push(
			"BEGIN:VTIMEZONE",
			"TZID:Etc/UTC",
			"BEGIN:STANDARD",
			"DTSTART:19700101T000000",
			"TZOFFSETFROM:+0000",
			"TZOFFSETTO:+0000",
			"TZNAME:UTC",
			"END:STANDARD",
			"END:VTIMEZONE",
		);
	}

	lines.push("END:VCALENDAR");
	return `${lines.map(foldIcsLine).join(CRLF)}${CRLF}`;
}
