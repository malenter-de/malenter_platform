// Single-source pure JS search matcher factory with zero external references,
// shared between TypeScript build code (`search.ts`) and the inline progressive-
// enhancement script (`DirectorySearchScript.astro`, serialized via `.toString()`).

export function createSearchMatcher() {
	const normalizeSearchText = (input) =>
		String(input || "")
			.toLowerCase()
			.replaceAll("ß", "ss")
			.normalize("NFD")
			.replace(/[\u0300-\u036f]/g, "")
			.replace(/\s+/g, " ")
			.trim();

	const foldGermanDigraphs = (normalized) =>
		String(normalized || "")
			.replaceAll("ae", "a")
			.replaceAll("oe", "o")
			.replaceAll("ue", "u");

	const matchesSearchQuery = (haystack, query) => {
		const normQuery = normalizeSearchText(query);
		if (!normQuery) return true;
		const normHay = normalizeSearchText(haystack);
		if (!normHay) return false;
		const hayFolded = foldGermanDigraphs(normHay);
		for (const token of normQuery.split(" ")) {
			if (!token) continue;
			if (normHay.includes(token)) continue;
			if (token.length >= 3) {
				const folded = foldGermanDigraphs(token);
				if (normHay.includes(folded) || hayFolded.includes(folded)) continue;
			}
			return false;
		}
		return true;
	};

	return { normalizeSearchText, foldGermanDigraphs, matchesSearchQuery };
}
