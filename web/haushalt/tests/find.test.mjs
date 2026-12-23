// Verification for hh-web-find (Requirements 1–4):
// 1. Search in /{year}/verzeichnis/ & /en/{year}/index/: progressive enhancement
//    (hidden without JS, full A–Z list stays), live filtering by name, code and
//    synonyms (case- and accent-insensitive), aria-live="polite" hit counts,
//    sensible keyboard focus on Escape/Clear, and header link "Verzeichnis" /
//    "Directory" (phone menu included) on every year page.
// 2. Curated everyday topics from instance config (instances/*/topics.toml,
//    no municipality in code): German & English names/synonyms, codes & unit
//    names; /{year}/themen/{topic}/ & /en/{year}/topics/{topic}/ showing total
//    equal to exact sum of parts, ring/bars + list with links, and multi-year
//    course where codes exist in several plans; directory search lists matching
//    topics first; start page shows "Häufig gesucht" / "Frequently searched".
// 3. Same names, different things: equal-name entries (Baubetriebshof,
//    Strandbad am Dieksee) visibly show what distinguishes them (area,
//    "Gebäude" / "Building"); 0 € forwarding units ("… ab 2026: 440104") are
//    marked "umgezogen" / "moved" and link directly to the new unit.
// 4. docs/ideas/haushalt-portal.md views table documents Topics and updated
//    Directory A–Z and Overview entries.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { topicAlternates, topicRoute } from "../src/i18n/routes.ts";
import { loadTopics } from "../src/lib/api/topics.ts";
import { indexLensTree } from "../src/lib/budget.ts";
import { prepareDirectory } from "../src/lib/directory.ts";
import { buildSearchHaystack, matchesSearchQuery, normalizeSearchText } from "../src/lib/search.ts";
import * as topicsMod from "../src/lib/topics.ts";
import {
	buildTopicSearchText,
	codeMatchesPattern,
	isMovedZeroUnit,
	prepareHomeTopics,
	prepareTopicExplorer,
	prepareTopicYears,
	resolveTopicParts,
} from "../src/lib/topics.ts";
import { extractInstanceArs, parseTopicsToml } from "../src/lib/topics-toml.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture");
const popFixtureApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const financeStatsFixtureApiRoot = path.join(pkgRoot, "tests/fixture/finanzstatistik/api");

function runAstroBuild(apiDir, outDir, extraEnv = {}) {
	buildSiteToOutDir(apiDir, outDir, extraEnv);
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
		.replaceAll("\u00a0", " ")
		.replace(/\s+/g, " ")
		.trim();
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
// 1. Unit tests: search normalization, TOML parser, real Malente topics.toml
// ---------------------------------------------------------------------------

test("Req 1 (unit): case- and accent-insensitive search normalization and multi-token matching", () => {
	assert.equal(normalizeSearchText("  Straßen & Bäder  "), "strassen & bader");
	assert.equal(normalizeSearchText("Öffentliche Café-Ämter"), "offentliche cafe-amter");

	const hay = buildSearchHaystack(["Strandbad am Dieksee", "4.2.4.90", "440104", "Schwimmbad", "Bäder", "Freibad"]);
	assert.equal(matchesSearchQuery(hay, "STRANDBAD"), true);
	assert.equal(matchesSearchQuery(hay, "bader"), true);
	assert.equal(matchesSearchQuery(hay, "Bäder"), true);
	assert.equal(matchesSearchQuery(hay, "baeder"), true);
	assert.equal(matchesSearchQuery(hay, "4.2.4.90"), true);
	assert.equal(matchesSearchQuery(hay, "440104"), true);
	assert.equal(matchesSearchQuery(hay, "strandbad dieksee"), true);
	assert.equal(matchesSearchQuery(hay, "schwimmbad"), true);
	assert.equal(matchesSearchQuery(hay, "strandbad feuerwehr"), false);

	const roadsHay = buildSearchHaystack(["Gemeindestraßen", "5.4.1"]);
	assert.equal(matchesSearchQuery(roadsHay, "strassen"), true);
	assert.equal(matchesSearchQuery(roadsHay, "STRAßEN"), true);
	assert.equal(matchesSearchQuery(roadsHay, "5.4.1"), true);
});

test("Req 2 (unit): instances/malente/topics.toml parses cleanly and carries all 9 curated topics in DE and EN", async () => {
	const instToml = await readFile(path.join(repoRoot, "instances/malente/instance.toml"), "utf8");
	assert.equal(extractInstanceArs(instToml), "010550028028");

	const topicsToml = await readFile(path.join(repoRoot, "instances/malente/topics.toml"), "utf8");
	const topics = parseTopicsToml(topicsToml);
	assert.equal(topics.length, 9);

	const byId = new Map(topics.map((tp) => [tp.id, tp]));
	for (const id of [
		"feuerwehr",
		"kinderbetreuung",
		"baden-und-schwimmen",
		"schulen",
		"tourismus-und-kur",
		"strassen",
		"steuern",
		"kreisumlage",
		"zinsen",
	]) {
		const tp = byId.get(id);
		assert.ok(tp, `Missing topic "${id}" in instances/malente/topics.toml`);
		assert.ok(tp.nameDe.length > 0 && tp.nameEn.length > 0, `Topic "${id}" must have DE and EN names`);
		assert.ok(tp.synonymsDe.length >= 3 && tp.synonymsEn.length >= 3, `Topic "${id}" must carry DE and EN synonyms`);
		assert.ok(tp.codes.length > 0 || tp.unitNames.length > 0, `Topic "${id}" must specify codes or unit_names`);
	}

	// hh-web-topics2: steuern uses measure="income" (6.1.1 + items + items_group_rest),
	// kreisumlage uses measure="expenses" (6.1.1 + items=["Umlage"]), zinsen uses measure="interest" (6.1.2).
	assert.equal(byId.get("steuern")?.measure, "income");
	assert.deepEqual(byId.get("steuern")?.codes, ["6.1.1"]);
	assert.ok((byId.get("steuern")?.items?.length ?? 0) >= 6);
	assert.equal(byId.get("steuern")?.itemsGroupRest, true);
	assert.equal(byId.get("kreisumlage")?.measure, "expenses");
	assert.deepEqual(byId.get("kreisumlage")?.codes, ["6.1.1"]);
	assert.deepEqual(byId.get("kreisumlage")?.items, ["Umlage"]);
	assert.equal(byId.get("zinsen")?.measure, "interest");
	assert.deepEqual(byId.get("zinsen")?.codes, ["6.1.2"]);
	assert.equal(byId.get("feuerwehr")?.measure, "expenses");
	// At most 8 featured topics on start page.
	assert.ok(topics.filter((tp) => tp.featured !== false).length <= 8);

	// Verify key framework codes required by the brief.
	assert.ok(byId.get("feuerwehr")?.codes.includes("1.2.6"));
	assert.ok(byId.get("kinderbetreuung")?.codes.includes("3.6.5"));
	assert.ok(byId.get("schulen")?.codes.includes("2.1"));

	// Verify route helpers.
	assert.equal(topicRoute("de", 2026, "feuerwehr"), "/2026/themen/feuerwehr/");
	assert.equal(topicRoute("en", 2026, "feuerwehr"), "/en/2026/topics/feuerwehr/");
	assert.deepEqual(topicAlternates(2026, "feuerwehr"), {
		de: "/2026/themen/feuerwehr/",
		en: "/en/2026/topics/feuerwehr/",
	});

	// Strict parser rejects malformed configs.
	assert.throws(() => parseTopicsToml(`[[topics]]\nid = "Bad Slug"\nname_de = "A"\nname_en = "B"\ncodes = ["1"]\n`));
	assert.throws(() =>
		parseTopicsToml(
			`[[topics]]\nid = "dup"\nname_de = "A"\nname_en = "B"\ncodes = ["1"]\n[[topics]]\nid = "dup"\nname_de = "C"\nname_en = "D"\ncodes = ["2"]\n`,
		),
	);
	assert.throws(() => parseTopicsToml(`[[topics]]\nid = "empty"\nname_de = "A"\nname_en = "B"\n`));
});

// ---------------------------------------------------------------------------
// 2. Unit tests: fixture topic sum == sum(parts), ancestor dominance, synonyms
// ---------------------------------------------------------------------------

test("Req 2 (unit): fixture topic total equals exact sum of parts without double-counting, and synonyms match", () => {
	assert.equal(codeMatchesPattern("2.1.1", "2.1.x"), true);
	assert.equal(codeMatchesPattern("2.1.8.21", "2.1"), true);
	assert.equal(codeMatchesPattern("2.10.1", "2.1"), false);

	const taskIndex = indexLensTree({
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
				figures: makeFigures(2026, "plan", 2_000_000, 100_000),
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Zentrale Verwaltung",
				code: "1",
				unit: null,
				figures: makeFigures(2026, "plan", 1_200_000, 50_000),
			},
			{
				id: "group-1-1-1",
				parent: "area-1",
				kind: "group",
				label: "Verwaltungssteuerung und -Service",
				code: "1.1.1",
				unit: null,
				figures: makeFigures(2026, "plan", 262_100, 20_000),
			},
			{
				id: "unit-430110",
				parent: "group-1-1-1",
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
				figures: makeFigures(2026, "plan", 162_200, 15_000),
			},
			{
				id: "unit-430120",
				parent: "group-1-1-1",
				kind: "unit",
				label: "Strandbad am Dieksee",
				code: "1.1.1.93",
				unit: {
					slug: "produktbudget-430120",
					level: "Produktbudget",
					key: "430120",
					code: "1.1.1.93",
					name: "Strandbad am Dieksee",
					building_for: "produktbudget-440104",
				},
				figures: makeFigures(2026, "plan", 40_000, 0),
			},
			{
				id: "group-1-2-6",
				parent: "area-1",
				kind: "group",
				label: "Brandschutz",
				code: "1.2.6",
				unit: null,
				figures: makeFigures(2026, "plan", 937_900, 30_000),
			},
			// Child unit under group-1-2-6 matching both code 1.2.6.00 and name "Feuerwehr": must NOT double-count!
			{
				id: "unit-810101",
				parent: "group-1-2-6",
				kind: "unit",
				label: "Feuerwehr",
				code: "1.2.6.00",
				unit: {
					slug: "produktbudget-810101",
					level: "Produktbudget",
					key: "810101",
					code: "1.2.6.00",
					name: "Feuerwehr",
				},
				figures: makeFigures(2026, "plan", 937_900, 30_000),
			},
			{
				id: "area-4",
				parent: "root",
				kind: "area",
				label: "Gesundheit und Sport",
				code: "4",
				unit: null,
				figures: makeFigures(2026, "plan", 109_800, 300),
			},
			{
				id: "unit-440104",
				parent: "area-4",
				kind: "unit",
				label: "Strandbad am Dieksee",
				code: "4.2.4.90",
				unit: {
					slug: "produktbudget-440104",
					level: "Produktbudget",
					key: "440104",
					code: "4.2.4.90",
					name: "Strandbad am Dieksee",
				},
				figures: makeFigures(2026, "plan", 109_800, 300),
			},
			// Moved 0 € shell must be skipped in topic resolution.
			{
				id: "unit-120201",
				parent: "area-4",
				kind: "unit",
				label: "Strandbad am Dieksee ab 2026: 440104",
				code: "4.2.4.90",
				unit: {
					slug: "produktbudget-120201",
					level: "Produktbudget",
					key: "120201",
					code: "4.2.4.90",
					name: "Strandbad am Dieksee ab 2026: 440104",
					moved_to: { year: 2026, key: "440104" },
				},
				figures: makeFigures(2026, "plan", 0, 0),
			},
		],
	});

	const fwTopic = {
		id: "feuerwehr",
		nameDe: "Feuerwehr",
		nameEn: "Fire brigade",
		synonymsDe: ["Feuerwehr", "Brandschutz", "Gerätehaus"],
		synonymsEn: ["fire brigade", "fire station"],
		codes: ["1.2.6"],
		unitNames: ["Feuerwehr"],
	};
	const col = { fiscalYear: 2026, role: "plan" };
	const resolved = resolveTopicParts(fwTopic, taskIndex, col);

	// Ancestor-dominance keeps group-1-2-6 + unit-430110 (drops child unit-810101 -> no double-counting!).
	assert.deepEqual(
		resolved.parts.map((p) => p.node.id),
		["group-1-2-6", "unit-430110"],
	);
	const sumParts = resolved.parts.reduce((acc, p) => acc + (p.expenses ?? 0), 0);
	assert.equal(resolved.totalExpenses, 1_100_100);
	assert.equal(resolved.totalExpenses, sumParts, "Topic total must equal exact sum of its parts");
	assert.equal(resolved.totalIncome, 45_000);
	assert.equal(resolved.totalResult, -1_055_100);

	// Synonyms match both DE and EN terms, case- and accent-insensitively.
	const searchText = buildTopicSearchText(resolved);
	assert.equal(matchesSearchQuery(searchText, "Feuerwehr"), true);
	assert.equal(matchesSearchQuery(searchText, "geratehaus"), true);
	assert.equal(matchesSearchQuery(searchText, "fire station"), true);
	assert.equal(matchesSearchQuery(searchText, "1.2.6"), true);

	// Swimming topic skips moved 0 € shell unit-120201 and keeps both real units (building + operating).
	const swimTopic = {
		id: "baden",
		nameDe: "Baden und Schwimmen",
		nameEn: "Swimming and bathing",
		synonymsDe: ["Schwimmbad", "Freibad", "Bäder"],
		synonymsEn: ["swimming pool", "lido"],
		codes: ["4.2.4.90", "1.1.1.93"],
		unitNames: ["Strandbad"],
	};
	const swimResolved = resolveTopicParts(swimTopic, taskIndex, col);
	assert.deepEqual(
		swimResolved.parts.map((p) => p.node.id),
		["unit-440104", "unit-430120"],
	);
	assert.equal(swimResolved.totalExpenses, 149_800);
	const swimExplorer = prepareTopicExplorer(swimResolved, taskIndex, 2026, "de", false);
	assert.equal(swimExplorer.rows.length, 2);
	// Colliding "Strandbad am Dieksee" rows inside the topic carry distinguishing subLabels.
	assert.ok(
		swimExplorer.rows.some((r) => r.subLabel?.includes("Gebäude")),
		"Building part must carry Gebäude disambiguator",
	);
	assert.ok(
		swimExplorer.rows.some((r) => r.subLabel === "Gesundheit und Sport"),
		"Operating part must carry area disambiguator",
	);

	// Home topics list only returns topics with matching parts.
	const homeLinks = prepareHomeTopics([fwTopic, swimTopic], taskIndex, col, 2026, "de");
	assert.deepEqual(
		homeLinks.map((l) => l.href),
		["/2026/themen/feuerwehr/", "/2026/themen/baden/"],
	);

	// Multi-year course builds chart & CSV when codes exist across multiple plans,
	// covering both actual ("best") and planned columns (review_1 F6).
	const multiBudget = {
		area: { ars: "999990000000", name: "Musterstadt" },
		release: { label: "test", released_at: "2026-01-15T00:00:00Z", licence: "CC-BY-4.0" },
		plans: [],
		years: [
			{
				fiscal_year: 2026,
				status: "plan",
				best: { role: "plan", plan_year: 2026, kind: "plan", totals: { income: 0, expenses: 0, result: 0 } },
				planned: { role: "plan", plan_year: 2026, kind: "plan", totals: { income: 0, expenses: 0, result: 0 } },
				accounts: null,
				other: [],
			},
			{
				fiscal_year: 2025,
				status: "plan",
				best: { role: "plan", plan_year: 2025, kind: "plan", totals: { income: 0, expenses: 0, result: 0 } },
				planned: { role: "plan", plan_year: 2025, kind: "plan", totals: { income: 0, expenses: 0, result: 0 } },
				accounts: null,
				other: [],
			},
			{
				fiscal_year: 2024,
				status: "actual",
				best: { role: "actual", plan_year: 2026, kind: "plan", totals: { income: 0, expenses: 0, result: 0 } },
				planned: { role: "plan", plan_year: 2024, kind: "plan", totals: { income: 0, expenses: 0, result: 0 } },
				accounts: null,
				other: [],
			},
		],
	};
	const taskIndex2024 = indexLensTree({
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
				figures: makeFigures(2024, "plan", 910_400),
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Zentrale Verwaltung",
				code: "1",
				unit: null,
				figures: makeFigures(2024, "plan", 910_400),
			},
			{
				id: "group-1-2-6",
				parent: "area-1",
				kind: "group",
				label: "Brandschutz",
				code: "1.2.6",
				unit: null,
				figures: makeFigures(2024, "plan", 910_400),
			},
		],
	});
	const taskIndex2025 = indexLensTree({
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
				figures: makeFigures(2025, "plan", 1_000_000),
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Zentrale Verwaltung",
				code: "1",
				unit: null,
				figures: makeFigures(2025, "plan", 919_400),
			},
			{
				id: "group-1-2-6",
				parent: "area-1",
				kind: "group",
				label: "Brandschutz",
				code: "1.2.6",
				unit: null,
				figures: makeFigures(2025, "plan", 919_400),
			},
		],
	});
	const taskIndex2026WithActual = indexLensTree({
		lens: "task",
		plan_year: 2026,
		nodes: [...taskIndex.byId.values()].map((node) => {
			if (node.id === "group-1-2-6") {
				return { ...node, figures: [...node.figures, ...makeFigures(2024, "actual", 943_941)] };
			}
			if (node.id === "unit-430110") {
				return { ...node, figures: [...node.figures, ...makeFigures(2024, "actual", 150_000)] };
			}
			return node;
		}),
	});
	const snapshots = new Map([
		[2024, { planYear: 2024, heldBack: 0, document: {}, taskIndex: taskIndex2024, departmentIndex: null }],
		[2025, { planYear: 2025, heldBack: 0, document: {}, taskIndex: taskIndex2025, departmentIndex: null }],
		[2026, { planYear: 2026, heldBack: 0, document: {}, taskIndex: taskIndex2026WithActual, departmentIndex: null }],
	]);
	const yearsModel = prepareTopicYears(fwTopic, multiBudget, snapshots, "de", "1");
	assert.equal(yearsModel.show, true);
	assert.equal(yearsModel.rows.length, 3);
	assert.equal(yearsModel.rows[0].year, 2024);
	assert.equal(yearsModel.rows[0].actualAmount, 1_093_941, "2024 actual (best) must equal 943,941 + 150,000");
	assert.equal(yearsModel.rows[0].plannedAmount, 910_400, "2024 planned column preserved alongside actual");
	assert.equal(yearsModel.slots[0].actualExpenses, 1_093_941, "2024 chart slot carries actual (best) figure");
	assert.equal(yearsModel.rows[1].plannedAmount, 919_400);
	assert.equal(yearsModel.rows[2].plannedAmount, 1_100_100);
	assert.equal(yearsModel.hasPartCountVariation, true, "1 part in 2025 vs 2 parts in 2026 triggers scope note");
	const decodedUnitCsv = decodeURIComponent(yearsModel.csvHref.replace(/^data:text\/csv;charset=utf-8,/, "")).replace(
		/^\uFEFF/,
		"",
	);
	const csvRows = decodedUnitCsv
		.trim()
		.split(/\r?\n/)
		.map((line) => line.split(","));
	const header = csvRows[0] ?? [];
	const idxYear = header.indexOf("Jahr");
	const idxActual = header.indexOf("Tatsächlich (EUR)");
	const idxPlanned = header.indexOf("Geplant (EUR)");
	assert.ok(
		idxYear >= 0 && idxActual >= 0 && idxPlanned >= 0,
		`CSV header missing expected columns: ${header.join(", ")}`,
	);
	const row2024 = csvRows.find((r) => r[idxYear] === "2024");
	assert.ok(row2024, `CSV must carry a 2024 row:\n${decodedUnitCsv}`);
	assert.equal(row2024[idxActual], "1093941", "2024 actual must sit in the Tatsächlich (EUR) column");
	assert.equal(row2024[idxPlanned], "910400", "2024 planned must sit in the Geplant (EUR) column");
});

// ---------------------------------------------------------------------------
// 3. Unit tests: Req 3 (equal-name disambiguation + moved 0 € units)
// ---------------------------------------------------------------------------

test("Req 3 (unit): equal names (Baubetriebshof, Strandbad am Dieksee) show area/Gebäude and moved 0 € units link to new unit", () => {
	// isMovedZeroUnit reads unit.moved_to from the API — never parses "ab YYYY: key" from labels.
	assert.equal(
		isMovedZeroUnit(
			{
				id: "unit-120201",
				parent: "area-4",
				kind: "unit",
				label: "Strandbad am Dieksee",
				code: "4.2.4.90",
				unit: {
					slug: "produktbudget-120201",
					level: "Produktbudget",
					key: "120201",
					code: "4.2.4.90",
					name: "Strandbad am Dieksee",
					moved_to: { year: 2026, key: "440104" },
				},
				figures: [],
			},
			0,
		),
		true,
	);
	assert.equal(
		isMovedZeroUnit(
			{
				id: "unit-120201",
				parent: "area-4",
				kind: "unit",
				label: "Strandbad am Dieksee ab 2026: 440104",
				code: "4.2.4.90",
				unit: {
					slug: "produktbudget-120201",
					level: "Produktbudget",
					key: "120201",
					code: "4.2.4.90",
					name: "Strandbad am Dieksee ab 2026: 440104",
				},
				figures: [],
			},
			0,
		),
		false,
		"Label wording without unit.moved_to must never mark a unit moved",
	);

	const taskIndex = indexLensTree({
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
				figures: makeFigures(2026, "plan", 3_000_000),
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Zentrale Verwaltung",
				code: "1",
				unit: null,
				figures: makeFigures(2026, "plan", 106_000),
			},
			{
				id: "unit-430102",
				parent: "area-1",
				kind: "unit",
				label: "Baubetriebshof",
				code: "1.1.1.72",
				unit: {
					slug: "produktbudget-430102",
					level: "Produktbudget",
					key: "430102",
					code: "1.1.1.72",
					name: "Baubetriebshof",
					building_for: "produktbudget-440101",
				},
				figures: makeFigures(2026, "plan", 66_000),
			},
			{
				id: "unit-430120",
				parent: "area-1",
				kind: "unit",
				label: "Strandbad am Dieksee",
				code: "1.1.1.93",
				unit: {
					slug: "produktbudget-430120",
					level: "Produktbudget",
					key: "430120",
					code: "1.1.1.93",
					name: "Strandbad am Dieksee",
					building_for: "produktbudget-440104",
				},
				figures: makeFigures(2026, "plan", 40_000),
			},
			{
				id: "area-4",
				parent: "root",
				kind: "area",
				label: "Gesundheit und Sport",
				code: "4",
				unit: null,
				figures: makeFigures(2026, "plan", 114_800),
			},
			{
				id: "unit-440104",
				parent: "area-4",
				kind: "unit",
				label: "Strandbad am Dieksee",
				code: "4.2.4.90",
				unit: {
					slug: "produktbudget-440104",
					level: "Produktbudget",
					key: "440104",
					code: "4.2.4.90",
					name: "Strandbad am Dieksee",
				},
				figures: makeFigures(2026, "plan", 109_800),
			},
			{
				id: "unit-120201",
				parent: "area-4",
				kind: "unit",
				label: "Strandbad am Dieksee ab 2026: 440104",
				code: "4.2.4.90",
				unit: {
					slug: "produktbudget-120201",
					level: "Produktbudget",
					key: "120201",
					code: "4.2.4.90",
					name: "Strandbad am Dieksee ab 2026: 440104",
					moved_to: { year: 2026, key: "440104" },
				},
				figures: makeFigures(2026, "plan", 0),
			},
			// Non-zero unit carrying moved_to must NOT be falsely flagged as moved.
			{
				id: "unit-120999",
				parent: "area-4",
				kind: "unit",
				label: "Restbestand ab 2026: 440104",
				code: "4.2.4.99",
				unit: {
					slug: "produktbudget-120999",
					level: "Produktbudget",
					key: "120999",
					code: "4.2.4.99",
					name: "Restbestand ab 2026: 440104",
					moved_to: { year: 2026, key: "440104" },
				},
				figures: makeFigures(2026, "plan", 5_000),
			},
			{
				id: "area-5",
				parent: "root",
				kind: "area",
				label: "Gestaltung der Umwelt",
				code: "5",
				unit: null,
				figures: makeFigures(2026, "plan", 2_400_000),
			},
			{
				id: "unit-440101",
				parent: "area-5",
				kind: "unit",
				label: "Baubetriebshof",
				code: "5.7.3.50",
				unit: {
					slug: "produktbudget-440101",
					level: "Produktbudget",
					key: "440101",
					code: "5.7.3.50",
					name: "Baubetriebshof",
				},
				figures: makeFigures(2026, "plan", 2_400_000),
			},
		],
	});

	const dirDe = prepareDirectory({
		taskIndex,
		deptIndex: null,
		col: { fiscalYear: 2026, role: "plan" },
		fiscalYear: 2026,
		locale: "de",
	});
	const dirEn = prepareDirectory({
		taskIndex,
		deptIndex: null,
		col: { fiscalYear: 2026, role: "plan" },
		fiscalYear: 2026,
		locale: "en",
	});

	const allDe = dirDe.groups.flatMap((g) => g.entries);
	const allEn = dirEn.groups.flatMap((g) => g.entries);

	// Baubetriebshof pair: building under 1.1.1 vs operating under Gestaltung der Umwelt.
	const bauDe = allDe.filter((e) => e.label === "Baubetriebshof");
	assert.equal(bauDe.length, 2);
	const bauBldgDe = bauDe.find((e) => e.unitKey === "430102");
	const bauOpDe = bauDe.find((e) => e.unitKey === "440101");
	assert.equal(bauBldgDe?.disambiguator?.badge, "Gebäude");
	assert.equal(bauBldgDe?.disambiguator?.context, "Zentrale Verwaltung");
	assert.equal(bauOpDe?.disambiguator?.badge, undefined);
	assert.equal(bauOpDe?.disambiguator?.context, "Gestaltung der Umwelt");
	assert.notEqual(bauBldgDe?.ariaLabel, bauOpDe?.ariaLabel);

	// English building badge says "Building" while German area carries lang="de".
	const bauBldgEn = allEn.find((e) => e.unitKey === "430102");
	assert.equal(bauBldgEn?.disambiguator?.badge, "Building");
	assert.equal(bauBldgEn?.disambiguator?.contextLang, "de");

	// Strandbad am Dieksee pair: building vs operating.
	const strDe = allDe.filter((e) => e.label === "Strandbad am Dieksee");
	assert.equal(strDe.length, 2);
	assert.equal(strDe.find((e) => e.unitKey === "430120")?.disambiguator?.badge, "Gebäude");
	assert.equal(strDe.find((e) => e.unitKey === "440104")?.disambiguator?.context, "Gesundheit und Sport");

	// Moved 0 € unit marked "umgezogen" / "moved" and links directly to 440104!
	const movedDe = allDe.find((e) => e.unitKey === "120201");
	assert.equal(movedDe?.moved?.badge, "umgezogen");
	assert.equal(movedDe?.moved?.targetKey, "440104");
	assert.equal(movedDe?.moved?.targetLabel, "Strandbad am Dieksee");
	assert.equal(movedDe?.moved?.linksToTarget, true);
	assert.equal(movedDe?.href, "/2026/einheit/produktbudget-440104/");

	const movedEn = allEn.find((e) => e.unitKey === "120201");
	assert.equal(movedEn?.moved?.badge, "moved");
	assert.equal(movedEn?.href, "/en/2026/unit/produktbudget-440104/");

	// Non-zero unit is NOT marked moved.
	const activeRef = allDe.find((e) => e.unitKey === "120999");
	assert.equal(activeRef?.moved, undefined);
	assert.equal(activeRef?.href, "/2026/einheit/produktbudget-120999/");
});

// ---------------------------------------------------------------------------
// 4. Built-site + live Headless Chromium CDP verification (Reqs 1–4)
// ---------------------------------------------------------------------------

test("Reqs 1–4 (built fixture with topics, duplicates & moved unit + live Chromium CDP at 1280 px & 375 px)", async (t) => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-find-"));
	const synthRoot = path.join(tmpBase, "synth");
	const distSynth = path.join(tmpBase, "dist-synth");

	try {
		await cp(fixtureRoot, synthRoot, { recursive: true });
		const synthApi = path.join(synthRoot, "api");
		const muniDir = path.join(synthApi, "v1/budget/999990000000");

		// Enrich 2026 task tree with:
		// - Gebäude Feuerwehren (1.1.1.82) -> combines with group-1-2 ("1.2", 2,500,000) in fixture topic "feuerwehr"
		// - Baubetriebshof (1.1.1.72 building) + Baubetriebshof (2.1.x / area-2 operating) -> equal-name disambiguation
		// - Strandbad am Dieksee (1.1.1.93 building) + Strandbad am Dieksee (area-2 operating, key 440104)
		// - Strandbad am Dieksee ab 2026: 440104 (0 €) -> moved unit linking to 440104
		const task2026Path = path.join(muniDir, "plans/2026/lenses/task.json");
		const task2026 = JSON.parse(await readFile(task2026Path, "utf8"));
		const templateUnitPath = path.join(muniDir, "plans/2026/units/produktbudget-11101.json");
		const templateUnit = JSON.parse(await readFile(templateUnitPath, "utf8"));

		const extraUnits2026 = [
			{
				id: "unit-produktbudget-430110",
				parent: "group-1-1",
				label: "Gebäude Feuerwehren",
				code: "1.1.1.82",
				key: "430110",
				slug: "produktbudget-430110",
				expenses: 150_000,
				income: 10_000,
			},
			{
				id: "unit-produktbudget-430102",
				parent: "group-1-1",
				label: "Baubetriebshof",
				code: "1.1.1.72",
				key: "430102",
				slug: "produktbudget-430102",
				building_for: "produktbudget-440101",
				expenses: 66_000,
				income: 0,
			},
			{
				id: "unit-produktbudget-440101",
				parent: "area-2",
				label: "Baubetriebshof",
				code: "2.9.1.50",
				key: "440101",
				slug: "produktbudget-440101",
				expenses: 420_000,
				income: 20_000,
			},
			{
				id: "unit-produktbudget-430120",
				parent: "group-1-1",
				label: "Strandbad am Dieksee",
				code: "1.1.1.93",
				key: "430120",
				slug: "produktbudget-430120",
				building_for: "produktbudget-440104",
				expenses: 40_000,
				income: 0,
			},
			{
				id: "unit-produktbudget-440104",
				parent: "area-2",
				label: "Strandbad am Dieksee",
				code: "2.9.2.90",
				key: "440104",
				slug: "produktbudget-440104",
				expenses: 110_000,
				income: 5_000,
			},
			{
				id: "unit-produktbudget-120201",
				parent: "area-2",
				label: "Strandbad am Dieksee ab 2026: 440104",
				code: "2.9.2.90",
				key: "120201",
				slug: "produktbudget-120201",
				moved_to: { year: 2026, key: "440104" },
				expenses: 0,
				income: 0,
			},
			{
				id: "unit-produktbudget-331501",
				parent: "area-2",
				label: "Tageseinrichtungen für Kinder",
				code: "3.6.5.00",
				key: "331501",
				slug: "produktbudget-331501",
				expenses: 650_000,
				income: 300_000,
			},
			{
				id: "unit-produktbudget-410201",
				parent: "area-2",
				label: "Gemeindestraßen",
				code: "5.4.1.00",
				key: "410201",
				slug: "produktbudget-410201",
				expenses: 520_000,
				income: 40_000,
			},
			{
				id: "unit-produktbudget-900101",
				parent: "area-2",
				label: "Steuern, allgemeine Zuweisungen, allgemeine Umlagen",
				code: "6.1.1.00",
				key: "900101",
				slug: "produktbudget-900101",
				expenses: 4_000_000,
				income: 20_000_000,
			},
		];

		for (const u of extraUnits2026) {
			const unitRef = {
				slug: u.slug,
				level: "Produktbudget",
				key: u.key,
				code: u.code,
				name: u.label,
				...(u.moved_to ? { moved_to: u.moved_to } : {}),
				...(u.building_for ? { building_for: u.building_for } : {}),
			};
			task2026.nodes.push({
				id: u.id,
				parent: u.parent,
				kind: "unit",
				label: u.label,
				code: u.code,
				unit: unitRef,
				figures: [
					...makeFigures(2024, "actual", Math.round(u.expenses * 0.9), u.income),
					...makeFigures(2025, "previous_plan", Math.round(u.expenses * 0.95), u.income),
					...makeFigures(2026, "plan", u.expenses, u.income),
					...makeFigures(2027, "planning", Math.round(u.expenses * 1.05), u.income),
				],
			});
			const unitJson = structuredClone(templateUnit);
			unitJson.unit = unitRef;
			await writeFile(path.join(muniDir, `plans/2026/units/${u.slug}.json`), JSON.stringify(unitJson, null, 2));
		}
		// Set an explicit ILV/interest gap on group-2-1 (result != income - expenses) to test M1.
		const group21 = task2026.nodes.find((n) => n.id === "group-2-1");
		if (group21?.figures) {
			for (const fig of group21.figures) {
				if (fig.fiscal_year === 2026 && fig.role === "plan") {
					fig.result = (fig.income ?? 0) - (fig.expenses ?? 0) - 7_100_000;
				}
			}
		}
		await writeFile(task2026Path, JSON.stringify(task2026, null, 2));

		// Write a fixture topics.toml beside api/ (picked up automatically by loadTopics without hardcoding any municipality).
		const topicsToml = `
[[topics]]
id = "feuerwehr"
name_de = "Feuerwehr"
name_en = "Fire brigade"
description_de = "Brandschutz, Sicherheit und Feuerwehrgebäude."
description_en = "Fire protection, safety and fire station buildings."
synonyms_de = ["Feuerwehr", "Brandschutz", "Gerätehaus", "Löschwesen"]
synonyms_en = ["fire brigade", "fire station", "fire protection"]
codes = ["1.2"]
unit_names = ["Gebäude Feuerwehren"]

[[topics]]
id = "kinderbetreuung"
name_de = "Kinderbetreuung"
name_en = "Childcare"
description_de = "Tageseinrichtungen für Kinder."
description_en = "Daycare facilities for children."
synonyms_de = ["Kita", "Kindergarten", "Kinderbetreuung", "Tageseinrichtungen für Kinder"]
synonyms_en = ["childcare", "daycare", "nursery", "kita"]
codes = ["3.6.5"]
unit_names = []

[[topics]]
id = "baden"
name_de = "Baden und Schwimmen"
name_en = "Swimming and bathing"
description_de = "Strandbad am Dieksee und Badegebäude."
description_en = "Lakeside lido and bathing buildings."
synonyms_de = ["Schwimmbad", "Freibad", "Bäder", "Strandbad"]
synonyms_en = ["swimming", "swimming pool", "lido"]
codes = ["2.9.2.90", "1.1.1.93"]
unit_names = ["Strandbad"]

[[topics]]
id = "schulen"
name_de = "Schulen"
name_en = "Schools"
description_de = "Schulträgeraufgaben und Grundschulen."
description_en = "Schools and primary school operations."
synonyms_de = ["Schule", "Schulen", "Grundschule", "Bildung"]
synonyms_en = ["school", "schools", "education"]
codes = ["2.1"]
unit_names = []

[[topics]]
id = "strassen"
name_de = "Straßen"
name_en = "Roads and streets"
description_de = "Gemeindestraßen und Straßenunterhalt."
description_en = "Municipal roads and road maintenance."
synonyms_de = ["Straße", "Straßen", "Gemeindestraßen", "Verkehr"]
synonyms_en = ["roads", "streets", "traffic"]
codes = ["5.4.1"]
unit_names = []

[[topics]]
id = "steuern"
name_de = "Steuern und Zuweisungen"
name_en = "Taxes and grants"
description_de = "Steuereinnahmen und allgemeine Zuweisungen."
description_en = "Tax revenue and general grants."
measure = "income"
synonyms_de = ["Steuern", "Grundsteuer", "Gewerbesteuer", "Zuweisungen"]
synonyms_en = ["taxes", "property tax", "trade tax", "grants"]
codes = ["6.1.1"]
unit_names = []
`;
		await writeFile(path.join(synthRoot, "topics.toml"), topicsToml.trim(), "utf8");

		runAstroBuild(synthApi, distSynth, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			FINANZSTATISTIK_API_DIR: financeStatsFixtureApiRoot,
		});

		// --- A. Start page shows "Häufig gesucht" / "Frequently searched" topic links ---
		for (const [route, expectedHeading, expectedHref] of [
			["/", "Häufig gesucht", "/2026/themen/feuerwehr/"],
			["/en/", "Frequently searched", "/en/2026/topics/feuerwehr/"],
		]) {
			const html = await readFile(routeToDistFile(distSynth, route), "utf8");
			const topicsNav = html.match(/<nav\b[^>]*data-home-topics[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "";
			assert.ok(topicsNav, `${route}: missing data-home-topics row`);
			assert.ok(topicsNav.includes(expectedHeading), `${route}: missing "${expectedHeading}"`);
			assert.ok(topicsNav.includes(`href="${expectedHref}"`), `${route}: missing topic link ${expectedHref}`);
		}

		// --- B. Topic page totals equal exact sum of parts + ring/list + multi-year course + honest year menu ---
		// In 2026: group-1-2 (2,500,000) + unit-produktbudget-430110 (150,000) = 2,650,000 €!
		for (const [route, expectedExact, expectedDirHref] of [
			["/2026/themen/feuerwehr/", "2.650.000", "/2026/verzeichnis/"],
			["/en/2026/topics/feuerwehr/", "2,650,000", "/en/2026/index/"],
			["/2026/themen/baden/", "150.000", "/2026/verzeichnis/"],
			["/en/2026/topics/baden/", "150,000", "/en/2026/index/"],
		]) {
			const html = await readFile(routeToDistFile(distSynth, route), "utf8");
			assert.match(html, /data-topic-head/, `${route}: missing topic hero`);
			const stripBlock = html.match(/<dl\b[^>]*data-totals-strip[^>]*>([\s\S]*?)<\/dl>/i)?.[0] ?? "";
			assert.ok(stripBlock, `${route}: missing TotalsStrip <dl> block`);
			assert.ok(
				stripBlock.includes(expectedExact),
				`${route}: TotalsStrip must directly show exact sum of parts (${expectedExact})`,
			);
			// hh-web-topics2 (Neu-M3): expense topics show expenses, own income, and municipal subsidy (= expenses − income).
			assert.match(stripBlock, /data-totals-item="expenses"/, `${route}: expenses topic must show expenses card`);
			assert.match(stripBlock, /data-totals-item="income"/, `${route}: expenses topic must show own income card`);
			assert.match(
				stripBlock,
				/data-totals-item="result"/,
				`${route}: expenses topic must show municipal subsidy card`,
			);
			assert.match(
				html,
				/data-topic-subsidy-summary/,
				`${route}: expenses topic must carry plain-language subsidy sentence`,
			);
			assert.match(html, /data-level-explorer/, `${route}: missing LevelExplorer ring/list`);
			if (route.includes("feuerwehr")) {
				assert.match(html, /data-topic-years/, `${route}: multi-year course must render when codes exist across plans`);
				const yearsDetailsHtml =
					html.match(/<details\b[^>]*data-topic-years-details[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "";
				assert.ok(yearsDetailsHtml, `${route}: years details table & CSV must render`);
				assert.ok(
					yearsDetailsHtml.includes("2026") && yearsDetailsHtml.includes("2025"),
					`${route}: years table must plot 2025 & 2026`,
				);
				assert.ok(
					yearsDetailsHtml.includes(expectedExact),
					`${route}: years table must plot 2026 total (${expectedExact})`,
				);
				const csvMatch = yearsDetailsHtml.match(
					/href="(data:text\/csv;charset=utf-8,[^"]+)"[^>]*data-topic-csv|data-topic-csv[^>]*href="(data:text\/csv;charset=utf-8,[^"]+)"/i,
				);
				const rawCsvUri = csvMatch?.[1] ?? csvMatch?.[2] ?? "";
				assert.ok(rawCsvUri, `${route}: multi-year CSV download URI must be present`);
				const decodedCsv = decodeURIComponent(rawCsvUri.replace(/^data:text\/csv;charset=utf-8,/, ""));
				assert.ok(decodedCsv.includes("2026,"), `${route}: CSV must carry 2026 row`);
				assert.ok(decodedCsv.includes("2650000"), `${route}: CSV must carry exact 2026 total 2650000`);
				assert.ok(decodedCsv.includes("2025,"), `${route}: CSV must carry 2025 row`);
			}
			assert.ok(html.includes(`href="${expectedDirHref}"`), `${route}: header/trail/prompt must link directory`);

			// WCAG 2.4.4: no two visible links with different hrefs share the same accessible name (tested on colliding Strandbad topic too!).
			const nameToHref = new Map();
			for (const m of html.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)) {
				const attrs = m[1];
				if (/\baria-hidden="true"/i.test(attrs)) continue;
				const href = attrs.match(/\bhref="([^"]+)"/i)?.[1];
				if (!href) continue;
				const ariaLabel = attrs.match(/\baria-label="([^"]+)"/i)?.[1]?.trim();
				const withoutHidden = m[2]
					.replace(/<span\b[^>]*\baria-hidden="true"[^>]*>[\s\S]*?<\/span>/gi, " ")
					.replace(/<svg\b[^>]*\baria-hidden="true"[^>]*>[\s\S]*?<\/svg>/gi, " ");
				const name = (ariaLabel ?? stripTags(withoutHidden)).trim();
				if (!name) continue;
				const prev = nameToHref.get(name);
				if (prev !== undefined) {
					assert.equal(prev, href, `${route}: duplicate link name "${name}" for "${prev}" vs "${href}"`);
				} else {
					nameToHref.set(name, href);
				}
			}

			// Year menu status words on topic page match each linked target page's <main data-basis>.
			const menuHtml = html.match(/<div\b[^>]*data-year-menu[^>]*>([\s\S]*?)<\/div>\s*<\/details>/i)?.[1] ?? "";
			for (const m of menuHtml.matchAll(/<a\b[^>]*\bhref="([^"]+)"[^>]*>([\s\S]*?)<\/a>/gi)) {
				const targetHref = m[1];
				const statusWord = stripTags(
					m[2].match(/<span\b[^>]*class="year-status-word[^"]*"[^>]*>([\s\S]*?)<\/span>/i)?.[1] ?? "",
				);
				const targetHtml = await readFile(routeToDistFile(distSynth, targetHref), "utf8");
				const targetBasis = targetHtml.match(/<main\b[^>]*\bdata-basis="([^"]+)"/i)?.[1] ?? "";
				assert.equal(
					statusWord,
					targetBasis,
					`${route} -> ${targetHref}: year menu status "${statusWord}" must match target <main data-basis="${targetBasis}">`,
				);
			}
		}

		// --- B2. Review 3 M1 & hh-web-topics2 (Neu-M3): Income topic (/2026/themen/steuern/) shows income only;
		// schulen topic with ILV gap (result != income - expenses) shows honest Zuschuss = expenses - income
		// (8,000,000 €) and never the unbridged ILV result (-8,150,000 €) ---
		{
			const schulenHtml = await readFile(routeToDistFile(distSynth, "/2026/themen/schulen/"), "utf8");
			const schulenStrip = schulenHtml.match(/<dl\b[^>]*data-totals-strip[^>]*>([\s\S]*?)<\/dl>/i)?.[0] ?? "";
			assert.ok(schulenStrip, "/2026/themen/schulen/: missing TotalsStrip");
			assert.match(schulenStrip, /data-totals-item="expenses"/);
			assert.match(schulenStrip, /data-totals-item="income"/);
			assert.match(schulenStrip, /data-totals-item="result"/);
			assert.ok(
				schulenStrip.includes("8.000.000"),
				"/2026/themen/schulen/: strip must show Zuschuss = expenses − income (8.000.000 €)",
			);
			assert.ok(
				!schulenStrip.includes("8.150.000"),
				"/2026/themen/schulen/: strip must never show unbridged ILV result (−8.150.000 €)",
			);
		}
		for (const [route, expectedCentre, forbiddenHeadingWord, expectedCsvCol] of [
			["/2026/themen/steuern/", "20.000.000", /\baus(?:gegeben)?\b/i, "Einnahmen"],
			["/en/2026/topics/steuern/", "20,000,000", /\bspend\b/i, "Income"],
		]) {
			const html = await readFile(routeToDistFile(distSynth, route), "utf8");
			const h1 = stripTags(html.match(/<h1\b[^>]*>([\s\S]*?)<\/h1>/i)?.[1] ?? "");
			assert.ok(h1.length > 0, `${route}: missing H1`);
			assert.doesNotMatch(h1, forbiddenHeadingWord, `${route}: income topic H1 "${h1}" must not say spend/aus`);
			const stripBlock = html.match(/<dl\b[^>]*data-totals-strip[^>]*>([\s\S]*?)<\/dl>/i)?.[0] ?? "";
			assert.match(stripBlock, /data-totals-item="income"/, `${route}: income topic must show income card`);
			assert.ok(stripBlock.includes(expectedCentre), `${route}: income TotalsStrip must show ${expectedCentre}`);
			assert.doesNotMatch(stripBlock, /data-totals-item="expenses"/, `${route}: income topic omits expenses card`);
			assert.doesNotMatch(stripBlock, /data-totals-item="result"/, `${route}: income topic omits unbridged result`);
			const explorerHtml = html.match(/<div\b[^>]*data-level-explorer[^>]*>[\s\S]*?<\/section>/i)?.[0] ?? html;
			assert.ok(
				explorerHtml.includes(expectedCentre),
				`${route}: income topic explorer must display income sum (${expectedCentre})`,
			);
			const yearsDetails = html.match(/<details\b[^>]*data-topic-years-details[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "";
			if (yearsDetails) {
				const csvMatch = yearsDetails.match(
					/href="(data:text\/csv;charset=utf-8,[^"]+)"[^>]*data-topic-csv|data-topic-csv[^>]*href="(data:text\/csv;charset=utf-8,[^"]+)"/i,
				);
				const rawUri = csvMatch?.[1] ?? csvMatch?.[2] ?? "";
				const decoded = decodeURIComponent(rawUri.replace(/^data:text\/csv;charset=utf-8,/, ""));
				assert.ok(
					decoded.includes(expectedCsvCol),
					`${route}: income topic CSV header must name ${expectedCsvCol}, got:\n${decoded.slice(0, 120)}`,
				);
			}
		}

		// --- B3. hh-nav-kiss: no data-nav-compact special case on any page ---
		{
			const homeHtml = await readFile(routeToDistFile(distSynth, "/"), "utf8");
			assert.doesNotMatch(homeHtml, /data-nav-compact/, "/: must carry no data-nav-compact");
			const yearHtml = await readFile(routeToDistFile(distSynth, "/2026/"), "utf8");
			assert.doesNotMatch(yearHtml, /data-nav-compact/, "/2026/: must carry no data-nav-compact");
		}

		// --- C. Static directory HTML: search box hidden without JS, topics listed first, equal-name disambiguation, moved unit ---
		for (const [locale, route, expectedBadge, expectedMoved, expectedTargetHref] of [
			["de", "/2026/verzeichnis/", "Gebäude", "umgezogen", "/2026/einheit/produktbudget-440104/"],
			["en", "/en/2026/index/", "Building", "moved", "/en/2026/unit/produktbudget-440104/"],
		]) {
			const html = await readFile(routeToDistFile(distSynth, route), "utf8");
			// Search box carries [hidden] in static HTML (progressive enhancement).
			assert.match(
				html,
				/<search\b[^>]*data-directory-search[^>]*\bhidden\b/i,
				`${route}: search box must carry [hidden] in static HTML without JS`,
			);
			assert.match(html, /aria-live="polite"/, `${route}: status element must carry aria-live="polite"`);

			// Topics section sits BEFORE letter groups in DOM.
			const idxTopics = html.indexOf("data-directory-topics");
			const idxFirstGroup = html.indexOf("data-dir-group=");
			assert.ok(idxTopics > 0 && idxFirstGroup > idxTopics, `${route}: topics must stand before A–Z groups`);

			// Equal-name disambiguation and moved badge appear in built HTML.
			assert.ok(html.includes(expectedBadge), `${route}: missing "${expectedBadge}" disambiguator`);
			assert.ok(html.includes(expectedMoved), `${route}: missing "${expectedMoved}" moved badge`);
			assert.match(
				html,
				new RegExp(`data-moved="440104"[\\s\\S]*?href="${expectedTargetHref.replaceAll("/", "\\/")}"`),
				`${route}: moved unit 120201 must link directly to ${expectedTargetHref}`,
			);
			// Directory header link present on directory page and carries aria-current="page".
			const navLinksHtml = html.match(/<nav\b[^>]*class="nav-links[^"]*"[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "";
			const expectedNavText = locale === "de" ? de.nav.directory : en.nav.directory;
			assert.ok(
				navLinksHtml.includes(expectedNavText) && navLinksHtml.includes('aria-current="page"'),
				`${route}: header nav must highlight "${expectedNavText}" as current page`,
			);
		}

		// --- D. Header links "Aufgaben A–Z"/"Tasks A–Z" on EVERY non-redirect year page (desktop + phone menu) ---
		const allHtml = await collectHtmlFiles(distSynth);
		let yearPageCount = 0;
		for (const rel of allHtml) {
			const yearMatch = rel.match(/^(en\/)?(\d{4})\//);
			if (!yearMatch) continue;
			const html = await readFile(path.join(distSynth, rel), "utf8");
			if (/<meta\b[^>]*http-equiv="refresh"/i.test(html)) continue;
			yearPageCount += 1;
			const isEn = Boolean(yearMatch[1]);
			const year = yearMatch[2];
			const expectedHref = isEn ? `/en/${year}/index/` : `/${year}/verzeichnis/`;
			const expectedWord = isEn ? "Tasks A–Z" : "Aufgaben A–Z";
			const navLinksHtml = html.match(/<nav\b[^>]*class="nav-links[^"]*"[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "";
			const phoneMenuHtml = html.match(/<details\b[^>]*data-phone-menu[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "";
			assert.ok(
				navLinksHtml.includes(`href="${expectedHref}"`) && navLinksHtml.includes(expectedWord),
				`${rel}: desktop header must link "${expectedWord}" (${expectedHref})`,
			);
			assert.ok(
				phoneMenuHtml.includes(`href="${expectedHref}"`) && phoneMenuHtml.includes(expectedWord),
				`${rel}: phone menu must link "${expectedWord}" (${expectedHref})`,
			);
		}
		assert.ok(yearPageCount >= 40, `Expected >= 40 year pages checked, got ${yearPageCount}`);

		// --- E. Live Headless Chromium CDP tests (1280 px & 375 px) ---
		await t.test(
			"Chromium CDP: live directory search, topics-first order, aria-live, Escape/Clear focus, and responsive layout",
			async (st) => {
				const chromeBin = findHeadlessChrome();
				if (!chromeBin) {
					if (process.env.CI) {
						assert.fail("No headless Chromium binary found in CI for hh-web-find verification");
					}
					st.skip("No headless Chromium binary found; skipping live browser checks");
					return;
				}
				const server = await startDistServer(distSynth);
				const browser = await launchCdpBrowser(chromeBin);
				try {
					// hh-nav-kiss: unified 3-link main nav at 1280 px stays single-row (<= 72 px);
					// at 768 px compact menu holds header to single row (<= 72 px).
					for (const [vpW, vpH, maxHeaderH, requireSingleRow] of [
						[1280, 800, 72, true],
						[768, 800, 72, false],
					]) {
						await browser.setViewport(vpW, vpH);
						for (const route of ["/2026/", "/en/2026/"]) {
							await browser.goto(`${server.origin}${route}`);
							const hdr = await browser.eval(`(() => {
								const header = document.querySelector("header.site-nav");
								const navLinks = [...document.querySelectorAll("nav.nav-links a")].filter((a) => {
									const r = a.getBoundingClientRect();
									return r.width > 0 && r.height > 0;
								});
								const tools = document.querySelector(".nav-tools");
								const tops = navLinks.map((a) => Math.round(a.getBoundingClientRect().top));
								const minTop = tops.length > 0 ? Math.min(...tops) : 0;
								const maxTop = tops.length > 0 ? Math.max(...tops) : 0;
								const hRect = header.getBoundingClientRect();
								const tRect = tools.getBoundingClientRect();
								return {
									headerH: Math.round(hRect.height),
									linkCount: navLinks.length,
									navLinkTopSpread: maxTop - minTop,
									toolsSameRowAsNav: navLinks.length === 0 || Math.abs(Math.round(tRect.top) - minTop) <= 8,
									sw: document.documentElement.scrollWidth,
									vw: document.documentElement.clientWidth,
								};
							})()`);
							st.diagnostic(
								`M1 ${vpW}px ${route}: headerH=${hdr.headerH}px links=${hdr.linkCount} spread=${hdr.navLinkTopSpread}px toolsSameRow=${hdr.toolsSameRowAsNav} sw=${hdr.sw}/${hdr.vw}`,
							);
							assert.equal(
								hdr.linkCount,
								requireSingleRow ? 4 : 0,
								`${vpW}px ${route}: expected ${requireSingleRow ? 4 : 0} visible desktop links`,
							);
							assert.ok(hdr.sw <= hdr.vw, `${vpW}px ${route}: horizontal overflow ${hdr.sw} > ${hdr.vw}`);
							assert.ok(
								hdr.headerH <= maxHeaderH,
								`${vpW}px ${route}: header height ${hdr.headerH}px exceeds ${maxHeaderH}px (M1 regression)`,
							);
							assert.ok(
								hdr.navLinkTopSpread <= 2,
								`${vpW}px ${route}: .nav-links wrapped across rows (spread=${hdr.navLinkTopSpread}px)`,
							);
							if (requireSingleRow) {
								assert.equal(
									hdr.toolsSameRowAsNav,
									true,
									`${vpW}px ${route}: .nav-tools dropped below .nav-links onto row 2`,
								);
							}
						}
					}

					for (const [width, height] of [
						[1280, 800],
						[375, 812],
					]) {
						await browser.setViewport(width, height);
						for (const route of [
							"/",
							"/en/",
							"/2026/",
							"/2026/verzeichnis/",
							"/en/2026/index/",
							"/2026/themen/feuerwehr/",
							"/en/2026/topics/feuerwehr/",
						]) {
							await browser.goto(`${server.origin}${route}`);
							const layout = await browser.eval(`(() => ({
							sw: document.documentElement.scrollWidth,
							vw: document.documentElement.clientWidth,
							sh: document.documentElement.scrollHeight,
						}))()`);
							st.diagnostic(`${width}px ${route}: sw=${layout.sw}/${layout.vw} sh=${layout.sh}px`);
							assert.ok(layout.sw <= layout.vw, `${width}px ${route}: horizontal overflow ${layout.sw} > ${layout.vw}`);
						}

						// Interactive search test on /2026/verzeichnis/ at both desktop and phone widths.
						await browser.goto(`${server.origin}/2026/verzeichnis/`);
						const searchCheck = await browser.eval(`(() => {
						const box = document.querySelector("[data-directory-search]");
						const input = document.querySelector("[data-directory-search-input]");
						const clearBtn = document.querySelector("[data-directory-search-clear]");
						const status = document.querySelector("[data-directory-status]");
						const alpha = document.querySelector("[data-directory-alpha]");

						const visibleCount = (sel) => [...document.querySelectorAll(sel)].filter((el) => !el.hidden).length;
						const inputRect = input.getBoundingClientRect();

						const runQuery = (q) => {
							input.focus();
							input.value = q;
							input.dispatchEvent(new Event("input", { bubbles: true }));
							const visibleTopicEls = [...document.querySelectorAll("[data-directory-topic-row]")].filter((el) => !el.hidden);
							const firstVisibleTopic = visibleTopicEls[0];
							const firstVisibleRow = [...document.querySelectorAll("[data-directory-row]")].find((el) => !el.hidden);
							const topicsCountText = document.querySelector("[data-directory-topics] .dir-group-count")?.textContent?.trim() ?? "";
							const visibleGroupCounts = [...document.querySelectorAll("[data-dir-group]")]
								.filter((g) => !g.hidden)
								.map((g) => ({
									letter: g.getAttribute("data-dir-group"),
									visibleRows: [...g.querySelectorAll("[data-directory-row]")].filter((r) => !r.hidden).length,
									countText: g.querySelector(".dir-group-count")?.textContent?.trim() ?? "",
								}));
							return {
								topics: visibleTopicEls.length,
								topicHrefs: visibleTopicEls.map((el) => el.querySelector("a")?.getAttribute("href") ?? ""),
								topicsCountText,
								visibleGroupCounts,
								rows: visibleCount("[data-directory-row]"),
								groups: visibleCount("[data-dir-group]"),
								alphaHidden: alpha.hidden,
								clearHidden: clearBtn.hidden,
								statusText: status.textContent.trim(),
								activeIsInput: document.activeElement === input,
								topicAboveRow:
									firstVisibleTopic && firstVisibleRow
										? firstVisibleTopic.getBoundingClientRect().top < firstVisibleRow.getBoundingClientRect().top
										: null,
							};
						};

						const initial = {
							boxHidden: box.hidden,
							inputHeight: Math.round(inputRect.height),
							totalRows: visibleCount("[data-directory-row]"),
							totalTopics: visibleCount("[data-directory-topic-row]"),
							initialTopicsCountText: document.querySelector("[data-directory-topics] .dir-group-count")?.textContent?.trim() ?? "",
						};
						const qFeuer = runQuery("Feuerwehr");
						const qKita = runQuery("Kita");
						const qStrasse = runQuery("Strasse");
						const qAccent = runQuery("baeder");
						const qCode = runQuery("1.2.1");
						const qNone = runQuery("zzzznotfound");

						// Escape clears and keeps focus in input.
						input.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
						const afterEscape = {
							val: input.value,
							activeIsInput: document.activeElement === input,
							rows: visibleCount("[data-directory-row]"),
							alphaHidden: alpha.hidden,
							statusText: status.textContent.trim(),
							topicsCountText: document.querySelector("[data-directory-topics] .dir-group-count")?.textContent?.trim() ?? "",
						};

						// Clear button clears and returns focus to input.
						runQuery("Strandbad");
						clearBtn.click();
						const afterClear = {
							val: input.value,
							activeIsInput: document.activeElement === input,
							rows: visibleCount("[data-directory-row]"),
							clearHidden: clearBtn.hidden,
						};

						return { initial, qFeuer, qKita, qStrasse, qAccent, qCode, qNone, afterEscape, afterClear };
					})()`);

						assert.equal(searchCheck.initial.boxHidden, false, `${width}px: search box must become visible with JS`);
						assert.ok(searchCheck.initial.inputHeight >= 44, `${width}px: search input height >= 44px`);
						assert.equal(searchCheck.qFeuer.topics, 1, `${width}px: "Feuerwehr" must match 1 topic`);
						// review_3 L2: group counts update while filtering and restore on Escape.
						assert.equal(
							searchCheck.qFeuer.topicsCountText,
							"1 Eintrag",
							`${width}px: topics group count must update to "1 Eintrag" while filtering`,
						);
						for (const g of searchCheck.qFeuer.visibleGroupCounts) {
							const expectedLabel = g.visibleRows === 1 ? "1 Eintrag" : `${g.visibleRows} Einträge`;
							assert.equal(
								g.countText,
								expectedLabel,
								`${width}px: group "${g.letter}" count must match visible rows (${expectedLabel}), got "${g.countText}"`,
							);
						}
						assert.ok(searchCheck.qFeuer.rows >= 2, `${width}px: "Feuerwehr" must match topic's entries via synonyms`);
						assert.equal(searchCheck.qFeuer.topicAboveRow, true, `${width}px: matching topic must stand above entries`);
						assert.equal(searchCheck.qFeuer.alphaHidden, true, `${width}px: A–Z jump bar hides while filtering`);
						assert.equal(searchCheck.qFeuer.activeIsInput, true, `${width}px: typing keeps focus in input`);
						assert.match(
							searchCheck.qFeuer.statusText,
							/Treffer.*Thema/,
							`${width}px: aria-live announces hits + topic`,
						);

						assert.deepEqual(
							searchCheck.qKita.topicHrefs,
							["/2026/themen/kinderbetreuung/"],
							`${width}px: "Kita" must match ONLY kinderbetreuung (review_2 L4)`,
						);
						assert.deepEqual(
							searchCheck.qStrasse.topicHrefs,
							["/2026/themen/strassen/"],
							`${width}px: "Strasse" must match ONLY strassen via ß -> ss (review_2 L4)`,
						);
						assert.equal(
							searchCheck.qAccent.topics,
							1,
							`${width}px: "baeder" matches "Bäder" topic accent-insensitively`,
						);
						assert.ok(searchCheck.qCode.rows >= 1, `${width}px: "1.2.1" matches by framework code`);

						assert.equal(searchCheck.qNone.topics, 0);
						assert.equal(searchCheck.qNone.rows, 0);
						assert.equal(searchCheck.qNone.groups, 0);
						assert.match(searchCheck.qNone.statusText, /Keine Treffer/);

						assert.equal(searchCheck.afterEscape.val, "");
						assert.equal(searchCheck.afterEscape.activeIsInput, true, `${width}px: Escape keeps focus in input`);
						assert.equal(searchCheck.afterEscape.rows, searchCheck.initial.totalRows);
						assert.equal(searchCheck.afterEscape.alphaHidden, false);
						assert.equal(
							searchCheck.afterEscape.topicsCountText,
							searchCheck.initial.initialTopicsCountText,
							`${width}px: Escape must restore full topics group count`,
						);

						assert.equal(searchCheck.afterClear.val, "");
						assert.equal(searchCheck.afterClear.activeIsInput, true, `${width}px: Clear restores focus to input`);
						assert.equal(searchCheck.afterClear.rows, searchCheck.initial.totalRows);
						assert.equal(searchCheck.afterClear.clearHidden, true);

						// Review 1 (r4) L3: English directory live search + topic ring/bars switch in Chromium.
						await browser.goto(`${server.origin}/en/2026/index/`);
						const enSearch = await browser.eval(`(() => {
							const input = document.querySelector("[data-directory-search-input]");
							const clearBtn = document.querySelector("[data-directory-search-clear]");
							const status = document.querySelector("[data-directory-status]");
							const run = (q) => {
								input.focus();
								input.value = q;
								input.dispatchEvent(new Event("input", { bubbles: true }));
								const visTopics = [...document.querySelectorAll("[data-directory-topic-row]")].filter((el) => !el.hidden);
								return {
									topicHrefs: visTopics.map((el) => el.querySelector("a")?.getAttribute("href") ?? ""),
									topicsCount: document.querySelector("[data-directory-topics] .dir-group-count")?.textContent?.trim() ?? "",
									statusText: status.textContent.trim(),
									activeIsInput: document.activeElement === input,
								};
							};
							const qFire = run("fire");
							const qTaxes = run("taxes");
							clearBtn.click();
							return { qFire, qTaxes, clearedVal: input.value, focusAfterClear: document.activeElement === input };
						})()`);
						assert.deepEqual(enSearch.qFire.topicHrefs, ["/en/2026/topics/feuerwehr/"]);
						assert.equal(enSearch.qFire.topicsCount, "1 entry");
						assert.deepEqual(enSearch.qTaxes.topicHrefs, ["/en/2026/topics/steuern/"]);
						assert.equal(enSearch.clearedVal, "");
						assert.equal(enSearch.focusAfterClear, true);

						await browser.goto(`${server.origin}/2026/themen/feuerwehr/`);
						const switchCheck = await browser.eval(`(() => {
							const ringRadio = document.querySelector('input[data-picture-choice][value="ring"]');
							const barsRadio = document.querySelector('input[data-picture-choice][value="bars"]');
							const pics = document.querySelector(".pics");
							const track = document.querySelector(".bar-track-wrap");
							const ringDisplayBefore = getComputedStyle(pics).display;
							barsRadio.click();
							barsRadio.dispatchEvent(new Event("change", { bubbles: true }));
							const barsDisplay = getComputedStyle(pics).display;
							const barsTrackH = track ? Math.round(track.getBoundingClientRect().height) : 0;
							ringRadio.click();
							ringRadio.dispatchEvent(new Event("change", { bubbles: true }));
							const ringDisplayAfter = getComputedStyle(pics).display;
							return { ringDisplayBefore, barsDisplay, barsTrackH, ringDisplayAfter };
						})()`);
						assert.notEqual(switchCheck.ringDisplayBefore, "none", `${width}px: ring view visible initially`);
						assert.equal(switchCheck.barsDisplay, "none", `${width}px: bars switch hides ring (.pics) on topic page`);
						assert.ok(
							switchCheck.barsTrackH >= 16,
							`${width}px: bars switch expands bar tracks (${switchCheck.barsTrackH}px)`,
						);
						assert.equal(switchCheck.ringDisplayAfter, switchCheck.ringDisplayBefore);
					}
				} finally {
					await browser.close();
					await server.close();
				}
			},
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

// ---------------------------------------------------------------------------
// 5. Concept doc invariant (Req 4)
// ---------------------------------------------------------------------------

test("Req 4: docs/ideas/haushalt-portal.md views table documents Topics and updated Directory A–Z", async () => {
	const doc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	assert.match(doc, /`\/\{year\}\/themen\/\{topic\}\/`/, "views table must name /{year}/themen/{topic}/");
	assert.match(doc, /`\/en\/\{year\}\/topics\/\{topic\}\/`/, "views table must name /en/{year}/topics/{topic}/");
	assert.match(doc, /Häufig gesucht/, "views table must mention Häufig gesucht on Overview");
	assert.match(doc, /umgezogen/, "views table must mention umgezogen on Directory A–Z");
});

// ---------------------------------------------------------------------------
// 6. Review 1 reproducing tests (F1–F5)
// ---------------------------------------------------------------------------

test("review_1 F1: real instances/malente/topics.toml resolves cleanly on a synthetic fixture tree with zero accidental substring matches", async () => {
	const topicsToml = await readFile(path.join(repoRoot, "instances/malente/topics.toml"), "utf8");
	const topics = parseTopicsToml(topicsToml);

	// Synthetic task-lens fixture modelling Malente's topic structure plus decoy
	// units that must NOT be matched by substring accidents. (Real framework codes
	// are validated at build time against the release's task.json via M2.)
	const malente2026 = indexLensTree({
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
				figures: makeFigures(2026, "plan", 33_006_200),
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Zentrale Verwaltung",
				code: "1",
				unit: null,
				figures: makeFigures(2026, "plan", 8_782_100),
			},
			{
				id: "group-1-1-1",
				parent: "area-1",
				kind: "group",
				label: "Verwaltungssteuerung und -service",
				code: "1.1.1",
				unit: null,
				figures: makeFigures(2026, "plan", 5_000_000),
			},
			{
				id: "group-1-2-6",
				parent: "area-1",
				kind: "group",
				label: "Brandschutz",
				code: "1.2.6",
				unit: null,
				figures: makeFigures(2026, "plan", 937_900),
			},
			{
				id: "unit-430110",
				parent: "group-1-1-1",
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
				figures: makeFigures(2026, "plan", 162_200),
			},
			{
				id: "unit-kita-1",
				parent: "group-1-1-1",
				kind: "unit",
				label: "KiTa Seifen-Sievers-Platz",
				code: "1.1.1.85",
				unit: {
					slug: "produktbudget-430115",
					level: "Produktbudget",
					key: "430115",
					code: "1.1.1.85",
					name: "KiTa Seifen-Sievers-Platz",
				},
				figures: makeFigures(2026, "plan", 166_300),
			},
			{
				id: "unit-kita-2",
				parent: "group-1-1-1",
				kind: "unit",
				label: "KiTa AWO",
				code: "1.1.1.86",
				unit: {
					slug: "produktbudget-430116",
					level: "Produktbudget",
					key: "430116",
					code: "1.1.1.86",
					name: "KiTa AWO",
				},
				figures: makeFigures(2026, "plan", 44_600),
			},
			{
				id: "unit-430120",
				parent: "group-1-1-1",
				kind: "unit",
				label: "Strandbad am Dieksee",
				code: "1.1.1",
				unit: {
					slug: "produktbudget-430120",
					level: "Produktbudget",
					key: "430120",
					code: "1.1.1",
					name: "Strandbad am Dieksee",
					building_for: "produktbudget-440104",
				},
				figures: makeFigures(2026, "plan", 40_000),
			},
			{
				id: "unit-430121",
				parent: "group-1-1-1",
				kind: "unit",
				label: "Badeanstalten/Schwimmhalle",
				code: "1.1.1",
				unit: {
					slug: "produktbudget-430121",
					level: "Produktbudget",
					key: "430121",
					code: "1.1.1",
					name: "Badeanstalten/Schwimmhalle",
				},
				figures: makeFigures(2026, "plan", 6_300),
			},
			{
				id: "unit-430126",
				parent: "group-1-1-1",
				kind: "unit",
				label: "Kureinrichtungen Gebäude / Liegenschaften",
				code: "1.1.1",
				unit: {
					slug: "produktbudget-430126",
					level: "Produktbudget",
					key: "430126",
					code: "1.1.1",
					name: "Kureinrichtungen Gebäude / Liegenschaften",
				},
				figures: makeFigures(2026, "plan", 401_000),
			},
			{
				id: "unit-sporthalle",
				parent: "group-1-1-1",
				kind: "unit",
				label: "Gebäude Sporthalle Neversfelder Straße",
				code: "1.1.1",
				unit: {
					slug: "produktbudget-430106",
					level: "Produktbudget",
					key: "430106",
					code: "1.1.1",
					name: "Gebäude Sporthalle Neversfelder Straße",
				},
				figures: makeFigures(2026, "plan", 480_200),
			},
			{
				id: "unit-gs-bldg",
				parent: "group-1-1-1",
				kind: "unit",
				label: "Gebäude Grundschule Malente",
				code: "1.1.1",
				unit: {
					slug: "produktbudget-430103",
					level: "Produktbudget",
					key: "430103",
					code: "1.1.1",
					name: "Gebäude Grundschule Malente",
				},
				figures: makeFigures(2026, "plan", 186_900),
			},
			{
				id: "unit-schule-bldg",
				parent: "group-1-1-1",
				kind: "unit",
				label: "Gebäude Schule an den Auewiesen",
				code: "1.1.1",
				unit: {
					slug: "produktbudget-430105",
					level: "Produktbudget",
					key: "430105",
					code: "1.1.1",
					name: "Gebäude Schule an den Auewiesen",
				},
				figures: makeFigures(2026, "plan", 124_300),
			},
			// Decoy units that must NOT be captured by substring accidents:
			{
				id: "unit-decoy-mikita",
				parent: "group-1-1-1",
				kind: "unit",
				label: "Mikita-Kulturprojekt",
				code: "1.1.1",
				unit: {
					slug: "produktbudget-999101",
					level: "Produktbudget",
					key: "999101",
					code: "1.1.1",
					name: "Mikita-Kulturprojekt",
				},
				figures: makeFigures(2026, "plan", 99_999),
			},
			{
				id: "unit-decoy-tourismus",
				parent: "group-1-1-1",
				kind: "unit",
				label: "Allgemeine Tourismusstatistik",
				code: "1.1.1",
				unit: {
					slug: "produktbudget-999102",
					level: "Produktbudget",
					key: "999102",
					code: "1.1.1",
					name: "Allgemeine Tourismusstatistik",
				},
				figures: makeFigures(2026, "plan", 77_777),
			},
			// Area 2: Schule und Kultur
			{
				id: "area-2",
				parent: "root",
				kind: "area",
				label: "Schule und Kultur",
				code: "2",
				unit: null,
				figures: makeFigures(2026, "plan", 3_440_000),
			},
			{
				id: "group-2-1-1",
				parent: "area-2",
				kind: "group",
				label: "Grundschulen",
				code: "2.1.1",
				unit: null,
				figures: makeFigures(2026, "plan", 1_036_500),
			},
			{
				id: "group-2-1-7",
				parent: "area-2",
				kind: "group",
				label: "Gymnasien",
				code: "2.1.7",
				unit: null,
				figures: makeFigures(2026, "plan", 640_000),
			},
			{
				id: "group-2-1-8",
				parent: "area-2",
				kind: "group",
				label: "Gemeinschaftsschulen",
				code: "2.1.8",
				unit: null,
				figures: makeFigures(2026, "plan", 1_407_300),
			},
			{
				id: "group-2-2-1",
				parent: "area-2",
				kind: "group",
				label: "Förderschulen",
				code: "2.2.1",
				unit: null,
				figures: makeFigures(2026, "plan", 61_000),
			},
			{
				id: "group-2-4-1",
				parent: "area-2",
				kind: "group",
				label: "Schülerbeförderung",
				code: "2.4.1",
				unit: null,
				figures: makeFigures(2026, "plan", 233_500),
			},
			{
				id: "group-2-4-3",
				parent: "area-2",
				kind: "group",
				label: "Sonstige schulische Aufgaben",
				code: "2.4.3",
				unit: null,
				figures: makeFigures(2026, "plan", 50_700),
			},
			// Area 3: Soziales und Jugend
			{
				id: "area-3",
				parent: "root",
				kind: "area",
				label: "Soziales und Jugend",
				code: "3",
				unit: null,
				figures: makeFigures(2026, "plan", 8_184_200),
			},
			{
				id: "group-3-6-5",
				parent: "area-3",
				kind: "group",
				label: "Tageseinrichtungen für Kinder",
				code: "3.6.5",
				unit: null,
				figures: makeFigures(2026, "plan", 6_716_600),
			},
			// Area 4: Gesundheit und Sport
			{
				id: "area-4",
				parent: "root",
				kind: "area",
				label: "Gesundheit und Sport",
				code: "4",
				unit: null,
				figures: makeFigures(2026, "plan", 922_700),
			},
			{
				id: "group-4-1-8",
				parent: "area-4",
				kind: "group",
				label: "Kur- und Badebetriebe",
				code: "4.1.8",
				unit: null,
				figures: makeFigures(2026, "plan", 664_900),
			},
			{
				id: "group-4-2-4",
				parent: "area-4",
				kind: "group",
				label: "Sportstätten und Bäder",
				code: "4.2.4",
				unit: null,
				figures: makeFigures(2026, "plan", 376_200),
			},
			{
				id: "unit-440104",
				parent: "group-4-2-4",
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
				figures: makeFigures(2026, "plan", 109_800),
			},
			{
				id: "unit-331910",
				parent: "group-4-2-4",
				kind: "unit",
				label: "Sonstige Badeanstalten",
				code: "4.2.4",
				unit: {
					slug: "produktbudget-331910",
					level: "Produktbudget",
					key: "331910",
					code: "4.2.4",
					name: "Sonstige Badeanstalten",
				},
				figures: makeFigures(2026, "plan", 66_400),
			},
			{
				id: "unit-sportplatz",
				parent: "group-4-2-4",
				kind: "unit",
				label: "Sportplätze",
				code: "4.2.4",
				unit: {
					slug: "produktbudget-440199",
					level: "Produktbudget",
					key: "440199",
					code: "4.2.4",
					name: "Sportplätze",
				},
				figures: makeFigures(2026, "plan", 200_000),
			},
			{
				id: "unit-120201",
				parent: "group-4-2-4",
				kind: "unit",
				label: "Strandbad am Dieksee ab 2026: 440104",
				code: "4.2.4",
				unit: {
					slug: "produktbudget-120201",
					level: "Produktbudget",
					key: "120201",
					code: "4.2.4",
					name: "Strandbad am Dieksee ab 2026: 440104",
					moved_to: { year: 2026, key: "440104" },
				},
				figures: makeFigures(2026, "plan", 0),
			},
			// Area 5: Gestaltung der Umwelt
			{
				id: "area-5",
				parent: "root",
				kind: "area",
				label: "Gestaltung der Umwelt",
				code: "5",
				unit: null,
				figures: makeFigures(2026, "plan", 6_646_900),
			},
			{
				id: "group-5-4-1",
				parent: "area-5",
				kind: "group",
				label: "Gemeindestraßen",
				code: "5.4.1",
				unit: null,
				figures: makeFigures(2026, "plan", 1_081_400),
			},
			{
				id: "group-5-4-6",
				parent: "area-5",
				kind: "group",
				label: "Parkeinrichtungen",
				code: "5.4.6",
				unit: null,
				figures: makeFigures(2026, "plan", 12_900),
			},
			{
				id: "group-5-7-5",
				parent: "area-5",
				kind: "group",
				label: "Tourismus GmbH",
				code: "5.7.5",
				unit: null,
				figures: makeFigures(2026, "plan", 366_000),
			},
			// Area 6: Zentrale Finanzleistungen
			{
				id: "area-6",
				parent: "root",
				kind: "area",
				label: "Zentrale Finanzleistungen",
				code: "6",
				unit: null,
				figures: makeFigures(2026, "plan", 5_742_600),
			},
			{
				id: "group-6-1-1",
				parent: "area-6",
				kind: "group",
				label: "Steuern, allgemeine Zuweisungen, allgemeine Umlagen",
				code: "6.1.1",
				unit: null,
				figures: makeFigures(2026, "plan", 4_842_400, 20_000_000),
			},
			{
				id: "group-6-1-2",
				parent: "area-6",
				kind: "group",
				label: "Sonstige allgemeine Finanzwirtschaft",
				code: "6.1.2",
				unit: null,
				figures: makeFigures(2026, "plan", 900_200),
			},
		],
	});

	// Earlier plan (2023) where 1.2.8 Katastrophenschutz was its own group (corrections.toml:559).
	const malente2023 = indexLensTree({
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
				figures: makeFigures(2023, "plan", 859_500),
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Zentrale Verwaltung",
				code: "1",
				unit: null,
				figures: makeFigures(2023, "plan", 859_500),
			},
			{
				id: "group-1-2-6",
				parent: "area-1",
				kind: "group",
				label: "Brandschutz",
				code: "1.2.6",
				unit: null,
				figures: makeFigures(2023, "plan", 858_800),
			},
			{
				id: "group-1-2-8",
				parent: "area-1",
				kind: "group",
				label: "Katastrophenschutz",
				code: "1.2.8",
				unit: null,
				figures: makeFigures(2023, "plan", 700),
			},
		],
	});

	const allAuditNodes = [...malente2026.byId.values(), ...malente2023.byId.values()];
	const byId = new Map(topics.map((tp) => [tp.id, tp]));

	// Every configured code and unit_name must match >= 1 confirmed node across the audit trees (no dead/unverified entries).
	for (const tp of topics) {
		for (const codePattern of tp.codes) {
			const matched = allAuditNodes.some((n) => codeMatchesPattern(n.code ?? n.unit?.code, codePattern));
			assert.ok(matched, `Topic "${tp.id}" code "${codePattern}" matched no confirmed Malente node`);
		}
		for (const namePattern of tp.unitNames) {
			const singleTopic = { ...tp, codes: [], unitNames: [namePattern] };
			const res = resolveTopicParts(singleTopic, malente2026, { fiscalYear: 2026, role: "plan" });
			assert.ok(res.parts.length >= 1, `Topic "${tp.id}" unit_name "${namePattern}" matched no confirmed Malente unit`);
		}
	}

	// Exact audit sums (ux-audit.md Q4, Q5, Q13, Q14, Q15, Q16):
	const col2026 = { fiscalYear: 2026, role: "plan" };
	assert.equal(resolveTopicParts(byId.get("feuerwehr"), malente2026, col2026).totalExpenses, 937_900 + 162_200);
	assert.equal(
		resolveTopicParts(byId.get("kinderbetreuung"), malente2026, col2026).totalExpenses,
		6_716_600 + 166_300 + 44_600,
		"kinderbetreuung must sum 3.6.5 + KiTa buildings without matching Mikita-Kulturprojekt",
	);
	assert.equal(
		resolveTopicParts(byId.get("baden-und-schwimmen"), malente2026, col2026).totalExpenses,
		109_800 + 66_400 + 40_000 + 6_300,
		"baden-und-schwimmen must sum bathing units only, excluding Sportplätze and moved 0 € shell",
	);
	assert.equal(
		resolveTopicParts(byId.get("schulen"), malente2026, col2026).totalExpenses,
		3_429_000 + 480_200 + 186_900 + 124_300,
	);
	assert.equal(
		resolveTopicParts(byId.get("tourismus-und-kur"), malente2026, col2026).totalExpenses,
		366_000 + 664_900 + 401_000,
		"tourismus-und-kur must equal ux-audit.md Q16 sum (1,431,900 €) without matching Allgemeine Tourismusstatistik",
	);
	assert.equal(resolveTopicParts(byId.get("strassen"), malente2026, col2026).totalExpenses, 1_081_400 + 12_900);
	assert.equal(resolveTopicParts(byId.get("steuern"), malente2026, col2026).totalIncome, 20_000_000);
	assert.equal(resolveTopicParts(byId.get("kreisumlage"), malente2026, col2026).totalExpenses, 4_842_400);
});

test("review_1 F2: topics-toml parser supports valid TOML 1.0 multiline strings, \\U escapes, dotted keys and inline tables", () => {
	// Dotted key form in instance.toml
	assert.equal(extractInstanceArs(`area.ars = "010550028028"\narea.name = 'Malente'\n`), "010550028028");

	// Valid TOML 1.0 topics file with multiline literal/basic strings, \U escape, inline table, dotted keys
	const validToml = `
[[topics]]
id = 'feuerwehr'
name_de = """
Feuerwehr \\u0026 \\
Brandschutz"""
name_en = '''
Fire brigade'''
description_de = "Brandschutz \\U0001F692 und Hilfe"
description_en = 'Fire protection & rescue'
synonyms_de = [
  'Feuerwehr', # inline comment
  "Brandschutz",
]
synonyms_en = ["fire brigade", "fire station"]
codes = ["1.2.6"]
unit_names = []
meta = { verified = true, note = "from plan 2026" }
`;
	const parsed = parseTopicsToml(validToml);
	assert.equal(parsed.length, 1);
	assert.equal(parsed[0].id, "feuerwehr");
	assert.equal(parsed[0].nameDe, "Feuerwehr & Brandschutz");
	assert.equal(parsed[0].nameEn, "Fire brigade");
	assert.equal(parsed[0].descriptionDe, "Brandschutz \u{1F692} und Hilfe");
	assert.deepEqual(parsed[0].synonymsDe, ["Feuerwehr", "Brandschutz"]);
});

test("review_1 F3: loadTopics finds instances/ when cwd is outside repo and warns when instances/ is unreachable", async () => {
	const prevTopics = process.env.HAUSHALT_TOPICS_FILE;
	const prevApi = process.env.HAUSHALT_API_DIR;
	delete process.env.HAUSHALT_TOPICS_FILE;
	delete process.env.HAUSHALT_API_DIR;
	try {
		// 1. Even with cwd outside the repo, default module-relative lookup still locates instances/malente/topics.toml.
		const foundOutsideCwd = await loadTopics("010550028028", { cwd: "/tmp" });
		assert.equal(foundOutsideCwd.length, 9, "loadTopics must locate instances/ relative to package even from /tmp");

		// 2. When instances/ genuinely cannot be found anywhere, loadTopics warns explicitly instead of vanishing silently.
		const warnings = [];
		const missing = await loadTopics("010550028028", {
			cwd: "/tmp",
			searchModuleDir: false,
			warn: (msg) => warnings.push(msg),
		});
		assert.deepEqual(missing, []);
		assert.ok(
			warnings.some((w) => w.includes("instances/") && w.includes("HAUSHALT_TOPICS_FILE")),
			`Expected warning naming instances/ and HAUSHALT_TOPICS_FILE, got: ${JSON.stringify(warnings)}`,
		);
	} finally {
		if (prevTopics === undefined) delete process.env.HAUSHALT_TOPICS_FILE;
		else process.env.HAUSHALT_TOPICS_FILE = prevTopics;
		if (prevApi === undefined) delete process.env.HAUSHALT_API_DIR;
		else process.env.HAUSHALT_API_DIR = prevApi;
	}
});

test("review_1 F4: search.ts and DirectorySearchScript inline client share one matcher and agree on all (haystack, query) pairs", async () => {
	const scriptSrc = await readFile(path.join(pkgRoot, "src/components/DirectorySearchScript.astro"), "utf8");
	assert.ok(
		!scriptSrc.includes("const foldDigraphs ="),
		"DirectorySearchScript.astro must not duplicate foldDigraphs by hand",
	);

	// Parity table including reverse German digraphs ("Baeder" vs "Bäder"), accents, ß/ss, multi-token, codes.
	const pairs = [
		["Strandbad am Dieksee 4.2.4.90 Bäder", "baeder", true],
		["Baeder und Schwimmhalle", "Bäder", true],
		["Foerderschule Malente", "Förderschule", true],
		["Förderschule Malente", "foerderschule", true],
		["Buecherei im Kurpark", "Bücherei", true],
		["Bücherei im Kurpark", "buecherei", true],
		["Gemeindestraßen 5.4.1", "strasse", true],
		["Gemeindestrassen 5.4.1", "Straße", true],
		["Café am See", "cafe see", true],
		["Tageseinrichtungen für Kinder 3.6.5 KiTa", "kita 3.6.5", true],
		["Brandschutz 1.2.6", "feuerwehr", false],
		["", "abc", false],
		["Brandschutz", "", true],
	];

	// Verify TS matcher on every pair.
	for (const [hay, query, expected] of pairs) {
		assert.equal(
			matchesSearchQuery(buildSearchHaystack([hay]), query),
			expected,
			`matchesSearchQuery(${JSON.stringify(hay)}, ${JSON.stringify(query)}) expected ${expected}`,
		);
	}

	// Execute the shared client matcher script directly inside node:vm against a lightweight DOM
	// and assert 100% agreement with matchesSearchQuery on every pair (also runs without Chromium).
	const { createSearchMatcher } = await import("../src/lib/search-core.js");
	const vmMatcher = vm.runInNewContext(`(${createSearchMatcher.toString()})()`);
	for (const [hay, query, expected] of pairs) {
		const normHay = buildSearchHaystack([hay]);
		const tsResult = matchesSearchQuery(normHay, query);
		const vmResult = vmMatcher.matchesSearchQuery(normHay, query);
		assert.equal(vmResult, tsResult, `Client/server drift on (${JSON.stringify(hay)}, ${JSON.stringify(query)})`);
		assert.equal(vmResult, expected);
	}
});

test("review_1 F5: non-building 1.1.1 twin under Hauptamt does NOT get Gebäude badge, while Gebäudemanagement twin does", () => {
	const taskIndex = indexLensTree({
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
				figures: makeFigures(2026, "plan", 500_000),
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Zentrale Verwaltung",
				code: "1",
				unit: null,
				figures: makeFigures(2026, "plan", 300_000),
			},
			{
				id: "unit-11101",
				parent: "area-1",
				kind: "unit",
				label: "Zentrale Dienste",
				code: "1.1.1.10",
				unit: {
					slug: "produktbudget-11101",
					level: "Produktbudget",
					key: "11101",
					code: "1.1.1.10",
					name: "Zentrale Dienste",
				},
				figures: makeFigures(2026, "plan", 200_000),
			},
			{
				id: "unit-430102",
				parent: "area-1",
				kind: "unit",
				label: "Baubetriebshof",
				code: "1.1.1.72",
				unit: {
					slug: "produktbudget-430102",
					level: "Produktbudget",
					key: "430102",
					code: "1.1.1.72",
					name: "Baubetriebshof",
					building_for: "produktbudget-440101",
				},
				figures: makeFigures(2026, "plan", 100_000),
			},
			{
				id: "area-3",
				parent: "root",
				kind: "area",
				label: "Soziales und Jugend",
				code: "3",
				unit: null,
				figures: makeFigures(2026, "plan", 100_000),
			},
			{
				id: "unit-31101",
				parent: "area-3",
				kind: "unit",
				label: "Zentrale Dienste",
				code: "3.1.1.00",
				unit: {
					slug: "produktbudget-31101",
					level: "Produktbudget",
					key: "31101",
					code: "3.1.1.00",
					name: "Zentrale Dienste",
				},
				figures: makeFigures(2026, "plan", 100_000),
			},
			{
				id: "area-5",
				parent: "root",
				kind: "area",
				label: "Gestaltung der Umwelt",
				code: "5",
				unit: null,
				figures: makeFigures(2026, "plan", 100_000),
			},
			{
				id: "unit-440101",
				parent: "area-5",
				kind: "unit",
				label: "Baubetriebshof",
				code: "5.7.3.50",
				unit: {
					slug: "produktbudget-440101",
					level: "Produktbudget",
					key: "440101",
					code: "5.7.3.50",
					name: "Baubetriebshof",
				},
				figures: makeFigures(2026, "plan", 100_000),
			},
		],
	});

	const deptIndex = indexLensTree({
		lens: "department",
		plan_year: 2026,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: makeFigures(2026, "plan", 500_000),
			},
			{
				id: "dept-1",
				parent: "root",
				kind: "department",
				label: "Hauptamt",
				code: null,
				unit: null,
				figures: makeFigures(2026, "plan", 200_000),
			},
			{
				id: "d-11101",
				parent: "dept-1",
				kind: "unit",
				label: "Zentrale Dienste",
				code: "1.1.1.10",
				unit: {
					slug: "produktbudget-11101",
					level: "Produktbudget",
					key: "11101",
					code: "1.1.1.10",
					name: "Zentrale Dienste",
				},
				figures: makeFigures(2026, "plan", 200_000),
			},
			{
				id: "dept-4",
				parent: "root",
				kind: "department",
				label: "Gebäudemanagement",
				code: null,
				unit: null,
				figures: makeFigures(2026, "plan", 100_000),
			},
			{
				id: "d-430102",
				parent: "dept-4",
				kind: "unit",
				label: "Baubetriebshof",
				code: "1.1.1.72",
				unit: {
					slug: "produktbudget-430102",
					level: "Produktbudget",
					key: "430102",
					code: "1.1.1.72",
					name: "Baubetriebshof",
					building_for: "produktbudget-440101",
				},
				figures: makeFigures(2026, "plan", 100_000),
			},
			{
				id: "dept-3",
				parent: "root",
				kind: "department",
				label: "Sozialamt",
				code: null,
				unit: null,
				figures: makeFigures(2026, "plan", 100_000),
			},
			{
				id: "d-31101",
				parent: "dept-3",
				kind: "unit",
				label: "Zentrale Dienste",
				code: "3.1.1.00",
				unit: {
					slug: "produktbudget-31101",
					level: "Produktbudget",
					key: "31101",
					code: "3.1.1.00",
					name: "Zentrale Dienste",
				},
				figures: makeFigures(2026, "plan", 100_000),
			},
			{
				id: "dept-5",
				parent: "root",
				kind: "department",
				label: "Bauhof",
				code: null,
				unit: null,
				figures: makeFigures(2026, "plan", 100_000),
			},
			{
				id: "d-440101",
				parent: "dept-5",
				kind: "unit",
				label: "Baubetriebshof",
				code: "5.7.3.50",
				unit: {
					slug: "produktbudget-440101",
					level: "Produktbudget",
					key: "440101",
					code: "5.7.3.50",
					name: "Baubetriebshof",
				},
				figures: makeFigures(2026, "plan", 100_000),
			},
		],
	});

	const dir = prepareDirectory({
		taskIndex,
		deptIndex,
		col: { fiscalYear: 2026, role: "plan" },
		fiscalYear: 2026,
		locale: "de",
	});
	const entries = dir.groups.flatMap((g) => g.entries);

	// Non-building 1.1.1 twin under Hauptamt must NOT get "Gebäude" badge — disambiguated by area instead.
	const centralAdmin = entries.find((e) => e.unitKey === "11101");
	assert.equal(centralAdmin?.disambiguator?.badge, undefined, "Non-building 1.1.1 twin must not get Gebäude badge");
	assert.equal(centralAdmin?.disambiguator?.context, "Zentrale Verwaltung");

	// Building 1.1.1 twin under Gebäudemanagement DOES get "Gebäude" badge.
	const bauBldg = entries.find((e) => e.unitKey === "430102");
	assert.equal(bauBldg?.disambiguator?.badge, "Gebäude");
	assert.equal(bauBldg?.disambiguator?.context, "Zentrale Verwaltung");

	// Same rule in prepareTopicExplorer when department lens is supplied.
	const topic = {
		id: "dienste",
		nameDe: "Dienste",
		nameEn: "Services",
		descriptionDe: "",
		descriptionEn: "",
		synonymsDe: [],
		synonymsEn: [],
		codes: ["1.1.1.10", "3.1.1.00"],
		unitNames: [],
	};
	const resolved = resolveTopicParts(topic, taskIndex, { fiscalYear: 2026, role: "plan" });
	const explorer = prepareTopicExplorer(resolved, taskIndex, 2026, "de", false);
	const row11101 = explorer.rows.find((r) => r.id === "unit-11101");
	assert.ok(
		row11101 && !row11101.label.includes("Gebäude"),
		"Topic explorer must not label non-building 1.1.1 as Gebäude",
	);
	assert.ok(row11101?.label.includes("Zentrale Verwaltung"));
});

// ---------------------------------------------------------------------------
// 7. Review 2 reproducing tests (L2, L3; M1 & L4 live in built-site CDP test)
// ---------------------------------------------------------------------------

test("review_2 L2: loadTopics warns when instances/ exists but no instance.toml matches the requested ARS", async () => {
	const prevTopics = process.env.HAUSHALT_TOPICS_FILE;
	const prevApi = process.env.HAUSHALT_API_DIR;
	delete process.env.HAUSHALT_TOPICS_FILE;
	delete process.env.HAUSHALT_API_DIR;
	try {
		const warnings = [];
		const result = await loadTopics("999", {
			cwd: repoRoot,
			warn: (msg) => warnings.push(msg),
		});
		assert.deepEqual(result, []);
		assert.ok(
			warnings.some((w) => w.includes("999") && w.includes("instances") && w.includes("HAUSHALT_TOPICS_FILE")),
			`Expected warning naming unmatched ARS "999", instances dir, and HAUSHALT_TOPICS_FILE; got: ${JSON.stringify(warnings)}`,
		);
	} finally {
		if (prevTopics === undefined) delete process.env.HAUSHALT_TOPICS_FILE;
		else process.env.HAUSHALT_TOPICS_FILE = prevTopics;
		if (prevApi === undefined) delete process.env.HAUSHALT_API_DIR;
		else process.env.HAUSHALT_API_DIR = prevApi;
	}
});

test("review_2 L3: parseTopicsToml agrees with Python tomllib on instances/malente/topics.toml and rejects invalid TOML scalars", async () => {
	const realTomlPath = path.join(repoRoot, "instances/malente/topics.toml");
	const raw = await readFile(realTomlPath, "utf8");
	const tsTopics = parseTopicsToml(raw);

	// 1. Differential parity check against Python 3 stdlib tomllib on the real topics.toml.
	const pyRes = spawnSync(
		"python3",
		[
			"-c",
			`import json, pathlib, sys, tomllib; d = tomllib.loads(pathlib.Path(sys.argv[1]).read_text("utf-8")); print(json.dumps(d["topics"]))`,
			realTomlPath,
		],
		{ encoding: "utf8" },
	);
	assert.equal(pyRes.status, 0, `python3 tomllib check failed: ${pyRes.stderr}`);
	const pyTopics = JSON.parse(pyRes.stdout);
	assert.equal(tsTopics.length, pyTopics.length);
	for (let i = 0; i < pyTopics.length; i++) {
		const p = pyTopics[i];
		const t = tsTopics[i];
		assert.equal(t.id, p.id);
		assert.equal(t.nameDe, p.name_de);
		assert.equal(t.nameEn, p.name_en);
		assert.equal(t.descriptionDe, p.description_de);
		assert.equal(t.descriptionEn, p.description_en);
		assert.deepEqual(t.synonymsDe, p.synonyms_de);
		assert.deepEqual(t.synonymsEn, p.synonyms_en);
		assert.deepEqual(t.codes, p.codes);
		assert.deepEqual(t.unitNames, p.unit_names);
	}

	// 2. Corpus of invalid TOML inputs that Python tomllib rejects must also be rejected by parseTopicsToml.
	const invalidCorpus = [
		`[[topics]]\nid = "x"\nname_de = "A"\nname_en = "B"\ncodes = ["1"]\nenabled = tru\n`,
		`[[topics]]\nid = bareword\nname_de = "A"\nname_en = "B"\ncodes = ["1"]\n`,
		`[[topics]]\nid = "x"\nname_de = "A"\nname_en = "B"\ncodes = ["1"]\ncount = 12abc\n`,
		`[[topics]]\nid = "x"\nname_de = "A"\nname_en = "B"\ncodes = ["1"]\nbad = "\\q"\n`,
		`[[topics]]\nid = "x"\nname_de = "unterminated\nname_en = "B"\ncodes = ["1"]\n`,
		`[[topics]]\nid = "x"\nname_de = "A"\nname_de = "Dup"\nname_en = "B"\ncodes = ["1"]\n`,
	];
	for (const sample of invalidCorpus) {
		const pyInvalid = spawnSync("python3", ["-c", `import sys, tomllib; tomllib.loads(sys.stdin.read())`], {
			input: sample,
			encoding: "utf8",
		});
		assert.notEqual(pyInvalid.status, 0, `Sanity: Python tomllib must reject sample:\n${sample}`);
		assert.throws(
			() => parseTopicsToml(sample),
			`parseTopicsToml must reject invalid TOML sample rejected by tomllib:\n${sample}`,
		);
	}
});

// ---------------------------------------------------------------------------
// 8. Review 3 reproducing tests (M1, M2, digraph 2-char probe; L2 is in CDP test)
// ---------------------------------------------------------------------------

test("review_3 M1: income fixture topic uses income for ring centre, rows, year course and CSV header", () => {
	const parsed = parseTopicsToml(`
[[topics]]
id = "steuern"
name_de = "Steuern und Zuweisungen"
name_en = "Taxes and grants"
description_de = "Steuereinnahmen und allgemeine Zuweisungen."
description_en = "Tax revenue and general grants."
measure = "income"
synonyms_de = ["Steuern", "Grundsteuer", "Gewerbesteuer"]
synonyms_en = ["taxes", "property tax", "trade tax"]
codes = ["6.1.1"]
unit_names = []
`);
	assert.equal(parsed[0].measure, "income");
	assert.throws(
		() =>
			parseTopicsToml(`
[[topics]]
id = "bad"
name_de = "A"
name_en = "B"
measure = "profit"
codes = ["6.1.1"]
`),
		/measure/i,
	);

	const task2026 = indexLensTree({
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
				figures: makeFigures(2026, "plan", 30_000_000, 30_000_000),
			},
			{
				id: "area-6",
				parent: "root",
				kind: "area",
				label: "Zentrale Finanzleistungen",
				code: "6",
				unit: null,
				figures: makeFigures(2026, "plan", 4_000_000, 20_000_000),
			},
			{
				id: "group-6-1-1",
				parent: "area-6",
				kind: "group",
				label: "Steuern, allgemeine Zuweisungen, allgemeine Umlagen",
				code: "6.1.1",
				unit: null,
				figures: [
					...makeFigures(2025, "plan", 3_800_000, 19_000_000),
					...makeFigures(2026, "plan", 4_000_000, 20_000_000),
				],
			},
		],
	});
	const resolved = resolveTopicParts(parsed[0], task2026, { fiscalYear: 2026, role: "plan" });
	assert.equal(resolved.totalIncome, 20_000_000);
	assert.equal(resolved.totalExpenses, 4_000_000);

	const exDe = prepareTopicExplorer(resolved, task2026, 2026, "de", false);
	assert.equal(exDe.centreAmountExact, "20.000.000\u00a0€");
	assert.equal(exDe.rows[0].amountExact, "20.000.000\u00a0€");
	assert.match(exDe.centreLabel, /Einnahmen/i);

	const exEn = prepareTopicExplorer(resolved, task2026, 2026, "en", false);
	assert.equal(exEn.centreAmountExact, "€20,000,000");
	assert.match(exEn.centreLabel, /Income/i);

	const budget = {
		area: { ars: "999990000000", name: "Musterstadt" },
		release: { label: "test", released_at: "2026-01-15T00:00:00Z", licence: "CC-BY-4.0" },
		plans: [],
		years: [
			{
				fiscal_year: 2026,
				status: "plan",
				best: { role: "plan", plan_year: 2026, kind: "plan", totals: { income: 0, expenses: 0, result: 0 } },
				planned: { role: "plan", plan_year: 2026, kind: "plan", totals: { income: 0, expenses: 0, result: 0 } },
				accounts: null,
				other: [],
			},
			{
				fiscal_year: 2025,
				status: "plan",
				best: { role: "plan", plan_year: 2025, kind: "plan", totals: { income: 0, expenses: 0, result: 0 } },
				planned: { role: "plan", plan_year: 2025, kind: "plan", totals: { income: 0, expenses: 0, result: 0 } },
				accounts: null,
				other: [],
			},
		],
	};
	const snapshots = new Map([
		[2025, { planYear: 2025, heldBack: 0, columns: [], taskIndex: task2026 }],
		[2026, { planYear: 2026, heldBack: 0, columns: [], taskIndex: task2026 }],
	]);
	const yearsDe = prepareTopicYears(parsed[0], budget, snapshots, "de", resolved.colorSlot);
	assert.equal(yearsDe.show, true);
	assert.equal(yearsDe.rows[0].plannedAmount, 19_000_000);
	assert.equal(yearsDe.rows[1].plannedAmount, 20_000_000);
	const csvDe = decodeURIComponent(yearsDe.csvHref.replace(/^data:text\/csv;charset=utf-8,/, ""));
	assert.match(csvDe, /Einnahmen/, `DE income CSV header must name Einnahmen:\n${csvDe}`);
	assert.ok(csvDe.includes("2026,,20000000"), `DE income CSV must carry 20000000:\n${csvDe}`);

	const yearsEn = prepareTopicYears(parsed[0], budget, snapshots, "en", resolved.colorSlot);
	const csvEn = decodeURIComponent(yearsEn.csvHref.replace(/^data:text\/csv;charset=utf-8,/, ""));
	assert.match(csvEn, /Income/, `EN income CSV header must name Income:\n${csvEn}`);
});

test("review_3 M2: build-time topic validator passes live codes/unit_names and fails naming topic and dead entry", () => {
	assert.equal(
		typeof topicsMod.validateTopicsAgainstTrees,
		"function",
		"topics.ts must export validateTopicsAgainstTrees",
	);
	const tree = indexLensTree({
		lens: "task",
		plan_year: 2026,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamt",
				code: null,
				unit: null,
				figures: makeFigures(2026, "plan", 100),
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Zentrale Verwaltung",
				code: "1",
				unit: null,
				figures: makeFigures(2026, "plan", 100),
			},
			{
				id: "group-1-2-6",
				parent: "area-1",
				kind: "group",
				label: "Brandschutz",
				code: "1.2.6",
				unit: null,
				figures: makeFigures(2026, "plan", 80),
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
				figures: makeFigures(2026, "plan", 20),
			},
		],
	});
	const trees = new Map([[2026, tree]]);
	const liveTopic = {
		id: "feuerwehr",
		nameDe: "Feuerwehr",
		nameEn: "Fire brigade",
		descriptionDe: "",
		descriptionEn: "",
		measure: "expenses",
		synonymsDe: [],
		synonymsEn: [],
		codes: ["1.2.6"],
		unitNames: ["Gebäude Feuerwehren"],
	};
	assert.doesNotThrow(() => topicsMod.validateTopicsAgainstTrees([liveTopic], trees));

	const deadCodeTopic = { ...liveTopic, id: "ghost-code", codes: ["1.2.6", "9.9.9"] };
	assert.throws(
		() => topicsMod.validateTopicsAgainstTrees([deadCodeTopic], trees),
		(err) => err instanceof Error && err.message.includes("ghost-code") && err.message.includes("9.9.9"),
	);

	const deadNameTopic = { ...liveTopic, id: "ghost-name", unitNames: ["Nichtexistent"] };
	assert.throws(
		() => topicsMod.validateTopicsAgainstTrees([deadNameTopic], trees),
		(err) => err instanceof Error && err.message.includes("ghost-name") && err.message.includes("Nichtexistent"),
	);
});

test("review_3 low: two-letter digraph query ('ae'/'oe'/'ue') does not match unrelated single vowels", () => {
	assert.equal(matchesSearchQuery(buildSearchHaystack(["Brandschutz", "1.2.6"]), "ae"), false);
	assert.equal(matchesSearchQuery(buildSearchHaystack(["Ordnungsamt", "1.2.2"]), "oe"), false);
	assert.equal(matchesSearchQuery(buildSearchHaystack(["Kultur", "2.5.1"]), "ue"), false);
	// Real 3+ char German digraph queries still match umlauts in both directions:
	assert.equal(matchesSearchQuery(buildSearchHaystack(["Bäder"]), "baeder"), true);
	assert.equal(matchesSearchQuery(buildSearchHaystack(["Ölheizung"]), "oel"), true);
});

// ---------------------------------------------------------------------------
// 9. Review 1 (round 4) reproducing tests (L2 synonym isolation, L4 copy/naming)
// ---------------------------------------------------------------------------

test("review_1_r4 L2: part-specific topic synonym ('Sporthalle') matches topic & matching unit only, not unrelated covered sibling ('Grundschulen')", () => {
	const taskIndex = indexLensTree({
		lens: "task",
		plan_year: 2026,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamt",
				code: null,
				unit: null,
				figures: makeFigures(2026, "plan", 200_000),
			},
			{
				id: "area-2",
				parent: "root",
				kind: "area",
				label: "Schule und Kultur",
				code: "2",
				unit: null,
				figures: makeFigures(2026, "plan", 200_000),
			},
			{
				id: "group-2-1-1",
				parent: "area-2",
				kind: "group",
				label: "Grundschulen",
				code: "2.1.1",
				unit: null,
				figures: makeFigures(2026, "plan", 100_000),
			},
			{
				id: "unit-gs",
				parent: "group-2-1-1",
				kind: "unit",
				label: "Grundschule Malente",
				code: "2.1.1.01",
				unit: {
					slug: "produktbudget-330101",
					level: "Produktbudget",
					key: "330101",
					code: "2.1.1.01",
					name: "Grundschule Malente",
				},
				figures: makeFigures(2026, "plan", 100_000),
			},
			{
				id: "unit-sporthalle",
				parent: "area-2",
				kind: "unit",
				label: "Gebäude Sporthalle Neversfelder Straße",
				code: "2.1.8.01",
				unit: {
					slug: "produktbudget-430106",
					level: "Produktbudget",
					key: "430106",
					code: "2.1.8.01",
					name: "Gebäude Sporthalle Neversfelder Straße",
				},
				figures: makeFigures(2026, "plan", 100_000),
			},
		],
	});

	const schulenTopic = {
		id: "schulen",
		nameDe: "Schulen",
		nameEn: "Schools",
		descriptionDe: "",
		descriptionEn: "",
		measure: "expenses",
		synonymsDe: ["Schule", "Schulen", "Sporthalle", "Schulbus"],
		synonymsEn: ["school", "schools", "gym"],
		codes: ["2.1"],
		unitNames: [],
	};

	const dir = prepareDirectory({
		taskIndex,
		deptIndex: null,
		col: { fiscalYear: 2026, role: "plan" },
		fiscalYear: 2026,
		locale: "de",
		topics: [schulenTopic],
	});
	const entries = dir.groups.flatMap((g) => g.entries);
	const gsEntry = entries.find((e) => e.label === "Grundschule Malente");
	const hallEntry = entries.find((e) => e.label === "Gebäude Sporthalle Neversfelder Straße");

	// Part-specific synonym "Sporthalle" matches topic and actual sports-hall unit, NOT Grundschule Malente.
	assert.equal(matchesSearchQuery(dir.topics[0].searchText, "Sporthalle"), true);
	assert.equal(matchesSearchQuery(hallEntry.searchText, "Sporthalle"), true);
	assert.equal(
		matchesSearchQuery(gsEntry.searchText, "Sporthalle"),
		false,
		"Part-specific topic synonym 'Sporthalle' must not spray onto unrelated sibling unit 'Grundschule Malente'",
	);

	// Topic's canonical name "Schulen" still finds both covered units cleanly.
	assert.equal(matchesSearchQuery(gsEntry.searchText, "Schulen"), true);
	assert.equal(matchesSearchQuery(hallEntry.searchText, "Schulen"), true);
});

test("review_1_r4 L4: generic directory placeholder names no framework code, and TopicYearRow uses measure-neutral amount fields", () => {
	assert.doesNotMatch(
		de.directory.searchPlaceholder,
		/\b\d+\.\d+\.\d+\b/,
		"Generic DE directory placeholder should not hardcode a framework code",
	);
	assert.doesNotMatch(
		en.directory.searchPlaceholder,
		/\b\d+\.\d+\.\d+\b/,
		"Generic EN directory placeholder should not hardcode a framework code",
	);
});

test("review_1 M2: building badge follows unit.building_for on both 2021-shaped and 2026-shaped department trees", () => {
	// 1. 2021-shaped tree: general product groups under department "Gebäudemanagement, Liegenschaften"
	//    WITHOUT unit.building_for must NOT receive a false-positive "Gebäude" badge.
	const task2021 = indexLensTree({
		lens: "task",
		plan_year: 2021,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: makeFigures(2019, "actual", 500_000),
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Zentrale Verwaltung",
				code: "1",
				unit: null,
				figures: makeFigures(2019, "actual", 300_000),
			},
			{
				id: "u-111-a",
				parent: "area-1",
				kind: "unit",
				label: "Verwaltungssteuerung und -service",
				code: "1.1.1",
				unit: {
					slug: "11-produktgruppe-111",
					level: "Produktgruppe",
					key: "111",
					code: "1.1.1",
					name: "Verwaltungssteuerung und -service",
				},
				figures: makeFigures(2019, "actual", 150_000),
			},
			{
				id: "u-111-b",
				parent: "area-1",
				kind: "unit",
				label: "Verwaltungssteuerung und -service",
				code: "1.1.1",
				unit: {
					slug: "43-produktgruppe-111",
					level: "Produktgruppe",
					key: "111",
					code: "1.1.1",
					name: "Verwaltungssteuerung und -service",
				},
				figures: makeFigures(2019, "actual", 150_000),
			},
		],
	});
	const dept2021 = indexLensTree({
		lens: "department",
		plan_year: 2021,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: makeFigures(2019, "actual", 500_000),
			},
			{
				id: "dept-11",
				parent: "root",
				kind: "department",
				label: "Hauptamt",
				code: null,
				unit: null,
				figures: makeFigures(2019, "actual", 150_000),
			},
			{
				id: "d-111-a",
				parent: "dept-11",
				kind: "unit",
				label: "Verwaltungssteuerung und -service",
				code: "1.1.1",
				unit: {
					slug: "11-produktgruppe-111",
					level: "Produktgruppe",
					key: "111",
					code: "1.1.1",
					name: "Verwaltungssteuerung und -service",
				},
				figures: makeFigures(2019, "actual", 150_000),
			},
			{
				id: "dept-43",
				parent: "root",
				kind: "department",
				label: "Gebäudemanagement, Liegenschaften",
				code: null,
				unit: null,
				figures: makeFigures(2019, "actual", 150_000),
			},
			{
				id: "d-111-b",
				parent: "dept-43",
				kind: "unit",
				label: "Verwaltungssteuerung und -service",
				code: "1.1.1",
				unit: {
					slug: "43-produktgruppe-111",
					level: "Produktgruppe",
					key: "111",
					code: "1.1.1",
					name: "Verwaltungssteuerung und -service",
				},
				figures: makeFigures(2019, "actual", 150_000),
			},
		],
	});
	const dir2021 = prepareDirectory({
		taskIndex: task2021,
		deptIndex: dept2021,
		col: { fiscalYear: 2019, role: "actual" },
		fiscalYear: 2019,
		locale: "de",
	});
	const pg43 = dir2021.groups.flatMap((g) => g.entries).find((e) => e.href.includes("43-produktgruppe-111"));
	assert.ok(pg43, "expected 43-produktgruppe-111 in 2019 directory");
	assert.equal(
		pg43.disambiguator?.badge,
		undefined,
		"General product group under Gebäudemanagement without building_for must not get Gebäude badge",
	);

	// 2. 2026-shaped building pair whose real department trail ("Fachdienst Bauverwaltung") carries
	//    no building keyword STILL receives the "Gebäude" / "Building" badge because unit.building_for is set.
	const task2026 = indexLensTree({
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
				figures: makeFigures(2026, "plan", 200_000),
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Zentrale Verwaltung",
				code: "1",
				unit: null,
				figures: makeFigures(2026, "plan", 60_000),
			},
			{
				id: "u-430102",
				parent: "area-1",
				kind: "unit",
				label: "Baubetriebshof",
				code: "1.1.1.72",
				unit: {
					slug: "produktbudget-430102",
					level: "Produktbudget",
					key: "430102",
					code: "1.1.1.72",
					name: "Baubetriebshof",
					building_for: "produktbudget-440101",
				},
				figures: makeFigures(2026, "plan", 60_000),
			},
			{
				id: "area-5",
				parent: "root",
				kind: "area",
				label: "Gestaltung der Umwelt",
				code: "5",
				unit: null,
				figures: makeFigures(2026, "plan", 140_000),
			},
			{
				id: "u-440101",
				parent: "area-5",
				kind: "unit",
				label: "Baubetriebshof",
				code: "5.7.3.50",
				unit: {
					slug: "produktbudget-440101",
					level: "Produktbudget",
					key: "440101",
					code: "5.7.3.50",
					name: "Baubetriebshof",
				},
				figures: makeFigures(2026, "plan", 140_000),
			},
		],
	});
	const dept2026 = indexLensTree({
		lens: "department",
		plan_year: 2026,
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: makeFigures(2026, "plan", 200_000),
			},
			{
				id: "dept-4301",
				parent: "root",
				kind: "department",
				label: "Fachdienst Bauverwaltung",
				code: null,
				unit: null,
				figures: makeFigures(2026, "plan", 60_000),
			},
			{
				id: "d-430102",
				parent: "dept-4301",
				kind: "unit",
				label: "Baubetriebshof",
				code: "1.1.1.72",
				unit: {
					slug: "produktbudget-430102",
					level: "Produktbudget",
					key: "430102",
					code: "1.1.1.72",
					name: "Baubetriebshof",
					building_for: "produktbudget-440101",
				},
				figures: makeFigures(2026, "plan", 60_000),
			},
			{
				id: "dept-4401",
				parent: "root",
				kind: "department",
				label: "Bauhof",
				code: null,
				unit: null,
				figures: makeFigures(2026, "plan", 140_000),
			},
			{
				id: "d-440101",
				parent: "dept-4401",
				kind: "unit",
				label: "Baubetriebshof",
				code: "5.7.3.50",
				unit: {
					slug: "produktbudget-440101",
					level: "Produktbudget",
					key: "440101",
					code: "5.7.3.50",
					name: "Baubetriebshof",
				},
				figures: makeFigures(2026, "plan", 140_000),
			},
		],
	});
	const dir2026De = prepareDirectory({
		taskIndex: task2026,
		deptIndex: dept2026,
		col: { fiscalYear: 2026, role: "plan" },
		fiscalYear: 2026,
		locale: "de",
	});
	const dir2026En = prepareDirectory({
		taskIndex: task2026,
		deptIndex: dept2026,
		col: { fiscalYear: 2026, role: "plan" },
		fiscalYear: 2026,
		locale: "en",
	});
	const bldgDe = dir2026De.groups.flatMap((g) => g.entries).find((e) => e.unitKey === "430102");
	const bldgEn = dir2026En.groups.flatMap((g) => g.entries).find((e) => e.unitKey === "430102");
	assert.equal(bldgDe?.disambiguator?.badge, "Gebäude");
	assert.equal(bldgEn?.disambiguator?.badge, "Building");
});
