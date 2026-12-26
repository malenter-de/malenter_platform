// Built-site verification for /daten/, /methode/, /glossar/, /llms.txt,
// /en/llms.txt, /openapi.yaml, staged release files, glossary anchor integrity,
// footer reachability, and reader-facing election notes + summed valid votes.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, stat, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { parse as parseYaml } from "yaml";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";

const FIXTURE_ORIGIN = "https://wahlen.erlenhagen.example";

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

		const jsonLdMatch = html.match(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/);
		assert.ok(jsonLdMatch, `${rel}: missing Dataset JSON-LD`);
		const ld = JSON.parse(jsonLdMatch[1]);
		assert.equal(ld["@type"], "Dataset");
		assert.equal(ld.version, "2026-03-01.1");
	}

	// /methode/ and /en/method/ render all 8 sections and every internal link resolves in dist/.
	for (const rel of ["methode/index.html", "en/method/index.html"]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const sections = [...html.matchAll(/<section[^>]*data-method-section="([^"]+)"[\s\S]*?<\/section>/g)];
		assert.equal(sections.length, 8, `${rel}: expected 8 method sections, got ${sections.length}`);
		for (const [, secId] of sections) {
			const secHtml = sections.find((m) => m[1] === secId)[0];
			const links = [...secHtml.matchAll(/<a[^>]+href="(\/[^"#]+)(?:#[^"]*)?"/g)].map((m) => m[1]);
			assert.ok(links.length > 0, `${rel}#${secId}: method section must link to a portal page`);
			for (const href of links) {
				assert.equal(await fileExists(resolveDistTarget(distDir, href)), true, `${rel}#${secId}: broken link ${href}`);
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

	// Check inline term popovers & footer reachability on key pages.
	let inlineTermCountDe = 0;
	let inlineTermCountEn = 0;
	for (const rel of [
		"index.html",
		"en/index.html",
		"wahlen/index.html",
		"wahl/bundestagswahl-2025/index.html",
		"en/election/bundestagswahl-2025/index.html",
		"orte/index.html",
		"ort/oberdorf/index.html",
		"wahlbeteiligung/index.html",
		"en/turnout/index.html",
		"abstimmungen/index.html",
		"en/direct-votes/index.html",
	]) {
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
		if (isEn) inlineTermCountEn += termLinks.length;
		else inlineTermCountDe += termLinks.length;
	}
	assert.ok(inlineTermCountDe >= 5, `Expected inline DE term explanations on portal pages, got ${inlineTermCountDe}`);
	assert.ok(inlineTermCountEn >= 5, `Expected inline EN term explanations on portal pages, got ${inlineTermCountEn}`);

	// Every portal URL printed in /llms.txt and /en/llms.txt resolves to a real file in dist/.
	for (const rel of ["llms.txt", "en/llms.txt"]) {
		const text = await readFile(path.join(distDir, rel), "utf8");
		assert.ok(text.startsWith("# "), `${rel}: must start with markdown heading`);
		assert.ok(text.includes("2026-03-01.1"), `${rel}: missing release label`);
		assert.ok(text.includes(`${FIXTURE_ORIGIN}/openapi.yaml`), `${rel}: missing openapi.yaml URL`);
		const portalUrls = [
			...text.matchAll(new RegExp(`${FIXTURE_ORIGIN.replaceAll(".", "\\.")}(/[^\\s)"',;]+)`, "g")),
		].map((m) => m[1].replace(/[.,;:]+$/, ""));
		assert.ok(portalUrls.length >= 15, `${rel}: expected >= 15 portal URLs, got ${portalUrls.length}`);
		for (const urlPath of portalUrls) {
			if (urlPath === "/daten/wahlen/2026-03-01.1/" || urlPath === "/daten/wahlen/2026-03-01.1/api") continue;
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

		// Inject reader-facing notes (summed valid votes + county council seats) on one election.
		const electionJsonPath = path.join(apiDir, "v1/elections/039990001001/elections/gemeindewahl-2023.json");
		const electionDetail = JSON.parse(await readFile(electionJsonPath, "utf8"));
		electionDetail.notes = [
			{
				de: "Die amtliche Tabelle weist die gültigen Stimmen nicht getrennt aus; der gezeigte Wert ist die Summe der ausgezählten Wahlvorschläge.",
				en: "The official table does not state valid votes separately; the figure shown is the sum of the reported options.",
			},
			{
				de: "Die Sitze gelten für den gesamten Kreistag, nicht nur für Erlenhagen.",
				en: "Seats are for the whole county council, not just Erlenhagen.",
			},
		];
		await writeFile(electionJsonPath, JSON.stringify(electionDetail, null, 2), "utf8");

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
			assert.ok(html.includes("CC BY 4.0"), `${rel}: must state licence`);
		}

		// llms.txt & en/llms.txt list every staged file and every URL exists on disk.
		for (const rel of ["llms.txt", "en/llms.txt"]) {
			const text = await readFile(path.join(outDir, rel), "utf8");
			for (const [name] of [...syntheticFiles, ["manifest.json", ""]]) {
				const expectedUrl = `${FIXTURE_ORIGIN}/daten/wahlen/2026-03-01.1/${name}`;
				assert.ok(text.includes(expectedUrl), `${rel}: missing open file URL ${expectedUrl}`);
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
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
