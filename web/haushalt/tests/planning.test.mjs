// Comprehensive verification tests for hh-web-planning:
// - Req 1 + Review-B: planning years (status "planning") in overview chart, trend chart & table,
//   and year menu (plain text under "Finanzplanung, nicht beschlossen" / "Financial planning, not adopted");
//   drawn as dashed outlines (.is-planning), legend "Finanzplanung (gestrichelt)", never as a plan,
//   plain text when no page is built, one sentence explaining financial planning with glossary link.
// - Req 2 + Layout Fit + Review-B: investments and loans on year root pages after "Was steckt dahinter?",
//   dedicated address /{year}/investitionen/ (/en/{year}/investments/) linked from the bridge
//   "Von den Einnahmen zum Ergebnis", lower levels show one line with link (not full section),
//   small chart (--hh-income / --hh-whole only, no new hue) + exact table in closed <details> + CSV,
//   absent figures shown as "nicht ausgewiesen" / "not reported", result-vs-financial-plan sentence
//   with glossary link, never mixed into the ring of running expenses.
// - Req 3 + Layout Fit: Over the years of the root (/verlauf/aufgabe/, /en/trend/task/) gains a
//   small investments & loans chart + closed <details> exact table (investing balance, borrowing,
//   payments in/out, repayment per year) + CSV download.
// - Req 4 (Exactness): every amount read verbatim from the answers; never summed across nodes.
// - Method page & concept doc: plain-language method updates in DE & EN (no longer lists investments
//   and loans as missing, explains investments/loans and planning years without jargon/field names),
//   and docs/ideas/haushalt-portal.md updated in the same commit.
// - Layout & a11y: zero horizontal overflow at 375 px (live Chromium when installed), unique links/landmarks.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { investmentsAlternates, investmentsRoute } from "../src/i18n/routes.ts";
import {
	canonicalInvestmentsView,
	getNavigableYears,
	getPlanningYears,
	hasDistinctInvestmentsPlan,
	resolvePageBasisForHref,
} from "../src/lib/budget.ts";
import { getColumnFinancial, resolveRootFinancial } from "../src/lib/investments.ts";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const popFixtureApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");

function runAstroBuild(apiDir, outDir, popApiDir) {
	const env = { ...process.env, ASTRO_TELEMETRY_DISABLED: "1", HAUSHALT_API_DIR: apiDir };
	if (popApiDir === undefined) delete env.BEVOELKERUNG_API_DIR;
	else env.BEVOELKERUNG_API_DIR = popApiDir;
	const res = spawnSync(astroBin, ["build", "--outDir", outDir], {
		cwd: pkgRoot,
		env,
		encoding: "utf8",
	});
	assert.equal(res.status, 0, `astro build failed:\n${res.stdout}\n${res.stderr}`);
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
		.replaceAll("&nbsp;", " ")
		.replaceAll("\u00a0", " ")
		.replace(/\s+/g, " ")
		.trim();
}

function extractBalancedSection(html, attrName) {
	const startRe = new RegExp(`<section\\b[^>]*\\b${attrName}\\b[^>]*>`, "i");
	const m = startRe.exec(html);
	if (!m) return "";
	let depth = 1;
	const tagRe = /<(\/?)section\b[^>]*>/gi;
	tagRe.lastIndex = m.index + m[0].length;
	for (;;) {
		const next = tagRe.exec(html);
		if (!next) return html.slice(m.index + m[0].length);
		depth += next[1] === "/" ? -1 : 1;
		if (depth === 0) {
			return html.slice(m.index + m[0].length, next.index);
		}
	}
}

/**
 * Create a fixture based on fixture-accounts enriched with:
 * - Three planning years (2027, 2028, 2029) with result falling to -6,100,000 in 2029
 * - Full `financial` and `financial_kinds` on root, area-1, area-2, group-1-1 in plans 2026 & 2025
 * - Deliberately distinct root vs child financial figures (to prove Req 4: no portal-side summing)
 * - Partial null fields on area-2 (`borrowing: null`, `repayment: null`) to test "nicht ausgewiesen"
 * - Accounts-only 2025 with `accounts.financial` present, plus a variant where `accounts.financial` is null
 */
async function createPlanningFixture(apiDir, opts = { accounts2025FinancialNull: false }) {
	await cp(accountsApiRoot, apiDir, { recursive: true });
	const ars = "999990000000";
	const budgetPath = path.join(apiDir, `v1/budget/${ars}.json`);
	const plan2026Path = path.join(apiDir, `v1/budget/${ars}/plans/2026.json`);
	const task2026Path = path.join(apiDir, `v1/budget/${ars}/plans/2026/lenses/task.json`);
	const dept2026Path = path.join(apiDir, `v1/budget/${ars}/plans/2026/lenses/department.json`);
	const task2025Path = path.join(apiDir, `v1/budget/${ars}/plans/2025/lenses/task.json`);
	const acc2024Path = path.join(apiDir, `v1/budget/${ars}/accounts/2024.json`);

	const budget = JSON.parse(await readFile(budgetPath, "utf8"));
	const plan2026 = JSON.parse(await readFile(plan2026Path, "utf8"));
	const task2026 = JSON.parse(await readFile(task2026Path, "utf8"));
	const dept2026 = JSON.parse(await readFile(dept2026Path, "utf8"));
	const task2025 = JSON.parse(await readFile(task2025Path, "utf8"));
	const acc2024 = JSON.parse(await readFile(acc2024Path, "utf8"));

	if (opts.accounts2025FinancialNull) {
		const y2025 = budget.years.find((y) => y.fiscal_year === 2025);
		if (y2025?.accounts) {
			y2025.accounts.financial = null;
		}
	}

	// Add planning years 2028 and 2029 (falling result down to -6,100,000) to plan 2026 and Budget.years.
	const extraPlanningCols = [
		{ column: 5, kind: "plan", role: "planning", fiscal_year: 2028 },
		{ column: 6, kind: "plan", role: "planning", fiscal_year: 2029 },
	];
	const extraPlanningTotals = [
		{ fiscal_year: 2028, role: "planning", income: 20_100_000, expenses: 23_800_000, result: -3_700_000 },
		{ fiscal_year: 2029, role: "planning", income: 19_900_000, expenses: 26_000_000, result: -6_100_000 },
	];
	plan2026.columns.push(...extraPlanningCols);
	plan2026.totals.push(...extraPlanningTotals);

	const p2026Summary = budget.plans.find((p) => p.plan_year === 2026);
	p2026Summary.totals.push(...extraPlanningTotals);
	for (const tot of extraPlanningTotals) {
		budget.years.push({
			fiscal_year: tot.fiscal_year,
			status: "planning",
			best: { plan_year: 2026, role: "planning", totals: tot },
			planned: null,
			accounts: null,
		});
	}

	// Root financial figures in plan 2026 (2024 actual, 2025 previous_plan, 2026 plan, 2027..2029 planning).
	// Intentionally NOT equal to the sum of area-1 + area-2 so any portal-side summing is caught immediately!
	const rootFin2026 = [
		{
			fiscal_year: 2024,
			role: "actual",
			operating_in: 18_800_000,
			operating_out: 17_100_000,
			operating: 1_700_000,
			investing_in: 410_000,
			investing_out: 1_510_000,
			investing: -1_100_000,
			balance: 600_000,
			borrowing: 0,
			repayment: 240_000,
		},
		{
			fiscal_year: 2025,
			role: "previous_plan",
			operating_in: 19_100_000,
			operating_out: 18_400_000,
			operating: 700_000,
			investing_in: 520_000,
			investing_out: 2_320_000,
			investing: -1_800_000,
			balance: -1_100_000,
			borrowing: 900_000,
			repayment: 260_000,
		},
		{
			fiscal_year: 2026,
			role: "plan",
			operating_in: 20_400_000,
			operating_out: 19_900_000,
			operating: 500_000,
			investing_in: 615_432,
			investing_out: 3_421_987,
			investing: -2_806_555,
			balance: -2_306_555,
			borrowing: 1_750_000,
			repayment: 312_500,
		},
		{
			fiscal_year: 2027,
			role: "planning",
			operating_in: 20_800_000,
			operating_out: 20_700_000,
			operating: 100_000,
			investing_in: 400_000,
			investing_out: 2_900_000,
			investing: -2_500_000,
			balance: -2_400_000,
			borrowing: 2_100_000,
			repayment: 340_000,
		},
		{
			fiscal_year: 2028,
			role: "planning",
			operating_in: 20_000_000,
			operating_out: 23_700_000,
			operating: -3_700_000,
			investing_in: 350_000,
			investing_out: 1_950_000,
			investing: -1_600_000,
			balance: -5_300_000,
			borrowing: 1_400_000,
			repayment: 380_000,
		},
		{
			fiscal_year: 2029,
			role: "planning",
			operating_in: 19_800_000,
			operating_out: 25_900_000,
			operating: -6_100_000,
			investing_in: 250_000,
			investing_out: 1_250_000,
			investing: -1_000_000,
			balance: -7_100_000,
			borrowing: 800_000,
			repayment: 410_000,
		},
	];
	const rootFinKinds2026 = [
		{
			row: 18,
			label: "Einzahlungen aus Investitionszuwendungen",
			sign: 1,
			feeds: 26,
			amounts: [410_000, 520_000, 615_432, 400_000, 350_000, 250_000],
		},
		{
			row: 29,
			label: "Auszahlungen für Baumaßnahmen",
			sign: -1,
			feeds: 34,
			amounts: [1_510_000, 2_320_000, 3_421_987, 2_900_000, 1_950_000, 1_250_000],
		},
		{
			row: 37,
			label: "Aufnahme von Krediten für Investitionen",
			sign: 1,
			feeds: 43,
			amounts: [0, 900_000, 1_750_000, 2_100_000, 1_400_000, 800_000],
		},
		{
			row: 40,
			label: "Tilgung von Krediten für Investitionen",
			sign: -1,
			feeds: 43,
			amounts: [240_000, 260_000, 312_500, 340_000, 380_000, 410_000],
		},
	];

	// Area-1 has full financial figures; Area-2 has null borrowing/repayment; sum of areas != root!
	const area1Fin2026 = rootFin2026.map((f) => ({
		...f,
		investing_in: f.fiscal_year === 2026 ? 123_456 : 100_000,
		investing_out: f.fiscal_year === 2026 ? 789_012 : 400_000,
		investing: f.fiscal_year === 2026 ? -665_556 : -300_000,
		borrowing: f.fiscal_year === 2026 ? 200_000 : 0,
		repayment: f.fiscal_year === 2026 ? 50_000 : 10_000,
	}));
	const area2Fin2026 = rootFin2026.map((f) => ({
		...f,
		investing_in: f.fiscal_year === 2026 ? 40_000 : 20_000,
		investing_out: f.fiscal_year === 2026 ? 340_000 : 120_000,
		investing: f.fiscal_year === 2026 ? -300_000 : -100_000,
		borrowing: null,
		repayment: null,
	}));

	for (const tree of [task2026, dept2026]) {
		for (const node of tree.nodes) {
			if (node.id === "root") {
				node.figures.push(...extraPlanningTotals);
				node.financial = rootFin2026;
				node.financial_kinds = rootFinKinds2026;
			} else if (node.id === "area-1") {
				node.figures.push(
					{ fiscal_year: 2028, role: "planning", income: 3_000_000, expenses: 7_500_000, result: -4_500_000 },
					{ fiscal_year: 2029, role: "planning", income: 3_100_000, expenses: 8_200_000, result: -5_100_000 },
				);
				node.financial = area1Fin2026;
			} else if (node.id === "area-2") {
				node.figures.push(
					{ fiscal_year: 2028, role: "planning", income: 1_000_000, expenses: 3_200_000, result: -2_200_000 },
					{ fiscal_year: 2029, role: "planning", income: 1_000_000, expenses: 3_500_000, result: -2_500_000 },
				);
				node.financial = area2Fin2026;
			} else if (node.id === "group-1-1") {
				node.financial = rootFin2026.map((f) => ({
					...f,
					investing_in: f.fiscal_year === 2026 ? 11_111 : 5_000,
					investing_out: f.fiscal_year === 2026 ? 99_999 : 25_000,
					investing: f.fiscal_year === 2026 ? -88_888 : -20_000,
					borrowing: null,
					repayment: null,
				}));
			}
		}
	}

	// Plan 2025 root financial figures (for 2023 actual and 2025 plan).
	const root2025 = task2025.nodes.find((n) => n.id === "root");
	if (root2025) {
		root2025.financial = [
			{
				fiscal_year: 2023,
				role: "actual",
				operating_in: 15_000_000,
				operating_out: 14_500_000,
				operating: 500_000,
				investing_in: 220_000,
				investing_out: 1_020_000,
				investing: -800_000,
				balance: -300_000,
				borrowing: 400_000,
				repayment: 190_000,
			},
			{
				fiscal_year: 2024,
				role: "previous_plan",
				operating_in: 15_500_000,
				operating_out: 15_200_000,
				operating: 300_000,
				investing_in: 300_000,
				investing_out: 1_300_000,
				investing: -1_000_000,
				balance: -700_000,
				borrowing: 600_000,
				repayment: 200_000,
			},
			{
				fiscal_year: 2025,
				role: "plan",
				operating_in: 16_100_000,
				operating_out: 15_900_000,
				operating: 200_000,
				investing_in: 350_000,
				investing_out: 1_850_000,
				investing: -1_500_000,
				balance: -1_300_000,
				borrowing: 700_000,
				repayment: 210_000,
			},
		];
	}

	// Enrich accounts 2024 financial kinds with investing & borrowing rows.
	acc2024.financial.push(
		{
			row: 18,
			label: "Einzahlungen aus Investitionszuwendungen",
			sign: 1,
			feeds: 26,
			amounts: [220_000, 300_000, 400_000, null],
		},
		{
			row: 29,
			label: "Auszahlungen für Baumaßnahmen",
			sign: -1,
			feeds: 34,
			amounts: [1_020_000, 1_300_000, 1_500_000, null],
		},
		{
			row: 37,
			label: "Aufnahme von Krediten für Investitionen",
			sign: 1,
			feeds: 43,
			amounts: [400_000, 600_000, 0, null],
		},
		{
			row: 40,
			label: "Tilgung von Krediten für Investitionen",
			sign: -1,
			feeds: 43,
			amounts: [190_000, 200_000, 250_000, null],
		},
	);

	await Promise.all([
		writeFile(budgetPath, JSON.stringify(budget, null, 2)),
		writeFile(plan2026Path, JSON.stringify(plan2026, null, 2)),
		writeFile(task2026Path, JSON.stringify(task2026, null, 2)),
		writeFile(dept2026Path, JSON.stringify(dept2026, null, 2)),
		writeFile(task2025Path, JSON.stringify(task2025, null, 2)),
		writeFile(acc2024Path, JSON.stringify(acc2024, null, 2)),
	]);
}

test("Unit: planning years, investment route helpers, column resolution, and accounts-only exactness", () => {
	const budget = {
		release: { label: "2026-12-18.1", released_at: "2026-12-18T10:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterdorf" },
		plans: [],
		years: [
			{
				fiscal_year: 2024,
				status: "actual",
				best: {
					plan_year: 2026,
					role: "actual",
					totals: { fiscal_year: 2024, role: "actual", income: 10, expenses: 9, result: 1 },
				},
				planned: {
					plan_year: 2024,
					role: "plan",
					totals: { fiscal_year: 2024, role: "plan", income: 10, expenses: 10, result: 0 },
				},
				accounts: {
					sha256: "a".repeat(64),
					totals: { fiscal_year: 2024, role: "actual", income: 10, expenses: 9, result: 1 },
					updated_plan: { fiscal_year: 2024, role: "plan", income: 10, expenses: 10, result: 0 },
					financial: {
						fiscal_year: 2024,
						role: "actual",
						operating_in: 10,
						operating_out: 9,
						operating: 1,
						investing_in: 400_000,
						investing_out: 1_500_000,
						investing: -1_100_000,
						balance: -1_099_999,
						borrowing: 0,
						repayment: 250_000,
					},
				},
			},
			{
				fiscal_year: 2025,
				status: "actual",
				best: {
					plan_year: 2025,
					role: "plan",
					totals: { fiscal_year: 2025, role: "plan", income: 12, expenses: 11, result: 1 },
				},
				planned: {
					plan_year: 2025,
					role: "plan",
					totals: { fiscal_year: 2025, role: "plan", income: 12, expenses: 11, result: 1 },
				},
				accounts: {
					sha256: "b".repeat(64),
					totals: { fiscal_year: 2025, role: "actual", income: 12, expenses: 11, result: 1 },
					updated_plan: { fiscal_year: 2025, role: "plan", income: 12, expenses: 11, result: 1 },
					financial: null,
				},
			},
			{
				fiscal_year: 2026,
				status: "plan",
				best: {
					plan_year: 2026,
					role: "plan",
					totals: { fiscal_year: 2026, role: "plan", income: 13, expenses: 14, result: -1 },
				},
				planned: {
					plan_year: 2026,
					role: "plan",
					totals: { fiscal_year: 2026, role: "plan", income: 13, expenses: 14, result: -1 },
				},
				accounts: null,
			},
			{
				fiscal_year: 2029,
				status: "planning",
				best: {
					plan_year: 2026,
					role: "planning",
					totals: { fiscal_year: 2029, role: "planning", income: 13, expenses: 19, result: -6 },
				},
				planned: null,
				accounts: null,
			},
			{
				fiscal_year: 2027,
				status: "planning",
				best: {
					plan_year: 2026,
					role: "planning",
					totals: { fiscal_year: 2027, role: "planning", income: 13, expenses: 16, result: -3 },
				},
				planned: null,
				accounts: null,
			},
		],
	};

	// getNavigableYears stays actual/plan only; getPlanningYears returns planning oldest-first.
	assert.deepEqual(
		getNavigableYears(budget).map((y) => y.fiscal_year),
		[2026, 2025, 2024],
	);
	assert.deepEqual(
		getPlanningYears(budget).map((y) => y.fiscal_year),
		[2027, 2029],
	);

	// Route builders.
	assert.equal(investmentsRoute("de", 2026), "/2026/investitionen/");
	assert.equal(investmentsRoute("de", 2026, "plan"), "/2026/plan/investitionen/");
	assert.equal(investmentsRoute("en", 2026), "/en/2026/investments/");
	assert.equal(investmentsRoute("en", 2026, "plan"), "/en/2026/plan/investments/");
	assert.deepEqual(investmentsAlternates(2024, "default"), {
		de: "/2024/investitionen/",
		en: "/en/2024/investments/",
	});

	// Distinct plan check & basis resolution.
	const [y2024, y2025, y2026] = budget.years;
	assert.equal(hasDistinctInvestmentsPlan(y2024), true);
	assert.equal(hasDistinctInvestmentsPlan(y2025), true);
	assert.equal(hasDistinctInvestmentsPlan(y2026), false);
	assert.equal(canonicalInvestmentsView(y2026, "plan"), "default");
	assert.equal(canonicalInvestmentsView(y2024, "plan"), "plan");
	assert.equal(resolvePageBasisForHref(y2024, "/2024/investitionen/", "de"), "actual");
	assert.equal(resolvePageBasisForHref(y2024, "/2024/plan/investitionen/", "de"), "plan");
	assert.equal(resolvePageBasisForHref(y2026, "/en/2026/investments/", "en"), "plan");

	// Accounts-only year with null accounts.financial must NEVER pass off planned figures as actual.
	const fakeRoot = {
		id: "root",
		parent: null,
		kind: "root",
		label: "Gesamthaushalt",
		code: null,
		unit: null,
		figures: [],
		financial: [
			{
				fiscal_year: 2025,
				role: "plan",
				operating_in: 1,
				operating_out: 1,
				operating: 0,
				investing_in: 999,
				investing_out: 888,
				investing: 111,
				balance: 111,
				borrowing: 777,
				repayment: 666,
			},
		],
	};
	assert.equal(getColumnFinancial(fakeRoot.financial, { fiscalYear: 2025, role: "plan" })?.investing_in, 999);
	const resAccountsHeldBack = resolveRootFinancial(y2025, "default", fakeRoot, { fiscalYear: 2025, role: "plan" });
	assert.equal(
		resAccountsHeldBack.figures,
		null,
		"accounts-only year with null accounts.financial must not pass planned as actual",
	);
	assert.equal(resAccountsHeldBack.sourceKind, "accounts-held-back");
	const resPlanView = resolveRootFinancial(y2025, "plan", fakeRoot, { fiscalYear: 2025, role: "plan" });
	assert.equal(resPlanView.figures?.investing_in, 999);
	assert.equal(resPlanView.isActual, false);
});

test("Requirements 1–4, Layout Fit, Review-B, Method & Concept Doc on enriched planning fixture", async (t) => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-planning-"));
	const apiDir = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");

	try {
		await createPlanningFixture(apiDir);
		runAstroBuild(apiDir, distDir, popFixtureApiRoot);

		// --- Req 1 + Review-B: Overview (/ and /en/) ---
		for (const [locale, route] of [
			["de", "/"],
			["en", "/en/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const tCopy = locale === "de" ? de : en;

			// Year chart shows navigable years AND planning years 2027..2029 after plan years.
			const figHtml = html.match(/<figure\b[^>]*data-years-chart[^>]*>([\s\S]*?)<\/figure>/i)?.[1] ?? "";
			assert.ok(figHtml.length > 0, `${route}: missing overview years chart`);
			const slotYears = [...figHtml.matchAll(/data-year-slot="(\d{4})"/g)].map((m) => Number(m[1]));
			assert.deepEqual(
				slotYears,
				[2023, 2024, 2025, 2026, 2027, 2028, 2029],
				`${route}: overview chart must include planning years 2027..2029 after plan years`,
			);

			// Planning years drawn as .is-planning (dashed), NEVER .is-plan, and have NO <a> link.
			for (const py of [2027, 2028, 2029]) {
				const slotMatch = figHtml.match(new RegExp(`<g\\b[^>]*data-year-slot="${py}"[^>]*>([\\s\\S]*?)<\\/g>`, "i"));
				assert.ok(slotMatch, `${route}: missing chart slot for planning year ${py}`);
				assert.match(slotMatch[1], /year-bar is-planning/, `${route}: planning year ${py} must use .is-planning`);
				assert.doesNotMatch(
					slotMatch[1],
					/year-bar is-plan\b/,
					`${route}: planning year ${py} must never use .is-plan`,
				);
				assert.doesNotMatch(slotMatch[1], /<a\b/, `${route}: planning year ${py} must have no link`);
				const titleText = slotMatch[1].match(/<title>([^<]+)<\/title>/i)?.[1] ?? "";
				const expectedPlanningLabel =
					locale === "de" ? "Finanzplanung – noch nicht beschlossen" : "financial planning – not yet adopted";
				assert.ok(
					titleText.toLowerCase().includes(expectedPlanningLabel.toLowerCase()),
					`${route}: planning year ${py} title "${titleText}" must label as "${expectedPlanningLabel}"`,
				);
			}

			// Legend carries exact planning texture text from catalogue.
			const legendHtml =
				figHtml.match(/<span\b[^>]*data-years-legend[^>]*>([\s\S]*?)<\/span>\s*<\/figcaption>/i)?.[1] ?? "";
			assert.ok(
				legendHtml.includes(tCopy.chartTextures.planning),
				`${route}: chart legend must contain "${tCopy.chartTextures.planning}"`,
			);
			assert.match(legendHtml, /leg-swatch is-planning/, `${route}: chart legend must include .is-planning swatch`);

			// One sentence explaining financial planning with glossary link (#finanzplanung).
			const planningNote = html.match(/<p\b[^>]*data-planning-note[^>]*>([\s\S]*?)<\/p>/i);
			assert.ok(planningNote, `${route}: overview must explain financial planning in one sentence`);
			const expectedGlossaryHref = locale === "de" ? "/glossar/#finanzplanung" : "/en/glossary/#finanzplanung";
			assert.ok(
				planningNote[1].includes(`href="${expectedGlossaryHref}"`),
				`${route}: planning note must link to ${expectedGlossaryHref}`,
			);

			// Review-B: year menu lists planning years as plain text (no <a>) under separator.
			const yearMenu = html.match(/<div\b[^>]*data-year-menu[^>]*>([\s\S]*?)<\/div>\s*<\/details>/i)?.[1] ?? "";
			const planningGroup = yearMenu.match(/<div\b[^>]*data-year-planning-group[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.ok(planningGroup.length > 0, `${route}: year menu must contain planning years group`);
			const expectedSep = locale === "de" ? "Finanzplanung, nicht beschlossen" : "Financial planning, not adopted";
			assert.ok(
				planningGroup.includes(expectedSep),
				`${route}: year menu planning separator must read "${expectedSep}"`,
			);
			assert.doesNotMatch(planningGroup, /<a\b/i, `${route}: planning years in year menu must have no links`);
			for (const py of [2027, 2028, 2029]) {
				assert.ok(planningGroup.includes(String(py)), `${route}: year menu must list planning year ${py}`);
			}
		}

		// --- Req 2 + Layout Fit + Review-B + Req 4: Year root page, lower levels, and dedicated investments page ---
		for (const [locale, yearRoot, area1Route, area2Route, inv2026Route, inv2024Route, inv2026PlanRoute] of [
			[
				"de",
				"/2026/",
				"/2026/aufgabe/area-1/",
				"/2026/aufgabe/area-2/",
				"/2026/investitionen/",
				"/2024/investitionen/",
				"/2026/plan/investitionen/",
			],
			[
				"en",
				"/en/2026/",
				"/en/2026/task/area-1/",
				"/en/2026/task/area-2/",
				"/en/2026/investments/",
				"/en/2024/investments/",
				"/en/2026/plan/investments/",
			],
		]) {
			const html2026 = await readFile(routeToDistFile(distDir, yearRoot), "utf8");

			// Section order: Explain < Investments < Source; never inside ring/picture section.
			const idxPicture = html2026.indexOf("data-picture-section");
			const idxExplain = html2026.indexOf("data-explain-section");
			const idxInvestments = html2026.indexOf("data-investments-section");
			const idxSource = html2026.indexOf("data-source-section");
			assert.ok(idxExplain > idxPicture, `${yearRoot}: Explain follows picture`);
			assert.ok(idxInvestments > idxExplain, `${yearRoot}: Investments section must stand AFTER Explain`);
			assert.ok(idxSource > idxInvestments, `${yearRoot}: Source must follow Investments section`);

			// Bridge links to /{year}/investitionen/ (/en/{year}/investments/).
			const explainSlice = html2026.slice(idxExplain, idxInvestments);
			assert.ok(
				explainSlice.includes(`href="${inv2026Route}"`),
				`${yearRoot}: bridge in Explain must link to ${inv2026Route}`,
			);

			// Investments section contains chart, closed <details> exact table with all 5 figures, glossary link, and page link.
			const invSlice = html2026.slice(idxInvestments, idxSource);
			assert.match(invSlice, /data-investments-chart/, `${yearRoot}: must render investments chart`);
			assert.match(
				invSlice,
				/<details\b(?![^>]*\bopen\b)[^>]*data-investments-table-details/i,
				`${yearRoot}: exact table must sit in a closed <details>`,
			);
			const expectedFinanzplanGlossary = locale === "de" ? "/glossar/#finanzplan" : "/en/glossary/#finanzplan";
			assert.ok(
				invSlice.includes(`href="${expectedFinanzplanGlossary}"`),
				`${yearRoot}: must link to finanzplan glossary term`,
			);
			assert.ok(
				invSlice.includes(`href="${inv2026Route}"`),
				`${yearRoot}: section must link to dedicated page ${inv2026Route}`,
			);

			// Exactness (Req 4): 2026 root exact amounts (615,432; 3,421,987; -2,806,555; 1,750,000; 312,500) must appear verbatim!
			const plainInv = stripTags(invSlice);
			for (const numDeEn of [
				locale === "de" ? "615.432 €" : "€615,432",
				locale === "de" ? "3.421.987 €" : "€3,421,987",
				locale === "de" ? "−2.806.555 €" : "−€2,806,555",
				locale === "de" ? "1.750.000 €" : "€1,750,000",
				locale === "de" ? "312.500 €" : "€312,500",
			]) {
				assert.ok(plainInv.includes(numDeEn), `${yearRoot}: missing exact investment figure "${numDeEn}"`);
			}

			// Lower levels show ONE compact line with link, NOT the full section!
			const htmlArea1 = await readFile(routeToDistFile(distDir, area1Route), "utf8");
			assert.doesNotMatch(
				htmlArea1,
				/data-investments-section/,
				`${area1Route}: lower level must not show full investments section`,
			);
			assert.match(htmlArea1, /data-investments-line/, `${area1Route}: lower level must show compact investments line`);
			assert.ok(
				htmlArea1.indexOf("data-investments-line") > htmlArea1.indexOf("data-explain-section"),
				`${area1Route}: investments line must stand after Explain`,
			);
			assert.ok(
				htmlArea1.includes(`href="${inv2026Route}"`),
				`${area1Route}: investments line must link to ${inv2026Route}`,
			);
			const plainArea1 = stripTags(htmlArea1);
			assert.ok(
				plainArea1.includes(locale === "de" ? "789.012 €" : "€789,012"),
				`${area1Route}: lower level must show its own exact investing_out`,
			);

			// Area-2 has null borrowing/repayment -> must show "nicht ausgewiesen" / "not reported", never "0 €" for them.
			const htmlArea2 = await readFile(routeToDistFile(distDir, area2Route), "utf8");
			const area2Line = htmlArea2.match(/<[^>]*data-investments-line[^>]*>([\s\S]*?)<\/(?:p|div|section)>/i)?.[1] ?? "";
			assert.ok(
				area2Line.includes(locale === "de" ? "nicht ausgewiesen" : "not reported"),
				`${area2Route}: absent borrowing/repayment must say "${locale === "de" ? "nicht ausgewiesen" : "not reported"}"`,
			);

			// Dedicated investments pages (2026 plan & 2024 annual accounts) + redirect on non-distinct /2026/plan/investitionen/.
			const htmlInv2026 = await readFile(routeToDistFile(distDir, inv2026Route), "utf8");
			assert.match(htmlInv2026, /data-investments-page/, `${inv2026Route}: missing investments page marker`);
			assert.match(htmlInv2026, /data-investments-chart/, `${inv2026Route}: missing investments chart`);
			assert.match(
				htmlInv2026,
				/Einzahlungen aus Investitionszuwendungen/,
				`${inv2026Route}: must show financial_kinds details`,
			);
			assert.match(htmlInv2026, /Auszahlungen für Baumaßnahmen/, `${inv2026Route}: must show financial_kinds details`);

			const htmlInv2024 = await readFile(routeToDistFile(distDir, inv2024Route), "utf8");
			const plainInv2024 = stripTags(htmlInv2024);
			// 2024 uses accounts.financial (400,000 / 1,500,000 / -1,100,000 / 0 / 250,000), NOT plan 2026's 410,000!
			assert.ok(
				plainInv2024.includes(locale === "de" ? "1.500.000 €" : "€1,500,000"),
				`${inv2024Route}: 2024 default investments page must read annual accounts financial (1,500,000)`,
			);
			assert.equal(
				plainInv2024.includes(locale === "de" ? "1.510.000 €" : "€1,510,000"),
				false,
				`${inv2024Route}: 2024 default must not show provisional plan figure 1,510,000 when annual accounts exist`,
			);

			// Non-distinct /2026/plan/investitionen/ must redirect to /2026/investitionen/.
			const htmlInv2026Plan = await readFile(routeToDistFile(distDir, inv2026PlanRoute), "utf8");
			assert.match(
				htmlInv2026Plan,
				/http-equiv="refresh"/i,
				`${inv2026PlanRoute}: non-distinct plan investments page must redirect`,
			);
		}

		// --- Req 3 + Layout Fit: Over the years of the root (/verlauf/aufgabe/ & /en/trend/task/) ---
		for (const [locale, trendRoot, trendArea1] of [
			["de", "/verlauf/aufgabe/", "/verlauf/aufgabe/area-1/"],
			["en", "/en/trend/task/", "/en/trend/task/area-1/"],
		]) {
			const htmlTrend = await readFile(routeToDistFile(distDir, trendRoot), "utf8");

			// Main trend chart and table include planning years 2027..2029 after plan years.
			const mainChart = htmlTrend.match(/<figure\b[^>]*data-years-chart[^>]*>([\s\S]*?)<\/figure>/i)?.[1] ?? "";
			const trendSlotYears = [...mainChart.matchAll(/data-year-slot="(\d{4})"/g)].map((m) => Number(m[1]));
			assert.deepEqual(trendSlotYears, [2023, 2024, 2025, 2026, 2027, 2028, 2029]);

			const mainTable = htmlTrend.match(/<table\b[^>]*data-trend-years-table[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "";
			for (const py of [2027, 2028, 2029]) {
				const rowMatch = mainTable.match(
					new RegExp(`<tr\\b[^>]*data-trend-year="${py}"[^>]*>([\\s\\S]*?)<\\/tr>`, "i"),
				);
				assert.ok(rowMatch, `${trendRoot}: main table must include planning row ${py}`);
				assert.doesNotMatch(
					rowMatch[1],
					/<th\b[^>]*>[\s\S]*?<a\b/i,
					`${trendRoot}: planning year ${py} in table must be text, not link`,
				);
				const expectedPlanningTag =
					locale === "de" ? "Finanzplanung – noch nicht beschlossen" : "financial planning – not yet adopted";
				assert.ok(
					stripTags(rowMatch[1]).toLowerCase().includes(expectedPlanningTag.toLowerCase()),
					`${trendRoot}: planning row ${py} must be labelled "${expectedPlanningTag}"`,
				);
			}

			// Root trend page has investments & loans chart + closed <details> exact table + CSV.
			const invTrendSec = extractBalancedSection(htmlTrend, "data-trend-investments-section");
			assert.ok(invTrendSec.length > 0, `${trendRoot}: missing root investments over the years section`);
			assert.match(invTrendSec, /data-investments-years-chart/, `${trendRoot}: missing investments multi-year chart`);
			assert.match(
				invTrendSec,
				/<details\b(?![^>]*\bopen\b)[^>]*data-trend-investments-details/i,
				`${trendRoot}: investments table must sit in a closed <details>`,
			);
			assert.match(invTrendSec, /data-trend-investments-table/, `${trendRoot}: missing investments trend table`);
			const plainTrendInv = stripTags(invTrendSec);
			// Exact 2026 investing balance (-2,806,555) and borrowing (1,750,000), plus 2029 planning borrowing (800,000).
			assert.ok(
				plainTrendInv.includes(locale === "de" ? "−2.806.555 €" : "−€2,806,555"),
				`${trendRoot}: investments trend table must include exact 2026 investing balance`,
			);
			assert.ok(
				plainTrendInv.includes(locale === "de" ? "1.750.000 €" : "€1,750,000"),
				`${trendRoot}: investments trend table must include exact 2026 borrowing`,
			);
			assert.ok(
				plainTrendInv.includes(locale === "de" ? "800.000 €" : "€800,000"),
				`${trendRoot}: investments trend table must include exact 2029 planning borrowing`,
			);

			// Non-root trend page does NOT show the root investments section.
			const htmlArea1Trend = await readFile(routeToDistFile(distDir, trendArea1), "utf8");
			assert.doesNotMatch(
				htmlArea1Trend,
				/data-trend-investments-section/,
				`${trendArea1}: non-root trend page must not show root investments section`,
			);
		}

		// --- Method page (DE & EN): plain language, investments removed from "missing", no field names ---
		for (const [locale, route] of [
			["de", "/methode/"],
			["en", "/en/method/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const missingSec =
				html.match(/<section\b[^>]*data-method-section="missing"[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
			assert.ok(missingSec.length > 0, `${route}: missing "missing" section`);
			assert.equal(
				missingSec.toLowerCase().includes(locale === "de" ? "investitionen und kredite" : "investments and loans"),
				false,
				`${route}: "What is still missing" must no longer list investments and loans`,
			);
			const invMethodSec =
				html.match(/<section\b[^>]*data-method-section="investments-loans"[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
			assert.ok(invMethodSec.length > 0, `${route}: Method page must explain investments and loans in plain language`);
			for (const forbidden of ["FinancialFigures", "financial_kinds", "investing_out", "investing_in", "FiscalYear"]) {
				assert.equal(
					html.includes(forbidden),
					false,
					`${route}: Method page must not contain technical field name "${forbidden}"`,
				);
			}
		}

		// --- Live Chromium 375 px zero-horizontal-overflow check ---
		await t.test("375 px mobile layout has zero horizontal overflow on planning & investments views", async (sub) => {
			const chromeBin = findHeadlessChrome();
			if (!chromeBin) {
				sub.skip("headless Chromium not installed");
				return;
			}
			const server = await startDistServer(distDir);
			const browser = await launchCdpBrowser(chromeBin);
			try {
				const checkRoutes = [
					"/",
					"/2026/",
					"/2024/",
					"/2026/investitionen/",
					"/2024/investitionen/",
					"/verlauf/aufgabe/",
					"/en/2026/investments/",
				];
				await browser.setViewport(375, 812);
				for (const route of checkRoutes) {
					await browser.goto(`${server.origin}${route}`);
					const metrics = await browser.eval(
						"({ sw: document.documentElement.scrollWidth, vw: document.documentElement.clientWidth, sh: document.documentElement.scrollHeight })",
					);
					sub.diagnostic(`375px ${route}: sw=${metrics.sw}/${metrics.vw} sh=${metrics.sh}px`);
					assert.ok(
						metrics.sw <= metrics.vw,
						`${route}: horizontal overflow at 375 px (scrollWidth=${metrics.sw} > clientWidth=${metrics.vw})`,
					);
				}
			} finally {
				await browser.close();
				await server.close();
			}
		});
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Concept doc: docs/ideas/haushalt-portal.md documents planning years, investments & loans pages, and root trend investments", async () => {
	const doc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	assert.match(doc, /\/\{year\}\/investitionen\//);
	assert.match(doc, /Finanzplanung, nicht beschlossen/);
	assert.match(doc, /Finanzplanung \(gestrichelt\)/);
	assert.match(doc, /investitionen/i);
});
