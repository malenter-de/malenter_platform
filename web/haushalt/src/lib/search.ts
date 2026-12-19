// Case- and accent-insensitive text normalization and matching shared by
// directory filtering and topic synonym lookup. Imports no catalogue or I/O.

/**
 * Normalize text for case- and accent-insensitive search:
 * lowercases, folds German ß -> ss, strips Unicode combining diacritics
 * (ä -> a, ö -> o, ü -> u, é -> e), and collapses whitespace.
 */
export function normalizeSearchText(input: string): string {
	return input
		.toLowerCase()
		.replaceAll("ß", "ss")
		.normalize("NFD")
		.replace(/[\u0300-\u036f]/g, "")
		.replace(/\s+/g, " ")
		.trim();
}

/** Fold German vowel digraphs (ae -> a, oe -> o, ue -> u) so "baeder" matches "Bäder". */
export function foldGermanDigraphs(normalized: string): string {
	return normalized.replaceAll("ae", "a").replaceAll("oe", "o").replaceAll("ue", "u");
}

/**
 * Build a normalized searchable string from multiple optional terms
 * (name, code, dotless code, unit key, synonyms, context).
 */
export function buildSearchHaystack(parts: readonly (string | null | undefined)[]): string {
	const tokens = new Set<string>();
	for (const part of parts) {
		if (!part) continue;
		const norm = normalizeSearchText(part);
		if (norm) tokens.add(norm);
	}
	return [...tokens].join(" ");
}

/**
 * Return true when every whitespace-separated token in `query` matches the
 * pre-normalized `haystack` (case- and accent-insensitive, including German
 * umlaut digraphs such as "baeder" -> "bader").
 */
export function matchesSearchQuery(haystack: string, query: string): boolean {
	const normQuery = normalizeSearchText(query);
	if (!normQuery) return true;
	const normHay = normalizeSearchText(haystack);
	if (!normHay) return false;
	const hayDigraphs = foldGermanDigraphs(normHay);
	for (const token of normQuery.split(" ")) {
		if (!token) continue;
		if (normHay.includes(token)) continue;
		const folded = foldGermanDigraphs(token);
		if (folded !== token && (normHay.includes(folded) || hayDigraphs.includes(folded))) {
			continue;
		}
		return false;
	}
	return true;
}
