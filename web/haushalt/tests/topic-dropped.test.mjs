// Verification for hh-topic-dropped:
// When an applied supplementary budget prints a unit by row only and drops its
// single account items (amounts[col] = null with replaced[col]), items-based
// topics and income-kind drill-downs must never sum an empty set to 0 EUR:
// - If the topic's items made up a dropped row in full in the original plan
//   (difference 0 after zero items), the row's amount in force stands for them.
// - If they made up only part of the row, the topic has no figure (null) for
//   the year and shows the original amounts marked as original.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { indexLensTree } from "../src/lib/budget.ts";
import { extractRowAccounts, findGeneralFinanceUnits } from "../src/lib/income.ts";
import { extractTopicAccountParts, resolveTopicParts } from "../src/lib/topics.ts";
import { parseTopicsToml } from "../src/lib/topics-toml.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const taxesApiRoot = path.join(pkgRoot, "tests/fixture-taxes/api");

const ORIG_DOC_SHA = "0000000000000000000000000000000000000000000000000000000000000001";
const SUPP_DOC_SHA = "0000000000000000000000000000000000000000000000000000000000000099";

/**
 * Mutate a cloned fixture-taxes 2026 task tree and unit 61100 detail so that
 * a 1st supplement reprints rows 1, 2, and 15 by row only (dropping every
 * single account item to null with a `replaced` entry) and adds a 0 EUR
 * non-matching item to row 15 to verify "difference 0 after zero items".
 */
async function buildDroppedItemsFixture() {
	const taskTree = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const detail61100 = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/plans/2026/units/produktbudget-61100.json"), "utf8"),
	);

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
	table.lines.splice(row15Idx + 1, 0, {
		row: 15,
		item: "5318000",
		breakdown: true,
		total: false,
		groups: ["53"],
		label: "Zuschüsse an übrige Bereiche",
		page: 96,
		amounts: [0, 0, 0, 0],
	});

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

	// Update unit 61100 figures in taskTree to match the supplement in force.
	const unitNode = taskTree.nodes.find((n) => n.id === "unit-produktbudget-61100");
	const planFig = unitNode.figures.find((f) => f.fiscal_year === 2026 && f.role === "plan");
	planFig.replaced = {
		income: planFig.income,
		expenses: planFig.expenses,
		result: planFig.result,
		document_sha256: ORIG_DOC_SHA,
		page: 95,
		supplement: 1,
		supplement_document_sha256: SUPP_DOC_SHA,
		supplement_page: 21,
	};
	planFig.income = 17_500_000;
	planFig.expenses = 2_850_000;
	planFig.result = 14_650_000;

	return {
		taskIndex: indexLensTree(taskTree),
		detailsBySlug: new Map([["produktbudget-61100", detail61100]]),
	};
}

test("Req 1 & 2 (unit): supplement dropping all items of a row must use in-force row totals for full-row topics and null for partial-row topics, never 0 EUR", async () => {
	const { taskIndex, detailsBySlug } = await buildDroppedItemsFixture();
	const col = { fiscalYear: 2026, role: "plan" };
	const topics = parseTopicsToml(`
[[topics]]
id = "steuern"
name_de = "Steuern und Zuweisungen"
name_en = "Taxes and grants"
measure = "income"
codes = ["6.1.1"]
unit_names = []
items = ["4011000", "4012000", "4013000", "4021000", "4022000", "411"]
items_group_rest = true

[[topics]]
id = "kreisumlage"
name_de = "Kreisumlage und andere Umlagen"
name_en = "District levy and other levies"
measure = "expenses"
codes = ["6.1.1"]
unit_names = []
items = ["Umlage"]

[[topics]]
id = "grundsteuer-b"
name_de = "Grundsteuer B"
name_en = "Property tax B"
measure = "income"
codes = ["6.1.1"]
unit_names = []
items = ["4012000"]
`);

	const [steuernTopic, kreisTopic, partialTopic] = topics;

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
	assert.equal(
		accSteuern.totalAmount,
		17_500_000,
		"full-row steuern topic must use in-force row totals (17,500,000 EUR), never 0 EUR",
	);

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
	assert.equal(
		accKreis.totalAmount,
		2_850_000,
		"full-row kreisumlage topic must use in-force row 15 total (2,850,000 EUR), never 0 EUR",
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
	assert.equal(
		accPartial.totalAmount,
		null,
		"partial-row topic whose items were dropped by a supplement must have null total, never 0 EUR",
	);

	// Income-kind extraction for row 1 (Steuern) and row 2 (Zuwendungen) must also recover row totals, never 0 EUR!
	const gfUnits = findGeneralFinanceUnits(taskIndex);
	const row1 = extractRowAccounts(gfUnits.allUnits, detailsBySlug, 1, col);
	const row2 = extractRowAccounts(gfUnits.allUnits, detailsBySlug, 2, col);
	assert.equal(row1.accountsSum, 12_500_000, "row 1 Steuern must carry in-force row sum (12,500,000 EUR)");
	assert.equal(row2.accountsSum, 5_000_000, "row 2 Zuwendungen must carry in-force row sum (5,000,000 EUR)");
});
