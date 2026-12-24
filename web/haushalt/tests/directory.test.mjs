// Verification for hh-web-directory (Requirements 1–4 + ux-review-b additions):
// - Req 1: /{year}/verzeichnis/ & /en/{year}/index/ — alphabetical A–Z directory of
//   every node and unit of the year, each row with area colour swatch (nodeColour),
//   name (lang="de" on English pages), kind, amount and link; jump marks A–Z; no JS;
//   linked below every picture block, in the footer, in the phone menu, and on 404,
//   never in the year's desktop header.
// - Req 2: Single-child "Nicht zugeordnet" / "Ohne Zuordnung" shows the child's name
//   with "(im Plan ohne Zuordnung)" / "(unassigned in plan)" on ring, list and parent
//   H1, and links straight to the unit; multi-child unassigned keeps the bucket name.
// - Req 3: Where manifest.json assigned[] records that a unit's product-framework
//   code was assigned by us (hh-assign), the unit page shows one quiet notice line.
// - Req 4: A trend page whose newest navigable year is 0 € or absent explains why
//   in one sentence where the answers allow it, and never prints "0 €" for an absent year.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { directoryAlternates, directoryRoute } from "../src/i18n/routes.ts";
import { getAssignedCodeForUnit } from "../src/lib/api/client.ts";
import { getChildTargetHref, getSingleUnassignedChild, indexLensTree } from "../src/lib/budget.ts";
import { findNodeSeries, prepareTrendPage } from "../src/lib/compare.ts";
import { ALPHABET, directoryLetterAnchorId, directoryLetterFor, prepareDirectory } from "../src/lib/directory.ts";
import { prepareExplainProps } from "../src/lib/explain-props.ts";
import { fill } from "../src/lib/text.ts";
import { buildUnitTrail, displayNodeLabel } from "../src/lib/view-helpers.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";
import { enrichApiDir } from "./helpers/row-meta.mjs";
import { buildSyntheticSeries } from "./helpers/series.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const taxesApiRoot = path.join(pkgRoot, "tests/fixture-taxes/api");

function runAstroBuild(apiDir, outDir) {
	buildSiteToOutDir(apiDir, outDir);
}

function routeToDistFile(distDir, routePath) {
	if (routePath === "/404.html") return path.join(distDir, "404.html");
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

function stripTags(html) {
	return html
		.replace(
			/<span\b[^>]*\bclass="term-inline[^"]*"[^>]*>\s*<button\b[^>]*>([\s\S]*?)<\/button>\s*(?:<a\b[^>]*class="term-fallback-link[^"]*"[^>]*>[\s\S]*?<\/a>\s*)?<span\b[^>]*\bpopover="auto"[^>]*>[\s\S]*?<\/span>\s*<\/span>/gi,
			"$1",
		)
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&#39;", "'")
		.replaceAll("&apos;", "'")
		.replaceAll("&quot;", '"')
		.replaceAll("&amp;", "&")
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
// 1. Unit tests: routes, alphabetical sorting, umlauts, deduplication, swatches
// ---------------------------------------------------------------------------

test("Req 1 (unit): directory routes, letter folding, deduplication, swatches, and unique aria-labels", () => {
	assert.equal(directoryRoute("de", 2026), "/2026/verzeichnis/");
	assert.equal(directoryRoute("en", 2026), "/en/2026/index/");
	assert.deepEqual(directoryAlternates(2026), {
		de: "/2026/verzeichnis/",
		en: "/en/2026/index/",
	});

	assert.equal(directoryLetterFor("Ämter und Gremien", "0–9"), "A");
	assert.equal(directoryLetterFor("Öffentliche Sicherheit", "0–9"), "O");
	assert.equal(directoryLetterFor("Übergangswohnheim", "0–9"), "U");
	assert.equal(directoryLetterFor("Feuerwehr", "0–9"), "F");
	assert.equal(directoryLetterFor("1. Bauhof", "0–9"), "0–9");
	assert.equal(directoryLetterAnchorId("A"), "dir-a");
	assert.equal(directoryLetterAnchorId("0–9"), "dir-0-9");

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
				figures: makeFigures(2026, "plan", 1_000_000),
				kinds: [],
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Öffentliche Ordnung",
				code: "1",
				unit: null,
				figures: makeFigures(2026, "plan", 600_000),
				kinds: [],
			},
			{
				id: "group-1-1",
				parent: "area-1",
				kind: "group",
				label: "Feuerwehr",
				code: "1.2",
				unit: null,
				figures: makeFigures(2026, "plan", 400_000),
				kinds: [],
			},
			{
				id: "unit-feuerwehr",
				parent: "group-1-1",
				kind: "unit",
				label: "Feuerwehr",
				code: "1.2.6",
				unit: { slug: "produkt-12601", level: "produkt", key: "12601", name: "Feuerwehr" },
				figures: makeFigures(2026, "plan", 400_000),
				kinds: [],
			},
			{
				id: "unit-unreported",
				parent: "area-1",
				kind: "unit",
				label: "Ärztehaus",
				code: "1.9.1",
				unit: { slug: "produkt-19101", level: "produkt", key: "19101", name: "Ärztehaus" },
				figures: makeFigures(2026, "plan", null, null),
				kinds: [],
			},
			{
				id: "unassigned",
				parent: "root",
				kind: "unassigned",
				label: "Ohne Zuordnung",
				code: null,
				unit: null,
				figures: makeFigures(2026, "plan", 400_000),
				kinds: [],
			},
			{
				id: "unit-solo",
				parent: "unassigned",
				kind: "unit",
				label: "Allgemeine Finanzwirtschaft",
				code: null,
				unit: {
					slug: "produktbudget-90001",
					level: "produktbudget",
					key: "90001",
					name: "Allgemeine Finanzwirtschaft",
				},
				figures: makeFigures(2026, "plan", 400_000),
				kinds: [],
			},
		],
	});

	const departmentIndex = indexLensTree({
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
				figures: makeFigures(2026, "plan", 1_000_000),
				kinds: [],
			},
			{
				id: "unit-amt-1",
				parent: "root",
				kind: "unit",
				label: "Bauamt",
				code: null,
				unit: { slug: "fachdienst-bauamt", level: "fachdienst", key: "60", name: "Bauamt" },
				figures: makeFigures(2026, "plan", 400_000),
				kinds: [],
			},
			// Same unit slug as in taskIndex -> must be deduplicated, keeping task colour swatch.
			{
				id: "unit-feuerwehr-dept",
				parent: "unit-amt-1",
				kind: "unit",
				label: "Feuerwehr",
				code: "1.2.6",
				unit: { slug: "produkt-12601", level: "produkt", key: "12601", name: "Feuerwehr" },
				figures: makeFigures(2026, "plan", 400_000),
				kinds: [],
			},
		],
	});

	const col = { fiscalYear: 2026, role: "plan" };
	const dirDe = prepareDirectory({ taskIndex, deptIndex: departmentIndex, col, fiscalYear: 2026, locale: "de" });
	const dirEn = prepareDirectory({ taskIndex, deptIndex: departmentIndex, col, fiscalYear: 2026, locale: "en" });

	// Root and single-child unassigned bucket are excluded; unit-feuerwehr is deduplicated.
	assert.equal(dirDe.totalCount, 6);
	assert.equal(dirEn.totalCount, 6);

	const allDe = dirDe.groups.flatMap((g) => g.entries);
	const allEn = dirEn.groups.flatMap((g) => g.entries);

	// Alphabetical German collation: Allgemeine Finanzwirtschaft, Ärztehaus, Bauamt, Feuerwehr (x2), Öffentliche Ordnung.
	assert.deepEqual(
		allDe.map((e) => e.label),
		["Allgemeine Finanzwirtschaft", "Ärztehaus", "Bauamt", "Feuerwehr", "Feuerwehr", "Öffentliche Ordnung"],
	);
	// Umlauts fold under A and O.
	assert.deepEqual(
		dirDe.groups.map((g) => g.letter),
		["A", "B", "F", "O"],
	);
	assert.equal(dirDe.alphaLinks.length, ALPHABET.length);
	assert.equal(dirDe.alphaLinks.find((m) => m.letter === "A")?.hasEntries, true);
	assert.equal(dirDe.alphaLinks.find((m) => m.letter === "A")?.anchorId, "dir-a");
	assert.equal(dirDe.alphaLinks.find((m) => m.letter === "Z")?.hasEntries, false);

	// Colliding "Feuerwehr" entries get disambiguated aria-labels.
	const fwEntries = allDe.filter((e) => e.label === "Feuerwehr");
	assert.equal(fwEntries.length, 2);
	assert.ok(fwEntries[0].ariaLabel && fwEntries[1].ariaLabel);
	assert.notEqual(fwEntries[0].ariaLabel, fwEntries[1].ariaLabel);

	// Area colour swatches follow nodeColour strictly.
	const fwUnit = allDe.find((e) => e.href.includes("/einheit/produkt-12601/"));
	assert.equal(fwUnit?.colorSlot, "1");
	const soloUnit = allDe.find((e) => e.href.includes("/einheit/produktbudget-90001/"));
	assert.equal(soloUnit?.colorSlot, "unassigned");
	assert.equal(soloUnit?.note, de.lensView.unassignedSingleNote);
	const deptBranch = allDe.find((e) => e.label === "Bauamt");
	assert.equal(deptBranch?.colorSlot, "neutral");

	// Unreported null figure never prints 0 €.
	const unreportedDe = allDe.find((e) => e.label === "Ärztehaus");
	assert.equal(unreportedDe?.amount, null);
	assert.equal(unreportedDe?.amountShort, null);
	assert.equal(unreportedDe?.notReportedLabel, de.lensView.notReported);
	const unreportedEn = allEn.find((e) => e.label === "Ärztehaus");
	assert.equal(unreportedEn?.amount, null);
	assert.equal(unreportedEn?.amountShort, null);
	assert.equal(unreportedEn?.notReportedLabel, en.lensView.notReported);

	// English entries carry lang="de" for German printed names.
	for (const entry of allEn) {
		assert.equal(entry.labelLang, "de", `EN entry "${entry.label}" must carry lang="de"`);
	}
});

// ---------------------------------------------------------------------------
// 2. Unit tests: Requirement 2 (single-child vs multi-child unassigned)
// ---------------------------------------------------------------------------

test("Req 2 (unit): single-child unassigned defuses label and links straight to unit; multi-child stays unassigned", () => {
	const singleIndex = indexLensTree({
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
				figures: makeFigures(2026, "plan", 500),
				kinds: [],
			},
			{
				id: "unassigned",
				parent: "root",
				kind: "unassigned",
				label: "Ohne Zuordnung",
				code: null,
				unit: null,
				figures: makeFigures(2026, "plan", 500),
				kinds: [],
			},
			{
				id: "unit-solo",
				parent: "unassigned",
				kind: "unit",
				label: "Allgemeine Finanzwirtschaft",
				code: null,
				unit: {
					slug: "produktbudget-90001",
					level: "produktbudget",
					key: "90001",
					name: "Allgemeine Finanzwirtschaft",
				},
				figures: makeFigures(2026, "plan", 500),
				kinds: [],
			},
		],
	});

	const unSingle = singleIndex.byId.get("unassigned");
	assert.equal(getSingleUnassignedChild(singleIndex, unSingle)?.id, "unit-solo");
	assert.equal(
		getChildTargetHref(unSingle, singleIndex, "de", 2026, "task", "default"),
		"/2026/einheit/produktbudget-90001/#bild",
	);
	assert.equal(
		getChildTargetHref(unSingle, singleIndex, "en", 2026, "task", "default"),
		"/en/2026/unit/produktbudget-90001/#bild",
	);

	const lblDe = displayNodeLabel(unSingle, "de", singleIndex);
	assert.equal(lblDe.baseLabel, "Allgemeine Finanzwirtschaft");
	assert.equal(lblDe.note, de.lensView.unassignedSingleNote);
	assert.equal(lblDe.label, `Allgemeine Finanzwirtschaft (${de.lensView.unassignedSingleNote})`);

	const lblEn = displayNodeLabel(unSingle, "en", singleIndex);
	assert.equal(lblEn.baseLabel, "Allgemeine Finanzwirtschaft");
	assert.equal(lblEn.baseLabelLang, "de");
	assert.equal(lblEn.note, en.lensView.unassignedSingleNote);
	assert.equal(lblEn.label, `Allgemeine Finanzwirtschaft (${en.lensView.unassignedSingleNote})`);

	// Review 1 M1: buildUnitTrail for the sole unassigned child must not emit "Ohne Zuordnung" / "Not assigned"
	// or link back to the redundant bucket page; its parent step is the year root.
	const soloTrailRefs = [
		{ id: "root", kind: "root", label: "Gesamthaushalt" },
		{ id: "unassigned", kind: "unassigned", label: "Ohne Zuordnung" },
		{ id: "unit-solo", kind: "unit", label: "Allgemeine Finanzwirtschaft" },
	];
	for (const [locale, expectedYearHref] of [
		["de", "/2026/"],
		["en", "/en/2026/"],
	]) {
		const steps = buildUnitTrail(soloTrailRefs, singleIndex, locale, 2026, "task", "produktbudget-90001", "default");
		assert.equal(
			steps.some((s) => s.label === "Ohne Zuordnung" || s.label === en.nodeKinds.unassigned),
			false,
			`${locale}: unit trail of sole unassigned child must not contain Ohne Zuordnung / Not assigned`,
		);
		assert.equal(
			steps.some((s) => s.href.includes("/unassigned/")),
			false,
			`${locale}: unit trail of sole unassigned child must not link back to /unassigned/`,
		);
		assert.equal(steps[steps.length - 2]?.href, expectedYearHref, `${locale}: parent step must lead to year root`);
		assert.equal(steps[steps.length - 1]?.label, "Allgemeine Finanzwirtschaft");
	}

	// Review 1 M2: prepareExplainProps child movers for a single-child unassigned bucket must show the child's name
	// with "(im Plan ohne Zuordnung)" / "(unassigned in plan)", matching its direct unit href.
	const explainIndex = indexLensTree({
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
				figures: [
					...makeFigures(2025, "previous_plan", 400_000, 400_000),
					...makeFigures(2026, "plan", 500_000, 500_000),
				],
				kinds: [
					{
						row: 11,
						label: "Personalaufwendungen",
						feeds: 17,
						block: "ordinary_expenses",
						total: false,
						plain_de: "Personal",
						plain_en: "Staff",
						slug_de: "personal",
						slug_en: "staff",
						sign: 1,
						amounts: [400_000, 500_000],
					},
				],
			},
			{
				id: "unassigned",
				parent: "root",
				kind: "unassigned",
				label: "Ohne Zuordnung",
				code: null,
				unit: null,
				figures: [
					...makeFigures(2025, "previous_plan", 400_000, 400_000),
					...makeFigures(2026, "plan", 500_000, 500_000),
				],
				kinds: [],
			},
			{
				id: "unit-solo",
				parent: "unassigned",
				kind: "unit",
				label: "Allgemeine Finanzwirtschaft",
				code: null,
				unit: {
					slug: "produktbudget-90001",
					level: "produktbudget",
					key: "90001",
					name: "Allgemeine Finanzwirtschaft",
				},
				figures: [
					...makeFigures(2025, "previous_plan", 400_000, 400_000),
					...makeFigures(2026, "plan", 500_000, 500_000),
				],
				kinds: [],
			},
		],
	});
	for (const [locale, expectedNote, expectedHref] of [
		["de", de.lensView.unassignedSingleNote, "/2026/einheit/produktbudget-90001/#bild"],
		["en", en.lensView.unassignedSingleNote, "/en/2026/unit/produktbudget-90001/#bild"],
	]) {
		const exp = prepareExplainProps(
			explainIndex.root,
			explainIndex,
			locale,
			2026,
			"task",
			"explain-heading",
			{ fiscalYear: 2026, role: "plan" },
			"default",
		);
		const mover = exp?.change?.childMovers.find((m) => m.href === expectedHref);
		assert.ok(mover, `${locale}: M2 — expected explain child mover linking to ${expectedHref}`);
		assert.equal(
			mover.label,
			`Allgemeine Finanzwirtschaft (${expectedNote})`,
			`${locale}: M2 — explain child mover label must name the sole child, got "${mover.label}"`,
		);
	}

	// Multi-child unassigned stays "Ohne Zuordnung" / "Not assigned" and links to the bucket.
	const multiIndex = indexLensTree({
		lens: "task",
		plan_year: 2026,
		nodes: [
			...singleIndex.byId.values(),
			{
				id: "unit-second",
				parent: "unassigned",
				kind: "unit",
				label: "Sonstige Posten",
				code: null,
				unit: { slug: "produktbudget-90002", level: "produktbudget", key: "90002", name: "Sonstige Posten" },
				figures: makeFigures(2026, "plan", 100),
				kinds: [],
			},
		],
	});
	const unMulti = multiIndex.byId.get("unassigned");
	assert.equal(getSingleUnassignedChild(multiIndex, unMulti), null);
	assert.equal(
		getChildTargetHref(unMulti, multiIndex, "de", 2026, "task", "default"),
		"/2026/aufgabe/unassigned/#bild",
	);
	assert.equal(displayNodeLabel(unMulti, "de", multiIndex).label, "Ohne Zuordnung");
	assert.equal(displayNodeLabel(unMulti, "en", multiIndex).label, en.nodeKinds.unassigned);
	assert.equal(displayNodeLabel(unMulti, "en", multiIndex).note, undefined);
});

// ---------------------------------------------------------------------------
// 3. Unit tests: Requirement 3 (manifest.json assigned[] lookup)
// ---------------------------------------------------------------------------

test("Req 3 (unit): getAssignedCodeForUnit reads manifest.json assigned[] by plan_year and slug", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-dir-assign-"));
	const prevApiDir = process.env.HAUSHALT_API_DIR;
	try {
		const apiDir = path.join(tmpBase, "api");
		await mkdir(apiDir, { recursive: true });
		await writeFile(
			path.join(tmpBase, "manifest.json"),
			JSON.stringify({
				schema_version: 2,
				label: "test-assign",
				released_at: "2026-01-15T10:00:00Z",
				licence: "CC BY 4.0",
				files: [],
				assigned: [
					{
						plan_year: 2026,
						unit: { slug: "produkt-12601", level: "produkt", key: "12601", name: "Feuerwehr" },
						code: "1.2.6",
						reason: "key",
					},
				],
			}),
			"utf8",
		);
		process.env.HAUSHALT_API_DIR = apiDir;

		const hit = await getAssignedCodeForUnit(2026, "produkt-12601");
		assert.equal(hit?.code, "1.2.6");
		assert.equal(hit?.reason, "key");
		assert.equal(await getAssignedCodeForUnit(2025, "produkt-12601"), null);
		assert.equal(await getAssignedCodeForUnit(2026, "other-unit"), null);
	} finally {
		if (prevApiDir === undefined) delete process.env.HAUSHALT_API_DIR;
		else process.env.HAUSHALT_API_DIR = prevApiDir;
		await rm(tmpBase, { recursive: true, force: true });
	}
});

// ---------------------------------------------------------------------------
// 4. Unit tests: Requirement 4 (trend newest-year 0 € / absent explanation)
// ---------------------------------------------------------------------------

test("Req 4 (unit): prepareTrendPage explains 0 € and absent newest years and never prints 0 € for absent years", () => {
	const runTrend = (b, snaps, nodeId, locale) => {
		const series = buildSyntheticSeries({ budget: b, snapshots: snaps });
		return prepareTrendPage(findNodeSeries(series, nodeId), b, snaps, locale);
	};

	const makeBudget = () => ({
		area: { ars: "999990000000", name: "Musterstadt" },
		release: { label: "test", released_at: "2026-01-15T00:00:00Z", licence: "CC BY 4.0" },
		plans: [
			{ plan_year: 2026, published_on: "2026-01-10", supplementary: false, columns: [], checks: { passed: true } },
			{ plan_year: 2025, published_on: "2025-01-10", supplementary: false, columns: [], checks: { passed: true } },
		],
		years: [
			{
				fiscal_year: 2026,
				status: "plan",
				best: { role: "plan", plan_year: 2026, kind: "plan", totals: { income: 1000, expenses: 1000, result: 0 } },
				planned: { role: "plan", plan_year: 2026, kind: "plan", totals: { income: 1000, expenses: 1000, result: 0 } },
				accounts: null,
				other: [],
			},
			{
				fiscal_year: 2025,
				status: "plan",
				best: { role: "plan", plan_year: 2025, kind: "plan", totals: { income: 1000, expenses: 1000, result: 0 } },
				planned: { role: "plan", plan_year: 2025, kind: "plan", totals: { income: 1000, expenses: 1000, result: 0 } },
				accounts: null,
				other: [],
			},
		],
	});

	const makeSnap = (planYear, nodes, heldBackCount = 0, docExtra = {}) => ({
		planYear,
		heldBack: heldBackCount,
		document: {
			plan_year: planYear,
			held_back_tables: docExtra.held_back_tables ?? [],
			corrections: docExtra.corrections ?? [],
		},
		taskIndex: indexLensTree({ lens: "task", plan_year: planYear, nodes }),
		departmentIndex: null,
	});

	const rootNode = (y, exp = 1000) => ({
		id: "root",
		parent: null,
		kind: "root",
		label: "Gesamthaushalt",
		code: null,
		unit: null,
		figures: makeFigures(y, "plan", exp),
		kinds: [],
	});
	const areaNode = (y, exp = 1000) => ({
		id: "area-1",
		parent: "root",
		kind: "area",
		label: "Innere Verwaltung",
		code: "1",
		unit: null,
		figures: makeFigures(y, "plan", exp),
		kinds: [],
	});

	const budget = makeBudget();

	// Case A: non-zero newest year -> null note.
	{
		const plans = new Map([
			[
				2025,
				makeSnap(2025, [
					rootNode(2025),
					areaNode(2025),
					{
						id: "group-1-1",
						parent: "area-1",
						kind: "group",
						label: "Testgruppe",
						code: "1.1",
						unit: null,
						figures: makeFigures(2025, "plan", 500),
						kinds: [],
					},
				]),
			],
			[
				2026,
				makeSnap(2026, [
					rootNode(2026),
					areaNode(2026),
					{
						id: "group-1-1",
						parent: "area-1",
						kind: "group",
						label: "Testgruppe",
						code: "1.1",
						unit: null,
						figures: makeFigures(2026, "plan", 600),
						kinds: [],
					},
				]),
			],
		]);
		const trend = runTrend(budget, plans, "group-1-1", "de");
		assert.equal(trend.newestYearNote, null);
	}

	// Case B: newest year is 0 € because held back -> zero-held-back.
	{
		const figs2026 = makeFigures(2026, "plan", 0);
		figs2026[0].held_back = 1;
		const plans = new Map([
			[
				2025,
				makeSnap(2025, [
					rootNode(2025),
					areaNode(2025),
					{
						id: "group-1-1",
						parent: "area-1",
						kind: "group",
						label: "Testgruppe",
						code: "1.1",
						unit: null,
						figures: makeFigures(2025, "plan", 500),
						kinds: [],
					},
				]),
			],
			[
				2026,
				makeSnap(
					2026,
					[
						rootNode(2026),
						areaNode(2026),
						{
							id: "group-1-1",
							parent: "area-1",
							kind: "group",
							label: "Testgruppe",
							code: "1.1",
							unit: null,
							figures: figs2026,
							kinds: [],
						},
						{
							id: "unit-u1",
							parent: "group-1-1",
							kind: "unit",
							label: "Kita",
							code: "1.1.1",
							unit: { slug: "produkt-111", level: "produkt", key: "111", name: "Kita" },
							figures: makeFigures(2026, "plan", 0),
							kinds: [],
						},
					],
					1,
					{
						held_back_tables: [
							{
								statement: "result",
								page_start: 10,
								page_end: 10,
								reason: "check_failed",
								unit: { slug: "produkt-111", level: "produkt", key: "111", name: "Kita" },
							},
						],
					},
				),
			],
		]);
		const trend = runTrend(budget, plans, "group-1-1", "de");
		assert.equal(trend.newestYearNote?.kind, "zero-held-back");
		assert.ok(trend.newestYearNote?.text.includes("2026"));
	}

	// Case C: newest year is 0 € because descendant unit was refiled under another group -> zero-refile.
	{
		const plans = new Map([
			[
				2025,
				makeSnap(2025, [
					rootNode(2025),
					areaNode(2025),
					{
						id: "group-1-1",
						parent: "area-1",
						kind: "group",
						label: "Testgruppe",
						code: "1.1",
						unit: null,
						figures: makeFigures(2025, "plan", 500),
						kinds: [],
					},
					{
						id: "unit-u1",
						parent: "group-1-1",
						kind: "unit",
						label: "Kita",
						code: "1.1.1",
						unit: { slug: "produkt-111", level: "produkt", key: "111", name: "Kita" },
						figures: makeFigures(2025, "plan", 500),
						kinds: [],
					},
				]),
			],
			[
				2026,
				makeSnap(
					2026,
					[
						rootNode(2026),
						areaNode(2026),
						{
							id: "group-1-1",
							parent: "area-1",
							kind: "group",
							label: "Testgruppe",
							code: "1.1",
							unit: null,
							figures: makeFigures(2026, "plan", 0),
							kinds: [],
						},
						{
							id: "group-1-2",
							parent: "area-1",
							kind: "group",
							label: "Andere Gruppe",
							code: "1.2",
							unit: null,
							figures: makeFigures(2026, "plan", 500),
							kinds: [],
						},
						{
							id: "unit-u2",
							parent: "group-1-2",
							kind: "unit",
							label: "Andere Gruppe",
							code: "1.2.1",
							unit: { slug: "produkt-121", level: "produkt", key: "121", name: "Andere Gruppe" },
							figures: makeFigures(2026, "plan", 500),
							kinds: [],
						},
					],
					0,
					{
						corrections: [
							{
								kind: "refile",
								statement: "result",
								unit: { slug: "produkt-121", level: "produkt", key: "121", name: "Andere Gruppe" },
								printed_unit: { level: "produkt", key: "111", name: "Kita" },
								reason: "misprinted_header",
							},
						],
					},
				),
			],
		]);
		const trend = runTrend(budget, plans, "group-1-1", "de");
		assert.equal(trend.newestYearNote?.kind, "zero-refile");
		assert.ok(trend.newestYearNote?.text.includes("Andere Gruppe"));
	}

	// Case D: newest year explicitly printed 0 € -> zero-printed.
	{
		const plans = new Map([
			[
				2025,
				makeSnap(2025, [
					rootNode(2025),
					areaNode(2025),
					{
						id: "group-1-1",
						parent: "area-1",
						kind: "group",
						label: "Testgruppe",
						code: "1.1",
						unit: null,
						figures: makeFigures(2025, "plan", 500),
						kinds: [],
					},
				]),
			],
			[
				2026,
				makeSnap(2026, [
					rootNode(2026),
					areaNode(2026),
					{
						id: "group-1-1",
						parent: "area-1",
						kind: "group",
						label: "Testgruppe",
						code: "1.1",
						unit: null,
						figures: makeFigures(2026, "plan", 0),
						kinds: [],
					},
				]),
			],
		]);
		const trendDe = runTrend(budget, plans, "group-1-1", "de");
		const trendEn = runTrend(budget, plans, "group-1-1", "en");
		assert.equal(trendDe.newestYearNote?.kind, "zero-printed");
		assert.equal(trendEn.newestYearNote?.kind, "zero-printed");
		// Review 1 L1: wording must not over-claim an explicitly printed 0 € cell when only a zero node figure is known.
		assert.doesNotMatch(trendDe.newestYearNote?.text ?? "", /ausdrücklich/i);
		assert.doesNotMatch(trendEn.newestYearNote?.text ?? "", /explicitly/i);
	}

	// Case E: newest year absent because node is missing in 2026 (present in 2025) -> missing-in-plan; never "0 €".
	{
		const plans = new Map([
			[
				2025,
				makeSnap(2025, [
					rootNode(2025),
					areaNode(2025),
					{
						id: "group-1-1",
						parent: "area-1",
						kind: "group",
						label: "Testgruppe",
						code: "1.1",
						unit: null,
						figures: makeFigures(2025, "plan", 500),
						kinds: [],
					},
				]),
			],
			[2026, makeSnap(2026, [rootNode(2026), areaNode(2026)])],
		]);
		const trendDe = runTrend(budget, plans, "group-1-1", "de");
		assert.equal(trendDe.newestYearNote?.kind, "missing-in-plan");
		assert.ok(trendDe.newestYearNote?.text.includes("2026"));
		const row2026 = trendDe.rows.find((r) => r.year === 2026);
		assert.equal(row2026, undefined, "absent year must not emit a fake 0 € trend row");
	}

	// Case E2: missing for 2+ newest years (present in 2024, absent in 2025 & 2026) -> missing-from.
	{
		const budget3 = makeBudget();
		budget3.plans.push({
			plan_year: 2024,
			published_on: "2024-01-10",
			supplementary: false,
			columns: [],
			checks: { passed: true },
		});
		budget3.years.push({
			fiscal_year: 2024,
			status: "plan",
			best: { role: "plan", plan_year: 2024, kind: "plan", totals: { income: 1000, expenses: 1000, result: 0 } },
			planned: { role: "plan", plan_year: 2024, kind: "plan", totals: { income: 1000, expenses: 1000, result: 0 } },
			accounts: null,
			other: [],
		});
		const plans3 = new Map([
			[
				2024,
				makeSnap(2024, [
					rootNode(2024),
					areaNode(2024),
					{
						id: "group-1-1",
						parent: "area-1",
						kind: "group",
						label: "Testgruppe",
						code: "1.1",
						unit: null,
						figures: makeFigures(2024, "plan", 500),
						kinds: [],
					},
				]),
			],
			[2025, makeSnap(2025, [rootNode(2025), areaNode(2025)])],
			[2026, makeSnap(2026, [rootNode(2026), areaNode(2026)])],
		]);
		const trendDe = runTrend(budget3, plans3, "group-1-1", "de");
		const trendEn = runTrend(budget3, plans3, "group-1-1", "en");
		assert.equal(trendDe.newestYearNote?.kind, "missing-from");
		assert.equal(trendEn.newestYearNote?.kind, "missing-from");
		assert.ok(trendDe.newestYearNote?.text.includes("2025"));
		assert.ok(trendDe.newestYearNote?.text.includes("2024"));
		// Review 1 L1: wording must not claim every intermediate released plan was checked for units.
		assert.doesNotMatch(trendDe.newestYearNote?.text ?? "", /kein veröffentlichter Haushaltsplan/i);
		assert.doesNotMatch(trendEn.newestYearNote?.text ?? "", /no released budget plan/i);
	}

	// Case F: newest year absent with held_back in newest plan -> missing-held-back.
	{
		const plans = new Map([
			[
				2025,
				makeSnap(2025, [
					rootNode(2025),
					areaNode(2025),
					{
						id: "group-1-1",
						parent: "area-1",
						kind: "group",
						label: "Testgruppe",
						code: "1.1",
						unit: null,
						figures: makeFigures(2025, "plan", 500),
						kinds: [],
					},
					{
						id: "unit-hb1",
						parent: "group-1-1",
						kind: "unit",
						label: "Kita",
						code: "1.1.1",
						unit: { slug: "produkt-hb1", level: "produkt", key: "111", name: "Kita" },
						figures: makeFigures(2025, "plan", 500),
						kinds: [],
					},
				]),
			],
			[
				2026,
				makeSnap(2026, [rootNode(2026), areaNode(2026)], 1, {
					held_back_tables: [
						{
							statement: "result",
							page_start: 10,
							page_end: 10,
							reason: "check_failed",
							unit: { slug: "produkt-hb1", level: "produkt", key: "111", name: "Kita" },
						},
					],
				}),
			],
		]);
		const trendEn = runTrend(budget, plans, "group-1-1", "en");
		assert.equal(trendEn.newestYearNote?.kind, "missing-held-back");
		assert.ok(trendEn.newestYearNote?.text.includes("2026"));
	}

	// Case G: node present in 2026 with null expenses -> missing-unreported; never "0 €".
	{
		const plans = new Map([
			[
				2025,
				makeSnap(2025, [
					rootNode(2025),
					areaNode(2025),
					{
						id: "group-1-1",
						parent: "area-1",
						kind: "group",
						label: "Testgruppe",
						code: "1.1",
						unit: null,
						figures: makeFigures(2025, "plan", 500),
						kinds: [],
					},
				]),
			],
			[
				2026,
				makeSnap(2026, [
					rootNode(2026),
					areaNode(2026),
					{
						id: "group-1-1",
						parent: "area-1",
						kind: "group",
						label: "Testgruppe",
						code: "1.1",
						unit: null,
						figures: makeFigures(2026, "plan", null, null),
						kinds: [],
					},
				]),
			],
		]);
		const trendDe = runTrend(budget, plans, "group-1-1", "de");
		assert.equal(trendDe.newestYearNote?.kind, "missing-unreported");
		assert.ok(trendDe.newestYearNote?.text.includes("2026"));
	}
});

// ---------------------------------------------------------------------------
// 5. Built-site verification (default fixture + synthetic fixture + Chromium CDP)
// ---------------------------------------------------------------------------

test("Reqs 1–4 + ux-review-b (built fixture, synthetic fixture, live Chromium CDP)", async (t) => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-directory-"));
	const distFixture = path.join(tmpBase, "dist-fixture");
	const distTaxes = path.join(tmpBase, "dist-taxes");
	const synthRoot = path.join(tmpBase, "synth");
	const distSynth = path.join(tmpBase, "dist-synth");

	try {
		// ---- A. Default fixture build + taxes fixture build ----
		runAstroBuild(fixtureApiRoot, distFixture);
		runAstroBuild(taxesApiRoot, distTaxes);

		// A1. Every navigable year has /{year}/verzeichnis/ and /en/{year}/index/.
		for (const year of [2023, 2024, 2025, 2026]) {
			for (const [locale, route] of [
				["de", `/${year}/verzeichnis/`],
				["en", `/en/${year}/index/`],
			]) {
				const html = await readFile(routeToDistFile(distFixture, route), "utf8");
				assert.match(html, /data-directory-head/, `${route}: missing data-directory-head`);
				assert.match(html, /data-directory-alpha/, `${route}: missing A–Z jump navigation`);
				assert.match(html, /class="dir-swatch[^"]*slot-/, `${route}: missing area colour swatches`);
				// Every linked jump mark targets an existing id in the page.
				const jumpTargets = [...html.matchAll(/class="alpha-link[^"]*"[^>]*href="#([^"]+)"/gi)].map((m) => m[1]);
				assert.ok(jumpTargets.length >= 2, `${route}: expected multiple active A–Z jump marks`);
				for (const anchorId of jumpTargets) {
					assert.ok(html.includes(`id="${anchorId}"`), `${route}: jump link #${anchorId} has no target section`);
				}
				// Directory rows carry swatch, name (with lang="de" on EN), kind, amount, and link.
				const rows = [...html.matchAll(/<li\b[^>]*data-directory-row[^>]*>([\s\S]*?)<\/li>/gi)];
				assert.ok(rows.length >= 5, `${route}: expected directory rows`);
				for (const row of rows) {
					assert.match(row[1], /class="dir-swatch[^"]*slot-/, `${route}: row missing slot-* area swatch`);
					assert.match(row[1], /class="dir-kind/, `${route}: row missing kind`);
					assert.match(row[1], /class="dir-amount/, `${route}: row missing amount`);
					assert.match(row[1], /<a\b[^>]*class="dir-link/, `${route}: row missing link`);
					if (locale === "en") {
						const isAreaRow = /<span\b[^>]*class="dir-kind[^"]*"[^>]*>\s*Product area\s*<\/span>/i.test(row[1]);
						if (isAreaRow) {
							assert.match(
								row[1],
								/<span\b[^>]*lang="de"[^>]*>/,
								`${route}: EN area row must mark German name in brackets with lang="de"`,
							);
						} else {
							assert.match(
								row[1],
								/<a\b[^>]*class="dir-link[^"]*"[^>]*lang="de"/,
								`${route}: EN row missing lang="de"`,
							);
						}
					}
				}
				// Year menu switches directly between years' directory pages and matches <main data-basis>.
				const menuHtml = html.match(/<div\b[^>]*data-year-menu[^>]*>([\s\S]*?)<\/div>\s*<\/details>/i)?.[1] ?? "";
				const expectedOther = locale === "de" ? "/2025/verzeichnis/" : "/en/2025/index/";
				if (year !== 2025) {
					assert.ok(menuHtml.includes(`href="${expectedOther}"`), `${route}: year menu must link ${expectedOther}`);
				}
			}
		}

		// A2. Directory link stands below every picture block, in footer, in phone menu, on 404 — NOT in desktop header.
		const pictureRoutes = [
			[distFixture, "de", "/", 2026],
			[distFixture, "de", "/2026/", 2026],
			[distFixture, "de", "/2026/aufgabe/area-1/", 2026],
			[distFixture, "de", "/2026/einheit/produktbudget-11101/", 2026],
			[distFixture, "de", "/2026/einnahmen/", 2026],
			[distTaxes, "de", "/2026/einnahmen/steuern/", 2026],
			[distFixture, "en", "/en/", 2026],
			[distFixture, "en", "/en/2026/task/area-1/", 2026],
			[distFixture, "en", "/en/2026/unit/produktbudget-11101/", 2026],
			[distFixture, "en", "/en/2026/income/", 2026],
			[distTaxes, "en", "/en/2026/income/taxes/", 2026],
		];
		for (const [distDir, locale, route, expectedYear] of pictureRoutes) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const expectedHref = directoryRoute(locale, expectedYear);
			const expectedPrompt = locale === "de" ? de.directory.prompt : en.directory.prompt;
			const expectedLabel = locale === "de" ? de.directory.linkLabel : en.directory.linkLabel;

			// Below the picture block (id="bild").
			const bildIdx = html.indexOf('id="bild"');
			const dirLinkIdx = html.indexOf("data-directory-prompt");
			assert.ok(bildIdx > 0 && dirLinkIdx > bildIdx, `${route}: directory link must stand below #bild`);
			const dirBlock = html.match(/<p\b[^>]*data-directory-prompt[^>]*>([\s\S]*?)<\/p>/i)?.[0] ?? "";
			assert.ok(dirBlock.includes(expectedPrompt), `${route}: directory prompt mismatch`);
			assert.ok(dirBlock.includes(expectedLabel), `${route}: directory label mismatch`);
			assert.ok(dirBlock.includes(`href="${expectedHref}"`), `${route}: directory href mismatch`);

			// In desktop .nav-links on every page (hh-nav-kiss), never in .header-context.
			const navLinksHtml = html.match(/<nav\b[^>]*class="nav-links[^"]*"[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "";
			const headerCtxHtml = html.match(/<div\b[^>]*data-header-context[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.equal(navLinksHtml.includes(expectedHref), true, `${route}: desktop header must hold directory link`);
			assert.equal(
				headerCtxHtml.includes(expectedHref),
				false,
				`${route}: header-context must not hold directory link`,
			);

			// PRESENT in .phone-menu and footer.
			const phoneHtml = html.match(/<details\b[^>]*data-phone-menu[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "";
			const footerHtml = html.match(/<footer\b[^>]*>([\s\S]*?)<\/footer>/i)?.[1] ?? "";
			assert.ok(phoneHtml.includes(`href="${expectedHref}"`), `${route}: phone menu must hold directory link`);
			assert.ok(footerHtml.includes(`href="${expectedHref}"`), `${route}: footer must hold directory link`);
		}

		// A2b. Review 1 M3: EVERY non-redirect, non-trend built page that carries id="bild" must show
		// data-directory-prompt below #bild (including unit pages with year charts or empty-picture notes).
		const allFixtureHtml = await collectHtmlFiles(distFixture);
		const missingPromptPages = [];
		for (const rel of allFixtureHtml) {
			if (rel.startsWith("verlauf/") || rel.startsWith("en/trend/")) continue;
			const html = await readFile(path.join(distFixture, rel), "utf8");
			if (/<meta\b[^>]*http-equiv="refresh"/i.test(html)) continue;
			const bildIdx = html.indexOf('id="bild"');
			if (bildIdx === -1) continue;
			const promptIdx = html.indexOf("data-directory-prompt");
			if (promptIdx === -1 || promptIdx < bildIdx) {
				missingPromptPages.push(rel);
			}
		}
		assert.deepEqual(
			missingPromptPages,
			[],
			`M3: every non-trend page with id="bild" must carry data-directory-prompt after #bild; missing on ${missingPromptPages.length} pages: ${missingPromptPages.slice(0, 10).join(", ")}`,
		);

		// 404.html holds directory link.
		const html404 = await readFile(routeToDistFile(distFixture, "/404.html"), "utf8");
		assert.ok(
			html404.includes('href="/2026/verzeichnis/"') && html404.includes(de.directory.linkLabel),
			"404.html must link to /2026/verzeichnis/",
		);

		// A3. Single-child unassigned defused on ring, ranked list, and parent H1 (DE & EN).
		for (const [locale, rootRoute, unRoute, unitHref, noteText] of [
			[
				"de",
				"/2026/",
				"/2026/aufgabe/unassigned/",
				"/2026/einheit/produktbudget-90001/#bild",
				de.lensView.unassignedSingleNote,
			],
			[
				"en",
				"/en/2026/",
				"/en/2026/task/unassigned/",
				"/en/2026/unit/produktbudget-90001/#bild",
				en.lensView.unassignedSingleNote,
			],
		]) {
			const rootHtml = await readFile(routeToDistFile(distFixture, rootRoute), "utf8");
			assert.ok(
				rootHtml.includes(`href="${unitHref}"`),
				`${rootRoute}: ring and list must link single-child unassigned straight to ${unitHref}`,
			);
			assert.ok(
				rootHtml.includes("Allgemeine Finanzwirtschaft") && rootHtml.includes(noteText),
				`${rootRoute}: single-child unassigned must show child name with (${noteText})`,
			);
			const unHtml = await readFile(routeToDistFile(distFixture, unRoute), "utf8");
			const h1Text = stripTags(unHtml.match(/<h1\b[^>]*>([\s\S]*?)<\/h1>/i)?.[1] ?? "");
			assert.ok(
				h1Text.includes(`Allgemeine Finanzwirtschaft (${noteText})`),
				`${unRoute}: parent H1 must show child name with (${noteText}), got "${h1Text}"`,
			);
			if (locale === "en") {
				assert.match(
					unHtml,
					/<h1\b[^>]*>[\s\S]*?<span\b[^>]*lang="de"[^>]*>Allgemeine Finanzwirtschaft<\/span>/,
					`${unRoute}: EN parent H1 must mark printed German unit name with lang="de"`,
				);
			}

			// Review 1 M2: every link to the sole unassigned child on /{year}/ (including explain "what changed" rows)
			// must carry the child's name, never "Ohne Zuordnung" / "Not assigned".
			const unitPathSegment = locale === "de" ? "/einheit/produktbudget-90001/" : "/unit/produktbudget-90001/";
			const unitLinks = [
				...rootHtml.matchAll(
					new RegExp(
						`<a\\b[^>]*href="[^"]*${unitPathSegment.replaceAll("/", "\\/")}(?:#bild)?"[^>]*>([\\s\\S]*?)<\\/a>`,
						"gi",
					),
				),
			];
			assert.ok(unitLinks.length >= 2, `${rootRoute}: expected multiple links to sole unassigned child`);
			for (const m of unitLinks) {
				const linkText = stripTags(m[1]);
				assert.doesNotMatch(
					linkText,
					/^(?:Ohne Zuordnung|Not assigned)$/i,
					`${rootRoute}: M2 — link to ${unitPathSegment} must not read "${linkText}"`,
				);
				assert.ok(
					linkText.includes("Allgemeine Finanzwirtschaft"),
					`${rootRoute}: M2 — link to ${unitPathSegment} must name the child (got "${linkText}")`,
				);
			}

			// Review 1 M1: the sole unassigned child's own unit page must not display "Ohne Zuordnung" / "Not assigned"
			// in its breadcrumb or mobile parent link, and must not link back to /unassigned/.
			const unitRoutePath =
				locale === "de" ? "/2026/einheit/produktbudget-90001/" : "/en/2026/unit/produktbudget-90001/";
			const unitHtml = await readFile(routeToDistFile(distFixture, unitRoutePath), "utf8");
			assert.doesNotMatch(
				unitHtml,
				/Ohne Zuordnung|Not assigned/,
				`${unitRoutePath}: M1 — sole unassigned child unit page must not contain Ohne Zuordnung / Not assigned`,
			);
			assert.equal(
				unitHtml.includes("/unassigned/"),
				false,
				`${unitRoutePath}: M1 — sole unassigned child unit page must not link back to /unassigned/`,
			);
			const parentLink = unitHtml.match(/<a\b([^>]*data-parent-link[^>]*)>([\s\S]*?)<\/a>/i);
			assert.ok(parentLink, `${unitRoutePath}: M1 — missing mobile data-parent-link`);
			assert.equal(
				parentLink[1].match(/\bhref="([^"]+)"/i)?.[1],
				rootRoute,
				`${unitRoutePath}: M1 — mobile parent link must lead to ${rootRoute}`,
			);
			const trailBlock = unitHtml.match(/<div\b[^>]*data-page-trails[^>]*>([\s\S]*?)<\/div>\s*<p\b/i)?.[0] ?? unitHtml;
			assert.ok(
				trailBlock.includes("Allgemeine Finanzwirtschaft"),
				`${unitRoutePath}: M1 — breadcrumb must carry the child's name`,
			);
		}

		// ---- B. Synthetic fixture: multi-child unassigned, hh-assign manifest notice, trend 0 € & absent ----
		await cp(path.join(pkgRoot, "tests/fixture"), synthRoot, { recursive: true });
		const synthApi = path.join(synthRoot, "api");
		const synthMuniDir = path.join(synthApi, "v1/budget/999990000000");

		// B1. Add manifest.json assigned[] entry for produktbudget-11101 in plan 2026.
		const manifestPath = path.join(synthRoot, "manifest.json");
		const manifestJson = JSON.parse(await readFile(manifestPath, "utf8"));
		manifestJson.assigned = [
			{
				plan_year: 2026,
				unit: { slug: "produktbudget-11101", level: "produktbudget", key: "11101", name: "Steuerung und Gemeinderat" },
				code: "1.1.1",
				reason: "key",
			},
		];
		await writeFile(manifestPath, JSON.stringify(manifestJson, null, 2), "utf8");

		// B2. Add group-zero (printed 0 € in 2026, >0 in 2025) and group-gone (only in 2025).
		const task2025Path = path.join(synthMuniDir, "plans/2025/lenses/task.json");
		const task2025 = JSON.parse(await readFile(task2025Path, "utf8"));
		task2025.nodes.push(
			{
				id: "group-zero",
				parent: "area-1",
				kind: "group",
				label: "Ausgelaufene Sonderaufgabe",
				code: "1.8",
				unit: null,
				figures: makeFigures(2025, "plan", 50_000, 0),
				kinds: [],
			},
			{
				id: "group-gone",
				parent: "area-1",
				kind: "group",
				label: "Frühere Projektgruppe",
				code: "1.9",
				unit: null,
				figures: makeFigures(2025, "plan", 75_000, 0),
				kinds: [],
			},
		);
		await writeFile(task2025Path, JSON.stringify(task2025, null, 2), "utf8");

		// Clear legacy document-wide held_back in synthetic 2026 plan so group-zero tests explicit zero-printed.
		const plan2026Path = path.join(synthMuniDir, "plans/2026.json");
		const plan2026 = JSON.parse(await readFile(plan2026Path, "utf8"));
		plan2026.document.held_back = 0;
		await writeFile(plan2026Path, JSON.stringify(plan2026, null, 2), "utf8");

		// Add a second child under unassigned in 2026 -> multi-child unassigned keeps "Ohne Zuordnung" / "Not assigned".
		// Also add group-zero with explicit 0 € in 2026 task.json (group-gone stays absent in 2026).
		const task2026Path = path.join(synthMuniDir, "plans/2026/lenses/task.json");
		const task2026 = JSON.parse(await readFile(task2026Path, "utf8"));
		task2026.nodes.push(
			{
				id: "unit-produktbudget-90002",
				parent: "unassigned",
				kind: "unit",
				label: "Sonstige unzugeordnete Aufgabe",
				code: null,
				unit: {
					slug: "produktbudget-90002",
					level: "produktbudget",
					key: "90002",
					name: "Sonstige unzugeordnete Aufgabe",
				},
				figures: makeFigures(2026, "plan", 100_000, 0),
				kinds: [],
			},
			{
				id: "group-zero",
				parent: "area-1",
				kind: "group",
				label: "Ausgelaufene Sonderaufgabe",
				code: "1.8",
				unit: null,
				figures: makeFigures(2026, "plan", 0, 0),
				kinds: [],
			},
		);
		await writeFile(task2026Path, JSON.stringify(task2026, null, 2), "utf8");

		// Copy unit json for the second unassigned child in 2026 so Astro builds its unit page cleanly.
		const u90001Path = path.join(synthMuniDir, "plans/2026/units/produktbudget-90001.json");
		const u90002Json = JSON.parse(await readFile(u90001Path, "utf8"));
		u90002Json.unit = {
			slug: "produktbudget-90002",
			level: "produktbudget",
			key: "90002",
			name: "Sonstige unzugeordnete Aufgabe",
		};
		await writeFile(
			path.join(synthMuniDir, "plans/2026/units/produktbudget-90002.json"),
			JSON.stringify(u90002Json, null, 2),
			"utf8",
		);

		await enrichApiDir(synthApi);
		runAstroBuild(synthApi, distSynth);

		// Verify B1: assigned-code quiet notice on produktbudget-11101 (DE & EN), absent on produktbudget-11201.
		for (const [route, expectedNote] of [
			["/2026/einheit/produktbudget-11101/", fill(de.unitView.assignedCodeNote, { planYear: 2026, code: "1.1.1" })],
			["/en/2026/unit/produktbudget-11101/", fill(en.unitView.assignedCodeNote, { planYear: 2026, code: "1.1.1" })],
		]) {
			const html = await readFile(routeToDistFile(distSynth, route), "utf8");
			assert.match(html, /data-assigned-code-note/, `${route}: missing assigned-code quiet notice`);
			assert.ok(stripTags(html).includes(expectedNote), `${route}: assigned-code notice wording mismatch`);
		}
		const nonAssignedHtml = await readFile(routeToDistFile(distSynth, "/2026/einheit/produktbudget-11201/"), "utf8");
		assert.doesNotMatch(
			nonAssignedHtml,
			/data-assigned-code-note/,
			"non-assigned unit must not render assigned-code notice",
		);

		// Verify B2: multi-child unassigned in 2026 keeps "Ohne Zuordnung" / "Not assigned" and links to bucket.
		const synth2026De = await readFile(routeToDistFile(distSynth, "/2026/"), "utf8");
		assert.ok(
			synth2026De.includes('href="/2026/aufgabe/unassigned/#bild"'),
			"multi-child unassigned must link to bucket",
		);
		assert.ok(synth2026De.includes("Ohne Zuordnung"), "multi-child unassigned must keep Ohne Zuordnung");
		const synth2026En = await readFile(routeToDistFile(distSynth, "/en/2026/"), "utf8");
		assert.ok(
			synth2026En.includes('href="/en/2026/task/unassigned/#bild"'),
			"EN multi-child unassigned must link to bucket",
		);
		assert.ok(synth2026En.includes(en.nodeKinds.unassigned), "EN multi-child unassigned must keep Not assigned");

		// Verify B3: trend newest year 0 € (group-zero) and absent (group-gone) render one-sentence explanations.
		for (const [route, expectedKind] of [
			["/verlauf/aufgabe/group-zero/", "zero-printed"],
			["/en/trend/task/group-zero/", "zero-printed"],
			["/verlauf/aufgabe/group-gone/", "missing-in-plan"],
			["/en/trend/task/group-gone/", "missing-in-plan"],
		]) {
			const html = await readFile(routeToDistFile(distSynth, route), "utf8");
			assert.match(
				html,
				new RegExp(`data-trend-newest-note="${expectedKind}"`),
				`${route}: expected data-trend-newest-note="${expectedKind}"`,
			);
		}
		// group-gone must NEVER show "0 €" for 2026 in its trend table.
		const goneDeHtml = await readFile(routeToDistFile(distSynth, "/verlauf/aufgabe/group-gone/"), "utf8");
		const goneTable = goneDeHtml.match(/<table\b[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "";
		assert.equal(
			goneTable.includes("2026"),
			false,
			"absent year 2026 must not appear as a 0 € row in group-gone table",
		);

		// ---- C. Live headless Chromium CDP check (fails in CI, explicitly skips locally if no Chrome) ----
		await t.test("Chromium 1280 px and 375 px layout, 44 px touch targets, and theme swatch parity", async (st) => {
			const chromeBin = findHeadlessChrome();
			if (!chromeBin) {
				if (process.env.CI) {
					assert.fail("No headless Chromium binary found in CI for directory layout verification");
				}
				st.skip("No headless Chromium binary found; skipping live directory browser verification");
				return;
			}
			const server = await startDistServer(distFixture);
			const browser = await launchCdpBrowser(chromeBin);
			try {
				const routesToCheck = [
					"/2026/verzeichnis/",
					"/en/2026/index/",
					"/2026/aufgabe/unassigned/",
					"/2026/einheit/produktbudget-90001/",
					"/404.html",
				];

				for (const [width, height] of [
					[1280, 800],
					[375, 812],
				]) {
					await browser.setViewport(width, height);
					for (const route of routesToCheck) {
						await browser.goto(`${server.origin}${route}`);
						const m = await browser.eval(`(() => {
							const firstGroup = document.querySelector(".dir-group");
							const letterScrollMargin = firstGroup ? parseFloat(getComputedStyle(firstGroup).scrollMarginTop) : null;
							const swatchCount = document.querySelectorAll("[data-directory-row] .dir-swatch").length;
							const dirLinkInNav = !!document.querySelector('nav.nav-links a[href*="/verzeichnis/"], nav.nav-links a[href*="/index/"]');
							const dirLinkInPhone = !!document.querySelector('details.phone-menu a[href*="/verzeichnis/"], details.phone-menu a[href*="/index/"]');
							const alphaLinks = [...document.querySelectorAll("a.alpha-link")];
							const minAlphaW = alphaLinks.length > 0 ? Math.min(...alphaLinks.map((el) => Math.round(el.getBoundingClientRect().width))) : null;
							const minAlphaH = alphaLinks.length > 0 ? Math.min(...alphaLinks.map((el) => Math.round(el.getBoundingClientRect().height))) : null;
							const dirLinks = [...document.querySelectorAll("a.dir-link")];
							const minDirRowH = dirLinks.length > 0 ? Math.min(...dirLinks.map((el) => Math.round(el.getBoundingClientRect().height))) : null;
							const promptLink = document.querySelector("a.directory-link");
							const promptLinkH = promptLink ? Math.round(promptLink.getBoundingClientRect().height) : null;
							return {
								sw: document.documentElement.scrollWidth,
								vw: document.documentElement.clientWidth,
								letterScrollMargin,
								swatchCount,
								dirLinkInNav,
								dirLinkInPhone,
								minAlphaW,
								minAlphaH,
								minDirRowH,
								promptLinkH,
							};
						})()`);
						st.diagnostic(
							`${width}px ${route}: sw=${m.sw}/${m.vw} swatches=${m.swatchCount} letterScrollMargin=${m.letterScrollMargin ?? "-"}px alpha=${m.minAlphaW ?? "-"}x${m.minAlphaH ?? "-"}px dirLinkH=${m.minDirRowH ?? "-"}px promptH=${m.promptLinkH ?? "-"}px`,
						);
						assert.ok(m.sw <= m.vw, `${width}px ${route}: horizontal overflow ${m.sw} > ${m.vw}`);
						assert.equal(
							m.dirLinkInNav,
							true,
							`${width}px ${route}: directory link must stand in desktop nav on every page`,
						);
						assert.equal(m.dirLinkInPhone, true, `${width}px ${route}: directory link must stand in phone menu`);
						if (route.includes("/verzeichnis/") || route.includes("/index/")) {
							assert.ok(m.swatchCount >= 5, `${width}px ${route}: expected rendered area swatches`);
							assert.ok(
								m.letterScrollMargin !== null && m.letterScrollMargin >= 48,
								`${width}px ${route}: letter heading scroll-margin-top (${m.letterScrollMargin}px) must clear sticky bar`,
							);
							assert.ok(
								m.minAlphaW !== null && m.minAlphaW >= 44 && m.minAlphaH !== null && m.minAlphaH >= 44,
								`${width}px ${route}: .alpha-link touch target (${m.minAlphaW}x${m.minAlphaH}px) must be >= 44x44px`,
							);
							assert.ok(
								m.minDirRowH !== null && m.minDirRowH >= 44,
								`${width}px ${route}: .dir-link touch target height (${m.minDirRowH}px) must be >= 44px`,
							);
						}
						if (m.promptLinkH !== null) {
							assert.ok(
								m.promptLinkH >= 44,
								`${width}px ${route}: .directory-link touch target height (${m.promptLinkH}px) must be >= 44px`,
							);
						}
					}
				}

				// Verify swatch colour on /2026/verzeichnis/ matches area bar mark on /2026/ in light and dark themes.
				await browser.setViewport(1280, 800);
				for (const theme of ["light", "dark"]) {
					await browser.goto(`${server.origin}/2026/`);
					const rootColours = await browser.eval(`(() => {
						document.documentElement.dataset.theme = ${JSON.stringify(theme)};
						const out = {};
						for (const slot of ["1", "2", "unassigned"]) {
							const el = document.querySelector(".bar-mark.slot-" + slot);
							if (el) out[slot] = getComputedStyle(el).backgroundColor;
						}
						return out;
					})()`);
					await browser.goto(`${server.origin}/2026/verzeichnis/`);
					const dirColours = await browser.eval(`(() => {
						document.documentElement.dataset.theme = ${JSON.stringify(theme)};
						const out = {};
						for (const slot of ["1", "2", "unassigned"]) {
							const el = document.querySelector("[data-directory-row] .dir-swatch.slot-" + slot);
							if (el) out[slot] = getComputedStyle(el).backgroundColor;
						}
						return out;
					})()`);
					st.diagnostic(
						`swatch colours (${theme}): root=${JSON.stringify(rootColours)} dir=${JSON.stringify(dirColours)}`,
					);
					for (const slot of ["1", "2", "unassigned"]) {
						assert.ok(rootColours[slot], `${theme}: missing root .bar-mark.slot-${slot}`);
						assert.equal(
							dirColours[slot],
							rootColours[slot],
							`${theme}: directory swatch slot-${slot} must match root bar mark colour`,
						);
					}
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

// ---------------------------------------------------------------------------
// 6. Concept doc route table invariant (machine-decidable addresses only; L2)
// ---------------------------------------------------------------------------

test("hh-web-polish Req 11 (built site): trend pages carry the A–Z directory prompt linking to the newest year directory", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-dir-trend-"));
	try {
		runAstroBuild(fixtureApiRoot, distDir);
		for (const [route, expectedPrompt, expectedHref] of [
			["/verlauf/aufgabe/", de.directory.prompt, "/2026/verzeichnis/"],
			["/verlauf/aufgabe/area-1/", de.directory.prompt, "/2026/verzeichnis/"],
			["/en/trend/task/", en.directory.prompt, "/en/2026/index/"],
			["/en/trend/task/area-1/", en.directory.prompt, "/en/2026/index/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const dirBlock = html.match(/<p\b[^>]*data-directory-prompt[^>]*>([\s\S]*?)<\/p>/i)?.[0] ?? "";
			assert.ok(dirBlock, `${route}: trend page must carry data-directory-prompt`);
			assert.ok(dirBlock.includes(expectedPrompt), `${route}: missing prompt "${expectedPrompt}"`);
			assert.ok(dirBlock.includes(`href="${expectedHref}"`), `${route}: must link to ${expectedHref}`);
		}
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});

test("Concept doc docs/ideas/haushalt-portal.md views table lists the DE and EN directory routes", async () => {
	const doc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	assert.match(doc, /`\/\{year\}\/verzeichnis\/`/, "concept doc views table must name /{year}/verzeichnis/");
	assert.match(doc, /`\/en\/\{year\}\/index\/`/, "concept doc views table must name /en/{year}/index/");
});
