// Built-site verification for wa-web-places Requirements 1–6:
// - /orte/ lists every place in API order with entitled count and districts
// - /ort/<slug>/ renders place header, switcher, kind switch, lines, paired
//   municipality comparisons, break reason, folded parties, election rows, and membership evidence
// - /verlauf/<kind>/ renders lines, full party/election table, gaps, and CSV
// - /wahlbeteiligung/ renders turnout chart, omitted-kind note, postal chart, table, and CSV
// - Start renders "Wie hat dein Ort gewählt?" and compact turnout with text values
// - One election links every place row to its /ort/<slug>/ page.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";

test("Req 1 & 2: /orte/ and /ort/<slug>/ render places in order, breaks, comparisons, elections, and evidence", async () => {
	const distDir = ensureFixtureDist();

	// 1. /orte/ preserves exact API order: Oberdorf, Seefeld, Erlenhagen-Mitte.
	const orteHtml = await readFile(path.join(distDir, "orte/index.html"), "utf8");
	const cardSlugs = [...orteHtml.matchAll(/data-place-card="([^"]+)"/g)].map((m) => m[1]);
	assert.deepEqual(cardSlugs, ["oberdorf", "seefeld", "erlenhagen-mitte"]);
	assert.match(orteHtml, /1\.000 Wahlberechtigte/);
	assert.match(orteHtml, /Wahlbezirk\u00A01/);
	assert.match(orteHtml, /Wahlbezirke\u00A03, 4/);

	const placesEnHtml = await readFile(path.join(distDir, "en/places/index.html"), "utf8");
	assert.match(placesEnHtml, /1,000 entitled voters/);

	// 2. /ort/oberdorf/ renders header meta, zero-JS place switcher, kind switch,
	//    lines, paired municipality comparisons, break reason, election rows, and membership evidence.
	const oberdorfHtml = await readFile(path.join(distDir, "ort/oberdorf/index.html"), "utf8");
	assert.match(oberdorfHtml, /data-place-switcher/);
	assert.match(oberdorfHtml, /href="\/ort\/seefeld\/"/);
	assert.match(oberdorfHtml, /href="\/ort\/erlenhagen-mitte\/"/);
	assert.match(oberdorfHtml, /data-place-kind-switch[\s\S]*href="\/ort\/oberdorf\/gemeinde\/"/);
	assert.match(oberdorfHtml, /1\.000 Wahlberechtigte \(2025\) · Wahlbezirk\u00A01/);
	assert.match(oberdorfHtml, /data-chart-breaks[\s\S]*Seefeld \(Wahlbezirk 2\) wurde vor 2021/);
	assert.match(oberdorfHtml, /data-place-compare[\s\S]*Oberdorf neben Erlenhagen/);
	assert.match(oberdorfHtml, /beides an der Urne gezählt/);
	assert.match(oberdorfHtml, /data-folded-series/);
	assert.match(oberdorfHtml, /data-postal-context[\s\S]*24,0/);

	const electionRows = [...oberdorfHtml.matchAll(/data-place-election-row="([^"]+)"/g)].map((m) => m[1]);
	assert.deepEqual(electionRows, [
		"bundestagswahl-2025",
		"gemeindewahl-2023",
		"bundestagswahl-2021",
		"bundestagswahl-2017",
	]);
	assert.match(oberdorfHtml, /data-place-membership[\s\S]*municipal street list 2021/);

	// Seefeld begins later (2021): 3 election rows, no 2017 row.
	const seefeldHtml = await readFile(path.join(distDir, "ort/seefeld/index.html"), "utf8");
	const seefeldRows = [...seefeldHtml.matchAll(/data-place-election-row="([^"]+)"/g)].map((m) => m[1]);
	assert.deepEqual(seefeldRows, ["bundestagswahl-2025", "gemeindewahl-2023", "bundestagswahl-2021"]);
});

test("Req 3 & 4: /verlauf/<kind>/ and /wahlbeteiligung/ render charts, complete tables, and valid CSV downloads", async () => {
	const distDir = ensureFixtureDist();

	// 3. /verlauf/bundestag/
	const histHtml = await readFile(path.join(distDir, "verlauf/bundestag/index.html"), "utf8");
	assert.match(histHtml, /data-history-chart[\s\S]*data-line-chart/);
	assert.match(histHtml, /data-history-table/);
	const partyRows = [...histHtml.matchAll(/data-history-party-row="([^"]+)"/g)].map((m) => m[1]);
	assert.ok(partyRows.length >= 13, `Expected >= 13 parties in federal history table, got ${partyRows.length}`);
	assert.ok(partyRows.includes("bsw") && partyRows.includes("piraten") && partyRows.includes("oedp"));
	const histCsvHref = histHtml.match(/href="(data:text\/csv;charset=utf-8,[^"]+)"/)?.[1];
	assert.ok(histCsvHref, "Missing CSV download on /verlauf/bundestag/");
	const histCsv = decodeURIComponent(histCsvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.match(histCsv, /Christlich Demokratische Union Deutschlands,cdu/);
	assert.match(histCsv, /Piratenpartei Deutschland,piraten/);

	// 4. /wahlbeteiligung/
	const turnoutHtml = await readFile(path.join(distDir, "wahlbeteiligung/index.html"), "utf8");
	assert.match(turnoutHtml, /data-turnout-chart[\s\S]*data-line-chart/);
	assert.match(turnoutHtml, /data-turnout-omitted[\s\S]*Europawahl/);
	assert.match(turnoutHtml, /data-postal-chart[\s\S]*data-line-chart/);
	assert.match(turnoutHtml, /data-turnout-table/);
	const turnoutRows = [...turnoutHtml.matchAll(/data-turnout-row="([^"]+)"/g)].map((m) => m[1]);
	assert.equal(turnoutRows.length, 5);
	const turnoutCsvHref = turnoutHtml.match(/href="(data:text\/csv;charset=utf-8,[^"]+)"/)?.[1];
	assert.ok(turnoutCsvHref, "Missing CSV download on /wahlbeteiligung/");
	const turnoutCsv = decodeURIComponent(turnoutCsvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.match(turnoutCsv, /Bundestagswahl 2025,2025-02-23/);
	assert.match(turnoutCsv, /Europawahl 2024,2024-06-09/);
});

test("Req 6: Start page shows 'Wie hat dein Ort gewählt?' + compact turnout, and One election links every place", async () => {
	const distDir = ensureFixtureDist();

	const homeDe = await readFile(path.join(distDir, "index.html"), "utf8");
	assert.match(homeDe, /Wie hat dein Ort gewählt\?/);
	assert.match(homeDe, /data-home-places[\s\S]*href="\/ort\/oberdorf\/"/);
	assert.match(homeDe, /data-home-places[\s\S]*href="\/ort\/seefeld\/"/);
	assert.match(homeDe, /data-home-places[\s\S]*href="\/ort\/erlenhagen-mitte\/"/);
	assert.match(homeDe, /data-home-turnout-card[\s\S]*data-line-chart/);
	assert.match(homeDe, /data-home-turnout-values[\s\S]*82,0/);
	assert.match(homeDe, /href="\/wahlbeteiligung\/"/);

	const homeEn = await readFile(path.join(distDir, "en/index.html"), "utf8");
	assert.match(homeEn, /How did your place vote\?/);
	assert.match(homeEn, /href="\/en\/place\/oberdorf\/"/);
	assert.match(homeEn, /href="\/en\/turnout\/"/);

	// One election links each place row to its /ort/<slug>/ page.
	const btw25De = await readFile(path.join(distDir, "wahl/bundestagswahl-2025/index.html"), "utf8");
	const placesSectionDe = btw25De.match(/data-places-section[\s\S]*?<\/section>/)?.[0] ?? "";
	assert.match(placesSectionDe, /href="\/ort\/oberdorf\/"/);
	assert.match(placesSectionDe, /href="\/ort\/seefeld\/"/);
	assert.match(placesSectionDe, /href="\/ort\/erlenhagen-mitte\/"/);

	const btw25En = await readFile(path.join(distDir, "en/election/bundestagswahl-2025/index.html"), "utf8");
	const placesSectionEn = btw25En.match(/data-places-section[\s\S]*?<\/section>/)?.[0] ?? "";
	assert.match(placesSectionEn, /href="\/en\/place\/oberdorf\/"/);
});

test("Decision 2: more than two sources fold into one closed <details> naming count and publishers; <= 2 stay open", async () => {
	const distDir = ensureFixtureDist();

	// Single election (2 sources) keeps its open source list with no <details> fold.
	const btw25 = await readFile(path.join(distDir, "wahl/bundestagswahl-2025/index.html"), "utf8");
	assert.doesNotMatch(btw25, /data-sources-fold/, "One election with <= 2 sources must stay open");

	// Place (5 sources), history (4 sources), turnout (6 sources) fold closed with count + publisher(s).
	const oberdorf = await readFile(path.join(distDir, "ort/oberdorf/index.html"), "utf8");
	assert.match(oberdorf, /<details[^>]*data-sources-fold[^>]*>/);
	assert.doesNotMatch(oberdorf, /<details[^>]*data-sources-fold[^>]*\bopen\b/, "Sources fold must start closed");
	assert.match(oberdorf, /5 amtliche Quellen \([\s\S]*Die Bundeswahlleiterin/);

	const turnoutEn = await readFile(path.join(distDir, "en/turnout/index.html"), "utf8");
	assert.match(turnoutEn, /<details[^>]*data-sources-fold[^>]*>/);
	assert.match(turnoutEn, /6 official sources \([\s\S]*Die Bundeswahlleiterin/);
});

test("Decision 3: consecutive identical membership runs render as one row naming first and last election", async () => {
	const distDir = ensureFixtureDist();
	const mitteDe = await readFile(path.join(distDir, "ort/erlenhagen-mitte/index.html"), "utf8");
	const membershipRows = [...mitteDe.matchAll(/data-membership-row="([^"]+)"/g)].map((m) => m[1]);
	assert.deepEqual(membershipRows, ["bundestagswahl-2021..bundestagswahl-2025", "bundestagswahl-2017"]);
	assert.match(mitteDe, /Bundestagswahl 2021[\s\S]*bis[\s\S]*Bundestagswahl 2025/);

	const mitteEn = await readFile(path.join(distDir, "en/place/erlenhagen-mitte/index.html"), "utf8");
	assert.match(mitteEn, /Federal election 2021[\s\S]*to[\s\S]*Federal election 2025/);
});

test("Decision 4: English-only membership evidence carries lang='en' on German pages", async () => {
	const distDir = ensureFixtureDist();
	const oberdorfDe = await readFile(path.join(distDir, "ort/oberdorf/index.html"), "utf8");
	const deCells = [...oberdorfDe.matchAll(/<td class="evidence-cell"([^>]*)>/g)];
	assert.ok(deCells.length > 0, "Expected evidence cells on DE place page");
	for (const match of deCells) {
		assert.match(match[1], /\blang="en"/, `DE evidence cell must carry lang="en": ${match[0]}`);
	}

	const oberdorfEn = await readFile(path.join(distDir, "en/place/oberdorf/index.html"), "utf8");
	const enCells = [...oberdorfEn.matchAll(/<td class="evidence-cell"([^>]*)>/g)];
	assert.ok(enCells.length > 0, "Expected evidence cells on EN place page");
	for (const match of enCells) {
		assert.doesNotMatch(match[1], /\blang=/, `EN evidence cell needs no redundant lang attribute: ${match[0]}`);
	}
});

test("F3: /ort/<key>/ includes comparison table and CSV with municipality shares and votes for every election", async () => {
	const distDir = ensureFixtureDist();
	const oberdorfDe = await readFile(path.join(distDir, "ort/oberdorf/index.html"), "utf8");

	const compareStart = oberdorfDe.indexOf("data-place-compare");
	const electionsStart = oberdorfDe.indexOf("data-place-elections");
	assert.ok(compareStart >= 0 && electionsStart > compareStart, "Expected comparison section before elections section");
	const compareBlock = oberdorfDe.slice(compareStart, electionsStart);
	assert.match(compareBlock, /data-compare-table/, "Comparison section must include an accessible data table");
	assert.match(
		compareBlock,
		/35,1\u00A0%[\s\S]*1\.002/,
		"Comparison table must show municipality 2017 share and votes",
	);
	assert.match(compareBlock, /26,0\u00A0%[\s\S]*637/, "Comparison table must show municipality 2021 share and votes");
	assert.match(compareBlock, /29,2\u00A0%[\s\S]*840/, "Comparison table must show municipality 2025 share and votes");

	const compareCsvHref =
		compareBlock.match(/data-compare-csv[^>]*href="(data:text\/csv;charset=utf-8,[^"]+)"/)?.[1] ??
		compareBlock.match(/href="(data:text\/csv;charset=utf-8,[^"]+)"[^>]*data-compare-csv/)?.[1];
	assert.ok(compareCsvHref, "Comparison section must include a CSV download");
	const csv = decodeURIComponent(compareCsvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.match(csv, /Erlenhagen,35\.1,1002,26,637,29\.2,840/);
});

test("R2-F1: first-vote and second-vote place pages show matching contest strongest three and label multi-vote rows", async () => {
	const distDir = ensureFixtureDist();
	const btw25 = JSON.parse(
		await readFile(path.join(fixtureApiDir, "v1/elections/039990001001/elections/bundestagswahl-2025.json"), "utf8"),
	);
	const oberdorfContests = btw25.places.find((p) => p.slug === "oberdorf").contests;
	const firstLeader = oberdorfContests.find((c) => c.kind === "first_vote").options[0];
	const secondLeader = oberdorfContests.find((c) => c.kind === "second_vote").options[0];
	assert.notEqual(firstLeader.votes, secondLeader.votes, "Fixture first/second vote leaders must differ");

	const cases = [
		{
			rel: "ort/oberdorf/erststimme/index.html",
			voteLabel: "Erststimme",
			otherLabel: "Zweitstimme",
			expectedVotes: String(firstLeader.votes),
		},
		{
			rel: "ort/oberdorf/index.html",
			voteLabel: "Zweitstimme",
			otherLabel: "Erststimme",
			expectedVotes: String(secondLeader.votes),
		},
		{
			rel: "en/place/oberdorf/first-vote/index.html",
			voteLabel: "First vote",
			otherLabel: "Second vote",
			expectedVotes: String(firstLeader.votes),
		},
		{
			rel: "en/place/oberdorf/index.html",
			voteLabel: "Second vote",
			otherLabel: "First vote",
			expectedVotes: String(secondLeader.votes),
		},
	];

	for (const c of cases) {
		const html = await readFile(path.join(distDir, c.rel), "utf8");
		const btwRow = html.match(/data-place-election-row="bundestagswahl-2025"[\s\S]*?<\/li>/)?.[0] ?? "";
		assert.ok(btwRow.length > 0, `${c.rel}: missing bundestagswahl-2025 row`);
		const topVotes = btwRow.match(/class="top-votes"[^>]*>\(([\d.,]+)\)/)?.[1]?.replace(/[.,]/g, "");
		assert.equal(topVotes, c.expectedVotes, `${c.rel}: expected leader votes ${c.expectedVotes}, got ${topVotes}`);
		assert.ok(btwRow.includes(c.voteLabel), `${c.rel}: two-vote election row must name "${c.voteLabel}"`);
		assert.ok(!btwRow.includes(c.otherLabel), `${c.rel}: row must not name "${c.otherLabel}"`);

		const gemRow = html.match(/data-place-election-row="gemeindewahl-2023"[\s\S]*?<\/li>/)?.[0] ?? "";
		assert.ok(gemRow.length > 0, `${c.rel}: missing single-vote gemeindewahl-2023 row`);
		assert.ok(!gemRow.includes(c.voteLabel), `${c.rel}: single-vote row must stay without "${c.voteLabel}"`);
	}
});

test("L4: break descriptions have no space before colon and singular counts use singular grammar", async () => {
	const distDir = ensureFixtureDist();
	for (const rel of ["ort/oberdorf/index.html", "en/place/oberdorf/index.html"]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const breakItems = [...html.matchAll(/<span class="break-text">([\s\S]*?)<\/span>/g)].map((m) =>
			m[1]
				.replace(/<[^>]+>/g, "")
				.replace(/\s+/g, " ")
				.trim(),
		);
		assert.ok(breakItems.length > 0, `${rel}: expected break descriptions`);
		for (const item of breakItems) {
			assert.doesNotMatch(item, /\s+:/, `${rel}: break text must not put a space before colon: "${item}"`);
		}
	}

	const gemeindeDe = await readFile(path.join(distDir, "verlauf/gemeinde/index.html"), "utf8");
	assert.doesNotMatch(gemeindeDe, /1 kleinere Parteien/, "DE must use singular '1 kleinere Partei'");
	assert.match(gemeindeDe, /Übrige \(1 kleinere Partei\) aufklappen/);

	const gemeindeEn = await readFile(path.join(distDir, "en/history/municipal-council/index.html"), "utf8");
	assert.doesNotMatch(gemeindeEn, /1 smaller parties/, "EN must use singular '1 smaller party'");
	assert.match(gemeindeEn, /Expand other \(1 smaller party\)/);
});

test("Places L1: shared comparison break panel names the breaking place unless every line stops", async () => {
	const distDir = ensureFixtureDist();
	for (const rel of ["ort/oberdorf/index.html", "en/place/oberdorf/index.html"]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const panel = html.match(/id="compare-breaks"[\s\S]*?<\/div>/)?.[0] ?? "";
		assert.ok(panel.length > 0, `${rel}: missing #compare-breaks panel`);
		const text = panel
			.replace(/<[^>]+>/g, " ")
			.replace(/\s+/g, " ")
			.trim();
		assert.match(
			text,
			/2017–2021 \(Oberdorf\):/,
			`${rel}: shared comparison break panel must name Oberdorf when municipality line does not break (got "${text}")`,
		);
	}

	// When both the place and municipality lines break for the same reason, omit individual line names.
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-l1-both-break-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const placePath = path.join(apiDir, "v1/elections/039990001001/places/oberdorf.json");
		const place = JSON.parse(await readFile(placePath, "utf8"));
		const fed = place.kinds.find((k) => k.kind === "federal");
		const placeBreak = fed.series
			.find((s) => s.contest === "second_vote")
			?.points.find((p) => !p.joined && p.break_reason);
		for (const ms of fed.municipality_series.filter((s) => s.contest === "second_vote")) {
			const pt21 = ms.points.find((p) => p.election === placeBreak.election);
			if (pt21) {
				pt21.joined = false;
				pt21.break_reason = structuredClone(placeBreak.break_reason);
			}
		}
		await writeFile(placePath, JSON.stringify(place), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Both-break build failed:\n${res.stderr}`);
		const html = await readFile(path.join(outDir, "ort/oberdorf/index.html"), "utf8");
		const panel = html.match(/id="compare-breaks"[\s\S]*?<\/div>/)?.[0] ?? "";
		const text = panel
			.replace(/<[^>]+>/g, " ")
			.replace(/\s+/g, " ")
			.trim();
		assert.match(text, /2017–2021:/, `Shared break on every line must print period with colon (got "${text}")`);
		assert.doesNotMatch(
			text,
			/\(Oberdorf/,
			`Shared break on every line must not list individual place names (got "${text}")`,
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
