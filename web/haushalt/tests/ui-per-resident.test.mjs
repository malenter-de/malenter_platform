// Verification tests for hh-ui-per-resident (Decision 9):
// - Req 1: Per-resident amount below every large main amount across all 9 page kinds
//          (start, year, task, department root, unit, topic, kinds of income and
//          expenditure, investments, years page) via one component and one wording.
// - Req 2: Omitted below 1 EUR per resident (one exported constant with its reason),
//          for years without a population figure, and for single rows of a table.
// - Req 3: Switch "gesamt | je Einwohnerin und Einwohner" and ?je=einwohner /
//          ?per=resident removed; old links with the parameter render the page as is;
//          overview year chart shows totals and its folded table keeps a per-resident column.
// - Req 4: Population used and its date (31 December of the year before) stay as defined
//          and are named once on every page that shows per-resident figures.
// - Req 5: Every kind of page has the line, a small amount has none, no switch is left,
//          amounts equal those of the answers, and browser checks pass at 320/375/1280 px
//          in light, dark, forced-colors, WCAG 1.4.12 spacing, and print.

import assert from "node:assert/strict";
import { access, cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import * as routesMod from "../src/i18n/routes.ts";
import * as popMod from "../src/lib/population.ts";
import { loadAxeCoreSource } from "./helpers/axe.mjs";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";
import { enrichApiDir } from "./helpers/row-meta.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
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

/**
 * Prepare a comprehensive fixture copy with:
 * - all budget plans (2025, 2026) and annual accounts (2024, 2025)
 * - expense-kind items on 2025 annual accounts (for /2025/ausgaben/personal/ & /en/2025/expenses/staff/)
 * - a small unit whose amounts are below 1 EUR per resident (5,000 EUR / 10,300 = 0.49 EUR)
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

	await enrichApiDir(apiDir);
	return apiDir;
}

test("Req 1, 2, 3 (unit): MIN_PER_CAPITA_EUR constant with reason, < 1 EUR omission, one component, no switch module or route helper", async () => {
	// Req 2: one exported constant MIN_PER_CAPITA_EUR === 1 with its reason in src/lib/population.ts.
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

	// Below 1 EUR per resident -> null (positive, negative, and zero).
	assert.equal(popMod.computePerCapitaAmount(0, denom, "de", false), null, "0 EUR must be omitted");
	assert.equal(popMod.computePerCapitaAmount(0, denom, "en", true), null, "signed 0 EUR must be omitted");
	assert.equal(popMod.computePerCapitaAmount(5_000, denom, "de", false), null, "0.49 EUR/resident must be omitted");
	assert.equal(popMod.computePerCapitaAmount(10_299, denom, "de", false), null, "0.9999 EUR/resident must be omitted");
	assert.equal(popMod.computePerCapitaAmount(-10_299, denom, "en", true), null, "-0.9999 EUR/resident must be omitted");

	// Exactly 1 EUR per resident and above -> formatted.
	const oneDe = popMod.computePerCapitaAmount(10_300, denom, "de", false);
	assert.ok(oneDe, "exact 1.00 EUR/resident must be shown");
	assert.equal(oneDe.roundedLabel, `1${NBSP}€ je Einwohnerin und Einwohner`);
	const negOneEn = popMod.computePerCapitaAmount(-10_300, denom, "en", true);
	assert.ok(negOneEn, "exact -1.00 EUR/resident must be shown");
	assert.equal(negOneEn.roundedLabel, "\u2212€1 per resident");

	// Req 1: one shared component PerResidentAmount.astro used by both TotalsStrip.astro and Home.astro.
	const perResSrc = await readFile(path.join(pkgRoot, "src/components/PerResidentAmount.astro"), "utf8");
	assert.doesNotMatch(
		perResSrc,
		/from\s+["'][^"']*(?:copy|i18n|format)/,
		"PerResidentAmount.astro must not import copy/i18n/format",
	);
	const totalsStripSrc = await readFile(path.join(pkgRoot, "src/components/TotalsStrip.astro"), "utf8");
	const homeSrc = await readFile(path.join(pkgRoot, "src/views/Home.astro"), "utf8");
	assert.match(totalsStripSrc, /PerResidentAmount\.astro/, "TotalsStrip.astro must use PerResidentAmount.astro");
	assert.match(homeSrc, /PerResidentAmount\.astro/, "Home.astro must use PerResidentAmount.astro");

	// Req 3: OverviewUnitScript.astro and switch route helpers are gone.
	await assert.rejects(
		access(path.join(pkgRoot, "src/components/OverviewUnitScript.astro")),
		"OverviewUnitScript.astro must be deleted",
	);
	assert.equal("overviewPerCapitaQuery" in routesMod, false, "overviewPerCapitaQuery must be removed from routes.ts");
	assert.equal("overviewUnitHref" in routesMod, false, "overviewUnitHref must be removed from routes.ts");
});

test("Req 1–5 (built site): all 9 page kinds carry per-resident lines matching answers, small amounts omit it, no switch anywhere, population named once", async (t) => {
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
		const inv2026 = JSON.parse(
			await readFile(path.join(apiDir, "v1/budget/999990000000/investments/2026.json"), "utf8"),
		);
		const inc2026 = JSON.parse(await readFile(path.join(apiDir, "v1/budget/999990000000/income/2026.json"), "utf8"));
		const acc2025 = JSON.parse(await readFile(path.join(apiDir, "v1/budget/999990000000/accounts/2025.json"), "utf8"));

		const resForYear = (fy) => popJson.figures.find((f) => f.reference_date === `${fy - 1}-12-31`).residents;
		const res2026 = resForYear(2026); // 10,300
		const res2025 = resForYear(2025); // 10,200
		const res2024 = resForYear(2024); // 10,000

		const fy2026Totals = budgetJson.years.find((y) => y.fiscal_year === 2026).best.totals;
		const area1Fig = task2026.nodes
			.find((n) => n.id === "area-1")
			.figures.find((f) => f.fiscal_year === 2026 && f.role === "plan");
		const unit11101Fig = task2026.nodes
			.find((n) => n.unit?.slug === "produktbudget-11101")
			.figures.find((f) => f.fiscal_year === 2026 && f.role === "plan");
		const taxesAmount = inc2026.default.kinds.find((k) => k.slug_en === "taxes").amount_eur;
		const staffActual = acc2025.result.find((r) => r.row === 11).amounts[2];
		const invOut2026 = inv2026.default.figures.investing_out;
		const invBor2026 = inv2026.default.figures.borrowing;

		// 1. Check all 9 page kinds in DE and EN:
		const pageChecks = [
			// (1) Start
			{
				kind: "start",
				de: "/",
				en: "/en/",
				expected: [{ amount: fy2026Totals.expenses, residents: res2026, signed: false }],
			},
			// (2) Year
			{
				kind: "year",
				de: "/2026/",
				en: "/en/2026/",
				expected: [
					{ amount: fy2026Totals.income, residents: res2026, signed: false },
					{ amount: fy2026Totals.expenses, residents: res2026, signed: false },
					{ amount: fy2026Totals.result, residents: res2026, signed: true },
				],
			},
			// (3) Task (area)
			{
				kind: "task",
				de: "/2026/aufgabe/area-1/",
				en: "/en/2026/task/area-1/",
				expected: [{ amount: area1Fig.expenses, residents: res2026, signed: false }],
			},
			// (4) Department root
			{
				kind: "department-root",
				de: "/2026/amt/",
				en: "/en/2026/department/",
				expected: [{ amount: fy2026Totals.expenses, residents: res2026, signed: false }],
			},
			// (5) Unit
			{
				kind: "unit",
				de: "/2026/einheit/produktbudget-11101/",
				en: "/en/2026/unit/produktbudget-11101/",
				expected: [
					{ amount: unit11101Fig.expenses, residents: res2026, signed: false },
					{ amount: unit11101Fig.result, residents: res2026, signed: true },
				],
			},
			// (6) Topic
			{
				kind: "topic",
				de: "/2026/themen/verwaltung/",
				en: "/en/2026/topics/verwaltung/",
				expected: [{ amount: unit11101Fig.expenses, residents: res2026, signed: false }],
			},
			// (7a) Income overview
			{
				kind: "income-overview",
				de: "/2026/einnahmen/",
				en: "/en/2026/income/",
				expected: [{ amount: fy2026Totals.income, residents: res2026, signed: false }],
			},
			// (7b) Kind of income
			{
				kind: "income-kind",
				de: "/2026/einnahmen/steuern/",
				en: "/en/2026/income/taxes/",
				expected: [{ amount: taxesAmount, residents: res2026, signed: false }],
			},
			// (7c) Kind of expenditure
			{
				kind: "expense-kind",
				de: "/2025/ausgaben/personal/",
				en: "/en/2025/expenses/staff/",
				expected: [{ amount: staffActual, residents: res2025, signed: false }],
			},
			// (8) Investments
			{
				kind: "investments",
				de: "/2026/investitionen/",
				en: "/en/2026/investments/",
				expected: [
					{ amount: invOut2026, residents: res2026, signed: false },
					{ amount: invBor2026, residents: res2026, signed: false },
				],
			},
			// (9) Years page
			{
				kind: "years",
				de: "/verlauf/aufgabe/",
				en: "/en/trend/task/",
				expected: [
					{ amount: fy2026Totals.expenses, residents: res2026, signed: false },
					{
						amount: budgetJson.years.find((y) => y.fiscal_year === 2025).accounts.totals.expenses,
						residents: res2025,
						signed: false,
					},
				],
			},
		];

		for (const check of pageChecks) {
			for (const locale of ["de", "en"]) {
				const route = check[locale];
				const html = await readFile(routeToDistFile(distDir, route), "utf8");
				const perCapEls = [...html.matchAll(/data-per-capita\b[^>]*>([^<]+)</g)].map((m) => m[1].trim());
				assert.ok(perCapEls.length >= 1, `${check.kind} (${route}): must render at least one [data-per-capita] line`);

				// Every expected answer-derived per-resident string appears verbatim.
				for (const exp of check.expected) {
					const expectedText = formatExpectedPerCapita(exp.amount, exp.residents, locale, exp.signed);
					assert.ok(
						perCapEls.includes(expectedText),
						`${check.kind} (${route}): expected "${expectedText}" in [${perCapEls.join(" | ")}]`,
					);
				}

				// Req 4: population and date named ONCE on the page.
				const noteCount = [...html.matchAll(/data-per-capita-note\b/g)].length;
				assert.equal(
					noteCount,
					1,
					`${check.kind} (${route}): must carry data-per-capita-note exactly once (got ${noteCount})`,
				);

				// Req 2: single rows of tables never carry data-per-capita.
				const tableMatches = [...html.matchAll(/<table\b([^>]*)>([\s\S]*?)<\/table>/gi)];
				for (const [, attrs, body] of tableMatches) {
					if (/data-trend-years-table|data-fiscal-years-table|overview-years-table/.test(attrs)) continue;
					assert.doesNotMatch(
						body,
						/data-per-capita\b/,
						`${check.kind} (${route}): single rows of detail tables must never carry data-per-capita`,
					);
				}
			}
		}

		// 2. Req 2: Small amount (< 1 EUR/resident) has NO per-resident line and NO attribution note when all figures are below limit.
		for (const route of ["/2026/einheit/produktbudget-11203/", "/en/2026/unit/produktbudget-11203/"]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.doesNotMatch(
				html,
				/data-per-capita\b/,
				`${route}: small unit (< 1 EUR/resident) must show no per-resident line`,
			);
			assert.doesNotMatch(
				html,
				/data-per-capita-note\b/,
				`${route}: small unit with zero per-resident figures must show no per-capita attribution note`,
			);
		}

		// 3. Req 2: On 2024 investments, borrowing is 0 EUR (< 1 EUR/resident) -> borrowing card has NO per-resident line,
		//    while investing_out (1,500,000 / 10,000 = 150 EUR) DOES!
		const inv2024De = await readFile(routeToDistFile(distDir, "/2024/investitionen/"), "utf8");
		const borCard = inv2024De.match(/<div\b[^>]*data-totals-item="borrowing"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
		assert.ok(borCard.length > 0, "/2024/investitionen/: expected borrowing card");
		assert.doesNotMatch(
			borCard,
			/data-per-capita\b/,
			"/2024/investitionen/: 0 EUR borrowing must omit per-resident line",
		);
		assert.ok(
			inv2024De.includes(formatExpectedPerCapita(1_500_000, res2024, "de", false)),
			"/2024/investitionen/: investing_out must show per-resident line",
		);

		// 4. Req 3: No switch left ANYWHERE in the built site, and start page has ONE totals chart + folded table with per-resident column.
		const allHtml = await collectHtmlFiles(distDir);
		for (const rel of allHtml) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			assert.doesNotMatch(html, /data-per-capita-switch/, `${rel}: switch must be removed`);
			assert.doesNotMatch(html, /data-overview-unit-view/, `${rel}: dual overview unit view must be removed`);
			assert.doesNotMatch(html, /\?je=einwohner|\?per=resident/, `${rel}: old query parameter link must be removed`);
		}
		for (const [locale, route, colHeader] of [
			["de", "/", "je Einwohnerin und Einwohner"],
			["en", "/en/", "per resident"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const yearCharts = [...html.matchAll(/<figure\b[^>]*data-years-chart\b/g)];
			assert.equal(yearCharts.length, 1, `${route}: start page must have exactly ONE year chart (totals)`);
			const foldMatch = html.match(/<details\b[^>]*data-overview-years-details[^>]*>([\s\S]*?)<\/details>/i);
			assert.ok(foldMatch, `${route}: start page must keep folded years table`);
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

		// 5. Docs rule 7 updated with (Kyell, 2026-12-24), switch removed, unit pages included.
		const portalDoc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
		const rule7 = (portalDoc.split("\n7. ")[1]?.split("\n8. ")[0] ?? "").replace(/\s+/g, " ");
		assert.match(rule7, /2026-12-24/, "rule 7 must note (Kyell, 2026-12-24)");
		assert.doesNotMatch(rule7, /\?je=einwohner|\?per=resident/, "rule 7 must remove old switch query parameters");
		assert.doesNotMatch(rule7, /never on unit pages/i, "rule 7 must remove old unit-page exclusion");

		// 6. Browser checks (Chromium CDP): old query links, open years table at 320/375 px (Review 1 F1),
		//    WCAG 1.4.12 text spacing, forced-colors, print, and axe-core in light/dark (Review 1 F3).
		await t.test(
			"Browser checks (Chromium CDP): old links, open years table, 320/375/1280, WCAG 1.4.12, forced-colors, print, axe",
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
						assert.ok(state.perCap >= 6, `${oldPath}: must show per-resident lines on cards`);
						assert.ok(state.sw <= state.vw, `${oldPath}: zero horizontal overflow`);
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

					// Inspect key changed page kinds at 320, 375 and 1280 px in light + dark, WCAG 1.4.12 spacing,
					// forced-colors, print, and axe-core.
					const visualRoutes = [
						"/",
						"/2026/einheit/produktbudget-11101/",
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

test("Review 1 findings 2, 4, 6, 7: below-1-EUR table sr-only label, supplemented trend strip, unified trend labels, and start-page column header", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-per-resident-r1-"));

	try {
		const apiDir = path.join(tmpBase, "api");
		await cp(plainFixtureApiRoot, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		await cp(path.join(pkgRoot, "tests/fixture/manifest.json"), path.join(tmpBase, "manifest.json"));

		// Seed group-1-2 with 0 EUR in 2024 (actual) and 5,000 EUR in 2026 (plan), both reported but < 1 EUR/resident.
		for (const planYear of [2025, 2026]) {
			const taskPath = path.join(apiDir, `v1/budget/999990000000/plans/${planYear}/lenses/task.json`);
			const task = JSON.parse(await readFile(taskPath, "utf8"));
			const g = task.nodes.find((n) => n.id === "group-1-2");
			if (g) {
				for (const fig of g.figures) {
					if (fig.fiscal_year === 2024 && fig.role === "actual") {
						fig.expenses = 0;
						fig.income = 0;
						fig.result = 0;
					}
					if (fig.fiscal_year === 2026 && fig.role === "plan") {
						fig.expenses = 5_000;
						fig.income = 0;
						fig.result = -5_000;
					}
				}
			}
			await writeFile(taskPath, JSON.stringify(task, null, 2), "utf8");
		}
		await enrichApiDir(apiDir);

		const distDir = path.join(tmpBase, "dist");
		const res = buildSiteToOutDir(apiDir, distDir, { BEVOELKERUNG_API_DIR: popFixtureApiRoot }, { allowFailure: true });
		assert.equal(res.status, 0, `review-1 fixture build failed:\n${res.stdout}\n${res.stderr}`);

		// Finding 2: reported amounts below 1 EUR/resident (0 EUR and 5,000 EUR) must NOT be announced
		// as "nicht ausgewiesen" / "not reported" in TrendNode table cells; they must carry the below-1-EUR label.
		for (const [locale, route, forbidden, expectedRe] of [
			[
				"de",
				"/verlauf/aufgabe/group-1-2/",
				"nicht ausgewiesen",
				/unter\s+1[\s\u00A0]€\s+je Einwohnerin und Einwohner/i,
			],
			["en", "/en/trend/task/group-1-2/", "not reported", /below\s+€1\s+per resident/i],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			for (const yr of ["2024", "2026"]) {
				const rowMatch = html.match(new RegExp(`<tr\\b[^>]*data-trend-year="${yr}"[^>]*>([\\s\\S]*?)<\\/tr>`, "i"));
				assert.ok(rowMatch, `${route}: missing row for ${yr}`);
				const cellMatch = rowMatch[1].match(/<td\b[^>]*data-trend-per-capita[^>]*>([\s\S]*?)<\/td>/i);
				assert.ok(cellMatch, `${route} (${yr}): missing per-capita cell`);
				const srText = cellMatch[1].match(/<span\b[^>]*class="sr-only"[^>]*>([\s\S]*?)<\/span>/i)?.[1] ?? "";
				assert.equal(
					srText.toLowerCase().includes(forbidden),
					false,
					`Review 1 F2 ${route} (${yr}, ${locale}): reported sub-euro cell must not announce "${forbidden}" (got "${srText}")`,
				);
				assert.match(
					srText,
					expectedRe,
					`Review 1 F2 ${route} (${yr}, ${locale}): expected below-1-EUR sr-only text, got "${srText}"`,
				);
			}
		}

		// Finding 4 & 6: TrendNode strip marks supplemented 2026 plan figure with supplement tag + original amount,
		// and uses the same "Label · {year}, {basis}" label style as all other TotalsStrips.
		for (const [locale, route, expectedTag, expectedOrig, expectedActualLbl, expectedPlanLbl] of [
			[
				"de",
				"/verlauf/aufgabe/",
				"inkl. 1. Nachtrag",
				"ursprünglich 20.400.000",
				"Ausgaben · 2024, tatsächlich",
				"Ausgaben · 2026, geplant",
			],
			[
				"en",
				"/en/trend/task/",
				"incl. 1st supplement",
				"originally €20,400,000",
				"Expenses · 2024, actual",
				"Expenses · 2026, planned",
			],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const stripMatch = html.match(/<dl\b[^>]*data-totals-strip[^>]*>([\s\S]*?)<\/dl>/i);
			assert.ok(stripMatch, `${route}: missing TotalsStrip`);
			const stripHtml = stripMatch[1];
			assert.ok(
				stripHtml.includes(expectedActualLbl),
				`Review 1 F6 ${route} (${locale}): expected unified actual label "${expectedActualLbl}"`,
			);
			assert.ok(
				stripHtml.includes(expectedPlanLbl),
				`Review 1 F6 ${route} (${locale}): expected unified plan label "${expectedPlanLbl}"`,
			);
			assert.match(stripHtml, /data-supplement-tag/, `Review 1 F4 ${route}: plan card must carry data-supplement-tag`);
			assert.ok(stripHtml.includes(expectedTag), `Review 1 F4 ${route}: plan card must show "${expectedTag}"`);
			assert.match(
				stripHtml,
				/data-supplement-original/,
				`Review 1 F4 ${route}: plan card must carry data-supplement-original`,
			);
			assert.ok(stripHtml.includes(expectedOrig), `Review 1 F4 ${route}: plan card must show "${expectedOrig}"`);
		}

		// Finding 7: start-page folded years table per-resident column header states which figure it divides.
		for (const [route, expectedHeaderRe] of [
			["/", /je Einwohnerin und Einwohner\s*\(Ist,\s*sonst\s*Plan\)/i],
			["/en/", /per resident\s*\(actual,\s*else\s*plan\)/i],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const thead =
				html.match(
					/<details\b[^>]*data-overview-years-details="total"[^>]*>[\s\S]*?<thead[^>]*>([\s\S]*?)<\/thead>/i,
				)?.[1] ?? "";
			assert.match(
				thead,
				expectedHeaderRe,
				`Review 1 F7 ${route}: start-page per-resident column header must clarify which figure is divided`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
