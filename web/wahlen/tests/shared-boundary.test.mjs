// Verifies that web/wahlen imports shared modules through web-shared instead of
// copying verbatim blocks from web/_shared/ or web/haushalt/.
// Refuses any block of >= 8 consecutive normalized non-blank lines shared
// between web/wahlen/{src,scripts} and web/_shared/{src,scripts} or web/haushalt/{src,scripts}.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const sharedRoot = path.resolve(pkgRoot, "../_shared");
const haushaltRoot = path.resolve(pkgRoot, "../haushalt");
const SCAN_EXTS = new Set([".ts", ".js", ".mjs", ".astro", ".svelte", ".css"]);
const BLOCK_LEN = 8;

async function listFiles(dir) {
	const out = [];
	const entries = await readdir(dir, { withFileTypes: true });
	for (const ent of entries) {
		const full = path.join(dir, ent.name);
		if (ent.isDirectory()) {
			if (ent.name === "node_modules" || ent.name === ".astro" || ent.name === "dist") continue;
			out.push(...(await listFiles(full)));
		} else if (ent.isFile() && SCAN_EXTS.has(path.extname(ent.name)) && !ent.name.endsWith(".d.ts")) {
			out.push(full);
		}
	}
	return out.sort();
}

function normalizedLines(text) {
	return text
		.split(/\r?\n/)
		.map((l) => l.trim())
		.filter((l) => l.length > 0 && !l.startsWith("//") && !l.startsWith("/*") && !l.startsWith("*"));
}

test("web/wahlen shares no >= 8-line verbatim blocks with web/_shared or web/haushalt", async () => {
	const referenceSources = [
		{ label: "_shared", root: sharedRoot },
		{ label: "haushalt", root: haushaltRoot },
	];
	const wahlenFiles = [
		...(await listFiles(path.join(pkgRoot, "src"))),
		...(await listFiles(path.join(pkgRoot, "scripts"))),
	].filter((f) => !f.startsWith(path.join(pkgRoot, "src", "copy") + path.sep));

	// Index every 8-line window from web/_shared/{src,scripts} and web/haushalt/{src,scripts}.
	const referenceBlocks = new Map();
	for (const ref of referenceSources) {
		const refFiles = [
			...(await listFiles(path.join(ref.root, "src"))),
			...(await listFiles(path.join(ref.root, "scripts"))),
		];
		for (const rf of refFiles) {
			const lines = normalizedLines(await readFile(rf, "utf8"));
			const rel = `${ref.label}/${path.relative(ref.root, rf)}`;
			for (let i = 0; i <= lines.length - BLOCK_LEN; i++) {
				const key = lines.slice(i, i + BLOCK_LEN).join("\n");
				if (!referenceBlocks.has(key)) referenceBlocks.set(key, rel);
			}
		}
	}

	const hits = [];
	for (const wf of wahlenFiles) {
		const lines = normalizedLines(await readFile(wf, "utf8"));
		const rel = path.relative(pkgRoot, wf);
		let matched = 0;
		const sources = new Set();
		for (let i = 0; i <= lines.length - BLOCK_LEN; i++) {
			const key = lines.slice(i, i + BLOCK_LEN).join("\n");
			const src = referenceBlocks.get(key);
			if (src) {
				matched++;
				sources.add(src);
			}
		}
		if (matched > 0) {
			hits.push(`${rel}: ${matched} verbatim ${BLOCK_LEN}-line block(s) copied from ${[...sources].join(", ")}`);
		}
	}

	assert.deepEqual(hits, [], `Verbatim copies from web/_shared or web/haushalt found:\n${hits.join("\n")}`);
});

test("copy guard catches an 8-line verbatim block copied from web/_shared into web/wahlen", async () => {
	const tmpDir = await mkdtemp(path.join(os.tmpdir(), "wahlen-copy-guard-"));
	try {
		const sharedRoot = path.resolve(pkgRoot, "../_shared");
		await cp(path.join(sharedRoot, "src"), path.join(tmpDir, "_shared/src"), { recursive: true });
		await cp(path.join(sharedRoot, "scripts"), path.join(tmpDir, "_shared/scripts"), { recursive: true });
		await cp(path.join(haushaltRoot, "src"), path.join(tmpDir, "haushalt/src"), { recursive: true });
		await cp(path.join(haushaltRoot, "scripts"), path.join(tmpDir, "haushalt/scripts"), { recursive: true });
		await cp(path.join(pkgRoot, "src"), path.join(tmpDir, "wahlen/src"), { recursive: true });
		await cp(path.join(pkgRoot, "scripts"), path.join(tmpDir, "wahlen/scripts"), { recursive: true });
		await mkdir(path.join(tmpDir, "wahlen/tests"), { recursive: true });
		await cp(fileURLToPath(import.meta.url), path.join(tmpDir, "wahlen/tests/shared-boundary.test.mjs"));

		const frozenSrc = await readFile(path.join(sharedRoot, "src/lib/frozen.ts"), "utf8");
		const snippet = frozenSrc.split(/\r?\n/).slice(0, 40).join("\n");
		await writeFile(path.join(tmpDir, "wahlen/src/lib/copied-probe.ts"), `${snippet}\n`, "utf8");

		const childEnv = { ...process.env };
		delete childEnv.NODE_TEST_CONTEXT;
		delete childEnv.NODE_OPTIONS;
		const run = spawnSync(
			process.execPath,
			[
				"--test",
				"--test-name-pattern=^web/wahlen shares no",
				path.join(tmpDir, "wahlen/tests/shared-boundary.test.mjs"),
			],
			{ cwd: path.join(tmpDir, "wahlen"), encoding: "utf8", env: childEnv },
		);
		const combined = `${run.stdout ?? ""}\n${run.stderr ?? ""}`;
		assert.notEqual(
			run.status,
			0,
			`Expected shared-boundary copy guard to catch code copied from web/_shared/src/lib/frozen.ts:\n${combined}`,
		);
		assert.match(combined, /copied-probe\.ts/, `Expected copied-probe.ts in failure output:\n${combined}`);
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});
