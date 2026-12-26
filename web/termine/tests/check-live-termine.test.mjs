// Unit tests for scripts/check-live-portal.mjs calendar options (--data-time, --check-feeds)
// against local HTTP + HTTPS servers with ephemeral OpenSSL certificates and fault injection.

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
const VALID_CSP = `default-src 'self'; script-src 'self' ${INLINE_HASH}; style-src 'self' 'unsafe-inline'; img-src 'self'; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors 'none'`;
const EXPECTED_DATA_TIME = "2026-05-15T10:00:00+02:00";

async function generateCerts(dir) {
	const caKey = path.join(dir, "ca.key");
	const caCert = path.join(dir, "ca.crt");
	const leafKey = path.join(dir, "leaf.key");
	const leafCsr = path.join(dir, "leaf.csr");
	const leafCert = path.join(dir, "leaf.crt");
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
		"/CN=Termine Test CA",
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
		leafCert,
		"-days",
		"30",
		"-extfile",
		extFile,
	]);
	return { caCert, key: await readFile(leafKey), cert: await readFile(leafCert) };
}

let tmpDir;
let certs;
let httpsServer;
let httpServer;
let httpsOrigin;
let httpOrigin;
const faults = {};
const hits = new Map();

function resetFaults() {
	for (const k of Object.keys(faults)) delete faults[k];
	hits.clear();
}

function makeHtml({ title, body, dataTime = null }) {
	const meta = dataTime ? `<meta name="data-written-at" content="${dataTime}">` : "";
	return `<!doctype html><html><head><meta charset="utf-8">${meta}<link rel="stylesheet" href="/_astro/app.abc.css"><script>${INLINE_SCRIPT}</script><title>${title}</title></head><body><main>${body}</main><footer>footer</footer></body></html>`;
}

function handleHttps(req, res) {
	const pathname = new URL(req.url ?? "/", httpsOrigin).pathname;
	const count = (hits.get(pathname) ?? 0) + 1;
	hits.set(pathname, count);
	const sec = {
		"strict-transport-security": "max-age=31536000",
		"x-content-type-options": "nosniff",
		"referrer-policy": "strict-origin-when-cross-origin",
		"permissions-policy": "camera=(), geolocation=(), microphone=()",
		"content-security-policy": VALID_CSP,
	};
	if (pathname === "/.deploy-manifest.json") return res.writeHead(403, sec).end("Forbidden");
	if (pathname === "/robots.txt") {
		return res
			.writeHead(200, { ...sec, "content-type": "text/plain; charset=utf-8", "cache-control": "no-cache" })
			.end(`User-agent: *\nAllow: /\nSitemap: ${httpsOrigin}/sitemap.xml\n`);
	}
	if (pathname === "/sitemap.xml") {
		const urls = [
			`${httpsOrigin}/`,
			`${httpsOrigin}/en/`,
			`${httpsOrigin}/abonnieren/`,
			`${httpsOrigin}/en/subscribe/`,
		];
		const xml = `<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">${urls.map((u) => `<url><loc>${u}</loc></url>`).join("")}</urlset>`;
		return res
			.writeHead(200, { ...sec, "content-type": "application/xml; charset=utf-8", "cache-control": "no-cache" })
			.end(xml);
	}
	if (pathname === "/_astro/app.abc.css") {
		return res
			.writeHead(200, {
				...sec,
				"content-type": "text/css; charset=utf-8",
				"cache-control": "public, max-age=31536000, immutable",
			})
			.end("body{}");
	}
	if (pathname === "/api/v1/feeds.json") {
		if (faults.feedsJson404) return res.writeHead(404, sec).end("missing");
		const feeds = faults.emptyFeedsJson
			? []
			: [
					{
						slug: "alles",
						ics: `${httpsOrigin}/abo/alles.ics`,
						rss: `${httpsOrigin}/abo/alles.xml`,
					},
					{
						slug: "rathaus",
						ics: `${httpsOrigin}/abo/rathaus.ics`,
						rss: `${httpsOrigin}/abo/rathaus.xml`,
					},
				];
		return res
			.writeHead(200, {
				...sec,
				"content-type": "application/json; charset=utf-8",
				"cache-control": "public, max-age=300",
			})
			.end(JSON.stringify({ written_at: EXPECTED_DATA_TIME, feeds }));
	}
	if (pathname === "/abo/alles.ics" || pathname === "/abo/rathaus.ics") {
		const ct =
			faults.badIcsCt && pathname === "/abo/alles.ics" ? "text/plain; charset=utf-8" : "text/calendar; charset=utf-8";
		const cc =
			faults.immutableFeedCache && pathname === "/abo/alles.ics"
				? "public, max-age=31536000, immutable"
				: "public, max-age=300";
		const body =
			faults.badIcsBody && pathname === "/abo/rathaus.ics"
				? "<html>not a calendar</html>"
				: "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n";
		return res.writeHead(200, { ...sec, "content-type": ct, "cache-control": cc }).end(body);
	}
	if (pathname === "/abo/alles.xml" || pathname === "/abo/rathaus.xml") {
		const ct =
			faults.badRssCt && pathname === "/abo/alles.xml"
				? "text/plain; charset=utf-8"
				: "application/rss+xml; charset=utf-8";
		const body =
			'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>Test</title></channel></rss>';
		return res.writeHead(200, { ...sec, "content-type": ct, "cache-control": "public, max-age=300" }).end(body);
	}
	if (pathname === "/" || pathname === "/en/" || pathname === "/abonnieren/" || pathname === "/en/subscribe/") {
		let dataTime = null;
		if (pathname === "/" || pathname === "/en/") {
			if (faults.dropDataTimeOn === pathname) dataTime = null;
			else if (faults.wrongDataTime && pathname === "/") dataTime = "2026-05-14T10:00:00+02:00";
			else if (faults.transientStaleTime && pathname === "/" && count === 1) dataTime = "2026-05-14T10:00:00+02:00";
			else dataTime = EXPECTED_DATA_TIME;
		}
		const body = pathname === "/" ? '<a href="/abonnieren/">Abo</a><a href="/en/">EN</a>' : `<h1>${pathname}</h1>`;
		return res
			.writeHead(200, { ...sec, "content-type": "text/html; charset=utf-8", "cache-control": "no-cache" })
			.end(makeHtml({ title: pathname, body, dataTime }));
	}
	return res
		.writeHead(404, { ...sec, "content-type": "text/html; charset=utf-8", "cache-control": "no-cache" })
		.end(makeHtml({ title: "404", body: "<h1>404</h1>" }));
}

async function runCli(extraArgs) {
	try {
		const { stdout, stderr } = await execFileAsync(
			process.execPath,
			[
				checkScript,
				httpsOrigin,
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
	tmpDir = await mkdtemp(path.join(tmpdir(), "check-live-termine-"));
	certs = await generateCerts(tmpDir);
	httpsServer = https.createServer({ key: certs.key, cert: certs.cert }, handleHttps);
	await new Promise((r) => httpsServer.listen(0, "127.0.0.1", r));
	httpsOrigin = `https://127.0.0.1:${httpsServer.address().port}`;

	httpServer = http.createServer((req, res) => {
		const parsed = new URL(req.url ?? "/", httpOrigin);
		if (faults.badFeedRedirect && parsed.pathname === "/abo/alles.ics") {
			res.writeHead(200, { "content-type": "text/plain" }).end("not redirected");
			return;
		}
		res.writeHead(301, { location: `${httpsOrigin}${parsed.pathname}${parsed.search}` }).end();
	});
	await new Promise((r) => httpServer.listen(0, "127.0.0.1", r));
	httpOrigin = `http://127.0.0.1:${httpServer.address().port}`;
});

after(async () => {
	if (httpsServer) await new Promise((r) => httpsServer.close(r));
	if (httpServer) await new Promise((r) => httpServer.close(r));
	if (tmpDir) await rm(tmpDir, { recursive: true, force: true });
});

test("--data-time and --check-feeds pass on green calendar portal (including HTTP -> 301 -> HTTPS on every feed and transient retry)", async () => {
	resetFaults();
	faults.transientStaleTime = true;
	const ok = await runCli(["--data-time", EXPECTED_DATA_TIME, "--check-feeds"]);
	assert.equal(ok.status, 0, `Green calendar live check failed:\n${ok.stdout}\n${ok.stderr}`);
	assert.match(ok.stdout, /Feed \/abo\/alles\.ics: 200 text\/calendar; charset=utf-8 \(BEGIN:VCALENDAR\)/);
	assert.match(ok.stdout, /Feed HTTP -> HTTPS \/abo\/alles\.ics: 301 -> 200/);
	assert.match(ok.stdout, /Feed \/abo\/alles\.xml: 200 application\/rss\+xml/);
	assert.match(ok.stdout, /Feed HTTP -> HTTPS \/abo\/rathaus\.ics: 301 -> 200/);
	assert.match(ok.stdout, new RegExp(`Page / names expected data time ${EXPECTED_DATA_TIME.replace("+", "\\+")}`));
});

test("every injected calendar fault fails check-live-portal.mjs and names the fault", async () => {
	const cases = [
		["wrong data time on /", () => (faults.wrongDataTime = true), /names data time 2026-05-14/],
		["missing data time on /en/", () => (faults.dropDataTimeOn = "/en/"), /Start page \/en\/ is missing data time/],
		["404 on /api/v1/feeds.json", () => (faults.feedsJson404 = true), /GET \/api\/v1\/feeds\.json failed/],
		["empty feeds.json", () => (faults.emptyFeedsJson = true), /GET \/api\/v1\/feeds\.json failed/],
		["wrong .ics Content-Type", () => (faults.badIcsCt = true), /Feed \/abo\/alles\.ics: expected 200 text\/calendar/],
		[
			"broken .ics body without BEGIN:VCALENDAR",
			() => (faults.badIcsBody = true),
			/Feed \/abo\/rathaus\.ics:.*BEGIN:VCALENDAR/,
		],
		[
			"wrong RSS Content-Type",
			() => (faults.badRssCt = true),
			/Feed \/abo\/alles\.xml: expected 200 application\/rss\+xml/,
		],
		[
			"immutable Cache-Control on feed",
			() => (faults.immutableFeedCache = true),
			/feed \/abo\/alles\.ics: expected short Cache-Control/,
		],
		[
			"missing 301 HTTP redirect on feed",
			() => (faults.badFeedRedirect = true),
			/Feed HTTP redirect \/abo\/alles\.ics: expected 301/,
		],
	];
	for (const [name, inject, pattern] of cases) {
		resetFaults();
		inject();
		const res = await runCli(["--data-time", EXPECTED_DATA_TIME, "--check-feeds"]);
		assert.notEqual(res.status, 0, `Fault "${name}" must fail`);
		assert.match(res.stderr, pattern, `Fault "${name}" stderr did not match ${pattern}:\n${res.stderr}`);
	}

	// Instance resolver resolves [portals.termine].site.
	const fixtureInst = path.join(here, "fixture/instance.toml");
	const site = execFileSync(
		process.execPath,
		[
			"-e",
			"import(process.argv[2]).then((m) => process.stdout.write(m.readPortalSiteFromInstance(process.argv[3], 'termine')))",
			"_",
			checkScript,
			fixtureInst,
		],
		{ encoding: "utf8" },
	);
	assert.equal(site, "https://kalender.seedorf.invalid");
});
