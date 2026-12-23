// Generate tests/fixture-taxes/api/ from tests/fixture-accounts/api/ by replacing
// unassigned general-finance unit 90001 in plan 2026 with framework-coded units
// under area 6 ("6.1.1.00" taxes/transfers/levies and "6.1.2.00" general financial
// management/interest) carrying detailed account lines, and adding 6.1.1.00 /
// 6.1.2.00 with partial-column account lines (null in 2023 actual, reported in
// 2024 previous_plan and 2025 plan) plus root kinds on plan 2025.
//
// Usage:
//   node scripts/gen-fixture-taxes.mjs

import { cp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const srcRoot = path.join(pkgRoot, "tests/fixture-accounts");
const dstRoot = path.join(pkgRoot, "tests/fixture-taxes");
const dstApiDir = path.join(dstRoot, "api");

const ARS = "999990000000";

const RESULT_ROW_META = {
	1: {
		block: "ordinary_income",
		total: false,
		plain_de: "Steuern",
		plain_en: "Taxes",
		slug_de: "steuern",
		slug_en: "taxes",
	},
	2: {
		block: "ordinary_income",
		total: false,
		plain_de: "Zuweisungen und Zuschüsse",
		plain_en: "Grants and allocations",
		slug_de: "zuwendungen",
		slug_en: "transfers",
	},
	3: {
		block: "ordinary_income",
		total: false,
		plain_de: "Sonstige Übertragungen",
		plain_en: "Other transfers",
		slug_de: "sonstige-uebertragungen",
		slug_en: "other-transfers",
	},
	4: {
		block: "ordinary_income",
		total: false,
		plain_de: "Gebühren und Beiträge",
		plain_en: "Fees and contributions",
		slug_de: "gebuehren-und-beitraege",
		slug_en: "fees-and-contributions",
	},
	5: {
		block: "ordinary_income",
		total: false,
		plain_de: "Mieten und Verkäufe",
		plain_en: "Rents and sales",
		slug_de: "mieten-und-verkaeufe",
		slug_en: "rents-and-sales",
	},
	6: {
		block: "ordinary_income",
		total: false,
		plain_de: "Erstattungen",
		plain_en: "Reimbursements",
		slug_de: "erstattungen",
		slug_en: "reimbursements",
	},
	7: {
		block: "ordinary_income",
		total: false,
		plain_de: "Sonstiges",
		plain_en: "Other income",
		slug_de: "sonstiges",
		slug_en: "other-income",
	},
	8: {
		block: "ordinary_income",
		total: false,
		plain_de: "Selbst erstellte Anlagen",
		plain_en: "Self-constructed assets",
		slug_de: "selbst-erstellte-anlagen",
		slug_en: "self-constructed-assets",
	},
	9: {
		block: "ordinary_income",
		total: false,
		plain_de: "Bestandsveränderungen",
		plain_en: "Inventory changes",
		slug_de: "bestandsveraenderungen",
		slug_en: "inventory-changes",
	},
	10: {
		block: "ordinary_income",
		total: true,
		plain_de: "Laufende Einnahmen",
		plain_en: "Operating income",
		slug_de: "laufende-einnahmen",
		slug_en: "operating-income",
	},
	11: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Personal",
		plain_en: "Staff",
		slug_de: "personal",
		slug_en: "staff",
	},
	12: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Versorgung",
		plain_en: "Pensions",
		slug_de: "versorgung",
		slug_en: "pensions",
	},
	13: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Sach- und Dienstleistungen",
		plain_en: "Goods and services",
		slug_de: "sach-und-dienstleistungen",
		slug_en: "goods-and-services",
	},
	14: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Abschreibungen",
		plain_en: "Depreciation",
		slug_de: "abschreibungen",
		slug_en: "depreciation",
	},
	15: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Zuschüsse und Umlagen",
		plain_en: "Grants and levies",
		slug_de: "zuschuesse-und-umlagen",
		slug_en: "grants-and-levies",
	},
	16: {
		block: "ordinary_expenses",
		total: false,
		plain_de: "Sonstiges",
		plain_en: "Other expenses",
		slug_de: "sonstiges",
		slug_en: "other-expenses",
	},
	18: {
		block: "ordinary_expenses",
		total: true,
		plain_de: "Laufende Ausgaben",
		plain_en: "Operating expenses",
		slug_de: "laufende-ausgaben",
		slug_en: "operating-expenses",
	},
	19: {
		block: "ordinary_result",
		total: true,
		plain_de: "Ordentliches Ergebnis",
		plain_en: "Operating balance",
		slug_de: "ordentliches-ergebnis",
		slug_en: "operating-balance",
	},
	20: {
		block: "financial",
		total: false,
		plain_de: "Zinserträge",
		plain_en: "Interest received",
		slug_de: "zinsertraege",
		slug_en: "interest-received",
	},
	21: {
		block: "financial",
		total: false,
		plain_de: "Zinsen",
		plain_en: "Interest paid",
		slug_de: "zinsen",
		slug_en: "interest-paid",
	},
	22: {
		block: "financial",
		total: true,
		plain_de: "Finanzergebnis",
		plain_en: "Financial result",
		slug_de: "finanzergebnis",
		slug_en: "financial-result",
	},
	23: {
		block: "result_before_internal",
		total: true,
		plain_de: "Ergebnis vor internen Verrechnungen",
		plain_en: "Result before internal charges",
		slug_de: "ergebnis-vor-internen-verrechnungen",
		slug_en: "result-before-internal-charges",
	},
	24: {
		block: "internal",
		total: false,
		plain_de: "Verrechnungen innerhalb der Verwaltung (erhalten)",
		plain_en: "Internal charges between units (received)",
		slug_de: "interne-verrechnungen-erhalten",
		slug_en: "internal-charges-received",
	},
	25: {
		block: "internal",
		total: false,
		plain_de: "Verrechnungen innerhalb der Verwaltung (gezahlt)",
		plain_en: "Internal charges between units (charged)",
		slug_de: "interne-verrechnungen-gezahlt",
		slug_en: "internal-charges-charged",
	},
	26: {
		block: "result",
		total: true,
		plain_de: "Ergebnis",
		plain_en: "Result",
		slug_de: "ergebnis",
		slug_en: "result",
	},
};

function enrichTree(tree) {
	return {
		...tree,
		nodes: tree.nodes.map((node) => ({
			...node,
			...(node.kinds ? { kinds: node.kinds.map((k) => ({ ...k, ...(RESULT_ROW_META[k.row] ?? {}) })) } : {}),
		})),
	};
}

function enrichUnit(unit) {
	return {
		...unit,
		tables: unit.tables.map((tbl) => ({
			...tbl,
			lines: tbl.lines.map((line) => {
				const meta = tbl.statement === "result" ? RESULT_ROW_META[line.row] : undefined;
				if (!meta) return line;
				const { total: _ignored, ...rest } = meta;
				return { ...line, ...rest };
			}),
		})),
	};
}

await rm(dstRoot, { recursive: true, force: true });
await cp(srcRoot, dstRoot, { recursive: true });

const plan2026Path = path.join(dstApiDir, `v1/budget/${ARS}/plans/2026.json`);
const plan2025Path = path.join(dstApiDir, `v1/budget/${ARS}/plans/2025.json`);
const plan2026 = JSON.parse(await readFile(plan2026Path, "utf8"));
const plan2025 = JSON.parse(await readFile(plan2025Path, "utf8"));
const RELEASE = plan2026.release;
const AREA = plan2026.area;

// --- Plan 2026: add area-6 -> group-6-1 -> 6.1.1.00 and 6.1.2.00 ---
// Keep unassigned with zero-free small unit? No: split existing 90001 totals
// cleanly into 61100 + 61200 so root/plan totals remain byte-identical!
// Existing 90001 in 2026 plan:
//   2024 actual:        income 16_000_000, expenses 2_800_000, result 13_200_000
//   2025 previous_plan: income 16_500_000, expenses 2_900_000, result 13_600_000
//   2026 plan:          income 17_100_000, expenses 3_000_000, result 14_100_000
//   2027 planning:      income 17_500_000, expenses 3_100_000, result 14_400_000
// Split into:
//   61100 (6.1.1.00):
//     2024: income 15_900_000 (row1 11_500_000 + row2 4_400_000), expenses 2_550_000 (row15), result 13_350_000
//     2025: income 16_400_000 (row1 11_900_000 + row2 4_500_000), expenses 2_630_000 (row15), result 13_770_000
//     2026: income 17_000_000 (row1 12_300_000 + row2 4_700_000), expenses 2_710_000 (row15), result 14_290_000
//     2027: income 17_400_000 (row1 12_600_000 + row2 4_800_000), expenses 2_800_000 (row15), result 14_600_000
//   61200 (6.1.2.00):
//     2024: income 100_000 (row7), expenses 250_000 (row13 150_000 + row16 100_000), fin +110_000 - 190_000, int +100_000 - 20_000 -> result -150_000
//     2025: income 100_000 (row7), expenses 270_000 (row13 160_000 + row16 110_000), fin +120_000 - 200_000, int +100_000 - 20_000 -> result -170_000
//     2026: income 100_000 (row7), expenses 290_000 (row13 170_000 + row16 120_000), fin +120_000 - 200_000, int +100_000 - 20_000 -> result -190_000
//     2027: income 100_000 (row7), expenses 300_000 (row13 180_000 + row16 120_000), fin +120_000 - 200_000, int +100_000 - 20_000 -> result -200_000
// Note: 61100 + 61200 sums to 16M/2.8M/13.2M, 16.5M/2.9M/13.6M, 17.1M/3.0M/14.1M, 17.5M/3.1M/14.4M!

const cols2026 = plan2026.columns;

const figs61100_2026 = [
	{ fiscal_year: 2024, role: "actual", income: 15_900_000, expenses: 2_550_000, result: 13_350_000 },
	{ fiscal_year: 2025, role: "previous_plan", income: 16_400_000, expenses: 2_630_000, result: 13_770_000 },
	{ fiscal_year: 2026, role: "plan", income: 17_000_000, expenses: 2_710_000, result: 14_290_000 },
	{ fiscal_year: 2027, role: "planning", income: 17_400_000, expenses: 2_800_000, result: 14_600_000 },
];

const figs61200_2026 = [
	{ fiscal_year: 2024, role: "actual", income: 100_000, expenses: 250_000, result: -150_000 },
	{ fiscal_year: 2025, role: "previous_plan", income: 100_000, expenses: 270_000, result: -170_000 },
	{ fiscal_year: 2026, role: "plan", income: 100_000, expenses: 290_000, result: -190_000 },
	{ fiscal_year: 2027, role: "planning", income: 100_000, expenses: 300_000, result: -200_000 },
];

const figsArea6_2026 = [
	{ fiscal_year: 2024, role: "actual", income: 16_000_000, expenses: 2_800_000, result: 13_200_000 },
	{ fiscal_year: 2025, role: "previous_plan", income: 16_500_000, expenses: 2_900_000, result: 13_600_000 },
	{ fiscal_year: 2026, role: "plan", income: 17_100_000, expenses: 3_000_000, result: 14_100_000 },
	{ fiscal_year: 2027, role: "planning", income: 17_500_000, expenses: 3_100_000, result: 14_400_000 },
];

const kinds61100_2026 = [
	{
		row: 1,
		label: "Steuern und ähnliche Abgaben",
		sign: 1,
		feeds: 10,
		amounts: [11_500_000, 11_900_000, 12_300_000, 12_600_000],
	},
	{
		row: 2,
		label: "Zuwendungen und allgemeine Umlagen",
		sign: 1,
		feeds: 10,
		amounts: [4_400_000, 4_500_000, 4_700_000, 4_800_000],
	},
	{
		row: 15,
		label: "Transferaufwendungen",
		sign: -1,
		feeds: 18,
		amounts: [2_550_000, 2_630_000, 2_710_000, 2_800_000],
	},
];

const kinds61200_2026 = [
	{
		row: 7,
		label: "Sonstige ordentliche Erträge",
		sign: 1,
		feeds: 10,
		amounts: [100_000, 100_000, 100_000, 100_000],
	},
	{
		row: 13,
		label: "Aufwendungen für Sach- und Dienstleistungen",
		sign: -1,
		feeds: 18,
		amounts: [150_000, 160_000, 170_000, 180_000],
	},
	{
		row: 16,
		label: "Sonstige ordentliche Aufwendungen",
		sign: -1,
		feeds: 18,
		amounts: [100_000, 110_000, 120_000, 120_000],
	},
	{
		row: 20,
		label: "Finanzerträge",
		sign: 1,
		feeds: 22,
		amounts: [110_000, 120_000, 120_000, 120_000],
	},
	{
		row: 21,
		label: "Zinsen und sonstige Finanzaufwendungen",
		sign: -1,
		feeds: 22,
		amounts: [190_000, 200_000, 200_000, 200_000],
	},
	{
		row: 24,
		label: "Erträge aus internen Leistungsbeziehungen",
		sign: 1,
		feeds: 26,
		amounts: [100_000, 100_000, 100_000, 100_000],
	},
	{
		row: 25,
		label: "Aufwendungen aus internen Leistungsbeziehungen",
		sign: -1,
		feeds: 26,
		amounts: [20_000, 20_000, 20_000, 20_000],
	},
];

const kindsArea6_2026 = [...kinds61100_2026, ...kinds61200_2026].sort((a, b) => a.row - b.row);

const unitRef61100 = {
	slug: "produktbudget-61100",
	level: "Produktbudget",
	key: "61100",
	code: "6.1.1.00",
	name: "Steuern, allgemeine Zuweisungen und Umlagen",
};

const unitRef61200 = {
	slug: "produktbudget-61200",
	level: "Produktbudget",
	key: "61200",
	code: "6.1.2.00",
	name: "Sonstige allgemeine Finanzwirtschaft",
};

// Update 2026 task lens: replace unassigned + unit-produktbudget-90001 with area-6 -> group-6-1 -> 61100 & 61200.
const task2026Path = path.join(dstApiDir, `v1/budget/${ARS}/plans/2026/lenses/task.json`);
const task2026 = JSON.parse(await readFile(task2026Path, "utf8"));
task2026.nodes = task2026.nodes.filter((n) => n.id !== "unassigned" && n.id !== "unit-produktbudget-90001");
task2026.nodes.push(
	{
		id: "area-6",
		parent: "root",
		kind: "area",
		label: "Zentrale Finanzleistungen",
		code: "6",
		unit: null,
		figures: figsArea6_2026,
		kinds: kindsArea6_2026,
	},
	{
		id: "group-6-1",
		parent: "area-6",
		kind: "group",
		label: "Allgemeine Finanzwirtschaft",
		code: "6.1",
		unit: null,
		figures: figsArea6_2026,
		kinds: kindsArea6_2026,
	},
	{
		id: "unit-produktbudget-61100",
		parent: "group-6-1",
		kind: "unit",
		label: unitRef61100.name,
		code: unitRef61100.code,
		unit: unitRef61100,
		figures: figs61100_2026,
		kinds: kinds61100_2026,
	},
	{
		id: "unit-produktbudget-61200",
		parent: "group-6-1",
		kind: "unit",
		label: unitRef61200.name,
		code: unitRef61200.code,
		unit: unitRef61200,
		figures: figs61200_2026,
		kinds: kinds61200_2026,
	},
);
await writeFile(task2026Path, `${JSON.stringify(enrichTree(task2026), null, "\t")}\n`, "utf8");

// Update 2026 department lens similarly.
const dept2026Path = path.join(dstApiDir, `v1/budget/${ARS}/plans/2026/lenses/department.json`);
const dept2026 = JSON.parse(await readFile(dept2026Path, "utf8"));
dept2026.nodes = dept2026.nodes.filter((n) => n.id !== "unit-produktbudget-90001");
dept2026.nodes.push(
	{
		id: "unit-produktbudget-61100",
		parent: "root",
		kind: "unit",
		label: unitRef61100.name,
		code: unitRef61100.code,
		unit: unitRef61100,
		figures: figs61100_2026,
		kinds: kinds61100_2026,
	},
	{
		id: "unit-produktbudget-61200",
		parent: "root",
		kind: "unit",
		label: unitRef61200.name,
		code: unitRef61200.code,
		unit: unitRef61200,
		figures: figs61200_2026,
		kinds: kinds61200_2026,
	},
);
await writeFile(dept2026Path, `${JSON.stringify(enrichTree(dept2026), null, "\t")}\n`, "utf8");

// Remove obsolete 90001 unit file in 2026 and write 61100 + 61200 with detailed account lines.
const units2026Dir = path.join(dstApiDir, `v1/budget/${ARS}/plans/2026/units`);
await rm(path.join(units2026Dir, "produktbudget-90001.json"), { force: true });

const unit61100_2026 = {
	release: RELEASE,
	area: AREA,
	plan_year: 2026,
	document: plan2026.document,
	unit: unitRef61100,
	trails: {
		task: [
			{ id: "root", kind: "root", label: "Gesamthaushalt" },
			{ id: "area-6", kind: "area", label: "Zentrale Finanzleistungen" },
			{ id: "group-6-1", kind: "group", label: "Allgemeine Finanzwirtschaft" },
			{ id: "unit-produktbudget-61100", kind: "unit", label: unitRef61100.name },
		],
		department: [
			{ id: "root", kind: "root", label: "Gesamthaushalt" },
			{ id: "unit-produktbudget-61100", kind: "unit", label: unitRef61100.name },
		],
	},
	children: [],
	tables: [
		{
			statement: "result",
			part: 1,
			detailed: true,
			pages: [95, 96],
			check: "exact",
			columns: cols2026,
			lines: [
				{
					row: 1,
					item: null,
					breakdown: null,
					total: false,
					groups: ["40"],
					label: "Steuern und ähnliche Abgaben",
					page: 95,
					amounts: [11_500_000, 11_900_000, 12_300_000, 12_600_000],
				},
				// 9 tax accounts summing exactly to row 1 in every column (2024 actual, 2025 prev plan, 2026 plan, 2027 planning).
				{
					row: 1,
					item: "4011000",
					breakdown: true,
					total: false,
					groups: ["40"],
					label: "Grundsteuer A",
					page: 95,
					amounts: [340_000, 345_000, 350_000, 355_000],
				},
				{
					row: 1,
					item: "4012000",
					breakdown: true,
					total: false,
					groups: ["40"],
					label: "Grundsteuer B",
					page: 95,
					amounts: [2_200_000, 2_300_000, 2_400_000, 2_460_000],
				},
				{
					row: 1,
					item: "4013000",
					breakdown: true,
					total: false,
					groups: ["40"],
					label: "Gewerbesteuer",
					page: 95,
					amounts: [2_000_000, 2_050_000, 2_100_000, 2_150_000],
				},
				{
					row: 1,
					item: "4021000",
					breakdown: true,
					total: false,
					groups: ["40"],
					label: "Gemeindeanteil an der Einkommensteuer",
					page: 95,
					amounts: [5_200_000, 5_400_000, 5_600_000, 5_750_000],
				},
				{
					row: 1,
					item: "4022000",
					breakdown: true,
					total: false,
					groups: ["40"],
					label: "Gemeindeanteil an der Umsatzsteuer",
					page: 95,
					amounts: [850_000, 875_000, 900_000, 925_000],
				},
				{
					row: 1,
					item: "4031000",
					breakdown: true,
					total: false,
					groups: ["40"],
					label: "Vergnügungssteuer",
					page: 95,
					amounts: [130_000, 130_000, 130_000, 130_000],
				},
				{
					row: 1,
					item: "4032000",
					breakdown: true,
					total: false,
					groups: ["40"],
					label: "Hundesteuer",
					page: 95,
					amounts: [170_000, 175_000, 180_000, 180_000],
				},
				{
					row: 1,
					item: "4033000",
					breakdown: true,
					total: false,
					groups: ["40"],
					label: "Zweitwohnungssteuer",
					page: 95,
					amounts: [520_000, 535_000, 550_000, 560_000],
				},
				{
					row: 1,
					item: "4034000",
					breakdown: true,
					total: false,
					groups: ["40"],
					label: "Sonstige Gemeindesteuern",
					page: 95,
					amounts: [90_000, 90_000, 90_000, 90_000],
				},
				{
					row: 2,
					item: null,
					breakdown: null,
					total: false,
					groups: ["41"],
					label: "Zuwendungen und allgemeine Umlagen",
					page: 95,
					amounts: [4_400_000, 4_500_000, 4_700_000, 4_800_000],
				},
				{
					row: 2,
					item: "4111000",
					breakdown: true,
					total: false,
					groups: ["41"],
					label: "Schlüsselzuweisungen",
					page: 95,
					amounts: [3_550_000, 3_630_000, 3_800_000, 3_880_000],
				},
				{
					row: 2,
					item: "4112000",
					breakdown: true,
					total: false,
					groups: ["41"],
					label: "Bedarfszuweisungen",
					page: 95,
					amounts: [560_000, 580_000, 600_000, 610_000],
				},
				{
					row: 2,
					item: "4121000",
					breakdown: true,
					total: false,
					groups: ["41"],
					label: "Zuweisungen vom Land",
					page: 96,
					amounts: [290_000, 290_000, 300_000, 310_000],
				},
				{
					row: 10,
					item: null,
					breakdown: null,
					total: true,
					groups: [],
					label: "Summe der Erträge",
					page: 96,
					amounts: [15_900_000, 16_400_000, 17_000_000, 17_400_000],
				},
				{
					row: 15,
					item: null,
					breakdown: null,
					total: false,
					groups: ["53"],
					label: "Transferaufwendungen",
					page: 96,
					amounts: [2_550_000, 2_630_000, 2_710_000, 2_800_000],
				},
				{
					row: 15,
					item: "5371000",
					breakdown: true,
					total: false,
					groups: ["53"],
					label: "Gewerbesteuerumlage",
					page: 96,
					amounts: [380_000, 395_000, 410_000, 420_000],
				},
				{
					row: 15,
					item: "5372000",
					breakdown: true,
					total: false,
					groups: ["53"],
					label: "Kreisumlage",
					page: 96,
					amounts: [1_980_000, 2_040_000, 2_100_000, 2_170_000],
				},
				{
					row: 15,
					item: "5373000",
					breakdown: true,
					total: false,
					groups: ["53"],
					label: "Finanzausgleichsumlage",
					page: 96,
					amounts: [190_000, 195_000, 200_000, 210_000],
				},
				{
					row: 18,
					item: null,
					breakdown: null,
					total: true,
					groups: [],
					label: "Summe der Aufwendungen",
					page: 96,
					amounts: [2_550_000, 2_630_000, 2_710_000, 2_800_000],
				},
				{
					row: 26,
					item: null,
					breakdown: null,
					total: true,
					groups: [],
					label: "Ergebnis",
					page: 96,
					amounts: [13_350_000, 13_770_000, 14_290_000, 14_600_000],
				},
			],
		},
	],
};

const unit61200_2026 = {
	release: RELEASE,
	area: AREA,
	plan_year: 2026,
	document: plan2026.document,
	unit: unitRef61200,
	trails: {
		task: [
			{ id: "root", kind: "root", label: "Gesamthaushalt" },
			{ id: "area-6", kind: "area", label: "Zentrale Finanzleistungen" },
			{ id: "group-6-1", kind: "group", label: "Allgemeine Finanzwirtschaft" },
			{ id: "unit-produktbudget-61200", kind: "unit", label: unitRef61200.name },
		],
		department: [
			{ id: "root", kind: "root", label: "Gesamthaushalt" },
			{ id: "unit-produktbudget-61200", kind: "unit", label: unitRef61200.name },
		],
	},
	children: [],
	tables: [
		{
			statement: "result",
			part: 1,
			detailed: true,
			pages: [97],
			check: "exact",
			columns: cols2026,
			lines: [
				{
					row: 7,
					item: null,
					breakdown: null,
					total: false,
					groups: ["45"],
					label: "Sonstige ordentliche Erträge",
					page: 97,
					amounts: [100_000, 100_000, 100_000, 100_000],
				},
				{
					row: 10,
					item: null,
					breakdown: null,
					total: true,
					groups: [],
					label: "Summe der Erträge",
					page: 97,
					amounts: [100_000, 100_000, 100_000, 100_000],
				},
				{
					row: 13,
					item: null,
					breakdown: null,
					total: false,
					groups: ["52"],
					label: "Aufwendungen für Sach- und Dienstleistungen",
					page: 97,
					amounts: [150_000, 160_000, 170_000, 180_000],
				},
				{
					row: 16,
					item: null,
					breakdown: null,
					total: false,
					groups: ["54"],
					label: "Sonstige ordentliche Aufwendungen",
					page: 97,
					amounts: [100_000, 110_000, 120_000, 120_000],
				},
				{
					row: 18,
					item: null,
					breakdown: null,
					total: true,
					groups: [],
					label: "Summe der Aufwendungen",
					page: 97,
					amounts: [250_000, 270_000, 290_000, 300_000],
				},
				{
					row: 20,
					item: null,
					breakdown: null,
					total: false,
					groups: ["46"],
					label: "Finanzerträge",
					page: 97,
					amounts: [110_000, 120_000, 120_000, 120_000],
				},
				{
					row: 21,
					item: null,
					breakdown: null,
					total: false,
					groups: ["55"],
					label: "Zinsen und sonstige Finanzaufwendungen",
					page: 97,
					amounts: [190_000, 200_000, 200_000, 200_000],
				},
				{
					row: 21,
					item: "5517000",
					breakdown: true,
					total: false,
					groups: ["55"],
					label: "Zinsen an Kreditinstitute",
					page: 97,
					amounts: [172_000, 180_000, 180_000, 180_000],
				},
				{
					row: 21,
					item: "5511000",
					breakdown: true,
					total: false,
					groups: ["55"],
					label: "Sonstige Zinsaufwendungen",
					page: 97,
					amounts: [18_000, 20_000, 20_000, 20_000],
				},
				{
					row: 24,
					item: null,
					breakdown: null,
					total: false,
					groups: ["48"],
					label: "Erträge aus internen Leistungsbeziehungen",
					page: 97,
					amounts: [100_000, 100_000, 100_000, 100_000],
				},
				{
					row: 25,
					item: null,
					breakdown: null,
					total: false,
					groups: ["58"],
					label: "Aufwendungen aus internen Leistungsbeziehungen",
					page: 97,
					amounts: [20_000, 20_000, 20_000, 20_000],
				},
				{
					row: 26,
					item: null,
					breakdown: null,
					total: true,
					groups: [],
					label: "Ergebnis",
					page: 97,
					amounts: [-150_000, -170_000, -190_000, -200_000],
				},
			],
		},
	],
};

await writeFile(
	path.join(units2026Dir, "produktbudget-61100.json"),
	`${JSON.stringify(enrichUnit(unit61100_2026), null, "\t")}\n`,
	"utf8",
);
await writeFile(
	path.join(units2026Dir, "produktbudget-61200.json"),
	`${JSON.stringify(enrichUnit(unit61200_2026), null, "\t")}\n`,
	"utf8",
);

// --- Plan 2025: add root kinds and 6.1.1.00 / 6.1.2.00 with partial columns (null for 2023 actual!) ---
// Plan 2025 root figures:
//   2023 actual:        income 15_160_000, expenses 14_700_000, result 460_000
//   2024 previous_plan: income 15_700_000, expenses 15_300_000, result 400_000
//   2025 plan:          income 16_200_000, expenses 16_000_000, result 200_000
//   2026 planning:      income 16_700_000, expenses 16_550_000, result 150_000
// Currently area-2 holds 14_100_000..15_500_000 income & 8_950_000..10_050_000 expenses.
// Split area-2 (reduce unit-21101) so area-6 (6.1.1.00 + 6.1.2.00) holds the general finance figures
// while keeping root figures, plan 2025 totals, and budget.years unchanged!
const task2025Path = path.join(dstApiDir, `v1/budget/${ARS}/plans/2025/lenses/task.json`);
const dept2025Path = path.join(dstApiDir, `v1/budget/${ARS}/plans/2025/lenses/department.json`);
const task2025 = JSON.parse(await readFile(task2025Path, "utf8"));
const dept2025 = JSON.parse(await readFile(dept2025Path, "utf8"));

const root2025Kinds = [
	{
		row: 1,
		label: "Steuern und ähnliche Abgaben",
		sign: 1,
		feeds: 10,
		amounts: [9_100_000, 9_500_000, 9_800_000, 10_100_000],
	},
	{
		row: 2,
		label: "Zuwendungen und allgemeine Umlagen",
		sign: 1,
		feeds: 10,
		amounts: [4_200_000, 4_400_000, 4_600_000, 4_750_000],
	},
	{
		row: 4,
		label: "Öffentlich-rechtliche Leistungsentgelte",
		sign: 1,
		feeds: 10,
		amounts: [1_000_000, 1_000_000, 1_000_000, 1_050_000],
	},
	{
		row: 5,
		label: "Privatrechtliche Leistungsentgelte",
		sign: 1,
		feeds: 10,
		amounts: [460_000, 400_000, 400_000, 400_000],
	},
	{
		row: 6,
		label: "Kostenerstattungen und Kostenumlagen",
		sign: 1,
		feeds: 10,
		amounts: [300_000, 300_000, 300_000, 300_000],
	},
	{
		row: 7,
		label: "Sonstige ordentliche Erträge",
		sign: 1,
		feeds: 10,
		amounts: [100_000, 100_000, 100_000, 100_000],
	},
	{
		row: 11,
		label: "Personalaufwendungen",
		sign: -1,
		feeds: 18,
		amounts: [7_200_000, 7_500_000, 7_900_000, 8_200_000],
	},
	{
		row: 12,
		label: "Versorgungsaufwendungen",
		sign: -1,
		feeds: 18,
		amounts: [80_000, 85_000, 90_000, 95_000],
	},
	{
		row: 13,
		label: "Aufwendungen für Sach- und Dienstleistungen",
		sign: -1,
		feeds: 18,
		amounts: [4_100_000, 4_250_000, 4_400_000, 4_550_000],
	},
	{
		row: 14,
		label: "Bilanzielle Abschreibungen",
		sign: -1,
		feeds: 18,
		amounts: [900_000, 950_000, 1_000_000, 1_025_000],
	},
	{
		row: 15,
		label: "Transferaufwendungen",
		sign: -1,
		feeds: 18,
		amounts: [2_120_000, 2_215_000, 2_310_000, 2_380_000],
	},
	{
		row: 16,
		label: "Sonstige ordentliche Aufwendungen",
		sign: -1,
		feeds: 18,
		amounts: [300_000, 300_000, 300_000, 300_000],
	},
	{
		row: 20,
		label: "Finanzerträge",
		sign: 1,
		feeds: 22,
		amounts: [30_000, 35_000, 35_000, 35_000],
	},
	{
		row: 21,
		label: "Zinsen und sonstige Finanzaufwendungen",
		sign: -1,
		feeds: 22,
		amounts: [30_000, 35_000, 35_000, 35_000],
	},
];

// Shift 13_100_000..14_500_000 income & 2_000_000..2_200_000 expenses from area-2/group-2-1/unit-21101 into area-6.
const shift2025 = [
	{ income: 13_100_000, expenses: 2_000_000 },
	{ income: 13_600_000, expenses: 2_100_000 },
	{ income: 14_100_000, expenses: 2_200_000 },
	{ income: 14_500_000, expenses: 2_250_000 },
];

for (const tree of [task2025, dept2025]) {
	tree.nodes[0].kinds = root2025Kinds;
	for (const node of tree.nodes) {
		if (node.id === "area-2" || node.id === "group-2-1" || node.id === "unit-produktbudget-21101") {
			for (let i = 0; i < node.figures.length; i++) {
				node.figures[i].income -= shift2025[i].income;
				node.figures[i].expenses -= shift2025[i].expenses;
				node.figures[i].result = node.figures[i].income - node.figures[i].expenses;
			}
		}
	}
}

const figs61100_2025 = [
	{ fiscal_year: 2023, role: "actual", income: 13_000_000, expenses: 1_900_000, result: 11_100_000 },
	{ fiscal_year: 2024, role: "previous_plan", income: 13_500_000, expenses: 2_000_000, result: 11_500_000 },
	{ fiscal_year: 2025, role: "plan", income: 14_000_000, expenses: 2_100_000, result: 11_900_000 },
	{ fiscal_year: 2026, role: "planning", income: 14_400_000, expenses: 2_150_000, result: 12_250_000 },
];

const figs61200_2025 = [
	{ fiscal_year: 2023, role: "actual", income: 100_000, expenses: 100_000, result: 0 },
	{ fiscal_year: 2024, role: "previous_plan", income: 100_000, expenses: 100_000, result: 0 },
	{ fiscal_year: 2025, role: "plan", income: 100_000, expenses: 100_000, result: 0 },
	{ fiscal_year: 2026, role: "planning", income: 100_000, expenses: 100_000, result: 0 },
];

const figsArea6_2025 = figs61100_2025.map((f, i) => ({
	fiscal_year: f.fiscal_year,
	role: f.role,
	income: f.income + figs61200_2025[i].income,
	expenses: f.expenses + figs61200_2025[i].expenses,
	result: f.result + figs61200_2025[i].result,
}));

task2025.nodes.push(
	{
		id: "area-6",
		parent: "root",
		kind: "area",
		label: "Zentrale Finanzleistungen",
		code: "6",
		unit: null,
		figures: figsArea6_2025,
	},
	{
		id: "group-6-1",
		parent: "area-6",
		kind: "group",
		label: "Allgemeine Finanzwirtschaft",
		code: "6.1",
		unit: null,
		figures: figsArea6_2025,
	},
	{
		id: "unit-produktbudget-61100",
		parent: "group-6-1",
		kind: "unit",
		label: unitRef61100.name,
		code: unitRef61100.code,
		unit: unitRef61100,
		figures: figs61100_2025,
	},
	{
		id: "unit-produktbudget-61200",
		parent: "group-6-1",
		kind: "unit",
		label: unitRef61200.name,
		code: unitRef61200.code,
		unit: unitRef61200,
		figures: figs61200_2025,
	},
);

dept2025.nodes.push(
	{
		id: "unit-produktbudget-61100",
		parent: "root",
		kind: "unit",
		label: unitRef61100.name,
		code: unitRef61100.code,
		unit: unitRef61100,
		figures: figs61100_2025,
	},
	{
		id: "unit-produktbudget-61200",
		parent: "root",
		kind: "unit",
		label: unitRef61200.name,
		code: unitRef61200.code,
		unit: unitRef61200,
		figures: figs61200_2025,
	},
);

await writeFile(task2025Path, `${JSON.stringify(enrichTree(task2025), null, "\t")}\n`, "utf8");
await writeFile(dept2025Path, `${JSON.stringify(enrichTree(dept2025), null, "\t")}\n`, "utf8");

const units2025Dir = path.join(dstApiDir, `v1/budget/${ARS}/plans/2025/units`);
await mkdir(units2025Dir, { recursive: true });
const cols2025 = plan2025.columns;

// Plan 2025 unit 61100: accounts printed for 2024 previous_plan, 2025 plan, 2026 planning,
// and NULL for 2023 actual (exercises Requirement 4: partial columns, never fabricate 0 EUR!).
const unit61100_2025 = {
	release: RELEASE,
	area: AREA,
	plan_year: 2025,
	document: plan2025.document,
	unit: unitRef61100,
	trails: {
		task: [
			{ id: "root", kind: "root", label: "Gesamthaushalt" },
			{ id: "area-6", kind: "area", label: "Zentrale Finanzleistungen" },
			{ id: "group-6-1", kind: "group", label: "Allgemeine Finanzwirtschaft" },
			{ id: "unit-produktbudget-61100", kind: "unit", label: unitRef61100.name },
		],
		department: [
			{ id: "root", kind: "root", label: "Gesamthaushalt" },
			{ id: "unit-produktbudget-61100", kind: "unit", label: unitRef61100.name },
		],
	},
	children: [],
	tables: [
		{
			statement: "result",
			part: 1,
			detailed: true,
			pages: [88, 89],
			check: "exact",
			columns: cols2025,
			lines: [
				{
					row: 1,
					item: null,
					breakdown: null,
					total: false,
					groups: ["40"],
					label: "Steuern und ähnliche Abgaben",
					page: 88,
					amounts: [9_100_000, 9_500_000, 9_800_000, 10_100_000],
				},
				{
					row: 1,
					item: "4021000",
					breakdown: true,
					total: false,
					groups: ["40"],
					label: "Gemeindeanteil an der Einkommensteuer",
					page: 88,
					amounts: [null, 4_800_000, 5_000_000, 5_150_000],
				},
				{
					row: 1,
					item: "4012000",
					breakdown: true,
					total: false,
					groups: ["40"],
					label: "Grundsteuer B",
					page: 88,
					amounts: [null, 2_100_000, 2_150_000, 2_200_000],
				},
				{
					row: 1,
					item: "4013000",
					breakdown: true,
					total: false,
					groups: ["40"],
					label: "Gewerbesteuer",
					page: 88,
					amounts: [null, 1_800_000, 1_850_000, 1_900_000],
				},
				{
					row: 1,
					item: "4022000",
					breakdown: true,
					total: false,
					groups: ["40"],
					label: "Gemeindeanteil an der Umsatzsteuer",
					page: 88,
					amounts: [null, 800_000, 800_000, 850_000],
				},
				{
					row: 2,
					item: null,
					breakdown: null,
					total: false,
					groups: ["41"],
					label: "Zuwendungen und allgemeine Umlagen",
					page: 88,
					amounts: [3_900_000, 4_000_000, 4_200_000, 4_300_000],
				},
				{
					row: 2,
					item: "4111000",
					breakdown: true,
					total: false,
					groups: ["41"],
					label: "Schlüsselzuweisungen",
					page: 88,
					amounts: [null, 3_400_000, 3_600_000, 3_700_000],
				},
				{
					row: 2,
					item: "4112000",
					breakdown: true,
					total: false,
					groups: ["41"],
					label: "Bedarfszuweisungen",
					page: 88,
					amounts: [null, 600_000, 600_000, 600_000],
				},
				{
					row: 10,
					item: null,
					breakdown: null,
					total: true,
					groups: [],
					label: "Summe der Erträge",
					page: 88,
					amounts: [13_000_000, 13_500_000, 14_000_000, 14_400_000],
				},
				{
					row: 15,
					item: null,
					breakdown: null,
					total: false,
					groups: ["53"],
					label: "Transferaufwendungen",
					page: 89,
					amounts: [1_900_000, 2_000_000, 2_100_000, 2_150_000],
				},
				{
					row: 15,
					item: "5372000",
					breakdown: true,
					total: false,
					groups: ["53"],
					label: "Kreisumlage",
					page: 89,
					amounts: [null, 1_650_000, 1_730_000, 1_770_000],
				},
				{
					row: 15,
					item: "5371000",
					breakdown: true,
					total: false,
					groups: ["53"],
					label: "Gewerbesteuerumlage",
					page: 89,
					amounts: [null, 350_000, 370_000, 380_000],
				},
				{
					row: 18,
					item: null,
					breakdown: null,
					total: true,
					groups: [],
					label: "Summe der Aufwendungen",
					page: 89,
					amounts: [1_900_000, 2_000_000, 2_100_000, 2_150_000],
				},
				{
					row: 26,
					item: null,
					breakdown: null,
					total: true,
					groups: [],
					label: "Ergebnis",
					page: 89,
					amounts: [11_100_000, 11_500_000, 11_900_000, 12_250_000],
				},
			],
		},
	],
};

const unit61200_2025 = {
	release: RELEASE,
	area: AREA,
	plan_year: 2025,
	document: plan2025.document,
	unit: unitRef61200,
	trails: {
		task: [
			{ id: "root", kind: "root", label: "Gesamthaushalt" },
			{ id: "area-6", kind: "area", label: "Zentrale Finanzleistungen" },
			{ id: "group-6-1", kind: "group", label: "Allgemeine Finanzwirtschaft" },
			{ id: "unit-produktbudget-61200", kind: "unit", label: unitRef61200.name },
		],
		department: [
			{ id: "root", kind: "root", label: "Gesamthaushalt" },
			{ id: "unit-produktbudget-61200", kind: "unit", label: unitRef61200.name },
		],
	},
	children: [],
	tables: [
		{
			statement: "result",
			part: 1,
			detailed: true,
			pages: [90],
			check: "exact",
			columns: cols2025,
			lines: [
				{
					row: 7,
					item: null,
					breakdown: null,
					total: false,
					groups: ["45"],
					label: "Sonstige ordentliche Erträge",
					page: 90,
					amounts: [100_000, 100_000, 100_000, 100_000],
				},
				{
					row: 10,
					item: null,
					breakdown: null,
					total: true,
					groups: [],
					label: "Summe der Erträge",
					page: 90,
					amounts: [100_000, 100_000, 100_000, 100_000],
				},
				{
					row: 16,
					item: null,
					breakdown: null,
					total: false,
					groups: ["54"],
					label: "Sonstige ordentliche Aufwendungen",
					page: 90,
					amounts: [100_000, 100_000, 100_000, 100_000],
				},
				{
					row: 18,
					item: null,
					breakdown: null,
					total: true,
					groups: [],
					label: "Summe der Aufwendungen",
					page: 90,
					amounts: [100_000, 100_000, 100_000, 100_000],
				},
				{
					row: 20,
					item: null,
					breakdown: null,
					total: false,
					groups: ["46"],
					label: "Finanzerträge",
					page: 90,
					amounts: [30_000, 35_000, 35_000, 35_000],
				},
				{
					row: 21,
					item: null,
					breakdown: null,
					total: false,
					groups: ["55"],
					label: "Zinsen und sonstige Finanzaufwendungen",
					page: 90,
					amounts: [30_000, 35_000, 35_000, 35_000],
				},
				{
					row: 21,
					item: "5517000",
					breakdown: true,
					total: false,
					groups: ["55"],
					label: "Zinsen an Kreditinstitute",
					page: 90,
					amounts: [null, 35_000, 35_000, 35_000],
				},
				{
					row: 26,
					item: null,
					breakdown: null,
					total: true,
					groups: [],
					label: "Ergebnis",
					page: 90,
					amounts: [0, 0, 0, 0],
				},
			],
		},
	],
};

await writeFile(
	path.join(units2025Dir, "produktbudget-61100.json"),
	`${JSON.stringify(enrichUnit(unit61100_2025), null, "\t")}\n`,
	"utf8",
);
await writeFile(
	path.join(units2025Dir, "produktbudget-61200.json"),
	`${JSON.stringify(enrichUnit(unit61200_2025), null, "\t")}\n`,
	"utf8",
);
