// End-to-end headless Chromium verification for PartyRows, PlacesByParty,
// History <-> Election bidirectional links, bundled script size (< 4 KB),
// no-JS operation, print state, and light/dark axe-core compliance.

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
	assert.ok(btwHtml.includes(chartScripts[0]), "Election page with places must load single bundled script");
	const euHtml = readFileSync(path.join(distDir, "wahl/europawahl-2024/index.html"), "utf8");
	assert.equal(euHtml.includes(chartScripts[0]), false, "Election page without places omits chart script");
});

test("Unified PartyRows (share + change in one card, no duplicate party list, and empty-comparison sentence)", async () => {
	await browser.setViewport(390, 844);
	for (const route of ["/", "/wahl/bundestagswahl-2025/"]) {
		await browser.goto(`${server.origin}${route}`);
		const barCheck = await browser.eval(`(() => {
			const block = document.querySelector("[data-party-rows]");
			const share = block.querySelector(".pr-share");
			const name = block.querySelector(".pr-name");
			const votes = block.querySelector(".pr-votes");
			const rows = [...block.querySelectorAll(".pr-list > [data-party-row]")];
			return {
				sharePx: Number.parseFloat(getComputedStyle(share).fontSize),
				namePx: Number.parseFloat(getComputedStyle(name).fontSize),
				votesPx: Number.parseFloat(getComputedStyle(votes).fontSize),
				unfoldedCount: rows.length,
				partyRowsCardCount: document.querySelectorAll("[data-party-rows]").length,
				duplicateChangesCount: document.querySelectorAll("[data-election-changes]").length,
				greyCompCount: document.querySelectorAll("[data-bar-comparison], [data-bar-comparison-reason]").length,
			};
		})()`);
		assert.ok(barCheck.sharePx > barCheck.namePx, `${route}: share (${barCheck.sharePx}) > name (${barCheck.namePx})`);
		assert.ok(
			barCheck.sharePx > barCheck.votesPx,
			`${route}: share (${barCheck.sharePx}) > votes (${barCheck.votesPx})`,
		);
		assert.equal(barCheck.partyRowsCardCount, 1, `${route}: party list appears once on the page`);
		assert.equal(barCheck.duplicateChangesCount, 0, `${route}: old separate gains/losses card is gone`);
		assert.equal(barCheck.greyCompCount, 0, `${route}: small grey comparison line must be gone`);
		assert.ok(barCheck.unfoldedCount >= 5, `${route}: expected unfolded party rows`);
	}

	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const prInfo = await browser.eval(`(() => {
		const resCard = document.querySelector(".results-card");
		const heading = resCard.querySelector("h2")?.textContent?.trim();
		const cmpText = resCard.querySelector("[data-cmp-single], [data-cmp-group]")?.textContent?.trim() ?? "";
		const bswRow = [...resCard.querySelectorAll(".pr-list > [data-party-row]")].find((r) =>
			r.querySelector(".pr-name")?.textContent?.trim() === "BSW",
		);
		const bswHasTick = Boolean(bswRow?.querySelector("[data-cmp-tick]"));
		const bswWord = bswRow?.querySelector(".pr-cmp-main")?.textContent?.trim();
		const foldedSummary = resCard.querySelector("[data-folded-options] summary")?.textContent?.trim() ?? "";
		const foldedRows = resCard.querySelectorAll("[data-folded-options] [data-folded-row]").length;
		return { heading, cmpText, bswHasTick, bswWord, foldedSummary, foldedRows };
	})()`);
	assert.match(prInfo.heading ?? "", /Ergebnis/);
	assert.match(prInfo.cmpText, /Wahl 2021/);
	assert.equal(prInfo.bswHasTick, false, "New party draws no comparison tick");
	assert.equal(prInfo.bswWord, "neu");
	assert.match(prInfo.foldedSummary, /6 kleinere Parteien.*7,4/);
	assert.equal(prInfo.foldedRows, 6, "Folded options keep their rows under kleinere Parteien");

	await browser.goto(`${server.origin}/wahl/bundestagswahl-2017/`);
	const emptyComp = await browser.eval(`(() => ({
		cmpCount: document.querySelector("[data-party-rows]")?.getAttribute("data-comparison-count"),
		reason: document.querySelector("[data-no-comparison-reason]")?.textContent?.trim() ?? "",
		tickCount: document.querySelectorAll("[data-cmp-tick]").length,
	}))()`);
	assert.equal(emptyComp.cmpCount, "0");
	assert.ok(emptyComp.reason.length > 10, "No-comparison election prints one official reason sentence");
	assert.equal(emptyComp.tickCount, 0, "No-comparison election renders no ticks");
});

test("PlacesByParty replaces dot strips with named ranked bars, folded PlacesTable, radio switching, and URL hash", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const initPbp = await browser.eval(`(() => {
		const pbp = document.querySelector("[data-places-by-party]");
		const fold = pbp.querySelector("[data-places-table-fold]");
		const table = fold?.querySelector("[data-places-table]");
		const radios = [...pbp.querySelectorAll("[data-pbp-radio]")];
		const pills = [...pbp.querySelectorAll(".pbp-pill")];
		const visiblePanels = [...pbp.querySelectorAll("[data-pbp-panel]")].filter(
			(el) => getComputedStyle(el).display !== "none",
		);
		const placeLinks = [...visiblePanels[0].querySelectorAll("[data-pbp-place-row] a")];
		return {
			oldStripCount: document.querySelectorAll("[data-places-strip]").length,
			tableInsideFold: Boolean(fold && table && !fold.open),
			radioCount: radios.length,
			minPillH: Math.min(...pills.map((p) => Math.round(p.getBoundingClientRect().height))),
			visiblePanelCount: visiblePanels.length,
			hasMuniRow: Boolean(visiblePanels[0].querySelector("[data-pbp-muni-row]")),
			placeCount: placeLinks.length,
			minLinkH: Math.min(...placeLinks.map((a) => Math.round(a.getBoundingClientRect().height))),
		};
	})()`);
	assert.equal(initPbp.oldStripCount, 0, "Dot strip chart must be deleted");
	assert.equal(initPbp.tableInsideFold, true, "PlacesTable must sit folded inside PlacesByParty card");
	assert.ok(initPbp.radioCount >= 5, "Party radio group offers every unfolded party");
	assert.ok(initPbp.minPillH >= 44, `Party pill height ${initPbp.minPillH} < 44 px`);
	assert.equal(initPbp.visiblePanelCount, 1, "Exactly one party panel is visible at a time");
	assert.equal(initPbp.hasMuniRow, true, "Municipality bar on same basis appears in panel");
	assert.equal(initPbp.placeCount, 3, "Every place appears by name as a link");
	assert.ok(initPbp.minLinkH >= 24, `Place link height ${initPbp.minLinkH} < 24 px`);

	// Clicking a party radio switches panel, updates URL hash, announces politely, never touches localStorage.
	const afterPick = await browser.eval(`(async () => {
		const pbp = document.querySelector("[data-places-by-party]");
		const secondOpt = pbp.querySelectorAll(".pbp-opt")[1];
		secondOpt.click();
		await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
		const visible = [...pbp.querySelectorAll("[data-pbp-panel]")].filter(
			(el) => getComputedStyle(el).display !== "none",
		);
		return {
			hash: location.hash,
			visibleKey: visible[0]?.dataset.pbpPartyKey ?? "",
			liveText: pbp.querySelector("[data-pbp-live]")?.textContent?.trim() ?? "",
			storageLen: localStorage.length,
		};
	})()`);
	assert.equal(afterPick.hash, `#${afterPick.visibleKey}`);
	assert.ok(afterPick.liveText.length > 0);
	assert.equal(afterPick.storageLen, 0, "Choosing a party must never write to localStorage");
});

test("History <-> Election bidirectional links select the matching year via hash and link back", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2021/`);
	const href21 = await browser.eval(
		`document.querySelector("[data-election-history-link]")?.getAttribute("href") ?? ""`,
	);
	assert.equal(href21, "/verlauf/bundestag/#alle-2021");

	await browser.goto(`${server.origin}/wahl/bundestagswahl-2021/erststimme/`);
	const href21First = await browser.eval(
		`document.querySelector("[data-election-history-link]")?.getAttribute("href") ?? ""`,
	);
	assert.equal(href21First, "/verlauf/bundestag/erststimme/#alle-2021");

	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const href25 = await browser.eval(
		`document.querySelector("[data-election-history-link]")?.getAttribute("href") ?? ""`,
	);
	assert.equal(href25, "/verlauf/bundestag/");

	await browser.goto(`${server.origin}/verlauf/bundestag/#alle-2021`);
	const hist21 = await browser.eval(`(() => {
		const root = document.querySelector("[data-years-picture]");
		const checkedYear = root?.querySelector('.yp-y:checked')?.getAttribute("data-yp-year-token");
		const visibleReading = [...(root?.querySelectorAll(".yp-ro") ?? [])].find(
			(el) => getComputedStyle(el).display !== "none",
		);
		const tableLinks = [...document.querySelectorAll("[data-trend-table-fold] thead th a")].map((a) =>
			a.getAttribute("href"),
		);
		return {
			checkedYear,
			readingYear: visibleReading?.getAttribute("data-yp-reading-year"),
			readingLink: visibleReading?.querySelector("a.yp-ro-more")?.getAttribute("href"),
			tableLinks,
		};
	})()`);
	assert.equal(hist21.checkedYear, "2021");
	assert.equal(hist21.readingYear, "2021");
	assert.equal(hist21.readingLink, "/wahl/bundestagswahl-2021/");
	assert.ok(hist21.tableLinks.includes("/wahl/bundestagswahl-2017/"));
	assert.ok(hist21.tableLinks.includes("/wahl/bundestagswahl-2021/"));
	assert.ok(hist21.tableLinks.includes("/wahl/bundestagswahl-2025/"));
});

test("axe-core WCAG 2.1 AA, zero overflow, no-JS radio switching, and print state across 320..1280 px in light and dark", async () => {
	const routes = [
		"/wahl/bundestagswahl-2025/",
		"/en/election/bundestagswahl-2025/",
		"/ort/oberdorf/",
		"/verlauf/bundestag/",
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

	// Without JS, radio switching in PlacesByParty works purely via CSS :has(:checked).
	await withoutScript(browser, async (page) => {
		await page.setViewport(390, 844);
		await page.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
		const switched = await page.eval(`(() => {
			const pbp = document.querySelector("[data-places-by-party]");
			const before = [...pbp.querySelectorAll("[data-pbp-panel]")].filter((el) => getComputedStyle(el).display !== "none");
			pbp.querySelectorAll(".pbp-opt")[2].click();
			const after = [...pbp.querySelectorAll("[data-pbp-panel]")].filter((el) => getComputedStyle(el).display !== "none");
			return {
				beforeKey: before[0]?.dataset.pbpPartyKey,
				afterCount: after.length,
				afterKey: after[0]?.dataset.pbpPartyKey,
				hasFoldTable: Boolean(pbp.querySelector("[data-places-table-fold] table")),
			};
		})()`);
		assert.equal(switched.afterCount, 1);
		assert.notEqual(switched.afterKey, switched.beforeKey);
		assert.equal(switched.hasFoldTable, true);
	});

	// Print hides party radio controls while visibly naming the active party above its ranked list in block flow.
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const pickedParty = await browser.eval(`(() => {
		const opt = document.querySelectorAll("[data-places-by-party] .pbp-opt")[1];
		opt.click();
		return opt.querySelector(".pbp-pill-name").textContent.trim();
	})()`);
	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	try {
		const printState = await browser.eval(`(() => {
			const pbp = document.querySelector("[data-places-by-party]");
			const visiblePanels = [...pbp.querySelectorAll("[data-pbp-panel]")].filter(
				(el) => getComputedStyle(el).display !== "none",
			);
			const list = visiblePanels[0].querySelector("[data-pbp-list]");
			const headingId = list.getAttribute("aria-labelledby") ?? "";
			const headingEl = headingId ? document.getElementById(headingId) : null;
			return {
				chipsDisplay: getComputedStyle(pbp.querySelector("[data-pbp-party-group]")).display,
				visiblePanelCount: visiblePanels.length,
				listDisplay: getComputedStyle(list).display,
				panelText: visiblePanels[0].innerText,
				headingText: headingEl?.textContent?.trim() ?? "",
				headingVisible: headingEl ? getComputedStyle(headingEl).display !== "none" : false,
			};
		})()`);
		assert.equal(printState.chipsDisplay, "none");
		assert.equal(printState.visiblePanelCount, 1);
		assert.equal(printState.listDisplay, "block");
		assert.equal(printState.headingVisible, true);
		assert.ok(printState.headingText.includes(pickedParty), `Printed heading must name "${pickedParty}"`);
		assert.ok(printState.panelText.includes(pickedParty), `Printed panel must name "${pickedParty}"`);
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "" });
	}
});
