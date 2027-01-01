// Live headless Chromium + axe-core verification for web/wahlen:
// - Zero horizontal overflow at 320 px, 375 px and 1280 px
// - Zero axe-core accessibility violations in light and dark themes
// - Full functionality without JavaScript (Übrige fold, kind filter, contest
//   switch, multi-district disclosure, phone single-party selector, hidden theme toggle)
// - Theme switch with JS, print media emulation, and forced-colors emulation.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { STANDARD_WIDTHS } from "web-shared/testing/widths";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import {
	findHeadlessChrome,
	launchCdpBrowser,
	loadAxeCoreSource,
	startStaticServer,
	withoutScript,
} from "./helpers/chrome.mjs";

const PAGES_TO_AUDIT = [
	"/",
	"/en/",
	"/wahlen/",
	"/en/elections/",
	"/wahl/bundestagswahl-2025/",
	"/wahl/bundestagswahl-2025/erststimme/",
	"/wahl/gemeindewahl-2023/",
	"/wahl/europawahl-2024/",
	"/en/election/bundestagswahl-2025/",
];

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

test("320 px, 375 px and 1280 px have zero horizontal overflow and zero axe violations in light & dark themes", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const theme of ["light", "dark"]) {
		for (const width of STANDARD_WIDTHS) {
			await browser.setViewport(width, 900);
			const pages = width === 375 ? ["/", "/wahlen/", "/wahl/bundestagswahl-2025/"] : PAGES_TO_AUDIT;
			for (const route of pages) {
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

test("portal works completely without JavaScript: Übrige fold, kind filter, contest switch, districts, phone party picker, hidden theme toggle", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	// Disable JavaScript in the page itself so <noscript> rules apply as in a real browser.
	await withoutScript(browser, async (page) => {
		// 1. Start page without JS: stays light, theme toggles are hidden, Übrige unfolds via <details>.
		await page.setViewport(1280, 900);
		await page.goto(`${server.origin}/`);
		const desktopNoJs = await page.eval(`(() => ({
			themeAttr: document.documentElement.dataset.theme ?? null,
			desktopToggleHidden: getComputedStyle(document.querySelector(".nav-tools .theme-toggle")).display === "none",
		}))()`);
		assert.equal(desktopNoJs.themeAttr, "light", 'Static <html> must carry data-theme="light" without JS');
		assert.equal(desktopNoJs.desktopToggleHidden, true, "Desktop theme toggle must be hidden when JS is disabled");

		await page.setViewport(375, 900);
		await page.goto(`${server.origin}/`);
		const startState = await page.eval(`(() => {
			const drawerToggle = document.querySelector(".wa-drawer-tools .theme-toggle");
			const drawerToggleHidden = Boolean(drawerToggle) && getComputedStyle(drawerToggle).display === "none";
			const details = document.querySelector("[data-folded-options]");
			const initiallyClosed = details ? !details.open : false;
			if (details) details.querySelector("summary").click();
			const openedRows = details ? details.querySelectorAll("[data-folded-row]").length : 0;
			return { drawerToggleHidden, initiallyClosed, isOpen: details?.open ?? false, openedRows };
		})()`);
		assert.equal(startState.drawerToggleHidden, true, "Mobile drawer theme toggle must be hidden when JS is disabled");
		assert.equal(startState.initiallyClosed, true, "Übrige must start collapsed");
		assert.equal(startState.isOpen, true, "Übrige <details> must open on summary click without JS");
		assert.ok(startState.openedRows >= 4, `Expected folded rows inside Übrige, got ${startState.openedRows}`);

		// 2. All elections kind cards and folded gaps work without JS (P1 Req 3).
		await page.goto(`${server.origin}/wahlen/`);
		const electionsNoJs = await page.eval(`(() => {
			const rows = document.querySelectorAll("[data-election-row]").length;
			const kindCards = document.querySelectorAll("[data-kind-card]").length;
			const gapsFold = document.querySelector("[data-gaps-section]");
			const gapsInitiallyClosed = gapsFold ? !gapsFold.open : false;
			if (gapsFold) gapsFold.querySelector("summary").click();
			return { rows, kindCards, gapsInitiallyClosed, gapsOpened: gapsFold?.open ?? false };
		})()`);
		assert.equal(electionsNoJs.rows, 5);
		assert.equal(electionsNoJs.kindCards, 3);
		assert.equal(electionsNoJs.gapsInitiallyClosed, true, "Gaps <details> must start closed");
		assert.equal(electionsNoJs.gapsOpened, true, "Gaps <details> must open on summary click without JS");

		// 3. One election at 375 px without JS: phone party picker shows 1 party at a time and switches cleanly.
		await page.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
		const phonePlaces = await page.eval(`(() => {
			const visiblePartyHeaders = () => [...document.querySelectorAll("thead th[data-party-col]")]
				.filter(el => getComputedStyle(el).display !== "none")
				.map(el => el.dataset.partyCol);
			const before = visiblePartyHeaders();
			document.querySelector('label[for="pp-1"]').click();
			const after = visiblePartyHeaders();

			// Multi-district disclosure for Erlenhagen-Mitte opens child district rows without JS.
			const districtRows = [...document.querySelectorAll("tr.is-district")];
			const hiddenBefore = districtRows.every(r => getComputedStyle(r).display === "none");
			document.querySelector('label[for="pd-2"]').click();
			const visibleAfter = districtRows.every(r => getComputedStyle(r).display === "table-row");
			return { before, after, hiddenBefore, visibleAfter, districtCount: districtRows.length };
		})()`);
		assert.deepEqual(phonePlaces.before, ["0"], "Phone places table must show only first party initially");
		assert.deepEqual(phonePlaces.after, ["1"], "Selecting second party radio must switch column without JS");
		assert.equal(phonePlaces.districtCount, 2, "Expected 2 child district rows for Erlenhagen-Mitte");
		assert.equal(phonePlaces.hiddenBefore, true, "Child districts must be hidden before toggling");
		assert.equal(phonePlaces.visibleAfter, true, "Child districts must expand via CSS :has() without JS");

		// 4. Contest switch link navigates to Erststimme without JS.
		await page.goto(`${server.origin}/wahl/bundestagswahl-2025/erststimme/`);
		const firstVoteActive = await page.eval(
			`document.querySelector('[data-contest-switch] a[aria-current="page"]')?.textContent?.trim()`,
		);
		assert.equal(firstVoteActive, "Erststimme");
	});
});

test("theme toggle with JS, print media, and forced-colors mode work cleanly", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);

	// Theme toggle switches light -> dark -> light.
	const toggled = await browser.eval(`(() => {
		const initial = document.documentElement.dataset.theme;
		document.querySelector(".nav-tools .theme-toggle").click();
		const dark = document.documentElement.dataset.theme;
		document.querySelector(".nav-tools .theme-toggle").click();
		const back = document.documentElement.dataset.theme;
		return { initial, dark, back };
	})()`);
	assert.deepEqual(toggled, { initial: "light", dark: "dark", back: "light" });

	// Print media hides navigation, controls, and CSV bar, while showing print-meta, contest heading, and districts.
	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	try {
		const printState = await browser.eval(`(() => {
			const isHidden = (sel) => {
				const el = document.querySelector(sel);
				return Boolean(el) && getComputedStyle(el).display === "none";
			};
			const contestHeading = document.querySelector("[data-contest-heading]");
			return {
				navHidden: isHidden(".site-nav"),
				contestSwitchHidden: isHidden("[data-contest-switch]"),
				electionNavHidden: isHidden("[data-election-nav]"),
				partyPickerHidden: isHidden("[data-party-picker]"),
				districtToggleHidden: isHidden("[data-district-toggle]"),
				csvBarHidden: isHidden(".csv-bar"),
				contestHeadingText: contestHeading && getComputedStyle(contestHeading).display !== "none"
					? contestHeading.textContent.trim()
					: null,
				printMetaVisible: getComputedStyle(document.querySelector("[data-print-meta]")).display !== "none",
				allDistrictsVisible: [...document.querySelectorAll("tr.is-district")].every(r => getComputedStyle(r).display === "table-row")
			};
		})()`);
		assert.deepEqual(
			{
				navHidden: printState.navHidden,
				contestSwitchHidden: printState.contestSwitchHidden,
				electionNavHidden: printState.electionNavHidden,
				partyPickerHidden: printState.partyPickerHidden,
				districtToggleHidden: printState.districtToggleHidden,
				csvBarHidden: printState.csvBarHidden,
				printMetaVisible: printState.printMetaVisible,
				allDistrictsVisible: printState.allDistrictsVisible,
			},
			{
				navHidden: true,
				contestSwitchHidden: true,
				electionNavHidden: true,
				partyPickerHidden: true,
				districtToggleHidden: true,
				csvBarHidden: true,
				printMetaVisible: true,
				allDistrictsVisible: true,
			},
		);
		assert.match(printState.contestHeadingText ?? "", /Zweitstimme/, "Print heading must name active contest");

		// Print media on /wahlen/ keeps kind cards and hides site navigation.
		await browser.goto(`${server.origin}/wahlen/`);
		const wahlenPrint = await browser.eval(`(() => ({
			navHidden: getComputedStyle(document.querySelector(".site-nav")).display === "none",
			cardsVisible: document.querySelectorAll("[data-kind-card]").length >= 3,
		}))()`);
		assert.equal(wahlenPrint.navHidden, true, "Site navigation must be hidden in print");
		assert.equal(wahlenPrint.cardsVisible, true, "Kind cards must remain visible in print");
		await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "", features: [] });
	}

	// Forced-colors emulation (both light and dark color schemes): axe-core plus visible bars, borders and figures.
	for (const scheme of ["light", "dark"]) {
		await browser.send("Emulation.setEmulatedMedia", {
			media: "screen",
			features: [
				{ name: "forced-colors", value: "active" },
				{ name: "prefers-color-scheme", value: scheme },
			],
		});
		// axe reads the page's own text colour against the forced background, a pair nobody
		// sees; the colours the browser really paints are measured below instead.
		await runAxe(`/wahl/bundestagswahl-2025/ (forced-colors ${scheme})`, { skip: ["color-contrast"] });
		const unreadable = await browser.eval(`(() => {
			const lum = (rgb) => rgb.match(/[\\d.]+/g).slice(0, 3).map(Number)
				.map((v) => v / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
				.reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
			const canvas = lum(getComputedStyle(document.body).backgroundColor);
			return [...document.querySelectorAll("body *")]
				.filter((el) => [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()))
				.filter((el) => el.checkVisibility() && getComputedStyle(el).forcedColorAdjust === "auto" && !el.closest("script,style,noscript"))
				.map((el) => [el.outerHTML.slice(0, 80), lum(getComputedStyle(el).color)])
				.map(([html, fg]) => [html, (Math.max(fg, canvas) + 0.05) / (Math.min(fg, canvas) + 0.05)])
				.filter(([, ratio]) => ratio < 4.5);
		})()`);
		assert.deepEqual(unreadable, [], `forced-colors (${scheme}): text below 4.5:1`);
		const fcMetrics = await browser.eval(`(() => {
			const tracks = [...document.querySelectorAll(".pr-bar")];
			const fills = [...document.querySelectorAll(".pr-fill")];
			const activeLink = document.querySelector('[data-contest-switch] a[aria-current="page"]');
			return {
				trackBordersVisible: tracks.length > 0 && tracks.every((el) => Number.parseFloat(getComputedStyle(el).borderTopWidth) >= 1),
				fillsRendered: fills.length > 0 && fills.every((el) => el.getBoundingClientRect().width > 0),
				activeOutline: activeLink ? getComputedStyle(activeLink).outlineStyle !== "none" : false,
			};
		})()`);
		assert.deepEqual(
			fcMetrics,
			{ trackBordersVisible: true, fillsRendered: true, activeOutline: true },
			`forced-colors (${scheme}) must keep bar tracks, fills, and active tab visually distinct`,
		);
	}
	await browser.send("Emulation.setEmulatedMedia", { media: "", features: [] });
});

test("H2: multi-district place from the ninth place onward opens its child district rows without JS", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-nine-places-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	let nineServer;
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

		const detailPath = path.join(apiDir, "v1/elections/039990001001/elections/bundestagswahl-2025.json");
		const detail = JSON.parse(await readFile(detailPath, "utf8"));
		const singleTemplate = detail.places[0];
		const mergedPlace = detail.places.find((p) => p.unit_numbers.length > 1);
		assert.ok(mergedPlace, "Expected a multi-district place in fixture");

		// Build 8 single-district places followed by the multi-district place at index 8 (9th place).
		const ninePlaces = [];
		for (let i = 0; i < 8; i++) {
			ninePlaces.push({
				...structuredClone(singleTemplate),
				slug: `ort-${i + 1}`,
				name: `Ortsteil ${i + 1}`,
			});
		}
		ninePlaces.push(mergedPlace);
		detail.places = ninePlaces;
		await writeFile(detailPath, JSON.stringify(detail, null, 2), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `9-place build failed:\n${res.stdout}\n${res.stderr}`);

		nineServer = await startStaticServer(outDir);
		await browser.setViewport(1280, 900);
		let state;
		await withoutScript(browser, async (page) => {
			await page.goto(`${nineServer.origin}/wahl/bundestagswahl-2025/`);
			state = await page.eval(`(() => {
			const toggleLabel = document.querySelector("[data-district-toggle] label");
			const rows = [...document.querySelectorAll("tr.is-district")];
			const before = rows.map(r => getComputedStyle(r).display);
			toggleLabel.click();
			const after = rows.map(r => getComputedStyle(r).display);
			return { count: rows.length, before, after };
		})()`);
		});
		assert.equal(state.count, 2, "Expected 2 child districts for 9th place");
		assert.deepEqual(state.before, ["none", "none"], "Child districts must start hidden");
		assert.deepEqual(state.after, ["table-row", "table-row"], "9th place child districts must open without JS");
	} finally {
		if (nineServer) await nineServer.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("L3: without script on a dark device, the portal stays light and hides the theme toggle", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(1280, 900);
	await browser.send("Emulation.setEmulatedMedia", {
		media: "screen",
		features: [{ name: "prefers-color-scheme", value: "dark" }],
	});
	try {
		await withoutScript(browser, async (page) => {
			await page.goto(`${server.origin}/`);
			const result = await page.eval(`(() => {
			const themeAttr = document.documentElement.dataset.theme ?? null;
			const bg = getComputedStyle(document.body).backgroundColor;
			const oklch = bg.match(/oklch\\(\\s*([0-9.]+)/);
			const rgb = bg.match(/rgba?\\(\\s*(\\d+)\\s*,\\s*(\\d+)\\s*,\\s*(\\d+)/);
			const isLight = oklch
				? Number(oklch[1]) > 0.9
				: rgb
					? Number(rgb[1]) > 200 && Number(rgb[2]) > 200 && Number(rgb[3]) > 200
					: false;
			const toggleHidden = getComputedStyle(document.querySelector(".nav-tools .theme-toggle")).display === "none";
			return { themeAttr, bg, isLight, toggleHidden };
		})()`);
			assert.equal(result.themeAttr, "light", 'Static <html> must carry data-theme="light"');
			assert.equal(result.isLight, true, `Expected light body background on dark device without JS, got ${result.bg}`);
			assert.equal(result.toggleHidden, true, "Theme toggle must be hidden when JS is disabled");
		});
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "", features: [] });
	}
});

test("M1: on a 375 px phone every place row with a polling-card figure shows it under the place name", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(375, 900);
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const phoneSecondary = await browser.eval(`(() => {
		const rows = [...document.querySelectorAll('tr[data-row-kind="yardstick"], tr[data-row-kind="place"]')];
		return rows.map((tr) => {
			const el = tr.querySelector("[data-phone-secondary]");
			const visible = Boolean(el) && getComputedStyle(el).display !== "none";
			return {
				label: tr.querySelector("th.cell-place")?.textContent?.trim() ?? "",
				visible,
				text: el?.textContent?.trim() ?? "",
			};
		});
	})()`);
	assert.equal(phoneSecondary.length, 4, "Expected yardstick + 3 place rows");
	for (const item of phoneSecondary) {
		assert.equal(item.visible, true, `Row "${item.label}" must display polling-card figure on phone`);
		assert.match(item.text, /Wahlschein/i, `Row "${item.label}" polling-card line must include its label`);
		assert.match(item.text, /%/, `Row "${item.label}" polling-card line must include its percentage`);
	}
});
