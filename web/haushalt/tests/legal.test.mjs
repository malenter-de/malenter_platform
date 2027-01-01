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
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";
import { buildSyntheticFinanceStats } from "./helpers/finance-stats.mjs";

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

test("Req 1: SPDX licence map resolves CC-BY-4.0, DL-DE-BY-2.0, CC0-1.0 and MIT and throws on unknown ids", async () => {
	const modPath = "web-shared/licences";
	const { resolveLicence } = await import(modPath);
	assert.equal(resolveLicence("CC-BY-4.0").url, "https://creativecommons.org/licenses/by/4.0/");
	assert.equal(resolveLicence("DL-DE-BY-2.0").url, "https://www.govdata.de/dl-de/by-2-0");
	assert.equal(resolveLicence("DL-DE-BY-2.0").name.de, "Datenlizenz Deutschland – Namensnennung – Version 2.0");
	assert.equal(resolveLicence("CC0-1.0").url, "https://creativecommons.org/publicdomain/zero/1.0/");
	assert.equal(resolveLicence("MIT").url, "https://opensource.org/license/mit");
	assert.throws(() => resolveLicence("UNKNOWN-9.9"), /UNKNOWN-9\.9/);
	const { isNoAttributionLicence } = await import("../src/lib/licences.ts");
	assert.equal(isNoAttributionLicence("CC0-1.0"), true);
	assert.equal(isNoAttributionLicence("CC-PDM-1.0"), true);
	assert.equal(isNoAttributionLicence("DL-DE-ZERO-2.0"), false);
	assert.equal(isNoAttributionLicence("CC-BY-4.0"), false);
});

test("H1: every instance source licence resolves and a CC-PDM-1.0 finance-stats source builds with a no-attribution note", async () => {
	const modPath = "web-shared/licences";
	const { resolveLicence } = await import(modPath);

	// Every licence declared in instances/*/sources/*.toml must be registered in licences.ts.
	const instancesDir = path.resolve(pkgRoot, "../../instances");
	const instanceEntries = await readdir(instancesDir, { withFileTypes: true });
	const declaredLicences = new Set();
	for (const inst of instanceEntries) {
		if (!inst.isDirectory()) continue;
		const sourcesDir = path.join(instancesDir, inst.name, "sources");
		let files;
		try {
			files = await readdir(sourcesDir, { withFileTypes: true });
		} catch {
			continue;
		}
		for (const file of files) {
			if (!file.isFile() || !file.name.endsWith(".toml")) continue;
			const text = await readFile(path.join(sourcesDir, file.name), "utf8");
			for (const match of text.matchAll(/^licence\s*=\s*"([^"]+)"/gm)) {
				declaredLicences.add(match[1]);
			}
		}
	}
	assert.ok(declaredLicences.size > 0, "must discover at least one instance source licence");
	assert.ok(declaredLicences.has("CC-PDM-1.0"), "instance sources must declare CC-PDM-1.0");
	for (const spdxId of declaredLicences) {
		const info = resolveLicence(spdxId);
		assert.equal(info.id, spdxId);
		assert.match(info.url, /^https:\/\//);
	}
	assert.equal(resolveLicence("CC-PDM-1.0").url, "https://creativecommons.org/publicdomain/mark/1.0/");

	// A finance-statistics release containing a CC-PDM-1.0 budget bylaw source must build cleanly.
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-legal-ccpdm-"));
	try {
		const statsDir = path.join(tmpBase, "finanzstatistik");
		await cp(path.join(fixtureRoot, "finanzstatistik"), statsDir, { recursive: true });

		const bylawSource = {
			key: "musterstadt_budget_bylaw_tax_rates",
			title: "Haushaltssatzungen der Musterstadt (Hebesätze)",
			publisher: "Musterstadt",
			address: "https://example.invalid/musterstadt/finanzen",
			licence: "CC-PDM-1.0",
		};
		const indexPath = path.join(statsDir, "api/v1/finance-stats.json");
		const indexData = JSON.parse(await readFile(indexPath, "utf8"));
		indexData.sources.push(bylawSource);
		await writeFile(indexPath, JSON.stringify(indexData, null, 2), "utf8");

		const areaPath = path.join(statsDir, "api/v1/finance-stats/999990000000.json");
		const areaData = JSON.parse(await readFile(areaPath, "utf8"));
		areaData.sources.push({
			...bylawSource,
			files: [
				{
					official_url: "https://example.invalid/musterstadt/haushaltssatzung-2024.pdf",
					first_year: 2024,
					last_year: 2024,
					year_count: 1,
				},
			],
		});
		areaData.indicators.push({
			code: "bylaw_property_tax_a_rate",
			label_de: "Hebesatz Grundsteuer A (Haushaltssatzung)",
			label_en: "Property tax A rate (budget bylaw)",
			unit: "percent",
			source_key: bylawSource.key,
			source_wording: "§ 3 Haushaltssatzung — Grundsteuer A",
			values: [{ fiscal_year: 2024, value: 325, page: 1 }],
		});
		const enrichedArea = buildSyntheticFinanceStats(areaData);
		await writeFile(areaPath, JSON.stringify(enrichedArea, null, 2), "utf8");

		// Remove indicators.csv to prove the portal reads publisher files strictly from the API answer.
		await rm(path.join(statsDir, "indicators.csv"));

		const distOut = path.join(tmpBase, "dist");
		const res = runAstroBuild(distOut, { FINANZSTATISTIK_API_DIR: path.join(statsDir, "api") });
		assert.equal(res.status, 0, `build with CC-PDM-1.0 source failed:\n${res.stdout}\n${res.stderr}`);

		for (const [route, noCreditRe] of [
			["/statistik/", /keine Namensnennung erforderlich/i],
			["/en/statistics/", /no attribution required/i],
			["/daten/", /keine Namensnennung erforderlich/i],
			["/en/data/", /no attribution required/i],
		]) {
			const html = await readFile(routeToDistFile(distOut, route), "utf8");
			assert.ok(
				html.includes('href="https://creativecommons.org/publicdomain/mark/1.0/"'),
				`${route}: must link CC-PDM-1.0 licence text`,
			);
			const pdmIdx = html.indexOf("https://creativecommons.org/publicdomain/mark/1.0/");
			const snippet = html.slice(Math.max(0, pdmIdx - 300), pdmIdx + 400);
			assert.match(snippet, noCreditRe, `${route}: CC-PDM-1.0 source must carry no-attribution provenance note`);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Req 1: /statistik/ and /daten/ (DE & EN) show complete 4-part dl-de/by-2-0 attribution with official_url files and linked licences", async () => {
	// /statistik/ and /en/statistics/
	for (const [route, locale] of [
		["/statistik/", "de"],
		["/en/statistics/", "en"],
	]) {
		const html = await readFile(routeToDistFile(distDir, route), "utf8");
		const sourcesStrip = html.match(/<div\b[^>]*data-stats-sources[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
		assert.ok(sourcesStrip.length > 0, `${route}: must contain data-stats-sources`);

		// 1. Provider name
		assert.ok(sourcesStrip.includes("Statistisches Landesamt Musterland"), `${route}: must name provider`);
		// 2. Licence name linked to its text (dl-de/by-2-0 and CC0-1.0)
		assert.ok(
			sourcesStrip.includes('href="https://www.govdata.de/dl-de/by-2-0"'),
			`${route}: must link DL-DE-BY-2.0 licence text`,
		);
		assert.ok(
			sourcesStrip.includes('href="https://creativecommons.org/publicdomain/zero/1.0/"'),
			`${route}: must link CC0-1.0 licence text`,
		);
		// 3. Dataset link uses publisher's own file address (official_url), in a <details> when multiple files
		assert.match(
			sourcesStrip,
			/<details\b[^>]*>[\s\S]*https:\/\/example\.invalid\/musterland\/schulden-2024\.xlsx[\s\S]*<\/details>/i,
			`${route}: multi-file stat_office_debt must list official_url files inside <details>`,
		);
		assert.equal(
			sourcesStrip.includes('href="https://example.invalid/musterland/schulden"'),
			false,
			`${route}: stat_office_debt must link official_url files, not the front-page address`,
		);
		// 4. Plain-language change note
		assert.match(
			sourcesStrip,
			locale === "de" ? /ausgewählt|aufbereitet|geändert/i : /selected|prepared|changed|adapted/i,
			`${route}: must carry a plain-language change note`,
		);

		// Side euro-debt panel also links its licence text.
		const euroPanel = html.match(/<section\b[^>]*data-euro-debt-panel[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
		assert.ok(
			euroPanel.includes('href="https://www.govdata.de/dl-de/by-2-0"'),
			`${route}: euro-debt panel must link its licence text`,
		);
	}

	// /daten/ and /en/data/
	for (const [route, locale] of [
		["/daten/", "de"],
		["/en/data/", "en"],
	]) {
		const html = await readFile(routeToDistFile(distDir, route), "utf8");
		// Population section: provider, linked dl-de/by-2-0, official_url files inside <details>, change note.
		const popSec = html.match(/<section\b[^>]*data-population-release[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
		assert.ok(popSec.length > 0, `${route}: must contain data-population-release`);
		assert.ok(popSec.includes("Statistisches Landesamt Musterland"), `${route}: population must name provider`);
		assert.ok(
			popSec.includes('href="https://www.govdata.de/dl-de/by-2-0"'),
			`${route}: population must link DL-DE-BY-2.0 text`,
		);
		assert.match(
			popSec,
			/<details\b[^>]*>[\s\S]*https:\/\/example\.invalid\/musterland\/bevoelkerung-2025\.xlsx[\s\S]*<\/details>/i,
			`${route}: population must list its official_url files inside <details>`,
		);
		assert.equal(
			popSec.includes('href="https://example.invalid/musterland/bevoelkerung"'),
			false,
			`${route}: population must link official_url files, not the portal front page`,
		);
		assert.match(
			popSec,
			locale === "de" ? /ausgewählt.*Einwohnerin und Einwohner|umgerechnet/i : /selected.*per-resident|converted/i,
			`${route}: population must carry a plain-language change note`,
		);

		// Finance stats section on /daten/
		const fsSec = html.match(/<section\b[^>]*data-finance-stats-release[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
		assert.ok(fsSec.length > 0, `${route}: must contain data-finance-stats-release`);
		assert.ok(
			fsSec.includes('href="https://www.govdata.de/dl-de/by-2-0"'),
			`${route}: finance-stats must link DL-DE-BY-2.0 text`,
		);
		assert.ok(
			fsSec.includes('href="https://creativecommons.org/publicdomain/zero/1.0/"'),
			`${route}: finance-stats must link CC0-1.0 text`,
		);
		assert.match(
			fsSec,
			/<details\b[^>]*>[\s\S]*https:\/\/example\.invalid\/musterland\/schulden-2024\.xlsx[\s\S]*<\/details>/i,
			`${route}: finance-stats must list official_url files inside <details>`,
		);
		assert.match(
			fsSec,
			locale === "de" ? /ausgewählt|aufbereitet/i : /selected|prepared/i,
			`${route}: finance-stats must carry a plain-language change note`,
		);

		// Release meta-grid links CC-BY-4.0 text.
		const relSec = html.match(/<section\b[^>]*data-release-section[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
		assert.ok(
			relSec.includes('href="https://creativecommons.org/licenses/by/4.0/"'),
			`${route}: budget release licence must link to CC-BY-4.0 text`,
		);
	}
});

test("Req 1: footer links data licence text + keeps LICENSE.txt, and pages with per-resident amounts show quiet footer attribution", async () => {
	// Footer data licence link + LICENSE.txt link on every layout page.
	for (const route of ["/", "/en/", "/2026/", "/en/2026/", "/2026/einheit/produktbudget-11101/"]) {
		const html = await readFile(routeToDistFile(distDir, route), "utf8");
		const footData = html.match(/<ul\b[^>]*aria-labelledby="foot-data"[^>]*>([\s\S]*?)<\/ul>/i)?.[1] ?? "";
		assert.ok(
			footData.includes('href="https://creativecommons.org/licenses/by/4.0/"'),
			`${route}: footer must link budget data licence text`,
		);
		assert.ok(footData.includes('/LICENSE.txt"'), `${route}: footer must keep the link to the release LICENSE.txt`);
	}

	// Pages showing per-resident amounts carry the quiet footer attribution line linking licence + /daten/#population.
	const perCapitaRoutes = [
		["/", "/daten/#population", "de"],
		["/en/", "/en/data/#population", "en"],
		["/2026/", "/daten/#population", "de"],
		["/en/2026/", "/en/data/#population", "en"],
		["/2026/aufgabe/area-1/", "/daten/#population", "de"],
		["/2026/einheit/produktbudget-11101/", "/daten/#population", "de"],
		["/2026/einnahmen/", "/daten/#population", "de"],
		["/2026/investitionen/", "/daten/#population", "de"],
		["/verlauf/", "/daten/#population", "de"],
		["/en/trend/", "/en/data/#population", "en"],
		["/daten/", "/daten/#population", "de"],
		["/en/data/", "/en/data/#population", "en"],
	];
	for (const [route, dataAnchor, locale] of perCapitaRoutes) {
		const html = await readFile(routeToDistFile(distDir, route), "utf8");
		const footer = html.match(/<footer\b[^>]*>([\s\S]*?)<\/footer>/i)?.[1] ?? "";
		const line = footer.match(/<p\b[^>]*data-footer-population-attribution[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
		assert.ok(line.length > 0, `${route}: footer must carry quiet per-resident attribution line`);
		assert.ok(line.includes("Statistisches Landesamt Musterland"), `${route}: footer line must name publisher`);
		assert.ok(
			line.includes('href="https://www.govdata.de/dl-de/by-2-0"'),
			`${route}: footer line must link DL-DE-BY-2.0 text`,
		);
		assert.ok(
			line.includes(`href="${dataAnchor}"`),
			`${route}: footer line must link to population section (${dataAnchor})`,
		);
		assert.match(
			line,
			locale === "de" ? /Einwohnerin und Einwohner.*berechnet/i : /per-resident.*calculated/i,
			`${route}: footer line must include change note`,
		);

		// hh-ui-notices Req 9: the residents licence text moved off individual pages to /methode/#per-capita
		// and remains reachable via the footer population attribution above.
		assert.doesNotMatch(
			html,
			/data-per-capita-note/,
			`${route}: Stage 3 per-capita licence paragraph moved to /methode/#per-capita and footer`,
		);
	}

	// Pages without per-resident amounts must NOT carry the footer population line.
	for (const route of ["/methode/", "/glossar/", "/2026/verzeichnis/"]) {
		const html = await readFile(routeToDistFile(distDir, route), "utf8");
		assert.doesNotMatch(
			html,
			/data-footer-population-attribution/,
			`${route}: page without per-resident amounts must not show footer population attribution`,
		);
	}
});

test("Req 3: shared favicon.svg, 180x180 apple-touch-icon.png, decorative BrandMark in header, and 375/768/1280 px geometry", async (t) => {
	// 1. public/favicon.svg copied into dist/favicon.svg with three-wave mark.
	const publicFavicon = await readFile(path.join(pkgRoot, "public/favicon.svg"), "utf8");
	const distFavicon = await readFile(path.join(distDir, "favicon.svg"), "utf8");
	assert.equal(distFavicon, publicFavicon, "dist/favicon.svg must match public/favicon.svg verbatim");
	assert.equal((distFavicon.match(/<path\b/gi) ?? []).length, 3, "favicon.svg must draw the three-wave mark");

	// 2. dist/apple-touch-icon.png generated at build as a 180x180 PNG.
	const touchPng = await readFile(path.join(distDir, "apple-touch-icon.png"));
	assert.deepEqual(
		[...touchPng.subarray(0, 8)],
		[0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a],
		"apple-touch-icon.png must have a valid PNG header",
	);
	assert.equal(touchPng.readUInt32BE(16), 180, "apple-touch-icon.png width must be 180 px");
	assert.equal(touchPng.readUInt32BE(20), 180, "apple-touch-icon.png height must be 180 px");

	// 3. <head> links favicon + apple-touch-icon, and header puts decorative BrandMark left of brand-name.
	for (const route of ["/", "/en/", "/2026/", "/en/2026/"]) {
		const html = await readFile(routeToDistFile(distDir, route), "utf8");
		assert.match(html, /<link\b[^>]*rel="icon"[^>]*href="\/favicon\.svg"/i, `${route}: <head> must link /favicon.svg`);
		assert.match(
			html,
			/<link\b[^>]*rel="apple-touch-icon"[^>]*href="\/apple-touch-icon\.png"/i,
			`${route}: <head> must link /apple-touch-icon.png`,
		);
		const brandMatch = html.match(/<a\b[^>]*class="brand[^"]*"[^>]*>([\s\S]*?)<\/a>/i);
		assert.ok(brandMatch, `${route}: missing <a class="brand">`);
		const brandHtml = brandMatch[1];
		const markIdx = brandHtml.search(/<span\b[^>]*class="mark[^"]*"[^>]*aria-hidden="true"/i);
		const nameIdx = brandHtml.search(/<span\b[^>]*class="brand-name[^"]*"/i);
		assert.ok(markIdx >= 0, `${route}: brand must include decorative .mark[aria-hidden="true"]`);
		assert.ok(nameIdx > markIdx, `${route}: BrandMark must stand left of .brand-name in DOM`);
		assert.equal(
			(brandHtml.match(/<path\b/gi) ?? []).length,
			3,
			`${route}: BrandMark SVG must draw the three-wave mark`,
		);
	}

	// 4. Live Chromium geometry at 375, 768, 1280 and 1440 px.
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		if (process.env.CI) {
			assert.fail("No headless Chromium binary found in CI for header geometry check");
		}
		t.skip("No headless Chromium binary found for header geometry check");
		return;
	}
	const server = await startDistServer(distDir);
	const browser = await launchCdpBrowser(chromeBin);
	try {
		for (const width of [375, 768, 1280, 1440]) {
			await browser.setViewport(width, 900);
			const routesToCheck =
				width >= 1280
					? [
							"/",
							"/en/",
							"/2025/",
							"/en/2025/",
							"/2026/",
							"/en/2026/",
							"/2026/einheit/produktbudget-21107/",
							"/en/2026/unit/produktbudget-21107/",
						]
					: ["/", "/en/", "/2026/", "/en/2026/"];
			for (const route of routesToCheck) {
				await browser.goto(`${server.origin}${route}`);
				const m = await browser.eval(`(() => {
					const header = document.querySelector("header.site-nav");
					const cluster = document.querySelector(".brand-cluster");
					const context = document.querySelector(".header-context");
					const brand = document.querySelector(".brand");
					const mark = document.querySelector(".brand .mark");
					const name = document.querySelector(".brand-name");
					const muni = document.querySelector(".brand-municipality");
					const navLink = document.querySelector(".nav-links a");
					const yearBtn = document.querySelector(".header-context summary, .header-context button");
					const contentWrap = document.querySelector("main .wrap");
					const rect = (el) => el ? el.getBoundingClientRect().toJSON() : null;
					return {
						scrollWidth: document.documentElement.scrollWidth,
						innerWidth: window.innerWidth,
						header: rect(header),
						cluster: rect(cluster),
						context: rect(context),
						brand: rect(brand),
						mark: rect(mark),
						name: rect(name),
						muni: rect(muni),
						navLink: rect(navLink),
						yearBtn: rect(yearBtn),
						contentWrap: rect(contentWrap),
					};
				})()`);

				assert.ok(
					m.scrollWidth <= m.innerWidth,
					`${route} @${width}px: horizontal overflow (scrollWidth=${m.scrollWidth} > ${m.innerWidth})`,
				);
				assert.ok(m.mark && m.name && m.brand, `${route} @${width}px: brand elements must be visible`);
				assert.ok(m.mark.right <= m.name.left + 1, `${route} @${width}px: BrandMark must sit left of portal name`);
				assert.ok(m.name.height <= 28, `${route} @${width}px: portal name must not wrap (height=${m.name.height})`);
				const markCy = m.mark.top + m.mark.height / 2;
				const nameCy = m.name.top + m.name.height / 2;
				assert.ok(
					Math.abs(markCy - nameCy) <= 4,
					`${route} @${width}px: BrandMark and portal name must sit on one line (|${markCy.toFixed(1)}-${nameCy.toFixed(1)}|) `,
				);

				if (width === 375) {
					assert.ok(
						m.cluster.height <= 56,
						`${route} @375px: brand row must not grow taller (height=${m.cluster.height})`,
					);
					assert.ok(
						m.context.height <= 49,
						`${route} @375px: sticky year row must stay <= 48 px (height=${m.context.height})`,
					);
				} else {
					assert.ok(
						m.header.height <= 72,
						`${route} @${width}px: header must stay single-row <= 72 px (height=${m.header.height})`,
					);
				}

				if (width >= 1280) {
					const navCy = m.navLink.top + m.navLink.height / 2;
					const yearCy = m.yearBtn.top + m.yearBtn.height / 2;
					assert.ok(
						Math.abs(nameCy - navCy) <= 2.5,
						`${route} @${width}px: brand name vertical center (${nameCy.toFixed(1)}) must align with nav links (${navCy.toFixed(1)})`,
					);
					assert.ok(
						Math.abs(nameCy - yearCy) <= 2.5,
						`${route} @${width}px: brand name vertical center (${nameCy.toFixed(1)}) must align with year control (${yearCy.toFixed(1)})`,
					);
					assert.ok(
						Math.abs(m.brand.left - m.contentWrap.left) <= 2,
						`${route} @${width}px: brand left (${m.brand.left.toFixed(1)}) must align with content .wrap left (${m.contentWrap.left.toFixed(1)})`,
					);
				}
			}
		}
	} finally {
		await browser.close();
		await server.close();
	}
});

function readMeta(html, attrName, attrVal) {
	const escaped = attrVal.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
	const re = new RegExp(`<meta\\b[^>]*\\b${attrName}="${escaped}"[^>]*>`, "i");
	const tag = html.match(re)?.[0];
	if (!tag) return null;
	return tag.match(/\bcontent="([^"]*)"/i)?.[1] ?? null;
}

test("Req 4: every indexable page carries complete Open Graph and Twitter Card tags with 1200x630 preview PNGs", async () => {
	// 1. Both preview PNGs exist in public/ and dist/ at 1200x630.
	for (const file of ["preview-de.png", "preview-en.png"]) {
		const pubBuf = await readFile(path.join(pkgRoot, "public", file));
		const distBuf = await readFile(path.join(distDir, file));
		assert.equal(Buffer.compare(pubBuf, distBuf), 0, `dist/${file} must match public/${file}`);
		assert.deepEqual(
			[...distBuf.subarray(0, 8)],
			[0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a],
			`${file} must be a valid PNG`,
		);
		assert.equal(distBuf.readUInt32BE(16), 1200, `${file} width must be 1200`);
		assert.equal(distBuf.readUInt32BE(20), 630, `${file} height must be 630`);
	}

	let indexableCount = 0;
	for (const rel of htmlFiles) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const isNoindex = /<meta\b[^>]*name="robots"[^>]*content="[^"]*noindex/i.test(html);
		if (isNoindex) {
			assert.equal(readMeta(html, "property", "og:url"), null, `${rel}: noindex page must not emit og:url`);
			continue;
		}
		indexableCount++;
		const isEn = rel.startsWith("en/");
		const canonical = html.match(/<link\b[^>]*rel="canonical"[^>]*href="([^"]*)"/i)?.[1] ?? "";
		const title = html.match(/<title>([^<]*)<\/title>/i)?.[1] ?? "";
		const desc = readMeta(html, "name", "description") ?? "";

		assert.equal(readMeta(html, "property", "og:type"), "website", `${rel}: og:type`);
		assert.ok((readMeta(html, "property", "og:site_name") ?? "").length > 0, `${rel}: og:site_name`);
		assert.equal(readMeta(html, "property", "og:title"), title, `${rel}: og:title must match <title>`);
		assert.equal(readMeta(html, "property", "og:description"), desc, `${rel}: og:description must match description`);
		assert.equal(readMeta(html, "property", "og:url"), canonical, `${rel}: og:url must match canonical`);
		assert.match(readMeta(html, "property", "og:url") ?? "", /^https:\/\//, `${rel}: og:url must be absolute`);
		assert.equal(readMeta(html, "property", "og:locale"), isEn ? "en_GB" : "de_DE", `${rel}: og:locale`);
		assert.equal(
			readMeta(html, "property", "og:locale:alternate"),
			isEn ? "de_DE" : "en_GB",
			`${rel}: og:locale:alternate`,
		);
		const expectedImg = isEn ? "/preview-en.png" : "/preview-de.png";
		const ogImage = readMeta(html, "property", "og:image") ?? "";
		assert.match(ogImage, /^https:\/\//, `${rel}: og:image must be absolute`);
		assert.ok(ogImage.endsWith(expectedImg), `${rel}: og:image must end with ${expectedImg} (got ${ogImage})`);
		assert.equal(readMeta(html, "property", "og:image:width"), "1200", `${rel}: og:image:width`);
		assert.equal(readMeta(html, "property", "og:image:height"), "630", `${rel}: og:image:height`);
		assert.ok((readMeta(html, "property", "og:image:alt") ?? "").length > 10, `${rel}: og:image:alt`);
		assert.equal(readMeta(html, "name", "twitter:card"), "summary_large_image", `${rel}: twitter:card`);
	}
	assert.ok(indexableCount > 100, `Expected >100 indexable pages checked, got ${indexableCount}`);
});

test("Req 5: every indexable page in each language has a unique title and description, including equal-name fixture units", async () => {
	// Confirm the fixture actually holds a same-name unit pair in 2026 (21107 & 21108 both named "Bücherei").
	const task2026 = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const u21107 = task2026.nodes.find((n) => n.id === "unit-produktbudget-21107");
	const u21108 = task2026.nodes.find((n) => n.id === "unit-produktbudget-21108");
	assert.ok(u21107 && u21108, "Fixture must contain units 21107 and 21108");
	assert.equal(u21107.label, u21108.label, "Fixture must contain a pair of units sharing the exact same name");

	const titlesByLang = { de: new Map(), en: new Map() };
	const descsByLang = { de: new Map(), en: new Map() };

	for (const rel of htmlFiles) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		if (/<meta\b[^>]*name="robots"[^>]*content="[^"]*noindex/i.test(html)) continue;
		const lang = rel.startsWith("en/") ? "en" : "de";
		const title = html.match(/<title>([^<]*)<\/title>/i)?.[1]?.trim() ?? "";
		const desc = readMeta(html, "name", "description")?.trim() ?? "";
		assert.ok(title.length > 0, `${rel}: title must be non-empty`);
		assert.ok(desc.length > 0, `${rel}: description must be non-empty`);

		const prevTitle = titlesByLang[lang].get(title);
		assert.equal(prevTitle, undefined, `${lang}: duplicate <title> "${title}" shared by "${prevTitle}" and "${rel}"`);
		titlesByLang[lang].set(title, rel);

		const prevDesc = descsByLang[lang].get(desc);
		assert.equal(prevDesc, undefined, `${lang}: duplicate description "${desc}" shared by "${prevDesc}" and "${rel}"`);
		descsByLang[lang].set(desc, rel);

		// Review 2 F3: descriptions must use lower-case mid-sentence view phrases, never capitalised menu lens names.
		assert.doesNotMatch(
			desc,
			/[(,]\s*(?:Nach |By )/,
			`${rel}: description must not splice capitalised menu lens label mid-sentence: "${desc}"`,
		);
	}

	// Same unit across /aufgabe/ and /einheit/ has name first, distinguishing view + kind/key, municipality last;
	// /amt/unit-produktbudget-11201/ redirects directly to the unit page (noindex).
	for (const [taskRoute, deptRoute, unitRoutePath, taskPhrase] of [
		[
			"/2026/aufgabe/unit-produktbudget-11201/",
			"/2026/amt/unit-produktbudget-11201/",
			"/2026/einheit/produktbudget-11201/",
			"nach Aufgaben",
		],
		[
			"/en/2026/task/unit-produktbudget-11201/",
			"/en/2026/department/unit-produktbudget-11201/",
			"/en/2026/unit/produktbudget-11201/",
			"by task",
		],
	]) {
		const readTitle = async (route) =>
			(await readFile(routeToDistFile(distDir, route), "utf8")).match(/<title>([^<]*)<\/title>/i)?.[1] ?? "";
		const tTask = await readTitle(taskRoute);
		const tUnit = await readTitle(unitRoutePath);
		const deptHtml = await readFile(routeToDistFile(distDir, deptRoute), "utf8");
		assert.match(deptHtml, /http-equiv="refresh"/i, `${deptRoute} must redirect to ${unitRoutePath}`);
		assert.ok(deptHtml.includes(`url=${unitRoutePath}`), `${deptRoute} must target ${unitRoutePath}`);
		assert.equal(new Set([tTask, tUnit]).size, 2, "Task and unit titles must differ");
		for (const t of [tTask, tUnit]) {
			assert.ok(t.startsWith("Bürgerbüro und Wahlen"), `Title must start with name: ${t}`);
			assert.ok(t.includes("11201"), `Title must include unit number: ${t}`);
			assert.ok(t.endsWith("Musterstadt"), `Title must end with municipality: ${t}`);
		}
		assert.ok(tTask.includes(taskPhrase), `Task title must name view "${taskPhrase}": ${tTask}`);
	}

	// Equal-name unit pair (21107 vs 21108) keeps visible H1 unchanged while titles/descriptions tell them apart.
	for (const [r1, r2] of [
		["/2026/einheit/produktbudget-21107/", "/2026/einheit/produktbudget-21108/"],
		["/en/2026/unit/produktbudget-21107/", "/en/2026/unit/produktbudget-21108/"],
	]) {
		const h1 = await readFile(routeToDistFile(distDir, r1), "utf8");
		const h2 = await readFile(routeToDistFile(distDir, r2), "utf8");
		const t1 = h1.match(/<title>([^<]*)<\/title>/i)?.[1] ?? "";
		const t2 = h2.match(/<title>([^<]*)<\/title>/i)?.[1] ?? "";
		assert.notEqual(t1, t2, `Equal-name units ${r1} and ${r2} must have different titles`);
		assert.ok(t1.includes("21107") && t2.includes("21108"), `Titles must carry unit numbers: "${t1}" vs "${t2}"`);
		// Visible headings stay as they are (same natural question, no unit number injected).
		const visH1 = h1
			.match(/<h1\b[^>]*>([\s\S]*?)<\/h1>/i)?.[1]
			?.replace(/<[^>]+>/g, "")
			.replace(/\s+/g, " ")
			.trim();
		const visH2 = h2
			.match(/<h1\b[^>]*>([\s\S]*?)<\/h1>/i)?.[1]
			?.replace(/<[^>]+>/g, "")
			.replace(/\s+/g, " ")
			.trim();
		assert.equal(visH1, visH2, `${r1} and ${r2}: visible H1 must stay unchanged`);
		assert.ok(
			visH1?.includes("Bücherei") && !visH1.includes("21107"),
			`${r1}: visible H1 should not inject unit key: "${visH1}"`,
		);
	}

	// Equal-name siblings in a level list/table carry disambiguated aria-labels while keeping visible text clean.
	for (const parentRoute of ["/2024/amt/", "/2026/aufgabe/group-2-1/"]) {
		const html = await readFile(routeToDistFile(distDir, parentRoute), "utf8");
		assert.match(
			html,
			/aria-label="Bücherei \(Produktbudget 21107\)"/,
			`${parentRoute}: must disambiguate 21107 sibling link aria-label`,
		);
		assert.match(
			html,
			/aria-label="Bücherei \(Produktbudget 21108\)"/,
			`${parentRoute}: must disambiguate 21108 sibling link aria-label`,
		);
	}

	// Review 2 F1: short/medium names (like 27-char "Allgemeine Finanzwirtschaft") must never be truncated with "…".
	for (const route of ["/2026/aufgabe/unassigned/", "/2024/aufgabe/unassigned/"]) {
		const html = await readFile(routeToDistFile(distDir, route), "utf8");
		const title = html.match(/<title>([^<]*)<\/title>/i)?.[1] ?? "";
		assert.equal(title.includes("…"), false, `${route}: short/medium page name must not be cut with "…": "${title}"`);
		assert.ok(
			title.startsWith("Allgemeine Finanzwirtschaft"),
			`${route}: title must keep full name "Allgemeine Finanzwirtschaft": "${title}"`,
		);
	}
});

test("Req 5 (build guard): astro build fails naming both routes when two indexable pages collide in Layout.astro", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpCollide = await mkdtemp(path.join(astroCache, "test-legal-collide-"));
	try {
		const apiCopy = path.join(tmpCollide, "api");
		await cp(fixtureApiRoot, apiCopy, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpCollide, "instance.toml"));
		// Give produktbudget-21108 the exact same name, level and key as produktbudget-21107 so their
		// indexable unit pages produce identical titles and trigger Layout.astro's build check.
		const unit21108Path = path.join(apiCopy, "v1/budget/999990000000/plans/2026/units/produktbudget-21108.json");
		const unit21108 = JSON.parse(await readFile(unit21108Path, "utf8"));
		unit21108.unit.key = "21107";
		await writeFile(unit21108Path, JSON.stringify(unit21108), "utf8");

		const outDir = path.join(tmpCollide, "dist");
		const res = runAstroBuild(outDir, { HAUSHALT_API_DIR: apiCopy });
		const combined = `${res.stdout}\n${res.stderr}`;
		assert.notEqual(res.status, 0, `Colliding build must fail with non-zero exit code:\n${combined}`);
		assert.match(combined, /Duplicate <title>/, `Colliding build must report Duplicate <title>:\n${combined}`);
		assert.ok(
			combined.includes("produktbudget-21107") && combined.includes("produktbudget-21108"),
			`Colliding build error must name both routes:\n${combined}`,
		);
	} finally {
		await rm(tmpCollide, { recursive: true, force: true });
	}
});

test("Req 5 (unit): title trimmer never cuts mid-word and build uniqueness check fails naming both pages", async () => {
	const modPath = "../src/lib/page-meta.ts";
	const { trimAtWordBoundary, buildDistinctTitle, createPageMetaChecker } = await import(modPath);

	// Word-boundary trimming never cuts mid-word.
	const longName = "Unterhaltung und Bewirtschaftung der sonstigen bebauten Grundstücke";
	const trimmed = trimAtWordBoundary(longName, 34);
	assert.ok(trimmed.length <= 34, `Trimmed length ${trimmed.length} must be <= 34: "${trimmed}"`);
	assert.ok(trimmed.endsWith("…"), `Trimmed text must end with ellipsis: "${trimmed}"`);
	assert.equal(trimmed.includes("Bewirtsch…"), false, `Must not cut mid-word: "${trimmed}"`);

	// Review 2 F1: the brief's own example name (33 chars) stays whole with no "…".
	const briefExample = buildDistinctTitle(
		"Verwaltungssteuerung und -Service",
		", Budgetgruppe 4301, nach Ämtern – Plan 2023",
	);
	assert.equal(
		briefExample,
		"Verwaltungssteuerung und -Service, Budgetgruppe 4301, nach Ämtern – Plan 2023",
		`Brief example must keep full name without ellipsis: "${briefExample}"`,
	);

	// Genuinely overlong names (> 48 chars) trim cleanly at word boundaries while keeping qualifier intact.
	const title = buildDistinctTitle(longName, ", Budgetgruppe 4301, nach Ämtern – Plan 2023");
	assert.ok(title.includes("Budgetgruppe 4301, nach Ämtern – Plan 2023"), `Qualifier must stay intact: "${title}"`);
	const namePart = title.split(", Budgetgruppe 4301")[0];
	assert.ok(
		namePart.endsWith("…") && namePart.length <= 48,
		`Overlong name part should trim <= 48 chars: "${namePart}"`,
	);
	assert.equal(namePart.includes("Grundst…"), false, `Must not cut mid-word: "${namePart}"`);

	// Build uniqueness check fails naming both routes on duplicate title or duplicate description in one language.
	const check = createPageMetaChecker();
	check("de", "/2026/a/", "Same Title", "Unique Desc A");
	assert.throws(
		() => check("de", "/2026/b/", "Same Title", "Unique Desc B"),
		/\/2026\/a\/[\s\S]*\/2026\/b\//,
		"Duplicate title in same language must throw naming both pages",
	);
	assert.throws(
		() => check("de", "/2026/c/", "Unique Title C", "Unique Desc A"),
		/\/2026\/a\/[\s\S]*\/2026\/c\//,
		"Duplicate description in same language must throw naming both pages",
	);
	// Different language does not collide with German.
	assert.doesNotThrow(() => check("en", "/en/2026/a/", "Same Title", "Unique Desc A"));
	// Re-rendering the exact same route (e.g. dev reload) does not falsely collide with itself.
	assert.doesNotThrow(() => check("de", "/2026/a/", "Same Title", "Unique Desc A"));
});

test("Req 3: portal reads publisher files from getFinanceStats without indicators.csv and refuses stale answers without history.check", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpStats = await mkdtemp(path.join(astroCache, "test-legal-stats-api-"));
	const prevEnv = process.env.FINANZSTATISTIK_API_DIR;
	try {
		const releaseCopy = path.join(tmpStats, "finanzstatistik");
		await cp(path.join(fixtureRoot, "finanzstatistik"), releaseCopy, { recursive: true });
		// Deleting indicators.csv must NOT break getFinanceStats or file-list citation.
		await rm(path.join(releaseCopy, "indicators.csv"));

		process.env.FINANZSTATISTIK_API_DIR = path.join(releaseCopy, "api");
		const { getFinanceStats } = await import("../src/lib/api/finance-stats.ts");
		const { buildFinanceStatsSourceFiles } = await import("../src/lib/finance-stats.ts");

		const stats = await getFinanceStats("999990000000");
		assert.ok(stats, "getFinanceStats must succeed even when indicators.csv is absent");
		for (const src of stats.sources) {
			const built = buildFinanceStatsSourceFiles(src, "de");
			assert.ok(built.files.length > 0, `source ${src.key} must expose publisher files from API answer`);
		}

		// Stale frozen answer lacking history.check must fail loudly instructing to release and freeze again.
		const areaFile = path.join(releaseCopy, "api/v1/finance-stats/999990000000.json");
		const stale = JSON.parse(await readFile(areaFile, "utf8"));
		delete stale.history;
		await writeFile(areaFile, JSON.stringify(stale), "utf8");
		await assert.rejects(
			() => getFinanceStats("999990000000"),
			/release and freeze again/i,
			"Stale finance-stats answer without history.check must abort instructing to release and freeze again",
		);

		// Empty source.files list must never fall back to linking the publisher front-page address src.address.
		const fallback = buildFinanceStatsSourceFiles(
			{
				key: "statamt_debt",
				title: "Schulden der Gemeinden",
				publisher: "Statistisches Landesamt Musterland",
				address: "https://example.invalid/statistik-amt",
				licence: "DL-DE-BY-2.0",
				files: [],
			},
			"de",
		);
		assert.deepEqual(
			fallback,
			{ files: [], summary: null },
			"Empty official_url list must not fall back to linking publisher start page src.address",
		);
	} finally {
		if (prevEnv === undefined) delete process.env.FINANZSTATISTIK_API_DIR;
		else process.env.FINANZSTATISTIK_API_DIR = prevEnv;
		await rm(tmpStats, { recursive: true, force: true });
	}
});

test("a unit whose number the plan prints twice names its parent and its entry", async () => {
	const { formatUnitIdentifier } = await import("../src/lib/page-meta.ts");
	const unit = (slug, key = "57") => ({ level: "Produktbereich", key, slug });
	assert.equal(formatUnitIdentifier(unit("produktbereich-57"), "de"), "Produktbereich 57");
	assert.equal(formatUnitIdentifier(unit("3-produktbereich-57"), "de"), "Produktbereich 57 (unter 3)");
	assert.equal(formatUnitIdentifier(unit("4-produktbereich-57"), "en"), "Produktbereich 57 (under 4)");
	assert.equal(
		formatUnitIdentifier(unit("3-31-produktbereich-311-2", "311"), "de"),
		"Produktbereich 311 (unter 3-31, 2. Eintrag)",
	);
});
