// Shared headless Chromium locator, static dist server, and lightweight CDP
// driver for browser layout/interaction tests under web/haushalt/tests/.
// Uses Node's built-in WebSocket (no Playwright dependency); returns null when
// no Chromium binary is installed so callers can skip with a clear message.

import { spawn, spawnSync } from "node:child_process";
import { existsSync, readdirSync } from "node:fs";
import { readFile } from "node:fs/promises";
import http from "node:http";
import os from "node:os";
import path from "node:path";

export const MIME_TYPES = {
	".html": "text/html; charset=utf-8",
	".css": "text/css; charset=utf-8",
	".js": "text/javascript; charset=utf-8",
	".mjs": "text/javascript; charset=utf-8",
	".svg": "image/svg+xml",
	".json": "application/json; charset=utf-8",
	".txt": "text/plain; charset=utf-8",
	".woff2": "font/woff2",
};

/** Locate a headless Chromium binary (CHROME_PATH, PATH, or Playwright cache). */
export function findHeadlessChrome() {
	if (process.env.CHROME_PATH && existsSync(process.env.CHROME_PATH)) {
		return process.env.CHROME_PATH;
	}
	for (const cmd of ["chromium", "chromium-browser", "google-chrome", "google-chrome-stable"]) {
		const which = spawnSync("which", [cmd], { encoding: "utf8" });
		if (which.status === 0) {
			const bin = which.stdout.trim();
			if (bin && existsSync(bin)) return bin;
		}
	}
	const pwCache = path.join(os.homedir(), ".cache/ms-playwright");
	if (existsSync(pwCache)) {
		const dirs = readdirSync(pwCache)
			.filter((name) => name.startsWith("chromium_headless_shell-") || name.startsWith("chromium-"))
			.sort()
			.reverse();
		for (const dir of dirs) {
			const base = path.join(pwCache, dir);
			for (const sub of readdirSync(base)) {
				for (const exe of ["chrome-headless-shell", "chrome"]) {
					const candidate = path.join(base, sub, exe);
					if (existsSync(candidate)) return candidate;
				}
			}
		}
	}
	return null;
}

/**
 * Serve a built `distDir` on 127.0.0.1 with an ephemeral port.
 * Missing paths serve `404.html` with HTTP 404 when present.
 */
export async function startDistServer(distDir, transformHtml) {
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
			if (ext === ".html" && typeof transformHtml === "function") {
				content = Buffer.from(transformHtml(content.toString("utf8"), urlObj), "utf8");
			}
			res.writeHead(200, { "content-type": MIME_TYPES[ext] ?? "application/octet-stream" });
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
	const address = server.address();
	const port = typeof address === "object" && address ? address.port : 0;
	return {
		port,
		origin: `http://127.0.0.1:${port}`,
		close: () => new Promise((resolve) => server.close(resolve)),
	};
}

/**
 * Launch one headless Chromium instance speaking Chrome DevTools Protocol over
 * WebSocket so tests can navigate, resize viewports, scroll, click, press keys,
 * and evaluate expressions in a single fast browser process.
 */
export async function launchCdpBrowser(chromeBin) {
	const proc = spawn(
		chromeBin,
		["--headless", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "--remote-debugging-port=0", "about:blank"],
		{ stdio: ["ignore", "pipe", "pipe"] },
	);

	const wsUrl = await new Promise((resolve, reject) => {
		let stderrBuf = "";
		const timer = setTimeout(() => {
			reject(new Error(`Timed out waiting for Chromium CDP endpoint. stderr:\n${stderrBuf}`));
		}, 15000);
		proc.stderr.on("data", (chunk) => {
			stderrBuf += chunk.toString("utf8");
			const m = stderrBuf.match(/DevTools listening on (ws:\/\/[^\s]+)/);
			if (m) {
				clearTimeout(timer);
				resolve(m[1]);
			}
		});
		proc.once("exit", (code) => {
			clearTimeout(timer);
			reject(new Error(`Chromium exited (${code}) before CDP ready. stderr:\n${stderrBuf}`));
		});
	});

	// Fetch the first page target WebSocket URL.
	const browserUrl = new URL(wsUrl);
	const targetsRes = await fetch(`http://${browserUrl.host}/json/list`);
	const targets = await targetsRes.json();
	let pageTarget = targets.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
	if (!pageTarget) {
		const created = await fetch(`http://${browserUrl.host}/json/new?about:blank`, { method: "PUT" });
		pageTarget = await created.json();
	}

	const ws = new WebSocket(pageTarget.webSocketDebuggerUrl);
	await new Promise((resolve, reject) => {
		ws.addEventListener("open", () => resolve(), { once: true });
		ws.addEventListener("error", (err) => reject(err), { once: true });
	});

	let nextId = 1;
	const pending = new Map();
	const eventListeners = new Map();

	ws.addEventListener("message", (evt) => {
		const msg = JSON.parse(String(evt.data));
		if (msg.id !== undefined) {
			const entry = pending.get(msg.id);
			if (entry) {
				pending.delete(msg.id);
				if (msg.error) entry.reject(new Error(`CDP ${entry.method}: ${msg.error.message}`));
				else entry.resolve(msg.result);
			}
		} else if (msg.method) {
			const list = eventListeners.get(msg.method);
			if (list) {
				for (const fn of [...list]) fn(msg.params);
			}
		}
	});

	function send(method, params = {}) {
		const id = nextId++;
		return new Promise((resolve, reject) => {
			pending.set(id, { method, resolve, reject });
			ws.send(JSON.stringify({ id, method, params }));
		});
	}

	function onceEvent(method, timeoutMs = 15000) {
		return new Promise((resolve, reject) => {
			const timer = setTimeout(() => {
				remove();
				reject(new Error(`Timed out waiting for CDP event ${method}`));
			}, timeoutMs);
			const handler = (params) => {
				clearTimeout(timer);
				remove();
				resolve(params);
			};
			const remove = () => {
				const list = eventListeners.get(method);
				if (list) list.delete(handler);
			};
			if (!eventListeners.has(method)) eventListeners.set(method, new Set());
			eventListeners.get(method).add(handler);
		});
	}

	await send("Page.enable");
	await send("Runtime.enable");

	return {
		send,
		async setViewport(width, height) {
			await send("Emulation.setDeviceMetricsOverride", {
				width,
				height,
				deviceScaleFactor: 1,
				mobile: width < 768,
			});
		},
		async goto(url) {
			const loaded = onceEvent("Page.loadEventFired");
			await send("Page.navigate", { url });
			await loaded;
			// Allow fonts and layout to settle.
			await send("Runtime.evaluate", {
				expression: "new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))",
				awaitPromise: true,
			});
		},
		async eval(expression) {
			const res = await send("Runtime.evaluate", {
				expression,
				returnByValue: true,
				awaitPromise: true,
			});
			if (res.exceptionDetails) {
				throw new Error(`CDP eval error: ${res.exceptionDetails.text}`);
			}
			return res.result?.value;
		},
		async close() {
			try {
				ws.close();
			} catch {}
			proc.kill("SIGKILL");
			await new Promise((resolve) => proc.once("exit", resolve));
		},
	};
}
