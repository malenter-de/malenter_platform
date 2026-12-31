// Built-site tests for server rules (.htaccess), sitemap.xml, robots.txt,
// release metadata placement, and mandatory imprint/privacy footer links.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { parse as parseToml } from "smol-toml";
import {
	buildRobotsTxt,
	buildSitemapXml,
	buildWahlenRouteRedirects,
	extractInlineScriptHashes,
	inspectPageHead,
} from "../scripts/live-build.mjs";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";

async function listDistFiles(dir, base = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const out = [];
	for (const ent of entries) {
		const full = path.join(dir, ent.name);
		if (ent.isDirectory()) out.push(...(await listDistFiles(full, base)));
		else if (ent.isFile()) out.push(path.relative(base, full).split(path.sep).join("/"));
	}
	return out.sort();
}

test("dist/.htaccess enforces HTTPS 301, 404, hidden manifest, no indexes, .ics MIME, cache, security headers, and CSP hashes", async () => {
	const distDir = ensureFixtureDist();
	const htaccess = await readFile(path.join(distDir, ".htaccess"), "utf8");
	const inst = parseToml(await readFile(path.join(pkgRoot, "tests/fixture/instance.toml"), "utf8"));
	const siteUrl = new URL(String(inst.portals.wahlen.site));

	assert.match(htaccess, /^Options -Indexes$/m);
	assert.match(htaccess, /^ErrorDocument 404 \/404\.html$/m);
	assert.match(htaccess, /RewriteRule \^\\\.\(\?:deploy-manifest\\\.json\|portal-id\)\$ - \[F,L\]/);
	const portalId = await readFile(path.join(distDir, ".portal-id"), "utf8");
	assert.equal(portalId, "wahlen\n", "dist/.portal-id must identify the elections portal");
	assert.match(htaccess, /RewriteCond %\{SERVER_PORT\} !=443 \[OR\]/);
	assert.ok(
		htaccess.includes(`RewriteCond %{HTTP_HOST} !^${siteUrl.host.replaceAll(".", "\\.")}$ [NC]`),
		"Missing canonical HTTP_HOST RewriteCond from instance",
	);
	assert.ok(
		htaccess.includes(`RewriteRule ^(.*)$ https://${siteUrl.host}/$1 [R=301,L]`),
		"Missing 301 HTTPS RewriteRule keeping path and query",
	);

	// Retired turnout & single-year history routes redirect cleanly (NE preserves # fragments).
	assert.ok(
		htaccess.includes("RewriteRule ^wahlbeteiligung/?$ /verlauf/wahlbeteiligung/ [R=301,L]"),
		"Missing 301 redirect /wahlbeteiligung/ -> /verlauf/wahlbeteiligung/",
	);
	assert.ok(
		htaccess.includes("RewriteRule ^en/turnout/?$ /en/history/turnout/ [R=301,L]"),
		"Missing 301 redirect /en/turnout/ -> /en/history/turnout/",
	);
	assert.ok(
		htaccess.includes(
			"RewriteRule ^verlauf/bundestag/(?!(?:erststimme|zweitstimme|ergebnis)/?$)([a-z0-9-]+)/?$ /verlauf/bundestag/#alle-$1 [R=301,NE,L]",
		),
		"Missing 301 NE redirect for /verlauf/bundestag/<year>/",
	);
	assert.ok(
		htaccess.includes(
			"RewriteRule ^verlauf/bundestag/(erststimme|zweitstimme|ergebnis)/([a-z0-9-]+)/?$ /verlauf/bundestag/$1/#alle-$2 [R=301,NE,L]",
		),
		"Missing 301 NE redirect for /verlauf/bundestag/<contest>/<year>/",
	);
	assert.ok(
		htaccess.includes(
			"RewriteRule ^en/history/federal/(?!(?:first-vote|second-vote|result)/?$)([a-z0-9-]+)/?$ /en/history/federal/#all-$1 [R=301,NE,L]",
		),
		"Missing 301 NE redirect for /en/history/federal/<year>/",
	);
	assert.ok(
		htaccess.includes(
			"RewriteRule ^en/history/federal/(first-vote|second-vote|result)/([a-z0-9-]+)/?$ /en/history/federal/$1/#all-$2 [R=301,NE,L]",
		),
		"Missing 301 NE redirect for /en/history/federal/<contest>/<year>/",
	);

	// MIME, cache, and CORS rules (including .yaml, /llms.txt, and /daten/wahlen/<label>/).
	assert.match(htaccess, /AddDefaultCharset utf-8/i);
	assert.match(htaccess, /AddType "text\/calendar; charset=utf-8" \.ics/);
	assert.match(htaccess, /AddType "application\/yaml; charset=utf-8" \.yaml/);
	assert.match(htaccess, /<FilesMatch "\\\.\(html\|xml\|txt\|ics\)\$">[\s\S]*?Header set Cache-Control "no-cache"/);
	assert.match(htaccess, /<FilesMatch "\\\.ya\?ml\$">[\s\S]*?Header set Cache-Control "no-cache"/);
	assert.match(
		htaccess,
		/<If "%\{REQUEST_URI\} =~ m#\^\/_astro\/#">[\s\S]*?Header set Cache-Control "public, max-age=31536000, immutable"/,
	);
	assert.match(
		htaccess,
		/<If "%\{REQUEST_URI\} =~ m#\^\/daten\/wahlen\/\[0-9\]\{4\}-\[0-9\]\{2\}-\[0-9\]\{2\}\\\.\[0-9\]\+\/#">[\s\S]*?Header set Cache-Control "public, max-age=31536000, immutable"/,
	);
	assert.ok(
		htaccess.includes(
			'<If "%{REQUEST_URI} =~ m#^/(?:openapi\\.yaml|llms\\.txt|en/llms\\.txt)$#">\n\t\tHeader set Access-Control-Allow-Origin "*"\n\t</If>',
		),
		"Missing CORS * rule for /openapi.yaml and /llms.txt",
	);
	assert.ok(
		htaccess.includes(
			'<If "%{REQUEST_URI} =~ m#^/daten/wahlen/.+# && %{REQUEST_URI} !~ m#(?:/|\\.html)$#">\n\t\tHeader set Access-Control-Allow-Origin "*"\n\t</If>',
		),
		"Missing CORS * rule for /daten/wahlen/ release files",
	);

	// L4 (Review 1) & Req 5: Evaluate parsed .htaccess MIME, Cache-Control, and CORS directives against concrete URLs.
	const latestRule = htaccess.match(
		/^[\t ]*RewriteRule\s+\^daten\/wahlen\/aktuell\/\(\.\+\)\$\s+(\/daten\/wahlen\/[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+\/)\$1\s+\[E=latest:1,L\]$/m,
	);
	assert.ok(latestRule, "Missing internal RewriteRule for /daten/wahlen/aktuell/");
	const evaluateHtaccess = (inputUri) => {
		const isLatest = inputUri.startsWith("/daten/wahlen/aktuell/");
		const uri = isLatest ? `${latestRule[1]}${inputUri.slice("/daten/wahlen/aktuell/".length)}` : inputUri;
		const env = isLatest ? { REDIRECT_latest: "1" } : {};
		const headers = {};
		let mime = null;
		for (const m of htaccess.matchAll(/^[\t ]*AddType\s+"([^"]+)"\s+(\.\w+)/gm)) {
			if (uri.toLowerCase().endsWith(m[2].toLowerCase())) mime = m[1];
		}
		const blockRe = /<FilesMatch\s+"([^"]+)">([\s\S]*?)<\/FilesMatch>|<If\s+"([^"]+)">([\s\S]*?)<\/If>/g;
		for (const m of htaccess.matchAll(blockRe)) {
			let matched = false;
			let body = "";
			if (m[1]) {
				const basename = uri.split("/").pop() ?? "";
				matched = new RegExp(m[1]).test(basename);
				body = m[2];
			} else if (m[3]) {
				const clauses = m[3].split(/\s*&&\s*/);
				matched = clauses.every((clause) => {
					const pos = clause.match(/%\{REQUEST_URI\}\s*=~\s*m#([^#]+)#/);
					if (pos) return new RegExp(pos[1]).test(uri);
					const neg = clause.match(/%\{REQUEST_URI\}\s*!~\s*m#([^#]+)#/);
					if (neg) return !new RegExp(neg[1]).test(uri);
					const envEq = clause.match(/reqenv\('([A-Za-z0-9_]+)'\)\s*==\s*'([^']*)'/);
					if (envEq) return (env[envEq[1]] ?? "") === envEq[2];
					throw new Error(`Unsupported .htaccess <If> clause: ${clause}`);
				});
				body = m[4];
			}
			if (matched) {
				for (const h of body.matchAll(/Header\s+(?:always\s+)?set\s+([A-Za-z0-9-]+)\s+"([^"]+)"/g)) {
					headers[h[1]] = h[2];
				}
			}
		}
		return { mime, headers };
	};

	const latestApi = evaluateHtaccess("/daten/wahlen/aktuell/api/v1/elections.json");
	assert.equal(latestApi.headers["Cache-Control"], "public, max-age=300", "/daten/wahlen/aktuell/ Cache-Control");
	assert.equal(latestApi.headers["Access-Control-Allow-Origin"], "*", "/daten/wahlen/aktuell/ CORS");

	const openapi = evaluateHtaccess("/openapi.yaml");
	assert.equal(openapi.mime, "application/yaml; charset=utf-8");
	assert.equal(openapi.headers["Cache-Control"], "no-cache");
	assert.equal(openapi.headers["Access-Control-Allow-Origin"], "*");

	for (const llmsUri of ["/llms.txt", "/en/llms.txt"]) {
		const r = evaluateHtaccess(llmsUri);
		assert.equal(r.headers["Cache-Control"], "no-cache", `${llmsUri} Cache-Control`);
		assert.equal(r.headers["Access-Control-Allow-Origin"], "*", `${llmsUri} CORS`);
	}

	for (const relUri of [
		"/daten/wahlen/2026-03-01.1/votes.csv",
		"/daten/wahlen/2026-03-01.1/api/v1/elections.json",
		"/daten/wahlen/2026-03-01.1/LICENSE.txt",
	]) {
		const r = evaluateHtaccess(relUri);
		assert.equal(r.headers["Cache-Control"], "public, max-age=31536000, immutable", `${relUri} Cache-Control`);
		assert.equal(r.headers["Access-Control-Allow-Origin"], "*", `${relUri} CORS`);
	}

	for (const htmlUri of ["/index.html", "/daten/index.html", "/daten/wahlen/2026-03-01.1/index.html"]) {
		const r = evaluateHtaccess(htmlUri);
		assert.equal(r.headers["Access-Control-Allow-Origin"], undefined, `${htmlUri} must not emit wildcard CORS`);
	}
	assert.equal(evaluateHtaccess("/daten/index.html").headers["Cache-Control"], "no-cache");

	// Security headers matching budget portal.
	assert.match(htaccess, /Header always set Strict-Transport-Security "max-age=31536000"/);
	assert.doesNotMatch(htaccess, /includeSubDomains|preload/i);
	assert.match(htaccess, /Header always set X-Content-Type-Options "nosniff"/);
	assert.match(htaccess, /Header always set Referrer-Policy "strict-origin-when-cross-origin"/);
	assert.match(htaccess, /Header always set Permissions-Policy "camera=\(\), geolocation=\(\), microphone=\(\)"/);

	// Tight CSP with exact SHA-256 hashes of all built executable inline scripts.
	const csp = htaccess.match(/Header always set Content-Security-Policy "([^"]+)"/)?.[1] ?? "";
	assert.ok(csp.length > 0, "Missing Content-Security-Policy header");
	const htmlFiles = (await listDistFiles(distDir)).filter((f) => f.endsWith(".html"));
	const expectedHashes = new Set();
	for (const rel of htmlFiles) {
		for (const h of extractInlineScriptHashes(await readFile(path.join(distDir, rel), "utf8"))) {
			expectedHashes.add(h);
		}
	}
	assert.ok(expectedHashes.size >= 1, "Expected at least one inline script hash (ThemeScript)");
	const sortedHashes = [...expectedHashes].sort();
	assert.ok(csp.includes("default-src 'self'"));
	assert.ok(csp.includes(`script-src 'self' ${sortedHashes.join(" ")}`), `CSP script-src mismatch: ${csp}`);
	assert.ok(!csp.includes("script-src 'self' 'unsafe-inline'"));
	assert.ok(csp.includes("connect-src 'none'"));
	assert.ok(csp.includes("object-src 'none'"));
	assert.ok(csp.includes("form-action 'none'"));
	assert.ok(csp.includes("frame-ancestors 'none'"));
});

test("dist/sitemap.xml and dist/robots.txt list every DE/EN page with counterparts from instance origin", async () => {
	const distDir = ensureFixtureDist();
	const inst = parseToml(await readFile(path.join(pkgRoot, "tests/fixture/instance.toml"), "utf8"));
	const siteOrigin = new URL(String(inst.portals.wahlen.site)).origin;

	const robots = await readFile(path.join(distDir, "robots.txt"), "utf8");
	assert.match(robots, /^User-agent: \*$/m);
	assert.match(robots, /^Allow: \/$/m);
	assert.match(robots, new RegExp(`^Sitemap: ${siteOrigin.replaceAll(".", "\\.")}/sitemap\\.xml$`, "m"));

	const sitemap = await readFile(path.join(distDir, "sitemap.xml"), "utf8");
	assert.match(sitemap, /^<\?xml version="1\.0" encoding="UTF-8"\?>/);
	const urlBlocks = [...sitemap.matchAll(/<url>([\s\S]*?)<\/url>/g)].map((m) => m[1]);
	assert.ok(urlBlocks.length >= 20, `Expected >= 20 sitemap entries, got ${urlBlocks.length}`);

	const byLoc = new Map();
	const locs = [];
	for (const block of urlBlocks) {
		const loc = block.match(/<loc>([^<]+)<\/loc>/)?.[1] ?? "";
		const lastmod = block.match(/<lastmod>([^<]+)<\/lastmod>/)?.[1] ?? "";
		assert.ok(loc.startsWith(`${siteOrigin}/`), `Unexpected sitemap origin: ${loc}`);
		assert.equal(lastmod, "2026-03-01", `${loc}: lastmod must match release date`);
		const alts = new Map(
			[...block.matchAll(/<xhtml:link rel="alternate" hreflang="([^"]+)" href="([^"]+)" \/>/g)].map((m) => [
				m[1],
				m[2],
			]),
		);
		assert.ok(alts.has("de") && alts.has("en") && alts.has("x-default"), `${loc}: missing hreflang alternates`);
		locs.push(loc);
		byLoc.set(loc, alts);
	}
	assert.deepEqual(locs, [...locs].sort(), "sitemap.xml URLs must be sorted deterministically");
	assert.equal(byLoc.has(`${siteOrigin}/404.html`), false, "404.html must stay out of sitemap.xml");

	// Every DE page's EN counterpart exists in sitemap.xml and vice versa.
	for (const [loc, alts] of byLoc.entries()) {
		const deUrl = alts.get("de");
		const enUrl = alts.get("en");
		assert.ok(byLoc.has(deUrl), `${loc}: DE counterpart ${deUrl} missing from sitemap.xml`);
		assert.ok(byLoc.has(enUrl), `${loc}: EN counterpart ${enUrl} missing from sitemap.xml`);
	}

	// Only start pages (`/` and `/en/`) carry <meta name="data-release">, and sitemap matches all indexable HTML pages 1-to-1.
	const htmlFiles = (await listDistFiles(distDir)).filter((f) => f.endsWith(".html"));
	const indexableHtmlFiles = htmlFiles.filter((f) => f !== "404.html");
	assert.equal(
		byLoc.size,
		indexableHtmlFiles.length,
		`sitemap.xml URL count (${byLoc.size}) must equal built indexable HTML pages (${indexableHtmlFiles.length})`,
	);
	for (const rel of htmlFiles) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const hasMeta = /<meta name="data-release" content="2026-03-01\.1"/.test(html);
		if (rel === "index.html" || rel === "en/index.html") {
			assert.equal(hasMeta, true, `${rel} must carry <meta name="data-release" content="2026-03-01.1">`);
		} else {
			assert.equal(hasMeta, false, `${rel} must not embed data-release meta`);
		}
	}

	// Unit limits check on sitemap/robots helpers.
	assert.throws(
		() =>
			buildSitemapXml(
				[
					{ loc: "https://a.example/", alternates: [] },
					{ loc: "https://a.example/b/", alternates: [] },
				],
				"2026-03-01",
				{ maxUrls: 1 },
			),
		/exceeds limit/,
	);
	assert.throws(
		() => buildSitemapXml([{ loc: "https://a.example/", alternates: [] }], "2026-03-01", { maxBytes: 40 }),
		/exceeds limit/,
	);
	assert.equal(
		inspectPageHead(
			'<html><head><meta name="robots" content="noindex"><link rel="canonical" href="https://a.example/"></head></html>',
			"https://a.example/",
		).indexable,
		false,
	);
	assert.equal(
		buildRobotsTxt("User-agent: *\nAllow: /\n", "https://portal.example"),
		"User-agent: *\nAllow: /\nSitemap: https://portal.example/sitemap.xml\n",
	);
});

test("footer links to instance imprint & privacy on every page in both languages, and build fails when either is missing", async () => {
	const distDir = ensureFixtureDist();
	const instRaw = await readFile(path.join(pkgRoot, "tests/fixture/instance.toml"), "utf8");
	const inst = parseToml(instRaw);
	const htmlFiles = (await listDistFiles(distDir)).filter((f) => f.endsWith(".html"));

	for (const rel of htmlFiles) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const footer = html.match(/<footer\b[\s\S]*?<\/footer>/i)?.[0] ?? "";
		const lang = rel.startsWith("en/") ? "en" : "de";
		const wantImprint = String(inst.portal.imprint[lang]);
		const wantPrivacy = String(inst.portal.privacy[lang]);
		assert.ok(footer.includes(`href="${wantImprint}"`), `${rel}: footer missing ${lang} imprint ${wantImprint}`);
		assert.ok(footer.includes(`href="${wantPrivacy}"`), `${rel}: footer missing ${lang} privacy ${wantPrivacy}`);
	}

	// Removing any imprint or privacy URL from instance.toml must stop the build loudly.
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const missingCases = [
		["imprint.de", (s) => s.replace(/(\[portal\.imprint\][\s\S]*?)de = "[^"]+"\n/, "$1"), /portal\.imprint\.de/],
		["imprint.en", (s) => s.replace(/(\[portal\.imprint\][\s\S]*?)en = "[^"]+"\n/, "$1"), /portal\.imprint\.en/],
		["privacy.de", (s) => s.replace(/(\[portal\.privacy\][\s\S]*?)de = "[^"]+"\n/, "$1"), /portal\.privacy\.de/],
		["privacy.en", (s) => s.replace(/(\[portal\.privacy\][\s\S]*?)en = "[^"]+"\n/, "$1"), /portal\.privacy\.en/],
	];

	for (const [label, mutate, expectedErr] of missingCases) {
		const tmpBase = await mkdtemp(path.join(astroCache, `test-legal-${label}-`));
		const apiDir = path.join(tmpBase, "api");
		const outDir = path.join(tmpBase, "dist");
		const instFile = path.join(tmpBase, "instance.toml");
		try {
			await cp(fixtureApiDir, apiDir, { recursive: true });
			const mutated = mutate(instRaw);
			assert.notEqual(mutated, instRaw, `Mutation for ${label} did not change instance.toml`);
			await writeFile(instFile, mutated, "utf8");
			const res = runWahlenBuild(apiDir, outDir, { WAHLEN_INSTANCE_FILE: instFile });
			assert.notEqual(res.status, 0, `Build must fail when ${label} is missing`);
			assert.match(`${res.stdout}\n${res.stderr}`, expectedErr, `Failure for missing ${label} must name the field`);
		} finally {
			await rm(tmpBase, { recursive: true, force: true });
		}
	}
});

test("review_1 M6: route redirects match same-year slug tokens (e.g. -stichwahl) without intercepting live contest routes", () => {
	const rules = buildWahlenRouteRedirects({
		publishedKinds: ["federal", "mayor"],
		latestKind: "federal",
	});
	const parsed = rules
		.map((line) => line.match(/^RewriteRule\s+(\S+)\s+(\S+)\s+\[([^\]]+)\]$/))
		.filter(Boolean)
		.map((m) => ({ re: new RegExp(m[1]), target: m[2], flags: m[3] }));

	const resolve = (reqPath) => {
		const rel = reqPath.replace(/^\/+/, "");
		for (const rule of parsed) {
			const match = rel.match(rule.re);
			if (match) {
				const dest = rule.target.replace(/\$(\d+)/g, (_, idx) => match[Number(idx)] ?? "");
				return { dest, flags: rule.flags };
			}
		}
		return null;
	};

	assert.deepEqual(resolve("/verlauf/buergermeister/buergermeisterwahl-2016-stichwahl/"), {
		dest: "/verlauf/buergermeister/#alle-buergermeisterwahl-2016-stichwahl",
		flags: "R=301,NE,L",
	});
	assert.deepEqual(resolve("/en/history/mayor/buergermeisterwahl-2016-stichwahl/"), {
		dest: "/en/history/mayor/#all-buergermeisterwahl-2016-stichwahl",
		flags: "R=301,NE,L",
	});
	assert.deepEqual(resolve("/verlauf/bundestag/erststimme/bundestagswahl-2025-wiederholung/"), {
		dest: "/verlauf/bundestag/erststimme/#alle-bundestagswahl-2025-wiederholung",
		flags: "R=301,NE,L",
	});
	assert.deepEqual(resolve("/verlauf/bundestag/2025/"), {
		dest: "/verlauf/bundestag/#alle-2025",
		flags: "R=301,NE,L",
	});
	// Live contest pages must never be redirected.
	assert.equal(resolve("/verlauf/bundestag/erststimme/"), null);
	assert.equal(resolve("/en/history/federal/first-vote/"), null);
});
