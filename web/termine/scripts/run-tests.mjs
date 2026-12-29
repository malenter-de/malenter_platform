// Runs one half of the calendar portal's tests; the two halves together are all of them.
//
//   node scripts/run-tests.mjs unit    files that only call functions (seconds)
//   node scripts/run-tests.mjs built   files that build the site or open a browser (minutes)

import { spawnSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const NAMES_SLOW_HELPER = /(?:helpers|\.)\/(?:build|chrome)\.mjs|scripts\/preview\.mjs/;
const HELPER_IMPORT = /["'](\.\/(?:helpers\/)?[\w-]+\.mjs)["']/g;

/** Whether a test file, or a helper it imports, names the site builder, preview or browser. */
export function needsBuiltSite(file, seen = new Set()) {
	if (seen.has(file) || !existsSync(file)) return false;
	seen.add(file);
	const source = readFileSync(file, "utf8");
	if (NAMES_SLOW_HELPER.test(source)) return true;
	return [...source.matchAll(HELPER_IMPORT)].some(([, spec]) =>
		needsBuiltSite(path.resolve(path.dirname(file), spec), seen),
	);
}

/** Whether a test file holds time limits for the page itself (`perf-*.test.mjs`). */
export function isMeasurement(file) {
	return path.basename(file).startsWith("perf-");
}

/** Every test file, sorted into the two halves. */
export function splitTests(testsDir = path.join(pkgRoot, "tests")) {
	const halves = { unit: [], built: [] };
	if (!existsSync(testsDir)) return halves;
	for (const rel of readdirSync(testsDir, { recursive: true }).sort()) {
		if (!rel.endsWith(".test.mjs")) continue;
		const file = path.join(testsDir, rel);
		halves[needsBuiltSite(file) ? "built" : "unit"].push(file);
	}
	return halves;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
	const files = splitTests()[process.argv[2]];
	if (!files?.length) {
		console.error("usage: node scripts/run-tests.mjs unit|built");
		process.exit(2);
	}
	// Parallel builds share Vite's cache in node_modules. Filled once before they start, none
	// writes to it; filled by two at once, one fails with ENOTEMPTY (CI, 2026-12-28).
	if (process.argv[2] === "built") {
		const warmUp = spawnSync(path.join(pkgRoot, "node_modules/.bin/astro"), ["sync"], {
			cwd: pkgRoot,
			stdio: "inherit",
		});
		if (warmUp.status !== 0) process.exit(warmUp.status ?? 1);
	}
	// How fast the page answers is measured last and alone: beside three other tests it
	// measures them as well (CI, 2026-12-29).
	const measuring = files.filter(isMeasurement);
	const others = files.filter((file) => !isMeasurement(file));
	let status = 0;
	for (const [group, atOnce] of [
		[others, 4],
		[measuring, 1],
	]) {
		if (group.length === 0) continue;
		const res = spawnSync(process.execPath, ["--test", `--test-concurrency=${atOnce}`, ...group], {
			cwd: pkgRoot,
			stdio: "inherit",
		});
		status ||= res.status ?? 1;
	}
	process.exit(status);
}
