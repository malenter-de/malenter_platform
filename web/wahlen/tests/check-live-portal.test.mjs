// Unit tests for scripts/check-live-portal.mjs against local HTTP + HTTPS servers
// with real ephemeral OpenSSL certificates and every fault injected one at a time.

import assert from "node:assert/strict";
import { execFile, execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import http from "node:http";
import https from "node:https";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);
const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "../../..");
const checkScript = path.join(repoRoot, "scripts/check-live-portal.mjs");

const INLINE_SCRIPT = "document.documentElement.dataset.theme='light';";
const INLINE_HASH = `'sha256-${createHash("sha256").update(INLINE_SCRIPT).digest("base64")}'`;
const VALID_CSP = `default-src 'self'; script-src 'self' ${INLINE_HASH}; style-src 'self' 'unsafe-inline'; img-src 'self'; font-src 'self'; connect-src 'none'; object-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors 'none'`;

async function generateCerts(dir) {
	const caKey = path.join(dir, "ca.key");
	const caCert = path.join(dir, "ca.crt");
	const leafKey = path.join(dir, "leaf.key");
	const leafCsr = path.join(dir, "leaf.csr");
	const leafGood = path.join(dir, "leaf-good.crt");
	const leafShort = path.join(dir, "leaf-short.crt");
	const extFile = path.join(dir, "san.ext");

	await writeFile(extFile, "subjectAltName=IP:127.0.0.1,DNS:localhost\n", "utf8");
	execFileSync("openssl", [
		"req",
		"-x509",
		"-newkey",
		"rsa:2048",
		"-nodes",
		"-keyout",
		caKey,
		"-out",
		caCert,
		"-days",
		"60",
		"-subj",
		"/CN=Test Local CA",
	]);
	execFileSync("openssl", [
		"req",
		"-newkey",
		"rsa:2048",
		"-nodes",
		"-keyout",
		leafKey,
		"-out",
		leafCsr,
		"-subj",
		"/CN=127.0.0.1",
	]);
	execFileSync("openssl", [
		"x509",
		"-req",
		"-in",
		leafCsr,
		"-CA",
		caCert,
		"-CAkey",
		caKey,
		"-CAcreateserial",
		"-out",
		leafGood,
		"-days",
		"30",
		"-extfile",
		extFile,
	]);
	execFileSync("openssl", [
		"x509",
		"-req",
		"-in",
		leafCsr,
		"-CA",
		caCert,
		"-CAkey",
		caKey,
		"-CAcreateserial",
		"-out",
		leafShort,
		"-days",
		"5",
		"-extfile",
		extFile,
	]);
	return {
		caCert,
		key: await readFile(leafKey),
		goodCert: await readFile(leafGood),
		shortCert: await readFile(leafShort),
	};
}

let tmpDir;
let certs;
let httpsServer;
let shortTlsServer;
let httpRedirectServer;
let httpsOrigin;
let shortTlsOrigin;
let httpOrigin;

const faults = {};
const stats = { inFlight: 0, maxInFlight: 0, userAgents: new Set(), methods: new Set(), seenCount: new Map() };

function resetFaults() {
	for (const k of Object.keys(faults)) delete faults[k];
	stats.inFlight = 0;
	stats.maxInFlight = 0;
	stats.userAgents.clear();
	stats.methods.clear();
	stats.seenCount.clear();
}

function buildSecurityHeaders() {
	const h = {
		"strict-transport-security": faults.badHsts ? "max-age=31536000; includeSubDomains" : "max-age=31536000",
		"x-content-type-options": faults.dropXcto ? "" : "nosniff",
		"referrer-policy": faults.badReferrer ? "unsafe-url" : "strict-origin-when-cross-origin",
		"permissions-policy": faults.dropPerm ? "" : "camera=(), geolocation=(), microphone=()",
		"content-security-policy": faults.unsafeCsp
			? "default-src 'self'; script-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'"
			: faults.staleCspHash
				? "default-src 'self'; script-src 'self' 'sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA='; object-src 'none'; frame-ancestors 'none'"
				: VALID_CSP,
	};
	for (const [k, v] of Object.entries(h)) {
		if (!v) delete h[k];
	}
	return h;
}

function makePageHtml({ title, body, releaseLabel = null }) {
	const meta = releaseLabel ? `<meta name="data-release" content="${releaseLabel}">` : "";
	return `<!doctype html><html><head><meta charset="utf-8">${meta}<link rel="stylesheet" href="/_astro/app.abc.css"><script>${INLINE_SCRIPT}</script><title>${title}</title></head><body><main>${body}</main><footer>footer</footer></body></html>`;
}

function handlePortalRequest(req, res, activeOrigin) {
	stats.inFlight += 1;
	if (stats.inFlight > stats.maxInFlight) stats.maxInFlight = stats.inFlight;
	stats.userAgents.add(req.headers["user-agent"] ?? "");
	stats.methods.add(req.method ?? "");

	const pathname = new URL(req.url ?? "/", activeOrigin).pathname;
	const hit = (stats.seenCount.get(pathname) ?? 0) + 1;
	stats.seenCount.set(pathname, hit);

	const respond = (status, headers, body) => {
		const delay = faults.slowMs ?? 0;
		setTimeout(() => {
			stats.inFlight -= 1;
			res.writeHead(status, headers);
			res.end(body);
		}, delay);
	};

	if (faults.truncatePath === pathname) {
		res.writeHead(200, { "content-type": "text/html; charset=utf-8", "content-length": "5000" });
		res.write("<!doctype ");
		setTimeout(() => {
			stats.inFlight -= 1;
			res.socket?.destroy();
		}, 15);
		return;
	}
	if (faults.dripPath === pathname) {
		res.writeHead(200, { "content-type": "text/html; charset=utf-8" });
		let sent = 0;
		const iv = setInterval(() => {
			if (res.destroyed || sent >= 80) {
				clearInterval(iv);
				stats.inFlight -= 1;
				if (!res.destroyed) res.end();
				return;
			}
			sent += 1;
			res.write("a");
		}, 80);
		res.on("close", () => {
			clearInterval(iv);
		});
		return;
	}
	if (faults.transient503Path === pathname && hit === 1) {
		return respond(503, { "content-type": "text/plain" }, "warming up");
	}
	if (faults.fail500Path === pathname) {
		return respond(500, { "content-type": "text/plain" }, "internal error");
	}

	const sec = buildSecurityHeaders();
	if (faults.transientStaleCspOnRoot && pathname === "/" && hit === 1) {
		sec["content-security-policy"] =
			"default-src 'self'; script-src 'self' 'sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA='; object-src 'none'; frame-ancestors 'none'";
	}
	if (faults.badHeaderOnRoot && pathname === "/") {
		delete sec["x-content-type-options"];
	}
	if (faults.badHeaderOnContest && pathname === "/wahl/bundestagswahl-2025/erststimme/") {
		delete sec["x-content-type-options"];
	}
	const pageCache =
		faults.immutableHtml || faults.immutableHtmlPath === pathname ? "public, max-age=31536000, immutable" : "no-cache";
	const htmlCt = faults.missingHtmlUtf8 || faults.badHtmlCtPath === pathname ? "text/html" : "text/html; charset=utf-8";

	if (pathname === "/.deploy-manifest.json") {
		if (faults.exposeManifest) return respond(200, { "content-type": "application/json" }, '{"version":1}');
		return respond(403, sec, "Forbidden");
	}
	if (pathname === "/robots.txt") {
		const body = faults.dropRobotsSitemap
			? "User-agent: *\nAllow: /\n"
			: `User-agent: *\nAllow: /\nSitemap: ${activeOrigin}/sitemap.xml\n`;
		return respond(
			faults.robots404 ? 404 : 200,
			{ ...sec, "content-type": "text/plain; charset=utf-8", "cache-control": "no-cache" },
			body,
		);
	}
	if (pathname === "/sitemap.xml") {
		const urls = faults.emptySitemap
			? []
			: [
					`${activeOrigin}/`,
					`${activeOrigin}/en/`,
					`${activeOrigin}/wahlen/`,
					`${activeOrigin}/wahl/bundestagswahl-2025/`,
					`${activeOrigin}/wahl/bundestagswahl-2025/erststimme/`,
					`${activeOrigin}/wahl/europawahl-2024/`,
					`${activeOrigin}/orte/`,
					`${activeOrigin}/ort/oberdorf/`,
					`${activeOrigin}/termine/`,
					`${activeOrigin}/daten/`,
					...(faults.foreignSitemapUrl ? ["https://other.example/foreign/"] : []),
				];
		const xml = `<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">${urls.map((u) => `<url><loc>${u}</loc></url>`).join("")}</urlset>`;
		const ct = faults.badSitemapCt ? "text/plain; charset=utf-8" : "application/xml; charset=utf-8";
		return respond(faults.sitemap500 ? 500 : 200, { ...sec, "content-type": ct, "cache-control": "no-cache" }, xml);
	}
	if (pathname === "/_astro/app.abc.css") {
		if (faults.asset404) return respond(404, sec, "missing");
		const cc = faults.badAssetCache ? "no-cache" : "public, max-age=31536000, immutable";
		return respond(200, { ...sec, "content-type": "text/css; charset=utf-8", "cache-control": cc }, "body{}");
	}
	if (pathname === "/termine/wahlen.ics") {
		if (faults.ics404) return respond(404, sec, "missing");
		const ct = faults.badIcsCt ? "text/plain; charset=utf-8" : "text/calendar; charset=utf-8";
		return respond(
			200,
			{ ...sec, "content-type": ct, "cache-control": "no-cache" },
			"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n",
		);
	}
	if (pathname === "/llms.txt" || pathname === "/en/llms.txt") {
		if (faults.llms404 && pathname === "/llms.txt") return respond(404, sec, "missing");
		const headers = { ...sec, "content-type": "text/plain; charset=utf-8", "cache-control": "no-cache" };
		if (!faults.llmsNoCors) headers["access-control-allow-origin"] = "*";
		return respond(200, headers, "# Elections guide\n");
	}
	if (pathname === "/openapi.yaml") {
		if (faults.openApi404) return respond(404, sec, "missing");
		const ct = faults.openApiBadCt ? "text/plain; charset=utf-8" : "application/yaml; charset=utf-8";
		return respond(
			200,
			{ ...sec, "content-type": ct, "cache-control": "no-cache", "access-control-allow-origin": "*" },
			"openapi: 3.1.0\n",
		);
	}
	if (
		pathname === "/daten/wahlen/2026-03-01.1/api/v1/elections.json" ||
		pathname === "/daten/wahlen/2026-03-01.1/votes.csv"
	) {
		const isJson = pathname.endsWith(".json");
		const cc = faults.releaseFileBadCache ? "no-cache" : "public, max-age=31536000, immutable";
		const headers = {
			...sec,
			"content-type": isJson ? "application/json; charset=utf-8" : "text/csv; charset=utf-8",
			"cache-control": cc,
		};
		if (!faults.releaseFileNoCors) headers["access-control-allow-origin"] = "*";
		return respond(200, headers, isJson ? "{}\n" : "a,b\n");
	}

	const validRoutes = new Set([
		"/",
		"/en/",
		"/wahlen/",
		"/wahl/bundestagswahl-2025/",
		"/wahl/bundestagswahl-2025/erststimme/",
		"/wahl/europawahl-2024/",
		"/orte/",
		"/ort/oberdorf/",
		"/termine/",
		"/daten/",
		"/hinweis/",
	]);
	if (validRoutes.has(pathname)) {
		if (faults.brokenInternalLink && pathname === "/hinweis/") {
			return respond(404, { ...sec, "content-type": htmlCt }, "missing");
		}
		if (faults.brokenSamplePage && pathname === "/wahl/europawahl-2024/") {
			return respond(404, { ...sec, "content-type": htmlCt }, "missing");
		}
		let label = null;
		if (pathname === "/" || pathname === "/en/") {
			if (faults.missingReleaseLabel) label = null;
			else if (faults.dropLabelOnPath === pathname) label = null;
			else if (faults.wrongReleaseLabel) label = "2025-01-01.1";
			else if (faults.conflictingLabels && pathname === "/en/") label = "2025-01-01.1";
			else if (faults.transientStaleLabel && hit === 1 && pathname === "/") label = "2025-12-01.1";
			else label = "2026-03-01.1";
		}
		const body =
			pathname === "/"
				? faults.noHomeLinks
					? "<p>no links</p>"
					: '<a href="/wahlen/">Wahlen</a><a href="/orte/">Orte</a><a href="/hinweis/">Hinweis</a><a href="#top">Top</a><a href="https://external.example/">Ext</a>'
				: pathname === "/termine/"
					? '<a href="/termine/wahlen.ics">ICS</a>'
					: pathname === "/daten/"
						? '<a href="/llms.txt">llms</a><a href="/en/llms.txt">en</a><a href="/openapi.yaml">spec</a><a href="/daten/wahlen/2026-03-01.1/api/v1/elections.json">api</a><a href="/daten/wahlen/2026-03-01.1/votes.csv">csv</a>'
						: `<h1>${pathname}</h1>`;
		return respond(
			200,
			{ ...sec, "content-type": htmlCt, "cache-control": pageCache },
			makePageHtml({ title: pathname, body, releaseLabel: label }),
		);
	}

	if (faults.bad404Header) delete sec["x-content-type-options"];
	if (faults.okOn404) {
		return respond(200, { ...sec, "content-type": htmlCt }, makePageHtml({ title: "wrong 200", body: "oops" }));
	}
	if (faults.bare404) {
		return respond(404, { ...sec, "content-type": htmlCt }, "Not Found");
	}
	return respond(404, { ...sec, "content-type": htmlCt }, makePageHtml({ title: "404", body: "<h1>404</h1>" }));
}

async function runCli(extraArgs, targetOrigin = httpsOrigin) {
	try {
		const { stdout, stderr } = await execFileAsync(
			process.execPath,
			[
				checkScript,
				targetOrigin,
				"--http-url",
				httpOrigin,
				"--ca-file",
				certs.caCert,
				"--retry-pause-ms",
				"10",
				"--timeout-ms",
				"2000",
				"--max-duration-ms",
				"15000",
				...extraArgs,
			],
			{ encoding: "utf8" },
		);
		return { status: 0, stdout, stderr };
	} catch (err) {
		return { status: err.code ?? 1, stdout: err.stdout ?? "", stderr: err.stderr ?? "" };
	}
}

before(async () => {
	tmpDir = await mkdtemp(path.join(tmpdir(), "check-live-portal-"));
	certs = await generateCerts(tmpDir);

	httpsServer = https.createServer({ key: certs.key, cert: certs.goodCert }, (req, res) =>
		handlePortalRequest(req, res, httpsOrigin),
	);
	await new Promise((resolve) => httpsServer.listen(0, "127.0.0.1", resolve));
	httpsOrigin = `https://127.0.0.1:${httpsServer.address().port}`;

	shortTlsServer = https.createServer({ key: certs.key, cert: certs.shortCert }, (req, res) =>
		handlePortalRequest(req, res, shortTlsOrigin),
	);
	await new Promise((resolve) => shortTlsServer.listen(0, "127.0.0.1", resolve));
	shortTlsOrigin = `https://127.0.0.1:${shortTlsServer.address().port}`;

	httpRedirectServer = http.createServer((req, res) => {
		const parsed = new URL(req.url ?? "/", httpOrigin);
		const redirHits = (stats.seenCount.get("__http_redir__") ?? 0) + 1;
		stats.seenCount.set("__http_redir__", redirHits);
		if (faults.transientRedirect200 && redirHits === 1) {
			res.writeHead(200, { "content-type": "text/html; charset=utf-8" }).end("old htaccess");
			return;
		}
		if (faults.badRedirectStatus) {
			res.writeHead(302, { location: `${httpsOrigin}${parsed.pathname}${parsed.search}` }).end();
			return;
		}
		if (faults.stripRedirectQuery) {
			res.writeHead(301, { location: `${httpsOrigin}${parsed.pathname}` }).end();
			return;
		}
		res.writeHead(301, { location: `${httpsOrigin}${parsed.pathname}${parsed.search}` }).end();
	});
	await new Promise((resolve) => httpRedirectServer.listen(0, "127.0.0.1", resolve));
	httpOrigin = `http://127.0.0.1:${httpRedirectServer.address().port}`;
});

after(async () => {
	if (httpsServer) await new Promise((r) => httpsServer.close(r));
	if (shortTlsServer) await new Promise((r) => shortTlsServer.close(r));
	if (httpRedirectServer) await new Promise((r) => httpRedirectServer.close(r));
	if (tmpDir) await rm(tmpDir, { recursive: true, force: true });
});

test("green baseline passes with neutral User-Agent, read-only GET, max 1 connection, and retry recovery", async () => {
	resetFaults();
	const ok = await runCli(["--label", "2026-03-01.1"]);
	assert.equal(ok.status, 0, `Green baseline failed:\n${ok.stdout}\n${ok.stderr}`);
	assert.equal(stats.maxInFlight, 1, "Must keep strictly one connection in flight at a time");
	assert.deepEqual([...stats.methods], ["GET"], "Live check must be read-only GET");
	assert.deepEqual([...stats.userAgents], ["PortalLiveCheck/1.0"], "Must send neutral User-Agent");

	// Transient 503 and stale release label both recover on retry.
	resetFaults();
	faults.transient503Path = "/wahlen/";
	faults.transientStaleLabel = true;
	const retried = await runCli(["--label", "2026-03-01.1"]);
	assert.equal(retried.status, 0, `Transient retry failed:\n${retried.stdout}\n${retried.stderr}`);
});

test("each injected fault causes check-live-portal.mjs to fail and name the fault", async () => {
	const faultCases = [
		["500 on start page /", () => (faults.fail500Path = "/"), /GET \/ expected 200, got 500/],
		["500 on sitemap representative", () => (faults.fail500Path = "/wahlen/"), /Kind 'wahlen'.*expected 200, got 500/],
		["missing UTF-8 on /", () => (faults.badHtmlCtPath = "/"), /GET \/: expected text\/html; utf-8/],
		[
			"missing UTF-8 on representative",
			() => (faults.badHtmlCtPath = "/wahlen/"),
			/Kind 'wahlen'.*expected text\/html; utf-8/,
		],
		[
			"404 on sampled-only page",
			() => (faults.brokenSamplePage = true),
			/Sitemap sample \/wahl\/europawahl-2024\/: expected 200/,
		],
		[
			"bad Content-Type on sampled-only page",
			() => (faults.badHtmlCtPath = "/wahl/europawahl-2024/"),
			/Sitemap sample \/wahl\/europawahl-2024\/: expected 200 text\/html; utf-8/,
		],
		["wrong .ics Content-Type", () => (faults.badIcsCt = true), /Calendar \/termine\/wahlen\.ics.*text\/calendar/],
		["404 on .ics calendar", () => (faults.ics404 = true), /Calendar \/termine\/wahlen\.ics.*got 404/],
		["404 on /llms.txt", () => (faults.llms404 = true), /Guide \/llms\.txt.*got 404/],
		["missing CORS on /llms.txt", () => (faults.llmsNoCors = true), /Guide \/llms\.txt.*Access-Control-Allow-Origin/],
		["404 on /openapi.yaml", () => (faults.openApi404 = true), /OpenAPI \/openapi\.yaml.*got 404/],
		["wrong Content-Type on /openapi.yaml", () => (faults.openApiBadCt = true), /OpenAPI \/openapi\.yaml.*yaml/],
		[
			"non-immutable cache on release file",
			() => (faults.releaseFileBadCache = true),
			/Release file \/daten\/wahlen\/2026-03-01\.1\/.*immutable/,
		],
		[
			"missing CORS on release file",
			() => (faults.releaseFileNoCors = true),
			/Release file \/daten\/wahlen\/2026-03-01\.1\/.*CORS \*/,
		],
		["bad HSTS header", () => (faults.badHsts = true), /Strict-Transport-Security/],
		[
			"missing X-Content-Type-Options on / only",
			() => (faults.badHeaderOnRoot = true),
			/page \/: X-Content-Type-Options/,
		],
		["missing X-Content-Type-Options", () => (faults.dropXcto = true), /X-Content-Type-Options/],
		["bad Referrer-Policy", () => (faults.badReferrer = true), /Referrer-Policy/],
		["missing Permissions-Policy", () => (faults.dropPerm = true), /Permissions-Policy/],
		["unsafe CSP script-src", () => (faults.unsafeCsp = true), /Content-Security-Policy/],
		["stale CSP inline script hash", () => (faults.staleCspHash = true), /CSP script-src missing hash/],
		["immutable HTML page cache on /", () => (faults.immutableHtmlPath = "/"), /page \/: expected short Cache-Control/],
		[
			"immutable HTML page cache on representative",
			() => (faults.immutableHtmlPath = "/wahlen/"),
			/kind wahlen: expected short Cache-Control/,
		],
		["non-immutable _astro asset cache", () => (faults.badAssetCache = true), /immutable/],
		["404 on _astro asset", () => (faults.asset404 = true), /Asset \/_astro\/app\.abc\.css: expected 200/],
		["exposed .deploy-manifest.json", () => (faults.exposeManifest = true), /\.deploy-manifest\.json/],
		["HTTP redirect 302 instead of 301", () => (faults.badRedirectStatus = true), /HTTP redirect expected 301/],
		["HTTP redirect strips query", () => (faults.stripRedirectQuery = true), /HTTP redirect expected 301/],
		["200 on unknown 404 path", () => (faults.okOn404 = true), /404 check failed/],
		["bare non-portal 404 body", () => (faults.bare404 = true), /404 check failed/],
		["missing security header on 404 page", () => (faults.bad404Header = true), /404 page: X-Content-Type-Options/],
		["wrong release label", () => (faults.wrongReleaseLabel = true), /names release label 2025-01-01\.1/],
		["missing release label", () => (faults.missingReleaseLabel = true), /No fetched page named release label/],
		[
			"broken non-sitemap link on /",
			() => (faults.brokenInternalLink = true),
			/Start-page link \/hinweis\/: expected 200/,
		],
		[
			"bad Content-Type on non-sitemap link on /",
			() => (faults.badHtmlCtPath = "/hinweis/"),
			/Start-page link \/hinweis\/: expected 200 text\/html; utf-8/,
		],
		["no internal links on /", () => (faults.noHomeLinks = true), /Start page \/ contains no internal links/],
		["missing Sitemap in robots.txt", () => (faults.dropRobotsSitemap = true), /robots\.txt/],
		["404 on robots.txt", () => (faults.robots404 = true), /robots\.txt check failed \(HTTP 404/],
		["500 on sitemap.xml", () => (faults.sitemap500 = true), /GET \/sitemap\.xml expected 200, got 500/],
		[
			"wrong Content-Type on sitemap.xml",
			() => (faults.badSitemapCt = true),
			/GET \/sitemap\.xml expected xml Content-Type/,
		],
		["empty sitemap.xml", () => (faults.emptySitemap = true), /sitemap\.xml contains no <loc> entries/],
		["foreign URL in sitemap.xml", () => (faults.foreignSitemapUrl = true), /sitemap\.xml contains URL outside/],
	];

	for (const [name, inject, pattern] of faultCases) {
		resetFaults();
		inject();
		const res = await runCli(["--label", "2026-03-01.1"]);
		assert.notEqual(res.status, 0, `Fault "${name}" must fail live check`);
		assert.match(res.stderr, pattern, `Fault "${name}" stderr did not match ${pattern}:\n${res.stderr}`);
	}

	// Unlabelled mode catches conflicting release labels and a missing start-page label.
	for (const [name, inject, pattern] of [
		["conflicting labels without --label", () => (faults.conflictingLabels = true), /Conflicting release labels/],
		["missing / label without --label", () => (faults.dropLabelOnPath = "/"), /Start page \/ is missing release label/],
	]) {
		resetFaults();
		inject();
		const res = await runCli([]);
		assert.notEqual(res.status, 0, `Fault "${name}" must fail live check`);
		assert.match(res.stderr, pattern);
	}

	// Short-lived TLS certificate (< 14 days remaining) fails.
	resetFaults();
	const certRes = await runCli(["--label", "2026-03-01.1", "--http-url", ""], shortTlsOrigin);
	assert.notEqual(certRes.status, 0, "Certificate expiring in 5 days must fail");
	assert.match(certRes.stderr, /TLS cert expires in/i);

	// Overall time budget stops slow runs cleanly.
	resetFaults();
	faults.slowMs = 120;
	const budgetRes = await runCli(["--label", "2026-03-01.1", "--max-duration-ms", "150"]);
	assert.notEqual(budgetRes.status, 0, "Exceeded time budget must fail");
	assert.match(budgetRes.stderr, /Overall time budget/i);
});

test("readPortalSiteFromInstance resolves [portals.wahlen].site and [portal].site from instance.toml", () => {
	const fixtureInst = path.join(here, "fixture/instance.toml");
	const read = (file, portal) =>
		execFileSync(
			process.execPath,
			[
				"-e",
				"import(process.argv[2]).then((m) => process.stdout.write(m.readPortalSiteFromInstance(process.argv[3], process.argv[4])))",
				"_",
				checkScript,
				file,
				portal,
			],
			{ encoding: "utf8" },
		);
	assert.equal(read(fixtureInst, "wahlen"), "https://wahlen.erlenhagen.example");
	assert.equal(read(fixtureInst, ""), "https://haushalt.erlenhagen.example");
	assert.equal(read(fixtureInst, "haushalt"), "https://haushalt.erlenhagen.example");
});

test("H1: truncated HTTP response on / or a later page exits non-zero with failure and summary", async () => {
	for (const route of ["/", "/wahlen/"]) {
		resetFaults();
		faults.truncatePath = route;
		const res = await runCli(["--label", "2026-03-01.1"]);
		assert.notEqual(res.status, 0, `Truncated ${route} must exit non-zero, got ${res.status}`);
		assert.match(res.stderr, route === "/" ? /Truncated HTTP response/i : /\[FAIL\]/);
		assert.match(res.stdout, /=== Summary:/, `Truncated ${route} must print summary line`);
	}
});

test("M1: dripping response is aborted within overall wall-clock budget", async () => {
	resetFaults();
	faults.dripPath = "/";
	const started = Date.now();
	const res = await runCli(["--label", "2026-03-01.1", "--timeout-ms", "400", "--max-duration-ms", "900"]);
	const elapsed = Date.now() - started;
	assert.notEqual(res.status, 0, "Dripping response must exit non-zero");
	assert.ok(elapsed < 2500, `Expected dripping check to stop near 900ms budget, took ${elapsed}ms`);
	assert.match(res.stderr, /Overall time budget|timed out/i);
});

test("L5: silent host scales retry backoff (10x/60x) and transient stale .htaccess headers/redirect recover", async () => {
	resetFaults();
	faults.transientStaleCspOnRoot = true;
	faults.transientRedirect200 = true;
	const recovered = await runCli(["--label", "2026-03-01.1"]);
	assert.equal(
		recovered.status,
		0,
		`Stale .htaccess should recover on retry:\n${recovered.stdout}\n${recovered.stderr}`,
	);

	// Closed local port simulates silent/unreachable host: pause scales 10x then 60x of retry-pause-ms (5ms -> 50+300ms).
	const probeSrv = http.createServer();
	await new Promise((r) => probeSrv.listen(0, "127.0.0.1", r));
	const deadPort = probeSrv.address().port;
	await new Promise((r) => probeSrv.close(r));

	const t0 = Date.now();
	const deadRes = await runCli(
		["--retry-pause-ms", "15", "--timeout-ms", "500", "--max-duration-ms", "1300", "--http-url", ""],
		`http://127.0.0.1:${deadPort}`,
	);
	const deadElapsed = Date.now() - t0;
	assert.notEqual(deadRes.status, 0);
	assert.ok(deadElapsed >= 900, `Expected scaled backoff (>=900ms for 15ms*10 + 15ms*60), got ${deadElapsed}ms`);
});

test("L6: contest sub-page (/wahl/<slug>/erststimme/) is its own kind and gets full representative header checks", async () => {
	resetFaults();
	faults.badHeaderOnContest = true;
	const res = await runCli(["--label", "2026-03-01.1", "--sample-size", "0"]);
	assert.notEqual(res.status, 0, "Bad header on contest sub-page must fail even with --sample-size 0");
	assert.match(res.stderr, /X-Content-Type-Options/);
});

test("L1: both start pages (/ and /en/) must name the release label", async () => {
	for (const missingPath of ["/", "/en/"]) {
		resetFaults();
		faults.dropLabelOnPath = missingPath;
		const res = await runCli(["--label", "2026-03-01.1"]);
		assert.notEqual(res.status, 0, `Dropping release label on ${missingPath} alone must fail`);
		assert.match(res.stderr, new RegExp(`Start page ${missingPath}.*missing release label`, "i"));
	}
});
