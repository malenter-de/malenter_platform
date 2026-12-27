// Locale-aware formatting for election figures and dates.
// Performs zero arithmetic: every percentage, share, point change and vote count
// is formatted directly as delivered by the API.

import { type Locale, localeInfo } from "../shared/locales.ts";

const NBSP = "\u00A0";
const MINUS = "\u2212";
const DASH = "–";

function typographicMinus(text: string): string {
	return text.replaceAll("-", MINUS);
}

interface ElectionFormatters {
	integer: Intl.NumberFormat;
	signedInteger: Intl.NumberFormat;
	decimal: Intl.NumberFormat;
	signedDecimal: Intl.NumberFormat;
	date: Intl.DateTimeFormat;
}

function createFormatters(intlLocale: string): ElectionFormatters {
	return {
		integer: new Intl.NumberFormat(intlLocale, { maximumFractionDigits: 0, useGrouping: "always" }),
		signedInteger: new Intl.NumberFormat(intlLocale, {
			maximumFractionDigits: 0,
			useGrouping: "always",
			signDisplay: "exceptZero",
		}),
		decimal: new Intl.NumberFormat(intlLocale, { minimumFractionDigits: 1, maximumFractionDigits: 1 }),
		signedDecimal: new Intl.NumberFormat(intlLocale, {
			minimumFractionDigits: 1,
			maximumFractionDigits: 1,
			signDisplay: "exceptZero",
		}),
		date: new Intl.DateTimeFormat(intlLocale, {
			day: "numeric",
			month: "long",
			year: "numeric",
			timeZone: "UTC",
		}),
	};
}

const formatters: Record<Locale, ElectionFormatters> = {
	de: createFormatters(localeInfo.de.intlLocale),
	en: createFormatters(localeInfo.en.intlLocale),
};

function cleanZero(value: number): number {
	return Object.is(value, -0) ? 0 : value;
}

/** Format an integer vote or voter count, e.g. "2.243" (de) or "2,243" (en). Null renders as "–". */
export function formatCount(value: number | null | undefined, locale: Locale): string {
	if (value === null || value === undefined) return DASH;
	return typographicMinus(formatters[locale].integer.format(cleanZero(value)));
}

/** Format a signed integer vote change, e.g. "+190" or "−216". */
export function formatSignedCount(value: number | null | undefined, locale: Locale): string {
	if (value === null || value === undefined) return DASH;
	return typographicMinus(formatters[locale].signedInteger.format(cleanZero(value)));
}

/** Format a percentage already expressed in 0..100, e.g. 30.7 -> "30,7 %" (de) or "30.7%" (en). */
export function formatPercent(value: number | null | undefined, locale: Locale): string {
	if (value === null || value === undefined) return DASH;
	const num = typographicMinus(formatters[locale].decimal.format(cleanZero(value)));
	return locale === "de" ? `${num}${NBSP}%` : `${num}%`;
}

/**
 * Format a vote share percentage. Zero means none: when the printed share rounds
 * to 0.0 while votes are above 0, display "< 0,1 %" (de) or "< 0.1 %" (en).
 */
export function formatSharePercent(
	value: number | null | undefined,
	votes: number | null | undefined,
	locale: Locale,
): string {
	if (value === null || value === undefined) return DASH;
	const num = typographicMinus(formatters[locale].decimal.format(cleanZero(value)));
	const zeroPrinted = formatters[locale].decimal.format(0);
	if (num === zeroPrinted && typeof votes === "number" && votes > 0) {
		const threshold = formatters[locale].decimal.format(0.1);
		return `<${NBSP}${threshold}${NBSP}%`;
	}
	return locale === "de" ? `${num}${NBSP}%` : `${num}%`;
}

/** Format a signed one-decimal number without unit, e.g. "+5,0", "−10,3", "0,0". */
export function formatSignedDecimal(value: number | null | undefined, locale: Locale): string {
	if (value === null || value === undefined) return DASH;
	return typographicMinus(formatters[locale].signedDecimal.format(cleanZero(value)));
}

/** Format a signed change in percentage points, e.g. 3.0 -> "+3,0 Pp." (de) or "+3.0 pp" (en). */
export function formatPoints(value: number | null | undefined, locale: Locale): string {
	if (value === null || value === undefined) return DASH;
	const num = typographicMinus(formatters[locale].signedDecimal.format(cleanZero(value)));
	const unit = locale === "de" ? "Pp." : "pp";
	return `${num}${NBSP}${unit}`;
}

/** Format an ISO date (YYYY-MM-DD) as a full calendar date, e.g. "23. Februar 2025". */
export function formatIsoDate(isoDate: string, locale: Locale): string {
	const parsed = new Date(`${isoDate}T12:00:00Z`);
	if (Number.isNaN(parsed.getTime())) {
		throw new Error(`Invalid ISO date "${isoDate}".`);
	}
	return formatters[locale].date.format(parsed);
}

/** Extract the four-digit year from an ISO date string (YYYY-MM-DD). */
export function isoYear(isoDate: string): string {
	return isoDate.slice(0, 4);
}

/** Format a gap's date range (`from`..`to`): single date if equal, else year span. */
export function formatGapPeriod(from: string, to: string, locale: Locale): string {
	if (from === to) return formatIsoDate(from, locale);
	const yFrom = isoYear(from);
	const yTo = isoYear(to);
	if (yFrom === yTo) return yFrom;
	return `${yFrom}–${yTo}`;
}

/** A district's number as people say it: "000001" is number 1; "901" and "I" stay. */
export function readableUnitNumber(number: string): string {
	return number.replace(/^0+(?=\d)/, "");
}

/**
 * Format a byte count in decimal SI units (B, kB, MB) without arithmetic operators:
 * shifts the decimal point via string slicing and lets Intl.NumberFormat round.
 */
export function formatBytes(bytes: number | null | undefined, locale: Locale): string {
	if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) return DASH;
	const digits = String(bytes).replace(/\..*$/, "");
	if (digits.length <= 3) {
		return `${formatters[locale].integer.format(Number(digits))}${NBSP}B`;
	}
	if (digits.length <= 6) {
		const kb = Number(`${digits.slice(0, -3)}.${digits.slice(-3)}`);
		const formatted =
			digits.length === 6 ? formatters[locale].integer.format(kb) : formatters[locale].decimal.format(kb);
		return `${formatted}${NBSP}kB`;
	}
	const mb = Number(`${digits.slice(0, -6)}.${digits.slice(-6)}`);
	return `${formatters[locale].decimal.format(mb)}${NBSP}MB`;
}
