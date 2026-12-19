export interface SearchMatcher {
	normalizeSearchText(input: string): string;
	foldGermanDigraphs(normalized: string): string;
	matchesSearchQuery(haystack: string, query: string): boolean;
}

export function createSearchMatcher(): SearchMatcher;
