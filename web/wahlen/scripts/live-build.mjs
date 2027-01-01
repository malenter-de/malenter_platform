// Astro post-build integration for web/wahlen:
// 1. Rewrites dist/.htaccess with the instance's canonical HTTPS redirect,
//    elections route redirects, fixed /daten/wahlen/aktuell/ rewrite, and tight CSP.
// 2. Stages the active release's frozen API answers & open-data files under dist/daten/wahlen/<label>/.
// 3. Generates dist/sitemap.xml and dist/robots.txt via web-shared/scripts/live-build.

import { existsSync } from "node:fs";
import { copyFile, cp, mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import * as sharedLive from "web-shared/scripts/live-build";
import { loadWahlenWordsSync } from "../src/lib/portal-config.ts";
import { DEFAULT_WORDS } from "../src/lib/words.ts";

export const SITEMAP_URL_LIMIT = sharedLive.MAX_SITEMAP_URLS;
export const SITEMAP_BYTE_LIMIT = sharedLive.MAX_SITEMAP_BYTES;
export const GENERATED_CSP_MARKER = "# generated-csp-by-wahlen-live-build";

export const {
	extractInlineScriptHashes,
	parseHtmlHeadInfo: inspectPageHead,
	renderRobotsTxt: buildRobotsTxt,
	renderSitemapXml: buildSitemapXml,
} = sharedLive;

const HTTPS_MARKER_RE = /# HTTPS_REDIRECT_START[\s\S]*?# HTTPS_REDIRECT_END/;
const LATEST_MARKER_RE = /# LATEST_REWRITE_START[\s\S]*?# LATEST_REWRITE_END/;
const ROUTE_REDIRECTS_MARKER_RE = /# ROUTE_REDIRECTS_START[\s\S]*?# ROUTE_REDIRECTS_END/;
const DATE_PREFIX_RE = /^(\d{4}-\d{2}-\d{2})/;
const SAFE_DATA_FILE_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*\.(?:csv|parquet|json|txt)$/;

function buildElectionKindRedirectSlugs(words = DEFAULT_WORDS) {
	return {
		federal: { de: "bundestag", en: "federal" },
		european: { de: "europa", en: "european" },
		state: { de: "landtag", en: "state" },
		district_council: { de: "kreistag", en: "district-council" },
		municipal_council: {
			de: words.de.municipality.slug,
			en: words.en.council.slug,
		},
		mayor: { de: "buergermeister", en: "mayor" },
		district_administrator: { de: "landrat", en: "district-administrator" },
	};
}

/** Build the tight Content-Security-Policy value fitting what web/wahlen loads. */
export function buildWahlenCsp(scriptHashes) {
	return sharedLive.buildCspHeader(scriptHashes, { imgSrc: "'self'", connectSrc: "'none'", formAction: "'none'" });
}

/** Build Apache RewriteRule lines for elections history and retired kind routes. */
export function buildWahlenRouteRedirects({ publishedKinds, latestKind, words = DEFAULT_WORDS }) {
	const kindSlugs = buildElectionKindRedirectSlugs(words);
	const publishedSet = new Set(publishedKinds);
	const rules = [];
	const latestSlugs = latestKind ? kindSlugs[latestKind] : null;
	const deHistoryTarget = latestSlugs ? `/verlauf/${latestSlugs.de}/` : "/wahlen/";
	const enHistoryTarget = latestSlugs ? `/en/history/${latestSlugs.en}/` : "/en/elections/";
	rules.push(`RewriteRule ^verlauf/?$ ${deHistoryTarget} [R=302,L]`);
	rules.push(`RewriteRule ^en/history/?$ ${enHistoryTarget} [R=302,L]`);
	rules.push("RewriteRule ^wahlbeteiligung/?$ /verlauf/wahlbeteiligung/ [R=301,L]");
	rules.push("RewriteRule ^en/turnout/?$ /en/history/turnout/ [R=301,L]");

	for (const [kind, slugs] of Object.entries(kindSlugs)) {
		const isPublished = publishedSet.has(kind);
		const deTarget = isPublished ? `/verlauf/${slugs.de}/` : "/wahlen/";
		const enTarget = isPublished ? `/en/history/${slugs.en}/` : "/en/elections/";
		rules.push(`RewriteRule ^wahlen/${slugs.de}/?$ ${deTarget} [R=301,L]`);
		rules.push(`RewriteRule ^en/elections/${slugs.en}/?$ ${enTarget} [R=301,L]`);
		if (isPublished) {
			rules.push(
				`RewriteRule ^verlauf/${slugs.de}/(erststimme|zweitstimme|ergebnis)/([a-z0-9-]+)/?$ /verlauf/${slugs.de}/$1/#alle-$2 [R=301,NE,L]`,
			);
			rules.push(
				`RewriteRule ^verlauf/${slugs.de}/(?!(?:erststimme|zweitstimme|ergebnis)/?$)([a-z0-9-]+)/?$ /verlauf/${slugs.de}/#alle-$1 [R=301,NE,L]`,
			);
			rules.push(
				`RewriteRule ^en/history/${slugs.en}/(first-vote|second-vote|result)/([a-z0-9-]+)/?$ /en/history/${slugs.en}/$1/#all-$2 [R=301,NE,L]`,
			);
			rules.push(
				`RewriteRule ^en/history/${slugs.en}/(?!(?:first-vote|second-vote|result)/?$)([a-z0-9-]+)/?$ /en/history/${slugs.en}/#all-$1 [R=301,NE,L]`,
			);
		}
	}
	return rules;
}

/** Apply canonical HTTPS host redirect, route redirects, latest rewrite, and CSP header to `.htaccess`. */
export function renderWahlenHtaccess({ template, host, scriptHashes, routeRedirects = [], releaseLabel }) {
	const canonicalRedirect = sharedLive.buildCanonicalHttpsRedirect(host, { indented: true, markers: true });

	if (!HTTPS_MARKER_RE.test(template)) {
		throw new Error("wahlen live-build: public/.htaccess is missing HTTPS_REDIRECT_START/END markers.");
	}
	let rendered = template.replace(HTTPS_MARKER_RE, canonicalRedirect);
	if (ROUTE_REDIRECTS_MARKER_RE.test(rendered)) {
		const block =
			routeRedirects.length > 0
				? ["# ROUTE_REDIRECTS_START", ...routeRedirects.map((rule) => `\t${rule}`), "\t# ROUTE_REDIRECTS_END"].join(
						"\n",
					)
				: "# ROUTE_REDIRECTS_START\n\t# ROUTE_REDIRECTS_END";
		rendered = rendered.replace(ROUTE_REDIRECTS_MARKER_RE, block);
	}
	let base = rendered.replace(/\n*# generated-csp-by-wahlen-live-build[\s\S]*$/, "").trimEnd();

	if (releaseLabel !== undefined) {
		if (!sharedLive.RELEASE_LABEL_RE.test(releaseLabel)) {
			throw new Error(`wahlen live-build: invalid release label "${releaseLabel}" for /daten/wahlen/aktuell/ rewrite.`);
		}
		if (!LATEST_MARKER_RE.test(base)) {
			throw new Error("wahlen live-build: public/.htaccess is missing LATEST_REWRITE_START/END markers.");
		}
		const latestBlock = [
			"# LATEST_REWRITE_START",
			"\t# Fixed address for the newest release (internal rewrite, status 200, no redirect)",
			`\tRewriteRule ^daten/wahlen/aktuell/(.+)$ /daten/wahlen/${releaseLabel}/$1 [E=latest:1,L]`,
			"\t# LATEST_REWRITE_END",
		].join("\n");
		base = base.replace(LATEST_MARKER_RE, latestBlock);
	}

	const csp = buildWahlenCsp(scriptHashes);
	return `${base}\n\n${GENERATED_CSP_MARKER}\n<IfModule mod_headers.c>\n\tHeader always set Content-Security-Policy "${csp}"\n</IfModule>\n`;
}

/** Determine the release metadata (`label`, `lastmod`, `ars`) from `WAHLEN_API_DIR/v1/elections.json`. */
export async function resolveWahlenReleaseMeta(apiDir = process.env.WAHLEN_API_DIR?.trim()) {
	if (!apiDir) {
		throw new Error("wahlen live-build: WAHLEN_API_DIR is not set; cannot determine sitemap lastmod.");
	}
	const resolvedApi = path.resolve(apiDir);
	const electionsFile = path.join(resolvedApi, "v1", "elections.json");
	if (!existsSync(electionsFile)) {
		throw new Error(`wahlen live-build: missing ${electionsFile} for sitemap lastmod.`);
	}
	const parsed = JSON.parse(await readFile(electionsFile, "utf8"));
	const releasedAt = parsed?.release?.released_at;
	const label = parsed?.release?.label;
	const dateMatch = typeof releasedAt === "string" ? DATE_PREFIX_RE.exec(releasedAt) : null;
	if (!dateMatch) {
		throw new Error(`wahlen live-build: invalid release.released_at in ${electionsFile}.`);
	}
	if (typeof label !== "string" || !sharedLive.RELEASE_LABEL_RE.test(label)) {
		throw new Error(`wahlen live-build: invalid release.label in ${electionsFile}.`);
	}
	const envArs = process.env.WAHLEN_ARS?.trim();
	const areas = Array.isArray(parsed?.areas) ? parsed.areas : [];
	const ars = envArs || (areas.length === 1 && typeof areas[0]?.ars === "string" ? areas[0].ars.trim() : null);
	return { apiDir: resolvedApi, label, lastmod: dateMatch[1], ars };
}

async function resolveCatalogueRouteRedirects(apiDir, ars, words = DEFAULT_WORDS) {
	const kindSlugs = buildElectionKindRedirectSlugs(words);
	if (!ars) return buildWahlenRouteRedirects({ publishedKinds: [], latestKind: null, words });
	const catFile = path.join(apiDir, "v1", "elections", `${ars}.json`);
	if (!existsSync(catFile)) return buildWahlenRouteRedirects({ publishedKinds: [], latestKind: null, words });
	const parsed = JSON.parse(await readFile(catFile, "utf8"));
	const elections = Array.isArray(parsed?.elections) ? parsed.elections : [];
	const publishedKinds = new Set();
	let latestKind = null;
	let latestDate = "";
	for (const el of elections) {
		const kind = el?.kind;
		if (typeof kind !== "string" || !(kind in kindSlugs)) continue;
		publishedKinds.add(kind);
		const date = typeof el?.date === "string" ? el.date : "";
		if (latestKind === null || date > latestDate) {
			latestKind = kind;
			latestDate = date;
		}
	}
	return buildWahlenRouteRedirects({ publishedKinds: [...publishedKinds], latestKind, words });
}

/** Determine the release date (`YYYY-MM-DD`) from `WAHLEN_API_DIR/v1/elections.json`. */
export async function resolveWahlenReleaseDate(apiDir = process.env.WAHLEN_API_DIR?.trim()) {
	return (await resolveWahlenReleaseMeta(apiDir)).lastmod;
}

async function stageReleaseAssetsIntoDist({ outDir, apiDir, label }) {
	const releaseOut = path.join(outDir, "daten", "wahlen", label);
	const apiOut = path.join(releaseOut, "api", "v1");
	await mkdir(apiOut, { recursive: true });
	await cp(path.join(apiDir, "v1"), apiOut, { recursive: true });

	const explicitDataDir = process.env.WAHLEN_DATA_DIR?.trim();
	const parentDir = path.dirname(apiDir);
	const dataDir = explicitDataDir
		? path.resolve(explicitDataDir)
		: existsSync(path.join(parentDir, "daten", "manifest.json"))
			? path.join(parentDir, "daten")
			: existsSync(path.join(parentDir, "manifest.json"))
				? parentDir
				: null;

	let copiedDataFiles = 0;
	if (dataDir && existsSync(path.join(dataDir, "manifest.json"))) {
		const manifestPath = path.join(dataDir, "manifest.json");
		const manifest = JSON.parse(await readFile(manifestPath, "utf8"));
		await copyFile(manifestPath, path.join(releaseOut, "manifest.json"));
		copiedDataFiles += 1;
		for (const item of Array.isArray(manifest?.files) ? manifest.files : []) {
			const name = item?.path;
			if (typeof name !== "string" || !SAFE_DATA_FILE_RE.test(name) || name === "manifest.json") continue;
			const src = path.join(dataDir, name);
			if (!existsSync(src)) continue;
			await copyFile(src, path.join(releaseOut, name));
			copiedDataFiles += 1;
		}
	}
	return copiedDataFiles;
}

/** Write `dist/.htaccess`, `dist/sitemap.xml`, `dist/robots.txt`, and `dist/.portal-id`. */
export async function emitWahlenDeployFiles({ outDir, site, apiDir, words }) {
	const resolvedWords = words ?? loadWahlenWordsSync();
	const { siteOrigin, host } = sharedLive.validateHttpsSite(site, "wahlen live-build");
	const { scriptHashes, sitemapEntries } = await sharedLive.collectHtmlBuildInfo(outDir, siteOrigin, {
		requireBilingualHreflang: true,
		label: "wahlen live-build",
	});

	const meta = await resolveWahlenReleaseMeta(apiDir);
	const copiedDataFiles = await stageReleaseAssetsIntoDist({
		outDir,
		apiDir: meta.apiDir,
		label: meta.label,
	});
	const sitemapXml = sharedLive.renderSitemapXml(sitemapEntries, meta.lastmod);
	await writeFile(path.join(outDir, "sitemap.xml"), sitemapXml, "utf8");

	const robotsPath = path.join(outDir, "robots.txt");
	const existingRobots = existsSync(robotsPath) ? await readFile(robotsPath, "utf8") : "";
	await writeFile(robotsPath, sharedLive.renderRobotsTxt(existingRobots, siteOrigin), "utf8");

	const htaccessPath = path.join(outDir, ".htaccess");
	if (!existsSync(htaccessPath)) {
		throw new Error(`wahlen live-build: missing ${htaccessPath} copied from public/.htaccess.`);
	}
	const htaccessTemplate = await readFile(htaccessPath, "utf8");
	const routeRedirects = await resolveCatalogueRouteRedirects(meta.apiDir, meta.ars, resolvedWords);
	const renderedHtaccess = renderWahlenHtaccess({
		template: htaccessTemplate,
		host,
		scriptHashes,
		routeRedirects,
		releaseLabel: meta.label,
	});
	await writeFile(htaccessPath, renderedHtaccess, "utf8");
	await writeFile(path.join(outDir, ".portal-id"), "wahlen\n", "utf8");

	return {
		host,
		siteOrigin,
		lastmod: meta.lastmod,
		releaseLabel: meta.label,
		copiedDataFiles,
		sitemapCount: sitemapEntries.length,
		scriptHashes,
	};
}

/**
 * Astro integration writing `.htaccess`, `sitemap.xml` and `robots.txt` after build.
 * @param {{ words?: import("../src/lib/words.ts").InstanceWords }} [options]
 * @returns {import("astro").AstroIntegration}
 */
export default function wahlenLiveBuild(options = {}) {
	let configuredSite = "";
	return {
		name: "wahlen-live-build",
		hooks: {
			"astro:config:done": ({ config }) => {
				configuredSite = config.site ?? "";
			},
			"astro:build:done": async ({ dir, logger }) => {
				const outDir = fileURLToPath(dir);
				const summary = await emitWahlenDeployFiles({ outDir, site: configuredSite, words: options.words });
				logger.info(
					`wrote .htaccess (${summary.scriptHashes.length} script hash(es)), sitemap.xml (${summary.sitemapCount} URLs, lastmod ${summary.lastmod}) and robots.txt for ${summary.host}`,
				);
			},
		},
	};
}
