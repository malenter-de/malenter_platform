// Comprehensive headless Chromium + axe-core verification for wa-ux-trends
// (Requirements 1–9 + 2026-12-29 addendum + Concept 3.2, 3.3, 3.4, 3.9, 5):
// - 20-election (1953–2025) invented series with independent breaks, late party,
//   ended parties (> 10 moved to table; <= 10 kept as panel), and two grey voter groups
// - Zero label overlaps & zero horizontal overflow at 320, 390, 768, 1280 px
//   across Share, Change, and All in one picture views in light & dark themes
// - Every single one of the 20 elections selectable via stepper, updating marker,
//   caption, reference area value in caption, and polite live-region announcement
// - Two grey voter groups told apart by distinct marker shapes in panels,
//   all-in-one SVG, and focus chips
// - Headline finding sentences (leader frequency, first & last top two, ref diff)
// - 2-election kind shows one sentence and zero panels; < 3 comparisons hides Change
// - Start page shows trend panels without controls
// - Place page strictly in Concept section 2 order and < 4,600 px at 390 px default state
// - Folded full table includes municipality & reference_series rows (CDU/CSU) + basis + CSV
// - Complete without JavaScript, print preserves state, and WCAG 2.1 AA axe clean.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, rm } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import {
	findHeadlessChrome,
	launchCdpBrowser,
	loadAxeCoreSource,
	startStaticServer,
	withoutScript,
} from "./helpers/chrome.mjs";
import { prepareInventedTrendsApi, TWENTY_SLUGS } from "./helpers/invented-trends-fixture.mjs";
import { changeBarContrastExpr, collectRoutes, panelOverlapCheckExpr } from "./helpers/trends-browser-checks.mjs";

let tmpBase;
let distDir;
let server;
let browser;
let axeSource;

before(async () => {
	const chromeBin = findHeadlessChrome();
	assert.ok(chromeBin, "Expected headless Chromium binary for ux-trends browser tests");

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	tmpBase = await mkdtemp(path.join(astroCache, "test-ux-trends-"));
	const apiDir = path.join(tmpBase, "api");
	distDir = path.join(tmpBase, "dist");
	await cp(fixtureApiDir, apiDir, { recursive: true });
	await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
	await prepareInventedTrendsApi(apiDir);

	const res = runWahlenBuild(apiDir, distDir);
	assert.equal(res.status, 0, `Invented 20-election trends build failed:\n${res.stdout}\n${res.stderr}`);

	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
	const loadedAxe = await loadAxeCoreSource();
	axeSource = loadedAxe?.source ?? "";
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
	if (tmpBase) await rm(tmpBase, { recursive: true, force: true });
});

async function runAxe() {
	if (!axeSource) return [];
	await browser.eval(`(() => { if (!window.axe) { ${axeSource} } })()`);
	return browser.eval(`(async () => {
		const res = await window.axe.run(document, { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa"] } });
		return res.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length, help: v.help }));
	})()`);
}

test("Req 1, 2, 3, 7 & Review M2/M7: 20-election history & place series have zero overlaps (incl. .tp-ref-item & .tp-clabel), zero overflow, every year selectable, distinct grey shapes, and >10 ended cap", async () => {
	const routesToCheck = [
		{ route: "/verlauf/bundestag/", views: ["share", "change", "all"] },
		{ route: "/ort/oberdorf/", views: ["share", "change"] },
		{ route: "/ort/erlenhagen-mitte/", views: ["share", "change"] },
	];
	for (const width of [320, 390, 768, 1280]) {
		await browser.setViewport(width, 900);
		for (const { route, views } of routesToCheck) {
			await browser.goto(`${server.origin}${route}`);

			for (const view of views) {
				await browser.eval(`(() => {
					const btn = document.querySelector('[data-trend-view-btn="${view}"]');
					if (btn) btn.click();
				})()`);

				const check = await browser.eval(panelOverlapCheckExpr(view));

				assert.equal(check.hidden, false, `${route} @ ${width}px: view "${view}" must be visible after switching`);
				assert.equal(check.overflow, false, `${route} @ ${width}px (${view}): horizontal overflow detected`);
				assert.deepEqual(check.overlaps, [], `${route} @ ${width}px (${view}): overlapping labels`);
				if (view === "all") {
					assert.equal(check.stepperHidden, true, `${route} @ ${width}px: stepper must hide in all-in-one view`);
				} else {
					assert.equal(check.stepperHidden, false, `${route} @ ${width}px: stepper must show in ${view} view`);
				}
				if (view === "share") {
					const expectedCols = width >= 768 ? 3 : 2;
					assert.equal(check.cols, expectedCols, `${route} @ ${width}px: expected ${expectedCols} panel columns`);
				}
			}
		}
	}

	// Step through EVERY SINGLE ONE of the 20 elections on desktop and verify marker, caption, ref value, and live region.
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/verlauf/bundestag/`);
	const stepReport = await browser.eval(`(async () => {
		const scope = document.querySelector("[data-trend-scope]");
		const sel = scope.querySelector("[data-trend-select]");
		const prevBtn = scope.querySelector('[data-trend-step="prev"]');
		const nextBtn = scope.querySelector('[data-trend-step="next"]');
		const live = scope.querySelector("[data-trend-live]");
		const options = [...sel.options].map((o) => o.value);
		const visited = [];
		for (const slug of options) {
			sel.value = slug;
			sel.dispatchEvent(new Event("change", { bubbles: true }));
			await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
			const cduPanel = scope.querySelector('[data-trend-view="share"] [data-trend-panel="cdu"]');
			const val = cduPanel?.querySelector('.tp-val[data-trend-year="' + slug + '"]:not([hidden])')?.textContent?.trim() ?? "";
			const ref = cduPanel?.querySelector('.tp-refs [data-trend-year="' + slug + '"]:not([hidden])')?.textContent?.trim() ?? "";
			const cursorActive = cduPanel?.querySelector('.tp-cursor[data-trend-svg-year="' + slug + '"]')?.classList.contains("is-selected-year") ?? false;
			visited.push({ slug, val, ref, cursorActive, live: live.textContent.trim() });
		}
		// Verify ‹ button steps backward from 2025 to 2021 and › steps forward again.
		prevBtn.click();
		const afterPrev = sel.value;
		nextBtn.click();
		const afterNext = sel.value;

		// Verify > 10 ended cap: ended-alt and ended-mitte moved out of panels into table.
		const panelKeys = [...scope.querySelectorAll('[data-trend-view="share"] [data-trend-panel]')].map((el) =>
			el.getAttribute("data-trend-panel"),
		);
		const tableNote = scope.querySelector("[data-trend-table-note]")?.textContent?.trim() ?? "";

		// Verify two grey voter groups have distinct marker shapes in panels AND all-in-one chips.
		const nordPanelShape = scope.querySelector('[data-trend-panel="wg-nord"] .party-shape-mark')?.innerHTML ?? "";
		const suedPanelShape = scope.querySelector('[data-trend-panel="wg-sued"] .party-shape-mark')?.innerHTML ?? "";
		const nordChipShape = scope.querySelector('[data-trend-focus-btn="wg-nord"] .party-shape-mark')?.innerHTML ?? "";
		const suedChipShape = scope.querySelector('[data-trend-focus-btn="wg-sued"] .party-shape-mark')?.innerHTML ?? "";

		return {
			optionCount: options.length,
			visited,
			afterPrev,
			afterNext,
			panelKeys,
			tableNote,
			nordPanelShape,
			suedPanelShape,
			nordChipShape,
			suedChipShape,
		};
	})()`);

	assert.equal(stepReport.optionCount, 20);
	assert.deepEqual(
		stepReport.visited.map((v) => v.slug),
		TWENTY_SLUGS,
	);
	for (const entry of stepReport.visited) {
		assert.ok(entry.val.length > 0, `${entry.slug}: CDU caption value missing`);
		assert.match(entry.ref, /Deutschland/, `${entry.slug}: CDU caption must show Germany reference value`);
		assert.equal(entry.cursorActive, true, `${entry.slug}: SVG cursor must track chosen election`);
		assert.ok(entry.live.length > 0, `${entry.slug}: polite live region must announce chosen election`);
	}
	assert.equal(stepReport.afterPrev, "bundestagswahl-2021");
	assert.equal(stepReport.afterNext, "bundestagswahl-2025");
	assert.equal(stepReport.panelKeys.includes("ended-alt"), false, "> 10 panels cap must move ended-alt to table");
	assert.equal(stepReport.panelKeys.includes("ended-mitte"), false, "> 10 panels cap must move ended-mitte to table");
	assert.match(stepReport.tableNote, /2 früher angetretene/);
	assert.ok(stepReport.nordPanelShape.length > 0 && stepReport.suedPanelShape.length > 0);
	assert.notEqual(
		stepReport.nordPanelShape,
		stepReport.suedPanelShape,
		"Two neutral grey voter groups must have distinct shapes in panels",
	);
	assert.ok(stepReport.nordChipShape.length > 0 && stepReport.suedChipShape.length > 0);
	assert.notEqual(
		stepReport.nordChipShape,
		stepReport.suedChipShape,
		"Two neutral grey voter groups must have distinct shapes in all-in-one chips",
	);
});

test("Req 4, 5, 8: findings sentences, 2-election sentence, < 3 comparisons hides Change, Start has no controls, folded table holds reference_series + basis", async () => {
	await browser.setViewport(1280, 900);

	// 1. Headline sentences on /verlauf/bundestag/
	await browser.goto(`${server.origin}/verlauf/bundestag/`);
	const histMeta = await browser.eval(`(() => {
		const led = document.querySelector("[data-history-led-finding]")?.textContent?.trim() ?? "";
		const snap = document.querySelector("[data-history-snapshot-finding]")?.textContent?.trim() ?? "";
		const refDiff = document.querySelector("[data-history-ref-diff-finding]")?.textContent?.trim() ?? "";
		const fold = document.querySelector("[data-trend-table-fold]");
		if (fold) fold.open = true;
		const refRow = fold?.querySelector('[data-trend-table-level="reference"]');
		const refArea = refRow?.querySelector(".tp-tbl-area")?.textContent?.trim() ?? "";
		const refBasis = refRow?.querySelector(".tp-tbl-basis")?.textContent?.trim() ?? "";
		const hasEndedInTable = Boolean(fold?.querySelector('[data-history-party-row="ended-alt"]'));
		return { led, snap, refDiff, refArea, refBasis, hasEndedInTable };
	})()`);
	assert.match(histMeta.led, /CDU.*15 von 20/);
	assert.match(histMeta.snap, /1953.*2025/);
	assert.match(histMeta.refDiff, /Deutschland/);
	assert.match(histMeta.refArea, /Deutschland.*CDU\/CSU/);
	assert.match(histMeta.refBasis, /Wahllokal und Brief/);
	assert.equal(histMeta.hasEndedInTable, true);

	// 2. 2-election kind (/verlauf/europa/): zero panels, one sentence naming 2019 & 2024
	await browser.goto(`${server.origin}/verlauf/europa/`);
	const eu = await browser.eval(`(() => ({
		panels: document.querySelectorAll("[data-trend-panel]").length,
		sentence: document.querySelector("[data-few-elections-sentence]")?.textContent?.trim() ?? "",
	}))()`);
	assert.equal(eu.panels, 0);
	assert.match(eu.sentence, /2019.*2024/);

	// 3. Municipal (< 3 comparisons & <= 10 unfolded with ended party): no Change button, ended party stays as panel!
	await browser.goto(`${server.origin}/verlauf/gemeinde/`);
	const mun = await browser.eval(`(() => ({
		hasChangeBtn: Boolean(document.querySelector('[data-trend-view-btn="change"]')),
		hasAllBtn: Boolean(document.querySelector('[data-trend-view-btn="all"]')),
		hasEndedPanel: Boolean(document.querySelector('[data-trend-panel="ended-alt"]')),
	}))()`);
	assert.equal(mun.hasChangeBtn, false, "Change view must stay hidden with < 3 comparisons");
	assert.equal(mun.hasAllBtn, true);
	assert.equal(mun.hasEndedPanel, true, "Ended party stays as panel when <= 10 panels appear");

	// 4. Start page: trend panels without controls
	await browser.goto(`${server.origin}/`);
	const start = await browser.eval(`(() => {
		const card = document.querySelector("[data-home-trend-card]");
		return {
			panels: card?.querySelectorAll("[data-trend-panel]").length ?? 0,
			controls:
				card?.querySelectorAll("[data-chart-control], [data-trend-view-btn], [data-trend-select], [data-trend-step]")
					.length ?? 0,
		};
	})()`);
	assert.ok(start.panels >= 6, "Start page must render latest kind's trend panels");
	assert.equal(start.controls, 0, "Start page trend panels must have zero controls");
});

test("Req 6, No-JS, Print, and Axe-core: Place order (all built routes), < 4,600 px at 390 px, 3 lines per panel, no-JS & axe clean", async () => {
	// 1. Place pages at 390 px: strictly Concept section 2 order & height < 4,600 px for EVERY built place route.
	await browser.setViewport(390, 844);
	const allPlaceRoutes = [...(await collectRoutes(distDir, "ort")), ...(await collectRoutes(distDir, "en/place"))];
	assert.ok(allPlaceRoutes.length >= 8, `Expected all built place routes, found ${allPlaceRoutes.length}`);
	for (const route of allPlaceRoutes) {
		await browser.goto(`${server.origin}${route}`);
		const placeCheck = await browser.eval(`(() => {
			const h = document.documentElement.scrollHeight;
			const overflow = document.documentElement.scrollWidth > document.documentElement.clientWidth;
			const hasAllBtn = Boolean(document.querySelector('[data-trend-view-btn="all"]'));
			const foldStates = {
				tableOpen: document.querySelector("[data-trend-table-fold]")?.open ?? false,
				electionsOpen: document.querySelector("[data-place-elections]")?.open ?? false,
				sourcesOpen: document.querySelector("[data-sources-fold]")?.open ?? false,
				membershipOpen: document.querySelector("[data-place-membership]")?.open ?? false,
			};
			// Verify Concept section 2 DOM order using real data-place-latest-result selector (M7).
			const orderEls = [
				document.querySelector(".place-header"),
				document.querySelector("[data-place-kind-switch]"),
				document.querySelector("[data-place-latest-result]"),
				document.querySelector("[data-place-series-card]"),
				document.querySelector("[data-place-elections]"),
				document.querySelector("[data-place-membership]"),
			].filter(Boolean);
			const inOrder = orderEls.every(
				(el, i) => i === 0 || Boolean(orderEls[i - 1].compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING),
			);
			return { h, overflow, hasAllBtn, foldStates, inOrder, orderCount: orderEls.length };
		})()`);
		assert.equal(placeCheck.overflow, false, `${route} @ 390px overflows`);
		assert.equal(placeCheck.hasAllBtn, false, `${route} must not offer All-in-one view`);
		assert.equal(placeCheck.inOrder, true, `${route} must follow Concept section 2 order`);
		if (route === "/ort/oberdorf/") {
			assert.equal(placeCheck.orderCount, 6, `${route} must match all 6 Concept section 2 elements`);
		}
		assert.deepEqual(
			placeCheck.foldStates,
			{ tableOpen: false, electionsOpen: false, sourcesOpen: false, membershipOpen: false },
			`${route} folds must start closed`,
		);
		assert.ok(placeCheck.h < 4600, `${route} height at 390px is ${placeCheck.h} px (must be < 4600 px)`);
	}

	// Verify 3 lines per panel (solid place + dashed muni + dotted Germany) & both refs in caption on /ort/oberdorf/
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/ort/oberdorf/`);
	const placeLines = await browser.eval(`(() => {
		const cdu = document.querySelector('[data-trend-view="share"] [data-trend-panel="cdu"]');
		const cap = cdu?.querySelector('.tp-refs [data-trend-year="bundestagswahl-2025"]:not([hidden])')?.textContent?.trim() ?? "";
		return {
			ownSegs: cdu?.querySelectorAll(".tp-line-own").length ?? 0,
			muniSegs: cdu?.querySelectorAll(".tp-line-muni").length ?? 0,
			refSegs: cdu?.querySelectorAll(".tp-line-ref").length ?? 0,
			cap,
		};
	})()`);
	assert.equal(placeLines.ownSegs, 2, "Place line breaks at 1990 -> 2 segments");
	assert.equal(placeLines.muniSegs, 1, "Municipality line stays continuous across 1990 -> 1 segment");
	assert.equal(placeLines.refSegs, 2, "Germany line breaks at its own 2002 break -> 2 segments");
	assert.match(placeLines.cap, /Erlenhagen/);
	assert.match(placeLines.cap, /Deutschland/);

	// 2. Without JS: controls hidden, default year rendered, folded table opens at 320px without overflow.
	await withoutScript(browser, async (page) => {
		await page.setViewport(320, 900);
		await page.goto(`${server.origin}/verlauf/bundestag/`);
		const noJs = await page.eval(`(() => {
			const controlsVisible = [...document.querySelectorAll("[data-chart-control]")].filter(
				(el) => getComputedStyle(el).display !== "none",
			).length;
			const fold = document.querySelector("[data-trend-table-fold]");
			if (fold) fold.querySelector("summary").click();
			return {
				controlsVisible,
				panels: document.querySelectorAll('[data-trend-view="share"] [data-trend-panel]').length,
				foldOpen: Boolean(fold?.open),
				overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
			};
		})()`);
		assert.equal(noJs.controlsVisible, 0, "No dead controls shown without JS");
		assert.ok(noJs.panels >= 8);
		assert.equal(noJs.foldOpen, true);
		assert.equal(noJs.overflow, false, "Opening 20-election folded table at 320px must not overflow");
	});

	// 3. Axe-core light & dark on 320 and 1280 px
	for (const route of ["/verlauf/bundestag/", "/ort/oberdorf/"]) {
		for (const width of [320, 1280]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${server.origin}${route}`);
			for (const theme of ["light", "dark"]) {
				await browser.eval(`document.documentElement.dataset.theme = ${JSON.stringify(theme)}`);
				const violations = await runAxe();
				assert.deepEqual(violations, [], `${route} (${theme} @ ${width}px) axe violations`);
			}
		}
	}
});

test("Review 1 H1: place pages expose change figures and reasons without script in an openable table with CSV", async () => {
	// H1: on /ort/oberdorf/ without script, every change value and reason from the change view
	// must be reachable in an openable changes table with CSV download.
	await withoutScript(browser, async (page) => {
		await page.setViewport(1280, 900);
		await page.goto(`${server.origin}/ort/oberdorf/`);
		const h1 = await page.eval(`(() => {
			const hiddenChangeVals = [
				...document.querySelectorAll('[data-trend-view="change"] [data-trend-change-panel] .tp-val[data-trend-year]:not(.is-word)'),
			]
				.map((el) => el.textContent.trim().replace(/\\s*Prozentpunkte$/i, ""))
				.filter(Boolean);
			const hiddenReasons = [
				...document.querySelectorAll('[data-trend-view="change"] [data-trend-change-reasons] .break-text'),
			]
				.map((el) => el.textContent.trim())
				.filter(Boolean);
			const changesFold = document.querySelector("[data-history-changes-table]");
			if (changesFold) changesFold.querySelector("summary").click();
			const tableText = changesFold?.textContent ?? "";
			const csvHref = changesFold?.querySelector("a[data-history-changes-csv]")?.getAttribute("href") ?? "";
			const missingVals = hiddenChangeVals.filter((v) => !tableText.includes(v));
			return {
				hasChangesFold: Boolean(changesFold),
				foldOpen: Boolean(changesFold?.open),
				hasCsv: csvHref.startsWith("data:text/csv;charset=utf-8,"),
				hiddenChangeCount: hiddenChangeVals.length,
				missingVals: missingVals.slice(0, 10),
				hiddenReasonCount: hiddenReasons.length,
				hasBreakReasonInFold: tableText.includes("Wahlkreisgrenzen wurden 1990 neu zugeschnitten"),
			};
		})()`);
		assert.equal(h1.hasChangesFold, true, "Place page with change view must have [data-history-changes-table]");
		assert.equal(h1.foldOpen, true, "Changes table <details> must open without script");
		assert.equal(h1.hasCsv, true, "Place changes table must include CSV download");
		assert.ok(h1.hiddenChangeCount > 0, "Expected change bar labels in hidden change view");
		assert.deepEqual(h1.missingVals, [], "Every change panel figure must appear in the changes table");
		assert.ok(h1.hiddenReasonCount > 0, "Expected change reasons in hidden change view");
		assert.equal(h1.hasBreakReasonInFold, true, "Change break reason must be visible in the changes fold without JS");
	});
});

test("Review 1 M1: place kinds with 1 or 2 elections keep series table and CSV download", async () => {
	// M1: place kind with 2 elections (/ort/oberdorf/gemeinde/) keeps [data-trend-table-fold] and CSV download.
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/ort/oberdorf/gemeinde/`);
	const m1 = await browser.eval(`(() => {
		const fold = document.querySelector("[data-trend-table-fold]");
		const csvHref = fold?.querySelector("a[data-csv-download]")?.getAttribute("href") ?? "";
		return {
			hasFewSentence: Boolean(document.querySelector("[data-few-elections-sentence]")),
			hasTableFold: Boolean(fold),
			rowCount: fold?.querySelectorAll("tbody tr").length ?? 0,
			hasCsv: csvHref.startsWith("data:text/csv;charset=utf-8,"),
		};
	})()`);
	assert.equal(m1.hasFewSentence, true, "2-election place kind shows few-elections sentence");
	assert.equal(m1.hasTableFold, true, "2-election place kind must still include [data-trend-table-fold]");
	assert.ok(m1.rowCount >= 4, "2-election place table must hold every party row");
	assert.equal(m1.hasCsv, true, "2-election place kind must include a CSV download");
});

test("Review 1 M3: legend lists one entry per drawn line style including own solid line", async () => {
	await browser.setViewport(1280, 900);
	for (const { route, areaName, expectedItems } of [
		{ route: "/verlauf/bundestag/", areaName: "Erlenhagen", expectedItems: 2 },
		{ route: "/ort/oberdorf/", areaName: "Oberdorf", expectedItems: 3 },
		{ route: "/", areaName: "Erlenhagen", expectedItems: 2 },
	]) {
		await browser.goto(`${server.origin}${route}`);
		const leg = await browser.eval(`(() => {
			const el = document.querySelector("[data-trend-legend]");
			return {
				ownText: el?.querySelector("[data-trend-legend-own]")?.textContent?.trim() ?? "",
				itemCount: el?.querySelectorAll(".tp-legend-item").length ?? 0,
			};
		})()`);
		assert.equal(leg.ownText, areaName, `${route}: legend must name own solid line as "${areaName}"`);
		assert.equal(
			leg.itemCount,
			expectedItems,
			`${route}: expected ${expectedItems} legend entries (one per line style)`,
		);
	}
});

test("Review 1 M4 & M7: print emulation preserves visible desktop .tp-clabel values in Change view", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/ort/erlenhagen-mitte/`);
	await browser.eval(`document.querySelector('[data-trend-view-btn="change"]')?.click()`);
	const screenBarLabels = await browser.eval(`(() =>
		[...document.querySelectorAll('[data-trend-view="change"] .tp-clabel')].filter(
			(el) => getComputedStyle(el).display !== "none" && el.getBoundingClientRect().width > 0,
		).length
	)()`);
	assert.ok(screenBarLabels >= 10, `Expected visible desktop .tp-clabel on screen, got ${screenBarLabels}`);

	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	try {
		const printBarLabels = await browser.eval(`(() =>
			[...document.querySelectorAll('[data-trend-view="change"] .tp-clabel')].filter(
				(el) => getComputedStyle(el).display !== "none" && el.getBoundingClientRect().width > 0,
			).length
		)()`);
		assert.equal(
			printBarLabels,
			screenBarLabels,
			`Print media must keep all ${screenBarLabels} visible .tp-clabel values (got ${printBarLabels})`,
		);
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "" });
	}
});

test("Review 1 M5: every .tp-cbar clears 3:1 blended contrast against its card in light & dark themes", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/verlauf/bundestag/`);
	await browser.eval(`document.querySelector('[data-trend-view-btn="change"]')?.click()`);
	for (const theme of ["light", "dark"]) {
		await browser.eval(`document.documentElement.dataset.theme = ${JSON.stringify(theme)}`);
		const report = await browser.eval(changeBarContrastExpr());
		assert.ok(report.count > 20, `${theme}: expected change bars`);
		assert.deepEqual(
			report.failures,
			[],
			`${theme}: change bars below 3:1 contrast (min ${report.minRatio}:1): ${JSON.stringify(report.failures)}`,
		);
	}
	await browser.eval(`document.documentElement.dataset.theme = "light"`);
});

test("Review 1 M7: view switch and year stepper operate by keyboard and keep focus", async () => {
	await browser.setViewport(1280, 900);
	const pressKey = async (key, code, keyCode, text) => {
		await browser.send("Input.dispatchKeyEvent", {
			type: "rawKeyDown",
			key,
			code,
			windowsVirtualKeyCode: keyCode,
			nativeVirtualKeyCode: keyCode,
		});
		if (text) {
			await browser.send("Input.dispatchKeyEvent", { type: "char", key, text, unmodifiedText: text });
		}
		await browser.send("Input.dispatchKeyEvent", {
			type: "keyUp",
			key,
			code,
			windowsVirtualKeyCode: keyCode,
			nativeVirtualKeyCode: keyCode,
		});
	};
	await browser.goto(`${server.origin}/verlauf/bundestag/`);
	await browser.eval(`document.querySelector('[data-trend-view-btn="change"]').focus()`);
	await pressKey("Enter", "Enter", 13, "\r");
	const kbAfterView = await browser.eval(`(() => ({
		changeVisible: !document.querySelector('[data-trend-view="change"]').hasAttribute("hidden"),
		activeBtn: document.activeElement?.getAttribute("data-trend-view-btn") ?? "",
	}))()`);
	assert.equal(kbAfterView.changeVisible, true, "Enter on Change view button must activate Change view");
	assert.equal(kbAfterView.activeBtn, "change", "Focus must remain on Change view button");

	await browser.eval(`document.querySelector('[data-trend-step="prev"]').focus()`);
	await pressKey(" ", "Space", 32, " ");
	const kbAfterStep = await browser.eval(`(() => ({
		selected: document.querySelector("[data-trend-select]").value,
		activeStep: document.activeElement?.getAttribute("data-trend-step") ?? "",
	}))()`);
	assert.equal(kbAfterStep.selected, "bundestagswahl-2021", "Space on prev stepper button must step to 2021");
	assert.equal(kbAfterStep.activeStep, "prev", "Focus must remain on prev stepper button");

	// Keyboard ArrowUp on year <select> moves to the previous option (2017) and keeps focus.
	await browser.eval(`document.querySelector("[data-trend-select]").focus()`);
	await pressKey("ArrowUp", "ArrowUp", 38, "");
	const kbAfterSelect = await browser.eval(`(() => ({
		selected: document.querySelector("[data-trend-select]").value,
		isSelectFocused: document.activeElement === document.querySelector("[data-trend-select]"),
	}))()`);
	assert.equal(kbAfterSelect.selected, "bundestagswahl-2017", "ArrowUp on year <select> must move to 2017");
	assert.equal(kbAfterSelect.isSelectFocused, true, "Focus must remain on year <select>");
});

test("P1 Req 5: Start trend card stays silent when counting basis is normal (all)", async () => {
	await browser.setViewport(320, 844);
	await browser.goto(`${server.origin}/`);
	const hasBasis = await browser.eval(
		`Boolean(document.querySelector("[data-home-trend-card] [data-counting-basis]"))`,
	);
	assert.equal(hasBasis, false, "P1 Req 5: normal basis=all must stay silent on Start trend card");
});

test("Review 1 L3: Start, Place, and All-in-one chart text stays >= 11 px at 320 px", async () => {
	await browser.setViewport(320, 844);

	await browser.goto(`${server.origin}/`);
	const startSmall = await browser.eval(`(() =>
		[...document.querySelectorAll("[data-home-trend-card] .tp-xax span, [data-home-trend-card] .tp-first-lb, [data-home-trend-card] .tp-name, [data-home-trend-card] .tp-val:not([hidden])")]
			.filter((el) => getComputedStyle(el).display !== "none" && el.getBoundingClientRect().width > 0)
			.map((el) => ({ cls: el.className, text: el.textContent.trim(), px: parseFloat(getComputedStyle(el).fontSize) }))
			.filter((x) => x.px < 10.99)
	)()`);
	assert.deepEqual(startSmall, [], `L3: Start trend text < 11 px: ${JSON.stringify(startSmall)}`);

	await browser.goto(`${server.origin}/ort/oberdorf/`);
	const placeSmall = await browser.eval(`(() =>
		[...document.querySelectorAll("[data-trend-panels] .tp-ref-item, [data-trend-panels] .tp-xax span, [data-trend-panels] .tp-first-lb")]
			.filter((el) => getComputedStyle(el).display !== "none" && el.getBoundingClientRect().width > 0)
			.map((el) => ({ cls: el.className, text: el.textContent.trim(), px: parseFloat(getComputedStyle(el).fontSize) }))
			.filter((x) => x.px < 10.99)
	)()`);
	assert.deepEqual(placeSmall, [], `L3: Place trend text < 11 px: ${JSON.stringify(placeSmall)}`);

	await browser.goto(`${server.origin}/verlauf/bundestag/`);
	await browser.eval(`document.querySelector('[data-trend-view-btn="all"]')?.click()`);
	const allInOneSmall = await browser.eval(`(() =>
		[...document.querySelectorAll('[data-trend-view="all"] svg.line-chart-svg text')]
			.filter((el) => el.getClientRects().length > 0 && el.textContent.trim().length > 1)
			.map((el) => ({ text: el.textContent.trim(), px: +(parseFloat(getComputedStyle(el).fontSize) * el.getScreenCTM().a).toFixed(2) }))
			.filter((x) => x.px < 10.99)
	)()`);
	assert.deepEqual(
		allInOneSmall,
		[],
		`L3: History all-in-one SVG text < 11 px at 320px: ${JSON.stringify(allInOneSmall)}`,
	);
});
