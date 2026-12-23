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
import { astroBin } from "./helpers/build.mjs";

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
