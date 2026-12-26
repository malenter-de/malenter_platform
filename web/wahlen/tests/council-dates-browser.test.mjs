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
import { execFileSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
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
	const at320 = await browser.eval(`(() => {
		const legend = document.querySelector("[data-hemicycle-compact-legend]");
		return {
			figureHidden: getComputedStyle(document.querySelector("[data-hemicycle-figure]")).display === "none",
			legendVisible: legend ? legend.checkVisibility() : false,
			tableVisible: document.querySelector("[data-council-seats-table]").getBoundingClientRect().height > 50,
		};
	})()`);
	assert.deepEqual(at320, { figureHidden: true, legendVisible: false, tableVisible: true });

	await browser.setViewport(375, 900);
	const at375 = await browser.eval(`(() => {
		const legend = document.querySelector("[data-hemicycle-compact-legend]");
		const legendItems = legend
			? [...legend.querySelectorAll("li")].map((li) => ({
					hasSwatch: Boolean(li.querySelector("svg.group-swatch")),
					text: li.textContent.replace(/\\s+/g, " ").trim(),
				}))
			: [];
		return {
			figureVisible: getComputedStyle(document.querySelector("[data-hemicycle-figure]")).display !== "none",
			compactVisible: getComputedStyle(document.querySelector(".hemicycle-compact")).display !== "none",
			wideHidden: getComputedStyle(document.querySelector(".hemicycle-wide")).display === "none",
			legendVisible: legend ? legend.checkVisibility() : false,
			legendItems,
		};
	})()`);
	assert.deepEqual(at375, {
		figureVisible: true,
		compactVisible: true,
		wideHidden: true,
		legendVisible: true,
		legendItems: [
			{ hasSwatch: true, text: "CDU 6" },
			{ hasSwatch: true, text: "SPD 5" },
			{ hasSwatch: true, text: "Bürgerforum Erlenhagen 3" },
			{ hasSwatch: true, text: "UBE 2" },
			{ hasSwatch: true, text: "GRÜNE 2" },
			{ hasSwatch: true, text: "FDP 1" },
		],
	});

	await browser.setViewport(1280, 900);
	const at1280 = await browser.eval(`(() => {
		const wide = document.querySelector(".hemicycle-wide");
		const wideRect = wide.getBoundingClientRect();
		const legend = document.querySelector("[data-hemicycle-compact-legend]");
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
			legendVisible: legend ? legend.checkVisibility() : false,
			labelCount: labels.length,
			overlaps,
			clipped: clipped.map((l) => l.text),
		};
	})()`);
	assert.deepEqual(at1280, { wideVisible: true, legendVisible: false, labelCount: 6, overlaps: [], clipped: [] });
});

test("F3: long group names wrap inside the hemicycle at 704 and 1280 px, truncate cleanly with ellipsis when needed, and stay full in the table", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	const longName = "Unabhängige Wählergemeinschaft Bad Malente";
	const extraLongName = "Unabhängige Wählergemeinschaft Bad Malente Gremsmühlen und Umgebung";
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-long-labels-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	let longServer;
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const councilPath = path.join(apiDir, "v1/elections/039990001001/council.json");
		const council = JSON.parse(await readFile(councilPath, "utf8"));
		const rename = (s) => (s === "Bürgerforum Erlenhagen" ? longName : s === "UBE" ? extraLongName : s);
		for (const g of council.seats.groups) g.name = rename(g.name);
		for (const m of council.members) m.group = rename(m.group);
		for (const ch of council.changes) ch.group = rename(ch.group);
		await writeFile(councilPath, JSON.stringify(council, null, 2), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Long-label build failed:\n${res.stdout}\n${res.stderr}`);
		longServer = await startStaticServer(outDir);

		for (const width of [704, 1280]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${longServer.origin}/gemeindevertretung/`);
			const metrics = await browser.eval(`(() => {
				const wide = document.querySelector(".hemicycle-wide");
				const wideRect = wide.getBoundingClientRect();
				const labels = [...wide.querySelectorAll(".group-label")].map((el) => {
					const r = el.getBoundingClientRect();
					const tspans = [...el.querySelectorAll("tspan")].map((ts) => ts.textContent.trim());
					return {
						hasAriaLabel: el.hasAttribute("aria-label"),
						hasTitle: Boolean(el.querySelector("title")),
						tspans,
						text: tspans.join(" "),
						left: r.left,
						right: r.right,
						top: r.top,
						bottom: r.bottom,
					};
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
				const clipped = labels.filter(
					(l) =>
						l.left < wideRect.left - 1 ||
						l.right > wideRect.right + 1 ||
						l.top < wideRect.top - 1 ||
						l.bottom > wideRect.bottom + 1,
				);
				const tableText = document.querySelector("[data-council-seats-table]").textContent;
				return { wideVisible: getComputedStyle(wide).display !== "none", labels, overlaps, clipped, tableText };
			})()`);
			assert.equal(metrics.wideVisible, true, `@ ${width}px: wide hemicycle must be visible`);
			assert.deepEqual(metrics.overlaps, [], `@ ${width}px: group labels overlap: ${JSON.stringify(metrics.overlaps)}`);
			assert.deepEqual(
				metrics.clipped.map((c) => c.text),
				[],
				`@ ${width}px: group labels clipped outside SVG viewBox: ${JSON.stringify(metrics.clipped)}`,
			);
			assert.ok(metrics.tableText.includes(longName), `@ ${width}px: full name missing in seats table`);
			assert.ok(metrics.tableText.includes(extraLongName), `@ ${width}px: extra-long name missing in seats table`);
			assert.ok(
				metrics.labels.every((l) => !l.hasAriaLabel && !l.hasTitle),
				`@ ${width}px: aria-hidden SVG labels must not carry unread aria-label or <title> attributes`,
			);
			const truncated = metrics.labels.find((l) => /… · 2$/.test(l.text));
			assert.ok(truncated, `@ ${width}px: truncated label must end with word-end ellipsis before seats`);
		}
	} finally {
		if (longServer) await longServer.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("L1: seven groups with long names never overlap at 704 and 1280 px and fall back to the legend under the picture", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	const groups = [
		{ name: "CDU", party_key: "cdu", seats: 11, direct_seats: 10 },
		{ name: "SPD", party_key: "spd", seats: 5, direct_seats: 2 },
		{ name: "BÜNDNIS 90/DIE GRÜNEN", party_key: "gruene", seats: 3, direct_seats: 0 },
		{ name: "Wählergemeinschaft Erlenhagen Nord", party_key: null, seats: 2, direct_seats: 0 },
		{ name: "Wählergemeinschaft Erlenhagen Süd", party_key: null, seats: 2, direct_seats: 0 },
		{ name: "Freie Demokratische Partei", party_key: "fdp", seats: 1, direct_seats: 0 },
		{ name: "Südschleswigscher Wählerverband", party_key: "ssw", seats: 1, direct_seats: 0 },
	];
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-seven-groups-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	let sevenServer;
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const councilPath = path.join(apiDir, "v1/elections/039990001001/council.json");
		const council = JSON.parse(await readFile(councilPath, "utf8"));
		council.seats = { total: 25, majority: 13, groups };
		council.members = groups.flatMap((g, gi) =>
			Array.from({ length: g.seats }, (_, si) => ({
				name: `Mitglied ${gi + 1}-${si + 1}`,
				group: g.name,
				role: null,
				since: "2023-05-14",
				since_url: "https://erlenhagen.example/bekanntmachungen/gw-2023.pdf",
				profile_url: null,
			})),
		);
		council.changes = [];
		await writeFile(councilPath, JSON.stringify(council, null, 2), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `7-group build failed:\n${res.stdout}\n${res.stderr}`);
		sevenServer = await startStaticServer(outDir);

		for (const width of [704, 1280]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${sevenServer.origin}/gemeindevertretung/`);
			const metrics = await browser.eval(`(() => {
				const wide = document.querySelector(".hemicycle-wide");
				const compact = document.querySelector(".hemicycle-compact");
				const legend = document.querySelector("[data-hemicycle-compact-legend]");
				const wideVisible = getComputedStyle(wide).display !== "none";
				const compactVisible = getComputedStyle(compact).display !== "none";
				const legendVisible = legend ? legend.checkVisibility() : false;
				const labels = wideVisible
					? [...wide.querySelectorAll(".group-label")].map((el) => {
							const r = el.getBoundingClientRect();
							return { text: el.textContent.trim(), left: r.left, right: r.right, top: r.top, bottom: r.bottom };
						})
					: [];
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
				const legendItems = legend
					? [...legend.querySelectorAll("li")].map((li) => li.textContent.replace(/\\s+/g, " ").trim())
					: [];
				return { wideVisible, compactVisible, legendVisible, overlaps, legendItems };
			})()`);
			assert.deepEqual(
				metrics.overlaps,
				[],
				`@ ${width}px: 7-group labels overlap: ${JSON.stringify(metrics.overlaps)}`,
			);
			assert.equal(metrics.wideVisible, false, `@ ${width}px: crowded 7-group layout should switch off wide labels`);
			assert.equal(metrics.compactVisible, true, `@ ${width}px: compact half circle must take over`);
			assert.equal(metrics.legendVisible, true, `@ ${width}px: legend under the picture must take over`);
			assert.equal(metrics.legendItems.length, 7, `@ ${width}px: legend must list all 7 groups`);
		}
	} finally {
		if (sevenServer) await sevenServer.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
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

	// Print media on both pages, including when the reader picked dark on screen (M1).
	await browser.setViewport(1280, 900);
	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	await browser.goto(`${server.origin}/gemeindevertretung/`);
	const councilPrint = await browser.eval(`(() => ({
		navHidden: getComputedStyle(document.querySelector(".site-nav")).display === "none",
		csvHidden: getComputedStyle(document.querySelector(".csv-bar")).display === "none",
		tableVisible: getComputedStyle(document.querySelector("[data-council-seats-table]")).display !== "none",
	}))()`);
	assert.deepEqual(councilPrint, { navHidden: true, csvHidden: true, tableVisible: true });

	// M1: printing from dark theme must still render the light theme on paper, with >= 4.5:1
	// contrast against white for every drawing text element across council and line-chart pages.
	const printDarkPages = [
		{
			route: "/gemeindevertretung/",
			textSelectors: [
				".hemicycle-wide .group-label",
				".hemicycle-wide .majority-label",
				".hemicycle-wide .center-total",
				".hemicycle-wide .center-caption",
			],
			checkRing: true,
		},
		{
			route: "/ort/oberdorf/",
			textSelectors: [
				".chart-svg-wide .axis-label",
				".chart-svg-wide .axis-unit",
				".chart-svg-wide .end-label",
				".chart-svg-wide .end-label-val",
				".chart-svg-wide .break-badge-text",
			],
			checkRing: false,
		},
		{
			route: "/termine/",
			textSelectors: [],
			checkRing: false,
		},
	];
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
			let ringLight = true;
			if (${JSON.stringify(spec.checkRing)}) {
				const rings = [...document.querySelectorAll(".hemicycle-wide .seat-mark-ring, .swatch-ring")];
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
		assert.equal(printAudit.ringLight, true, `${spec.route} print from dark: hollow ring marks must stay light inside`);
	}

	// L2: in A4 landscape print, the hemicycle figure must not split across two pages.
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

			if (route === "/gemeindevertretung/") {
				const lowSvg = await browser.eval(`(() => {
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
						a.slice(0, 3)
							.map((v) => v / 255)
							.map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
							.reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
					const bg = rgb(getComputedStyle(document.body).backgroundColor);
					const ratio = (col, op = 1) => {
						const f = rgb(col);
						const m = f.slice(0, 3).map((v, i) => Math.round(v * op + bg[i] * (1 - op)));
						const a = lum(m);
						const z = lum(bg);
						return +((Math.max(a, z) + 0.05) / (Math.min(a, z) + 0.05)).toFixed(2);
					};
					const checks = [
						[".hemicycle-wide .majority-line", "stroke"],
						[".hemicycle-wide .group-leader", "stroke"],
						[".hemicycle-wide .group-arc", "stroke"],
						[".hemicycle-wide .seat-mark-fill", "fill"],
						[".hemicycle-wide .seat-mark-ring", "stroke"],
						["[data-council-seats-table] .swatch-fill", "fill"],
						["[data-council-seats-table] .swatch-ring", "stroke"],
						[".hemicycle-wide text", "fill"],
					];
					const bad = [];
					for (const [sel, prop] of checks) {
						const els = [...document.querySelectorAll(sel)];
						if (els.length === 0) bad.push({ sel, error: "no elements matched" });
						for (const el of els) {
							const st = getComputedStyle(el);
							const r = ratio(st[prop], Number(st.opacity));
							if (r < 3.0) bad.push({ sel, prop, color: st[prop], opacity: st.opacity, ratio: r });
						}
					}
					return bad;
				})()`);
				assert.deepEqual(
					lowSvg,
					[],
					`${route} forced-colors (${scheme}): SVG marks/lines/swatches below 3:1: ${JSON.stringify(lowSvg.slice(0, 5))}`,
				);
			}
		}
	}
	await browser.send("Emulation.setEmulatedMedia", { media: "", features: [] });
});
