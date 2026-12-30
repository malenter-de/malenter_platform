// Built-site edge-case verification for contract-valid answers not present in
// the default fixture (multi-question referendums, units without places,
// coverage="none", share-only null votes, without_postal summaries, seats CSV).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";

test("M1, M2 & M3: multi-question referendum, units without places, and coverage=none build truthfully", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-m1-m2-m3-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

		const catPath = path.join(apiDir, "v1/elections/039990001001.json");
		const cat = JSON.parse(await readFile(catPath, "utf8"));

		// M1: Mutate europawahl-2024 into a two-question referendum (proposal + counter-proposal).
		const euRef = cat.elections.find((e) => e.slug === "europawahl-2024");
		euRef.kind = "municipal_referendum";
		const euPath = path.join(apiDir, "v1/elections/039990001001/elections/europawahl-2024.json");
		const eu = JSON.parse(await readFile(euPath, "utf8"));
		eu.election = structuredClone(euRef);
		const qBase = structuredClone(eu.result[0]);
		const noComp = { with: null, points: null, previous_share_percent: null, votes: null, reason: null };
		eu.result = [
			{
				...structuredClone(qBase),
				kind: "question",
				leads: true,
				question: "Vorschlag A: Soll der Marktplatz autofrei werden?",
				options: [
					{
						printed_name: "Ja",
						printed_short: "Ja",
						kind: "answer",
						party_key: null,
						votes: 2111,
						share_percent: 58.6,
						comparison: noComp,
						folded: false,
					},
					{
						printed_name: "Nein",
						printed_short: "Nein",
						kind: "answer",
						party_key: null,
						votes: 1489,
						share_percent: 41.4,
						comparison: noComp,
						folded: false,
					},
				],
			},
			{
				...structuredClone(qBase),
				kind: "question",
				leads: false,
				question: "Gegenvorschlag B: Soll eine Einbahnstraße eingerichtet werden?",
				options: [
					{
						printed_name: "Ja",
						printed_short: "Ja",
						kind: "answer",
						party_key: null,
						votes: 1733,
						share_percent: 48.1,
						comparison: noComp,
						folded: false,
					},
					{
						printed_name: "Nein",
						printed_short: "Nein",
						kind: "answer",
						party_key: null,
						votes: 1867,
						share_percent: 51.9,
						comparison: noComp,
						folded: false,
					},
				],
			},
		];
		await writeFile(euPath, JSON.stringify(eu, null, 2), "utf8");

		// M2: bundestagswahl-2025 with places: [] while units remain populated (unresolved districts).
		const btwPath = path.join(apiDir, "v1/elections/039990001001/elections/bundestagswahl-2025.json");
		const btw = JSON.parse(await readFile(btwPath, "utf8"));
		btw.places = [];
		assert.ok(btw.units.length > 0, "Expected populated units for M2 probe");
		await writeFile(btwPath, JSON.stringify(btw, null, 2), "utf8");

		// M3: Add a coverage: "none" election with result: [] and seats: null.
		const noneRef = {
			slug: "buergermeisterwahl-2016",
			kind: "mayor",
			date: "2016-06-19",
			round: 2,
			title: { de: "Bürgermeisterwahl 2016", en: "Mayoral election 2016" },
			result_status: "unstated",
			coverage: "none",
		};
		cat.elections.push(noneRef);
		await writeFile(catPath, JSON.stringify(cat, null, 2), "utf8");
		const noneDetail = {
			...structuredClone(eu),
			election: noneRef,
			previous: null,
			next: null,
			result: [],
			ballot_box_result: [],
			places: [],
			units: [],
			seats: null,
			checks: [],
		};
		await writeFile(
			path.join(apiDir, "v1/elections/039990001001/elections/buergermeisterwahl-2016.json"),
			JSON.stringify(noneDetail, null, 2),
			"utf8",
		);
		const fedHist = JSON.parse(
			await readFile(path.join(apiDir, "v1/elections/039990001001/history/federal.json"), "utf8"),
		);
		const emptyHistory = (kind) => ({
			release: cat.release,
			area: cat.area,
			kind,
			series: [],
			reference_series: [],
			turnout: { kind, points: [] },
			seats: [],
			gaps: cat.gaps.filter((g) => g.kind === kind),
			sources: eu.sources,
			code_texts: fedHist.code_texts,
		});
		await writeFile(
			path.join(apiDir, "v1/elections/039990001001/history/mayor.json"),
			JSON.stringify(emptyHistory("mayor"), null, 2),
			"utf8",
		);

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `M1/M2/M3 build failed:\n${res.stdout}\n${res.stderr}`);

		// M1 assertions: switch has two distinct hrefs, both questions + vote counts exist,
		// and a referendum links to /abstimmungen/ instead of /verlauf/buergerentscheid/.
		const q1Html = await readFile(path.join(outDir, "wahl/europawahl-2024/index.html"), "utf8");
		assert.match(
			q1Html,
			/data-election-nav[\s\S]*href="\/abstimmungen\/"/,
			"Referendum election page must link to /abstimmungen/",
		);
		assert.doesNotMatch(q1Html, /href="\/verlauf\/buergerentscheid\//, "Referendum must not link to /verlauf/");
		const switchBlock = q1Html.match(/data-contest-switch[\s\S]*?<\/nav>/)?.[0] ?? "";
		const switchHrefs = [...switchBlock.matchAll(/href="([^"]+)"/g)].map((m) => m[1]);
		assert.equal(switchHrefs.length, 2, `Expected 2 contest-switch links, got ${switchHrefs.length}`);
		assert.notEqual(
			switchHrefs[0],
			switchHrefs[1],
			`Contest-switch links must have distinct hrefs, got ${JSON.stringify(switchHrefs)}`,
		);
		assert.match(q1Html, /Vorschlag A: Soll der Marktplatz autofrei werden\?/);
		assert.match(q1Html, /2\.111/);

		const q2Rel = `${switchHrefs[1].replace(/^\/+/, "")}index.html`;
		const q2Html = await readFile(path.join(outDir, q2Rel), "utf8");
		assert.match(q2Html, /Gegenvorschlag B: Soll eine Einbahnstraße eingerichtet werden\?/);
		assert.match(q2Html, /1\.733/);

		// M2 assertions: units without places must not claim district figures are absent and must say places are unassigned.
		const btwHtml = await readFile(path.join(outDir, "wahl/bundestagswahl-2025/index.html"), "utf8");
		assert.doesNotMatch(
			btwHtml,
			/keine Ergebnisse nach Orten oder Wahlbezirken/,
			"M2: must not say district figures are absent when units exist",
		);
		assert.doesNotMatch(
			btwHtml,
			/Ergebnisse nach Wahlbezirken oder Orten enthält diese Veröffentlichung nicht/,
			"M2: method note must not say district figures are absent when units exist",
		);
		assert.match(
			btwHtml,
			/Orten zuordnen|Zuordnung[\s\S]*Orten/,
			"M2: must state that polling districts cannot be assigned to places",
		);

		// M3 assertions: coverage="none" (no result, no seats) must not mention Sitzverteilung / seat distribution.
		const noneDeHtml = await readFile(path.join(outDir, "wahl/buergermeisterwahl-2016/index.html"), "utf8");
		assert.doesNotMatch(noneDeHtml, /Sitzverteilung/, 'M3: coverage="none" page must not mention Sitzverteilung');
		const noneEnHtml = await readFile(path.join(outDir, "en/election/buergermeisterwahl-2016/index.html"), "utf8");
		assert.doesNotMatch(
			noneEnHtml,
			/seat distribution/i,
			'M3: coverage="none" EN page must not mention seat distribution',
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("L2, L5, L6 & L8: share-only null votes, without_postal summaries, seats CSV beside votes, and state-neutral copy", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-l2-l5-l6-l8-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

		const catPath = path.join(apiDir, "v1/elections/039990001001.json");
		const cat = JSON.parse(await readFile(catPath, "utf8"));

		// L2 & L5: Mutate europawahl-2024 to share_only (votes: null) + basis: without_postal.
		const euRef = cat.elections.find((e) => e.slug === "europawahl-2024");
		euRef.coverage = "share_only";
		await writeFile(catPath, JSON.stringify(cat, null, 2), "utf8");

		const euPath = path.join(apiDir, "v1/elections/039990001001/elections/europawahl-2024.json");
		const eu = JSON.parse(await readFile(euPath, "utf8"));
		eu.election.coverage = "share_only";
		eu.result[0].turnout.basis = "without_postal";
		eu.result[0].turnout.turnout_percent = null;
		for (const opt of eu.result[0].options) {
			opt.votes = null;
			opt.comparison.votes = null;
		}
		await writeFile(euPath, JSON.stringify(eu, null, 2), "utf8");

		// L1 (review_1): unknown basis on a Start other-elections row must also state its basis.
		const gemPath = path.join(apiDir, "v1/elections/039990001001/elections/gemeindewahl-2023.json");
		const gem = JSON.parse(await readFile(gemPath, "utf8"));
		gem.result[0].turnout.basis = "unknown";
		await writeFile(gemPath, JSON.stringify(gem, null, 2), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `L2/L5/L6/L8 build failed:\n${res.stdout}\n${res.stderr}`);

		// L2: Built share_only pages must not say "keine Angabe Stimmen" or "not stated votes".
		const euDeHtml = await readFile(path.join(outDir, "wahl/europawahl-2024/index.html"), "utf8");
		assert.doesNotMatch(euDeHtml, /keine Angabe\s+Stimmen/, 'L2: must not render "keine Angabe Stimmen"');
		assert.match(euDeHtml, /keine Angabe/, "L2: null vote count must still say keine Angabe");
		const euEnHtml = await readFile(path.join(outDir, "en/election/europawahl-2024/index.html"), "utf8");
		assert.doesNotMatch(euEnHtml, /not stated\s+votes/i, 'L2: must not render "not stated votes"');

		// L5: Summary rows on / and /wahlen/ must state the counting basis beside their figures.
		const homeDeHtml = await readFile(path.join(outDir, "index.html"), "utf8");
		const homeEuRow = homeDeHtml.match(/data-earlier-row="europawahl-2024"[\s\S]*?<\/li>/)?.[0] ?? "";
		const homeEuText = homeEuRow.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
		assert.match(homeEuText, /ohne Briefwahl/, "L5: start page earlier row must state without_postal basis");
		const homeGemRow = homeDeHtml.match(/data-earlier-row="gemeindewahl-2023"[\s\S]*?<\/li>/)?.[0] ?? "";
		const homeGemText = homeGemRow.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
		assert.match(homeGemText, /Briefwahl unklar/, "L1: start page earlier row must state unknown basis");

		const homeEnHtml = await readFile(path.join(outDir, "en/index.html"), "utf8");
		const homeEnGemRow = homeEnHtml.match(/data-earlier-row="gemeindewahl-2023"[\s\S]*?<\/li>/)?.[0] ?? "";
		const homeEnGemText = homeEnGemRow.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
		assert.match(homeEnGemText, /postal votes unclear/i, "L1 EN: start page earlier row must state unknown basis");

		const listDeHtml = await readFile(path.join(outDir, "wahlen/index.html"), "utf8");
		const listEuRow = listDeHtml.match(/data-election-row="europawahl-2024"[\s\S]*?<\/li>/)?.[0] ?? "";
		assert.match(listEuRow, /ohne Briefwahl/, "L5: /wahlen/ row must state without_postal basis");

		const listEnHtml = await readFile(path.join(outDir, "en/elections/index.html"), "utf8");
		const listEnRow = listEnHtml.match(/data-election-row="europawahl-2024"[\s\S]*?<\/li>/)?.[0] ?? "";
		assert.match(listEnRow, /without postal votes/i, "L5: /en/elections/ row must state without postal votes");

		// L6: Municipal election with both votes and seats must offer a seats CSV download too.
		const gemDeHtml = await readFile(path.join(outDir, "wahl/gemeindewahl-2023/index.html"), "utf8");
		assert.match(
			gemDeHtml,
			/download="wahl-gemeindewahl-2023-seats\.csv"/,
			"L6: gemeindewahl-2023 must offer a seats CSV download beside votes",
		);

		// L8: Erlenhagen (Lower Saxony fixture) must not print Schleswig-Holstein ward-vote law.
		assert.doesNotMatch(
			gemDeHtml,
			/in den Wahlkreisen Personen, deren Stimmen zugleich für ihre Liste zählen/,
			"L8: shared copy must not hardcode Schleswig-Holstein municipal election law",
		);
		const gemEnHtml = await readFile(path.join(outDir, "en/election/gemeindewahl-2023/index.html"), "utf8");
		assert.doesNotMatch(
			gemEnHtml,
			/voters in each ward vote for candidates whose votes also count towards their list/i,
			"L8: shared EN copy must not hardcode Schleswig-Holstein municipal election law",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("L4 & L5: partial and not_compared checks render bilingual reasons in DE and EN, never passed-all or failed", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-l4-l5-checks-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

		const euPath = path.join(apiDir, "v1/elections/039990001001/elections/europawahl-2024.json");
		const eu = JSON.parse(await readFile(euPath, "utf8"));
		const notCompNote =
			"not compared: wsh-2024 single: different counting basis (primary all vs second without_postal)";
		const notCompReason = {
			de: "Zweitquelle wsh-2024 nicht verglichen: unterschiedliche Zählgrundlage (Hauptquelle mit Briefwahl, Zweitquelle ohne Briefwahl).",
			en: "Second source wsh-2024 not compared: different counting basis (primary includes postal votes, second omits postal votes).",
		};
		eu.checks = [
			...eu.checks,
			{
				name: "second_source",
				passed: null,
				status: "not_compared",
				note: notCompNote,
				reason: notCompReason,
			},
		];
		await writeFile(euPath, JSON.stringify(eu, null, 2), "utf8");

		const btwPath = path.join(apiDir, "v1/elections/039990001001/elections/bundestagswahl-2025.json");
		const btw = JSON.parse(await readFile(btwPath, "utf8"));
		btw.checks = [
			...btw.checks,
			{
				name: "second_source",
				passed: true,
				status: "partial",
				note: "partial: municipality total only",
				reason: {
					de: "Mit der Zweitquelle nur auf Ebene des Gemeinde-Gesamtergebnisses verglichen.",
					en: "Compared against the second source at municipality-total level only.",
				},
			},
			{
				name: "ballots_equal_voters",
				passed: false,
				status: "failed",
				note: "accepted: official rounding discrepancy",
				reason: {
					de: "Abweichung geprüft und freigegeben: amtliche Datei weist eine Abweichung aus.",
					en: "Difference reviewed and accepted: official file reports a discrepancy.",
				},
			},
		];
		await writeFile(btwPath, JSON.stringify(btw, null, 2), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `L4/L5 build failed:\n${res.stdout}\n${res.stderr}`);

		const deHtml = await readFile(path.join(outDir, "wahl/europawahl-2024/index.html"), "utf8");
		const deMethod = deHtml.match(/data-method-note[\s\S]*?<\/section>/)?.[0] ?? "";
		const deMethodText = deMethod.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
		assert.doesNotMatch(deMethod, /nicht bestanden/, "L5 DE: must not count not_compared as failed");
		assert.match(deMethod, /nicht verglichen/i, "L5 DE: must say nicht verglichen");
		assert.match(deMethodText, /unterschiedliche Zählgrundlage/, "L4 DE: must render German reason");
		assert.doesNotMatch(deMethod, /different counting basis/, "L4 DE: must not leak English note when reason exists");

		const enHtml = await readFile(path.join(outDir, "en/election/europawahl-2024/index.html"), "utf8");
		const enMethod = enHtml.match(/data-method-note[\s\S]*?<\/section>/)?.[0] ?? "";
		const enMethodText = enMethod.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
		assert.doesNotMatch(enMethod, /\bfailed\b/i, "L5 EN: must not count not_compared as failed");
		assert.match(enMethod, /not compared/i, "L5 EN: must say not compared");
		assert.match(enMethodText, /different counting basis/, "L4 EN: must render English reason");

		const btwDe = await readFile(path.join(outDir, "wahl/bundestagswahl-2025/index.html"), "utf8");
		const btwDeMethod = btwDe.match(/data-method-note[\s\S]*?<\/section>/)?.[0] ?? "";
		assert.doesNotMatch(btwDeMethod, /alle \d+ Prüfungen bestanden/, "L4 DE: partial check must not say all passed");
		assert.match(btwDeMethod, /teilweise verglichen/, "L4 DE: must label partial comparison");
		assert.match(btwDeMethod, /data-checks-partial/, "L4 DE: must render partial check list");
		assert.match(btwDeMethod, /Ebene des Gemeinde-Gesamtergebnisses/, "L4 DE: must show German partial reason");
		assert.match(btwDeMethod, /data-checks-failed/, "L1 DE: must render accepted failed check list");
		assert.match(btwDeMethod, /Abweichung geprüft und freigegeben/, "L1 DE: must show German failed check reason");

		const btwEn = await readFile(path.join(outDir, "en/election/bundestagswahl-2025/index.html"), "utf8");
		const btwEnMethod = btwEn.match(/data-method-note[\s\S]*?<\/section>/)?.[0] ?? "";
		assert.doesNotMatch(btwEnMethod, /all \d+ checks passed/i, "L4 EN: partial check must not say all passed");
		assert.match(btwEnMethod, /partially compared/i, "L4 EN: must label partial comparison");
		assert.match(btwEnMethod, /municipality-total level only/, "L4 EN: must show English partial reason");
		assert.match(btwEnMethod, /data-checks-failed/, "L1 EN: must render accepted failed check list");
		assert.match(btwEnMethod, /Difference reviewed and accepted/, "L1 EN: must show English failed check reason");
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 2 L4 & L5: Start shows references_reason for local latest election, and CountingBasis stays direct sibling of bars with votes_per_voter > 1", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-r2-l4-l5-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

		const catPath = path.join(apiDir, "v1/elections/039990001001.json");
		const cat = JSON.parse(await readFile(catPath, "utf8"));
		const gemIdx = cat.elections.findIndex((e) => e.slug === "gemeindewahl-2023");
		assert.ok(gemIdx >= 0);
		const [gemRef] = cat.elections.splice(gemIdx, 1);
		cat.elections.unshift(gemRef);
		await writeFile(catPath, JSON.stringify(cat, null, 2), "utf8");

		const gemPath = path.join(apiDir, "v1/elections/039990001001/elections/gemeindewahl-2023.json");
		const gem = JSON.parse(await readFile(gemPath, "utf8"));
		gem.references = [];
		gem.references_reason = {
			de: "Eine Gemeindewahl hat kein übergeordnetes Vergleichsgebiet.",
			en: "A municipal election has no larger comparison area.",
		};
		gem.result[0].votes_per_voter = 3;
		await writeFile(gemPath, JSON.stringify(gem, null, 2), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `L4/L5 build failed:\n${res.stdout}\n${res.stderr}`);

		for (const [rel, expectedReason] of [
			["index.html", "Eine Gemeindewahl hat kein übergeordnetes Vergleichsgebiet."],
			["en/index.html", "A municipal election has no larger comparison area."],
		]) {
			const html = await readFile(path.join(outDir, rel), "utf8");
			const latestCard = html.match(/data-latest-election[\s\S]*?<\/article>/)?.[0] ?? "";
			assert.match(latestCard, /data-references-reason/, `${rel}: L4 Start must print references_reason`);
			assert.ok(latestCard.includes(expectedReason), `${rel}: L4 Start must include "${expectedReason}"`);
			// L5: CountingBasis must be the immediate previous sibling of .pr-grid-wrap even when votes_per_voter > 1.
			const basisEnd = latestCard.indexOf("</details>", latestCard.indexOf("data-counting-basis"));
			const gridStart = latestCard.indexOf('<div class="pr-grid-wrap', basisEnd);
			assert.ok(basisEnd > 0 && gridStart > basisEnd, `${rel}: missing basis or pr-grid-wrap`);
			const between = latestCard.slice(basisEnd + "</details>".length, gridStart).trim();
			assert.equal(between, "", `${rel}: L5 CountingBasis must stand directly above .pr-grid-wrap, found: ${between}`);
			assert.match(latestCard, /3\s+Stimmen|3\s+votes/, `${rel}: votes_per_voter note must still appear in the card`);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
