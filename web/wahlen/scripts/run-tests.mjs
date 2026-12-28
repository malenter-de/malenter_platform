// Runs either fast unit tests (`unit`) or site-building/browser tests (`built`).

import { spawnSync } from "node:child_process";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const testsRoot = path.join(root, "tests");
const mode = process.argv[2];

if (mode !== "unit" && mode !== "built") {
	console.error("Usage: node scripts/run-tests.mjs unit|built");
	process.exit(2);
}

const isBuiltTest = (filePath) => /helpers\/(?:build|chrome)\.mjs/.test(readFileSync(filePath, "utf8"));

const selected = readdirSync(testsRoot)
	.filter((name) => name.endsWith(".test.mjs"))
	.sort()
	.map((name) => path.join(testsRoot, name))
	.filter((filePath) => (mode === "built" ? isBuiltTest(filePath) : !isBuiltTest(filePath)));

if (selected.length === 0) {
	console.error(`No ${mode} test files found under ${testsRoot}`);
	process.exit(1);
}

// Parallel builds share Vite's cache in node_modules. Filled once before they start, none
// writes to it; filled by two at once, one fails with ENOTEMPTY (CI, 2026-12-28).
if (mode === "built") {
	const warmUp = spawnSync(path.join(root, "node_modules/.bin/astro"), ["sync"], { cwd: root, stdio: "inherit" });
	if (warmUp.status !== 0) process.exit(warmUp.status ?? 1);
}
const run = spawnSync(process.execPath, ["--test", "--test-concurrency=4", "--test-timeout=300000", ...selected], {
	cwd: root,
	stdio: "inherit",
});
process.exit(run.status ?? 1);
