// Unit tests for Requirement 2 (dependency subset), Requirement 4 (one page list),
// L7 (single boundary check in scripts/project_checks.py), and run-tests.mjs tier splitting.

import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { isMeasurement } from "web-shared/scripts/run-tests";
import { splitTests } from "../scripts/run-tests.mjs";
import { PAGES } from "../src/i18n/pages.ts";

const here = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(here, "..");

test("L7: no duplicate weaker scripts/check-shared.mjs exists alongside the repo gate", () => {
	assert.equal(existsSync(path.join(pkgRoot, "scripts/check-shared.mjs")), false);
});

test("Requirement 4: single page list drives all locales and no page file exists twice", async () => {
	assert.ok(PAGES.length >= 3);
	for (const entry of PAGES) {
		assert.ok(entry.paths.de.startsWith("/"));
		assert.ok(entry.paths.en.startsWith("/en/"));
		assert.ok(entry.view.length > 0);
	}
	const pageFiles = (await readdir(path.join(pkgRoot, "src/pages"), { recursive: true })).sort();
	assert.deepEqual(pageFiles, ["404.astro", "[...slug].astro"]);
});

test("Requirement 2: web/termine has no dependency that web/haushalt does not have", async () => {
	const haushaltPkg = JSON.parse(await readFile(path.resolve(pkgRoot, "../haushalt/package.json"), "utf8"));
	const terminePkg = JSON.parse(await readFile(path.join(pkgRoot, "package.json"), "utf8"));
	const haushaltAll = { ...(haushaltPkg.dependencies ?? {}), ...(haushaltPkg.devDependencies ?? {}) };
	for (const section of ["dependencies", "devDependencies"]) {
		for (const [dep, ver] of Object.entries(terminePkg[section] ?? {})) {
			assert.ok(dep in haushaltAll, `web/termine adds dependency "${dep}" not present in web/haushalt`);
			assert.equal(ver, haushaltAll[dep], `dependency "${dep}" version must match web/haushalt`);
		}
	}
});

test("run-tests.mjs sorts unit and built test files cleanly", () => {
	const halves = splitTests(path.join(pkgRoot, "tests"));
	assert.ok(halves.unit.some((f) => f.endsWith("calendar-logic.test.mjs")));
	assert.ok(halves.unit.some((f) => f.endsWith("api-validation.test.mjs")));
	assert.ok(halves.unit.some((f) => f.endsWith("shared-boundary.test.mjs")));
	// Time limits of the page are measured apart from the tests that load the machine.
	assert.deepEqual(
		halves.built.filter(isMeasurement).map((f) => path.basename(f)),
		["perf-2000.test.mjs"],
	);
});

test("preview.mjs delegates static serving to web-shared/scripts/static-server without duplicating http.createServer", async () => {
	const previewSrc = await readFile(path.join(pkgRoot, "scripts", "preview.mjs"), "utf8");
	assert.match(previewSrc, /from\s+["']web-shared\/scripts\/static-server["']/);
	assert.doesNotMatch(previewSrc, /\bhttp\.createServer\b/);
	assert.doesNotMatch(previewSrc, /web-shared\/testing\b/);
});
