// Astro post-build integration for web/wahlen:
// 1. Rewrites dist/.htaccess with the instance's canonical HTTPS redirect and
//    a tight Content-Security-Policy hashed to every executable inline script.
// 2. Generates dist/sitemap.xml listing every indexable German and English page
//    together with its hreflang counterparts and release lastmod.
// 3. Writes dist/robots.txt naming the instance's sitemap URL.

import { createHash } from "node:crypto";
import { existsSync } from "node:fs";
import { copyFile, cp, mkdir, readdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

export const SITEMAP_URL_LIMIT = 50_000;
export const SITEMAP_BYTE_LIMIT = 50 * 1024 * 1024;
export const GENERATED_CSP_MARKER = "# generated-csp-by-wahlen-live-build";

const SCRIPT_EXEC_TYPES = new Set(["", "module", "text/javascript", "application/javascript"]);
const HTTPS_MARKER_RE = /# HTTPS_REDIRECT_START[\s\S]*?# HTTPS_REDIRECT_END/;
const LATEST_MARKER_RE = /# LATEST_REWRITE_START[\s\S]*?# LATEST_REWRITE_END/;
const ROUTE_REDIRECTS_MARKER_RE = /# ROUTE_REDIRECTS_START[\s\S]*?# ROUTE_REDIRECTS_END/;
const DATE_PREFIX_RE = /^(\d{4}-\d{2}-\d{2})/;
const RELEASE_LABEL_RE = /^[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+$/;
const SAFE_DATA_FILE_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*\.(?:csv|parquet|json|txt)$/;

const ELECTION_KIND_REDIRECT_SLUGS = {
	federal: { de: "bundestag", en: "federal" },
	european: { de: "europa", en: "european" },
	state: { de: "landtag", en: "state" },
	district_council: { de: "kreistag", en: "district-council" },
	municipal_council: { de: "gemeinde", en: "municipal-council" },
	mayor: { de: "buergermeister", en: "mayor" },
	district_administrator: { de: "landrat", en: "district-administrator" },
};

function byCodePoint(left, right) {
	if (left < right) return -1;
	if (left > right) return 1;
	return 0;
}

function escapeApacheRegex(host) {
	return host.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function xmlEscape(text) {
	return text
		.replaceAll("&", "&amp;")
		.replaceAll("<", "&lt;")
		.replaceAll(">", "&gt;")
		.replaceAll('"', "&quot;")
		.replaceAll("'", "&apos;");
}

function readTagAttributes(rawAttrs) {
	const map = Object.create(null);
	const attrRe = /([a-zA-Z_:][-a-zA-Z0-9_:.]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g;
	for (const match of rawAttrs.matchAll(attrRe)) {
		map[match[1].toLowerCase()] = match[2] ?? match[3] ?? match[4] ?? "";
	}
	return map;
}

async function listHtmlRelPaths(rootDir, currentDir = rootDir, prefix = "") {
	const dirEntries = await readdir(currentDir, { withFileTypes: true });
	const out = [];
	for (const entry of dirEntries) {
		const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
		const full = path.join(currentDir, entry.name);
		if (entry.isDirectory()) {
			out.push(...(await listHtmlRelPaths(rootDir, full, rel)));
		} else if (entry.isFile() && entry.name.endsWith(".html")) {
			out.push(rel);
		}
	}
	return out.sort(byCodePoint);
}

/**
 * Extract sorted `'sha256-...'` CSP tokens for executable inline scripts only.
 * External `<script src="...">` and non-executable script blocks are ignored.
 * @param {string} html
 * @returns {string[]}
 */
export function extractInlineScriptHashes(html) {
	const tokens = new Set();
	for (const match of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)) {
		const attrs = readTagAttributes(match[1]);
		if ("src" in attrs) continue;
		const mime = (attrs.type ?? "").trim().toLowerCase();
		if (!SCRIPT_EXEC_TYPES.has(mime)) continue;
		const body = match[2];
		if (!body) continue;
		const digest = createHash("sha256").update(body.replaceAll("\r\n", "\n")).digest("base64");
		tokens.add(`'sha256-${digest}'`);
	}
	return [...tokens].sort(byCodePoint);
}

/**
 * Inspect one HTML document's `<head>` for canonical URL, robots noindex,
 * meta refresh, and hreflang alternate links.
 * @param {string} html
 * @param {string} expectedUrl
 */
export function inspectPageHead(html, expectedUrl) {
	const headMatch = html.match(/<head\b[^>]*>([\s\S]*?)<\/head>/i);
	const head = headMatch ? headMatch[1] : "";

	let noindex = false;
	let metaRefresh = false;
	for (const match of head.matchAll(/<meta\b([^>]*)>/gi)) {
		const attrs = readTagAttributes(match[1]);
		if ((attrs.name ?? "").toLowerCase() === "robots" && /\bnoindex\b/i.test(attrs.content ?? "")) {
			noindex = true;
		}
		if ((attrs["http-equiv"] ?? "").toLowerCase() === "refresh") {
			metaRefresh = true;
		}
	}

	let canonical = null;
	const altByLang = new Map();
	for (const match of head.matchAll(/<link\b([^>]*)>/gi)) {
		const attrs = readTagAttributes(match[1]);
		const rels = (attrs.rel ?? "").toLowerCase().split(/\s+/).filter(Boolean);
		if (rels.includes("canonical") && attrs.href) {
			canonical = attrs.href;
		}
		if (rels.includes("alternate") && attrs.hreflang && attrs.href) {
			altByLang.set(attrs.hreflang, attrs.href);
		}
	}

	const alternates = [...altByLang.entries()]
		.sort(([a], [b]) => {
			if (a === "x-default") return 1;
			if (b === "x-default") return -1;
			return byCodePoint(a, b);
		})
		.map(([hreflang, href]) => ({ hreflang, href }));

	return {
		indexable: !noindex && !metaRefresh && canonical === expectedUrl,
		canonical,
		alternates,
	};
}

/**
 * Build the tight Content-Security-Policy value fitting what web/wahlen loads:
 * self-hosted CSS/fonts/icons, hashed inline theme script, inline style attributes
 * for bar widths/noscript rules, zero external fetches, zero forms, zero plugins.
 * @param {readonly string[]} scriptHashes
 * @returns {string}
 */
export function buildWahlenCsp(scriptHashes) {
	const uniqueHashes = [...new Set(scriptHashes)].sort(byCodePoint);
	const scriptDirective = uniqueHashes.length > 0 ? `script-src 'self' ${uniqueHashes.join(" ")}` : "script-src 'self'";
	return [
		"default-src 'self'",
		scriptDirective,
		"style-src 'self' 'unsafe-inline'",
		"img-src 'self'",
		"font-src 'self'",
		"connect-src 'none'",
		"object-src 'none'",
		"base-uri 'self'",
		"form-action 'none'",
		"frame-ancestors 'none'",
	].join("; ");
}

/**
 * Build Apache RewriteRule lines for `/verlauf/`, `/en/history/`, retired
 * `/wahlen/<kind>/`, `/en/elections/<kind>/`, `/wahlbeteiligung/`, `/en/turnout/`,
 * and single-year history pages (`/verlauf/<kind>/<year>/` -> `/verlauf/<kind>/#alle-<year>`).
 * @param {{ publishedKinds: readonly string[]; latestKind: string | null }} opts
 * @returns {string[]}
 */
export function buildWahlenRouteRedirects({ publishedKinds, latestKind }) {
	const publishedSet = new Set(publishedKinds);
	const rules = [];
	const latestSlugs = latestKind ? ELECTION_KIND_REDIRECT_SLUGS[latestKind] : null;
	const deHistoryTarget = latestSlugs ? `/verlauf/${latestSlugs.de}/` : "/wahlen/";
	const enHistoryTarget = latestSlugs ? `/en/history/${latestSlugs.en}/` : "/en/elections/";
	rules.push(`RewriteRule ^verlauf/?$ ${deHistoryTarget} [R=302,L]`);
	rules.push(`RewriteRule ^en/history/?$ ${enHistoryTarget} [R=302,L]`);
	rules.push("RewriteRule ^wahlbeteiligung/?$ /verlauf/wahlbeteiligung/ [R=301,L]");
	rules.push("RewriteRule ^en/turnout/?$ /en/history/turnout/ [R=301,L]");

	for (const [kind, slugs] of Object.entries(ELECTION_KIND_REDIRECT_SLUGS)) {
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

/**
 * Apply canonical HTTPS host redirect, route redirects, the fixed `/daten/wahlen/aktuell/`
 * rewrite for the active release, and the generated CSP header to `.htaccess`.
 * @param {{ template: string; host: string; scriptHashes: readonly string[]; routeRedirects?: readonly string[]; releaseLabel?: string }} opts
 * @returns {string}
 */
export function renderWahlenHtaccess({ template, host, scriptHashes, routeRedirects = [], releaseLabel }) {
	const escaped = escapeApacheRegex(host);
	const canonicalRedirect = [
		"# HTTPS_REDIRECT_START",
		"\tRewriteCond %{SERVER_PORT} !=443 [OR]",
		`\tRewriteCond %{HTTP_HOST} !^${escaped}$ [NC]`,
		`\tRewriteRule ^(.*)$ https://${host}/$1 [R=301,L]`,
		"\t# HTTPS_REDIRECT_END",
	].join("\n");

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
		if (!RELEASE_LABEL_RE.test(releaseLabel)) {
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

/**
 * Render `sitemap.xml` with `xhtml:link` hreflang alternates and `lastmod`.
 * @param {ReadonlyArray<{ loc: string; alternates: ReadonlyArray<{ hreflang: string; href: string }> }>} entries
 * @param {string} lastmod
 * @param {{ maxUrls?: number; maxBytes?: number }} [limits]
 */
export function buildSitemapXml(entries, lastmod, limits = {}) {
	const maxUrls = limits.maxUrls ?? SITEMAP_URL_LIMIT;
	const maxBytes = limits.maxBytes ?? SITEMAP_BYTE_LIMIT;
	if (!/^\d{4}-\d{2}-\d{2}$/.test(lastmod)) {
		throw new Error(`wahlen live-build: invalid lastmod "${lastmod}" (expected YYYY-MM-DD).`);
	}
	if (entries.length === 0) {
		throw new Error("wahlen live-build: refused to write an empty sitemap.xml.");
	}
	if (entries.length > maxUrls) {
		throw new Error(`wahlen live-build: sitemap URL count ${entries.length} exceeds limit ${maxUrls}.`);
	}

	const ordered = [...entries].sort((a, b) => byCodePoint(a.loc, b.loc));
	const chunks = [
		'<?xml version="1.0" encoding="UTF-8"?>',
		'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">',
	];
	for (const item of ordered) {
		chunks.push("  <url>");
		chunks.push(`    <loc>${xmlEscape(item.loc)}</loc>`);
		chunks.push(`    <lastmod>${xmlEscape(lastmod)}</lastmod>`);
		for (const alt of item.alternates) {
			chunks.push(
				`    <xhtml:link rel="alternate" hreflang="${xmlEscape(alt.hreflang)}" href="${xmlEscape(alt.href)}" />`,
			);
		}
		chunks.push("  </url>");
	}
	chunks.push("</urlset>", "");
	const xml = chunks.join("\n");
	const size = Buffer.byteLength(xml, "utf8");
	if (size > maxBytes) {
		throw new Error(`wahlen live-build: sitemap size ${size} bytes exceeds limit ${maxBytes}.`);
	}
	return xml;
}

/**
 * Render `robots.txt` keeping crawler rules and appending `Sitemap:` from `siteOrigin`.
 * @param {string} existing
 * @param {string} siteOrigin
 */
export function buildRobotsTxt(existing, siteOrigin) {
	const lines = existing
		.split(/\r?\n/)
		.map((line) => line.trimEnd())
		.filter((line) => line.length > 0 && !/^sitemap\s*:/i.test(line));
	if (lines.length === 0) {
		lines.push("User-agent: *", "Allow: /");
	}
	lines.push(`Sitemap: ${siteOrigin}/sitemap.xml`);
	return `${lines.join("\n")}\n`;
}

/**
 * Determine the release metadata (`label`, `lastmod`, `ars`) from `WAHLEN_API_DIR/v1/elections.json`.
 * @param {string} [apiDir]
 */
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
	if (typeof label !== "string" || !RELEASE_LABEL_RE.test(label)) {
		throw new Error(`wahlen live-build: invalid release.label in ${electionsFile}.`);
	}
	const envArs = process.env.WAHLEN_ARS?.trim();
	const areas = Array.isArray(parsed?.areas) ? parsed.areas : [];
	const ars = envArs || (areas.length === 1 && typeof areas[0]?.ars === "string" ? areas[0].ars.trim() : null);
	return { apiDir: resolvedApi, label, lastmod: dateMatch[1], ars };
}

/**
 * Derive route redirect rules from the active municipality's election catalogue.
 * @param {string} apiDir
 * @param {string | null} ars
 * @returns {Promise<string[]>}
 */
async function resolveCatalogueRouteRedirects(apiDir, ars) {
	if (!ars) return buildWahlenRouteRedirects({ publishedKinds: [], latestKind: null });
	const catFile = path.join(apiDir, "v1", "elections", `${ars}.json`);
	if (!existsSync(catFile)) return buildWahlenRouteRedirects({ publishedKinds: [], latestKind: null });
	const parsed = JSON.parse(await readFile(catFile, "utf8"));
	const elections = Array.isArray(parsed?.elections) ? parsed.elections : [];
	const publishedKinds = new Set();
	let latestKind = null;
	let latestDate = "";
	for (const el of elections) {
		const kind = el?.kind;
		if (typeof kind !== "string" || !(kind in ELECTION_KIND_REDIRECT_SLUGS)) continue;
		publishedKinds.add(kind);
		const date = typeof el?.date === "string" ? el.date : "";
		if (latestKind === null || date > latestDate) {
			latestKind = kind;
			latestDate = date;
		}
	}
	return buildWahlenRouteRedirects({ publishedKinds: [...publishedKinds], latestKind });
}

/**
 * Determine the release date (`YYYY-MM-DD`) from `WAHLEN_API_DIR/v1/elections.json`.
 * @param {string} [apiDir]
 */
export async function resolveWahlenReleaseDate(apiDir = process.env.WAHLEN_API_DIR?.trim()) {
	return (await resolveWahlenReleaseMeta(apiDir)).lastmod;
}

/**
 * Copy the active release's frozen API answers (`api/v1/...`) and optional open
 * data files (`manifest.json` and every file it lists) into
 * `dist/daten/wahlen/<label>/` so every download and API link resolves directly.
 * @param {{ outDir: string; apiDir: string; label: string }} options
 */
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

function relHtmlToUrl(relPath, siteOrigin) {
	if (relPath === "index.html") return `${siteOrigin}/`;
	if (relPath.endsWith("/index.html")) return `${siteOrigin}/${relPath.slice(0, -"index.html".length)}`;
	return `${siteOrigin}/${relPath}`;
}

/**
 * Write `dist/.htaccess`, `dist/sitemap.xml`, and `dist/robots.txt`.
 * @param {{ outDir: string; site: string; apiDir?: string }} options
 */
export async function emitWahlenDeployFiles({ outDir, site, apiDir }) {
	if (!URL.canParse(site)) {
		throw new Error(`wahlen live-build: invalid site URL "${site}".`);
	}
	const parsedSite = new URL(site);
	if (parsedSite.protocol !== "https:") {
		throw new Error(`wahlen live-build: portal site must use https://, got "${site}".`);
	}
	const siteOrigin = parsedSite.origin;
	const host = parsedSite.host;

	const htmlRelPaths = await listHtmlRelPaths(outDir);
	const hashSet = new Set();
	const sitemapEntries = [];

	for (const rel of htmlRelPaths) {
		const html = await readFile(path.join(outDir, rel), "utf8");
		for (const token of extractInlineScriptHashes(html)) {
			hashSet.add(token);
		}
		const ownUrl = relHtmlToUrl(rel, siteOrigin);
		const info = inspectPageHead(html, ownUrl);
		if (!info.indexable) continue;
		const langs = new Set(info.alternates.map((a) => a.hreflang));
		if (!langs.has("de") || !langs.has("en")) {
			throw new Error(`wahlen live-build: indexable page "${ownUrl}" is missing DE/EN hreflang counterparts.`);
		}
		sitemapEntries.push({ loc: ownUrl, alternates: info.alternates });
	}

	const meta = await resolveWahlenReleaseMeta(apiDir);
	const copiedDataFiles = await stageReleaseAssetsIntoDist({
		outDir,
		apiDir: meta.apiDir,
		label: meta.label,
	});
	const sitemapXml = buildSitemapXml(sitemapEntries, meta.lastmod);
	await writeFile(path.join(outDir, "sitemap.xml"), sitemapXml, "utf8");

	const robotsPath = path.join(outDir, "robots.txt");
	const existingRobots = existsSync(robotsPath) ? await readFile(robotsPath, "utf8") : "";
	await writeFile(robotsPath, buildRobotsTxt(existingRobots, siteOrigin), "utf8");

	const htaccessPath = path.join(outDir, ".htaccess");
	if (!existsSync(htaccessPath)) {
		throw new Error(`wahlen live-build: missing ${htaccessPath} copied from public/.htaccess.`);
	}
	const htaccessTemplate = await readFile(htaccessPath, "utf8");
	const scriptHashes = [...hashSet].sort(byCodePoint);
	const routeRedirects = await resolveCatalogueRouteRedirects(meta.apiDir, meta.ars);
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
 * @returns {import("astro").AstroIntegration}
 */
export default function wahlenLiveBuild() {
	let configuredSite = "";
	return {
		name: "wahlen-live-build",
		hooks: {
			"astro:config:done": ({ config }) => {
				configuredSite = config.site ?? "";
			},
			"astro:build:done": async ({ dir, logger }) => {
				const outDir = fileURLToPath(dir);
				const summary = await emitWahlenDeployFiles({ outDir, site: configuredSite });
				logger.info(
					`wrote .htaccess (${summary.scriptHashes.length} script hash(es)), sitemap.xml (${summary.sitemapCount} URLs, lastmod ${summary.lastmod}) and robots.txt for ${summary.host}`,
				);
			},
		},
	};
}
