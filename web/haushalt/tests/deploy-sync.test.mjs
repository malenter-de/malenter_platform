// Unit tests for budget-portal deploy input validation, deploy-sync CLI
// integration, and .github/workflows/haushalt.yml guards and summary.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmod, copyFile, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { buildManifest } from "web-shared/scripts/deploy-sync";
import YAML from "yaml";
import { validateDatasetInputs } from "../scripts/check-deploy-inputs.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(__dirname, "..");
const repoRoot = path.resolve(pkgRoot, "..", "..");
const deploySyncScript = path.join(repoRoot, "web", "_shared", "scripts", "deploy-sync.mjs");
const deploySyncCoreScript = path.join(repoRoot, "web", "_shared", "scripts", "_deploy-sync-core.mjs");
const checkInputsScript = path.join(pkgRoot, "scripts", "check-deploy-inputs.mjs");
const DELETION_MARKER = "deploy-sync:deletions";

/**
 * Populate a directory tree from a `{ relPath: content }` map.
 * @param {string} root
 * @param {Record<string, string>} files
 */
async function writeTree(root, files) {
	for (const [relPath, content] of Object.entries(files)) {
		const target = path.join(root, ...relPath.split("/"));
		await mkdir(path.dirname(target), { recursive: true });
		await writeFile(target, content, "utf8");
	}
}

describe("validateDatasetInputs (loud missing parts)", () => {
	it("passes when both population and finance_stats are provided", () => {
		const res = validateDatasetInputs({
			population: "bevoelkerung-data-2026-12-21.1",
			financeStats: "finanzstatistik-data-2026-12-21.1",
			without: "",
		});
		assert.equal(res.ok, true);
		assert.deepEqual(res.errors, []);
		assert.deepEqual(res.omitted, []);
	});

	it("fails with a sentence naming population when population is empty and not in without", () => {
		const res = validateDatasetInputs({
			population: "",
			financeStats: "finanzstatistik-data-2026-12-21.1",
			without: "",
		});
		assert.equal(res.ok, false);
		assert.equal(res.errors.length, 1);
		assert.match(res.errors[0], /\bpopulation\b/);
		assert.match(res.errors[0], /\bwithout\b/);
	});

	it("fails with a sentence naming finance_stats when finance_stats is empty and not in without", () => {
		const res = validateDatasetInputs({
			population: "bevoelkerung-data-2026-12-21.1",
			financeStats: "",
			without: "",
		});
		assert.equal(res.ok, false);
		assert.equal(res.errors.length, 1);
		assert.match(res.errors[0], /\bfinance_stats\b/);
		assert.match(res.errors[0], /\bwithout\b/);
	});

	it("names both inputs when both are empty and without is empty", () => {
		const res = validateDatasetInputs({ population: "", financeStats: "", without: "" });
		assert.equal(res.ok, false);
		assert.equal(res.errors.length, 2);
		assert.match(res.errors.join("\n"), /\bpopulation\b/);
		assert.match(res.errors.join("\n"), /\bfinance_stats\b/);
	});

	it("allows omitting parts named in without (comma or space separated)", () => {
		assert.equal(
			validateDatasetInputs({
				population: "",
				financeStats: "finanzstatistik-data-2026-12-21.1",
				without: "population",
			}).ok,
			true,
		);
		assert.equal(
			validateDatasetInputs({
				population: "bevoelkerung-data-2026-12-21.1",
				financeStats: "",
				without: "finance_stats",
			}).ok,
			true,
		);
		const both = validateDatasetInputs({
			population: "",
			financeStats: "",
			without: "population, finance_stats",
		});
		assert.equal(both.ok, true);
		assert.deepEqual(both.omitted, ["finance_stats", "population"]);
	});

	it("rejects unknown part names in without and contradictions where a part is both set and omitted", () => {
		const unknown = validateDatasetInputs({
			population: "bevoelkerung-data-2026-12-21.1",
			financeStats: "finanzstatistik-data-2026-12-21.1",
			without: "bevoelkerung",
		});
		assert.equal(unknown.ok, false);
		assert.match(unknown.errors[0], /bevoelkerung/);

		const contradiction = validateDatasetInputs({
			population: "bevoelkerung-data-2026-12-21.1",
			financeStats: "finanzstatistik-data-2026-12-21.1",
			without: "population",
		});
		assert.equal(contradiction.ok, false);
		assert.match(contradiction.errors[0], /\bpopulation\b/);
	});
});

describe("deploy-sync CLI and workflow wiring", () => {
	it("CLI check-inputs, manifest, and plan work end-to-end and write counts to stdout and github-output", async () => {
		const failCheck = spawnSync(process.execPath, [checkInputsScript], {
			env: {
				...process.env,
				INPUT_POPULATION: "",
				INPUT_FINANCE_STATS: "finanzstatistik-data-2026-12-21.1",
				INPUT_WITHOUT: "",
			},
			encoding: "utf8",
		});
		assert.equal(failCheck.status, 1);
		assert.match(failCheck.stderr, /\bpopulation\b/);

		const okCheck = spawnSync(process.execPath, [checkInputsScript], {
			env: {
				...process.env,
				INPUT_POPULATION: "",
				INPUT_FINANCE_STATS: "finanzstatistik-data-2026-12-21.1",
				INPUT_WITHOUT: "population",
			},
			encoding: "utf8",
		});
		assert.equal(okCheck.status, 0);

		const tmp = await mkdtemp(path.join(os.tmpdir(), "deploy-sync-cli-"));
		try {
			const dist1 = path.join(tmp, "dist1");
			const dist2 = path.join(tmp, "dist2");
			const m1 = path.join(tmp, "m1.json");
			const m2 = path.join(tmp, "m2.json");
			const stageDir = path.join(tmp, "stage");
			const lftpOut = path.join(tmp, "upload.lftp");
			const ghOut = path.join(tmp, "gh-out.txt");

			await writeTree(dist1, {
				".htaccess": "ErrorDocument 404 /404.html\n",
				"_astro/a.css": "a{}",
				"index.html": "v1",
				"old/index.html": "gone",
			});
			await writeTree(dist2, {
				".htaccess": "ErrorDocument 404 /404.html\n",
				"_astro/a.css": "a{}",
				"index.html": "v2",
			});

			for (const [d, out] of [
				[dist1, m1],
				[dist2, m2],
			]) {
				const res = spawnSync(process.execPath, [deploySyncScript, "manifest", d, out], { encoding: "utf8" });
				assert.equal(res.status, 0, res.stderr);
			}

			const planRes = spawnSync(
				process.execPath,
				[
					deploySyncScript,
					"plan",
					"--dist",
					dist2,
					"--local-manifest",
					m2,
					"--remote-manifest",
					m1,
					"--stage-dir",
					stageDir,
					"--lftp-out",
					lftpOut,
					"--github-output",
					ghOut,
				],
				{ encoding: "utf8" },
			);
			assert.equal(planRes.status, 0, planRes.stderr);
			assert.match(planRes.stdout, /1 sent/);
			assert.match(planRes.stdout, /2 kept/);
			assert.match(planRes.stdout, /1 deleted/);

			const ghOutText = await readFile(ghOut, "utf8");
			assert.match(ghOutText, /^mode=incremental$/m);
			assert.match(ghOutText, /^no_op=false$/m);
			assert.match(ghOutText, /^counts=1 sent, 2 kept, 1 deleted$/m);

			assert.equal(await readFile(path.join(stageDir, "pages", "index.html"), "utf8"), "v2");
		} finally {
			await rm(tmp, { recursive: true, force: true });
		}
	});

	it("F3: full upload never prints '0 deleted' before mirror --delete and counts actual lftp deletions after", async () => {
		const tmp = await mkdtemp(path.join(os.tmpdir(), "deploy-sync-f3-"));
		try {
			const dist = path.join(tmp, "dist");
			const manifestPath = path.join(tmp, "manifest.json");
			const stageDir = path.join(tmp, "stage");
			const lftpOut = path.join(tmp, "upload.lftp");
			const ghOut = path.join(tmp, "gh-out.txt");
			const lftpLog = path.join(tmp, "lftp.log");

			await writeTree(dist, {
				".htaccess": "ErrorDocument 404 /404.html\n",
				"_astro/a.css": "a{}",
				"daten/2026-12-22.1/manifest.json": "{}",
				"index.html": "v1",
			});

			const manRes = spawnSync(process.execPath, [deploySyncScript, "manifest", dist, manifestPath], {
				encoding: "utf8",
			});
			assert.equal(manRes.status, 0, manRes.stderr);

			const planRes = spawnSync(
				process.execPath,
				[
					deploySyncScript,
					"plan",
					"--dist",
					dist,
					"--local-manifest",
					manifestPath,
					"--stage-dir",
					stageDir,
					"--lftp-out",
					lftpOut,
					"--github-output",
					ghOut,
				],
				{ encoding: "utf8" },
			);
			assert.equal(planRes.status, 0, planRes.stderr);
			assert.doesNotMatch(planRes.stdout, /\b0 deleted\b/, "full plan stdout must not claim 0 deleted");
			const ghBefore = await readFile(ghOut, "utf8");
			assert.doesNotMatch(ghBefore, /\b0 deleted\b/, "full plan github-output must not claim 0 deleted");
			assert.match(ghBefore, /^deleted=unknown$/m);

			// F2 (review_2): lftp mirror --delete removes retired page folders recursively
			// with a single `Removing old directory` line without listing inner files.
			// Must NEVER report `0 deleted` when directories were removed.
			const dirsOnlyLog = path.join(tmp, "lftp-dirs.log");
			const ghDirs = path.join(tmp, "gh-dirs.txt");
			await writeFile(
				dirsOnlyLog,
				[
					"Transferring file `index.html'",
					DELETION_MARKER,
					"Removing old directory `2024/retired'",
					"Removing old directory `2023/old-unit'",
				].join("\n"),
				"utf8",
			);
			const dirsRes = spawnSync(
				process.execPath,
				[deploySyncScript, "finish-full", "--sent", "4", "--lftp-log", dirsOnlyLog, "--github-output", ghDirs],
				{ encoding: "utf8" },
			);
			assert.equal(dirsRes.status, 0, dirsRes.stderr);
			assert.doesNotMatch(dirsRes.stdout, /\b0 deleted\b/);
			assert.match(dirsRes.stdout, /4 sent, 0 kept, 2 folders deleted/);
			const ghDirsText = await readFile(ghDirs, "utf8");
			assert.doesNotMatch(ghDirsText, /\b0 deleted\b/);
			assert.match(ghDirsText, /^deleted_files=0$/m);
			assert.match(ghDirsText, /^deleted_dirs=2$/m);
			assert.match(ghDirsText, /^counts=4 sent, 0 kept, 2 folders deleted$/m);

			// Mixed files + directories: reports both honestly without inventing a total file count.
			await writeFile(
				lftpLog,
				[
					"Transferring file `index.html'",
					DELETION_MARKER,
					"Removing old directory `2024/retired'",
					"Removing old file `_astro/old.css'",
					"Removing old file `old/page.html'",
					"Total: 1 directory, 4 files, 0 symlinks",
				].join("\n"),
				"utf8",
			);
			const finishRes = spawnSync(
				process.execPath,
				[deploySyncScript, "finish-full", "--sent", "4", "--lftp-log", lftpLog, "--github-output", ghOut],
				{ encoding: "utf8" },
			);
			assert.equal(finishRes.status, 0, finishRes.stderr);
			assert.match(finishRes.stdout, /4 sent, 0 kept, 2 files and 1 folder deleted/);
			const ghAfter = await readFile(ghOut, "utf8");
			assert.match(ghAfter, /^deleted_files=2$/m);
			assert.match(ghAfter, /^deleted_dirs=1$/m);
			assert.match(ghAfter, /^counts=4 sent, 0 kept, 2 files and 1 folder deleted$/m);
		} finally {
			await rm(tmp, { recursive: true, force: true });
		}
	});

	it("haushalt.yml has without/full inputs, checks inputs before build, removes untrue size comment, keeps guards, and reports upload status on red runs", async () => {
		const workflowPath = path.join(repoRoot, ".github", "workflows", "haushalt.yml");
		const workflowRaw = await readFile(workflowPath, "utf8");
		const doc = YAML.parse(workflowRaw);

		const inputs = doc?.on?.workflow_dispatch?.inputs ?? {};
		assert.equal(inputs.without?.type, "string");
		assert.equal(inputs.without?.required, false);
		assert.equal(inputs.without?.default, "");
		assert.equal(inputs.full?.type, "boolean");
		assert.equal(inputs.full?.default, false);

		assert.doesNotMatch(workflowRaw, /changed in size/i, "untrue size-comparison comment must be removed");

		const steps = doc?.jobs?.deploy?.steps ?? [];
		const checkInputsIdx = steps.findIndex((s) => s.name === "Check dataset inputs");
		const buildIdx = steps.findIndex((s) => s.name === "Build from the release");
		const manifestIdx = steps.findIndex((s) => s.name === "Write dist/ manifest");
		const uploadIdx = steps.findIndex((s) => s.name === "Upload dist/");
		const smokeIdx = steps.findIndex((s) => s.name === "Smoke test");
		const summaryIdx = steps.findIndex((s) => s.name === "Write deploy summary");

		assert.ok(checkInputsIdx >= 0 && checkInputsIdx < buildIdx, "Check dataset inputs must run before build");
		assert.ok(
			manifestIdx > buildIdx && manifestIdx < uploadIdx,
			"manifest must be written after build and before upload",
		);
		assert.equal(steps[uploadIdx].id, "upload");
		assert.equal(steps[smokeIdx].id, "smoke");
		assert.ok(summaryIdx > smokeIdx, "Write deploy summary must run last");
		assert.equal(steps[summaryIdx].if, "always()");

		// Verify all upload guards remain intact.
		const uploadRun = String(steps[uploadIdx].run ?? "");
		assert.match(uploadRun, /HAUSHALT_FTP_HOST/);
		assert.match(uploadRun, /HAUSHALT_FTP_USER/);
		assert.match(uploadRun, /HAUSHALT_FTP_PASSWORD/);
		assert.match(uploadRun, /set ftp:ssl-force true/);
		assert.match(uploadRun, /set ftp:ssl-protect-data true/);
		assert.match(uploadRun, /set ssl:verify-certificate true/);
		assert.match(uploadRun, /getent hosts "\$host"/);
		assert.match(uploadRun, /listing="\$\(ftp "cls -1"\)"/);

		// Execute the actual Write deploy summary script across red and green outcomes.
		const summaryRun = String(steps[summaryIdx].run ?? "");
		const tmp = await mkdtemp(path.join(os.tmpdir(), "deploy-summary-"));
		try {
			const runSummary = async (envOverrides) => {
				const summaryFile = path.join(tmp, `summary-${Math.random().toString(36).slice(2)}.md`);
				const res = spawnSync("bash", ["-c", summaryRun], {
					env: {
						...process.env,
						GITHUB_STEP_SUMMARY: summaryFile,
						RELEASE_TAG: "haushalt-data-2026-12-22.1",
						POPULATION_TAG: "bevoelkerung-data-2026-12-21.1",
						FINANCE_STATS_TAG: "finanzstatistik-data-2026-12-21.1",
						WITHOUT_PARTS: "",
						FORCE_FULL: "false",
						UPLOAD_MODE: "incremental",
						UPLOAD_COUNTS: "5 sent, 5984 kept, 0 deleted",
						...envOverrides,
					},
					encoding: "utf8",
				});
				assert.equal(res.status, 0, res.stderr);
				return readFile(summaryFile, "utf8");
			};

			// The step reads what the upload step really sets; a wrong name would call a
			// half-finished upload "live site unchanged".
			const workflowText = await readFile(path.join(repoRoot, ".github/workflows/haushalt.yml"), "utf8");
			assert.match(workflowText, /UPLOAD_STARTED: \$\{\{ steps\.upload\.outputs\.started \}\}/);
			assert.match(workflowText, /echo "started=true" >> "\$GITHUB_OUTPUT"/);

			const smokeFailed = await runSummary({
				JOB_STATUS: "failure",
				UPLOAD_OUTCOME: "success",
				UPLOAD_STARTED: "true",
				SMOKE_OUTCOME: "failure",
			});
			assert.match(
				smokeFailed,
				/\*\*Upload:\*\* complete — this release is live; the run failed in the post-deploy smoke test/,
			);

			const uploadFailedMidway = await runSummary({
				JOB_STATUS: "failure",
				UPLOAD_OUTCOME: "failure",
				UPLOAD_STARTED: "true",
				SMOKE_OUTCOME: "skipped",
			});
			assert.match(uploadFailedMidway, /\*\*Upload:\*\* incomplete — failed during upload/);
			// F5 (review_2): aborted upload must label counts as planned, never state them as sent.
			assert.match(
				uploadFailedMidway,
				/^- \*\*Upload mode:\*\* incremental \(planned: 5 sent, 5984 kept, 0 deleted\)$/m,
			);

			const uploadGuardFailed = await runSummary({
				JOB_STATUS: "failure",
				UPLOAD_OUTCOME: "failure",
				UPLOAD_STARTED: "",
				SMOKE_OUTCOME: "skipped",
			});
			assert.match(uploadGuardFailed, /\*\*Upload:\*\* not complete — failed in upload guards/);

			const buildFailed = await runSummary({
				JOB_STATUS: "failure",
				UPLOAD_OUTCOME: "skipped",
				UPLOAD_STARTED: "",
				UPLOAD_MODE: "",
				UPLOAD_COUNTS: "",
				SMOKE_OUTCOME: "skipped",
			});
			assert.match(buildFailed, /\*\*Upload:\*\* not complete — workflow stopped before upload/);

			const allGreen = await runSummary({
				JOB_STATUS: "success",
				UPLOAD_OUTCOME: "success",
				UPLOAD_STARTED: "true",
				SMOKE_OUTCOME: "success",
			});
			assert.match(allGreen, /\*\*Upload:\*\* complete — this release is live\n/);
			// F5: each dataset tag must appear exactly once, not duplicated.
			assert.match(allGreen, /^- \*\*Population:\*\* `bevoelkerung-data-2026-12-21\.1`$/m);
			assert.match(allGreen, /^- \*\*Finance stats:\*\* `finanzstatistik-data-2026-12-21\.1`$/m);

			const omittedSummary = await runSummary({
				JOB_STATUS: "success",
				UPLOAD_OUTCOME: "success",
				UPLOAD_STARTED: "true",
				SMOKE_OUTCOME: "success",
				POPULATION_TAG: "",
				FINANCE_STATS_TAG: "",
				WITHOUT_PARTS: "population,finance_stats",
			});
			assert.match(omittedSummary, /^- \*\*Population:\*\* omitted$/m);
			assert.match(omittedSummary, /^- \*\*Finance stats:\*\* omitted$/m);
		} finally {
			await rm(tmp, { recursive: true, force: true });
		}
	});

	it("F4 & F6: executes Check dataset inputs and Upload dist/ steps with fake lftp/getent (guards, incremental, full, failed fetch)", async () => {
		const workflowPath = path.join(repoRoot, ".github", "workflows", "haushalt.yml");
		const doc = YAML.parse(await readFile(workflowPath, "utf8"));
		const steps = doc?.jobs?.deploy?.steps ?? [];
		const checkInputsStep = steps.find((s) => s.name === "Check dataset inputs");
		const manifestStep = steps.find((s) => s.name === "Write dist/ manifest");
		const uploadStep = steps.find((s) => s.name === "Upload dist/");
		assert.ok(checkInputsStep && manifestStep && uploadStep);

		const tmp = await mkdtemp(path.join(os.tmpdir(), "deploy-workflow-exec-"));
		try {
			const binDir = path.join(tmp, "bin");
			const workDir = path.join(tmp, "repo");
			const runnerTemp = path.join(tmp, "runner-temp");
			const distDir = path.join(workDir, "web", "haushalt", "dist");
			await mkdir(binDir, { recursive: true });
			await mkdir(path.join(workDir, "web", "haushalt", "scripts"), { recursive: true });
			await mkdir(path.join(workDir, "web", "_shared", "scripts"), { recursive: true });
			await mkdir(runnerTemp, { recursive: true });
			await copyFile(deploySyncScript, path.join(workDir, "web", "_shared", "scripts", "deploy-sync.mjs"));
			await copyFile(deploySyncCoreScript, path.join(workDir, "web", "_shared", "scripts", "_deploy-sync-core.mjs"));
			await copyFile(checkInputsScript, path.join(workDir, "web", "haushalt", "scripts", "check-deploy-inputs.mjs"));

			// Fake getent and fake lftp shims on PATH (written in Node to avoid shell-quoting ambiguity).
			const fakeGetent = path.join(binDir, "getent");
			await writeFile(
				fakeGetent,
				[
					`#!${process.execPath}`,
					'if (process.env.FAKE_GETENT_FAIL === "1") process.exit(2);',
					'console.log("127.0.0.1", process.argv[3] ?? "");',
				].join("\n"),
				"utf8",
			);
			await chmod(fakeGetent, 0o755);

			const fakeLftp = path.join(binDir, "lftp");
			await writeFile(
				fakeLftp,
				[
					`#!${process.execPath}`,
					'const { appendFileSync, copyFileSync } = require("node:fs");',
					'const idx = process.argv.indexOf("-e");',
					'const cmd = idx >= 0 ? (process.argv[idx + 1] ?? "") : "";',
					'appendFileSync(process.env.FAKE_LFTP_LOG, cmd + "\\n", "utf8");',
					'if (cmd.includes("cls -1a;")) {',
					'  const raw = process.env.FAKE_CLSA_LIST ?? "";',
					'  const hideDots = process.env.FAKE_HIDE_DOTFILES === "1" && !cmd.includes("ftp:list-options -a");',
					'  const out = hideDots ? raw.split("\\n").filter((l) => !l.startsWith(".")).join("\\n") : raw;',
					"  process.stdout.write(out);",
					"  process.exit(0);",
					"}",
					'if (cmd.includes("cls -1;")) {',
					'  process.stdout.write(process.env.FAKE_CLS_LIST ?? "");',
					"  process.exit(0);",
					"}",
					"const getMatch = cmd.match(/get \\.\\/\\.deploy-manifest\\.json -o '([^']+)'/);",
					"if (getMatch) {",
					'  if (process.env.FAKE_GET_FAIL === "1") {',
					'    console.error("lftp: simulated network timeout during get");',
					"    process.exit(1);",
					"  }",
					"  copyFileSync(process.env.FAKE_REMOTE_MANIFEST_FILE, getMatch[1]);",
					"  process.exit(0);",
					"}",
					"const srcMatch = cmd.match(/source '([^']+)'/);",
					"if (srcMatch) {",
					"  copyFileSync(srcMatch[1], process.env.FAKE_SOURCED_COPY);",
					'  process.stdout.write(process.env.FAKE_SOURCE_OUTPUT ?? "");',
					'  if (process.env.FAKE_SOURCE_FAIL === "1") {',
					'    console.error("lftp: simulated transfer failure");',
					"    process.exit(1);",
					"  }",
					"  process.exit(0);",
					"}",
					'console.error("unexpected fake lftp command:", cmd);',
					"process.exit(1);",
				].join("\n"),
				"utf8",
			);
			await chmod(fakeLftp, 0o755);

			const baseEnv = {
				...process.env,
				PATH: `${binDir}:${process.env.PATH ?? ""}`,
				RUNNER_TEMP: runnerTemp,
			};

			// F6 (1): Check dataset inputs fails on empty population without `without`.
			const badInputs = spawnSync("bash", ["-c", String(checkInputsStep.run)], {
				cwd: workDir,
				env: {
					...baseEnv,
					INPUT_POPULATION: "",
					INPUT_FINANCE_STATS: "finanzstatistik-data-2026-12-21.1",
					INPUT_WITHOUT: "",
				},
				encoding: "utf8",
			});
			assert.notEqual(badInputs.status, 0, "Check dataset inputs must fail when population is missing");
			assert.match(badInputs.stderr, /\bpopulation\b/);

			// Build a small dist/ and run Write dist/ manifest step.
			await writeTree(distDir, {
				".htaccess": "ErrorDocument 404 /404.html\n",
				"_astro/app.aaa.css": "body{}",
				"daten/2026-12-22.1/manifest.json": '{"label":"2026-12-22.1"}',
				"daten/index.html": "<p>data</p>",
				"index.html": "<p>v2</p>",
			});
			const manStepRes = spawnSync("bash", ["-c", String(manifestStep.run)], {
				cwd: workDir,
				env: baseEnv,
				encoding: "utf8",
			});
			assert.equal(manStepRes.status, 0, manStepRes.stderr);

			const runUpload = async (extraEnv) => {
				const lftpLog = path.join(tmp, `lftp-calls-${Math.random().toString(36).slice(2)}.log`);
				const ghOut = path.join(tmp, `gh-out-${Math.random().toString(36).slice(2)}.txt`);
				const sourcedCopy = path.join(tmp, `sourced-${Math.random().toString(36).slice(2)}.lftp`);
				await writeFile(ghOut, "", "utf8");
				const res = spawnSync("bash", ["-c", String(uploadStep.run)], {
					cwd: workDir,
					env: {
						...baseEnv,
						GITHUB_OUTPUT: ghOut,
						FTP_HOST: "example.test",
						FTP_USER: "deploy",
						FTP_PASSWORD: "secret",
						FORCE_FULL: "false",
						FAKE_LFTP_LOG: lftpLog,
						FAKE_SOURCED_COPY: sourcedCopy,
						FAKE_CLS_LIST: "_astro/\nindex.html\n",
						FAKE_CLSA_LIST: ".deploy-manifest.json\n_astro/\nindex.html\n",
						...extraEnv,
					},
					encoding: "utf8",
				});
				const ghOutText = await readFile(ghOut, "utf8");
				const callsText = await readFile(lftpLog, "utf8").catch(() => "");
				const sourcedText = await readFile(sourcedCopy, "utf8").catch(() => null);
				return { res, ghOutText, callsText, sourcedText };
			};

			// F6 (2) & F4 (review_2): missing secret, non-bare host, and failed DNS resolution fail before calling lftp.
			const noHost = await runUpload({ FTP_HOST: "" });
			assert.notEqual(noHost.res.status, 0, "missing HAUSHALT_FTP_HOST must fail");
			assert.equal(noHost.callsText, "", "lftp must not be invoked when host secret is missing");

			const urlHost = await runUpload({ FTP_HOST: "ftp://example.test" });
			assert.notEqual(urlHost.res.status, 0, "non-bare FTP_HOST must fail");
			assert.equal(urlHost.callsText, "", "lftp must not be invoked for non-bare host");

			const badDns = await runUpload({ FAKE_GETENT_FAIL: "1" });
			assert.notEqual(badDns.res.status, 0, "unresolvable FTP_HOST must fail via getent");
			assert.equal(badDns.callsText, "", "lftp must not be invoked when getent fails");

			// F6 (3): foreign-folder guard exits non-zero when folder has no _astro/.
			const foreign = await runUpload({ FAKE_CLS_LIST: "other-site/\nindex.html\n" });
			assert.notEqual(foreign.res.status, 0, "foreign folder without _astro/ must fail");
			assert.equal(foreign.sourcedText, null, "foreign folder must never source upload script");

			// Prepare a remote manifest where only index.html differs.
			const prevDist = path.join(tmp, "prev-dist");
			await writeTree(prevDist, {
				".htaccess": "ErrorDocument 404 /404.html\n",
				"_astro/app.aaa.css": "body{}",
				"daten/2026-12-22.1/manifest.json": '{"label":"2026-12-22.1"}',
				"daten/index.html": "<p>data</p>",
				"index.html": "<p>v1</p>",
			});
			const prevManifestFile = path.join(tmp, "remote-prev.json");
			await writeFile(prevManifestFile, JSON.stringify(await buildManifest(prevDist)), "utf8");

			// F6 (4) & F4 (review_2): incremental upload passes TLS + cmd:fail-exit settings, sources lftp script, writes started=true.
			const inc = await runUpload({ FAKE_REMOTE_MANIFEST_FILE: prevManifestFile });
			assert.equal(inc.res.status, 0, inc.res.stderr);
			assert.match(inc.callsText, /set ftp:ssl-force true/);
			assert.match(inc.callsText, /set ftp:ssl-protect-data true/);
			assert.match(inc.callsText, /set ssl:verify-certificate true/);
			assert.match(inc.callsText, /set cmd:fail-exit true/);
			assert.match(inc.ghOutText, /^mode=incremental$/m);
			assert.match(inc.ghOutText, /^started=true$/m);
			assert.match(inc.ghOutText, /^counts=1 sent, 4 kept, 0 deleted$/m);
			assert.ok(inc.sourcedText, "incremental upload must source generated lftp script");
			assert.match(inc.sourcedText, /--transfer-all/);
			assert.doesNotMatch(inc.sourcedText, /set cmd:fail-exit false\nrm(?:\s+-f)? '\.\/\.deploy-manifest\.json'/);

			// F4 (review_2): a failing lftp source transfer must turn Upload dist/ red (pipefail with tee)
			// while recording started=true so the summary reports incomplete (never complete).
			const failedTransfer = await runUpload({
				FAKE_REMOTE_MANIFEST_FILE: prevManifestFile,
				FAKE_SOURCE_FAIL: "1",
			});
			assert.notEqual(
				failedTransfer.res.status,
				0,
				"F4: failed lftp transfer behind tee must exit non-zero (pipefail)",
			);
			assert.match(failedTransfer.ghOutText, /^started=true$/m);

			// F6 (5): FORCE_FULL=true forces full mode, removes existing manifest strictly, and counts lftp deletions.
			const forced = await runUpload({
				FORCE_FULL: "true",
				FAKE_REMOTE_MANIFEST_FILE: prevManifestFile,
				FAKE_SOURCE_OUTPUT: `${DELETION_MARKER}\n` + "Removing old file `old1.html'\nRemoving old file `old2.html'\n",
			});
			assert.equal(forced.res.status, 0, forced.res.stderr);
			assert.match(forced.ghOutText, /^mode=full$/m);
			assert.match(forced.ghOutText, /^reason=forced$/m);
			assert.match(forced.ghOutText, /^started=true$/m);
			assert.match(forced.ghOutText, /^deleted=2$/m);
			assert.match(forced.ghOutText, /^counts=5 sent, 0 kept, 2 deleted$/m);
			assert.ok(forced.sourcedText);
			assert.doesNotMatch(
				forced.sourcedText,
				/set cmd:fail-exit false\nrm -f '\.\/\.deploy-manifest\.json'/,
				"forced full with existing remote manifest must remove it strictly",
			);

			// F4 & F7: when .deploy-manifest.json exists and get fails, fallback to full uses ftp:list-options -a
			// and removes it STRICTLY with plain `rm` (no `-f`, no `set cmd:fail-exit false`).
			const failedGet = await runUpload({
				FAKE_HIDE_DOTFILES: "1",
				FAKE_GET_FAIL: "1",
				FAKE_SOURCE_OUTPUT: `${DELETION_MARKER}\n` + "Removing old file `stale.html'\n",
			});
			assert.equal(failedGet.res.status, 0, failedGet.res.stderr);
			assert.match(failedGet.ghOutText, /^mode=full$/m);
			assert.match(failedGet.ghOutText, /^reason=unreadable$/m);
			assert.ok(failedGet.sourcedText);
			assert.doesNotMatch(
				failedGet.sourcedText,
				/set cmd:fail-exit false\nrm(?:\s+-f)? '\.\/\.deploy-manifest\.json'/,
				"F4: existing remote manifest whose fetch failed must be removed strictly under cmd:fail-exit true",
			);
			assert.match(
				failedGet.sourcedText,
				/\nrm '\.\/\.deploy-manifest\.json'\n/,
				"F7: strict manifest removal must use plain `rm` without `-f`",
			);

			// F1: on a server that hides dotfiles in plain listings (even ignoring LIST -a),
			// direct `get` still fetches .deploy-manifest.json so incremental uploads work.
			const hiddenDots = await runUpload({
				FAKE_HIDE_DOTFILES: "1",
				FAKE_CLSA_LIST: "_astro/\nindex.html\n",
				FAKE_REMOTE_MANIFEST_FILE: prevManifestFile,
			});
			assert.equal(hiddenDots.res.status, 0, hiddenDots.res.stderr);
			assert.match(hiddenDots.ghOutText, /^mode=incremental$/m, "F1: dotfile-hiding server must still run incremental");
			assert.match(hiddenDots.ghOutText, /^counts=1 sent, 4 kept, 0 deleted$/m);
			assert.ok(hiddenDots.sourcedText);
			assert.match(hiddenDots.sourcedText, /\nrm '\.\/\.deploy-manifest\.json'\n/);

			// When get fails and cls -1a (with ftp:list-options -a) shows NO .deploy-manifest.json,
			// full mode uses tolerant removal.
			const absent = await runUpload({
				FAKE_CLSA_LIST: "_astro/\nindex.html\n",
				FAKE_GET_FAIL: "1",
			});
			assert.equal(absent.res.status, 0, absent.res.stderr);
			assert.match(absent.ghOutText, /^mode=full$/m);
			assert.match(absent.ghOutText, /^reason=missing$/m);
			assert.ok(absent.sourcedText);
			assert.match(
				absent.sourcedText,
				/set cmd:fail-exit false\nrm -f '\.\/\.deploy-manifest\.json'\nset cmd:fail-exit true/,
			);

			// No-op: identical remote manifest skips sourcing lftp and does not mark started=true.
			const sameManifestFile = path.join(tmp, "remote-same.json");
			await writeFile(sameManifestFile, JSON.stringify(await buildManifest(distDir)), "utf8");
			const noop = await runUpload({ FAKE_REMOTE_MANIFEST_FILE: sameManifestFile });
			assert.equal(noop.res.status, 0, noop.res.stderr);
			assert.match(noop.ghOutText, /^no_op=true$/m);
			assert.doesNotMatch(noop.ghOutText, /^started=true$/m);
			assert.equal(noop.sourcedText, null, "no-op must not source any upload lftp script");
		} finally {
			await rm(tmp, { recursive: true, force: true });
		}
	});

	it("F8 (review_2): public/.htaccess blocks .deploy-manifest.json via mod_rewrite [F,L] without Require (no AuthConfig dependency)", async () => {
		const htaccess = await readFile(path.join(pkgRoot, "public", ".htaccess"), "utf8");
		assert.doesNotMatch(
			htaccess,
			/\bRequire\b/,
			"public/.htaccess must not rely on AllowOverride AuthConfig (`Require`)",
		);
		assert.match(
			htaccess,
			/<IfModule\s+mod_rewrite\.c>[\s\S]*?RewriteEngine\s+On[\s\S]*?RewriteRule\s+\^\\\.deploy-manifest\\\.json\$\s+-\s+\[F,L\][\s\S]*?<\/IfModule>/,
			"public/.htaccess must block HTTP access to .deploy-manifest.json via mod_rewrite [F,L]",
		);
	});
});
