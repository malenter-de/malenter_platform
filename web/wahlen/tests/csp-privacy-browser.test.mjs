// Headless Chromium verification of CSP and privacy invariants across every
// page kind of web/wahlen:
// - Zero Content-Security-Policy violations under the exact dist/.htaccess CSP
// - Zero cookies (document.cookie and CDP Network.getAllCookies)
// - Storage holds only the theme key when toggled (empty in light default, empty sessionStorage)
// - Zero network requests to any external host across all pages and interactions.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import { after, before, test } from "node:test";
import { ensureFixtureDist } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser } from "./helpers/chrome.mjs";

const MIME = {
	".html": "text/html; charset=utf-8",
	".css": "text/css; charset=utf-8",
	".js": "application/javascript; charset=utf-8",
	".svg": "image/svg+xml",
	".woff2": "font/woff2",
	".ics": "text/calendar; charset=utf-8",
	".xml": "application/xml; charset=utf-8",
	".txt": "text/plain; charset=utf-8",
};

const EVERY_PAGE_KIND = [
	"/",
	"/en/",
	"/wahlen/",
	"/wahlen/bundestag/",
	"/en/elections/",
	"/wahl/bundestagswahl-2025/",
	"/wahl/bundestagswahl-2025/erststimme/",
	"/wahl/gemeindewahl-2023/",
	"/en/election/bundestagswahl-2025/",
	"/orte/",
	"/en/places/",
	"/ort/oberdorf/",
	"/en/place/oberdorf/",
	"/verlauf/bundestag/",
	"/en/history/federal/",
	"/wahlbeteiligung/",
	"/en/turnout/",
	"/gemeindevertretung/",
	"/en/municipal-council/",
	"/termine/",
	"/en/dates/",
	"/abstimmungen/",
	"/en/direct-votes/",
	"/does-not-exist-404/",
];

const chromeBin = findHeadlessChrome();
let server;
let browser;
let cspHeader;

async function startCspStaticServer(distDir, csp) {
	const root = path.resolve(distDir);
	const srv = http.createServer(async (req, res) => {
		try {
			const urlObj = new URL(req.url ?? "/", "http://127.0.0.1");
			let rel = decodeURIComponent(urlObj.pathname).replace(/^\/+/, "");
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
	await new Promise((resolve) => srv.listen(0, "127.0.0.1", resolve));
	return {
		origin: `http://127.0.0.1:${srv.address().port}`,
		close: () => new Promise((resolve) => srv.close(resolve)),
	};
}

before(async () => {
	if (!chromeBin) return;
	const distDir = ensureFixtureDist();
	const htaccess = await readFile(path.join(distDir, ".htaccess"), "utf8");
	cspHeader = htaccess.match(/Header always set Content-Security-Policy "([^"]+)"/)?.[1] ?? "";
	assert.ok(cspHeader, "dist/.htaccess must contain Content-Security-Policy");
	server = await startCspStaticServer(distDir, cspHeader);
	browser = await launchCdpBrowser(chromeBin);
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
});

test("every kind of page loads cleanly under dist/.htaccess CSP with zero cookies, theme-only storage, and zero external requests", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(1280, 900);
	await browser.send("Network.enable");
	await browser.send("Page.addScriptToEvaluateOnNewDocument", {
		source: `
			window.__cspViolations = [];
			document.addEventListener("securitypolicyviolation", (event) => {
				window.__cspViolations.push({
					effectiveDirective: event.effectiveDirective,
					violatedDirective: event.violatedDirective,
					blockedURI: event.blockedURI,
				});
			});
		`,
	});

	const externalRequests = [];
	const origOnEvent = browser.onEvent;
	if (typeof origOnEvent === "function") {
		browser.onEvent("Network.requestWillBeSent", (params) => {
			const url = params?.request?.url ?? "";
			if (!url || url.startsWith("data:") || url.startsWith("about:")) return;
			try {
				if (new URL(url).origin !== server.origin) externalRequests.push(url);
			} catch {
				externalRequests.push(url);
			}
		});
	}

	for (const route of EVERY_PAGE_KIND) {
		await browser.goto(`${server.origin}${route}`);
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
			};
		})()`);
		assert.deepEqual(check.csp, [], `${route}: unexpected CSP violation(s)`);
		assert.equal(check.cookie, "", `${route}: portal must set no cookies`);
		assert.deepEqual(check.lsKeys, [], `${route}: localStorage must stay empty in default light theme`);
		assert.deepEqual(check.ssKeys, [], `${route}: sessionStorage must stay empty`);
		assert.deepEqual(check.externalResources, [], `${route}: must load nothing from another host`);
	}

	// Toggle theme to dark -> only the single theme key is stored; toggle back -> empty again; zero CSP violations.
	await browser.goto(`${server.origin}/`);
	await browser.eval('document.querySelector(".nav-tools .theme-toggle").click()');
	const darkState = await browser.eval(`(() => ({
		theme: document.documentElement.dataset.theme,
		ls: Object.fromEntries(Object.keys(localStorage).map((k) => [k, localStorage.getItem(k)])),
		ssLen: sessionStorage.length,
		cookie: document.cookie,
		csp: window.__cspViolations,
	}))()`);
	assert.equal(darkState.theme, "dark");
	assert.deepEqual(darkState.ls, { theme: "dark" }, "localStorage must store only the theme key");
	assert.equal(darkState.ssLen, 0);
	assert.equal(darkState.cookie, "");
	assert.deepEqual(darkState.csp, []);

	// Interactions (opening details fold on election page) also trigger zero CSP violations.
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const foldViolations = await browser.eval(`(() => {
		const d = document.querySelector("[data-folded-options]");
		if (d) d.querySelector("summary")?.click();
		return window.__cspViolations;
	})()`);
	assert.deepEqual(foldViolations, [], "Opening folded options must cause zero CSP violations");

	await browser.goto(`${server.origin}/`);

	await browser.eval('document.querySelector(".nav-tools .theme-toggle").click()');
	const lightAgain = await browser.eval(`(() => ({
		theme: document.documentElement.dataset.theme,
		lsKeys: Object.keys(localStorage),
		cookie: document.cookie,
		csp: window.__cspViolations,
	}))()`);
	assert.equal(lightAgain.theme, "light");
	assert.deepEqual(lightAgain.lsKeys, [], "Returning to default light theme must leave localStorage empty");
	assert.equal(lightAgain.cookie, "");
	assert.deepEqual(lightAgain.csp, []);

	// Verify CDP cookie jar is completely empty across the whole session.
	const cdpCookies = await browser.send("Network.getAllCookies");
	assert.deepEqual(cdpCookies.cookies ?? [], [], "Browser cookie jar must remain completely empty");
	assert.deepEqual(externalRequests, [], `Unexpected external requests: ${externalRequests.join(", ")}`);
});
