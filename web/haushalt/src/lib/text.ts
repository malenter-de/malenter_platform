// Small helpers for filling catalogue templates either into plain strings
// (for <title> and <meta>) or into tokens so official German strings can be
// wrapped in <span lang="de"> on English pages.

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

export function fill(text: string, values: Record<string, string | number>): string {
	return text.replace(/\{(\w+)\}/g, (match, key: string) => (key in values ? String(values[key]) : match));
}

export type TextToken = { kind: "text"; value: string } | { kind: "slot"; key: string };

export function tokenize(text: string): TextToken[] {
	const tokens: TextToken[] = [];
	let lastIndex = 0;
	for (const match of text.matchAll(/\{(\w+)\}/g)) {
		const index = match.index ?? 0;
		if (index > lastIndex) {
			tokens.push({ kind: "text", value: text.slice(lastIndex, index) });
		}
		tokens.push({ kind: "slot", key: match[1] });
		lastIndex = index + match[0].length;
	}
	if (lastIndex < text.length) {
		tokens.push({ kind: "text", value: text.slice(lastIndex) });
	}
	return tokens;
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
