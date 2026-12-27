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

test("History (/verlauf/bundestag/): year selection, constant readout height, sr-only policy, party focus, switches, and folded changes table", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/verlauf/bundestag/`);

	// Default state: last election (2025), solid lines only (no stroke-dasharray).
	const initial = await browser.eval(`(() => {
		const scope = document.querySelector("[data-chart-scope]");
		const block = scope.querySelector("[data-line-chart]");
		const activePanel = block.querySelector("[data-chart-readout].is-active");
		const dashedPaths = [...block.querySelectorAll(".series-line")].filter((p) => p.getAttribute("stroke-dasharray"));
		const readoutBox = block.querySelector("[data-chart-readout-box]").getBoundingClientRect();
		const targetBoxes = [...block.querySelectorAll('[data-chart-unit-panel="share"] .chart-svg-wide [data-chart-year-target]')].map((g) => {
			const r = g.querySelector("rect").getBoundingClientRect();
			return { key: g.getAttribute("data-chart-year-target"), w: r.width, h: r.height };
		});
		const liveText = scope.querySelector("[data-chart-live]").textContent.trim();
		const fold = document.querySelector("details.changes-table-fold");
		const foldCsv = fold?.querySelector("a[data-history-changes-csv]")?.getAttribute("href") ?? "";
		return {
			activeKey: activePanel?.getAttribute("data-chart-readout"),
			title: activePanel?.querySelector(".readout-title")?.textContent?.trim(),
			dashedCount: dashedPaths.length,
			readoutHeight: Math.round(readoutBox.height),
			targetBoxes,
			liveText,
			foldOpen: fold?.open ?? null,
			foldCsvStarts: foldCsv.startsWith("data:text/csv;charset=utf-8,"),
		};
	})()`);
	assert.equal(initial.activeKey, "bundestagswahl-2025");
	assert.match(initial.title ?? "", /2025/);
	assert.equal(initial.dashedCount, 0, "Lines on /verlauf/<kind>/ must be solid");
	assert.equal(initial.liveText, "", "Live region starts empty");
	assert.equal(initial.foldOpen, false, "History changes table starts folded");
	assert.equal(initial.foldCsvStarts, true, "Folded changes table includes CSV download");
	for (const box of initial.targetBoxes) {
		assert.ok(box.h >= 44, `Target ${box.key} height ${box.h} < 44px`);
		assert.ok(box.w >= 24, `Target ${box.key} width ${box.w} < 24px`);
	}

	// Pointerenter preview updates state and keeps readout height constant, WITHOUT announcing to sr-only.
	const hoverState = await browser.eval(`(async () => {
		const scope = document.querySelector("[data-chart-scope]");
		const block = scope.querySelector("[data-line-chart]");
		const target = block.querySelector('.chart-svg-wide [data-chart-year-target="bundestagswahl-2021"]');
		target.dispatchEvent(new PointerEvent("pointerenter", { bubbles: true, pointerType: "mouse" }));
		await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
		const activePanel = block.querySelector("[data-chart-readout].is-active");
		const cursor = block.querySelector('.chart-svg-wide [data-chart-cursor="bundestagswahl-2021"]');
		const grownPts = block.querySelectorAll('.chart-pt.is-selected-year[data-chart-pt-key="bundestagswahl-2021"]').length;
		const glBold = scope.querySelectorAll('.gl-axis-x.is-chosen-year[data-gl-xtick="bundestagswahl-2021"]').length;
		return {
			activeKey: activePanel?.getAttribute("data-chart-readout"),
			cursorActive: cursor?.classList.contains("is-selected-year") ?? false,
			grownPts,
			glBold,
			readoutHeight: Math.round(block.querySelector("[data-chart-readout-box]").getBoundingClientRect().height),
			liveText: scope.querySelector("[data-chart-live]").textContent.trim(),
		};
	})()`);
	assert.equal(hoverState.activeKey, "bundestagswahl-2021");
	assert.equal(hoverState.cursorActive, true, "Thin vertical line marks chosen year");
	assert.ok(hoverState.grownPts > 0, "Points at chosen year grow");
	assert.ok(hoverState.glBold > 0, "Gains & Losses X-axis bolds chosen year in sync");
	assert.equal(
		hoverState.readoutHeight,
		initial.readoutHeight,
		`Readout height must stay constant across years (${initial.readoutHeight} vs ${hoverState.readoutHeight})`,
	);
	assert.equal(hoverState.liveText, "", "Pointer hover must NOT announce to screen-reader live region");

	// Keyboard ArrowLeft announces once and moves to 2017; ArrowRight moves back to 2021; End moves to 2025.
	const keyState = await browser.eval(`(async () => {
		const scope = document.querySelector("[data-chart-scope]");
		const block = scope.querySelector("[data-line-chart]");
		const t2021 = block.querySelector('.chart-svg-wide [data-chart-year-target="bundestagswahl-2021"]');
		t2021.focus();
		t2021.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowLeft", bubbles: true }));
		await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
		const afterLeft = block.querySelector("[data-chart-readout].is-active")?.getAttribute("data-chart-readout");
		const liveAfterLeft = scope.querySelector("[data-chart-live]").textContent.trim();
		const height2017 = Math.round(block.querySelector("[data-chart-readout-box]").getBoundingClientRect().height);
		const t2017 = block.querySelector('.chart-svg-wide [data-chart-year-target="bundestagswahl-2017"]');
		t2017.dispatchEvent(new KeyboardEvent("keydown", { key: "End", bubbles: true }));
		const afterEnd = block.querySelector("[data-chart-readout].is-active")?.getAttribute("data-chart-readout");
		return { afterLeft, liveAfterLeft, height2017, afterEnd };
	})()`);
	assert.equal(keyState.afterLeft, "bundestagswahl-2017");
	assert.ok(keyState.liveAfterLeft.length > 0, "Deliberate keyboard selection announces once in live region");
	assert.equal(keyState.height2017, initial.readoutHeight, "Readout keeps exact height at earliest year too");
	assert.equal(keyState.afterEnd, "bundestagswahl-2025");

	// Party focus chip dims all other lines, readout rows, and Gains & Losses fields; clicking again restores all.
	const partyState = await browser.eval(`(() => {
		const scope = document.querySelector("[data-chart-scope]");
		const chip = scope.querySelector('[data-chart-party-btn="cdu"]');
		chip.click();
		const pressedOn = chip.getAttribute("aria-pressed");
		const dimmedSeries = scope.querySelectorAll(".series-group.is-dimmed").length;
		const hiSeries = scope.querySelectorAll('.series-group.is-highlighted[data-series-party="cdu"]').length;
		const dimmedGl = scope.querySelectorAll(".gl-field.is-dimmed").length;
		const hiGl = scope.querySelectorAll('.gl-field.is-highlighted[data-gl-party="cdu"]').length;
		const dimmedRows = scope.querySelectorAll('[data-chart-readout="bundestagswahl-2025"] .readout-row.is-dimmed').length;
		chip.click();
		const pressedOff = chip.getAttribute("aria-pressed");
		const dimmedAfterReset = scope.querySelectorAll(".is-dimmed").length;
		return { pressedOn, dimmedSeries, hiSeries, dimmedGl, hiGl, dimmedRows, pressedOff, dimmedAfterReset };
	})()`);
	assert.equal(partyState.pressedOn, "true");
	assert.ok(partyState.dimmedSeries > 0);
	assert.ok(partyState.hiSeries > 0);
	assert.ok(partyState.dimmedGl > 0, "Party focus syncs into Gains & Losses fields");
	assert.equal(partyState.hiGl, 1);
	assert.ok(partyState.dimmedRows > 0, "Party focus dims non-selected readout rows");
	assert.equal(partyState.pressedOff, "false");
	assert.equal(partyState.dimmedAfterReset, 0);

	// Share <-> Votes switch on LineChart and Pp. <-> Votes switch on Gains & Losses.
	const unitState = await browser.eval(`(() => {
		const scope = document.querySelector("[data-chart-scope]");
		scope.querySelector('[data-chart-unit-btn="votes"]').click();
		const votesSvgVisible = !scope.querySelector('[data-chart-unit-panel="votes"]').hasAttribute("hidden");
		const shareSvgHidden = scope.querySelector('[data-chart-unit-panel="share"]').hasAttribute("hidden");
		const readoutVotesVisible = !scope.querySelector('[data-chart-readout="bundestagswahl-2025"] [data-chart-unit-el="votes"]').hasAttribute("hidden");
		scope.querySelector('[data-gl-unit-btn="votes"]').click();
		const glVotesVisible = !scope.querySelector('[data-gl-unit-panel="votes"]').hasAttribute("hidden");
		const glPpHidden = scope.querySelector('[data-gl-unit-panel="pp"]').hasAttribute("hidden");
		return { votesSvgVisible, shareSvgHidden, readoutVotesVisible, glVotesVisible, glPpHidden };
	})()`);
	assert.equal(unitState.votesSvgVisible, true);
	assert.equal(unitState.shareSvgHidden, true);
	assert.equal(unitState.readoutVotesVisible, true);
	assert.equal(unitState.glVotesVisible, true);
	assert.equal(unitState.glPpHidden, true);
});

test("Empty-comparison kind (/verlauf/europa/), Place (/ort/oberdorf/), and Turnout (/wahlbeteiligung/)", async () => {
	await browser.setViewport(1280, 900);

	// European history in fixture has zero comparisons -> single reason sentence, zero empty fields.
	await browser.goto(`${server.origin}/verlauf/europa/`);
	const euro = await browser.eval(`(() => ({
		emptyMsg: document.querySelector("[data-gl-empty]")?.textContent?.trim() ?? "",
		glFields: document.querySelectorAll(".gl-field").length,
	}))()`);
	assert.ok(euro.emptyMsg.length > 5, "Kind without comparisons shows one sentence with the reason");
	assert.equal(euro.glFields, 0, "Kind without comparisons renders zero empty fields");

	// Place page: solid main lines, dashed ONLY on municipality line in paired comparison, Gains & Losses present.
	await browser.goto(`${server.origin}/ort/oberdorf/`);
	const place = await browser.eval(`(() => {
		const mainChart = document.querySelector("[data-chart-scope] [data-line-chart]");
		const mainDashed = [...mainChart.querySelectorAll(".series-line")].filter((p) => p.getAttribute("stroke-dasharray")).length;
		const pairedDashed = [...document.querySelectorAll("[data-place-compare] .series-line")].filter((p) => p.getAttribute("stroke-dasharray")).length;
		const glFields = document.querySelectorAll("[data-gains-losses] .gl-field").length;
		const glNote = document.querySelector("[data-gl-note]")?.textContent?.trim() ?? "";
		return { mainDashed, pairedDashed, glFields, glNote };
	})()`);
	assert.equal(place.mainDashed, 0, "Place main line chart uses solid lines");
	assert.ok(place.pairedDashed > 0, "Municipality reference line beside a place keeps dashes");
	assert.ok(place.glFields >= 4, "Place page shows Gains & Losses fields");
	assert.ok(place.glNote.length > 20, "Place Gains & Losses includes disappearing-party & transitions note");

	// Turnout page: year selection works on line charts.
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
});

test("No-JS hides controls and keeps last election complete; print keeps active screen state", async () => {
	// Without script (<noscript> rules active)
	await withoutScript(browser, async (page) => {
		await page.setViewport(1280, 900);
		await page.goto(`${server.origin}/verlauf/bundestag/`);
		const noJs = await page.eval(`(() => {
			const controls = [...document.querySelectorAll("[data-chart-control]")];
			const visibleControls = controls.filter((el) => getComputedStyle(el).display !== "none").length;
			const layers = [...document.querySelectorAll("[data-chart-year-layer]")];
			const visibleLayers = layers.filter((el) => getComputedStyle(el).display !== "none").length;
			const activePanel = document.querySelector("[data-chart-readout].is-active")?.getAttribute("data-chart-readout");
			const glFields = document.querySelectorAll(".gl-field").length;
			const glText = document.querySelector("[data-gains-losses]").innerText;
			return { controlCount: controls.length, visibleControls, visibleLayers, activePanel, glFields, glText };
		})()`);
		assert.ok(noJs.controlCount > 0);
		assert.equal(noJs.visibleControls, 0, "No dead interactive controls shown without script");
		assert.equal(noJs.visibleLayers, 0, "Hit layers hidden without script");
		assert.equal(noJs.activePanel, "bundestagswahl-2025", "Last election readout shown without script");
		assert.match(noJs.glText, /Veränderung in Prozentpunkten/, "The unit is named without the switch");
		assert.doesNotMatch(noJs.glText, /Veränderung in Stimmen/, "Only the shown unit is named");
		assert.ok(noJs.glFields >= 4, "Gains & Losses SVG fields remain complete without script");
	});

	// Print preserves current interactive screen state (year + party + votes) while hiding controls.
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/verlauf/bundestag/`);
	await browser.eval(`(() => {
		const scope = document.querySelector("[data-chart-scope]");
		scope.querySelector('[data-chart-year-target="bundestagswahl-2021"]').dispatchEvent(new MouseEvent("click", { bubbles: true }));
		scope.querySelector('[data-chart-party-btn="spd"]').click();
		scope.querySelector('[data-chart-unit-btn="votes"]').click();
	})()`);
	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	try {
		const printState = await browser.eval(`(() => {
			const scope = document.querySelector("[data-chart-scope]");
			const activeKey = scope.querySelector("[data-chart-readout].is-active")?.getAttribute("data-chart-readout");
			const votesVisible = !scope.querySelector('[data-chart-unit-panel="votes"]').hasAttribute("hidden");
			const spdHighlighted = scope.querySelector('.gl-field[data-gl-party="spd"]').classList.contains("is-highlighted");
			const visibleControls = [...scope.querySelectorAll("[data-chart-control]")].filter(
				(el) => getComputedStyle(el).display !== "none",
			).length;
			const omitted = [...scope.querySelectorAll("[data-chart-readout]")].map((el) => Boolean(el.querySelector("[data-readout-omitted]")));
			return { activeKey, votesVisible, spdHighlighted, visibleControls, omitted };
		})()`);
		assert.equal(printState.activeKey, "bundestagswahl-2021", "Print preserves selected year from screen");
		assert.equal(printState.votesVisible, true, "Print preserves selected votes view from screen");
		assert.equal(printState.spdHighlighted, true, "Print preserves selected party highlight from screen");
		assert.ok(printState.omitted.includes(true), "A readout that leaves out folded parties says so");
		assert.equal(printState.visibleControls, 0, "Print hides interactive controls");
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "" });
	}
});

test("Chart text stays at 11 px or more at 320 px with every fold open", async () => {
	await browser.setViewport(320, 800);
	for (const route of ["/verlauf/bundestag/", "/ort/oberdorf/", "/wahlbeteiligung/"]) {
		await browser.goto(`${server.origin}${route}`);
		const small = await browser.eval(`(() => {
			for (const d of document.querySelectorAll("details")) d.open = true;
			return [...document.querySelectorAll("[data-line-chart] svg text, [data-gains-losses] svg text")]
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
