// Unit tests verifying .github/workflows/termine.yml contract and security posture:
// - workflow_dispatch + daily schedule ONLY (no pull_request/push -> no secret readable by a PR)
// - main-only job guard, contents: read permission, own concurrency group
// - every action pinned to the exact commit named in .github/workflows/haushalt.yml
// - KALENDER_FTP_* secrets handed as FTP_*: missing secret exits green with notice on schedule, red on dispatch
// - passes --foreign patterns and --portal-id termine to scripts/deploy-upload.sh
// - runs scripts/check-live-portal.mjs with --portal termine --data-time --check-feeds
// - passes actionlint and zizmor offline.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import YAML from "yaml";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "../../..");
const termineWfPath = path.join(repoRoot, ".github/workflows/termine.yml");
const haushaltWfPath = path.join(repoRoot, ".github/workflows/haushalt.yml");
const wahlenWfPath = path.join(repoRoot, ".github/workflows/wahlen.yml");

function collectActionPins(workflowDoc) {
	const pins = new Map();
	for (const job of Object.values(workflowDoc.jobs ?? {})) {
		for (const step of job.steps ?? []) {
			if (typeof step.uses !== "string") continue;
			const at = step.uses.indexOf("@");
			assert.ok(at > 0, `Unpinned action: ${step.uses}`);
			const name = step.uses.slice(0, at);
			const ref = step.uses.slice(at + 1);
			assert.match(ref, /^[0-9a-f]{40}$/, `Action ${name} must be pinned by full 40-char SHA, got ${ref}`);
			pins.set(name, ref);
		}
	}
	return pins;
}

test("termine.yml enforces schedule+dispatch only, main-only, contents:read, concurrency, pinned commits, foreign flags, and secret handling", async () => {
	const wf = YAML.parse(await readFile(termineWfPath, "utf8"));
	const hh = YAML.parse(await readFile(haushaltWfPath, "utf8"));
	const wh = YAML.parse(await readFile(wahlenWfPath, "utf8"));

	// Triggers: schedule + workflow_dispatch ONLY -> no PR can access secrets.
	assert.deepEqual(Object.keys(wf.on).sort(), ["schedule", "workflow_dispatch"]);
	assert.equal(wf.on.schedule.length, 1);
	assert.match(wf.on.schedule[0].cron, /^\d+\s+\d+\s+\*\s+\*\s+\*$/);
	const inputs = wf.on.workflow_dispatch.inputs;
	assert.deepEqual(Object.keys(inputs).sort(), ["api_dir", "full", "smoke"]);
	assert.equal(inputs.api_dir.type, "string");
	assert.equal(inputs.api_dir.required ?? false, false);
	assert.equal(inputs.full.type, "boolean");
	assert.equal(inputs.smoke.type, "boolean");

	// Least-privilege permissions & dedicated concurrency group.
	assert.deepEqual(wf.permissions, { contents: "read" });
	assert.equal(wf.concurrency.group, "termine-deploy");
	assert.notEqual(wf.concurrency.group, hh.concurrency.group);
	assert.notEqual(wf.concurrency.group, wh.concurrency.group);
	assert.equal(wf.concurrency["cancel-in-progress"], false);

	const deploy = wf.jobs.deploy;
	assert.equal(deploy.if, "github.ref == 'refs/heads/main'");

	// Action pins match haushalt.yml commits verbatim.
	const terminePins = collectActionPins(wf);
	const haushaltPins = collectActionPins(hh);
	assert.ok(terminePins.size >= 3);
	for (const [action, sha] of terminePins.entries()) {
		assert.equal(haushaltPins.get(action), sha, `Action ${action} pin must match haushalt.yml`);
	}

	const steps = deploy.steps;
	const secretIdx = steps.findIndex((s) => s.id === "secrets");
	const installIdx = steps.findIndex((s) => typeof s.run === "string" && s.run.includes("pnpm --dir web install"));
	const fetchIdx = steps.findIndex(
		(s) => typeof s.run === "string" && s.run.includes("web/termine/scripts/fetch-api.mjs"),
	);
	const checkIdx = steps.findIndex(
		(s) =>
			typeof s.run === "string" &&
			s.run.includes("pnpm --dir web/_shared run check") &&
			s.run.includes("pnpm --dir web/termine run check"),
	);
	const buildIdx = steps.findIndex(
		(s) => typeof s.run === "string" && s.run.includes("pnpm --dir web/termine run build"),
	);
	const uploadIdx = steps.findIndex(
		(s) =>
			typeof s.run === "string" &&
			s.run.includes("bash scripts/deploy-upload.sh") &&
			s.run.includes("--dist web/termine/dist"),
	);
	const smokeIdx = steps.findIndex(
		(s) => typeof s.run === "string" && s.run.includes("node scripts/check-live-portal.mjs"),
	);

	assert.ok(secretIdx >= 0 && secretIdx < installIdx, "Secret check must run before pnpm install");
	assert.ok(
		installIdx < fetchIdx && fetchIdx < checkIdx && checkIdx < buildIdx,
		"Live API fetch & package checks (including web/_shared) must run before build",
	);
	assert.ok(buildIdx < uploadIdx && uploadIdx < smokeIdx, "Upload must follow build and precede live check");

	// Foreign feed protections & portal-id are passed to scripts/deploy-upload.sh.
	assert.match(steps[uploadIdx].run, /--portal-id termine/);
	assert.match(steps[uploadIdx].run, /--secret-prefix KALENDER_FTP/);
	assert.match(steps[uploadIdx].run, /--foreign '\^abo\/\[a-z0-9\]\[a-z0-9-\]\*\\\.\(ics\|xml\)\$'/);
	assert.match(steps[uploadIdx].run, /--foreign '\^api\/v1\/\(dates\|feeds\|sources\)\\\.json\$'/);
	assert.match(steps[uploadIdx].run, /--foreign '\^termin\/\[0-9a-f\]\{8\}-/);

	// Live check passes --portal termine, --data-time and --check-feeds.
	assert.match(steps[smokeIdx].run, /--portal termine/);
	assert.match(steps[smokeIdx].run, /--data-time "\$DATA_TIME"/);
	assert.match(steps[smokeIdx].run, /--check-feeds/);

	// Secrets passed strictly via env (never interpolated into run:).
	const secretEnv = steps[secretIdx].env ?? {};
	assert.match(secretEnv.FTP_HOST, /^\$\{\{\s*secrets\.KALENDER_FTP_HOST\s*\}\}$/);
	assert.match(secretEnv.FTP_USER, /^\$\{\{\s*secrets\.KALENDER_FTP_USER\s*\}\}$/);
	assert.match(secretEnv.FTP_PASSWORD, /^\$\{\{\s*secrets\.KALENDER_FTP_PASSWORD\s*\}\}$/);
	for (const step of steps) {
		if (typeof step.run === "string") {
			assert.doesNotMatch(step.run, /\$\{\{\s*(?:secrets|inputs)\./, "Never interpolate secrets/inputs in run:");
		}
	}

	// Execute actual secret-check step script: missing secret -> green + notice on schedule, red on manual run.
	const tmp = await mkdtemp(path.join(tmpdir(), "termine-wf-secret-"));
	try {
		const ghOutSched = path.join(tmp, "sched.out");
		const schedMissing = spawnSync("bash", ["-c", steps[secretIdx].run], {
			cwd: repoRoot,
			env: {
				...process.env,
				GITHUB_OUTPUT: ghOutSched,
				EVENT_NAME: "schedule",
				FTP_HOST: "ftp.seedorf.invalid",
				FTP_USER: "",
				FTP_PASSWORD: "secret",
			},
			encoding: "utf8",
		});
		assert.equal(schedMissing.status, 0, `Scheduled run with missing secret must exit 0:\n${schedMissing.stderr}`);
		assert.match(schedMissing.stdout, /::notice::.*KALENDER_FTP_USER/);
		assert.match(await readFile(ghOutSched, "utf8"), /^ready=false$/m);

		const manualMissing = spawnSync("bash", ["-c", steps[secretIdx].run], {
			cwd: repoRoot,
			env: {
				...process.env,
				GITHUB_OUTPUT: path.join(tmp, "manual.out"),
				EVENT_NAME: "workflow_dispatch",
				FTP_HOST: "ftp.seedorf.invalid",
				FTP_USER: "",
				FTP_PASSWORD: "secret",
			},
			encoding: "utf8",
		});
		assert.notEqual(manualMissing.status, 0, "Manual run with missing secret must exit non-zero");
		assert.match(manualMissing.stderr, /KALENDER_FTP_USER/);

		const ghOutOk = path.join(tmp, "ok.out");
		const allSet = spawnSync("bash", ["-c", steps[secretIdx].run], {
			cwd: repoRoot,
			env: {
				...process.env,
				GITHUB_OUTPUT: ghOutOk,
				EVENT_NAME: "workflow_dispatch",
				FTP_HOST: "ftp.seedorf.invalid",
				FTP_USER: "u-termine",
				FTP_PASSWORD: "secret",
			},
			encoding: "utf8",
		});
		assert.equal(allSet.status, 0, allSet.stderr);
		assert.match(await readFile(ghOutOk, "utf8"), /^ready=true$/m);

		// Finding 2: execute fetch step with api_dir set -> uses --from-dir cleanly without network, rejects traversal/multiline.
		const fetchStep = steps[fetchIdx];
		assert.match(fetchStep.env?.API_DIR ?? "", /^\$\{\{\s*inputs\.api_dir\s*\}\}$/);
		const ghEnv = path.join(tmp, "fetch.env");
		const runnerTmp = path.join(tmp, "runner");
		const fromDirRun = spawnSync("bash", ["-c", fetchStep.run], {
			cwd: repoRoot,
			env: {
				...process.env,
				RUNNER_TEMP: runnerTmp,
				GITHUB_ENV: ghEnv,
				API_DIR: "web/termine/tests/fixture/api",
			},
			encoding: "utf8",
		});
		assert.equal(fromDirRun.status, 0, `Fetch step with api_dir failed:\n${fromDirRun.stdout}\n${fromDirRun.stderr}`);
		assert.match(await readFile(ghEnv, "utf8"), /^DATA_TIME=/m);
		assert.match(fromDirRun.stdout, /::notice::.*not compared with the last build/);

		for (const badDir of ["../outside", "/etc", "web/termine/tests/fixture/api\nevil"]) {
			const badRun = spawnSync("bash", ["-c", fetchStep.run], {
				cwd: repoRoot,
				env: { ...process.env, RUNNER_TEMP: runnerTmp, GITHUB_ENV: ghEnv, API_DIR: badDir },
				encoding: "utf8",
			});
			assert.notEqual(badRun.status, 0, `Fetch step must reject unsafe api_dir ${JSON.stringify(badDir)}`);
		}
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});

test("termine.yml passes actionlint and zizmor offline", (t) => {
	const al = spawnSync("actionlint", [termineWfPath], { cwd: repoRoot, encoding: "utf8" });
	if (al.error?.code === "ENOENT") {
		t.skip("actionlint not on PATH");
		return;
	}
	assert.equal(al.status, 0, `actionlint failed:\n${al.stdout}\n${al.stderr}`);

	const zz = spawnSync("zizmor", ["--offline", "--quiet", termineWfPath], { cwd: repoRoot, encoding: "utf8" });
	if (zz.error?.code === "ENOENT") {
		t.skip("zizmor not on PATH");
		return;
	}
	assert.equal(zz.status, 0, `zizmor failed:\n${zz.stdout}\n${zz.stderr}`);
});
