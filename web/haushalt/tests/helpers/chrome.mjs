// Budget portal browser test helper: re-exports shared Chromium/CDP mechanics
// and adds `startDistServer`, which evaluates `.htaccess` rewrites and headers.

import { existsSync, readFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import {
	announceChromeOnce,
	computeAnnounceRunId,
	findHeadlessChrome,
	getChromeVersion,
	launchCdpBrowser,
	MIME_TYPES,
	resolveHeadlessChrome,
	withoutScript,
} from "web-shared/testing/chrome";
import {
	evaluateHtaccessHeaders,
	parseLatestRewritesFromHtaccess,
	resolveLatestRewrite,
} from "../../scripts/live-build.mjs";

export {
	announceChromeOnce,
	computeAnnounceRunId,
	findHeadlessChrome,
	getChromeVersion,
	launchCdpBrowser,
	MIME_TYPES,
	resolveHeadlessChrome,
	withoutScript,
};

/**
 * Serve a built `distDir` on 127.0.0.1 with an ephemeral port.
 * Honours `/daten/.../aktuell/` internal rewrites from `distDir/.htaccess`
 * (status 200, short cache time, CORS `*` on non-HTML `/daten/` files, 404 on
 * missing targets). Missing paths serve `404.html` with HTTP 404 when present.
 */
export async function startDistServer(distDir, transformHtml) {
	const resolvedRoot = path.resolve(distDir);
	const htaccessPath = path.join(resolvedRoot, ".htaccess");
	const htaccessText = existsSync(htaccessPath) ? readFileSync(htaccessPath, "utf8") : "";
	const latestRewrites = htaccessText ? parseLatestRewritesFromHtaccess(htaccessText) : [];
	const server = http.createServer(async (req, res) => {
		const method = req.method ?? "GET";
		const rawRequestTarget = req.url ?? "/";
		try {
			const rawPathPart = rawRequestTarget.split("?")[0] || "/";
			const urlObj = new URL(rawRequestTarget.replace(/^\/+/, "/"), "http://127.0.0.1");
			const decodedPathname = decodeURIComponent(rawPathPart).replace(/\/{2,}/g, "/");
			const rewritten = resolveLatestRewrite(decodedPathname, latestRewrites);
			const effectivePathname = rewritten ?? decodedPathname;
			let rel = effectivePathname.replace(/^\/+/, "");
			if (rel === "" || rel.endsWith("/")) rel += "index.html";
			const filePath = path.resolve(resolvedRoot, rel);
			if (!filePath.startsWith(resolvedRoot + path.sep) && filePath !== resolvedRoot) {
				res.writeHead(403).end();
				return;
			}
			const ext = path.extname(filePath).toLowerCase();
			let content = await readFile(filePath);
			if (ext === ".html" && typeof transformHtml === "function") {
				content = Buffer.from(transformHtml(content.toString("utf8"), urlObj), "utf8");
			}
			const headers = { "content-type": MIME_TYPES[ext] ?? "application/octet-stream" };
			if (htaccessText) {
				const evaluated = evaluateHtaccessHeaders(htaccessText, {
					method,
					requestTarget: rawRequestTarget,
					requestUri: effectivePathname,
					status: 200,
				});
				if (evaluated["cache-control"]) headers["cache-control"] = evaluated["cache-control"];
				if (evaluated["access-control-allow-origin"]) {
					headers["access-control-allow-origin"] = evaluated["access-control-allow-origin"];
				}
			}
			res.writeHead(200, headers);
			res.end(content);
		} catch {
			const errHeaders = { "content-type": "text/html; charset=utf-8" };
			if (htaccessText) {
				const evaluated = evaluateHtaccessHeaders(htaccessText, {
					method,
					requestTarget: rawRequestTarget,
					requestUri: "/404.html",
					status: 404,
				});
				if (evaluated["cache-control"]) errHeaders["cache-control"] = evaluated["cache-control"];
				if (evaluated["access-control-allow-origin"]) {
					errHeaders["access-control-allow-origin"] = evaluated["access-control-allow-origin"];
				}
			}
			try {
				const fallback404 = await readFile(path.join(resolvedRoot, "404.html"));
				res.writeHead(404, errHeaders);
				res.end(fallback404);
			} catch {
				res.writeHead(404, errHeaders).end();
			}
		}
	});
	await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
	const address = server.address();
	const port = typeof address === "object" && address ? address.port : 0;
	return {
		port,
		origin: `http://127.0.0.1:${port}`,
		close: () => new Promise((resolve) => server.close(resolve)),
	};
}
