// Generate or verify TypeScript types from all three OpenAPI contracts:
// - spec/api/haushalt.openapi.yaml -> src/lib/api/schema.d.ts
// - spec/api/bevoelkerung.openapi.yaml -> src/lib/api/population-schema.d.ts
// - spec/api/finanzstatistik.openapi.yaml -> src/lib/api/finance-stats-schema.d.ts
// Runs openapi-typescript and formats each output with Biome so committed files
// stay byte-identical to a fresh generation and pass `biome check`.

import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const binDir = path.resolve(pkgRoot, "node_modules/.bin");

const CONTRACTS = [
	{
		specPath: path.resolve(pkgRoot, "../../spec/api/haushalt.openapi.yaml"),
		outPath: path.resolve(pkgRoot, "src/lib/api/schema.d.ts"),
	},
	{
		specPath: path.resolve(pkgRoot, "../../spec/api/bevoelkerung.openapi.yaml"),
		outPath: path.resolve(pkgRoot, "src/lib/api/population-schema.d.ts"),
	},
	{
		specPath: path.resolve(pkgRoot, "../../spec/api/finanzstatistik.openapi.yaml"),
		outPath: path.resolve(pkgRoot, "src/lib/api/finance-stats-schema.d.ts"),
	},
];

const checkOnly = process.argv.includes("--check");
let hasMismatch = false;

for (const { specPath, outPath } of CONTRACTS) {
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
			hasMismatch = true;
			continue;
		}
		if (current !== formatted) {
			console.error(
				`${path.relative(pkgRoot, outPath)} is out of date with ${path.relative(pkgRoot, specPath)}; run "pnpm run gen:api".`,
			);
			hasMismatch = true;
		}
		continue;
	}

	mkdirSync(path.dirname(outPath), { recursive: true });
	writeFileSync(outPath, formatted, "utf8");
}

if (checkOnly && hasMismatch) {
	process.exit(1);
}
