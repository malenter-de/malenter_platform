// Shared OpenAPI -> TypeScript type generator and staleness checker.
// Runs `openapi-typescript` for each contract and formats the output with Biome
// so generated `.d.ts` files stay byte-identical to a fresh generation and pass
// `biome check`.

import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const DEFAULT_MAX_BUFFER = 16 * 1024 * 1024;

/**
 * Generate or check OpenAPI TypeScript declaration files for one portal package.
 *
 * @param {{
 *   pkgRoot: string;
 *   contracts: ReadonlyArray<{ specPath: string; outPath: string }>;
 *   checkOnly?: boolean;
 *   maxBuffer?: number;
 * }} options
 * @returns {boolean} `true` when all contracts succeeded or matched, `false` on `--check` mismatch.
 */
export function runGenApi({
	pkgRoot,
	contracts,
	checkOnly = process.argv.includes("--check"),
	maxBuffer = DEFAULT_MAX_BUFFER,
}) {
	const binDir = path.resolve(pkgRoot, "node_modules/.bin");
	const openapiBin = path.join(binDir, "openapi-typescript");
	const biomeBin = path.join(binDir, "biome");
	let hasMismatch = false;

	for (const { specPath, outPath } of contracts) {
		const raw = execFileSync(openapiBin, [specPath], {
			cwd: pkgRoot,
			encoding: "utf8",
			maxBuffer,
		});

		const formatted = execFileSync(biomeBin, ["format", "--stdin-file-path", outPath], {
			cwd: pkgRoot,
			input: raw,
			encoding: "utf8",
			maxBuffer,
		});

		if (checkOnly) {
			if (!existsSync(outPath)) {
				console.error(`Missing generated schema at ${path.relative(pkgRoot, outPath)}; run "pnpm run gen:api".`);
				hasMismatch = true;
				continue;
			}
			const current = readFileSync(outPath, "utf8");
			if (current !== formatted) {
				console.error(
					`${path.relative(pkgRoot, outPath)} is out of date with ${path.relative(pkgRoot, specPath)}; run "pnpm run gen:api".`,
				);
				hasMismatch = true;
			}
			continue;
		}

		mkdirSync(path.dirname(outPath), { recursive: true });
		writeFileSync(outPath, formatted, "utf8");
	}

	return !hasMismatch;
}

/**
 * CLI entry point for a portal's `scripts/gen-api.mjs`. Resolves each contract's
 * relative `spec` and `out` paths against the package root above `scriptUrl` and
 * exits with status 1 when `--check` detects drift.
 *
 * @param {string} scriptUrl
 * @param {ReadonlyArray<{ spec: string; out: string }>} contracts
 */
export function runGenApiCli(scriptUrl, contracts) {
	const pkgRoot = path.resolve(path.dirname(fileURLToPath(scriptUrl)), "..");
	const ok = runGenApi({
		pkgRoot,
		contracts: contracts.map(({ spec, out }) => ({
			specPath: path.resolve(pkgRoot, spec),
			outPath: path.resolve(pkgRoot, out),
		})),
	});
	if (!ok) {
		process.exit(1);
	}
}
