// Failing-first regression tests reproducing every code finding of
// .workpack/wa-ux-places/review_1.md (H1, M1, M2, L1, L2, L3).

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";

const ARS = "039990001001";
const LONG_PARTY_FWG = "Freie Wählergemeinschaft";

let tmpBase;
let browser;
let fixtureServer;

before(async () => {
	const chromeBin = findHeadlessChrome();
	assert.ok(chromeBin, "Expected headless Chromium binary for review_1 tests");
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	tmpBase = await mkdtemp(path.join(astroCache, "test-places-r1-"));
	fixtureServer = await startStaticServer(ensureFixtureDist());
	browser = await launchCdpBrowser(chromeBin);
});

after(async () => {
	await browser?.close();
	await fixtureServer?.close();
	if (tmpBase) await rm(tmpBase, { recursive: true, force: true });
});

test("H1: printed places list visibly states which party it shows and names the <ol> accessibly", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${fixtureServer.origin}/orte/`);
	await browser.goto(`${fixtureServer.origin}/wahl/bundestagswahl-2025/`);

	// Pick the second party in PlacesByParty (distinct from the leading party named first in the sentence).
	const picked = await browser.eval(`(() => {
		const pbp = document.querySelector("[data-places-by-party]");
		const secondOpt = pbp.querySelectorAll(".pbp-opt")[1];
		const partyName = secondOpt.querySelector(".pbp-pill-name").textContent.trim();
		secondOpt.click();
		return { partyName };
	})()`);
	assert.ok(picked.partyName.length > 0);

	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	try {
		const printInfo = await browser.eval(`(() => {
			const pbp = document.querySelector("[data-places-by-party]");
			const visiblePanels = [...pbp.querySelectorAll("[data-pbp-panel]")].filter(
				(el) => getComputedStyle(el).display !== "none",
			);
			const panel = visiblePanels[0];
			const list = panel?.querySelector("[data-pbp-list]");
			const labelledBy = list?.getAttribute("aria-labelledby") ?? "";
			const headingEl = labelledBy ? document.getElementById(labelledBy) : null;
			const headingVisibleInPrint = headingEl
				? getComputedStyle(headingEl).display !== "none" && headingEl.getBoundingClientRect().height > 1
				: false;
			return {
				panelText: panel?.innerText ?? "",
				labelledBy,
				headingText: headingEl?.textContent?.trim() ?? "",
				headingVisibleInPrint,
			};
		})()`);

		assert.ok(
			printInfo.labelledBy.length > 0 && printInfo.headingText.includes(picked.partyName),
			`[data-pbp-list] must have an accessible name via aria-labelledby naming "${picked.partyName}", got labelledBy="${printInfo.labelledBy}", heading="${printInfo.headingText}"`,
		);
		assert.equal(printInfo.headingVisibleInPrint, true, "Party heading inside active panel must be visible in print");
		assert.ok(
			printInfo.panelText.includes(picked.partyName),
			`Printed panel innerText must name chosen party "${picked.partyName}", got: ${printInfo.panelText.slice(0, 200)}`,
		);

		// Also verify via real Page.printToPDF + pdftotext that the party heading appears on paper.
		const pdf = await browser.send("Page.printToPDF", { printBackground: true, preferCSSPageSize: false });
		const pdfPath = path.join(tmpBase, "h1-election.pdf");
		await writeFile(pdfPath, Buffer.from(pdf.data, "base64"));
		const pdfText = execFileSync("pdftotext", [pdfPath, "-"], { encoding: "utf8" });
		const placesIdx = pdfText.indexOf("So haben die Orte gewählt");
		assert.ok(placesIdx >= 0, "PDF must contain the places heading");
		const placesSectionText = pdfText.slice(placesIdx);
		// Must appear after the finding sentence (i.e. as the printed panel heading right above Ganz Erlenhagen).
		const muniIdx = placesSectionText.indexOf("Ganz Erlenhagen");
		assert.ok(muniIdx > 0, "PDF places section must contain Ganz Erlenhagen");
		const beforeMuni = placesSectionText.slice(0, muniIdx);
		assert.ok(
			beforeMuni.includes(picked.partyName),
			`Printed PDF must name chosen party "${picked.partyName}" before "Ganz Erlenhagen", got:\n${beforeMuni}`,
		);
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "" });
	}
});

test("M1: at 390 px and 200% text with all folds open (including PlacesTable with Freie Wählergemeinschaft), zero horizontal overflow", async () => {
	const dir = await mkdtemp(path.join(tmpBase, "m1-"));
	const apiDir = path.join(dir, "api");
	const distDir = path.join(dir, "dist");
	await cp(fixtureApiDir, apiDir, { recursive: true });
	await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(dir, "instance.toml"));

	const base = path.join(apiDir, `v1/elections/${ARS}`);
	const btwPath = path.join(base, "elections/bundestagswahl-2025.json");
	const btw = JSON.parse(await readFile(btwPath, "utf8"));
	// Rename one unfolded party to "Freie Wählergemeinschaft" (Requirement 7 & review_1 M1).
	const targetOpt = btw.result[0].options[4];
	targetOpt.printed_name = LONG_PARTY_FWG;
	targetOpt.printed_short = LONG_PARTY_FWG;
	if (btw.ballot_box_result[0]?.options[4]) {
		btw.ballot_box_result[0].options[4].printed_name = LONG_PARTY_FWG;
		btw.ballot_box_result[0].options[4].printed_short = LONG_PARTY_FWG;
	}
	for (const pl of btw.places) {
		if (pl.contests[0]?.options[4]) {
			pl.contests[0].options[4].printed_name = LONG_PARTY_FWG;
			pl.contests[0].options[4].printed_short = LONG_PARTY_FWG;
		}
	}
	if (btw.places_findings?.[0]?.parties?.[4]) {
		btw.places_findings[0].parties[4].printed_name = LONG_PARTY_FWG;
		btw.places_findings[0].parties[4].printed_short = LONG_PARTY_FWG;
	}
	await writeFile(btwPath, JSON.stringify(btw), "utf8");

	const res = runWahlenBuild(apiDir, distDir);
	assert.equal(res.status, 0, `M1 build failed:\n${res.stdout}\n${res.stderr}`);

	const srv = await startStaticServer(distDir);
	try {
		for (const route of ["/wahl/bundestagswahl-2025/", "/en/election/bundestagswahl-2025/"]) {
			await browser.setViewport(390, 844);
			await browser.goto(`${srv.origin}${route}`);
			const check = await browser.eval(`(() => {
				document.documentElement.style.fontSize = "200%";
				for (const d of document.querySelectorAll("details")) d.open = true;
				const pbp = document.querySelector("[data-places-by-party]");
				const cardRect = pbp.getBoundingClientRect();
				const overflowingEls = [...pbp.querySelectorAll(".pbp-pill, .party-pill, .party-picker-legend, .pbp-row")]
					.filter((el) => el.getBoundingClientRect().right > cardRect.right + 1)
					.map((el) => ({ cls: el.className, text: el.textContent.trim().slice(0, 32), right: Math.round(el.getBoundingClientRect().right), cardRight: Math.round(cardRect.right) }));
				return {
					scrollW: document.documentElement.scrollWidth,
					clientW: document.documentElement.clientWidth,
					overflowingEls,
				};
			})()`);
			assert.ok(
				check.scrollW <= check.clientW,
				`${route} @ 390px 200% text with all folds open overflows: scrollWidth=${check.scrollW} > clientWidth=${check.clientW}; elements=${JSON.stringify(check.overflowingEls)}`,
			);
			assert.deepEqual(
				check.overflowingEls,
				[],
				`${route} @ 390px 200% text: elements leave the places card: ${JSON.stringify(check.overflowingEls)}`,
			);
		}
	} finally {
		await srv.close();
	}
});

test("M2: with 2 ballot_box places + 1 all place, the places card visibly names the ranking's counting basis (DE & EN)", async () => {
	const dir = await mkdtemp(path.join(tmpBase, "m2-"));
	const apiDir = path.join(dir, "api");
	const distDir = path.join(dir, "dist");
	await cp(fixtureApiDir, apiDir, { recursive: true });
	await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(dir, "instance.toml"));

	const base = path.join(apiDir, `v1/elections/${ARS}`);
	const btwPath = path.join(base, "elections/bundestagswahl-2025.json");
	const btw = JSON.parse(await readFile(btwPath, "utf8"));

	const mixedReason = {
		de: "Die Orte wurden auf unterschiedlichen Zählgrundlagen gezählt; sie können nicht alle nebeneinander verglichen werden.",
		en: "The places were counted on different counting bases and cannot all be compared side by side.",
	};
	// Place 0 & 1 stay ballot_box (comparable subset), Place 2 switches to all (in missing_places).
	const thirdPlace = btw.places[2];
	thirdPlace.basis = "all";
	for (const c of thirdPlace.contests) c.turnout.basis = "all";

	const pf = btw.places_findings[0];
	pf.basis = "unknown";
	pf.shared_basis = "mixed";
	pf.comparable = false;
	pf.comparison_reason = mixedReason;
	pf.places = [
		{ slug: btw.places[0].slug, name: btw.places[0].name, basis: "ballot_box", comparable: true, reason: null },
		{ slug: btw.places[1].slug, name: btw.places[1].name, basis: "ballot_box", comparable: true, reason: null },
		{ slug: thirdPlace.slug, name: thirdPlace.name, basis: "all", comparable: false, reason: mixedReason },
	];
	for (const sp of pf.parties) {
		sp.places = sp.places.filter((p) => p.slug !== thirdPlace.slug);
		sp.missing_places = [{ slug: thirdPlace.slug, name: thirdPlace.name, reason: mixedReason }];
	}
	await writeFile(btwPath, JSON.stringify(btw), "utf8");

	const res = runWahlenBuild(apiDir, distDir);
	assert.equal(res.status, 0, `M2 build failed:\n${res.stdout}\n${res.stderr}`);

	const srv = await startStaticServer(distDir);
	try {
		await browser.setViewport(1280, 900);
		for (const [route, expectedBasisRe] of [
			["/wahl/bundestagswahl-2025/", /Wahllokal/],
			["/en/election/bundestagswahl-2025/", /polling-station/i],
		]) {
			await browser.goto(`${srv.origin}${route}`);
			const state = await browser.eval(`(() => {
				const pbp = document.querySelector("[data-places-by-party]");
				const basisBox = pbp.querySelector("[data-counting-basis]");
				const rankingBasisNote = pbp.querySelector("[data-pbp-ranking-basis]");
				const panel0 = pbp.querySelector("[data-pbp-panel='0']");
				const rankedCount = panel0?.querySelectorAll("[data-pbp-place-row]").length ?? 0;
				const missingCount = panel0?.querySelectorAll("[data-pbp-missing-place]").length ?? 0;
				return {
					basisKind: basisBox?.getAttribute("data-counting-basis") ?? "",
					rankingBasisText: rankingBasisNote?.textContent?.trim() ?? "",
					rankedCount,
					missingCount,
				};
			})()`);
			assert.equal(state.basisKind, "mixed");
			assert.equal(state.rankedCount, 2, `${route}: two comparable ballot_box places must be ranked`);
			assert.equal(state.missingCount, 1, `${route}: one different-basis place must stand in missing_places`);
			assert.match(
				state.rankingBasisText,
				expectedBasisRe,
				`${route}: card must visibly state the ranking's own counting basis (${expectedBasisRe}), got "${state.rankingBasisText}"`,
			);
		}
	} finally {
		await srv.close();
	}
});

test("L1: switching election kind or contest on a place page preserves the chosen other place as well as the party", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${fixtureServer.origin}/orte/`);
	await browser.goto(`${fixtureServer.origin}/ort/oberdorf/#cdu-2025-seefeld`);

	// 1. Switch kind Bundestag -> Gemeinde (single-election kind) -> keeps seefeld and carries #cdu-seefeld back!
	const kindHref = await browser.eval(`(() => {
		const link = [...document.querySelectorAll("[data-place-kind-switch] a")].find(
			(a) => a.getAttribute("aria-current") !== "page",
		);
		return link ? link.href : "";
	})()`);
	assert.ok(kindHref.includes("#cdu-seefeld"), `Kind chip must carry both party and other place, got "${kindHref}"`);

	await browser.goto(kindHref);
	const afterKind = await browser.eval(`(() => {
		const backLink = [...document.querySelectorAll("[data-place-kind-switch] a")].find(
			(a) => a.getAttribute("aria-current") !== "page",
		);
		return {
			otherChecked: document.querySelector("[data-cmp-kind='other_place']")?.checked ?? false,
			selectedPlace: document.querySelector("[data-other-place-select]")?.value ?? "",
			backHref: backLink?.href ?? "",
		};
	})()`);
	assert.equal(afterKind.otherChecked, true, "Target kind must keep Anderer Ort checked");
	assert.equal(afterKind.selectedPlace, "seefeld", "Target kind must keep seefeld selected");
	assert.ok(
		afterKind.backHref.includes("#cdu-seefeld"),
		`Return kind chip must preserve #cdu-seefeld, got "${afterKind.backHref}"`,
	);

	// 2. Return to Bundestag via that kind chip -> restores BOTH seefeld AND cdu!
	await browser.goto(afterKind.backHref);
	const afterReturn = await browser.eval(`(() => ({
		otherChecked: document.querySelector("[data-cmp-kind='other_place']")?.checked ?? false,
		selectedPlace: document.querySelector("[data-other-place-select]")?.value ?? "",
		ypParty: document.querySelector(".yp-p:checked")?.dataset.ypPartyKey ?? "",
	}))()`);
	assert.equal(afterReturn.otherChecked, true, "Returning to multi-election kind must keep Anderer Ort checked");
	assert.equal(afterReturn.selectedPlace, "seefeld", "Returning must keep seefeld selected");
	assert.equal(afterReturn.ypParty, "cdu", "Returning must keep cdu highlighted");
});

test("L2: choosing a party in PlacesByParty keeps it on previous/next election links and contest switch links", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${fixtureServer.origin}/orte/`);
	await browser.goto(`${fixtureServer.origin}/wahl/bundestagswahl-2025/`);

	const links = await browser.eval(`(() => {
		const pbp = document.querySelector("[data-places-by-party]");
		const spdRadio = pbp.querySelector("[data-pbp-party-key='spd']");
		spdRadio.checked = true;
		spdRadio.dispatchEvent(new Event("change", { bubbles: true }));
		return {
			prevHash: document.querySelector("[data-election-prev]")?.hash ?? "",
			prevHref: document.querySelector("[data-election-prev]")?.href ?? "",
			contestHashes: [...document.querySelectorAll("[data-contest-switch] a:not([aria-current='page'])")].map(
				(a) => a.hash,
			),
		};
	})()`);
	assert.equal(links.prevHash, "#spd", "Previous election link must carry #spd");
	assert.ok(
		links.contestHashes.length > 0 && links.contestHashes.every((h) => h === "#spd"),
		`Contest switch links must carry #spd, got ${JSON.stringify(links.contestHashes)}`,
	);

	// Following prev link restores spd on the 2021 election page.
	await browser.goto(links.prevHref);
	const restored21 = await browser.eval(`(() => {
		const visible = [...document.querySelectorAll("[data-places-by-party] [data-pbp-panel]")].filter(
			(el) => getComputedStyle(el).display !== "none",
		);
		return visible[0]?.dataset.pbpPartyKey ?? "";
	})()`);
	assert.equal(restored21, "spd", "Navigating to previous election must restore chosen party spd");
});

test("L3: print media hides the Another-place <select> wrapper even when Anderer Ort is checked", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${fixtureServer.origin}/orte/`);
	await browser.goto(`${fixtureServer.origin}/ort/oberdorf/#cdu-2025-seefeld`);

	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	try {
		const wrapDisplay = await browser.eval(
			`getComputedStyle(document.querySelector("[data-other-place-wrap]")).display`,
		);
		assert.equal(wrapDisplay, "none", "Another-place <select> wrapper must be display:none in print media");
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "" });
	}
});

test("L5: PlacesByParty geometry holds across 320, 390, 768, and 1280 px in German and English", async () => {
	for (const route of ["/wahl/bundestagswahl-2025/", "/en/election/bundestagswahl-2025/"]) {
		for (const width of [320, 390, 768, 1280]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${fixtureServer.origin}${route}`);
			const geom = await browser.eval(`(() => {
				const pbp = document.querySelector("[data-places-by-party]");
				const card = pbp.getBoundingClientRect();
				const pills = [...pbp.querySelectorAll(".pbp-pill")];
				const activePanel = [...pbp.querySelectorAll("[data-pbp-panel]")].find(
					(el) => getComputedStyle(el).display !== "none",
				);
				const rows = [...activePanel.querySelectorAll(".pbp-row")];
				const placeLinks = [...activePanel.querySelectorAll("[data-pbp-place-row] a")];
				const visibleEls = [
					...pills,
					...activePanel.querySelectorAll(".pbp-row, .pbp-name, .pbp-bar, .pbp-share"),
				];
				const leavesCard = visibleEls.some(
					(el) => el.getBoundingClientRect().right > card.right + 1 || el.getBoundingClientRect().left < card.left - 1,
				);
				const rowColOverlap = rows.some((row) => {
					const name = row.querySelector(".pbp-name").getBoundingClientRect();
					const bar = row.querySelector(".pbp-bar").getBoundingClientRect();
					const share = row.querySelector(".pbp-share").getBoundingClientRect();
					const hit = (a, b) =>
						Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 &&
						Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1;
					return hit(name, bar) || hit(bar, share) || hit(name, share);
				});
				return {
					overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
					leavesCard,
					rowColOverlap,
					minPillH: Math.min(...pills.map((p) => Math.round(p.getBoundingClientRect().height))),
					minLinkH: Math.min(...placeLinks.map((a) => Math.round(a.getBoundingClientRect().height))),
				};
			})()`);
			assert.equal(geom.overflow, false, `${route} @ ${width}px must not scroll sideways`);
			assert.equal(geom.leavesCard, false, `${route} @ ${width}px: element leaves PlacesByParty card`);
			assert.equal(geom.rowColOverlap, false, `${route} @ ${width}px: name/bar/share overlap inside row`);
			assert.ok(geom.minPillH >= 44, `${route} @ ${width}px: pill height ${geom.minPillH} < 44 px`);
			assert.ok(geom.minLinkH >= 24, `${route} @ ${width}px: place link height ${geom.minLinkH} < 24 px`);
		}
	}
});
