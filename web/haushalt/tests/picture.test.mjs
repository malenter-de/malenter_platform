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
import { existsSync } from "node:fs";
import { mkdir, mkdtemp, readdir, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { compile } from "svelte/compiler";
import { render } from "svelte/server";
import { indexLensTree } from "../src/lib/budget.ts";
import { prepareLevelExplorer, shortenRingLabel } from "../src/lib/view-helpers.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");

function runAstroBuild(apiDir, outDir) {
	buildSiteToOutDir(apiDir, outDir);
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

	// Two-line labels that fit beside the ring stay uncut; only very long labels truncate strictly at a word boundary.
	assert.equal(shortenRingLabel("Allgemeine Finanzwirtschaft"), "Allgemeine Finanzwirtschaft");
	const longShort = shortenRingLabel(
		"Allgemeine Finanzwirtschaft, Steuern, Zuweisungen und allgemeine Umlagen im Gesamthaushalt",
	);
	assert.doesNotMatch(longShort, /[\p{L}\p{N}]…$/u, `must not cut mid-word: "${longShort}"`);
	assert.ok(longShort.length <= 54, `expected compact two-line label, got "${longShort}"`);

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

	// Req 4 & 8: shared global.css defines @view-transition on/off under prefers-reduced-motion: reduce,
	// and haushalt's global.css defines #bild scroll-margin-top and view-transition-name on/off.
	const sharedGlobalCss = await readFile(path.resolve(pkgRoot, "../_shared/src/styles/global.css"), "utf8");
	const globalCss = await readFile(path.join(pkgRoot, "src/styles/global.css"), "utf8");
	assert.match(sharedGlobalCss, /@view-transition\s*\{[^}]*navigation\s*:\s*auto\s*;/s);
	assert.match(globalCss, /#bild\s*\{[^}]*scroll-margin-top\s*:/s);
	assert.match(globalCss, /#bild\s*\{[^}]*view-transition-name\s*:\s*budget-picture\s*;/s);
	const sharedReducedMatch = sharedGlobalCss.match(
		/@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)\s*\{([\s\S]*?)\n\}/,
	);
	assert.ok(sharedReducedMatch, "shared global.css must have @media (prefers-reduced-motion: reduce)");
	assert.match(sharedReducedMatch[1], /@view-transition\s*\{[^}]*navigation\s*:\s*none\s*;/s);
	const reducedMatch = globalCss.match(/@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)\s*\{([\s\S]*?)\n\}/);
	assert.ok(reducedMatch, "global.css must have @media (prefers-reduced-motion: reduce)");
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
		/Bars replace the ring on demand/i,
		"Req 10 / hh-ui-ring Req 3: Rule 3 must state bars replace the ring on demand",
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

		// Req 2 & 3 CSS: pure CSS :has() switch hides .pics, reveals bar track at height >= 1rem, shows scaled bar, puts amount at bar's end.
		// Svelte inserts :where(.svelte-...) between [value=bars] and :checked.
		const barsHas = String.raw`:has\(input\[value=["']?bars["']?\](?::where\([^)]+\))?:checked\)`;
		assert.match(allCss, new RegExp(`${barsHas}[^{]*\\.pics[^{]*\\{[^}]*display\\s*:\\s*none`, "i"));
		assert.match(
			allCss,
			new RegExp(`${barsHas}[^{]*\\.bar-track-wrap[^{]*\\{[^}]*height\\s*:\\s*(?:1(?:\\.\\d+)?|[2-9])rem`, "i"),
		);
		assert.match(allCss, new RegExp(`${barsHas}[^{]*\\.bar-track-wrap[^{]*\\{[^}]*display\\s*:\\s*block`, "i"));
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
				/<legend\b[^>]*class="sr-only[^"]*"[^>]*>[\s\S]+?<\/legend>/i,
				`${locale} picture switch legend must be screen-reader-only (no visible "Form" word, hh-ui-ring Req 3)`,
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

			const unitDesktopSvg =
				picSec.match(/<svg\b[^>]*class="ring-svg ring-svg-desktop[^"]*"[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? "";
			const segKeys = [...unitDesktopSvg.matchAll(/data-ring-segment="([^"]+)"/g)].map((m) => m[1]);
			const ringLabels = [
				...unitDesktopSvg.matchAll(/<text\b[^>]*data-ring-label="(full|number)"[^>]*>([\s\S]*?)<\/text>/gi),
			];
			assert.equal(ringLabels.length, segKeys.length, `${rel}: every ring segment must have one label`);

			const rowPctBySeg = new Map();
			for (const li of picSec.matchAll(/<li\b[^>]*data-seg="([^"]+)"[^>]*>([\s\S]*?)<\/li>/gi)) {
				const seg = li[1];
				const shareMatch = li[2].match(/<span\b[^>]*class="bar-share[^"]*"[^>]*>([^<]+)<\/span>/i);
				if (shareMatch && !rowPctBySeg.has(seg)) {
					rowPctBySeg.set(seg, parsePct(shareMatch[1]));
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
				code = code.replace(/(from\s+)["'](\.[^"']+\.ts)["']/g, (_, from, relSpec) => {
					const target = path.resolve(path.dirname(abs), relSpec);
					return `${from}${JSON.stringify(pathToFileURL(target).href)}`;
				});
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
			const termUrl = await loadSvelteComponent("src/components/Term.svelte");
			const barRowUrl = await loadSvelteComponent("src/components/BarRow.svelte", {
				"./Term.svelte": termUrl,
			});
			const perResidentUrl = await loadSvelteComponent("src/components/PerResidentAmount.svelte");
			const explorerUrl = await loadSvelteComponent("src/components/LevelExplorer.svelte", {
				"./BarRow.svelte": barRowUrl,
				"./PerResidentAmount.svelte": perResidentUrl,
				"./Term.svelte": termUrl,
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
			// Room-first on desktop (Session S2): 3 slices with free space show all 3 full names,
			// while the narrow phone ring (< 5.6 % arcs) carries 1-based list positions ["2", "3"]
			// synced to their list rows.
			const ssrDesktop =
				body.match(/<svg\b[^>]*class="ring-svg ring-svg-desktop[^"]*"[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? "";
			const ssrNarrow =
				body.match(/<svg\b[^>]*class="ring-svg ring-svg-narrow[^"]*"[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? "";
			const ssrDesktopFull = [
				...ssrDesktop.matchAll(/<text\b[^>]*data-ring-label="full"[^>]*>([\s\S]*?)<\/text>/gi),
			].map((m) =>
				m[1]
					.replace(/<[^>]+>/g, " ")
					.replace(/\s+/g, " ")
					.trim(),
			);
			assert.equal(ssrDesktopFull.length, 3, `S2: uncrowded 3-slice desktop ring keeps all 3 full labels`);
			const ssrNarrowNums = [
				...ssrNarrow.matchAll(/<text\b[^>]*data-ring-label="number"[^>]*>\s*(\d+)\s*<\/text>/gi),
			].map((m) => m[1]);
			const ssrRowNums = [...body.matchAll(/<span\b[^>]*data-bar-num[^>]*>\s*(\d+)\s*<\/span>/gi)].map((m) => m[1]);
			assert.deepEqual(
				ssrNarrowNums,
				["2", "3"],
				"Req 5: segments < 5.6 % carry their 1-based list position on the narrow ring",
			);
			assert.deepEqual(ssrRowNums, ["2", "3"], "Req 5: matching 1-based list positions stand before their list rows");

			// Six-segment case (like an income overview with 5 wide segments and a narrow 6th):
			// the narrow 6th segment shows "6" on the narrow ring (never a stray "1") synced to its row.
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
			const sixNarrow =
				sixBody.match(/<svg\b[^>]*class="ring-svg ring-svg-narrow[^"]*"[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? "";
			const sixRingNums = [
				...sixNarrow.matchAll(/<text\b[^>]*data-ring-label="number"[^>]*>\s*(\d+)\s*<\/text>/gi),
			].map((m) => m[1]);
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

			const server = await startDistServer(distDir, (html, urlObj) => {
				const mode = urlObj.searchParams.get("probe");
				if (mode === "nojs") {
					// Review 2 L1: strip every built <script> (ThemeScript) so only pure CSS :has() can drive bars mode.
					return html.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "");
				}
				if (mode === "prepaint") {
					// Seed localStorage before ThemeScript runs, then measure .pics display inline
					// before DOMContentLoaded fires to verify zero pre-paint flash of ring mode (L2).
					return html
						.replace("<script>", '<script>localStorage.setItem("picture","bars");</script><script>')
						.replace(
							'<div class="explorer-list',
							'<script>window.__prePaintPics=getComputedStyle(document.querySelector(".pics")).display;</script><div class="explorer-list',
						);
				}
				return html;
			});
			const browser = await launchCdpBrowser(chromeBin);
			try {
				await browser.setViewport(375, 900);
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
					await browser.goto(`${server.origin}${route}`);
					const m = await browser.eval(`(() => {
						const swRing = document.documentElement.scrollWidth;
						const vw = document.documentElement.clientWidth;
						let minEff = 999;
						let parentEff = 999;
						let clipped = 0;
						const svg = [...document.querySelectorAll(".ring-svg")].find((s) => s.getBoundingClientRect().width > 0);
						if (svg) {
							const sr = svg.getBoundingClientRect();
							const vb = svg.viewBox.baseVal;
							const scale = vb && vb.width ? sr.width / vb.width : 1;
							for (const el of svg.querySelectorAll(".ring-label-name,.ring-label-pct,.ring-label-num")) {
								const ef = parseFloat(getComputedStyle(el).fontSize) * scale;
								if (ef < minEff) minEff = ef;
							}
							for (const t of svg.querySelectorAll("text[data-ring-label]")) {
								const r = t.getBoundingClientRect();
								if (
									r.width > 0 &&
									(r.left < sr.left - 2 || r.right > sr.right + 2 || r.top < sr.top - 2 || r.bottom > sr.bottom + 2)
								) {
									clipped++;
								}
							}
							const par = document.querySelector(".rc-parent");
							if (par) parentEff = parseFloat(getComputedStyle(par).fontSize);
						}
						const barsRadio = document.querySelector('input[type="radio"][value="bars"]');
						let swBars = swRing;
						let picsDisplay = "";
						let barH = 0;
						let listW = 0;
						let wrapW = 0;
						let sameLine = 1;
						let strayRing = "";
						let markVis = 1;
						if (barsRadio) {
							barsRadio.click();
							barsRadio.dispatchEvent(new Event("change", { bubbles: true }));
							swBars = document.documentElement.scrollWidth;
							const pics = document.querySelector(".pics");
							picsDisplay = pics ? getComputedStyle(pics).display : "";
							const track = document.querySelector(".bar-track-wrap");
							const vals = document.querySelector(".bar-values");
							const tr = track ? track.getBoundingClientRect() : null;
							const vr = vals ? vals.getBoundingClientRect() : null;
							barH = tr ? Math.round(tr.height) : 0;
							sameLine =
								tr &&
								vr &&
								Math.abs(tr.top + tr.height / 2 - (vr.top + vr.height / 2)) <= 12 &&
								vr.left >= tr.right - 2
									? 1
									: 0;
							const list = document.querySelector(".explorer-list");
							listW = list ? Math.round(list.getBoundingClientRect().width) : 0;
							const exp = document.querySelector("[data-level-explorer]");
							wrapW = exp ? Math.round(exp.getBoundingClientRect().width) : 0;
							const listText = list ? list.innerText : "";
							const rm = listText.match(/\\b(?:Ring|Grafik|chart)\\b|Übrige|“Other”/i);
							strayRing = rm ? rm[0] : "";
							const marks = [...document.querySelectorAll(".bar-mark")];
							markVis =
								marks.length > 0 &&
								marks.every((el) => {
									const r = el.getBoundingClientRect();
									return getComputedStyle(el).display !== "none" && r.width >= 10 && r.height >= 10;
								})
									? 1
									: 0;
							localStorage.removeItem("picture");
						}
						return { vw, swRing, swBars, picsDisplay, barH, listW, wrapW, sameLine, minEff, parentEff, clipped, markVis, strayRing };
					})()`);
					assert.equal(m.vw, 375, `${route}: Chromium viewport clientWidth must be 375 px, got ${m.vw}`);
					assert.ok(m.swRing <= m.vw, `${route}: ring mode overflows 375 px (${m.swRing} > ${m.vw})`);
					assert.ok(m.swBars <= m.vw, `${route}: bars mode overflows 375 px (${m.swBars} > ${m.vw})`);
					if (!route.startsWith("/verlauf/")) {
						assert.equal(m.picsDisplay, "none", `${route}: bars mode must hide .pics`);
						assert.ok(m.barH >= 16, `${route}: bars mode bar height must be >= 1 rem (16 px), got ${m.barH} px`);
						assert.ok(
							Math.abs(m.listW - m.wrapW) <= 2,
							`${route}: bars mode list width (${m.listW}) must fill explorer width (${m.wrapW})`,
						);
						assert.equal(m.sameLine, 1, `${route}: bars mode amount/share must sit on the bar's line`);
						assert.equal(
							m.markVis,
							1,
							`${route}: hh-web-colours-2 Req 3: every row in bar mode must keep a visible .bar-mark swatch beside its name`,
						);
						assert.ok(
							m.minEff >= 10,
							`${route}: Review 2 M1: ring label effective font size at 375 px must be >= 10 px, got ${m.minEff.toFixed(1)} px`,
						);
						assert.ok(
							m.parentEff >= 10,
							`${route}: Review 2 M1: ring centre parent link font size at 375 px must be >= 10 px, got ${m.parentEff.toFixed(1)} px`,
						);
						assert.equal(m.clipped, 0, `${route}: Review 2 M1: ${m.clipped} ring labels clipped outside SVG viewBox`);
						assert.equal(
							m.strayRing,
							"",
							`${route}: Review 2 L4: bars mode must not leave visible text pointing at hidden ring (found "${m.strayRing}")`,
						);
					}
				}

				// Review 3 M1 (Chromium CDP): audit EVERY built page with a .ring-svg at 375 px and 320 px for
				// zero label-to-label overlap, zero label-to-ring collision, zero clipping, >= 10 px font,
				// zero centre truncation, and zero mid-word breaks in list names.
				const ringRoutes = [...allHtmlMap.entries()]
					.filter(([, html]) => html.includes('class="ring-svg'))
					.map(([r]) => (r === "index.html" ? "/" : `/${r.replace(/\/index\.html$/, "/")}`))
					.sort();

				const auditFailures = [];
				let auditChecked = 0;

				const checkCentreExpr = (route, wLabel) => `(() => {
					const route = ${JSON.stringify(route)};
					const wLabel = ${JSON.stringify(wLabel)};
					const failures = [];
					const curSvg = [...document.querySelectorAll(".ring-svg")].find((s) => s.getBoundingClientRect().width > 0);
					const centre = document.querySelector(".ring-centre");
					if (!curSvg || !centre) return failures;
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
							const lblFs = parseFloat(getComputedStyle(lbl).fontSize);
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
					return failures;
				})()`;

				for (const route of ringRoutes) {
					await browser.setViewport(375, 900);
					await browser.goto(`${server.origin}${route}`);
					const res375 = await browser.eval(`(() => {
						const route = ${JSON.stringify(route)};
						const svg = [...document.querySelectorAll(".ring-svg")].find((s) => s.getBoundingClientRect().width > 0);
						if (!svg) return { checked: false, failures: [] };
						const failures = [];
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
							onBand: el.classList.contains("ring-label-narrow-pct"),
							rect: el.getBoundingClientRect(),
						}));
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
						for (const item of boxes) {
							const r = item.rect;
							if (r.width <= 0) continue;
							if (r.left < sr.left - 1.5 || r.right > sr.right + 1.5 || r.top < sr.top - 1.5 || r.bottom > sr.bottom + 1.5) {
								failures.push(route + ": clip [" + item.text + "]");
							}
							if (!item.onBand) {
								const nearX = Math.max(r.left, Math.min(cx, r.right));
								const nearY = Math.max(r.top, Math.min(cy, r.bottom));
								const dist = Math.hypot(nearX - cx, nearY - cy);
								if (dist < ringR + 1) {
									failures.push(route + ": ring-touch [" + item.text + "] (dist=" + dist.toFixed(1) + " < r=" + ringR.toFixed(1) + ")");
								}
							}
						}
						for (const el of svg.querySelectorAll(".ring-label-name,.ring-label-pct,.ring-label-num")) {
							const ef = parseFloat(getComputedStyle(el).fontSize) * scaleX;
							if (ef < 10) {
								failures.push(route + ": small-font " + ef.toFixed(1) + "px");
								break;
							}
						}
						for (const el of document.querySelectorAll(".bar-link,.bar-name")) {
							const walker = document.createTreeWalker(el, 4 /* SHOW_TEXT */);
							let node;
							while ((node = walker.nextNode())) {
								const text = node.nodeValue || "";
								for (const wm of text.matchAll(/[^\\s-]+/g)) {
									if (wm[0].length < 4) continue;
									const range = document.createRange();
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
						failures.push(...${checkCentreExpr(route, "375")});
						return { checked: true, failures };
					})()`);
					if (!res375.checked) continue;
					auditChecked++;
					auditFailures.push(...res375.failures);
					await browser.setViewport(320, 900);
					auditFailures.push(...(await browser.eval(checkCentreExpr(route, "320"))));
				}
				assert.ok(auditChecked >= 50, `expected >= 50 built ring pages audited, got ${auditChecked}`);
				assert.equal(
					auditFailures.length,
					0,
					`Review 3 M1: ${auditFailures.length} ring label collisions/touches across ${auditChecked} pages:\n${auditFailures.join("\n")}`,
				);

				// Review 2 L1 (Chromium CDP): strip ThemeScript completely so only CSS :has() switches to bars mode.
				await browser.setViewport(375, 900);
				await browser.goto(`${server.origin}/2026/aufgabe/group-2-1/?probe=nojs`);
				const noJs = await browser.eval(`(() => {
					const trackBefore = getComputedStyle(document.querySelector(".bar-track-wrap")).display;
					const r = document.querySelector('input[type="radio"][value="bars"]');
					r.click();
					return {
						trackBefore,
						attr: document.documentElement.dataset.picture || "none",
						pics: getComputedStyle(document.querySelector(".pics")).display,
						barH: Math.round(document.querySelector(".bar-track-wrap").getBoundingClientRect().height),
						sc: getComputedStyle(document.querySelector(".bar-fill-scaled")).display,
						hasShareBar: Boolean(document.querySelector(".bar-fill-share")),
					};
				})()`);
				assert.equal(
					noJs.trackBefore,
					"none",
					`hh-ui-ring Req 2: ring form must hide .bar-track-wrap, got "${noJs.trackBefore}"`,
				);
				assert.equal(noJs.hasShareBar, false, "hh-ui-ring Req 2: .bar-fill-share must be absent");
				assert.equal(noJs.attr, "none", `L1: no-JS probe must not set html[data-picture], got "${noJs.attr}"`);
				assert.equal(noJs.pics, "none", `L1: CSS :has() without JS must hide .pics, got "${noJs.pics}"`);
				assert.ok(noJs.barH >= 16, `L1: CSS :has() bar height must be >= 16 px, got ${noJs.barH} px`);
				assert.notEqual(noJs.sc, "none", `L1: CSS :has() must show .bar-fill-scaled, got "${noJs.sc}"`);

				// Review 1 L2 (Chromium CDP): with stored picture=bars, .pics must already be display:none
				// during parsing BEFORE DOMContentLoaded fires (zero flash of ring mode).
				await browser.goto(`${server.origin}/2026/?probe=prepaint`);
				const pre = await browser.eval(`(() => {
					const out = {
						pics: window.__prePaintPics,
						attr: document.documentElement.dataset.picture,
					};
					localStorage.removeItem("picture");
					return out;
				})()`);
				assert.equal(pre.pics, "none", `L2: .pics must be hidden before DOMContentLoaded, got "${pre.pics}"`);
				assert.equal(pre.attr, "bars", `L2: html[data-picture] must be "bars" in <head>, got "${pre.attr}"`);
			} finally {
				await browser.close();
				await server.close();
			}
		});
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});
