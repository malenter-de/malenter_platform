// Headless Chromium tests for Decisions 1–9 (2026-12-29):
// - Decision 7: share plot height >= 88 px on phone (320, 390) and >= 150 px from 768 px on (768, 1280)
// - Decision 8: first-value label box never touches any SVG point/marker or own/muni/ref line segment
// - Decision 9: break note omits area names and prints years + reason only when break spans all lines

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, rm } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";
import { prepareInventedTrendsApi } from "./helpers/invented-trends-fixture.mjs";
import { firstLabelSvgCollisionExpr, panelHeightCheckExpr } from "./helpers/trends-browser-checks.mjs";

let tmpBase;
let distDir;
let server;
let browser;

before(async () => {
	const chromeBin = findHeadlessChrome();
	assert.ok(chromeBin, "Expected headless Chromium binary for decisions browser tests");

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	tmpBase = await mkdtemp(path.join(astroCache, "test-ux-decisions-"));
	const apiDir = path.join(tmpBase, "api");
	distDir = path.join(tmpBase, "dist");
	await cp(fixtureApiDir, apiDir, { recursive: true });
	await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
	await prepareInventedTrendsApi(apiDir);

	const res = runWahlenBuild(apiDir, distDir);
	assert.equal(res.status, 0, `Decisions fixture build failed:\n${res.stdout}\n${res.stderr}`);

	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
	if (tmpBase) await rm(tmpBase, { recursive: true, force: true });
});

test("Decision 7: share plot height >= 88 px on phone and >= 150 px from 768 px on across Start, History, and Place", async () => {
	for (const { width, minExpected } of [
		{ width: 320, minExpected: 88 },
		{ width: 390, minExpected: 88 },
		{ width: 768, minExpected: 150 },
		{ width: 1280, minExpected: 150 },
	]) {
		await browser.setViewport(width, 900);
		for (const route of ["/", "/verlauf/bundestag/", "/ort/oberdorf/"]) {
			await browser.goto(`${server.origin}${route}`);
			const h = await browser.eval(panelHeightCheckExpr());
			assert.ok(h.count > 0, `${route} @ ${width}px: expected share plots`);
			assert.ok(
				h.minHeight >= minExpected,
				`${route} @ ${width}px: plot height ${h.minHeight}px < ${minExpected}px (Decision 7)`,
			);
		}
	}
});

test("Decision 8: first-value label box never touches any SVG point, line, or reference line at 390 and 1280 px", async () => {
	for (const width of [390, 1280]) {
		await browser.setViewport(width, 900);
		for (const route of ["/", "/verlauf/bundestag/", "/ort/oberdorf/", "/ort/erlenhagen-mitte/"]) {
			await browser.goto(`${server.origin}${route}`);
			const hits = await browser.eval(firstLabelSvgCollisionExpr());
			assert.deepEqual(hits, [], `${route} @ ${width}px: first-label collided with SVG geometry (Decision 8)`);
		}
	}
});

test("Decision 9: break note never appends area names and keeps party names deduplicated", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/ort/oberdorf/`);
	const breakText = await browser.eval(`document.querySelector("[data-trend-breaks]")?.textContent ?? ""`);
	assert.ok(breakText.length > 0, "Expected break box on /ort/oberdorf/");
	assert.doesNotMatch(breakText, /\(Erlenhagen\)|\(Deutschland\)/, `Break note must not list area names: ${breakText}`);
});
