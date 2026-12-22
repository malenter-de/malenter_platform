// Verification suite for hh-web-legal:
// - Req 1: dl-de/by-2-0 attribution, SPDX licence links, per-resident footer line
// - Req 2: Legal footer links (imprint, privacy, accessibility) in DE & EN
// - Req 3: Shared brand mark, favicon.svg, apple-touch-icon.png, header geometry
// - Req 4: Open Graph & Twitter Card link preview meta tags and preview PNGs
// - Req 5: Distinct titles and descriptions per language + build check
// - Req 6: /statistik/ euro-debt-card as <section> (no nested complementary landmark)
// - Req 7: German and English parity
//
// Runs one shared fixture build for all HTML and browser checks in this suite.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdir, mkdtemp, readdir, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture");
const fixtureApiRoot = path.join(fixtureRoot, "api");
const fixturePopApi = path.join(fixtureRoot, "population/api");
const fixtureStatsApi = path.join(fixtureRoot, "finanzstatistik/api");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");

function runAstroBuild(outDir, extraEnv = {}) {
	return spawnSync(astroBin, ["build", "--outDir", outDir], {
		cwd: pkgRoot,
		env: {
			...process.env,
			ASTRO_TELEMETRY_DISABLED: "1",
			HAUSHALT_API_DIR: fixtureApiRoot,
			BEVOELKERUNG_API_DIR: fixturePopApi,
			FINANZSTATISTIK_API_DIR: fixtureStatsApi,
			...extraEnv,
		},
		encoding: "utf8",
	});
}

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

async function collectHtmlFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const out = [];
	for (const entry of entries) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			out.push(...(await collectHtmlFiles(full, baseDir)));
		} else if (entry.isFile() && entry.name.endsWith(".html")) {
			out.push(path.relative(baseDir, full).split(path.sep).join("/"));
		}
	}
	return out.sort();
}

let tmpRoot = "";
let distDir = "";
let htmlFiles = [];

before(async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	tmpRoot = await mkdtemp(path.join(astroCache, "test-legal-"));
	distDir = path.join(tmpRoot, "dist");
	const res = runAstroBuild(distDir);
	assert.equal(res.status, 0, `Shared fixture build failed:\n${res.stdout}\n${res.stderr}`);
	htmlFiles = await collectHtmlFiles(distDir);
	assert.ok(htmlFiles.length > 0, "Shared fixture build must produce HTML pages");
});

after(async () => {
	if (tmpRoot) {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("Req 6: euro-debt-card on /statistik/ and /en/statistics/ renders as <section> with its heading, not nested <aside>", async () => {
	for (const route of ["/statistik/", "/en/statistics/"]) {
		const html = await readFile(routeToDistFile(distDir, route), "utf8");
		assert.doesNotMatch(
			html,
			/<aside\b[^>]*class="[^"]*\beuro-debt-card\b/i,
			`${route}: euro-debt-card must not be an <aside> nested inside another landmark`,
		);
		const sectionMatch = html.match(
			/<section\b[^>]*class="[^"]*\beuro-debt-card\b[^"]*"[^>]*aria-labelledby="euro-debt-heading"[^>]*>([\s\S]*?)<\/section>/i,
		);
		assert.ok(sectionMatch, `${route}: euro-debt-card must be a <section aria-labelledby="euro-debt-heading">`);
		assert.match(
			sectionMatch[1],
			/<h3\b[^>]*id="euro-debt-heading"[^>]*>[^<]+<\/h3>/i,
			`${route}: euro-debt-card section must contain its #euro-debt-heading`,
		);
	}
});

function parseAnchors(fragment) {
	return [...fragment.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)].map((m) => ({
		href: m[1].match(/\bhref="([^"]*)"/i)?.[1] ?? "",
		text: m[2]
			.replace(/<[^>]+>/g, "")
			.replace(/\s+/g, " ")
			.trim(),
	}));
}

test("Req 2: footer group Projekt und Rechtliches links imprint, privacy and accessibility in each language on every page", async () => {
	const expectedByLocale = {
		de: [
			{ text: "Impressum (malenter.de)", href: "https://malenter.de/impressum/" },
			{ text: "Datenschutz (malenter.de)", href: "https://malenter.de/datenschutz/" },
			{ text: "Barrierefreiheit (malenter.de)", href: "https://malenter.de/barrierefreiheit/" },
		],
		en: [
			{ text: "Legal notice (malenter.de)", href: "https://malenter.de/en/legal-notice/" },
			{ text: "Privacy (malenter.de)", href: "https://malenter.de/en/privacy/" },
			{ text: "Accessibility (malenter.de)", href: "https://malenter.de/en/accessibility/" },
		],
	};

	let checkedPages = 0;
	for (const rel of htmlFiles) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		// Redirect stubs carry no site layout/footer.
		if (!html.includes('id="footer-nav"')) continue;
		checkedPages++;
		const locale = rel.startsWith("en/") ? "en" : "de";
		const projectListMatch = html.match(/<ul\b[^>]*aria-labelledby="foot-project"[^>]*>([\s\S]*?)<\/ul>/i);
		assert.ok(projectListMatch, `${rel}: footer must contain ul[aria-labelledby="foot-project"]`);
		const anchors = parseAnchors(projectListMatch[1]);
		for (const expected of expectedByLocale[locale]) {
			assert.ok(
				anchors.some((a) => a.href === expected.href && a.text === expected.text),
				`${rel}: foot-project must contain "${expected.text}" -> ${expected.href} (got ${JSON.stringify(anchors)})`,
			);
		}
	}
	assert.ok(checkedPages > 50, `Expected >50 layout pages checked, got ${checkedPages}`);
});
