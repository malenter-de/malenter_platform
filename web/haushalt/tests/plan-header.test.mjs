// Unit test for L4: PlanCache reuses parsed plans and lens trees across pages
// within one build (same HAUSHALT_API_DIR) and isolates separate API dirs.

import assert from "node:assert/strict";
import { cp, mkdtemp, readFile, rm, utimes, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import process from "node:process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { getBudget, getLens } from "../src/lib/api/index.ts";
import { getTrail, indexLensTree, resolveYearContext } from "../src/lib/budget.ts";
import { buildLensContext, buildUnitContext } from "../src/lib/plan-header.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const ARS = "999990000000";

test("L4: buildLensContext and buildUnitContext reuse parsed plan indices across pages within one API dir", async () => {
	const tmpBase = await mkdtemp(path.join(os.tmpdir(), "haushalt-plan-cache-"));
	const apiDirA = path.join(tmpBase, "api-a");
	const apiDirB = path.join(tmpBase, "api-b");
	const prevEnv = process.env.HAUSHALT_API_DIR;

	try {
		await cp(fixtureApiRoot, apiDirA, { recursive: true });
		await cp(fixtureApiRoot, apiDirB, { recursive: true });

		process.env.HAUSHALT_API_DIR = apiDirA;
		const budget = await getBudget(ARS);
		const ctx2024 = resolveYearContext(budget, 2024, "default");
		const task2026 = indexLensTree(await getLens(ARS, 2026, "task"));

		// First page call populates the cache for plans 2025 and 2026 under apiDirA.
		const area1 = task2026.byId.get("area-1");
		assert.ok(area1);
		const first = await buildLensContext(ARS, budget, ctx2024, "task", area1, getTrail(task2026, "area-1"), "de");
		assert.equal(first.basisControl.kind, "switch");

		// Remove plan 2025's task lens file from disk: subsequent page calls in the same build
		// must reuse the cached index rather than re-reading and re-parsing every plan per page.
		await rm(path.join(apiDirA, `v1/budget/${ARS}/plans/2025/lenses/task.json`));

		const area2 = task2026.byId.get("area-2");
		assert.ok(area2);
		const second = await buildLensContext(ARS, budget, ctx2024, "task", area2, getTrail(task2026, "area-2"), "de");
		assert.equal(second.basisControl.kind, "switch");
		assert.equal(second.planHeader.nextNeighbor?.href, "/2025/aufgabe/area-2/");

		const unitCtx = await buildUnitContext(
			ARS,
			budget,
			ctx2024,
			"produktbudget-11101",
			getTrail(task2026, "unit-produktbudget-11101"),
			"de",
		);
		assert.equal(unitCtx.basisControl.kind, "switch");
		assert.equal(unitCtx.planHeader.nextNeighbor?.href, "/2025/einheit/produktbudget-11101/");

		// Switching HAUSHALT_API_DIR must not leak cached entries from apiDirA: deleting plan 2025
		// in apiDirB before any call must cause a fresh read attempt and fail.
		process.env.HAUSHALT_API_DIR = apiDirB;
		await rm(path.join(apiDirB, `v1/budget/${ARS}/plans/2025/lenses/task.json`));
		await assert.rejects(
			() => buildLensContext(ARS, budget, ctx2024, "task", area2, getTrail(task2026, "area-2"), "de"),
			/Failed to read frozen API answer/,
		);
	} finally {
		if (prevEnv === undefined) {
			delete process.env.HAUSHALT_API_DIR;
		} else {
			process.env.HAUSHALT_API_DIR = prevEnv;
		}
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("L4 (invalidation): rewriting a lens file in the same API dir invalidates PlanCache on the next call", async () => {
	const tmpBase = await mkdtemp(path.join(os.tmpdir(), "haushalt-plan-cache-inv-"));
	const apiDir = path.join(tmpBase, "api");
	const prevEnv = process.env.HAUSHALT_API_DIR;

	try {
		await cp(fixtureApiRoot, apiDir, { recursive: true });
		process.env.HAUSHALT_API_DIR = apiDir;

		const budget = await getBudget(ARS);
		const ctx2024 = resolveYearContext(budget, 2024, "default");
		const task2026 = indexLensTree(await getLens(ARS, 2026, "task"));
		const area2 = task2026.byId.get("area-2");
		assert.ok(area2);

		const before = await buildLensContext(ARS, budget, ctx2024, "task", area2, getTrail(task2026, "area-2"), "de");
		assert.equal(before.basisControl.kind, "switch");
		assert.equal(before.planHeader.nextNeighbor?.isFallback, false);

		// Rewrite 2025's task.json in-place removing area-2 and bumping mtime by 2 seconds.
		const task2025Path = path.join(apiDir, `v1/budget/${ARS}/plans/2025/lenses/task.json`);
		const task2025Json = JSON.parse(await readFile(task2025Path, "utf8"));
		task2025Json.nodes = task2025Json.nodes.filter(
			(n) => n.id !== "area-2" && n.parent !== "area-2" && n.parent !== "group-2-1",
		);
		await writeFile(task2025Path, JSON.stringify(task2025Json, null, 2));
		const future = new Date(Date.now() + 2000);
		await utimes(task2025Path, future, future);

		const after = await buildLensContext(ARS, budget, ctx2024, "task", area2, getTrail(task2026, "area-2"), "de");
		assert.equal(after.basisControl.kind, "note", "rewritten lens file must invalidate cached plan index");
		assert.equal(after.planHeader.nextNeighbor?.isFallback, true);
	} finally {
		if (prevEnv === undefined) {
			delete process.env.HAUSHALT_API_DIR;
		} else {
			process.env.HAUSHALT_API_DIR = prevEnv;
		}
		await rm(tmpBase, { recursive: true, force: true });
	}
});
