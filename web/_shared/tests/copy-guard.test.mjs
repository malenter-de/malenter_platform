// Copy guard across every sibling portal package under web/:
// refuses any block of >= 8 consecutive normalized non-blank lines copied
// verbatim from web/_shared/{src,scripts,testing} into any portal's
// {src,scripts,tests/helpers}.
// Portals are discovered dynamically from web/*/package.json so this package
// names no portal.

import assert from "node:assert/strict";
import { access, readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const webRoot = path.resolve(pkgRoot, "..");
const SCAN_EXTS = new Set([".ts", ".js", ".mjs", ".astro", ".svelte", ".css"]);
const BLOCK_LEN = 8;

async function exists(target) {
	try {
		await access(target);
		return true;
	} catch {
		return false;
	}
}

async function listFiles(dir) {
	if (!(await exists(dir))) return [];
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

async function discoverSiblingPortals() {
	const entries = await readdir(webRoot, { withFileTypes: true });
	const portals = [];
	for (const ent of entries) {
		if (!ent.isDirectory() || ent.name === "_shared" || ent.name === "node_modules" || ent.name.startsWith(".")) {
			continue;
		}
		const dir = path.join(webRoot, ent.name);
		if (await exists(path.join(dir, "package.json"))) {
			portals.push({ name: ent.name, root: dir });
		}
	}
	return portals.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
}

test("no sibling portal copies >= 8-line verbatim blocks from web/_shared/{src,scripts,testing}", async () => {
	const portals = await discoverSiblingPortals();
	assert.ok(portals.length >= 2, `Expected at least two sibling portals under web/, found ${portals.length}`);

	const sharedFiles = [
		...(await listFiles(path.join(pkgRoot, "src"))),
		...(await listFiles(path.join(pkgRoot, "scripts"))),
		...(await listFiles(path.join(pkgRoot, "testing"))),
	];
	const sharedBlocks = new Map();
	for (const sf of sharedFiles) {
		const lines = normalizedLines(await readFile(sf, "utf8"));
		const rel = path.relative(pkgRoot, sf);
		for (let i = 0; i <= lines.length - BLOCK_LEN; i++) {
			const key = lines.slice(i, i + BLOCK_LEN).join("\n");
			if (!sharedBlocks.has(key)) sharedBlocks.set(key, rel);
		}
	}

	const hits = [];
	for (const portal of portals) {
		const portalFiles = [
			...(await listFiles(path.join(portal.root, "src"))),
			...(await listFiles(path.join(portal.root, "scripts"))),
			...(await listFiles(path.join(portal.root, "tests", "helpers"))),
		].filter((f) => !f.startsWith(path.join(portal.root, "src", "copy") + path.sep));

		for (const pf of portalFiles) {
			const lines = normalizedLines(await readFile(pf, "utf8"));
			const rel = `${portal.name}/${path.relative(portal.root, pf)}`;
			let matched = 0;
			const sources = new Set();
			for (let i = 0; i <= lines.length - BLOCK_LEN; i++) {
				const src = sharedBlocks.get(lines.slice(i, i + BLOCK_LEN).join("\n"));
				if (src) {
					matched++;
					sources.add(src);
				}
			}
			if (matched > 0) {
				hits.push(
					`${rel}: ${matched} verbatim ${BLOCK_LEN}-line block(s) copied from _shared/${[...sources].join(", ")}`,
				);
			}
		}
	}

	assert.deepEqual(hits, [], `Verbatim copies from web/_shared found:\n${hits.join("\n")}`);
});
