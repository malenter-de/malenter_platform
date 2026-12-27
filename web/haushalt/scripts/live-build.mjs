// Astro build integration that writes the portal's live-deployment files into
// the output directory after HTML post-processing (stripSvelteSsrComments):
//   - .htaccess     Apache redirect, charset, security headers (with CSP
//                   sha256 hashes of final inline scripts), cache, CORS, and
//                   compression rules appended below public/.htaccess
//   - sitemap.xml   indexable, self-canonical pages with hreflang alternates
//                   and release date lastmod (fails above 50,000 URLs or 50 MB)
//   - robots.txt    preserves crawler directives and adds Sitemap from `site`

import { createHash } from "node:crypto";
import { existsSync } from "node:fs";
import { readdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

export const HTACCESS_MARKER = "# ── generated at build by scripts/live-build.mjs ──";
export const MAX_SITEMAP_URLS = 50_000;
export const MAX_SITEMAP_BYTES = 50 * 1024 * 1024;
export const LATEST_CACHE_CONTROL = "public, max-age=300";

const RELEASE_LABEL_RE = /^[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+$/;
const LATEST_REWRITE_LINE_RE =
	/^RewriteRule\s+\^(daten\/(?:(?:bevoelkerung|finanzstatistik)\/)?aktuell\/)\(\.\+\)\$\s+(\/daten\/(?:(?:bevoelkerung|finanzstatistik)\/)?[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+\/)\$1\s+\[(?:E=([A-Za-z0-9_]+):([^,\]]+),)?L\]$/;
const ERROR_DOCUMENT_LINE_RE = /^ErrorDocument\s+(\d{3})\s+(\/\S+)$/i;

const EXECUTABLE_SCRIPT_TYPES = new Set(["", "module", "text/javascript", "application/javascript"]);
const ROOT_MACHINE_FILE_RE = /^(?:llms\.txt|haushalt-[a-z0-9-]+\.txt|[^/]+\.(?:json|ya?ml))$/i;
const EN_MACHINE_FILE_RE = /^budget-[a-z0-9-]+\.txt$/i;
const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}/;
const NOTICE_COMPARE_RE = /\b(?:statt(?:\s+ursprünglich)?|instead of(?:\s+originally)?)\b/gi;
const NOTICE_TRAILING_AMT_RE =
	/([+−-]?€?\s*\d[\d.,]*(?:\s*(?:Mrd\.|Mio\.|Tsd\.|billion|million|thousand|B|M|k))?(?:\s*€)?)\s*$/;
const NOTICE_LEADING_AMT_RE =
	/^\s*([+−-]?€?\s*\d[\d.,]*(?:\s*(?:Mrd\.|Mio\.|Tsd\.|billion|million|thousand|B|M|k))?(?:\s*€)?)/;

/**
 * Strip HTML tags and decode entities inside a notice block for equal-string inspection.
 * @param {string} raw
 * @returns {string}
 */
function normalizeNoticeHtmlText(raw) {
	return raw
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&nbsp;", " ")
		.replaceAll("\u00a0", " ")
		.replaceAll("&#8722;", "\u2212")
		.replaceAll("&minus;", "\u2212")
		.replaceAll("&amp;", "&")
		.replaceAll("&quot;", '"')
		.replaceAll("&#39;", "'")
		.replace(/\s+/g, " ")
		.trim();
}

/**
 * Extract the balanced `<div ...>...</div>` starting at `startIndex`.
 * @param {string} html
 * @param {number} startIndex
 * @returns {string | null}
 */
function extractBalancedDivHtml(html, startIndex) {
	const tagRe = /<\/?div\b[^>]*>/gi;
	tagRe.lastIndex = startIndex;
	let depth = 0;
	let match = tagRe.exec(html);
	while (match) {
		if (match[0].startsWith("</")) {
			depth -= 1;
			if (depth === 0) return html.slice(startIndex, match.index + match[0].length);
		} else {
			depth += 1;
		}
		match = tagRe.exec(html);
	}
	return null;
}

/**
 * Find any equal before/after strings around "statt" / "instead of" inside plain text.
 * @param {string} text
 * @returns {Array<{ left: string; right: string; snippet: string }>}
 */
export function findEqualSupplementNoticePairsInText(text) {
	const clean = text.replaceAll("\u00a0", " ").replace(/\s+/g, " ").trim();
	/** @type {Array<{ left: string; right: string; snippet: string }>} */
	const violations = [];
	NOTICE_COMPARE_RE.lastIndex = 0;
	for (const match of clean.matchAll(NOTICE_COMPARE_RE)) {
		const idx = match.index ?? 0;
		const before = clean.slice(0, idx).trimEnd();
		const after = clean.slice(idx + match[0].length).trimStart();
		const leftAmt = before.match(NOTICE_TRAILING_AMT_RE)?.[1];
		const rightAmt = after.match(NOTICE_LEADING_AMT_RE)?.[1];
		if (leftAmt && rightAmt) {
			const normLeft = leftAmt.replace(/\s+/g, " ").trim();
			const normRight = rightAmt.replace(/\s+/g, " ").trim();
			if (normLeft === normRight) {
				violations.push({ left: normLeft, right: normRight, snippet: `${normLeft} ${match[0]} ${normRight}` });
			}
			continue;
		}
		const leftClause =
			before
				.split(/[:;,.]/)
				.pop()
				?.trim() ?? "";
		const rightClause = after.split(/[;(,.]/)[0]?.trim() ?? "";
		if (leftClause && rightClause && leftClause === rightClause) {
			violations.push({ left: leftClause, right: rightClause, snippet: `${leftClause} ${match[0]} ${rightClause}` });
		}
	}
	return violations;
}

/**
 * The supplement notices of one built page that print two equal strings around
 * "statt" / "instead of".
 * @param {string} rel
 * @param {string} html
 * @returns {string[]}
 */
function findEqualSupplementNoticesInPage(rel, html) {
	if (!html.includes("data-supplement-notice")) return [];
	/** @type {string[]} */
	const errors = [];
	const openRe = /<div\b[^>]*\bdata-supplement-notice\b[^>]*>/gi;
	for (const m of html.matchAll(openRe)) {
		const block = extractBalancedDivHtml(html, m.index ?? 0);
		if (!block) continue;
		const plain = normalizeNoticeHtmlText(block);
		for (const v of findEqualSupplementNoticePairsInText(plain)) {
			errors.push(`${rel}: "${v.snippet}" in "${plain}"`);
		}
	}
	return errors;
}

/** @param {readonly string[]} errors */
function throwOnEqualSupplementNotices(errors) {
	if (errors.length > 0) {
		throw new Error(`live-build: supplement notice(s) printed equal before/after strings:\n- ${errors.join("\n- ")}`);
	}
}

/**
 * Build-time check over built HTML files: fails if any `[data-supplement-notice]`
 * prints two equal strings around "statt" / "instead of".
 * @param {ReadonlyArray<{ rel: string; html: string }>} pages
 */
export function assertNoEqualSupplementNoticesInHtml(pages) {
	throwOnEqualSupplementNotices(pages.flatMap(({ rel, html }) => findEqualSupplementNoticesInPage(rel, html)));
}

/** @param {string} a @param {string} b */
function codePointOrder(a, b) {
	return a < b ? -1 : a > b ? 1 : 0;
}

/** @param {string} value */
function escapeRegex(value) {
	return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** @param {string} value */
function escapeXml(value) {
	return value
		.replaceAll("&", "&amp;")
		.replaceAll("<", "&lt;")
		.replaceAll(">", "&gt;")
		.replaceAll('"', "&quot;")
		.replaceAll("'", "&apos;");
}

/**
 * Parse HTML tag attributes into a lowercased key-value map.
 * @param {string} attrSource
 * @returns {Record<string, string>}
 */
function parseAttributes(attrSource) {
	/** @type {Record<string, string>} */
	const attrs = {};
	for (const m of attrSource.matchAll(
		/([a-zA-Z_:][-a-zA-Z0-9_:.]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g,
	)) {
		const key = m[1].toLowerCase();
		attrs[key] = m[2] ?? m[3] ?? m[4] ?? "";
	}
	return attrs;
}

/**
 * Recursively list every file under `dir` as POSIX paths relative to `dir`.
 * @param {string} dir
 * @param {string} [prefix]
 * @returns {Promise<string[]>}
 */
async function walkFiles(dir, prefix = "") {
	const entries = await readdir(dir, { withFileTypes: true });
	/** @type {string[]} */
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

/**
 * Compute sorted CSP `'sha256-...'` tokens for every executable inline `<script>`
 * found across the given HTML strings. Non-executable blocks (e.g. JSON-LD) and
 * external scripts (`src=...`) are ignored.
 * @param {Iterable<string>} htmlSources
 * @returns {string[]}
 */
export function collectInlineScriptHashes(htmlSources) {
	/** @type {Set<string>} */
	const hashes = new Set();
	for (const source of htmlSources) {
		for (const [, rawAttrs, body] of source.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)) {
			const attrs = parseAttributes(rawAttrs);
			const type = (attrs.type ?? "").toLowerCase();
			if ("src" in attrs || !EXECUTABLE_SCRIPT_TYPES.has(type) || !body) continue;
			const normalized = body.replaceAll("\r\n", "\n");
			hashes.add(`'sha256-${createHash("sha256").update(normalized).digest("base64")}'`);
		}
	}
	return [...hashes].sort(codePointOrder);
}

/**
 * Discover machine-readable files built in `outDir` (root JSON, YAML, llms.txt,
 * German `haushalt-*.txt` briefs, and English `en/budget-*.txt` briefs).
 * @param {string} outDir
 * @returns {Promise<string[]>}
 */
export async function discoverRootMachineFiles(outDir) {
	const entries = await readdir(outDir, { withFileTypes: true });
	const files = entries
		.filter((entry) => entry.isFile() && ROOT_MACHINE_FILE_RE.test(entry.name))
		.map((entry) => entry.name);
	const enDir = path.join(outDir, "en");
	if (existsSync(enDir)) {
		const enEntries = await readdir(enDir, { withFileTypes: true });
		for (const entry of enEntries) {
			if (entry.isFile() && EN_MACHINE_FILE_RE.test(entry.name)) {
				files.push(`en/${entry.name}`);
			}
		}
	}
	return files.sort(codePointOrder);
}

/**
 * Parse `/daten/.../aktuell/` internal rewrite rules from a built `.htaccess` file.
 * @param {string} htaccess
 * @returns {Array<{ prefix: string; targetPrefix: string; envName?: string; envValue?: string }>}
 */
export function parseLatestRewritesFromHtaccess(htaccess) {
	/** @type {Array<{ prefix: string; targetPrefix: string; envName?: string; envValue?: string }>} */
	const rules = [];
	for (const rawLine of htaccess.split(/\r?\n/)) {
		const line = rawLine.trim();
		const m = line.match(LATEST_REWRITE_LINE_RE);
		if (m) {
			rules.push({
				prefix: `/${m[1]}`,
				targetPrefix: m[2],
				...(m[3] ? { envName: m[3], envValue: m[4] } : {}),
			});
		}
	}
	return rules;
}

/**
 * Normalize a decoded URL pathname the way Apache merges consecutive slashes
 * before matching per-directory `RewriteRule` patterns.
 * @param {string} pathname
 * @returns {string}
 */
function collapseApacheSlashes(pathname) {
	return pathname.replace(/\/{2,}/g, "/");
}

/**
 * Resolve a request pathname against parsed `/daten/.../aktuell/` internal rewrite rules.
 * Returns the rewritten target pathname (without redirect) or `null` when no rule matches.
 * @param {string} pathname
 * @param {ReadonlyArray<{ prefix: string; targetPrefix: string }>} rules
 * @returns {string | null}
 */
export function resolveLatestRewrite(pathname, rules) {
	const normalized = collapseApacheSlashes(pathname);
	for (const rule of rules) {
		if (normalized.startsWith(rule.prefix) && normalized.length > rule.prefix.length) {
			return `${rule.targetPrefix}${normalized.slice(rule.prefix.length)}`;
		}
	}
	return null;
}

/**
 * Evaluate a single Apache `<If "...">` expression composed of `&&`-joined
 * `%{REQUEST_URI}` / `%{THE_REQUEST}` regex clauses (`=~` or `!~`, `m#...#`)
 * and `reqenv('NAME') == 'VAL'` / `!=` clauses.
 * Throws on unsupported syntax so broken rules never silently match or pass.
 * @param {string} expr
 * @param {{ requestUri: string; theRequest: string; env?: Record<string, string> }} vars
 * @returns {boolean}
 */
export function evaluateApacheIfExpression(expr, { requestUri, theRequest, env = {} }) {
	const parts = expr.split(/\s*&&\s*/);
	return parts.every((part) => {
		const trimmed = part.trim();
		const regexMatch = trimmed.match(/^%\{(REQUEST_URI|THE_REQUEST)\}\s*(=~|!~)\s*m#(.+)#$/);
		if (regexMatch) {
			const [, varName, op, pattern] = regexMatch;
			const value = varName === "REQUEST_URI" ? requestUri : theRequest;
			const matched = new RegExp(pattern).test(value);
			return op === "=~" ? matched : !matched;
		}
		const envMatch = trimmed.match(/^reqenv\('([A-Za-z0-9_]+)'\)\s*(==|!=)\s*'([^']*)'$/);
		if (envMatch) {
			const [, envKey, op, expected] = envMatch;
			const actual = env[envKey] ?? "";
			return op === "==" ? actual === expected : actual !== expected;
		}
		throw new Error(`live-build: unsupported Apache <If> clause: ${part}`);
	});
}

/**
 * Parse local `ErrorDocument <status> /path` directives from `.htaccess`.
 * @param {string} htaccess
 * @returns {Map<number, string>}
 */
function parseErrorDocuments(htaccess) {
	/** @type {Map<number, string>} */
	const map = new Map();
	for (const rawLine of htaccess.split(/\r?\n/)) {
		const m = rawLine.trim().match(ERROR_DOCUMENT_LINE_RE);
		if (m) map.set(Number(m[1]), m[2]);
	}
	return map;
}

/**
 * Derive Apache `REDIRECT_<var>` environment variables produced by matching
 * `[E=name:val,L]` per-directory internal rewrites on `requestTarget`.
 * @param {string} htaccess
 * @param {string} requestTarget
 * @returns {Record<string, string>}
 */
function deriveRewriteEnv(htaccess, requestTarget) {
	/** @type {Record<string, string>} */
	const env = {};
	const rawPath = requestTarget.split("?")[0] || "/";
	let decoded = rawPath;
	try {
		decoded = decodeURIComponent(rawPath);
	} catch {
		return env;
	}
	const normalized = collapseApacheSlashes(decoded);
	for (const rule of parseLatestRewritesFromHtaccess(htaccess)) {
		if (normalized.startsWith(rule.prefix) && normalized.length > rule.prefix.length) {
			if (rule.envName) {
				// Per-directory internal redirect in Apache prefixes rewrite E= variables with REDIRECT_.
				env[`REDIRECT_${rule.envName}`] = rule.envValue ?? "";
			}
			break;
		}
	}
	return env;
}

/**
 * Evaluate `<IfModule mod_headers.c>` blocks in a generated `.htaccess` file
 * following Apache's section-merging rules and return the resulting lowercased
 * HTTP response headers for a given request.
 *
 * Models Apache's per-directory rewrite and `mod_headers` behaviour:
 * - `%{REQUEST_URI}` is the post-rewrite internal URI (`requestUri`).
 * - `%{THE_REQUEST}` is the original HTTP request line (`"${method} ${requestTarget} HTTP/1.1"`).
 * - `reqenv('REDIRECT_<var>')` reads variables set by `[E=<var>:<val>,L]` internal rewrites.
 * - Apache merges top-level directives, then `<FilesMatch>` blocks (file order), then `<If>` blocks (file order).
 * - `Header set` (onsuccess) applies on 2xx responses and on local `ErrorDocument` internal subrequests
 *   (e.g. `ErrorDocument 404 /404.html`); `Header always set` applies on all statuses.
 * - Later matching rules overwrite earlier ones for the same header name.
 *
 * @param {string} htaccess
 * @param {{ method?: string; requestTarget: string; requestUri: string; status?: number; env?: Record<string, string> }} req
 * @returns {Record<string, string>}
 */
export function evaluateHtaccessHeaders(htaccess, { method = "GET", requestTarget, requestUri, status = 200, env }) {
	/** @type {Record<string, string>} */
	const headers = {};
	const theRequest = `${method} ${requestTarget} HTTP/1.1`;
	const filename = requestUri.endsWith("/") ? "index.html" : path.posix.basename(requestUri);
	const errorDocs = parseErrorDocuments(htaccess);
	const isLocalErrorDoc = status >= 400 && errorDocs.get(status) === requestUri;
	const runOnSuccess = (status >= 200 && status < 300) || isLocalErrorDoc;
	const effectiveEnv = env ?? deriveRewriteEnv(htaccess, requestTarget);

	/** @type {Array<{ always: boolean; name: string; value: string }>} */
	const topLevelHeaders = [];
	/** @type {Array<{ active: boolean; headers: Array<{ always: boolean; name: string; value: string }> }>} */
	const filesMatchBlocks = [];
	/** @type {Array<{ active: boolean; headers: Array<{ always: boolean; name: string; value: string }> }>} */
	const ifBlocks = [];

	for (const blockMatch of htaccess.matchAll(/<IfModule\s+mod_headers\.c>([\s\S]*?)<\/IfModule>/gi)) {
		const body = blockMatch[1];
		/** @type {{ kind: "filesMatch" | "if"; active: boolean; headers: Array<{ always: boolean; name: string; value: string }> } | null} */
		let currentBlock = null;
		for (const rawLine of body.split(/\r?\n/)) {
			const line = rawLine.trim();
			if (!line || line.startsWith("#")) continue;

			const fmOpen = line.match(/^<FilesMatch\s+"([^"]+)">$/i);
			if (fmOpen) {
				if (currentBlock !== null) {
					throw new Error(`live-build: nested <FilesMatch> is not supported: ${line}`);
				}
				currentBlock = { kind: "filesMatch", active: new RegExp(fmOpen[1]).test(filename), headers: [] };
				continue;
			}
			if (/^<\/FilesMatch>$/i.test(line)) {
				if (currentBlock?.kind === "filesMatch") filesMatchBlocks.push(currentBlock);
				currentBlock = null;
				continue;
			}

			const ifOpen = line.match(/^<If\s+"([^"]+)">$/i);
			if (ifOpen) {
				if (currentBlock !== null) {
					throw new Error(`live-build: nested <If> is not supported: ${line}`);
				}
				currentBlock = {
					kind: "if",
					active: evaluateApacheIfExpression(ifOpen[1], { requestUri, theRequest, env: effectiveEnv }),
					headers: [],
				};
				continue;
			}
			if (/^<\/If>$/i.test(line)) {
				if (currentBlock?.kind === "if") ifBlocks.push(currentBlock);
				currentBlock = null;
				continue;
			}

			const headerMatch = line.match(/^Header\s+(?:(always)\s+)?set\s+([A-Za-z0-9-]+)\s+"([^"]*)"$/i);
			if (headerMatch) {
				const entry = { always: Boolean(headerMatch[1]), name: headerMatch[2].toLowerCase(), value: headerMatch[3] };
				if (currentBlock) {
					currentBlock.headers.push(entry);
				} else {
					topLevelHeaders.push(entry);
				}
			}
		}
	}

	const applyHeaders = (list) => {
		for (const { always, name, value } of list) {
			if (!always && !runOnSuccess) continue;
			headers[name] = value;
		}
	};

	applyHeaders(topLevelHeaders);
	for (const blk of filesMatchBlocks) {
		if (blk.active) applyHeaders(blk.headers);
	}
	for (const blk of ifBlocks) {
		if (blk.active) applyHeaders(blk.headers);
	}

	return headers;
}

/**
 * Validate a release label before interpolating it into Apache rewrite rules.
 * @param {string} label
 * @param {string} dataset
 * @returns {string}
 */
function assertReleaseLabel(label, dataset) {
	if (!RELEASE_LABEL_RE.test(label)) {
		throw new Error(`live-build: invalid ${dataset} release label "${label}".`);
	}
	return label;
}

/**
 * Render the build-generated Apache `.htaccess` section (every block wrapped in `<IfModule>`).
 * @param {{
 *   host: string;
 *   scriptHashes: string[];
 *   rootMachineFiles: string[];
 *   releaseLabels?: { budget: string; population?: string | null; financeStats?: string | null };
 * }} options
 * @returns {string}
 */
export function buildHtaccessRules({ host, scriptHashes, rootMachineFiles, releaseLabels }) {
	const escapedHost = escapeRegex(host);
	const sortedHashes = [...new Set(scriptHashes)].sort(codePointOrder);
	const policy = [
		"default-src 'self'",
		["script-src 'self'", ...sortedHashes].join(" "),
		// Inline style attributes (tooltips, SVG sizing) and small Astro styles
		"style-src 'self' 'unsafe-inline'",
		"img-src 'self' data:",
		"font-src 'self'",
		"object-src 'none'",
		"base-uri 'self'",
		"form-action 'self'",
		"frame-ancestors 'none'",
	].join("; ");

	const latestRewriteLines = [];
	if (releaseLabels?.budget) {
		const budgetLabel = assertReleaseLabel(releaseLabels.budget, "budget");
		latestRewriteLines.push(`RewriteRule ^daten/aktuell/(.+)$ /daten/${budgetLabel}/$1 [E=latest:1,L]`);
	}
	if (releaseLabels?.population) {
		const popLabel = assertReleaseLabel(releaseLabels.population, "population");
		latestRewriteLines.push(
			`RewriteRule ^daten/bevoelkerung/aktuell/(.+)$ /daten/bevoelkerung/${popLabel}/$1 [E=latest:1,L]`,
		);
	}
	if (releaseLabels?.financeStats) {
		const fsLabel = assertReleaseLabel(releaseLabels.financeStats, "financeStats");
		latestRewriteLines.push(
			`RewriteRule ^daten/finanzstatistik/aktuell/(.+)$ /daten/finanzstatistik/${fsLabel}/$1 [E=latest:1,L]`,
		);
	}
	const latestRewriteBlock =
		latestRewriteLines.length > 0
			? `\n# Fixed addresses for the newest release (internal rewrite, status 200, no redirect)\n${latestRewriteLines.join("\n")}`
			: "";

	const rootCorsBlock =
		rootMachineFiles.length > 0
			? `# Machine-readable files (OpenAPI specs, glossary/topics JSON, llms.txt, compact briefs)
<If "%{REQUEST_URI} =~ m#^/(?:${rootMachineFiles.map(escapeRegex).join("|")})$#">
Header set Access-Control-Allow-Origin "*"
</If>
`
			: "";

	return `${HTACCESS_MARKER}

# Always https, always the one host name this build was made for
<IfModule mod_rewrite.c>
RewriteEngine On
RewriteCond %{SERVER_PORT} !=443 [OR]
RewriteCond %{HTTP_HOST} !^${escapedHost}$ [NC]
RewriteRule ^(.*)$ https://${host}/$1 [R=301,L]${latestRewriteBlock}
</IfModule>

# Text and data files are announced as UTF-8
<IfModule mod_mime.c>
AddDefaultCharset utf-8
AddCharset utf-8 .csv .json .txt .yaml
</IfModule>

<IfModule mod_headers.c>
# Pages, sitemap, robots.txt and llms.txt are revalidated on every visit
<FilesMatch "\\.(html|xml|txt)$">
Header set Cache-Control "no-cache"
</FilesMatch>
# Root machine-readable JSON/YAML files change with each release
<If "%{REQUEST_URI} =~ m#^/[^/]+\\.(?:json|ya?ml)$#">
Header set Cache-Control "no-cache"
</If>
# Hashed assets under /_astro/ never change under their name
<If "%{REQUEST_URI} =~ m#^/_astro/#">
Header set Cache-Control "public, max-age=31536000, immutable"
</If>
# Files under a dated release folder never change under their release label
<If "%{REQUEST_URI} =~ m#^/daten/(?:(?:bevoelkerung|finanzstatistik)/)?[0-9]{4}-[0-9]{2}-[0-9]{2}\\.[0-9]+/#">
Header set Cache-Control "public, max-age=31536000, immutable"
</If>
# Fixed /aktuell/ addresses always serve the newest release and carry a short cache time
<If "%{REQUEST_URI} =~ m#^/daten/# && reqenv('REDIRECT_latest') == '1'">
Header set Cache-Control "${LATEST_CACHE_CONTROL}"
</If>

# Open data under /daten/ (never HTML pages) may be read from any browser origin
<If "%{REQUEST_URI} =~ m#^/daten/.+# && %{REQUEST_URI} !~ m#(?:/|\\.html)$#">
Header set Access-Control-Allow-Origin "*"
</If>
${rootCorsBlock}
Header always set Strict-Transport-Security "max-age=31536000"
Header always set X-Content-Type-Options "nosniff"
Header always set Referrer-Policy "strict-origin-when-cross-origin"
Header always set Permissions-Policy "camera=(), geolocation=(), microphone=()"
Header always set Content-Security-Policy "${policy}"
</IfModule>

<IfModule mod_deflate.c>
<IfModule mod_filter.c>
AddOutputFilterByType DEFLATE text/html text/css text/plain text/csv text/xml application/xml application/javascript application/json application/yaml image/svg+xml
</IfModule>
</IfModule>
`;
}

/**
 * Inspect one built HTML page's `<head>` for indexing directives, canonical URL,
 * and `hreflang` alternate links.
 * @param {string} html
 * @param {string} ownUrl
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

	/** @type {string | null} */
	let canonical = null;
	/** @type {Map<string, string>} */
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
 * Collect all indexable, self-canonical HTML pages from `outDir` in deterministic order.
 * @param {string} outDir
 * @param {string} siteOrigin
 * @returns {Promise<Array<{ loc: string; alternates: Array<{ hreflang: string; href: string }> }>>}
 */
export async function collectSitemapEntries(outDir, siteOrigin) {
	const files = await walkFiles(outDir);
	/** @type {Array<{ loc: string; alternates: Array<{ hreflang: string; href: string }> }>} */
	const entries = [];

	for (const rel of files) {
		if (!rel.endsWith(".html")) continue;
		const ownUrl =
			rel === "index.html"
				? `${siteOrigin}/`
				: rel.endsWith("/index.html")
					? `${siteOrigin}/${rel.slice(0, -"index.html".length)}`
					: `${siteOrigin}/${rel}`;
		const html = await readFile(path.join(outDir, rel), "utf8");
		const info = parseHtmlHeadInfo(html, ownUrl);
		if (!info.indexable) continue;
		entries.push({ loc: ownUrl, alternates: info.alternates });
	}

	entries.sort((a, b) => codePointOrder(a.loc, b.loc));
	return entries;
}

/**
 * Render `sitemap.xml` with `xhtml:link` hreflang alternates and `lastmod`.
 * Fails loudly when the URL count or UTF-8 byte size exceeds Sitemaps limits.
 * @param {Array<{ loc: string; alternates: Array<{ hreflang: string; href: string }> }>} entries
 * @param {string} lastmod
 * @param {{ maxUrls?: number; maxBytes?: number }} [limits]
 * @returns {string}
 */
export function renderSitemapXml(entries, lastmod, limits = {}) {
	const maxUrls = limits.maxUrls ?? MAX_SITEMAP_URLS;
	const maxBytes = limits.maxBytes ?? MAX_SITEMAP_BYTES;

	if (!/^\d{4}-\d{2}-\d{2}$/.test(lastmod)) {
		throw new Error(`Invalid sitemap lastmod date "${lastmod}": expected YYYY-MM-DD.`);
	}
	if (entries.length > maxUrls) {
		throw new Error(`Sitemap exceeds maximum URL count (${entries.length} > ${maxUrls}); split into a sitemap index.`);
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
		throw new Error(`Sitemap exceeds maximum size (${byteLength} bytes > ${maxBytes} bytes).`);
	}
	return xml;
}

/**
 * Render `robots.txt` preserving existing directives and setting `Sitemap:` from `siteOrigin`.
 * @param {string} existingContent
 * @param {string} siteOrigin
 * @returns {string}
 */
export function renderRobotsTxt(existingContent, siteOrigin) {
	const keptLines = existingContent
		.split(/\r?\n/)
		.map((line) => line.trimEnd())
		.filter((line) => line.length > 0 && !/^sitemap:/i.test(line));
	if (keptLines.length === 0) {
		keptLines.push("User-agent: *", "Allow: /");
	}
	keptLines.push(`Sitemap: ${siteOrigin}/sitemap.xml`);
	return `${keptLines.join("\n")}\n`;
}

/**
 * Resolve the release date (`YYYY-MM-DD`) for sitemap `lastmod` from the active
 * frozen API answers or built metadata files.
 * @param {string} outDir
 * @returns {Promise<string>}
 */
export async function resolveReleaseDate(outDir) {
	const apiDir = process.env.HAUSHALT_API_DIR?.trim();
	if (apiDir) {
		const budgetPath = path.join(path.resolve(apiDir), "v1", "budget.json");
		if (existsSync(budgetPath)) {
			const data = JSON.parse(await readFile(budgetPath, "utf8"));
			const releasedAt = data?.release?.released_at;
			if (typeof releasedAt === "string" && ISO_DATE_RE.test(releasedAt)) {
				return releasedAt.slice(0, 10);
			}
		}
	}

	const llmsPath = path.join(outDir, "llms.txt");
	if (existsSync(llmsPath)) {
		const llms = await readFile(llmsPath, "utf8");
		const m = llms.match(/^-\s+Released at:\s*(\d{4}-\d{2}-\d{2})/m);
		if (m) return m[1];
	}

	const datenHtmlPath = path.join(outDir, "daten", "index.html");
	if (existsSync(datenHtmlPath)) {
		const html = await readFile(datenHtmlPath, "utf8");
		const m = html.match(/"datePublished"\s*:\s*"(\d{4}-\d{2}-\d{2})/);
		if (m) return m[1];
	}

	throw new Error("live-build: could not determine release date for sitemap.xml lastmod.");
}

/**
 * Resolve the active release labels for budget (required) and optional population /
 * finance-statistics datasets from the frozen API directories or built metadata files.
 * @param {string} outDir
 * @returns {Promise<{ budget: string; population: string | null; financeStats: string | null }>}
 */
export async function resolveReleaseLabels(outDir) {
	/** @type {string | null} */
	let budget = null;
	const budgetApiDir = process.env.HAUSHALT_API_DIR?.trim();
	if (budgetApiDir) {
		const budgetPath = path.join(path.resolve(budgetApiDir), "v1", "budget.json");
		if (existsSync(budgetPath)) {
			const data = JSON.parse(await readFile(budgetPath, "utf8"));
			if (typeof data?.release?.label === "string" && RELEASE_LABEL_RE.test(data.release.label)) {
				budget = data.release.label;
			}
		}
	}
	if (!budget) {
		const llmsPath = path.join(outDir, "llms.txt");
		if (existsSync(llmsPath)) {
			const llms = await readFile(llmsPath, "utf8");
			const m = llms.match(/^-\s+Release label:\s*([0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+)$/m);
			if (m) budget = m[1];
		}
	}
	if (!budget) {
		throw new Error("live-build: could not determine budget release label for .htaccess latest rewrite.");
	}

	/** @type {string | null} */
	let population = null;
	const popApiDir = process.env.BEVOELKERUNG_API_DIR?.trim();
	if (popApiDir) {
		const popPath = path.join(path.resolve(popApiDir), "v1", "population.json");
		if (existsSync(popPath)) {
			const data = JSON.parse(await readFile(popPath, "utf8"));
			if (typeof data?.release?.label === "string" && RELEASE_LABEL_RE.test(data.release.label)) {
				population = data.release.label;
			}
		}
	}
	if (!population) {
		const popSpecPath = path.join(outDir, "bevoelkerung.openapi.yaml");
		if (existsSync(popSpecPath)) {
			const spec = await readFile(popSpecPath, "utf8");
			const m = spec.match(/\/daten\/bevoelkerung\/([0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+)\/api\b/);
			if (m) population = m[1];
		}
	}

	/** @type {string | null} */
	let financeStats = null;
	const fsApiDir = process.env.FINANZSTATISTIK_API_DIR?.trim();
	if (fsApiDir) {
		const fsPath = path.join(path.resolve(fsApiDir), "v1", "finance-stats.json");
		if (existsSync(fsPath)) {
			const data = JSON.parse(await readFile(fsPath, "utf8"));
			if (typeof data?.release?.label === "string" && RELEASE_LABEL_RE.test(data.release.label)) {
				financeStats = data.release.label;
			}
		}
	}
	if (!financeStats) {
		const fsSpecPath = path.join(outDir, "finanzstatistik.openapi.yaml");
		if (existsSync(fsSpecPath)) {
			const spec = await readFile(fsSpecPath, "utf8");
			const m = spec.match(/\/daten\/finanzstatistik\/([0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+)\/api\b/);
			if (m) financeStats = m[1];
		}
	}

	return { budget, population, financeStats };
}

/**
 * Write `.htaccess`, `sitemap.xml`, and `robots.txt` for a completed build in `outDir`.
 * @param {{ outDir: string; site: string }} options
 */
export async function writeLiveBuildArtifacts({ outDir, site }) {
	let parsedSite;
	try {
		parsedSite = new URL(site);
	} catch {
		throw new Error(`live-build: invalid site URL "${site}" in astro.config.mjs.`);
	}
	if (parsedSite.protocol !== "https:") {
		throw new Error(`live-build: site in astro.config.mjs must use https://, got "${site}".`);
	}
	const siteOrigin = parsedSite.origin;
	const host = parsedSite.host;

	// 1. Stream HTML files one at a time to collect inline script hashes and
	// sitemap entries in a single pass, avoiding loading thousands of pages
	// into V8 heap simultaneously on large real-data builds.
	const allFiles = await walkFiles(outDir);
	const htmlFiles = allFiles.filter((rel) => rel.endsWith(".html"));
	/** @type {Set<string>} */
	const scriptHashSet = new Set();
	/** @type {Array<{ loc: string; alternates: Array<{ hreflang: string; href: string }> }>} */
	const sitemapEntries = [];
	/** @type {string[]} */
	const noticeErrors = [];
	for (const rel of htmlFiles) {
		const html = await readFile(path.join(outDir, rel), "utf8");
		noticeErrors.push(...findEqualSupplementNoticesInPage(rel, html));
		for (const hash of collectInlineScriptHashes([html])) {
			scriptHashSet.add(hash);
		}
		const ownUrl =
			rel === "index.html"
				? `${siteOrigin}/`
				: rel.endsWith("/index.html")
					? `${siteOrigin}/${rel.slice(0, -"index.html".length)}`
					: `${siteOrigin}/${rel}`;
		const info = parseHtmlHeadInfo(html, ownUrl);
		if (info.indexable) {
			sitemapEntries.push({ loc: ownUrl, alternates: info.alternates });
		}
	}
	throwOnEqualSupplementNotices(noticeErrors);
	const scriptHashes = [...scriptHashSet].sort(codePointOrder);
	sitemapEntries.sort((a, b) => codePointOrder(a.loc, b.loc));
	const rootMachineFiles = await discoverRootMachineFiles(outDir);

	// 2. Append generated server rules below public/.htaccess.
	const htaccessPath = path.join(outDir, ".htaccess");
	const existingHtaccess = existsSync(htaccessPath) ? await readFile(htaccessPath, "utf8") : "";
	const ownPart = existingHtaccess.split(HTACCESS_MARKER)[0].trimEnd();
	if (/^\s*RewriteCond\s+%\{HTTP_HOST\}/m.test(ownPart)) {
		throw new Error(
			"live-build: public/.htaccess already defines a host-name RewriteCond; let the build generate redirect rules from `site`.",
		);
	}
	const releaseLabels = await resolveReleaseLabels(outDir);
	const generatedHtaccess = buildHtaccessRules({ host, scriptHashes, rootMachineFiles, releaseLabels });
	await writeFile(htaccessPath, `${ownPart ? `${ownPart}\n\n` : ""}${generatedHtaccess}`, "utf8");

	// 3. Write sitemap.xml from indexable, self-canonical pages with release date lastmod.
	const lastmod = await resolveReleaseDate(outDir);
	const sitemapXml = renderSitemapXml(sitemapEntries, lastmod);
	await writeFile(path.join(outDir, "sitemap.xml"), sitemapXml, "utf8");

	// 4. Write robots.txt naming the sitemap derived from `site`.
	const robotsPath = path.join(outDir, "robots.txt");
	const existingRobots = existsSync(robotsPath) ? await readFile(robotsPath, "utf8") : "";
	await writeFile(robotsPath, renderRobotsTxt(existingRobots, siteOrigin), "utf8");

	return {
		host,
		siteOrigin,
		scriptHashes,
		rootMachineFiles,
		sitemapCount: sitemapEntries.length,
		lastmod,
	};
}

/**
 * Astro integration writing `.htaccess`, `sitemap.xml`, and `robots.txt` in
 * `astro:build:done`. Must be registered after `stripSvelteSsrComments` so CSP
 * script hashes are computed on the final HTML bytes.
 * @returns {import("astro").AstroIntegration}
 */
export function liveBuildArtifacts() {
	/** @type {string | undefined} */
	let configuredSite;
	return {
		name: "live-build-artifacts",
		hooks: {
			"astro:config:done": ({ config }) => {
				configuredSite = config.site;
			},
			"astro:build:done": async ({ dir, logger }) => {
				if (!configuredSite) {
					throw new Error("live-build: `site` must be configured in astro.config.mjs.");
				}
				const outDir = fileURLToPath(dir);
				const summary = await writeLiveBuildArtifacts({ outDir, site: configuredSite });
				logger.info(
					`wrote .htaccess (${summary.scriptHashes.length} script hashes), sitemap.xml (${summary.sitemapCount} URLs, lastmod ${summary.lastmod}) and robots.txt for ${summary.host}`,
				);
			},
		},
	};
}
