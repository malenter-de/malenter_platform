// Internal headless Chromium discovery and once-per-run version announcement.
// Not part of the public web-shared package exports; used by testing/chrome.mjs
// and unit-tested directly by web/_shared/tests/group3.test.mjs.

import { spawnSync } from "node:child_process";
import { closeSync, existsSync, mkdirSync, openSync, readdirSync, readFileSync, rmSync, statSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { patience } from "./timeout.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const sharedRoot = path.resolve(__dirname, "..");
const defaultAnnounceDir = path.join(sharedRoot, ".astro/chrome-announce");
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
