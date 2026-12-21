// Pure helpers for single-source OpenAPI 3.1 YAML specifications:
// - `bindOpenApiFrozenServer` binds the top-level `servers:` block to the
//   active release's concrete frozen prefix at build time so every frozen path
//   (`x-frozen: true`, and `x-frozen: when-supplemented` for supplemented plan
//   years) resolves directly (`server.url + path + ".json"`).
// - `isOperationFrozen` decides whether an operation's `x-frozen` value is
//   frozen for a given plan context (treating `when-supplemented` as frozen
//   whenever `Plan.supplements` is non-empty).

const SERVERS_BLOCK_RE = /^servers:\r?\n(?:(?:[ \t]+.*|)\r?\n)*/m;

/**
 * Whether an OpenAPI operation's `x-frozen` marker means its answer is written
 * out as a static JSON file for the given context:
 * - `true`: always frozen.
 * - `"when-supplemented"`: frozen for every plan year whose `Plan.supplements`
 *   is non-empty.
 * - anything else (`false`, omitted): running server only.
 */
export function isOperationFrozen(xFrozen: unknown, options?: { hasSupplements?: boolean }): boolean {
	if (xFrozen === true) return true;
	if (xFrozen === "when-supplemented") return Boolean(options?.hasSupplements);
	return false;
}

/**
 * Replace the top-level `servers:` block of an OpenAPI YAML document with the
 * active release's concrete frozen API prefix (and the `/` running-server
 * fallback), preserving all other sections verbatim.
 */
export function bindOpenApiFrozenServer(specYaml: string, frozenServerUrl: string, releaseLabel: string): string {
	if (!SERVERS_BLOCK_RE.test(specYaml)) {
		throw new Error("OpenAPI specification is missing a top-level `servers:` block.");
	}
	const cleanUrl = frozenServerUrl.replace(/\/+$/, "");
	const replacement = [
		"servers:",
		`  - url: ${cleanUrl}`,
		`    description: "Frozen release ${releaseLabel} answers served as static JSON files (append \`.json\` to any \`x-frozen: true\` path, and to \`x-frozen: when-supplemented\` paths for supplemented plan years)."`,
		"  - url: /",
		"    description: A running read-API server, wherever this document is served from.",
		"",
	].join("\n");
	return specYaml.replace(SERVERS_BLOCK_RE, replacement);
}
