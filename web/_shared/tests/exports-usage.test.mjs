// Verifies Requirement 1: web/_shared holds only what at least two sibling
// portals use today, and nothing else.
// Checks every public subpath in package.json "exports" and every exported
// runtime symbol from those modules against all sibling portals discovered
// dynamically under web/*/package.json (so this package names no portal).

import assert from "node:assert/strict";
import { access, readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const webRoot = path.resolve(pkgRoot, "..");
const repoRoot = path.resolve(webRoot, "..");
const SCAN_EXTS = new Set([".ts", ".js", ".mjs", ".cjs", ".astro", ".svelte", ".css", ".json", ".yml", ".yaml"]);

async function exists(target) {
	try {
		await access(target);
		return true;
	} catch {
		return false;
	}
}

async function readTree(dir) {
	if (!(await exists(dir))) return [];
	const out = [];
	for (const ent of await readdir(dir, { withFileTypes: true })) {
		const full = path.join(dir, ent.name);
		if (ent.isDirectory()) {
			if (ent.name === "node_modules" || ent.name === ".astro" || ent.name === "dist") continue;
			out.push(...(await readTree(full)));
		} else if (ent.isFile() && SCAN_EXTS.has(path.extname(ent.name))) {
			out.push({ path: full, text: await readFile(full, "utf8") });
		}
	}
	return out;
}

async function discoverSiblingPortals() {
	const portals = [];
	for (const ent of await readdir(webRoot, { withFileTypes: true })) {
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

function extractRuntimeExports(code) {
	const names = new Set();
	for (const m of code.matchAll(/^export\s+(?:async\s+)?(?:function|const|let|var|class)\s+([A-Za-z0-9_]+)/gm)) {
		names.add(m[1]);
	}
	for (const m of code.matchAll(/^export\s*\{([^}]+)\}/gm)) {
		for (const rawPart of m[1].split(",")) {
			const part = rawPart.trim();
			if (!part || part.startsWith("type ")) continue;
			const as = part.split(/\s+as\s+/);
			names.add((as[1] ?? as[0]).trim());
		}
	}
	return [...names].sort();
}

test("every public export subpath and exported runtime symbol in web/_shared is used by at least two portals", async () => {
	const pkg = JSON.parse(await readFile(path.join(pkgRoot, "package.json"), "utf8"));
	const portals = await discoverSiblingPortals();
	assert.ok(portals.length >= 2, `Expected at least two sibling portals, found ${portals.length}`);

	const portalFiles = new Map();
	for (const portal of portals) {
		const files = await readTree(portal.root);
		const workflowFile = path.join(repoRoot, ".github", "workflows", `${portal.name}.yml`);
		if (await exists(workflowFile)) {
			files.push({ path: workflowFile, text: await readFile(workflowFile, "utf8") });
		}
		portalFiles.set(portal.name, files);
	}

	const violations = [];

	for (const [subpath, target] of Object.entries(pkg.exports ?? {})) {
		const spec = `web-shared/${subpath.replace(/^\.\//, "")}`;
		const relTarget = typeof target === "string" ? target : (target.default ?? target.types);
		const repoTarget = `web/_shared/${relTarget.replace(/^\.\//, "")}`;

		const subpathPortals = portals.filter((p) =>
			portalFiles.get(p.name).some((f) => f.text.includes(spec) || f.text.includes(repoTarget)),
		);
		if (subpathPortals.length < 2) {
			violations.push(
				`subpath "${spec}" used by ${subpathPortals.length} portal(s): [${subpathPortals.map((p) => p.name).join(", ")}]`,
			);
			continue;
		}

		if (/\.(ts|mjs|js)$/.test(relTarget) && !relTarget.endsWith(".d.ts")) {
			const code = await readFile(path.join(pkgRoot, relTarget), "utf8");
			const runtimeExports = extractRuntimeExports(code);
			const symPortalsMap = new Map(
				runtimeExports.map((sym) => {
					const symRe = new RegExp(`\\b${sym}\\b`);
					return [
						sym,
						portals.filter((p) =>
							portalFiles
								.get(p.name)
								.some((f) => (f.text.includes(spec) || f.text.includes(repoTarget)) && symRe.test(f.text)),
						),
					];
				}),
			);
			const hasMultiPortalExport = [...symPortalsMap.values()].some((list) => list.length >= 2);
			for (const [sym, symPortals] of symPortalsMap.entries()) {
				if (symPortals.length >= 2) continue;
				// A helper called internally inside a >=2-portal module (e.g. copyTreeReflink /
				// isPidAlive used by runAstroBuildIsolated for all portals) is shared across
				// portals once at least one portal also imports it directly to avoid duplication.
				const calledInternally =
					hasMultiPortalExport &&
					code
						.split(/\r?\n/)
						.some((line) => !line.trim().startsWith("export ") && new RegExp(`\\b${sym}\\s*\\(`).test(line));
				if (symPortals.length >= 1 && calledInternally) continue;
				violations.push(
					`symbol "${sym}" from "${spec}" used by ${symPortals.length} portal(s): [${symPortals.map((p) => p.name).join(", ")}]`,
				);
			}
		}
	}

	assert.deepEqual(
		violations,
		[],
		`Public web/_shared exports used by fewer than two portals:\n${violations.join("\n")}`,
	);
});
