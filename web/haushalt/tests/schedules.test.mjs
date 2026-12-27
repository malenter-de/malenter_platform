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

test("getSchedules validates a populated schedule payload with series, withdrawn point, checks, unreadable, and debt_per_resident", async () => {
	const tmpRoot = await makeTempDir("test-schedules-populated-");
	const apiCopy = path.join(tmpRoot, "api");
	try {
		await cp(fixtureApiRoot, apiCopy, { recursive: true });
		const populated = {
			release: {
				label: "2026-12-27.1",
				released_at: "2026-12-27T00:00:00Z",
				licence: "CC-BY-4.0",
			},
			area: { ars: "999990000000", name: "Musterstadt" },
			schedules: [
				{
					key: "total_debt_nr17",
					legal_reference: "§ 6 Abs. 1 Nr. 17 GemHVO SH",
					title: "Darstellung der gesamten Verschuldung",
					tables: [
						{
							source_kind: "budget_plan",
							source_plan_year: 2026,
							supplement: null,
							document_sha256: "a".repeat(64),
							pages: [74],
							source_lines: [],
							unit_eur: 1000000,
							is_empty_notice: false,
							empty_notice_text: null,
							check_status: "exact",
							check_notes: null,
							footnotes: { "*": "Auflösung zum 31.12.2023" },
						},
					],
					series: [
						{
							row_key: "municipal_enterprises",
							column_meaning: "stock_at_date",
							printed_label: "Eigenbetriebe",
							label_de: "Eigenbetriebe",
							label_en: "Municipal enterprises",
							section: null,
							is_total: false,
							unit: "EUR",
							points: [
								{
									fiscal_year: 2024,
									as_of_date: "2024-12-31",
									maturity_year: null,
									maturity_open_ended: false,
									status: "withdrawn",
									basis: null,
									basis_inferred: false,
									basis_note: null,
									basis_note_en: null,
									amount: null,
									amount_eur: null,
									precision_eur: null,
									source_schedule: "total_debt_nr17",
									source_kind: "budget_plan",
									source_plan_year: 2026,
									supplement: null,
									document_sha256: "a".repeat(64),
									page: 74,
									source_line: null,
									footnote: "Auflösung zum 31.12.2023",
									others: [],
									definition_change: {
										kind: "withdrawn_forecast",
										note: "Haushaltsplan 2026 weist keinen Wert mehr aus.",
										note_en: "Budget plan 2026 no longer prints a value.",
									},
								},
							],
							breaks: [
								{
									fiscal_year: 2024,
									kind: "withdrawn_forecast",
									note: "Haushaltsplan 2026 weist keinen Wert mehr aus.",
									note_en: "Budget plan 2026 no longer prints a value.",
								},
							],
						},
					],
				},
			],
			checks: [
				{
					schedule: "release",
					check_kind: "release_summary",
					subject: "schedules_released",
					fiscal_year: null,
					as_of_date: null,
					status: "ok",
					expected_amount: null,
					observed_amount: "1",
					diff_amount: null,
					tolerance: null,
					unit: "EUR",
					source_kind: null,
					source_plan_year: null,
					supplement: null,
					document_sha256: null,
					page: null,
					source_line: null,
					other_schedule: null,
					other_document_sha256: null,
					other_page: null,
					observed_basis: null,
					expected_basis: null,
					note: null,
					note_en: null,
				},
			],
			unreadable: [
				{
					plan_year: 2020,
					supplement: null,
					document_sha256: "b".repeat(64),
					title: "Haushaltsplan 2020",
					page: 71,
					page_end: 84,
					schedule: "ve_maturities",
					reason: "Rasterscan im Seitenbereich 71–84.",
				},
			],
			debt_per_resident: {
				population_dataset: "bevoelkerung",
				population_endpoint: "/v1/population/999990000000",
				population_release: {
					label: "2026-12-27.1",
					released_at: "2026-12-27T00:00:00Z",
					licence: "CC-BY-4.0",
				},
				denominator_rule: "prior_year_end",
				finanzstatistik_difference:
					"Die Schulden je Einwohnerin und Einwohner der Finanzstatistik beruhen auf einer anderen Abgrenzung.",
				note: null,
				note_en: null,
				series: [
					{
						key: "total_debt_i",
						label_de: "Gesamtverschuldung I je Einwohnerin und Einwohner",
						label_en: "Total municipal debt I per resident",
						points: [
							{
								fiscal_year: 2025,
								as_of_date: "2025-12-31",
								status: "actual",
								debt_eur: 24690000,
								residents: 10900,
								population_reference_date: "2024-12-31",
								population_basis: "official",
								population_is_fallback_date: false,
								debt_per_resident_eur: 2265,
								debt_per_resident_exact: "2265.14",
								printed_per_resident_eur: null,
								schedule: "total_debt_nr17",
								document_sha256: "a".repeat(64),
								page: 74,
								population_official_url: "https://example.invalid/pop",
								population_sha256: "c".repeat(64),
							},
						],
					},
				],
			},
		};
		await writeFile(path.join(apiCopy, "v1/budget/999990000000/schedules.json"), JSON.stringify(populated), "utf8");
		await withApiDir(apiCopy, async () => {
			const res = await getSchedules("999990000000");
			assert.equal(res.schedules.length, 1);
			assert.equal(res.schedules[0].series[0].points[0].status, "withdrawn");
			assert.equal(res.schedules[0].series[0].points[0].amount, null);
			assert.equal(res.unreadable[0].page_end, 84);
			assert.equal(res.debt_per_resident.series[0].points[0].debt_per_resident_eur, 2265);
		});
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});
