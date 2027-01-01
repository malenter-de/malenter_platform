// Unit tests for Group 3 shared test tools: timeout scaling, viewport widths,
// axe-core resolution, headless Chromium discovery/announcement/cleanup,
// and test tier splitting.

import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { isMeasurement, splitTests } from "../scripts/run-tests.mjs";
import { MIME_TYPES } from "../scripts/static-server.mjs";
import { announceChromeOnce, resolveHeadlessChrome } from "../testing/_chrome-internal.mjs";
import { loadAxeCoreSource } from "../testing/axe.mjs";
import { launchCdpBrowser } from "../testing/chrome.mjs";
import { patience } from "../testing/timeout.mjs";
import { STANDARD_WIDTHS } from "../testing/widths.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const chromeInternalPath = path.resolve(here, "../testing/_chrome-internal.mjs");

test("timeout helper follows TIERS_TIMEOUT_FACTOR without shortening limits below 1x", () => {
	assert.equal(patience(1_000, {}), 1_000);
	assert.equal(patience(1_000, { TIERS_TIMEOUT_FACTOR: "" }), 1_000);
	assert.equal(patience(1_000, { TIERS_TIMEOUT_FACTOR: "0.5" }), 1_000);
	assert.equal(patience(1_000, { TIERS_TIMEOUT_FACTOR: "not-a-number" }), 1_000);
	assert.equal(patience(1_000, { TIERS_TIMEOUT_FACTOR: "2.5" }), 2_500);
	assert.equal(patience(12_000, {}), 12_000);
	assert.equal(patience(12_000, { TIERS_TIMEOUT_FACTOR: "3" }), 36_000);
	assert.equal(patience(1_000, { TIERS_TIMEOUT_FACTOR: "1.5" }), 1_500);
});

test("shared viewport widths and MIME types cover standard breakpoints and static assets", () => {
	assert.deepEqual([...STANDARD_WIDTHS], [320, 375, 1280]);
	assert.equal(MIME_TYPES[".ics"], "text/calendar; charset=utf-8");
	assert.equal(MIME_TYPES[".woff2"], "font/woff2");
});

test("axe-core loader fails loudly on missing AXE_CORE_PATH or REQUIRE_AXE=1", async () => {
	await assert.rejects(
		() => loadAxeCoreSource({ env: { AXE_CORE_PATH: "/nonexistent/axe.min.js" }, fallbackPaths: [] }),
		/AXE_CORE_PATH/,
	);
	await assert.rejects(() => loadAxeCoreSource({ env: { REQUIRE_AXE: "1" }, fallbackPaths: [] }), /REQUIRE_AXE/);
	assert.equal(await loadAxeCoreSource({ env: {}, fallbackPaths: [] }), null);
});

test("chrome finder prefers CHROME_PATH -> Playwright headless shell -> PATH chrome", () => {
	const fakeHome = "/fake-home";
	const pwShell =
		"/fake-home/.cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux64/chrome-headless-shell";
	const pwFull = "/fake-home/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome";
	const pathChrome = "/usr/bin/google-chrome";
	const envChrome = "/custom/bin/chrome";

	const makeFs = (existingPaths) => {
		const existing = new Set(existingPaths);
		return {
			existsSyncFn: (p) => existing.has(p),
			readdirSyncFn: (dir) => {
				const prefix = dir.endsWith("/") ? dir : `${dir}/`;
				const entries = new Set();
				for (const p of existing) {
					if (p.startsWith(prefix)) {
						const first = p.slice(prefix.length).split("/")[0];
						if (first) entries.add(first);
					}
				}
				return [...entries];
			},
		};
	};

	const whichFound = (cmd) => (cmd === "google-chrome" ? pathChrome : null);
	assert.equal(
		resolveHeadlessChrome({
			env: { CHROME_PATH: envChrome },
			homedir: fakeHome,
			whichFn: whichFound,
			...makeFs([envChrome, pwShell, pwFull, pathChrome, `${fakeHome}/.cache/ms-playwright`]),
		}),
		envChrome,
	);
	assert.equal(
		resolveHeadlessChrome({
			env: {},
			homedir: fakeHome,
			whichFn: whichFound,
			...makeFs([pwShell, pwFull, pathChrome, `${fakeHome}/.cache/ms-playwright`]),
		}),
		pwShell,
	);
	assert.equal(
		resolveHeadlessChrome({
			env: {},
			homedir: fakeHome,
			whichFn: whichFound,
			...makeFs([pathChrome]),
		}),
		pathChrome,
	);
	assert.equal(
		resolveHeadlessChrome({
			env: {},
			homedir: fakeHome,
			whichFn: () => null,
			...makeFs([]),
		}),
		null,
	);
});

test("announceChromeOnce emits strictly once per run and across sibling worker processes even with bare PPID flags", async () => {
	const tmpDir = await mkdtemp(path.join(os.tmpdir(), "web-shared-chrome-announce-"));
	try {
		const lines = [];
		const opts = {
			markerDir: tmpDir,
			runId: `test-run-${process.pid}-${Date.now()}`,
			versionFn: () => "Google Chrome for Testing 159.0.8154.6",
			writeFn: (line) => lines.push(line),
		};
		announceChromeOnce("/opt/chrome/chrome-headless-shell", opts);
		announceChromeOnce("/opt/chrome/chrome-headless-shell", opts);
		announceChromeOnce("/opt/chrome/chrome-headless-shell", opts);
		assert.equal(lines.length, 1);
		assert.match(lines[0], /\/opt\/chrome\/chrome-headless-shell/);
		assert.match(lines[0], /159\.0\.8154\.6/);

		const freshDir = path.join(tmpDir, "ppid-reuse");
		await mkdir(freshDir, { recursive: true });
		await writeFile(path.join(freshDir, `chrome-${process.ppid}.flag`), "", "utf8");
		await writeFile(path.join(freshDir, `chrome-${process.pid}.flag`), "", "utf8");

		const runChild = () =>
			new Promise((resolve, reject) => {
				const script = `
					import { announceChromeOnce } from ${JSON.stringify(pathToFileURL(chromeInternalPath).href)};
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

		const [c1, c2] = await Promise.all([runChild(), runChild()]);
		assert.equal(c1.length + c2.length, 1);
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});

test("launchCdpBrowser kills a mute browser process on readyTimeoutMs", async () => {
	const dir = await mkdtemp(path.join(os.tmpdir(), "web-shared-mute-chrome-"));
	const pidFile = path.join(dir, "pid");
	const bin = path.join(dir, "chrome");
	await writeFile(bin, `#!/bin/sh\necho $$ > "${pidFile}"\nexec sleep 600\n`, { mode: 0o755 });
	try {
		await assert.rejects(launchCdpBrowser(bin, { readyTimeoutMs: 400 }), /Timed out waiting for Chromium/);
		const pid = Number((await readFile(pidFile, "utf8")).trim());
		assert.throws(() => process.kill(pid, 0), { code: "ESRCH" });
	} finally {
		await rm(dir, { recursive: true, force: true });
	}
});

test("splitTests classifies unit vs built recursively and follows helpers", async () => {
	const dir = await mkdtemp(path.join(os.tmpdir(), "web-shared-split-"));
	try {
		await mkdir(path.join(dir, "helpers"));
		await writeFile(path.join(dir, "helpers/chrome.mjs"), "export const x = 1;\n");
		await writeFile(path.join(dir, "helpers/pages.mjs"), 'import { x } from "./chrome.mjs";\nexport { x };\n');
		await writeFile(path.join(dir, "unit-a.test.mjs"), 'import assert from "node:assert/strict";\n');
		await writeFile(path.join(dir, "built-b.test.mjs"), 'import { x } from "./helpers/pages.mjs";\n');
		await writeFile(
			path.join(dir, "built-c.test.mjs"),
			'import { findHeadlessChrome } from "web-shared/testing/chrome";\n',
		);
		await writeFile(path.join(dir, "perf-load.test.mjs"), 'import { x } from "scripts/preview.mjs";\n');

		const halves = splitTests(dir, { extraSlowPattern: /scripts\/preview\.mjs/ });
		assert.deepEqual(
			halves.unit.map((f) => path.basename(f)),
			["unit-a.test.mjs"],
		);
		assert.deepEqual(
			halves.built.map((f) => path.basename(f)),
			["built-b.test.mjs", "built-c.test.mjs", "perf-load.test.mjs"],
		);
		assert.deepEqual(
			halves.built.filter(isMeasurement).map((f) => path.basename(f)),
			["perf-load.test.mjs"],
		);
	} finally {
		await rm(dir, { recursive: true, force: true });
	}
});
