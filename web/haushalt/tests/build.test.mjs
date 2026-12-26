// End-to-end build verification tests on the generated static HTML in dist/.
// Verifies bilingual pages, hreflang links, single inline theme script,
// header controls, lang="de" on API-printed German data, cross-language
// catalogue separation, HAUSHALT_ARS selection, and source invariants.

import assert from "node:assert/strict";
import { access, cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { computeFiscalYears } from "../scripts/gen-fixture-years.mjs";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { defaultLocale, localeInfo, locales } from "../src/i18n/locales.ts";
import { externalLinks, routes } from "../src/i18n/routes.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture/api");
const multiFixtureRoot = path.join(pkgRoot, "tests/fixture-multi/api");
const distDir = path.join(pkgRoot, "dist");
const srcDir = path.join(pkgRoot, "src");
const siteOrigin = "https://haushalt.malenter.de";
const NBSP = "\u00A0";

function runAstroBuild(apiDir, { ars, outDir } = {}) {
	const targetOut = outDir ?? path.join(pkgRoot, "dist");
	const extraEnv = ars === undefined ? {} : { HAUSHALT_ARS: ars };
	return buildSiteToOutDir(apiDir, targetOut, extraEnv, { allowFailure: true });
}

function routeToDistFile(routePath, rootDir = distDir) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(rootDir, "index.html") : path.join(rootDir, trimmed, "index.html");
}

function assertImagesAndSvgsAccessible(html, pageLabel) {
	const imgTags = html.match(/<img\b[^>]*>/gi) ?? [];
	for (const tag of imgTags) {
		const hasAlt = /\balt\s*=\s*["'][^"']*["']/i.test(tag);
		const isDecorative = /\baria-hidden\s*=\s*["']true["']/i.test(tag);
		assert.ok(hasAlt || isDecorative, `${pageLabel}: <img> lacks alt or aria-hidden="true": ${tag}`);
	}

	const svgMatches = html.matchAll(/<svg\b([^>]*)>([\s\S]*?)<\/svg>/gi);
	for (const match of svgMatches) {
		const attrs = match[1];
		const inner = match[2];
		const isDecorative = /\baria-hidden\s*=\s*["']true["']/i.test(attrs);
		const hasLabel = /\baria-label(?:ledby)?\s*=\s*["'][^"']+["']/i.test(attrs);
		const hasTitle = /<title\b[^>]*>[\s\S]+?<\/title>/i.test(inner);
		assert.ok(
			isDecorative || hasLabel || hasTitle,
			`${pageLabel}: <svg> lacks text alternative or aria-hidden="true": <svg${attrs}>`,
		);
	}
}

function assertAllowedInlineScripts(html, pageLabel) {
	const allScripts = [...html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)];
	const jsonLdScripts = allScripts.filter((m) => /\btype\s*=\s*["']application\/ld\+json["']/i.test(m[1]));
	const scripts = allScripts.filter((m) => !/\btype\s*=\s*["']application\/ld\+json["']/i.test(m[1]));
	const hasCopyPrompt = html.includes("data-ask-ai-root");
	const expectedScripts = 1 + (hasCopyPrompt ? 1 : 0);
	assert.equal(
		scripts.length,
		expectedScripts,
		`${pageLabel}: expected strictly ${expectedScripts} executable inline <script>`,
	);
	for (const match of allScripts) {
		assert.doesNotMatch(match[1], /\bsrc\s*=/i, `${pageLabel}: script must be inline without src`);
	}
	for (const match of jsonLdScripts) {
		assert.doesNotThrow(() => JSON.parse(match[2]), `${pageLabel}: JSON-LD script must parse as valid JSON`);
	}

	const themeBody = scripts[0][2];
	assert.doesNotMatch(themeBody, /prefers-color-scheme/, `${pageLabel}: the portal is light by default, not by device`);
	assert.match(themeBody, /dataset\.theme/, `${pageLabel}: theme script must set the theme`);
	assert.match(themeBody, /localStorage/, `${pageLabel}: theme script must manage localStorage`);
	assert.match(themeBody, /removeItem/, `${pageLabel}: theme script must clear storage on returning to light`);
	assert.match(themeBody, /theme-toggle/, `${pageLabel}: theme script must wire .theme-toggle`);
	if (hasCopyPrompt) {
		assert.match(scripts[1][2], /data-ask-ai-root/, `${pageLabel}: second inline script must be CopyPromptScript`);
	}

	const headMatch = html.match(/<head\b[^>]*>([\s\S]*?)<\/head>/i);
	assert.ok(headMatch, `${pageLabel}: missing <head>`);
	assert.match(headMatch[1], /<script\b/i, `${pageLabel}: theme script must live in <head>`);

	assert.doesNotMatch(html, /<astro-island\b/i, `${pageLabel}: must ship no hydrated Astro island`);
	assert.doesNotMatch(
		html,
		/\b(?:src|href)\s*=\s*["'][^"']+\.m?js(?:[?#][^"']*)?["']/i,
		`${pageLabel}: must not load any external .js file`,
	);
}

/** Remove elements explicitly tagged lang="de" so German API data on English pages is not treated as leaked UI text. */
function stripGermanTaggedElements(html) {
	return html.replace(/<([a-z0-9-]+)\b[^>]*\blang="de"[^>]*>[\s\S]*?<\/\1>/gi, "");
}

function escapeRegExp(str) {
	return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

// Words that legitimately appear verbatim in both catalogues at different keys
// (e.g. de.ui.yearStatusPlanned = "Plan" vs en.rolesShort.plan = "Plan").
const SHARED_BILINGUAL_LEAVES = new Set(["Plan"]);

function collectDifferingLeaves(deNode, enNode, out = { deOnly: new Set(), enOnly: new Set() }) {
	if (typeof deNode === "string" && typeof enNode === "string") {
		const deTrim = deNode.trim();
		const enTrim = enNode.trim();
		if (deTrim && enTrim && deTrim !== enTrim && !deTrim.includes("{") && !enTrim.includes("{")) {
			if (!SHARED_BILINGUAL_LEAVES.has(deTrim)) out.deOnly.add(deTrim);
			if (!SHARED_BILINGUAL_LEAVES.has(enTrim)) out.enOnly.add(enTrim);
		}
		return out;
	}
	if (deNode && enNode && typeof deNode === "object" && typeof enNode === "object") {
		for (const key of Object.keys(deNode)) {
			if (key in enNode) {
				collectDifferingLeaves(deNode[key], enNode[key], out);
			}
		}
	}
	return out;
}

function extractCataloguePhrases(obj) {
	const phrases = new Set();
	function walk(node) {
		if (typeof node === "string") {
			// Split on {placeholder} slots and keep static multi-word phrases.
			for (const chunk of node.split(/\{[^}]+\}/)) {
				const cleaned = chunk.replace(/^[\s–·:,()./-]+|[\s–·:,()./-]+$/g, "").trim();
				if (cleaned.includes(" ") && cleaned.length >= 8) {
					phrases.add(cleaned);
				}
			}
			return;
		}
		if (node && typeof node === "object") {
			for (const value of Object.values(node)) {
				walk(value);
			}
		}
	}
	walk(obj);
	return phrases;
}

test("package.json declares all required scripts", async () => {
	const pkg = JSON.parse(await readFile(path.join(pkgRoot, "package.json"), "utf8"));
	for (const script of ["build", "check", "fix", "gen:api", "gen:api:check", "test:unit"]) {
		assert.ok(pkg.scripts[script], `missing script: ${script}`);
	}
});

test("build without HAUSHALT_API_DIR fails with the data module error", () => {
	const result = runAstroBuild(undefined);
	assert.notEqual(result.status, 0, "astro build must fail when HAUSHALT_API_DIR is unset");
	const combined = `${result.stdout}\n${result.stderr}`;
	assert.match(
		combined,
		/Environment variable HAUSHALT_API_DIR is not set/,
		`Expected data module error message in output:\n${combined}`,
	);
});

test("build selects municipality via HAUSHALT_ARS and fails clearly on ambiguity or unknown ARS", async () => {
	// Keep temporary build output on the same filesystem as .astro/ to avoid cross-device EXDEV renames.
	const astroCacheDir = path.join(pkgRoot, ".astro");
	await mkdir(astroCacheDir, { recursive: true });
	const tmpOut = await mkdtemp(path.join(astroCacheDir, "test-out-"));
	try {
		// Unset HAUSHALT_ARS with two municipalities must fail naming both.
		const ambiguous = runAstroBuild(multiFixtureRoot, { outDir: tmpOut });
		assert.notEqual(
			ambiguous.status,
			0,
			"build must fail when release has several municipalities and HAUSHALT_ARS is unset",
		);
		const ambiguousOut = `${ambiguous.stdout}\n${ambiguous.stderr}`;
		assert.match(ambiguousOut, /HAUSHALT_ARS/);
		assert.match(ambiguousOut, /999990000000/);
		assert.match(ambiguousOut, /Musterstadt/);
		assert.match(ambiguousOut, /999990000002/);
		assert.match(ambiguousOut, /Nachbardorf/);

		// Unknown HAUSHALT_ARS must fail naming all available municipalities.
		const unknown = runAstroBuild(multiFixtureRoot, { ars: "999990000999", outDir: tmpOut });
		assert.notEqual(unknown.status, 0, "build must fail when HAUSHALT_ARS is not in the release");
		const unknownOut = `${unknown.stdout}\n${unknown.stderr}`;
		assert.match(unknownOut, /999990000999/);
		assert.match(unknownOut, /999990000000/);
		assert.match(unknownOut, /Musterstadt/);
		assert.match(unknownOut, /999990000002/);
		assert.match(unknownOut, /Nachbardorf/);

		// Matching HAUSHALT_ARS builds the second municipality (Nachbardorf) in both languages.
		const selected = runAstroBuild(multiFixtureRoot, { ars: "999990000002", outDir: tmpOut });
		assert.equal(selected.status, 0, `build for Nachbardorf failed:\n${selected.stdout}\n${selected.stderr}`);
		for (const rel of ["index.html", "en/index.html"]) {
			const html = await readFile(path.join(tmpOut, rel), "utf8");
			assert.match(html, /Nachbardorf/, `${rel} must show Nachbardorf`);
			assert.doesNotMatch(html, /Musterstadt/, `${rel} must not show Musterstadt`);
		}
	} finally {
		await rm(tmpOut, { recursive: true, force: true });
	}
});

test("build from fixture renders all four pages in both languages with full shell invariants", async () => {
	const result = runAstroBuild(fixtureRoot);
	assert.equal(result.status, 0, `astro build failed:\n${result.stdout}\n${result.stderr}`);

	const pageKeys = Object.keys(routes);

	for (const pageKey of pageKeys) {
		for (const locale of locales) {
			const routePath = routes[pageKey][locale];
			const filePath = routeToDistFile(routePath);
			const html = await readFile(filePath, "utf8");
			const pageLabel = `${pageKey}:${locale} (${routePath})`;
			const expectedLang = localeInfo[locale].htmlLang;
			const otherLocale = locale === "de" ? "en" : "de";

			// Root language, area, robots, title, description, landmarks and skip link.
			assert.match(html, new RegExp(`<html\\b[^>]*\\blang="${expectedLang}"`), `${pageLabel}: html lang`);
			assert.match(html, /<html\b[^>]*\bdata-area="arbosphere"/, `${pageLabel}: data-area`);
			assert.doesNotMatch(html, /<meta\b[^>]*name="robots"/, `${pageLabel}: indexable, no robots meta`);
			assert.match(html, /<link\b[^>]*rel="canonical"[^>]*href="https?:\/\/[^"]+"/, `${pageLabel}: canonical`);
			// The prototype note is one quiet line on the start page, not a strip on every page.
			assert.doesNotMatch(html, /class="prototype-note"/, `${pageLabel}: no prototype strip`);
			if (pageKey === "home") {
				assert.match(html, /data-prototype-hint[\s\S]*?<\/p>/, `${pageLabel}: prototype hint on the start page`);
			}
			assert.match(html, /<title>[^<]+<\/title>/, `${pageLabel}: title`);
			assert.match(html, /<meta\b[^>]*name="description"[^>]*content="[^"]+"/, `${pageLabel}: description`);
			assert.match(html, /<a\b[^>]*href="#main"[^>]*>/, `${pageLabel}: skip link`);
			assert.match(html, /<main\b[^>]*id="main"/, `${pageLabel}: main landmark`);

			// Exactly one h1.
			const h1Matches = [...html.matchAll(/<h1\b[^>]*>([\s\S]*?)<\/h1>/gi)];
			assert.equal(h1Matches.length, 1, `${pageLabel}: must have exactly one <h1>`);

			// hreflang alternates for de, en and x-default -> de, each pointing at an existing built file.
			const hreflangs = new Map();
			for (const match of html.matchAll(
				/<link\b[^>]*rel="alternate"[^>]*hreflang="([^"]+)"[^>]*href="([^"]+)"[^>]*>/gi,
			)) {
				hreflangs.set(match[1], match[2]);
			}
			assert.equal(hreflangs.get("de"), `${siteOrigin}${routes[pageKey].de}`, `${pageLabel}: hreflang de`);
			assert.equal(hreflangs.get("en"), `${siteOrigin}${routes[pageKey].en}`, `${pageLabel}: hreflang en`);
			assert.equal(
				hreflangs.get("x-default"),
				`${siteOrigin}${routes[pageKey][defaultLocale]}`,
				`${pageLabel}: hreflang x-default`,
			);
			for (const [langCode, href] of hreflangs) {
				const parsed = new URL(href);
				assert.equal(parsed.origin, siteOrigin, `${pageLabel}: hreflang ${langCode} origin`);
				const targetFile = routeToDistFile(parsed.pathname);
				await access(targetFile);
			}

			// Inline theme script in <head>, no external .js loaded.
			assertAllowedInlineScripts(html, pageLabel);

			// Header contains both the theme switch <button> and the language link to the other locale.
			const headerMatch = html.match(/<header\b[^>]*>([\s\S]*?)<\/header>/i);
			assert.ok(headerMatch, `${pageLabel}: missing <header>`);
			const headerHtml = headerMatch[1];
			assert.match(
				headerHtml,
				/<button\b[^>]*class="theme-toggle"[^>]*type="button"[^>]*aria-label="[^"]+"[^>]*>/i,
				`${pageLabel}: header must contain accessible theme toggle button`,
			);
			assert.match(
				headerHtml,
				new RegExp(
					`<a\\b[^>]*href="${routes[pageKey][otherLocale].replaceAll("/", "\\/")}"[^>]*hreflang="${otherLocale}"`,
				),
				`${pageLabel}: header must link to same page in ${otherLocale}`,
			);

			// Footer legal links in the matching language, licence, and no release label/date (hh-web-latest Req 3).
			const footerMatch = html.match(/<footer\b[^>]*>([\s\S]*?)<\/footer>/i);
			assert.ok(footerMatch, `${pageLabel}: missing <footer>`);
			const footerHtml = footerMatch[1];
			assert.ok(footerHtml.includes(externalLinks.imprint[locale]), `${pageLabel}: imprint link`);
			assert.ok(footerHtml.includes(externalLinks.privacy[locale]), `${pageLabel}: privacy link`);
			assert.ok(footerHtml.includes(externalLinks.accessibility[locale]), `${pageLabel}: accessibility link`);
			assert.equal(footerHtml.includes("2026-01-15.1"), false, `${pageLabel}: footer must not carry release label`);
			assert.ok(
				footerHtml.includes("CC BY 4.0") && footerHtml.includes("https://creativecommons.org/licenses/by/4.0/"),
				`${pageLabel}: data licence linked to licence text`,
			);
			const expectedDate = locale === "de" ? "15. Januar 2026" : "15 January 2026";
			assert.equal(footerHtml.includes(expectedDate), false, `${pageLabel}: footer must not carry release date`);
			assert.ok(
				footerHtml.includes('href="/daten/aktuell/LICENSE.txt"'),
				`${pageLabel}: footer LICENSE.txt must link fixed /daten/aktuell/LICENSE.txt`,
			);

			// English pages mark official German municipality name with lang="de" and carry the notice once.
			const dataNote = en.footer.germanDataNote;
			assert.ok(dataNote, "en.footer.germanDataNote must be non-empty");
			const noteCount = html.split(dataNote).length - 1;
			if (locale === "en") {
				assert.equal(noteCount, 1, `${pageLabel}: English page must state the German-data notice once`);
				assert.match(
					headerHtml,
					/<span\b[^>]*class="brand-municipality"[^>]*lang="de"[^>]*>Musterstadt<\/span>/,
					`${pageLabel}: header municipality must carry lang="de"`,
				);
				assert.match(
					footerHtml,
					/<span\b[^>]*lang="de"[^>]*>Musterstadt<\/span>/,
					`${pageLabel}: footer municipality must carry lang="de"`,
				);
			} else {
				assert.equal(noteCount, 0, `${pageLabel}: German page must not show the English data notice`);
			}

			// Accessible SVG/img elements.
			assertImagesAndSvgsAccessible(html, pageLabel);
		}
	}

	// Derive single-child unassigned display name from the fixture's task lens (never hard-coded).
	const task2026 = JSON.parse(
		await readFile(path.join(fixtureRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
	);
	const unassignedChildren = task2026.nodes.filter((n) => n.parent === "unassigned");
	const soleUnassignedChildLabel = unassignedChildren.length === 1 ? unassignedChildren[0].label : null;

	// Start page content checks (German).
	const deIndex = await readFile(routeToDistFile("/"), "utf8");
	assert.match(deIndex, /<h1\b[^>]*>[^<]*Musterstadt[^<]*\?\s*<\/h1>/);
	assert.ok(deIndex.includes(`20,0${NBSP}Mio.${NBSP}€`), "German start page must show total in short form");
	assert.ok(deIndex.includes(`20,5${NBSP}Mio.${NBSP}€`), "German start page must show planned income");
	assert.ok(deIndex.includes(`+500${NBSP}Tsd.${NBSP}€`), "German start page must show planned result");
	assert.equal([...deIndex.matchAll(/data-bar-row\b/g)].length, 3, "German start page must render 3 bar rows");
	const thirdRowLabelDe = soleUnassignedChildLabel ?? "Ohne Zuordnung";
	assert.ok(
		deIndex.indexOf("Schule und Kultur") < deIndex.indexOf("Innere Verwaltung") &&
			deIndex.indexOf("Innere Verwaltung") < deIndex.indexOf(thirdRowLabelDe),
		"German start page bar rows must be ranked descending",
	);
	if (soleUnassignedChildLabel) {
		assert.ok(
			deIndex.includes(de.lensView.unassignedSingleNote),
			"German start page must show single-child unassigned note",
		);
	}

	// Start page content checks (English).
	const enIndex = await readFile(routeToDistFile("/en/"), "utf8");
	assert.match(enIndex, /<h1\b[^>]*>[\s\S]*?<span\b[^>]*lang="de"[^>]*>Musterstadt<\/span>[\s\S]*?\?\s*<\/h1>/);
	assert.ok(enIndex.includes(`€20.0${NBSP}million`), "English start page must show total in en-GB short form");
	assert.ok(enIndex.includes(`€20.5${NBSP}million`), "English start page must show planned income in en-GB");
	assert.ok(enIndex.includes(`+\u2060€500${NBSP}thousand`), "English start page must show planned result in en-GB");
	assert.equal([...enIndex.matchAll(/data-bar-row\b/g)].length, 3, "English start page must render 3 bar rows");
	const englishAreaRows = [
		["Schools and culture", "Schule und Kultur"],
		["Central administration", "Innere Verwaltung"],
	];
	for (const [enLabel, deLabel] of englishAreaRows) {
		assert.match(
			enIndex,
			new RegExp(
				`<a\\b[^>]*class="bar-link[^"]*"[^>]*>${enLabel}<\\/a>[\\s\\S]*?<span\\b[^>]*lang="de"[^>]*>${deLabel}<\\/span>`,
			),
			`English start page must show "${enLabel}" with German "${deLabel}" in brackets with lang="de"`,
		);
	}
	if (soleUnassignedChildLabel) {
		assert.match(
			enIndex,
			new RegExp(`<a\\b[^>]*class="bar-link[^"]*"[^>]*lang="de"[^>]*>${soleUnassignedChildLabel}<\\/a>`),
			`English start page must mark "${soleUnassignedChildLabel}" with lang="de"`,
		);
	}
	if (soleUnassignedChildLabel) {
		assert.ok(
			enIndex.includes(en.lensView.unassignedSingleNote),
			'English start page must note single-child unassigned as "(unassigned in plan)"',
		);
	} else {
		assert.match(
			enIndex,
			/<a\b[^>]*class="bar-link[^"]*"[^>]*>Not assigned<\/a>/,
			'English start page must translate unassigned node to "Not assigned" without lang="de"',
		);
	}
	assert.equal(enIndex.includes("Ohne Zuordnung"), false, 'English start page must not leak "Ohne Zuordnung"');
	assert.match(
		enIndex,
		/data-overview-source[\s\S]*Budget plan 2025[\s\S]*Budget plan 2026/,
		"English overview source line must name every budget plan read",
	);

	// Data, Method and Glossary headings & content in both languages.
	for (const [pageKey, deHeading, enHeading] of [
		["data", "Quellen und Daten", "Sources and data"],
		["method", "Methode", "Method"],
		["glossary", "Glossar", "Glossary"],
	]) {
		const deHtml = await readFile(routeToDistFile(routes[pageKey].de), "utf8");
		assert.match(deHtml, new RegExp(`<h1\\b[^>]*>${deHeading}<\\/h1>`));
		assert.ok(deHtml.includes(de.pages[pageKey].lead));

		const enHtml = await readFile(routeToDistFile(routes[pageKey].en), "utf8");
		assert.match(enHtml, new RegExp(`<h1\\b[^>]*>${enHeading}<\\/h1>`));
		assert.ok(enHtml.includes(en.pages[pageKey].lead));
	}

	// robots.txt lets every crawler in.
	const robots = await readFile(path.join(distDir, "robots.txt"), "utf8");
	assert.match(robots, /^User-agent:\s*\*/m);
	assert.match(robots, /^Allow:\s*\/$/m);
	assert.doesNotMatch(robots, /^Disallow:\s*\/$/m);
});

test("built English pages contain no German catalogue entries and German pages contain no English catalogue entries", async () => {
	const dePhrases = extractCataloguePhrases(de);
	const enPhrases = extractCataloguePhrases(en);

	// Remove any phrase that happens to appear verbatim in both catalogues.
	const deOnly = [...dePhrases].filter((phrase) => !enPhrases.has(phrase));
	const enOnly = [...enPhrases].filter((phrase) => !dePhrases.has(phrase));
	assert.ok(deOnly.length >= 15, `Expected >= 15 distinct German phrases, got ${deOnly.length}`);
	assert.ok(enOnly.length >= 15, `Expected >= 15 distinct English phrases, got ${enOnly.length}`);

	// Also cover one-word and short leaf entries as full element text or aria-label (L2).
	const leaves = collectDifferingLeaves(de, en);
	const deLeafChecks = [...leaves.deOnly].map((value) => ({
		value,
		textRe: new RegExp(`<(?!title\\b)[a-z0-9-]+(?![^>]*\\blang="de")[^>]*>\\s*${escapeRegExp(value)}\\s*</`, "i"),
		ariaRe: new RegExp(`\\baria-label="${escapeRegExp(value)}"`),
	}));
	const enLeafChecks = [...leaves.enOnly].map((value) => ({
		value,
		textRe: new RegExp(`<[a-z0-9-]+[^>]*>\\s*${escapeRegExp(value)}\\s*</`, "i"),
		ariaRe: new RegExp(`\\baria-label="${escapeRegExp(value)}"`),
	}));
	assert.ok(deLeafChecks.length >= 10, `Expected >= 10 distinct German leaf entries, got ${deLeafChecks.length}`);
	assert.ok(enLeafChecks.length >= 10, `Expected >= 10 distinct English leaf entries, got ${enLeafChecks.length}`);

	for (const pageKey of Object.keys(routes)) {
		const deHtml = await readFile(routeToDistFile(routes[pageKey].de), "utf8");
		for (const phrase of enOnly) {
			assert.equal(
				deHtml.includes(phrase),
				false,
				`German page ${routes[pageKey].de} contains English catalogue phrase: "${phrase}"`,
			);
		}
		for (const check of enLeafChecks) {
			assert.equal(
				check.textRe.test(deHtml),
				false,
				`German page ${routes[pageKey].de} contains English catalogue entry: "${check.value}"`,
			);
			assert.equal(
				check.ariaRe.test(deHtml),
				false,
				`German page ${routes[pageKey].de} contains English aria-label: "${check.value}"`,
			);
		}

		const enHtml = await readFile(routeToDistFile(routes[pageKey].en), "utf8");
		const enWithoutDeData = stripGermanTaggedElements(enHtml);
		for (const phrase of deOnly) {
			assert.equal(
				enWithoutDeData.includes(phrase),
				false,
				`English page ${routes[pageKey].en} contains German catalogue phrase: "${phrase}"`,
			);
		}
		for (const check of deLeafChecks) {
			assert.equal(
				check.textRe.test(enHtml),
				false,
				`English page ${routes[pageKey].en} contains German catalogue entry: "${check.value}"`,
			);
			assert.equal(
				check.ariaRe.test(enHtml),
				false,
				`English page ${routes[pageKey].en} contains German aria-label: "${check.value}"`,
			);
		}
	}
});

async function collectFiles(dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const fullPath = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectFiles(fullPath)));
		} else if (entry.isFile()) {
			files.push(fullPath);
		}
	}
	return files;
}

test("no raw colour literals exist outside src/styles/arbo/, theme.css, and allowlisted tokens/fallbacks in chart-colours.css (review_1 L7)", async () => {
	const arboDir = path.join(srcDir, "styles/arbo");
	const themeCss = path.join(srcDir, "styles/theme.css");
	const chartColoursCss = path.join(srcDir, "styles/chart-colours.css");
	const files = await collectFiles(srcDir);
	const colorPattern = /(?:^|[^&\w-])(?:#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|oklch|oklab)\s*\((?!\s*from\s+var\())/m;

	for (const filePath of files) {
		if (filePath.startsWith(`${arboDir}${path.sep}`) || filePath === themeCss) {
			continue;
		}
		if (!/\.(css|astro|svelte)$/.test(filePath)) {
			continue;
		}
		const content = await readFile(filePath, "utf8");
		const rel = path.relative(pkgRoot, filePath);
		if (filePath === chartColoursCss) {
			// In chart-colours.css, raw colour literals are strictly confined to portal chart OKLCH
			// tokens (--hh-slot-*, --hh-other, --hh-unassigned, --hh-shortfall), precomputed
			// --hh-color: #rrggbb sRGB shade fallbacks, and the @supports probe.
			const stripped = content.replace(/\/\*[\s\S]*?\*\//g, "");
			const lines = stripped.split("\n");
			for (let idx = 0; idx < lines.length; idx++) {
				const line = lines[idx];
				if (!colorPattern.test(line)) continue;
				const allowed =
					/^\s*--hh-(?:slot-[1-8]|other|unassigned|shortfall):\s*oklch\([\d.]+%\s+[\d.]+\s+[\d.]+\);\s*$/.test(line) ||
					/^\s*--hh-color:\s*#[0-9a-f]{6};\s*$/i.test(line) ||
					/^\s*@supports\s*\(\s*color:\s*oklch\(from\s+white\s+l\s+c\s+h\)\s*\)\s*\{\s*$/.test(line);
				assert.ok(allowed, `Disallowed raw colour literal in ${rel}: ${line.trim()}`);
			}
			continue;
		}
		assert.equal(colorPattern.test(content), false, `Raw colour literal found in ${rel}`);
	}

	// L7: RedirectPage.astro must share STUB_INLINE_CSS from src/lib/redirect.ts (no duplicate inline CSS).
	const redirectPageSrc = await readFile(path.join(srcDir, "views/RedirectPage.astro"), "utf8");
	assert.match(
		redirectPageSrc,
		/STUB_INLINE_CSS/,
		"L7: RedirectPage.astro must import STUB_INLINE_CSS from src/lib/redirect.ts",
	);
});

test("no real municipality name is hardcoded anywhere in src/", async () => {
	const files = await collectFiles(srcDir);
	// Match standalone municipality name without flagging the project domain malenter.de.
	const realPlacePattern = /\bMalente\b/i;
	for (const filePath of files) {
		if (!/\.(ts|js|mjs|astro|svelte|css)$/.test(filePath)) {
			continue;
		}
		const content = await readFile(filePath, "utf8");
		const rel = path.relative(pkgRoot, filePath);
		assert.equal(realPlacePattern.test(content), false, `Real municipality name found in ${rel}`);
	}
	assert.doesNotMatch(
		de.source.leavingNotice,
		/malenter\.de/i,
		"de.source.leavingNotice must not hardcode an instance domain (L4)",
	);
	assert.doesNotMatch(
		en.source.leavingNotice,
		/malenter\.de/i,
		"en.source.leavingNotice must not hardcode an instance domain (L4)",
	);
});

test("lens node with empty or null figures shows a missing-figures note instead of 0 € (L2)", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-l2-"));
	const tmpApi = path.join(tmpBase, "api");
	const tmpOut = path.join(tmpBase, "dist");

	try {
		await cp(fixtureRoot, tmpApi, { recursive: true });
		const budgetList = JSON.parse(await readFile(path.join(tmpApi, "v1/budget.json"), "utf8"));
		const ars = budgetList.budgets[0].area.ars;
		const planYear = budgetList.budgets[0].plan_years[0];
		const taskPath = path.join(tmpApi, `v1/budget/${ars}/plans/${planYear}/lenses/task.json`);
		const taskData = JSON.parse(await readFile(taskPath, "utf8"));
		const branchUnit = taskData.nodes.find((n) => n.id === "unit-produktbudget-11201");
		assert.ok(branchUnit, "Expected branch unit node unit-produktbudget-11201 in fixture");
		branchUnit.figures = [];

		const partialGroup = taskData.nodes.find((n) => n.id === "group-1-2");
		assert.ok(partialGroup, "Expected branch node group-1-2 in fixture");
		const planFig = partialGroup.figures.find((f) => f.role === "plan");
		assert.ok(planFig, "Expected plan figure on group-1-2");
		planFig.income = null;
		await writeFile(taskPath, JSON.stringify(taskData, null, 2), "utf8");

		const res = runAstroBuild(tmpApi, { outDir: tmpOut });
		assert.equal(res.status, 0, `Build with missing lens figures failed:\n${res.stdout}\n${res.stderr}`);

		for (const [locale, route, zeroText, noteText] of [
			["de", "/2026/aufgabe/unit-produktbudget-11201/", `0${NBSP}€`, de.unitView.noResultPlanNote],
			["en", "/en/2026/task/unit-produktbudget-11201/", "€0", en.unitView.noResultPlanNote],
		]) {
			const html = await readFile(routeToDistFile(route, tmpOut), "utf8");
			const plainHtml = html
				.replace(
					/<span\b[^>]*\bclass="term-inline[^"]*"[^>]*>\s*<button\b[^>]*>([\s\S]*?)<\/button>\s*(?:<a\b[^>]*class="term-fallback-link[^"]*"[^>]*>[\s\S]*?<\/a>\s*)?<span\b[^>]*\bpopover="auto"[^>]*>[\s\S]*?<\/span>\s*<\/span>/gi,
					"$1",
				)
				.replace(/<!--[\s\S]*?-->/g, "");
			assert.ok(plainHtml.includes(noteText), `${locale} lens page with figures:[] must show missing-figures note`);
			assert.doesNotMatch(
				html,
				/<dl\b[^>]*class="fig-strip/,
				`${locale} lens page with figures:[] must not render a 0 € figures strip`,
			);
			const heroMatch = html.match(/<section\b[^>]*class="section hero[^"]*"[^>]*>([\s\S]*?)<\/section>/i);
			assert.ok(heroMatch, `${locale} lens page missing hero section`);
			assert.equal(
				heroMatch[1].includes(zeroText),
				false,
				`${locale} lens page with figures:[] must not print "${zeroText}" in hero`,
			);
		}

		const dePartialHtml = await readFile(routeToDistFile("/2026/aufgabe/group-1-2/", tmpOut), "utf8");
		const figStripMatch = dePartialHtml.match(/<dl\b[^>]*class="fig-strip[^"]*"[^>]*>([\s\S]*?)<\/dl>/i);
		assert.ok(figStripMatch, "Partial-null group should still render its figures strip");
		const firstCard = figStripMatch[1].match(/<div\b[^>]*class="fig-card[^"]*"[^>]*>([\s\S]*?)<\/div>/i);
		assert.ok(firstCard, "Expected income fig-card");
		assert.equal(
			firstCard[1].includes(`0${NBSP}€`),
			false,
			"Lens node with income:null must not render 0 € for income",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("unit page with one null plan-year figure shows other figures and not-reported instead of no-result-plan note (F1)", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-f1-"));
	const tmpApi = path.join(tmpBase, "api");
	const tmpOut = path.join(tmpBase, "dist");

	try {
		await cp(fixtureRoot, tmpApi, { recursive: true });
		const budgetList = JSON.parse(await readFile(path.join(tmpApi, "v1/budget.json"), "utf8"));
		const ars = budgetList.budgets[0].area.ars;
		const planYear = budgetList.budgets[0].plan_years[0];

		for (const lens of ["task", "department"]) {
			const lensPath = path.join(tmpApi, `v1/budget/${ars}/plans/${planYear}/lenses/${lens}.json`);
			const lensData = JSON.parse(await readFile(lensPath, "utf8"));
			const unitNode = lensData.nodes.find((n) => n.id === "unit-produktbudget-12101");
			assert.ok(unitNode, `Expected unit-produktbudget-12101 in ${lens}.json`);
			const planFig = unitNode.figures.find((f) => f.role === "plan");
			assert.ok(planFig, `Expected plan figure on unit-produktbudget-12101 in ${lens}.json`);
			planFig.income = null;

			// Also verify a unit with truly empty figures still renders noResultPlanNote.
			const emptyUnit = lensData.nodes.find((n) => n.id === "unit-produktbudget-90001");
			assert.ok(emptyUnit, `Expected unit-produktbudget-90001 in ${lens}.json`);
			emptyUnit.figures = [];
			await writeFile(lensPath, JSON.stringify(lensData, null, 2), "utf8");
		}

		const res = runAstroBuild(tmpApi, { outDir: tmpOut });
		assert.equal(res.status, 0, `Build with partial null unit figure failed:\n${res.stdout}\n${res.stderr}`);

		for (const [locale, route, emptyRoute, notReportedText, noResultNote, expectedExpenses, expectedResult] of [
			[
				"de",
				"/2026/einheit/produktbudget-12101/",
				"/2026/einheit/produktbudget-90001/",
				de.lensView.notReported,
				de.unitView.noResultPlanNote,
				`2.500.000${NBSP}€`,
				`\u22122.100.000${NBSP}€`,
			],
			[
				"en",
				"/en/2026/unit/produktbudget-12101/",
				"/en/2026/unit/produktbudget-90001/",
				en.lensView.notReported,
				en.unitView.noResultPlanNote,
				"€2,500,000",
				"\u2212\u2060€2,100,000",
			],
		]) {
			const html = await readFile(routeToDistFile(route, tmpOut), "utf8");
			assert.equal(
				html.includes(noResultNote),
				false,
				`${locale} unit page with partial null figure must not claim there is no result plan (F1)`,
			);
			const figStripMatch = html.match(/<dl\b[^>]*class="fig-strip[^"]*"[^>]*>([\s\S]*?)<\/dl>/i);
			assert.ok(figStripMatch, `${locale} unit page with partial null figure must render figures strip (F1)`);
			assert.ok(
				figStripMatch[1].includes(notReportedText),
				`${locale} unit page must show "${notReportedText}" for null income (F1)`,
			);
			assert.ok(
				figStripMatch[1].includes(expectedExpenses),
				`${locale} unit page must still show non-null expenses (${expectedExpenses}) (F1)`,
			);
			assert.ok(
				figStripMatch[1].includes(expectedResult),
				`${locale} unit page must still show non-null result (${expectedResult}) (F1)`,
			);

			const emptyHtml = await readFile(routeToDistFile(emptyRoute, tmpOut), "utf8");
			const emptyPlain = emptyHtml
				.replace(
					/<span\b[^>]*\bclass="term-inline[^"]*"[^>]*>\s*<button\b[^>]*>([\s\S]*?)<\/button>\s*(?:<a\b[^>]*class="term-fallback-link[^"]*"[^>]*>[\s\S]*?<\/a>\s*)?<span\b[^>]*\bpopover="auto"[^>]*>[\s\S]*?<\/span>\s*<\/span>/gi,
					"$1",
				)
				.replace(/<!--[\s\S]*?-->/g, "");
			assert.ok(
				emptyPlain.includes(noResultNote),
				`${locale} unit page with figures:[] must still show no-result-plan note`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("lens page where parent expenses exceed sum of sub-units keeps 100% shares and states undistributed difference (F2)", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-f2-"));
	const tmpApi = path.join(tmpBase, "api");
	const tmpOut = path.join(tmpBase, "dist");

	try {
		await cp(fixtureRoot, tmpApi, { recursive: true });
		const budgetList = JSON.parse(await readFile(path.join(tmpApi, "v1/budget.json"), "utf8"));
		const ars = budgetList.budgets[0].area.ars;
		const planYear = budgetList.budgets[0].plan_years[0];

		for (const lens of ["task", "department"]) {
			const lensPath = path.join(tmpApi, `v1/budget/${ars}/plans/${planYear}/lenses/${lens}.json`);
			const lensData = JSON.parse(await readFile(lensPath, "utf8"));
			const byId = new Map(lensData.nodes.map((n) => [n.id, n]));
			// Add 100,000 € of expenses directly on parent unit 11201 (not on its sub-units 11202/11203)
			// and propagate to its ancestors so the rest of the tree remains consistent.
			let cur = byId.get("unit-produktbudget-11201");
			assert.ok(cur, `Expected unit-produktbudget-11201 in ${lens}.json`);
			while (cur) {
				const planFig = cur.figures.find((f) => f.role === "plan");
				if (planFig && planFig.expenses !== null) {
					planFig.expenses += 100_000;
					if (planFig.result !== null) planFig.result -= 100_000;
				}
				cur = cur.parent ? byId.get(cur.parent) : null;
			}
			await writeFile(lensPath, JSON.stringify(lensData, null, 2), "utf8");
		}

		const res = runAstroBuild(tmpApi, { outDir: tmpOut });
		assert.equal(res.status, 0, `Build with parent > children sum failed:\n${res.stdout}\n${res.stderr}`);

		for (const [locale, route, rowsExact, nodeExact, diffExact, falseClaim] of [
			[
				"de",
				"/2026/aufgabe/unit-produktbudget-11201/",
				`1.500.000${NBSP}€`,
				`1.600.000${NBSP}€`,
				`100.000${NBSP}€`,
				"die Zeilen ergeben zusammen diesen Betrag",
			],
			[
				"en",
				"/en/2026/task/unit-produktbudget-11201/",
				"€1,500,000",
				"€1,600,000",
				"€100,000",
				"the rows add up to this total",
			],
		]) {
			const html = await readFile(routeToDistFile(route, tmpOut), "utf8");
			const shares = [...html.matchAll(/<span class="bar-share[^"]*">([^<]+)<\/span>/gi)].map((m) =>
				Number.parseFloat(m[1].replace(",", ".").replace(/[^\d.-]/g, "")),
			);
			assert.equal(shares.length, 2, `${locale}: expected 2 sub-unit rows`);
			const shareSum = shares.reduce((a, b) => a + b, 0);
			assert.ok(
				Math.abs(shareSum - 100) <= 0.5,
				`${locale}: sub-unit shares must sum to 100% matching the ring (got ${shareSum.toFixed(1)}%) (F2)`,
			);

			const sumMatch = html.match(/<p\b[^>]*class="rank-sum[^"]*"[^>]*>([\s\S]*?)<\/p>/i);
			assert.ok(sumMatch, `${locale}: missing rank-sum paragraph`);
			const sumText = sumMatch[1].replace(/<[^>]+>/g, " ").replace(/[ \t\r\n]+/g, " ");
			assert.equal(
				sumText.includes(falseClaim),
				false,
				`${locale}: rank-sum must not falsely claim "${falseClaim}" when parent > children sum (F2)`,
			);
			assert.ok(sumText.includes(rowsExact), `${locale}: rank-sum must state rows sum ${rowsExact} (F2)`);
			assert.ok(sumText.includes(nodeExact), `${locale}: rank-sum must state parent figure ${nodeExact} (F2)`);
			assert.ok(sumText.includes(diffExact), `${locale}: rank-sum must state difference ${diffExact} (F2)`);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("start page with null plan totals builds and renders not-reported instead of crashing (L1)", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-l1-"));
	const tmpApi = path.join(tmpBase, "api");
	const tmpOut = path.join(tmpBase, "dist");

	try {
		await cp(fixtureRoot, tmpApi, { recursive: true });
		const budgetList = JSON.parse(await readFile(path.join(tmpApi, "v1/budget.json"), "utf8"));
		const ars = budgetList.budgets[0].area.ars;
		const budgetPath = path.join(tmpApi, `v1/budget/${ars}.json`);
		const budgetData = JSON.parse(await readFile(budgetPath, "utf8"));
		const planFig = budgetData.plans[0].totals.find((f) => f.role === "plan");
		assert.ok(planFig, "Expected plan figure in budget totals");
		planFig.income = null;
		planFig.result = null;
		budgetData.years = computeFiscalYears(budgetData.plans);
		await writeFile(budgetPath, JSON.stringify(budgetData, null, 2), "utf8");

		const res = runAstroBuild(tmpApi, { outDir: tmpOut });
		assert.equal(res.status, 0, `Build with null plan totals failed:\n${res.stdout}\n${res.stderr}`);

		for (const [locale, route, notReportedText, expectedExpenses] of [
			["de", "/", de.lensView.notReported, `20,0${NBSP}Mio.${NBSP}€`],
			["en", "/en/", en.lensView.notReported, `€20.0${NBSP}million`],
		]) {
			const html = await readFile(routeToDistFile(route, tmpOut), "utf8");
			assert.ok(
				html.includes(notReportedText),
				`${locale} start page with null income/result must render "${notReportedText}" (L1)`,
			);
			assert.ok(
				html.includes(expectedExpenses),
				`${locale} start page must still render non-null expenses (${expectedExpenses}) (L1)`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
