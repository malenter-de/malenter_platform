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
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { topicAlternates, topicRoute } from "../src/i18n/routes.ts";
import { indexLensTree } from "../src/lib/budget.ts";
import { prepareDirectory } from "../src/lib/directory.ts";
import { buildSearchHaystack, matchesSearchQuery, normalizeSearchText } from "../src/lib/search.ts";
import {
	buildTopicSearchText,
	codeMatchesPattern,
	parseMovedUnitReference,
	prepareHomeTopics,
	prepareTopicExplorer,
	prepareTopicYears,
	resolveTopicParts,
} from "../src/lib/topics.ts";
import { extractInstanceArs, parseTopicsToml } from "../src/lib/topics-toml.ts";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture");
const popFixtureApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");

function runAstroBuild(apiDir, outDir, extraEnv = {}) {
	const env = { ...process.env, ASTRO_TELEMETRY_DISABLED: "1", HAUSHALT_API_DIR: apiDir, ...extraEnv };
	if (!("BEVOELKERUNG_API_DIR" in extraEnv)) {
		delete env.BEVOELKERUNG_API_DIR;
	}
	if (!("HAUSHALT_TOPICS_FILE" in extraEnv)) {
		delete env.HAUSHALT_TOPICS_FILE;
	}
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

test("Req 2 (unit): instances/malente/topics.toml parses cleanly and carries all 7 curated topics in DE and EN", async () => {
	const instToml = await readFile(path.join(repoRoot, "instances/malente/instance.toml"), "utf8");
	assert.equal(extractInstanceArs(instToml), "010550028028");

	const topicsToml = await readFile(path.join(repoRoot, "instances/malente/topics.toml"), "utf8");
	const topics = parseTopicsToml(topicsToml);
	assert.equal(topics.length, 7);

	const byId = new Map(topics.map((tp) => [tp.id, tp]));
	for (const id of [
		"feuerwehr",
		"kinderbetreuung",
		"baden-und-schwimmen",
		"schulen",
		"tourismus-und-kur",
		"strassen",
		"kreisumlage-und-steuern",
	]) {
		const tp = byId.get(id);
		assert.ok(tp, `Missing topic "${id}" in instances/malente/topics.toml`);
		assert.ok(tp.nameDe.length > 0 && tp.nameEn.length > 0, `Topic "${id}" must have DE and EN names`);
		assert.ok(tp.synonymsDe.length >= 3 && tp.synonymsEn.length >= 3, `Topic "${id}" must carry DE and EN synonyms`);
		assert.ok(tp.codes.length > 0 || tp.unitNames.length > 0, `Topic "${id}" must specify codes or unit_names`);
	}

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

	// Multi-year course builds chart & CSV when codes exist across multiple plans.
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
		],
	};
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
	const snapshots = new Map([
		[2025, { planYear: 2025, heldBack: 0, document: {}, taskIndex: taskIndex2025, departmentIndex: null }],
		[2026, { planYear: 2026, heldBack: 0, document: {}, taskIndex, departmentIndex: null }],
	]);
	const yearsModel = prepareTopicYears(fwTopic, multiBudget, snapshots, "de", "1");
	assert.equal(yearsModel.show, true);
	assert.equal(yearsModel.rows.length, 2);
	assert.equal(yearsModel.rows[0].plannedExpenses, 919_400);
	assert.equal(yearsModel.rows[1].plannedExpenses, 1_100_100);
	assert.equal(yearsModel.hasPartCountVariation, true, "1 part in 2025 vs 2 parts in 2026 triggers scope note");
});

// ---------------------------------------------------------------------------
// 3. Unit tests: Req 3 (equal-name disambiguation + moved 0 € units)
// ---------------------------------------------------------------------------

test("Req 3 (unit): equal names (Baubetriebshof, Strandbad am Dieksee) show area/Gebäude and moved 0 € units link to new unit", () => {
	assert.deepEqual(parseMovedUnitReference("Strandbad am Dieksee ab 2026: 440104"), {
		year: 2026,
		targetKey: "440104",
	});
	assert.equal(parseMovedUnitReference("Strandbad am Dieksee"), null);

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
				},
				figures: makeFigures(2026, "plan", 0),
			},
			// Non-zero unit carrying "ab 2026:" must NOT be falsely flagged as moved.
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
				expenses: 0,
				income: 0,
			},
		];

		for (const u of extraUnits2026) {
			task2026.nodes.push({
				id: u.id,
				parent: u.parent,
				kind: "unit",
				label: u.label,
				code: u.code,
				unit: { slug: u.slug, level: "Produktbudget", key: u.key, code: u.code, name: u.label },
				figures: [
					...makeFigures(2024, "actual", Math.round(u.expenses * 0.9), u.income),
					...makeFigures(2025, "previous_plan", Math.round(u.expenses * 0.95), u.income),
					...makeFigures(2026, "plan", u.expenses, u.income),
					...makeFigures(2027, "planning", Math.round(u.expenses * 1.05), u.income),
				],
			});
			const unitJson = structuredClone(templateUnit);
			unitJson.unit = { slug: u.slug, level: "Produktbudget", key: u.key, code: u.code, name: u.label };
			await writeFile(path.join(muniDir, `plans/2026/units/${u.slug}.json`), JSON.stringify(unitJson, null, 2));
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
`;
		await writeFile(path.join(synthRoot, "topics.toml"), topicsToml.trim(), "utf8");

		runAstroBuild(synthApi, distSynth, { BEVOELKERUNG_API_DIR: popFixtureApiRoot });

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
			assert.match(html, /data-totals-strip/, `${route}: missing TotalsStrip`);
			assert.match(html, /data-level-explorer/, `${route}: missing LevelExplorer ring/list`);
			assert.ok(html.includes(expectedExact), `${route}: total must equal exact sum of parts (${expectedExact})`);
			if (route.includes("feuerwehr")) {
				assert.match(html, /data-topic-years/, `${route}: multi-year course must render when codes exist across plans`);
				assert.match(html, /data-topic-csv/, `${route}: multi-year CSV download must be present`);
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
			const expectedNavText = locale === "de" ? de.nav.directoryHeader : en.nav.directoryHeader;
			assert.ok(
				navLinksHtml.includes(expectedNavText) && navLinksHtml.includes('aria-current="page"'),
				`${route}: header nav must highlight "${expectedNavText}" as current page`,
			);
		}

		// --- D. Header links "Verzeichnis"/"Directory" on EVERY non-redirect year page (desktop + phone menu) ---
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
			const expectedWord = isEn ? "Directory" : "Verzeichnis";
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
							const firstVisibleTopic = [...document.querySelectorAll("[data-directory-topic-row]")].find((el) => !el.hidden);
							const firstVisibleRow = [...document.querySelectorAll("[data-directory-row]")].find((el) => !el.hidden);
							return {
								topics: visibleCount("[data-directory-topic-row]"),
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
						};
						const qFeuer = runQuery("Feuerwehr");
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

						return { initial, qFeuer, qAccent, qCode, qNone, afterEscape, afterClear };
					})()`);

						assert.equal(searchCheck.initial.boxHidden, false, `${width}px: search box must become visible with JS`);
						assert.ok(searchCheck.initial.inputHeight >= 44, `${width}px: search input height >= 44px`);
						assert.equal(searchCheck.qFeuer.topics, 1, `${width}px: "Feuerwehr" must match 1 topic`);
						assert.ok(searchCheck.qFeuer.rows >= 2, `${width}px: "Feuerwehr" must match topic's entries via synonyms`);
						assert.equal(searchCheck.qFeuer.topicAboveRow, true, `${width}px: matching topic must stand above entries`);
						assert.equal(searchCheck.qFeuer.alphaHidden, true, `${width}px: A–Z jump bar hides while filtering`);
						assert.equal(searchCheck.qFeuer.activeIsInput, true, `${width}px: typing keeps focus in input`);
						assert.match(
							searchCheck.qFeuer.statusText,
							/Treffer.*Thema/,
							`${width}px: aria-live announces hits + topic`,
						);

						assert.equal(
							searchCheck.qAccent.topics,
							1,
							`${width}px: "baeder" matches "Bäder" topic accent-insensitively`,
						);
						assert.ok(searchCheck.qAccent.rows >= 2, `${width}px: "baeder" matches Strandbad rows via synonyms`);
						assert.ok(searchCheck.qCode.rows >= 1, `${width}px: "1.2.1" matches by framework code`);

						assert.equal(searchCheck.qNone.topics, 0);
						assert.equal(searchCheck.qNone.rows, 0);
						assert.equal(searchCheck.qNone.groups, 0);
						assert.match(searchCheck.qNone.statusText, /Keine Treffer/);

						assert.equal(searchCheck.afterEscape.val, "");
						assert.equal(searchCheck.afterEscape.activeIsInput, true, `${width}px: Escape keeps focus in input`);
						assert.equal(searchCheck.afterEscape.rows, searchCheck.initial.totalRows);
						assert.equal(searchCheck.afterEscape.alphaHidden, false);

						assert.equal(searchCheck.afterClear.val, "");
						assert.equal(searchCheck.afterClear.activeIsInput, true, `${width}px: Clear restores focus to input`);
						assert.equal(searchCheck.afterClear.rows, searchCheck.initial.totalRows);
						assert.equal(searchCheck.afterClear.clearHidden, true);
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
