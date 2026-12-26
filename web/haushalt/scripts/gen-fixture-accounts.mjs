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
import { enrichAccountsPayload, enrichApiDir, enrichUnitDetail } from "../tests/helpers/row-meta.mjs";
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
const SHA_PLAN_2026_SUPP1 = "0000000000000000000000000000000000000000000000000000000000000003";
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

const DOC_PLAN_2026_SUPP1 = {
	plan_year: 2026,
	kind: "supplementary_budget",
	supplement: 1,
	source_date: "2026-07-15",
	title: "1. Nachtragshaushalt 2026 der Stadt Musterstadt",
	official_url: "https://example.invalid/musterstadt/nachtrag-1-2026.pdf",
	sha256: SHA_PLAN_2026_SUPP1,
	pages: 28,
	fetched_at: "2026-07-20T08:00:00Z",
	tables: 4,
	held_back: 0,
	held_back_tables: [],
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
			amounts: [0, 9_500_000, 11_501_200, null],
			items: [
				{
					item: "4021000",
					label: "Gemeindeanteil Einkommenssteuer",
					page: 10,
					amounts: [0, 5_300_000, 6_401_200, 0],
				},
				{
					item: "4012000",
					label: "Grundsteuer B",
					page: 10,
					amounts: [0, 2_300_000, 2_600_000, 0],
				},
				{
					item: "4013000",
					label: "Gewerbesteuer",
					page: 10,
					amounts: [0, 1_900_000, 2_500_000, 0],
				},
			],
		},
		{
			row: 2,
			label: "Zuwendungen und allgemeine Umlagen",
			sign: 1,
			feeds: 10,
			amounts: [0, 4_400_000, 5_590_000, null],
			items: [],
		},
		{
			row: 4,
			label: "Öffentlich-rechtliche Leistungsentgelte",
			sign: 1,
			feeds: 10,
			amounts: [0, 1_000_000, 1_080_000, null],
			items: [],
		},
		{
			row: 5,
			label: "Privatrechtliche Leistungsentgelte",
			sign: 1,
			feeds: 10,
			amounts: [0, 400_000, 430_000, null],
			items: [],
		},
		{
			row: 6,
			label: "Kostenerstattungen und Kostenumlagen",
			sign: 1,
			feeds: 10,
			amounts: [0, 300_000, 300_000, null],
			items: [],
		},
		{
			row: 7,
			label: "Sonstige ordentliche Erträge",
			sign: 1,
			feeds: 10,
			amounts: [0, 100_000, 100_000, null],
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
			amounts: [0, 7_500_000, 9_120_045, null],
			items: [],
		},
		{
			row: 12,
			label: "Versorgungsaufwendungen",
			sign: -1,
			feeds: 17,
			amounts: [0, 85_000, 90_000, null],
			items: [],
		},
		{
			row: 13,
			label: "Aufwendungen für Sach- und Dienstleistungen",
			sign: -1,
			feeds: 17,
			amounts: [0, 4_250_000, 5_040_000, 12_000],
			items: [],
		},
		{
			row: 14,
			label: "Bilanzielle Abschreibungen",
			sign: -1,
			feeds: 17,
			amounts: [0, 950_000, 1_120_000, null],
			items: [],
		},
		{
			row: 15,
			label: "Transferaufwendungen",
			sign: -1,
			feeds: 17,
			amounts: [0, 2_215_000, 2_700_000, null],
			items: [],
		},
		{
			row: 16,
			label: "Sonstige ordentliche Aufwendungen",
			sign: -1,
			feeds: 17,
			amounts: [0, 300_000, 330_000, null],
			items: [],
		},
		{
			row: 19,
			label: "Finanzerträge",
			sign: 1,
			feeds: 21,
			amounts: [0, 35_000, 42_000, null],
			items: [],
		},
		{
			row: 20,
			label: "Zinsen und sonstige Finanzaufwendungen",
			sign: -1,
			feeds: 21,
			amounts: [0, 35_000, 40_800, null],
			items: [],
		},
	],
	financial: [
		{
			row: 1,
			label: "Steuern und ähnliche Abgaben",
			sign: 1,
			feeds: 9,
			amounts: [0, 9_500_000, 11_500_000, null],
			items: [],
		},
		{
			row: 2,
			label: "Zuwendungen und allgemeine Umlagen",
			sign: 1,
			feeds: 9,
			amounts: [0, 6_100_000, 7_450_000, null],
			items: [],
		},
		{
			row: 10,
			label: "Personalauszahlungen",
			sign: -1,
			feeds: 16,
			amounts: [0, 7_500_000, 9_100_000, null],
			items: [],
		},
		{
			row: 12,
			label: "Auszahlungen für Sach- und Dienstleistungen",
			sign: -1,
			feeds: 16,
			amounts: [0, 7_400_000, 8_100_000, null],
			items: [],
		},
		{
			row: 18,
			label: "Einzahlungen aus Zuwendungen für Investitionsmaßnahmen",
			sign: 1,
			feeds: 26,
			amounts: [0, 350_000, 400_000, null],
			items: [],
		},
		{
			row: 28,
			label: "Auszahlungen für Baumaßnahmen",
			sign: -1,
			feeds: 34,
			amounts: [0, 1_100_000, 1_200_000, 85_000],
			items: [
				{
					item: "7851000",
					label: "Hochbaumaßnahmen",
					page: 14,
					amounts: [0, 1_100_000, 1_200_000, 85_000],
				},
			],
		},
		{
			row: 29,
			label: "Auszahlungen für den Erwerb von beweglichem Anlagevermögen",
			sign: -1,
			feeds: 34,
			amounts: [0, 300_000, 300_000, 0],
			items: [],
		},
		{
			row: 40,
			label: "Auszahlungen für die Tilgung von Krediten für Investitionen",
			sign: -1,
			feeds: 43,
			amounts: [0, 250_000, 250_000, null],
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
	cash_check: {
		status: "ok",
		rolls_forward: true,
		opening_unpopulated: false,
		columns: [
			{
				column: 1,
				fiscal_year: 2023,
				role: "actual",
				opening_eur: 0,
				closing_eur: 0,
				comparable: true,
				basis: "in_force",
				rolls_forward_from_prev: null,
			},
			{
				column: 3,
				fiscal_year: 2024,
				role: "actual",
				opening_eur: 1_800_000,
				closing_eur: 2_200_000,
				comparable: true,
				basis: "in_force",
				rolls_forward_from_prev: null,
			},
		],
		breaks: [],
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
			items: [
				{
					item: "5211000",
					label: "Unterhaltung der Grundstücke und baulichen Anlagen",
					page: 12,
					amounts: [3_040_000, 2_800_000, 3_000_000, 12_500],
				},
				{
					item: "5241000",
					label: "Bewirtschaftung der Grundstücke",
					page: 12,
					amounts: [2_000_000, 1_800_000, 1_900_000, 6_000],
				},
			],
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
			row: 2,
			label: "Zuwendungen und allgemeine Umlagen",
			sign: 1,
			feeds: 9,
			amounts: [7_450_000, 6_500_000, 6_850_000, null],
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
		{
			row: 12,
			label: "Auszahlungen für Sach- und Dienstleistungen",
			sign: -1,
			feeds: 16,
			amounts: [8_100_000, 7_500_000, 7_800_000, 18_500],
			items: [],
		},
		{
			row: 18,
			label: "Einzahlungen aus Zuwendungen für Investitionsmaßnahmen",
			sign: 1,
			feeds: 26,
			amounts: [400_000, 280_000, 300_000, null],
			items: [],
		},
		{
			row: 28,
			label: "Auszahlungen für Baumaßnahmen",
			sign: -1,
			feeds: 34,
			amounts: [1_200_000, 950_000, 950_000, 62_000],
			items: [
				{
					item: "7851000",
					label: "Hochbaumaßnahmen",
					page: 16,
					amounts: [1_200_000, 950_000, 950_000, 62_000],
				},
			],
		},
		{
			row: 29,
			label: "Auszahlungen für den Erwerb von beweglichem Anlagevermögen",
			sign: -1,
			feeds: 34,
			amounts: [300_000, 250_000, 250_000, 0],
			items: [],
		},
		{
			row: 37,
			label: "Einzahlungen aus der Aufnahme von Krediten für Investitionen",
			sign: 1,
			feeds: 43,
			amounts: [0, 500_000, 500_000, null],
			items: [],
		},
		{
			row: 40,
			label: "Auszahlungen für die Tilgung von Krediten für Investitionen",
			sign: -1,
			feeds: 43,
			amounts: [250_000, 250_000, 250_000, null],
			items: [],
		},
	],
	checks: {
		previous_year: {
			prior_year: 2024,
			prior_sha256: SHA_ACCOUNTS_2024,
			matches: false,
			income_diff_cents: 0,
			expenses_diff_cents: 100,
			result_diff_cents: -100,
		},
		plan_comparisons: [],
	},
	cash_check: {
		status: "ok",
		rolls_forward: true,
		opening_unpopulated: false,
		columns: [
			{
				column: 1,
				fiscal_year: 2024,
				role: "actual",
				opening_eur: 1_800_000,
				closing_eur: 2_200_000,
				comparable: true,
				basis: "in_force",
				rolls_forward_from_prev: null,
			},
			{
				column: 3,
				fiscal_year: 2025,
				role: "actual",
				opening_eur: 2_200_000,
				closing_eur: 2_200_000,
				comparable: true,
				basis: "in_force",
				rolls_forward_from_prev: true,
			},
		],
		breaks: [],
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

// Plan-level cash_check fixtures:
// - Plan 2026 (with 1st supplement): partial_original_basis (2026 in_force +2.65M, 2027 original_plan -350k with break)
// - Plan 2025: not_comparable (unpopulated opening cash = 0 beside non-zero closing balances)
const PLAN_2026_CASH_CHECK = {
	status: "partial_original_basis",
	rolls_forward: false,
	opening_unpopulated: false,
	columns: [
		{
			column: 1,
			fiscal_year: 2024,
			role: "actual",
			opening_eur: 1_800_000,
			closing_eur: 2_350_000,
			comparable: true,
			basis: "in_force",
			rolls_forward_from_prev: null,
		},
		{
			column: 2,
			fiscal_year: 2025,
			role: "previous_plan",
			opening_eur: 2_350_000,
			closing_eur: 2_600_000,
			comparable: true,
			basis: "in_force",
			rolls_forward_from_prev: true,
		},
		{
			column: 3,
			fiscal_year: 2026,
			role: "plan",
			opening_eur: 2_200_000,
			closing_eur: 2_650_000,
			comparable: true,
			basis: "in_force",
			rolls_forward_from_prev: false,
		},
		{
			column: 4,
			fiscal_year: 2027,
			role: "planning",
			opening_eur: -400_000,
			closing_eur: -350_000,
			comparable: true,
			basis: "original_plan",
			rolls_forward_from_prev: false,
		},
	],
	breaks: [
		{
			from_year: 2025,
			to_year: 2026,
			prev_closing_eur: 2_600_000,
			next_opening_eur: 2_200_000,
			diff_eur: -400_000,
			kind: "pre_supplement_opening_update",
		},
		{
			from_year: 2026,
			to_year: 2027,
			prev_closing_eur: 2_650_000,
			next_opening_eur: -400_000,
			diff_eur: -3_050_000,
			kind: "post_supplement_original_basis",
		},
	],
};

const PLAN_2025_CASH_CHECK = {
	status: "not_comparable",
	rolls_forward: false,
	opening_unpopulated: true,
	columns: [
		{
			column: 1,
			fiscal_year: 2023,
			role: "actual",
			opening_eur: 0,
			closing_eur: 460_000,
			comparable: false,
			basis: "unpopulated",
			rolls_forward_from_prev: null,
		},
		{
			column: 2,
			fiscal_year: 2024,
			role: "previous_plan",
			opening_eur: 0,
			closing_eur: 400_000,
			comparable: false,
			basis: "unpopulated",
			rolls_forward_from_prev: false,
		},
		{
			column: 3,
			fiscal_year: 2025,
			role: "plan",
			opening_eur: 0,
			closing_eur: -450_000,
			comparable: false,
			basis: "unpopulated",
			rolls_forward_from_prev: false,
		},
		{
			column: 4,
			fiscal_year: 2026,
			role: "planning",
			opening_eur: 0,
			closing_eur: -900_000,
			comparable: false,
			basis: "unpopulated",
			rolls_forward_from_prev: false,
		},
	],
	breaks: [
		{
			from_year: 2025,
			to_year: 2026,
			prev_closing_eur: -450_000,
			next_opening_eur: 0,
			diff_eur: 450_000,
			kind: "unpopulated_opening",
		},
	],
};

function buildGesamthaushaltUnit(planYear, doc, planObj, rootNode, cashCheck) {
	const unitRef = {
		slug: "gesamthaushalt",
		level: "Gesamthaushalt",
		key: null,
		code: null,
		name: "Gesamthaushalt",
		is_whole_budget: true,
	};
	const cols = planObj.columns.map((c) => ({
		column: c.column,
		kind: c.kind,
		role: c.role,
		fiscal_year: c.fiscal_year,
		figure_kind: c.figure_kind,
	}));
	const finCols = cols.map((c) => {
		const ccCol = cashCheck.columns.find((cc) => cc.fiscal_year === c.fiscal_year && cc.role === c.role);
		return ccCol ? { ...c, basis: ccCol.basis } : c;
	});
	const resTotals = planObj.totals;
	const incAmts = resTotals.map((t) => t.income);
	const expAmts = resTotals.map((t) => t.expenses);
	const resAmts = resTotals.map((t) => t.result);
	// Plan 2026 prints non-zero row 24 (repeating row 22) beside row 23 = 0;
	// Plan 2025 prints rows 23 and 24 both 0 in all columns (testing empty-row folding).
	const closingAfterReserve = planYear === 2026 ? resAmts : resAmts.map(() => 0);

	const resultLines = [
		{
			row: 1,
			item: null,
			breakdown: null,
			total: false,
			groups: ["40"],
			label: "Steuern und ähnliche Abgaben",
			page: 7,
			amounts: incAmts.map((v) => Math.round(v * 0.6)),
		},
		{
			row: 2,
			item: null,
			breakdown: null,
			total: false,
			groups: ["41"],
			label: "Zuwendungen und allgemeine Umlagen",
			page: 7,
			amounts: incAmts.map((v) => v - Math.round(v * 0.6)),
		},
		{
			row: 10,
			item: null,
			breakdown: null,
			total: true,
			groups: [],
			label: "Erträge",
			page: 7,
			amounts: incAmts,
		},
		{
			row: 11,
			item: null,
			breakdown: null,
			total: false,
			groups: ["50"],
			label: "Personalaufwendungen",
			page: 7,
			amounts: expAmts.map((v) => Math.round(v * 0.5)),
		},
		{
			row: 13,
			item: null,
			breakdown: null,
			total: false,
			groups: ["52"],
			label: "Aufwendungen für Sach- und Dienstleistungen",
			page: 7,
			amounts: expAmts.map((v) => v - Math.round(v * 0.5)),
		},
		{
			row: 17,
			item: null,
			breakdown: null,
			total: true,
			groups: [],
			label: "Aufwendungen",
			page: 7,
			amounts: expAmts,
		},
		{
			row: 18,
			item: null,
			breakdown: null,
			total: true,
			groups: [],
			label: "Ergebnis der laufenden Verwaltungstätigkeit",
			page: 7,
			amounts: resAmts,
		},
		{
			row: 22,
			item: null,
			breakdown: null,
			total: true,
			groups: [],
			label: "Jahresergebnis",
			page: 7,
			amounts: resAmts,
		},
		{
			row: 23,
			item: null,
			breakdown: null,
			total: false,
			groups: ["49"],
			label: "Inanspruchnahme der Ausgleichsrücklage",
			page: 7,
			amounts: resAmts.map(() => 0),
		},
		{
			row: 24,
			item: null,
			breakdown: null,
			total: true,
			groups: [],
			label: "Jahresergebnis unter Inanspruchnahme der Ausgleichsrücklage",
			page: 7,
			amounts: closingAfterReserve,
		},
	];

	const rootFin = rootNode.financial ?? [];
	const finForCol = (col) => rootFin.find((f) => f.fiscal_year === col.fiscal_year && f.role === col.role) ?? null;
	const opInAmts = cols.map((c, i) => finForCol(c)?.operating_in ?? incAmts[i]);
	const opOutAmts = cols.map((c, i) => finForCol(c)?.operating_out ?? expAmts[i]);
	const opBalAmts = cols.map((c, i) => finForCol(c)?.operating ?? opInAmts[i] - opOutAmts[i]);
	const invInAmts = cols.map((c) => finForCol(c)?.investing_in ?? 0);
	const invOutAmts = cols.map((c) => finForCol(c)?.investing_out ?? 0);
	const invBalAmts = cols.map((c, i) => finForCol(c)?.investing ?? invInAmts[i] - invOutAmts[i]);
	const balAmts = cols.map((c, i) => finForCol(c)?.balance ?? opBalAmts[i] + invBalAmts[i]);
	const borAmts = cols.map((c) => finForCol(c)?.borrowing ?? 0);
	const repAmts = cols.map((c) => finForCol(c)?.repayment ?? 0);
	const finBalAmts = cols.map((_, i) => borAmts[i] - repAmts[i]);
	const openAmts = cols.map((c) => {
		const ccCol = cashCheck.columns.find((cc) => cc.fiscal_year === c.fiscal_year && cc.role === c.role);
		return ccCol?.opening_eur ?? 0;
	});
	const closeAmts = cols.map((c) => {
		const ccCol = cashCheck.columns.find((cc) => cc.fiscal_year === c.fiscal_year && cc.role === c.role);
		return ccCol?.closing_eur ?? balAmts[cols.indexOf(c)] + finBalAmts[cols.indexOf(c)];
	});
	const changeAmts = cols.map((_, i) => closeAmts[i] - openAmts[i]);

	const financialLines = [
		{
			row: 1,
			item: null,
			breakdown: null,
			total: false,
			groups: ["60"],
			label: "Steuern und ähnliche Abgaben",
			page: 9,
			amounts: opInAmts.map((v) => Math.round(v * 0.6)),
		},
		{
			row: 2,
			item: null,
			breakdown: null,
			total: false,
			groups: ["61"],
			label: "Zuwendungen und allgemeine Umlagen",
			page: 9,
			amounts: opInAmts.map((v) => v - Math.round(v * 0.6)),
		},
		{
			row: 9,
			item: null,
			breakdown: null,
			total: true,
			groups: [],
			label: "Einzahlungen aus laufender Verwaltungstätigkeit",
			page: 9,
			amounts: opInAmts,
		},
		{
			row: 10,
			item: null,
			breakdown: null,
			total: false,
			groups: ["70"],
			label: "Personalauszahlungen",
			page: 9,
			amounts: opOutAmts.map((v) => Math.round(v * 0.5)),
		},
		{
			row: 12,
			item: null,
			breakdown: null,
			total: false,
			groups: ["72"],
			label: "Auszahlungen für Sach- und Dienstleistungen",
			page: 9,
			amounts: opOutAmts.map((v) => v - Math.round(v * 0.5)),
		},
		{
			row: 16,
			item: null,
			breakdown: null,
			total: true,
			groups: [],
			label: "Auszahlungen aus laufender Verwaltungstätigkeit",
			page: 9,
			amounts: opOutAmts,
		},
		{
			row: 17,
			item: null,
			breakdown: null,
			total: true,
			groups: [],
			label: "Saldo aus laufender Verwaltungstätigkeit",
			page: 9,
			amounts: opBalAmts,
		},
		{
			row: 18,
			item: null,
			breakdown: null,
			total: false,
			groups: ["681"],
			label: "Einzahlungen aus Zuwendungen für Investitionsmaßnahmen",
			page: 9,
			amounts: invInAmts,
		},
		{
			row: 26,
			item: null,
			breakdown: null,
			total: true,
			groups: [],
			label: "Einzahlungen aus Investitionstätigkeit",
			page: 9,
			amounts: invInAmts,
		},
		{
			row: 28,
			item: null,
			breakdown: null,
			total: false,
			groups: ["785"],
			label: "Auszahlungen für Baumaßnahmen",
			page: 9,
			amounts: invOutAmts,
		},
		{
			row: 34,
			item: null,
			breakdown: null,
			total: true,
			groups: [],
			label: "Auszahlungen aus Investitionstätigkeit",
			page: 9,
			amounts: invOutAmts,
		},
		{
			row: 35,
			item: null,
			breakdown: null,
			total: true,
			groups: [],
			label: "Saldo aus Investitionstätigkeit",
			page: 9,
			amounts: invBalAmts,
		},
		{
			row: 36,
			item: null,
			breakdown: null,
			total: true,
			groups: [],
			label: "Finanzmittelüberschuss / -fehlbetrag",
			page: 10,
			amounts: balAmts,
		},
		{
			row: 37,
			item: null,
			breakdown: null,
			total: false,
			groups: ["692"],
			label: "Einzahlungen aus der Aufnahme von Krediten für Investitionen",
			page: 10,
			amounts: borAmts,
		},
		{
			row: 40,
			item: null,
			breakdown: null,
			total: false,
			groups: ["792"],
			label: "Auszahlungen für die Tilgung von Krediten für Investitionen",
			page: 10,
			amounts: repAmts,
		},
		{
			row: 43,
			item: null,
			breakdown: null,
			total: true,
			groups: [],
			label: "Saldo aus Finanzierungstätigkeit",
			page: 10,
			amounts: finBalAmts,
		},
		{
			row: 44,
			item: null,
			breakdown: null,
			total: true,
			groups: [],
			label: "Änderung des Finanzmittelbestandes zum Ende des Haushaltsjahres",
			page: 10,
			amounts: changeAmts,
		},
		{
			row: 45,
			item: null,
			breakdown: null,
			total: false,
			groups: [],
			label: "Anfangsbestand an Finanzmitteln",
			page: 10,
			amounts: openAmts,
		},
		{
			row: 46,
			item: null,
			breakdown: null,
			total: false,
			groups: [],
			label: "Auszahlungen aus sonstigen haushaltsunwirksamen Vorgängen",
			page: 10,
			amounts: cols.map(() => 0),
		},
		{
			row: 47,
			item: null,
			breakdown: null,
			total: false,
			groups: [],
			label: "Einzahlungen aus sonstigen haushaltsunwirksamen Vorgängen",
			page: 10,
			amounts: cols.map(() => 0),
		},
		{
			row: 48,
			item: null,
			breakdown: null,
			total: true,
			groups: [],
			label: "Endbestand an Finanzmitteln",
			page: 10,
			amounts: closeAmts,
		},
	];

	const detail = {
		release: RELEASE,
		area: AREA,
		plan_year: planYear,
		document: doc,
		...(planObj.supplements ? { supplements: planObj.supplements } : {}),
		unit: unitRef,
		trails: {
			task: [
				{ id: "root", kind: "root", label: AREA.name },
				{ id: "unit-gesamthaushalt", kind: "unit", label: "Gesamthaushalt" },
			],
			department: [
				{ id: "root", kind: "root", label: AREA.name },
				{ id: "unit-gesamthaushalt", kind: "unit", label: "Gesamthaushalt" },
			],
		},
		children: [],
		tables: [
			{
				statement: "result",
				part: 1,
				detailed: false,
				pages: [7],
				check: "exact",
				columns: cols,
				lines: resultLines,
			},
			{
				statement: "financial",
				part: 1,
				detailed: false,
				pages: [9, 10],
				check: "exact",
				columns: finCols,
				lines: financialLines,
				cash_check: cashCheck,
			},
		],
	};
	return enrichUnitDetail(detail);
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

// Attach cash_check and whole-budget `gesamthaushalt` unit tables to plans 2026 and 2025.
const planCashChecks = new Map([
	[2026, PLAN_2026_CASH_CHECK],
	[2025, PLAN_2025_CASH_CHECK],
]);
const planDocsByYear = new Map([
	[2026, DOC_PLAN_2026],
	[2025, DOC_PLAN_2025],
]);
for (const [py, cashCheck] of planCashChecks) {
	const planPath = path.join(dstApiDir, `v1/budget/${ARS}/plans/${py}.json`);
	const planObj = JSON.parse(await readFile(planPath, "utf8"));
	planObj.cash_check = cashCheck;
	await writeFile(planPath, `${JSON.stringify(planObj, null, "\t")}\n`, "utf8");

	const taskLensPath = path.join(dstApiDir, `v1/budget/${ARS}/plans/${py}/lenses/task.json`);
	const taskLens = JSON.parse(await readFile(taskLensPath, "utf8"));
	const rootNode = taskLens.nodes.find((n) => n.kind === "root");

	const deptLensPath = path.join(dstApiDir, `v1/budget/${ARS}/plans/${py}/lenses/department.json`);
	const deptLens = JSON.parse(await readFile(deptLensPath, "utf8"));
	const deptRoot = deptLens.nodes.find((n) => n.kind === "root");
	const directDeptChildren = deptLens.nodes.filter((n) => n.parent === "root" && n.id !== "unit-gesamthaushalt");
	const ghUnitDetail = buildGesamthaushaltUnit(py, planDocsByYear.get(py), planObj, rootNode, cashCheck);
	ghUnitDetail.children = directDeptChildren.filter((n) => n.unit).map((n) => n.unit);
	await writeFile(
		path.join(dstApiDir, `v1/budget/${ARS}/plans/${py}/units/gesamthaushalt.json`),
		`${JSON.stringify(ghUnitDetail, null, "\t")}\n`,
		"utf8",
	);

	// Insert `unit-gesamthaushalt` as the whole-budget unit directly under `root` in department lens
	// (matching fixture `unit-<slug>` IDs and production `haushalt.answers._build_department_nodes`).
	const ghNode = {
		id: "unit-gesamthaushalt",
		parent: "root",
		kind: "unit",
		label: "Gesamthaushalt",
		code: null,
		unit: ghUnitDetail.unit,
		is_whole_budget: true,
		figures: deptRoot.figures,
		...(deptRoot.financial ? { financial: deptRoot.financial } : {}),
		...(deptRoot.kinds ? { kinds: deptRoot.kinds } : {}),
		...(deptRoot.financial_kinds ? { financial_kinds: deptRoot.financial_kinds } : {}),
	};
	for (const node of deptLens.nodes) {
		if (node.parent === "root") node.parent = "unit-gesamthaushalt";
	}
	const rootIdx = deptLens.nodes.findIndex((n) => n.kind === "root");
	deptLens.nodes.splice(rootIdx + 1, 0, ghNode);
	await writeFile(deptLensPath, `${JSON.stringify(deptLens, null, "\t")}\n`, "utf8");

	// Mirror in original/lenses/department.json when present (supplemented plan 2026).
	const origDeptPath = path.join(dstApiDir, `v1/budget/${ARS}/plans/${py}/original/lenses/department.json`);
	try {
		const origDept = JSON.parse(await readFile(origDeptPath, "utf8"));
		const origRoot = origDept.nodes.find((n) => n.kind === "root");
		if (origRoot && !origDept.nodes.some((n) => n.id === "unit-gesamthaushalt")) {
			const origGhNode = {
				id: "unit-gesamthaushalt",
				parent: "root",
				kind: "unit",
				label: "Gesamthaushalt",
				code: null,
				unit: ghUnitDetail.unit,
				is_whole_budget: true,
				figures: origRoot.figures,
				...(origRoot.financial ? { financial: origRoot.financial } : {}),
				...(origRoot.kinds ? { kinds: origRoot.kinds } : {}),
				...(origRoot.financial_kinds ? { financial_kinds: origRoot.financial_kinds } : {}),
			};
			for (const node of origDept.nodes) {
				if (node.parent === "root") node.parent = "unit-gesamthaushalt";
			}
			const origRootIdx = origDept.nodes.findIndex((n) => n.kind === "root");
			origDept.nodes.splice(origRootIdx + 1, 0, origGhNode);
			await writeFile(origDeptPath, `${JSON.stringify(origDept, null, "\t")}\n`, "utf8");
		}
	} catch {
		// No original/lenses/department.json for unsupplemented plans.
	}
}

// Recompute Budget.years with accounts summaries and attach plan cash_check.
const budgetPath = path.join(dstApiDir, `v1/budget/${ARS}.json`);
const budget = JSON.parse(await readFile(budgetPath, "utf8"));
for (const plan of budget.plans) {
	const cc = planCashChecks.get(plan.plan_year);
	if (cc) plan.cash_check = cc;
}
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
			documents: [DOC_PLAN_2026, DOC_PLAN_2026_SUPP1, DOC_ACCOUNTS_2025, DOC_PLAN_2025, DOC_ACCOUNTS_2024],
		},
		null,
		"\t",
	)}\n`,
	"utf8",
);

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

// Copy sibling instance.toml from tests/fixture/ when present so enrichApiDir reads state="SH" cleanly.
try {
	await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(dstRoot, "instance.toml"));
} catch {
	// Isolated temp runs (e.g. fixture.test.mjs) may omit instance.toml and pass --state via row-meta.mjs.
}

// Annotate state chart-of-accounts fields and generate getIncome answers via the backend helper.
await enrichApiDir(dstApiDir);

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
