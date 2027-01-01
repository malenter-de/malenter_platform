// Pure publisher-name resolution for pages whose API endpoints carry URLs or
// source titles without structured `Source.publisher` fields (Council, Dates,
// DirectVotes). Never returns a raw hostname; formats archived pages with their
// publisher (decisions.md L6). Zero arithmetic, zero hardcoded municipalities.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { DirectVotes, ElectionKind, Source } from "./api/client.ts";
import { urlHost } from "./portal-config.ts";
import { isArchiveHost } from "./source-links.ts";

export interface ReleasePublisherIndex {
	readonly byUrl: ReadonlyMap<string, string>;
	readonly byHost: ReadonlyMap<string, string>;
}

function normalizeHost(host: string): string {
	return host.toLowerCase().replace(/^www\./, "");
}

/** Unwrap a web archive URL (e.g. web.archive.org/web/<ts>/<url>) to its original URL. */
export function unwrapArchiveUrl(rawUrl: string): { readonly url: string; readonly archived: boolean } {
	const host = urlHost(rawUrl);
	if (!isArchiveHost(host)) return { url: rawUrl, archived: false };
	const wayback = rawUrl.match(/^https?:\/\/web\.archive\.org\/web\/[^/]+\/(https?:\/\/.+)$/i);
	if (wayback?.[1]) return { url: wayback[1], archived: true };
	return { url: rawUrl, archived: true };
}

/** Extract a leading `"Publisher: Document"` prefix from a localised source title, if present. */
export function extractPublisherFromTitle(title: string | null | undefined): string | null {
	if (!title) return null;
	const colon = title.indexOf(": ");
	if (colon <= 2) return null;
	const prefix = title.slice(0, colon).trim();
	return prefix.length >= 3 ? prefix : null;
}

/** Build a lookup from source URL / normalized host to official publisher name across a release. */
export function buildReleasePublisherIndex(
	sources: readonly Source[],
	options?: {
		readonly directVotes?: DirectVotes | null;
		readonly locale?: Locale;
	},
): ReleasePublisherIndex {
	const byUrl = new Map<string, string>();
	const byHost = new Map<string, string>();
	const record = (rawUrl: string, pub: string) => {
		const trimmed = pub.trim();
		if (!trimmed) return;
		const { url } = unwrapArchiveUrl(rawUrl);
		if (!byUrl.has(url)) byUrl.set(url, trimmed);
		const host = normalizeHost(urlHost(url));
		if (host && !isArchiveHost(host) && !byHost.has(host)) {
			byHost.set(host, trimmed);
		}
	};

	for (const src of sources) {
		record(src.official_url, src.publisher);
	}

	const dv = options?.directVotes;
	const locale = options?.locale ?? "de";
	if (dv) {
		const recordTitle = (url: string | null, title: { de: string; en: string } | null) => {
			if (!url || !title) return;
			const pub = extractPublisherFromTitle(title[locale]);
			if (pub) record(url, pub);
		};
		for (const v of dv.votes) {
			recordTitle(v.source_url, v.source_title);
			for (const r of v.results) recordTitle(r.source_url, r.source_title);
		}
		for (const p of dv.petitions) recordTitle(p.source_url, p.source_title);
		for (const r of dv.rules) recordTitle(r.source_url, r.source_title);
	}

	return { byUrl, byHost };
}

function registrableDomain(host: string): string {
	const parts = normalizeHost(host).split(".").filter(Boolean);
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
		certainty,
		defaultToMunicipality = false,
	} = params;
	const s = copy[locale].sources;
	const { url: innerUrl, archived } = unwrapArchiveUrl(url);
	const innerHost = normalizeHost(urlHost(innerUrl));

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
		} else if (defaultToMunicipality) {
			publisher = fill(s.publisherMunicipality, { municipality });
		} else {
			publisher = s.publisherOfficialSource;
		}
	}

	return archived ? formatArchivedPublisher(publisher, municipality, locale) : publisher;
}
