// Shared test tier runner for web portals.
//
//   node scripts/run-tests.mjs unit    files that only call functions (seconds)
//   node scripts/run-tests.mjs built   files that build the site or open a browser (minutes)
//
// A file belongs to `built` when it, or a helper it imports, names the site
// builder, the browser helper, `astro`, or an optional portal-specific slow helper.
// Measurement files (`perf-*.test.mjs`) run last and alone so parallel load does
// not skew their numbers.

import { spawnSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { patience } from "../testing/timeout.mjs";

export const DEFAULT_SLOW_HELPER_RE =
	/(?:helpers|\.)\/(?:build|chrome)\.mjs|web-shared\/testing\/(?:build|chrome)\b|\bfrom\s+["']astro["']/;
const HELPER_IMPORT = /["'](\.\/(?:helpers\/)?[\w-]+\.mjs)["']/g;

/** Whether a test file, or a helper it imports, names a site builder, browser, or extra slow helper. */
export function needsBuiltSite(file, { extraSlowPattern = null, seen = new Set() } = {}) {
	if (seen.has(file) || !existsSync(file)) return false;
	seen.add(file);
	const source = readFileSync(file, "utf8");
	if (DEFAULT_SLOW_HELPER_RE.test(source)) return true;
	if (extraSlowPattern?.test(source)) return true;
	return [...source.matchAll(HELPER_IMPORT)].some(([, spec]) =>
		needsBuiltSite(path.resolve(path.dirname(file), spec), { extraSlowPattern, seen }),
	);
}

/** Whether a test file holds time limits for the page itself (`perf-*.test.mjs`). */
export function isMeasurement(file) {
	return path.basename(file).startsWith("perf-");
}

/** Every `*.test.mjs` file under `testsDir`, sorted into `unit` and `built`. */
export function splitTests(testsDir, { extraSlowPattern = null } = {}) {
	const halves = { unit: [], built: [] };
	if (!existsSync(testsDir)) return halves;
	for (const rel of readdirSync(testsDir, { recursive: true }).sort()) {
		if (!rel.endsWith(".test.mjs")) continue;
		const file = path.join(testsDir, rel);
		halves[needsBuiltSite(file, { extraSlowPattern }) ? "built" : "unit"].push(file);
	}
	return halves;
}

/**
 * Run one portal's `unit` or `built` test tier when invoked as CLI.
 *
 * @param {{
 *   scriptUrl: string;
 *   mode?: string;
 *   extraSlowPattern?: RegExp | null;
 *   testTimeoutMs?: number | null;
 *   concurrency?: number;
 * }} options
 */
export function runPortalTests({
	scriptUrl,
	mode = process.argv[2],
	extraSlowPattern = null,
	testTimeoutMs = null,
	concurrency = 4,
}) {
	const pkgRoot = path.resolve(path.dirname(fileURLToPath(scriptUrl)), "..");
	const testsDir = path.join(pkgRoot, "tests");
	if (mode !== "unit" && mode !== "built") {
		console.error("usage: node scripts/run-tests.mjs unit|built");
		process.exit(2);
	}
	const files = splitTests(testsDir, { extraSlowPattern })[mode];
	if (!files?.length) {
		console.error(`No ${mode} test files found under ${testsDir}`);
		process.exit(1);
	}

	// Parallel builds share Vite's cache in node_modules. Filled once before they start, none
	// writes to it; filled by two at once, one fails with ENOTEMPTY (CI, 2026-12-28).
	if (mode === "built") {
		const warmUp = spawnSync(path.join(pkgRoot, "node_modules/.bin/astro"), ["sync"], {
			cwd: pkgRoot,
			env: { ...process.env, ASTRO_TELEMETRY_DISABLED: "1" },
			stdio: "inherit",
		});
		if (warmUp.status !== 0) process.exit(warmUp.status ?? 1);
	}

	const timeoutArgs = testTimeoutMs ? [`--test-timeout=${patience(testTimeoutMs)}`] : [];

	// How fast the page answers is measured last and alone: beside other tests it
	// measures them as well (CI, 2026-12-29).
	const measuring = files.filter(isMeasurement);
	const others = files.filter((file) => !isMeasurement(file));
	let status = 0;
	for (const [group, atOnce] of [
		[others, concurrency],
		[measuring, 1],
	]) {
		if (group.length === 0) continue;
		const res = spawnSync(process.execPath, ["--test", `--test-concurrency=${atOnce}`, ...timeoutArgs, ...group], {
			cwd: pkgRoot,
			stdio: "inherit",
		});
		status ||= res.status ?? 1;
	}
	process.exit(status);
}
