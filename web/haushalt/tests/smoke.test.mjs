// Here so the unit tier of the web package is never empty; the portal's
// own tests replace it (ROADMAP.md, package hh-web).
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";

test("the package names its scripts", async () => {
	const pkg = JSON.parse(await readFile(new URL("../package.json", import.meta.url), "utf8"));
	for (const script of ["build", "check", "fix", "test:unit"]) {
		assert.ok(pkg.scripts[script], script);
	}
});
