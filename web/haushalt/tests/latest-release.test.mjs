// Verification tests for hh-web-latest:
// 1. Fixed newest-release addresses (/daten/aktuell/..., /daten/bevoelkerung/aktuell/...,
//    /daten/finanzstatistik/aktuell/...) via internal .htaccess rewrites (status 200,
//    same body/CORS/type, short cache time, 404 when missing; labelled addresses stay immutable).
// 2. Pages link fixed addresses everywhere except where the label is the point
//    (/daten/, /en/data/, /llms.txt, OpenAPI documents),
//    where both addresses stand with a one-sentence citation rule.
// 3. Footer and print line name no release label and no release date; "Quellen und Daten"
//    leads to the page that does.
// 4. Two builds from identical answers differing only in release label and release date
//    differ only in the explicitly named short list of files (including annual-accounts
//    and expense-kind pages).
// 5. Upload order in deploy-sync.mjs: release folders -> _astro/ -> pages -> .htaccess -> deletions -> manifest.
// 6. Test web servers (startDistServer, startStaticServer) honour the fixed addresses
//    and derive Cache-Control / CORS from the built .htaccess rules.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { MANIFEST_VERSION, renderLftpScript, selectDeployPlan } from "web-shared/scripts/deploy-sync";
import YAML from "yaml";
import astroConfig from "../astro.config.mjs";
import { startStaticServer } from "../scripts/check-llms-urls.mjs";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { startDistServer } from "./helpers/chrome.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(here, "..");
const astroCache = path.join(pkgRoot, ".astro");
const fixtureRoot = path.join(here, "fixture");
const fixtureApiDir = path.join(fixtureRoot, "api");
const fixtureTaxesRoot = path.join(here, "fixture-taxes");
const popFixtureRoot = path.join(fixtureRoot, "population");
const popFixtureApiDir = path.join(popFixtureRoot, "api");
const fsFixtureRoot = path.join(fixtureRoot, "finanzstatistik");
const fsFixtureApiDir = path.join(fsFixtureRoot, "api");
const siteOrigin = new URL(astroConfig.site).origin;

async function collectFiles(dir, prefix = "") {
	const entries = await readdir(dir, { withFileTypes: true });
	const out = [];
	for (const entry of entries) {
		const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			out.push(...(await collectFiles(full, rel)));
		} else if (entry.isFile()) {
			out.push(rel);
		}
	}
	return out.sort();
}

/** Rewrite release.label and release.released_at across every JSON file in a copied release folder. */
async function relabelReleaseTree(releaseDir, newLabel, newReleasedAt) {
	const files = await collectFiles(releaseDir);
	for (const rel of files) {
		if (!rel.endsWith(".json")) continue;
		const full = path.join(releaseDir, rel);
		const doc = JSON.parse(await readFile(full, "utf8"));
		let changed = false;
		if (doc && typeof doc === "object") {
			if (typeof doc.release === "string") {
				doc.release = newLabel;
				changed = true;
			} else if (doc.release && typeof doc.release === "object") {
				if (typeof doc.release.label === "string") {
					doc.release.label = newLabel;
					changed = true;
				}
				if (typeof doc.release.released_at === "string") {
					doc.release.released_at = newReleasedAt;
					changed = true;
				}
			}
			if (typeof doc.released_at === "string") {
				doc.released_at = newReleasedAt;
				changed = true;
			}
			if (typeof doc.version === "string" && /^\d{4}-\d{2}-\d{2}\.\d+$/.test(doc.version)) {
				doc.version = newLabel;
				changed = true;
			}
		}
		if (changed) {
			await writeFile(full, `${JSON.stringify(doc, null, 2)}\n`, "utf8");
		}
	}
}

/** Stage release files and frozen api/ trees into dist/daten/... matching haushalt.yml. */
async function stageReleaseIntoDist(distDir, relTarget, releaseDir) {
	const targetDir = path.join(distDir, relTarget);
	await mkdir(targetDir, { recursive: true });
	await cp(path.join(releaseDir, "api"), path.join(targetDir, "api"), { recursive: true });
	const manifestRaw = await readFile(path.join(releaseDir, "manifest.json"), "utf8");
	await writeFile(path.join(targetDir, "manifest.json"), manifestRaw, "utf8");
	const manifest = JSON.parse(manifestRaw);
	for (const entry of manifest.files ?? []) {
		if (typeof entry.path !== "string" || entry.path.includes("/")) continue;
		const srcPath = path.join(releaseDir, entry.path);
		const dstPath = path.join(targetDir, entry.path);
		try {
			await cp(srcPath, dstPath);
		} catch {
			await writeFile(dstPath, `stub,${entry.path}\n`, "utf8");
		}
	}
}

/** Build the 3 Review 1 F2 .htaccess mutations that silently make /daten/.../aktuell/ immutable. */
function makeBrokenLatestCacheMutations(htaccess) {
	const immutableBlockRe =
		/<If "%\{REQUEST_URI\} =~ m#\^\/daten\/\(\?:[^"]+#">\r?\nHeader set Cache-Control "public, max-age=31536000, immutable"\r?\n<\/If>/;
	const shortBlockRe =
		/<If "%\{REQUEST_URI\} =~ m#\^\/daten\/# && reqenv\('REDIRECT_latest'\) == '1'">\r?\nHeader set Cache-Control "public, max-age=300"\r?\n<\/If>/;
	const immutableMatch = htaccess.match(immutableBlockRe);
	const shortMatch = htaccess.match(shortBlockRe);
	assert.ok(immutableMatch, "expected dated-release immutable <If> block in .htaccess");
	assert.ok(shortMatch, "expected /aktuell/ short Cache-Control <If> block in .htaccess");

	// 1. Short rule moved before immutable rule (Apache then applies immutable last).
	const swapped = htaccess
		.replace(shortMatch[0], "__SHORT_PLACEHOLDER__")
		.replace(immutableMatch[0], `${shortMatch[0]}\n${immutableMatch[0]}`)
		.replace(/\r?\n?__SHORT_PLACEHOLDER__/, "");

	// 2. reqenv('REDIRECT_latest') replaced by reqenv('latest'), which is unset after internal redirect.
	const wrongVar = htaccess.replace(shortMatch[0], shortMatch[0].replace("REDIRECT_latest", "latest"));

	// 3. Impossible condition on the short rule.
	const impossible = htaccess.replace(shortMatch[0], shortMatch[0].replace("== '1'", "== 'never'"));

	return [
		["short <If> moved before immutable <If>", swapped],
		["reqenv('REDIRECT_latest') replaced with reqenv('latest')", wrongVar],
		["impossible condition on short <If>", impossible],
	];
}

describe("hh-web-latest: fixed newest-release addresses and minimal release diffs", () => {
	let tmpRoot;
	let distA;
	let distB;
	let servedDist;
	let htaccessA;

	before(async () => {
		await mkdir(astroCache, { recursive: true });
		tmpRoot = await mkdtemp(path.join(astroCache, "latest-release-"));
		distA = path.join(tmpRoot, "dist-a");
		distB = path.join(tmpRoot, "dist-b");
		servedDist = path.join(tmpRoot, "dist-served");

		// Build A from the checked-in fixture releases.
		buildSiteToOutDir(fixtureApiDir, distA, {
			BEVOELKERUNG_API_DIR: popFixtureApiDir,
			FINANZSTATISTIK_API_DIR: fsFixtureApiDir,
		});

		// Build B from an exact copy where ONLY release.label and release.released_at changed across all three datasets.
		const copyRoot = path.join(tmpRoot, "fixture-b");
		await cp(fixtureRoot, copyRoot, { recursive: true });
		await relabelReleaseTree(path.join(copyRoot, "api"), "2026-02-01.1", "2026-02-01T12:00:00Z");
		const copyBudgetManifest = JSON.parse(await readFile(path.join(copyRoot, "manifest.json"), "utf8"));
		copyBudgetManifest.release = "2026-02-01.1";
		await writeFile(path.join(copyRoot, "manifest.json"), `${JSON.stringify(copyBudgetManifest, null, 2)}\n`, "utf8");
		await relabelReleaseTree(path.join(copyRoot, "population"), "2026-02-02.1", "2026-02-02T12:00:00Z");
		await relabelReleaseTree(path.join(copyRoot, "finanzstatistik"), "2026-02-03.1", "2026-02-03T12:00:00Z");

		buildSiteToOutDir(path.join(copyRoot, "api"), distB, {
			BEVOELKERUNG_API_DIR: path.join(copyRoot, "population", "api"),
			FINANZSTATISTIK_API_DIR: path.join(copyRoot, "finanzstatistik", "api"),
		});

		htaccessA = await readFile(path.join(distA, ".htaccess"), "utf8");

		await cp(distA, servedDist, { recursive: true });
		await stageReleaseIntoDist(servedDist, "daten/2026-01-15.1", fixtureRoot);
		await stageReleaseIntoDist(servedDist, "daten/bevoelkerung/2026-01-20.1", popFixtureRoot);
		await stageReleaseIntoDist(servedDist, "daten/finanzstatistik/2026-01-25.1", fsFixtureRoot);
	});

	after(async () => {
		if (tmpRoot) {
			await rm(tmpRoot, { recursive: true, force: true });
		}
	});

	it("Reqs 1–4: .htaccess rewrites, ordinary pages, data pages, llms.txt, OpenAPI docs, and exact 26-file release diff", async () => {
		// --- Req 1: .htaccess carries internal rewrites (not redirects) ---
		assert.match(
			htaccessA,
			/^RewriteRule\s+\^daten\/aktuell\/\(\.\+\)\$\s+\/daten\/2026-01-15\.1\/\$1\s+\[E=latest:1,L\]$/m,
			".htaccess must internally rewrite /daten/aktuell/ to the newest budget release without R= redirect",
		);
		assert.match(
			htaccessA,
			/^RewriteRule\s+\^daten\/bevoelkerung\/aktuell\/\(\.\+\)\$\s+\/daten\/bevoelkerung\/2026-01-20\.1\/\$1\s+\[E=latest:1,L\]$/m,
			".htaccess must internally rewrite /daten/bevoelkerung/aktuell/ to the newest population release",
		);
		assert.match(
			htaccessA,
			/^RewriteRule\s+\^daten\/finanzstatistik\/aktuell\/\(\.\+\)\$\s+\/daten\/finanzstatistik\/2026-01-25\.1\/\$1\s+\[E=latest:1,L\]$/m,
			".htaccess must internally rewrite /daten/finanzstatistik/aktuell/ to the newest finance-stats release",
		);

		// --- Req 2 & 3: Ordinary pages link fixed addresses and carry no release label/date in footer or print line ---
		const homeHtml = await readFile(path.join(distA, "index.html"), "utf8");
		const yearHtml = await readFile(path.join(distA, "2026", "index.html"), "utf8");
		const unitHtml = await readFile(path.join(distA, "2026", "einheit", "produktbudget-11101", "index.html"), "utf8");
		const statsHtml = await readFile(path.join(distA, "statistik", "index.html"), "utf8");
		const devHtml = await readFile(path.join(distA, "verlauf", "index.html"), "utf8");

		for (const [name, html] of [
			["/", homeHtml],
			["/2026/", yearHtml],
			["/2026/einheit/produktbudget-11101/", unitHtml],
			["/statistik/", statsHtml],
			["/verlauf/", devHtml],
		]) {
			assert.doesNotMatch(html, /class="foot-meta/, `${name}: footer must not carry .foot-meta release line`);
			assert.equal(html.includes("2026-01-15.1"), false, `${name}: must not embed budget release label`);
			assert.equal(html.includes("2026-01-20.1"), false, `${name}: must not embed population release label`);
			assert.equal(html.includes("2026-01-25.1"), false, `${name}: must not embed finance-stats release label`);
			assert.equal(html.includes("15. Januar 2026"), false, `${name}: must not embed budget release date`);
			assert.ok(
				html.includes('href="/daten/aktuell/LICENSE.txt"'),
				`${name}: footer LICENSE.txt link must use fixed /daten/aktuell/LICENSE.txt`,
			);
			assert.ok(html.includes('href="/daten/"'), `${name}: footer must link "Quellen und Daten" (/daten/)`);
			const printMeta = html.match(/<p\b[^>]*data-print-meta[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			assert.ok(printMeta.includes("https://"), `${name}: print line keeps full page URL`);
			assert.doesNotMatch(printMeta, /Release|2026-01-15\.1/, `${name}: print line names no release label`);
		}

		assert.ok(
			yearHtml.includes(`${siteOrigin}/daten/aktuell/api/v1/budget/999990000000/plans/2026/lenses/task.json`),
			"/2026/ must link the fixed /daten/aktuell/api/... address",
		);
		assert.ok(
			unitHtml.includes(
				`${siteOrigin}/daten/aktuell/api/v1/budget/999990000000/plans/2026/units/produktbudget-11101.json`,
			),
			"unit page must link the fixed /daten/aktuell/api/... address",
		);
		assert.ok(
			statsHtml.includes(`${siteOrigin}/daten/finanzstatistik/aktuell/api/v1/finance-stats/999990000000.json`),
			"/statistik/ must link the fixed /daten/finanzstatistik/aktuell/api/... address",
		);
		assert.ok(
			devHtml.includes(`${siteOrigin}/daten/finanzstatistik/aktuell/api/v1/finance-stats/999990000000.json`),
			"/verlauf/ must link the fixed /daten/finanzstatistik/aktuell/api/... address",
		);

		// --- Req 2: Data pages, llms.txt, and OpenAPI docs show BOTH addresses + citation sentence ---
		for (const [locale, rel] of [
			["de", "daten/index.html"],
			["en", "en/data/index.html"],
		]) {
			const html = await readFile(path.join(distA, rel), "utf8");
			assert.ok(html.includes("/daten/aktuell/"), `${rel}: must show fixed budget prefix`);
			assert.ok(html.includes("/daten/2026-01-15.1/"), `${rel}: must show labelled budget prefix`);
			assert.ok(html.includes("/daten/bevoelkerung/aktuell/"), `${rel}: must show fixed population prefix`);
			assert.ok(html.includes("/daten/bevoelkerung/2026-01-20.1/"), `${rel}: must show labelled population prefix`);
			assert.ok(html.includes("/daten/finanzstatistik/aktuell/"), `${rel}: must show fixed finance-stats prefix`);
			assert.ok(
				html.includes("/daten/finanzstatistik/2026-01-25.1/"),
				`${rel}: must show labelled finance-stats prefix`,
			);
			assert.match(
				html,
				locale === "de" ? /Zitieren|zitieren/ : /\bcit(?:e|ing)\b/i,
				`${rel}: must state which address to cite`,
			);
		}

		const llmsTxt = await readFile(path.join(distA, "llms.txt"), "utf8");
		assert.ok(llmsTxt.includes("/daten/aktuell/api"), "llms.txt must name fixed budget API prefix");
		assert.ok(llmsTxt.includes("/daten/2026-01-15.1/api"), "llms.txt must name labelled budget API prefix");
		assert.ok(llmsTxt.includes("/daten/bevoelkerung/aktuell/api"), "llms.txt must name fixed population API prefix");
		assert.ok(
			llmsTxt.includes("/daten/finanzstatistik/aktuell/api"),
			"llms.txt must name fixed finance-stats API prefix",
		);
		assert.match(llmsTxt, /\bcite\b/i, "llms.txt must state which address to cite");

		for (const [specRel, labelledUrl, latestUrl] of [
			["openapi.yaml", `${siteOrigin}/daten/2026-01-15.1/api`, `${siteOrigin}/daten/aktuell/api`],
			[
				"bevoelkerung.openapi.yaml",
				`${siteOrigin}/daten/bevoelkerung/2026-01-20.1/api`,
				`${siteOrigin}/daten/bevoelkerung/aktuell/api`,
			],
			[
				"finanzstatistik.openapi.yaml",
				`${siteOrigin}/daten/finanzstatistik/2026-01-25.1/api`,
				`${siteOrigin}/daten/finanzstatistik/aktuell/api`,
			],
		]) {
			const doc = YAML.parse(await readFile(path.join(distA, specRel), "utf8"));
			const urls = doc.servers.map((s) => s.url);
			assert.ok(urls.includes(labelledUrl), `${specRel}: servers must include labelled URL ${labelledUrl}`);
			assert.ok(urls.includes(latestUrl), `${specRel}: servers must include fixed URL ${latestUrl}`);
			const combinedDesc = doc.servers.map((s) => s.description ?? "").join(" ");
			assert.match(combinedDesc, /\bcite\b/i, `${specRel}: server description must state which address to cite`);
		}

		// --- Req 4: Exact file diff between Build A and Build B ---
		const filesA = await collectFiles(distA);
		const filesB = await collectFiles(distB);
		assert.deepEqual(filesB, filesA, "builds with only label/date changed must emit the exact same file set");

		// Explicit allowlist of files permitted to differ when only release label & date change, with reasons:
		/** @type {Record<string, string>} */
		const allowedDiffReasons = {
			".htaccess": "internal rewrites for /daten/.../aktuell/ point at the newest release label",
			"sitemap.xml": "carries release date as <lastmod>",
			"daten/index.html": "German data page prints release labels, release dates and labelled URLs",
			"en/data/index.html": "English data page prints release labels, release dates and labelled URLs",
			"llms.txt": "machine discovery guide prints release labels, dates and labelled URLs",
			"openapi.yaml": "OpenAPI servers block names the active budget release label",
			"bevoelkerung.openapi.yaml": "OpenAPI servers block names the active population release label",
			"finanzstatistik.openapi.yaml": "OpenAPI servers block names the active finance-stats release label",
			"glossar.json": "machine catalogue carries top-level release metadata",
			"themen.json": "machine catalogue carries top-level release metadata",
			"haushalt-kompakt.txt": "German assistant brief names release label and date",
			"haushalt-schulden.txt": "German assistant brief names release label and date",
			"haushalt-steuern.txt": "German assistant brief names release label and date",
			"haushalt-aufgaben.txt": "German assistant brief names release label and date",
			"haushalt-themen.txt": "German assistant brief names release label and date",
			"haushalt-einheiten.txt": "German assistant brief names release label and date",
			"haushalt-investitionen.txt": "German assistant brief names release label and date",
			"haushalt-nachtrag.txt": "German assistant brief names release label and date",
			"haushalt-begriffe.txt": "German assistant brief names release label and date",
			"en/budget-brief.txt": "English assistant brief names release label and date",
			"en/budget-debt.txt": "English assistant brief names release label and date",
			"en/budget-taxes.txt": "English assistant brief names release label and date",
			"en/budget-tasks.txt": "English assistant brief names release label and date",
			"en/budget-topics.txt": "English assistant brief names release label and date",
			"en/budget-units.txt": "English assistant brief names release label and date",
			"en/budget-investments.txt": "English assistant brief names release label and date",
			"en/budget-supplements.txt": "English assistant brief names release label and date",
			"en/budget-terms.txt": "English assistant brief names release label and date",
		};

		const differing = [];
		for (const rel of filesA) {
			const bufA = await readFile(path.join(distA, rel));
			const bufB = await readFile(path.join(distB, rel));
			if (!bufA.equals(bufB)) {
				differing.push(rel);
			}
		}
		const unexpected = differing.filter((rel) => !(rel in allowedDiffReasons));
		assert.deepEqual(
			unexpected,
			[],
			`Unexpected files differed when only release label and release date changed:\n${unexpected.join("\n")}`,
		);
		const expectedDiffSet = Object.keys(allowedDiffReasons).sort();
		assert.deepEqual(
			differing.sort(),
			expectedDiffSet,
			"Every file in the named allowlist should account for the release-label/date diff",
		);
		assert.ok(
			filesA.length - differing.length > 200,
			`Expected > 200 byte-identical pages/assets across release label change (got ${filesA.length - differing.length})`,
		);
	});

	it("every assistant text brief names the release in its head and spends no room on data addresses", async () => {
		const briefFiles = (await collectFiles(distA)).filter(
			(rel) => /^haushalt-[a-z0-9-]+\.txt$/.test(rel) || /^en\/budget-[a-z0-9-]+\.txt$/.test(rel),
		);
		assert.ok(briefFiles.length >= 16, `expected >= 16 assistant text briefs, got ${briefFiles.length}`);
		for (const briefRel of briefFiles) {
			const text = await readFile(path.join(distA, briefRel), "utf8");
			const head = text.split("\n").slice(0, 4).join("\n");
			assert.ok(head.includes("2026-01-15.1"), `${briefRel}: head must name the release`);
			assert.doesNotMatch(text, /\/daten\/(?:aktuell|\d{4}-)/, `${briefRel}: carries a data address`);
			assert.ok(text.length <= 9_000, `${briefRel}: must stay <= 9,000 chars (got ${text.length})`);
		}
	});

	it("Reqs 1 & 6 (F2): test servers honour /daten/.../aktuell/ rewrites and derive Cache-Control and CORS from .htaccess", async () => {
		for (const [serverName, startFn] of [
			["startDistServer", () => startDistServer(servedDist)],
			["startStaticServer", () => startStaticServer(servedDist)],
		]) {
			const srv = await startFn();
			const baseUrl = srv.origin ?? srv.baseUrl;
			try {
				for (const [latestPath, labelledPath] of [
					["/daten/aktuell/manifest.json", "/daten/2026-01-15.1/manifest.json"],
					["/daten/aktuell/api/v1/budget.json", "/daten/2026-01-15.1/api/v1/budget.json"],
					[
						"/daten/bevoelkerung/aktuell/api/v1/population.json",
						"/daten/bevoelkerung/2026-01-20.1/api/v1/population.json",
					],
					[
						"/daten/finanzstatistik/aktuell/api/v1/finance-stats.json",
						"/daten/finanzstatistik/2026-01-25.1/api/v1/finance-stats.json",
					],
				]) {
					const [resLatest, resLabelled] = await Promise.all([
						fetch(`${baseUrl}${latestPath}`, { redirect: "manual" }),
						fetch(`${baseUrl}${labelledPath}`, { redirect: "manual" }),
					]);
					assert.equal(resLatest.status, 200, `${serverName}: ${latestPath} must return 200 (not redirect)`);
					assert.equal(resLabelled.status, 200, `${serverName}: ${labelledPath} must return 200`);
					assert.equal(
						await resLatest.text(),
						await resLabelled.text(),
						`${serverName}: ${latestPath} body must match ${labelledPath}`,
					);
					assert.equal(
						resLatest.headers.get("content-type"),
						resLabelled.headers.get("content-type"),
						`${serverName}: ${latestPath} content-type must match ${labelledPath}`,
					);
					assert.equal(
						resLatest.headers.get("access-control-allow-origin"),
						"*",
						`${serverName}: ${latestPath} must carry CORS *`,
					);
					assert.equal(
						resLabelled.headers.get("access-control-allow-origin"),
						"*",
						`${serverName}: ${labelledPath} must carry CORS *`,
					);
					assert.equal(
						resLatest.headers.get("cache-control"),
						"public, max-age=300",
						`${serverName}: ${latestPath} must carry short Cache-Control from .htaccess`,
					);
					assert.equal(
						resLabelled.headers.get("cache-control"),
						"public, max-age=31536000, immutable",
						`${serverName}: ${labelledPath} must stay immutable`,
					);
				}
				const missingRes = await fetch(`${baseUrl}/daten/aktuell/does-not-exist.json`, { redirect: "manual" });
				assert.equal(missingRes.status, 404, `${serverName}: missing file under /daten/aktuell/ must return 404`);
				assert.equal(
					missingRes.headers.get("access-control-allow-origin"),
					null,
					`${serverName}: 404 under /daten/aktuell/ must not leak CORS *`,
				);
			} finally {
				await srv.close();
			}
		}

		// Mutate .htaccess in all 3 Review 1 F2 ways: both servers must reflect the broken rule
		// (returning immutable instead of max-age=300), proving they evaluate .htaccess rather than hardcoding it.
		const mutations = makeBrokenLatestCacheMutations(htaccessA);
		for (let i = 0; i < mutations.length; i += 1) {
			const [label, brokenHtaccess] = mutations[i];
			const mutDir = path.join(tmpRoot, `dist-mut-${i}`);
			await cp(servedDist, mutDir, { recursive: true });
			await writeFile(path.join(mutDir, ".htaccess"), brokenHtaccess, "utf8");
			for (const [serverName, startFn] of [
				["startDistServer", () => startDistServer(mutDir)],
				["startStaticServer", () => startStaticServer(mutDir)],
			]) {
				const srv = await startFn();
				const baseUrl = srv.origin ?? srv.baseUrl;
				try {
					const res = await fetch(`${baseUrl}/daten/aktuell/manifest.json`, { redirect: "manual" });
					assert.equal(res.status, 200);
					assert.equal(
						res.headers.get("cache-control"),
						"public, max-age=31536000, immutable",
						`${serverName} (${label}): must evaluate broken .htaccess to immutable rather than hardcoding max-age=300`,
					);
				} finally {
					await srv.close();
				}
			}
		}
	});

	it("Req 4 (F5): annual-accounts and expense-kind pages (fixture-taxes) stay byte-identical on label and date change", async () => {
		const taxesTmp = path.join(tmpRoot, "taxes");
		const srcA = path.join(taxesTmp, "fixture-a");
		const srcB = path.join(taxesTmp, "fixture-b");
		const popB = path.join(taxesTmp, "pop-b");
		const fsB = path.join(taxesTmp, "fs-b");
		const taxesDistA = path.join(taxesTmp, "dist-a");
		const taxesDistB = path.join(taxesTmp, "dist-b");

		await cp(fixtureTaxesRoot, srcA, { recursive: true });
		// Populate expense-kind items on accounts/2025.json so ExpenseKind.astro pages are built too.
		const acc2025Path = path.join(srcA, "api/v1/budget/999990000000/accounts/2025.json");
		const acc2025 = JSON.parse(await readFile(acc2025Path, "utf8"));
		const setItems = (rowNum, items) => {
			const row = acc2025.result.find((r) => r.row === rowNum);
			assert.ok(row, `accounts/2025.json missing row ${rowNum}`);
			row.items = items;
		};
		setItems(11, [
			{
				item: "5012000",
				label: "Dienstaufwendungen Arbeitnehmer",
				page: 14,
				amounts: [8_000_000, 7_000_000, 7_600_000, 0],
			},
			{
				item: "5051000",
				label: "Zuführungen zu Pensionsrückstellungen",
				page: 14,
				amounts: [1_120_045, 900_000, 1_000_000, 0],
			},
		]);
		setItems(13, [
			{
				item: "5241000",
				label: "Bewirtschaftung der Grundstücke und baulichen Anlagen",
				page: 15,
				amounts: [2_040_000, 1_900_000, 2_000_000, 0],
			},
		]);
		setItems(14, [{ item: "5711001", label: "", page: 15, amounts: [1_120_000, 1_050_000, 1_080_000, 0] }]);
		await writeFile(acc2025Path, `${JSON.stringify(acc2025, null, 2)}\n`, "utf8");

		buildSiteToOutDir(path.join(srcA, "api"), taxesDistA, {
			BEVOELKERUNG_API_DIR: popFixtureApiDir,
			FINANZSTATISTIK_API_DIR: fsFixtureApiDir,
		});

		await cp(srcA, srcB, { recursive: true });
		await cp(popFixtureRoot, popB, { recursive: true });
		await cp(fsFixtureRoot, fsB, { recursive: true });

		await relabelReleaseTree(path.join(srcB, "api"), "2026-03-01.1", "2026-03-01T12:00:00Z");
		const manifest = JSON.parse(await readFile(path.join(srcB, "manifest.json"), "utf8"));
		manifest.release = "2026-03-01.1";
		await writeFile(path.join(srcB, "manifest.json"), `${JSON.stringify(manifest, null, 2)}\n`, "utf8");
		await relabelReleaseTree(popB, "2026-03-02.1", "2026-03-02T12:00:00Z");
		await relabelReleaseTree(fsB, "2026-03-03.1", "2026-03-03T12:00:00Z");

		buildSiteToOutDir(path.join(srcB, "api"), taxesDistB, {
			BEVOELKERUNG_API_DIR: path.join(popB, "api"),
			FINANZSTATISTIK_API_DIR: path.join(fsB, "api"),
		});

		const filesA = await collectFiles(taxesDistA);
		const filesB = await collectFiles(taxesDistB);
		assert.deepEqual(filesB, filesA, "fixture-taxes builds must emit identical file set");

		// Confirm ExpenseKind.astro and accounts-year Income/Investments/Lens pages were actually built.
		const expenseKindPages = filesA.filter((rel) => /^(?:en\/)?2025\/(?:ausgaben|expenses)\//.test(rel));
		const incomeKindPages = filesA.filter((rel) => /^(?:en\/)?2025\/(?:einnahmen|income)\//.test(rel));
		assert.ok(expenseKindPages.length >= 6, `expected >= 6 expense-kind pages, got ${expenseKindPages.length}`);
		assert.ok(incomeKindPages.length >= 4, `expected >= 4 accounts-year income pages, got ${incomeKindPages.length}`);
		assert.ok(filesA.includes("2025/investitionen/index.html"), "expected accounts-year investments page");
		assert.ok(filesA.includes("2025/index.html"), "expected accounts-year root page");

		const allowedDiffs = new Set([
			".htaccess",
			"sitemap.xml",
			"daten/index.html",
			"en/data/index.html",
			"llms.txt",
			"openapi.yaml",
			"bevoelkerung.openapi.yaml",
			"finanzstatistik.openapi.yaml",
			"glossar.json",
			"themen.json",
			...filesA.filter((rel) => /^haushalt-[a-z0-9-]+\.txt$/.test(rel) || /^en\/budget-[a-z0-9-]+\.txt$/.test(rel)),
		]);

		const differing = [];
		for (const rel of filesA) {
			const bufA = await readFile(path.join(taxesDistA, rel));
			const bufB = await readFile(path.join(taxesDistB, rel));
			if (!bufA.equals(bufB)) differing.push(rel);
		}
		const unexpected = differing.filter((rel) => !allowedDiffs.has(rel));
		assert.deepEqual(
			unexpected,
			[],
			`Unexpected fixture-taxes files differed on release label/date change:\n${unexpected.join("\n")}`,
		);
		assert.deepEqual(differing.sort(), [...allowedDiffs].sort());
	});

	it("Req 5: deploy-sync.mjs uploads release folders, then pages, then .htaccess last before deletions (incremental and full)", () => {
		const hash = (ch) => ch.repeat(64);
		const remote = {
			version: MANIFEST_VERSION,
			files: {
				".htaccess": hash("0"),
				"_astro/Layout.aaa.css": hash("1"),
				"daten/2026-01-15.1/manifest.json": hash("2"),
				"daten/index.html": hash("3"),
				"index.html": hash("4"),
			},
		};
		const local = {
			version: MANIFEST_VERSION,
			files: {
				".htaccess": hash("9"),
				"_astro/Layout.aaa.css": hash("1"),
				"daten/2026-02-01.1/manifest.json": hash("8"),
				"daten/index.html": hash("7"),
				"index.html": hash("4"),
			},
		};

		// Incremental mode: release folders -> remove manifest -> pages -> .htaccess -> write manifest
		const incPlan = selectDeployPlan(local, remote);
		assert.deepEqual(incPlan.releaseUploads, ["daten/2026-02-01.1/manifest.json"]);
		assert.deepEqual(incPlan.pageUploads, ["daten/index.html"]);
		assert.deepEqual(incPlan.htaccessUploads, [".htaccess"]);
		assert.deepEqual(incPlan.preservedReleases, ["daten/2026-01-15.1/manifest.json"]);
		assert.deepEqual(incPlan.deletions, []);

		const incLines = renderLftpScript(incPlan, {
			distDir: "/dist",
			stageDir: "/stage",
			manifestPath: "/tmp/manifest.json",
		})
			.split("\n")
			.map((l) => l.trim())
			.filter((l) => l && !l.startsWith("#"));
		const incDatenIdx = incLines.findIndex((l) => l.includes("/daten/' ./daten/"));
		const incPagesIdx = incLines.findIndex((l) => l.includes("/pages/' ./"));
		const incHtaccessIdx = incLines.findIndex((l) => l.startsWith("put ") && l.endsWith("-o './.htaccess'"));
		const incManifestIdx = incLines.findIndex(
			(l) => l.startsWith("put ") && l.endsWith("-o './.deploy-manifest.json'"),
		);

		assert.ok(incDatenIdx >= 0, "incremental: must upload release folder");
		assert.ok(incPagesIdx > incDatenIdx, "incremental: pages must upload after release folder");
		assert.ok(incHtaccessIdx > incPagesIdx, "incremental: .htaccess must upload strictly AFTER pages");
		assert.ok(incManifestIdx > incHtaccessIdx, "incremental: manifest must upload after .htaccess");

		// Full mode: release folders -> _astro/ -> pages (excluding .htaccess) -> .htaccess -> deletions -> write manifest
		const fullPlan = selectDeployPlan(local, null);
		const fullLines = renderLftpScript(fullPlan, {
			distDir: "/dist",
			stageDir: "/stage",
			manifestPath: "/tmp/manifest.json",
		})
			.split("\n")
			.map((l) => l.trim())
			.filter((l) => l && !l.startsWith("#"));
		const fullDatenIdx = fullLines.findIndex((l) => l.includes("'/dist/daten/' ./daten/"));
		const fullPagesIdx = fullLines.findIndex(
			(l) => l.startsWith("mirror ") && l.includes("'/dist/' ./") && !l.includes("--delete"),
		);
		const fullHtaccessIdx = fullLines.findIndex((l) => l.startsWith("put ") && l.endsWith("-o './.htaccess'"));
		const fullDeleteIdx = fullLines.findIndex((l) => l.startsWith("mirror ") && l.includes("--delete"));

		assert.ok(fullDatenIdx >= 0 && fullPagesIdx > fullDatenIdx);
		assert.match(
			fullLines[fullPagesIdx],
			/--exclude\s+'?\^\\\.htaccess\$'?/,
			"full pages mirror must exclude .htaccess",
		);
		assert.ok(fullHtaccessIdx > fullPagesIdx, "full: .htaccess must upload strictly AFTER pages");
		assert.ok(fullDeleteIdx > fullHtaccessIdx, "full: deletions must run after .htaccess");
	});
});
