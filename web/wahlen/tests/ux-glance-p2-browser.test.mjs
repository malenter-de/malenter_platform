// End-to-end acceptance and edge-case tests for wa-ux-glance (P2: result at a glance):
// - Req 1: Four fact tiles on Start, Election, Place (replacing finding paragraphs);
//   "82 von 100" / "82 in 100" and "Im Wahllokal gewählt" / "Voted at the polling station";
//   absent when no figure; with one election only 2 tiles remain; each finding once per page.
// - Req 2: Party rows with one chosen comparison in a native radio group ("Vergleichen mit" /
//   "Compare with"); municipality first on Place; 1 visible tick & 1 visible figure per row;
//   works without script via CSS :has(:checked); cross-basis comparison never offered.
// - Req 3: Pure HTML/CSS bars with clean rounded ends (no stretched SVG ovals) at 320, 390, 1280 px.
// - Req 4: Start page in concept order; "Wie hat dein Ort gewählt?" in first screen of 390 px phone;
//   turnout as one bar per kind ("82 von 100").
// - Req 5: Place page kind chips, kind-scoped sources only, few-votes note, "Ort wechseln",
//   and ballot-box figure pair explained on the place page.
// - Req 6: Single-line .yearnav (prev · current year · next · Alle seit ...) under title.
// - Req 7 & additions: printed-report provenance moved into source fold; no empty "In den Orten"
//   card; edge cases (no previous election, no reference, one party, two candidates) build soundly.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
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
import { visibleText } from "./helpers/council-dates-html.mjs";
import { ARS, prepareInventedApi } from "./helpers/invented-ux-fixture.mjs";

const chromeBin = findHeadlessChrome();
let tmpBase;
let distDir;
let server;
let browser;
let axeSource = "";

before(async () => {
	assert.ok(chromeBin, "Expected headless Chromium binary for ux-glance P2 tests");

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	tmpBase = await mkdtemp(path.join(astroCache, "test-ux-glance-p2-"));
	const apiDir = path.join(tmpBase, "api");
	distDir = path.join(tmpBase, "dist");
	await cp(fixtureApiDir, apiDir, { recursive: true });
	await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
	await prepareInventedApi(apiDir);

	const base = path.join(apiDir, `v1/elections/${ARS}`);
	const catPath = path.join(apiDir, `v1/elections/${ARS}.json`);
	const cat = JSON.parse(await readFile(catPath, "utf8"));
	const btw25Path = path.join(base, "elections/bundestagswahl-2025.json");
	const btw25 = JSON.parse(await readFile(btw25Path, "utf8"));

	// Mark Oberdorf as small-votes so the few-votes note renders on /ort/oberdorf/.
	const oberdorfRes = btw25.places.find((p) => p.slug === "oberdorf");
	assert.ok(oberdorfRes);
	oberdorfRes.contests[0].findings.one_vote_matters = true;
	// Add a cross-basis reference entry with null share_percent on bundestagswahl-2025 to verify it is NOT offered.
	btw25.references.push({
		area: { level: "state", key: "039990000000", name: { de: "Fremdbasis-Land", en: "Cross-basis State" } },
		source_id: btw25.sources[0].id,
		reason: { de: "Andere Zählgrundlage.", en: "Different counting basis." },
		result: [],
		ballot_box_result: [],
	});
	for (const opt of btw25.result[0].options) {
		opt.against = [
			...(opt.against ?? []),
			{
				area_key: "039990000000",
				name: opt.printed_short ?? opt.printed_name,
				share_percent: null,
				points: null,
				reason: { de: "Andere Zählgrundlage.", en: "Different counting basis." },
			},
		];
	}
	await writeFile(btw25Path, JSON.stringify(btw25), "utf8");

	// Enrich europawahl-2024 with a printed-report provenance note, a reading caveat, and zero places.
	const eu24Path = path.join(base, "elections/europawahl-2024.json");
	const eu24 = JSON.parse(await readFile(eu24Path, "utf8"));
	eu24.places = [];
	eu24.units = [];
	eu24.notes = [
		{
			kind: "provenance",
			de: "Aus dem Statistischen Bericht B VII 5/5 zur Europawahl 2024 liegen das Urnenergebnis (Tabelle 6) und Tabelle 7 vor; Ergebnisse nach Wahlbezirken sind nicht hinterlegt.",
			en: "Statistical report B VII 5/5 for the 2024 European election provides Table 6 and Table 7; per-district figures are not on file.",
		},
		{
			kind: "reading",
			de: "Bis 1996 hatte man eine Stimme, seit 2000 zwei. Verglichen wird mit der Zweitstimme.",
			en: "Until 1996 voters had one vote, since 2000 two. Comparisons are made against the second vote.",
		},
	];
	await writeFile(eu24Path, JSON.stringify(eu24), "utf8");

	// Add two edge-case elections:
	// 1. One-party election (no previous, no reference, 1 option)
	// 2. Two-candidate election (mayoral run-off, 2 options, no previous, no reference)
	const onePartyRef = {
		slug: "buergermeisterwahl-2018",
		kind: "mayor",
		date: "2018-05-06",
		round: 1,
		title: { de: "Bürgermeisterwahl 2018", en: "Mayoral election 2018" },
		result_status: "final",
		coverage: "municipality",
	};
	const twoCandRef = {
		slug: "buergermeisterwahl-2022",
		kind: "mayor",
		date: "2022-05-08",
		round: 2,
		title: { de: "Bürgermeisterwahl 2022 (Stichwahl)", en: "Mayoral election 2022 (Run-off)" },
		result_status: "final",
		coverage: "municipality",
	};
	cat.elections.push(twoCandRef, onePartyRef);
	await writeFile(catPath, JSON.stringify(cat), "utf8");

	const makeMayorDetail = (ref, prev, next, options, mostVotes) => ({
		release: btw25.release,
		area: btw25.area,
		election: ref,
		previous: prev,
		next,
		result: [
			{
				kind: "single",
				leads: true,
				question: null,
				votes_per_voter: 1,
				turnout: {
					basis: "all",
					entitled: 5000,
					voters: 2500,
					turnout_percent: 50.0,
					turnout_of_100: 50,
					ballot_box_percent: null,
					with_card: 400,
					with_card_percent: 8.0,
					invalid: 20,
					valid: 2480,
				},
				options,
				folded_rest: null,
				findings: {
					most_votes: mostVotes,
					compared_with: null,
					change_state: "not_compared",
					largest_gain: [],
					largest_loss: [],
					gone: [],
					against: [],
					one_vote_matters: false,
					turnout_of_100: 50,
					basis: "all",
					change_reason: { de: "Andere Kandidatinnen und Kandidaten.", en: "Different candidates." },
				},
			},
		],
		ballot_box_result: [],
		places: [],
		units: [],
		seats: null,
		references: [],
		references_reason: null,
		notes: [],
		checks: [],
		sources: btw25.sources,
	});

	await writeFile(
		path.join(base, `elections/${onePartyRef.slug}.json`),
		JSON.stringify(
			makeMayorDetail(
				onePartyRef,
				null,
				twoCandRef.slug,
				[
					{
						printed_name: "Anna Lindner",
						printed_short: "A. Lindner",
						kind: "candidate",
						party_key: null,
						votes: 2100,
						share_percent: 84.7,
						comparison: { with: null, points: null, previous_share_percent: null, votes: null, reason: null },
						against: [],
						folded: false,
					},
				],
				[
					{
						party_key: null,
						printed_name: "Anna Lindner",
						printed_short: "A. Lindner",
						votes: 2100,
						share_percent: 84.7,
					},
				],
			),
		),
		"utf8",
	);
	await writeFile(
		path.join(base, `elections/${twoCandRef.slug}.json`),
		JSON.stringify(
			makeMayorDetail(
				twoCandRef,
				onePartyRef.slug,
				null,
				[
					{
						printed_name: "Anna Lindner",
						printed_short: "A. Lindner",
						kind: "candidate",
						party_key: null,
						votes: 1380,
						share_percent: 55.6,
						comparison: { with: null, points: null, previous_share_percent: null, votes: null, reason: null },
						against: [],
						folded: false,
					},
					{
						printed_name: "Bernd Weber",
						printed_short: "B. Weber",
						kind: "candidate",
						party_key: null,
						votes: 1100,
						share_percent: 44.4,
						comparison: { with: null, points: null, previous_share_percent: null, votes: null, reason: null },
						against: [],
						folded: false,
					},
				],
				[
					{
						party_key: null,
						printed_name: "Anna Lindner",
						printed_short: "A. Lindner",
						votes: 1380,
						share_percent: 55.6,
					},
				],
			),
		),
		"utf8",
	);
	const euHist = JSON.parse(await readFile(path.join(base, "history/european.json"), "utf8"));
	await writeFile(path.join(base, "history/mayor.json"), JSON.stringify({ ...euHist, kind: "mayor" }), "utf8");

	const res = runWahlenBuild(apiDir, distDir);
	assert.equal(res.status, 0, `P2 test build failed:\n${res.stdout}\n${res.stderr}`);

	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
	const loaded = await loadAxeCoreSource();
	axeSource = loaded?.source ?? "";
});

after(async () => {
	await browser?.close();
	await server?.close();
	if (tmpBase) await rm(tmpBase, { recursive: true, force: true });
});

test("Req 1, 2, 3, 4: Start page order, phone first-screen place button, 4 tiles, 1 comparison per row, CSS bars, and 82 von 100 turnout bars", async () => {
	await browser.setViewport(390, 844);
	await browser.goto(`${server.origin}/`);

	const start = await browser.eval(`(() => {
		const rect = (sel) => document.querySelector(sel)?.getBoundingClientRect() ?? null;
		const tiles = [...document.querySelectorAll("[data-fact-tile]")].map((el) => ({
			kind: el.dataset.factTile,
			key: el.dataset.findingKey,
			text: el.textContent.replace(/\\s+/g, " ").trim(),
		}));
		const placeBtn = rect(".wa-place-pick-btn");
		const turnoutBarSvgs = document.querySelectorAll("[data-home-turnout-card] svg").length;
		const turnoutText = document.querySelector("[data-home-turnout-card]")?.textContent ?? "";
		const partyBarSvgs = document.querySelectorAll("[data-party-rows] .pr-bar svg").length;
		const fillRadii = [...document.querySelectorAll("[data-party-rows] .pr-fill")].map((el) => {
			const cs = getComputedStyle(el);
			return [cs.borderTopRightRadius, cs.borderBottomRightRadius];
		});
		const visibleCountsPerRow = [...document.querySelectorAll("[data-party-rows] .pr-list:not(.pr-list-folded) > .pr-row")].map((row) => ({
			ticks: [...row.querySelectorAll("[data-cmp-tick]")].filter((el) => getComputedStyle(el).display !== "none").length,
			cells: [...row.querySelectorAll("[data-cmp-cell]")].filter((el) => getComputedStyle(el).display !== "none").length,
		}));
		const radioLabels = [...document.querySelectorAll("[data-cmp-group] .pr-cmp-label")].map((el) => el.textContent.trim());
		const findingKeys = [...document.querySelectorAll("main [data-finding-key]")].map((el) => el.dataset.findingKey);
		return {
			tiles,
			placeBtnTop: placeBtn?.top ?? 9999,
			placeBtnBottom: placeBtn?.bottom ?? 9999,
			placeBtnHeight: placeBtn?.height ?? 0,
			nextTop: rect("[data-home-next-election]")?.top ?? 0,
			latestTop: rect("[data-latest-election]")?.top ?? 0,
			earlierTop: rect("[data-earlier-elections]")?.top ?? 0,
			turnoutTop: rect("[data-home-turnout-card]")?.top ?? 0,
			trendTop: rect("[data-home-trend-card]")?.top ?? 0,
			councilTop: rect("[data-home-council]")?.top ?? 0,
			turnoutBarSvgs,
			has82Of100: turnoutText.includes("82 von 100"),
			partyBarSvgs,
			fillRadii,
			visibleCountsPerRow,
			radioLabels,
			findingKeys,
		};
	})()`);

	// Concept order on Start
	assert.ok(start.nextTop < start.latestTop);
	assert.ok(start.latestTop < start.earlierTop);
	assert.ok(start.earlierTop < start.turnoutTop);
	assert.ok(start.turnoutTop < start.trendTop);
	assert.ok(start.trendTop < start.councilTop);

	// "Wie hat dein Ort gewählt?" in the first screen of a 390x844 phone
	assert.ok(
		start.placeBtnTop >= 0 && start.placeBtnBottom <= 844,
		`Place button out of first screen: bottom=${start.placeBtnBottom}`,
	);
	assert.ok(start.placeBtnHeight >= 44, `Place button height ${start.placeBtnHeight} < 44`);

	// Four tiles and no duplicate finding key
	assert.deepEqual(
		start.tiles.map((t) => t.kind),
		["most_votes", "turnout", "largest_gain", "largest_loss"],
	);
	assert.ok(start.tiles[1].text.includes("82 von 100"));
	assert.equal(
		new Set(start.findingKeys).size,
		start.findingKeys.length,
		`Duplicate finding keys: ${JSON.stringify(start.findingKeys)}`,
	);

	// Turnout card: pure CSS bars, "82 von 100", zero SVG sparklines
	assert.equal(start.turnoutBarSvgs, 0);
	assert.equal(start.has82Of100, true);

	// Party rows: pure CSS bars (no stretched SVGs), clean rounded right ends, 1 comparison per row
	assert.equal(start.partyBarSvgs, 0);
	for (const [tr, br] of start.fillRadii) {
		assert.equal(tr, "4px");
		assert.equal(br, "4px");
	}
	for (const row of start.visibleCountsPerRow) {
		assert.ok(row.ticks <= 1, `Row must show at most 1 tick, got ${row.ticks}`);
		assert.equal(row.cells, 1, `Row must show exactly 1 comparison cell, got ${row.cells}`);
	}

	// Cross-basis reference "Fremdbasis-Land" must NOT be offered in the radio group
	assert.equal(start.radioLabels.includes("Fremdbasis-Land"), false, "Cross-basis reference must not be offered");
	assert.equal(start.radioLabels[0], "Wahl 2021");
});

test("Req 2 (withoutScript): radio comparison default and switching work purely with CSS :has(:checked)", async () => {
	await withoutScript(browser, async (page) => {
		await page.setViewport(1280, 900);
		await page.goto(`${server.origin}/wahl/bundestagswahl-2025/`);

		const beforeSwitch = await page.eval(`(() => {
			const row0 = document.querySelector("[data-party-rows] .pr-row");
			const visibleCells = [...row0.querySelectorAll("[data-cmp-cell]")].filter((el) => getComputedStyle(el).display !== "none");
			const visibleCap = [...document.querySelectorAll("[data-party-rows-caption] [data-cmp-slot]")].filter((el) => getComputedStyle(el).display !== "none");
			return {
				cellCount: visibleCells.length,
				cellText: visibleCells[0]?.textContent?.replace(/\\s+/g, " ")?.trim() ?? "",
				capText: visibleCap[0]?.textContent?.trim() ?? "",
			};
		})()`);
		assert.equal(beforeSwitch.cellCount, 1);
		assert.match(beforeSwitch.cellText, /28,0\s*%/);
		assert.match(beforeSwitch.capText, /2021/);

		// Click the second radio label (first reference area) with JS disabled!
		const afterSwitch = await page.eval(`(() => {
			const secondLabel = document.querySelectorAll("[data-cmp-group] .pr-cmp-label")[1];
			secondLabel.click();
			const row0 = document.querySelector("[data-party-rows] .pr-row");
			const visibleCells = [...row0.querySelectorAll("[data-cmp-cell]")].filter((el) => getComputedStyle(el).display !== "none");
			const visibleTicks = [...row0.querySelectorAll("[data-cmp-tick]")].filter((el) => getComputedStyle(el).display !== "none");
			const visibleCap = [...document.querySelectorAll("[data-party-rows-caption] [data-cmp-slot]")].filter((el) => getComputedStyle(el).display !== "none");
			return {
				cellCount: visibleCells.length,
				tickCount: visibleTicks.length,
				capText: visibleCap[0]?.textContent?.trim() ?? "",
			};
		})()`);
		assert.equal(afterSwitch.cellCount, 1);
		assert.equal(afterSwitch.tickCount, 1);
		assert.match(afterSwitch.capText, /Nordland|Republik/);
	});
});

test("M2: PartyRows renders one visible comparison column header with unit and compared target for every radio mode (DE & EN)", async () => {
	await browser.setViewport(390, 844);
	for (const [route, unitPattern, byKind, expectOtherPlace] of [
		["/", /Prozentpunkten/, { previous: /seit 2021/, reference: /Unterschied zu / }, false],
		["/wahl/bundestagswahl-2025/", /Prozentpunkten/, { previous: /seit 2021/, reference: /Unterschied zu / }, false],
		[
			"/ort/oberdorf/",
			/Prozentpunkten/,
			{
				municipality: /Unterschied zu Erlenhagen/,
				reference: /Unterschied zu /,
				previous: /seit 2021/,
				other_place: /^Anteil im anderen Ort$/,
			},
			true,
		],
		[
			"/en/place/oberdorf/",
			/percentage points/,
			{
				municipality: /Difference from Erlenhagen/,
				reference: /Difference from /,
				previous: /since 2021/,
				other_place: /^Share in the other place$/,
			},
			true,
		],
	]) {
		await browser.goto(`${server.origin}${route}`);
		const modes = await browser.eval(
			`[...document.querySelectorAll("[data-cmp-group] [data-cmp-radio]")].map((r) => r.dataset.cmpKind)`,
		);
		assert.ok(modes.length >= 2, `${route}: expected >= 2 comparison radio modes`);
		if (expectOtherPlace) {
			assert.equal(modes.includes("other_place"), true, `${route}: expected other_place comparison mode`);
		}

		for (let idx = 0; idx < modes.length; idx += 1) {
			const headerState = await browser.eval(`(() => {
				const labels = document.querySelectorAll("[data-cmp-group] .pr-cmp-label");
				labels[${idx}].click();
				const visibleHeaders = [...document.querySelectorAll("[data-cmp-header] [data-cmp-col-label]")]
					.filter((el) => getComputedStyle(el).display !== "none")
					.map((el) => el.textContent.replace(/\\s+/g, " ").trim());
				return { visibleHeaders };
			})()`);

			assert.equal(
				headerState.visibleHeaders.length,
				1,
				`${route} mode ${idx}: expected exactly 1 visible [data-cmp-col-label], got ${JSON.stringify(headerState.visibleHeaders)}`,
			);
			const expected = byKind[modes[idx]];
			assert.ok(expected, `${route}: unexpected mode kind "${modes[idx]}"`);
			assert.match(
				headerState.visibleHeaders[0],
				expected,
				`${route} mode ${idx} (${modes[idx]}): header "${headerState.visibleHeaders[0]}" must match ${expected}`,
			);
			if (modes[idx] === "other_place") {
				assert.doesNotMatch(
					headerState.visibleHeaders[0],
					unitPattern,
					`${route} other_place mode shows shares side by side, not a computed difference`,
				);
			} else {
				assert.match(
					headerState.visibleHeaders[0],
					unitPattern,
					`${route} mode ${idx}: header "${headerState.visibleHeaders[0]}" must name the unit`,
				);
			}
		}
	}

	// Keyboard ArrowRight switches comparison radio and updates column header & all rows (L2).
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/ort/oberdorf/`);
	const beforeKb = await browser.eval(`(() => {
		document.querySelector("[data-cmp-group] [data-cmp-radio]")?.focus();
		return [...document.querySelectorAll("[data-cmp-header] [data-cmp-col-label]")].filter((el) => getComputedStyle(el).display !== "none")[0]?.textContent?.trim() ?? "";
	})()`);
	const arrowKey = { key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39, nativeVirtualKeyCode: 39 };
	await browser.send("Input.dispatchKeyEvent", { type: "rawKeyDown", ...arrowKey });
	await browser.send("Input.dispatchKeyEvent", { type: "keyUp", ...arrowKey });
	const afterKb = await browser.eval(`(() => {
		const checkedIdx = [...document.querySelectorAll("[data-cmp-group] [data-cmp-radio]")].findIndex((r) => r.checked);
		const label = [...document.querySelectorAll("[data-cmp-header] [data-cmp-col-label]")].filter((el) => getComputedStyle(el).display !== "none")[0]?.textContent?.trim() ?? "";
		const rows = [...document.querySelectorAll("[data-party-rows] .pr-row")].map((row) =>
			[...row.querySelectorAll("[data-cmp-cell]")].filter((el) => getComputedStyle(el).display !== "none").length,
		);
		return { checkedIdx, label, allOneCell: rows.length > 0 && rows.every((n) => n === 1) };
	})()`);
	assert.equal(afterKb.checkedIdx, 1, "ArrowRight must select the next comparison radio");
	assert.notEqual(afterKb.label, beforeKb, "ArrowRight must update the visible comparison column label");
	assert.equal(afterKb.allOneCell, true, "Every row must still show exactly 1 comparison cell after ArrowRight");
});

test("Req 5 & 7: Place page puts municipality FIRST, explains ballot-box figure pair, shows few-votes note, and scopes sources to active kind", async () => {
	await browser.setViewport(390, 844);
	await browser.goto(`${server.origin}/ort/oberdorf/`);

	const place = await browser.eval(`(() => {
		const radioLabels = [...document.querySelectorAll("[data-cmp-group] .pr-cmp-label")].map((el) => el.textContent.trim());
		const tiles = [...document.querySelectorAll("[data-fact-tile]")].map((el) => ({
			kind: el.dataset.factTile,
			text: el.textContent.replace(/\\s+/g, " ").trim(),
		}));
		const basisText = document.querySelector("[data-counting-basis]")?.textContent?.replace(/\\s+/g, " ")?.trim() ?? "";
		const smallVotes = document.querySelector("[data-place-small-votes]")?.textContent?.trim() ?? "";
		const switcher = document.querySelector("[data-place-switcher] summary")?.textContent?.trim() ?? "";
		const kindChips = [...document.querySelectorAll("[data-place-kind-switch] a")].map((a) => a.textContent.trim());
		const sourceLinks = [...document.querySelectorAll("[data-source-notice] a[href]")].map((a) => a.getAttribute("href"));
		const findingKeys = [...document.querySelectorAll("main [data-finding-key]")].map((el) => el.dataset.findingKey);
		return { radioLabels, tiles, basisText, smallVotes, switcher, kindChips, sourceLinks, findingKeys };
	})()`);

	// Municipality FIRST in Place comparison radio
	assert.equal(
		place.radioLabels[0],
		"Erlenhagen",
		`Place must put municipality first, got ${JSON.stringify(place.radioLabels)}`,
	);
	// Turnout tile uses "Im Wahllokal gewählt"
	const turnoutTile = place.tiles.find((t) => t.kind === "turnout");
	assert.ok(
		turnoutTile?.text.includes("Im Wahllokal gewählt"),
		`Expected ballot-box tile, got ${JSON.stringify(turnoutTile)}`,
	);
	// Exception figure pair (29,2 % / 31,0 % on fixture) explained on place page
	assert.ok(
		place.basisText.includes("29,2") && place.basisText.includes("31,0"),
		`Ballot-box figure pair missing from place CountingBasis: "${place.basisText}"`,
	);
	// Few-votes note
	assert.match(place.smallVotes, /In Oberdorf gab es .* gültige Stimmen/);
	// "Ort wechseln" & kind chips
	assert.equal(place.switcher, "Ort wechseln");
	assert.ok(place.kindChips.length >= 2);
	// Sources on federal place page must only contain federal URLs (never /ew24/, /gw23/, europa, or gemeindewahl)
	assert.ok(
		place.sourceLinks.some((u) => /\/btw\d+\//i.test(u ?? "")),
		`Expected federal /btw/ source URL on federal place page, got ${JSON.stringify(place.sourceLinks)}`,
	);
	assert.equal(
		place.sourceLinks.some((u) => /\/ew\d+\/|\/gw\d+\/|europa|gemeindewahl/i.test(u ?? "")),
		false,
		`Cross-kind source leaked: ${JSON.stringify(place.sourceLinks)}`,
	);
	// Zero duplicate finding keys
	assert.equal(new Set(place.findingKeys).size, place.findingKeys.length);
});

test("Req 6, provenance notes, no empty places card, and edge cases (no prev, no ref, 1 party, 2 candidates)", async () => {
	// 1. Single-line .yearnav on bundestagswahl-2025
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const nav = await browser.eval(`(() => {
		const el = document.querySelector("[data-election-nav]");
		const h1 = document.querySelector("main h1");
		const card = document.querySelector("[data-election-result-card]");
		return {
			text: el?.textContent?.replace(/\\s+/g, " ")?.trim() ?? "",
			afterTitle: Boolean(h1 && el && (h1.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING)),
			beforeCard: Boolean(el && card && (el.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING)),
		};
	})()`);
	assert.equal(nav.afterTitle, true);
	assert.equal(nav.beforeCard, true);
	assert.match(nav.text, /2021.*2025.*Alle seit 2017/);

	// 2. europawahl-2024: printed-report provenance note moved into source fold, reading caveat visible, NO empty "In den Orten" card!
	const euHtml = await readFile(path.join(distDir, "wahl/europawahl-2024/index.html"), "utf8");
	assert.doesNotMatch(euHtml, /data-places-section/, "Election without places must NOT render empty In den Orten card");
	assert.doesNotMatch(euHtml, /Hinweise zu diesem Ergebnis/, "No heavy notes box");
	assert.match(euHtml, /data-counting-basis/, "This election carries the notice about its counting basis");
	assert.doesNotMatch(euHtml, /data-election-note(?=[ >])/, "No second notice joins the one about the counting basis");
	const euProvenance = euHtml.match(/data-provenance-notes[\s\S]*?<\/div>/)?.[0] ?? "";
	assert.ok(euProvenance.includes("Bis 1996 hatte man eine Stimme"), "The folded caveat stays readable in full");
	assert.ok(euProvenance.includes("Tabelle 6"), "Printed-report provenance must sit inside source fold");
	const euFold = visibleText(euHtml.match(/data-method-note[\s\S]*?<\/section>/)?.[0] ?? "");
	assert.equal(euFold.match(/nach Wahlbezirken/g)?.length, 1, "The fold says once that there is no result by place");

	// 3. Edge cases: no previous/ref (btw-2017), 1 party (bm-2018), 2 candidates (bm-2022)
	for (const [route, expectedTiles, expectedRows] of [
		["/wahl/bundestagswahl-2017/", 2, 6],
		["/wahl/buergermeisterwahl-2018/", 2, 1],
		["/wahl/buergermeisterwahl-2022/", 2, 2],
	]) {
		await browser.setViewport(390, 844);
		await browser.goto(`${server.origin}${route}`);
		const state = await browser.eval(`(() => ({
			tiles: document.querySelectorAll("[data-fact-tile]").length,
			rows: document.querySelectorAll("[data-party-rows] .pr-list:not(.pr-list-folded) > .pr-row").length,
			cmpGroups: document.querySelectorAll("[data-cmp-group]").length,
			overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
		}))()`);
		assert.equal(state.tiles, expectedTiles, `${route}: expected ${expectedTiles} tiles, got ${state.tiles}`);
		assert.equal(state.rows, expectedRows, `${route}: expected ${expectedRows} visible rows, got ${state.rows}`);
		assert.equal(state.cmpGroups, 0, `${route}: no comparisons -> no radio group`);
		assert.equal(state.overflow, false, `${route}: zero overflow at 390 px`);

		if (axeSource) {
			await browser.eval(`if (!window.axe) { ${axeSource} }`);
			const violations = await browser.eval(`(async () => {
				const r = await window.axe.run(document, {
					runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
				});
				return r.violations.map((v) => ({ id: v.id, nodes: v.nodes.length }));
			})()`);
			assert.deepEqual(violations, [], `${route}: axe WCAG 2.2 AA violations`);
		}
	}
});
