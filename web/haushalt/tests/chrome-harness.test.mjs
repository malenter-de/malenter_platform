// Guards Requirement 1 of hh-ci-green for web/haushalt:
// - Every browser test goes through the shared CDP helper with device metrics
//   override and waits for document.fonts.ready (no CLI viewport or DOM-dump flags).
// - A mute browser process is terminated rather than hanging the suite.
// Browser finder order and once-per-run version announcement are unit-tested
// directly in web/_shared/tests/group3.test.mjs.

import assert from "node:assert/strict";
import { mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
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
