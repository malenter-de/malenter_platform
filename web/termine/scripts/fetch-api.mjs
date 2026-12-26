#!/usr/bin/env node
// Fetch (or read from a first-start folder) and OpenAPI-validate the three
// calendar API files (/api/v1/{dates,feeds,sources}.json) for building web/termine
// (Requirement 3). Fails without writing output when any file is missing, broken,
// invalid against spec/api/termine.openapi.yaml, or empty where the last build was not.

import { existsSync, readFileSync, statSync } from "node:fs";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import http from "node:http";
import https from "node:https";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import Ajv from "ajv";
import addFormats from "ajv-formats";
import { parse as parseToml } from "smol-toml";
import { parse as parseYaml } from "yaml";

const NEUTRAL_USER_AGENT = "PortalBuildFetch/1.0";
const API_SPECS = [
	{ file: "dates.json", apiPath: "/api/v1/dates.json", schema: "DateList", countKey: "dates" },
	{ file: "feeds.json", apiPath: "/api/v1/feeds.json", schema: "FeedList", countKey: "feeds" },
	{ file: "sources.json", apiPath: "/api/v1/sources.json", schema: "SourceList", countKey: "sources" },
];

const __dirname = path.dirname(fileURLToPath(import.meta.url));

function usage() {
	console.error(
		"Usage: node web/termine/scripts/fetch-api.mjs --out <dir>\n" +
			"         (--instance <file-or-dir> | --site <url> | --from-dir <dir>)\n" +
			"         [--spec <openapi.yaml>] [--previous-dir <dir>] [--previous-url <url>]\n" +
			"         [--github-env <file>] [--ca-file <pem>] [--timeout-ms <ms>]\n" +
			"         [--max-attempts <n>] [--retry-pause-ms <ms>]",
	);
	process.exit(2);
}

function findUpwardsFile(startDir, relPath) {
	let dir = path.resolve(startDir);
	while (true) {
		const candidate = path.join(dir, relPath);
		if (existsSync(candidate) && statSync(candidate).isFile()) return candidate;
		const parent = path.dirname(dir);
		if (parent === dir) return null;
		dir = parent;
	}
}

/** Read `[portals.termine].site` from an instance.toml file (or instance directory). */
export function readTermineSiteFromInstance(targetPath) {
	let filePath = path.resolve(targetPath);
	if (existsSync(filePath) && statSync(filePath).isDirectory()) {
		filePath = path.join(filePath, "instance.toml");
	}
	if (!existsSync(filePath)) {
		throw new Error(`Instance file not found: ${targetPath}`);
	}
	const doc = parseToml(readFileSync(filePath, "utf8"));
	const site = doc?.portals?.termine?.site;
	if (typeof site !== "string" || !site.trim()) {
		throw new Error(`${filePath}: missing required [portals.termine].site.`);
	}
	const parsed = new URL(site.trim());
	if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
		throw new Error(`${filePath}: [portals.termine].site must use http:// or https://.`);
	}
	return parsed.origin;
}

/** Parse `<meta name="data-counts" content="dates=N,feeds=M,sources=K">` from a live start page. */
export function parsePreviousCountsFromHtml(html) {
	const m =
		html.match(/<meta\b[^>]*\bname=["']data-counts["'][^>]*\bcontent=["']([^"']+)["']/i) ??
		html.match(/<meta\b[^>]*\bcontent=["']([^"']+)["'][^>]*\bname=["']data-counts["']/i);
	if (!m) return null;
	const counts = {};
	for (const part of m[1].split(",")) {
		const kv = /^\s*(dates|feeds|sources)=(\d+)\s*$/.exec(part);
		if (kv) counts[kv[1]] = Number.parseInt(kv[2], 10);
	}
	if (typeof counts.dates === "number" && typeof counts.feeds === "number" && typeof counts.sources === "number") {
		return counts;
	}
	return null;
}

function buildValidators(specPath) {
	const raw = readFileSync(specPath, "utf8");
	const doc = parseYaml(raw);
	const schemas = doc?.components?.schemas;
	if (!schemas || typeof schemas !== "object") {
		throw new Error(`OpenAPI spec at "${specPath}" is missing components.schemas.`);
	}
	const ajv = new Ajv({ strict: false, allErrors: true });
	addFormats(ajv);
	const map = {};
	for (const item of API_SPECS) {
		map[item.schema] = ajv.compile({
			components: { schemas },
			$ref: `#/components/schemas/${item.schema}`,
		});
	}
	return map;
}

function formatErrors(validate) {
	return (validate.errors ?? [])
		.slice(0, 8)
		.map((e) => `${e.instancePath || "/"}: ${e.message ?? "invalid"}`)
		.join("; ");
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function httpGet(urlStr, { ca, timeoutMs }) {
	return new Promise((resolve, reject) => {
		const parsed = new URL(urlStr);
		const isHttps = parsed.protocol === "https:";
		let settled = false;
		let timer;
		const finish = (err, val) => {
			if (settled) return;
			settled = true;
			clearTimeout(timer);
			if (err) reject(err);
			else resolve(val);
		};
		const req = (isHttps ? https : http).request(
			parsed,
			{
				method: "GET",
				ca: isHttps ? ca : undefined,
				headers: { "user-agent": NEUTRAL_USER_AGENT, accept: "application/json, text/html" },
			},
			(res) => {
				const chunks = [];
				res.on("data", (c) => chunks.push(c));
				res.on("aborted", () => finish(new Error("Truncated HTTP response")));
				res.on("error", (err) => finish(err));
				res.on("end", () => {
					if (!res.complete) return finish(new Error("Incomplete HTTP response"));
					finish(null, {
						status: res.statusCode ?? 0,
						headers: res.headers,
						body: Buffer.concat(chunks).toString("utf8"),
					});
				});
			},
		);
		timer = setTimeout(() => {
			const err = new Error(`Request timed out after ${timeoutMs}ms`);
			req.destroy(err);
			finish(err);
		}, timeoutMs);
		req.on("error", (err) => finish(err));
		req.end();
	});
}

async function fetchWithRetry(urlStr, { ca, timeoutMs, maxAttempts, retryPauseMs }) {
	let lastErr = null;
	let lastRes = null;
	for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
		try {
			const res = await httpGet(urlStr, { ca, timeoutMs });
			lastRes = res;
			lastErr = null;
			if (res.status !== 429 && (res.status < 500 || res.status > 599)) {
				return res;
			}
		} catch (err) {
			lastRes = null;
			lastErr = err instanceof Error ? err.message : String(err);
		}
		if (attempt < maxAttempts && retryPauseMs > 0) {
			await sleep(retryPauseMs * attempt);
		}
	}
	if (lastRes) return lastRes;
	throw new Error(`Failed to fetch ${urlStr}: ${lastErr ?? "unknown error"}`);
}

async function readPreviousCountsFromDir(dirPath) {
	const resolved = path.resolve(dirPath);
	const counts = {};
	for (const item of API_SPECS) {
		const fp = path.join(resolved, item.file);
		if (!existsSync(fp)) return null;
		const parsed = JSON.parse(await readFile(fp, "utf8"));
		const arr = parsed?.[item.countKey];
		if (!Array.isArray(arr)) return null;
		counts[item.countKey] = arr.length;
	}
	return counts;
}

/**
 * Fetch or read, OpenAPI-validate, and non-empty-check the three calendar API
 * files, then write them into `outDir`.
 */
export async function fetchAndValidateCalendarApi({
	outDir,
	site = "",
	fromDir = "",
	specPath = "",
	previousDir = "",
	previousUrl = "",
	githubEnv = "",
	caFile = "",
	timeoutMs = 20_000,
	maxAttempts = 3,
	retryPauseMs = 1_500,
}) {
	if (!outDir) throw new Error("--out <dir> is required.");
	if (!site && !fromDir) throw new Error("Provide either --instance / --site or --from-dir.");
	if (site && fromDir) throw new Error("Cannot combine --from-dir with --instance or --site.");

	const resolvedSpec =
		specPath ||
		findUpwardsFile(process.cwd(), "spec/api/termine.openapi.yaml") ||
		findUpwardsFile(__dirname, "spec/api/termine.openapi.yaml");
	if (!resolvedSpec) {
		throw new Error("Could not locate spec/api/termine.openapi.yaml.");
	}
	const validators = buildValidators(resolvedSpec);
	const ca = caFile ? readFileSync(caFile) : undefined;
	const netOpts = { ca, timeoutMs, maxAttempts, retryPauseMs };

	// 1. Read all three files in memory before touching outDir.
	const loaded = {};
	for (const item of API_SPECS) {
		let rawText;
		let sourceLabel;
		if (fromDir) {
			const filePath = path.join(path.resolve(fromDir), item.file);
			sourceLabel = filePath;
			try {
				rawText = await readFile(filePath, "utf8");
			} catch (err) {
				throw new Error(`Missing or unreadable calendar answer "${item.file}" at "${filePath}".`, { cause: err });
			}
		} else {
			const url = `${site.replace(/\/+$/, "")}${item.apiPath}`;
			sourceLabel = url;
			const res = await fetchWithRetry(url, netOpts);
			if (res.status !== 200) {
				throw new Error(`Failed to fetch "${item.file}" from ${url}: HTTP ${res.status}.`);
			}
			rawText = res.body;
		}
		let parsed;
		try {
			parsed = JSON.parse(rawText);
		} catch (err) {
			throw new Error(`Malformed JSON in "${item.file}" (${sourceLabel}).`, { cause: err });
		}
		const validate = validators[item.schema];
		if (!validate(parsed)) {
			throw new Error(`Invalid "${item.file}" against ${item.schema}: ${formatErrors(validate)}`);
		}
		loaded[item.file] = { parsed, rawText, count: parsed[item.countKey].length, countKey: item.countKey };
	}

	// 2. Check whether any file became empty where the previous build was non-empty.
	let prevCounts = null;
	if (previousDir) {
		prevCounts = await readPreviousCountsFromDir(previousDir);
	} else if (previousUrl || site) {
		const checkUrl = previousUrl || `${site.replace(/\/+$/, "")}/`;
		const prevRes = await fetchWithRetry(checkUrl, netOpts);
		if (prevRes.status === 200) {
			prevCounts = parsePreviousCountsFromHtml(prevRes.body);
		} else if (prevRes.status !== 404 && prevRes.status !== 403) {
			throw new Error(`Could not read previous portal start page at ${checkUrl}: HTTP ${prevRes.status}.`);
		}
	}

	if (fromDir && !previousDir && !previousUrl) {
		console.log(
			"::notice::The dates come from a folder and were not compared with the last build: an empty file passes.",
		);
	}

	if (prevCounts) {
		for (const item of API_SPECS) {
			const prevN = prevCounts[item.countKey];
			const nextN = loaded[item.file].count;
			if (prevN > 0 && nextN === 0) {
				throw new Error(
					`Refusing build: "${item.file}" is empty (0 ${item.countKey}), whereas the last build had ${prevN}.`,
				);
			}
		}
	}

	// 3. Write validated files to outDir.
	const resolvedOut = path.resolve(outDir);
	await mkdir(resolvedOut, { recursive: true });
	for (const item of API_SPECS) {
		await writeFile(path.join(resolvedOut, item.file), loaded[item.file].rawText, "utf8");
	}

	const dataTime = String(loaded["dates.json"].parsed.written_at);
	if (/[\r\n]/.test(dataTime)) {
		throw new Error(`Invalid written_at containing newline: ${JSON.stringify(dataTime)}`);
	}
	if (githubEnv) {
		await writeFile(githubEnv, `DATA_TIME=${dataTime}\n`, { flag: "a", encoding: "utf8" });
	}

	const summary = {
		dataTime,
		dates: loaded["dates.json"].count,
		feeds: loaded["feeds.json"].count,
		sources: loaded["sources.json"].count,
		previousCounts: prevCounts,
	};
	console.log(
		`Validated calendar API (${summary.dates} dates, ${summary.feeds} feeds, ${summary.sources} sources, written_at=${summary.dataTime}) into ${resolvedOut}`,
	);
	return summary;
}

function parseCli(argv) {
	const opts = {
		outDir: "",
		instance: "",
		site: "",
		fromDir: "",
		specPath: "",
		previousDir: "",
		previousUrl: "",
		githubEnv: "",
		caFile: "",
		timeoutMs: 20_000,
		maxAttempts: 3,
		retryPauseMs: 1_500,
	};
	const strFlags = {
		"--out": "outDir",
		"--instance": "instance",
		"--site": "site",
		"--from-dir": "fromDir",
		"--spec": "specPath",
		"--previous-dir": "previousDir",
		"--previous-url": "previousUrl",
		"--github-env": "githubEnv",
		"--ca-file": "caFile",
	};
	const intFlags = {
		"--timeout-ms": "timeoutMs",
		"--max-attempts": "maxAttempts",
		"--retry-pause-ms": "retryPauseMs",
	};
	for (let i = 0; i < argv.length; i += 1) {
		const arg = argv[i];
		if (arg === "-h" || arg === "--help") usage();
		if (Object.hasOwn(strFlags, arg)) {
			if (i + 1 >= argv.length) usage();
			opts[strFlags[arg]] = argv[++i];
		} else if (Object.hasOwn(intFlags, arg)) {
			if (i + 1 >= argv.length) usage();
			opts[intFlags[arg]] = Number.parseInt(argv[++i], 10);
		} else {
			usage();
		}
	}
	if (opts.instance && !opts.site) {
		opts.site = readTermineSiteFromInstance(opts.instance);
	}
	return opts;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
	fetchAndValidateCalendarApi(parseCli(process.argv.slice(2))).catch((err) => {
		console.error(err instanceof Error ? err.message : String(err));
		process.exit(1);
	});
}
