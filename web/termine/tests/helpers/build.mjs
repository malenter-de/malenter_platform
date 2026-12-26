// Astro build runner helper for web/termine built/browser tests.
import { spawnSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { FIXTURE_NOW } from "./fixture.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
export const pkgRoot = path.resolve(__dirname, "../..");
export const repoRoot = path.resolve(pkgRoot, "../..");
export const fixtureApiDir = path.join(pkgRoot, "tests/fixture/api");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");

/** Run `astro build` for `web/termine` with the given TERMINE_API_DIR and outDir. */
export function runTermineBuild(apiDir, outDir, extraEnv = {}) {
	const resolvedOut = path.resolve(outDir);
	mkdirSync(path.dirname(resolvedOut), { recursive: true });
	const env = {
		...process.env,
		ASTRO_TELEMETRY_DISABLED: "1",
		TERMINE_NOW: FIXTURE_NOW,
	};
	delete env.TERMINE_API_DIR;
	delete env.TERMINE_INSTANCE_FILE;
	delete env.TERMINE_SITE;
	if (apiDir !== undefined && apiDir !== null) {
		env.TERMINE_API_DIR = path.resolve(apiDir);
	}
	for (const [k, v] of Object.entries(extraEnv)) {
		if (v === undefined || v === null) delete env[k];
		else env[k] = String(v);
	}
	const res = spawnSync(astroBin, ["build", "--outDir", resolvedOut], {
		cwd: pkgRoot,
		env,
		encoding: "utf8",
	});
	return {
		status: res.status ?? 1,
		stdout: res.stdout ?? "",
		stderr: res.stderr ?? "",
	};
}
