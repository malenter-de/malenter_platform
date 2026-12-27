// Built-site verification for /daten/, /methode/, /glossar/, /llms.txt,
// /en/llms.txt, /openapi.yaml, staged release files, glossary anchor integrity,
// footer reachability, and reader-facing election notes + summed valid votes.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, stat, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { parse as parseYaml } from "yaml";
import { TERM_PHRASES } from "../src/lib/terms.ts";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { decodeHtml } from "./helpers/council-dates-html.mjs";

const FIXTURE_ORIGIN = "https://wahlen.erlenhagen.example";

async function listHtmlFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const out = [];
	for (const ent of entries) {
		const full = path.join(dir, ent.name);
		if (ent.isDirectory()) out.push(...(await listHtmlFiles(full, baseDir)));
		else if (ent.isFile() && ent.name.endsWith(".html")) {
			out.push(path.relative(baseDir, full).split(path.sep).join("/"));
		}
	}
	return out.sort();
}

function extractPortalUrlPaths(text) {
	return [...text.matchAll(new RegExp(`${FIXTURE_ORIGIN.replaceAll(".", "\\.")}(/[^\\s)"',;<>]+)`, "g"))].map((m) =>
		m[1].replace(/[.,;:]+$/, ""),
	);
}

async function fileExists(filePath) {
	try {
		return (await stat(filePath)).isFile();
	} catch {
		return false;
	}
}

function resolveDistTarget(distDir, pathname) {
	const clean = pathname.replace(/^\/+/, "");
	if (clean === "" || clean.endsWith("/")) return path.join(distDir, clean, "index.html");
	return path.join(distDir, clean);
}

test("fixture build emits /daten/, /methode/, /glossar/, /llms.txt, /en/llms.txt, /openapi.yaml, and staged frozen API", async () => {
	const distDir = ensureFixtureDist();

	for (const rel of [
		"daten/index.html",
		"en/data/index.html",
		"methode/index.html",
		"en/method/index.html",
		"glossar/index.html",
		"en/glossary/index.html",
		"llms.txt",
		"en/llms.txt",
		"openapi.yaml",
		"daten/wahlen/2026-03-01.1/api/v1/elections.json",
		"daten/wahlen/2026-03-01.1/api/v1/elections/039990001001.json",
	]) {
		assert.equal(await fileExists(path.join(distDir, rel)), true, `Missing built artifact: ${rel}`);
	}

	// OpenAPI YAML is valid 3.1.0 and bound to this release's frozen API prefix.
	const openApiRaw = await readFile(path.join(distDir, "openapi.yaml"), "utf8");
	const openApi = parseYaml(openApiRaw);
	assert.equal(openApi.openapi, "3.1.0");
	assert.equal(openApi.servers[0].url, `${FIXTURE_ORIGIN}/daten/wahlen/2026-03-01.1/api`);

	// /daten/ and /en/data/ explain empty archive, link the release, give worked example, version, date, citation, and Dataset JSON-LD.
	for (const [rel, expectedTag] of [
		["daten/index.html", "wahlen-data-2026-03-01.1"],
		["en/data/index.html", "wahlen-data-2026-03-01.1"],
	]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		assert.match(html, /data-downloads-empty/, `${rel}: expected empty-archive notice`);
		assert.ok(html.includes(`/releases/tag/${expectedTag}`), `${rel}: must link release tag ${expectedTag}`);
		assert.match(html, /data-api-section/, `${rel}: missing API section`);
		assert.match(html, /data-worked-example/, `${rel}: missing worked example`);
		assert.match(
			html,
			/<p class="code-block mono"[^>]*>\s*<code[^>]*>curl -s (?:"|&quot;)/,
			`${rel}: worked example must render clean curl command inside .code-block`,
		);
		assert.match(html, /data-release-section/, `${rel}: missing release metadata`);
		assert.match(html, /data-cite-section/, `${rel}: missing citation section`);
		assert.ok(html.includes('href="/openapi.yaml"'), `${rel}: must link /openapi.yaml`);

		// L3: empty-archive page must not direct the reader to non-existent votes.csv / votes.parquet.
		assert.doesNotMatch(
			html,
			/\bvotes\.(?:csv|parquet)\b/,
			`${rel}: empty-archive data page must not direct reader to missing votes.csv/votes.parquet`,
		);

		// H1: every URL printed inside the suggested citation must resolve to a real file in dist/.
		const citeBlock = html.match(/<blockquote[^>]*data-cite-text[^>]*>([\s\S]*?)<\/blockquote>/)?.[1] ?? "";
		const citePaths = extractPortalUrlPaths(citeBlock);
		assert.ok(citePaths.length >= 1, `${rel}: citation must include a permanent portal URL`);
		for (const citePath of citePaths) {
			assert.equal(
				await fileExists(resolveDistTarget(distDir, citePath)),
				true,
				`${rel}: cited URL ${citePath} does not exist in dist/`,
			);
		}

		const jsonLdMatch = html.match(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/);
		assert.ok(jsonLdMatch, `${rel}: missing Dataset JSON-LD`);
		const ld = JSON.parse(jsonLdMatch[1]);
		assert.equal(ld["@type"], "Dataset");
		assert.equal(ld.version, "2026-03-01.1");
	}

	// /methode/ and /en/method/ render all 8 sections and every internal link + #anchor resolves in dist/ (L5).
	for (const rel of ["methode/index.html", "en/method/index.html"]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const sections = [...html.matchAll(/<section[^>]*data-method-section="([^"]+)"[\s\S]*?<\/section>/g)];
		assert.equal(sections.length, 8, `${rel}: expected 8 method sections, got ${sections.length}`);
		for (const [, secId] of sections) {
			const secHtml = sections.find((m) => m[1] === secId)[0];
			const links = [...secHtml.matchAll(/<a[^>]+href="(\/[^"#]+)(?:#([^"]+))?"/g)].map((m) => ({
				pathname: m[1],
				anchor: m[2] ?? null,
			}));
			assert.ok(links.length > 0, `${rel}#${secId}: method section must link to a portal page`);
			for (const { pathname: href, anchor } of links) {
				const targetFile = resolveDistTarget(distDir, href);
				assert.equal(await fileExists(targetFile), true, `${rel}#${secId}: broken link ${href}`);
				if (anchor) {
					const targetHtml = await readFile(targetFile, "utf8");
					assert.ok(
						targetHtml.includes(`id="${anchor}"`),
						`${rel}#${secId}: target ${href} is missing anchor #${anchor}`,
					);
				}
			}
		}
	}

	// /glossar/ and /en/glossary/ have <= 25 terms with identical stable anchor IDs,
	// and every inline glossary link across the site targets an existing anchor.
	const anchorsByLocale = {};
	for (const [locale, rel] of [
		["de", "glossar/index.html"],
		["en", "en/glossary/index.html"],
	]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const ids = [...html.matchAll(/<div\b[^>]*\bid="([^"]+)"[^>]*\bdata-glossary-entry="([^"]+)"/g)].map((m) => {
			assert.equal(m[1], m[2], `${rel}: id and data-glossary-entry must match`);
			return m[1];
		});
		assert.ok(ids.length > 0 && ids.length <= 25, `${rel}: expected 1..25 glossary terms, got ${ids.length}`);
		assert.equal(new Set(ids).size, ids.length, `${rel}: duplicate glossary anchor IDs`);
		anchorsByLocale[locale] = new Set(ids);
	}
	assert.deepEqual([...anchorsByLocale.de].sort(), [...anchorsByLocale.en].sort());

	// L5: Check footer reachability and glossary anchor integrity on EVERY built HTML page.
	const allHtmlFiles = await listHtmlFiles(distDir);
	assert.ok(allHtmlFiles.length >= 40, `Expected full set of built HTML pages, got ${allHtmlFiles.length}`);
	for (const rel of allHtmlFiles) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const isEn = rel.startsWith("en/");
		const footer = html.match(/<footer\b[\s\S]*?<\/footer>/i)?.[0] ?? "";
		for (const mustHref of isEn
			? ["/en/data/", "/en/method/", "/en/glossary/"]
			: ["/daten/", "/methode/", "/glossar/"]) {
			assert.ok(footer.includes(`href="${mustHref}"`), `${rel}: footer missing ${mustHref}`);
		}
		const termLinks = [
			...html.matchAll(isEn ? /href="\/en\/glossary\/#([a-z0-9-]+)"/g : /href="\/glossar\/#([a-z0-9-]+)"/g),
		].map((m) => m[1]);
		for (const anchor of termLinks) {
			assert.ok(
				anchorsByLocale[isEn ? "en" : "de"].has(anchor),
				`${rel}: inline term link targets unknown glossary anchor #${anchor}`,
			);
		}
	}

	// H1: Every portal URL printed in /llms.txt and /en/llms.txt must resolve to a real file in dist/ (zero skips).
	for (const rel of ["llms.txt", "en/llms.txt"]) {
		const text = await readFile(path.join(distDir, rel), "utf8");
		assert.ok(text.startsWith("# "), `${rel}: must start with markdown heading`);
		assert.ok(text.includes("2026-03-01.1"), `${rel}: missing release label`);
		assert.ok(text.includes(`${FIXTURE_ORIGIN}/openapi.yaml`), `${rel}: missing openapi.yaml URL`);
		const portalUrls = extractPortalUrlPaths(text);
		assert.ok(portalUrls.length >= 15, `${rel}: expected >= 15 portal URLs, got ${portalUrls.length}`);
		for (const urlPath of portalUrls) {
			assert.equal(
				await fileExists(resolveDistTarget(distDir, urlPath)),
				true,
				`${rel}: printed URL ${urlPath} does not exist in dist/`,
			);
		}
	}

	// sitemap.xml includes all 6 new pages.
	const sitemap = await readFile(path.join(distDir, "sitemap.xml"), "utf8");
	for (const route of ["/daten/", "/en/data/", "/methode/", "/en/method/", "/glossar/", "/en/glossary/"]) {
		assert.ok(sitemap.includes(`<loc>${FIXTURE_ORIGIN}${route}</loc>`), `sitemap.xml missing ${route}`);
	}
});

test("populated release archive stages open files (top 3 unfolded, rest folded) and ElectionView renders notes & summed valid votes", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-wa-data-populated-"));
	const releaseDir = path.join(tmpBase, "release");
	const apiDir = path.join(releaseDir, "api");
	const datenDir = path.join(releaseDir, "daten");
	const outDir = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await mkdir(datenDir, { recursive: true });

		// Inject synthetic open release files matching spec/release/wahlen/README.md.
		const syntheticFiles = [
			["votes.csv", "election,option,votes\nbundestagswahl-2025,spd,100\n"],
			["turnout.csv", "election,voters\nbundestagswahl-2025,400\n"],
			["elections.csv", "slug,kind\nbundestagswahl-2025,bundestag\n"],
			["votes.parquet", "PAR1synthetic"],
			["sources.csv", "source_id,publisher\ns1,Statistik\n"],
			["datapackage.json", '{"name":"wahlen"}\n'],
			["LICENSE.txt", "CC BY 4.0\n"],
		];
		const manifestFiles = [];
		for (const [name, content] of syntheticFiles) {
			await writeFile(path.join(datenDir, name), content, "utf8");
			manifestFiles.push({ path: name, bytes: Buffer.byteLength(content, "utf8"), sha256: "0".repeat(64) });
		}
		await writeFile(path.join(datenDir, "manifest.json"), JSON.stringify({ files: manifestFiles }, null, 2), "utf8");

		// Inject reader-facing notes using the real prepare.py READER_NOTE_VALID_DERIVED_FROM_OPTIONS prose (L4).
		const preparePy = await readFile(path.resolve(pkgRoot, "../../packages/wahlen/src/wahlen/prepare.py"), "utf8");
		const noteBlock =
			preparePy.match(/READER_NOTE_VALID_DERIVED_FROM_OPTIONS\s*=\s*BilingualText\(([\s\S]*?)\)/)?.[1] ?? "";
		const realValidNote = {
			de: noteBlock.match(/de="([^"]+)"/)?.[1] ?? "",
			en: noteBlock.match(/en="([^"]+)"/)?.[1] ?? "",
		};
		assert.ok(realValidNote.de.length > 0 && realValidNote.en.length > 0);
		const electionJsonPath = path.join(apiDir, "v1/elections/039990001001/elections/gemeindewahl-2023.json");
		const electionDetail = JSON.parse(await readFile(electionJsonPath, "utf8"));
		electionDetail.notes = [
			realValidNote,
			{
				de: "Die Sitze gelten für den gesamten Kreistag, nicht nur für Erlenhagen.",
				en: "Seats are for the whole county council, not just Erlenhagen.",
			},
		];
		// M1: Inject a bar comparison reason naming a glossary term ("Stichwahl" / "run-off")
		// to verify ResultBars.svelte links first uses in running text in document order.
		electionDetail.result[0].options[0].comparison = {
			with: null,
			points: null,
			votes: null,
			reason: {
				de: "Kein Vergleich ausgewiesen: vorherige Stichwahl hatte eine andere Zählgrundlage.",
				en: "No change shown: previous run-off used a different counting basis.",
			},
		};
		await writeFile(electionJsonPath, JSON.stringify(electionDetail, null, 2), "utf8");

		// M1: Enrich Oberdorf's break reason with "Briefwahlstimmen" / "postal votes" and "Zählgrundlage" / "counting basis"
		// to verify LineChart.svelte links first uses in break headings and reasons in document order.
		const oberdorfJsonPath = path.join(apiDir, "v1/elections/039990001001/places/oberdorf.json");
		const oberdorfDetail = JSON.parse(await readFile(oberdorfJsonPath, "utf8"));
		for (const kindEntry of oberdorfDetail.kinds ?? []) {
			for (const series of kindEntry.series ?? []) {
				for (const pt of series.points ?? []) {
					if (pt.break_reason) {
						pt.break_reason = {
							de: "Unterschiedliche Zählgrundlage: Briefwahlstimmen wurden vor 2021 anders zugeordnet.",
							en: "Different counting basis: postal votes were assigned differently before 2021.",
						};
					}
				}
			}
		}
		await writeFile(oberdorfJsonPath, JSON.stringify(oberdorfDetail, null, 2), "utf8");

		const res = runWahlenBuild(apiDir, outDir, {
			WAHLEN_INSTANCE_FILE: path.join(pkgRoot, "tests/fixture/instance.toml"),
		});
		assert.equal(res.status, 0, `Populated build failed:\n${res.stdout}\n${res.stderr}`);

		// All open files plus manifest.json are staged under dist/daten/wahlen/2026-03-01.1/.
		for (const [name] of [...syntheticFiles, ["manifest.json", ""]]) {
			assert.equal(
				await fileExists(path.join(outDir, "daten/wahlen/2026-03-01.1", name)),
				true,
				`Staged release file missing: ${name}`,
			);
		}

		// /daten/ and /en/data/ list top 3 primary files first and fold the remaining 5 in <details data-more-files>.
		for (const rel of ["daten/index.html", "en/data/index.html"]) {
			const html = await readFile(path.join(outDir, rel), "utf8");
			assert.doesNotMatch(html, /data-downloads-empty/, `${rel}: should not show empty notice when files exist`);
			const primaryBlock = html.match(/<ul[^>]*data-primary-files[^>]*>([\s\S]*?)<\/ul>/)?.[1] ?? "";
			const primaryNames = [...primaryBlock.matchAll(/data-dataset-file="([^"]+)"/g)].map((m) => m[1]);
			assert.deepEqual(primaryNames, ["votes.csv", "turnout.csv", "elections.csv"], `${rel}: top 3 order`);

			const foldedBlock = html.match(/<details[^>]*data-more-files[^>]*>([\s\S]*?)<\/details>/)?.[1] ?? "";
			const foldedNames = [...foldedBlock.matchAll(/data-dataset-file="([^"]+)"/g)].map((m) => m[1]);
			assert.equal(foldedNames.length, 5, `${rel}: expected 5 folded files, got ${foldedNames.length}`);
			assert.ok(foldedNames.includes("votes.parquet") && foldedNames.includes("manifest.json"));

			// L4 (Review 1): every listed file card (unfolded and folded) must carry link, format, size, licence, and sentence.
			const expectedFormats = {
				".csv": "CSV",
				".parquet": "Parquet",
				".json": "JSON",
				".txt": "Text",
			};
			const allCards = [...html.matchAll(/<li[^>]*data-dataset-file="([^"]+)"[^>]*>([\s\S]*?)<\/li>/g)];
			assert.equal(allCards.length, 8, `${rel}: expected 8 file cards total`);
			for (const [, fileName, cardHtml] of allCards) {
				assert.match(cardHtml, /data-dataset-file-link/, `${rel}:${fileName}: missing download link`);
				const badges = [...cardHtml.matchAll(/<span[^>]*class="[^"]*\bbadge\b[^"]*"[^>]*>([\s\S]*?)<\/span>/g)].map(
					(m) => decodeHtml(m[1].replace(/<[^>]+>/g, "").trim()),
				);
				const ext = path.extname(fileName).toLowerCase();
				assert.equal(
					badges[0],
					expectedFormats[ext],
					`${rel}:${fileName}: missing format badge (${badges.join(", ")})`,
				);
				assert.match(
					badges[1] ?? "",
					/^\d[\d.,]*\u00A0(?:B|kB|MB)$/,
					`${rel}:${fileName}: missing formatted size badge (got "${badges[1] ?? ""}")`,
				);
				assert.equal(badges[2], "CC BY 4.0", `${rel}:${fileName}: missing licence badge`);
				const descRaw = cardHtml.match(/<p[^>]*class="[^"]*\bfile-desc\b[^"]*"[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? "";
				const descText = decodeHtml(
					descRaw
						.replace(/<span[^>]*data-term-popover="[^"]*"[^>]*>[\s\S]*?<\/span>/g, "")
						.replace(/<a[^>]*data-term-fallback="[^"]*"[^>]*>[\s\S]*?<\/a>/g, "")
						.replace(/<[^>]+>/g, " ")
						.replace(/\s+/g, " ")
						.trim(),
				);
				assert.ok(
					descText.length >= 20 && descText.endsWith("."),
					`${rel}:${fileName}: file card must carry a description sentence (got "${descText}")`,
				);
			}

			// H1 (populated release): cited URL must resolve to a real file in outDir (manifest.json).
			const citeBlock = html.match(/<blockquote[^>]*data-cite-text[^>]*>([\s\S]*?)<\/blockquote>/)?.[1] ?? "";
			const citePaths = extractPortalUrlPaths(citeBlock);
			assert.ok(citePaths.length >= 1, `${rel}: citation must include a permanent portal URL`);
			for (const citePath of citePaths) {
				assert.equal(
					await fileExists(resolveDistTarget(outDir, citePath)),
					true,
					`${rel}: cited URL ${citePath} does not exist in populated dist/`,
				);
			}
		}

		// llms.txt & en/llms.txt list every staged file and every printed portal URL exists on disk (H1).
		for (const rel of ["llms.txt", "en/llms.txt"]) {
			const text = await readFile(path.join(outDir, rel), "utf8");
			for (const [name] of [...syntheticFiles, ["manifest.json", ""]]) {
				const expectedUrl = `${FIXTURE_ORIGIN}/daten/wahlen/2026-03-01.1/${name}`;
				assert.ok(text.includes(expectedUrl), `${rel}: missing open file URL ${expectedUrl}`);
			}
			for (const urlPath of extractPortalUrlPaths(text)) {
				assert.equal(
					await fileExists(resolveDistTarget(outDir, urlPath)),
					true,
					`${rel}: printed URL ${urlPath} does not exist in populated dist/`,
				);
			}
		}

		// Election page shows reader-facing notes in both DE and EN and marks turnout.valid as added up.
		for (const [rel, expectedNoteFragment] of [
			["wahl/gemeindewahl-2023/index.html", "Summe der ausgezählten Wahlvorschläge"],
			["wahl/gemeindewahl-2023/index.html", "gesamten Kreistag"],
			["en/election/gemeindewahl-2023/index.html", "sum of the reported options"],
			["en/election/gemeindewahl-2023/index.html", "whole county council"],
		]) {
			const html = await readFile(path.join(outDir, rel), "utf8");
			assert.match(html, /data-election-notes/, `${rel}: missing data-election-notes`);
			assert.ok(html.includes(expectedNoteFragment), `${rel}: missing note "${expectedNoteFragment}"`);
			assert.match(html, /data-valid-derived/, `${rel}: summed turnout.valid must carry data-valid-derived`);
		}

		// M1: Turnout page (/wahlbeteiligung/ and /en/turnout/) and its CSV must mark summed valid votes too.
		for (const [rel, expectedMark] of [
			["wahlbeteiligung/index.html", "aus den Wahlvorschlägen aufsummiert"],
			["en/turnout/index.html", "summed from reported options"],
		]) {
			const html = await readFile(path.join(outDir, rel), "utf8");
			const rowHtml = html.match(/<tr[^>]*data-turnout-row="gemeindewahl-2023"[^>]*>[\s\S]*?<\/tr>/)?.[0] ?? "";
			assert.ok(rowHtml.length > 0, `${rel}: missing gemeindewahl-2023 turnout row`);
			assert.match(rowHtml, /data-valid-derived/, `${rel}: summed valid-votes cell must carry data-valid-derived`);
			assert.ok(rowHtml.includes(expectedMark), `${rel}: summed valid-votes cell must display "${expectedMark}"`);
			const csvHref = html.match(/href="(data:text\/csv;charset=utf-8,[^"]+)"/)?.[1] ?? "";
			const csvText = decodeURIComponent(csvHref.slice("data:text/csv;charset=utf-8,".length));
			assert.ok(csvText.includes(expectedMark), `${rel}: turnout CSV must mark summed valid votes`);
		}

		// H1: Built /methode/ and /en/method/ report exact build-time check counts (fixture has units_equal_total in 4 of 5 elections,
		// second_source in 1 of 5, voters_within_entitled in 0 of 5) and never claim all sums checked for every election.
		for (const [rel, secId, unitsPhrase, secondPhrase, forbiddenRe] of [
			["methode/index.html", "pruefungen", "bei 4 von 5 Wahlen", "bei 1 von 5 Wahlen", /jede Zahl|alle Summen/i],
			["en/method/index.html", "checks", "in 4 of 5 elections", "in 1 of 5 elections", /every figure|every sum/i],
		]) {
			const html = await readFile(path.join(outDir, rel), "utf8");
			const sec =
				html.match(new RegExp(`<section[^>]*data-method-section="${secId}"[\\s\\S]*?<\\/section>`))?.[0] ?? "";
			assert.ok(sec.length > 0, `${rel}: missing checks section`);
			assert.doesNotMatch(sec, forbiddenRe, `${rel}: checks section must not claim every figure/sum`);
			assert.match(sec, /data-method-checks-coverage/, `${rel}: missing build-time check coverage list`);
			assert.ok(sec.includes(unitsPhrase), `${rel}: expected "${unitsPhrase}" for units_equal_total`);
			assert.ok(sec.includes(secondPhrase), `${rel}: expected "${secondPhrase}" for second_source`);
			assert.doesNotMatch(
				sec,
				/Wählende nicht über|voters not exceeding/i,
				`${rel}: 0-count check must not be claimed`,
			);
		}

		// M1: Strict document-order glossary audit across the populated build (including bar comparison
		// reasons in ResultBars.svelte and break headings/reasons in LineChart.svelte).
		const popAuditErrors = await auditBuiltSiteGlossaryOrder(outDir);
		assert.deepEqual(
			popAuditErrors,
			[],
			`M1 document-order glossary violations in populated build:\n${popAuditErrors.join("\n")}`,
		);

		for (const [rel, expectedTerm] of [
			["wahl/gemeindewahl-2023/index.html", "stichwahl"],
			["en/election/gemeindewahl-2023/index.html", "stichwahl"],
		]) {
			const html = await readFile(path.join(outDir, rel), "utf8");
			const reasonBlock = html.match(/<p[^>]*data-bar-comparison-reason[^>]*>[\s\S]*?<\/p>/)?.[0] ?? "";
			assert.ok(reasonBlock.length > 0, `${rel}: missing data-bar-comparison-reason`);
			assert.match(
				reasonBlock,
				new RegExp(`data-term="${expectedTerm}"`),
				`${rel}: ResultBars comparison reason must link ${expectedTerm}`,
			);
		}

		for (const rel of ["ort/oberdorf/index.html", "en/place/oberdorf/index.html"]) {
			const html = await readFile(path.join(outDir, rel), "utf8");
			const breaksPanel = html.match(/<div[^>]*data-chart-breaks[^>]*>[\s\S]*?<\/div>/)?.[0] ?? "";
			assert.ok(breaksPanel.length > 0, `${rel}: missing data-chart-breaks`);
			assert.match(breaksPanel, /data-term="bruch-zeitreihe"/, `${rel}: LineChart breaks heading must link term`);
			assert.match(
				breaksPanel,
				/data-term="zaehlgrundlage"/,
				`${rel}: LineChart break reason must link counting basis`,
			);
			assert.match(breaksPanel, /data-term="briefwahl"/, `${rel}: LineChart break reason must link postal votes`);
		}

		// M2 & L1 (Review 1): built /methode/ and /en/method/ never claim narrow 99.9/100.1 bounds
		// or unbuilt election-night live links.
		for (const rel of ["methode/index.html", "en/method/index.html"]) {
			const html = await readFile(path.join(outDir, rel), "utf8");
			assert.doesNotMatch(html, /99[,.]9\s*%|100[,.]1\s*%/, `${rel}: rounding must not claim narrow 99.9/100.1 bounds`);
			assert.doesNotMatch(html, /Wahlabend|election night/i, `${rel}: must not claim unbuilt election-night links`);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("L3 (Review 1): built method page omits pooled-postal explanation when release has no pooled postal districts", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-wa-nopostal-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		const elecDir = path.join(apiDir, "v1/elections/039990001001/elections");
		for (const file of (await readdir(elecDir)).filter((f) => f.endsWith(".json"))) {
			const p = path.join(elecDir, file);
			const d = JSON.parse(await readFile(p, "utf8"));
			d.ballot_box_result = [];
			d.places = (d.places ?? []).map((pl) => ({ ...pl, basis: "all" }));
			d.units = (d.units ?? []).filter((u) => u.basis !== "postal").map((u) => ({ ...u, basis: "all" }));
			for (const c of d.result ?? []) {
				c.turnout.basis = "all";
				// Push bundestagswahl-2025 shares to 100.4% to verify M2 on a real built page too.
				if (file === "bundestagswahl-2025.json" && c.options.length > 0) {
					c.options[0].share_percent = Number((c.options[0].share_percent + 0.4).toFixed(1));
				}
			}
			await writeFile(p, JSON.stringify(d, null, 2), "utf8");
		}

		const res = runWahlenBuild(apiDir, outDir, {
			WAHLEN_INSTANCE_FILE: path.join(pkgRoot, "tests/fixture/instance.toml"),
		});
		assert.equal(res.status, 0, `No-postal build failed:\n${res.stdout}\n${res.stderr}`);

		for (const [rel, postalId] of [
			["methode/index.html", "briefwahl"],
			["en/method/index.html", "postal-votes"],
		]) {
			const html = await readFile(path.join(outDir, rel), "utf8");
			const postalSec =
				html.match(new RegExp(`<section[^>]*data-method-section="${postalId}"[\\s\\S]*?<\\/section>`))?.[0] ?? "";
			assert.ok(postalSec.length > 0, `${rel}: missing postal section`);
			assert.doesNotMatch(
				postalSec,
				/Briefwahlbezirk|postal district|Urnenanteil|ballot-box share|Vergleichswert|yardstick/i,
				`${rel}: pooled-postal sentences must be absent when no election pools postal votes`,
			);
			assert.doesNotMatch(html, /99[,.]9\s*%|100[,.]1\s*%/, `${rel}: must not state 99.9/100.1 bounds`);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

function escapeRe(value) {
	return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function extractRunningTextWithTermMarkers(mainHtml) {
	return decodeHtml(
		mainHtml
			// Strip closed popover bodies first so outer <span data-term="..."> has no nested <span>.
			.replace(/<span[^>]*data-term-popover="[^"]*"[^>]*>[\s\S]*?<\/span>/g, "")
			// Replace each inline glossary term wrapper with a document-order sentinel token.
			.replace(/<span[^>]*data-term="([^"]+)"[^>]*>[\s\S]*?<\/span>/g, " \uE000TERM:$1\uE001 ")
			// Remove navigation, official source boxes (verbatim document titles), SVG axis labels,
			// headings, table headers, disclosure summaries, controls, badges, and chips.
			.replace(/<nav\b[^>]*>[\s\S]*?<\/nav>/gi, " ")
			.replace(/<aside\b[^>]*\bid="quelle"[^>]*>[\s\S]*?<\/aside>/gi, " ")
			.replace(/<li\b[^>]*class="[^"]*\bearlier-group-chip\b[^"]*"[^>]*>[\s\S]*?<\/li>/gi, " ")
			.replace(
				/<(?:svg|script|style|code|pre|h[1-6]|a|button|summary|th|label|legend|caption)\b[^>]*>[\s\S]*?<\/(?:svg|script|style|code|pre|h[1-6]|a|button|summary|th|label|legend|caption)>/gi,
				" ",
			)
			.replace(
				/<span[^>]*class="[^"]*\b(?:badge|pill|summary-basis|sr-only|eyebrow|top-name|bar-name|coming-kind|folded-pill|csv-meta|col-basis-sub|break-num|wa-file-meta)\b[^"]*"[^>]*>[\s\S]*?<\/span>/gi,
				" ",
			)
			.replace(/<[^>]+>/g, " ")
			.replace(/\s+/g, " ")
			.trim(),
	);
}

function checkNestedInteractiveControls(mainHtml, rel) {
	const errors = [];
	const outerRe = /<(a|button|summary)\b[^>]*>([\s\S]*?)<\/\1>/gi;
	for (const match of mainHtml.matchAll(outerRe)) {
		const tag = match[1].toLowerCase();
		const inner = match[2];
		if (/<(?:a|button)\b/i.test(inner)) {
			errors.push(`${rel}: nested interactive control inside <${tag}>`);
		}
	}
	return errors;
}

function checkTermNoJsLinks(mainHtml, locale, rel) {
	const errors = [];
	const expectedPrefix = locale === "en" ? "/en/glossary/#" : "/glossar/#";
	const strippedPops = mainHtml.replace(/<span[^>]*data-term-popover="[^"]*"[^>]*>[\s\S]*?<\/span>/g, "");
	for (const match of strippedPops.matchAll(/<span[^>]*data-term="([^"]+)"[^>]*>([\s\S]*?)<\/span>/g)) {
		const termId = match[1];
		const inner = match[2];
		const expectedHref = `href="${expectedPrefix}${termId}"`;
		if (!inner.includes("wa-term-link") || !inner.includes(expectedHref)) {
			errors.push(`${rel}: term "${termId}" missing no-JS fallback link ${expectedHref}`);
		}
	}
	return errors;
}

function auditMainGlossaryDocumentOrder(mainHtml, locale, rel) {
	const errors = [...checkNestedInteractiveControls(mainHtml, rel), ...checkTermNoJsLinks(mainHtml, locale, rel)];
	const stream = extractRunningTextWithTermMarkers(mainHtml);
	const phrases = TERM_PHRASES[locale];
	const byLower = new Map(phrases.map((entry) => [entry.phrase.toLowerCase(), entry]));
	const phraseAlt = phrases.map((entry) => escapeRe(entry.phrase)).join("|");
	const combinedRe = new RegExp(
		`\uE000TERM:([a-z0-9-]+)\uE001|(?<![\\p{L}\\p{N}-])(${phraseAlt})(?![\\p{L}\\p{N}-])`,
		"giu",
	);

	const linked = new Set();
	const unlinkedFirst = new Map();

	for (const match of stream.matchAll(combinedRe)) {
		if (match[1]) {
			const id = match[1];
			if (unlinkedFirst.has(id)) {
				errors.push(
					`${rel}: "${unlinkedFirst.get(id)}" (${id}) appeared unlinked in running text before its data-term link`,
				);
			} else if (linked.has(id)) {
				errors.push(`${rel}: term "${id}" was linked more than once in <main>`);
			}
			linked.add(id);
			continue;
		}
		const word = match[2];
		const entry = byLower.get(word.toLowerCase());
		if (!entry) continue;
		if (entry.caseSensitive && word !== entry.phrase) continue;
		if (!linked.has(entry.termId) && !unlinkedFirst.has(entry.termId)) {
			unlinkedFirst.set(entry.termId, word);
		}
	}

	for (const [id, word] of unlinkedFirst.entries()) {
		if (!linked.has(id)) {
			errors.push(`${rel}: unlinked "${word}" (${id}) in running text`);
		}
	}
	return errors;
}

async function auditBuiltSiteGlossaryOrder(distDir) {
	const allHtmlFiles = await listHtmlFiles(distDir);
	const errors = [];
	for (const rel of allHtmlFiles) {
		if (rel === "404.html" || rel === "glossar/index.html" || rel === "en/glossary/index.html") continue;
		const locale = rel.startsWith("en/") ? "en" : "de";
		const html = await readFile(path.join(distDir, rel), "utf8");
		const main = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? "";
		errors.push(...auditMainGlossaryDocumentOrder(main, locale, rel));
	}
	return errors;
}

test("M1/M2: every glossary phrase in running text inside <main> is linked on its first use in document order", async () => {
	const distDir = ensureFixtureDist();
	const errors = await auditBuiltSiteGlossaryOrder(distDir);
	assert.deepEqual(errors, [], `Found document-order glossary violations in running text:\n${errors.join("\n")}`);

	// Spot-check key pages explicitly named in review_1 M2.
	const wahlenHtml = await readFile(path.join(distDir, "wahlen/index.html"), "utf8");
	assert.match(wahlenHtml, /data-term="stichwahl"/, "/wahlen/ must link Stichwahl in gap notes");

	const btwHtml = await readFile(path.join(distDir, "wahl/bundestagswahl-2025/index.html"), "utf8");
	for (const id of ["prozentpunkte", "wahlberechtigte", "wahlbezirk", "uebrige"]) {
		assert.match(btwHtml, new RegExp(`data-term="${id}"`), `/wahl/bundestagswahl-2025/ must link ${id}`);
	}

	// L2 (Review 1): the basis line beneath the contest heading must not repeat the contest name.
	for (const [rel, headingText] of [
		["wahl/bundestagswahl-2025/index.html", "Zweitstimme"],
		["en/election/bundestagswahl-2025/index.html", "Second vote"],
	]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const basisNote = html.match(/<p[^>]*class="[^"]*\bbasis-note\b[^"]*"[^>]*>[\s\S]*?<\/p>/)?.[0] ?? "";
		assert.ok(basisNote.length > 0, `${rel}: missing .basis-note`);
		assert.equal(
			basisNote.includes(headingText),
			false,
			`${rel}: .basis-note must not repeat the contest heading "${headingText}"`,
		);
	}

	const dvHtml = await readFile(path.join(distDir, "abstimmungen/index.html"), "utf8");
	for (const id of ["quorum", "gueltige-stimmen"]) {
		assert.match(dvHtml, new RegExp(`data-term="${id}"`), `/abstimmungen/ must link ${id}`);
	}

	// M1 (Review 1): hardcode "Pp." / "pp" (not imported from terms.ts) and assert the first bar
	// comparison in DE and EN links prozentpunkte and is not preceded by an unlinked Pp./pp.
	for (const [rel, unitRe] of [
		["wahl/bundestagswahl-2025/index.html", /\bPp\./],
		["en/election/bundestagswahl-2025/index.html", /\bpp\b/],
	]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const main = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? "";
		const firstComp = main.match(/<p[^>]*data-bar-comparison[^>]*>[\s\S]*?<\/p>/)?.[0] ?? "";
		assert.ok(firstComp.length > 0, `${rel}: missing data-bar-comparison`);
		assert.match(
			firstComp,
			/class="wa-term-keep"[^>]*>[\s\S]*?data-term="prozentpunkte"/,
			`${rel}: first bar comparison must wrap number + Pp./pp in .wa-term-keep with data-term="prozentpunkte"`,
		);
		const stream = extractRunningTextWithTermMarkers(main);
		const markerIdx = stream.indexOf("\uE000TERM:prozentpunkte\uE001");
		assert.ok(markerIdx >= 0, `${rel}: missing prozentpunkte term marker in running text`);
		const beforeMarker = stream.slice(0, markerIdx);
		assert.doesNotMatch(beforeMarker, unitRe, `${rel}: unlinked Pp./pp appeared before data-term="prozentpunkte"`);
	}
});
