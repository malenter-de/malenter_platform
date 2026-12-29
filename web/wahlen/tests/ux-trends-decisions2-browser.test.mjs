// Headless Chromium tests for Decisions 2 (2026-12-29):
// - Item 8: One party, one mark across Start, History (DE/EN), and Place pages
// - Item 9: Share & Change grid value labels visible without touching lines, markers, bars, or labels
// - Item 10: First-value label strictly nearer to own first point than any reference/municipality first point

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, rm } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";
import { prepareInventedTrendsApi } from "./helpers/invented-trends-fixture.mjs";
import { firstLabelSvgCollisionExpr } from "./helpers/trends-browser-checks.mjs";

let tmpBase;
let distDir;
let server;
let browser;

before(async () => {
	const chromeBin = findHeadlessChrome();
	assert.ok(chromeBin, "Expected headless Chromium binary for decisions2 browser tests");

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	tmpBase = await mkdtemp(path.join(astroCache, "test-ux-decisions2-"));
	const apiDir = path.join(tmpBase, "api");
	distDir = path.join(tmpBase, "dist");
	await cp(fixtureApiDir, apiDir, { recursive: true });
	await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
	await prepareInventedTrendsApi(apiDir);

	const res = runWahlenBuild(apiDir, distDir);
	assert.equal(res.status, 0, `Decisions2 fixture build failed:\n${res.stdout}\n${res.stderr}`);

	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
	if (tmpBase) await rm(tmpBase, { recursive: true, force: true });
});

test("Decisions2 #8: same party keeps identical marker shape on Start, History (DE/EN), and Place pages", async () => {
	await browser.setViewport(1280, 900);
	const readMarks = async (route) => {
		await browser.goto(`${server.origin}${route}`);
		return browser.eval(`(() => {
			const out = {};
			for (const p of document.querySelectorAll('[data-trend-view="share"] [data-trend-panel]')) {
				const key = p.getAttribute("data-trend-panel");
				const mark = p.querySelector(".party-shape-mark");
				const shape = mark?.getAttribute("data-marker-shape") ?? mark?.innerHTML?.trim() ?? "";
				if (key) out[key] = shape;
			}
			return out;
		})()`);
	};

	const startMarks = await readMarks("/");
	const histDeMarks = await readMarks("/verlauf/bundestag/");
	const histEnMarks = await readMarks("/en/history/federal/");
	const place1Marks = await readMarks("/ort/oberdorf/");
	const place2Marks = await readMarks("/ort/erlenhagen-mitte/");

	assert.ok(Object.keys(histDeMarks).length >= 6, "Expected >= 6 panels on History");
	for (const [label, marks] of [
		["start", startMarks],
		["historyDe", histDeMarks],
		["place1", place1Marks],
		["place2", place2Marks],
	]) {
		const vals = Object.values(marks);
		assert.equal(new Set(vals).size, vals.length, `${label} must give distinct marks to all panels`);
	}

	for (const [party, shape] of Object.entries(histDeMarks)) {
		assert.equal(startMarks[party], shape, `Start mark for ${party} must match History`);
		assert.equal(histEnMarks[party], shape, `EN mark for ${party} must match DE`);
		if (place1Marks[party]) assert.equal(place1Marks[party], shape, `Oberdorf mark for ${party} must match History`);
		if (place2Marks[party]) {
			assert.equal(place2Marks[party], shape, `Erlenhagen-Mitte mark for ${party} must match History`);
		}
	}
});

test("Decisions2 #9 & #10: grid value labels render cleanly without overlap and first-value labels stay nearer to own dot", async () => {
	for (const width of [390, 1280]) {
		await browser.setViewport(width, 900);
		for (const route of ["/", "/verlauf/bundestag/", "/ort/oberdorf/", "/ort/erlenhagen-mitte/"]) {
			await browser.goto(`${server.origin}${route}`);
			const shareCheck = await browser.eval(`(() => {
				const panels = [...document.querySelectorAll('[data-trend-view="share"] [data-trend-panel]')];
				const visibleGridLabels = panels.flatMap((p) =>
					[...p.querySelectorAll(".tp-gy-lb")].filter(
						(el) => getComputedStyle(el).display !== "none" && el.getBoundingClientRect().width > 0,
					),
				);
				const topWithPct = visibleGridLabels.filter((el) => /%/.test(el.textContent ?? ""));
				return { panelCount: panels.length, gridLabelCount: visibleGridLabels.length, topWithPctCount: topWithPct.length };
			})()`);
			assert.ok(
				shareCheck.topWithPctCount >= Math.min(1, shareCheck.panelCount),
				`${route} @ ${width}px: expected visible top grid value labels with %, got ${JSON.stringify(shareCheck)}`,
			);
			if (width >= 1280) {
				assert.ok(
					shareCheck.gridLabelCount > shareCheck.topWithPctCount,
					`${route} @ 1280px: expected middle grid value labels too, got ${JSON.stringify(shareCheck)}`,
				);
			}
			const collisions = await browser.eval(firstLabelSvgCollisionExpr());
			assert.deepEqual(collisions, [], `${route} @ ${width}px: label collided with SVG geometry`);
		}

		// Also verify Change view grid scale labels render cleanly without overlapping bars or labels.
		for (const route of ["/verlauf/bundestag/", "/ort/erlenhagen-mitte/"]) {
			await browser.goto(`${server.origin}${route}`);
			await browser.eval(`document.querySelector('[data-trend-view-btn="change"]')?.click()`);
			const changeCheck = await browser.eval(`(() => {
				const rectsOverlap = (a, b) =>
					a.width > 1 && b.width > 1 && a.height > 1 && b.height > 1 &&
					a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
				const panels = [...document.querySelectorAll('[data-trend-view="change"] [data-trend-change-panel]')];
				let labelCount = 0;
				const overlaps = [];
				for (const p of panels) {
					const glbs = [...p.querySelectorAll(".tp-cgy-lb")].filter(
						(el) => getComputedStyle(el).display !== "none" && el.getBoundingClientRect().width > 0,
					);
					labelCount += glbs.length;
					const obstacles = [...p.querySelectorAll(".tp-cbar, .tp-clabel, .tp-cword, .tp-cmissing")].filter(
						(el) => getComputedStyle(el).display !== "none" && el.getBoundingClientRect().width > 0,
					);
					for (const g of glbs) {
						const gr = g.getBoundingClientRect();
						for (const o of obstacles) {
							if (rectsOverlap(gr, o.getBoundingClientRect())) {
								overlaps.push(p.getAttribute("data-trend-change-panel") + ": " + g.textContent.trim());
							}
						}
					}
				}
				return { labelCount, overlaps };
			})()`);
			assert.ok(changeCheck.labelCount > 0, `${route} Change @ ${width}px: expected visible scale labels`);
			assert.deepEqual(changeCheck.overlaps, [], `${route} Change @ ${width}px: scale label overlapped obstacle`);
		}
	}
});
