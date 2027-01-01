// Print-media browser tests for Council M1 (light theme on paper from dark
// screen theme with >= 4.5:1 SVG text against white) and Council L2 (hemicycle
// figure stays intact on one print page in A4 landscape PDF).

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import { ensureFixtureDist } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";

const chromeBin = findHeadlessChrome();
let server;
let browser;

before(async () => {
	if (!chromeBin) return;
	const distDir = ensureFixtureDist();
	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
});

test("Council M1: printing from dark theme renders light ground and >= 4.5:1 SVG text against white", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	const printDarkPages = [
		{
			route: "/gemeindevertretung/",
			textSelectors: [
				".hemicycle-svg .majority-label",
				".hemicycle-svg .center-total",
				".hemicycle-svg .center-caption",
			],
			htmlTextSelectors: [".hemicycle-legend .legend-name"],
			checkRing: true,
		},
		{
			route: "/verlauf/wahlbeteiligung/",
			textSelectors: [],
			htmlTextSelectors: ["[data-years-picture] .yp-end", "[data-years-picture] .yp-ax"],
			checkRing: false,
		},
		{
			route: "/ort/oberdorf/",
			textSelectors: [],
			htmlTextSelectors: ["[data-years-picture] .yp-end", "[data-years-picture] .yp-ax"],
			checkRing: false,
		},
		{
			route: "/termine/",
			textSelectors: [],
			htmlTextSelectors: [],
			checkRing: false,
		},
	];

	await browser.setViewport(1280, 900);
	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	try {
		for (const spec of printDarkPages) {
			await browser.goto(`${server.origin}${spec.route}`);
			await browser.eval(`(() => {
				document.documentElement.dataset.theme = "dark";
				return new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
			})()`);
			const printAudit = await browser.eval(`(() => {
				const cv = document.createElement("canvas");
				cv.width = cv.height = 1;
				const ctx = cv.getContext("2d", { willReadFrequently: true });
				const rgb = (col) => {
					ctx.clearRect(0, 0, 1, 1);
					ctx.fillStyle = col;
					ctx.fillRect(0, 0, 1, 1);
					return [...ctx.getImageData(0, 0, 1, 1).data];
				};
				const lum = (a) =>
					a
						.slice(0, 3)
						.map((v) => v / 255)
						.map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
						.reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
				const whiteLum = 1.0;
				const ratioVsWhite = (col) => {
					const l = lum(rgb(col));
					return +((whiteLum + 0.05) / (l + 0.05)).toFixed(2);
				};
				const bodyStyle = getComputedStyle(document.body);
				const bodyBgLum = lum(rgb(bodyStyle.backgroundColor));
				const bodyTextRatio = ratioVsWhite(bodyStyle.color);
				const svgIssues = [];
				for (const sel of ${JSON.stringify(spec.textSelectors)}) {
					const els = [...document.querySelectorAll(sel)];
					if (els.length === 0) svgIssues.push({ sel, error: "no elements matched" });
					for (const el of els) {
						const fill = getComputedStyle(el).fill;
						const ratio = ratioVsWhite(fill);
						if (ratio < 4.5) svgIssues.push({ sel, fill, ratio });
					}
				}
				for (const sel of ${JSON.stringify(spec.htmlTextSelectors ?? [])}) {
					const els = [...document.querySelectorAll(sel)].filter((el) => el.getBoundingClientRect().width > 0);
					if (els.length === 0) svgIssues.push({ sel, error: "no elements matched" });
					for (const el of els) {
						const color = getComputedStyle(el).color;
						const ratio = ratioVsWhite(color);
						if (ratio < 4.5) svgIssues.push({ sel, color, ratio });
					}
				}
				let ringLight = true;
				if (${JSON.stringify(spec.checkRing)}) {
					const rings = [...document.querySelectorAll(".hemicycle-svg .seat-mark-hollow, .party-shape-mark .psm-mark.is-hollow")];
					ringLight = rings.length > 0 && rings.every((el) => lum(rgb(getComputedStyle(el).fill)) > 0.85);
				}
				return { bodyBgLum: +bodyBgLum.toFixed(3), bodyTextRatio, svgIssues, ringLight };
			})()`);
			assert.ok(
				printAudit.bodyBgLum > 0.85,
				`${spec.route} print from dark: body background must stay light (lum=${printAudit.bodyBgLum})`,
			);
			assert.ok(
				printAudit.bodyTextRatio >= 4.5,
				`${spec.route} print from dark: body text contrast vs white must be >= 4.5:1 (got ${printAudit.bodyTextRatio}:1)`,
			);
			assert.deepEqual(
				printAudit.svgIssues,
				[],
				`${spec.route} print from dark: SVG text below 4.5:1 vs white: ${JSON.stringify(printAudit.svgIssues.slice(0, 5))}`,
			);
			assert.equal(
				printAudit.ringLight,
				true,
				`${spec.route} print from dark: hollow ring marks must stay light inside`,
			);
		}
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "", features: [] });
	}
});

test("Council L2: hemicycle figure stays intact on one print page in A4 landscape PDF", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(1280, 900);
	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	try {
		await browser.goto(`${server.origin}/gemeindevertretung/`);
		await browser.eval(`(() => {
			const fig = document.querySelector("[data-hemicycle-figure]");
			const top = document.createElement("span");
			top.textContent = "HEMICYCLE_TOP_SENTINEL";
			const bottom = document.createElement("span");
			bottom.textContent = "HEMICYCLE_BOTTOM_SENTINEL";
			fig.prepend(top);
			fig.append(bottom);
		})()`);
		const figBreak = await browser.eval(
			`getComputedStyle(document.querySelector("[data-hemicycle-figure]")).breakInside`,
		);
		assert.equal(figBreak, "avoid", "Hemicycle figure must set break-inside: avoid in print");
		const pdfRes = await browser.send("Page.printToPDF", {
			paperWidth: 11.69,
			paperHeight: 8.27,
			preferCSSPageSize: true,
			printBackground: false,
		});
		const pdfTmp = await mkdtemp(path.join(os.tmpdir(), "wahlen-l2-print-"));
		try {
			const pdfPath = path.join(pdfTmp, "council.pdf");
			await writeFile(pdfPath, Buffer.from(pdfRes.data, "base64"));
			const pdfPages = execFileSync("pdftotext", [pdfPath, "-"], { encoding: "utf8" }).split("\f");
			const topPage = pdfPages.findIndex((p) => p.includes("HEMICYCLE_TOP_SENTINEL"));
			const bottomPage = pdfPages.findIndex((p) => p.includes("HEMICYCLE_BOTTOM_SENTINEL"));
			assert.ok(topPage >= 0 && bottomPage >= 0, "Expected both hemicycle sentinels in printed PDF");
			assert.equal(topPage, bottomPage, `Hemicycle figure split across PDF pages ${topPage + 1} and ${bottomPage + 1}`);
		} finally {
			await rm(pdfTmp, { recursive: true, force: true });
		}
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "", features: [] });
	}
});

test("the printed turnout table keeps every column on an upright A4 sheet", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}
	// 210 mm less 2 x 10 mm margin at 96 px per inch.
	await browser.setViewport(718, 1000);
	await browser.goto(`${server.origin}/verlauf/wahlbeteiligung/`);
	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	const widths = await browser.eval(`(() => {
		document.querySelector("[data-turnout-table-fold]").open = true;
		const table = document.querySelector("[data-turnout-table] table");
		return { right: Math.round(table.getBoundingClientRect().right), page: document.documentElement.clientWidth };
	})()`);
	await browser.send("Emulation.setEmulatedMedia", { media: "" });
	assert.ok(widths.right <= widths.page, JSON.stringify(widths));
});

test("a printed table of seats has no scroll frame and is not cut off", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}
	// 375 px is narrower than the table: in a scroll frame its last column would be lost.
	await browser.setViewport(375, 900);
	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	try {
		for (const route of ["/wahl/gemeindewahl-2023/", "/en/election/gemeindewahl-2023/"]) {
			await browser.goto(server.origin + route);
			const wrappers = await browser.eval(`[...document.querySelectorAll("main .table-wrap")].map((el) => {
				const style = getComputedStyle(el);
				return { overflow: style.overflowX, border: style.borderTopWidth };
			})`);
			assert.ok(wrappers.length > 0, `${route}: no table to check`);
			for (const wrapper of wrappers) {
				assert.deepEqual(wrapper, { overflow: "visible", border: "0px" }, route);
			}
		}
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "" });
		await browser.setViewport(1280, 900);
	}
});
