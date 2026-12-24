// Built-site and behavioural verification for hh-web-percapita:
// Req 1: BEVOELKERUNG_API_DIR optional (unset = as today), fails naming area when absent
// Req 2: Denominator = 31 Dec prior year, fallback to newest earlier (naming day), never post-start
// Req 3: Level pages (root & every level), overview table & chart choice (?je=einwohner / ?per=resident
//        working without script via :target + progressive enhancement), trend column; NOT on unit pages
// Req 4: One attribution sentence wherever per-resident figures stand (day, count, publisher, DL-DE-BY-2.0)

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { enrichApiDir } from "./helpers/row-meta.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const popFixtureApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const NBSP = "\u00A0";

function runAstroBuild(apiDir, outDir, popApiDir) {
	const extraEnv = popApiDir !== undefined ? { BEVOELKERUNG_API_DIR: popApiDir } : {};
	return buildSiteToOutDir(apiDir, outDir, extraEnv, { allowFailure: true });
}

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

async function collectFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectFiles(full, baseDir)));
		} else if (entry.isFile()) {
			files.push(path.relative(baseDir, full).split(path.sep).join("/"));
		}
	}
	return files.sort();
}

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&#39;", "'")
		.replaceAll("&apos;", "'")
		.replaceAll("&quot;", '"')
		.replaceAll("&amp;", "&")
		.replace(/\s+/g, " ")
		.trim();
}

test("Req 1: build without BEVOELKERUNG_API_DIR shows no per-resident figures, and build with missing area fails naming the area", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-percap-req1-"));

	try {
		// 1. Without BEVOELKERUNG_API_DIR: builds cleanly with zero per-resident markup.
		const distWithout = path.join(tmpBase, "dist-without");
		const resWithout = runAstroBuild(fixtureApiRoot, distWithout, undefined);
		assert.equal(resWithout.status, 0, `build without population failed:\n${resWithout.stdout}\n${resWithout.stderr}`);

		for (const route of [
			"/",
			"/en/",
			"/2026/",
			"/en/2026/",
			"/verlauf/aufgabe/",
			"/en/trend/task/",
			"/daten/",
			"/en/data/",
		]) {
			const html = await readFile(routeToDistFile(distWithout, route), "utf8");
			assert.doesNotMatch(html, /data-per-capita/, `${route}: must have no per-capita elements when unset`);
			assert.doesNotMatch(
				html,
				/data-footer-population-attribution/,
				`${route}: must have no footer population attribution when unset`,
			);
			assert.doesNotMatch(html, /je=einwohner|per=resident/, `${route}: must have no per-capita switch when unset`);
		}

		// 2. With BEVOELKERUNG_API_DIR pointing to a folder lacking area 999990000000: fails naming the area.
		const popOtherDir = path.join(tmpBase, "pop-other/api");
		await mkdir(path.join(popOtherDir, "v1/population"), { recursive: true });
		await writeFile(
			path.join(popOtherDir, "v1/population.json"),
			JSON.stringify({
				release: { label: "2026-01-20.1", released_at: "2026-01-20T10:00:00Z", licence: "DL-DE-BY-2.0" },
				source: {
					title: "Bevölkerung",
					publisher: "Statistisches Landesamt Musterland",
					address: "https://example.invalid/pop",
					licence: "DL-DE-BY-2.0",
				},
				areas: [
					{
						ars: "999990000002",
						name: "Nachbardorf",
						first_date: "2024-12-31",
						last_date: "2025-12-31",
					},
				],
			}),
			"utf8",
		);
		const distMissing = path.join(tmpBase, "dist-missing");
		const resMissing = runAstroBuild(fixtureApiRoot, distMissing, popOtherDir);
		assert.notEqual(resMissing.status, 0, "build must fail when BEVOELKERUNG_API_DIR lacks the budget area");
		const combined = `${resMissing.stdout}\n${resMissing.stderr}`;
		assert.match(combined, /999990000000/, `error must name missing ARS:\n${combined}`);
		assert.match(combined, /Musterstadt/, `error must name missing municipality:\n${combined}`);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Req 2, 3, 4: full site build with BEVOELKERUNG_API_DIR renders per-resident figures on level pages, overview choice, trend column, and never on unit pages", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-percap-full-"));

	try {
		const res = runAstroBuild(fixtureApiRoot, distDir, popFixtureApiRoot);
		assert.equal(res.status, 0, `build with population failed:\n${res.stdout}\n${res.stderr}`);

		// 1. Level pages (root & nested levels, DE & EN): second line beside income, expenses, result with exact quotient in title + 1 attribution sentence.
		const deRoot2026 = await readFile(routeToDistFile(distDir, "/2026/"), "utf8");
		assert.ok(
			deRoot2026.includes(`1.990${NBSP}€ je Einwohnerin und Einwohner`),
			"/2026/: income per resident rounded to whole euros",
		);
		assert.ok(
			deRoot2026.includes(`title="1.990,29${NBSP}€ je Einwohnerin und Einwohner"`),
			"/2026/: income exact quotient in title",
		);
		assert.ok(
			deRoot2026.includes(`1.942${NBSP}€ je Einwohnerin und Einwohner`),
			"/2026/: expenses per resident rounded to whole euros",
		);
		assert.ok(
			deRoot2026.includes(`title="1.941,75${NBSP}€ je Einwohnerin und Einwohner"`),
			"/2026/: expenses exact quotient in title",
		);
		assert.ok(
			deRoot2026.includes(`+49${NBSP}€ je Einwohnerin und Einwohner`),
			"/2026/: result per resident signed whole euros",
		);
		assert.ok(
			deRoot2026.includes(`title="+48,54${NBSP}€ je Einwohnerin und Einwohner"`),
			"/2026/: result exact quotient in title",
		);
		const deNote2026 = deRoot2026.match(/<p\b[^>]*data-per-capita-note[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
		assert.ok(deNote2026.includes("31. Dezember 2025"), "/2026/ note must name day");
		assert.ok(deNote2026.includes("10.300"), "/2026/ note must name resident count");
		assert.ok(deNote2026.includes("Statistisches Landesamt Musterland"), "/2026/ note must name publisher");
		assert.ok(deNote2026.includes("DL-DE-BY-2.0"), "/2026/ note must name licence");
		assert.doesNotMatch(
			deNote2026.replace(/<[^>]+>/g, ""),
			/\s+,/,
			"/2026/ source line must not have a space before the comma",
		);
		assert.ok(
			deNote2026
				.replace(/<[^>]+>/g, "")
				.includes(
					"(Quelle: Statistisches Landesamt Musterland, Lizenz: Datenlizenz Deutschland – Namensnennung – Version 2.0 (www.govdata.de))",
				),
			"/2026/ source line must format '(Quelle: …, Lizenz: …)' cleanly",
		);

		const enRoot2026 = await readFile(routeToDistFile(distDir, "/en/2026/"), "utf8");
		assert.ok(enRoot2026.includes("€1,942 per resident"), "/en/2026/: expenses per resident");
		assert.ok(enRoot2026.includes('title="€1,941.75 per resident"'), "/en/2026/: exact quotient in title");
		assert.ok(enRoot2026.includes("+€49 per resident"), "/en/2026/: result per resident");
		const enNote2026 = enRoot2026.match(/<p\b[^>]*data-per-capita-note[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
		assert.ok(enNote2026.includes("31 December 2025"), "/en/2026/ note must name day");
		assert.ok(enNote2026.includes("10,300"), "/en/2026/ note must name resident count");
		assert.match(
			enNote2026,
			/<span\b[^>]*lang="de"[^>]*>Statistisches Landesamt Musterland<\/span>/,
			"/en/2026/ note must tag German publisher with lang='de'",
		);
		assert.ok(enNote2026.includes("DL-DE-BY-2.0"), "/en/2026/ note must name licence");
		assert.doesNotMatch(
			enNote2026.replace(/<[^>]+>/g, ""),
			/\s+,/,
			"/en/2026/ source line must not have a space before the comma",
		);
		assert.ok(
			enNote2026
				.replace(/<[^>]+>/g, "")
				.includes(
					"(source: Statistisches Landesamt Musterland, licence: Data licence Germany – attribution – Version 2.0 (www.govdata.de))",
				),
			"/en/2026/ source line must format '(source: …, licence: …)' cleanly",
		);

		// Nested levels (area, group, department root) also show per-resident lines + attribution sentence.
		for (const levelRoute of [
			"/2026/aufgabe/area-1/",
			"/2026/aufgabe/group-1-1/",
			"/2026/amt/",
			"/2024/",
			"/en/2026/task/area-1/",
			"/en/2026/task/group-1-1/",
		]) {
			const html = await readFile(routeToDistFile(distDir, levelRoute), "utf8");
			const perCapCount = [...html.matchAll(/data-per-capita\b/g)].length;
			assert.ok(
				perCapCount >= 3,
				`${levelRoute}: expected per-capita lines on income, expenses, result (got ${perCapCount})`,
			);
			assert.match(html, /data-per-capita-note/, `${levelRoute}: must include per-capita attribution sentence`);
		}

		// 2. Unit pages (both Unit.astro /einheit/ routes AND LensNode.astro branch unit-* routes)
		//    and table rows must NEVER carry per-resident figures (Review 1 M1).
		const allFiles = await collectFiles(distDir);
		const lensUnitFiles = allFiles.filter((f) => /\/(?:aufgabe|amt|task|department)\/unit-[^/]+\/index\.html$/.test(f));
		assert.ok(lensUnitFiles.length > 0, "fixture must emit at least one branch unit page under a lens");
		const unitCheckFiles = [
			...[
				"/2026/einheit/produktbudget-11101/",
				"/2026/einheit/produktbudget-11202/",
				"/en/2026/unit/produktbudget-11101/",
			].map((r) => path.relative(distDir, routeToDistFile(distDir, r))),
			...lensUnitFiles,
		];
		for (const relFile of unitCheckFiles) {
			const html = await readFile(path.join(distDir, relFile), "utf8");
			assert.doesNotMatch(html, /data-per-capita/, `${relFile}: unit page must have no per-capita figures`);
			assert.doesNotMatch(html, /data-per-capita-note/, `${relFile}: unit page must have no per-capita attribution`);
			assert.equal(
				html.includes("je Einwohnerin und Einwohner"),
				false,
				`${relFile}: must not show German per-resident label`,
			);
			assert.equal(html.includes("per resident"), false, `${relFile}: must not show English per-resident label`);
		}

		// 3. Overview page (/ and /en/): choice "gesamt | je Einwohnerin und Einwohner" / "total | per resident"
		//    with ?je=einwohner / ?per=resident links that work without script via :target.
		const allCss = (
			await Promise.all([
				...allFiles.filter((f) => f.endsWith(".css")).map((f) => readFile(path.join(distDir, f), "utf8")),
				readFile(routeToDistFile(distDir, "/"), "utf8"),
				readFile(routeToDistFile(distDir, "/en/"), "utf8"),
			])
		).join("\n");
		assert.match(
			allCss,
			/:target/,
			"CSS must wire :target so the overview per-resident switch works without JavaScript",
		);

		for (const [locale, route, totalLabel, perCapLabel, queryPart, hashId, expected2026, expected2026Title] of [
			[
				"de",
				"/",
				"gesamt",
				"je Einwohnerin und Einwohner",
				"?je=einwohner",
				"je-einwohner",
				`1.942${NBSP}€`,
				`1.941,75${NBSP}€`,
			],
			["en", "/en/", "total", "per resident", "?per=resident", "per-resident", "€1,942", "€1,941.75"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.match(html, /data-per-capita-switch/, `${route}: missing overview unit choice`);
			const switchHtml = html.match(/<nav\b[^>]*data-per-capita-switch[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "";
			assert.ok(switchHtml.includes(totalLabel), `${route}: switch must label "${totalLabel}"`);
			assert.ok(switchHtml.includes(perCapLabel), `${route}: switch must label "${perCapLabel}"`);
			assert.ok(switchHtml.includes(queryPart), `${route}: per-resident choice link must include ${queryPart}`);
			assert.ok(
				switchHtml.includes(`#${hashId}`),
				`${route}: per-resident choice link must include #${hashId} for no-JS :target`,
			);
			assert.match(html, new RegExp(`id="${hashId}"`), `${route}: missing :target anchor #${hashId}`);

			// Review 1 L3: no-script :target state must expose aria-current="page" on per-capita
			// (and hide the total-active list) without JavaScript.
			const totalSwitchList =
				switchHtml.match(/<ul\b[^>]*data-unit-switch-state="total"[^>]*>[\s\S]*?<\/ul>/i)?.[0] ?? "";
			const perCapSwitchList =
				switchHtml.match(/<ul\b[^>]*data-unit-switch-state="per-capita"[^>]*>[\s\S]*?<\/ul>/i)?.[0] ?? "";
			assert.ok(
				totalSwitchList.length > 0,
				`${route}: switch must render total-active list for no-script aria-current`,
			);
			assert.ok(
				perCapSwitchList.length > 0,
				`${route}: switch must render per-capita-active list for no-script aria-current`,
			);
			assert.match(
				totalSwitchList,
				/aria-current="page"[^>]*data-per-capita-choice="total"|data-per-capita-choice="total"[^>]*aria-current="page"/,
				`${route}: total-active switch list must mark total as aria-current="page"`,
			);
			assert.match(
				perCapSwitchList,
				/aria-current="page"[^>]*data-per-capita-choice="per-capita"|data-per-capita-choice="per-capita"[^>]*aria-current="page"/,
				`${route}: per-capita-active switch list must mark per-capita as aria-current="page"`,
			);
			assert.doesNotMatch(
				perCapSwitchList,
				/aria-current="page"[^>]*data-per-capita-choice="total"|data-per-capita-choice="total"[^>]*aria-current="page"/,
				`${route}: per-capita-active switch list must not mark total as aria-current`,
			);

			// Both cards carry per-resident second lines when population answers are present (hh-web-home Req 1).
			const planCard = html.match(/<article\b[^>]*data-overview-card="plan"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
			const actualCard =
				html.match(/<article\b[^>]*data-overview-card="actual"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
			assert.ok(planCard.includes(expected2026), `${route}: plan card must show ${expected2026} per resident`);
			assert.ok(
				planCard.includes(`title="${expected2026Title}`),
				`${route}: plan card per-resident title must include ${expected2026Title}`,
			);
			assert.equal(
				[...planCard.matchAll(/data-per-capita/g)].length,
				3,
				`${route}: plan card must show per-resident second lines on all 3 figures`,
			);
			assert.equal(
				[...actualCard.matchAll(/data-per-capita/g)].length,
				3,
				`${route}: actual card must show per-resident second lines on all 3 figures`,
			);

			// Both total and per-capita chart views exist in static HTML without JavaScript (no overview table on /).
			assert.match(html, /data-overview-unit-view="total"/, `${route}: missing total view container`);
			const perCapView =
				html.match(
					/<div\b[^>]*data-overview-unit-view="per-capita"[^>]*>([\s\S]*?)<\/div>\s*(?=<p\b[^>]*class="(?:planning-note|years-trend-row))/i,
				)?.[1] ?? "";
			assert.ok(perCapView.length > 0, `${route}: missing per-capita view container`);
			assert.match(
				perCapView,
				/<figure\b[^>]*data-years-chart/,
				`${route}: per-capita view must include overview chart`,
			);
			assert.ok(perCapView.includes(expected2026), `${route}: per-capita chart 2026 slot must show ${expected2026}`);
			assert.match(html, /data-per-capita-note/, `${route}: start page must carry attribution sentence`);
			assert.ok(html.includes("DL-DE-BY-2.0"), `${route}: start page must name DL-DE-BY-2.0`);
			assert.ok(html.includes("Statistisches Landesamt Musterland"), `${route}: start page must name publisher`);
			assert.ok(
				locale === "de" ? html.includes("31. Dezember 2025") : html.includes("31 December 2025"),
				`${route}: start page must name reference date`,
			);
		}

		// 4. Trend pages (/verlauf/aufgabe/ and /en/trend/task/ and nested area): per-resident column + attribution sentence.
		for (const [locale, route, colHeading, expected2026, expected2024] of [
			["de", "/verlauf/aufgabe/", "je Einwohnerin und Einwohner", `1.942${NBSP}€`, `1.840${NBSP}€`],
			["en", "/en/trend/task/", "per resident", "€1,942", "€1,840"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const tableHtml = html.match(/<table\b[^>]*data-trend-years-table[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "";
			assert.ok(tableHtml.includes(colHeading), `${route}: trend table must carry "${colHeading}" column header`);
			const row2026 = tableHtml.match(/<tr\b[^>]*data-trend-year="2026"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			const row2024 = tableHtml.match(/<tr\b[^>]*data-trend-year="2024"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			assert.match(row2026, /data-trend-per-capita/, `${route}: 2026 row must have per-capita cell`);
			assert.ok(row2026.includes(expected2026), `${route}: 2026 per-capita cell must show ${expected2026}`);
			assert.ok(row2024.includes(expected2024), `${route}: 2024 per-capita cell must show ${expected2024}`);
			assert.match(html, /data-per-capita-note/, `${route}: trend page must carry attribution sentence`);
			assert.ok(
				locale === "de" ? html.includes("10.300") : html.includes("10,300"),
				`${route}: trend page note must name resident count`,
			);
			assert.ok(html.includes("DL-DE-BY-2.0"), `${route}: trend page note must name DL-DE-BY-2.0`);
		}
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});

test("Req 2: missing 31 Dec prior-year falls back to newest earlier figure naming the day, and never uses post-start figures", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-percap-fallback-"));

	try {
		// Create population fixture with ONLY 2024-12-31 (10,200):
		// - 2026 (cutoff 2025-12-31): falls back to 2024-12-31 and names 31. Dezember 2024 / 31 December 2024
		// - 2025 (cutoff 2024-12-31): exact match 2024-12-31
		// - 2024 (cutoff 2023-12-31) & 2023 (cutoff 2022-12-31): NO figure before start -> no per-resident figure!
		const popApi = path.join(tmpBase, "pop/api");
		await cp(popFixtureApiRoot, popApi, { recursive: true });
		const popPath = path.join(popApi, "v1/population/999990000000.json");
		const popData = JSON.parse(await readFile(popPath, "utf8"));
		popData.figures = popData.figures.filter((f) => f.reference_date === "2024-12-31");
		await writeFile(popPath, JSON.stringify(popData, null, 2), "utf8");

		const distDir = path.join(tmpBase, "dist");
		const res = runAstroBuild(fixtureApiRoot, distDir, popApi);
		assert.equal(res.status, 0, `fallback build failed:\n${res.stdout}\n${res.stderr}`);

		// 2026 falls back to 2024-12-31: 20,000,000 / 10,200 = 1960.78 -> 1.961 € and names 31. Dezember 2024.
		const de2026 = await readFile(routeToDistFile(distDir, "/2026/"), "utf8");
		assert.ok(de2026.includes(`1.961${NBSP}€ je Einwohnerin und Einwohner`), "/2026/ must use fallback 2024-12-31");
		const de2026Note = stripTags(de2026.match(/<p\b[^>]*data-per-capita-note[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "");
		assert.ok(
			de2026Note.includes("31. Dezember 2024"),
			`/2026/ fallback note must name 31. Dezember 2024 (got: "${de2026Note}")`,
		);

		const en2026 = await readFile(routeToDistFile(distDir, "/en/2026/"), "utf8");
		assert.ok(en2026.includes("€1,961 per resident"), "/en/2026/ must use fallback 2024-12-31");
		const en2026Note = stripTags(en2026.match(/<p\b[^>]*data-per-capita-note[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "");
		assert.ok(
			en2026Note.includes("31 December 2024"),
			`/en/2026/ fallback note must name 31 December 2024 (got: "${en2026Note}")`,
		);

		// 2024 & 2023 must NOT use 2024-12-31 (which is after 2024-01-01 and 2023-01-01)!
		for (const earlyRoute of ["/2024/", "/2023/", "/en/2024/", "/en/2023/"]) {
			const html = await readFile(routeToDistFile(distDir, earlyRoute), "utf8");
			assert.doesNotMatch(
				html,
				/data-per-capita/,
				`${earlyRoute}: must never compute per-resident from a date after the year's start`,
			);
		}

		// Overview start page: 2026 plan card uses 2024-12-31 fallback (1.961 €), 2024 actual card has NO per-capita figure,
		// and the per-capita chart marks 2024 as absent rather than inventing a figure from 2024-12-31.
		const deHome = await readFile(routeToDistFile(distDir, "/"), "utf8");
		const planCard = deHome.match(/<article\b[^>]*data-overview-card="plan"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
		assert.ok(
			planCard.includes(`1.961${NBSP}€ je Einwohnerin und Einwohner`),
			"overview 2026 plan card must use fallback 2024-12-31",
		);
		const actualCard =
			deHome.match(/<article\b[^>]*data-overview-card="actual"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
		assert.doesNotMatch(
			actualCard,
			/data-per-capita/,
			"overview 2024 actual card must not invent a per-resident figure from 2024-12-31",
		);
		const perCapChart =
			deHome.match(/<div\b[^>]*data-overview-unit-view="per-capita"[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
		assert.match(
			perCapChart,
			/data-year-slot="2024"\s+data-year-present="false"/,
			"overview per-capita chart must leave 2024 absent when no prior resident count exists",
		);
		const homeNote = stripTags(deHome.match(/<p\b[^>]*data-per-capita-note[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "");
		assert.ok(
			homeNote.includes("31. Dezember 2024"),
			"overview per-capita note must name fallback date 31. Dezember 2024",
		);

		// hh-web-order Req 10 (positive case): because non-planning year 2026 truly lacks 2025-12-31,
		// /daten/ and /en/data/ MUST keep the fallback wording.
		const deDataFallback = await readFile(routeToDistFile(distDir, "/daten/"), "utf8");
		assert.ok(
			deDataFallback.includes("fehlt dieser Tag"),
			"/daten/ must say 'fehlt dieser Tag' when a non-planning year truly misses 31 Dec",
		);
		const enDataFallback = await readFile(routeToDistFile(distDir, "/en/data/"), "utf8");
		assert.ok(
			enDataFallback.includes("where that day is absent"),
			"/en/data/ must say 'where that day is absent' when a non-planning year truly misses 31 Dec",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Req 3 (progressive enhancement): OverviewUnitScript activates per-capita on bare ?je=einwohner / ?per=resident and updates URL on click", async () => {
	const src = await readFile(path.join(pkgRoot, "src/components/OverviewUnitScript.astro"), "utf8");
	const scriptMatch = src.match(/<script\b([^>]*)>([\s\S]*?)<\/script>/i);
	assert.ok(scriptMatch, "OverviewUnitScript.astro must contain an inline <script>");
	assert.match(scriptMatch[1], /\bis:inline\b/, "OverviewUnitScript must be inline");
	assert.ok(src.split("\n").length <= 60, "OverviewUnitScript must stay small and focused");
	assert.doesNotMatch(scriptMatch[2], /\bfetch\s*\(|innerHTML|insertAdjacentHTML/, "no network or HTML injection");

	// Execute script in a minimal DOM sandbox with bare ?je=einwohner (no hash).
	const linkTotal = {
		dataset: { perCapitaChoice: "total" },
		attrs: { "aria-current": "page" },
		setAttribute(k, v) {
			this.attrs[k] = v;
		},
		removeAttribute(k) {
			delete this.attrs[k];
		},
		addEventListener(ev, fn) {
			this._onClick = ev === "click" ? fn : this._onClick;
		},
	};
	const linkPer = {
		dataset: { perCapitaChoice: "per-capita" },
		attrs: {},
		setAttribute(k, v) {
			this.attrs[k] = v;
		},
		removeAttribute(k) {
			delete this.attrs[k];
		},
		addEventListener(ev, fn) {
			this._onClick = ev === "click" ? fn : this._onClick;
		},
	};
	const wrap = {
		dataset: {
			perCapitaParam: "je",
			perCapitaValue: "einwohner",
			perCapitaHash: "je-einwohner",
			perCapitaBase: "/",
		},
		querySelectorAll(sel) {
			return sel === "[data-per-capita-choice]" ? [linkTotal, linkPer] : [];
		},
	};
	const replacedUrls = [];
	const sandbox = {
		URLSearchParams,
		location: { search: "?je=einwohner", hash: "" },
		history: {
			replaceState(_s, _t, url) {
				replacedUrls.push(url);
			},
		},
		document: {
			querySelectorAll(sel) {
				return sel === "[data-overview-years-wrap]" ? [wrap] : [];
			},
		},
		window: { addEventListener() {} },
	};
	vm.runInNewContext(scriptMatch[2], sandbox);

	assert.equal(wrap.dataset.unitActive, "per-capita", "bare ?je=einwohner must activate per-capita mode");
	assert.equal(linkPer.attrs["aria-current"], "page", "per-capita link must carry aria-current='page'");
	assert.equal(linkTotal.attrs["aria-current"], undefined, "total link must clear aria-current");

	// Clicking total switches back to total and updates URL to '/'.
	let prevented = false;
	linkTotal._onClick({
		preventDefault() {
			prevented = true;
		},
	});
	assert.equal(prevented, true);
	assert.equal(wrap.dataset.unitActive, "total");
	assert.equal(replacedUrls[replacedUrls.length - 1], "/");

	// Clicking per-capita switches to per-capita and keeps #je-einwohner in URL so
	// sharing the address still opens per-resident view for readers without JavaScript (L3).
	linkPer._onClick({ preventDefault() {} });
	assert.equal(wrap.dataset.unitActive, "per-capita");
	assert.equal(replacedUrls[replacedUrls.length - 1], "/?je=einwohner#je-einwohner");
});

test("Req 4, 5, 6: Data page lists population release & planning mark, llms.txt names it, Method explains per-resident plainly, Glossary adds Einwohnerinnen und Einwohner (amtlich), and a11y landmarks/links stay unique", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-percap-req456-"));

	try {
		const distWith = path.join(tmpBase, "dist-with");
		const resWith = runAstroBuild(fixtureApiRoot, distWith, popFixtureApiRoot);
		assert.equal(resWith.status, 0, `build with population failed:\n${resWith.stdout}\n${resWith.stderr}`);

		// 1. Glossary (#einwohner-amtlich) in both languages.
		const deGloss = await readFile(routeToDistFile(distWith, "/glossar/"), "utf8");
		assert.match(deGloss, /id="einwohner-amtlich"/, "German glossary must define #einwohner-amtlich");
		assert.ok(
			deGloss.includes("Einwohnerinnen und Einwohner (amtlich)"),
			"German glossary must name Einwohnerinnen und Einwohner (amtlich)",
		);
		const enGloss = await readFile(routeToDistFile(distWith, "/en/glossary/"), "utf8");
		assert.match(enGloss, /id="einwohner-amtlich"/, "English glossary must define #einwohner-amtlich");
		assert.match(
			enGloss,
			/<span\b[^>]*lang="de"[^>]*>Einwohnerinnen und Einwohner \(amtlich\)<\/span>/,
			"English glossary must carry official German term with lang='de'",
		);

		// 2. Method page (/methode/ and /en/method/): new plain-language section & removed from "missing".
		for (const [locale, route, heading, censusRe, spaRe, missingRemoved] of [
			[
				"de",
				"/methode/",
				"Beträge je Einwohnerin und Einwohner",
				/Zensus 2022[\s\S]*Zensus 2011|Zensus 2011[\s\S]*Zensus 2022/,
				/Kurort[\s\S]*Zweitwohnungen/,
				"Beträge je Einwohnerin und Einwohner",
			],
			[
				"en",
				"/en/method/",
				"Figures per resident",
				/2022 census[\s\S]*2011 census|2011 census[\s\S]*2022 census/i,
				/spa town[\s\S]*second homes/i,
				"figures per resident",
			],
		]) {
			const html = await readFile(routeToDistFile(distWith, route), "utf8");
			const secMatch = html.match(/<section\b[^>]*data-method-section="per-capita"[^>]*>([\s\S]*?)<\/section>/i);
			assert.ok(secMatch, `${route}: missing per-capita method section`);
			const secText = stripTags(secMatch[1]);
			assert.ok(secText.includes(heading), `${route}: method section heading`);
			assert.match(
				secText,
				/31\.\s*Dezember|31 December/,
				`${route}: method section must explain 31 Dec of prior year`,
			);
			assert.match(secText, censusRe, `${route}: method section must explain 2022 vs 2011 census break`);
			assert.match(secText, spaRe, `${route}: method section must explain spa town with second homes`);
			assert.doesNotMatch(
				secText,
				/\breference_date\b|\bBEVOELKERUNG_API_DIR\b|\bsha256\b|\bofficial_url\b|\bbasis\b/i,
				`${route}: method section must use plain language with no technical field names`,
			);

			const missingMatch = html.match(/<section\b[^>]*data-method-section="missing"[^>]*>([\s\S]*?)<\/section>/i);
			assert.ok(missingMatch, `${route}: missing 'What is still missing' section`);
			assert.equal(
				stripTags(missingMatch[1]).includes(missingRemoved),
				false,
				`${route}: 'What is still missing' must drop "${missingRemoved}" when population is loaded`,
			);
			assert.ok(
				html.includes(locale === "de" ? "/glossar/#einwohner-amtlich" : "/en/glossary/#einwohner-amtlich"),
				`${route}: must link #einwohner-amtlich in glossary notes`,
			);
		}

		// 3. Data page (/daten/ and /en/data/): planning year 2027 marked (Req 5) + population release (Req 6).
		for (const [locale, route] of [
			["de", "/daten/"],
			["en", "/en/data/"],
		]) {
			const html = await readFile(routeToDistFile(distWith, route), "utf8");

			// Req 5 & Review 1 L6: Planning year 2027 in fiscal-years table uses newest official number (10,300 -> 2,019 EUR)
			// with a mark, and the column header explicitly states that expenses are divided.
			const fyTable = html.match(/<table\b[^>]*data-fiscal-years-table[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "";
			const fyThead = fyTable.match(/<thead[^>]*>([\s\S]*?)<\/thead>/i)?.[1] ?? "";
			const expectedColHeader = locale === "de" ? "Ausgaben je Einwohnerin und Einwohner" : "Expenses per resident";
			assert.ok(
				stripTags(fyThead).includes(expectedColHeader),
				`${route}: fiscal-years table header must say "${expectedColHeader}" (got: ${stripTags(fyThead)})`,
			);
			const row2027 = fyTable.match(/<tr\b[^>]*data-fiscal-year="2027"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			assert.ok(row2027.length > 0, `${route}: missing 2027 planning row in fiscal-years table`);
			assert.ok(
				locale === "de" ? row2027.includes(`2.019${NBSP}€`) : row2027.includes("€2,019"),
				`${route}: 2027 planning row must show per-resident expenses from newest official count`,
			);
			assert.match(row2027, /data-planning-pop-mark/, `${route}: 2027 planning row must carry planning mark`);
			const row2026 = fyTable.match(/<tr\b[^>]*data-fiscal-year="2026"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			assert.doesNotMatch(
				row2026,
				/data-planning-pop-mark/,
				`${route}: non-planning 2026 row must not carry planning mark`,
			);
			assert.match(html, /data-planning-pop-legend/, `${route}: must explain the planning mark below the table`);

			// hh-web-order Req 10 (negative case): on the complete fixture (2023..2026 all have exact
			// 31 Dec prior-year counts; only planning year 2027 uses newest available), /daten/ and
			// /en/data/ must NOT say "fehlt dieser Tag" / "where that day is absent".
			assert.equal(
				html.includes(locale === "de" ? "fehlt dieser Tag" : "where that day is absent"),
				false,
				`${route}: complete fixture must not say fallback wording when only planning year uses newest count`,
			);
			// Standard fixture's budget years (2023..2027) all resolve to Zensus 2022 denominators -> no census break note.
			assert.doesNotMatch(
				html,
				/data-census-break-note/,
				`${route}: single-basis series must not show census-break note`,
			);

			// Req 6: Population release section with label, licence, manifest files under /daten/bevoelkerung/{label}/, and frozen API answers.
			const popSection = html.match(/<section\b[^>]*data-population-release[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
			assert.ok(popSection.length > 0, `${route}: missing data-population-release section`);
			assert.ok(popSection.includes("2026-01-20.1"), `${route}: must show population release label`);
			assert.ok(popSection.includes("DL-DE-BY-2.0"), `${route}: must show population licence`);
			assert.ok(popSection.includes("Statistisches Landesamt Musterland"), `${route}: must show population publisher`);
			assert.ok(
				popSection.includes("https://example.invalid/musterland/bevoelkerung"),
				`${route}: must link publisher page`,
			);

			const popFileLinks = [
				...popSection.matchAll(/<a\b[^>]*href="([^"]+)"[^>]*data-population-file-link[^>]*>/gi),
			].map((m) => m[1]);
			assert.deepEqual(
				popFileLinks,
				[
					"/daten/bevoelkerung/2026-01-20.1/population.csv",
					"/daten/bevoelkerung/2026-01-20.1/datapackage.json",
					"/daten/bevoelkerung/2026-01-20.1/manifest.json",
					"/daten/bevoelkerung/2026-01-20.1/LICENSE.txt",
				],
				`${route}: population release files must match manifest.json under /daten/bevoelkerung/{label}/`,
			);
			assert.equal(
				popSection.includes("population.parquet"),
				false,
				`${route}: must not invent population.parquet when absent from manifest`,
			);

			const popApiLinks = [...popSection.matchAll(/<a\b[^>]*href="([^"]+)"[^>]*data-population-api-link[^>]*>/gi)].map(
				(m) => m[1],
			);
			assert.equal(popApiLinks.length, 2, `${route}: must list both frozen population API endpoints`);
			assert.ok(
				popApiLinks[0].endsWith("/daten/bevoelkerung/2026-01-20.1/api/v1/population.json"),
				`${route}: first population API link`,
			);
			assert.ok(
				popApiLinks[1].endsWith("/daten/bevoelkerung/2026-01-20.1/api/v1/population/999990000000.json"),
				`${route}: second population API link`,
			);

			// Unique accessible link names for different hrefs on /daten/ (budget vs population manifest.json / LICENSE.txt).
			const nameToHref = new Map();
			for (const m of html.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)) {
				if (/\baria-hidden="true"/i.test(m[1])) continue;
				const href = m[1].match(/\bhref="([^"]+)"/i)?.[1];
				if (!href) continue;
				const ariaLabel = m[1].match(/\baria-label="([^"]+)"/i)?.[1]?.trim();
				const name = (ariaLabel ?? stripTags(m[2])).trim();
				if (!name) continue;
				const prev = nameToHref.get(name);
				if (prev !== undefined) {
					assert.equal(prev, href, `${route}: duplicate link accessible name "${name}" ("${prev}" vs "${href}")`);
				} else {
					nameToHref.set(name, href);
				}
			}
		}

		// 4. /llms.txt names the population release, licence, manifest files and frozen API URLs.
		const llmsTxt = await readFile(path.join(distWith, "llms.txt"), "utf8");
		assert.ok(llmsTxt.includes("2026-01-20.1"), "llms.txt must include population release label");
		assert.ok(llmsTxt.includes("DL-DE-BY-2.0"), "llms.txt must include population licence");
		assert.ok(llmsTxt.includes("Statistisches Landesamt Musterland"), "llms.txt must include population publisher");
		assert.ok(
			llmsTxt.includes("/daten/bevoelkerung/2026-01-20.1/population.csv"),
			"llms.txt must list population manifest files",
		);
		assert.ok(
			llmsTxt.includes("/daten/bevoelkerung/2026-01-20.1/api/v1/population.json"),
			"llms.txt must list population API list endpoint",
		);
		assert.ok(
			llmsTxt.includes("/daten/bevoelkerung/2026-01-20.1/api/v1/population/999990000000.json"),
			"llms.txt must list population API area endpoint",
		);
		assert.equal(
			llmsTxt.includes("population.parquet"),
			false,
			"llms.txt must not invent population.parquet when absent from manifest",
		);

		// 5. Bare population API dir WITHOUT manifest.json invents no population file links on Data or llms.txt.
		const barePopApi = path.join(tmpBase, "bare-pop/api");
		await cp(popFixtureApiRoot, barePopApi, { recursive: true });
		const distBare = path.join(tmpBase, "dist-bare");
		const resBare = runAstroBuild(fixtureApiRoot, distBare, barePopApi);
		assert.equal(resBare.status, 0, `bare population build failed:\n${resBare.stdout}\n${resBare.stderr}`);
		const bareData = await readFile(routeToDistFile(distBare, "/daten/"), "utf8");
		assert.doesNotMatch(
			bareData,
			/data-population-file-link/,
			"without manifest.json, Data must invent no population files",
		);
		const bareLlms = await readFile(path.join(distBare, "llms.txt"), "utf8");
		assert.equal(
			bareLlms.includes("/daten/bevoelkerung/2026-01-20.1/population.csv"),
			false,
			"without manifest.json, llms.txt must invent no population files",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("no Astro or Svelte component under src/components/ imports a catalogue or a formatter", async () => {
	const componentsDir = path.join(pkgRoot, "src/components");
	const entries = await readdir(componentsDir);
	for (const file of entries) {
		if (!/\.(astro|svelte)$/.test(file)) continue;
		const source = await readFile(path.join(componentsDir, file), "utf8");
		assert.doesNotMatch(
			source,
			/from\s+["'][^"']*(?:\/copy\/|\/format)/,
			`${file} must not import a catalogue or a formatter`,
		);
	}
	for (const file of ["PerCapitaNote.astro", "OverviewUnitScript.astro"]) {
		const source = await readFile(path.join(componentsDir, file), "utf8");
		assert.doesNotMatch(source, /from\s+["'][^"']*(?:copy|i18n|format)/, `${file} must not import copy/i18n/format`);
	}
});

test("Req 4 (combined accounts + population): Method removes both from missing and year page uses actual accounts totals", async () => {
	const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-percap-acc-"));
	try {
		const distDir = path.join(tmpBase, "dist");
		const res = runAstroBuild(accountsApiRoot, distDir, popFixtureApiRoot);
		assert.equal(res.status, 0, `accounts + population build failed:\n${res.stdout}\n${res.stderr}`);

		const deMethod = await readFile(routeToDistFile(distDir, "/methode/"), "utf8");
		const deMissing = deMethod.match(/data-method-section="missing"[\s\S]*?<\/section>/i)?.[0] ?? "";
		assert.doesNotMatch(deMissing, /Jahresabschlüsse/, "DE missing must drop annual accounts when present");
		assert.doesNotMatch(deMissing, /Einwohnerinnen und Einwohner/, "DE missing must drop per-resident when present");

		const enMethod = await readFile(routeToDistFile(distDir, "/en/method/"), "utf8");
		const enMissing = enMethod.match(/data-method-section="missing"[\s\S]*?<\/section>/i)?.[0] ?? "";
		assert.doesNotMatch(enMissing, /annual accounts/i, "EN missing must drop annual accounts when present");
		assert.doesNotMatch(enMissing, /per resident/i, "EN missing must drop per-resident when present");

		const de2024 = await readFile(routeToDistFile(distDir, "/2024/"), "utf8");
		assert.match(de2024, /data-per-capita/, "accounts year page must render per-resident figures");
		assert.match(de2024, /data-per-capita-note/, "accounts year page must render attribution sentence");
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("docs/ideas/haushalt-portal.md documents per-resident rules in rule 7 and views table", async () => {
	const repoRoot = path.resolve(pkgRoot, "../..");
	const doc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	const norm = (s) => s.replace(/\s+/g, " ");

	const rule7 = norm(doc.split("\n7. ")[1]?.split("\n8. ")[0] ?? "");
	assert.match(rule7, /31 December of the year before/i, "rule 7 must name 31 December of the year before");
	assert.match(rule7, /\?je=einwohner/, "rule 7 must name ?je=einwohner");
	assert.match(rule7, /\?per=resident/, "rule 7 must name ?per=resident");
	assert.match(rule7, /DL-DE-BY-2\.0/, "rule 7 must name DL-DE-BY-2.0");
	assert.match(rule7, /unit pages/i, "rule 7 must state per-resident is omitted on unit pages");

	const views = doc.split("## The views")[1]?.split("## ")[0] ?? "";
	assert.match(views, /bevoelkerung|population/i, "views table must mention population release on Data");
	assert.match(views, /\?je=einwohner/, "views table must mention overview per-resident switch");
});

test("hh-web-order Req 9: multi-year per-resident views state the census break when a series crosses Zensus 2011 -> Zensus 2022", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-percap-census-"));

	try {
		// Copy the fixture and add a 2022 fiscal year (resolves to 2021-12-31, basis "Zensus 2011")
		// alongside 2023..2026 (2022-12-31..2025-12-31, basis "Zensus 2022") so multi-year per-resident
		// series genuinely cross the fixture's Zensus 2011 -> Zensus 2022 transition.
		const apiDir = path.join(tmpBase, "api");
		await cp(fixtureApiRoot, apiDir, { recursive: true });
		const budgetPath = path.join(apiDir, "v1/budget/999990000000.json");
		const plan2025Path = path.join(apiDir, "v1/budget/999990000000/plans/2025.json");
		const task2025Path = path.join(apiDir, "v1/budget/999990000000/plans/2025/lenses/task.json");
		const budget = JSON.parse(await readFile(budgetPath, "utf8"));
		const plan2025 = JSON.parse(await readFile(plan2025Path, "utf8"));
		const task2025 = JSON.parse(await readFile(task2025Path, "utf8"));

		const total2022 = {
			fiscal_year: 2022,
			role: "actual",
			income: 14_800_000,
			expenses: 14_300_000,
			result: 500_000,
		};
		plan2025.totals.unshift(total2022);
		budget.plans.find((p) => p.plan_year === 2025).totals.unshift(total2022);
		budget.years.unshift({
			fiscal_year: 2022,
			status: "actual",
			best: { plan_year: 2025, role: "actual", totals: total2022 },
			planned: null,
			accounts: null,
		});
		for (const node of task2025.nodes) {
			const ref = node.figures[0];
			node.figures.unshift({ ...ref, fiscal_year: 2022, role: "actual" });
		}
		await writeFile(budgetPath, JSON.stringify(budget, null, 2));
		await writeFile(plan2025Path, JSON.stringify(plan2025, null, 2));
		await writeFile(task2025Path, JSON.stringify(task2025, null, 2));
		const inc2023Path = path.join(apiDir, "v1/budget/999990000000/income/2023.json");
		const inc2022 = JSON.parse(await readFile(inc2023Path, "utf8"));
		inc2022.fiscal_year = 2022;
		await writeFile(path.join(apiDir, "v1/budget/999990000000/income/2022.json"), JSON.stringify(inc2022, null, 2));

		await enrichApiDir(apiDir);
		const distDir = path.join(tmpBase, "dist");
		const res = runAstroBuild(apiDir, distDir, popFixtureApiRoot);
		assert.equal(res.status, 0, `census-break build failed:\n${res.stdout}\n${res.stderr}`);

		for (const [locale, route] of [
			["de", "/"],
			["en", "/en/"],
			["de", "/verlauf/aufgabe/"],
			["en", "/en/trend/task/"],
			["de", "/daten/"],
			["en", "/en/data/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const breakMatch = html.match(/<p\b[^>]*data-census-break-note[^>]*>([\s\S]*?)<\/p>/i);
			assert.ok(
				breakMatch,
				`${route}: multi-year per-resident view crossing Zensus 2011 -> 2022 must render census-break note`,
			);
			const text = stripTags(breakMatch[1]);
			assert.ok(
				text.includes("Zensus 2011 → Zensus 2022"),
				`${route}: census-break note must name "Zensus 2011 → Zensus 2022" (got "${text}")`,
			);
			if (locale === "en") {
				assert.match(
					breakMatch[1],
					/lang="de"/,
					`${route}: English census-break note must mark German census labels lang="de"`,
				);
			}
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
