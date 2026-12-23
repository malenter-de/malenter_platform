// Unit tests for official finance-statistics formatting, view models,
// census-break detection, colour mapping, 2021 non-public debt handling,
// labels/units strictly from the API answer, CSV export, and glossary terms.

import assert from "node:assert/strict";
import { access, cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { glossaryTermIds, statisticsAlternates, statisticsRoute } from "../src/i18n/routes.ts";
import { INCOME_SLOT } from "../src/lib/colours.ts";
import {
	buildFinanceStatsMethodBody,
	detectFinanceStatsCensusBreaks,
	formatStatValue,
	indicatorColourSlot,
	prepareFinanceStatsPageModel,
	selectDebtPerResidentForYear,
	selectNewestDebtPerResident,
} from "../src/lib/finance-stats.ts";
import {
	formatPercentExact,
	formatPercentValue,
	formatSignedPercentExact,
	formatSignedPercentValue,
} from "../src/lib/format.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const popFixtureApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const statsFixtureApiRoot = path.join(pkgRoot, "tests/fixture/finanzstatistik/api");
const statsFixturePath = path.join(pkgRoot, "tests/fixture/finanzstatistik/api/v1/finance-stats/999990000000.json");
const popFixturePath = path.join(pkgRoot, "tests/fixture/population/api/v1/population/999990000000.json");
const NBSP = "\u00A0";
const MINUS = "\u2212";

function runAstroBuild(apiDir, outDir, { popApiDir, statsApiDir } = {}) {
	const extraEnv = {};
	if (popApiDir !== undefined) extraEnv.BEVOELKERUNG_API_DIR = popApiDir;
	if (statsApiDir !== undefined) extraEnv.FINANZSTATISTIK_API_DIR = statsApiDir;
	return buildSiteToOutDir(apiDir, outDir, extraEnv, { allowFailure: true });
}

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&#39;", "'")
		.replaceAll("&apos;", "'")
		.replaceAll("&quot;", '"')
		.replaceAll("&amp;", "&")
		.replace(/\s+/g, " ")
		.trim();
}

async function loadFixtureStats() {
	return JSON.parse(await readFile(statsFixturePath, "utf8"));
}

async function loadFixturePop() {
	return JSON.parse(await readFile(popFixturePath, "utf8"));
}

test("percent formatters use locale conventions and U+2212 minus sign", () => {
	assert.equal(formatPercentValue(420, "de"), `420${NBSP}%`);
	assert.equal(formatPercentValue(420, "en"), "420%");
	assert.equal(formatPercentValue(3.23, "de"), `3,2${NBSP}%`);
	assert.equal(formatPercentValue(3.23, "en"), "3.2%");
	assert.equal(formatPercentValue(-4.25, "de"), `${MINUS}4,3${NBSP}%`);
	assert.equal(formatPercentValue(-4.25, "en"), `${MINUS}4.3%`);

	assert.equal(formatPercentExact(420, "de"), `420${NBSP}%`);
	assert.equal(formatPercentExact(3.23, "de"), `3,23${NBSP}%`);
	assert.equal(formatPercentExact(3.23, "en"), "3.23%");
	assert.equal(formatPercentExact(-4.25, "de"), `${MINUS}4,25${NBSP}%`);
	assert.equal(formatPercentExact(-4.25, "en"), `${MINUS}4.25%`);

	assert.equal(formatSignedPercentValue(5.5, "de"), `+5,5${NBSP}%`);
	assert.equal(formatSignedPercentValue(5.5, "en"), "+5.5%");
	assert.equal(formatSignedPercentValue(4, "de"), `+4${NBSP}%`);
	assert.equal(formatSignedPercentValue(4, "en"), "+4%");
	assert.equal(formatSignedPercentValue(0, "de"), `0${NBSP}%`);
	assert.equal(formatSignedPercentValue(-1.8, "de"), `${MINUS}1,8${NBSP}%`);
	assert.equal(formatSignedPercentExact(3.23, "de"), `+3,23${NBSP}%`);
	assert.equal(formatSignedPercentExact(3.23, "en"), "+3.23%");
	assert.equal(formatSignedPercentExact(-4.25, "de"), `${MINUS}4,25${NBSP}%`);
});

test("formatStatValue formats EUR_per_resident in whole euros, percent in percent, and preserves exact value", () => {
	const dePerCap = formatStatValue(1285.75, "EUR_per_resident", "de");
	assert.equal(dePerCap.display, `1.286${NBSP}€`);
	assert.equal(dePerCap.exact, `1.285,75${NBSP}€`);

	const enPerCap = formatStatValue(1285.75, "EUR_per_resident", "en");
	assert.equal(enPerCap.display, "€1,286");
	assert.equal(enPerCap.exact, "€1,285.75");

	const negPerCap = formatStatValue(-42.35, "EUR_per_resident", "de");
	assert.equal(negPerCap.display, `${MINUS}42${NBSP}€`);
	assert.equal(negPerCap.exact, `${MINUS}42,35${NBSP}€`);

	const rate = formatStatValue(380, "percent", "de");
	assert.equal(rate.display, `380${NBSP}%`);
	assert.equal(rate.exact, `380${NBSP}%`);

	const yoyPosDe = formatStatValue(5.5, "percent", "de", { signed: true });
	assert.equal(yoyPosDe.display, `+5,5${NBSP}%`);
	assert.equal(yoyPosDe.exact, `+5,5${NBSP}%`);

	const yoyPosEn = formatStatValue(3.1, "percent", "en", { signed: true });
	assert.equal(yoyPosEn.display, "+3.1%");
	assert.equal(yoyPosEn.exact, "+3.1%");

	const eurShort = formatStatValue(13_150_000, "EUR", "de", { shortEur: true });
	assert.equal(eurShort.display, `13,2${NBSP}Mio.${NBSP}€`);
	assert.equal(eurShort.exact, `13.150.000${NBSP}€`);
});

test("indicatorColourSlot maps debt and spending to neutral (--hh-whole) and revenue/tax rates to INCOME_SLOT (--hh-income)", () => {
	for (const debtOrSpend of [
		"wegweiser_debt_core_per_resident",
		"debt_core_per_resident",
		"debt_core_total",
		"debt_non_public_total",
		"personnel_payments_per_resident",
		"social_benefits_per_resident",
		"capital_expenditure_per_resident",
	]) {
		assert.equal(indicatorColourSlot(debtOrSpend), "neutral", `${debtOrSpend} must use --hh-whole (neutral)`);
	}
	for (const rev of [
		"tax_revenue_4y_avg_per_resident",
		"grundsteuer_b_per_resident",
		"gewerbesteuer_net_per_resident",
		"key_grants_per_resident",
		"hebesatz_grundsteuer_b",
		"hebesatz_gewerbesteuer",
	]) {
		assert.equal(indicatorColourSlot(rev), INCOME_SLOT, `${rev} must use --hh-income (INCOME_SLOT)`);
	}
});

test("F1: detectFinanceStatsCensusBreaks marks breaks only where population basis changes or source_wording states a census", async () => {
	const pop = await loadFixturePop();
	const years2006To2024 = Array.from({ length: 19 }, (_, i) => 2006 + i);

	// Without population data and without census wording, no break may be fabricated.
	assert.deepEqual(detectFinanceStatsCensusBreaks(years2006To2024, "EUR_per_resident", null, "de"), []);
	assert.deepEqual(
		detectFinanceStatsCensusBreaks(
			years2006To2024,
			"EUR_per_resident",
			null,
			"de",
			"Verschuldung im Kernhaushalt (Euro je Einwohner:in)",
		),
		[],
	);

	// Population with constant non-census basis (no transition and no census year named) yields no breaks.
	const constantBasisPop = {
		...pop,
		figures: pop.figures.map((f) => ({ ...f, basis: "Fortschreibung" })),
	};
	assert.deepEqual(detectFinanceStatsCensusBreaks(years2006To2024, "EUR_per_resident", constantBasisPop, "de"), []);

	// Fixture population records Zensus 2011 and Zensus 2022: a 2006–2024 series marks BOTH 2011 and 2022,
	// localized for DE and EN, while a 2012–2024 series marks only 2022.
	const breaksFixturePopDe = detectFinanceStatsCensusBreaks(years2006To2024, "EUR_per_resident", pop, "de");
	assert.deepEqual(breaksFixturePopDe, [
		{ year: 2011, label: "Zensus 2011" },
		{ year: 2022, label: "Zensus 2022" },
	]);
	const breaksFixturePopEn = detectFinanceStatsCensusBreaks(years2006To2024, "EUR_per_resident", pop, "en");
	assert.deepEqual(breaksFixturePopEn, [
		{ year: 2011, label: "2011 census" },
		{ year: 2022, label: "2022 census" },
	]);
	assert.deepEqual(
		detectFinanceStatsCensusBreaks(
			Array.from({ length: 13 }, (_, i) => 2012 + i),
			"EUR_per_resident",
			pop,
			"de",
		).map((b) => b.year),
		[2022],
	);

	// Population recording both 2011 and 2022 basis transitions marks both years.
	const bothTransitionsPop = {
		...pop,
		figures: [
			{ ...pop.figures[0], reference_date: "2010-12-31", basis: "VZ 1987" },
			{ ...pop.figures[0], reference_date: "2011-12-31", basis: "Zensus 2011" },
			...pop.figures,
		],
	};
	assert.deepEqual(
		detectFinanceStatsCensusBreaks(years2006To2024, "EUR_per_resident", bothTransitionsPop, "de").map((b) => b.year),
		[2011, 2022],
	);

	// Explicit census statement in source_wording marks that year even without population data.
	const fromWording = detectFinanceStatsCensusBreaks(
		years2006To2024,
		"EUR_per_resident",
		null,
		"de",
		"Verschuldung je Einwohner (ab 2011 auf Basis Zensus 2011, ab 2022 Zensus 2022)",
	);
	assert.deepEqual(
		fromWording.map((b) => b.year),
		[2011, 2022],
	);

	// Series starting in 2022 does not cross the 2022 break.
	assert.deepEqual(detectFinanceStatsCensusBreaks([2022, 2023, 2024], "EUR_per_resident", pop, "de"), []);

	// Non-per-resident units never carry census breaks even with basis transitions or wording.
	assert.deepEqual(detectFinanceStatsCensusBreaks(years2006To2024, "percent", bothTransitionsPop, "de"), []);
	assert.deepEqual(detectFinanceStatsCensusBreaks(years2006To2024, "EUR", bothTransitionsPop, "de"), []);
});

test("prepareFinanceStatsPageModel reads labels and units strictly from the answer, leaves missing years empty, separates 2021 non-public debt, and exports CSV", async () => {
	const stats = await loadFixtureStats();
	const pop = await loadFixturePop();

	// Mutate two labels in the answer to prove the portal never substitutes its own label list (Req 5).
	const customDebtDe = "Benutzerdefinierte Schulden-Bezeichnung";
	const customDebtEn = "Custom Debt Answer Label";
	const customTaxDe = "Benutzerdefinierte Grundsteuer-Bezeichnung";
	const customTaxEn = "Custom Property Tax Answer Label";
	for (const ind of stats.indicators) {
		if (ind.code === "wegweiser_debt_core_per_resident") {
			ind.label_de = customDebtDe;
			ind.label_en = customDebtEn;
		}
		if (ind.code === "grundsteuer_b_per_resident") {
			ind.label_de = customTaxDe;
			ind.label_en = customTaxEn;
		}
	}

	const modelDe = prepareFinanceStatsPageModel(stats, pop, "de");
	const modelEn = prepareFinanceStatsPageModel(stats, pop, "en");

	// Req 5: labels come from the answer.
	assert.equal(modelDe.debtChart?.label, customDebtDe);
	assert.equal(modelEn.debtChart?.label, customDebtEn);
	const grundDe = modelDe.indicatorCharts.find((c) => c.code === "grundsteuer_b_per_resident");
	const grundEn = modelEn.indicatorCharts.find((c) => c.code === "grundsteuer_b_per_resident");
	assert.equal(grundDe?.label, customTaxDe);
	assert.equal(grundEn?.label, customTaxEn);

	// Req 2(a): debt bar chart spans 2006..2024, uses neutral slot, and marks both 2011 and 2022 census breaks from population basis.
	assert.ok(modelDe.debtChart);
	assert.equal(modelDe.debtChart.colorSlot, "neutral");
	assert.equal(modelDe.debtChart.slots.length, 19);
	assert.equal(modelDe.debtChart.slots[0].year, 2006);
	assert.equal(modelDe.debtChart.slots[18].year, 2024);
	assert.deepEqual(
		modelDe.debtChart.censusBreaks.map((b) => b.year),
		[2011, 2022],
	);

	// Req 2(b): all 7 key per-resident indicators present with missing years left empty (never zero).
	assert.equal(modelDe.indicatorCharts.length, 7);
	const taxAvg = modelDe.indicatorCharts.find((c) => c.code === "tax_revenue_4y_avg_per_resident");
	assert.ok(taxAvg);
	assert.equal(taxAvg.colorSlot, INCOME_SLOT);
	for (const missingYear of [2006, 2007, 2008]) {
		const slot = taxAvg.slots.find((s) => s.year === missingYear);
		assert.ok(slot, `slot ${missingYear} must exist on x-axis`);
		assert.equal(slot.present, false, `missing year ${missingYear} must have present=false`);
		assert.equal(slot.actualExpenses, null, `missing year ${missingYear} must be null, never 0`);
	}
	const gewerbe = modelDe.indicatorCharts.find((c) => c.code === "gewerbesteuer_net_per_resident");
	assert.ok(gewerbe);
	const slot2015 = gewerbe.slots.find((s) => s.year === 2015);
	assert.equal(slot2015?.present, false, "mid-series missing year 2015 must be empty");
	assert.equal(slot2015?.actualExpenses, null, "mid-series missing year 2015 must be null, never 0");

	// Req 2(c): tax rates step chart holds both Hebesätze, percent unit, no census break.
	assert.ok(modelDe.taxRatesChart);
	assert.equal(modelDe.taxRatesChart.series.length, 2);
	assert.deepEqual(
		modelDe.taxRatesChart.series.map((s) => s.code),
		["hebesatz_grundsteuer_b", "hebesatz_gewerbesteuer"],
	);
	assert.equal(modelDe.taxRatesChart.series[0].colorSlot, INCOME_SLOT);
	assert.equal(modelDe.taxRatesChart.series[1].colorSlot, INCOME_SLOT);

	// Req 3: Debt in euros separates 2022–2024 total debt from 2021 non-public-only debt,
	// and positive YoY changes carry an explicit "+".
	assert.ok(modelDe.euroDebt);
	assert.deepEqual(
		modelDe.euroDebt.totalRows.map((r) => r.fiscalYear),
		[2024, 2023, 2022],
	);
	assert.equal(modelDe.euroDebt.totalRows[0].yoyFormatted, `+2,7${NBSP}% zum Vorjahr`);
	assert.equal(modelDe.euroDebt.totalRows[1].yoyFormatted, `+3,2${NBSP}% zum Vorjahr`);
	assert.equal(modelDe.euroDebt.totalRows[2].yoyFormatted, null);
	assert.equal(modelEn.euroDebt?.totalRows[0].yoyFormatted, "+2.7% year-on-year");
	assert.equal(modelEn.euroDebt?.totalRows[1].yoyFormatted, "+3.2% year-on-year");
	assert.equal(modelEn.euroDebt?.totalRows[2].yoyFormatted, null);
	const allYoyRowDe = modelDe.allTable.rows.find((r) => r.code === "debt_core_yoy_pct");
	assert.ok(allYoyRowDe);
	const yr2024Idx = modelDe.allTable.yearsAsc.indexOf(2024);
	const yr2023Idx = modelDe.allTable.yearsAsc.indexOf(2023);
	assert.equal(allYoyRowDe.cells[yr2024Idx]?.display, `+2,7${NBSP}%`);
	assert.equal(allYoyRowDe.cells[yr2023Idx]?.display, `+3,2${NBSP}%`);
	assert.deepEqual(
		modelDe.euroDebt.nonPublicOnlyRows.map((r) => r.fiscalYear),
		[2021],
	);
	assert.equal(modelDe.euroDebt.nonPublicOnlyRows[0].seriesLabel, "Schulden beim nicht-öffentlichen Bereich insgesamt");
	assert.equal(modelEn.euroDebt?.nonPublicOnlyRows[0].seriesLabel, "Debt to non-public sector (total)");
	// In the folded debt table, 2021 has NO value in debt_core_total, only in debt_non_public_total.
	const debtRow2021 = modelDe.debtChart.tableRows.find((r) => r.fiscalYear === 2021);
	assert.ok(debtRow2021);
	assert.equal(debtRow2021.totalEur, null, "2021 must have null totalEur in folded debt table");
	assert.ok(debtRow2021.nonPublicEur, "2021 must carry nonPublicEur in folded debt table");

	// Req 2(d): full table holds every indicator, missing cells are null, and CSV uses ASCII '-' & blank missing cells.
	assert.equal(modelDe.allTable.rows.length, stats.indicators.length);
	const decodedCsv = decodeURIComponent(modelDe.allTable.csvHref.replace(/^data:text\/csv;charset=utf-8,/, ""));
	assert.ok(decodedCsv.startsWith("\uFEFF"), "CSV must start with UTF-8 BOM");
	assert.ok(decodedCsv.includes(",-42.35"), "CSV must use ASCII minus for negative values");
	assert.equal(decodedCsv.includes(MINUS), false, "CSV must not contain U+2212");
});

test("F2: start card, year-root line, and headline debt chart use one consistent series without silent publisher jumps", async () => {
	const stats = await loadFixtureStats();
	const pop = await loadFixturePop();
	const modelDe = prepareFinanceStatsPageModel(stats, pop, "de");
	const modelEn = prepareFinanceStatsPageModel(stats, pop, "en");

	// Start-page card newest value MUST equal the newest bar of the headline chart on /statistik/.
	const newestDe = selectNewestDebtPerResident(stats, "de");
	const newestEn = selectNewestDebtPerResident(stats, "en");
	const chartLastDe = modelDe.debtChart?.slots.find((s) => s.year === 2024);
	const chartLastEn = modelEn.debtChart?.slots.find((s) => s.year === 2024);
	assert.ok(newestDe && newestEn && chartLastDe && chartLastEn);
	assert.equal(newestDe.fiscalYear, 2024);
	assert.equal(
		newestDe.formatted,
		chartLastDe.actualShort,
		"DE start-page card must match /statistik/ headline chart 2024 bar",
	);
	assert.equal(
		newestEn.formatted,
		chartLastEn.actualShort,
		"EN start-page card must match /en/statistics/ headline chart 2024 bar",
	);
	assert.equal(newestDe.formatted, `1.286${NBSP}€`);
	assert.equal(newestDe.exact, `1.285,75${NBSP}€`);
	assert.equal(newestDe.totalFormatted, `13,2${NBSP}Mio.${NBSP}€`);
	assert.equal(newestDe.totalExact, `13.150.000${NBSP}€`);
	assert.equal(newestEn.totalFormatted, `€13.2${NBSP}million`);
	assert.equal(newestEn.totalExact, "€13,150,000");

	// 2021 and 2022 year-root lines stay on the SAME publisher/series (no silent 2021->2022 publisher jump).
	const y2021 = selectDebtPerResidentForYear(stats, 2021, "de");
	const y2022 = selectDebtPerResidentForYear(stats, 2022, "de");
	const y2023 = selectDebtPerResidentForYear(stats, 2023, "en");
	assert.ok(y2021 && y2022 && y2023);
	assert.equal(y2021.sourcePublisher, y2022.sourcePublisher, "2021 and 2022 must not silently switch publishers");
	assert.equal(y2021.seriesLabel, y2022.seriesLabel, "2021 and 2022 must come from the same series");
	assert.equal(y2023.formatted, "€1,272");
	assert.equal(y2021.formatted, `1.198${NBSP}€`);
	assert.equal(y2021.exact, `1.198,20${NBSP}€`);

	// Euro-debt side panel carries an explanation note when both per-resident series exist.
	assert.ok(
		modelDe.euroDebt?.comparisonNote && modelDe.euroDebt.comparisonNote.length > 0,
		"DE euro debt panel must explain small per-resident differences to the headline chart",
	);
	assert.ok(
		modelEn.euroDebt?.comparisonNote && modelEn.euroDebt.comparisonNote.length > 0,
		"EN euro debt panel must explain small per-resident differences to the headline chart",
	);

	// Fallback when Wegweiser is absent: card, year line, and chart all fall back together to debt_core_per_resident.
	const statOnlyStats = {
		...stats,
		indicators: stats.indicators.filter((i) => i.code !== "wegweiser_debt_core_per_resident"),
	};
	const statOnlyCard = selectNewestDebtPerResident(statOnlyStats, "de");
	const statOnlyModel = prepareFinanceStatsPageModel(statOnlyStats, pop, "de");
	assert.equal(statOnlyCard?.formatted, `1.289${NBSP}€`);
	assert.equal(statOnlyCard?.formatted, statOnlyModel.debtChart?.slots.find((s) => s.year === 2024)?.actualShort);
	assert.equal(statOnlyModel.euroDebt?.comparisonNote, null);

	// 2025 & 2026 are not covered -> null.
	assert.equal(selectDebtPerResidentForYear(stats, 2025, "de"), null);
	assert.equal(selectDebtPerResidentForYear(stats, 2026, "en"), null);
	assert.equal(selectNewestDebtPerResident(null, "de"), null);
});

test("F5: non-public euro debt heading is built from the actual non-public-only row years, never hard-coded to 2021", async () => {
	const stats = await loadFixtureStats();
	const pop = await loadFixturePop();

	// Default fixture has only 2021 as non-public-only -> heading names 2021.
	const defaultDe = prepareFinanceStatsPageModel(stats, pop, "de");
	const defaultEn = prepareFinanceStatsPageModel(stats, pop, "en");
	assert.match(defaultDe.euroDebt?.nonPublicHeading ?? "", /\b2021\b/);
	assert.match(defaultEn.euroDebt?.nonPublicHeading ?? "", /\b2021\b/);

	// Mutated stats with 2025 (and no 2021) as non-public-only -> heading must name 2025 and NEVER 2021.
	const shifted = {
		...stats,
		indicators: stats.indicators.map((ind) =>
			ind.code === "debt_non_public_total" ? { ...ind, values: [{ fiscal_year: 2025, value: 11_500_000 }] } : ind,
		),
	};
	const shiftedDe = prepareFinanceStatsPageModel(shifted, pop, "de");
	const shiftedEn = prepareFinanceStatsPageModel(shifted, pop, "en");
	assert.match(shiftedDe.euroDebt?.nonPublicHeading ?? "", /\b2025\b/, "DE heading must name 2025");
	assert.doesNotMatch(shiftedDe.euroDebt?.nonPublicHeading ?? "", /\b2021\b/, "DE heading must not hard-code 2021");
	assert.match(shiftedEn.euroDebt?.nonPublicHeading ?? "", /\b2025\b/, "EN heading must name 2025");
	assert.doesNotMatch(shiftedEn.euroDebt?.nonPublicHeading ?? "", /\b2021\b/, "EN heading must not hard-code 2021");
});

test("L3: section spans and chart headings stay within each section's own years when another series extends further", async () => {
	const stats = await loadFixtureStats();
	const pop = await loadFixturePop();

	// Add a bylaw series that reaches 2026 while debt, key indicators and Wegweiser rates end in 2024.
	const extended = {
		...stats,
		sources: [
			...stats.sources,
			{
				key: "musterstadt_budget_bylaw_tax_rates",
				title: "Haushaltssatzungen der Musterstadt",
				publisher: "Musterstadt",
				address: "https://example.invalid/musterstadt/finanzen",
				licence: "CC-PDM-1.0",
			},
		],
		indicators: [
			...stats.indicators,
			{
				code: "bylaw_property_tax_a_rate",
				label_de: "Hebesatz Grundsteuer A (Haushaltssatzung)",
				label_en: "Property tax A rate (budget bylaw)",
				unit: "percent",
				source_key: "musterstadt_budget_bylaw_tax_rates",
				source_wording: "§ 3 Haushaltssatzung — Grundsteuer A",
				values: [
					{ fiscal_year: 2024, value: 325, page: 1 },
					{ fiscal_year: 2025, value: 515, page: 1 },
					{ fiscal_year: 2026, value: 515, page: 1 },
				],
			},
		],
	};

	for (const locale of ["de", "en"]) {
		const model = prepareFinanceStatsPageModel(extended, pop, locale);
		// Full table and overall page span include 2026.
		assert.equal(model.firstYear, 2006);
		assert.equal(model.lastYear, 2026);
		assert.equal(model.allTable.yearsAsc.at(-1), 2026);

		// Debt section ends in 2024, never claiming 2026.
		assert.ok(model.debtChart);
		assert.equal(model.debtChart.slots.at(-1)?.year, 2024);
		assert.doesNotMatch(model.debtChart.sentence, /\b2026\b/, `${locale}: debt chart sentence must not claim 2026`);
		assert.match(model.debtChart.sentence, /\b2024\b/, `${locale}: debt chart sentence must end at 2024`);
		assert.equal(model.debtChart.firstYear, 2006);
		assert.equal(model.debtChart.lastYear, 2024);

		// Per-resident indicator charts end in 2024, never claiming 2026.
		for (const chart of model.indicatorCharts) {
			assert.equal(chart.slots.at(-1)?.year, 2024, `${locale} ${chart.code}: must end at 2024`);
			assert.doesNotMatch(chart.sentence, /\b2026\b/, `${locale} ${chart.code}: sentence must not claim 2026`);
		}
		assert.equal(model.indicatorsFirstYear, 2006);
		assert.equal(model.indicatorsLastYear, 2024);

		// Wegweiser tax-rates step chart ends in 2024, never claiming 2026.
		assert.ok(model.taxRatesChart);
		assert.equal(model.taxRatesChart.years.at(-1), 2024);
		assert.doesNotMatch(
			model.taxRatesChart.captionTitle,
			/\b2026\b/,
			`${locale}: tax-rates caption must not claim 2026`,
		);
		assert.equal(model.taxRatesChart.firstYear, 2006);
		assert.equal(model.taxRatesChart.lastYear, 2024);
	}
});

test("F6: finance-stats method section uses short plain sentences without technical jargon", () => {
	const checkPlain = (localeName, text, bannedPattern) => {
		const sentences = text
			.split(/[.!?]+(?:\s+|$)/)
			.map((s) => s.trim())
			.filter((s) => s.length > 0);
		assert.ok(sentences.length >= 6, `${localeName}: method section should use multiple short sentences`);
		for (const sentence of sentences) {
			const words = sentence.split(/\s+/).filter((w) => /[A-Za-zÄÖÜäöüß0-9]/.test(w));
			assert.ok(
				words.length <= 20,
				`${localeName}: method sentence exceeds 20 words (${words.length} words): "${sentence}"`,
			);
		}
		assert.doesNotMatch(text, bannedPattern, `${localeName}: method section must avoid technical jargon`);
	};

	checkPlain("de", de.pages.method.financeStatsSection.body, /\b(?:Abgrenzungen|Stichtage|Zensus|Konsolidierung)\b/i);
	checkPlain("en", en.pages.method.financeStatsSection.body, /\b(?:cut-off|definitions|consolidation|census)\b/i);

	// Copy templates must not hard-code years or fixed source counts ("Beide" / "Both").
	for (const [localeName, sec] of [
		["de", de.pages.method.financeStatsSection],
		["en", en.pages.method.financeStatsSection],
	]) {
		const joined = [
			sec.body,
			sec.sourcesSentenceOne,
			sec.censusClauseOne,
			sec.censusClauseMany,
			sec.nonPublicDebtClauseOne,
			sec.nonPublicDebtClauseMany,
		].join(" ");
		assert.doesNotMatch(joined, /\b20(?:11|21|22)\b/, `${localeName}: financeStatsSection must not hard-code years`);
		assert.doesNotMatch(
			joined,
			/\b(?:Beide Stellen|Both bodies)\b/,
			`${localeName}: financeStatsSection must not hard-code two sources`,
		);
	}
});

test("buildFinanceStatsMethodBody derives source count, census years and non-public debt years from data", async () => {
	const stats = JSON.parse(await readFile(statsFixturePath, "utf8"));
	const pop = JSON.parse(await readFile(popFixturePath, "utf8"));

	// Add a third source, shift non-public-only debt to 2027, and add a 2031 census.
	const expandedStats = structuredClone(stats);
	expandedStats.sources.push({
		key: "regional_db",
		title: "Regionalstatistik Musterland",
		publisher: "Statistisches Landesamt Musterland",
		address: "https://example.invalid/regional",
		licence: "DL-DE-BY-2.0",
	});
	for (const ind of expandedStats.indicators) {
		if (ind.code === "debt_non_public_total") {
			ind.values = [
				{ fiscal_year: 2022, value: 12050000 },
				{ fiscal_year: 2023, value: 12450000 },
				{ fiscal_year: 2024, value: 12800000 },
				{ fiscal_year: 2027, value: 13500000 },
			];
		}
		if (ind.code === "wegweiser_debt_core_per_resident") {
			ind.values = [...ind.values, { fiscal_year: 2031, value: 1400 }];
		}
	}
	const expandedPop = structuredClone(pop);
	expandedPop.figures.push({
		reference_date: "2031-12-31",
		residents: 10900,
		male: null,
		female: null,
		basis: "Zensus 2031",
		official_url: "https://example.invalid/pop-2031.xlsx",
		sha256: "9".repeat(64),
	});

	const deExpanded = buildFinanceStatsMethodBody(expandedStats, expandedPop, "de");
	const enExpanded = buildFinanceStatsMethodBody(expandedStats, expandedPop, "en");
	assert.match(deExpanded, /aus 3 externen Quellen/);
	assert.match(deExpanded, /Regionalstatistik Musterland/);
	assert.match(deExpanded, /2011, 2022 und 2031/);
	assert.match(deExpanded, /Für 2027 nennt/);
	assert.doesNotMatch(deExpanded, /\b2021\b/);
	assert.match(enExpanded, /from 3 external sources/);
	assert.match(enExpanded, /Regionalstatistik Musterland/);
	assert.match(enExpanded, /2011, 2022 and 2031/);
	assert.match(enExpanded, /For 2027,/);
	assert.doesNotMatch(enExpanded, /\b2021\b/);

	// Single source + no census breaks + no non-public-only debt year uses singular wording and omits clauses.
	const minimalStats = {
		...structuredClone(stats),
		sources: [stats.sources[0]],
		indicators: stats.indicators.filter((ind) => ind.code === "debt_core_total"),
	};
	const deSingle = buildFinanceStatsMethodBody(minimalStats, null, "de");
	const enSingle = buildFinanceStatsMethodBody(minimalStats, null, "en");
	assert.match(deSingle, /\. Sie kommen aus einer externen Quelle:/);
	assert.doesNotMatch(deSingle, /Volkszählung|nicht-öffentlichen/);
	assert.match(enSingle, /\. They come from one external source:/);
	assert.doesNotMatch(enSingle, /population count|non-public/);
});

test("routes and glossary define /statistik/, /en/statistics/, Kernhaushalt and Hebesatz with single-sentence short explanations", () => {
	assert.equal(statisticsRoute("de"), "/statistik/");
	assert.equal(statisticsRoute("en"), "/en/statistics/");
	assert.deepEqual(statisticsAlternates(), { de: "/statistik/", en: "/en/statistics/" });

	assert.ok(glossaryTermIds.includes("kernhaushalt"));
	assert.ok(glossaryTermIds.includes("hebesatz"));

	for (const [localeName, catalogue] of [
		["de", de],
		["en", en],
	]) {
		for (const id of ["kernhaushalt", "hebesatz"]) {
			const entry = catalogue.pages.glossary.terms.find((item) => item.id === id);
			assert.ok(entry, `${localeName} glossary missing ${id}`);
			const sentences = entry.short
				.split(/[.!?]+(?:\s+|$)/)
				.map((s) => s.trim())
				.filter((s) => s.length > 0);
			assert.equal(sentences.length, 1, `${localeName} glossary ${id}.short must be strictly 1 sentence`);
		}
	}
});

test("Req 1 (build): unset FINANZSTATISTIK_API_DIR emits nothing of it; missing area fails naming the area", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-stats-req1-"));

	try {
		const distWithout = path.join(tmpBase, "dist-without");
		const resWithout = runAstroBuild(fixtureApiRoot, distWithout, { popApiDir: popFixtureApiRoot });
		assert.equal(resWithout.status, 0, `build without stats failed:\n${resWithout.stdout}\n${resWithout.stderr}`);

		await assert.rejects(access(routeToDistFile(distWithout, "/statistik/")), "/statistik/ must not exist when unset");
		await assert.rejects(
			access(routeToDistFile(distWithout, "/en/statistics/")),
			"/en/statistics/ must not exist when unset",
		);

		for (const route of ["/", "/en/", "/2024/", "/en/2024/", "/daten/", "/en/data/", "/methode/", "/en/method/"]) {
			const html = await readFile(routeToDistFile(distWithout, route), "utf8");
			assert.doesNotMatch(html, /data-finance-stats-card/, `${route}: no home card when unset`);
			assert.doesNotMatch(html, /data-finance-stats-year-line/, `${route}: no year line when unset`);
			assert.doesNotMatch(html, /data-finance-stats-release/, `${route}: no data section when unset`);
			assert.doesNotMatch(html, /data-method-section="finance-stats"/, `${route}: no method section when unset`);
			assert.equal(html.includes('href="/statistik/"'), false, `${route}: no /statistik/ link when unset`);
			assert.equal(html.includes('href="/en/statistics/"'), false, `${route}: no /en/statistics/ link when unset`);
		}

		const llmsWithout = await readFile(path.join(distWithout, "llms.txt"), "utf8");
		assert.equal(llmsWithout.includes("/daten/finanzstatistik/"), false, "llms.txt must omit finance stats when unset");

		// Missing area must fail naming the area.
		const otherStatsApi = path.join(tmpBase, "stats-other/api");
		await mkdir(path.join(otherStatsApi, "v1/finance-stats"), { recursive: true });
		await writeFile(
			path.join(otherStatsApi, "v1/finance-stats.json"),
			JSON.stringify({
				release: { label: "2026-01-25.1", released_at: "2026-01-25T10:00:00Z", licence: "DL-DE-BY-2.0" },
				sources: [
					{
						key: "s1",
						title: "Quelle",
						publisher: "Amt",
						address: "https://example.invalid/s",
						licence: "DL-DE-BY-2.0",
					},
				],
				areas: [
					{ ars: "999990000002", name: "Nachbardorf", first_year: 2022, last_year: 2024, years: [2022, 2023, 2024] },
				],
			}),
			"utf8",
		);
		const distMissing = path.join(tmpBase, "dist-missing");
		const resMissing = runAstroBuild(fixtureApiRoot, distMissing, {
			popApiDir: popFixtureApiRoot,
			statsApiDir: otherStatsApi,
		});
		assert.notEqual(resMissing.status, 0, "build must fail when FINANZSTATISTIK_API_DIR lacks the area");
		const combined = `${resMissing.stdout}\n${resMissing.stderr}`;
		assert.match(combined, /999990000000/, `error must name missing ARS:\n${combined}`);
		assert.match(combined, /Musterstadt/, `error must name missing municipality:\n${combined}`);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Reqs 2, 3, 4, 5, 6 (full build): statistics page, euro debt + 2021 non-public, start card, nav & phone menu, year root lines, mutated answer labels, data/method/glossary/llms.txt, docs", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-stats-full-"));

	try {
		const distFull = path.join(tmpBase, "dist-full");
		const resFull = runAstroBuild(fixtureApiRoot, distFull, {
			popApiDir: popFixtureApiRoot,
			statsApiDir: statsFixtureApiRoot,
		});
		assert.equal(resFull.status, 0, `full build failed:\n${resFull.stdout}\n${resFull.stderr}`);

		for (const [locale, route, expectedH1, navLabel] of [
			["de", "/statistik/", "Finanzen laut amtlicher Statistik", "Amtliche Statistik"],
			["en", "/en/statistics/", "Finances according to official statistics", "Official statistics"],
		]) {
			const html = await readFile(routeToDistFile(distFull, route), "utf8");
			const h1 = stripTags(html.match(/<h1\b[^>]*>([\s\S]*?)<\/h1>/i)?.[1] ?? "");
			assert.equal(h1, expectedH1, `${route}: H1 mismatch`);

			// Neutral header year menu, single inline script, no astro-island.
			assert.match(html, /class="plan-years/, `${route}: must include header year menu`);
			assert.doesNotMatch(html, /<main\b[^>]*\bdata-basis=/, `${route}: neutral page has no data-basis`);
			assert.doesNotMatch(html, /<astro-island\b/i, `${route}: no hydrated island`);

			// Top intro sentence + both sources with licences and host disclosure.
			assert.match(html, /data-stats-sources/, `${route}: must list sources and licences`);
			assert.ok(html.includes("DL-DE-BY-2.0"), `${route}: must name DL-DE-BY-2.0`);
			assert.ok(html.includes("CC0-1.0"), `${route}: must name CC0-1.0`);
			assert.ok(html.includes("example.invalid"), `${route}: external source links must name host`);

			// Req 2(a): debt bar chart 2006..2024 in slot-neutral (--hh-whole), .is-actual, census breaks 2011 & 2022, closed folded table + CSV.
			const debtSec =
				html.match(/<section\b[^>]*data-stats-debt-section[^>]*>([\s\S]*?)<\/section>\s*<section/i)?.[1] ?? "";
			assert.ok(debtSec.length > 0, `${route}: missing debt section`);
			assert.match(
				debtSec,
				/<figure\b[^>]*class="[^"]*\byears-chart\b[^"]*\bslot-neutral\b/,
				`${route}: debt chart uses --hh-whole`,
			);
			assert.match(
				debtSec,
				/data-census-break-line="2011"/,
				`${route}: debt chart marks 2011 census break stated by population basis`,
			);
			assert.match(
				debtSec,
				/data-census-break-line="2022"/,
				`${route}: debt chart marks 2022 census break stated by population basis`,
			);
			const debtFold = debtSec.match(/<details\b([^>]*data-debt-table-details[^>]*)>([\s\S]*?)<\/details>/i);
			assert.ok(debtFold, `${route}: missing folded debt table`);
			assert.doesNotMatch(debtFold[1], /\bopen\b/i, `${route}: debt table fold must start closed`);
			assert.match(debtFold[2], /download="[^"]+\.csv"/, `${route}: debt table must include CSV download`);

			// Req 3: debt in euros panel beside per-resident series; 2022–2024 in total block, 2021 ONLY in non-public block.
			const euroPanel = html.match(/<section\b[^>]*data-euro-debt-panel[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
			const npIdx = euroPanel.indexOf("data-euro-debt-non-public");
			const totIdx = euroPanel.indexOf("data-euro-debt-total");
			assert.ok(
				totIdx >= 0 && npIdx > totIdx,
				`${route}: euro debt panel must hold total block before non-public block`,
			);
			const euroTotal = euroPanel.slice(totIdx, npIdx);
			assert.ok(
				euroTotal.includes("2024") && euroTotal.includes("2023") && euroTotal.includes("2022"),
				`${route}: total euro debt covers 2022–2024`,
			);
			assert.ok(
				euroTotal.includes(locale === "de" ? `+2,7${NBSP}%` : "+2.7%") &&
					euroTotal.includes(locale === "de" ? `+3,2${NBSP}%` : "+3.2%"),
				`${route}: positive year-on-year changes must carry '+'`,
			);
			assert.equal(euroTotal.includes("2021"), false, `${route}: 2021 must NEVER appear in total debt block`);
			assert.match(
				euroPanel,
				/data-euro-debt-comparison-note/,
				`${route}: euro debt panel must explain small per-resident differences to the headline chart`,
			);
			const euroNonPub = euroPanel.slice(npIdx);
			assert.ok(euroNonPub.includes("2021"), `${route}: 2021 must appear in non-public block`);
			assert.ok(
				euroNonPub.includes(
					locale === "de" ? "Schulden beim nicht-öffentlichen Bereich insgesamt" : "Debt to non-public sector (total)",
				),
				`${route}: 2021 must carry exact non-public label from the answer`,
			);

			// Req 2(b): 7 small indicator charts with revenue in slot-8 (--hh-income) and spending in slot-neutral (--hh-whole).
			const revCodes = [
				"tax_revenue_4y_avg_per_resident",
				"grundsteuer_b_per_resident",
				"gewerbesteuer_net_per_resident",
				"key_grants_per_resident",
			];
			const spendCodes = [
				"personnel_payments_per_resident",
				"social_benefits_per_resident",
				"capital_expenditure_per_resident",
			];
			for (const code of revCodes) {
				const card =
					html.match(
						new RegExp(
							`<div\\b[^>]*data-indicator-card="${code}"[^>]*>([\\s\\S]*?)<\\/div>\\s*(?=<div\\b[^>]*data-indicator-card=|<\\/div>)`,
							"i",
						),
					)?.[1] ?? "";
				assert.ok(card.length > 0, `${route}: missing indicator card ${code}`);
				assert.match(card, /data-slot="8"/, `${route}: revenue indicator ${code} must use --hh-income (slot-8)`);
			}
			for (const code of spendCodes) {
				const card =
					html.match(
						new RegExp(
							`<div\\b[^>]*data-indicator-card="${code}"[^>]*>([\\s\\S]*?)<\\/div>\\s*(?=<div\\b[^>]*data-indicator-card=|<\\/div>)`,
							"i",
						),
					)?.[1] ?? "";
				assert.ok(card.length > 0, `${route}: missing indicator card ${code}`);
				assert.match(
					card,
					/data-slot="neutral"/,
					`${route}: spending indicator ${code} must use --hh-whole (slot-neutral)`,
				);
			}
			// Missing year 2015 on gewerbesteuer_net_per_resident stays empty (present="false").
			const gewerbeBlock =
				html.match(/data-indicator-card="gewerbesteuer_net_per_resident"[\s\S]*?<\/figure>/i)?.[0] ?? "";
			assert.match(
				gewerbeBlock,
				/data-year-slot="2015"\s+data-year-present="false"/,
				`${route}: 2015 must stay empty on Gewerbesteuer`,
			);

			// Req 2(c): tax rates step chart with both Hebesätze, percent ticks, no census break line.
			const stepFig = html.match(/<figure\b[^>]*data-step-series-chart[^>]*>([\s\S]*?)<\/figure>/i)?.[1] ?? "";
			assert.ok(stepFig.length > 0, `${route}: missing tax rates step chart`);
			assert.match(stepFig, /data-step-series="hebesatz_grundsteuer_b"/, `${route}: missing Grundsteuer B rate`);
			assert.match(stepFig, /data-step-series="hebesatz_gewerbesteuer"/, `${route}: missing Gewerbesteuer rate`);
			assert.doesNotMatch(stepFig, /data-census-break-line/, `${route}: tax rates chart must not show census breaks`);

			// Req 2(d): folded table of every indicator and year with CSV download.
			const allFold = html.match(/<details\b([^>]*data-stats-all-table-details[^>]*)>([\s\S]*?)<\/details>/i);
			assert.ok(allFold, `${route}: missing folded all-indicators table`);
			assert.doesNotMatch(allFold[1], /\bopen\b/i, `${route}: all-indicators fold must start closed`);
			assert.match(allFold[2], /download="[^"]+\.csv"/, `${route}: all-indicators table must offer CSV download`);
			assert.ok(
				allFold[2].includes(locale === "de" ? `${MINUS}42` : `${MINUS}€42`),
				`${route}: negative value in table must use U+2212`,
			);

			// Unique landmark names and link accessible names on the statistics page.
			const seenLandmarks = new Map();
			for (const m of html.matchAll(/<(nav|aside|section)\b([^>]*)>/gi)) {
				const tag = m[1].toLowerCase();
				const attrs = m[2];
				const ariaLabel = attrs.match(/\baria-label="([^"]+)"/i)?.[1]?.trim();
				const labelledBy = attrs.match(/\baria-labelledby="([^"]+)"/i)?.[1]?.trim();
				const idEsc = labelledBy ? labelledBy.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") : null;
				const byText = idEsc
					? stripTags(
							html.match(new RegExp(`<([a-z0-9-]+)\\b[^>]*\\bid="${idEsc}"[^>]*>([\\s\\S]*?)<\\/\\1>`, "i"))?.[2] ?? "",
						)
					: "";
				const name = ariaLabel ?? (byText || undefined);
				if (!name) continue;
				const key = `${tag}:${name}`;
				assert.equal(seenLandmarks.has(key), false, `${route}: duplicate <${tag}> landmark name "${name}"`);
				seenLandmarks.set(key, true);
			}
			const pageLinks = new Map();
			for (const m of html.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)) {
				if (/\baria-hidden="true"/i.test(m[1])) continue;
				const href = m[1].match(/\bhref="([^"]+)"/i)?.[1];
				if (!href) continue;
				const ariaLabel = m[1].match(/\baria-label="([^"]+)"/i)?.[1]?.trim();
				const name = (ariaLabel ?? stripTags(m[2])).trim();
				if (!name) continue;
				const prev = pageLinks.get(name);
				if (prev !== undefined) {
					assert.equal(prev, href, `${route}: duplicate link accessible name "${name}" ("${prev}" vs "${href}")`);
				} else {
					pageLinks.set(name, href);
				}
			}

			// Req 4: header desktop nav AND phone menu include statistics link; glossary stays <= 6 focusable stops in phone menu.
			const headerHtml = html.match(/<header\b[^>]*>([\s\S]*?)<\/header>/i)?.[1] ?? "";
			const mainNavHtml = headerHtml.match(/<nav\b[^>]*class="nav-links"[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "";
			assert.ok(
				mainNavHtml.includes(`href="${route}"`) && mainNavHtml.includes(navLabel),
				`${route}: desktop nav must link ${route}`,
			);
			const phoneMenuHtml =
				headerHtml.match(/<details\b[^>]*class="phone-menu"[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "";
			assert.ok(
				phoneMenuHtml.includes(`href="${route}"`) && phoneMenuHtml.includes(navLabel),
				`${route}: phone menu must link ${route}`,
			);

			const phoneMenuIdx = html.indexOf('class="phone-menu"');
			const focusableBeforePhone = (html.slice(0, phoneMenuIdx).match(/<(?:a\b[^>]*href=|button\b|summary\b)/gi) ?? [])
				.length;
			const phoneHrefs = [...phoneMenuHtml.matchAll(/<a\b[^>]*href="([^"]+)"/gi)].map((m) => m[1]);
			const glossaryHref = locale === "de" ? "/glossar/" : "/en/glossary/";
			const stopsBeforeGlossary = focusableBeforePhone + 1 + phoneHrefs.indexOf(glossaryHref);
			assert.ok(
				stopsBeforeGlossary <= 6,
				`${route}: glossary in phone menu must stay <= 6 stops (got ${stopsBeforeGlossary})`,
			);
		}

		// Req 4 + F2 + Req 3: Start page compact card shows per-resident + total debt + short source line.
		for (const [
			locale,
			homeRoute,
			statsHref,
			cardHeading,
			expectedDebt,
			expectedExact,
			expectedTotalShort,
			expectedTotalExact,
		] of [
			[
				"de",
				"/",
				"/statistik/",
				"Schulden laut amtlicher Statistik",
				`1.286${NBSP}€`,
				`1.285,75${NBSP}€`,
				`13,2${NBSP}Mio.${NBSP}€`,
				`13.150.000${NBSP}€`,
			],
			[
				"en",
				"/en/",
				"/en/statistics/",
				"Debt according to official statistics",
				"€1,286",
				"€1,285.75",
				`€13.2${NBSP}million`,
				"€13,150,000",
			],
		]) {
			const homeHtml = await readFile(routeToDistFile(distFull, homeRoute), "utf8");
			const card = homeHtml.match(/<article\b[^>]*data-finance-stats-card[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
			assert.ok(card.length > 0, `${homeRoute}: missing compact finance-stats card`);
			assert.ok(card.includes(cardHeading), `${homeRoute}: card must be titled "${cardHeading}"`);
			assert.ok(card.includes(expectedDebt), `${homeRoute}: card must show newest debt per resident (${expectedDebt})`);
			assert.ok(card.includes(expectedExact), `${homeRoute}: card must carry exact value in title (${expectedExact})`);
			assert.ok(card.includes(expectedTotalShort), `${homeRoute}: card must show total debt (${expectedTotalShort})`);
			assert.ok(
				card.includes(expectedTotalExact),
				`${homeRoute}: card must carry exact total debt (${expectedTotalExact})`,
			);
			const sourceLine = card.match(/<p\b[^>]*data-finance-stats-source[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			assert.ok(sourceLine.includes("2024"), `${homeRoute}: debt source line must name year 2024`);
			assert.ok(
				sourceLine.includes("Muster-Stiftung") && sourceLine.includes("Statistisches Landesamt Musterland"),
				`${homeRoute}: debt source line must name publisher(s)`,
			);
			assert.doesNotMatch(
				sourceLine.replace(/<[^>]+>/g, ""),
				/\s+,/,
				`${homeRoute}: debt source line must not have a space before comma`,
			);
			assert.ok(card.includes(`href="${statsHref}"`), `${homeRoute}: card must link to ${statsHref}`);

			// Covered year roots (2024, 2023) carry quiet line; uncovered (2025, 2026) do not.
			for (const yr of [2024, 2023]) {
				const yrRoute = locale === "de" ? `/${yr}/` : `/en/${yr}/`;
				const yrHtml = await readFile(routeToDistFile(distFull, yrRoute), "utf8");
				const line = yrHtml.match(/<div\b[^>]*data-finance-stats-year-line[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
				assert.ok(line.length > 0, `${yrRoute}: covered year root must show quiet stats line`);
				assert.ok(
					line.includes(locale === "de" ? "laut amtlicher Statistik" : "according to official statistics"),
					`${yrRoute}: quiet line must say "laut amtlicher Statistik" / "according to official statistics"`,
				);
				assert.ok(line.includes(`href="${statsHref}"`), `${yrRoute}: quiet line must link to ${statsHref}`);
			}
			for (const yr of [2025, 2026]) {
				const yrRoute = locale === "de" ? `/${yr}/` : `/en/${yr}/`;
				const yrHtml = await readFile(routeToDistFile(distFull, yrRoute), "utf8");
				assert.doesNotMatch(
					yrHtml,
					/data-finance-stats-year-line/,
					`${yrRoute}: uncovered year must not show stats line`,
				);
			}
		}

		// Req 6: Data page, llms.txt, Method page, Glossary page.
		for (const [locale, dataRoute, methodRoute, glossRoute] of [
			["de", "/daten/", "/methode/", "/glossar/"],
			["en", "/en/data/", "/en/method/", "/en/glossary/"],
		]) {
			const dataHtml = await readFile(routeToDistFile(distFull, dataRoute), "utf8");
			const fsSec = dataHtml.match(/<section\b[^>]*data-finance-stats-release[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
			assert.ok(fsSec.length > 0, `${dataRoute}: missing data-finance-stats-release section`);
			assert.ok(fsSec.includes("2026-01-25.1"), `${dataRoute}: must show release label`);
			assert.ok(fsSec.includes("DL-DE-BY-2.0") && fsSec.includes("CC0-1.0"), `${dataRoute}: must show licences`);
			const fileLinks = [...fsSec.matchAll(/<a\b[^>]*href="([^"]+)"[^>]*data-finance-stats-file-link[^>]*>/gi)].map(
				(m) => m[1],
			);
			assert.deepEqual(fileLinks, [
				"/daten/finanzstatistik/2026-01-25.1/indicators.csv",
				"/daten/finanzstatistik/2026-01-25.1/datapackage.json",
				"/daten/finanzstatistik/2026-01-25.1/manifest.json",
				"/daten/finanzstatistik/2026-01-25.1/LICENSE.txt",
			]);
			const apiLinks = [...fsSec.matchAll(/<a\b[^>]*href="([^"]+)"[^>]*data-finance-stats-api-link[^>]*>/gi)].map(
				(m) => m[1],
			);
			assert.equal(apiLinks.length, 2);
			assert.ok(apiLinks[0].endsWith("/daten/finanzstatistik/2026-01-25.1/api/v1/finance-stats.json"));
			assert.ok(apiLinks[1].endsWith("/daten/finanzstatistik/2026-01-25.1/api/v1/finance-stats/999990000000.json"));

			// Unique accessible link names on /daten/ across budget, population, and finance-stats releases.
			const nameToHref = new Map();
			for (const m of dataHtml.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)) {
				if (/\baria-hidden="true"/i.test(m[1])) continue;
				const href = m[1].match(/\bhref="([^"]+)"/i)?.[1];
				if (!href) continue;
				const ariaLabel = m[1].match(/\baria-label="([^"]+)"/i)?.[1]?.trim();
				const name = (ariaLabel ?? stripTags(m[2])).trim();
				if (!name) continue;
				const prev = nameToHref.get(name);
				if (prev !== undefined) {
					assert.equal(prev, href, `${dataRoute}: duplicate link name "${name}" ("${prev}" vs "${href}")`);
				} else {
					nameToHref.set(name, href);
				}
			}

			const methodHtml = await readFile(routeToDistFile(distFull, methodRoute), "utf8");
			const methodSec =
				methodHtml.match(/<section\b[^>]*data-method-section="finance-stats"[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
			assert.ok(methodSec.length > 0, `${methodRoute}: missing finance-stats method section`);
			const methodText = stripTags(methodSec);
			assert.match(methodText, /Wegweiser Kommune/, `${methodRoute}: method must name publisher`);
			assert.match(methodText, /2011[\s\S]*2022/, `${methodRoute}: method must explain 2011/2022 census breaks`);
			assert.match(methodText, /2021/, `${methodRoute}: method must explain 2021 narrower debt figure`);
			assert.doesNotMatch(
				methodText,
				/\bFINANZSTATISTIK_API_DIR\b|\bEUR_per_resident\b|\bsource_key\b|\bdebt_non_public_total\b|\bsha256\b/i,
				`${methodRoute}: method must use plain language without technical terms`,
			);

			const glossHtml = await readFile(routeToDistFile(distFull, glossRoute), "utf8");
			assert.match(glossHtml, /id="kernhaushalt"/, `${glossRoute}: missing #kernhaushalt`);
			assert.match(glossHtml, /id="hebesatz"/, `${glossRoute}: missing #hebesatz`);
			if (locale === "en") {
				assert.match(glossHtml, /<span\b[^>]*lang="de"[^>]*>Kernhaushalt<\/span>/);
				assert.match(glossHtml, /<span\b[^>]*lang="de"[^>]*>Hebesatz<\/span>/);
			}
		}

		// llms.txt names finance-statistics release, licence, sources, files, and API endpoints.
		const llmsTxt = await readFile(path.join(distFull, "llms.txt"), "utf8");
		assert.ok(llmsTxt.includes("2026-01-25.1"), "llms.txt must include finance-stats release label");
		assert.ok(
			llmsTxt.includes("/daten/finanzstatistik/2026-01-25.1/indicators.csv"),
			"llms.txt must list indicators.csv",
		);
		assert.ok(llmsTxt.includes("/daten/finanzstatistik/2026-01-25.1/api/v1/finance-stats.json"));
		assert.ok(llmsTxt.includes("/daten/finanzstatistik/2026-01-25.1/api/v1/finance-stats/999990000000.json"));
		assert.ok(llmsTxt.includes("/statistik/") && llmsTxt.includes("/en/statistics/"));

		// Req 5 (built HTML): mutating a label in the JSON answer flows directly to built /statistik/ and /en/statistics/.
		const customStatsApi = path.join(tmpBase, "custom-stats/api");
		await cp(statsFixtureApiRoot, customStatsApi, { recursive: true });
		const areaFile = path.join(customStatsApi, "v1/finance-stats/999990000000.json");
		const areaJson = JSON.parse(await readFile(areaFile, "utf8"));
		for (const ind of areaJson.indicators) {
			if (ind.code === "personnel_payments_per_resident") {
				ind.label_de = "Sonderbezeichnung Personal aus Antwort";
				ind.label_en = "Custom Personnel Label From Answer";
			}
		}
		await writeFile(areaFile, JSON.stringify(areaJson, null, 2), "utf8");
		const distCustom = path.join(tmpBase, "dist-custom");
		const resCustom = runAstroBuild(fixtureApiRoot, distCustom, { statsApiDir: customStatsApi });
		assert.equal(resCustom.status, 0, `custom label build failed:\n${resCustom.stdout}\n${resCustom.stderr}`);
		const deCustom = await readFile(routeToDistFile(distCustom, "/statistik/"), "utf8");
		const enCustom = await readFile(routeToDistFile(distCustom, "/en/statistics/"), "utf8");
		assert.ok(deCustom.includes("Sonderbezeichnung Personal aus Antwort"), "DE page must use answer's label_de");
		assert.ok(enCustom.includes("Custom Personnel Label From Answer"), "EN page must use answer's label_en");
		// Bare customStatsApi (no manifest.json) invents no file links on /daten/.
		const bareData = await readFile(routeToDistFile(distCustom, "/daten/"), "utf8");
		assert.doesNotMatch(bareData, /data-finance-stats-file-link/, "without manifest.json, Data must invent no files");

		// Concept doc documents /statistik/.
		const ideaDoc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
		assert.match(ideaDoc, /\/statistik\//, "docs/ideas/haushalt-portal.md must document /statistik/");

		// Optional live Chromium CDP check at 1280 px & 375 px: zero overflow, computed --hh-whole / --hh-income colours,
		// start-page pixel budgets preserved with compact stats card, and phone menu includes /statistik/ with glossary <= 6 stops.
		const chromeBin = findHeadlessChrome();
		if (chromeBin) {
			const server = await startDistServer(distFull);
			const browser = await launchCdpBrowser(chromeBin);
			try {
				for (const [w, h] of [
					[1280, 800],
					[375, 812],
				]) {
					await browser.setViewport(w, h);
					for (const checkRoute of ["/statistik/", "/en/statistics/", "/", "/2024/", "/daten/", "/methode/"]) {
						await browser.goto(`${server.origin}${checkRoute}`);
						const m = await browser.eval(`(() => ({
							sw: document.documentElement.scrollWidth,
							vw: document.documentElement.clientWidth,
							sh: document.documentElement.scrollHeight,
						}))()`);
						assert.ok(m.sw <= m.vw, `${w}px ${checkRoute}: horizontal overflow ${m.sw} > ${m.vw}`);
					}

					// Verify computed colours on /statistik/: debt & spending === --hh-whole, revenue === --hh-income,
					// and F8: both Hebesatz step-chart lines use slot-8 (--hh-income) shades, stay distinct, and meet >= 3:1
					// WCAG non-text contrast against the card surface in both light and dark themes.
					await browser.goto(`${server.origin}/statistik/`);
					for (const theme of ["light", "arbo-dark"]) {
						const colourCheck = await browser.eval(`(() => {
							if (${JSON.stringify(theme)} === "arbo-dark") {
								document.documentElement.dataset.theme = "arbo-dark";
							} else {
								delete document.documentElement.dataset.theme;
							}
							const toRgb = (cssColor) => {
								const c = document.createElement("canvas");
								c.width = 1;
								c.height = 1;
								const ctx = c.getContext("2d");
								ctx.fillStyle = cssColor;
								ctx.fillRect(0, 0, 1, 1);
								const [r, g, b] = ctx.getImageData(0, 0, 1, 1).data;
								return [r, g, b];
							};
							const lum = ([r, g, b]) => {
								const ch = [r, g, b].map((v) => {
									const s = v / 255;
									return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
								});
								return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
							};
							const contrast = (c1, c2) => {
								const l1 = lum(toRgb(c1));
								const l2 = lum(toRgb(c2));
								return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
							};
							const probe = (cls, val) => {
								const el = document.createElement("span");
								if (cls) el.className = cls;
								el.style.color = val;
								document.body.appendChild(el);
								const c = getComputedStyle(el).color;
								el.remove();
								return c;
							};
							const whole = probe("", "var(--hh-whole)");
							const income = probe("", "var(--hh-income)");
							const slot8Shade2 = probe("slot-8 shade-2", "var(--hh-color)");
							const slot8Shade5 = probe("slot-8 shade-5", "var(--hh-color)");
							const debtBar = document.querySelector("[data-stats-debt-section] rect.year-bar.is-actual");
							const revBar = document.querySelector('[data-indicator-card="grundsteuer_b_per_resident"] rect.year-bar.is-actual');
							const spendBar = document.querySelector('[data-indicator-card="personnel_payments_per_resident"] rect.year-bar.is-actual');
							const stepCard = document.querySelector("[data-step-series-chart]");
							const stepBg = stepCard ? getComputedStyle(stepCard).backgroundColor : probe("", "var(--surface)");
							const grundPath = document.querySelector('[data-step-series="hebesatz_grundsteuer_b"] path.step-path');
							const gewerbePath = document.querySelector('[data-step-series="hebesatz_gewerbesteuer"] path.step-path');
							const grundMarker = document.querySelector('[data-step-series="hebesatz_grundsteuer_b"] .step-marker');
							const gewerbeMarker = document.querySelector('[data-step-series="hebesatz_gewerbesteuer"] .step-marker');
							const grundStroke = grundPath ? getComputedStyle(grundPath).stroke : null;
							const gewerbeStroke = gewerbePath ? getComputedStyle(gewerbePath).stroke : null;
							return {
								whole,
								income,
								slot8Shade2,
								slot8Shade5,
								debtFill: debtBar ? getComputedStyle(debtBar).fill : null,
								revFill: revBar ? getComputedStyle(revBar).fill : null,
								spendFill: spendBar ? getComputedStyle(spendBar).fill : null,
								grundStroke,
								gewerbeStroke,
								grundMarkerFill: grundMarker ? getComputedStyle(grundMarker).fill : null,
								gewerbeMarkerFill: gewerbeMarker ? getComputedStyle(gewerbeMarker).fill : null,
								grundContrast: grundStroke ? contrast(grundStroke, stepBg) : 0,
								gewerbeContrast: gewerbeStroke ? contrast(gewerbeStroke, stepBg) : 0,
							};
						})()`);
						assert.equal(colourCheck.debtFill, colourCheck.whole, `${w}px ${theme}: debt bar must use --hh-whole`);
						assert.equal(colourCheck.revFill, colourCheck.income, `${w}px ${theme}: revenue bar must use --hh-income`);
						assert.equal(colourCheck.spendFill, colourCheck.whole, `${w}px ${theme}: spending bar must use --hh-whole`);
						assert.equal(
							colourCheck.grundStroke,
							colourCheck.slot8Shade2,
							`${w}px ${theme}: Grundsteuer B step line must match slot-8 shade-2`,
						);
						assert.equal(
							colourCheck.gewerbeStroke,
							colourCheck.slot8Shade5,
							`${w}px ${theme}: Gewerbesteuer step line must match slot-8 shade-5`,
						);
						assert.equal(
							colourCheck.grundMarkerFill,
							colourCheck.grundStroke,
							`${w}px ${theme}: Grundsteuer B marker must match line colour`,
						);
						assert.equal(
							colourCheck.gewerbeMarkerFill,
							colourCheck.gewerbeStroke,
							`${w}px ${theme}: Gewerbesteuer marker must match line colour`,
						);
						assert.notEqual(
							colourCheck.grundStroke,
							colourCheck.gewerbeStroke,
							`${w}px ${theme}: both Hebesatz step lines must stay visually distinct`,
						);
						assert.ok(
							colourCheck.grundContrast >= 3,
							`${w}px ${theme}: Grundsteuer B step line contrast ${colourCheck.grundContrast.toFixed(2)} must be >= 3:1`,
						);
						assert.ok(
							colourCheck.gewerbeContrast >= 3,
							`${w}px ${theme}: Gewerbesteuer step line contrast ${colourCheck.gewerbeContrast.toFixed(2)} must be >= 3:1`,
						);
					}
				}
			} finally {
				await browser.close();
				await server.close();
			}
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
