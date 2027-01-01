// Guards Requirements 1 and 3 of hh-ci-green:
// - Every browser test goes through the shared CDP helper with device metrics
//   override and waits for document.fonts.ready (no CLI viewport or DOM-dump flags).
// - One browser finder with order: CHROME_PATH -> Playwright headless shell -> PATH Chrome.
// - Binary path and version are reported once per test run.

import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import * as chromeHelper from "./helpers/chrome.mjs";

const selfPath = fileURLToPath(import.meta.url);
const __dirname = path.dirname(selfPath);
const testsDir = __dirname;
const helperPath = path.join(testsDir, "helpers/chrome.mjs");
const sharedChromeHelperPath = path.resolve(testsDir, "../../_shared/testing/chrome.mjs");

// Construct forbidden CLI flag strings dynamically so this guard file itself never embeds them.
const FORBIDDEN_WINDOW_SIZE = ["--window", "size"].join("-");
const FORBIDDEN_DUMP_DOM = ["--dump", "dom"].join("-");

async function listTestJsFiles(dir) {
	const out = [];
	for (const ent of await readdir(dir, { withFileTypes: true })) {
		const full = path.join(dir, ent.name);
		if (ent.isDirectory()) {
			if (ent.name.startsWith("fixture")) continue;
			out.push(...(await listTestJsFiles(full)));
		} else if (ent.name.endsWith(".mjs") || ent.name.endsWith(".js")) {
			out.push(full);
		}
	}
	return out.sort();
}

test("Requirement 1 (sources): no test uses forbidden viewport or DOM-dump flags and all use the shared CDP helper", async () => {
	const files = await listTestJsFiles(testsDir);
	assert.ok(files.length >= 20, `expected >= 20 test JS files under ${testsDir}, got ${files.length}`);

	const windowSizeHits = [];
	const dumpDomHits = [];
	const directSpawnHits = [];
	const duplicateFinderHits = [];

	for (const file of files) {
		const rel = path.relative(testsDir, file);
		const src = await readFile(file, "utf8");
		if (src.includes(FORBIDDEN_WINDOW_SIZE)) windowSizeHits.push(rel);
		if (src.includes(FORBIDDEN_DUMP_DOM)) dumpDomHits.push(rel);

		if (file !== helperPath) {
			if (/\b(?:spawn|spawnSync|execFile|execFileSync|execFileAsync)\s*\(\s*chrome(?:Bin|Path)\b/.test(src)) {
				directSpawnHits.push(rel);
			}
			if (file !== selfPath && (src.includes("ms-playwright") || src.includes("process.env.CHROME_PATH"))) {
				duplicateFinderHits.push(rel);
			}
		}
	}

	assert.deepEqual(windowSizeHits, [], `Tests must not pass ${FORBIDDEN_WINDOW_SIZE} to Chrome`);
	assert.deepEqual(dumpDomHits, [], `Tests must not use ${FORBIDDEN_DUMP_DOM}`);
	assert.deepEqual(
		directSpawnHits,
		[],
		"Tests must launch Chrome through launchCdpBrowser in tests/helpers/chrome.mjs",
	);
	assert.deepEqual(duplicateFinderHits, [], "Only tests/helpers/chrome.mjs may implement Chrome discovery");

	const helperSrc = await readFile(sharedChromeHelperPath, "utf8");
	assert.match(
		helperSrc,
		/Emulation\.setDeviceMetricsOverride/,
		"web/_shared/testing/chrome.mjs must set viewport via Emulation.setDeviceMetricsOverride",
	);
	assert.match(
		helperSrc,
		/document\.fonts\.ready/,
		"web/_shared/testing/chrome.mjs must wait for document.fonts.ready before measuring",
	);
});

test("Requirement 3 (finder order): CHROME_PATH -> Playwright headless shell -> Chrome on PATH", () => {
	assert.equal(
		typeof chromeHelper.resolveHeadlessChrome,
		"function",
		"tests/helpers/chrome.mjs must export resolveHeadlessChrome",
	);

	const fakeHome = "/fake-home";
	const pwShell =
		"/fake-home/.cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux64/chrome-headless-shell";
	const pwFull = "/fake-home/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome";
	const pathChrome = "/usr/bin/google-chrome";
	const envChrome = "/custom/bin/my-chrome";

	const makeFs = (existingPaths) => {
		const existing = new Set(existingPaths);
		const existsSyncFn = (p) => existing.has(p);
		const readdirSyncFn = (dir) => {
			const prefix = dir.endsWith("/") ? dir : `${dir}/`;
			const entries = new Set();
			for (const p of existing) {
				if (p.startsWith(prefix)) {
					const rest = p.slice(prefix.length);
					const first = rest.split("/")[0];
					if (first) entries.add(first);
				}
			}
			return [...entries];
		};
		return { existsSyncFn, readdirSyncFn };
	};

	const whichFound = (cmd) => (cmd === "google-chrome" ? pathChrome : null);

	// 1. CHROME_PATH wins over both Playwright headless shell and PATH Chrome.
	{
		const fsMocks = makeFs([envChrome, pwShell, pwFull, pathChrome, `${fakeHome}/.cache/ms-playwright`]);
		const found = chromeHelper.resolveHeadlessChrome({
			env: { CHROME_PATH: envChrome },
			homedir: fakeHome,
			whichFn: whichFound,
			...fsMocks,
		});
		assert.equal(found, envChrome, "CHROME_PATH must take highest priority");
	}

	// 2. Playwright headless shell wins over Chrome on PATH when CHROME_PATH is unset.
	{
		const fsMocks = makeFs([pwShell, pwFull, pathChrome, `${fakeHome}/.cache/ms-playwright`]);
		const found = chromeHelper.resolveHeadlessChrome({
			env: {},
			homedir: fakeHome,
			whichFn: whichFound,
			...fsMocks,
		});
		assert.equal(found, pwShell, "Playwright headless shell must take priority over Chrome on PATH");
	}

	// 3. Falls back to Chrome on PATH when neither CHROME_PATH nor Playwright cache exists.
	{
		const fsMocks = makeFs([pathChrome]);
		const found = chromeHelper.resolveHeadlessChrome({
			env: {},
			homedir: fakeHome,
			whichFn: whichFound,
			...fsMocks,
		});
		assert.equal(found, pathChrome, "Chrome on PATH must be used when Playwright shell is absent");
	}

	// 4. Returns null when nothing is installed.
	{
		const fsMocks = makeFs([]);
		const found = chromeHelper.resolveHeadlessChrome({
			env: {},
			homedir: fakeHome,
			whichFn: () => null,
			...fsMocks,
		});
		assert.equal(found, null, "Must return null when no browser binary exists");
	}
});

test("Requirement 3 (version announcement): binary path and version are logged once per test run", async () => {
	assert.equal(
		typeof chromeHelper.announceChromeOnce,
		"function",
		"tests/helpers/chrome.mjs must export announceChromeOnce",
	);

	const tmpDir = await mkdtemp(path.join(os.tmpdir(), "hh-chrome-announce-"));
	try {
		const lines = [];
		const opts = {
			markerDir: tmpDir,
			runId: `test-run-${process.pid}-${Date.now()}`,
			versionFn: () => "Google Chrome for Testing 159.0.8154.6",
			writeFn: (line) => lines.push(line),
		};
		chromeHelper.announceChromeOnce("/opt/chrome/chrome-headless-shell", opts);
		chromeHelper.announceChromeOnce("/opt/chrome/chrome-headless-shell", opts);
		chromeHelper.announceChromeOnce("/opt/chrome/chrome-headless-shell", opts);

		assert.equal(lines.length, 1, `expected exactly one announcement line, got ${lines.length}`);
		assert.match(lines[0], /\/opt\/chrome\/chrome-headless-shell/, "announcement must name the binary");
		assert.match(lines[0], /159\.0\.8154\.6/, "announcement must include the browser version");

		// L1: a leftover bare-PPID flag from an earlier run (e.g. reused PID in a sandbox/container)
		// must not suppress the new run's announcement, while two sibling worker processes sharing
		// the same parent still announce strictly once.
		const freshDir = path.join(tmpDir, "l1-ppid-reuse");
		await mkdir(freshDir, { recursive: true });
		await writeFile(path.join(freshDir, `chrome-${process.ppid}.flag`), "", "utf8");

		const runChild = () =>
			new Promise((resolve, reject) => {
				const script = `
					import { announceChromeOnce } from ${JSON.stringify(pathToFileURL(helperPath).href)};
					const lines = [];
					announceChromeOnce("/opt/chrome/chrome-headless-shell", {
						markerDir: ${JSON.stringify(freshDir)},
						versionFn: () => "Chromium 159.0",
						writeFn: (l) => lines.push(l),
					});
					process.stdout.write(JSON.stringify(lines));
				`;
				const child = spawn(process.execPath, ["--input-type=module", "-e", script], {
					stdio: ["ignore", "pipe", "pipe"],
				});
				let out = "";
				let err = "";
				child.stdout.on("data", (d) => {
					out += d.toString("utf8");
				});
				child.stderr.on("data", (d) => {
					err += d.toString("utf8");
				});
				child.once("exit", (code) => {
					if (code !== 0) reject(new Error(`child exited ${code}: ${err}`));
					else resolve(JSON.parse(out));
				});
			});

		// Pre-seed the child's expected bare-PPID flag (this test process is the children's parent).
		await writeFile(path.join(freshDir, `chrome-${process.pid}.flag`), "", "utf8");

		const [c1, c2] = await Promise.all([runChild(), runChild()]);
		const combined = [...c1, ...c2];
		assert.equal(
			combined.length,
			1,
			`two sibling processes sharing a parent must emit 1 announcement even when bare chrome-<ppid>.flag exists, got ${combined.length}`,
		);
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});

test("a browser that never answers is ended, so the test run fails instead of hanging", async () => {
	const dir = await mkdtemp(path.join(os.tmpdir(), "mute-chrome-"));
	const pidFile = path.join(dir, "pid");
	const bin = path.join(dir, "chrome");
	await writeFile(bin, `#!/bin/sh\necho $$ > "${pidFile}"\nexec sleep 600\n`, { mode: 0o755 });
	try {
		await assert.rejects(chromeHelper.launchCdpBrowser(bin, { readyTimeoutMs: 500 }), /Timed out waiting for Chromium/);
		const pid = Number((await readFile(pidFile, "utf8")).trim());
		assert.throws(() => process.kill(pid, 0), { code: "ESRCH" }, "the browser process must be gone");
	} finally {
		await rm(dir, { recursive: true, force: true });
	}
});
