// Runs `unit` (function tests) or `built` (site-building/browser tests) via web-shared.

import path from "node:path";
import { fileURLToPath } from "node:url";
import { needsBuiltSite, runPortalTests, splitTests as splitPortalTests } from "web-shared/scripts/run-tests";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

export { needsBuiltSite };

export function splitTests(testsDir = path.join(pkgRoot, "tests")) {
	return splitPortalTests(testsDir);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
	runPortalTests({ scriptUrl: import.meta.url });
}
