// Tests the statutory schedules client (getSchedules), its refreeze guard,
// release file ordering for schedules.csv / schedule_checks.csv, and llms.txt listing.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, rm, unlink, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { getReleaseFileList, getSchedules, SCHEDULES_REFREEZE_HINT } from "../src/lib/api/index.ts";
import { validateSchedulesPayload } from "../src/lib/row-blocks.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");

async function withApiDir(value, fn) {
	const prev = process.env.HAUSHALT_API_DIR;
	const prevArs = process.env.HAUSHALT_ARS;
	if (value === undefined) {
		delete process.env.HAUSHALT_API_DIR;
	} else {
		process.env.HAUSHALT_API_DIR = value;
	}
	delete process.env.HAUSHALT_ARS;
	try {
		return await fn();
	} finally {
		if (prev === undefined) delete process.env.HAUSHALT_API_DIR;
		else process.env.HAUSHALT_API_DIR = prev;
		if (prevArs === undefined) delete process.env.HAUSHALT_ARS;
		else process.env.HAUSHALT_ARS = prevArs;
	}
}

async function makeTempDir(prefix) {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	return mkdtemp(path.join(astroCache, prefix));
}

test("getSchedules reads fixture schedules.json with checks and debt_per_resident", async () => {
	await withApiDir(fixtureApiRoot, async () => {
		const res = await getSchedules("999990000000");
		assert.equal(res.area.ars, "999990000000");
		assert.ok(Array.isArray(res.schedules));
		assert.ok(Array.isArray(res.checks) && res.checks.length >= 1);
		assert.ok(Array.isArray(res.unreadable));
		assert.equal(res.debt_per_resident.population_dataset, "bevoelkerung");
		assert.equal(res.debt_per_resident.population_endpoint, "/v1/population/999990000000");
		assert.equal(res.debt_per_resident.denominator_rule, "prior_year_end");
		assert.match(res.debt_per_resident.finanzstatistik_difference, /Destatis|Finanzstatistik/i);
	});
});

test("getSchedules fails with SCHEDULES_REFREEZE_HINT when schedules.json is missing", async () => {
	const tmpRoot = await makeTempDir("test-schedules-missing-");
	const apiCopy = path.join(tmpRoot, "api");
	try {
		await cp(fixtureApiRoot, apiCopy, { recursive: true });
		await unlink(path.join(apiCopy, "v1/budget/999990000000/schedules.json"));
		await withApiDir(apiCopy, async () => {
			await assert.rejects(
				() => getSchedules("999990000000"),
				(err) => {
					assert.ok(err instanceof Error);
					assert.ok(err.message.includes(SCHEDULES_REFREEZE_HINT), err.message);
					return true;
				},
			);
		});
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("validateSchedulesPayload rejects malformed or unchecked schedule payloads with refreeze hint", () => {
	assert.throws(
		() =>
			validateSchedulesPayload(
				{
					schedules: [{ key: "loans_nr2" }],
					checks: [],
					unreadable: [],
					debt_per_resident: { series: [] },
				},
				"/v1/budget/999990000000/schedules",
			),
		(err) => err instanceof Error && err.message.includes(SCHEDULES_REFREEZE_HINT),
	);
	assert.throws(
		() =>
			validateSchedulesPayload(
				{
					schedules: [],
					checks: [],
					unreadable: [],
				},
				"/v1/budget/999990000000/schedules",
			),
		(err) => err instanceof Error && err.message.includes(SCHEDULES_REFREEZE_HINT),
	);
	// Finding 3 (C3): pre-migration payload with empty schedules AND empty checks (no release_summary) must fail.
	assert.throws(
		() =>
			validateSchedulesPayload(
				{
					schedules: [],
					checks: [],
					unreadable: [],
					debt_per_resident: { series: [] },
				},
				"/v1/budget/999990000000/schedules",
			),
		(err) => err instanceof Error && err.message.includes(SCHEDULES_REFREEZE_HINT),
	);
});

test("getReleaseFileList orders schedules.csv and schedule_checks.csv when manifest declares them", async () => {
	const tmpRoot = await makeTempDir("test-schedules-manifest-");
	const apiCopy = path.join(tmpRoot, "api");
	try {
		await cp(fixtureApiRoot, apiCopy, { recursive: true });
		await writeFile(
			path.join(tmpRoot, "manifest.json"),
			JSON.stringify({
				files: [
					{ path: "LICENSE.txt" },
					{ path: "schedule_checks.csv" },
					{ path: "amounts.csv" },
					{ path: "schedules.csv" },
					{ path: "documents.csv" },
				],
			}),
			"utf8",
		);
		await withApiDir(apiCopy, async () => {
			const files = await getReleaseFileList();
			assert.deepEqual(files, [
				"amounts.csv",
				"documents.csv",
				"schedules.csv",
				"schedule_checks.csv",
				"manifest.json",
				"LICENSE.txt",
			]);
		});
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("getReleaseFileList orders schedule_tables.csv before schedules.csv and schedule_checks.csv", async () => {
	const tmpRoot = await makeTempDir("test-schedule-tables-manifest-");
	const apiCopy = path.join(tmpRoot, "api");
	try {
		await cp(fixtureApiRoot, apiCopy, { recursive: true });
		await writeFile(
			path.join(tmpRoot, "manifest.json"),
			JSON.stringify({
				files: [
					{ path: "LICENSE.txt" },
					{ path: "schedule_checks.csv" },
					{ path: "amounts.csv" },
					{ path: "schedules.csv" },
					{ path: "schedule_tables.csv" },
					{ path: "documents.csv" },
				],
			}),
			"utf8",
		);
		await withApiDir(apiCopy, async () => {
			const files = await getReleaseFileList();
			assert.deepEqual(files, [
				"amounts.csv",
				"documents.csv",
				"schedule_tables.csv",
				"schedules.csv",
				"schedule_checks.csv",
				"manifest.json",
				"LICENSE.txt",
			]);
		});
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("SCHEDULES_REFREEZE_HINT tells the operator to run load, release, and freeze", () => {
	assert.match(SCHEDULES_REFREEZE_HINT, /budget-load/);
	assert.match(SCHEDULES_REFREEZE_HINT, /budget-release/);
	assert.match(SCHEDULES_REFREEZE_HINT, /budget-freeze/);
});
