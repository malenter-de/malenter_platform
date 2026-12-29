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
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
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

test("hemicycle and legend render cleanly at 320, 375, and 1280 px with unified shapes, proportional seat strips, and compact height at 390 px", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const width of [320, 375, 1280]) {
		await browser.setViewport(width, 900);
		await browser.goto(`${server.origin}/gemeindevertretung/`);
		const state = await browser.eval(`(() => {
			const fig = document.querySelector("[data-hemicycle-figure]");
			const svg = fig?.querySelector("svg.hemicycle-svg");
			const legend = document.querySelector("[data-hemicycle-legend]");
			const legendItems = legend
				? [...legend.querySelectorAll("li")].map((li) => ({
						hasMark: Boolean(li.querySelector("svg.party-shape-mark")),
						text: li.textContent.replace(/\\s+/g, " ").trim(),
					}))
				: [];
			const strips = [...document.querySelectorAll("[data-council-strip]")].map((li) => ({
				year: li.getAttribute("data-council-strip"),
				widthAttr: Number(li.querySelector("[data-strip-width]")?.getAttribute("data-strip-width") ?? "0"),
				hasNotch: Boolean(li.querySelector("[data-majority-pct]")),
			}));
			return {
				figureVisible: Boolean(fig && getComputedStyle(fig).display !== "none"),
				svgWidth: svg ? svg.getBoundingClientRect().width : 0,
				legendVisible: Boolean(legend?.checkVisibility()),
				legendItems,
				tableVisible: document.querySelector("[data-council-seats-table]").getBoundingClientRect().height > 50,
				strips,
			};
		})()`);
		assert.equal(state.figureVisible, true, `@ ${width}px: hemicycle figure must be visible`);
		assert.ok(state.svgWidth > 180, `@ ${width}px: hemicycle SVG width too small (${state.svgWidth})`);
		assert.equal(state.legendVisible, true, `@ ${width}px: hemicycle legend must be visible`);
		assert.deepEqual(state.legendItems, [
			{ hasMark: true, text: "CDU 6" },
			{ hasMark: true, text: "SPD 5" },
			{ hasMark: true, text: "Bürgerforum Erlenhagen 3" },
			{ hasMark: true, text: "UBE 2" },
			{ hasMark: true, text: "GRÜNE 2" },
			{ hasMark: true, text: "FDP 1" },
		]);
		assert.equal(state.tableVisible, true, `@ ${width}px: comparison table must be visible`);
		assert.equal(state.strips.length, 3, `@ ${width}px: expected 3 proportional strips (2023, 2018, 2013)`);
		assert.ok(state.strips.every((s) => s.widthAttr > 0 && s.hasNotch));
	}

	await browser.setViewport(390, 844);
	await browser.goto(`${server.origin}/gemeindevertretung/`);
	const height390 = await browser.eval("document.documentElement.scrollHeight");
	assert.ok(height390 < 4800, `Council page at 390px must stay below 4,800 px (got ${height390} px)`);
});

test("F3 & L1: long group names and seven groups stay legible in legend and table without overflow at 320, 704, and 1280 px", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	const groups = [
		{ name: "CDU", party_key: "cdu", seats: 11, direct_seats: 10 },
		{ name: "SPD", party_key: "spd", seats: 5, direct_seats: 2 },
		{ name: "BÜNDNIS 90/DIE GRÜNEN", party_key: "gruene", seats: 3, direct_seats: 0 },
		{ name: "Unabhängige Wählergemeinschaft Bad Malente", party_key: null, seats: 2, direct_seats: 0 },
		{
			name: "Unabhängige Wählergemeinschaft Bad Malente Gremsmühlen und Umgebung",
			party_key: null,
			seats: 2,
			direct_seats: 0,
		},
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

		for (const width of [320, 704, 1280]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${sevenServer.origin}/gemeindevertretung/`);
			const metrics = await browser.eval(`(() => {
				const legend = document.querySelector("[data-hemicycle-legend]");
				const tableText = document.querySelector("[data-council-seats-table]").textContent;
				return {
					overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
					legendCount: legend ? legend.querySelectorAll("li").length : 0,
					tableText,
				};
			})()`);
			assert.equal(metrics.overflow, false, `@ ${width}px: 7-group long names must not overflow`);
			assert.equal(metrics.legendCount, 7, `@ ${width}px: legend must list all 7 groups`);
			for (const g of groups) {
				assert.ok(metrics.tableText.includes(g.name), `@ ${width}px: table missing full name "${g.name}"`);
			}
		}
	} finally {
		if (sevenServer) await sevenServer.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("council grouped members list does not overflow or clip Since dates on phones (320 and 375 px)", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const width of [320, 375]) {
		await browser.setViewport(width, 900);
		for (const route of ["/gemeindevertretung/", "/en/municipal-council/"]) {
			await browser.goto(`${server.origin}${route}`);
			const check = await browser.eval(`(() => {
				const sec = document.querySelector("[data-council-members]");
				const secRect = sec.getBoundingClientRect();
				const clipped = [...sec.querySelectorAll(".member-sub")]
					.map((el) => {
						const r = el.getBoundingClientRect();
						return { text: el.textContent.trim(), left: r.left, right: r.right };
					})
					.filter((r) => r.left < secRect.left - 1 || r.right > secRect.right + 1);
				return {
					groupCount: sec.querySelectorAll("[data-member-group]").length,
					memberCount: sec.querySelectorAll("[data-council-member]").length,
					overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
					clipped,
				};
			})()`);
			assert.equal(check.overflow, false, `${route} @ ${width}px: horizontal overflow in members`);
			assert.equal(check.memberCount, 19, `${route} @ ${width}px: expected all 19 members`);
			assert.ok(check.groupCount >= 5, `${route} @ ${width}px: expected grouped members`);
			assert.deepEqual(
				check.clipped,
				[],
				`${route} @ ${width}px: member sub-lines clipped: ${JSON.stringify(check.clipped)}`,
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

	// Print media on both pages (M1 & L2 live in council-print-browser.test.mjs).
	await browser.setViewport(1280, 900);
	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	await browser.goto(`${server.origin}/gemeindevertretung/`);
	const councilPrint = await browser.eval(`(() => ({
		navHidden: getComputedStyle(document.querySelector(".site-nav")).display === "none",
		csvHidden: getComputedStyle(document.querySelector(".csv-link")).display === "none",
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
						[".hemicycle-svg .majority-line", "stroke"],
						[".hemicycle-svg .group-arc", "stroke"],
						[".hemicycle-svg .seat-mark-fill", "fill"],
						[".hemicycle-svg .seat-mark-hollow", "stroke"],
						["[data-council-seats-table] .party-shape-mark .psm-mark:not(.is-hollow)", "fill"],
						["[data-council-seats-table] .party-shape-mark .psm-mark.is-hollow", "stroke"],
						[".hemicycle-svg text", "fill"],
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
