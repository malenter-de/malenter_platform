// Pure publisher-name resolution for pages whose API endpoints carry URLs or
// source titles without structured `Source.publisher` fields (Council, Dates,
// DirectVotes). Never returns a raw hostname; formats archived pages with their
// publisher (decisions.md L6). Zero arithmetic, zero hardcoded municipalities.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { ElectionKind, Source } from "./api/client.ts";
import { urlHost } from "./portal-config.ts";
import { isArchiveHost } from "./source-links.ts";

export interface ReleasePublisherIndex {
	readonly byUrl: ReadonlyMap<string, string>;
	readonly byHost: ReadonlyMap<string, string>;
}

/** Unwrap a web archive URL (e.g. web.archive.org/web/<ts>/<url>) to its original URL. */
export function unwrapArchiveUrl(rawUrl: string): { readonly url: string; readonly archived: boolean } {
	const host = urlHost(rawUrl);
	if (!isArchiveHost(host)) return { url: rawUrl, archived: false };
	const wayback = rawUrl.match(/^https?:\/\/web\.archive\.org\/web\/[^/]+\/(https?:\/\/.+)$/i);
	if (wayback?.[1]) return { url: wayback[1], archived: true };
	return { url: rawUrl, archived: true };
}

/** Build a lookup from source URL / host to official publisher name across a release. */
export function buildReleasePublisherIndex(sources: readonly Source[]): ReleasePublisherIndex {
	const byUrl = new Map<string, string>();
	const byHost = new Map<string, string>();
	for (const src of sources) {
		const pub = src.publisher.trim();
		if (!pub) continue;
		const { url } = unwrapArchiveUrl(src.official_url);
		if (!byUrl.has(url)) byUrl.set(url, pub);
		const host = urlHost(url).toLowerCase();
		if (host && !isArchiveHost(host) && !byHost.has(host)) {
			byHost.set(host, pub);
		}
	}
	return { byUrl, byHost };
}

/** Extract a leading `"Publisher: Document"` prefix from a localised source title, if present. */
export function extractPublisherFromTitle(title: string | null | undefined): string | null {
	if (!title) return null;
	const colon = title.indexOf(": ");
	if (colon <= 2) return null;
	const prefix = title.slice(0, colon).trim();
	return prefix.length >= 3 ? prefix : null;
}

function registrableDomain(host: string): string {
	const parts = host.toLowerCase().split(".").filter(Boolean);
	if (parts.length <= 2) return parts.join(".");
	return parts.slice(-2).join(".");
}

function formatArchivedPublisher(publisher: string, municipality: string, locale: Locale): string {
	const s = copy[locale].sources;
	const muniLabel = fill(s.publisherMunicipality, { municipality });
	if (
		publisher.toLowerCase() === muniLabel.toLowerCase() ||
		publisher.toLowerCase().includes(municipality.toLowerCase())
	) {
		return fill(s.publisherArchivedMunicipality, { municipality });
	}
	return fill(s.publisherArchivedOther, { publisher });
}

/**
 * Resolve a human-readable publisher name for a source URL on Council, Dates,
 * or DirectVotes — never returning a raw hostname, and marking archived pages
 * with their publisher.
 */
export function resolveSourcePublisher(params: {
	readonly url: string;
	readonly municipality: string;
	readonly locale: Locale;
	readonly publisherIndex?: ReleasePublisherIndex;
	readonly sourceTitle?: string | null;
	readonly municipalityHost?: string | null;
	readonly kind?: ElectionKind;
	readonly certainty?: "fixed" | "window" | "calculated" | "announced";
	readonly defaultToMunicipality?: boolean;
}): string {
	const {
		url,
		municipality,
		locale,
		publisherIndex,
		sourceTitle,
		municipalityHost,
		kind,
		certainty,
		defaultToMunicipality = false,
	} = params;
	const s = copy[locale].sources;
	const { url: innerUrl, archived } = unwrapArchiveUrl(url);
	const innerHost = urlHost(innerUrl).toLowerCase();

	let publisher =
		extractPublisherFromTitle(sourceTitle) ??
		publisherIndex?.byUrl.get(innerUrl) ??
		publisherIndex?.byHost.get(innerHost) ??
		null;

	if (!publisher && municipalityHost) {
		const muniDomain = registrableDomain(municipalityHost);
		if (innerHost && registrableDomain(innerHost) === muniDomain) {
			publisher = fill(s.publisherMunicipality, { municipality });
		}
	}

	if (!publisher) {
		if (certainty === "window" || /(?:^|\.)gesetze/.test(innerHost)) {
			publisher = s.publisherStatute;
		} else if (defaultToMunicipality || kind === "mayor" || kind === "municipal_council") {
			publisher = fill(s.publisherMunicipality, { municipality });
		} else if (kind === "federal" || kind === "european") {
			publisher = s.publisherFederal;
		} else if (kind === "state" || kind === "state_referendum") {
			publisher = s.publisherState;
		} else if (kind === "district_council" || kind === "district_administrator") {
			publisher = s.publisherCounty;
		} else {
			publisher = s.publisherElectoralOffice;
		}
	}

	return archived ? formatArchivedPublisher(publisher, municipality, locale) : publisher;
}
