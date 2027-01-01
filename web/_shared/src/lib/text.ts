// Small pure helpers shared by all portals: filling template strings (into plain
// text or tokens for localized spans) and extracting an external URL's host.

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

/** Extract the hostname of an external URL for visible host disclosure in link text. */
export function urlHost(rawUrl: string): string {
	try {
		return new URL(rawUrl).hostname || rawUrl;
	} catch {
		return rawUrl;
	}
}
