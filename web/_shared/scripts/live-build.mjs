// Shared post-build helpers for static Astro portals:
//   - stripSvelteSsrComments: strips Svelte 5 SSR hydration markers from static HTML
//   - inline script SHA-256 hashing and CSP header assembly
//   - HTML <head> inspection (canonical, robots, meta refresh, hreflang alternates)
//   - sitemap.xml and robots.txt rendering with Sitemaps protocol limits
//   - canonical HTTPS host redirect block generation

import { createHash } from "node:crypto";
import { readdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const MAX_SITEMAP_URLS = 50_000;
export const MAX_SITEMAP_BYTES = 50 * 1024 * 1024;
export const RELEASE_LABEL_RE = /^[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+$/;

const EXECUTABLE_SCRIPT_TYPES = new Set(["", "module", "text/javascript", "application/javascript"]);
const SVELTE_SSR_COMMENT_RE = /<!--(?:\[-?\d*|\])?-->/g;

/** Deterministic Unicode code-point string comparator. */
export function codePointOrder(a, b) {
	return a < b ? -1 : a > b ? 1 : 0;
}

/** Escape regex metacharacters for Apache RewriteCond/If patterns. */
export function escapeRegex(value) {
	return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Escape XML special characters for sitemap output. */
export function escapeXml(value) {
	return value
		.replaceAll("&", "&amp;")
		.replaceAll("<", "&lt;")
		.replaceAll(">", "&gt;")
		.replaceAll('"', "&quot;")
		.replaceAll("'", "&apos;");
}

/** Parse HTML tag attributes into a lowercased key-value map. */
export function parseAttributes(attrSource) {
	const attrs = Object.create(null);
	for (const m of attrSource.matchAll(
		/([a-zA-Z_:][-a-zA-Z0-9_:.]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g,
	)) {
		attrs[m[1].toLowerCase()] = m[2] ?? m[3] ?? m[4] ?? "";
	}
	return attrs;
}

/** Recursively list every file under `dir` as POSIX paths relative to `dir`, sorted by code point. */
export async function walkFiles(dir, prefix = "") {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await walkFiles(full, rel)));
		} else if (entry.isFile()) {
			files.push(rel);
		}
	}
	return files.sort(codePointOrder);
}

/** Map a POSIX relative HTML file path inside `dist/` to its canonical absolute URL. */
export function relHtmlToUrl(relPath, siteOrigin) {
	if (relPath === "index.html") return `${siteOrigin}/`;
	if (relPath.endsWith("/index.html")) return `${siteOrigin}/${relPath.slice(0, -"index.html".length)}`;
	return `${siteOrigin}/${relPath}`;
}

/** Validate an HTTPS portal `site` URL and return `{ siteOrigin, host }`. */
export function validateHttpsSite(site, label = "live-build") {
	let parsedSite;
	try {
		parsedSite = new URL(site);
	} catch {
		throw new Error(`${label}: invalid site URL "${site}".`);
	}
	if (parsedSite.protocol !== "https:") {
		throw new Error(`${label}: site must use https://, got "${site}".`);
	}
	return { siteOrigin: parsedSite.origin, host: parsedSite.host };
}

/**
 * Extract sorted CSP `'sha256-...'` tokens for executable inline `<script>`
 * elements in one HTML document. External and non-executable scripts are ignored.
 */
export function extractInlineScriptHashes(html) {
	const hashes = new Set();
	for (const [, rawAttrs, body] of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)) {
		const attrs = parseAttributes(rawAttrs);
		const type = (attrs.type ?? "").trim().toLowerCase();
		if ("src" in attrs || !EXECUTABLE_SCRIPT_TYPES.has(type) || !body) continue;
		const normalized = body.replaceAll("\r\n", "\n");
		hashes.add(`'sha256-${createHash("sha256").update(normalized).digest("base64")}'`);
	}
	return [...hashes].sort(codePointOrder);
}

/**
 * Compute sorted CSP `'sha256-...'` tokens across an iterable of HTML strings.
 */
export function collectInlineScriptHashes(htmlSources) {
	const hashes = new Set();
	for (const source of htmlSources) {
		for (const token of extractInlineScriptHashes(source)) {
			hashes.add(token);
		}
	}
	return [...hashes].sort(codePointOrder);
}

/**
 * Inspect one built HTML page's `<head>` for indexing directives, canonical URL,
 * and `hreflang` alternate links.
 */
export function parseHtmlHeadInfo(html, ownUrl) {
	const head = html.match(/<head\b[^>]*>([\s\S]*?)<\/head>/i)?.[1] ?? "";
	let noindex = false;
	let metaRefresh = false;

	for (const m of head.matchAll(/<meta\b([^>]*)>/gi)) {
		const attrs = parseAttributes(m[1]);
		const name = (attrs.name ?? "").toLowerCase();
		const httpEquiv = (attrs["http-equiv"] ?? "").toLowerCase();
		const content = (attrs.content ?? "").toLowerCase();
		if (name === "robots" && /\bnoindex\b/.test(content)) {
			noindex = true;
		}
		if (httpEquiv === "refresh") {
			metaRefresh = true;
		}
	}

	let canonical = null;
	const alternatesMap = new Map();
	for (const m of head.matchAll(/<link\b([^>]*)>/gi)) {
		const attrs = parseAttributes(m[1]);
		const relTokens = (attrs.rel ?? "").toLowerCase().split(/\s+/).filter(Boolean);
		const href = attrs.href ?? "";
		if (relTokens.includes("canonical") && href) {
			canonical = href;
		}
		if (relTokens.includes("alternate") && attrs.hreflang && href) {
			alternatesMap.set(attrs.hreflang, href);
		}
	}

	const alternates = [...alternatesMap.entries()]
		.sort(([a], [b]) => {
			if (a === "x-default") return 1;
			if (b === "x-default") return -1;
			return codePointOrder(a, b);
		})
		.map(([hreflang, href]) => ({ hreflang, href }));

	const indexable = !noindex && !metaRefresh && canonical === ownUrl;
	return { indexable, noindex, metaRefresh, canonical, alternates };
}

/**
 * Stream every `.html` file under `outDir` one at a time, collecting sorted inline
 * script hashes and sorted indexable sitemap entries without retaining all HTML in memory.
 */
export async function collectHtmlBuildInfo(
	outDir,
	siteOrigin,
	{ requireBilingualHreflang = false, label = "live-build", onPage } = {},
) {
	const allFiles = await walkFiles(outDir);
	const htmlFiles = allFiles.filter((rel) => rel.endsWith(".html"));
	const scriptHashSet = new Set();
	const sitemapEntries = [];

	for (const rel of htmlFiles) {
		const html = await readFile(path.join(outDir, rel), "utf8");
		if (typeof onPage === "function") {
			onPage(rel, html);
		}
		for (const token of extractInlineScriptHashes(html)) {
			scriptHashSet.add(token);
		}
		const ownUrl = relHtmlToUrl(rel, siteOrigin);
		const info = parseHtmlHeadInfo(html, ownUrl);
		if (!info.indexable) continue;
		if (requireBilingualHreflang) {
			const langs = new Set(info.alternates.map((a) => a.hreflang));
			if (!langs.has("de") || !langs.has("en")) {
				throw new Error(`${label}: indexable page "${ownUrl}" is missing DE/EN hreflang counterparts.`);
			}
		}
		sitemapEntries.push({ loc: ownUrl, alternates: info.alternates });
	}

	return {
		allFiles,
		htmlFiles,
		scriptHashes: [...scriptHashSet].sort(codePointOrder),
		sitemapEntries: sitemapEntries.sort((a, b) => codePointOrder(a.loc, b.loc)),
	};
}

/**
 * Build a Content-Security-Policy header value parameterized by each portal's
 * required `img-src`, optional `connect-src`, and `form-action` directives.
 */
export function buildCspHeader(scriptHashes, { imgSrc = "'self'", connectSrc = null, formAction = "'none'" } = {}) {
	const sortedHashes = [...new Set(scriptHashes)].sort(codePointOrder);
	const scriptDirective = sortedHashes.length > 0 ? `script-src 'self' ${sortedHashes.join(" ")}` : "script-src 'self'";
	const directives = [
		"default-src 'self'",
		scriptDirective,
		"style-src 'self' 'unsafe-inline'",
		`img-src ${imgSrc}`,
		"font-src 'self'",
	];
	if (connectSrc !== null) {
		directives.push(`connect-src ${connectSrc}`);
	}
	directives.push("object-src 'none'", "base-uri 'self'", `form-action ${formAction}`, "frame-ancestors 'none'");
	return directives.join("; ");
}

/**
 * Build the canonical HTTPS host redirect Apache `RewriteCond`/`RewriteRule` block.
 */
export function buildCanonicalHttpsRedirect(host, { indented = false, markers = false } = {}) {
	const escaped = escapeRegex(host);
	const pad = indented ? "\t" : "";
	const core = [
		`${pad}RewriteCond %{SERVER_PORT} !=443 [OR]`,
		`${pad}RewriteCond %{HTTP_HOST} !^${escaped}$ [NC]`,
		`${pad}RewriteRule ^(.*)$ https://${host}/$1 [R=301,L]`,
	];
	if (!markers) return core.join("\n");
	return ["# HTTPS_REDIRECT_START", ...core, `${pad}# HTTPS_REDIRECT_END`].join("\n");
}

/**
 * Render `sitemap.xml` with `xhtml:link` hreflang alternates and `lastmod`.
 * Fails loudly when `lastmod` is invalid, the sitemap is empty (unless `allowEmpty`
 * is explicitly set), or URL count / UTF-8 byte size exceeds Sitemaps limits.
 */
export function renderSitemapXml(entries, lastmod, limits = {}) {
	const maxUrls = limits.maxUrls ?? MAX_SITEMAP_URLS;
	const maxBytes = limits.maxBytes ?? MAX_SITEMAP_BYTES;
	const allowEmpty = limits.allowEmpty ?? false;

	if (!/^\d{4}-\d{2}-\d{2}$/.test(lastmod)) {
		throw new Error(`Invalid sitemap lastmod date "${lastmod}": expected YYYY-MM-DD.`);
	}
	if (!allowEmpty && entries.length === 0) {
		throw new Error("Refused to write an empty sitemap.xml.");
	}
	if (entries.length > maxUrls) {
		throw new Error(
			`Sitemap maximum URL count exceeds limit (${entries.length} > ${maxUrls}); split into a sitemap index.`,
		);
	}

	const sorted = [...entries].sort((a, b) => codePointOrder(a.loc, b.loc));
	const lines = [
		'<?xml version="1.0" encoding="UTF-8"?>',
		'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">',
	];
	for (const entry of sorted) {
		lines.push("  <url>");
		lines.push(`    <loc>${escapeXml(entry.loc)}</loc>`);
		lines.push(`    <lastmod>${escapeXml(lastmod)}</lastmod>`);
		for (const alt of entry.alternates) {
			lines.push(
				`    <xhtml:link rel="alternate" hreflang="${escapeXml(alt.hreflang)}" href="${escapeXml(alt.href)}" />`,
			);
		}
		lines.push("  </url>");
	}
	lines.push("</urlset>", "");
	const xml = lines.join("\n");

	const byteLength = Buffer.byteLength(xml, "utf8");
	if (byteLength > maxBytes) {
		throw new Error(`Sitemap maximum size exceeds limit (${byteLength} bytes > ${maxBytes} bytes).`);
	}
	return xml;
}

/**
 * Render `robots.txt` preserving existing directives and setting `Sitemap:` from `siteOrigin`.
 */
export function renderRobotsTxt(existingContent, siteOrigin) {
	const keptLines = existingContent
		.split(/\r?\n/)
		.map((line) => line.trimEnd())
		.filter((line) => line.length > 0 && !/^sitemap\s*:/i.test(line));
	if (keptLines.length === 0) {
		keptLines.push("User-agent: *", "Allow: /");
	}
	keptLines.push(`Sitemap: ${siteOrigin}/sitemap.xml`);
	return `${keptLines.join("\n")}\n`;
}

/**
 * Astro integration stripping Svelte 5 SSR hydration anchor comments
 * (`<!--[-->`, `<!--]-->`, `<!--[-1-->`, `<!--[0-->`, `<!---->`) from statically
 * built HTML pages. Use only in portals where Svelte components do not hydrate
 * on the client.
 * @returns {import("astro").AstroIntegration}
 */
export function stripSvelteSsrComments() {
	async function walkHtml(dir) {
		const entries = await readdir(dir, { withFileTypes: true });
		for (const entry of entries) {
			const full = path.join(dir, entry.name);
			if (entry.isDirectory()) {
				await walkHtml(full);
			} else if (entry.isFile() && entry.name.endsWith(".html")) {
				const raw = await readFile(full, "utf8");
				const cleaned = raw.replace(SVELTE_SSR_COMMENT_RE, "");
				if (cleaned !== raw) {
					await writeFile(full, cleaned, "utf8");
				}
			}
		}
	}
	return {
		name: "strip-svelte-ssr-comments",
		hooks: {
			"astro:build:done": async ({ dir }) => {
				await walkHtml(fileURLToPath(dir));
			},
		},
	};
}
