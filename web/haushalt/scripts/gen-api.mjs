// Generate or verify src/lib/api/schema.d.ts from spec/api/haushalt.openapi.yaml.
// Runs openapi-typescript and formats the result with Biome so the committed
// file stays byte-identical to a fresh generation and passes `biome check`.

import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const specPath = path.resolve(pkgRoot, "../../spec/api/haushalt.openapi.yaml");
const outPath = path.resolve(pkgRoot, "src/lib/api/schema.d.ts");
const binDir = path.resolve(pkgRoot, "node_modules/.bin");

const checkOnly = process.argv.includes("--check");

const raw = execFileSync(path.join(binDir, "openapi-typescript"), [specPath], {
	cwd: pkgRoot,
	encoding: "utf8",
	maxBuffer: 10 * 1024 * 1024,
});

const formatted = execFileSync(path.join(binDir, "biome"), ["format", "--stdin-file-path", outPath], {
	cwd: pkgRoot,
	input: raw,
	encoding: "utf8",
	maxBuffer: 10 * 1024 * 1024,
});

if (checkOnly) {
	let current = "";
	try {
		current = readFileSync(outPath, "utf8");
	} catch {
		console.error(`Missing generated schema at ${path.relative(pkgRoot, outPath)}; run "pnpm run gen:api".`);
		process.exit(1);
	}
	if (current !== formatted) {
		console.error(
			`${path.relative(pkgRoot, outPath)} is out of date with ${path.relative(pkgRoot, specPath)}; run "pnpm run gen:api".`,
		);
		process.exit(1);
	}
	process.exit(0);
}

mkdirSync(path.dirname(outPath), { recursive: true });
writeFileSync(outPath, formatted, "utf8");
