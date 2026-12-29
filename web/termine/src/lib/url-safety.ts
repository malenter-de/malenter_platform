// URL safety (strict http:/https: only), calendar subscription links,
// URL query-state serialization and full live DateList runtime guard (F3).

import type { DateList } from "./api/types.ts";
import type { TimeFilter, UrlViewState, ViewMode } from "./calendar-logic.ts";

const DATE_KEY_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const MONTH_KEY_RE = /^(\d{4})-(0[1-9]|1[0-2])$/;
const VALID_STATUSES = new Set(["confirmed", "tentative", "cancelled", "withdrawn"]);

function isValidDateKey(value: unknown): value is string {
	if (typeof value !== "string") return false;
	const m = DATE_KEY_RE.exec(value);
	if (!m) return false;
	const y = Number.parseInt(m[1], 10);
	const mo = Number.parseInt(m[2], 10);
	const d = Number.parseInt(m[3], 10);
	if (mo < 1 || mo > 12 || d < 1 || d > 31) return false;
	const probe = new Date(Date.UTC(y, mo - 1, d));
	return probe.getUTCFullYear() === y && probe.getUTCMonth() === mo - 1 && probe.getUTCDate() === d;
}

function isValidMonthKey(value: unknown): value is string {
	return typeof value === "string" && MONTH_KEY_RE.test(value);
}

function isValidDateTime(value: unknown): value is string {
	if (typeof value !== "string" || value.trim() === "") return false;
	return !Number.isNaN(Date.parse(value));
}

function isString(value: unknown): value is string {
	return typeof value === "string";
}

function isNullableString(value: unknown): value is string | null {
	return value === null || typeof value === "string";
}

function isStringArray(value: unknown): value is string[] {
	if (!Array.isArray(value)) return false;
	for (let i = 0; i < value.length; i += 1) {
		if (typeof value[i] !== "string") return false;
	}
	return true;
}

function isValidText(value: unknown): boolean {
	if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
	const rec = value as Record<string, unknown>;
	return isString(rec.de) && isString(rec.en);
}

function isValidTag(value: unknown): boolean {
	if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
	const rec = value as Record<string, unknown>;
	return isString(rec.slug) && rec.slug.trim() !== "" && isValidText(rec.name);
}

function isValidSourceRef(value: unknown): boolean {
	if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
	const rec = value as Record<string, unknown>;
	return isString(rec.id) && isString(rec.name) && isString(rec.url);
}

function isValidPlace(value: unknown): boolean {
	if (value === null) return true;
	if (typeof value !== "object" || Array.isArray(value)) return false;
	const rec = value as Record<string, unknown>;
	return (
		isString(rec.name) &&
		isNullableString(rec.address) &&
		isNullableString(rec.village) &&
		typeof rec.outside === "boolean" &&
		(rec.lat === undefined || rec.lat === null || typeof rec.lat === "number") &&
		(rec.lon === undefined || rec.lon === null || typeof rec.lon === "number")
	);
}

function isValidChange(value: unknown): boolean {
	if (value === null) return true;
	if (typeof value !== "object" || Array.isArray(value)) return false;
	const rec = value as Record<string, unknown>;
	return (
		isValidDateTime(rec.at) &&
		(rec.starts_on === null || isValidDateKey(rec.starts_on)) &&
		(rec.starts_at === null || isValidDateTime(rec.starts_at)) &&
		isNullableString(rec.place)
	);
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
	const monat = isValidMonthKey(rawMonat) ? rawMonat : defaultMonth;
	const rawTag = (params.get("tag") ?? "").trim();
	const tag = isValidDateKey(rawTag) ? rawTag : "";
	const rawThema = params
		.getAll("thema")
		.flatMap((v) => v.split(","))
		.map((v) => v.trim())
		.filter(Boolean);
	const thema = [...new Set(rawThema)];
	const rawReg = (params.get("regelmaessig") ?? params.get("regular") ?? "").trim().toLowerCase();
	const regelmaessig = rawReg === "1" || rawReg === "true";

	return {
		q: params.get("q") ?? "",
		zeit,
		ort: (params.get("ort") ?? "").trim(),
		art: (params.get("art") ?? "").trim(),
		quelle: (params.get("quelle") ?? "").trim(),
		thema,
		ansicht,
		monat,
		tag,
		regelmaessig,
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
	const cleanThema = [...new Set((state.thema ?? []).map((v) => v.trim()).filter(Boolean))];
	if (cleanThema.length > 0) params.set("thema", cleanThema.join(","));
	if (state.regelmaessig) params.set("regelmaessig", "1");
	const qs = params.toString();
	return qs ? `?${qs}` : "";
}

/**
 * Full runtime guard for live-fetched `/api/v1/dates.json` (F3): checks every
 * field the portal reads for every date, refusing the whole file on any defect.
 */
export function isValidLiveDateList(raw: unknown): raw is DateList {
	if (typeof raw !== "object" || raw === null || Array.isArray(raw)) return false;
	const rec = raw as Record<string, unknown>;
	if (!isValidDateTime(rec.written_at) || !isString(rec.licence) || !Array.isArray(rec.dates)) {
		return false;
	}
	if (rec.redirects !== undefined) {
		if (!Array.isArray(rec.redirects)) return false;
		for (let i = 0; i < rec.redirects.length; i += 1) {
			const entry = rec.redirects[i];
			if (typeof entry !== "object" || entry === null || Array.isArray(entry)) return false;
			const r = entry as Record<string, unknown>;
			if (!isString(r.from) || !isString(r.to)) return false;
		}
	}
	if (rec.texts !== undefined) {
		if (!Array.isArray(rec.texts)) return false;
		for (let i = 0; i < rec.texts.length; i += 1) {
			const entry = rec.texts[i];
			if (typeof entry !== "object" || entry === null || Array.isArray(entry)) return false;
			const t = entry as Record<string, unknown>;
			if (
				!isString(t.event) ||
				!isString(t.text) ||
				t.text.trim() === "" ||
				!isValidSourceRef(t.source) ||
				!isNullableString(t.licence) ||
				(t.may_excerpt !== undefined && typeof t.may_excerpt !== "boolean")
			) {
				return false;
			}
		}
	}
	if (rec.tags !== undefined) {
		if (!Array.isArray(rec.tags) || !rec.tags.every(isValidTag)) return false;
	}
	for (let i = 0; i < rec.dates.length; i += 1) {
		const item = rec.dates[i];
		if (typeof item !== "object" || item === null || Array.isArray(item)) return false;
		const d = item as Record<string, unknown>;
		if (
			!isString(d.event) ||
			!isString(d.title) ||
			!isNullableString(d.summary) ||
			!isValidDateKey(d.starts_on) ||
			(d.starts_at !== null && !isValidDateTime(d.starts_at)) ||
			(d.ends_at !== null && !isValidDateTime(d.ends_at)) ||
			(d.ends_on !== null && !isValidDateKey(d.ends_on)) ||
			typeof d.series !== "boolean" ||
			(d.regular !== undefined && typeof d.regular !== "boolean") ||
			typeof d.status !== "string" ||
			!VALID_STATUSES.has(d.status) ||
			!isValidPlace(d.place) ||
			!isString(d.category) ||
			(d.tags !== undefined && !isStringArray(d.tags)) ||
			!isNullableString(d.organiser) ||
			!isStringArray(d.feeds) ||
			!isValidSourceRef(d.source) ||
			!Array.isArray(d.further_sources) ||
			!d.further_sources.every(isValidSourceRef) ||
			!isValidChange(d.change) ||
			!isStringArray(d.corrected) ||
			typeof d.read_by_model !== "boolean" ||
			!isNullableString(d.licence)
		) {
			return false;
		}
	}
	return true;
}

/**
 * Fetch and runtime-validate a DateList JSON URL. `answerTimeoutMs` limits the wait
 * for the answer, so a silent live endpoint falls back to the built copy (L3); it does
 * not limit the download, or a slow mobile connection would always get the older copy.
 */
export async function fetchValidDateList(
	url: string,
	parentSignal: AbortSignal,
	answerTimeoutMs?: number,
): Promise<DateList | null> {
	const reqController = new AbortController();
	const onParentAbort = () => reqController.abort();
	if (parentSignal.aborted) return null;
	parentSignal.addEventListener("abort", onParentAbort, { once: true });
	const timer = answerTimeoutMs !== undefined ? setTimeout(() => reqController.abort(), answerTimeoutMs) : undefined;
	try {
		const res = await fetch(url, { signal: reqController.signal, headers: { accept: "application/json" } });
		clearTimeout(timer);
		if (!res.ok) return null;
		const payload: unknown = await res.json();
		return isValidLiveDateList(payload) ? payload : null;
	} catch {
		return null;
	} finally {
		clearTimeout(timer);
		parentSignal.removeEventListener("abort", onParentAbort);
	}
}
