// Verification tests for hh-income-api Requirement 6 and L1/Req 2 web boundary:
// 1. An old frozen release lacking `income/{year}.json` aborts both `getIncome()`
//    and a real `astro build` with the instruction to run `haushalt release` and
//    `haushalt freeze` again.
// 2. `prepareDistrictStateLeviesView` renders pre-computed backend levies without
//    re-summing accounts or matching `/kreisumlage/i` in labels.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { access, cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { getIncome } from "../src/lib/api/index.ts";
import { indexLensTree } from "../src/lib/budget.ts";
import { renderCompactBriefs } from "../src/lib/compact-brief.ts";
import { prepareDistrictStateLeviesView } from "../src/lib/income.ts";
import { validateIncomePayload } from "../src/lib/row-blocks.ts";
import { buildAccountLinesSupplementNotice } from "../src/lib/supplements.ts";
import { buildTopicPartsSupplementNotice, findTopicYear } from "../src/lib/topics.ts";
import { astroBin, buildSiteToOutDir } from "./helpers/build.mjs";
import { enrichUnitDetail } from "./helpers/row-meta.mjs";
import { buildSyntheticTopicsList } from "./helpers/topics.mjs";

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

test("Review 3 D3 & L2: row-only transfer levies render portal copy label instead of Transferaufwendungen, and rounding gap on interest still shows gapNote", () => {
	const levies = {
		year_taxes_eur: 100_000,
		provisional_source_plan_year: null,
		district_levy: null,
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
					item: "",
					label: "Transferaufwendungen",
					display_label: "Transferaufwendungen",
					label_truncated: false,
					cash_effect: null,
					cash_effect_code: null,
					chart_source: null,
					amount_eur: 30_000,
					share_of_taxes: 0.3,
					is_district_levy: false,
					page: 10,
					is_other_units_summary: false,
				},
			],
			total_eur: 30_000,
			check: {
				status: "unverified",
				accounts_sum_eur: null,
				printed_row_eur: 30_000,
				gap_eur: null,
				unreported_count: 0,
			},
			sources: [{ slug: "steuern-61100", code: "6.1.1", name: "Steuern", pages: [10] }],
			from_row_line_only: true,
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
					unit_slug: "finanz-61200",
					unit_code: "6.1.2",
					unit_name: "Finanzwirtschaft",
					row: 21,
					item: "5517000",
					label: "Zinsen an Kreditinstitute",
					display_label: "Zinsen an Kreditinstitute",
					label_truncated: false,
					cash_effect: null,
					cash_effect_code: null,
					chart_source: null,
					amount_eur: 265_901,
					share_of_taxes: null,
					is_district_levy: false,
					page: 20,
					is_other_units_summary: false,
				},
			],
			total_eur: 265_901,
			check: {
				status: "rounding",
				accounts_sum_eur: 265_901,
				printed_row_eur: 265_900,
				gap_eur: -1,
				unreported_count: 0,
			},
			sources: [{ slug: "finanz-61200", code: "6.1.2", name: "Finanzwirtschaft", pages: [20] }],
			from_row_line_only: false,
			whole_budget_included: true,
			tax_overview_source: null,
		},
	};
	const viewDe = prepareDistrictStateLeviesView({
		levies,
		locale: "de",
		fiscalYear: 2024,
		subpageView: "default",
		municipality: "Musterdorf",
	});
	const viewEn = prepareDistrictStateLeviesView({
		levies,
		locale: "en",
		fiscalYear: 2024,
		subpageView: "default",
		municipality: "Musterdorf",
	});
	assert.equal(viewDe.transfers?.rows[0]?.label, "Umlagen (im Plan nur als Summe gedruckt)");
	assert.equal(viewDe.transfers?.rows[0]?.labelLang, undefined);
	assert.equal(viewEn.transfers?.rows[0]?.label, "Levies (printed in the plan as one sum only)");
	assert.equal(viewEn.transfers?.rows[0]?.labelLang, undefined);
	assert.ok(
		viewDe.interest?.gapNote?.includes("265.901") && viewDe.interest?.gapNote?.includes("265.900"),
		`L2: interest rounding gap (-1 EUR) must still render gapNote, got ${viewDe.interest?.gapNote}`,
	);
});

test("Review 3 L1: validateIncomePayload refuses invalid block on plan_actual and original_plan", () => {
	const okView = {
		source_basis: "plan",
		source_plan_year: 2026,
		column_role: "actual",
		is_accounts_only: false,
		printed_total_eur: 100,
		total_reported_eur: 100,
		kinds: [
			{
				row: 1,
				label: "Steuern",
				sign: 1,
				block: "ordinary_income",
				total: false,
				plain_de: "Steuern",
				plain_en: "Taxes",
				slug_de: "steuern",
				slug_en: "taxes",
				amount_eur: 100,
				has_drilldown: false,
				breakdown_source: "none",
				accounts: [],
				other_units: [],
				other_units_sum_eur: 0,
				unallocated_amount_eur: null,
				dropped_original_accounts: [],
				all_dropped_original_accounts: [],
				dropped_supplement_number: null,
				check: {
					status: "unverified",
					accounts_sum_eur: null,
					printed_row_eur: 100,
					gap_eur: null,
					unreported_count: 0,
				},
				sources: [],
				tax_overview_source: null,
				netted_accounts: [],
				course_accounts: [],
				dropped_course_accounts: [],
				cash_effect_dominance: null,
				dropped_original_total_eur: null,
				positive_parts_sum_eur: 100,
			},
		],
		drilldown_slugs_en: [],
		general_finance_unit_slugs: [],
		levies: null,
	};
	const badView = structuredClone(okView);
	badView.kinds[0].block = "bogus";
	assert.throws(
		() =>
			validateIncomePayload(
				{ release: {}, area: {}, fiscal_year: 2024, default: okView, planned: null, plan_actual: badView },
				"test",
			),
		/bogus|block/i,
	);
	assert.throws(
		() =>
			validateIncomePayload(
				{ release: {}, area: {}, fiscal_year: 2026, default: okView, planned: null, original_plan: badView },
				"test",
			),
		/bogus|block/i,
	);
	const oldView = structuredClone(okView);
	delete oldView.kinds[0].positive_parts_sum_eur;
	assert.throws(
		() => validateIncomePayload({ release: {}, area: {}, fiscal_year: 2026, default: oldView, planned: null }, "test"),
		/positive_parts_sum_eur.*freeze/s,
	);
	validateIncomePayload({ release: {}, area: {}, fiscal_year: 2026, default: okView, planned: null }, "test");
});

test("Review 3 L6: topic supplement notice and compact-brief dropped-row summary resolve mixed 26/27-row interest units by (block, slug_en)", () => {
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
	// Unit A (form A): row 15 is transfers (changed by supplement).
	const unitA = {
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
						row: 15,
						item: null,
						breakdown: null,
						total: false,
						groups: ["53"],
						label: "Transferaufwendungen",
						page: 10,
						amounts: [1_000],
						replaced: [makeRep(5_000)],
						block: "ordinary_expenses",
						plain_de: "Zuschüsse & Umlagen",
						plain_en: "Grants & levies",
						slug_de: "zuschuesse-und-umlagen",
						slug_en: "grants-and-levies",
					},
					{
						row: 15,
						item: "5372000",
						breakdown: true,
						total: false,
						groups: ["53"],
						label: "Umlage A",
						page: 10,
						amounts: [1_000],
						replaced: [makeRep(5_000)],
						block: "ordinary_expenses",
						plain_de: "Zuschüsse & Umlagen",
						plain_en: "Grants & levies",
						slug_de: "zuschuesse-und-umlagen",
						slug_en: "grants-and-levies",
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
						block: "closing",
						plain_de: "Jahresergebnis",
						plain_en: "Annual result",
						slug_de: "jahresergebnis",
						slug_en: "annual-result",
					},
				],
			},
		],
	};
	// Unit B (shifted form B): row 15 is other-expenses (unrelated, 77k!), row 16 is transfers (3k).
	const unitB = {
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
						row: 15,
						item: null,
						breakdown: null,
						total: false,
						groups: ["54"],
						label: "Sonstige ordentliche Aufwendungen",
						page: 20,
						amounts: [77_000],
						replaced: [makeRep(50_000)],
						block: "ordinary_expenses",
						plain_de: "Sonstige Aufwendungen",
						plain_en: "Other expenses",
						slug_de: "sonstige-aufwendungen",
						slug_en: "other-expenses",
					},
					{
						row: 15,
						item: "5431000",
						breakdown: true,
						total: false,
						groups: ["54"],
						label: "Sonstige B",
						page: 20,
						amounts: [77_000],
						replaced: [makeRep(50_000)],
						block: "ordinary_expenses",
						plain_de: "Sonstige Aufwendungen",
						plain_en: "Other expenses",
						slug_de: "sonstige-aufwendungen",
						slug_en: "other-expenses",
					},
					{
						row: 16,
						item: null,
						breakdown: null,
						total: false,
						groups: ["53"],
						label: "Transferaufwendungen",
						page: 20,
						amounts: [3_000],
						replaced: [makeRep(9_000)],
						block: "ordinary_expenses",
						plain_de: "Zuschüsse & Umlagen",
						plain_en: "Grants & levies",
						slug_de: "zuschuesse-und-umlagen",
						slug_en: "grants-and-levies",
					},
					{
						row: 16,
						item: "5372000",
						breakdown: true,
						total: false,
						groups: ["53"],
						label: "Umlage B",
						page: 20,
						amounts: [3_000],
						replaced: [makeRep(9_000)],
						block: "ordinary_expenses",
						plain_de: "Zuschüsse & Umlagen",
						plain_en: "Grants & levies",
						slug_de: "zuschuesse-und-umlagen",
						slug_en: "grants-and-levies",
					},
					{
						row: 27,
						item: null,
						breakdown: null,
						total: true,
						groups: [],
						label: "Ergebnis",
						page: 20,
						amounts: [-80_000],
						block: "closing",
						plain_de: "Jahresergebnis",
						plain_en: "Annual result",
						slug_de: "jahresergebnis",
						slug_en: "annual-result",
					},
				],
			},
		],
	};
	const tree = {
		release: { label: "r", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plan_year: 2026,
		lens: "task",
		document: origDoc,
		columns: [{ column: 1, kind: "plan", role: "plan", fiscal_year: 2026 }],
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamt",
				code: null,
				unit: null,
				figures: [{ fiscal_year: 2026, role: "plan", income: 100_000, expenses: 81_000, result: 19_000 }],
			},
			{
				id: "u-a",
				parent: "root",
				kind: "unit",
				label: "Finanz A",
				code: "6.1.2.1",
				unit: unitA.unit,
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 1_000, result: -1_000 }],
			},
			{
				id: "u-b",
				parent: "root",
				kind: "unit",
				label: "Finanz B",
				code: "6.1.2.2",
				unit: unitB.unit,
				figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 80_000, result: -80_000 }],
			},
		],
	};
	const taskIndex = indexLensTree(tree);
	const details = new Map([
		["finanz-a", unitA],
		["finanz-b", unitB],
	]);
	const topicCfg = {
		id: "umlagen-items",
		nameDe: "Umlagen",
		nameEn: "Levies",
		measure: "expenses",
		synonymsDe: [],
		synonymsEn: [],
		codes: ["6.1.2"],
		unitNames: [],
		items: ["5372"],
		itemsGroupRest: false,
		featured: false,
	};
	const synthBudget = {
		release: { label: "2026-01-01.1", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plans: [
			{
				plan_year: 2026,
				document: origDoc,
				supplements,
				lenses: ["task"],
				totals: [{ fiscal_year: 2026, role: "plan", income: 100_000, expenses: 81_000, result: 19_000 }],
			},
		],
		years: [
			{
				fiscal_year: 2026,
				status: "plan",
				best: { plan_year: 2026, role: "plan", totals: { income: 100_000, expenses: 81_000, result: 19_000 } },
				planned: null,
				accounts: null,
			},
		],
	};
	const builtTopic = buildSyntheticTopicsList({
		topicConfigs: [topicCfg],
		budget: synthBudget,
		taskTreesByPlanYear: { 2026: tree },
		detailsByPlanYear: { 2026: details },
	}).topics[0];
	const yd2026 = findTopicYear(builtTopic, 2026);
	assert.ok(yd2026?.accounts, "backend topics must resolve ordinary_expenses lines");
	assert.deepEqual(yd2026.accounts.covered_block_slugs, [{ block: "ordinary_expenses", slug_en: "grants-and-levies" }]);
	const notice = buildTopicPartsSupplementNotice({
		topic: builtTopic,
		yearData: yd2026,
		planYear: 2026,
		originalDoc: origDoc,
		supplements,
		locale: "de",
	});
	assert.ok(notice, "notice must be built for changed levy items");
	const items = notice.allChanges.length > 0 ? notice.allChanges : notice.topChanges;
	const labels = items.map((c) => c.label);
	assert.deepEqual(
		labels.sort(),
		["Umlage A", "Umlage B"],
		`L6: topic supplement notice must never include unit B row 15 (Sonstige B), got ${JSON.stringify(labels)}`,
	);

	// Also verify compact-brief partial-dropped row-header summation uses (block, slug_en) per unit (never row 15 from unit A in unit B).
	const unitADropped = structuredClone(unitA);
	unitADropped.tables[0].lines[1].amounts = [null]; // 5372000 dropped in unit A (row 15 = 1_000)
	// Add a partial second item so mode is partial-dropped (not full rows-fallback)
	unitADropped.tables[0].lines.push({
		row: 15,
		item: "5399000",
		breakdown: true,
		total: false,
		groups: ["53"],
		label: "Sonstige Transferaufwendungen",
		page: 10,
		amounts: [null],
		replaced: [makeRep(100)],
		block: "ordinary_expenses",
		plain_de: "Zuschüsse & Umlagen",
		plain_en: "Grants & levies",
		slug_de: "zuschuesse-und-umlagen",
		slug_en: "grants-and-levies",
	});
	const unitBDropped = structuredClone(unitB);
	unitBDropped.tables[0].lines[3].amounts = [null]; // 5372000 dropped in unit B (row 16 = 3_000, row 15 = 77_000!)
	const builtDroppedTopic = buildSyntheticTopicsList({
		topicConfigs: [{ ...topicCfg, itemsGroupRest: false }],
		budget: synthBudget,
		taskTreesByPlanYear: { 2026: tree },
		detailsByPlanYear: { 2026: { "finanz-a": unitADropped, "finanz-b": unitBDropped } },
	}).topics[0];
	const briefFiles = renderCompactBriefs({
		locale: "de",
		site: "https://haushalt.example.invalid/",
		budget: synthBudget,
		documents: [origDoc],
		snapshots: new Map([
			[
				2026,
				{
					planYear: 2026,
					columns: [{ column: 1, kind: "plan", role: "plan", fiscal_year: 2026 }],
					heldBack: 0,
					document: origDoc,
					taskIndex,
				},
			],
		]),
		accountsByYear: new Map(),
		incomeByYear: new Map(),
		supplementBundles: [],
		population: null,
		financeStats: null,
		topics: [builtDroppedTopic],
	});
	const topicsFile = briefFiles.find((f) => f.topic === "topics");
	assert.ok(topicsFile, "topics brief must be emitted");
	assert.equal(
		topicsFile.text.includes("78.000"),
		false,
		`L6: compact-brief must not add unit B row 15 Sonstige (77.000) into grants-and-levies row sum, got:\n${topicsFile.text}`,
	);
	assert.ok(
		topicsFile.text.includes("4.000 €"),
		`L6: compact-brief must sum grants-and-levies across unit A (row 15: 1.000) + unit B (row 16: 3.000) = 4.000 €, got:\n${topicsFile.text}`,
	);
});

test("Review 4 L5: topic taxes cross-link appears iff the target income-taxes detail page exists", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-topic-crosslink-"));
	const distDir = path.join(tmpBase, "dist");
	const taxesApiRoot = path.join(pkgRoot, "tests/fixture-taxes/api");

	const fileExists = async (p) => {
		try {
			await access(p);
			return true;
		} catch {
			return false;
		}
	};

	try {
		const apiCopy = path.join(tmpBase, "api");
		await cp(taxesApiRoot, apiCopy, { recursive: true });
		// Clear taxes drilldown on 2023 so the build exercises both target-exists (2024/2025/2026)
		// and target-absent (2023) in one site build.
		const inc2023Path = path.join(apiCopy, "v1/budget/999990000000/income/2023.json");
		const inc2023 = JSON.parse(await readFile(inc2023Path, "utf8"));
		for (const viewKey of ["default", "planned", "plan_actual"]) {
			const view = inc2023[viewKey];
			if (!view) continue;
			view.drilldown_slugs_en = (view.drilldown_slugs_en ?? []).filter((s) => s !== "taxes");
			for (const k of view.kinds ?? []) {
				if (k.slug_en === "taxes") {
					k.has_drilldown = false;
					k.accounts = [];
					k.netted_accounts = [];
				}
			}
		}
		await writeFile(inc2023Path, JSON.stringify(inc2023), "utf8");

		const topicsFile = path.join(tmpBase, "topics.toml");
		await writeFile(
			topicsFile,
			[
				"[[topics]]",
				'id = "steuern"',
				'name_de = "Steuern und Zuweisungen"',
				'name_en = "Taxes and grants"',
				'description_de = "Grundsteuer, Gewerbesteuer und Zuweisungen."',
				'description_en = "Property tax, trade tax, and grants."',
				'measure = "income"',
				'synonyms_de = ["Steuern", "Grundsteuer", "Gewerbesteuer"]',
				'synonyms_en = ["taxes", "property tax", "trade tax"]',
				'codes = ["6.1.1"]',
				"unit_names = []",
				'items = ["4011000", "4012000", "4013000", "4021000", "411"]',
				"items_group_rest = true",
				"",
			].join("\n"),
			"utf8",
		);

		buildSiteToOutDir(apiCopy, distDir, { HAUSHALT_TOPICS_FILE: topicsFile });
		let withLink = 0;
		let withoutLink = 0;
		for (const yr of [2023, 2024, 2025, 2026]) {
			for (const [topicRel, defaultTarget, planTarget] of [
				[`${yr}/themen/steuern/index.html`, `/${yr}/einnahmen/steuern/`, `/${yr}/plan/einnahmen/steuern/`],
				[`en/${yr}/topics/steuern/index.html`, `/en/${yr}/income/taxes/`, `/en/${yr}/plan/income/taxes/`],
			]) {
				const topicPath = path.join(distDir, topicRel);
				if (!(await fileExists(topicPath))) continue;
				const html = await readFile(topicPath, "utf8");
				const linkMatch = html.match(/data-topic-cross-link="taxes"[^>]*>[\s\S]*?<a[^>]*href="([^"]+)"/);
				const defaultExists = await fileExists(path.join(distDir, defaultTarget.slice(1), "index.html"));
				const planExists = await fileExists(path.join(distDir, planTarget.slice(1), "index.html"));
				const anyTargetExists = defaultExists || planExists;
				assert.equal(
					Boolean(linkMatch),
					anyTargetExists,
					`${topicRel}: taxes cross-link presence (${Boolean(linkMatch)}) must match target page existence (${anyTargetExists})`,
				);
				if (linkMatch) {
					withLink += 1;
					const href = linkMatch[1];
					assert.ok(
						await fileExists(path.join(distDir, href.slice(1), "index.html")),
						`${topicRel}: cross-link href ${href} must point to an existing built page`,
					);
				} else {
					withoutLink += 1;
				}
			}
		}
		assert.ok(withLink >= 4, `expected at least 4 taxes topic pages with cross-link, got ${withLink}`);
		assert.ok(
			withoutLink >= 2,
			`expected at least 2 taxes topic pages without cross-link (2023 DE/EN), got ${withoutLink}`,
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("hh-arch-topics: old frozen release without topics.json aborts portal build with release-and-freeze-again hint", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-old-topics-release-"));
	try {
		const apiCopy = path.join(tmpBase, "api");
		const distDir = path.join(tmpBase, "dist");
		await cp(path.join(pkgRoot, "tests/fixture/api"), apiCopy, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		await cp(path.join(pkgRoot, "tests/fixture/manifest.json"), path.join(tmpBase, "manifest.json"));
		// Remove topics.json to simulate a frozen release created before hh-arch-topics.
		await rm(path.join(apiCopy, "v1/budget/999990000000/topics.json"));

		const res = buildSiteToOutDir(apiCopy, distDir, {}, { allowFailure: true });
		assert.notEqual(res.status, 0, "astro build must fail loudly when topics.json is absent");
		const combined = `${res.stdout}\n${res.stderr}`;
		assert.match(
			combined,
			/haushalt release.*haushalt freeze.*again/i,
			`Expected explicit release-and-freeze-again instruction, got:\n${combined}`,
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
