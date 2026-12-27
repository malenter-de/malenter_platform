// Walks `/llms.txt` on a built portal directory over a local HTTP server and
// fetches every internal URL it names, verifying that none is missing (HTTP 200,
// non-empty body, valid JSON/YAML where applicable, no redirect stub).
//
// Usage:
//   node scripts/check-llms-urls.mjs <distDir> [siteOrigin]

import { existsSync, readFileSync } from "node:fs";
import { readFile, stat } from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import YAML from "yaml";
import { loadPortalConfigSync } from "../src/lib/api/instance.ts";
import { evaluateHtaccessHeaders, parseLatestRewritesFromHtaccess, resolveLatestRewrite } from "./live-build.mjs";

function defaultSiteOrigin() {
	return new URL(loadPortalConfigSync().site).origin;
}

const MIME_BY_EXT = {
	".html": "text/html; charset=utf-8",
	".json": "application/json; charset=utf-8",
	".yaml": "application/yaml; charset=utf-8",
	".yml": "application/yaml; charset=utf-8",
	".txt": "text/plain; charset=utf-8",
	".csv": "text/csv; charset=utf-8",
	".parquet": "application/vnd.apache.parquet",
	".css": "text/css; charset=utf-8",
	".js": "text/javascript; charset=utf-8",
	".svg": "image/svg+xml",
};

/** Extract every unique https:// URL from llms.txt, stripping trailing markdown punctuation. */
export function extractUrlsFromLlmsTxt(llmsTxt) {
	const raw = [...llmsTxt.matchAll(/https:\/\/[^\s)>\]`]+/g)].map((m) => m[0].replace(/[.,;:]+$/, ""));
	return [...new Set(raw)];
}

/** Start a read-only static HTTP server rooted at `distDir`, honouring `.htaccess` `/aktuell/` rewrites. */
export async function startStaticServer(distDir) {
	const resolvedRoot = path.resolve(distDir);
	const htaccessPath = path.join(resolvedRoot, ".htaccess");
	const htaccessText = existsSync(htaccessPath) ? readFileSync(htaccessPath, "utf8") : "";
	const latestRewrites = htaccessText ? parseLatestRewritesFromHtaccess(htaccessText) : [];
	const server = http.createServer(async (req, res) => {
		try {
			const method = req.method ?? "GET";
			const rawRequestTarget = req.url ?? "/";
			const rawPathPart = rawRequestTarget.split("?")[0] || "/";
			const decodedPathname = decodeURIComponent(rawPathPart).replace(/\/{2,}/g, "/");
			const rewritten = resolveLatestRewrite(decodedPathname, latestRewrites);
			const effectivePathname = rewritten ?? decodedPathname;
			const relPath = effectivePathname.replace(/^\/+/, "");
			let target = path.resolve(resolvedRoot, relPath);
			if (target !== resolvedRoot && !target.startsWith(`${resolvedRoot}${path.sep}`)) {
				res.writeHead(403);
				res.end("Forbidden");
				return;
			}
			let info = await stat(target).catch(() => null);
			if (info?.isDirectory()) {
				target = path.join(target, "index.html");
				info = await stat(target).catch(() => null);
			}
			if (!info?.isFile()) {
				const errHeaders = { "Content-Type": "text/plain; charset=utf-8" };
				if (htaccessText) {
					const evaluated = evaluateHtaccessHeaders(htaccessText, {
						method,
						requestTarget: rawRequestTarget,
						requestUri: "/404.html",
						status: 404,
					});
					if (evaluated["cache-control"]) errHeaders["Cache-Control"] = evaluated["cache-control"];
					if (evaluated["access-control-allow-origin"]) {
						errHeaders["Access-Control-Allow-Origin"] = evaluated["access-control-allow-origin"];
					}
				}
				res.writeHead(404, errHeaders);
				res.end(`Not found: ${rawPathPart}`);
				return;
			}
			const data = await readFile(target);
			const ext = path.extname(target).toLowerCase();
			const headers = { "Content-Type": MIME_BY_EXT[ext] ?? "application/octet-stream" };
			if (htaccessText) {
				const evaluated = evaluateHtaccessHeaders(htaccessText, {
					method,
					requestTarget: rawRequestTarget,
					requestUri: effectivePathname,
					status: 200,
				});
				if (evaluated["cache-control"]) headers["Cache-Control"] = evaluated["cache-control"];
				if (evaluated["access-control-allow-origin"]) {
					headers["Access-Control-Allow-Origin"] = evaluated["access-control-allow-origin"];
				}
			}
			res.writeHead(200, headers);
			res.end(data);
		} catch (error) {
			res.writeHead(500, { "Content-Type": "text/plain; charset=utf-8" });
			res.end(String(error));
		}
	});

	await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
	const addr = server.address();
	if (!addr || typeof addr === "string") {
		throw new Error("Could not determine local server address.");
	}
	return {
		baseUrl: `http://127.0.0.1:${addr.port}`,
		close: () => new Promise((resolve) => server.close(resolve)),
	};
}

/**
 * Fetch `/llms.txt` from a built site served over HTTP, walk every URL it
 * names on `siteOrigin`, and verify that every single one returns HTTP 200
 * with valid content.
 */
export async function verifyLlmsUrls({ distDir, siteOrigin = defaultSiteOrigin() }) {
	const srv = await startStaticServer(distDir);
	try {
		const llmsRes = await fetch(`${srv.baseUrl}/llms.txt`);
		if (llmsRes.status !== 200) {
			return {
				llmsTxt: "",
				checkedUrls: [],
				externalUrls: [],
				failures: [`GET /llms.txt returned HTTP ${llmsRes.status}`],
			};
		}
		const llmsTxt = await llmsRes.text();
		const urls = extractUrlsFromLlmsTxt(llmsTxt);
		const checkedUrls = [];
		const externalUrls = [];
		const failures = [];

		for (const rawUrl of urls) {
			let parsed;
			try {
				parsed = new URL(rawUrl);
			} catch {
				failures.push(`Invalid URL in llms.txt: ${rawUrl}`);
				continue;
			}
			if (parsed.origin !== siteOrigin) {
				externalUrls.push(rawUrl);
				continue;
			}
			const localUrl = `${srv.baseUrl}${parsed.pathname}`;
			const res = await fetch(localUrl);
			const body = await res.text();
			checkedUrls.push({ url: rawUrl, pathname: parsed.pathname, status: res.status });
			if (res.status !== 200) {
				failures.push(`${rawUrl} -> HTTP ${res.status}`);
				continue;
			}
			if (body.trim().length === 0) {
				failures.push(`${rawUrl} -> empty body`);
				continue;
			}
			if (parsed.pathname.endsWith(".json")) {
				try {
					JSON.parse(body);
				} catch (err) {
					failures.push(`${rawUrl} -> invalid JSON: ${String(err)}`);
				}
			} else if (parsed.pathname.endsWith(".yaml") || parsed.pathname.endsWith(".yml")) {
				try {
					const doc = YAML.parse(body);
					if (!doc || typeof doc !== "object" || !doc.openapi || !Array.isArray(doc.servers)) {
						failures.push(`${rawUrl} -> YAML is not a valid OpenAPI document with servers`);
					}
				} catch (err) {
					failures.push(`${rawUrl} -> invalid YAML: ${String(err)}`);
				}
			} else if (parsed.pathname.endsWith("/") || parsed.pathname.endsWith(".html")) {
				if (/<meta\b[^>]*http-equiv="refresh"/i.test(body)) {
					failures.push(`${rawUrl} -> points to a redirect stub instead of a live page`);
				}
			}
		}

		return { llmsTxt, checkedUrls, externalUrls, failures };
	} finally {
		await srv.close();
	}
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url));
if (isMain) {
	const [distDir, siteOriginArg] = process.argv.slice(2);
	if (!distDir) {
		console.error("Usage: node scripts/check-llms-urls.mjs <distDir> [siteOrigin]");
		process.exit(2);
	}
	const siteOrigin = siteOriginArg ?? defaultSiteOrigin();
	const report = await verifyLlmsUrls({ distDir, siteOrigin });
	if (report.failures.length > 0) {
		console.error(`llms.txt URL check failed (${report.failures.length} failure(s)):`);
		for (const failure of report.failures) {
			console.error(`  - ${failure}`);
		}
		process.exit(1);
	}
	console.log(
		`OK: fetched all ${report.checkedUrls.length} internal URLs named in llms.txt (${report.externalUrls.length} external URLs skipped).`,
	);
}
