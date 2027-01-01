// Shared loopback static file server and MIME table for portal preview scripts
// and browser tests. Binds strictly to 127.0.0.1 and blocks path traversal.

import { readFile } from "node:fs/promises";
import http from "node:http";
import path from "node:path";

export const MIME_TYPES = {
	".html": "text/html; charset=utf-8",
	".css": "text/css; charset=utf-8",
	".js": "text/javascript; charset=utf-8",
	".mjs": "text/javascript; charset=utf-8",
	".svg": "image/svg+xml",
	".png": "image/png",
	".json": "application/json; charset=utf-8",
	".txt": "text/plain; charset=utf-8",
	".csv": "text/csv; charset=utf-8",
	".yaml": "application/yaml; charset=utf-8",
	".yml": "application/yaml; charset=utf-8",
	".xml": "application/xml; charset=utf-8",
	".ics": "text/calendar; charset=utf-8",
	".parquet": "application/vnd.apache.parquet",
	".woff2": "font/woff2",
};

function listenLoopback(server, candidatePort) {
	return new Promise((resolve, reject) => {
		const onError = (err) => {
			server.off("listening", onListening);
			reject(err);
		};
		const onListening = () => {
			server.off("error", onError);
			resolve(undefined);
		};
		server.once("error", onError);
		server.once("listening", onListening);
		server.listen(candidatePort, "127.0.0.1");
	});
}

/**
 * Serve a built static `distDir` on 127.0.0.1 (ephemeral port by default).
 * When `port` is non-zero and `fallbackToEphemeralPort` is true, an `EADDRINUSE`
 * error falls back to port `0`. Missing paths serve `404.html` with HTTP 404
 * when present. Optional `onRequest(req, res, { pathname, urlObj })` may handle
 * custom routes and return `true` when it has ended the response.
 */
export async function startStaticServer(
	distDir,
	{ port = 0, fallbackToEphemeralPort = false, mimeTypes = MIME_TYPES, onRequest } = {},
) {
	const resolvedRoot = path.resolve(distDir);
	const server = http.createServer(async (req, res) => {
		try {
			const urlObj = new URL(req.url ?? "/", "http://127.0.0.1");
			const pathname = decodeURIComponent(urlObj.pathname);
			if (typeof onRequest === "function") {
				const handled = await onRequest(req, res, { pathname, urlObj });
				if (handled) return;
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
			res.writeHead(200, { "content-type": mimeTypes[ext] ?? "application/octet-stream" });
			res.end(content);
		} catch {
			try {
				const fallback = await readFile(path.join(resolvedRoot, "404.html"));
				res.writeHead(404, { "content-type": "text/html; charset=utf-8" });
				res.end(fallback);
			} catch {
				res.writeHead(404, { "content-type": "text/plain; charset=utf-8" }).end("Not found");
			}
		}
	});

	try {
		await listenLoopback(server, port);
	} catch (err) {
		if (
			fallbackToEphemeralPort &&
			port !== 0 &&
			err &&
			typeof err === "object" &&
			"code" in err &&
			err.code === "EADDRINUSE"
		) {
			await listenLoopback(server, 0);
		} else {
			throw err;
		}
	}

	const addr = server.address();
	const actualPort = typeof addr === "object" && addr ? addr.port : port;
	return {
		host: "127.0.0.1",
		port: actualPort,
		origin: `http://127.0.0.1:${actualPort}`,
		close: () =>
			new Promise((resolve) => {
				server.closeAllConnections?.();
				server.close(resolve);
			}),
	};
}
