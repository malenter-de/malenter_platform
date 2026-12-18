// Shared headless Chromium locator for browser-based portal tests.

import { spawnSync } from "node:child_process";
import { existsSync, readdirSync } from "node:fs";
import os from "node:os";
import path from "node:path";

/** Locate a headless Chromium binary (env, PATH, or Playwright cache). */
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
			.filter((name) => name.startsWith("chromium_headless_shell-"))
			.sort()
			.reverse();
		for (const dir of dirs) {
			const base = path.join(pwCache, dir);
			for (const sub of readdirSync(base)) {
				const candidate = path.join(base, sub, "chrome-headless-shell");
				if (existsSync(candidate)) return candidate;
			}
		}
	}
	return null;
}
