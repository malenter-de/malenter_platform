// Reproduction and regression tests for every code finding in review_1.md
// (H1, M1, M2, M3, M4, M5, L1, L2, L3, L4, L5, L6).
// Written test-first so each test fails before its fix and guards it afterwards.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { formatPercent } from "../src/lib/format.ts";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";
import { visibleText } from "./helpers/council-dates-html.mjs";
import { ARS, prepareInventedApi } from "./helpers/invented-ux-fixture.mjs";

const chromeBin = findHeadlessChrome();
let distDir;
let invTmp;
let invDist;
let fixtureServer;
let invServer;
let browser;

before(async () => {
	distDir = ensureFixtureDist();

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	invTmp = await mkdtemp(path.join(astroCache, "test-rv1-inv-"));
	const apiDir = path.join(invTmp, "api");
	invDist = path.join(invTmp, "dist");
	await cp(fixtureApiDir, apiDir, { recursive: true });
	await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(invTmp, "instance.toml"));
	await prepareInventedApi(apiDir);

	// Add a 4th federal election with a 3rd comparison so the 3-button view switch ("Alle in einem Bild") renders.
	const base = path.join(apiDir, `v1/elections/${ARS}`);
	const fedHistPath = path.join(base, "history/federal.json");
	const fedHist = JSON.parse(await readFile(fedHistPath, "utf8"));
	const firstPt = fedHist.turnout.points[0];
	fedHist.turnout.points.unshift({ ...structuredClone(firstPt), election: "bundestagswahl-2013", date: "2013-09-22" });
	for (const s of fedHist.series) {
		if (s.points.length > 0) {
			const cloned = {
				...structuredClone(s.points[0]),
				election: "bundestagswahl-2013",
				date: "2013-09-22",
			};
			if ("comparison" in cloned) {
				cloned.comparison = {
					with: null,
					points: null,
					previous_share_percent: null,
					votes: null,
					reason: null,
				};
			}
			if (s.points[0].comparison) {
				s.points[0].comparison = {
					with: "bundestagswahl-2013",
					points: 1.2,
					previous_share_percent: cloned.share_percent,
					votes: 40,
					reason: null,
				};
			}
			s.points.unshift(cloned);
		}
	}
	await writeFile(fedHistPath, JSON.stringify(fedHist), "utf8");

	const res = runWahlenBuild(apiDir, invDist);
	assert.equal(res.status, 0, `Invented review_1 fixture build failed:\n${res.stderr}`);

	if (!chromeBin) return;
	fixtureServer = await startStaticServer(distDir);
	invServer = await startStaticServer(invDist);
	browser = await launchCdpBrowser(chromeBin);
});

after(async () => {
	await browser?.close();
	await fixtureServer?.close();
	await invServer?.close();
	if (invTmp) await rm(invTmp, { recursive: true, force: true });
});

test("H1: 390 px at 200% text size has zero horizontal overflow across DE & EN, folds closed and open, incl. long series and larger-area turnout", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	const checkRoutes = async (srv, label, routes) => {
		for (const route of routes) {
			for (const openFolds of [false, true]) {
				await browser.setViewport(390, 900);
				await browser.goto(`${srv.origin}${route}`);
				const metrics = await browser.eval(`(async () => {
					if (${JSON.stringify(openFolds)}) {
						for (const d of document.querySelectorAll("details")) {
							if (!d.classList.contains("wa-mobile-menu")) d.open = true;
						}
					}
					document.documentElement.style.fontSize = "200%";
					// Not every browser has a German hyphenation dictionary: reflow must hold without one.
					const noHyphens = document.createElement("style");
					noHyphens.textContent = "* { hyphens: manual !important; -webkit-hyphens: manual !important; }";
					document.head.append(noHyphens);
					await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
					return {
						sw: document.documentElement.scrollWidth,
						cw: document.documentElement.clientWidth,
					};
				})()`);
				assert.ok(
					metrics.sw <= metrics.cw,
					`H1 ${label} ${route} (folds=${openFolds ? "open" : "closed"}) @390px 200% overflows (${metrics.sw} > ${metrics.cw})`,
				);
			}
		}
	};

	await checkRoutes(fixtureServer, "fixture", [
		"/",
		"/en/",
		"/verlauf/bundestag/",
		"/en/history/federal/",
		"/gemeindevertretung/",
		"/en/municipal-council/",
		"/termine/",
		"/en/dates/",
		"/abstimmungen/",
		"/en/direct-votes/",
		"/methode/",
		"/en/method/",
	]);
	await checkRoutes(invServer, "invented", [
		"/",
		"/en/",
		"/verlauf/bundestag/",
		"/en/history/federal/",
		"/wahl/bundestagswahl-2025/",
		"/en/election/bundestagswahl-2025/",
		"/ort/oberdorf/",
		"/en/place/oberdorf/",
	]);
});

test("M1: no repeated CDU/CSU alliance note on Start, no repeated check date on Council, and no repeated latest share on Place", async () => {
	// 1. Start page with CDU/CSU alliance note must print it once, not twice.
	for (const rel of ["index.html", "en/index.html"]) {
		const html = await readFile(path.join(invDist, rel), "utf8");
		const mainHtml = html.match(/<main\b[\s\S]*?<\/main>/i)?.[0] ?? html;
		const allianceCount = [...mainHtml.matchAll(/data-basis-alliance-note/g)].length;
		assert.equal(allianceCount, 1, `M1 ${rel}: CDU/CSU alliance note must appear once on Start, got ${allianceCount}`);
	}

	// 2. Council page must print the check date once, not in both header and source bar.
	for (const [rel, dateStr] of [
		["gemeindevertretung/index.html", "28. Februar 2026"],
		["en/municipal-council/index.html", "28 February 2026"],
	]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const mainText = visibleText(html.match(/<main\b[\s\S]*?<\/main>/i)?.[0] ?? html);
		const matches = [...mainText.matchAll(new RegExp(dateStr.replace(/\./g, "\\."), "g"))].length;
		assert.equal(matches, 1, `M1 ${rel}: check date "${dateStr}" must appear once, got ${matches}`);
	}

	// 3. Place page must not state the latest election's top share twice in two finding blocks.
	for (const [rel, shareStr] of [
		["ort/oberdorf/index.html", "32,0 %"],
		["en/place/oberdorf/index.html", "32.0%"],
	]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const findings = [...html.matchAll(/<p[^>]*class="[^"]*\bwa-finding\b[^"]*"[^>]*>([\s\S]*?)<\/p>/g)].map((m) =>
			visibleText(m[1]),
		);
		const withLatestShare = findings.filter((f) => f.includes(shareStr));
		assert.ok(
			withLatestShare.length <= 1,
			`M1 ${rel}: latest top share "${shareStr}" repeated in ${withLatestShare.length} finding blocks: ${JSON.stringify(withLatestShare)}`,
		);
	}
});

test("M2: Dates source bar shows oldest check date (range) when entries have unequal checked_on dates", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	const tmpBase = await mkdtemp(path.join(astroCache, "test-rv1-m2-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const comingPath = path.join(apiDir, `v1/elections/${ARS}/coming.json`);
		const coming = JSON.parse(await readFile(comingPath, "utf8"));
		coming.coming[0].checked_on = "2026-02-28";
		for (let i = 1; i < coming.coming.length; i++) {
			coming.coming[i].checked_on = "2025-01-02";
		}
		await writeFile(comingPath, JSON.stringify(coming), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `M2 build failed:\n${res.stderr}`);

		for (const [rel, oldestText, soleNewest] of [
			["termine/index.html", "2. Januar 2025", "Geprüft am 28. Februar 2026"],
			["en/dates/index.html", "2 January 2025", "Checked on 28 February 2026"],
		]) {
			const html = await readFile(path.join(outDir, rel), "utf8");
			const summaryLine = visibleText(html.match(/<p[^>]*class="source-summary-line"[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? "");
			assert.ok(
				summaryLine.includes(oldestText),
				`M2 ${rel}: source summary must include oldest check date "${oldestText}", got "${summaryLine}"`,
			);
			assert.equal(
				summaryLine.includes(soleNewest),
				false,
				`M2 ${rel}: source summary must not claim all entries checked on newest date "${soleNewest}"`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("M3: seats-only link only targets a council section that actually contains that election", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	const tmpBase = await mkdtemp(path.join(astroCache, "test-rv1-m3-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const base = path.join(apiDir, `v1/elections/${ARS}`);
		const catPath = path.join(apiDir, `v1/elections/${ARS}.json`);
		const cat = JSON.parse(await readFile(catPath, "utf8"));
		const gemProto = JSON.parse(await readFile(path.join(base, "elections/gemeindewahl-2023.json"), "utf8"));

		// Add two seats-only municipal elections: 2018 (present in council.earlier) and 1998 (absent from council).
		for (const [slug, yr] of [
			["gemeindewahl-2018", "2018"],
			["gemeindewahl-1998", "1998"],
		]) {
			const ref = {
				slug,
				kind: "municipal_council",
				date: `${yr}-05-06`,
				round: 1,
				title: { de: `Gemeindewahl ${yr}`, en: `Municipal council election ${yr}` },
				result_status: "final",
				coverage: "seats_only",
			};
			cat.elections.push(ref);
			await writeFile(
				path.join(base, `elections/${slug}.json`),
				JSON.stringify({
					...structuredClone(gemProto),
					election: ref,
					previous: null,
					next: null,
					result: [],
					ballot_box_result: [],
					places: [],
					units: [],
				}),
				"utf8",
			);
		}
		await writeFile(catPath, JSON.stringify(cat), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `M3 build failed:\n${res.stderr}`);

		// 1. 2018 IS in council.earlier -> links to /gemeindevertretung/#earlier-heading, and target holds #earlier-heading + 2018.
		const html2018 = await readFile(path.join(outDir, "wahl/gemeindewahl-2018/index.html"), "utf8");
		assert.match(
			html2018,
			/data-election-history-link[^>]*href="\/gemeindevertretung\/#earlier-heading"|href="\/gemeindevertretung\/#earlier-heading"[^>]*data-election-history-link/,
		);
		const councilHtml = await readFile(path.join(outDir, "gemeindevertretung/index.html"), "utf8");
		const earlierSection = councilHtml.match(/id="earlier-heading"[\s\S]*?<\/section>/)?.[0] ?? "";
		assert.ok(earlierSection.includes("2018"), "M3: target #earlier-heading section must contain 2018");

		// 2. 1998 is NOT in council -> must NOT emit a dangling #earlier-heading link.
		const html1998 = await readFile(path.join(outDir, "wahl/gemeindewahl-1998/index.html"), "utf8");
		assert.doesNotMatch(
			html1998,
			/data-election-history-link/,
			"M3: seats-only election absent from council must not link to council history",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("M4: municipality postal-share history moved to /methode/ and /en/method/", async () => {
	const turnout = JSON.parse(await readFile(path.join(fixtureApiDir, `v1/elections/${ARS}/turnout.json`), "utf8"));
	const fed25 = turnout.series.find((s) => s.kind === "federal").points.at(-1);

	for (const [locale, rel] of [
		["de", "methode/index.html"],
		["en", "en/method/index.html"],
	]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const block = html.match(/<div[^>]*data-method-postal-shares[\s\S]*?<\/dl>\s*<\/div>/)?.[0] ?? "";
		assert.ok(block.length > 0, `M4 ${rel}: missing [data-method-postal-shares] block`);
		const pct = formatPercent(fed25.turnout.with_card_percent, locale).replace(/\u00A0/g, " ");
		assert.ok(visibleText(block).includes(pct), `M4 ${rel}: postal-share block missing ${pct}`);
	}
});

test("M5: ballot-box exception text matches Concept §5 wording in DE and EN", async () => {
	const deHtml = await readFile(path.join(distDir, "wahl/bundestagswahl-2025/index.html"), "utf8");
	const deText = visibleText(
		deHtml.match(/<details[^>]*data-counting-basis="ballot_box"[\s\S]*?<\/details>/)?.[0] ?? "",
	);
	assert.ok(
		deText.includes("Briefe werden für ganz Erlenhagen zusammen gezählt, nicht je Ort."),
		`M5 DE: expected Concept §5 lead, got "${deText}"`,
	);
	assert.ok(
		deText.includes("Darum steht hier auch für Erlenhagen nur das Ergebnis aus dem Wahllokal."),
		`M5 DE: expected Concept §5 consequence sentence, got "${deText}"`,
	);
	assert.ok(
		deText.includes("Beispiel CDU: in ganz Erlenhagen 29,2 % im Wahllokal und 31,0 % mit Briefwahl."),
		`M5 DE: expected article-free Concept §5 example sentence, got "${deText}"`,
	);

	const enHtml = await readFile(path.join(distDir, "en/election/bundestagswahl-2025/index.html"), "utf8");
	const enText = visibleText(
		enHtml.match(/<details[^>]*data-counting-basis="ballot_box"[\s\S]*?<\/details>/)?.[0] ?? "",
	);
	assert.ok(
		enText.includes("Postal votes are counted for Erlenhagen as a whole, not by village."),
		`M5 EN: expected Concept §5 lead, got "${enText}"`,
	);
	assert.ok(
		enText.includes("Example (CDU): across Erlenhagen, 29.2% at polling stations and 31.0% with postal votes."),
		`M5 EN: expected article-free Concept §5 example sentence, got "${enText}"`,
	);
});

test("L1 & L3: empty places/coming lists omit menu entries, and 'Über die Jahre' breadcrumb matches latest kind", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	const tmpBase = await mkdtemp(path.join(astroCache, "test-rv1-l1l3-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const base = path.join(apiDir, `v1/elections/${ARS}`);

		// L1: empty places array and empty coming array -> menu must omit Orte/Places and Termine/Dates.
		const placesPath = path.join(base, "places.json");
		const places = JSON.parse(await readFile(placesPath, "utf8"));
		places.places = [];
		await writeFile(placesPath, JSON.stringify(places), "utf8");

		const comingPath = path.join(base, "coming.json");
		const coming = JSON.parse(await readFile(comingPath, "utf8"));
		coming.coming = [];
		await writeFile(comingPath, JSON.stringify(coming), "utf8");

		// L3: make municipal_council the latest election by date while federal stays first in published kinds.
		const catPath = path.join(apiDir, `v1/elections/${ARS}.json`);
		const cat = JSON.parse(await readFile(catPath, "utf8"));
		const gemIdx = cat.elections.findIndex((e) => e.slug === "gemeindewahl-2023");
		const [gemRef] = cat.elections.splice(gemIdx, 1);
		gemRef.date = "2026-05-14";
		cat.elections.unshift(gemRef);
		await writeFile(catPath, JSON.stringify(cat), "utf8");
		const gemDetailPath = path.join(base, "elections/gemeindewahl-2023.json");
		const gemDetail = JSON.parse(await readFile(gemDetailPath, "utf8"));
		gemDetail.election.date = "2026-05-14";
		await writeFile(gemDetailPath, JSON.stringify(gemDetail), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `L1/L3 build failed:\n${res.stderr}`);

		const homeDe = await readFile(path.join(outDir, "index.html"), "utf8");
		const headerDe = homeDe.match(/<header\b[\s\S]*?<\/header>/i)?.[0] ?? "";
		assert.doesNotMatch(headerDe, /href="\/orte\/"/, "L1: empty places list must omit Orte from menu");
		assert.doesNotMatch(headerDe, /href="\/termine\/"/, "L1: empty coming list must omit Termine from menu");

		// L3: breadcrumb "Über die Jahre" on /verlauf/wahlbeteiligung/ and /verlauf/bundestag/ must point to /verlauf/gemeinde/.
		for (const rel of ["verlauf/wahlbeteiligung/index.html", "verlauf/bundestag/index.html"]) {
			const html = await readFile(path.join(outDir, rel), "utf8");
			const trail = html.match(/<nav[^>]*data-trail[\s\S]*?<\/nav>/)?.[0] ?? "";
			assert.match(
				trail,
				/href="\/verlauf\/gemeinde\/"[^>]*>\s*Über die Jahre/,
				`L3 ${rel}: breadcrumb "Über die Jahre" must match menu target /verlauf/gemeinde/`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("L2, L4, L5 & L6: turnout lead fits percentages, place button keeps question, /abstimmungen/ uses one source bar, and dead code is gone", async () => {
	// L2 & L4 on Start page (P2 uses '82 von 100' bars matching the Concept §5 lead).
	const homeDe = await readFile(path.join(distDir, "index.html"), "utf8");
	const homeEn = await readFile(path.join(distDir, "en/index.html"), "utf8");
	const turnoutDe = visibleText(homeDe.match(/data-home-turnout-card[\s\S]*?<\/section>/)?.[0] ?? "");
	assert.match(turnoutDe, /Von 100 Wahlberechtigten haben zuletzt gewählt:/, "P2: lead must match 82-of-100 bar rows");
	const placeBtnDe = visibleText(
		homeDe.match(/<summary[^>]*class="wa-place-pick-btn"[^>]*>([\s\S]*?)<\/summary>/)?.[1] ?? "",
	);
	const placeBtnEn = visibleText(
		homeEn.match(/<summary[^>]*class="wa-place-pick-btn"[^>]*>([\s\S]*?)<\/summary>/)?.[1] ?? "",
	);
	assert.equal(placeBtnDe, "Wie hat dein Ort gewählt?", "L4 DE: place button must keep Concept §5 question");
	assert.equal(placeBtnEn, "How did your village vote?", "L4 EN: place button must keep Concept §5 question");

	// L5: /abstimmungen/ uses one SourceNotice bar and does not repeat "Geprüft am" on every card.
	for (const [rel, checkedWord] of [
		["abstimmungen/index.html", "Geprüft am"],
		["en/direct-votes/index.html", "Checked on"],
	]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		assert.match(html, /data-source-notice/, `L5 ${rel}: missing bottom SourceNotice bar`);
		const beforeSource = html.split("data-source-notice")[0] ?? "";
		const cardChecks = [...beforeSource.matchAll(new RegExp(checkedWord, "g"))].length;
		assert.equal(cardChecks, 0, `L5 ${rel}: per-card "${checkedWord}" must move to SourceNotice, found ${cardChecks}`);
	}

	// L6: unused headlineSentence / turnoutSentenceLatest and dead .home-places-card test selector are gone.
	const histModels = await readFile(path.join(pkgRoot, "src/lib/history-view-models.ts"), "utf8");
	assert.equal(histModels.includes("headlineSentence"), false, "L6: unread headlineSentence must be removed");
	const deCopy = await readFile(path.join(pkgRoot, "src/copy/de.ts"), "utf8");
	assert.equal(deCopy.includes("turnoutSentenceLatest"), false, "L6: unused turnoutSentenceLatest must be removed");
});
