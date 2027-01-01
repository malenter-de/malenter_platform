// Tests for `/entwicklung/` & `/en/development/` ("<Municipality> since <firstYear>"),
// `/statistik/` documented breaks and combined state-statistics + bylaw tax rates,
// shared year-axis alignment across all four charts, break guards, explicit gaps,
// cross-links, glossary, `/daten/`, `llms.txt`, compact briefs, dark mode, print,
// 320 px layout, and axe-core accessibility.

import assert from "node:assert/strict";
import { access, cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { parse as parseToml } from "smol-toml";
import { loadAxeCoreSource } from "web-shared/testing/axe";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { glossaryTermIds } from "../src/i18n/routes.ts";
import { renderCompactBriefs } from "../src/lib/compact-brief.ts";
import {
	prepareDevelopmentPageModel,
	SHARED_CHART_WIDTH,
	SHARED_PAD_LEFT,
	SHARED_PAD_RIGHT,
} from "../src/lib/development.ts";
import { buildCombinedTaxRates, prepareFinanceStatsPageModel } from "../src/lib/finance-stats.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";
import { buildSyntheticFinanceStats, buildSyntheticPopulation } from "./helpers/finance-stats.mjs";
import { buildSyntheticSeries } from "./helpers/series.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture-taxes/api");
const popFixtureApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const statsFixturePath = path.join(pkgRoot, "tests/fixture/finanzstatistik/api/v1/finance-stats/999990000000.json");
const popFixturePath = path.join(pkgRoot, "tests/fixture/population/api/v1/population/999990000000.json");

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

function decodeDataCsv(href) {
	const prefix = "data:text/csv;charset=utf-8,";
	assert.ok(href.startsWith(prefix), `expected CSV data URI, got ${href.slice(0, 40)}`);
	const text = decodeURIComponent(href.slice(prefix.length));
	assert.ok(text.startsWith("\uFEFF"), "CSV must start with UTF-8 BOM");
	return text.slice(1);
}

/** Build a rich multi-source finance-stats fixture carrying breaks, gaps, taxes from 2004, and bylaw rates to 2026. */
async function buildRichStatsFixture(baseArs = "999990000000", baseName = "Musterhausen") {
	const base = JSON.parse(await readFile(statsFixturePath, "utf8"));
	const copy = structuredClone(base);
	copy.area = { ars: baseArs, name: baseName };
	copy.sources.push(
		{
			key: "sh_real_tax_comparison",
			title: "Realsteuervergleich der Gemeinden in Schleswig-Holstein",
			publisher: "Statistikamt Nord",
			address: "https://example.org/realsteuern",
			licence: "DL-DE-BY-2.0",
		},
		{
			key: "municipality_budget_bylaws",
			title: "Haushaltssatzungen der Gemeinde",
			publisher: baseName,
			address: "https://example.org/satzungen",
			licence: "CC-BY-4.0",
		},
	);

	// Replace debt_core_total to span 2009..2024 with a 2021 gap and 2010/2016/2019 breaks.
	const debtBreaks = [
		{
			fiscal_year: 2010,
			kind: "definition",
			text_de: "Ab 2010 umfasst der erweiterte Schuldenbegriff auch Kassenkredite.",
			text_en: "From 2010 onward, the expanded debt definition includes cash credits.",
		},
		{
			fiscal_year: 2016,
			kind: "definition",
			text_de: "Ab 2016 zählen auch Verbindlichkeiten aus Einheitskassen mit.",
			text_en: "From 2016 onward, shared cash-office liabilities are included.",
		},
		{
			fiscal_year: 2019,
			kind: "definition",
			text_de: "Ab 2019 zählen Verbindlichkeiten des Kassenführers nicht mehr als Kassenkredite.",
			text_en: "From 2019 onward, cash-office operator liabilities are no longer counted as cash credits.",
		},
	];
	const debtTotal = copy.indicators.find((i) => i.code === "debt_core_total");
	if (debtTotal) {
		debtTotal.breaks = debtBreaks;
		debtTotal.values = [
			{ fiscal_year: 2009, value: 4000000 },
			{ fiscal_year: 2010, value: 5300000 },
			{ fiscal_year: 2011, value: 5900000 },
			{ fiscal_year: 2012, value: 6400000 },
			{ fiscal_year: 2013, value: 7000000 },
			{ fiscal_year: 2014, value: 7600000 },
			{ fiscal_year: 2015, value: 8100000 },
			{ fiscal_year: 2016, value: 9400000 },
			{ fiscal_year: 2017, value: 10300000 },
			{ fiscal_year: 2018, value: 11200000 },
			{ fiscal_year: 2019, value: 10500000 },
			{ fiscal_year: 2020, value: 11800000 },
			// 2021 deliberately missing (gap -> "fehlt" / "missing", never 0)
			{ fiscal_year: 2022, value: 12100000 },
			{ fiscal_year: 2023, value: 13400000 },
			{ fiscal_year: 2024, value: 14200000 },
		];
	}
	const debtPerRes = copy.indicators.find((i) => i.code === "debt_core_per_resident");
	if (debtPerRes) {
		debtPerRes.breaks = [
			...debtBreaks,
			{
				fiscal_year: 2024,
				kind: "population_basis",
				text_de: "Ab 2024 beruhen Pro-Kopf-Werte auf dem Zensus 2022.",
				text_en: "From 2024 onward, per-resident values use the 2022 census.",
			},
		];
		debtPerRes.values = [
			{ fiscal_year: 2009, value: 420 },
			{ fiscal_year: 2010, value: 550 },
			{ fiscal_year: 2019, value: 1090 },
			{ fiscal_year: 2020, value: 1210 },
			// 2021 gap
			{ fiscal_year: 2022, value: 1250 },
			{ fiscal_year: 2023, value: 1380 },
			{ fiscal_year: 2024, value: 1465 },
		];
	}
	const wegDebt = copy.indicators.find((i) => i.code === "wegweiser_debt_core_per_resident");
	if (wegDebt) {
		wegDebt.breaks = [
			debtBreaks[0],
			{
				fiscal_year: 2013,
				kind: "population_basis",
				text_de: "Ab 2013 beruhen Pro-Kopf-Werte auf dem Zensus 2011.",
				text_en: "From 2013 onward, per-resident values use the 2011 census.",
			},
			{
				fiscal_year: 2022,
				kind: "population_basis",
				text_de: "Ab 2022 beruhen Pro-Kopf-Werte auf dem Zensus 2022.",
				text_en: "From 2022 onward, per-resident values use the 2022 census.",
			},
		];
	}

	const kgPerRes = copy.indicators.find((i) => i.code === "key_grants_per_resident");
	const levyPerRes = copy.indicators.find((i) => i.code === "municipal_association_levy_per_resident");
	const wegCensusBreaks = [
		{
			fiscal_year: 2013,
			kind: "population_basis",
			text_de: "Ab 2013 beruhen Pro-Kopf-Werte auf dem Zensus 2011.",
			text_en: "From 2013 onward, per-resident values use the 2011 census.",
		},
		{
			fiscal_year: 2022,
			kind: "population_basis",
			text_de: "Ab 2022 beruhen Pro-Kopf-Werte auf dem Zensus 2022.",
			text_en: "From 2022 onward, per-resident values use the 2022 census.",
		},
	];
	if (kgPerRes) kgPerRes.breaks = wegCensusBreaks;
	if (levyPerRes) levyPerRes.breaks = wegCensusBreaks;

	const years2004to2024 = Array.from({ length: 21 }, (_, idx) => 2004 + idx);
	const years2012to2024 = Array.from({ length: 13 }, (_, idx) => 2012 + idx);
	const years2020to2026 = [2020, 2021, 2022, 2023, 2024, 2025, 2026];

	const rate2025Break = [
		{
			fiscal_year: 2025,
			kind: "definition",
			text_de:
				"2025 stiegen die Hebesätze der Grundsteuer A von 380 auf 540 Prozent und der Grundsteuer B von 425 auf 600 Prozent. Im selben Jahr wirkte die Grundsteuerreform.",
			text_en:
				"In 2025, the property tax A rate rose from 380 to 540 percent and the property tax B rate from 425 to 600 percent. The property tax reform took effect in the same year.",
		},
	];

	copy.indicators.push(
		{
			code: "property_tax_b_revenue",
			label_de: "Grundsteuer B – Istaufkommen",
			label_en: "Property tax B revenue",
			unit: "EUR",
			source_key: "sh_real_tax_comparison",
			source_wording: "Realsteuervergleich",
			values: years2004to2024.map((y, i) => ({ fiscal_year: y, value: 900000 + i * 50000 })),
		},
		{
			code: "trade_tax_revenue",
			label_de: "Gewerbesteuer – Istaufkommen",
			label_en: "Trade tax revenue",
			unit: "EUR",
			source_key: "sh_real_tax_comparison",
			source_wording: "Realsteuervergleich",
			values: years2004to2024.map((y, i) => ({ fiscal_year: y, value: 1100000 + i * 60000 })),
		},
		{
			code: "shared_taxes_share",
			label_de: "Gemeindeanteil Einkommen- und Umsatzsteuer",
			label_en: "Municipal share of income and turnover tax",
			unit: "EUR",
			source_key: "sh_real_tax_comparison",
			source_wording: "Realsteuervergleich",
			values: years2004to2024.map((y, i) => ({ fiscal_year: y, value: 2200000 + i * 140000 })),
		},
		{
			code: "income_tax_share",
			label_de: "Gemeindeanteil an der Einkommensteuer",
			label_en: "Municipal share of income tax",
			unit: "EUR",
			source_key: "sh_real_tax_comparison",
			source_wording: "Realsteuervergleich",
			values: years2012to2024.map((y, i) => ({ fiscal_year: y, value: 3000000 + i * 130000 })),
		},
		{
			code: "turnover_tax_share",
			label_de: "Gemeindeanteil an der Umsatzsteuer",
			label_en: "Municipal share of turnover tax",
			unit: "EUR",
			source_key: "sh_real_tax_comparison",
			source_wording: "Realsteuervergleich",
			values: years2012to2024.map((y, i) => ({ fiscal_year: y, value: 320000 + i * 15000 })),
		},
		{
			code: "property_tax_a_rate",
			label_de: "Hebesatz Grundsteuer A",
			label_en: "Property tax A rate",
			unit: "percent",
			source_key: "sh_real_tax_comparison",
			source_wording: "Realsteuervergleich",
			values: years2004to2024.map((y) => ({ fiscal_year: y, value: y >= 2020 ? 380 : 320 })),
		},
		{
			code: "property_tax_b_rate",
			label_de: "Hebesatz Grundsteuer B",
			label_en: "Property tax B rate",
			unit: "percent",
			source_key: "sh_real_tax_comparison",
			source_wording: "Realsteuervergleich",
			values: years2004to2024.map((y) => ({ fiscal_year: y, value: y >= 2020 ? 425 : 360 })),
		},
		{
			code: "trade_tax_rate",
			label_de: "Hebesatz Gewerbesteuer",
			label_en: "Trade tax rate",
			unit: "percent",
			source_key: "sh_real_tax_comparison",
			source_wording: "Realsteuervergleich",
			values: years2004to2024.map((y) => ({ fiscal_year: y, value: y >= 2020 ? 380 : 350 })),
		},
		{
			code: "bylaw_property_tax_a_rate",
			label_de: "Hebesatz Grundsteuer A (Haushaltssatzung)",
			label_en: "Property tax A rate (budget bylaw)",
			unit: "percent",
			source_key: "municipality_budget_bylaws",
			source_wording: "Haushaltssatzung",
			breaks: rate2025Break,
			values: years2020to2026.map((y) => ({ fiscal_year: y, value: y >= 2025 ? 540 : 380 })),
		},
		{
			code: "bylaw_property_tax_b_rate",
			label_de: "Hebesatz Grundsteuer B (Haushaltssatzung)",
			label_en: "Property tax B rate (budget bylaw)",
			unit: "percent",
			source_key: "municipality_budget_bylaws",
			source_wording: "Haushaltssatzung",
			breaks: rate2025Break,
			values: years2020to2026.map((y) => ({ fiscal_year: y, value: y >= 2025 ? 600 : 425 })),
		},
		{
			code: "bylaw_trade_tax_rate",
			label_de: "Hebesatz Gewerbesteuer (Haushaltssatzung)",
			label_en: "Trade tax rate (budget bylaw)",
			unit: "percent",
			source_key: "municipality_budget_bylaws",
			source_wording: "Haushaltssatzung",
			values: years2020to2026.map((y) => ({ fiscal_year: y, value: 380 })),
		},
	);
	return buildSyntheticFinanceStats(copy);
}

function buildSampleTaxOverview(ars = "999990000000", name = "Musterhausen") {
	const mkObs = (fy, eur, kind = "result") => ({
		fiscal_year: fy,
		amount_eur: eur,
		kind,
		precision_eur: 1000,
		source_kind: "budget_plan",
		source_plan_year: 2026,
		supplement: null,
		document_sha256: "a".repeat(64),
		page: 12,
		footnote: fy < 2019 ? "Zahlen gem. kameralistischem Haushalt" : null,
		others: [],
	});
	return {
		release: { label: "2026-01-15.1", released_at: "2026-01-15", licence: "CC-BY-4.0" },
		area: { ars, name },
		years: [2016, 2018, 2019, 2024, 2025, 2026],
		breaks: [
			{
				fiscal_year: 2019,
				kind: "accounting_basis",
				text_de: "Umstellung von Kameralistik auf Doppik (Zahlen vor 2019 aus dem kameralen Haushalt).",
				text_en: "Switch from cameral to double-entry accounting (figures before 2019 from cameral budgets).",
				footnote: "Zahlen gem. kameralistischem Haushalt",
				document_sha256: "a".repeat(64),
				page: 12,
			},
		],
		corrections: [],
		lines: [
			{
				code: "grundsteuer_b",
				account: "4012000",
				budget_row: 1,
				label_de: "Grundsteuer B",
				label_en: "Property tax B",
				section: "revenue",
				total: false,
				values: [
					mkObs(2016, 1500000),
					mkObs(2018, 1600000),
					mkObs(2019, 1650000),
					mkObs(2024, 1920000),
					mkObs(2025, 2500000),
					mkObs(2026, 2600000, "plan"),
				],
			},
			{
				code: "gewerbesteuer",
				account: "4013000",
				budget_row: 1,
				label_de: "Gewerbesteuer",
				label_en: "Trade tax",
				section: "revenue",
				total: false,
				values: [
					mkObs(2016, 1750000),
					mkObs(2019, 2000000),
					mkObs(2024, 2280000),
					mkObs(2025, 2400000),
					mkObs(2026, 2450000, "plan"),
				],
			},
			{
				code: "einkommensteuer_anteil",
				account: "4021000",
				budget_row: 1,
				label_de: "Einkommensteueranteil",
				label_en: "Income tax share",
				section: "revenue",
				total: false,
				values: [
					mkObs(2016, 3500000),
					mkObs(2019, 3900000),
					mkObs(2024, 4600000),
					mkObs(2025, 4800000),
					mkObs(2026, 5000000, "plan"),
				],
			},
			{
				code: "umsatzsteuer_anteil",
				account: "4022000",
				budget_row: 1,
				label_de: "Umsatzsteueranteil",
				label_en: "Turnover tax share",
				section: "revenue",
				total: false,
				values: [
					mkObs(2016, 380000),
					mkObs(2019, 420000),
					mkObs(2024, 510000),
					mkObs(2025, 530000),
					mkObs(2026, 550000, "plan"),
				],
			},
			{
				code: "schluesselzuweisungen",
				account: "4111000",
				budget_row: 2,
				label_de: "Schlüsselzuweisungen",
				label_en: "Key grants",
				section: "revenue",
				total: false,
				values: [
					mkObs(2016, 3100000),
					mkObs(2018, 3400000),
					mkObs(2019, 3600000),
					mkObs(2024, 4500000),
					mkObs(2025, 4700000),
					mkObs(2026, 4900000, "plan"),
				],
			},
			{
				code: "kreisumlage",
				account: "5372000",
				budget_row: 15,
				label_de: "Kreisumlage",
				label_en: "District levy",
				section: "levy",
				total: false,
				values: [
					mkObs(2016, 3200000),
					mkObs(2018, 3500000),
					mkObs(2019, 3700000),
					mkObs(2024, 4400000),
					mkObs(2025, 4600000),
					mkObs(2026, 4800000, "plan"),
				],
			},
			{
				code: "gewerbesteuerumlage",
				account: "5341000",
				budget_row: 15,
				label_de: "Gewerbesteuerumlage",
				label_en: "Trade tax levy",
				section: "levy",
				total: false,
				values: [
					mkObs(2016, 250000),
					mkObs(2019, 264000),
					mkObs(2024, 210000),
					mkObs(2025, 220000),
					mkObs(2026, 230000, "plan"),
				],
			},
		],
	};
}

// ---------------------------------------------------------------------------
// Unit tests
// ---------------------------------------------------------------------------

test("buildCombinedTaxRates reads API tax_rates history, leads with 2025 break, and backend refuses overlap disagreement", async () => {
	const richStats = await buildRichStatsFixture();
	const combined = buildCombinedTaxRates(richStats, "de");
	assert.ok(combined);
	assert.equal(combined.firstYear, 2004);
	assert.equal(combined.lastYear, 2026);
	assert.equal(combined.series.length, 3);
	assert.equal(combined.sourceTransition?.year, 2025);
	assert.deepEqual(combined.sourceTransition?.overlapYears, [2020, 2021, 2022, 2023, 2024]);
	assert.ok(combined.leadBreakSentence?.includes("425 auf 600 Prozent"));
	assert.equal(combined.tableRows.find((r) => r.year === 2024)?.sourceKind, "statistics");
	assert.equal(combined.tableRows.find((r) => r.year === 2025)?.sourceKind, "bylaw");
	// F3: tax-rate break must not be mislabelled as "neue Zählweise" / "new basis"
	for (const brk of combined.breaks) {
		assert.ok(!/neue Zählweise|new basis/i.test(brk.label), `tax-rate break label should not say "${brk.label}"`);
	}

	// Mutate overlapping year 2024 to disagree -> backend history check must refuse loudly.
	const broken = structuredClone(richStats);
	const bylawB = broken.indicators.find((i) => i.code === "bylaw_property_tax_b_rate");
	const pt2024 = bylawB.values.find((v) => v.fiscal_year === 2024);
	pt2024.value = 430;
	pt2024.value_exact = "430.00";
	assert.throws(() => buildSyntheticFinanceStats(broken), /2024/);
});

test("prepareDevelopmentPageModel builds aligned 4-question model with gaps, breaks, separate sources, and CSVs", async () => {
	const richStats = await buildRichStatsFixture();
	const pop = JSON.parse(await readFile(popFixturePath, "utf8"));
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const taxOverview = buildSampleTaxOverview();
	const accounts2024 = {
		release: budget.release,
		area: budget.area,
		fiscal_year: 2024,
		document: budget.plans[0].document,
		columns: [{ fiscal_year: 2024, role: "actual", label: "Ergebnis 2024" }],
		result: [
			{
				row: 1,
				label: "Steuern",
				feeds: 10,
				sign: 1,
				amounts: [9350000],
				items: [
					{ item: "4012000", label: "Grundsteuer B", amounts: [1921500], page: 10 },
					{ item: "4013000", label: "Gewerbesteuer", amounts: [2284300], page: 10 },
					{ item: "4021000", label: "Einkommensteueranteil", amounts: [4610200], page: 10 },
					{ item: "4022000", label: "Umsatzsteueranteil", amounts: [512100], page: 10 },
				],
			},
			{
				row: 2,
				label: "Zuweisungen",
				feeds: 10,
				sign: 1,
				amounts: [4501200],
				items: [{ item: "4111000", label: "Schlüsselzuweisungen", amounts: [4501200], page: 11 }],
			},
			{
				row: 15,
				label: "Transferaufwendungen",
				feeds: 18,
				sign: 1,
				amounts: [4401800],
				items: [{ item: "5372000", label: "Kreisumlage", amounts: [4401800], page: 12 }],
			},
		],
		financial: [],
		checks: { plan_comparisons: [], previous_year: null },
	};
	const accountsByYear = new Map([[2024, accounts2024]]);
	const series = buildSyntheticSeries({ budget, accountsDocsByYear: accountsByYear, taxOverview });

	const model = prepareDevelopmentPageModel({
		financeStats: richStats,
		population: pop,
		budget,
		series,
		accountingSwitch: { doppikSinceYear: 2019, doppikSince: "2019-01-01", source: "instance.toml" },
		locale: "de",
	});

	assert.equal(model.firstYear, 2004);
	assert.equal(model.lastYear, 2026);
	assert.equal(model.chartWidth, SHARED_CHART_WIDTH);
	assert.equal(model.chartPadLeft, SHARED_PAD_LEFT);
	assert.equal(model.chartPadRight, SHARED_PAD_RIGHT);

	// Q1: Debt
	assert.ok(model.debt);
	assert.deepEqual(model.debt.chart.years, model.yearsAsc);
	// Director 1: per-resident panel draws ONLY the single series reaching furthest back; both remain in the table
	const debtPerResPanel = model.debt.chart.panels.find((p) => p.id === "debt-per-resident");
	assert.equal(
		debtPerResPanel?.series.length,
		1,
		`Director 1: debt per-resident panel must draw only 1 series, got ${debtPerResPanel?.series.length}`,
	);
	assert.equal(
		debtPerResPanel?.series[0]?.id,
		"wegweiser_debt_core_per_resident",
		"Director 1: per-resident panel must pick the series reaching furthest back from data",
	);
	assert.ok(
		model.debt.columns.some((col) => col.key === "wegweiser_per_resident") &&
			model.debt.columns.some((col) => col.key === "stat_office_per_resident"),
		"Director 1: both per-resident sources must remain in the folded table",
	);
	assert.ok(
		model.debt.chart.breakNotes.length >= 4,
		`L4: expected >= 4 debt break notes in CI fixture, got ${model.debt.chart.breakNotes.length}`,
	);
	const totalColIdx = model.debt.columns.findIndex((col) => col.key === "total");
	assert.equal(model.debt.tableRows.find((r) => r.year === 2021)?.cells[totalColIdx]?.state, "missing");
	assert.ok(model.debt.sentence.includes("2019"), "debt sentence must start after last break (2019)");
	assert.ok(!model.debt.sentence.includes("%"), "debt sentence must not compute percentage across break");
	assert.ok(model.debt.sharedYearDiffNote?.includes("2024"));
	assert.ok(model.debt.nonPublicNote?.includes("2021"));
	const debtCsv = decodeDataCsv(model.debt.csvHref);
	assert.ok(debtCsv.includes("2021,,"), "2021 total debt cell must be empty in CSV, never 0");
	// L3 (review 3): CSV headers contain no raw `_per_` unit codes, headers are unique, and break cells never double the year
	const statsModelDe = prepareFinanceStatsPageModel(richStats, pop, "de");
	for (const [label, href] of [
		["dev debt", model.debt.csvHref],
		["dev taxes", model.taxes.csvHref],
		["dev taxRates", model.taxRates.csvHref],
		["dev districtState", model.districtState.csvHref],
		["stats debt", statsModelDe.debtChart.csvHref],
		["stats all", statsModelDe.allTable.csvHref],
	]) {
		const decoded = decodeDataCsv(href);
		const headerLine = decoded.split(/\r?\n/)[0] ?? "";
		assert.ok(!headerLine.includes("_per_"), `L3 (${label}): CSV header must not contain raw '_per_': ${headerLine}`);
		const cols = headerLine.split(/,(?=(?:[^"]*"[^"]*")*[^"]*$)/).map((c) => c.trim());
		assert.equal(new Set(cols).size, cols.length, `L3 (${label}): CSV headers must be unique: ${headerLine}`);
		assert.ok(
			!/\b(20\d{2}):\s*\1\b/.test(decoded),
			`L3 (${label}): CSV break cell must not repeat year twice ("2025: 2025 ..."): ${decoded.slice(0, 400)}`,
		);
	}
	const statsDebtHeader = decodeDataCsv(statsModelDe.debtChart.csvHref).split(/\r?\n/)[0] ?? "";
	const statPerResInd = richStats.indicators.find((i) => i.code === "debt_core_per_resident");
	const statPerResPub = richStats.sources.find((s) => s.key === statPerResInd?.source_key)?.publisher ?? "";
	assert.ok(
		statPerResPub && statsDebtHeader.includes(statPerResPub),
		`L3: /statistik/ debt CSV second per-resident header must name its source "${statPerResPub}": ${statsDebtHeader}`,
	);

	// Q2: Taxes
	assert.ok(model.taxes);
	assert.deepEqual(model.taxes.chart.years, model.yearsAsc);
	assert.ok(model.taxes.chart.hasAccountsSeries);
	assert.ok(model.taxes.chart.hasPlanMarkers);
	// Director 2 & L2: taxes chart has NO 2019 mark when no plotted line breaks there, and plots accounts only from last shared year on
	assert.deepEqual(
		model.taxes.chart.panels[0].breaks,
		[],
		`L2: taxes chart must not draw a 2019 break mark when no plotted series breaks there (got ${JSON.stringify(model.taxes.chart.panels[0].breaks)})`,
	);
	// F2: pre-split combined income+turnover years (2004–2011) must be marked as a gap range with a visible note on the taxes figure
	assert.equal(
		model.taxes.chart.panels[0].gapRange?.fromYear,
		2004,
		"F2: taxes chart must mark pre-split combined years starting 2004",
	);
	assert.equal(
		model.taxes.chart.panels[0].gapRange?.toYear,
		2011,
		"F2: taxes chart must mark pre-split combined years ending 2011",
	);
	assert.ok(
		model.taxes.chart.gapNote?.includes("2004") &&
			model.taxes.chart.gapNote?.includes("2011") &&
			model.taxes.chart.gapNote?.includes("2012"),
		`F2: taxes chart gap note must name 2004, 2011 and 2012, got: ${model.taxes.chart.gapNote ?? "<missing>"}`,
	);
	// Add an earlier accounts year (2022) in a separate call to verify Director 2 omits pre-last-shared-year overlap on the chart
	const accountsMultiYear = new Map([
		[2022, { ...accounts2024, fiscal_year: 2022, columns: [{ fiscal_year: 2022, role: "actual" }] }],
		[2024, accounts2024],
		[2025, { ...accounts2024, fiscal_year: 2025, columns: [{ fiscal_year: 2025, role: "actual" }] }],
	]);
	const seriesMultiAcc = buildSyntheticSeries({ budget, accountsDocsByYear: accountsMultiYear, taxOverview });
	const modelMultiAcc = prepareDevelopmentPageModel({
		financeStats: richStats,
		population: pop,
		budget,
		series: seriesMultiAcc,
		accountingSwitch: { doppikSinceYear: 2019, doppikSince: "2019-01-01", source: "instance.toml" },
		locale: "de",
	});
	const plottedAccYears = new Set(
		modelMultiAcc.taxes.chart.panels[0].series
			.filter((s) => s.seriesKind === "accounts")
			.flatMap((s) => s.points.filter((p) => p.value !== null).map((p) => p.year)),
	);
	assert.equal(
		plottedAccYears.has(2022),
		false,
		`Director 2: taxes chart must not plot overlapping pre-2024 accounts year 2022 (plotted: ${[...plottedAccYears].join(",")})`,
	);
	assert.ok(
		plottedAccYears.has(2024) && plottedAccYears.has(2025),
		`Director 2: taxes chart must plot accounts from last shared year 2024 onward (plotted: ${[...plottedAccYears].join(",")})`,
	);
	// Director 3: district-state EUR panel moves trade-tax levy to table and never plots overview & accounts twice in the same year
	const q4EurPanel = modelMultiAcc.districtState.chart.panels.find((p) => p.id === "q4-eur");
	assert.ok(q4EurPanel, "missing q4-eur panel");
	assert.ok(
		!q4EurPanel.series.some((s) => s.id.includes("tl")),
		`Director 3: trade-tax levy must move to table, not plotted in EUR panel (${q4EurPanel.series.map((s) => s.id).join(",")})`,
	);
	const q4OverviewYears = new Set(
		q4EurPanel.series
			.filter((s) => s.seriesKind === "overview-result")
			.flatMap((s) => s.points.filter((p) => p.value !== null).map((p) => p.year)),
	);
	const q4AccountsYears = new Set(
		q4EurPanel.series
			.filter((s) => s.seriesKind === "accounts")
			.flatMap((s) => s.points.filter((p) => p.value !== null).map((p) => p.year)),
	);
	const q4Overlap = [...q4OverviewYears].filter((y) => q4AccountsYears.has(y));
	assert.deepEqual(
		q4Overlap,
		[],
		`Director 3: overview and accounts must never be drawn twice for the same year (overlap: ${q4Overlap.join(",")})`,
	);
	const planSeries = model.taxes.chart.panels[0].series.filter((s) => s.seriesKind === "plan");
	assert.ok(planSeries.length > 0 && planSeries.every((s) => s.connectLine === false));
	// F5: accounts series on taxes chart use distinct colour slot ("neutral") from state statistics
	const taxStatSeries = model.taxes.chart.panels[0].series.filter((s) => s.seriesKind === "stat");
	const taxAccSeries = model.taxes.chart.panels[0].series.filter((s) => s.seriesKind === "accounts");
	assert.ok(taxStatSeries.length > 0 && taxAccSeries.length > 0);
	assert.ok(
		taxAccSeries.every((s) => s.colorSlot === "neutral"),
		`F5: tax accounts series should use neutral slot distinct from statistics, got ${taxAccSeries.map((s) => s.colorSlot).join(",")}`,
	);
	assert.ok(model.taxes.sharedYearDiffNote?.includes("2024"));
	// F3: taxes shared-year difference note names computed per-series differences from the data, never hand-written "leicht"/"slightly"
	assert.ok(
		!/leicht|slightly/i.test(model.taxes.sharedYearDiffNote ?? ""),
		`F3: taxes sharedYearDiffNote must not use hand-written "leicht"/"slightly": ${model.taxes.sharedYearDiffNote}`,
	);
	for (const expectedDiff of ["21.500", "15.700", "50.200", "12.100"]) {
		assert.ok(
			model.taxes.sharedYearDiffNote?.includes(expectedDiff),
			`F3: DE taxes sharedYearDiffNote must name computed diff ${expectedDiff}, got: ${model.taxes.sharedYearDiffNote}`,
		);
	}
	// L1: CSV and table source cells must never contain chart-styling wording ("gestrichelt", "hohl", "dashed", "hollow")
	const taxesCsv = decodeDataCsv(model.taxes.csvHref);
	assert.ok(
		!/gestrichelt|hohl|dashed|hollow/i.test(taxesCsv),
		`L1: taxes CSV must not contain chart-styling words: ${taxesCsv}`,
	);
	const accTableRow = model.taxes.tableRows.find((r) => r.sourceKind === "accounts");
	assert.equal(
		accTableRow?.sourceLabel,
		"Jahresabschluss",
		"L1: accounts table source label must be 'Jahresabschluss'",
	);
	const modelEn = prepareDevelopmentPageModel({
		financeStats: richStats,
		population: pop,
		budget,
		series,
		accountingSwitch: { doppikSinceYear: 2019, doppikSince: "2019-01-01", source: "instance.toml" },
		locale: "en",
	});
	const taxesCsvEn = decodeDataCsv(modelEn.taxes.csvHref);
	assert.ok(
		!/gestrichelt|hohl|dashed|hollow/i.test(taxesCsvEn),
		`L1: EN taxes CSV must not contain chart-styling words: ${taxesCsvEn}`,
	);
	assert.equal(
		modelEn.taxes.tableRows.find((r) => r.sourceKind === "accounts")?.sourceLabel,
		"Annual accounts",
		"L1: EN accounts table source label must be 'Annual accounts'",
	);
	assert.ok(
		!/slightly/i.test(modelEn.taxes.sharedYearDiffNote ?? ""),
		`F3: EN taxes sharedYearDiffNote must not use hand-written "slightly": ${modelEn.taxes.sharedYearDiffNote}`,
	);
	for (const expectedDiff of ["21,500", "15,700", "50,200", "12,100"]) {
		assert.ok(
			modelEn.taxes.sharedYearDiffNote?.includes(expectedDiff),
			`F3: EN taxes sharedYearDiffNote must name computed diff ${expectedDiff}, got: ${modelEn.taxes.sharedYearDiffNote}`,
		);
	}
	// F4: German taxes sentence must not splice an article-less subject or " – Istaufkommen" into prose
	assert.ok(
		!/brachte\s+Gemeindeanteil/i.test(model.taxes.sentence),
		`F4: German taxes sentence lacks article: ${model.taxes.sentence}`,
	);
	assert.ok(
		!model.taxes.sentence.includes(" – Istaufkommen"),
		`F4: German taxes sentence splices dash qualifier into prose: ${model.taxes.sentence}`,
	);

	// Q3: Tax rates
	assert.ok(model.taxRates);
	assert.deepEqual(model.taxRates.chart.years, model.yearsAsc);
	assert.ok(model.taxRates.leadBreakSentence?.includes("425 auf 600 Prozent"));
	const ratesCsv = decodeDataCsv(model.taxRates.csvHref);
	assert.ok(ratesCsv.includes("2025,600,540,380"));

	// Q4: District & state
	assert.ok(model.districtState);
	assert.deepEqual(model.districtState.chart.years, model.yearsAsc);
	assert.ok(model.districtState.chart.hasPlanMarkers);
	assert.equal(
		model.districtState.chart.hasAccountsSeries,
		true,
		"F1: district chart draws accounts series and must declare hasAccountsSeries=true",
	);
	assert.ok(model.districtState.sentence.includes("2019"));
	assert.ok(model.districtState.sharedYearDiffNote?.includes("2024"));
	assert.ok(
		/\d+\s*€/.test(model.districtState.sharedYearDiffNote ?? ""),
		`F3: district-state sharedYearDiffNote must name computed EUR differences, got: ${model.districtState.sharedYearDiffNote}`,
	);

	// Why not further
	assert.ok(model.whyNotFurther.body.includes("2019"));
	assert.ok(model.whyNotFurther.body.includes("1. Januar 2019"));

	// L3: behavioural check that empty finance-stats does not fall back to hardcoded 2004
	const emptyModel = prepareDevelopmentPageModel({
		financeStats: buildSyntheticFinanceStats({ ...richStats, indicators: [] }),
		population: null,
		budget,
		series: null,
		accountingSwitch: null,
		locale: "de",
	});
	assert.notEqual(emptyModel.firstYear, 2004, "L3: empty dataset must not fall back to hardcoded 2004");

	// Glossary
	assert.ok(glossaryTermIds.includes("bruch-zeitreihe"));
	assert.ok(de.pages.glossary.terms.some((t) => t.id === "bruch-zeitreihe"));
	assert.ok(en.pages.glossary.terms.some((t) => t.id === "bruch-zeitreihe"));
});

// ---------------------------------------------------------------------------
// Full build + Chromium + axe-core + alignment + 320px + dark + print tests
// ---------------------------------------------------------------------------

test("Full build with rich finance-stats & tax-overview: /entwicklung/, /statistik/, cross-links, machine outputs, alignment, 320px, dark, print & axe-core", async () => {
	const wsRoot = path.join(repoRoot, "_workspace");
	await mkdir(wsRoot, { recursive: true });
	const tmpBase = await mkdtemp(path.join(wsRoot, "dev-test-"));
	const budgetApiDir = path.join(tmpBase, "haushalt-api");
	const statsApiDir = path.join(tmpBase, "finanzstatistik-api");
	const distFull = path.join(tmpBase, "dist-full");
	const distNoStats = path.join(tmpBase, "dist-no-stats");

	try {
		await cp(fixtureApiRoot, budgetApiDir, { recursive: true });
		// Enrich the copied accounts/2024.json & 2025.json with key-grant (4111000) and district-levy (5372000)
		// account lines so the full-build test exercises real-shaped district-state accounts series as well.
		for (const accYr of [2024, 2025]) {
			const accFile = path.join(budgetApiDir, `v1/budget/999990000000/accounts/${accYr}.json`);
			const accJson = JSON.parse(await readFile(accFile, "utf8"));
			const colIdx = accJson.columns.findIndex((c) => c.fiscal_year === accYr && c.role === "actual");
			const row2 = accJson.result.find((r) => r.row === 2);
			if (row2 && colIdx >= 0 && !(row2.items ?? []).some((it) => it.item === "4111000")) {
				const amounts = accJson.columns.map((_, i) => (i === colIdx ? (accYr === 2025 ? 4950380 : 4800250) : 0));
				row2.items = [{ item: "4111000", label: "Schlüsselzuweisungen vom Land", page: 10, amounts }];
			}
			const row15 = accJson.result.find((r) => r.row === 15);
			if (row15 && colIdx >= 0 && !(row15.items ?? []).some((it) => it.item === "5372000")) {
				const amounts = accJson.columns.map((_, i) => (i === colIdx ? (accYr === 2025 ? 2699775 : 2600180) : 0));
				row15.items = [{ item: "5372000", label: "Kreisumlage", page: 17, amounts }];
			}
			await writeFile(accFile, JSON.stringify(accJson, null, 2));
		}
		await writeFile(
			path.join(tmpBase, "topics.toml"),
			[
				"[[topics]]",
				'id = "steuern"',
				'name_de = "Steuern"',
				'name_en = "Taxes"',
				'measure = "income"',
				"link_development = true",
				'codes = ["1.1.1"]',
				"",
				"[[topics]]",
				'id = "kreisumlage"',
				'name_de = "Kreisumlage"',
				'name_en = "District levy"',
				'measure = "expenses"',
				"link_development = true",
				'codes = ["1.2.1"]',
				"",
				"[[topics]]",
				'id = "levelling-grants"',
				'name_de = "Ausgleichsleistungen"',
				'name_en = "Levelling grants"',
				'measure = "expenses"',
				'codes = ["2.1.1"]',
				"",
			].join("\n"),
		);
		const sampleTaxOverview = buildSampleTaxOverview();
		await writeFile(
			path.join(budgetApiDir, "v1/budget/999990000000/tax-overview.json"),
			JSON.stringify(sampleTaxOverview, null, 2),
		);
		// Update series.json with tax_and_levy_history matching the enriched accounts + sample tax-overview.
		const seriesPath = path.join(budgetApiDir, "v1/budget/999990000000/series.json");
		const existingSeries = JSON.parse(await readFile(seriesPath, "utf8"));
		const budgetJson = JSON.parse(await readFile(path.join(budgetApiDir, "v1/budget/999990000000.json"), "utf8"));
		const accDocsMap = new Map();
		for (const accYr of [2024, 2025]) {
			accDocsMap.set(
				accYr,
				JSON.parse(await readFile(path.join(budgetApiDir, `v1/budget/999990000000/accounts/${accYr}.json`), "utf8")),
			);
		}
		const rebuiltSeries = buildSyntheticSeries({
			budget: budgetJson,
			accountsDocsByYear: accDocsMap,
			taxOverview: sampleTaxOverview,
		});
		existingSeries.tax_and_levy_history = rebuiltSeries.tax_and_levy_history;
		await writeFile(seriesPath, JSON.stringify(existingSeries, null, 2));

		await mkdir(path.join(statsApiDir, "v1/finance-stats"), { recursive: true });
		const richStats = await buildRichStatsFixture("999990000000", "Musterstadt");
		await writeFile(path.join(statsApiDir, "v1/finance-stats/999990000000.json"), JSON.stringify(richStats, null, 2));
		await cp(
			path.join(pkgRoot, "tests/fixture/finanzstatistik/api/v1/finance-stats.json"),
			path.join(statsApiDir, "v1/finance-stats.json"),
		);

		// 1. Build WITH finance-stats
		const buildFull = buildSiteToOutDir(
			budgetApiDir,
			distFull,
			{ BEVOELKERUNG_API_DIR: popFixtureApiRoot, FINANZSTATISTIK_API_DIR: statsApiDir },
			{ allowFailure: true },
		);
		assert.equal(buildFull.status, 0, `full build failed:\n${buildFull.stderr}\n${buildFull.stdout}`);

		// Verify /verlauf/ and /en/trend/ contain the unified long-series sections, while /entwicklung/ and /en/development/ redirect.
		const devDeHtml = await readFile(routeToDistFile(distFull, "/verlauf/"), "utf8");
		const devEnHtml = await readFile(routeToDistFile(distFull, "/en/trend/"), "utf8");
		assert.ok(devDeHtml.includes("nicht preisbereinigt"));
		assert.ok(devEnHtml.includes("not adjusted for inflation"));
		assert.ok(devDeHtml.includes("425 auf 600 Prozent"));
		assert.ok(devEnHtml.includes("425 to 600 percent"));
		assert.ok(devDeHtml.includes("data-gap-cell"));
		assert.ok(devDeHtml.includes("fehlt"));
		assert.ok(devEnHtml.includes("missing"));
		assert.ok(devDeHtml.includes("data-dev-why-not-further"));

		const devRedirDe = await readFile(routeToDistFile(distFull, "/entwicklung/"), "utf8");
		const devRedirEn = await readFile(routeToDistFile(distFull, "/en/development/"), "utf8");
		assert.ok(devRedirDe.includes('url=/verlauf/"') && devRedirDe.includes("noindex"));
		assert.ok(devRedirEn.includes('url=/en/trend/"') && devRedirEn.includes("noindex"));

		// Verify /statistik/ shows verbatim breaks and 2025 tax-rate lead break
		const statsDeHtml = await readFile(routeToDistFile(distFull, "/statistik/"), "utf8");
		assert.ok(statsDeHtml.includes("data-tax-rates-lead-break"));
		assert.ok(statsDeHtml.includes("425 auf 600 Prozent"));
		assert.ok(statsDeHtml.includes("data-chart-break-notes"));
		assert.ok(statsDeHtml.includes('href="/verlauf/"'));
		assert.ok(
			statsDeHtml.includes('data-break="true"'),
			"Review 2 F4: /statistik/ all-table break cells must carry data-break",
		);

		// Verify cross-links on start page, /daten/, /einnahmen/, /einnahmen/steuern/
		const homeDeHtml = await readFile(routeToDistFile(distFull, "/"), "utf8");
		const dataDeHtml = await readFile(routeToDistFile(distFull, "/daten/"), "utf8");
		const incomeDeHtml = await readFile(routeToDistFile(distFull, "/2026/einnahmen/"), "utf8");
		const incomeTaxesDeHtml = await readFile(routeToDistFile(distFull, "/2026/einnahmen/steuern/"), "utf8");
		assert.ok(homeDeHtml.includes("data-overview-trend-link"));
		assert.ok(dataDeHtml.includes("data-data-series-breaks"));
		assert.ok(dataDeHtml.includes("data-data-development-link"));
		assert.ok(incomeDeHtml.includes("data-income-development-link"));
		assert.ok(incomeTaxesDeHtml.includes("data-income-kind-development-link"));

		// L2: only topics opted in via `link_development = true` in topics.toml carry the development link;
		// an expense topic whose id contains "lev" ("levelling-grants") must NOT be matched by regex.
		const topicTaxesHtml = await readFile(routeToDistFile(distFull, "/2026/themen/steuern/"), "utf8");
		const topicLevyHtml = await readFile(routeToDistFile(distFull, "/2026/themen/kreisumlage/"), "utf8");
		const topicLevellingHtml = await readFile(routeToDistFile(distFull, "/2026/themen/levelling-grants/"), "utf8");
		assert.ok(
			topicTaxesHtml.includes("data-topic-development-link"),
			"L2: steuern topic must link to /verlauf/#steuern",
		);
		assert.ok(
			topicTaxesHtml.includes('href="/verlauf/#steuern"'),
			"Review 1 F6: income tax topic must link to /verlauf/#steuern",
		);
		assert.ok(
			topicLevyHtml.includes("data-topic-development-link"),
			"L2: kreisumlage topic must link to /verlauf/#kreis-und-land",
		);
		assert.ok(
			topicLevyHtml.includes('href="/verlauf/#kreis-und-land"'),
			"Review 1 F6: expense levy topic must link to /verlauf/#kreis-und-land, not #steuern",
		);
		assert.ok(
			!topicLevyHtml.includes('href="/verlauf/#steuern"'),
			"Review 1 F6: expense levy topic must not land on #steuern",
		);
		assert.ok(
			!topicLevellingHtml.includes("data-topic-development-link"),
			"L2: levelling-grants expense topic must NOT carry data-topic-development-link",
		);
		const malenteTopics = parseToml(
			await readFile(path.join(repoRoot, "instances/malente/topics.toml"), "utf8"),
		).topics;
		assert.equal(
			malenteTopics.find((tp) => tp.id === "steuern")?.link_development,
			true,
			"L2: Malente steuern topic must declare link_development = true",
		);
		assert.equal(
			malenteTopics.find((tp) => tp.id === "kreisumlage")?.link_development,
			true,
			"L2: Malente kreisumlage topic must declare link_development = true",
		);
		assert.notEqual(
			malenteTopics.find((tp) => tp.id === "feuerwehr")?.link_development,
			true,
			"L2: Malente feuerwehr topic must not declare link_development = true",
		);

		// Header must keep strictly 3 entries (no /entwicklung/ in main nav!)
		const mainNavHtml = homeDeHtml.match(/<nav\b[^>]*class="nav-links[^"]*"[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "";
		assert.ok(!mainNavHtml.includes("/entwicklung/"), "header nav must not add a 4th /entwicklung/ entry");

		// Machine-readable outputs: llms.txt, compact briefs, glossary
		const llmsTxt = await readFile(path.join(distFull, "llms.txt"), "utf8");
		assert.ok(llmsTxt.includes("/verlauf/"));
		assert.ok(llmsTxt.includes("/en/trend/"));
		assert.ok(llmsTxt.includes("425 to 600 percent"));
		assert.ok(llmsTxt.includes("cameral to double-entry accounting"));

		// M1: every indicator sharing a documented break must be named on that break's line in llms.txt and /daten/
		const llmsLines = llmsTxt.split("\n");
		const dataBreakItems = [...dataDeHtml.matchAll(/<li\s+data-data-break-year="(\d+)"[^>]*>([\s\S]*?)<\/li>/g)].map(
			(m) => ({
				year: Number(m[1]),
				text: m[2]
					.replace(/<[^>]+>/g, "")
					.replace(/&amp;/g, "&")
					.replace(/&ndash;/g, "–")
					.replace(/&#x2013;/g, "–"),
			}),
		);
		for (const ind of richStats.indicators) {
			for (const brk of ind.breaks ?? []) {
				const enText = brk.text_en.trim();
				const llmsMatch = llmsLines.find((line) => line.includes(String(brk.fiscal_year)) && line.includes(enText));
				assert.ok(
					llmsMatch?.includes(ind.label_en),
					`M1: llms.txt break line for ${brk.fiscal_year} (${ind.code}) must name "${ind.label_en}", got: ${llmsMatch ?? "<missing>"}`,
				);
				const deText = brk.text_de.trim();
				const dataMatch = dataBreakItems.find((item) => item.year === brk.fiscal_year && item.text.includes(deText));
				assert.ok(
					dataMatch?.text.includes(ind.label_de),
					`M1: /daten/ break item for ${brk.fiscal_year} (${ind.code}) must name "${ind.label_de}", got: ${dataMatch?.text ?? "<missing>"}`,
				);
			}
		}

		const briefDeOverview = await readFile(path.join(distFull, "haushalt-kompakt.txt"), "utf8");
		const briefDeDebt = await readFile(path.join(distFull, "haushalt-schulden.txt"), "utf8");
		const briefDeTaxes = await readFile(path.join(distFull, "haushalt-steuern.txt"), "utf8");
		assert.ok(briefDeOverview.length <= 9000);
		assert.ok(briefDeDebt.length <= 9000);
		assert.ok(briefDeTaxes.length <= 9000);
		assert.ok(briefDeOverview.includes("/haushalt-schulden.txt"));
		assert.ok(briefDeDebt.includes("/verlauf/#schulden"));
		assert.ok(briefDeTaxes.includes("/verlauf/#steuersaetze"));
		assert.ok(briefDeTaxes.includes("425 auf 600 Prozent"));
		// M1: compact briefs must name affected series on break entries (never series-less "2010: ..." / "2025: ...")
		const debtBreakLine = briefDeDebt.split("\n").find((l) => /Brüche/i.test(l)) ?? "";
		assert.match(
			debtBreakLine,
			/2016\s*\([^)]+\):/,
			`M1: haushalt-schulden.txt debt breaks must name affected series, got: ${debtBreakLine}`,
		);
		const taxesBreakLine = briefDeTaxes.split("\n").find((l) => /Brüche/i.test(l)) ?? "";
		assert.match(
			taxesBreakLine,
			/2025\s*\([^)]*Grundsteuer A[^)]*Grundsteuer B[^)]*\):/,
			`M1: haushalt-steuern.txt 2025 break must name both Grundsteuer A and Grundsteuer B, got: ${taxesBreakLine}`,
		);
		// M1 (review 3) & L1 (review 3): compact briefs keep every year of debts and split rate rows at breaks
		const taxesRateBLine = briefDeTaxes
			.split("\n")
			.find((l) => l.startsWith("|") && /Grundsteuer B/i.test(l) && /%/.test(l));
		assert.ok(taxesRateBLine, "L1: missing Grundsteuer B rate row in haushalt-steuern.txt");
		assert.ok(
			!/2004[^|;\n]*→[^|;\n]*2026/.test(taxesRateBLine),
			`L1: Grundsteuer B rate row must not span across the 2025 break in one arrow: ${taxesRateBLine}`,
		);
		assert.ok(
			taxesRateBLine.includes("2024") && taxesRateBLine.includes("2025"),
			`L1: Grundsteuer B rate row must show both sides of the 2025 break separately: ${taxesRateBLine}`,
		);

		// 2. Build WITHOUT FINANZSTATISTIK_API_DIR -> /entwicklung/ redirects to /verlauf/, and /verlauf/ omits official-stats sections
		const buildNoStats = buildSiteToOutDir(
			budgetApiDir,
			distNoStats,
			{ BEVOELKERUNG_API_DIR: popFixtureApiRoot, FINANZSTATISTIK_API_DIR: "" },
			{ allowFailure: true },
		);
		assert.equal(buildNoStats.status, 0, `no-stats build failed:\n${buildNoStats.stderr}`);
		const noStatsDevRedir = await readFile(routeToDistFile(distNoStats, "/entwicklung/"), "utf8");
		assert.ok(noStatsDevRedir.includes('url=/verlauf/"'));
		const noStatsTrend = await readFile(routeToDistFile(distNoStats, "/verlauf/"), "utf8");
		assert.ok(!noStatsTrend.includes('data-dev-section="debt"'));

		// 3. Chromium CDP verification: alignment across all 4 charts, 320px/375px/1280px, dark mode, print, axe-core
		const chromeBin = findHeadlessChrome();
		if (chromeBin) {
			const server = await startDistServer(distFull);
			const browser = await launchCdpBrowser(chromeBin);
			const axeBundle = await loadAxeCoreSource();
			const axeSource = axeBundle?.source ?? null;
			try {
				for (const width of [1280, 375, 320]) {
					await browser.setViewport(width, 900);
					for (const route of ["/verlauf/", "/en/trend/", "/statistik/"]) {
						await browser.goto(`${server.origin}${route}`);
						const overflow = await browser.eval(
							"({ sw: document.documentElement.scrollWidth, vw: document.documentElement.clientWidth })",
						);
						assert.ok(overflow.sw <= overflow.vw, `${width}px ${route}: overflow ${overflow.sw} > ${overflow.vw}`);

						// Check year-axis alignment AND non-collision across all 4 charts on /verlauf/ at 1280px (F1)
						if (width === 1280 && route === "/verlauf/") {
							const align = await browser.eval(`(() => {
								const svgs = [...document.querySelectorAll('[data-aligned-year-svg]')].filter(
									(svg) => svg.getBoundingClientRect().width > 0,
								);
								return svgs.map((svg) => {
									const rect = svg.getBoundingClientRect();
									const ticks = [...svg.querySelectorAll('.year-tick')].map((el) => {
										const r = el.getBoundingClientRect();
										return {
											year: el.getAttribute('data-axis-year') ?? el.textContent?.trim() ?? '',
											left: r.left,
											right: r.right,
											x: r.left + r.width / 2,
										};
									});
									return { width: Math.round(rect.width), ticks };
								});
							})()`);
							assert.equal(align.length, 4, "expected 4 aligned charts on /entwicklung/");
							assert.ok(align[0].ticks.length >= 4, "expected >= 4 year ticks on shared axis");
							assert.equal(align[0].ticks[0].year, "2004", "first year tick must be 2004");
							assert.equal(align[0].ticks[align[0].ticks.length - 1].year, "2026", "last year tick must be 2026");
							for (let i = 0; i < align.length; i++) {
								for (let j = 1; j < align[i].ticks.length; j++) {
									const prev = align[i].ticks[j - 1];
									const curr = align[i].ticks[j];
									const gap = curr.left - prev.right;
									assert.ok(
										gap >= 6,
										`chart ${i}: year ticks ${prev.year} and ${curr.year} collide (gap=${gap.toFixed(1)}px < 6px)`,
									);
								}
								if (i > 0) {
									assert.ok(
										Math.abs(align[i].width - align[0].width) <= 2,
										`chart ${i} width ${align[i].width} differs from chart 0 width ${align[0].width}`,
									);
									assert.deepEqual(
										align[i].ticks.map((t) => t.year),
										align[0].ticks.map((t) => t.year),
										`chart ${i} tick years must match chart 0`,
									);
									for (let j = 0; j < align[0].ticks.length; j++) {
										assert.ok(
											Math.abs(align[i].ticks[j].x - align[0].ticks[j].x) <= 2,
											`chart ${i} tick ${align[0].ticks[j].year} x=${align[i].ticks[j].x} not aligned with chart 0 x=${align[0].ticks[j].x}`,
										);
									}
								}
							}
						}

						// F3: tax-rates chart must not label the 2025 break/source switch "neue Zählweise" or stack two labels
						if (width === 1280 && route === "/verlauf/") {
							const rateCheck = await browser.eval(`(() => {
								const sec = document.querySelector('[data-dev-section="tax-rates"]');
								if (!sec) return null;
								const legend = sec.querySelector('[data-step-chart-legend]')?.textContent ?? '';
								const breakLabels = [...sec.querySelectorAll('.step-break-label, .step-source-label')]
									.filter((el) => el.getBoundingClientRect().width > 0)
									.map((el) => ({
										text: el.textContent?.trim() ?? '',
										top: el.getBoundingClientRect().top,
										bottom: el.getBoundingClientRect().bottom,
									}));
								return { legend, breakLabels };
							})()`);
							assert.ok(rateCheck, "missing tax-rates section");
							assert.ok(
								!/neue Zählweise|new basis/i.test(rateCheck.legend),
								`F3: tax-rates legend must not say "neue Zählweise": ${rateCheck.legend}`,
							);
							for (const lbl of rateCheck.breakLabels) {
								assert.ok(
									!/neue Zählweise|new basis/i.test(lbl.text),
									`F3: tax-rates marker must not say "neue Zählweise": ${lbl.text}`,
								);
							}
							assert.equal(
								rateCheck.breakLabels.length,
								1,
								`F3: coinciding 2025 break and source switch should render one combined label, got ${JSON.stringify(rateCheck.breakLabels)}`,
							);
						}

						// F5: taxes chart legend stays concise (no duplicated accounts entries) and 2026 plan markers do not collide
						if (width === 1280 && route === "/verlauf/") {
							const taxChartCheck = await browser.eval(`(() => {
								const sec = document.querySelector('[data-dev-section="taxes"]');
								if (!sec) return null;
								const seriesLegendCount = sec.querySelectorAll('[data-history-legend]').length;
								const hasPlanLegend = Boolean(sec.querySelector('[data-history-plan-legend]'));
								const planMarkers = [...sec.querySelectorAll('[data-point-kind="plan"] .history-marker')].map((el) => {
									const r = el.getBoundingClientRect();
									return { cx: r.left + r.width / 2, cy: r.top + r.height / 2 };
								});
								return { seriesLegendCount, hasPlanLegend, planMarkers };
							})()`);
							assert.ok(taxChartCheck, "missing taxes section");
							assert.ok(
								taxChartCheck.seriesLegendCount <= 5,
								`F5: taxes chart legend should not duplicate every tax for accounts (got ${taxChartCheck.seriesLegendCount} items)`,
							);
							assert.ok(taxChartCheck.hasPlanLegend, "F5: taxes chart must show plan marker legend");
							assert.ok(taxChartCheck.planMarkers.length >= 4, "expected 4 plan markers at 2026");
							for (let a = 0; a < taxChartCheck.planMarkers.length; a++) {
								for (let b = a + 1; b < taxChartCheck.planMarkers.length; b++) {
									const dx = taxChartCheck.planMarkers[a].cx - taxChartCheck.planMarkers[b].cx;
									const dy = taxChartCheck.planMarkers[a].cy - taxChartCheck.planMarkers[b].cy;
									const dist = Math.hypot(dx, dy);
									assert.ok(
										dist >= 10,
										`F5: 2026 plan markers ${a} and ${b} overlap (distance=${dist.toFixed(1)}px < 10px)`,
									);
								}
							}
						}

						// F7: break-column cells on non-break rows must never say "nicht erhoben" / "not collected" / "kein Wert" / "no value"
						if (width === 1280) {
							const breakCells = await browser.eval(
								`[...document.querySelectorAll('td.break-col')].map((td) => td.textContent?.trim() ?? '')`,
							);
							assert.ok(breakCells.length > 0, `${route}: expected break-column cells in tables`);
							const badBreakCells = breakCells.filter((txt) =>
								/nicht erhoben|not collected|kein Wert|no value/i.test(txt),
							);
							assert.deepEqual(
								badBreakCells,
								[],
								`${route}: F7 break-column cells must not say "nicht erhoben"/"not collected"/"no value", found ${badBreakCells.length} e.g. "${badBreakCells[0] ?? ""}"`,
							);
						}

						// F7: structural DOM checks on /verlauf/ and /en/trend/ (sections, SVG roles, interrupted paths, standalone plan markers, lead-break order, gap cell, CSV parity)
						if (width === 1280 && (route === "/verlauf/" || route === "/en/trend/")) {
							const domCheck = await browser.eval(`(() => {
								const sections = [...document.querySelectorAll('[data-dev-section]')].map((sec) => {
									const id = sec.getAttribute('data-dev-section');
									const heading = sec.querySelector('h2, h3');
									const sentence = sec.querySelector('[data-question-sentence]')?.textContent?.trim() ?? '';
									const svg = sec.querySelector('[data-aligned-year-svg]');
									const hasTitle = Boolean(svg?.querySelector('title')?.textContent?.trim());
									const hasDesc = Boolean(svg?.querySelector('desc')?.textContent?.trim());
									const role = svg?.getAttribute('role') ?? '';
									const table = sec.querySelector('details table');
									const hasCaption = Boolean(table?.querySelector('caption')?.textContent?.trim());
									const tbodyRows = table ? table.querySelectorAll('tbody tr').length : 0;
									const csvHref = sec.querySelector('[data-dev-csv]')?.getAttribute('href') ?? '';
									const leadBreakFirst = Boolean(heading?.nextElementSibling?.hasAttribute('data-tax-rates-lead-break'));
									return { id, sentenceLen: sentence.length, role, hasTitle, hasDesc, hasCaption, tbodyRows, csvHref, leadBreakFirst };
								});
								const debtSegs = document.querySelectorAll('[data-dev-section="debt"] [data-history-series="debt_core_total"] path.history-path').length;
								const planPaths = document.querySelectorAll('[data-series-kind="plan"] path').length;
								const gapCell2021 = document.querySelector('[data-dev-debt-year="2021"] [data-gap-cell]')?.textContent?.trim() ?? '';
								const row2021FirstTd = document.querySelector('[data-dev-debt-year="2021"] td')?.textContent?.trim() ?? '';
								return { sections, debtSegs, planPaths, gapCell2021, row2021FirstTd };
							})()`);
							assert.deepEqual(
								domCheck.sections.map((s) => s.id),
								["debt", "taxes", "tax-rates", "district-state"],
								`${route}: expected all 4 question sections in order`,
							);
							for (const s of domCheck.sections) {
								assert.ok(s.sentenceLen >= 20, `${route} ${s.id}: missing computed sentence`);
								assert.equal(s.role, "img", `${route} ${s.id}: SVG must have role="img"`);
								assert.ok(s.hasTitle && s.hasDesc, `${route} ${s.id}: SVG must have <title> and <desc>`);
								assert.ok(s.hasCaption && s.tbodyRows > 0, `${route} ${s.id}: table must have <caption> and rows`);
								const csvLines = decodeDataCsv(s.csvHref).trim().split(/\r?\n/);
								assert.equal(
									csvLines.length - 1,
									s.tbodyRows,
									`${route} ${s.id}: CSV data rows (${csvLines.length - 1}) must match HTML table rows (${s.tbodyRows})`,
								);
							}
							const taxRatesSec = domCheck.sections.find((s) => s.id === "tax-rates");
							assert.equal(
								taxRatesSec?.leadBreakFirst,
								true,
								`${route}: 2025 break sentence must be the very first element after <h2> in tax-rates`,
							);
							assert.equal(
								domCheck.debtSegs,
								4,
								`${route}: debt_core_total path must be split into 4 segments (2010–2015, 2016–2018, 2019–2020, 2022–2024) across breaks and 2021 gap (got ${domCheck.debtSegs})`,
							);
							assert.equal(domCheck.planPaths, 0, `${route}: planned points must never be joined by <path>`);
							assert.equal(domCheck.gapCell2021, route.startsWith("/en/") ? "missing" : "fehlt");
							assert.notEqual(domCheck.row2021FirstTd, "0");

							// Director 4: <= 5 legend entries per chart, zero visual twins, and single-line panels omit series from legend
							const legendCheck = await browser.eval(`(() => {
								return [...document.querySelectorAll('[data-dev-section]')].map((sec) => {
									const id = sec.getAttribute('data-dev-section');
									const items = [...sec.querySelectorAll('.chart-legend .leg-item, .step-legend .leg-item')];
									const seriesItems = [...sec.querySelectorAll('[data-history-legend]')];
									const sigs = items.map((el) => {
										const svg = el.querySelector('svg.leg-swatch');
										if (svg) {
											const cls = el.className;
											const line = svg.querySelector('line')?.className?.baseVal ?? '';
											const marker = svg.querySelector('circle,rect,polygon')?.tagName ?? '';
											return cls + '|' + line + '|' + marker;
										}
										const span = el.querySelector('span');
										return 'meta|' + (span?.className ?? el.textContent?.trim());
									});
									return { id, total: items.length, seriesCount: seriesItems.length, sigs };
								});
							})()`);
							for (const lc of legendCheck) {
								assert.ok(
									lc.total <= 5,
									`${route} ${lc.id}: Director 4 allows at most 5 legend entries, got ${lc.total}`,
								);
								assert.equal(
									new Set(lc.sigs).size,
									lc.sigs.length,
									`${route} ${lc.id}: Director 4 forbids duplicate-looking legend twins: ${lc.sigs.join(" ; ")}`,
								);
							}
							const debtLeg = legendCheck.find((l) => l.id === "debt");
							assert.equal(
								debtLeg?.seriesCount,
								0,
								`${route}: Director 4 single-line debt panels must leave series out of legend (got ${debtLeg?.seriesCount})`,
							);

							// F1 & F8: every data-series-kind drawn in an SVG must have a matching legend entry;
							// district-state has room (5 entries) for distinct accounts & plan entries; taxes pairs each swatch with its word
							const kindLegendCheck = await browser.eval(`(() => {
								return [...document.querySelectorAll('[data-dev-section]')].map((sec) => {
									const id = sec.getAttribute('data-dev-section');
									const kinds = [...new Set([...sec.querySelectorAll('svg [data-series-kind]')].map((el) => el.getAttribute('data-series-kind')))];
									const accLeg = sec.querySelector('[data-history-accounts-legend]');
									const planLeg = sec.querySelector('[data-history-plan-legend]');
									const combined = sec.querySelector('[data-history-accounts-plan-legend]');
									let combinedPairsSwatches = false;
									if (combined) {
										const children = [...combined.children];
										const accIdx = children.findIndex((c) => c.classList.contains('leg-accounts-dot'));
										const planIdx = children.findIndex((c) => c.classList.contains('leg-plan-dot'));
										combinedPairsSwatches =
											accIdx >= 0 &&
											planIdx > accIdx + 1 &&
											children.slice(accIdx + 1, planIdx).some((c) => (c.textContent?.trim() ?? '').length > 0);
									}
									return {
										id,
										kinds,
										hasAccLeg: Boolean(accLeg),
										hasPlanLeg: Boolean(planLeg),
										distinctAccAndPlan: Boolean(accLeg && planLeg && accLeg !== planLeg),
										combinedPairsSwatches,
									};
								});
							})()`);
							for (const kc of kindLegendCheck) {
								if (kc.kinds.includes("accounts")) {
									assert.equal(
										kc.hasAccLeg,
										true,
										`${route} ${kc.id}: F1 SVG draws data-series-kind="accounts" without a legend entry`,
									);
								}
								if (kc.kinds.includes("plan")) {
									assert.equal(
										kc.hasPlanLeg,
										true,
										`${route} ${kc.id}: F1 SVG draws data-series-kind="plan" without a legend entry`,
									);
								}
							}
							const distKc = kindLegendCheck.find((k) => k.id === "district-state");
							assert.equal(
								distKc?.distinctAccAndPlan,
								true,
								`${route}: F1 district-state chart must show separate accounts and plan legend entries (<= 5 total)`,
							);
							const taxKc = kindLegendCheck.find((k) => k.id === "taxes");
							assert.equal(
								taxKc?.combinedPairsSwatches,
								true,
								`${route}: F8 taxes combined accounts/plan legend must pair each swatch beside its own label`,
							);

							// F2: taxes figure marks the 2004–2011 pre-split combined period in the SVG and explains it visibly below the chart
							const taxGapCheck = await browser.eval(`(() => {
								const fig = document.querySelector('[data-dev-section="taxes"] figure');
								if (!fig) return null;
								const rangeEl = fig.querySelector('svg .history-gap-marker[data-series-gap-range="2004-2011"]');
								const rangeText = rangeEl?.querySelector('text')?.textContent?.trim() ?? '';
								const noteEl = fig.querySelector('[data-chart-gap-note]');
								const noteText = noteEl && !noteEl.closest('details') ? (noteEl.textContent?.trim() ?? '') : '';
								return { hasRange: Boolean(rangeEl), rangeText, noteText };
							})()`);
							assert.equal(
								taxGapCheck?.hasRange,
								true,
								`${route}: F2 taxes SVG must include a .history-gap-marker for 2004–2011`,
							);
							assert.ok(
								(taxGapCheck?.rangeText.length ?? 0) >= 4,
								`${route}: F2 taxes 2004–2011 gap marker must carry a readable word, got "${taxGapCheck?.rangeText ?? ""}"`,
							);
							assert.ok(
								taxGapCheck?.noteText.includes("2004") &&
									taxGapCheck?.noteText.includes("2011") &&
									taxGapCheck?.noteText.includes("2012"),
								`${route}: F2 taxes figure must show visible note explaining 2004–2011 combined / 2012 split, got "${taxGapCheck?.noteText ?? ""}"`,
							);

							// Director 5 & 6 + F5: numbered break marks (1, 2, 3) match visible numbered notes below each chart 1:1,
							// no "neue Zählweise" text inside SVGs, legend says "Bruch: ab hier anders gezählt",
							// and 2025 rate decision uses a decision mark (no orphan badge "1") with its sentence once
							const breaksCheck = await browser.eval(`(() => {
								return [...document.querySelectorAll('[data-dev-section]')].map((sec) => {
									const id = sec.getAttribute('data-dev-section');
									const svgText = [...sec.querySelectorAll('svg text')].map((el) => el.textContent?.trim() ?? '').join(' ');
									const badges = [...sec.querySelectorAll('[data-break-badge]')].map((el) => ({
										attr: el.getAttribute('data-break-badge') ?? '',
										text: el.textContent?.trim() ?? '',
									}));
									const notes = [...sec.querySelectorAll('[data-chart-break-notes] [data-break-note-num]')].map((el) => ({
										num: el.getAttribute('data-break-note-num') ?? '',
										visibleNum: el.querySelector('.break-num-badge')?.textContent?.trim() ?? '',
										year: el.getAttribute('data-break-note-year'),
									}));
									const decisionMarks = [...sec.querySelectorAll('svg [data-decision-mark]')].map((el) => ({
										year: el.getAttribute('data-decision-mark') ?? '',
										text: el.textContent?.trim() ?? '',
									}));
									const hasLeadDecision = Boolean(sec.querySelector('[data-tax-rates-lead-break]'));
									const breakLegText = sec.querySelector('[data-history-break-legend], [data-step-break-legend]')?.textContent?.trim() ?? '';
									const secText = sec.innerText ?? '';
									return { id, svgText, badges, notes, decisionMarks, hasLeadDecision, breakLegText, secText };
								});
							})()`);
							const isEn = route.startsWith("/en/");
							for (const bc of breaksCheck) {
								assert.ok(
									!/neue Zählweise|new basis/i.test(bc.svgText),
									`${route} ${bc.id}: Director 5 forbids "neue Zählweise"/"new basis" inside SVG drawing`,
								);
								assert.equal(
									bc.badges.length,
									bc.notes.length,
									`${route} ${bc.id}: F5 / Director 5 requires SVG numbered badges (${bc.badges.length}) == visible numbered notes below chart (${bc.notes.length})`,
								);
								assert.deepEqual(
									[...bc.badges.map((b) => b.text)].sort((a, b) => Number(a) - Number(b)),
									[...bc.notes.map((n) => n.visibleNum)].sort((a, b) => Number(a) - Number(b)),
									`${route} ${bc.id}: F5 visible note number text must equal each SVG badge`,
								);
								const noteYears = bc.notes.map((n) => n.year).filter(Boolean);
								assert.equal(
									new Set(noteYears).size,
									noteYears.length,
									`${route} ${bc.id}: Director 5 requires at most one note per year (got ${noteYears.join(",")})`,
								);
							}
							const debtBc = breaksCheck.find((b) => b.id === "debt");
							assert.ok(debtBc && debtBc.badges.length >= 4, `${route}: debt chart must have numbered break badges`);
							assert.ok(
								debtBc.badges.every((b) => /^\d+$/.test(b.text)),
								`${route}: Director 5 debt break marks must be numbers (1, 2, 3), got ${JSON.stringify(debtBc.badges)}`,
							);
							assert.equal(
								debtBc.breakLegText,
								isEn ? "Break: counted differently from here" : "Bruch: ab hier anders gezählt",
								`${route}: Director 5 break legend text mismatch`,
							);
							const ratesBc = breaksCheck.find((b) => b.id === "tax-rates");
							assert.ok(ratesBc, `${route}: missing tax-rates section`);
							assert.equal(
								ratesBc.decisionMarks.length,
								1,
								`${route}: F5 / Director 6 tax-rates SVG must render 1 decision mark (not an orphan numbered badge)`,
							);
							assert.equal(
								ratesBc.hasLeadDecision,
								true,
								`${route}: tax-rates section must carry the lead decision sentence`,
							);
							assert.match(
								ratesBc.breakLegText,
								isEn ? /decision/i : /beschluss/i,
								`${route}: Director 6 tax-rates legend must identify 2025 as a decision, got "${ratesBc.breakLegText}"`,
							);
							const ratePhrase = isEn ? "425 to 600 percent" : "425 auf 600 Prozent";
							const occurrences = ratesBc.secText.split(ratePhrase).length - 1;
							assert.equal(
								occurrences,
								1,
								`${route}: Director 6 requires 2025 rate-rise sentence ONCE on the page, found ${occurrences} times`,
							);

							// Director 7 & 8: calm resident sentences above charts (<= 2 sentences, <= 3 amounts, newest year first,
							// zero jargon) and ALL source-difference paragraphs folded inside <details>
							const proseCheck = await browser.eval(`(() => {
								const sections = [...document.querySelectorAll('[data-dev-section]')].map((sec) => {
									const id = sec.getAttribute('data-dev-section');
									const p = sec.querySelector('[data-question-sentence]');
									const text = p?.textContent?.trim() ?? '';
									const outsideDiffs = [...sec.querySelectorAll('[data-shared-year-diff], [data-debt-non-public-note], [data-source-transition-note]')]
										.filter((el) => !el.closest('details')).length;
									const insideDiffs = [...sec.querySelectorAll('details [data-shared-year-diff], details [data-debt-non-public-note], details [data-source-transition-note]')].length;
									return { id, text, outsideDiffs, insideDiffs };
								});
								return sections;
							})()`);
							const forbiddenRe = isEn
								? /\b(core budget|not adjusted for inflation)\b|§§/i
								: /\b(Ansatz|Ist|Kernhaushalt|Istaufkommen)\b|nicht preisbereinigt|§§/;
							for (const pc of proseCheck) {
								assert.equal(
									pc.outsideDiffs,
									0,
									`${route} ${pc.id}: Director 8 requires all source-difference notes inside <details>, found ${pc.outsideDiffs} outside`,
								);
								assert.ok(
									!forbiddenRe.test(pc.text),
									`${route} ${pc.id}: Director 7 forbids jargon above chart: "${pc.text}"`,
								);
								// Count sentences (protecting "Mio." / "Tsd." abbreviations and German thousands dots like "1.803")
								const stripped = pc.text.replace(/\b(?:Mio|Tsd)\./g, "X").replace(/(?<=\d)\.(?=\d)/g, "");
								const sentences = stripped
									.split(/[.!?]+/)
									.map((s) => s.trim())
									.filter(Boolean);
								assert.ok(
									sentences.length <= 2,
									`${route} ${pc.id}: Director 7 allows at most 2 sentences above chart (got ${sentences.length}): "${pc.text}"`,
								);
								if (pc.id !== "tax-rates") {
									const amounts =
										pc.text.match(
											/(?:€\s*[\d.,]+(?:\s*(?:million|thousand|Mio\.|Tsd\.))?|[\d.,]+\s*(?:Mio\.|Tsd\.)?\s*€)/g,
										) ?? [];
									assert.ok(
										amounts.length <= 3,
										`${route} ${pc.id}: Director 7 allows at most 3 amounts above chart (got ${amounts.length}): "${pc.text}"`,
									);
									const yrs = (pc.text.match(/\b20\d{2}\b/g) ?? []).map(Number);
									if (yrs.length >= 2 && pc.id !== "taxes") {
										assert.ok(
											yrs[0] >= yrs[1],
											`${route} ${pc.id}: Director 7 expects newest year first (got ${yrs.join(", ")}): "${pc.text}"`,
										);
									}
								}
							}
						}

						// Director 9 & 10: at 375px and 320px the whole time axis fits without sideways scrolling,
						// the last year is inside the viewport, visible SVG text is >= 10px effective, and legend items sit on 1 line
						if (
							(width === 320 || width === 375) &&
							(route === "/verlauf/" || route === "/en/trend/" || route === "/statistik/")
						) {
							const phoneCheck = await browser.eval(`(() => {
								const vw = document.documentElement.clientWidth;
								const scrolls = [...document.querySelectorAll('.chart-scroll')].map((el, idx) => ({
									idx,
									sw: Math.round(el.scrollWidth),
									cw: Math.round(el.clientWidth),
								}));
								const svgs = [...document.querySelectorAll('[data-aligned-year-svg]')]
									.filter((svg) => svg.getBoundingClientRect().width > 0)
									.map((svg, idx) => {
									const vbW = svg.viewBox?.baseVal?.width || 620;
									const rect = svg.getBoundingClientRect();
									const scale = rect.width / vbW;
									const labels = [
										...svg.querySelectorAll('.year-tick, .y-tick, .panel-title, .history-break-label, .step-break-label, .history-gap-label'),
									].filter((el) => getComputedStyle(el).display !== 'none');
									let minPx = Infinity;
									let minLabel = '';
									for (const el of labels) {
										const fs = Number.parseFloat(getComputedStyle(el).fontSize) || 0;
										const rendered = fs * scale;
										if (rendered < minPx) {
											minPx = rendered;
											minLabel = el.textContent?.trim() ?? '';
										}
									}
									const visibleTicks = [...svg.querySelectorAll('.year-tick')]
										.filter((el) => getComputedStyle(el).display !== 'none')
										.map((el) => {
											const r = el.getBoundingClientRect();
											return { year: el.textContent?.trim() ?? '', left: r.left, right: r.right };
										});
									const lastTick = visibleTicks[visibleTicks.length - 1] ?? null;
									return { idx, rectW: Math.round(rect.width), rectRight: Math.round(rect.right), scale, labelCount: labels.length, minPx, minLabel, visibleTicks, lastTick };
								});
								const legends = [...document.querySelectorAll('[data-dev-section] .chart-legend .leg-item')].map((el) => ({
									text: el.textContent?.trim() ?? '',
									height: Math.round(el.getBoundingClientRect().height),
								}));
								return { vw, scrolls, svgs, legends };
							})()`);
							assert.ok(phoneCheck.svgs.length >= 1, `${route} at ${width}px: expected aligned chart SVGs`);
							for (const sc of phoneCheck.scrolls) {
								assert.ok(
									sc.sw <= sc.cw + 1,
									`${route} at ${width}px chart-scroll ${sc.idx}: Director 9 forbids sideways chart scroll (scrollWidth=${sc.sw} > clientWidth=${sc.cw})`,
								);
							}
							for (const c of phoneCheck.svgs) {
								assert.ok(c.labelCount > 0, `${route} chart ${c.idx}: expected visible SVG text labels`);
								assert.ok(
									c.lastTick && c.lastTick.right <= phoneCheck.vw + 2,
									`${route} chart ${c.idx} at ${width}px: Director 9 requires last year (${c.lastTick?.year}) inside viewport (right=${Math.round(c.lastTick?.right ?? 0)} > vw=${phoneCheck.vw})`,
								);
								for (let i = 1; i < c.visibleTicks.length; i++) {
									const gap = c.visibleTicks[i].left - c.visibleTicks[i - 1].right;
									assert.ok(
										gap >= 6,
										`${route} chart ${c.idx} at ${width}px: visible ticks ${c.visibleTicks[i - 1].year}/${c.visibleTicks[i].year} collide (gap=${gap.toFixed(1)}px)`,
									);
								}
								assert.ok(
									c.minPx >= 10,
									`${route} chart ${c.idx} at ${width}px: Director 9 requires effective text >= 10px (got ${c.minPx.toFixed(1)}px on "${c.minLabel}", svg width=${c.rectW}px)`,
								);
							}
							if (route === "/verlauf/" || route === "/en/trend/") {
								for (const lg of phoneCheck.legends) {
									assert.ok(
										lg.height <= 30,
										`${route} at ${width}px: Director 10 expects single-line legend entry, got height=${lg.height}px for "${lg.text}"`,
									);
								}
							}
						}

						// Run axe-core in light and dark themes at 320px and 1280px
						if (axeSource && (width === 320 || width === 1280)) {
							for (const theme of ["light", "arbo-dark"]) {
								await browser.eval(
									theme === "arbo-dark"
										? 'document.documentElement.dataset.theme = "arbo-dark"'
										: "delete document.documentElement.dataset.theme",
								);
								await browser.eval(axeSource);
								const violations = await browser.eval(
									`(async () => (await window.axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21aa"] })).violations.map((v) => ({ id: v.id, nodes: v.nodes.length })))()`,
								);
								assert.deepEqual(violations, [], `${width}px ${theme} ${route}: axe violations`);
							}
							await browser.eval("delete document.documentElement.dataset.theme");
						}
					}
				}

				// Print media verification on /verlauf/
				await browser.setViewport(1280, 900);
				await browser.goto(`${server.origin}/verlauf/`);
				await browser.send("Emulation.setEmulatedMedia", { media: "print" });
				const printCheck = await browser.eval(`(() => {
					const jump = document.querySelector("[data-dev-jump-nav]");
					const wrap = document.querySelector(".dev-table-wrap");
					return {
						jumpDisplay: jump ? getComputedStyle(jump).display : null,
						wrapOverflow: wrap ? getComputedStyle(wrap).overflowX : null,
					};
				})()`);
				assert.equal(printCheck.jumpDisplay, "none", "jump nav must hide in print");
				assert.equal(printCheck.wrapOverflow, "visible", "table wrapper must not clip in print");
			} finally {
				await browser.close();
				await server.close();
			}
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

// ---------------------------------------------------------------------------
// Optional local real-data verification when `.workpack/hh-history-web/input` exists
// ---------------------------------------------------------------------------

test("Real Malente datasets (when present in .workpack input): model builds all 4 questions cleanly", async (t) => {
	const realStatsPath = path.join(
		repoRoot,
		".workpack/hh-history-web/input/finanzstatistik/api/v1/finance-stats/010550028028.json",
	);
	const realBudgetPath = path.join(repoRoot, ".workpack/hh-history-web/input/haushalt-api/v1/budget/010550028028.json");
	const realTaxOvPath = path.join(
		repoRoot,
		".workpack/hh-history-web/input/haushalt-api/v1/budget/010550028028/tax-overview.json",
	);
	const realPopPath = path.join(
		repoRoot,
		".workpack/hh-history-web/input/bevoelkerung/api/v1/population/010550028028.json",
	);
	try {
		await access(realStatsPath);
		await access(realBudgetPath);
		await access(realTaxOvPath);
		await access(realPopPath);
	} catch {
		t.skip("real workpack input not present in this checkout");
		return;
	}

	const [stats, budget, taxOverview, population] = await Promise.all([
		readFile(realStatsPath, "utf8").then(JSON.parse),
		readFile(realBudgetPath, "utf8").then(JSON.parse),
		readFile(realTaxOvPath, "utf8").then(JSON.parse),
		readFile(realPopPath, "utf8").then(JSON.parse),
	]);
	const accountsByYear = new Map();
	for (const fy of budget.years ?? []) {
		if (!fy.accounts) continue;
		const accPath = path.join(
			repoRoot,
			`.workpack/hh-history-web/input/haushalt-api/v1/budget/010550028028/accounts/${fy.fiscal_year}.json`,
		);
		accountsByYear.set(fy.fiscal_year, JSON.parse(await readFile(accPath, "utf8")));
	}

	const statsModel = prepareFinanceStatsPageModel(stats, population, "de");
	assert.equal(statsModel.taxRatesChart?.firstYear, 2004);
	assert.equal(statsModel.taxRatesChart?.lastYear, 2026);
	assert.ok(statsModel.taxRatesChart?.leadBreakSentence?.includes("425 auf 600 Prozent"));

	const realSeries = buildSyntheticSeries({ budget, accountsDocsByYear: accountsByYear, taxOverview });
	const devModel = prepareDevelopmentPageModel({
		financeStats: stats,
		population,
		budget,
		series: realSeries,
		accountingSwitch: { doppikSinceYear: 2019, doppikSince: "2019-01-01", source: "instance.toml" },
		locale: "de",
	});
	assert.equal(devModel.municipality, "Malente");
	assert.equal(devModel.firstYear, 2004);
	assert.equal(devModel.lastYear, 2026);
	const realTotalIdx = devModel.debt?.columns.findIndex((col) => col.key === "total") ?? -1;
	assert.equal(devModel.debt?.tableRows.find((r) => r.year === 2021)?.cells[realTotalIdx]?.state, "missing");
	assert.equal(
		devModel.debt?.chart.breakNotes.length,
		5,
		`Director 1 & 5: real Malente debt chart carries 5 unique break notes (2010, 2013, 2016, 2019, 2022), got ${devModel.debt?.chart.breakNotes.length ?? 0}`,
	);
	assert.ok(devModel.taxes?.sharedYearDiffNote?.includes("2024"));
	assert.ok(
		!/leicht/i.test(devModel.taxes?.sharedYearDiffNote ?? ""),
		`F3 (real Malente): taxes sharedYearDiffNote must not say "leicht": ${devModel.taxes?.sharedYearDiffNote}`,
	);
	for (const expectedDiff of ["21.143", "135.090", "106.356"]) {
		assert.ok(
			devModel.taxes?.sharedYearDiffNote?.includes(expectedDiff),
			`F3 (real Malente): taxes sharedYearDiffNote must name computed 2024 diff ${expectedDiff}, got: ${devModel.taxes?.sharedYearDiffNote}`,
		);
	}
	assert.ok(devModel.taxRates?.leadBreakSentence?.includes("425 auf 600 Prozent"));
	assert.ok(devModel.districtState?.sharedYearDiffNote?.includes("2025"));
	assert.ok(
		devModel.districtState?.sharedYearDiffNote?.includes("380") &&
			devModel.districtState?.sharedYearDiffNote?.includes("225"),
		`F3 (real Malente): districtState sharedYearDiffNote must name computed 2025 diffs (380, 225), got: ${devModel.districtState?.sharedYearDiffNote}`,
	);

	// F6: on real Malente data, /haushalt-kompakt.txt & /en/budget-brief.txt stay <= 9,000 chars AND give
	// an explanatory sentence (not bare years) for EVERY documented debt break year (2010, 2013, 2016, 2019, 2022, 2024).
	const docs = JSON.parse(
		await readFile(
			path.join(repoRoot, ".workpack/hh-history-web/input/haushalt-api/v1/budget/010550028028/documents.json"),
			"utf8",
		),
	);
	for (const locale of ["de", "en"]) {
		const briefs = renderCompactBriefs({
			budget,
			snapshots: new Map(),
			detailsByPlanYear: new Map(),
			accountsByYear,
			documents: docs.documents,
			population,
			financeStats: stats,
			taxOverview,
			topics: [],
			supplements: null,
			locale,
			site: new URL("https://haushalt.malenter.de"),
		});
		const overview = briefs.find((b) => b.topic === "overview");
		assert.ok(overview, `${locale}: missing overview brief`);
		assert.ok(overview.chars <= 9000, `${locale}: overview brief exceeds 9000 chars (${overview.chars})`);
		const debtBrief = briefs.find((b) => b.topic === "debt" && !b.isIndex);
		assert.ok(debtBrief, `${locale}: missing debt brief`);
		assert.ok(debtBrief.chars <= 9000, `${locale}: debt brief exceeds 9000 chars (${debtBrief.chars})`);
		// M1 (review 3): debt table MUST keep every year (2006..2024), never drop years to make room for break prose
		const debtTableYears = new Set(
			[...debtBrief.text.matchAll(/^\|(20\d{2})\|[^|\n]*\|[^|\n]*\|[^|\n]*\|[^|\n]*\|$/gm)].map((m) => Number(m[1])),
		);
		for (let yr = 2006; yr <= 2024; yr++) {
			assert.ok(
				debtTableYears.has(yr),
				`${locale}: M1 debt table dropped year ${yr} (kept only: ${[...debtTableYears].sort().join(", ")})`,
			);
		}
		const breakLine = debtBrief.text.split("\n").find((l) => /Brüche|Breaks/i.test(l));
		assert.ok(breakLine, `${locale}: missing breaks line in debt brief`);
		for (const yr of [2010, 2013, 2016, 2019, 2022, 2024]) {
			assert.match(
				breakLine,
				new RegExp(`\\b${yr}\\s*\\([^)]+\\):\\s*[^|\\n]{8,}`),
				`${locale}: M1 break year ${yr} must name affected series and concise reason, got: ${breakLine}`,
			);
		}
		// L1 (review 3): rate row in taxes brief is split per side of the 2025 break
		const taxesBrief = briefs.find((b) => b.topic === "taxes");
		assert.ok(taxesBrief, `${locale}: missing taxes brief`);
		const rateBLine = taxesBrief.text
			.split("\n")
			.find((l) => l.startsWith("|") && /Grundsteuer B|Property tax B/i.test(l) && /%/.test(l));
		assert.ok(rateBLine, `${locale}: L1 missing Property tax B rate row`);
		assert.ok(
			!/2004[^|;\n]*→[^|;\n]*2026/.test(rateBLine),
			`${locale}: L1 Property tax B rate row must not span across 2025 break: ${rateBLine}`,
		);
	}
});

test("M1 & L1 (synthetic CI): compact overview keeps every debt year with concise breaks and taxes brief splits rate row at breaks", async () => {
	const richStats = await buildRichStatsFixture("999990000000", "Musterstadt");
	const pop = JSON.parse(await readFile(popFixturePath, "utf8"));
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const docs = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/documents.json"), "utf8"));
	const taxOverview = buildSampleTaxOverview("999990000000", "Musterstadt");

	for (const locale of ["de", "en"]) {
		const briefs = renderCompactBriefs({
			budget,
			snapshots: new Map(),
			detailsByPlanYear: new Map(),
			accountsByYear: new Map(),
			documents: docs.documents,
			population: pop,
			financeStats: richStats,
			taxOverview,
			topics: [],
			supplements: null,
			locale,
			site: new URL("https://haushalt.malenter.de"),
		});
		const overview = briefs.find((b) => b.topic === "overview");
		assert.ok(overview, `${locale}: missing overview brief`);
		assert.ok(overview.chars <= 9000, `${locale}: overview ${overview.chars} must fit <= 9000`);
		const debtBrief = briefs.find((b) => b.topic === "debt" && !b.isIndex);
		assert.ok(debtBrief, `${locale}: missing debt brief`);
		assert.ok(debtBrief.chars <= 9000, `${locale}: debt brief ${debtBrief.chars} must fit <= 9000`);
		const debtTableYears = new Set(
			[...debtBrief.text.matchAll(/^\|(20\d{2})\|[^|\n]*\|[^|\n]*\|[^|\n]*\|[^|\n]*\|$/gm)].map((m) => Number(m[1])),
		);
		for (const yr of [2009, 2010, 2016, 2019, 2020, 2022, 2023, 2024]) {
			assert.ok(
				debtTableYears.has(yr),
				`${locale}: M1 debt table must keep year ${yr} (kept: ${[...debtTableYears].sort().join(", ")})`,
			);
		}
		const breakLine = debtBrief.text.split("\n").find((l) => /Brüche|Breaks/i.test(l));
		assert.ok(breakLine, `${locale}: missing breaks line in debt brief`);
		for (const yr of [2010, 2013, 2016, 2019, 2022, 2024]) {
			assert.match(
				breakLine,
				new RegExp(`\\b${yr}\\s*\\([^)]+\\):\\s*[^|\\n]{8,}`),
				`${locale}: M1 break year ${yr} must name series and concise reason: ${breakLine}`,
			);
		}
		const taxesBrief = briefs.find((b) => b.topic === "taxes");
		assert.ok(taxesBrief, `${locale}: missing taxes brief`);
		const rateBLine = taxesBrief.text
			.split("\n")
			.find((l) => l.startsWith("|") && /Grundsteuer B|Property tax B/i.test(l) && /%/.test(l));
		assert.ok(rateBLine, `${locale}: L1 missing Property tax B rate row`);
		assert.ok(
			!/2004[^|;\n]*→[^|;\n]*2026/.test(rateBLine),
			`${locale}: L1 rate row must split per side of 2025 break: ${rateBLine}`,
		);
	}
});

test("Review 2 F1: district overview table and CSV headers state EUR rounded to 1,000, never T€ with whole-euro values", async () => {
	const richStats = await buildRichStatsFixture("999990000000", "Musterstadt");
	const pop = JSON.parse(await readFile(popFixturePath, "utf8"));
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const taxOverview = buildSampleTaxOverview("999990000000", "Musterstadt");

	const series = buildSyntheticSeries({ budget, taxOverview });

	for (const locale of ["de", "en"]) {
		const model = prepareDevelopmentPageModel({
			financeStats: richStats,
			population: pop,
			budget,
			series,
			accountingSwitch: { doppikSinceYear: 2019, doppikSince: "2019-01-01", source: "instance.toml" },
			locale,
		});
		assert.ok(model.districtState, `${locale}: missing districtState section`);
		const decoded = decodeDataCsv(model.districtState.csvHref);
		const lines = decoded.trim().split(/\r?\n/);
		const headers = lines[0].split(/,(?=(?:[^"]*"[^"]*")*[^"]*$)/).map((c) => c.replace(/^"|"$/g, ""));
		const row2025 = lines
			.find((l) => l.startsWith("2025,"))
			?.split(/,(?=(?:[^"]*"[^"]*")*[^"]*$)/)
			.map((c) => c.replace(/^"|"$/g, ""));
		assert.ok(row2025, `${locale}: missing 2025 row in district CSV`);

		const overviewIndices = headers.map((h, i) => ({ h, i })).filter(({ h }) => /Übersicht|overview/i.test(h));
		assert.ok(
			overviewIndices.length >= 2,
			`${locale}: expected overview columns in district CSV: ${headers.join(" | ")}`,
		);
		for (const { h, i } of overviewIndices) {
			const val = Number(row2025[i]);
			if (!Number.isNaN(val) && val >= 100000) {
				assert.ok(
					!/T€|€1,000\)/.test(h),
					`${locale}: F1 overview CSV header "${h}" implies thousands while value is whole euros (${val})`,
				);
			}
			assert.ok(
				/\bEUR\b/.test(h) && /1[.,]000/.test(h),
				`${locale}: F1 overview CSV header "${h}" must state EUR rounded to 1,000`,
			);
			assert.ok(!/\(EUR\)\s*\(EUR\)|\bEUR\b.*\bEUR\b/.test(h), `${locale}: F1 duplicate EUR unit in header "${h}"`);
		}
	}
});

test("Review 2 F2: taxes shared-year difference note states computed differences without unbacked cause claims", async () => {
	const richStats = await buildRichStatsFixture("999990000000", "Musterstadt");
	for (const ind of richStats.indicators) {
		if (/tax_.*revenue|tax_share/.test(ind.code)) {
			ind.source_wording = "Annual tax report (custom wording without cause)";
		}
	}
	const pop = JSON.parse(await readFile(popFixturePath, "utf8"));
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const taxOverview = buildSampleTaxOverview("999990000000", "Musterstadt");
	const acc2024 = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/accounts/2024.json"), "utf8"),
	);
	const series = buildSyntheticSeries({ budget, accountsDocsByYear: new Map([[2024, acc2024]]), taxOverview });

	for (const locale of ["de", "en"]) {
		const model = prepareDevelopmentPageModel({
			financeStats: richStats,
			population: pop,
			budget,
			series,
			accountingSwitch: { doppikSinceYear: 2019, doppikSince: "2019-01-01", source: "instance.toml" },
			locale,
		});
		const note = model.taxes?.sharedYearDiffNote ?? "";
		assert.ok(note.includes("2024"), `${locale}: missing 2024 taxes shared-year note`);
		assert.ok(
			!/Kassen|Ergebnisrechnung|cash-basis|accrual/i.test(note),
			`${locale}: F2 taxes shared-year note must not assert an unbacked accounting-basis cause: "${note}"`,
		);
	}
});

test("Review 2 F3: district-state lead sentence names Schlüsselzuweisungen / key grants beside the first amount", async () => {
	const richStats = await buildRichStatsFixture("999990000000", "Musterstadt");
	const pop = JSON.parse(await readFile(popFixturePath, "utf8"));
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const taxOverview = buildSampleTaxOverview("999990000000", "Musterstadt");

	const series = buildSyntheticSeries({ budget, taxOverview });

	for (const locale of ["de", "en"]) {
		const model = prepareDevelopmentPageModel({
			financeStats: richStats,
			population: pop,
			budget,
			series,
			accountingSwitch: { doppikSinceYear: 2019, doppikSince: "2019-01-01", source: "instance.toml" },
			locale,
		});
		const sentence = model.districtState?.sentence ?? "";
		const firstSentence = sentence.replace(/\b(?:Mio|Tsd)\./g, "X").split(/\.\s+/)[0] ?? "";
		const grantsTerm = locale === "de" ? "Schlüsselzuweisungen" : "key grants";
		const levyTerm = locale === "de" ? "Kreisumlage" : "district levy";
		assert.ok(
			firstSentence.includes(grantsTerm),
			`${locale}: F3 first sentence must name "${grantsTerm}" beside the first amount: "${sentence}"`,
		);
		assert.ok(
			firstSentence.includes(levyTerm),
			`${locale}: F3 first sentence must name "${levyTerm}" beside the second amount: "${sentence}"`,
		);
	}
});

test("Review 2 F4: /statistik/ all-indicators table marks cells at documented break years including yoy percentages", async () => {
	const richStats = await buildRichStatsFixture("999990000000", "Musterstadt");
	richStats.indicators = richStats.indicators.filter((i) => i.code !== "debt_core_yoy_pct");
	richStats.indicators.push({
		code: "debt_core_yoy_pct",
		label_de: "Veränderung der Verschuldung gegenüber Vorjahr",
		label_en: "Year-on-year change in debt",
		unit: "percent",
		source_key: "sh_real_tax_comparison",
		source_wording: "Schuldenstatistik",
		breaks: [
			{
				fiscal_year: 2016,
				kind: "definition",
				text_de: "Ab 2016 zählen Einheitskassen mit.",
				text_en: "From 2016 onward, shared cash offices are included.",
			},
		],
		values: [
			{ fiscal_year: 2015, value: 6.5 },
			{ fiscal_year: 2016, value: 27.2 },
			{ fiscal_year: 2017, value: 9.6 },
		],
	});
	const enrichedStats = buildSyntheticFinanceStats(richStats);
	const pop = JSON.parse(await readFile(popFixturePath, "utf8"));
	const statsModel = prepareFinanceStatsPageModel(enrichedStats, pop, "de");
	const yoyRow = statsModel.allTable.rows.find((r) => r.code === "debt_core_yoy_pct");
	assert.ok(yoyRow, "F4: missing debt_core_yoy_pct row in allTable");
	const idx2015 = statsModel.allTable.yearsAsc.indexOf(2015);
	const idx2016 = statsModel.allTable.yearsAsc.indexOf(2016);
	assert.ok(idx2015 >= 0 && idx2016 >= 0, "F4: missing 2015/2016 columns");
	assert.equal(yoyRow.cellBreaks?.[idx2015], null, "F4: non-break year 2015 must not carry a cell break");
	assert.equal(yoyRow.cells[idx2015]?.display.includes("%"), true, "a year without a break keeps its percentage");
	assert.equal(yoyRow.cells[idx2016]?.display, "nicht vergleichbar", "no percentage across a break");
	assert.equal(yoyRow.cells[idx2016]?.exact, "nicht vergleichbar", "no percentage across a break in the title either");
	for (const row of statsModel.euroDebt?.totalRows ?? []) {
		if (row.hasBreak) assert.equal(row.yoyFormatted, null, `${row.fiscalYear}: no percentage across a break`);
	}
	assert.ok(
		yoyRow.cellBreaks?.[idx2016]?.includes("Einheitskassen"),
		`F4: break year 2016 yoy cell must carry break note, got: ${yoyRow.cellBreaks?.[idx2016]}`,
	);
});

test("Review 2 F5: development model resolves account codes from tax-overview API including 4112000 key grants", async () => {
	const richStats = await buildRichStatsFixture("999990000000", "Musterstadt");
	const pop = JSON.parse(await readFile(popFixturePath, "utf8"));
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const taxOverview = buildSampleTaxOverview("999990000000", "Musterstadt");

	// Remap overview lines to alternate / 4112000 account selectors (none of the old hardcoded 4012000/4111000/5372000).
	const gbLine = taxOverview.lines.find((l) => l.code === "grundsteuer_b");
	const kgLine = taxOverview.lines.find((l) => l.code === "schluesselzuweisungen");
	const dlLine = taxOverview.lines.find((l) => l.code === "kreisumlage");
	assert.ok(gbLine && kgLine && dlLine);
	gbLine.account = "3012000";
	kgLine.account = "4112000";
	dlLine.account = "5379000";

	const accounts2024 = {
		release: budget.release,
		area: budget.area,
		fiscal_year: 2024,
		document: budget.plans[0].document,
		columns: [{ fiscal_year: 2024, role: "actual", label: "Ergebnis 2024" }],
		result: [
			{
				row: 1,
				label: "Steuern",
				feeds: 10,
				sign: 1,
				amounts: [1920000],
				items: [{ item: "3012000", label: "Grundsteuer B", amounts: [1920000], page: 10 }],
			},
			{
				row: 2,
				label: "Zuweisungen",
				feeds: 10,
				sign: 1,
				amounts: [4500000],
				items: [{ item: "4112000", label: "Schlüsselzuweisungen Zentrale Orte", amounts: [4500000], page: 11 }],
			},
			{
				row: 15,
				label: "Transferaufwendungen",
				feeds: 18,
				sign: 1,
				amounts: [4400000],
				items: [{ item: "5379000", label: "Kreisumlage", amounts: [4400000], page: 12 }],
			},
		],
		financial: [],
		checks: { plan_comparisons: [], previous_year: null },
	};

	const series = buildSyntheticSeries({ budget, accountsDocsByYear: new Map([[2024, accounts2024]]), taxOverview });
	const model = prepareDevelopmentPageModel({
		financeStats: richStats,
		population: pop,
		budget,
		series,
		accountingSwitch: { doppikSinceYear: 2019, doppikSince: "2019-01-01", source: "instance.toml" },
		locale: "de",
	});

	const taxAccRow2024 = model.taxes?.tableRows.find((r) => r.year === 2024 && r.sourceKind === "accounts");
	assert.equal(
		taxAccRow2024?.values[0]?.state,
		"value",
		"F5: taxes accounts must resolve property tax B from taxOverview.account (3012000)",
	);
	const distRow2024 = model.districtState?.tableRows.find((r) => r.year === 2024);
	assert.equal(
		distRow2024?.keyGrantsAccounts.state,
		"value",
		"F5: district-state accounts must resolve 4112000 key grants from taxOverview.account",
	);
	assert.equal(
		distRow2024?.keyGrantsAccounts.state === "value" ? distRow2024.keyGrantsAccounts.formatted.exact : null,
		distRow2024?.keyGrantsOverview.state === "value" ? distRow2024.keyGrantsOverview.formatted.exact : null,
		"F5: 4112000 accounts series must equal overview line in shared year 2024",
	);
	assert.equal(
		distRow2024?.districtLevyAccounts.state,
		"value",
		"F5: district-state accounts must resolve district levy from taxOverview.account (5379000)",
	);

	// Also verify a prefix selector ("411") sums both 4111000 and 4112000 key grants in the shared year.
	kgLine.account = "411";
	accounts2024.result[1].items = [
		{ item: "4111000", label: "Schlüsselzuweisungen Land", amounts: [4250000], page: 11 },
		{ item: "4112000", label: "Schlüsselzuweisungen Zentrale Orte", amounts: [250000], page: 11 },
	];
	const seriesPrefix = buildSyntheticSeries({
		budget,
		accountsDocsByYear: new Map([[2024, accounts2024]]),
		taxOverview,
	});
	const modelPrefix = prepareDevelopmentPageModel({
		financeStats: richStats,
		population: pop,
		budget,
		series: seriesPrefix,
		accountingSwitch: { doppikSinceYear: 2019, doppikSince: "2019-01-01", source: "instance.toml" },
		locale: "de",
	});
	const distPrefix2024 = modelPrefix.districtState?.tableRows.find((r) => r.year === 2024);
	assert.equal(
		distPrefix2024?.keyGrantsAccounts.state === "value" ? distPrefix2024.keyGrantsAccounts.formatted.exact : null,
		distPrefix2024?.keyGrantsOverview.state === "value" ? distPrefix2024.keyGrantsOverview.formatted.exact : null,
		"F5: prefix selector '411' must sum 4111000 + 4112000 to match overview in 2024",
	);
});

test("Review 3 F2: a shared-year note states the difference and no cause the data does not name", async () => {
	const { copy } = await import("../src/copy/index.ts");
	for (const locale of ["de", "en"]) {
		const note = copy[locale].development.q1SharedYearDiff;
		assert.match(note, /\{diff\}/);
		assert.doesNotMatch(note, /\b(weil|wegen|due to|because)\b/i);
	}
});

test("Review 1 L-1: debt lead sentence never compares across a population.censuses break marked on the chart", async () => {
	const baseStats = JSON.parse(await readFile(statsFixturePath, "utf8"));
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const popRaw = JSON.parse(await readFile(popFixturePath, "utf8"));
	const popWith2022 = buildSyntheticPopulation({
		...popRaw,
		figures: [
			{
				fiscal_year: 2019,
				reference_date: "2019-12-31",
				residents: 10000,
				basis: "Fortschreibung auf Grundlage des Zensus 2011",
				document_sha256: "a".repeat(64),
			},
			{
				fiscal_year: 2022,
				reference_date: "2022-12-31",
				residents: 9800,
				basis: "Fortschreibung auf Grundlage des Zensus 2022",
				document_sha256: "b".repeat(64),
			},
			{
				fiscal_year: 2024,
				reference_date: "2024-12-31",
				residents: 9900,
				basis: "Fortschreibung auf Grundlage des Zensus 2022",
				document_sha256: "c".repeat(64),
			},
		],
	});

	const wegSrc = baseStats.sources.find((s) => s.key === "wegweiser_finances");
	const perResNoBreaks = buildSyntheticFinanceStats({
		...baseStats,
		sources: [wegSrc],
		indicators: [
			{
				code: "wegweiser_debt_core_per_resident",
				label_de: "Schulden Kernhaushalt je Einwohner",
				label_en: "Core-budget debt per resident",
				unit: "EUR_per_resident",
				source_key: wegSrc.key,
				values: [
					{ fiscal_year: 2019, value: 100, value_exact: "100.00" },
					{ fiscal_year: 2022, value: 130, value_exact: "130.00" },
					{ fiscal_year: 2024, value: 150, value_exact: "150.00" },
				],
				breaks: [],
			},
		],
	});

	const model = prepareDevelopmentPageModel({
		financeStats: perResNoBreaks,
		population: popWith2022,
		budget,
		series: null,
		accountingSwitch: null,
		locale: "de",
	});
	assert.ok(model.debt !== null);
	assert.ok(
		model.debt.chart.breakNotes.some((b) => b.year === 2022),
		"chart must mark the 2022 census break from population.censuses",
	);
	assert.doesNotMatch(
		model.debt.sentence,
		/\b2019\b/,
		`debt lead sentence must not compare across the 2022 census break: ${model.debt.sentence}`,
	);
	assert.match(model.debt.sentence, /\b2022\b/);
	assert.match(model.debt.sentence, /\b2024\b/);

	// When the census break falls on the latest year itself, emit a single-year latest sentence.
	const perResEndsAtBreak = buildSyntheticFinanceStats({
		...baseStats,
		sources: [wegSrc],
		indicators: [
			{
				code: "wegweiser_debt_core_per_resident",
				label_de: "Schulden Kernhaushalt je Einwohner",
				label_en: "Core-budget debt per resident",
				unit: "EUR_per_resident",
				source_key: wegSrc.key,
				values: [
					{ fiscal_year: 2019, value: 100, value_exact: "100.00" },
					{ fiscal_year: 2022, value: 130, value_exact: "130.00" },
				],
				breaks: [],
			},
		],
	});
	const modelBreakAtEnd = prepareDevelopmentPageModel({
		financeStats: perResEndsAtBreak,
		population: popWith2022,
		budget,
		series: null,
		accountingSwitch: null,
		locale: "de",
	});
	assert.ok(modelBreakAtEnd.debt !== null);
	assert.doesNotMatch(
		modelBreakAtEnd.debt.sentence,
		/\b2019\b/,
		`single-year latest sentence must not compare across 2022 break: ${modelBreakAtEnd.debt.sentence}`,
	);
	assert.match(modelBreakAtEnd.debt.sentence, /\b2022\b/);
});
