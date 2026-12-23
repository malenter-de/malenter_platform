// Generate tests/fixture-accounts/api/ from tests/fixture/api/ by adding
// released annual accounts for 2024 (both accounts and plan 2026 actual column
// exist and differ by 45 EUR on expenses / 1,200 EUR on income / 2,355 EUR on
// result) and 2025 (accounts exist with no plan actual column), plus
// Document.held_back_tables on both plans (financial-only on plan 2026;
// result table for produktbudget-11202 on plan 2025).
//
// Usage:
//   node scripts/gen-fixture-accounts.mjs

import { cp, mkdir, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { computeFiscalYears } from "./gen-fixture-years.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const srcApiDir = path.join(pkgRoot, "tests/fixture/api");
const dstRoot = path.join(pkgRoot, "tests/fixture-accounts");
const dstApiDir = path.join(dstRoot, "api");

const ARS = "999990000000";
const AREA = { ars: ARS, name: "Musterstadt" };
const RELEASE = {
	label: "2026-12-18.1",
	released_at: "2026-12-18T10:00:00Z",
	licence: "CC-BY-4.0",
};

const SHA_PLAN_2026 = "0000000000000000000000000000000000000000000000000000000000000001";
const SHA_PLAN_2025 = "0000000000000000000000000000000000000000000000000000000000000002";
const SHA_ACCOUNTS_2024 = "0000000000000000000000000000000000000000000000000000000000000024";
const SHA_ACCOUNTS_2025 = "0000000000000000000000000000000000000000000000000000000000000025";

const DOC_PLAN_2026 = {
	plan_year: 2026,
	kind: "budget_plan",
	title: "Haushaltsplan 2026 der Stadt Musterstadt",
	official_url: "https://example.invalid/musterstadt/haushalt-2026.pdf",
	sha256: SHA_PLAN_2026,
	pages: 120,
	fetched_at: "2026-01-10T08:00:00Z",
	tables: 17,
	held_back: 1,
	held_back_tables: [
		{
			unit: {
				slug: "produktbudget-11203",
				level: "Produktbudget",
				key: "11203",
				name: "Wahlen und Statistik",
			},
			statement: "financial",
			part: 1,
			reason: "check incomplete (row 43 could not be checked)",
		},
	],
};

const DOC_PLAN_2025 = {
	plan_year: 2025,
	kind: "budget_plan",
	title: "Haushaltsplan 2025 der Stadt Musterstadt",
	official_url: "https://example.invalid/musterstadt/haushalt-2025.pdf",
	sha256: SHA_PLAN_2025,
	pages: 112,
	fetched_at: "2025-01-12T08:00:00Z",
	tables: 6,
	held_back: 1,
	held_back_tables: [
		{
			unit: {
				slug: "produktbudget-11202",
				level: "Produktbudget",
				key: "11202",
				name: "Meldewesen",
			},
			statement: "result",
			part: 1,
			reason: "sum mismatch in partial result plan",
		},
	],
};

const DOC_ACCOUNTS_2025 = {
	plan_year: 2025,
	kind: "annual_accounts",
	title: "Jahresabschluss 2025 der Stadt Musterstadt",
	official_url: "https://example.invalid/musterstadt/jahresabschluss-2025.pdf",
	sha256: SHA_ACCOUNTS_2025,
	pages: 18,
	fetched_at: "2026-06-15T09:00:00Z",
	tables: 2,
	held_back: 0,
	held_back_tables: [],
};

const DOC_ACCOUNTS_2024 = {
	plan_year: 2024,
	kind: "annual_accounts",
	title: "Jahresabschluss 2024 der Stadt Musterstadt",
	official_url: "https://example.invalid/musterstadt/jahresabschluss-2024.pdf",
	sha256: SHA_ACCOUNTS_2024,
	pages: 16,
	fetched_at: "2025-06-18T09:00:00Z",
	tables: 2,
	held_back: 0,
	held_back_tables: [],
};

const ACCOUNTS_2024 = {
	release: RELEASE,
	area: AREA,
	fiscal_year: 2024,
	document: DOC_ACCOUNTS_2024,
	columns: [
		{ column: 1, kind: "result", role: "actual", fiscal_year: 2023 },
		{ column: 2, kind: "plan", role: "updated_plan", fiscal_year: 2024 },
		{ column: 3, kind: "result", role: "actual", fiscal_year: 2024 },
		{ column: 4, kind: "carryover", role: "carryover", fiscal_year: 2025 },
	],
	result: [
		{
			row: 1,
			label: "Steuern und ähnliche Abgaben",
			sign: 1,
			feeds: 10,
			amounts: [9_100_000, 9_500_000, 11_501_200, null],
			items: [
				{
					item: "4021000",
					label: "Gemeindeanteil Einkommenssteuer",
					page: 10,
					amounts: [5_100_000, 5_300_000, 6_401_200, 0],
				},
				{
					item: "4012000",
					label: "Grundsteuer B",
					page: 10,
					amounts: [2_200_000, 2_300_000, 2_600_000, 0],
				},
				{
					item: "4013000",
					label: "Gewerbesteuer",
					page: 10,
					amounts: [1_800_000, 1_900_000, 2_500_000, 0],
				},
			],
		},
		{
			row: 2,
			label: "Zuwendungen und allgemeine Umlagen",
			sign: 1,
			feeds: 10,
			amounts: [4_200_000, 4_400_000, 5_590_000, null],
			items: [],
		},
		{
			row: 4,
			label: "Öffentlich-rechtliche Leistungsentgelte",
			sign: 1,
			feeds: 10,
			amounts: [1_000_000, 1_000_000, 1_080_000, null],
			items: [],
		},
		{
			row: 5,
			label: "Privatrechtliche Leistungsentgelte",
			sign: 1,
			feeds: 10,
			amounts: [460_000, 400_000, 430_000, null],
			items: [],
		},
		{
			row: 6,
			label: "Kostenerstattungen und Kostenumlagen",
			sign: 1,
			feeds: 10,
			amounts: [300_000, 300_000, 300_000, null],
			items: [],
		},
		{
			row: 7,
			label: "Sonstige ordentliche Erträge",
			sign: 1,
			feeds: 10,
			amounts: [100_000, 100_000, 100_000, null],
			items: [],
		},
		{
			row: 8,
			label: "Aktivierte Eigenleistungen",
			sign: 1,
			feeds: 10,
			amounts: [0, 0, 0, null],
			items: [],
		},
		{
			row: 11,
			label: "Personalaufwendungen",
			sign: -1,
			feeds: 17,
			amounts: [7_200_000, 7_500_000, 9_120_045, null],
			items: [],
		},
		{
			row: 12,
			label: "Versorgungsaufwendungen",
			sign: -1,
			feeds: 17,
			amounts: [80_000, 85_000, 90_000, null],
			items: [],
		},
		{
			row: 13,
			label: "Aufwendungen für Sach- und Dienstleistungen",
			sign: -1,
			feeds: 17,
			amounts: [4_100_000, 4_250_000, 5_040_000, 12_000],
			items: [],
		},
		{
			row: 14,
			label: "Bilanzielle Abschreibungen",
			sign: -1,
			feeds: 17,
			amounts: [900_000, 950_000, 1_120_000, null],
			items: [],
		},
		{
			row: 15,
			label: "Transferaufwendungen",
			sign: -1,
			feeds: 17,
			amounts: [2_120_000, 2_215_000, 2_700_000, null],
			items: [],
		},
		{
			row: 16,
			label: "Sonstige ordentliche Aufwendungen",
			sign: -1,
			feeds: 17,
			amounts: [300_000, 300_000, 330_000, null],
			items: [],
		},
		{
			row: 19,
			label: "Finanzerträge",
			sign: 1,
			feeds: 21,
			amounts: [30_000, 35_000, 42_000, null],
			items: [],
		},
		{
			row: 20,
			label: "Zinsen und sonstige Finanzaufwendungen",
			sign: -1,
			feeds: 21,
			amounts: [30_000, 35_000, 40_800, null],
			items: [],
		},
	],
	financial: [
		{
			row: 1,
			label: "Steuern und ähnliche Abgaben",
			sign: 1,
			feeds: 9,
			amounts: [9_100_000, 9_500_000, 11_500_000, null],
			items: [],
		},
		{
			row: 10,
			label: "Personalauszahlungen",
			sign: -1,
			feeds: 16,
			amounts: [7_200_000, 7_500_000, 9_100_000, null],
			items: [],
		},
	],
	checks: {
		previous_year: null,
		plan_comparisons: [
			{
				plan_year: 2026,
				plan_sha256: SHA_PLAN_2026,
				income_diff_eur: -1200,
				expenses_diff_eur: -45,
				result_diff_eur: -2355,
			},
		],
	},
};

const ACCOUNTS_2025 = {
	release: RELEASE,
	area: AREA,
	fiscal_year: 2025,
	document: DOC_ACCOUNTS_2025,
	columns: [
		{ column: 1, kind: "result", role: "actual", fiscal_year: 2024 },
		{ column: 2, kind: "plan", role: "updated_plan", fiscal_year: 2025 },
		{ column: 3, kind: "result", role: "actual", fiscal_year: 2025 },
		{ column: 4, kind: "carryover", role: "carryover", fiscal_year: 2026 },
	],
	result: [
		{
			row: 1,
			label: "Steuern und ähnliche Abgaben",
			sign: 1,
			feeds: 10,
			amounts: [11_501_200, 9_800_000, 10_200_000, null],
			items: [
				{
					item: "4021000",
					label: "Gemeindeanteil Einkommenssteuer",
					page: 11,
					amounts: [6_401_200, 5_400_000, 5_600_000, 0],
				},
				{
					item: "4012000",
					label: "Grundsteuer B",
					page: 11,
					amounts: [2_600_000, 2_300_000, 2_400_000, 0],
				},
				{
					item: "4013000",
					label: "Gewerbesteuer",
					page: 11,
					amounts: [2_500_000, 2_100_000, 2_200_000, 0],
				},
			],
		},
		{
			row: 2,
			label: "Zuwendungen und allgemeine Umlagen",
			sign: 1,
			feeds: 10,
			amounts: [5_590_000, 4_600_000, 4_950_000, null],
			items: [],
		},
		{
			row: 4,
			label: "Öffentlich-rechtliche Leistungsentgelte",
			sign: 1,
			feeds: 10,
			amounts: [1_080_000, 1_100_000, 1_120_000, null],
			items: [],
		},
		{
			row: 5,
			label: "Privatrechtliche Leistungsentgelte",
			sign: 1,
			feeds: 10,
			amounts: [430_000, 440_000, 420_000, null],
			items: [],
		},
		{
			row: 6,
			label: "Kostenerstattungen und Kostenumlagen",
			sign: 1,
			feeds: 10,
			amounts: [300_000, 310_000, 310_000, null],
			items: [],
		},
		{
			row: 7,
			label: "Sonstige ordentliche Erträge",
			sign: 1,
			feeds: 10,
			amounts: [100_000, 100_000, 100_000, null],
			items: [],
		},
		{
			row: 11,
			label: "Personalaufwendungen",
			sign: -1,
			feeds: 17,
			amounts: [9_120_045, 7_900_000, 8_600_000, null],
			items: [],
		},
		{
			row: 12,
			label: "Versorgungsaufwendungen",
			sign: -1,
			feeds: 17,
			amounts: [90_000, 100_000, 110_000, null],
			items: [],
		},
		{
			row: 13,
			label: "Aufwendungen für Sach- und Dienstleistungen",
			sign: -1,
			feeds: 17,
			amounts: [5_040_000, 4_600_000, 4_900_000, 18_500],
			items: [],
		},
		{
			row: 14,
			label: "Bilanzielle Abschreibungen",
			sign: -1,
			feeds: 17,
			amounts: [1_120_000, 1_050_000, 1_080_000, null],
			items: [],
		},
		{
			row: 15,
			label: "Transferaufwendungen",
			sign: -1,
			feeds: 17,
			amounts: [2_700_000, 2_300_000, 2_450_000, null],
			items: [],
		},
		{
			row: 16,
			label: "Sonstige ordentliche Aufwendungen",
			sign: -1,
			feeds: 17,
			amounts: [330_000, 300_000, 310_000, null],
			items: [],
		},
		{
			row: 19,
			label: "Finanzerträge",
			sign: 1,
			feeds: 21,
			amounts: [42_000, 35_000, 35_000, null],
			items: [],
		},
		{
			row: 20,
			label: "Zinsen und sonstige Finanzaufwendungen",
			sign: -1,
			feeds: 21,
			amounts: [40_800, 45_000, 45_000, null],
			items: [],
		},
	],
	financial: [
		{
			row: 1,
			label: "Steuern und ähnliche Abgaben",
			sign: 1,
			feeds: 9,
			amounts: [11_500_000, 9_800_000, 10_200_000, null],
			items: [],
		},
		{
			row: 10,
			label: "Personalauszahlungen",
			sign: -1,
			feeds: 16,
			amounts: [9_100_000, 7_900_000, 8_600_000, null],
			items: [],
		},
	],
	checks: {
		previous_year: {
			prior_year: 2024,
			prior_sha256: SHA_ACCOUNTS_2024,
			matches: true,
			income_diff_cents: 0,
			expenses_diff_cents: 0,
			result_diff_cents: 0,
		},
		plan_comparisons: [],
	},
};

const ACCOUNTS_SUMMARIES = new Map([
	[
		2024,
		{
			sha256: SHA_ACCOUNTS_2024,
			totals: {
				fiscal_year: 2024,
				role: "actual",
				income: 19_001_200,
				expenses: 18_400_045,
				result: 602_355,
			},
			updated_plan: {
				fiscal_year: 2024,
				role: "plan",
				income: 15_700_000,
				expenses: 15_300_000,
				result: 400_000,
			},
			financial: {
				fiscal_year: 2024,
				role: "actual",
				operating_in: 18_950_000,
				operating_out: 17_200_000,
				operating: 1_750_000,
				investing_in: 400_000,
				investing_out: 1_500_000,
				investing: -1_100_000,
				balance: 650_000,
				borrowing: 0,
				repayment: 250_000,
			},
		},
	],
	[
		2025,
		{
			sha256: SHA_ACCOUNTS_2025,
			totals: {
				fiscal_year: 2025,
				role: "actual",
				income: 17_100_000,
				expenses: 17_450_000,
				result: -360_000,
			},
			updated_plan: {
				fiscal_year: 2025,
				role: "plan",
				income: 16_350_000,
				expenses: 16_250_000,
				result: 90_000,
			},
			financial: {
				fiscal_year: 2025,
				role: "actual",
				operating_in: 17_050_000,
				operating_out: 16_400_000,
				operating: 650_000,
				investing_in: 300_000,
				investing_out: 1_200_000,
				investing: -900_000,
				balance: -250_000,
				borrowing: 500_000,
				repayment: 250_000,
			},
		},
	],
]);

async function collectJsonFiles(dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const out = [];
	for (const entry of entries) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			out.push(...(await collectJsonFiles(full)));
		} else if (entry.isFile() && entry.name.endsWith(".json")) {
			out.push(full);
		}
	}
	return out.sort();
}

function patchReleaseAndDocument(obj) {
	if (obj && typeof obj === "object") {
		if ("release" in obj && obj.release && typeof obj.release === "object") {
			obj.release = RELEASE;
		}
		if ("document" in obj && obj.document && typeof obj.document === "object") {
			if (obj.document.plan_year === 2026) obj.document = DOC_PLAN_2026;
			else if (obj.document.plan_year === 2025) obj.document = DOC_PLAN_2025;
		}
	}
}

await rm(dstRoot, { recursive: true, force: true });
await cp(srcApiDir, dstApiDir, { recursive: true });

// Update release metadata and plan documents across all copied JSON files.
for (const filePath of await collectJsonFiles(dstApiDir)) {
	const data = JSON.parse(await readFile(filePath, "utf8"));
	patchReleaseAndDocument(data);
	if (Array.isArray(data.plans)) {
		for (const plan of data.plans) {
			patchReleaseAndDocument(plan);
		}
	}
	await writeFile(filePath, `${JSON.stringify(data, null, "\t")}\n`, "utf8");
}

// Recompute Budget.years with accounts summaries.
const budgetPath = path.join(dstApiDir, `v1/budget/${ARS}.json`);
const budget = JSON.parse(await readFile(budgetPath, "utf8"));
budget.years = computeFiscalYears(budget.plans, ACCOUNTS_SUMMARIES);
await writeFile(budgetPath, `${JSON.stringify(budget, null, "\t")}\n`, "utf8");

// Write documents.json with both plans and both annual accounts documents.
const docsPath = path.join(dstApiDir, `v1/budget/${ARS}/documents.json`);
await writeFile(
	docsPath,
	`${JSON.stringify(
		{
			release: RELEASE,
			area: AREA,
			documents: [DOC_PLAN_2026, DOC_ACCOUNTS_2025, DOC_PLAN_2025, DOC_ACCOUNTS_2024],
		},
		null,
		"\t",
	)}\n`,
	"utf8",
);

const ACCOUNTS_RESULT_META = {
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
	19: {
		block: "financial",
		total: false,
		plain_de: "Zinserträge",
		plain_en: "Interest received",
		slug_de: "zinsertraege",
		slug_en: "interest-received",
	},
	20: {
		block: "financial",
		total: false,
		plain_de: "Zinsen",
		plain_en: "Interest paid",
		slug_de: "zinsen",
		slug_en: "interest-paid",
	},
};

const ACCOUNTS_FINANCIAL_META = {
	1: {
		block: "operating_in",
		total: false,
		plain_de: "Steuern",
		plain_en: "Taxes",
		slug_de: "steuern",
		slug_en: "taxes",
	},
	10: {
		block: "operating_out",
		total: false,
		plain_de: "Personal",
		plain_en: "Staff",
		slug_de: "personal",
		slug_en: "staff",
	},
};

function enrichAccountsPayload(payload) {
	return {
		...payload,
		result: payload.result.map((entry) => ({ ...entry, ...ACCOUNTS_RESULT_META[entry.row] })),
		financial: payload.financial.map((entry) => ({ ...entry, ...ACCOUNTS_FINANCIAL_META[entry.row] })),
	};
}

// Write getAccounts answers.
const accountsDir = path.join(dstApiDir, `v1/budget/${ARS}/accounts`);
await mkdir(accountsDir, { recursive: true });
await writeFile(
	path.join(accountsDir, "2024.json"),
	`${JSON.stringify(enrichAccountsPayload(ACCOUNTS_2024), null, "\t")}\n`,
	"utf8",
);
await writeFile(
	path.join(accountsDir, "2025.json"),
	`${JSON.stringify(enrichAccountsPayload(ACCOUNTS_2025), null, "\t")}\n`,
	"utf8",
);

// Write manifest.json beside api/.
await writeFile(
	path.join(dstRoot, "manifest.json"),
	`${JSON.stringify(
		{
			dataset: "haushalt",
			release: RELEASE.label,
			files: [
				{ path: "LICENSE.txt", bytes: 100, sha256: "a".repeat(64) },
				{ path: "amounts.csv", bytes: 2048, sha256: "b".repeat(64) },
				{ path: "documents.csv", bytes: 512, sha256: "c".repeat(64) },
				{ path: "units.csv", bytes: 1024, sha256: "d".repeat(64) },
			],
		},
		null,
		"\t",
	)}\n`,
	"utf8",
);
