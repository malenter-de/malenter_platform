// URL safety (strict http:/https: only), calendar subscription links,
// URL query-state serialization and live DateList runtime guard.

import type { DateList } from "./api/types.ts";
import type { TimeFilter, UrlViewState, ViewMode } from "./calendar-logic.ts";

const DATE_KEY_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const MONTH_KEY_RE = /^(\d{4})-(\d{2})$/;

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
