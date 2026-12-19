// Pure helper that binds a single-source OpenAPI 3.1 YAML specification's
// top-level `servers:` block to the concrete frozen release prefix at build
// time so every `x-frozen: true` path resolves directly (`server.url + path + ".json"`).
// Preserves the rest of the YAML document byte-for-byte.

const SERVERS_BLOCK_RE = /^servers:\r?\n(?:(?:[ \t]+.*|)\r?\n)*/m;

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
		`    description: "Frozen release ${releaseLabel} answers served as static JSON files (append \`.json\` to any \`x-frozen: true\` path)."`,
		"  - url: /",
		"    description: A running read-API server, wherever this document is served from.",
		"",
	].join("\n");
	return specYaml.replace(SERVERS_BLOCK_RE, replacement);
}
