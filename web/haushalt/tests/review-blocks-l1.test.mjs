// Verification tests for hh-income-api Requirement 6 and L1/Req 2 web boundary:
// 1. An old frozen release lacking `income/{year}.json` aborts both `getIncome()`
//    and a real `astro build` with the instruction to run `haushalt release` and
//    `haushalt freeze` again.
// 2. `prepareDistrictStateLeviesView` renders pre-computed backend levies without
//    re-summing accounts or matching `/kreisumlage/i` in labels.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cp, mkdir, mkdtemp, rm } from "node:fs/promises";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { getIncome } from "../src/lib/api/index.ts";
import { prepareDistrictStateLeviesView } from "../src/lib/income.ts";
import { buildAccountLinesSupplementNotice } from "../src/lib/supplements.ts";
import { astroBin } from "./helpers/build.mjs";
import { enrichUnitDetail } from "./helpers/row-meta.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(__dirname, "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const popFixtureApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const fsFixtureApiRoot = path.join(pkgRoot, "tests/fixture/finanzstatistik/api");

test("hh-income-api Req 6: old frozen release missing income/{year}.json aborts getIncome and astro build loudly", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-missing-income-"));
	const apiCopy = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");
	const prevDir = process.env.HAUSHALT_API_DIR;

	try {
		await cp(fixtureApiRoot, apiCopy, { recursive: true });
		await rm(path.join(apiCopy, "v1/budget/999990000000/income"), { recursive: true, force: true });

		process.env.HAUSHALT_API_DIR = apiCopy;
		await assert.rejects(
			() => getIncome("999990000000", 2026),
			/haushalt release[\s\S]*haushalt freeze/i,
			"getIncome must fail with a release-and-freeze-again instruction when income/{year}.json is missing",
		);

		const res = spawnSync(astroBin, ["build", "--outDir", distDir], {
			cwd: pkgRoot,
			encoding: "utf8",
			env: {
				...process.env,
				ASTRO_TELEMETRY_DISABLED: "1",
				HAUSHALT_API_DIR: apiCopy,
				HAUSHALT_INSTANCE_FILE: path.join(pkgRoot, "tests/fixture/instance.toml"),
				BEVOELKERUNG_API_DIR: popFixtureApiRoot,
				FINANZSTATISTIK_API_DIR: fsFixtureApiRoot,
			},
		});
		assert.notEqual(res.status, 0, "Astro build must fail on an old frozen release lacking income/{year}.json");
		const output = `${res.stdout}\n${res.stderr}`;
		assert.match(
			output,
			/haushalt release.*haushalt freeze/i,
			`Astro build error must tell the operator to release and freeze again, got:\n${output}`,
		);
	} finally {
		if (prevDir === undefined) delete process.env.HAUSHALT_API_DIR;
		else process.env.HAUSHALT_API_DIR = prevDir;
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("hh-income-api L1/Req 2: prepareDistrictStateLeviesView renders backend mixed-form interest and check mismatch directly", () => {
	const view = prepareDistrictStateLeviesView({
		levies: {
			year_taxes_eur: 100_000,
			provisional_source_plan_year: null,
			district_levy: {
				unit_slug: "steuern-61100",
				unit_code: "6.1.1",
				unit_name: "Steuern",
				row: 15,
				item: "5372000",
				label: "Allgemeine Umlage",
				display_label: "Allgemeine Umlage",
				label_truncated: false,
				cash_effect: null,
				cash_effect_code: null,
				chart_source: null,
				amount_eur: 30_000,
				share_of_taxes: 0.3,
				is_district_levy: true,
				page: 10,
				is_other_units_summary: false,
			},
			transfers: {
				row: 15,
				row_label: "Transferaufwendungen",
				block: "ordinary_expenses",
				slug_en: "grants-and-levies",
				accounts: [
					{
						unit_slug: "steuern-61100",
						unit_code: "6.1.1",
						unit_name: "Steuern",
						row: 15,
						item: "5372000",
						label: "Allgemeine Umlage",
						display_label: "Allgemeine Umlage",
						label_truncated: false,
						cash_effect: null,
						cash_effect_code: null,
						chart_source: null,
						amount_eur: 30_000,
						share_of_taxes: 0.3,
						is_district_levy: true,
						page: 10,
						is_other_units_summary: false,
					},
				],
				total_eur: 30_000,
				check: {
					status: "mismatch",
					accounts_sum_eur: 30_000,
					printed_row_eur: 31_000,
					gap_eur: 1_000,
					unreported_count: 0,
				},
				sources: [{ slug: "steuern-61100", code: "6.1.1", name: "Steuern", pages: [10] }],
				from_row_line_only: false,
				whole_budget_included: null,
				tax_overview_source: null,
			},
			interest: {
				row: 21,
				row_label: "Zinsen",
				block: "financial",
				slug_en: "interest-paid",
				accounts: [
					{
						unit_slug: "finanz-a",
						unit_code: "6.1.2.1",
						unit_name: "Finanz A",
						row: 21,
						item: "5517000",
						label: "Zinsen A",
						display_label: "Zinsen A",
						label_truncated: false,
						cash_effect: null,
						cash_effect_code: null,
						chart_source: null,
						amount_eur: 1_000,
						share_of_taxes: 0.01,
						is_district_levy: false,
						page: 10,
						is_other_units_summary: false,
					},
					{
						unit_slug: "finanz-b",
						unit_code: "6.1.2.2",
						unit_name: "Finanz B",
						row: 22,
						item: "5517000",
						label: "Zinsen B",
						display_label: "Zinsen B",
						label_truncated: false,
						cash_effect: null,
						cash_effect_code: null,
						chart_source: null,
						amount_eur: 3_000,
						share_of_taxes: 0.03,
						is_district_levy: false,
						page: 20,
						is_other_units_summary: false,
					},
				],
				total_eur: 4_000,
				check: {
					status: "exact",
					accounts_sum_eur: 4_000,
					printed_row_eur: 4_000,
					gap_eur: 0,
					unreported_count: 0,
				},
				sources: [
					{ slug: "finanz-a", code: "6.1.2.1", name: "Finanz A", pages: [10] },
					{ slug: "finanz-b", code: "6.1.2.2", name: "Finanz B", pages: [20] },
				],
				from_row_line_only: false,
				whole_budget_included: true,
				tax_overview_source: null,
			},
		},
		locale: "de",
		fiscalYear: 2026,
		subpageView: "default",
		municipality: "Musterdorf",
	});
	assert.equal(view.interest?.totalExact, "4.000\u00a0€");
	assert.equal(view.transfers?.rows[0]?.label, "Allgemeine Umlage");
	assert.ok(view.transfers?.gapNote?.includes("1.000\u00a0€"), "mismatch check status surfaces gapNote");
});

test("Review 2 L1: buildAccountLinesSupplementNotice filters mixed 26/27-row units by (block, slug_en), never by another unit's row number", () => {
	const origSha = "a".repeat(64);
	const suppSha = "b".repeat(64);
	const origDoc = {
		plan_year: 2026,
		kind: "budget_plan",
		title: "Haushaltsplan 2026",
		official_url: "https://example.invalid/2026.pdf",
		sha256: origSha,
		pages: 100,
		tables: 2,
		held_back: 0,
		fetched_at: "2026-01-01T00:00:00Z",
	};
	const supplements = [
		{
			number: 1,
			title: "1. Nachtrag 2026",
			official_url: "https://example.invalid/n1.pdf",
			sha256: suppSha,
			pages: 20,
			source_date: "2026-06-01",
		},
	];
	const makeRep = (amount) => ({
		amount_eur: amount,
		document_sha256: origSha,
		page: 10,
		supplement: 1,
		supplement_document_sha256: suppSha,
		supplement_page: 5,
	});
	// Unit A: 26-row partial form (row 21 = interest-paid).
	const unitA = enrichUnitDetail({
		release: { label: "r", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plan_year: 2026,
		document: origDoc,
		unit: { slug: "finanz-a", level: "Produktbudget", key: "61201", code: "6.1.2.1", name: "Finanz A" },
		tables: [
			{
				statement: "result",
				part: 1,
				detailed: true,
				pages: [10],
				columns: [{ fiscal_year: 2026, role: "plan" }],
				lines: [
					{
						row: 21,
						item: "5517000",
						breakdown: true,
						total: false,
						groups: ["55"],
						label: "Zinsen A",
						page: 10,
						amounts: [1_000],
						replaced: [makeRep(5_000)],
					},
					{
						row: 26,
						item: null,
						breakdown: null,
						total: true,
						groups: [],
						label: "Ergebnis",
						page: 10,
						amounts: [-1_000],
					},
				],
			},
		],
	});
	// Unit B: 27-row extended partial form (row 21 = interest-received, row 22 = interest-paid).
	const unitB = enrichUnitDetail({
		release: { label: "r", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plan_year: 2026,
		document: origDoc,
		unit: { slug: "finanz-b", level: "Produktbudget", key: "61202", code: "6.1.2.2", name: "Finanz B" },
		tables: [
			{
				statement: "result",
				part: 1,
				detailed: true,
				pages: [20],
				columns: [{ fiscal_year: 2026, role: "plan" }],
				lines: [
					{
						row: 21,
						item: "4611000",
						breakdown: true,
						total: false,
						groups: ["46"],
						label: "Zinserträge B",
						page: 20,
						amounts: [77_000],
						replaced: [makeRep(50_000)],
					},
					{
						row: 22,
						item: "5517000",
						breakdown: true,
						total: false,
						groups: ["55"],
						label: "Zinsen B",
						page: 20,
						amounts: [3_000],
						replaced: [makeRep(9_000)],
					},
					{
						row: 27,
						item: null,
						breakdown: null,
						total: true,
						groups: [],
						label: "Ergebnis",
						page: 20,
						amounts: [74_000],
					},
				],
			},
		],
	});

	const notice = buildAccountLinesSupplementNotice({
		details: new Map([
			["finanz-a", unitA],
			["finanz-b", unitB],
		]),
		unitSlugs: ["finanz-a", "finanz-b"],
		blockSlugFilter: [
			{ block: "ordinary_expenses", slugEn: "grants-and-levies" },
			{ block: "financial", slugEn: "interest-paid" },
		],
		col: { fiscalYear: 2026, role: "plan" },
		planYear: 2026,
		originalDoc: origDoc,
		supplements,
		locale: "de",
	});
	assert.ok(notice, "notice must be produced for changed interest-paid lines");
	const items = notice.allChanges.length > 0 ? notice.allChanges : notice.topChanges;
	const labels = items.map((c) => c.label);
	assert.deepEqual(
		labels.sort(),
		["Zinsen A", "Zinsen B"],
		`must include only interest-paid lines across mixed 26/27-row forms, got ${JSON.stringify(labels)}`,
	);
});
