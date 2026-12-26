// Build the elections portal from a folder of frozen read-API answers and
// serve it locally for visual inspection (`just wahlen-preview <folder>`).
// Accepts either a release directory containing `api/` or an `api/` directory
// directly. Pass `--build-only` to stop after building (used by tests).

import { spawnSync } from "node:child_process";
import { existsSync, statSync } from "node:fs";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");

function resolveApiFolder(inputFolder) {
	const resolved = path.resolve(inputFolder);
	if (!existsSync(resolved) || !statSync(resolved).isDirectory()) {
		throw new Error(`Folder does not exist or is not a directory: "${resolved}".`);
	}
	if (existsSync(path.join(resolved, "v1/elections.json"))) {
		return resolved;
	}
	const nestedApi = path.join(resolved, "api");
	if (existsSync(path.join(nestedApi, "v1/elections.json"))) {
		return nestedApi;
	}
	throw new Error(
		`Could not find v1/elections.json under "${resolved}" or "${nestedApi}". Point wahlen-preview at a frozen wahlen API folder.`,
	);
}

const args = process.argv.slice(2);
const buildOnly = args.includes("--build-only");
const portIdx = args.indexOf("--port");
const port = portIdx >= 0 && args[portIdx + 1] ? args[portIdx + 1] : "4322";
const positional = args.filter(
	(arg, idx) => arg !== "--build-only" && arg !== "--port" && (portIdx < 0 || idx !== portIdx + 1),
);

if (positional.length === 0) {
	console.error("Usage: just wahlen-preview <folder> [--build-only] [--port <port>]");
	process.exit(2);
}

let apiDir;
try {
	apiDir = resolveApiFolder(positional[0]);
} catch (error) {
	console.error(error instanceof Error ? error.message : String(error));
	process.exit(1);
}

const env = {
	...process.env,
	ASTRO_TELEMETRY_DISABLED: "1",
	WAHLEN_API_DIR: apiDir,
};

const buildRes = spawnSync(astroBin, ["build"], {
	cwd: pkgRoot,
	env,
	stdio: "inherit",
});
if ((buildRes.status ?? 1) !== 0) {
	process.exit(buildRes.status ?? 1);
}

if (buildOnly) {
	process.exit(0);
}

const previewRes = spawnSync(astroBin, ["preview", "--host", "127.0.0.1", "--port", port], {
	cwd: pkgRoot,
	env,
	stdio: "inherit",
});
process.exit(previewRes.status ?? 1);
