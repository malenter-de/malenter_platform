// Unit tests for official finance-statistics formatting, view models,
// census-break detection, colour mapping, 2021 non-public debt handling,
// labels/units strictly from the API answer, CSV export, and glossary terms.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { glossaryTermIds, statisticsAlternates, statisticsRoute } from "../src/i18n/routes.ts";
import { INCOME_SLOT } from "../src/lib/colours.ts";
import {
	detectFinanceStatsCensusBreaks,
	formatStatValue,
	indicatorColourSlot,
	prepareFinanceStatsPageModel,
	selectDebtPerResidentForYear,
	selectNewestDebtPerResident,
} from "../src/lib/finance-stats.ts";
import { formatPercentExact, formatPercentValue } from "../src/lib/format.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const statsFixturePath = path.join(pkgRoot, "tests/fixture/finanzstatistik/api/v1/finance-stats/999990000000.json");
const popFixturePath = path.join(pkgRoot, "tests/fixture/population/api/v1/population/999990000000.json");
const NBSP = "\u00A0";
const MINUS = "\u2212";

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

test("detectFinanceStatsCensusBreaks marks 2011 and 2022 for per-resident series spanning them, and never for percent or EUR series", async () => {
	const pop = await loadFixturePop();
	const years2006To2024 = Array.from({ length: 19 }, (_, i) => 2006 + i);

	const breaksDe = detectFinanceStatsCensusBreaks(years2006To2024, "EUR_per_resident", pop, "de");
	assert.deepEqual(
		breaksDe.map((b) => b.year),
		[2011, 2022],
	);

	// Series starting in 2022 does not cross either break.
	assert.deepEqual(detectFinanceStatsCensusBreaks([2022, 2023, 2024], "EUR_per_resident", pop, "de"), []);

	// Non-per-resident units never carry census breaks.
	assert.deepEqual(detectFinanceStatsCensusBreaks(years2006To2024, "percent", pop, "de"), []);
	assert.deepEqual(detectFinanceStatsCensusBreaks(years2006To2024, "EUR", pop, "de"), []);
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

	// Req 2(a): debt bar chart spans 2006..2024, uses neutral slot, and carries census breaks 2011 & 2022.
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

	// Req 3: Debt in euros separates 2022–2024 total debt from 2021 non-public-only debt.
	assert.ok(modelDe.euroDebt);
	assert.deepEqual(
		modelDe.euroDebt.totalRows.map((r) => r.fiscalYear),
		[2024, 2023, 2022],
	);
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

test("selectNewestDebtPerResident and selectDebtPerResidentForYear prefer statistical office and fall back to Wegweiser, returning null for uncovered years", async () => {
	const stats = await loadFixtureStats();
	const newestDe = selectNewestDebtPerResident(stats, "de");
	assert.ok(newestDe);
	assert.equal(newestDe.fiscalYear, 2024);
	assert.equal(newestDe.formatted, `1.289${NBSP}€`);
	assert.equal(newestDe.exact, `1.289,22${NBSP}€`);

	// 2024 & 2023 covered via debt_core_per_resident; 2021 falls back to wegweiser_debt_core_per_resident.
	const y2023 = selectDebtPerResidentForYear(stats, 2023, "en");
	assert.ok(y2023);
	assert.equal(y2023.formatted, "€1,280");

	const y2021 = selectDebtPerResidentForYear(stats, 2021, "de");
	assert.ok(y2021);
	assert.equal(y2021.formatted, `1.198${NBSP}€`);
	assert.equal(y2021.exact, `1.198,20${NBSP}€`);

	// 2025 & 2026 are not covered -> null.
	assert.equal(selectDebtPerResidentForYear(stats, 2025, "de"), null);
	assert.equal(selectDebtPerResidentForYear(stats, 2026, "en"), null);
	assert.equal(selectNewestDebtPerResident(null, "de"), null);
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
