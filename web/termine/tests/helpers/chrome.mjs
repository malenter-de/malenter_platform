// Local static server (with optional /api/v1/dates.json live override) and
// CDP Chromium helper re-exported from web/haushalt/tests/helpers/.
import { readFile } from "node:fs/promises";
import http from "node:http";
import path from "node:path";

export { loadAxeCoreSource } from "../../../haushalt/tests/helpers/axe.mjs";
export { findHeadlessChrome, launchCdpBrowser, MIME_TYPES } from "../../../haushalt/tests/helpers/chrome.mjs";

const EXTRA_MIME = {
	".html": "text/html; charset=utf-8",
	".css": "text/css; charset=utf-8",
	".js": "text/javascript; charset=utf-8",
	".mjs": "text/javascript; charset=utf-8",
	".svg": "image/svg+xml",
	".json": "application/json; charset=utf-8",
	".woff2": "font/woff2",
	".png": "image/png",
	".ics": "text/calendar; charset=utf-8",
	".xml": "application/xml; charset=utf-8",
};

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
	const resolvedRoot = path.resolve(distDir);
	// unref: an answer held back longer than the test lives does not keep the process.
	const sleep = (ms) => new Promise((r) => setTimeout(r, ms).unref());
	const server = http.createServer(async (req, res) => {
		try {
			const urlObj = new URL(req.url ?? "/", "http://127.0.0.1");
			const pathname = decodeURIComponent(urlObj.pathname);

			if (pathname === "/api/v1/dates.json") {
				if (liveDatesGate) await (typeof liveDatesGate === "function" ? liveDatesGate() : liveDatesGate);
				if (liveDatesDelayMs > 0) await sleep(liveDatesDelayMs);
				if (liveDatesFile) {
					const buf = await readFile(liveDatesFile);
					res.writeHead(200, { "content-type": "application/json; charset=utf-8" });
					res.end(buf);
					return;
				}
				if (liveDatesPayload !== null) {
					const body = typeof liveDatesPayload === "string" ? liveDatesPayload : JSON.stringify(liveDatesPayload);
					res.writeHead(200, { "content-type": "application/json; charset=utf-8" });
					res.end(body);
					return;
				}
				res.writeHead(liveDatesStatus, { "content-type": "text/plain; charset=utf-8" });
				res.end("Unavailable");
				return;
			}

			if (builtDataDelayMs > 0 && pathname.startsWith("/_data/dates.")) {
				await sleep(builtDataDelayMs);
			}

			if (!webFonts && pathname.endsWith(".woff2")) {
				res.writeHead(404).end();
				return;
			}

			let rel = pathname.replace(/^\/+/, "");
			if (rel === "" || rel.endsWith("/")) rel += "index.html";
			const filePath = path.resolve(resolvedRoot, rel);
			if (!filePath.startsWith(resolvedRoot + path.sep) && filePath !== resolvedRoot) {
				res.writeHead(403).end();
				return;
			}
			const ext = path.extname(filePath).toLowerCase();
			const content = await readFile(filePath);
			res.writeHead(200, { "content-type": EXTRA_MIME[ext] ?? "application/octet-stream" });
			res.end(content);
		} catch {
			try {
				const fallback404 = await readFile(path.join(resolvedRoot, "404.html"));
				res.writeHead(404, { "content-type": "text/html; charset=utf-8" });
				res.end(fallback404);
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
		close: () =>
			new Promise((resolve) => {
				server.closeAllConnections?.();
				server.close(resolve);
			}),
	};
}
