// Headless Chromium CDP driver, axe-core loader and lightweight static server
// for web/wahlen browser tests (reusing web/haushalt's browser harness).

import { readFile } from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import { loadAxeCoreSource } from "../../../haushalt/tests/helpers/axe.mjs";
import { findHeadlessChrome, launchCdpBrowser, MIME_TYPES } from "../../../haushalt/tests/helpers/chrome.mjs";

export { findHeadlessChrome, launchCdpBrowser, loadAxeCoreSource };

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
			let content = await readFile(filePath);
			if (ext === ".html" && urlObj.searchParams.get("noscript") === "1") {
				const stripped = content.toString("utf8").replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "");
				content = Buffer.from(stripped, "utf8");
			}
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
