// Local static server (with optional /api/v1/dates.json live override) and
// CDP Chromium helper re-exported from web-shared.

import { readFile } from "node:fs/promises";
import { MIME_TYPES, startStaticServer } from "web-shared/scripts/static-server";
import { loadAxeCoreSource } from "web-shared/testing/axe";
import { findHeadlessChrome, launchCdpBrowser } from "web-shared/testing/chrome";

export { findHeadlessChrome, launchCdpBrowser, loadAxeCoreSource, MIME_TYPES };

/**
 * Serve built `distDir` on 127.0.0.1 with an ephemeral port.
 * Optional `liveDatesPayload` (object or string) is served at `/api/v1/dates.json`;
 * pass `null` or `status: 500` via `liveDatesStatus` to simulate an unavailable live file.
 * `webFonts: false` keeps the page in its fallback font: a web font that arrives after the
 * first paint moves text by itself, which would hide or fake a shift caused by the script.
 */
export async function startTermineServer(
	distDir,
	{
		liveDatesPayload = null,
		liveDatesStatus = 404,
		liveDatesFile = null,
		liveDatesDelayMs = 0,
		liveDatesGate = null,
		builtDataDelayMs = 0,
		webFonts = true,
	} = {},
) {
	// unref: an answer held back longer than the test lives does not keep the process.
	const sleep = (ms) => new Promise((r) => setTimeout(r, ms).unref());
	return startStaticServer(distDir, {
		async onRequest(_req, res, { pathname }) {
			if (pathname === "/api/v1/dates.json") {
				if (liveDatesGate) await (typeof liveDatesGate === "function" ? liveDatesGate() : liveDatesGate);
				if (liveDatesDelayMs > 0) await sleep(liveDatesDelayMs);
				if (liveDatesFile) {
					const buf = await readFile(liveDatesFile);
					res.writeHead(200, { "content-type": "application/json; charset=utf-8" });
					res.end(buf);
					return true;
				}
				if (liveDatesPayload !== null) {
					const body = typeof liveDatesPayload === "string" ? liveDatesPayload : JSON.stringify(liveDatesPayload);
					res.writeHead(200, { "content-type": "application/json; charset=utf-8" });
					res.end(body);
					return true;
				}
				res.writeHead(liveDatesStatus, { "content-type": "text/plain; charset=utf-8" });
				res.end("Unavailable");
				return true;
			}
			if (builtDataDelayMs > 0 && pathname.startsWith("/_data/dates.")) {
				await sleep(builtDataDelayMs);
			}
			if (!webFonts && pathname.endsWith(".woff2")) {
				res.writeHead(404).end();
				return true;
			}
			return false;
		},
	});
}
