// Verification for hh-web-topics2 (Requirements 1–5; Neu-H1, Neu-M1, Neu-M3, Neu-M4):
// 1. Split kreisumlage (account-line levies under 6.1.1, no 0 € parts, multi-year
//    per account) and zinsen (whole-budget gross interest, interest income,
//    explained net figure, paying units, multi-year course); both link to
//    /{year}/einnahmen/#kreis-und-land; /{year}/ gets a direct interest link
//    beside "Kreisumlage … →".
// 2. Taxes topic (/{year}/themen/steuern/) lists individual taxes & grants plus
//    "Sonstige" with amount & share, multi-year per-item course (plan years
//    marked as plan), and prominent link to /{year}/einnahmen/steuern/;
//    /{year}/einnahmen/steuern/ carries the same multi-year course.
// 3. Expense topics show own income and municipal subsidy (Zuschuss = expenses
//    − income) in plain words in summary, course table and CSV; missing interior
//    years carry a one-line reason in table/CSV and an empty-bar note in chart.
// 4. Composition changes across years get a visible non-colour marker (≠),
//    dashed divider, text label ("anders zusammengesetzt" / "different
//    composition"), named added/missing parts in table, and a no-JS toggleable
//    comparable core series (parts present in every year with figures).
// 5. English parity, directory search, /themen.json, /llms.txt, and start-page
//    "Häufig gesucht" capped at <= 8 entries.

import assert from "node:assert/strict";
import { cp, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { indexLensTree } from "../src/lib/budget.ts";
import { prepareDirectory } from "../src/lib/directory.ts";
import { prepareIncomeKindItemsCourse } from "../src/lib/income.ts";
import {
	findTopicYear,
	MAX_HOME_TOPICS,
	prepareHomeTopics,
	prepareTopicExplorer,
	prepareTopicItemsCourse,
	prepareTopicYears,
	topicYearColorSlot,
} from "../src/lib/topics.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";
import { enrichApiDir, enrichUnitDetail } from "./helpers/row-meta.mjs";
import { buildSyntheticTopicsList, validateSyntheticTopics } from "./helpers/topics.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const taxesFixtureRoot = path.join(pkgRoot, "tests/fixture-taxes");
const popFixtureApiRoot = path.join(pkgRoot, "tests/fixture/population/api");

function runAstroBuild(apiDir, outDir, extraEnv = {}) {
	buildSiteToOutDir(apiDir, outDir, extraEnv);
}

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

function makeFigures(fiscalYear, role, expenses, income = 0) {
	return [
		{
			fiscal_year: fiscalYear,
			role,
			income,
			expenses,
			result: income != null && expenses != null ? income - expenses : null,
			transfers: 0,
			cash_in: null,
			cash_out: null,
			cash_balance: null,
			held_back: 0,
		},
	];
}

// ---------------------------------------------------------------------------
// 1. Unit tests: Neu-M3 (subsidy & missing year) + Neu-M4 (composition change & core)
// ---------------------------------------------------------------------------

test("Req 3 & 4 (unit): fixture topic with part-set change gets marker, named difference, core series, subsidy & missing-year reason", () => {
	const topicsToml = `
[[topics]]
id = "feuerwehr"
name_de = "Feuerwehr"
name_en = "Fire brigade"
measure = "expenses"
codes = ["1.2.6", "1.2.8"]
unit_names = ["Gebäude Feuerwehren"]
`;

	const tree2023 = indexLensTree({
		lens: "task",
		plan_year: 2023,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: makeFigures(2023, "actual", 1_000_000, 100_000),
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Zentrale Verwaltung",
				code: "1",
				unit: null,
				figures: makeFigures(2023, "actual", 800_000, 40_000),
			},
			{
				id: "group-1-2-6",
				parent: "area-1",
				kind: "group",
				label: "Brandschutz",
				code: "1.2.6",
				unit: null,
				figures: makeFigures(2023, "actual", 700_000, 30_000),
			},
			{
				id: "group-1-2-8",
				parent: "area-1",
				kind: "group",
				label: "Katastrophenschutz",
				code: "1.2.8",
				unit: null,
				figures: makeFigures(2023, "actual", 20_000, 0),
			},
		],
	});

	const tree2024 = indexLensTree({
		lens: "task",
		plan_year: 2024,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: makeFigures(2024, "actual", 1_100_000, 100_000),
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Zentrale Verwaltung",
				code: "1",
				unit: null,
				figures: makeFigures(2024, "actual", 850_000, 50_000),
			},
			{
				id: "group-1-2-6",
				parent: "area-1",
				kind: "group",
				label: "Brandschutz",
				code: "1.2.6",
				unit: null,
				figures: makeFigures(2024, "actual", 750_000, 50_000),
			},
		],
	});

	// Plan 2025 intentionally lacks matching units -> 2025 is missing in the course!
	const tree2025Empty = indexLensTree({
		lens: "task",
		plan_year: 2025,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: makeFigures(2025, "plan", 1_200_000, 100_000),
			},
		],
	});

	const tree2026 = indexLensTree({
		lens: "task",
		plan_year: 2026,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: makeFigures(2026, "plan", 1_300_000, 120_000),
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Zentrale Verwaltung",
				code: "1",
				unit: null,
				figures: makeFigures(2026, "plan", 1_100_000, 80_000),
			},
			{
				id: "group-1-2-6",
				parent: "area-1",
				kind: "group",
				label: "Brandschutz",
				code: "1.2.6",
				unit: null,
				figures: makeFigures(2026, "plan", 800_000, 60_000),
			},
			{
				id: "unit-430110",
				parent: "area-1",
				kind: "unit",
				label: "Gebäude Feuerwehren",
				code: "1.1.1.82",
				unit: {
					slug: "produktbudget-430110",
					level: "Produktbudget",
					key: "430110",
					code: "1.1.1.82",
					name: "Gebäude Feuerwehren",
				},
				figures: makeFigures(2026, "plan", 200_000, 20_000),
			},
		],
	});

	const budget = {
		release: { label: "test", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plans: [2026, 2025, 2024, 2023].map((py) => ({
			plan_year: py,
			document: {
				plan_year: py,
				kind: "budget_plan",
				title: `Haushaltsplan ${py}`,
				official_url: "https://example.invalid/plan.pdf",
				sha256: `0000${py}`,
				pages: 100,
				fetched_at: "2026-01-01T00:00:00Z",
				tables: 10,
				held_back: 0,
				held_back_tables: [],
			},
			units: 2,
			totals: [],
		})),
		years: [
			{
				fiscal_year: 2023,
				status: "actual",
				best: { plan_year: 2023, role: "actual", totals: makeFigures(2023, "actual", 1_000_000)[0] },
				planned: null,
			},
			{
				fiscal_year: 2024,
				status: "actual",
				best: { plan_year: 2024, role: "actual", totals: makeFigures(2024, "actual", 1_100_000)[0] },
				planned: null,
			},
			{
				fiscal_year: 2025,
				status: "plan",
				best: { plan_year: 2025, role: "plan", totals: makeFigures(2025, "plan", 1_200_000)[0] },
				planned: { plan_year: 2025, role: "plan", totals: makeFigures(2025, "plan", 1_200_000)[0] },
			},
			{
				fiscal_year: 2026,
				status: "plan",
				best: { plan_year: 2026, role: "plan", totals: makeFigures(2026, "plan", 1_300_000)[0] },
				planned: { plan_year: 2026, role: "plan", totals: makeFigures(2026, "plan", 1_300_000)[0] },
			},
		],
	};

	const taskTreesByPlanYear = new Map([
		[2023, tree2023],
		[2024, tree2024],
		[2025, tree2025Empty],
		[2026, tree2026],
	]);
	const topic = buildSyntheticTopicsList({ topicsToml, budget, taskTreesByPlanYear }).topics[0];

	// Verify own income & subsidy (= expenses - income) on 2026 resolved topic.
	const y2026 = findTopicYear(topic, 2026);
	assert.equal(y2026?.amount_eur, 1_000_000);
	assert.equal(y2026?.own_income_eur, 80_000);
	assert.equal(y2026?.subsidy_eur, 920_000, "Zuschuss must equal expenses − income (920,000)");

	const yearsDe = prepareTopicYears(topic, "de", "1");
	assert.equal(yearsDe.show, true);
	assert.equal(yearsDe.showOwnIncomeAndSubsidy, true);
	assert.equal(yearsDe.rows.length, 4, "Must include explicit row for missing interior year 2025");

	// Check missing interior year 2025 reason in table & empty-bar note in chart.
	const row2025 = yearsDe.rows.find((r) => r.year === 2025);
	assert.equal(row2025?.isMissing, true);
	assert.ok(row2025?.missingReason?.includes("2025"), "Missing year must carry a one-line reason");
	const slot2025 = yearsDe.slots.find((s) => s.year === 2025);
	assert.equal(slot2025?.present, false);
	assert.ok(slot2025?.missingNote?.includes("2025"), "Missing chart slot must carry an empty-bar note");
	assert.equal(yearsDe.missingYearNotes.length, 1);

	// Check composition changes: 2024 dropped Katastrophenschutz; 2026 added Gebäude Feuerwehren.
	assert.equal(yearsDe.hasCompositionChange, true);
	const row2024 = yearsDe.rows.find((r) => r.year === 2024);
	assert.equal(row2024?.compositionChanged, true);
	assert.deepEqual(row2024?.removedParts, ["Katastrophenschutz"]);
	assert.ok(row2024?.compositionDiffText?.includes("fehlt: Katastrophenschutz"));

	const row2026 = yearsDe.rows.find((r) => r.year === 2026);
	assert.equal(row2026?.compositionChanged, true);
	assert.deepEqual(row2026?.addedParts, ["Gebäude Feuerwehren"]);
	assert.ok(row2026?.compositionDiffText?.includes("neu: Gebäude Feuerwehren"));
	assert.equal(row2026?.plannedIncome, 80_000);
	assert.equal(row2026?.plannedSubsidy, 920_000);

	const slot2026 = yearsDe.slots.find((s) => s.year === 2026);
	assert.equal(slot2026?.compositionChanged, true);
	assert.ok(slot2026?.compositionText?.includes("anders zusammengesetzt"));

	// Comparable core series must contain ONLY Brandschutz (700k -> 750k -> 800k), excluding Katastrophenschutz & Gebäude!
	assert.ok(yearsDe.coreSeries, "Comparable core series must be computed");
	assert.deepEqual(yearsDe.coreSeries.partLabels, ["Brandschutz"]);
	assert.equal(yearsDe.rows.find((r) => r.year === 2023)?.coreActualAmount, 700_000);
	assert.equal(yearsDe.rows.find((r) => r.year === 2024)?.coreActualAmount, 750_000);
	assert.equal(yearsDe.rows.find((r) => r.year === 2026)?.corePlannedAmount, 800_000);

	// Verify CSV carries own income, subsidy, core series, missing reason & composition difference.
	const decodedCsv = decodeURIComponent(yearsDe.csvHref.replace(/^data:text\/csv;charset=utf-8,/, ""));
	assert.ok(decodedCsv.includes("Eigene Einnahmen geplant (EUR)"));
	assert.ok(decodedCsv.includes("Zuschuss geplant (EUR)"));
	assert.ok(decodedCsv.includes("Kernreihe geplant (EUR)"));
	assert.ok(decodedCsv.includes("neu: Gebäude Feuerwehren"));
	assert.ok(decodedCsv.includes("fehlt: Katastrophenschutz"));
	assert.ok(decodedCsv.includes("2025,"));

	// English parity check.
	const yearsEn = prepareTopicYears(topic, "en", "1");
	assert.ok(yearsEn.slots.find((s) => s.year === 2026)?.compositionText?.includes("different composition"));
	assert.ok(yearsEn.rows.find((r) => r.year === 2026)?.compositionDiffText?.includes("added: Gebäude Feuerwehren"));
	assert.ok(yearsEn.rows.find((r) => r.year === 2024)?.compositionDiffText?.includes("missing: Katastrophenschutz"));
});

test("Req 5 (unit): prepareHomeTopics respects featured=false and caps start-page links at MAX_HOME_TOPICS (8)", () => {
	const toml = Array.from(
		{ length: 10 },
		(_, i) => `
[[topics]]
id = "topic-${i + 1}"
name_de = "Thema ${i + 1}"
name_en = "Topic ${i + 1}"
codes = ["1.1"]
${i === 1 ? "featured = false" : ""}
`,
	).join("\n");
	const tree = indexLensTree({
		lens: "task",
		plan_year: 2026,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Root",
				code: null,
				unit: null,
				figures: makeFigures(2026, "plan", 100),
			},
			{
				id: "g1",
				parent: "root",
				kind: "group",
				label: "Group 1.1",
				code: "1.1",
				unit: null,
				figures: makeFigures(2026, "plan", 100),
			},
		],
	});
	const budget = {
		release: { label: "test", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plans: [
			{
				plan_year: 2026,
				document: {
					plan_year: 2026,
					kind: "budget_plan",
					title: "P",
					official_url: "https://example.invalid/p.pdf",
					sha256: "0001",
					pages: 1,
					fetched_at: "2026-01-01T00:00:00Z",
					tables: 1,
					held_back: 0,
					held_back_tables: [],
				},
				units: 1,
				totals: [],
			},
		],
		years: [
			{
				fiscal_year: 2026,
				status: "plan",
				best: { plan_year: 2026, role: "plan", totals: makeFigures(2026, "plan", 100)[0] },
				planned: { plan_year: 2026, role: "plan", totals: makeFigures(2026, "plan", 100)[0] },
			},
		],
	};
	const topics = buildSyntheticTopicsList({
		topicsToml: toml,
		budget,
		taskTreesByPlanYear: new Map([[2026, tree]]),
	}).topics;
	const home = prepareHomeTopics(topics, 2026, "de");
	assert.equal(home.length, MAX_HOME_TOPICS);
	assert.equal(home.length, 8);
	assert.ok(!home.some((h) => h.id === "topic-2"), "featured=false topic must be excluded from start-page row");
});

// ---------------------------------------------------------------------------
// 2. Full built-site + Headless Chromium CDP verification (Reqs 1–5)
// ---------------------------------------------------------------------------

test("Reqs 1–5 (built fixture-taxes with split topics, composition change, missing year + Chromium CDP at 1280 px & 375 px)", async (t) => {
	const tmpRoot = await mkdtemp(path.join(pkgRoot, ".tmp-topics2-"));
	const synthRoot = path.join(tmpRoot, "fixture");
	const synthApi = path.join(synthRoot, "api");
	const distDir = path.join(tmpRoot, "dist");

	try {
		await cp(taxesFixtureRoot, synthRoot, { recursive: true });

		// Enrich fixture-taxes so:
		// - Unit 11101 also pays 8,000 € interest (feeds=22, sign=-1) -> whole-budget gross interest = 208,000 € across 2 units,
		//   while 61200 pays 200,000 € and earns 120,000 € -> net = -88,000 €!
		// - Plan 2026 has an extra unit under 1.2 (composition change vs 2025!) for topic "verwaltung" so Neu-M4 fires on build!
		const task2026Path = path.join(synthApi, "v1/budget/999990000000/plans/2026/lenses/task.json");
		const task2026 = JSON.parse(await readFile(task2026Path, "utf8"));
		for (const node of task2026.nodes) {
			if (node.id === "root" && node.kinds) {
				const intKind = node.kinds.find((k) => k.feeds === 22 && k.sign === -1);
				if (intKind) intKind.amounts = intKind.amounts.map((v) => (v != null ? v + 8_000 : v));
			}
			if (node.id === "unit-produktbudget-11101") {
				node.kinds = node.kinds ?? [];
				node.kinds.push({
					row: 21,
					label: "Zinsen und sonstige Finanzaufwendungen",
					sign: -1,
					feeds: 22,
					amounts: [8_000, 8_000, 8_000, 8_000],
				});
			}
			if (node.id === "unit-produktbudget-11203") {
				const plan2026 = node.figures?.find((f) => f.fiscal_year === 2026 && f.role === "plan");
				if (plan2026) {
					plan2026.income = 100_000;
					plan2026.expenses = 520_000;
					plan2026.result = -420_000;
				}
			}
		}
		await writeFile(task2026Path, JSON.stringify(task2026, null, 2), "utf8");

		// Configure 9 topics (1 with featured=false) including split kreisumlage + zinsen, steuern with items,
		// and a topic whose composition changes between 2025 (1 unit) and 2026 (2 units: 11203 added in 2026).
		const topicsToml = `
[[topics]]
id = "kreisumlage"
name_de = "Kreisumlage und andere Umlagen"
name_en = "District levy and other levies"
description_de = "Kreisumlage, Gewerbesteuerumlage und weitere allgemeine Umlagen."
description_en = "District levy, trade tax levy and other general levies."
measure = "expenses"
synonyms_de = ["Kreisumlage", "Gewerbesteuerumlage", "Umlage", "Umlagen"]
synonyms_en = ["district levy", "trade tax levy", "levy", "levies"]
codes = ["6.1.1"]
unit_names = []
items = ["Umlage"]

[[topics]]
id = "zinsen"
name_de = "Zinsen für Kredite"
name_en = "Interest on loans"
description_de = "Gezahlte Kreditzinsen im gesamten Haushalt, Zinserträge und Nettobetrag."
description_en = "Gross loan interest paid across the whole budget, interest income and net figure."
measure = "interest"
synonyms_de = ["Zinsen", "Kreditzinsen", "Zinsaufwendungen"]
synonyms_en = ["interest", "loan interest", "debt interest"]
codes = ["6.1.2"]
unit_names = []

[[topics]]
id = "steuern"
name_de = "Steuern und Zuweisungen"
name_en = "Taxes and grants"
description_de = "Grundsteuer, Gewerbesteuer, Einkommen- und Umsatzsteuer sowie Schlüsselzuweisungen."
description_en = "Property tax, trade tax, income and VAT shares, and general grants."
measure = "income"
synonyms_de = ["Steuern", "Grundsteuer", "Gewerbesteuer", "Schlüsselzuweisungen"]
synonyms_en = ["taxes", "property tax", "trade tax", "grants"]
codes = ["6.1.1"]
unit_names = []
items = ["Grundsteuer A", "Grundsteuer B", "Gewerbesteuer", "Einkommensteuer", "Umsatzsteuer", "Schlüsselzuweisungen"]
items_group_rest = true

[[topics]]
id = "verwaltung"
name_de = "Verwaltung und Wahlen"
name_en = "Administration and elections"
description_de = "Verwaltungssteuerung und Wahlen (mit neuer Einheit 2026)."
description_en = "Central administration and elections (with new unit in 2026)."
measure = "expenses"
synonyms_de = ["Verwaltung", "Wahlen", "Statistik"]
synonyms_en = ["administration", "elections", "statistics"]
codes = ["1.1.1"]
unit_names = ["Wahlen und Statistik"]

[[topics]]
id = "ordnung"
name_de = "Sicherheit und Ordnung"
name_en = "Safety and order"
measure = "expenses"
synonyms_de = ["Ordnung", "Sicherheit", "Brandschutz"]
synonyms_en = ["order", "safety", "fire"]
codes = ["1.2"]
unit_names = []

[[topics]]
id = "schulen"
name_de = "Schulen"
name_en = "Schools"
measure = "expenses"
synonyms_de = ["Schulen", "Grundschule", "Bildung"]
synonyms_en = ["schools", "primary school", "education"]
codes = ["2.1"]
unit_names = []

[[topics]]
id = "extra-1"
name_de = "Thema Sieben"
name_en = "Topic Seven"
measure = "expenses"
synonyms_de = ["Sieben", "Verwaltung", "Dienst"]
synonyms_en = ["seven", "admin", "service"]
codes = ["1.1.2"]
unit_names = []

[[topics]]
id = "extra-2"
name_de = "Thema Acht"
name_en = "Topic Eight"
measure = "expenses"
synonyms_de = ["Acht", "Bildung", "Schule"]
synonyms_en = ["eight", "education", "school"]
codes = ["2.1.1"]
unit_names = []

[[topics]]
id = "extra-9"
name_de = "Nicht auf Startseite"
name_en = "Not on start page"
measure = "expenses"
featured = false
synonyms_de = ["Neun", "Versteckt", "Archiv"]
synonyms_en = ["nine", "hidden", "archive"]
codes = ["1.2.1"]
unit_names = []
`;
		const topicsFile = path.join(synthRoot, "topics.toml");
		await writeFile(topicsFile, topicsToml.trim(), "utf8");

		await enrichApiDir(synthApi);
		runAstroBuild(synthApi, distDir, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			HAUSHALT_TOPICS_FILE: topicsFile,
		});

		// --- Req 1: kreisumlage & zinsen + /{year}/ interest direct link ---
		const kreisDe = await readFile(routeToDistFile(distDir, "/2026/themen/kreisumlage/"), "utf8");
		const kreisEn = await readFile(routeToDistFile(distDir, "/en/2026/topics/kreisumlage/"), "utf8");
		assert.ok(kreisDe.includes("Kreisumlage und andere Umlagen"), "DE kreisumlage heading");
		assert.ok(kreisEn.includes("District levy and other levies"), "EN kreisumlage heading");
		for (const accountName of ["Kreisumlage", "Gewerbesteuerumlage", "Finanzausgleichsumlage"]) {
			assert.ok(kreisDe.includes(accountName), `kreisumlage DE must list ${accountName}`);
			assert.ok(kreisEn.includes(accountName), `kreisumlage EN must list ${accountName}`);
		}
		assert.ok(kreisDe.includes("2.710.000"), "kreisumlage total must equal exact sum of levy accounts (2,710,000 €)");
		assert.ok(!kreisDe.includes("Sonstige allgemeine Finanzwirtschaft"), "kreisumlage must NOT list 0 € 6.1.2 unit");
		assert.ok(
			kreisDe.includes('href="/2026/einnahmen/#kreis-und-land"'),
			"kreisumlage DE must link to /2026/einnahmen/#kreis-und-land",
		);
		assert.ok(
			kreisEn.includes('href="/en/2026/income/#district-and-state"'),
			"kreisumlage EN must link to /en/2026/income/#district-and-state",
		);
		assert.match(kreisDe, /data-topic-items-course/, "kreisumlage DE must show per-account multi-year course");
		assert.match(kreisEn, /data-topic-items-course/, "kreisumlage EN must show per-account multi-year course");
		// review_2 F3: English ItemsYearsCourse table headers must never repeat basis words ("planned (planned)", "actual (actual)", "planning (financial planning)").
		const enYearHeaders = [...kreisEn.matchAll(/<th[^>]*data-year-col="(\d{4})"[^>]*>([\s\S]*?)<\/th>/g)].map((m) =>
			m[2]
				.replace(/<[^>]+>/g, " ")
				.replace(/\s+/g, " ")
				.trim(),
		);
		assert.ok(enYearHeaders.length >= 2, "EN kreisumlage course must render year header cells");
		for (const hdr of enYearHeaders) {
			assert.doesNotMatch(
				hdr,
				/\b([a-z]{3,})\b.*\b\1\b/i,
				`review_2 F3: EN course header must not repeat words (got "${hdr}")`,
			);
		}

		const zinsenDe = await readFile(routeToDistFile(distDir, "/2026/themen/zinsen/"), "utf8");
		const zinsenEn = await readFile(routeToDistFile(distDir, "/en/2026/topics/zinsen/"), "utf8");
		assert.ok(zinsenDe.includes("208.000"), "zinsen DE must show whole-budget gross interest (208,000 €)");
		assert.ok(zinsenDe.includes("120.000"), "zinsen DE must show interest income (120,000 €)");
		assert.ok(zinsenDe.includes("88.000"), "zinsen DE must show net interest (−88,000 €)");
		assert.match(
			zinsenDe,
			/data-interest-net-sentence/,
			"zinsen DE must explain the start page net figure in one sentence",
		);
		assert.match(
			zinsenEn,
			/data-interest-net-sentence/,
			"zinsen EN must explain the start page net figure in one sentence",
		);
		assert.ok(zinsenDe.includes("Sonstige allgemeine Finanzwirtschaft"), "zinsen must list paying unit 61200");
		assert.ok(zinsenDe.includes("Gremien und Verwaltung"), "zinsen must list second paying unit 11101");
		assert.ok(
			zinsenDe.includes('href="/2026/einnahmen/#kreis-und-land"'),
			"zinsen DE must link to /2026/einnahmen/#kreis-und-land",
		);
		assert.ok(
			zinsenEn.includes('href="/en/2026/income/#district-and-state"'),
			"zinsen EN must link to /en/2026/income/#district-and-state",
		);
		assert.match(zinsenDe, /data-topic-years/, "zinsen DE must show multi-year course");
		// Multi-year interest course must include 2025 actual from annual accounts (45,000 €) and 2026 plan (208,000 €).
		assert.ok(
			zinsenDe.includes("45.000"),
			"zinsen course must carry 2025 actual interest from annual accounts (45,000 €)",
		);
		assert.ok(
			zinsenDe.includes("Zinserträge") && zinsenDe.includes("Zinsen netto"),
			"zinsen table must carry interest income and net columns",
		);
		assert.ok(
			zinsenDe.includes("Grundlage") && zinsenDe.includes("data-topic-year-basis"),
			"F6: zinsen DE table must label the row basis for Zinserträge and Zinsen netto",
		);
		assert.ok(
			zinsenEn.includes("Interest income") && zinsenEn.includes("Net interest"),
			"zinsen EN table must carry interest income and net columns",
		);
		assert.ok(
			zinsenEn.includes("Data basis") && zinsenEn.includes("data-topic-year-basis"),
			"F6: zinsen EN table must label the row basis for Interest income and Net interest",
		);

		// /{year}/ direct link for interest beside "Kreisumlage … →"
		const year2026De = await readFile(routeToDistFile(distDir, "/2026/"), "utf8");
		const year2026En = await readFile(routeToDistFile(distDir, "/en/2026/"), "utf8");
		assert.match(year2026De, /data-district-levy-link/, "/2026/ keeps Kreisumlage direct link");
		assert.match(year2026De, /data-interest-key-link/, "/2026/ adds direct interest link beside Kreisumlage");
		assert.ok(
			year2026De.includes('href="/2026/einnahmen/#zinsen"'),
			"/2026/ interest link targets /2026/einnahmen/#zinsen",
		);
		assert.ok(
			year2026En.includes('href="/en/2026/income/#interest"'),
			"/en/2026/ interest link targets /en/2026/income/#interest",
		);
		const inc2026De = await readFile(routeToDistFile(distDir, "/2026/einnahmen/"), "utf8");
		const inc2026En = await readFile(routeToDistFile(distDir, "/en/2026/income/"), "utf8");
		assert.ok(inc2026De.includes('id="zinsen"'), "/2026/einnahmen/ carries #zinsen anchor");
		assert.ok(inc2026En.includes('id="interest"'), "/en/2026/income/ carries #interest anchor");

		// --- Req 2: Taxes topic + /{year}/einnahmen/steuern/ multi-year course ---
		const steuernDe = await readFile(routeToDistFile(distDir, "/2026/themen/steuern/"), "utf8");
		const steuernEn = await readFile(routeToDistFile(distDir, "/en/2026/topics/steuern/"), "utf8");
		for (const tax of [
			"Grundsteuer A",
			"Grundsteuer B",
			"Gewerbesteuer",
			"Gemeindeanteil an der Einkommensteuer",
			"Gemeindeanteil an der Umsatzsteuer",
			"Schlüsselzuweisungen",
			"Sonstige",
		]) {
			assert.ok(steuernDe.includes(tax), `/2026/themen/steuern/ must list ${tax}`);
		}
		assert.ok(steuernEn.includes("Other"), "/en/2026/topics/steuern/ must group remaining taxes as Other");
		assert.ok(
			steuernDe.includes('href="/2026/einnahmen/steuern/"'),
			"/2026/themen/steuern/ must link prominently to /2026/einnahmen/steuern/",
		);
		assert.ok(
			steuernEn.includes('href="/en/2026/income/taxes/"'),
			"/en/2026/topics/steuern/ must link prominently to /en/2026/income/taxes/",
		);
		assert.match(steuernDe, /data-topic-items-course/, "/2026/themen/steuern/ must render per-item multi-year course");
		assert.match(steuernDe, /data-year-basis="plan"/, "/2026/themen/steuern/ course must mark plan years as plan");

		const incTaxesDe = await readFile(routeToDistFile(distDir, "/2026/einnahmen/steuern/"), "utf8");
		const incTaxesEn = await readFile(routeToDistFile(distDir, "/en/2026/income/taxes/"), "utf8");
		assert.match(incTaxesDe, /data-income-kind-years/, "/2026/einnahmen/steuern/ must carry multi-year course");
		assert.match(incTaxesEn, /data-income-kind-years/, "/en/2026/income/taxes/ must carry multi-year course");
		assert.ok(
			incTaxesDe.includes("Grundsteuer B") && incTaxesDe.includes("2.200.000") && incTaxesDe.includes("2.400.000"),
		);

		// --- Req 3 & 4: Own income, subsidy, composition change & comparable core on verwaltung ---
		const verwDe = await readFile(routeToDistFile(distDir, "/2026/themen/verwaltung/"), "utf8");
		const verwEn = await readFile(routeToDistFile(distDir, "/en/2026/topics/verwaltung/"), "utf8");
		assert.match(verwDe, /data-topic-subsidy-summary/, "expense topic DE must explain own income & subsidy");
		assert.match(verwEn, /data-topic-subsidy-summary/, "expense topic EN must explain own income & subsidy");
		assert.ok(verwDe.includes("Eigene Einnahmen") && verwDe.includes("Zuschuss der Gemeinde"));
		assert.ok(verwEn.includes("Own income") && verwEn.includes("Municipal subsidy"));
		assert.match(verwDe, /data-composition-mark="2026"/, "changed year 2026 must carry visible non-colour marker");
		assert.match(verwDe, /data-composition-break-line="2026"/, "changed year 2026 must carry dashed divider");
		assert.ok(verwDe.includes("anders zusammengesetzt"), "DE chart must carry text label 'anders zusammengesetzt'");
		assert.ok(verwEn.includes("different composition"), "EN chart must carry text label 'different composition'");
		assert.ok(verwDe.includes("Wahlen und Statistik"), "table & note must name added part 'Wahlen und Statistik'");
		assert.match(verwDe, /data-topic-series-switch/, "DE topic must offer comparable core toggle");
		assert.match(verwEn, /data-topic-series-switch/, "EN topic must offer comparable core toggle");
		assert.match(verwDe, /data-topic-series-view="core"/, "DE topic must render comparable core chart");
		assert.ok(
			verwDe.includes("Grundlage") && verwDe.includes("data-topic-year-basis"),
			"F6: expense topic DE table must label the row basis for Eigene Einnahmen, Zuschuss and Kernreihe",
		);
		assert.ok(
			verwEn.includes("Data basis") && verwEn.includes("data-topic-year-basis"),
			"F6: expense topic EN table must label the row basis for Own income, Subsidy and Core series",
		);

		// --- Req 5: Directory search, /themen.json, /llms.txt, and start page <= 8 entries ---
		const homeDe = await readFile(routeToDistFile(distDir, "/"), "utf8");
		const homeEn = await readFile(routeToDistFile(distDir, "/en/"), "utf8");
		const homeLinksDe = [...homeDe.matchAll(/data-home-topic-link="([^"]+)"/g)].map((m) => m[1]);
		const homeLinksEn = [...homeEn.matchAll(/data-home-topic-link="([^"]+)"/g)].map((m) => m[1]);
		assert.equal(homeLinksDe.length, 8, "Start page 'Häufig gesucht' must show <= 8 entries (got 8 of 9)");
		assert.deepEqual(homeLinksDe, homeLinksEn);
		assert.ok(homeLinksDe.includes("kreisumlage") && homeLinksDe.includes("zinsen") && homeLinksDe.includes("steuern"));
		assert.ok(!homeLinksDe.includes("extra-9"), "featured=false topic must not appear in 'Häufig gesucht'");

		const dir2026De = await readFile(routeToDistFile(distDir, "/2026/verzeichnis/"), "utf8");
		assert.ok(dir2026De.includes("/2026/themen/kreisumlage/"), "directory must list kreisumlage topic");
		assert.ok(dir2026De.includes("/2026/themen/zinsen/"), "directory must list zinsen topic");
		assert.ok(dir2026De.includes("208.000"), "directory zinsen entry must carry gross interest amount");

		const themenJson = JSON.parse(await readFile(path.join(distDir, "themen.json"), "utf8"));
		const jsonById = new Map(themenJson.topics.map((tp) => [tp.id, tp]));
		assert.ok(jsonById.has("kreisumlage"), "/themen.json must list kreisumlage");
		assert.ok(jsonById.has("zinsen"), "/themen.json must list zinsen");
		assert.equal(jsonById.get("zinsen").measure, "interest");
		assert.deepEqual(jsonById.get("kreisumlage").items, ["Umlage"]);
		assert.equal(jsonById.get("steuern").items_group_rest, true);

		const llmsTxt = await readFile(path.join(distDir, "llms.txt"), "utf8");
		assert.ok(llmsTxt.includes("/2026/themen/kreisumlage/"), "llms.txt must list kreisumlage");
		assert.ok(llmsTxt.includes("/2026/themen/zinsen/"), "llms.txt must list zinsen");

		// --- Live Headless Chromium CDP check at 1280 px & 375 px ---
		const chromePath = findHeadlessChrome();
		assert.ok(chromePath, "Headless Chromium must be available for layout & toggle verification");
		const srv = await startDistServer(distDir);
		const browser = await launchCdpBrowser(chromePath);
		try {
			const routesToInspect = [
				"/",
				"/2026/",
				"/2026/themen/kreisumlage/",
				"/2026/themen/zinsen/",
				"/2026/themen/steuern/",
				"/2026/themen/verwaltung/",
				"/2026/einnahmen/steuern/",
				"/en/2026/topics/kreisumlage/",
				"/en/2026/topics/zinsen/",
				"/en/2026/topics/steuern/",
				"/en/2026/topics/verwaltung/",
			];

			for (const viewport of [
				{ width: 1280, height: 900 },
				{ width: 375, height: 812 },
			]) {
				await browser.setViewport(viewport.width, viewport.height);
				for (const route of routesToInspect) {
					await browser.goto(`${srv.origin}${route}`);
					const metrics = await browser.eval(`(() => {
						const sw = document.documentElement.scrollWidth;
						const iw = window.innerWidth;
						const coreRadio = document.querySelector('[data-topic-series-switch] input[value="core"]');
						let coreToggleWorks = null;
						if (coreRadio) {
							const allEl = document.querySelector('[data-topic-series-view="all"]');
							const coreEl = document.querySelector('[data-topic-series-view="core"]');
							const beforeAll = allEl ? getComputedStyle(allEl).display : null;
							const beforeCore = coreEl ? getComputedStyle(coreEl).display : null;
							coreRadio.click();
							const afterAll = allEl ? getComputedStyle(allEl).display : null;
							const afterCore = coreEl ? getComputedStyle(coreEl).display : null;
							coreToggleWorks = { beforeAll, beforeCore, afterAll, afterCore };
						}
						// Verify WCAG 2.5.8 target size (>= 24px) on new interactive controls/links.
						const smallTargets = [];
						for (const el of document.querySelectorAll('.topic-cross-link, .key-figure-anchor, .series-opt')) {
							const r = el.getBoundingClientRect();
							if (r.width > 0 && r.height > 0 && (r.width < 24 || r.height < 24)) {
								smallTargets.push({ text: el.textContent?.trim(), w: Math.round(r.width), h: Math.round(r.height) });
							}
						}
						// Verify every visible caption outside table scrollers carries aria-hidden="true".
						const dupCaptions = [...document.querySelectorAll('.items-table-caption, .topic-table-caption')]
							.filter((el) => el.getAttribute('aria-hidden') !== 'true').length;
						return { sw, iw, coreToggleWorks, smallTargets, dupCaptions };
					})()`);
					assert.ok(
						metrics.sw <= metrics.iw,
						`${viewport.width}px ${route}: horizontal overflow (${metrics.sw} > ${metrics.iw})`,
					);
					assert.deepEqual(
						metrics.smallTargets,
						[],
						`${viewport.width}px ${route}: interactive targets < 24 px: ${JSON.stringify(metrics.smallTargets)}`,
					);
					assert.equal(metrics.dupCaptions, 0, `${viewport.width}px ${route}: duplicate table caption in a11y tree`);
					if (route.includes("verwaltung")) {
						assert.equal(metrics.coreToggleWorks?.beforeAll, "block");
						assert.equal(metrics.coreToggleWorks?.beforeCore, "none");
						assert.equal(metrics.coreToggleWorks?.afterAll, "none");
						assert.equal(metrics.coreToggleWorks?.afterCore, "block");
					}
					t.diagnostic(`${viewport.width}px ${route}: sw=${metrics.sw}/${metrics.iw}`);
				}
			}
		} finally {
			await browser.close();
			await srv.close();
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

// ---------------------------------------------------------------------------
// 3. Regression tests for review_1 findings F1–F6
// ---------------------------------------------------------------------------

test("F1 (unit): real Malente topics.toml matches Einkommenssteuer (double s) and Schlüsselzuweisung (singular), keeps Sonstige < 50%, and release validator rejects dead items selectors", async () => {
	const realToml = await readFile(path.join(repoRoot, "instances/malente/topics.toml"), "utf8");

	const realTaskIndex = indexLensTree({
		lens: "task",
		plan_year: 2026,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: makeFigures(2026, "plan", 5_028_400, 19_838_500),
			},
			{
				id: "area-6",
				parent: "root",
				kind: "area",
				label: "Zentrale Finanzleistungen",
				code: "6",
				unit: null,
				figures: makeFigures(2026, "plan", 5_028_400, 19_838_500),
			},
			{
				id: "group-6-1-1",
				parent: "area-6",
				kind: "group",
				label: "Steuern, allgemeine Zuweisungen, allgemeine Umlagen",
				code: "6.1.1",
				unit: null,
				figures: makeFigures(2026, "plan", 5_028_400, 19_838_500),
			},
			{
				id: "unit-900101",
				parent: "group-6-1-1",
				kind: "unit",
				label: "Steuern, allgemeine Zuweisungen, allgemeine Umlagen",
				code: "6.1.1.00",
				unit: {
					slug: "produktbudget-900101",
					level: "Produktbudget",
					key: "900101",
					code: "6.1.1.00",
					name: "Steuern, allgemeine Zuweisungen, allgemeine Umlagen",
				},
				figures: makeFigures(2026, "plan", 5_028_400, 19_838_500),
			},
		],
	});

	// Exact real account codes & spellings printed in Malente plan 2026 unit 900101.
	const unit900101Detail = {
		unit: {
			slug: "produktbudget-900101",
			level: "Produktbudget",
			key: "900101",
			code: "6.1.1.00",
			name: "Steuern, allgemeine Zuweisungen, allgemeine Umlagen",
		},
		tables: [
			{
				statement: "result",
				detailed: true,
				columns: [{ fiscal_year: 2026, role: "plan" }],
				lines: [
					{ row: 1, item: "4011000", label: "Grundsteuer A", page: 584, amounts: [101_000] },
					{ row: 1, item: "4012000", label: "Grundsteuer B", page: 584, amounts: [2_374_500] },
					{ row: 1, item: "4013000", label: "Gewerbesteuer", page: 584, amounts: [2_000_000] },
					{ row: 1, item: "4021000", label: "Gemeindeanteil Einkommenssteuer", page: 584, amounts: [5_923_700] },
					{ row: 1, item: "4022000", label: "Gemeindeanteil Umsatzsteuer", page: 584, amounts: [551_000] },
					{ row: 1, item: "4031000", label: "Vergnügungssteuer", page: 584, amounts: [140_000] },
					{ row: 1, item: "4032000", label: "Hundesteuer", page: 584, amounts: [140_000] },
					{ row: 1, item: "4034000", label: "Zweitwohnungssteuer", page: 584, amounts: [1_700_000] },
					{
						row: 1,
						item: "4051000",
						label: "Leistungen nach dem Familienleistungsausgleich",
						page: 584,
						amounts: [623_100],
					},
					{ row: 2, item: "4111000", label: "Schlüsselzuweisung vom Land", page: 584, amounts: [5_905_500] },
					{
						row: 2,
						item: "4112000",
						label: "Schlüsselzuweisungen an die Zentralen Orte zum Ausgleich übergemeindlicher Aufgaben",
						page: 584,
						amounts: [269_700],
					},
					{
						row: 2,
						item: "4131000",
						label: "Zuweisungen für übergemeindliche Aufgaben",
						page: 584,
						amounts: [110_000],
					},
					{ row: 15, item: "5341000", label: "Gewerbesteuerumlage", page: 584, amounts: [185_000] },
					{ row: 15, item: "5372000", label: "Kreisumlage", page: 584, amounts: [4_842_400] },
				],
			},
		],
	};

	const detailsBySlug = new Map([["produktbudget-900101", enrichUnitDetail(unit900101Detail)]]);
	const budget2026 = {
		release: { label: "test", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "010550028028", name: "Malente" },
		plans: [
			{
				plan_year: 2026,
				document: {
					plan_year: 2026,
					kind: "budget_plan",
					title: "P",
					official_url: "https://example.invalid/p.pdf",
					sha256: "0001",
					pages: 1,
					fetched_at: "2026-01-01T00:00:00Z",
					tables: 1,
					held_back: 0,
					held_back_tables: [],
				},
				units: 1,
				totals: [],
			},
		],
		years: [
			{
				fiscal_year: 2026,
				status: "plan",
				best: { plan_year: 2026, role: "plan", totals: makeFigures(2026, "plan", 5_028_400, 19_838_500)[0] },
				planned: { plan_year: 2026, role: "plan", totals: makeFigures(2026, "plan", 5_028_400, 19_838_500)[0] },
			},
		],
	};
	const realTopicsList = buildSyntheticTopicsList({
		topicsToml: realToml,
		budget: budget2026,
		taskTreesByPlanYear: new Map([[2026, realTaskIndex]]),
		detailsByPlanYear: new Map([[2026, detailsBySlug]]),
	});
	const steuernTopic = realTopicsList.topics.find((tp) => tp.id === "steuern");
	const kreisTopic = realTopicsList.topics.find((tp) => tp.id === "kreisumlage");
	assert.ok(steuernTopic && kreisTopic, "real topics.toml must define steuern and kreisumlage");
	const extracted = findTopicYear(steuernTopic, 2026)?.accounts;
	assert.ok(extracted, "steuern must extract detailed accounts");

	const einkommen = extracted.entries.find((e) => /Einkommens/i.test(e.label));
	assert.ok(einkommen, "F1: Gemeindeanteil Einkommenssteuer (double s) must be listed individually");
	assert.equal(einkommen.amount_eur, 5_923_700);

	const landGrant = extracted.entries.find((e) => e.label === "Schlüsselzuweisung vom Land");
	assert.ok(landGrant, "F1: Schlüsselzuweisung vom Land (singular) must be listed individually");
	assert.equal(landGrant.amount_eur, 5_905_500);

	const other = extracted.entries.find((e) => e.is_other_group);
	assert.ok(other, "remaining taxes/grants stay grouped in Sonstige");
	const otherShare = other.amount_eur / extracted.total_eur;
	assert.ok(
		otherShare < 0.5,
		`F1: Sonstige share must be < 50% (got ${(otherShare * 100).toFixed(1)}%, amount=${other.amount_eur})`,
	);

	// Release-time dead items selector check must pass for real steuern/kreisumlage and throw for a dead selector.
	const treesByPlan = new Map([[2026, realTaskIndex]]);
	const detailsByPlan = new Map([[2026, detailsBySlug]]);
	assert.doesNotThrow(() => {
		validateSyntheticTopics({
			topicConfigs: [steuernTopic, kreisTopic],
			taskTreesByPlanYear: treesByPlan,
			detailsByPlanYear: detailsByPlan,
		});
	});
	const brokenSteuern = { ...steuernTopic, items: ["Grundsteuer A", "Einkommensteuer"] };
	assert.throws(
		() => {
			validateSyntheticTopics({
				topicConfigs: [brokenSteuern],
				taskTreesByPlanYear: treesByPlan,
				detailsByPlanYear: detailsByPlan,
			});
		},
		/Einkommensteuer/,
		"F1: dead items selector must fail release validation naming the dead entry",
	);
});

test("F2 (unit): comparable core excludes 0 € placeholder units, prevents reorganisation jumps, and disambiguates duplicate core labels", () => {
	const topicsToml = `
[[topics]]
id = "baden-und-schwimmen"
name_de = "Baden und Schwimmen"
name_en = "Swimming and bathing"
measure = "expenses"
codes = []
unit_names = ["Strandbad", "Badeanstalten"]
`;

	const makeBadenTree = (year, role, oldAmt, newAmt, bldgAmt, otherAmt) =>
		indexLensTree({
			lens: "task",
			plan_year: year,
			nodes: [
				{
					id: "root",
					parent: null,
					kind: "root",
					label: "Gesamthaushalt",
					code: null,
					unit: null,
					figures: makeFigures(year, role, oldAmt + newAmt + bldgAmt + otherAmt, 40_000),
				},
				{
					id: "area-1",
					parent: "root",
					kind: "area",
					label: "Innere Verwaltung",
					code: "1",
					unit: null,
					figures: makeFigures(year, role, bldgAmt, 0),
				},
				{
					id: "area-4",
					parent: "root",
					kind: "area",
					label: "Sportförderung",
					code: "4",
					unit: null,
					figures: makeFigures(year, role, oldAmt + newAmt + otherAmt, 40_000),
				},
				{
					id: "unit-120201",
					parent: "area-4",
					kind: "unit",
					label: "Strandbad am Dieksee ab 2026: 440104",
					code: "4.2.4",
					unit: {
						slug: "produktbudget-120201",
						level: "Produktbudget",
						key: "120201",
						code: "4.2.4",
						name: "Strandbad am Dieksee ab 2026: 440104",
					},
					figures: makeFigures(year, role, oldAmt, oldAmt > 0 ? 30_000 : 0),
				},
				{
					id: "unit-440104",
					parent: "area-4",
					kind: "unit",
					label: "Strandbad am Dieksee",
					code: "4.2.4",
					unit: {
						slug: "produktbudget-440104",
						level: "Produktbudget",
						key: "440104",
						code: "4.2.4",
						name: "Strandbad am Dieksee",
					},
					figures: makeFigures(year, role, newAmt, newAmt > 0 ? 30_000 : 0),
				},
				{
					id: "unit-430104",
					parent: "area-1",
					kind: "unit",
					label: "Strandbad am Dieksee",
					code: "1.1.1.82",
					unit: {
						slug: "produktbudget-430104",
						level: "Produktbudget",
						key: "430104",
						code: "1.1.1.82",
						name: "Strandbad am Dieksee",
					},
					figures: makeFigures(year, role, bldgAmt, 0),
				},
				{
					id: "unit-424100",
					parent: "area-4",
					kind: "unit",
					label: "Sonstige Badeanstalten",
					code: "4.2.4",
					unit: {
						slug: "produktbudget-424100",
						level: "Produktbudget",
						key: "424100",
						code: "4.2.4",
						name: "Sonstige Badeanstalten",
					},
					figures: makeFigures(year, role, otherAmt, 10_000),
				},
			],
		});

	const budget = {
		release: { label: "test", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plans: [2026, 2025, 2024].map((py) => ({
			plan_year: py,
			document: {
				plan_year: py,
				kind: "budget_plan",
				title: `Haushaltsplan ${py}`,
				official_url: "https://example.invalid/plan.pdf",
				sha256: `0000${py}`,
				pages: 100,
				fetched_at: "2026-01-01T00:00:00Z",
				tables: 10,
				held_back: 0,
				held_back_tables: [],
			},
			units: 4,
			totals: [],
		})),
		years: [
			{
				fiscal_year: 2024,
				status: "actual",
				best: { plan_year: 2024, role: "actual", totals: makeFigures(2024, "actual", 179_678)[0] },
				planned: null,
			},
			{
				fiscal_year: 2025,
				status: "plan",
				best: { plan_year: 2025, role: "plan", totals: makeFigures(2025, "plan", 236_800)[0] },
				planned: { plan_year: 2025, role: "plan", totals: makeFigures(2025, "plan", 236_800)[0] },
			},
			{
				fiscal_year: 2026,
				status: "plan",
				best: { plan_year: 2026, role: "plan", totals: makeFigures(2026, "plan", 222_500)[0] },
				planned: { plan_year: 2026, role: "plan", totals: makeFigures(2026, "plan", 222_500)[0] },
			},
		],
	};

	const taskTreesByPlanYear = new Map([
		[2024, makeBadenTree(2024, "actual", 75_093, 0, 40_000, 64_585)],
		[2025, makeBadenTree(2025, "plan", 113_100, 0, 45_000, 78_700)],
		[2026, makeBadenTree(2026, "plan", 0, 109_800, 46_000, 66_700)],
	]);
	const topic = buildSyntheticTopicsList({ topicsToml, budget, taskTreesByPlanYear }).topics[0];

	const model = prepareTopicYears(topic, "de", "4");
	assert.equal(model.hasCompositionChange, true);
	assert.ok(model.coreSeries, "core series must exist for the continuing parts");
	assert.equal(model.rows.find((r) => r.year === 2024)?.coreActualAmount, 104_585);
	assert.equal(model.rows.find((r) => r.year === 2025)?.corePlannedAmount, 123_700);
	assert.equal(
		model.rows.find((r) => r.year === 2026)?.corePlannedAmount,
		112_700,
		"F2: 0 € placeholder unit 440104 must NOT enter coreKeys and cause a jump to 222,500",
	);
	assert.equal(
		new Set(model.coreSeries.partLabels).size,
		model.coreSeries.partLabels.length,
		`F2: core part labels must not contain duplicates: ${model.coreSeries.partLabels.join(", ")}`,
	);

	// Pure swap (A: 100k -> 0, B: 0 -> 100k, no continuing unit) must report core unavailable.
	const swapTrees = new Map([
		[2025, makeBadenTree(2025, "plan", 100_000, 0, 0, 0)],
		[2026, makeBadenTree(2026, "plan", 0, 100_000, 0, 0)],
	]);
	const swapBudget = { ...budget, years: budget.years.slice(1) };
	const swapTopic = buildSyntheticTopicsList({
		topicsToml,
		budget: swapBudget,
		taskTreesByPlanYear: swapTrees,
	}).topics[0];
	const swapModel = prepareTopicYears(swapTopic, "de", "4");
	assert.equal(swapModel.hasCompositionChange, true);
	assert.equal(swapModel.coreSeries, null, "F2: pure 100->0 / 0->100 swap has no comparable core");
	assert.ok(swapModel.coreUnavailableNote, "F2: pure swap must explain why no core series exists");
});

test("F3 (unit): per-item courses fall back to detailed earlier plan for 2019–2020 and mark them honestly as plan", () => {
	const steuernToml = `
[[topics]]
id = "steuern"
name_de = "Steuern und Zuweisungen"
name_en = "Taxes and grants"
measure = "income"
codes = ["6.1.1"]
unit_names = []
items = ["Grundsteuer B", "4021000"]
items_group_rest = true
`;

	const make611Tree = (planYear, figs) =>
		indexLensTree({
			lens: "task",
			plan_year: planYear,
			nodes: [
				{
					id: "root",
					parent: null,
					kind: "root",
					label: "Gesamthaushalt",
					code: null,
					unit: null,
					figures: figs,
				},
				{
					id: "unit-611",
					parent: "root",
					kind: "unit",
					label: "Steuern, allgemeine Zuweisungen, allgemeine Umlagen",
					code: "6.1.1",
					unit: {
						slug: `unit-611-${planYear}`,
						level: "Produktgruppe",
						key: "611",
						code: "6.1.1",
						name: "Steuern, allgemeine Zuweisungen, allgemeine Umlagen",
					},
					figures: figs,
				},
			],
		});

	// Plan 2020 is detailed (carries 2019 previous_plan & 2020 plan accounts).
	// Plans 2021 and 2022 carry 2019/2020 actuals WITHOUT detailed account lines.
	// Plan 2023 is detailed (carries 2021 actual & 2023 plan accounts).
	const budget = {
		release: { label: "test", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plans: [2023, 2022, 2021, 2020].map((py) => ({
			plan_year: py,
			document: {
				plan_year: py,
				kind: "budget_plan",
				title: `Haushaltsplan ${py}`,
				official_url: "https://example.invalid/plan.pdf",
				sha256: `0000${py}`,
				pages: 100,
				fetched_at: "2026-01-01T00:00:00Z",
				tables: 10,
				held_back: 0,
				held_back_tables: [],
			},
			units: 1,
			totals: [],
		})),
		years: [
			{
				fiscal_year: 2019,
				status: "actual",
				best: { plan_year: 2021, role: "actual", totals: makeFigures(2019, "actual", 0, 6_118_800)[0] },
				planned: null,
			},
			{
				fiscal_year: 2020,
				status: "actual",
				best: { plan_year: 2022, role: "actual", totals: makeFigures(2020, "actual", 0, 6_117_000)[0] },
				planned: { plan_year: 2020, role: "plan", totals: makeFigures(2020, "plan", 0, 6_117_000)[0] },
			},
			{
				fiscal_year: 2021,
				status: "actual",
				best: { plan_year: 2023, role: "actual", totals: makeFigures(2021, "actual", 0, 6_334_905)[0] },
				planned: null,
			},
			{
				fiscal_year: 2023,
				status: "plan",
				best: { plan_year: 2023, role: "plan", totals: makeFigures(2023, "plan", 0, 6_953_500)[0] },
				planned: { plan_year: 2023, role: "plan", totals: makeFigures(2023, "plan", 0, 6_953_500)[0] },
			},
		],
	};

	const taskTreesByPlanYear = new Map([
		[
			2020,
			make611Tree(2020, [
				...makeFigures(2019, "previous_plan", 0, 6_118_800),
				...makeFigures(2020, "plan", 0, 6_117_000),
			]),
		],
		[2021, make611Tree(2021, makeFigures(2019, "actual", 0, 6_118_800))],
		[2022, make611Tree(2022, makeFigures(2020, "actual", 0, 6_117_000))],
		[
			2023,
			make611Tree(2023, [...makeFigures(2021, "actual", 0, 6_334_905), ...makeFigures(2023, "plan", 0, 6_953_500)]),
		],
	]);

	const detail2020 = {
		unit: { slug: "unit-611-2020", level: "Produktgruppe", key: "611", code: "6.1.1", name: "Steuern" },
		tables: [
			{
				statement: "result",
				detailed: true,
				columns: [
					{ fiscal_year: 2019, role: "previous_plan" },
					{ fiscal_year: 2020, role: "plan" },
				],
				lines: [
					{ row: 1, item: "4012000", label: "Grundsteuer B", page: 296, amounts: [1_820_900, 1_820_000] },
					{
						row: 1,
						item: "4021000",
						label: "Gemeindeanteil Einkommenssteuer",
						page: 296,
						amounts: [4_297_900, 4_297_000],
					},
				],
			},
		],
	};
	const detailSummaryOnly = (planYear, fy, role) =>
		enrichUnitDetail({
			unit: { slug: `unit-611-${planYear}`, level: "Produktgruppe", key: "611", code: "6.1.1", name: "Steuern" },
			tables: [
				{
					statement: "result",
					detailed: false,
					columns: [{ fiscal_year: fy, role }],
					lines: [{ row: 1, item: null, label: "Steuern und ähnliche Abgaben", page: 100, amounts: [6_118_800] }],
				},
			],
		});
	const detail2023 = {
		unit: { slug: "unit-611-2023", level: "Produktgruppe", key: "611", code: "6.1.1", name: "Steuern" },
		tables: [
			{
				statement: "result",
				detailed: true,
				columns: [
					{ fiscal_year: 2021, role: "actual" },
					{ fiscal_year: 2023, role: "plan" },
				],
				lines: [
					{ row: 1, item: "4012000", label: "Grundsteuer B", page: 367, amounts: [1_811_929, 1_847_100] },
					{
						row: 1,
						item: "4021000",
						label: "Gemeindeanteil Einkommenssteuer",
						page: 367,
						amounts: [4_522_976, 5_106_400],
					},
				],
			},
		],
	};

	const detailsByPlanYear = new Map([
		[2020, new Map([["unit-611-2020", enrichUnitDetail(detail2020)]])],
		[2021, new Map([["unit-611-2021", detailSummaryOnly(2021, 2019, "actual")]])],
		[2022, new Map([["unit-611-2022", detailSummaryOnly(2022, 2020, "actual")]])],
		[2023, new Map([["unit-611-2023", enrichUnitDetail(detail2023)]])],
	]);

	const steuernTopic = buildSyntheticTopicsList({
		topicsToml: steuernToml,
		budget,
		taskTreesByPlanYear,
		detailsByPlanYear,
	}).topics[0];

	const topicCourse = prepareTopicItemsCourse({
		topic: steuernTopic,
		fiscalYear: 2023,
		baseColorSlot: "income",
		locale: "de",
	});
	assert.deepEqual(
		topicCourse.years.map((y) => [y.year, y.basis]),
		[
			[2019, "plan"],
			[2020, "plan"],
			[2021, "actual"],
			[2023, "plan"],
		],
		"F3: prepareTopicItemsCourse must include 2019 & 2020 from detailed plan 2020, marked honestly as plan",
	);

	const mkIncome = (yr, role, amount) => ({
		release: { label: "r", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		fiscal_year: yr,
		default: {
			source_basis: "plan",
			source_plan_year: yr <= 2020 ? 2020 : 2023,
			column_role: role,
			is_accounts_only: false,
			printed_total_eur: amount,
			total_reported_eur: amount,
			kinds: [
				{
					row: 1,
					label: "Steuern und ähnliche Abgaben",
					sign: 1,
					block: "ordinary_income",
					total: false,
					plain_de: "Steuern",
					plain_en: "Taxes",
					slug_de: "steuern",
					slug_en: "taxes",
					amount_eur: amount,
					has_drilldown: true,
					breakdown_source: "unit_accounts",
					accounts: [
						{
							unit_slug: "unit-611",
							unit_code: "6.1.1",
							unit_name: "Steuern",
							row: 1,
							item: "4021000",
							label: "Gemeindeanteil Einkommenssteuer",
							display_label: "Gemeindeanteil Einkommenssteuer",
							label_truncated: false,
							cash_effect: null,
							cash_effect_code: null,
							chart_source: null,
							amount_eur: amount,
							page: 367,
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
						printed_row_eur: amount,
						gap_eur: 0,
						unreported_count: 0,
					},
					sources: [],
					tax_overview_source: null,
					netted_accounts: [],
					course_accounts: [
						{
							key: "item:4021000",
							item: "4021000",
							label: "Gemeindeanteil Einkommenssteuer",
							display_label: "Gemeindeanteil Einkommenssteuer",
							label_truncated: false,
							amount_eur: amount,
						},
					],
					dropped_course_accounts: [],
					cash_effect_dominance: null,
					dropped_original_total_eur: null,
				},
			],
			drilldown_slugs_en: ["taxes"],
			general_finance_unit_slugs: ["unit-611"],
			levies: null,
		},
		planned: null,
	});
	const incomeByYear = new Map([
		[2019, mkIncome(2019, "plan", 4_200_000)],
		[2020, mkIncome(2020, "plan", 4_400_000)],
		[2021, mkIncome(2021, "actual", 4_522_976)],
		[2023, mkIncome(2023, "plan", 5_106_400)],
	]);
	const incomeCourse = prepareIncomeKindItemsCourse({
		slugEn: "taxes",
		kindRef: { row: 1, label: "Steuern", slug_de: "steuern", slug_en: "taxes" },
		kindLabel: "Steuern",
		fiscalYear: 2023,
		budget,
		incomeByYear,
		locale: "de",
	});
	assert.deepEqual(
		incomeCourse.years.map((y) => [y.year, y.basis]),
		[
			[2019, "plan"],
			[2020, "plan"],
			[2021, "actual"],
			[2023, "plan"],
		],
		"F3: prepareIncomeKindItemsCourse must include 2019 & 2020 from detailed plan 2020, marked honestly as plan",
	);
});

test("F4 (unit): switching from lump unit to detailed accounts on an items topic does not trigger false composition change", () => {
	const kreisToml = `
[[topics]]
id = "kreisumlage"
name_de = "Kreisumlage und andere Umlagen"
name_en = "District levy and other levies"
measure = "expenses"
codes = ["6.1.1"]
unit_names = []
items = ["Umlage"]
`;

	const makeTree = (year, role, expenses) =>
		indexLensTree({
			lens: "task",
			plan_year: year,
			nodes: [
				{
					id: "root",
					parent: null,
					kind: "root",
					label: "Gesamthaushalt",
					code: null,
					unit: null,
					figures: makeFigures(year, role, expenses),
				},
				{
					id: "unit-611",
					parent: "root",
					kind: "unit",
					label: "Steuern, allgemeine Zuweisungen, allgemeine Umlagen",
					code: "6.1.1",
					unit: {
						slug: `unit-611-${year}`,
						level: "Produktgruppe",
						key: "611",
						code: "6.1.1",
						name: "Steuern, allgemeine Zuweisungen, allgemeine Umlagen",
					},
					figures: makeFigures(year, role, expenses),
				},
			],
		});

	const budget = {
		release: { label: "test", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plans: [2021, 2020].map((py) => ({
			plan_year: py,
			document: {
				plan_year: py,
				kind: "budget_plan",
				title: `Haushaltsplan ${py}`,
				official_url: "https://example.invalid/plan.pdf",
				sha256: `0000${py}`,
				pages: 100,
				fetched_at: "2026-01-01T00:00:00Z",
				tables: 10,
				held_back: 0,
				held_back_tables: [],
			},
			units: 1,
			totals: [],
		})),
		years: [
			{
				fiscal_year: 2020,
				status: "actual",
				best: { plan_year: 2020, role: "actual", totals: makeFigures(2020, "actual", 4_200_000)[0] },
				planned: null,
			},
			{
				fiscal_year: 2021,
				status: "actual",
				best: { plan_year: 2021, role: "actual", totals: makeFigures(2021, "actual", 4_173_467)[0] },
				planned: null,
			},
		],
	};

	const taskTreesByPlanYear = new Map([
		[2020, makeTree(2020, "actual", 4_200_000)],
		[2021, makeTree(2021, "actual", 4_173_467)],
	]);

	// 2020 has no detailed accounts (lump unit only); 2021 has detailed levy accounts.
	const detailsByPlanYear = new Map([
		[2020, new Map()],
		[
			2021,
			new Map([
				[
					"unit-611-2021",
					enrichUnitDetail({
						unit: { slug: "unit-611-2021", level: "Produkt", key: "61100", code: "6.1.1", name: "Steuern" },
						tables: [
							{
								statement: "result",
								detailed: true,
								columns: [{ fiscal_year: 2021, role: "actual" }],
								lines: [
									{ row: 15, item: "5372000", label: "Kreisumlage", page: 367, amounts: [4_018_963] },
									{ row: 15, item: "5341000", label: "Gewerbesteuerumlage", page: 367, amounts: [154_504] },
								],
							},
						],
					}),
				],
			]),
		],
	]);

	const kreisTopic = buildSyntheticTopicsList({
		topicsToml: kreisToml,
		budget,
		taskTreesByPlanYear,
		detailsByPlanYear,
	}).topics[0];
	const model = prepareTopicYears(kreisTopic, "de", "6");
	assert.equal(
		model.hasCompositionChange,
		false,
		"F4: gaining account detail on an items topic must NOT trigger a false composition change",
	);
	assert.equal(model.rows.find((r) => r.year === 2021)?.compositionChanged, false);
	assert.equal(model.coreUnavailableNote, null);
});

test("F6 (unit): TopicYearRow exposes explicit bestBasis and localized bestBasisLabel for best-basis columns", () => {
	const topicsToml = `
[[topics]]
id = "feuerwehr"
name_de = "Feuerwehr"
name_en = "Fire brigade"
measure = "expenses"
codes = ["1.2.6"]
unit_names = []
`;

	const budget = {
		release: { label: "test", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plans: [2026, 2024].map((py) => ({
			plan_year: py,
			document: {
				plan_year: py,
				kind: "budget_plan",
				title: `Haushaltsplan ${py}`,
				official_url: "https://example.invalid/plan.pdf",
				sha256: `0000${py}`,
				pages: 100,
				fetched_at: "2026-01-01T00:00:00Z",
				tables: 10,
				held_back: 0,
				held_back_tables: [],
			},
			units: 1,
			totals: [],
		})),
		years: [
			{
				fiscal_year: 2024,
				status: "actual",
				best: { plan_year: 2024, role: "actual", totals: makeFigures(2024, "actual", 500_000, 50_000)[0] },
				planned: { plan_year: 2024, role: "plan", totals: makeFigures(2024, "plan", 480_000, 40_000)[0] },
			},
			{
				fiscal_year: 2026,
				status: "plan",
				best: { plan_year: 2026, role: "plan", totals: makeFigures(2026, "plan", 600_000, 60_000)[0] },
				planned: { plan_year: 2026, role: "plan", totals: makeFigures(2026, "plan", 600_000, 60_000)[0] },
			},
			{
				fiscal_year: 2027,
				status: "planning",
				best: { plan_year: 2026, role: "planning", totals: makeFigures(2027, "planning", 620_000, 60_000)[0] },
				planned: null,
			},
		],
	};

	const taskTreesByPlanYear = new Map([
		[
			2024,
			indexLensTree({
				lens: "task",
				plan_year: 2024,
				nodes: [
					{
						id: "root",
						parent: null,
						kind: "root",
						label: "Gesamthaushalt",
						code: null,
						unit: null,
						figures: [...makeFigures(2024, "actual", 500_000, 50_000), ...makeFigures(2024, "plan", 480_000, 40_000)],
					},
					{
						id: "g-1-2-6",
						parent: "root",
						kind: "group",
						label: "Brandschutz",
						code: "1.2.6",
						unit: null,
						figures: [...makeFigures(2024, "actual", 500_000, 50_000), ...makeFigures(2024, "plan", 480_000, 40_000)],
					},
				],
			}),
		],
		[
			2026,
			indexLensTree({
				lens: "task",
				plan_year: 2026,
				nodes: [
					{
						id: "root",
						parent: null,
						kind: "root",
						label: "Gesamthaushalt",
						code: null,
						unit: null,
						figures: [...makeFigures(2026, "plan", 600_000, 60_000), ...makeFigures(2027, "planning", 620_000, 60_000)],
					},
					{
						id: "g-1-2-6",
						parent: "root",
						kind: "group",
						label: "Brandschutz",
						code: "1.2.6",
						unit: null,
						figures: [...makeFigures(2026, "plan", 600_000, 60_000), ...makeFigures(2027, "planning", 620_000, 60_000)],
					},
				],
			}),
		],
	]);

	const topic = buildSyntheticTopicsList({ topicsToml, budget, taskTreesByPlanYear }).topics[0];
	const de = prepareTopicYears(topic, "de", "1");
	assert.equal(de.rows.find((r) => r.year === 2024)?.bestBasis, "actual");
	assert.equal(de.rows.find((r) => r.year === 2024)?.bestBasisLabel, "vorl. Ergebnis");
	assert.equal(de.rows.find((r) => r.year === 2026)?.bestBasis, "plan");
	assert.equal(de.rows.find((r) => r.year === 2026)?.bestBasisLabel, "geplant");
	assert.equal(de.rows.find((r) => r.year === 2027)?.bestBasis, "planning");
	assert.equal(de.rows.find((r) => r.year === 2027)?.bestBasisLabel, "Finanzplanung");

	const en = prepareTopicYears(topic, "en", "1");
	assert.equal(en.rows.find((r) => r.year === 2024)?.bestBasisLabel, "prov. result");
	assert.equal(en.rows.find((r) => r.year === 2026)?.bestBasisLabel, "planned");
	assert.equal(en.rows.find((r) => r.year === 2027)?.bestBasisLabel, "financial planning");
});

// ---------------------------------------------------------------------------
// 4. Regression tests for review_2 findings F1–F4
// ---------------------------------------------------------------------------

test("review_2 F1 (unit): backend topic parts and prepareTopicExplorer omit 0 € parts while keeping unreported (null) parts", () => {
	const topicsToml = `
[[topics]]
id = "baden-und-schwimmen"
name_de = "Baden und Schwimmen"
name_en = "Swimming and bathing"
measure = "expenses"
codes = []
unit_names = ["Strandbad", "Badeanstalten", "Hallenbad"]
`;

	const tree = indexLensTree({
		lens: "task",
		plan_year: 2024,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: makeFigures(2024, "actual", 100_000, 20_000),
			},
			{
				id: "area-4",
				parent: "root",
				kind: "area",
				label: "Gesundheit und Sport",
				code: "4",
				unit: null,
				figures: makeFigures(2024, "actual", 100_000, 20_000),
			},
			{
				id: "unit-active",
				parent: "area-4",
				kind: "unit",
				label: "Strandbad am Dieksee",
				code: "1.1.1.82",
				unit: {
					slug: "produktbudget-430104",
					level: "Produktbudget",
					key: "430104",
					code: "1.1.1.82",
					name: "Strandbad am Dieksee",
				},
				figures: makeFigures(2024, "actual", 100_000, 0),
			},
			{
				// Future replacement placeholder unit with 0 € expenses and 0 € income (NOT a forwarding label).
				id: "unit-placeholder-zero",
				parent: "area-4",
				kind: "unit",
				label: "Strandbad am Dieksee",
				code: "4.2.4",
				unit: {
					slug: "produktbudget-440104",
					level: "Produktbudget",
					key: "440104",
					code: "4.2.4",
					name: "Strandbad am Dieksee",
				},
				figures: makeFigures(2024, "actual", 0, 0),
			},
			{
				// Unit with 0 € expenses but 20,000 € own income: must contribute to totalIncome but not render as a 0 € expense row.
				id: "unit-zero-exp-income",
				parent: "area-4",
				kind: "unit",
				label: "Sonstige Badeanstalten",
				code: "4.2.4",
				unit: {
					slug: "produktbudget-424100",
					level: "Produktbudget",
					key: "424100",
					code: "4.2.4",
					name: "Sonstige Badeanstalten",
				},
				figures: makeFigures(2024, "actual", 0, 20_000),
			},
			{
				// Unreported unit (null expenses): must stay visible as "nicht ausgewiesen".
				id: "unit-unreported",
				parent: "area-4",
				kind: "unit",
				label: "Hallenbad",
				code: "4.2.4",
				unit: {
					slug: "produktbudget-424200",
					level: "Produktbudget",
					key: "424200",
					code: "4.2.4",
					name: "Hallenbad",
				},
				figures: makeFigures(2024, "actual", null, null),
			},
		],
	});

	const budget2024 = {
		release: { label: "test", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plans: [
			{
				plan_year: 2024,
				document: {
					plan_year: 2024,
					kind: "budget_plan",
					title: "P",
					official_url: "https://example.invalid/p.pdf",
					sha256: "0001",
					pages: 1,
					fetched_at: "2026-01-01T00:00:00Z",
					tables: 1,
					held_back: 0,
					held_back_tables: [],
				},
				units: 4,
				totals: [],
			},
		],
		years: [
			{
				fiscal_year: 2024,
				status: "actual",
				best: { plan_year: 2024, role: "actual", totals: makeFigures(2024, "actual", 100_000, 20_000)[0] },
				planned: null,
			},
		],
	};
	const topic = buildSyntheticTopicsList({
		topicsToml,
		budget: budget2024,
		taskTreesByPlanYear: new Map([[2024, tree]]),
	}).topics[0];
	const y2024 = findTopicYear(topic, 2024);
	assert.ok(y2024);
	assert.equal(y2024.amount_eur, 100_000, "expenses total stays 100,000 €");
	assert.equal(y2024.own_income_eur, 20_000, "own income total preserves unit with 0 € expenses and 20,000 € income");
	assert.ok(
		!y2024.parts.some((p) => p.id === "unit-placeholder-zero"),
		"review_2 F1: 0 € / 0 € placeholder unit must be omitted by backend topic resolution",
	);

	const explorer = prepareTopicExplorer(topic, y2024, tree, 2024, "de", true);
	assert.ok(
		!explorer.rows.some((r) => /^0\s*€$/.test(r.amountExact) || /^0,0\s*%$/.test(r.shareLabel)),
		`review_2 F1: prepareTopicExplorer must never render a 0 € / 0,0 % row (got: ${explorer.rows.map((r) => `${r.label}: ${r.amountExact} (${r.shareLabel})`).join("; ")})`,
	);
	assert.ok(
		explorer.rows.some((r) => r.id === "unit-active" && /^100\.000\s*€$/.test(r.amountExact)),
		"active unit remains listed with exact amount",
	);
	assert.ok(
		explorer.rows.some((r) => r.id === "unit-unreported" && r.reported === false),
		"unreported (null) unit stays listed as nicht ausgewiesen",
	);
});

test("review_2 F2 (unit): real Malente steuern items do not pull 4565000 Nachzahlungszinsen Gewerbesteuer in as a tax", async () => {
	const realToml = await readFile(path.join(repoRoot, "instances/malente/topics.toml"), "utf8");

	const tree2020 = indexLensTree({
		lens: "task",
		plan_year: 2020,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: makeFigures(2019, "previous_plan", 0, 12_393_900),
			},
			{
				id: "unit-611",
				parent: "root",
				kind: "unit",
				label: "Steuern, allgemeine Zuweisungen, allgemeine Umlagen",
				code: "6.1.1",
				unit: {
					slug: "produktgruppe-611",
					level: "Produktgruppe",
					key: "611",
					code: "6.1.1",
					name: "Steuern, allgemeine Zuweisungen, allgemeine Umlagen",
				},
				figures: makeFigures(2019, "previous_plan", 0, 12_393_900),
			},
		],
	});

	// Plan 2020 unit 611 real 2019 previous_plan lines including row 7 account 4565000 "Nachzahlungszinsen Gewerbesteuer".
	const detail2020 = {
		unit: {
			slug: "produktgruppe-611",
			level: "Produktgruppe",
			key: "611",
			code: "6.1.1",
			name: "Steuern, allgemeine Zuweisungen, allgemeine Umlagen",
		},
		tables: [
			{
				statement: "result",
				detailed: true,
				columns: [{ fiscal_year: 2019, role: "previous_plan" }],
				lines: [
					{ row: 1, item: "4011000", label: "Grundsteuer A", page: 296, amounts: [75_600] },
					{ row: 1, item: "4012000", label: "Grundsteuer B", page: 296, amounts: [1_820_900] },
					{ row: 1, item: "4013000", label: "Gewerbesteuer", page: 296, amounts: [1_600_000] },
					{ row: 1, item: "4021000", label: "Gemeindeanteil Einkommenssteuer", page: 296, amounts: [4_297_900] },
					{ row: 1, item: "4022000", label: "Gemeindeanteil Umsatzsteuer", page: 296, amounts: [593_100] },
					{ row: 2, item: "4111000", label: "Schlüsselzuweisung vom Land", page: 296, amounts: [3_998_200] },
					{ row: 7, item: "4565000", label: "Nachzahlungszinsen Gewerbesteuer", page: 296, amounts: [5_000] },
					{ row: 2, item: "4131000", label: "Zuweisungen für übergemeindliche Aufgaben", page: 296, amounts: [3_200] },
				],
			},
		],
	};

	const budget2019 = {
		release: { label: "test", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "010550028028", name: "Malente" },
		plans: [
			{
				plan_year: 2020,
				document: {
					plan_year: 2020,
					kind: "budget_plan",
					title: "P",
					official_url: "https://example.invalid/p.pdf",
					sha256: "0001",
					pages: 1,
					fetched_at: "2026-01-01T00:00:00Z",
					tables: 1,
					held_back: 0,
					held_back_tables: [],
				},
				units: 1,
				totals: [],
			},
		],
		years: [
			{
				fiscal_year: 2019,
				status: "plan",
				best: { plan_year: 2020, role: "previous_plan", totals: makeFigures(2019, "previous_plan", 0, 12_393_900)[0] },
				planned: {
					plan_year: 2020,
					role: "previous_plan",
					totals: makeFigures(2019, "previous_plan", 0, 12_393_900)[0],
				},
			},
		],
	};
	const steuernTopic = buildSyntheticTopicsList({
		topicsToml: realToml,
		budget: budget2019,
		taskTreesByPlanYear: new Map([[2020, tree2020]]),
		detailsByPlanYear: new Map([[2020, new Map([["produktgruppe-611", enrichUnitDetail(detail2020)]])]]),
	}).topics.find((tp) => tp.id === "steuern");
	assert.ok(steuernTopic, "real topics.toml must define steuern");
	const extracted = findTopicYear(steuernTopic, 2019)?.accounts;
	assert.ok(extracted);
	assert.ok(
		extracted.entries.some((e) => e.item === "4013000" && e.amount_eur === 1_600_000),
		"4013000 Gewerbesteuer must be listed individually",
	);
	assert.ok(
		!extracted.entries.some((e) => e.item === "4565000" || /Nachzahlungszinsen/i.test(e.label)),
		`review_2 F2: 4565000 Nachzahlungszinsen Gewerbesteuer must NOT be matched as an individual tax (entries: ${extracted.entries.map((e) => `${e.item} ${e.label}`).join(", ")})`,
	);
	const other = extracted.entries.find((e) => e.is_other_group);
	assert.equal(other?.amount_eur, 8_200, "4565000 (5,000 €) and 4131000 (3,200 €) must land together in Sonstige");
});

test("review_2 F4 (unit): negative subsidy (income > expenses) renders plain-language surplus word in table and sets hasNegativeSubsidy", () => {
	const topicsToml = `
[[topics]]
id = "tourismus-und-kur"
name_de = "Tourismus und Kur"
name_en = "Tourism and spa"
measure = "expenses"
codes = ["5.7.5"]
unit_names = []
`;

	const makeTourTree = (year, role, expenses, income) =>
		indexLensTree({
			lens: "task",
			plan_year: year,
			nodes: [
				{
					id: "root",
					parent: null,
					kind: "root",
					label: "Gesamthaushalt",
					code: null,
					unit: null,
					figures: makeFigures(year, role, expenses, income),
				},
				{
					id: "group-5-7-5",
					parent: "root",
					kind: "group",
					label: "Wirtschaftsförderung / Tourismus",
					code: "5.7.5",
					unit: null,
					figures: makeFigures(year, role, expenses, income),
				},
			],
		});

	const budget = {
		release: { label: "test", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plans: [2026, 2024].map((py) => ({
			plan_year: py,
			document: {
				plan_year: py,
				kind: "budget_plan",
				title: `Haushaltsplan ${py}`,
				official_url: "https://example.invalid/plan.pdf",
				sha256: `0000${py}`,
				pages: 100,
				fetched_at: "2026-01-01T00:00:00Z",
				tables: 10,
				held_back: 0,
				held_back_tables: [],
			},
			units: 1,
			totals: [],
		})),
		years: [
			{
				fiscal_year: 2024,
				status: "actual",
				best: { plan_year: 2024, role: "actual", totals: makeFigures(2024, "actual", 951_059, 1_011_247)[0] },
				planned: null,
			},
			{
				fiscal_year: 2026,
				status: "plan",
				best: { plan_year: 2026, role: "plan", totals: makeFigures(2026, "plan", 1_100_000, 900_000)[0] },
				planned: { plan_year: 2026, role: "plan", totals: makeFigures(2026, "plan", 1_100_000, 900_000)[0] },
			},
		],
	};

	const taskTreesByPlanYear = new Map([
		[2024, makeTourTree(2024, "actual", 951_059, 1_011_247)],
		[2026, makeTourTree(2026, "plan", 1_100_000, 900_000)],
	]);
	const topic = buildSyntheticTopicsList({ topicsToml, budget, taskTreesByPlanYear }).topics[0];

	const de = prepareTopicYears(topic, "de", "5");
	const row2024De = de.rows.find((r) => r.year === 2024);
	assert.equal(de.hasNegativeSubsidy, true, "review_2 F4: model must flag hasNegativeSubsidy when income > expenses");
	assert.ok(
		row2024De?.bestSubsidyExact?.includes("Überschuss"),
		`review_2 F4: negative subsidy in DE table must carry plain-language surplus word (got "${row2024De?.bestSubsidyExact}")`,
	);
	assert.ok(
		!de.rows.find((r) => r.year === 2026)?.bestSubsidyExact?.includes("Überschuss"),
		"positive subsidy must not carry surplus word",
	);

	const en = prepareTopicYears(topic, "en", "5");
	const row2024En = en.rows.find((r) => r.year === 2024);
	assert.equal(en.hasNegativeSubsidy, true);
	assert.ok(
		row2024En?.bestSubsidyExact?.includes("surplus"),
		`review_2 F4: negative subsidy in EN table must carry plain-language surplus word (got "${row2024En?.bestSubsidyExact}")`,
	);

	// CSV keeps raw numeric -60188 for spreadsheet usability.
	const csv = decodeURIComponent(de.csvHref.replace(/^data:text\/csv;charset=utf-8,/, ""));
	assert.ok(csv.includes("-60188"), "CSV must keep exact numeric -60188");
});

test("hh-arch-topics Req 6: equal-name topic parts in chart keep distinguishing qualifier readable (never both cut to identical prefix)", () => {
	const topicsToml = `
[[topics]]
id = "baden-und-schwimmen"
name_de = "Baden und Schwimmen"
name_en = "Swimming and bathing"
measure = "expenses"
codes = []
unit_names = ["Strandbad"]
`;

	const tree = indexLensTree({
		lens: "task",
		plan_year: 2026,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: makeFigures(2026, "plan", 1_000_000, 100_000),
			},
			{
				id: "area-4",
				parent: "root",
				kind: "area",
				label: "Gesundheit und Sport",
				code: "4",
				unit: null,
				figures: makeFigures(2026, "plan", 200_000, 10_000),
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Innere Verwaltung",
				code: "1",
				unit: null,
				figures: makeFigures(2026, "plan", 300_000, 0),
			},
			{
				id: "u-op",
				parent: "area-4",
				kind: "unit",
				label: "Strandbad am Dieksee",
				code: "4.2.4.01",
				unit: {
					slug: "produktbudget-440104",
					level: "Produktbudget",
					key: "440104",
					name: "Strandbad am Dieksee",
					code: "4.2.4.01",
					is_whole_budget: false,
				},
				figures: makeFigures(2026, "plan", 120_000, 10_000),
			},
			{
				id: "u-bldg",
				parent: "area-1",
				kind: "unit",
				label: "Strandbad am Dieksee",
				code: "1.1.1.04",
				unit: {
					slug: "produktbudget-430120",
					level: "Produktbudget",
					key: "430120",
					name: "Strandbad am Dieksee",
					code: "1.1.1.04",
					is_whole_budget: false,
					building_for: "produktbudget-440104",
				},
				figures: makeFigures(2026, "plan", 80_000, 0),
			},
		],
	});

	const budget2026 = {
		release: { label: "test", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plans: [
			{
				plan_year: 2026,
				document: {
					plan_year: 2026,
					kind: "budget_plan",
					title: "P",
					official_url: "https://example.invalid/p.pdf",
					sha256: "0001",
					pages: 1,
					fetched_at: "2026-01-01T00:00:00Z",
					tables: 1,
					held_back: 0,
					held_back_tables: [],
				},
				units: 2,
				totals: [],
			},
		],
		years: [
			{
				fiscal_year: 2026,
				status: "plan",
				best: { plan_year: 2026, role: "plan", totals: makeFigures(2026, "plan", 1_000_000, 100_000)[0] },
				planned: { plan_year: 2026, role: "plan", totals: makeFigures(2026, "plan", 1_000_000, 100_000)[0] },
			},
		],
	};
	const topic = buildSyntheticTopicsList({
		topicsToml,
		budget: budget2026,
		taskTreesByPlanYear: new Map([[2026, tree]]),
	}).topics[0];
	const y2026 = findTopicYear(topic, 2026);
	assert.ok(y2026);
	const explorerDe = prepareTopicExplorer(topic, y2026, tree, 2026, "de", false);
	assert.equal(explorerDe.segments.length, 2);
	const [s1, s2] = explorerDe.segments;
	assert.notEqual(
		s1.shortLabel,
		s2.shortLabel,
		`Req 6: two equal-name topic parts must not truncate to the same shortLabel (both "${s1.shortLabel}")`,
	);
	assert.ok(
		explorerDe.segments.some((s) => s.shortLabel.includes("Gebäude")),
		`Req 6: building part shortLabel must keep "Gebäude" readable (got ${JSON.stringify(explorerDe.segments.map((s) => s.shortLabel))})`,
	);
	assert.ok(
		explorerDe.segments.some((s) => s.shortLabel.includes("Gesundheit")),
		`Req 6: operating part shortLabel must keep "Gesundheit" readable (got ${JSON.stringify(explorerDe.segments.map((s) => s.shortLabel))})`,
	);

	const explorerEn = prepareTopicExplorer(topic, y2026, tree, 2026, "en", false);
	assert.equal(explorerEn.segments.length, 2);
	assert.notEqual(explorerEn.segments[0].shortLabel, explorerEn.segments[1].shortLabel);
	assert.ok(explorerEn.segments.some((s) => s.shortLabel.includes("Building")));
	assert.ok(explorerEn.segments.some((s) => s.shortLabel.includes("Gesundheit")));

	// Review 1 M2: topic spanning area 1 (Innere Verwaltung) and area 4 (Gesundheit und Sport)
	// must carry slot "neutral" in both the directory and the topic year chart.
	assert.equal(
		topicYearColorSlot(topic, y2026, tree),
		"neutral",
		"M2: multi-area topic must use neutral colour slot, never the largest part's area slot",
	);
	const dir = prepareDirectory({
		taskIndex: tree,
		deptIndex: null,
		col: { fiscalYear: 2026, role: "plan" },
		fiscalYear: 2026,
		locale: "de",
		topics: [topic],
	});
	const dirTopic = dir.topics.find((tp) => tp.id === "baden-und-schwimmen");
	assert.ok(dirTopic);
	assert.equal(dirTopic.colorSlot, "neutral", "M2: directory swatch for a multi-area topic must be neutral");
});

test("review_2 L1 & L2: income topic without accounts keeps income slot, and non-colliding ring labels keep base truncation", () => {
	const tree = indexLensTree({
		lens: "task",
		plan_year: 2020,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: makeFigures(2020, "actual", 1_000_000, 1_500_000),
			},
			{
				id: "area-6",
				parent: "root",
				kind: "area",
				label: "Zentrale Finanzleistungen",
				code: "6",
				unit: null,
				figures: makeFigures(2020, "actual", 100_000, 1_500_000),
			},
			{
				id: "unit-611",
				parent: "area-6",
				kind: "unit",
				label: "Steuern, allgemeine Zuweisungen, allgemeine Umlagen",
				code: "6.1.1",
				unit: {
					slug: "produktbudget-61100",
					level: "Produktbudget",
					key: "61100",
					name: "Steuern, allgemeine Zuweisungen, allgemeine Umlagen",
					code: "6.1.1",
					is_whole_budget: false,
				},
				figures: makeFigures(2020, "actual", 100_000, 1_500_000),
			},
			{
				id: "area-3",
				parent: "root",
				kind: "area",
				label: "Soziales und Jugend",
				code: "3",
				unit: null,
				figures: makeFigures(2020, "actual", 900_000, 0),
			},
			{
				id: "unit-365",
				parent: "area-3",
				kind: "unit",
				label: "Tageseinrichtungen für Kinder",
				code: "3.6.5",
				unit: {
					slug: "produktbudget-36501",
					level: "Produktbudget",
					key: "36501",
					name: "Tageseinrichtungen für Kinder",
					code: "3.6.5",
					is_whole_budget: false,
				},
				figures: makeFigures(2020, "actual", 900_000, 0),
			},
		],
	});
	const budget2020 = {
		release: { label: "test", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plans: [
			{
				plan_year: 2020,
				document: {
					plan_year: 2020,
					kind: "budget_plan",
					title: "P2020",
					official_url: "https://example.invalid/p2020.pdf",
					sha256: "0020",
					pages: 1,
					fetched_at: "2026-01-01T00:00:00Z",
					tables: 1,
					held_back: 0,
					held_back_tables: [],
				},
				units: 2,
				totals: [],
			},
		],
		years: [
			{
				fiscal_year: 2020,
				status: "actual",
				best: { plan_year: 2020, role: "actual", totals: makeFigures(2020, "actual", 1_000_000, 1_500_000)[0] },
				planned: null,
			},
		],
	};
	const toml = `
[[topics]]
id = "steuern"
name_de = "Steuern"
name_en = "Taxes"
measure = "income"
codes = ["6.1.1"]

[[topics]]
id = "kitas"
name_de = "Kitas"
name_en = "Childcare"
measure = "expenses"
codes = ["3.6.5"]
`;
	const built = buildSyntheticTopicsList({
		topicsToml: toml,
		budget: budget2020,
		taskTreesByPlanYear: new Map([[2020, tree]]),
	});

	// L1: income topic with no accounts breakdown (2019/2020) must use income colour slot ("8"), not area slot ("6").
	const taxTopic = built.topics.find((tp) => tp.id === "steuern");
	assert.ok(taxTopic);
	const taxY = findTopicYear(taxTopic, 2020);
	assert.ok(taxY);
	const taxExp = prepareTopicExplorer(taxTopic, taxY, tree, 2020, "de", true);
	assert.equal(taxExp.rows.length, 1);
	assert.equal(taxExp.rows[0].colorSlot, "8", "L1: income topic rows without accounts must use income slot");
	assert.equal(taxExp.segments[0].colorSlot, "8", "L1: income topic ring segments must use income slot");

	// Brief 4 (replaces old L2 24-char mid-word slice): topic ring labels use the two-line room before cutting.
	const kitaTopic = built.topics.find((tp) => tp.id === "kitas");
	assert.ok(kitaTopic);
	const kitaY = findTopicYear(kitaTopic, 2020);
	assert.ok(kitaY);
	const kitaExp = prepareTopicExplorer(kitaTopic, kitaY, tree, 2020, "de", true);
	assert.equal(
		kitaExp.segments[0].shortLabel,
		"Tageseinrichtungen für Kinder",
		`Brief 4: topic ring label must stay uncut when two-line room fits, got "${kitaExp.segments[0].shortLabel}"`,
	);
	assert.equal(
		taxExp.segments[0].shortLabel,
		"Steuern, allgemeine Zuweisungen, allgemeine Umlagen",
		`Brief 4: topic ring label must stay uncut when two-line room fits, got "${taxExp.segments[0].shortLabel}"`,
	);
});
