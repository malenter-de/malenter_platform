// Locale-aware number and date formatting using Intl (de-DE and en-GB).
// German unit abbreviations ("Mio.", "Tsd.", "Mrd.") appear here alongside
// their English words ("million", "thousand", "billion") because short euro
// formatting is a locale-specific numeric convention (AGENTS.md).

import type { Locale } from "../i18n/locales.ts";

const NBSP = "\u00A0";

interface LocaleFormatters {
	exactEuro: Intl.NumberFormat;
	signedExactEuro: Intl.NumberFormat;
	shortDecimalEuro: Intl.NumberFormat;
	signedShortDecimalEuro: Intl.NumberFormat;
	shortIntegerEuro: Intl.NumberFormat;
	signedShortIntegerEuro: Intl.NumberFormat;
	percent: Intl.NumberFormat;
	signedPercent: Intl.NumberFormat;
	date: Intl.DateTimeFormat;
}

function createFormatters(intlLocale: string, currencyInPrefix: boolean): LocaleFormatters {
	const shortDecOpts: Intl.NumberFormatOptions = currencyInPrefix
		? { style: "currency", currency: "EUR", minimumFractionDigits: 1, maximumFractionDigits: 1 }
		: { minimumFractionDigits: 1, maximumFractionDigits: 1 };
	const shortIntOpts: Intl.NumberFormatOptions = currencyInPrefix
		? { style: "currency", currency: "EUR", maximumFractionDigits: 0 }
		: { maximumFractionDigits: 0 };

	return {
		exactEuro: new Intl.NumberFormat(intlLocale, {
			style: "currency",
			currency: "EUR",
			maximumFractionDigits: 0,
		}),
		signedExactEuro: new Intl.NumberFormat(intlLocale, {
			style: "currency",
			currency: "EUR",
			maximumFractionDigits: 0,
			signDisplay: "exceptZero",
		}),
		shortDecimalEuro: new Intl.NumberFormat(intlLocale, shortDecOpts),
		signedShortDecimalEuro: new Intl.NumberFormat(intlLocale, {
			...shortDecOpts,
			signDisplay: "exceptZero",
		}),
		shortIntegerEuro: new Intl.NumberFormat(intlLocale, shortIntOpts),
		signedShortIntegerEuro: new Intl.NumberFormat(intlLocale, {
			...shortIntOpts,
			signDisplay: "exceptZero",
		}),
		percent: new Intl.NumberFormat(intlLocale, {
			style: "percent",
			minimumFractionDigits: 1,
			maximumFractionDigits: 1,
		}),
		signedPercent: new Intl.NumberFormat(intlLocale, {
			style: "percent",
			minimumFractionDigits: 1,
			maximumFractionDigits: 1,
			signDisplay: "exceptZero",
		}),
		date: new Intl.DateTimeFormat(intlLocale, {
			day: "numeric",
			month: "long",
			year: "numeric",
			timeZone: "Europe/Berlin",
		}),
	};
}

const formatters: Record<Locale, LocaleFormatters> = {
	de: createFormatters("de-DE", false),
	en: createFormatters("en-GB", true),
};

const shortUnits: Record<Locale, { billion: string; million: string; thousand: string }> = {
	de: { billion: "Mrd.", million: "Mio.", thousand: "Tsd." },
	en: { billion: "billion", million: "million", thousand: "thousand" },
};

function normalizeZero(value: number): number {
	return Object.is(value, -0) || value === 0 ? 0 : value;
}

function formatScaled(scaled: number, unit: string, locale: Locale, formatter: Intl.NumberFormat): string {
	if (locale === "en") {
		return `${formatter.format(scaled)}${NBSP}${unit}`;
	}
	return `${formatter.format(scaled)}${NBSP}${unit}${NBSP}€`;
}

function formatShortImpl(amount: number, locale: Locale, signed: boolean): string {
	const value = normalizeZero(amount);
	const abs = Math.abs(value);
	const fmt = formatters[locale];

	if (abs < 10_000) {
		return signed ? fmt.signedExactEuro.format(value) : fmt.exactEuro.format(value);
	}

	const dec = signed ? fmt.signedShortDecimalEuro : fmt.shortDecimalEuro;
	const int = signed ? fmt.signedShortIntegerEuro : fmt.shortIntegerEuro;
	const units = shortUnits[locale];

	// Promote near-boundary values so e.g. 999,600 prints "1,0 Mio. €" / "€1.0 million".
	if (abs >= 1_000_000_000 || Math.round(abs / 100_000) >= 10_000) {
		return formatScaled(value / 1_000_000_000, units.billion, locale, dec);
	}
	if (abs >= 1_000_000 || Math.round(abs / 1_000) >= 1_000) {
		return formatScaled(value / 1_000_000, units.million, locale, dec);
	}
	return formatScaled(value / 1_000, units.thousand, locale, int);
}

/** Exact whole-euro form, e.g. "31.156.300 €" (de) or "€31,156,300" (en). */
export function formatEuroExact(amount: number, locale: Locale): string {
	return formatters[locale].exactEuro.format(normalizeZero(amount));
}

/** Short euro form for headlines and lists, exact below 10,000. */
export function formatEuroShort(amount: number, locale: Locale): string {
	return formatShortImpl(amount, locale, false);
}

/** Share as a locale percentage from a fraction in [0, 1], e.g. 0.35 -> "35,0 %" / "35.0%". */
export function formatShare(share: number, locale: Locale): string {
	return formatters[locale].percent.format(normalizeZero(share));
}

/** Signed change in short euro form, e.g. "+500 Tsd. €" / "+€500 thousand". */
export function formatSignedChange(amount: number, locale: Locale): string {
	return formatShortImpl(amount, locale, true);
}

/** Signed change in exact whole-euro form, e.g. "+500.000 €" / "+€500,000". */
export function formatSignedChangeExact(amount: number, locale: Locale): string {
	return formatters[locale].signedExactEuro.format(normalizeZero(amount));
}

/** Signed change as a locale percentage from a fraction, e.g. 0.042 -> "+4,2 %" / "+4.2%". */
export function formatSignedShareChange(delta: number, locale: Locale): string {
	return formatters[locale].signedPercent.format(normalizeZero(delta));
}

/** Format an ISO 8601 date-time string as a calendar date in the given locale. */
export function formatDate(isoTimestamp: string, locale: Locale): string {
	const parsed = new Date(isoTimestamp);
	if (Number.isNaN(parsed.getTime())) {
		throw new Error(`Invalid ISO timestamp "${isoTimestamp}"`);
	}
	return formatters[locale].date.format(parsed);
}
