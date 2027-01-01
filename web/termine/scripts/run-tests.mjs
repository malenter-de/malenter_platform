// Runs `unit` or `built` calendar portal tests via web-shared.

import path from "node:path";
import { fileURLToPath } from "node:url";
import {
	needsBuiltSite as needsSharedBuiltSite,
	runPortalTests,
	splitTests as splitPortalTests,
} from "web-shared/scripts/run-tests";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const EXTRA_SLOW = /scripts\/preview\.mjs/;

/** Whether a test file holds time limits for the page itself (`perf-*.test.mjs`). */
export function isMeasurement(file) {
	return path.basename(file).startsWith("perf-");
}

export function needsBuiltSite(file, seen) {
	return needsSharedBuiltSite(file, { extraSlowPattern: EXTRA_SLOW, seen });
}

export function splitTests(testsDir = path.join(pkgRoot, "tests")) {
	return splitPortalTests(testsDir, { extraSlowPattern: EXTRA_SLOW });
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
	runPortalTests({ scriptUrl: import.meta.url, extraSlowPattern: EXTRA_SLOW });
}
