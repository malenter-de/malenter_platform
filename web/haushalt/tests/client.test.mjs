// Tests the frozen API client functions, error handling and the source-code boundary
// that keeps all filesystem/network/env access inside src/lib/api/.

import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import {
	getAccounts,
	getBudget,
	getLens,
	getPlan,
	getUnit,
	listBudgets,
	listDocuments,
	resolveMunicipality,
} from "../src/lib/api/index.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture/api");
const accountsFixtureRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const multiFixtureRoot = path.join(pkgRoot, "tests/fixture-multi/api");
const srcRoot = path.join(pkgRoot, "src");

async function withEnv(overrides, fn) {
	const previous = new Map();
	for (const [key, value] of Object.entries(overrides)) {
		previous.set(key, process.env[key]);
		if (value === undefined) {
			delete process.env[key];
		} else {
			process.env[key] = value;
		}
	}
	try {
		return await fn();
	} finally {
		for (const [key, value] of previous.entries()) {
			if (value === undefined) {
				delete process.env[key];
			} else {
				process.env[key] = value;
			}
		}
	}
}

async function withApiDir(value, fn) {
	return withEnv({ HAUSHALT_API_DIR: value, HAUSHALT_ARS: undefined }, fn);
}

test("every frozen operation reads its answer from HAUSHALT_API_DIR", async () => {
	await withApiDir(fixtureRoot, async () => {
		const list = await listBudgets();
		assert.equal(list.budgets[0].area.ars, "999990000000");

		const budget = await getBudget("999990000000");
		assert.equal(budget.area.name, "Musterstadt");
		assert.equal(budget.plans[0].plan_year, 2026);

		const docs = await listDocuments("999990000000");
		assert.equal(docs.documents.length, 2);
		assert.equal(docs.documents[0].plan_year, 2026);
		assert.equal(docs.documents[1].plan_year, 2025);

		const plan = await getPlan("999990000000", 2026);
		assert.equal(plan.units, 15);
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

	await withApiDir(accountsFixtureRoot, async () => {
		const accounts = await getAccounts("999990000000", 2025);
		assert.equal(accounts.fiscal_year, 2025);
		assert.equal(accounts.document.kind, "annual_accounts");
		assert.ok(accounts.result.length > 0);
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

test("resolveMunicipality selects the sole municipality, honors HAUSHALT_ARS, and fails naming available ones", async () => {
	// Single-municipality release without HAUSHALT_ARS selects the only one.
	await withEnv({ HAUSHALT_API_DIR: fixtureRoot, HAUSHALT_ARS: undefined }, async () => {
		const selected = await resolveMunicipality();
		assert.equal(selected.area.ars, "999990000000");
		assert.equal(selected.area.name, "Musterstadt");
	});

	// Single-municipality release with matching HAUSHALT_ARS succeeds.
	await withEnv({ HAUSHALT_API_DIR: fixtureRoot, HAUSHALT_ARS: "999990000000" }, async () => {
		const selected = await resolveMunicipality();
		assert.equal(selected.area.ars, "999990000000");
	});

	// Single-municipality release with unknown HAUSHALT_ARS fails naming the available municipality.
	await withEnv({ HAUSHALT_API_DIR: fixtureRoot, HAUSHALT_ARS: "999990000999" }, async () => {
		await assert.rejects(
			() => resolveMunicipality(),
			(err) => {
				assert.ok(err instanceof Error);
				assert.match(err.message, /HAUSHALT_ARS/);
				assert.match(err.message, /999990000999/);
				assert.match(err.message, /999990000000/);
				assert.match(err.message, /Musterstadt/);
				return true;
			},
		);
	});

	// Multi-municipality release with HAUSHALT_ARS selects the requested second municipality.
	await withEnv({ HAUSHALT_API_DIR: multiFixtureRoot, HAUSHALT_ARS: "999990000002" }, async () => {
		const selected = await resolveMunicipality();
		assert.equal(selected.area.ars, "999990000002");
		assert.equal(selected.area.name, "Nachbardorf");
	});

	// Multi-municipality release without HAUSHALT_ARS fails naming every municipality in the release.
	await withEnv({ HAUSHALT_API_DIR: multiFixtureRoot, HAUSHALT_ARS: undefined }, async () => {
		await assert.rejects(
			() => resolveMunicipality(),
			(err) => {
				assert.ok(err instanceof Error);
				assert.match(err.message, /HAUSHALT_ARS/);
				assert.match(err.message, /999990000000/);
				assert.match(err.message, /Musterstadt/);
				assert.match(err.message, /999990000002/);
				assert.match(err.message, /Nachbardorf/);
				return true;
			},
		);
	});

	// Multi-municipality release with unknown HAUSHALT_ARS fails naming every municipality in the release.
	await withEnv({ HAUSHALT_API_DIR: multiFixtureRoot, HAUSHALT_ARS: "999990000999" }, async () => {
		await assert.rejects(
			() => resolveMunicipality(),
			(err) => {
				assert.ok(err instanceof Error);
				assert.match(err.message, /HAUSHALT_ARS/);
				assert.match(err.message, /999990000000/);
				assert.match(err.message, /Musterstadt/);
				assert.match(err.message, /999990000002/);
				assert.match(err.message, /Nachbardorf/);
				return true;
			},
		);
	});
});

test("only src/lib/api/ may import fs/process, call fetch, or read env variables", async () => {
	const apiDir = path.join(srcRoot, "lib/api");
	const sourceFiles = await collectSourceFiles(srcRoot);
	const forbidden = [
		{ name: "fs import", pattern: /["'](?:node:)?fs(?:\/promises)?["']/ },
		{ name: "process import", pattern: /["'](?:node:)?process["']/ },
		{ name: "fetch call", pattern: /\bfetch\s*\(/ },
		{ name: "process.env access", pattern: /\bprocess\.env\b/ },
		{ name: "import.meta.env access", pattern: /\bimport\.meta\.env\b/ },
		{ name: "HAUSHALT_API_DIR reference", pattern: /\bHAUSHALT_API_DIR\b/ },
		{ name: "HAUSHALT_ARS reference", pattern: /\bHAUSHALT_ARS\b/ },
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
