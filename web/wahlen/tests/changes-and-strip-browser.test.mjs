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

async function auditVisibleSvgTextAndCollisions(selector) {
	return browser.eval(`(() => {
		const svgs = [...document.querySelectorAll(${JSON.stringify(selector)})].filter((svg) => {
			const cs = getComputedStyle(svg);
			const r = svg.getBoundingClientRect();
			return cs.display !== "none" && cs.visibility !== "hidden" && r.width > 0 && r.height > 0;
		});
		const collisions = [];
		const smallTexts = [];
		for (const svg of svgs) {
			const texts = [...svg.querySelectorAll("text")].filter((el) => {
				if (!el.textContent || !el.textContent.trim()) return false;
				let cur = el;
				while (cur && cur !== svg.parentElement) {
					const cs = getComputedStyle(cur);
					if (cs.display === "none" || cs.visibility === "hidden" || Number(cs.opacity) === 0) return false;
					cur = cur.parentElement;
				}
				const r = el.getBoundingClientRect();
				return r.width > 0 && r.height > 0;
			});
			const svgRect = svg.getBoundingClientRect();
			const vb = svg.viewBox.baseVal;
			const scale = vb && vb.width > 0 ? svgRect.width / vb.width : 1;
			const boxes = texts.map((el) => {
				const r = el.getBoundingClientRect();
				const px = Number.parseFloat(getComputedStyle(el).fontSize) * scale;
				if (px < 10.95) {
					smallTexts.push({ text: el.textContent.trim(), px: Math.round(px * 100) / 100 });
				}
				return { text: el.textContent.trim(), l: r.left, r: r.right, t: r.top, b: r.bottom };
			});
			for (let i = 0; i < boxes.length; i++) {
				for (let j = i + 1; j < boxes.length; j++) {
					const a = boxes[i];
					const b = boxes[j];
					const overlapX = Math.min(a.r, b.r) - Math.max(a.l, b.l);
					const overlapY = Math.min(a.b, b.b) - Math.max(a.t, b.t);
					if (overlapX > 1 && overlapY > 1) {
						collisions.push({ a: a.text, b: b.text, overlapX: Math.round(overlapX), overlapY: Math.round(overlapY) });
					}
				}
			}
		}
		return { svgCount: svgs.length, collisions, smallTexts };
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

test("Req 1 & 4: Election gains/losses chart, calmer ResultBars fitting on 390 px screen, and empty-comparison sentence", async () => {
	// 390x844 phone check on Start (/) and Election (/wahl/bundestagswahl-2025/).
	await browser.setViewport(390, 844);
	for (const route of ["/", "/wahl/bundestagswahl-2025/"]) {
		await browser.goto(`${server.origin}${route}`);
		const barCheck = await browser.eval(`(() => {
			const track = document.querySelector("[data-result-bars] .bar-track-wrap");
			const share = document.querySelector("[data-result-bars] .bar-share");
			const name = document.querySelector("[data-result-bars] .bar-name");
			const votes = document.querySelector("[data-result-bars] .bar-votes");
			const rows = [...document.querySelectorAll("[data-result-bars] > .bar-list > [data-bar-row]")];
			const firstRect = rows[0].getBoundingClientRect();
			const lastRect = rows[rows.length - 1].getBoundingClientRect();
			return {
				borderTop: getComputedStyle(track).borderTopWidth,
				sharePx: Number.parseFloat(getComputedStyle(share).fontSize),
				namePx: Number.parseFloat(getComputedStyle(name).fontSize),
				votesPx: Number.parseFloat(getComputedStyle(votes).fontSize),
				unfoldedCount: rows.length,
				unfoldedSpanHeight: Math.round(lastRect.bottom - firstRect.top),
				greyCompCount: document.querySelectorAll("[data-bar-comparison], [data-bar-comparison-reason]").length,
			};
		})()`);
		assert.equal(barCheck.borderTop, "0px", `${route}: empty bar track must have no frame border`);
		assert.ok(barCheck.sharePx > barCheck.namePx, `${route}: share (${barCheck.sharePx}) > name (${barCheck.namePx})`);
		assert.ok(
			barCheck.sharePx > barCheck.votesPx,
			`${route}: share (${barCheck.sharePx}) > votes (${barCheck.votesPx})`,
		);
		assert.equal(barCheck.greyCompCount, 0, `${route}: small grey comparison line under ResultBars must be gone`);
		assert.ok(
			barCheck.unfoldedSpanHeight <= 460,
			`${route}: ${barCheck.unfoldedCount} unfolded bars span ${barCheck.unfoldedSpanHeight} px — must fit on one 390 px screen`,
		);
	}

	// Verify diverging chart structure & order on /wahl/bundestagswahl-2025/.
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const ecInfo = await browser.eval(`(() => {
		const resCard = document.querySelector(".results-card");
		const ecCard = document.querySelector("[data-election-changes]");
		const heading = ecCard.querySelector("h2")?.textContent?.trim();
		const names = [...ecCard.querySelectorAll(".ec-svg-wide .ec-name")].map((el) =>
			[...el.childNodes]
				.filter((n) => n.nodeType === 3)
				.map((n) => n.textContent)
				.join("")
				.trim(),
		);
		const barNames = [...resCard.querySelectorAll("[data-result-bars] > .bar-list .bar-name")].map((el) => el.textContent.trim());
		const bswRow = ecCard.querySelector('.ec-svg-wide [data-ec-row="ec-5"]');
		const bswHasBar = Boolean(bswRow?.querySelector(".ec-bar"));
		const bswWord = bswRow?.querySelector(".ec-status-word")?.textContent?.trim();
		const reasonText = ecCard.querySelector("[data-election-changes-reasons]")?.textContent?.trim() ?? "";
		const foldedRows = ecCard.querySelectorAll("[data-election-changes-folded] [data-ec-folded-row]").length;
		return {
			rightBelowResults: resCard.nextElementSibling === ecCard,
			heading,
			names,
			barNames,
			bswHasBar,
			bswWord,
			reasonText,
			foldedRows,
		};
	})()`);
	assert.equal(ecInfo.rightBelowResults, true, "Gains/losses card sits right below results card");
	assert.equal(ecInfo.heading, "Gewinne und Verluste gegenüber 2021");
	assert.deepEqual(ecInfo.names, ecInfo.barNames, "Gains/losses rows keep exact result order");
	assert.equal(ecInfo.bswHasBar, false, "Null comparison draws no bar");
	assert.equal(ecInfo.bswWord, "neu");
	assert.match(ecInfo.reasonText, /Trat bei der Bundestagswahl 2021 nicht an/);
	assert.equal(ecInfo.foldedRows, 6, "Folded options keep their changes under Übrige");

	// Election without comparisons renders one sentence with the official reason, zero empty bars.
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2017/`);
	const emptyEc = await browser.eval(`(() => ({
		reason: document.querySelector("[data-election-changes-empty]")?.textContent?.trim() ?? "",
		svgCount: document.querySelectorAll("[data-election-changes] svg").length,
	}))()`);
	assert.ok(emptyEc.reason.length > 10, "No-comparison election prints one official reason sentence");
	assert.equal(emptyEc.svgCount, 0, "No-comparison election renders no empty SVG");
});

test("Req 2 & 3: Places strip chart above PlacesTable and pre-selected on /ort/<place>/ with zero label collisions across all states and widths", async () => {
	// Check election page: strip sits above PlacesTable, interactive selection works via select, dot click, and keyboard.
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const initStrip = await browser.eval(`(() => {
		const strip = document.querySelector("[data-places-strip]");
		const table = document.querySelector("[data-places-table]");
		const select = strip.querySelector("[data-strip-select]");
		const activeOverlays = strip.querySelectorAll(".strip-svg-wide [data-strip-overlay].is-selected").length;
		const strokes = strip.querySelectorAll(".strip-svg-wide .strip-muni-stroke").length;
		return {
			aboveTable: Boolean(strip && table && strip.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING),
			selectVal: select.value,
			selectHeight: Math.round(select.getBoundingClientRect().height),
			activeOverlays,
			strokes,
		};
	})()`);
	assert.equal(initStrip.aboveTable, true, "Places strip must stand above PlacesTable");
	assert.equal(initStrip.selectVal, "", "Election page starts neutral with no place arbitrarily highlighted");
	assert.ok(initStrip.selectHeight >= 44, `Select height ${initStrip.selectHeight} < 44 px`);
	assert.equal(initStrip.activeOverlays, 0);
	assert.ok(initStrip.strokes >= 5, "Municipality stroke drawn on every row");

	// Tap a dot -> rings all its dots, prints values, updates select + summary + polite live region.
	const afterTap = await browser.eval(`(async () => {
		const strip = document.querySelector("[data-places-strip]");
		const dot = strip.querySelector('.strip-svg-wide [data-strip-dot="oberdorf"]');
		dot.dispatchEvent(new MouseEvent("click", { bubbles: true }));
		await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
		const overlay = strip.querySelector('.strip-svg-wide [data-strip-overlay="oberdorf"]');
		const valCount = overlay.querySelectorAll(".strip-val").length;
		const summaryHidden = strip.querySelector('[data-strip-summary="oberdorf"]').hidden;
		const selectVal = strip.querySelector("[data-strip-select]").value;
		const liveText = strip.querySelector("[data-strip-live]").textContent.trim();
		return { selected: overlay.classList.contains("is-selected"), valCount, summaryHidden, selectVal, liveText };
	})()`);
	assert.equal(afterTap.selected, true);
	assert.ok(afterTap.valCount >= 5, "Selected place carries its value in every row");
	assert.equal(afterTap.summaryHidden, false);
	assert.equal(afterTap.selectVal, "oberdorf");
	assert.match(afterTap.liveText, /Oberdorf/);

	// Keyboard ArrowRight switches to next place and announces once.
	const afterKey = await browser.eval(`(async () => {
		const strip = document.querySelector("[data-places-strip]");
		const dot = strip.querySelector('.strip-svg-wide [data-strip-dot="oberdorf"]');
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

	// Exhaustive pairwise text collision & >= 11 px font check over EVERY place state at 320, 390, 768, 1280 px!
	const widths = [320, 390, 768, 1280];
	for (const route of ["/wahl/bundestagswahl-2025/", "/en/election/bundestagswahl-2025/", "/ort/oberdorf/"]) {
		for (const width of widths) {
			await browser.setViewport(width, 900);
			await browser.goto(`${server.origin}${route}`);

			// Open any folded details on election page to check fonts with folds open too.
			const placeOptions = await browser.eval(`(() => {
				for (const d of document.querySelectorAll("[data-election-changes-folded]")) d.open = true;
				return [...document.querySelectorAll("[data-strip-select] option")].map((o) => o.value);
			})()`);
			assert.ok(placeOptions.length >= 2, `${route} @ ${width}px: expected place dropdown options`);

			const expectedSvgs = route.startsWith("/ort/") ? 1 : 2;
			for (const val of placeOptions) {
				await browser.eval(`(() => {
					const sel = document.querySelector("[data-strip-select]");
					sel.value = ${JSON.stringify(val)};
					sel.dispatchEvent(new Event("change", { bubbles: true }));
				})()`);
				const audit = await auditVisibleSvgTextAndCollisions("[data-election-changes] svg, [data-places-strip] svg");
				assert.equal(
					audit.svgCount,
					expectedSvgs,
					`${route} @ ${width}px (place="${val}"): expected ${expectedSvgs} visible chart SVG(s), got ${audit.svgCount}`,
				);
				assert.deepEqual(
					audit.collisions,
					[],
					`${route} @ ${width}px (place="${val}"): SVG label collisions: ${JSON.stringify(audit.collisions)}`,
				);
				assert.deepEqual(
					audit.smallTexts,
					[],
					`${route} @ ${width}px (place="${val}"): SVG text < 11px: ${JSON.stringify(audit.smallTexts)}`,
				);
			}
		}
	}

	// On /ort/oberdorf/ WITHOUT script: Oberdorf is pre-selected, controls hidden, values visible!
	await withoutScript(browser, async (page) => {
		await page.setViewport(1280, 900);
		await page.goto(`${server.origin}/ort/oberdorf/`);
		const placeNoJs = await page.eval(`(() => {
			const strip = document.querySelector("[data-places-strip]");
			const selectWrap = strip.querySelector("[data-chart-control]");
			const hitLayer = strip.querySelector(".strip-svg-wide [data-strip-hit-layer]");
			const oberdorfOverlay = strip.querySelector('.strip-svg-wide [data-strip-overlay="oberdorf"]');
			const oberdorfSummary = strip.querySelector('[data-strip-summary="oberdorf"]');
			return {
				selectDisplay: getComputedStyle(selectWrap).display,
				hitDisplay: getComputedStyle(hitLayer).display,
				overlayDisplay: getComputedStyle(oberdorfOverlay).display,
				summaryHidden: oberdorfSummary.hidden,
			};
		})()`);
		assert.equal(placeNoJs.selectDisplay, "none", "Dropdown hidden without script");
		assert.equal(placeNoJs.hitDisplay, "none", "Interactive dot hit targets hidden without script");
		assert.notEqual(placeNoJs.overlayDisplay, "none", "Oberdorf overlay stays visible without script");
		assert.equal(placeNoJs.summaryHidden, false, "Oberdorf summary stays visible without script");
	});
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
			const activePanel = document.querySelector("[data-chart-readout].is-active");
			const cursor21 = document.querySelector('.chart-svg-wide [data-chart-cursor="bundestagswahl-2021"]');
			const glTick21 = document.querySelector('.gl-axis-x[data-gl-xtick="bundestagswahl-2021"]');
			const tableLinks = [...document.querySelectorAll("[data-history-table] thead th a")].map((a) => a.getAttribute("href"));
			return {
				activeKey: activePanel?.getAttribute("data-chart-readout"),
				inert: activePanel?.inert ?? null,
				backHref: activePanel?.querySelector(".readout-link")?.getAttribute("href"),
				cursorActive: cursor21?.classList.contains("is-selected-year") ?? false,
				glBold: glTick21?.classList.contains("is-chosen-year") ?? false,
				tableLinks,
			};
		})()`);
		assert.equal(hist21.activeKey, "bundestagswahl-2021");
		assert.equal(hist21.inert, false);
		assert.equal(hist21.backHref, "/wahl/bundestagswahl-2021/");
		assert.equal(hist21.cursorActive, true);
		assert.equal(hist21.glBold, true);
		assert.ok(hist21.tableLinks.includes("/wahl/bundestagswahl-2017/"));
		assert.ok(hist21.tableLinks.includes("/wahl/bundestagswahl-2021/"));
		assert.ok(hist21.tableLinks.includes("/wahl/bundestagswahl-2025/"));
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

	// Print preserves currently selected place on screen while hiding controls.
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
			return {
				selectDisplay: getComputedStyle(strip.querySelector("[data-chart-control]")).display,
				seefeldOverlay: getComputedStyle(strip.querySelector('.strip-svg-wide [data-strip-overlay="seefeld"]')).display,
				seefeldSummaryHidden: strip.querySelector('[data-strip-summary="seefeld"]').hidden,
			};
		})()`);
		assert.equal(printState.selectDisplay, "none");
		assert.notEqual(printState.seefeldOverlay, "none");
		assert.equal(printState.seefeldSummaryHidden, false);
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
			const dots = [...svg.querySelectorAll(".strip-rows .strip-dot")].map((el, i) => {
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
			return { dots: dots.length, taps, wrong, far: tap(box.left + 3, box.bottom - 3) };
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
		const dot = [...strip.querySelectorAll('.strip-svg-wide [data-strip-dot]')].at(-1);
		dot.dispatchEvent(new MouseEvent("click", { bubbles: true }));
		const chosen = strip.querySelector("[data-strip-select]").value;
		dot.focus();
		dot.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
		const stops = strip.querySelectorAll('.strip-svg-wide [data-strip-dot][tabindex="0"]').length;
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
		const svg = strip.querySelector("svg.strip-svg-wide");
		const initialTabStops = svg.querySelectorAll('[data-strip-dot][tabindex="0"]').length;
		const oberdorfDots = [...svg.querySelectorAll('[data-strip-dot="oberdorf"]')];
		const lastRowDot = oberdorfDots.at(-1);
		const startRow = lastRowDot.getAttribute("data-strip-row");
		lastRowDot.dispatchEvent(new MouseEvent("click", { bubbles: true }));
		lastRowDot.focus();
		lastRowDot.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
		await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
		const active = document.activeElement;
		const endRow = active?.getAttribute("data-strip-row") ?? null;
		const afterTabStops = svg.querySelectorAll('[data-strip-dot][tabindex="0"]').length;
		return {
			rowCount: oberdorfDots.length,
			initialTabStops,
			startRow,
			endRow,
			afterTabStops,
			activePlace: active?.getAttribute("data-strip-dot") ?? null,
		};
	})()`);
	assert.ok(result.rowCount >= 2, "Expected multiple party rows in strip");
	assert.equal(result.initialTabStops, 1, "SVG must start with exactly one tabindex=0");
	assert.ok(result.startRow && result.startRow !== "strip-row-0", `Expected non-first row, got ${result.startRow}`);
	assert.equal(result.endRow, result.startRow, "ArrowRight must keep keyboard focus in the same party row");
	assert.equal(result.afterTabStops, 1, "SVG must keep exactly one tabindex=0 after keyboard move");
	assert.notEqual(result.activePlace, "oberdorf");
});

test("M2: on /ort/<place>/ every dot's share for every place appears in HTML text outside <svg> without script", async () => {
	await withoutScript(browser, async (page) => {
		await page.setViewport(1280, 900);
		await page.goto(`${server.origin}/ort/oberdorf/`);
		const check = await page.eval(`(() => {
			const strip = document.querySelector("[data-places-strip]");
			const fold = strip?.querySelector("[data-strip-places-table]");
			const foldText = fold?.textContent ?? "";
			const missing = [];
			const dotTitles = [...strip.querySelectorAll(".strip-svg-wide .strip-rows .strip-dot title")].map((t) =>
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
		assert.equal(check.hasFold, true, "/ort/oberdorf/ strip must provide a folded all-places table outside <svg>");
		assert.ok(check.dotCount >= 10, "Expected strip dots");
		assert.deepEqual(check.missing, [], "Every dot's place and share must appear in HTML text outside <svg>");
	});
});
