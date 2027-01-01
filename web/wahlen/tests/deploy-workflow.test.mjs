// Unit tests verifying .github/workflows/wahlen.yml contract and security posture:
// - workflow_dispatch only (no pull_request/push/schedule -> no secret readable by a PR)
// - main-only job guard, contents: read permission, own concurrency group
// - every action pinned to the exact commit named in .github/workflows/haushalt.yml
// - release tag regex guard and FTP secrets check before installing/building
// - delegates upload to scripts/deploy-upload.sh and live check to scripts/check-live-portal.mjs
// - passes actionlint and zizmor offline.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import YAML from "yaml";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "../../..");
const wahlenWfPath = path.join(repoRoot, ".github/workflows/wahlen.yml");
const haushaltWfPath = path.join(repoRoot, ".github/workflows/haushalt.yml");

function collectActionPins(workflowDoc) {
	const pins = new Map();
	for (const job of Object.values(workflowDoc.jobs ?? {})) {
		for (const step of job.steps ?? []) {
			if (typeof step.uses !== "string") continue;
			const at = step.uses.indexOf("@");
			assert.ok(at > 0, `Unpinned action: ${step.uses}`);
			const name = step.uses.slice(0, at);
			const ref = step.uses.slice(at + 1);
			assert.match(ref, /^[0-9a-f]{40}$/, `Action ${name} must be pinned by full 40-char commit SHA, got ${ref}`);
			pins.set(name, ref);
		}
	}
	return pins;
}

test("wahlen.yml enforces workflow_dispatch-only, main-only, contents:read, concurrency, pinned commits, and guards", async () => {
	const wahlenRaw = await readFile(wahlenWfPath, "utf8");
	const haushaltRaw = await readFile(haushaltWfPath, "utf8");
	const wf = YAML.parse(wahlenRaw);
	const hh = YAML.parse(haushaltRaw);

	// Trigger: workflow_dispatch ONLY -> no PR or push can ever access repository secrets.
	assert.deepEqual(Object.keys(wf.on), ["workflow_dispatch"]);
	const inputs = wf.on.workflow_dispatch.inputs;
	assert.deepEqual(Object.keys(inputs).sort(), ["full", "release", "smoke"]);
	assert.equal(inputs.release.required, true);
	assert.equal(inputs.full.type, "boolean");
	assert.equal(inputs.smoke.type, "boolean");

	// Least-privilege permissions & dedicated concurrency group.
	assert.deepEqual(wf.permissions, { contents: "read" });
	assert.equal(wf.concurrency.group, "wahlen-deploy");
	assert.notEqual(wf.concurrency.group, hh.concurrency.group);
	assert.equal(wf.concurrency["cancel-in-progress"], false);

	// Single deploy job guarded to refs/heads/main.
	const deploy = wf.jobs.deploy;
	assert.equal(deploy.if, "github.ref == 'refs/heads/main'");

	// Action pins match haushalt.yml commits verbatim.
	const wahlenPins = collectActionPins(wf);
	const haushaltPins = collectActionPins(hh);
	assert.ok(wahlenPins.size >= 3);
	for (const [action, sha] of wahlenPins.entries()) {
		assert.equal(
			haushaltPins.get(action),
			sha,
			`Action ${action} pin ${sha} must match haushalt.yml (${haushaltPins.get(action)})`,
		);
	}

	// Step ordering: tag & secret guards happen before pnpm install and build.
	const steps = deploy.steps;
	const guardIdx = steps.findIndex(
		(s) =>
			typeof s.run === "string" &&
			s.run.includes("wahlen-data-[0-9]{4}-[0-9]{2}-[0-9]{2}\\.[0-9]+") &&
			s.run.includes("scripts/deploy-upload.sh --check-secrets --secret-prefix WAHLEN_FTP"),
	);
	const installIdx = steps.findIndex((s) => typeof s.run === "string" && s.run.includes("pnpm --dir web install"));
	const unpackIdx = steps.findIndex(
		(s) => typeof s.run === "string" && s.run.includes("web/wahlen/scripts/release-archive.mjs unpack"),
	);
	const checkIdx = steps.findIndex(
		(s) =>
			typeof s.run === "string" &&
			s.run.includes("pnpm --dir web/_shared run check") &&
			s.run.includes("pnpm --dir web/wahlen run check"),
	);
	const buildIdx = steps.findIndex(
		(s) => typeof s.run === "string" && s.run.includes("pnpm --dir web/wahlen run build"),
	);
	const uploadIdx = steps.findIndex(
		(s) =>
			typeof s.run === "string" &&
			s.run.includes("bash scripts/deploy-upload.sh") &&
			s.run.includes("--dist web/wahlen/dist"),
	);
	const smokeIdx = steps.findIndex(
		(s) => typeof s.run === "string" && s.run.includes("node scripts/check-live-portal.mjs"),
	);

	assert.ok(guardIdx >= 0 && guardIdx < installIdx, "Tag and FTP secret checks must run before pnpm install");
	assert.ok(
		installIdx < unpackIdx && unpackIdx < checkIdx && checkIdx < buildIdx,
		"Archive unpack & package checks (including web/_shared) must run before build",
	);
	assert.ok(buildIdx < uploadIdx && uploadIdx < smokeIdx, "Upload must follow build and precede live check");

	// M2: Build verifies .portal-id and upload enforces --portal-id wahlen.
	assert.match(steps[buildIdx].run, /test -f web\/wahlen\/dist\/\.portal-id/);
	assert.match(steps[uploadIdx].run, /--portal-id wahlen/);

	// M1: Deploy summary for a broken upload states that the folder may hold a part of it.
	const summaryStep = steps.find((s) => s.name === "Write deploy summary");
	assert.ok(summaryStep && typeof summaryStep.run === "string");
	const brokenSummary = spawnSync("bash", ["-c", summaryStep.run], {
		cwd: repoRoot,
		env: {
			...process.env,
			GITHUB_STEP_SUMMARY: "/dev/null",
			JOB_STATUS: "failure",
			UPLOAD_OUTCOME: "failure",
			UPLOAD_STARTED: "true",
			UPLOAD_MODE: "full",
			UPLOAD_COUNTS: "10 sent, 0 kept, deletions via mirror --delete",
			SMOKE_OUTCOME: "skipped",
			RELEASE_TAG: "wahlen-data-2026-03-01.1",
			FORCE_FULL: "false",
		},
		encoding: "utf8",
	});
	assert.equal(brokenSummary.status, 0, brokenSummary.stderr);
	assert.match(brokenSummary.stdout, /may hold a part of/i);

	// L1: Execute the actual guard step shell to prove multi-line tags are rejected.
	const runGuard = (tag) =>
		spawnSync("bash", ["-c", steps[guardIdx].run], {
			cwd: repoRoot,
			env: {
				...process.env,
				TAG: tag,
				FTP_HOST: "ftp.erlenhagen.example",
				FTP_USER: "u-wahlen",
				FTP_PASSWORD: "secret",
			},
			encoding: "utf8",
		});
	assert.equal(runGuard("wahlen-data-2026-03-01.1").status, 0, "Valid single-line tag must pass guard");
	for (const badTag of [
		"x; evil --flag\nwahlen-data-2026-03-01.1",
		"wahlen-data-2026-03-01.1\nevil",
		"haushalt-data-2026-03-01.1",
	]) {
		assert.notEqual(runGuard(badTag).status, 0, `Guard must reject invalid/multi-line tag: ${JSON.stringify(badTag)}`);
	}

	// All three WAHLEN_FTP_* secrets are checked early and passed via env (never interpolated in run).
	const guardEnv = steps[guardIdx].env ?? {};
	assert.match(guardEnv.FTP_HOST, /^\$\{\{\s*secrets\.WAHLEN_FTP_HOST\s*\}\}$/);
	assert.match(guardEnv.FTP_USER, /^\$\{\{\s*secrets\.WAHLEN_FTP_USER\s*\}\}$/);
	assert.match(guardEnv.FTP_PASSWORD, /^\$\{\{\s*secrets\.WAHLEN_FTP_PASSWORD\s*\}\}$/);
	for (const step of steps) {
		if (typeof step.run === "string") {
			assert.doesNotMatch(step.run, /\$\{\{\s*(?:secrets|inputs)\./, "Never interpolate secrets/inputs in run:");
		}
	}
});

test("wahlen.yml passes actionlint and zizmor offline", (t) => {
	const al = spawnSync("actionlint", [wahlenWfPath], { cwd: repoRoot, encoding: "utf8" });
	if (al.error?.code === "ENOENT") {
		t.skip("actionlint not on PATH");
		return;
	}
	assert.equal(al.status, 0, `actionlint failed:\n${al.stdout}\n${al.stderr}`);

	const zz = spawnSync("zizmor", ["--offline", "--quiet", wahlenWfPath], { cwd: repoRoot, encoding: "utf8" });
	if (zz.error?.code === "ENOENT") {
		t.skip("zizmor not on PATH");
		return;
	}
	assert.equal(zz.status, 0, `zizmor failed:\n${zz.stdout}\n${zz.stderr}`);
});
