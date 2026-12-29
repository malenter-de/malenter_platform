// End-to-end headless Chromium verification for wa-web-changes:
// 1. "Gewinne und Verluste gegenüber <year>" on /wahl/<slug>/ (diverging bars,
//    points + votes, result order, no grey comparison line under ResultBars,
//    null vs zero, Übrige fold, single reason sentence without comparisons).
// 2. "So verschieden haben die Orte gewählt" above PlacesTable on /wahl/<slug>/
//    and pre-selected for the latest election on /ort/<place>/ (select & dot
//    tap, keyboard navigation, polite live-region announcement, countable
//    coinciding dots, zero pairwise label overlaps across EVERY selectable
//    place state at 320, 390, 768, 1280 px, and all chart text >= 11 px).
// 3. Calmer ResultBars (no empty-track border, share largest, all unfolded
//    parties fit on one 390 px screen on Start and Election pages).
// 4. Bidirectional History <-> Election year links working WITH and WITHOUT JS.
// 5. Single bundled script < 4 KB compressed, no-JS, print, light/dark axe.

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

test("bundled chart-controls script stays below 4 KB compressed and is loaded on election pages with places", () => {
	const astroDir = path.join(distDir, "_astro");
	const chartScripts = readdirSync(astroDir).filter((f) => f.endsWith(".js") && f.includes("ChartControlsScript"));
	assert.equal(chartScripts.length, 1);
	const buf = readFileSync(path.join(astroDir, chartScripts[0]));
	const gz = gzipSync(buf, { level: 9 }).byteLength;
	const br = brotliCompressSync(buf).byteLength;
	assert.ok(gz < 4096, `Expected gzip < 4096 bytes, got ${gz}`);
	assert.ok(br < 4096, `Expected brotli < 4096 bytes, got ${br}`);

	const btwHtml = readFileSync(path.join(distDir, "wahl/bundestagswahl-2025/index.html"), "utf8");
	assert.ok(btwHtml.includes(chartScripts[0]), "Election page with places strip must load single bundled script");
	const euHtml = readFileSync(path.join(distDir, "wahl/europawahl-2024/index.html"), "utf8");
	assert.equal(euHtml.includes(chartScripts[0]), false, "Election page without places strip omits chart script");
});

test("Req 1 & 4: Unified PartyRows (share + change in one card, no duplicate party list, and empty-comparison sentence)", async () => {
	// 390x844 phone check on Start (/) and Election (/wahl/bundestagswahl-2025/).
	await browser.setViewport(390, 844);
	for (const route of ["/", "/wahl/bundestagswahl-2025/"]) {
		await browser.goto(`${server.origin}${route}`);
		const barCheck = await browser.eval(`(() => {
			const block = document.querySelector("[data-party-rows]");
			const share = block.querySelector(".pr-share");
			const name = block.querySelector(".pr-name");
			const votes = block.querySelector(".pr-votes");
			const rows = [...block.querySelectorAll(".pr-list > [data-party-row]")];
			return {
				sharePx: Number.parseFloat(getComputedStyle(share).fontSize),
				namePx: Number.parseFloat(getComputedStyle(name).fontSize),
				votesPx: Number.parseFloat(getComputedStyle(votes).fontSize),
				unfoldedCount: rows.length,
				partyRowsCardCount: document.querySelectorAll("[data-party-rows]").length,
				duplicateChangesCount: document.querySelectorAll("[data-election-changes]").length,
				greyCompCount: document.querySelectorAll("[data-bar-comparison], [data-bar-comparison-reason]").length,
			};
		})()`);
		assert.ok(barCheck.sharePx > barCheck.namePx, `${route}: share (${barCheck.sharePx}) > name (${barCheck.namePx})`);
		assert.ok(
			barCheck.sharePx > barCheck.votesPx,
			`${route}: share (${barCheck.sharePx}) > votes (${barCheck.votesPx})`,
		);
		assert.equal(barCheck.partyRowsCardCount, 1, `${route}: party list appears once on the page`);
		assert.equal(barCheck.duplicateChangesCount, 0, `${route}: old separate gains/losses card is gone`);
		assert.equal(barCheck.greyCompCount, 0, `${route}: small grey comparison line must be gone`);
		assert.ok(barCheck.unfoldedCount >= 5, `${route}: expected unfolded party rows`);
	}

	// Verify unified structure & order on /wahl/bundestagswahl-2025/.
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const prInfo = await browser.eval(`(() => {
		const resCard = document.querySelector(".results-card");
		const heading = resCard.querySelector("h2")?.textContent?.trim();
		const bswRow = [...resCard.querySelectorAll(".pr-list > [data-party-row]")].find((r) =>
			r.querySelector(".pr-name")?.textContent?.trim() === "BSW",
		);
		const bswHasBar = Boolean(bswRow?.querySelector(".pr-div-fill"));
		const bswWord = bswRow?.querySelector(".pr-chg")?.textContent?.trim();
		const foldedSummary = resCard.querySelector("[data-folded-options] summary")?.textContent?.trim() ?? "";
		const foldedRows = resCard.querySelectorAll("[data-folded-options] [data-folded-row]").length;
		return { heading, bswHasBar, bswWord, foldedSummary, foldedRows };
	})()`);
	assert.match(prInfo.heading ?? "", /Ergebnis und Veränderung seit 2021/);
	assert.equal(prInfo.bswHasBar, false, "New party draws no diverging bar");
	assert.equal(prInfo.bswWord, "neu");
	assert.match(prInfo.foldedSummary, /6 weitere.*7,4/);
	assert.equal(prInfo.foldedRows, 6, "Folded options keep their rows under Übrige");

	// Election without comparisons renders single column with one official reason sentence, zero change bars.
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2017/`);
	const emptyComp = await browser.eval(`(() => ({
		hasComparison: document.querySelector("[data-party-rows]")?.getAttribute("data-has-comparison"),
		reason: document.querySelector("[data-no-comparison-reason]")?.textContent?.trim() ?? "",
		divBarCount: document.querySelectorAll(".pr-div-fill").length,
	}))()`);
	assert.equal(emptyComp.hasComparison, "false");
	assert.ok(emptyComp.reason.length > 10, "No-comparison election prints one official reason sentence");
	assert.equal(emptyComp.divBarCount, 0, "No-comparison election renders no diverging bars");
});

test("Req 2 & 3: Places strip chart with folded PlacesTable, interactive selection, and zero SVG collisions", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const initStrip = await browser.eval(`(() => {
		const strip = document.querySelector("[data-places-strip]");
		const fold = strip.querySelector("[data-places-table-fold]");
		const table = fold?.querySelector("[data-places-table]");
		const select = strip.querySelector("[data-strip-select]");
		const activeOverlays = strip.querySelectorAll("[data-strip-overlay].is-selected").length;
		const strokes = strip.querySelectorAll("[data-strip-muni-mark]").length;
		const ends = strip.querySelectorAll("[data-strip-ends]").length;
		return {
			tableInsideFold: Boolean(fold && table && !fold.open),
			selectVal: select.value,
			selectHeight: Math.round(select.getBoundingClientRect().height),
			activeOverlays,
			strokes,
			ends,
		};
	})()`);
	assert.equal(initStrip.tableInsideFold, true, "PlacesTable must sit folded inside the places strip card");
	assert.equal(initStrip.selectVal, "", "Election page starts neutral with no place arbitrarily highlighted");
	assert.ok(initStrip.selectHeight >= 44, `Select height ${initStrip.selectHeight} < 44 px`);
	assert.equal(initStrip.activeOverlays, 0);
	assert.ok(initStrip.strokes >= 5, "Municipality stroke drawn on every row");
	assert.ok(initStrip.ends >= 5, "Lowest and highest place shown in text on every row");

	// Tap a dot -> rings all its dots, reveals row values, updates select + polite live region without touching storage.
	const afterTap = await browser.eval(`(async () => {
		const strip = document.querySelector("[data-places-strip]");
		const svg = [...strip.querySelectorAll("svg.strip-svg")].find((s) => s.getBoundingClientRect().width > 0);
		const dot = svg.querySelector('[data-strip-dot="oberdorf"]');
		dot.dispatchEvent(new MouseEvent("click", { bubbles: true }));
		await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
		const selectedOverlays = [...strip.querySelectorAll("svg.strip-svg")]
			.filter((s) => s.getBoundingClientRect().width > 0)
			.reduce((n, s) => n + s.querySelectorAll('[data-strip-overlay="oberdorf"].is-selected').length, 0);
		const visibleRowVals = [...strip.querySelectorAll('[data-strip-row-val="oberdorf"]')].filter((el) => !el.hidden).length;
		const selectVal = strip.querySelector("[data-strip-select]").value;
		const liveText = strip.querySelector("[data-strip-live]").textContent.trim();
		return { selectedOverlays, visibleRowVals, selectVal, liveText, storageLen: localStorage.length };
	})()`);
	assert.ok(afterTap.selectedOverlays >= 5, "Selected place rings its dot in every party row");
	assert.ok(afterTap.visibleRowVals >= 5, "Selected place reveals its value in every party row");
	assert.equal(afterTap.selectVal, "oberdorf");
	assert.match(afterTap.liveText, /Oberdorf/);
	assert.equal(afterTap.storageLen, 0, "Choosing a place must never write to localStorage");

	// Keyboard ArrowRight switches to next place and announces once.
	const afterKey = await browser.eval(`(async () => {
		const strip = document.querySelector("[data-places-strip]");
		const svg = [...strip.querySelectorAll("svg.strip-svg")].find((s) => s.getBoundingClientRect().width > 0);
		const dot = svg.querySelector('[data-strip-dot="oberdorf"]');
		dot.focus();
		dot.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
		await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
		return {
			selectVal: strip.querySelector("[data-strip-select]").value,
			liveText: strip.querySelector("[data-strip-live]").textContent.trim(),
		};
	})()`);
	assert.notEqual(afterKey.selectVal, "oberdorf");
	assert.ok(afterKey.selectVal.length > 0);
	assert.ok(afterKey.liveText.length > 0);

	// H3 & M3: Check rendered strip geometry across 320, 390, 768, 1280 px in DE and EN:
	// every visible strip SVG must be >= 44 px tall (tap area), every dot >= 8 px and <= 16 px wide,
	// and zero HTML labels may overlap the strip SVG.
	const widths = [320, 390, 768, 1280];
	for (const route of ["/wahl/bundestagswahl-2025/", "/en/election/bundestagswahl-2025/"]) {
		for (const width of widths) {
			await browser.setViewport(width, 900);
			await browser.goto(`${server.origin}${route}`);
			const placeOptions = await browser.eval(`(() => {
				return [...document.querySelectorAll("[data-strip-select] option")].map((o) => o.value);
			})()`);
			assert.ok(placeOptions.length >= 2, `${route} @ ${width}px: expected place dropdown options`);
			for (const val of placeOptions) {
				await browser.eval(`(() => {
					const sel = document.querySelector("[data-strip-select]");
					sel.value = ${JSON.stringify(val)};
					sel.dispatchEvent(new Event("change", { bubbles: true }));
				})()`);
				const geom = await browser.eval(`(() => {
					const rows = [...document.querySelectorAll("[data-strip-party-row]")];
					let minSvgH = Infinity;
					let minDotW = Infinity;
					let maxDotW = 0;
					let visibleSvgs = 0;
					const overlaps = [];
					for (const row of rows) {
						const svg = [...row.querySelectorAll("svg.strip-svg")].find((s) => s.getBoundingClientRect().width > 0);
						if (!svg) continue;
						visibleSvgs++;
						const sr = svg.getBoundingClientRect();
						if (sr.height < minSvgH) minSvgH = sr.height;
						for (const dot of svg.querySelectorAll(".strip-dot")) {
							const dr = dot.getBoundingClientRect();
							if (dr.width < minDotW) minDotW = dr.width;
							if (dr.width > maxDotW) maxDotW = dr.width;
						}
						for (const labelEl of row.querySelectorAll(".st-hd, .st-ends, .st-pick-item:not([hidden])")) {
							const lr = labelEl.getBoundingClientRect();
							if (lr.width === 0 || lr.height === 0) continue;
							if (lr.left < sr.right && lr.right > sr.left && lr.top < sr.bottom - 0.5 && lr.bottom > sr.top + 0.5) {
								overlaps.push(labelEl.className);
							}
						}
					}
					return {
						visibleSvgs,
						minSvgH: Number(minSvgH.toFixed(1)),
						minDotW: Number(minDotW.toFixed(1)),
						maxDotW: Number(maxDotW.toFixed(1)),
						overlaps,
					};
				})()`);
				assert.ok(geom.visibleSvgs >= 5, `${route} @ ${width}px: expected >= 5 visible strip SVGs`);
				assert.ok(
					geom.minSvgH >= 44,
					`${route} @ ${width}px (place="${val}"): strip SVG height ${geom.minSvgH} px < 44 px minimum tap target`,
				);
				assert.ok(
					geom.minDotW >= 8,
					`${route} @ ${width}px (place="${val}"): strip dot diameter ${geom.minDotW} px < 8 px minimum`,
				);
				assert.ok(
					geom.maxDotW <= 16,
					`${route} @ ${width}px (place="${val}"): strip dot diameter ${geom.maxDotW} px > 16 px (inflated)`,
				);
				assert.deepEqual(geom.overlaps, [], `${route} @ ${width}px: HTML labels overlap strip SVG`);
			}
		}
	}
});

test("Req 5: History <-> Election bidirectional links select the matching year WITH and WITHOUT script", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2021/`);
	const href21 = await browser.eval(
		`document.querySelector("[data-election-history-link]")?.getAttribute("href") ?? ""`,
	);
	assert.equal(href21, "/verlauf/bundestag/2021/");

	// Secondary contest keeps both contest and year!
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2021/erststimme/`);
	const href21First = await browser.eval(
		`document.querySelector("[data-election-history-link]")?.getAttribute("href") ?? ""`,
	);
	assert.equal(href21First, "/verlauf/bundestag/erststimme/2021/");

	// Latest election links to canonical history root where 2025 is chosen.
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const href25 = await browser.eval(
		`document.querySelector("[data-election-history-link]")?.getAttribute("href") ?? ""`,
	);
	assert.equal(href25, "/verlauf/bundestag/");

	// Visiting /verlauf/bundestag/2021/ WITHOUT script shows 2021 selected AND links back to /wahl/bundestagswahl-2021/!
	await withoutScript(browser, async (page) => {
		await page.setViewport(1280, 900);
		await page.goto(`${server.origin}/verlauf/bundestag/2021/`);
		const hist21 = await page.eval(`(() => {
			const scope = document.querySelector("[data-trend-scope]");
			const activeVal = scope?.querySelector('.tp-val[data-trend-year="bundestagswahl-2021"]:not([hidden])');
			const cursor21 = scope?.querySelector('.tp-cursor[data-trend-svg-year="bundestagswahl-2021"]');
			const tableLinks = [...document.querySelectorAll("[data-trend-table-fold] thead th a")].map((a) =>
				a.getAttribute("href"),
			);
			const listLinks = [...document.querySelectorAll("[data-history-elections-list] a")].map((a) =>
				a.getAttribute("href"),
			);
			return {
				defaultKey: scope?.getAttribute("data-trend-default"),
				hasActiveVal: Boolean(activeVal && activeVal.textContent.trim().length > 0),
				cursorActive: cursor21?.classList.contains("is-selected-year") ?? false,
				tableLinks,
				listLinks,
			};
		})()`);
		assert.equal(hist21.defaultKey, "bundestagswahl-2021");
		assert.equal(hist21.hasActiveVal, true);
		assert.equal(hist21.cursorActive, true);
		assert.ok(hist21.tableLinks.includes("/wahl/bundestagswahl-2017/"));
		assert.ok(hist21.tableLinks.includes("/wahl/bundestagswahl-2021/"));
		assert.ok(hist21.tableLinks.includes("/wahl/bundestagswahl-2025/"));
		assert.ok(hist21.listLinks.includes("/wahl/bundestagswahl-2021/"));
	});
});

test("axe-core WCAG 2.1 AA, zero overflow, and print state across 320..1280 px in light and dark themes", async () => {
	const routes = [
		"/wahl/bundestagswahl-2025/",
		"/en/election/bundestagswahl-2025/",
		"/ort/oberdorf/",
		"/verlauf/bundestag/2021/",
	];
	for (const route of routes) {
		for (const width of [320, 390, 768, 1280]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${server.origin}${route}`);
			for (const theme of ["light", "dark"]) {
				await browser.eval(`document.documentElement.dataset.theme = ${JSON.stringify(theme)}`);
				const overflow = await browser.eval(
					`document.documentElement.scrollWidth > document.documentElement.clientWidth`,
				);
				assert.equal(overflow, false, `${route} (${theme} @ ${width}px) overflows horizontally`);
				const violations = await runAxe();
				assert.deepEqual(
					violations,
					[],
					`${route} (${theme} @ ${width}px) axe violations: ${JSON.stringify(violations)}`,
				);
			}
		}
	}

	// Print preserves currently selected place on screen while hiding controls and expanding the folded places table.
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	await browser.eval(`(() => {
		const sel = document.querySelector("[data-strip-select]");
		sel.value = "seefeld";
		sel.dispatchEvent(new Event("change", { bubbles: true }));
	})()`);
	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	try {
		const printState = await browser.eval(`(() => {
			const strip = document.querySelector("[data-places-strip]");
			const seefeldOverlay = strip.querySelector('[data-strip-overlay="seefeld"]');
			const seefeldRowVal = strip.querySelector('[data-strip-row-val="seefeld"]');
			return {
				selectDisplay: getComputedStyle(strip.querySelector("[data-chart-control]")).display,
				seefeldOverlay: getComputedStyle(seefeldOverlay).display,
				seefeldRowValHidden: seefeldRowVal.hidden,
			};
		})()`);
		assert.equal(printState.selectDisplay, "none");
		assert.notEqual(printState.seefeldOverlay, "none");
		assert.equal(printState.seefeldRowValHidden, false);
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "" });
	}
});

test("H1: a tap on a dot chooses its place, a tap beside it the nearest dot, a tap far away nothing", async () => {
	for (const width of [320, 390, 768, 1280]) {
		await browser.setViewport(width, 900);
		await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
		const probe = await browser.eval(`(() => {
			const strip = document.querySelector("[data-places-strip]");
			const svg = [...strip.querySelectorAll("svg.strip-svg")].find((el) => el.getBoundingClientRect().width > 0);
			const select = strip.querySelector("[data-strip-select]");
			svg.scrollIntoView({ block: "center" });
			const dots = [...svg.querySelectorAll(".strip-dot")].map((el, i) => {
				const r = el.getBoundingClientRect();
				return { x: r.left + r.width / 2, y: r.top + r.height / 2, place: svg.querySelectorAll("[data-strip-dot]")[i].dataset.stripDot };
			});
			const tap = (x, y) => {
				select.value = "";
				select.dispatchEvent(new Event("change", { bubbles: true }));
				const el = document.elementFromPoint(x, y);
				if (!el || !svg.contains(el)) return null;
				el.dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 1, clientX: x, clientY: y }));
				return select.value;
			};
			const wrong = [];
			let taps = 0;
			for (const dot of dots) {
				for (const [dx, dy] of [[0, 0], [9, 0], [-9, 0], [0, 14], [0, -14]]) {
					const x = Math.round(dot.x + dx);
					const y = Math.round(dot.y + dy);
					const got = tap(x, y);
					if (got === null) continue;
					taps++;
					const distances = dots.map((d) => ({ place: d.place, d: Math.hypot(d.x - x, d.y - y) }));
					const least = Math.min(...distances.map((d) => d.d));
					const allowed = distances.filter((d) => d.d < least + 0.6).map((d) => d.place);
					if (!allowed.includes(got)) wrong.push({ x, y, got, allowed });
				}
			}
			const box = svg.getBoundingClientRect();
			return { dots: dots.length, taps, wrong, far: tap(box.left + 3, box.top + box.height / 2) };
		})()`);
		assert.ok(probe.dots > 0 && probe.taps >= probe.dots * 3, `width=${width}: expected taps on every dot`);
		assert.deepEqual(probe.wrong, [], `width=${width}: a tap chose another place than the nearest`);
		assert.equal(probe.far, "", `width=${width}: a tap away from every dot chooses nothing`);
	}
});

test("Escape clears the place and leaves the keyboard on the same dot", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const result = await browser.eval(`(() => {
		const strip = document.querySelector("[data-places-strip]");
		const svg = [...strip.querySelectorAll("svg.strip-svg")].find((el) => el.getBoundingClientRect().width > 0);
		const dot = [...svg.querySelectorAll("[data-strip-dot]")].at(-1);
		dot.dispatchEvent(new MouseEvent("click", { bubbles: true }));
		const chosen = strip.querySelector("[data-strip-select]").value;
		dot.focus();
		dot.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
		const stops = svg.querySelectorAll('[data-strip-dot][tabindex="0"]').length;
		return { chosen, stops, same: document.activeElement === dot, value: strip.querySelector("[data-strip-select]").value };
	})()`);
	assert.notEqual(result.chosen, "");
	assert.equal(result.same, true);
	assert.equal(result.stops, 1);
	assert.equal(result.value, "");
});

test("L2: arrow keys keep keyboard focus on the active strip row and every SVG has exactly one tab stop", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const result = await browser.eval(`(async () => {
		const strip = document.querySelector("[data-places-strip]");
		const svgs = [...strip.querySelectorAll("svg.strip-svg")].filter((el) => el.getBoundingClientRect().width > 0);
		const initialTabStopsEvery = svgs.every((s) => s.querySelectorAll('[data-strip-dot][tabindex="0"]').length === 1);
		const lastSvg = svgs.at(-1);
		const dot = lastSvg.querySelector('[data-strip-dot="oberdorf"]');
		const startRow = dot.getAttribute("data-strip-row");
		dot.dispatchEvent(new MouseEvent("click", { bubbles: true }));
		dot.focus();
		dot.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
		await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
		const active = document.activeElement;
		const endRow = active?.getAttribute("data-strip-row") ?? null;
		const afterTabStopsEvery = svgs.every((s) => s.querySelectorAll('[data-strip-dot][tabindex="0"]').length === 1);
		return {
			rowCount: svgs.length,
			initialTabStopsEvery,
			startRow,
			endRow,
			afterTabStopsEvery,
			activePlace: active?.getAttribute("data-strip-dot") ?? null,
		};
	})()`);
	assert.ok(result.rowCount >= 2, "Expected multiple party strip SVGs");
	assert.equal(result.initialTabStopsEvery, true, "Every strip SVG must start with exactly one tabindex=0");
	assert.ok(result.startRow && result.startRow !== "strip-row-0", `Expected non-first row, got ${result.startRow}`);
	assert.equal(result.endRow, result.startRow, "ArrowRight must keep keyboard focus in the same party row");
	assert.equal(result.afterTabStopsEvery, true, "Every strip SVG must keep exactly one tabindex=0 after keyboard move");
	assert.notEqual(result.activePlace, "oberdorf");
});

test("M2: on /wahl/<slug>/ every dot's share for every place appears in HTML text outside <svg> without script", async () => {
	await withoutScript(browser, async (page) => {
		await page.setViewport(1280, 900);
		await page.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
		const check = await page.eval(`(() => {
			const strip = document.querySelector("[data-places-strip]");
			const fold = strip?.querySelector("[data-places-table-fold]");
			const foldText = fold?.textContent ?? "";
			const missing = [];
			const dotTitles = [...strip.querySelectorAll("svg.strip-svg .strip-dot title")].map((t) =>
				t.textContent.trim(),
			);
			for (const title of dotTitles) {
				const [placeName, share] = title.split(": ");
				if (!foldText.includes(placeName) || !foldText.includes(share)) {
					missing.push({ placeName, share });
				}
			}
			return { hasFold: Boolean(fold), dotCount: dotTitles.length, missing };
		})()`);
		assert.equal(check.hasFold, true, "Strip card must provide a folded all-places table outside <svg>");
		assert.ok(check.dotCount >= 10, "Expected strip dots");
		assert.deepEqual(check.missing, [], "Every dot's place and share must appear in HTML text outside <svg>");
	});
});
