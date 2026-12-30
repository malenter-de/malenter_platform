// Browser tests for P2 PartyRows (radio comparison, pure CSS bars, single tick),
// larger-area references, CountingBasis, PlacesStripChart, 320 px zero-overlap
// geometry, folded rows sharing exact track alignment, and 390 px default heights.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, rm } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import {
	findHeadlessChrome,
	launchCdpBrowser,
	loadAxeCoreSource,
	startStaticServer,
	withoutScript,
} from "./helpers/chrome.mjs";
import { prepareInventedApi } from "./helpers/invented-ux-fixture.mjs";

let tmpBase;
let distDir;
let server;
let browser;
let axeSource;

before(async () => {
	const chromeBin = findHeadlessChrome();
	assert.ok(chromeBin, "Expected headless Chromium binary for ux-rows browser tests");

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	tmpBase = await mkdtemp(path.join(astroCache, "test-ux-rows-"));
	const apiDir = path.join(tmpBase, "api");
	distDir = path.join(tmpBase, "dist");
	await cp(fixtureApiDir, apiDir, { recursive: true });
	await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
	await prepareInventedApi(apiDir);

	const res = runWahlenBuild(apiDir, distDir);
	assert.equal(res.status, 0, `Invented-fixture build failed:\n${res.stdout}\n${res.stderr}`);

	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
	const loadedAxe = await loadAxeCoreSource();
	axeSource = loadedAxe?.source ?? "";
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
	if (tmpBase) await rm(tmpBase, { recursive: true, force: true });
});

async function runAxe() {
	await browser.eval(`if (!window.axe) { ${axeSource} }`);
	return browser.eval(`(async () => {
		const res = await window.axe.run(document, {
			runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
		});
		return res.violations.map((v) => ({ id: v.id, nodes: v.nodes.length }));
	})()`);
}

test("Invented 2-area (Nordland + Republik) & 0-area fixtures render radio comparisons cleanly without hardcoded names", async () => {
	await browser.setViewport(1280, 900);

	// 1. Election page with 2 invented larger areas + CDU/CSU alliance + vanished party
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const deCheck = await browser.eval(`(() => {
		const text = document.querySelector("main").textContent;
		const partyRows = document.querySelector("[data-party-rows]");
		const strip = document.querySelector("[data-places-strip]");
		const basisTexts = [...document.querySelectorAll("[data-counting-basis]")].map((el) => el.textContent);
		const allianceNotes = [...document.querySelectorAll("[data-basis-alliance-note]")].map((el) => el.textContent);
		const radioLabels = [...partyRows.querySelectorAll("[data-cmp-group] .pr-cmp-label")].map((el) => el.textContent.trim());
		const stripRefMarks = strip.querySelectorAll("[data-strip-ref-mark]").length;
		const tableFold = strip.querySelector("[data-places-table-fold]");
		const refRowsInTable = [...tableFold.querySelectorAll("tr.is-reference th")].map((th) => th.textContent.trim());
		const vanishedText = partyRows.querySelector("[data-vanished-parties]")?.textContent ?? "";
		return {
			hasNordland: text.includes("Nordland"),
			hasRepublik: text.includes("Republik"),
			hasAllianceNote: allianceNotes.some((t) => t.includes("CDU/CSU")),
			stripBasisMentionsBothAreas: (basisTexts[0] ?? "").includes("Nordland") && (basisTexts[0] ?? "").includes("Republik"),
			radioLabels,
			stripRefMarks,
			refRowsInTable,
			vanishedText,
			partyListCount: document.querySelectorAll("[data-party-rows]").length,
		};
	})()`);
	assert.equal(deCheck.hasNordland, true, "Invented state name Nordland must render from API");
	assert.equal(deCheck.hasRepublik, true, "Invented country name Republik must render from API");
	assert.equal(deCheck.hasAllianceNote, true, "CDU/CSU alliance explanation must appear");
	assert.equal(deCheck.stripBasisMentionsBothAreas, true, "Ballot-box CountingBasis must name both larger areas");
	assert.deepEqual(deCheck.radioLabels, ["Wahl 2021", "Nordland", "Republik"]);
	assert.ok(deCheck.stripRefMarks >= 10, "Place strip draws reference marks for both invented areas");
	assert.equal(deCheck.refRowsInTable.length, 2, "Folded places table includes one row per larger area");
	assert.match(deCheck.vanishedText, /PIRATEN/, "Vanished party sentence must appear below party rows");
	assert.equal(deCheck.partyListCount, 1, "Party list appears exactly once on election page");

	// 2. English election page translates Republik -> Republic from API.
	await browser.goto(`${server.origin}/en/election/bundestagswahl-2025/`);
	const enText = await browser.eval(`document.querySelector("main").textContent`);
	assert.ok(enText.includes("Nordland") && enText.includes("Republic"), "EN election page uses EN area names");

	// 3. Zero-reference-areas election shows references_reason cleanly.
	await browser.goto(`${server.origin}/wahl/europawahl-2024/`);
	const zeroRef = await browser.eval(`(() => ({
		reason: document.querySelector("[data-references-reason]")?.textContent?.trim() ?? "",
		cmpGroups: document.querySelectorAll("[data-cmp-group]").length,
	}))()`);
	assert.match(zeroRef.reason, /kein übergeordnetes Vergleichsergebnis/);
	assert.equal(zeroRef.cmpGroups, 0);

	// 4. Place page puts municipality FIRST in radio, opens with fact tiles, and links to all places.
	await browser.goto(`${server.origin}/ort/oberdorf/`);
	const placeCheck = await browser.eval(`(() => {
		const pr = document.querySelector("[data-party-rows]");
		const basis = document.querySelector("main [data-counting-basis]");
		const tiles = document.querySelectorAll("[data-fact-tile]").length;
		const radioLabels = [...pr.querySelectorAll("[data-cmp-group] .pr-cmp-label")].map((el) => el.textContent.trim());
		return {
			partyListCount: document.querySelectorAll("[data-party-rows]").length,
			tiles,
			radioLabels,
			hasBasisAbove: Boolean(basis && (basis.compareDocumentPosition(pr) & Node.DOCUMENT_POSITION_FOLLOWING)),
			hasAllPlacesLink: Boolean(document.querySelector("[data-place-all-places-link]")),
		};
	})()`);
	assert.equal(placeCheck.partyListCount, 1, "Party list appears exactly once on place page");
	assert.equal(placeCheck.tiles, 4, "Place page renders 4 fact tiles");
	assert.deepEqual(placeCheck.radioLabels, ["Erlenhagen", "Nordland", "Republik", "Wahl 2021"]);
	assert.equal(placeCheck.hasBasisAbove, true, "Counting basis stands above place PartyRows");
	assert.equal(placeCheck.hasAllPlacesLink, true, "Place page links to all places of the election");
});

test("At 320 px, zero ticks overlap any visible text, pure CSS bars start at 0, and folded rows share exact bar width & x-alignment", async () => {
	await browser.setViewport(320, 844);
	for (const route of ["/wahl/bundestagswahl-2025/", "/wahl/europawahl-2024/", "/ort/oberdorf/"]) {
		await browser.goto(`${server.origin}${route}`);
		const geom = await browser.eval(`(() => {
			const hit = (a, b) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
			const visible = (el) => {
				const st = getComputedStyle(el);
				if (st.display === "none" || st.visibility === "hidden") return false;
				const r = el.getBoundingClientRect();
				return r.width > 0 && r.height > 0;
			};
			const block = document.querySelector("[data-party-rows]");
			const scaleMax = Number(block.dataset.barScaleMax);
			const overlaps = [];
			const startsAtZero = [...block.querySelectorAll(".pr-list:not(.pr-list-folded) > .pr-row")].every((row) => {
				const bar = row.querySelector(".pr-bar")?.getBoundingClientRect();
				const fill = row.querySelector(".pr-fill")?.getBoundingClientRect();
				return bar && fill && Math.abs(fill.left - bar.left) <= 1;
			});
			for (const row of block.querySelectorAll(".pr-list:not(.pr-list-folded) > .pr-row")) {
				const texts = [...row.querySelectorAll(".pr-name, .pr-share, .pr-votes, .pr-cmp-main, .pr-cmp-sub")]
					.filter(visible)
					.map((el) => ({ text: el.textContent.trim().slice(0, 28), r: el.getBoundingClientRect() }));
				const marks = [...row.querySelectorAll(".pr-tick")].filter(visible).map((el) => el.getBoundingClientRect());
				for (const m of marks) {
					for (const l of texts) {
						if (hit(m, l.r)) overlaps.push(l.text);
					}
				}
			}
			const overflow = document.documentElement.scrollWidth > document.documentElement.clientWidth;
			return { scaleMax, startsAtZero, overlaps, overflow };
		})()`);
		assert.ok([50, 75, 100].includes(geom.scaleMax), `${route}: bar scale max ${geom.scaleMax} must be 50, 75, or 100`);
		assert.equal(geom.startsAtZero, true, `${route}: every CSS bar fill must start at left edge of .pr-bar`);
		assert.deepEqual(geom.overlaps, [], `${route} @ 320px: ticks overlapped text: ${JSON.stringify(geom.overlaps)}`);
		assert.equal(geom.overflow, false, `${route} @ 320px: zero horizontal overflow`);
	}

	// Folded smaller-party rows must share the exact bar track width & x-alignment of visible rows across 320..1280 px.
	for (const route of ["/wahl/bundestagswahl-2025/", "/ort/oberdorf/"]) {
		for (const width of [320, 390, 768, 1280]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${server.origin}${route}`);
			const tracks = await browser.eval(`(() => {
				const block = document.querySelector("[data-party-rows]");
				const fold = block.querySelector("[data-folded-options]");
				if (!fold) return null;
				fold.open = true;
				const box = (sel) => {
					const el = block.querySelector(sel);
					if (!el) return null;
					const r = el.getBoundingClientRect();
					return { left: +r.left.toFixed(1), width: +r.width.toFixed(1) };
				};
				return {
					mainBar: box(".pr-row:not([data-folded-row]) .pr-bar"),
					foldedBar: box("[data-folded-row] .pr-bar"),
				};
			})()`);
			assert.ok(tracks?.mainBar && tracks?.foldedBar, `${route} @ ${width}px: expected main and folded bars`);
			assert.ok(
				Math.abs(tracks.mainBar.width - tracks.foldedBar.width) <= 1,
				`${route} @ ${width}px: folded bar width ${tracks.foldedBar.width}px != main ${tracks.mainBar.width}px`,
			);
			assert.ok(
				Math.abs(tracks.mainBar.left - tracks.foldedBar.left) <= 1,
				`${route} @ ${width}px: folded bar left ${tracks.foldedBar.left}px != main ${tracks.mainBar.left}px`,
			);
		}
	}
});

test("390 px default heights (< 4700 / < 5600), axe-core light/dark, and without-script completeness", async () => {
	await browser.setViewport(390, 844);

	await browser.goto(`${server.origin}/`);
	const startHeight = await browser.eval(`document.documentElement.scrollHeight`);
	assert.ok(startHeight < 5600, `Start page height at 390px is ${startHeight} px (must be < 5600 px)`);

	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const electionHeight = await browser.eval(`document.documentElement.scrollHeight`);
	assert.ok(electionHeight < 4700, `Election page height at 390px is ${electionHeight} px (must be < 4700 px)`);

	for (const route of ["/", "/wahl/bundestagswahl-2025/", "/ort/oberdorf/"]) {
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
				assert.deepEqual(violations, [], `${route} (${theme} @ ${width}px) axe violations`);
			}
		}
	}

	await withoutScript(browser, async (page) => {
		await page.setViewport(390, 844);
		await page.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
		const noJs = await page.eval(`(() => ({
			rows: document.querySelectorAll("[data-party-rows] .pr-list:not(.pr-list-folded) > [data-party-row]").length,
			hasBasis: Boolean(document.querySelector("[data-counting-basis]")),
			hasFoldedTable: Boolean(document.querySelector("[data-places-table-fold] table")),
			selectHidden: getComputedStyle(document.querySelector("[data-places-strip] [data-chart-control]")).display === "none",
		}))()`);
		assert.ok(noJs.rows >= 5);
		assert.equal(noJs.hasBasis, true);
		assert.equal(noJs.hasFoldedTable, true);
		assert.equal(noJs.selectHidden, true);
	});
});
