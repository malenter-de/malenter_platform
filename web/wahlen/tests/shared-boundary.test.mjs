// Verifies Requirement 3 (H3): web/wahlen imports budget-free assets through
// src/shared/ instead of copying verbatim blocks from web/haushalt/.
// Refuses any block of >= 8 consecutive normalized non-blank lines shared
// between web/wahlen/{src,scripts} (outside src/shared/) and web/haushalt/{src,scripts}.

import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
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

test("web/wahlen shares no >= 8-line verbatim blocks with web/haushalt (Req 3 / H3)", async () => {
	const haushaltFiles = [
		...(await listFiles(path.join(haushaltRoot, "src"))),
		...(await listFiles(path.join(haushaltRoot, "scripts"))),
	];
	const wahlenFiles = [
		...(await listFiles(path.join(pkgRoot, "src"))),
		...(await listFiles(path.join(pkgRoot, "scripts"))),
	].filter(
		(f) =>
			!f.startsWith(path.join(pkgRoot, "src", "shared") + path.sep) &&
			!f.startsWith(path.join(pkgRoot, "src", "copy") + path.sep),
	);

	// Index every 8-line window from web/haushalt/{src,scripts}.
	const haushaltBlocks = new Map();
	for (const hf of haushaltFiles) {
		const lines = normalizedLines(await readFile(hf, "utf8"));
		const rel = path.relative(haushaltRoot, hf);
		for (let i = 0; i <= lines.length - BLOCK_LEN; i++) {
			const key = lines.slice(i, i + BLOCK_LEN).join("\n");
			if (!haushaltBlocks.has(key)) haushaltBlocks.set(key, rel);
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
			const src = haushaltBlocks.get(key);
			if (src) {
				matched++;
				sources.add(src);
			}
		}
		if (matched > 0) {
			hits.push(
				`${rel}: ${matched} verbatim ${BLOCK_LEN}-line block(s) copied from haushalt/${[...sources].join(", ")}`,
			);
		}
	}

	assert.deepEqual(hits, [], `Verbatim copies from web/haushalt found:\n${hits.join("\n")}`);
});
