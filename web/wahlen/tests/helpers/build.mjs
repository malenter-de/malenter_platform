// Isolated Astro build helper for web/wahlen built tests.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, realpathSync, rmSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
export const pkgRoot = realpathSync(path.resolve(__dirname, "../.."));
export const repoRoot = path.resolve(pkgRoot, "../..");
export const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");
export const fixtureApiDir = path.join(pkgRoot, "tests/fixture/api");

/** Run an isolated `astro build` into `outDir` (inside pkgRoot/.astro or arbitrary dir). */
export function runWahlenBuild(apiDir, outDir, extraEnv = {}) {
	const env = {
		...process.env,
		ASTRO_TELEMETRY_DISABLED: "1",
	};
	delete env.WAHLEN_API_DIR;
	delete env.WAHLEN_ARS;
	delete env.WAHLEN_INSTANCE_FILE;
	if (apiDir) env.WAHLEN_API_DIR = apiDir;
	for (const [k, v] of Object.entries(extraEnv)) {
		if (v === undefined || v === null) delete env[k];
		else env[k] = String(v);
	}

	mkdirSync(path.dirname(outDir), { recursive: true });
	const relOut = path.relative(pkgRoot, outDir);
	const res = spawnSync(astroBin, ["build", "--outDir", relOut], {
		cwd: pkgRoot,
		env,
		encoding: "utf8",
	});
	return {
		status: res.status ?? 1,
		stdout: res.stdout ?? "",
		stderr: res.stderr ?? "",
		distDir: outDir,
	};
}

let cachedFixtureDist = null;

/** Build the default fixture once per test process into `.astro/test-dist-<pid>`. */
export function ensureFixtureDist() {
	if (cachedFixtureDist) return cachedFixtureDist;
	const outDir = path.join(pkgRoot, `.astro/test-dist-${process.pid}`);
	rmSync(outDir, { recursive: true, force: true });
	const res = runWahlenBuild(fixtureApiDir, outDir);
	assert.equal(res.status, 0, `wahlen fixture astro build failed:\n${res.stdout}\n${res.stderr}`);
	cachedFixtureDist = outDir;
	process.once("exit", () => {
		rmSync(outDir, { recursive: true, force: true });
	});
	return outDir;
}
