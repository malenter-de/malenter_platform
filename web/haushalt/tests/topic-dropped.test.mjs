// Verification for hh-topic-dropped (Requirements 1–6):
// 1. Red-first unit fixture where a supplement dropped all single accounts of
//    rows 1, 2, and 15 on unit 6.1.1 (committed before fix).
// 2. Full-row topics use the row's in-force amount (difference 0 after zero
//    items); partial-row topics have no figure (null) and show original amounts
//    marked as original; absent is never 0 across topics.ts, income.ts,
//    items-course.ts, and machine-data.ts.
// 3. Topic page renders ring & list by row, ONE supplement notice (not once per
//    account), and ONE clearly marked table of original single accounts below.
// 4. Income drill-down pages (/2026/einnahmen/steuern/, /2026/einnahmen/zuwendungen/
//    and English equivalents) exist again built the same way; no other address
//    changes or disappears.
// 5. Every repetition agrees: per-resident, multi-year course, themen.json,
//    llms.txt, start page, directory, search, CSV downloads, English pages,
//    plus build-time check failing if a topic prints 0 EUR while unit total != 0.
// 6. docs/ideas/haushalt-portal.md documents the rule.

import assert from "node:assert/strict";
import { access, cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { indexLensTree, sumAmounts } from "../src/lib/budget.ts";
import { prepareDirectory } from "../src/lib/directory.ts";
import {
	collectDrilldownIncomeRows,
	extractDistrictStateLevies,
	extractIncomeKindsFromNode,
	extractRowAccounts,
	findDistrictLevyAccount,
	findGeneralFinanceUnits,
} from "../src/lib/income.ts";
import { prepareItemsCourseModel } from "../src/lib/items-course.ts";
import { buildTopicsJson } from "../src/lib/machine-data.ts";
import { buildAccountLinesSupplementNotice, droppedRowsSentence } from "../src/lib/supplements.ts";
import {
	assertTopicHeadlineNotZeroWhenUnitNonZero,
	collectTopicMatchedNodes,
	extractTopicAccountParts,
	prepareTopicItemsCourse,
	prepareTopicYears,
	resolveTopicParts,
} from "../src/lib/topics.ts";
import { parseTopicsToml } from "../src/lib/topics-toml.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";
import { enrichApiDir, enrichLensTree, enrichLine, enrichUnitDetail } from "./helpers/row-meta.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const taxesFixtureRoot = path.join(pkgRoot, "tests/fixture-taxes");
const taxesApiRoot = path.join(taxesFixtureRoot, "api");
const popFixtureApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const astroCache = path.join(pkgRoot, ".astro");

const ORIG_DOC_SHA = "0000000000000000000000000000000000000000000000000000000000000001";
const SUPP_DOC_SHA = "0000000000000000000000000000000000000000000000000000000000000099";

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

async function collectHtmlRoutes(distDir, rel = "") {
	const dir = rel ? path.join(distDir, rel) : distDir;
	const entries = await readdir(dir, { withFileTypes: true });
	const routes = [];
	for (const ent of entries) {
		const nextRel = rel ? `${rel}/${ent.name}` : ent.name;
		if (ent.isDirectory()) {
			routes.push(...(await collectHtmlRoutes(distDir, nextRel)));
		} else if (ent.isFile() && ent.name.endsWith(".html")) {
			routes.push(`/${nextRel}`);
		}
	}
	return routes.sort();
}

async function fileExists(filePath) {
	try {
		await access(filePath);
		return true;
	} catch {
		return false;
	}
}

/**
 * Mutate a cloned fixture-taxes 2026 task tree and unit 61100 detail so that
 * a 1st supplement reprints rows 1, 2, and 15 by row only (dropping every
 * single account item to null with a `replaced` entry) and adds a 0 EUR
 * non-matching item to row 15 to verify "difference 0 after zero items".
 */
function mutateUnit61100ForSupplement(detail61100, taskTree) {
	// Plan 2026 column is index 2 in unit 61100's result table.
	const colIdx = 2;
	const table = detail61100.tables[0];
	const newRowAmounts = new Map([
		[1, 12_500_000], // was 12,300,000 (+200,000)
		[2, 5_000_000], // was 4,700,000 (+300,000)
		[10, 17_500_000], // was 17,000,000 (+500,000)
		[15, 2_850_000], // was 2,710,000 (+140,000)
		[18, 2_850_000], // was 2,710,000 (+140,000)
		[26, 14_650_000], // was 14,290,000 (+360,000)
	]);

	// Add an unmatched 0 EUR item line in row 15 (dropped by supplement) to verify zero items do not break full-row match.
	const row15Idx = table.lines.findIndex((l) => l.row === 15 && l.item === "5373000");
	table.lines.splice(
		row15Idx + 1,
		0,
		enrichLine(
			{
				row: 15,
				item: "5318000",
				breakdown: true,
				total: false,
				groups: ["53"],
				label: "Zuschüsse an übrige Bereiche",
				page: 96,
				amounts: [0, 0, 0, 0],
			},
			"result",
		),
	);

	for (const line of table.lines) {
		if (![1, 2, 10, 15, 18, 26].includes(line.row)) continue;
		const origAmt = line.amounts[colIdx];
		const replaced = new Array(table.columns.length).fill(null);
		if (line.item === null) {
			const updated = newRowAmounts.get(line.row);
			if (updated !== undefined && updated !== origAmt) {
				line.amounts[colIdx] = updated;
				replaced[colIdx] = {
					amount_eur: origAmt,
					document_sha256: ORIG_DOC_SHA,
					page: line.page,
					supplement: 1,
					supplement_document_sha256: SUPP_DOC_SHA,
					supplement_page: 21,
				};
				line.replaced = replaced;
			}
		} else {
			line.amounts[colIdx] = null;
			replaced[colIdx] = {
				amount_eur: origAmt,
				document_sha256: ORIG_DOC_SHA,
				page: line.page,
				supplement: 1,
				supplement_document_sha256: SUPP_DOC_SHA,
				supplement_page: 21,
			};
			line.replaced = replaced;
		}
	}

	// Update unit 61100 and its ancestors in taskTree to match the supplement in force.
	const byId = new Map(taskTree.nodes.map((n) => [n.id, n]));
	let cur = byId.get("unit-produktbudget-61100");
	while (cur) {
		const planFig = cur.figures.find((f) => f.fiscal_year === 2026 && f.role === "plan");
		if (planFig) {
			planFig.replaced = {
				income: planFig.income,
				expenses: planFig.expenses,
				result: planFig.result,
				document_sha256: ORIG_DOC_SHA,
				page: cur.kind === "unit" ? 95 : null,
				supplement: 1,
				supplement_document_sha256: SUPP_DOC_SHA,
				supplement_page: cur.kind === "unit" ? 21 : null,
				...(cur.kind !== "unit" ? { derived: true } : {}),
			};
			planFig.income += 500_000;
			planFig.expenses += 140_000;
			planFig.result += 360_000;
		}
		if (cur.kinds) {
			const planIdx = cur.figures.findIndex((f) => f.fiscal_year === 2026 && f.role === "plan");
			if (planIdx >= 0) {
				for (const [rowNo, delta] of [
					[1, 200_000],
					[2, 300_000],
					[15, 140_000],
				]) {
					const k = cur.kinds.find((entry) => entry.row === rowNo);
					if (k && k.amounts[planIdx] != null) {
						const repArr = k.replaced ?? new Array(k.amounts.length).fill(null);
						repArr[planIdx] = {
							amount_eur: k.amounts[planIdx],
							document_sha256: ORIG_DOC_SHA,
							page: cur.kind === "root" ? 7 : 95,
							supplement: 1,
							supplement_document_sha256: SUPP_DOC_SHA,
							supplement_page: cur.kind === "root" ? 5 : 21,
						};
						k.replaced = repArr;
						k.amounts[planIdx] += delta;
					}
				}
			}
		}
		cur = cur.parent ? byId.get(cur.parent) : null;
	}
}

async function buildDroppedItemsFixture() {
	const taskTree = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const detail61100 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/units/produktbudget-61100.json"), "utf8"),
	);
	mutateUnit61100ForSupplement(detail61100, taskTree);
	return {
		taskTree,
		taskIndex: indexLensTree(taskTree),
		detail61100,
		detailsBySlug: new Map([["produktbudget-61100", detail61100]]),
	};
}

const SAMPLE_TOPICS_TOML = `
[[topics]]
id = "steuern"
name_de = "Steuern und Zuweisungen"
name_en = "Taxes and grants"
description_de = "Grundsteuer, Gewerbesteuer, Einkommen- und Umsatzsteuer sowie allgemeine Zuweisungen."
description_en = "Property tax, trade tax, income and VAT shares, and general grants."
measure = "income"
synonyms_de = ["Steuern", "Grundsteuer", "Gewerbesteuer", "Schlüsselzuweisungen"]
synonyms_en = ["taxes", "property tax", "trade tax", "grants"]
codes = ["6.1.1"]
unit_names = []
items = ["4011000", "4012000", "4013000", "4021000", "4022000", "411"]
items_group_rest = true

[[topics]]
id = "kreisumlage"
name_de = "Kreisumlage und andere Umlagen"
name_en = "District levy and other levies"
description_de = "Kreisumlage, Gewerbesteuerumlage und weitere allgemeine Umlagen."
description_en = "District levy, trade tax levy and other general levies."
measure = "expenses"
synonyms_de = ["Kreisumlage", "Gewerbesteuerumlage", "Umlage", "Umlagen"]
synonyms_en = ["district levy", "trade tax levy", "levy", "levies"]
codes = ["6.1.1"]
unit_names = []
items = ["Umlage"]

[[topics]]
id = "grundsteuer-b"
name_de = "Grundsteuer B"
name_en = "Property tax B"
description_de = "Nur die Grundsteuer B aus dem Bereich Steuern."
description_en = "Property tax B alone from the taxes unit."
measure = "income"
synonyms_de = ["Grundsteuer B"]
synonyms_en = ["property tax b"]
codes = ["6.1.1"]
unit_names = []
items = ["4012000"]
`;

test("Req 1 & 2 (unit): supplement dropping all items of a row uses in-force row totals for full-row topics and null for partial-row topics, never 0 EUR", async () => {
	const { taskIndex, detail61100, detailsBySlug } = await buildDroppedItemsFixture();
	const col = { fiscalYear: 2026, role: "plan" };
	const [steuernTopic, kreisTopic, partialTopic] = parseTopicsToml(SAMPLE_TOPICS_TOML);

	// Empty-set sum helper never returns 0.
	assert.equal(sumAmounts([]), null);
	assert.equal(sumAmounts([0]), 0);
	assert.equal(sumAmounts([10, 20]), 30);

	// Full-row income topic (rows 1 + 2): 12,500,000 + 5,000,000 = 17,500,000 EUR (not 0!).
	const resolvedSteuern = resolveTopicParts(steuernTopic, taskIndex, col);
	const accSteuern = extractTopicAccountParts({
		topic: steuernTopic,
		resolved: resolvedSteuern,
		taskIndex,
		detailsBySlug,
		col,
		locale: "de",
	});
	assert.ok(accSteuern, "steuern must resolve to row-level fallback when supplement dropped items");
	assert.equal(accSteuern.mode, "rows-fallback");
	assert.equal(
		accSteuern.totalAmount,
		17_500_000,
		"full-row steuern topic must use in-force row totals (17,500,000 EUR), never 0 EUR",
	);
	assert.equal(accSteuern.originalTotalAmount, 17_000_000);
	assert.deepEqual(
		accSteuern.entries.map((e) => [e.row, e.label, e.amount]),
		[
			[1, "Steuern und ähnliche Abgaben", 12_500_000],
			[2, "Zuwendungen und allgemeine Umlagen", 5_000_000],
		],
	);
	assert.equal(accSteuern.droppedOriginalItems.length, 12, "all 12 non-zero original items preserved");

	// Full-row expense topic (row 15, ignoring the unmatched 0 EUR item): 2,850,000 EUR (not 0!).
	const resolvedKreis = resolveTopicParts(kreisTopic, taskIndex, col);
	const accKreis = extractTopicAccountParts({
		topic: kreisTopic,
		resolved: resolvedKreis,
		taskIndex,
		detailsBySlug,
		col,
		locale: "de",
	});
	assert.ok(accKreis, "kreisumlage must resolve to row-level fallback when supplement dropped items");
	assert.equal(accKreis.mode, "rows-fallback");
	assert.equal(
		accKreis.totalAmount,
		2_850_000,
		"full-row kreisumlage topic must use in-force row 15 total (2,850,000 EUR), never 0 EUR",
	);
	assert.equal(accKreis.originalTotalAmount, 2_710_000);
	assert.equal(
		accKreis.droppedOriginalItems.length,
		3,
		"only the 3 non-zero levy items preserved (0 EUR item omitted)",
	);

	// Partial-row topic (only Grundsteuer B out of row 1): must have NO figure (null), never 0 EUR!
	const resolvedPartial = resolveTopicParts(partialTopic, taskIndex, col);
	const accPartial = extractTopicAccountParts({
		topic: partialTopic,
		resolved: resolvedPartial,
		taskIndex,
		detailsBySlug,
		col,
		locale: "de",
	});
	assert.ok(accPartial, "partial-row topic must report partial-dropped state with original amounts");
	assert.equal(accPartial.mode, "partial-dropped");
	assert.equal(
		accPartial.totalAmount,
		null,
		"partial-row topic whose items were dropped by a supplement must have null total, never 0 EUR",
	);
	assert.equal(accPartial.entries.length, 0);
	assert.equal(accPartial.droppedOriginalItems.length, 1);
	assert.equal(accPartial.droppedOriginalItems[0].itemCode, "4012000");
	assert.equal(accPartial.droppedOriginalItems[0].originalAmount, 2_400_000);

	// Mixed multi-row topic (all of row 1 via 401/402/403 + only part of row 2 via 4111000): must be partial-dropped (null)!
	const mixedPartialTopic = parseTopicsToml(`
[[topics]]
id = "mixed-partial"
name_de = "Steuern und Schlüsselzuweisungen"
name_en = "Taxes and key grants"
measure = "income"
codes = ["6.1.1"]
unit_names = []
items = ["401", "402", "403", "4111000"]
`)[0];
	const accMixed = extractTopicAccountParts({
		topic: mixedPartialTopic,
		resolved: resolveTopicParts(mixedPartialTopic, taskIndex, col),
		taskIndex,
		detailsBySlug,
		col,
		locale: "de",
	});
	assert.ok(accMixed);
	assert.equal(
		accMixed.mode,
		"partial-dropped",
		"a topic covering row 1 in full but row 2 only partly must be partial-dropped",
	);
	assert.equal(accMixed.totalAmount, null, "partial multi-row topic must have null total, never 0 or partial sum");

	// Income-kind extraction for row 1 (Steuern) and row 2 (Zuwendungen) recovers row totals, never 0 EUR!
	const gfUnits = findGeneralFinanceUnits(taskIndex);
	const row1 = extractRowAccounts(gfUnits.allUnits, detailsBySlug, 1, col);
	const row2 = extractRowAccounts(gfUnits.allUnits, detailsBySlug, 2, col);
	assert.equal(row1.accountsSum, 12_500_000, "row 1 Steuern must carry in-force row sum (12,500,000 EUR)");
	assert.equal(row1.rowFallbackEntries.length, 1);
	assert.equal(row1.droppedOriginalAccounts.length, 9);
	assert.equal(row1.unreportedCount, 0);
	assert.equal(row2.accountsSum, 5_000_000, "row 2 Zuwendungen must carry in-force row sum (5,000,000 EUR)");
	assert.equal(row2.rowFallbackEntries.length, 1);
	assert.equal(row2.droppedOriginalAccounts.length, 3);

	const rootKinds = extractIncomeKindsFromNode(taskIndex.root, col);
	assert.ok(rootKinds);
	assert.deepEqual(collectDrilldownIncomeRows(rootKinds, gfUnits, detailsBySlug, col), [1, 2]);

	// Row 15 transfer levies stay visible via row fallback without falsely labelling total row 15 as "Kreisumlage".
	const levies = extractDistrictStateLevies(
		gfUnits.taxTransferUnits,
		gfUnits.financeUnits,
		detailsBySlug,
		col,
		12_500_000,
	);
	assert.ok(levies);
	assert.equal(levies.transfers.accountsSum, 2_850_000);
	assert.equal(levies.transfers.accounts.length, 1);
	assert.equal(levies.transfers.accounts[0].label, "Transferaufwendungen");
	assert.equal(findDistrictLevyAccount(levies), null);

	// Non-supplement unreported column (2023 actual in plan 2025): absent returns null, never 0!
	const task2025 = indexLensTree(
		JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2025/lenses/task.json"), "utf8")),
	);
	const detail61100_2025 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2025/units/produktbudget-61100.json"), "utf8"),
	);
	const gf2025 = findGeneralFinanceUnits(task2025);
	const row1_2023 = extractRowAccounts(gf2025.allUnits, new Map([["produktbudget-61100", detail61100_2025]]), 1, {
		fiscalYear: 2023,
		role: "actual",
	});
	assert.equal(row1_2023.accountsSum, null, "absent 2023 actual items must have accountsSum === null, never 0");
	assert.equal(row1_2023.rowFallbackEntries.length, 0);
	const resSteuern2023 = resolveTopicParts(steuernTopic, task2025, { fiscalYear: 2023, role: "actual" });
	const accSteuern2023 = extractTopicAccountParts({
		topic: steuernTopic,
		resolved: resSteuern2023,
		taskIndex: task2025,
		detailsBySlug: new Map([["produktbudget-61100", detail61100_2025]]),
		col: { fiscalYear: 2023, role: "actual" },
		locale: "de",
	});
	assert.ok(
		accSteuern2023,
		"non-supplement unreported column on detailed table must return unreported sentinel, not null (which falls back to unit total)",
	);
	assert.equal(accSteuern2023.mode, "unreported");
	assert.equal(accSteuern2023.totalAmount, null, "absent 2023 actual items must have totalAmount === null, never 0");
	assert.equal(accSteuern2023.entries.length, 0);

	// SupplementNotice for dropped account lines emits ONE notice with row-level changes + ONE droppedItemsNote (not 12x).
	const notice = buildAccountLinesSupplementNotice({
		details: detailsBySlug,
		unitSlugs: ["produktbudget-61100"],
		rowFilter: new Set([1, 2]),
		col,
		planYear: 2026,
		originalDoc: detail61100.document,
		supplements: [
			{
				number: 1,
				title: "1. Nachtragshaushalt 2026",
				official_url: "https://example.invalid/musterstadt/nachtrag-1-2026.pdf",
				sha256: SUPP_DOC_SHA,
				pages: 28,
				source_date: "2026-07-15",
			},
		],
		locale: "de",
	});
	assert.ok(notice);
	assert.equal(notice.topChanges.length, 2, "must list only the 2 row changes, not 12 dropped items");
	assert.equal(notice.allChanges.length, 0);
	assert.ok(notice.droppedItemsNote, "must carry ONE droppedItemsNote sentence");
	assert.equal(
		notice.topChanges.some((c) => c.isDropped),
		false,
		"dropped items must not be repeated individually inside topChanges",
	);
});

test("Req 2 & 5 (unit): absent is never 0 in interest, items-course, directory, topic years, machine-data, and headline guard", async () => {
	const { taskIndex, detailsBySlug } = await buildDroppedItemsFixture();
	const col = { fiscalYear: 2026, role: "plan" };
	const [steuernTopic, kreisTopic, partialTopic] = parseTopicsToml(SAMPLE_TOPICS_TOML);

	// Interest topic with absent interest income row keeps totalIncome = null and totalResult = null (never 0).
	const intTopic = parseTopicsToml(`
[[topics]]
id = "zinsen"
name_de = "Zinsen"
name_en = "Interest"
measure = "interest"
codes = ["6.1.2"]
unit_names = []
`)[0];
	const intTree = indexLensTree(
		enrichLensTree({
			lens: "task",
			plan_year: 2026,
			nodes: [
				{
					id: "root",
					parent: null,
					kind: "root",
					label: "Gesamthaushalt",
					code: null,
					unit: null,
					figures: [
						{
							fiscal_year: 2026,
							role: "plan",
							income: 100,
							expenses: 100,
							result: 0,
							transfers: 0,
							cash_in: null,
							cash_out: null,
							cash_balance: null,
							held_back: 0,
						},
					],
					kinds: [{ row: 21, label: "Zinsen", sign: -1, feeds: 22, amounts: [50_000] }],
				},
			],
		}),
	);
	const resInt = resolveTopicParts(intTopic, intTree, col);
	assert.equal(resInt.totalExpenses, 50_000);
	assert.equal(resInt.totalIncome, null, "absent interest income must stay null, never 0");
	assert.equal(resInt.totalResult, null, "net interest with absent interest income must stay null");

	// items-course.ts: missing/null year stays null in cells and empty in CSV (never 0).
	const course = prepareItemsCourseModel({
		locale: "de",
		heading: "Verlauf",
		lead: "Test",
		tableSummary: "Tabelle",
		tableCaption: "Caption",
		tableRegionLabel: "Region",
		csvLabel: "CSV",
		csvFileName: "test.csv",
		years: [
			{ year: 2025, basis: "plan" },
			{ year: 2026, basis: "plan", isCurrentYear: true },
		],
		series: [
			{
				id: "item-4012000",
				itemCode: "4012000",
				label: "Grundsteuer B",
				colorSlot: "8",
				amountsByYear: new Map([
					[2025, 2_150_000],
					[2026, null],
				]),
			},
		],
	});
	assert.equal(course.items[0].cells[1].amount, null);
	assert.equal(course.items[0].cells[1].amountExact, null);
	const csv = decodeURIComponent(course.csvHref.replace(/^data:text\/csv;charset=utf-8,/, ""));
	assert.match(csv, /Grundsteuer B,4012000,2150000,\r?\n?$/);

	// Directory: full-row topics carry in-force totals + searchable dropped original labels; partial-dropped carries null.
	const dir = prepareDirectory({
		taskIndex,
		deptIndex: null,
		col,
		fiscalYear: 2026,
		locale: "de",
		topics: [steuernTopic, kreisTopic, partialTopic],
		unitDetailsBySlug: detailsBySlug,
	});
	const dirSteuern = dir.topics.find((tp) => tp.id === "steuern");
	const dirKreis = dir.topics.find((tp) => tp.id === "kreisumlage");
	const dirPartial = dir.topics.find((tp) => tp.id === "grundsteuer-b");
	assert.equal(dirSteuern?.amount, 17_500_000);
	assert.equal(dirSteuern?.partsLabel, "2 Summen im Plan");
	assert.ok(dirSteuern?.searchText.includes("grundsteuer b"), "search must still find dropped original accounts");
	assert.ok(dirSteuern?.searchText.includes("4012000"), "search must still find dropped original account numbers");
	assert.equal(dirKreis?.amount, 2_850_000);
	assert.equal(dirKreis?.partsLabel, "1 Summe im Plan");
	assert.equal(dirPartial?.amount, null, "partial-dropped topic in directory must have null amount, never 0");
	assert.equal(dirPartial?.partsLabel, "im Nachtrag nicht einzeln");

	// Multi-year course: partial-row dropped topic leaves 2026 missing (not 0 and not unit 6.1.1's 17.5M!).
	const budget = JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const task2025 = indexLensTree(
		JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2025/lenses/task.json"), "utf8")),
	);
	const detail2025 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2025/units/produktbudget-61100.json"), "utf8"),
	);
	const snapshots = new Map([
		[
			2025,
			{ planYear: 2025, heldBack: 0, document: budget.plans[1].document, taskIndex: task2025, departmentIndex: null },
		],
		[2026, { planYear: 2026, heldBack: 0, document: budget.plans[0].document, taskIndex, departmentIndex: null }],
	]);
	const detailsByPlanYear = new Map([
		[2025, new Map([["produktbudget-61100", detail2025]])],
		[2026, detailsBySlug],
	]);

	const steuernYears = prepareTopicYears(steuernTopic, budget, snapshots, "de", "8", { detailsByPlanYear });
	const steuern2026 = steuernYears.rows.find((r) => r.year === 2026);
	assert.equal(steuern2026?.plannedAmount, 17_500_000);
	assert.equal(
		steuern2026?.compositionChanged,
		false,
		"switching items -> rows fallback must not flag composition change",
	);

	const partialYears = prepareTopicYears(partialTopic, budget, snapshots, "de", "8", { detailsByPlanYear });
	const partial2026 = partialYears.rows.find((r) => r.year === 2026);
	assert.equal(partial2026?.isMissing, true, "partial-dropped 2026 must be marked missing in topic course");
	assert.equal(partial2026?.plannedAmount, null, "partial-dropped 2026 must never show 0 or whole unit total");
	assert.match(partial2026?.missingReason ?? "", /Nachtragshaushalt 2026/);

	// machine-data.ts: buildTopicsJson lists all three topics with valid URLs and supplement: 1.
	const fy2026 = budget.years.find((y) => y.fiscal_year === 2026);
	fy2026.best.supplement = 1;
	const themenDoc = buildTopicsJson(
		budget.release,
		budget.area,
		[steuernTopic, kreisTopic, partialTopic],
		budget,
		new Map([
			[2025, task2025],
			[2026, taskIndex],
		]),
		new URL("https://haushalt.malenter.de"),
	);
	for (const id of ["steuern", "kreisumlage", "grundsteuer-b"]) {
		const entry = themenDoc.topics.find((tp) => tp.id === id);
		const page2026 = entry?.pages.find((p) => p.fiscal_year === 2026);
		assert.ok(page2026, `themen.json must list 2026 page for ${id}`);
		assert.equal(page2026.supplement, 1);
	}

	// Build-time headline guard (Req 5).
	assert.throws(
		() =>
			assertTopicHeadlineNotZeroWhenUnitNonZero({
				topicId: "steuern",
				fiscalYear: 2026,
				locale: "de",
				headlineAmount: 0,
				unitTotal: 17_500_000,
			}),
		/would print 0 EUR as its headline/,
	);
	assert.throws(
		() =>
			assertTopicHeadlineNotZeroWhenUnitNonZero({
				topicId: "steuern",
				fiscalYear: 2026,
				locale: "en",
				headlineAmount: null,
				headlineText: "€0",
				unitTotal: 17_500_000,
			}),
		/would print 0 EUR as its headline/,
	);
	assert.doesNotThrow(() =>
		assertTopicHeadlineNotZeroWhenUnitNonZero({
			topicId: "grundsteuer-b",
			fiscalYear: 2026,
			locale: "de",
			headlineAmount: null,
			headlineText: null,
			unitTotal: 17_500_000,
		}),
	);
	assert.doesNotThrow(() =>
		assertTopicHeadlineNotZeroWhenUnitNonZero({
			topicId: "empty-unit",
			fiscalYear: 2026,
			locale: "de",
			headlineAmount: 0,
			unitTotal: 0,
		}),
	);
});

test("Reqs 2–6 (built fixture-taxes with supplement dropping 6.1.1 items + Chromium CDP at 1280 px & 375 px)", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "topic-dropped-"));
	const synthRoot = path.join(tmpRoot, "fixture");
	const synthApi = path.join(synthRoot, "api");
	const distDir = path.join(tmpRoot, "dist");

	try {
		await cp(taxesFixtureRoot, synthRoot, { recursive: true });

		const suppRef = {
			number: 1,
			title: "1. Nachtragshaushalt 2026 der Stadt Musterstadt",
			official_url: "https://example.invalid/musterstadt/nachtrag-1-2026.pdf",
			sha256: SUPP_DOC_SHA,
			pages: 28,
			source_date: "2026-07-15",
		};

		const baseDir = path.join(synthApi, "v1/budget/999990000000");
		const budgetPath = path.join(baseDir, "999990000000.json");
		const budgetListPath = path.join(synthApi, "v1/budget/999990000000.json");
		const plan2026Path = path.join(baseDir, "plans/2026.json");
		const task2026Path = path.join(baseDir, "plans/2026/lenses/task.json");
		const dept2026Path = path.join(baseDir, "plans/2026/lenses/department.json");
		const unit61100Path = path.join(baseDir, "plans/2026/units/produktbudget-61100.json");
		const docsPath = path.join(baseDir, "documents.json");

		const budgetData = JSON.parse(await readFile(budgetListPath, "utf8"));
		const plan2026 = JSON.parse(await readFile(plan2026Path, "utf8"));
		const task2026 = JSON.parse(await readFile(task2026Path, "utf8"));
		const dept2026 = JSON.parse(await readFile(dept2026Path, "utf8"));
		const detail61100 = JSON.parse(await readFile(unit61100Path, "utf8"));
		const docsData = JSON.parse(await readFile(docsPath, "utf8"));

		// Write frozen original snapshots before mutating 2026 in-force files.
		await mkdir(path.join(baseDir, "plans/2026/original/lenses"), { recursive: true });
		await writeFile(path.join(baseDir, "plans/2026/original.json"), JSON.stringify(plan2026, null, "\t"));
		await writeFile(path.join(baseDir, "plans/2026/original/lenses/task.json"), JSON.stringify(task2026, null, "\t"));
		await writeFile(
			path.join(baseDir, "plans/2026/original/lenses/department.json"),
			JSON.stringify(dept2026, null, "\t"),
		);

		// Apply supplement to 61100 & task2026.
		mutateUnit61100ForSupplement(detail61100, task2026);
		plan2026.supplements = [suppRef];
		const plan2026Total = plan2026.totals.find((f) => f.fiscal_year === 2026 && f.role === "plan");
		if (plan2026Total) {
			plan2026Total.replaced = {
				income: plan2026Total.income,
				expenses: plan2026Total.expenses,
				result: plan2026Total.result,
				document_sha256: ORIG_DOC_SHA,
				page: 7,
				supplement: 1,
				supplement_document_sha256: SUPP_DOC_SHA,
				supplement_page: 5,
			};
			plan2026Total.income += 500_000;
			plan2026Total.expenses += 140_000;
			plan2026Total.result += 360_000;
		}
		const budgetPlan2026 = budgetData.plans.find((p) => p.plan_year === 2026);
		budgetPlan2026.supplements = [suppRef];
		budgetPlan2026.totals = plan2026.totals;
		const fy2026 = budgetData.years.find((y) => y.fiscal_year === 2026);
		fy2026.best.supplement = 1;
		fy2026.best.totals = plan2026Total;
		if (fy2026.planned) {
			fy2026.planned.supplement = 1;
			fy2026.planned.totals = plan2026Total;
		}
		docsData.documents.push({
			plan_year: 2026,
			kind: "supplementary_budget",
			title: suppRef.title,
			official_url: suppRef.official_url,
			sha256: suppRef.sha256,
			pages: suppRef.pages,
			fetched_at: "2026-07-16T08:00:00Z",
			tables: 1,
			held_back: 0,
			held_back_tables: [],
			supplement: 1,
			source_date: suppRef.source_date,
		});

		await writeFile(budgetListPath, JSON.stringify(budgetData, null, "\t"));
		if (await fileExists(budgetPath)) {
			await writeFile(budgetPath, JSON.stringify(budgetData, null, "\t"));
		}
		await writeFile(plan2026Path, JSON.stringify(plan2026, null, "\t"));
		await writeFile(task2026Path, JSON.stringify(task2026, null, "\t"));
		await writeFile(unit61100Path, JSON.stringify(detail61100, null, "\t"));
		await writeFile(docsPath, JSON.stringify(docsData, null, "\t"));

		const topicsFile = path.join(synthRoot, "topics.toml");
		await writeFile(topicsFile, SAMPLE_TOPICS_TOML.trim(), "utf8");

		await enrichApiDir(synthApi);
		buildSiteToOutDir(synthApi, distDir, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			HAUSHALT_TOPICS_FILE: topicsFile,
		});

		// --- Req 3 & 5: /2026/themen/steuern/ & /en/2026/topics/steuern/ ---
		for (const [locale, route, expectedShort, expectedExact, expectedPc, expectedOrig, expectedHeading, taxHref] of [
			[
				"de",
				"/2026/themen/steuern/",
				"17,5\u00a0Mio.\u00a0€",
				"17.500.000\u00a0€",
				"1.699",
				"ursprünglich 17.000.000\u00a0€",
				"Ursprünglicher Plan, einzeln; der Nachtrag nennt nur noch die Summen",
				"/2026/einnahmen/steuern/",
			],
			[
				"en",
				"/en/2026/topics/steuern/",
				"€17.5\u00a0million",
				"€17,500,000",
				"1,699",
				"originally €17,000,000",
				"Original plan, item by item; the supplementary budget reports totals only",
				"/en/2026/income/taxes/",
			],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const strip = html.match(/<dl\b[^>]*data-totals-strip[^>]*>([\s\S]*?)<\/dl>/i)?.[1] ?? "";
			assert.ok(strip.includes(expectedShort), `${route}: headline must show ${expectedShort}`);
			assert.ok(strip.includes(expectedExact), `${route}: headline must carry exact ${expectedExact}`);
			assert.ok(strip.includes(expectedPc), `${route}: per-resident figure must be ${expectedPc}`);
			assert.ok(strip.includes(expectedOrig), `${route}: headline must carry "${expectedOrig}"`);
			assert.doesNotMatch(
				strip,
				/data-headline-figure[^>]*>[\s\S]*?(?:>0\s*€<|>€0<)/,
				`${route}: headline never 0 EUR`,
			);

			// Ring & list by row.
			assert.ok(html.includes("Steuern und ähnliche Abgaben"), `${route}: ring/list must show row 1 label`);
			assert.ok(html.includes("Zuwendungen und allgemeine Umlagen"), `${route}: ring/list must show row 2 label`);

			// ONE notice, NOT repeated 12 times per account.
			const noticeBlock =
				html.match(/<div\b[^>]*data-supplement-scope="topic-parts"[^>]*>([\s\S]*?)<\/div>/i)?.[0] ?? "";
			assert.ok(noticeBlock.length > 0, `${route}: expected topic-parts supplement notice`);
			const droppedLineOccurrences = (
				html.match(/nicht mehr einzeln ausgewiesen|no longer broken down separately/gi) ?? []
			).length;
			assert.equal(
				droppedLineOccurrences,
				0,
				`${route}: must not repeat per-account dropped-item sentences (got ${droppedLineOccurrences})`,
			);
			assert.equal(
				(html.match(/data-supplement-dropped-note/g) ?? []).length,
				1,
				`${route}: must render data-supplement-dropped-note exactly once`,
			);

			// Original single accounts table below ring & list.
			assert.match(html, /data-dropped-original-table/, `${route}: must render original single accounts table`);
			assert.ok(html.includes(expectedHeading), `${route}: table heading must be "${expectedHeading}"`);
			assert.ok(
				html.includes("Grundsteuer B") && html.includes("Schlüsselzuweisungen"),
				`${route}: original accounts listed`,
			);
			assert.match(html, /data-original-items-csv/, `${route}: original accounts table must carry CSV download`);

			// Prominent link to restored income-kind page.
			assert.ok(html.includes(`href="${taxHref}"`), `${route}: must link to ${taxHref}`);

			// Multi-year course & CSV carry 17,500,000 for 2026.
			const csvMatch = html.match(/href="(data:text\/csv;charset=utf-8,[^"]+)"[^>]*data-topic-csv/i);
			assert.ok(csvMatch, `${route}: expected topic years CSV link`);
			const decodedCsv = decodeURIComponent(csvMatch[1].replace(/^data:text\/csv;charset=utf-8,/, ""));
			assert.ok(decodedCsv.includes("2026,,17500000"), `${route}: topic years CSV must carry 17500000 for 2026`);
			assert.equal(locale === "de" ? html.includes("17.500.000") : html.includes("17,500,000"), true);
		}

		// --- Req 3 & 5: /2026/themen/kreisumlage/ & /en/2026/topics/kreisumlage/ ---
		for (const [route, expectedExact, expectedPc, leviesHref] of [
			["/2026/themen/kreisumlage/", "2.850.000\u00a0€", "277", "/2026/einnahmen/#kreis-und-land"],
			["/en/2026/topics/kreisumlage/", "€2,850,000", "277", "/en/2026/income/#district-and-state"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const strip = html.match(/<dl\b[^>]*data-totals-strip[^>]*>([\s\S]*?)<\/dl>/i)?.[1] ?? "";
			assert.ok(strip.includes(expectedExact), `${route}: headline must carry ${expectedExact}`);
			assert.ok(strip.includes(expectedPc), `${route}: per-resident figure must be ${expectedPc}`);
			assert.ok(html.includes("Transferaufwendungen"), `${route}: ring/list must show row 15 label`);
			assert.equal(
				(html.match(/data-supplement-dropped-note/g) ?? []).length,
				1,
				`${route}: must render data-supplement-dropped-note exactly once`,
			);
			assert.match(html, /data-dropped-original-table/, `${route}: must render original levy accounts table`);
			assert.ok(html.includes("Kreisumlage") && html.includes("Gewerbesteuerumlage"));
			assert.ok(html.includes(`href="${leviesHref}"`), `${route}: must link to ${leviesHref}`);
		}

		// --- Req 2: Partial-row dropped topic (/2026/themen/grundsteuer-b/ & EN) ---
		for (const [route, expectedMissing] of [
			["/2026/themen/grundsteuer-b/", "Im Nachtrag nicht mehr einzeln ausgewiesen"],
			["/en/2026/topics/grundsteuer-b/", "No longer listed separately in the supplement"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const strip = html.match(/<dl\b[^>]*data-totals-strip[^>]*>([\s\S]*?)<\/dl>/i)?.[1] ?? "";
			assert.ok(strip.includes(expectedMissing), `${route}: strip must state "${expectedMissing}"`);
			assert.equal(strip.includes("0\u00a0€") || strip.includes("€0"), false, `${route}: strip must never say 0 EUR`);
			assert.equal(
				html.includes("data-level-explorer"),
				false,
				`${route}: partial-dropped topic must not render 0 EUR ring`,
			);
			assert.match(
				html,
				/data-supplement-scope="topic-partial-dropped"/,
				`${route}: must explain in words why no figure exists`,
			);
			assert.match(
				html,
				/data-dropped-original-table/,
				`${route}: must show original Grundsteuer B amount marked as original`,
			);
			assert.ok(html.includes("Grundsteuer B"));
			assert.match(
				html,
				/data-topic-year-row="2026"[^>]*data-missing-year="true"/,
				`${route}: 2026 marked missing in course`,
			);
		}

		// --- Req 4: Restored income drill-down pages (DE & EN) and untouched addresses ---
		for (const [route, expectedExact, expectedHeading] of [
			[
				"/2026/einnahmen/steuern/",
				"12.500.000\u00a0€",
				"Ursprünglicher Plan, einzeln; der Nachtrag nennt nur noch die Summen",
			],
			[
				"/2026/einnahmen/zuwendungen/",
				"5.000.000\u00a0€",
				"Ursprünglicher Plan, einzeln; der Nachtrag nennt nur noch die Summen",
			],
			[
				"/en/2026/income/taxes/",
				"€12,500,000",
				"Original plan, item by item; the supplementary budget reports totals only",
			],
			[
				"/en/2026/income/transfers/",
				"€5,000,000",
				"Original plan, item by item; the supplementary budget reports totals only",
			],
		]) {
			const filePath = routeToDistFile(distDir, route);
			assert.equal(await fileExists(filePath), true, `${route}: income-kind page must exist again`);
			const html = await readFile(filePath, "utf8");
			assert.ok(html.includes(expectedExact), `${route}: must show in-force row total ${expectedExact}`);
			assert.match(html, /data-supplement-scope="income-kind"/, `${route}: must render ONE supplement notice`);
			assert.equal(
				(html.match(/data-supplement-dropped-note/g) ?? []).length,
				1,
				`${route}: must render data-supplement-dropped-note exactly once`,
			);
			assert.match(html, /data-dropped-original-table/, `${route}: must render original single accounts table`);
			assert.ok(html.includes(expectedHeading), `${route}: table heading must match "${expectedHeading}"`);
			assert.equal(
				(html.match(/nicht mehr einzeln ausgewiesen|no longer broken down separately/gi) ?? []).length,
				0,
				`${route}: must not repeat per-account dropped sentence`,
			);
		}
		// Unchanged rule: 2023 actual (null without supplement) still has no tax drill-down page.
		assert.equal(await fileExists(routeToDistFile(distDir, "/2023/einnahmen/steuern/")), false);

		// Income overview /2026/einnahmen/ and /en/2026/income/ link to restored drill-downs and keep levies section.
		const inc2026De = await readFile(routeToDistFile(distDir, "/2026/einnahmen/"), "utf8");
		assert.ok(inc2026De.includes('href="/2026/einnahmen/steuern/#bild"'));
		assert.ok(inc2026De.includes('href="/2026/einnahmen/zuwendungen/#bild"'));
		assert.ok(inc2026De.includes('id="kreis-und-land"') && inc2026De.includes("2.850.000"));
		const inc2026En = await readFile(routeToDistFile(distDir, "/en/2026/income/"), "utf8");
		assert.ok(inc2026En.includes('href="/en/2026/income/taxes/#bild"'));
		assert.ok(inc2026En.includes('href="/en/2026/income/transfers/#bild"'));
		assert.ok(inc2026En.includes('id="district-and-state"') && inc2026En.includes("2,850,000"));

		// --- Req 5: Directory (DE & EN), start page, themen.json, llms.txt ---
		const dir2026De = await readFile(routeToDistFile(distDir, "/2026/verzeichnis/"), "utf8");
		const steuernRow =
			dir2026De.match(/<li\b[^>]*data-directory-topic-row="steuern"[^>]*>([\s\S]*?)<\/li>/i)?.[0] ?? "";
		const kreisRow =
			dir2026De.match(/<li\b[^>]*data-directory-topic-row="kreisumlage"[^>]*>([\s\S]*?)<\/li>/i)?.[0] ?? "";
		const partialRow =
			dir2026De.match(/<li\b[^>]*data-directory-topic-row="grundsteuer-b"[^>]*>([\s\S]*?)<\/li>/i)?.[0] ?? "";
		assert.ok(steuernRow.includes("17.500.000"), "directory steuern row must show 17,500,000 EUR");
		assert.ok(steuernRow.includes("grundsteuer b"), "directory steuern search must include dropped original items");
		assert.ok(kreisRow.includes("2.850.000"), "directory kreisumlage row must show 2,850,000 EUR");
		assert.ok(
			partialRow.includes("nicht ausgewiesen"),
			"directory partial-dropped row must say nicht ausgewiesen, not 0",
		);

		const dir2026En = await readFile(routeToDistFile(distDir, "/en/2026/index/"), "utf8");
		const steuernRowEn =
			dir2026En.match(/<li\b[^>]*data-directory-topic-row="steuern"[^>]*>([\s\S]*?)<\/li>/i)?.[0] ?? "";
		const partialRowEn =
			dir2026En.match(/<li\b[^>]*data-directory-topic-row="grundsteuer-b"[^>]*>([\s\S]*?)<\/li>/i)?.[0] ?? "";
		assert.ok(steuernRowEn.includes("17,500,000"), "EN directory steuern row must show €17,500,000");
		assert.ok(partialRowEn.includes("not reported"), "EN directory partial-dropped row must say not reported, not €0");

		const homeDe = await readFile(routeToDistFile(distDir, "/"), "utf8");
		assert.ok(homeDe.includes('href="/2026/themen/steuern/"'));
		assert.ok(homeDe.includes('href="/2026/themen/kreisumlage/"'));

		const themenJson = JSON.parse(await readFile(path.join(distDir, "themen.json"), "utf8"));
		for (const id of ["steuern", "kreisumlage", "grundsteuer-b"]) {
			const page2026 = themenJson.topics.find((tp) => tp.id === id)?.pages.find((p) => p.fiscal_year === 2026);
			assert.equal(page2026?.supplement, 1, `/themen.json 2026 page for ${id} must carry supplement: 1`);
		}

		const llmsTxt = await readFile(path.join(distDir, "llms.txt"), "utf8");
		assert.ok(llmsTxt.includes("/2026/themen/steuern/"));
		assert.ok(llmsTxt.includes("/2026/themen/kreisumlage/"));

		// --- Req 6: docs/ideas/haushalt-portal.md documents the rule ---
		const ideaDoc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
		assert.ok(ideaDoc.includes("Ursprünglicher Plan, einzeln; der Nachtrag nennt nur noch die Summen"));
		assert.ok(ideaDoc.includes("difference 0 after zero items"));

		// --- Headless Chromium CDP layout check at 1280 px & 375 px ---
		const chromePath = findHeadlessChrome();
		assert.ok(chromePath, "Headless Chromium must be available");
		const srv = await startDistServer(distDir);
		const browser = await launchCdpBrowser(chromePath);
		try {
			const routesToInspect = [
				"/2026/themen/steuern/",
				"/2026/themen/kreisumlage/",
				"/2026/themen/grundsteuer-b/",
				"/2026/einnahmen/steuern/",
				"/2026/einnahmen/zuwendungen/",
				"/en/2026/topics/steuern/",
				"/en/2026/topics/kreisumlage/",
				"/en/2026/topics/grundsteuer-b/",
				"/en/2026/income/taxes/",
				"/en/2026/income/transfers/",
			];
			for (const vp of [
				{ width: 1280, height: 900 },
				{ width: 375, height: 812 },
			]) {
				await browser.setViewport(vp.width, vp.height);
				for (const route of routesToInspect) {
					await browser.goto(`${srv.origin}${route}`);
					const metrics = await browser.eval(`(() => ({
						sw: document.documentElement.scrollWidth,
						iw: window.innerWidth,
						hasOrigTable: Boolean(document.querySelector('[data-dropped-original-table]')),
						droppedNoteCount: document.querySelectorAll('[data-supplement-dropped-note]').length
					}))()`);
					assert.ok(
						metrics.sw <= metrics.iw,
						`${vp.width}px ${route}: horizontal overflow (${metrics.sw} > ${metrics.iw})`,
					);
					assert.equal(metrics.hasOrigTable, true, `${vp.width}px ${route}: original items table must be rendered`);
					if (!route.includes("grundsteuer-b")) {
						assert.equal(
							metrics.droppedNoteCount,
							1,
							`${vp.width}px ${route}: DOM must contain exactly one [data-supplement-dropped-note]`,
						);
					}
				}
			}
		} finally {
			await browser.close();
			await srv.close();
		}

		// --- Req 4 & review_1 F4: full address-set diff against unsupplemented fixture-taxes ---
		const baseDistDir = path.join(tmpRoot, "dist-base");
		buildSiteToOutDir(taxesApiRoot, baseDistDir, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			HAUSHALT_TOPICS_FILE: topicsFile,
		});
		const baseRoutes = new Set(await collectHtmlRoutes(baseDistDir));
		const suppRoutes = new Set(await collectHtmlRoutes(distDir));
		const disappeared = [...baseRoutes].filter((r) => !suppRoutes.has(r));
		const added = [...suppRoutes].filter((r) => !baseRoutes.has(r));
		assert.deepEqual(
			disappeared,
			[],
			`supplemented build must not lose any address from unsupplemented build (lost: ${disappeared.join(", ")})`,
		);
		assert.deepEqual(
			added,
			["/2026/nachtrag/index.html", "/en/2026/supplement/index.html"],
			`supplemented build may add only the supplement pages (got: ${added.join(", ")})`,
		);
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("review_1 F1: unreported or unmatched items on a detailed table never fall back to the whole unit total", async () => {
	const [steuernTopic, , partialTopic] = parseTopicsToml(SAMPLE_TOPICS_TOML);
	const unmatchedTopic = parseTopicsToml(`
[[topics]]
id = "unmatched-item"
name_de = "Unmatched"
name_en = "Unmatched"
measure = "income"
codes = ["6.1.1"]
unit_names = []
items = ["9999999"]
`)[0];

	const budget = JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const task2025 = indexLensTree(
		JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2025/lenses/task.json"), "utf8")),
	);
	const dept2025 = indexLensTree(
		JSON.parse(
			await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2025/lenses/department.json"), "utf8"),
		),
	);
	const detail61100_2025 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2025/units/produktbudget-61100.json"), "utf8"),
	);
	const details2025 = new Map([["produktbudget-61100", detail61100_2025]]);
	const col2023 = { fiscalYear: 2023, role: "actual" };

	// 1. Unit check: 2023 actual unreported items (steuern & grundsteuer-b) and unmatched item on reported 2025 plan.
	for (const [topic, col] of [
		[steuernTopic, col2023],
		[partialTopic, col2023],
		[unmatchedTopic, { fiscalYear: 2025, role: "plan" }],
	]) {
		const res = resolveTopicParts(topic, task2025, col);
		const acc = extractTopicAccountParts({
			topic,
			resolved: res,
			taskIndex: task2025,
			detailsBySlug: details2025,
			col,
			locale: "de",
		});
		assert.ok(acc, `${topic.id}: must not return null when detailed table exists`);
		assert.equal(acc.mode, "unreported", `${topic.id}: mode must be "unreported"`);
		assert.equal(acc.totalAmount, null, `${topic.id}: totalAmount must be null, never 0 or unit total`);
		assert.equal(acc.entries.length, 0);
	}

	// 2. Directory check: 2023 topic entries must have amount === null (never 13,000,000 EUR and never 0 EUR).
	const dir2023 = prepareDirectory({
		taskIndex: task2025,
		deptIndex: dept2025,
		col: col2023,
		fiscalYear: 2023,
		locale: "de",
		topics: [steuernTopic, partialTopic],
		unitDetailsBySlug: details2025,
	});
	for (const id of ["steuern", "grundsteuer-b"]) {
		const entry = dir2023.topics.find((tp) => tp.id === id);
		assert.ok(entry, `directory must list topic ${id}`);
		assert.equal(entry.amount, null, `directory 2023 ${id} must have amount === null, not whole unit 13M or 0`);
		assert.equal(entry.amountShort, null);
	}

	// 3. Multi-year course check: 2023 actual (unreported items) must NOT take the 13,000,000 EUR unit total for grundsteuer-b.
	const task2026 = indexLensTree(
		JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8")),
	);
	const detail61100_2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/units/produktbudget-61100.json"), "utf8"),
	);
	const snapshots = new Map([
		[
			2026,
			{
				planYear: 2026,
				heldBack: 0,
				document: budget.plans.find((p) => p.plan_year === 2026)?.document ?? null,
				taskIndex: task2026,
				departmentIndex: null,
			},
		],
		[
			2025,
			{
				planYear: 2025,
				heldBack: 0,
				document: budget.plans.find((p) => p.plan_year === 2025)?.document ?? null,
				taskIndex: task2025,
				departmentIndex: null,
			},
		],
	]);
	const detailsByPlanYear = new Map([
		[2026, new Map([["produktbudget-61100", detail61100_2026]])],
		[2025, details2025],
	]);
	const partialYears = prepareTopicYears(partialTopic, budget, snapshots, "de", "8", { detailsByPlanYear });
	const row2023 = partialYears.rows.find((r) => r.year === 2023);
	assert.notEqual(
		row2023?.actualAmount,
		13_000_000,
		"grundsteuer-b 2023 actual in topic years must NEVER take the whole unit total 13,000,000 EUR",
	);
	assert.notEqual(row2023?.actualAmount, 0, "grundsteuer-b 2023 actual must never be 0");

	// 4. Built-site check on plain unsupplemented fixture-taxes: /2023/themen/{grundsteuer-b,steuern}/ and /2023/verzeichnis/ (DE & EN).
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "topic-dropped-f1-"));
	try {
		const topicsFile = path.join(tmpRoot, "topics.toml");
		const distDir = path.join(tmpRoot, "dist");
		await writeFile(topicsFile, SAMPLE_TOPICS_TOML, "utf8");
		buildSiteToOutDir(taxesApiRoot, distDir, { HAUSHALT_TOPICS_FILE: topicsFile });

		for (const [route, expectedMissing, forbiddenWhole] of [
			["/2023/themen/grundsteuer-b/", "nicht ausgewiesen", "13.000.000"],
			["/2023/themen/steuern/", "nicht ausgewiesen", "13.000.000"],
			["/en/2023/topics/grundsteuer-b/", "not reported", "13,000,000"],
			["/en/2023/topics/steuern/", "not reported", "13,000,000"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const strip = html.match(/<dl\b[^>]*data-totals-strip[^>]*>([\s\S]*?)<\/dl>/i)?.[1] ?? "";
			assert.ok(strip.includes(expectedMissing), `${route}: headline strip must say "${expectedMissing}"`);
			assert.equal(
				strip.includes(forbiddenWhole),
				false,
				`${route}: strip must NOT print unit total ${forbiddenWhole}`,
			);
			assert.equal(strip.includes("0\u00a0€") || strip.includes("€0"), false, `${route}: strip must NOT print 0 EUR`);
			assert.equal(
				html.includes("data-level-explorer"),
				false,
				`${route}: unreported items topic must NOT render a whole-unit ring`,
			);
			assert.equal(
				html.includes("data-supplement-scope"),
				false,
				`${route}: unsupplemented unreported year must NOT show a supplement notice`,
			);
		}

		for (const [route, expectedMissing, forbiddenWhole] of [
			["/2023/verzeichnis/", "nicht ausgewiesen", "13.000.000"],
			["/en/2023/index/", "not reported", "13,000,000"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			for (const id of ["steuern", "grundsteuer-b"]) {
				const row =
					html.match(new RegExp(`<li\\b[^>]*data-directory-topic-row="${id}"[^>]*>([\\s\\S]*?)<\\/li>`, "i"))?.[0] ??
					"";
				assert.ok(row.includes(expectedMissing), `${route} ${id}: must show "${expectedMissing}"`);
				assert.equal(
					row.includes(forbiddenWhole),
					false,
					`${route} ${id}: must NOT show whole unit total ${forbiddenWhole}`,
				);
				assert.equal(row.includes("0\u00a0€") || row.includes("€0"), false, `${route} ${id}: must NOT show 0 EUR`);
			}
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("review_1 F4: buildAccountLinesSupplementNotice preserves distinct changes across table parts for the same row", () => {
	const detail = {
		unit: { slug: "produktbudget-61100", level: "Produktbudget", key: "61100", code: "6.1.1", name: "Steuern" },
		tables: [
			{
				statement: "result",
				part: 1,
				detailed: false,
				columns: [{ fiscal_year: 2026, role: "plan" }],
				lines: [
					{
						row: 1,
						item: null,
						label: "Steuern und ähnliche Abgaben (Teil A)",
						page: 10,
						amounts: [100_000],
						replaced: [
							{
								amount_eur: 90_000,
								document_sha256: "orig",
								page: 10,
								supplement: 1,
								supplement_document_sha256: SUPP_DOC_SHA,
								supplement_page: 5,
							},
						],
					},
				],
			},
			{
				statement: "result",
				part: 2,
				detailed: true,
				columns: [{ fiscal_year: 2026, role: "plan" }],
				lines: [
					{
						row: 1,
						item: null,
						label: "Steuern und ähnliche Abgaben (Teil B)",
						page: 11,
						amounts: [200_000],
						replaced: [
							{
								amount_eur: 150_000,
								document_sha256: "orig",
								page: 11,
								supplement: 1,
								supplement_document_sha256: SUPP_DOC_SHA,
								supplement_page: 6,
							},
						],
					},
				],
			},
		],
	};

	const notice = buildAccountLinesSupplementNotice({
		details: new Map([["produktbudget-61100", enrichUnitDetail(detail)]]),
		unitSlugs: ["produktbudget-61100"],
		rowFilter: new Set([1]),
		col: { fiscalYear: 2026, role: "plan" },
		planYear: 2026,
		originalDoc: {
			plan_year: 2026,
			kind: "budget_plan",
			title: "Haushaltsplan 2026",
			official_url: "https://example.invalid/plan-2026.pdf",
			sha256: "orig",
			pages: 100,
			fetched_at: "2026-01-01T00:00:00Z",
			tables: 10,
			held_back: 0,
			held_back_tables: [],
		},
		supplements: [
			{
				number: 1,
				title: "1. Nachtragshaushalt 2026",
				official_url: "https://example.invalid/nachtrag-1-2026.pdf",
				sha256: SUPP_DOC_SHA,
				pages: 20,
				source_date: "2026-07-15",
			},
		],
		locale: "de",
	});
	assert.ok(notice);
	assert.equal(notice.topChanges.length, 2, "distinct changes in part 1 and part 2 on the same row must both be kept");
});

test("review_1 F4 + hh-supp-notices L1 (unit): prepareTopicItemsCourse names a rows-fallback year as original, never as a point in force or row pseudo-item", async () => {
	const [steuernTopic] = parseTopicsToml(SAMPLE_TOPICS_TOML);
	const { taskIndex: task2026, detail61100: detail2026 } = await buildDroppedItemsFixture();
	const budget = JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const task2025 = indexLensTree(
		JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2025/lenses/task.json"), "utf8")),
	);
	const detail2025 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2025/units/produktbudget-61100.json"), "utf8"),
	);
	const snapshots = new Map([
		[
			2026,
			{
				planYear: 2026,
				heldBack: 0,
				document: detail2026.document,
				taskIndex: task2026,
				departmentIndex: null,
			},
		],
		[
			2025,
			{
				planYear: 2025,
				heldBack: 0,
				document: detail2025.document,
				taskIndex: task2025,
				departmentIndex: null,
			},
		],
	]);
	const detailsByPlanYear = new Map([
		[2026, new Map([["produktbudget-61100", detail2026]])],
		[2025, new Map([["produktbudget-61100", detail2025]])],
	]);

	const course = prepareTopicItemsCourse({
		topic: steuernTopic,
		fiscalYear: 2026,
		budget,
		snapshots,
		detailsByPlanYear,
		baseColorSlot: "8",
		locale: "de",
	});
	assert.equal(course.show, true, "course should still show 2024 and 2025 single-account years");
	const courseYears = course.years.map((y) => y.year);
	assert.ok(courseYears.includes(2024) && courseYears.includes(2025), `expected 2024 & 2025 in ${courseYears}`);
	const yr2026 = course.years.find((y) => y.year === 2026);
	assert.ok(yr2026, "rows-fallback year 2026 must be named explicitly in per-account course");
	assert.equal(yr2026.basis, "original", "rows-fallback year 2026 must be marked as original, never as in-force plan");
	assert.ok(course.droppedYearsNote?.includes("2026"), "course note must name dropped year 2026");
	for (const item of course.items) {
		assert.equal(
			item.sparkPoints.some((pt) => pt.fiscalYear === 2026),
			false,
			"rows-fallback year 2026 must never be plotted as a point of the sparkline in force",
		);
	}
	assert.equal(
		course.items.some((s) => /Steuern und ähnliche Abgaben|Zuwendungen und allgemeine Umlagen/.test(s.label)),
		false,
		"per-account course must not mix row headers into account series",
	);
});

test("review_1 F2 (real build): buildSiteToOutDir fails with headline guard when a topic would print 0 EUR while unit total is non-zero", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "topic-dropped-f2-guard-"));
	try {
		const synthApi = path.join(tmpRoot, "api");
		const distDir = path.join(tmpRoot, "dist");
		await cp(taxesApiRoot, synthApi, { recursive: true });

		// Inject two matching items on unit 61100 in 2026 whose exact sum is 0 (+500,000 and -500,000)
		// while the unit's own income total stays non-zero (17,000,000 EUR).
		const unitPath = path.join(synthApi, "v1/budget/999990000000/plans/2026/units/produktbudget-61100.json");
		const unitJson = JSON.parse(await readFile(unitPath, "utf8"));
		const table = unitJson.tables.find((t) => t.statement === "result" && t.detailed);
		assert.ok(table);
		const col2026 = table.columns.findIndex((c) => c.fiscal_year === 2026 && c.role === "plan");
		const makeAmounts = (val) => table.columns.map((_, i) => (i === col2026 ? val : null));
		table.lines.push(
			{
				row: 1,
				item: "4099001",
				breakdown: true,
				total: false,
				groups: ["40"],
				label: "Testausgleich Plus",
				page: 95,
				amounts: makeAmounts(500_000),
			},
			{
				row: 1,
				item: "4099002",
				breakdown: true,
				total: false,
				groups: ["40"],
				label: "Testausgleich Minus",
				page: 95,
				amounts: makeAmounts(-500_000),
			},
		);
		await writeFile(unitPath, JSON.stringify(unitJson), "utf8");

		const topicsFile = path.join(tmpRoot, "topics.toml");
		await writeFile(
			topicsFile,
			`
[[topics]]
id = "zero-sum-topic"
name_de = "Nullsummen-Test"
name_en = "Zero-sum test"
description_de = "Testfall für die Build-Prüfung."
description_en = "Test case for the build-time guard."
measure = "income"
codes = ["6.1.1"]
unit_names = []
items = ["4099001", "4099002"]
`,
			"utf8",
		);

		await enrichApiDir(synthApi);
		const res = buildSiteToOutDir(synthApi, distDir, { HAUSHALT_TOPICS_FILE: topicsFile }, { allowFailure: true });
		assert.notEqual(res.status, 0, "astro build must fail when a topic prints 0 EUR while the unit total is non-zero");
		const combined = `${res.stdout}\n${res.stderr}`;
		assert.match(
			combined,
			/Topic "zero-sum-topic" \(2026, (?:de|en)\) would print 0 EUR as its headline while the unit's own total is 17000000 EUR\./,
			`expected build-time guard error message in build output, got:\n${combined.slice(-1500)}`,
		);
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("shared topic unit matcher, multi-supplement changedSupplementNumber, and consistent missing interest income", async () => {
	// collectTopicMatchedNodes equals resolveTopicParts.parts (plus any 0 EUR placeholder units cut by a supplement).
	const task2026 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const taskIndex = indexLensTree(task2026);
	const col = { fiscalYear: 2026, role: "plan" };
	const schoolsTopic = parseTopicsToml(`
[[topics]]
id = "schulen"
name_de = "Schulen"
name_en = "Schools"
measure = "expenses"
codes = ["2.1"]
unit_names = []
`)[0];
	const matched = collectTopicMatchedNodes(schoolsTopic, taskIndex, col);
	const resolved = resolveTopicParts(schoolsTopic, taskIndex, col);
	const nonZeroMatchedIds = matched.keptNodes
		.filter((n) => {
			const fig = n.figures.find((f) => f.fiscal_year === 2026 && f.role === "plan");
			return !(fig?.expenses === 0 && (fig.income === null || fig.income === 0));
		})
		.map((n) => n.id)
		.sort();
	assert.deepEqual(
		nonZeroMatchedIds,
		resolved.parts.map((p) => p.node.id).sort(),
		"collectTopicMatchedNodes (minus 0 EUR placeholders) must match resolveTopicParts.parts identically",
	);

	// Items topic with two supplements where supplement 2 changed an item without dropping it ->
	// changedSupplementNumber must be 2 (never falling back to supplement 1).
	const detail61100 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/units/produktbudget-61100.json"), "utf8"),
	);
	const tbl = detail61100.tables.find((t) => t.statement === "result" && t.detailed);
	const colIdx = tbl.columns.findIndex((c) => c.fiscal_year === 2026 && c.role === "plan");
	const grundsteuerB = tbl.lines.find((l) => l.row === 1 && l.item === "4012000");
	assert.ok(grundsteuerB);
	grundsteuerB.replaced = tbl.columns.map((_, i) =>
		i === colIdx
			? {
					supplement: 2,
					amount_eur: grundsteuerB.amounts[colIdx] - 100_000,
					page: grundsteuerB.page,
					supplement_page: 12,
					derived: false,
				}
			: null,
	);
	const taxTopic = parseTopicsToml(`
[[topics]]
id = "steuern"
name_de = "Steuern"
name_en = "Taxes"
measure = "income"
codes = ["6.1.1"]
unit_names = []
items = ["401", "402", "403"]
`)[0];
	const resTax = resolveTopicParts(taxTopic, taskIndex, col);
	const accTax = extractTopicAccountParts({
		topic: taxTopic,
		resolved: resTax,
		taskIndex,
		detailsBySlug: new Map([["produktbudget-61100", detail61100]]),
		col,
		locale: "de",
	});
	assert.ok(accTax);
	assert.equal(accTax.droppedSupplementNumber, null, "item was amended, not dropped");
	assert.equal(
		accTax.changedSupplementNumber,
		2,
		"items course notice must name supplement 2 that made the change, not supplement 1",
	);

	// Interest topic with NO +1 interest-income kind -> BOTH root headline and unit rows yield income=null, result=null.
	const interestTree = structuredClone(task2026);
	const rootNode = interestTree.nodes.find((n) => n.kind === "root");
	const finUnit = interestTree.nodes.find((n) => n.unit?.slug === "produktbudget-61200");
	assert.ok(rootNode && finUnit);
	rootNode.kinds = (rootNode.kinds ?? []).filter((k) => !(k.feeds === 22 && k.sign === 1));
	finUnit.kinds = (finUnit.kinds ?? []).filter((k) => !(k.feeds === 22 && k.sign === 1));
	if (!rootNode.kinds.some((k) => k.feeds === 22 && k.sign === -1)) {
		rootNode.kinds.push({
			row: 21,
			label: "Zinsen und sonstige Finanzaufwendungen",
			sign: -1,
			feeds: 22,
			amounts: [300_000, 320_000, 350_000, 350_000],
		});
	}
	if (!finUnit.kinds.some((k) => k.feeds === 22 && k.sign === -1)) {
		finUnit.kinds.push({
			row: 21,
			label: "Zinsen und sonstige Finanzaufwendungen",
			sign: -1,
			feeds: 22,
			amounts: [300_000, 320_000, 350_000, 350_000],
		});
	}
	const interestTopic = parseTopicsToml(`
[[topics]]
id = "zinsen"
name_de = "Zinsen"
name_en = "Interest"
measure = "interest"
codes = ["6.1.2"]
unit_names = []
`)[0];
	const resInterest = resolveTopicParts(interestTopic, indexLensTree(interestTree), col);
	assert.equal(resInterest.totalIncome, null, "root interest income must be null when absent");
	assert.equal(resInterest.totalResult, null, "root net interest must be null when income is absent");
	assert.ok(resInterest.parts.length >= 1, "expected at least one interest-paying unit");
	for (const part of resInterest.parts) {
		assert.equal(part.income, null, "unit interest income must be null when absent");
		assert.equal(
			part.result,
			null,
			"unit net interest must be null when interest income is absent, matching root headline",
		);
	}
});

test("multi-supplement Topic.astro items-course notice names supplement 2 that made the change (built site)", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "test-l3-two-supps-"));
	const synthApi = path.join(tmpRoot, "api");
	const distDir = path.join(tmpRoot, "dist");

	try {
		await cp(taxesApiRoot, synthApi, { recursive: true });

		const budgetListPath = path.join(synthApi, "v1/budget.json");
		const budgetPath = path.join(synthApi, "v1/budget/999990000000.json");
		const plan2026Path = path.join(synthApi, "v1/budget/999990000000/plans/2026.json");
		const task2026Path = path.join(synthApi, "v1/budget/999990000000/plans/2026/lenses/task.json");
		const unit61100Path = path.join(synthApi, "v1/budget/999990000000/plans/2026/units/produktbudget-61100.json");
		const docsPath = path.join(synthApi, "v1/budget/999990000000/documents.json");

		const budgetData = JSON.parse(await readFile(budgetPath, "utf8"));
		const plan2026 = JSON.parse(await readFile(plan2026Path, "utf8"));
		const task2026 = JSON.parse(await readFile(task2026Path, "utf8"));
		const detail61100 = JSON.parse(await readFile(unit61100Path, "utf8"));
		const docsData = JSON.parse(await readFile(docsPath, "utf8"));

		const supp1Sha = "1".repeat(64);
		const supp2Sha = "2".repeat(64);
		const supp1 = {
			number: 1,
			title: "1. Nachtragshaushalt 2026 der Stadt Musterstadt",
			official_url: "https://example.invalid/musterstadt/nachtrag1-2026.pdf",
			sha256: supp1Sha,
			pages: 10,
			source_date: "2026-04-10",
		};
		const supp2 = {
			number: 2,
			title: "2. Nachtragshaushalt 2026 der Stadt Musterstadt",
			official_url: "https://example.invalid/musterstadt/nachtrag2-2026.pdf",
			sha256: supp2Sha,
			pages: 12,
			source_date: "2026-09-15",
		};

		// Supplement 2 amends Grundsteuer B (4012000) by +100,000 EUR without dropping items.
		const tbl = detail61100.tables.find((t) => t.statement === "result" && t.detailed);
		const colIdx = tbl.columns.findIndex((c) => c.fiscal_year === 2026 && c.role === "plan");
		const grundsteuerB = tbl.lines.find((l) => l.row === 1 && l.item === "4012000");
		const row1Line = tbl.lines.find((l) => l.row === 1 && l.item === null);
		assert.ok(grundsteuerB && row1Line);
		const origAmt = grundsteuerB.amounts[colIdx];
		grundsteuerB.amounts[colIdx] = origAmt + 100_000;
		grundsteuerB.replaced = tbl.columns.map((_, i) =>
			i === colIdx
				? {
						supplement: 2,
						amount_eur: origAmt,
						page: grundsteuerB.page,
						supplement_page: 7,
						derived: false,
					}
				: null,
		);
		const origRow1 = row1Line.amounts[colIdx];
		row1Line.amounts[colIdx] = origRow1 + 100_000;
		row1Line.replaced = tbl.columns.map((_, i) =>
			i === colIdx
				? {
						supplement: 2,
						amount_eur: origRow1,
						page: row1Line.page,
						supplement_page: 7,
						derived: false,
					}
				: null,
		);

		plan2026.supplements = [supp1, supp2];
		const bPlan = budgetData.plans.find((p) => p.plan_year === 2026);
		bPlan.supplements = [supp1, supp2];
		for (const s of [supp1, supp2]) {
			docsData.documents.push({
				plan_year: 2026,
				kind: "supplementary_budget",
				title: s.title,
				official_url: s.official_url,
				sha256: s.sha256,
				pages: s.pages,
				fetched_at: "2026-09-16T08:00:00Z",
				tables: 1,
				held_back: 0,
				held_back_tables: [],
				supplement: s.number,
				source_date: s.source_date,
			});
		}

		await writeFile(budgetPath, JSON.stringify(budgetData, null, "\t"));
		if (await fileExists(budgetListPath)) {
			const listData = JSON.parse(await readFile(budgetListPath, "utf8"));
			await writeFile(budgetListPath, JSON.stringify(listData, null, "\t"));
		}
		await writeFile(plan2026Path, JSON.stringify(plan2026, null, "\t"));
		await writeFile(task2026Path, JSON.stringify(task2026, null, "\t"));
		await writeFile(unit61100Path, JSON.stringify(detail61100, null, "\t"));
		await writeFile(docsPath, JSON.stringify(docsData, null, "\t"));

		const topicsFile = path.join(tmpRoot, "topics.toml");
		await writeFile(topicsFile, SAMPLE_TOPICS_TOML.trim(), "utf8");

		await enrichApiDir(synthApi);
		buildSiteToOutDir(synthApi, distDir, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			HAUSHALT_TOPICS_FILE: topicsFile,
		});

		for (const [route, expectedSupp, wrongSupp] of [
			["/2026/themen/steuern/", "2. Nachtrag", "1. Nachtrag"],
			["/en/2026/topics/steuern/", "2nd supplement", "1st supplement"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const yearsNotice =
				html.match(/<div\b[^>]*data-supplement-scope="topic-years"[^>]*>([\s\S]*?)<\/div>/i)?.[0] ?? "";
			assert.ok(yearsNotice.length > 0, `${route}: expected topic-years supplement notice`);
			assert.ok(
				yearsNotice.includes(expectedSupp),
				`${route}: topic-years notice must name "${expectedSupp}", got: ${yearsNotice}`,
			);
			assert.equal(
				yearsNotice.includes(wrongSupp),
				false,
				`${route}: topic-years notice must not blame "${wrongSupp}"`,
			);
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("droppedRowsSentence names the rows once the supplement prints other items", () => {
	assert.equal(droppedRowsSentence([], true, "de"), undefined);
	assert.match(droppedRowsSentence(["Zinsen"], false, "de"), /nur noch diese Summe\.$/);
	assert.match(droppedRowsSentence(["Zinsen", "Steuern"], false, "de"), /nur noch diese Summen\.$/);
	const named = droppedRowsSentence(["Zinsen", "Zinsen"], true, "de");
	assert.match(named, /: Zinsen\.$/);
	assert.doesNotMatch(named, /diese Summe/);
	assert.match(droppedRowsSentence(["Interest"], true, "en"), /for: Interest\.$/);
});
