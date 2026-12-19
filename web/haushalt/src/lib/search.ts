// Case- and accent-insensitive text normalization and matching shared by
// directory filtering, topic synonym lookup, and DirectorySearchScript.astro
// (via search-core.js). Imports no catalogue or I/O.

import { createSearchMatcher } from "./search-core.js";

const shared = createSearchMatcher();

/**
 * Normalize text for case- and accent-insensitive search:
 * lowercases, folds German ß -> ss, strips Unicode combining diacritics
 * (ä -> a, ö -> o, ü -> u, é -> e), and collapses whitespace.
 */
export const normalizeSearchText: (input: string) => string = shared.normalizeSearchText;

/** Fold German vowel digraphs (ae -> a, oe -> o, ue -> u) so "baeder" <-> "Bäder". */
export const foldGermanDigraphs: (normalized: string) => string = shared.foldGermanDigraphs;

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
 * Return true when every whitespace-separated token in `query` matches
 * `haystack` (case- and accent-insensitive, including bidirectional German
 * umlaut digraphs such as "baeder" <-> "Bäder").
 */
export const matchesSearchQuery: (haystack: string, query: string) => boolean = shared.matchesSearchQuery;
