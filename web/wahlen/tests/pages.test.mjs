// Verifies Requirement 4 (single page list for DE + EN, no duplicate page files)
// and Requirement 5 (header shows only existing pages).

import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildPageList, headerNavItems, historyYearToken, pathToRouteParam } from "../src/lib/pages.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApi = path.join(pkgRoot, "tests/fixture/api");

test("src/pages/ contains a single catch-all route file plus 404.astro (no duplicate DE/EN files)", async () => {
	const entries = await readdir(path.join(pkgRoot, "src/pages"), { recursive: true });
	const astroFiles = entries.filter((f) => f.endsWith(".astro")).sort();
	assert.deepEqual(astroFiles, ["404.astro", "[...route].astro"]);
});

test("buildPageList yields one entry per page with German and /en/ English paths, titles and views", async () => {
	const catalogue = JSON.parse(await readFile(path.join(fixtureApi, "v1/elections/039990001001.json"), "utf8"));
	const details = new Map();
	for (const ref of catalogue.elections) {
		const detail = JSON.parse(
			await readFile(path.join(fixtureApi, `v1/elections/039990001001/elections/${ref.slug}.json`), "utf8"),
		);
		details.set(ref.slug, detail);
	}

	const pages = buildPageList(catalogue, details);
	const seenDe = new Set();
	const seenEn = new Set();

	for (const page of pages) {
		assert.ok(page.paths.de.startsWith("/") && page.paths.de.endsWith("/"), `DE path malformed: ${page.paths.de}`);
		assert.ok(page.paths.en.startsWith("/en/") && page.paths.en.endsWith("/"), `EN path malformed: ${page.paths.en}`);
		assert.equal(seenDe.has(page.paths.de), false, `Duplicate DE path: ${page.paths.de}`);
		assert.equal(seenEn.has(page.paths.en), false, `Duplicate EN path: ${page.paths.en}`);
		seenDe.add(page.paths.de);
		seenEn.add(page.paths.en);
		assert.ok(page.descriptions.de.length > 10 && page.descriptions.en.length > 10);
	}

	assert.equal(pathToRouteParam("/"), undefined);
	assert.equal(pathToRouteParam("/en/"), "en");
	assert.equal(pathToRouteParam("/wahl/bundestagswahl-2025/"), "wahl/bundestagswahl-2025");

	// Leading and secondary contests are both present.
	assert.ok(pages.some((p) => p.paths.de === "/wahl/bundestagswahl-2025/"));
	assert.ok(pages.some((p) => p.paths.de === "/wahl/bundestagswahl-2025/erststimme/"));
	assert.ok(pages.some((p) => p.paths.en === "/en/election/bundestagswahl-2025/first-vote/"));
});

test("M1: buildPageList emits distinct DE and EN routes for two contests of the same kind", async () => {
	const catalogue = JSON.parse(await readFile(path.join(fixtureApi, "v1/elections/039990001001.json"), "utf8"));
	const baseDetail = JSON.parse(
		await readFile(path.join(fixtureApi, "v1/elections/039990001001/elections/europawahl-2024.json"), "utf8"),
	);
	const refRef = {
		slug: "buergerentscheid-2024",
		kind: "municipal_referendum",
		date: "2024-11-10",
		round: 1,
		title: { de: "Bürgerentscheid 2024", en: "Municipal referendum 2024" },
		result_status: "final",
		coverage: "municipality",
	};
	const refCatalogue = { ...catalogue, elections: [refRef] };
	const q1 = {
		...structuredClone(baseDetail.result[0]),
		kind: "question",
		leads: true,
		question: "Soll der Marktplatz autofrei werden?",
	};
	const q2 = {
		...structuredClone(baseDetail.result[0]),
		kind: "question",
		leads: false,
		question: "Soll stattdessen eine Einbahnstraße eingerichtet werden?",
	};
	const refDetail = {
		...baseDetail,
		election: refRef,
		previous: null,
		next: null,
		result: [q1, q2],
		ballot_box_result: [],
		places: [],
		units: [],
		seats: null,
	};
	const pages = buildPageList(refCatalogue, new Map([[refRef.slug, refDetail]]));
	const refPages = pages.filter((p) => p.electionSlug === refRef.slug);
	assert.equal(refPages.length, 2, `Expected 2 distinct pages for 2 question contests, got ${refPages.length}`);
	assert.notEqual(refPages[0].paths.de, refPages[1].paths.de, "DE routes for two questions must differ");
	assert.notEqual(refPages[0].paths.en, refPages[1].paths.en, "EN routes for two questions must differ");
});

test("headerNavItems lists all five entries in order and omits any entry without data", () => {
	const deNav = headerNavItems("de", undefined, "/verlauf/bundestag/");
	const enNav = headerNavItems("en", undefined, "/en/history/federal/");

	assert.deepEqual(
		deNav.map((item) => [item.key, item.label, item.href]),
		[
			["elections", "Wahlen", "/wahlen/"],
			["places", "Orte", "/orte/"],
			["history", "Über die Jahre", "/verlauf/bundestag/"],
			["council", "Gemeindevertretung", "/gemeindevertretung/"],
			["dates", "Termine", "/termine/"],
		],
	);

	assert.deepEqual(
		enNav.map((item) => [item.key, item.label, item.href]),
		[
			["elections", "Elections", "/en/elections/"],
			["places", "Places", "/en/places/"],
			["history", "Over the years", "/en/history/federal/"],
			["council", "Council", "/en/municipal-council/"],
			["dates", "Dates", "/en/dates/"],
		],
	);

	assert.deepEqual(
		headerNavItems("de", { council: false, dates: false }).map((item) => item.key),
		["elections", "places", "history"],
	);
	assert.deepEqual(
		headerNavItems("en", { places: false, council: false }).map((item) => item.key),
		["elections", "history", "dates"],
	);
});

test("L3: historyYearToken returns 4-digit year normally and falls back to slug on same-year collisions or missing points", () => {
	const points = [
		{ election: "buergermeisterwahl-2016", date: "2016-05-08" },
		{ election: "buergermeisterwahl-2016-stichwahl", date: "2016-05-29" },
		{ election: "buergermeisterwahl-2022", date: "2022-05-08" },
	];
	assert.equal(historyYearToken(points, "buergermeisterwahl-2022"), "2022");
	assert.equal(historyYearToken(points, "buergermeisterwahl-2016"), "buergermeisterwahl-2016");
	assert.equal(historyYearToken(points, "buergermeisterwahl-2016-stichwahl"), "buergermeisterwahl-2016-stichwahl");
	assert.equal(historyYearToken(points, "unknown-slug"), "unknown-slug");
});

test("Req 8: turnout lives under /verlauf/wahlbeteiligung/ and /en/history/turnout/, and no single-year history pages exist", async () => {
	const catalogue = JSON.parse(await readFile(path.join(fixtureApi, "v1/elections/039990001001.json"), "utf8"));
	const federalHistory = JSON.parse(
		await readFile(path.join(fixtureApi, "v1/elections/039990001001/history/federal.json"), "utf8"),
	);
	const turnoutHistory = JSON.parse(
		await readFile(path.join(fixtureApi, "v1/elections/039990001001/turnout.json"), "utf8"),
	);
	const pages = buildPageList(catalogue, new Map(), {
		historiesByKind: new Map([["federal", federalHistory]]),
		turnoutHistory,
	});
	const turnoutPage = pages.find((p) => p.view === "turnout");
	assert.ok(turnoutPage);
	assert.equal(turnoutPage.paths.de, "/verlauf/wahlbeteiligung/");
	assert.equal(turnoutPage.paths.en, "/en/history/turnout/");
	assert.equal(
		pages.some((p) => /^\/verlauf\/[^/]+\/(?:[^/]+\/)?\d{4}\/$/.test(p.paths.de)),
		false,
		"No single-year DE history pages may be emitted",
	);
	assert.equal(
		pages.some((p) => /^\/en\/history\/[^/]+\/(?:[^/]+\/)?\d{4}\/$/.test(p.paths.en)),
		false,
		"No single-year EN history pages may be emitted",
	);
});
