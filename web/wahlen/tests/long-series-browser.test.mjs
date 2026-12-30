// Browser long-series regression tests (Review 2 L5):
// Verifies a 16-election near-100% turnout series across EVERY visible text
// element inside each panel (axis years, grid values, first-value labels, panel
// titles, readouts) and Start rows, plus a 16-council build with the older
// councils fold opened, at 320 px and 1280 px.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";

const chromeBin = findHeadlessChrome();
let tmpBase = null;
let server = null;
let browser = null;

before(async () => {
	if (!chromeBin) return;
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	tmpBase = await mkdtemp(path.join(astroCache, "test-long-series-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	await cp(fixtureApiDir, apiDir, { recursive: true });
	await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

	const base = path.join(apiDir, "v1/elections/039990001001");

	// 16-election near-100% turnout series over 57 years.
	const years = [1976, 1980, 1983, 1987, 1990, 1994, 1998, 2002, 2005, 2009, 2013, 2017, 2021, 2025, 2029, 2033];
	const turnoutPath = path.join(base, "turnout.json");
	const turnout = JSON.parse(await readFile(turnoutPath, "utf8"));
	turnout.series[0].points = years.map((yr, idx) => ({
		election: `bundestagswahl-${yr}`,
		date: `${yr}-09-22`,
		turnout: {
			basis: "all",
			entitled: 5000 + idx * 50,
			voters: 4900 + idx * 40,
			turnout_percent: 98 - (idx % 3),
			turnout_of_100: 98 - (idx % 3),
			ballot_box_percent: null,
			with_card: 400 + idx * 80,
			with_card_percent: 8 + idx * 2,
			valid: 4850 + idx * 40,
			invalid: 50,
		},
		turnout_of_100: 98 - (idx % 3),
		joined: idx > 0,
		break_reason: null,
	}));
	await writeFile(turnoutPath, JSON.stringify(turnout, null, 2), "utf8");

	// 16-council series (current + 15 earlier councils -> 8 visible + 8 folded).
	const councilPath = path.join(base, "council.json");
	const council = JSON.parse(await readFile(councilPath, "utf8"));
	const proto = council.earlier[0];
	council.earlier = Array.from({ length: 15 }, (_, idx) => {
		const yr = 2018 - 3 * idx;
		return {
			...structuredClone(proto),
			election: `gemeindewahl-${yr}`,
			date: `${yr}-05-06`,
		};
	});
	await writeFile(councilPath, JSON.stringify(council, null, 2), "utf8");

	const res = runWahlenBuild(apiDir, outDir);
	assert.equal(res.status, 0, `16-election / 16-council build failed:\n${res.stderr}`);
	server = await startStaticServer(outDir);
	browser = await launchCdpBrowser(chromeBin);
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
	if (tmpBase) await rm(tmpBase, { recursive: true, force: true });
});

test("Review 2 L5: 16-election near-100% turnout panels and Start rows have zero text overlap across all labels", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const width of [320, 1280]) {
		await browser.setViewport(width, 900);
		await browser.goto(`${server.origin}/wahlbeteiligung/`);
		const turnoutAudit = await browser.eval(`(() => {
			const overlaps = [];
			for (const panel of document.querySelectorAll("[data-turnout-view] .tp-panel")) {
				const items = [...panel.querySelectorAll("span, strong, text")]
					.filter((el) => {
						const hasOwnText = [...el.childNodes].some((c) => c.nodeType === 3 && c.textContent.trim().length > 0);
						return (
							hasOwnText &&
							!el.closest("[hidden], .sr-only") &&
							getComputedStyle(el).visibility !== "hidden" &&
							el.getClientRects().length > 0
						);
					})
					.map((el) => ({ el, text: el.textContent.trim(), r: el.getBoundingClientRect() }))
					.filter((b) => b.r.width > 1 && b.r.height > 1);
				for (let i = 0; i < items.length; i++) {
					for (let j = i + 1; j < items.length; j++) {
						const a = items[i];
						const b = items[j];
						if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
						const overlapX = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left);
						const overlapY = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
						if (overlapX > 1 && overlapY > 2) {
							overlaps.push([a.text, b.text]);
						}
					}
				}
			}
			const select = document.querySelector("[data-turnout-chart] [data-trend-select]");
			return {
				overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
				optionCount: select ? select.options.length : 0,
				overlaps,
			};
		})()`);
		assert.equal(turnoutAudit.overflow, false, `16-election /wahlbeteiligung/ @ ${width}px must not overflow`);
		assert.ok(turnoutAudit.optionCount >= 17, `Expected >= 17 steps @ ${width}px, got ${turnoutAudit.optionCount}`);
		assert.deepEqual(
			turnoutAudit.overlaps,
			[],
			`16-election /wahlbeteiligung/ @ ${width}px has overlapping panel text: ${JSON.stringify(turnoutAudit.overlaps)}`,
		);

		await browser.goto(`${server.origin}/`);
		const startAudit = await browser.eval(`(() => {
			const card = document.querySelector("[data-home-turnout-card]");
			const rows = [...(card?.querySelectorAll("[data-home-turnout-row]") ?? [])];
			return {
				overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
				rowCount: rows.length,
				clipped: rows.some((r) => r.scrollWidth > r.clientWidth + 1),
			};
		})()`);
		assert.equal(startAudit.overflow, false, `16-election Start @ ${width}px must not overflow`);
		assert.ok(startAudit.rowCount >= 1, `Start @ ${width}px must render turnout rows`);
		assert.equal(startAudit.clipped, false, `Start @ ${width}px turnout rows must not clip horizontally`);
	}
});

test("Review 2 L5: 16-council build folds older councils and renders all 16 strips cleanly when opened", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const width of [320, 1280]) {
		await browser.setViewport(width, 900);
		await browser.goto(`${server.origin}/gemeindevertretung/`);
		const audit = await browser.eval(`(() => {
			const fold = document.querySelector("[data-older-councils-fold]");
			const closedVisible = document.querySelectorAll("[data-council-earlier] > .strips-list > [data-council-strip]").length;
			if (fold) fold.open = true;
			const allStrips = [...document.querySelectorAll("[data-council-strip]")];
			const foldedCount = fold ? fold.querySelectorAll("[data-council-strip]").length : 0;
			const badStrips = allStrips.filter((s) => s.scrollWidth > s.clientWidth + 1).length;
			return {
				hasFold: Boolean(fold),
				closedVisible,
				foldedCount,
				totalStrips: allStrips.length,
				badStrips,
				overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
			};
		})()`);
		assert.equal(audit.hasFold, true, `15-earlier-council page @ ${width}px must fold older councils`);
		assert.equal(audit.closedVisible, 8, `Expected 8 visible strips before fold @ ${width}px`);
		assert.equal(audit.foldedCount, 7, `Expected 7 folded earlier strips @ ${width}px`);
		assert.equal(audit.totalStrips, 15, `Expected 15 earlier strips when fold opened @ ${width}px`);
		assert.equal(audit.badStrips, 0, `Opened 16 council strips @ ${width}px must not clip`);
		assert.equal(audit.overflow, false, `Opened 16 council strips @ ${width}px must not overflow page`);
	}
});
