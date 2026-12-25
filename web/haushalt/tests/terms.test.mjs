// Verification for hh-web-terms (Requirements 1–8):
// - Req 1: Term component (dotted-underlined button + native popover="auto", one-sentence
//   definition + link "im Glossar" / "in the glossary"), used at the first place of a term
//   per section in LensNode, Unit, TrendNode, Explain; at most one closed glossary fold per
//   page (the second fold on Unit is gone).
// - Req 2: BudgetFlow.svelte carries tabindex only on <a>; no aria-label on a <g> without
//   a role; income bands link where a page for them exists.
// - Req 3: Explain bridge "Von den Einnahmen zum Ergebnis" renders as a compact step chart
//   (Treppenbild) with its table inside a closed <details>.
// - Req 4: BudgetTable.svelte folds non-total rows that are 0 in every column behind
//   "Auch leere Zeilen zeigen (n)" / "Show empty rows too (n)" without JavaScript.
// - Req 5: /daten/ renders official documents as one table (document, year, pages,
//   released / held back / corrected, link), leaving-the-portal notice once above it,
//   and SHA-256 hashes in a closed fold.
// - Req 6: formatSignedChange and every other signed/negative amount use U+2212 (−);
//   last trail entry is text (not a self-link); unit page's second trail becomes one line
//   "auch erreichbar über: …" / "also reachable via: …"; footer headings are no <h2>.
// - Req 7: /daten/ documents table sorted by year descending, within a year plan before
//   accounts; table captions stand outside horizontal scrollers.
// - Req 8: /glossar/ trail is "Start › Begriffe" ("Home › Terms"); every Term popover's
//   "im Glossar" / "in the glossary" link targets the term's #id anchor on /glossar/ (/en/glossary/).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { compile } from "svelte/compiler";
import { render } from "svelte/server";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { glossaryAnchor, routes } from "../src/i18n/routes.ts";
import { serializeTableCsv } from "../src/lib/budget.ts";
import {
	formatEuroCents,
	formatEuroExact,
	formatEuroPlain,
	formatEuroShort,
	formatInteger,
	formatShare,
	formatShareRounded,
	formatSignedCentsExact,
	formatSignedChange,
	formatSignedChangeExact,
	formatSignedEuroCents,
	formatSignedShareChange,
	formatSignedShareRounded,
} from "../src/lib/format.ts";
import { annotateTextWithTerms, claimTermPopover, createSectionTermTracker } from "../src/lib/terms.ts";
import { sortDocumentsForDisplay } from "../src/lib/view-helpers.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";
import { enrichApiDir } from "./helpers/row-meta.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const popApiRoot = path.join(pkgRoot, "tests/fixture/population/api");

const MINUS = "\u2212";

function runAstroBuild(apiDir, outDir) {
	buildSiteToOutDir(apiDir, outDir, { BEVOELKERUNG_API_DIR: popApiRoot });
}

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

function stripTags(html) {
	return html
		.replace(/<!--[\s\S]*?-->/g, "")
		.replace(/<[^>]+>/g, " ")
		.replace(/\s+/g, " ")
		.trim();
}

async function compileSvelteToDataUrl(filePath, extraRewrites = {}) {
	const source = await readFile(filePath, "utf8");
	const compiled = compile(source, { filename: filePath, generate: "server", css: "injected" });
	let code = compiled.js.code;
	const replacements = {
		"svelte/internal/server": import.meta.resolve("svelte/internal/server"),
		...extraRewrites,
	};
	for (const [spec, resolved] of Object.entries(replacements)) {
		code = code.replaceAll(`'${spec}'`, JSON.stringify(resolved)).replaceAll(`"${spec}"`, JSON.stringify(resolved));
	}
	return `data:text/javascript;base64,${Buffer.from(code, "utf8").toString("base64")}`;
}

async function loadBudgetTable() {
	const termUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/Term.svelte"));
	const tableUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/BudgetTable.svelte"), {
		"./Term.svelte": termUrl,
	});
	return (await import(tableUrl)).default;
}

// ---------------------------------------------------------------------------
// 1. Unit tests: Term matcher (Req 1 & 8), U+2212 formatters (Req 6),
//    document sorting (Req 7), and BudgetTable empty-row folding (Req 4)
// ---------------------------------------------------------------------------

test("Req 1 & 8 (unit): Term matcher annotates first occurrence per section with unique popover IDs and glossary anchors", () => {
	const deTracker = createSectionTermTracker("de", "test-sec");
	const segs1 = annotateTextWithTerms(
		"Im Haushaltsplan stehen Erträge und noch einmal Erträge sowie der Haushaltsplan.",
		deTracker,
	);
	const termSegs1 = segs1.filter((s) => s.kind === "term");
	assert.deepEqual(
		termSegs1.map((s) => s.term.termId),
		["haushaltsplan", "ertraege"],
		"only the first occurrence of each term in a section gets a popover trigger",
	);
	assert.equal(termSegs1[0].term.href, glossaryAnchor("de", "haushaltsplan"));
	assert.equal(termSegs1[0].term.linkLabel, de.ui.termPopoverGlossaryLink);
	assert.equal(termSegs1[1].term.href, glossaryAnchor("de", "ertraege"));
	assert.notEqual(termSegs1[0].term.id, termSegs1[1].term.id, "each popover needs a unique DOM id");

	// A second string in the same section does not re-trigger already claimed terms.
	const segs2 = annotateTextWithTerms("Erträge und Aufwendungen im Teilergebnisplan.", deTracker);
	const termSegs2 = segs2.filter((s) => s.kind === "term");
	assert.deepEqual(
		termSegs2.map((s) => s.term.termId),
		["aufwendungen", "ergebnisplan"],
		"claimed term is skipped across calls sharing a section tracker",
	);

	// Explicit claimTermPopover returns null on duplicate claim in the same section.
	const enTracker = createSectionTermTracker("en", "en-sec");
	const first = claimTermPopover("ergebnis", "balance", enTracker);
	assert.ok(first);
	assert.equal(first.href, glossaryAnchor("en", "ergebnis"));
	assert.equal(first.linkLabel, en.ui.termPopoverGlossaryLink);
	assert.equal(claimTermPopover("ergebnis", "balance", enTracker), null);
});

test("Req 6 (unit): every signed and negative formatter emits U+2212 (−) while CSV keeps ASCII -", () => {
	const formatted = [
		formatEuroPlain(-1234, "de"),
		formatEuroPlain(-1234, "en"),
		formatEuroExact(-1234, "de"),
		formatEuroExact(-1234, "en"),
		formatEuroCents(-48.54, "de"),
		formatEuroCents(-48.54, "en"),
		formatSignedEuroCents(-48.54, "de"),
		formatSignedEuroCents(-48.54, "en"),
		formatInteger(-10300, "de"),
		formatInteger(-10300, "en"),
		formatEuroShort(-2_500_000, "de"),
		formatEuroShort(-2_500_000, "en"),
		formatShare(-0.125, "de"),
		formatShare(-0.125, "en"),
		formatShareRounded(-0.125, "de"),
		formatShareRounded(-0.125, "en"),
		formatSignedShareRounded(-0.125, "de"),
		formatSignedShareRounded(-0.125, "en"),
		formatSignedChange(-2_500_000, "de"),
		formatSignedChange(-2_500_000, "en"),
		formatSignedChangeExact(-500_000, "de"),
		formatSignedChangeExact(-500_000, "en"),
		formatSignedCentsExact(-12345, "de"),
		formatSignedCentsExact(-12345, "en"),
		formatSignedShareChange(-0.042, "de"),
		formatSignedShareChange(-0.042, "en"),
	];
	for (const value of formatted) {
		assert.ok(value.startsWith(MINUS), `expected "${value}" to start with U+2212 (−)`);
		assert.equal(value.includes("-"), false, `expected "${value}" to contain no ASCII hyphen-minus`);
	}

	// CSV stays machine-readable with ASCII '-'.
	const csv = serializeTableCsv(
		{
			statement: "result",
			part: 1,
			pages: [12],
			columns: [{ fiscal_year: 2026, role: "plan" }],
			lines: [{ row: 19, item: null, is_total: true, groups: [], label: "Ergebnis", page: 12, amounts: [-250000] }],
			check: { passed: true, verdict: "ok", kind: "exact" },
		},
		{ row: "Row", item: "Item", groups: "Groups", label: "Label", page: "Page", columns: ["2026"] },
	);
	assert.ok(csv.includes(",-250000"), "CSV must keep ASCII minus for spreadsheet parsing");
	assert.equal(csv.includes(MINUS), false, "CSV must not contain U+2212");
});

test("Req 7 (unit): sortDocumentsForDisplay sorts by year descending, plan before supplementary before annual accounts", () => {
	const docs = [
		{ kind: "annual_accounts", plan_year: 2024, title: "Jahresabschluss 2024", sha256: "a" },
		{ kind: "budget_plan", plan_year: 2023, title: "Haushaltsplan 2023", sha256: "b" },
		{ kind: "budget_plan", plan_year: 2024, title: "Haushaltsplan 2024", sha256: "c" },
		{ kind: "supplementary_budget", plan_year: 2024, title: "Nachtragshaushalt 2024", sha256: "d" },
		{ kind: "budget_plan", plan_year: 2026, title: "Haushaltsplan 2026", sha256: "e" },
	];
	const sorted = sortDocumentsForDisplay(docs);
	assert.deepEqual(
		sorted.map((d) => `${d.plan_year}:${d.kind}`),
		["2026:budget_plan", "2024:budget_plan", "2024:supplementary_budget", "2024:annual_accounts", "2023:budget_plan"],
	);
});

test("Req 4 (unit/SSR): BudgetTable folds all-zero non-total rows behind pure-CSS toggle and keeps null/total/parent rows visible", async () => {
	const BudgetTable = await loadBudgetTable();
	const { body } = render(BudgetTable, {
		props: {
			id: "tbl-empty-test",
			captionTitle: "Teilergebnisplan",
			captionExplainer: "Ergebnisplan: laufender Betrieb.",
			captionMeta: "Seite 10",
			glossaryHref: "/glossar/#ergebnisplan",
			glossaryLinkLabel: "Glossar",
			rowHeader: "Zeile",
			groupsHeader: "Konten",
			labelHeader: "Bezeichnung",
			columns: [
				{ yearLabel: "2025", roleLabel: "Ansatz", isActive: false },
				{ yearLabel: "2026", roleLabel: "Ansatz", isActive: true },
			],
			rows: [
				{ row: 1, item: null, isTotal: false, groups: ["40"], label: "Steuern", amounts: ["100", "200"] },
				{ row: 2, item: null, isTotal: false, groups: ["41"], label: "Nullzeile 1", amounts: ["0", "0"] },
				{ row: 3, item: null, isTotal: false, groups: ["42"], label: "Nullzeile mit leer", amounts: ["0", null] },
				{ row: 4, item: null, isTotal: false, groups: ["43"], label: "Nur nicht ausgewiesen", amounts: [null, null] },
				{
					row: 5,
					item: null,
					isTotal: false,
					groups: ["44"],
					label: "Elternzeile mit Unterzeile",
					amounts: ["0", "0"],
				},
				{
					row: 5,
					item: "4411000",
					isTotal: false,
					groups: ["44"],
					label: "Unterzeile aktiv",
					amounts: ["50", "50"],
				},
				{ row: 10, item: null, isTotal: true, groups: [], label: "Summe", amounts: ["0", "0"] },
			],
			totalSrPrefix: "Summe",
			showEmptyRowsTemplate: de.unitView.showEmptyRows,
			csvHref: "data:text/csv;charset=utf-8,a",
			csvFileName: "t.csv",
			csvLabel: "CSV",
		},
	});

	// Only row 2 (non-total, "0" in every column, not parent of non-zero item) is folded -> count = 1.
	// Row 3 (["0", null]) has a "not reported" cell, NOT "0 in every column", so it must stay visible (review_1 F3).
	assert.ok(body.includes("Auch leere Zeilen zeigen (1)"), "toggle label must report exact folded row count (1)");
	assert.match(body, /<input\b[^>]*type="checkbox"[^>]*data-empty-rows-input/i, "must render checkbox toggle");
	const foldedRows = [...body.matchAll(/<tr\b[^>]*data-empty-row="true"[^>]*>([\s\S]*?)<\/tr>/gi)].map((m) =>
		stripTags(m[1]),
	);
	assert.equal(foldedRows.length, 1, "strictly 1 row folded (only rows that are 0 in every column)");
	assert.ok(foldedRows[0].includes("Nullzeile 1"));
	// Row 3 (0 + null), Row 4 (all null), Row 5 (parent of non-zero item), and Row 10 (total) must NOT be folded.
	assert.equal(
		foldedRows.some(
			(r) =>
				r.includes("Nullzeile mit leer") ||
				r.includes("Nur nicht ausgewiesen") ||
				r.includes("Elternzeile") ||
				r.includes("Summe"),
		),
		false,
		"rows with null/unreported cells, parents of non-zero items, and total rows must stay visible (review_1 F3)",
	);
});

// ---------------------------------------------------------------------------
// 2. Built-site + Chromium CDP verification across Requirements 1–8
// ---------------------------------------------------------------------------

test("Requirements 1–8 (built sites: fixture, accounts fixture, synthetic empty-rows fixture, and live Chromium CDP)", async (t) => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-terms-"));
	const distFixture = path.join(tmpBase, "dist-fixture");
	const distAccounts = path.join(tmpBase, "dist-accounts");
	const synthApi = path.join(tmpBase, "synth-api");
	const distSynth = path.join(tmpBase, "dist-synth");

	try {
		runAstroBuild(fixtureApiRoot, distFixture);
		runAstroBuild(accountsApiRoot, distAccounts);

		// Build a synthetic fixture where unit produktbudget-11101 has two all-zero non-total lines in its table.
		await cp(fixtureApiRoot, synthApi, { recursive: true });
		const unitJsonPath = path.join(synthApi, "v1/budget/999990000000/plans/2026/units/produktbudget-11101.json");
		const unitJson = JSON.parse(await readFile(unitJsonPath, "utf8"));
		const firstTable = unitJson.tables[0];
		const colCount = firstTable.columns.length;
		const zeros = Array.from({ length: colCount }, () => 0);
		firstTable.lines.splice(
			1,
			0,
			{
				row: 90,
				item: null,
				is_total: false,
				groups: ["45"],
				label: "Leere Ertragszeile A",
				page: 12,
				amounts: zeros,
				block: "ordinary_income",
				plain_de: "Leere Ertragszeile A",
				plain_en: "Empty income row A",
				slug_de: "leere-ertragszeile-a",
				slug_en: "empty-income-row-a",
			},
			{
				row: 91,
				item: null,
				is_total: false,
				groups: ["46"],
				label: "Leere Ertragszeile B",
				page: 12,
				amounts: zeros,
				block: "ordinary_income",
				plain_de: "Leere Ertragszeile B",
				plain_en: "Empty income row B",
				slug_de: "leere-ertragszeile-b",
				slug_en: "empty-income-row-b",
			},
		);
		await writeFile(unitJsonPath, JSON.stringify(unitJson, null, 2), "utf8");
		await enrichApiDir(synthApi);
		runAstroBuild(synthApi, distSynth);

		// Collect glossary term IDs actually rendered on /glossar/ and /en/glossary/.
		const glossaryIds = { de: new Set(), en: new Set() };
		for (const [locale, route] of [
			["de", routes.glossary.de],
			["en", routes.glossary.en],
		]) {
			const html = await readFile(routeToDistFile(distFixture, route), "utf8");
			for (const m of html.matchAll(/<div\b[^>]*class="glossary-entry[^"]*"[^>]*\bid="([^"]+)"/gi)) {
				glossaryIds[locale].add(m[1]);
			}
			assert.ok(glossaryIds[locale].size >= 14, `${route}: expected >= 14 glossary entries`);

			// Req 8: /glossar/ trail is "Start › Glossar" ("Home › Glossary") with last entry as text.
			const trail = html.match(/<nav\b[^>]*data-trail[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "";
			const links = [...trail.matchAll(/<a\b[^>]*>([\s\S]*?)<\/a>/gi)].map((m) => stripTags(m[1]));
			const current = trail.match(/<span\b[^>]*aria-current="page"[^>]*>([\s\S]*?)<\/span>/i);
			assert.ok(current, `${route}: last trail entry must be <span aria-current="page">`);
			assert.deepEqual(links, [locale === "de" ? "Start" : "Home"], `${route}: trail link must be Start/Home`);
			assert.equal(stripTags(current[1]), locale === "de" ? "Glossar" : "Glossary", `${route}: current trail text`);
		}

		// ---- Site-wide invariants across every built page in distFixture ----
		const allFiles = await collectHtmlFiles(distFixture);
		assert.ok(allFiles.length >= 200, "expected full built site");

		for (const rel of allFiles) {
			const html = await readFile(path.join(distFixture, rel), "utf8");
			if (/http-equiv="refresh"/i.test(html)) continue;
			const locale = rel.startsWith("en/") ? "en" : "de";

			// Req 1: at most one closed glossary fold per page (specifically Unit has 1, not 2).
			const folds = [...html.matchAll(/<details\b([^>]*class="[^"]*\bterm-notes\b[^"]*"[^>]*)>/gi)];
			assert.ok(folds.length <= 1, `${rel}: expected at most 1 glossary fold, found ${folds.length}`);
			for (const f of folds) {
				assert.doesNotMatch(f[1], /\bopen\b/i, `${rel}: glossary fold must start closed`);
			}

			// Req 1 & 8: every Term trigger has a matching popover="auto", unique ID, and valid glossary #anchor link.
			const seenPopoverIds = new Set();
			const triggers = [
				...html.matchAll(
					/<button\b[^>]*class="[^"]*\bterm-trigger\b[^"]*"[^>]*popovertarget="([^"]+)"[^>]*data-term-trigger="([^"]+)"/gi,
				),
			];
			for (const tr of triggers) {
				const popId = tr[1];
				const termId = tr[2];
				assert.equal(seenPopoverIds.has(popId), false, `${rel}: duplicate popover id "${popId}"`);
				seenPopoverIds.add(popId);
				const popRe = new RegExp(
					`<span\\b[^>]*id="${popId}"[^>]*popover="auto"[^>]*data-term-popover="${termId}"[^>]*>([\\s\\S]*?)<\\/span>`,
					"i",
				);
				const popMatch = html.match(popRe);
				assert.ok(popMatch, `${rel}: missing matching popover="auto" for trigger "${popId}"`);
				const linkMatch = popMatch[1].match(
					/<a\b[^>]*href="([^"]+)"[^>]*data-term-glossary-link[^>]*>([\s\S]*?)<\/a>/i,
				);
				assert.ok(linkMatch, `${rel}: popover "${popId}" missing glossary link`);
				const expectedHref = glossaryAnchor(locale, termId);
				assert.equal(linkMatch[1], expectedHref, `${rel}: popover "${popId}" must link ${expectedHref}`);
				assert.equal(
					stripTags(linkMatch[2]),
					locale === "de" ? de.ui.termPopoverGlossaryLink : en.ui.termPopoverGlossaryLink,
					`${rel}: popover "${popId}" link text must be "im Glossar" / "in the glossary"`,
				);
				assert.ok(glossaryIds[locale].has(termId), `${rel}: popover target #${termId} must exist on glossary page`);
			}

			// Req 6: last trail entry is text (<span aria-current="page">), never a self-link; zero <h2> in <footer>.
			for (const navMatch of html.matchAll(/<nav\b[^>]*data-trail[^>]*>([\s\S]*?)<\/nav>/gi)) {
				assert.doesNotMatch(
					navMatch[1],
					/<a\b[^>]*aria-current="page"/i,
					`${rel}: trail must not self-link last entry`,
				);
				assert.match(navMatch[1], /<span\b[^>]*aria-current="page"/i, `${rel}: trail must end with current span`);
			}
			const footerMatch = html.match(/<footer\b[^>]*>([\s\S]*?)<\/footer>/i);
			if (footerMatch) {
				assert.doesNotMatch(footerMatch[1], /<h2\b/i, `${rel}: footer must not contain <h2> elements`);
			}

			// Req 6: no visible ASCII '-' before a euro amount (e.g. "-123 €" or "-€123") in main content.
			const mainHtml = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? "";
			const visibleMainText = stripTags(mainHtml.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, ""));
			assert.doesNotMatch(
				visibleMainText,
				/(?:^|\s)-\d[\d.,\s\u00A0]*(?:Mio\.|Tsd\.|Mrd\.)?[\s\u00A0]*€|(?:^|\s)-€\d/,
				`${rel}: found ASCII hyphen-minus before euro amount instead of U+2212 (−)`,
			);
		}

		// ---- Req 1: verify inline Term popovers appear in LensNode, Unit, TrendNode, and Explain (DE & EN) ----
		for (const route of [
			"/2026/",
			"/en/2026/",
			"/2026/aufgabe/area-1/",
			"/en/2026/task/area-1/",
			"/2026/einheit/produktbudget-11101/",
			"/en/2026/unit/produktbudget-11101/",
			"/verlauf/aufgabe/",
			"/en/trend/task/",
		]) {
			const html = await readFile(routeToDistFile(distFixture, route), "utf8");
			const triggerCount = [...html.matchAll(/data-term-trigger="/g)].length;
			assert.ok(triggerCount >= 3, `${route}: expected inline Term triggers (>= 3), got ${triggerCount}`);
		}

		// ---- Req 1 & 6 on Unit pages: strictly 1 glossary fold + 1 primary trail + compact secondary trail line ----
		for (const [route, expectedPrefix] of [
			["/2026/einheit/produktbudget-11101/", de.unitView.trailAlsoPrefix],
			["/en/2026/unit/produktbudget-11101/", en.unitView.trailAlsoPrefix],
		]) {
			const html = await readFile(routeToDistFile(distFixture, route), "utf8");
			assert.equal([...html.matchAll(/<details\b[^>]*class="[^"]*\bterm-notes\b/gi)].length, 1, `${route}: 1 fold`);
			assert.equal([...html.matchAll(/<nav\b[^>]*data-trail/gi)].length, 1, `${route}: 1 primary <nav data-trail>`);
			const secMatch = html.match(/<p\b[^>]*data-trail-secondary[^>]*>([\s\S]*?)<\/p>/i);
			assert.ok(secMatch, `${route}: missing compact secondary trail line`);
			assert.ok(
				stripTags(secMatch[1]).startsWith(expectedPrefix),
				`${route}: secondary trail must start with "${expectedPrefix}" (got "${stripTags(secMatch[1])}")`,
			);
			assert.match(secMatch[1], /<a\b[^>]*href="/i, `${route}: secondary trail must link to the alternate lens path`);
		}

		// ---- Req 2: BudgetFlow tabindex only on <a>, no aria-label on <g>, income bands link where pages exist ----
		for (const route of ["/2026/", "/en/2026/", "/2024/", "/en/2024/"]) {
			const html = await readFile(routeToDistFile(distAccounts, route), "utf8");
			const svgs = [...html.matchAll(/<svg\b[^>]*data-flow-svg[^>]*>([\s\S]*?)<\/svg>/gi)];
			assert.equal(svgs.length, 2, `${route}: desktop and mobile flow SVGs`);
			for (const svg of svgs) {
				for (const gMatch of svg[1].matchAll(/<g\b([^>]*)>/gi)) {
					assert.doesNotMatch(gMatch[1], /\btabindex=/i, `${route}: <g> in BudgetFlow must not carry tabindex`);
					if (!/\brole=/i.test(gMatch[1])) {
						assert.doesNotMatch(
							gMatch[1],
							/\baria-label=/i,
							`${route}: <g> without role in BudgetFlow must not carry aria-label`,
						);
					}
				}
				const linkedIncomeBands = [
					...svg[1].matchAll(/<a\b([^>]*data-flow-side="left"[^>]*data-flow-link="true"[^>]*)>/gi),
				];
				assert.ok(linkedIncomeBands.length >= 1, `${route}: income bands with target pages must be linked <a>`);
				for (const b of linkedIncomeBands) {
					assert.match(b[1], /\btabindex="0"/, `${route}: linked flow band must carry tabindex="0"`);
					assert.match(b[1], /\bhref="\/(?:en\/)?\d{4}\/(?:einnahmen|income)\//, `${route}: income band href`);
				}
			}
		}

		// ---- Req 3: Explain bridge renders step chart (<svg data-bridge-svg>) + closed <details> around table ----
		for (const route of [
			"/2026/",
			"/en/2026/",
			"/2026/einheit/produktbudget-11101/",
			"/en/2026/unit/produktbudget-11101/",
		]) {
			const html = await readFile(routeToDistFile(distFixture, route), "utf8");
			const bridgeIdx = html.indexOf('data-explain-part="bridge"');
			const explainEndIdx = html.indexOf("</article>", bridgeIdx);
			const bridgeEndIdx = explainEndIdx > bridgeIdx ? explainEndIdx : html.indexOf('id="quelle"', bridgeIdx);
			assert.ok(bridgeIdx >= 0 && bridgeEndIdx > bridgeIdx, `${route}: missing Explain bridge section`);
			const bridgeSec = html.slice(bridgeIdx, bridgeEndIdx);
			assert.match(bridgeSec, /<figure\b[^>]*data-bridge-chart/i, `${route}: missing bridge step chart figure`);
			assert.match(bridgeSec, /<svg\b[^>]*data-bridge-svg/i, `${route}: missing bridge step chart SVG`);
			const detailsMatch = bridgeSec.match(/<details\b([^>]*data-bridge-table-details[^>]*)>([\s\S]*?)<\/details>/i);
			assert.ok(detailsMatch, `${route}: bridge table must live inside <details data-bridge-table-details>`);
			assert.doesNotMatch(detailsMatch[1], /\bopen\b/i, `${route}: bridge table <details> must start closed`);
			assert.match(detailsMatch[2], /<table\b[^>]*data-explain-bridge/i, `${route}: bridge table inside details`);
			assert.ok(
				bridgeSec.indexOf("data-bridge-chart") < bridgeSec.indexOf("data-bridge-table-details"),
				`${route}: bridge step chart must appear before closed table details`,
			);
		}

		// ---- Req 5 & 7: /daten/ single sorted documents table, single leaving notice, SHA-256 fold ----
		for (const [locale, route] of [
			["de", routes.data.de],
			["en", routes.data.en],
		]) {
			const html = await readFile(routeToDistFile(distAccounts, route), "utf8");
			const docsStart = html.indexOf('id="documents"');
			const nextSection = html.indexOf('id="population"', docsStart);
			const docsEnd = nextSection > docsStart ? nextSection : html.indexOf("</main>", docsStart);
			assert.ok(docsStart >= 0 && docsEnd > docsStart, `${route}: missing #documents section`);
			const docsSec = html.slice(docsStart, docsEnd);
			const tableMatches = [...docsSec.matchAll(/<table\b[^>]*data-documents-table[^>]*>([\s\S]*?)<\/table>/gi)];
			assert.equal(tableMatches.length, 1, `${route}: strictly one official documents table`);

			// Single leaving-the-portal notice above the table, not repeated per document row.
			const leavingMatches = [...docsSec.matchAll(/data-docs-leaving-note/g)];
			assert.equal(leavingMatches.length, 1, `${route}: leaving notice appears strictly once`);
			assert.ok(
				docsSec.indexOf("data-docs-leaving-note") < docsSec.indexOf("data-documents-table"),
				`${route}: leaving notice sits above documents table`,
			);
			const leavingText = locale === "de" ? de.source.leavingNotice : en.source.leavingNotice;
			assert.equal(
				tableMatches[0][1].includes(leavingText),
				false,
				`${route}: table rows must not repeat leaving notice`,
			);

			// Sorted by year descending, within 2024 budget_plan before annual_accounts.
			const rows = [
				...tableMatches[0][1].matchAll(/<tr\b[^>]*data-doc-kind="([^"]+)"[^>]*data-doc-year="(\d+)"/gi),
			].map((m) => ({ kind: m[1], year: Number(m[2]) }));
			assert.ok(rows.length >= 4, `${route}: expected >= 4 document rows in accounts fixture`);
			for (let i = 1; i < rows.length; i++) {
				assert.ok(rows[i - 1].year >= rows[i].year, `${route}: documents must be sorted by year descending`);
			}
			const y2025 = rows.filter((r) => r.year === 2025).map((r) => r.kind);
			assert.deepEqual(
				y2025,
				["budget_plan", "annual_accounts"],
				`${route}: within 2025 plan must precede accounts (reordered from fixture JSON)`,
			);

			// SHA-256 checksums sit inside a closed fold, not in table rows.
			const shaFold = docsSec.match(/<details\b([^>]*data-doc-sha-details[^>]*)>([\s\S]*?)<\/details>/i);
			assert.ok(shaFold, `${route}: SHA-256 hashes must sit in <details data-doc-sha-details>`);
			assert.doesNotMatch(shaFold[1], /\bopen\b/i, `${route}: SHA-256 fold must start closed`);
			assert.match(shaFold[2], /[0-9a-f]{64}/i, `${route}: SHA-256 fold must hold 64-char hex hashes`);
			assert.doesNotMatch(
				stripTags(tableMatches[0][1]),
				/[0-9a-f]{64}/i,
				`${route}: table rows must not display raw SHA-256 hashes`,
			);

			// Req 7: visible table caption sits outside horizontal scroller (.years-table-wrap).
			assert.ok(
				docsSec.indexOf("data-table-caption") < docsSec.indexOf("years-table-wrap"),
				`${route}: documents table caption must stand outside .years-table-wrap`,
			);
		}

		// ---- review_1 F2: every popover across the built site contains strictly one sentence ----
		await t.test("review_1 F2: every Term popover across built pages holds strictly one sentence", async () => {
			const multiSentence = [];
			for (const rel of allFiles) {
				const html = await readFile(path.join(distFixture, rel), "utf8");
				if (/http-equiv="refresh"/i.test(html)) continue;
				for (const popMatch of html.matchAll(
					/<span\b[^>]*id="([^"]+)"[^>]*popover="auto"[^>]*data-term-popover="([^"]+)"[^>]*>([\s\S]*?)<\/span>/gi,
				)) {
					const popDefText = stripTags(
						popMatch[3]
							.replace(/<strong\b[^>]*class="[^"]*\bterm-popover-title\b[^"]*"[^>]*>[\s\S]*?<\/strong>/gi, "")
							.replace(/<a\b[^>]*data-term-glossary-link[^>]*>[\s\S]*?<\/a>/gi, ""),
					);
					const sentences = popDefText
						.split(/[.!?]+(?:\s+|$)/)
						.map((s) => s.trim())
						.filter((s) => s.length > 0);
					if (sentences.length !== 1) {
						multiSentence.push(
							`${rel} #${popMatch[1]} (${popMatch[2]}): ${sentences.length} sentences ("${popDefText}")`,
						);
					}
				}
			}
			assert.deepEqual(
				multiSentence.slice(0, 5),
				[],
				`Found ${multiSentence.length} popovers with != 1 sentence (review_1 F2)`,
			);
		});

		// ---- review_1 F5: no duplicate term trigger within a section (including across all of Explain) ----
		await t.test("review_1 F5: each term triggers at most once per section (including all of Explain)", async () => {
			const dupes = [];
			for (const rel of allFiles) {
				const html = await readFile(path.join(distFixture, rel), "utf8");
				if (/http-equiv="refresh"/i.test(html)) continue;
				const seenPrefixTerm = new Set();
				for (const tr of html.matchAll(
					/<button\b[^>]*class="[^"]*\bterm-trigger\b[^"]*"[^>]*popovertarget="([^"]+)"[^>]*data-term-trigger="([^"]+)"/gi,
				)) {
					const prefixKey = tr[1].replace(/-\d+$/, "");
					if (seenPrefixTerm.has(prefixKey)) {
						dupes.push(`${rel}: duplicate tracker prefix ${tr[1]} (${tr[2]})`);
					}
					seenPrefixTerm.add(prefixKey);
				}
			}
			for (const route of [
				"/2026/",
				"/en/2026/",
				"/2026/aufgabe/area-1/",
				"/en/2026/task/area-1/",
				"/2026/einheit/produktbudget-11101/",
				"/en/2026/unit/produktbudget-11101/",
			]) {
				const html = await readFile(routeToDistFile(distFixture, route), "utf8");
				const mainHtml = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? "";
				const explainStart = mainHtml.indexOf("data-explain-section");
				if (explainStart >= 0) {
					const explainOpenTag = mainHtml.lastIndexOf("<section", explainStart);
					const rest = mainHtml.slice(explainOpenTag);
					let depth = 0;
					let explainEnd = rest.length;
					for (const m of rest.matchAll(/<(\/?)section\b/gi)) {
						if (m[1] === "") depth++;
						else depth--;
						if (depth === 0) {
							explainEnd = (m.index ?? 0) + 10;
							break;
						}
					}
					const explainHtml = rest.slice(0, explainEnd);
					const explainTerms = [...explainHtml.matchAll(/data-term-trigger="([^"]+)"/g)].map((m) => m[1]);
					const seen = new Set();
					for (const termId of explainTerms) {
						if (seen.has(termId)) dupes.push(`${route} Explain: duplicate trigger "${termId}"`);
						seen.add(termId);
					}
				}
			}
			assert.deepEqual(dupes, [], "No term may repeat inside the same section (review_1 F5)");
		});

		// ---- Live headless Chromium CDP checks (1280 px & 375 px) ----
		await t.test(
			"Chromium CDP (1280 px & 375 px): Term popover open/Escape, bridge chart, empty-row fold, captions outside scrollers",
			async (st) => {
				const chromeBin = findHeadlessChrome();
				if (!chromeBin) {
					if (process.env.CI) {
						assert.fail("No headless Chromium binary found in CI");
					}
					st.skip("No headless Chromium binary found; skipping live Chromium verification");
					return;
				}

				const serverSynth = await startDistServer(distSynth);
				const serverAccounts = await startDistServer(distAccounts);
				const browser = await launchCdpBrowser(chromeBin);
				try {
					// 1. Term popover interaction (dotted underline, open on click, zero overflow at 375 px, Escape dismisses).
					const f1Failures = [];
					const f6Failures = [];
					for (const [w, h] of [
						[1280, 800],
						[375, 812],
					]) {
						await browser.setViewport(w, h);
						await browser.goto(`${serverSynth.origin}/2026/`);
						const popRes = await browser.eval(`(() => {
						const btn = document.querySelector("button[data-term-trigger]");
						const popId = btn.getAttribute("popovertarget");
						const pop = document.getElementById(popId);
						const style = getComputedStyle(btn);
						const beforeOpen = pop.matches(":popover-open");
						btn.click();
						const afterClick = pop.matches(":popover-open");
						const popRect = pop.getBoundingClientRect();
						const sw = document.documentElement.scrollWidth;
						const vw = document.documentElement.clientWidth;
						const link = pop.querySelector("a[data-term-glossary-link]");
						const linkHref = link ? link.getAttribute("href") : null;
						const linkText = link ? link.textContent.trim() : null;
						const bridgeSvgs = [...document.querySelectorAll("svg[data-bridge-svg]")];
						const bridgeSvg = bridgeSvgs.find((el) => el.getBoundingClientRect().width > 0) ?? bridgeSvgs[0];
						const bridgeRect = bridgeSvg ? bridgeSvg.getBoundingClientRect() : null;
						const bridgeVbW = bridgeSvg?.viewBox?.baseVal?.width || 0;
						const bridgeScale = bridgeRect && bridgeVbW > 0 ? bridgeRect.width / bridgeVbW : 0;
						const lblEl = bridgeSvg?.querySelector(".bridge-step-lbl");
						const valEl = bridgeSvg?.querySelector(".bridge-step-val");
						const lblRenderedPx = lblEl ? parseFloat(getComputedStyle(lblEl).fontSize) * bridgeScale : 0;
						const valRenderedPx = valEl ? parseFloat(getComputedStyle(valEl).fontSize) * bridgeScale : 0;
						const bridgeDetails = document.querySelector("details[data-bridge-table-details]");
						const nonProseTriggers = [...document.querySelectorAll("[data-totals-strip] button[data-term-trigger], .eyebrow button[data-term-trigger]")];
						const minNonProseTriggerH = nonProseTriggers.length > 0
							? Math.min(...nonProseTriggers.map((el) => Math.round(el.getBoundingClientRect().height)))
							: null;
						return {
							underlineStyle: style.textDecorationStyle,
							beforeOpen,
							afterClick,
							popWidth: Math.round(popRect.width),
							popHeight: Math.round(popRect.height),
							sw,
							vw,
							linkHref,
							linkText,
							bridgeW: bridgeRect ? Math.round(bridgeRect.width) : 0,
							bridgeH: bridgeRect ? Math.round(bridgeRect.height) : 0,
							lblRenderedPx: Math.round(lblRenderedPx * 10) / 10,
							valRenderedPx: Math.round(valRenderedPx * 10) / 10,
							bridgeTableOpen: bridgeDetails ? bridgeDetails.open : null,
							minNonProseTriggerH,
						};
					})()`);
						// Dismiss with Escape via CDP keyboard event.
						await browser.send("Input.dispatchKeyEvent", {
							type: "keyDown",
							key: "Escape",
							code: "Escape",
							windowsVirtualKeyCode: 27,
						});
						await browser.send("Input.dispatchKeyEvent", {
							type: "keyUp",
							key: "Escape",
							code: "Escape",
							windowsVirtualKeyCode: 27,
						});
						const afterEsc = await browser.eval(`(() => {
						const btn = document.querySelector("button[data-term-trigger]");
						const pop = document.getElementById(btn.getAttribute("popovertarget"));
						return pop.matches(":popover-open");
					})()`);
						st.diagnostic(
							`${w}px /2026/: popover=${popRes.popWidth}x${popRes.popHeight}px open=${popRes.afterClick}->esc=${afterEsc} bridge=${popRes.bridgeW}x${popRes.bridgeH}px lbl=${popRes.lblRenderedPx}px val=${popRes.valRenderedPx}px nonProseTriggerH=${popRes.minNonProseTriggerH}px sw=${popRes.sw}/${popRes.vw}`,
						);
						assert.equal(popRes.underlineStyle, "dotted", `${w}px: Term trigger must have dotted underline`);
						assert.equal(popRes.beforeOpen, false, `${w}px: popover must start closed`);
						assert.equal(popRes.afterClick, true, `${w}px: clicking trigger must open native popover`);
						assert.equal(afterEsc, false, `${w}px: Escape must dismiss popover`);
						assert.ok(popRes.popWidth > 100 && popRes.popHeight > 40, `${w}px: open popover must be visible`);
						assert.ok(popRes.sw <= popRes.vw, `${w}px: horizontal overflow ${popRes.sw} > ${popRes.vw}`);
						assert.equal(popRes.linkText, "im Glossar");
						assert.match(popRes.linkHref ?? "", /^\/glossar\/#[a-z-]+$/);
						assert.ok(popRes.bridgeW > 180 && popRes.bridgeH > 80, `${w}px: bridge step chart must render`);
						assert.equal(popRes.bridgeTableOpen, false, `${w}px: bridge table details must start closed`);
						// review_1 F1: bridge step chart labels and amounts must stay readable on phone (>= 11 px) and desktop (>= 12 px).
						const minFontPx = w < 768 ? 11 : 12;
						if (!(popRes.lblRenderedPx >= minFontPx && popRes.valRenderedPx >= minFontPx)) {
							f1Failures.push(
								`${w}px: bridge step chart text too small (lbl=${popRes.lblRenderedPx}px, val=${popRes.valRenderedPx}px, need >= ${minFontPx}px)`,
							);
						}
						// review_1 F6: non-prose Term triggers (TotalsStrip dt / eyebrow) must meet WCAG 2.5.8 target height >= 24 px.
						if (!(popRes.minNonProseTriggerH !== null && popRes.minNonProseTriggerH >= 24)) {
							f6Failures.push(`${w}px: non-prose Term trigger height ${popRes.minNonProseTriggerH}px < 24px`);
						}
					}
					assert.deepEqual(
						[...f1Failures, ...f6Failures],
						[],
						"review_1 F1 (bridge font) & F6 (trigger target height)",
					);

					// 1b. hh-web-polish Req 10 (live Chromium fallback check): removing the @supports selector(:popover-open)
					// CSS rule simulates a browser without the Popover API — triggers and popovers hide cleanly, plain
					// glossary fallback links appear, and no term prints twice or dumps its definition inline.
					await browser.goto(`${serverAccounts.origin}/2026/`);
					const fallbackRes = await browser.eval(`(() => {
						let removedRules = 0;
						for (const sheet of [...document.styleSheets]) {
							let rules;
							try { rules = sheet.cssRules; } catch { continue; }
							for (let i = rules.length - 1; i >= 0; i--) {
								if (rules[i] instanceof CSSSupportsRule && /popover-open/.test(rules[i].conditionText)) {
									sheet.deleteRule(i);
									removedRules += 1;
								}
							}
						}
						const isVisible = (el) => {
							const cs = getComputedStyle(el);
							if (cs.display === "none" || cs.visibility === "hidden") return false;
							const r = el.getBoundingClientRect();
							return r.width > 0 && r.height > 0;
						};
						const visibleTriggers = [...document.querySelectorAll(".term-trigger")].filter(isVisible).length;
						const visiblePopovers = [...document.querySelectorAll(".term-popover")].filter(isVisible).length;
						const visibleFallbacks = [...document.querySelectorAll(".term-fallback-link")].filter(isVisible);
						const fallbackHrefs = visibleFallbacks.map((a) => a.getAttribute("href"));
						const dupInlineTerms = [...document.querySelectorAll(".term-inline")].filter((wrap) => {
							const visChildren = [...wrap.children].filter(isVisible);
							return visChildren.length > 1;
						}).length;
						return {
							removedRules,
							visibleTriggers,
							visiblePopovers,
							visibleFallbackCount: visibleFallbacks.length,
							fallbackHrefs,
							dupInlineTerms,
						};
					})()`);
					st.diagnostic(
						`Req 10 no-Popover simulation: removedRules=${fallbackRes.removedRules} triggers=${fallbackRes.visibleTriggers} popovers=${fallbackRes.visiblePopovers} fallbacks=${fallbackRes.visibleFallbackCount} dupInline=${fallbackRes.dupInlineTerms}`,
					);
					assert.ok(
						fallbackRes.removedRules >= 1,
						"Req 10: expected @supports selector(:popover-open) rule in stylesheet",
					);
					assert.equal(fallbackRes.visibleTriggers, 0, "Req 10: triggers must hide without Popover API");
					assert.equal(
						fallbackRes.visiblePopovers,
						0,
						"Req 10: popovers must hide without Popover API (no inline dump)",
					);
					assert.ok(fallbackRes.visibleFallbackCount >= 1, "Req 10: plain glossary fallback links must appear");
					for (const href of fallbackRes.fallbackHrefs) {
						assert.match(
							href ?? "",
							/^\/glossar\/#[a-z-]+$/,
							`Req 10: fallback link must point to glossary anchor, got ${href}`,
						);
					}
					assert.equal(fallbackRes.dupInlineTerms, 0, "Req 10: no .term-inline may show more than one visible child");

					// 2. Unit page at 375 px: empty-row pure-CSS fold + table caption fixed outside horizontal scroller.
					await browser.setViewport(375, 812);
					await browser.goto(`${serverSynth.origin}/2026/einheit/produktbudget-11101/`);
					const unitRes = await browser.eval(`(() => {
					const emptyRows = [...document.querySelectorAll('tr[data-empty-row="true"]')];
					const hiddenBefore = emptyRows.map((r) => getComputedStyle(r).display);
					const checkbox = document.querySelector("input[data-empty-rows-input]");
					checkbox.click();
					const shownAfter = emptyRows.map((r) => getComputedStyle(r).display);
					const wrap = document.querySelector(".table-wrap");
					const cap = document.querySelector("[data-table-caption]");
					const capLeftBefore = Math.round(cap.getBoundingClientRect().left);
					const capWidth = Math.round(cap.getBoundingClientRect().width);
					if (wrap) wrap.scrollLeft = 180;
					const capLeftAfter = Math.round(cap.getBoundingClientRect().left);
					return {
						emptyCount: emptyRows.length,
						hiddenBefore,
						shownAfter,
						capLeftBefore,
						capLeftAfter,
						capWidth,
						sw: document.documentElement.scrollWidth,
						vw: document.documentElement.clientWidth,
					};
				})()`);
					st.diagnostic(
						`375px unit: emptyRows=${unitRes.emptyCount} display=${unitRes.hiddenBefore[0]}->${unitRes.shownAfter[0]} capLeft=${unitRes.capLeftBefore}->${unitRes.capLeftAfter} capW=${unitRes.capWidth} sw=${unitRes.sw}/${unitRes.vw}`,
					);
					assert.equal(unitRes.emptyCount, 2, "expected 2 synthetic empty rows");
					assert.deepEqual(unitRes.hiddenBefore, ["none", "none"], "empty rows must be hidden initially");
					assert.deepEqual(unitRes.shownAfter, ["table-row", "table-row"], "empty rows must expand when toggled");
					assert.equal(unitRes.capLeftBefore, unitRes.capLeftAfter, "table caption must not scroll with .table-wrap");
					assert.ok(unitRes.capWidth <= 375, "table caption width must stay within 375 px viewport");
					assert.ok(unitRes.sw <= unitRes.vw, `unit 375px overflow: ${unitRes.sw} > ${unitRes.vw}`);

					// 3. /daten/ at 375 px: single documents table, captions outside scrollers, zero overflow.
					await browser.goto(`${serverAccounts.origin}/daten/`);
					const dataRes = await browser.eval(`(() => {
					const wraps = [...document.querySelectorAll(".years-table-wrap")];
					const caps = [...document.querySelectorAll("[data-table-caption]")];
					const before = caps.map((c) => Math.round(c.getBoundingClientRect().left));
					for (const w of wraps) w.scrollLeft = 200;
					const after = caps.map((c) => Math.round(c.getBoundingClientRect().left));
					const maxCapW = Math.max(...caps.map((c) => Math.round(c.getBoundingClientRect().width)));
					return {
						capCount: caps.length,
						before,
						after,
						maxCapW,
						sw: document.documentElement.scrollWidth,
						vw: document.documentElement.clientWidth,
					};
				})()`);
					st.diagnostic(
						`375px /daten/: captions=${dataRes.capCount} maxCapW=${dataRes.maxCapW}px sw=${dataRes.sw}/${dataRes.vw}`,
					);
					assert.ok(dataRes.capCount >= 2, "/daten/ must render outside table captions");
					assert.deepEqual(dataRes.before, dataRes.after, "/daten/ table captions must not scroll horizontally");
					assert.ok(dataRes.maxCapW <= 375, "/daten/ table caption width must fit 375 px viewport");
					assert.ok(dataRes.sw <= dataRes.vw, `/daten/ 375px overflow: ${dataRes.sw} > ${dataRes.vw}`);
				} finally {
					await browser.close();
					await serverSynth.close();
					await serverAccounts.close();
				}
			},
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("hh-web-polish Req 10 (unit): Term without Popover API stays a plain glossary link and prints nothing inline", async () => {
	const termSrc = await readFile(path.join(pkgRoot, "src/components/Term.svelte"), "utf8");
	const supportsIdx = termSrc.indexOf("@supports selector(:popover-open)");
	assert.ok(supportsIdx > 0, "Term.svelte must gate Popover UI with @supports selector(:popover-open)");
	const defaultCss = termSrc.slice(termSrc.indexOf("<style>"), supportsIdx);
	const enhancedCss = termSrc.slice(supportsIdx);

	// Default CSS (no Popover API): hide trigger button and popover panel, show plain fallback glossary link.
	assert.match(defaultCss, /\.term-trigger\s*\{[^}]*display\s*:\s*none/s, "default CSS must hide .term-trigger");
	assert.match(defaultCss, /\.term-popover\s*\{[^}]*display\s*:\s*none/s, "default CSS must hide .term-popover");
	assert.match(
		defaultCss,
		/\.term-fallback-link\s*\{[^}]*display\s*:\s*inline/s,
		"default CSS must display .term-fallback-link inline",
	);

	// Enhanced CSS (Popover API supported): swap trigger button in, hide fallback link, show open popover.
	assert.match(enhancedCss, /\.term-trigger\s*\{[^}]*display\s*:\s*inline/s);
	assert.match(enhancedCss, /\.term-fallback-link\s*\{[^}]*display\s*:\s*none/s);
	assert.match(enhancedCss, /\.term-popover:popover-open\s*\{[^}]*display\s*:\s*grid/s);

	// Rendered HTML contains plain fallback <a> pointing straight to the glossary anchor.
	const termUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/Term.svelte"));
	const Term = (await import(termUrl)).default;
	const tracker = createSectionTermTracker("de", "fallback-check");
	const segs = annotateTextWithTerms("Im Ergebnisplan stehen laufende Ausgaben.", tracker);
	const termSeg = segs.find((s) => s.kind === "term");
	assert.ok(termSeg, "expected Ergebnisplan term match");
	const { body } = render(Term, { props: { data: termSeg.term } });
	assert.match(
		body,
		new RegExp(
			`<a\\b[^>]*class="term-fallback-link[^"]*"[^>]*href="${glossaryAnchor("de", "ergebnisplan")}"[^>]*>Ergebnisplan<\\/a>`,
		),
		"Term must emit a plain fallback link to its glossary anchor",
	);
});

test("Concept doc docs/ideas/haushalt-portal.md documents Term popovers, bridge step chart, empty-row fold, /daten/ table and U+2212", async () => {
	const doc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	assert.match(doc, /popover="auto"/, "concept doc must document native popover='auto'");
	assert.match(doc, /U\+2212/, "concept doc must document true minus U+2212");
	assert.match(doc, /step chart/i, "concept doc must document bridge step chart");
	assert.match(doc, /Auch leere Zeilen zeigen/i, "concept doc must document empty-row fold");
	assert.match(doc, /auch erreichbar über/i, "concept doc must document compact secondary unit trail");
	assert.match(doc, /SHA-256/, "concept doc must document SHA-256 fold on /daten/");
});
