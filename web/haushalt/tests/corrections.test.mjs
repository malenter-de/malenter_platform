// Unit and built-site tests for hh-web-corrections (Requirements 1–7):
// - Notice formatting for amend (with year, commitment column, empty printed cell,
//   item with label) and refile in German and English (with lang="de" on German text).
// - Scoping: full notice on unit page & unit lens node, quiet one-line summary on
//   nodes above, nothing on unrelated units/nodes, moved-away line only when a unit
//   page lost its own figures for a statement.
// - Trend page marks (non-colour mark + sr-only alt) and notice above trend table.
// - Data page listing corrections beside held-back tables.
// - Method page explaining corrections and no longer listing plan 2020 as missing.
// - Older frozen answers without Document.corrections render unchanged.
// - CSS overflow safety at 375 px width.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { indexLensTree } from "../src/lib/budget.ts";
import {
	documentCorrectionsFromCaveats,
	findCaveatDocument,
	findCaveatNode,
	findCaveatNodeColumn,
	findCaveatUnit,
	findCaveatUnitColumn,
	findCaveatUnitTable,
	formatCorrectionLine,
	formatWholeBudgetFinancialDiffNotice,
	formatWholeBudgetResultDiffNotice,
} from "../src/lib/corrections.ts";
import { validateDocumentCorrections } from "../src/lib/row-blocks.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";
import { enrichApiDir, enrichCorrection } from "./helpers/row-meta.mjs";
import { buildSyntheticComparisons, buildSyntheticInvestments } from "./helpers/series.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const NBSP = "\u00A0";

async function measureOverflowAt375(chromeBin, distDir, routes) {
	const server = await startDistServer(distDir);
	const browser = await launchCdpBrowser(chromeBin);
	try {
		await browser.setViewport(375, 900);
		const results = [];
		for (const route of routes) {
			await browser.goto(`${server.origin}${route}`);
			const metrics = await browser.eval(`(() => {
				const vw = document.documentElement.clientWidth;
				let worst = "";
				let max = 0;
				for (const el of document.querySelectorAll(
					"[data-correction-notice],[data-correction-summary],[data-trend-corrections],[data-refile-moved],.correction-line,.correction-trend-line,.correction-summary",
				)) {
					const r = el.getBoundingClientRect();
					if (r.right > max) {
						max = r.right;
						worst = el.className;
					}
				}
				return {
					sw: document.documentElement.scrollWidth,
					vw,
					corrRight: Math.ceil(max),
					worst: String(worst || "").trim(),
				};
			})()`);
			assert.equal(metrics.vw, 375, `${route}: Chromium viewport clientWidth must be 375 px, got ${metrics.vw}`);
			results.push({ route, ...metrics });
		}
		return results;
	} finally {
		await browser.close();
		await server.close();
	}
}

function runAstroBuild(apiDir, outDir) {
	buildSiteToOutDir(apiDir, outDir);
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

function renderLinePlain(line) {
	return `${line.beforePage}${line.pageLabel}${line.afterPageBeforeQuote}${line.quotedText ?? ""}${line.afterQuote} ${line.note}`;
}

async function collectFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectFiles(full, baseDir)));
		} else if (entry.isFile()) {
			files.push(path.relative(baseDir, full).split(path.sep).join("/"));
		}
	}
	return files.sort();
}

const sampleDoc2020 = {
	plan_year: 2020,
	kind: "budget_plan",
	title: "Haushaltsplan 2020",
	official_url: "https://example.invalid/haushalt-2020.pdf",
	sha256: "a".repeat(64),
	pages: 320,
	fetched_at: "2026-01-10T08:00:00Z",
	tables: 50,
	held_back: 0,
};

const sampleDoc2022 = {
	...sampleDoc2020,
	plan_year: 2022,
	title: "Haushaltsplan 2022",
	official_url: "https://example.invalid/haushalt-2022.pdf",
};

test("Requirement 1 & 5 (unit): formatCorrectionLine covers amend (year, commitment, empty cell, item) and refile in DE and EN", () => {
	// 1. Amend with a year and negative printed amount.
	const amendYear = {
		kind: "amend",
		unit: {
			slug: "produktgruppe-546",
			level: "Produktgruppe",
			key: "546",
			name: "Parkeinrichtungen",
			is_whole_budget: false,
		},
		statement: "result",
		part: 1,
		page: 235,
		printed_unit: null,
		row: 24,
		item: null,
		label: "Erträge aus internen Leistungsbeziehungen",
		column: 6,
		fiscal_year: 2020,
		column_kind: "plan",
		printed_eur: -300,
		corrected_eur: 0,
		note: "Das gedruckte Ergebnis bestätigt 0 EUR.",
	};
	const deYear = formatCorrectionLine(amendYear, sampleDoc2020, "de");
	assert.equal(
		renderLinePlain(deYear),
		`Korrigiert: Der Haushaltsplan 2020 druckt auf Seite 235 (example.invalid) in Zeile 24 „Erträge aus internen Leistungsbeziehungen“ für 2020 \u2212300${NBSP}€. Wir zeigen 0${NBSP}€. Das gedruckte Ergebnis bestätigt 0 EUR.`,
	);
	assert.equal(deYear.pageHref, "https://example.invalid/haushalt-2020.pdf#page=235");
	assert.equal(deYear.quotedLang, undefined);
	assert.equal(deYear.noteLang, undefined);

	const enYear = formatCorrectionLine(amendYear, sampleDoc2020, "en");
	assert.equal(
		renderLinePlain(enYear),
		"Corrected: On page 235 (example.invalid), budget plan 2020 prints \u2212€300 in row 24 “Erträge aus internen Leistungsbeziehungen” for 2020. We show €0. Das gedruckte Ergebnis bestätigt 0 EUR.",
	);
	assert.equal(enYear.quotedLang, "de");
	assert.equal(enYear.noteLang, "de");

	// 2. Amend in a commitment column.
	const amendCommitment = {
		...amendYear,
		statement: "financial",
		page: 303,
		row: 44,
		label: "Änderung des Finanzmittelbestandes",
		column: 7,
		fiscal_year: null,
		column_kind: "commitment",
		printed_eur: 19785000,
		corrected_eur: 0,
		note: "Gesamtsumme statt Teilsumme gedruckt.",
	};
	const deCommit = formatCorrectionLine(amendCommitment, sampleDoc2020, "de");
	assert.ok(renderLinePlain(deCommit).includes("in der Spalte der Verpflichtungsermächtigungen"));
	assert.ok(renderLinePlain(deCommit).includes(`19.785.000${NBSP}€`));
	assert.equal(deCommit.pageHref, "https://example.invalid/haushalt-2020.pdf#page=303");

	const enCommit = formatCorrectionLine(amendCommitment, sampleDoc2020, "en");
	assert.ok(renderLinePlain(enCommit).includes("in the commitment authorisations column"));
	assert.ok(renderLinePlain(enCommit).includes("€19,785,000"));
	assert.equal(enCommit.noteLang, "de");

	// 3. Amend whose printed cell was empty (printed_eur: null).
	const amendEmpty = {
		...amendYear,
		statement: "financial",
		page: 95,
		row: 45,
		label: "Finanzmittelbestand am Anfang des Haushaltsjahres",
		column: 6,
		fiscal_year: 2020,
		column_kind: "plan",
		printed_eur: null,
		corrected_eur: -1759218,
		note: "Anfangsbestand fehlt im Druck.",
	};
	const deEmpty = formatCorrectionLine(amendEmpty, sampleDoc2020, "de");
	assert.ok(renderLinePlain(deEmpty).includes("für 2020 keinen Betrag. Wir zeigen \u22121.759.218"));
	const enEmpty = formatCorrectionLine(amendEmpty, sampleDoc2020, "en");
	assert.ok(renderLinePlain(enEmpty).includes("prints no amount in row 45"));
	assert.ok(renderLinePlain(enEmpty).includes("We show \u2212€1,759,218."));

	// 4. Amend on an item below a row (must name its label).
	const amendItem = {
		...amendYear,
		page: 25,
		row: 4,
		item: "4311000",
		label: "Verwaltungsgebühren Meldewesen",
		printed_eur: null,
		corrected_eur: 300000,
		note: "Position 4311000 ergänzt.",
	};
	const deItem = formatCorrectionLine(amendItem, sampleDoc2020, "de");
	assert.ok(renderLinePlain(deItem).includes("in Zeile 4, Position 4311000 „Verwaltungsgebühren Meldewesen“"));
	const enItem = formatCorrectionLine(amendItem, sampleDoc2020, "en");
	assert.ok(renderLinePlain(enItem).includes("in row 4, item 4311000 “Verwaltungsgebühren Meldewesen”"));
	assert.equal(enItem.quotedLang, "de");

	// 5. Refile (API delivers the formatted dotted code on printed_unit.code; portal never guesses it from level words).
	const refile = {
		kind: "refile",
		unit: {
			slug: "1-12-produktgruppe-122",
			level: "Produktgruppe",
			key: "122",
			name: "Ordnungsangelegenheiten",
			is_whole_budget: false,
		},
		statement: "result",
		part: 1,
		page: 105,
		printed_unit: {
			level: "Produktgruppe",
			key: "111",
			code: "1.1.1",
			name: "Verwaltungssteuerung und -service",
		},
		row: null,
		item: null,
		label: null,
		column: null,
		fiscal_year: null,
		column_kind: null,
		printed_eur: null,
		corrected_eur: null,
		note: "Die Zahlen gehören zu 1.2.2 Ordnungsangelegenheiten.",
	};
	const deRefile = formatCorrectionLine(refile, sampleDoc2022, "de");
	assert.equal(
		renderLinePlain(deRefile),
		"Im Haushaltsplan 2022 stehen diese Zahlen auf Seite 105 (example.invalid) unter der Überschrift „1.1.1 Verwaltungssteuerung und -service“. Die Zahlen gehören zu 1.2.2 Ordnungsangelegenheiten.",
	);
	assert.equal(deRefile.pageHref, "https://example.invalid/haushalt-2022.pdf#page=105");

	const enRefile = formatCorrectionLine(refile, sampleDoc2022, "en");
	assert.equal(
		renderLinePlain(enRefile),
		"In budget plan 2022, these figures stand on page 105 (example.invalid) under the heading “1.1.1 Verwaltungssteuerung und -service”. Die Zahlen gehören zu 1.2.2 Ordnungsangelegenheiten.",
	);
	assert.equal(enRefile.quotedLang, "de");
	assert.equal(enRefile.noteLang, "de");

	// Additional real-release printed_unit.code shapes from the API; when code is absent, falls back to raw key.
	assert.equal(
		formatCorrectionLine(
			{ ...refile, printed_unit: { level: "Produktbereich", key: "11", code: "1.1", name: "Innere Verwaltung" } },
			sampleDoc2022,
			"de",
		).quotedText,
		"1.1 Innere Verwaltung",
	);
	assert.equal(
		formatCorrectionLine(
			{
				...refile,
				printed_unit: { level: "Produktbereich", key: "11-12", code: "1.1-1.2", name: "Innere Verwaltung" },
			},
			sampleDoc2022,
			"de",
		).quotedText,
		"1.1-1.2 Innere Verwaltung",
	);
	assert.equal(
		formatCorrectionLine(
			{ ...refile, printed_unit: { level: "Produkt", key: "11120", code: "1.1.1.20", name: "Zentrale Dienste" } },
			sampleDoc2022,
			"de",
		).quotedText,
		"1.1.1.20 Zentrale Dienste",
	);
	assert.equal(
		formatCorrectionLine(
			{ ...refile, printed_unit: { level: "Produktgruppe", key: "111", name: "Verwaltungssteuerung und -service" } },
			sampleDoc2022,
			"de",
		).quotedText,
		"111 Verwaltungssteuerung und -service",
	);
});

test("Requirement 2 & 6 (unit): precomputed caveats scoping rules from getCaveats", async () => {
	const plan2026 = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	const caveats = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/caveats.json"), "utf8"));
	const col2026 = { fiscalYear: 2026, role: "plan" };
	const col2024 = { fiscalYear: 2024, role: "actual" };

	// Table-level matching from getCaveats.
	const u11101 = findCaveatUnit(caveats, 2026, "produktbudget-11101");
	const u11201 = findCaveatUnit(caveats, 2026, "produktbudget-11201");
	const u12101 = findCaveatUnit(caveats, 2026, "produktbudget-12101");
	assert.equal(findCaveatUnitTable(u11101, "result", 1)?.corrections.length ?? 0, 1);
	assert.equal(findCaveatUnitTable(u11101, "financial", 1)?.corrections.length ?? 0, 1);
	assert.equal(findCaveatUnitTable(u11201, "result", 1)?.corrections.length ?? 0, 1);
	assert.equal(findCaveatUnitTable(u11201, "result", 2)?.corrections.length ?? 0, 1);
	assert.equal(findCaveatUnitTable(u12101, "result", 1)?.corrections.length ?? 0, 0);

	// Column scoping from getCaveats: 2026 plan includes amend on 11101 + refile & item amend on 11201 (financial commitment excluded);
	// refile impact is also reported on 11101's per-measure impacts for every column.
	assert.equal(findCaveatUnitColumn(u11101, col2026)?.result_corrections.length ?? 0, 1);
	assert.equal(findCaveatUnitColumn(u11101, col2024)?.result_corrections.length ?? 0, 0);
	assert.ok((findCaveatUnitColumn(u11101, col2024)?.measures.length ?? 0) > 0);
	assert.equal(findCaveatUnitColumn(u11201, col2026)?.result_corrections.length ?? 0, 2);
	assert.equal(findCaveatUnitColumn(u11201, col2024)?.result_corrections.length ?? 0, 1);

	// Ancestor scoping via backend getComparisons: root, area-1, group-1-1 see corrected descendants; area-2, group-1-2, unassigned see none.
	const fixtureBudget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const plan2025Raw = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/plans/2025.json"), "utf8"),
	);
	const task2025Raw = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/plans/2025/lenses/task.json"), "utf8"),
	);
	const task2026Raw = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const comp2026 = buildSyntheticComparisons({
		fiscalYear: 2026,
		budget: fixtureBudget,
		plansByYear: { 2025: plan2025Raw, 2026: plan2026 },
		taskTreesByPlanYear: { 2025: task2025Raw, 2026: task2026Raw },
	});
	const comp2024 = buildSyntheticComparisons({
		fiscalYear: 2024,
		budget: fixtureBudget,
		plansByYear: { 2025: plan2025Raw, 2026: plan2026 },
		taskTreesByPlanYear: { 2025: task2025Raw, 2026: task2026Raw },
	});
	const desc2026 = (nid) =>
		comp2026.default.lenses.task.nodes.find((n) => n.id === nid)?.current_plan_descendant_corrected_unit_slugs ?? [];
	const desc2024 = (nid) =>
		comp2024.default.lenses.task.nodes.find((n) => n.id === nid)?.current_plan_descendant_corrected_unit_slugs ?? [];
	// Requirement 2 & Review 1 M2: intra-group refile (11101 -> 11201, both inside group-1-1) cancels
	// in group-1-1/area-1/root, and 11201's part-2 item amend does not feed ancestor totals, so 2024 actual
	// has no total-changing descendant on group-1-1 while 2026 plan keeps only 11101's row-24 amend.
	assert.deepEqual(desc2026("group-1-1"), ["produktbudget-11101"]);
	assert.deepEqual(desc2024("group-1-1"), []);
	assert.deepEqual(desc2026("area-1"), ["produktbudget-11101"]);
	assert.deepEqual(desc2026("root"), ["produktbudget-11101"]);
	assert.equal(desc2026("area-2").length, 0);
	assert.equal(desc2026("group-1-2").length, 0);
	assert.equal(desc2026("unit-produktbudget-11201").length, 0);

	// Refile printed_unit rule: unit 11101 kept its own result table -> moved_away_refiles is empty.
	assert.equal(u11101?.moved_away_refiles.length ?? 0, 0);
	assert.equal(findCaveatDocument(caveats, plan2026.document.sha256)?.correction_count, 4);
	assert.equal(documentCorrectionsFromCaveats(caveats, plan2026.document.sha256).length, 4);

	// Department lens (L2): root sums only leaf units, and a parent unit displays its own printed figures.
	const deptTree = {
		release: plan2026.release,
		area: plan2026.area,
		plan_year: 2026,
		lens: "department",
		nodes: [
			{ id: "root", parent: null, kind: "root", label: "Musterstadt", code: null, unit: null, figures: [] },
			{
				id: "sachbereich-3",
				parent: "root",
				kind: "unit",
				label: "Sachbereich 3",
				code: null,
				unit: { slug: "sachbereich-3", level: "Sachbereich", key: "3", name: "Sachbereich 3", is_whole_budget: false },
				figures: [],
			},
			{
				id: "produkt-311",
				parent: "sachbereich-3",
				kind: "unit",
				label: "Produkt 311",
				code: "3.1.1",
				unit: { slug: "produkt-311", level: "Produkt", key: "311", name: "Produkt 311", is_whole_budget: false },
				figures: [],
			},
		],
	};
	const deptDoc = {
		...plan2026.document,
		corrections: [
			{
				kind: "amend",
				unit: { slug: "sachbereich-3", level: "Sachbereich", key: "3", name: "Sachbereich 3", is_whole_budget: false },
				statement: "result",
				part: 1,
				page: 120,
				printed_unit: null,
				row: 11,
				item: null,
				label: "Personalaufwendungen",
				column: 2,
				column_kind: "plan",
				fiscal_year: 2026,
				printed_eur: 1000,
				corrected_eur: 2000,
				note: "Druckfehler in der Summe des Sachbereichs.",
			},
			{
				kind: "amend",
				unit: { slug: "produkt-311", level: "Produkt", key: "311", name: "Produkt 311", is_whole_budget: false },
				statement: "result",
				part: 1,
				page: 125,
				printed_unit: null,
				row: 11,
				item: null,
				label: "Personalaufwendungen",
				column: 2,
				column_kind: "plan",
				fiscal_year: 2026,
				printed_eur: 500,
				corrected_eur: 600,
				note: "Druckfehler im Einzelprodukt.",
			},
		],
	};
	const compDept = buildSyntheticComparisons({
		fiscalYear: 2026,
		budget: fixtureBudget,
		plansByYear: { 2025: plan2025Raw, 2026: { ...plan2026, document: deptDoc } },
		taskTreesByPlanYear: { 2025: task2025Raw, 2026: task2026Raw },
		deptTreesByPlanYear: { 2026: deptTree },
	});
	const deptRootNode = compDept.default.lenses.department.nodes.find((n) => n.id === "root");
	const deptParentNode = compDept.default.lenses.department.nodes.find((n) => n.id === "sachbereich-3");
	assert.deepEqual(
		deptRootNode?.current_plan_descendant_corrected_unit_slugs,
		["produkt-311"],
		"department root sums leaves only and must exclude non-leaf parent unit sachbereich-3",
	);
	assert.deepEqual(
		deptRootNode?.current_plan_all_result_corrections.map((c) => c.unit.slug),
		["produkt-311"],
		"department root correction rollup must include leaf units only",
	);
	assert.deepEqual(
		deptParentNode?.current_plan_descendant_corrected_unit_slugs,
		[],
		"parent unit node shows its own printed figures, not the sum of its children",
	);

	// Older frozen answers lacking Document.corrections return empty lists cleanly in comparisons and caveat lookups.
	const legacyDoc = { ...plan2026.document, corrections: undefined };
	assert.deepEqual(documentCorrectionsFromCaveats(null, legacyDoc.sha256), []);
	assert.equal(findCaveatNodeColumn(findCaveatNode(null, 2026, "task", "root"), col2026), null);
	const compLegacy = buildSyntheticComparisons({
		fiscalYear: 2026,
		budget: fixtureBudget,
		plansByYear: { 2025: plan2025Raw, 2026: { ...plan2026, document: legacyDoc } },
		taskTreesByPlanYear: { 2025: task2025Raw, 2026: task2026Raw },
	});
	const legacyRoot = compLegacy.default.lenses.task.nodes.find((n) => n.id === "root");
	assert.deepEqual(legacyRoot?.current_plan_all_result_corrections, []);
	assert.deepEqual(legacyRoot?.current_plan_descendant_corrected_unit_slugs, []);
});

test("Requirements 1–7 (built fixture): unit notices, ancestor one-liners, trend marks, data page, method page, and 375px CSS", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-corrections-fixture-"));

	try {
		runAstroBuild(fixtureApiRoot, distDir);

		// 1. Unit page 11101: result amend above table-result-1, commitment amend above table-financial-1, no refile notice.
		for (const [locale, route] of [
			["de", "/2026/einheit/produktbudget-11101/"],
			["en", "/en/2026/unit/produktbudget-11101/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const resultNotice = html.match(/<div\b[^>]*data-correction-scope="result-1"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			const finNotice = html.match(/<div\b[^>]*data-correction-scope="financial-1"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.ok(resultNotice.length > 0, `${route}: missing result-1 correction notice`);
			assert.ok(finNotice.length > 0, `${route}: missing financial-1 correction notice`);
			// Directly above each affected BudgetTable as an immediate DOM sibling (no element in between).
			assert.match(
				html,
				/<div\b[^>]*data-correction-scope="result-1"[^>]*>[\s\S]*?<\/div>\s*(?:<!--[\s\S]*?-->\s*)*<div\b[^>]*class="table-block[^>]*\bid="table-result-1"/i,
				`${route}: result-1 notice must stand immediately above table-result-1`,
			);
			assert.match(
				html,
				/<div\b[^>]*data-correction-scope="financial-1"[^>]*>[\s\S]*?<\/div>\s*(?:<!--[\s\S]*?-->\s*)*<div\b[^>]*class="table-block[^>]*\bid="table-financial-1"/i,
				`${route}: financial-1 notice must stand immediately above table-financial-1`,
			);
			assert.ok(resultNotice.includes("#page=38"), `${route}: result notice must link to #page=38`);
			assert.ok(finNotice.includes("#page=13"), `${route}: financial notice must link to #page=13`);
			assert.match(
				resultNotice,
				/data-correction-data-link/,
				`${route}: result notice must link to the full note on /daten/`,
			);
			assert.match(
				finNotice,
				/data-correction-data-link/,
				`${route}: financial notice must link to the full note on /daten/`,
			);
			assert.doesNotMatch(html, /data-corrected-mark/, `${route}: must never render '*' marks at numbers`);
			assert.ok(
				finNotice.includes(
					locale === "de"
						? "in der Spalte der Verpflichtungsermächtigungen"
						: "in the commitment authorisations column",
				),
				`${route}: financial notice must name commitment column`,
			);
			assert.doesNotMatch(
				html,
				/data-refile-moved/,
				`${route}: 11101 kept its own result plan and must not show a moved-away refile line`,
			);
			assert.doesNotMatch(
				resultNotice,
				/class="correction-leaving/,
				`${route}: notice stays compact without a redundant extra leaving-notice paragraph`,
			);
			if (locale === "en") {
				assert.match(
					resultNotice,
					/<span\b[^>]*lang="de"[^>]*>[^<]*Erträge/,
					`${route}: German label must carry lang="de"`,
				);
				assert.match(
					resultNotice,
					/<span\b[^>]*class="correction-note[^"]*"[^>]*lang="de"/,
					`${route}: German note must carry lang="de"`,
				);
			}
		}

		// 2. Unit page 11201: refile above table-result-1, item + empty-printed amend above table-result-2.
		for (const [locale, route] of [
			["de", "/2026/einheit/produktbudget-11201/"],
			["en", "/en/2026/unit/produktbudget-11201/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const r1 = html.match(/<div\b[^>]*data-correction-scope="result-1"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			const r2 = html.match(/<div\b[^>]*data-correction-scope="result-2"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.ok(r1.includes("#page=42"), `${route}: refile must link #page=42`);
			assert.ok(r1.includes("11101 Gremien und Verwaltung"), `${route}: refile must name printed heading`);
			assert.ok(r2.includes("#page=25"), `${route}: item amend must link #page=25`);
			assert.ok(r2.includes("4311000"), `${route}: item amend must name item number`);
			assert.ok(r2.includes("Verwaltungsgebühren Meldewesen"), `${route}: item amend must name item label`);
			assert.ok(
				r2.includes(locale === "de" ? "keinen Betrag" : "no amount"),
				`${route}: empty printed cell must say "${locale === "de" ? "keinen Betrag" : "no amount"}"`,
			);
		}

		// 3. Unit's own lens node (unit-produktbudget-11201): ONE notice box with <ul> list of 2 corrections above fig-strip.
		for (const route of ["/2026/aufgabe/unit-produktbudget-11201/", "/en/2026/task/unit-produktbudget-11201/"]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const notices = [...html.matchAll(/data-correction-notice/g)];
			assert.equal(notices.length, 1, `${route}: several corrections must render as one notice box, not several`);
			assert.match(
				html,
				/<div\b[^>]*data-correction-notice[^>]*>[\s\S]*?<\/div>\s*(?:<!--[\s\S]*?-->\s*)*<dl\b[^>]*class="fig-strip/i,
				`${route}: notice must stand immediately above figure block`,
			);
			const noticeBlock = html.match(/<div\b[^>]*data-correction-notice[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.equal(
				[...noticeBlock.matchAll(/<li\b[^>]*data-correction-kind=/g)].length,
				2,
				`${route}: one notice must list both result corrections`,
			);
		}

		// 4. Nodes above in lens (group-1-1, area-1, root): quiet one-line summary linking to corrected units, NEVER full list.
		for (const [locale, route] of [
			["de", "/2026/aufgabe/group-1-1/"],
			["de", "/2026/aufgabe/area-1/"],
			["de", "/2026/"],
			["en", "/en/2026/task/group-1-1/"],
			["en", "/en/2026/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.doesNotMatch(html, /data-correction-notice/, `${route}: ancestor node must never show full notice list`);
			const summary = html.match(/<p\b[^>]*data-correction-summary[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			assert.ok(summary.length > 0, `${route}: ancestor node must show quiet one-line summary`);
			assert.ok(
				summary.includes(locale === "de" ? de.corrections.ancestorPrefix : en.corrections.ancestorPrefix),
				`${route}: ancestor summary must use catalogue prefix`,
			);
			assert.ok(summary.includes("Gremien und Verwaltung"), `${route}: ancestor summary must link 11101`);
			// Requirement 2 & 7: 11201's refile cancels inside group-1-1 (both 11101 and 11201 live under it)
			// and its part-2 item amend sits on a non-leaf unit, so it does not change group-1-1/area-1/root totals.
			assert.ok(
				!summary.includes("Bürgerbüro und Wahlen"),
				`${route}: ancestor summary must not link 11201 for cancelling refile / non-leaf item amend`,
			);
			assert.ok(
				summary.includes(`300${NBSP}€`) || summary.includes("€300"),
				`${route}: ancestor summary must name printed/shown value`,
			);
			assert.match(
				summary,
				/data-correction-data-link/,
				`${route}: ancestor summary must link to the full note on /daten/`,
			);
			assert.doesNotMatch(html, /data-corrected-mark/, `${route}: must never render '*' marks at numbers`);
			assert.match(
				html,
				/<p\b[^>]*data-correction-summary[^>]*>[\s\S]*?<\/p>\s*(?:<!--[\s\S]*?-->\s*)*<dl\b[^>]*class="fig-strip/i,
				`${route}: ancestor summary must stand immediately above figure block`,
			);
		}

		// 5. Unrelated units and nodes: nothing.
		for (const route of [
			"/2026/aufgabe/area-2/",
			"/2026/aufgabe/group-1-2/",
			"/2026/einheit/produktbudget-12101/",
			"/2026/einheit/produktbudget-21101/",
			"/2025/einheit/produktbudget-11101/",
			"/en/2026/task/area-2/",
			"/en/2026/unit/produktbudget-12101/",
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.doesNotMatch(html, /data-correction-notice/, `${route}: unrelated page must have no correction notice`);
			assert.doesNotMatch(html, /data-correction-summary/, `${route}: unrelated page must have no correction summary`);
			assert.doesNotMatch(html, /data-refile-moved/, `${route}: unrelated page must have no refile-moved notice`);
		}

		// 6. Trend pages: root (/verlauf/aufgabe/) renders income/expenses/result so 2026's row-24 amend
		//    shows notice directly above trend table; group-1-1 (expenses-only, intra-group refile cancels per Req 2)
		//    and area-2 show no false-positive notice.
		for (const [_locale, affectedRoute, cleanRoutes] of [
			["de", "/verlauf/aufgabe/", ["/verlauf/aufgabe/group-1-1/", "/verlauf/aufgabe/area-2/"]],
			["en", "/en/trend/task/", ["/en/trend/task/group-1-1/", "/en/trend/task/area-2/"]],
		]) {
			const html = await readFile(routeToDistFile(distDir, affectedRoute), "utf8");
			assert.doesNotMatch(html, /data-corrected-mark/, `${affectedRoute}: must never render '*' marks at numbers`);
			const trendNotice = html.match(/<div\b[^>]*data-trend-corrections[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.ok(trendNotice.length > 0, `${affectedRoute}: missing notice above trend table`);
			assert.match(
				trendNotice,
				/data-correction-data-link/,
				`${affectedRoute}: trend notice must link to full note on /daten/`,
			);
			assert.ok(
				trendNotice.includes(`300${NBSP}€`) || trendNotice.includes("€300"),
				`${affectedRoute}: trend notice must describe the correction change`,
			);
			assert.match(
				html,
				/<div\b[^>]*data-trend-corrections[^>]*>[\s\S]*?<\/div>\s*(?:<!--[\s\S]*?-->\s*)*<section\b[^>]*class="years-table-wrap/i,
				`${affectedRoute}: trend corrections summary must stand immediately above the trend table`,
			);
			const row2026 = html.match(/<tr\b[^>]*data-trend-year="2026"[^>]*>/i)?.[0] ?? "";
			const row2025 = html.match(/<tr\b[^>]*data-trend-year="2025"[^>]*>/i)?.[0] ?? "";
			assert.match(row2026, /data-corrected="true"/, `${affectedRoute}: 2026 row must carry data-corrected="true"`);
			assert.doesNotMatch(
				row2025,
				/data-corrected="true"/,
				`${affectedRoute}: 2025 row (no corrections) must not be flagged`,
			);

			for (const cleanRoute of cleanRoutes) {
				const cleanHtml = await readFile(routeToDistFile(distDir, cleanRoute), "utf8");
				assert.doesNotMatch(cleanHtml, /data-trend-corrections/, `${cleanRoute}: clean trend must have no notice`);
				assert.doesNotMatch(cleanHtml, /data-corrected-mark/, `${cleanRoute}: clean trend must have no mark`);
			}
		}

		// 6b. Home page: notices directly above plan card figures, overview chart, and featured areas — zero '*' marks.
		for (const [locale, route] of [
			["de", "/"],
			["en", "/en/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.doesNotMatch(html, /data-corrected-mark/, `${route}: must never render '*' marks at numbers`);
			assert.match(
				html,
				/<div\b[^>]*data-correction-scope="overview-cards"[^>]*>[\s\S]*?<\/div>\s*(?:<!--[\s\S]*?-->\s*)*<div\b[^>]*class="overview-cards/i,
				`${route}: overview cards must carry correction notice directly above them`,
			);
			const cardsNotice =
				html.match(/<div\b[^>]*data-correction-scope="overview-cards"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.match(
				cardsNotice,
				/data-correction-data-link/,
				`${route}: overview cards notice must link to full note on /daten/`,
			);
			// Requirement 2: the fixture's intra-group refile (11101 -> 11201) cancels inside root, and
			// 11101's row-24 amend changes result only (not expenses), so the expenses-only overview chart
			// must NOT carry a false-positive correction notice or flag 2026.
			assert.doesNotMatch(
				html,
				/data-correction-scope="overview-years"/,
				`${route}: expenses-only overview chart must not show notice when no correction changes expenses`,
			);
			const figHtml = html.match(/<figure\b[^>]*data-years-chart[^>]*>([\s\S]*?)<\/figure>/i)?.[1] ?? "";
			assert.doesNotMatch(
				figHtml,
				/data-year-slot="2026"[^>]*data-corrected="true"/,
				`${route}: 2026 overview chart slot must not be flagged when expenses are unchanged`,
			);
			assert.doesNotMatch(
				figHtml,
				/data-year-slot="2025"[^>]*data-corrected="true"/,
				`${route}: 2025 overview chart slot must not be flagged`,
			);
			assert.match(
				html,
				/data-correction-summary/,
				`${route}: featured areas section must carry a quiet correction summary line`,
			);
			const expectedDataHref = locale === "de" ? "/daten/#doc-" : "/en/data/#doc-";
			assert.ok(html.includes(expectedDataHref), `${route}: correction notices must link to ${expectedDataHref}`);
		}

		// 7. Data page: lists every correction of plan 2026 beside its held-back tables.
		for (const [locale, route] of [
			["de", "/daten/"],
			["en", "/en/data/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.match(html, /data-doc-held-back/, `${route}: must list held-back tables on data page`);
			const corrBlock =
				html.match(/<div\b[^>]*data-correction-scope="data-document"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.ok(corrBlock.length > 0, `${route}: must list corrections on data page`);
			assert.equal(
				[...corrBlock.matchAll(/<li\b[^>]*data-correction-kind=/g)].length,
				4,
				`${route}: plan 2026 must list all 4 corrections`,
			);
			for (const pageNo of [42, 38, 13, 25]) {
				assert.ok(corrBlock.includes(`#page=${pageNo}`), `${route}: data page corrections must link #page=${pageNo}`);
			}
			if (locale === "en") {
				assert.match(corrBlock, /lang="de"/, `${route}: German note/labels must carry lang="de"`);
			}
		}

		// 8. Method page: explains printing-error corrections and its "what is missing" section no longer names plan 2020.
		for (const [locale, route, catalogue] of [
			["de", "/methode/", de],
			["en", "/en/method/", en],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const plain = stripTags(html);
			const corrections = catalogue.pages.method.sections.find((section) => section.id === "corrections");
			const rendered =
				html.match(/<section\b[^>]*data-method-section="corrections"[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
			const [, headingHtml = "", textHtml = ""] =
				rendered.match(/<h2\b[^>]*>([\s\S]*?)<\/h2>\s*<p\b[^>]*>([\s\S]*?)<\/p>/i) ?? [];
			assert.ok(corrections.heading.trim() && corrections.body.trim(), `${locale}: corrections section must have text`);
			assert.equal(stripTags(headingHtml).trim(), corrections.heading, `${route}: must head the corrections section`);
			assert.equal(stripTags(textHtml).trim(), corrections.body, `${route}: must explain the corrections`);
			assert.doesNotMatch(
				`${corrections.heading} ${corrections.body}`,
				/Druckfehler|printing error|misprint/i,
				`${locale}: not every correction is a misprint`,
			);
			const contradictedClaim =
				locale === "de"
					? "Es übernimmt jede Zahl genau so, wie sie im Dokument steht"
					: "It takes every figure exactly as the document prints it";
			assert.ok(
				!plain.includes(contradictedClaim),
				`${route}: must not promise "${contradictedClaim}" while explaining printing-error corrections`,
			);
			assert.ok(
				!catalogue.pages.method.accountsSections.secondWithAccounts.includes(contradictedClaim),
				`${locale}: accountsSections.secondWithAccounts must not promise "${contradictedClaim}"`,
			);
			assert.ok(!plain.includes("Haushaltsplan 2020"), `${route}: must not list plan 2020 as missing`);
			assert.ok(!plain.includes("budget plan 2020"), `${route}: must not list budget plan 2020 as missing`);
			for (const section of catalogue.pages.method.sections) {
				assert.doesNotMatch(
					section.body,
					/\b2020\b/,
					`${locale}: method section "${section.id}" must not name plan 2020`,
				);
			}
			for (const [key, text] of Object.entries(catalogue.pages.method.accountsSections)) {
				assert.doesNotMatch(text, /\b2020\b/, `${locale}: method accountsSections.${key} must not name plan 2020`);
			}
		}

		// Every copy module under src/copy/ must not name plan 2020 as missing (Req 4 / Review 2 L3).
		for (const file of await collectFiles(path.join(pkgRoot, "src/copy"))) {
			const src = await readFile(path.join(pkgRoot, "src/copy", file), "utf8");
			assert.doesNotMatch(src, /\b2020\b/, `src/copy/${file}: must not name plan 2020`);
		}

		// 9. CSS overflow safety at 375 px width across built CSS (including grid track shrinking minmax(0, 1fr)).
		const allFiles = await collectFiles(distDir);
		const cssFiles = allFiles.filter((f) => f.endsWith(".css"));
		const samplePages = [
			"daten/index.html",
			"2026/einheit/produktbudget-11101/index.html",
			"2026/aufgabe/group-1-1/index.html",
			"verlauf/aufgabe/group-1-1/index.html",
		];
		const allCss = [
			...(await Promise.all(cssFiles.map((f) => readFile(path.join(distDir, f), "utf8")))),
			...(await Promise.all(samplePages.map((f) => readFile(path.join(distDir, f), "utf8")))),
		].join("\n");
		for (const cls of [".correction-notice", ".correction-summary", ".correction-trend-notice"]) {
			const escaped = cls.replace(".", "\\.");
			const ruleMatch = allCss.match(new RegExp(`${escaped}[^{]*\\{([^}]*)\\}`, "i"));
			assert.ok(ruleMatch, `Expected built CSS rule for ${cls}`);
			const body = ruleMatch[1];
			assert.match(body, /min-width\s*:\s*0/i, `${cls}: must allow shrinking below intrinsic width (375px safe)`);
			assert.match(body, /overflow-wrap\s*:\s*(?:break-word|anywhere)/i, `${cls}: must wrap long tokens at 375px`);
			assert.doesNotMatch(body, /white-space\s*:\s*nowrap/i, `${cls}: must not prevent wrapping at 375px`);
		}
		for (const gridCls of [
			".correction-notice",
			".correction-list",
			".correction-trend-notice",
			".correction-trend-list",
		]) {
			const escaped = gridCls.replace(".", "\\.");
			const ruleMatch = allCss.match(new RegExp(`${escaped}[^{]*\\{([^}]*)\\}`, "i"));
			assert.ok(ruleMatch, `Expected built CSS rule for ${gridCls}`);
			assert.match(
				ruleMatch[1],
				/grid-template-columns\s*:\s*minmax\(\s*0\s*,\s*1fr\s*\)/i,
				`${gridCls}: CSS grid container must constrain its track with minmax(0, 1fr) so long German words cannot widen past 375px`,
			);
		}

		// 9b. Live 375 px horizontal overflow measurement in headless Chromium when available (Review 2 L2).
		const chromeBin = findHeadlessChrome();
		if (chromeBin) {
			const overflowRoutes = [
				"/",
				"/en/",
				"/2026/",
				"/en/2026/",
				"/2026/einheit/produktbudget-11101/",
				"/en/2026/unit/produktbudget-11101/",
				"/2026/einheit/produktbudget-11201/",
				"/en/2026/unit/produktbudget-11201/",
				"/2026/aufgabe/unit-produktbudget-11201/",
				"/en/2026/task/unit-produktbudget-11201/",
				"/2026/aufgabe/group-1-1/",
				"/verlauf/aufgabe/group-1-1/",
				"/daten/",
				"/en/data/",
			];
			const measurements = await measureOverflowAt375(chromeBin, distDir, overflowRoutes);
			for (const m of measurements) {
				assert.ok(
					m.sw <= m.vw,
					`${m.route}: horizontal overflow at 375 px (scrollWidth=${m.sw} > clientWidth=${m.vw})`,
				);
				assert.ok(
					m.corrRight <= m.vw,
					`${m.route}: correction element (${m.worst}) overflows viewport at 375 px (right=${m.corrRight} > vw=${m.vw})`,
				);
			}
		}

		// 11. Concept doc updated.
		const ideaDoc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
		assert.doesNotMatch(
			ideaDoc,
			/Still the plan:[^\n]*2020/,
			"docs/ideas/haushalt-portal.md must not list plan 2020 as still planned",
		);
		assert.match(ideaDoc, /Document\.corrections/, "docs/ideas/haushalt-portal.md must document Document.corrections");
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});

test("Requirement 2 (built synthetic): unit page that lost its own result table to a refile shows one quiet line saying where figures went", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-refile-moved-"));
	const apiDir = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiRoot, apiDir, { recursive: true });
		// Remove unit 11101's result table (leaving only its financial table) so it is a page of its own that lost result figures.
		const unitPath = path.join(apiDir, "v1/budget/999990000000/plans/2026/units/produktbudget-11101.json");
		const unitData = JSON.parse(await readFile(unitPath, "utf8"));
		unitData.tables = unitData.tables.filter((tbl) => tbl.statement !== "result");
		await writeFile(unitPath, JSON.stringify(unitData, null, 2), "utf8");

		await enrichApiDir(apiDir);
		runAstroBuild(apiDir, distDir);

		for (const [locale, route, targetHref] of [
			["de", "/2026/einheit/produktbudget-11101/", "/2026/einheit/produktbudget-11201/"],
			["en", "/en/2026/unit/produktbudget-11101/", "/en/2026/unit/produktbudget-11201/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const moved = html.match(/<div\b[^>]*data-refile-moved[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.ok(moved.length > 0, `${route}: unit that lost its result table must show moved-away line`);
			assert.ok(moved.includes("#page=42"), `${route}: moved-away line must link #page=42`);
			assert.ok(
				moved.includes(`href="${targetHref}"`),
				`${route}: moved-away line must link to target unit ${targetHref}`,
			);
			assert.ok(moved.includes("Bürgerbüro und Wahlen"), `${route}: moved-away line must name target unit`);
			if (locale === "en") {
				assert.match(moved, /lang="de"/, `${route}: German target unit name must carry lang="de"`);
			}
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Requirement 6 (built older answers): release without Document.corrections builds cleanly and renders unchanged", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-corrections-legacy-"));

	try {
		runAstroBuild(accountsApiRoot, distDir);
		for (const route of [
			"/",
			"/en/",
			"/daten/",
			"/en/data/",
			"/2026/",
			"/2026/einheit/produktbudget-11101/",
			"/verlauf/aufgabe/group-1-1/",
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.doesNotMatch(html, /data-correction-notice/, `${route}: legacy release must render no correction notice`);
			assert.doesNotMatch(
				html,
				/data-correction-summary/,
				`${route}: legacy release must render no correction summary`,
			);
			assert.doesNotMatch(html, /data-trend-corrections/, `${route}: legacy release must render no trend corrections`);
			assert.doesNotMatch(html, /data-corrected-mark/, `${route}: legacy release must render no correction marks`);
			assert.doesNotMatch(html, /data-corrected="true"/, `${route}: legacy release must not flag corrected rows`);
		}
		// Legacy data page omits the corrections count row while keeping normal document metadata intact.
		const legacyDataDe = await readFile(routeToDistFile(distDir, "/daten/"), "utf8");
		assert.match(legacyDataDe, /Zurückgehaltene Tabellen/, "/daten/: legacy document metadata must stay intact");
		assert.doesNotMatch(
			legacyDataDe,
			new RegExp(`<dt[^>]*>${de.corrections.docCorrectionsCount}</dt>`),
			"/daten/: legacy documents without corrections field must omit the corrections count",
		);
		const legacyHomeDe = await readFile(routeToDistFile(distDir, "/"), "utf8");
		assert.match(legacyHomeDe, /data-years-chart/, "/: legacy overview year chart must render intact");
		const legacyUnitDe = await readFile(routeToDistFile(distDir, "/2026/einheit/produktbudget-11101/"), "utf8");
		assert.match(legacyUnitDe, /id="table-result-1"/, "legacy unit page must render its budget table intact");
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});

test("Requirement 2 / L3 (built synthetic): accounts root scopes unit-level accounts amend to one summary line, not a full notice", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-accounts-amend-"));
	const apiDir = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");

	try {
		await cp(accountsApiRoot, apiDir, { recursive: true });
		const accountsPath = path.join(apiDir, "v1/budget/999990000000/accounts/2024.json");
		const accountsData = JSON.parse(await readFile(accountsPath, "utf8"));
		accountsData.document.corrections = [
			{
				kind: "amend",
				unit: {
					slug: "produktbudget-11101",
					level: "Produktbudget",
					key: "11101",
					name: "Gremien und Verwaltung",
					is_whole_budget: false,
				},
				statement: "result",
				part: 1,
				page: 8,
				printed_unit: null,
				row: 11,
				item: null,
				label: "Personalaufwendungen",
				column: 3,
				column_kind: "result",
				fiscal_year: 2024,
				printed_eur: 10000,
				corrected_eur: 12000,
				note: "Druckfehler im Jahresabschluss 2024.",
			},
		];
		await writeFile(accountsPath, JSON.stringify(accountsData, null, 2), "utf8");

		await enrichApiDir(apiDir);
		runAstroBuild(apiDir, distDir);

		for (const route of ["/2024/", "/en/2024/"]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.doesNotMatch(
				html,
				/data-correction-notice/,
				`${route}: accounts root must never render a full notice list for a unit-level amend`,
			);
			const summary = html.match(/<p\b[^>]*data-correction-summary[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			assert.ok(summary.length > 0, `${route}: accounts root must render a quiet summary line for unit-level amend`);
			assert.ok(summary.includes("Gremien und Verwaltung"), `${route}: summary line must link the corrected unit`);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("hh-web-polish Req 1 (unit & built): comparison columns, annual accounts corrections, and per-figure start-page card marks", async () => {
	// 1. Unit check via backend getComparisons: per-total booleans narrow marks to the figure(s) a row actually changes.
	const baseAmend = {
		kind: "amend",
		unit: { slug: "produktbudget-11101", level: "Produktbudget", key: "11101", name: "Test", is_whole_budget: false },
		statement: "result",
		part: 1,
		page: 10,
		printed_unit: null,
		row: 11,
		item: null,
		label: "Personalaufwendungen",
		column: 3,
		fiscal_year: 2026,
		column_kind: "plan",
		printed_eur: 100,
		corrected_eur: 200,
		note: "Test",
	};
	const evalRootFlags = (corr) => {
		const doc = { ...sampleDoc2020, plan_year: 2026, corrections: [corr] };
		const totals = { fiscal_year: 2026, role: "plan", income: 1000, expenses: 1000, result: 0 };
		const fy = {
			fiscal_year: 2026,
			status: "plan",
			best: { plan_year: 2026, role: "plan", totals },
			planned: { plan_year: 2026, role: "plan", totals },
			accounts: null,
		};
		const comp = buildSyntheticComparisons({
			fiscalYear: 2026,
			budget: { plans: [{ plan_year: 2026, document: doc, totals: [totals] }], years: [fy] },
			plansByYear: {
				2026: {
					plan_year: 2026,
					document: doc,
					columns: [{ column: 3, kind: "plan", role: "plan", fiscal_year: 2026 }],
					lenses: ["task"],
				},
			},
			taskTreesByPlanYear: {
				2026: {
					lens: "task",
					nodes: [
						{ id: "root", parent: null, kind: "root", label: "Root", code: null, unit: null, figures: [totals] },
						{
							id: "unit-produktbudget-11101",
							parent: "root",
							kind: "unit",
							label: "Test",
							code: "1.1.1",
							unit: corr.unit,
							figures: [totals],
						},
					],
				},
			},
		});
		return comp.default.lenses.task.nodes.find((n) => n.id === "root");
	};
	const r4 = evalRootFlags(enrichCorrection({ ...baseAmend, row: 4 }));
	assert.equal(r4.current_income_corrected, true);
	assert.equal(r4.current_expenses_corrected, false);
	assert.equal(r4.current_result_corrected, true);

	const r11 = evalRootFlags(enrichCorrection({ ...baseAmend, row: 11 }));
	assert.equal(r11.current_income_corrected, false);
	assert.equal(r11.current_expenses_corrected, true);
	assert.equal(r11.current_result_corrected, true);

	const r24 = evalRootFlags(enrichCorrection({ ...baseAmend, row: 24 }));
	assert.equal(r24.current_income_corrected, false);
	assert.equal(r24.current_expenses_corrected, false);
	assert.equal(r24.current_result_corrected, true);

	const r17 = evalRootFlags(enrichCorrection({ ...baseAmend, row: 17 }, true));
	assert.equal(r17.current_expenses_corrected, true);
	const r18 = evalRootFlags(enrichCorrection({ ...baseAmend, row: 18 }, true));
	assert.equal(r18.current_expenses_corrected, false);
	assert.equal(r18.current_result_corrected, true);

	const refileRoot = evalRootFlags({ ...baseAmend, kind: "refile", row: null });
	assert.equal(refileRoot.current_income_corrected, true);
	assert.equal(refileRoot.current_expenses_corrected, true);
	assert.equal(refileRoot.current_result_corrected, true);

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-polish-req1-"));
	const distFixture = path.join(tmpBase, "dist-fixture");
	const apiScoped = path.join(tmpBase, "api-scoped");
	const distScoped = path.join(tmpBase, "dist-scoped");

	try {
		// 2. Built corrections fixture: on /2024/plan/ (read from plan 2025, which has no corrections),
		//    other-basis (2024 actual) comes from plan 2026 whose refile moves 11101 -> 11201 (both inside group-1-1).
		//    Requirement 2: the refile cancels inside group-1-1, area-1 and root, so those ancestors are NOT flagged,
		//    while the two unit rows (11101 and 11201) on group-1-1's compare table ARE flagged.
		runAstroBuild(fixtureApiRoot, distFixture);
		for (const [rootRoute, area1Route] of [
			["/2024/plan/", "/2024/plan/aufgabe/area-1/"],
			["/en/2024/plan/", "/en/2024/plan/task/area-1/"],
		]) {
			const html = await readFile(routeToDistFile(distFixture, rootRoute), "utf8");
			const rowArea1 = html.match(/<tr\b[^>]*data-compare-row="area-1"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			const rowArea2 = html.match(/<tr\b[^>]*data-compare-row="area-2"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			assert.ok(rowArea1.length > 0 && rowArea2.length > 0, `${rootRoute}: expected area-1 and area-2 compare rows`);
			const area1Other = rowArea1.match(/<td\b[^>]*data-compare-cell="other-basis"[^>]*>/i)?.[0] ?? "";
			const area2Other = rowArea2.match(/<td\b[^>]*data-compare-cell="other-basis"[^>]*>/i)?.[0] ?? "";
			assert.doesNotMatch(html, /data-corrected-mark/, `${rootRoute}: must never render '*' marks at numbers`);
			assert.doesNotMatch(
				area1Other,
				/data-corrected="true"/,
				`${rootRoute}: area-1 holds both refiled units and must not carry data-corrected="true"`,
			);
			assert.doesNotMatch(
				area2Other,
				/data-corrected="true"/,
				`${rootRoute}: uncorrected neighbour area-2 other-basis must not carry data-corrected`,
			);

			const area1Html = await readFile(routeToDistFile(distFixture, area1Route), "utf8");
			assert.doesNotMatch(area1Html, /data-corrected-mark/, `${area1Route}: must never render '*' marks`);
			const rowG11 = area1Html.match(/<tr\b[^>]*data-compare-row="group-1-1"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			const rowG12 = area1Html.match(/<tr\b[^>]*data-compare-row="group-1-2"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			const g11Other = rowG11.match(/<td\b[^>]*data-compare-cell="other-basis"[^>]*>/i)?.[0] ?? "";
			const g12Other = rowG12.match(/<td\b[^>]*data-compare-cell="other-basis"[^>]*>/i)?.[0] ?? "";
			assert.doesNotMatch(
				g11Other,
				/data-corrected="true"/,
				`${area1Route}: group-1-1 holds both refiled units and must not be flagged`,
			);
			assert.doesNotMatch(
				g12Other,
				/data-corrected="true"/,
				`${area1Route}: uncorrected neighbour group-1-2 other-basis must not be flagged`,
			);
		}

		// 3. Synthetic accounts fixture:
		//    - Plan 2026 has ONLY a row-24 amend (result only -> marks result on plan card, NOT income/expenses).
		//    - Annual accounts 2025 has a row-11 amend (expenses + result -> marks expenses/result/diff on actual card,
		//      NOT income; marks 2025 in overview chart, /verlauf/aufgabe/, and /2026/ LeadCompare prev-year).
		await cp(accountsApiRoot, apiScoped, { recursive: true });
		const budgetPath = path.join(apiScoped, "v1/budget/999990000000.json");
		const plan2026Path = path.join(apiScoped, "v1/budget/999990000000/plans/2026.json");
		const accounts2025Path = path.join(apiScoped, "v1/budget/999990000000/accounts/2025.json");
		const resultOnlyAmend = {
			kind: "amend",
			unit: {
				slug: "produktbudget-11101",
				level: "Produktbudget",
				key: "11101",
				name: "Gremien und Verwaltung",
				is_whole_budget: false,
			},
			statement: "result",
			part: 1,
			page: 38,
			printed_unit: null,
			row: 24,
			item: null,
			label: "Erträge aus internen Leistungsbeziehungen",
			column: 3,
			fiscal_year: 2026,
			column_kind: "plan",
			printed_eur: -300,
			corrected_eur: 0,
			note: "Druckfehler in Zeile 24.",
		};
		const expensesAccountsAmend = {
			kind: "amend",
			unit: {
				slug: "gesamthaushalt",
				level: "Gesamthaushalt",
				key: null,
				name: "Gesamthaushalt",
				is_whole_budget: true,
			},
			statement: "result",
			part: 1,
			page: 6,
			printed_unit: null,
			row: 11,
			item: null,
			label: "Personalaufwendungen",
			column: 3,
			fiscal_year: 2025,
			column_kind: "result",
			printed_eur: 5_000_000,
			corrected_eur: 5_100_000,
			note: "Druckfehler im Jahresabschluss 2025.",
		};
		const budgetData = JSON.parse(await readFile(budgetPath, "utf8"));
		const plan2026Summary = budgetData.plans.find((p) => p.plan_year === 2026);
		plan2026Summary.document.corrections = [resultOnlyAmend];
		await writeFile(budgetPath, JSON.stringify(budgetData, null, 2), "utf8");

		const plan2026Data = JSON.parse(await readFile(plan2026Path, "utf8"));
		plan2026Data.document.corrections = [resultOnlyAmend];
		await writeFile(plan2026Path, JSON.stringify(plan2026Data, null, 2), "utf8");

		const accounts2025Data = JSON.parse(await readFile(accounts2025Path, "utf8"));
		accounts2025Data.document.corrections = [expensesAccountsAmend];
		await writeFile(accounts2025Path, JSON.stringify(accounts2025Data, null, 2), "utf8");

		await enrichApiDir(apiScoped);
		runAstroBuild(apiScoped, distScoped);

		for (const [homeRoute, plan2025Route, trendRoute] of [
			["/", "/2025/plan/", "/verlauf/aufgabe/"],
			["/en/", "/en/2025/plan/", "/en/trend/task/"],
		]) {
			const homeHtml = await readFile(routeToDistFile(distScoped, homeRoute), "utf8");
			assert.doesNotMatch(homeHtml, /data-corrected-mark/, `${homeRoute}: must never render '*' marks at numbers`);
			const planCard =
				homeHtml.match(/<article\b[^>]*data-overview-card="plan"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
			const planInc = planCard.match(/<div\b[^>]*data-card-item="income"[^>]*>/i)?.[0] ?? "";
			const planExp = planCard.match(/<div\b[^>]*data-card-item="expenses"[^>]*>/i)?.[0] ?? "";
			const planRes = planCard.match(/<div\b[^>]*data-card-item="result"[^>]*>/i)?.[0] ?? "";
			assert.doesNotMatch(
				planInc,
				/data-corrected="true"/,
				`${homeRoute}: plan income must not be flagged for row-24 amend`,
			);
			assert.doesNotMatch(
				planExp,
				/data-corrected="true"/,
				`${homeRoute}: plan expenses must not be flagged for row-24 amend`,
			);
			assert.match(planRes, /data-corrected="true"/, `${homeRoute}: plan result must be flagged for row-24 amend`);
			assert.match(
				homeHtml,
				/<div\b[^>]*data-correction-scope="overview-cards"[^>]*>[\s\S]*?<\/div>\s*(?:<!--[\s\S]*?-->\s*)*<div\b[^>]*class="overview-cards/i,
				`${homeRoute}: overview cards must show notice directly above cards`,
			);

			const actualCard =
				homeHtml.match(/<article\b[^>]*data-overview-card="actual"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
			const actInc = actualCard.match(/<div\b[^>]*data-card-item="income"[^>]*>/i)?.[0] ?? "";
			const actExp = actualCard.match(/<div\b[^>]*data-card-item="expenses"[^>]*>/i)?.[0] ?? "";
			const actRes = actualCard.match(/<div\b[^>]*data-card-item="result"[^>]*>/i)?.[0] ?? "";
			const actDiff = actualCard.match(/<p\b[^>]*data-card-diff[^>]*>/i)?.[0] ?? "";
			assert.doesNotMatch(
				actInc,
				/data-corrected="true"/,
				`${homeRoute}: actual income must not be flagged for row-11 amend`,
			);
			assert.match(
				actExp,
				/data-corrected="true"/,
				`${homeRoute}: actual expenses (from annual accounts) must be flagged`,
			);
			assert.match(
				actRes,
				/data-corrected="true"/,
				`${homeRoute}: actual result (from annual accounts) must be flagged`,
			);
			assert.match(
				actDiff,
				/data-corrected="true"/,
				`${homeRoute}: actual diff must be flagged when actual expenses amended`,
			);

			// Overview chart slot 2025 carries data-corrected="true" and notice sits directly above the chart.
			const figHtml = homeHtml.match(/<figure\b[^>]*data-years-chart[^>]*>([\s\S]*?)<\/figure>/i)?.[1] ?? "";
			assert.match(figHtml, /data-year-slot="2025"[^>]*data-corrected="true"/, `${homeRoute}: 2025 chart slot flagged`);
			assert.doesNotMatch(
				figHtml,
				/data-year-slot="2024"[^>]*data-corrected="true"/,
				`${homeRoute}: 2024 slot unflagged`,
			);
			assert.match(
				homeHtml,
				/<div\b[^>]*data-correction-scope="overview-years"[^>]*>[\s\S]*?<\/div>\s*(?:<!--[\s\S]*?-->\s*)*(?:<div\b[^>]*data-overview-unit-view="total"|<figure\b[^>]*data-years-chart)/i,
				`${homeRoute}: overview chart must carry correction notice directly above it`,
			);

			// /2025/plan/ LeadCompare shows notice directly above lead-compare (2025 actual from corrected annual accounts).
			const y25Html = await readFile(routeToDistFile(distScoped, plan2025Route), "utf8");
			assert.doesNotMatch(y25Html, /data-corrected-mark/, `${plan2025Route}: must never render '*' marks`);
			assert.match(
				y25Html,
				/<div\b[^>]*data-correction-scope="lead-compare"[^>]*>[\s\S]*?<\/div>\s*(?:<!--[\s\S]*?-->\s*)*<dl\b[^>]*data-lead-compare/i,
				`${plan2025Route}: LeadCompare (from corrected 2025 accounts) must show notice directly above list`,
			);

			// /verlauf/aufgabe/ row 2025 carries data-corrected="true" and notice directly above trend table.
			const trendHtml = await readFile(routeToDistFile(distScoped, trendRoute), "utf8");
			assert.doesNotMatch(trendHtml, /data-corrected-mark/, `${trendRoute}: must never render '*' marks`);
			const tRow2025 = trendHtml.match(/<tr\b[^>]*data-trend-year="2025"[^>]*>/i)?.[0] ?? "";
			const tRow2024 = trendHtml.match(/<tr\b[^>]*data-trend-year="2024"[^>]*>/i)?.[0] ?? "";
			assert.match(
				tRow2025,
				/data-corrected="true"/,
				`${trendRoute}: 2025 row from corrected accounts must be flagged`,
			);
			assert.doesNotMatch(tRow2024, /data-corrected="true"/, `${trendRoute}: 2024 uncorrected row must not be flagged`);
			const trendNotice = trendHtml.match(/<div\b[^>]*data-trend-corrections[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.ok(trendNotice.includes("2025"), `${trendRoute}: trend notice must name 2025`);
			assert.match(trendNotice, /data-correction-data-link/, `${trendRoute}: trend notice must link to /daten/`);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("review_1 L3: backend correction total scoping reads API block metadata instead of row numbers or feeds constants", async () => {
	const baseCorr = {
		kind: "amend",
		unit: { slug: "produktbudget-11101", level: "Produktbudget", key: "11101", name: "Test", is_whole_budget: false },
		statement: "result",
		part: 1,
		page: 10,
		printed_unit: null,
		item: null,
		label: "Testzeile",
		column: 2,
		fiscal_year: 2026,
		column_kind: "plan",
		printed_eur: 100,
		corrected_eur: 200,
		note: "Test",
		total: false,
	};
	const evalRootFlags = (corr) => {
		const doc = { ...sampleDoc2020, plan_year: 2026, corrections: [corr] };
		const totals = { fiscal_year: 2026, role: "plan", income: 1000, expenses: 1000, result: 0 };
		const fy = {
			fiscal_year: 2026,
			status: "plan",
			best: { plan_year: 2026, role: "plan", totals },
			planned: { plan_year: 2026, role: "plan", totals },
			accounts: null,
		};
		const comp = buildSyntheticComparisons({
			fiscalYear: 2026,
			budget: { plans: [{ plan_year: 2026, document: doc, totals: [totals] }], years: [fy] },
			plansByYear: {
				2026: {
					plan_year: 2026,
					document: doc,
					columns: [{ column: 2, kind: "plan", role: "plan", fiscal_year: 2026 }],
					lenses: ["task"],
				},
			},
			taskTreesByPlanYear: {
				2026: {
					lens: "task",
					nodes: [
						{ id: "root", parent: null, kind: "root", label: "Root", code: null, unit: null, figures: [totals] },
						{
							id: "unit-produktbudget-11101",
							parent: "root",
							kind: "unit",
							label: "Test",
							code: "1.1.1",
							unit: corr.unit,
							figures: [totals],
						},
					],
				},
			},
		});
		return comp.default.lenses.task.nodes.find((n) => n.id === "root");
	};
	// Form variant where row 12 has block ordinary_income and row 9 has block ordinary_expenses:
	const row12Inc = evalRootFlags({ ...baseCorr, row: 12, block: "ordinary_income" });
	assert.equal(row12Inc.current_income_corrected, true, "L3: row 12 with block=ordinary_income must affect income");
	assert.equal(
		row12Inc.current_expenses_corrected,
		false,
		"L3: row 12 with block=ordinary_income must NOT affect expenses",
	);
	const row9Exp = evalRootFlags({ ...baseCorr, row: 9, block: "ordinary_expenses" });
	assert.equal(row9Exp.current_expenses_corrected, true, "L3: row 9 with block=ordinary_expenses must affect expenses");
	assert.equal(
		row9Exp.current_income_corrected,
		false,
		"L3: row 9 with block=ordinary_expenses must NOT affect income",
	);

	// Verify corrections.ts holds no FEEDS_* constants or duplicated client-side correctionAffectsTotal.
	const src = await readFile(path.join(pkgRoot, "src/lib/corrections.ts"), "utf8");
	assert.doesNotMatch(src, /FEEDS_ORDINARY_|ACCOUNTS_FEEDS_/, "L3: corrections.ts must not reference FEEDS_*");
	assert.doesNotMatch(
		src,
		/function\s+correctionAffectsTotal\b/,
		"L3: corrections.ts must not duplicate correctionAffectsTotal",
	);
});

test("hh-notes-en (unit & built): EN pages show note_en without lang=de and fall back to German note with lang=de when absent", async () => {
	// 1. Unit checks for formatCorrectionLine with note_en present, null, blank, and absent.
	const amendWithEn = {
		kind: "amend",
		unit: {
			slug: "produktgruppe-546",
			level: "Produktgruppe",
			key: "546",
			name: "Parkeinrichtungen",
			is_whole_budget: false,
		},
		statement: "result",
		part: 1,
		page: 235,
		printed_unit: null,
		row: 24,
		item: null,
		label: "Erträge aus internen Leistungsbeziehungen",
		column: 6,
		fiscal_year: 2020,
		column_kind: "plan",
		printed_eur: -300,
		corrected_eur: 0,
		note: "Das gedruckte Ergebnis bestätigt 0 EUR.",
		note_en: "The printed result confirms €0.",
	};
	const deWithEn = formatCorrectionLine(amendWithEn, sampleDoc2020, "de");
	assert.equal(deWithEn.note, "Das gedruckte Ergebnis bestätigt 0 EUR.");
	assert.equal(deWithEn.noteLang, undefined);

	const enWithEn = formatCorrectionLine(amendWithEn, sampleDoc2020, "en");
	assert.equal(enWithEn.note, "The printed result confirms €0.");
	assert.equal(enWithEn.noteLang, undefined, "English note_en must not carry lang='de'");
	assert.equal(enWithEn.quotedLang, "de", "German printed row label still carries lang='de'");

	const refileWithEn = {
		kind: "refile",
		unit: {
			slug: "1-12-produktgruppe-122",
			level: "Produktgruppe",
			key: "122",
			name: "Ordnungsangelegenheiten",
			is_whole_budget: false,
		},
		statement: "result",
		part: 1,
		page: 105,
		printed_unit: {
			level: "Produktgruppe",
			key: "111",
			code: "1.1.1",
			name: "Verwaltungssteuerung und -service",
		},
		row: null,
		item: null,
		label: null,
		column: null,
		fiscal_year: null,
		column_kind: null,
		printed_eur: null,
		corrected_eur: null,
		note: "Die Zahlen gehören zu 1.2.2 Ordnungsangelegenheiten.",
		note_en: "The figures belong to 1.2.2 Ordnungsangelegenheiten.",
	};
	const enRefileWithEn = formatCorrectionLine(refileWithEn, sampleDoc2022, "en");
	assert.equal(enRefileWithEn.note, "The figures belong to 1.2.2 Ordnungsangelegenheiten.");
	assert.equal(enRefileWithEn.noteLang, undefined);

	for (const missingNoteEn of [undefined, null, "   "]) {
		const fallback = formatCorrectionLine({ ...amendWithEn, note_en: missingNoteEn }, sampleDoc2020, "en");
		assert.equal(fallback.note, "Das gedruckte Ergebnis bestätigt 0 EUR.");
		assert.equal(
			fallback.noteLang,
			"de",
			"Missing/blank note_en on EN page must fall back to German note with lang='de'",
		);
	}

	// 2. Built-site check: clone fixture, add note_en to 3 of 4 corrections and leave the 4th without note_en.
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-corrections-note-en-"));
	const apiCopy = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");

	const enNotesByPage = new Map([
		[42, "On page 42, the plan erroneously prints heading 11101; the figures belong to 11201."],
		[38, "Row 24 erroneously prints -€300; the printed total only holds with €0."],
		[13, "The commitment column prints €500,000 instead of €50,000; investments confirm €50,000."],
		// Page 25 intentionally omits note_en to verify fallback with lang="de".
	]);

	try {
		await cp(fixtureApiRoot, apiCopy, { recursive: true });
		for (const rel of await collectFiles(apiCopy)) {
			if (!rel.endsWith(".json")) continue;
			const full = path.join(apiCopy, rel);
			const data = JSON.parse(await readFile(full, "utf8"));
			let touched = false;
			const patchDoc = (doc) => {
				if (!doc || !Array.isArray(doc.corrections)) return;
				for (const entry of doc.corrections) {
					const enText = enNotesByPage.get(entry.page);
					if (enText) {
						entry.note_en = enText;
						touched = true;
					}
				}
			};
			patchDoc(data.document);
			if (Array.isArray(data.documents)) {
				for (const doc of data.documents) patchDoc(doc);
			}
			if (Array.isArray(data.plans)) {
				for (const p of data.plans) patchDoc(p.document);
			}
			if (touched) {
				await writeFile(full, JSON.stringify(data, null, 2), "utf8");
			}
		}

		await enrichApiDir(apiCopy);
		runAstroBuild(apiCopy, distDir);

		// EN unit 11101: both notes carry note_en -> English text rendered WITHOUT lang="de" on .correction-note.
		const en11101 = await readFile(routeToDistFile(distDir, "/en/2026/unit/produktbudget-11101/"), "utf8");
		assert.ok(en11101.includes(enNotesByPage.get(38)), "/en/ unit 11101 must render note_en for result amend");
		assert.ok(en11101.includes(enNotesByPage.get(13)), "/en/ unit 11101 must render note_en for financial amend");
		assert.doesNotMatch(
			en11101,
			/<span\b[^>]*class="correction-note[^"]*"[^>]*lang="de"/,
			"/en/ unit 11101 must not tag English note_en with lang='de'",
		);

		// DE unit 11101: still renders German note without lang="de".
		const de11101 = await readFile(routeToDistFile(distDir, "/2026/einheit/produktbudget-11101/"), "utf8");
		assert.ok(de11101.includes("In Zeile 24 steht versehentlich -300 EUR"), "/de/ unit 11101 must keep German note");
		assert.ok(!de11101.includes(enNotesByPage.get(38)), "/de/ unit 11101 must not show English note_en");

		// EN unit 11201: page 42 has note_en (no lang="de"), page 25 omits note_en (German fallback WITH lang="de").
		const en11201 = await readFile(routeToDistFile(distDir, "/en/2026/unit/produktbudget-11201/"), "utf8");
		const en11201R1 = en11201.match(/<div\b[^>]*data-correction-scope="result-1"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
		const en11201R2 = en11201.match(/<div\b[^>]*data-correction-scope="result-2"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
		assert.ok(en11201R1.includes(enNotesByPage.get(42)), "/en/ unit 11201 result-1 must show refile note_en");
		assert.doesNotMatch(
			en11201R1,
			/<span\b[^>]*class="correction-note[^"]*"[^>]*lang="de"/,
			"/en/ unit 11201 result-1 English note_en must not have lang='de'",
		);
		assert.ok(
			en11201R2.includes("Im Druck fehlt der Betrag für Position 4311000"),
			"/en/ unit 11201 result-2 must fall back to German note when note_en is absent",
		);
		assert.match(
			en11201R2,
			/<span\b[^>]*class="correction-note[^"]*"[^>]*lang="de"/,
			"/en/ unit 11201 result-2 German fallback note must carry lang='de'",
		);

		// EN data page: shows all 3 note_en entries without lang="de" and 1 fallback with lang="de".
		const enData = await readFile(routeToDistFile(distDir, "/en/data/"), "utf8");
		const corrBlock =
			enData.match(/<div\b[^>]*data-correction-scope="data-document"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
		for (const enText of enNotesByPage.values()) {
			assert.ok(corrBlock.includes(enText), `/en/data/ must render note_en: ${enText}`);
		}
		const noteSpans = [...corrBlock.matchAll(/<span\b([^>]*)class="correction-note[^"]*"([^>]*)>([\s\S]*?)<\/span>/gi)];
		assert.equal(noteSpans.length, 4, "/en/data/ must render 4 correction-note spans");
		const withLangDe = noteSpans.filter((m) => /\blang="de"/i.test(`${m[1]} ${m[2]}`));
		assert.equal(withLangDe.length, 1, "/en/data/ must tag only the 1 German fallback note with lang='de'");
		assert.ok(
			withLangDe[0][3].includes("Im Druck fehlt der Betrag für Position 4311000"),
			"/en/data/ lang='de' span must be the entry missing note_en",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("hh-web-marks Req 1 (overall Gesamthaushalt fixture): notices stand directly above figures on /2024/plan/, /2024/plan/amt/, /2024/, /, /verlauf/aufgabe/ with printed/shown values and /daten/ link, zero '*' marks", async () => {
	// 1. Unit checks: overall-budget corrections carry `unit.is_whole_budget: true` and map to root in both lenses.
	const overallAmendIncome = {
		kind: "amend",
		unit: {
			slug: "gesamthaushalt",
			level: "Gesamthaushalt",
			key: null,
			name: "Gesamthaushalt",
			is_whole_budget: true,
		},
		statement: "result",
		part: 1,
		page: 85,
		printed_unit: null,
		row: 10,
		item: null,
		label: "Summe der ordentlichen Erträge",
		column: 6,
		fiscal_year: 2024,
		column_kind: "plan",
		printed_eur: 27_211_900,
		corrected_eur: 27_161_900,
		note: "Der gedruckte Gesamtergebnisplan (S. 85) enthält noch 50.000 EUR interne Gebäudemiete.",
		note_en: "The printed overall result plan (p. 85) still includes €50,000 of internal building rent.",
	};
	const overallAmendExpenses = {
		kind: "amend",
		unit: {
			slug: "gesamthaushalt",
			level: "Gesamthaushalt",
			key: null,
			name: "Gesamthaushalt",
			is_whole_budget: true,
		},
		statement: "result",
		part: 1,
		page: 85,
		printed_unit: null,
		row: 17,
		item: null,
		label: "Summe der ordentlichen Aufwendungen",
		column: 6,
		fiscal_year: 2024,
		column_kind: "plan",
		printed_eur: 30_201_800,
		corrected_eur: 30_151_800,
		note: "Folgekorrektur aus Zeile 13 (-50.000 EUR) im Gesamtergebnisplan (S. 85).",
		note_en: "Follow-up correction from row 13 (-€50,000) in the overall result plan (p. 85).",
	};
	assert.equal(overallAmendIncome.unit.is_whole_budget, true);
	const task2026Raw = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const overallDoc = {
		...sampleDoc2022,
		plan_year: 2024,
		title: "Haushaltsplan 2024",
		sha256: "24".repeat(32),
		corrections: [overallAmendIncome, overallAmendExpenses],
	};
	const overallTotals = { fiscal_year: 2024, role: "plan", income: 1000, expenses: 1000, result: 0 };
	const overallFy = {
		fiscal_year: 2024,
		status: "plan",
		best: { plan_year: 2024, role: "plan", totals: overallTotals },
		planned: { plan_year: 2024, role: "plan", totals: overallTotals },
		accounts: null,
	};
	const overallComp = buildSyntheticComparisons({
		fiscalYear: 2024,
		budget: { plans: [{ plan_year: 2024, document: overallDoc, totals: [overallTotals] }], years: [overallFy] },
		plansByYear: {
			2024: {
				plan_year: 2024,
				document: overallDoc,
				columns: [{ column: 2, kind: "plan", role: "plan", fiscal_year: 2024 }],
				lenses: ["task"],
			},
		},
		taskTreesByPlanYear: { 2024: task2026Raw },
	});
	assert.equal(
		overallComp.default.lenses.task.nodes.find((n) => n.id === "root")?.current_plan_all_result_corrections.length,
		2,
	);
	assert.equal(
		overallComp.default.lenses.task.nodes.find((n) => n.id === "area-1")?.current_plan_all_result_corrections.length,
		0,
		"overall Gesamthaushalt corrections must not leak onto individual areas",
	);

	// 2. Built-site fixture with a dedicated Plan 2024 carrying overall-level (`Gesamthaushalt`) p. 85 corrections
	//    while annual accounts 2024 provide 2024 actuals.
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-overall-2024-"));
	const apiDir = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");

	try {
		await cp(accountsApiRoot, apiDir, { recursive: true });
		const ars = "999990000000";
		const budgetRoot = path.join(apiDir, `v1/budget/${ars}`);
		const budgetPath = path.join(apiDir, `v1/budget/${ars}.json`);
		const docsPath = path.join(budgetRoot, "documents.json");
		const budget = JSON.parse(await readFile(budgetPath, "utf8"));
		const docs = JSON.parse(await readFile(docsPath, "utf8"));

		// Clone plan 2025 -> plan 2024 (shifted -1 year) and attach overall-level Gesamthaushalt corrections.
		const plan2025Summary = budget.plans.find((p) => p.plan_year === 2025);
		const plan2025Json = JSON.parse(await readFile(path.join(budgetRoot, "plans/2025.json"), "utf8"));
		await cp(path.join(budgetRoot, "plans/2025"), path.join(budgetRoot, "plans/2024"), { recursive: true });

		const doc2024 = {
			...plan2025Summary.document,
			plan_year: 2024,
			title: "Haushaltsplan 2024 der Stadt Musterstadt",
			sha256: "24".repeat(32),
			corrections: [overallAmendIncome, overallAmendExpenses],
		};
		const shiftRow = (r) => (r.fiscal_year !== null ? { ...r, fiscal_year: r.fiscal_year - 1 } : r);
		const plan2024Summary = {
			...structuredClone(plan2025Summary),
			plan_year: 2024,
			document: doc2024,
			totals: plan2025Summary.totals.map(shiftRow),
			...(plan2025Summary.financial ? { financial: plan2025Summary.financial.map(shiftRow) } : {}),
		};
		budget.plans.push(plan2024Summary);
		budget.plans.sort((a, b) => b.plan_year - a.plan_year);

		const plan2024Json = {
			...structuredClone(plan2025Json),
			plan_year: 2024,
			document: doc2024,
			columns: plan2025Json.columns.map(shiftRow),
			totals: plan2025Json.totals.map(shiftRow),
			...(plan2025Json.financial ? { financial: plan2025Json.financial.map(shiftRow) } : {}),
		};
		await writeFile(path.join(budgetRoot, "plans/2024.json"), JSON.stringify(plan2024Json, null, 2), "utf8");

		for (const lensName of ["task.json", "department.json"]) {
			const lp = path.join(budgetRoot, `plans/2024/lenses/${lensName}`);
			const lens = JSON.parse(await readFile(lp, "utf8"));
			lens.plan_year = 2024;
			for (const node of lens.nodes) {
				if (Array.isArray(node.figures)) {
					node.figures = node.figures.map(shiftRow);
				}
			}
			await writeFile(lp, JSON.stringify(lens, null, 2), "utf8");
		}
		const unitsDir = path.join(budgetRoot, "plans/2024/units");
		for (const uf of await readdir(unitsDir)) {
			if (!uf.endsWith(".json")) continue;
			const up = path.join(unitsDir, uf);
			const ud = JSON.parse(await readFile(up, "utf8"));
			ud.plan_year = 2024;
			ud.document = doc2024;
			for (const tbl of ud.tables ?? []) {
				tbl.columns = tbl.columns.map(shiftRow);
			}
			await writeFile(up, JSON.stringify(ud, null, 2), "utf8");
		}

		// Point fiscal year 2024's `planned` source to Plan 2024 (`role: "plan"`).
		const fy2024 = budget.years.find((y) => y.fiscal_year === 2024);
		assert.ok(fy2024, "accounts fixture must contain fiscal year 2024");
		const plan2024Totals = plan2024Summary.totals.find((t) => t.fiscal_year === 2024 && t.role === "plan");
		assert.ok(plan2024Totals, "plan 2024 must have a 2024 plan totals row");
		fy2024.planned = { plan_year: 2024, role: "plan", totals: plan2024Totals };

		docs.documents.push(doc2024);
		await writeFile(budgetPath, JSON.stringify(budget, null, 2), "utf8");
		await writeFile(docsPath, JSON.stringify(docs, null, 2), "utf8");

		await enrichApiDir(apiDir);
		runAstroBuild(apiDir, distDir);

		const docAnchor = `#doc-${"24".repeat(32)}`;

		for (const [
			locale,
			planRoute,
			deptPlanRoute,
			actualRoute,
			homeRoute,
			trendRoute,
			dataRoute,
			printedInc,
			shownInc,
			printedExp,
			shownExp,
		] of [
			[
				"de",
				"/2024/plan/",
				"/2024/plan/amt/",
				"/2024/",
				"/",
				"/verlauf/aufgabe/",
				"/daten/",
				`27.211.900${NBSP}€`,
				`27.161.900${NBSP}€`,
				`30.201.800${NBSP}€`,
				`30.151.800${NBSP}€`,
			],
			[
				"en",
				"/en/2024/plan/",
				"/en/2024/plan/department/",
				"/en/2024/",
				"/en/",
				"/en/trend/task/",
				"/en/data/",
				"€27,211,900",
				"€27,161,900",
				"€30,201,800",
				"€30,151,800",
			],
		]) {
			const expectedDataLink = `${dataRoute}${docAnchor}`;

			// 1) /2024/plan/ and /2024/plan/amt/: full CorrectionNotice directly above TotalsStrip.
			for (const route of [planRoute, deptPlanRoute]) {
				const html = await readFile(routeToDistFile(distDir, route), "utf8");
				assert.doesNotMatch(html, /data-corrected-mark/, `${route}: must never render '*' mark at numbers`);
				assert.match(
					html,
					/<div\b[^>]*data-correction-notice[^>]*>[\s\S]*?<\/div>\s*(?:<!--[\s\S]*?-->\s*)*<dl\b[^>]*class="fig-strip/i,
					`${route}: overall correction notice must stand immediately above TotalsStrip`,
				);
				const notice = html.match(/<div\b[^>]*data-correction-notice[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
				assert.ok(notice.includes("#page=85"), `${route}: notice must link #page=85`);
				assert.ok(
					notice.includes(printedInc) && notice.includes(shownInc),
					`${route}: notice must name printed & shown income`,
				);
				assert.ok(
					notice.includes(printedExp) && notice.includes(shownExp),
					`${route}: notice must name printed & shown expenses`,
				);
				assert.ok(
					notice.includes(`href="${expectedDataLink}"`),
					`${route}: notice must link to full note on ${expectedDataLink}`,
				);
			}

			// 2) /2024/ (actual from annual accounts, planned 2024 from corrected Plan 2024):
			//    notice directly above LeadCompare naming printed & shown values and linking /daten/.
			const actualHtml = await readFile(routeToDistFile(distDir, actualRoute), "utf8");
			assert.doesNotMatch(actualHtml, /data-corrected-mark/, `${actualRoute}: must never render '*' mark`);
			assert.match(
				actualHtml,
				/<div\b[^>]*data-correction-scope="lead-compare"[^>]*>[\s\S]*?<\/div>\s*(?:<!--[\s\S]*?-->\s*)*<dl\b[^>]*data-lead-compare/i,
				`${actualRoute}: notice must stand immediately above LeadCompare for planned 2024`,
			);
			const leadNotice =
				actualHtml.match(/<div\b[^>]*data-correction-scope="lead-compare"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.ok(
				leadNotice.includes(printedExp) && leadNotice.includes(shownExp),
				`${actualRoute}: LeadCompare notice must name printed & shown expenses`,
			);
			assert.ok(
				leadNotice.includes(`href="${expectedDataLink}"`),
				`${actualRoute}: LeadCompare notice must link ${expectedDataLink}`,
			);

			// 3) Start page (/ and /en/): notice directly above overview years chart naming 2024 printed & shown values + /daten/ link.
			const homeHtml = await readFile(routeToDistFile(distDir, homeRoute), "utf8");
			assert.doesNotMatch(homeHtml, /data-corrected-mark/, `${homeRoute}: must never render '*' mark`);
			assert.match(
				homeHtml,
				/<div\b[^>]*data-correction-scope="overview-years"[^>]*>[\s\S]*?<\/div>\s*(?:<!--[\s\S]*?-->\s*)*(?:<div\b[^>]*data-overview-unit-view="total"|<figure\b[^>]*data-years-chart)/i,
				`${homeRoute}: notice must stand immediately above overview chart`,
			);
			const overviewNotice =
				homeHtml.match(/<div\b[^>]*data-correction-scope="overview-years"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.ok(overviewNotice.includes("2024"), `${homeRoute}: overview chart notice must name 2024`);
			assert.ok(
				overviewNotice.includes(printedExp) && overviewNotice.includes(shownExp),
				`${homeRoute}: overview chart notice must name printed & shown expenses`,
			);
			assert.ok(
				overviewNotice.includes(`href="${expectedDataLink}"`),
				`${homeRoute}: overview chart notice must link ${expectedDataLink}`,
			);
			assert.match(
				homeHtml,
				/data-year-slot="2024"[^>]*data-corrected="true"/,
				`${homeRoute}: 2024 overview slot must carry data-corrected="true"`,
			);

			// 4) /verlauf/aufgabe/ (and /en/trend/task/): notice directly above trend table naming 2024 printed & shown values + /daten/ link.
			const trendHtml = await readFile(routeToDistFile(distDir, trendRoute), "utf8");
			assert.doesNotMatch(trendHtml, /data-corrected-mark/, `${trendRoute}: must never render '*' mark`);
			assert.match(
				trendHtml,
				/<div\b[^>]*data-trend-corrections[^>]*>[\s\S]*?<\/div>\s*(?:<!--[\s\S]*?-->\s*)*<section\b[^>]*class="years-table-wrap/i,
				`${trendRoute}: notice must stand immediately above trend table`,
			);
			const trendNotice = trendHtml.match(/<div\b[^>]*data-trend-corrections[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.ok(trendNotice.includes("2024"), `${trendRoute}: trend notice must name 2024`);
			assert.ok(
				trendNotice.includes(printedInc) && trendNotice.includes(shownInc),
				`${trendRoute}: trend notice must name printed & shown income`,
			);
			assert.ok(
				trendNotice.includes(printedExp) && trendNotice.includes(shownExp),
				`${trendRoute}: trend notice must name printed & shown expenses`,
			);
			assert.ok(
				trendNotice.includes(`href="${expectedDataLink}"`),
				`${trendRoute}: trend notice must link ${expectedDataLink}`,
			);
			const trendRow2024 = trendHtml.match(/<tr\b[^>]*data-trend-year="2024"[^>]*>/i)?.[0] ?? "";
			assert.match(
				trendRow2024,
				/data-corrected="true"/,
				`${trendRoute}: 2024 trend row must carry data-corrected="true"`,
			);

			// 5) /daten/ lists the full corrections under #doc-... without redundant self-link.
			const dataHtml = await readFile(routeToDistFile(distDir, dataRoute), "utf8");
			assert.ok(dataHtml.includes(`id="doc-${"24".repeat(32)}"`), `${dataRoute}: must expose anchor for plan 2024`);
			assert.ok(dataHtml.includes(printedInc) && dataHtml.includes(shownExp), `${dataRoute}: must show full notes`);
			if (locale === "en") {
				assert.ok(
					dataHtml.includes(
						"The printed overall result plan (p. 85) still includes €50,000 of internal building rent.",
					),
					`${dataRoute}: EN data page must render note_en for overall corrections`,
				);
			}
		}

		// 6) Live 375 px overflow check on the overall-correction pages.
		const chromeBin = findHeadlessChrome();
		if (chromeBin) {
			const measurements = await measureOverflowAt375(chromeBin, distDir, [
				"/",
				"/2024/plan/",
				"/2024/plan/amt/",
				"/2024/",
				"/verlauf/aufgabe/",
				"/en/2024/plan/",
			]);
			for (const m of measurements) {
				assert.ok(m.sw <= m.vw, `${m.route}: horizontal overflow at 375 px (sw=${m.sw} > vw=${m.vw})`);
				assert.ok(
					m.corrRight <= m.vw,
					`${m.route}: correction notice (${m.worst}) overflows 375 px (right=${m.corrRight} > vw=${m.vw})`,
				);
			}
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("whole-budget printed-vs-units notices: D6 missing loans, D7 result diff, rounding tolerance, and no false positives", () => {
	const makeDeptTree = ({ planYear, rootFigs, overallFigs, rootFin, overallFin }) =>
		indexLensTree({
			release: { label: "2026-12-22.1", released_at: "2026-12-22T00:00:00Z", licence: "CC-BY-4.0" },
			area: { ars: "999990000000", name: "Musterstadt", level: "municipality" },
			plan_year: planYear,
			lens: "department",
			nodes: [
				{
					id: "root",
					parent: null,
					kind: "root",
					label: "Musterstadt",
					code: null,
					unit: null,
					figures: rootFigs,
					financial: rootFin,
				},
				{
					id: "gesamthaushalt",
					parent: "root",
					kind: "unit",
					label: "Gesamthaushalt",
					code: null,
					unit: { slug: "gesamthaushalt", level: "Gesamthaushalt", key: null, name: "Gesamthaushalt", code: null },
					figures: overallFigs,
					financial: overallFin,
				},
				{
					id: "amt-1",
					parent: "gesamthaushalt",
					kind: "unit",
					label: "Amt 1",
					code: "1.1",
					unit: { slug: "amt-1", level: "Sachbereich", key: "1", name: "Amt 1", code: "1.1" },
					figures: rootFigs,
					financial: rootFin,
				},
			],
		});

	const doc2022 = {
		sha256: "22".repeat(32),
		plan_year: 2022,
		kind: "budget_plan",
		title: "Haushaltsplan 2022",
		official_url: "https://example.invalid/hp2022.pdf",
		pages: 300,
		fetched_at: "2026-12-16T00:00:00Z",
		held_back: 0,
	};

	// D6: partial plans print no borrowing/repayment, overall financial plan prints both.
	const dept2022 = makeDeptTree({
		planYear: 2022,
		rootFigs: [{ fiscal_year: 2022, role: "plan", income: 22_001_300, expenses: 25_426_700, result: -3_637_700 }],
		overallFigs: [{ fiscal_year: 2022, role: "plan", income: 22_001_300, expenses: 25_426_700, result: -3_637_700 }],
		rootFin: [
			{
				fiscal_year: 2022,
				role: "plan",
				operating_in: 20_000_000,
				operating_out: 22_000_000,
				operating: -2_000_000,
				investing_in: 2_058_900,
				investing_out: 6_060_100,
				investing: -4_001_200,
				balance: -6_001_200,
				borrowing: null,
				repayment: null,
			},
		],
		overallFin: [
			{
				fiscal_year: 2022,
				role: "plan",
				operating_in: 20_000_000,
				operating_out: 22_000_000,
				operating: -2_000_000,
				investing_in: 2_058_900,
				investing_out: 6_060_100,
				investing: -4_001_200,
				balance: -6_001_200,
				borrowing: 4_001_200,
				repayment: 1_528_900,
			},
		],
	});
	const computeResultDiffs = (deptIndex, doc, col) => {
		const fy = {
			fiscal_year: col.fiscalYear,
			status: col.role === "actual" ? "actual" : "plan",
			best: {
				plan_year: doc.plan_year,
				role: col.role,
				totals: deptIndex.root.figures.find((f) => f.fiscal_year === col.fiscalYear && f.role === col.role),
			},
			planned: {
				plan_year: doc.plan_year,
				role: col.role,
				totals: deptIndex.root.figures.find((f) => f.fiscal_year === col.fiscalYear && f.role === col.role),
			},
			accounts: null,
		};
		const comp = buildSyntheticComparisons({
			fiscalYear: col.fiscalYear,
			budget: { plans: [{ plan_year: doc.plan_year, document: doc, totals: deptIndex.root.figures }], years: [fy] },
			plansByYear: {
				[doc.plan_year]: {
					plan_year: doc.plan_year,
					document: doc,
					columns: [
						{ column: 1, kind: col.role === "actual" ? "result" : "plan", role: col.role, fiscal_year: col.fiscalYear },
					],
					lenses: ["task", "department"],
				},
			},
			taskTreesByPlanYear: {
				[doc.plan_year]: { lens: "task", nodes: [deptIndex.root] },
			},
			deptTreesByPlanYear: { [doc.plan_year]: deptIndex },
		});
		return comp.default.whole_budget_result_diffs;
	};
	const computeFinancialDiffs = (deptIndex, doc, col) => {
		const fy = {
			fiscal_year: col.fiscalYear,
			status: col.role === "actual" ? "actual" : "plan",
			best: { plan_year: doc.plan_year, role: col.role },
			planned: { plan_year: doc.plan_year, role: col.role },
			accounts: null,
		};
		const inv = buildSyntheticInvestments({
			fiscalYear: col.fiscalYear,
			fyEntry: fy,
			taskTreesByPlanYear: { [doc.plan_year]: { lens: "task", nodes: [deptIndex.root] } },
			deptTreesByPlanYear: { [doc.plan_year]: deptIndex },
		});
		return inv.default.whole_budget_financial_diffs;
	};

	const d6ResDiffs = computeResultDiffs(dept2022, doc2022, { fiscalYear: 2022, role: "plan" });
	assert.equal(
		formatWholeBudgetResultDiffNotice(d6ResDiffs, "expenses", doc2022, 2022, "de"),
		null,
		"Equal result plans must emit no notice",
	);
	const d6FinDiffs = computeFinancialDiffs(dept2022, doc2022, { fiscalYear: 2022, role: "plan" });
	const d6De = formatWholeBudgetFinancialDiffNotice(d6FinDiffs, doc2022, 2022, "de");
	assert.ok(d6De, "D6 missing loans must produce a German notice");
	assert.match(d6De.note, /4\.001\.200/);
	assert.match(d6De.note, /1\.528\.900/);
	const d6En = formatWholeBudgetFinancialDiffNotice(d6FinDiffs, doc2022, 2022, "en");
	assert.ok(d6En, "D6 missing loans must produce an English notice");
	assert.match(d6En.note, /€4,001,200/);
	assert.match(d6En.note, /€1,528,900/);

	// D7: 2019 actual column in plan 2021 differs by 42,234 EUR in expenses and 1,801 EUR in investing_in.
	const doc2021 = { ...doc2022, sha256: "21".repeat(32), plan_year: 2021, title: "Haushaltsplan 2021" };
	const dept2021 = makeDeptTree({
		planYear: 2021,
		rootFigs: [
			{ fiscal_year: 2019, role: "actual", income: 16_990_054, expenses: 17_324_201, result: -386_092 },
			{ fiscal_year: 2020, role: "actual", income: 16_924_504, expenses: 16_207_858, result: 599_456 },
		],
		overallFigs: [
			{ fiscal_year: 2019, role: "actual", income: 16_990_428, expenses: 17_366_435, result: -427_767 },
			{ fiscal_year: 2020, role: "actual", income: 16_924_503, expenses: 16_207_860, result: 599_454 },
		],
		rootFin: [
			{
				fiscal_year: 2019,
				role: "actual",
				operating_in: 15_823_724,
				operating_out: 14_796_851,
				operating: 1_026_871,
				investing_in: 898_939,
				investing_out: 2_233_476,
				investing: -1_334_535,
				balance: -307_664,
				borrowing: null,
				repayment: null,
			},
		],
		overallFin: [
			{
				fiscal_year: 2019,
				role: "actual",
				operating_in: 15_824_101,
				operating_out: 14_796_855,
				operating: 1_027_246,
				investing_in: 900_740,
				investing_out: 2_233_473,
				investing: -1_332_734,
				balance: -305_488,
				borrowing: null,
				repayment: null,
			},
		],
	});
	const d7ResDiffs = computeResultDiffs(dept2021, doc2021, { fiscalYear: 2019, role: "actual" });
	const d7De = formatWholeBudgetResultDiffNotice(d7ResDiffs, "expenses", doc2021, 2019, "de");
	assert.ok(d7De, "D7 result diff must produce a German notice");
	assert.match(d7De.note, /42\.234/);
	assert.match(d7De.note, /17\.324\.201/);
	assert.match(d7De.note, /17\.366\.435/);
	const d7En = formatWholeBudgetResultDiffNotice(d7ResDiffs, "expenses", doc2021, 2019, "en");
	assert.ok(d7En, "D7 result diff must produce an English notice");
	assert.match(d7En.note, /€42,234/);
	// L3: income and result measures produce dedicated notices in DE and EN.
	const d7IncomeDe = formatWholeBudgetResultDiffNotice(d7ResDiffs, "income", doc2021, 2019, "de");
	assert.ok(d7IncomeDe, "L3: income diff must produce a German notice");
	assert.match(d7IncomeDe.note, /Einnahmen/);
	assert.match(d7IncomeDe.note, /374/);
	assert.match(d7IncomeDe.note, /16\.990\.428/);
	const d7IncomeEn = formatWholeBudgetResultDiffNotice(d7ResDiffs, "income", doc2021, 2019, "en");
	assert.ok(d7IncomeEn, "L3: income diff must produce an English notice");
	assert.match(d7IncomeEn.note, /income/i);
	assert.match(d7IncomeEn.note, /€374/);
	const d7ResultDe = formatWholeBudgetResultDiffNotice(d7ResDiffs, "result", doc2021, 2019, "de");
	assert.ok(d7ResultDe, "L3: result diff must produce a German notice");
	assert.match(d7ResultDe.note, /Ergebnis/);
	assert.match(d7ResultDe.note, /41\.675/);
	const d7ResultEn = formatWholeBudgetResultDiffNotice(d7ResDiffs, "result", doc2021, 2019, "en");
	assert.ok(d7ResultEn, "L3: result diff must produce an English notice");
	assert.match(d7ResultEn.note, /net result/i);
	assert.match(d7ResultEn.note, /€41,675/);
	assert.equal(
		formatWholeBudgetResultDiffNotice(
			computeResultDiffs(dept2021, doc2021, { fiscalYear: 2020, role: "actual" }),
			"expenses",
			doc2021,
			2020,
			"de",
		),
		null,
		"2 EUR actual-result rounding must not trigger a notice",
	);
	const d7FinDe = formatWholeBudgetFinancialDiffNotice(
		computeFinancialDiffs(dept2021, doc2021, { fiscalYear: 2019, role: "actual" }),
		doc2021,
		2019,
		"de",
	);
	assert.ok(d7FinDe, "D7 financial diff (1,801 EUR) must produce a notice");
	assert.match(d7FinDe.note, /1\.801/);
	assert.doesNotMatch(d7FinDe.note, /2\.233\.476/, "3 EUR rounding on investing_out must not be listed");

	// Review 2 F3: real two-level chain (root -> gesamthaushalt [derived sum] -> gesamtbudget-0 [printed]).
	const twoLevel2021 = indexLensTree({
		release: { label: "2026-12-22.1", released_at: "2026-12-22T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt", level: "municipality" },
		plan_year: 2021,
		lens: "department",
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Musterstadt",
				code: null,
				unit: null,
				figures: [
					{ fiscal_year: 2019, role: "actual", income: 16_990_054, expenses: 17_324_201, result: -386_092 },
					{ fiscal_year: 2021, role: "plan", income: 22_000_000, expenses: 23_681_500, result: -1_681_500 },
				],
				financial: [
					{
						fiscal_year: 2019,
						role: "actual",
						operating_in: 15_823_724,
						operating_out: 14_796_851,
						operating: 1_026_871,
						investing_in: 898_939,
						investing_out: 2_233_476,
						investing: -1_334_535,
						balance: -307_664,
						borrowing: 2_000_000,
						repayment: 1_500_000,
					},
					{
						fiscal_year: 2021,
						role: "plan",
						operating_in: 20_000_000,
						operating_out: 21_000_000,
						operating: -1_000_000,
						investing_in: 294_400,
						investing_out: 9_188_150,
						investing: -8_893_750,
						balance: -9_893_750,
						borrowing: 8_893_750,
						repayment: 1_500_000,
					},
				],
			},
			{
				id: "gesamthaushalt",
				parent: "root",
				kind: "unit",
				label: "Gesamthaushalt",
				code: null,
				unit: { slug: "gesamthaushalt", level: "Gesamthaushalt", key: null, name: "Gesamthaushalt", code: null },
				figures: [
					{ fiscal_year: 2019, role: "actual", income: 16_990_428, expenses: 17_366_435, result: -427_767 },
					{ fiscal_year: 2021, role: "plan", income: 22_000_000, expenses: 23_681_500, result: -1_681_500 },
				],
				// Derived sum of leaves (equal to root) because no overall financial plan is released on gesamthaushalt.
				financial: [
					{
						fiscal_year: 2019,
						role: "actual",
						operating_in: 15_823_724,
						operating_out: 14_796_851,
						operating: 1_026_871,
						investing_in: 898_939,
						investing_out: 2_233_476,
						investing: -1_334_535,
						balance: -307_664,
						borrowing: 2_000_000,
						repayment: 1_500_000,
					},
					{
						fiscal_year: 2021,
						role: "plan",
						operating_in: 20_000_000,
						operating_out: 21_000_000,
						operating: -1_000_000,
						investing_in: 294_400,
						investing_out: 9_188_150,
						investing: -8_893_750,
						balance: -9_893_750,
						borrowing: 8_893_750,
						repayment: 1_500_000,
					},
				],
			},
			{
				id: "gesamtbudget-0",
				parent: "gesamthaushalt",
				kind: "unit",
				label: "Gesamtbudget",
				code: null,
				unit: { slug: "gesamtbudget-0", level: "Gesamtbudget", key: "0", name: "Gesamtbudget", code: null },
				figures: [
					{ fiscal_year: 2019, role: "actual", income: 16_990_428, expenses: 17_366_435, result: -427_767 },
					{ fiscal_year: 2021, role: "plan", income: 22_000_000, expenses: 23_681_500, result: -1_681_500 },
				],
				// Printed whole-budget financial plan sits here (borrowing/repayment omitted -> null).
				financial: [
					{
						fiscal_year: 2019,
						role: "actual",
						operating_in: 15_824_101,
						operating_out: 14_796_855,
						operating: 1_027_246,
						investing_in: 900_740,
						investing_out: 2_233_473,
						investing: -1_332_734,
						balance: -305_488,
						borrowing: null,
						repayment: null,
					},
					{
						fiscal_year: 2021,
						role: "plan",
						operating_in: 20_000_000,
						operating_out: 21_000_000,
						operating: -1_000_000,
						investing_in: 294_400,
						investing_out: 9_188_150,
						investing: -8_893_750,
						balance: -9_893_750,
						borrowing: null,
						repayment: null,
					},
				],
			},
			{
				id: "amt-1",
				parent: "gesamtbudget-0",
				kind: "unit",
				label: "Amt 1",
				code: "1.1",
				unit: { slug: "amt-1", level: "Sachbereich", key: "1", name: "Amt 1", code: "1.1" },
				figures: [],
				financial: [],
			},
			{
				id: "amt-2",
				parent: "gesamtbudget-0",
				kind: "unit",
				label: "Amt 2",
				code: "2.1",
				unit: { slug: "amt-2", level: "Sachbereich", key: "2", name: "Amt 2", code: "2.1" },
				figures: [],
				financial: [],
			},
		],
	});
	const twoLevelFinDe = formatWholeBudgetFinancialDiffNotice(
		computeFinancialDiffs(twoLevel2021, doc2021, { fiscalYear: 2019, role: "actual" }),
		doc2021,
		2019,
		"de",
	);
	assert.ok(twoLevelFinDe, "F3: two-level chain must find the 1,801 EUR financial diff on gesamtbudget-0");
	assert.match(twoLevelFinDe.note, /1\.801/);
	assert.equal(
		formatWholeBudgetFinancialDiffNotice(
			computeFinancialDiffs(twoLevel2021, doc2021, { fiscalYear: 2021, role: "plan" }),
			doc2021,
			2021,
			"de",
		),
		null,
		"F3: matching 2021 plan on two-level chain must emit no false positive",
	);
});

test("whole-budget printed-vs-units notices (built fixture): D6 appears on plan investments views only, D7 above breakdown", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-whole-diff-"));
	try {
		const apiDir = path.join(tmpBase, "api");
		const distDir = path.join(tmpBase, "dist");
		await cp(accountsApiRoot, apiDir, { recursive: true });

		// Inject a Gesamthaushalt wrapper into plan 2025's department lens:
		// - financial plan prints borrowing 4,001,200 and repayment 1,528,900 while root has null (D6);
		// - result plan 2025 plan column matches root (no spurious result notice on /2025/plan/).
		const dept2025Path = path.join(apiDir, "v1/budget/999990000000/plans/2025/lenses/department.json");
		const task2025Path = path.join(apiDir, "v1/budget/999990000000/plans/2025/lenses/task.json");
		const dept2025 = JSON.parse(await readFile(dept2025Path, "utf8"));
		const task2025 = JSON.parse(await readFile(task2025Path, "utf8"));
		const unitsFin2025 = [
			{
				fiscal_year: 2025,
				role: "plan",
				operating_in: 20_000_000,
				operating_out: 22_000_000,
				operating: -2_000_000,
				investing_in: 2_058_900,
				investing_out: 6_060_100,
				investing: -4_001_200,
				balance: -6_001_200,
				borrowing: null,
				repayment: null,
			},
		];
		const overallFin2025 = [
			{
				...unitsFin2025[0],
				borrowing: 4_001_200,
				repayment: 1_528_900,
			},
		];
		for (const tree of [dept2025, task2025]) {
			const root = tree.nodes.find((n) => n.id === "root");
			root.financial = structuredClone(unitsFin2025);
		}
		const rootDept2025 = dept2025.nodes.find((n) => n.id === "root");
		for (const node of dept2025.nodes) {
			if (node.parent === "root") node.parent = "gesamthaushalt";
		}
		dept2025.nodes.splice(1, 0, {
			id: "gesamthaushalt",
			parent: "root",
			kind: "unit",
			label: "Gesamthaushalt",
			code: null,
			unit: { slug: "gesamthaushalt", level: "Gesamthaushalt", key: null, name: "Gesamthaushalt", code: null },
			figures: structuredClone(rootDept2025.figures),
			financial: overallFin2025,
			kinds: structuredClone(rootDept2025.kinds ?? []),
			financial_kinds: structuredClone(rootDept2025.financial_kinds ?? []),
		});
		await writeFile(dept2025Path, JSON.stringify(dept2025, null, 2));
		await writeFile(task2025Path, JSON.stringify(task2025, null, 2));
		const sampleUnit2025 = JSON.parse(
			await readFile(path.join(apiDir, "v1/budget/999990000000/plans/2025/units/produktbudget-11101.json"), "utf8"),
		);
		await writeFile(
			path.join(apiDir, "v1/budget/999990000000/plans/2025/units/gesamthaushalt.json"),
			JSON.stringify(
				{
					...sampleUnit2025,
					unit: { slug: "gesamthaushalt", level: "Gesamthaushalt", key: null, name: "Gesamthaushalt", code: null },
					tables: [],
				},
				null,
				2,
			),
		);

		// Also inject a Gesamthaushalt wrapper into plan 2026's department lens with a 42,234 EUR
		// difference on its 2024 actual column (D7 pattern: breakdown uses plan 2026 actual col 2024).
		const dept2026Path = path.join(apiDir, "v1/budget/999990000000/plans/2026/lenses/department.json");
		const dept2026 = JSON.parse(await readFile(dept2026Path, "utf8"));
		const rootDept2026 = dept2026.nodes.find((n) => n.id === "root");
		const overallFigs2026 = structuredClone(rootDept2026.figures);
		for (const fig of overallFigs2026) {
			if (fig.fiscal_year === 2024 && fig.role === "actual" && fig.expenses !== null) {
				fig.expenses += 42_234;
			}
			if (fig.fiscal_year === 2026 && fig.role === "plan" && fig.income !== null) {
				fig.income += 15_000;
			}
		}
		for (const node of dept2026.nodes) {
			if (node.parent === "root") node.parent = "gesamthaushalt";
		}
		dept2026.nodes.splice(1, 0, {
			id: "gesamthaushalt",
			parent: "root",
			kind: "unit",
			label: "Gesamthaushalt",
			code: null,
			unit: { slug: "gesamthaushalt", level: "Gesamthaushalt", key: null, name: "Gesamthaushalt", code: null },
			figures: overallFigs2026,
			financial: structuredClone(rootDept2026.financial ?? []),
			kinds: structuredClone(rootDept2026.kinds ?? []),
			financial_kinds: structuredClone(rootDept2026.financial_kinds ?? []),
		});
		await writeFile(dept2026Path, JSON.stringify(dept2026, null, 2));
		const sampleUnit2026 = JSON.parse(
			await readFile(path.join(apiDir, "v1/budget/999990000000/plans/2026/units/produktbudget-11201.json"), "utf8"),
		);
		await writeFile(
			path.join(apiDir, "v1/budget/999990000000/plans/2026/units/gesamthaushalt.json"),
			JSON.stringify(
				{
					...sampleUnit2026,
					unit: { slug: "gesamthaushalt", level: "Gesamthaushalt", key: null, name: "Gesamthaushalt", code: null },
					tables: [],
				},
				null,
				2,
			),
		);

		await enrichApiDir(apiDir);
		await buildSiteToOutDir(apiDir, distDir, "whole-diff");

		// D6: /2025/plan/ and /2025/plan/investitionen/ (plus EN) show the missing loans notice without a dead /daten/ link (M2).
		for (const [route, scope, amt1, amt2] of [
			["/2025/plan/", "lens-investments", "4.001.200", "1.528.900"],
			["/2025/plan/investitionen/", "investments-summary", "4.001.200", "1.528.900"],
			["/en/2025/plan/", "lens-investments", "€4,001,200", "€1,528,900"],
			["/en/2025/plan/investments/", "investments-summary", "€4,001,200", "€1,528,900"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const match = html.match(
				new RegExp(
					`<div\\b[^>]*data-correction-notice[^>]*data-correction-scope="${scope}"[^>]*>([\\s\\S]*?)<\\/div>`,
					"i",
				),
			);
			assert.ok(match, `${route}: expected CorrectionNotice with scope=${scope}`);
			assert.ok(match[1].includes(amt1) && match[1].includes(amt2), `${route}: notice must name ${amt1} and ${amt2}`);
			assert.doesNotMatch(
				match[1],
				/data-correction-data-link/,
				`${route}: whole-budget-only notice must not link to a nonexistent note on /daten/ (M2)`,
			);
			if (scope === "investments-summary") {
				assert.doesNotMatch(
					html,
					/data-totals-strip/,
					`${route}: investments page must not render cards above the investments-summary notice (Review 2 F1)`,
				);
			}
		}

		// L3 + M2: /2026/einnahmen/ and /en/2026/income/ show the 15,000 EUR income diff notice without a dead /daten/ link.
		for (const [route, diffText] of [
			["/2026/einnahmen/", "15.000"],
			["/en/2026/income/", "€15,000"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const match = html.match(
				/<div\b[^>]*data-correction-notice[^>]*data-correction-scope="income-overall"[^>]*>([\s\S]*?)<\/div>/i,
			);
			assert.ok(match, `${route}: expected income-overall CorrectionNotice for income diff (L3)`);
			assert.ok(match[1].includes(diffText), `${route}: income notice must name ${diffText}`);
			assert.doesNotMatch(
				match[1],
				/data-correction-data-link/,
				`${route}: income whole-budget-only notice must not link to /daten/ (M2)`,
			);
		}

		// D6 must NOT appear on default /2025/ or /2025/investitionen/ (those show annual accounts financial).
		for (const route of ["/2025/", "/2025/investitionen/"]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.doesNotMatch(
				html,
				/data-correction-scope="(?:lens-investments|investments-summary)"/,
				`${route}: accounts financial view must not show plan missing-loans notice`,
			);
		}

		// D7 + M2: /2024/ (default actual view whose breakdown reads plan 2026 actual col 2024) shows 42.234 EUR notice without a dead /daten/ link.
		const html2024 = await readFile(routeToDistFile(distDir, "/2024/"), "utf8");
		const brkMatch = html2024.match(
			/<div\b[^>]*data-correction-notice[^>]*data-correction-scope="breakdown-overall"[^>]*>([\s\S]*?)<\/div>/i,
		);
		assert.ok(brkMatch, "/2024/: expected breakdown-overall CorrectionNotice for D7 result diff");
		assert.ok(brkMatch[1].includes("42.234"), "/2024/: notice must name the 42.234 EUR difference");
		assert.doesNotMatch(
			brkMatch[1],
			/data-correction-data-link/,
			"/2024/: breakdown whole-budget-only notice must not link to /daten/ (M2)",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("review_1 M3: portal build fails naming unit.is_whole_budget when frozen corrections omit the field", async () => {
	const legacyCorrection = {
		kind: "amend",
		unit: { slug: "gesamthaushalt", level: "Gesamthaushalt", key: null, name: "Gesamthaushalt" },
		statement: "result",
		part: 1,
		page: 85,
		printed_unit: null,
		row: 10,
		item: null,
		label: "Summe der ordentlichen Erträge",
		column: 6,
		fiscal_year: 2024,
		column_kind: "plan",
		printed_eur: 27_211_900,
		corrected_eur: 27_161_900,
		note: "Alte Antwort ohne is_whole_budget.",
	};
	assert.throws(
		() => validateDocumentCorrections([legacyCorrection], "legacy-test"),
		/is_whole_budget/,
		"validateDocumentCorrections must throw naming is_whole_budget instead of silently dropping notices",
	);

	// Build-level proof: astro build on answers whose corrections omit unit.is_whole_budget must exit non-zero.
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-m3-legacy-"));
	const apiDir = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");
	try {
		await cp(fixtureApiRoot, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

		// Strip unit.is_whole_budget from every correction across the copied API tree.
		const stripFlag = async (dir) => {
			for (const entry of await readdir(dir, { withFileTypes: true })) {
				const full = path.join(dir, entry.name);
				if (entry.isDirectory()) {
					await stripFlag(full);
				} else if (entry.name.endsWith(".json")) {
					const raw = await readFile(full, "utf8");
					if (!raw.includes('"corrections"')) continue;
					const data = JSON.parse(raw);
					const scrub = (obj) => {
						if (!obj || typeof obj !== "object") return;
						if (Array.isArray(obj)) {
							for (const item of obj) scrub(item);
							return;
						}
						if (Array.isArray(obj.corrections)) {
							for (const c of obj.corrections) {
								if (c?.unit && "is_whole_budget" in c.unit) {
									delete c.unit.is_whole_budget;
								}
							}
						}
						for (const val of Object.values(obj)) scrub(val);
					};
					scrub(data);
					await writeFile(full, JSON.stringify(data, null, 2), "utf8");
				}
			}
		};
		await stripFlag(apiDir);

		const res = spawnSync(path.join(pkgRoot, "node_modules/.bin/astro"), ["build", "--outDir", distDir], {
			cwd: pkgRoot,
			encoding: "utf8",
			env: {
				...process.env,
				ASTRO_TELEMETRY_DISABLED: "1",
				HAUSHALT_API_DIR: apiDir,
				HAUSHALT_INSTANCE_FILE: path.join(tmpBase, "instance.toml"),
			},
		});
		assert.notEqual(res.status, 0, "astro build must fail when frozen corrections lack unit.is_whole_budget");
		assert.match(
			`${res.stdout}\n${res.stderr}`,
			/is_whole_budget/,
			"failed build output must name the missing is_whole_budget field",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("hh-arch-caveats Req 7 (built synthetic): plan with intra-root refiles and non-leaf amends shows zero total-changing corrections over / and /2026/", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-caveats-req7-"));
	const apiDir = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiRoot, apiDir, { recursive: true });
		// Keep ONLY intra-root refiles (11101 -> 11201) + non-leaf amends (11201, which has children 11202 & 11203)
		// and remove leaf 11101's row-24 amend so the plan mirrors Plan 2022's structure over `/`.
		const filterCorrs = (corrs) =>
			Array.isArray(corrs)
				? corrs.filter(
						(c) => !(c.kind === "amend" && c.unit?.slug === "produktbudget-11101" && c.statement === "result"),
					)
				: corrs;
		for (const rel of await collectFiles(apiDir)) {
			if (!rel.endsWith(".json")) continue;
			const full = path.join(apiDir, rel);
			const data = JSON.parse(await readFile(full, "utf8"));
			let touched = false;
			if (data.document?.corrections) {
				data.document.corrections = filterCorrs(data.document.corrections);
				touched = true;
			}
			if (Array.isArray(data.documents)) {
				for (const d of data.documents) {
					if (d.corrections) {
						d.corrections = filterCorrs(d.corrections);
						touched = true;
					}
				}
			}
			if (Array.isArray(data.plans)) {
				for (const p of data.plans) {
					if (p.document?.corrections) {
						p.document.corrections = filterCorrs(p.document.corrections);
						touched = true;
					}
				}
			}
			if (touched) {
				await writeFile(full, JSON.stringify(data, null, 2), "utf8");
			}
		}

		await enrichApiDir(apiDir);
		const caveats = JSON.parse(await readFile(path.join(apiDir, "v1/budget/999990000000/caveats.json"), "utf8"));
		const plan2026Check = caveats.checks.find((c) => c.plan_year === 2026);
		assert.equal(plan2026Check?.root_result_affected_count, 0, "root must report 0 affected result measures");
		const rootCaveat = findCaveatNode(caveats, 2026, "task", "root");
		for (const col of rootCaveat?.columns ?? []) {
			assert.deepEqual(col.measures, [], "task root must report zero measure impacts");
			assert.deepEqual(col.direct_corrections, [], "task root must report zero direct corrections");
			assert.deepEqual(col.descendant_corrections, [], "task root must report zero descendant corrections");
		}

		runAstroBuild(apiDir, distDir);

		for (const route of ["/", "/en/", "/2026/", "/en/2026/"]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.doesNotMatch(html, /data-correction-summary/, `${route}: root must show no ancestor correction summary`);
			assert.doesNotMatch(html, /data-correction-notice/, `${route}: root must show no correction notice`);
		}
		// The refiled unit itself (11201) STILL shows its own notices!
		const u11201Html = await readFile(routeToDistFile(distDir, "/2026/einheit/produktbudget-11201/"), "utf8");
		assert.match(u11201Html, /data-correction-notice/, "refiled unit 11201 must still show its own correction notice");
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("hh-arch-caveats (built failure): missing caveats.json aborts build loudly naming release and freeze again", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-caveats-missing-"));
	const apiDir = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiRoot, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		await rm(path.join(apiDir, "v1/budget/999990000000/caveats.json"));

		const res = spawnSync(path.join(pkgRoot, "node_modules/.bin/astro"), ["build", "--outDir", distDir], {
			cwd: pkgRoot,
			encoding: "utf8",
			env: {
				...process.env,
				ASTRO_TELEMETRY_DISABLED: "1",
				HAUSHALT_API_DIR: apiDir,
				HAUSHALT_INSTANCE_FILE: path.join(tmpBase, "instance.toml"),
			},
		});
		assert.notEqual(res.status, 0, "astro build must fail when caveats.json is missing");
		assert.match(
			`${res.stdout}\n${res.stderr}`,
			/(?:haushalt\s+|budget-)release[\s\S]*(?:haushalt\s+|budget-)freeze/i,
			"failed build output must instruct to run release and freeze again",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("review_2 H2 (unit + built): overview card and trend notices report documents[].correction_count from getCaveats", async () => {
	// 1. Built Home page on the default fixture: plan 2026 has 4 corrections in documents[].correction_count.
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-review2-h2-"));
	const distDir = path.join(tmpBase, "dist");
	try {
		runAstroBuild(fixtureApiRoot, distDir);
		const deHome = stripTags(await readFile(routeToDistFile(distDir, "/"), "utf8"));
		const enHome = stripTags(await readFile(routeToDistFile(distDir, "/en/"), "utf8"));
		assert.match(
			deHome,
			/2026\s*\(Haushaltsplan 2026:\s*4\s+Korrekturen\)/,
			"DE home overview card must report documents[].correction_count (4 Korrekturen), not partial column count (2)",
		);
		assert.match(
			enHome,
			/2026\s*\(Budget plan 2026:\s*4\s+corrections\)/,
			"EN home overview card must report documents[].correction_count (4 corrections), not partial column count (2)",
		);
		assert.doesNotMatch(
			deHome,
			/Haushaltsplan 2026:\s*2\s+Korrekturen/,
			"DE home overview card must not under-count plan 2026 corrections as 2",
		);
		assert.doesNotMatch(
			enHome,
			/Budget plan 2026:\s*2\s+corrections/,
			"EN home overview card must not under-count plan 2026 corrections as 2",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}

	// 2. Unit check on prepareTrendPage: documents[].correction_count from caveats overrides series doc_total_corrections.
	const { prepareTrendPage } = await import("../src/lib/compare.ts");
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const plan2026 = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	const task2026 = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const series = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/series.json"), "utf8"));
	const caveats = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/caveats.json"), "utf8"));
	const rootSeries = structuredClone(series.nodes.find((n) => n.id === "root"));
	for (const yr of rootSeries.years) {
		if (yr.planned) yr.planned.doc_total_corrections = 1;
		if (yr.actual) yr.actual.doc_total_corrections = 1;
		if (yr.planning) yr.planning.doc_total_corrections = 1;
	}
	const caveatsCustom = structuredClone(caveats);
	for (const doc of caveatsCustom.documents) {
		if (doc.sha256 === plan2026.document.sha256) doc.correction_count = 9;
	}
	const plansMap = new Map([
		[2026, { planYear: 2026, document: plan2026.document, taskIndex: indexLensTree(task2026) }],
	]);
	const trendDe = prepareTrendPage(rootSeries, budget, plansMap, "de", null, undefined, null, caveatsCustom);
	const row2026 = trendDe.rows.find((r) => r.year === 2026);
	assert.ok(row2026, "trend table must contain 2026");
	const src2026 = row2026.sources.find((s) => s.planYear === 2026);
	assert.match(
		src2026?.correctedDetail ?? "",
		/9\s+Korrekturen/,
		"prepareTrendPage must read document correction count from caveats.documents[].correction_count",
	);
	const notice2026 = trendDe.correctionRows.find((r) => r.year === 2026);
	assert.match(
		notice2026?.prefix ?? "",
		/9\s+Korrekturen/,
		"prepareTrendPage compact notice must read document correction count from caveats.documents[].correction_count",
	);
});

test("review_2 M1 (unit): documentCorrectionsFromCaveats preserves exact document order across interleaved groups", () => {
	const sha = "c".repeat(64);
	const makeCorr = (page, row, note) => ({
		kind: "amend",
		unit: { slug: "pb-11101", level: "Produktbudget", key: "11101", name: "Steuerung", is_whole_budget: false },
		statement: "result",
		part: 1,
		page,
		printed_unit: null,
		row,
		item: null,
		label: `Zeile ${row}`,
		column: 1,
		fiscal_year: 2026,
		column_kind: "plan",
		printed_eur: 100,
		corrected_eur: 200,
		note,
		block: "ordinary_expenses",
		total: false,
	});
	// Document order is [p10/r11, p20/r13, p30/r16], while groups place p10 and p30 together in g1 and p20 in g2.
	const c0 = { ...makeCorr(10, 11, "Erste"), group_id: "g1" };
	const c1 = { ...makeCorr(20, 13, "Zweite"), group_id: "g2" };
	const c2 = { ...makeCorr(30, 16, "Dritte"), group_id: "g1" };
	const fakeCaveats = {
		documents: [
			{
				sha256: sha,
				plan_year: 2026,
				kind: "budget_plan",
				supplement: null,
				correction_count: 3,
				corrections: [c0, c1, c2],
				groups: [
					{
						id: "g1",
						explicit: true,
						title_de: "G1",
						title_en: "G1",
						reason_de: null,
						reason_en: null,
						changes_any_total: true,
						unused_rows_only: false,
						corrections: [c0, c2],
					},
					{
						id: "g2",
						explicit: true,
						title_de: "G2",
						title_en: "G2",
						reason_de: null,
						reason_en: null,
						changes_any_total: false,
						unused_rows_only: false,
						corrections: [c1],
					},
				],
				unused_row_corrections: [],
				held_back: { total_count: 0, result_count: 0, financial_count: 0, tables: [] },
				check: {},
			},
		],
	};
	const ordered = documentCorrectionsFromCaveats(fakeCaveats, sha);
	assert.deepEqual(
		ordered.map((c) => c.page),
		[10, 20, 30],
		"documentCorrectionsFromCaveats must return corrections in exact document order, not grouped flatten order [10, 30, 20]",
	);
});
