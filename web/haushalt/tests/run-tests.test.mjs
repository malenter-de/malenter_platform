import assert from "node:assert/strict";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import annotations from "../../ci-annotations.mjs";
import { splitTests } from "../scripts/run-tests.mjs";

test("every test file runs in exactly one half, sorted by the helpers it reaches", async () => {
	const dir = await mkdtemp(path.join(os.tmpdir(), "haushalt-split-"));
	try {
		await mkdir(path.join(dir, "helpers"));
		await writeFile(path.join(dir, "helpers/build.mjs"), "export const build = 1;\n");
		await writeFile(path.join(dir, "helpers/pages.mjs"), 'import { build } from "./build.mjs";\nexport { build };\n');
		await writeFile(path.join(dir, "helpers/plain.mjs"), "export const plain = 1;\n");
		await writeFile(path.join(dir, "a.test.mjs"), 'import { build } from "./helpers/build.mjs";\n');
		await writeFile(path.join(dir, "b.test.mjs"), 'const { x } = await import("./helpers/chrome.mjs");\n');
		await writeFile(path.join(dir, "c.test.mjs"), 'import { build } from "./helpers/pages.mjs";\n');
		await writeFile(path.join(dir, "e.test.mjs"), 'const helper = path.join(root, "tests/helpers/build.mjs");\n');
		await writeFile(path.join(dir, "d.test.mjs"), 'import { plain } from "./helpers/plain.mjs";\n');
		await writeFile(path.join(dir, "f.test.mjs"), 'import { build as astroBuild } from "astro";\n');
		const names = (files) => files.map((f) => path.basename(f));
		const halves = splitTests(dir);
		assert.deepEqual(names(halves.built), ["a.test.mjs", "b.test.mjs", "c.test.mjs", "e.test.mjs", "f.test.mjs"]);
		assert.deepEqual(names(halves.unit), ["d.test.mjs"]);
	} finally {
		await rm(dir, { recursive: true, force: true });
	}
});

test("no real unit test file runs an Astro build", () => {
	const halves = splitTests();
	const unitNames = halves.unit.map((f) => path.basename(f));
	const builtNames = halves.built.map((f) => path.basename(f));
	assert.ok(unitNames.includes("statement-shape.test.mjs"), "statement-shape.test.mjs stays in unit");
	assert.ok(builtNames.includes("statement-sections.test.mjs"), "statement-sections.test.mjs runs in built");
});

test("on GitHub a failed test becomes one annotation, its suite none", async () => {
	const events = [
		{ type: "test:pass", data: { name: "fine" } },
		{ type: "test:fail", data: { name: "inner 100%", details: { error: { cause: new Error("one\ntwo") } } } },
		{ type: "test:fail", data: { name: "outer", details: { error: { failureType: "subtestsFailed" } } } },
	];
	const out = [];
	for await (const line of annotations(events)) out.push(line.trim());
	assert.deepEqual(out, ["::error title=node --test::inner 100%25%0Aone%0Atwo"]);
});
