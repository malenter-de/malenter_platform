// Unit tests for Requirement 3 (shared-import boundary), Requirement 4 (one page list),
// and scripts/run-tests.mjs tier splitting.

import assert from "node:assert/strict";
import { mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { findSharedBoundaryViolations } from "../scripts/check-shared.mjs";
import { splitTests } from "../scripts/run-tests.mjs";
import { PAGES } from "../src/i18n/pages.ts";

const here = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(here, "..");

test("Requirement 3: all imports from web/haushalt pass exclusively through src/shared/", async () => {
	assert.deepEqual(findSharedBoundaryViolations(path.join(pkgRoot, "src")), []);

	const tmp = await mkdtemp(path.join(os.tmpdir(), "termine-shared-"));
	try {
		await mkdir(path.join(tmp, "shared"), { recursive: true });
		await mkdir(path.join(tmp, "views"), { recursive: true });
		const okSpec = ["..", "..", "..", "haushalt", "src", "i18n", "locales.ts"].join("/");
		const badSpec = ["..", "..", "..", "haushalt", "src", "components", "BrandMark.astro"].join("/");
		await writeFile(path.join(tmp, "shared/ok.ts"), `export { locales } from "${okSpec}";\n`, "utf8");
		await writeFile(path.join(tmp, "views/bad.astro"), `---\nimport BrandMark from "${badSpec}";\n---\n`, "utf8");
		const violations = findSharedBoundaryViolations(tmp);
		assert.equal(violations.length, 1);
		assert.match(violations[0], /views\/bad\.astro/);
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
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
});
