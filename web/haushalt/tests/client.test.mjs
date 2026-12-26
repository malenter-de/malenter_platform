// Tests the frozen API client functions, error handling and the source-code boundary
// that keeps all filesystem/network/env access inside src/lib/api/.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import * as apiExports from "../src/lib/api/index.ts";
import {
	getAccounts,
	getBudget,
	getFinanceStats,
	getFinanceStatsReleaseFileList,
	getLens,
	getPlan,
	getPopulation,
	getPopulationReleaseFileList,
	getSupplements,
	getUnit,
	listBudgets,
	listDocuments,
	listFinanceStatsAreas,
	listPopulationAreas,
	resolveMunicipality,
} from "../src/lib/api/index.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture/api");
const populationFixtureRoot = path.join(pkgRoot, "tests/fixture/population/api");
const financeStatsFixtureRoot = path.join(pkgRoot, "tests/fixture/finanzstatistik/api");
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
		assert.equal(docs.documents.length, 3);
		assert.equal(docs.documents[0].plan_year, 2026);
		assert.equal(docs.documents[0].kind, "budget_plan");
		assert.equal(docs.documents[1].plan_year, 2026);
		assert.equal(docs.documents[1].kind, "supplementary_budget");
		assert.equal(docs.documents[1].supplement, 1);
		assert.equal(docs.documents[2].plan_year, 2025);

		const plan = await getPlan("999990000000", 2026);
		assert.equal(plan.units, 15);
		assert.deepEqual(plan.lenses, ["task", "department"]);
		assert.equal(plan.supplements?.length, 1);

		const supplements = await getSupplements("999990000000");
		assert.equal(supplements.plans.length, 1);
		assert.equal(supplements.plans[0].plan_year, 2026);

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
		const row1 = accounts.result.find((r) => r.row === 1);
		assert.ok(row1 && row1.items.length === 3, "row 1 in accounts fixture must carry single-account items");
		const row2 = accounts.result.find((r) => r.row === 2);
		assert.deepEqual(row2?.items, []);
		const row28 = accounts.financial.find((r) => r.row === 28);
		assert.ok(row28 && row28.items.length === 1, "row 28 in accounts fixture must carry carryover item 7851000");
		assert.ok(
			accounts.financial.every(
				(r) => Array.isArray(r.items) && (r.row === 28 ? r.items.length === 1 : r.items.length === 0),
			),
		);
	});
});

test("getAccounts and web build stay compatible with an older frozen release without items", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "test-older-accounts-"));
	const olderApiDir = path.join(tmpRoot, "api");
	const distDir = path.join(tmpRoot, "dist");

	try {
		await cp(accountsFixtureRoot, olderApiDir, { recursive: true });
		for (const year of [2024, 2025]) {
			const accPath = path.join(olderApiDir, `v1/budget/999990000000/accounts/${year}.json`);
			const raw = JSON.parse(await readFile(accPath, "utf8"));
			for (const row of [...raw.result, ...raw.financial]) {
				delete row.items;
			}
			await writeFile(accPath, JSON.stringify(raw, null, "\t"), "utf8");
		}

		await withApiDir(olderApiDir, async () => {
			const acc2025 = await getAccounts("999990000000", 2025);
			assert.ok(acc2025.result.length > 0);
			assert.ok(acc2025.result.every((row) => Array.isArray(row.items) && row.items.length === 0));
			assert.ok(acc2025.financial.every((row) => Array.isArray(row.items) && row.items.length === 0));
		});

		buildSiteToOutDir(olderApiDir, distDir);
		const homeHtml = await readFile(path.join(distDir, "index.html"), "utf8");
		assert.ok(homeHtml.includes("Musterstadt"));
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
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
		{ name: "BEVOELKERUNG_API_DIR reference", pattern: /\bBEVOELKERUNG_API_DIR\b/ },
		{ name: "FINANZSTATISTIK_API_DIR reference", pattern: /\bFINANZSTATISTIK_API_DIR\b/ },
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

test("population client reads BEVOELKERUNG_API_DIR, returns null when unset, and fails naming missing area", async () => {
	// Unset BEVOELKERUNG_API_DIR -> null and empty file list.
	await withEnv({ BEVOELKERUNG_API_DIR: undefined }, async () => {
		assert.equal(await listPopulationAreas(), null);
		assert.equal(await getPopulation("999990000000", "Musterstadt"), null);
		assert.deepEqual(await getPopulationReleaseFileList(), []);
	});
	await withEnv({ BEVOELKERUNG_API_DIR: "   " }, async () => {
		assert.equal(await listPopulationAreas(), null);
		assert.equal(await getPopulation("999990000000", "Musterstadt"), null);
	});

	// Set BEVOELKERUNG_API_DIR -> reads areas, area figures, and manifest file list.
	await withEnv({ BEVOELKERUNG_API_DIR: populationFixtureRoot }, async () => {
		const list = await listPopulationAreas();
		assert.ok(list, "expected PopulationAreaList");
		assert.equal(list.release.label, "2026-01-20.1");
		assert.equal(list.release.licence, "DL-DE-BY-2.0");
		assert.equal(list.areas[0].ars, "999990000000");

		const pop = await getPopulation("999990000000", "Musterstadt");
		assert.ok(pop, "expected Population");
		assert.equal(pop.area.name, "Musterstadt");
		assert.equal(pop.figures.length, 5);
		assert.equal(pop.figures[0].reference_date, "2021-12-31");
		assert.equal(pop.figures[4].reference_date, "2025-12-31");

		const files = await getPopulationReleaseFileList();
		assert.deepEqual(files, ["population.csv", "datapackage.json", "manifest.json", "LICENSE.txt"]);

		// Missing area -> error naming requested ARS and area name.
		await assert.rejects(
			() => getPopulation("999990000999", "Fehlstadt"),
			(err) => {
				assert.ok(err instanceof Error);
				assert.match(err.message, /999990000999/);
				assert.match(err.message, /Fehlstadt/);
				assert.match(err.message, /999990000000/);
				return true;
			},
		);

		// Invalid ARS rejected before reading filesystem.
		await assert.rejects(() => getPopulation("../etc"), /Invalid ARS/);
	});
});

test("finance-statistics client reads FINANZSTATISTIK_API_DIR, returns null when unset, and fails naming missing area", async () => {
	await withEnv({ FINANZSTATISTIK_API_DIR: undefined }, async () => {
		assert.equal(await listFinanceStatsAreas(), null);
		assert.equal(await getFinanceStats("999990000000", "Musterstadt"), null);
		assert.deepEqual(await getFinanceStatsReleaseFileList(), []);
	});
	await withEnv({ FINANZSTATISTIK_API_DIR: "   " }, async () => {
		assert.equal(await listFinanceStatsAreas(), null);
		assert.equal(await getFinanceStats("999990000000", "Musterstadt"), null);
	});

	await withEnv({ FINANZSTATISTIK_API_DIR: financeStatsFixtureRoot }, async () => {
		const list = await listFinanceStatsAreas();
		assert.ok(list, "expected FinanceStatsAreaList");
		assert.equal(list.release.label, "2026-01-25.1");
		assert.equal(list.release.licence, "DL-DE-BY-2.0");
		assert.equal(list.areas[0].ars, "999990000000");
		assert.equal(list.areas[0].first_year, 2006);
		assert.equal(list.areas[0].last_year, 2024);

		const stats = await getFinanceStats("999990000000", "Musterstadt");
		assert.ok(stats, "expected FinanceStats");
		assert.equal(stats.area.name, "Musterstadt");
		assert.ok(stats.sources.length >= 2, "expected both statistical office and Wegweiser sources");
		assert.ok(stats.indicators.length >= 15, "expected debt, key per-resident indicators, and tax rates");

		const files = await getFinanceStatsReleaseFileList();
		assert.deepEqual(files, ["indicators.csv", "datapackage.json", "manifest.json", "LICENSE.txt"]);

		await assert.rejects(
			() => getFinanceStats("999990000999", "Fehlstadt"),
			(err) => {
				assert.ok(err instanceof Error);
				assert.match(err.message, /999990000999/);
				assert.match(err.message, /Fehlstadt/);
				assert.match(err.message, /999990000000/);
				return true;
			},
		);

		await assert.rejects(() => getFinanceStats("../etc"), /Invalid ARS/);
	});
});

test("shared frozen API helpers format empty area lists and reject invalid JSON", async () => {
	const { formatAreaLabel, formatAvailableAreas, readFrozenJsonAt } = await import("../src/lib/api/frozen.ts");
	assert.equal(formatAreaLabel("999990000000"), "999990000000");
	assert.equal(formatAreaLabel("999990000000", "Musterstadt"), "999990000000 (Musterstadt)");
	assert.equal(formatAvailableAreas([]), "(none)");
	assert.equal(formatAvailableAreas([{ ars: "999990000000", name: "Musterstadt" }]), "999990000000 (Musterstadt)");

	await mkdir(path.join(pkgRoot, ".astro"), { recursive: true });
	const tmpDir = await mkdtemp(path.join(pkgRoot, ".astro/test-frozen-"));
	try {
		await mkdir(path.join(tmpDir, "v1"), { recursive: true });
		await writeFile(path.join(tmpDir, "v1/broken.json"), "{not-json", "utf8");
		await assert.rejects(
			() => readFrozenJsonAt(tmpDir, "/v1/broken", { envVar: "DEMO_API_DIR", label: "demo" }),
			/Invalid JSON in frozen demo API answer/,
		);
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});

test("Review 1 L5: getSupplements caches per (HAUSHALT_API_DIR, ars) and refreshes when apiDir changes", async () => {
	let first;
	let second;
	await withApiDir(fixtureRoot, async () => {
		first = await getSupplements("999990000000");
		second = await getSupplements("999990000000");
	});
	assert.strictEqual(
		first,
		second,
		"Repeated getSupplements calls for the same HAUSHALT_API_DIR must return cached object",
	);

	let third;
	await withApiDir(accountsFixtureRoot, async () => {
		third = await getSupplements("999990000000");
	});
	assert.notStrictEqual(first, third, "Switching HAUSHALT_API_DIR must read the new folder's supplements.json");
});

test("Review 1 L6: portal API client does not export removed getOriginalPlan or getOriginalLens", () => {
	assert.equal(
		Object.hasOwn(apiExports, "getOriginalPlan"),
		false,
		"getOriginalPlan must be deleted from portal client",
	);
	assert.equal(
		Object.hasOwn(apiExports, "getOriginalLens"),
		false,
		"getOriginalLens must be deleted from portal client",
	);
});

test("Review 1 L-3: getFinanceStats refuses frozen answers missing history or sources[].files", async () => {
	await mkdir(path.join(pkgRoot, ".astro"), { recursive: true });
	const tmpDir = await mkdtemp(path.join(pkgRoot, ".astro/test-fs-l3-"));
	try {
		await cp(financeStatsFixtureRoot, tmpDir, { recursive: true });
		const areaFile = path.join(tmpDir, "v1/finance-stats/999990000000.json");
		const original = JSON.parse(await readFile(areaFile, "utf8"));

		// 1. Missing sources[].files
		const missingFiles = structuredClone(original);
		delete missingFiles.sources[0].files;
		await writeFile(areaFile, JSON.stringify(missingFiles), "utf8");
		await withEnv({ FINANZSTATISTIK_API_DIR: tmpDir }, async () => {
			await assert.rejects(
				() => getFinanceStats("999990000000", "Musterstadt"),
				/sources\[\]\.files[\s\S]*release and freeze/i,
			);
		});

		// 2. Empty sources[].files when indicators reference that source
		const emptyFiles = structuredClone(original);
		emptyFiles.sources[0].files = [];
		await writeFile(areaFile, JSON.stringify(emptyFiles), "utf8");
		await withEnv({ FINANZSTATISTIK_API_DIR: tmpDir }, async () => {
			await assert.rejects(
				() => getFinanceStats("999990000000", "Musterstadt"),
				/sources\[\]\.files[\s\S]*release and freeze/i,
			);
		});

		// 3. Missing history
		const missingHistory = structuredClone(original);
		delete missingHistory.history;
		await writeFile(areaFile, JSON.stringify(missingHistory), "utf8");
		await withEnv({ FINANZSTATISTIK_API_DIR: tmpDir }, async () => {
			await assert.rejects(() => getFinanceStats("999990000000", "Musterstadt"), /release and freeze/i);
		});
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});

test("Review 1 L-5: getLens refuses non-schema unit_agreement_check missing required LensUnitCheck fields", async () => {
	await mkdir(path.join(pkgRoot, ".astro"), { recursive: true });
	const tmpDir = await mkdtemp(path.join(pkgRoot, ".astro/test-lens-l5-"));
	try {
		await cp(fixtureRoot, tmpDir, { recursive: true });
		const taskFile = path.join(tmpDir, "v1/budget/999990000000/plans/2026/lenses/task.json");
		const tree = JSON.parse(await readFile(taskFile, "utf8"));
		tree.unit_agreement_check = {
			status: "ok",
			checked_unit_count: 5,
			mismatched_units: [],
		};
		await writeFile(taskFile, JSON.stringify(tree), "utf8");
		await withEnv({ HAUSHALT_API_DIR: tmpDir }, async () => {
			await assert.rejects(
				() => getLens("999990000000", 2026, "task"),
				/unit_agreement_check[\s\S]*release and freeze/i,
			);
		});
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});
