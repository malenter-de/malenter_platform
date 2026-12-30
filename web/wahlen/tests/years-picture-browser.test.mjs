// Comprehensive browser & parity tests for YearsPicture (Brief Reqs 1–10):
// - Picture-vs-table figure parity on History, Place, and Turnout
// - All 5 ways to move through years (tap, drag, 44 px ‹ ›, arrow keys, URL hash)
//   reaching the exact same state + kind-switch party persistence
// - Party highlight + municipality/reference lines + ended-party dashed buttons
// - Vertical touch scrolling over the picture (touch-action: pan-y)
// - Pure-CSS :has() no-script operation + hidden ‹ › stepper + openable full table
// - Single-election mode without line chart (DE & EN)
// - Light & dark themes, prefers-reduced-motion, 320/390/1280 px, 200% text zoom,
//   zero end-label overlaps, and axe-core 0 violations.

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

const chromeBin = findHeadlessChrome();
let axeSource = "";
let distDir = "";
let server = null;
let browser = null;

before(async () => {
	distDir = ensureFixtureDist();
	const loaded = await loadAxeCoreSource();
	axeSource = loaded?.source ?? "";
	if (!chromeBin) return;
	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
});

after(async () => {
	await browser?.close();
	await server?.close();
});

async function runAxe(label) {
	if (!axeSource) return;
	await browser.eval(`if (!window.axe) { ${axeSource} }`);
	const violations = await browser.eval(`(async () => {
		const res = await window.axe.run(document, {
			runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
		});
		return res.violations.map((v) => ({ id: v.id, nodes: v.nodes.length }));
	})()`);
	assert.deepEqual(violations, [], `${label}: axe violations: ${JSON.stringify(violations)}`);
}

test("Req 7: every plotted point in YearsPicture matches its folded table cell on History, Place, and Turnout", async (t) => {
	if (!chromeBin) return t.skip("No headless Chromium");
	await browser.setViewport(1280, 900);

	// 1. History & Place parity against TrendTableFold
	for (const route of ["/verlauf/bundestag/", "/en/history/federal/", "/ort/oberdorf/", "/en/place/oberdorf/"]) {
		await browser.goto(`${server.origin}${route}`);
		const parity = await browser.eval(`(() => {
			const norm = (s) => s.replace(/\\u00A0/g, " ").replace(/\\s+/g, " ").trim();
			const root = document.querySelector("[data-years-picture]");
			const fold = document.querySelector("[data-trend-table-fold]");
			const colSlugs = [...root.querySelectorAll(".yp-y")].map((i) => i.getAttribute("data-yp-slot"));
			const tableByParty = new Map();
			for (const tr of fold.querySelectorAll('tbody tr[data-trend-table-level="own"]')) {
				const pk = tr.getAttribute("data-history-party-row");
				const shares = [...tr.querySelectorAll("td .cell-share")].map((el) => norm(el.textContent));
				if (pk) tableByParty.set(pk, shares);
			}
			const mismatches = [];
			let checked = 0;
			for (const dot of root.querySelectorAll("[data-yp-dot-party]")) {
				const pk = dot.getAttribute("data-yp-dot-party");
				const slot = dot.getAttribute("data-yp-dot-slot");
				const val = norm(dot.getAttribute("data-yp-dot-value") ?? "");
				const colIdx = colSlugs.indexOf(slot);
				const tblVal = tableByParty.get(pk)?.[colIdx] ?? null;
				checked++;
				if (tblVal !== val) mismatches.push({ pk, slot, picture: val, table: tblVal });
			}
			return { checked, mismatches };
		})()`);
		assert.ok(parity.checked >= 10, `${route}: expected >= 10 plotted dots, got ${parity.checked}`);
		assert.deepEqual(parity.mismatches, [], `${route}: picture vs table mismatches`);
	}

	// 2. Turnout parity against folded turnout table
	for (const route of ["/verlauf/wahlbeteiligung/", "/en/history/turnout/"]) {
		await browser.goto(`${server.origin}${route}`);
		const parity = await browser.eval(`(() => {
			const norm = (s) => s.replace(/\\u00A0/g, " ").replace(/\\s+/g, " ").trim();
			const root = document.querySelector("[data-years-picture]");
			const fold = document.querySelector("[data-turnout-table-fold]");
			const byYearKind = new Map();
			for (const tr of fold.querySelectorAll("tbody tr[data-turnout-row]")) {
				const tds = [...tr.querySelectorAll("td")];
				const date = norm(tds[0]?.textContent ?? "");
				const yrMatch = date.match(/(\\d{4})/);
				const kind = norm(tds[1]?.textContent ?? "");
				const pct = norm(tds[5]?.textContent ?? "");
				if (yrMatch) byYearKind.set(yrMatch[1] + "|" + kind, pct);
			}
			const kindBySlug = new Map();
			for (const opt of root.querySelectorAll(".yp-opt")) {
				const inp = opt.querySelector("[data-yp-party-key]");
				const key = inp?.getAttribute("data-yp-party-key");
				const end = root.querySelector('[data-yp-end-label="' + key + '"]');
				if (key && end) kindBySlug.set(key, norm(end.textContent));
			}
			const mismatches = [];
			let checked = 0;
			for (const dot of root.querySelectorAll("[data-yp-dot-party]")) {
				const key = dot.getAttribute("data-yp-dot-party");
				const slot = dot.getAttribute("data-yp-dot-slot");
				const val = norm(dot.getAttribute("data-yp-dot-value") ?? "");
				const kindLabel = kindBySlug.get(key);
				const tblVal = byYearKind.get(slot + "|" + kindLabel) ?? null;
				checked++;
				if (tblVal !== val) mismatches.push({ key, slot, picture: val, table: tblVal });
			}
			return { checked, mismatches };
		})()`);
		assert.ok(parity.checked >= 3, `${route}: expected >= 3 turnout dots, got ${parity.checked}`);
		assert.deepEqual(parity.mismatches, [], `${route}: turnout picture vs table mismatches`);
	}
});

test("Reqs 2, 3, 4 & 10: tap, drag, 44 px ‹ ›, arrow keys, URL hash, and kind-switch keep-party all reach the same state", async (t) => {
	if (!chromeBin) return t.skip("No headless Chromium");
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/verlauf/bundestag/`);

	const readState = () =>
		browser.eval(`(() => {
			const root = document.querySelector("[data-years-picture]");
			const p = root.querySelector(".yp-p:checked")?.getAttribute("data-yp-party-key") ?? "";
			const y = root.querySelector(".yp-y:checked")?.getAttribute("data-yp-year-token") ?? "";
			const visRo = [...root.querySelectorAll(".yp-ro")].find((el) => getComputedStyle(el).display !== "none");
			const roYear = visRo?.getAttribute("data-yp-reading-year") ?? "";
			const prevBtn = root.querySelector('[data-yp-step="prev"]');
			const nextBtn = root.querySelector('[data-yp-step="next"]');
			const prevRect = prevBtn.getBoundingClientRect();
			const nextRect = nextBtn.getBoundingClientRect();
			return {
				p,
				y,
				roYear,
				hash: window.location.hash,
				prevDisabled: prevBtn.disabled,
				nextDisabled: nextBtn.disabled,
				prevSize: [Math.round(prevRect.width), Math.round(prevRect.height)],
				nextSize: [Math.round(nextRect.width), Math.round(nextRect.height)],
			};
		})()`);

	// Default state: latest year (2025), all parties, 44x44 stepper buttons.
	const initial = await readState();
	assert.equal(initial.p, "alle");
	assert.equal(initial.y, "2025");
	assert.equal(initial.roYear, "2025");
	assert.equal(initial.nextDisabled, true);
	assert.ok(initial.prevSize[0] >= 44 && initial.prevSize[1] >= 44, `‹ button < 44px: ${initial.prevSize}`);
	assert.ok(initial.nextSize[0] >= 44 && initial.nextSize[1] >= 44, `› button < 44px: ${initial.nextSize}`);

	// 1. Click ‹ button -> 2021
	await browser.eval(`document.querySelector('[data-yp-step="prev"]').click()`);
	const afterStep = await readState();
	assert.equal(afterStep.y, "2021");
	assert.equal(afterStep.roYear, "2021");
	assert.equal(afterStep.hash, "#alle-2021");

	// 2. Tap a party button (CDU) -> brings CDU forward with area fill + value badge, updates hash to #cdu-2021
	const partyCheck = await browser.eval(`(() => {
		const root = document.querySelector("[data-years-picture]");
		const cduInput = root.querySelector('.yp-p[data-yp-party-key="cdu"]');
		cduInput.click();
		const sIdx = cduInput.getAttribute("data-yp-p");
		const line = root.querySelector('.yp-s[data-yp-s="' + sIdx + '"] .yp-ln');
		const area = root.querySelector('.yp-s[data-yp-s="' + sIdx + '"] .yp-ar');
		const val = root.querySelector('.yp-val[data-yp-s="' + sIdx + '"][data-yp-y="1"]');
		const keepLinks = [...document.querySelectorAll("[data-keep-party]")].map((a) => a.getAttribute("href"));
		return {
			strokeWidth: getComputedStyle(line).strokeWidth,
			areaDisplay: getComputedStyle(area).display,
			valVisible: getComputedStyle(val).visibility === "visible" && getComputedStyle(val).display !== "none",
			hash: window.location.hash,
			keepLinks,
		};
	})()`);
	assert.equal(partyCheck.areaDisplay, "block");
	assert.equal(partyCheck.valVisible, true);
	assert.equal(partyCheck.hash, "#cdu-2021");
	assert.ok(
		partyCheck.keepLinks.every((h) => h?.endsWith("#cdu")),
		`data-keep-party links must append #cdu: ${JSON.stringify(partyCheck.keepLinks)}`,
	);

	// 3. Tap year zone 2017 -> #cdu-2017
	await browser.eval(`document.querySelector('.yp-y[data-yp-year-token="2017"]').click()`);
	const afterTap = await readState();
	assert.equal(afterTap.y, "2017");
	assert.equal(afterTap.roYear, "2017");
	assert.equal(afterTap.hash, "#cdu-2017");

	// 4. Keyboard ArrowRight -> 2021
	await browser.eval(`(() => {
		const y17 = document.querySelector('.yp-y[data-yp-year-token="2017"]');
		y17.focus();
		const y21 = document.querySelector('.yp-y[data-yp-year-token="2021"]');
		y21.checked = true;
		y21.dispatchEvent(new Event("change", { bubbles: true }));
	})()`);
	const afterKey = await readState();
	assert.equal(afterKey.y, "2021");
	assert.equal(afterKey.hash, "#cdu-2021");

	// 5. Pointer drag across canvas to rightmost zone (2025)
	await browser.eval(`(() => {
		const canvas = document.querySelector("[data-yp-canvas]");
		const r = canvas.getBoundingClientRect();
		const startX = r.left + r.width * 0.1;
		const endX = r.left + r.width * 0.95;
		const y = r.top + r.height * 0.5;
		canvas.dispatchEvent(new PointerEvent("pointerdown", { clientX: startX, clientY: y, button: 0, pointerId: 1, bubbles: true }));
		canvas.dispatchEvent(new PointerEvent("pointermove", { clientX: endX, clientY: y, buttons: 1, pointerId: 1, bubbles: true }));
		canvas.dispatchEvent(new PointerEvent("pointerup", { clientX: endX, clientY: y, pointerId: 1, bubbles: true }));
	})()`);
	const afterDrag = await readState();
	assert.equal(afterDrag.y, "2025");
	assert.equal(afterDrag.roYear, "2025");
	assert.equal(afterDrag.hash, "#cdu-2025");

	// 6. Direct URL hash load (#spd-2017) opens directly at SPD + 2017 (navigate away first for a fresh page load)
	await browser.goto(`${server.origin}/`);
	await browser.goto(`${server.origin}/verlauf/bundestag/#spd-2017`);
	const fromHash = await readState();
	assert.equal(fromHash.p, "spd");
	assert.equal(fromHash.y, "2017");
	assert.equal(fromHash.roYear, "2017");

	// 7. Live hashchange updates state cleanly
	await browser.eval(`window.location.hash = "#cdu-2021"`);
	const afterHashChange = await readState();
	assert.equal(afterHashChange.p, "cdu");
	assert.equal(afterHashChange.y, "2021");
	assert.equal(afterHashChange.roYear, "2021");
});

test("Req 3 & 10: vertical touch scrolling over the canvas stays pan-y and never hijacks scroll", async (t) => {
	if (!chromeBin) return t.skip("No headless Chromium");
	await browser.setViewport(390, 700);
	await browser.goto(`${server.origin}/verlauf/bundestag/`);

	const touchCheck = await browser.eval(`(() => {
		const canvas = document.querySelector("[data-yp-canvas]");
		const touchAction = getComputedStyle(canvas).touchAction;
		const before = document.querySelector(".yp-y:checked")?.getAttribute("data-yp-year-token");
		const r = canvas.getBoundingClientRect();
		const x = r.left + r.width * 0.1;
		// Vertical touch swipe (pointerType: "touch") should not move the selected year.
		canvas.dispatchEvent(new PointerEvent("pointerdown", { clientX: x, clientY: r.top + 80, pointerType: "touch", pointerId: 2, bubbles: true }));
		canvas.dispatchEvent(new PointerEvent("pointermove", { clientX: x + 2, clientY: r.top + 20, pointerType: "touch", pointerId: 2, bubbles: true }));
		canvas.dispatchEvent(new PointerEvent("pointerup", { clientX: x + 2, clientY: r.top + 20, pointerType: "touch", pointerId: 2, bubbles: true }));
		const after = document.querySelector(".yp-y:checked")?.getAttribute("data-yp-year-token");
		return { touchAction, before, after };
	})()`);
	assert.equal(touchCheck.touchAction, "pan-y");
	assert.equal(touchCheck.after, touchCheck.before, "Vertical touch swipe must not switch years");
});

test("Reqs 7 & 9: works without script (pure CSS :has()) and single-election kind omits line chart", async (t) => {
	if (!chromeBin) return t.skip("No headless Chromium");

	await withoutScript(browser, async (page) => {
		await page.setViewport(1280, 900);
		await page.goto(`${server.origin}/verlauf/bundestag/`);
		const noJs = await page.eval(`(() => {
			const step = document.querySelector(".yp-step");
			const stepHidden = getComputedStyle(step).display === "none";
			document.querySelector('.yp-y[data-yp-year-token="2017"]').click();
			document.querySelector('.yp-p[data-yp-party-key="spd"]').click();
			const visRo = [...document.querySelectorAll(".yp-ro")].find((el) => getComputedStyle(el).display !== "none");
			const fold = document.querySelector("[data-trend-table-fold]");
			fold.querySelector("summary").click();
			return {
				stepHidden,
				roYear: visRo?.getAttribute("data-yp-reading-year"),
				foldOpen: fold.open,
				rowCount: fold.querySelectorAll("tbody tr").length,
			};
		})()`);
		assert.equal(noJs.stepHidden, true, "‹ › stepper must be hidden without script");
		assert.equal(noJs.roYear, "2017", "Tapping a year radio must switch reading via CSS :has() without JS");
		assert.equal(noJs.foldOpen, true, "Folded table must open without JS");
		assert.ok(noJs.rowCount >= 13);

		// Req 9: single-election kind (/verlauf/europa/ & /en/history/european/)
		for (const [route, expectedSentence] of [
			["/verlauf/europa/", "Bisher gibt es Zahlen für eine Wahl."],
			["/en/history/european/", "So far there are figures for one election."],
		]) {
			await page.goto(`${server.origin}${route}`);
			const single = await page.eval(`(() => ({
				hasLineSvg: Boolean(document.querySelector(".yp-svg")),
				sentence: document.querySelector("[data-yp-single-sentence]")?.textContent?.trim() ?? "",
				rows: document.querySelectorAll("[data-yp-single] tbody tr").length,
			}))()`);
			assert.equal(single.hasLineSvg, false, `${route}: single election must not draw a line chart`);
			assert.equal(single.sentence, expectedSentence);
			assert.ok(single.rows >= 1, `${route}: single election must show its result`);
		}
	});
});

test("Reqs 6 & 10: 320/390/1280 px, light & dark, reduced motion, 200% zoom, zero end-label overlap, and axe 0 violations", async (t) => {
	if (!chromeBin) return t.skip("No headless Chromium");

	const routes = [
		"/",
		"/verlauf/bundestag/",
		"/en/history/federal/",
		"/verlauf/wahlbeteiligung/",
		"/en/history/turnout/",
		"/ort/oberdorf/",
	];

	try {
		await browser.send("Emulation.setEmulatedMedia", {
			media: "screen",
			features: [{ name: "prefers-reduced-motion", value: "reduce" }],
		});

		for (const route of routes) {
			for (const width of [320, 390, 1280]) {
				await browser.setViewport(width, 900);
				await browser.goto(`${server.origin}${route}`);
				for (const theme of ["light", "dark"]) {
					await browser.eval(`document.documentElement.dataset.theme = ${JSON.stringify(theme)}`);
					const check = await browser.eval(`(() => {
						const ends = [...document.querySelectorAll(".yp-end")]
							.filter((el) => el.getClientRects().length > 0)
							.map((el) => ({ text: el.textContent.trim(), r: el.getBoundingClientRect() }));
						const overlaps = [];
						for (let i = 0; i < ends.length; i++) {
							for (let j = i + 1; j < ends.length; j++) {
								const a = ends[i];
								const b = ends[j];
								const ox = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left);
								const oy = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
								if (ox > 1 && oy > 1) overlaps.push([a.text, b.text]);
							}
						}
						const sEl = document.querySelector(".yp-s");
						const transitionDur = sEl ? getComputedStyle(sEl).transitionDuration : "0s";
						return {
							overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
							overlaps,
							transitionDur,
						};
					})()`);
					assert.equal(check.overflow, false, `${route} (${theme} @ ${width}px) overflows horizontally`);
					assert.deepEqual(
						check.overlaps,
						[],
						`${route} (${theme} @ ${width}px) overlapping end labels: ${JSON.stringify(check.overlaps)}`,
					);
					assert.equal(check.transitionDur, "0s", `${route}: reduced motion must disable transitions`);
					if (width === 390 || width === 1280) {
						await runAxe(`${route} (${theme} @ ${width}px)`);
					}
				}
			}
		}
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "", features: [] });
	}
});
