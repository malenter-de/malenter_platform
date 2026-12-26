// Single place in the elections portal determining whether a source URL is
// hosted by a web archive (such as web.archive.org) rather than the publisher's
// official address, and formatting its link label accordingly.

import { copy } from "../copy/index.ts";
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
 * Format a source link's visible label: archived hosts always read
 * "Archivierte amtliche Seite (<host>)" / "Archived official page (<host>)"
 * instead of presenting the archive as the official address.
 */
export function formatSourceLinkLabel(rawUrl: string, locale: Locale, normalLabel: string): string {
	const host = urlHost(rawUrl);
	if (isArchiveHost(host)) {
		return fill(copy[locale].sources.archivedPageLink, { host });
	}
	return normalLabel;
}
