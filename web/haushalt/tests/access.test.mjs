// Verification suite for hh-web-access (audit Paket 3: H7, M2, M3, M10, M12, N1 + WCAG 1.4.11):
// Split into one test per requirement (sharing a single headless Chromium session) so a failure in
// one requirement never hides any other check, and failing rather than skipping when CI is set.
// 1. H7: Open year menu at 375/320 px on a real 12-year (2018–2029) Astro build expands past 24 rem
//        when space allows, scrolls inside itself when needed, never overlaps/is cut by content below;
//        Escape and outside click close it.
// 2. M2: No duplicate table captions in the accessibility tree (verified both statically and via
//        CDP Accessibility.getFullAXTree), while preserving inline Term popovers on TrendNode pages.
// 3. M3: Ring `↑ …` parent link is >= 44 px high (>= 44x44 px) with all four corners strictly inside
//        the inner ring hole, and every visible link (including inside opened <main details>, with
//        zero class-name exemptions) is >= 24x24 px (WCAG 2.5.8).
// 4. M10: Sticky header (desktop .site-nav and mobile .header-context) is >= 96% opaque in both themes.
// 5. M12: Bare numbers on the phone flow diagram carry a visible legend (number -> name, amount)
//         directly below .flow-stage (adjacent sibling, <= 40 px gap) at 375 px and hidden on desktop.
// 6. N1: Current language in desktop header is text with aria-current="true", not a link.
// 7. WCAG 1.4.11: Every ring segment, bar, and flow band has >= 3:1 contrast against its background
//        and a real contrasting separating stroke/gap in both light and dark themes in Chromium.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, describe, test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";
import { enrichApiDir } from "./helpers/row-meta.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const fixturePopRoot = path.join(pkgRoot, "tests/fixture/population/api");
const fixtureFsRoot = path.join(pkgRoot, "tests/fixture/finanzstatistik/api");
const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");

function runAstroBuild(apiDir, outDir, extraEnv = {}) {
	buildSiteToOutDir(apiDir, outDir, extraEnv);
}

/**
 * Create a real 12-year (2018–2029: 9 navigable fiscal years + 3 planning years)
 * fixture copy from `fixture-accounts/api` so H7 tests an authentic Astro-built
 * long year menu without browser DOM cloning.
 */
async function buildTwelveYearFixtureApi(targetApiDir) {
	await cp(accountsApiRoot, targetApiDir, { recursive: true });
	const budgetFile = path.join(targetApiDir, "v1/budget/999990000000.json");
	const budget = JSON.parse(await readFile(budgetFile, "utf8"));
	const baseYear2023 = budget.years.find((y) => y.fiscal_year === 2023);
	const basePlan2027 = budget.years.find((y) => y.fiscal_year === 2027);
	assert.ok(baseYear2023 && basePlan2027, "fixture-accounts must contain 2023 and 2027");

	const extraPast = [2018, 2019, 2020, 2021, 2022].map((fy) => {
		const copy = structuredClone(baseYear2023);
		copy.fiscal_year = fy;
		copy.best.totals.fiscal_year = fy;
		return copy;
	});
	const extraPlanning = [2028, 2029].map((fy) => {
		const copy = structuredClone(basePlan2027);
		copy.fiscal_year = fy;
		copy.best.totals.fiscal_year = fy;
		return copy;
	});
	budget.years = [...extraPast, ...budget.years, ...extraPlanning];
	await writeFile(budgetFile, JSON.stringify(budget, null, 2), "utf8");

	const incomeDir = path.join(targetApiDir, "v1/budget/999990000000/income");
	const baseInc2023 = JSON.parse(await readFile(path.join(incomeDir, "2023.json"), "utf8"));
	const baseInc2027 = JSON.parse(await readFile(path.join(incomeDir, "2027.json"), "utf8"));
	for (const fy of [2018, 2019, 2020, 2021, 2022]) {
		const copy = structuredClone(baseInc2023);
		copy.fiscal_year = fy;
		await writeFile(path.join(incomeDir, `${fy}.json`), JSON.stringify(copy, null, 2), "utf8");
	}
	for (const fy of [2028, 2029]) {
		const copy = structuredClone(baseInc2027);
		copy.fiscal_year = fy;
		await writeFile(path.join(incomeDir, `${fy}.json`), JSON.stringify(copy, null, 2), "utf8");
	}
	await enrichApiDir(targetApiDir);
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

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&nbsp;", " ")
		.replaceAll("&#39;", "'")
		.replaceAll("&apos;", "'")
		.replaceAll("&quot;", '"')
		.replaceAll("&amp;", "&")
		.replace(/\s+/g, " ")
		.trim();
}

test("hh-web-access static HTML checks (M2, M12, N1 & review_2 M1): zero duplicate table captions in a11y tree, TrendNode keeps inline Term popovers, current language is text with aria-current, and mobile flow legend renders for keyed bands", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-access-static-"));
	try {
		runAstroBuild(fixtureApiRoot, distDir, {
			BEVOELKERUNG_API_DIR: fixturePopRoot,
			FINANZSTATISTIK_API_DIR: fixtureFsRoot,
		});
		const htmlFiles = (await collectFiles(distDir)).filter((f) => f.endsWith(".html"));
		let pagesChecked = 0;
		let tablesChecked = 0;
		let mobileLegendsFound = 0;

		for (const rel of htmlFiles) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			if (/<meta\b[^>]*http-equiv="refresh"/i.test(html)) continue;
			pagesChecked += 1;

			// N1: desktop <nav class="lang"> renders active locale as <span aria-current="true">, never <a aria-current>.
			const langNav = html.match(/<nav\b[^>]*class="[^"]*\blang\b[^"]*"[^>]*>([\s\S]*?)<\/nav>/i);
			if (langNav) {
				assert.doesNotMatch(
					langNav[1],
					/<a\b[^>]*aria-current=/i,
					`${rel}: N1 — active language must not be an <a> link`,
				);
				const currentSpans = [...langNav[1].matchAll(/<span\b[^>]*aria-current="true"[^>]*>/gi)];
				assert.equal(
					currentSpans.length,
					1,
					`${rel}: N1 — active language must render as one <span aria-current="true">`,
				);
				const otherLinks = [...langNav[1].matchAll(/<a\b[^>]*href="[^"]+"[^>]*>/gi)];
				assert.equal(otherLinks.length, 1, `${rel}: N1 — inactive language must remain a link`);
			}

			// Collect tables labelled via aria-labelledby (e.g. TrendNode main table whose visible caption carries <TermText>).
			const labelledByIds = new Set();
			for (const tbl of html.matchAll(/<table\b([^>]*)>([\s\S]*?)<\/table>/gi)) {
				const attrs = tbl[1];
				const inner = tbl[2];
				const cap = inner.match(/<caption\b[^>]*>([\s\S]*?)<\/caption>/i);
				const lblId = attrs.match(/\baria-labelledby="([^"]+)"/i)?.[1]?.trim();
				if (lblId) {
					assert.equal(cap, null, `${rel}: M2 — table using aria-labelledby="${lblId}" must not also carry <caption>`);
					labelledByIds.add(lblId);
					tablesChecked += 1;
				} else if (cap && stripTags(cap[1]).length > 0) {
					tablesChecked += 1;
				}
			}

			// M2: no visible caption outside a table duplicates its <caption> without aria-hidden="true",
			// and no aria-hidden="true" caption element wraps focusable controls.
			for (const capEl of html.matchAll(
				/<(p|div)\b([^>]*(?:data-table-caption|class="[^"]*(?:bridge-table-caption|topic-table-caption)[^"]*")[^>]*)>([\s\S]*?)<\/\1>/gi,
			)) {
				const tag = capEl[1].toLowerCase();
				const attrs = capEl[2];
				const inner = capEl[3];
				const id = attrs.match(/\bid="([^"]+)"/i)?.[1]?.trim();
				if (id && labelledByIds.has(id)) {
					assert.doesNotMatch(
						attrs,
						/\baria-hidden="true"/i,
						`${rel}: M2 — aria-labelledby target #${id} must stay exposed in the accessibility tree`,
					);
				} else if (/\baria-hidden="true"/i.test(attrs)) {
					assert.doesNotMatch(
						inner,
						/<(?:a\b[^>]*href=|button\b|input\b|select\b|textarea\b)/i,
						`${rel}: M2 — aria-hidden table caption must not contain focusable children`,
					);
				} else if (tag === "div" && /class="[^"]*\btable-caption-outside\b/i.test(attrs)) {
					assert.match(
						inner,
						/<span\b[^>]*class="[^"]*\bcap-head\b[^"]*"[^>]*aria-hidden="true"/i,
						`${rel}: M2 — BudgetTable .cap-head must carry aria-hidden="true"`,
					);
				} else {
					// CompareTable caption when held-back/corrected notes are appended: the duplicated caption prefix is wrapped in <span aria-hidden="true">.
					assert.match(
						inner,
						/<span\b[^>]*aria-hidden="true"[^>]*>[\s\S]+?<\/span>/i,
						`${rel}: M2 — visible table caption must hide duplicated caption text with aria-hidden="true"`,
					);
				}
			}

			// M12: whenever mobile flow SVG contains bare .mob-key numbers, [data-flow-mobile-legend] lists each key.
			const mobFlow = html.match(/<svg\b[^>]*data-flow-svg="mobile"[^>]*>([\s\S]*?)<\/svg>/i);
			if (mobFlow) {
				const keys = [
					...mobFlow[1].matchAll(/<text\b[^>]*class="[^"]*\bmob-key\b[^"]*"[^>]*>([\s\S]*?)<\/text>/gi),
				].map((m) => stripTags(m[1]).replace(/→/g, "").trim());
				if (keys.length > 0) {
					const leg = html.match(/<ol\b[^>]*data-flow-mobile-legend[^>]*>([\s\S]*?)<\/ol>/i);
					assert.ok(
						leg,
						`${rel}: M12 — mobile flow SVG with keys [${keys.join(", ")}] must render [data-flow-mobile-legend]`,
					);
					for (const k of keys) {
						assert.match(
							leg[1],
							new RegExp(`data-flow-legend-key="${k}"`),
							`${rel}: M12 — mobile flow legend missing key "${k}"`,
						);
					}
					mobileLegendsFound += 1;
				}
			}
		}

		// review_2 M1: TrendNode pages must preserve inline glossary Term popovers in their table caption
		// (Ansatz & Ergebnis on German trend pages; Estimate & Actual result on English trend pages).
		const trendAreaDe = await readFile(path.join(distDir, "verlauf/aufgabe/area-1/index.html"), "utf8");
		assert.match(
			trendAreaDe,
			/data-term-trigger="ansatz"/,
			"review_2 M1: /verlauf/aufgabe/area-1/ must preserve inline Term popover for Ansatz",
		);
		assert.match(
			trendAreaDe,
			/Der für ein Jahr geplante Betrag\./,
			"review_2 M1: /verlauf/aufgabe/area-1/ must preserve Ansatz definition popover",
		);
		const trendRootDe = await readFile(path.join(distDir, "verlauf/aufgabe/index.html"), "utf8");
		assert.match(
			trendRootDe,
			/data-term-trigger="ergebnis"/,
			"review_2 M1: /verlauf/aufgabe/ must preserve inline Term popover for Ergebnis",
		);
		assert.match(
			trendRootDe,
			/data-term-trigger="ansatz"/,
			"review_2 M1: /verlauf/aufgabe/ must preserve inline Term popover for Ansatz",
		);
		const trendAreaEn = await readFile(path.join(distDir, "en/trend/task/area-1/index.html"), "utf8");
		assert.match(
			trendAreaEn,
			/data-term-trigger="ansatz"/,
			"review_2 M1: /en/trend/task/area-1/ must preserve inline Term popover for Estimate (ansatz)",
		);

		assert.ok(pagesChecked > 100, `Expected >100 non-redirect HTML pages, got ${pagesChecked}`);
		assert.ok(tablesChecked > 40, `Expected >40 captioned/labelled tables across built pages, got ${tablesChecked}`);
		assert.ok(mobileLegendsFound >= 2, `Expected >=2 pages with mobile flow key legends, got ${mobileLegendsFound}`);
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});

describe("hh-web-access live Chromium CDP suite", () => {
	const chromeBin = findHeadlessChrome();
	let tmpBase = null;
	let serverFixture = null;
	let serverTwelveYears = null;
	let browser = null;

	function requireBrowser(t) {
		if (!chromeBin) {
			if (process.env.CI) {
				assert.fail("No headless Chromium binary found in CI");
			}
			t.skip("No headless Chromium binary found in PATH or Playwright cache");
			return false;
		}
		return true;
	}

	before(async () => {
		if (!chromeBin) return;
		const astroCache = path.join(pkgRoot, ".astro");
		await mkdir(astroCache, { recursive: true });
		tmpBase = await mkdtemp(path.join(astroCache, "test-access-cdp-"));
		const distFixture = path.join(tmpBase, "dist-fixture");
		const apiTwelveYears = path.join(tmpBase, "api-12-years");
		const distTwelveYears = path.join(tmpBase, "dist-12-years");
		await buildTwelveYearFixtureApi(apiTwelveYears);
		runAstroBuild(fixtureApiRoot, distFixture, {
			BEVOELKERUNG_API_DIR: fixturePopRoot,
			FINANZSTATISTIK_API_DIR: fixtureFsRoot,
		});
		runAstroBuild(apiTwelveYears, distTwelveYears);
		serverFixture = await startDistServer(distFixture);
		serverTwelveYears = await startDistServer(distTwelveYears);
		browser = await launchCdpBrowser(chromeBin);
		await browser.send("Accessibility.enable");
	});

	after(async () => {
		if (browser) await browser.close();
		if (serverFixture) await serverFixture.close();
		if (serverTwelveYears) await serverTwelveYears.close();
		if (tmpBase) await rm(tmpBase, { recursive: true, force: true });
	});

	test("Req 1 (H7): open year menu at 375/320 px on a real 12-year (2018–2029) build expands past 24 rem, scrolls inside itself, never collides below, and closes on Escape / outside click", async (t) => {
		if (!requireBrowser(t)) return;
		for (const [vw, vh] of [
			[375, 812],
			[375, 667],
			[375, 340],
			[320, 568],
		]) {
			await browser.setViewport(vw, vh);
			for (const route of ["/2026/", "/2025/", "/"]) {
				await browser.goto(`${serverTwelveYears.origin}${route}`);
				const res = await browser.eval(`(async () => {
					const picker = document.querySelector("details.year-picker");
					const summary = picker.querySelector("summary.year-picker-summary");
					const menu = picker.querySelector("[data-year-menu]");
					summary.click();
					await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
					const openAfterClick = picker.open;
					const menuRect = menu.getBoundingClientRect();
					const entries = [...menu.querySelectorAll("a.year-menu-link, .year-menu-planning")];
					const entryCount = entries.length;
					const sw = document.documentElement.scrollWidth;
					const clientW = document.documentElement.clientWidth;

					const firstRect = entries[0].getBoundingClientRect();
					const firstHit = document.elementFromPoint(
						Math.max(menuRect.left + 8, Math.min(menuRect.right - 8, firstRect.left + firstRect.width / 2)),
						Math.max(menuRect.top + 4, Math.min(menuRect.bottom - 4, firstRect.top + firstRect.height / 2)),
					);
					const firstHitInside = Boolean(firstHit && menu.contains(firstHit));

					const scrolls = menu.scrollHeight > menu.clientHeight + 1;
					if (scrolls) {
						menu.scrollTop = menu.scrollHeight;
						await new Promise((r) => requestAnimationFrame(r));
					}
					const lastEntry = entries[entries.length - 1];
					const lastRect = lastEntry.getBoundingClientRect();
					const lastVisibleInside = lastRect.top >= menuRect.top - 1 && lastRect.bottom <= menuRect.bottom + 1;
					const lastHit = document.elementFromPoint(
						Math.max(menuRect.left + 8, Math.min(menuRect.right - 8, lastRect.left + lastRect.width / 2)),
						Math.max(menuRect.top + 4, Math.min(menuRect.bottom - 4, lastRect.top + lastRect.height / 2)),
					);
					const lastHitInside = Boolean(lastHit && menu.contains(lastHit));

					document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
					const openAfterEsc = picker.open;

					summary.click();
					const openBeforeOutside = picker.open;
					const outsideTarget = document.querySelector("h1") || document.querySelector("main");
					outsideTarget.click();
					const openAfterOutside = picker.open;

					return {
						openAfterClick,
						entryCount,
						menuLeft: Math.round(menuRect.left),
						menuRight: Math.round(menuRect.right),
						menuHeight: Math.round(menuRect.height),
						menuBottom: Math.round(menuRect.bottom),
						scrolls,
						firstHitInside,
						lastVisibleInside,
						lastHitInside,
						openAfterEsc,
						openBeforeOutside,
						openAfterOutside,
						sw,
						clientW,
					};
				})()`);

				t.diagnostic(
					`H7 ${vw}x${vh} (n=${res.entryCount}) ${route}: h=${res.menuHeight}px bottom=${res.menuBottom}/${vh} scrolls=${res.scrolls} lastIn=${res.lastVisibleInside} hit=${res.firstHitInside}/${res.lastHitInside}`,
				);
				assert.equal(res.openAfterClick, true, `H7 ${vw}x${vh} ${route}: year menu must open`);
				assert.equal(res.entryCount, 12, `H7 ${vw}x${vh} ${route}: real 2018–2029 build must have 12 entries`);
				// L1/L3: on a real 12-year build at 375x812, menu height must exceed the old 24 rem (384 px) cap.
				if (vw === 375 && vh === 812) {
					assert.ok(
						res.menuHeight > 384,
						`H7 ${vw}x${vh} ${route}: menu height ${res.menuHeight}px must exceed old 24 rem (384 px) cap`,
					);
				}
				assert.ok(
					res.menuLeft >= -1 && res.menuRight <= vw + 1,
					`H7 ${vw}x${vh} ${route}: menu must stay within viewport width`,
				);
				assert.ok(
					res.menuBottom <= vh + 1,
					`H7 ${vw}x${vh} ${route}: menu bottom ${res.menuBottom}px must not exceed viewport height ${vh}px`,
				);
				assert.equal(res.firstHitInside, true, `H7 ${vw}x${vh} ${route}: first entry must not be obscured`);
				assert.equal(
					res.lastVisibleInside,
					true,
					`H7 ${vw}x${vh} ${route}: last entry must be completely visible (directly or after scrolling inside menu)`,
				);
				assert.equal(
					res.lastHitInside,
					true,
					`H7 ${vw}x${vh} ${route}: last entry must not be obscured by page content`,
				);
				assert.ok(res.sw <= res.clientW, `H7 ${vw}x${vh} ${route}: opening menu must not cause horizontal overflow`);
				assert.equal(res.openAfterEsc, false, `H7 ${vw}x${vh} ${route}: Escape must close year menu`);
				assert.equal(res.openBeforeOutside, true, `H7 ${vw}x${vh} ${route}: menu must reopen`);
				assert.equal(res.openAfterOutside, false, `H7 ${vw}x${vh} ${route}: outside click must close year menu`);
			}
		}
	});

	test("Req 2 (M2): live Chromium AXTree exposes every table accessible name strictly once (zero duplicate captions)", async (t) => {
		if (!requireBrowser(t)) return;
		await browser.setViewport(1280, 800);
		for (const route of [
			"/2026/",
			"/2026/einheit/produktbudget-11101/",
			"/2026/investitionen/",
			"/verlauf/aufgabe/",
			"/verlauf/aufgabe/area-1/",
			"/statistik/",
			"/daten/",
			"/en/2026/",
		]) {
			await browser.goto(`${serverFixture.origin}${route}`);
			await browser.eval(`(() => { for (const d of document.querySelectorAll("main details")) d.open = true; })()`);
			const { nodes } = await browser.send("Accessibility.getFullAXTree");
			const byId = new Map(nodes.map((n) => [n.nodeId, n]));
			const norm = (s) => (s ?? "").replace(/\s+/g, " ").trim();
			const collectSubtreeText = (node) => {
				if (!node || node.ignored) return "";
				const role = node.role?.value;
				if (role === "StaticText") return node.name?.value ?? "";
				if (role === "button" || role === "link") return node.name?.value ?? "";
				if (!node.childIds?.length) return node.name?.value ?? "";
				return node.childIds.map((cid) => collectSubtreeText(byId.get(cid))).join(" ");
			};

			const axTables = nodes.filter((n) => !n.ignored && n.role?.value === "table");
			assert.ok(axTables.length >= 1, `M2 ${route}: expected at least 1 AX table`);

			// Collect all exposed caption/paragraph/heading/generic text blocks in the AXTree.
			const textBlocks = nodes
				.filter(
					(n) =>
						!n.ignored && (n.role?.value === "caption" || n.role?.value === "paragraph" || n.role?.value === "generic"),
				)
				.map((n) => ({
					nodeId: n.nodeId,
					role: n.role.value,
					text: norm(collectSubtreeText(n)),
				}))
				.filter((b) => b.text.length >= 8);

			const duplicates = [];
			for (const tbl of axTables) {
				const tblName = norm(tbl.name?.value);
				assert.ok(tblName.length > 0, `M2 ${route}: AX table ${tbl.nodeId} must have a non-empty accessible name`);
				const matching = textBlocks.filter((b) => {
					if (b.text === tblName) return true;
					// Also catch CompareTable captions where notes follow the caption text, and BudgetTable "<title> (<meta>)" where visible .cap-head was exposed.
					if (tblName.length >= 12 && b.text.startsWith(tblName)) return true;
					const budgetTitle = tblName.replace(/\s*\([^)]+\)\s*$/, "").trim();
					if (
						budgetTitle.length >= 12 &&
						budgetTitle !== tblName &&
						b.role !== "caption" &&
						b.text.startsWith(budgetTitle)
					) {
						return true;
					}
					return false;
				});
				// Filter out nested generic wrappers whose parent paragraph/caption is already counted.
				const topMatches = matching.filter((m) => {
					let cur = byId.get(m.nodeId);
					while (cur?.parentId) {
						if (matching.some((other) => other.nodeId === cur.parentId)) return false;
						cur = byId.get(cur.parentId);
					}
					return true;
				});
				if (topMatches.length !== 1) {
					duplicates.push({
						tblName,
						count: topMatches.length,
						matches: topMatches.map((m) => `${m.role}:${m.text.slice(0, 60)}`),
					});
				}
			}

			t.diagnostic(`M2 AXTree ${route}: tables=${axTables.length} duplicates=${duplicates.length}`);
			assert.deepEqual(
				duplicates,
				[],
				`M2 ${route}: each table's accessible name must appear once in Chromium AXTree (got ${JSON.stringify(duplicates)})`,
			);
		}
	});

	test("Req 3 (M3): ring ↑ parent link is >= 44 px high inside the inner ring hole and every visible link (all <main details> open, zero class exemptions) is >= 24x24 px", async (t) => {
		if (!requireBrowser(t)) return;
		const touchRoutes = [
			"/",
			"/2026/",
			"/2026/aufgabe/area-1/",
			"/2026/aufgabe/area-2/",
			"/2026/amt/",
			"/2026/einheit/produktbudget-11101/",
			"/2026/einnahmen/",
			"/2026/investitionen/",
			"/2026/verzeichnis/",
			"/verlauf/aufgabe/",
			"/statistik/",
			"/daten/",
			"/methode/",
			"/glossar/",
			"/en/2026/",
		];
		let parentLinksChecked = 0;
		for (const [vw, vh] of [
			[375, 812],
			[320, 568],
			[1280, 800],
		]) {
			await browser.setViewport(vw, vh);
			for (const route of touchRoutes) {
				await browser.goto(`${serverFixture.origin}${route}`);
				const targetRes = await browser.eval(`(() => {
					for (const d of document.querySelectorAll("main details")) d.open = true;
					const parentMetrics = [];
					for (const p of document.querySelectorAll("a.rc-parent[data-ring-parent]")) {
						const r = p.getBoundingClientRect();
						const svg = [...(p.closest(".ring-box")?.querySelectorAll(".ring-svg") || [])].find(
							(s) => s.getBoundingClientRect().width > 0,
						);
						const sr = svg ? svg.getBoundingClientRect() : null;
						const lbl = p.closest(".ring-centre")?.querySelector(".rc-lbl");
						const lr = lbl ? lbl.getBoundingClientRect() : null;
						const textSpan = p.querySelector(".rc-parent-text") || p;
						const tr = textSpan.getBoundingClientRect();
						// L4: measure all four corners of a.rc-parent against the actual inner ring hole radius.
						let maxCorner = 0;
						let innerRPx = 9999;
						if (svg && sr) {
							const vb = (svg.getAttribute("viewBox") || "").split(/\\s+/).map(Number);
							const innerR = Number(svg.getAttribute("data-inner-r") || "0");
							const g = svg.querySelector("g[transform]");
							const tm = (g?.getAttribute("transform") || "").match(/translate\\(([-\\d.]+),\\s*([-\\d.]+)\\)/);
							if (vb.length === 4 && vb[2] > 0 && innerR > 0 && tm) {
								const scale = sr.width / vb[2];
								const cx = sr.left + Number(tm[1]) * scale;
								const cy = sr.top + Number(tm[2]) * scale;
								innerRPx = innerR * scale;
								maxCorner = Math.max(
									Math.hypot(r.left - cx, r.top - cy),
									Math.hypot(r.right - cx, r.top - cy),
									Math.hypot(r.left - cx, r.bottom - cy),
									Math.hypot(r.right - cx, r.bottom - cy),
								);
							}
						}
						parentMetrics.push({
							text: (p.textContent || "").trim(),
							w: Math.round(r.width * 10) / 10,
							h: Math.round(r.height * 10) / 10,
							maxCorner: Math.round(maxCorner * 10) / 10,
							innerRPx: Math.round(innerRPx * 10) / 10,
							insideHole: maxCorner <= innerRPx,
							textClearsLabel: lr ? tr.top >= lr.bottom - 1 : true,
						});
					}
					const smallActionLinks = [];
					for (const a of document.querySelectorAll("a[href]")) {
						if (a.getAttribute("aria-hidden") === "true" || a.tabIndex === -1) continue;
						if (a.closest("svg")) continue;
						if (a.closest("header details:not([open])")) continue;
						const cs = getComputedStyle(a);
						if (cs.display === "none" || cs.visibility === "hidden") continue;
						const stretchedRow = a.matches(".bar-link") ? a.closest(".bar-row.has-link") : null;
						const r = (stretchedRow || a).getBoundingClientRect();
						if (r.width === 0 && r.height === 0) continue;
						// L2: zero class-name exemptions — every visible link must meet >= 24x24 px.
						if (r.width < 23.9 || r.height < 23.9) {
							smallActionLinks.push({
								cls: a.className,
								parent: a.parentElement ? a.parentElement.tagName.toLowerCase() + "." + a.parentElement.className : "",
								text: (a.textContent || "").trim().slice(0, 40),
								w: Math.round(r.width * 10) / 10,
								h: Math.round(r.height * 10) / 10,
							});
						}
					}
					return { parentMetrics, smallActionLinks };
				})()`);
				for (const pm of targetRes.parentMetrics) {
					parentLinksChecked += 1;
					t.diagnostic(
						`M3 ${vw}px ${route}: rc-parent "${pm.text}" = ${pm.w}x${pm.h}px corner=${pm.maxCorner}<=${pm.innerRPx}px`,
					);
					assert.ok(pm.h >= 44, `M3 ${vw}px ${route}: a.rc-parent height ${pm.h}px must be >= 44px`);
					assert.ok(pm.w >= 44, `M3 ${vw}px ${route}: a.rc-parent width ${pm.w}px must be >= 44px`);
					assert.equal(
						pm.insideHole,
						true,
						`M3/L4 ${vw}px ${route}: a.rc-parent corner distance ${pm.maxCorner}px exceeds inner ring hole radius ${pm.innerRPx}px`,
					);
					assert.equal(pm.textClearsLabel, true, `M3 ${vw}px ${route}: a.rc-parent text must not collide with .rc-lbl`);
				}
				assert.deepEqual(
					targetRes.smallActionLinks,
					[],
					`M3 ${vw}px ${route}: links below 24x24px: ${JSON.stringify(targetRes.smallActionLinks)}`,
				);
			}
		}
		assert.ok(parentLinksChecked >= 9, `M3: expected >= 9 ring parent link measurements, got ${parentLinksChecked}`);
	});

	test("Req 4 (M10): sticky header is >= 96% opaque in both themes on desktop and phones", async (t) => {
		if (!requireBrowser(t)) return;
		for (const theme of ["light", "dark"]) {
			await browser.setViewport(1280, 800);
			await browser.goto(`${serverFixture.origin}/2026/`);
			const deskAlpha = await browser.eval(`(() => {
				document.documentElement.dataset.theme = ${JSON.stringify(theme)};
				const c = document.createElement("canvas");
				c.width = c.height = 1;
				const ctx = c.getContext("2d");
				ctx.clearRect(0, 0, 1, 1);
				ctx.fillStyle = getComputedStyle(document.querySelector("header.site-nav")).backgroundColor;
				ctx.fillRect(0, 0, 1, 1);
				return Math.round((ctx.getImageData(0, 0, 1, 1).data[3] / 255) * 1000) / 1000;
			})()`);
			t.diagnostic(`M10 1280px (${theme}): site-nav alpha=${deskAlpha}`);
			assert.ok(deskAlpha >= 0.96, `M10 desktop (${theme}): sticky header opacity ${deskAlpha} must be >= 0.96`);

			await browser.setViewport(375, 812);
			await browser.goto(`${serverFixture.origin}/2026/`);
			const mobAlpha = await browser.eval(`(() => {
				document.documentElement.dataset.theme = ${JSON.stringify(theme)};
				const c = document.createElement("canvas");
				c.width = c.height = 1;
				const ctx = c.getContext("2d");
				ctx.clearRect(0, 0, 1, 1);
				ctx.fillStyle = getComputedStyle(document.querySelector("[data-header-context]")).backgroundColor;
				ctx.fillRect(0, 0, 1, 1);
				return Math.round((ctx.getImageData(0, 0, 1, 1).data[3] / 255) * 1000) / 1000;
			})()`);
			t.diagnostic(`M10 375px (${theme}): header-context alpha=${mobAlpha}`);
			assert.ok(mobAlpha >= 0.96, `M10 mobile (${theme}): sticky bar opacity ${mobAlpha} must be >= 0.96`);
		}
	});

	test("Req 5 (M12): mobile flow diagram shows a visible legend directly below .flow-stage at 375 px and hides it on desktop", async (t) => {
		if (!requireBrowser(t)) return;
		await browser.setViewport(375, 812);
		for (const route of ["/2026/", "/en/2026/"]) {
			await browser.goto(`${serverFixture.origin}${route}`);
			const mobFlowRes = await browser.eval(`(() => {
				const stage = document.querySelector("[data-flow-stage]");
				const mobSvg = document.querySelector('[data-flow-svg="mobile"]');
				const keys = [...mobSvg.querySelectorAll(".mob-key")].map((el) =>
					(el.textContent || "").replace(/→/g, "").trim(),
				);
				const legend = document.querySelector("[data-flow-mobile-legend]");
				const cs = legend ? getComputedStyle(legend) : null;
				const lr = legend ? legend.getBoundingClientRect() : null;
				const sr = stage ? stage.getBoundingClientRect() : null;
				const gapPx = lr && sr ? Math.round((lr.top - sr.bottom) * 10) / 10 : null;
				const items = legend
					? [...legend.querySelectorAll("[data-flow-legend-key]")].map((li) => {
							const link = li.querySelector("a");
							return {
								key: li.getAttribute("data-flow-legend-key"),
								text: (li.textContent || "").replace(/\\s+/g, " ").trim(),
								linkH: link ? Math.round(link.getBoundingClientRect().height * 10) / 10 : null,
							};
						})
					: [];
				return {
					keys,
					legendVisible: Boolean(cs && cs.display !== "none" && lr && lr.height > 0),
					immediatelyAfterStage: Boolean(legend && stage && legend.previousElementSibling === stage),
					gapPx,
					items,
				};
			})()`);
			t.diagnostic(
				`M12 375px ${route}: keys=${JSON.stringify(mobFlowRes.keys)} gap=${mobFlowRes.gapPx}px legendItems=${mobFlowRes.items.length}`,
			);
			assert.ok(mobFlowRes.keys.length >= 1, `M12 375px ${route}: fixture flow must exercise bare mobile keys`);
			assert.equal(mobFlowRes.legendVisible, true, `M12 375px ${route}: mobile flow legend must be visible`);
			assert.equal(
				mobFlowRes.immediatelyAfterStage,
				true,
				`M12/L3 375px ${route}: mobile flow legend must be the immediate next sibling of [data-flow-stage]`,
			);
			assert.ok(
				mobFlowRes.gapPx !== null && mobFlowRes.gapPx >= -1 && mobFlowRes.gapPx <= 40,
				`M12/L3 375px ${route}: legend gap below SVG (${mobFlowRes.gapPx}px) must be in [-1, 40]px`,
			);
			assert.deepEqual(
				mobFlowRes.items.map((i) => i.key),
				mobFlowRes.keys,
				`M12 375px ${route}: legend keys must match mobile SVG number keys in order`,
			);
			for (const item of mobFlowRes.items) {
				assert.ok(item.text.includes("€"), `M12 375px ${route}: legend item ${item.key} must include amount`);
				if (item.linkH !== null) {
					assert.ok(
						item.linkH >= 24,
						`M12 375px ${route}: legend link ${item.key} height ${item.linkH}px must be >= 24px`,
					);
				}
			}
		}

		await browser.setViewport(1280, 800);
		await browser.goto(`${serverFixture.origin}/2026/`);
		const deskLegendHidden = await browser.eval(`(() => {
			const legend = document.querySelector("[data-flow-mobile-legend]");
			return legend ? getComputedStyle(legend).display === "none" : true;
		})()`);
		assert.equal(deskLegendHidden, true, "M12 1280px: mobile flow legend must stay hidden on desktop");
	});

	test("Req 6 (N1): current language in desktop header is non-focusable text with aria-current", async (t) => {
		if (!requireBrowser(t)) return;
		await browser.setViewport(1280, 800);
		for (const route of ["/2026/", "/en/2026/"]) {
			await browser.goto(`${serverFixture.origin}${route}`);
			const langRes = await browser.eval(`(() => {
				const langCurrent = document.querySelector('nav.lang [aria-current="true"]');
				const selfLinks = document.querySelectorAll('nav.lang a[aria-current]').length;
				return {
					tag: langCurrent ? langCurrent.tagName : null,
					tabIndex: langCurrent ? langCurrent.tabIndex : null,
					selfLinks,
				};
			})()`);
			t.diagnostic(`N1 ${route}: tag=${langRes.tag} tabIndex=${langRes.tabIndex} selfLinks=${langRes.selfLinks}`);
			assert.equal(langRes.tag, "SPAN", `N1 ${route}: current language must be a <span>`);
			assert.ok(langRes.tabIndex < 0, `N1 ${route}: current language must not be focusable`);
			assert.equal(langRes.selfLinks, 0, `N1 ${route}: no language <a> may carry aria-current`);
		}
	});

	test("Req 7 (WCAG 1.4.11): every ring segment, bar, and flow band meets >= 3:1 contrast against background and contrasting separating stroke/neighbour in both themes", async (t) => {
		if (!requireBrowser(t)) return;
		const contrastPages = [
			{ route: "/", mode: "ring", vw: 1280, vh: 800 },
			{ route: "/2026/", mode: "ring", vw: 1280, vh: 800 },
			{ route: "/2026/", mode: "bars", vw: 1280, vh: 800 },
			{ route: "/2026/", mode: "ring", vw: 375, vh: 812 },
			{ route: "/2026/aufgabe/area-1/", mode: "ring", vw: 1280, vh: 800 },
			{ route: "/2026/aufgabe/area-2/", mode: "ring", vw: 1280, vh: 800 },
			{ route: "/2026/amt/", mode: "ring", vw: 1280, vh: 800 },
			{ route: "/2026/einheit/produktbudget-11101/", mode: "ring", vw: 1280, vh: 800 },
			{ route: "/2026/einnahmen/", mode: "ring", vw: 1280, vh: 800 },
			{ route: "/2026/investitionen/", mode: "ring", vw: 1280, vh: 800 },
			{ route: "/verlauf/aufgabe/", mode: "ring", vw: 1280, vh: 800 },
			{ route: "/statistik/", mode: "ring", vw: 1280, vh: 800 },
		];

		let totalCheckedMarks = 0;
		for (const theme of ["light", "dark"]) {
			let worstBgRatio = Number.POSITIVE_INFINITY;
			let worstStrokeRatio = Number.POSITIVE_INFINITY;
			for (const cfg of contrastPages) {
				await browser.setViewport(cfg.vw, cfg.vh);
				await browser.goto(`${serverFixture.origin}${cfg.route}`);
				const contrastRes = await browser.eval(`(() => {
					document.documentElement.dataset.theme = ${JSON.stringify(theme)};
					if (${JSON.stringify(cfg.mode)} === "bars") {
						document.documentElement.dataset.picture = "bars";
					} else {
						delete document.documentElement.dataset.picture;
					}
					const canvas = document.createElement("canvas");
					canvas.width = canvas.height = 1;
					const ctx = canvas.getContext("2d");
					const parseRgba = (str) => {
						if (!str || str === "none" || str === "transparent") return [0, 0, 0, 0];
						ctx.clearRect(0, 0, 1, 1);
						ctx.fillStyle = str;
						ctx.fillRect(0, 0, 1, 1);
						const [r, g, b, a] = ctx.getImageData(0, 0, 1, 1).data;
						return [r / 255, g / 255, b / 255, a / 255];
					};
					const lin = (v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
					const lum = ([r, g, b]) => 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
					const cr = (c1, c2) => {
						const l1 = lum(c1);
						const l2 = lum(c2);
						return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
					};
					const getElementBg = (el) => {
						if (el.matches(".flow-svg-mobile .flow-middle-bar, .flow-svg-mobile .flow-middle-surplus")) {
							const box = el.closest("g")?.querySelector(".flow-middle-box");
							if (box) {
								const bc = parseRgba(getComputedStyle(box).fill);
								if (bc[3] > 0.9) return bc;
							}
						}
						let cur = el;
						while (cur && cur !== document.documentElement) {
							const bg = parseRgba(getComputedStyle(cur).backgroundColor);
							if (bg[3] > 0.9) return bg;
							cur = cur.parentElement;
						}
						return parseRgba(getComputedStyle(document.documentElement).backgroundColor);
					};
					const getPatternPrimaryColor = (el) => {
						const fillAttr = el.getAttribute("fill") || "";
						const m = fillAttr.match(/url\\(#([^)]+)\\)/);
						if (!m) return null;
						const pat = document.getElementById(m[1]);
						if (!pat) return null;
						const dot = pat.querySelector("circle");
						if (dot) return parseRgba(getComputedStyle(dot).fill);
						const line = pat.querySelector("line");
						const bgRect = pat.querySelector("rect");
						if (el.hasAttribute("data-other-pattern") && line) {
							return parseRgba(getComputedStyle(line).stroke);
						}
						if (bgRect) return parseRgba(getComputedStyle(bgRect).fill);
						return line ? parseRgba(getComputedStyle(line).stroke) : null;
					};
					const isVisible = (el) => {
						let cur = el;
						while (cur && cur.nodeType === 1) {
							const cs = getComputedStyle(cur);
							if (cs.display === "none" || cs.visibility === "hidden") return false;
							cur = cur.parentElement;
						}
						const r = el.getBoundingClientRect();
						return r.width > 0 && r.height > 0;
					};

					const failures = [];
					let checked = 0;
					let minBg = 999;
					let minStroke = 999;

					// A. Ring segments (.ring-seg, .ring-hl, .ring-rest)
					const ringSegs = [...document.querySelectorAll(".ring-seg, .ring-hl, .ring-rest")].filter(isVisible);
					for (const el of ringSegs) {
						const cs = getComputedStyle(el);
						const bg = getElementBg(el);
						const stroke = parseRgba(cs.stroke);
						const strokeW = Number.parseFloat(cs.strokeWidth) || 0;
						const isPat = (el.getAttribute("fill") || "").startsWith("url(");
						checked += 1;
						if (strokeW < 1) {
							failures.push({ kind: "ring-sep-width", cls: el.getAttribute("class"), strokeW });
						}
						if (isPat) {
							const markCol = getPatternPrimaryColor(el);
							const strokeVsBg = cr(stroke, bg);
							const markVsBg = markCol ? cr(markCol, bg) : 0;
							if (markVsBg < minBg) minBg = markVsBg;
							if (strokeVsBg < minStroke) minStroke = strokeVsBg;
							if (markVsBg < 3.0) {
								failures.push({ kind: "ring-pattern-bg", cls: el.getAttribute("class"), ratio: Math.round(markVsBg * 100) / 100 });
							}
							if (strokeVsBg < 3.0) {
								failures.push({ kind: "ring-pattern-stroke", cls: el.getAttribute("class"), ratio: Math.round(strokeVsBg * 100) / 100 });
							}
						} else {
							const fill = parseRgba(cs.fill);
							const fillVsBg = cr(fill, bg);
							const strokeVsFill = cr(stroke, fill);
							if (fillVsBg < minBg) minBg = fillVsBg;
							if (strokeVsFill < minStroke) minStroke = strokeVsFill;
							if (fillVsBg < 3.0) {
								failures.push({ kind: "ring-bg", cls: el.getAttribute("class"), ratio: Math.round(fillVsBg * 100) / 100 });
							}
							if (strokeVsFill < 3.0) {
								failures.push({ kind: "ring-sep-contrast", cls: el.getAttribute("class"), ratio: Math.round(strokeVsFill * 100) / 100 });
							}
						}
					}

					// B. BarRow bars (solid SVG .bar-fill, plus patterned .bar-dots / .bar-stripes overlays)
					for (const wrap of document.querySelectorAll(".bar-track-wrap")) {
						if (!isVisible(wrap)) continue;
						const bg = parseRgba(getComputedStyle(wrap).backgroundColor);
						const borderCol = parseRgba(getComputedStyle(wrap).borderTopColor);
						const borderRatio = cr(borderCol, getElementBg(wrap));
						checked += 1;
						if (borderRatio < minBg) minBg = borderRatio;
						if (borderRatio < 3.0) {
							failures.push({ kind: "bar-track-border", ratio: Math.round(borderRatio * 100) / 100 });
						}
						const activeOverlay = [...wrap.querySelectorAll(".bar-dots, .bar-stripes")].find(isVisible);
						if (activeOverlay) {
							const ocs = getComputedStyle(activeOverlay);
							const token = activeOverlay.classList.contains("bar-stripes")
								? getComputedStyle(activeOverlay).getPropertyValue("--hh-other-stripe").trim()
								: getComputedStyle(activeOverlay).getPropertyValue("--hh-color").trim();
							const markCol = parseRgba(token);
							const ratio = cr(markCol, bg);
							checked += 1;
							if (ratio < minBg) minBg = ratio;
							if (ratio < 3.0) {
								failures.push({ kind: "bar-pattern", cls: activeOverlay.className, ratio: Math.round(ratio * 100) / 100 });
							}
							if (!ocs.boxShadow || ocs.boxShadow === "none") {
								failures.push({ kind: "bar-pattern-border", cls: activeOverlay.className });
							}
						} else {
							const activeFill = [...wrap.querySelectorAll("rect.bar-fill")].find(isVisible);
							if (activeFill) {
								const ratio = cr(parseRgba(getComputedStyle(activeFill).fill), bg);
								checked += 1;
								if (ratio < minBg) minBg = ratio;
								if (ratio < 3.0) {
									failures.push({ kind: "bar-row", cls: activeFill.getAttribute("class"), ratio: Math.round(ratio * 100) / 100 });
								}
							}
						}
					}

					// C. Flow bands (.flow-ribbon, .flow-bar, .flow-middle-bar, .flow-middle-surplus)
					const flowEls = [
						...document.querySelectorAll(".flow-ribbon, .flow-bar, .flow-middle-bar, .flow-middle-surplus"),
					].filter(isVisible);
					for (const el of flowEls) {
						const cs = getComputedStyle(el);
						const bg = getElementBg(el);
						const stroke = parseRgba(cs.stroke);
						const strokeW = Number.parseFloat(cs.strokeWidth) || 0;
						const isPat = (el.getAttribute("fill") || "").startsWith("url(");
						checked += 1;
						if (strokeW < 1) {
							failures.push({ kind: "flow-sep-width", cls: el.getAttribute("class"), strokeW });
						}
						if (isPat) {
							const markCol = getPatternPrimaryColor(el);
							const strokeVsBg = cr(stroke, bg);
							const markVsBg = markCol ? cr(markCol, bg) : 0;
							if (markVsBg < minBg) minBg = markVsBg;
							if (strokeVsBg < minStroke) minStroke = strokeVsBg;
							if (markVsBg < 3.0) {
								failures.push({ kind: "flow-pattern-bg", cls: el.getAttribute("class"), ratio: Math.round(markVsBg * 100) / 100 });
							}
							if (strokeVsBg < 3.0) {
								failures.push({ kind: "flow-pattern-stroke", cls: el.getAttribute("class"), ratio: Math.round(strokeVsBg * 100) / 100 });
							}
						} else {
							const fill = parseRgba(cs.fill);
							const fillVsBg = cr(fill, bg);
							const strokeVsFill = cr(stroke, fill);
							if (fillVsBg < minBg) minBg = fillVsBg;
							if (strokeVsFill < minStroke) minStroke = strokeVsFill;
							if (fillVsBg < 3.0) {
								failures.push({ kind: "flow-bg", cls: el.getAttribute("class"), ratio: Math.round(fillVsBg * 100) / 100 });
							}
							if (strokeVsFill < 3.0) {
								failures.push({ kind: "flow-sep-contrast", cls: el.getAttribute("class"), ratio: Math.round(strokeVsFill * 100) / 100 });
							}
						}
					}

					// D. All SVG bar/column charts (YearsOverview, Investments, UnitColumns, Bridge, Statistics)
					const chartRects = [
						...document.querySelectorAll("svg rect.is-actual, svg rect.is-plan, svg rect.is-planning"),
					].filter(isVisible);
					for (const el of chartRects) {
						const cs = getComputedStyle(el);
						const bg = getElementBg(el);
						const useFill = cs.fill && cs.fill !== "none" && parseRgba(cs.fill)[3] > 0.5;
						const markCol = useFill ? parseRgba(cs.fill) : parseRgba(cs.stroke);
						const ratio = cr(markCol, bg);
						checked += 1;
						if (ratio < minBg) minBg = ratio;
						if (ratio < 3.0) {
							failures.push({ kind: "chart-bar", cls: el.getAttribute("class"), ratio: Math.round(ratio * 100) / 100 });
						}
					}

					const svgs = [...document.querySelectorAll("svg")].filter(isVisible);
					for (const svg of svgs) {
						const rects = [...svg.querySelectorAll("rect.is-actual, rect.is-plan, rect.is-planning")].filter(isVisible);
						for (let i = 0; i < rects.length; i++) {
							const a = rects[i];
							const ra = a.getBoundingClientRect();
							for (let j = i + 1; j < rects.length; j++) {
								const b = rects[j];
								const rb = b.getBoundingClientRect();
								const yOverlap = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
								const xOverlap = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left);
								if (yOverlap > 2 && xOverlap >= -0.5) {
									const ca = parseRgba(getComputedStyle(a).fill !== "none" ? getComputedStyle(a).fill : getComputedStyle(a).stroke);
									const cb = parseRgba(getComputedStyle(b).fill !== "none" ? getComputedStyle(b).fill : getComputedStyle(b).stroke);
									const sep = cr(ca, cb);
									if (sep < 3.0) {
										failures.push({ kind: "bar-neighbour", a: a.getAttribute("class"), b: b.getAttribute("class"), sep: Math.round(sep * 100) / 100 });
									}
								}
							}
						}
					}

					return {
						checked,
						minBg: Math.round(minBg * 100) / 100,
						minStroke: Math.round(minStroke * 100) / 100,
						failures,
					};
				})()`);

				totalCheckedMarks += contrastRes.checked;
				if (contrastRes.minBg < worstBgRatio) worstBgRatio = contrastRes.minBg;
				if (contrastRes.minStroke < worstStrokeRatio) worstStrokeRatio = contrastRes.minStroke;
				assert.deepEqual(
					contrastRes.failures,
					[],
					`WCAG 1.4.11 (${theme}) ${cfg.route} [${cfg.mode} ${cfg.vw}px]: ${JSON.stringify(contrastRes.failures)}`,
				);
			}
			t.diagnostic(
				`WCAG 1.4.11 (${theme}): worst mark-vs-bg=${worstBgRatio}:1, worst separating-stroke=${worstStrokeRatio}:1`,
			);
			assert.ok(
				worstBgRatio >= 3.0,
				`WCAG 1.4.11 (${theme}): minimum chart contrast ${worstBgRatio}:1 must be >= 3.0:1`,
			);
			assert.ok(
				worstStrokeRatio >= 3.0,
				`WCAG 1.4.11 (${theme}): minimum separating stroke contrast ${worstStrokeRatio}:1 must be >= 3.0:1`,
			);
		}
		assert.ok(totalCheckedMarks >= 400, `Expected >= 400 chart marks measured in Chromium, got ${totalCheckedMarks}`);
	});
});
