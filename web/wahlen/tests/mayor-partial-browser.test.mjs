// Req 7 verification: mayoral election variants (single-candidate share_only,
// single-candidate districts, multi-candidate first ballot, run-off round 2)
// and L4 partial checks inspected in a real browser at 320, 390, and 1280 px.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";

const noComp = { with: null, points: null, previous_share_percent: null, votes: null, reason: null };

function candidateOption(name, votes, share) {
	return {
		printed_name: name,
		printed_short: name,
		kind: "candidate",
		party_key: null,
		votes,
		share_percent: share,
		comparison: noComp,
		folded: false,
	};
}

function makeTurnout(basis, entitled, voters, valid, invalid) {
	const pct = entitled && voters !== null ? Math.round((voters / entitled) * 1000) / 10 : null;
	return {
		basis,
		entitled,
		voters,
		turnout_percent: basis === "all" ? pct : null,
		turnout_of_100: basis === "all" && pct !== null ? Math.round(pct) : null,
		ballot_box_percent: basis === "ballot_box" ? pct : null,
		with_card: null,
		with_card_percent: null,
		valid,
		invalid,
	};
}

test("Req 7: mayor variants (single-candidate share, districts, run-off) and L4 partial checks at 320, 390, and 1280 px", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-req7-mayor-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	let server;
	let browser;
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

		const ars = "039990001001";
		const catPath = path.join(apiDir, `v1/elections/${ars}.json`);
		const cat = JSON.parse(await readFile(catPath, "utf8"));
		const templateDetail = JSON.parse(
			await readFile(path.join(apiDir, `v1/elections/${ars}/elections/europawahl-2024.json`), "utf8"),
		);

		const mayorShareRef = {
			slug: "buergermeisterwahl-2010",
			kind: "mayor",
			date: "2010-05-09",
			round: 1,
			title: { de: "Bürgermeisterwahl 2010", en: "Mayoral election 2010" },
			result_status: "final",
			coverage: "share_only",
		};
		const mayorSingleRef = {
			slug: "buergermeisterwahl-2016",
			kind: "mayor",
			date: "2016-05-29",
			round: 1,
			title: { de: "Bürgermeisterwahl 2016", en: "Mayoral election 2016" },
			result_status: "final",
			coverage: "districts",
		};
		const mayorRunoffRef = {
			slug: "buergermeisterwahl-2022-stichwahl",
			kind: "mayor",
			date: "2022-05-22",
			round: 2,
			title: { de: "Bürgermeisterwahl 2022 (Stichwahl)", en: "Mayoral election 2022 (run-off)" },
			result_status: "final",
			coverage: "districts",
		};

		// Place run-off as latest so Start page renders a round=2 mayor election with basis="unknown" too.
		cat.elections = [mayorRunoffRef, ...cat.elections, mayorSingleRef, mayorShareRef];
		await writeFile(catPath, JSON.stringify(cat, null, 2), "utf8");

		// 1. Single candidate share only (no votes, no turnout, no places)
		const shareDetail = {
			...structuredClone(templateDetail),
			election: mayorShareRef,
			previous: null,
			next: mayorSingleRef.slug,
			result: [
				{
					kind: "single",
					leads: true,
					question: null,
					votes_per_voter: 1,
					turnout: makeTurnout("unknown", null, null, null, null),
					options: [candidateOption("Bauer, Helga", null, 74.2)],
				},
			],
			ballot_box_result: [],
			places: [],
			units: [],
			seats: null,
			checks: [{ name: "options_mapped", passed: true, note: null }],
		};

		// 2. Single candidate with districts & places (1-column PlacesTable)
		const singleContest = (entitled, voters, valid, invalid, yesVotes, share) => ({
			kind: "single",
			leads: true,
			question: null,
			votes_per_voter: 1,
			turnout: makeTurnout("unknown", entitled, voters, valid, invalid),
			options: [candidateOption("Weber, Anna", yesVotes, share)],
		});
		const singleDetail = {
			...structuredClone(templateDetail),
			election: mayorSingleRef,
			previous: mayorShareRef.slug,
			next: mayorRunoffRef.slug,
			result: [singleContest(1000, 600, 590, 10, 472, 80.0)],
			ballot_box_result: [],
			places: [
				{
					slug: "oberdorf",
					name: "Oberdorf",
					basis: "unknown",
					unit_numbers: ["1"],
					contests: [singleContest(500, 310, 305, 5, 250, 82.0)],
				},
				{
					slug: "erlenhagen-mitte",
					name: "Erlenhagen-Mitte",
					basis: "unknown",
					unit_numbers: ["2"],
					contests: [singleContest(500, 290, 285, 5, 222, 77.9)],
				},
			],
			units: [
				{
					number: "1",
					printed_name: "Oberdorf",
					basis: "unknown",
					contests: [singleContest(500, 310, 305, 5, 250, 82.0)],
				},
				{
					number: "2",
					printed_name: "Erlenhagen-Mitte",
					basis: "unknown",
					contests: [singleContest(500, 290, 285, 5, 222, 77.9)],
				},
			],
			seats: null,
			checks: [
				{ name: "votes_equal_valid", passed: true, note: null },
				{
					name: "second_source",
					passed: true,
					status: "partial",
					note: "partial: invalid missing in second source",
					reason: {
						de: "Mit der Zweitquelle ohne ungültige Stimmen verglichen.",
						en: "Compared against the second source without invalid-vote counts.",
					},
				},
			],
		};

		// 3. Two-candidate run-off (round=2, basis="unknown", places)
		const runoffContest = (entitled, voters, valid, invalid, v1, v2) => ({
			kind: "single",
			leads: true,
			question: null,
			votes_per_voter: 1,
			turnout: makeTurnout("unknown", entitled, voters, valid, invalid),
			options: [
				candidateOption("Meyer, Jörg", v1, Math.round((v1 / valid) * 1000) / 10),
				candidateOption("Klein, Jonas", v2, Math.round((v2 / valid) * 1000) / 10),
			],
		});
		const runoffDetail = {
			...structuredClone(templateDetail),
			election: mayorRunoffRef,
			previous: mayorSingleRef.slug,
			next: null,
			result: [runoffContest(1000, 580, 570, 10, 342, 228)],
			ballot_box_result: [],
			places: [
				{
					slug: "oberdorf",
					name: "Oberdorf",
					basis: "unknown",
					unit_numbers: ["1"],
					contests: [runoffContest(500, 300, 295, 5, 180, 115)],
				},
				{
					slug: "erlenhagen-mitte",
					name: "Erlenhagen-Mitte",
					basis: "unknown",
					unit_numbers: ["2"],
					contests: [runoffContest(500, 280, 275, 5, 162, 113)],
				},
			],
			units: [
				{
					number: "1",
					printed_name: "Oberdorf",
					basis: "unknown",
					contests: [runoffContest(500, 300, 295, 5, 180, 115)],
				},
				{
					number: "2",
					printed_name: "Erlenhagen-Mitte",
					basis: "unknown",
					contests: [runoffContest(500, 280, 275, 5, 162, 113)],
				},
			],
			seats: null,
			checks: [{ name: "votes_equal_valid", passed: true, note: null }],
		};

		await writeFile(
			path.join(apiDir, `v1/elections/${ars}/elections/${mayorShareRef.slug}.json`),
			JSON.stringify(shareDetail, null, 2),
			"utf8",
		);
		await writeFile(
			path.join(apiDir, `v1/elections/${ars}/elections/${mayorSingleRef.slug}.json`),
			JSON.stringify(singleDetail, null, 2),
			"utf8",
		);
		await writeFile(
			path.join(apiDir, `v1/elections/${ars}/elections/${mayorRunoffRef.slug}.json`),
			JSON.stringify(runoffDetail, null, 2),
			"utf8",
		);

		const turnoutPath = path.join(apiDir, `v1/elections/${ars}/turnout.json`);
		const turnoutData = JSON.parse(await readFile(turnoutPath, "utf8"));

		// Mayor history (empty party series because candidates have party_key: null)
		const mayorHistory = {
			release: cat.release,
			area: cat.area,
			kind: "mayor",
			series: [],
			reference_series: [],
			turnout: {
				kind: "mayor",
				points: [
					{
						election: mayorSingleRef.slug,
						date: mayorSingleRef.date,
						turnout: makeTurnout("unknown", 1000, 600, 590, 10),
						turnout_of_100: null,
						joined: true,
						break_reason: null,
					},
					{
						election: mayorRunoffRef.slug,
						date: mayorRunoffRef.date,
						turnout: makeTurnout("unknown", 1000, 580, 570, 10),
						turnout_of_100: null,
						joined: true,
						break_reason: null,
					},
				],
			},
			seats: [],
			gaps: [],
			sources: templateDetail.sources,
			code_texts: turnoutData.code_texts,
		};
		await writeFile(
			path.join(apiDir, `v1/elections/${ars}/history/mayor.json`),
			JSON.stringify(mayorHistory, null, 2),
			"utf8",
		);

		// Add mayor unknown-basis points to turnout.json (M2 & L3: real API emits turnout_percent: null)
		turnoutData.series.push(mayorHistory.turnout);
		await writeFile(turnoutPath, JSON.stringify(turnoutData, null, 2), "utf8");

		// Add mayor kind to oberdorf place detail (empty party series, populated turnout)
		const oberdorfPath = path.join(apiDir, `v1/elections/${ars}/places/oberdorf.json`);
		const oberdorf = JSON.parse(await readFile(oberdorfPath, "utf8"));
		oberdorf.kinds.push({
			kind: "mayor",
			series: [],
			municipality_series: [],
			reference_series: [],
			turnout: {
				kind: "mayor",
				points: [
					{
						election: mayorSingleRef.slug,
						date: mayorSingleRef.date,
						turnout: makeTurnout("unknown", 500, 310, 305, 5),
						turnout_of_100: null,
						joined: true,
						break_reason: null,
					},
					{
						election: mayorRunoffRef.slug,
						date: mayorRunoffRef.date,
						turnout: makeTurnout("unknown", 500, 300, 295, 5),
						turnout_of_100: null,
						joined: true,
						break_reason: null,
					},
				],
			},
		});
		await writeFile(oberdorfPath, JSON.stringify(oberdorf, null, 2), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Req 7 mayor build failed:\n${res.stdout}\n${res.stderr}`);

		// HTML assertions on DE & EN pages
		const shareHtml = await readFile(path.join(outDir, `wahl/${mayorShareRef.slug}/index.html`), "utf8");
		assert.doesNotMatch(
			shareHtml,
			/data-turnout-strip/,
			"share_only with null turnout must not render empty turnout strip",
		);
		assert.match(shareHtml, /74,2\u00A0%/, "share_only single candidate share must be shown");
		assert.match(shareHtml, /nur Stimmenanteile/, "share_only method note must say shares only");

		const listHtml = await readFile(path.join(outDir, "wahlen/index.html"), "utf8");
		const mayorCard = listHtml.match(/data-kind-card="mayor"[\s\S]*?<\/section>/)?.[0] ?? "";
		assert.ok(mayorCard.length > 0, "wahlen/index.html must include a mayor kind card");
		const shareRow = mayorCard.match(/data-election-row="buergermeisterwahl-2010"[\s\S]*?<\/a>/)?.[0] ?? "";
		assert.ok(shareRow.length > 0, "mayor kind card must include buergermeisterwahl-2010 button");
		assert.doesNotMatch(shareRow, /\(–\)/, "share_only list button must not print (–)");
		assert.match(mayorCard, /Stichwahl/, "run-off must show Stichwahl label in mayor card");

		const homeHtml = await readFile(path.join(outDir, "index.html"), "utf8");
		assert.match(homeHtml, /Stichwahl/, "latest run-off must show Stichwahl badge on Start");
		assert.match(
			homeHtml,
			/data-home-turnout-omitted[\s\S]*Bürgermeisterwahl/,
			"basis=unknown latest election must appear in Start omitted-turnout note",
		);
		assert.doesNotMatch(
			homeHtml,
			/laut amtlicher Datei nicht ausgewiesen/,
			"M2: basis=unknown latest election must not claim source omits turnout",
		);
		const runoffHtml = await readFile(path.join(outDir, `wahl/${mayorRunoffRef.slug}/index.html`), "utf8");
		assert.match(runoffHtml, /580 Wählerinnen und Wähler/, "basis=unknown election page must report counted voters");

		const turnoutDeHtml = await readFile(path.join(outDir, "verlauf/wahlbeteiligung/index.html"), "utf8");
		assert.doesNotMatch(
			turnoutDeHtml,
			/weist die Quelle keine Wahlbeteiligung aus/,
			"M2 DE: turnout page must not falsely say source states no turnout for mayor",
		);
		assert.match(
			turnoutDeHtml,
			/die Quelle gibt nicht an, ob Briefwahl enthalten ist\): [^<]*Bürgermeisterwahl/,
			"M2 DE: must explain unstated postal basis",
		);

		const turnoutEnHtml = await readFile(path.join(outDir, "en/history/turnout/index.html"), "utf8");
		assert.doesNotMatch(
			turnoutEnHtml,
			/The source states no turnout figure/i,
			"M2 EN: turnout page must not falsely say source states no turnout for mayor",
		);
		assert.match(turnoutEnHtml, /does not state whether postal votes/i, "M2 EN: must explain unstated postal basis");

		const histHtml = await readFile(path.join(outDir, "verlauf/buergermeister/index.html"), "utf8");
		assert.doesNotMatch(histHtml, /gemischt \(Urne \/ gesamt\)/, "mayor history must not falsely say mixed basis");
		// review_1 H2: candidate-only history with 2 elections must display each election's candidate shares and links.
		assert.match(histHtml, /Weber, Anna/, "H2: mayor history must display 2016 candidate name");
		assert.match(histHtml, /80,0\u00A0%/, "H2: mayor history must display 2016 candidate share");
		assert.match(histHtml, /Meyer, Jörg/, "H2: mayor history must display 2022 candidate name");
		assert.match(histHtml, /60,0\u00A0%/, "H2: mayor history must display 2022 candidate share");
		assert.match(histHtml, /href="\/wahl\/buergermeisterwahl-2016\/"/, "H2: mayor history must link to 2016 election");
		assert.match(
			histHtml,
			/href="\/wahl\/buergermeisterwahl-2022-stichwahl\/"/,
			"H2: mayor history must link to 2022 election",
		);
		assert.doesNotMatch(histHtml, /keine Stimmenreihen/, "H2: mayor history with results must not claim empty series");

		const placeMayorHtml = await readFile(path.join(outDir, "ort/oberdorf/buergermeister/index.html"), "utf8");
		assert.doesNotMatch(
			placeMayorHtml,
			/gemischt \(Urne \/ gesamt\)/,
			"place mayor view must not falsely say mixed basis",
		);
		assert.doesNotMatch(
			placeMayorHtml,
			/data-csv-download/,
			"place mayor view with empty series must not offer empty CSV",
		);

		const singleHtml = await readFile(path.join(outDir, `wahl/${mayorSingleRef.slug}/index.html`), "utf8");
		assert.match(singleHtml, /data-checks-partial/, "partial check must render partial list");
		assert.match(singleHtml, /ohne ungültige Stimmen verglichen/, "partial check must show German reason");
		assert.match(singleHtml, /310/, "basis=unknown place row must show counted voters (310)");

		// Real headless browser inspection at 320, 390, and 1280 px
		server = await startStaticServer(outDir);
		browser = await launchCdpBrowser(findHeadlessChrome());

		const routes = [
			"/",
			`/wahl/${mayorShareRef.slug}/`,
			`/wahl/${mayorSingleRef.slug}/`,
			`/en/election/${mayorSingleRef.slug}/`,
			`/wahl/${mayorRunoffRef.slug}/`,
			`/en/election/${mayorRunoffRef.slug}/`,
			"/wahlen/buergermeister/",
			"/verlauf/buergermeister/",
			"/ort/oberdorf/buergermeister/",
			"/wahlbeteiligung/",
			"/en/turnout/",
		];

		for (const width of [320, 390, 1280]) {
			await browser.setViewport(width, 900);
			for (const route of routes) {
				await browser.goto(`${server.origin}${route}`);
				const metrics = await browser.eval(`(() => {
					const overflow = document.documentElement.scrollWidth > document.documentElement.clientWidth;
					return {
						overflow,
						scrollWidth: document.documentElement.scrollWidth,
						clientWidth: document.documentElement.clientWidth,
					};
				})()`);
				assert.equal(
					metrics.overflow,
					false,
					`${route} @ ${width}px overflowed (${metrics.scrollWidth} > ${metrics.clientWidth})`,
				);
			}
		}

		// Verify 1-candidate PlacesTable on phones (320 & 390 px): candidate column visible without visible picker
		for (const width of [320, 390]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${server.origin}/wahl/${mayorSingleRef.slug}/`);
			const singlePhone = await browser.eval(`(() => {
				const picker = document.querySelector("[data-party-picker]");
				const col0 = document.querySelector('td[data-party-col="0"]');
				return {
					hasPicker: Boolean(picker),
					col0Visible: Boolean(col0 && col0.getBoundingClientRect().width > 0),
					partialVisible: Boolean(document.querySelector("[data-checks-partial]")?.getBoundingClientRect().height > 0),
				};
			})()`);
			assert.equal(singlePhone.hasPicker, false, `1-candidate page @ ${width}px should omit redundant picker`);
			assert.equal(singlePhone.col0Visible, true, `1-candidate column @ ${width}px must remain visible`);
			assert.equal(singlePhone.partialVisible, true, `partial check list @ ${width}px must be visible`);

			// Verify 2-candidate run-off picker on phones (320 & 390 px): candidate legend + switching to 2nd candidate
			await browser.goto(`${server.origin}/wahl/${mayorRunoffRef.slug}/`);
			const runoffPhone = await browser.eval(`(() => {
				const legend = document.querySelector("[data-party-picker] legend")?.textContent?.trim() ?? "";
				const col0Before = document.querySelector('td[data-party-col="0"]').getBoundingClientRect().width > 0;
				const col1Before = document.querySelector('td[data-party-col="1"]').getBoundingClientRect().width > 0;
				document.getElementById("pp-1").click();
				const col1After = document.querySelector('td[data-party-col="1"]').getBoundingClientRect().width > 0;
				return { legend, col0Before, col1Before, col1After };
			})()`);
			assert.match(runoffPhone.legend, /Kandidatur/, `run-off picker @ ${width}px must use candidate legend`);
			assert.equal(runoffPhone.col0Before, true);
			assert.equal(runoffPhone.col1Before, false);
			assert.equal(runoffPhone.col1After, true);
		}
	} finally {
		if (browser) await browser.close();
		if (server) await server.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("review_1 H2: candidate-only kind with one election shows candidate shares, link, and single-election sentence", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-h2-single-mayor-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const ars = "039990001001";
		const catPath = path.join(apiDir, `v1/elections/${ars}.json`);
		const cat = JSON.parse(await readFile(catPath, "utf8"));
		const templateDetail = JSON.parse(
			await readFile(path.join(apiDir, `v1/elections/${ars}/elections/europawahl-2024.json`), "utf8"),
		);
		const mayorRef = {
			slug: "buergermeisterwahl-2022",
			kind: "mayor",
			date: "2022-05-08",
			round: 1,
			title: { de: "Bürgermeisterwahl 2022", en: "Mayoral election 2022" },
			result_status: "final",
			coverage: "districts",
		};
		cat.elections.push(mayorRef);
		await writeFile(catPath, JSON.stringify(cat, null, 2), "utf8");

		const detail = {
			...structuredClone(templateDetail),
			election: mayorRef,
			previous: null,
			next: null,
			result: [
				{
					kind: "single",
					leads: true,
					question: null,
					votes_per_voter: 1,
					turnout: makeTurnout("all", 1000, 600, 590, 10),
					options: [candidateOption("Godow", 354, 60.0), candidateOption("Rönck", 236, 40.0)],
				},
			],
			ballot_box_result: [],
			places: [],
			units: [],
			seats: null,
			checks: [{ name: "votes_equal_valid", passed: true, note: null }],
		};
		await writeFile(
			path.join(apiDir, `v1/elections/${ars}/elections/${mayorRef.slug}.json`),
			JSON.stringify(detail, null, 2),
			"utf8",
		);
		const turnoutData = JSON.parse(await readFile(path.join(apiDir, `v1/elections/${ars}/turnout.json`), "utf8"));
		const mayorHistory = {
			release: cat.release,
			area: cat.area,
			kind: "mayor",
			series: [],
			reference_series: [],
			turnout: {
				kind: "mayor",
				points: [
					{
						election: mayorRef.slug,
						date: mayorRef.date,
						turnout: makeTurnout("all", 1000, 600, 590, 10),
						turnout_of_100: 60,
						joined: false,
						break_reason: null,
					},
				],
			},
			seats: [],
			gaps: [],
			sources: templateDetail.sources,
			code_texts: turnoutData.code_texts,
		};
		await writeFile(
			path.join(apiDir, `v1/elections/${ars}/history/mayor.json`),
			JSON.stringify(mayorHistory, null, 2),
			"utf8",
		);

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Single-mayor build failed:\n${res.stdout}\n${res.stderr}`);

		const deHtml = await readFile(path.join(outDir, "verlauf/buergermeister/index.html"), "utf8");
		assert.match(deHtml, /Bisher gibt es Zahlen für eine Wahl\./, "H2 DE: single-election sentence required");
		assert.match(deHtml, /Godow/, "H2 DE: candidate name required");
		assert.match(deHtml, /60,0\u00A0%/, "H2 DE: candidate share required");
		assert.match(deHtml, /href="\/wahl\/buergermeisterwahl-2022\/"/, "H2 DE: election link required");
		assert.doesNotMatch(deHtml, /<svg class="yp-svg"/, "H2 DE: single election must draw no line chart");

		const enHtml = await readFile(path.join(outDir, "en/history/mayor/index.html"), "utf8");
		assert.match(enHtml, /So far there are figures for one election\./, "H2 EN: single-election sentence required");
		assert.match(enHtml, /60\.0\u00A0%/, "H2 EN: candidate share required");
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
