// Unit tests for accounts-items null-page handling (LOW-8).

import assert from "node:assert/strict";
import { test } from "node:test";
import { extractAccountsKindBreakdown, prepareAccountsItemsTableModel } from "../src/lib/accounts-items.ts";

test("line-based accounts item with page=null does not render page 0", () => {
	const accounts = {
		release: { label: "2026-12-26.1", released_at: "2026-12-26T10:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		fiscal_year: 2025,
		document: {
			plan_year: 2025,
			kind: "annual_accounts",
			title: "Jahresabschluss 2025",
			official_url: "https://example.invalid/ja-2025.csv",
			sha256: "0".repeat(64),
			pages: 0,
			fetched_at: "2026-06-15T09:00:00Z",
			tables: 1,
			held_back: 0,
			held_back_tables: [],
		},
		columns: [
			{ column: 1, kind: "plan", role: "updated_plan", fiscal_year: 2025, figure_kind: "planned" },
			{ column: 2, kind: "result", role: "actual", fiscal_year: 2025, figure_kind: "annual_accounts" },
		],
		result: [
			{
				row: 11,
				label: "Personalaufwendungen",
				sign: -1,
				feeds: 17,
				amounts: [100000, 105000],
				block: "ordinary_expenses",
				total: false,
				plain_de: "Personal",
				plain_en: "Staff",
				slug_de: "personal",
				slug_en: "staff",
				items: [
					{
						item: "5012000",
						label: "Dienstbezüge",
						page: null,
						source_line: 42,
						amounts: [100000, 105000],
						display_label: "Dienstbezüge",
						label_truncated: false,
						cash_effect: null,
						cash_effect_code: null,
						chart_source: null,
					},
				],
				netted_items: [
					{
						item: "5012000",
						label: "Dienstbezüge",
						amount_eur: 105000,
						merged_items: ["5012000"],
						display_label: "Dienstbezüge",
						label_truncated: false,
						cash_effect: null,
						cash_effect_code: null,
						chart_source: null,
					},
				],
				cash_effect_dominance: null,
				items_actual_sum_eur: 105000,
				items_updated_plan_sum_eur: 100000,
			},
		],
		financial: [],
		totals: {},
		caveats: [],
	};

	const breakdown = extractAccountsKindBreakdown(accounts, 11, "expenses", "de");
	assert.ok(breakdown);
	assert.equal(breakdown.items[0].page, null);
	assert.equal(breakdown.nettedItems[0].page, null);
	assert.deepEqual(breakdown.pages, []);

	const table = prepareAccountsItemsTableModel(breakdown, 2025, "de");
	assert.equal(table.rows[0].pageNumber, null);
	assert.equal(table.rows[0].pageText, "");
	const csv = decodeURIComponent(table.csvHref.replace(/^data:text\/csv;charset=utf-8,/, ""));
	const dataRow = csv.trim().split("\n")[1];
	assert.ok(!dataRow.endsWith(",0"), `CSV row must not end with fake page 0: ${dataRow}`);
	assert.ok(dataRow.endsWith(","), `CSV row should have empty page cell: ${dataRow}`);
});
