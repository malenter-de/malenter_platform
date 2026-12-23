// Shared axe-core bundle locator for live Chromium accessibility tests.
// Resolves an explicit AXE_CORE_PATH override first (failing loudly if set to a
// nonexistent path), then repo-local node_modules, then the machine's shared
// review bundle. When REQUIRE_AXE=1 is set and no bundle is found, throws an
// error instead of letting a test skip silently.

import { existsSync } from "node:fs";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(here, "../..");

export const DEFAULT_AXE_PATHS = [
	path.join(pkgRoot, "node_modules/axe-core/axe.min.js"),
	path.resolve(pkgRoot, "../node_modules/axe-core/axe.min.js"),
	"/var/tmp/malenter-review-a11y/tool/node_modules/axe-core/axe.min.js",
];

/**
 * Resolve the path to `axe.min.js`.
 *
 * @param {{ env?: Record<string, string | undefined>; fallbackPaths?: readonly string[] }} [opts]
 * @returns {string | null}
 */
export function resolveAxeCorePath(opts = {}) {
	const env = opts.env ?? process.env;
	const fallbackPaths = opts.fallbackPaths ?? DEFAULT_AXE_PATHS;
	const explicit = env.AXE_CORE_PATH?.trim();
	if (explicit) {
		if (!existsSync(explicit)) {
			throw new Error(`AXE_CORE_PATH is set to "${explicit}", but that file does not exist.`);
		}
		return explicit;
	}
	for (const candidate of fallbackPaths) {
		if (existsSync(candidate)) return candidate;
	}
	if (env.REQUIRE_AXE === "1") {
		throw new Error(
			`REQUIRE_AXE=1 is set, but no axe-core bundle was found (checked: ${fallbackPaths.join(", ") || "none"}).`,
		);
	}
	return null;
}

/**
 * Load `axe.min.js` source text, or return `null` when unavailable and not required.
 *
 * @param {{ env?: Record<string, string | undefined>; fallbackPaths?: readonly string[] }} [opts]
 * @returns {Promise<{ path: string; source: string } | null>}
 */
export async function loadAxeCoreSource(opts = {}) {
	const resolved = resolveAxeCorePath(opts);
	if (!resolved) return null;
	return { path: resolved, source: await readFile(resolved, "utf8") };
}
