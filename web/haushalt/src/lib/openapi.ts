// Pure helpers for single-source OpenAPI 3.1 YAML specifications:
// - `bindOpenApiFrozenServer` binds the top-level `servers:` block to the
//   active release's concrete frozen prefix at build time so every frozen path
//   (`x-frozen: true`, and `x-frozen: when-supplemented` for supplemented plan
//   years) resolves directly (`server.url + path + ".json"`).
// - `isOperationFrozen` decides whether an operation's `x-frozen` value is
//   frozen for a given plan context (treating `when-supplemented` as frozen
//   whenever `Plan.supplements` is non-empty).
// - `listOpenApiOperations` & `resolveSupplementedFrozenPaths` derive the
//   concrete frozen API paths of `x-frozen: when-supplemented` operations from
//   the OpenAPI document so `llms.txt` and `/daten/` stay in sync with the spec.

const SERVERS_BLOCK_RE = /^servers:\r?\n(?:(?:[ \t]+.*|)\r?\n)*/m;

export interface OpenApiOperation {
	path: string;
	operationId: string;
	summary: string;
	xFrozen: boolean | string | undefined;
}

export interface ResolvedOpenApiOperation {
	operationId: string;
	summary: string;
	pathTemplate: string;
	resolvedPath: string;
	lens?: string;
}

function parseScalarValue(raw: string): boolean | string {
	const trimmed = raw.trim();
	if (trimmed === "true") return true;
	if (trimmed === "false") return false;
	if ((trimmed.startsWith('"') && trimmed.endsWith('"')) || (trimmed.startsWith("'") && trimmed.endsWith("'"))) {
		return trimmed.slice(1, -1);
	}
	return trimmed;
}

/**
 * Extract top-level GET operations from the `paths:` section of an OpenAPI YAML
 * document without needing a runtime YAML dependency.
 */
export function listOpenApiOperations(specYaml: string): OpenApiOperation[] {
	const ops: OpenApiOperation[] = [];
	const lines = specYaml.split(/\r?\n/);
	let inPaths = false;
	let currentPath: string | null = null;
	let inGet = false;
	let opId = "";
	let summary = "";
	let xFrozen: boolean | string | undefined;

	const flush = () => {
		if (currentPath && inGet && opId) {
			ops.push({ path: currentPath, operationId: opId, summary, xFrozen });
		}
		inGet = false;
		opId = "";
		summary = "";
		xFrozen = undefined;
	};

	for (const line of lines) {
		if (/^paths:\s*$/.test(line)) {
			inPaths = true;
			continue;
		}
		if (inPaths && /^[A-Za-z0-9_-]+:/.test(line)) {
			flush();
			inPaths = false;
			currentPath = null;
			continue;
		}
		if (!inPaths) continue;

		const pathMatch = line.match(/^ {2}(\/[^:\s]*):\s*$/);
		if (pathMatch) {
			flush();
			currentPath = pathMatch[1];
			continue;
		}
		if (!currentPath) continue;

		if (/^ {4}get:\s*$/.test(line)) {
			flush();
			inGet = true;
			continue;
		}
		if (/^ {4}[a-z]+:\s*$/.test(line)) {
			flush();
			continue;
		}
		if (!inGet) continue;

		const fieldMatch = line.match(/^ {6}(operationId|summary|x-frozen):\s*(.+?)\s*$/);
		if (!fieldMatch) continue;
		const [, key, rawVal] = fieldMatch;
		if (key === "operationId") opId = String(parseScalarValue(rawVal));
		else if (key === "summary") summary = String(parseScalarValue(rawVal));
		else if (key === "x-frozen") xFrozen = parseScalarValue(rawVal);
	}
	flush();
	return ops;
}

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
 * Resolve every `x-frozen: when-supplemented` operation in `specYaml` for a
 * given plan year. Returns an empty list whenever `hasSupplements` is false.
 */
export function resolveSupplementedFrozenPaths(
	specYaml: string,
	params: {
		ars: string;
		planYear: number;
		lenses: readonly string[];
		hasSupplements: boolean;
	},
): ResolvedOpenApiOperation[] {
	const results: ResolvedOpenApiOperation[] = [];
	for (const op of listOpenApiOperations(specYaml)) {
		// Only select operations gated on supplements (never always-frozen `x-frozen: true` ones).
		if (isOperationFrozen(op.xFrozen, { hasSupplements: false })) continue;
		if (!isOperationFrozen(op.xFrozen, { hasSupplements: params.hasSupplements })) continue;
		const base = op.path.replace("{ars}", params.ars).replace("{plan_year}", String(params.planYear));
		if (base.includes("{lens}")) {
			for (const lens of params.lenses) {
				results.push({
					operationId: op.operationId,
					summary: op.summary,
					pathTemplate: op.path,
					resolvedPath: base.replace("{lens}", lens),
					lens,
				});
			}
		} else {
			results.push({
				operationId: op.operationId,
				summary: op.summary,
				pathTemplate: op.path,
				resolvedPath: base,
			});
		}
	}
	return results;
}

/**
 * Replace the top-level `servers:` block of an OpenAPI YAML document with the
 * active release's immutable labelled frozen API prefix, the fixed newest-release
 * prefix (when provided), and the `/` running-server fallback, preserving all
 * other sections verbatim.
 */
export function bindOpenApiFrozenServer(
	specYaml: string,
	frozenServerUrl: string,
	releaseLabel: string,
	latestServerUrl?: string,
): string {
	if (!SERVERS_BLOCK_RE.test(specYaml)) {
		throw new Error("OpenAPI specification is missing a top-level `servers:` block.");
	}
	const cleanUrl = frozenServerUrl.replace(/\/+$/, "");
	const latestLines = latestServerUrl
		? [
				`  - url: ${latestServerUrl.replace(/\/+$/, "")}`,
				'    description: "Fixed address for the newest release\'s frozen answers (same `.json` files, always updated to the latest release; cite the labelled address above for permanent references)."',
			]
		: [];
	const replacement = [
		"servers:",
		`  - url: ${cleanUrl}`,
		`    description: "Frozen release ${releaseLabel} answers served as static JSON files (append \`.json\` to any \`x-frozen: true\` path, and to \`x-frozen: when-supplemented\` paths for supplemented plan years). Cite this labelled address for permanent references because its contents never change."`,
		...latestLines,
		"  - url: /",
		"    description: A running read-API server, wherever this document is served from.",
		"",
	].join("\n");
	return specYaml.replace(SERVERS_BLOCK_RE, replacement);
}
