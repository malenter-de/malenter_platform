// Generates src/lib/api/schema.d.ts from spec/api/wahlen.openapi.yaml and
// verifies it is current when invoked with --check.

import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const openapiBin = path.join(root, "node_modules/.bin/openapi-typescript");
const biomeBin = path.join(root, "node_modules/.bin/biome");
const contractFile = path.resolve(root, "../../spec/api/wahlen.openapi.yaml");
const targetFile = path.join(root, "src/lib/api/schema.d.ts");

const opts = { cwd: root, encoding: "utf8", maxBuffer: 16 * 1024 * 1024 };
const generated = execFileSync(openapiBin, [contractFile], opts);
const expected = execFileSync(biomeBin, ["format", "--stdin-file-path", targetFile], {
	...opts,
	input: generated,
});

if (process.argv.includes("--check")) {
	const actual = existsSync(targetFile) ? readFileSync(targetFile, "utf8") : null;
	if (actual !== expected) {
		console.error(`${path.relative(root, targetFile)} is out of sync with spec/api/wahlen.openapi.yaml.`);
		process.exit(1);
	}
	process.exit(0);
}

mkdirSync(path.dirname(targetFile), { recursive: true });
writeFileSync(targetFile, expected, "utf8");
