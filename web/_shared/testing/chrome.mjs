// Shared headless Chromium locator, static dist server, and lightweight CDP
// driver for browser layout/interaction tests across portals.
// Uses Node's built-in WebSocket (no Playwright dependency); returns null when
// no Chromium binary is installed so callers can skip with a clear message.

import { spawn, spawnSync } from "node:child_process";
import { closeSync, existsSync, mkdirSync, openSync, readdirSync, readFileSync, rmSync, statSync } from "node:fs";
import { readFile } from "node:fs/promises";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { patience } from "./timeout.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const sharedRoot = path.resolve(__dirname, "..");
const defaultAnnounceDir = path.join(sharedRoot, ".astro/chrome-announce");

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

const PATH_CHROME_CANDIDATES = ["chromium", "chromium-browser", "google-chrome", "google-chrome-stable"];

function defaultWhich(cmd) {
	const res = spawnSync("which", [cmd], { encoding: "utf8" });
	if (res.status !== 0) return null;
	const bin = res.stdout.trim();
	return bin || null;
}

/**
 * Pure browser resolver with fixed priority order:
 *   1. CHROME_PATH
 *   2. Playwright's headless shell (then Playwright chromium)
 *   3. Chrome/Chromium on PATH
 */
export function resolveHeadlessChrome({
	env = process.env,
	homedir = os.homedir(),
	existsSyncFn = existsSync,
	readdirSyncFn = readdirSync,
	whichFn = defaultWhich,
} = {}) {
	if (env.CHROME_PATH && existsSyncFn(env.CHROME_PATH)) {
		return env.CHROME_PATH;
	}

	const pwBase =
		env.PLAYWRIGHT_BROWSERS_PATH && env.PLAYWRIGHT_BROWSERS_PATH !== "0"
			? env.PLAYWRIGHT_BROWSERS_PATH
			: path.join(homedir, ".cache/ms-playwright");

	if (existsSyncFn(pwBase)) {
		let entries = [];
		try {
			entries = readdirSyncFn(pwBase);
		} catch {
			entries = [];
		}
		const shellDirs = entries
			.filter((name) => name.startsWith("chromium_headless_shell-"))
			.sort()
			.reverse();
		const fullDirs = entries
			.filter((name) => name.startsWith("chromium-"))
			.sort()
			.reverse();
		const ordered = [
			...shellDirs.map((dir) => ({ dir, exes: ["chrome-headless-shell", "chrome"] })),
			...fullDirs.map((dir) => ({ dir, exes: ["chrome", "chrome-headless-shell"] })),
		];
		for (const { dir, exes } of ordered) {
			const base = path.join(pwBase, dir);
			let subs = [];
			try {
				subs = readdirSyncFn(base);
			} catch {
				subs = [];
			}
			for (const sub of subs) {
				for (const exe of exes) {
					const candidate = path.join(base, sub, exe);
					if (existsSyncFn(candidate)) return candidate;
				}
			}
		}
	}

	for (const cmd of PATH_CHROME_CANDIDATES) {
		const bin = whichFn(cmd);
		if (bin && existsSyncFn(bin)) return bin;
	}

	return null;
}

/** Return the single-line version string reported by `chromeBin --version`. */
export function getChromeVersion(chromeBin) {
	try {
		const res = spawnSync(chromeBin, ["--version"], { encoding: "utf8", timeout: patience(5000) });
		const text = `${res.stdout ?? ""}\n${res.stderr ?? ""}`.trim();
		const firstLine = text.split(/\r?\n/).find((l) => l.trim().length > 0);
		return firstLine ? firstLine.trim() : "unknown version";
	} catch {
		return "unknown version";
	}
}

const announcedRunKeys = new Set();

/**
 * Derive an announcement run ID shared by all sibling workers of one
 * `node --test` runner, yet distinct across PID reuse or fresh Linux PID
 * namespaces (containers/sandboxes).
 */
export function computeAnnounceRunId(ppid = process.ppid) {
	const parts = [String(ppid)];
	try {
		parts.push(`ns${statSync("/proc/self/ns/pid").ino}`);
	} catch {}
	try {
		const stat = readFileSync(`/proc/${ppid}/stat`, "utf8");
		const afterComm = stat.slice(stat.lastIndexOf(")") + 2).split(" ");
		if (afterComm[19]) parts.push(`t${afterComm[19]}`);
	} catch {}
	try {
		parts.push(`c${Math.trunc(statSync(`/proc/${ppid}`).ctimeMs)}`);
	} catch {}
	return parts.join("-");
}

/**
 * Emit the resolved browser binary and version once per test run (coordinated
 * across sibling `node --test` worker processes via an O_EXCL marker keyed by
 * the shared parent process identity).
 */
export function announceChromeOnce(
	chromeBin,
	{
		markerDir = defaultAnnounceDir,
		runId = computeAnnounceRunId(),
		versionFn = getChromeVersion,
		writeFn = (line) => process.stderr.write(`${line}\n`),
	} = {},
) {
	if (!chromeBin) return false;
	const memKey = `${markerDir}:${runId}`;
	if (announcedRunKeys.has(memKey)) return false;

	try {
		mkdirSync(markerDir, { recursive: true });
		// Sweep stale markers older than 2 hours so aborted runs leave no clutter.
		const cutoff = Date.now() - 2 * 60 * 60 * 1000;
		for (const name of readdirSync(markerDir)) {
			if (!name.endsWith(".flag")) continue;
			const full = path.join(markerDir, name);
			try {
				if (statSync(full).mtimeMs < cutoff) rmSync(full, { force: true });
			} catch {}
		}
		const marker = path.join(markerDir, `chrome-${runId.replace(/[^a-zA-Z0-9._-]/g, "_")}.flag`);
		const fd = openSync(marker, "wx");
		closeSync(fd);
	} catch (err) {
		if (err && typeof err === "object" && "code" in err && err.code === "EEXIST") {
			announcedRunKeys.add(memKey);
			return false;
		}
		// If the marker directory cannot be written, still fall back to once-per-process.
	}

	announcedRunKeys.add(memKey);
	const version = versionFn(chromeBin);
	writeFn(`# headless browser: ${chromeBin} (${version})`);
	return true;
}

let cachedChromeBin;

/** Locate a headless Chromium binary (CHROME_PATH, Playwright shell, or PATH) and announce it once. */
export function findHeadlessChrome() {
	if (cachedChromeBin === undefined) {
		cachedChromeBin = resolveHeadlessChrome();
	}
	if (cachedChromeBin) {
		announceChromeOnce(cachedChromeBin);
	}
	return cachedChromeBin;
}

/**
 * Serve a built static `distDir` on 127.0.0.1 with an ephemeral port.
 * Missing paths serve `404.html` with HTTP 404 when present.
 * Optional `onRequest(req, res, { pathname, urlObj })` may handle custom routes
 * and return `true` when it has ended the response.
 */
export async function startStaticServer(distDir, { mimeTypes = MIME_TYPES, onRequest, transformHtml } = {}) {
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
			let content = await readFile(filePath);
			if (ext === ".html" && typeof transformHtml === "function") {
				content = Buffer.from(transformHtml(content.toString("utf8"), urlObj), "utf8");
			}
			res.writeHead(200, { "content-type": mimeTypes[ext] ?? "application/octet-stream" });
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
		close: () =>
			new Promise((resolve) => {
				server.closeAllConnections?.();
				server.close(resolve);
			}),
	};
}

/**
 * Launch one headless Chromium instance speaking Chrome DevTools Protocol over
 * WebSocket so tests can navigate, resize viewports, scroll, click, press keys,
 * and evaluate expressions in a single fast browser process.
 *
 * `readyTimeoutMs` only bounds the wait: the first start on a fresh CI machine
 * can take longer than 15 s. A browser that fails to come up is ended before the
 * error is passed on, because its open pipes would keep the test run alive.
 * Pass `failOnNotFound: true` to throw from `goto` on HTTP 404 unless the call
 * opts in with `{ allowNotFound: true }`.
 */
export async function launchCdpBrowser(chromeBin, { readyTimeoutMs = patience(60_000), failOnNotFound = false } = {}) {
	const proc = spawn(
		chromeBin,
		[
			"--headless",
			"--no-sandbox",
			"--disable-gpu",
			"--disable-dev-shm-usage",
			"--no-first-run",
			"--no-default-browser-check",
			"--hide-scrollbars",
			"--remote-debugging-port=0",
			"about:blank",
		],
		{ stdio: ["ignore", "pipe", "pipe"] },
	);
	try {
		return await connectCdp(proc, readyTimeoutMs, { failOnNotFound });
	} catch (err) {
		await endProcess(proc);
		throw err;
	}
}

/**
 * Run `body` with JavaScript switched off in the page itself, so `<noscript>`
 * applies as in a real browser. Promises never settle there: the driver's own
 * `goto`, `setViewport` and `eval` would wait for ever, these do not.
 */
export async function withoutScript(browser, body, { failOnNotFound = false } = {}) {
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
			if (failOnNotFound && !allowNotFound) {
				const status = await page.eval(`performance.getEntriesByType("navigation")[0]?.responseStatus ?? 200`);
				if (status === 404) {
					throw new Error(`Unexpected HTTP 404 navigating to ${url}`);
				}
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

async function endProcess(proc) {
	if (proc.exitCode !== null || proc.signalCode !== null || proc.pid === undefined) return;
	const gone = new Promise((resolve) => proc.once("exit", resolve));
	proc.kill("SIGKILL");
	await gone;
}

async function connectCdp(proc, readyTimeoutMs, { failOnNotFound }) {
	const wsUrl = await new Promise((resolve, reject) => {
		let stderrBuf = "";
		const timer = setTimeout(() => {
			reject(new Error(`Timed out waiting for Chromium CDP endpoint. stderr:\n${stderrBuf}`));
		}, readyTimeoutMs);
		proc.stderr.on("data", (chunk) => {
			stderrBuf += chunk.toString("utf8");
			const m = stderrBuf.match(/DevTools listening on (ws:\/\/[^\s]+)/);
			if (m) {
				clearTimeout(timer);
				resolve(m[1]);
			}
		});
		proc.once("error", (err) => {
			clearTimeout(timer);
			reject(err);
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

	function onceEvent(method, timeoutMs = patience(15_000)) {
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
	// A page without focus may not read the clipboard; full Chromium starts without it.
	await send("Emulation.setFocusEmulationEnabled", { enabled: true });

	const driver = {
		send,
		/** The parameters of the next CDP event of that name; subscribe before causing it. */
		nextEvent: onceEvent,
		async setViewport(width, height) {
			await send("Emulation.setDeviceMetricsOverride", {
				width,
				height,
				deviceScaleFactor: 1,
				mobile: width < 768,
			});
			await send("Runtime.evaluate", {
				expression: "new Promise(r => requestAnimationFrame(() => r()))",
				awaitPromise: true,
			});
		},
		async waitForFonts() {
			await send("Runtime.evaluate", {
				expression:
					"(async () => { if (document.fonts && document.fonts.ready) await document.fonts.ready; await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))); })()",
				awaitPromise: true,
			});
		},
		async goto(url, { allowNotFound = false } = {}) {
			const loaded = onceEvent("Page.loadEventFired");
			await send("Page.navigate", { url });
			await loaded;
			// Wait for web fonts and two layout frames before any measurement.
			await send("Runtime.evaluate", {
				expression:
					"(async () => { if (document.fonts && document.fonts.ready) await document.fonts.ready; await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))); })()",
				awaitPromise: true,
			});
			if (failOnNotFound && !allowNotFound) {
				const status = await driver.eval(`performance.getEntriesByType("navigation")[0]?.responseStatus ?? 200`);
				if (status === 404) {
					throw new Error(`Unexpected HTTP 404 navigating to ${url}`);
				}
			}
		},
		async eval(expression) {
			const res = await send("Runtime.evaluate", {
				expression,
				returnByValue: true,
				awaitPromise: true,
			});
			if (res.exceptionDetails) {
				const { text, exception } = res.exceptionDetails;
				throw new Error(`CDP eval error: ${text} ${exception?.description ?? exception?.value ?? ""}`.trim());
			}
			return res.result?.value;
		},
		async close() {
			try {
				ws.close();
			} catch {}
			await endProcess(proc);
		},
	};
	return driver;
}
