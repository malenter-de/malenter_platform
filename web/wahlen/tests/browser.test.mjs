// Live headless Chromium + axe-core verification for web/wahlen:
// - Zero horizontal overflow at 320 px, 375 px and 1280 px
// - Zero axe-core accessibility violations in light and dark themes
// - Full functionality without JavaScript (Übrige fold, kind filter, contest
//   switch, multi-district disclosure, phone single-party selector, hidden theme toggle)
// - Theme switch with JS, print media emulation, and forced-colors emulation.

import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { ensureFixtureDist } from "./helpers/build.mjs";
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
	// 1. Start page without JS: theme toggle hidden, Übrige unfolds via <details>.
	await browser.setViewport(375, 900);
	await browser.goto(`${server.origin}/?noscript=1`);
	const startState = await browser.eval(`(() => {
		const toggle = document.querySelector(".theme-toggle");
		const toggleHidden = !toggle || getComputedStyle(toggle).display === "none";
		const details = document.querySelector("[data-folded-options]");
		const initiallyClosed = details ? !details.open : false;
		if (details) details.querySelector("summary").click();
		const openedRows = details ? details.querySelectorAll("[data-folded-row]").length : 0;
		return { toggleHidden, initiallyClosed, isOpen: details?.open ?? false, openedRows };
	})()`);
	assert.equal(startState.toggleHidden, true, "Theme toggle must be hidden when JS is disabled");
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

	// Print media hides navigation, shows print-meta and all district rows.
	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	const printState = await browser.eval(`(() => ({
		navHidden: getComputedStyle(document.querySelector(".site-nav")).display === "none",
		printMetaVisible: getComputedStyle(document.querySelector("[data-print-meta]")).display !== "none",
		allDistrictsVisible: [...document.querySelectorAll("tr.is-district")].every(r => getComputedStyle(r).display === "table-row")
	}))()`);
	assert.deepEqual(printState, { navHidden: true, printMetaVisible: true, allDistrictsVisible: true });

	// Forced-colors emulation passes axe-core.
	await browser.send("Emulation.setEmulatedMedia", {
		media: "screen",
		features: [{ name: "forced-colors", value: "active" }],
	});
	await runAxe("/wahl/bundestagswahl-2025/ (forced-colors)");
	await browser.send("Emulation.setEmulatedMedia", { media: "", features: [] });
});
