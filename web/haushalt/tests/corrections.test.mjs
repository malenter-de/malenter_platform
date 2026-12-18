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
import { execFile, spawnSync } from "node:child_process";
import { existsSync, readdirSync } from "node:fs";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { indexLensTree } from "../src/lib/budget.ts";
import {
	descendantCorrectedUnits,
	formatCorrectionLine,
	getDocumentCorrections,
	nodeResultCorrections,
	unitMovedAwayRefiles,
	unitResultCorrectionsForColumn,
	unitTableCorrections,
} from "../src/lib/corrections.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");
const NBSP = "\u00A0";

const execFileAsync = promisify(execFile);

/** Locate a headless Chromium binary (env, PATH, or Playwright cache) for live 375 px layout checks. */
function findHeadlessChrome() {
	if (process.env.CHROME_PATH && existsSync(process.env.CHROME_PATH)) {
		return process.env.CHROME_PATH;
	}
	for (const cmd of ["chromium", "chromium-browser", "google-chrome", "google-chrome-stable"]) {
		const which = spawnSync("which", [cmd], { encoding: "utf8" });
		if (which.status === 0) {
			const bin = which.stdout.trim();
			if (bin && existsSync(bin)) return bin;
		}
	}
	const pwCache = path.join(os.homedir(), ".cache/ms-playwright");
	if (existsSync(pwCache)) {
		const dirs = readdirSync(pwCache)
			.filter((name) => name.startsWith("chromium_headless_shell-"))
			.sort()
			.reverse();
		for (const dir of dirs) {
			const base = path.join(pwCache, dir);
			for (const sub of readdirSync(base)) {
				const candidate = path.join(base, sub, "chrome-headless-shell");
				if (existsSync(candidate)) return candidate;
			}
		}
	}
	return null;
}

const MIME_TYPES = {
	".html": "text/html; charset=utf-8",
	".css": "text/css; charset=utf-8",
	".js": "text/javascript; charset=utf-8",
	".mjs": "text/javascript; charset=utf-8",
	".svg": "image/svg+xml",
	".json": "application/json; charset=utf-8",
	".txt": "text/plain; charset=utf-8",
};

const OVERFLOW_PROBE_SCRIPT = `<script>addEventListener("load",()=>{const vw=document.documentElement.clientWidth;let worst="";let max=0;for(const el of document.querySelectorAll("[data-correction-notice],[data-correction-summary],[data-trend-corrections],[data-refile-moved],.correction-line,.correction-trend-line,.correction-summary")){const r=el.getBoundingClientRect();if(r.right>max){max=r.right;worst=el.className;}}document.title="PROBE sw="+document.documentElement.scrollWidth+" vw="+vw+" corrRight="+Math.ceil(max)+" "+worst;});</script>`;

async function measureOverflowAt375(chromeBin, distDir, routes) {
	const server = http.createServer(async (req, res) => {
		try {
			const urlObj = new URL(req.url ?? "/", "http://127.0.0.1");
			let rel = decodeURIComponent(urlObj.pathname).replace(/^\/+/, "");
			if (rel === "" || rel.endsWith("/")) rel += "index.html";
			const filePath = path.resolve(distDir, rel);
			if (!filePath.startsWith(distDir)) {
				res.writeHead(403).end();
				return;
			}
			const ext = path.extname(filePath).toLowerCase();
			let content = await readFile(filePath);
			if (ext === ".html" && urlObj.searchParams.get("probe") === "1") {
				content = Buffer.from(content.toString("utf8").replace("</body>", `${OVERFLOW_PROBE_SCRIPT}</body>`), "utf8");
			}
			res.writeHead(200, { "content-type": MIME_TYPES[ext] ?? "application/octet-stream" });
			res.end(content);
		} catch {
			res.writeHead(404).end();
		}
	});
	await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
	const address = server.address();
	const port = typeof address === "object" && address ? address.port : 0;
	try {
		const results = [];
		// Run in small parallel batches of 4 to keep build-test runtime short.
		for (let i = 0; i < routes.length; i += 4) {
			const batch = routes.slice(i, i + 4);
			const measured = await Promise.all(
				batch.map(async (route) => {
					const url = `http://127.0.0.1:${port}${route}?probe=1`;
					const { stdout } = await execFileAsync(
						chromeBin,
						["--headless", "--no-sandbox", "--window-size=375,900", "--virtual-time-budget=3000", "--dump-dom", url],
						{ maxBuffer: 8 * 1024 * 1024, timeout: 30000 },
					);
					const m = stdout.match(/<title>PROBE sw=(\d+) vw=(\d+) corrRight=(\d+)([^<]*)<\/title>/);
					assert.ok(m, `${route}: headless Chromium probe did not report layout metrics`);
					return { route, sw: Number(m[1]), vw: Number(m[2]), corrRight: Number(m[3]), worst: m[4].trim() };
				}),
			);
			results.push(...measured);
		}
		return results;
	} finally {
		await new Promise((resolve) => server.close(resolve));
	}
}

function runAstroBuild(apiDir, outDir) {
	const res = spawnSync(astroBin, ["build", "--outDir", outDir], {
		cwd: pkgRoot,
		env: { ...process.env, ASTRO_TELEMETRY_DISABLED: "1", HAUSHALT_API_DIR: apiDir },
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
		unit: { slug: "produktgruppe-546", level: "Produktgruppe", key: "546", name: "Parkeinrichtungen" },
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

	// 5. Refile (using the release's real key shape: key "111" for printed code "1.1.1", per Review 2 L1).
	const refile = {
		kind: "refile",
		unit: { slug: "1-12-produktgruppe-122", level: "Produktgruppe", key: "122", name: "Ordnungsangelegenheiten" },
		statement: "result",
		part: 1,
		page: 105,
		printed_unit: { level: "Produktgruppe", key: "111", name: "Verwaltungssteuerung und -service" },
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

	// Additional real-release framework key shapes: Produktbereich ("11" -> "1.1", "11-12" -> "1.1-1.2") and Produkt ("11120" -> "1.1.1.20").
	assert.equal(
		formatCorrectionLine(
			{ ...refile, printed_unit: { level: "Produktbereich", key: "11", name: "Innere Verwaltung" } },
			sampleDoc2022,
			"de",
		).quotedText,
		"1.1 Innere Verwaltung",
	);
	assert.equal(
		formatCorrectionLine(
			{ ...refile, printed_unit: { level: "Produktbereich", key: "11-12", name: "Innere Verwaltung" } },
			sampleDoc2022,
			"de",
		).quotedText,
		"1.1-1.2 Innere Verwaltung",
	);
	assert.equal(
		formatCorrectionLine(
			{ ...refile, printed_unit: { level: "Produkt", key: "11120", name: "Zentrale Dienste" } },
			sampleDoc2022,
			"de",
		).quotedText,
		"1.1.1.20 Zentrale Dienste",
	);
});

test("Requirement 2 & 6 (unit): scoping rules and older frozen answers without corrections", async () => {
	const plan2026 = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	const task2026 = indexLensTree(
		JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8")),
	);
	const col2026 = { fiscalYear: 2026, role: "plan" };
	const col2024 = { fiscalYear: 2024, role: "actual" };

	// Table-level matching.
	assert.equal(unitTableCorrections(plan2026.document, "produktbudget-11101", "result", 1).length, 1);
	assert.equal(unitTableCorrections(plan2026.document, "produktbudget-11101", "financial", 1).length, 1);
	assert.equal(unitTableCorrections(plan2026.document, "produktbudget-11201", "result", 1).length, 1);
	assert.equal(unitTableCorrections(plan2026.document, "produktbudget-11201", "result", 2).length, 1);
	assert.equal(unitTableCorrections(plan2026.document, "produktbudget-12101", "result", 1).length, 0);

	// Column scoping: 2026 plan includes amend on 11101 + refile & item amend on 11201 (financial commitment excluded).
	assert.equal(unitResultCorrectionsForColumn(plan2026.document, "produktbudget-11101", col2026).length, 1);
	assert.equal(unitResultCorrectionsForColumn(plan2026.document, "produktbudget-11101", col2024).length, 0);
	assert.equal(unitResultCorrectionsForColumn(plan2026.document, "produktbudget-11201", col2026).length, 2);
	assert.equal(unitResultCorrectionsForColumn(plan2026.document, "produktbudget-11201", col2024).length, 1);

	// Ancestor scoping: root, area-1, group-1-1 see corrected descendants; area-2, group-1-2, unassigned see none.
	assert.deepEqual(
		descendantCorrectedUnits(plan2026.document, task2026, "group-1-1", col2026).map((n) => n.unit?.slug),
		["produktbudget-11201", "produktbudget-11101"],
	);
	assert.deepEqual(
		descendantCorrectedUnits(plan2026.document, task2026, "group-1-1", col2024).map((n) => n.unit?.slug),
		["produktbudget-11201"],
	);
	assert.equal(descendantCorrectedUnits(plan2026.document, task2026, "area-1", col2026).length, 2);
	assert.equal(descendantCorrectedUnits(plan2026.document, task2026, "root", col2026).length, 2);
	assert.equal(descendantCorrectedUnits(plan2026.document, task2026, "area-2", col2026).length, 0);
	assert.equal(descendantCorrectedUnits(plan2026.document, task2026, "group-1-2", col2026).length, 0);
	assert.equal(descendantCorrectedUnits(plan2026.document, task2026, "unit-produktbudget-11201", col2026).length, 0);

	// Refile printed_unit rule: unit 11101 kept its own result table -> nothing; if it lost its result table -> 1 entry.
	const unit11101 = {
		slug: "produktbudget-11101",
		level: "Produktbudget",
		key: "11101",
		name: "Gremien und Verwaltung",
	};
	assert.equal(unitMovedAwayRefiles(plan2026.document, unit11101, new Set(["result", "financial"])).length, 0);
	assert.equal(unitMovedAwayRefiles(plan2026.document, unit11101, new Set(["financial"])).length, 1);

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
				unit: { slug: "sachbereich-3", level: "Sachbereich", key: "3", name: "Sachbereich 3" },
				figures: [],
			},
			{
				id: "produkt-311",
				parent: "sachbereich-3",
				kind: "unit",
				label: "Produkt 311",
				code: "3.1.1",
				unit: { slug: "produkt-311", level: "Produkt", key: "311", name: "Produkt 311" },
				figures: [],
			},
		],
	};
	const deptIndex = indexLensTree(deptTree);
	const deptDoc = {
		...plan2026.document,
		corrections: [
			{
				kind: "amend",
				unit: { slug: "sachbereich-3", level: "Sachbereich", key: "3", name: "Sachbereich 3" },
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
				unit: { slug: "produkt-311", level: "Produkt", key: "311", name: "Produkt 311" },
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
	assert.deepEqual(
		descendantCorrectedUnits(deptDoc, deptIndex, "root", col2026).map((n) => n.unit?.slug),
		["produkt-311"],
		"department root sums leaves only and must exclude non-leaf parent unit sachbereich-3",
	);
	assert.deepEqual(
		nodeResultCorrections(deptDoc, deptIndex, "root", col2026).map((c) => c.unit.slug),
		["produkt-311"],
		"department root correction rollup must include leaf units only",
	);
	assert.deepEqual(
		descendantCorrectedUnits(deptDoc, deptIndex, "sachbereich-3", col2026),
		[],
		"parent unit node shows its own printed figures, not the sum of its children",
	);

	// Older frozen answers lacking Document.corrections return empty lists cleanly.
	const legacyDoc = { ...plan2026.document, corrections: undefined };
	assert.deepEqual(getDocumentCorrections(legacyDoc), []);
	assert.deepEqual(unitTableCorrections(legacyDoc, "produktbudget-11101", "result", 1), []);
	assert.deepEqual(nodeResultCorrections(legacyDoc, task2026, "root", col2026), []);
	assert.deepEqual(descendantCorrectedUnits(legacyDoc, task2026, "root", col2026), []);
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
			assert.ok(summary.includes("Bürgerbüro und Wahlen"), `${route}: ancestor summary must link 11201`);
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

		// 6. Trend pages: corrected years marked with non-colour mark + sr-only alt, notice above table; unrelated trend clean.
		for (const [locale, affectedRoute, cleanRoute] of [
			["de", "/verlauf/aufgabe/group-1-1/", "/verlauf/aufgabe/area-2/"],
			["en", "/en/trend/task/group-1-1/", "/en/trend/task/area-2/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, affectedRoute), "utf8");
			assert.match(html, /data-trend-corrections/, `${affectedRoute}: missing notice above trend table`);
			assert.match(
				html,
				/<div\b[^>]*data-trend-corrections[^>]*>[\s\S]*?<\/div>\s*(?:<!--[\s\S]*?-->\s*)*<section\b[^>]*class="years-table-wrap/i,
				`${affectedRoute}: trend corrections summary must stand immediately above the trend table`,
			);
			const row2026 = html.match(/<tr\b[^>]*data-trend-year="2026"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			const row2025 = html.match(/<tr\b[^>]*data-trend-year="2025"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			assert.match(row2026, /data-corrected-mark/, `${affectedRoute}: 2026 row must carry correction mark`);
			assert.ok(
				row2026.includes(locale === "de" ? de.corrections.markAlt : en.corrections.markAlt),
				`${affectedRoute}: 2026 mark must carry text alternative`,
			);
			assert.doesNotMatch(
				row2025,
				/data-corrected-mark/,
				`${affectedRoute}: 2025 row (no corrections) must not be marked`,
			);

			const cleanHtml = await readFile(routeToDistFile(distDir, cleanRoute), "utf8");
			assert.doesNotMatch(cleanHtml, /data-trend-corrections/, `${cleanRoute}: unrelated trend must have no notice`);
			assert.doesNotMatch(cleanHtml, /data-corrected-mark/, `${cleanRoute}: unrelated trend must have no mark`);
		}

		// 6b. Home page (M1): marks corrected 2026 totals on the plan card, years chart, years table, and featured areas.
		for (const [locale, route] of [
			["de", "/"],
			["en", "/en/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const planCard = html.match(/<article\b[^>]*data-overview-card="plan"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
			assert.ok(planCard.length > 0, `${route}: missing plan overview card`);
			assert.match(planCard, /data-corrected-mark/, `${route}: plan card must mark corrected 2026 totals`);
			assert.ok(
				planCard.includes(locale === "de" ? de.corrections.markAlt : en.corrections.markAlt),
				`${route}: plan card mark must carry text alternative`,
			);
			const row2026 = html.match(/<tr\b[^>]*data-overview-year="2026"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			const row2025 = html.match(/<tr\b[^>]*data-overview-year="2025"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			assert.match(row2026, /data-corrected-mark/, `${route}: 2026 overview table row must mark corrected totals`);
			assert.doesNotMatch(row2025, /data-corrected-mark/, `${route}: 2025 overview table row must not be marked`);
			assert.match(
				html,
				/data-overview-year="2026"[^>]*data-corrected="true"/,
				`${route}: 2026 overview row must carry data-corrected="true"`,
			);
			assert.match(
				html,
				/data-correction-summary/,
				`${route}: featured areas section must carry a quiet correction summary line`,
			);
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
			assert.ok(
				plain.includes(locale === "de" ? "Korrekturen bei Druckfehlern" : "Corrections for printing errors"),
				`${route}: must include corrections explanation section`,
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
		assert.match(legacyHomeDe, /data-overview-years-table/, "/: legacy overview table must render intact");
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
				unit: { slug: "produktbudget-11101", level: "Produktbudget", key: "11101", name: "Gremien und Verwaltung" },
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
