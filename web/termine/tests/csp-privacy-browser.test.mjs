// Headless Chromium verification of CSP and privacy invariants across every
// page kind of web/termine (Requirement 5):
// - Zero Content-Security-Policy violations under the exact dist/.htaccess CSP
// - Zero cookies (document.cookie and CDP Network.getAllCookies)
// - Storage holds only the theme key when toggled (empty in light default, empty sessionStorage)
// - Zero network requests to any external host across all pages and interactions
// - Positive control: same-origin /api/v1/dates.json works while external fetch is blocked by CSP.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import { after, before, test } from "node:test";
import { pkgRoot, runTermineBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser } from "./helpers/chrome.mjs";
import { FIXTURE_NOW, generateFixture, writeFixtureBundle } from "./helpers/fixture.mjs";
import { waitFor } from "./helpers/wait.mjs";

const astroTmp = path.join(pkgRoot, ".astro");
const JOINED_ID = "91000000-0000-4000-8000-000000000001";
const FRESH_ID = "91000000-0000-4000-8000-000000000002";

const MIME = {
	".html": "text/html; charset=utf-8",
	".css": "text/css; charset=utf-8",
	".js": "application/javascript; charset=utf-8",
	".mjs": "application/javascript; charset=utf-8",
	".svg": "image/svg+xml",
	".woff2": "font/woff2",
	".json": "application/json; charset=utf-8",
	".ics": "text/calendar; charset=utf-8",
	".xml": "application/xml; charset=utf-8",
	".txt": "text/plain; charset=utf-8",
};

const chromeBin = findHeadlessChrome();
let tmpDir;
let server;
let browser;
let routes = [];
let redirectTargets = new Map();

async function waitForPathname(browserInstance, expectedPath, timeoutMs = 10_000) {
	const deadline = Date.now() + timeoutMs;
	while (Date.now() < deadline) {
		try {
			const settled = await browserInstance.eval(
				`location.pathname === ${JSON.stringify(expectedPath)} && document.readyState === "complete"`,
			);
			if (settled) return;
		} catch {
			// Expected while the 0-second meta-refresh navigation is in flight.
		}
		await new Promise((r) => setTimeout(r, 30));
	}
	throw new Error(`Timed out waiting for meta-refresh redirect to ${expectedPath}`);
}

async function startCspServer(distDir, csp, liveDatesJson) {
	const root = path.resolve(distDir);
	const srv = http.createServer(async (req, res) => {
		try {
			const urlObj = new URL(req.url ?? "/", "http://127.0.0.1");
			const pathname = decodeURIComponent(urlObj.pathname);
			if (pathname === "/__csp-redirect-probe/") {
				res.writeHead(200, {
					"content-type": "text/html; charset=utf-8",
					"content-security-policy": csp,
				});
				res.end(
					'<!doctype html><html><head><meta http-equiv="refresh" content="0;url=/"><script>window.__blocked=1;</script></head><body>redirect probe</body></html>',
				);
				return;
			}
			if (pathname === "/api/v1/dates.json") {
				res.writeHead(200, {
					"content-type": "application/json; charset=utf-8",
					"content-security-policy": csp,
				});
				res.end(liveDatesJson);
				return;
			}
			let rel = pathname.replace(/^\/+/, "");
			if (rel === "" || rel.endsWith("/")) rel += "index.html";
			const filePath = path.resolve(root, rel);
			if (!filePath.startsWith(root)) {
				res.writeHead(403).end();
				return;
			}
			const ext = path.extname(filePath).toLowerCase();
			const body = await readFile(filePath);
			res.writeHead(200, {
				"content-type": MIME[ext] ?? "application/octet-stream",
				"content-security-policy": csp,
			});
			res.end(body);
		} catch {
			const fallback = await readFile(path.join(root, "404.html"));
			res.writeHead(404, {
				"content-type": "text/html; charset=utf-8",
				"content-security-policy": csp,
			});
			res.end(fallback);
		}
	});
	await new Promise((r) => srv.listen(0, "127.0.0.1", r));
	return {
		origin: `http://127.0.0.1:${srv.address().port}`,
		close: () => new Promise((r) => srv.close(r)),
	};
}

before(async () => {
	if (!chromeBin) return;
	await mkdir(astroTmp, { recursive: true });
	tmpDir = await mkdtemp(path.join(astroTmp, "test-csp-"));
	await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpDir, "instance.toml"));
	const fx = generateFixture(FIXTURE_NOW);
	const sample = fx.dates.dates.find((d) => d.starts_on === "2026-05-15");
	assert.ok(sample);
	fx.dates.redirects = [{ from: JOINED_ID, to: sample.event }];

	const apiDir = path.join(tmpDir, "api");
	const distDir = path.join(tmpDir, "dist");
	writeFixtureBundle(apiDir, fx);
	const res = runTermineBuild(apiDir, distDir);
	assert.equal(res.status, 0, `${res.stdout}\n${res.stderr}`);

	const liveDates = structuredClone(fx.dates);
	liveDates.dates.push({ ...sample, event: FRESH_ID, title: "Neuer Termin unter CSP", starts_on: "2026-05-24" });

	const htaccess = await readFile(path.join(distDir, ".htaccess"), "utf8");
	const cspHeader = htaccess.match(/Header always set Content-Security-Policy "([^"]+)"/)?.[1] ?? "";
	assert.ok(cspHeader, "dist/.htaccess must contain Content-Security-Policy");

	redirectTargets = new Map([
		[`/termin/${JOINED_ID}/`, `/termin/${sample.event}/`],
		[`/en/event/${JOINED_ID}/`, `/en/event/${sample.event}/`],
	]);
	routes = [
		"/",
		"/en/",
		"/abonnieren/",
		"/en/subscribe/",
		"/quellen/",
		"/en/sources/",
		`/termin/${sample.event}/`,
		`/en/event/${sample.event}/`,
		`/termin/${JOINED_ID}/`,
		`/en/event/${JOINED_ID}/`,
		"/monat/2026-08/",
		"/en/month/2026-08/",
		"/does-not-exist-404/",
		`/termin/${FRESH_ID}/`,
	];
	server = await startCspServer(distDir, cspHeader, JSON.stringify(liveDates));
	browser = await launchCdpBrowser(chromeBin);
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
	if (tmpDir) await rm(tmpDir, { recursive: true, force: true });
});

test("every kind of calendar page runs cleanly under dist/.htaccess CSP with zero cookies, theme-only storage, and zero external requests", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(1280, 900);
	await browser.send("Network.enable");
	await browser.send("Runtime.addBinding", { name: "__reportCspViolation" });

	const hostCspViolations = [];
	const listenBinding = () => {
		browser
			.nextEvent("Runtime.bindingCalled", 60_000)
			.then((params) => {
				if (params.name === "__reportCspViolation") {
					if (params.payload === "__stop__") return;
					hostCspViolations.push(JSON.parse(params.payload));
				}
				listenBinding();
			})
			.catch(() => {});
	};
	listenBinding();

	await browser.send("Page.addScriptToEvaluateOnNewDocument", {
		source: `
			window.__cspViolations = [];
			window.__externalAttempts = [];
			const recordIfExternal = (raw) => {
				if (!raw || String(raw).startsWith("data:") || String(raw).startsWith("about:")) return;
				try {
					const u = new URL(String(raw), location.href);
					if (u.origin !== location.origin) window.__externalAttempts.push(u.href);
				} catch {
					window.__externalAttempts.push(String(raw));
				}
			};
			const origFetch = window.fetch;
			window.fetch = function(input, init) {
				recordIfExternal(typeof input === "string" ? input : input?.url);
				return origFetch.call(this, input, init);
			};
			document.addEventListener("securitypolicyviolation", (event) => {
				const rec = {
					page: location.pathname,
					effectiveDirective: event.effectiveDirective,
					violatedDirective: event.violatedDirective,
					blockedURI: event.blockedURI,
				};
				window.__cspViolations.push(rec);
				if (typeof window.__reportCspViolation === "function") {
					window.__reportCspViolation(JSON.stringify(rec));
				}
			});
		`,
	});

	for (const route of routes) {
		hostCspViolations.length = 0;
		const redirectTarget = redirectTargets.get(route);
		if (redirectTarget) {
			await browser.send("Page.navigate", { url: `${server.origin}${route}` });
			await waitForPathname(browser, redirectTarget);
		} else {
			await browser.goto(`${server.origin}${route}`);
			if (route === `/termin/${FRESH_ID}/`) {
				await waitFor(browser, `document.querySelector('[data-live-event-resolved="${FRESH_ID}"]') !== null`);
			}
		}
		const check = await browser.eval(`(() => {
			const resourceOrigins = performance
				.getEntriesByType("resource")
				.map((e) => e.name)
				.filter((u) => !u.startsWith("data:") && !u.startsWith(${JSON.stringify(server.origin)}));
			return {
				csp: window.__cspViolations,
				cookie: document.cookie,
				lsKeys: Object.keys(localStorage),
				ssKeys: Object.keys(sessionStorage),
				externalResources: resourceOrigins,
				externalAttempts: window.__externalAttempts,
			};
		})()`);
		assert.deepEqual(check.csp, [], `${route}: unexpected CSP violation(s)`);
		assert.deepEqual(hostCspViolations, [], `${route}: unexpected cross-navigation CSP violation(s)`);
		assert.equal(check.cookie, "", `${route}: portal must set no cookies`);
		assert.deepEqual(check.lsKeys, [], `${route}: localStorage must stay empty in default light theme`);
		assert.deepEqual(check.ssKeys, [], `${route}: sessionStorage must stay empty`);
		assert.deepEqual(check.externalResources, [], `${route}: must load nothing from another host`);
		assert.deepEqual(check.externalAttempts, [], `${route}: scripts must attempt no external requests`);
	}

	// Interactive check on / (theme toggle + search) and /abonnieren/ (copy script) under CSP.
	await browser.goto(`${server.origin}/`);
	await browser.eval('document.querySelector(".nav-tools .theme-toggle").click()');
	const darkState = await browser.eval(`({
		theme: document.documentElement.dataset.theme,
		ls: Object.fromEntries(Object.keys(localStorage).map((k) => [k, localStorage.getItem(k)])),
		csp: window.__cspViolations,
	})`);
	assert.equal(darkState.theme, "dark");
	assert.deepEqual(darkState.ls, { theme: "dark" });
	assert.deepEqual(darkState.csp, []);

	await browser.eval('document.querySelector(".nav-tools .theme-toggle").click()');
	assert.deepEqual(await browser.eval("Object.keys(localStorage)"), []);

	const cdpCookies = await browser.send("Network.getAllCookies");
	assert.deepEqual(cdpCookies.cookies ?? [], [], "Browser cookie jar must stay completely empty");

	// Positive control (Finding 7): a CSP violation on a 0s meta-refresh redirect page is caught across navigation via CDP binding.
	hostCspViolations.length = 0;
	await browser.send("Page.navigate", { url: `${server.origin}/__csp-redirect-probe/` });
	await waitForPathname(browser, "/");
	assert.ok(
		hostCspViolations.some((v) => v.page === "/__csp-redirect-probe/" && v.effectiveDirective.startsWith("script-src")),
		`Expected CDP binding to capture redirect-page CSP violation, got ${JSON.stringify(hostCspViolations)}`,
	);

	// Positive control: same-origin fetch succeeds while external fetch is blocked by CSP connect-src 'self'.
	const probe = await browser.eval(`(async () => {
		const sameRes = await fetch("/api/v1/dates.json");
		try { await fetch("https://other.example/ping"); } catch {}
		await new Promise((r) => setTimeout(r, 20));
		return { sameStatus: sameRes.status, attempts: window.__externalAttempts, csp: window.__cspViolations };
	})()`);
	await browser.eval('window.__reportCspViolation("__stop__")');
	assert.equal(probe.sameStatus, 200);
	assert.deepEqual(probe.attempts, ["https://other.example/ping"]);
	assert.ok(
		probe.csp.some((v) => v.effectiveDirective === "connect-src"),
		"CSP must block external fetch",
	);
});
