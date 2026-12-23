// Regression test reproducing review_blocks.md L1:
// Two 6.1.2 units where unit A uses the 26-row partial result form (interest
// paid on row 20) and unit B uses the 27-row form with a global expense cut
// (row 20 is interest received = 77,000, row 21 is interest paid = 3,000).
// Taking unit A's row number and applying it to unit B sums 1,000 + 77,000
// instead of 1,000 + 3,000 (and in order [B, A] reads row 21 of A, missing A).

import assert from "node:assert/strict";
import test from "node:test";
import { extractDistrictStateLevies } from "../src/lib/income.ts";

function makeFinanceNode(slug, code, name) {
	return {
		id: slug,
		parent: "root",
		kind: "unit",
		code,
		label: name,
		unit: { slug, code, name, level: "Produktbudget" },
		figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 0, result: 0 }],
		kinds: [],
	};
}

function makeUnitDetail26(slug, code, name, interestPaid) {
	return {
		unit: { slug, code, name, level: "Produktbudget" },
		tables: [
			{
				statement: "result",
				detailed: true,
				columns: [{ fiscal_year: 2026, role: "plan" }],
				lines: [
					{
						row: 20,
						item: null,
						label: "Zinsen und sonstige Finanzaufwendungen",
						amounts: [interestPaid],
						page: 10,
						block: "financial",
						total: false,
						plain_de: "Zinsen gezahlt",
						plain_en: "Interest paid",
						slug_de: "zinsen-gezahlt",
						slug_en: "interest-paid",
					},
					{
						row: 20,
						item: "5517000",
						label: "Zinsaufwendungen an Kreditinstitute",
						amounts: [interestPaid],
						page: 10,
						block: "financial",
						total: false,
						plain_de: "Zinsen gezahlt",
						plain_en: "Interest paid",
						slug_de: "zinsen-gezahlt",
						slug_en: "interest-paid",
					},
				],
			},
		],
	};
}

function makeUnitDetail27(slug, code, name, interestReceived, interestPaid) {
	return {
		unit: { slug, code, name, level: "Produktbudget" },
		tables: [
			{
				statement: "result",
				detailed: true,
				columns: [{ fiscal_year: 2026, role: "plan" }],
				lines: [
					{
						row: 20,
						item: null,
						label: "Finanzerträge",
						amounts: [interestReceived],
						page: 20,
						block: "financial",
						total: false,
						plain_de: "Zinsen erhalten",
						plain_en: "Interest received",
						slug_de: "zinsen-erhalten",
						slug_en: "interest-received",
					},
					{
						row: 20,
						item: "4617000",
						label: "Zinserträge von Kreditinstituten",
						amounts: [interestReceived],
						page: 20,
						block: "financial",
						total: false,
						plain_de: "Zinsen erhalten",
						plain_en: "Interest received",
						slug_de: "zinsen-erhalten",
						slug_en: "interest-received",
					},
					{
						row: 21,
						item: null,
						label: "Zinsen und sonstige Finanzaufwendungen",
						amounts: [interestPaid],
						page: 20,
						block: "financial",
						total: false,
						plain_de: "Zinsen gezahlt",
						plain_en: "Interest paid",
						slug_de: "zinsen-gezahlt",
						slug_en: "interest-paid",
					},
					{
						row: 21,
						item: "5517000",
						label: "Zinsaufwendungen an Kreditinstitute",
						amounts: [interestPaid],
						page: 20,
						block: "financial",
						total: false,
						plain_de: "Zinsen gezahlt",
						plain_en: "Interest paid",
						slug_de: "zinsen-gezahlt",
						slug_en: "interest-paid",
					},
				],
			},
		],
	};
}

test("L1: mixed 26-row and 27-row 6.1.2 units sum interest paid per unit in both orders", () => {
	const nodeA = makeFinanceNode("finanz-a", "6.1.2.1", "Allgemeine Finanzwirtschaft A");
	const nodeB = makeFinanceNode("finanz-b", "6.1.2.2", "Allgemeine Finanzwirtschaft B");
	const details = new Map([
		["finanz-a", makeUnitDetail26("finanz-a", "6.1.2.1", "Allgemeine Finanzwirtschaft A", 1000)],
		["finanz-b", makeUnitDetail27("finanz-b", "6.1.2.2", "Allgemeine Finanzwirtschaft B", 77000, 3000)],
	]);
	const col = { fiscalYear: 2026, role: "plan" };

	const ab = extractDistrictStateLevies([], [nodeA, nodeB], details, col, 100000);
	assert.equal(ab?.interest.accountsSum, 4000, "order [A, B] must sum 1,000 + 3,000 (not 77,000 interest received)");

	const ba = extractDistrictStateLevies([], [nodeB, nodeA], details, col, 100000);
	assert.equal(ba?.interest.accountsSum, 4000, "order [B, A] must sum 3,000 + 1,000 without dropping unit A");
});
