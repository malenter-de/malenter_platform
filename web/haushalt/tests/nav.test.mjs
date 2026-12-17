// Built-output verification for header, footer, lens choice on start pages,
// method link in SourceNotice, landmark names, second skip link, mobile CSS,
// external link host disclosure, and concept documentation (hh-web-nav).

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdir, mkdtemp, readdir, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import {
	dataDocumentsRoute,
	datasetFileRoute,
	externalLinks,
	lensRoute,
	planRoute,
	routes,
} from "../src/i18n/routes.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");

async function collectFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const fullPath = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectFiles(fullPath, baseDir)));
		} else if (entry.isFile()) {
			files.push(path.relative(baseDir, fullPath).split(path.sep).join("/"));
		}
	}
	return files.sort();
}

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&#39;", "'")
		.replaceAll("&apos;", "'")
		.replaceAll("&quot;", '"')
		.replaceAll("&amp;", "&")
		.replace(/\s+/g, " ")
		.trim();
}

function routeFromHtmlRel(relPath) {
	if (relPath === "index.html") return "/";
	return `/${relPath.replace(/\/index\.html$/, "")}/`;
}

function parseAnchors(fragmentHtml) {
	return [...fragmentHtml.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)].map((m) => {
		const attrs = m[1];
		const href = attrs.match(/\bhref="([^"]+)"/i)?.[1] ?? null;
		const ariaCurrent = attrs.match(/\baria-current="([^"]+)"/i)?.[1] ?? null;
		return { attrs, href, ariaCurrent, text: stripTags(m[2]) };
	});
}

function extractCssRules(css) {
	const rules = [];
	let i = 0;
	while (i < css.length) {
		const openIdx = css.indexOf("{", i);
		if (openIdx === -1) break;
		const header = css.slice(i, openIdx).trim();
		let depth = 1;
		let j = openIdx + 1;
		while (j < css.length && depth > 0) {
			if (css[j] === "{") depth += 1;
			else if (css[j] === "}") depth -= 1;
			j += 1;
		}
		const body = css.slice(openIdx + 1, j - 1);
		i = j;
		if (header.startsWith("@media")) {
			for (const inner of extractCssRules(body)) {
				rules.push({ media: header, selector: inner.selector, body: inner.body });
			}
		} else if (!header.startsWith("@")) {
			rules.push({ media: null, selector: header, body });
		}
	}
	return rules;
}

function resolveElementTextById(html, id) {
	const escaped = id.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
	const match = html.match(new RegExp(`<([a-z0-9-]+)\\b[^>]*\\bid="${escaped}"[^>]*>([\\s\\S]*?)<\\/\\1>`, "i"));
	return match ? stripTags(match[2]) : null;
}

test("catalogues, layout types, component boundaries, and external links satisfy hh-web-nav rules", async () => {
	// Requirement 1: nav.explore and nav.glossary removed from both catalogues.
	assert.equal("explore" in de.nav, false, "de.nav must not contain explore");
	assert.equal("glossary" in de.nav, false, "de.nav must not contain glossary");
	assert.equal("explore" in en.nav, false, "en.nav must not contain explore");
	assert.equal("glossary" in en.nav, false, "en.nav must not contain glossary");

	// Requirement 1: Layout.astro navCurrent no longer accepts "explore".
	const layoutSrc = await readFile(path.join(pkgRoot, "src/layouts/Layout.astro"), "utf8");
	assert.doesNotMatch(layoutSrc, /navCurrent\?:[^;]*["']explore["']/, 'Layout navCurrent must not accept "explore"');

	// Requirement 9: ui.mainNav texts.
	assert.equal(de.ui.mainNav, "Hauptmenü");
	assert.equal(en.ui.mainNav, "Main");

	// Requirement 7: no component, layout or view holds a literal http(s) URL.
	for (const subdir of ["src/components", "src/layouts", "src/views"]) {
		const dir = path.join(pkgRoot, subdir);
		for (const rel of await collectFiles(dir)) {
			const src = await readFile(path.join(dir, rel), "utf8");
			const withoutComments = src.replace(/\/\/[^\n]*/g, "").replace(/\/\*[\s\S]*?\*\//g, "");
			assert.doesNotMatch(withoutComments, /https?:\/\//i, `${subdir}/${rel} must not contain a literal external URL`);
		}
	}

	// Rule: no component imports a catalogue or a formatter.
	const componentsDir = path.join(pkgRoot, "src/components");
	for (const rel of await collectFiles(componentsDir)) {
		const src = await readFile(path.join(componentsDir, rel), "utf8");
		assert.doesNotMatch(
			src,
			/from\s+["'][^"']*(?:copy|format)/,
			`src/components/${rel} must not import a catalogue or formatter`,
		);
	}

	// Requirement 12: concept document states header purpose, 3 entries, phone rule and 3 footer groups.
	const concept = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	assert.match(concept, /Start\s*\(Home\),\s*Data,\s*Method/i, "concept must name the three header entries");
	assert.match(concept, /no\s+navigation\s+row/i, "concept must state that a phone shows no navigation row");
	assert.match(concept, /three\s+groups/i, "concept must describe the three footer groups");
	assert.match(concept, /understanding the budget/i, "concept must name the first footer group");
	assert.match(concept, /using the data/i, "concept must name the second footer group");
	assert.match(concept, /project and legal/i, "concept must name the third footer group");
});

test("built HTML and CSS satisfy all header, footer, lens-switch, source-notice, skip-link, and landmark requirements", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-nav-"));

	try {
		const build = spawnSync(astroBin, ["build", "--outDir", distDir], {
			cwd: pkgRoot,
			env: { ...process.env, ASTRO_TELEMETRY_DISABLED: "1", HAUSHALT_API_DIR: fixtureApiRoot },
			encoding: "utf8",
		});
		assert.equal(build.status, 0, `astro build failed:\n${build.stdout}\n${build.stderr}`);

		const budgetMeta = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget.json"), "utf8"));
		const release = budgetMeta.release;

		const allFiles = await collectFiles(distDir);
		const htmlFiles = allFiles.filter((f) => f.endsWith(".html"));
		const cssFiles = allFiles.filter((f) => f.endsWith(".css"));
		assert.ok(htmlFiles.length > 0, "Expected built HTML files");
		assert.ok(cssFiles.length > 0, "Expected built CSS files");

		// --- Built CSS checks (Requirements 4 & 5) ---
		const allCss = (await Promise.all(cssFiles.map((f) => readFile(path.join(distDir, f), "utf8")))).join("\n");
		const cssRules = extractCssRules(allCss);

		// Requirement 4: .nav-links is display: flex by default and display: none inside a max-width <= 48rem media query.
		const navLinksDefaultFlex = cssRules.find(
			(r) => r.media === null && /\.nav-links\b/.test(r.selector) && /display\s*:\s*flex/i.test(r.body),
		);
		assert.ok(navLinksDefaultFlex, "Built CSS must display .nav-links as flex above phone width");
		const navLinksHiddenRule = cssRules.find((r) => {
			if (!r.media || !/\.nav-links\b/.test(r.selector) || !/display\s*:\s*none/i.test(r.body)) {
				return false;
			}
			const m = r.media.match(/(?:max-width\s*:\s*|width\s*<=\s*)([\d.]+)rem/i);
			return m !== null && Number.parseFloat(m[1]) <= 48;
		});
		assert.ok(
			navLinksHiddenRule,
			"Built CSS must hide .nav-links with display:none inside a max-width <= 48rem media query",
		);
		const activeLangHiddenOnPhone = cssRules.find((r) => {
			if (!r.media || !/\.lang\s+a\[aria-current=.*true/.test(r.selector) || !/display\s*:\s*none/i.test(r.body)) {
				return false;
			}
			const m = r.media.match(/(?:max-width\s*:\s*|width\s*<=\s*)([\d.]+)rem/i);
			return m !== null && Number.parseFloat(m[1]) <= 48;
		});
		assert.ok(
			activeLangHiddenOnPhone,
			"Built CSS must hide the current language link on a phone so only the other language shows",
		);

		// Requirement 4: no rule gives .nav-links overflow-x or flex-wrap: nowrap.
		for (const r of cssRules) {
			if (/\.nav-links\b/.test(r.selector)) {
				assert.doesNotMatch(r.body, /overflow-x\s*:/i, `.nav-links must not set overflow-x: ${r.selector}{${r.body}}`);
				assert.doesNotMatch(
					r.body,
					/flex-wrap\s*:\s*nowrap/i,
					`.nav-links must not set flex-wrap: nowrap: ${r.selector}{${r.body}}`,
				);
			}
			if (/\.plan-years\b/.test(r.selector)) {
				assert.doesNotMatch(r.body, /overflow-x\s*:/i, `.plan-years must wrap instead of scrolling: ${r.body}`);
				assert.doesNotMatch(r.body, /flex-wrap\s*:\s*nowrap/i, `.plan-years must not set flex-wrap: nowrap: ${r.body}`);
			}
		}

		// Requirement 5: every footer link has min-height: var(--arbo-target).
		const footLinkTargetRule = cssRules.find(
			(r) => /\.foot-group\b[^,]*\ba\b/.test(r.selector) && /min-height\s*:\s*var\(--arbo-target\)/i.test(r.body),
		);
		assert.ok(footLinkTargetRule, "Built CSS must give footer links min-height: var(--arbo-target)");

		// Requirement 5: 1 column default, 2 from ~34rem, 3 from 48rem.
		const footOneCol = cssRules.find(
			(r) =>
				r.media === null &&
				/\.foot-nav\b/.test(r.selector) &&
				/grid-template-columns\s*:\s*minmax\(0,\s*1fr\)/i.test(r.body),
		);
		const footTwoCol = cssRules.find(
			(r) =>
				r.media !== null &&
				/(?:min-width\s*:\s*34rem|width\s*>=\s*34rem)/i.test(r.media) &&
				/\.foot-nav\b/.test(r.selector) &&
				/grid-template-columns\s*:\s*repeat\(2,/i.test(r.body),
		);
		const footThreeCol = cssRules.find(
			(r) =>
				r.media !== null &&
				/(?:min-width\s*:\s*48rem|width\s*>=\s*48rem)/i.test(r.media) &&
				/\.foot-nav\b/.test(r.selector) &&
				/grid-template-columns\s*:\s*repeat\(3,/i.test(r.body),
		);
		assert.ok(footOneCol, "Built CSS must lay out .foot-nav in 1 column on phones");
		assert.ok(footTwoCol, "Built CSS must lay out .foot-nav in 2 columns from 34rem");
		assert.ok(footThreeCol, "Built CSS must lay out .foot-nav in 3 columns from 48rem");

		// --- Built HTML checks across EVERY page ---
		let sourceNoticePages = 0;

		for (const rel of htmlFiles) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			const route = routeFromHtmlRel(rel);
			const locale = route === "/en/" || route.startsWith("/en/") ? "en" : "de";
			const label = `${locale}:${route}`;

			// Determine expected year-scoped homeHref for this page.
			const yearMatch = route.match(/^\/(?:en\/)?(\d{4})\//);
			const expectedHomeHref = yearMatch ? planRoute(locale, Number.parseInt(yearMatch[1], 10)) : routes.home[locale];

			// Requirement 10: two skip links in exact order, second targeting footer-nav with tabindex="-1".
			const skipLinks = [...html.matchAll(/<a\b[^>]*class="skip"[^>]*>([\s\S]*?)<\/a>/gi)].map((m) => ({
				href: m[0].match(/\bhref="([^"]+)"/i)?.[1],
				text: stripTags(m[1]),
			}));
			assert.equal(skipLinks.length, 2, `${label}: expected exactly 2 skip links`);
			assert.equal(skipLinks[0].href, "#main", `${label}: first skip link targets #main`);
			assert.equal(skipLinks[0].text, locale === "de" ? "Zum Inhalt springen" : "Skip to content");
			assert.equal(skipLinks[1].href, "#footer-nav", `${label}: second skip link targets #footer-nav`);
			assert.equal(
				skipLinks[1].text,
				locale === "de"
					? "Zur Übersicht aller Seiten am Seitenende springen"
					: "Skip to the list of all pages at the end of the page",
			);

			// Requirement 1 & 2: header brand link and main nav (3 entries, exact texts, same homeHref).
			const headerMatch = html.match(/<header\b[^>]*>([\s\S]*?)<\/header>/i);
			assert.ok(headerMatch, `${label}: missing <header>`);
			const headerHtml = headerMatch[1];

			const brandMatch = headerHtml.match(/<a\b[^>]*class="brand"[^>]*>/i);
			assert.ok(brandMatch, `${label}: missing .brand link`);
			const brandHref = brandMatch[0].match(/\bhref="([^"]+)"/i)?.[1];
			assert.equal(brandHref, expectedHomeHref, `${label}: brand link must point to ${expectedHomeHref}`);

			const mainNavMatch = headerHtml.match(/<nav\b[^>]*class="nav-links"[^>]*>([\s\S]*?)<\/nav>/i);
			assert.ok(mainNavMatch, `${label}: missing main <nav class="nav-links">`);
			const mainNavLinks = parseAnchors(mainNavMatch[1]);
			assert.deepEqual(
				mainNavLinks.map((a) => a.text),
				locale === "de" ? ["Start", "Daten", "Methode"] : ["Home", "Data", "Method"],
				`${label}: header main nav must hold exactly the 3 entries in order`,
			);
			assert.equal(mainNavLinks[0].href, brandHref, `${label}: Start link and brand link must carry the same href`);

			// Requirement 1: no header link reads Erkunden, Explore, Glossar or Glossary.
			for (const a of parseAnchors(headerHtml)) {
				assert.doesNotMatch(
					a.text,
					/^(?:Erkunden|Explore|Glossar|Glossary)$/i,
					`${label}: forbidden header link "${a.text}"`,
				);
			}

			// Requirement 5 & 6: footer order, single <nav>, three <h2> + <ul aria-labelledby> groups, release line.
			const footerMatch = html.match(/<footer\b[^>]*>([\s\S]*?)<\/footer>/i);
			assert.ok(footerMatch, `${label}: missing <footer>`);
			const footerHtml = footerMatch[1];

			const footerNavs = [...footerHtml.matchAll(/<nav\b([^>]*)>([\s\S]*?)<\/nav>/gi)];
			assert.equal(footerNavs.length, 1, `${label}: <footer> must hold exactly one <nav>`);
			const footNavAttrs = footerNavs[0][1];
			const footNavBody = footerNavs[0][2];
			assert.match(footNavAttrs, /\bid="footer-nav"/, `${label}: footer nav must carry id="footer-nav"`);
			assert.match(footNavAttrs, /\btabindex="-1"/, `${label}: footer nav must carry tabindex="-1"`);
			assert.match(
				footNavAttrs,
				new RegExp(`\\baria-label="${locale === "de" ? "Fußzeile" : "Footer"}"`),
				`${label}: footer nav must be named from ui.footerNav`,
			);

			// Requirement 6: order inside footer (independence, [germanDataNote on en], nav, meta without licence).
			const indepIdx = footerHtml.indexOf('class="foot-independence"');
			const noteIdx = footerHtml.indexOf('class="foot-data-note"');
			const navIdx = footerHtml.indexOf('id="footer-nav"');
			const metaIdx = footerHtml.indexOf('class="foot-meta');
			assert.ok(indepIdx >= 0 && navIdx > indepIdx && metaIdx > navIdx, `${label}: wrong footer element order`);
			if (locale === "en") {
				assert.ok(noteIdx > indepIdx && noteIdx < navIdx, `${label}: English data note must sit before footer nav`);
			} else {
				assert.equal(noteIdx, -1, `${label}: German footer must not render germanDataNote`);
			}
			const metaMatch = footerHtml.match(/<p\b[^>]*class="foot-meta[^"]*"[^>]*>([\s\S]*?)<\/p>/i);
			assert.ok(metaMatch, `${label}: missing footer meta line`);
			const metaText = stripTags(metaMatch[1]);
			const expectedMeta =
				locale === "de"
					? `Stand: 15. Januar 2026 (Release ${release.label})`
					: `As of 15 January 2026 (release ${release.label})`;
			assert.equal(metaText, expectedMeta, `${label}: footer release line must omit the licence`);

			// Requirement 5: three <h2> naming three <ul> via aria-labelledby, exact texts & targets in order.
			const h2Matches = [...footNavBody.matchAll(/<h2\b[^>]*\bid="([^"]+)"[^>]*>([\s\S]*?)<\/h2>/gi)];
			const ulMatches = [...footNavBody.matchAll(/<ul\b[^>]*\baria-labelledby="([^"]+)"[^>]*>([\s\S]*?)<\/ul>/gi)];
			assert.equal(h2Matches.length, 3, `${label}: footer nav must hold 3 <h2> elements`);
			assert.equal(ulMatches.length, 3, `${label}: footer nav must hold 3 <ul aria-labelledby> lists`);

			const expectedGroups =
				locale === "de"
					? [
							{
								heading: "Haushalt verstehen",
								links: [
									{ text: "Start", href: expectedHomeHref },
									{ text: "Glossar: Begriffe in einem Satz", href: routes.glossary.de },
									{ text: "Methode: wie die Zahlen gelesen und geprüft werden", href: routes.method.de },
								],
							},
							{
								heading: "Daten nutzen",
								links: [
									{ text: "Daten und Downloads", href: routes.data.de },
									{ text: "Originaldokumente (Quellen)", href: dataDocumentsRoute("de") },
									{
										text: `Datenlizenz: ${release.licence}`,
										href: datasetFileRoute(release.label, "LICENSE.txt"),
									},
									{ text: "Quellcode (github.com)", href: externalLinks.sourceCode.de },
								],
							},
							{
								heading: "Projekt und Rechtliches",
								links: [
									{ text: "Malenter, das Projekt hinter dem Portal (malenter.de)", href: externalLinks.project.de },
									{ text: "Impressum und Kontakt (malenter.de)", href: externalLinks.imprint.de },
									{ text: "Datenschutz (malenter.de)", href: externalLinks.privacy.de },
								],
							},
						]
					: [
							{
								heading: "Understanding the budget",
								links: [
									{ text: "Home", href: expectedHomeHref },
									{ text: "Glossary: terms in one sentence", href: routes.glossary.en },
									{ text: "Method: how the figures are read and checked", href: routes.method.en },
								],
							},
							{
								heading: "Using the data",
								links: [
									{ text: "Data and downloads", href: routes.data.en },
									{ text: "Source documents", href: dataDocumentsRoute("en") },
									{
										text: `Data licence: ${release.licence}`,
										href: datasetFileRoute(release.label, "LICENSE.txt"),
									},
									{ text: "Source code (github.com)", href: externalLinks.sourceCode.en },
								],
							},
							{
								heading: "Project and legal",
								links: [
									{ text: "Malenter, the project behind the portal (malenter.de)", href: externalLinks.project.en },
									{ text: "Legal notice and contact (malenter.de)", href: externalLinks.imprint.en },
									{ text: "Privacy statement (malenter.de)", href: externalLinks.privacy.en },
								],
							},
						];

			const footerHrefs = new Set();
			for (let g = 0; g < 3; g++) {
				assert.equal(
					h2Matches[g][1],
					ulMatches[g][1],
					`${label}: footer group ${g} h2 id must match ul aria-labelledby`,
				);
				assert.equal(stripTags(h2Matches[g][2]), expectedGroups[g].heading, `${label}: footer group ${g} heading`);
				const links = parseAnchors(ulMatches[g][2]);
				assert.deepEqual(
					links.map((l) => ({ text: l.text, href: l.href })),
					expectedGroups[g].links,
					`${label}: footer group ${g} links`,
				);
				for (const l of links) {
					footerHrefs.add(l.href);
					if (l.href === route) {
						assert.equal(
							l.ariaCurrent,
							"page",
							`${label}: active footer link ${l.href} must carry aria-current="page"`,
						);
					} else {
						assert.equal(l.ariaCurrent, null, `${label}: inactive footer link ${l.href} must not carry aria-current`);
					}
				}
			}

			// Requirement 4: every address in header nav is also in footer nav of the same page.
			for (const navLink of mainNavLinks) {
				assert.ok(
					footerHrefs.has(navLink.href),
					`${label}: header link ${navLink.href} must also appear in footer nav`,
				);
			}

			// Requirement 7: every external link leaving the portal names its host in its visible text.
			for (const a of parseAnchors(html)) {
				if (a.href && /^https?:\/\//i.test(a.href)) {
					const host = new URL(a.href).hostname;
					assert.ok(
						a.text.includes(host),
						`${label}: external link ${a.href} must name host "${host}" in visible text "${a.text}"`,
					);
				}
			}

			// Requirement 8: every SourceNotice renders the method link with the exact text.
			const sourceNotices = [...html.matchAll(/<aside\b[^>]*data-source-notice[^>]*>([\s\S]*?)<\/aside>/gi)];
			if (sourceNotices.length > 0) {
				sourceNoticePages += 1;
				const expectedMethodText =
					locale === "de" ? "So werden diese Zahlen gelesen und geprüft" : "How these figures are read and checked";
				for (const sn of sourceNotices) {
					const snLinks = parseAnchors(sn[1]);
					const methodLink = snLinks.find((l) => l.href === routes.method[locale]);
					assert.ok(methodLink, `${label}: SourceNotice missing link to ${routes.method[locale]}`);
					assert.equal(methodLink.text, expectedMethodText, `${label}: SourceNotice method link text`);
				}
			}

			// Requirement 9: no <nav> aria-label contains "navigation" / "Navigation", and no two landmarks share a name.
			const navTags = [...html.matchAll(/<nav\b([^>]*)>/gi)];
			for (const m of navTags) {
				const ariaLabel = m[1].match(/\baria-label="([^"]+)"/i)?.[1];
				assert.ok(ariaLabel, `${label}: every <nav> must carry an aria-label`);
				assert.doesNotMatch(
					ariaLabel,
					/navigation/i,
					`${label}: <nav> aria-label "${ariaLabel}" contains "navigation"`,
				);
			}

			const landmarkNames = new Map();
			for (const m of html.matchAll(/<(header|nav|main|aside|footer|section)\b([^>]*)>/gi)) {
				const tag = m[1].toLowerCase();
				const attrs = m[2];
				const directLabel = attrs.match(/\baria-label="([^"]+)"/i)?.[1];
				const labelledBy = attrs.match(/\baria-labelledby="([^"]+)"/i)?.[1];
				let name = directLabel ?? null;
				if (!name && labelledBy) {
					name = labelledBy
						.split(/\s+/)
						.map((id) => resolveElementTextById(html, id) ?? "")
						.join(" ")
						.trim();
				}
				if (name) {
					assert.equal(
						landmarkNames.has(name),
						false,
						`${label}: duplicate landmark name "${name}" on <${tag}> and <${landmarkNames.get(name)}>`,
					);
					landmarkNames.set(name, tag);
				}
			}

			// Requirements 3 & 11: Start pages (/, /2026/, /2025/, /en/, /en/2026/, /en/2025/).
			const isStartPage = route === "/" || route === "/en/" || /^\/(?:en\/)?\d{4}\/$/.test(route);
			if (isStartPage) {
				const startYear = yearMatch ? Number.parseInt(yearMatch[1], 10) : Math.max(...budgetMeta.budgets[0].plan_years);

				// Requirement 3: inside #areas-heading section, after ring/list, lens control with task current & dept link.
				const areasMatch = html.match(
					/<section\b[^>]*aria-labelledby="areas-heading"[^>]*>([\s\S]*?)<\/section>\s*<section/i,
				);
				assert.ok(areasMatch, `${label}: missing #areas-heading section`);
				const areasHtml = areasMatch[1];
				const explorerIdx = areasHtml.indexOf("data-level-explorer");
				const lensSwitchIdx = areasHtml.indexOf("data-lens-switch");
				assert.ok(explorerIdx >= 0, `${label}: missing LevelExplorer inside #areas-heading`);
				assert.ok(
					lensSwitchIdx > explorerIdx,
					`${label}: lens switch must stand after ring and list in #areas-heading`,
				);

				const lensTail = areasHtml.slice(lensSwitchIdx);
				const lensSegMatch = lensTail.match(/<div\b[^>]*class="lens-seg"[^>]*>([\s\S]*?)<\/div>/i);
				assert.ok(lensSegMatch, `${label}: could not extract .lens-seg inside lens switch`);
				const lensLinks = parseAnchors(lensSegMatch[1]);
				assert.equal(lensLinks.length, 2, `${label}: expected 2 lens switch links on start page`);
				assert.equal(lensLinks[0].text, locale === "de" ? "Nach Aufgabe" : "By task");
				assert.equal(lensLinks[0].ariaCurrent, "true", `${label}: task lens must carry aria-current="true"`);
				assert.equal(lensLinks[1].text, locale === "de" ? "Nach Amt" : "By department");
				assert.equal(lensLinks[1].ariaCurrent, null, `${label}: department lens must not carry aria-current`);
				assert.equal(
					lensLinks[1].href,
					lensRoute(locale, startYear, "department"),
					`${label}: department lens must link to ${startYear} department view`,
				);

				// Requirement 11: data card reads "Daten und Downloads" / "Data and downloads".
				const onwardMatch = html.match(/<ul\b[^>]*class="onward-grid"[^>]*>([\s\S]*?)<\/ul>/i);
				assert.ok(onwardMatch, `${label}: missing onward-grid`);
				const dataCard = onwardMatch[1].match(
					new RegExp(`<a\\b[^>]*href="${routes.data[locale].replaceAll("/", "\\/")}"[^>]*>([\\s\\S]*?)<\\/a>`, "i"),
				);
				assert.ok(dataCard, `${label}: missing onward card to data page`);
				const strongMatch = dataCard[1].match(/<strong\b[^>]*>([\s\S]*?)<\/strong>/i);
				assert.ok(strongMatch, `${label}: onward data card missing title`);
				assert.equal(
					stripTags(strongMatch[1]),
					locale === "de" ? "Daten und Downloads" : "Data and downloads",
					`${label}: onward data card must not promise an interface in its label`,
				);
			}
		}

		assert.ok(sourceNoticePages >= 8, `Expected SourceNotice on multiple built pages, found ${sourceNoticePages}`);

		// Verify #documents target id sits on the documents <section> of both Data pages.
		for (const locale of ["de", "en"]) {
			const dataFile = path.join(distDir, routes.data[locale].replace(/^\/|\/$/g, ""), "index.html");
			const dataHtml = await readFile(dataFile, "utf8");
			assert.match(
				dataHtml,
				/<section\b[^>]*\bid="documents"[^>]*\baria-labelledby="documents-heading"/i,
				`Data page (${locale}) documents section must carry id="documents"`,
			);
		}
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});
