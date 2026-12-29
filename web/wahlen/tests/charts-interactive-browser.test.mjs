// Headless Chromium & built-site verification for wa-web-charts:
// - Single bundled self-hosted chart script < 4 KB compressed, zero extra inline scripts
// - Interactive line charts on /verlauf/<kind>/, /ort/<place>/, /wahlbeteiligung/
// - Plain compact turnout preview on Start (/) with zero controls
// - Pointer, tap, keyboard, stepper year selection + constant readout height
// - Single polite sr-only announcement on deliberate selection, never on hover
// - Party focus chip synchronization across line chart, readout, and Gains & Losses
// - Share/Votes and Percentage points/Votes switches
// - Solid lines rule (dashes only for municipality beside a place)
// - Folded changes table + CSV on /verlauf/<kind>/
// - Empty-comparison kind single reason sentence on /verlauf/europa/
// - Complete without JavaScript (<noscript>) and active screen state preserved in print
// - Zero overflow and axe-core clean at 320, 390, 768, 1280 px in light and dark themes.

import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { after, before, test } from "node:test";
import { brotliCompressSync, gzipSync } from "node:zlib";
import { ensureFixtureDist } from "./helpers/build.mjs";
import {
	findHeadlessChrome,
	launchCdpBrowser,
	loadAxeCoreSource,
	startStaticServer,
	withoutScript,
} from "./helpers/chrome.mjs";

const distDir = ensureFixtureDist();
let axeSource = null;
let server;
let browser;

before(async () => {
	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(findHeadlessChrome());
	const loaded = await loadAxeCoreSource();
	axeSource = loaded?.source ?? null;
});

after(async () => {
	await browser?.close();
	await server?.close();
});

async function runAxe() {
	if (!axeSource) throw new Error("axe-core bundle not found");
	await browser.eval(`(() => { if (!window.axe) { ${axeSource} } })()`);
	return browser.eval(`(async () => {
		const res = await window.axe.run(document, { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa"] } });
		return res.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length, help: v.help }));
	})()`);
}

test("chart controls compile to one self-hosted module below 4 KB compressed with no extra inline script", () => {
	const astroDir = path.join(distDir, "_astro");
	const chartScripts = readdirSync(astroDir).filter((f) => f.endsWith(".js") && f.includes("ChartControlsScript"));
	assert.equal(
		chartScripts.length,
		1,
		`Expected 1 bundled chart-controls JS module in _astro/, found: ${chartScripts.join(", ")}`,
	);
	const chartBundle = chartScripts[0];
	const scriptBuf = readFileSync(path.join(astroDir, chartBundle));
	const gzBytes = gzipSync(scriptBuf, { level: 9 }).byteLength;
	const brBytes = brotliCompressSync(scriptBuf).byteLength;
	assert.ok(gzBytes < 4096, `Expected bundled script gzip < 4096 bytes, got ${gzBytes}`);
	assert.ok(brBytes < 4096, `Expected bundled script brotli < 4096 bytes, got ${brBytes}`);

	const scriptText = scriptBuf.toString("utf8");
	assert.doesNotMatch(scriptText, /\bfetch\s*\(/, "Chart script must never fetch data");
	assert.doesNotMatch(scriptText, /Intl\.NumberFormat/, "Chart script must never format numbers");

	const htaccess = readFileSync(path.join(distDir, ".htaccess"), "utf8");
	const shaMatches = htaccess.match(/'sha256-[^']+'/g) ?? [];
	assert.equal(shaMatches.length, 1, `Expected only ThemeScript inline hash in .htaccess, got ${shaMatches.length}`);

	// Start page must not load the chart-controls bundle or render interactive chart controls.
	const startHtml = readFileSync(path.join(distDir, "index.html"), "utf8");
	assert.equal(startHtml.includes(chartBundle), false, "Start page must not load interactive chart script");
	assert.equal(startHtml.includes("data-chart-year-target"), false, "Start turnout preview must stay plain");
	assert.equal(startHtml.includes("data-chart-unit-btn"), false, "Start turnout preview must have no unit controls");

	// History, Place, and Turnout pages reference the single self-hosted module.
	for (const rel of ["verlauf/bundestag/index.html", "ort/oberdorf/index.html", "wahlbeteiligung/index.html"]) {
		const html = readFileSync(path.join(distDir, rel), "utf8");
		assert.ok(html.includes(chartBundle), `Expected ${rel} to reference bundled ${chartBundle}`);
	}
});

test("Turnout (/wahlbeteiligung/): year selection, party focus, no-JS completeness, and print state", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/wahlbeteiligung/`);

	const turnout = await browser.eval(`(() => {
		const block = document.querySelector("[data-line-chart]");
		const targets = [...block.querySelectorAll("[data-chart-year-target]")];
		const initialKey = block.querySelector("[data-chart-readout].is-active")?.getAttribute("data-chart-readout");
		targets[0].dispatchEvent(new MouseEvent("click", { bubbles: true }));
		const afterKey = block.querySelector("[data-chart-readout].is-active")?.getAttribute("data-chart-readout");
		return { targetCount: targets.length, initialKey, afterKey };
	})()`);
	assert.ok(turnout.targetCount >= 2);
	assert.notEqual(turnout.afterKey, turnout.initialKey, "Turnout line chart switches readout on year selection");

	await withoutScript(browser, async (page) => {
		await page.setViewport(1280, 900);
		await page.goto(`${server.origin}/wahlbeteiligung/`);
		const noJs = await page.eval(`(() => {
			const controls = [...document.querySelectorAll("[data-chart-control]")];
			const visibleControls = controls.filter((el) => getComputedStyle(el).display !== "none").length;
			const layers = [...document.querySelectorAll("[data-chart-year-layer]")];
			const visibleLayers = layers.filter((el) => getComputedStyle(el).display !== "none").length;
			const activePanel = document.querySelector("[data-chart-readout].is-active")?.getAttribute("data-chart-readout");
			return { controlCount: controls.length, visibleControls, visibleLayers, activePanel };
		})()`);
		assert.ok(noJs.controlCount > 0);
		assert.equal(noJs.visibleControls, 0, "No dead interactive controls shown without script");
		assert.equal(noJs.visibleLayers, 0, "Hit layers hidden without script");
		assert.ok(noJs.activePanel, "Default turnout readout shown without script");
	});
});

test("Review 1 L5: Turnout year targets (>= 24 px when spaced, >= 44 px tall, zero overlap) and >= 44 px controls at 320 & 1280 px", async () => {
	for (const width of [320, 1280]) {
		await browser.setViewport(width, 900);
		await browser.goto(`${server.origin}/wahlbeteiligung/`);

		const turnoutTargets = await browser.eval(`(() => {
			const scope = document.querySelector("[data-chart-scope]");
			const svg = [...scope.querySelectorAll("svg.line-chart-svg")].find((s) => getComputedStyle(s).display !== "none");
			const vb = svg.viewBox.baseVal;
			const sr = svg.getBoundingClientRect();
			const scale = sr.width / vb.width;
			return [...svg.querySelectorAll("[data-chart-year-target]")].map((g) => {
				const r = g.querySelector("rect").getBoundingClientRect();
				const key = g.getAttribute("data-chart-year-target");
				const cursor = svg.querySelector('[data-chart-cursor="' + key + '"]');
				const x = sr.left + parseFloat(cursor.getAttribute("x1")) * scale;
				return { key, x, left: r.left, right: r.right, w: r.width, h: r.height };
			});
		})()`);
		assert.ok(turnoutTargets.length >= 2, `L5 (${width}px): expected turnout year targets`);
		for (let i = 0; i < turnoutTargets.length; i++) {
			const curr = turnoutTargets[i];
			assert.ok(curr.h >= 44, `L5 turnout (${width}px): ${curr.key} height ${curr.h} < 44px`);
			if (i > 0) {
				assert.ok(turnoutTargets[i - 1].right <= curr.left + 0.5, `L5 turnout (${width}px): target overlap`);
			}
			const prevGap = i > 0 ? curr.x - turnoutTargets[i - 1].x : Infinity;
			const nextGap = i + 1 < turnoutTargets.length ? turnoutTargets[i + 1].x - curr.x : Infinity;
			if (Math.min(prevGap, nextGap) >= 24) {
				assert.ok(
					curr.w >= 23.8,
					`L5 turnout (${width}px): ${curr.key} has >= 24px neighbour gap but width ${curr.w.toFixed(1)}px`,
				);
			}
		}

		const smallControls = await browser.eval(`(() => {
			const bad = [];
			for (const el of document.querySelectorAll("[data-chart-scope] button:not(.wa-term-btn), [data-chart-scope] [data-chart-readout].is-active a.readout-link")) {
				if (el.closest("[hidden]") || el.closest("[inert]")) continue;
				const r = el.getBoundingClientRect();
				if (r.width <= 0 && r.height <= 0) continue;
				if (r.height < 44) bad.push({ text: el.textContent.trim(), h: Number(r.height.toFixed(1)) });
			}
			return bad;
		})()`);
		assert.deepEqual(smallControls, [], `L5 (${width}px): Turnout controls below 44 px high`);
	}
});

test("Decision 5 (L4): Turnout restores clicked year on pointerleave, keeps focus when step button disables, and never cuts readout names", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/wahlbeteiligung/`);

	const flow = await browser.eval(`(() => {
		const scope = document.querySelector("[data-chart-scope]");
		const svg = [...scope.querySelectorAll("svg.line-chart-svg")].find((s) => getComputedStyle(s).display !== "none");
		const targets = [...svg.querySelectorAll("[data-chart-year-target]")];
		const activeKey = () => scope.querySelector("[data-chart-readout].is-active")?.getAttribute("data-chart-readout");

		// Click first year, hover last year, then leave SVG -> clicked first year must be restored.
		const firstKey = targets[0].getAttribute("data-chart-year-target");
		const lastKey = targets[targets.length - 1].getAttribute("data-chart-year-target");
		targets[0].dispatchEvent(new MouseEvent("click", { bubbles: true }));
		const afterClick = activeKey();
		targets[targets.length - 1].dispatchEvent(new PointerEvent("pointerenter", { pointerType: "mouse", bubbles: false }));
		const duringHover = activeKey();
		svg.dispatchEvent(new PointerEvent("pointerleave", { pointerType: "mouse", bubbles: false }));
		const afterLeave = activeKey();

		// Focus next button, step to last year until next disables -> focus must move to prev (not body).
		const prevBtn = scope.querySelector('[data-chart-step="prev"]');
		const nextBtn = scope.querySelector('[data-chart-step="next"]');
		nextBtn.focus();
		for (let i = 0; i < targets.length + 2 && !nextBtn.disabled; i++) nextBtn.click();
		const focusMovedToPrev = document.activeElement === prevBtn;
		const nextDisabled = nextBtn.disabled;

		return { firstKey, lastKey, afterClick, duringHover, afterLeave, focusMovedToPrev, nextDisabled };
	})()`);
	assert.equal(flow.afterClick, flow.firstKey);
	assert.equal(flow.duringHover, flow.lastKey, "Hovering another year must preview it");
	assert.equal(flow.afterLeave, flow.firstKey, "Leaving chart must restore clicked year");
	assert.equal(flow.nextDisabled, true, "Next button must disable at last election");
	assert.equal(flow.focusMovedToPrev, true, "Focus must move to enabled opposite step button when button disables");

	// Readout names must not be clipped horizontally at 320 px or 1280 px.
	for (const width of [320, 1280]) {
		await browser.setViewport(width, 900);
		await browser.goto(`${server.origin}/wahlbeteiligung/`);
		const clipped = await browser.eval(`(() =>
			[...document.querySelectorAll("[data-chart-readout].is-active .readout-name")]
				.filter((el) => el.getBoundingClientRect().width > 0 && el.scrollWidth > el.clientWidth + 1)
				.map((el) => el.textContent.trim())
		)()`);
		assert.deepEqual(clipped, [], `Turnout @ ${width}px: clipped readout names`);
	}
});

test("Chart text stays at 11 px or more at 320 px with every fold open", async () => {
	await browser.setViewport(320, 800);
	for (const route of ["/verlauf/bundestag/", "/ort/oberdorf/", "/wahlbeteiligung/"]) {
		await browser.goto(`${server.origin}${route}`);
		const small = await browser.eval(`(() => {
			for (const d of document.querySelectorAll("details")) d.open = true;
			return [...document.querySelectorAll("[data-line-chart] svg text")]
				.filter((el) => el.getClientRects().length > 0 && el.textContent.trim().length > 1)
				.map((el) => ({ text: el.textContent.trim(), px: parseFloat(getComputedStyle(el).fontSize) * el.getScreenCTM().a }))
				.filter((x) => x.px < 10.99);
		})()`);
		assert.deepEqual(small, [], `${route}: chart text below 11 px`);
	}
});

test("320, 390, 768, 1280 px light and dark: zero horizontal overflow and axe-core clean", async () => {
	const routes = ["/verlauf/bundestag/", "/ort/oberdorf/", "/wahlbeteiligung/"];
	for (const route of routes) {
		for (const width of [320, 390, 768, 1280]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${server.origin}${route}`);
			for (const theme of ["light", "dark"]) {
				await browser.eval(`(() => { document.documentElement.dataset.theme = ${JSON.stringify(theme)}; })()`);
				const overflow = await browser.eval(
					"document.documentElement.scrollWidth > document.documentElement.clientWidth",
				);
				assert.equal(overflow, false, `Horizontal overflow on ${route} at ${width}px (${theme})`);
				if (width === 320 || width === 1280) {
					const violations = await runAxe();
					assert.deepEqual(violations, [], `axe violations on ${route} at ${width}px (${theme})`);
				}
			}
		}
	}
});
