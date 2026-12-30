// Built-site and headless Chromium verification for wa-ai-briefs:
// - All plain-text brief files (DE & EN), /aktuell.json, /ki-fragen/, /en/ask-ai/
// - Every URL in llms.txt, briefs, and /aktuell.json exists in dist/
// - llms.txt (DE & EN) opens with the text files and /aktuell.json
// - /ki-fragen/ and /en/ask-ai/ linked from /daten/ and footer, NOT from main header nav
// - Minimal 1-election instance without places/council builds cleanly and says so
// - .htaccess CORS + Cache-Control rules for /aktuell.json and briefs
// - Headless Chromium: axe-core (light/dark, 320/1280px), zero overflow, copy button, no-JS fallback.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, stat, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { parse as parseYaml } from "yaml";
import { buildSynthetic60WithGaps, loadFixtureInputs } from "./helpers/ai-briefs-fixture.mjs";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import {
	findHeadlessChrome,
	launchCdpBrowser,
	loadAxeCoreSource,
	startStaticServer,
	withoutScript,
} from "./helpers/chrome.mjs";
import { auditBuiltSiteGlossaryOrder } from "./helpers/glossary-audit.mjs";

const FIXTURE_ORIGIN = "https://wahlen.erlenhagen.example";

async function fileExists(filePath) {
	try {
		return (await stat(filePath)).isFile();
	} catch {
		return false;
	}
}

function resolveDistTarget(distDir, pathname) {
	const clean = pathname.split("#")[0].replace(/^\/+/, "");
	if (clean === "" || clean.endsWith("/")) return path.join(distDir, clean, "index.html");
	return path.join(distDir, clean);
}

function extractPortalPaths(text) {
	const paths = new Set();
	for (const m of text.matchAll(new RegExp(`${FIXTURE_ORIGIN.replaceAll(".", "\\.")}(/[^\\s)"',;<>|]+)`, "g"))) {
		paths.add(m[1].replace(/[.,;:]+$/, ""));
	}
	return [...paths];
}

function extractRelativePortalPaths(text) {
	const paths = new Set();
	for (const m of text.matchAll(
		/(?:^|[\s(|])(\/(?:en\/)?(?:wahl|election|ort|place|orte|places|wahlbeteiligung|turnout|gemeindevertretung|municipal-council|termine|dates|abstimmungen|direct-votes|daten|data|methode|method|glossar|glossary|ki-fragen|ask-ai|wahlen-[a-z0-9-]+\.txt|elections-[a-z0-9-]+\.txt|aktuell\.json|llms\.txt|openapi\.yaml)[^\s)|,]*)/g,
	)) {
		paths.add(m[1].replace(/[.,;:]+$/, ""));
	}
	return [...paths];
}

const chromeBin = findHeadlessChrome();
let server;
let browser;
let axeSource = null;

before(async () => {
	if (!chromeBin) return;
	const distDir = ensureFixtureDist();
	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
	const loaded = await loadAxeCoreSource();
	axeSource = loaded?.source ?? null;
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
});

async function runAxe(label) {
	if (!axeSource) throw new Error("axe-core bundle not found");
	await browser.eval(`(() => { if (!window.axe) { ${axeSource} } })()`);
	const violations = await browser.eval(`(async () => {
		const r = await window.axe.run(document, {
			runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"] },
		});
		return r.violations.map((v) => ({
			id: v.id,
			impact: v.impact,
			help: v.help,
			nodes: v.nodes.slice(0, 3).map((n) => n.html),
		}));
	})()`);
	assert.deepEqual(violations, [], `${label}: axe-core violations:\n${JSON.stringify(violations, null, 2)}`);
}

function collectOriginUrls(value, origin, out = new Set()) {
	if (typeof value === "string") {
		if (value.startsWith(origin)) out.add(value);
		return out;
	}
	if (Array.isArray(value)) {
		for (const item of value) collectOriginUrls(item, origin, out);
		return out;
	}
	if (value && typeof value === "object") {
		for (const v of Object.values(value)) collectOriginUrls(v, origin, out);
	}
	return out;
}

test("built site emits all DE/EN briefs, /aktuell.json, /ki-fragen/, /en/ask-ai/, and every printed address resolves in dist/", async () => {
	const distDir = ensureFixtureDist();

	// 1. /aktuell.json exists, is valid JSON, and EVERY string starting with the site's origin resolves in dist/.
	const aktuellPath = path.join(distDir, "aktuell.json");
	assert.equal(await fileExists(aktuellPath), true, "Missing dist/aktuell.json");
	const aktuell = JSON.parse(await readFile(aktuellPath, "utf8"));
	assert.equal(aktuell.release.label, "2026-03-01.1");
	assert.equal(aktuell.api_prefix, "/daten/wahlen/2026-03-01.1/api");
	assert.equal(aktuell.elections.length, 5);
	assert.equal(aktuell.briefs.de.length, aktuell.briefs.en.length);

	const htaccessFixture = await readFile(path.join(distDir, ".htaccess"), "utf8");
	const latestRuleFixture = parseWahlenLatestRewrite(htaccessFixture);

	const aktuellUrls = [...collectOriginUrls(aktuell, FIXTURE_ORIGIN)];
	assert.ok(aktuellUrls.length >= 10, `Expected >= 10 origin URLs in /aktuell.json, got ${aktuellUrls.length}`);
	for (const url of aktuellUrls) {
		const pathname = new URL(url).pathname;
		assert.equal(
			await fileExists(resolveDistTargetWithRewrite(distDir, pathname, latestRuleFixture)),
			true,
			`aktuell.json URL ${url} missing in dist/`,
		);
	}

	// 2. Every brief file exists, stays <= 9,000 chars, ends cleanly, and every printed address resolves in dist/.
	for (const [locale, list, endLine] of [
		["de", aktuell.briefs.de, "Ende der Datei"],
		["en", aktuell.briefs.en, "End of file"],
	]) {
		for (const item of list) {
			const filePath = resolveDistTarget(distDir, item.path);
			const text = await readFile(filePath, "utf8");
			assert.ok(text.length <= 9_000, `${item.path}: ${text.length} chars > 9000`);
			assert.equal(text.trimEnd().split("\n").at(-1), endLine, `${item.path}: wrong last line`);
			for (const relPath of [...extractPortalPaths(text), ...extractRelativePortalPaths(text)]) {
				assert.equal(
					await fileExists(resolveDistTarget(distDir, relPath)),
					true,
					`${locale} brief ${item.path}: referenced address ${relPath} missing in dist/`,
				);
			}
		}
	}

	// 3. /llms.txt and /en/llms.txt OPEN with the compact text files and /aktuell.json.
	for (const [rel, briefPrefix, releaseHeading] of [
		["llms.txt", "/wahlen-kompakt.txt", "## Veröffentlichung"],
		["en/llms.txt", "/en/elections-brief.txt", "## Release"],
	]) {
		const text = await readFile(path.join(distDir, rel), "utf8");
		const aktuellIdx = text.indexOf(`${FIXTURE_ORIGIN}/aktuell.json`);
		const briefIdx = text.indexOf(`${FIXTURE_ORIGIN}${briefPrefix}`);
		const releaseIdx = text.indexOf(releaseHeading);
		assert.ok(aktuellIdx > 0 && aktuellIdx < releaseIdx, `${rel}: /aktuell.json must appear before ${releaseHeading}`);
		assert.ok(briefIdx > 0 && briefIdx < releaseIdx, `${rel}: ${briefPrefix} must appear before ${releaseHeading}`);
		for (const p of extractPortalPaths(text)) {
			assert.equal(
				await fileExists(resolveDistTargetWithRewrite(distDir, p, latestRuleFixture)),
				true,
				`${rel}: ${p} missing in dist/`,
			);
		}
	}

	// 4. /ki-fragen/ and /en/ask-ai/ exist, linked from /daten/ and footer, NOT from main header nav.
	for (const [askRel, askHref, dataRel] of [
		["ki-fragen/index.html", "/ki-fragen/", "daten/index.html"],
		["en/ask-ai/index.html", "/en/ask-ai/", "en/data/index.html"],
	]) {
		assert.equal(await fileExists(path.join(distDir, askRel)), true, `Missing ${askRel}`);
		const askHtml = await readFile(path.join(distDir, askRel), "utf8");
		const header = askHtml.match(/<header\b[\s\S]*?<\/header>/i)?.[0] ?? "";
		const footer = askHtml.match(/<footer\b[\s\S]*?<\/footer>/i)?.[0] ?? "";
		assert.equal(header.includes(`href="${askHref}"`), false, `${askRel}: must NOT be in main header nav`);
		assert.equal(footer.includes(`href="${askHref}"`), true, `${askRel}: must be linked from footer`);
		const questionCount = [...askHtml.matchAll(/data-question-item/g)].length;
		assert.equal(questionCount, 3, `${askRel}: expected 3 example questions, got ${questionCount}`);

		const dataHtml = await readFile(path.join(distDir, dataRel), "utf8");
		const dataMain = dataHtml.match(/<main\b[\s\S]*?<\/main>/i)?.[0] ?? "";
		assert.equal(dataMain.includes(`href="${askHref}"`), true, `${dataRel}: must link to ${askHref}`);
		assert.equal(dataMain.includes('href="/aktuell.json"'), true, `${dataRel}: must link to /aktuell.json`);
	}

	// 5. Strict glossary document-order audit passes on the whole site including /ki-fragen/ and /en/ask-ai/.
	const auditErrors = await auditBuiltSiteGlossaryOrder(distDir);
	assert.deepEqual(auditErrors, [], `Glossary order violations:\n${auditErrors.join("\n")}`);

	// 6. .htaccess configures CORS * and no-cache for /aktuell.json and CORS * for brief .txt files.
	const htaccess = await readFile(path.join(distDir, ".htaccess"), "utf8");
	assert.ok(htaccess.includes("/aktuell\\.json$"), "Missing .htaccess rule for /aktuell.json");
	assert.ok(
		htaccess.includes("(?:wahlen|en/elections)-[a-z0-9-]+\\.txt$"),
		"Missing .htaccess rule for brief .txt files",
	);
});

test("minimal instance (1 election, without places, without council) builds end-to-end and says so", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-wa-briefs-minimal-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

		const baseDir = path.join(apiDir, "v1/elections/039990001001");
		const catPath = path.join(apiDir, "v1/elections/039990001001.json");
		const cat = JSON.parse(await readFile(catPath, "utf8"));
		const onlyRef = cat.elections[0];
		cat.elections = [onlyRef];
		cat.gaps = [];
		await writeFile(catPath, JSON.stringify(cat, null, 2), "utf8");

		const detailPath = path.join(baseDir, "elections", `${onlyRef.slug}.json`);
		const detail = JSON.parse(await readFile(detailPath, "utf8"));
		detail.previous = null;
		detail.places = [];
		detail.places_findings = [];
		await writeFile(detailPath, JSON.stringify(detail, null, 2), "utf8");

		const turnoutPath = path.join(baseDir, "turnout.json");
		const turnout = JSON.parse(await readFile(turnoutPath, "utf8"));
		turnout.series = turnout.series.filter((s) => s.kind === onlyRef.kind);
		await writeFile(turnoutPath, JSON.stringify(turnout, null, 2), "utf8");

		// Remove optional places, council, coming, direct-votes files.
		for (const opt of ["places.json", "places", "council.json", "coming.json", "direct-votes.json"]) {
			await rm(path.join(baseDir, opt), { recursive: true, force: true });
		}

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Minimal instance build failed:\n${res.stdout}\n${res.stderr}`);

		const deOverview = await readFile(path.join(outDir, "wahlen-kompakt.txt"), "utf8");
		const enOverview = await readFile(path.join(outDir, "en/elections-brief.txt"), "utf8");
		assert.match(deOverview, /keine Ortsteile enthalten/i);
		assert.match(deOverview, /keine Gemeindevertretung enthalten/i);
		assert.match(enOverview, /No places are included/i);
		assert.match(enOverview, /No municipal council is included/i);
		assert.equal(await fileExists(path.join(outDir, "wahlen-orte.txt")), false);
		assert.equal(await fileExists(path.join(outDir, "wahlen-gemeindevertretung.txt")), false);

		const aktuell = JSON.parse(await readFile(path.join(outDir, "aktuell.json"), "utf8"));
		assert.equal(aktuell.elections.length, 1);
		assert.equal(aktuell.briefs.de.length, 4);
		assert.equal(aktuell.briefs.en.length, 4);
		for (const b of [...aktuell.briefs.de, ...aktuell.briefs.en]) {
			assert.equal(await fileExists(resolveDistTarget(outDir, b.path)), true, `Missing minimal brief ${b.path}`);
		}

		const minOpenApi = parseYaml(await readFile(path.join(outDir, "openapi.yaml"), "utf8"));
		for (const absent of [
			"/v1/elections/{ars}/results",
			"/v1/elections/{ars}/places",
			"/v1/elections/{ars}/places/{place}",
			"/v1/elections/{ars}/council",
			"/v1/elections/{ars}/coming",
			"/v1/elections/{ars}/direct-votes",
		]) {
			assert.equal(absent in minOpenApi.paths, false, `Minimal instance openapi.yaml must omit ${absent}`);
		}

		const auditErrors = await auditBuiltSiteGlossaryOrder(outDir);
		assert.deepEqual(auditErrors, [], `Minimal instance glossary violations:\n${auditErrors.join("\n")}`);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

async function listFilesByExt(dir, ext, base = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const out = [];
	for (const ent of entries) {
		const full = path.join(dir, ent.name);
		if (ent.isDirectory()) out.push(...(await listFilesByExt(full, ext, base)));
		else if (ent.isFile() && ent.name.endsWith(ext)) out.push(path.relative(base, full).split(path.sep).join("/"));
	}
	return out.sort();
}

function parseWahlenLatestRewrite(htaccess) {
	const m = htaccess.match(
		/^[\t ]*RewriteRule\s+\^daten\/wahlen\/aktuell\/\(\.\+\)\$\s+(\/daten\/wahlen\/[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+\/)\$1\s+\[E=latest:1,L\]$/m,
	);
	return m ? { prefix: "/daten/wahlen/aktuell/", targetPrefix: m[1] } : null;
}

function resolveDistTargetWithRewrite(distDir, pathname, latestRule) {
	let p = pathname.split("#")[0];
	if (latestRule && p.startsWith(latestRule.prefix) && p.length > latestRule.prefix.length) {
		p = `${latestRule.targetPrefix}${p.slice(latestRule.prefix.length)}`;
	}
	return resolveDistTarget(distDir, p);
}

test("Req 5 addition (built): /daten/wahlen/aktuell/ rewrite, cache rule, both prefixes, /openapi.yaml paths, and release switch", async () => {
	const distDir = ensureFixtureDist();
	const htaccess = await readFile(path.join(distDir, ".htaccess"), "utf8");
	const rule = parseWahlenLatestRewrite(htaccess);
	assert.ok(
		rule,
		"dist/.htaccess must rewrite ^daten/wahlen/aktuell/(.+)$ to /daten/wahlen/2026-03-01.1/$1 [E=latest:1,L]",
	);
	assert.equal(rule.targetPrefix, "/daten/wahlen/2026-03-01.1/");
	assert.match(
		htaccess,
		/<If "%\{REQUEST_URI\} =~ m#\^\/daten\/wahlen\/# && reqenv\('REDIRECT_latest'\) == '1'">[\s\S]*?Header set Cache-Control "public, max-age=300"/,
		"dist/.htaccess must set Cache-Control: public, max-age=300 on /daten/wahlen/aktuell/ rewrites",
	);

	// Every frozen API answer file exists under BOTH dated and /daten/wahlen/aktuell/ prefixes.
	const datedApiRoot = path.join(distDir, "daten/wahlen/2026-03-01.1/api");
	const jsonFiles = await listFilesByExt(datedApiRoot, ".json", datedApiRoot);
	assert.ok(jsonFiles.length >= 10, `Expected >= 10 frozen JSON answers, got ${jsonFiles.length}`);
	for (const rel of jsonFiles) {
		const datedPath = `/daten/wahlen/2026-03-01.1/api/${rel}`;
		const latestPath = `/daten/wahlen/aktuell/api/${rel}`;
		assert.equal(await fileExists(resolveDistTarget(distDir, datedPath)), true, `Missing dated ${datedPath}`);
		assert.equal(
			await fileExists(resolveDistTargetWithRewrite(distDir, latestPath, rule)),
			true,
			`Missing latest ${latestPath}`,
		);
	}

	// Served /openapi.yaml offers only paths that answer on this site (no /results, no '/').
	const openApi = parseYaml(await readFile(path.join(distDir, "openapi.yaml"), "utf8"));
	assert.equal(openApi.servers.length, 2);
	assert.equal(openApi.servers[0].url, `${FIXTURE_ORIGIN}/daten/wahlen/2026-03-01.1/api`);
	assert.equal(openApi.servers[1].url, `${FIXTURE_ORIGIN}/daten/wahlen/aktuell/api`);
	assert.equal("/v1/elections/{ars}/results" in openApi.paths, false, "Served openapi.yaml must omit /results");

	// Every /v1/... path named on the built data pages must exist in the served /openapi.yaml.
	const openApiRegexes = Object.keys(openApi.paths).map((p) => new RegExp(`^${p.replaceAll(/\{[^}]+\}/g, "[^/]+")}$`));
	for (const relData of ["daten/index.html", "en/data/index.html"]) {
		const html = await readFile(path.join(distDir, relData), "utf8");
		const visible = html.replace(/<script[\s\S]*?<\/script>/g, "").replace(/<[^>]+>/g, " ");
		for (const m of visible.matchAll(/\/v1\/[a-zA-Z0-9_{}/.-]+/g)) {
			const clean = m[0].replace(/\.json$/, "").replace(/[.,;:)]+$/, "");
			assert.ok(
				openApiRegexes.some((rx) => rx.test(clean)),
				`${relData} mentions "${clean}" which is not in served /openapi.yaml`,
			);
		}
	}

	// A second build with another release label moves the rewrite to the new release.
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-wa-release-switch-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const allJson = await listFilesByExt(apiDir, ".json", apiDir);
		for (const rel of allJson) {
			const full = path.join(apiDir, rel);
			const raw = await readFile(full, "utf8");
			await writeFile(full, raw.replaceAll("2026-03-01.1", "2026-04-01.1"), "utf8");
		}
		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Second-release build failed:\n${res.stdout}\n${res.stderr}`);
		const ht2 = await readFile(path.join(outDir, ".htaccess"), "utf8");
		const rule2 = parseWahlenLatestRewrite(ht2);
		assert.ok(rule2, "Second build missing /daten/wahlen/aktuell/ rewrite");
		assert.equal(rule2.targetPrefix, "/daten/wahlen/2026-04-01.1/");
		assert.equal(
			await fileExists(resolveDistTargetWithRewrite(outDir, "/daten/wahlen/aktuell/api/v1/elections.json", rule2)),
			true,
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("L4: built synthetic 60-election / 24-gap site emits split briefs + indexes and every .txt address resolves", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-wa-briefs-split60-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");

	try {
		const fix = await loadFixtureInputs();
		const big = buildSynthetic60WithGaps(fix, 24);
		const ars = big.catalogue.area.ars;
		const baseDir = path.join(apiDir, "v1/elections", ars);
		await mkdir(path.join(baseDir, "elections"), { recursive: true });
		await mkdir(path.join(baseDir, "places"), { recursive: true });
		await mkdir(path.join(baseDir, "history"), { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

		await writeFile(
			path.join(apiDir, "v1/elections.json"),
			JSON.stringify({ release: big.catalogue.release, areas: [big.catalogue.area] }),
			"utf8",
		);
		await writeFile(path.join(apiDir, `v1/elections/${ars}.json`), JSON.stringify(big.catalogue), "utf8");
		for (const [slug, detail] of big.detailsBySlug.entries()) {
			await writeFile(path.join(baseDir, "elections", `${slug}.json`), JSON.stringify(detail), "utf8");
		}
		await writeFile(path.join(baseDir, "places.json"), JSON.stringify(big.placeList), "utf8");
		for (const [slug, pDetail] of big.placesBySlug.entries()) {
			await writeFile(path.join(baseDir, "places", `${slug}.json`), JSON.stringify(pDetail), "utf8");
		}
		for (const [kind, hist] of big.historiesByKind.entries()) {
			await writeFile(path.join(baseDir, "history", `${kind}.json`), JSON.stringify(hist), "utf8");
		}
		await writeFile(path.join(baseDir, "turnout.json"), JSON.stringify(big.turnoutHistory), "utf8");
		await writeFile(path.join(baseDir, "council.json"), JSON.stringify(big.council), "utf8");
		await writeFile(path.join(baseDir, "coming.json"), JSON.stringify(big.coming), "utf8");
		await writeFile(path.join(baseDir, "direct-votes.json"), JSON.stringify(big.directVotes), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `60-election split build failed:\n${res.stdout}\n${res.stderr}`);

		const htaccess = await readFile(path.join(outDir, ".htaccess"), "utf8");
		const rule = parseWahlenLatestRewrite(htaccess);
		const txtFiles = await listFilesByExt(outDir, ".txt", outDir);
		const briefTxtFiles = txtFiles.filter((f) => /^(?:wahlen|en\/elections)-[a-z0-9-]+\.txt$/.test(f));
		assert.ok(
			briefTxtFiles.some((f) => f === "wahlen-bundestag-1.txt"),
			"Expected built split part wahlen-bundestag-1.txt",
		);
		assert.ok(
			briefTxtFiles.some((f) => f === "wahlen-bundestag.txt"),
			"Expected built split index wahlen-bundestag.txt",
		);
		assert.ok(
			briefTxtFiles.some((f) => f === "wahlen-orte-1.txt"),
			"Expected built split part wahlen-orte-1.txt",
		);
		assert.ok(
			briefTxtFiles.some((f) => f === "wahlen-luecken.txt"),
			"Expected built wahlen-luecken.txt",
		);

		for (const rel of txtFiles) {
			if (rel === "robots.txt") continue;
			const text = await readFile(path.join(outDir, rel), "utf8");
			if (/^(?:wahlen|en\/elections)-/.test(rel)) {
				assert.ok(text.length <= 9_000, `${rel}: ${text.length} > 9000`);
				const endLine = rel.startsWith("en/") ? "End of file" : "Ende der Datei";
				assert.equal(text.trimEnd().split("\n").at(-1), endLine, `${rel}: wrong last line`);
			}
			const pathsToCheck = /^(?:wahlen|en\/elections)-/.test(rel)
				? [...extractPortalPaths(text), ...extractRelativePortalPaths(text)]
				: extractPortalPaths(text);
			for (const p of pathsToCheck) {
				assert.equal(
					await fileExists(resolveDistTargetWithRewrite(outDir, p, rule)),
					true,
					`${rel}: referenced address ${p} missing in built 60-election dist/`,
				);
			}
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("/ki-fragen/ and /en/ask-ai/ pass axe-core (light/dark, 320 & 1280 px), copy interaction, and no-JS fallback", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const theme of ["light", "dark"]) {
		for (const width of [320, 1280]) {
			await browser.setViewport(width, 900);
			for (const route of ["/ki-fragen/", "/en/ask-ai/"]) {
				await browser.goto(`${server.origin}${route}`);
				if (theme === "dark") {
					await browser.eval(`document.documentElement.dataset.theme = "dark"`);
				}
				const overflow = await browser.eval(
					"document.documentElement.scrollWidth > document.documentElement.clientWidth",
				);
				assert.equal(overflow, false, `${route} (${theme} @${width}px): horizontal overflow`);
				await runAxe(`${route} (${theme} @${width}px)`);
			}
		}
	}

	// Copy button interaction (mock clipboard to verify exact copied payload & live-region confirmation).
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/ki-fragen/`);
	const copyResult = await browser.eval(`(async () => {
		let captured = "";
		Object.defineProperty(navigator, "clipboard", {
			configurable: true,
			value: { writeText: async (txt) => { captured = txt; } },
		});
		const btn = document.querySelector("[data-copy-prompt-btn]");
		btn.click();
		await new Promise((r) => setTimeout(r, 60));
		const status = btn.closest("[data-copy-control]").querySelector("[data-copy-status]").textContent;
		const hasCopied = btn.hasAttribute("data-copied");
		const qBtn = document.querySelector("[data-copy-question-btn]");
		let qCaptured = "";
		navigator.clipboard.writeText = async (txt) => { qCaptured = txt; };
		qBtn.click();
		await new Promise((r) => setTimeout(r, 60));
		return { captured, status, hasCopied, qCaptured };
	})()`);
	assert.equal(copyResult.hasCopied, true, "Primary copy button must set data-copied");
	assert.match(copyResult.status, /Kopiert\./);
	assert.ok(copyResult.captured.includes(`${FIXTURE_ORIGIN}/wahlen-kompakt.txt`));
	assert.ok(copyResult.qCaptured.includes(`${FIXTURE_ORIGIN}/wahlen-`));

	// Without JavaScript: copy controls stay hidden, <noscript> hint and prompt text stay visible.
	await withoutScript(browser, async (page) => {
		await page.setViewport(320, 800);
		await page.goto(`${server.origin}/ki-fragen/`);
		const noJs = await page.eval(`(() => ({
			copyHidden: getComputedStyle(document.querySelector("[data-copy-control]")).display === "none",
			promptLen: (document.querySelector("[data-prompt-box]")?.textContent ?? "").trim().length,
			hasHint: Boolean(document.querySelector("noscript")),
			overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
		}))()`);
		assert.equal(noJs.copyHidden, true, "Copy buttons must be hidden without JavaScript");
		assert.ok(noJs.promptLen > 100, "Prompt text must remain visible without JavaScript");
		assert.equal(noJs.overflow, false, "No-JS /ki-fragen/ must not overflow at 320 px");
	});
});
