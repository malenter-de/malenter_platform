// Every portal page and its address in each language, plus the matching
// legal links on malenter.de. The navigation, language switch and hreflang
// tags read this table; files in src/pages/ must sit where it says.

import type { Locale } from "./locales.ts";

export const routes = {
	home: { de: "/", en: "/en/" },
	data: { de: "/daten/", en: "/en/data/" },
	method: { de: "/methode/", en: "/en/method/" },
	glossary: { de: "/glossar/", en: "/en/glossary/" },
} as const satisfies Record<string, Record<Locale, string>>;

export type PageKey = keyof typeof routes;

export const legalLinks = {
	imprint: {
		de: "https://malenter.de/#imprint",
		en: "https://malenter.de/en/#imprint",
	},
	privacy: {
		de: "https://malenter.de/datenschutz/",
		en: "https://malenter.de/en/privacy/",
	},
} as const satisfies Record<string, Record<Locale, string>>;
