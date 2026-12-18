// Tests for Requirement 6 (data page, frozen API addresses, release manifest,
// held-back counts on Method page, F12 held-back notice on level/unit pages,
// ux1 L1 LICENSE.txt description, and F3 .dataset-link underline).

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { access, cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import astroConfig from "../astro.config.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");
const siteOrigin = new URL(astroConfig.site).origin;

function runAstroBuild(apiDir, outDir) {
	const res = spawnSync(astroBin, ["build", "--outDir", outDir], {
		cwd: pkgRoot,
		env: { ...process.env, ASTRO_TELEMETRY_DISABLED: "1", HAUSHALT_API_DIR: apiDir },
		encoding: "utf8",
	});
	assert.equal(res.status, 0, `astro build failed:\n${res.stdout}\n${res.stderr}`);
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

test("Requirement 6: frozen API links resolve on every page, data page shows ARS and honest copy, method page reads held-back counts dynamically, and F12 appears on held-back plans", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-req6-fixture-"));
	try {
		runAstroBuild(fixtureApiRoot, distDir);
		const releaseLabel = "2026-01-15.1";
		const apiPrefix = `/daten/${releaseLabel}/api/`;

		// 1. Every data-frozen-api-link across ALL built HTML pages must resolve to a real JSON file in fixtureApiRoot
		//    and display a full https:// URL without template placeholders.
		const allFiles = await collectFiles(distDir);
		const htmlFiles = allFiles.filter((f) => f.endsWith(".html"));
		let frozenLinkCount = 0;
		for (const rel of htmlFiles) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			for (const m of html.matchAll(/<a\b[^>]*href="([^"]+)"[^>]*data-frozen-api-link[^>]*>([\s\S]*?)<\/a>/gi)) {
				frozenLinkCount += 1;
				const href = m[1];
				const text = m[2].replace(/<[^>]+>/g, "").trim();
				let parsed;
				try {
					parsed = new URL(href);
				} catch {
					assert.fail(`${rel}: Review 1 L3 — frozen API link href must be a full URL with host (got "${href}")`);
				}
				assert.equal(parsed.origin, siteOrigin, `${rel}: Review 1 L3 — frozen API link origin must equal site origin`);
				assert.ok(
					parsed.pathname.startsWith(apiPrefix),
					`${rel}: frozen link pathname must start with ${apiPrefix} (got ${parsed.pathname})`,
				);
				assert.ok(parsed.pathname.endsWith(".json"), `${rel}: frozen link pathname must end with .json (got ${href})`);
				assert.equal(text, href, `${rel}: visible URL text must match full href`);
				assert.doesNotMatch(text, /\{[^}]+\}/, `${rel}: must contain no template placeholders`);
				await access(path.join(fixtureApiRoot, parsed.pathname.slice(apiPrefix.length)));
			}
		}
		assert.ok(
			frozenLinkCount > 50,
			`Expected frozen API links across data, level and unit pages, got ${frozenLinkCount}`,
		);

		// 2. Data pages (/daten/ and /en/data/): ARS shown, base 5 files only (no Parquet without manifest),
		//    no template paths, frozen/no-server + amounts.csv notes, LICENSE.txt honest wording, .dataset-link underlined.
		for (const [locale, rel] of [
			["de", "daten/index.html"],
			["en", "en/data/index.html"],
		]) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			assert.match(html, /data-ars[^>]*>999990000000</, `${rel}: must display municipality ARS`);
			assert.doesNotMatch(html, /\{(?:ars|plan_year|lens|slug)\}/, `${rel}: must contain no template placeholders`);
			assert.doesNotMatch(html, /<code>\/v1\//, `${rel}: must not print unserved /v1/ paths`);
			assert.doesNotMatch(html, /amounts\.parquet/i, `${rel}: must not announce Parquet without manifest`);
			assert.doesNotMatch(html, /Vollständiger Lizenztext|Full text of the data licence/i, `${rel}: ux1 L1`);
			assert.ok(
				html.includes(locale === "de" ? "Lizenzhinweis" : "Licence notice"),
				`${rel}: LICENSE.txt must describe a licence notice`,
			);
			assert.ok(html.includes("amounts.csv"), `${rel}: must mention amounts.csv`);
			assert.match(
				html,
				locale === "de" ? /eingefroren[\s\S]*noch nicht/i : /frozen per release[\s\S]*no API server runs yet/i,
				`${rel}: must state files are frozen and no server runs yet`,
			);
			assert.match(
				html,
				locale === "de" ? /Suche und Filterung[\s\S]*amounts\.csv/i : /Searching and filtering[\s\S]*amounts\.csv/i,
				`${rel}: must state search/filtering comes later and amounts.csv holds every amount`,
			);
			// All 6 frozen API endpoints present on Data page.
			const dataApiLinks = [...html.matchAll(/data-frozen-api-link/g)];
			assert.equal(dataApiLinks.length, 6, `${rel}: expected all 6 concrete frozen API links`);
		}

		// F3: .dataset-link is underlined in built CSS.
		const cssFiles = allFiles.filter((f) => f.endsWith(".css"));
		const allCss = [
			...(await Promise.all(cssFiles.map((f) => readFile(path.join(distDir, f), "utf8")))),
			...(await Promise.all(
				["daten/index.html", "en/data/index.html"].map((f) => readFile(path.join(distDir, f), "utf8")),
			)),
		].join("\n");
		assert.match(
			allCss,
			/\.dataset-link[^{]*\{[^}]*text-decoration-line\s*:\s*underline/i,
			"F3: .dataset-link must be underlined",
		);

		// 3. Method pages (/methode/ and /en/method/): name corrections.toml and dynamic held_back counts.
		for (const [locale, rel] of [
			["de", "methode/index.html"],
			["en", "en/method/index.html"],
		]) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			assert.ok(html.includes("corrections.toml"), `${rel}: must name corrections.toml`);
			assert.match(html, /data-method-held-back/, `${rel}: missing dynamic held-back section`);
			assert.ok(
				html.includes(
					locale === "de" ? "Haushaltsplan 2026: 1 Tabelle zurückgehalten" : "Budget plan 2026: 1 table held back",
				),
				`${rel}: must show dynamic held_back=1 for plan 2026`,
			);
			assert.ok(
				html.includes(
					locale === "de" ? "Haushaltsplan 2025: 0 Tabellen zurückgehalten" : "Budget plan 2025: 0 tables held back",
				),
				`${rel}: must show dynamic held_back=0 for plan 2025`,
			);
			// The held-back tables are named by unit and statement, where the release names them.
			const unitsList = html.match(/data-method-held-back-units[^>]*>([\s\S]*?)<\/ul>/)?.[1] ?? "";
			assert.ok(unitsList.includes("Wahlen und Statistik"), `${rel}: must name the held-back unit`);
			assert.ok(
				unitsList.includes(locale === "de" ? "Teilfinanzplan" : "Partial financial plan"),
				`${rel}: must name the held-back statement`,
			);
			assert.ok(!html.includes("[[hold_back]]"), `${rel}: no configuration syntax on a page for readers`);
		}

		// 4. F12: held-back notice on level & unit pages when plan has held_back > 0, absent when held_back === 0.
		for (const rel of ["2026/index.html", "2026/einheit/produktbudget-11101/index.html", "en/2026/index.html"]) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			assert.match(html, /data-source-held-back/, `${rel}: F12 — plan 2026 (held_back=1) must show held-back notice`);
		}
		for (const rel of ["2025/index.html", "2025/einheit/produktbudget-11101/index.html", "en/2025/index.html"]) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			assert.doesNotMatch(
				html,
				/data-source-held-back/,
				`${rel}: F12 — plan 2025 (held_back=0) must not show held-back notice`,
			);
		}
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});

test("Requirement 6 (manifest): Data page reads manifest.json when present and links every actual release file without announcing absent formats", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-req6-manifest-"));
	const releaseDir = path.join(tmpBase, "release");
	const apiDir = path.join(releaseDir, "api");
	const distWithParquet = path.join(tmpBase, "dist-parquet");
	const distCsvOnly = path.join(tmpBase, "dist-csv-only");

	try {
		await cp(fixtureApiRoot, apiDir, { recursive: true });
		const filesWithParquet = [
			"LICENSE.txt",
			"amounts.csv",
			"amounts.parquet",
			"datapackage.json",
			"documents.csv",
			"units.csv",
		];
		for (const f of filesWithParquet) {
			await writeFile(path.join(releaseDir, f), "placeholder\n", "utf8");
		}
		await writeFile(
			path.join(releaseDir, "manifest.json"),
			JSON.stringify({
				dataset: "haushalt",
				release: "2026-01-15.1",
				files: filesWithParquet.map((p) => ({ path: p, bytes: 12, sha256: "0".repeat(64) })),
			}),
			"utf8",
		);

		runAstroBuild(apiDir, distWithParquet);
		for (const rel of ["daten/index.html", "en/data/index.html"]) {
			const html = await readFile(path.join(distWithParquet, rel), "utf8");
			const links = [...html.matchAll(/<a\b[^>]*href="([^"]+)"[^>]*data-dataset-file-link[^>]*>/gi)].map((m) => m[1]);
			assert.equal(links.length, 7, `${rel}: must link all 6 manifest files + manifest.json`);
			for (const href of links) {
				const prefix = "/daten/2026-01-15.1/";
				assert.ok(href.startsWith(prefix), `${rel}: unexpected dataset href ${href}`);
				await access(path.join(releaseDir, href.slice(prefix.length)));
			}
			assert.ok(html.includes("amounts.parquet"), `${rel}: manifest listing Parquet must link amounts.parquet`);
			assert.ok(html.includes("datapackage.json"), `${rel}: manifest listing datapackage.json must link it`);
		}

		// Now rewrite manifest.json WITHOUT Parquet and rebuild: Parquet must disappear!
		const filesCsvOnly = ["LICENSE.txt", "amounts.csv", "documents.csv", "units.csv"];
		await writeFile(
			path.join(releaseDir, "manifest.json"),
			JSON.stringify({
				dataset: "haushalt",
				release: "2026-01-15.1",
				files: filesCsvOnly.map((p) => ({ path: p, bytes: 12, sha256: "0".repeat(64) })),
			}),
			"utf8",
		);
		runAstroBuild(apiDir, distCsvOnly);
		for (const rel of ["daten/index.html", "en/data/index.html"]) {
			const html = await readFile(path.join(distCsvOnly, rel), "utf8");
			const links = [...html.matchAll(/<a\b[^>]*href="([^"]+)"[^>]*data-dataset-file-link[^>]*>/gi)].map((m) => m[1]);
			assert.equal(links.length, 5, `${rel}: CSV-only manifest must link 4 files + manifest.json`);
			assert.equal(
				html.includes("amounts.parquet"),
				false,
				`${rel}: must never announce Parquet when absent from manifest`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 1 L4: build without manifest.json beside HAUSHALT_API_DIR invents no release file names", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-req6-no-manifest-"));
	const apiDir = path.join(tmpBase, "bare", "api");
	const distDir = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiRoot, apiDir, { recursive: true });
		// Deliberately place NO manifest.json beside apiDir.
		runAstroBuild(apiDir, distDir);

		for (const rel of ["daten/index.html", "en/data/index.html"]) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			const links = [...html.matchAll(/<a\b[^>]*data-dataset-file-link[^>]*>/gi)];
			assert.equal(links.length, 0, `${rel}: without manifest.json, Data page must invent no dataset file links`);
			const jsonLdMatch = html.match(/<script\b[^>]*type="application\/ld\+json"[^>]*>([\s\S]*?)<\/script>/i);
			assert.ok(jsonLdMatch, `${rel}: missing JSON-LD`);
			const dataset = JSON.parse(jsonLdMatch[1]);
			assert.deepEqual(dataset.distribution, [], `${rel}: without manifest.json, JSON-LD distribution must be empty`);
		}

		const llmsTxt = await readFile(path.join(distDir, "llms.txt"), "utf8");
		const fileUrls = [...llmsTxt.matchAll(/https:\/\/[^\s)>]+\/daten\/2026-01-15\.1\/(?!api\/)[^\s)>]+/g)].map(
			(m) => m[0],
		);
		assert.deepEqual(fileUrls, [], `llms.txt must invent no release file URLs without manifest.json (got ${fileUrls})`);

		// Review 2 L7: no built page (including its footer) may link a /daten/<label>/<file> release file without a manifest.
		const allHtml = (await collectFiles(distDir)).filter((f) => f.endsWith(".html"));
		for (const rel of allHtml) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			const releaseFileLinks = [
				...html.matchAll(/<a\b[^>]*href="([^"]*\/daten\/2026-01-15\.1\/(?!api\/)[^"]+)"[^>]*>/gi),
			].map((m) => m[1]);
			assert.deepEqual(
				releaseFileLinks,
				[],
				`${rel}: Review 2 L7 — without manifest.json, page must not link any release file (got ${JSON.stringify(releaseFileLinks)})`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 2 L4: Method page aggregates held_back counts per plan year when a plan has multiple documents", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-r2-l4-method-"));
	const apiDir = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiRoot, apiDir, { recursive: true });
		const docsPath = path.join(apiDir, "v1/budget/999990000000/documents.json");
		const docsJson = JSON.parse(await readFile(docsPath, "utf8"));
		const doc2026 = docsJson.documents.find((d) => d.plan_year === 2026);
		assert.ok(doc2026, "fixture must contain 2026 document");
		docsJson.documents.push({
			...doc2026,
			kind: "supplement",
			title: "1. Nachtragshaushaltsplan 2026",
			sha256: "b".repeat(64),
			tables: 5,
			held_back: 2,
		});
		await writeFile(docsPath, JSON.stringify(docsJson, null, 2), "utf8");

		runAstroBuild(apiDir, distDir);

		const expectedHeldBack = doc2026.held_back + 2;
		const expectedTables = doc2026.tables + 5;
		for (const [locale, rel] of [
			["de", "methode/index.html"],
			["en", "en/method/index.html"],
		]) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			const section = html.match(/<section\b[^>]*data-method-held-back[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
			const items = [...section.matchAll(/<li\b[^>]*>([\s\S]*?)<\/li>/gi)].map((m) =>
				m[1]
					.replace(/<[^>]+>/g, "")
					.replace(/\s+/g, " ")
					.trim(),
			);
			const items2026 = items.filter((line) => line.includes("2026"));
			assert.equal(
				items2026.length,
				1,
				`${locale} L4: expected strictly one aggregated line for plan 2026 (got ${JSON.stringify(items2026)})`,
			);
			assert.ok(
				items2026[0].includes(String(expectedHeldBack)) && items2026[0].includes(String(expectedTables)),
				`${locale} L4: 2026 line must sum held_back=${expectedHeldBack} and tables=${expectedTables} (got "${items2026[0]}")`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Data page links /openapi.yaml and /llms.txt with descriptions and states address stability", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-data-machine-links-"));
	try {
		runAstroBuild(fixtureApiRoot, distDir);
		for (const [locale, rel] of [
			["de", "daten/index.html"],
			["en", "en/data/index.html"],
		]) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			const links = [...html.matchAll(/<a\b[^>]*href="([^"]+)"[^>]*data-machine-link[^>]*>/gi)].map((m) => m[1]);
			assert.deepEqual(links, ["/openapi.yaml", "/llms.txt"], `${rel}: must link /openapi.yaml and /llms.txt`);
			await access(path.join(distDir, "openapi.yaml"));
			await access(path.join(distDir, "llms.txt"));
			assert.match(html, /data-api-stability-note/, `${rel}: must state release and API address stability`);
			assert.ok(html.includes("/v1/") && html.includes("/v2/"), `${rel}: stability note must name /v1/ and /v2/`);
			assert.ok(
				html.includes(locale === "de" ? "Lese-Schnittstelle" : "read API"),
				`${rel}: must describe /openapi.yaml in plain language`,
			);
			assert.ok(
				html.includes(locale === "de" ? "Programme" : "programs and agents"),
				`${rel}: must describe /llms.txt in plain language`,
			);
		}
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});
