// Locale-aware number and date formatting using Intl.
// Short scale unit words come from the language catalogues (src/copy/).

import { copy } from "../copy/index.ts";
import { type Locale, localeInfo } from "../i18n/locales.ts";

const NBSP = "\u00A0";
const MINUS = "\u2212";
const WJ = "\u2060";

/**
 * Use a true minus sign (U+2212) and bind any leading sign (+ or −) to an
 * immediately following currency symbol (€) with a Word Joiner (U+2060), so
 * English negative/signed currency amounts ("−€4.6 million") never break
 * between the sign and the amount at narrow widths (UAX #14 allows PR ÷ PR).
 */
function typographicMinus(text: string): string {
	return text.replaceAll("-", MINUS).replace(/([+\u2212])(?=€)/g, `$1${WJ}`);
}

export interface ShortUnits {
	billion: string;
	million: string;
	thousand: string;
}

interface LocaleFormatters {
	currencyInPrefix: boolean;
	exactEuro: Intl.NumberFormat;
	euroCents: Intl.NumberFormat;
	plainEuro: Intl.NumberFormat;
	signedExactEuro: Intl.NumberFormat;
	signedEuroCents: Intl.NumberFormat;
	shortDecimalEuro: Intl.NumberFormat;
	signedShortDecimalEuro: Intl.NumberFormat;
	shortIntegerEuro: Intl.NumberFormat;
	signedShortIntegerEuro: Intl.NumberFormat;
	percent: Intl.NumberFormat;
	percentRounded: Intl.NumberFormat;
	percentExact: Intl.NumberFormat;
	signedPercent: Intl.NumberFormat;
	signedPercentRounded: Intl.NumberFormat;
	signedPercentExact: Intl.NumberFormat;
	date: Intl.DateTimeFormat;
}

function createFormatters(intlLocale: string): LocaleFormatters {
	const exactEuro = new Intl.NumberFormat(intlLocale, {
		style: "currency",
		currency: "EUR",
		maximumFractionDigits: 0,
	});
	const currencyInPrefix = exactEuro.formatToParts(1)[0]?.type === "currency";
	const shortDecOpts: Intl.NumberFormatOptions = currencyInPrefix
		? { style: "currency", currency: "EUR", minimumFractionDigits: 1, maximumFractionDigits: 1 }
		: { minimumFractionDigits: 1, maximumFractionDigits: 1 };
	const shortIntOpts: Intl.NumberFormatOptions = currencyInPrefix
		? { style: "currency", currency: "EUR", maximumFractionDigits: 0 }
		: { maximumFractionDigits: 0 };

	return {
		currencyInPrefix,
		exactEuro,
		euroCents: new Intl.NumberFormat(intlLocale, {
			style: "currency",
			currency: "EUR",
			minimumFractionDigits: 2,
			maximumFractionDigits: 2,
		}),
		plainEuro: new Intl.NumberFormat(intlLocale, { maximumFractionDigits: 0, useGrouping: "always" }),
		signedExactEuro: new Intl.NumberFormat(intlLocale, {
			style: "currency",
			currency: "EUR",
			maximumFractionDigits: 0,
			signDisplay: "exceptZero",
		}),
		signedEuroCents: new Intl.NumberFormat(intlLocale, {
			style: "currency",
			currency: "EUR",
			minimumFractionDigits: 2,
			maximumFractionDigits: 2,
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
		percentRounded: new Intl.NumberFormat(intlLocale, {
			style: "percent",
			maximumFractionDigits: 0,
		}),
		percentExact: new Intl.NumberFormat(intlLocale, {
			style: "percent",
			minimumFractionDigits: 0,
			maximumFractionDigits: 2,
		}),
		signedPercent: new Intl.NumberFormat(intlLocale, {
			style: "percent",
			minimumFractionDigits: 1,
			maximumFractionDigits: 1,
			signDisplay: "exceptZero",
		}),
		signedPercentRounded: new Intl.NumberFormat(intlLocale, {
			style: "percent",
			maximumFractionDigits: 0,
			signDisplay: "exceptZero",
		}),
		signedPercentExact: new Intl.NumberFormat(intlLocale, {
			style: "percent",
			minimumFractionDigits: 0,
			maximumFractionDigits: 2,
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
	de: createFormatters(localeInfo.de.intlLocale),
	en: createFormatters(localeInfo.en.intlLocale),
};

function normalizeZero(value: number): number {
	return Object.is(value, -0) || value === 0 ? 0 : value;
}

function formatScaled(scaled: number, unit: string, currencyInPrefix: boolean, formatter: Intl.NumberFormat): string {
	if (currencyInPrefix) {
		return `${formatter.format(scaled)}${NBSP}${unit}`;
	}
	return `${formatter.format(scaled)}${NBSP}${unit}${NBSP}€`;
}

function formatShortImpl(amount: number, locale: Locale, signed: boolean, units: ShortUnits): string {
	const value = normalizeZero(amount);
	const abs = Math.abs(value);
	const fmt = formatters[locale];

	if (abs < 10_000) {
		return typographicMinus(signed ? fmt.signedExactEuro.format(value) : fmt.exactEuro.format(value));
	}

	const dec = signed ? fmt.signedShortDecimalEuro : fmt.shortDecimalEuro;
	const int = signed ? fmt.signedShortIntegerEuro : fmt.shortIntegerEuro;

	// Promote near-boundary values so e.g. 999,600 scales up cleanly to the next order of magnitude.
	if (abs >= 1_000_000_000 || Math.round(abs / 100_000) >= 10_000) {
		return typographicMinus(formatScaled(value / 1_000_000_000, units.billion, fmt.currencyInPrefix, dec));
	}
	if (abs >= 1_000_000 || Math.round(abs / 1_000) >= 1_000) {
		return typographicMinus(formatScaled(value / 1_000_000, units.million, fmt.currencyInPrefix, dec));
	}
	return typographicMinus(formatScaled(value / 1_000, units.thousand, fmt.currencyInPrefix, int));
}

/**
 * Whole euros without the currency sign, e.g. "31.156.300" (de) or
 * "31,156,300" (en), for a table column whose unit the caption names: every
 * figure then ends on its last digit and the places stand under each other.
 * A negative amount carries a true minus sign (U+2212).
 */
export function formatEuroPlain(amount: number, locale: Locale): string {
	return typographicMinus(formatters[locale].plainEuro.format(normalizeZero(amount)));
}

/** Exact whole-euro form, e.g. "31.156.300 €" (de) or "€31,156,300" (en). */
export function formatEuroExact(amount: number, locale: Locale): string {
	return typographicMinus(formatters[locale].exactEuro.format(normalizeZero(amount)));
}

/** Exact euro amount with two decimal places, e.g. "1.941,75 €" (de) or "€1,941.75" (en). */
export function formatEuroCents(amount: number, locale: Locale): string {
	return typographicMinus(formatters[locale].euroCents.format(normalizeZero(amount)));
}

/** Signed exact euro amount with two decimal places, e.g. "+48,54 €" (de) or "+€48.54" (en). */
export function formatSignedEuroCents(amount: number, locale: Locale): string {
	return typographicMinus(formatters[locale].signedEuroCents.format(normalizeZero(amount)));
}

/** Whole integer with locale grouping, e.g. "10.300" (de) or "10,300" (en), for counts such as residents. */
export function formatInteger(value: number, locale: Locale): string {
	return typographicMinus(formatters[locale].plainEuro.format(normalizeZero(Math.round(value))));
}

/** Short euro form for headlines and lists, exact below 10,000. */
export function formatEuroShort(amount: number, locale: Locale, units: ShortUnits = copy[locale].format): string {
	return formatShortImpl(amount, locale, false, units);
}

/** Share as a locale percentage from a fraction in [0, 1], e.g. 0.35 -> "35,0 %" / "35.0%". */
export function formatShare(share: number, locale: Locale): string {
	return typographicMinus(formatters[locale].percent.format(normalizeZero(share)));
}

/** Whole-percent share for compact chart labels, e.g. 0.35 -> "35 %" / "35%". */
export function formatShareRounded(share: number, locale: Locale): string {
	return typographicMinus(formatters[locale].percentRounded.format(normalizeZero(share)));
}

/**
 * Unified share rounding shared by the ring, the list, and the answer sentence
 * above the ring: whole percent from 1 % upward (and for exact 0), one decimal
 * below 1 % so small non-zero shares never round down to a misleading "0 %",
 * and "< 0,1 %" / "<0.1%" for tiny non-zero shares below 0.05 % ("> −0,1 %"
 * when the share is negative). A part just below the whole reads "> 99 %", never
 * "100 %": the rows beside it show that there is more.
 */
export function formatPartShare(share: number, locale: Locale): string {
	const value = normalizeZero(share);
	const abs = Math.abs(value);
	if (value >= 0.995 && value < 1) {
		return locale === "de" ? `>${NBSP}${formatShareRounded(0.99, locale)}` : `>${formatShareRounded(0.99, locale)}`;
	}
	if (abs === 0 || abs >= 0.0095) {
		return formatShareRounded(value, locale);
	}
	if (abs < 0.0005) {
		const bound = formatShare(Math.sign(value) * 0.001, locale);
		const relation = value < 0 ? ">" : "<";
		return locale === "de" ? `${relation}${NBSP}${bound}` : `${relation}${bound}`;
	}
	return formatShare(value, locale);
}

/** Signed whole-percent change for compact chart labels, e.g. 0.06 -> "+6 %" / "+6%". */
export function formatSignedShareRounded(delta: number, locale: Locale): string {
	return typographicMinus(formatters[locale].signedPercentRounded.format(normalizeZero(delta)));
}

/** Signed change in short euro form, using U+2212 for negative values. */
export function formatSignedChange(amount: number, locale: Locale, units: ShortUnits = copy[locale].format): string {
	return formatShortImpl(amount, locale, true, units);
}

/** Signed change in exact whole-euro form, e.g. "+500.000 €" / "+€500,000". */
export function formatSignedChangeExact(amount: number, locale: Locale): string {
	return typographicMinus(formatters[locale].signedExactEuro.format(normalizeZero(amount)));
}

/** Signed exact amount from integer euro cents, e.g. 125 -> "+1,25 €" / "+€1.25". */
export function formatSignedCentsExact(cents: number, locale: Locale): string {
	return typographicMinus(formatters[locale].signedEuroCents.format(normalizeZero(cents / 100)));
}

/** Signed change as a locale percentage from a fraction, e.g. 0.042 -> "+4,2 %" / "+4.2%". */
export function formatSignedShareChange(delta: number, locale: Locale): string {
	return typographicMinus(formatters[locale].signedPercent.format(normalizeZero(delta)));
}

/**
 * Format a percentage value already expressed in percent (e.g. 420 -> "420 %" / "420%",
 * -4.25 -> "−4,3 %" / "−4.3%"), using whole percents for integers and 1 decimal otherwise.
 */
export function formatPercentValue(pct: number, locale: Locale): string {
	const value = normalizeZero(pct);
	const fmt = Number.isInteger(value) ? formatters[locale].percentRounded : formatters[locale].percent;
	return typographicMinus(fmt.format(value / 100));
}

/** Format an exact percentage value expressed in percent with up to 2 decimal places for `title`. */
export function formatPercentExact(pct: number, locale: Locale): string {
	const value = normalizeZero(pct);
	return typographicMinus(formatters[locale].percentExact.format(value / 100));
}

/**
 * Format a signed percentage change already expressed in percent (e.g. 5.5 -> "+5,5 %" / "+5.5%",
 * 4 -> "+4 %" / "+4%", -4.25 -> "−4,3 %" / "−4.3%"), using whole percents for integers and 1 decimal otherwise.
 */
export function formatSignedPercentValue(pct: number, locale: Locale): string {
	const value = normalizeZero(pct);
	const fmt = Number.isInteger(value) ? formatters[locale].signedPercentRounded : formatters[locale].signedPercent;
	return typographicMinus(fmt.format(value / 100));
}

/** Format an exact signed percentage change expressed in percent with up to 2 decimal places for `title`. */
export function formatSignedPercentExact(pct: number, locale: Locale): string {
	const value = normalizeZero(pct);
	return typographicMinus(formatters[locale].signedPercentExact.format(value / 100));
}

/** Format an ISO 8601 date-time string as a calendar date in the given locale. */
export function formatDate(isoTimestamp: string, locale: Locale): string {
	const parsed = new Date(isoTimestamp);
	if (Number.isNaN(parsed.getTime())) {
		throw new Error(`Invalid ISO timestamp "${isoTimestamp}"`);
	}
	return formatters[locale].date.format(parsed);
}

/** Format a positive integer as a localized ordinal (e.g. "1." in German, "1st" in English). */
export function formatOrdinal(n: number, locale: Locale): string {
	if (locale === "de") {
		return `${n}.`;
	}
	const mod100 = n % 100;
	if (mod100 >= 11 && mod100 <= 13) return `${n}th`;
	switch (n % 10) {
		case 1:
			return `${n}st`;
		case 2:
			return `${n}nd`;
		case 3:
			return `${n}rd`;
		default:
			return `${n}th`;
	}
}
