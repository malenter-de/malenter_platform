import assert from "node:assert/strict";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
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
		const names = (files) => files.map((f) => path.basename(f));
		const halves = splitTests(dir);
		assert.deepEqual(names(halves.built), ["a.test.mjs", "b.test.mjs", "c.test.mjs", "e.test.mjs"]);
		assert.deepEqual(names(halves.unit), ["d.test.mjs"]);
	} finally {
		await rm(dir, { recursive: true, force: true });
	}
});
