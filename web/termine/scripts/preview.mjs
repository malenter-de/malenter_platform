// Build the calendar portal from frozen answers in <folder> and serve it on
// 127.0.0.1 only (Requirement 19: `just termine-preview <folder>`).
// Also serves `/api/v1/{dates,feeds,sources}.json` directly from <folder> so
// the client-side live refresh works during local preview.

import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync } from "node:fs";
import { readFile } from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(__dirname, "..");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");

/** Default loopback preview port (distinct from budget 4321 and elections 4322). */
export const DEFAULT_PREVIEW_PORT = 4323;

const MIME_TYPES = {
	".html": "text/html; charset=utf-8",
	".css": "text/css; charset=utf-8",
	".js": "text/javascript; charset=utf-8",
	".mjs": "text/javascript; charset=utf-8",
	".svg": "image/svg+xml",
	".json": "application/json; charset=utf-8",
	".txt": "text/plain; charset=utf-8",
	".xml": "application/xml; charset=utf-8",
	".ics": "text/calendar; charset=utf-8",
	".woff2": "font/woff2",
	".png": "image/png",
};

const API_FILES = new Map([
	["/api/v1/dates.json", "dates.json"],
	["/api/v1/feeds.json", "feeds.json"],
	["/api/v1/sources.json", "sources.json"],
]);

/** Build the site into `outDir` using answers in `apiDir`. */
export function buildPreviewSite(apiDir, outDir = path.join(pkgRoot, ".astro/preview-dist")) {
	const resolvedApi = path.resolve(apiDir);
	for (const required of ["dates.json", "feeds.json", "sources.json"]) {
		const target = path.join(resolvedApi, required);
		if (!existsSync(target)) {
			throw new Error(`Missing required calendar answer "${required}" in "${resolvedApi}".`);
		}
	}
	mkdirSync(path.dirname(outDir), { recursive: true });
	const relOut = path.relative(pkgRoot, path.resolve(outDir));
	const res = spawnSync(astroBin, ["build", "--outDir", relOut], {
		cwd: pkgRoot,
		env: {
			...process.env,
			ASTRO_TELEMETRY_DISABLED: "1",
			TERMINE_API_DIR: resolvedApi,
		},
		stdio: "inherit",
	});
	if ((res.status ?? 1) !== 0) {
		throw new Error(`astro build failed with status ${res.status ?? 1}`);
	}
	return path.resolve(outDir);
}

/** Serve `distDir` and `/api/v1/*.json` from `apiDir` on loopback 127.0.0.1 only, falling back to a free port if busy. */
export async function startPreviewServer(distDir, apiDir, port = DEFAULT_PREVIEW_PORT) {
	const resolvedRoot = path.resolve(distDir);
	const resolvedApi = path.resolve(apiDir);

	const server = http.createServer(async (req, res) => {
		try {
			const urlObj = new URL(req.url ?? "/", "http://127.0.0.1");
			const pathname = decodeURIComponent(urlObj.pathname);

			const apiFile = API_FILES.get(pathname);
			if (apiFile) {
				const content = await readFile(path.join(resolvedApi, apiFile));
				res.writeHead(200, {
					"content-type": "application/json; charset=utf-8",
					"cache-control": "no-cache",
				});
				res.end(content);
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
			res.writeHead(200, { "content-type": MIME_TYPES[ext] ?? "application/octet-stream" });
			res.end(content);
		} catch {
			try {
				const fallback404 = await readFile(path.join(resolvedRoot, "404.html"));
				res.writeHead(404, { "content-type": "text/html; charset=utf-8" });
				res.end(fallback404);
			} catch {
				res.writeHead(404, { "content-type": "text/plain; charset=utf-8" }).end("Not found");
			}
		}
	});

	const listenOn = (candidatePort) =>
		new Promise((resolve, reject) => {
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

	try {
		await listenOn(port);
	} catch (err) {
		if (port !== 0 && err && typeof err === "object" && "code" in err && err.code === "EADDRINUSE") {
			await listenOn(0);
		} else {
			throw err;
		}
	}

	const addr = server.address();
	const actualPort = typeof addr === "object" && addr ? addr.port : port;
	return {
		host: "127.0.0.1",
		port: actualPort,
		url: `http://127.0.0.1:${actualPort}/`,
		close: () => new Promise((resolve) => server.close(resolve)),
	};
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
	const folder = process.argv[2];
	if (!folder) {
		console.error("usage: node web/termine/scripts/preview.mjs <folder>");
		process.exit(2);
	}
	const port = process.env.PORT ? Number.parseInt(process.env.PORT, 10) : DEFAULT_PREVIEW_PORT;
	const distDir = buildPreviewSite(folder);
	const srv = await startPreviewServer(distDir, folder, Number.isFinite(port) ? port : DEFAULT_PREVIEW_PORT);
	console.log(`Calendar preview listening on ${srv.url} (127.0.0.1 only)`);
	for (const sig of ["SIGINT", "SIGTERM"]) {
		process.on(sig, async () => {
			await srv.close();
			process.exit(0);
		});
	}
}
