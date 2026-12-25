// End-to-end unit, built-site, and live Chromium CDP tests for hh-income-web:
// - Requirements 1–8: annual-accounts income & expense kind drill-downs,
//   at-a-glance overview previews, plain-first / official-second kind names
//   with zero ring-label ellipses from 320 px up, state chart-of-accounts
//   non-cash/internal-charge markings & label expansions, unnamed 2020 accounts,
//   Doppik/Kameralistik glossary entries & 2019 switchover note, a11y/print/CSV,
//   and whole-budget figure agreement between overview and kind pages across every year.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { copy } from "../src/copy/index.ts";
import { expenseKindRoute, incomeKindRoute } from "../src/i18n/routes.ts";
import {
	formatApiAccountLabel,
	formatApiCashEffectDominance,
	resolveApiCashEffectNote,
} from "../src/lib/accounts-chart.ts";
import { formatTopAccountsPreview, prepareExpenseKindItemsCourse } from "../src/lib/accounts-items.ts";
import { indexLensTree } from "../src/lib/budget.ts";
import {
	buildIncomeOverviewPreviews,
	prepareAccountsIncomeKindView,
	prepareIncomeKindExplorer,
	prepareIncomeKindItemsCourse,
	prepareIncomeOverviewExplorer,
} from "../src/lib/income.ts";
import { parseInstanceAccounting } from "../src/lib/instance-config.ts";
import { prepareTopicItemsCourse } from "../src/lib/topics.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";
import {
	enrichAccountsPayload,
	enrichApiDir,
	enrichUnitDetail,
	OVERALL_RESULT_META,
	PARTIAL_RESULT_META,
} from "./helpers/row-meta.mjs";
import { buildSyntheticTopicsList } from "./helpers/topics.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(__dirname, "..");
const taxesApiRoot = path.join(pkgRoot, "tests/fixture-taxes/api");

function accountsToIncomeView(accounts) {
	const actualIdx = accounts.columns.findIndex((c) => c.fiscal_year === accounts.fiscal_year && c.role === "actual");
	const planIdx = accounts.columns.findIndex(
		(c) => c.fiscal_year === accounts.fiscal_year && c.role === "updated_plan",
	);
	const kinds = accounts.result
		.filter((r) => r.block === "ordinary_income")
		.map((r) => {
			const rowActual = actualIdx !== -1 ? (r.amounts[actualIdx] ?? null) : null;
			const rowPlan = planIdx !== -1 ? (r.amounts[planIdx] ?? null) : null;
			const items = (r.items ?? []).map((it) => {
				const actual = actualIdx !== -1 ? (it.amounts[actualIdx] ?? null) : null;
				const updatedPlan = planIdx !== -1 ? (it.amounts[planIdx] ?? null) : null;
				return {
					unit_slug: null,
					unit_code: null,
					unit_name: null,
					row: r.row,
					item: it.item,
					label: it.label,
					display_label: it.display_label ?? null,
					label_truncated: Boolean(it.label_truncated),
					cash_effect: it.cash_effect ?? null,
					cash_effect_code: it.cash_effect_code ?? null,
					chart_source: it.chart_source ?? null,
					amount_eur: actual ?? 0,
					updated_plan_eur: updatedPlan,
					diff_eur: actual !== null && updatedPlan !== null ? actual - updatedPlan : null,
					page: it.page,
					is_row_fallback: false,
				};
			});
			const netted = (r.netted_items ?? []).map((it) => ({
				item: it.item,
				label: it.label,
				display_label: it.display_label ?? null,
				label_truncated: Boolean(it.label_truncated),
				cash_effect: it.cash_effect ?? null,
				cash_effect_code: it.cash_effect_code ?? null,
				chart_source: it.chart_source ?? null,
				amount_eur: it.amount_eur,
				merged_items: [...it.merged_items],
			}));
			const accountsSum = r.items_actual_sum_eur ?? null;
			const gap = rowActual !== null && accountsSum !== null ? rowActual - accountsSum : null;
			const positiveNettedSum = netted.filter((n) => n.amount_eur > 0).reduce((s, n) => s + n.amount_eur, 0);
			return {
				row: r.row,
				block: r.block,
				label: r.label,
				plain_de: r.plain_de,
				plain_en: r.plain_en,
				slug_de: r.slug_de,
				slug_en: r.slug_en,
				amount_eur: rowActual,
				plan_amount_eur: null,
				updated_plan_row_eur: rowPlan,
				updated_plan_accounts_sum_eur: r.items_updated_plan_sum_eur ?? null,
				has_drilldown: items.length > 0,
				breakdown_source: "accounts",
				positive_netted_sum_eur: positiveNettedSum,
				accounts: items,
				netted_accounts: netted,
				other_units: [],
				unallocated_amount_eur: null,
				cash_effect_dominance: r.cash_effect_dominance ?? null,
				check: {
					status: gap === 0 ? "exact" : gap !== null ? "rounding" : "unverified",
					accounts_sum_eur: accountsSum,
					printed_row_eur: rowActual,
					gap_eur: gap,
					unreported_count: 0,
				},
				sources: [],
				tax_overview_source: null,
				dropped_original_accounts: [],
				all_dropped_original_accounts: [],
				dropped_supplement_number: null,
			};
		});
	const total = kinds.reduce((s, k) => s + (k.amount_eur ?? 0), 0);
	const posKindsSum = kinds.filter((k) => (k.amount_eur ?? 0) > 0).reduce((s, k) => s + (k.amount_eur ?? 0), 0);
	return {
		source_basis: "accounts",
		source_plan_year: null,
		source_role: "actual",
		printed_total_eur: total,
		total_reported_eur: total,
		positive_kinds_sum_eur: posKindsSum,
		kinds,
		levies: null,
	};
}
const popApiRoot = path.join(pkgRoot, "tests/fixture/population/api");

function parseExactEuro(text) {
	const cleaned = text.replaceAll("\u2212", "-").replace(/[^0-9-]/g, "");
	return cleaned === "" ? null : Number.parseInt(cleaned, 10);
}

function routeToFile(distDir, route) {
	const rel = route.replace(/^\/+/, "");
	return path.join(distDir, rel, "index.html");
}

function extractRingCentreExact(html) {
	const m = html.match(/<span\b[^>]*class="rc-amt[^"]*"[^>]*title="([^"]+)"/i);
	return m ? parseExactEuro(m[1]) : null;
}

test("state chart-of-accounts table marks group titles as unchecked against the PDF, drops statutory section numbers, and expands only unambiguous abbreviations", async () => {
	// docs/research/sources-2026-12.md names the PDF file, though the PDF itself is not in the repository.
	const researchSources = await readFile(path.resolve(pkgRoot, "../../docs/research/sources-2026-12.md"), "utf8");
	assert.ok(
		researchSources.includes("02_Kontenrahmen_2023_S-H.pdf"),
		"docs/research/sources-2026-12.md must name 02_Kontenrahmen_2023_S-H.pdf",
	);

	// API-driven chart-of-accounts presentation helpers (the chart table itself lives in haushaltsrecht.account_chart).
	assert.match(
		resolveApiCashEffectNote("internal_rent_income", "de").note ?? "",
		/Miete der Verwaltung an sich selbst/,
	);
	assert.ok(resolveApiCashEffectNote("internal_rent_expense", "en").note);
	for (const code of [
		"release_special_grants",
		"release_special_contributions",
		"release_special_other",
		"write_up_assets",
		"release_provisions",
		"release_allowances",
		"alloc_pension_provisions",
		"asset_value_adjustment",
		"depreciation",
	]) {
		assert.ok(resolveApiCashEffectNote(code, "de").note, `cash_effect_code ${code} must carry DE note`);
		assert.ok(resolveApiCashEffectNote(code, "en").note, `cash_effect_code ${code} must carry EN note`);
	}
	assert.equal(resolveApiCashEffectNote(null, "de").note, null);

	const truncated = formatApiAccountLabel(
		{
			item: "4482000",
			label: "Erträge aus Kostenerstattungen u. Kostenumlagen vo",
			display_label: "Erträge aus Kostenerstattungen u. Kostenumlagen vo…",
			label_truncated: true,
		},
		"de",
	);
	assert.equal(truncated.isTruncatedInPlan, true);
	assert.equal(truncated.label, "Erträge aus Kostenerstattungen u. Kostenumlagen vo…");

	const expanded = formatApiAccountLabel(
		{
			item: "4485000",
			label: "Erstattung Verb. Unternehmen (KV)",
			display_label: "Erstattung verbundener Unternehmen (KV)",
			label_truncated: false,
		},
		"de",
	);
	assert.equal(expanded.wasExpanded, true);
	assert.equal(expanded.label, "Erstattung verbundener Unternehmen (KV)");

	// Empty 2020 labels -> plain fallback, never empty string.
	const emptyDe = formatApiAccountLabel({ item: "4162001", label: "", display_label: null }, "de");
	assert.equal(emptyDe.isUnnamed, true);
	assert.equal(emptyDe.label, "Konto 4162001 (im Plan ohne Namen)");
	const emptyEn = formatApiAccountLabel({ item: "4162001", label: "", display_label: null }, "en");
	assert.equal(emptyEn.isUnnamed, true);
	assert.equal(emptyEn.label, "Account 4162001 (unnamed in plan)");
	assert.equal(emptyEn.labelLang, undefined);

	// Dominance formatter renders localized copy strictly from the API CashEffectDominance object.
	const internalDom = formatApiCashEffectDominance(
		{
			kind: "internal",
			internal_amount_eur: 820_000,
			non_cash_amount_eur: 0,
			total_affected_amount_eur: 820_000,
			is_all_non_cash: false,
			reason_codes: [],
		},
		"income",
		"de",
	);
	assert.equal(internalDom?.kind, "internal");
	assert.match(internalDom?.line ?? "", /interne Verrechnung/);

	const nonCashDom = formatApiCashEffectDominance(
		{
			kind: "non_cash",
			internal_amount_eur: 0,
			non_cash_amount_eur: 600_000,
			total_affected_amount_eur: 600_000,
			is_all_non_cash: false,
			reason_codes: ["release_provisions", "write_up_assets"],
		},
		"income",
		"de",
	);
	assert.equal(nonCashDom?.kind, "non_cash");
	assert.match(nonCashDom?.line ?? "", /ohne Geldfluss/);
	assert.doesNotMatch(nonCashDom?.line ?? "", /Sonderposten/i, "must not name Sonderposten when none occur");

	// Non-cash dominance line names only the account categories actually present in the kind (e.g. 4711000 own work, 57* depreciation).
	const ownWorkVerdict = {
		kind: "non_cash",
		internal_amount_eur: 0,
		non_cash_amount_eur: 30_000,
		total_affected_amount_eur: 30_000,
		is_all_non_cash: true,
		reason_codes: ["capitalised_own_work"],
	};
	const ownWorkDe = formatApiCashEffectDominance(ownWorkVerdict, "income", "de");
	assert.equal(ownWorkDe?.kind, "non_cash");
	assert.match(ownWorkDe?.line ?? "", /aktivierte Eigenleistungen/i);
	assert.doesNotMatch(
		ownWorkDe?.line ?? "",
		/Rückstellungen|Sonderposten|Zuschreibungen/i,
		"4711000-only kind must not mention Rückstellungen, Sonderposten, or Zuschreibungen",
	);
	const ownWorkEn = formatApiCashEffectDominance(ownWorkVerdict, "income", "en");
	assert.match(ownWorkEn?.line ?? "", /capitalised own work/i);
	assert.doesNotMatch(ownWorkEn?.line ?? "", /provisions|special items|write-ups/i);

	const depDe = formatApiCashEffectDominance(
		{
			kind: "non_cash",
			internal_amount_eur: 0,
			non_cash_amount_eur: 1_200_000,
			total_affected_amount_eur: 1_200_000,
			is_all_non_cash: true,
			reason_codes: ["depreciation"],
		},
		"expenses",
		"de",
	);
	assert.match(depDe?.line ?? "", /Abschreibungen/i);
	assert.doesNotMatch(depDe?.line ?? "", /Rückstellungen/i, "depreciation-only kind must not mention Rückstellungen");

	assert.equal(formatApiCashEffectDominance(null, "income", "de"), null);

	// Req 7: [accounting] parser + neutral glossary entries.
	const parsed = parseInstanceAccounting(`
root_levels = ["Gesamtbudget"]

[area]
ars = "999990000000"
[accounting]
doppik_since = "2019-01-01"
source_de = "Haushaltsplan 2020, Vorbericht"
source_en = "2020 budget plan, preliminary report"
`);
	assert.deepEqual(parsed, {
		doppikSince: "2019-01-01",
		doppikSinceYear: 2019,
		sourceDe: "Haushaltsplan 2020, Vorbericht",
		sourceEn: "2020 budget plan, preliminary report",
	});
	assert.equal(parseInstanceAccounting('root_levels = ["Gesamtbudget"]\n[area]\nars = "999990000000"\n'), null);

	for (const locale of ["de", "en"]) {
		const terms = copy[locale].pages.glossary.terms;
		const doppik = terms.find((e) => e.id === "doppik");
		const kam = terms.find((e) => e.id === "kameralistik");
		assert.ok(doppik && kam, `${locale}: doppik and kameralistik must exist in glossary`);
		assert.doesNotMatch(`${doppik.definition} ${kam.definition}`, /\bbesser|better|überlegen|superior\b/i);
	}
});

test("cent-rounding never claims exact addition, states rounding once, and names the differing column(s)", () => {
	const makeAccounts = (rowActual, rowPlan, items) =>
		enrichAccountsPayload({
			release: { label: "r", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
			area: { ars: "999990000000", name: "Musterstadt" },
			fiscal_year: 2025,
			document: {
				plan_year: 2025,
				kind: "annual_accounts",
				title: "JA 2025",
				official_url: "https://example.invalid/ja2025.pdf",
				sha256: "a".repeat(64),
				pages: 20,
				tables: 2,
				held_back: 0,
				fetched_at: "2026-01-01T00:00:00Z",
			},
			columns: [
				{ column: 2, kind: "plan", role: "updated_plan", fiscal_year: 2025 },
				{ column: 3, kind: "result", role: "actual", fiscal_year: 2025 },
			],
			result: [
				{
					row: 4,
					label: "Öffentlich-rechtliche Leistungsentgelte",
					sign: 1,
					feeds: 10,
					amounts: [rowPlan, rowActual],
					items,
					netted_items: items.map((it) => ({
						item: it.item,
						label: it.label,
						display_label: null,
						label_truncated: false,
						cash_effect: it.cash_effect ?? null,
						cash_effect_code: it.cash_effect_code ?? null,
						chart_source: null,
						amount_eur: it.amounts[1],
						merged_items: [it.item],
					})),
					cash_effect_dominance: null,
					items_actual_sum_eur: items.reduce((s, it) => s + it.amounts[1], 0),
					items_updated_plan_sum_eur: items.reduce((s, it) => s + it.amounts[0], 0),
				},
			],
			financial: [],
			checks: { previous_year: null, plan_comparisons: [] },
		});

	// Case 1: actual differs by +2 EUR, updated plan is exact -> never claim exact addition, name Ergebnis 2025 / Result 2025.
	const accActualDiff = makeAccounts(1_000, 900, [
		{ item: "4321000", label: "Benutzungsgebühren", page: 12, amounts: [500, 600] },
		{ item: "4361000", label: "Zweckgebundene Abgaben", page: 12, amounts: [400, 398] },
	]);
	const incActualDiff = accountsToIncomeView(accActualDiff);
	for (const locale of ["de", "en"]) {
		const view = prepareAccountsIncomeKindView({
			incomeView: incActualDiff,
			kind: incActualDiff.kinds[0],
			fiscalYear: 2025,
			locale,
		});
		const exp = view.explorer;
		const tbl = view.accountsTableModel;
		assert.doesNotMatch(
			exp.sumSummaryDetail,
			/ergeben zusammen diesen Betrag|add up to this total/i,
			`(${locale}): must not claim exact addition when actual items differ by 2 EUR`,
		);
		assert.doesNotMatch(
			exp.sumSummaryDetail,
			/gerundet|rundung|rounded|rounding/i,
			`(${locale}): explorer summary must not repeat rounding when table carries rounding note`,
		);
		assert.doesNotMatch(
			tbl.caption,
			/gerundet|rundung|rounded|rounding/i,
			`(${locale}): table caption must not repeat rounding`,
		);
		assert.ok(tbl.roundingNote, `(${locale}): table must carry single rounding note`);
		assert.match(
			tbl.roundingNote,
			locale === "de" ? /Ergebnis 2025/ : /Result 2025/,
			`(${locale}): rounding note must name actual column`,
		);
		assert.doesNotMatch(
			tbl.roundingNote,
			locale === "de" ? /Fortgeschr\. Plan 2025/ : /Updated plan 2025/,
			`(${locale}): rounding note must not blame exact updated-plan column`,
		);
	}

	// Case 2: actual is exact (0 EUR diff), updated plan differs by 1 EUR -> name updated-plan column, not actual.
	const accPlanDiff = makeAccounts(1_000, 900, [
		{ item: "4321000", label: "Benutzungsgebühren", page: 12, amounts: [500, 600] },
		{ item: "4361000", label: "Zweckgebundene Abgaben", page: 12, amounts: [399, 400] },
	]);
	const incPlanDiff = accountsToIncomeView(accPlanDiff);
	const tblPlanDe = prepareAccountsIncomeKindView({
		incomeView: incPlanDiff,
		kind: incPlanDiff.kinds[0],
		fiscalYear: 2025,
		locale: "de",
	}).accountsTableModel;
	assert.match(
		tblPlanDe.roundingNote ?? "",
		/Fortgeschr\. Plan 2025/,
		"plan-only diff must name Fortgeschr. Plan 2025",
	);

	// Case 3: both columns differ -> name both columns explicitly (never bare "2 € / 1 €").
	const accBothDiff = makeAccounts(1_000, 900, [
		{ item: "4321000", label: "Benutzungsgebühren", page: 12, amounts: [500, 600] },
		{ item: "4361000", label: "Zweckgebundene Abgaben", page: 12, amounts: [399, 398] },
	]);
	const incBothDiff = accountsToIncomeView(accBothDiff);
	const tblBothDe = prepareAccountsIncomeKindView({
		incomeView: incBothDiff,
		kind: incBothDiff.kinds[0],
		fiscalYear: 2025,
		locale: "de",
	}).accountsTableModel;
	assert.match(tblBothDe.roundingNote ?? "", /Ergebnis 2025/, "both-diff note must name Ergebnis 2025");
	assert.match(
		tblBothDe.roundingNote ?? "",
		/Fortgeschr\. Plan 2025/,
		"both-diff note must name Fortgeschr. Plan 2025",
	);
	assert.doesNotMatch(tblBothDe.roundingNote ?? "", /\s\/\s/, "must not join diffs with bare slash");
});

test("overview top-accounts preview keeps individual account amounts instead of summing equal-labelled rows", () => {
	const preview = formatTopAccountsPreview(
		[
			{ label: "Mieterträge aus verwaltungsinterner Vermietung", amount: 820_000 },
			{ label: "Mieten und Pachten", amount: 160_000 },
			{ label: "Mieten und Pachten", amount: 9_000 },
			{ label: "Mieten und Pachten", amount: 1_000 },
			{ label: "Sonstige Leistungsentgelte", amount: 500 },
		],
		"de",
		3,
	);
	assert.ok(preview, "preview must be non-empty");
	assert.ok(
		preview.includes("Mieten und Pachten 160\u00a0Tsd.\u00a0€"),
		`preview must show the largest individual account row (160 Tsd. €), got "${preview}"`,
	);
	assert.ok(
		!preview.includes("170"),
		`preview must not sum distinct accounts into an unprinted 170 Tsd. € figure, got "${preview}"`,
	);
});

test("account correction pairs are netted for dominance, overview preview, ring, and list while the table keeps every printed row", () => {
	const makeYearAccounts = (fiscalYear, row, rowLabel, rowActual, items, backendAgg) => ({
		release: { label: "r", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		fiscal_year: fiscalYear,
		document: {
			plan_year: fiscalYear,
			kind: "annual_accounts",
			title: `JA ${fiscalYear}`,
			official_url: `https://example.invalid/ja${fiscalYear}.pdf`,
			sha256: "a".repeat(64),
			pages: 20,
			tables: 2,
			held_back: 0,
			fetched_at: "2026-01-01T00:00:00Z",
		},
		columns: [
			{ column: 2, kind: "plan", role: "updated_plan", fiscal_year: fiscalYear },
			{ column: 3, kind: "result", role: "actual", fiscal_year: fiscalYear },
		],
		result: [
			{
				row,
				label: rowLabel,
				sign: 1,
				feeds: 10,
				amounts: [rowActual, rowActual],
				items,
				items_actual_sum_eur: rowActual,
				items_updated_plan_sum_eur: rowActual,
				...backendAgg,
			},
		].map((k) => enrichAccountsPayload({ result: [k] }).result[0]),
		financial: [],
		checks: { previous_year: null, plan_comparisons: [] },
	});

	// 1. Mixed cash/non-cash kind where backend netted offsetting EÖB correction pairs to 0 -> net non-cash 600,000 of 1,000,000 EUR (60 %).
	const accMixedRow7 = makeYearAccounts(
		2022,
		7,
		"Sonstige Erträge",
		1_000_000,
		[
			{ item: "4511000", label: "Konzessionsabgaben", page: 13, amounts: [250_000, 250_000] },
			{ item: "4561000", label: "Bußgelder", page: 13, amounts: [100_000, 100_000] },
			{ item: "4592000", label: "Sonstige privatrechtliche Erträge", page: 13, amounts: [50_000, 50_000] },
			{
				item: "4573000",
				label: "Erträge aus der Auflösung von sonstigen Sonderposten",
				page: 13,
				amounts: [120_000, 120_000],
				cash_effect: "non_cash",
				cash_effect_code: "release_special_other",
			},
			{
				item: "4573001",
				label: "Erträge aus der Auflösung von sonstigen Sonderposten EÖB Korrektur",
				page: 13,
				amounts: [-120_000, -120_000],
				cash_effect: "non_cash",
				cash_effect_code: "release_special_other",
			},
			{
				item: "4581000",
				label: "Erträge aus Zuschreibungen",
				page: 13,
				amounts: [1_500_000, 1_500_000],
				cash_effect: "non_cash",
				cash_effect_code: "write_up_assets",
			},
			{
				item: "4581001",
				label: "Erträge aus Zuschreibungen EÖB Korrektur",
				page: 13,
				amounts: [-1_500_000, -1_500_000],
				cash_effect: "non_cash",
				cash_effect_code: "write_up_assets",
			},
			{
				item: "4582110",
				label: "Erträge aus der Auflösung oder Herabsetzung der Pensionsrückstellung",
				page: 13,
				amounts: [400_000, 400_000],
				cash_effect: "non_cash",
				cash_effect_code: "release_provisions",
			},
			{
				item: "4582120",
				label: "Erträge aus der Auflösung oder Herabsetzung der Beihilferückstellung",
				page: 13,
				amounts: [150_000, 150_000],
				cash_effect: "non_cash",
				cash_effect_code: "release_provisions",
			},
			{
				item: "4582200",
				label: "Erträge aus der Auflösung oder Herabsetzung der ATZ",
				page: 13,
				amounts: [50_000, 50_000],
				cash_effect: "non_cash",
				cash_effect_code: "release_provisions",
			},
		],
		{
			netted_items: [
				{
					item: "4582110",
					label: "Erträge aus der Auflösung oder Herabsetzung der Pensionsrückstellung",
					display_label: null,
					label_truncated: false,
					cash_effect: "non_cash",
					cash_effect_code: "release_provisions",
					chart_source: null,
					amount_eur: 400_000,
					merged_items: ["4582110"],
				},
				{
					item: "4511000",
					label: "Konzessionsabgaben",
					display_label: null,
					label_truncated: false,
					cash_effect: null,
					cash_effect_code: null,
					chart_source: null,
					amount_eur: 250_000,
					merged_items: ["4511000"],
				},
				{
					item: "4582120",
					label: "Erträge aus der Auflösung oder Herabsetzung der Beihilferückstellung",
					display_label: null,
					label_truncated: false,
					cash_effect: "non_cash",
					cash_effect_code: "release_provisions",
					chart_source: null,
					amount_eur: 150_000,
					merged_items: ["4582120"],
				},
				{
					item: "4561000",
					label: "Bußgelder",
					display_label: null,
					label_truncated: false,
					cash_effect: null,
					cash_effect_code: null,
					chart_source: null,
					amount_eur: 100_000,
					merged_items: ["4561000"],
				},
				{
					item: "4582200",
					label: "Erträge aus der Auflösung oder Herabsetzung der ATZ",
					display_label: null,
					label_truncated: false,
					cash_effect: "non_cash",
					cash_effect_code: "release_provisions",
					chart_source: null,
					amount_eur: 50_000,
					merged_items: ["4582200"],
				},
				{
					item: "4592000",
					label: "Sonstige privatrechtliche Erträge",
					display_label: null,
					label_truncated: false,
					cash_effect: null,
					cash_effect_code: null,
					chart_source: null,
					amount_eur: 50_000,
					merged_items: ["4592000"],
				},
				{
					item: "4573000",
					label: "Erträge aus der Auflösung von sonstigen Sonderposten",
					display_label: null,
					label_truncated: false,
					cash_effect: "non_cash",
					cash_effect_code: "release_special_other",
					chart_source: null,
					amount_eur: 0,
					merged_items: ["4573000", "4573001"],
				},
				{
					item: "4581000",
					label: "Erträge aus Zuschreibungen",
					display_label: null,
					label_truncated: false,
					cash_effect: "non_cash",
					cash_effect_code: "write_up_assets",
					chart_source: null,
					amount_eur: 0,
					merged_items: ["4581000", "4581001"],
				},
			],
			cash_effect_dominance: {
				kind: "non_cash",
				internal_amount_eur: 0,
				non_cash_amount_eur: 600_000,
				total_affected_amount_eur: 600_000,
				is_all_non_cash: false,
				reason_codes: ["release_provisions"],
			},
		},
	);
	const inc2022 = accountsToIncomeView(accMixedRow7);
	const view2022 = prepareAccountsIncomeKindView({
		incomeView: inc2022,
		kind: inc2022.kinds[0],
		fiscalYear: 2022,
		locale: "de",
	});
	const preview2022 = buildIncomeOverviewPreviews(inc2022, "de").get(7);
	assert.ok(view2022.dominanceNote, "60 % net non-cash kind must carry a dominance line");
	assert.match(view2022.dominanceNote, /Davon 600\s*Tsd\.\s*€ ohne Geldfluss/);
	assert.doesNotMatch(view2022.dominanceNote, /reine Buchungsposten/i);
	assert.ok(
		preview2022?.topLine && !preview2022.topLine.includes("Zuschreibungen"),
		`zero-netted 4581000 must not appear in preview: "${preview2022?.topLine}"`,
	);

	const exp2022 = view2022.explorer;
	for (const row of exp2022.rows) {
		assert.ok(row.share <= 1, `explorer list row "${row.label}" share ${row.share} must not exceed 100 %`);
		assert.ok(!row.label.includes("Zuschreibungen"), `zero-netted pair must not remain in explorer list`);
	}
	for (const seg of exp2022.segments) {
		assert.ok(seg.share <= 1, `ring segment "${seg.label}" share ${seg.share} must not exceed 100 %`);
	}
	const tbl2022 = view2022.accountsTableModel;
	const tbl2022Codes = tbl2022.rows.map((r) => r.item);
	for (const code of ["4581000", "4581001", "4573000", "4573001"]) {
		assert.ok(tbl2022Codes.includes(code), `printed table must still keep row ${code}`);
	}

	// 2. Kind where backend verdict is null (40 % net non-cash) -> NO dominance line.
	const accBelowHalfRow7 = makeYearAccounts(
		2019,
		7,
		"Sonstige Erträge",
		1_000_000,
		[
			{ item: "4511000", label: "Konzessionsabgaben", page: 13, amounts: [600_000, 600_000] },
			{
				item: "4582110",
				label: "Erträge aus der Auflösung oder Herabsetzung der Pensionsrückstellung",
				page: 13,
				amounts: [400_000, 400_000],
				cash_effect: "non_cash",
				cash_effect_code: "release_provisions",
			},
		],
		{
			netted_items: [
				{
					item: "4511000",
					label: "Konzessionsabgaben",
					display_label: null,
					label_truncated: false,
					cash_effect: null,
					cash_effect_code: null,
					chart_source: null,
					amount_eur: 600_000,
					merged_items: ["4511000"],
				},
				{
					item: "4582110",
					label: "Erträge aus der Auflösung oder Herabsetzung der Pensionsrückstellung",
					display_label: null,
					label_truncated: false,
					cash_effect: "non_cash",
					cash_effect_code: "release_provisions",
					chart_source: null,
					amount_eur: 400_000,
					merged_items: ["4582110"],
				},
			],
			cash_effect_dominance: null,
		},
	);
	const inc2019Row7 = accountsToIncomeView(accBelowHalfRow7);
	const view2019Row7 = prepareAccountsIncomeKindView({
		incomeView: inc2019Row7,
		kind: inc2019Row7.kinds[0],
		fiscalYear: 2019,
		locale: "de",
	});
	assert.equal(view2019Row7.dominanceNote, null, "40 % net non-cash kind must emit no dominance line");

	// 3. Partial offset pair netted by backend: 4162000+4162001 = 150,000 -> not in top 3, kept un-netted in table.
	const accNettedRow2 = makeYearAccounts(
		2019,
		2,
		"Zuwendungen und allgemeine Umlagen",
		4_750_000,
		[
			{ item: "4111000", label: "Schlüsselzuweisung vom Land", page: 11, amounts: [4_000_000, 4_000_000] },
			{ item: "4131000", label: "Zuweisungen für übergemeindliche Aufgaben", page: 11, amounts: [320_000, 320_000] },
			{ item: "4141000", label: "Zuweisung Land", page: 11, amounts: [280_000, 280_000] },
			{
				item: "4162000",
				label: "Erträge aus der Auflösung von Zuweisungen",
				page: 11,
				amounts: [1_100_000, 1_100_000],
				cash_effect: "non_cash",
				cash_effect_code: "release_special_grants",
			},
			{
				item: "4162001",
				label: "Erträge aus der Auflösung von Zuweisungen EÖB Korrektur",
				page: 11,
				amounts: [-950_000, -950_000],
				cash_effect: "non_cash",
				cash_effect_code: "release_special_grants",
			},
		],
		{
			netted_items: [
				{
					item: "4111000",
					label: "Schlüsselzuweisung vom Land",
					display_label: null,
					label_truncated: false,
					cash_effect: null,
					cash_effect_code: null,
					chart_source: null,
					amount_eur: 4_000_000,
					merged_items: ["4111000"],
				},
				{
					item: "4131000",
					label: "Zuweisungen für übergemeindliche Aufgaben",
					display_label: null,
					label_truncated: false,
					cash_effect: null,
					cash_effect_code: null,
					chart_source: null,
					amount_eur: 320_000,
					merged_items: ["4131000"],
				},
				{
					item: "4141000",
					label: "Zuweisung Land",
					display_label: null,
					label_truncated: false,
					cash_effect: null,
					cash_effect_code: null,
					chart_source: null,
					amount_eur: 280_000,
					merged_items: ["4141000"],
				},
				{
					item: "4162000",
					label: "Erträge aus der Auflösung von Zuweisungen",
					display_label: null,
					label_truncated: false,
					cash_effect: "non_cash",
					cash_effect_code: "release_special_grants",
					chart_source: null,
					amount_eur: 150_000,
					merged_items: ["4162000", "4162001"],
				},
			],
			cash_effect_dominance: null,
		},
	);
	const inc2019Row2 = accountsToIncomeView(accNettedRow2);
	const preview2019Row2 = buildIncomeOverviewPreviews(inc2019Row2, "de").get(2);
	assert.ok(preview2019Row2?.topLine);
	assert.ok(
		!preview2019Row2.topLine.includes("Auflösung von Zuweisungen"),
		`netted 150,000 EUR pair must not appear in top 3 preview: "${preview2019Row2.topLine}"`,
	);
	const view2019Row2 = prepareAccountsIncomeKindView({
		incomeView: inc2019Row2,
		kind: inc2019Row2.kinds[0],
		fiscalYear: 2019,
		locale: "de",
	});
	const exp2019Row2 = view2019Row2.explorer;
	const netted4162 = exp2019Row2.rows.find((r) => r.label.includes("Auflösung von Zuweisungen"));
	assert.ok(netted4162, "netted 4162000+4162001 row must appear in explorer list");
	assert.equal(parseExactEuro(netted4162.amountExact), 150_000, "explorer list must show netted amount 150,000 EUR");
	const tbl2019Row2 = view2019Row2.accountsTableModel;
	assert.ok(tbl2019Row2.rows.some((r) => r.item === "4162000") && tbl2019Row2.rows.some((r) => r.item === "4162001"));
});

test("L4: a 1 EUR rounding difference is stated once per page (in the table note, not repeated in the picture summary)", () => {
	const acc = enrichAccountsPayload({
		area: { ars: "999990000000", name: "Musterstadt" },
		release: { label: "test-rel", released_at: "2026-01-15T00:00:00Z" },
		fiscal_year: 2025,
		document: {
			kind: "annual_accounts",
			title: "Jahresabschluss 2025",
			sha256: "sha-2025",
			pages: 20,
			official_url: "https://example.invalid/2025.pdf",
		},
		columns: [
			{ fiscal_year: 2025, role: "updated_plan" },
			{ fiscal_year: 2025, role: "actual" },
		],
		result: [
			{
				row: 1,
				label: "Steuern und ähnliche Abgaben",
				feeds: 10,
				sign: 1,
				amounts: [1_000_000, 1_000_001],
				items: [
					{ item: "4011000", label: "Grundsteuer A", page: 10, amounts: [400_000, 400_000] },
					{ item: "4012000", label: "Grundsteuer B", page: 10, amounts: [600_000, 600_000] },
				],
				netted_items: [
					{
						item: "4012000",
						label: "Grundsteuer B",
						display_label: null,
						label_truncated: false,
						cash_effect: null,
						cash_effect_code: null,
						chart_source: null,
						amount_eur: 600_000,
						merged_items: ["4012000"],
					},
					{
						item: "4011000",
						label: "Grundsteuer A",
						display_label: null,
						label_truncated: false,
						cash_effect: null,
						cash_effect_code: null,
						chart_source: null,
						amount_eur: 400_000,
						merged_items: ["4011000"],
					},
				],
				cash_effect_dominance: null,
				items_actual_sum_eur: 1_000_000,
				items_updated_plan_sum_eur: 1_000_000,
			},
		],
		financial: [],
	});
	const inc = accountsToIncomeView(acc);
	for (const locale of ["de", "en"]) {
		assert.equal(inc.kinds[0].check.gap_eur, 1);
		const view = prepareAccountsIncomeKindView({
			incomeView: inc,
			kind: inc.kinds[0],
			fiscalYear: 2025,
			locale,
		});
		const tableModel = view.accountsTableModel;
		assert.ok(tableModel.roundingNote, `${locale}: table must carry the single rounding note`);
		const explorer = view.explorer;
		assert.doesNotMatch(
			explorer.sumSummaryDetail,
			/Summe der einzelnen Zeilen|sum of listed rows|1[.,]000[.,]000/i,
			`${locale}: picture summary must not state the differing row sum when the table rounding note already states it`,
		);
		assert.doesNotMatch(
			explorer.sumSummaryDetail,
			/die Zeilen ergeben zusammen diesen Betrag|the rows add up to this total/i,
			`${locale}: picture summary must not falsely claim rows add up to the printed total`,
		);
	}
});

test("L3: multi-year account course keeps the newest non-empty label when a later year prints an empty name", () => {
	const makeAcc = (year, side, rowNum, items) =>
		enrichAccountsPayload({
			area: { ars: "999990000000", name: "Musterstadt" },
			release: { label: "test-rel", released_at: "2026-01-15T00:00:00Z" },
			fiscal_year: year,
			document: {
				kind: "annual_accounts",
				title: `Jahresabschluss ${year}`,
				sha256: `sha-${year}`,
				pages: 20,
				official_url: `https://example.invalid/${year}.pdf`,
			},
			columns: [
				{ fiscal_year: year, role: "updated_plan" },
				{ fiscal_year: year, role: "actual" },
			],
			result: [
				{
					row: rowNum,
					label: side === "income" ? "Zuwendungen und allgemeine Umlagen" : "Abschreibungen",
					feeds: side === "income" ? 10 : 17,
					sign: side === "income" ? 1 : -1,
					amounts: [1_000_000, 1_000_000],
					items,
				},
			],
			financial: [],
		});

	const fakeBudget = {
		area: { ars: "999990000000", name: "Musterstadt" },
		release: { label: "test-rel", released_at: "2026-01-15T00:00:00Z" },
		plans: [],
		years: [2021, 2022, 2023].map((yr) => ({
			fiscal_year: yr,
			status: "actual",
			best: { plan_year: yr, role: "actual", totals: { income: 1_000_000, expenses: 900_000, result: 100_000 } },
			accounts: { document_sha256: `sha-${yr}`, totals: { income: 1_000_000, expenses: 900_000, result: 100_000 } },
		})),
	};

	const mkIncomeForAcc = (yr, item, label, displayLabel, amount) => ({
		release: { label: "test-rel", released_at: "2026-01-15T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		fiscal_year: yr,
		default: {
			source_basis: "accounts",
			source_plan_year: null,
			column_role: "actual",
			is_accounts_only: true,
			printed_total_eur: 1_000_000,
			total_reported_eur: 1_000_000,
			kinds: [
				{
					row: 2,
					label: "Zuwendungen und allgemeine Umlagen",
					sign: 1,
					block: "ordinary_income",
					total: false,
					plain_de: "Zuweisungen",
					plain_en: "Transfers",
					slug_de: "zuwendungen",
					slug_en: "transfers",
					amount_eur: 1_000_000,
					has_drilldown: true,
					breakdown_source: "accounts",
					accounts: [
						{
							unit_slug: null,
							unit_code: null,
							unit_name: null,
							row: 2,
							item,
							label,
							display_label: displayLabel,
							label_truncated: false,
							cash_effect: "non_cash",
							cash_effect_code: "release_special_grants",
							chart_source: null,
							amount_eur: amount,
							page: 11,
							is_row_fallback: false,
						},
					],
					other_units: [],
					other_units_sum_eur: 0,
					unallocated_amount_eur: null,
					dropped_original_accounts: [],
					all_dropped_original_accounts: [],
					dropped_supplement_number: null,
					check: {
						status: "exact",
						accounts_sum_eur: amount,
						printed_row_eur: 1_000_000,
						gap_eur: 0,
						unreported_count: 0,
					},
					sources: [],
					tax_overview_source: null,
					netted_accounts: [],
					course_accounts: [
						{
							key: `item:${item}`,
							item,
							label,
							display_label: displayLabel,
							label_truncated: false,
							amount_eur: amount,
						},
					],
					dropped_course_accounts: [],
					cash_effect_dominance: null,
					dropped_original_total_eur: null,
				},
			],
			drilldown_slugs_en: ["transfers"],
			general_finance_unit_slugs: [],
			levies: null,
		},
		planned: null,
	});
	const incomeCourseByYear = new Map([
		[
			2021,
			mkIncomeForAcc(
				2021,
				"4162001",
				"Erträge aus der Auflösung von Zuweisungen EÖB Korrektur",
				"Erträge aus der Auflösung von Zuweisungen Eröffnungsbilanz-Korrektur",
				-250_000,
			),
		],
		[
			2022,
			mkIncomeForAcc(
				2022,
				"4162001",
				"Erträge aus der Auflösung von Zuweisungen EÖB Korrektur (neu)",
				"Erträge aus der Auflösung von Zuweisungen Eröffnungsbilanz-Korrektur (neu)",
				-180_000,
			),
		],
		[2023, mkIncomeForAcc(2023, "4162001", "", null, -120_000)],
	]);

	const incomeCourse = prepareIncomeKindItemsCourse({
		slugEn: "transfers",
		kindRef: { row: 2, label: "Zuweisungen und Zuschüsse", slug_de: "zuwendungen", slug_en: "transfers" },
		kindLabel: "Zuweisungen und Zuschüsse",
		fiscalYear: 2021,
		budget: fakeBudget,
		incomeByYear: incomeCourseByYear,
		locale: "de",
	});
	const incSeries = incomeCourse.items.find((s) => s.itemCode === "4162001");
	assert.ok(incSeries, "4162001 must appear in the income multi-year course");
	assert.equal(
		incSeries.label,
		"Erträge aus der Auflösung von Zuweisungen Eröffnungsbilanz-Korrektur (neu)",
		"income course must keep the newest non-empty label (2022), not the empty 2023 fallback",
	);
	assert.doesNotMatch(incSeries.label, /im Plan ohne Namen/i);

	const expenseAccountsByYear = new Map([
		[
			2021,
			makeAcc(2021, "expenses", 14, [
				{ item: "5711001", label: "Abschreibungen auf Sachanlagen", page: 14, amounts: [0, 400_000] },
			]),
		],
		[2022, makeAcc(2022, "expenses", 14, [{ item: "5711001", label: "", page: 14, amounts: [0, 420_000] }])],
	]);
	const expenseCourse = prepareExpenseKindItemsCourse({
		row: 14,
		kindLabel: "Abschreibungen",
		fiscalYear: 2021,
		accountsByYear: expenseAccountsByYear,
		locale: "de",
	});
	const expSeries = expenseCourse.items.find((s) => s.itemCode === "5711001");
	assert.ok(expSeries, "5711001 must appear in the expense multi-year course");
	assert.equal(
		expSeries.label,
		"Abschreibungen auf Sachanlagen",
		"expense course must keep the newest non-empty label (2021), not the empty 2022 fallback",
	);
	assert.doesNotMatch(expSeries.label, /im Plan ohne Namen/i);

	// Review 2 L1: pin prepareTopicItemsCourse keeping the newest non-empty account label when a newer year prints "".
	const makeTopicPlan = (planYear, fiscalYear, role, label, amount) => {
		const taskIndex = indexLensTree({
			area: { ars: "999990000000", name: "Musterstadt" },
			plan_year: planYear,
			lens: "task",
			columns: [{ column: 1, kind: "result", role, fiscal_year: fiscalYear }],
			nodes: [
				{
					id: "root",
					parent: null,
					kind: "root",
					label: "Gesamtbudget",
					code: null,
					unit: null,
					figures: [{ fiscal_year: fiscalYear, role, income: amount, expenses: 0, result: amount }],
				},
				{
					id: "unit-gf",
					parent: "root",
					kind: "unit",
					label: "Steuern, allgemeine Zuweisungen und allgemeine Umlagen",
					code: "6.1.1",
					unit: { slug: "general-finance", key: "6.1.1", name: "Steuern" },
					figures: [{ fiscal_year: fiscalYear, role, income: amount, expenses: 0, result: amount }],
				},
			],
		});
		const detail = enrichUnitDetail({
			unit: { slug: "general-finance", code: "6.1.1", name: "Steuern" },
			tables: [
				{
					statement: "result",
					columns: [{ column: 1, kind: "result", role, fiscal_year: fiscalYear }],
					lines: [
						{ row: 1, item: null, label: "Steuern und ähnliche Abgaben", page: 10, amounts: [amount] },
						{ row: 1, item: "4013000", label, page: 10, amounts: [amount] },
					],
				},
			],
		});
		return {
			snapshot: { planYear, taskIndex, document: null, supplements: [] },
			details: new Map([["general-finance", detail]]),
		};
	};
	const p21 = makeTopicPlan(2021, 2021, "actual", "Gewerbesteuer (alt)", 1_500_000);
	const p22 = makeTopicPlan(2022, 2022, "actual", "Gewerbesteuer (neu)", 1_800_000);
	const p23 = makeTopicPlan(2023, 2023, "actual", "", 1_900_000);
	const topicBudget = {
		area: { ars: "999990000000", name: "Musterstadt" },
		release: { label: "test-rel", released_at: "2026-01-15T00:00:00Z", licence: "CC-BY-4.0" },
		plans: [2021, 2022, 2023].map((py) => ({
			plan_year: py,
			document: {
				plan_year: py,
				kind: "budget_plan",
				title: `Haushaltsplan ${py}`,
				official_url: "https://example.invalid/p.pdf",
				sha256: String(py).repeat(16),
				pages: 10,
				fetched_at: "2026-01-01T00:00:00Z",
				tables: 1,
				held_back: 0,
				held_back_tables: [],
			},
			supplements: [],
			totals: [],
		})),
		years: [2021, 2022, 2023].map((yr) => ({
			fiscal_year: yr,
			status: "actual",
			best: { plan_year: yr, role: "actual", totals: { income: 1_500_000, expenses: 0, result: 1_500_000 } },
			planned: null,
		})),
	};
	const topicFromBackend = buildSyntheticTopicsList({
		topicsToml: `
[[topics]]
id = "steuern"
name_de = "Steuern"
name_en = "Taxes"
measure = "income"
codes = ["6.1.1"]
items = ["4013000"]
`,
		budget: topicBudget,
		taskTreesByPlanYear: new Map([
			[2021, p21.snapshot.taskIndex],
			[2022, p22.snapshot.taskIndex],
			[2023, p23.snapshot.taskIndex],
		]),
		detailsByPlanYear: new Map([
			[2021, p21.details],
			[2022, p22.details],
			[2023, p23.details],
		]),
	}).topics[0];
	const topicCourse = prepareTopicItemsCourse({
		topic: topicFromBackend,
		fiscalYear: 2023,
		baseColorSlot: "income",
		locale: "de",
	});
	const topicSeries = topicCourse.items.find((s) => s.itemCode === "4013000");
	assert.ok(topicSeries, "4013000 must appear in the topic multi-year course");
	assert.equal(
		topicSeries.label,
		"Gewerbesteuer (neu)",
		"topic course must keep the newest non-empty label (2022), not the empty 2023 label",
	);
});

test("M1: multi-year income and expense courses emit truncatedLabelNote when any course label is cut off in the plan", () => {
	const mkAcc = (year, side, row, items) => ({
		fiscal_year: year,
		release: { label: "2026-12-18.1", released_at: "2026-12-18T10:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		document: {
			plan_year: year,
			kind: "annual_accounts",
			title: `Jahresabschluss ${year}`,
			official_url: "https://example.invalid/ja.pdf",
			sha256: "0".repeat(64),
			pages: 10,
			fetched_at: "2026-06-01T00:00:00Z",
			tables: 1,
			held_back: 0,
			held_back_tables: [],
		},
		columns: [{ column: 1, kind: "result", role: "actual", fiscal_year: year }],
		result: enrichAccountsPayload({
			result: [
				{
					row,
					label: side === "income" ? "Kostenerstattungen und Kostenumlagen" : "Zinsen und ähnliche Aufwendungen",
					sign: side === "income" ? 1 : -1,
					feeds: side === "income" ? 10 : 17,
					amounts: [100_000],
					items,
				},
			],
		}).result,
	});
	const incBudget = {
		area: { ars: "999990000000", name: "Musterstadt" },
		years: [
			{
				fiscal_year: 2024,
				status: "actual",
				best: { plan_year: 2024, role: "actual" },
				accounts: { totals: { income: 100_000, expenses: 100_000 } },
			},
			{
				fiscal_year: 2025,
				status: "actual",
				best: { plan_year: 2025, role: "actual" },
				accounts: { totals: { income: 100_000, expenses: 100_000 } },
			},
		],
	};
	const mkIncTrunc = (yr, item, label, displayLabel, truncated) => ({
		release: { label: "r", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		fiscal_year: yr,
		default: {
			source_basis: "accounts",
			source_plan_year: null,
			column_role: "actual",
			is_accounts_only: true,
			printed_total_eur: 100_000,
			total_reported_eur: 100_000,
			kinds: [
				{
					row: 6,
					label: "Kostenerstattungen und Kostenumlagen",
					sign: 1,
					block: "ordinary_income",
					total: false,
					plain_de: "Erstattungen",
					plain_en: "Reimbursements",
					slug_de: "erstattungen",
					slug_en: "reimbursements",
					amount_eur: 100_000,
					has_drilldown: true,
					breakdown_source: "accounts",
					accounts: [
						{
							unit_slug: null,
							unit_code: null,
							unit_name: null,
							row: 6,
							item,
							label,
							display_label: displayLabel,
							label_truncated: truncated,
							cash_effect: null,
							cash_effect_code: null,
							chart_source: null,
							amount_eur: 100_000,
							page: 12,
							is_row_fallback: false,
						},
					],
					other_units: [],
					other_units_sum_eur: 0,
					unallocated_amount_eur: null,
					dropped_original_accounts: [],
					all_dropped_original_accounts: [],
					dropped_supplement_number: null,
					check: {
						status: "exact",
						accounts_sum_eur: 100_000,
						printed_row_eur: 100_000,
						gap_eur: 0,
						unreported_count: 0,
					},
					sources: [],
					tax_overview_source: null,
					netted_accounts: [],
					course_accounts: [
						{
							key: `item:${item}`,
							item,
							label,
							display_label: displayLabel,
							label_truncated: truncated,
							amount_eur: 100_000,
						},
					],
					dropped_course_accounts: [],
					cash_effect_dominance: null,
					dropped_original_total_eur: null,
				},
			],
			drilldown_slugs_en: ["reimbursements"],
			general_finance_unit_slugs: [],
			levies: null,
		},
		planned: null,
	});
	const incIncomeByYear = new Map([
		[
			2024,
			mkIncTrunc(2024, "4488000", "Erstattungen von übrigen Bereichen", "Erstattungen von übrigen Bereichen", false),
		],
		[
			2025,
			mkIncTrunc(
				2025,
				"4482000",
				"Erträge aus Kostenerstattungen u. Kostenumlagen vo",
				"Erträge aus Kostenerstattungen u. Kostenumlagen vo…",
				true,
			),
		],
	]);
	const incCourse = prepareIncomeKindItemsCourse({
		slugEn: "reimbursements",
		kindRef: { row: 6, label: "Erstattungen", slug_de: "erstattungen", slug_en: "reimbursements" },
		kindLabel: "Erstattungen",
		fiscalYear: 2024,
		budget: incBudget,
		incomeByYear: incIncomeByYear,
		locale: "de",
	});
	assert.match(
		incCourse.truncatedLabelNote ?? "",
		/abgeschnitten/i,
		"M1: income course carrying 4482000 ('…') from 2025 must expose truncatedLabelNote on 2024",
	);
	const incCourseSuppressed = prepareIncomeKindItemsCourse({
		slugEn: "reimbursements",
		kindRef: { row: 6, label: "Erstattungen", slug_de: "erstattungen", slug_en: "reimbursements" },
		kindLabel: "Erstattungen",
		fiscalYear: 2024,
		budget: incBudget,
		incomeByYear: incIncomeByYear,
		locale: "de",
		suppressTruncatedLabelNote: true,
	});
	assert.equal(
		incCourseSuppressed.truncatedLabelNote,
		null,
		"M1: course must suppress truncatedLabelNote when the page already renders it above",
	);

	const expAccounts = new Map([
		[
			2024,
			mkAcc(2024, "expenses", 16, [
				{
					item: "5499000",
					label: "Sonstige Aufwendungen",
					display_label: "Sonstige Aufwendungen",
					label_truncated: false,
					page: 15,
					amounts: [100_000],
				},
			]),
		],
		[
			2025,
			mkAcc(2025, "expenses", 16, [
				{
					item: "5516000",
					label: "Zinsaufwendungen an sonstigen öffentlichen Sonderr",
					display_label: "Zinsaufwendungen an sonstigen öffentlichen Sonderr…",
					label_truncated: true,
					page: 15,
					amounts: [100_000],
				},
			]),
		],
	]);
	const expCourse = prepareExpenseKindItemsCourse({
		row: 16,
		kindLabel: "Sonstiges",
		fiscalYear: 2024,
		accountsByYear: expAccounts,
		locale: "en",
	});
	assert.match(
		expCourse.truncatedLabelNote ?? "",
		/cut off/i,
		"M1: expense course carrying 5516000 ('…') from 2025 must expose truncatedLabelNote on 2024",
	);
});

test("L-2: null or non-positive share denominator shows an en-dash ('–'), never '0 %', across all merged income explorers", () => {
	// 1. prepareIncomeOverviewExplorer: all-unreported (null) and all-negative/zero kinds => shareDenom is null / <= 0.
	const emptyKindBase = {
		sign: 1,
		has_drilldown: false,
		breakdown_source: "none",
		accounts: [],
		other_units: [],
		other_units_sum_eur: 0,
		unallocated_amount_eur: null,
		dropped_original_accounts: [],
		all_dropped_original_accounts: [],
		dropped_supplement_number: null,
		check: { status: "unverified", accounts_sum_eur: null, printed_row_eur: null, gap_eur: null, unreported_count: 0 },
		sources: [],
		tax_overview_source: null,
	};
	const emptyOverview = prepareIncomeOverviewExplorer({
		incomeView: {
			source_basis: "accounts",
			source_plan_year: null,
			column_role: "actual",
			is_accounts_only: true,
			printed_total_eur: null,
			total_reported_eur: -10_000,
			kinds: [
				{
					...emptyKindBase,
					row: 1,
					label: "Steuern und ähnliche Abgaben",
					amount_eur: null,
					...PARTIAL_RESULT_META[1],
				},
				{
					...emptyKindBase,
					row: 7,
					label: "Sonstige ordentliche Erträge",
					amount_eur: -10_000,
					...PARTIAL_RESULT_META[7],
				},
			],
			drilldown_slugs_en: [],
			general_finance_unit_slugs: [],
			levies: null,
		},
		locale: "de",
		fiscalYear: 2025,
		isActual: true,
		subpageView: "default",
	});
	assert.equal(emptyOverview.rows.length, 2);
	for (const row of emptyOverview.rows) {
		assert.equal(row.shareLabel, "–", `overview row ${row.id} must show '–' when denominator is null/<=0`);
		assert.doesNotMatch(row.shareLabel, /0\s*%|NaN/i);
	}

	// 2. prepareIncomeKindExplorer (plan/central-unit path): zero/negative accounts => positiveTotal is null, shareDenom is null.
	const negKind = {
		...emptyKindBase,
		row: 7,
		label: "Sonstige ordentliche Erträge",
		...PARTIAL_RESULT_META[7],
		amount_eur: -2_000,
		has_drilldown: true,
		breakdown_source: "unit_accounts",
		accounts: [
			{
				unit_slug: "general-finance",
				unit_code: "6.1.1",
				unit_name: "Steuern",
				row: 7,
				item: "4565000",
				label: "Verzinsung von Steuernachforderungen",
				display_label: "Verzinsung von Steuernachforderungen",
				label_truncated: false,
				cash_effect: null,
				cash_effect_code: null,
				chart_source: null,
				amount_eur: -2_000,
				page: 10,
				is_row_fallback: false,
			},
			{
				unit_slug: "general-finance",
				unit_code: "6.1.1",
				unit_name: "Steuern",
				row: 7,
				item: "4591000",
				label: "Mahngebühren",
				display_label: "Mahngebühren",
				label_truncated: false,
				cash_effect: null,
				cash_effect_code: null,
				chart_source: null,
				amount_eur: 0,
				page: 10,
				is_row_fallback: false,
			},
		],
		check: { status: "exact", accounts_sum_eur: -2_000, printed_row_eur: -2_000, gap_eur: 0, unreported_count: 0 },
		sources: [{ slug: "general-finance", code: "6.1.1", name: "Steuern", pages: [10], has_null_page: false }],
	};
	const kindExplorer = prepareIncomeKindExplorer({
		kind: negKind,
		kindLabel: "Sonstiges",
		incomeView: {
			source_basis: "plan",
			source_plan_year: 2025,
			column_role: "plan",
			is_accounts_only: false,
			printed_total_eur: null,
			total_reported_eur: -2_000,
			kinds: [negKind],
			drilldown_slugs_en: ["other-income"],
			general_finance_unit_slugs: ["general-finance"],
			levies: null,
		},
		locale: "de",
		fiscalYear: 2025,
		rootView: "default",
		subpageView: "default",
	});
	assert.equal(kindExplorer.rows.length, 2);
	for (const row of kindExplorer.rows) {
		assert.equal(row.shareLabel, "–", `kind row ${row.id} must show '–' when denominator is null`);
		assert.doesNotMatch(row.shareLabel, /0\s*%|NaN/i);
	}

	// 3. prepareAccountsKindExplorer (annual-accounts path): only negative item => shareDenom === 0.
	const negAcc = {
		fiscal_year: 2025,
		release: { label: "2026-12-18.1", released_at: "2026-12-18T10:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		document: {
			plan_year: 2025,
			kind: "annual_accounts",
			title: "Jahresabschluss 2025",
			official_url: "https://example.invalid/ja.pdf",
			sha256: "0".repeat(64),
			pages: 10,
			fetched_at: "2026-06-01T00:00:00Z",
			tables: 1,
			held_back: 0,
			held_back_tables: [],
		},
		columns: [{ column: 1, kind: "result", role: "actual", fiscal_year: 2025 }],
		result: enrichAccountsPayload({
			result: [
				{
					row: 7,
					label: "Sonstige ordentliche Erträge",
					sign: 1,
					feeds: 10,
					amounts: [-2_000],
					items: [{ item: "4565000", label: "Verzinsung", page: 12, amounts: [-2_000] }],
					netted_items: [
						{
							item: "4565000",
							label: "Verzinsung",
							display_label: null,
							label_truncated: false,
							cash_effect: null,
							cash_effect_code: null,
							chart_source: null,
							amount_eur: -2_000,
							merged_items: ["4565000"],
						},
					],
					cash_effect_dominance: null,
					items_actual_sum_eur: -2_000,
					items_updated_plan_sum_eur: null,
				},
			],
		}).result,
	};
	const negInc = accountsToIncomeView(negAcc);
	const accExplorer = prepareAccountsIncomeKindView({
		incomeView: negInc,
		kind: negInc.kinds[0],
		fiscalYear: 2025,
		locale: "en",
	}).explorer;
	assert.equal(accExplorer.rows.length, 1);
	assert.equal(accExplorer.rows[0].shareLabel, "–", "accounts explorer row must show '–' when shareDenom is 0");
	assert.doesNotMatch(accExplorer.rows[0].shareLabel, /0\s*%|NaN/i);
});

test("annual-accounts income/expense kind pages, Doppik glossary, whole-budget totals, and live Chromium 320–1280 px checks", async (t) => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-income-accounts-"));
	const apiDir = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");

	try {
		await cp(taxesApiRoot, apiDir, { recursive: true });

		// Add sibling instance.toml with [accounting] and root_levels so Req 7 switchover line renders without hardcoding.
		await writeFile(
			path.join(tmpBase, "instance.toml"),
			`state = "SH"
root_levels = ["Gesamtbudget"]

[area]
ars = "999990000000"
name = "Musterstadt"

[accounting]
doppik_since = "2019-01-01"
source_de = "Haushaltsplan 2020, Vorbericht"
source_en = "2020 budget plan, preliminary report"

[framework.level_names.de]
Produktbudget = "Produkt"
Produkt = "Produkt"
Produktgruppe = "Produktgruppe"
Produktbereich = "Produktbereich"
Budgetgruppe = "Bereich"
Teilhaushalt = "Teilhaushalt"
Sachbereich = "Sachbereich"

[framework.level_names.en]
Produktbudget = "Product"
Produkt = "Product"
Produktgruppe = "Product group"
Produktbereich = "Product area"
Budgetgruppe = "Department"
Teilhaushalt = "Partial budget"
Sachbereich = "Department"

[framework.department_heading.de]
actual = "Welcher Sachbereich verantwortete {year} wie viel?"
planned = "Welcher Sachbereich verantwortet {year} wie viel?"

[framework.department_heading.en]
actual = "Which department was responsible for how much in {year}?"
planned = "Which department is responsible for how much in {year}?"

[portal]
languages = ["de", "en"]
site = "https://haushalt.malenter.de"
project_name = "Malenter"
source_code = "https://github.com/malenter-de/malenter_platform"

[portal.project]
de = "https://malenter.de/"
en = "https://malenter.de/en/"

[portal.imprint]
de = "https://malenter.de/impressum/"
en = "https://malenter.de/en/legal-notice/"

[portal.privacy]
de = "https://malenter.de/datenschutz/"
en = "https://malenter.de/en/privacy/"

[portal.accessibility]
de = "https://malenter.de/barrierefreiheit/"
en = "https://malenter.de/en/accessibility/"

[portal.feedback]
de = "https://malenter.de/#haushalt"
en = "https://malenter.de/en/#budget"
`,
			"utf8",
		);

		// Enrich accounts/2025.json with rich income (rows 1, 2, 4, 5, 6, 7) and expense (rows 11–16) items
		// covering: internal rent (4411009 & 5231009), non-cash (4582110, 4573000, 5711001), empty labels
		// (4162001 & 5711001), 50-char truncation (4482000), unknown label, and +2 EUR cent-rounding diff on row 4.
		const acc2025Path = path.join(apiDir, "v1/budget/999990000000/accounts/2025.json");
		const acc2025 = JSON.parse(await readFile(acc2025Path, "utf8"));
		const setItems = (rowNum, items) => {
			const row = acc2025.result.find((r) => r.row === rowNum);
			assert.ok(row, `row ${rowNum} must exist in accounts/2025.json`);
			row.items = items;
		};
		setItems(2, [
			{
				item: "4111000",
				label: "Schlüsselzuweisungen vom Land",
				page: 11,
				amounts: [4_800_000, 4_100_000, 4_350_000, 0],
			},
			{ item: "4162001", label: "", page: 11, amounts: [790_000, 500_000, 600_000, 0] },
		]);
		// Row 4 total = 1,120,000; items sum = 1,119,998 -> +2 EUR cent-rounding diff (within 0.5/item? 4 items -> max 2 EUR!).
		setItems(4, [
			{ item: "4321000", label: "Benutzungsgebühren", page: 12, amounts: [700_000, 720_000, 739_998, 0] },
			{
				item: "4311300",
				label: "Verwaltungsgebühren Bürgerbüro insbesondere P.-Ausweise",
				page: 12,
				amounts: [180_000, 180_000, 180_000, 0],
			},
			{ item: "4361000", label: "Zweckgebundene Abgaben", page: 12, amounts: [120_000, 120_000, 120_000, 0] },
			{
				item: "4371000",
				label: "Auflösung von Sonderposten aus Beiträgen",
				page: 12,
				amounts: [80_000, 80_000, 80_000, 0],
			},
		]);
		setItems(5, [
			{
				item: "4411009",
				label: "Mieterträge aus verwaltungsinterner Vermietung",
				page: 12,
				amounts: [380_000, 390_000, 370_000, 0],
			},
			{ item: "4411000", label: "Mieten und Pachten", page: 12, amounts: [50_000, 50_000, 50_000, 0] },
		]);
		setItems(6, [
			{
				item: "4482000",
				label: "Erträge aus Kostenerstattungen u. Kostenumlagen vo",
				page: 12,
				amounts: [250_000, 260_000, 260_000, 0],
			},
			{ item: "4488000", label: "Erstattungen von übrigen Bereichen", page: 12, amounts: [50_000, 50_000, 50_000, 0] },
		]);
		setItems(7, [
			{
				item: "4581000",
				label: "Erträge aus Zuschreibungen",
				page: 13,
				amounts: [200_000, 200_000, 200_000, 0],
			},
			{
				item: "4581001",
				label: "Erträge aus Zuschreibungen EÖB Korrektur",
				page: 13,
				amounts: [-200_000, -200_000, -200_000, 0],
			},
			{
				item: "4582110",
				label: "Erträge aus der Auflösung oder Herabsetzung der Pensionsrückstellung",
				page: 13,
				amounts: [60_000, 60_000, 65_000, 0],
			},
			{ item: "4599999", label: "Eigene Sonderposition Unbekannt", page: 13, amounts: [40_000, 40_000, 35_000, 0] },
		]);
		setItems(11, [
			{
				item: "5012000",
				label: "Dienstaufwendungen Arbeitnehmer",
				page: 14,
				amounts: [8_000_000, 7_000_000, 7_600_000, 0],
			},
			{
				item: "5051000",
				label: "Zuführungen zu Pensionsrückstellungen",
				page: 14,
				amounts: [1_120_045, 900_000, 1_000_000, 0],
			},
		]);
		setItems(13, [
			{
				item: "5231009",
				label: "Mietaufwand aus verwaltungsinterner Anmietung",
				page: 15,
				amounts: [3_000_000, 2_700_000, 2_900_000, 0],
			},
			{
				item: "5241000",
				label: "Bewirtschaftung der Grundstücke und baulichen Anlagen",
				page: 15,
				amounts: [2_040_000, 1_900_000, 2_000_000, 0],
			},
		]);
		setItems(14, [{ item: "5711001", label: "", page: 15, amounts: [1_120_000, 1_050_000, 1_080_000, 0] }]);
		await writeFile(acc2025Path, JSON.stringify(acc2025, null, "\t"), "utf8");

		// Also give accounts/2024.json row 6 a clean non-truncated account so /2024/einnahmen/erstattungen/
		// (accounts mode) and any plan-mode row-6 page show 2025's cut-off 4482000 ("…") ONLY in their course (M1).
		const acc2024Path = path.join(apiDir, "v1/budget/999990000000/accounts/2024.json");
		const acc2024 = JSON.parse(await readFile(acc2024Path, "utf8"));
		const acc2024Row6 = acc2024.result.find((r) => r.row === 6);
		assert.ok(acc2024Row6, "row 6 must exist in accounts/2024.json");
		acc2024Row6.items = [
			{
				item: "4488000",
				label: "Erstattungen von übrigen Bereichen",
				page: 12,
				amounts: [300_000, 300_000, 300_000, 0],
			},
		];
		await writeFile(acc2024Path, JSON.stringify(acc2024, null, "\t"), "utf8");

		// Inject a 50-character cut-off account label on a unit table so /{year}/einheit/<slug>/ and
		// /en/{year}/unit/<slug>/ are proved to mark cut labels with "…" identically to kind pages.
		const unit612Path = path.join(apiDir, "v1/budget/999990000000/plans/2026/units/produktbudget-61200.json");
		const unit612 = JSON.parse(await readFile(unit612Path, "utf8"));
		const unit612Res = unit612.tables.find(
			(tbl) => tbl.statement === "result" && tbl.lines.some((l) => l.item !== null),
		);
		assert.ok(unit612Res, "produktbudget-61200 must have a detailed result table");
		unit612Res.lines.push({
			row: 21,
			item: "5516000",
			groups: ["55"],
			label: "Zinsaufwendungen an sonstigen öffentlichen Sonderr",
			total: false,
			breakdown: false,
			page: 14,
			amounts: [0, 0, 0, 0],
		});
		await writeFile(unit612Path, JSON.stringify(unit612, null, "\t"), "utf8");

		// L5: also inject an itemless (item: null) 50-char cut-off label on a separate unit table.
		const unit111Path = path.join(apiDir, "v1/budget/999990000000/plans/2026/units/produktbudget-11101.json");
		const unit111 = JSON.parse(await readFile(unit111Path, "utf8"));
		const unit111Res = unit111.tables.find((tbl) => tbl.statement === "result");
		assert.ok(unit111Res, "produktbudget-11101 must have a result table");
		unit111Res.lines.push({
			row: 21,
			item: null,
			groups: [],
			label: "Zinsaufwendungen an sonstigen öffentlichen Sonderr",
			total: false,
			breakdown: false,
			page: 14,
			amounts: unit111Res.columns.map(() => 0),
		});
		await writeFile(unit111Path, JSON.stringify(unit111, null, "\t"), "utf8");

		await enrichApiDir(apiDir);
		buildSiteToOutDir(apiDir, distDir, popApiRoot);

		// Unit pages format cut-off 50-char labels with "…" and show the truncated-label note (one label, one form),
		// whether the row carries an account number or item: null.
		for (const unitRoutePath of [
			"/2026/einheit/produktbudget-61200/",
			"/en/2026/unit/produktbudget-61200/",
			"/2026/einheit/produktbudget-11101/",
			"/en/2026/unit/produktbudget-11101/",
		]) {
			const unitHtml = await readFile(routeToFile(distDir, unitRoutePath), "utf8");
			assert.ok(
				unitHtml.includes("Zinsaufwendungen an sonstigen öffentlichen Sonderr…"),
				`${unitRoutePath}: unit page must mark 50-char cut label with "…"`,
			);
			assert.doesNotMatch(
				unitHtml,
				/öffentlichen Sonderr(?![…])/,
				`${unitRoutePath}: unit page must not print cut-off label without "…" or guess missing words`,
			);
			assert.match(
				unitHtml,
				/data-truncated-label-note/,
				`${unitRoutePath}: unit page printing a cut-off "…" label must show the truncated-label note`,
			);
		}

		// 1. Req 1, 2, 3, 4, 5 on 2025 annual accounts (DE & EN).
		const ov25De = await readFile(routeToFile(distDir, "/2025/einnahmen/"), "utf8");
		const ov25En = await readFile(routeToFile(distDir, "/en/2025/income/"), "utf8");

		// Req 3: plain names first, official terms beside/below.
		for (const plain of [
			"Steuern",
			"Zuweisungen und Zuschüsse",
			"Gebühren und Beiträge",
			"Mieten und Verkäufe",
			"Erstattungen",
			"Sonstiges",
		]) {
			assert.ok(ov25De.includes(plain), `/2025/einnahmen/ must show plain label "${plain}"`);
		}
		assert.ok(ov25De.includes("Privatrechtliche Leistungsentgelte"), "official label must stand beside plain label");

		// Req 2: overview list carries top-account previews and links to every kind.
		assert.ok(ov25De.includes("Gemeindeanteil Einkommenssteuer"), "row 1 overview preview lists top tax account");
		assert.ok(ov25De.includes("Schlüsselzuweisungen vom Land"), "row 2 overview preview lists top grant account");
		for (const row of [1, 2, 4, 5, 6, 7]) {
			const kindRef = { row, ...OVERALL_RESULT_META[row] };
			const hrefDe = `${incomeKindRoute("de", 2025, kindRef)}#bild`;
			const hrefEn = `${incomeKindRoute("en", 2025, kindRef)}#bild`;
			assert.ok(ov25De.includes(`href="${hrefDe}"`), `/2025/einnahmen/ must link to ${hrefDe}`);
			assert.ok(ov25En.includes(`href="${hrefEn}"`), `/en/2025/income/ must link to ${hrefEn}`);
		}

		// Req 4: overview carries dominance notes for internal rent (row 5) and non-cash (row 7).
		assert.match(ov25De, /data-cash-effect-note[^>]*>[^<]*interne Verrechnung/i);
		assert.match(ov25De, /data-cash-effect-note[^>]*>[^<]*ohne Geldfluss/i);
		assert.match(ov25En, /data-cash-effect-note[^>]*>[^<]*internal charges/i);
		assert.match(ov25En, /data-cash-effect-note[^>]*>[^<]*non-cash/i);

		// Req 1, 4, 5, 8 on individual 2025 income-kind pages.
		const row2De = await readFile(routeToFile(distDir, "/2025/einnahmen/zuwendungen/"), "utf8");
		const row2En = await readFile(routeToFile(distDir, "/en/2025/income/transfers/"), "utf8");
		assert.ok(
			row2De.includes("Konto 4162001 (im Plan ohne Namen)"),
			"empty 4162001 label must show plain German fallback",
		);
		assert.ok(
			row2En.includes("Account 4162001 (unnamed in plan)"),
			"empty 4162001 label must show plain English fallback",
		);
		assert.match(row2De, /data-accounts-items-table/, "must render AccountsItemsTable");
		assert.match(row2De, /S\.\s*11/, "must show PDF page number");
		assert.match(row2De, /Fortgeschr\.\s*Plan\s*2025/, "must show updated plan column");
		assert.match(row2De, /Abweichung/, "must show difference column");

		// Row 4: cent-rounding note appears strictly once, never falsely claims exact addition, names Ergebnis 2025,
		// and CSV decodes with UTF-8 BOM and ASCII minus.
		const row4De = await readFile(routeToFile(distDir, "/2025/einnahmen/gebuehren-und-beitraege/"), "utf8");
		const roundingMatches = [...row4De.matchAll(/data-rounding-diff-note/g)];
		assert.equal(roundingMatches.length, 1, "rounding note must appear strictly once on cent-rounded table");
		const row4MainText = (row4De.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? "")
			.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "")
			.replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, "")
			.replace(/<[^>]+>/g, " ");
		assert.doesNotMatch(
			row4MainText,
			/die Zeilen ergeben zusammen diesen Betrag/i,
			"cent-rounded page must not claim rows add up to the printed total",
		);
		assert.doesNotMatch(
			row4MainText,
			/Summe der einzelnen Zeilen|sum of listed rows/i,
			"cent-rounded page must not repeat the differing row sum in the picture summary",
		);
		const roundingSentences = row4MainText
			.split(/(?<=[.!?])\s+|\s{2,}/)
			.map((s) => s.trim())
			.filter((s) => /\b(?:rundung|gerundet)/i.test(s));
		assert.equal(
			roundingSentences.length,
			1,
			`rounding must be stated once on cent-rounded page, found ${roundingSentences.length}: ${JSON.stringify(roundingSentences)}`,
		);
		assert.match(
			row4De,
			/data-rounding-diff-note[^>]*>[^<]*Ergebnis 2025/,
			"rounding note on row 4 must name Ergebnis 2025",
		);
		assert.ok(row4De.includes("Personalausweise"), "4311300 P.-Ausweise must be expanded");
		const csvMatch = row4De.match(/href="(data:text\/csv;charset=utf-8,[^"]+)"[^>]*download="([^"]+)"/i);
		assert.ok(csvMatch, "accounts items table must provide CSV data-URI download");
		const decodedCsv = decodeURIComponent(csvMatch[1].replace(/^data:text\/csv;charset=utf-8,/, ""));
		assert.ok(decodedCsv.startsWith("\uFEFF"), "CSV must start with UTF-8 BOM");
		assert.ok(decodedCsv.includes("4321000"), "CSV must include account 4321000");
		assert.ok(decodedCsv.includes("1120000"), "CSV must include printed row total");
		assert.doesNotMatch(decodedCsv, /\u2212/, "CSV must use ASCII minus, never typographic minus");

		// Row 5 & Row 6 & Row 7: internal rent note, unverified 50-char cut left as printed, unknown label kept verbatim,
		// and no contradictory "keine eigenen Zahlen" basis note when the table itself shows Fortgeschr. Plan 2025.
		const row5De = await readFile(routeToFile(distDir, "/2025/einnahmen/mieten-und-verkaeufe/"), "utf8");
		assert.ok(row5De.includes("4411009") && row5De.includes("Miete der Verwaltung an sich selbst"));
		assert.doesNotMatch(
			row5De,
			/keine eigenen Zahlen/i,
			"/2025/einnahmen/mieten-und-verkaeufe/ carries Fortgeschr. Plan 2025 in its table and must not say the plan has no figures",
		);
		assert.doesNotMatch(
			row5De,
			/data-truncated-label-note/,
			"/2025/einnahmen/mieten-und-verkaeufe/ has no cut-off label and must not show the cut-off note",
		);
		const row6De = await readFile(routeToFile(distDir, "/2025/einnahmen/erstattungen/"), "utf8");
		const row6En = await readFile(routeToFile(distDir, "/en/2025/income/reimbursements/"), "utf8");
		assert.doesNotMatch(
			row6De,
			/keine eigenen Zahlen/i,
			"/2025/einnahmen/erstattungen/ carries Fortgeschr. Plan 2025 in its table and must not say the plan has no figures",
		);
		assert.ok(
			row6De.includes("Erträge aus Kostenerstattungen u. Kostenumlagen vo…"),
			"L2: 50-character cut 4482000 label must end with '…' without guessing",
		);
		assert.match(
			row6De,
			/data-truncated-label-mark/,
			"L2: cut-off row on kind page must mark that the plan cuts the label there",
		);
		assert.match(
			row6De,
			/data-truncated-label-note[^>]*>[^<]*abgeschnitten/i,
			"L2: DE kind page must explain that labels ending in '…' are cut off in the plan",
		);
		assert.match(
			row6En,
			/data-truncated-label-note[^>]*>[^<]*cut off/i,
			"L2: EN kind page must explain that labels ending in '…' are cut off in the plan",
		);
		assert.ok(!row6De.includes("von Gemeinden und Gemeindeverbänden"), "4482000 must not guess an unverified payer");

		// Review 1 M1 (L2 in multi-year course): a kind page whose OWN year has no cut-off label
		// (e.g. /2024/einnahmen/erstattungen/ in accounts mode, or a plan-mode kind page) still prints
		// the cut-off "…" label in its multi-year course and MUST therefore carry data-truncated-label-note
		// (and every built kind page showing a cut-off "…" label must carry the note exactly once).
		const row6_24De = await readFile(routeToFile(distDir, "/2024/einnahmen/erstattungen/"), "utf8");
		const row6_24En = await readFile(routeToFile(distDir, "/en/2024/income/reimbursements/"), "utf8");
		assert.ok(
			row6_24De.includes("Erträge aus Kostenerstattungen u. Kostenumlagen vo…"),
			"M1 setup: /2024/einnahmen/erstattungen/ must render 2025's cut-off 4482000 label in its course",
		);
		assert.match(
			row6_24De,
			/data-truncated-label-note[^>]*>[^<]*abgeschnitten/i,
			"M1: /2024/einnahmen/erstattungen/ must explain the cut-off '…' label even when it appears only in the course",
		);
		assert.match(
			row6_24En,
			/data-truncated-label-note[^>]*>[^<]*cut off/i,
			"M1: /en/2024/income/reimbursements/ must explain the cut-off '…' label even when it appears only in the course",
		);
		// Walk every built non-stub income overview and income/expense kind page (actual + /plan/, DE + EN).
		// Review 1 M1 + Review 2 L2: any page printing a cut-off "…" label (table, course, or overview preview)
		// must carry data-truncated-label-note exactly once.
		const walkIncomeAndKindPages = async (dir) => {
			const out = [];
			for (const entry of await readdir(dir, { withFileTypes: true })) {
				const full = path.join(dir, entry.name);
				if (entry.isDirectory()) {
					out.push(...(await walkIncomeAndKindPages(full)));
				} else if (entry.name === "index.html") {
					const rel = `/${path.relative(distDir, dir).replaceAll(path.sep, "/")}/`;
					if (/^\/(?:en\/)?\d{4}\/(?:plan\/)?(?:einnahmen|income|ausgaben|expenses)(?:\/[^/]+)?\/$/.test(rel)) {
						out.push({ rel, full });
					}
				}
			}
			return out;
		};
		assert.ok(
			ov25De.includes("Erträge aus Kostenerstattungen u. Kostenumlagen vo…"),
			"L2 setup: /2025/einnahmen/ preview must include cut-off 4482000 label",
		);
		assert.match(
			ov25De,
			/data-truncated-label-note[^>]*>[^<]*abgeschnitten/i,
			"L2: /2025/einnahmen/ overview printing a cut-off '…' preview label must carry data-truncated-label-note",
		);
		assert.match(
			ov25En,
			/data-truncated-label-note[^>]*>[^<]*cut off/i,
			"L2: /en/2025/income/ overview printing a cut-off '…' preview label must carry data-truncated-label-note",
		);
		let checkedCourseCutPages = 0;
		for (const { rel, full } of await walkIncomeAndKindPages(distDir)) {
			const html = await readFile(full, "utf8");
			if (/http-equiv="refresh"/i.test(html.slice(0, 3000))) continue;
			const mainHtml = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? html;
			const hasCutLabel =
				/(?:von sonst|von übrig|Kostenumlagen vo|u\.\s*Gebäu|u\.\s*Steuererst|öffentlichen Sonderr)…/.test(mainHtml);
			const noteCount = [...html.matchAll(/data-truncated-label-note/g)].length;
			if (hasCutLabel) {
				checkedCourseCutPages += 1;
				assert.equal(
					noteCount,
					1,
					`M1/L2: ${rel} renders a cut-off '…' label and must carry data-truncated-label-note exactly once (found ${noteCount})`,
				);
			} else {
				assert.equal(
					noteCount,
					0,
					`M1/L2: ${rel} has no cut-off '…' label and must not carry data-truncated-label-note (found ${noteCount})`,
				);
			}
		}
		assert.ok(
			checkedCourseCutPages >= 6,
			`M1/L2: expected at least 6 built pages (2024 + 2025 kinds + 2025 overviews, DE + EN) with cut-off labels, saw ${checkedCourseCutPages}`,
		);
		const row7De = await readFile(routeToFile(distDir, "/2025/einnahmen/sonstiges/"), "utf8");
		assert.ok(row7De.includes("Eigene Sonderposition Unbekannt"), "unknown account label must stay as printed");
		assert.ok(row7De.includes("Auflösung von Rückstellungen"), "4582110 must carry non-cash note");
		assert.match(row7De, /Davon 65\s*Tsd\.\s*€ ohne Geldfluss/, "netted dominance note must show 65 Tsd. €");
		assert.doesNotMatch(row7De, /reine Buchungsposten/i, "cash-mixed kind must never say reine Buchungsposten");
		assert.doesNotMatch(row7De, /200,0\s*%|200\s*%/, "offsetting pair must never produce a > 100 % share");
		assert.ok(
			row7De.includes("4581000") && row7De.includes("4581001"),
			"printed table must keep both 4581000 and 4581001 rows",
		);

		// Req 2 (hh-income-home): every new income-kind and expense-kind page is linked from its parent page,
		// keeps the 3-entry header + year choice (no KI fragen in header), non-linked current breadcrumb,
		// 3-group footer with <p> headings, and ControlBar source jump to #quelle.
		const year25De = await readFile(routeToFile(distDir, "/2025/"), "utf8");
		const year25En = await readFile(routeToFile(distDir, "/en/2025/"), "utf8");
		for (const [parentHtml, childRoutes, locale] of [
			[
				ov25De,
				[
					"/2025/einnahmen/steuern/",
					"/2025/einnahmen/zuwendungen/",
					"/2025/einnahmen/gebuehren-und-beitraege/",
					"/2025/einnahmen/mieten-und-verkaeufe/",
					"/2025/einnahmen/erstattungen/",
					"/2025/einnahmen/sonstiges/",
				],
				"de",
			],
			[
				ov25En,
				[
					"/en/2025/income/taxes/",
					"/en/2025/income/transfers/",
					"/en/2025/income/fees-and-contributions/",
					"/en/2025/income/rents-and-sales/",
					"/en/2025/income/reimbursements/",
					"/en/2025/income/other-income/",
				],
				"en",
			],
			[
				year25De,
				["/2025/ausgaben/personal/", "/2025/ausgaben/sach-und-dienstleistungen/", "/2025/ausgaben/abschreibungen/"],
				"de",
			],
			[
				year25En,
				["/en/2025/expenses/staff/", "/en/2025/expenses/goods-and-services/", "/en/2025/expenses/depreciation/"],
				"en",
			],
		]) {
			for (const route of childRoutes) {
				assert.ok(
					parentHtml.includes(`href="${route}`) || parentHtml.includes(`href="${route}#`),
					`${route} must be linked from its parent page`,
				);
				const pageHtml = await readFile(routeToFile(distDir, route), "utf8");
				const headerHtml = pageHtml.match(/<header\b[^>]*>([\s\S]*?)<\/header>/i)?.[1] ?? "";
				assert.ok(headerHtml.length > 0, `${route}: must render <header>`);
				assert.doesNotMatch(
					headerHtml,
					/\/ki-fragen\/|\/en\/ask-ai\/|KI fragen|Ask AI/i,
					`${route}: header must never carry KI fragen / Ask AI`,
				);
				const desktopNav =
					headerHtml.match(/<nav\b[^>]*class="[^"]*nav-links[^"]*"[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "";
				const navLabels = [...desktopNav.matchAll(/<a\b[^>]*>([\s\S]*?)<\/a>/gi)].map((m) =>
					m[1].replace(/<[^>]+>/g, "").trim(),
				);
				assert.deepEqual(
					navLabels,
					locale === "de"
						? ["Start", "Aufgaben A–Z", "Über die Jahre", "Häufige Fragen"]
						: ["Home", "Tasks A–Z", "Over the years", "Common questions"],
					`${route} (${locale}): header main nav must hold the exact 4 entries`,
				);
				assert.match(headerHtml, /class="[^"]*plan-years/, `${route}: header must include year choice`);
				const trailHtml = pageHtml.match(/<nav\b[^>]*class="[^"]*trail[^"]*"[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "";
				assert.match(
					trailHtml,
					/<span\b[^>]*aria-current="page"[^>]*>/i,
					`${route}: breadcrumb last entry must be plain text with aria-current="page"`,
				);
				const footerHtml = pageHtml.match(/<footer\b[^>]*>([\s\S]*?)<\/footer>/i)?.[1] ?? "";
				assert.doesNotMatch(footerHtml, /<h2\b/i, `${route}: footer must use <p> group labels, never <h2>`);
				const footerGroups = [...footerHtml.matchAll(/<ul\b[^>]*aria-labelledby=/gi)].length;
				assert.equal(footerGroups, 3, `${route}: footer must hold 3 labelled navigation groups`);
				assert.match(
					pageHtml,
					/data-source-jump[^>]*href="#quelle"|href="#quelle"[^>]*data-source-jump/i,
					`${route}: ControlBar must include source jump to #quelle`,
				);
				assert.match(pageHtml, /id="quelle"/, `${route}: page must carry #quelle target for source jump`);
			}
		}
		const ov2025De = await readFile(routeToFile(distDir, "/2025/einnahmen/"), "utf8");
		assert.doesNotMatch(
			ov2025De,
			/reine Buchungsposten/i,
			"overview must not mark cash-mixed kind as reine Buchungsposten",
		);
		assert.ok(
			!ov2025De.includes("Erträge aus Zuschreibungen 200"),
			"overview preview must not lead with zero-netted 4581000 pair",
		);

		// 2. Req 6: annual-accounts expense kinds linked from /2025/ (flow + AccountsKinds) and open cleanly.
		const year2025De = await readFile(routeToFile(distDir, "/2025/"), "utf8");
		const year2025En = await readFile(routeToFile(distDir, "/en/2025/"), "utf8");
		for (const row of [11, 13, 14]) {
			const kindRef = { row, ...OVERALL_RESULT_META[row] };
			const expDe = `${expenseKindRoute("de", 2025, kindRef)}#bild`;
			const expEn = `${expenseKindRoute("en", 2025, kindRef)}#bild`;
			assert.ok(year2025De.includes(`href="${expDe}"`), `/2025/ must link to ${expDe}`);
			assert.ok(year2025En.includes(`href="${expEn}"`), `/en/2025/ must link to ${expEn}`);
		}
		const exp13De = await readFile(
			routeToFile(distDir, expenseKindRoute("de", 2025, { row: 13, ...OVERALL_RESULT_META[13] })),
			"utf8",
		);
		assert.ok(exp13De.includes("5231009") && exp13De.includes("Miete der Verwaltung an sich selbst"));
		assert.match(exp13De, /data-accounts-items-table/);
		const exp14De = await readFile(
			routeToFile(distDir, expenseKindRoute("de", 2025, { row: 14, ...OVERALL_RESULT_META[14] })),
			"utf8",
		);
		assert.ok(
			exp14De.includes("Konto 5711001 (im Plan ohne Namen)"),
			"empty expense account 5711001 must show fallback",
		);
		assert.equal(extractRingCentreExact(exp13De), 4_900_000);

		// 3. Req 7: glossary entries + 2019 switchover note on / and /verlauf/aufgabe/ (DE & EN).
		for (const [glRoute, homeRoute, trendRoute] of [
			["/glossar/", "/", "/verlauf/aufgabe/"],
			["/en/glossary/", "/en/", "/en/trend/task/"],
		]) {
			const glHtml = await readFile(routeToFile(distDir, glRoute), "utf8");
			assert.ok(
				glHtml.includes('id="doppik"') && glHtml.includes('id="kameralistik"'),
				`${glRoute} must hold both ids`,
			);
			const homeHtml = await readFile(routeToFile(distDir, homeRoute), "utf8");
			const trendHtml = await readFile(routeToFile(distDir, trendRoute), "utf8");
			for (const [label, html] of [
				[homeRoute, homeHtml],
				[trendRoute, trendHtml],
			]) {
				assert.match(html, /data-accounting-switch-note/, `${label} must render accounting switchover note`);
				assert.ok(html.includes("2019"), `${label} switchover note must name 2019`);
				assert.ok(
					html.includes("#kameralistik") && html.includes("#doppik"),
					`${label} must link both terms to glossary`,
				);
			}
		}
		const glJson = JSON.parse(await readFile(path.join(distDir, "glossar.json"), "utf8"));
		assert.ok(glJson.terms.some((item) => item.id === "doppik"));
		assert.ok(glJson.terms.some((item) => item.id === "kameralistik"));

		// 4. Whole-budget invariant: discover EVERY built income overview route (DE & EN, default & plan)
		// from distDir (no hard-coded year list or silent skips) and verify every kind page matches to the euro.
		async function findOverviewRoutes(dir, base = dir) {
			const found = [];
			for (const entry of await readdir(dir, { withFileTypes: true })) {
				const full = path.join(dir, entry.name);
				if (entry.isDirectory()) {
					found.push(...(await findOverviewRoutes(full, base)));
				} else if (entry.isFile() && entry.name === "index.html") {
					const rel = path.relative(base, full).split(path.sep).join("/");
					if (/^(?:en\/)?\d{4}\/(?:plan\/)?(?:einnahmen|income)\/index\.html$/.test(rel)) {
						found.push(`/${rel.replace(/index\.html$/, "")}`);
					}
				}
			}
			return found.sort();
		}
		const builtOverviewRoutes = await findOverviewRoutes(distDir);
		assert.ok(
			builtOverviewRoutes.length >= 6,
			`expected >= 6 built income overview routes, got ${builtOverviewRoutes.length}`,
		);
		let checkedPairs = 0;
		for (const prefix of builtOverviewRoutes) {
			const ovHtml = await readFile(routeToFile(distDir, prefix), "utf8");
			if (/http-equiv="refresh"/i.test(ovHtml)) continue;
			for (const m of ovHtml.matchAll(/<li\b[^>]*data-seg="[^"]*"[^>]*>([\s\S]*?)<\/li>/gi)) {
				const block = m[1];
				const hrefM = block.match(/href="([^"]+\/(?:einnahmen|income)\/([^/"#]+)\/[^"]*)"/i);
				const amtM = block.match(/class="bar-amount[^"]*"[^>]*title="([^"]+)"/i);
				if (!hrefM || !amtM) continue;
				const ovAmt = parseExactEuro(amtM[1]);
				const kindHtml = await readFile(routeToFile(distDir, `${prefix}${hrefM[2]}/`), "utf8");
				if (/http-equiv="refresh"/i.test(kindHtml)) continue;
				const kindAmt = extractRingCentreExact(kindHtml);
				assert.equal(
					kindAmt,
					ovAmt,
					`${prefix}${hrefM[2]}/ centre figure (${kindAmt}) must equal overview figure (${ovAmt})`,
				);
				assert.doesNotMatch(kindHtml, /Der gesamte Haushalt weist hier/);
				checkedPairs += 1;
			}
		}
		assert.ok(checkedPairs >= 16, `expected >= 16 DE+EN overview<->kind pairs checked, got ${checkedPairs}`);

		// 5. Live Chromium CDP verification (zero ring ellipses at 320/375/768/1280 px, keyboard/a11y/print/overflow).
		const chromeBin = findHeadlessChrome();
		if (!chromeBin) {
			t.skip("Headless Chromium not available");
			return;
		}
		const srv = await startDistServer(distDir);
		const browser = await launchCdpBrowser(chromeBin);
		try {
			const overviewRoutes = ["/2025/einnahmen/", "/en/2025/income/", "/2026/einnahmen/", "/en/2026/income/"];
			const detailRoutes = [
				"/2025/einnahmen/steuern/",
				"/2025/einnahmen/mieten-und-verkaeufe/",
				"/2025/ausgaben/sach-und-dienstleistungen/",
				"/2026/einnahmen/zuwendungen/",
			];

			for (const route of [...overviewRoutes, ...detailRoutes]) {
				const isOverview = overviewRoutes.includes(route);
				for (const width of [320, 375, 768, 1280]) {
					await browser.setViewport(width, 812);
					await browser.goto(`${srv.origin}${route}`);
					const check = await browser.eval(`(() => {
						const sw = document.documentElement.scrollWidth;
						const cw = document.documentElement.clientWidth;
						const svgLabels = [];
						for (const el of document.querySelectorAll("svg text.ring-label")) {
							const txt = (el.textContent || "").replace(/\\s+/g, " ").trim();
							if (txt) svgLabels.push(txt);
						}
						const centreTexts = [];
						const centre = document.querySelector(".ring-centre");
						if (centre) {
							const walker = document.createTreeWalker(centre, NodeFilter.SHOW_TEXT);
							let node;
							while ((node = walker.nextNode())) {
								const parentEl = node.parentElement;
								if (!parentEl || parentEl.closest(".sr-only")) continue;
								const rect = parentEl.getBoundingClientRect();
								if (rect.width <= 0 || rect.height <= 0) continue;
								if (getComputedStyle(parentEl).display === "none") continue;
								const txt = (node.nodeValue || "").replace(/\\s+/g, " ").trim();
								if (txt) centreTexts.push({ cls: parentEl.closest("a") ? "parent" : "centre", txt });
							}
						}
						const tableWraps = [...document.querySelectorAll(".table-wrap")].map((el) => ({
							tabindex: el.getAttribute("tabindex"),
							ariaLabel: el.getAttribute("aria-label"),
						}));
						return { sw, cw, svgLabels, centreTexts, tableWraps };
					})()`);
					assert.ok(
						check.sw <= check.cw,
						`${route} @ ${width}px must not overflow horizontally (${check.sw} > ${check.cw})`,
					);
					// No SVG ring label or visible ring-centre / parent label may end in an ellipsis from 320 px up.
					const minLabels = isOverview ? 4 : 2;
					assert.ok(
						check.svgLabels.length >= minLabels,
						`${route} @ ${width}px must render >= ${minLabels} ring labels (got ${check.svgLabels.length})`,
					);
					for (const lbl of check.svgLabels) {
						assert.equal(
							lbl.includes("…") || lbl.endsWith("..."),
							false,
							`${route} @ ${width}px SVG ring label "${lbl}" must not end in an ellipsis`,
						);
					}
					assert.ok(check.centreTexts.length >= 2, `${route} @ ${width}px must render visible ring-centre text`);
					for (const c of check.centreTexts) {
						assert.equal(
							c.txt.includes("…") || c.txt.endsWith("..."),
							false,
							`${route} @ ${width}px ring ${c.cls} label "${c.txt}" must not end in an ellipsis`,
						);
					}
					for (const wrap of check.tableWraps) {
						assert.equal(wrap.tabindex, "0", `${route}: .table-wrap must be keyboard-focusable (tabindex="0")`);
						assert.ok(wrap.ariaLabel && wrap.ariaLabel.length > 0, `${route}: .table-wrap needs accessible aria-label`);
					}
				}
			}

			// Verify print media CSS hides .csv-bar and disables overflow clipping on .table-wrap (Req 8).
			await browser.setViewport(1280, 812);
			await browser.goto(`${srv.origin}/2025/einnahmen/mieten-und-verkaeufe/`);
			await browser.send("Emulation.setEmulatedMedia", { media: "print" });
			const printState = await browser.eval(`(() => {
				const csvBar = document.querySelector(".csv-bar");
				const wrap = document.querySelector("[data-accounts-items-table] .table-wrap");
				return {
					csvDisplay: csvBar ? getComputedStyle(csvBar).display : null,
					wrapOverflowX: wrap ? getComputedStyle(wrap).overflowX : null,
				};
			})()`);
			assert.equal(printState.csvDisplay, "none", "Req 8: .csv-bar must be hidden in print media");
			assert.equal(printState.wrapOverflowX, "visible", "Req 8: .table-wrap must un-scroll in print media");
		} finally {
			await browser.close();
			await srv.close();
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 2 M2: accounts-year income-kind page renders cash_effect_dominance and check from getIncome instead of recomputing from accounts items", async () => {
	const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-m2-income-api-"));
	const apiCopy = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");

	try {
		await cp(accountsApiRoot, apiCopy, { recursive: true });
		const inc2024Path = path.join(apiCopy, "v1/budget/999990000000/income/2024.json");
		const inc2024 = JSON.parse(await readFile(inc2024Path, "utf8"));
		const taxesKind = inc2024.default.kinds.find((k) => k.slug_en === "taxes");
		assert.ok(taxesKind, "fixture-accounts income/2024.json must contain taxes kind");
		// Inject API dominance verdict & check gap that differ from what accounts/2024.json items compute locally.
		taxesKind.cash_effect_dominance = {
			kind: "internal",
			internal_amount_eur: 9_000_000,
			non_cash_amount_eur: 0,
			total_affected_amount_eur: 9_000_000,
			is_all_non_cash: false,
			reason_codes: [],
		};
		taxesKind.check = {
			status: "rounding",
			accounts_sum_eur: 11_501_199,
			printed_row_eur: 11_501_200,
			gap_eur: 1,
			unreported_count: 0,
		};
		await writeFile(inc2024Path, JSON.stringify(inc2024, null, 2), "utf8");

		buildSiteToOutDir(apiCopy, distDir);
		const html = await readFile(path.join(distDir, "2024/einnahmen/steuern/index.html"), "utf8");
		assert.match(
			html,
			/9,0[\s\u00a0]*Mio\.[\s\u00a0]*€[\s\S]*interne Verrechnung/i,
			"accounts-year income-kind page must display cash_effect_dominance from getIncome",
		);
		assert.match(
			html,
			/Rundung|11\.501\.199/,
			"accounts-year income-kind page must reflect the check difference from getIncome",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 3 M1: prepareAccountsIncomeKindView and prepareIncomeOverviewExplorer divide by positive sums so positive shares stay <= 100 % and ring agrees with list", () => {
	const kindWithNegative = {
		row: 7,
		label: "Sonstige ordentliche Erträge",
		sign: 1,
		block: "ordinary_income",
		total: false,
		plain_de: "Sonstiges",
		plain_en: "Other",
		slug_de: "sonstiges",
		slug_en: "other-income",
		amount_eur: 400,
		has_drilldown: true,
		breakdown_source: "accounts",
		accounts: [
			{
				unit_slug: null,
				unit_code: null,
				unit_name: null,
				row: 7,
				item: "4511000",
				label: "Konzessionsabgaben",
				display_label: "Konzessionsabgaben",
				label_truncated: false,
				cash_effect: null,
				cash_effect_code: null,
				chart_source: null,
				amount_eur: 800,
				page: 13,
				is_row_fallback: false,
			},
			{
				unit_slug: null,
				unit_code: null,
				unit_name: null,
				row: 7,
				item: "4561000",
				label: "Bußgelder",
				display_label: "Bußgelder",
				label_truncated: false,
				cash_effect: null,
				cash_effect_code: null,
				chart_source: null,
				amount_eur: 500,
				page: 13,
				is_row_fallback: false,
			},
			{
				unit_slug: null,
				unit_code: null,
				unit_name: null,
				row: 7,
				item: "4591000",
				label: "Korrektur Vorjahr",
				display_label: "Korrektur Vorjahr",
				label_truncated: false,
				cash_effect: null,
				cash_effect_code: null,
				chart_source: null,
				amount_eur: -900,
				page: 13,
				is_row_fallback: false,
			},
		],
		other_units: [],
		other_units_sum_eur: 0,
		unallocated_amount_eur: null,
		dropped_original_accounts: [],
		all_dropped_original_accounts: [],
		dropped_supplement_number: null,
		check: { status: "exact", accounts_sum_eur: 400, printed_row_eur: 400, gap_eur: 0, unreported_count: 0 },
		sources: [],
		tax_overview_source: null,
		netted_accounts: [
			{
				item: "4511000",
				label: "Konzessionsabgaben",
				display_label: "Konzessionsabgaben",
				label_truncated: false,
				cash_effect: null,
				cash_effect_code: null,
				chart_source: null,
				amount_eur: 800,
				merged_items: ["4511000"],
			},
			{
				item: "4561000",
				label: "Bußgelder",
				display_label: "Bußgelder",
				label_truncated: false,
				cash_effect: null,
				cash_effect_code: null,
				chart_source: null,
				amount_eur: 500,
				merged_items: ["4561000"],
			},
			{
				item: "4591000",
				label: "Korrektur Vorjahr",
				display_label: "Korrektur Vorjahr",
				label_truncated: false,
				cash_effect: null,
				cash_effect_code: null,
				chart_source: null,
				amount_eur: -900,
				merged_items: ["4591000"],
			},
		],
		course_accounts: [],
		dropped_course_accounts: [],
		cash_effect_dominance: null,
		dropped_original_total_eur: null,
		positive_netted_sum_eur: 1_300,
	};
	const negOverviewKind = {
		...kindWithNegative,
		row: 8,
		label: "Aktivierte Eigenleistungen",
		plain_de: "Eigenleistungen",
		plain_en: "Own work",
		slug_de: "eigenleistungen",
		slug_en: "own-work",
		amount_eur: -400,
		has_drilldown: false,
		accounts: [],
		netted_accounts: [],
		positive_netted_sum_eur: null,
	};
	const taxOverviewKind = {
		...kindWithNegative,
		row: 1,
		label: "Steuern und ähnliche Abgaben",
		plain_de: "Steuern",
		plain_en: "Taxes",
		slug_de: "steuern",
		slug_en: "taxes",
		amount_eur: 900,
		accounts: [],
		netted_accounts: [],
		positive_netted_sum_eur: null,
	};
	const incomeView = {
		source_basis: "accounts",
		source_plan_year: null,
		column_role: "actual",
		is_accounts_only: true,
		printed_total_eur: 900,
		total_reported_eur: 900,
		positive_kinds_sum_eur: 1_300,
		kinds: [taxOverviewKind, kindWithNegative, negOverviewKind],
		drilldown_slugs_en: ["other-income"],
		general_finance_unit_slugs: [],
		levies: null,
	};

	const prepared = prepareAccountsIncomeKindView({
		incomeView,
		kind: kindWithNegative,
		fiscalYear: 2023,
		locale: "de",
	});
	const posRowSum = prepared.explorer.rows.filter((r) => r.share > 0).reduce((s, r) => s + r.share, 0);
	assert.ok(posRowSum <= 1.0001, `positive list shares must sum to <= 100 %, got ${(posRowSum * 100).toFixed(2)} %`);
	assert.equal(prepared.explorer.segments[0].shareLabel, prepared.explorer.rows[0].shareLabel);
	assert.equal(prepared.explorer.segments[1].shareLabel, prepared.explorer.rows[1].shareLabel);
	assert.equal(prepared.explorer.segments[0].shareLabel, "62\u00a0%");
	assert.equal(prepared.explorer.segments[1].shareLabel, "38\u00a0%");
	// hh-ui-ring Review 1 F1: answer sentence must never state positive-base share "von" net total when negative rows exist.
	assert.ok(prepared.explorer.answerSentence, "expected answerSentence on negative-row income kind");
	assert.doesNotMatch(
		prepared.explorer.answerSentence.text,
		/\d+\s*(?:\u00a0)?%\s+von\b/i,
		`F1: kind sentence must not print positive-base share "von" net total: ${prepared.explorer.answerSentence.text}`,
	);
	assert.ok(
		prepared.explorer.answerSentence.text.includes("Konzessionsabgaben") &&
			prepared.explorer.answerSentence.text.includes("800") &&
			prepared.explorer.answerSentence.text.includes("400"),
		`F1: kind sentence must state top amount and net total: ${prepared.explorer.answerSentence.text}`,
	);

	const ov = prepareIncomeOverviewExplorer({
		incomeView,
		locale: "de",
		fiscalYear: 2023,
		isActual: true,
		subpageView: "default",
	});
	const ovPosSum = ov.segments.reduce((s, seg) => s + seg.share, 0);
	assert.ok(ovPosSum <= 1.0001, `overview ring shares must sum to <= 100 %, got ${(ovPosSum * 100).toFixed(2)} %`);
	assert.equal(ov.segments[0].shareLabel, "69\u00a0%");
	assert.equal(ov.segments[1].shareLabel, "31\u00a0%");
	assert.ok(ov.answerSentence, "expected answerSentence on negative-row income overview");
	assert.doesNotMatch(
		ov.answerSentence.text,
		/\d+\s*(?:\u00a0)?%\s+von\b/i,
		`F1: overview sentence must not print positive-base share "von" net total: ${ov.answerSentence.text}`,
	);
	assert.ok(
		ov.answerSentence.text.includes("Steuern") && ov.answerSentence.text.includes("900"),
		`F1: overview sentence must state Steuern and 900 €: ${ov.answerSentence.text}`,
	);
});

test("M1: prepareIncomeKindExplorer uses positive_parts_sum_eur including other_units so parts under 2 % stay in Übrige", () => {
	const planKind = {
		row: 2,
		block: "ordinary_income",
		label: "Zuwendungen und allgemeine Umlagen",
		plain_de: "Zuweisungen & Zuschüsse",
		plain_en: "Grants & transfers",
		slug_de: "zuwendungen",
		slug_en: "transfers",
		amount_eur: 1_000_000,
		plan_amount_eur: null,
		has_drilldown: true,
		breakdown_source: "plan_unit",
		accounts: [
			{
				unit_slug: "steuern-61100",
				unit_code: "6.1.1",
				unit_name: "Steuern",
				row: 2,
				item: "4111000",
				label: "Schlüsselzuweisung vom Land",
				display_label: "Schlüsselzuweisung vom Land",
				label_truncated: false,
				cash_effect: null,
				cash_effect_code: null,
				chart_source: null,
				amount_eur: 100_000,
				page: 12,
				is_row_fallback: false,
			},
		],
		other_units: [
			{ unit_slug: "kita-36500", unit_code: "3.6.5", unit_name: "KiTa Groß", amount_eur: 840_000 },
			{ unit_slug: "u-19k", unit_code: "2.1.1", unit_name: "Einheit 19k", amount_eur: 19_000 },
			{ unit_slug: "u-17k", unit_code: "2.1.2", unit_name: "Einheit 17k", amount_eur: 17_000 },
			{ unit_slug: "u-14k", unit_code: "2.1.3", unit_name: "Einheit 14k", amount_eur: 14_000 },
			{ unit_slug: "u-10k", unit_code: "2.1.4", unit_name: "Einheit 10k", amount_eur: 10_000 },
		],
		unallocated_amount_eur: null,
		check: {
			status: "exact",
			accounts_sum_eur: 100_000,
			printed_row_eur: 100_000,
			gap_eur: 0,
			unreported_count: 0,
		},
		sources: [{ slug: "steuern-61100", code: "6.1.1", name: "Steuern", pages: [12] }],
		tax_overview_source: null,
		dropped_original_accounts: [],
		all_dropped_original_accounts: [],
		dropped_supplement_number: null,
		netted_accounts: [
			{
				item: "4111000",
				label: "Schlüsselzuweisung vom Land",
				display_label: "Schlüsselzuweisung vom Land",
				label_truncated: false,
				cash_effect: null,
				cash_effect_code: null,
				chart_source: null,
				amount_eur: 100_000,
				merged_items: ["4111000"],
			},
		],
		course_accounts: [],
		dropped_course_accounts: [],
		cash_effect_dominance: null,
		dropped_original_total_eur: null,
		positive_netted_sum_eur: 100_000,
		positive_parts_sum_eur: 1_000_000,
	};
	const incomeView = {
		source_basis: "plan",
		source_plan_year: 2026,
		column_role: "plan",
		is_accounts_only: false,
		printed_total_eur: 1_000_000,
		total_reported_eur: 1_000_000,
		positive_kinds_sum_eur: 1_000_000,
		kinds: [planKind],
		drilldown_slugs_en: ["transfers"],
		general_finance_unit_slugs: ["steuern-61100"],
		levies: null,
	};

	const explorer = prepareIncomeKindExplorer({
		kind: planKind,
		kindLabel: "Zuweisungen & Zuschüsse",
		incomeView,
		locale: "de",
		fiscalYear: 2026,
		rootView: "default",
		subpageView: "default",
	});
	assert.equal(
		explorer.segments.length,
		2,
		`only parts >= 2 % of 1,000,000 EUR (840k and 100k) may get own segments, got ${explorer.segments.map((s) => `${s.label}=${s.amountExact}`).join(", ")}`,
	);
	for (const seg of explorer.segments) {
		assert.ok(seg.share >= 0.02, `segment ${seg.label} has share ${seg.share} < 2 %`);
	}
	assert.ok(explorer.otherSliceGroup, "four parts under 2 % must fold into Übrige");
	assert.equal(explorer.otherSliceGroup.count, 4);
	assert.deepEqual(explorer.otherSliceGroup.values, [19_000, 17_000, 14_000, 10_000]);
	assert.equal(
		explorer.otherSliceGroup.values.reduce((a, b) => a + b, 0),
		60_000,
	);
});
