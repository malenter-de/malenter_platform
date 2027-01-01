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
import { readFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { ensureFixtureDist, pkgRoot } from "./helpers/build.mjs";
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

	// 1. History, Place, and Start parity against TrendTableFold (visible dots + reading share/muni/ref/change)
	const fedApi = JSON.parse(
		await readFile(path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001/history/federal.json"), "utf8"),
	);
	const placeApi = JSON.parse(
		await readFile(path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001/places/oberdorf.json"), "utf8"),
	);
	const expectedChanges = (series, locale) => {
		const map = {};
		const dec = locale === "de" ? "," : ".";
		for (const s of series.filter((x) => x.contest === "second_vote" && !x.folded)) {
			for (const pt of s.points) {
				const c = pt.comparison?.points;
				map[`${pt.election}:${s.party.key}`] =
					c === null || c === undefined
						? "–"
						: `${c > 0 ? "+" : c < 0 ? "−" : ""}${Math.abs(c).toFixed(1).replace(".", dec)}`;
			}
		}
		return map;
	};
	for (const route of [
		"/",
		"/en/",
		"/verlauf/bundestag/",
		"/en/history/federal/",
		"/ort/oberdorf/",
		"/en/place/oberdorf/",
	]) {
		const locale = route.startsWith("/en/") ? "en" : "de";
		const apiSeries = route.includes("oberdorf")
			? placeApi.kinds.find((h) => h.kind === "federal").series
			: fedApi.series;
		const changeMap = expectedChanges(apiSeries, locale);
		await browser.goto(`${server.origin}${route}`);
		const parity = await browser.eval(`((changeMap) => {
			const norm = (s) => s.replace(/\\u00A0/g, " ").replace(/\\s+/g, " ").trim();
			const root = document.querySelector("[data-years-picture]");
			const fold = document.querySelector("[data-trend-table-fold]");
			if (!fold) return { missingFold: true, checked: 0, hiddenDots: 0, readingChecked: 0, mismatches: [] };
			const colSlugs = [...root.querySelectorAll(".yp-y")].map((i) => i.getAttribute("data-yp-slot"));
			const tbl = { own: new Map(), municipality: new Map(), reference: new Map() };
			for (const tr of fold.querySelectorAll("tbody tr[data-trend-table-level]")) {
				const lvl = tr.getAttribute("data-trend-table-level");
				const pk = tr.getAttribute("data-history-party-row") || (tr.getAttribute("data-trend-table-row") ?? "").split(":").at(-1);
				if (pk && tbl[lvl] && !tbl[lvl].has(pk)) tbl[lvl].set(pk, [...tr.querySelectorAll("td .cell-share")].map((el) => norm(el.textContent)));
			}
			const slugs = colSlugs.length > 0 ? colSlugs : [...fold.querySelectorAll("thead th[data-trend-col-slug]")].map((th) => th.getAttribute("data-trend-col-slug"));
			const mismatches = [];
			let checked = 0;
			let hiddenDots = 0;
			for (const dot of root.querySelectorAll("[data-yp-dot-party]")) {
				const pk = dot.getAttribute("data-yp-dot-party");
				const slot = dot.getAttribute("data-yp-dot-slot");
				const val = norm(dot.getAttribute("data-yp-dot-value") ?? "");
				const tblVal = tbl.own.get(pk)?.[slugs.indexOf(slot)] ?? null;
				const ended = Boolean(root.querySelector('.yp-s.is-ended[data-yp-series-key="' + pk + '"]'));
				if (!ended && (getComputedStyle(dot).display === "none" || dot.getBoundingClientRect().width <= 0)) hiddenDots++;
				checked++;
				if (tblVal !== val) mismatches.push({ kind: "dot", pk, slot, picture: val, table: tblVal });
			}
			let readingChecked = 0;
			for (const ro of root.querySelectorAll(".yp-ro[data-yp-reading]")) {
				const colIdx = slugs.indexOf(ro.getAttribute("data-yp-reading"));
				const isPlace = Boolean(ro.querySelector(".yp-col-sub"));
				for (const tr of ro.querySelectorAll("tbody tr[data-yp-reading-row]")) {
					const rowKey = tr.getAttribute("data-yp-reading-row") ?? "";
					const pk = rowKey.slice(rowKey.indexOf(":") + 1);
					const tds = [...tr.querySelectorAll("td")];
					const ownText = norm(tr.querySelector(".yp-ro-own strong")?.textContent ?? "");
					if (ownText !== (tbl.own.get(pk)?.[colIdx] ?? null)) mismatches.push({ kind: "ro-own", rowKey, reading: ownText });
					const chgText = isPlace ? norm(tr.querySelector(".yp-ro-chg")?.textContent ?? "–") : norm(tds[1]?.textContent ?? "–");
					if (changeMap[rowKey] && chgText !== changeMap[rowKey]) mismatches.push({ kind: "ro-change", rowKey, reading: chgText, api: changeMap[rowKey] });
					if (isPlace && tbl.municipality.has(pk) && norm(tds[1]?.textContent ?? "–") !== (tbl.municipality.get(pk)?.[colIdx] ?? "–")) mismatches.push({ kind: "ro-muni", rowKey });
					const refCell = tr.querySelector(".yp-ro-ref > span:first-child");
					if (refCell && tbl.reference.has(pk) && norm(refCell.textContent ?? "–") !== (tbl.reference.get(pk)?.[colIdx] ?? "–")) mismatches.push({ kind: "ro-ref", rowKey });
					readingChecked++;
				}
			}
			return {
				missingFold: false,
				checked,
				hiddenDots,
				readingChecked,
				mismatches,
				compactAriaLabel: root.querySelector('.yp-plot[role="img"]')?.getAttribute("aria-label") ?? null,
			};
		})(${JSON.stringify(changeMap)})`);
		assert.equal(parity.missingFold, false, `${route}: missing folded data table for YearsPicture`);
		assert.ok(parity.checked >= 10, `${route}: expected >= 10 plotted dots, got ${parity.checked}`);
		assert.equal(parity.hiddenDots, 0, `${route}: L1 active plotted dots must be visibly displayed`);
		if (route !== "/" && route !== "/en/") {
			assert.ok(
				parity.readingChecked >= 10,
				`${route}: L1 expected >= 10 reading rows checked, got ${parity.readingChecked}`,
			);
		}
		assert.deepEqual(parity.mismatches, [], `${route}: picture/reading vs table/API mismatches`);
		if (route === "/" || route === "/en/") {
			assert.ok(parity.compactAriaLabel, `${route}: compact YearsPicture needs descriptive aria-label`);
			assert.doesNotMatch(
				parity.compactAriaLabel,
				/wählen|Choose/i,
				`${route}: compact YearsPicture aria-label must describe content, not a non-existent year picker (${parity.compactAriaLabel})`,
			);
		}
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

const dispatchTouch = (type, pt) => browser.send("Input.dispatchTouchEvent", { type, touchPoints: pt ? [pt] : [] });

async function dispatchKey(key, code, keyCode) {
	await browser.send("Input.dispatchKeyEvent", {
		type: "rawKeyDown",
		key,
		code,
		windowsVirtualKeyCode: keyCode,
		nativeVirtualKeyCode: keyCode,
	});
	await browser.send("Input.dispatchKeyEvent", {
		type: "keyUp",
		key,
		code,
		windowsVirtualKeyCode: keyCode,
		nativeVirtualKeyCode: keyCode,
	});
}

test("Reqs 2, 3, 4 & 10: tap, drag, touch, 44 px ‹ ›, real arrow/Home/End keys, URL hash, and keep-party across themes & reduced motion", async (t) => {
	if (!chromeBin) return t.skip("No headless Chromium");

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

	const modes = [
		{ theme: "light", reducedMotion: "no-preference" },
		{ theme: "dark", reducedMotion: "reduce" },
	];

	try {
		for (const mode of modes) {
			await browser.setViewport(1280, 900);
			await browser.send("Emulation.setEmulatedMedia", {
				media: "screen",
				features: [
					{ name: "prefers-color-scheme", value: mode.theme },
					{ name: "prefers-reduced-motion", value: mode.reducedMotion },
				],
			});
			await browser.goto(`${server.origin}/`);
			await browser.goto(`${server.origin}/verlauf/bundestag/`);
			await browser.eval(`document.documentElement.dataset.theme = ${JSON.stringify(mode.theme)}`);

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

			// 2. Tap a party button (CDU) -> brings CDU forward, updates hash & data-keep-party links
			const partyCheck = await browser.eval(`(() => {
				const root = document.querySelector("[data-years-picture]");
				const cduInput = root.querySelector('.yp-p[data-yp-party-key="cdu"]');
				cduInput.click();
				const sIdx = cduInput.getAttribute("data-yp-p");
				const area = root.querySelector('.yp-s[data-yp-s="' + sIdx + '"] .yp-ar');
				const val = root.querySelector('.yp-val[data-yp-s="' + sIdx + '"][data-yp-y="1"]');
				const keepLinks = [...document.querySelectorAll("[data-keep-party]")].map((a) => a.getAttribute("href"));
				return {
					areaDisplay: getComputedStyle(area).display,
					valVisible: getComputedStyle(val).visibility === "visible" && getComputedStyle(val).display !== "none",
					hash: window.location.hash,
					keepLinks,
				};
			})()`);
			assert.equal(partyCheck.areaDisplay, "block");
			assert.equal(partyCheck.valVisible, true);
			assert.equal(partyCheck.hash, "#cdu-2021");
			assert.ok(partyCheck.keepLinks.length >= 2 && partyCheck.keepLinks.every((h) => h?.endsWith("#cdu")));

			// 3. Real CDP keyboard events: ArrowLeft -> 2017, ArrowRight -> 2021, Home -> 2017, End -> 2025 (M3 & L1)
			await browser.eval(`document.querySelector('.yp-y[data-yp-year-token="2021"]').focus()`);
			await dispatchKey("ArrowLeft", "ArrowLeft", 37);
			assert.equal((await readState()).y, "2017", `${mode.theme}: ArrowLeft must move 2021 -> 2017`);
			await dispatchKey("ArrowRight", "ArrowRight", 39);
			assert.equal((await readState()).y, "2021", `${mode.theme}: ArrowRight must move 2017 -> 2021`);
			await dispatchKey("Home", "Home", 36);
			assert.equal((await readState()).y, "2017", `${mode.theme}: Home must jump to first year 2017`);
			await dispatchKey("End", "End", 35);
			assert.equal((await readState()).y, "2025", `${mode.theme}: End must jump to last year 2025`);

			// 4. Mouse pointer drag across canvas from 2025 -> 2017 -> 2025
			await browser.eval(`(() => {
				const canvas = document.querySelector("[data-yp-canvas]");
				const r = canvas.getBoundingClientRect();
				const x0 = r.left + r.width * 0.95;
				const x1 = r.left + r.width * 0.08;
				const y = r.top + r.height * 0.5;
				canvas.dispatchEvent(new PointerEvent("pointerdown", { clientX: x0, clientY: y, button: 0, pointerId: 1, bubbles: true }));
				canvas.dispatchEvent(new PointerEvent("pointermove", { clientX: x1, clientY: y, buttons: 1, pointerId: 1, bubbles: true }));
				canvas.dispatchEvent(new PointerEvent("pointerup", { clientX: x1, clientY: y, pointerId: 1, bubbles: true }));
			})()`);
			assert.equal((await readState()).y, "2017", `${mode.theme}: mouse drag to left edge must select 2017`);

			// 5. Real CDP touch tap + horizontal touch drag at 390 px (M3)
			await browser.setViewport(390, 844);
			const box = await browser.eval(`(() => {
				const canvas = document.querySelector("[data-yp-canvas]");
				canvas.scrollIntoView({ block: "center" });
				const r = canvas.getBoundingClientRect();
				return { left: r.left, width: r.width, midY: r.top + r.height * 0.5 };
			})()`);
			const tapX = Math.round(box.left + box.width * 0.5);
			const tapY = Math.round(box.midY);
			await dispatchTouch("touchStart", { x: tapX, y: tapY, id: 1 });
			await dispatchTouch("touchEnd");
			assert.equal((await readState()).y, "2021", `${mode.theme}: real touch tap in middle must select 2021`);

			const dragEndX = Math.round(box.left + box.width * 0.94);
			await dispatchTouch("touchStart", { x: tapX, y: tapY, id: 2 });
			await dispatchTouch("touchMove", { x: dragEndX, y: tapY, id: 2 });
			await dispatchTouch("touchEnd");
			assert.equal((await readState()).y, "2025", `${mode.theme}: horizontal touch drag to right must select 2025`);

			// 6. Direct URL hash load + live hashchange
			await browser.goto(`${server.origin}/`);
			await browser.goto(`${server.origin}/verlauf/bundestag/#spd-2017`);
			const fromHash = await readState();
			assert.equal(fromHash.p, "spd");
			assert.equal(fromHash.y, "2017");
			await browser.eval(`window.location.hash = "#cdu-2021"`);
			const afterHashChange = await readState();
			assert.equal(afterHashChange.p, "cdu");
			assert.equal(afterHashChange.y, "2021");
		}

		// M1: Place page keeps chosen party across kind and contest switches
		await browser.setViewport(1280, 900);
		await browser.goto(`${server.origin}/`);
		await browser.goto(`${server.origin}/ort/oberdorf/#cdu-2021`);
		const placeKeep = await browser.eval(`(() => {
			const kindLinks = [...document.querySelectorAll("[data-place-kind-switch] a")];
			const contestLinks = [...document.querySelectorAll("[data-place-contest-switch] a")];
			return {
				kindCount: kindLinks.length,
				kindHasAttr: kindLinks.every((a) => a.hasAttribute("data-keep-party")),
				kindHashes: kindLinks.map((a) => a.hash),
				contestHasAttr: contestLinks.every((a) => a.hasAttribute("data-keep-party")),
				contestHashes: contestLinks.map((a) => a.hash),
			};
		})()`);
		assert.ok(placeKeep.kindCount >= 2, "Place page should have >= 2 kind switch links");
		assert.equal(placeKeep.kindHasAttr, true, "M1: Place kind links must carry data-keep-party");
		assert.ok(
			placeKeep.kindHashes.every((h) => h === "#cdu"),
			`M1: Place kind links must preserve #cdu, got ${JSON.stringify(placeKeep.kindHashes)}`,
		);
		assert.equal(placeKeep.contestHasAttr, true, "M1: Place contest links must carry data-keep-party");
		assert.ok(
			placeKeep.contestHashes.every((h) => h === "#cdu"),
			`M1: Place contest links must preserve #cdu, got ${JSON.stringify(placeKeep.contestHashes)}`,
		);
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "", features: [] });
	}
});

test("Req 3 & 10: vertical touch scrolling over the canvas stays pan-y and never hijacks scroll", async (t) => {
	if (!chromeBin) return t.skip("No headless Chromium");
	await browser.setViewport(390, 600);
	await browser.goto(`${server.origin}/verlauf/bundestag/`);

	const before = await browser.eval(`(() => {
		const canvas = document.querySelector("[data-yp-canvas]");
		canvas.scrollIntoView({ block: "center" });
		const r = canvas.getBoundingClientRect();
		return {
			touchAction: getComputedStyle(canvas).touchAction,
			year: document.querySelector(".yp-y:checked")?.getAttribute("data-yp-year-token"),
			scrollY: Math.round(window.scrollY),
			x: Math.round(r.left + r.width * 0.12),
			startY: Math.round(r.top + r.height * 0.78),
		};
	})()`);
	assert.equal(before.touchAction, "pan-y");

	// Real CDP vertical swipe upward over the canvas (over 2017 while 2025 is active) must scroll the page and keep 2025.
	await dispatchTouch("touchStart", { x: before.x, y: before.startY, id: 7 });
	for (let step = 1; step <= 12; step++) {
		await dispatchTouch("touchMove", { x: before.x, y: before.startY - step * 18, id: 7 });
	}
	await dispatchTouch("touchEnd");

	const after = await browser.eval(`(async () => {
		await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
		return {
			scrollY: Math.round(window.scrollY),
			year: document.querySelector(".yp-y:checked")?.getAttribute("data-yp-year-token"),
		};
	})()`);
	assert.ok(
		after.scrollY > before.scrollY + 40,
		`L2: real vertical swipe over canvas must scroll page (scrollY ${before.scrollY} -> ${after.scrollY})`,
	);
	assert.equal(after.year, before.year, "L2: vertical touch swipe must not switch years");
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

	const overlapHelper = `const findOverlaps = (sel) => {
		const els = [...document.querySelectorAll(sel)]
			.filter((el) => el.getClientRects().length > 0 && getComputedStyle(el).display !== "none")
			.map((el) => ({ text: el.textContent.trim(), r: el.getBoundingClientRect() }));
		const out = [];
		for (let i = 0; i < els.length; i++) {
			for (let j = i + 1; j < els.length; j++) {
				const a = els[i];
				const b = els[j];
				if (Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left) > 1 && Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top) > 1) {
					out.push([a.text, b.text]);
				}
			}
		}
		return out;
	};`;

	try {
		// L1: verify motion transition actually exists under no-preference before checking reduce disables it
		await browser.setViewport(1280, 900);
		await browser.send("Emulation.setEmulatedMedia", {
			media: "screen",
			features: [{ name: "prefers-reduced-motion", value: "no-preference" }],
		});
		await browser.goto(`${server.origin}/verlauf/bundestag/`);
		const normalDur = await browser.eval(`getComputedStyle(document.querySelector(".yp-s")).transitionDuration`);
		assert.notEqual(
			normalDur,
			"0s",
			`L1: .yp-s must have a live transition under prefers-reduced-motion: no-preference (got "${normalDur}")`,
		);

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
						${overlapHelper}
						const sEl = document.querySelector(".yp-s");
						return {
							overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
							overlaps: [...findOverlaps(".yp-end"), ...findOverlaps(".yp-ax")],
							transitionDur: sEl ? getComputedStyle(sEl).transitionDuration : "0s",
						};
					})()`);
					assert.equal(check.overflow, false, `${route} (${theme} @ ${width}px) overflows horizontally`);
					assert.deepEqual(check.overlaps, [], `${route} (${theme} @ ${width}px) overlapping labels`);
					assert.equal(check.transitionDur, "0s", `${route}: reduced motion must disable transitions`);
					await runAxe(`${route} (${theme} @ ${width}px)`);
				}
			}

			// M3, H1, M4 & L1: genuine 200% root text scaling at 320 px and 390 px with every years/page fold open
			// (PlaceView's .pe-head election-list fold belongs to wa-ux-glance and is excluded from the years overflow assertion)
			for (const width of [320, 390]) {
				await browser.setViewport(width, 900);
				await browser.goto(`${server.origin}${route}`);
				await browser.eval(`(() => {
					document.documentElement.style.fontSize = "200%";
					for (const d of document.querySelectorAll("details")) {
						if (!d.querySelector(".pe-head")) d.open = true;
					}
				})()`);
				const z200 = await browser.eval(`(() => {
					${overlapHelper}
					const unfocusableScrollers = [...document.querySelectorAll(".yp-ro-wrap")]
						.filter((el) => getComputedStyle(el).display !== "none" && el.scrollWidth > el.clientWidth + 1)
						.filter((el) => el.tabIndex < 0).length;
					const controlsPastEdge = [...document.querySelectorAll(".yp-step-btn")]
						.filter((el) => el.getBoundingClientRect().width > 0)
						.filter((el) => el.getBoundingClientRect().right > window.innerWidth + 1).length;
					return {
						overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
						scrollWidth: document.documentElement.scrollWidth,
						clientWidth: document.documentElement.clientWidth,
						overlaps: [...findOverlaps(".yp-end"), ...findOverlaps(".yp-ax")],
						unfocusableScrollers,
						controlsPastEdge,
					};
				})()`);
				assert.equal(
					z200.overflow,
					false,
					`M4 ${route} @ ${width}px/200% overflowed (${z200.scrollWidth} > ${z200.clientWidth})`,
				);
				assert.deepEqual(z200.overlaps, [], `H1/L2 ${route} @ ${width}px/200% overlapping labels`);
				assert.equal(
					z200.unfocusableScrollers,
					0,
					`M4 ${route} @ ${width}px/200%: scrolling .yp-ro-wrap lacks tabindex`,
				);
				assert.equal(z200.controlsPastEdge, 0, `M4 ${route} @ ${width}px/200%: step button extends past viewport`);
			}
		}
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "", features: [] });
	}
});
