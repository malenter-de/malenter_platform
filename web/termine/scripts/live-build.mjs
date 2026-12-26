// Astro post-build integration for web/termine:
// 1. Verifies dist/ holds no path owned by the feeds upload (abo/, api/v1/, termin/<uuid>.ics).
// 2. Generates dist/sitemap.xml listing every indexable German and English page
//    (with hreflang alternates and lastmod from dates.json written_at; past dates omitted).
// 3. Writes dist/robots.txt naming the instance's sitemap URL.
// 4. Rewrites dist/.htaccess with the instance's canonical 301 HTTPS redirect
//    and a tight Content-Security-Policy hashed to every executable inline script.
// 5. Writes dist/.portal-id ("termine").

import { createHash } from "node:crypto";
import { existsSync } from "node:fs";
import { readdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

export const SITEMAP_URL_LIMIT = 50_000;
export const SITEMAP_BYTE_LIMIT = 50 * 1024 * 1024;
export const GENERATED_CSP_MARKER = "# generated-csp-by-termine-live-build";

/** Paths owned strictly by the feeds upload (`termine.upload.is_owned_feed_path`). */
export const FOREIGN_FEED_PATTERNS = [
	/^abo\/[a-z0-9][a-z0-9-]*\.(ics|xml)$/,
	/^api\/v1\/(dates|feeds|sources)\.json$/,
	/^termin\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.ics$/,
];

const SCRIPT_EXEC_TYPES = new Set(["", "module", "text/javascript", "application/javascript"]);
const HTTPS_MARKER_RE = /# HTTPS_REDIRECT_START[\s\S]*?# HTTPS_REDIRECT_END/;
const DATE_PREFIX_RE = /^(\d{4}-\d{2}-\d{2})/;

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

async function listAllRelPaths(rootDir, currentDir = rootDir, prefix = "") {
	const dirEntries = await readdir(currentDir, { withFileTypes: true });
	const out = [];
	for (const entry of dirEntries) {
		const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
		const full = path.join(currentDir, entry.name);
		if (entry.isDirectory()) {
			out.push(...(await listAllRelPaths(rootDir, full, rel)));
		} else if (entry.isFile()) {
			out.push(rel);
		}
	}
	return out.sort(byCodePoint);
}

/** Return true if `relPath` lies in a path owned by the feeds upload. */
export function isForeignFeedPath(relPath) {
	return FOREIGN_FEED_PATTERNS.some((rx) => rx.test(relPath));
}

/** Throw if `outDir` contains any file matching a feeds-owned foreign path (Requirement 1c). */
export async function assertNoForeignDistFiles(outDir) {
	const allFiles = await listAllRelPaths(outDir);
	const bad = allFiles.filter(isForeignFeedPath);
	if (bad.length > 0) {
		throw new Error(`termine live-build: dist/ must never ship feeds-owned path(s): ${bad.join(", ")}`);
	}
	return allFiles;
}

/** Extract sorted `'sha256-...'` CSP tokens for executable inline scripts only. */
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

/** Inspect an HTML document's `<head>` for canonical URL, noindex, meta refresh, and hreflang links. */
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
 * Build the tight Content-Security-Policy for web/termine:
 * same-origin fetches only (`connect-src 'self'` for `/api/v1/dates.json` and
 * `/_data/dates.<hash>.json`), hashed inline scripts, zero external hosts, zero forms.
 */
export function buildTermineCsp(scriptHashes) {
	const uniqueHashes = [...new Set(scriptHashes)].sort(byCodePoint);
	const scriptDirective = uniqueHashes.length > 0 ? `script-src 'self' ${uniqueHashes.join(" ")}` : "script-src 'self'";
	return [
		"default-src 'self'",
		scriptDirective,
		"style-src 'self' 'unsafe-inline'",
		"img-src 'self'",
		"font-src 'self'",
		"connect-src 'self'",
		"object-src 'none'",
		"base-uri 'self'",
		"form-action 'none'",
		"frame-ancestors 'none'",
	].join("; ");
}

/** Apply canonical HTTPS host redirect and generated CSP header to `.htaccess`. */
export function renderTermineHtaccess({ template, host, scriptHashes }) {
	const escaped = escapeApacheRegex(host);
	const canonicalRedirect = [
		"# HTTPS_REDIRECT_START",
		"\tRewriteCond %{SERVER_PORT} !=443 [OR]",
		`\tRewriteCond %{HTTP_HOST} !^${escaped}$ [NC]`,
		`\tRewriteRule ^(.*)$ https://${host}/$1 [R=301,L]`,
		"\t# HTTPS_REDIRECT_END",
	].join("\n");

	if (!HTTPS_MARKER_RE.test(template)) {
		throw new Error("termine live-build: public/.htaccess is missing HTTPS_REDIRECT_START/END markers.");
	}
	const base = template
		.replace(HTTPS_MARKER_RE, canonicalRedirect)
		.replace(/\n*# generated-csp-by-termine-live-build[\s\S]*$/, "")
		.trimEnd();
	const csp = buildTermineCsp(scriptHashes);
	return `${base}\n\n${GENERATED_CSP_MARKER}\n<IfModule mod_headers.c>\n\tHeader always set Content-Security-Policy "${csp}"\n</IfModule>\n`;
}

/** Render `sitemap.xml` with `xhtml:link` hreflang alternates and `lastmod`. */
export function buildSitemapXml(entries, lastmod, limits = {}) {
	const maxUrls = limits.maxUrls ?? SITEMAP_URL_LIMIT;
	const maxBytes = limits.maxBytes ?? SITEMAP_BYTE_LIMIT;
	if (!/^\d{4}-\d{2}-\d{2}$/.test(lastmod)) {
		throw new Error(`termine live-build: invalid lastmod "${lastmod}" (expected YYYY-MM-DD).`);
	}
	if (entries.length === 0) {
		throw new Error("termine live-build: refused to write an empty sitemap.xml.");
	}
	if (entries.length > maxUrls) {
		throw new Error(`termine live-build: sitemap URL count ${entries.length} exceeds limit ${maxUrls}.`);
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
		throw new Error(`termine live-build: sitemap size ${size} bytes exceeds limit ${maxBytes}.`);
	}
	return xml;
}

/** Render `robots.txt` keeping crawler rules and appending `Sitemap:` from `siteOrigin`. */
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

/** Determine the data date (`YYYY-MM-DD`) from `TERMINE_API_DIR/dates.json`'s `written_at`. */
export async function resolveTermineDataDate(apiDir = process.env.TERMINE_API_DIR?.trim()) {
	if (!apiDir) {
		throw new Error("termine live-build: TERMINE_API_DIR is not set; cannot determine sitemap lastmod.");
	}
	const datesFile = path.join(path.resolve(apiDir), "dates.json");
	if (!existsSync(datesFile)) {
		throw new Error(`termine live-build: missing ${datesFile} for sitemap lastmod.`);
	}
	const parsed = JSON.parse(await readFile(datesFile, "utf8"));
	const writtenAt = parsed?.written_at;
	const dateMatch = typeof writtenAt === "string" ? DATE_PREFIX_RE.exec(writtenAt) : null;
	if (!dateMatch) {
		throw new Error(`termine live-build: invalid written_at in ${datesFile}.`);
	}
	return dateMatch[1];
}

function relHtmlToUrl(relPath, siteOrigin) {
	if (relPath === "index.html") return `${siteOrigin}/`;
	if (relPath.endsWith("/index.html")) return `${siteOrigin}/${relPath.slice(0, -"index.html".length)}`;
	return `${siteOrigin}/${relPath}`;
}

/** Write `dist/.htaccess`, `dist/sitemap.xml`, `dist/robots.txt`, `dist/.portal-id`, and enforce foreign path boundary. */
export async function emitTermineDeployFiles({ outDir, site, apiDir }) {
	if (!URL.canParse(site)) {
		throw new Error(`termine live-build: invalid site URL "${site}".`);
	}
	const parsedSite = new URL(site);
	if (parsedSite.protocol !== "https:") {
		throw new Error(`termine live-build: portal site must use https://, got "${site}".`);
	}
	const siteOrigin = parsedSite.origin;
	const host = parsedSite.host;

	const allFiles = await assertNoForeignDistFiles(outDir);
	const htmlRelPaths = allFiles.filter((f) => f.endsWith(".html"));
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
			throw new Error(`termine live-build: indexable page "${ownUrl}" is missing DE/EN hreflang counterparts.`);
		}
		sitemapEntries.push({ loc: ownUrl, alternates: info.alternates });
	}

	const lastmod = await resolveTermineDataDate(apiDir);
	const sitemapXml = buildSitemapXml(sitemapEntries, lastmod);
	await writeFile(path.join(outDir, "sitemap.xml"), sitemapXml, "utf8");

	const robotsPath = path.join(outDir, "robots.txt");
	const existingRobots = existsSync(robotsPath) ? await readFile(robotsPath, "utf8") : "";
	await writeFile(robotsPath, buildRobotsTxt(existingRobots, siteOrigin), "utf8");

	const htaccessPath = path.join(outDir, ".htaccess");
	if (!existsSync(htaccessPath)) {
		throw new Error(`termine live-build: missing ${htaccessPath} copied from public/.htaccess.`);
	}
	const htaccessTemplate = await readFile(htaccessPath, "utf8");
	const scriptHashes = [...hashSet].sort(byCodePoint);
	const renderedHtaccess = renderTermineHtaccess({ template: htaccessTemplate, host, scriptHashes });
	await writeFile(htaccessPath, renderedHtaccess, "utf8");
	await writeFile(path.join(outDir, ".portal-id"), "termine\n", "utf8");

	await assertNoForeignDistFiles(outDir);

	return {
		host,
		siteOrigin,
		lastmod,
		sitemapCount: sitemapEntries.length,
		scriptHashes,
	};
}

/** Astro integration writing `.htaccess`, `sitemap.xml`, `robots.txt`, and `.portal-id` after build. */
export default function termineLiveBuild() {
	let configuredSite = "";
	return {
		name: "termine-live-build",
		hooks: {
			"astro:config:done": ({ config }) => {
				configuredSite = config.site ?? "";
			},
			"astro:build:done": async ({ dir, logger }) => {
				const outDir = fileURLToPath(dir);
				const summary = await emitTermineDeployFiles({ outDir, site: configuredSite });
				logger.info(
					`wrote .htaccess (${summary.scriptHashes.length} script hash(es)), sitemap.xml (${summary.sitemapCount} URLs, lastmod ${summary.lastmod}), robots.txt and .portal-id for ${summary.host}`,
				);
			},
		},
	};
}
