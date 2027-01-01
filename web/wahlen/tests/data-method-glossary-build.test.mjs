// Built-site verification for /daten/, /methode/, /glossar/, /llms.txt,
// /en/llms.txt, /openapi.yaml, staged release files, glossary anchor integrity,
// footer reachability, and reader-facing election notes + summed valid votes.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, stat, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { parse as parseYaml } from "yaml";
import { copy } from "../src/copy/index.ts";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { decodeHtml } from "./helpers/council-dates-html.mjs";
import { auditBuiltSiteGlossaryOrder, listHtmlFiles } from "./helpers/glossary-audit.mjs";

const FIXTURE_ORIGIN = "https://wahlen.erlenhagen.example";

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
			if (secId === "pruefungen" || secId === "checks") {
				// A link that promises a check leads to a method card that names it.
				const copyChecks = (rel.startsWith("en/") ? copy.en : copy.de).election.checkNames;
				const cards = await Promise.all(
					links
						.filter((link) => link.anchor === "method-heading")
						.map(async (link) => {
							const target = await readFile(resolveDistTarget(distDir, link.pathname), "utf8");
							return target.match(/<section[^>]*data-method-note[\s\S]*?<\/section>/)?.[0] ?? "";
						}),
				);
				assert.ok(cards.length > 0, `${rel}: no link leads to a method card`);
				for (const name of ["second_source", "units_equal_total"]) {
					assert.ok(
						cards.some((card) => decodeHtml(card.replace(/<[^>]+>/g, "")).includes(copyChecks[name])),
						`${rel}: no linked method card names the check "${copyChecks[name]}"`,
					);
				}
			}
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

	// H1: Every portal URL printed in /llms.txt and /en/llms.txt must resolve to a real file in dist/ (zero skips,
	// resolving /daten/wahlen/aktuell/ through the built .htaccess internal rewrite rule).
	const htaccess = await readFile(path.join(distDir, ".htaccess"), "utf8");
	const latestMatch = htaccess.match(
		/^[\t ]*RewriteRule\s+\^daten\/wahlen\/aktuell\/\(\.\+\)\$\s+(\/daten\/wahlen\/[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+\/)\$1\s+\[E=latest:1,L\]$/m,
	);
	assert.ok(latestMatch, "Missing /daten/wahlen/aktuell/ rewrite in dist/.htaccess");
	const resolveLlmsTarget = (urlPath) =>
		urlPath.startsWith("/daten/wahlen/aktuell/")
			? resolveDistTarget(distDir, `${latestMatch[1]}${urlPath.slice("/daten/wahlen/aktuell/".length)}`)
			: resolveDistTarget(distDir, urlPath);

	for (const rel of ["llms.txt", "en/llms.txt"]) {
		const text = await readFile(path.join(distDir, rel), "utf8");
		assert.ok(text.startsWith("# "), `${rel}: must start with markdown heading`);
		assert.ok(text.includes("2026-03-01.1"), `${rel}: missing release label`);
		assert.ok(text.includes(`${FIXTURE_ORIGIN}/openapi.yaml`), `${rel}: missing openapi.yaml URL`);
		const portalUrls = extractPortalUrlPaths(text);
		assert.ok(portalUrls.length >= 15, `${rel}: expected >= 15 portal URLs, got ${portalUrls.length}`);
		for (const urlPath of portalUrls) {
			assert.equal(
				await fileExists(resolveLlmsTarget(urlPath)),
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
			preparePy.match(/READER_NOTE_VALID_DERIVED_FROM_OPTIONS\s*=\s*ElectionNote\(([\s\S]*?)\)/)?.[1] ?? "";
		const realValidNote = {
			kind: noteBlock.match(/kind="([^"]+)"/)?.[1] ?? "",
			de: noteBlock.match(/de="([^"]+)"/)?.[1] ?? "",
			en: noteBlock.match(/en="([^"]+)"/)?.[1] ?? "",
		};
		assert.ok(
			realValidNote.de.length > 0 && realValidNote.en.length > 0 && realValidNote.kind === "valid_votes_summed",
		);
		const electionJsonPath = path.join(apiDir, "v1/elections/039990001001/elections/gemeindewahl-2023.json");
		const electionDetail = JSON.parse(await readFile(electionJsonPath, "utf8"));
		electionDetail.notes = [
			realValidNote,
			{
				kind: "reading",
				de: "Die Sitze gelten für den gesamten Kreistag, nicht nur für Erlenhagen.",
				en: "Seats are for the whole county council, not just Erlenhagen.",
			},
		];
		// M1: Inject a bar comparison reason naming a glossary term ("Stichwahl" / "run-off")
		// to verify ResultBars.svelte links first uses in running text in document order.
		electionDetail.result[0].options[0].comparison = {
			with: null,
			points: null,
			previous_share_percent: null,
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

		// llms.txt & en/llms.txt list every staged file and every printed portal URL exists on disk (H1,
		// resolving /daten/wahlen/aktuell/ via the built .htaccess internal rewrite rule).
		const popHtaccess = await readFile(path.join(outDir, ".htaccess"), "utf8");
		const popLatest = popHtaccess.match(
			/^[\t ]*RewriteRule\s+\^daten\/wahlen\/aktuell\/\(\.\+\)\$\s+(\/daten\/wahlen\/[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+\/)\$1\s+\[E=latest:1,L\]$/m,
		);
		assert.ok(popLatest, "Missing /daten/wahlen/aktuell/ rewrite in populated dist/.htaccess");
		const resolvePopTarget = (urlPath) =>
			urlPath.startsWith("/daten/wahlen/aktuell/")
				? resolveDistTarget(outDir, `${popLatest[1]}${urlPath.slice("/daten/wahlen/aktuell/".length)}`)
				: resolveDistTarget(outDir, urlPath);
		for (const rel of ["llms.txt", "en/llms.txt"]) {
			const text = await readFile(path.join(outDir, rel), "utf8");
			for (const [name] of [...syntheticFiles, ["manifest.json", ""]]) {
				const expectedUrl = `${FIXTURE_ORIGIN}/daten/wahlen/2026-03-01.1/${name}`;
				assert.ok(text.includes(expectedUrl), `${rel}: missing open file URL ${expectedUrl}`);
			}
			for (const urlPath of extractPortalUrlPaths(text)) {
				assert.equal(
					await fileExists(resolvePopTarget(urlPath)),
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
			assert.equal(html.match(/data-election-note(?=[ >])/g)?.length, 1, `${rel}: one note sentence in sight`);
			assert.ok(html.includes(expectedNoteFragment), `${rel}: missing note "${expectedNoteFragment}"`);
			assert.match(html, /data-valid-derived/, `${rel}: summed turnout.valid must carry data-valid-derived`);
		}

		// M1: Turnout page (/verlauf/wahlbeteiligung/ and /en/history/turnout/) and its CSV must mark summed valid votes too.
		for (const [rel, expectedMark] of [
			["verlauf/wahlbeteiligung/index.html", "aus den Wahlvorschlägen aufsummiert"],
			["en/history/turnout/index.html", "summed from reported options"],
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
			const reasonBlock = html.match(/<p[^>]*data-no-comparison-reason[^>]*>[\s\S]*?<\/p>/)?.[0] ?? "";
			assert.ok(reasonBlock.length > 0, `${rel}: missing data-no-comparison-reason`);
			assert.match(
				reasonBlock,
				new RegExp(`data-term="${expectedTerm}"`),
				`${rel}: PartyRows comparison reason must link ${expectedTerm}`,
			);
		}

		for (const rel of ["ort/oberdorf/index.html", "en/place/oberdorf/index.html"]) {
			const html = await readFile(path.join(outDir, rel), "utf8");
			const breaksPanel = html.match(/<details[^>]*data-yp-gaps-fold[^>]*>[\s\S]*?<\/details>/)?.[0] ?? "";
			assert.ok(breaksPanel.length > 0, `${rel}: missing data-yp-gaps-fold`);
			assert.match(
				breaksPanel,
				/data-term="zaehlgrundlage"/,
				`${rel}: YearsPicture break reason must link counting basis`,
			);
			assert.match(html, /data-term="briefwahl"/, `${rel}: place page must link postal votes on first use`);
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
