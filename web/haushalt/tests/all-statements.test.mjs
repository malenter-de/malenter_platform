// Unit and built-site tests for hh-all-statements:
// - zero_table formatting, grouping (once per page), and printed-totals reachability
// - 0-held-back release produces ZERO "zurückgehalten" / "withheld" / "held back"
//   wording across all HTML pages, compact briefs, and /llms.txt
// - tax_overview_unreadable renders on /daten/ and /en/data/ with PDF #page= link
// - unfilled prior-year actual column is skipped by prepareAccountsExplainProps
// - missing cash_check / column_checks aborts the build with refreeze hint

import assert from "node:assert/strict";
import { cp, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import {
	buildFoldableCorrectionDisclosure,
	collectPageCorrections,
	formatCorrectionLine,
} from "../src/lib/corrections.ts";
import { prepareAccountsExplainProps } from "../src/lib/explain-props.ts";
import {
	ACCOUNTS_COLUMN_CHECK_REFREEZE_HINT,
	CASH_CHECK_REFREEZE_HINT,
	validateAccountsColumnChecks,
	validateCaveatsPayload,
} from "../src/lib/row-blocks.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { enrichApiDir } from "./helpers/row-meta.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture");

async function walkFiles(dir) {
	const out = [];
	for (const entry of await readdir(dir, { withFileTypes: true })) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			out.push(...(await walkFiles(full)));
		} else {
			out.push(full);
		}
	}
	return out;
}

test("hh-all-statements (unit): zero_table formatting, single-disclosure grouping, unfilled skip and refreeze validation", () => {
	const doc = {
		plan_year: 2025,
		kind: "budget_plan",
		title: "Haushaltsplan 2025",
		official_url: "https://example.invalid/plan-2025.pdf",
		sha256: "a".repeat(64),
		pages: 580,
		fetched_at: "2026-12-25T10:00:00Z",
		tables: 138,
		held_back: 0,
	};
	const unitRef = {
		slug: "budgetgruppe-3103",
		level: "Budgetgruppe",
		key: "3103",
		name: "Brandschutz",
		is_whole_budget: false,
	};
	const zeroRes = {
		kind: "zero_table",
		unit: unitRef,
		statement: "result",
		part: 1,
		page: 179,
		printed_unit: null,
		row: null,
		item: null,
		label: null,
		column: null,
		fiscal_year: null,
		column_kind: null,
		figure_kind: null,
		printed_eur: null,
		corrected_eur: null,
		note: "Der Plan druckt hier den gesamten Haushalt; tatsächlich gilt für diese Budgetgruppe 0 €, und die Feuerwehr steht in Budgetgruppe 8101.",
		note_en:
			"The plan prints the whole budget here; the actual budget for this group is €0, and the fire brigade is in budget group 8101.",
		group_id: "plan-2025-bg3103-3104-overall-print",
		printed_pages: [179],
		evidence_pages: [77, 81, 375],
		printed_source: "overall",
		printed_totals: [
			{
				column: 6,
				kind: "plan",
				fiscal_year: 2025,
				income_eur: 29_735_450,
				expenses_eur: 31_872_800,
				result_eur: -2_137_350,
			},
		],
	};
	const zeroFin = {
		...zeroRes,
		statement: "financial",
		page: 210,
		printed_pages: [210, 211],
		printed_totals: [
			{
				column: 6,
				kind: "plan",
				fiscal_year: 2025,
				operating_in_eur: 29_000_750,
				operating_out_eur: 30_045_100,
			},
		],
	};

	const lineDe = formatCorrectionLine(zeroRes, doc, "de");
	assert.equal(lineDe.kind, "zero_table");
	assert.match(lineDe.pageHref, /#page=179$/);
	assert.match(lineDe.note, /Budgetgruppe 8101/);

	const lineEn = formatCorrectionLine(zeroRes, doc, "en");
	assert.equal(lineEn.kind, "zero_table");
	assert.match(lineEn.note, /budget group 8101/);
	assert.equal(lineEn.noteLang, undefined);

	// Both tables of one unit sharing a group_id fold into ONE disclosure on the page.
	const pageDisc = collectPageCorrections({
		sources: [
			{ doc, corrections: [zeroRes], year: 2025, tag: "table-result-1" },
			{ doc, corrections: [zeroFin], year: 2025, tag: "table-financial-1" },
		],
		exclusiveBelowTagPrefix: "table-",
		locale: "de",
	});
	assert.equal(pageDisc.above, null);
	assert.equal(pageDisc.belowByTag.size, 0);
	assert.ok(pageDisc.below !== null);
	assert.match(pageDisc.below.summary, /berichtigt/i);
	assert.equal(pageDisc.below.groups.length, 1);
	assert.equal(pageDisc.below.groups[0].rows.length, 2);
	assert.match(pageDisc.below.groups[0].rows[0].printedText, /29\.735\.450/);
	assert.match(pageDisc.below.groups[0].rows[0].shownText, /0\s*€/);

	const enDisc = buildFoldableCorrectionDisclosure({
		entries: [{ doc, corrections: [zeroRes], year: 2025 }],
		locale: "en",
	});
	assert.ok(enDisc !== null);
	assert.match(enDisc.summary, /corrected/i);

	// M1 (review_1 round 3): financial-only short-form change must NEVER emit "headline figure changed"
	// on result-headline disclosures when anyShortFormChanged is false.
	const m1Amend = {
		kind: "amend",
		unit: {
			slug: "gesamthaushalt",
			level: "Gesamthaushalt",
			key: null,
			name: "Gesamthaushalt",
			is_whole_budget: true,
		},
		statement: "result",
		part: 1,
		page: 85,
		printed_unit: null,
		row: 10,
		item: null,
		label: "Erträge",
		column: 6,
		fiscal_year: 2024,
		column_kind: "plan",
		figure_kind: "plan",
		printed_eur: 27_211_900,
		corrected_eur: 27_161_900,
		note: "Zwei Zahlenstände.",
		note_en: "Two sets of figures.",
		group_id: "m1-group",
		block: "ordinary_income",
		total: true,
	};
	for (const [locale, forbiddenHeadlineRe] of [
		["de", /angezeigte Hauptzahl/i],
		["en", /headline figure shown/i],
	]) {
		const m1Out = collectPageCorrections({
			locale,
			caveats: { documents: [], checks: [], plans: [], accounts: [], series: [] },
			sources: [
				{
					doc,
					corrections: [m1Amend],
					year: 2024,
					anyShortFormChanged: false,
					measures: [
						{
							measure: "income",
							printed_eur: 27_211_900,
							shown_eur: 27_161_900,
							diff_eur: -50_000,
							changes_short_form: false,
							group_ids: ["m1-group"],
						},
						{
							measure: "operating_in",
							printed_eur: 26_553_700,
							shown_eur: 26_503_700,
							diff_eur: -50_000,
							changes_short_form: true,
							group_ids: ["m1-group"],
						},
					],
				},
			],
		});
		assert.equal(m1Out.above, null, `${locale}: M1 financial-only short-form change must stay below`);
		assert.ok(m1Out.below !== null, `${locale}: M1 expected below disclosure`);
		assert.doesNotMatch(
			JSON.stringify(m1Out.below),
			forbiddenHeadlineRe,
			`${locale}: M1 notice must not claim headline figure changed when anyShortFormChanged is false`,
		);
	}

	// A notice below the content (the year is not the page's own) still says that its
	// rounded result figure changed, never the opposite.
	for (const [locale, changedRe, unchangedRe] of [
		["de", /angezeigte Hauptzahl/i, /ändert sich nicht/i],
		["en", /headline figure shown/i, /does not change/i],
	]) {
		const out = collectPageCorrections({
			locale,
			caveats: { documents: [], checks: [], plans: [], accounts: [], series: [] },
			sources: [
				{
					doc,
					corrections: [m1Amend],
					year: 2022,
					anyShortFormChanged: false,
					measures: [
						{
							measure: "expenses",
							printed_eur: 3_000_000,
							shown_eur: 1_000_000,
							diff_eur: -2_000_000,
							changes_short_form: true,
							group_ids: ["m1-group"],
						},
					],
				},
			],
		});
		assert.equal(out.above, null, `${locale}: another year's correction stays below`);
		assert.match(JSON.stringify(out.below), changedRe);
		assert.doesNotMatch(JSON.stringify(out.below), unchangedRe);
	}

	// The printed totals of a zeroed table are those of the page's year, not of the plan's own.
	const olderTotals = {
		...zeroRes,
		printed_totals: [
			{ column: 4, kind: "result", fiscal_year: 2023, income_eur: 26_276_236, expenses_eur: 25_701_045 },
			...zeroRes.printed_totals,
		],
	};
	for (const [year, printed, foreign] of [
		[2023, "26.276.236", "29.735.450"],
		[2025, "29.735.450", "26.276.236"],
	]) {
		const text = JSON.stringify(
			collectPageCorrections({ locale: "de", sources: [{ doc, corrections: [olderTotals], year }] }),
		);
		assert.ok(text.includes(printed), `${year}: expected its own printed total ${printed}`);
		assert.ok(!text.includes(foreign), `${year}: must not show the total of another year`);
	}

	// prepareAccountsExplainProps skips an unfilled prior-year actual column.
	const mockAccounts = {
		release: { label: "2026-12-25.1", released_at: "2026-12-25T10:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Muster", level: "municipality" },
		fiscal_year: 2019,
		document: { ...doc, kind: "annual_accounts", plan_year: 2019 },
		columns: [
			{ column: 4, kind: "result", role: "actual", fiscal_year: 2018, label: "Ergebnis 2018", unfilled: true },
			{ column: 5, kind: "plan", role: "updated_plan", fiscal_year: 2019, label: "Ansatz 2019" },
			{ column: 6, kind: "result", role: "actual", fiscal_year: 2019, label: "Ist 2019" },
		],
		result: [
			{
				row: 1,
				block: "ordinary_income",
				total: false,
				plain_de: "Steuern",
				plain_en: "Taxes",
				slug_de: "steuern",
				slug_en: "taxes",
				label: "Steuern",
				sign: 1,
				feeds: 10,
				amounts: [0, 1000, 1200],
				items: [],
			},
			{
				row: 11,
				block: "ordinary_expenses",
				total: false,
				plain_de: "Personal",
				plain_en: "Staff",
				slug_de: "personal",
				slug_en: "staff",
				label: "Personal",
				sign: -1,
				feeds: 17,
				amounts: [0, 900, 950],
				items: [],
			},
		],
		financial: [],
		checks: { previous_year: null, plan_comparisons: [], column_checks: [] },
	};
	const mockSummary = {
		sha256: doc.sha256,
		totals: { fiscal_year: 2019, role: "actual", income: 1200, expenses: 950, result: 250 },
		updated_plan: { fiscal_year: 2019, role: "plan", income: 1000, expenses: 900, result: 100 },
		financial: null,
	};
	const explainUnfilled = prepareAccountsExplainProps(mockAccounts, mockSummary, "de");
	assert.ok(explainUnfilled !== null);
	// No prior-year comparison because 2018 is marked unfilled: true!
	assert.equal(explainUnfilled.change, null);

	// When 2018 is filled (not unfilled), change IS populated with the 2018 comparison.
	const filledAccounts = {
		...mockAccounts,
		columns: mockAccounts.columns.map((c) => (c.fiscal_year === 2018 ? { ...c, unfilled: false } : c)),
		result: mockAccounts.result.map((r, i) => ({ ...r, amounts: [i === 0 ? 800 : 700, r.amounts[1], r.amounts[2]] })),
	};
	const explainFilled = prepareAccountsExplainProps(filledAccounts, mockSummary, "de");
	assert.ok(explainFilled !== null);
	assert.ok(explainFilled.change !== null);
	assert.match(explainFilled.change.heading, /Vorjahr/);
	assert.match(JSON.stringify(explainFilled.change), /2018/);

	// Missing cash_check aborts validateCaveatsPayload with refreeze hint.
	assert.throws(
		() =>
			validateCaveatsPayload(
				{
					release: mockAccounts.release,
					area: mockAccounts.area,
					checks: [
						{
							sha256: "a".repeat(64),
							doc_kind: "budget_plan",
							plan_year: 2025,
							status: "none",
							total_corrections_count: 0,
							group_count: 0,
							root_result_affected_count: 0,
							root_result_short_changed_count: 0,
							root_financial_affected_count: 0,
							root_financial_short_changed_count: 0,
							unused_row_corrections_count: 0,
							held_back_result_count: 0,
							held_back_financial_count: 0,
							confirmed_complete_columns: [],
						},
					],
					documents: [
						{
							sha256: "a".repeat(64),
							plan_year: 2025,
							correction_count: 0,
							groups: [],
							unused_row_corrections: [],
							held_back: { total_count: 0, result_count: 0, financial_count: 0, tables: [] },
							check: {
								sha256: "a".repeat(64),
								doc_kind: "budget_plan",
								plan_year: 2025,
								status: "none",
								total_corrections_count: 0,
								group_count: 0,
								root_result_affected_count: 0,
								root_result_short_changed_count: 0,
								root_financial_affected_count: 0,
								root_financial_short_changed_count: 0,
								unused_row_corrections_count: 0,
								held_back_result_count: 0,
								held_back_financial_count: 0,
								confirmed_complete_columns: [],
							},
						},
					],
					plans: [],
					accounts: [],
					series: [],
				},
				"/v1/budget/999990000000/caveats",
			),
		(err) => err instanceof Error && err.message.includes(CASH_CHECK_REFREEZE_HINT),
	);

	// Missing column_checks aborts validateAccountsColumnChecks with refreeze hint.
	assert.throws(
		() =>
			validateAccountsColumnChecks(
				{ previous_year: null, plan_comparisons: [] },
				"/v1/budget/999990000000/accounts/2019",
			),
		(err) => err instanceof Error && err.message.includes(ACCOUNTS_COLUMN_CHECK_REFREEZE_HINT),
	);
});

test("hh-all-statements (built): 0-held-back release omits withheld wording, renders zero_table once and shows tax_overview_unreadable", async () => {
	const tmpDir = await mkdtemp(path.join(os.tmpdir(), "hh-all-statements-built-"));
	try {
		const copyRoot = path.join(tmpDir, "fixture");
		await cp(fixtureRoot, copyRoot, { recursive: true });
		const apiDir = path.join(copyRoot, "api");
		const arsDir = path.join(apiDir, "v1/budget/999990000000");

		// 1. Remove every held-back table from all fixture JSONs, add tax_overview_unreadable
		//    on Plan 2025 (p. 15) and add a zero_table correction on one 2026 unit.
		const targetUnitSlug = "produktbudget-11101";
		const zeroNoteDe =
			"Der Plan druckt hier den gesamten Haushalt; tatsächlich gilt für diese Budgetgruppe 0 €, und die Feuerwehr steht in Budgetgruppe 8101.";
		const zeroNoteEn =
			"The plan prints the whole budget here; the actual budget for this group is €0, and the fire brigade is in budget group 8101.";

		const docsPath = path.join(arsDir, "documents.json");
		const docsPayload = JSON.parse(await readFile(docsPath, "utf8"));
		let zeroCorrs = [];
		const replaceTargetCorrs = (_existing, toAdd) => [...toAdd];
		for (const doc of docsPayload.documents) {
			doc.held_back = 0;
			doc.held_back_tables = [];
			if (doc.plan_year === 2025) {
				doc.tax_overview_unreadable = [{ page: 15, reason: "no_text_layer" }];
			}
			if (doc.plan_year === 2026) {
				const zeroUnit = {
					slug: targetUnitSlug,
					level: "Produktbudget",
					key: "11101",
					name: "Gremien und Verwaltung",
					is_whole_budget: false,
				};
				zeroCorrs = [
					{
						kind: "zero_table",
						unit: zeroUnit,
						statement: "result",
						part: 1,
						page: 179,
						printed_unit: null,
						row: null,
						item: null,
						label: null,
						column: null,
						fiscal_year: null,
						column_kind: null,
						figure_kind: null,
						printed_eur: null,
						corrected_eur: null,
						note: zeroNoteDe,
						note_en: zeroNoteEn,
						group_id: "plan-2026-zero-test",
						printed_pages: [179],
						evidence_pages: [77, 81, 375],
						printed_source: "overall",
						printed_totals: [
							{
								column: 6,
								kind: "plan",
								fiscal_year: 2026,
								income_eur: 29_735_450,
								expenses_eur: 31_872_800,
								result_eur: -2_137_350,
							},
						],
					},
					{
						kind: "zero_table",
						unit: zeroUnit,
						statement: "financial",
						part: 1,
						page: 210,
						printed_unit: null,
						row: null,
						item: null,
						label: null,
						column: null,
						fiscal_year: null,
						column_kind: null,
						figure_kind: null,
						printed_eur: null,
						corrected_eur: null,
						note: zeroNoteDe,
						note_en: zeroNoteEn,
						group_id: "plan-2026-zero-test",
						printed_pages: [210, 211],
						evidence_pages: [77, 81, 375],
						printed_source: "overall",
						printed_totals: [
							{
								column: 6,
								kind: "plan",
								fiscal_year: 2026,
								operating_in_eur: 27_951_700,
								operating_out_eur: 28_925_700,
								investing_in_eur: 5_216_500,
								investing_out_eur: 11_713_100,
							},
						],
					},
				];
				doc.corrections = replaceTargetCorrs(doc.corrections, zeroCorrs);
			}
		}
		await writeFile(docsPath, `${JSON.stringify(docsPayload, null, "\t")}\n`, "utf8");

		// Clear held_back on budget.json, plans/*.json, units/*.json, and attach tax_overview_unreadable / zeroCorrs.
		const budgetPath = path.join(arsDir, "../999990000000.json");
		const budgetPayload = JSON.parse(await readFile(budgetPath, "utf8"));
		for (const p of budgetPayload.plans) {
			p.document.held_back = 0;
			p.document.held_back_tables = [];
			if (p.plan_year === 2025) {
				p.document.tax_overview_unreadable = [{ page: 15, reason: "no_text_layer" }];
			}
			if (p.plan_year === 2026 && zeroCorrs.length > 0) {
				p.document.corrections = replaceTargetCorrs(p.document.corrections, zeroCorrs);
			}
		}
		await writeFile(budgetPath, `${JSON.stringify(budgetPayload, null, "\t")}\n`, "utf8");

		for (const py of [2025, 2026]) {
			const planPath = path.join(arsDir, `plans/${py}.json`);
			const planPayload = JSON.parse(await readFile(planPath, "utf8"));
			planPayload.document.held_back = 0;
			planPayload.document.held_back_tables = [];
			if (py === 2025) {
				planPayload.document.tax_overview_unreadable = [{ page: 15, reason: "no_text_layer" }];
			}
			if (py === 2026 && zeroCorrs.length > 0) {
				planPayload.document.corrections = replaceTargetCorrs(planPayload.document.corrections, zeroCorrs);
			}
			await writeFile(planPath, `${JSON.stringify(planPayload, null, "\t")}\n`, "utf8");

			const unitsDir = path.join(arsDir, `plans/${py}/units`);
			for (const fname of await readdir(unitsDir)) {
				if (!fname.endsWith(".json")) continue;
				const uPath = path.join(unitsDir, fname);
				const uPayload = JSON.parse(await readFile(uPath, "utf8"));
				uPayload.document.held_back = 0;
				uPayload.document.held_back_tables = [];
				if (py === 2026 && zeroCorrs.length > 0) {
					uPayload.document.corrections = replaceTargetCorrs(uPayload.document.corrections, zeroCorrs);
				}
				await writeFile(uPath, `${JSON.stringify(uPayload, null, "\t")}\n`, "utf8");
			}
		}

		// Inject M3 skipped_pages (4 memo + 250 Teilfinanzplan B) onto the 2025 document to verify
		// /daten/ and /en/data/ fold them into ONE quiet line per document without listing 250 pages.
		const manySkippedPages = [
			...[76, 86, 92, 93].map((page) => ({ page, reason: "memo page (nachrichtlich)" })),
			...Array.from({ length: 250 }, (_, idx) => ({
				page: 100 + idx,
				reason: "Teilfinanzplan B (project investment list; not yet read)",
			})),
		];
		const skippedDocsPath = path.join(arsDir, "documents.json");
		const skippedDocsPayload = JSON.parse(await readFile(skippedDocsPath, "utf8"));
		for (const d of skippedDocsPayload.documents) {
			if (d.plan_year === 2025 && d.kind === "budget_plan") {
				d.skipped_pages = manySkippedPages;
			}
		}
		await writeFile(skippedDocsPath, `${JSON.stringify(skippedDocsPayload, null, "\t")}\n`, "utf8");

		// Regenerate caveats/series/income/topics/etc. via gen-fixture-income.py.
		await enrichApiDir(apiDir);

		// M1 (review_1 round 3): inject a 2024-style root correction on plan 2025 whose result
		// measures keep their short form (any_short_form_changed: false) while a financial measure
		// (operating_in) changes its short form (changes_short_form: true). Built root, department,
		// income, and gesamthaushalt pages must NOT say "angezeigte Hauptzahl" / "headline figure shown".
		const caveatsPathForM1 = path.join(arsDir, "caveats.json");
		const caveatsForM1 = JSON.parse(await readFile(caveatsPathForM1, "utf8"));
		const plan2025Doc = skippedDocsPayload.documents.find((d) => d.plan_year === 2025 && d.kind === "budget_plan");
		if (plan2025Doc) {
			const m1Corr = {
				kind: "amend",
				unit: {
					slug: "gesamthaushalt",
					level: "Gesamthaushalt",
					key: null,
					name: "Gesamthaushalt",
					is_whole_budget: true,
				},
				statement: "result",
				part: 1,
				page: 85,
				printed_unit: null,
				row: 10,
				item: null,
				label: "Erträge",
				column: 3,
				fiscal_year: 2025,
				column_kind: "plan",
				figure_kind: "planned",
				printed_eur: 27_211_900,
				corrected_eur: 27_161_900,
				note: "Zwei Zahlenstände im Gesamtplan.",
				note_en: "Two sets of figures in the overall plan.",
				group_id: "m1-fin-short-only",
				block: "ordinary_income",
				total: true,
			};
			const m1DocCav = caveatsForM1.documents.find((d) => d.sha256 === plan2025Doc.sha256);
			if (m1DocCav) {
				m1DocCav.groups = [
					...(m1DocCav.groups ?? []),
					{
						id: "m1-fin-short-only",
						title_de: "Zwei Zahlenstände",
						title_en: "Two sets of figures",
						reason_de: "Zwei Zahlenstände im Gesamtplan.",
						reason_en: "Two sets of figures in the overall plan.",
						correction_count: 1,
						corrections: [m1Corr],
					},
				];
			}
			const m1PlanCav = caveatsForM1.plans.find((p) => p.plan_year === 2025);
			if (m1PlanCav) {
				const m1Measures = [
					{
						measure: "income",
						printed_eur: 27_211_900,
						shown_eur: 27_161_900,
						diff_eur: -50_000,
						changes_short_form: false,
						group_ids: ["m1-fin-short-only"],
					},
					{
						measure: "operating_in",
						printed_eur: 26_553_700,
						shown_eur: 26_503_700,
						diff_eur: -50_000,
						changes_short_form: true,
						group_ids: ["m1-fin-short-only"],
					},
				];
				for (const lens of ["task", "department"]) {
					m1PlanCav.lenses[lens] ??= [];
					let rootNode = m1PlanCav.lenses[lens].find((n) => n.id === "root");
					if (!rootNode) {
						rootNode = { id: "root", kind: "root", unit_slug: null, columns: [], moved_away_refiles: [] };
						m1PlanCav.lenses[lens].push(rootNode);
					}
					const col = rootNode.columns.find((c) => c.fiscal_year === 2025 && c.role === "plan");
					if (col) {
						col.any_short_form_changed = false;
						col.direct_corrections = [m1Corr];
						col.measures = m1Measures;
					} else {
						rootNode.columns.push({
							fiscal_year: 2025,
							role: "plan",
							figure_kind: "planned",
							any_short_form_changed: false,
							direct_corrections: [m1Corr],
							descendant_corrections: [],
							financial_direct_corrections: [],
							descendant_unit_slugs: [],
							held_back_result_tables: [],
							held_back_financial_tables: [],
							held_back_confirmed_complete: false,
							measures: m1Measures,
						});
					}
				}
			}
			await writeFile(caveatsPathForM1, `${JSON.stringify(caveatsForM1, null, "\t")}\n`, "utf8");
		}

		// 2. Build the site into tmpDir/dist.
		const distDir = path.join(tmpDir, "dist");
		const buildRes = buildSiteToOutDir(apiDir, distDir, {
			BEVOELKERUNG_API_DIR: path.join(copyRoot, "population/api"),
			FINANZSTATISTIK_API_DIR: path.join(copyRoot, "finanzstatistik/api"),
		});
		assert.equal(buildRes.status, 0, `build failed:\n${buildRes.stderr}\n${buildRes.stdout}`);

		// 3. Assert ZERO occurrences of withheld / held back / zurückgehalten across ALL HTML, .txt, and llms.txt!
		const forbiddenRe = /zurückgehalten|withheld|held[\s-]back/i;
		const offenders = [];
		// A part of 0 EUR has a row in the list, but no slice and no number in the ring.
		const zeroSlices = [];
		for (const file of await walkFiles(distDir)) {
			if (!/\.(html|txt)$/i.test(file)) continue;
			const content = await readFile(file, "utf8");
			if (/data-ring-segment="\d+"[^>]*><title>[^<]*: (?:0\s€|€0) \(/.test(content)) {
				zeroSlices.push(path.relative(distDir, file));
			}
			// Strip CSS class names / data attributes before checking visible text & machine text.
			const text = file.endsWith(".html")
				? content
						.replace(/<style\b[\s\S]*?<\/style>/gi, " ")
						.replace(/<script\b[\s\S]*?<\/script>/gi, " ")
						.replace(/<[^>]+>/g, " ")
				: content;
			if (forbiddenRe.test(text)) {
				const m = text.match(/.{0,40}(?:zurückgehalten|withheld|held[\s-]back).{0,40}/i);
				offenders.push(`${path.relative(distDir, file)}: ${m?.[0] ?? ""}`);
			}
		}
		assert.deepEqual(
			offenders,
			[],
			`0-held-back release must not mention withheld/held-back:\n${offenders.join("\n")}`,
		);
		assert.deepEqual(zeroSlices, [], `the ring draws a slice for a part of 0 EUR:\n${zeroSlices.join("\n")}`);

		// 4. Data pages display tax_overview_unreadable (p. 15) and ONE quiet skipped_pages line in both DE and EN.
		for (const [route, expectedSkippedRe] of [
			[
				"daten/index.html",
				/Nicht als Tabelle eingelesen: 4 nachrichtliche Seiten, 250 Seiten Teilfinanzplan B \(Maßnahmenlisten\)\./,
			],
			["en/data/index.html", /Not read as tables: 4 memo pages, 250 Teilfinanzplan B pages \(project lists\)\./],
		]) {
			const html = await readFile(path.join(distDir, route), "utf8");
			assert.match(html, /data-doc-unreadable-tax/, `${route}: missing data-doc-unreadable-tax`);
			assert.match(html, /#page=15/, `${route}: missing #page=15 link for unreadable tax overview`);
			const skippedLines = html.match(/data-doc-skipped-pages/g) ?? [];
			assert.equal(skippedLines.length, 1, `${route}: expected exactly 1 quiet skipped-pages line`);
			assert.match(html, expectedSkippedRe, `${route}: skipped-pages quiet line text mismatch`);
			// Must NEVER list individual page numbers for 250 skipped pages.
			assert.doesNotMatch(html, /#page=349/, `${route}: must not list 250 individual skipped page numbers`);
		}
		// No page other than /daten/ and /en/data/ may render data-doc-skipped-pages.
		for (const file of await walkFiles(distDir)) {
			if (!file.endsWith(".html")) continue;
			const rel = path.relative(distDir, file);
			if (rel === "daten/index.html" || rel === "en/data/index.html") continue;
			const html = await readFile(file, "utf8");
			assert.doesNotMatch(html, /data-doc-skipped-pages/, `${rel}: skipped pages belong only on /daten/ and /en/data/`);
		}

		// 5. Method pages omit #held-back, keep corrections link, and never claim contradicted tables are omitted (M2).
		for (const [route, forbiddenMethodRe] of [
			["methode/index.html", /zeigen wir die betroffene Tabelle nicht/i],
			["en/method/index.html", /do not show the table concerned/i],
		]) {
			const html = await readFile(path.join(distDir, route), "utf8");
			assert.doesNotMatch(
				html,
				/data-method-held-back/,
				`${route}: must omit held-back section when totalHeldBack===0`,
			);
			assert.doesNotMatch(
				html,
				forbiddenMethodRe,
				`${route}: M2 — method page must not say tables with contradictions are not shown`,
			);
			assert.match(html, /data-method-corrections-link/, `${route}: must keep corrections.toml link`);
		}

		// 5b. M1 (built): plan 2025 root/department pages with financial-only short-form change
		// must render the notice below and must NOT say the headline figure changed.
		for (const [route, forbiddenHeadlineRe] of [
			["2025/index.html", /angezeigte Hauptzahl/i],
			["2025/amt/index.html", /angezeigte Hauptzahl/i],
			["en/2025/index.html", /headline figure shown/i],
			["en/2025/department/index.html", /headline figure shown/i],
		]) {
			const filePath = path.join(distDir, route);
			const html = await readFile(filePath, "utf8");
			assert.match(html, /Zwei Zahlenstände|Two sets of figures/, `${route}: M1 fixture notice missing`);
			assert.doesNotMatch(
				html,
				forbiddenHeadlineRe,
				`${route}: M1 — built page must not say headline figure changed for financial-only short-form change`,
			);
		}

		// 6. Unit page with zero_table shows the notice ONCE with printed figures reachable.
		for (const [route, expectedNote] of [
			[`2026/einheit/${targetUnitSlug}/index.html`, "Budgetgruppe 8101"],
			[`en/2026/unit/${targetUnitSlug}/index.html`, "budget group 8101"],
		]) {
			const html = await readFile(path.join(distDir, route), "utf8");
			const disclosures = html.match(/data-correction-disclosure/g) ?? [];
			assert.equal(
				disclosures.length,
				1,
				`${route}: expected exactly 1 correction disclosure, got ${disclosures.length}`,
			);
			assert.ok(html.includes(expectedNote), `${route}: missing zero_table notice mentioning ${expectedNote}`);
			assert.match(html, /#page=179/, `${route}: missing #page=179 link for zero_table`);
			assert.match(html, /#page=210/, `${route}: missing #page=210 link for zero_table`);
		}

		// 7. Stripping cash_check from caveats.json aborts the build with the refreeze sentence.
		const caveatsPath = path.join(arsDir, "caveats.json");
		const caveatsPayload = JSON.parse(await readFile(caveatsPath, "utf8"));
		for (const d of caveatsPayload.documents) {
			delete d.cash_check;
		}
		await writeFile(caveatsPath, `${JSON.stringify(caveatsPayload, null, "\t")}\n`, "utf8");
		assert.throws(
			() =>
				buildSiteToOutDir(apiDir, path.join(tmpDir, "dist-fail"), {
					BEVOELKERUNG_API_DIR: path.join(copyRoot, "population/api"),
					FINANZSTATISTIK_API_DIR: path.join(copyRoot, "finanzstatistik/api"),
				}),
			(err) =>
				err instanceof Error &&
				/haushalt_cash_check/i.test(err.message) &&
				/haushalt release.*haushalt freeze/i.test(err.message),
			"build failure must state refreeze instruction for missing cash_check",
		);
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});
