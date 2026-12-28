// Plain-text description helpers for event pages and list previews.
// Turns ONLY validated http:// and https:// URLs into link segments; never renders HTML.

import type { EventText } from "./api/types.ts";
import { safeHttpUrl } from "./url-safety.ts";

export type TextSegment =
	| { readonly kind: "text"; readonly value: string }
	| { readonly kind: "link"; readonly href: string; readonly label: string };

export interface FormattedParagraph {
	readonly lines: readonly (readonly TextSegment[])[];
}

const HTTP_URL_RE = /https?:\/\/[^\s<>"]+/gi;
const TRAILING_PUNCT_RE = /[.,;:!?…'"„“”»«›‹]$/;

const MATCHING_OPEN: Readonly<Record<string, string>> = {
	")": "(",
	"]": "[",
	"}": "{",
};

function countChar(text: string, ch: string): number {
	let n = 0;
	for (let i = 0; i < text.length; i += 1) {
		if (text[i] === ch) n += 1;
	}
	return n;
}

function splitTrailingUrlPunctuation(raw: string): { url: string; trailing: string } {
	let url = raw;
	while (url.length > 0) {
		const last = url[url.length - 1];
		if (TRAILING_PUNCT_RE.test(last)) {
			url = url.slice(0, -1);
			continue;
		}
		const opener = MATCHING_OPEN[last];
		if (opener && countChar(url, last) > countChar(url, opener)) {
			url = url.slice(0, -1);
			continue;
		}
		break;
	}
	return { url, trailing: raw.slice(url.length) };
}

/** Build an O(1) lookup map from event UUID to its optional EventText entry. */
export function buildEventTextMap(texts?: readonly EventText[]): ReadonlyMap<string, EventText> {
	const map = new Map<string, EventText>();
	if (!texts) return map;
	for (let i = 0; i < texts.length; i += 1) {
		const entry = texts[i];
		if (entry.text.trim() !== "") {
			map.set(entry.event, entry);
		}
	}
	return map;
}

/** Look up one event's optional description text (case-insensitive UUID match). */
export function findEventText(texts: readonly EventText[] | undefined, eventId: string): EventText | null {
	if (!texts || texts.length === 0) return null;
	const needle = eventId.toLowerCase();
	for (let i = 0; i < texts.length; i += 1) {
		if (texts[i].event.toLowerCase() === needle && texts[i].text.trim() !== "") {
			return texts[i];
		}
	}
	return null;
}

/**
 * Whether an EventText entry may be shortened to a list excerpt (M3).
 * Trusts the authoritative boolean emitted by the calendar API; when omitted
 * (for example in a minimal synthetic fixture), fails closed whenever any licence
 * is stated so no separate licence list exists in TypeScript.
 */
export function mayExcerptEventText(entry: EventText | null | undefined): boolean {
	if (!entry || entry.text.trim() === "") return false;
	return entry.may_excerpt ?? entry.licence === null;
}

/**
 * Build a compact single-paragraph plain-text preview for list cards so
 * `-webkit-line-clamp: 2` renders stably without placing 5,000 chars in every card.
 */
export function buildTextPreview(text: string, maxChars = 320): string {
	const flat = text.replace(/\s+/g, " ").trim();
	if (flat.length <= maxChars) return flat;
	const slice = flat.slice(0, maxChars - 1);
	const lastSpace = slice.lastIndexOf(" ");
	const cut = lastSpace >= Math.floor(maxChars * 0.5) ? slice.slice(0, lastSpace) : slice;
	return `${cut.replace(/[.,;:!?-]+$/, "").trimEnd()}…`;
}

function linkifyLine(line: string): TextSegment[] {
	const segments: TextSegment[] = [];
	HTTP_URL_RE.lastIndex = 0;
	let cursor = 0;
	let match = HTTP_URL_RE.exec(line);
	while (match !== null) {
		const rawMatch = match[0];
		const start = match.index;
		if (start > cursor) {
			segments.push({ kind: "text", value: line.slice(cursor, start) });
		}
		const { url, trailing } = splitTrailingUrlPunctuation(rawMatch);
		const safe = safeHttpUrl(url);
		if (safe) {
			segments.push({ kind: "link", href: safe, label: url });
			if (trailing) {
				segments.push({ kind: "text", value: trailing });
			}
		} else {
			segments.push({ kind: "text", value: rawMatch });
		}
		cursor = start + rawMatch.length;
		match = HTTP_URL_RE.exec(line);
	}
	if (cursor < line.length) {
		segments.push({ kind: "text", value: line.slice(cursor) });
	}
	if (segments.length === 0) {
		segments.push({ kind: "text", value: "" });
	}
	return segments;
}

/**
 * Split plain description text into paragraphs (`\n\n+`) and lines (`\n`),
 * turning only `safeHttpUrl`-verified `http://`/`https://` URLs into links.
 */
export function linkifyPlainText(text: string): FormattedParagraph[] {
	const normalized = text.replace(/\r\n?/g, "\n").trim();
	if (!normalized) return [];
	const rawParagraphs = normalized.split(/\n{2,}/);
	const paragraphs: FormattedParagraph[] = [];
	for (let p = 0; p < rawParagraphs.length; p += 1) {
		const para = rawParagraphs[p].trim();
		if (!para) continue;
		const lines = para.split("\n").map((line) => linkifyLine(line));
		paragraphs.push({ lines });
	}
	return paragraphs;
}
