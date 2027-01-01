// Canonical SPDX licence registry shared across portals.
// `resolveLicence` fails loudly on unknown SPDX identifiers (used where every
// licence is declared in controlled catalogues). `resolveFlexibleLicence` also
// normalizes common spelling variants and returns `url: null` for unrecognised
// strings (used where upstream feeds may supply free-form licence labels).

import type { Locale } from "../i18n/locales.ts";

export type LicenceLocale = Locale;

export interface LicenceInfo {
	readonly id: string;
	readonly name: Record<Locale, string>;
	readonly url: string;
	readonly host: string;
}

export interface FlexibleLicenceInfo {
	readonly id: string;
	readonly name: Record<Locale, string>;
	readonly url: string | null;
	readonly host: string | null;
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

const FLEXIBLE_EXTRA_LICENCES: Readonly<Record<string, LicenceInfo>> = {
	"CC-BY-SA-4.0": {
		id: "CC-BY-SA-4.0",
		name: {
			de: "CC BY-SA 4.0",
			en: "CC BY-SA 4.0",
		},
		url: "https://creativecommons.org/licenses/by-sa/4.0/",
		host: "creativecommons.org",
	},
	"CC-BY-NC-ND-4.0": {
		id: "CC-BY-NC-ND-4.0",
		name: {
			de: "CC BY-NC-ND 4.0",
			en: "CC BY-NC-ND 4.0",
		},
		url: "https://creativecommons.org/licenses/by-nc-nd/4.0/",
		host: "creativecommons.org",
	},
	"CC-BY-NC-SA-4.0": {
		id: "CC-BY-NC-SA-4.0",
		name: {
			de: "CC BY-NC-SA 4.0",
			en: "CC BY-NC-SA 4.0",
		},
		url: "https://creativecommons.org/licenses/by-nc-sa/4.0/",
		host: "creativecommons.org",
	},
	"CC-BY-NC-4.0": {
		id: "CC-BY-NC-4.0",
		name: {
			de: "CC BY-NC 4.0",
			en: "CC BY-NC 4.0",
		},
		url: "https://creativecommons.org/licenses/by-nc/4.0/",
		host: "creativecommons.org",
	},
	"CC-BY-ND-4.0": {
		id: "CC-BY-ND-4.0",
		name: {
			de: "CC BY-ND 4.0",
			en: "CC BY-ND 4.0",
		},
		url: "https://creativecommons.org/licenses/by-nd/4.0/",
		host: "creativecommons.org",
	},
	"ODbL-1.0": {
		id: "ODbL-1.0",
		name: {
			de: "ODbL 1.0",
			en: "ODbL 1.0",
		},
		url: "https://opendatacommons.org/licenses/odbl/1-0/",
		host: "opendatacommons.org",
	},
	"DL-DE-ZERO-2.0": {
		id: "DL-DE-ZERO-2.0",
		name: {
			de: "Datenlizenz Deutschland – Zero – Version 2.0",
			en: "Data licence Germany – Zero – Version 2.0",
		},
		url: "https://www.govdata.de/dl-de/zero-2-0",
		host: "www.govdata.de",
	},
};

const FLEXIBLE_LICENCE_REGISTRY: Readonly<Record<string, LicenceInfo>> = {
	...STRICT_LICENCE_REGISTRY,
	...FLEXIBLE_EXTRA_LICENCES,
};

const NO_ATTRIBUTION_LICENCES: ReadonlySet<string> = new Set(["CC0-1.0", "CC-PDM-1.0"]);
const VALID_CC_KINDS = new Set(["by", "by-sa", "by-nd", "by-nc", "by-nc-sa", "by-nc-nd"]);
const CC_FAMILY_RE =
	/^CC[\s-]+(BY(?:[\s-]+(?:NC|SA|ND))*)[\s-]+(\d+\.\d+)(?:[\s-]+([A-Za-z]{2}|International|Unported|Ported))?$/i;

/**
 * Return true when an SPDX identifier represents a public-domain dedication or
 * public-domain mark that requires no legal attribution (named for provenance only).
 */
export function isNoAttributionLicence(spdxId: string): boolean {
	return NO_ATTRIBUTION_LICENCES.has(spdxId);
}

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

/**
 * Resolve an SPDX or free-form Creative Commons / German open-data licence
 * identifier, returning `url: null` when unrecognised instead of throwing.
 */
export function resolveFlexibleLicence(spdxId: string): FlexibleLicenceInfo {
	const trimmed = spdxId.trim();
	const known = FLEXIBLE_LICENCE_REGISTRY[trimmed];
	if (known) return known;

	if (/^CC[\s-]*0(?:[\s-]+1\.0)?$/i.test(trimmed)) return FLEXIBLE_LICENCE_REGISTRY["CC0-1.0"];
	if (/^CC[\s-]+PDM(?:[\s-]+1\.0)?$/i.test(trimmed)) return FLEXIBLE_LICENCE_REGISTRY["CC-PDM-1.0"];
	if (/^DL[\s-]+DE[\s-]+BY[\s-]+2[.-]0$/i.test(trimmed)) return FLEXIBLE_LICENCE_REGISTRY["DL-DE-BY-2.0"];
	if (/^DL[\s-]+DE[\s-]+ZERO[\s-]+2[.-]0$/i.test(trimmed)) return FLEXIBLE_LICENCE_REGISTRY["DL-DE-ZERO-2.0"];
	if (/^ODbL(?:[\s-]+1\.0)?$/i.test(trimmed)) return FLEXIBLE_LICENCE_REGISTRY["ODbL-1.0"];

	const ccMatch = CC_FAMILY_RE.exec(trimmed);
	if (ccMatch) {
		const kind = ccMatch[1].toLowerCase().replace(/[\s]+/g, "-");
		const version = ccMatch[2];
		const rawQual = ccMatch[3]?.toLowerCase() ?? null;
		// Reject "nd" as a trailing 2-letter qualifier so "CC BY 4.0 ND" never fabricates an "/nd/" URL.
		if (VALID_CC_KINDS.has(kind) && rawQual !== "nd") {
			const isJurisdiction = rawQual !== null && rawQual.length === 2;
			const url = isJurisdiction
				? `https://creativecommons.org/licenses/${kind}/${version}/${rawQual}/`
				: `https://creativecommons.org/licenses/${kind}/${version}/`;
			const label = isJurisdiction
				? `CC ${kind.toUpperCase()} ${version} ${rawQual.toUpperCase()}`
				: `CC ${kind.toUpperCase()} ${version}`;
			return {
				id: trimmed,
				name: { de: label, en: label },
				url,
				host: "creativecommons.org",
			};
		}
	}

	return {
		id: spdxId,
		name: { de: spdxId, en: spdxId },
		url: null,
		host: null,
	};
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
