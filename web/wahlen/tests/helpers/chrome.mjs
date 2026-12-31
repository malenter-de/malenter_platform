// Headless Chromium CDP driver, axe-core loader and lightweight static server
// for web/wahlen browser tests (reusing web/haushalt's browser harness).

import { readFile } from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import { loadAxeCoreSource } from "../../../haushalt/tests/helpers/axe.mjs";
import {
	findHeadlessChrome,
	launchCdpBrowser as launchBaseCdpBrowser,
	MIME_TYPES,
} from "../../../haushalt/tests/helpers/chrome.mjs";

export { findHeadlessChrome, loadAxeCoreSource };

/**
 * Launch headless Chromium for web/wahlen tests. Wraps `goto` so a 404 response
 * fails loudly unless the caller explicitly passes `{ allowNotFound: true }`.
 */
export async function launchCdpBrowser(chromeBin) {
	const browser = await launchBaseCdpBrowser(chromeBin);
	const origGoto = browser.goto.bind(browser);
	return {
		...browser,
		async goto(url, { allowNotFound = false } = {}) {
			await origGoto(url);
			const status = await browser.eval(`performance.getEntriesByType("navigation")[0]?.responseStatus ?? 200`);
			if (status === 404 && !allowNotFound) {
				throw new Error(`Unexpected HTTP 404 navigating to ${url}`);
			}
		},
	};
}

/**
 * Run `body` with JavaScript switched off in the page itself, so `<noscript>`
 * applies as in a real browser. Promises never settle there: the driver's own
 * `goto`, `setViewport` and `eval` would wait for ever, these do not.
 */
export async function withoutScript(browser, body) {
	const page = {
		async setViewport(width, height) {
			await browser.send("Emulation.setDeviceMetricsOverride", {
				width,
				height,
				deviceScaleFactor: 1,
				mobile: width < 768,
			});
		},
		async goto(url, { allowNotFound = false } = {}) {
			const loaded = browser.nextEvent("Page.loadEventFired");
			await browser.send("Page.navigate", { url });
			await loaded;
			const status = await page.eval(`performance.getEntriesByType("navigation")[0]?.responseStatus ?? 200`);
			if (status === 404 && !allowNotFound) {
				throw new Error(`Unexpected HTTP 404 navigating to ${url}`);
			}
		},
		async eval(expression) {
			const res = await browser.send("Runtime.evaluate", { expression, returnByValue: true });
			if (res.exceptionDetails) {
				throw new Error(`eval error: ${res.exceptionDetails.exception?.description ?? res.exceptionDetails.text}`);
			}
			return res.result?.value;
		},
	};
	await browser.send("Emulation.setScriptExecutionDisabled", { value: true });
	try {
		await body(page);
	} finally {
		await browser.send("Emulation.setScriptExecutionDisabled", { value: false });
	}
}

/** Serve a built static `distDir` on 127.0.0.1 with an ephemeral port. */
export async function startStaticServer(distDir) {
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
			res.writeHead(200, { "content-type": MIME_TYPES[ext] ?? "application/octet-stream" });
			res.end(content);
		} catch {
			try {
				const fallback = await readFile(path.join(resolvedRoot, "404.html"));
				res.writeHead(404, { "content-type": "text/html; charset=utf-8" });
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
