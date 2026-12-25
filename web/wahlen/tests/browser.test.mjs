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
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, loadAxeCoreSource, startStaticServer } from "./helpers/chrome.mjs";

const PAGES_TO_AUDIT = [
	"/",
	"/en/",
	"/wahlen/",
	"/wahlen/bundestag/",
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

async function runAxe(label) {
	if (!axeSource) throw new Error("axe-core bundle not found");
	await browser.eval(`(() => { if (!window.axe) { ${axeSource} } })()`);
	const result = await browser.eval(`(async () => {
		const r = await window.axe.run(document, {
			runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"] }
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
		for (const width of [320, 375, 1280]) {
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

				if (width === 320 || width === 1280) {
					await runAxe(`${route} (${theme} @ ${width}px)`);
				}
			}
		}
	}
});

test("portal works completely without JavaScript: Übrige fold, kind filter, contest switch, districts, phone party picker", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	// Serve pages with every <script> tag stripped so zero page JavaScript executes.
	// 1. Start page without JS: stays light (matching web/haushalt), Übrige unfolds via <details>.
	await browser.setViewport(375, 900);
	await browser.goto(`${server.origin}/?noscript=1`);
	const startState = await browser.eval(`(() => {
		const themeAttr = document.documentElement.dataset.theme ?? null;
		const details = document.querySelector("[data-folded-options]");
		const initiallyClosed = details ? !details.open : false;
		if (details) details.querySelector("summary").click();
		const openedRows = details ? details.querySelectorAll("[data-folded-row]").length : 0;
		return { themeAttr, initiallyClosed, isOpen: details?.open ?? false, openedRows };
	})()`);
	assert.equal(startState.themeAttr, "light", 'Static <html> must carry data-theme="light" without JS');
	assert.equal(startState.initiallyClosed, true, "Übrige must start collapsed");
	assert.equal(startState.isOpen, true, "Übrige <details> must open on summary click without JS");
	assert.ok(startState.openedRows >= 4, `Expected folded rows inside Übrige, got ${startState.openedRows}`);

	// 2. All elections kind filter works via plain links without JS.
	await browser.goto(`${server.origin}/wahlen/?noscript=1`);
	const allCount = await browser.eval(`document.querySelectorAll("[data-election-row]").length`);
	assert.equal(allCount, 4);
	await browser.goto(`${server.origin}/wahlen/bundestag/?noscript=1`);
	const federalCount = await browser.eval(`document.querySelectorAll("[data-election-row]").length`);
	assert.equal(federalCount, 2);

	// 3. One election at 375 px without JS: phone party picker shows 1 party at a time and switches cleanly.
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/?noscript=1`);
	const phonePlaces = await browser.eval(`(() => {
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
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/erststimme/?noscript=1`);
	const firstVoteActive = await browser.eval(
		`document.querySelector('[data-contest-switch] a[aria-current="page"]')?.textContent?.trim()`,
	);
	assert.equal(firstVoteActive, "Erststimme");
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
	assert.deepEqual(printState, {
		navHidden: true,
		contestSwitchHidden: true,
		electionNavHidden: true,
		partyPickerHidden: true,
		districtToggleHidden: true,
		csvBarHidden: true,
		contestHeadingText: "Zweitstimme",
		printMetaVisible: true,
		allDistrictsVisible: true,
	});

	// Print media on /wahlen/ also hides the kind filter pills.
	await browser.goto(`${server.origin}/wahlen/`);
	const filterHiddenInPrint = await browser.eval(
		`getComputedStyle(document.querySelector("[data-kind-filter]")).display === "none"`,
	);
	assert.equal(filterHiddenInPrint, true, "Kind filter pills must be hidden in print");
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);

	// Forced-colors emulation passes axe-core.
	await browser.send("Emulation.setEmulatedMedia", {
		media: "screen",
		features: [{ name: "forced-colors", value: "active" }],
	});
	await runAxe("/wahl/bundestagswahl-2025/ (forced-colors)");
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
		await browser.goto(`${nineServer.origin}/wahl/bundestagswahl-2025/?noscript=1`);

		const state = await browser.eval(`(() => {
			const toggleLabel = document.querySelector("[data-district-toggle] label");
			const rows = [...document.querySelectorAll("tr.is-district")];
			const before = rows.map(r => getComputedStyle(r).display);
			toggleLabel.click();
			const after = rows.map(r => getComputedStyle(r).display);
			return { count: rows.length, before, after };
		})()`);
		assert.equal(state.count, 2, "Expected 2 child districts for 9th place");
		assert.deepEqual(state.before, ["none", "none"], "Child districts must start hidden");
		assert.deepEqual(state.after, ["table-row", "table-row"], "9th place child districts must open without JS");
	} finally {
		if (nineServer) await nineServer.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("L3: without script on a dark device, the portal stays light like the budget portal", async (t) => {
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
		await browser.goto(`${server.origin}/?noscript=1`);
		const result = await browser.eval(`(() => {
			const themeAttr = document.documentElement.dataset.theme ?? null;
			const bg = getComputedStyle(document.body).backgroundColor;
			const oklch = bg.match(/oklch\\(\\s*([0-9.]+)/);
			const rgb = bg.match(/rgba?\\(\\s*(\\d+)\\s*,\\s*(\\d+)\\s*,\\s*(\\d+)/);
			const isLight = oklch
				? Number(oklch[1]) > 0.9
				: rgb
					? Number(rgb[1]) > 200 && Number(rgb[2]) > 200 && Number(rgb[3]) > 200
					: false;
			return { themeAttr, bg, isLight };
		})()`);
		assert.equal(result.themeAttr, "light", 'Static <html> must carry data-theme="light"');
		assert.equal(result.isLight, true, `Expected light body background on dark device without JS, got ${result.bg}`);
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
