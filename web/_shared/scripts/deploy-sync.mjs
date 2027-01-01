// Content-based FTPS deploy planner shared across static portals under web/*/dist/.
//
// Subcommands:
//   node web/_shared/scripts/deploy-sync.mjs manifest <distDir> <outFile> [--foreign <regex>]...
//   node web/_shared/scripts/deploy-sync.mjs plan \
//     --dist <distDir> --local-manifest <file> [--remote-manifest <file>] \
//     [--remote-manifest-exists] [--full] [--foreign <regex>]... \
//     --stage-dir <dir> --lftp-out <file> [--github-output <file>] [--plan-env <file>]
//   node web/_shared/scripts/deploy-sync.mjs finish-full \
//     --sent <N> --lftp-log <file> [--github-output <file>]

import { realpathSync } from "node:fs";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import { buildManifest, renderLftpScript, runDeploySyncCli, selectDeployPlan } from "./_deploy-sync-core.mjs";

export { buildManifest, renderLftpScript, selectDeployPlan };

function isExecutedDirectly() {
	if (!process.argv[1]) return false;
	const selfPath = fileURLToPath(import.meta.url);
	try {
		return realpathSync(process.argv[1]) === realpathSync(selfPath);
	} catch {
		return path.resolve(process.argv[1]) === selfPath;
	}
}

if (isExecutedDirectly()) {
	runDeploySyncCli(process.argv.slice(2)).catch((err) => {
		console.error(err instanceof Error ? err.message : String(err));
		process.exit(1);
	});
}
