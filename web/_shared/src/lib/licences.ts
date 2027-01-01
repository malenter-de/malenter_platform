// Canonical SPDX licence registry shared across portals.
// Every licence displayed through `resolveLicence` resolves its display name
// and official licence-text URL. Unknown SPDX ids throw immediately rather than
// printing an unlinked or non-compliant label.

import type { Locale } from "../i18n/locales.ts";

export type LicenceLocale = Locale;

export interface LicenceInfo {
	readonly id: string;
	readonly name: Record<Locale, string>;
	readonly url: string;
	readonly host: string;
}

const STRICT_LICENCE_REGISTRY: Readonly<Record<string, LicenceInfo>> = {
	"CC-BY-4.0": {
		id: "CC-BY-4.0",
		name: {
			de: "CC BY 4.0",
			en: "CC BY 4.0",
		},
		url: "https://creativecommons.org/licenses/by/4.0/",
		host: "creativecommons.org",
	},
	"DL-DE-BY-2.0": {
		id: "DL-DE-BY-2.0",
		name: {
			de: "Datenlizenz Deutschland – Namensnennung – Version 2.0",
			en: "Data licence Germany – attribution – Version 2.0",
		},
		url: "https://www.govdata.de/dl-de/by-2-0",
		host: "www.govdata.de",
	},
	"CC0-1.0": {
		id: "CC0-1.0",
		name: {
			de: "CC0 1.0",
			en: "CC0 1.0",
		},
		url: "https://creativecommons.org/publicdomain/zero/1.0/",
		host: "creativecommons.org",
	},
	"CC-PDM-1.0": {
		id: "CC-PDM-1.0",
		name: {
			de: "CC Public Domain Mark 1.0",
			en: "CC Public Domain Mark 1.0",
		},
		url: "https://creativecommons.org/publicdomain/mark/1.0/",
		host: "creativecommons.org",
	},
	MIT: {
		id: "MIT",
		name: {
			de: "MIT-Lizenz",
			en: "MIT License",
		},
		url: "https://opensource.org/license/mit",
		host: "opensource.org",
	},
};

/**
 * Resolve an SPDX licence identifier to its localized display name and official
 * licence-text URL. Throws a clear build-time error for any unknown identifier.
 */
export function resolveLicence(spdxId: string): LicenceInfo {
	const entry = STRICT_LICENCE_REGISTRY[spdxId];
	if (!entry) {
		throw new Error(
			`Unknown SPDX licence id "${spdxId}". Supported ids: ${Object.keys(STRICT_LICENCE_REGISTRY).join(", ")}.`,
		);
	}
	return entry;
}

/** Extract a concise display filename from a publisher's file URL, falling back to its host. */
export function fileNameFromUrl(url: string): string {
	try {
		const parsed = new URL(url);
		const segments = parsed.pathname.split("/").filter(Boolean);
		const last = segments[segments.length - 1];
		if (last) {
			return decodeURIComponent(last);
		}
		return parsed.hostname || url;
	} catch {
		return url;
	}
}
