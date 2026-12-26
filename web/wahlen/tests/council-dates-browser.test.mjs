// Live headless Chromium + axe-core verification for /gemeindevertretung/,
// /en/municipal-council/, /termine/, and /en/dates/:
// - Zero horizontal overflow and zero axe violations at 320, 375 and 1280 px
//   in both light and dark themes
// - Hemicycle gives way cleanly to the seats table at 320 px, shows compact
//   half circle at 375 px, and wide labelled half circle with zero colliding
//   group labels at 1280 px
// - Works without JavaScript (using withoutScript from tests/helpers/chrome.mjs)
// - Print media and forced-colors (light & dark) pass cleanly.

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

const ROUTES = ["/gemeindevertretung/", "/en/municipal-council/", "/termine/", "/en/dates/"];

const chromeBin = findHeadlessChrome();
let server;
let browser;
let axeSource = null;

before(async () => {
	if (!chromeBin) return;
	const distDir = ensureFixtureDist();
	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
	const loaded = await loadAxeCoreSource();
	axeSource = loaded?.source ?? null;
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
});

async function runAxe(label, { skip = [] } = {}) {
	if (!axeSource) throw new Error("axe-core bundle not found");
	await browser.eval(`(() => { if (!window.axe) { ${axeSource} } })()`);
	const result = await browser.eval(`(async () => {
		const r = await window.axe.run(document, {
			runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"] },
			rules: ${JSON.stringify(Object.fromEntries(skip.map((rule) => [rule, { enabled: false }])))},
		});
		return r.violations.map(v => ({
			id: v.id,
			impact: v.impact,
			help: v.help,
			nodes: v.nodes.slice(0, 3).map(n => n.html)
		}));
	})()`);
	assert.deepEqual(result, [], `${label}: axe-core found violations:\n${JSON.stringify(result, null, 2)}`);
}

test("council and dates pages have zero overflow and zero axe violations at 320, 375 and 1280 px in light & dark", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const theme of ["light", "dark"]) {
		for (const width of [320, 375, 1280]) {
			await browser.setViewport(width, 900);
			for (const route of ROUTES) {
				await browser.goto(`${server.origin}${route}`);
				await browser.eval(`(() => {
					document.documentElement.dataset.theme = ${JSON.stringify(theme)};
					return new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
				})()`);

				const metrics = await browser.eval(`(() => ({
					scrollWidth: document.documentElement.scrollWidth,
					clientWidth: document.documentElement.clientWidth
				}))()`);
				assert.ok(
					metrics.scrollWidth <= metrics.clientWidth,
					`${route} (${theme} @ ${width}px): horizontal overflow (${metrics.scrollWidth} > ${metrics.clientWidth})`,
				);

				await runAxe(`${route} (${theme} @ ${width}px)`);
			}
		}
	}
});

test("hemicycle gives way to the seats table at 320 px, shows compact SVG at 375 px, and non-overlapping labels at 1280 px", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(320, 900);
	await browser.goto(`${server.origin}/gemeindevertretung/`);
	const at320 = await browser.eval(`(() => ({
		figureHidden: getComputedStyle(document.querySelector("[data-hemicycle-figure]")).display === "none",
		tableVisible: document.querySelector("[data-council-seats-table]").getBoundingClientRect().height > 50,
	}))()`);
	assert.deepEqual(at320, { figureHidden: true, tableVisible: true });

	await browser.setViewport(375, 900);
	const at375 = await browser.eval(`(() => ({
		figureVisible: getComputedStyle(document.querySelector("[data-hemicycle-figure]")).display !== "none",
		compactVisible: getComputedStyle(document.querySelector(".hemicycle-compact")).display !== "none",
		wideHidden: getComputedStyle(document.querySelector(".hemicycle-wide")).display === "none",
	}))()`);
	assert.deepEqual(at375, { figureVisible: true, compactVisible: true, wideHidden: true });

	await browser.setViewport(1280, 900);
	const at1280 = await browser.eval(`(() => {
		const wide = document.querySelector(".hemicycle-wide");
		const wideRect = wide.getBoundingClientRect();
		const labels = [...wide.querySelectorAll(".group-label")].map((el) => {
			const r = el.getBoundingClientRect();
			return { text: el.textContent.trim(), left: r.left, right: r.right, top: r.top, bottom: r.bottom };
		});
		const overlaps = [];
		for (let i = 0; i < labels.length; i++) {
			for (let j = i + 1; j < labels.length; j++) {
				const a = labels[i];
				const b = labels[j];
				if (a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top) {
					overlaps.push([a.text, b.text]);
				}
			}
		}
		const clipped = labels.filter((l) => l.left < wideRect.left - 2 || l.right > wideRect.right + 2);
		return {
			wideVisible: getComputedStyle(wide).display !== "none",
			labelCount: labels.length,
			overlaps,
			clipped: clipped.map((l) => l.text),
		};
	})()`);
	assert.deepEqual(at1280, { wideVisible: true, labelCount: 6, overlaps: [], clipped: [] });
});

test("council members table does not overflow or clip Since dates on phones (320 and 375 px)", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const width of [320, 375]) {
		await browser.setViewport(width, 900);
		for (const route of ["/gemeindevertretung/", "/en/municipal-council/"]) {
			await browser.goto(`${server.origin}${route}`);
			const check = await browser.eval(`(() => {
				const wrap = document.querySelector("[data-council-members] .table-wrap");
				const table = wrap.querySelector("table");
				const wrapRect = wrap.getBoundingClientRect();
				const clippedTimes = [...wrap.querySelectorAll("time")]
					.map((el) => {
						const r = el.getBoundingClientRect();
						return { text: el.textContent.trim(), left: r.left, right: r.right };
					})
					.filter((r) => r.left < wrapRect.left - 1 || r.right > wrapRect.right + 1);
				return {
					tableScrollWidth: table.scrollWidth,
					wrapClientWidth: wrap.clientWidth,
					clippedTimes,
				};
			})()`);
			assert.ok(
				check.tableScrollWidth <= check.wrapClientWidth + 1,
				`${route} @ ${width}px: members table overflows wrapper (${check.tableScrollWidth} > ${check.wrapClientWidth})`,
			);
			assert.deepEqual(
				check.clippedTimes,
				[],
				`${route} @ ${width}px: Since dates clipped inside .table-wrap: ${JSON.stringify(check.clippedTimes)}`,
			);
		}
	}
});

test("council and dates pages work without JavaScript, in print media, and in forced-colors mode", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await withoutScript(browser, async (page) => {
		await page.setViewport(1280, 900);
		await page.goto(`${server.origin}/gemeindevertretung/`);
		const councilNoJs = await page.eval(`(() => ({
			toggleHidden: getComputedStyle(document.querySelector(".nav-tools .theme-toggle")).display === "none",
			seatRows: document.querySelectorAll("[data-council-seat-row]").length,
			memberRows: document.querySelectorAll("[data-council-member]").length,
			elsewhereCards: document.querySelectorAll("[data-elsewhere-level]").length,
		}))()`);
		assert.deepEqual(councilNoJs, { toggleHidden: true, seatRows: 6, memberRows: 19, elsewhereCards: 4 });

		await page.goto(`${server.origin}/termine/`);
		const datesNoJs = await page.eval(`(() => ({
			toggleHidden: getComputedStyle(document.querySelector(".nav-tools .theme-toggle")).display === "none",
			entries: document.querySelectorAll("[data-coming-entry]").length,
			icsHref: document.querySelector("[data-ics-download]")?.getAttribute("href"),
		}))()`);
		assert.deepEqual(datesNoJs, { toggleHidden: true, entries: 4, icsHref: "/termine/wahlen.ics" });
	});

	// Print media on both pages.
	await browser.setViewport(1280, 900);
	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	await browser.goto(`${server.origin}/gemeindevertretung/`);
	const councilPrint = await browser.eval(`(() => ({
		navHidden: getComputedStyle(document.querySelector(".site-nav")).display === "none",
		csvHidden: getComputedStyle(document.querySelector(".csv-bar")).display === "none",
		tableVisible: getComputedStyle(document.querySelector("[data-council-seats-table]")).display !== "none",
	}))()`);
	assert.deepEqual(councilPrint, { navHidden: true, csvHidden: true, tableVisible: true });

	await browser.goto(`${server.origin}/termine/`);
	const datesPrint = await browser.eval(`(() => ({
		downloadHidden: getComputedStyle(document.querySelector("[data-ics-download]")).display === "none",
		subscribeVisible: getComputedStyle(document.querySelector("[data-ics-subscribe-url]")).display !== "none",
	}))()`);
	assert.deepEqual(datesPrint, { downloadHidden: true, subscribeVisible: true });

	// Forced-colors mode (light & dark) on both pages.
	for (const scheme of ["light", "dark"]) {
		await browser.send("Emulation.setEmulatedMedia", {
			media: "screen",
			features: [
				{ name: "forced-colors", value: "active" },
				{ name: "prefers-color-scheme", value: scheme },
			],
		});
		for (const route of ["/gemeindevertretung/", "/termine/"]) {
			await browser.goto(`${server.origin}${route}`);
			await runAxe(`${route} (forced-colors ${scheme})`, { skip: ["color-contrast"] });
			const unreadable = await browser.eval(`(() => {
				const lum = (rgb) => rgb.match(/[\\d.]+/g).slice(0, 3).map(Number)
					.map((v) => v / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
					.reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
				const canvas = lum(getComputedStyle(document.body).backgroundColor);
				return [...document.querySelectorAll("body *")]
					.filter((el) => [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()))
					.filter((el) => el.checkVisibility() && getComputedStyle(el).forcedColorAdjust === "auto" && !el.closest("script,style,noscript,svg"))
					.map((el) => [el.outerHTML.slice(0, 80), lum(getComputedStyle(el).color)])
					.map(([html, fg]) => [html, (Math.max(fg, canvas) + 0.05) / (Math.min(fg, canvas) + 0.05)])
					.filter(([, ratio]) => ratio < 4.5);
			})()`);
			assert.deepEqual(unreadable, [], `${route} forced-colors (${scheme}): text below 4.5:1`);
		}
	}
	await browser.send("Emulation.setEmulatedMedia", { media: "", features: [] });
});
