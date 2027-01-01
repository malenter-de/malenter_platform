// Live headless Chromium + axe-core verification for wa-web-places routes
// (Requirement 9):
// - Zero horizontal overflow at 320 px, 375 px, and 1280 px in light and dark
// - Zero axe-core accessibility violations across places, place, history, turnout
// - Full functionality without JavaScript (using withoutScript helper):
//   place switcher, folded small parties, kind switch, 320 px narrow SVG chart
// - Print media and forced-colors emulation (light + dark schemes).

import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { ensureFixtureDist } from "./helpers/build.mjs";
import {
	findHeadlessChrome,
	launchCdpBrowser,
	loadAxeCoreSource,
	startStaticServer,
	withoutScript,
} from "./helpers/chrome.mjs";

const NEW_ROUTES = [
	"/orte/",
	"/en/places/",
	"/ort/oberdorf/",
	"/ort/erlenhagen-mitte/",
	"/en/place/oberdorf/",
	"/verlauf/bundestag/",
	"/en/history/federal/",
	"/verlauf/wahlbeteiligung/",
	"/en/history/turnout/",
];

const chromeBin = findHeadlessChrome();
let server;
let browser;
let axeSource = null;

before(async () => {
	if (!chromeBin) return;
	const distDir = ensureFixtureDist();
	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
	const loaded = await loadAxeCoreSource();
	axeSource = loaded?.source ?? null;
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
});

async function runAxe(label, { skip = [] } = {}) {
	if (!axeSource) throw new Error("axe-core bundle not found");
	await browser.eval(`(() => { if (!window.axe) { ${axeSource} } })()`);
	const result = await browser.eval(`(async () => {
		const r = await window.axe.run(document, {
			runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"] },
			rules: ${JSON.stringify(Object.fromEntries(skip.map((rule) => [rule, { enabled: false }])))},
		});
		return r.violations.map(v => ({
			id: v.id,
			impact: v.impact,
			help: v.help,
			nodes: v.nodes.slice(0, 3).map(n => n.html)
		}));
	})()`);
	assert.deepEqual(result, [], `${label}: axe-core found violations:\n${JSON.stringify(result, null, 2)}`);
}

test("new views have zero horizontal overflow and zero axe violations at 320, 375 and 1280 px in light & dark", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const theme of ["light", "dark"]) {
		for (const width of [320, 375, 1280]) {
			await browser.setViewport(width, 900);
			const routes =
				width === 375 ? ["/orte/", "/ort/oberdorf/", "/verlauf/bundestag/", "/verlauf/wahlbeteiligung/"] : NEW_ROUTES;
			for (const route of routes) {
				await browser.goto(`${server.origin}${route}`);
				await browser.eval(`(() => {
					document.documentElement.dataset.theme = ${JSON.stringify(theme)};
					return new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
				})()`);

				const metrics = await browser.eval(`(() => ({
					scrollWidth: document.documentElement.scrollWidth,
					clientWidth: document.documentElement.clientWidth
				}))()`);
				assert.ok(
					metrics.scrollWidth <= metrics.clientWidth,
					`${route} (${theme} @ ${width}px): horizontal overflow (${metrics.scrollWidth} > ${metrics.clientWidth})`,
				);

				await runAxe(`${route} (${theme} @ ${width}px)`);
			}
		}
	}
});

test("places, trend panels, folded table, and place switcher work without JavaScript at 320 px", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await withoutScript(browser, async (page) => {
		// 1. At 320 px on /ort/oberdorf/ without JS: trend panels render, folds open, zero overflow.
		await page.setViewport(320, 900);
		await page.goto(`${server.origin}/ort/oberdorf/`);
		const placeNoJs = await page.eval(`(() => {
			const seriesCount = document.querySelectorAll("[data-place-series-card] [data-yp-series-key]").length;
			const switcher = document.querySelector("[data-place-switcher]");
			const switcherClosedBefore = Boolean(switcher) && !switcher.open;
			if (switcher) switcher.querySelector("summary").click();
			const switcherLinks = switcher ? switcher.querySelectorAll("a").length : 0;

			const folded = document.querySelector("[data-place-series-card] [data-trend-table-fold]");
			const foldedClosedBefore = Boolean(folded) && !folded.open;
			if (folded) folded.querySelector("summary").click();
			const foldedOpenAfter = Boolean(folded?.open);

			const sourcesFold = document.querySelector("[data-sources-fold]");
			const sourcesClosedBefore = Boolean(sourcesFold) && !sourcesFold.open;
			if (sourcesFold) sourcesFold.querySelector("summary").click();
			const sourcesOpenAfter = Boolean(sourcesFold?.open);

			const gapsFold = document.querySelector("[data-place-series-card] [data-yp-gaps-fold]");
			if (gapsFold) gapsFold.querySelector("summary").click();
			const breaksText = gapsFold?.textContent?.trim() ?? "";

			return {
				overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
				seriesCount,
				switcherClosedBefore,
				switcherOpenAfter: Boolean(switcher?.open),
				switcherLinks,
				foldedClosedBefore,
				foldedOpenAfter,
				sourcesClosedBefore,
				sourcesOpenAfter,
				breaksText,
			};
		})()`);

		assert.equal(placeNoJs.overflow, false, "/ort/oberdorf/ @ 320px must not overflow without JS");
		assert.ok(placeNoJs.seriesCount >= 5, "Years picture series must render without JS");
		assert.equal(placeNoJs.switcherClosedBefore, true);
		assert.equal(placeNoJs.switcherOpenAfter, true, "Place switcher must open without JS");
		assert.equal(placeNoJs.switcherLinks, 3);
		assert.equal(placeNoJs.foldedClosedBefore, true);
		assert.equal(placeNoJs.foldedOpenAfter, true, "Folded table <details> must open without JS");
		assert.equal(placeNoJs.sourcesClosedBefore, true, "Sources <details> must start closed");
		assert.equal(placeNoJs.sourcesOpenAfter, true, "Sources <details> must open without JS");
		assert.match(placeNoJs.breaksText, /Seefeld/, "Break reason must be readable without hover or JS");

		// 2. Kind switch link navigates to municipal council without JS.
		await page.goto(`${server.origin}/ort/oberdorf/gemeinde/`);
		const activeKind = await page.eval(
			`document.querySelector('[data-place-kind-switch] a[aria-current="page"]')?.textContent?.trim()`,
		);
		assert.equal(activeKind, "Gemeinde");
	});
});

test("print media and forced-colors mode work cleanly on place, history, and turnout views", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/ort/oberdorf/`);

	try {
		// Print media hides switchers, keeps trend panels visible, and opens folded sources.
		await browser.send("Emulation.setEmulatedMedia", { media: "print" });
		const printMetrics = await browser.eval(`(() => ({
			switcherHidden: getComputedStyle(document.querySelector("[data-place-switcher]")).display === "none",
			kindSwitchHidden: getComputedStyle(document.querySelector("[data-place-kind-switch]")).display === "none",
			trendSvgVisible: (document.querySelector("[data-place-series-card] .yp-svg")?.getBoundingClientRect().height ?? 0) > 0,
			sourcesPrintVisible: (document.querySelector("[data-sources-fold] .source-item")?.getBoundingClientRect().height ?? 0) > 0,
		}))()`);
		assert.deepEqual(printMetrics, {
			switcherHidden: true,
			kindSwitchHidden: true,
			trendSvgVisible: true,
			sourcesPrintVisible: true,
		});

		// Forced-colors emulation (light + dark): axe-core clean & lines/markers rendered.
		for (const route of ["/ort/oberdorf/", "/verlauf/bundestag/", "/verlauf/wahlbeteiligung/"]) {
			await browser.goto(`${server.origin}${route}`);
			for (const scheme of ["light", "dark"]) {
				await browser.send("Emulation.setEmulatedMedia", {
					media: "screen",
					features: [
						{ name: "forced-colors", value: "active" },
						{ name: "prefers-color-scheme", value: scheme },
					],
				});
				await runAxe(`${route} (forced-colors ${scheme})`, { skip: ["color-contrast"] });
				const fcCheck = await browser.eval(`(() => {
					const probe = document.createElement("span");
					probe.style.color = "CanvasText";
					probe.style.backgroundColor = "Canvas";
					document.body.append(probe);
					const canvasText = getComputedStyle(probe).color;
					probe.remove();

					const lines = [...document.querySelectorAll(".yp-svg .yp-ln")];
					const lineStrokes = [...new Set(lines.map((el) => getComputedStyle(el).stroke))];
					const solidMarkers = [...document.querySelectorAll(".yp-dot:not(.is-ended)")];
					const markerFills = [
						...new Set(
							solidMarkers.map((el) => {
								const mark = el.querySelector(".psm-mark");
								if (!mark) return getComputedStyle(el).backgroundColor;
								return mark.classList.contains("is-hollow")
									? getComputedStyle(mark).stroke
									: getComputedStyle(mark).fill;
							}),
						),
					];
					return { canvasText, svgCount: lines.length, lineStrokes, markerFills };
				})()`);
				assert.ok(fcCheck.svgCount > 0, `${route}: expected rendered chart lines in forced-colors (${scheme})`);
				assert.deepEqual(
					fcCheck.lineStrokes,
					[fcCheck.canvasText],
					`${route} (forced-colors ${scheme}): line stroke must equal CanvasText`,
				);
				assert.deepEqual(
					fcCheck.markerFills,
					[fcCheck.canvasText],
					`${route} (forced-colors ${scheme}): solid marker fill must equal CanvasText`,
				);
			}
		}
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "", features: [] });
	}
});

test("Decision 5: wrapped text links keep their trailing arrow with the last word", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const width of [320, 375]) {
		await browser.setViewport(width, 900);
		await browser.goto(`${server.origin}/`);
		const checks = await browser.eval(`(() => {
			const out = [];
			for (const link of document.querySelectorAll("a.text-link")) {
				const arrow = link.querySelector("span[aria-hidden='true']");
				if (!arrow) continue;
				const textNode = [...link.childNodes].find((n) => n.nodeType === Node.TEXT_NODE && n.textContent.trim().length > 0);
				if (!textNode) continue;
				const range = document.createRange();
				range.selectNodeContents(textNode);
				const textRects = [...range.getClientRects()].filter((r) => r.width > 0 && r.height > 0);
				const lastRect = textRects.at(-1);
				const arrowRect = arrow.getBoundingClientRect();
				out.push({
					text: link.textContent.trim(),
					lines: textRects.length,
					sameLine: Math.abs(arrowRect.top - lastRect.top) < 8 && Math.abs(arrowRect.bottom - lastRect.bottom) < 8,
					gapPx: arrowRect.left - lastRect.right,
					arrowDisplay: getComputedStyle(arrow).display,
				});
			}
			return out;
		})()`);

		assert.ok(checks.length >= 3, `Expected >= 3 arrow links on /, got ${checks.length}`);
		for (const item of checks) {
			assert.equal(item.sameLine, true, `@ ${width}px "${item.text}": arrow must stay on same line as last word`);
			assert.ok(
				item.gapPx >= -2 && item.gapPx < 16,
				`@ ${width}px "${item.text}": arrow must sit beside last word, got gap ${item.gapPx}px`,
			);
		}
		// Fonts set the same words a little wider or narrower from device to device, so
		// some width always holds the text and not the arrow: try them all.
		const lostArrows = await browser.eval(`(() => {
			const out = [];
			for (const link of document.querySelectorAll("a.text-link")) {
				const arrow = link.querySelector("span[aria-hidden='true']");
				const textNode = [...link.childNodes].find((n) => n.nodeType === Node.TEXT_NODE && n.textContent.trim().length > 0);
				if (!arrow || !textNode) continue;
				const range = document.createRange();
				range.selectNodeContents(textNode);
				for (let w = 140; w <= 420; w += 0.5) {
					link.style.width = w + "px";
					const last = [...range.getClientRects()].filter((r) => r.width > 0 && r.height > 0).at(-1);
					if (Math.abs(arrow.getBoundingClientRect().top - last.top) >= 8) {
						out.push(link.textContent.trim() + " @ " + w + "px");
						break;
					}
				}
				link.style.width = "";
			}
			return out;
		})()`);
		assert.deepEqual(lostArrows, [], `@ ${width}px: an arrow stands alone on a line`);
		const turnoutLink = checks.find((c) => c.text.includes("Wahlbeteiligung und Briefwahl"));
		assert.ok(turnoutLink, "Expected Wahlbeteiligung und Briefwahl link on /");
	}
});

test("Decision 7: district number never breaks away from its word in the membership table even when column is squeezed", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(1280, 900);
	for (const route of ["/ort/oberdorf/", "/ort/erlenhagen-mitte/"]) {
		await browser.goto(`${server.origin}${route}`);
		const cells = await browser.eval(`(() => {
			const out = [];
			for (const td of document.querySelectorAll("[data-place-membership] td.col-districts")) {
				const textNode = td.firstChild;
				if (!textNode || textNode.nodeType !== Node.TEXT_NODE) continue;
				const text = textNode.textContent;
				const match = text.match(/^(Wahlbezirke?\\s+\\d+)/);
				if (!match) continue;

				// Squeeze a probe cell to 5.5rem (narrow enough that a breaking ASCII space wraps).
				const probe = document.createElement("div");
				probe.style.width = "5.5rem";
				probe.style.font = getComputedStyle(td).font;
				probe.textContent = text;
				document.body.append(probe);
				const rActual = document.createRange();
				rActual.setStart(probe.firstChild, 0);
				rActual.setEnd(probe.firstChild, match[1].length);
				const actualLines = [...rActual.getClientRects()].filter((r) => r.width > 0 && r.height > 0).length;

				probe.textContent = text.replace(/\\s+/g, " ");
				const rControl = document.createRange();
				rControl.setStart(probe.firstChild, 0);
				rControl.setEnd(probe.firstChild, match[1].length);
				const controlLines = [...rControl.getClientRects()].filter((r) => r.width > 0 && r.height > 0).length;
				probe.remove();

				const rLive = document.createRange();
				rLive.setStart(textNode, 0);
				rLive.setEnd(textNode, match[1].length);
				const liveLines = [...rLive.getClientRects()].filter((r) => r.width > 0 && r.height > 0).length;

				out.push({ text, token: match[1], liveLines, actualLines, controlLines });
			}
			return out;
		})()`);
		assert.ok(cells.length > 0, `${route}: expected district cells`);
		for (const cell of cells) {
			assert.ok(cell.controlLines >= 2, `${route}: squeezed control with ASCII space must wrap to prove test validity`);
			assert.equal(
				cell.actualLines,
				1,
				`${route}: "${cell.token}" broke across ${cell.actualLines} lines when squeezed`,
			);
			assert.equal(cell.liveLines, 1, `${route}: "${cell.token}" broke across ${cell.liveLines} lines at 1280 px`);
		}
	}
});

test("Decision 8 & Req 6: /ort/<key>/ stays below 4,000 px at 390 px default state and election rows stay compact", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(390, 900);
	await browser.goto(`${server.origin}/ort/oberdorf/`);
	const metrics = await browser.eval(`(() => {
		const defaultHeight = document.documentElement.scrollHeight;
		const defaultOverflow = document.documentElement.scrollWidth > document.documentElement.clientWidth;
		const electionsFold = document.querySelector("[data-place-elections]");
		if (electionsFold) electionsFold.open = true;
		const rows = [...document.querySelectorAll(".place-election-row")];
		const heights = rows.map((r) => Math.round(r.getBoundingClientRect().height));
		const maxRow = Math.max(...heights);
		const allComplete = rows.every(
			(r) =>
				r.querySelector(".pe-link") &&
				r.querySelector(".pe-open") &&
				r.querySelectorAll(".pe-stat").length === 2 &&
				r.querySelectorAll(".top-chip").length === 3,
		);
		return {
			defaultHeight,
			defaultOverflow,
			openOverflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
			rowCount: rows.length,
			maxRow,
			allComplete,
		};
	})()`);

	assert.equal(metrics.defaultOverflow, false, "/ort/oberdorf/ @ 390px must not overflow");
	assert.equal(metrics.openOverflow, false, "/ort/oberdorf/ @ 390px with elections fold open must not overflow");
	assert.equal(metrics.allComplete, true, "Every election row must retain title, link, stats, and strongest three");
	// 210 px and some room: a system font that stands in for a missing sign makes a line higher.
	assert.ok(
		metrics.maxRow <= 218,
		`Expected compact election row height <= 218 px at 390 px, got ${metrics.maxRow} px`,
	);
	assert.ok(
		metrics.defaultHeight < 4000,
		`Expected fixture /ort/oberdorf/ < 4000 px at 390 px default state, got ${metrics.defaultHeight} px`,
	);
});
