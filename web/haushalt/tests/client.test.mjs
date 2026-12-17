// Tests the frozen API client functions, error handling and the source-code boundary
// that keeps all filesystem/network/env access inside src/lib/api/.

import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { getBudget, getLens, getPlan, getUnit, listBudgets, listDocuments } from "../src/lib/api/index.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture/api");
const srcRoot = path.join(pkgRoot, "src");

async function withApiDir(value, fn) {
	const previous = process.env.HAUSHALT_API_DIR;
	if (value === undefined) {
		delete process.env.HAUSHALT_API_DIR;
	} else {
		process.env.HAUSHALT_API_DIR = value;
	}
	try {
		return await fn();
	} finally {
		if (previous === undefined) {
			delete process.env.HAUSHALT_API_DIR;
		} else {
			process.env.HAUSHALT_API_DIR = previous;
		}
	}
}

test("every frozen operation reads its answer from HAUSHALT_API_DIR", async () => {
	await withApiDir(fixtureRoot, async () => {
		const list = await listBudgets();
		assert.equal(list.budgets[0].area.ars, "999990000000");

		const budget = await getBudget("999990000000");
		assert.equal(budget.area.name, "Musterstadt");
		assert.equal(budget.plans[0].plan_year, 2026);

		const docs = await listDocuments("999990000000");
		assert.equal(docs.documents.length, 1);
		assert.equal(docs.documents[0].plan_year, 2026);

		const plan = await getPlan("999990000000", 2026);
		assert.equal(plan.units, 5);
		assert.deepEqual(plan.lenses, ["task", "department"]);

		const taskLens = await getLens("999990000000", 2026, "task");
		assert.equal(taskLens.lens, "task");
		assert.equal(taskLens.nodes[0].kind, "root");

		const deptLens = await getLens("999990000000", 2026, "department");
		assert.equal(deptLens.lens, "department");

		const unit = await getUnit("999990000000", 2026, "produktbudget-11101");
		assert.equal(unit.unit.name, "Gremien und Verwaltung");
		assert.equal(unit.tables.length, 2);
	});
});

test("missing HAUSHALT_API_DIR throws an error naming the variable without falling back", async () => {
	await withApiDir(undefined, async () => {
		await assert.rejects(() => listBudgets(), /HAUSHALT_API_DIR/);
	});
	await withApiDir("   ", async () => {
		await assert.rejects(() => getBudget("999990000000"), /HAUSHALT_API_DIR/);
	});
});

test("missing frozen answer file throws an error naming the file path", async () => {
	await withApiDir(fixtureRoot, async () => {
		await assert.rejects(
			() => getPlan("999990000000", 1999),
			(err) => {
				assert.ok(err instanceof Error);
				assert.match(err.message, /v1\/budget\/999990000000\/plans\/1999\.json/);
				return true;
			},
		);
	});
});

test("invalid path parameters are rejected before reading the filesystem", async () => {
	await withApiDir(fixtureRoot, async () => {
		await assert.rejects(() => getBudget("../etc"), /Invalid ARS/);
		await assert.rejects(() => getUnit("999990000000", 2026, "../secret"), /Invalid unit slug/);
	});
});

async function collectSourceFiles(dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const fullPath = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectSourceFiles(fullPath)));
		} else if (entry.isFile() && /\.(ts|js|mjs|cjs|astro|svelte)$/.test(entry.name)) {
			files.push(fullPath);
		}
	}
	return files;
}

test("only src/lib/api/ may import node:fs, call fetch or read HAUSHALT_API_DIR", async () => {
	const apiDir = path.join(srcRoot, "lib/api");
	const sourceFiles = await collectSourceFiles(srcRoot);
	const forbidden = [
		{ name: "node:fs import", pattern: /["']node:fs(?:\/promises)?["']/ },
		{ name: "fetch call", pattern: /\bfetch\s*\(/ },
		{ name: "HAUSHALT_API_DIR reference", pattern: /\bHAUSHALT_API_DIR\b/ },
	];

	for (const filePath of sourceFiles) {
		if (filePath.startsWith(`${apiDir}${path.sep}`)) {
			continue;
		}
		const content = await readFile(filePath, "utf8");
		const rel = path.relative(pkgRoot, filePath);
		for (const rule of forbidden) {
			assert.equal(rule.pattern.test(content), false, `Forbidden ${rule.name} in ${rel}`);
		}
	}
});
