// Built-site verification for web/wahlen:
// - All expected DE & EN routes build cleanly, with bundled Geist fonts
// - Missing or invalid frozen API answer fails the build naming the file
// - preview.mjs --build-only builds cleanly from a folder
// - Every HTML page has unique landmarks, unique link names per href, canonical,
//   hreflang alternates, independence notice, 3 footer groups, and valid CSV links.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { parse as parseToml } from "smol-toml";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";

async function collectFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const out = [];
	for (const ent of entries) {
		const full = path.join(dir, ent.name);
		if (ent.isDirectory()) out.push(...(await collectFiles(full, baseDir)));
		else if (ent.isFile()) out.push(path.relative(baseDir, full).split(path.sep).join("/"));
	}
	return out.sort();
}

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&amp;", "&")
		.replaceAll("&quot;", '"')
		.replaceAll("&#39;", "'")
		.replace(/\s+/g, " ")
		.trim();
}

function accessibleText(innerHtml) {
	return stripTags(
		innerHtml
			.replace(/<span\b[^>]*\baria-hidden="true"[^>]*>[\s\S]*?<\/span>/gi, " ")
			.replace(/<svg\b[^>]*\baria-hidden="true"[^>]*>[\s\S]*?<\/svg>/gi, " "),
	);
}

test("built site emits every DE/EN page, bundles Geist fonts, and satisfies structural & a11y invariants", async () => {
	const distDir = ensureFixtureDist();
	const files = await collectFiles(distDir);

	// Fonts imported via src/shared/theme.css from web/haushalt must be bundled.
	assert.ok(
		files.some((f) => f.includes("geist-latin") && f.endsWith(".woff2")),
		"Expected bundled Geist woff2 font in dist/",
	);

	const expectedPages = [
		"index.html",
		"en/index.html",
		"wahlen/index.html",
		"en/elections/index.html",
		"wahl/bundestagswahl-2025/index.html",
		"en/election/bundestagswahl-2025/index.html",
		"wahl/bundestagswahl-2025/erststimme/index.html",
		"en/election/bundestagswahl-2025/first-vote/index.html",
		"wahl/gemeindewahl-2023/index.html",
		"en/election/gemeindewahl-2023/index.html",
		"wahl/europawahl-2024/index.html",
		"en/election/europawahl-2024/index.html",
		"wahl/bundestagswahl-2021/index.html",
		"en/election/bundestagswahl-2021/index.html",
		"wahl/bundestagswahl-2017/index.html",
		"en/election/bundestagswahl-2017/index.html",
		"orte/index.html",
		"en/places/index.html",
		"ort/oberdorf/index.html",
		"en/place/oberdorf/index.html",
		"ort/seefeld/index.html",
		"en/place/seefeld/index.html",
		"ort/erlenhagen-mitte/index.html",
		"en/place/erlenhagen-mitte/index.html",
		"verlauf/bundestag/index.html",
		"en/history/federal/index.html",
		"verlauf/bundestag/erststimme/index.html",
		"en/history/federal/first-vote/index.html",
		"verlauf/europa/index.html",
		"en/history/european/index.html",
		"verlauf/gemeinde/index.html",
		"en/history/municipal-council/index.html",
		"verlauf/wahlbeteiligung/index.html",
		"en/history/turnout/index.html",
		"gemeindevertretung/index.html",
		"en/municipal-council/index.html",
		"termine/index.html",
		"en/dates/index.html",
		"termine/wahlen.ics",
		"en/dates/elections.ics",
		"404.html",
	];
	for (const rel of expectedPages) {
		assert.ok(files.includes(rel), `Missing expected built page: ${rel}`);
	}
	for (const dropped of ["wahlen/bundestag/index.html", "en/elections/federal/index.html"]) {
		assert.equal(files.includes(dropped), false, `Dropped kind-filter page must not be emitted: ${dropped}`);
	}

	const htmlFiles = files.filter((f) => f.endsWith(".html"));
	for (const rel of htmlFiles) {
		const html = await readFile(path.join(distDir, rel), "utf8");

		// Independence notice & 3 footer groups on every page.
		assert.match(html, /data-independence-notice/, `${rel}: missing independence notice`);
		const footGroups = [...html.matchAll(/class="foot-group"/g)].length;
		assert.equal(footGroups, 3, `${rel}: expected 3 footer groups, got ${footGroups}`);
		assert.match(html, /impressum|legal-notice/i, `${rel}: missing imprint link`);
		assert.match(html, /datenschutz|privacy/i, `${rel}: missing privacy link`);

		// The header carries the 5 main entries: elections, places, history, council, dates.
		const headerHtml = html.match(/<header\b[\s\S]*?<\/header>/i)?.[0] ?? "";
		assert.match(headerHtml, /href="\/(?:en\/)?(?:wahlen|elections)\//i);
		assert.match(headerHtml, /href="\/(?:en\/)?(?:orte|places)\//i);
		assert.match(headerHtml, /href="\/(?:en\/)?(?:verlauf|history)\//i);
		assert.match(headerHtml, /href="\/(?:en\/)?(?:gemeindevertretung|municipal-council)\//i);
		assert.match(headerHtml, /href="\/(?:en\/)?(?:termine|dates)\//i);

		// Unique named landmarks.
		const seenLandmarks = new Set();
		for (const m of html.matchAll(/<(nav|aside|section)\b([^>]*)>/gi)) {
			const tag = m[1].toLowerCase();
			const ariaLabel = m[2].match(/\baria-label="([^"]+)"/i)?.[1]?.trim();
			if (!ariaLabel) continue;
			const key = `${tag}:${ariaLabel}`;
			assert.equal(seenLandmarks.has(key), false, `${rel}: duplicate <${tag}> landmark "${ariaLabel}"`);
			seenLandmarks.add(key);
		}

		// Unique link accessible names per href.
		const nameToHref = new Map();
		for (const m of html.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)) {
			const attrs = m[1];
			if (/\baria-hidden="true"/i.test(attrs)) continue;
			const href = attrs.match(/\bhref="([^"]+)"/i)?.[1];
			if (!href) continue;
			const name = (attrs.match(/\baria-label="([^"]+)"/i)?.[1] ?? accessibleText(m[2])).trim();
			if (!name) continue;
			const prev = nameToHref.get(name);
			if (prev !== undefined) {
				assert.equal(prev, href, `${rel}: duplicate link name "${name}" -> "${prev}" vs "${href}"`);
			} else {
				nameToHref.set(name, href);
			}
		}

		if (rel !== "404.html") {
			assert.match(html, /<link rel="canonical" href="https:\/\//, `${rel}: missing canonical link`);
			assert.match(html, /hreflang="de"/, `${rel}: missing DE hreflang`);
			assert.match(html, /hreflang="en"/, `${rel}: missing EN hreflang`);
			assert.match(html, /hreflang="x-default"/, `${rel}: missing x-default hreflang`);
			// Print meta carries URL without release label.
			const printMeta = html.match(/data-print-meta[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			assert.ok(
				printMeta.includes("https://") && !printMeta.includes("2026-03-01.1"),
				`${rel}: print meta must carry canonical URL without release label`,
			);
		}
	}

	// Verify CSV download on bundestagswahl-2025 decodes cleanly with yardstick, places, districts and both postal districts.
	const btw25Html = await readFile(path.join(distDir, "wahl/bundestagswahl-2025/index.html"), "utf8");
	const csvHref = btw25Html.match(/href="(data:text\/csv;charset=utf-8,[^"]+)"/)?.[1];
	assert.ok(csvHref, "Expected CSV data URI on bundestagswahl-2025");
	const csvText = decodeURIComponent(csvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.match(csvText, /Erlenhagen, Wahllokal/);
	assert.match(csvText, /Oberdorf/);
	assert.match(csvText, /Briefwahlbezirk I/);
	assert.match(csvText, /Briefwahlbezirk II/);
});

test("missing or invalid answer fails astro build naming the offending file", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-bad-api-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		await writeFile(
			path.join(apiDir, "v1/elections/039990001001/elections/europawahl-2024.json"),
			JSON.stringify({ broken: true }),
			"utf8",
		);
		const res = runWahlenBuild(apiDir, outDir);
		assert.notEqual(res.status, 0, "Expected astro build to fail on invalid answer");
		assert.match(
			`${res.stdout}\n${res.stderr}`,
			/europawahl-2024\.json/,
			"Build failure must name the invalid answer file",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("preview.mjs --build-only succeeds on fixture folder and fails cleanly on missing folder", () => {
	const okRes = spawnSync(
		process.execPath,
		[path.join(pkgRoot, "scripts/preview.mjs"), path.join(pkgRoot, "tests/fixture"), "--build-only"],
		{ cwd: pkgRoot, encoding: "utf8" },
	);
	assert.equal(okRes.status, 0, `preview.mjs --build-only failed:\n${okRes.stdout}\n${okRes.stderr}`);

	const badRes = spawnSync(
		process.execPath,
		[path.join(pkgRoot, "scripts/preview.mjs"), path.join(pkgRoot, "tests/nonexistent-folder"), "--build-only"],
		{ cwd: pkgRoot, encoding: "utf8" },
	);
	assert.notEqual(badRes.status, 0, "preview.mjs must fail on missing folder");
	assert.match(badRes.stderr, /does not exist/i);
});

test("H1: building with a real repository instance.toml uses the elections host, never the budget host", async () => {
	const instancesDir = path.resolve(pkgRoot, "../../instances");
	const entries = await readdir(instancesDir, { withFileTypes: true });
	const instDir = entries.find((e) => e.isDirectory());
	assert.ok(instDir, "Expected at least one instance under instances/");
	const instFile = path.join(instancesDir, instDir.name, "instance.toml");
	const instParsed = parseToml(await readFile(instFile, "utf8"));
	const realArs = String(instParsed.area?.ars ?? "");
	const budgetSite = String(instParsed.portal?.site ?? "").replace(/\/+$/, "");
	assert.match(realArs, /^[0-9]{12}$/);
	assert.ok(budgetSite.startsWith("https://"));

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-real-inst-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		// Re-key the entire fixture API directory (elections, places, history, turnout) to the real instance's ARS.
		const oldArs = "039990001001";
		const allFixtureFiles = await collectFiles(apiDir);
		for (const relFile of allFixtureFiles) {
			if (!relFile.endsWith(".json")) continue;
			const srcPath = path.join(apiDir, relFile);
			const raw = await readFile(srcPath, "utf8");
			const newRel = relFile.replaceAll(oldArs, realArs);
			const dstPath = path.join(apiDir, newRel);
			await mkdir(path.dirname(dstPath), { recursive: true });
			await writeFile(dstPath, raw.replaceAll(oldArs, realArs), "utf8");
			if (dstPath !== srcPath) await rm(srcPath);
		}
		await rm(path.join(apiDir, `v1/elections/${oldArs}`), { recursive: true, force: true });

		const res = runWahlenBuild(apiDir, outDir, { WAHLEN_INSTANCE_FILE: instFile });
		assert.equal(res.status, 0, `Build with real instance.toml failed:\n${res.stdout}\n${res.stderr}`);
		const wahlenHtml = await readFile(path.join(outDir, "wahlen/index.html"), "utf8");
		const canonical = wahlenHtml.match(/<link rel="canonical" href="([^"]+)"/)?.[1] ?? "";
		assert.ok(canonical.startsWith("https://"), "Expected canonical URL");
		assert.equal(
			canonical.startsWith(budgetSite),
			false,
			`Canonical "${canonical}" must not point at budget portal "${budgetSite}"`,
		);
		assert.doesNotMatch(wahlenHtml, /#haushalt"/, "Footer feedback link must not point to #haushalt");
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("M1 & L1: seats-only newest election and no-places elections omit false claims and offer seats CSV", async () => {
	// 1. Default fixture europawahl-2024 has no places (basis: all): must not claim districts/places exist.
	const defaultDist = ensureFixtureDist();
	const eu24Html = await readFile(path.join(defaultDist, "wahl/europawahl-2024/index.html"), "utf8");
	assert.doesNotMatch(
		eu24Html,
		/in den Wahlbezirken mitgezählt|Die Ortsteile stehen daher/,
		"europawahl-2024 (no places) must not claim districts or places are shown",
	);

	// 2. Temp fixture with a seats_only municipal election as the newest election (tests M1 and L1).
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-seats-only-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

		const catPath = path.join(apiDir, "v1/elections/039990001001.json");
		const cat = JSON.parse(await readFile(catPath, "utf8"));
		const seatsRef = {
			slug: "gemeindewahl-2026",
			kind: "municipal_council",
			date: "2026-05-10",
			round: 1,
			title: { de: "Gemeindewahl 2026", en: "Municipal council election 2026" },
			result_status: "final",
			coverage: "seats_only",
		};
		cat.elections.unshift(seatsRef);
		await writeFile(catPath, JSON.stringify(cat, null, 2), "utf8");

		const baseDetail = JSON.parse(
			await readFile(path.join(apiDir, "v1/elections/039990001001/elections/gemeindewahl-2023.json"), "utf8"),
		);
		const seatsOnlyDetail = {
			...baseDetail,
			election: seatsRef,
			previous: "bundestagswahl-2025",
			next: null,
			result: [],
			ballot_box_result: [],
			places: [],
			units: [],
		};
		await writeFile(
			path.join(apiDir, "v1/elections/039990001001/elections/gemeindewahl-2026.json"),
			JSON.stringify(seatsOnlyDetail, null, 2),
			"utf8",
		);

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Build with seats_only election failed:\n${res.stdout}\n${res.stderr}`);

		// L1: Start page must link the newest seats-only election and must not say no results exist.
		const startHtml = await readFile(path.join(outDir, "index.html"), "utf8");
		assert.doesNotMatch(
			startHtml,
			/noch keine Wahlergebnisse enthalten/,
			"Start page must not say no election results exist when newest election is seats_only",
		);
		assert.match(
			startHtml,
			/href="\/wahl\/gemeindewahl-2026\/"/,
			"Start page must link to the newest seats_only election",
		);

		// M1: Seats-only election page must not make false claims and must offer a seats CSV download.
		const seatsHtml = await readFile(path.join(outDir, "wahl/gemeindewahl-2026/index.html"), "utf8");
		assert.doesNotMatch(
			seatsHtml,
			/nur das Gesamtergebnis der Gemeinde/,
			"seats_only page must not claim a municipality vote total is shown",
		);
		assert.doesNotMatch(
			seatsHtml,
			/in den Wahlbezirken mitgezählt|Die Ortsteile stehen daher/,
			"seats_only page must not claim postal votes were counted in polling districts",
		);
		const csvHref = seatsHtml.match(/href="(data:text\/csv;charset=utf-8,[^"]+)"/)?.[1];
		assert.ok(csvHref, "seats_only page must offer a CSV download of the seats table");
		const csvText = decodeURIComponent(csvHref.slice("data:text/csv;charset=utf-8,".length));
		assert.match(csvText, /CDU/, "Seats CSV must contain party seat rows");
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("M2: mismatched election.slug, area.ars, or release.label fails build naming the file", async () => {
	const cases = [
		[
			"slug",
			(d) => {
				d.election.slug = "europawahl-2019";
			},
		],
		[
			"ars",
			(d) => {
				d.area.ars = "039990009999";
			},
		],
		[
			"release",
			(d) => {
				d.release.label = "2025-01-01.1";
			},
		],
	];
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });

	for (const [label, mutate] of cases) {
		const tmpBase = await mkdtemp(path.join(astroCache, `test-m2-${label}-`));
		const apiDir = path.join(tmpBase, "api");
		const outDir = path.join(tmpBase, "dist");
		try {
			await cp(fixtureApiDir, apiDir, { recursive: true });
			await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
			const detailPath = path.join(apiDir, "v1/elections/039990001001/elections/europawahl-2024.json");
			const detail = JSON.parse(await readFile(detailPath, "utf8"));
			mutate(detail);
			await writeFile(detailPath, JSON.stringify(detail, null, 2), "utf8");

			const res = runWahlenBuild(apiDir, outDir);
			assert.notEqual(res.status, 0, `Build must fail on mismatched ${label}`);
			assert.match(
				`${res.stdout}\n${res.stderr}`,
				/europawahl-2024\.json/,
				`Build failure for mismatched ${label} must name europawahl-2024.json`,
			);
		} finally {
			await rm(tmpBase, { recursive: true, force: true });
		}
	}
});

test("L2, L4 & copy refinements: year headings, truthful descriptions, single comparison banner and single leaving notice", async () => {
	const distDir = ensureFixtureDist();

	// P1 Req 3: /wahlen/ groups elections into one card per kind with year buttons (no filter pages).
	const wahlenHtml = await readFile(path.join(distDir, "wahlen/index.html"), "utf8");
	const kindCards = [...wahlenHtml.matchAll(/data-kind-card="([^"]+)"/g)].map((m) => m[1]);
	assert.deepEqual(
		kindCards,
		["federal", "european", "municipal_council"],
		"/wahlen/ must have one card per published kind",
	);
	assert.equal(wahlenHtml.includes("data-year-group"), false, "/wahlen/ must not use old per-year rows");

	// L4: Meta descriptions say only what the page actually holds.
	const homeHtml = await readFile(path.join(distDir, "index.html"), "utf8");
	const homeDesc = homeHtml.match(/<meta name="description" content="([^"]+)"/)?.[1] ?? "";
	assert.doesNotMatch(homeDesc, /Ergebnisse nach Orten/, "Start description must not promise places");

	const euDeHtml = await readFile(path.join(distDir, "wahl/europawahl-2024/index.html"), "utf8");
	const euDeDesc = euDeHtml.match(/<meta name="description" content="([^"]+)"/)?.[1] ?? "";
	assert.doesNotMatch(
		euDeDesc,
		/Ortsübersicht|nach Orten/,
		"No-places DE election description must not promise places",
	);

	const euEnHtml = await readFile(path.join(distDir, "en/election/europawahl-2024/index.html"), "utf8");
	const euEnDesc = euEnHtml.match(/<meta name="description" content="([^"]+)"/)?.[1] ?? "";
	assert.doesNotMatch(euEnDesc, /breakdown by place/i, "No-places EN election description must not promise places");

	// Picture refinements on bundestagswahl-2025:
	const btw25Html = await readFile(path.join(distDir, "wahl/bundestagswahl-2025/index.html"), "utf8");
	assert.match(
		btw25Html,
		/Ergebnis und Veränderung seit 2021/,
		"Comparison year named in the unified result card heading",
	);
	assert.doesNotMatch(
		btw25Html,
		/data-election-changes/,
		"Old duplicate gains/losses card must not exist beside unified party rows",
	);
	assert.doesNotMatch(
		btw25Html,
		/data-bar-comparison/,
		"Party rows must not repeat the old grey comparison line underneath",
	);
	assert.doesNotMatch(
		btw25Html,
		/\(ggü\. Bundestagswahl 2021\)/,
		"Party rows must not repeat (ggü. Bundestagswahl 2021)",
	);
	assert.match(btw25Html, /data-change-status="new"/, "New party row renders explicit new-party status");
	assert.match(btw25Html, /trat 2021 nicht an/, "New party row explains why directly on the row");
	assert.doesNotMatch(
		btw25Html,
		/data-uncompared-reasons[\s\S]*Trat bei der Bundestagswahl 2021 nicht an/,
		"Round 3 #10: plain new-party reason already stated by the row must not repeat below the rows",
	);

	const leavingMatches = [...btw25Html.matchAll(/Verlässt dieses Portal/g)].length;
	assert.equal(leavingMatches, 0, `Leaving-portal boilerplate must be dropped (P1 Req 6), got ${leavingMatches}`);
});

test("method notes stay accurate for places counted without_postal and ballot-box places lacking ballot_box_result", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-method-notes-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

		// Case A: bundestagswahl-2025 ballot-box places without ballot_box_result.
		const btwPath = path.join(apiDir, "v1/elections/039990001001/elections/bundestagswahl-2025.json");
		const btw = JSON.parse(await readFile(btwPath, "utf8"));
		btw.ballot_box_result = [];
		await writeFile(btwPath, JSON.stringify(btw, null, 2), "utf8");

		// Case B: gemeindewahl-2023 places counted without_postal.
		const gemPath = path.join(apiDir, "v1/elections/039990001001/elections/gemeindewahl-2023.json");
		const gem = JSON.parse(await readFile(gemPath, "utf8"));
		for (const c of gem.result) {
			c.turnout.basis = "without_postal";
			c.turnout.turnout_percent = null;
			c.turnout.ballot_box_percent = null;
		}
		for (const p of gem.places) {
			p.basis = "without_postal";
			for (const c of p.contests) {
				c.turnout.basis = "without_postal";
				c.turnout.turnout_percent = null;
				c.turnout.ballot_box_percent = null;
			}
		}
		for (const u of gem.units) {
			u.basis = "without_postal";
			for (const c of u.contests) {
				c.turnout.basis = "without_postal";
				c.turnout.turnout_percent = null;
				c.turnout.ballot_box_percent = null;
			}
		}
		await writeFile(gemPath, JSON.stringify(gem, null, 2), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Method-notes build failed:\n${res.stdout}\n${res.stderr}`);

		const btwHtml = await readFile(path.join(outDir, "wahl/bundestagswahl-2025/index.html"), "utf8");
		const btwMethod = btwHtml.match(/data-method-note[\s\S]*?<\/section>/)?.[0] ?? "";
		assert.doesNotMatch(
			btwMethod,
			/in den Wahlbezirken mitgezählt/,
			"Ballot-box places without ballot_box_result must not claim postal votes were counted in polling districts",
		);
		assert.match(btwMethod, /Briefwahlbezirken|Vergleichswert/i, "Must explain ballot-box places & missing yardstick");

		const gemHtml = await readFile(path.join(outDir, "wahl/gemeindewahl-2023/index.html"), "utf8");
		const gemMethod = gemHtml.match(/data-method-note[\s\S]*?<\/section>/)?.[0] ?? "";
		assert.doesNotMatch(
			gemMethod,
			/in den Wahlbezirken mitgezählt/,
			"Places counted without_postal must not claim postal votes were counted in polling districts",
		);
		assert.match(gemMethod, /keine Briefwahlstimmen/, "Must state source contains no postal votes");
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
