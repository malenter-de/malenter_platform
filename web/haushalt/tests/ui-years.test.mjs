// Tests for hh-ui-years:
// 1. One page "Über die Jahre" at /verlauf/ (/en/trend/) in main navigation with 5 ordered sections
//    (result, debt, taxes & tax rates, levies to district & state, tasks -> /verlauf/aufgabe/…).
// 2. Both /entwicklung/ (/en/development/) and /verlauf/aufgabe/ (/en/trend/task/) redirect with anchors;
//    per-task pages /verlauf/aufgabe/[node]/ stay.
// 3. /statistik/ stays as the data appendix linked from source lines and footer.
// 4. Debt card on / names direction with an earlier year and leads straight to /verlauf/#schulden.
// 5. Breaks marked & explained; two sources never joined; source line at each picture.
// 6. Questions page, assistant briefs, llms.txt, and sitemap lead to /verlauf/ (/en/trend/).
// 7. Small defects closed: 320 px "zusammen" clearance, 560–699 px per-point <title>, 699 px height & 5 year labels,
//    3 breaks in YearsOverviewChart without overlap, valid levies anchor (never #umlagen) & zero redirect links,
//    "in gemeinsamen Jahren" clause gated on source_transition.verified_exact.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { trendAlternates, trendRoute } from "../src/i18n/routes.ts";
import { prepareTrendPage } from "../src/lib/compare.ts";
import { prepareDevelopmentPageModel } from "../src/lib/development.ts";
import { buildCombinedTaxRates, selectNewestDebtPerResident } from "../src/lib/finance-stats.ts";
import { prepareIncomeKindExplorer } from "../src/lib/income.ts";
import * as labelRows from "../src/lib/label-rows.ts";
import * as yearsOverview from "../src/lib/years-overview.ts";

const { buildResultAnswerSentence } = yearsOverview;

import { loadAxeCoreSource } from "./helpers/axe.mjs";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";
import { buildSyntheticFinanceStats } from "./helpers/finance-stats.mjs";
import { buildSyntheticSeries } from "./helpers/series.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const fixtureAccountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const fixtureTaxesApiRoot = path.join(pkgRoot, "tests/fixture-taxes/api");
const popFixtureApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const statsFixtureApiRoot = path.join(pkgRoot, "tests/fixture/finanzstatistik/api");
const statsFixturePath = path.join(statsFixtureApiRoot, "v1/finance-stats/999990000000.json");
const popFixturePath = path.join(popFixtureApiRoot, "v1/population/999990000000.json");

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

async function collectAllHtmlFiles(dir, rel = "") {
	const out = [];
	for (const ent of await readdir(dir, { withFileTypes: true })) {
		const r = rel ? `${rel}/${ent.name}` : ent.name;
		if (ent.isDirectory()) out.push(...(await collectAllHtmlFiles(path.join(dir, ent.name), r)));
		else if (ent.name.endsWith(".html")) out.push(r);
	}
	return out;
}

test("hh-ui-years unit: trendRoute canonical addresses, debt direction/earlier year, and verified_exact clause", async () => {
	// Req 1 & 2: canonical root trend route is /verlauf/ and /en/trend/, while per-task pages stay under /verlauf/aufgabe/[node]/.
	assert.equal(trendRoute("de"), "/verlauf/");
	assert.equal(trendRoute("en"), "/en/trend/");
	assert.equal(trendRoute("de", "root"), "/verlauf/");
	assert.equal(trendRoute("en", "root"), "/en/trend/");
	assert.equal(trendRoute("de", "area-1"), "/verlauf/aufgabe/area-1/");
	assert.equal(trendRoute("en", "area-1"), "/en/trend/task/area-1/");
	assert.deepEqual(trendAlternates(), { de: "/verlauf/", en: "/en/trend/" });
	assert.deepEqual(trendAlternates("area-1"), {
		de: "/verlauf/aufgabe/area-1/",
		en: "/en/trend/task/area-1/",
	});

	// Req 4: selectNewestDebtPerResident carries earlier year & direction from unbroken_tail (never crossing a break).
	const baseStats = JSON.parse(await readFile(statsFixturePath, "utf8"));
	const pop = JSON.parse(await readFile(popFixturePath, "utf8"));
	const hlDe = selectNewestDebtPerResident(baseStats, "de", pop);
	const hlEn = selectNewestDebtPerResident(baseStats, "en", pop);
	assert.ok(hlDe && hlEn, "expected debt highlight from fixture");
	assert.equal(hlDe.earlierYear, 2022, "earlierYear must come from unbroken_tail.from (2022 on fixture)");
	assert.equal(hlDe.direction, "up", "2022 (12.4M) -> 2024 (13.15M) must report direction 'up'");
	assert.ok(
		hlDe.earlierFormatted?.includes("12,4"),
		`expected DE earlier amount ~12,4 Mio. €, got ${hlDe.earlierFormatted}`,
	);
	assert.ok(
		hlEn.earlierFormatted?.includes("12.4"),
		`expected EN earlier amount ~€12.4M, got ${hlEn.earlierFormatted}`,
	);

	// Review 2 M1: debt card omits direction whenever unbroken_tail.to.fiscal_year !== highlight.fiscal_year
	// Case A: total series has a newer year (2025: 8.0M) than per-resident highlight (2024: 13.15M)
	const statsTotalNewer = buildSyntheticFinanceStats({
		release: baseStats.release,
		area: baseStats.area,
		sources: baseStats.sources,
		indicators: baseStats.indicators.map((ind) =>
			ind.code === "debt_core_total"
				? {
						...ind,
						values: [
							...ind.values,
							{ fiscal_year: 2025, value: 8_000_000, value_cents: 800_000_000, value_exact: "8000000" },
						],
					}
				: ind,
		),
	});
	const hlTotalNewer = selectNewestDebtPerResident(statsTotalNewer, "de", pop);
	assert.ok(hlTotalNewer, "M1 Case A: expected debt highlight");
	assert.equal(hlTotalNewer.fiscalYear, 2024, "M1 Case A: highlight stays at 2024");
	assert.equal(
		hlTotalNewer.direction,
		null,
		`M1 Case A: must omit direction when total series ends in 2025 != highlight year 2024, got "${hlTotalNewer.direction}" (${hlTotalNewer.earlierYear}: ${hlTotalNewer.earlierFormatted})`,
	);
	assert.equal(hlTotalNewer.earlierYear, null, "M1 Case A: earlierYear must be null when direction is omitted");
	assert.equal(
		hlTotalNewer.earlierFormatted,
		null,
		"M1 Case A: earlierFormatted must be null when direction is omitted",
	);

	// Case B: per-resident series is newer (2025) than total series (2024) -> total_code is null, direction must be omitted
	const hlCode = baseStats.history.debt.highlight.code;
	const statsPerResNewer = buildSyntheticFinanceStats({
		release: baseStats.release,
		area: baseStats.area,
		sources: baseStats.sources,
		indicators: baseStats.indicators.map((ind) =>
			ind.code === hlCode
				? {
						...ind,
						values: [...ind.values, { fiscal_year: 2025, value: 1200, value_cents: 120_000, value_exact: "1200" }],
					}
				: ind,
		),
	});
	const hlPerResNewer = selectNewestDebtPerResident(statsPerResNewer, "de", pop);
	assert.ok(hlPerResNewer, "M1 Case B: expected debt highlight");
	assert.equal(hlPerResNewer.fiscalYear, 2025, "M1 Case B: highlight advances to 2025");
	assert.equal(
		hlPerResNewer.direction,
		null,
		`M1 Case B: must omit direction when total series ends in 2024 != highlight year 2025, got "${hlPerResNewer.direction}"`,
	);
	assert.equal(hlPerResNewer.earlierYear, null, "M1 Case B: earlierYear must be null when direction is omitted");

	// Small defect 5: development model links levies to the real sectionId (#kreis-und-land / #district-and-state), never #umlagen.
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const devDe = prepareDevelopmentPageModel({
		financeStats: baseStats,
		population: pop,
		budget,
		series: null,
		accountingSwitch: null,
		locale: "de",
	});
	const devEn = prepareDevelopmentPageModel({
		financeStats: baseStats,
		population: pop,
		budget,
		series: null,
		accountingSwitch: null,
		locale: "en",
	});
	assert.ok(
		devDe.districtState?.incomeLeviesHref?.endsWith("#kreis-und-land"),
		`DE levies link must use #kreis-und-land, got ${devDe.districtState?.incomeLeviesHref}`,
	);
	assert.ok(
		devEn.districtState?.incomeLeviesHref?.endsWith("#district-and-state"),
		`EN levies link must use #district-and-state, got ${devEn.districtState?.incomeLeviesHref}`,
	);

	// Small defect 6: "in gemeinsamen Jahren" / "overlapping year" clause ONLY appears when source_transition.verified_exact is true.
	const withOverlapStats = buildSyntheticFinanceStats({
		release: {
			label: "v1-test",
			released_at: "2026-01-25T10:00:00Z",
			licence: "DL-DE-BY-2.0",
		},
		area: {
			ars: "999990000000",
			name: "Musterstadt",
		},
		sources: [
			{
				key: "stat_rates",
				title: "Realsteuervergleich",
				publisher: "Statistikamt Nord",
				address: "https://example.invalid/rates",
				licence: "DL-DE-BY-2.0",
			},
			{
				key: "bylaws",
				title: "Haushaltssatzungen",
				publisher: "Musterstadt",
				address: "https://example.invalid/bylaws",
				licence: "CC-BY-4.0",
			},
		],
		indicators: [
			{
				code: "property_tax_b_rate",
				label_de: "Hebesatz Grundsteuer B",
				label_en: "Property tax B rate",
				unit: "percent",
				source_key: "stat_rates",
				values: [
					{ fiscal_year: 2022, value: 425 },
					{ fiscal_year: 2023, value: 425 },
					{ fiscal_year: 2024, value: 425 },
				],
			},
			{
				code: "bylaw_property_tax_b_rate",
				label_de: "Hebesatz Grundsteuer B (Satzung)",
				label_en: "Property tax B rate (bylaw)",
				unit: "percent",
				source_key: "bylaws",
				values: [
					{ fiscal_year: 2024, value: 425 },
					{ fiscal_year: 2025, value: 600 },
				],
			},
		],
	});
	const verifiedDe = buildCombinedTaxRates(withOverlapStats, "de");
	const verifiedEn = buildCombinedTaxRates(withOverlapStats, "en");
	assert.ok(
		verifiedDe?.sourceTransition?.note.includes("in gemeinsamen Jahren"),
		`verified_exact=true DE must keep overlap clause: ${verifiedDe?.sourceTransition?.note}`,
	);
	assert.ok(
		verifiedEn?.sourceTransition?.note.includes("overlapping year"),
		`verified_exact=true EN must keep overlap clause: ${verifiedEn?.sourceTransition?.note}`,
	);

	const unverifiedStats = structuredClone(withOverlapStats);
	unverifiedStats.history.tax_rates.source_transition.verified_exact = false;
	unverifiedStats.history.tax_rates.source_transition.overlap_years = [];
	const unverifiedDe = buildCombinedTaxRates(unverifiedStats, "de");
	const unverifiedEn = buildCombinedTaxRates(unverifiedStats, "en");
	assert.ok(
		!unverifiedDe?.sourceTransition?.note.includes("gemeinsamen Jahren"),
		`verified_exact=false DE must omit overlap clause: ${unverifiedDe?.sourceTransition?.note}`,
	);
	assert.ok(
		!unverifiedEn?.sourceTransition?.note.includes("overlapping year"),
		`verified_exact=false EN must omit overlap clause: ${unverifiedEn?.sourceTransition?.note}`,
	);

	// Review 1 M2: tax rates from two sources (statistics 2020-2022 + bylaws 2023-2024, no overlap, no break)
	// must NEVER be joined into one line segment — splitStepSegments must return two separate segments per series.
	assert.equal(
		typeof labelRows.splitStepSegments,
		"function",
		"M2: splitStepSegments must be exported from label-rows.ts and used by StepSeriesChart",
	);
	const noOverlapTwoSources = buildSyntheticFinanceStats({
		release: withOverlapStats.release,
		area: withOverlapStats.area,
		sources: withOverlapStats.sources,
		indicators: [
			{
				code: "property_tax_b_rate",
				label_de: "Hebesatz Grundsteuer B",
				label_en: "Property tax B rate",
				unit: "percent",
				source_key: "stat_rates",
				values: [
					{ fiscal_year: 2020, value: 425 },
					{ fiscal_year: 2021, value: 425 },
					{ fiscal_year: 2022, value: 425 },
				],
			},
			{
				code: "bylaw_property_tax_b_rate",
				label_de: "Hebesatz Grundsteuer B (Satzung)",
				label_en: "Property tax B rate (bylaw)",
				unit: "percent",
				source_key: "bylaws",
				values: [
					{ fiscal_year: 2023, value: 425 },
					{ fiscal_year: 2024, value: 425 },
				],
			},
		],
	});
	const noOverlapCombined = buildCombinedTaxRates(noOverlapTwoSources, "de");
	assert.ok(noOverlapCombined && noOverlapCombined.series.length === 1, "M2: expected 1 combined tax-rate series");
	const s0 = noOverlapCombined.series[0];
	assert.deepEqual(s0.breakYears, [], "M2 setup: no documented break between 2022 and 2023");
	const segs = labelRows.splitStepSegments(
		s0.points,
		new Set(s0.breakYears),
		noOverlapCombined.sourceTransition?.year ?? null,
	);
	assert.equal(
		segs.length,
		2,
		`M2: statistics (2020-2022) and bylaws (2023-2024) must form 2 separate segments (never 1 joined line), got ${segs.length}`,
	);
	assert.deepEqual(
		segs[0].map((p) => p.year),
		[2020, 2021, 2022],
		"M2: first segment holds only statistics years",
	);
	assert.deepEqual(
		segs[1].map((p) => p.year),
		[2023, 2024],
		"M2: second segment holds only bylaw years",
	);

	// Review 1 D5 / F8: prepareIncomeKindExplorer with subpageView="plan" and unitSubpageView="default"
	// links other_units directly to /{year}/einheit/<slug>/#bild, never the redirecting /{year}/plan/einheit/<slug>/
	const kindEntry = {
		key: "steuern",
		kind: "taxes",
		label: "Steuern",
		amount_eur: 4000000,
		share_pct: 50,
		sources: [],
		accounts: [],
		other_units: [
			{
				unit_slug: "produktbudget-61101",
				unit_code: "61101",
				unit_name: "Steuern und Zuweisungen",
				amount_eur: 4000000,
				share_pct: 100,
			},
		],
	};
	const kindModel = prepareIncomeKindExplorer({
		kind: kindEntry,
		kindLabel: "Steuern",
		incomeView: {
			total_eur: 8000000,
			kinds: [kindEntry],
			levies: null,
			held_back_count: 0,
			corrections: [],
		},
		fiscalYear: 2025,
		locale: "de",
		isActual: true,
		rootView: "default",
		subpageView: "plan",
		unitSubpageView: "default",
	});
	const unitRows = kindModel.rows.filter((r) => r.href?.includes("produktbudget-61101"));
	assert.equal(unitRows.length, 1, "D5: expected one unit link for other_units");
	assert.equal(
		unitRows[0].href,
		"/2025/einheit/produktbudget-61101/#bild",
		"D5: other_units must link to /2025/einheit/..., never redirecting /2025/plan/einheit/...",
	);

	// Review 2 H1 + Session Point 1: result answer produces whole Ja/Nein (Yes/No) sentences for every combination
	const makeTrendStub = ({ actual, plan }) => ({
		newestActual: actual
			? {
					year: actual.year,
					isProvisional: Boolean(actual.provisional),
					amountShort: "",
					amountExact: "",
					heldBack: Boolean(actual.heldBack),
					heldBackAlt: "unvollständig",
					perCapita: null,
				}
			: null,
		newestPlan: plan
			? {
					year: plan.year,
					amountShort: "",
					amountExact: "",
					heldBack: Boolean(plan.heldBack),
					heldBackAlt: "unvollständig",
					perCapita: null,
				}
			: null,
		rows: [
			...(actual
				? [
						{
							year: actual.year,
							isPlanning: false,
							bestResult: actual.result,
							bestResultShort: actual.short,
							bestResultExact: actual.exact,
							hasHeldBack: Boolean(actual.heldBack),
							actualHeldBack: Boolean(actual.heldBack),
							plannedHeldBack: false,
						},
					]
				: []),
			...(plan
				? [
						{
							year: plan.year,
							isPlanning: false,
							bestResult: plan.result,
							bestResultShort: plan.short,
							bestResultExact: plan.exact,
							hasHeldBack: Boolean(plan.heldBack),
							actualHeldBack: false,
							plannedHeldBack: Boolean(plan.heldBack),
						},
					]
				: []),
		],
	});

	// 1. Surplus final actual + deficit plan (DE & EN)
	const surDefDe = buildResultAnswerSentence(
		makeTrendStub({
			actual: { year: 2025, result: 2500000, short: "+2,5 Mio. €", exact: "+2.500.000 €" },
			plan: { year: 2026, result: -979000, short: "−979 Tsd. €", exact: "−979.000 €" },
		}),
		"de",
	);
	assert.equal(
		surDefDe?.short,
		"Nein: 2025 nahm die Gemeinde 2,5 Mio. € mehr ein, als sie ausgab. Für 2026 plant sie mit 979 Tsd. € mehr Ausgaben als Einnahmen.",
		"Point 1: surplus actual + deficit plan DE must be whole Nein: sentence",
	);
	const surDefEn = buildResultAnswerSentence(
		makeTrendStub({
			actual: { year: 2025, result: 2500000, short: "+€2.5 million", exact: "+€2,500,000" },
			plan: { year: 2026, result: -979000, short: "−€979,000", exact: "−€979,000" },
		}),
		"en",
	);
	assert.match(
		surDefEn?.short ?? "",
		/^No: in 2025,.*more than it spent\..*For 2026,.*more in expenses than income\.$/,
		`Point 1: surplus actual + deficit plan EN mismatch: ${surDefEn?.short}`,
	);

	// 2. Deficit actual -> Ja: / Yes:
	const defSurDe = buildResultAnswerSentence(
		makeTrendStub({
			actual: { year: 2025, result: -400000, short: "−400 Tsd. €", exact: "−400.000 €" },
			plan: { year: 2026, result: 100000, short: "+100 Tsd. €", exact: "+100.000 €" },
		}),
		"de",
	);
	assert.match(
		defSurDe?.short ?? "",
		/^Ja: 2025 gab die Gemeinde 400 Tsd\. € mehr aus, als sie einnahm\. Für 2026 plant sie mit 100 Tsd\. € mehr Einnahmen als Ausgaben\.$/,
	);

	// 3. Provisional actual + held-back flag (H1)
	const provHbDe = buildResultAnswerSentence(
		makeTrendStub({
			actual: {
				year: 2024,
				result: 600000,
				short: "+600 Tsd. €",
				exact: "+600.000 €",
				provisional: true,
				heldBack: true,
			},
			plan: { year: 2026, result: 500000, short: "+500 Tsd. €", exact: "+500.000 €", heldBack: true },
		}),
		"de",
	);
	assert.match(provHbDe?.short ?? "", /^Nein: 2024 nahm die Gemeinde laut vorläufigem Ergebnis/);
	assert.equal(provHbDe?.clauses?.[0]?.heldBack, true, "H1: actual clause must carry heldBack=true");
	assert.equal(provHbDe?.clauses?.[1]?.heldBack, true, "H1: plan clause must carry heldBack=true");

	// 4. Zero / balanced actual & zero plan
	const zeroDe = buildResultAnswerSentence(
		makeTrendStub({
			actual: { year: 2025, result: 0, short: "0 €", exact: "0 €" },
			plan: { year: 2026, result: 0, short: "0 €", exact: "0 €" },
		}),
		"de",
	);
	assert.match(zeroDe?.short ?? "", /^Nein: 2025 hielten sich Einnahmen und Ausgaben die Waage/);
	assert.match(zeroDe?.short ?? "", /Für 2026 plant sie einen ausgeglichenen Haushalt/);

	// 5. Missing plan (actual only) and missing actual (plan only, deficit)
	const actualOnlyDe = buildResultAnswerSentence(
		makeTrendStub({ actual: { year: 2025, result: 300000, short: "+300 Tsd. €", exact: "+300.000 €" }, plan: null }),
		"de",
	);
	assert.equal(actualOnlyDe?.clauses?.length, 1);
	const planOnlyDefDe = buildResultAnswerSentence(
		makeTrendStub({ actual: null, plan: { year: 2026, result: -200000, short: "−200 Tsd. €", exact: "−200.000 €" } }),
		"de",
	);
	assert.match(
		planOnlyDefDe?.short ?? "",
		/^Ja: Für 2026 plant die Gemeinde mit 200 Tsd\. € mehr Ausgaben als Einnahmen\.$/,
	);

	// Review 1 M1: when newest_plan.fiscal_year === newest_actual.fiscal_year with differing actual & planned results,
	// buildResultAnswerSentence must print the planned result for the "plant" clause (never repeat best_result_eur / actual).
	{
		const accBudget = JSON.parse(
			await readFile(path.join(fixtureAccountsApiRoot, "v1/budget/999990000000.json"), "utf8"),
		);
		const accSeries = JSON.parse(
			await readFile(path.join(fixtureAccountsApiRoot, "v1/budget/999990000000/series.json"), "utf8"),
		);
		const rootNode = accSeries.nodes.find((n) => n.id === "root");
		const y2026 = rootNode.years.find((y) => y.fiscal_year === 2026);
		// Simulate 2026 annual accounts released (-999,000 deficit) while 2026 plan (+500,000 surplus) is still newest plan.
		y2026.actual = {
			...y2026.planned,
			source_kind: "accounts",
			figure_kind: "final_result",
			income_eur: 19_001_000,
			expenses_eur: 20_000_000,
			result_eur: -999_000,
		};
		y2026.best_result_eur = -999_000;
		y2026.best_income_eur = 19_001_000;
		y2026.best_expenses_eur = 20_000_000;
		rootNode.newest_actual = {
			...rootNode.newest_actual,
			fiscal_year: 2026,
			expenses_eur: 20_000_000,
			source_kind: "accounts",
			figure_kind: "final_result",
		};
		const preparedSameYearDe = prepareTrendPage(rootNode, accBudget, new Map(), "de", pop, new Map(), null, null);
		const preparedSameYearEn = prepareTrendPage(rootNode, accBudget, new Map(), "en", pop, new Map(), null, null);
		const sameYearSentDe = buildResultAnswerSentence(preparedSameYearDe, "de");
		const sameYearSentEn = buildResultAnswerSentence(preparedSameYearEn, "en");
		assert.equal(
			sameYearSentDe?.short.replace(/\u00a0/g, " "),
			"Ja: 2026 gab die Gemeinde 999 Tsd. € mehr aus, als sie einnahm. Für 2026 plant sie mit 500 Tsd. € mehr Einnahmen als Ausgaben.",
			`M1 (DE): plan clause must show planned +500 Tsd. € surplus, not actual −999 Tsd. € deficit, got "${sameYearSentDe?.short}"`,
		);
		assert.equal(
			sameYearSentEn?.short.replace(/\u00a0/g, " "),
			"Yes: in 2026, the municipality spent €999 thousand more than it took in. For 2026, it plans €500 thousand more in income than expenses.",
			`M1 (EN): plan clause must show planned €500 thousand surplus, not actual €999 thousand deficit, got "${sameYearSentEn?.short}"`,
		);
	}

	// Session Point 2: German expenses lead templates explicitly name expenses ("Ausgegeben"/"Ausgaben")
	for (const key of [
		"leadBoth",
		"leadBothProvisional",
		"leadActualOnly",
		"leadActualOnlyProvisional",
		"leadPlanOnly",
	]) {
		assert.match(
			de.trend[key],
			/Ausgegeben|Ausgaben/,
			`Point 2: de.trend.${key} must explicitly name expenses, got "${de.trend[key]}"`,
		);
		assert.match(
			en.trend[key],
			/expenses/i,
			`Point 2: en.trend.${key} must explicitly name expenses, got "${en.trend[key]}"`,
		);
	}

	// Session Point 5: join consecutive budget document runs by kind, splitting on year gaps
	assert.equal(
		typeof yearsOverview.formatGroupedBudgetSources,
		"function",
		"Point 5: formatGroupedBudgetSources helper must be exported from years-overview.ts",
	);
	const fourteenDe = [
		"Haushaltsplan 2020",
		"Haushaltsplan 2021",
		"Haushaltsplan 2022",
		"Haushaltsplan 2023",
		"Haushaltsplan 2024",
		"Haushaltsplan 2025",
		"Plan 2026 (inkl. 1. Nachtrag)",
		"Jahresabschluss 2019",
		"Jahresabschluss 2020",
		"Jahresabschluss 2021",
		"Jahresabschluss 2022",
		"Jahresabschluss 2023",
		"Jahresabschluss 2024",
		"Jahresabschluss 2025",
	];
	assert.equal(
		yearsOverview.formatGroupedBudgetSources(fourteenDe, "de"),
		"Haushaltspläne 2020 bis 2026 (2026 mit 1. Nachtrag), Jahresabschlüsse 2019 bis 2025",
		"Point 5 (DE): 14 consecutive documents collapse into two joined runs with supplement note",
	);
	const fourteenEn = [
		"Budget plan 2020",
		"Budget plan 2021",
		"Budget plan 2022",
		"Budget plan 2023",
		"Budget plan 2024",
		"Budget plan 2025",
		"Plan 2026 (incl. 1st supplement)",
		"Annual accounts 2019",
		"Annual accounts 2020",
		"Annual accounts 2021",
		"Annual accounts 2022",
		"Annual accounts 2023",
		"Annual accounts 2024",
		"Annual accounts 2025",
	];
	assert.equal(
		yearsOverview.formatGroupedBudgetSources(fourteenEn, "en"),
		"Budget plans 2020 to 2026 (2026 incl. 1st supplement), Annual accounts 2019 to 2025",
		"Point 5 (EN): 14 consecutive documents collapse into two joined runs with supplement note",
	);
	assert.equal(
		yearsOverview.formatGroupedBudgetSources(
			[
				"Haushaltsplan 2020",
				"Haushaltsplan 2021",
				"Haushaltsplan 2023",
				"Haushaltsplan 2024",
				"Jahresabschluss 2019",
				"Jahresabschluss 2021",
				"Jahresabschluss 2022",
			],
			"de",
		),
		"Haushaltspläne 2020 bis 2021, Haushaltspläne 2023 bis 2024, Jahresabschluss 2019, Jahresabschlüsse 2021 bis 2022",
		"Point 5 (DE): year gap splits the run and single year keeps singular noun",
	);
	assert.equal(
		yearsOverview.formatGroupedBudgetSources(["Plan 2026 (inkl. 1. Nachtrag)"], "de"),
		"Haushaltsplan 2026 (mit 1. Nachtrag)",
		"Point 5 (DE): single supplemented plan uses singular noun",
	);
	assert.equal(
		yearsOverview.formatGroupedBudgetSources(["Plan 2026 (incl. 1st supplement)"], "en"),
		"Budget plan 2026 (incl. 1st supplement)",
		"Point 5 (EN): single supplemented plan uses singular noun",
	);

	// Review 1 L1: hero lead names only the sections actually present on the page
	assert.equal(
		typeof yearsOverview.buildYearsHeroLead,
		"function",
		"L1: buildYearsHeroLead must be exported from years-overview.ts",
	);
	const debtOnlyLeadDe = yearsOverview.buildYearsHeroLead(
		{ hasDebt: true, hasTaxes: false, hasTaxRates: false, hasDistrictState: false, hasTasks: true },
		"de",
	);
	assert.ok(debtOnlyLeadDe.includes("Schulden"), `L1 (DE): debt-only lead must name Schulden, got "${debtOnlyLeadDe}"`);
	assert.doesNotMatch(
		debtOnlyLeadDe,
		/Steuern|Steuersätze|Kreis/i,
		`L1 (DE): debt-only lead must not promise absent taxes or district sections: "${debtOnlyLeadDe}"`,
	);
	const debtOnlyLeadEn = yearsOverview.buildYearsHeroLead(
		{ hasDebt: true, hasTaxes: false, hasTaxRates: false, hasDistrictState: false, hasTasks: true },
		"en",
	);
	assert.ok(debtOnlyLeadEn.includes("debt"), `L1 (EN): debt-only lead must name debt, got "${debtOnlyLeadEn}"`);
	assert.doesNotMatch(
		debtOnlyLeadEn,
		/taxes|tax rates|district/i,
		`L1 (EN): debt-only lead must not promise absent taxes or district sections: "${debtOnlyLeadEn}"`,
	);

	// Review 1 L2: llms.txt labels for /verlauf/ and /en/trend/ must not call the unified page "by task" / "nach Aufgaben"
	assert.doesNotMatch(
		de.llms.trendDeLabel,
		/nach Aufgaben/i,
		`L2: de.llms.trendDeLabel is stale: "${de.llms.trendDeLabel}"`,
	);
	assert.doesNotMatch(
		de.llms.trendEnLabel,
		/nach Aufgaben/i,
		`L2: de.llms.trendEnLabel is stale: "${de.llms.trendEnLabel}"`,
	);
	assert.doesNotMatch(en.llms.trendDeLabel, /by task/i, `L2: en.llms.trendDeLabel is stale: "${en.llms.trendDeLabel}"`);
	assert.doesNotMatch(en.llms.trendEnLabel, /by task/i, `L2: en.llms.trendEnLabel is stale: "${en.llms.trendEnLabel}"`);

	// Review 1 L5: when [accounting] and finance-stats are both configured, whyNotFurther.body keeps BOTH switch date and source
	const accSwitch = {
		doppikSince: "2012-01-01",
		doppikSinceYear: 2012,
		sourceDe: "Beschluss Gemeindevertretung 14.06.2011",
		sourceEn: "Council resolution of 14 June 2011",
	};
	const devAccDe = prepareDevelopmentPageModel({
		financeStats: baseStats,
		population: pop,
		budget,
		series: null,
		accountingSwitch: accSwitch,
		locale: "de",
	});
	const devAccEn = prepareDevelopmentPageModel({
		financeStats: baseStats,
		population: pop,
		budget,
		series: null,
		accountingSwitch: accSwitch,
		locale: "en",
	});
	assert.ok(
		devAccDe.whyNotFurther.body.includes("2012") && devAccDe.whyNotFurther.body.includes(accSwitch.sourceDe),
		`L5 (DE): whyNotFurther.body must include accounting switch date and source "${accSwitch.sourceDe}", got "${devAccDe.whyNotFurther.body}"`,
	);
	assert.ok(
		devAccEn.whyNotFurther.body.includes("2012") && devAccEn.whyNotFurther.body.includes(accSwitch.sourceEn),
		`L5 (EN): whyNotFurther.body must include accounting switch date and source "${accSwitch.sourceEn}", got "${devAccEn.whyNotFurther.body}"`,
	);
});

test("hh-ui-years built + browser: one page /verlauf/, redirects, debt card 1-click answer, and all 6 small defects", async () => {
	const wsRoot = path.join(repoRoot, "_workspace");
	await mkdir(wsRoot, { recursive: true });
	const tmpBase = await mkdtemp(path.join(wsRoot, "ui-years-"));
	const distFixture = path.join(tmpBase, "dist-fixture");
	const distAccounts = path.join(tmpBase, "dist-accounts");
	const budgetRichDir = path.join(tmpBase, "rich-budget-api");
	const statsRichDir = path.join(tmpBase, "rich-stats-api");
	const distRich = path.join(tmpBase, "dist-rich");
	const statsDebtOnlyDir = path.join(tmpBase, "debt-only-stats-api");
	const distDebtOnly = path.join(tmpBase, "dist-debt-only");

	try {
		// 1. Standard fixture build
		const resFix = buildSiteToOutDir(fixtureApiRoot, distFixture, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			FINANZSTATISTIK_API_DIR: statsFixtureApiRoot,
		});
		assert.equal(resFix.status, 0);

		// Check both old addresses redirect (< 3 KB, noindex) in DE and EN
		for (const [oldRoute, target] of [
			["/entwicklung/", "/verlauf/"],
			["/en/development/", "/en/trend/"],
			["/verlauf/aufgabe/", "/verlauf/"],
			["/en/trend/task/", "/en/trend/"],
		]) {
			const html = await readFile(routeToDistFile(distFixture, oldRoute), "utf8");
			assert.ok(Buffer.byteLength(html, "utf8") < 3072, `${oldRoute} redirect stub must be < 3 KB`);
			assert.match(html, /<meta[^>]+name="robots"[^>]+noindex/i, `${oldRoute} must be noindex`);
			assert.match(
				html,
				new RegExp(`url=${target.replaceAll("/", "\\/")}`, "i"),
				`${oldRoute} must redirect to ${target}`,
			);
		}

		// Check main navigation, sitemap, llms.txt, questions, compact briefs point to /verlauf/ (/en/trend/)
		const homeDe = await readFile(routeToDistFile(distFixture, "/"), "utf8");
		const homeEn = await readFile(routeToDistFile(distFixture, "/en/"), "utf8");
		assert.ok(homeDe.includes('href="/verlauf/"'), "main nav DE must link /verlauf/");
		assert.ok(homeEn.includes('href="/en/trend/"'), "main nav EN must link /en/trend/");

		// Debt card on start page names direction + earlier year and links straight to /verlauf/#schulden
		const debtCardDe = homeDe.match(/<article\b[^>]*data-finance-stats-card[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
		const debtCardEn = homeEn.match(/<article\b[^>]*data-finance-stats-card[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
		assert.ok(
			debtCardDe.includes('href="/verlauf/#schulden"'),
			"DE debt card must link straight to /verlauf/#schulden",
		);
		assert.ok(
			debtCardEn.includes('href="/en/trend/#schulden"'),
			"EN debt card must link straight to /en/trend/#schulden",
		);
		assert.ok(
			debtCardDe.includes("2022") && debtCardDe.includes("12,4"),
			`DE debt card must name earlier year & amount: ${debtCardDe}`,
		);
		assert.ok(
			debtCardEn.includes("2022") && debtCardEn.includes("12.4"),
			`EN debt card must name earlier year & amount: ${debtCardEn}`,
		);

		// Unified page /verlauf/ & /en/trend/: 5 sections in required order, each with question headline, answer sentence, picture, source line, and closed <details> table
		for (const [locale, route] of [
			["de", "/verlauf/"],
			["en", "/en/trend/"],
		]) {
			const html = await readFile(routeToDistFile(distFixture, route), "utf8");
			const posResult = html.indexOf('id="ergebnis"');
			const posDebt = html.indexOf('id="schulden"');
			const posTaxes = html.indexOf('id="steuern"');
			const posDistrict = html.indexOf('id="kreis-und-land"');
			const posTasks = html.indexOf('id="aufgaben"');
			assert.ok(posResult > 0 && posDebt > posResult, `${route}: debt must follow result`);
			assert.ok(posDistrict > posDebt, `${route}: district & state must follow debt`);
			if (posTaxes > 0) {
				assert.ok(posTaxes > posDebt && posDistrict > posTaxes, `${route}: taxes must stand between debt and district`);
			}
			assert.ok(posTasks > posDistrict, `${route}: tasks must follow district & state`);
			// Review 2 L1: inspect inside each individual [data-section-source] element (not whole-page hrefs)
			const readSectionSource = (key) => {
				const re = new RegExp(`<p\\b[^>]*data-section-source="${key}"[^>]*>([\\s\\S]*?)<\\/p>`, "i");
				const m = html.match(re);
				assert.ok(m, `L1 (${route}): missing [data-section-source="${key}"]`);
				return m[1];
			};
			const expectedDataHref = locale === "de" ? 'href="/daten/"' : 'href="/en/data/"';
			const expectedStatsHref = locale === "de" ? 'href="/statistik/"' : 'href="/en/statistics/"';
			for (const budgetSrcKey of ["result", "tasks", "investments"]) {
				const srcHtml = readSectionSource(budgetSrcKey);
				assert.ok(
					srcHtml.includes(expectedDataHref),
					`L1 (${route}): [data-section-source="${budgetSrcKey}"] must link ${expectedDataHref}`,
				);
			}
			for (const statsSrcKey of ["debt", "tax-rates", "district-state"]) {
				const srcHtml = readSectionSource(statsSrcKey);
				assert.ok(
					srcHtml.includes(expectedStatsHref),
					`L1 (${route}): [data-section-source="${statsSrcKey}"] must link ${expectedStatsHref}`,
				);
			}
			// Tasks section links to /verlauf/aufgabe/... per-task pages
			assert.ok(
				html.includes(locale === "de" ? "/verlauf/aufgabe/area-1/" : "/en/trend/task/area-1/"),
				`${route}: tasks section must link to per-task trend pages`,
			);
			// Result table is inside a closed <details>
			assert.match(
				html,
				/<details\b(?![^>]*\bopen\b)[^>]*data-years-table="result"/i,
				`${route}: result table must open on demand`,
			);

			// Review 2 H1 + Session Point 1: built [data-result-answer] begins with Nein:/No:, states whole sentences, and carries held-back marks for held-back years
			const resultAnswerHtml = html.match(/<p\b[^>]*data-result-answer[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			const resultAnswerPlain = resultAnswerHtml
				.replace(/<[^>]+>/g, " ")
				.replace(/\s+/g, " ")
				.trim();
			assert.match(
				resultAnswerPlain,
				locale === "de" ? /^Nein:\s+2024\b/ : /^No:\s+in 2024\b/i,
				`Point 1 (${route}): result answer must start with Nein:/No: sentence, got "${resultAnswerPlain}"`,
			);
			const resultAnswerMarks = (resultAnswerHtml.match(/data-held-back-mark/g) ?? []).length;
			assert.equal(
				resultAnswerMarks,
				2,
				`H1 (${route}): [data-result-answer] must carry data-held-back-mark for both held-back years (2024 & 2026), got ${resultAnswerMarks}`,
			);
			const resultTableRow2024 = html.match(/<tr\b[^>]*data-trend-year="2024"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			const resultCell2024 =
				resultTableRow2024.match(/<td\b[^>]*data-trend-result-cell[^>]*>([\s\S]*?)<\/td>/i)?.[1] ?? "";
			assert.ok(
				resultCell2024.includes("data-held-back-mark"),
				`H1 (${route}): held-back row's result cell must carry data-held-back-mark`,
			);

			// Review 1 F4: verify each section actually renders its question heading (ending in "?"),
			// its answer sentence with fixture facts, its picture (SVG or task list), and its closed <details> table
			const sectionChecks =
				locale === "de"
					? [
							{
								id: "ergebnis",
								heading: "Wurde mehr ausgegeben als eingenommen?",
								sentenceAttr: "data-result-answer",
								sentenceSubstr: "2024",
								pictureRe: /<svg\b/i,
								tableAttr: 'data-years-table="result"',
							},
							{
								id: "schulden",
								heading: "Wie haben sich die Schulden entwickelt?",
								sentenceAttr: 'data-question-sentence="debt"',
								sentenceSubstr: "13,2 Mio. €",
								pictureRe: /<svg\b/i,
								tableAttr: 'data-dev-table="debt"',
							},
							{
								id: "steuern",
								heading: "Wie haben sich die Steuersätze geändert?",
								sentenceAttr: 'data-question-sentence="tax-rates"',
								sentenceSubstr: "420 %",
								pictureRe: /<svg\b/i,
								tableAttr: 'data-dev-table="tax-rates"',
							},
							{
								id: "kreis-und-land",
								heading: "Was geht an Kreis und Land – und was kommt zurück?",
								sentenceAttr: 'data-question-sentence="district-state"',
								sentenceSubstr: "425 €",
								pictureRe: /<svg\b/i,
								tableAttr: 'data-dev-table="district-state"',
							},
							{
								id: "aufgaben",
								heading: "Wie haben sich die einzelnen Aufgaben entwickelt?",
								sentenceAttr: 'data-question-sentence="tasks"',
								sentenceSubstr: "Schule und Kultur",
								pictureRe: /data-trend-parts/i,
								tableAttr: 'data-years-table="tasks"',
							},
						]
					: [
							{
								id: "ergebnis",
								heading: "Was more spent than taken in?",
								sentenceAttr: "data-result-answer",
								sentenceSubstr: "2024",
								pictureRe: /<svg\b/i,
								tableAttr: 'data-years-table="result"',
							},
							{
								id: "schulden",
								heading: "How have the debts developed?",
								sentenceAttr: 'data-question-sentence="debt"',
								sentenceSubstr: "€13.2 million",
								pictureRe: /<svg\b/i,
								tableAttr: 'data-dev-table="debt"',
							},
							{
								id: "steuern",
								heading: "How have the tax rates changed?",
								sentenceAttr: 'data-question-sentence="tax-rates"',
								sentenceSubstr: "420%",
								pictureRe: /<svg\b/i,
								tableAttr: 'data-dev-table="tax-rates"',
							},
							{
								id: "kreis-und-land",
								heading: "What goes to and comes from district and state?",
								sentenceAttr: 'data-question-sentence="district-state"',
								sentenceSubstr: "€425",
								pictureRe: /<svg\b/i,
								tableAttr: 'data-dev-table="district-state"',
							},
							{
								id: "aufgaben",
								heading: "How have individual tasks developed?",
								sentenceAttr: 'data-question-sentence="tasks"',
								sentenceSubstr: "Schools and culture",
								pictureRe: /data-trend-parts/i,
								tableAttr: 'data-years-table="tasks"',
							},
						];
			for (let sIdx = 0; sIdx < sectionChecks.length; sIdx++) {
				const sc = sectionChecks[sIdx];
				const startPos = html.indexOf(`id="${sc.id}"`);
				assert.ok(startPos > 0, `F4 (${route}): missing section #${sc.id}`);
				const nextId = sectionChecks[sIdx + 1]?.id;
				const endPos = nextId ? html.indexOf(`id="${nextId}"`, startPos + 1) : html.indexOf("</main>", startPos + 1);
				const secHtml = html.slice(startPos, endPos > startPos ? endPos : undefined);
				const headingText = (secHtml.match(/<h[23]\b[^>]*>([\s\S]*?)<\/h[23]>/i)?.[1] ?? "")
					.replace(/<[^>]+>/g, " ")
					.replace(/\s+/g, " ")
					.trim();
				assert.ok(
					headingText.includes(sc.heading),
					`F4 (${route} #${sc.id}): expected question heading "${sc.heading}", got "${headingText}"`,
				);
				const sentRe = new RegExp(`<p\\b[^>]*${sc.sentenceAttr}[^>]*>([\\s\\S]*?)<\\/p>`, "i");
				const sentText = (secHtml.match(sentRe)?.[1] ?? "")
					.replace(/<[^>]+>/g, " ")
					.replace(/\s+/g, " ")
					.trim();
				assert.ok(
					sentText.includes(sc.sentenceSubstr),
					`F4 (${route} #${sc.id}): expected "${sc.sentenceSubstr}" in answer sentence "${sentText}"`,
				);
				assert.match(secHtml, sc.pictureRe, `F4 (${route} #${sc.id}): expected picture/list`);
				assert.match(
					secHtml,
					new RegExp(`<details\\b(?![^>]*\\bopen\\b)[^>]*${sc.tableAttr}`, "i"),
					`F4 (${route} #${sc.id}): expected closed <details> table (${sc.tableAttr})`,
				);
			}

			// Req 7 / F4: every numeric figure on /verlauf/ (/en/trend/) existed on the base /verlauf/aufgabe/ or /entwicklung/ pages
			const OLD_FIGURES_DE = new Set([
				"+100 Tsd. €",
				"+100.000 €",
				"+200 Tsd. €",
				"+200.000 €",
				"+3,1 Mio. €",
				"+3.100.000 €",
				"+460 Tsd. €",
				"+460.000 €",
				"+500 Tsd. €",
				"+500.000 €",
				"+600 Tsd. €",
				"+600.000 €",
				"0 %",
				"0 €",
				"1.000 €",
				"1.015,60 €",
				"1.016 €",
				"1.040 €",
				"1.040,20 €",
				"1.048 €",
				"1.048,30 €",
				"1.062,50 €",
				"1.063 €",
				"1.075,90 €",
				"1.076 €",
				"1.088,70 €",
				"1.089 €",
				"1.095,80 €",
				"1.096 €",
				"1.105 €",
				"1.105,40 €",
				"1.110 €",
				"1.110,30 €",
				"1.120 €",
				"1.120,10 €",
				"1.142,60 €",
				"1.143 €",
				"1.168 €",
				"1.168,40 €",
				"1.198 €",
				"1.198,20 €",
				"1.245,60 €",
				"1.246 €",
				"1.253 €",
				"1.272 €",
				"1.272,40 €",
				"1.280 €",
				"1.285,75 €",
				"1.286 €",
				"1.289 €",
				"1.289,22 €",
				"1.484,85 €",
				"1.485 €",
				"1.500 €",
				"1.568,63 €",
				"1.569 €",
				"1.840 €",
				"1.840,00 €",
				"1.941,75 €",
				"1.942 €",
				"10 Mio. €",
				"10,0 Mio. €",
				"10.000.000 €",
				"100 Tsd. €",
				"100.000 €",
				"11,8 Mio. €",
				"11.800.000 €",
				"12,4 Mio. €",
				"12,8 Mio. €",
				"12.050.000 €",
				"12.400.000 €",
				"12.450.000 €",
				"12.800.000 €",
				"13,2 Mio. €",
				"13.150.000 €",
				"14,7 Mio. €",
				"14.700.000 €",
				"15 Mio. €",
				"15,2 Mio. €",
				"15,3 Mio. €",
				"15.160.000 €",
				"15.300.000 €",
				"150 Tsd. €",
				"150.000 €",
				"16,0 Mio. €",
				"16,2 Mio. €",
				"16.000.000 €",
				"16.200.000 €",
				"18,4 Mio. €",
				"18.400.000 €",
				"19,0 Mio. €",
				"19.000.000 €",
				"2.019 €",
				"2.019,42 €",
				"20,0 Mio. €",
				"20,5 Mio. €",
				"20,8 Mio. €",
				"20,9 Mio. €",
				"20.000.000 €",
				"20.300.000 €",
				"20.400.000 €",
				"20.500.000 €",
				"20.800.000 €",
				"20.900.000 €",
				"200 €",
				"200.000 €",
				"248 €",
				"248,10 €",
				"250 %",
				"250 Tsd. €",
				"250.000 €",
				"256 €",
				"256,40 €",
				"264,80 €",
				"265 €",
				"268,90 €",
				"269 €",
				"272 €",
				"272,30 €",
				"282,50 €",
				"283 €",
				"290 €",
				"290,10 €",
				"298,60 €",
				"299 €",
				"3,47 €",
				"300 Tsd. €",
				"300.000 €",
				"305 €",
				"305,20 €",
				"310 %",
				"318 €",
				"318,40 €",
				"320 %",
				"326,70 €",
				"327 €",
				"330 %",
				"334,90 €",
				"335 €",
				"340 %",
				"345 €",
				"345,10 €",
				"350 %",
				"350.000 €",
				"356,80 €",
				"357 €",
				"360 %",
				"372 €",
				"372,40 €",
				"380 %",
				"384 €",
				"384,20 €",
				"398,50 €",
				"399 €",
				"400 €",
				"400.000 €",
				"410 %",
				"412,60 €",
				"413 €",
				"420 %",
				"425 €",
				"425,30 €",
				"450.000 €",
				"5 Mio. €",
				"5,8 Mio. €",
				"50 Tsd. €",
				"50.000 €",
				"500 %",
				"500 €",
				"6,3 Mio. €",
				"6,4 Mio. €",
				"6.400.000 €",
				"600 €",
				"7,0 Mio. €",
				"7.000.000 €",
				"9,0 Mio. €",
				"9,2 Mio. €",
				"9,7 Mio. €",
				"9.200.000 €",
				"920 €",
				"920,40 €",
				"955 €",
				"955,20 €",
				"980 €",
				"980,00 €",
			]);
			const OLD_FIGURES_EN = new Set([
				"+€100 thousand",
				"+€100,000",
				"+€200 thousand",
				"+€200,000",
				"+€3,100,000",
				"+€3.1 million",
				"+€460 thousand",
				"+€460,000",
				"+€500 thousand",
				"+€500,000",
				"+€600 thousand",
				"+€600,000",
				"0%",
				"250%",
				"310%",
				"320%",
				"330%",
				"340%",
				"350%",
				"360%",
				"380%",
				"410%",
				"420%",
				"500%",
				"€0",
				"€1,000",
				"€1,015.60",
				"€1,016",
				"€1,040",
				"€1,040.20",
				"€1,048",
				"€1,048.30",
				"€1,062.50",
				"€1,063",
				"€1,075.90",
				"€1,076",
				"€1,088.70",
				"€1,089",
				"€1,095.80",
				"€1,096",
				"€1,105",
				"€1,105.40",
				"€1,110",
				"€1,110.30",
				"€1,120",
				"€1,120.10",
				"€1,142.60",
				"€1,143",
				"€1,168",
				"€1,168.40",
				"€1,198",
				"€1,198.20",
				"€1,245.60",
				"€1,246",
				"€1,253",
				"€1,272",
				"€1,272.40",
				"€1,280",
				"€1,285.75",
				"€1,286",
				"€1,289",
				"€1,289.22",
				"€1,484.85",
				"€1,485",
				"€1,500",
				"€1,568.63",
				"€1,569",
				"€1,840",
				"€1,840.00",
				"€1,941.75",
				"€1,942",
				"€10 million",
				"€10,000,000",
				"€10.0 million",
				"€100 thousand",
				"€100,000",
				"€11,800,000",
				"€11.8 million",
				"€12,050,000",
				"€12,400,000",
				"€12,450,000",
				"€12,800,000",
				"€12.4 million",
				"€12.8 million",
				"€13,150,000",
				"€13.2 million",
				"€14,700,000",
				"€14.7 million",
				"€15 million",
				"€15,160,000",
				"€15,300,000",
				"€15.2 million",
				"€15.3 million",
				"€150 thousand",
				"€150,000",
				"€16,000,000",
				"€16,200,000",
				"€16.0 million",
				"€16.2 million",
				"€18,400,000",
				"€18.4 million",
				"€19,000,000",
				"€19.0 million",
				"€2,019",
				"€2,019.42",
				"€20,000,000",
				"€20,300,000",
				"€20,400,000",
				"€20,500,000",
				"€20,800,000",
				"€20,900,000",
				"€20.0 million",
				"€20.5 million",
				"€20.8 million",
				"€20.9 million",
				"€200",
				"€248",
				"€248.10",
				"€250 thousand",
				"€250,000",
				"€256",
				"€256.40",
				"€264.80",
				"€265",
				"€268.90",
				"€269",
				"€272",
				"€272.30",
				"€282.50",
				"€283",
				"€290",
				"€290.10",
				"€298.60",
				"€299",
				"€3.47",
				"€300 thousand",
				"€300,000",
				"€305",
				"€305.20",
				"€318",
				"€318.40",
				"€326.70",
				"€327",
				"€334.90",
				"€335",
				"€345",
				"€345.10",
				"€350,000",
				"€356.80",
				"€357",
				"€372",
				"€372.40",
				"€384",
				"€384.20",
				"€398.50",
				"€399",
				"€400",
				"€412.60",
				"€413",
				"€425",
				"€425.30",
				"€450,000",
				"€5 million",
				"€5.8 million",
				"€50 thousand",
				"€50,000",
				"€500",
				"€6,400,000",
				"€6.3 million",
				"€6.4 million",
				"€600",
				"€7,000,000",
				"€7.0 million",
				"€9,200,000",
				"€9.0 million",
				"€9.2 million",
				"€9.7 million",
				"€920",
				"€920.40",
				"€955",
				"€955.20",
				"€980",
				"€980.00",
				"−€100,000",
				"−€150,000",
				"−€200,000",
				"−€400,000",
			]);
			const mainHtml = html.match(/<main[\s\S]*?<\/main>/i)?.[0] ?? html;
			const plainText = mainHtml
				.replace(/<script[\s\S]*?<\/script>/gi, "")
				.replace(/<style[\s\S]*?<\/style>/gi, "")
				.replace(/<[^>]+>/g, " ")
				.replace(/\u00a0/g, " ")
				.replace(/\s+/g, " ");
			if (locale === "de") {
				const found = [
					...new Set(
						(plainText.match(/[+−-]?\d[\d.,]*\s*(?:Mio\.\s*€|Mrd\.\s*€|Tsd\.\s*€|€|%)/g) ?? []).map((s) =>
							s.replace(/\s+/g, " ").trim(),
						),
					),
				];
				const oldAbsDe = new Set([...OLD_FIGURES_DE].map((s) => s.replace(/^[+−-]\s*/, "")));
				const unseen = found.filter((n) => !OLD_FIGURES_DE.has(n) && !oldAbsDe.has(n.replace(/^[+−-]\s*/, "")));
				assert.deepEqual(
					unseen,
					[],
					`Req 7 (${route}): no figure on /verlauf/ may be absent from the old /verlauf/aufgabe/ and /entwicklung/ pages`,
				);
			} else {
				const found = [
					...new Set(
						(plainText.match(/[+−-]?€\d[\d.,]*(?:\s*(?:million|billion|thousand))?|[+−-]?\d[\d.,]*\s*%/g) ?? []).map(
							(s) => s.replace(/\s+/g, " ").replace(/\.$/, "").trim(),
						),
					),
				];
				const oldAbsEn = new Set([...OLD_FIGURES_EN].map((s) => s.replace(/^[+−-]\s*/, "")));
				const unseen = found.filter((n) => !OLD_FIGURES_EN.has(n) && !oldAbsEn.has(n.replace(/^[+−-]\s*/, "")));
				assert.deepEqual(
					unseen,
					[],
					`Req 7 / L1 (${route}): no figure on /en/trend/ may be absent from the old EN pages`,
				);
			}
		}

		// Questions, llms.txt, briefs, sitemap point to /verlauf/ and never to redirects
		const sitemap = await readFile(path.join(distFixture, "sitemap.xml"), "utf8");
		assert.ok(sitemap.includes("/verlauf/</loc>"), "sitemap must include /verlauf/");
		assert.ok(sitemap.includes("/en/trend/</loc>"), "sitemap must include /en/trend/");
		assert.ok(!sitemap.includes("/entwicklung/</loc>"), "sitemap must omit /entwicklung/");
		assert.ok(!sitemap.includes("/en/development/</loc>"), "sitemap must omit /en/development/");
		assert.ok(!sitemap.includes("/verlauf/aufgabe/</loc>"), "sitemap must omit /verlauf/aufgabe/");
		assert.ok(!sitemap.includes("/en/trend/task/</loc>"), "sitemap must omit /en/trend/task/");

		const llms = await readFile(path.join(distFixture, "llms.txt"), "utf8");
		assert.ok(llms.includes("/verlauf/"), "llms.txt must include /verlauf/");
		assert.ok(!llms.includes("/entwicklung/"), "llms.txt must omit redirected /entwicklung/");
		assert.ok(!llms.includes("/en/development/"), "llms.txt must omit redirected /en/development/");
		assert.ok(!llms.includes("/verlauf/aufgabe/\n"), "llms.txt must omit redirected /verlauf/aufgabe/");
		for (const line of llms.split("\n")) {
			if (line.includes("/verlauf/") || line.includes("/en/trend/")) {
				assert.doesNotMatch(line, /by task|nach Aufgaben/i, `L2: llms.txt line for unified page is stale: "${line}"`);
			}
		}

		const qDe = await readFile(routeToDistFile(distFixture, "/fragen/"), "utf8");
		assert.ok(qDe.includes('href="/verlauf/#schulden"'), "/fragen/ debt answer must link /verlauf/#schulden");
		assert.ok(!qDe.includes("/entwicklung/"), "/fragen/ must not link redirected /entwicklung/");

		const briefDe = await readFile(path.join(distFixture, "haushalt-kompakt.txt"), "utf8");
		assert.ok(briefDe.includes("/verlauf/"), "haushalt-kompakt.txt must reference /verlauf/");
		assert.ok(!briefDe.includes("/entwicklung/"), "haushalt-kompakt.txt must not reference /entwicklung/");

		// 2. Accounts-only fixture (2025): zero internal links to any redirect (closes the 88 /2025/plan/einheit/... defect!) and zero broken anchors
		const resAcc = buildSiteToOutDir(fixtureAccountsApiRoot, distAccounts, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			FINANZSTATISTIK_API_DIR: statsFixtureApiRoot,
		});
		assert.equal(resAcc.status, 0);

		// Review 1 F1: investments answer names the newest non-planning year with investing_out and its real status (never "geplant"/"planned" for an actual result)
		for (const [label, distDir, route, expected] of [
			[
				"fixture DE",
				distFixture,
				"/verlauf/",
				"Für 2026 (geplant) sind 300.000 € für Investitionen und 150.000 € neue Kredite ausgewiesen.",
			],
			[
				"fixture EN",
				distFixture,
				"/en/trend/",
				"For 2026 (planned), €300,000 in investment outflows and €150,000 in new borrowing are reported.",
			],
			[
				"fixture-accounts DE",
				distAccounts,
				"/verlauf/",
				"Für 2025 (tatsächlich) sind 1.200.000 € für Investitionen und 500.000 € neue Kredite ausgewiesen.",
			],
			[
				"fixture-accounts EN",
				distAccounts,
				"/en/trend/",
				"For 2025 (actual), €1,200,000 in investment outflows and €500,000 in new borrowing are reported.",
			],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const invSentence = (html.match(/<p\b[^>]*data-question-sentence="investments"[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "")
				.replace(/<[^>]+>/g, " ")
				.replace(/\s+/g, " ")
				.trim();
			assert.equal(invSentence, expected, `F1 (${label}): investments answer sentence mismatch`);
			if (label.startsWith("fixture-accounts")) {
				assert.ok(
					!/\b(?:geplant|planned)\b/i.test(invSentence),
					`F1 (${label}): actual result row must never read planned: ${invSentence}`,
				);
			}
		}

		// Review 1 F2, F5, F7: tasks table marks/years/numeric CSV, tasks development sentence, non-empty levies answer, and #quelle leaving notice after .sources-list
		for (const [locale, route] of [
			["de", "/verlauf/"],
			["en", "/en/trend/"],
		]) {
			const html = await readFile(routeToDistFile(distFixture, route), "utf8");

			// F2: tasks table holds as many data-held-back-mark as the tasks list above it
			const listHtml = html.match(/<ul\b[^>]*data-trend-parts[^>]*>([\s\S]*?)<\/ul>/i)?.[1] ?? "";
			const tableHtml = html.match(/<table\b[^>]*data-years-tasks-table[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "";
			const listMarks = (listHtml.match(/data-held-back-mark/g) ?? []).length;
			const tableMarks = (tableHtml.match(/data-held-back-mark/g) ?? []).length;
			assert.ok(listMarks >= 4, `F2 (${route}): expected >= 4 held-back marks in tasks list, got ${listMarks}`);
			assert.equal(tableMarks, listMarks, `F2 (${route}): tasks table must keep all ${listMarks} held-back marks`);

			// F2: every non-empty data cell in tasks table names its year (2024 / 2026 on fixture)
			const tbodyHtml = tableHtml.match(/<tbody>([\s\S]*?)<\/tbody>/i)?.[1] ?? "";
			const cells = [...tbodyHtml.matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/gi)].map((m) =>
				m[1]
					.replace(/<[^>]+>/g, " ")
					.replace(/\s+/g, " ")
					.trim(),
			);
			assert.ok(cells.length >= 4, `F2 (${route}): expected >= 4 numeric cells in tasks table`);
			for (const cellText of cells) {
				assert.match(cellText, /\b202[46]\b/, `F2 (${route}): tasks table cell must name its year: "${cellText}"`);
			}

			// F2: tasks CSV carries years, plain numeric euro amounts (not display strings), and held-back indicator
			const csvHref = html.match(/href="(data:text\/csv[^"]+)"[^>]*data-years-csv="tasks"/i)?.[1] ?? "";
			assert.ok(csvHref.length > 0, `F2 (${route}): missing tasks CSV link`);
			const csvText = decodeURIComponent(csvHref.replace(/^data:text\/csv;charset=utf-8,/, "")).replace(/^\uFEFF/, "");
			assert.ok(
				csvText.includes(",2024,9200000,") && csvText.includes(",2026,10000000,"),
				`F2 (${route}): tasks CSV must carry years and plain numbers, got:\n${csvText}`,
			);
			assert.ok(
				!/10\.000\.000|10,000,000|€/.test(csvText),
				`F2 (${route}): tasks CSV must not hold formatted euro display strings:\n${csvText}`,
			);
			assert.ok(
				locale === "de" ? csvText.includes(",ja") : csvText.includes(",yes"),
				`F2 (${route}): tasks CSV must mark held-back figures:\n${csvText}`,
			);

			// F2 + F7 + Point 3: tasks sentence is a whole sentence with no space before punctuation, carries held-back mark
			const tasksSentenceHtml = html.match(/<p\b[^>]*data-question-sentence="tasks"[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			assert.ok(
				tasksSentenceHtml.includes("data-held-back-mark"),
				`F2 (${route}): tasks sentence must carry held-back mark when top area is held back`,
			);
			const stripVisibleInlineText = (fragment) =>
				fragment
					.replace(/<span\b[^>]*class="[^"]*\bsr-only\b[^"]*"[^>]*>[\s\S]*?<\/span>/gi, "")
					.replace(/<[^>]+>/g, "")
					.replace(/[ \t\r\n]+/g, " ")
					.trim();
			const tasksVisibleText = stripVisibleInlineText(tasksSentenceHtml);
			assert.ok(
				tasksVisibleText.includes("2024") && tasksVisibleText.includes("2026"),
				`F7 (${route}): tasks answer must describe development across years (2024 -> 2026): ${tasksVisibleText}`,
			);
			assert.match(
				tasksVisibleText,
				locale === "de"
					? /^Am meisten kostet .+:\s+.+ im Jahr 2024 \(vorläufiges Ergebnis\),\s+.+ sind für 2026 geplant\.$/
					: /^Most goes to .+:\s+.+ in 2024 \(provisional result\),\s+with .+ planned for 2026\.$/,
				`Point 3 (${route}): tasks answer must be a whole sentence without stray punctuation spaces, got "${tasksVisibleText}"`,
			);

			// Point 3 whole-page punctuation rule: no space before ',', ';', or '.' in any visible sentence inside <main>
			const mainForPunct = html.match(/<main[\s\S]*?<\/main>/i)?.[0] ?? html;
			for (const pMatch of mainForPunct.matchAll(/<p\b[^>]*>([\s\S]*?)<\/p>/gi)) {
				const visibleP = stripVisibleInlineText(pMatch[1]);
				assert.doesNotMatch(
					visibleP,
					/\s+[,;.]/,
					`Point 3 (${route}): visible sentence must have no space before ',', ';', or '.': "${visibleP}"`,
				);
			}

			// Point 4: tax-rates answer uses plain question-sentence styling (not grey lead-break-callout box)
			const taxRatesP = html.match(/<p\b([^>]*data-question-sentence="tax-rates"[^>]*)>/i)?.[1] ?? "";
			assert.ok(taxRatesP.length > 0, `Point 4 (${route}): missing tax-rates answer sentence`);
			assert.match(
				taxRatesP,
				/\bclass="[^"]*\bquestion-sentence\b[^"]*"/,
				`Point 4 (${route}): tax-rates answer must use question-sentence class, got <p ${taxRatesP}>`,
			);
			assert.doesNotMatch(
				taxRatesP,
				/\blead-break-callout\b/,
				`Point 4 (${route}): tax-rates answer must not be styled in a grey lead-break-callout box`,
			);

			// Point 5: result, tasks, and investments source lines join consecutive budget documents into runs
			const expectedGroupedRun = locale === "de" ? "Haushaltspläne 2025 bis 2026" : "Budget plans 2025 to 2026";
			const forbiddenUngrouped =
				locale === "de" ? "Haushaltsplan 2025, Haushaltsplan 2026" : "Budget plan 2025, Budget plan 2026";
			for (const srcKey of ["result", "tasks", "investments"]) {
				const srcRe = new RegExp(`<p\\b[^>]*data-section-source="${srcKey}"[^>]*>([\\s\\S]*?)<\\/p>`, "i");
				const srcText = stripVisibleInlineText(html.match(srcRe)?.[1] ?? "");
				assert.ok(
					srcText.includes(expectedGroupedRun) && !srcText.includes(forbiddenUngrouped),
					`Point 5 (${route} ${srcKey}): expected grouped budget source run "${expectedGroupedRun}", got "${srcText}"`,
				);
			}

			// F7: levies section answer sentence is never empty on the fixture
			const leviesSentenceText = (
				html.match(/<p\b[^>]*data-question-sentence="district-state"[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? ""
			)
				.replace(/<[^>]+>/g, " ")
				.replace(/\s+/g, " ")
				.trim();
			assert.ok(
				leviesSentenceText.includes("2024") && leviesSentenceText.includes("425"),
				`F7 (${route}): levies answer must not be empty and must state latest figure: "${leviesSentenceText}"`,
			);

			// F5: #quelle carries a leaving notice after .sources-list for the external statistics links
			const quelleHtml = html.match(/<aside\b[^>]*id="quelle"[^>]*>([\s\S]*?)<\/aside>/i)?.[1] ?? "";
			const listEnd = quelleHtml.indexOf("</ul>");
			assert.ok(listEnd > 0, `F5 (${route}): expected .sources-list inside #quelle`);
			const afterList = quelleHtml.slice(listEnd + 5);
			const leavingPhrase = locale === "de" ? "Sie verlassen damit dieses Portal" : "This link leaves this portal";
			assert.ok(
				afterList.includes(leavingPhrase),
				`F5 (${route}): #quelle must carry leaving notice after .sources-list`,
			);

			// Review 1 L3: narrow StepSeriesChart marker <title> must name its series (e.g. which tax), not just "2024: 420 %"
			const narrowStepSvg =
				html.match(/<svg\b[^>]*class="[^"]*step-svg-narrow[^"]*"[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? "";
			assert.ok(narrowStepSvg.length > 0, `L3 (${route}): expected narrow step-series SVG`);
			const markerTitles = [
				...narrowStepSvg.matchAll(/class="step-marker[^"]*"[^>]*>[\s\S]*?<title>([\s\S]*?)<\/title>/gi),
			].map((m) => m[1].trim());
			assert.ok(markerTitles.length >= 2, `L3 (${route}): expected narrow step-marker <title> elements`);
			for (const mt of markerTitles) {
				assert.match(
					mt,
					locale === "de" ? /Grundsteuer|Gewerbesteuer/i : /Property tax|Trade tax/i,
					`L3 (${route}): narrow step-chart marker <title> must name the tax series, got "${mt}"`,
				);
			}
		}

		// Review 2 L2: /statistik/ all-indicators table explains "–" once above the table and uses plain <td class="m">–</td> without aria-label
		for (const [locale, statsRoute] of [
			["de", "/statistik/"],
			["en", "/en/statistics/"],
		]) {
			const statsHtml = await readFile(routeToDistFile(distFixture, statsRoute), "utf8");
			const allFold =
				statsHtml.match(/<details\b[^>]*data-stats-all-table-details[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "";
			assert.ok(allFold.length > 0, `L2 (${statsRoute}): missing data-stats-all-table-details`);
			const tablePos = allFold.indexOf("<table");
			assert.ok(tablePos > 0, `L2 (${statsRoute}): missing table inside all-table fold`);
			const aboveTable = allFold.slice(0, tablePos);
			const expectedLegend = locale === "de" ? "– heißt: kein Wert veröffentlicht." : "– means: no value published.";
			assert.ok(
				aboveTable.includes(expectedLegend),
				`L2 (${statsRoute}): expected visible legend "${expectedLegend}" above all-indicators table`,
			);
			const allTableHtml = allFold.match(/<table\b[^>]*data-stats-all-table[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "";
			assert.doesNotMatch(
				allTableHtml,
				/<td\b[^>]*\baria-label=/i,
				`L2 (${statsRoute}): all-indicators table must not put aria-label on <td> cells`,
			);
			assert.match(
				allTableHtml,
				/<td\b[^>]*class="m"[^>]*>\s*–\s*<\/td>/,
				`L2 (${statsRoute}): empty indicator cells must be plain <td class="m">–</td>`,
			);
		}
		for (const distDir of [distFixture, distAccounts]) {
			const files = await collectAllHtmlFiles(distDir);
			const redirects = new Map();
			const htmlByRoute = new Map();
			for (const f of files) {
				const route = f === "index.html" ? "/" : f.endsWith("/index.html") ? `/${f.slice(0, -10)}` : `/${f}`;
				const html = await readFile(path.join(distDir, f), "utf8");
				htmlByRoute.set(route, html);
				const m = html.match(/<meta\s+http-equiv="refresh"\s+content="0;\s*url=([^"]+)"/i);
				if (m) redirects.set(route, m[1]);
			}
			const redirectLinks = [];
			const brokenAnchors = [];
			for (const [route, html] of htmlByRoute) {
				if (redirects.has(route)) continue;
				for (const m of html.matchAll(/href="(\/[^"]*)"/g)) {
					const [p, hash] = m[1].split("#");
					if (redirects.has(p)) redirectLinks.push(`${route} -> ${m[1]}`);
					if (hash && htmlByRoute.has(p) && !htmlByRoute.get(p).includes(`id="${hash}"`)) {
						brokenAnchors.push(`${route} -> ${m[1]}`);
					}
				}
			}
			assert.deepEqual(redirectLinks, [], `${distDir}: internal links must not point at redirects`);
			assert.deepEqual(brokenAnchors, [], `${distDir}: internal anchor links must resolve to real ids`);
		}

		// 3. Rich multi-source fixture with 3 debt breaks, 2004–2026 taxes ("zusammen" pre-split), and bylaw tax rates
		await cp(fixtureTaxesApiRoot, budgetRichDir, { recursive: true });
		await mkdir(path.join(statsRichDir, "v1/finance-stats"), { recursive: true });
		const baseStats = JSON.parse(await readFile(statsFixturePath, "utf8"));
		const richStats = structuredClone(baseStats);
		richStats.sources.push(
			{
				key: "sh_real_tax_comparison",
				title: "Realsteuervergleich",
				publisher: "Statistikamt Nord",
				address: "https://example.invalid/realsteuern",
				licence: "DL-DE-BY-2.0",
			},
			{
				key: "municipality_budget_bylaws",
				title: "Haushaltssatzungen",
				publisher: "Musterstadt",
				address: "https://example.invalid/satzungen",
				licence: "CC-BY-4.0",
			},
		);
		const threeBreaks = [
			{
				fiscal_year: 2010,
				kind: "definition",
				text_de: "Ab 2010 mit Kassenkrediten.",
				text_en: "From 2010 with cash credits.",
			},
			{
				fiscal_year: 2013,
				kind: "population_basis",
				text_de: "Ab 2013 Zensus 2011.",
				text_en: "From 2013 census 2011.",
			},
			{
				fiscal_year: 2022,
				kind: "population_basis",
				text_de: "Ab 2022 Zensus 2022.",
				text_en: "From 2022 census 2022.",
			},
		];
		const wegDebt = richStats.indicators.find((i) => i.code === "wegweiser_debt_core_per_resident");
		if (wegDebt) wegDebt.breaks = threeBreaks;
		const debtTotal = richStats.indicators.find((i) => i.code === "debt_core_total");
		if (debtTotal) {
			debtTotal.breaks = [
				{
					fiscal_year: 2010,
					kind: "definition",
					text_de: "Ab 2010 mit Kassenkrediten.",
					text_en: "From 2010 with cash credits.",
				},
				{
					fiscal_year: 2016,
					kind: "definition",
					text_de: "Ab 2016 mit Einheitskassen.",
					text_en: "From 2016 with shared cash offices.",
				},
				{
					fiscal_year: 2019,
					kind: "definition",
					text_de: "Ab 2019 ohne Kassenführer.",
					text_en: "From 2019 without cash operator.",
				},
			];
			debtTotal.values = [
				{ fiscal_year: 2009, value: 4000000 },
				{ fiscal_year: 2010, value: 5300000 },
				{ fiscal_year: 2014, value: 7600000 },
				{ fiscal_year: 2016, value: 9400000 },
				{ fiscal_year: 2018, value: 11200000 },
				{ fiscal_year: 2019, value: 9600000 },
				{ fiscal_year: 2020, value: 10800000 },
				{ fiscal_year: 2022, value: 12100000 },
				{ fiscal_year: 2023, value: 13400000 },
				{ fiscal_year: 2024, value: 14200000 },
			];
		}
		const years04to24 = Array.from({ length: 21 }, (_, idx) => 2004 + idx);
		const years12to24 = Array.from({ length: 13 }, (_, idx) => 2012 + idx);
		richStats.indicators.push(
			{
				code: "property_tax_b_revenue",
				label_de: "Grundsteuer B",
				label_en: "Property tax B",
				unit: "EUR",
				source_key: "sh_real_tax_comparison",
				values: years04to24.map((y, i) => ({ fiscal_year: y, value: 900000 + i * 50000 })),
			},
			{
				code: "trade_tax_revenue",
				label_de: "Gewerbesteuer",
				label_en: "Trade tax",
				unit: "EUR",
				source_key: "sh_real_tax_comparison",
				values: years04to24.map((y, i) => ({ fiscal_year: y, value: 1100000 + i * 60000 })),
			},
			{
				code: "shared_taxes_share",
				label_de: "Gemeindeanteil Einkommen- und Umsatzsteuer",
				label_en: "Income and turnover tax share",
				unit: "EUR",
				source_key: "sh_real_tax_comparison",
				values: years04to24.map((y, i) => ({ fiscal_year: y, value: 2200000 + i * 140000 })),
			},
			{
				code: "income_tax_share",
				label_de: "Einkommensteueranteil",
				label_en: "Income tax share",
				unit: "EUR",
				source_key: "sh_real_tax_comparison",
				values: years12to24.map((y, i) => ({ fiscal_year: y, value: 3000000 + i * 130000 })),
			},
			{
				code: "turnover_tax_share",
				label_de: "Umsatzsteueranteil",
				label_en: "Turnover tax share",
				unit: "EUR",
				source_key: "sh_real_tax_comparison",
				values: years12to24.map((y, i) => ({ fiscal_year: y, value: 320000 + i * 15000 })),
			},
			{
				code: "property_tax_b_rate",
				label_de: "Hebesatz Grundsteuer B",
				label_en: "Property tax B rate",
				unit: "percent",
				source_key: "sh_real_tax_comparison",
				values: years04to24.map((y) => ({ fiscal_year: y, value: y >= 2020 ? 425 : 350 })),
			},
			{
				code: "bylaw_property_tax_b_rate",
				label_de: "Hebesatz Grundsteuer B (Satzung)",
				label_en: "Property tax B rate (bylaw)",
				unit: "percent",
				source_key: "municipality_budget_bylaws",
				breaks: [
					{
						fiscal_year: 2025,
						kind: "definition",
						text_de: "2025 stieg der Hebesatz der Grundsteuer B von 425 auf 600 Prozent.",
						text_en: "In 2025, the property tax B rate rose from 425 to 600 percent.",
					},
				],
				values: [2020, 2021, 2022, 2023, 2024, 2025, 2026].map((y) => ({
					fiscal_year: y,
					value: y >= 2025 ? 600 : 425,
				})),
			},
		);
		const rebuiltRich = buildSyntheticFinanceStats({
			release: richStats.release,
			area: richStats.area,
			sources: richStats.sources,
			indicators: richStats.indicators,
		});
		await writeFile(
			path.join(statsRichDir, "v1/finance-stats/999990000000.json"),
			JSON.stringify(rebuiltRich, null, 2),
		);
		await cp(path.join(statsFixtureApiRoot, "v1/finance-stats.json"), path.join(statsRichDir, "v1/finance-stats.json"));

		// Ensure series.json has tax_and_levy_history if needed
		const budgetJson = JSON.parse(await readFile(path.join(budgetRichDir, "v1/budget/999990000000.json"), "utf8"));
		const seriesPath = path.join(budgetRichDir, "v1/budget/999990000000/series.json");
		const existingSeries = JSON.parse(await readFile(seriesPath, "utf8"));
		const rebuiltSeries = buildSyntheticSeries({ budget: budgetJson });
		if (!existingSeries.tax_and_levy_history && rebuiltSeries.tax_and_levy_history) {
			existingSeries.tax_and_levy_history = rebuiltSeries.tax_and_levy_history;
			await writeFile(seriesPath, JSON.stringify(existingSeries, null, 2));
		}

		const resRich = buildSiteToOutDir(budgetRichDir, distRich, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			FINANZSTATISTIK_API_DIR: statsRichDir,
		});
		assert.equal(resRich.status, 0);

		// Review 2 L1: verify every single [data-section-source] on distRich (all 7: result, debt, taxes, tax-rates, district-state, tasks, investments)
		for (const [locale, route] of [
			["de", "/verlauf/"],
			["en", "/en/trend/"],
		]) {
			const richHtml = await readFile(routeToDistFile(distRich, route), "utf8");
			const expectedDataHref = locale === "de" ? 'href="/daten/"' : 'href="/en/data/"';
			const expectedStatsHref = locale === "de" ? 'href="/statistik/"' : 'href="/en/statistics/"';
			for (const budgetSrcKey of ["result", "tasks", "investments"]) {
				const m = richHtml.match(
					new RegExp(`<p\\b[^>]*data-section-source="${budgetSrcKey}"[^>]*>([\\s\\S]*?)<\\/p>`, "i"),
				);
				assert.ok(m, `L1 distRich (${route}): missing [data-section-source="${budgetSrcKey}"]`);
				assert.ok(
					m[1].includes(expectedDataHref),
					`L1 distRich (${route}): [data-section-source="${budgetSrcKey}"] must link ${expectedDataHref}`,
				);
			}
			for (const statsSrcKey of ["debt", "taxes", "tax-rates", "district-state"]) {
				const m = richHtml.match(
					new RegExp(`<p\\b[^>]*data-section-source="${statsSrcKey}"[^>]*>([\\s\\S]*?)<\\/p>`, "i"),
				);
				assert.ok(m, `L1 distRich (${route}): missing [data-section-source="${statsSrcKey}"]`);
				assert.ok(
					m[1].includes(expectedStatsHref),
					`L1 distRich (${route}): [data-section-source="${statsSrcKey}"] must link ${expectedStatsHref}`,
				);
			}
			// Review 2 L3: in the narrow debt SVG, two 1-year gaps two years apart (2015 and 2017) both have ticks and are covered by rendered gap labels
			const debtSec = richHtml.match(/<section\b[^>]*id="schulden"[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
			const narrowDebtSvg =
				debtSec.match(/<svg\b[^>]*class="[^"]*history-svg-narrow[^"]*"[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? "";
			assert.ok(narrowDebtSvg.includes('data-series-gap-year="2015"'), `L3 (${route}): missing 2015 gap tick`);
			assert.ok(narrowDebtSvg.includes('data-series-gap-year="2017"'), `L3 (${route}): missing 2017 gap tick`);
			const labelledYears = [...narrowDebtSvg.matchAll(/data-gap-years="([^"]+)"/g)]
				.flatMap((gm) => gm[1].split(",").map(Number))
				.filter((n) => Number.isFinite(n));
			assert.ok(
				labelledYears.includes(2015) && labelledYears.includes(2017),
				`L3 (${route}): narrow debt SVG must cover both 2015 and 2017 with rendered gap labels (never silently dropped), got [${labelledYears.join(",")}]`,
			);
		}

		// Review 1 D5: also crawl distRich (multi-year + tax-overview) for 0 redirect links & 0 broken anchors
		{
			const files = await collectAllHtmlFiles(distRich);
			const redirects = new Map();
			const htmlByRoute = new Map();
			for (const f of files) {
				const route = f === "index.html" ? "/" : f.endsWith("/index.html") ? `/${f.slice(0, -10)}` : `/${f}`;
				const html = await readFile(path.join(distRich, f), "utf8");
				htmlByRoute.set(route, html);
				const m = html.match(/<meta\s+http-equiv="refresh"\s+content="0;\s*url=([^"]+)"/i);
				if (m) redirects.set(route, m[1]);
			}
			const redirectLinks = [];
			const brokenAnchors = [];
			for (const [route, html] of htmlByRoute) {
				if (redirects.has(route)) continue;
				for (const m of html.matchAll(/href="(\/[^"]*)"/g)) {
					const [p, hash] = m[1].split("#");
					if (redirects.has(p)) redirectLinks.push(`${route} -> ${m[1]}`);
					if (hash && htmlByRoute.has(p) && !htmlByRoute.get(p).includes(`id="${hash}"`)) {
						brokenAnchors.push(`${route} -> ${m[1]}`);
					}
				}
			}
			assert.deepEqual(redirectLinks, [], "distRich: internal links must not point at redirects");
			assert.deepEqual(brokenAnchors, [], "distRich: internal anchor links must resolve to real ids");
		}

		// Review 1 F6: when finance-stats has debt only (no tax or tax-rate series), income pages must NOT emit a dangling #steuern anchor
		await mkdir(path.join(statsDebtOnlyDir, "v1/finance-stats"), { recursive: true });
		const debtOnlyStats = buildSyntheticFinanceStats({
			release: baseStats.release,
			area: baseStats.area,
			sources: baseStats.sources,
			indicators: baseStats.indicators.filter((i) => i.code === "debt_core_total"),
		});
		await writeFile(
			path.join(statsDebtOnlyDir, "v1/finance-stats/999990000000.json"),
			JSON.stringify(debtOnlyStats, null, 2),
		);
		await cp(
			path.join(statsFixtureApiRoot, "v1/finance-stats.json"),
			path.join(statsDebtOnlyDir, "v1/finance-stats.json"),
		);
		const resDebtOnly = buildSiteToOutDir(fixtureApiRoot, distDebtOnly, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			FINANZSTATISTIK_API_DIR: statsDebtOnlyDir,
		});
		assert.equal(resDebtOnly.status, 0);
		const incomeDebtOnlyDe = await readFile(routeToDistFile(distDebtOnly, "/2026/einnahmen/"), "utf8");
		const verlaufDebtOnlyDe = await readFile(routeToDistFile(distDebtOnly, "/verlauf/"), "utf8");
		assert.ok(!verlaufDebtOnlyDe.includes('id="steuern"'), "F6 setup: debt-only /verlauf/ has no #steuern section");
		assert.ok(
			!incomeDebtOnlyDe.includes('href="/verlauf/#steuern"'),
			"F6: /2026/einnahmen/ must not link to dangling /verlauf/#steuern when no tax series exists",
		);
		// Review 1 L1: debt-only hero lead must not mention absent taxes or district sections
		for (const [locale, route] of [
			["de", "/verlauf/"],
			["en", "/en/trend/"],
		]) {
			const debtOnlyHtml = await readFile(routeToDistFile(distDebtOnly, route), "utf8");
			const heroLead = (debtOnlyHtml.match(/<p\b[^>]*data-dev-lead[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "")
				.replace(/<[^>]+>/g, " ")
				.replace(/\s+/g, " ")
				.trim();
			assert.doesNotMatch(
				heroLead,
				locale === "de" ? /Steuern|Steuersätze|Kreis/i : /taxes|tax rates|district/i,
				`L1 (${route}): debt-only hero lead must not name absent sections: "${heroLead}"`,
			);
		}

		const chromeBin = findHeadlessChrome();
		if (chromeBin) {
			const srv = await startDistServer(distRich);
			const browser = await launchCdpBrowser(chromeBin);
			const axe = await loadAxeCoreSource();
			try {
				// Req 7: "Steigen die Schulden?" answered one click from the start page
				await browser.setViewport(1280, 900);
				await browser.goto(`${srv.origin}/`);
				const cardHref = await browser.eval(
					'document.querySelector("[data-finance-stats-card] a")?.getAttribute("href")',
				);
				assert.equal(cardHref, "/verlauf/#schulden", "start page debt card must link to /verlauf/#schulden");
				await browser.goto(`${srv.origin}${cardHref}`);
				const landedDebt = await browser.eval(`(() => {
					const sec = document.querySelector("#schulden");
					return {
						hash: location.hash,
						heading: sec?.querySelector("h2")?.textContent?.trim() ?? "",
						sentence: sec?.querySelector('[data-question-sentence="debt"]')?.textContent?.trim() ?? "",
					};
				})()`);
				assert.equal(landedDebt.hash, "#schulden");
				assert.ok(landedDebt.heading.includes("Schulden"), `expected debt heading, got ${landedDebt.heading}`);
				assert.ok(
					landedDebt.sentence.includes("2019"),
					`expected 2019 reference in debt answer: ${landedDebt.sentence}`,
				);

				// Point 4 (browser): tax-rates answer has plain text styling (transparent background, no left border box)
				const taxRatesStyle = await browser.eval(`(() => {
					const el = document.querySelector('[data-question-sentence="tax-rates"]');
					if (!el) return null;
					const cs = getComputedStyle(el);
					return { bg: cs.backgroundColor, borderLeftWidth: cs.borderLeftWidth };
				})()`);
				assert.ok(taxRatesStyle, "Point 4: tax-rates answer element missing in Chromium");
				assert.equal(
					taxRatesStyle.bg,
					"rgba(0, 0, 0, 0)",
					`Point 4: tax-rates answer must have plain transparent background, got ${taxRatesStyle.bg}`,
				);
				assert.equal(
					taxRatesStyle.borderLeftWidth,
					"0px",
					`Point 4: tax-rates answer must have no callout left border, got ${taxRatesStyle.borderLeftWidth}`,
				);

				// Point 6 (browser): every <details> > summary inside <main> on /verlauf/ and /statistik/ carries the ▸ disclosure marker
				for (const checkRoute of ["/verlauf/", "/statistik/"]) {
					await browser.goto(`${srv.origin}${checkRoute}`);
					const summaries = await browser.eval(`(() => {
						return [...document.querySelectorAll("main details > summary")].map((el) => ({
							cls: el.className,
							text: el.textContent?.trim().slice(0, 40) ?? "",
							beforeContent: getComputedStyle(el, "::before").content,
						}));
					})()`);
					assert.ok(summaries.length >= 3, `Point 6 (${checkRoute}): expected multiple disclosures inside <main>`);
					const missingMarker = summaries.filter((s) => s.beforeContent !== '"▸"');
					assert.deepEqual(
						missingMarker,
						[],
						`Point 6 (${checkRoute}): every disclosure summary inside <main> must show the ▸ marker`,
					);
				}
				await browser.goto(`${srv.origin}/verlauf/#schulden`);

				// Redirect hash preservation for all four retired entry addresses
				for (const [fromUrl, expectedPath, expectedHash] of [
					["/entwicklung/#schulden", "/verlauf/", "#schulden"],
					["/en/development/#schulden", "/en/trend/", "#schulden"],
					["/verlauf/aufgabe/#aufgaben", "/verlauf/", "#aufgaben"],
					["/en/trend/task/#aufgaben", "/en/trend/", "#aufgaben"],
				]) {
					await browser.goto(`${srv.origin}${fromUrl}`);
					await new Promise((r) => setTimeout(r, 250));
					const afterRedir = await browser.eval("({ path: location.pathname, hash: location.hash })");
					assert.equal(afterRedir.path, expectedPath, `${fromUrl} must land on ${expectedPath}`);
					assert.equal(afterRedir.hash, expectedHash, `${fromUrl} must preserve hash ${expectedHash}`);
				}

				// Small defect 1: at 320 px, "zusammen" caption on taxes chart must NOT touch any y-axis amount label
				await browser.setViewport(320, 900);
				await browser.goto(`${srv.origin}/verlauf/`);
				const zusammenCheck = await browser.eval(`(() => {
					const svg = [...document.querySelectorAll('#steuern svg[data-aligned-year-svg]')].find(
						(s) => s.getBoundingClientRect().width > 0 && getComputedStyle(s).display !== "none",
					);
					if (!svg) return null;
					const gapLbl = [...svg.querySelectorAll(".history-gap-label")].find((el) =>
						/zusammen|combined/i.test(el.textContent ?? ""),
					);
					if (!gapLbl) return { missing: true };
					const gr = gapLbl.getBoundingClientRect();
					const ticks = [...svg.querySelectorAll(".y-tick")].map((el) => ({
						text: el.textContent?.trim() ?? "",
						r: el.getBoundingClientRect(),
					}));
					const touches = ticks.filter((t) => {
						const hOverlap = Math.min(gr.right, t.r.right) - Math.max(gr.left, t.r.left);
						const vOverlap = Math.min(gr.bottom, t.r.bottom) - Math.max(gr.top, t.r.top);
						return hOverlap > -4 && vOverlap > -4;
					});
					return { missing: false, touches: touches.map((t) => t.text) };
				})()`);
				assert.ok(zusammenCheck && !zusammenCheck.missing, 'expected visible "zusammen" label at 320 px');
				assert.deepEqual(zusammenCheck.touches, [], '320 px: "zusammen" must not touch or crowd any y-tick amount');

				// Small defect 4: 3 breaks in YearsOverviewChart at 320 px on /statistik/ must not overlap
				await browser.goto(`${srv.origin}/statistik/`);
				const threeBreakOverlap = await browser.eval(`(() => {
					const svg = [...document.querySelectorAll('[data-stats-debt-section] figure.years-chart svg')].find(
						(s) => s.getBoundingClientRect().width > 0 && getComputedStyle(s).display !== "none",
					);
					if (!svg) return null;
					const labels = [...svg.querySelectorAll('.census-break-label')].map((el) => {
						const r = el.getBoundingClientRect();
						return { text: el.textContent?.trim() ?? "", l: r.left, r: r.right, t: r.top, b: r.bottom };
					});
					const overlaps = [];
					for (let i = 0; i < labels.length; i++) {
						for (let j = i + 1; j < labels.length; j++) {
							const a = labels[i];
							const b = labels[j];
							if (Math.min(a.r, b.r) > Math.max(a.l, b.l) && Math.min(a.b, b.b) > Math.max(a.t, b.t)) {
								overlaps.push([a.text, b.text]);
							}
						}
					}
					return { count: labels.length, overlaps };
				})()`);
				assert.ok(
					threeBreakOverlap && threeBreakOverlap.count === 3,
					`expected 3 break labels at 320 px, got ${JSON.stringify(threeBreakOverlap)}`,
				);
				assert.deepEqual(threeBreakOverlap.overlaps, [], "320 px: 3 break labels must not overlap");

				// Review 1 F10: desktop bars on /statistik/ keep rounded corners (rx="2")
				const statHtml = await readFile(routeToDistFile(distFixture, "/statistik/"), "utf8");
				const desktopSvgs = [
					...statHtml.matchAll(/<svg\b[^>]*class="[^"]*years-svg-desktop[^"]*"[^>]*>([\s\S]*?)<\/svg>/gi),
				];
				assert.ok(desktopSvgs.length > 0, "F10: expected desktop YearsOverviewChart SVGs on /statistik/");
				for (const m of desktopSvgs) {
					const actualRects = [...m[1].matchAll(/<rect\b[^>]*class="[^"]*year-bar\s+is-actual[^"]*"[^>]*>/gi)];
					assert.ok(actualRects.length > 0, "F10: expected actual bars in desktop SVG on /statistik/");
					const withoutRx = actualRects.filter((r) => !/\brx="2"/.test(r[0]));
					assert.equal(
						withoutRx.length,
						0,
						`F10: all desktop actual bars on /statistik/ must keep rx="2" (${withoutRx.length} missing)`,
					);
				}

				// Review 1 F3 + gap-label overlap: at 320 and 375 px (plain & with WCAG 1.4.12 spacing),
				// every visible SVG <text> lies inside its SVG box (no clipped "2026", "Beschluss", or y-ticks),
				// and "fehlt" gap labels never overlap each other at 320, 375, or 1280 px.
				for (const w of [320, 375]) {
					await browser.setViewport(w, 900);
					for (const route of ["/verlauf/", "/statistik/"]) {
						for (const spacing of [false, true]) {
							await browser.goto(`${srv.origin}${route}`);
							if (spacing) {
								await browser.eval(`(() => {
									const st = document.createElement("style");
									st.id = "wcag-spacing-f3";
									st.textContent = "* { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important; }";
									document.head.appendChild(st);
								})()`);
							}
							const clipped = await browser.eval(`(() => {
								const hits = [];
								for (const svg of document.querySelectorAll("figure svg")) {
									const sr = svg.getBoundingClientRect();
									if (sr.width === 0 || sr.height === 0 || getComputedStyle(svg).display === "none") continue;
									for (const txt of svg.querySelectorAll("text")) {
										const tr = txt.getBoundingClientRect();
										if (tr.width === 0 || tr.height === 0) continue;
										const leftClip = sr.left - tr.left;
										const rightClip = tr.right - sr.right;
										const topClip = sr.top - tr.top;
										const botClip = tr.bottom - sr.bottom;
										if (leftClip > 0.5 || rightClip > 0.5 || topClip > 0.5 || botClip > 0.5) {
											hits.push({
												text: txt.textContent?.trim() ?? "",
												cls: txt.getAttribute("class") ?? "",
												leftClip: Number(leftClip.toFixed(1)),
												rightClip: Number(rightClip.toFixed(1)),
												topClip: Number(topClip.toFixed(1)),
												botClip: Number(botClip.toFixed(1)),
											});
										}
									}
								}
								return hits;
							})()`);
							assert.deepEqual(
								clipped,
								[],
								`F3 (${route} @${w}px spacing=${spacing}): visible SVG text must not clip outside its SVG box`,
							);

							// Review 2 L4: pairwise <text> bounding-box overlap check over all visible chart SVGs
							const textOverlaps = await browser.eval(`(() => {
								const hits = [];
								for (const svg of document.querySelectorAll("figure svg")) {
									const sr = svg.getBoundingClientRect();
									if (sr.width === 0 || sr.height === 0 || getComputedStyle(svg).display === "none") continue;
									const boxes = [...svg.querySelectorAll("text")]
										.map((txt) => {
											const r = txt.getBoundingClientRect();
											return {
												text: txt.textContent?.trim() ?? "",
												cls: txt.getAttribute("class") ?? "",
												l: r.left,
												r: r.right,
												t: r.top,
												b: r.bottom,
												w: r.width,
												h: r.height,
											};
										})
										.filter((b) => b.w > 0 && b.h > 0 && b.text.length > 0);
									for (let i = 0; i < boxes.length; i++) {
										for (let j = i + 1; j < boxes.length; j++) {
											const a = boxes[i];
											const b = boxes[j];
											const ox = Math.min(a.r, b.r) - Math.max(a.l, b.l);
											const oy = Math.min(a.b, b.b) - Math.max(a.t, b.t);
											if (ox > 0.5 && oy > 1.5) {
												hits.push({
													a: a.text,
													b: b.text,
													ox: Number(ox.toFixed(1)),
													oy: Number(oy.toFixed(1)),
												});
											}
										}
									}
								}
								return hits;
							})()`);
							assert.deepEqual(
								textOverlaps,
								[],
								`L4 (${route} @${w}px spacing=${spacing}): visible SVG <text> boxes must not overlap`,
							);
						}
					}
				}

				for (const w of [320, 375, 1280]) {
					await browser.setViewport(w, 900);
					await browser.goto(`${srv.origin}/verlauf/`);
					const gapOverlaps = await browser.eval(`(() => {
						const hits = [];
						for (const svg of document.querySelectorAll("figure.history-chart svg")) {
							const sr = svg.getBoundingClientRect();
							if (sr.width === 0 || sr.height === 0 || getComputedStyle(svg).display === "none") continue;
							const labels = [...svg.querySelectorAll(".history-gap-label")].map((el) => {
								const r = el.getBoundingClientRect();
								return { text: el.textContent?.trim() ?? "", l: r.left, r: r.right, t: r.top, b: r.bottom };
							});
							for (let i = 0; i < labels.length; i++) {
								for (let j = i + 1; j < labels.length; j++) {
									const a = labels[i];
									const b = labels[j];
									if (Math.min(a.r, b.r) > Math.max(a.l, b.l) && Math.min(a.b, b.b) > Math.max(a.t, b.t)) {
										hits.push([a.text, b.text]);
									}
								}
							}
						}
						return hits;
					})()`);
					assert.deepEqual(
						gapOverlaps,
						[],
						`@${w}px: .history-gap-label ("fehlt") elements must not overlap each other`,
					);
				}

				// Small defects 2 & 3: at 560 and 699 px, narrow drawings carry <title> per point/bar,
				// and at 699 px HistoryChart figure height < 900 px and keeps 5 year labels.
				for (const w of [560, 699]) {
					await browser.setViewport(w, 900);
					await browser.goto(`${srv.origin}/verlauf/`);
					const narrowCheck = await browser.eval(`(() => {
						const hSvgs = [...document.querySelectorAll('figure.history-chart svg.history-svg-narrow')].filter(
							(s) => s.getBoundingClientRect().width > 0 && getComputedStyle(s).display !== "none",
						);
						const sSvgs = [...document.querySelectorAll('figure.step-chart svg.step-svg-narrow')].filter(
							(s) => s.getBoundingClientRect().width > 0 && getComputedStyle(s).display !== "none",
						);
						return {
							history: hSvgs.map((svg) => ({
								figH: Math.round(svg.closest("figure").getBoundingClientRect().height),
								points: svg.querySelectorAll("[data-history-point]").length,
								pointTitles: svg.querySelectorAll("[data-history-point] > title").length,
								yearTicks: [...svg.querySelectorAll(".year-tick")].map((el) => el.textContent?.trim()),
							})),
							step: sSvgs.map((svg) => ({
								markers: svg.querySelectorAll(".step-marker").length,
								pointTitles: svg.querySelectorAll(".step-marker > title").length,
								titleTexts: [...svg.querySelectorAll(".step-marker > title")].map((el) => el.textContent?.trim() ?? ""),
								yearTicks: [...svg.querySelectorAll(".year-tick")].map((el) => el.textContent?.trim()),
							})),
						};
					})()`);
					assert.ok(narrowCheck.history.length >= 2, `@${w}px: expected visible narrow HistoryChart SVGs`);
					for (const h of narrowCheck.history) {
						assert.ok(h.points > 0, `@${w}px: narrow HistoryChart must render plotted points`);
						assert.equal(
							h.pointTitles,
							h.points,
							`@${w}px: every narrow HistoryChart point must carry its own <title>`,
						);
						if (w === 699) {
							assert.ok(h.figH < 900, `@699px: HistoryChart figure height ${h.figH}px must be < 900px`);
							assert.ok(
								h.yearTicks.length >= 5,
								`@699px: HistoryChart must keep >= 5 year labels, got ${JSON.stringify(h.yearTicks)}`,
							);
						}
					}
					assert.ok(narrowCheck.step.length >= 1, `@${w}px: expected visible narrow StepSeriesChart SVG`);
					for (const s of narrowCheck.step) {
						assert.ok(s.markers > 0, `@${w}px: narrow StepSeriesChart must render step markers`);
						assert.equal(
							s.pointTitles,
							s.markers,
							`@${w}px: every narrow StepSeriesChart marker must carry its own <title>`,
						);
						for (const titleText of s.titleTexts) {
							assert.match(
								titleText,
								/Grundsteuer|Gewerbesteuer/i,
								`L3 @${w}px: narrow StepSeriesChart marker <title> must name its series, got "${titleText}"`,
							);
						}
					}

					await browser.goto(`${srv.origin}/statistik/`);
					const barTitleCheck = await browser.eval(`(() => {
						const svg = [...document.querySelectorAll('[data-stats-debt-section] figure.years-chart svg.years-svg-narrow')].find(
							(s) => s.getBoundingClientRect().width > 0 && getComputedStyle(s).display !== "none",
						);
						if (!svg) return { bars: 0, titles: 0 };
						const bars = svg.querySelectorAll("rect").length;
						const titles = svg.querySelectorAll("rect > title").length;
						return { bars, titles };
					})()`);
					assert.ok(barTitleCheck.bars > 0, `@${w}px: expected visible bars in /statistik/ narrow chart`);
					assert.equal(
						barTitleCheck.titles,
						barTitleCheck.bars,
						`@${w}px: every /statistik/ narrow bar must carry its own <title>`,
					);
				}

				// Axe-core accessibility check on /verlauf/ and /en/trend/ in light & dark
				if (axe?.source) {
					for (const route of ["/verlauf/", "/en/trend/"]) {
						await browser.setViewport(1280, 900);
						await browser.goto(`${srv.origin}${route}`);
						for (const theme of ["light", "dark"]) {
							await browser.eval(`document.documentElement.setAttribute("data-theme", "${theme}")`);
							await browser.eval(axe.source);
							const results = await browser.eval("axe.run(document)");
							assert.deepEqual(
								results.violations,
								[],
								`${route} (${theme}): axe violations: ${JSON.stringify(results.violations.map((v) => v.id))}`,
							);
						}
					}
				}
			} finally {
				await browser.close();
				await srv.close();
			}
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
