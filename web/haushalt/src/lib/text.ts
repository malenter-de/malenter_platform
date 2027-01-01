// Budget-portal text helpers: inline middot joining and normalization of
// printed municipal product-framework and account labels. Shared template
// helpers (`fill`, `tokenize`, `TextToken`) live in `web-shared/text`.

/** Non-breaking space + middot glued directly to the end of an inline part so "·" never starts or stands alone on a line. */
export const INLINE_SEP_GLUE = "\u00A0·";

/** Non-breaking space + middot + breaking space for joining inline plain-text parts. */
export const INLINE_SEP = "\u00A0· ";

/** Join non-empty inline text parts with a middot glued to the preceding part (`\u00A0· `). */
export function joinInlineParts(parts: readonly (string | null | undefined | false)[]): string {
	return parts
		.map((part) => (typeof part === "string" ? part.trim() : ""))
		.filter((part) => part.length > 0)
		.join(INLINE_SEP);
}

/** Replace any breakable space before a middot with a non-breaking space (`\u00A0· `). */
export function glueInlineMiddots(text: string): string {
	return text.replace(/[ \t\r\n]+·[ \t\r\n]+/g, INLINE_SEP);
}

/**
 * Normalize missing spaces carried over from printed product-framework names
 * (e.g. "Kur-und Badeeinrichtungen" -> "Kur- und Badeeinrichtungen",
 * "Soziale Einrichtungen(ohne …)" -> "Soziale Einrichtungen (ohne …)").
 */
export function normalizePrintedLabel(text: string): string {
	return text
		.trim()
		.replace(/(\p{L})-(und|oder)\b/gu, "$1- $2")
		.replace(/(\p{L})\((?![ens]\)|er\)|innen\))/gu, "$1 (")
		.replace(/\s{2,}/g, " ");
}

/**
 * Normalize printed account labels without guessing words cut off at the
 * 50-character field limit (truncation marking lives in `formatChartAccountLabel`
 * keyed by account number).
 */
export function normalizeAccountLabel(text: string): string {
	return normalizePrintedLabel(text);
}
