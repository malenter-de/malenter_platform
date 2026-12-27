// Headless Chromium regression tests reproducing review_1 findings before fixing:
// - H1: Phone (375 px) with > 6 unfolded parties: votes switch & 7th party focus

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";

const distDir = ensureFixtureDist();
let server;
let browser;

before(async () => {
	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(findHeadlessChrome());
});

after(async () => {
	await browser?.close();
	await server?.close();
});

test("H1: phone (375 px) with 7 unfolded parties keeps votes unit across all charts and reveals 7th party on focus", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-h1-seven-parties-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	let sevenServer;
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const histPath = path.join(apiDir, "v1/elections/039990001001/history/federal.json");
		const hist = JSON.parse(await readFile(histPath, "utf8"));
		const seventh = hist.series.find((s) => s.contest === "second_vote" && s.party.key === "bsw");
		assert.ok(seventh, "Expected BSW in federal history fixture");
		seventh.folded = false;
		await writeFile(histPath, JSON.stringify(hist), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `7-party build failed:\n${res.stderr}`);
		sevenServer = await startStaticServer(outDir);

		await browser.setViewport(375, 900);
		await browser.goto(`${sevenServer.origin}/verlauf/bundestag/`);

		const result = await browser.eval(`(() => {
			const scope = document.querySelector("[data-chart-scope]");
			scope.querySelector('[data-chart-unit-btn="votes"]').click();

			// Every visible or expandable narrow unfolded chart must have unit "Stimmen" (no "%" fold left outside).
			const visibleSvgs = [
				...scope.querySelectorAll("[data-line-chart] svg.chart-svg-narrow, [data-line-chart] svg.chart-svg-narrow-extra"),
			].filter((svg) => {
				if (svg.closest("[hidden]") || svg.closest(".folded-box")) return false;
				return getComputedStyle(svg).display !== "none" || Boolean(svg.closest("details[data-narrow-extra-series]"));
			});
			const units = visibleSvgs.map((svg) => svg.querySelector(".axis-unit")?.textContent?.trim() ?? "");

			const votesPanel = scope.querySelector('[data-chart-unit-panel="votes"]');
			const votesNarrowParties = [
				...votesPanel.querySelectorAll(".chart-svg-narrow [data-series-party], .chart-svg-narrow-extra [data-series-party]"),
			].map((el) => el.getAttribute("data-series-party"));

			// Click 7th party chip (bsw) and assert its highlighted line is actually visible on screen.
			scope.querySelector('[data-chart-party-btn="bsw"]').click();
			const bswLines = [...votesPanel.querySelectorAll('[data-series-party="bsw"].is-highlighted')].filter((el) => {
				const r = el.getBoundingClientRect();
				return r.width > 0 && r.height > 0;
			});
			return { units, votesNarrowParties, bswVisibleCount: bswLines.length };
		})()`);

		assert.ok(result.units.length > 0, "Expected at least one chart SVG in votes mode");
		assert.ok(
			result.units.every((u) => u === "Stimmen"),
			`Every showable chart in votes mode must have unit "Stimmen", got: ${JSON.stringify(result.units)}`,
		);
		assert.equal(
			new Set(result.votesNarrowParties).size,
			7,
			`Expected all 7 unfolded parties in votes narrow chart(s), got ${result.votesNarrowParties.length}`,
		);
		assert.ok(result.bswVisibleCount >= 1, "Clicking the 7th party chip must reveal its highlighted line on phone");
	} finally {
		if (sevenServer) await sevenServer.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});
