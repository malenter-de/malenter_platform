// Verification of hh-web-picture (Requirements 1–11):
// 1. One component for start page and levels (BudgetRingList.svelte removed).
// 2. Radio group "Darstellung" ("Kreis"/"Balken"; EN "Display": "Ring"/"Bars"), CSS :has() without JS, localStorage persistence.
// 3. Bars mode: ring hidden, list full width, bars scaled to largest value, bar height >= 1 rem, amount at bar's end, no 375 px overflow.
// 4. Every link to a part ends in #bild, #bild exists on every target page and carries scroll-margin-top.
// 5. Ring centre links to parent ("↑ {parent}"), outer ring slices link to siblings, "Übrige"/"Other" jumps to #rest.
// 6. Segments >= 5.6 % carry short name + percentage, smaller ones carry a number also standing before their list row.
// 7. Whole list row is click area, strictly one tab stop per row.
// 8. @view-transition on, off under prefers-reduced-motion: reduce.
// 9. Unit page shows the same block by kind of expense; Explain's composition moves there.
// 10. Rule 3 in docs/ideas/haushalt-portal.md rewritten: bars are a selectable form of the same list.
// 11. YearsOverviewChart columns on start and trend pages link to the year's page or the level in that year, with visible focus.

import assert from "node:assert/strict";
import { execFile, spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdir, mkdtemp, readdir, readFile, rm } from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { compile } from "svelte/compiler";
import { render } from "svelte/server";
import { indexLensTree } from "../src/lib/budget.ts";
import { prepareLevelExplorer, shortenRingLabel } from "../src/lib/view-helpers.ts";
import { findHeadlessChrome } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");
const execFileAsync = promisify(execFile);

function runAstroBuild(apiDir, outDir) {
	const res = spawnSync(astroBin, ["build", "--outDir", outDir], {
		cwd: pkgRoot,
		env: { ...process.env, ASTRO_TELEMETRY_DISABLED: "1", HAUSHALT_API_DIR: apiDir },
		encoding: "utf8",
	});
	assert.equal(res.status, 0, `astro build failed:\n${res.stdout}\n${res.stderr}`);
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

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

test("Requirement 6 & Review 1 L1 (unit): ring short labels preserve whole words and stay pairwise distinct", () => {
	assert.equal(shortenRingLabel("Personal"), "Personal");
	assert.equal(shortenRingLabel("Schule und Kultur"), "Schule und Kultur");
	assert.equal(shortenRingLabel("Sach- und Dienstleistungen"), "Sach- und Dienstleistungen");
	assert.equal(shortenRingLabel("Abschreibungen (Wertverlust von Gebäuden und Anlagen)"), "Abschreibungen");

	// Long labels truncate strictly at a word boundary, never cutting mid-word.
	const longShort = shortenRingLabel("Allgemeine Finanzwirtschaft, Steuern und Umlagen");
	assert.doesNotMatch(longShort, /[\p{L}\p{N}]…$/u, `must not cut mid-word: "${longShort}"`);
	assert.ok(longShort.length <= 28, `expected compact label, got "${longShort}"`);

	// Siblings sharing a prefix must stay pairwise distinct in prepareLevelExplorer.
	const siblingChildren = [
		{ id: "c1", kind: "group", code: "1", name: "Kinder und Jugend", expenses: 400_000 },
		{ id: "c2", kind: "group", code: "2", name: "Kinder und Familie", expenses: 350_000 },
		{
			id: "c3",
			kind: "group",
			code: "3",
			name: "Kinder- und Jugendhilfe im Bereich Nord",
			expenses: 150_000,
		},
		{
			id: "c4",
			kind: "group",
			code: "4",
			name: "Kinder- und Jugendhilfe im Bereich Süd",
			expenses: 100_000,
		},
	];
	const parentNode = {
		id: "root",
		kind: "root",
		code: null,
		label: "Musterstadt",
		parent: null,
		figures: [{ fiscal_year: 2026, role: "plan", expenses: 1_000_000, income: 1_000_000, result: 0 }],
	};
	const nodes = [
		parentNode,
		...siblingChildren.map((c) => ({
			id: c.id,
			kind: c.kind,
			code: c.code,
			label: c.name,
			parent: "root",
			figures: [{ fiscal_year: 2026, role: "plan", expenses: c.expenses, income: 0, result: -c.expenses }],
		})),
	];
	const index = indexLensTree({
		area: { ars: "999990000000", name: "Musterstadt" },
		plan_year: 2026,
		lens: "task",
		columns: [{ fiscal_year: 2026, role: "plan" }],
		nodes,
	});
	const prepared = prepareLevelExplorer(index, parentNode, "de", 2026, "task", { fiscalYear: 2026, role: "plan" });
	const shortNames = prepared.segments.map((s) => s.shortLabel);
	assert.equal(
		new Set(shortNames).size,
		shortNames.length,
		`sibling ring short labels must be pairwise distinct, got ${JSON.stringify(shortNames)}`,
	);
	for (const s of shortNames) {
		assert.doesNotMatch(s ?? "", /[\p{L}\p{N}]…$/u, `sibling short label must not cut mid-word: "${s}"`);
	}
});

test("Requirements 1, 8, 10: BudgetRingList removed, @view-transition gated by prefers-reduced-motion, and Rule 3 rewritten", async () => {
	// Req 1: BudgetRingList.svelte is gone; Home.astro uses LevelExplorer.
	assert.equal(existsSync(path.join(pkgRoot, "src/components/BudgetRingList.svelte")), false);
	const homeSrc = await readFile(path.join(pkgRoot, "src/views/Home.astro"), "utf8");
	assert.match(homeSrc, /LevelExplorer\.svelte/, "Home.astro must import LevelExplorer.svelte");
	assert.doesNotMatch(homeSrc, /BudgetRingList/, "Home.astro must not reference BudgetRingList");

	// Req 4 & 8: global.css defines #bild scroll-margin-top, @view-transition on, and off under prefers-reduced-motion: reduce.
	const globalCss = await readFile(path.join(pkgRoot, "src/styles/global.css"), "utf8");
	assert.match(globalCss, /@view-transition\s*\{[^}]*navigation\s*:\s*auto\s*;/s);
	assert.match(globalCss, /#bild\s*\{[^}]*scroll-margin-top\s*:/s);
	assert.match(globalCss, /#bild\s*\{[^}]*view-transition-name\s*:\s*budget-picture\s*;/s);
	const reducedMatch = globalCss.match(/@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)\s*\{([\s\S]*?)\n\}/);
	assert.ok(reducedMatch, "global.css must have @media (prefers-reduced-motion: reduce)");
	assert.match(reducedMatch[1], /@view-transition\s*\{[^}]*navigation\s*:\s*none\s*;/s);
	assert.match(reducedMatch[1], /#bild\s*\{[^}]*view-transition-name\s*:\s*none\s*;/s);

	// Req 10: Rule 3 in docs/ideas/haushalt-portal.md rewritten so bars are a selectable form of the same list.
	const ideaDoc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	const rule3 = (ideaDoc.split("\n3. ")[1]?.split("\n4. ")[0] ?? "").replace(/\s+/g, " ");
	assert.doesNotMatch(
		rule3,
		/Ranked bars alone are no picture of their own/i,
		"Req 10: obsolete ban on ranked bars must be rewritten",
	);
	assert.match(
		rule3,
		/selectable form of the same list/i,
		"Req 10: Rule 3 must state bars are a selectable form of the same list",
	);
	assert.match(rule3, /#bild/, "Rule 3 must document #bild landing");
	assert.match(rule3, /@view-transition/, "Rule 3 must document @view-transition");

	// Review 1 (post-merge) L5: remove dead ringShare property in view-helpers.ts.
	const viewHelpersSrc = await readFile(path.join(pkgRoot, "src/lib/view-helpers.ts"), "utf8");
	assert.doesNotMatch(viewHelpersSrc, /\bringShare\b/, "L5: dead ringShare field must be removed from view-helpers.ts");
});

test("Requirements 1–11 (built site): unified LevelExplorer, CSS :has() bars mode, #bild/#rest/parent/sibling links, labels/numbers, unit kinds block, and clickable year chart", async (t) => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-picture-"));

	try {
		runAstroBuild(fixtureApiRoot, distDir);

		const allFiles = await collectFiles(distDir);
		const cssFiles = allFiles.filter((f) => f.endsWith(".css"));
		const htmlFiles = allFiles.filter((f) => f.endsWith(".html"));
		const allHtmlMap = new Map(
			await Promise.all(htmlFiles.map(async (rel) => [rel, await readFile(path.join(distDir, rel), "utf8")])),
		);
		const fileCss = (await Promise.all(cssFiles.map((f) => readFile(path.join(distDir, f), "utf8")))).join("\n");
		const inlineCss = [...allHtmlMap.values()]
			.flatMap((html) => [...html.matchAll(/<style\b[^>]*>([\s\S]*?)<\/style>/gi)].map((m) => m[1]))
			.join("\n");
		const allCss = `${fileCss}\n${inlineCss}`;

		// Req 2 & 3 CSS: pure CSS :has() switch hides .pics, makes grid 1fr, bar height >= 1rem, shows scaled bar, puts amount at bar's end.
		// Svelte inserts :where(.svelte-...) between [value=bars] and :checked.
		const barsHas = String.raw`:has\(input\[value=["']?bars["']?\](?::where\([^)]+\))?:checked\)`;
		assert.match(allCss, new RegExp(`${barsHas}[^{]*\\.pics[^{]*\\{[^}]*display\\s*:\\s*none`, "i"));
		assert.match(
			allCss,
			new RegExp(
				`${barsHas}[^{]*\\.explorer-grid[^{]*\\{[^}]*grid-template-columns\\s*:\\s*minmax\\(0,\\s*1fr\\)`,
				"i",
			),
		);
		assert.match(
			allCss,
			new RegExp(`${barsHas}[^{]*\\.bar-track-wrap[^{]*\\{[^}]*height\\s*:\\s*(?:1(?:\\.\\d+)?|[2-9])rem`, "i"),
		);
		assert.match(
			allCss,
			new RegExp(`${barsHas}[^{]*\\.bar-fill-scaled[^{]*\\{[^}]*display\\s*:\\s*(?:inline|block)`, "i"),
		);
		assert.match(allCss, /"track values"/, "Req 3: bars mode must place amount/values at the bar's end");
		// Req 3 structural 375 px overflow guards (when headless browser is unavailable in CI/sandbox).
		assert.match(allCss, /\.bar-row[^{]*\{[^}]*grid-template-columns\s*:\s*minmax\(0,\s*1fr\)\s+auto/i);
		assert.match(allCss, /\.bar-title[^{]*\{[^}]*overflow-wrap\s*:\s*break-word/i);
		assert.match(allCss, /\.ring-box[^{]*\{[^}]*width\s*:\s*min\(100%,/i);
		assert.match(allCss, /\.explorer-list[^{]*\{[^}]*min-width\s*:\s*0/i);
		assert.match(allCss, /\.year-col-link[^{]*:focus-visible/, "Req 11: year chart links must have visible focus CSS");

		// Req 1, 2, 4, 5, 6, 7 across start, root, sublevel (>7 children with Other), and unit pages in DE & EN.
		for (const [locale, routesSpec] of [
			[
				"de",
				{
					home: "/",
					root: "/2026/",
					area: "/2026/aufgabe/area-2/",
					group: "/2026/aufgabe/group-2-1/",
					unit: "/2026/einheit/produktbudget-11101/",
					emptyUnit: "/2026/einheit/produktbudget-11203/",
					trendRoot: "/verlauf/aufgabe/",
					trendArea: "/verlauf/aufgabe/area-2/",
					legend: "Form",
					ring: "Kreis",
					bars: "Balken",
					rootParent: "Gesamthaushalt",
				},
			],
			[
				"en",
				{
					home: "/en/",
					root: "/en/2026/",
					area: "/en/2026/task/area-2/",
					group: "/en/2026/task/group-2-1/",
					unit: "/en/2026/unit/produktbudget-11101/",
					emptyUnit: "/en/2026/unit/produktbudget-11203/",
					trendRoot: "/en/trend/task/",
					trendArea: "/en/trend/task/area-2/",
					legend: "Form",
					ring: "Ring",
					bars: "Bars",
					rootParent: "Whole budget",
				},
			],
		]) {
			// Start page uses LevelExplorer with radio group and #bild part links, no parent link.
			const homeHtml = await readFile(routeToDistFile(distDir, routesSpec.home), "utf8");
			assert.match(homeHtml, /id="bild"[^>]*data-level-explorer/);
			assert.doesNotMatch(homeHtml, /data-budget-ring-list/);
			const switchFieldset =
				homeHtml.match(/<fieldset\b[^>]*data-picture-switch[^>]*>([\s\S]*?)<\/fieldset>/i)?.[1] ?? "";
			assert.ok(switchFieldset.length > 0, `${locale} home must render <fieldset data-picture-switch>`);
			assert.match(
				switchFieldset,
				new RegExp(`<legend\\b[^>]*class="pic-switch-legend[^"]*"[^>]*>\\s*${routesSpec.legend}\\s*<\\/legend>`, "i"),
				`${locale} picture switch legend must read "${routesSpec.legend}"`,
			);
			assert.match(
				switchFieldset,
				new RegExp(
					`<input\\b[^>]*type="radio"[^>]*value="ring"[^>]*checked[^>]*>[\\s\\S]*?<span\\b[^>]*>\\s*${routesSpec.ring}\\s*<\\/span>`,
					"i",
				),
				`${locale} picture switch must render checked ring radio labelled "${routesSpec.ring}"`,
			);
			assert.match(
				switchFieldset,
				new RegExp(
					`<input\\b[^>]*type="radio"[^>]*value="bars"[^>]*>[\\s\\S]*?<span\\b[^>]*>\\s*${routesSpec.bars}\\s*<\\/span>`,
					"i",
				),
				`${locale} picture switch must render bars radio labelled "${routesSpec.bars}"`,
			);
			assert.doesNotMatch(homeHtml, /data-ring-parent/, `${locale} home has no parent link in ring centre`);
			const homeRowLinks = [...homeHtml.matchAll(/<a\b[^>]*class="bar-link[^"]*"[^>]*href="([^"]+)"/gi)].map(
				(m) => m[1],
			);
			assert.ok(homeRowLinks.length >= 3, `${locale} home has part rows`);
			for (const href of homeRowLinks) {
				assert.ok(href.endsWith("#bild"), `${locale} home part link ${href} must end in #bild`);
			}
			// Req 11 on start page: YearsOverviewChart columns link to each fiscal year page.
			const homeYearLinks = [...homeHtml.matchAll(/<a\b[^>]*class="year-col-link[^"]*"[^>]*href="([^"]+)"/gi)].map(
				(m) => m[1],
			);
			assert.ok(homeYearLinks.length >= 4, `${locale} start page year chart must link every present year`);
			assert.ok(
				homeYearLinks.includes(routesSpec.root),
				`${locale} start page year chart must link to ${routesSpec.root}`,
			);

			// Area page: parent link "↑ Gesamthaushalt" / "↑ Whole budget" -> /{year}/#bild, sibling outer-ring slices -> #bild.
			const areaHtml = await readFile(routeToDistFile(distDir, routesSpec.area), "utf8");
			assert.match(
				areaHtml,
				new RegExp(
					`<a\\b[^>]*href="${routesSpec.root.replaceAll("/", "\\/")}#bild"[^>]*data-ring-parent[^>]*>[\\s\\S]*↑[\\s\\S]*${routesSpec.rootParent}`,
				),
				`${locale} area ring centre must link to parent ${routesSpec.root}#bild with "↑ ${routesSpec.rootParent}"`,
			);
			const outerLinks = [...areaHtml.matchAll(/<a\b[^>]*href="([^"]+)"[^>]*data-outer-slice/gi)].map((m) => m[1]);
			assert.ok(outerLinks.length >= 2, `${locale} area outer ring must link to siblings`);
			for (const href of outerLinks) {
				assert.ok(href.endsWith("#bild"), `${locale} outer-ring sibling link ${href} must end in #bild`);
				assert.notEqual(href, `${routesSpec.area}#bild`, `${locale} outer-ring must not link slice to current page`);
			}

			// Group-2-1 page (9 children on a shaded level -> 5 unique shades + Other (4), Other jumps to #rest).
			const groupHtml = await readFile(routeToDistFile(distDir, routesSpec.group), "utf8");
			assert.match(groupHtml, /<a\b[^>]*href="#rest"[^>]*data-ring-segment="other"/, `${locale} Other jumps to #rest`);
			assert.match(groupHtml, /<li\b[^>]*id="rest"[^>]*data-seg="other"/, `${locale} first Other row has id="rest"`);
			const smallRingNums = [
				...groupHtml.matchAll(/<text\b[^>]*data-ring-label="number"[^>]*>\s*(\d+)\s*<\/text>/gi),
			].map((m) => m[1]);
			const smallRowNums = [...groupHtml.matchAll(/<span\b[^>]*data-bar-num[^>]*>\s*(\d+)\s*<\/span>/gi)].map(
				(m) => m[1],
			);
			for (const n of smallRingNums) {
				assert.ok(smallRowNums.includes(n), `${locale} small ring number ${n} must stand before its list row`);
			}
			// Largest reported bar in group-2-1 scales to width="100" in bar-fill-scaled.
			assert.match(
				groupHtml,
				/<rect\b[^>]*class="bar-fill bar-fill-scaled[^"]*"[^>]*width="100"/,
				`${locale} largest row in bars mode must scale to width 100`,
			);
			// Every row in group-2-1 ends in #bild and has strictly 1 link.
			for (const li of groupHtml.matchAll(/<li\b[^>]*data-seg="[^"]+"[^>]*>([\s\S]*?)<\/li>/gi)) {
				const rowAnchors = [...li[1].matchAll(/<a\b[^>]*href="([^"]+)"/gi)].map((m) => m[1]);
				assert.equal(rowAnchors.length, 1, `${locale} each BarRow must hold strictly one link (one tab stop)`);
				assert.ok(rowAnchors[0].endsWith("#bild"), `${locale} BarRow link ${rowAnchors[0]} must end in #bild`);
			}

			// Unit page (Req 9): renders LevelExplorer by kind of expense with parent link, outer ring, no row links, and no Explain composition.
			const unitHtml = await readFile(routeToDistFile(distDir, routesSpec.unit), "utf8");
			const unitPic = unitHtml.match(/<section\b[^>]*data-unit-picture-section[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
			assert.ok(unitPic.length > 0, `${locale} unit page must have data-unit-picture-section`);
			assert.match(
				unitPic,
				/id="bild"[^>]*data-level-explorer/,
				`${locale} unit page renders LevelExplorer with #bild`,
			);
			assert.match(unitPic, /data-ring-parent/, `${locale} unit page ring centre links up to parent`);
			assert.match(unitPic, /class="ring-hl\b/, `${locale} unit page shows outer context ring`);
			assert.doesNotMatch(unitPic, /class="bar-link\b/, `${locale} unit expense-kind rows must not be links`);
			assert.doesNotMatch(
				unitHtml,
				/data-explain-part="composition"/,
				`${locale} unit page must not duplicate composition inside Explain`,
			);

			// Empty unit page (11203): still carries id="bild", shows empty note, no Explain composition.
			const emptyUnitHtml = await readFile(routeToDistFile(distDir, routesSpec.emptyUnit), "utf8");
			assert.match(emptyUnitHtml, /id="bild"/, `${locale} empty unit page must carry id="bild"`);
			assert.doesNotMatch(emptyUnitHtml, /data-explain-part="composition"/);

			// Req 11: Trend pages link each present year column to the level in that year.
			const trendAreaHtml = await readFile(routeToDistFile(distDir, routesSpec.trendArea), "utf8");
			const trendLinks = [...trendAreaHtml.matchAll(/<a\b[^>]*class="year-col-link[^"]*"[^>]*href="([^"]+)"/gi)].map(
				(m) => m[1],
			);
			assert.equal(trendLinks.length, 4, `${locale} trend area chart must link all 4 present years`);
			assert.ok(trendLinks.includes(routesSpec.area), `${locale} trend area chart must link to ${routesSpec.area}`);
		}

		// Review 1 M1: on every built unit page (DE & EN), each ring segment's direct percentage
		// must match the rounded share shown in the list row of the same data-seg.
		const unitHtmlFiles = htmlFiles.filter((rel) => /(?:^|\/)(?:einheit|unit)\/[^/]+\/index\.html$/.test(rel));
		assert.ok(unitHtmlFiles.length >= 10, "expected built unit pages in DE and EN");
		const parsePct = (raw) => {
			const cleaned = raw
				.replace(/\u2212/g, "-")
				.replace(/\s|%/g, "")
				.replace(",", ".");
			return Number.parseFloat(cleaned);
		};
		for (const rel of unitHtmlFiles) {
			const html = allHtmlMap.get(rel) ?? "";
			const picSec = html.match(/<section\b[^>]*data-unit-picture-section[^>]*>([\s\S]*?)<\/section>/i)?.[1];
			if (!picSec?.includes("data-level-explorer")) continue;

			const segKeys = [...picSec.matchAll(/data-ring-segment="([^"]+)"/g)].map((m) => m[1]);
			const ringLabels = [...picSec.matchAll(/<text\b[^>]*data-ring-label="(full|number)"[^>]*>([\s\S]*?)<\/text>/gi)];
			assert.equal(ringLabels.length, segKeys.length, `${rel}: every ring segment must have one label`);

			const rowPctBySeg = new Map();
			for (const li of picSec.matchAll(/<li\b[^>]*data-seg="([^"]+)"[^>]*>([\s\S]*?)<\/li>/gi)) {
				const seg = li[1];
				const shareMatch = li[2].match(/<span\b[^>]*class="bar-share[^"]*"[^>]*>([^<]+)<\/span>/i);
				if (shareMatch && !rowPctBySeg.has(seg)) {
					rowPctBySeg.set(seg, parsePct(shareMatch[1]));
				}
				// Review 2 L5: ring-mode bar-fill-share width must use the same base as the displayed bar-share label.
				if (shareMatch && seg !== "negative") {
					const rowPct = parsePct(shareMatch[1]);
					const barMatch = li[2].match(/<rect\b[^>]*class="bar-fill bar-fill-share[^"]*"[^>]*width="([0-9.]+)"/i);
					if (rowPct > 0) {
						assert.ok(barMatch, `${rel} seg=${seg}: positive row must render bar-fill-share`);
						const barW = Number.parseFloat(barMatch[1]);
						const expectedW = Math.min(100, rowPct);
						assert.ok(
							Math.abs(barW - expectedW) <= 0.15,
							`${rel} seg=${seg}: Review 2 L5: bar-fill-share width (${barW}) disagrees with bar-share (${rowPct}%)`,
						);
					}
				}
			}

			// Review 2 L5: unit picture section must keep Explain's composition intro sentence.
			assert.match(
				picSec,
				/<p\b[^>]*data-unit-picture-intro[^>]*>[\s\S]+?<\/p>/i,
				`${rel}: Review 2 L5: unit picture section must include composition intro sentence`,
			);

			for (let i = 0; i < segKeys.length; i++) {
				const seg = segKeys[i];
				if (seg === "other") continue;
				const [_, kind, body] = ringLabels[i];
				if (kind !== "full") continue;
				const pctText =
					body.match(/<tspan\b[^>]*class="ring-label-pct[^"]*"[^>]*>([^<]+)<\/tspan>/i)?.[1] ??
					body.replace(/<[^>]+>/g, "");
				const ringPct = parsePct(pctText);
				const rowPct = rowPctBySeg.get(seg);
				assert.ok(Number.isFinite(rowPct), `${rel}: missing list share for segment ${seg}`);
				assert.equal(
					ringPct,
					Math.round(rowPct),
					`${rel} seg=${seg}: ring percentage (${ringPct}%) disagrees with list share (${rowPct}%)`,
				);
			}
		}

		// Review 1 L1: on every built page with a ring, full segment short names must be
		// pairwise distinct on that ring and never cut mid-word (e.g. "Die…").
		for (const [rel, html] of allHtmlMap) {
			if (!html.includes("data-level-explorer")) continue;
			const fullLabels = [...html.matchAll(/<text\b[^>]*data-ring-label="full"[^>]*>([\s\S]*?)<\/text>/gi)];
			const namesOnRing = [];
			for (const m of fullLabels) {
				const nameParts = [...m[1].matchAll(/<tspan\b[^>]*class="ring-label-name[^"]*"[^>]*>([^<]+)<\/tspan>/gi)].map(
					(t) => t[1].trim(),
				);
				if (nameParts.length === 0) continue;
				const combined = nameParts.join(" ");
				assert.doesNotMatch(
					combined,
					/[\p{L}\p{N}]…$/u,
					`${rel}: ring short label must not end mid-word ("${combined}")`,
				);
				namesOnRing.push(combined);
			}
			assert.equal(
				new Set(namesOnRing).size,
				namesOnRing.length,
				`${rel}: ring short labels must be pairwise distinct, got ${JSON.stringify(namesOnRing)}`,
			);
		}

		// Review 1 (post-merge) M1: on every built non-trend page, every part link inside <main>
		// outside breadcrumbs, plan/actual basis controls, and moved-refile notices — specifically
		// including .unit-detail-link on leaf-unit level pages — must end in #bild (Req 4).
		const missingBildLinks = [];
		for (const [rel, html] of allHtmlMap) {
			if (
				rel.startsWith("verlauf/") ||
				rel.startsWith("en/trend/") ||
				/^(?:en\/)?\d{4}\/(?:verzeichnis|index)\//.test(rel)
			) {
				continue;
			}
			const mainMatch = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i);
			if (!mainMatch) continue;
			const body = mainMatch[1]
				.replace(/<nav\b[^>]*data-trail[^>]*>[\s\S]*?<\/nav>/gi, "")
				.replace(/<p\b[^>]*data-trail-secondary[^>]*>[\s\S]*?<\/p>/gi, "")
				.replace(/<details\b[^>]*data-trail-details[^>]*>[\s\S]*?<\/details>/gi, "")
				.replace(/<section\b[^>]*data-control-bar[^>]*>[\s\S]*?<\/section>/gi, "")
				.replace(/<nav\b[^>]*data-basis-switch[^>]*>[\s\S]*?<\/nav>/gi, "")
				.replace(/<div\b[^>]*data-refile-moved[^>]*>[\s\S]*?<\/div>/gi, "");
			for (const m of body.matchAll(/<a\b([^>]*)>/gi)) {
				const attrs = m[1];
				const cls = attrs.match(/\bclass="([^"]*)"/i)?.[1] ?? "";
				if (
					/\bbasis-note-link\b|\bparent-link\b|\blens-tab\b/.test(cls) ||
					/\bdata-parent-link\b|\baria-current="page"/.test(attrs)
				) {
					continue;
				}
				const href = attrs.match(/\bhref="([^"]+)"/i)?.[1] ?? "";
				if (/^\/(?:en\/)?\d{4}\/(?:plan\/)?(?:aufgabe|task|amt|department|einheit|unit)\/[^/#]+\/$/.test(href)) {
					missingBildLinks.push(`${rel}: class="${cls}" href="${href}"`);
				}
			}
		}
		assert.deepEqual(
			missingBildLinks,
			[],
			`M1 (Req 4): every part link must end in #bild; found ${missingBildLinks.length} without #bild:\n${missingBildLinks.slice(0, 10).join("\n")}`,
		);

		// Req 6 (SSR): segments < 5.6 % render cross-reference numbers on both the ring and their list rows.
		{
			const loadSvelteComponent = async (relPath, extraDeps = {}) => {
				const abs = path.join(pkgRoot, relPath);
				const src = await readFile(abs, "utf8");
				const compiled = compile(src, { filename: abs, generate: "server", css: "injected" });
				let code = compiled.js.code;
				const replacements = new Map([
					["svelte/internal/server", import.meta.resolve("svelte/internal/server")],
					["d3-shape", import.meta.resolve("d3-shape")],
					["d3-scale", import.meta.resolve("d3-scale")],
					...Object.entries(extraDeps),
				]);
				for (const [spec, resolved] of replacements) {
					code = code
						.replaceAll(`'${spec}'`, JSON.stringify(resolved))
						.replaceAll(`"${spec}"`, JSON.stringify(resolved));
				}
				return `data:text/javascript;base64,${Buffer.from(code, "utf8").toString("base64")}`;
			};
			const barRowUrl = await loadSvelteComponent("src/components/BarRow.svelte");
			const explorerUrl = await loadSvelteComponent("src/components/LevelExplorer.svelte", {
				"./BarRow.svelte": barRowUrl,
			});
			const LevelExplorer = (await import(explorerUrl)).default;
			const { body } = render(LevelExplorer, {
				props: {
					pictureSwitchLegend: "Form",
					pictureRingLabel: "Kreis",
					pictureBarsLabel: "Balken",
					centreAmountShort: "1,0 Mio. €",
					centreAmountExact: "1.000.000 €",
					centreLabel: "Test",
					sumSummaryPrefix: "Summe:",
					sumSummaryAmount: "1,0 Mio. €",
					sumSummaryDetail: "(1.000.000 €)",
					rows: [
						{
							id: "r0",
							label: "Groß",
							amountShort: "930 Tsd. €",
							amountExact: "930.000 €",
							shareLabel: "93,0 %",
							share: 0.93,
							colorSlot: "2",
							colorShade: 1,
							segmentKey: "0",
						},
						{
							id: "r1",
							label: "Klein A",
							amountShort: "40 Tsd. €",
							amountExact: "40.000 €",
							shareLabel: "4,0 %",
							share: 0.04,
							colorSlot: "2",
							colorShade: 2,
							segmentKey: "1",
						},
						{
							id: "r2",
							label: "Klein B",
							amountShort: "30 Tsd. €",
							amountExact: "30.000 €",
							shareLabel: "3,0 %",
							share: 0.03,
							colorSlot: "2",
							colorShade: 3,
							segmentKey: "2",
						},
					],
					segments: [
						{
							key: "0",
							label: "Groß",
							shortLabel: "Groß",
							isOther: false,
							amountShort: "930 Tsd. €",
							amountExact: "930.000 €",
							shareLabel: "93,0 %",
							shareDirectLabel: "93 %",
							share: 0.93,
							value: 930_000,
							colorSlot: "2",
							colorShade: 1,
						},
						{
							key: "1",
							label: "Klein A",
							shortLabel: "Klein A",
							isOther: false,
							amountShort: "40 Tsd. €",
							amountExact: "40.000 €",
							shareLabel: "4,0 %",
							shareDirectLabel: "4 %",
							share: 0.04,
							value: 40_000,
							colorSlot: "2",
							colorShade: 2,
						},
						{
							key: "2",
							label: "Klein B",
							shortLabel: "Klein B",
							isOther: false,
							amountShort: "30 Tsd. €",
							amountExact: "30.000 €",
							shareLabel: "3,0 %",
							shareDirectLabel: "3 %",
							share: 0.03,
							value: 30_000,
							colorSlot: "2",
							colorShade: 3,
						},
					],
				},
			});
			const ssrRingNums = [...body.matchAll(/<text\b[^>]*data-ring-label="number"[^>]*>\s*(\d+)\s*<\/text>/gi)].map(
				(m) => m[1],
			);
			const ssrRowNums = [...body.matchAll(/<span\b[^>]*data-bar-num[^>]*>\s*(\d+)\s*<\/span>/gi)].map((m) => m[1]);
			assert.deepEqual(
				ssrRingNums,
				["2", "3"],
				"Req 5: segments < 5.6 % must carry their 1-based list position on the ring",
			);
			assert.deepEqual(
				ssrRowNums,
				["2", "3"],
				"Req 5: matching 1-based list positions must stand before their list rows",
			);

			// Six-segment case (like an income overview with 5 wide segments and a narrow 6th):
			// the narrow 6th segment must show "6", never a stray "1".
			const sixShares = [0.32, 0.24, 0.18, 0.14, 0.09, 0.03];
			const sixRows = sixShares.map((share, idx) => ({
				id: `s${idx}`,
				label: `Posten ${idx + 1}`,
				amountShort: `${Math.round(share * 1000)} Tsd. €`,
				amountExact: `${Math.round(share * 1_000_000)} €`,
				shareLabel: `${(share * 100).toFixed(1).replace(".", ",")} %`,
				share,
				colorSlot: String(idx + 1),
				segmentKey: String(idx),
			}));
			const sixSegments = sixShares.map((share, idx) => ({
				key: String(idx),
				label: `Posten ${idx + 1}`,
				shortLabel: `Posten ${idx + 1}`,
				isOther: false,
				amountShort: `${Math.round(share * 1000)} Tsd. €`,
				amountExact: `${Math.round(share * 1_000_000)} €`,
				shareLabel: `${(share * 100).toFixed(1).replace(".", ",")} %`,
				shareDirectLabel: `${Math.round(share * 100)} %`,
				share,
				value: Math.round(share * 1_000_000),
				colorSlot: String(idx + 1),
			}));
			const { body: sixBody } = render(LevelExplorer, {
				props: {
					pictureSwitchLegend: "Form",
					pictureRingLabel: "Kreis",
					pictureBarsLabel: "Balken",
					centreAmountShort: "1,0 Mio. €",
					centreAmountExact: "1.000.000 €",
					centreLabel: "Test 6",
					sumSummaryPrefix: "Summe:",
					sumSummaryAmount: "1,0 Mio. €",
					sumSummaryDetail: "(1.000.000 €)",
					rows: sixRows,
					segments: sixSegments,
				},
			});
			const sixRingNums = [...sixBody.matchAll(/<text\b[^>]*data-ring-label="number"[^>]*>\s*(\d+)\s*<\/text>/gi)].map(
				(m) => m[1],
			);
			const sixRowNums = [...sixBody.matchAll(/<span\b[^>]*data-bar-num[^>]*>\s*(\d+)\s*<\/span>/gi)].map((m) => m[1]);
			assert.deepEqual(sixRingNums, ["6"], "Req 5: narrow 6th segment must show '6', never '1'");
			assert.deepEqual(sixRowNums, ["6"], "Req 5: narrow 6th list row must show '6', matching the ring");
		}

		// Live 375 px Chromium layout check in ring & bars modes plus L2 pre-paint persistence check.
		// Missing Chromium is never silent: fails in CI and emits an explicit skipped subtest locally (L3).
		await t.test("Chromium 375 px layout and pre-paint bars persistence (Req 3, L2, L3)", async (st) => {
			const chromeBin = findHeadlessChrome();
			if (!chromeBin) {
				if (process.env.CI) {
					assert.fail("No headless Chromium binary found in CI for 375 px layout verification");
				}
				st.skip("No headless Chromium binary found; skipping live 375 px browser verification");
				return;
			}
			const MIME_TYPES = {
				".html": "text/html; charset=utf-8",
				".css": "text/css; charset=utf-8",
				".js": "text/javascript; charset=utf-8",
				".svg": "image/svg+xml",
			};
			const PROBE = `<script>addEventListener("load",()=>{const swRing=document.documentElement.scrollWidth;const vw=document.documentElement.clientWidth;let minEff=999,parentEff=999,clipped=0;const svg=document.querySelector(".ring-svg");if(svg){const sr=svg.getBoundingClientRect();const vb=svg.viewBox.baseVal;const scale=vb&&vb.width?sr.width/vb.width:1;for(const el of svg.querySelectorAll(".ring-label-name,.ring-label-pct,.ring-label-num")){const ef=parseFloat(getComputedStyle(el).fontSize)*scale;if(ef<minEff)minEff=ef;}for(const t of svg.querySelectorAll("text[data-ring-label]")){const r=t.getBoundingClientRect();if(r.width>0&&(r.left<sr.left-2||r.right>sr.right+2||r.top<sr.top-2||r.bottom>sr.bottom+2))clipped++;}const par=document.querySelector(".rc-parent");if(par)parentEff=parseFloat(getComputedStyle(par).fontSize);}const barsRadio=document.querySelector('input[type="radio"][value="bars"]');let swBars=swRing,picsDisplay="",barH=0,listW=0,wrapW=0,valSameLine=1,strayRing="",markVis=1;if(barsRadio){barsRadio.click();barsRadio.dispatchEvent(new Event("change",{bubbles:true}));swBars=document.documentElement.scrollWidth;const pics=document.querySelector(".pics");picsDisplay=pics?getComputedStyle(pics).display:"";const track=document.querySelector(".bar-track-wrap");const vals=document.querySelector(".bar-values");const tr=track?track.getBoundingClientRect():null;const vr=vals?vals.getBoundingClientRect():null;barH=tr?tr.height:0;valSameLine=tr&&vr&&Math.abs((tr.top+tr.height/2)-(vr.top+vr.height/2))<=12&&vr.left>=tr.right-2?1:0;const list=document.querySelector(".explorer-list");listW=list?list.getBoundingClientRect().width:0;const exp=document.querySelector("[data-level-explorer]");wrapW=exp?exp.getBoundingClientRect().width:0;const listText=list?list.innerText:"";const rm=listText.match(/\\b(?:Ring|Grafik|chart)\\b|Übrige|“Other”/i);strayRing=rm?rm[0]:"";const marks=[...document.querySelectorAll(".bar-mark")];markVis=marks.length>0&&marks.every((el)=>{const r=el.getBoundingClientRect();return getComputedStyle(el).display!=="none"&&r.width>=10&&r.height>=10;})?1:0;}document.title="PIC vw="+vw+" swRing="+swRing+" swBars="+swBars+" pics="+picsDisplay+" barH="+Math.round(barH)+" listW="+Math.round(listW)+" wrapW="+Math.round(wrapW)+" sameLine="+valSameLine+" minEff="+minEff.toFixed(1)+" parEff="+parentEff.toFixed(1)+" clip="+clipped+" markVis="+markVis+" stray="+strayRing;});</script>`;
			const server = http.createServer(async (req, res) => {
				try {
					const urlObj = new URL(req.url ?? "/", "http://127.0.0.1");
					if (urlObj.pathname === "/__ring-audit.html") {
						// Single-process Chromium audit across every built page with a .ring-svg at 375 px (Review 3 M1).
						const ringRoutes = [...allHtmlMap.entries()]
							.filter(([, html]) => html.includes('class="ring-svg'))
							.map(([r]) => (r === "index.html" ? "/" : `/${r.replace(/\/index\.html$/, "/")}`))
							.sort();
						const auditHtml = `<!doctype html><html><body style="margin:0"><iframe id="f" style="width:375px;height:900px;border:0"></iframe><script>
(async () => {
	const routes = ${JSON.stringify(ringRoutes)};
	const frame = document.getElementById("f");
	const failures = [];
	let checked = 0;
	for (const route of routes) {
		await new Promise((resolve) => {
			frame.onload = () => resolve();
			frame.src = route;
		});
		const doc = frame.contentDocument;
		const win = frame.contentWindow;
		const svg = doc.querySelector(".ring-svg");
		if (!svg) continue;
		checked++;
		const sr = svg.getBoundingClientRect();
		const vb = svg.viewBox.baseVal;
		const scaleX = vb && vb.width ? sr.width / vb.width : 1;
		const ringGroup = svg.querySelector("g");
		const gr = ringGroup ? ringGroup.getBoundingClientRect() : sr;
		const cx = gr.left + gr.width / 2;
		const cy = gr.top + gr.height / 2;
		const ringR = ringGroup ? Math.max(gr.width, gr.height) / 2 : 0;
		const texts = [...svg.querySelectorAll("text[data-ring-label]")];
		const boxes = texts.map((el) => ({
			text: (el.textContent || "").replace(/\\s+/g, " ").trim(),
			rect: el.getBoundingClientRect(),
		}));
		// 1. Pairwise label-to-label overlap check.
		for (let i = 0; i < boxes.length; i++) {
			for (let j = i + 1; j < boxes.length; j++) {
				const a = boxes[i].rect;
				const b = boxes[j].rect;
				if (a.width <= 0 || b.width <= 0) continue;
				const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
				const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
				if (ox > 0.5 && oy > 0.5) {
					failures.push(route + ": overlap [" + boxes[i].text + "] vs [" + boxes[j].text + "]");
				}
			}
		}
		// 2. Label-to-ring annulus collision check + viewBox clipping check.
		for (const item of boxes) {
			const r = item.rect;
			if (r.width <= 0) continue;
			if (r.left < sr.left - 1.5 || r.right > sr.right + 1.5 || r.top < sr.top - 1.5 || r.bottom > sr.bottom + 1.5) {
				failures.push(route + ": clip [" + item.text + "]");
			}
			const nearX = Math.max(r.left, Math.min(cx, r.right));
			const nearY = Math.max(r.top, Math.min(cy, r.bottom));
			const dist = Math.hypot(nearX - cx, nearY - cy);
			if (dist < ringR + 1) {
				failures.push(route + ": ring-touch [" + item.text + "] (dist=" + dist.toFixed(1) + " < r=" + ringR.toFixed(1) + ")");
			}
		}
		// 3. Minimum effective font size >= 10 px at 375 px.
		for (const el of svg.querySelectorAll(".ring-label-name,.ring-label-pct,.ring-label-num")) {
			const ef = parseFloat(win.getComputedStyle(el).fontSize) * scaleX;
			if (ef < 10) {
				failures.push(route + ": small-font " + ef.toFixed(1) + "px");
				break;
			}
		}
		// 4. Review 1 (post-merge) L3 & Review 2 Findings 1-2:
		// - ring centre content must fit strictly inside the inner hole at 375 px and 320 px;
		// - .rc-parent and .rc-lbl must NEVER be truncated (scrollWidth/scrollHeight <= clientWidth/clientHeight + 1);
		// - at 375 px, .rc-lbl font size >= 10 px and rendered ring diameter >= 48% of SVG width.
		const checkCentre = (wLabel) => {
			const curSvg = doc.querySelector(".ring-svg");
			const centre = doc.querySelector(".ring-centre");
			if (!curSvg || !centre) return;
			const curSr = curSvg.getBoundingClientRect();
			const curVb = curSvg.viewBox.baseVal;
			const curScale = curVb && curVb.width ? curSr.width / curVb.width : 1;
			const curGroup = curSvg.querySelector("g");
			const curGr = curGroup ? curGroup.getBoundingClientRect() : curSr;
			const curCx = curGr.left + curGr.width / 2;
			const curCy = curGr.top + curGr.height / 2;
			const innerRUnits = Number(curSvg.dataset.innerR) || (curSvg.closest(".ring-box-outer") ? 84 : 92);
			const innerR = innerRUnits * curScale;
			if (wLabel === "375") {
				const ringDiamRatio = curSr.width > 0 ? curGr.width / curSr.width : 0;
				if (ringDiamRatio < 0.48) {
					failures.push(route + "@375: ring-small ratio=" + ringDiamRatio.toFixed(2) + " (<0.48)");
				}
				const lbl = centre.querySelector(".rc-lbl");
				if (lbl) {
					const lblFs = parseFloat(win.getComputedStyle(lbl).fontSize);
					if (lblFs < 10) {
						failures.push(route + "@375: small-centre-lbl " + lblFs.toFixed(1) + "px");
					}
				}
			}
			if (centre.scrollHeight > centre.clientHeight + 1) {
				failures.push(route + "@" + wLabel + ": centre-scroll " + centre.scrollHeight + ">" + centre.clientHeight);
			}
			for (const child of centre.querySelectorAll(".rc-amt,.rc-lbl,.rc-parent")) {
				const r = child.getBoundingClientRect();
				if (r.width <= 0 || r.height <= 0) continue;
				if (child.scrollWidth > child.clientWidth + 1 || child.scrollHeight > child.clientHeight + 1) {
					failures.push(
						route +
							"@" +
							wLabel +
							": centre-truncated " +
							child.className +
							" (" +
							child.scrollWidth +
							"x" +
							child.scrollHeight +
							" > " +
							child.clientWidth +
							"x" +
							child.clientHeight +
							")",
					);
				}
				const maxCorner = Math.max(
					Math.hypot(r.left - curCx, r.top - curCy),
					Math.hypot(r.right - curCx, r.top - curCy),
					Math.hypot(r.left - curCx, r.bottom - curCy),
					Math.hypot(r.right - curCx, r.bottom - curCy),
				);
				if (maxCorner > innerR - 0.5) {
					failures.push(
						route + "@" + wLabel + ": centre-outside " + child.className + " (" + maxCorner.toFixed(1) + ">" + innerR.toFixed(1) + ")",
					);
				}
			}
		};
		checkCentre("375");
		// 5. Review 2 Finding 3: list-row names (.bar-link / .bar-name) must not break inside words at 375 px in ring mode.
		for (const el of doc.querySelectorAll(".bar-link,.bar-name")) {
			const walker = doc.createTreeWalker(el, 4 /* SHOW_TEXT */);
			let node;
			while ((node = walker.nextNode())) {
				const text = node.nodeValue || "";
				for (const wm of text.matchAll(/[^\\s-]+/g)) {
					if (wm[0].length < 4) continue;
					const range = doc.createRange();
					range.setStart(node, wm.index);
					range.setEnd(node, wm.index + wm[0].length);
					const rects = [...range.getClientRects()].filter((rc) => rc.width > 0 && rc.height > 0);
					const lines = [];
					for (const rc of rects) {
						if (!lines.some((y) => Math.abs(y - rc.top) <= 4)) lines.push(rc.top);
					}
					if (lines.length > 1) {
						failures.push(route + "@375: mid-word-break [" + wm[0] + "] (" + lines.length + " lines)");
					}
				}
			}
		}
		frame.style.width = "320px";
		void frame.contentDocument.body.offsetWidth;
		checkCentre("320");
		frame.style.width = "375px";
	}
	document.title = "AUDIT checked=" + checked + " fails=" + failures.length;
	const pre = document.createElement("pre");
	pre.id = "audit-log";
	pre.textContent = failures.join("\\n");
	document.body.appendChild(pre);
})();
</script></body></html>`;
						res.writeHead(200, { "content-type": "text/html; charset=utf-8" });
						res.end(auditHtml);
						return;
					}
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
						content = Buffer.from(content.toString("utf8").replace("</body>", `${PROBE}</body>`), "utf8");
					} else if (ext === ".html" && urlObj.searchParams.get("probe") === "nojs") {
						// Review 2 L1: strip every built <script> (ThemeScript) so only pure CSS :has() can drive bars mode.
						const stripped = content
							.toString("utf8")
							.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "")
							.replace(
								"</body>",
								`<script>addEventListener("load",()=>{const r=document.querySelector('input[type="radio"][value="bars"]');r.click();const pics=getComputedStyle(document.querySelector(".pics")).display;const barH=Math.round(document.querySelector(".bar-track-wrap").getBoundingClientRect().height);const sc=getComputedStyle(document.querySelector(".bar-fill-scaled")).display;const sh=getComputedStyle(document.querySelector(".bar-fill-share")).display;document.title="NOJS attr="+(document.documentElement.dataset.picture||"none")+" pics="+pics+" barH="+barH+" sc="+sc+" sh="+sh;});</script></body>`,
							);
						content = Buffer.from(stripped, "utf8");
					} else if (ext === ".html" && urlObj.searchParams.get("probe") === "prepaint") {
						// Seed localStorage before ThemeScript runs, then measure .pics display inline
						// before DOMContentLoaded fires to verify zero pre-paint flash of ring mode (L2).
						const seeded = content
							.toString("utf8")
							.replace("<script>", '<script>localStorage.setItem("picture","bars");</script><script>')
							.replace(
								'<div class="explorer-list',
								'<script>window.__prePaintPics=getComputedStyle(document.querySelector(".pics")).display;</script><div class="explorer-list',
							)
							.replace(
								"</body>",
								'<script>addEventListener("load",()=>{document.title="PREPAINT pics="+window.__prePaintPics+" attr="+document.documentElement.dataset.picture;});</script></body>',
							);
						content = Buffer.from(seeded, "utf8");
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
				const probeRoutes = [
					"/",
					"/en/",
					"/2026/",
					"/2026/aufgabe/group-2-1/",
					"/2026/einheit/produktbudget-11101/",
					"/2026/einheit/produktbudget-21103/",
					"/verlauf/aufgabe/area-2/",
				];
				for (const route of probeRoutes) {
					const url = `http://127.0.0.1:${port}${route}?probe=1`;
					const { stdout } = await execFileAsync(
						chromeBin,
						[
							"--headless",
							"--no-sandbox",
							"--hide-scrollbars",
							"--window-size=375,900",
							"--virtual-time-budget=3000",
							"--dump-dom",
							url,
						],
						{ maxBuffer: 8 * 1024 * 1024, timeout: 30000 },
					);
					const m = stdout.match(
						/<title>PIC vw=(\d+) swRing=(\d+) swBars=(\d+) pics=([^ ]*) barH=(\d+) listW=(\d+) wrapW=(\d+) sameLine=(\d) minEff=([0-9.]+) parEff=([0-9.]+) clip=(\d+) markVis=(\d) stray=([^<]*)<\/title>/,
					);
					assert.ok(m, `${route}: Chromium probe did not report metrics`);
					const vw = Number(m[1]);
					const swRing = Number(m[2]);
					const swBars = Number(m[3]);
					const picsDisplay = m[4];
					const barH = Number(m[5]);
					const listW = Number(m[6]);
					const wrapW = Number(m[7]);
					const sameLine = Number(m[8]);
					const minEff = Number(m[9]);
					const parEff = Number(m[10]);
					const clipped = Number(m[11]);
					const markVis = Number(m[12]);
					const strayRing = m[13];
					assert.ok(swRing <= vw, `${route}: ring mode overflows 375 px (${swRing} > ${vw})`);
					assert.ok(swBars <= vw, `${route}: bars mode overflows 375 px (${swBars} > ${vw})`);
					if (!route.startsWith("/verlauf/")) {
						assert.equal(picsDisplay, "none", `${route}: bars mode must hide .pics`);
						assert.ok(barH >= 16, `${route}: bars mode bar height must be >= 1 rem (16 px), got ${barH} px`);
						assert.ok(
							Math.abs(listW - wrapW) <= 2,
							`${route}: bars mode list width (${listW}) must fill explorer width (${wrapW})`,
						);
						assert.equal(sameLine, 1, `${route}: bars mode amount/share must sit on the bar's line`);
						assert.equal(
							markVis,
							1,
							`${route}: hh-web-colours-2 Req 3: every row in bar mode must keep a visible .bar-mark swatch beside its name`,
						);
						assert.ok(
							minEff >= 10,
							`${route}: Review 2 M1: ring label effective font size at 375 px must be >= 10 px, got ${minEff} px`,
						);
						assert.ok(
							parEff >= 10,
							`${route}: Review 2 M1: ring centre parent link font size at 375 px must be >= 10 px, got ${parEff} px`,
						);
						assert.equal(clipped, 0, `${route}: Review 2 M1: ${clipped} ring labels clipped outside SVG viewBox`);
						assert.equal(
							strayRing,
							"",
							`${route}: Review 2 L4: bars mode must not leave visible text pointing at hidden ring (found "${strayRing}")`,
						);
					}
				}

				// Review 3 M1 (Chromium): audit EVERY built page with a .ring-svg at 375 px for
				// zero label-to-label overlap, zero label-to-ring collision, zero clipping, and >= 10 px font.
				const auditUrl = `http://127.0.0.1:${port}/__ring-audit.html`;
				const { stdout: auditOut } = await execFileAsync(
					chromeBin,
					[
						"--headless",
						"--no-sandbox",
						"--hide-scrollbars",
						"--window-size=400,950",
						"--virtual-time-budget=20000",
						"--dump-dom",
						auditUrl,
					],
					{ maxBuffer: 16 * 1024 * 1024, timeout: 60000 },
				);
				const auditMatch = auditOut.match(/<title>AUDIT checked=(\d+) fails=(\d+)<\/title>/);
				assert.ok(auditMatch, "ring audit Chromium probe did not finish");
				const auditChecked = Number(auditMatch[1]);
				const auditFails = Number(auditMatch[2]);
				const auditLog = auditOut.match(/<pre id="audit-log">([\s\S]*?)<\/pre>/i)?.[1] ?? "";
				assert.ok(auditChecked >= 50, `expected >= 50 built ring pages audited, got ${auditChecked}`);
				assert.equal(
					auditFails,
					0,
					`Review 3 M1: ${auditFails} ring label collisions/touches across ${auditChecked} pages:\n${auditLog}`,
				);

				// Review 2 L1 (Chromium): strip ThemeScript completely so only CSS :has() switches to bars mode.
				const noJsUrl = `http://127.0.0.1:${port}/2026/aufgabe/group-2-1/?probe=nojs`;
				const { stdout: noJsOut } = await execFileAsync(
					chromeBin,
					["--headless", "--no-sandbox", "--window-size=375,900", "--virtual-time-budget=3000", "--dump-dom", noJsUrl],
					{ maxBuffer: 8 * 1024 * 1024, timeout: 30000 },
				);
				const noJsMatch = noJsOut.match(
					/<title>NOJS attr=([^ ]*) pics=([^ ]*) barH=(\d+) sc=([^ ]*) sh=([^<]*)<\/title>/,
				);
				assert.ok(noJsMatch, "no-JS Chromium probe did not report metrics");
				assert.equal(noJsMatch[1], "none", `L1: no-JS probe must not set html[data-picture], got "${noJsMatch[1]}"`);
				assert.equal(noJsMatch[2], "none", `L1: CSS :has() without JS must hide .pics, got "${noJsMatch[2]}"`);
				assert.ok(Number(noJsMatch[3]) >= 16, `L1: CSS :has() bar height must be >= 16 px, got ${noJsMatch[3]} px`);
				assert.notEqual(noJsMatch[4], "none", `L1: CSS :has() must show .bar-fill-scaled, got "${noJsMatch[4]}"`);
				assert.equal(noJsMatch[5], "none", `L1: CSS :has() must hide .bar-fill-share, got "${noJsMatch[5]}"`);

				// Review 1 L2 (Chromium): with stored picture=bars, .pics must already be display:none
				// during parsing BEFORE DOMContentLoaded fires (zero flash of ring mode).
				const preUrl = `http://127.0.0.1:${port}/2026/?probe=prepaint`;
				const { stdout: preOut } = await execFileAsync(
					chromeBin,
					["--headless", "--no-sandbox", "--window-size=375,900", "--virtual-time-budget=3000", "--dump-dom", preUrl],
					{ maxBuffer: 8 * 1024 * 1024, timeout: 30000 },
				);
				const preMatch = preOut.match(/<title>PREPAINT pics=([^ ]*) attr=([^<]*)<\/title>/);
				assert.ok(preMatch, "pre-paint Chromium probe did not report metrics");
				assert.equal(preMatch[1], "none", `L2: .pics must be hidden before DOMContentLoaded, got "${preMatch[1]}"`);
				assert.equal(preMatch[2], "bars", `L2: html[data-picture] must be "bars" in <head>, got "${preMatch[2]}"`);
			} finally {
				await new Promise((resolve) => server.close(resolve));
			}
		});
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});
