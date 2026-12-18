// Built-site and behavioural verification for hh-web-percapita:
// Req 1: BEVOELKERUNG_API_DIR optional (unset = as today), fails naming area when absent
// Req 2: Denominator = 31 Dec prior year, fallback to newest earlier (naming day), never post-start
// Req 3: Level pages (root & every level), overview table & chart choice (?je=einwohner / ?per=resident
//        working without script via :target + progressive enhancement), trend column; NOT on unit pages
// Req 4: One attribution sentence wherever per-resident figures stand (day, count, publisher, DL-DE-BY-2.0)

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const popFixtureApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");
const NBSP = "\u00A0";

function runAstroBuild(apiDir, outDir, popApiDir) {
	const env = { ...process.env, ASTRO_TELEMETRY_DISABLED: "1", HAUSHALT_API_DIR: apiDir };
	if (popApiDir === undefined) {
		delete env.BEVOELKERUNG_API_DIR;
	} else {
		env.BEVOELKERUNG_API_DIR = popApiDir;
	}
	return spawnSync(astroBin, ["build", "--outDir", outDir], {
		cwd: pkgRoot,
		env,
		encoding: "utf8",
	});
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

		for (const route of ["/", "/en/", "/2026/", "/en/2026/", "/verlauf/aufgabe/", "/en/trend/task/"]) {
			const html = await readFile(routeToDistFile(distWithout, route), "utf8");
			assert.doesNotMatch(html, /data-per-capita/, `${route}: must have no per-capita elements when unset`);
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

		// 2. Unit pages (below a group) and table rows must NEVER carry per-resident figures.
		for (const unitRoute of [
			"/2026/einheit/produktbudget-11101/",
			"/2026/einheit/produktbudget-11202/",
			"/en/2026/unit/produktbudget-11101/",
		]) {
			const html = await readFile(routeToDistFile(distDir, unitRoute), "utf8");
			assert.doesNotMatch(html, /data-per-capita/, `${unitRoute}: unit page must have no per-capita figures`);
			assert.equal(
				html.includes("je Einwohnerin und Einwohner"),
				false,
				`${unitRoute}: must not show German per-resident label`,
			);
			assert.equal(html.includes("per resident"), false, `${unitRoute}: must not show English per-resident label`);
		}

		// 3. Overview page (/ and /en/): choice "gesamt | je Einwohnerin und Einwohner" / "total | per resident"
		//    with ?je=einwohner / ?per=resident links that work without script via :target.
		const allFiles = await collectFiles(distDir);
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

			// Both total and per-capita views exist in static HTML without JavaScript.
			assert.match(html, /data-overview-unit-view="total"/, `${route}: missing total view container`);
			const perCapView =
				html.match(
					/<div\b[^>]*data-overview-unit-view="per-capita"[^>]*>([\s\S]*?)<\/div>\s*(?=<p\b[^>]*class="years-trend-row)/i,
				)?.[1] ?? "";
			assert.ok(perCapView.length > 0, `${route}: missing per-capita view container`);
			assert.match(
				perCapView,
				/<figure\b[^>]*data-years-chart/,
				`${route}: per-capita view must include overview chart`,
			);
			assert.match(
				perCapView,
				/<table\b[^>]*data-overview-years-per-capita-table/,
				`${route}: per-capita view must include overview table`,
			);
			const row2026 = perCapView.match(/<tr\b[^>]*data-overview-year="2026"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			assert.ok(row2026.includes(expected2026), `${route}: per-capita table 2026 must show ${expected2026}`);
			assert.ok(
				row2026.includes(`title="${expected2026Title}"`),
				`${route}: per-capita table 2026 title must show ${expected2026Title}`,
			);
			assert.match(perCapView, /data-per-capita-note/, `${route}: per-capita view must carry attribution sentence`);
			assert.ok(perCapView.includes("DL-DE-BY-2.0"), `${route}: per-capita view must name DL-DE-BY-2.0`);
			assert.ok(
				perCapView.includes("Statistisches Landesamt Musterland"),
				`${route}: per-capita view must name publisher`,
			);
			assert.ok(
				locale === "de" ? perCapView.includes("31. Dezember 2025") : perCapView.includes("31 December 2025"),
				`${route}: per-capita view must name reference date`,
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

		// Overview per-capita table: 2026 names fallback date, 2024 shows dash (no figure).
		const deHome = await readFile(routeToDistFile(distDir, "/"), "utf8");
		const perCapTable =
			deHome.match(/<table\b[^>]*data-overview-years-per-capita-table[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "";
		const row2026 = perCapTable.match(/<tr\b[^>]*data-overview-year="2026"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
		assert.ok(row2026.includes("31. Dezember 2024"), "overview per-capita 2026 row must name fallback day");
		const row2024 = perCapTable.match(/<tr\b[^>]*data-overview-year="2024"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
		assert.equal(row2024.includes("€"), false, "overview per-capita 2024 row must not invent a figure from 2024-12-31");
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

	// Clicking per-capita switches to per-capita and updates URL to '/?je=einwohner'.
	linkPer._onClick({ preventDefault() {} });
	assert.equal(wrap.dataset.unitActive, "per-capita");
	assert.equal(replacedUrls[replacedUrls.length - 1], "/?je=einwohner");
});
