// Supported languages of the budget portal. German is the default: its
// addresses carry no prefix, and x-default points to German.

export const locales = ["de", "en"] as const;
export type Locale = (typeof locales)[number];

export const defaultLocale: Locale = "de";

export const localeInfo: Record<
	Locale,
	{ label: string; name: string; htmlLang: string; intlLocale: string; ogLocale: string }
> = {
	de: { label: "DE", name: "Deutsch", htmlLang: "de", intlLocale: "de-DE", ogLocale: "de_DE" },
	en: { label: "EN", name: "English", htmlLang: "en-GB", intlLocale: "en-GB", ogLocale: "en_GB" },
};
