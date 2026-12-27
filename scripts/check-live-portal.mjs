#!/usr/bin/env node
// Read-only end-to-end live check for any static portal of the platform.
// Fetches sitemap.xml, one page of every kind plus a deterministic sample of
// the rest strictly one connection at a time with a neutral User-Agent, checking
// status, content types, security & cache headers, CSP script hashes, HTTP->HTTPS
// 301 redirect keeping path and query, 404 page, TLS expiry (>= 14 days),
// release label named by the page, and every internal link on the start page.

import { createHash } from "node:crypto";
import { readFileSync, statSync } from "node:fs";
import http from "node:http";
import https from "node:https";
import { isIP } from "node:net";
import path from "node:path";
import process from "node:process";
import tls from "node:tls";
import { fileURLToPath } from "node:url";

const NEUTRAL_USER_AGENT = "PortalLiveCheck/1.0";
const RELEASE_LABEL_RE = /\b[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+\b/;
const ISO_DATETIME_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/;
const EXEC_SCRIPT_TYPES = new Set(["", "module", "text/javascript", "application/javascript"]);

function usage() {
	console.error(
		"Usage: node scripts/check-live-portal.mjs (--instance <file-or-dir> [--portal <name>] | <base-url>)\n" +
			"         [--label <YYYY-MM-DD.N>] [--data-time <iso>] [--check-feeds] [--http-url <url>]\n" +
			"         [--sample-size <n>] [--timeout-ms <ms>] [--retry-pause-ms <ms>] [--max-duration-ms <ms>]\n" +
			"         [--max-attempts <n>] [--min-cert-days <n>] [--ca-file <pem>]",
	);
	process.exit(2);
}

/** Read `[portal].site` or `[portals.<name>].site` from an instance.toml file. */
export function readPortalSiteFromInstance(targetPath, portalName = "") {
	let filePath = path.resolve(targetPath);
	try {
		if (statSync(filePath).isDirectory()) filePath = path.join(filePath, "instance.toml");
	} catch {
		throw new Error(`Instance path not found: ${targetPath}`);
	}
	const wantSection = portalName && portalName !== "haushalt" ? `portals.${portalName}` : "portal";
	let section = "";
	for (const rawLine of readFileSync(filePath, "utf8").split(/\r?\n/)) {
		const line = rawLine.replace(/#.*$/, "").trim();
		if (!line) continue;
		const secMatch = line.match(/^\[([^\]]+)\]$/);
		if (secMatch) {
			section = secMatch[1].trim();
			continue;
		}
		if (section !== wantSection) continue;
		const kv = line.match(/^site\s*=\s*(?:"([^"]+)"|'([^']+)')$/);
		if (kv) {
			const url = (kv[1] ?? kv[2]).trim().replace(/\/+$/, "");
			const parsed = new URL(url);
			if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
				throw new Error(`${filePath}: invalid scheme in [${wantSection}].site: ${url}`);
			}
			return url;
		}
	}
	throw new Error(`${filePath}: missing required [${wantSection}].site entry.`);
}

function parseArgs(argv) {
	const opts = {
		baseUrl: "", instance: "", portal: "", expectedLabel: "", expectedDataTime: "", checkFeeds: false, httpUrl: "", caFile: "",
		sampleSize: 20, maxAttempts: 3, minCertDays: 14,
		timeoutMs: Number(process.env.LIVE_CHECK_TIMEOUT_MS ?? 30_000),
		retryPauseMs: Number(process.env.LIVE_CHECK_RETRY_PAUSE_MS ?? 2_000),
		maxDurationMs: Number(process.env.LIVE_CHECK_MAX_DURATION_MS ?? 480_000),
	};
	const strFlags = { "--instance": "instance", "--portal": "portal", "--label": "expectedLabel", "--data-time": "expectedDataTime", "--http-url": "httpUrl", "--ca-file": "caFile" };
	const intFlags = { "--sample-size": "sampleSize", "--timeout-ms": "timeoutMs", "--retry-pause-ms": "retryPauseMs", "--max-duration-ms": "maxDurationMs", "--max-attempts": "maxAttempts", "--min-cert-days": "minCertDays" };
	for (let i = 0; i < argv.length; i += 1) {
		const arg = argv[i];
		if (arg === "-h" || arg === "--help") usage();
		if (arg === "--check-feeds") {
			opts.checkFeeds = true;
		} else if (Object.hasOwn(strFlags, arg)) {
			if (i + 1 >= argv.length) usage();
			opts[strFlags[arg]] = argv[++i];
		} else if (Object.hasOwn(intFlags, arg)) {
			if (i + 1 >= argv.length) usage();
			opts[intFlags[arg]] = Number.parseInt(argv[++i], 10);
		} else if (arg.startsWith("-") || opts.baseUrl) usage();
		else opts.baseUrl = arg.replace(/\/+$/, "");
	}
	if (!opts.baseUrl && opts.instance) opts.baseUrl = readPortalSiteFromInstance(opts.instance, opts.portal);
	if (!opts.baseUrl) usage();
	return opts;
}

const hdr = (headers, name) => {
	const v = headers[name.toLowerCase()];
	return Array.isArray(v) ? v.join(", ") : typeof v === "string" ? v : "";
};
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function extractInlineScripts(html) {
	const out = [];
	for (const m of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)) {
		if (!m[2] || /\bsrc\s*=/i.test(m[1])) continue;
		const tm = m[1].match(/\btype\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))/i);
		const mime = (tm?.[1] ?? tm?.[2] ?? tm?.[3] ?? "").trim().toLowerCase();
		if (EXEC_SCRIPT_TYPES.has(mime)) out.push(m[2].replaceAll("\r\n", "\n"));
	}
	return out;
}

/** Extract a release label named by a page (meta tag, attribute, or release section). */
export function extractPageReleaseLabel(html) {
	const meta =
		html.match(/<meta\b[^>]*\bname=["']data-release["'][^>]*\bcontent=["']([^"']+)["']/i) ??
		html.match(/<meta\b[^>]*\bcontent=["']([^"']+)["'][^>]*\bname=["']data-release["']/i);
	if (meta) return meta[1].match(RELEASE_LABEL_RE)?.[0] ?? null;
	const attr = html.match(/\bdata-release-label=["']([^"']+)["']/i);
	if (attr) return attr[1].match(RELEASE_LABEL_RE)?.[0] ?? null;
	const sec = html.match(/<section\b[^>]*\bdata-release-section\b[^>]*>([\s\S]*?)<\/section>/i);
	return sec ? (sec[1].match(RELEASE_LABEL_RE)?.[0] ?? null) : null;
}

/** Extract the data timestamp named by a page (`<meta name="data-written-at" content="...">`). */
export function extractPageDataTime(html) {
	const meta =
		html.match(/<meta\b[^>]*\bname=["']data-written-at["'][^>]*\bcontent=["']([^"']+)["']/i) ??
		html.match(/<meta\b[^>]*\bcontent=["']([^"']+)["'][^>]*\bname=["']data-written-at["']/i);
	if (!meta) return null;
	const val = meta[1].trim();
	return ISO_DATETIME_RE.test(val) && !Number.isNaN(Date.parse(val)) ? val : null;
}

/** Group a URL pathname into a portal-agnostic page kind (including depth-3 sub-pages). */
export function classifyPageKind(pathname) {
	const clean = pathname.replace(/^\/+|\/+$/g, "");
	if (!clean) return "root";
	const parts = clean.split("/");
	if (parts[0] === "en") {
		if (parts.length === 1) return "en/root";
		if (parts.length === 2) return `en/${parts[1]}`;
		return parts.length === 3 ? `en/${parts[1]}/*` : `en/${parts[1]}/*/*`;
	}
	if (parts.length === 1) return parts[0];
	return parts.length === 2 ? `${parts[0]}/*` : `${parts[0]}/*/*`;
}

/** Select one representative page per kind plus a deterministic sample of the rest. */
export function selectSitemapPages(urls, sampleSize) {
	const sorted = [...new Set(urls)].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
	const representatives = [];
	const seenKinds = new Set();
	const remaining = [];
	for (const url of sorted) {
		const kind = classifyPageKind(new URL(url).pathname);
		if (!seenKinds.has(kind)) {
			seenKinds.add(kind);
			representatives.push({ url, kind });
		} else {
			remaining.push(url);
		}
	}
	const sample = [];
	if (sampleSize > 0 && remaining.length > 0) {
		if (remaining.length <= sampleSize) sample.push(...remaining);
		else {
			for (let i = 0; i < sampleSize; i += 1) {
				sample.push(remaining[Math.floor((i * remaining.length) / sampleSize)]);
			}
		}
	}
	return { representatives, sample };
}

const RELEASE_DATA_PATH_RE = /^\/daten\/[a-z0-9_-]+\/[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+\/.+/;

function extractLinks(html, baseOrigin) {
	const internal = new Set();
	const assets = new Set();
	const ics = new Set();
	const llms = new Set();
	const openApi = new Set();
	const releaseFiles = new Set();
	for (const m of html.matchAll(/<a\b[^>]*\bhref=["']([^"']+)["']/gi)) {
		const raw = m[1].trim();
		if (!raw || raw.startsWith("#") || /^(?:mailto:|tel:|data:|javascript:)/i.test(raw)) continue;
		let resolved;
		try {
			resolved = new URL(raw, baseOrigin);
		} catch {
			continue;
		}
		if (resolved.origin !== baseOrigin) continue;
		resolved.hash = "";
		internal.add(resolved.href);
		if (resolved.pathname.endsWith(".ics")) ics.add(resolved.href);
		if (resolved.pathname === "/llms.txt" || resolved.pathname === "/en/llms.txt") llms.add(resolved.href);
		if (resolved.pathname === "/openapi.yaml") openApi.add(resolved.href);
		if (RELEASE_DATA_PATH_RE.test(resolved.pathname) && !resolved.pathname.endsWith(".html")) {
			releaseFiles.add(resolved.href);
		}
	}
	for (const m of html.matchAll(/\b(?:href|src)=["'](\/_astro\/[^"']+)["']/gi)) {
		assets.add(new URL(m[1], baseOrigin).href);
	}
	return {
		internal: [...internal].sort(),
		assets: [...assets].sort(),
		ics: [...ics].sort(),
		llms: [...llms].sort(),
		openApi: [...openApi].sort(),
		releaseFiles: [...releaseFiles].sort(),
	};
}

function checkTlsCertificate({ host, port, ca, timeoutMs, minCertDays }) {
	return new Promise((resolve, reject) => {
		const socket = tls.connect({ host, port, ...(isIP(host) ? {} : { servername: host }), rejectUnauthorized: true, ca });
		const timer = setTimeout(() => socket.destroy(new Error(`TLS timed out after ${timeoutMs}ms`)), timeoutMs);
		socket.once("secureConnect", () => {
			clearTimeout(timer);
			const cert = socket.getPeerCertificate();
			socket.end();
			if (!cert?.valid_to) return reject(new Error("No readable leaf certificate"));
			const expiresAt = Date.parse(cert.valid_to);
			if (Number.isNaN(expiresAt)) return reject(new Error(`Invalid cert expiry: ${cert.valid_to}`));
			const daysLeft = (expiresAt - Date.now()) / 86_400_000;
			if (daysLeft < minCertDays) {
				return reject(new Error(`TLS cert expires in ${daysLeft.toFixed(1)} days (< ${minCertDays})`));
			}
			resolve({ validTo: cert.valid_to, daysLeft });
		});
		socket.once("error", (err) => {
			clearTimeout(timer);
			reject(err);
		});
	});
}

/** Run the live portal check and return `{ ok, passCount, failures }`. */
export async function runLivePortalCheck(opts) {
	const base = new URL(opts.baseUrl);
	const origin = base.origin;
	const ca = opts.caFile ? readFileSync(opts.caFile) : undefined;
	const httpAgent = new http.Agent({ keepAlive: true, maxSockets: 1 });
	const httpsAgent = new https.Agent({ keepAlive: true, maxSockets: 1, ca });
	const deadline = Date.now() + opts.maxDurationMs;

	const failures = [];
	let passCount = 0;
	let budgetLogged = false;
	const pass = (msg) => {
		passCount += 1;
		console.log(`[OK]   ${msg}`);
	};
	const fail = (msg) => {
		failures.push(msg);
		console.error(`[FAIL] ${msg}`);
	};
	const skip = (msg) => console.log(`[SKIP] ${msg}`);
	const remainingMs = () => deadline - Date.now();
	const checkBudget = () => {
		if (remainingMs() <= 0) {
			if (!budgetLogged) {
				budgetLogged = true;
				fail(`Overall time budget (${opts.maxDurationMs}ms) exceeded; stopping remaining checks`);
			}
			return false;
		}
		return true;
	};

	const singleGet = (urlStr) =>
		new Promise((resolve, reject) => {
			const rem = remainingMs();
			if (rem <= 0) return reject(new Error("Overall time budget exceeded"));
			const timeout = Math.max(1, Math.min(opts.timeoutMs, rem));
			const parsed = new URL(urlStr);
			const isHttps = parsed.protocol === "https:";
			let settled = false;
			let wallTimer;
			const finish = (err, val) => {
				if (settled) return;
				settled = true;
				clearTimeout(wallTimer);
				if (err) reject(err);
				else resolve(val);
			};
			const req = (isHttps ? https : http).request(
				parsed,
				{
					method: "GET",
					agent: isHttps ? httpsAgent : httpAgent,
					headers: { "user-agent": NEUTRAL_USER_AGENT, accept: "*/*" },
				},
				(res) => {
					const chunks = [];
					res.on("data", (c) => chunks.push(c));
					res.on("aborted", () => finish(new Error("Truncated HTTP response (aborted)")));
					res.on("error", (err) => finish(err));
					res.on("close", () => {
						if (!res.complete) finish(new Error("Truncated HTTP response (connection closed early)"));
					});
					res.on("end", () => {
						if (!res.complete) return finish(new Error("Truncated HTTP response (incomplete body)"));
						finish(null, { status: res.statusCode ?? 0, headers: res.headers, body: Buffer.concat(chunks).toString("utf8") });
					});
				},
			);
			wallTimer = setTimeout(() => {
				const err = new Error(`Request timed out after ${timeout}ms`);
				req.destroy(err);
				finish(err);
			}, timeout);
			req.on("error", (err) => finish(err));
			req.end();
		});

	async function fetchWithRetry(urlStr, { retryOn404 = false, predicate = null } = {}) {
		let lastResp = null;
		let lastErr = null;
		for (let attempt = 1; attempt <= opts.maxAttempts; attempt += 1) {
			if (!checkBudget()) return { ok: false, status: 0, headers: {}, body: "", error: "budget exceeded" };
			try {
				const resp = await singleGet(urlStr);
				lastResp = resp;
				lastErr = null;
				const transient =
					resp.status === 429 || (resp.status >= 500 && resp.status <= 599) || (retryOn404 && resp.status === 404);
				if (!transient && (!predicate || predicate(resp))) return { ok: true, ...resp };
			} catch (err) {
				lastResp = null;
				lastErr = err instanceof Error ? err.message : String(err);
			}
			if (attempt < opts.maxAttempts && opts.retryPauseMs > 0) {
				const factor = lastResp === null ? (attempt === 1 ? 10 : 60) : attempt;
				const pause = Math.min(opts.retryPauseMs * factor, Math.max(0, remainingMs()));
				if (pause <= 0) break;
				await sleep(pause);
			}
		}
		return lastResp ? { ok: false, ...lastResp } : { ok: false, status: 0, headers: {}, body: "", error: lastErr };
	}

	function evaluateSecurityHeaders(headers, htmlBody = null) {
		const hsts = hdr(headers, "strict-transport-security");
		const perm = hdr(headers, "permissions-policy");
		const csp = hdr(headers, "content-security-policy");
		const scriptSrc = csp.split(";").map((s) => s.trim()).find((d) => d.startsWith("script-src ")) ?? "";
		const checks = [
			[hsts.includes("max-age=31536000") && !/includesubdomains|preload/i.test(hsts), `Strict-Transport-Security (${hsts})`, `Strict-Transport-Security invalid: '${hsts || "<missing>"}'`],
			[hdr(headers, "x-content-type-options").toLowerCase() === "nosniff", "X-Content-Type-Options nosniff", "X-Content-Type-Options expected nosniff"],
			[hdr(headers, "referrer-policy").toLowerCase() === "strict-origin-when-cross-origin", "Referrer-Policy strict-origin-when-cross-origin", "Referrer-Policy invalid"],
			[perm.includes("camera=()") && perm.includes("geolocation=()") && perm.includes("microphone=()"), "Permissions-Policy present", `Permissions-Policy invalid: '${perm || "<missing>"}'`],
			[csp.includes("default-src 'self'") && scriptSrc.startsWith("script-src 'self'") && !scriptSrc.includes("'unsafe-inline'") && csp.includes("object-src 'none'") && csp.includes("frame-ancestors 'none'"), "Content-Security-Policy valid", `Content-Security-Policy invalid: '${csp || "<missing>"}'`],
		];
		if (htmlBody !== null) {
			const scripts = extractInlineScripts(htmlBody);
			const missing = scripts
				.map((b) => `'sha256-${createHash("sha256").update(b).digest("base64")}'`)
				.filter((tok) => !scriptSrc.includes(tok));
			if (missing.length > 0) checks.push([false, "", `CSP script-src missing hash ${missing.join(", ")}`]);
			else if (scripts.length > 0) checks.push([true, `CSP script-src matches ${scripts.length} inline script hash(es)`, ""]);
		}
		return checks;
	}

	function checkSecurityHeaders(label, headers, htmlBody = null) {
		for (const [ok, okMsg, failMsg] of evaluateSecurityHeaders(headers, htmlBody)) {
			(ok ? pass : fail)(`${label}: ${ok ? okMsg : failMsg}`);
		}
	}

	function checkShortCache(label, headers) {
		const cc = hdr(headers, "cache-control").toLowerCase();
		const m = cc.match(/max-age=(\d+)/);
		if (!cc.includes("immutable") && (cc.includes("no-cache") || (m && Number.parseInt(m[1], 10) <= 3600))) {
			pass(`${label}: short Cache-Control (${cc})`);
		} else {
			fail(`${label}: expected short Cache-Control without immutable, got '${cc || "<missing>"}'`);
		}
	}

	const isStartPath = (pathname) => pathname === "/" || pathname === "/en/";
	const makeLabelReadyPredicate = (requireLabel) => (resp) => {
		const ct = hdr(resp.headers, "content-type").toLowerCase();
		if (resp.status !== 200 || !ct.includes("text/html") || !ct.includes("utf-8")) return false;
		if (!evaluateSecurityHeaders(resp.headers, resp.body).every(([ok]) => ok)) return false;
		if (opts.expectedLabel) {
			const found = extractPageReleaseLabel(resp.body);
			if (requireLabel ? found !== opts.expectedLabel : found !== null && found !== opts.expectedLabel) return false;
		}
		if (opts.expectedDataTime) {
			const foundTime = extractPageDataTime(resp.body);
			if (requireLabel ? foundTime !== opts.expectedDataTime : foundTime !== null && foundTime !== opts.expectedDataTime) {
				return false;
			}
		}
		return true;
	};

	try {
		console.log(`=== Live portal check: ${origin} ===`);
		const verifiedOk = new Map();

		const homeUrl = `${origin}/`;
		const homeRes = await fetchWithRetry(homeUrl, { retryOn404: true, predicate: makeLabelReadyPredicate(true) });
		if (homeRes.status === 200) {
			pass("GET / -> 200");
			verifiedOk.set(homeUrl, homeRes);
			const ct = hdr(homeRes.headers, "content-type").toLowerCase();
			if (ct.includes("text/html") && ct.includes("utf-8")) pass("GET /: Content-Type text/html; utf-8");
			else fail(`GET /: expected text/html; utf-8, got '${ct || "<missing>"}'`);
			checkShortCache("page /", homeRes.headers);
			checkSecurityHeaders("page /", homeRes.headers, homeRes.body);
		} else {
			fail(`GET / expected 200, got ${homeRes.status} (${homeRes.error ?? "bad status"})`);
		}

		const robotsRes = await fetchWithRetry(`${origin}/robots.txt`, { retryOn404: true });
		const wantSitemap = `Sitemap: ${origin}/sitemap.xml`;
		if (robotsRes.status === 200 && robotsRes.body.split(/\r?\n/).some((l) => l.trim() === wantSitemap)) {
			pass(`robots.txt declares ${wantSitemap}`);
		} else {
			fail(`robots.txt check failed (HTTP ${robotsRes.status}, missing '${wantSitemap}')`);
		}

		const sitemapRes = await fetchWithRetry(`${origin}/sitemap.xml`, { retryOn404: true });
		const sitemapUrls = [];
		if (sitemapRes.status === 200) {
			const ct = hdr(sitemapRes.headers, "content-type").toLowerCase();
			if (ct.includes("xml")) pass(`GET /sitemap.xml -> 200 (${ct})`);
			else fail(`GET /sitemap.xml expected xml Content-Type, got '${ct || "<missing>"}'`);
			for (const m of sitemapRes.body.matchAll(/<loc>([^<]+)<\/loc>/g)) sitemapUrls.push(m[1].trim());
			if (sitemapUrls.length === 0) fail("sitemap.xml contains no <loc> entries");
			else {
				const foreign = sitemapUrls.find((u) => !u.startsWith(`${origin}/`));
				if (foreign) fail(`sitemap.xml contains URL outside ${origin}: ${foreign}`);
				else pass(`sitemap.xml lists ${sitemapUrls.length} URL(s) on ${origin}`);
			}
		} else {
			fail(`GET /sitemap.xml expected 200, got ${sitemapRes.status}`);
		}

		const discoveredIcs = new Set();
		const discoveredAssets = new Set();
		const discoveredLlms = new Set();
		const discoveredOpenApi = new Set();
		const discoveredReleaseFiles = new Set();
		const collectLinks = (html) => {
			const links = extractLinks(html, origin);
			for (const a of links.assets) discoveredAssets.add(a);
			for (const i of links.ics) discoveredIcs.add(i);
			for (const l of links.llms) discoveredLlms.add(l);
			for (const o of links.openApi) discoveredOpenApi.add(o);
			for (const r of links.releaseFiles) discoveredReleaseFiles.add(r);
			return links;
		};
		const homeLinks = homeRes.status === 200 ? collectLinks(homeRes.body) : { internal: [], assets: [], ics: [] };

		const { representatives, sample } = selectSitemapPages(sitemapUrls, opts.sampleSize);
		const releaseLabelsFound = new Map();
		const dataTimesFound = new Map();
		const checkedStartPages = new Set();
		const recordLabel = (pathname, html) => {
			if (isStartPath(pathname)) checkedStartPages.add(pathname);
			const found = extractPageReleaseLabel(html);
			if (found) releaseLabelsFound.set(pathname, found);
			const foundTime = extractPageDataTime(html);
			if (foundTime) dataTimesFound.set(pathname, foundTime);
		};
		if (homeRes.status === 200) recordLabel("/", homeRes.body);

		for (const { url, kind } of representatives) {
			if (!checkBudget()) break;
			const pathname = new URL(url).pathname;
			const res =
				verifiedOk.get(url) ??
				(await fetchWithRetry(url, { retryOn404: true, predicate: makeLabelReadyPredicate(isStartPath(pathname)) }));
			if (res.status !== 200) {
				fail(`Kind '${kind}' (${pathname}): expected 200, got ${res.status}`);
				continue;
			}
			if (!verifiedOk.has(url)) {
				verifiedOk.set(url, res);
				pass(`Kind '${kind}' (${pathname}) -> 200`);
				const ct = hdr(res.headers, "content-type").toLowerCase();
				if (!ct.includes("text/html") || !ct.includes("utf-8")) {
					fail(`Kind '${kind}' (${pathname}): expected text/html; utf-8, got '${ct || "<missing>"}'`);
				}
				checkShortCache(`kind ${kind}`, res.headers);
				checkSecurityHeaders(`kind ${kind}`, res.headers, res.body);
			}
			recordLabel(pathname, res.body);
			collectLinks(res.body);
		}

		let sampleOk = 0;
		for (const url of sample) {
			if (!checkBudget()) break;
			const pathname = new URL(url).pathname;
			const res = verifiedOk.get(url) ?? (await fetchWithRetry(url, { retryOn404: true }));
			const ct = hdr(res.headers, "content-type").toLowerCase();
			if (res.status !== 200 || !ct.includes("text/html") || !ct.includes("utf-8")) {
				fail(`Sitemap sample ${pathname}: expected 200 text/html; utf-8, got ${res.status} '${ct || "<missing>"}'`);
				continue;
			}
			verifiedOk.set(url, res);
			sampleOk += 1;
		}
		if (sample.length > 0 && sampleOk === sample.length) {
			pass(`Sitemap sample (${sampleOk}/${sample.length}) all returned 200 text/html; utf-8`);
		}

		if (opts.expectedLabel) {
			for (const sp of checkedStartPages) {
				if (!releaseLabelsFound.has(sp)) {
					fail(`Start page ${sp} is missing release label '${opts.expectedLabel}'`);
				}
			}
			if (releaseLabelsFound.size === 0) fail(`No fetched page named release label '${opts.expectedLabel}'`);
			for (const [p, found] of releaseLabelsFound.entries()) {
				if (found === opts.expectedLabel) pass(`Page ${p} names expected release label ${found}`);
				else fail(`Page ${p} names release label ${found}, expected ${opts.expectedLabel}`);
			}
		} else if (releaseLabelsFound.size > 0) {
			for (const sp of checkedStartPages) {
				if (!releaseLabelsFound.has(sp)) fail(`Start page ${sp} is missing release label`);
			}
			const distinct = [...new Set(releaseLabelsFound.values())];
			if (distinct.length === 1) pass(`Consistent release label (${distinct[0]}) across ${releaseLabelsFound.size} page(s)`);
			else fail(`Conflicting release labels: ${JSON.stringify([...releaseLabelsFound.entries()])}`);
		}

		if (opts.expectedDataTime) {
			for (const sp of checkedStartPages) {
				if (!dataTimesFound.has(sp)) {
					fail(`Start page ${sp} is missing data time '${opts.expectedDataTime}'`);
				}
			}
			if (dataTimesFound.size === 0) fail(`No fetched page named data time '${opts.expectedDataTime}'`);
			for (const [p, found] of dataTimesFound.entries()) {
				if (found === opts.expectedDataTime) pass(`Page ${p} names expected data time ${found}`);
				else fail(`Page ${p} names data time ${found}, expected ${opts.expectedDataTime}`);
			}
		} else if (!opts.expectedLabel && dataTimesFound.size > 0) {
			for (const sp of checkedStartPages) {
				if (!dataTimesFound.has(sp)) fail(`Start page ${sp} is missing data time`);
			}
			const distinctTimes = [...new Set(dataTimesFound.values())];
			if (distinctTimes.length === 1) pass(`Consistent data time (${distinctTimes[0]}) across ${dataTimesFound.size} page(s)`);
			else fail(`Conflicting data times: ${JSON.stringify([...dataTimesFound.entries()])}`);
		}

		if (homeRes.status === 200 && checkBudget()) {
			let internalOk = 0;
			for (const href of homeLinks.internal) {
				if (!checkBudget()) break;
				const pathname = new URL(href).pathname;
				const res = verifiedOk.get(href) ?? (await fetchWithRetry(href, { retryOn404: true }));
				const ct = hdr(res.headers, "content-type").toLowerCase();
				const wantType = pathname.endsWith(".ics") ? "text/calendar" : "text/html";
				if (res.status !== 200 || !ct.includes(wantType) || !ct.includes("utf-8")) {
					fail(`Start-page link ${pathname}: expected 200 ${wantType}; utf-8, got ${res.status} '${ct || "<missing>"}'`);
					continue;
				}
				verifiedOk.set(href, res);
				internalOk += 1;
			}
			if (homeLinks.internal.length === 0) fail("Start page / contains no internal links");
			else if (internalOk === homeLinks.internal.length) pass(`All ${internalOk} internal link(s) on / answered 200`);
		}

		const firstAsset = [...discoveredAssets][0];
		if (firstAsset && checkBudget()) {
			const assetPath = new URL(firstAsset).pathname;
			const assetRes = await fetchWithRetry(firstAsset, { retryOn404: true });
			const cc = hdr(assetRes.headers, "cache-control").toLowerCase();
			const maxAge = Number.parseInt(cc.match(/max-age=(\d+)/)?.[1] ?? "0", 10);
			if (assetRes.status === 200 && cc.includes("immutable") && maxAge >= 86400) {
				pass(`Asset ${assetPath}: 200 immutable Cache-Control (${cc})`);
			} else {
				fail(`Asset ${assetPath}: expected 200 immutable max-age>=86400, got ${assetRes.status} '${cc || "<missing>"}'`);
			}
		}
		for (const icsUrl of discoveredIcs) {
			if (!checkBudget()) break;
			const icsPath = new URL(icsUrl).pathname;
			const icsReady = (r) => r.status === 200 && hdr(r.headers, "content-type").toLowerCase().includes("text/calendar");
			const icsRes = verifiedOk.get(icsUrl) ?? (await fetchWithRetry(icsUrl, { retryOn404: true, predicate: icsReady }));
			const ct = hdr(icsRes.headers, "content-type").toLowerCase();
			if (icsRes.status === 200 && ct.includes("text/calendar") && ct.includes("utf-8")) pass(`Calendar ${icsPath}: 200 (${ct})`);
			else fail(`Calendar ${icsPath}: expected 200 text/calendar; utf-8, got ${icsRes.status} '${ct || "<missing>"}'`);
		}
		for (const llmsUrl of discoveredLlms) {
			if (!checkBudget()) break;
			const llmsPath = new URL(llmsUrl).pathname;
			const res = await fetchWithRetry(llmsUrl, { retryOn404: true });
			const ct = hdr(res.headers, "content-type").toLowerCase();
			const acao = hdr(res.headers, "access-control-allow-origin").trim();
			if (res.status === 200 && ct.includes("text/plain") && ct.includes("utf-8") && res.body.trim().startsWith("# ")) {
				pass(`Guide ${llmsPath}: 200 (${ct})`);
				checkShortCache(`guide ${llmsPath}`, res.headers);
				if (acao === "*") pass(`Guide ${llmsPath}: Access-Control-Allow-Origin *`);
				else fail(`Guide ${llmsPath}: expected Access-Control-Allow-Origin '*', got '${acao || "<missing>"}'`);
			} else {
				fail(`Guide ${llmsPath}: expected 200 text/plain; utf-8 starting with '# ', got ${res.status} '${ct || "<missing>"}'`);
			}
		}
		for (const apiSpecUrl of discoveredOpenApi) {
			if (!checkBudget()) break;
			const specPath = new URL(apiSpecUrl).pathname;
			const res = await fetchWithRetry(apiSpecUrl, { retryOn404: true });
			const ct = hdr(res.headers, "content-type").toLowerCase();
			const acao = hdr(res.headers, "access-control-allow-origin").trim();
			if (res.status === 200 && ct.includes("yaml") && ct.includes("utf-8") && /^openapi:/m.test(res.body)) {
				pass(`OpenAPI ${specPath}: 200 (${ct})`);
				checkShortCache(`OpenAPI ${specPath}`, res.headers);
				if (acao === "*") pass(`OpenAPI ${specPath}: Access-Control-Allow-Origin *`);
				else fail(`OpenAPI ${specPath}: expected Access-Control-Allow-Origin '*', got '${acao || "<missing>"}'`);
			} else {
				fail(`OpenAPI ${specPath}: expected 200 yaml; utf-8 with openapi:, got ${res.status} '${ct || "<missing>"}'`);
			}
		}
		const releaseCandidates = [...discoveredReleaseFiles];
		const releaseSample = [
			releaseCandidates.find((u) => u.endsWith("/manifest.json")),
			releaseCandidates.find((u) => /\/api\/v1\/.*\.json$/.test(u)),
			releaseCandidates.find((u) => /\.(?:csv|parquet)$/.test(u)),
		].filter(Boolean);
		for (const dataUrl of releaseSample) {
			if (!checkBudget()) break;
			const dataPath = new URL(dataUrl).pathname;
			const res = await fetchWithRetry(dataUrl, { retryOn404: true });
			const cc = hdr(res.headers, "cache-control").toLowerCase();
			const maxAge = Number.parseInt(cc.match(/max-age=(\d+)/)?.[1] ?? "0", 10);
			const acao = hdr(res.headers, "access-control-allow-origin").trim();
			if (res.status === 200 && cc.includes("immutable") && maxAge >= 86400 && acao === "*") {
				pass(`Release file ${dataPath}: 200 immutable CORS *`);
			} else {
				fail(
					`Release file ${dataPath}: expected 200 immutable max-age>=86400 + CORS *, got status=${res.status}, cc='${cc || "<missing>"}', cors='${acao || "<missing>"}'`,
				);
			}
		}
		if (checkBudget()) {
			const manifestRes = await fetchWithRetry(`${origin}/.deploy-manifest.json`);
			if (manifestRes.status === 403 || manifestRes.status === 404) pass(`GET /.deploy-manifest.json -> ${manifestRes.status} (hidden)`);
			else fail(`GET /.deploy-manifest.json expected 403 or 404, got ${manifestRes.status}`);
		}
		if (checkBudget()) {
			const nfRes = await fetchWithRetry(`${origin}/this-path-does-not-exist-live-check/`);
			const nfCt = hdr(nfRes.headers, "content-type").toLowerCase();
			const hasChrome = /<main\b/i.test(nfRes.body) && /<footer\b/i.test(nfRes.body);
			if (nfRes.status === 404 && nfCt.includes("text/html") && nfCt.includes("utf-8") && hasChrome) {
				pass("GET /this-path-does-not-exist-live-check/ -> 404 with portal 404 page");
				checkSecurityHeaders("404 page", nfRes.headers);
			} else fail(`404 check failed: status=${nfRes.status}, ct='${nfCt || "<missing>"}', chrome=${hasChrome}`);
		}
		const probePath = "/live-check-redirect/?probe=1";
		const httpBase = opts.httpUrl ? opts.httpUrl.replace(/\/+$/, "") : base.protocol === "https:" ? `http://${base.host}` : "";
		if (httpBase && checkBudget()) {
			const expectedLoc = `https://${base.host}${probePath}`;
			const redirRes = await fetchWithRetry(`${httpBase}${probePath}`, {
				predicate: (r) => r.status === 301 && hdr(r.headers, "location") === expectedLoc,
			});
			const loc = hdr(redirRes.headers, "location");
			if (redirRes.status === 301 && loc === expectedLoc) pass(`HTTP redirect -> 301 ${loc}`);
			else fail(`HTTP redirect expected 301 '${expectedLoc}', got ${redirRes.status} '${loc || "<missing>"}'`);
		} else skip("HTTP -> HTTPS 301 redirect (plain HTTP target without --http-url)");
		if (opts.checkFeeds && checkBudget()) {
			const feedsRes = await fetchWithRetry(`${origin}/api/v1/feeds.json`, { retryOn404: true });
			const feedsCt = hdr(feedsRes.headers, "content-type").toLowerCase();
			let feedsList = null;
			if (feedsRes.status === 200 && feedsCt.includes("application/json")) {
				try {
					const parsed = JSON.parse(feedsRes.body);
					if (Array.isArray(parsed?.feeds) && parsed.feeds.length > 0) feedsList = parsed.feeds;
				} catch {
					// handled below
				}
			}
			if (!feedsList) {
				fail(`GET /api/v1/feeds.json failed (HTTP ${feedsRes.status}, ct='${feedsCt || "<missing>"}')`);
			} else {
				pass(`GET /api/v1/feeds.json -> 200 (${feedsList.length} feed(s))`);
				checkShortCache("API /api/v1/feeds.json", feedsRes.headers);
				for (const feed of feedsList) {
					if (!checkBudget()) break;
					const slug = typeof feed?.slug === "string" ? feed.slug : "<unknown>";
					for (const [kind, rawUrl, wantType, checkBody, bodyDesc] of [
						["ics", feed?.ics, "text/calendar", (b) => b.startsWith("BEGIN:VCALENDAR"), "BEGIN:VCALENDAR"],
						["rss", feed?.rss, "application/rss+xml", (b) => /<rss\b/i.test(b), "<rss"],
					]) {
						let parsedUrl;
						try {
							parsedUrl = new URL(String(rawUrl));
						} catch {
							fail(`Feed '${slug}' (${kind}): invalid URL '${rawUrl}'`);
							continue;
						}
						if (parsedUrl.origin !== origin) {
							fail(`Feed '${slug}' (${kind}): URL '${parsedUrl.href}' lies outside ${origin}`);
							continue;
						}
						const feedRes = await fetchWithRetry(parsedUrl.href, {
							retryOn404: true,
							predicate: (r) => r.status === 200 && hdr(r.headers, "content-type").toLowerCase().includes(wantType),
						});
						const ct = hdr(feedRes.headers, "content-type").toLowerCase();
						const hasUtf8 = kind !== "ics" || ct.includes("utf-8");
						if (feedRes.status === 200 && ct.includes(wantType) && hasUtf8 && checkBody(feedRes.body)) {
							pass(`Feed ${parsedUrl.pathname}: 200 ${ct} (${bodyDesc})`);
							checkShortCache(`feed ${parsedUrl.pathname}`, feedRes.headers);
						} else {
							fail(
								`Feed ${parsedUrl.pathname}: expected 200 ${wantType}${kind === "ics" ? "; utf-8" : ""} starting with ${bodyDesc}, got ${feedRes.status} '${ct || "<missing>"}'`,
							);
						}
						if (httpBase && checkBudget()) {
							const httpFeedUrl = `${httpBase}${parsedUrl.pathname}${parsedUrl.search}`;
							const expectedTarget = `https://${base.host}${parsedUrl.pathname}${parsedUrl.search}`;
							const redir = await fetchWithRetry(httpFeedUrl, {
								predicate: (r) => r.status === 301 && hdr(r.headers, "location") === expectedTarget,
							});
							const loc = hdr(redir.headers, "location");
							if (redir.status !== 301 || loc !== expectedTarget) {
								fail(`Feed HTTP redirect ${parsedUrl.pathname}: expected 301 '${expectedTarget}', got ${redir.status} '${loc || "<missing>"}'`);
							} else {
								const followed = await fetchWithRetry(loc, { retryOn404: true });
								const fct = hdr(followed.headers, "content-type").toLowerCase();
								const fUtf8 = kind !== "ics" || fct.includes("utf-8");
								if (followed.status === 200 && fct.includes(wantType) && fUtf8 && checkBody(followed.body)) {
									pass(`Feed HTTP -> HTTPS ${parsedUrl.pathname}: 301 -> 200 ${fct}`);
								} else {
									fail(`Feed HTTP -> HTTPS ${parsedUrl.pathname}: redirected target failed (${followed.status}, '${fct || "<missing>"}')`);
								}
							}
						}
					}
				}
			}
		}
		if (base.protocol === "https:" && checkBudget()) {
			const port = base.port ? Number.parseInt(base.port, 10) : 443;
			let certOk = false;
			let lastErr = "";
			for (let attempt = 1; attempt <= opts.maxAttempts && checkBudget(); attempt += 1) {
				try {
					const info = await checkTlsCertificate({ host: base.hostname, port, ca, timeoutMs: Math.min(opts.timeoutMs, Math.max(100, remainingMs())), minCertDays: opts.minCertDays });
					pass(`TLS certificate valid until ${info.validTo} (${info.daysLeft.toFixed(1)} days remaining)`);
					certOk = true;
					break;
				} catch (err) {
					lastErr = err instanceof Error ? err.message : String(err);
					if (attempt < opts.maxAttempts && opts.retryPauseMs > 0) await sleep(Math.min(opts.retryPauseMs, Math.max(0, remainingMs())));
				}
			}
			if (!certOk) fail(`TLS certificate check failed for ${base.hostname}:${port}: ${lastErr}`);
		} else if (base.protocol !== "https:") skip("TLS certificate validity check (non-HTTPS target)");
	} finally {
		httpAgent.destroy();
		httpsAgent.destroy();
	}

	console.log(`=== Summary: ${passCount} passed, ${failures.length} failed ===`);
	return { ok: failures.length === 0, passCount, failures };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
	process.exitCode = 1;
	runLivePortalCheck(parseArgs(process.argv.slice(2)))
		.then((res) => {
			process.exitCode = res.ok ? 0 : 1;
		})
		.catch((err) => {
			console.error(err instanceof Error ? err.message : String(err));
			process.exitCode = 1;
		});
}
