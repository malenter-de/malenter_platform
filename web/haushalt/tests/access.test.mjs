// Verification suite for hh-web-access (audit Paket 3: H7, M2, M3, M10, M12, N1 + WCAG 1.4.11):
// 1. H7: Open year menu at 375/320 px shows every entry, scrolls inside itself when needed,
//        never overlaps/is cut by content below; Escape and outside click close it.
// 2. M2: No duplicate table captions in the accessibility tree (every table's accessible name
//        appears once; aria-hidden visible copies never wrap focusable children).
// 3. M3: Ring `↑ …` parent link is >= 44 px high (>= 44x44 px) and every stand-alone action link
//        is >= 24x24 px (WCAG 2.5.8), measured in Chromium at 375/320/1280 px.
// 4. M10: Sticky header (desktop .site-nav and mobile .header-context) is >= 96% opaque in both themes.
// 5. M12: Bare numbers on the phone flow diagram carry a visible legend (number -> name, amount)
//         right below the diagram at 375 px (and hidden on desktop).
// 6. N1: Current language in desktop header is text with aria-current="true", not a link.
// 7. WCAG 1.4.11: Every ring segment, bar, and flow band has >= 3:1 contrast against its background
//        and against its neighbour (or a separating stroke/gap) in both light and dark themes in Chromium.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdir, mkdtemp, readdir, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const fixturePopRoot = path.join(pkgRoot, "tests/fixture/population/api");
const fixtureFsRoot = path.join(pkgRoot, "tests/fixture/finanzstatistik/api");
const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");

function runAstroBuild(apiDir, outDir, extraEnv = {}) {
	const res = spawnSync(astroBin, ["build", "--outDir", outDir], {
		cwd: pkgRoot,
		env: { ...process.env, ASTRO_TELEMETRY_DISABLED: "1", HAUSHALT_API_DIR: apiDir, ...extraEnv },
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

test("hh-web-access static HTML checks (M2, M12, N1): zero duplicate table captions in a11y tree, current language is text with aria-current, and mobile flow legend renders for keyed bands", async () => {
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

			// M2: no visible caption outside a table duplicates its <caption> without aria-hidden="true",
			// and no aria-hidden="true" caption element wraps focusable controls.
			for (const capEl of html.matchAll(
				/<(p|div)\b([^>]*(?:data-table-caption|class="[^"]*(?:bridge-table-caption|topic-table-caption)[^"]*")[^>]*)>([\s\S]*?)<\/\1>/gi,
			)) {
				const tag = capEl[1].toLowerCase();
				const attrs = capEl[2];
				const inner = capEl[3];
				if (/\baria-hidden="true"/i.test(attrs)) {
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

			for (const tbl of html.matchAll(/<table\b[^>]*>([\s\S]*?)<\/table>/gi)) {
				const cap = tbl[1].match(/<caption\b[^>]*>([\s\S]*?)<\/caption>/i);
				if (cap && stripTags(cap[1]).length > 0) {
					tablesChecked += 1;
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

		assert.ok(pagesChecked > 100, `Expected >100 non-redirect HTML pages, got ${pagesChecked}`);
		assert.ok(tablesChecked > 40, `Expected >40 captioned tables across built pages, got ${tablesChecked}`);
		assert.ok(mobileLegendsFound >= 2, `Expected >=2 pages with mobile flow key legends, got ${mobileLegendsFound}`);
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});

test("hh-web-access live Chromium CDP (H7, M2, M3, M10, M12, N1 & WCAG 1.4.11 chart contrast)", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		t.skip("No headless Chromium binary found in PATH or Playwright cache");
		return;
	}

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-access-cdp-"));
	const distFixture = path.join(tmpBase, "dist-fixture");
	const distAccounts = path.join(tmpBase, "dist-accounts");

	runAstroBuild(fixtureApiRoot, distFixture, {
		BEVOELKERUNG_API_DIR: fixturePopRoot,
		FINANZSTATISTIK_API_DIR: fixtureFsRoot,
	});
	runAstroBuild(accountsApiRoot, distAccounts);

	const serverFixture = await startDistServer(distFixture);
	const serverAccounts = await startDistServer(distAccounts);
	const browser = await launchCdpBrowser(chromeBin);

	try {
		// ---- 1. H7: Open year menu at 375x812, 375x340 (forces internal scrolling), and 320x568 ----
		for (const [vw, vh] of [
			[375, 812],
			[375, 340],
			[320, 568],
		]) {
			await browser.setViewport(vw, vh);
			for (const route of ["/2026/", "/2025/", "/"]) {
				await browser.goto(`${serverAccounts.origin}${route}`);
				const res = await browser.eval(`(async () => {
					const picker = document.querySelector("details.year-picker");
					const summary = picker.querySelector("summary.year-picker-summary");
					summary.click();
					await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
					const openAfterClick = picker.open;
					const menu = picker.querySelector("[data-year-menu]");
					const menuRect = menu.getBoundingClientRect();
					const entries = [...menu.querySelectorAll("a.year-menu-link, .year-menu-planning")];
					const entryCount = entries.length;
					const sw = document.documentElement.scrollWidth;
					const clientW = document.documentElement.clientWidth;

					// Verify top visible entry is hit-testable inside .year-menu (not covered by content below).
					const firstRect = entries[0].getBoundingClientRect();
					const firstHit = document.elementFromPoint(
						Math.max(menuRect.left + 8, Math.min(menuRect.right - 8, firstRect.left + firstRect.width / 2)),
						Math.max(menuRect.top + 4, Math.min(menuRect.bottom - 4, firstRect.top + firstRect.height / 2)),
					);
					const firstHitInside = Boolean(firstHit && menu.contains(firstHit));

					// Scroll to bottom of .year-menu if it overflows and check the very last entry is fully reachable & on top.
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

					// Escape closes the open year menu.
					document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
					const openAfterEsc = picker.open;

					// Re-open and outside click closes it.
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
					`H7 ${vw}x${vh} ${route}: entries=${res.entryCount} bottom=${res.menuBottom}/${vh} scrolls=${res.scrolls} lastIn=${res.lastVisibleInside} hitTop/Bot=${res.firstHitInside}/${res.lastHitInside}`,
				);
				assert.equal(res.openAfterClick, true, `H7 ${vw}x${vh} ${route}: year menu must open`);
				assert.ok(res.entryCount >= 3, `H7 ${vw}x${vh} ${route}: expected >= 3 year entries`);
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

		// ---- 2. M2: Live DOM accessibility-tree check — every table's accessible name appears once ----
		await browser.setViewport(1280, 800);
		for (const route of [
			"/2026/",
			"/2026/einheit/produktbudget-11101/",
			"/2026/investitionen/",
			"/verlauf/aufgabe/",
			"/statistik/",
			"/daten/",
			"/en/2026/",
		]) {
			await browser.goto(`${serverFixture.origin}${route}`);
			const tableCheck = await browser.eval(`(() => {
				for (const d of document.querySelectorAll("details")) d.open = true;
				const isHiddenFromAT = (el) => {
					let cur = el;
					while (cur && cur.nodeType === 1) {
						if (cur.getAttribute("aria-hidden") === "true") return true;
						const cs = getComputedStyle(cur);
						if (cs.display === "none" || cs.visibility === "hidden") return true;
						cur = cur.parentElement;
					}
					return false;
				};
				const exposedText = (root) => {
					if (isHiddenFromAT(root)) return "";
					let out = "";
					for (const child of root.childNodes) {
						if (child.nodeType === 3) out += child.textContent || "";
						else if (child.nodeType === 1) out += " " + exposedText(child);
					}
					return out.replace(/\\s+/g, " ").trim();
				};
				const tables = [...document.querySelectorAll("table")];
				const duplicates = [];
				let checked = 0;
				for (const tbl of tables) {
					const cap = tbl.querySelector("caption");
					if (!cap) continue;
					const name = exposedText(cap);
					if (!name) continue;
					checked += 1;
					// Check all non-table text blocks in the same parent/section for duplicate exposed caption text.
					const container = tbl.closest("section, details, .table-block, .ak-stack, .compare-body, .inv-table-body, .bridge-table-panel, main") || document.body;
					for (const el of container.querySelectorAll("p, div[data-table-caption], h2, h3, h4")) {
						if (tbl.contains(el)) continue;
						const txt = exposedText(el);
						if (!txt) continue;
						if (txt === name || (name.length >= 12 && txt.startsWith(name))) {
							duplicates.push({ name, dupTag: el.tagName.toLowerCase(), dupCls: el.className, txt });
						}
					}
				}
				return { checked, duplicates };
			})()`);
			t.diagnostic(`M2 ${route}: tables=${tableCheck.checked} duplicates=${tableCheck.duplicates.length}`);
			assert.ok(tableCheck.checked >= 1, `M2 ${route}: expected at least 1 captioned table`);
			assert.deepEqual(tableCheck.duplicates, [], `M2 ${route}: table caption duplicated in accessibility tree`);
		}

		// ---- 3. M3: Touch targets — ring ↑ parent link >= 44 px high, every stand-alone action link >= 24x24 px ----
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
					const parentMetrics = [];
					for (const p of document.querySelectorAll("a.rc-parent[data-ring-parent]")) {
						const r = p.getBoundingClientRect();
						const svg = p.closest(".ring-box")?.querySelector(".ring-svg");
						const sr = svg ? svg.getBoundingClientRect() : null;
						const lbl = p.closest(".ring-centre")?.querySelector(".rc-lbl");
						const lr = lbl ? lbl.getBoundingClientRect() : null;
						const textSpan = p.querySelector(".rc-parent-text") || p;
						const tr = textSpan.getBoundingClientRect();
						parentMetrics.push({
							text: (p.textContent || "").trim(),
							w: Math.round(r.width * 10) / 10,
							h: Math.round(r.height * 10) / 10,
							insideSvg: sr ? r.left >= sr.left - 1 && r.right <= sr.right + 1 && r.top >= sr.top - 1 && r.bottom <= sr.bottom + 1 : true,
							textClearsLabel: lr ? tr.top >= lr.bottom - 1 : true,
						});
					}
					const smallActionLinks = [];
					for (const a of document.querySelectorAll("a[href]")) {
						if (a.getAttribute("aria-hidden") === "true" || a.tabIndex === -1) continue;
						if (a.closest("svg")) continue;
						if (a.closest("details:not([open])")) continue;
						const cs = getComputedStyle(a);
						if (cs.display === "none" || cs.visibility === "hidden") continue;
						const stretchedRow = a.matches(".bar-link") ? a.closest(".bar-row.has-link") : null;
						const r = (stretchedRow || a).getBoundingClientRect();
						if (r.width === 0 && r.height === 0) continue;
						// Exclude inline links embedded mid-sentence inside prose paragraphs (WCAG 2.5.8 Inline exception).
						if (a.matches(".correction-summary-link, .correction-page-link")) continue;
						if (r.width < 23.9 || r.height < 23.9) {
							smallActionLinks.push({
								cls: a.className,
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
					t.diagnostic(`M3 ${vw}px ${route}: rc-parent "${pm.text}" = ${pm.w}x${pm.h}px`);
					assert.ok(pm.h >= 44, `M3 ${vw}px ${route}: a.rc-parent height ${pm.h}px must be >= 44px`);
					assert.ok(pm.w >= 44, `M3 ${vw}px ${route}: a.rc-parent width ${pm.w}px must be >= 44px`);
					assert.equal(pm.insideSvg, true, `M3 ${vw}px ${route}: a.rc-parent must stay within ring SVG bounds`);
					assert.equal(pm.textClearsLabel, true, `M3 ${vw}px ${route}: a.rc-parent text must not collide with .rc-lbl`);
				}
				assert.deepEqual(
					targetRes.smallActionLinks,
					[],
					`M3 ${vw}px ${route}: stand-alone action links below 24x24px: ${JSON.stringify(targetRes.smallActionLinks)}`,
				);
			}
		}
		assert.ok(parentLinksChecked >= 9, `M3: expected >= 9 ring parent link measurements, got ${parentLinksChecked}`);

		// ---- 4. M10 & N1: Sticky header opacity >= 96% in both themes (1280px & 375px), current language not a link ----
		for (const theme of ["light", "dark"]) {
			await browser.setViewport(1280, 800);
			await browser.goto(`${serverFixture.origin}/2026/`);
			const deskRes = await browser.eval(`(() => {
				document.documentElement.dataset.theme = ${JSON.stringify(theme)};
				const alphaOf = (bg) => {
					const c = document.createElement("canvas");
					c.width = c.height = 1;
					const ctx = c.getContext("2d");
					ctx.clearRect(0, 0, 1, 1);
					ctx.fillStyle = bg;
					ctx.fillRect(0, 0, 1, 1);
					return ctx.getImageData(0, 0, 1, 1).data[3] / 255;
				};
				const hdr = document.querySelector("header.site-nav");
				const hdrAlpha = alphaOf(getComputedStyle(hdr).backgroundColor);
				const langCurrent = document.querySelector('nav.lang [aria-current="true"]');
				return {
					hdrAlpha: Math.round(hdrAlpha * 1000) / 1000,
					langTag: langCurrent ? langCurrent.tagName : null,
					langTabIndex: langCurrent ? langCurrent.tabIndex : null,
				};
			})()`);
			t.diagnostic(`M10/N1 1280px (${theme}): site-nav alpha=${deskRes.hdrAlpha}, langCurrent=${deskRes.langTag}`);
			assert.ok(
				deskRes.hdrAlpha >= 0.96,
				`M10 desktop (${theme}): sticky header opacity ${deskRes.hdrAlpha} must be >= 0.96`,
			);
			assert.equal(deskRes.langTag, "SPAN", `N1 (${theme}): current language must be a <span>, not <a>`);
			assert.ok(deskRes.langTabIndex < 0, `N1 (${theme}): current language must not be tab-focusable`);

			await browser.setViewport(375, 812);
			await browser.goto(`${serverFixture.origin}/2026/`);
			const mobRes = await browser.eval(`(() => {
				document.documentElement.dataset.theme = ${JSON.stringify(theme)};
				const alphaOf = (bg) => {
					const c = document.createElement("canvas");
					c.width = c.height = 1;
					const ctx = c.getContext("2d");
					ctx.clearRect(0, 0, 1, 1);
					ctx.fillStyle = bg;
					ctx.fillRect(0, 0, 1, 1);
					return ctx.getImageData(0, 0, 1, 1).data[3] / 255;
				};
				const ctxBar = document.querySelector("[data-header-context]");
				return { ctxAlpha: Math.round(alphaOf(getComputedStyle(ctxBar).backgroundColor) * 1000) / 1000 };
			})()`);
			t.diagnostic(`M10 375px (${theme}): header-context alpha=${mobRes.ctxAlpha}`);
			assert.ok(
				mobRes.ctxAlpha >= 0.96,
				`M10 mobile (${theme}): sticky bar opacity ${mobRes.ctxAlpha} must be >= 0.96`,
			);
		}

		// ---- 5. M12: Mobile flow legend visible right below mobile SVG at 375px, hidden on desktop 1280px ----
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
					belowStage: Boolean(lr && sr && lr.top >= sr.bottom - 1),
					items,
				};
			})()`);
			t.diagnostic(
				`M12 375px ${route}: keys=${JSON.stringify(mobFlowRes.keys)} legendItems=${mobFlowRes.items.length}`,
			);
			assert.ok(mobFlowRes.keys.length >= 1, `M12 375px ${route}: fixture flow must exercise bare mobile keys`);
			assert.equal(mobFlowRes.legendVisible, true, `M12 375px ${route}: mobile flow legend must be visible`);
			assert.equal(mobFlowRes.belowStage, true, `M12 375px ${route}: mobile flow legend must stand directly below SVG`);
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

		// ---- 6. Req 7 (WCAG 1.4.11): Chart contrast (>= 3:1 vs background and vs neighbour / separating stroke) in both themes ----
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
						// Check if an SVG shape sits inside .flow-middle-box (mobile flow middle bar) or a filled .col-active-bg.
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
					const getPatternColor = (el) => {
						const fillAttr = el.getAttribute("fill") || "";
						const m = fillAttr.match(/url\\(#([^)]+)\\)/);
						if (!m) return null;
						const pat = document.getElementById(m[1]);
						if (!pat) return null;
						// Check primary mark color inside pattern (dot, stripe, or hatched background).
						const dot = pat.querySelector("circle");
						if (dot) return parseRgba(getComputedStyle(dot).fill);
						const line = pat.querySelector("line");
						const bgRect = pat.querySelector("rect");
						const lineCol = line ? parseRgba(getComputedStyle(line).stroke) : null;
						const bgCol = bgRect ? parseRgba(getComputedStyle(bgRect).fill) : null;
						return { lineCol, bgCol };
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
					let minRatio = 999;

					// A. Ring segments (.ring-seg, .ring-hl, .ring-rest)
					const ringSegs = [...document.querySelectorAll(".ring-seg, .ring-hl, .ring-rest")].filter(isVisible);
					for (const el of ringSegs) {
						const cs = getComputedStyle(el);
						const bg = getElementBg(el);
						const stroke = parseRgba(cs.stroke);
						const strokeW = Number.parseFloat(cs.strokeWidth) || 0;
						const isPat = (el.getAttribute("fill") || "").startsWith("url(");
						let ratio;
						if (isPat) {
							const pat = getPatternColor(el);
							const candidates = [strokeW >= 1 ? cr(stroke, bg) : 0];
							if (Array.isArray(pat)) candidates.push(cr(pat, bg));
							else if (pat) {
								if (pat.lineCol) candidates.push(cr(pat.lineCol, bg));
								if (pat.bgCol) candidates.push(cr(pat.bgCol, bg));
							}
							ratio = Math.max(...candidates);
						} else {
							ratio = cr(parseRgba(cs.fill), bg);
						}
						checked += 1;
						if (ratio < minRatio) minRatio = ratio;
						if (ratio < 3.0) {
							failures.push({ kind: "ring-bg", cls: el.getAttribute("class"), ratio: Math.round(ratio * 100) / 100 });
						}
						// Adjacent ring segments must have a separating stroke (>= 1px) or padAngle gap.
						if (strokeW < 1) {
							failures.push({ kind: "ring-sep", cls: el.getAttribute("class"), strokeW });
						}
					}

					// B. BarRow bars (solid SVG .bar-fill, plus patterned .bar-dots / .bar-stripes overlays)
					for (const wrap of document.querySelectorAll(".bar-track-wrap")) {
						if (!isVisible(wrap)) continue;
						const bg = parseRgba(getComputedStyle(wrap).backgroundColor);
						const borderCol = parseRgba(getComputedStyle(wrap).borderTopColor);
						const borderRatio = cr(borderCol, getElementBg(wrap));
						checked += 1;
						if (borderRatio < minRatio) minRatio = borderRatio;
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
							if (ratio < minRatio) minRatio = ratio;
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
								if (ratio < minRatio) minRatio = ratio;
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
						let ratio;
						if (isPat) {
							const pat = getPatternColor(el);
							const candidates = [strokeW >= 1 ? cr(stroke, bg) : 0];
							if (Array.isArray(pat)) candidates.push(cr(pat, bg));
							else if (pat) {
								if (pat.lineCol) candidates.push(cr(pat.lineCol, bg));
								if (pat.bgCol) candidates.push(cr(pat.bgCol, bg));
							}
							ratio = Math.max(...candidates);
						} else {
							ratio = cr(parseRgba(cs.fill), bg);
						}
						checked += 1;
						if (ratio < minRatio) minRatio = ratio;
						if (ratio < 3.0) {
							failures.push({ kind: "flow-bg", cls: el.getAttribute("class"), ratio: Math.round(ratio * 100) / 100 });
						}
						// Adjacent flow ribbons/bars must carry a separating stroke (>= 1px).
						if (strokeW < 1) {
							failures.push({ kind: "flow-sep", cls: el.getAttribute("class"), strokeW });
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
						if (ratio < minRatio) minRatio = ratio;
						if (ratio < 3.0) {
							failures.push({ kind: "chart-bar", cls: el.getAttribute("class"), ratio: Math.round(ratio * 100) / 100 });
						}
					}

					// Verify neighbouring bars inside the same SVG do not overlap without gap or separating stroke.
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
									// Touching horizontally: must have >= 3:1 contrast between neighbours or a separating stroke.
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

					return { checked, minRatio: Math.round(minRatio * 100) / 100, failures };
				})()`);

				totalCheckedMarks += contrastRes.checked;
				if (contrastRes.minRatio < worstBgRatio) worstBgRatio = contrastRes.minRatio;
				assert.deepEqual(
					contrastRes.failures,
					[],
					`WCAG 1.4.11 (${theme}) ${cfg.route} [${cfg.mode} ${cfg.vw}px]: ${JSON.stringify(contrastRes.failures)}`,
				);
			}
			t.diagnostic(`WCAG 1.4.11 (${theme}): worst contrast across all ring/bar/flow marks = ${worstBgRatio}:1`);
			assert.ok(
				worstBgRatio >= 3.0,
				`WCAG 1.4.11 (${theme}): minimum chart contrast ${worstBgRatio}:1 must be >= 3.0:1`,
			);
		}
		assert.ok(totalCheckedMarks >= 400, `Expected >= 400 chart marks measured in Chromium, got ${totalCheckedMarks}`);
	} finally {
		await browser.close();
		await serverFixture.close();
		await serverAccounts.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});
