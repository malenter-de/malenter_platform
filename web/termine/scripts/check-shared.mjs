// Verify that every import from web/haushalt/src/ passes through web/termine/src/shared/
// and never appears anywhere else under web/termine/src/.

import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const SOURCE_EXTS = new Set([".ts", ".js", ".mjs", ".astro", ".svelte", ".css"]);
const HAUSHALT_IMPORT_RE =
	/(?:from\s+["'][^"']*haushalt[^"']*["']|import\s+["'][^"']*haushalt[^"']*["']|@import\s+["'][^"']*haushalt[^"']*["']|import\s*\(\s*["'][^"']*haushalt[^"']*["']\s*\)|url\(\s*["']?[^)"']*haushalt[^)"']*["']?\s*\))/g;

/** Find any direct import of web/haushalt outside src/shared/. */
export function findSharedBoundaryViolations(srcRoot = path.join(pkgRoot, "src")) {
	const violations = [];
	const sharedDir = path.resolve(srcRoot, "shared");
	for (const rel of readdirSync(srcRoot, { recursive: true }).sort()) {
		const full = path.resolve(srcRoot, rel);
		if (full === sharedDir || full.startsWith(sharedDir + path.sep)) continue;
		if (!SOURCE_EXTS.has(path.extname(full))) continue;
		const text = readFileSync(full, "utf8");
		const lines = text.split(/\r?\n/);
		for (let i = 0; i < lines.length; i += 1) {
			const line = lines[i];
			const trimmed = line.trim();
			if (trimmed.startsWith("//") || trimmed.startsWith("/*") || trimmed.startsWith("*")) continue;
			HAUSHALT_IMPORT_RE.lastIndex = 0;
			if (HAUSHALT_IMPORT_RE.test(line)) {
				violations.push(`src/${rel.split(path.sep).join("/")}:${i + 1}: imports from haushalt outside src/shared/`);
			}
		}
	}
	return violations;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
	const violations = findSharedBoundaryViolations();
	if (violations.length > 0) {
		console.error("Shared boundary violations (import from web/haushalt/src/ only via src/shared/):");
		for (const v of violations) console.error(`  ${v}`);
		process.exit(1);
	}
}
