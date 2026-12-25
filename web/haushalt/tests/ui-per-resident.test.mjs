// Verification tests for hh-ui-per-resident (Decision 9 + Review 2 decisions):
// - Req 1: Per-resident amount below every large main amount across all 9 page kinds
//          (start, year, task, department root, unit, topic, kinds of income and
//          expenditure, investments, years page) via ONE component (PerResidentAmount.svelte,
//          marked with data-per-resident-component in HTML) and one wording; NO new cards
//          on trend, investments, income-kind, or expense-kind pages.
// - Req 2: Omitted on screen below 1 EUR per resident (one exported constant with its reason),
//          for years without a population figure, and for single rows of a table;
//          CSV exports 0 for 0 EUR, rounded quotient for any other amount, and empty without population.
// - Req 3: Switch "gesamt | je Einwohnerin und Einwohner" and ?je=einwohner /
//          ?per=resident removed; old links with the parameter render the page as is;
//          overview year chart shows totals and its folded table keeps a per-resident column.
// - Req 4: Population used and its date (31 December of the year before) stay as defined
//          and are named once on every page that shows per-resident figures.
// - Req 5: Exact count per page kind (fewer and more both fail), year without population,
//          Data.astro below-1-EUR label, no switch left, amounts equal answers, and browser
//          checks pass at 320/375/1280 px in light, dark, forced-colors, WCAG 1.4.12 spacing, and print.

import assert from "node:assert/strict";
import { access, cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { copy } from "../src/copy/index.ts";
import * as routesMod from "../src/i18n/routes.ts";
import { formatEuroExact } from "../src/lib/format.ts";
import * as popMod from "../src/lib/population.ts";
import { loadAxeCoreSource } from "./helpers/axe.mjs";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";
import { enrichApiDir } from "./helpers/row-meta.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const taxesFixtureApiRoot = path.join(pkgRoot, "tests/fixture-taxes/api");
const plainFixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const popFixtureApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const NBSP = "\u00A0";

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

async function collectHtmlFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectHtmlFiles(full, baseDir)));
		} else if (entry.isFile() && entry.name.endsWith(".html")) {
			files.push(path.relative(baseDir, full).split(path.sep).join("/"));
		}
	}
	return files.sort();
}

function formatExpectedPerCapita(amountEur, residents, locale, signed = false) {
	const roundedAbs = Math.floor((Math.abs(amountEur) * 2 + residents) / (residents * 2));
	const rounded = roundedAbs === 0 ? 0 : amountEur < 0 ? -roundedAbs : roundedAbs;
	const absFmt = new Intl.NumberFormat(locale === "de" ? "de-DE" : "en-GB", {
		maximumFractionDigits: 0,
	}).format(Math.abs(rounded));
	const sign = rounded < 0 ? "\u2212" : signed && rounded > 0 ? "+" : "";
	const amt = locale === "de" ? `${sign}${absFmt}${NBSP}€` : `${sign}€${absFmt}`;
	return locale === "de" ? `${amt} je Einwohnerin und Einwohner` : `${amt} per resident`;
}

function parseCsvLine(line) {
	const cols = [];
	let cur = "";
	let inQuotes = false;
	for (let i = 0; i < line.length; i += 1) {
		const ch = line[i];
		if (inQuotes) {
			if (ch === '"' && line[i + 1] === '"') {
				cur += '"';
				i += 1;
			} else if (ch === '"') {
				inQuotes = false;
			} else {
				cur += ch;
			}
		} else if (ch === '"') {
			inQuotes = true;
		} else if (ch === ",") {
			cols.push(cur);
			cur = "";
		} else {
			cur += ch;
		}
	}
	cols.push(cur);
	return cols;
}

function decodeDataCsvHref(html) {
	const m = html.match(/href="(data:text\/csv[^"]+)"/i);
	assert.ok(m, "expected data:text/csv download link");
	const commaIdx = m[1].indexOf(",");
	return decodeURIComponent(m[1].slice(commaIdx + 1)).replace(/^\uFEFF/, "");
}

/**
 * Prepare a comprehensive fixture copy with:
 * - all budget plans (2025, 2026) and annual accounts (2024, 2025)
 * - expense-kind items on 2025 annual accounts (for /2025/ausgaben/personal/ & /en/2025/expenses/staff/)
 * - a small unit whose amounts are below 1 EUR per resident (2,000 / 5,000 / -3,000 EUR)
 * - 2026 root financial figures (investing_out 300,000, borrowing 150,000, repayment 50,000)
 * - a curated topic (`verwaltung`) via topics.toml
 */
async function buildComprehensiveFixture(tmpBase) {
	const apiDir = path.join(tmpBase, "api");
	await cp(taxesFixtureApiRoot, apiDir, { recursive: true });
	await cp(path.join(pkgRoot, "tests/fixture-taxes/instance.toml"), path.join(tmpBase, "instance.toml"));
	await cp(path.join(pkgRoot, "tests/fixture-taxes/manifest.json"), path.join(tmpBase, "manifest.json"));
	await writeFile(
		path.join(tmpBase, "topics.toml"),
		`[[topics]]
id = "verwaltung"
name_de = "Verwaltung"
name_en = "Administration"
description_de = "Gremien und Verwaltung."
description_en = "Councils and administration."
measure = "expenses"
codes = ["1.1.1"]
featured = true
`,
		"utf8",
	);

	// Add single-account expense items to 2025 annual accounts so ExpenseKind pages are built.
	const acc2025Path = path.join(apiDir, "v1/budget/999990000000/accounts/2025.json");
	const acc2025 = JSON.parse(await readFile(acc2025Path, "utf8"));
	const staffRow = acc2025.result.find((r) => r.row === 11);
	if (staffRow) {
		const staffActual = staffRow.amounts[2];
		const staffPlan = staffRow.amounts[1];
		staffRow.items = [
			{
				item: "5011000",
				label: "Beamtenbezüge",
				page: 14,
				amounts: [null, Math.round(staffPlan * 0.4), Math.round(staffActual * 0.4)],
			},
			{
				item: "5012000",
				label: "Vergütungen der Tarifbeschäftigten",
				page: 14,
				amounts: [null, staffPlan - Math.round(staffPlan * 0.4), staffActual - Math.round(staffActual * 0.4)],
			},
		];
	}
	await writeFile(acc2025Path, JSON.stringify(acc2025, null, 2), "utf8");

	// Add 2026 root financial figures so /2026/investitionen/ carries non-zero investing_out, borrowing, and repayment.
	const task2026Path = path.join(apiDir, "v1/budget/999990000000/plans/2026/lenses/task.json");
	const task2026 = JSON.parse(await readFile(task2026Path, "utf8"));
	const root2026 = task2026.nodes.find((n) => n.kind === "root");
	if (root2026) {
		root2026.financial = [
			{
				fiscal_year: 2026,
				role: "plan",
				operating_in: 20500000,
				operating_out: 20000000,
				operating: 500000,
				investing_in: 150000,
				investing_out: 300000,
				investing: -150000,
				balance: 350000,
				borrowing: 150000,
				repayment: 50000,
			},
		];
	}
	const smallNode = task2026.nodes.find((n) => n.unit?.slug === "produktbudget-11203");
	if (smallNode) {
		for (const fig of smallNode.figures) {
			if (fig.fiscal_year === 2026 && fig.role === "plan") {
				fig.income = 2000;
				fig.expenses = 5000;
				fig.result = -3000;
			}
		}
	}
	await writeFile(task2026Path, JSON.stringify(task2026, null, 2), "utf8");
	const dept2026Path = path.join(apiDir, "v1/budget/999990000000/plans/2026/lenses/department.json");
	const dept2026 = JSON.parse(await readFile(dept2026Path, "utf8"));
	const smallDeptNode = dept2026.nodes.find((n) => n.unit?.slug === "produktbudget-11203");
	if (smallDeptNode) {
		for (const fig of smallDeptNode.figures) {
			if (fig.fiscal_year === 2026 && fig.role === "plan") {
				fig.income = 2000;
				fig.expenses = 5000;
				fig.result = -3000;
			}
		}
		await writeFile(dept2026Path, JSON.stringify(dept2026, null, 2), "utf8");
	}

	// A group that spends less than 1 EUR per resident in every year it has.
	const plansDir = path.join(apiDir, "v1/budget/999990000000/plans");
	for (const year of (await readdir(plansDir, { withFileTypes: true })).filter((e) => e.isDirectory())) {
		const lensPath = path.join(plansDir, year.name, "lenses/task.json");
		const lens = JSON.parse(await readFile(lensPath, "utf8"));
		for (const node of lens.nodes.filter((n) => n.id === "group-1-2")) {
			for (const fig of node.figures) Object.assign(fig, { income: 0, expenses: 6000, result: -6000 });
		}
		await writeFile(lensPath, JSON.stringify(lens, null, 2), "utf8");
	}

	await enrichApiDir(apiDir);
	return apiDir;
}

/** The amount in euros a title such as "3.000.000 €", "−€1,234" or "291,26 € je …" states. */
function eurosOf(title, locale) {
	const digits = title.match(/\d[\d.,]*/)[0].replace(/[.,]$/, "");
	const value = Number(locale === "de" ? digits.replaceAll(".", "").replace(",", ".") : digits.replaceAll(",", ""));
	return /^[\u2212-]/.test(title.trim()) ? -value : value;
}

test("Req 1, 2, 3, L3 (unit): MIN_PER_CAPITA_EUR constant, < 1 EUR screen omission, CSV preserves 0 and rounded values, one Svelte component, no switch", async () => {
	assert.equal(popMod.MIN_PER_CAPITA_EUR, 1, "MIN_PER_CAPITA_EUR must be exported and equal 1");
	const popSrc = await readFile(path.join(pkgRoot, "src/lib/population.ts"), "utf8");
	assert.match(
		popSrc,
		/\/\*\*[\s\S]*?MIN_PER_CAPITA_EUR\s*=\s*1/,
		"MIN_PER_CAPITA_EUR must carry a doc comment explaining its reason",
	);

	const denom = {
		figure: {
			reference_date: "2025-12-31",
			residents: 10_300,
			male: 5050,
			female: 5250,
			basis: "Zensus 2022",
			official_url: "https://example.invalid/pop.xlsx",
			sha256: "1".repeat(64),
		},
		referenceDate: "2025-12-31",
		residents: 10_300,
		isFallbackDate: false,
		isPlanning: false,
	};

	// Screen display: below 1 EUR per resident -> null.
	assert.equal(popMod.computePerCapitaAmount(0, denom, "de", false), null, "0 EUR must be omitted on screen");
	assert.equal(popMod.computePerCapitaAmount(0, denom, "en", true), null, "signed 0 EUR must be omitted on screen");
	assert.equal(popMod.computePerCapitaAmount(5_000, denom, "de", false), null, "0.49 EUR/resident must be omitted");
	assert.equal(popMod.computePerCapitaAmount(10_299, denom, "de", false), null, "0.9999 EUR/resident must be omitted");
	assert.equal(popMod.computePerCapitaAmount(-10_299, denom, "en", true), null, "-0.9999 EUR/resident must be omitted");

	// Exactly 1 EUR per resident and above -> shown.
	const oneDe = popMod.computePerCapitaAmount(10_300, denom, "de", false);
	assert.ok(oneDe, "exact 1.00 EUR/resident must be shown");
	assert.equal(oneDe.roundedLabel, `1${NBSP}€ je Einwohnerin und Einwohner`);
	const negOneEn = popMod.computePerCapitaAmount(-10_300, denom, "en", true);
	assert.ok(negOneEn, "exact -1.00 EUR/resident must be shown");
	assert.equal(negOneEn.roundedLabel, "\u2212€1 per resident");

	// L3: CSV export preserves 0 for 0 EUR, rounded quotient for any other amount, and null without population.
	assert.equal(typeof popMod.computePerCapitaCsvEur, "function", "computePerCapitaCsvEur must be exported (L3)");
	assert.equal(popMod.computePerCapitaCsvEur(0, denom), 0, "L3: 0 EUR exports 0 in CSV");
	assert.equal(popMod.computePerCapitaCsvEur(5_000, denom), 0, "L3: 0.485 EUR/resident rounds to 0 in CSV");
	assert.equal(popMod.computePerCapitaCsvEur(6_000, denom), 1, "L3: 0.583 EUR/resident rounds to 1 in CSV");
	assert.equal(popMod.computePerCapitaCsvEur(-6_000, denom), -1, "L3: -0.583 EUR/resident rounds to -1 in CSV");
	assert.equal(popMod.computePerCapitaCsvEur(null, denom), null, "L3: null amount exports null (empty CSV cell)");
	assert.equal(
		popMod.computePerCapitaCsvEur(20_000_000, null),
		null,
		"L3: null population exports null (empty CSV cell)",
	);

	// Review 1 L3: the 1 EUR display limit is sourced from MIN_PER_CAPITA_EUR, never typed by hand in copy.
	assert.equal(
		typeof popMod.formatPerCapitaBelowThreshold,
		"function",
		"L3: formatPerCapitaBelowThreshold helper must be exported from population.ts",
	);
	for (const locale of ["de", "en"]) {
		const limitFormatted = formatEuroExact(popMod.MIN_PER_CAPITA_EUR, locale);
		assert.match(
			copy[locale].perCapita.belowThreshold,
			/\{limit\}/,
			`L3 (${locale}): copy.perCapita.belowThreshold must use {limit} slot instead of hardcoding the threshold`,
		);
		assert.match(
			copy[locale].pages.method.perCapitaSection.body,
			/\{limit\}/,
			`L3 (${locale}): method perCapitaSection.body must use {limit} slot instead of hardcoding the threshold`,
		);
		assert.ok(
			popMod.formatPerCapitaBelowThreshold(locale).includes(limitFormatted),
			`L3 (${locale}): formatPerCapitaBelowThreshold must include "${limitFormatted}"`,
		);
		const methodBody = popMod.buildPerCapitaMethodBody(
			{
				area: { ars: "999990000000", name: "Musterstadt" },
				publisher: "Statistisches Landesamt",
				licence: { id: "dl-de/by-2-0", name: "DL-DE-BY-2.0", url: "https://example.invalid" },
				figures: [denom.figure],
			},
			locale,
		);
		assert.ok(
			methodBody.includes(limitFormatted),
			`L3 (${locale}): buildPerCapitaMethodBody must fill {limit} with "${limitFormatted}"`,
		);
		assert.doesNotMatch(methodBody, /\{limit\}/, `L3 (${locale}): method body must not leak raw {limit}`);
	}

	// Review 1 L4: German years-page per-resident sentence must not collide year and amount side-by-side.
	assert.doesNotMatch(
		copy.de.trend.leadPerCapitaBoth,
		/\{actualYear\}\s+\{actualPerCapita\}|\{planYear\}\s+\{planPerCapita\}/,
		"L4: German leadPerCapitaBoth must not place year directly before the amount",
	);
	assert.doesNotMatch(
		copy.de.trend.leadPerCapitaOne,
		/\{year\}\s+\{perCapita\}/,
		"L4: German leadPerCapitaOne must not place year directly before the amount",
	);

	// Req 1 & L4: ONE shared component PerResidentAmount.svelte carrying data-per-resident-component, no copy/i18n/format imports.
	const perResSrc = await readFile(path.join(pkgRoot, "src/components/PerResidentAmount.svelte"), "utf8");
	assert.match(
		perResSrc,
		/data-per-resident-component/,
		"PerResidentAmount.svelte must emit data-per-resident-component",
	);
	assert.doesNotMatch(
		perResSrc,
		/from\s+["'][^"']*(?:copy|i18n|format)/,
		"PerResidentAmount.svelte must not import copy/i18n/format",
	);
	await assert.rejects(
		access(path.join(pkgRoot, "src/components/PerResidentAmount.astro")),
		"PerResidentAmount.astro must be replaced by single shared PerResidentAmount.svelte",
	);

	// Req 3: OverviewUnitScript.astro and switch route helpers are gone.
	await assert.rejects(
		access(path.join(pkgRoot, "src/components/OverviewUnitScript.astro")),
		"OverviewUnitScript.astro must be deleted",
	);
	assert.equal("overviewPerCapitaQuery" in routesMod, false, "overviewPerCapitaQuery must be removed from routes.ts");
	assert.equal("overviewUnitHref" in routesMod, false, "overviewUnitHref must be removed from routes.ts");
});

test("Req 1–5, F1–F3, L4 (built site): exact per-resident count per page kind, one HTML component mark, no new cards, ring-below lines, no switch", async (t) => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-per-resident-"));

	try {
		const apiDir = await buildComprehensiveFixture(tmpBase);
		const distDir = path.join(tmpBase, "dist");
		const res = buildSiteToOutDir(apiDir, distDir, { BEVOELKERUNG_API_DIR: popFixtureApiRoot }, { allowFailure: true });
		assert.equal(res.status, 0, `comprehensive build failed:\n${res.stdout}\n${res.stderr}`);

		// Read raw API answers directly to assert rendered values equal answer_amount / answer_residents.
		const budgetJson = JSON.parse(await readFile(path.join(apiDir, "v1/budget/999990000000.json"), "utf8"));
		const popJson = JSON.parse(await readFile(path.join(popFixtureApiRoot, "v1/population/999990000000.json"), "utf8"));
		const task2026 = JSON.parse(
			await readFile(path.join(apiDir, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
		);
		const inc2026 = JSON.parse(await readFile(path.join(apiDir, "v1/budget/999990000000/income/2026.json"), "utf8"));
		const acc2025 = JSON.parse(await readFile(path.join(apiDir, "v1/budget/999990000000/accounts/2025.json"), "utf8"));
		const topicsJson = JSON.parse(await readFile(path.join(apiDir, "v1/budget/999990000000/topics.json"), "utf8"));
		const topicVerw2026 = topicsJson.topics
			.find((tp) => tp.id === "verwaltung")
			.years.find((y) => y.fiscal_year === 2026);

		const residentsFor = (fiscalYear) =>
			popJson.figures.find((f) => f.reference_date === `${fiscalYear - 1}-12-31`).residents;
		const res2026 = residentsFor(2026);
		const res2025 = residentsFor(2025);

		const y2026Totals = budgetJson.years.find((y) => y.fiscal_year === 2026).best.totals;
		const y2025Totals = budgetJson.years.find((y) => y.fiscal_year === 2025).accounts.totals;
		const area1Fig = task2026.nodes
			.find((n) => n.id === "area-1")
			.figures.find((f) => f.fiscal_year === 2026 && f.role === "plan");
		const unit11101Fig = task2026.nodes
			.find((n) => n.unit?.slug === "produktbudget-11101")
			.figures.find((f) => f.fiscal_year === 2026 && f.role === "plan");
		const taxKind = inc2026.default.kinds.find((k) => k.slug_en === "taxes");
		const taxAmount = taxKind.plan_amount_eur ?? taxKind.amount_eur;
		const staffAmount = acc2025.result.find((r) => r.row === 11).amounts[2];
		const inv2026Fin = task2026.nodes.find((n) => n.kind === "root").financial[0];

		// 1. Exact count of [data-per-capita] per page kind (L4: fewer and more both fail!),
		//    exact answers match, zero new cards on F1/F3 pages, and exactly 1 attribution note.
		const pageKindCases = [
			{
				kind: "start",
				de: "/",
				en: "/en/",
				exactCount: 7, // 1 directly below ring (planned) + 3 in plan card + 3 in actual card
				expectNoStrip: true,
				expectBelowRing: true,
				expectedDe: [
					`Das sind ${formatExpectedPerCapita(y2026Totals.expenses, res2026, "de")} (geplant).`,
					formatExpectedPerCapita(y2026Totals.income, res2026, "de"),
					formatExpectedPerCapita(y2026Totals.expenses, res2026, "de"),
					formatExpectedPerCapita(y2026Totals.result, res2026, "de", true),
					formatExpectedPerCapita(y2025Totals.income, res2025, "de"),
					formatExpectedPerCapita(y2025Totals.expenses, res2025, "de"),
					formatExpectedPerCapita(y2025Totals.result, res2025, "de", true),
				],
				expectedEn: [
					`That is ${formatExpectedPerCapita(y2026Totals.expenses, res2026, "en")} (planned).`,
					formatExpectedPerCapita(y2026Totals.income, res2026, "en"),
					formatExpectedPerCapita(y2026Totals.expenses, res2026, "en"),
					formatExpectedPerCapita(y2026Totals.result, res2026, "en", true),
					formatExpectedPerCapita(y2025Totals.income, res2025, "en"),
					formatExpectedPerCapita(y2025Totals.expenses, res2025, "en"),
					formatExpectedPerCapita(y2025Totals.result, res2025, "en", true),
				],
			},
			{
				kind: "year",
				de: "/2026/",
				en: "/en/2026/",
				exactCount: 3, // in TotalsStrip only (0 below ring)
				expectBelowRing: false,
				expectedDe: [
					formatExpectedPerCapita(y2026Totals.income, res2026, "de"),
					formatExpectedPerCapita(y2026Totals.expenses, res2026, "de"),
					formatExpectedPerCapita(y2026Totals.result, res2026, "de", true),
				],
				expectedEn: [
					formatExpectedPerCapita(y2026Totals.income, res2026, "en"),
					formatExpectedPerCapita(y2026Totals.expenses, res2026, "en"),
					formatExpectedPerCapita(y2026Totals.result, res2026, "en", true),
				],
			},
			{
				kind: "task",
				de: "/2026/aufgabe/area-1/",
				en: "/en/2026/task/area-1/",
				exactCount: 3,
				expectBelowRing: false,
				expectedDe: [
					formatExpectedPerCapita(area1Fig.income, res2026, "de"),
					formatExpectedPerCapita(area1Fig.expenses, res2026, "de"),
					formatExpectedPerCapita(area1Fig.result, res2026, "de", true),
				],
				expectedEn: [
					formatExpectedPerCapita(area1Fig.income, res2026, "en"),
					formatExpectedPerCapita(area1Fig.expenses, res2026, "en"),
					formatExpectedPerCapita(area1Fig.result, res2026, "en", true),
				],
			},
			{
				kind: "department root",
				de: "/2026/amt/",
				en: "/en/2026/department/",
				exactCount: 3,
				expectBelowRing: false,
				expectedDe: [
					formatExpectedPerCapita(y2026Totals.income, res2026, "de"),
					formatExpectedPerCapita(y2026Totals.expenses, res2026, "de"),
					formatExpectedPerCapita(y2026Totals.result, res2026, "de", true),
				],
				expectedEn: [
					formatExpectedPerCapita(y2026Totals.income, res2026, "en"),
					formatExpectedPerCapita(y2026Totals.expenses, res2026, "en"),
					formatExpectedPerCapita(y2026Totals.result, res2026, "en", true),
				],
			},
			{
				kind: "unit",
				de: "/2026/einheit/produktbudget-11101/",
				en: "/en/2026/unit/produktbudget-11101/",
				exactCount: 3,
				expectBelowRing: false,
				expectedDe: [
					formatExpectedPerCapita(unit11101Fig.income, res2026, "de"),
					formatExpectedPerCapita(unit11101Fig.expenses, res2026, "de"),
					formatExpectedPerCapita(unit11101Fig.result, res2026, "de", true),
				],
				expectedEn: [
					formatExpectedPerCapita(unit11101Fig.income, res2026, "en"),
					formatExpectedPerCapita(unit11101Fig.expenses, res2026, "en"),
					formatExpectedPerCapita(unit11101Fig.result, res2026, "en", true),
				],
			},
			{
				kind: "topic",
				de: "/2026/themen/verwaltung/",
				en: "/en/2026/topics/verwaltung/",
				exactCount: 3,
				expectBelowRing: false,
				expectedDe: [
					formatExpectedPerCapita(topicVerw2026.amount_eur, res2026, "de"),
					formatExpectedPerCapita(topicVerw2026.own_income_eur, res2026, "de"),
					formatExpectedPerCapita(Math.abs(topicVerw2026.subsidy_eur), res2026, "de"),
				],
				expectedEn: [
					formatExpectedPerCapita(topicVerw2026.amount_eur, res2026, "en"),
					formatExpectedPerCapita(topicVerw2026.own_income_eur, res2026, "en"),
					formatExpectedPerCapita(Math.abs(topicVerw2026.subsidy_eur), res2026, "en"),
				],
			},
			{
				kind: "income overview",
				de: "/2026/einnahmen/",
				en: "/en/2026/income/",
				exactCount: 3,
				expectBelowRing: false,
				expectedDe: [
					formatExpectedPerCapita(y2026Totals.income, res2026, "de"),
					formatExpectedPerCapita(y2026Totals.expenses, res2026, "de"),
					formatExpectedPerCapita(y2026Totals.result, res2026, "de", true),
				],
				expectedEn: [
					formatExpectedPerCapita(y2026Totals.income, res2026, "en"),
					formatExpectedPerCapita(y2026Totals.expenses, res2026, "en"),
					formatExpectedPerCapita(y2026Totals.result, res2026, "en", true),
				],
			},
			{
				kind: "income kind",
				de: "/2026/einnahmen/steuern/",
				en: "/en/2026/income/taxes/",
				exactCount: 1, // directly below ring; NO card strip (F3)
				expectNoStrip: true,
				expectBelowRing: true,
				expectedDe: [`Das sind ${formatExpectedPerCapita(taxAmount, res2026, "de")}.`],
				expectedEn: [`That is ${formatExpectedPerCapita(taxAmount, res2026, "en")}.`],
			},
			{
				kind: "expense kind",
				de: "/2025/ausgaben/personal/",
				en: "/en/2025/expenses/staff/",
				exactCount: 1, // directly below ring; NO card strip (F3)
				expectNoStrip: true,
				expectBelowRing: true,
				expectedDe: [`Das sind ${formatExpectedPerCapita(staffAmount, res2025, "de")}.`],
				expectedEn: [`That is ${formatExpectedPerCapita(staffAmount, res2025, "en")}.`],
			},
			{
				kind: "investments",
				de: "/2026/investitionen/",
				en: "/en/2026/investments/",
				exactCount: 1, // investing_out ONLY, below chart; nothing for borrowing/repayment; NO card strip (F1/F3)
				expectNoStrip: true,
				expectedDe: [formatExpectedPerCapita(inv2026Fin.investing_out, res2026, "de")],
				expectedEn: [formatExpectedPerCapita(inv2026Fin.investing_out, res2026, "en")],
				forbiddenDe: [
					formatExpectedPerCapita(inv2026Fin.borrowing, res2026, "de"),
					formatExpectedPerCapita(inv2026Fin.repayment, res2026, "de"),
				],
				forbiddenEn: [
					formatExpectedPerCapita(inv2026Fin.borrowing, res2026, "en"),
					formatExpectedPerCapita(inv2026Fin.repayment, res2026, "en"),
				],
			},
			{
				kind: "years page",
				de: "/verlauf/aufgabe/",
				en: "/en/trend/task/",
				exactCount: 2, // one quiet line below lead for the 2 headline years; NO card strip (F3)
				expectNoStrip: true,
				expectedDe: [
					formatExpectedPerCapita(y2025Totals.expenses, res2025, "de"),
					formatExpectedPerCapita(y2026Totals.expenses, res2026, "de"),
				],
				expectedEn: [
					formatExpectedPerCapita(y2025Totals.expenses, res2025, "en"),
					formatExpectedPerCapita(y2026Totals.expenses, res2026, "en"),
				],
			},
		];

		for (const c of pageKindCases) {
			for (const [locale, route, expectedList, forbiddenList] of [
				["de", c.de, c.expectedDe, c.forbiddenDe ?? []],
				["en", c.en, c.expectedEn, c.forbiddenEn ?? []],
			]) {
				const html = await readFile(routeToDistFile(distDir, route), "utf8");
				const pcCount = (html.match(/\bdata-per-capita(?!-)/g) ?? []).length;
				assert.equal(
					pcCount,
					c.exactCount,
					`${c.kind} (${route}): expected EXACTLY ${c.exactCount} [data-per-capita] elements, got ${pcCount}`,
				);
				if (c.expectNoStrip) {
					assert.doesNotMatch(
						html,
						/data-totals-strip/,
						`${c.kind} (${route}): must NOT add a TotalsStrip card block (F1/F3)`,
					);
				}
				const explorerMatch = html.match(
					/<div\b[^>]*data-level-explorer[^>]*>([\s\S]*?)<div\b[^>]*class="explorer-list/i,
				);
				if (c.expectBelowRing === true) {
					assert.ok(explorerMatch, `${c.kind} (${route}): missing LevelExplorer before .explorer-list`);
					const belowRingCount = (explorerMatch[1].match(/\bdata-per-capita(?!-)/g) ?? []).length;
					assert.equal(
						belowRingCount,
						1,
						`${c.kind} (${route}): expected exactly 1 [data-per-capita] directly below ring (above .explorer-list), got ${belowRingCount}`,
					);
					const picsEnd = explorerMatch[1].indexOf("</div></div>");
					const pcPos = explorerMatch[1].indexOf("data-per-capita");
					assert.ok(
						pcPos > picsEnd && picsEnd >= 0,
						`${c.kind} (${route}): line must sit AFTER ring (.pics), BEFORE .explorer-list`,
					);
				} else if (c.expectBelowRing === false && explorerMatch) {
					assert.doesNotMatch(
						explorerMatch[1],
						/\bdata-per-capita(?!-)/,
						`${c.kind} (${route}): page with TotalsStrip must NOT repeat per-resident below the ring (F2)`,
					);
				}

				if (c.kind === "investments") {
					const chartEnd = html.indexOf("</figure>");
					const pcIdx = html.indexOf("data-per-capita");
					const detailsIdx = html.indexOf("data-investments-table-details");
					assert.ok(
						chartEnd > 0 && pcIdx > chartEnd && pcIdx < detailsIdx,
						`${route}: investments per-resident line must sit directly below the chart figure and above the folded table`,
					);
				}
				if (c.kind === "years page") {
					const leadEnd = html.indexOf("</p>", html.indexOf("data-trend-lead"));
					const pcLineIdx = html.indexOf("data-trend-per-capita-lead");
					assert.ok(
						leadEnd > 0 && pcLineIdx > leadEnd,
						`${route}: trend per-resident line must sit directly below data-trend-lead`,
					);
					// F3: each headline amount appears once in the hero (not repeated in cards).
					const heroHtml = html.match(/<section\b[^>]*class="section hero"[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
					const planExact = locale === "de" ? "20.000.000" : "€20,000,000";
					const planExactMatches = (
						heroHtml.match(new RegExp(planExact.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "g")) ?? []
					).length;
					// Appears in title="..." and sr-only of the single <strong> in the lead (2 attr/span hits in 1 <strong>), never a second time.
					assert.ok(
						planExactMatches <= 2,
						`${route}: hero must not duplicate headline amount (found ${planExactMatches} occurrences of ${planExact})`,
					);
				}

				for (const expected of expectedList) {
					assert.ok(html.includes(expected), `${c.kind} (${route}, ${locale}): missing expected "${expected}"`);
				}
				for (const forbidden of forbiddenList) {
					assert.equal(
						html.includes(forbidden),
						false,
						`${c.kind} (${route}, ${locale}): must NOT show "${forbidden}" (borrowing/repayment excluded)`,
					);
				}

				// hh-ui-notices Req 9: residents licence text lives on /methode/#per-capita and in the footer,
				// never repeated as an open [data-per-capita-note] paragraph per page.
				const noteCount = (html.match(/\bdata-per-capita-note\b/g) ?? []).length;
				assert.equal(noteCount, 0, `${c.kind} (${route}): Stage 3 [data-per-capita-note] must stay off pages`);
				assert.match(
					html,
					/data-footer-population-attribution/,
					`${c.kind} (${route}): footer must carry population attribution`,
				);
			}
		}

		// 2. Req 2: Small amount (< 1 EUR/resident) has NO per-resident line and NO per-capita note.
		for (const smallRoute of ["/2026/einheit/produktbudget-11203/", "/en/2026/unit/produktbudget-11203/"]) {
			const html = await readFile(routeToDistFile(distDir, smallRoute), "utf8");
			assert.doesNotMatch(html, /\bdata-per-capita(?!-)/, `${smallRoute}: amounts < 1 EUR/resident must show no line`);
			assert.doesNotMatch(
				html,
				/\bdata-per-capita-note\b/,
				`${smallRoute}: page with 0 per-resident lines must show no attribution note`,
			);
			assert.doesNotMatch(
				html,
				/data-footer-population-attribution/,
				`${smallRoute}: page with 0 per-resident lines must show no footer population attribution`,
			);
		}

		// 3. Req 2 (single rows of a table): unit tables & accounts-items tables never render data-per-capita.
		for (const tableRoute of [
			"/2026/einheit/produktbudget-11101/",
			"/2026/einnahmen/steuern/",
			"/2025/ausgaben/personal/",
		]) {
			const html = await readFile(routeToDistFile(distDir, tableRoute), "utf8");
			for (const tbl of html.matchAll(/<table\b[^>]*>([\s\S]*?)<\/table>/gi)) {
				assert.doesNotMatch(
					tbl[1],
					/\bdata-per-capita(?!-)/,
					`${tableRoute}: single table rows must never show per-capita`,
				);
			}
		}

		// A years page whose every amount is below the limit keeps its column, its note and the
		// attribution, because its CSV carries the residents (review 2 M1).
		for (const [route, below] of [
			["/verlauf/aufgabe/group-1-2/", popMod.formatPerCapitaBelowThreshold("de")],
			["/en/trend/task/group-1-2/", popMod.formatPerCapitaBelowThreshold("en")],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.doesNotMatch(html, /\bdata-per-capita(?!-)/, `${route}: no line for amounts below the limit`);
			assert.ok(html.includes(below), `${route}: the column says why a year shows no amount`);
			assert.doesNotMatch(html, /\bdata-per-capita-note\b/, `${route}: Stage 3 per-capita note moved to /methode/`);
			assert.match(html, /data-footer-population-attribution/, `${route}: the footer names publisher and licence`);
		}

		// 4. L4 + Req 3: Scan EVERY HTML file in the entire built site:
		//    - Zero switch/query markup anywhere
		//    - Every single [data-per-capita] carries [data-per-resident-component] (exact count match!)
		const allHtmlFiles = await collectHtmlFiles(distDir);
		assert.ok(allHtmlFiles.length > 50, `expected built site pages, got ${allHtmlFiles.length}`);
		const populations = popJson.figures.map((f) => f.residents);
		let comparedCards = 0;
		for (const rel of allHtmlFiles) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			// Each card's line belongs to that card's own amount (review 2 M2).
			const locale = rel.startsWith("en/") ? "en" : "de";
			for (const [card, item] of html.matchAll(
				/<div class="(?:fig-card|card-fig)\b[^>]*data-(?:totals|card)-item="(\w+)"[\s\S]*?<\/div>/g,
			)) {
				const line = card.match(/<dd[^>]*title="([^"]+)"[^>]*data-per-capita(?!-)/);
				if (!line) continue;
				const amount = eurosOf(card.match(/<dd class="(?:fig|card)-amount\b[^>]*title="([^"]+)"/)[1], locale);
				const perResident = eurosOf(line[1], locale);
				assert.ok(
					populations.some((residents) => Math.abs(amount / residents - perResident) < 0.006),
					`${rel}: ${item} of ${amount} EUR shows "${line[1]}", which is no share of it`,
				);
				comparedCards++;
			}
			assert.doesNotMatch(html, /data-per-capita-switch/, `${rel}: overview switch must be removed`);
			assert.doesNotMatch(html, /je=einwohner|per=resident/, `${rel}: switch query parameter must be removed`);
			assert.doesNotMatch(
				html,
				/data-overview-unit-view="per-capita"/,
				`${rel}: duplicate per-capita chart must be removed`,
			);
			const pcHits = (html.match(/\bdata-per-capita(?!-)/g) ?? []).length;
			const compHits = (html.match(/\bdata-per-resident-component\b/g) ?? []).length;
			assert.equal(
				pcHits,
				compHits,
				`L4 ${rel}: every [data-per-capita] (${pcHits}) must come from PerResidentAmount.svelte (${compHits} data-per-resident-component)`,
			);
		}

		assert.ok(comparedCards > 200, `expected the cards of every page to be compared, got ${comparedCards}`);

		// Start page overview year chart shows totals (1 chart), folded table keeps per-resident column.
		for (const [locale, route] of [
			["de", "/"],
			["en", "/en/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const chartCount = (html.match(/<figure\b[^>]*data-years-chart/gi) ?? []).length;
			assert.equal(chartCount, 1, `${route}: expected exactly 1 overview totals chart, got ${chartCount}`);
			const foldMatch = html.match(/<details\b[^>]*data-overview-years-details="total"[^>]*>([\s\S]*?)<\/details>/i);
			assert.ok(foldMatch, `${route}: missing overview years table fold`);
			const colHeader =
				locale === "de" ? "je Einwohnerin und Einwohner (Ergebnis, sonst Plan)" : "per resident (result, else plan)";
			assert.ok(
				foldMatch[1].includes(colHeader),
				`${route}: start page folded years table must keep "${colHeader}" column`,
			);
			const expected2026Cell = locale === "de" ? `1.942${NBSP}€` : "€1,942";
			assert.ok(
				foldMatch[1].includes(expected2026Cell),
				`${route}: start page folded years table must show 2026 per-resident amount ${expected2026Cell}`,
			);
		}

		// 5. Browser checks (Chromium CDP): old query links, F2 ring-below visibility on /, open years table at 320/375 px,
		//    WCAG 1.4.12 text spacing, forced-colors, print, and axe-core in light/dark.
		await t.test(
			"Browser checks (Chromium CDP): old links, start ring line, open years table, 320/375/1280, WCAG 1.4.12, forced-colors, print, axe",
			async (st) => {
				const chromeBin = findHeadlessChrome();
				if (!chromeBin) {
					st.skip("headless Chromium not installed");
					return;
				}
				const axeBundle = await loadAxeCoreSource();
				const srv = await startDistServer(distDir);
				const browser = await launchCdpBrowser(chromeBin);
				try {
					// Old links with ?je=einwohner / ?per=resident load cleanly with HTTP 200 and show totals chart + per-resident lines.
					for (const oldPath of [
						"/?je=einwohner",
						"/en/?per=resident",
						"/?je=einwohner#je-einwohner",
						"/en/?per=resident#per-resident",
					]) {
						await browser.setViewport(1280, 900);
						const resp = await fetch(`${srv.origin}${oldPath}`);
						assert.equal(resp.status, 200, `${oldPath}: old link must return HTTP 200`);
						await browser.goto(`${srv.origin}${oldPath}`);
						const state = await browser.eval(`(() => ({
							charts: document.querySelectorAll("[data-years-chart]").length,
							switches: document.querySelectorAll("[data-per-capita-switch]").length,
							perCap: document.querySelectorAll("[data-per-capita]").length,
							sw: document.documentElement.scrollWidth,
							vw: document.documentElement.clientWidth,
						}))()`);
						assert.equal(state.charts, 1, `${oldPath}: must show one totals chart`);
						assert.equal(state.switches, 0, `${oldPath}: must show no switch`);
						assert.equal(state.perCap, 7, `${oldPath}: must show 7 per-resident lines (1 below ring + 6 in cards)`);
						assert.ok(state.sw <= state.vw, `${oldPath}: zero horizontal overflow`);
					}

					// F2: on / at 375x812 and 1280x900, the first [data-per-capita] stands directly below the ring (not down in cards).
					for (const [w, h] of [
						[375, 812],
						[1280, 900],
					]) {
						await browser.setViewport(w, h);
						await browser.goto(`${srv.origin}/`);
						const pos = await browser.eval(`(() => {
							const ring = document.querySelector("[data-level-explorer] .pics");
							const firstPc = document.querySelector("[data-per-capita]");
							const list = document.querySelector("[data-level-explorer] .explorer-list");
							const rr = ring.getBoundingClientRect();
							const pr = firstPc.getBoundingClientRect();
							const lr = list.getBoundingClientRect();
							return { ringBottom: Math.round(rr.bottom), pcTop: Math.round(pr.top), pcBottom: Math.round(pr.bottom), listTop: Math.round(lr.top), inExplorer: Boolean(firstPc.closest("[data-level-explorer]")) };
						})()`);
						assert.equal(pos.inExplorer, true, `F2 ${w}x${h} /: first [data-per-capita] must be inside LevelExplorer`);
						assert.ok(
							pos.pcTop >= pos.ringBottom - 4 && pos.pcBottom <= pos.listTop + 4,
							`F2 ${w}x${h} /: per-resident line (${pos.pcTop}..${pos.pcBottom}) must sit directly between ring (${pos.ringBottom}) and list (${pos.listTop})`,
						);
					}

					// Review 1 Finding 1: opening the start-page years table fold on 320 px and 375 px
					// must NOT make the document scroll sideways (normal, WCAG 1.4.12 spacing, and forced colours).
					for (const homeRoute of ["/", "/en/"]) {
						for (const width of [320, 375]) {
							await browser.setViewport(width, 900);
							await browser.goto(`${srv.origin}${homeRoute}`);
							await browser.eval(`(() => {
								const d = document.querySelector('[data-overview-years-details="total"]');
								if (d) d.open = true;
							})()`);
							const openNormal = await browser.eval(
								`({ sw: document.documentElement.scrollWidth, vw: document.documentElement.clientWidth })`,
							);
							assert.ok(
								openNormal.sw <= openNormal.vw,
								`Review 1 F1 ${width}px ${homeRoute} (open years table): overflow ${openNormal.sw} > ${openNormal.vw}`,
							);

							await browser.eval(`(() => {
								const st = document.createElement("style");
								st.id = "wcag-spacing-test";
								st.textContent = "* { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important; } p { margin-bottom: 2em !important; }";
								document.head.appendChild(st);
							})()`);
							const openSpacing = await browser.eval(
								`({ sw: document.documentElement.scrollWidth, vw: document.documentElement.clientWidth })`,
							);
							assert.ok(
								openSpacing.sw <= openSpacing.vw,
								`Review 1 F1 ${width}px ${homeRoute} (open years table + WCAG 1.4.12): overflow ${openSpacing.sw} > ${openSpacing.vw}`,
							);
							await browser.eval(`document.getElementById("wcag-spacing-test")?.remove()`);

							await browser.send("Emulation.setEmulatedMedia", {
								media: "screen",
								features: [{ name: "forced-colors", value: "active" }],
							});
							const openForced = await browser.eval(
								`({ sw: document.documentElement.scrollWidth, vw: document.documentElement.clientWidth })`,
							);
							assert.ok(
								openForced.sw <= openForced.vw,
								`Review 1 F1 ${width}px ${homeRoute} (open years table + forced-colors): overflow ${openForced.sw} > ${openForced.vw}`,
							);
							await browser.send("Emulation.setEmulatedMedia", { media: "screen", features: [] });
						}
					}

					// Review 1 M1: phone text sizes on every totals strip must stay at origin/main scale
					// (.fig-amount >= 16 px, dt >= 12.48 px = 0.78 rem, non-original .fig-per-capita >= 12 px = 0.75 rem).
					for (const stripRoute of [
						"/2026/",
						"/2026/einheit/produktbudget-11101/",
						"/2025/einheit/produktbudget-11101/",
					]) {
						for (const width of [320, 375]) {
							await browser.setViewport(width, 812);
							await browser.goto(`${srv.origin}${stripRoute}`);
							const sizes = await browser.eval(`(() => {
								const strip = document.querySelector("[data-totals-strip]");
								const hasOriginal = strip?.hasAttribute("data-has-original") ?? false;
								const amtFs = [...document.querySelectorAll(".fig-strip .fig-amount")].map((el) => Number.parseFloat(getComputedStyle(el).fontSize));
								const dtFs = [...document.querySelectorAll(".fig-strip dt")].map((el) => Number.parseFloat(getComputedStyle(el).fontSize));
								const pcFs = [...document.querySelectorAll(".fig-strip .fig-per-capita:not(.fig-per-capita-empty)")].map((el) => Number.parseFloat(getComputedStyle(el).fontSize));
								const lines = [...document.querySelectorAll(".fig-strip .fig-per-capita:not(.fig-per-capita-empty)")].map((el) => Math.round(el.getBoundingClientRect().height / Number.parseFloat(getComputedStyle(el).lineHeight)));
								return { hasOriginal, maxLines: Math.max(...lines), minAmt: Math.min(...amtFs), minDt: Math.min(...dtFs), minPc: Math.min(...pcFs) };
							})()`);
							assert.equal(sizes.maxLines, 1, `${width}px ${stripRoute}: the per-resident line does not wrap`);
							assert.ok(
								sizes.minAmt >= 15.99,
								`M1 ${width}px ${stripRoute}: .fig-strip .fig-amount font-size ${sizes.minAmt}px must be >= 16px`,
							);
							assert.ok(
								sizes.minDt >= 12.47,
								`M1 ${width}px ${stripRoute}: .fig-strip dt font-size ${sizes.minDt}px must be >= 12.48px (0.78rem)`,
							);
							if (!sizes.hasOriginal) {
								assert.ok(
									sizes.minPc >= 11.99,
									`M1 ${width}px ${stripRoute}: .fig-strip .fig-per-capita font-size ${sizes.minPc}px must be >= 12px (0.75rem)`,
								);
							}
						}
					}

					// Inspect all key changed page kinds at 320, 375 and 1280 px in light + dark, WCAG 1.4.12 spacing,
					// forced-colors, print, computed AAA >= 7:1 contrast, and axe-core.
					const visualRoutes = [
						"/",
						"/2026/einheit/produktbudget-11101/",
						"/2026/themen/verwaltung/",
						"/2026/einnahmen/steuern/",
						"/2025/ausgaben/personal/",
						"/2026/investitionen/",
						"/verlauf/aufgabe/",
					];
					for (const route of visualRoutes) {
						for (const width of [320, 375, 1280]) {
							await browser.setViewport(width, 900);
							await browser.goto(`${srv.origin}${route}`);
							const check = await browser.eval(`(() => {
								const sw = document.documentElement.scrollWidth;
								const vw = document.documentElement.clientWidth;
								const pcs = [...document.querySelectorAll("[data-per-capita]")].map((el) => {
									const r = el.getBoundingClientRect();
									return { w: r.width, h: r.height, left: r.left, right: r.right, text: el.textContent?.trim() };
								});
								return { sw, vw, pcs };
							})()`);
							assert.ok(check.sw <= check.vw, `${width}px ${route}: overflow ${check.sw} > ${check.vw}`);
							assert.ok(check.pcs.length >= 1, `${width}px ${route}: expected visible per-capita lines`);
							for (const pc of check.pcs) {
								assert.ok(pc.h > 0 && pc.right <= check.vw + 1, `${width}px ${route}: clipped per-capita "${pc.text}"`);
							}
							if (width === 320) {
								await browser.eval(`(() => {
									const st = document.createElement("style");
									st.id = "wcag-spacing-test";
									st.textContent = "* { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important; } p { margin-bottom: 2em !important; }";
									document.head.appendChild(st);
								})()`);
								const spaced = await browser.eval(`(() => {
									const sw = document.documentElement.scrollWidth;
									const vw = document.documentElement.clientWidth;
									const cardOverlaps = [];
									for (const card of document.querySelectorAll(".fig-card, .card-fig")) {
										const kids = [...card.children].filter((c) => {
											const r = c.getBoundingClientRect();
											return r.width > 0 && r.height > 0 && getComputedStyle(c).display !== "none";
										});
										for (let i = 0; i < kids.length; i++) {
											for (let j = i + 1; j < kids.length; j++) {
												const a = kids[i].getBoundingClientRect();
												const b = kids[j].getBoundingClientRect();
												if (!(a.right <= b.left + 0.5 || b.right <= a.left + 0.5 || a.bottom <= b.top + 0.5 || b.bottom <= a.top + 0.5)) {
													cardOverlaps.push([kids[i].className, kids[j].className]);
												}
											}
										}
									}
									return { sw, vw, cardOverlaps };
								})()`);
								assert.ok(spaced.sw <= spaced.vw, `320px WCAG 1.4.12 ${route}: overflow ${spaced.sw} > ${spaced.vw}`);
								assert.deepEqual(spaced.cardOverlaps, [], `320px WCAG 1.4.12 ${route}: card overlaps`);
								await browser.eval(`document.getElementById("wcag-spacing-test")?.remove()`);
							}
						}

						// Forced-colors and print checks at desktop width.
						await browser.setViewport(1280, 900);
						await browser.goto(`${srv.origin}${route}`);
						await browser.send("Emulation.setEmulatedMedia", {
							media: "screen",
							features: [{ name: "forced-colors", value: "active" }],
						});
						const forced = await browser.eval(
							`({ sw: document.documentElement.scrollWidth, vw: document.documentElement.clientWidth, pcs: document.querySelectorAll("[data-per-capita]").length })`,
						);
						assert.ok(forced.sw <= forced.vw, `forced-colors ${route}: overflow ${forced.sw} > ${forced.vw}`);
						assert.ok(forced.pcs >= 1, `forced-colors ${route}: per-capita lines must remain visible`);

						await browser.setViewport(1024, 900);
						await browser.send("Emulation.setEmulatedMedia", { media: "print", features: [] });
						const printed = await browser.eval(
							`({ sw: document.documentElement.scrollWidth, vw: document.documentElement.clientWidth, pcs: [...document.querySelectorAll("[data-per-capita]")].filter((e) => e.getBoundingClientRect().height > 0).length })`,
						);
						assert.ok(printed.sw <= printed.vw, `print ${route}: overflow ${printed.sw} > ${printed.vw}`);
						assert.ok(printed.pcs >= 1, `print ${route}: per-capita lines must remain visible in print`);
						await browser.send("Emulation.setEmulatedMedia", { media: "screen", features: [] });

						assert.ok(axeBundle, "axe-core bundle must be available in test environment");
						await browser.setViewport(1280, 900);
						await browser.goto(`${srv.origin}${route}`);
						await browser.eval(axeBundle.source);
						for (const theme of ["light", "dark"]) {
							await browser.eval(`document.documentElement.dataset.theme = ${JSON.stringify(theme)}`);
							const contrastRes = await browser.eval(`(() => {
								const parseRgb = (s) => {
									const m = s.match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)(?:,\\s*([\\d.]+))?\\)/);
									return m ? [Number(m[1]), Number(m[2]), Number(m[3]), m[4] !== undefined ? Number(m[4]) : 1] : null;
								};
								const relLum = ([r, g, b]) => {
									const ch = [r, g, b].map((v) => {
										const c = v / 255;
										return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
									});
									return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
								};
								const ratio = (fg, bg) => {
									const l1 = relLum(fg);
									const l2 = relLum(bg);
									return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
								};
								const effBg = (el) => {
									let cur = el;
									while (cur) {
										const bg = parseRgb(getComputedStyle(cur).backgroundColor);
										if (bg && bg[3] > 0.01) return bg;
										cur = cur.parentElement;
									}
									return [255, 255, 255, 1];
								};
								const lows = [];
								for (const el of document.querySelectorAll("[data-per-capita], [data-per-capita-note]")) {
									const r = el.getBoundingClientRect();
									if (r.width === 0 || r.height === 0) continue;
									const fg = parseRgb(getComputedStyle(el).color);
									const bg = effBg(el);
									if (!fg || !bg) continue;
									const cr = ratio(fg, bg);
									if (cr < 7.0) lows.push({ text: el.textContent?.trim().slice(0, 40), cr: Math.round(cr * 100) / 100 });
								}
								return lows;
							})()`);
							assert.deepEqual(
								contrastRes,
								[],
								`${route} (${theme}): per-resident text/note contrast must meet WCAG AAA >= 7:1`,
							);
							const axeRes = await browser.eval(
								`axe.run(document, { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] } })`,
							);
							assert.deepEqual(
								axeRes.violations,
								[],
								`${route} (${theme}): axe violations: ${JSON.stringify(axeRes.violations.map((v) => v.id))}`,
							);
						}
					}
				} finally {
					await browser.close();
					await srv.close();
				}
			},
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 2 L2, L3, L4: below-1-EUR HTML label on Trend & Data, CSV preserves 0 and rounded values, and year without population omits lines across all page kinds", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-per-resident-r2-"));

	try {
		// Part A: sub-euro HTML labels on TrendNode & Data.astro + CSV 0/1 preservation (L2 & L3).
		const apiA = path.join(tmpBase, "api-a");
		await cp(plainFixtureApiRoot, apiA, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		await cp(path.join(pkgRoot, "tests/fixture/manifest.json"), path.join(tmpBase, "manifest.json"));

		// Seed group-1-2 with 0 EUR (2024 actual), 6,000 EUR (2025 plan -> 0.588 -> rounds to 1 in CSV), 5,000 EUR (2026 plan -> 0.485 -> rounds to 0 in CSV).
		// Also seed 2023 whole-budget actual expenses = 0 EUR so Data.astro renders a reported 0 EUR row with a valid population denominator (L2).
		for (const planYear of [2025, 2026]) {
			const taskPath = path.join(apiA, `v1/budget/999990000000/plans/${planYear}/lenses/task.json`);
			const task = JSON.parse(await readFile(taskPath, "utf8"));
			const g = task.nodes.find((n) => n.id === "group-1-2");
			if (g) {
				for (const fig of g.figures) {
					if (fig.fiscal_year === 2024 && fig.role === "actual") {
						fig.expenses = 0;
						fig.income = 0;
						fig.result = 0;
					}
					if (fig.fiscal_year === 2025 && (fig.role === "plan" || fig.role === "previous_plan")) {
						fig.expenses = 6_000;
						fig.income = 0;
						fig.result = -6_000;
					}
					if (fig.fiscal_year === 2026 && fig.role === "plan") {
						fig.expenses = 5_000;
						fig.income = 0;
						fig.result = -5_000;
					}
				}
			}
			const rootNode = task.nodes.find((n) => n.kind === "root");
			if (rootNode) {
				for (const fig of rootNode.figures) {
					if (fig.fiscal_year === 2023) {
						fig.expenses = 0;
					}
				}
			}
			await writeFile(taskPath, JSON.stringify(task, null, 2), "utf8");
		}
		const budgetAPath = path.join(apiA, "v1/budget/999990000000.json");
		const budgetA = JSON.parse(await readFile(budgetAPath, "utf8"));
		const y2023 = budgetA.years.find((y) => y.fiscal_year === 2023);
		if (y2023) y2023.best.totals.expenses = 0;
		await writeFile(budgetAPath, JSON.stringify(budgetA, null, 2), "utf8");
		const plan2025Path = path.join(apiA, "v1/budget/999990000000/plans/2025.json");
		const plan2025 = JSON.parse(await readFile(plan2025Path, "utf8"));
		const t2023 = plan2025.totals.find((x) => x.fiscal_year === 2023);
		if (t2023) t2023.expenses = 0;
		await writeFile(plan2025Path, JSON.stringify(plan2025, null, 2), "utf8");
		await enrichApiDir(apiA);

		const distA = path.join(tmpBase, "dist-a");
		const resA = buildSiteToOutDir(apiA, distA, { BEVOELKERUNG_API_DIR: popFixtureApiRoot }, { allowFailure: true });
		assert.equal(resA.status, 0, `Part A build failed:\n${resA.stdout}\n${resA.stderr}`);

		for (const [locale, route, forbidden, expectedRe] of [
			[
				"de",
				"/verlauf/aufgabe/group-1-2/",
				"nicht ausgewiesen",
				/unter\s+1[\s\u00A0]€\s+je Einwohnerin und Einwohner/i,
			],
			["en", "/en/trend/task/group-1-2/", "not reported", /below\s+€1\s+per resident/i],
		]) {
			const html = await readFile(routeToDistFile(distA, route), "utf8");
			for (const yr of ["2024", "2026"]) {
				const rowMatch = html.match(new RegExp(`<tr\\b[^>]*data-trend-year="${yr}"[^>]*>([\\s\\S]*?)<\\/tr>`, "i"));
				assert.ok(rowMatch, `${route}: missing row for ${yr}`);
				const cellMatch = rowMatch[1].match(/<td\b[^>]*data-trend-per-capita[^>]*>([\s\S]*?)<\/td>/i);
				assert.ok(cellMatch, `${route} (${yr}): missing per-capita cell`);
				const srText = cellMatch[1].match(/<span\b[^>]*class="sr-only"[^>]*>([\s\S]*?)<\/span>/i)?.[1] ?? "";
				assert.equal(srText.toLowerCase().includes(forbidden), false, `${route} (${yr}): must not say "${forbidden}"`);
				assert.match(
					srText,
					expectedRe,
					`${route} (${yr}, ${locale}): expected belowThreshold sr-only, got "${srText}"`,
				);
			}
			// L3: CSV exports 0 for 0 EUR (2024), 1 for 6,000/10,200 (2025), and 0 for 5,000/10,300 (2026).
			const csv = decodeDataCsvHref(html);
			const csvLines = csv.trim().split(/\r?\n/);
			const headerCols = parseCsvLine(csvLines[0]);
			const pcColIdx = headerCols.findIndex((c) => /je Einwohnerin und Einwohner|per resident/i.test(c));
			assert.ok(pcColIdx >= 0, `${route}: CSV missing per-resident column in "${csvLines[0]}"`);
			const csvValFor = (yr) => {
				const line = csvLines.find((l) => l.startsWith(`${yr},`));
				assert.ok(line, `${route}: CSV missing row for ${yr}`);
				return parseCsvLine(line)[pcColIdx];
			};
			assert.equal(csvValFor("2024"), "0", `L3 ${route}: 0 EUR must export "0" in CSV`);
			assert.equal(csvValFor("2025"), "1", `L3 ${route}: 6,000 / 10,200 must export "1" in CSV`);
			assert.equal(csvValFor("2026"), "0", `L3 ${route}: 5,000 / 10,300 must export "0" in CSV`);
		}

		// L2: Data.astro announces belowThreshold (not noPopulationForYear) for reported 2023 = 0 EUR with valid denominator.
		for (const [route, expectedRe, forbiddenRe] of [
			["/daten/", /unter\s+1[\s\u00A0]€\s+je Einwohnerin und Einwohner/i, /keine amtliche Einwohnerzahl/i],
			["/en/data/", /below\s+€1\s+per resident/i, /no official resident count/i],
		]) {
			const html = await readFile(routeToDistFile(distA, route), "utf8");
			const row2023 = html.match(/<tr\b[^>]*data-fiscal-year="2023"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			assert.ok(row2023.length > 0, `L2 ${route}: missing 2023 row in fiscal-years table`);
			assert.match(row2023, expectedRe, `L2 ${route}: 2023 0 EUR row must announce belowThreshold`);
			assert.doesNotMatch(row2023, forbiddenRe, `L2 ${route}: 2023 0 EUR row must NOT say no population`);
		}

		// L3/L5: Start page `/` overview CSV also exports "0" for the reported 2023 = 0 EUR row.
		{
			const homeA = await readFile(routeToDistFile(distA, "/"), "utf8");
			const homeCsv = decodeDataCsvHref(homeA);
			const homeLines = homeCsv.trim().split(/\r?\n/);
			const homePcIdx = parseCsvLine(homeLines[0]).findIndex((c) => /je Einwohnerin und Einwohner/i.test(c));
			assert.ok(homePcIdx >= 0, `L3 /: overview CSV missing per-resident column in "${homeLines[0]}"`);
			const homeRow2023 = homeLines.find((l) => l.startsWith("2023,"));
			assert.equal(parseCsvLine(homeRow2023)[homePcIdx], "0", 'L3 /: 2023 0 EUR must export "0" in overview CSV');
		}

		// Part B (L4): Year without a population figure across ALL page kinds (population only on 2025-12-31,
		// so 2026 has population while 2024 and 2025 have none).
		const apiB = await buildComprehensiveFixture(path.join(tmpBase, "b-src"));
		const popOnly2025 = path.join(tmpBase, "pop-only-2025/api");
		await cp(popFixtureApiRoot, popOnly2025, { recursive: true });
		const popAreaPath = path.join(popOnly2025, "v1/population/999990000000.json");
		const popArea = JSON.parse(await readFile(popAreaPath, "utf8"));
		popArea.figures = popArea.figures.filter((f) => f.reference_date === "2025-12-31");
		await writeFile(popAreaPath, JSON.stringify(popArea, null, 2), "utf8");

		const distB = path.join(tmpBase, "dist-b");
		const resB = buildSiteToOutDir(apiB, distB, { BEVOELKERUNG_API_DIR: popOnly2025 }, { allowFailure: true });
		assert.equal(resB.status, 0, `Part B build failed:\n${resB.stdout}\n${resB.stderr}`);

		for (const noPopRoute of [
			"/2024/",
			"/en/2024/",
			"/2024/aufgabe/area-1/",
			"/2024/amt/",
			"/2024/einheit/produktbudget-11101/",
			"/2024/einnahmen/",
			"/2024/einnahmen/steuern/",
			"/2025/ausgaben/personal/",
			"/2024/investitionen/",
		]) {
			const html = await readFile(routeToDistFile(distB, noPopRoute), "utf8");
			assert.doesNotMatch(
				html,
				/\bdata-per-capita(?!-)/,
				`L4 ${noPopRoute}: year without population must show 0 per-capita lines`,
			);
			assert.doesNotMatch(
				html,
				/\bdata-per-capita-note\b/,
				`L4 ${noPopRoute}: year without population must show 0 notes`,
			);
		}
		// On /verlauf/aufgabe/, only 2026 has population -> exact count = 1, and CSV cell for 2024/2025 is empty "".
		const trendB = await readFile(routeToDistFile(distB, "/verlauf/aufgabe/"), "utf8");
		assert.equal(
			(trendB.match(/\bdata-per-capita(?!-)/g) ?? []).length,
			1,
			"L4 /verlauf/aufgabe/: with population only for 2026, lead must show exactly 1 per-resident span",
		);
		const trendBSource = trendB.match(/<aside\b[^>]*data-trend-source[^>]*>[\s\S]*?<\/aside>/i)?.[0] ?? "";
		const csvB = decodeDataCsvHref(trendBSource);
		const csvBLines = csvB.trim().split(/\r?\n/);
		const pcIdxB = parseCsvLine(csvBLines[0]).findIndex((c) => /je Einwohnerin und Einwohner/i.test(c));
		assert.ok(pcIdxB >= 0, `L3/L4: trend CSV must include per-resident column in "${csvBLines[0]}"`);
		const row2025B = csvBLines.find((l) => l.startsWith("2025,"));
		assert.equal(parseCsvLine(row2025B)[pcIdxB], "", "L3/L4: year without population must export empty CSV cell");
		// L5: Multi-year tables on /verlauf/aufgabe/ and / announce noPopulationForYear for 2024 and 2025,
		// and / overview CSV exports "" for years without population.
		for (const missingYr of ["2024", "2025"]) {
			const trRow = trendB.match(new RegExp(`<tr\\b[^>]*data-trend-year="${missingYr}"[^>]*>([\\s\\S]*?)<\\/tr>`, "i"));
			assert.ok(trRow, `L5 /verlauf/aufgabe/: missing row for ${missingYr}`);
			assert.match(
				trRow[1],
				/keine amtliche Einwohnerzahl vor Jahresbeginn/i,
				`L5 /verlauf/aufgabe/ (${missingYr}): must announce noPopulationForYear`,
			);
		}
		const homeB = await readFile(routeToDistFile(distB, "/"), "utf8");
		const homeDetailsB =
			homeB.match(/<details\b[^>]*data-overview-years-details="total"[^>]*>[\s\S]*?<\/details>/i)?.[0] ?? "";
		assert.match(
			homeDetailsB,
			/keine amtliche Einwohnerzahl vor Jahresbeginn/i,
			"L5 /: overview years table must announce noPopulationForYear for years without prior population",
		);
		const homeCsvB = decodeDataCsvHref(homeB);
		const homeCsvBLines = homeCsvB.trim().split(/\r?\n/);
		const homePcIdxB = parseCsvLine(homeCsvBLines[0]).findIndex((c) => /je Einwohnerin und Einwohner/i.test(c));
		assert.equal(
			parseCsvLine(homeCsvBLines.find((l) => l.startsWith("2025,")))[homePcIdxB],
			"",
			"L5 /: overview CSV must export empty cell for year without population",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
