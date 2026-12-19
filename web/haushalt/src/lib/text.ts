// Small helpers for filling catalogue templates either into plain strings
// (for <title> and <meta>) or into tokens so official German strings can be
// wrapped in <span lang="de"> on English pages.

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
 * Normalize printed account labels for citizen-facing views: applies
 * `normalizePrintedLabel` and expands known 50-character GemHVO-Doppik
 * truncations (e.g. "… öffentlichen Sonderr" -> "… öffentlichen Sonderrechnungen").
 */
export function normalizeAccountLabel(text: string): string {
	return normalizePrintedLabel(text).replace(/\bSonderr\.?$/, "Sonderrechnungen");
}
