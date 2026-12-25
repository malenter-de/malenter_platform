// Red-first & end-to-end verification tests for hh-ui-addresses:
// 1. /{year}/amt/... (and /plan/ and /en/.../department/...) that show a unit
//    with the same main amounts as /{year}/einheit/... redirect directly there;
//    department root stays and links straight down; unit page shows parts,
//    comparison, supplement, corrections, and way up in department grouping.
// 2. When a department branch node shows different main amounts than its unit,
//    it stays as a content page and does NOT redirect.
// 3. Task and unit pages belonging to a topic link it from getTopics and state
//    why the amount differs.
// 4. Topic pages show plan and result side by side where both exist, and state
//    where there is no figure for a single village.
// 5. Directory, search, sitemap and llms.txt name only the remaining address,
//    and zero internal links point at any redirect.
// 6. No two built content pages show the same thing and the same main amount
//    under /amt/ and /einheit/; every former address answers with a redirect.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { copy } from "../src/copy/index.ts";
import { indexLensTree } from "../src/lib/budget.ts";
import { findTopicBacklinks } from "../src/lib/topics.ts";
import { loadAxeCoreSource } from "./helpers/axe.mjs";
import { buildSiteCached } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture");
const fixtureApiRoot = path.join(fixtureRoot, "api");
const fixtureAccountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const fixtureTaxesApiRoot = path.join(pkgRoot, "tests/fixture-taxes/api");
const fixturePopApi = path.join(fixtureRoot, "population/api");
const fixtureStatsApi = path.join(fixtureRoot, "finanzstatistik/api");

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

function routeFromHtmlRel(relPath) {
	if (relPath === "index.html") return "/";
	return `/${relPath.replace(/\/index\.html$/, "")}/`;
}

function extractRedirectTarget(html) {
	const m = html.match(/<meta\b[^>]*http-equiv="refresh"[^>]*content="0;\s*url=([^"]+)"/i);
	return m ? m[1] : null;
}

function stripTags(html) {
	return html
		.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, " ")
		.replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, " ")
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&nbsp;", " ")
		.replaceAll("\u00a0", " ")
		.replaceAll("&#39;", "'")
		.replaceAll("&apos;", "'")
		.replaceAll("&quot;", '"')
		.replaceAll("&amp;", "&")
		.replace(/\s+/g, " ")
		.trim();
}

function extractTotalsMap(html) {
	const stripMatch = html.match(/<dl\b[^>]*data-totals-strip[^>]*>([\s\S]*?)<\/dl>/i);
	if (!stripMatch) return null;
	const out = {};
	for (const m of stripMatch[1].matchAll(
		/data-totals-item="([^"]+)"[\s\S]*?(?:class="fig-amount"[^>]*title="([^"]+)"|class="fig-missing"[^>]*>([^<]+)<)/gi,
	)) {
		out[m[1]] = (m[2] ?? m[3] ?? "").replace(/\u00a0/g, " ").trim();
	}
	return out;
}

function toInternalPathname(rawHref) {
	if (!rawHref || rawHref.startsWith("#") || rawHref.startsWith("data:") || rawHref.startsWith("mailto:")) {
		return null;
	}
	if (rawHref.startsWith("/")) {
		return rawHref.split("#")[0].split("?")[0];
	}
	if (/^https?:\/\/haushalt\.malenter\.de\//i.test(rawHref)) {
		return new URL(rawHref).pathname;
	}
	return null;
}

test("Reqs 1, 5, 6 (fixture): /amt/ unit branch pages redirect directly to /einheit/, unit page carries parts/compare/dept-trail, zero duplicate content pages, directory/sitemap/llms clean", async () => {
	const { distDir } = buildSiteCached(fixtureApiRoot, {
		BEVOELKERUNG_API_DIR: fixturePopApi,
		FINANZSTATISTIK_API_DIR: fixtureStatsApi,
	});
	const allFiles = await collectFiles(distDir);
	const htmlFiles = allFiles.filter((f) => f.endsWith(".html"));
	const htmlByRoute = new Map();
	const redirects = new Map();

	for (const rel of htmlFiles) {
		const route = routeFromHtmlRel(rel);
		const html = await readFile(path.join(distDir, rel), "utf8");
		htmlByRoute.set(route, html);
		const target = extractRedirectTarget(html);
		if (target !== null) redirects.set(route, target);
	}

	// Req 1: every former /amt/{node}/ and /department/{node}/ unit branch address redirects directly (with and without /plan/, DE & EN).
	const expectedRedirects = [
		["/2026/amt/unit-produktbudget-11201/", "/2026/einheit/produktbudget-11201/"],
		["/2025/amt/unit-produktbudget-11201/", "/2025/einheit/produktbudget-11201/"],
		["/2024/amt/unit-produktbudget-11201/", "/2024/einheit/produktbudget-11201/"],
		["/2023/amt/unit-produktbudget-11201/", "/2023/einheit/produktbudget-11201/"],
		["/2026/plan/amt/unit-produktbudget-11201/", "/2026/einheit/produktbudget-11201/"],
		["/2025/plan/amt/unit-produktbudget-11201/", "/2025/einheit/produktbudget-11201/"],
		["/2024/plan/amt/unit-produktbudget-11201/", "/2024/plan/einheit/produktbudget-11201/"],
		["/en/2026/department/unit-produktbudget-11201/", "/en/2026/unit/produktbudget-11201/"],
		["/en/2025/department/unit-produktbudget-11201/", "/en/2025/unit/produktbudget-11201/"],
		["/en/2024/department/unit-produktbudget-11201/", "/en/2024/unit/produktbudget-11201/"],
		["/en/2023/department/unit-produktbudget-11201/", "/en/2023/unit/produktbudget-11201/"],
		["/en/2026/plan/department/unit-produktbudget-11201/", "/en/2026/unit/produktbudget-11201/"],
		["/en/2025/plan/department/unit-produktbudget-11201/", "/en/2025/unit/produktbudget-11201/"],
		["/en/2024/plan/department/unit-produktbudget-11201/", "/en/2024/plan/unit/produktbudget-11201/"],
	];
	for (const [former, target] of expectedRedirects) {
		assert.equal(redirects.get(former), target, `${former} must redirect directly to ${target}`);
		assert.equal(redirects.has(target), false, `${target} must not be a redirect`);
		assert.ok(htmlByRoute.has(target), `${target} must exist`);
		const bytes = Buffer.byteLength(htmlByRoute.get(former), "utf8");
		assert.ok(bytes < 3072, `${former} redirect stub must be < 3 KB (got ${bytes})`);
	}

	// Req 1: department root stays and links straight down to the unit page.
	for (const [deptRoot, expectedUnitHref] of [
		["/2026/amt/", "/2026/einheit/produktbudget-11201/#bild"],
		["/2024/plan/amt/", "/2024/plan/einheit/produktbudget-11201/#bild"],
		["/en/2026/department/", "/en/2026/unit/produktbudget-11201/#bild"],
		["/en/2024/plan/department/", "/en/2024/plan/unit/produktbudget-11201/#bild"],
	]) {
		assert.equal(redirects.has(deptRoot), false, `${deptRoot} must remain a content page`);
		const html = htmlByRoute.get(deptRoot);
		assert.ok(html, `missing ${deptRoot}`);
		assert.ok(html.includes(`href="${expectedUnitHref}"`), `${deptRoot} must link directly to ${expectedUnitHref}`);
	}

	// Req 1: enriched unit page shows parts (LevelExplorer), comparison (CompareTable), and way up in department grouping.
	const unit2026De = htmlByRoute.get("/2026/einheit/produktbudget-11201/");
	assert.ok(
		unit2026De.includes("data-unit-parts-section"),
		"/2026/einheit/produktbudget-11201/ must show parts section",
	);
	assert.ok(
		unit2026De.includes('href="/2026/einheit/produktbudget-11202/#bild"'),
		"unit parts list must link directly to child unit produktbudget-11202",
	);
	assert.ok(
		unit2026De.includes('href="/2026/amt/"') || unit2026De.includes('href="/2026/amt/#bild"'),
		"unit page must provide the way up in the department grouping",
	);
	assert.ok(
		unit2026De.includes("data-compare-section") || unit2026De.includes("data-compare-unavailable"),
		"unit page must carry parts comparison or unavailable note",
	);
	const unit2024De = htmlByRoute.get("/2024/einheit/produktbudget-11201/");
	assert.ok(
		unit2024De.includes("data-compare-section") || unit2024De.includes("data-compare-unavailable"),
		"/2024/einheit/produktbudget-11201/ must show parts comparison or unavailable note",
	);
	// No duplicate id="bild" or id="rest" on pages that show both parts and expense kinds.
	assert.equal(
		(unit2026De.match(/\bid="bild"/g) ?? []).length,
		1,
		'/2026/einheit/produktbudget-11201/ must have exactly one id="bild"',
	);
	assert.ok(
		(unit2026De.match(/\bid="rest"/g) ?? []).length <= 1,
		'/2026/einheit/produktbudget-11201/ must have at most one id="rest"',
	);

	// Req 5: directory, sitemap, llms.txt never list redirected /amt/ addresses; zero internal links target any redirect.
	const sitemap = await readFile(path.join(distDir, "sitemap.xml"), "utf8");
	const llms = await readFile(path.join(distDir, "llms.txt"), "utf8");
	for (const [former] of expectedRedirects) {
		assert.equal(sitemap.includes(former), false, `sitemap.xml must omit redirect ${former}`);
		assert.equal(llms.includes(former), false, `llms.txt must omit redirect ${former}`);
	}
	assert.ok(sitemap.includes("/2026/einheit/produktbudget-11201/"), "sitemap.xml must keep unit address");
	assert.ok(sitemap.includes("/en/2026/unit/produktbudget-11201/"), "sitemap.xml must keep EN unit address");

	for (const dirRoute of ["/2026/verzeichnis/", "/en/2026/index/"]) {
		const dirHtml = htmlByRoute.get(dirRoute);
		assert.equal(
			dirHtml.includes("/amt/unit-produktbudget-11201/"),
			false,
			`${dirRoute} must not link redirected /amt/`,
		);
		assert.equal(
			dirHtml.includes("/department/unit-produktbudget-11201/"),
			false,
			`${dirRoute} must not link redirected /department/`,
		);
	}

	for (const [route, html] of htmlByRoute) {
		if (redirects.has(route)) continue;
		for (const m of html.matchAll(/<a\b[^>]*\bhref="([^"]+)"/gi)) {
			const pathname = toInternalPathname(m[1]);
			if (pathname) {
				assert.equal(redirects.has(pathname), false, `${route}: internal link points at redirect ${pathname}`);
			}
		}
	}

	// Req 6: no two built content pages with the same unit slug and same main amounts under /amt/ and /einheit/.
	for (const [route, html] of htmlByRoute) {
		if (redirects.has(route)) continue;
		const m = route.match(/^(\/(?:en\/)?\d{4}(?:\/plan)?)\/(?:amt|department)\/([^/]+)\/$/);
		if (!m) continue;
		const prefix = m[1];
		const nodeId = m[2];
		const slug = nodeId.replace(/^unit-/, "");
		const unitPath = route.startsWith("/en/") ? `${prefix}/unit/${slug}/` : `${prefix}/einheit/${slug}/`;
		const unitHtml = htmlByRoute.get(unitPath);
		if (!unitHtml || redirects.has(unitPath)) continue;
		const deptTotals = extractTotalsMap(html);
		const unitTotals = extractTotalsMap(unitHtml);
		assert.notDeepEqual(
			deptTotals,
			unitTotals,
			`Duplicate content pages ${route} and ${unitPath} show identical main amounts ${JSON.stringify(deptTotals)}`,
		);
	}
});

test("Req 2 (mutated fixture): a department branch node with different main amounts than its unit does NOT redirect", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-addr-diff-"));
	try {
		const stagedRoot = path.join(tmpBase, "fixture");
		await cp(fixtureRoot, stagedRoot, { recursive: true });
		// Mutate 2026 department lens figures for unit-produktbudget-11201 so they differ from task lens.
		const deptPath = path.join(stagedRoot, "api/v1/budget/999990000000/plans/2026/lenses/department.json");
		const deptData = JSON.parse(await readFile(deptPath, "utf8"));
		const targetNode = deptData.nodes.find((n) => n.id === "unit-produktbudget-11201");
		assert.ok(targetNode, "fixture must contain unit-produktbudget-11201 in 2026 department lens");
		const fig2026 = targetNode.figures.find((f) => f.fiscal_year === 2026 && f.role === "plan");
		assert.ok(fig2026, "fixture must contain 2026 plan figure");
		fig2026.expenses = 1_550_000;
		await writeFile(deptPath, JSON.stringify(deptData, null, 2), "utf8");

		const { distDir } = buildSiteCached(path.join(stagedRoot, "api"));
		const dept2026De = await readFile(path.join(distDir, "2026/amt/unit-produktbudget-11201/index.html"), "utf8");
		const dept2026En = await readFile(
			path.join(distDir, "en/2026/department/unit-produktbudget-11201/index.html"),
			"utf8",
		);
		const dept2025De = await readFile(path.join(distDir, "2025/amt/unit-produktbudget-11201/index.html"), "utf8");

		// 2026 differs -> stays a full content page, NOT a redirect.
		assert.equal(
			extractRedirectTarget(dept2026De),
			null,
			"/2026/amt/unit-produktbudget-11201/ must NOT redirect when main amounts differ",
		);
		assert.equal(
			extractRedirectTarget(dept2026En),
			null,
			"/en/2026/department/unit-produktbudget-11201/ must NOT redirect when main amounts differ",
		);
		assert.ok(dept2026De.includes("1.550.000"), "/2026/amt/unit-produktbudget-11201/ must keep its 1.550.000 € figure");
		// 2025 is still identical -> DOES redirect!
		assert.equal(
			extractRedirectTarget(dept2025De),
			"/2025/einheit/produktbudget-11201/",
			"/2025/amt/unit-produktbudget-11201/ must still redirect when amounts match",
		);
		// Department root 2026 must link to /2026/amt/unit-produktbudget-11201/#bild (not unit) because it did not redirect.
		const deptRoot2026 = await readFile(path.join(distDir, "2026/amt/index.html"), "utf8");
		assert.ok(
			deptRoot2026.includes('href="/2026/amt/unit-produktbudget-11201/#bild"'),
			"/2026/amt/ must link to non-redirected /2026/amt/unit-produktbudget-11201/#bild",
		);
		// Review 1 F3: when /2026/amt/unit-produktbudget-11201/ does NOT redirect, the unit page must NOT absorb its differing department parts or print the 1.550.000 € department total.
		const unit2026De = await readFile(path.join(distDir, "2026/einheit/produktbudget-11201/index.html"), "utf8");
		assert.equal(
			unit2026De.includes("data-unit-parts-section"),
			false,
			"F3: unit page must not take over differing department parts when /amt/ did not redirect",
		);
		assert.equal(
			unit2026De.includes("1.550.000"),
			false,
			"F3: unit page must not print the differing 1.550.000 € department total alongside its own 1.500.000 €",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Reqs 3 & 4 (topics fixture): task & unit link their topic explaining amount difference; topic shows plan & result side by side and no-village note", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-addr-topics-"));
	try {
		const topicsToml = path.join(tmpBase, "topics.toml");
		await writeFile(
			topicsToml,
			`[[topics]]
id = "verwaltung-gesamt"
name_de = "Verwaltung gesamt"
name_en = "Administration total"
description_de = "Verwaltungssteuerung und zentrale Dienste."
description_en = "Administration steering and central services."
measure = "expenses"
codes = ["1.1", "1.2.1"]

[[topics]]
id = "ordnung-einzeln"
name_de = "Ordnung"
name_en = "Public order"
description_de = "Sicherheit und Ordnung."
description_en = "Public safety and order."
measure = "expenses"
codes = ["1.2.1"]
`,
			"utf8",
		);
		const { distDir } = buildSiteCached(fixtureApiRoot, {
			HAUSHALT_TOPICS_FILE: topicsToml,
			BEVOELKERUNG_API_DIR: fixturePopApi,
		});

		// Req 3: task page (group-1-1: 4.5 Mio. € = 1.1) and leaf unit (produktbudget-11101: 3.0 Mio. €,
		// while topic verwaltung-gesamt is 7.0 Mio. € including 1.1 and 1.2.1) link the topic.
		const unit11101De = await readFile(path.join(distDir, "2026/einheit/produktbudget-11101/index.html"), "utf8");
		const unit11101En = await readFile(path.join(distDir, "en/2026/unit/produktbudget-11101/index.html"), "utf8");
		const group11De = await readFile(path.join(distDir, "2026/aufgabe/group-1-1/index.html"), "utf8");
		const unit12101De = await readFile(path.join(distDir, "2026/einheit/produktbudget-12101/index.html"), "utf8");

		for (const [label, html, href, expectedFragments] of [
			[
				"DE unit 11101",
				unit11101De,
				"/2026/themen/verwaltung-gesamt/",
				["Gehört zum Thema", "Verwaltung gesamt", "7,0"],
			],
			[
				"EN unit 11101",
				unit11101En,
				"/en/2026/topics/verwaltung-gesamt/",
				["Part of topic", "Administration total", "7.0"],
			],
			["DE task group-1-1", group11De, "/2026/themen/verwaltung-gesamt/", ["Gehört zum Thema", "Verwaltung gesamt"]],
			["DE single-part unit 12101", unit12101De, "/2026/themen/ordnung-einzeln/", ["Gehört zum Thema", "Ordnung"]],
		]) {
			assert.ok(html.includes("data-topic-backlinks"), `${label}: missing data-topic-backlinks`);
			assert.ok(html.includes(`href="${href}"`), `${label}: must link to ${href}`);
			const plain = stripTags(html.match(/data-topic-backlinks[\s\S]*?<\/(?:ul|div|p|section)>/i)?.[0] ?? html);
			for (const frag of expectedFragments) {
				assert.ok(plain.includes(frag), `${label}: topic backlink must include "${frag}", got: ${plain}`);
			}
		}

		// Unit 11101 differs from topic total (3.0 Mio. € vs 4.5 Mio. €) -> must name why (the other part(s)).
		const backlink11101 = stripTags(
			unit11101De.match(/<[^>]*data-topic-backlinks[^>]*>[\s\S]*?<\/(?:ul|div|p|section)>/i)?.[0] ?? "",
		);
		assert.match(
			backlink11101,
			/\(umfasst „Steuerung und Service“ und „Brandschutz und Rettung“: 7,0\sMio\.\s€\)/,
			`DE unit 11101 backlink must say what the topic covers: ${backlink11101}`,
		);
		assert.match(
			unit11101En.match(/<span class="topic-backlink-reason[^>]*>[\s\S]*?<\/li>/)?.[0] ?? "",
			/covers “<span lang="de"[^>]*>Steuerung und Service<\/span>” and “<span lang="de"/,
			"EN unit 11101: printed German names carry lang=de",
		);

		// Req 4: Topic page 2024 has BOTH actual_eur and planned_eur -> side-by-side plan & result block!
		const topic2024De = await readFile(path.join(distDir, "2024/themen/verwaltung-gesamt/index.html"), "utf8");
		const topic2024En = await readFile(path.join(distDir, "en/2024/topics/verwaltung-gesamt/index.html"), "utf8");
		const topic2026De = await readFile(path.join(distDir, "2026/themen/verwaltung-gesamt/index.html"), "utf8");
		const topic2026En = await readFile(path.join(distDir, "en/2026/topics/verwaltung-gesamt/index.html"), "utf8");

		assert.ok(
			topic2024De.includes("data-topic-plan-actual"),
			"/2024/themen/verwaltung-gesamt/ must render side-by-side plan & result block",
		);
		assert.ok(
			topic2024En.includes("data-topic-plan-actual"),
			"/en/2024/topics/verwaltung-gesamt/ must render side-by-side plan & result block",
		);
		// 2026 is plan-only (no actual_eur) -> no side-by-side plan & result block.
		assert.equal(
			topic2026De.includes("data-topic-plan-actual"),
			false,
			"/2026/themen/verwaltung-gesamt/ must omit plan-vs-actual block when only plan exists",
		);

		// Verify 2024 side-by-side block carries both planned (2024 plan: 2.8 + 0.9 + 2.3 = 6.0 Mio. €) and actual (2024 actual: 2.8 + 1.4 + 2.2 = 6.4 Mio. €).
		const compare2024De = stripTags(
			topic2024De.match(/<section\b[^>]*data-topic-plan-actual[^>]*>[\s\S]*?<\/section>/i)?.[0] ?? "",
		);
		assert.ok(
			compare2024De.includes("6.000.000") || compare2024De.includes("6,0"),
			`DE 2024 side-by-side missing planned amount: ${compare2024De}`,
		);
		assert.ok(
			compare2024De.includes("6.400.000") || compare2024De.includes("6,4"),
			`DE 2024 side-by-side missing actual amount: ${compare2024De}`,
		);
		assert.match(compare2024De, /Plan 2024/, `DE 2024 side-by-side must label Plan 2024: ${compare2024De}`);
		assert.match(compare2024De, /Ergebnis 2024/, `DE 2024 side-by-side must label Ergebnis 2024: ${compare2024De}`);

		// Req 4: No-single-village note on topic pages (DE & EN).
		for (const [label, html, pattern] of [
			["DE 2024 topic", topic2024De, /einzelne Dörfer|Ortsteile/i],
			["DE 2026 topic", topic2026De, /einzelne Dörfer|Ortsteile/i],
			["EN 2024 topic", topic2024En, /individual villages|districts/i],
			["EN 2026 topic", topic2026En, /individual villages|districts/i],
		]) {
			assert.ok(html.includes("data-topic-no-village-note"), `${label}: missing data-topic-no-village-note`);
			const noteText = stripTags(html.match(/<p\b[^>]*data-topic-no-village-note[^>]*>[\s\S]*?<\/p>/i)?.[0] ?? "");
			assert.match(noteText, pattern, `${label}: no-village note must explain no single-village figures: ${noteText}`);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Req 1 (mutated fixture): enriched branch unit page renders CompareTable, children supplement notice, and descendant ancestor correction", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-addr-enriched-"));
	try {
		const stagedRoot = path.join(tmpBase, "fixture");
		await cp(fixtureRoot, stagedRoot, { recursive: true });

		// 1. Make unit-produktbudget-11202 comparable under department lens in 2024 and attach a descendant correction on unit-produktbudget-11201.
		const cmp2024Path = path.join(stagedRoot, "api/v1/budget/999990000000/comparisons/2024.json");
		const cmp2024 = JSON.parse(await readFile(cmp2024Path, "utf8"));
		const deptNodes = cmp2024.default.lenses.department.nodes;
		const child11202 = deptNodes.find((n) => n.id === "unit-produktbudget-11202");
		assert.ok(child11202, "comparisons/2024.json must hold unit-produktbudget-11202 in department lens");
		child11202.prev_year = {
			...child11202.prev_year,
			comparable: true,
			same_basis: true,
			reason: null,
			amount_eur: 800000,
			diff_eur: 100000,
			basis: "actual",
			source_kind: "plan",
			source_plan_year: 2025,
			column_role: "actual",
		};
		await writeFile(cmp2024Path, JSON.stringify(cmp2024, null, 2), "utf8");

		const caveatsPath = path.join(stagedRoot, "api/v1/budget/999990000000/caveats.json");
		const caveats = JSON.parse(await readFile(caveatsPath, "utf8"));
		const column2024 = caveats.plans
			.find((p) => p.plan_year === 2026)
			.lenses.department.find((n) => n.id === "unit-produktbudget-11201")
			.columns.find((c) => c.fiscal_year === 2024 && c.role === "actual");
		column2024.direct_corrections = [];
		column2024.descendant_unit_slugs = ["produktbudget-11202"];
		column2024.descendant_corrections = [
			{
				kind: "amend",
				unit: {
					slug: "produktbudget-11202",
					level: "Produktbudget",
					key: "11202",
					name: "Meldewesen",
					is_whole_budget: false,
				},
				statement: "result",
				part: 1,
				page: 43,
				printed_unit: null,
				row: 18,
				item: null,
				label: "Ordentliche Aufwendungen",
				column: "Ergebnis 2024",
				fiscal_year: 2024,
				column_kind: "result",
				printed_eur: 910000,
				corrected_eur: 900000,
				note: "Druckfehler in Zeile 18 korrigiert.",
				block: "ordinary_expenses",
				total: true,
			},
		];
		await writeFile(caveatsPath, JSON.stringify(caveats, null, 2), "utf8");

		// 2. Attach a department children_expenses supplement entry for unit-produktbudget-11201 in 2026.
		const suppPath = path.join(stagedRoot, "api/v1/budget/999990000000/supplements.json");
		const supp = JSON.parse(await readFile(suppPath, "utf8"));
		const plan2026 = supp.plans.find((p) => p.plan_year === 2026);
		assert.ok(plan2026, "supplements.json must hold plan 2026");
		const suppDocSha =
			plan2026.supplements[0]?.sha256 ?? "0000000000000000000000000000000000000000000000000000000000000003";
		const childrenGroup = {
			supplement_number: 1,
			supplement_document_sha256: suppDocSha,
			any_derived: false,
			all_derived: false,
			supplement_page: 12,
			original_page: 43,
			changes: [
				{
					key: "unit-produktbudget-11202",
					label: "Meldewesen",
					measure_key: null,
					node_id: "unit-produktbudget-11202",
					row: null,
					block: null,
					original_eur: 900000,
					in_force_eur: 950000,
					diff_eur: 50000,
					abs_delta_eur: 50000,
					signed: false,
					derived: false,
					supplement_number: 1,
					supplement_document_sha256: suppDocSha,
					supplement_page: 12,
					original_page: 43,
				},
			],
		};
		const existingEntry = plan2026.node_changes.find(
			(nc) =>
				nc.lens === "department" &&
				nc.node_id === "unit-produktbudget-11201" &&
				nc.fiscal_year === 2026 &&
				nc.role === "plan",
		);
		if (existingEntry) {
			existingEntry.children_expenses = childrenGroup;
		} else {
			plan2026.node_changes.push({
				lens: "department",
				node_id: "unit-produktbudget-11201",
				fiscal_year: 2026,
				role: "plan",
				result_totals: null,
				children_expenses: childrenGroup,
				result_kinds: null,
				ordinary_expenses_kinds: null,
				financial_totals: null,
			});
		}
		await writeFile(suppPath, JSON.stringify(supp, null, 2), "utf8");

		const { distDir } = buildSiteCached(path.join(stagedRoot, "api"));
		const unit2024De = await readFile(path.join(distDir, "2024/einheit/produktbudget-11201/index.html"), "utf8");
		const unit2026De = await readFile(path.join(distDir, "2026/einheit/produktbudget-11201/index.html"), "utf8");

		assert.ok(
			unit2024De.includes("data-compare-section"),
			"2024 branch unit must render CompareTable for comparable parts",
		);
		assert.ok(
			unit2024De.includes("data-correction-summary"),
			"2024 branch unit must render descendant ancestor correction summary",
		);
		assert.ok(
			unit2024De.includes("/2024/einheit/produktbudget-11202/"),
			"ancestor correction summary must link to child unit",
		);
		assert.ok(
			unit2026De.includes('data-supplement-scope="unit-parts"'),
			"2026 branch unit must render children supplement notice in parts section",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Visual, a11y, dark/light, WCAG 1.4.12, forced-colors, and print inspection across changed page kinds at 320, 375, and 1280 px", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		t.skip("No headless Chromium binary found");
		return;
	}
	const axe = await loadAxeCoreSource();
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-addr-visual-"));
	try {
		const topicsToml = path.join(tmpBase, "topics.toml");
		await writeFile(
			topicsToml,
			`[[topics]]
id = "verwaltung-gesamt"
name_de = "Verwaltung gesamt"
name_en = "Administration total"
description_de = "Verwaltungssteuerung und zentrale Dienste."
description_en = "Administration steering and central services."
measure = "expenses"
codes = ["1.1", "1.2.1"]
`,
			"utf8",
		);
		const { distDir } = buildSiteCached(fixtureApiRoot, {
			HAUSHALT_TOPICS_FILE: topicsToml,
			BEVOELKERUNG_API_DIR: fixturePopApi,
		});
		const srv = await startDistServer(distDir);
		const browser = await launchCdpBrowser(chromeBin);
		const routesToInspect = [
			"/2026/amt/",
			"/2026/einheit/produktbudget-11201/",
			"/en/2026/unit/produktbudget-11201/",
			"/2026/einheit/produktbudget-11101/",
			"/2026/aufgabe/group-1-1/",
			"/2024/themen/verwaltung-gesamt/",
			"/en/2024/topics/verwaltung-gesamt/",
			"/2026/verzeichnis/",
		];
		try {
			// 1. Light & dark across 320, 375, 1280 px: zero horizontal overflow, >= 44 px backlink targets, axe clean at 1280 px.
			for (const theme of ["light", "dark"]) {
				for (const vp of [
					{ width: 320, height: 812 },
					{ width: 375, height: 812 },
					{ width: 1280, height: 900 },
				]) {
					await browser.setViewport(vp.width, vp.height);
					for (const route of routesToInspect) {
						await browser.goto(`${srv.origin}${route}`);
						await browser.eval(`document.documentElement.dataset.theme = ${JSON.stringify(theme)};`);
						const check = await browser.eval(`(() => {
							const vw = document.documentElement.clientWidth;
							const sw = document.documentElement.scrollWidth;
							const backlinks = [...document.querySelectorAll("[data-topic-backlinks] a")].map((a) => ({
								h: Math.round(a.getBoundingClientRect().height),
								w: Math.round(a.getBoundingClientRect().width),
							}));
							const planActual = document.querySelector("[data-topic-plan-actual]");
							const planActualRect = planActual ? planActual.getBoundingClientRect() : null;
							return {
								vw,
								sw,
								backlinks,
								planActualFits: !planActualRect || planActualRect.right <= vw + 1,
							};
						})()`);
						assert.ok(
							check.sw <= check.vw,
							`${theme} ${vp.width}px ${route}: horizontal overflow (${check.sw} > ${check.vw})`,
						);
						assert.ok(check.planActualFits, `${theme} ${vp.width}px ${route}: topic-plan-actual overflows viewport`);
						for (const bl of check.backlinks) {
							assert.ok(bl.h >= 44, `${theme} ${vp.width}px ${route}: topic backlink target height ${bl.h}px < 44px`);
						}
						if (axe && vp.width === 1280) {
							await browser.eval(axe.source);
							const axeRes = await browser.eval(`axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21aa"] })`);
							assert.deepEqual(
								axeRes.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.length})`),
								[],
								`${theme} 1280px ${route}: axe-core violations`,
							);
						}
					}
				}
			}

			// 2. WCAG 1.4.12 text spacing at 320 px on all changed routes.
			await browser.setViewport(320, 900);
			for (const route of routesToInspect) {
				await browser.goto(`${srv.origin}${route}`);
				const spacing = await browser.eval(`(() => {
					const st = document.createElement("style");
					st.textContent = "* { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important; } p { margin-bottom: 2em !important; }";
					document.head.appendChild(st);
					return new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r({
						vw: document.documentElement.clientWidth,
						sw: document.documentElement.scrollWidth,
					}))));
				})()`);
				assert.ok(
					spacing.sw <= spacing.vw,
					`WCAG 1.4.12 320px ${route}: horizontal overflow (${spacing.sw} > ${spacing.vw})`,
				);
			}

			// 3. Forced colours on topic + enriched unit page.
			await browser.setViewport(1280, 900);
			await browser.send("Emulation.setEmulatedMedia", {
				features: [{ name: "forced-colors", value: "active" }],
			});
			for (const route of ["/2026/einheit/produktbudget-11201/", "/2024/themen/verwaltung-gesamt/"]) {
				await browser.goto(`${srv.origin}${route}`);
				const fc = await browser.eval(`(() => {
					const segs = document.querySelectorAll(".ring-seg").length;
					return { segs, sw: document.documentElement.scrollWidth, vw: document.documentElement.clientWidth };
				})()`);
				assert.ok(fc.segs > 0, `forced-colors ${route}: ring segments must remain rendered`);
				assert.ok(fc.sw <= fc.vw, `forced-colors ${route}: no horizontal overflow`);
			}
			await browser.send("Emulation.setEmulatedMedia", { features: [] });

			// 4. Print mode (@media print) on enriched unit, task node with backlink, and topic page.
			await browser.send("Emulation.setEmulatedMedia", { media: "print" });
			for (const [route, mustShowSelector] of [
				["/2026/einheit/produktbudget-11201/", "[data-unit-parts-section]"],
				["/2026/aufgabe/group-1-1/", "[data-topic-backlinks]"],
				["/2024/themen/verwaltung-gesamt/", "[data-topic-plan-actual]"],
				["/2024/themen/verwaltung-gesamt/", "[data-topic-no-village-note]"],
			]) {
				await browser.goto(`${srv.origin}${route}`);
				const pr = await browser.eval(`(() => {
					const el = document.querySelector(${JSON.stringify(mustShowSelector)});
					if (!el) return { visible: false };
					const cs = getComputedStyle(el);
					const r = el.getBoundingClientRect();
					return { visible: cs.display !== "none" && cs.visibility !== "hidden" && r.height > 0, h: Math.round(r.height) };
				})()`);
				assert.ok(pr.visible, `print ${route}: ${mustShowSelector} must stay visible in print`);
			}
			await browser.send("Emulation.setEmulatedMedia", { media: "screen" });
			t.diagnostic(
				`Visual inspection passed across ${routesToInspect.length} routes x 3 viewports (320/375/1280px) x light/dark + WCAG 1.4.12 + forced-colors + print (axe=${axe ? "checked" : "unavailable"})`,
			);
		} finally {
			await browser.close();
			await srv.close();
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 1 F1 (/plan/ backlink basis & differing same-part reason): backlink uses page basis and never prints bare amount on mismatch", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-addr-f1-"));
	try {
		const topicsToml = path.join(tmpBase, "topics.toml");
		await writeFile(
			topicsToml,
			`[[topics]]
id = "verwaltung-gesamt"
name_de = "Verwaltung gesamt"
name_en = "Administration total"
description_de = "Verwaltungssteuerung und zentrale Dienste."
description_en = "Administration steering and central services."
measure = "expenses"
codes = ["1.1", "1.2.1"]
`,
			"utf8",
		);
		const { distDir } = buildSiteCached(fixtureApiRoot, {
			HAUSHALT_TOPICS_FILE: topicsToml,
			BEVOELKERUNG_API_DIR: fixturePopApi,
		});

		// On /2024/plan/einheit/produktbudget-11101/ (planned view: 2.8 Mio. €), the topic's planned total is 6.0 Mio. € (2.8 + 0.9 + 2.3),
		// whereas its actual result is 6.4 Mio. € (2.8 + 1.4 + 2.2). The /plan/ backlink must show 6,0 (planned), NEVER 6,4 (actual).
		const planUnit2024 = await readFile(path.join(distDir, "2024/plan/einheit/produktbudget-11101/index.html"), "utf8");
		const planUnitBacklink = stripTags(
			planUnit2024.match(/<[^>]*data-topic-backlinks[^>]*>[\s\S]*?<\/ul>/i)?.[0] ?? "",
		);
		assert.ok(
			planUnitBacklink.includes("6,0"),
			`F1: /2024/plan/ unit backlink must show planned 6,0 Mio. €, got: ${planUnitBacklink}`,
		);
		assert.equal(
			planUnitBacklink.includes("6,4"),
			false,
			`F1: /2024/plan/ unit backlink must NOT show actual 6,4 Mio. €, got: ${planUnitBacklink}`,
		);

		// On /2024/plan/aufgabe/group-1-1/ (planned: 3.7 Mio. €), the topic's planned total is 6.0 Mio. € including Brandschutz und Rettung.
		const planGroup2024 = await readFile(path.join(distDir, "2024/plan/aufgabe/group-1-1/index.html"), "utf8");
		const planGroupBacklink = stripTags(
			planGroup2024.match(/<[^>]*data-topic-backlinks[^>]*>[\s\S]*?<\/ul>/i)?.[0] ?? "",
		);
		assert.ok(
			planGroupBacklink.includes("6,0"),
			`F1: /2024/plan/ group backlink must show planned 6,0 Mio. €, got: ${planGroupBacklink}`,
		);
		assert.equal(
			planGroupBacklink.includes("6,4"),
			false,
			`F1: /2024/plan/ group backlink must NOT show actual 6,4 Mio. €, got: ${planGroupBacklink}`,
		);

		// On /2024/einheit/produktbudget-11101/ (actual view), the backlink shows actual 6,4 Mio. €.
		const actualUnit2024 = await readFile(path.join(distDir, "2024/einheit/produktbudget-11101/index.html"), "utf8");
		const actualUnitBacklink = stripTags(
			actualUnit2024.match(/<[^>]*data-topic-backlinks[^>]*>[\s\S]*?<\/ul>/i)?.[0] ?? "",
		);
		assert.ok(
			actualUnitBacklink.includes("6,4"),
			`F1: /2024/ actual unit backlink must show actual 6,4 Mio. €, got: ${actualUnitBacklink}`,
		);

		// Unit check: when planned_eur is null on a planned page, backlink must explicitly name "tatsächlich"/"actual";
		// and when otherParts is empty yet amounts differ on equal basis, never emit bare "(amount)".
		const syntheticTopic = {
			id: "t1",
			name_de: "Thema Eins",
			name_en: "Topic One",
			description_de: "",
			description_en: "",
			measure: "expenses",
			featured: false,
			link_development: false,
			codes: ["1.1"],
			unit_names: [],
			items: [],
			items_group_rest: false,
			synonyms_de: [],
			synonyms_en: [],
			years: [
				{
					fiscal_year: 2024,
					has_page: true,
					amount_eur: 4_200_000,
					actual_eur: 4_200_000,
					planned_eur: null,
					parts: [
						{
							id: "group-1-1",
							kind: "group",
							code: "1.1",
							label: "Steuerung",
							unit_slug: null,
							building_for: null,
							expenses_eur: 4_200_000,
							income_eur: 0,
						},
					],
					covered_node_ids: ["group-1-1"],
					leaf_unit_slugs: [],
				},
			],
		};
		const mismatchBasis = findTopicBacklinks({
			topics: [syntheticTopic],
			fiscalYear: 2024,
			locale: "de",
			isActual: false,
			pageExpenses: 3_700_000,
			pageIncome: null,
			taskNodeId: "group-1-1",
		});
		assert.equal(mismatchBasis.length, 1);
		assert.match(
			mismatchBasis[0].reason,
			/tatsächlich/i,
			`F1: actual-only topic on planned page must name basis: ${mismatchBasis[0].reason}`,
		);

		const sameBasisDiffNoOther = findTopicBacklinks({
			topics: [syntheticTopic],
			fiscalYear: 2024,
			locale: "de",
			isActual: true,
			pageExpenses: 3_700_000,
			pageIncome: null,
			taskNodeId: "group-1-1",
		});
		assert.equal(sameBasisDiffNoOther.length, 1);
		assert.notEqual(
			sameBasisDiffNoOther[0].reason.trim(),
			"(4,2\u00a0Mio.\u00a0€)",
			`F1: differing amount with no otherParts must not print bare amount: ${sameBasisDiffNoOther[0].reason}`,
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 1 F2 (held-back notice preserved on redirected branch unit): fixture-accounts and fixture-taxes keep source-held-back on /2023/einheit/produktbudget-11201/", async () => {
	for (const [label, apiDir] of [
		["fixture-accounts", fixtureAccountsApiRoot],
		["fixture-taxes", fixtureTaxesApiRoot],
	]) {
		const { distDir } = buildSiteCached(apiDir);
		const unit2023De = await readFile(path.join(distDir, "2023/einheit/produktbudget-11201/index.html"), "utf8");
		const unit2023En = await readFile(path.join(distDir, "en/2023/unit/produktbudget-11201/index.html"), "utf8");
		assert.match(
			unit2023De,
			/zurückgehalten/i,
			`F2 (${label}): /2023/einheit/produktbudget-11201/ must keep the held-back warning from redirected /amt/`,
		);
		assert.match(
			unit2023En,
			/held back/i,
			`F2 (${label}): /en/2023/unit/produktbudget-11201/ must keep the held-back warning from redirected /department/`,
		);
	}
});

test("Review 1 F5 (child unit metadata preserved on enriched parent unit): parent unit keeps each child's key, level, code, and intro sentence", async () => {
	const { distDir } = buildSiteCached(fixtureApiRoot, {
		BEVOELKERUNG_API_DIR: fixturePopApi,
		FINANZSTATISTIK_API_DIR: fixtureStatsApi,
	});
	for (const [label, relPath] of [
		["DE 2026 branch unit", "2026/einheit/produktbudget-11201/index.html"],
		["EN 2026 branch unit", "en/2026/unit/produktbudget-11201/index.html"],
	]) {
		const html = await readFile(path.join(distDir, relPath), "utf8");
		const partsBlock = stripTags(html.match(/<section\b[^>]*data-unit-parts-section[\s\S]*?<\/section>/i)?.[0] ?? "");
		for (const token of ["Produktbudget", "11202", "1.1.2.1", "11203", "1.1.2.2"]) {
			assert.ok(partsBlock.includes(token), `F5 (${label}): parts section must preserve child metadata "${token}"`);
		}
	}
});

test("Review 1 F6 (Topic.astro does not invent provisional vs final): topic side-by-side table uses neutral Ergebnis/Result heading without guessing actual_source_kind", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-addr-f6-"));
	try {
		const topicsToml = path.join(tmpBase, "topics.toml");
		await writeFile(
			topicsToml,
			`[[topics]]
id = "verwaltung-gesamt"
name_de = "Verwaltung gesamt"
name_en = "Administration total"
measure = "expenses"
codes = ["1.1"]
`,
			"utf8",
		);
		const { distDir } = buildSiteCached(fixtureApiRoot, {
			HAUSHALT_TOPICS_FILE: topicsToml,
			BEVOELKERUNG_API_DIR: fixturePopApi,
		});
		const topic2024De = await readFile(path.join(distDir, "2024/themen/verwaltung-gesamt/index.html"), "utf8");
		const topic2024En = await readFile(path.join(distDir, "en/2024/topics/verwaltung-gesamt/index.html"), "utf8");
		const deBlock = stripTags(
			topic2024De.match(/<section\b[^>]*data-topic-plan-actual[^>]*>[\s\S]*?<\/section>/i)?.[0] ?? "",
		);
		const enBlock = stripTags(
			topic2024En.match(/<section\b[^>]*data-topic-plan-actual[^>]*>[\s\S]*?<\/section>/i)?.[0] ?? "",
		);
		assert.equal(
			deBlock.includes("Vorläufiges Ergebnis"),
			false,
			`F6: Topic.astro must not guess provisional heading when TopicYear lacks basis metadata, got: ${deBlock}`,
		);
		assert.equal(
			enBlock.includes("Provisional result"),
			false,
			`F6: Topic.astro must not guess provisional heading when TopicYear lacks basis metadata, got: ${enBlock}`,
		);
		assert.ok(deBlock.includes("Ergebnis 2024"), `F6: DE column heading must say Ergebnis 2024: ${deBlock}`);
		assert.ok(enBlock.includes("Result 2024"), `F6: EN column heading must say Result 2024: ${enBlock}`);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 1 F8 (strict getTopics membership & structured building_for): no descendant-leaf derivation and no label-equality heuristic", () => {
	const topic = {
		id: "bad",
		name_de: "Baden und Schwimmen",
		name_en: "Swimming",
		description_de: "",
		description_en: "",
		measure: "expenses",
		featured: false,
		link_development: false,
		codes: ["4.2.4"],
		unit_names: [],
		items: [],
		items_group_rest: false,
		synonyms_de: [],
		synonyms_en: [],
		years: [
			{
				fiscal_year: 2026,
				has_page: true,
				amount_eur: 200_000,
				actual_eur: null,
				planned_eur: 200_000,
				parts: [
					{
						id: "unit-strandbad",
						kind: "unit",
						code: "4.2.4",
						label: "Strandbad",
						unit_slug: "strandbad",
						building_for: null,
						expenses_eur: 120_000,
						income_eur: 0,
					},
					{
						id: "unit-strandbad-geb",
						kind: "unit",
						code: "1.1.1.06",
						label: "Strandbad",
						unit_slug: "strandbad-geb",
						building_for: "strandbad",
						expenses_eur: 80_000,
						income_eur: 0,
					},
				],
				covered_node_ids: ["unit-strandbad", "unit-strandbad-geb"],
				leaf_unit_slugs: ["strandbad", "strandbad-geb"],
			},
		],
	};

	// 1. A node NOT in covered_node_ids must NOT be matched by deriving from descendant leaves.
	const unmentionedParent = findTopicBacklinks({
		topics: [topic],
		fiscalYear: 2026,
		locale: "de",
		isActual: false,
		pageExpenses: 200_000,
		pageIncome: null,
		pageLabel: "Sport und Bäder",
		taskNodeId: "group-4-2",
		descendantLeafUnitSlugs: ["strandbad", "strandbad-geb"],
	});
	assert.deepEqual(
		unmentionedParent,
		[],
		"F8: membership must come solely from getTopics covered_node_ids/leaf_unit_slugs",
	);

	// 2. Building qualifier uses structured part.building_for === unitSlug (works even when pageLabel differs from part.label).
	const linked = findTopicBacklinks({
		topics: [topic],
		fiscalYear: 2026,
		locale: "de",
		isActual: false,
		pageExpenses: 120_000,
		pageIncome: null,
		pageLabel: "Freibad",
		unitSlug: "strandbad",
	});
	assert.equal(linked.length, 1);
	assert.ok(
		linked[0].reason.startsWith("(mit Gebäuden: "),
		`F8: structured building_for must name the building part without label comparison, got: ${linked[0].reason}`,
	);
});

const backlinkTopic = (measure, year) => ({
	id: "t",
	name_de: "Feuerwehr",
	name_en: "Fire brigade",
	description_de: "",
	description_en: "",
	measure,
	featured: false,
	link_development: false,
	codes: ["1.2.6"],
	unit_names: [],
	items: [],
	items_group_rest: false,
	synonyms_de: [],
	synonyms_en: [],
	years: [{ fiscal_year: 2026, has_page: true, amount_eur: null, actual_eur: null, planned_eur: null, ...year }],
});
const topicPart = (id, label, expenses, building = null) => ({
	id,
	kind: id.startsWith("group") ? "group" : "unit",
	code: null,
	label,
	unit_slug: id.startsWith("group") ? null : id.replace("unit-", ""),
	building_for: building,
	expenses_eur: expenses,
	income_eur: 0,
});

test("Review 2 F1 (unit): the reason never adds the page's own group to the page, and says buildings where buildings are added", () => {
	const node = (id, parent, kind, slug = null) => ({
		id,
		parent,
		kind,
		label: id,
		code: null,
		unit: slug ? { slug } : null,
		figures: [],
	});
	const taskIndex = indexLensTree({
		lens: "task",
		plan_year: 2026,
		nodes: [
			node("root", null, "root"),
			node("group-126", "root", "group"),
			node("unit-fire", "group-126", "unit", "fire"),
			node("group-111", "root", "group"),
			node("unit-b1", "group-111", "unit", "b1"),
		],
	});
	const reasonOf = (pageExpenses, parts, planned) =>
		findTopicBacklinks({
			topics: [
				backlinkTopic("expenses", {
					planned_eur: planned,
					parts,
					covered_node_ids: ["group-126", "unit-fire", ...parts.map((p) => p.id)],
					leaf_unit_slugs: ["fire"],
				}),
			],
			fiscalYear: 2026,
			locale: "de",
			isActual: false,
			pageExpenses,
			pageIncome: null,
			unitSlug: "fire",
			unitTaskNodeId: "unit-fire",
			taskIndex,
		})[0].reason;
	const group = topicPart("group-126", "Brandschutz", 900_000);
	const buildings = ["b1", "b2", "b3"].map((id) => topicPart(`unit-${id}`, `Haus ${id}`, 50_000, "fire"));

	for (const n of [1, 2, 3]) {
		assert.match(
			reasonOf(900_000, [group, ...buildings.slice(0, n)], 900_000 + n * 50_000),
			/^\(mit Gebäuden: /,
			`${n} building(s) beside the unit's own group`,
		);
	}
	assert.match(reasonOf(300_000, [group], 900_000), /^\(umfasst „Brandschutz“: 900/, "the unit is a part of its group");
	assert.match(
		reasonOf(300_000, [group, ...buildings], 1_050_000),
		/^\(umfasst „Brandschutz“ und Gebäude: 1,1/,
		"group and buildings",
	);
	assert.match(
		reasonOf(300_000, [group, topicPart("unit-x", "X", 1), topicPart("unit-y", "Y", 1)], 900_002),
		/^\(umfasst „Brandschutz“ und weitere Teile: /,
		"group and more than one other part",
	);
});

test("Review 2 F5 (unit): on the other basis the reason names both the basis and why the amount differs", () => {
	const reasonOf = (topic) =>
		findTopicBacklinks({
			topics: [topic],
			fiscalYear: 2026,
			locale: "de",
			isActual: false,
			pageExpenses: 1,
			pageIncome: null,
			unitSlug: "fire",
		})[0].reason;
	const base = { actual_eur: 190_000, covered_node_ids: [], leaf_unit_slugs: ["fire"] };
	assert.equal(
		reasonOf(backlinkTopic("interest", { ...base, parts: [topicPart("unit-fire", "A", 1)] })),
		"(Kreditzinsen im gesamten Haushalt: tatsächlich 190\u00a0Tsd.\u00a0€)",
	);
	assert.equal(
		reasonOf(
			backlinkTopic("expenses", { ...base, parts: [topicPart("unit-fire", "A", 1), topicPart("unit-b1", "B", 2)] }),
		),
		"(mit „B“: tatsächlich 190\u00a0Tsd.\u00a0€)",
	);
});

test("Review 2 F2 & F6 (built pages): no lead-in sentence without a list, and no claim that amounts exist only for the whole municipality", async () => {
	const { distDir } = buildSiteCached(fixtureApiRoot, {
		BEVOELKERUNG_API_DIR: fixturePopApi,
		FINANZSTATISTIK_API_DIR: fixtureStatsApi,
	});
	for (const [rel, intro] of [
		["2026/einheit/produktbudget-11201/index.html", /folgenden Teilpläne aus:/],
		["en/2026/unit/produktbudget-11201/index.html", /following sub-units below this unit:/],
	]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		assert.ok(html.includes("data-unit-parts-section"), `${rel}: parts section expected`);
		assert.doesNotMatch(stripTags(html), intro, `${rel}: the sentence announces a list that stands above it`);
	}
	for (const locale of ["de", "en"]) {
		assert.doesNotMatch(copy[locale].topics.noVillageNote, /gesamte Gemeinde|as a whole/);
	}
});

test("Req 7: unit page uses its own task-lens financial figures without cross-lens fallback, and refuses missing unit_agreement_check", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-addr-fin-"));
	const prevApiDir = process.env.HAUSHALT_API_DIR;
	try {
		const apiDir = path.join(tmpBase, "api");
		await cp(fixtureApiRoot, apiDir, { recursive: true });
		const rel = (await collectFiles(apiDir)).filter((f) => f.endsWith("plans/2026/lenses/task.json"));
		assert.equal(rel.length, 1);
		const file = path.join(apiDir, rel[0]);

		// 1. Unit page reads strictly from task lens (no cross-lens fallback from department lens).
		const lens = JSON.parse(await readFile(file, "utf8"));
		const node = lens.nodes.find((n) => n.unit?.slug === "produktbudget-11101");
		assert.ok(node.financial.length > 0, "the fixture's node carries figures before they are taken away");
		node.financial = [];
		await writeFile(file, JSON.stringify(lens), "utf8");

		const env = { BEVOELKERUNG_API_DIR: fixturePopApi };
		const summarySlice = async (dir) => {
			const html = await readFile(path.join(dir, "2026/einheit/produktbudget-11101/index.html"), "utf8");
			const idx = html.indexOf("Investitionen und Kredite (2026");
			return idx >= 0 ? stripTags(html.slice(idx)).slice(0, 400) : "";
		};
		const complete = await summarySlice(buildSiteCached(fixtureApiRoot, env).distDir);
		assert.match(complete, /Einzahlungen/, "complete fixture must render unit financial summary");
		const mutated = await summarySlice(buildSiteCached(apiDir, env).distDir);
		assert.doesNotMatch(
			mutated,
			/Einzahlungen/,
			"Unit.astro must not fall back to the department lens when task-lens financial figures are absent",
		);

		// 2. Stale lens JSON lacking unit_agreement_check fails loudly instructing to release and freeze again.
		delete lens.unit_agreement_check;
		await writeFile(file, JSON.stringify(lens), "utf8");
		process.env.HAUSHALT_API_DIR = apiDir;
		const { getLens } = await import("../src/lib/api/client.ts");
		await assert.rejects(
			() => getLens("999990000000", 2026, "task"),
			/release and freeze again/i,
			"Stale lens answer without unit_agreement_check must abort instructing to release and freeze again",
		);
	} finally {
		if (prevApiDir === undefined) delete process.env.HAUSHALT_API_DIR;
		else process.env.HAUSHALT_API_DIR = prevApiDir;
		await rm(tmpBase, { recursive: true, force: true });
	}
});
