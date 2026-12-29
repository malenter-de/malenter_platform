// Single place in the elections portal determining whether a source URL is
// hosted by a web archive (such as web.archive.org) rather than the publisher's
// official address, and formatting its link label accordingly.

import { copy } from "../copy/index.ts";
import { fileNameFromUrl, resolveLicence } from "../shared/licences.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import { urlHost } from "./portal-config.ts";

const ARCHIVE_HOSTS: ReadonlySet<string> = new Set(["web.archive.org", "archive.is", "archive.ph", "archive.today"]);

/** Return true when `rawUrlOrHost` points to a known web archive host. */
export function isArchiveHost(rawUrlOrHost: string): boolean {
	const host = (rawUrlOrHost.includes("://") ? urlHost(rawUrlOrHost) : rawUrlOrHost).toLowerCase();
	return ARCHIVE_HOSTS.has(host);
}

/**
 * Format a source link's visible label: mirrored copies read
 * "Aufbewahrte Kopie auf <host> öffnen" / "Open kept copy on <host>",
 * transcriptions read "Übertragung auf <host> öffnen" /
 * "Open transcription on <host>", and archived hosts read
 * "Archivierte amtliche Seite (<host>)" / "Archived official page (<host>)"
 * instead of presenting any of them as the publisher's official original address.
 */
export function formatSourceLinkLabel(
	rawUrl: string,
	locale: Locale,
	normalLabel: string,
	channel?: "official" | "archived" | "mirror" | "transcribed",
): string {
	const host = urlHost(rawUrl);
	if (channel === "mirror") {
		return fill(copy[locale].sources.openMirror, { host });
	}
	if (channel === "transcribed") {
		if (fileNameFromUrl(rawUrl).toLowerCase().endsWith(".pdf")) {
			return fill(copy[locale].sources.openPrintedReport, { host });
		}
		return fill(copy[locale].sources.openTranscribed, { host });
	}
	if (isArchiveHost(host)) {
		return fill(copy[locale].sources.archivedPageLink, { host });
	}
	return normalLabel;
}

/**
 * The words for a source's licence. `other-open` is the dataset catalogue's
 * token for an office that allows reuse on terms of its own and names no
 * licence; a reader is never shown the token.
 */
export function licenceSummary(licence: string | null, locale: Locale): { label: string; url: string | null } {
	const t = copy[locale].sources;
	if (!licence) return { label: t.licenceUnknown, url: null };
	if (licence === "other-open") return { label: t.licenceOtherOpen, url: null };
	if (licence === "other-closed") return { label: t.licenceOtherClosed, url: null };
	try {
		const info = resolveLicence(licence);
		return { label: info.name[locale], url: info.url };
	} catch {
		return { label: licence, url: null };
	}
}
