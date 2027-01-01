// Unit tests for Group 3 shared test tools: timeout scaling, viewport widths,
// axe-core resolution, headless Chromium discovery/announcement/cleanup,
// test tier splitting, and content-addressed build cache mechanics.

import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { isMeasurement, splitTests } from "../scripts/run-tests.mjs";
import { resolveAxeCorePath } from "../testing/axe.mjs";
import { createBuildCache, defaultSharedSourcePaths } from "../testing/build.mjs";
import { launchCdpBrowser, MIME_TYPES, resolveHeadlessChrome } from "../testing/chrome.mjs";
import { getTimeoutFactor, patience } from "../testing/timeout.mjs";
import { BREAKPOINT_WIDTHS, PHONE_WIDTHS, STANDARD_WIDTHS, VIEWPORTS } from "../testing/widths.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const sharedChromePath = path.resolve(here, "../testing/chrome.mjs");

test("timeout helper follows TIERS_TIMEOUT_FACTOR without shortening limits below 1x", () => {
	assert.equal(getTimeoutFactor({}), 1);
	assert.equal(getTimeoutFactor({ TIERS_TIMEOUT_FACTOR: "" }), 1);
	assert.equal(getTimeoutFactor({ TIERS_TIMEOUT_FACTOR: "0.5" }), 1);
	assert.equal(getTimeoutFactor({ TIERS_TIMEOUT_FACTOR: "not-a-number" }), 1);
	assert.equal(getTimeoutFactor({ TIERS_TIMEOUT_FACTOR: "2.5" }), 2.5);
	assert.equal(patience(12_000, {}), 12_000);
	assert.equal(patience(12_000, { TIERS_TIMEOUT_FACTOR: "3" }), 36_000);
	assert.equal(patience(1_000, { TIERS_TIMEOUT_FACTOR: "1.5" }), 1_500);
});

test("shared viewport widths and MIME types cover phone, tablet and desktop", () => {
	assert.deepEqual([...PHONE_WIDTHS], [320, 375]);
	assert.deepEqual([...STANDARD_WIDTHS], [320, 375, 1280]);
	assert.deepEqual([...BREAKPOINT_WIDTHS], [320, 375, 768, 1024, 1280]);
	assert.equal(VIEWPORTS.phone.width, 375);
	assert.equal(VIEWPORTS.desktop.width, 1280);
	assert.equal(MIME_TYPES[".ics"], "text/calendar; charset=utf-8");
	assert.equal(MIME_TYPES[".woff2"], "font/woff2");
});

test("axe-core resolver fails loudly on missing AXE_CORE_PATH or REQUIRE_AXE=1", () => {
	assert.throws(
		() => resolveAxeCorePath({ env: { AXE_CORE_PATH: "/nonexistent/axe.min.js" }, fallbackPaths: [] }),
		/AXE_CORE_PATH/,
	);
	assert.throws(() => resolveAxeCorePath({ env: { REQUIRE_AXE: "1" }, fallbackPaths: [] }), /REQUIRE_AXE/);
	assert.equal(resolveAxeCorePath({ env: {}, fallbackPaths: [] }), null);
});

test("chrome finder prefers CHROME_PATH -> Playwright headless shell -> PATH chrome", () => {
	const fakeHome = "/fake-home";
	const pwShell =
		"/fake-home/.cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux64/chrome-headless-shell";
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
			...makeFs([envChrome, pwShell, pathChrome, `${fakeHome}/.cache/ms-playwright`]),
		}),
		envChrome,
	);
	assert.equal(
		resolveHeadlessChrome({
			env: {},
			homedir: fakeHome,
			whichFn: whichFound,
			...makeFs([pwShell, pathChrome, `${fakeHome}/.cache/ms-playwright`]),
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

test("announceChromeOnce emits strictly once across sibling worker processes", async () => {
	const tmpDir = await mkdtemp(path.join(os.tmpdir(), "web-shared-chrome-announce-"));
	try {
		const runChild = () =>
			new Promise((resolve, reject) => {
				const script = `
					import { announceChromeOnce } from ${JSON.stringify(pathToFileURL(sharedChromePath).href)};
					const lines = [];
					announceChromeOnce("/opt/chrome/chrome-headless-shell", {
						markerDir: ${JSON.stringify(tmpDir)},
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

test("splitTests classifies unit vs built recursively, follows helpers, and flags perf-* files", async () => {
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

test("createBuildCache caches identical builds and invalidates on web/_shared source edits", async () => {
	const tmpRoot = await mkdtemp(path.join(os.tmpdir(), "web-shared-build-cache-"));
	try {
		const fakeRepo = path.join(tmpRoot, "repo");
		const fakePkg = path.join(fakeRepo, "web/sample");
		const sharedSrc = path.join(fakeRepo, "web/_shared/src");
		const apiDir = path.join(tmpRoot, "release/api");
		const cacheDir = path.join(tmpRoot, "cache");

		await mkdir(path.join(fakePkg, "src"), { recursive: true });
		await mkdir(sharedSrc, { recursive: true });
		await mkdir(apiDir, { recursive: true });
		await writeFile(path.join(fakePkg, "src/index.astro"), "<h1>ok</h1>", "utf8");
		await writeFile(path.join(sharedSrc, "token.css"), ":root { --a: 1; }", "utf8");
		await writeFile(path.join(apiDir, "data.json"), '{"v":1}', "utf8");

		assert.ok(defaultSharedSourcePaths(fakeRepo).includes(sharedSrc));

		const cache = createBuildCache({
			pkgRoot: fakePkg,
			repoRoot: fakeRepo,
			primaryApiEnvVar: "SAMPLE_API_DIR",
			controlledEnvKeys: ["SAMPLE_API_DIR"],
			getDefaultSourcePaths: (p) => [path.join(p, "src")],
		});

		const k1 = cache.computeBuildCacheKey(apiDir, {}, { pkgRoot: fakePkg, repoRoot: fakeRepo });
		await writeFile(path.join(sharedSrc, "token.css"), ":root { --a: 2; }", "utf8");
		// Pass explicit custom repoRoot matching fakeRepo? No — default cache memoizes only when pkgRoot === config.pkgRoot,
		// so test through a fresh cache instance to verify defaultSharedSourcePaths is hashed.
		const cache2 = createBuildCache({
			pkgRoot: fakePkg,
			repoRoot: fakeRepo,
			primaryApiEnvVar: "SAMPLE_API_DIR",
			controlledEnvKeys: ["SAMPLE_API_DIR"],
			getDefaultSourcePaths: (p) => [path.join(p, "src")],
		});
		const k2 = cache2.computeBuildCacheKey(apiDir, {}, { pkgRoot: fakePkg, repoRoot: fakeRepo });
		assert.notEqual(k2, k1, "changing a file in web/_shared/src must invalidate the build cache key");

		let builds = 0;
		const mockRunner = (_env, outDir) => {
			builds += 1;
			mkdirSync(outDir, { recursive: true });
			writeFileSync(path.join(outDir, "index.html"), `built-${builds}`, "utf8");
			return { status: 0, stdout: "", stderr: "" };
		};
		const r1 = cache2.buildSiteCached(apiDir, {}, { cacheDir, buildRunner: mockRunner });
		const r2 = cache2.buildSiteCached(apiDir, {}, { cacheDir, buildRunner: mockRunner });
		assert.equal(builds, 1);
		assert.equal(r1.cached, false);
		assert.equal(r2.cached, true);
		assert.equal(existsSync(path.join(r2.distDir, "index.html")), true);
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});
