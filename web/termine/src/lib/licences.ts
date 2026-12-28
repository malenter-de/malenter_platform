// SPDX licence resolver for the calendar portal (covers CC-BY-SA-4.0 and common open-data licences).

import type { Locale } from "../shared/locales.ts";

export interface CalendarLicenceInfo {
	readonly id: string;
	readonly name: Record<Locale, string>;
	readonly url: string | null;
}

const REGISTRY: Readonly<Record<string, CalendarLicenceInfo>> = {
	"CC-BY-4.0": {
		id: "CC-BY-4.0",
		name: { de: "CC BY 4.0", en: "CC BY 4.0" },
		url: "https://creativecommons.org/licenses/by/4.0/",
	},
	"CC-BY-SA-4.0": {
		id: "CC-BY-SA-4.0",
		name: { de: "CC BY-SA 4.0", en: "CC BY-SA 4.0" },
		url: "https://creativecommons.org/licenses/by-sa/4.0/",
	},
	"CC-BY-NC-ND-4.0": {
		id: "CC-BY-NC-ND-4.0",
		name: { de: "CC BY-NC-ND 4.0", en: "CC BY-NC-ND 4.0" },
		url: "https://creativecommons.org/licenses/by-nc-nd/4.0/",
	},
	"CC-BY-NC-SA-4.0": {
		id: "CC-BY-NC-SA-4.0",
		name: { de: "CC BY-NC-SA 4.0", en: "CC BY-NC-SA 4.0" },
		url: "https://creativecommons.org/licenses/by-nc-sa/4.0/",
	},
	"CC-BY-NC-4.0": {
		id: "CC-BY-NC-4.0",
		name: { de: "CC BY-NC 4.0", en: "CC BY-NC 4.0" },
		url: "https://creativecommons.org/licenses/by-nc/4.0/",
	},
	"CC-BY-ND-4.0": {
		id: "CC-BY-ND-4.0",
		name: { de: "CC BY-ND 4.0", en: "CC BY-ND 4.0" },
		url: "https://creativecommons.org/licenses/by-nd/4.0/",
	},
	"ODbL-1.0": {
		id: "ODbL-1.0",
		name: { de: "ODbL 1.0", en: "ODbL 1.0" },
		url: "https://opendatacommons.org/licenses/odbl/1-0/",
	},
	"CC0-1.0": {
		id: "CC0-1.0",
		name: { de: "CC0 1.0", en: "CC0 1.0" },
		url: "https://creativecommons.org/publicdomain/zero/1.0/",
	},
	"CC-PDM-1.0": {
		id: "CC-PDM-1.0",
		name: { de: "CC Public Domain Mark 1.0", en: "CC Public Domain Mark 1.0" },
		url: "https://creativecommons.org/publicdomain/mark/1.0/",
	},
	"DL-DE-BY-2.0": {
		id: "DL-DE-BY-2.0",
		name: {
			de: "Datenlizenz Deutschland – Namensnennung – Version 2.0",
			en: "Data licence Germany – attribution – Version 2.0",
		},
		url: "https://www.govdata.de/dl-de/by-2-0",
	},
	"DL-DE-ZERO-2.0": {
		id: "DL-DE-ZERO-2.0",
		name: {
			de: "Datenlizenz Deutschland – Zero – Version 2.0",
			en: "Data licence Germany – Zero – Version 2.0",
		},
		url: "https://www.govdata.de/dl-de/zero-2-0",
	},
	MIT: {
		id: "MIT",
		name: { de: "MIT-Lizenz", en: "MIT License" },
		url: "https://opensource.org/license/mit",
	},
};

const VALID_CC_KINDS = new Set(["by", "by-sa", "by-nd", "by-nc", "by-nc-sa", "by-nc-nd"]);
const CC_FAMILY_RE =
	/^CC[\s-]+(BY(?:[\s-]+(?:NC|SA|ND))*)[\s-]+(\d+\.\d+)(?:[\s-]+([A-Za-z]{2}|International|Unported|Ported))?$/i;

/** Resolve an SPDX licence identifier to a display name and optional official URL. */
export function resolveCalendarLicence(spdxId: string): CalendarLicenceInfo {
	const trimmed = spdxId.trim();
	const known = REGISTRY[trimmed];
	if (known) return known;

	if (/^CC[\s-]*0(?:[\s-]+1\.0)?$/i.test(trimmed)) return REGISTRY["CC0-1.0"];
	if (/^CC[\s-]+PDM(?:[\s-]+1\.0)?$/i.test(trimmed)) return REGISTRY["CC-PDM-1.0"];
	if (/^DL[\s-]+DE[\s-]+BY[\s-]+2[.-]0$/i.test(trimmed)) return REGISTRY["DL-DE-BY-2.0"];
	if (/^DL[\s-]+DE[\s-]+ZERO[\s-]+2[.-]0$/i.test(trimmed)) return REGISTRY["DL-DE-ZERO-2.0"];
	if (/^ODbL(?:[\s-]+1\.0)?$/i.test(trimmed)) return REGISTRY["ODbL-1.0"];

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
			};
		}
	}

	return {
		id: spdxId,
		name: { de: spdxId, en: spdxId },
		url: null,
	};
}
