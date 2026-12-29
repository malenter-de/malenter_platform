// Headless Chromium tests for Decisions 2 (2026-12-29):
// - Item 8: One party, one mark across Start, History (DE/EN), and Place pages
// - Item 9: Share & Change grid value labels visible without touching lines, markers, bars, or labels
// - Item 10: First-value label strictly nearer to own first point than any reference/municipality first point

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, rm } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer, withoutScript } from "./helpers/chrome.mjs";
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
				const withoutTop = panels
					.filter((p) => ![...p.querySelectorAll(".tp-gy-lb")].some((el) => /%/.test(el.textContent ?? "") && el.getBoundingClientRect().width > 0))
					.map((p) => p.getAttribute("data-trend-panel"));
				return { withoutTop, panelCount: panels.length, gridLabelCount: visibleGridLabels.length, topWithPctCount: topWithPct.length };
			})()`);
			assert.ok(
				shareCheck.topWithPctCount >= Math.min(1, shareCheck.panelCount),
				`${route} @ ${width}px: expected visible top grid value labels with %, got ${JSON.stringify(shareCheck)}`,
			);
			assert.deepEqual(shareCheck.withoutTop, [], `${route} @ ${width}px: every share panel names its scale maximum`);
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

test("Decisions2 #2 (M2): chosen year is visible in print (Share & Change), without script, and on per-year addresses, but not duplicated on screen", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/verlauf/bundestag/`);

	// On screen with script, stepper already shows the year -> .tp-chosen-year must NOT be visible.
	const screenVisible = await browser.eval(`(() => {
		const el = document.querySelector("[data-trend-chosen-year]");
		return Boolean(el && getComputedStyle(el).display !== "none");
	})()`);
	assert.equal(screenVisible, false, "Chosen year text must not duplicate the stepper on screen with script");

	// Choose 2013 in Share view, emulate print -> chosen year text must be visible and contain "2013".
	await browser.eval(`(() => {
		const sel = document.querySelector("[data-trend-select]");
		sel.value = "bundestagswahl-2013";
		sel.dispatchEvent(new Event("change"));
	})()`);
	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	try {
		const sharePrint = await browser.eval(`(() => {
			const el = document.querySelector("[data-trend-chosen-year]");
			const visible = Boolean(el && getComputedStyle(el).display !== "none" && !el.hidden);
			const active = el ? [...el.querySelectorAll("[data-trend-year]")].find((s) => !s.hidden)?.textContent?.trim() ?? "" : "";
			return { visible, active };
		})()`);
		assert.equal(sharePrint.visible, true, "Share print must display chosen year text");
		assert.match(sharePrint.active, /2013/, `Share print must name 2013, got "${sharePrint.active}"`);

		// Switch to Change view while 2013 is still selected -> still visible and names 2013.
		await browser.eval(`document.querySelector('[data-trend-view-btn="change"]')?.click()`);
		const changePrint = await browser.eval(`(() => {
			const el = document.querySelector("[data-trend-chosen-year]");
			const visible = Boolean(el && getComputedStyle(el).display !== "none" && !el.hidden);
			const active = el ? [...el.querySelectorAll("[data-trend-year]")].find((s) => !s.hidden)?.textContent?.trim() ?? "" : "";
			return { visible, active };
		})()`);
		assert.equal(changePrint.visible, true, "Change print must display chosen year text");
		assert.match(changePrint.active, /2013/, `Change print must name 2013, got "${changePrint.active}"`);

		// Switch to All-in-one -> chosen year text must be hidden.
		await browser.eval(`document.querySelector('[data-trend-view-btn="all"]')?.click()`);
		const allPrintHidden = await browser.eval(`(() => {
			const el = document.querySelector("[data-trend-chosen-year]");
			return !el || el.hidden || getComputedStyle(el).display === "none";
		})()`);
		assert.equal(allPrintHidden, true, "All-in-one print must hide chosen year text");
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "" });
	}

	// Without script on per-year address (/verlauf/bundestag/2013/) and default address (/verlauf/bundestag/).
	await withoutScript(browser, async (noJs) => {
		await noJs.setViewport(1280, 900);
		await noJs.goto(`${server.origin}/verlauf/bundestag/2013/`);
		const perYear = await noJs.eval(`(() => {
			const el = document.querySelector("[data-trend-chosen-year]");
			const visible = Boolean(el && getComputedStyle(el).display !== "none" && !el.hidden);
			const active = el ? [...el.querySelectorAll("[data-trend-year]")].find((s) => !s.hidden)?.textContent?.trim() ?? "" : "";
			return { visible, active };
		})()`);
		assert.equal(perYear.visible, true, "Per-year address without script must show chosen year");
		assert.match(perYear.active, /2013/, `Per-year no-JS text must name 2013, got "${perYear.active}"`);

		await noJs.goto(`${server.origin}/verlauf/bundestag/`);
		const defNoJs = await noJs.eval(`(() => {
			const el = document.querySelector("[data-trend-chosen-year]");
			const visible = Boolean(el && getComputedStyle(el).display !== "none" && !el.hidden);
			const active = el ? [...el.querySelectorAll("[data-trend-year]")].find((s) => !s.hidden)?.textContent?.trim() ?? "" : "";
			return { visible, active };
		})()`);
		assert.equal(defNoJs.visible, true, "Default address without script must show chosen year");
		assert.match(defNoJs.active, /2025/, `Default no-JS text must name 2025, got "${defNoJs.active}"`);
	});
});

test("Decisions2 #6 (L4): at 600 px key and 'neu' word agree (word hidden, hollow dot and key both shown)", async () => {
	await browser.setViewport(600, 900);
	await browser.goto(`${server.origin}/ort/erlenhagen-mitte/`);
	await browser.eval(`document.querySelector('[data-trend-view-btn="change"]')?.click()`);
	const at600 = await browser.eval(`(() => {
		const afd = document.querySelector('[data-trend-view="change"] [data-trend-change-panel="afd"]');
		const word = afd?.querySelector('.tp-cword[data-trend-bar-year="bundestagswahl-2013"]');
		const dot = afd?.querySelector('.tp-cmissing[data-trend-bar-year="bundestagswahl-2013"]');
		const keyHollow = document.querySelector("[data-trend-change-key] .tp-key-hollow");
		return {
			wordVisible: Boolean(word && getComputedStyle(word).display !== "none"),
			dotVisible: Boolean(dot && getComputedStyle(dot).display !== "none"),
			keyVisible: Boolean(keyHollow && getComputedStyle(keyHollow).display !== "none"),
		};
	})()`);
	assert.equal(at600.wordVisible, false, "At 600 px, 'neu' word must stay hidden");
	assert.equal(at600.dotVisible, true, "At 600 px, hollow dot must be visible");
	assert.equal(at600.keyVisible, true, "At 600 px, hollow-dot key must be visible to match the dot");
});

test("Decisions2 #7 (L5): select sets autocomplete=off and script initializes year from page state, not a restored form value", async () => {
	await browser.setViewport(1280, 900);
	// Simulate browser form-value restoration setting select.value to 2013 right before the deferred module script runs.
	const { identifier } = await browser.send("Page.addScriptToEvaluateOnNewDocument", {
		source: `document.addEventListener("readystatechange", () => {
			if (document.readyState === "interactive") {
				const sel = document.querySelector("[data-trend-select]");
				if (sel) sel.value = "bundestagswahl-2013";
			}
		});`,
	});
	try {
		await browser.goto(`${server.origin}/verlauf/bundestag/`);
		const res = await browser.eval(`(() => {
			const sel = document.querySelector("[data-trend-select]");
			const scope = document.querySelector("[data-trend-scope]");
			return {
				autocomplete: sel?.getAttribute("autocomplete") ?? null,
				selectValue: sel?.value ?? null,
				defaultAttr: scope?.getAttribute("data-trend-default") ?? null,
			};
		})()`);
		assert.equal(res.autocomplete, "off", "Trend year select must carry autocomplete='off'");
		assert.equal(
			res.selectValue,
			res.defaultAttr,
			`Script must restore select.value from page default (${res.defaultAttr}), not stale form value (${res.selectValue})`,
		);
	} finally {
		await browser.send("Page.removeScriptToEvaluateOnNewDocument", { identifier });
	}
});
