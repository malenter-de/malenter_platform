// Number and date formatting for German readers using Intl (de-DE).
// Visitor-facing unit abbreviations ("Mio.", "Tsd.", "Mrd.") and locale "de-DE"
// are German because the portal's pages are read in German (AGENTS.md).

const NBSP = "\u00A0";

const exactEuroFormat = new Intl.NumberFormat("de-DE", {
	style: "currency",
	currency: "EUR",
	maximumFractionDigits: 0,
});

const signedExactEuroFormat = new Intl.NumberFormat("de-DE", {
	style: "currency",
	currency: "EUR",
	maximumFractionDigits: 0,
	signDisplay: "exceptZero",
});

const integerFormat = new Intl.NumberFormat("de-DE", {
	maximumFractionDigits: 0,
});

const signedIntegerFormat = new Intl.NumberFormat("de-DE", {
	maximumFractionDigits: 0,
	signDisplay: "exceptZero",
});

const oneDecimalFormat = new Intl.NumberFormat("de-DE", {
	minimumFractionDigits: 1,
	maximumFractionDigits: 1,
});

const signedOneDecimalFormat = new Intl.NumberFormat("de-DE", {
	minimumFractionDigits: 1,
	maximumFractionDigits: 1,
	signDisplay: "exceptZero",
});

const percentFormat = new Intl.NumberFormat("de-DE", {
	style: "percent",
	minimumFractionDigits: 1,
	maximumFractionDigits: 1,
});

const signedPercentFormat = new Intl.NumberFormat("de-DE", {
	style: "percent",
	minimumFractionDigits: 1,
	maximumFractionDigits: 1,
	signDisplay: "exceptZero",
});

const dateFormat = new Intl.DateTimeFormat("de-DE", {
	day: "numeric",
	month: "long",
	year: "numeric",
	timeZone: "Europe/Berlin",
});

function normalizeZero(value: number): number {
	return Object.is(value, -0) || value === 0 ? 0 : value;
}

function formatShortImpl(amount: number, signed: boolean): string {
	const value = normalizeZero(amount);
	const abs = Math.abs(value);

	if (abs < 10_000) {
		return signed ? signedExactEuroFormat.format(value) : exactEuroFormat.format(value);
	}

	const dec = signed ? signedOneDecimalFormat : oneDecimalFormat;
	const int = signed ? signedIntegerFormat : integerFormat;

	// Promote near-boundary values so e.g. 999,600 prints "1,0 Mio. €" instead of "1.000 Tsd. €".
	if (abs >= 1_000_000_000 || Math.round(abs / 100_000) >= 10_000) {
		return `${dec.format(value / 1_000_000_000)}${NBSP}Mrd.${NBSP}€`;
	}
	if (abs >= 1_000_000 || Math.round(abs / 1_000) >= 1_000) {
		return `${dec.format(value / 1_000_000)}${NBSP}Mio.${NBSP}€`;
	}
	return `${int.format(value / 1_000)}${NBSP}Tsd.${NBSP}€`;
}

/** Exact whole-euro form, e.g. "31.156.300 €". */
export function formatEuroExact(amount: number): string {
	return exactEuroFormat.format(normalizeZero(amount));
}

/** Short euro form for headlines and lists: "31,2 Mio. €", "845 Tsd. €", exact below 10,000. */
export function formatEuroShort(amount: number): string {
	return formatShortImpl(amount, false);
}

/** Share as a German percentage from a fraction in [0, 1], e.g. 0.35 -> "35,0 %". */
export function formatShare(share: number): string {
	return percentFormat.format(normalizeZero(share));
}

/** Signed change in short euro form, e.g. "+500 Tsd. €", "-2,4 Mio. €", "0 €". */
export function formatSignedChange(amount: number): string {
	return formatShortImpl(amount, true);
}

/** Signed change in exact whole-euro form, e.g. "+500.000 €", "-500.000 €", "0 €". */
export function formatSignedChangeExact(amount: number): string {
	return signedExactEuroFormat.format(normalizeZero(amount));
}

/** Signed change as a German percentage from a fraction, e.g. 0.042 -> "+4,2 %", 0 -> "0,0 %". */
export function formatSignedShareChange(delta: number): string {
	return signedPercentFormat.format(normalizeZero(delta));
}

/** Format an ISO 8601 date-time string as a German calendar date. */
export function formatDate(isoTimestamp: string): string {
	const parsed = new Date(isoTimestamp);
	if (Number.isNaN(parsed.getTime())) {
		throw new Error(`Invalid ISO timestamp "${isoTimestamp}"`);
	}
	return dateFormat.format(parsed);
}
