// Browser tests for the unified PartyRows, larger-area references, CountingBasis,
// headline finding sentences, PlacesStripChart, 320 px longest-name full-text
// zero-overlap & >= 4 px bar-spacing geometry, integrated legend keys, and
// 390 px default-state page height limits (< 5600 Start with >= 88 px trend panels / < 4700 Election).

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

test("Req 2, 4, 5, 6 & M2: Invented 2-area (Nordland + Republik) & 0-area fixtures render without hardcoded names", async () => {
	await browser.setViewport(1280, 900);

	// 1. Election page with 2 invented larger areas + CDU/CSU alliance + vanished party + desktop sparkline.
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const deCheck = await browser.eval(`(() => {
		const text = document.querySelector("main").textContent;
		const partyRows = document.querySelector("[data-party-rows]");
		const strip = document.querySelector("[data-places-strip]");
		const basisTexts = [...document.querySelectorAll("[data-counting-basis]")].map((el) => el.textContent);
		const allianceNotes = [...document.querySelectorAll("[data-basis-alliance-note]")].map((el) => el.textContent);
		const refMarks = partyRows.querySelectorAll("[data-ref-mark]").length;
		const triangles = partyRows.querySelectorAll('[data-ref-shape="triangle"]').length;
		const diamonds = partyRows.querySelectorAll('[data-ref-shape="diamond"]').length;
		const stripRefMarks = strip.querySelectorAll("[data-strip-ref-mark]").length;
		const tableFold = strip.querySelector("[data-places-table-fold]");
		const refRowsInTable = [...tableFold.querySelectorAll("tr.is-reference th")].map((th) => th.textContent.trim());
		const vanishedText = partyRows.querySelector("[data-vanished-parties]")?.textContent ?? "";
		const sparkScaleEl = partyRows.querySelector("[data-spark-scale]");
		const sparkScaleVisible = Boolean(sparkScaleEl && getComputedStyle(sparkScaleEl).display !== "none");
		const sparkScaleText = sparkScaleEl?.textContent?.trim() ?? "";
		const sparkScaleMax = partyRows.dataset.sparkScaleMax ?? "";
		const sparkRefLegendEl = partyRows.querySelector("[data-legend-spark-ref]");
		const sparkRefLegendVisible = Boolean(sparkRefLegendEl && getComputedStyle(sparkRefLegendEl).display !== "none");
		const sparkRefLegendText = sparkRefLegendEl?.textContent?.trim() ?? "";
		return {
			hasNordland: text.includes("Nordland"),
			hasRepublik: text.includes("Republik"),
			basisCount: basisTexts.length,
			hasAllianceInBasis: allianceNotes.some((t) => t.includes("CDU/CSU")),
			stripBasisMentionsBothAreas: (basisTexts[0] ?? "").includes("Nordland") && (basisTexts[0] ?? "").includes("Republik"),
			refMarks,
			triangles,
			diamonds,
			stripRefMarks,
			refRowsInTable,
			vanishedText,
			partyListCount: document.querySelectorAll("[data-party-rows]").length,
			sparkScaleVisible,
			sparkScaleText,
			sparkScaleMax,
			sparkRefLegendVisible,
			sparkRefLegendText,
		};
	})()`);
	assert.equal(deCheck.hasNordland, true, "Invented state name Nordland must render from API");
	assert.equal(deCheck.hasRepublik, true, "Invented country name Republik must render from API");
	assert.equal(deCheck.hasAllianceInBasis, true, "CDU/CSU alliance explanation must appear in CountingBasis");
	assert.equal(deCheck.stripBasisMentionsBothAreas, true, "Ballot-box CountingBasis must name both larger areas");
	assert.ok(
		deCheck.triangles >= 5 && deCheck.diamonds >= 5,
		"Two reference areas use distinct triangle & diamond marks",
	);
	assert.ok(deCheck.stripRefMarks >= 10, "Place strip draws reference marks for both invented areas");
	assert.equal(deCheck.refRowsInTable.length, 2, "Folded places table includes one row per larger area");
	assert.match(deCheck.vanishedText, /PIRATEN/, "Vanished party sentence must appear below party rows");
	assert.equal(deCheck.partyListCount, 1, "Party list appears exactly once on election page");
	assert.equal(deCheck.sparkScaleVisible, true, "M2: desktop sparkline scale must be visible at 1280px");
	assert.ok(
		deCheck.sparkScaleMax && deCheck.sparkScaleText.includes(deCheck.sparkScaleMax),
		`M2: sparkline axis must print sparkline max "${deCheck.sparkScaleMax}", got "${deCheck.sparkScaleText}"`,
	);
	assert.equal(deCheck.sparkRefLegendVisible, true, "M2: dotted sparkline reference line must have a legend entry");
	assert.match(
		deCheck.sparkRefLegendText,
		/Republik[\s\S]*CDU\/CSU/,
		`M2: sparkline reference legend must name Republik and CDU/CSU, got "${deCheck.sparkRefLegendText}"`,
	);

	// 2. English election page translates Republik -> Republic from API.
	await browser.goto(`${server.origin}/en/election/bundestagswahl-2025/`);
	const enText = await browser.eval(`document.querySelector("main").textContent`);
	assert.ok(enText.includes("Nordland") && enText.includes("Republic"), "EN election page uses EN area names");

	// 3. Zero-reference-areas election shows references_reason cleanly with zero reference marks.
	await browser.goto(`${server.origin}/wahl/europawahl-2024/`);
	const zeroRef = await browser.eval(`(() => ({
		reason: document.querySelector("[data-references-reason]")?.textContent?.trim() ?? "",
		refMarks: document.querySelectorAll("[data-ref-mark]").length,
	}))()`);
	assert.match(zeroRef.reason, /kein übergeordnetes Vergleichsergebnis/);
	assert.equal(zeroRef.refMarks, 0);

	// 4. Place page shows BOTH municipality tick AND reference marks on the same bar, and opens with headline sentences.
	await browser.goto(`${server.origin}/ort/oberdorf/`);
	const placeCheck = await browser.eval(`(() => {
		const pr = document.querySelector("[data-party-rows]");
		const basis = document.querySelector("main [data-counting-basis]");
		const findings = document.querySelector("[data-place-findings]")?.textContent ?? "";
		return {
			partyListCount: document.querySelectorAll("[data-party-rows]").length,
			hasFindings: findings.length > 20,
			muniMarks: pr.querySelectorAll("[data-muni-mark]").length,
			refMarks: pr.querySelectorAll("[data-ref-mark]").length,
			hasBasisAbove: Boolean(basis && (basis.compareDocumentPosition(pr) & Node.DOCUMENT_POSITION_FOLLOWING)),
			hasAllPlacesLink: Boolean(document.querySelector('[data-place-all-places-link]')),
		};
	})()`);
	assert.equal(placeCheck.partyListCount, 1, "Party list appears exactly once on place page");
	assert.equal(placeCheck.hasFindings, true, "Place page opens with headline finding sentences");
	assert.ok(placeCheck.muniMarks >= 5, "Place page draws municipality tick on every row");
	assert.ok(placeCheck.refMarks >= 10, "Place page draws reference marks beside municipality tick");
	assert.equal(placeCheck.hasBasisAbove, true, "Counting basis stands above place PartyRows");
	assert.equal(placeCheck.hasAllPlacesLink, true, "Place page links to all places of the election");
});

test("Req 7, Review 2 L8 & Round 3 #7/#8: At 320 px, zero marks overlap ANY visible text, >= 4 px bar gaps, and integrated legend keys", async () => {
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
			const bars = [...block.querySelectorAll(".pr-bar-fill")];
			const allStartAtZero = bars.length > 0 && bars.every((r) => r.getAttribute("x") === "0");
			const overlaps = [];
			const tightGaps = [];

			for (const row of block.querySelectorAll(".pr-list > .pr-row")) {
				const texts = [...row.querySelectorAll(".pr-name, .pr-share, .pr-chg, .pr-votes, .pr-cmpl-item, .pr-sub-chg")]
					.filter(visible)
					.map((el) => ({ text: el.textContent.trim().slice(0, 28), r: el.getBoundingClientRect() }));
				const marks = [...row.querySelectorAll(".pr-ref-mark, .pr-muni-tick")]
					.filter(visible)
					.map((el) => ({ kind: el.className, r: el.getBoundingClientRect() }));
				for (const m of marks) {
					for (const l of texts) {
						if (hit(m.r, l.r)) overlaps.push({ scope: "row", kind: m.kind, label: l.text });
					}
				}
				const rail = row.querySelector(".pr-bar-rail")?.getBoundingClientRect();
				const meta = row.querySelector(".pr-meta")?.getBoundingClientRect();
				const pn = row.querySelector(".pr-pn")?.getBoundingClientRect();
				const track = row.querySelector(".pr-bar-track");
				if (rail && meta) {
					const belowGap = +(meta.top - rail.bottom).toFixed(1);
					if (belowGap < 3.9) tightGaps.push({ where: "below-bar", gap: belowGap });
				}
				if (rail && pn && track && !track.classList.contains("has-ref-headroom")) {
					const aboveGap = +(rail.top - pn.bottom).toFixed(1);
					if (aboveGap < 3.9) tightGaps.push({ where: "above-bar", gap: aboveGap });
				}
			}

			// L8: also check marks vs every visible text in PlacesStripChart when present.
			const strip = document.querySelector("[data-places-strip]");
			if (strip) {
				for (const stRow of strip.querySelectorAll(".st-row")) {
					const svg = [...stRow.querySelectorAll("svg.strip-svg")].find(visible);
					if (!svg) continue;
					const texts = [...stRow.querySelectorAll(".st-name, .st-ref-summary, .st-ends span, .st-pick-item")]
						.filter(visible)
						.map((el) => ({ text: el.textContent.trim().slice(0, 28), r: el.getBoundingClientRect() }));
					const marks = [...svg.querySelectorAll(".strip-ref-mark, .strip-muni-stroke, .strip-dot")]
						.filter(visible)
						.map((el) => ({ kind: el.getAttribute("class"), r: el.getBoundingClientRect() }));
					for (const m of marks) {
						for (const l of texts) {
							if (hit(m.r, l.r)) overlaps.push({ scope: "strip", kind: m.kind, label: l.text });
						}
					}
				}
			}

			// Round 3 #8: legend items integrate "gleich gezählt" with their sign (no floating phrase, no split icon).
			const floatingLegend = [];
			const splitLegendIcons = [];
			for (const key of document.querySelectorAll("[data-party-rows-legend], [data-strip-legend]")) {
				for (const item of [...key.querySelectorAll(".pr-key-item, .strip-legend-item")].filter(visible)) {
					const txt = item.textContent.trim();
					if (/^(?:gleich gezählt|counted the same way)$/i.test(txt)) floatingLegend.push(txt);
					const icon = item.firstElementChild;
					const label = item.lastElementChild;
					if (icon && label && icon !== label) {
						const ir = icon.getBoundingClientRect();
						const lr = label.getBoundingClientRect();
						if (ir.bottom <= lr.top || ir.top >= lr.bottom) {
							splitLegendIcons.push({ txt, iconTop: ir.top, labelTop: lr.top });
						}
					}
				}
			}

			const overflow = document.documentElement.scrollWidth > document.documentElement.clientWidth;
			const sparkScaleHidden = [...block.querySelectorAll("[data-spark-scale]")].every(
				(el) => getComputedStyle(el).display === "none",
			);
			const sparkLegendHidden = [...block.querySelectorAll("[data-legend-spark-ref]")].every(
				(el) => getComputedStyle(el).display === "none",
			);
			return {
				scaleMax,
				allStartAtZero,
				overlaps,
				tightGaps,
				floatingLegend,
				splitLegendIcons,
				overflow,
				sparkScaleHidden,
				sparkLegendHidden,
			};
		})()`);
		assert.ok([50, 75, 100].includes(geom.scaleMax), `${route}: bar scale max ${geom.scaleMax} must be 50, 75, or 100`);
		assert.equal(geom.allStartAtZero, true, `${route}: every bar must start at x=0`);
		assert.deepEqual(geom.overlaps, [], `${route} @ 320px: marks overlapped text: ${JSON.stringify(geom.overlaps)}`);
		assert.deepEqual(geom.tightGaps, [], `${route} @ 320px: bar-to-text gap < 4px: ${JSON.stringify(geom.tightGaps)}`);
		assert.deepEqual(
			geom.floatingLegend,
			[],
			`${route} @ 320px: floating legend phrase must be integrated with its sign`,
		);
		assert.deepEqual(
			geom.splitLegendIcons,
			[],
			`${route} @ 320px: legend sign split from its text: ${JSON.stringify(geom.splitLegendIcons)}`,
		);
		assert.equal(geom.overflow, false, `${route} @ 320px: zero horizontal overflow`);
		assert.equal(geom.sparkScaleHidden, true, `${route} @ 320px: sparkline scale must stay hidden on phones`);
		assert.equal(geom.sparkLegendHidden, true, `${route} @ 320px: sparkline legend must stay hidden on phones`);
	}

	// Review 3 H1: folded "Übrige" rows must share the exact bar and change track width & x-alignment
	// of the visible rows above them across 320..1280 px (including desktop with sparklines).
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
					mainBar: box(".pr-row:not([data-folded-row]) .pr-bar-rail"),
					foldedBar: box("[data-folded-row] .pr-bar-rail"),
					mainDiv: box(".pr-row:not([data-folded-row]) .pr-div-svg"),
					foldedDiv: box("[data-folded-row] .pr-div-svg"),
				};
			})()`);
			assert.ok(tracks?.mainBar && tracks?.foldedBar, `${route} @ ${width}px: expected main and folded bar rails`);
			assert.ok(
				Math.abs(tracks.mainBar.width - tracks.foldedBar.width) <= 1,
				`${route} @ ${width}px: folded bar width ${tracks.foldedBar.width}px != main ${tracks.mainBar.width}px`,
			);
			assert.ok(
				Math.abs(tracks.mainBar.left - tracks.foldedBar.left) <= 1,
				`${route} @ ${width}px: folded bar left ${tracks.foldedBar.left}px != main ${tracks.mainBar.left}px`,
			);
			if (tracks.mainDiv && tracks.foldedDiv) {
				assert.ok(
					Math.abs(tracks.mainDiv.width - tracks.foldedDiv.width) <= 1,
					`${route} @ ${width}px: folded change track width ${tracks.foldedDiv.width}px != main ${tracks.mainDiv.width}px`,
				);
				assert.ok(
					Math.abs(tracks.mainDiv.left - tracks.foldedDiv.left) <= 1,
					`${route} @ ${width}px: folded change track left ${tracks.foldedDiv.left}px != main ${tracks.mainDiv.left}px`,
				);
			}
		}
	}
});

test("Req 9 & Picture rules: 390 px default heights (< 4700 / < 5200), axe-core light/dark, and without-script completeness", async () => {
	await browser.setViewport(390, 844);

	await browser.goto(`${server.origin}/`);
	const startHeight = await browser.eval(`document.documentElement.scrollHeight`);
	// Raised from 5200 to 5600 to accommodate Decision 7's >= 88 px Start trend panels and L4 CountingBasis.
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
			rows: document.querySelectorAll("[data-party-rows] .pr-list > [data-party-row]").length,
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
