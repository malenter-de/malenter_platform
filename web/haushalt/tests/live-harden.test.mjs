// Verification tests for hh-live-harden:
// - Req 1: build-generated .htaccess (redirects, charset, security headers + CSP script hashes, cache, CORS, compression)
// - Req 2: build-generated sitemap.xml (indexable self-canonical pages, hreflang, lastmod, deterministic order, limits) and robots.txt
// - Browser CSP test: headless Chromium served with the generated .htaccess CSP across key pages, theme toggle, ring/bars switch, and CSV download.

import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import http from "node:http";
import net from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, before, describe, it } from "node:test";
import tls from "node:tls";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { gzipSync } from "node:zlib";
import { patience } from "web-shared/testing/timeout";
import YAML from "yaml";

import astroConfig from "../astro.config.mjs";
import {
	collectInlineScriptHashes,
	evaluateHtaccessHeaders,
	parseHtmlHeadInfo,
	parseLatestRewritesFromHtaccess,
	renderRobotsTxt,
	renderSitemapXml,
	resolveLatestRewrite,
} from "../scripts/live-build.mjs";
import { externalLinks } from "../src/i18n/routes.ts";
import { findHeadlessChrome, launchCdpBrowser, MIME_TYPES } from "./helpers/chrome.mjs";

const execFileAsync = promisify(execFile);

const here = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(here, "..");
const repoRoot = path.resolve(pkgRoot, "..", "..");
const fixtureApiDir = path.join(here, "fixture", "api");
const popFixtureApiDir = path.join(here, "fixture", "population", "api");
const fsFixtureApiDir = path.join(here, "fixture", "finanzstatistik", "api");
const astroCache = path.join(pkgRoot, ".astro");

const siteUrl = new URL(astroConfig.site);
const siteOrigin = siteUrl.origin;
const siteHost = siteUrl.host;

/** Recursively list all files under `dir` as POSIX relative paths. */
async function listFiles(dir, prefix = "") {
	const entries = await readdir(dir, { withFileTypes: true });
	const out = [];
	for (const entry of entries) {
		const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			out.push(...(await listFiles(full, rel)));
		} else if (entry.isFile()) {
			out.push(rel);
		}
	}
	return out.sort();
}

/** Collect exact SHA-256 CSP hashes of all executable inline scripts in `distDir`. */
async function expectedScriptHashes(distDir) {
	const files = await listFiles(distDir);
	const executableTypes = new Set(["", "module", "text/javascript", "application/javascript"]);
	const hashes = new Set();
	for (const rel of files) {
		if (!rel.endsWith(".html")) continue;
		const html = await readFile(path.join(distDir, rel), "utf8");
		for (const [, attrs, body] of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)) {
			const type = attrs.match(/\btype\s*=\s*["']?([^"'\s>]+)/i)?.[1] ?? "";
			if (/\bsrc\s*=/i.test(attrs) || !executableTypes.has(type.toLowerCase()) || !body) continue;
			const digest = createHash("sha256").update(body.replaceAll("\r\n", "\n")).digest("base64");
			hashes.add(`'sha256-${digest}'`);
		}
	}
	return [...hashes].sort();
}

/** Extract `Header always set Content-Security-Policy "..."` value from `.htaccess`. */
function extractCspFromHtaccess(htaccess) {
	const m = htaccess.match(/^\s*Header\s+always\s+set\s+Content-Security-Policy\s+"([^"]+)"/m);
	return m ? m[1] : null;
}

/** Start a static HTTP server for `distDir` that attaches `extraHeaders` to every response. */
async function startServerWithCsp(distDir, cspHeader) {
	const resolvedRoot = path.resolve(distDir);
	const server = http.createServer(async (req, res) => {
		try {
			const urlObj = new URL(req.url ?? "/", "http://127.0.0.1");
			let rel = decodeURIComponent(urlObj.pathname).replace(/^\/+/, "");
			if (rel === "" || rel.endsWith("/")) rel += "index.html";
			const filePath = path.resolve(resolvedRoot, rel);
			if (!filePath.startsWith(resolvedRoot)) {
				res.writeHead(403).end();
				return;
			}
			const ext = path.extname(filePath).toLowerCase();
			const content = await readFile(filePath);
			res.writeHead(200, {
				"content-type": MIME_TYPES[ext] ?? "application/octet-stream",
				"content-security-policy": cspHeader,
			});
			res.end(content);
		} catch {
			try {
				const fallback = await readFile(path.join(resolvedRoot, "404.html"));
				res.writeHead(404, {
					"content-type": "text/html; charset=utf-8",
					"content-security-policy": cspHeader,
				});
				res.end(fallback);
			} catch {
				res.writeHead(404).end();
			}
		}
	});
	await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
	const addr = server.address();
	const port = typeof addr === "object" && addr ? addr.port : 0;
	return {
		port,
		origin: `http://127.0.0.1:${port}`,
		close: () => new Promise((resolve) => server.close(resolve)),
	};
}

describe("hh-live-harden: server rules, sitemap, robots and browser CSP", () => {
	let distDir;
	let budgetList;
	let releaseLabel;
	let releaseDate;
	let newestYear;

	before(async () => {
		await mkdir(astroCache, { recursive: true });
		distDir = await mkdtemp(path.join(astroCache, "live-harden-dist-"));
		await execFileAsync("pnpm", ["exec", "astro", "build", "--outDir", distDir], {
			cwd: pkgRoot,
			env: {
				...process.env,
				ASTRO_TELEMETRY_DISABLED: "1",
				HAUSHALT_API_DIR: fixtureApiDir,
				BEVOELKERUNG_API_DIR: popFixtureApiDir,
				FINANZSTATISTIK_API_DIR: fsFixtureApiDir,
			},
		});
		budgetList = JSON.parse(await readFile(path.join(fixtureApiDir, "v1", "budget.json"), "utf8"));
		releaseLabel = budgetList.release.label;
		releaseDate = budgetList.release.released_at.slice(0, 10);
		newestYear = Math.max(...budgetList.budgets[0].plan_years);
	});

	after(async () => {
		if (distDir) {
			await rm(distDir, { recursive: true, force: true });
		}
	});

	it("Req 1: appends complete Apache server rules to dist/.htaccess inside <IfModule> blocks", async () => {
		const htaccess = await readFile(path.join(distDir, ".htaccess"), "utf8");
		const publicHtaccess = (await readFile(path.join(pkgRoot, "public", ".htaccess"), "utf8")).trim();

		// Preserves ErrorDocument 404 from public/.htaccess at the top.
		assert.ok(htaccess.startsWith(publicHtaccess), "dist/.htaccess must start with public/.htaccess content");
		assert.match(htaccess, /^ErrorDocument\s+404\s+\/404\.html$/m);

		// Everything appended after public/.htaccess must stand inside <IfModule ...> blocks.
		const generatedPart = htaccess.slice(publicHtaccess.length);
		assert.ok(generatedPart.trim().length > 0, "build must append server rules to dist/.htaccess");
		let depth = 0;
		for (const rawLine of generatedPart.split("\n")) {
			const line = rawLine.trim();
			if (!line || line.startsWith("#")) continue;
			if (/^<IfModule\b[^>]*>$/i.test(line)) {
				depth += 1;
				continue;
			}
			if (/^<\/IfModule>$/i.test(line)) {
				depth -= 1;
				assert.ok(depth >= 0, "unbalanced </IfModule> in generated .htaccess");
				continue;
			}
			assert.ok(depth > 0, `generated directive stands outside <IfModule>: ${line}`);
		}
		assert.equal(depth, 0, "unclosed <IfModule> in generated .htaccess");

		// HTTP -> HTTPS and canonical host 301 from astro.config.mjs `site`.
		const escapedHostInHtaccess = siteHost.replaceAll(".", "\\.");
		assert.match(htaccess, /<IfModule\s+mod_rewrite\.c>[\s\S]*?RewriteEngine\s+On[\s\S]*?<\/IfModule>/);
		assert.match(htaccess, /RewriteCond\s+%\{SERVER_PORT\}\s+!=443\s+\[OR\]/);
		assert.ok(
			htaccess.includes(`RewriteCond %{HTTP_HOST} !^${escapedHostInHtaccess}$ [NC]`),
			"missing canonical HTTP_HOST RewriteCond",
		);
		assert.ok(
			htaccess.includes(`RewriteRule ^(.*)$ https://${siteHost}/$1 [R=301,L]`),
			"missing https canonical RewriteRule [R=301,L]",
		);

		// Charset: AddDefaultCharset utf-8 and UTF-8 for .csv, .json, .txt.
		assert.match(htaccess, /AddDefaultCharset\s+utf-8/i);
		const charsetMatch = htaccess.match(/^\s*AddCharset\s+utf-8\s+(.+)$/im);
		assert.ok(charsetMatch, "missing AddCharset utf-8 directive");
		for (const ext of [".csv", ".json", ".txt"]) {
			assert.ok(charsetMatch[1].split(/\s+/).includes(ext), `AddCharset utf-8 must include ${ext}`);
		}

		// Security headers.
		const hstsMatch = htaccess.match(/^\s*Header\s+always\s+set\s+Strict-Transport-Security\s+"([^"]+)"/m);
		assert.ok(hstsMatch, "missing Strict-Transport-Security header");
		assert.equal(hstsMatch[1], "max-age=31536000");
		assert.doesNotMatch(hstsMatch[1], /includeSubDomains|preload/i);
		assert.match(htaccess, /^\s*Header\s+always\s+set\s+X-Content-Type-Options\s+"nosniff"/m);
		assert.match(htaccess, /^\s*Header\s+always\s+set\s+Referrer-Policy\s+"strict-origin-when-cross-origin"/m);
		assert.match(
			htaccess,
			/^\s*Header\s+always\s+set\s+Permissions-Policy\s+"camera=\(\), geolocation=\(\), microphone=\(\)"/m,
		);

		// CSP with every final executable inline script hash (no JSON-LD hashes).
		const csp = extractCspFromHtaccess(htaccess);
		assert.ok(csp, "missing Content-Security-Policy header");
		const hashes = await expectedScriptHashes(distDir);
		assert.ok(hashes.length >= 2, `expected at least 2 inline script hashes, got ${hashes.length}`);
		assert.ok(csp.includes("default-src 'self'"));
		assert.ok(csp.includes(`script-src 'self' ${hashes.join(" ")}`), `CSP script-src mismatch: ${csp}`);
		assert.ok(csp.includes("style-src 'self' 'unsafe-inline'"));
		assert.ok(csp.includes("img-src 'self' data:"));
		assert.ok(csp.includes("font-src 'self'"));
		assert.ok(csp.includes("object-src 'none'"));
		assert.ok(csp.includes("base-uri 'self'"));
		assert.ok(csp.includes("form-action 'self'"));
		assert.ok(csp.includes("frame-ancestors 'none'"));

		// Cache & CORS rules evaluated in exact Apache file order (both REQUEST_URI and THE_REQUEST).
		const popMeta = JSON.parse(await readFile(path.join(popFixtureApiDir, "v1", "population.json"), "utf8"));
		const fsMeta = JSON.parse(await readFile(path.join(fsFixtureApiDir, "v1", "finance-stats.json"), "utf8"));
		const popLabel = popMeta.release.label;
		const fsLabel = fsMeta.release.label;
		const evalHdrs = (requestTarget, requestUri = requestTarget, status = 200) =>
			evaluateHtaccessHeaders(htaccess, { method: "GET", requestTarget, requestUri, status });

		// /_astro/* and dated release folders are immutable; /daten/.../aktuell/ overrides to max-age=300;
		// HTML/XML/TXT and root JSON/YAML are no-cache.
		assert.equal(evalHdrs("/_astro/Layout.abc123.css")["cache-control"], "public, max-age=31536000, immutable");
		assert.equal(
			evalHdrs(`/daten/${releaseLabel}/manifest.json`)["cache-control"],
			"public, max-age=31536000, immutable",
		);
		assert.equal(
			evalHdrs(`/daten/${releaseLabel}/api/v1/budget.json`)["cache-control"],
			"public, max-age=31536000, immutable",
		);
		assert.equal(
			evalHdrs(`/daten/bevoelkerung/${popLabel}/manifest.json`)["cache-control"],
			"public, max-age=31536000, immutable",
		);
		assert.equal(
			evalHdrs(`/daten/finanzstatistik/${fsLabel}/api/v1/finance-stats.json`)["cache-control"],
			"public, max-age=31536000, immutable",
		);
		assert.equal(evalHdrs("/daten/")["cache-control"], "no-cache");
		assert.equal(evalHdrs("/daten/index.html")["cache-control"], "no-cache");
		assert.equal(evalHdrs("/glossar.json")["cache-control"], "no-cache");
		assert.equal(evalHdrs("/themen.json")["cache-control"], "no-cache");
		assert.equal(evalHdrs("/openapi.yaml")["cache-control"], "no-cache");
		assert.equal(evalHdrs("/sitemap.xml")["cache-control"], "no-cache");

		// /daten/.../aktuell/ internal rewrites for all 3 datasets: short cache time (max-age=300) + CORS *.
		for (const [latestTarget, rewrittenUri] of [
			["/daten/aktuell/manifest.json", `/daten/${releaseLabel}/manifest.json`],
			["/daten/aktuell/LICENSE.txt", `/daten/${releaseLabel}/LICENSE.txt`],
			["/daten/bevoelkerung/aktuell/api/v1/population.json", `/daten/bevoelkerung/${popLabel}/api/v1/population.json`],
			[
				"/daten/finanzstatistik/aktuell/api/v1/finance-stats.json",
				`/daten/finanzstatistik/${fsLabel}/api/v1/finance-stats.json`,
			],
		]) {
			const h = evalHdrs(latestTarget, rewrittenUri, 200);
			assert.equal(h["cache-control"], "public, max-age=300", `${latestTarget} must evaluate to short cache`);
			assert.equal(h["access-control-allow-origin"], "*", `${latestTarget} must carry CORS *`);
		}

		// Missing target under /daten/.../aktuell/ falls through to ErrorDocument /404.html: no-cache, no CORS, no immutable, no max-age=300.
		for (const missingTarget of [
			"/daten/aktuell/missing.json",
			"/daten/bevoelkerung/aktuell/missing.json",
			"/daten/finanzstatistik/aktuell/missing.json",
		]) {
			const h404 = evalHdrs(missingTarget, "/404.html", 404);
			assert.equal(h404["access-control-allow-origin"], undefined, `${missingTarget} 404 must not leak CORS`);
			assert.equal(
				h404["cache-control"],
				"no-cache",
				`${missingTarget} 404 via ErrorDocument /404.html must carry no-cache`,
			);
			// Even evaluated on 200 (testing the REQUEST_URI =~ ^/daten/ guard itself), /404.html stays no-cache & no CORS.
			const hGuard = evalHdrs(missingTarget, "/404.html", 200);
			assert.equal(hGuard["cache-control"], "no-cache", `${missingTarget} -> /404.html must stay no-cache`);
			assert.equal(hGuard["access-control-allow-origin"], undefined, `${missingTarget} -> /404.html must have no CORS`);
		}

		// F2 mutation guard: all 3 broken-rule mutations must fail to produce max-age=300 (evaluating to immutable instead).
		const immBlockRe =
			/<If "%\{REQUEST_URI\} =~ m#\^\/daten\/\(\?:[^"]+#">\r?\nHeader set Cache-Control "public, max-age=31536000, immutable"\r?\n<\/If>/;
		const shortBlockRe =
			/<If "%\{REQUEST_URI\} =~ m#\^\/daten\/# && reqenv\('REDIRECT_latest'\) == '1'">\r?\nHeader set Cache-Control "public, max-age=300"\r?\n<\/If>/;
		const immMatch = htaccess.match(immBlockRe);
		const shortMatch = htaccess.match(shortBlockRe);
		assert.ok(immMatch && shortMatch, "expected both dated-release and /aktuell/ Cache-Control <If> blocks");
		const brokenVariants = [
			[
				"short moved before immutable",
				htaccess
					.replace(shortMatch[0], "__SHORT__")
					.replace(immMatch[0], `${shortMatch[0]}\n${immMatch[0]}`)
					.replace(/\r?\n?__SHORT__/, ""),
			],
			[
				"REDIRECT_latest missing REDIRECT_ prefix",
				htaccess.replace(shortMatch[0], shortMatch[0].replace("REDIRECT_latest", "latest")),
			],
			["impossible condition", htaccess.replace(shortMatch[0], shortMatch[0].replace("== '1'", "== 'never'"))],
		];
		for (const [desc, brokenHtaccess] of brokenVariants) {
			const h = evaluateHtaccessHeaders(brokenHtaccess, {
				method: "GET",
				requestTarget: "/daten/aktuell/manifest.json",
				requestUri: `/daten/${releaseLabel}/manifest.json`,
				status: 200,
			});
			assert.equal(
				h["cache-control"],
				"public, max-age=31536000, immutable",
				`mutation (${desc}) must evaluate to immutable instead of max-age=300`,
			);
		}

		// CORS: * for /daten/ non-HTML files and root machine files, never for HTML.
		for (const uri of [
			`/daten/${releaseLabel}/manifest.json`,
			`/daten/${releaseLabel}/amounts.csv`,
			`/daten/${releaseLabel}/api/v1/budget.json`,
			`/daten/bevoelkerung/${popLabel}/api/v1/population.json`,
			`/daten/finanzstatistik/${fsLabel}/api/v1/finance-stats.json`,
			"/openapi.yaml",
			"/bevoelkerung.openapi.yaml",
			"/finanzstatistik.openapi.yaml",
			"/glossar.json",
			"/themen.json",
			"/llms.txt",
			"/haushalt-kompakt.txt",
			"/haushalt-schulden.txt",
			"/haushalt-steuern.txt",
			"/haushalt-aufgaben.txt",
			"/haushalt-themen.txt",
			"/haushalt-einheiten.txt",
			"/haushalt-investitionen.txt",
			"/haushalt-nachtrag.txt",
			"/haushalt-begriffe.txt",
			"/en/budget-brief.txt",
			"/en/budget-debt.txt",
			"/en/budget-taxes.txt",
			"/en/budget-tasks.txt",
			"/en/budget-topics.txt",
			"/en/budget-units.txt",
			"/en/budget-investments.txt",
			"/en/budget-supplements.txt",
			"/en/budget-terms.txt",
		]) {
			assert.equal(
				evalHdrs(uri)["access-control-allow-origin"],
				"*",
				`expected Access-Control-Allow-Origin: * for ${uri}`,
			);
		}
		for (const htmlUri of ["/", "/index.html", "/daten/", "/daten/index.html", `/${newestYear}/`, "/404.html"]) {
			assert.equal(
				evalHdrs(htmlUri)["access-control-allow-origin"],
				undefined,
				`HTML address must not get CORS: ${htmlUri}`,
			);
		}

		// Compression: landing page types plus text/csv.
		const deflateMatch = htaccess.match(
			/<IfModule\s+mod_deflate\.c>[\s\S]*?<IfModule\s+mod_filter\.c>[\s\S]*?AddOutputFilterByType\s+DEFLATE\s+([^\n]+)[\s\S]*?<\/IfModule>[\s\S]*?<\/IfModule>/,
		);
		assert.ok(deflateMatch, "missing mod_deflate / mod_filter compression block");
		const deflateTypes = deflateMatch[1].trim().split(/\s+/);
		for (const mime of [
			"text/html",
			"text/css",
			"text/plain",
			"text/csv",
			"text/xml",
			"application/xml",
			"application/javascript",
			"application/json",
			"image/svg+xml",
		]) {
			assert.ok(deflateTypes.includes(mime), `DEFLATE must include ${mime}`);
		}
	});

	it("Req 2: generates deterministic sitemap.xml with hreflang and lastmod, and names it in robots.txt", async () => {
		const sitemap = await readFile(path.join(distDir, "sitemap.xml"), "utf8");
		assert.match(sitemap, /^<\?xml version="1\.0" encoding="UTF-8"\?>/);
		assert.ok(sitemap.includes('xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'));
		assert.ok(sitemap.includes('xmlns:xhtml="http://www.w3.org/1999/xhtml"'));

		const urlBlocks = [...sitemap.matchAll(/<url>([\s\S]*?)<\/url>/g)].map((m) => m[1]);
		assert.ok(urlBlocks.length > 20, `expected > 20 sitemap entries, got ${urlBlocks.length}`);

		const locs = [];
		const byLoc = new Map();
		for (const block of urlBlocks) {
			const loc = block.match(/<loc>([^<]+)<\/loc>/)?.[1];
			const lastmod = block.match(/<lastmod>([^<]+)<\/lastmod>/)?.[1];
			assert.ok(loc, "every <url> must have <loc>");
			assert.equal(lastmod, releaseDate, `${loc}: <lastmod> must equal release date ${releaseDate}`);
			const alternates = [
				...block.matchAll(/<xhtml:link\s+rel="alternate"\s+hreflang="([^"]+)"\s+href="([^"]+)"\s*\/>/g),
			].map((m) => [m[1], m[2]]);
			locs.push(loc);
			byLoc.set(loc, alternates);
		}

		// Deterministic sorted order without duplicates.
		const sorted = [...locs].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
		assert.deepEqual(locs, sorted, "sitemap URLs must be in deterministic lexicographical order");
		assert.equal(new Set(locs).size, locs.length, "sitemap must contain no duplicate URLs");

		// Compare against all HTML files in distDir.
		const files = await listFiles(distDir);
		const expectedUrls = new Set();
		for (const rel of files) {
			if (!rel.endsWith(".html")) continue;
			const html = await readFile(path.join(distDir, rel), "utf8");
			const head = html.match(/<head\b[^>]*>([\s\S]*?)<\/head>/i)?.[1] ?? "";
			const isNoindex = /<meta\b[^>]*name=["']?robots["']?[^>]*noindex/i.test(head);
			const isRefresh = /<meta\b[^>]*http-equiv=["']?refresh/i.test(head);
			const ownUrl =
				rel === "index.html"
					? `${siteOrigin}/`
					: rel.endsWith("/index.html")
						? `${siteOrigin}/${rel.slice(0, -10)}`
						: `${siteOrigin}/${rel}`;
			const canonical = head.match(/<link\b[^>]*rel=["']?canonical["']?[^>]*href=["']([^"']+)["']/i)?.[1];
			if (isNoindex || isRefresh || canonical !== ownUrl) {
				assert.equal(
					byLoc.has(ownUrl),
					false,
					`non-indexable or non-canonical page must stay out of sitemap: ${ownUrl}`,
				);
				continue;
			}
			expectedUrls.add(ownUrl);
			assert.equal(byLoc.has(ownUrl), true, `indexable self-canonical page missing from sitemap: ${ownUrl}`);
			const pageAlts = [...head.matchAll(/<link\b[^>]*rel=["']?alternate["']?[^>]*>/gi)]
				.map((m) => {
					const tag = m[0];
					const hreflang = tag.match(/\bhreflang=["']([^"']+)["']/i)?.[1];
					const href = tag.match(/\bhref=["']([^"']+)["']/i)?.[1];
					return hreflang && href ? [hreflang, href] : null;
				})
				.filter(Boolean);
			assert.deepEqual(
				new Map(byLoc.get(ownUrl)),
				new Map(pageAlts),
				`${ownUrl}: sitemap hreflang alternates must match page <head>`,
			);
		}
		assert.equal(locs.length, expectedUrls.size, "sitemap must contain only built indexable pages");
		assert.equal(byLoc.has(`${siteOrigin}/404.html`), false, "404.html must not be in sitemap");

		// robots.txt names the sitemap from `site`.
		const robots = await readFile(path.join(distDir, "robots.txt"), "utf8");
		assert.match(robots, /^User-agent:\s*\*$/m);
		assert.match(robots, /^Allow:\s*\/$/m);
		assert.match(robots, new RegExp(`^Sitemap:\\s*${siteOrigin.replaceAll(".", "\\.")}/sitemap\\.xml$`, "m"));
	});

	it("Req 1 & 2 (unit): sitemap enforces 50,000-URL and 50 MB limits, filters non-indexable/non-self-canonical pages, and hashes only executable inline scripts", () => {
		const sampleEntry = { loc: "https://example.invalid/", alternates: [] };
		assert.throws(
			() =>
				renderSitemapXml([sampleEntry, { loc: "https://example.invalid/a/", alternates: [] }], "2026-01-15", {
					maxUrls: 1,
				}),
			/maximum URL count/,
		);
		assert.throws(() => renderSitemapXml([sampleEntry], "2026-01-15", { maxBytes: 50 }), /maximum size/);

		const selfUrl = "https://example.invalid/page/";
		assert.equal(
			parseHtmlHeadInfo(
				`<html><head><link rel="canonical" href="${selfUrl}"><meta name="robots" content="noindex"></head></html>`,
				selfUrl,
			).indexable,
			false,
		);
		assert.equal(
			parseHtmlHeadInfo(
				`<html><head><link rel="canonical" href="${selfUrl}"><meta http-equiv="refresh" content="0; url=/other/"></head></html>`,
				selfUrl,
			).indexable,
			false,
		);
		assert.equal(
			parseHtmlHeadInfo(
				'<html><head><link rel="canonical" href="https://example.invalid/other/"></head></html>',
				selfUrl,
			).indexable,
			false,
		);
		assert.equal(
			parseHtmlHeadInfo(`<html><head><link rel="canonical" href="${selfUrl}"></head></html>`, selfUrl).indexable,
			true,
		);

		const hashes = collectInlineScriptHashes([
			'<script type="application/ld+json">{"@type":"Dataset"}</script><script src="/app.js"></script><script>console.log(1)</script>',
		]);
		assert.equal(hashes.length, 1);
		assert.equal(hashes[0], `'sha256-${createHash("sha256").update("console.log(1)").digest("base64")}'`);

		assert.equal(
			renderRobotsTxt("User-agent: *\nAllow: /\n", "https://portal.example"),
			"User-agent: *\nAllow: /\nSitemap: https://portal.example/sitemap.xml\n",
		);
	});

	it("Browser CSP test: zero CSP violations on key pages; theme toggle, ring/bars switch, and CSV download work", async (t) => {
		const chromeBin = findHeadlessChrome();
		if (!chromeBin) {
			t.skip("No headless Chromium binary available");
			return;
		}
		const htaccess = await readFile(path.join(distDir, ".htaccess"), "utf8");
		const csp = extractCspFromHtaccess(htaccess);
		assert.ok(csp, "generated .htaccess must contain a Content-Security-Policy header");

		const server = await startServerWithCsp(distDir, csp);
		const downloadDir = await mkdtemp(path.join(astroCache, "live-harden-dl-"));
		const browser = await launchCdpBrowser(chromeBin);
		try {
			await browser.setViewport(1280, 900);
			await browser.send("Browser.setDownloadBehavior", {
				behavior: "allow",
				downloadPath: downloadDir,
				eventsEnabled: true,
			});
			await browser.send("Page.addScriptToEvaluateOnNewDocument", {
				source: `
					window.__cspViolations = [];
					document.addEventListener("securitypolicyviolation", (event) => {
						window.__cspViolations.push({
							effectiveDirective: event.effectiveDirective,
							violatedDirective: event.violatedDirective,
							blockedURI: event.blockedURI,
							sourceFile: event.sourceFile,
							lineNumber: event.lineNumber,
						});
					});
				`,
			});

			const pagesToVisit = ["/", `/${newestYear}/`, "/verlauf/", "/daten/"];
			for (const route of pagesToVisit) {
				await browser.goto(`${server.origin}${route}`);
				const violations = await browser.eval("window.__cspViolations");
				assert.deepEqual(violations, [], `${route}: unexpected CSP violation(s)`);
			}

			// Start page: theme toggle + CSV download work under CSP.
			await browser.goto(`${server.origin}/`);
			const beforeTheme = await browser.eval("document.documentElement.dataset.theme");
			assert.equal(beforeTheme, "light");
			await browser.eval('document.querySelector(".nav-tools .theme-toggle").click()');
			assert.equal(await browser.eval("document.documentElement.dataset.theme"), "dark");
			await browser.eval('document.querySelector(".nav-tools .theme-toggle").click()');
			assert.equal(await browser.eval("document.documentElement.dataset.theme"), "light");
			assert.deepEqual(await browser.eval("window.__cspViolations"), [], "theme toggle caused CSP violation");

			// The click must start a download with the table in it. Whether the file is then written is the
			// browser's part: the Chromium of the CI runner cancels every download, with or without a CSP.
			const downloadBegins = browser.nextEvent("Browser.downloadWillBegin");
			const downloadFileName = await browser.eval(`(() => {
				const link = document.querySelector('a[download][href^="data:text/csv"]');
				if (!link) return null;
				link.click();
				return link.getAttribute("download");
			})()`);
			assert.ok(downloadFileName, "start page must have a data:text/csv download link");
			const download = await downloadBegins;
			assert.equal(download.suggestedFilename, downloadFileName);
			const csv = decodeURIComponent(download.url.slice(download.url.indexOf(",") + 1));
			assert.ok(
				csv.trim().split("\n").length > 1 && csv.includes(","),
				`CSV download must hold a table, got: ${csv.slice(0, 80)}`,
			);
			assert.deepEqual(await browser.eval("window.__cspViolations"), [], "CSV download caused CSP violation");

			// Year page: ring/bars switch works under CSP.
			await browser.goto(`${server.origin}/${newestYear}/`);
			assert.equal(await browser.eval("document.documentElement.dataset.picture ?? 'ring'"), "ring");
			await browser.eval('document.querySelector(\'input[type="radio"][data-picture-choice][value="bars"]\').click()');
			assert.equal(await browser.eval("document.documentElement.dataset.picture"), "bars");
			await browser.eval('document.querySelector(\'input[type="radio"][data-picture-choice][value="ring"]\').click()');
			assert.equal(await browser.eval("document.documentElement.dataset.picture ?? 'ring'"), "ring");
			assert.deepEqual(await browser.eval("window.__cspViolations"), [], "ring/bars switch caused CSP violation");
		} finally {
			await browser.close();
			await server.close();
			await rm(downloadDir, { recursive: true, force: true });
		}
	});

	it("Req 3 & 4: lftp upload orders daten/ releases -> _astro/ -> remove manifest -> pages -> deletions -> write manifest", async () => {
		const workflow = await readFile(path.join(repoRoot, ".github", "workflows", "haushalt.yml"), "utf8");
		// Foreign-folder guard stays intact.
		assert.match(workflow, /listing="\$\(ftp "cls -1"\)"/);
		assert.match(workflow, /\[ "\$listing" = "index\.htm" \]/);
		assert.match(workflow, /grep -qx '_astro\/\\\?' <<<"\$listing"/);
		assert.match(
			workflow,
			/deploy-sync\.mjs/,
			"haushalt.yml must plan uploads via web/_shared/scripts/deploy-sync.mjs",
		);

		const { renderLftpScript, selectDeployPlan } = await import("web-shared/scripts/deploy-sync");
		const hash = (ch) => ch.repeat(64);
		const localManifest = {
			version: 1,
			files: {
				".htaccess": hash("1"),
				"_astro/Layout.abc.css": hash("2"),
				"daten/2026-12-21.4/manifest.json": hash("3"),
				"daten/index.html": hash("4"),
				"index.html": hash("5"),
			},
		};
		const fullPlan = selectDeployPlan(localManifest, null);
		const lftpRaw = renderLftpScript(fullPlan, {
			distDir: "dist",
			stageDir: "/tmp/stage",
			manifestPath: "/tmp/deploy-manifest.json",
		});
		const commands = lftpRaw
			.split(/\r?\n/)
			.map((line) => line.trim())
			.filter((line) => line.length > 0 && !line.startsWith("#"));
		const mirrorCommands = commands.filter((line) => line.startsWith("mirror "));
		assert.equal(mirrorCommands.length, 4, `expected 4 ordered lftp mirror commands, got ${mirrorCommands.length}`);

		const [stepDaten, stepAstro, stepPages, stepDelete] = mirrorCommands;
		const rmIdx = commands.findIndex((line) => line.includes("rm -f") && line.includes(".deploy-manifest.json"));
		const putIdx = commands.findIndex((line) => line.startsWith("put ") && line.includes(".deploy-manifest.json"));
		const astroIdx = commands.indexOf(stepAstro);
		const pagesIdx = commands.indexOf(stepPages);
		const deleteIdx = commands.indexOf(stepDelete);

		assert.ok(
			rmIdx >= 0 && rmIdx < commands.indexOf(stepDaten),
			"a full upload removes the remote manifest before it overwrites anything",
		);
		assert.ok(astroIdx < pagesIdx, "assets must go up before pages");
		assert.equal(putIdx, commands.length - 1, "remote manifest must be written as the very last command");
		assert.ok(putIdx > deleteIdx, "remote manifest must be written after deletions");

		const extractExcludes = (cmd) =>
			[...cmd.matchAll(/--exclude\s+(?:'([^']+)'|"([^"]+)"|(\S+))/g)].map((m) => m[1] ?? m[2] ?? m[3]);

		// Step 1: release folders under daten/ first, without --delete, excluding daten/index.html.
		assert.match(stepDaten, /^mirror\b.*'dist\/daten\/'\s+\.\/daten\/$/);
		assert.match(stepDaten, /--reverse\b/);
		assert.doesNotMatch(stepDaten, /--delete\b/);
		const datenExcludes = extractExcludes(stepDaten).map((rx) => new RegExp(rx));
		assert.ok(datenExcludes.length >= 1, "step 1 must exclude index.html under dist/daten/");
		assert.equal(
			datenExcludes.some((re) => re.test("index.html")),
			true,
			"step 1 must exclude daten/index.html so it goes up with pages",
		);
		for (const releasePath of [
			"2026-12-21.4/x.csv",
			"2026-12-21.4/index.html",
			"bevoelkerung/2026-12-21.1/manifest.json",
			"finanzstatistik/2026-12-21.1/api/v1/finance-stats.json",
		]) {
			assert.equal(
				datenExcludes.some((re) => re.test(releasePath)),
				false,
				`step 1 must include release path ${releasePath}`,
			);
		}

		// Step 2: _astro/ without deleting.
		assert.match(stepAstro, /^mirror\b.*'dist\/_astro\/'\s+\.\/_astro\/$/);
		assert.match(stepAstro, /--reverse\b/);
		assert.doesNotMatch(stepAstro, /--delete\b/);

		// Step 3: pages transferred unconditionally (no --ignore-time, no --delete), includes daten/index.html, excludes daten/*/, _astro/ and .htaccess.
		assert.match(stepPages, /^mirror\b.*'dist\/'\s+\.\/$/);
		assert.match(stepPages, /--reverse\b/);
		assert.match(
			stepPages,
			/--transfer-all\b/,
			"pages mirror must transfer unconditionally so equal-size pages update",
		);
		assert.doesNotMatch(stepPages, /--ignore-time\b/, "pages mirror must not use --ignore-time");
		assert.doesNotMatch(stepPages, /--delete\b/, "pages mirror must not delete before all pages are uploaded");
		const pageExcludeStrings = extractExcludes(stepPages);
		const pageDatenExcludeStr = pageExcludeStrings.find((rx) => rx.includes("daten"));
		const pageAstroExcludeStr = pageExcludeStrings.find((rx) => rx.includes("_astro"));
		const pageHtaccessExcludeStr = pageExcludeStrings.find((rx) => rx.includes("htaccess"));
		assert.ok(pageDatenExcludeStr, "step 3 must carry a daten/ subfolder exclude pattern");
		assert.ok(pageAstroExcludeStr, "step 3 must exclude _astro/ (already uploaded in step 2)");
		assert.ok(pageHtaccessExcludeStr, "step 3 must exclude .htaccess so it uploads after pages");
		assert.equal(new RegExp(pageAstroExcludeStr).test("_astro/"), true);
		assert.equal(new RegExp(pageAstroExcludeStr).test("_astro/Layout.abc.css"), true);
		assert.equal(new RegExp(pageHtaccessExcludeStr).test(".htaccess"), true);

		const htaccessPutIdx = commands.findIndex((line) => line.startsWith("put ") && line.endsWith("-o './.htaccess'"));
		assert.ok(
			htaccessPutIdx > pagesIdx && htaccessPutIdx < deleteIdx,
			".htaccess must upload via put strictly after pages and before deletions",
		);

		// Step 4: deletions last, preserving earlier release folders under daten/.
		assert.match(stepDelete, /^mirror\b.*'dist\/'\s+\.\/$/);
		assert.match(stepDelete, /--reverse\b/);
		assert.match(stepDelete, /--delete\b/);
		const deleteExcludeStrings = extractExcludes(stepDelete);
		const deleteDatenExcludeStr = deleteExcludeStrings.find((rx) => rx.includes("daten"));
		assert.ok(deleteDatenExcludeStr, "step 4 must exclude daten/ subfolders so earlier releases are kept");
		assert.equal(
			deleteExcludeStrings.some((rx) => rx.includes("_astro")),
			false,
			"step 4 must not exclude _astro/ so obsolete hashed assets are cleaned up last",
		);

		// Test both step 3 and step 4 daten/ exclude regexes against concrete paths.
		for (const [label, rxStr] of [
			["pages step", pageDatenExcludeStr],
			["deletions step", deleteDatenExcludeStr],
		]) {
			const re = new RegExp(rxStr);
			for (const included of [
				"daten/",
				"daten/index.html",
				"index.html",
				"en/data/index.html",
				".htaccess",
				"sitemap.xml",
				"robots.txt",
			]) {
				assert.equal(re.test(included), false, `${label}: ${rxStr} must keep ${included} included`);
			}
			for (const excluded of [
				"daten/2026-12-21.4/",
				"daten/2026-12-21.4/x.csv",
				"daten/2026-12-21.4/manifest.json",
				"daten/2026-12-21.4/api/v1/budget.json",
				"daten/bevoelkerung/",
				"daten/bevoelkerung/2026-12-21.1/manifest.json",
				"daten/finanzstatistik/",
				"daten/finanzstatistik/2026-12-21.1/api/v1/finance-stats.json",
			]) {
				assert.equal(re.test(excluded), true, `${label}: ${rxStr} must exclude ${excluded}`);
			}
		}
	});

	it("Req 5: scripts/check-live.sh checks all pages, data, headers, sitemap sample, footer links, retries and reports all failures", async () => {
		const checkLiveScript = path.join(repoRoot, "scripts", "check-live.sh");
		const popMeta = JSON.parse(await readFile(path.join(popFixtureApiDir, "v1", "population.json"), "utf8"));
		const fsMeta = JSON.parse(await readFile(path.join(fsFixtureApiDir, "v1", "finance-stats.json"), "utf8"));
		const popLabel = popMeta.release.label;
		const fsLabel = fsMeta.release.label;
		const htaccess = await readFile(path.join(distDir, ".htaccess"), "utf8");
		const cspHeader = extractCspFromHtaccess(htaccess);
		const latestRewrites = parseLatestRewritesFromHtaccess(htaccess);
		assert.ok(cspHeader, "generated .htaccess must contain CSP header");
		assert.equal(latestRewrites.length, 3, "generated .htaccess must carry all 3 /aktuell/ internal rewrite rules");

		const faults = {
			staleDatenLabel: false,
			dropHstsOnRoot: false,
			corsOnRootHtml: false,
			breakPrivacyLink: false,
			dropPrivacyLink: false,
			addBrokenFootProjectLink: false,
			breakSitemapPath: null,
			okOn404: false,
			dropSitemapFromRobots: false,
			transientFailOncePath: null,
			staleCspHashes: false,
			prependWoff2Preload: false,
			redirectLatestBudget: false,
			immutableLatestPop: false,
			staleLatestFsBody: false,
		};
		const transientHit = new Set();
		const requestLog = [];
		const connections = new Set();
		let inFlight = 0;
		let maxInFlight = 0;
		let origin = "";

		const server = http.createServer(async (req, res) => {
			inFlight += 1;
			if (inFlight > maxInFlight) maxInFlight = inFlight;
			try {
				const urlObj = new URL(req.url ?? "/", "http://127.0.0.1");
				const pathname = decodeURIComponent(urlObj.pathname);
				requestLog.push(pathname);
				connections.add(req.socket);

				if (faults.transientFailOncePath === pathname && !transientHit.has(pathname)) {
					transientHit.add(pathname);
					res.writeHead(503, { "content-type": "text/plain; charset=utf-8" });
					res.end("temporary overload");
					return;
				}
				if (faults.breakSitemapPath === pathname) {
					res.writeHead(500, { "content-type": "text/plain; charset=utf-8" });
					res.end("boom");
					return;
				}

				// Mock external footer pages (project, legal notice, privacy, and optional extra foot-project link).
				if (pathname.startsWith("/mock-ext/")) {
					if (
						(faults.breakPrivacyLink && pathname === "/mock-ext/privacy") ||
						(faults.addBrokenFootProjectLink && pathname === "/mock-ext/extra-statement")
					) {
						res.writeHead(404, { "content-type": "text/html; charset=utf-8" });
						res.end("not found");
						return;
					}
					res.writeHead(200, { "content-type": "text/html; charset=utf-8" });
					res.end("<html><body>ok</body></html>");
					return;
				}

				const baseSecurityHeaders = {
					"strict-transport-security": "max-age=31536000",
					"x-content-type-options": "nosniff",
					"referrer-policy": "strict-origin-when-cross-origin",
					"permissions-policy": "camera=(), geolocation=(), microphone=()",
					"content-security-policy": cspHeader,
				};

				const sendResponse = (status, bodyBuf, contentType, extraHeaders = {}) => {
					const headers = {
						...baseSecurityHeaders,
						"content-type": contentType,
						...extraHeaders,
					};
					if (faults.dropHstsOnRoot && pathname === "/") {
						delete headers["strict-transport-security"];
					}
					if (faults.corsOnRootHtml && pathname === "/") {
						headers["access-control-allow-origin"] = "*";
					}
					if (faults.staleCspHashes && pathname === "/") {
						headers["content-security-policy"] = cspHeader.replace(
							/script-src 'self'[^;]+/,
							"script-src 'self' 'sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA='",
						);
					}
					const acceptEnc = String(req.headers["accept-encoding"] ?? "");
					if (acceptEnc.includes("gzip")) {
						const gz = gzipSync(bodyBuf);
						headers["content-encoding"] = "gzip";
						res.writeHead(status, headers);
						res.end(gz);
					} else {
						res.writeHead(status, headers);
						res.end(bodyBuf);
					}
				};

				// Serve an uncompressed binary font preload asset when testing Review 2 F4.
				if (pathname === "/_astro/preload-font.woff2") {
					res.writeHead(200, {
						...baseSecurityHeaders,
						"content-type": "font/woff2",
						"cache-control": "public, max-age=31536000, immutable",
					});
					res.end(Buffer.from("wOF2mockfontbytes"));
					return;
				}

				// Apply generated .htaccess internal rewrites for /daten/.../aktuell/...
				if (faults.redirectLatestBudget && pathname === "/daten/aktuell/manifest.json") {
					res.writeHead(302, { location: `/daten/${releaseLabel}/manifest.json` });
					res.end();
					return;
				}
				const rewrittenPathname = resolveLatestRewrite(pathname, latestRewrites);
				const effectivePathname = rewrittenPathname ?? pathname;
				const isLatestAlias = rewrittenPathname !== null;
				const evaluated200 = evaluateHtaccessHeaders(htaccess, {
					method: req.method ?? "GET",
					requestTarget: pathname,
					requestUri: effectivePathname,
					status: 200,
				});
				const htaccessDataHeaders = {};
				if (evaluated200["cache-control"]) htaccessDataHeaders["cache-control"] = evaluated200["cache-control"];
				if (evaluated200["access-control-allow-origin"]) {
					htaccessDataHeaders["access-control-allow-origin"] = evaluated200["access-control-allow-origin"];
				}

				// Serve frozen release datasets under /daten/<label>/... (and internally rewritten /daten/.../aktuell/...)
				if (effectivePathname === `/daten/${releaseLabel}/manifest.json`) {
					sendResponse(
						200,
						Buffer.from(JSON.stringify({ release: { label: releaseLabel } })),
						"application/json; charset=utf-8",
						htaccessDataHeaders,
					);
					return;
				}
				if (effectivePathname === `/daten/${releaseLabel}/api/v1/budget.json`) {
					const data = await readFile(path.join(fixtureApiDir, "v1", "budget.json"));
					sendResponse(200, data, "application/json; charset=utf-8", htaccessDataHeaders);
					return;
				}
				if (effectivePathname === `/daten/bevoelkerung/${popLabel}/api/v1/population.json`) {
					const data = await readFile(path.join(popFixtureApiDir, "v1", "population.json"));
					sendResponse(200, data, "application/json; charset=utf-8", {
						...htaccessDataHeaders,
						...(isLatestAlias && faults.immutableLatestPop
							? { "cache-control": "public, max-age=31536000, immutable" }
							: {}),
					});
					return;
				}
				if (effectivePathname === `/daten/finanzstatistik/${fsLabel}/api/v1/finance-stats.json`) {
					const data =
						isLatestAlias && faults.staleLatestFsBody
							? Buffer.from('{"stale":true}')
							: await readFile(path.join(fsFixtureApiDir, "v1", "finance-stats.json"));
					sendResponse(200, data, "application/json; charset=utf-8", htaccessDataHeaders);
					return;
				}

				let rel = effectivePathname.replace(/^\/+/, "");
				if (rel === "" || rel.endsWith("/")) rel += "index.html";
				const filePath = path.resolve(distDir, rel);
				if (!filePath.startsWith(path.resolve(distDir))) {
					res.writeHead(403).end();
					return;
				}
				let data;
				try {
					data = await readFile(filePath);
				} catch {
					const fallback404 = await readFile(path.join(distDir, "404.html"));
					sendResponse(faults.okOn404 ? 200 : 404, fallback404, "text/html; charset=utf-8", {
						"cache-control": "no-cache",
					});
					return;
				}

				const ext = path.extname(filePath).toLowerCase();
				const mimeByExt = {
					...MIME_TYPES,
					".xml": "application/xml; charset=utf-8",
					".yaml": "application/yaml; charset=utf-8",
					".csv": "text/csv; charset=utf-8",
				};
				const extraHeaders = {};
				if (evaluated200["cache-control"]) extraHeaders["cache-control"] = evaluated200["cache-control"];
				if (evaluated200["access-control-allow-origin"]) {
					extraHeaders["access-control-allow-origin"] = evaluated200["access-control-allow-origin"];
				}

				let text = null;
				if (pathname === "/sitemap.xml") {
					text = data.toString("utf8").replaceAll(siteOrigin, origin);
				} else if (pathname === "/robots.txt") {
					text = data.toString("utf8").replaceAll(siteOrigin, origin);
					if (faults.dropSitemapFromRobots) {
						text = text.replace(/^Sitemap:.*$/gm, "");
					}
				} else if (ext === ".html") {
					text = data.toString("utf8");
					if (pathname === "/" || pathname === "/en/") {
						text = text
							.replaceAll(externalLinks.privacy.en, `${origin}/mock-ext/privacy`)
							.replaceAll(externalLinks.privacy.de, `${origin}/mock-ext/privacy`)
							.replaceAll(externalLinks.imprint.en, `${origin}/mock-ext/imprint#imprint`)
							.replaceAll(externalLinks.imprint.de, `${origin}/mock-ext/imprint#imprint`)
							.replaceAll(externalLinks.accessibility.en, `${origin}/mock-ext/accessibility`)
							.replaceAll(externalLinks.accessibility.de, `${origin}/mock-ext/accessibility`)
							.replaceAll(externalLinks.feedback.en, `${origin}/mock-ext/feedback`)
							.replaceAll(externalLinks.feedback.de, `${origin}/mock-ext/feedback`)
							.replaceAll(externalLinks.project.en, `${origin}/mock-ext/project`)
							.replaceAll(externalLinks.project.de, `${origin}/mock-ext/project`);
						if (faults.dropPrivacyLink) {
							text = text.replace(/<li[^>]*>\s*<a[^>]*\/mock-ext\/privacy[^>]*>[\s\S]*?<\/a>\s*<\/li>/gi, "");
						}
						if (faults.addBrokenFootProjectLink) {
							text = text.replace(
								/(<ul\s+aria-labelledby="foot-project"[^>]*>)/,
								`$1<li><a href="${origin}/mock-ext/extra-statement">Erklärung</a></li>`,
							);
						}
						if (faults.prependWoff2Preload && pathname === "/") {
							text = text.replace(
								/<head>/i,
								'<head><link rel="preload" href="/_astro/preload-font.woff2" as="font" type="font/woff2" crossorigin>',
							);
						}
					}
					if (faults.staleDatenLabel && pathname === "/daten/") {
						text = text.replaceAll(releaseLabel, "2020-01-01.1");
					}
				}
				sendResponse(
					200,
					text !== null ? Buffer.from(text, "utf8") : data,
					mimeByExt[ext] ?? "application/octet-stream",
					extraHeaders,
				);
			} finally {
				inFlight -= 1;
			}
		});

		await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
		const addr = server.address();
		origin = `http://127.0.0.1:${addr.port}`;

		// Second local server simulating HTTP -> HTTPS 301 redirect.
		const redirectServer = http.createServer((_req, res) => {
			res.writeHead(301, { location: `https://127.0.0.1:${addr.port}/` });
			res.end();
		});
		await new Promise((resolve) => redirectServer.listen(0, "127.0.0.1", resolve));
		const httpRedirectOrigin = `http://127.0.0.1:${redirectServer.address().port}`;

		const runCheckLive = async (args) => {
			const childEnv = {
				...process.env,
				LIVE_CHECK_RETRY_PAUSE: "0",
				LIVE_CHECK_TIMEOUT: "10",
				NO_PROXY: "127.0.0.1,localhost",
				no_proxy: "127.0.0.1,localhost",
			};
			delete childEnv.HTTP_PROXY;
			delete childEnv.http_proxy;
			delete childEnv.HTTPS_PROXY;
			delete childEnv.https_proxy;
			try {
				const { stdout, stderr } = await execFileAsync("bash", [checkLiveScript, ...args], {
					cwd: repoRoot,
					env: childEnv,
				});
				return { code: 0, stdout, stderr };
			} catch (err) {
				return { code: err.code ?? 1, stdout: err.stdout ?? "", stderr: err.stderr ?? "" };
			}
		};

		try {
			// 1. Healthy run with explicit labels + HTTP->HTTPS 301 check + retry on transient 503.
			faults.transientFailOncePath = "/methode/";
			const okRes = await runCheckLive([
				origin,
				"--label",
				releaseLabel,
				"--population",
				popLabel,
				"--finance-stats",
				fsLabel,
				"--http-url",
				httpRedirectOrigin,
			]);
			assert.equal(okRes.code, 0, `check-live.sh failed on healthy local server:\n${okRes.stdout}\n${okRes.stderr}`);
			assert.equal(maxInFlight, 1, "check-live.sh must not send parallel requests");
			assert.equal(transientHit.has("/methode/"), true, "retry test must have hit transient 503 on /methode/");
			assert.ok(requestLog.includes("/mock-ext/project"), "check-live.sh must follow footer project link");
			assert.ok(requestLog.includes("/mock-ext/imprint"), "check-live.sh must follow footer imprint link");
			assert.ok(requestLog.includes("/mock-ext/privacy"), "check-live.sh must follow footer privacy link");
			assert.match(
				okRes.stdout,
				/^\[OK\] +footer link .*\/mock-ext\/accessibility -> 200/m,
				"check-live.sh must follow the footer's accessibility link",
			);
			assert.ok(
				requestLog.length >= 45,
				`expected >= 45 sequential requests (40 sitemap + pages/data/footer), got ${requestLog.length}`,
			);
			assert.ok(
				connections.size <= requestLog.length - 35,
				`the sitemap sample must share one connection: ${connections.size} connections for ${requestLog.length} requests`,
			);

			// 2. Healthy run via --instance reading [portal].site from instance.toml without explicit labels.
			faults.transientFailOncePath = null;
			const instDir = await mkdtemp(path.join(tmpdir(), "hh-live-ok-inst-"));
			const instToml = path.join(instDir, "instance.toml");
			try {
				await writeFile(instToml, `[area]\nars = "999990000000"\n[portal]\nsite = "${origin}"\n`, "utf8");
				const autoRes = await runCheckLive(["--instance", instToml]);
				assert.equal(
					autoRes.code,
					0,
					`check-live.sh --instance failed without explicit labels:\n${autoRes.stdout}\n${autoRes.stderr}`,
				);
			} finally {
				await rm(instDir, { recursive: true, force: true });
			}

			// 3. Multi-failure run: injects 7 simultaneous defects on distinct routes and asserts every [FAIL] line is emitted.
			const sitemapXml = await readFile(path.join(distDir, "sitemap.xml"), "utf8");
			const allLocs = [...sitemapXml.matchAll(/<loc>([^<]+)<\/loc>/g)].map((m) => m[1]);
			assert.ok(allLocs.length >= 2, "expected multiple sitemap entries");
			const lastLoc = allLocs.at(-1);
			assert.ok(lastLoc);
			const lastPath = new URL(lastLoc).pathname;
			assert.ok(
				!["/", "/en/", "/daten/", "/en/data/", "/methode/", `/${newestYear}/`].includes(lastPath),
				`last sitemap entry must not shadow key pages, got ${lastPath}`,
			);
			faults.staleDatenLabel = true;
			faults.dropHstsOnRoot = true;
			faults.corsOnRootHtml = true;
			faults.breakPrivacyLink = true;
			faults.breakSitemapPath = lastPath;
			faults.okOn404 = true;
			faults.dropSitemapFromRobots = true;

			const failRes = await runCheckLive([origin, "--label", releaseLabel]);
			assert.equal(failRes.code, 1, "check-live.sh must exit 1 on defects");
			const failLines = failRes.stderr.split(/\r?\n/).filter((line) => line.startsWith("[FAIL] "));
			assert.ok(
				failLines.length >= 7,
				`expected at least 7 distinct [FAIL] lines, got ${failLines.length}:\n${failLines.join("\n")}`,
			);
			const assertFailLine = (pattern, desc) => {
				assert.ok(
					failLines.some((line) => pattern.test(line)),
					`missing [FAIL] line for ${desc}; got:\n${failLines.join("\n")}`,
				);
			};
			assertFailLine(/^\[FAIL\] Page \/daten\/ carries release label 2020-01-01\.1/, "stale release label on /daten/");
			assertFailLine(/^\[FAIL\] page \/: Strict-Transport-Security /, "missing HSTS on /");
			assertFailLine(/^\[FAIL\] page \/: unexpected Access-Control-Allow-Origin /, "CORS leaked onto / HTML");
			assertFailLine(/^\[FAIL\] footer link .*\/mock-ext\/privacy expected 200, got 404/, "broken privacy footer link");
			assertFailLine(
				/^\[FAIL\] GET \/diesen-pfad-gibt-es-nicht\/ expected 404/,
				"unknown path returning 200 instead of 404",
			);
			assertFailLine(/^\[FAIL\] robots\.txt does not name Sitemap:/, "missing Sitemap line in robots.txt");
			assertFailLine(
				new RegExp(
					`^\\[FAIL\\] sitemap entry .*${lastPath.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")} expected 200, got 500`,
				),
				"failing sitemap sample entry",
			);

			// 4. Stale CSP hash test (F4): serving a CSP whose script-src hashes come from another build must fail.
			faults.staleDatenLabel = false;
			faults.dropHstsOnRoot = false;
			faults.corsOnRootHtml = false;
			faults.breakPrivacyLink = false;
			faults.breakSitemapPath = null;
			faults.okOn404 = false;
			faults.dropSitemapFromRobots = false;
			faults.staleCspHashes = true;

			const staleCspRes = await runCheckLive([origin, "--label", releaseLabel]);
			assert.equal(staleCspRes.code, 1, "check-live.sh must exit 1 when CSP hashes do not match live inline scripts");
			const staleFailLines = staleCspRes.stderr.split(/\r?\n/).filter((line) => line.startsWith("[FAIL] "));
			assert.ok(
				staleFailLines.some((line) => /^\[FAIL\] page \/: Content-Security-Policy .*'sha256-/.test(line)),
				`expected [FAIL] for mismatched inline script hash on /, got:\n${staleFailLines.join("\n")}`,
			);

			// 5. Missing required footer link & arbitrary extra foot-project link (Review 2 F1).
			faults.staleCspHashes = false;
			faults.dropPrivacyLink = true;
			faults.addBrokenFootProjectLink = true;
			const footerRes = await runCheckLive([origin, "--label", releaseLabel]);
			assert.equal(footerRes.code, 1, "check-live.sh must fail when a required footer link is missing or broken");
			const footerFailLines = footerRes.stderr.split(/\r?\n/).filter((line) => line.startsWith("[FAIL] "));
			assert.ok(
				footerFailLines.some((line) => /^\[FAIL\] footer missing privacy link/i.test(line)),
				`expected [FAIL] for missing privacy link in foot-project, got:\n${footerFailLines.join("\n")}`,
			);
			assert.ok(
				footerFailLines.some((line) =>
					/^\[FAIL\] footer link .*\/mock-ext\/extra-statement expected 200, got 404/.test(line),
				),
				`expected [FAIL] for broken extra foot-project link regardless of label, got:\n${footerFailLines.join("\n")}`,
			);
			faults.dropPrivacyLink = false;
			faults.addBrokenFootProjectLink = false;

			// 6. Binary /_astro/ asset preceding CSS in <head> (Review 2 F4): must still pass.
			faults.prependWoff2Preload = true;
			const woffRes = await runCheckLive([origin, "--label", releaseLabel]);
			assert.equal(
				woffRes.code,
				0,
				`check-live.sh must not fail when an uncompressed .woff2 preload precedes CSS:\n${woffRes.stdout}\n${woffRes.stderr}`,
			);
			faults.prependWoff2Preload = false;

			// 7. Fault injection on fixed /aktuell/ aliases: redirect, immutable cache, and body mismatch must all fail.
			faults.redirectLatestBudget = true;
			faults.immutableLatestPop = true;
			faults.staleLatestFsBody = true;
			const latestFaultRes = await runCheckLive([
				origin,
				"--label",
				releaseLabel,
				"--population",
				popLabel,
				"--finance-stats",
				fsLabel,
			]);
			assert.equal(
				latestFaultRes.code,
				1,
				"check-live.sh must fail when /aktuell/ aliases redirect, cache immutable, or mismatch",
			);
			const latestFailLines = latestFaultRes.stderr.split(/\r?\n/).filter((line) => line.startsWith("[FAIL] "));
			assert.ok(
				latestFailLines.some((line) => /GET \/daten\/aktuell\/manifest\.json expected 200.*got 302/.test(line)),
				`expected [FAIL] for redirect on /daten/aktuell/manifest.json, got:\n${latestFailLines.join("\n")}`,
			);
			assert.ok(
				latestFailLines.some((line) =>
					/\/daten\/bevoelkerung\/aktuell\/api\/v1\/population\.json: Cache-Control expected short/.test(line),
				),
				`expected [FAIL] for immutable cache on population /aktuell/, got:\n${latestFailLines.join("\n")}`,
			);
			assert.ok(
				latestFailLines.some((line) =>
					/\/daten\/finanzstatistik\/aktuell\/api\/v1\/finance-stats\.json: body differs/.test(line),
				),
				`expected [FAIL] for body mismatch on finance-stats /aktuell/, got:\n${latestFailLines.join("\n")}`,
			);
			faults.redirectLatestBudget = false;
			faults.immutableLatestPop = false;
			faults.staleLatestFsBody = false;
		} finally {
			await new Promise((resolve) => server.close(resolve));
			await new Promise((resolve) => redirectServer.close(resolve));
		}
	});

	it("Req 5 & 6: haushalt.yml calls check-live.sh and live.yml schedules a daily pinned check", async () => {
		const haushaltYml = await readFile(path.join(repoRoot, ".github", "workflows", "haushalt.yml"), "utf8");
		assert.match(haushaltYml, /scripts\/check-live\.sh/, "haushalt.yml smoke test must call scripts/check-live.sh");
		assert.doesNotMatch(
			haushaltYml,
			/diesen-pfad-gibt-es-nicht/,
			"haushalt.yml must replace the old inline smoke test with scripts/check-live.sh",
		);

		const liveYmlText = await readFile(path.join(repoRoot, ".github", "workflows", "live.yml"), "utf8");
		const liveDoc = YAML.parse(liveYmlText);
		assert.ok(liveDoc?.on?.schedule, "live.yml must have a schedule trigger");
		assert.ok("workflow_dispatch" in (liveDoc?.on ?? {}), "live.yml must support workflow_dispatch");
		const cronExpr = liveDoc.on.schedule[0]?.cron;
		assert.match(cronExpr, /^(\d+)\s+\d+\s+\*\s+\*\s+\*$/, `expected daily cron, got ${cronExpr}`);
		const minute = Number.parseInt(cronExpr.split(/\s+/)[0], 10);
		assert.equal(minute % 2, 1, `daily cron minute must be odd, got ${minute}`);
		assert.deepEqual(liveDoc.permissions, { contents: "read" });

		const jobs = Object.values(liveDoc.jobs ?? {});
		assert.equal(jobs.length, 1);
		assert.equal(jobs[0]["timeout-minutes"], 10);
		const steps = jobs[0].steps ?? [];
		for (const step of steps) {
			if (step.uses) {
				assert.match(step.uses, /@[0-9a-f]{40}$/, `action must be pinned by full commit SHA: ${step.uses}`);
			}
		}
		assert.ok(
			steps.some(
				(step) =>
					typeof step.run === "string" &&
					step.run.includes("scripts/resolve-instance.sh --file") &&
					step.run.includes("scripts/check-live.sh --instance") &&
					step.env?.INSTANCE === "${{ vars.INSTANCE }}",
			),
			"live.yml must resolve the instance via scripts/resolve-instance.sh and pass it to scripts/check-live.sh",
		);
		assert.doesNotMatch(
			liveYmlText,
			/haushalt\.malenter\.de|instances\/malente/,
			"live.yml must resolve the instance dynamically and read the live address from instance.toml",
		);
		assert.match(
			haushaltYml,
			/scripts\/resolve-instance\.sh --file/,
			"haushalt.yml smoke test must resolve the instance via scripts/resolve-instance.sh",
		);
		assert.doesNotMatch(
			haushaltYml,
			/haushalt\.malenter\.de|instances\/malente/,
			"haushalt.yml must not hardcode the portal domain or instance folder",
		);

		// Verify scripts/check-live.sh --instance resolves [portal].site and fails loudly when missing.
		const checkLiveScript = path.join(repoRoot, "scripts", "check-live.sh");
		const instTmp = await mkdtemp(path.join(tmpdir(), "hh-live-inst-"));
		try {
			const missingSiteToml = path.join(instTmp, "missing-site.toml");
			await writeFile(missingSiteToml, '[area]\nars = "999990000000"\n[portal]\nproject_name = "Test"\n', "utf8");
			const missingRes = await execFileAsync("bash", [checkLiveScript, "--instance", missingSiteToml], {
				timeout: patience(60_000),
			}).then(
				(r) => ({ code: 0, stdout: r.stdout, stderr: r.stderr }),
				(err) => ({ code: err.code ?? 1, stdout: err.stdout ?? "", stderr: err.stderr ?? "" }),
			);
			assert.equal(missingRes.code, 2, "check-live.sh --instance must exit 2 when portal.site is missing");
			assert.match(missingRes.stderr, /portal\.site/, "error output must name missing portal.site");
		} finally {
			await rm(instTmp, { recursive: true, force: true });
		}
	});

	it("Req 5 (F2): TLS certificate check enforces timeout, retries 3 times, and validates 14-day expiry", async () => {
		const checkLiveScript = path.join(repoRoot, "scripts", "check-live.sh");
		const makeCleanEnv = (timeoutSec) => {
			const childEnv = {
				...process.env,
				LIVE_CHECK_RETRY_PAUSE: "0",
				LIVE_CHECK_TIMEOUT: String(timeoutSec),
				NO_PROXY: "127.0.0.1,localhost",
				no_proxy: "127.0.0.1,localhost",
			};
			delete childEnv.HTTP_PROXY;
			delete childEnv.http_proxy;
			delete childEnv.HTTPS_PROXY;
			delete childEnv.https_proxy;
			return childEnv;
		};

		// 1. Stalling TCP listener: accepts connections and never sends TLS ServerHello.
		// Without timeout+retry on openssl s_client, check-live.sh hangs until killed.
		const sockets = new Set();
		let connections = 0;
		const stallServer = net.createServer((socket) => {
			connections += 1;
			sockets.add(socket);
			socket.on("close", () => sockets.delete(socket));
			socket.on("error", () => {});
		});
		await new Promise((resolve) => stallServer.listen(0, "127.0.0.1", resolve));
		const stallPort = stallServer.address().port;

		try {
			let res;
			try {
				const { stdout, stderr } = await execFileAsync("bash", [checkLiveScript, `https://127.0.0.1:${stallPort}`], {
					cwd: repoRoot,
					env: makeCleanEnv("0.15"),
					// Only tells a hang from an end: 45 attempts of 0.15 s need 7 s on an idle machine.
					timeout: patience(60_000),
				});
				res = { code: 0, killed: false, stdout, stderr };
			} catch (err) {
				res = {
					code: err.code ?? 1,
					killed: Boolean(err.killed),
					stdout: err.stdout ?? "",
					stderr: err.stderr ?? "",
				};
			}
			assert.equal(res.killed, false, "check-live.sh must time out TLS check instead of hanging");
			assert.equal(res.code, 1);
			assert.match(res.stdout, /=== Summary:/, "check-live.sh must print summary after TLS timeout");
			assert.match(
				res.stderr,
				new RegExp(`^\\[FAIL\\] Could not retrieve TLS certificate from 127\\.0\\.0\\.1:${stallPort}$`, "m"),
			);
			// 14 fetch_url checks * 3 attempts (42) + 3 TLS cert attempts = 45 connections.
			assert.equal(
				connections,
				45,
				`expected 42 HTTP/HTTPS curl attempts + 3 TLS cert attempts (= 45), got ${connections}`,
			);
		} finally {
			for (const s of sockets) s.destroy();
			await new Promise((resolve) => stallServer.close(resolve));
		}

		// 2. Real local TLS servers with 5-day (too short) and 30-day (valid) self-signed certificates.
		const certDir = await mkdtemp(path.join(astroCache, "live-harden-tls-"));
		const genCert = async (name, days) => {
			const keyPath = path.join(certDir, `${name}.key`);
			const certPath = path.join(certDir, `${name}.crt`);
			await execFileAsync("openssl", [
				"req",
				"-x509",
				"-newkey",
				"rsa:2048",
				"-nodes",
				"-keyout",
				keyPath,
				"-out",
				certPath,
				"-days",
				String(days),
				"-subj",
				"/CN=127.0.0.1",
			]);
			return { key: await readFile(keyPath), cert: await readFile(certPath) };
		};
		try {
			const [shortCert, longCert] = await Promise.all([genCert("short", 5), genCert("long", 30)]);
			for (const [label, creds, expectedStream, expectedPattern] of [
				["5-day cert", shortCert, "stderr", /^\[FAIL\] TLS certificate for 127\.0\.0\.1 expires in less than 14 days/m],
				["30-day cert", longCert, "stdout", /^\[OK\]\s+TLS certificate valid >= 14 days/m],
			]) {
				const tlsServer = tls.createServer(creds, (socket) => {
					socket.on("error", () => {});
					socket.end();
				});
				await new Promise((resolve) => tlsServer.listen(0, "127.0.0.1", resolve));
				const tlsPort = tlsServer.address().port;
				try {
					let out;
					try {
						const { stdout, stderr } = await execFileAsync("bash", [checkLiveScript, `https://127.0.0.1:${tlsPort}`], {
							cwd: repoRoot,
							env: makeCleanEnv("1"),
							timeout: patience(60_000),
						});
						out = { killed: false, stdout, stderr };
					} catch (err) {
						out = { killed: Boolean(err.killed), stdout: err.stdout ?? "", stderr: err.stderr ?? "" };
					}
					assert.equal(out.killed, false, `${label}: check-live.sh must not hang`);
					assert.match(out[expectedStream], expectedPattern, `${label}: unexpected TLS cert result`);
				} finally {
					await new Promise((resolve) => tlsServer.close(resolve));
				}
			}
		} finally {
			await rm(certDir, { recursive: true, force: true });
		}
	});

	it("Req 5 (Review 2 F3): overall time budget caps worst-case runtime below workflow timeout and still prints summary", async () => {
		const checkLiveScript = path.join(repoRoot, "scripts", "check-live.sh");
		const scriptSrc = await readFile(checkLiveScript, "utf8");
		const liveDoc = YAML.parse(await readFile(path.join(repoRoot, ".github", "workflows", "live.yml"), "utf8"));
		const jobTimeoutSec = Object.values(liveDoc.jobs)[0]["timeout-minutes"] * 60;
		const defaultBudgetMatch = scriptSrc.match(/LIVE_CHECK_MAX_DURATION:-(\d+)/);
		assert.ok(defaultBudgetMatch, "check-live.sh must define a default LIVE_CHECK_MAX_DURATION overall budget");
		const defaultBudget = Number.parseInt(defaultBudgetMatch[1], 10);
		assert.ok(
			defaultBudget > 0 && defaultBudget < jobTimeoutSec,
			`default overall time budget (${defaultBudget}s) must stay strictly below live.yml timeout (${jobTimeoutSec}s)`,
		);

		const sockets = new Set();
		const stallServer = net.createServer((socket) => {
			sockets.add(socket);
			socket.on("close", () => sockets.delete(socket));
			socket.on("error", () => {});
		});
		await new Promise((resolve) => stallServer.listen(0, "127.0.0.1", resolve));
		const stallPort = stallServer.address().port;

		const childEnv = {
			...process.env,
			LIVE_CHECK_TIMEOUT: "5",
			LIVE_CHECK_RETRY_PAUSE: "0",
			LIVE_CHECK_MAX_DURATION: "2",
			NO_PROXY: "127.0.0.1,localhost",
			no_proxy: "127.0.0.1,localhost",
		};
		delete childEnv.HTTP_PROXY;
		delete childEnv.http_proxy;
		delete childEnv.HTTPS_PROXY;
		delete childEnv.https_proxy;

		try {
			let res;
			try {
				const { stdout, stderr } = await execFileAsync("bash", [checkLiveScript, `https://127.0.0.1:${stallPort}`], {
					cwd: repoRoot,
					env: childEnv,
					timeout: patience(60_000),
				});
				res = { code: 0, killed: false, stdout, stderr };
			} catch (err) {
				res = {
					code: err.code ?? 1,
					killed: Boolean(err.killed),
					stdout: err.stdout ?? "",
					stderr: err.stderr ?? "",
				};
			}
			assert.equal(
				res.killed,
				false,
				"check-live.sh must stop at LIVE_CHECK_MAX_DURATION instead of running past budget",
			);
			assert.equal(res.code, 1);
			assert.match(res.stdout, /=== Summary:/, "check-live.sh must still print summary after hitting overall budget");
			assert.match(res.stderr, /^\[FAIL\] Overall time budget \(2s\) exceeded/m);
		} finally {
			for (const s of sockets) s.destroy();
			await new Promise((resolve) => stallServer.close(resolve));
		}
	});

	it("check-live.sh waits out a host that gives no answer for a moment", async () => {
		const checkLiveScript = path.join(repoRoot, "scripts", "check-live.sh");
		const probe = net.createServer();
		await new Promise((resolve) => probe.listen(0, "127.0.0.1", resolve));
		const { port } = probe.address();
		await new Promise((resolve) => probe.close(resolve));

		const server = http.createServer((req, res) => {
			res.writeHead(req.url === "/" ? 200 : 404, { "content-type": "text/html" });
			res.end("<html></html>");
		});
		// Still silent after the first wait (1 s) and for some time more; the second one lasts 6 s.
		const opening = setTimeout(() => server.listen(port, "127.0.0.1"), 3500);
		try {
			const { stdout } = await execFileAsync("bash", [checkLiveScript, `http://127.0.0.1:${port}`], {
				cwd: repoRoot,
				env: {
					...process.env,
					LIVE_CHECK_RETRY_PAUSE: "0.1",
					LIVE_CHECK_TIMEOUT: "2",
					LIVE_CHECK_MAX_DURATION: "12",
					NO_PROXY: "127.0.0.1",
					no_proxy: "127.0.0.1",
				},
			}).catch((err) => err);
			assert.match(stdout, /^\[OK\] {3}GET \/ -> 200$/m);
		} finally {
			clearTimeout(opening);
			server.closeAllConnections();
			await new Promise((resolve) => server.close(resolve));
		}
	});
});
