// Built-output verification for header, footer, lens choice on start pages,
// method link in SourceNotice, landmark names, second skip link, mobile CSS,
// and external link host disclosure (hh-web-nav).

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdir, mkdtemp, readdir, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import ts from "typescript";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import {
	dataDocumentsRoute,
	datasetFileRoute,
	directoryRoute,
	externalLinks,
	lensRoute,
	routes,
} from "../src/i18n/routes.ts";
import { fill } from "../src/lib/text.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");
const expectedRepoUrl = "https://github.com/malenter-de/malenter_platform";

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

const XML_NAMESPACE_URIS = new Set(["http://www.w3.org/2000/svg"]);

/**
 * Find literal http(s):// URLs outside comments in source text, exempting W3C
 * XML namespace identifiers (e.g. createElementNS SVG namespace).
 */
function findLiteralHttpUrls(source) {
	const withoutComments = source.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/[^\n]*/g, "$1");
	const matches = withoutComments.match(/https?:\/\/[^\s"'`<>)]+/gi) ?? [];
	return matches.filter((url) => !XML_NAMESPACE_URIS.has(url));
}

test("catalogues, layout types, component boundaries, and external links satisfy hh-web-nav rules", async () => {
	// Requirement 1 + hh-web-yearnav Req 8: nav.explore stays removed; desktop header holds
	// home, trend, glossary ("Begriffe"/"Terms"), data ("Quellen und Daten"/"Sources and data"),
	// and phone menu adds method.
	assert.equal("explore" in de.nav, false, "de.nav must not contain explore");
	assert.equal("explore" in en.nav, false, "en.nav must not contain explore");
	assert.equal(de.nav.glossary, "Begriffe");
	assert.equal(en.nav.glossary, "Terms");
	assert.equal(de.nav.data, "Quellen und Daten");
	assert.equal(en.nav.data, "Sources and data");
	assert.equal(de.nav.trend, "Über die Jahre");
	assert.equal(en.nav.trend, "Over the years");

	// Requirement 1 (L3): type-check Layout.astro's Props["navCurrent"] with TypeScript
	// instead of matching source text — accepts "home" and rejects "explore" with TS2322.
	const layoutPath = path.join(pkgRoot, "src/layouts/Layout.astro");
	const layoutSrc = await readFile(layoutPath, "utf8");
	const frontmatter = layoutSrc.match(/^---\r?\n([\s\S]*?)\r?\n---/)?.[1];
	assert.ok(frontmatter, "Layout.astro must start with frontmatter");
	const probePath = path.join(pkgRoot, "src/layouts/__nav_current_probe__.ts");
	const probePrefix = `${frontmatter}\n`;
	const probeCode = `${probePrefix}export const _navCurrentOk: Props["navCurrent"] = "home";\nexport const _navCurrentBad: Props["navCurrent"] = "explore";\n`;
	const compilerOptions = {
		moduleResolution: ts.ModuleResolutionKind.Bundler,
		allowImportingTsExtensions: true,
		noEmit: true,
		strict: true,
		target: ts.ScriptTarget.ESNext,
		module: ts.ModuleKind.ESNext,
	};
	const host = ts.createCompilerHost(compilerOptions);
	const origGetSourceFile = host.getSourceFile.bind(host);
	host.getSourceFile = (fileName, langVer, ...rest) => {
		if (path.resolve(fileName) === probePath) {
			return ts.createSourceFile(fileName, probeCode, langVer, true);
		}
		return origGetSourceFile(fileName, langVer, ...rest);
	};
	const origFileExists = host.fileExists.bind(host);
	host.fileExists = (fileName) => path.resolve(fileName) === probePath || origFileExists(fileName);
	const program = ts.createProgram([probePath], compilerOptions, host);
	const probeFile = program.getSourceFile(probePath);
	assert.ok(probeFile, "TypeScript program must include the Layout Props probe");
	const probeDiags = program
		.getSemanticDiagnostics(probeFile)
		.filter((d) => (d.start ?? 0) >= probePrefix.length)
		.map((d) => ({
			code: d.code,
			text: ts.flattenDiagnosticMessageText(d.messageText, " "),
		}));
	assert.equal(
		probeDiags.length,
		1,
		`Expected exactly 1 diagnostic (TS2322 for "explore"), got: ${JSON.stringify(probeDiags)}`,
	);
	assert.equal(probeDiags[0].code, 2322, `Expected TS2322 for "explore", got: ${JSON.stringify(probeDiags[0])}`);
	assert.match(probeDiags[0].text, /"explore"/, `Expected diagnostic to name "explore": ${probeDiags[0].text}`);

	// Requirement 9: ui.mainNav texts.
	assert.equal(de.ui.mainNav, "Hauptmenü");
	assert.equal(en.ui.mainNav, "Main");

	// Requirement 7 (review 2 M1): no component, layout or view holds a literal http(s) URL.
	// First prove the detector catches an injected URL while ignoring comments and XML namespaces.
	assert.deepEqual(
		findLiteralHttpUrls(
			'// https://comment.example/\n/* https://block.example/ */\nconst NS = "http://www.w3.org/2000/svg";\n<a href="https://malenter.de/#imprint">x</a>',
		),
		["https://malenter.de/#imprint"],
		"findLiteralHttpUrls must catch literal external URLs without stripping https:// as a comment",
	);
	for (const subdir of ["src/components", "src/layouts", "src/views"]) {
		const dir = path.join(pkgRoot, subdir);
		for (const rel of await collectFiles(dir)) {
			const src = await readFile(path.join(dir, rel), "utf8");
			assert.deepEqual(findLiteralHttpUrls(src), [], `${subdir}/${rel} must not contain a literal external URL`);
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
});

test("externalLinks.sourceCode is one language-independent URL pointing at malenter-de/malenter_platform (M1)", () => {
	assert.equal(
		typeof externalLinks.sourceCode,
		"string",
		"externalLinks.sourceCode must be one language-independent URL string, not duplicated per locale",
	);
	assert.equal(externalLinks.sourceCode, expectedRepoUrl, "externalLinks.sourceCode must point to the repository");
});

test("external footer link labels derive their visible host via {host} instead of hardcoded hosts (L2)", () => {
	for (const [localeName, catalogue] of [
		["de", de],
		["en", en],
	]) {
		for (const key of ["sourceCode", "project", "imprint", "privacy"]) {
			const template = catalogue.footer.links[key];
			assert.ok(
				template.includes("{host}"),
				`${localeName}.footer.links.${key} must use {host} placeholder instead of a literal host`,
			);
			assert.doesNotMatch(
				template,
				/github\.com|malenter\.de/i,
				`${localeName}.footer.links.${key} must not hardcode a hostname: "${template}"`,
			);
		}
		assert.ok(
			fill(catalogue.footer.links.sourceCode, { host: "codeberg.org" }).includes("(codeberg.org)"),
			`${localeName}.footer.links.sourceCode must render a configured host`,
		);
	}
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
		const fileCss = (await Promise.all(cssFiles.map((f) => readFile(path.join(distDir, f), "utf8")))).join("\n");
		// Astro inlines a small style sheet into the pages that use it, so the
		// rules of a component are in the CSS files or in a page's <style>.
		const pagesWithStyles = await Promise.all(
			allFiles.filter((f) => f.endsWith(".html")).map((f) => readFile(path.join(distDir, f), "utf8")),
		);
		const inlineCss = [
			...new Set(
				pagesWithStyles.flatMap((html) => [...html.matchAll(/<style\b[^>]*>([\s\S]*?)<\/style>/gi)].map((m) => m[1])),
			),
		].join("\n");
		const allCss = `${fileCss}\n${inlineCss}`;
		const cssRules = extractCssRules(allCss);

		// Requirement 4 (L3): .nav-inner is a space-between flex row holding brand, nav and tools;
		// .nav-links is display: flex inline in that row above phone width and display: none inside <= 48rem.
		const navInnerRowRule = cssRules.find(
			(r) =>
				r.media === null &&
				/\.nav-inner\b/.test(r.selector) &&
				/display\s*:\s*flex/i.test(r.body) &&
				/justify-content\s*:\s*space-between/i.test(r.body),
		);
		assert.ok(navInnerRowRule, "Built CSS must lay out .nav-inner as a space-between flex row above phone width");
		const navLinksDefaultFlex = cssRules.find(
			(r) =>
				r.media === null &&
				/\.nav-links\b/.test(r.selector) &&
				/display\s*:\s*flex/i.test(r.body) &&
				!/flex-basis\s*:\s*100%|width\s*:\s*100%|\border\s*:/i.test(r.body),
		);
		assert.ok(navLinksDefaultFlex, "Built CSS must display .nav-links inline in the brand row above phone width");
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
		const navToolsHiddenOnPhone = cssRules.find((r) => {
			if (!r.media || !/\.nav-tools\b/.test(r.selector) || !/display\s*:\s*none/i.test(r.body)) {
				return false;
			}
			const m = r.media.match(/(?:max-width\s*:\s*|width\s*<=\s*)([\d.]+)rem/i);
			return m !== null && Number.parseFloat(m[1]) <= 48;
		});
		assert.ok(
			navToolsHiddenOnPhone,
			"Built CSS must hide .nav-tools on a phone so language and theme sit inside the phone menu (<= 2 header rows)",
		);

		// Requirement 4 + hh-web-yearnav Req 5: no rule gives .nav-links overflow-x or flex-wrap: nowrap;
		// .plan-years sets no overflow-x anywhere and keeps wrapping above phone width (mobile sticky bar stays 1 row <= 48px).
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
				assert.doesNotMatch(r.body, /overflow-x\s*:/i, `.plan-years must not scroll horizontally: ${r.body}`);
				if (r.media === null) {
					assert.doesNotMatch(r.body, /flex-wrap\s*:\s*nowrap/i, `.plan-years must wrap above phone width: ${r.body}`);
				}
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

			// Redirect stubs (retired task-root addresses and duplicate /plan/ routes) have no header/footer shell.
			if (/<meta\b[^>]*http-equiv="refresh"/i.test(html)) {
				continue;
			}

			// Brand and "Start"/"Home" lead to / (/en/) on every page (hh-web-overview req 11).
			const yearMatch = route.match(/^\/(?:en\/)?(\d{4})(\/plan)?\//);
			const routeView = yearMatch?.[2] === "/plan" ? "plan" : "default";
			const expectedHomeHref = routes.home[locale];
			const expectedDirectoryYear = yearMatch ? Number.parseInt(yearMatch[1], 10) : 2026;
			const expectedDirectoryHref = directoryRoute(locale, expectedDirectoryYear);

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

			// Requirement 1 & 2 + hh-web-yearnav Req 8: header brand link, 4 desktop links, and 5-link phone <details> menu.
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
			const isYearPage = yearMatch !== null;
			const expectedMainNav = isYearPage
				? locale === "de"
					? ["Start", "Über die Jahre", "Begriffe", "Quellen und Daten", "Verzeichnis"]
					: ["Home", "Over the years", "Terms", "Sources and data", "Directory"]
				: locale === "de"
					? ["Start", "Über die Jahre", "Begriffe", "Quellen und Daten"]
					: ["Home", "Over the years", "Terms", "Sources and data"];
			assert.deepEqual(
				mainNavLinks.map((a) => a.text),
				expectedMainNav,
				`${label}: header main nav entries mismatch`,
			);
			assert.equal(mainNavLinks[0].href, brandHref, `${label}: Start link and brand link must carry the same href`);

			const phoneMenuMatch = headerHtml.match(/<details\b[^>]*class="phone-menu"[^>]*>([\s\S]*?)<\/details>/i);
			assert.ok(phoneMenuMatch, `${label}: missing phone <details class="phone-menu">`);
			const phoneNavMatch = phoneMenuMatch[1].match(/<ul\b[^>]*class="phone-menu-list"[^>]*>([\s\S]*?)<\/ul>/i);
			assert.ok(phoneNavMatch, `${label}: missing phone menu navigation list`);
			const phoneMenuLinks = parseAnchors(phoneNavMatch[1]);
			const expectedPhoneMenu = isYearPage
				? locale === "de"
					? ["Start", "Über die Jahre", "Begriffe", "Quellen und Daten", "Verzeichnis", "Methode"]
					: ["Home", "Over the years", "Terms", "Sources and data", "Directory", "Method"]
				: locale === "de"
					? ["Start", "Über die Jahre", "Begriffe", "Quellen und Daten", "Methode", "Alle Aufgaben von A bis Z"]
					: ["Home", "Over the years", "Terms", "Sources and data", "Method", "All tasks from A to Z"];
			assert.deepEqual(
				phoneMenuLinks.map((a) => a.text),
				expectedPhoneMenu,
				`${label}: phone menu links mismatch`,
			);
			const phoneToolsMatch = phoneMenuMatch[1].match(/<div\b[^>]*data-phone-menu-tools[^>]*>([\s\S]*?)<\/div>/i);
			assert.ok(phoneToolsMatch, `${label}: phone menu must hold language and theme tools`);
			const phoneToolLangLinks = parseAnchors(phoneToolsMatch[1]);
			assert.deepEqual(
				phoneToolLangLinks.map((a) => a.text),
				[locale === "de" ? "English" : "Deutsch"],
				`${label}: phone menu tools must link to the other language`,
			);
			assert.match(
				phoneToolsMatch[1],
				/class="theme-toggle\b/,
				`${label}: phone menu tools must include theme toggle button`,
			);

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

			// Requirement 5 & hh-web-terms Req 6: three <p class="foot-group-label"> naming three <ul> via aria-labelledby,
			// with ZERO <h2> inside <footer> so footer group labels stay out of the content outline.
			assert.doesNotMatch(footerHtml, /<h2\b/i, `${label}: footer must not contain <h2> elements (hh-web-terms Req 6)`);
			const headingMatches = [
				...footNavBody.matchAll(/<p\b[^>]*\bid="([^"]+)"[^>]*class="foot-group-label[^"]*"[^>]*>([\s\S]*?)<\/p>/gi),
			];
			const ulMatches = [...footNavBody.matchAll(/<ul\b[^>]*\baria-labelledby="([^"]+)"[^>]*>([\s\S]*?)<\/ul>/gi)];
			assert.equal(headingMatches.length, 3, `${label}: footer nav must hold 3 <p class="foot-group-label"> labels`);
			assert.equal(ulMatches.length, 3, `${label}: footer nav must hold 3 <ul aria-labelledby> lists`);

			const expectedGroups =
				locale === "de"
					? [
							{
								heading: "Haushalt verstehen",
								links: [
									{ text: "Start", href: expectedHomeHref },
									{ text: "Alle Aufgaben von A bis Z", href: expectedDirectoryHref },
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
										text: "Datenlizenz: CC BY 4.0 (creativecommons.org)",
										href: "https://creativecommons.org/licenses/by/4.0/",
									},
									{
										text: "Lizenzhinweis der Veröffentlichung (LICENSE.txt)",
										href: datasetFileRoute(release.label, "LICENSE.txt"),
									},
									{ text: "Quellcode (github.com)", href: expectedRepoUrl },
								],
							},
							{
								heading: "Projekt und Rechtliches",
								links: [
									{ text: "Malenter, das Projekt hinter dem Portal (malenter.de)", href: externalLinks.project.de },
									{ text: "Impressum (malenter.de)", href: externalLinks.imprint.de },
									{ text: "Datenschutz (malenter.de)", href: externalLinks.privacy.de },
									{ text: "Barrierefreiheit (malenter.de)", href: externalLinks.accessibility.de },
								],
							},
						]
					: [
							{
								heading: "Understanding the budget",
								links: [
									{ text: "Home", href: expectedHomeHref },
									{ text: "All tasks from A to Z", href: expectedDirectoryHref },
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
										text: "Data licence: CC BY 4.0 (creativecommons.org)",
										href: "https://creativecommons.org/licenses/by/4.0/",
									},
									{
										text: "Release licence notice (LICENSE.txt)",
										href: datasetFileRoute(release.label, "LICENSE.txt"),
									},
									{ text: "Source code (github.com)", href: expectedRepoUrl },
								],
							},
							{
								heading: "Project and legal",
								links: [
									{ text: "Malenter, the project behind the portal (malenter.de)", href: externalLinks.project.en },
									{ text: "Legal notice (malenter.de)", href: externalLinks.imprint.en },
									{ text: "Privacy (malenter.de)", href: externalLinks.privacy.en },
									{ text: "Accessibility (malenter.de)", href: externalLinks.accessibility.en },
								],
							},
						];

			const footerHrefs = new Set();
			for (let g = 0; g < 3; g++) {
				assert.equal(
					headingMatches[g][1],
					ulMatches[g][1],
					`${label}: footer group ${g} label id must match ul aria-labelledby`,
				);
				assert.equal(stripTags(headingMatches[g][2]), expectedGroups[g].heading, `${label}: footer group ${g} heading`);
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

			// Requirement 4 + hh-web-yearnav Req 8: every desktop header link is reachable in the phone menu on mobile.
			const phoneMenuHrefs = new Set(phoneMenuLinks.map((l) => l.href));
			for (const navLink of mainNavLinks) {
				assert.ok(
					phoneMenuHrefs.has(navLink.href),
					`${label}: desktop header link ${navLink.href} must also appear in phone menu`,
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
			const landmarksByRole = new Map();
			const tagToRole = {
				header: "banner",
				nav: "navigation",
				main: "main",
				aside: "complementary",
				footer: "contentinfo",
				section: "region",
			};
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
				// An unnamed <section> is not a region landmark per HTML-AAM; all other tags above are.
				if (tag === "section" && !name) continue;
				const role = tagToRole[tag];
				const list = landmarksByRole.get(role) ?? [];
				list.push({ tag, name });
				landmarksByRole.set(role, list);
				if (name) {
					assert.equal(
						landmarkNames.has(name),
						false,
						`${label}: duplicate landmark name "${name}" on <${tag}> and <${landmarkNames.get(name)}>`,
					);
					landmarkNames.set(name, tag);
				}
			}
			// Finding L1: whenever a landmark role occurs more than once on a page, every instance must carry a name
			// so no two landmarks share the empty name.
			for (const [role, entries] of landmarksByRole) {
				if (entries.length > 1) {
					for (const entry of entries) {
						assert.ok(
							entry.name,
							`${label}: multiple ${role} landmarks (${entries.length}) must each have an accessible name`,
						);
					}
				}
			}

			// Overview pages (/ and /en/): three links include "Daten und Downloads" / "Data and downloads", and no lens switch (hh-web-overview req 1 & 2).
			if (route === "/" || route === "/en/") {
				assert.equal(
					html.includes('data-control-group="lens"'),
					false,
					`${label}: overview page must hold no lens switch`,
				);
				const linksMatch = html.match(/<ul\b[^>]*data-overview-links[^>]*>([\s\S]*?)<\/ul>/i);
				assert.ok(linksMatch, `${label}: missing overview links list`);
				const overviewLinks = parseAnchors(linksMatch[1]);
				assert.equal(overviewLinks.length, 3, `${label}: expected 3 links on overview page`);
				const dataLink = overviewLinks.find((l) => l.href === routes.data[locale]);
				assert.ok(dataLink, `${label}: missing data link on overview page`);
				assert.equal(
					dataLink.text,
					locale === "de" ? "Daten und Downloads" : "Data and downloads",
					`${label}: data link must read "Daten und Downloads" / "Data and downloads"`,
				);
			}

			// Year root pages (/{year}/ and /{year}/plan/): carry lens group in ControlBar with task current (<span>) & dept link (<a>).
			const isYearRoot = /^\/(?:en\/)?\d{4}(?:\/plan)?\/$/.test(route);
			if (isYearRoot && yearMatch) {
				const startYear = Number.parseInt(yearMatch[1], 10);
				const lensGroupMatch = html.match(/<fieldset\b[^>]*data-control-group="lens"[^>]*>([\s\S]*?)<\/fieldset>/i);
				assert.ok(lensGroupMatch, `${label}: year root must hold lens group in ControlBar when plan has >1 lens`);
				const items = [
					...lensGroupMatch[1].matchAll(
						/<(a|span)\b([^>]*class="[^"]*\bcontrol-option\b[^"]*"[^>]*)>([\s\S]*?)<\/\1>/gi,
					),
				].map((m) => ({
					tag: m[1].toLowerCase(),
					href: m[2].match(/\bhref="([^"]+)"/i)?.[1] ?? null,
					ariaCurrent: m[2].match(/\baria-current="([^"]+)"/i)?.[1] ?? null,
					text: stripTags(m[3]),
				}));
				assert.equal(items.length, 2, `${label}: expected 2 lens items on year root`);
				assert.equal(items[0].tag, "span", `${label}: current task lens must be text <span>, not a link`);
				assert.equal(items[0].text, locale === "de" ? "Nach Aufgabe" : "By task");
				assert.equal(items[0].ariaCurrent, "true", `${label}: task lens must carry aria-current="true"`);
				assert.equal(items[1].tag, "a", `${label}: inactive department lens must be a link`);
				assert.equal(items[1].text, locale === "de" ? "Nach Zuständigkeit" : "By department");
				assert.equal(items[1].ariaCurrent, null, `${label}: department lens must not carry aria-current`);
				assert.equal(
					items[1].href,
					lensRoute(locale, startYear, "department", undefined, routeView),
					`${label}: department lens must link to ${startYear} (${routeView}) department view`,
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
