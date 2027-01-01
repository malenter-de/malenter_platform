// Unit tests for scripts/deploy-upload.sh against an invented lftp on PATH:
// - shellcheck clean
// - missing secrets name the exact secret and never print values
// - host validation & DNS guard
// - password passed only via LFTP_PASSWORD env, never in argv
// - mandatory verified TLS settings on every lftp invocation
// - foreign non-empty target folder refused; empty / index.htm / _astro/ allowed
// - full upload, incremental no-op, incremental diff, --full, unreadable remote manifest.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmod, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { createStatefulFakeLftp } from "web-shared/testing/fake-lftp";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "../../..");
const uploadScript = path.join(repoRoot, "scripts/deploy-upload.sh");

async function createFakeTools(binDir, stateFile) {
	await mkdir(binDir, { recursive: true });
	const fakeLftp = `#!/usr/bin/env bash
set -euo pipefail
state_dir="${stateFile}"
log_file="$state_dir/lftp-calls.jsonl"
python3 - "$log_file" "$state_dir" "$@" <<'PY'
import json, os, re, shutil, sys
from pathlib import Path

log_file, state_dir = Path(sys.argv[1]), Path(sys.argv[2])
argv = sys.argv[3:]
record = {
    "argv": argv,
    "env_password_set": bool(os.environ.get("LFTP_PASSWORD")),
    "env_password": os.environ.get("LFTP_PASSWORD", ""),
}
with log_file.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(record) + "\\n")

cmd_arg = argv[argv.index("-e") + 1] if "-e" in argv else ""
mode_file = state_dir / "mode.json"
cfg = json.loads(mode_file.read_text(encoding="utf-8"))

if "; cls -1;" in cmd_arg:
    for line in cfg.get("cls", []):
        print(line)
    sys.exit(0)
if "cls -1a" in cmd_arg:
    for line in cfg.get("cls_all", []):
        print(line)
    sys.exit(0)
m_get = re.search(r"get \\./([^\\s']+) -o '([^']+)'", cmd_arg)
if m_get:
    remote_name, out_path = m_get.group(1), m_get.group(2)
    if remote_name == ".deploy-manifest.json" and cfg.get("remote_manifest_body") is not None:
        Path(out_path).write_text(cfg["remote_manifest_body"], encoding="utf-8")
        sys.exit(0)
    if remote_name == ".portal-id" and cfg.get("remote_portal_id") is not None:
        Path(out_path).write_text(cfg["remote_portal_id"], encoding="utf-8")
        sys.exit(0)
    sys.exit(1)
m_src = re.search(r"source '([^']+)'", cmd_arg)
if m_src:
    script_text = Path(m_src.group(1)).read_text(encoding="utf-8")
    (state_dir / "executed.lftp").write_text(script_text, encoding="utf-8")
    for line in script_text.splitlines():
        if line.startswith("echo "):
            print(line[5:])
    for line in cfg.get("extra_lftp_output", []):
        print(line)
    sys.exit(0)
sys.exit(0)
PY
`;
	const fakeGetent = `#!/usr/bin/env bash
if [ "$1" = "hosts" ] && [ "$2" = "bad-dns.invalid" ]; then
	exit 2
fi
printf '127.0.0.1 %s\\n' "$2"
`;
	const lftpPath = path.join(binDir, "lftp");
	const getentPath = path.join(binDir, "getent");
	await writeFile(lftpPath, fakeLftp, "utf8");
	await writeFile(getentPath, fakeGetent, "utf8");
	await chmod(lftpPath, 0o755);
	await chmod(getentPath, 0o755);
}

async function makeSampleDist(distDir, portalId = "wahlen") {
	await mkdir(path.join(distDir, "_astro"), { recursive: true });
	await writeFile(path.join(distDir, "_astro/app.abc123.css"), "body{margin:0}\n", "utf8");
	await writeFile(path.join(distDir, "index.html"), "<html><body>home</body></html>\n", "utf8");
	await writeFile(path.join(distDir, ".htaccess"), "Options -Indexes\n", "utf8");
	await writeFile(path.join(distDir, ".portal-id"), `${portalId}\n`, "utf8");
}

function runUpload(args, envOverrides = {}) {
	return spawnSync("bash", [uploadScript, ...args], {
		cwd: repoRoot,
		env: {
			...process.env,
			FTP_HOST: "ftp.erlenhagen.example",
			FTP_USER: "u-wahlen",
			FTP_PASSWORD: "super-secret-value",
			FORCE_FULL: "false",
			...envOverrides,
		},
		encoding: "utf8",
	});
}

test("scripts/deploy-upload.sh passes shellcheck cleanly", (t) => {
	const check = spawnSync("shellcheck", [uploadScript], { encoding: "utf8" });
	if (check.error?.code === "ENOENT") {
		t.skip("shellcheck not on PATH");
		return;
	}
	assert.equal(check.status, 0, `shellcheck failed:\n${check.stdout}\n${check.stderr}`);
});

test("missing secrets and invalid host names fail naming the exact secret without leaking values", () => {
	const cases = [
		[{ FTP_HOST: "" }, /WAHLEN_FTP_HOST/],
		[{ FTP_USER: "" }, /WAHLEN_FTP_USER/],
		[{ FTP_PASSWORD: "" }, /WAHLEN_FTP_PASSWORD/],
		[{ FTP_HOST: "ftp://ftp.example" }, /WAHLEN_FTP_HOST.*bare host name/i],
		[{ FTP_HOST: "ftp.example/path" }, /WAHLEN_FTP_HOST.*bare host name/i],
		[{ FTP_HOST: "bad host\nftp.erlenhagen.example" }, /WAHLEN_FTP_HOST.*bare host name/i],
		[{ FTP_HOST: "ftp.erlenhagen.example\nevil" }, /WAHLEN_FTP_HOST.*bare host name/i],
	];
	for (const [env, pattern] of cases) {
		const res = runUpload(["--check-secrets", "--secret-prefix", "WAHLEN_FTP"], env);
		assert.notEqual(res.status, 0);
		assert.match(res.stderr, pattern);
		assert.doesNotMatch(`${res.stdout}${res.stderr}`, /super-secret-value/);
	}
	const ok = runUpload(["--check-secrets", "--secret-prefix", "WAHLEN_FTP"]);
	assert.equal(ok.status, 0, ok.stderr);
});

test("upload enforces DNS, verified TLS, env-only password, folder guards, full/incremental/no-op modes", async () => {
	const work = await mkdtemp(path.join(tmpdir(), "deploy-upload-test-"));
	try {
		const binDir = path.join(work, "bin");
		const stateDir = path.join(work, "state");
		const distDir = path.join(work, "dist");
		await mkdir(stateDir, { recursive: true });
		await createFakeTools(binDir, stateDir);
		await makeSampleDist(distDir);
		const testPath = `${binDir}:${process.env.PATH ?? ""}`;

		// 1. Unresolvable host fails before invoking lftp.
		await writeFile(path.join(stateDir, "mode.json"), JSON.stringify({ cls: [] }), "utf8");
		const dnsFail = runUpload(
			["--dist", distDir, "--work-dir", path.join(work, "w-dns"), "--secret-prefix", "WAHLEN_FTP"],
			{ PATH: testPath, FTP_HOST: "bad-dns.invalid" },
		);
		assert.notEqual(dnsFail.status, 0);
		assert.match(dnsFail.stderr, /WAHLEN_FTP_HOST does not resolve/i);

		// 2. Non-empty foreign folder (no _astro/) is refused before any transfer.
		await writeFile(path.join(stateDir, "mode.json"), JSON.stringify({ cls: ["foreign.txt", "other/"] }), "utf8");
		const foreignFail = runUpload(
			["--dist", distDir, "--work-dir", path.join(work, "w-foreign"), "--secret-prefix", "WAHLEN_FTP"],
			{ PATH: testPath },
		);
		assert.notEqual(foreignFail.status, 0);
		assert.match(foreignFail.stderr, /refusing to mirror over it/i);

		// 3. Placeholder index.htm counts as empty -> full upload runs, TLS verified, password only in env.
		await rm(path.join(stateDir, "lftp-calls.jsonl"), { force: true });
		await writeFile(
			path.join(stateDir, "mode.json"),
			JSON.stringify({
				cls: ["index.htm"],
				cls_all: ["index.htm"],
				remote_manifest_body: null,
				extra_lftp_output: ["Removing old file `index.htm'"],
			}),
			"utf8",
		);
		const ghOutFull = path.join(work, "gh-full.out");
		const workFull = path.join(work, "w-full");
		const fullRes = runUpload(
			["--dist", distDir, "--work-dir", workFull, "--github-output", ghOutFull, "--secret-prefix", "WAHLEN_FTP"],
			{ PATH: testPath },
		);
		assert.equal(fullRes.status, 0, `Full upload failed:\n${fullRes.stdout}\n${fullRes.stderr}`);
		const ghFullText = await readFile(ghOutFull, "utf8");
		assert.match(ghFullText, /^started=true$/m);
		assert.match(ghFullText, /^mode=full$/m);
		assert.match(ghFullText, /^deleted=1$/m);

		const calls = (await readFile(path.join(stateDir, "lftp-calls.jsonl"), "utf8"))
			.trim()
			.split("\n")
			.map((l) => JSON.parse(l));
		assert.ok(calls.length >= 3);
		for (const call of calls) {
			assert.equal(call.env_password_set, true, "LFTP_PASSWORD must be passed via environment");
			assert.equal(
				call.argv.join("\0").includes("super-secret-value"),
				false,
				"Password must never appear anywhere in lftp argv (not even as -u user,password)",
			);
			assert.equal(call.argv.includes("--env-password"), true, "lftp must use --env-password");
			const eArg = call.argv[call.argv.indexOf("-e") + 1] ?? "";
			assert.match(eArg, /set ftp:ssl-force true/);
			assert.match(eArg, /set ftp:ssl-protect-data true/);
			assert.match(eArg, /set ssl:verify-certificate true/);
			assert.match(eArg, /set cmd:fail-exit true/);
		}

		// 4. Matching remote manifest + matching portal-id -> incremental no-op (no transfer, started not written).
		const localManifest = await readFile(path.join(workFull, "deploy-manifest.json"), "utf8");
		await writeFile(
			path.join(stateDir, "mode.json"),
			JSON.stringify({
				cls: ["_astro/", "index.html"],
				remote_portal_id: "wahlen\n",
				remote_manifest_body: localManifest,
			}),
			"utf8",
		);
		const ghOutNoop = path.join(work, "gh-noop.out");
		const noopRes = runUpload(
			[
				"--dist",
				distDir,
				"--work-dir",
				path.join(work, "w-noop"),
				"--github-output",
				ghOutNoop,
				"--portal-id",
				"wahlen",
			],
			{ PATH: testPath },
		);
		assert.equal(noopRes.status, 0, noopRes.stderr);
		const ghNoopText = await readFile(ghOutNoop, "utf8");
		assert.match(ghNoopText, /^no_op=true$/m);
		assert.doesNotMatch(ghNoopText, /^started=true$/m);

		// 4b. L4: --full and FORCE_FULL=true both force a full upload even when remote matches dist/.
		for (const [label, extraArgs, extraEnv] of [
			["--full flag", ["--full"], {}],
			["FORCE_FULL=true env", [], { FORCE_FULL: "true" }],
		]) {
			const slug = label.replace(/\W+/g, "_");
			const ghFullForced = path.join(work, `gh-forced-${slug}.out`);
			const forcedRes = runUpload(
				[
					"--dist",
					distDir,
					"--work-dir",
					path.join(work, `w-forced-${slug}`),
					"--github-output",
					ghFullForced,
					"--portal-id",
					"wahlen",
					...extraArgs,
				],
				{ PATH: testPath, ...extraEnv },
			);
			assert.equal(forcedRes.status, 0, `${label} failed:\n${forcedRes.stdout}\n${forcedRes.stderr}`);
			const ghForcedText = await readFile(ghFullForced, "utf8");
			assert.match(ghForcedText, /^mode=full$/m, `${label} must force full mode`);
			assert.match(ghForcedText, /^started=true$/m, `${label} must execute upload`);
		}

		// 5. Changed page + retired page -> incremental transfer removes manifest, uploads page, deletes retired, writes manifest last.
		const prevManifest = JSON.parse(localManifest);
		prevManifest.files["index.html"] = "0".repeat(64);
		prevManifest.files["retired/index.html"] = "1".repeat(64);
		await writeFile(
			path.join(stateDir, "mode.json"),
			JSON.stringify({
				cls: ["_astro/", "index.html"],
				remote_portal_id: "wahlen\n",
				remote_manifest_body: JSON.stringify(prevManifest),
			}),
			"utf8",
		);
		const ghOutInc = path.join(work, "gh-inc.out");
		const incRes = runUpload(
			["--dist", distDir, "--work-dir", path.join(work, "w-inc"), "--github-output", ghOutInc, "--portal-id", "wahlen"],
			{ PATH: testPath },
		);
		assert.equal(incRes.status, 0, incRes.stderr);
		const executedInc = await readFile(path.join(stateDir, "executed.lftp"), "utf8");
		assert.match(executedInc, /rm '\.\/\.deploy-manifest\.json'/);
		assert.match(executedInc, /rm '\.\/retired\/index\.html'/);
		assert.match(executedInc.trim().split("\n").at(-1) ?? "", /^put .+ -o '\.\/\.deploy-manifest\.json'$/);

		// 6. Unreadable remote manifest still listed by cls -1a -> full upload with strict `rm`.
		await writeFile(
			path.join(stateDir, "mode.json"),
			JSON.stringify({
				cls: ["_astro/", "index.html"],
				cls_all: [".deploy-manifest.json", "_astro/", "index.html"],
				remote_portal_id: "wahlen\n",
				remote_manifest_body: null,
			}),
			"utf8",
		);
		const strictRes = runUpload(
			["--dist", distDir, "--work-dir", path.join(work, "w-strict"), "--portal-id", "wahlen"],
			{ PATH: testPath },
		);
		assert.equal(strictRes.status, 0, strictRes.stderr);
		const executedStrict = await readFile(path.join(stateDir, "executed.lftp"), "utf8");
		assert.match(executedStrict, /^rm '\.\/\.deploy-manifest\.json'$/m);

		// 7. M2: Target folder holding the budget portal (_astro/, daten/, bereich/, no wahlen .portal-id) is refused!
		for (const [desc, remotePortalId] of [
			["budget folder without .portal-id", null],
			["folder with another portal-id", "haushalt\n"],
		]) {
			await writeFile(
				path.join(stateDir, "mode.json"),
				JSON.stringify({
					cls: ["_astro/", "daten/", "bereich/", "index.html"],
					remote_portal_id: remotePortalId,
					remote_manifest_body: JSON.stringify({
						version: 1,
						files: { "bereich/index.html": "2".repeat(64), "llms.txt": "3".repeat(64) },
					}),
				}),
				"utf8",
			);
			const wrongPortal = runUpload(
				["--dist", distDir, "--work-dir", path.join(work, "w-m2"), "--portal-id", "wahlen"],
				{ PATH: testPath },
			);
			assert.notEqual(wrongPortal.status, 0, `M2 (${desc}): must refuse another portal's folder`);
			assert.match(wrongPortal.stderr, /portal/i);
		}

		// 8. L2: Reusing --work-dir without --local-manifest rebuilds the manifest after dist/ changes.
		const reusedWork = path.join(work, "w-reused");
		await writeFile(
			path.join(stateDir, "mode.json"),
			JSON.stringify({
				cls: ["_astro/", "index.html"],
				remote_portal_id: "wahlen\n",
				remote_manifest_body: localManifest,
			}),
			"utf8",
		);
		const firstRun = runUpload(["--dist", distDir, "--work-dir", reusedWork, "--portal-id", "wahlen"], {
			PATH: testPath,
		});
		assert.equal(firstRun.status, 0, firstRun.stderr);
		await writeFile(path.join(distDir, "index.html"), "<html><body>updated home</body></html>\n", "utf8");
		const ghReused = path.join(work, "gh-reused.out");
		const secondRun = runUpload(
			["--dist", distDir, "--work-dir", reusedWork, "--github-output", ghReused, "--portal-id", "wahlen"],
			{ PATH: testPath },
		);
		assert.equal(secondRun.status, 0, secondRun.stderr);
		const ghReusedText = await readFile(ghReused, "utf8");
		assert.match(ghReusedText, /^started=true$/m, "Reused work-dir must regenerate local manifest and upload change");
		assert.match(ghReusedText, /^no_op=false$/m);

		// M3: Verify password NEVER appeared in ANY argv across EVERY lftp call in the entire test run.
		const allCalls = (await readFile(path.join(stateDir, "lftp-calls.jsonl"), "utf8"))
			.trim()
			.split("\n")
			.map((l) => JSON.parse(l));
		for (const call of allCalls) {
			assert.equal(
				call.argv.join("\0").includes("super-secret-value"),
				false,
				"Password must never appear in any lftp argv across all modes",
			);
		}
	} finally {
		await rm(work, { recursive: true, force: true });
	}
});

test("M1: a first upload that breaks off resumes without manual cleanup, wherever it broke and whatever a listing shows", async () => {
	for (const broken of ["abort_after_astro", "abort_before_plan"]) {
		for (const list_dotfiles of [false, true]) {
			const label = `${broken}, dotfiles ${list_dotfiles ? "listed" : "hidden"}`;
			const work = await mkdtemp(path.join(tmpdir(), "deploy-m1-test-"));
			try {
				const binDir = path.join(work, "bin");
				const remoteDir = path.join(work, "remote");
				const stateFile = path.join(work, "state.json");
				const distDir = path.join(work, "dist");
				await mkdir(remoteDir, { recursive: true });
				await makeSampleDist(distDir, "wahlen");
				await createStatefulFakeLftp(binDir, remoteDir, stateFile);
				const upload = (id, ghOut) =>
					runUpload(
						["--dist", distDir, "--work-dir", path.join(work, id), "--github-output", ghOut, "--portal-id", "wahlen"],
						{ PATH: `${binDir}:${process.env.PATH ?? ""}` },
					);

				// Fresh webspace with only All-Inkl placeholder index.htm.
				await writeFile(path.join(remoteDir, "index.htm"), "placeholder\n", "utf8");
				await writeFile(stateFile, JSON.stringify({ [broken]: true, list_dotfiles }), "utf8");
				const gh1 = path.join(work, "gh1.out");
				assert.notEqual(upload("w1", gh1).status, 0, `${label}: the first run must fail`);
				assert.match(await readFile(gh1, "utf8"), /^started=true$/m);

				// Second run without manual cleanup must finish cleanly.
				await writeFile(stateFile, JSON.stringify({ list_dotfiles }), "utf8");
				const run2 = upload("w2", path.join(work, "gh2.out"));
				assert.equal(run2.status, 0, `${label}: second run failed:\n${run2.stdout}\n${run2.stderr}`);
				assert.equal((await readFile(path.join(remoteDir, ".portal-id"), "utf8")).trim(), "wahlen");
				assert.match(await readFile(path.join(remoteDir, "index.html"), "utf8"), /home/);
				await assert.rejects(() => readFile(path.join(remoteDir, "index.htm"), "utf8"));
			} finally {
				await rm(work, { recursive: true, force: true });
			}
		}
	}
});

test("a foreign folder stays refused with --full, also when it holds nothing but another portal's .portal-id", async () => {
	const work = await mkdtemp(path.join(tmpdir(), "deploy-foreign-test-"));
	try {
		const stateFile = path.join(work, "state.json");
		const distDir = path.join(work, "dist");
		await makeSampleDist(distDir, "wahlen");
		await writeFile(stateFile, JSON.stringify({ list_dotfiles: true }), "utf8");

		// Foreign folders without .portal-id must still be refused even when --full is requested.
		for (const [label, setup] of [
			[
				"another portal's first upload that broke off",
				async (dir) => {
					await writeFile(path.join(dir, ".portal-id"), "haushalt\n", "utf8");
				},
			],
			[
				"non-Astro foreign folder",
				async (dir) => {
					await writeFile(path.join(dir, "foreign.txt"), "keep\n", "utf8");
				},
			],
			[
				"other Astro portal without .portal-id",
				async (dir) => {
					await mkdir(path.join(dir, "_astro"), { recursive: true });
					await writeFile(path.join(dir, "_astro/other.css"), "x\n", "utf8");
					await writeFile(path.join(dir, "index.html"), "other\n", "utf8");
				},
			],
		]) {
			const foreignDir = path.join(work, `foreign-${label.replace(/\W+/g, "_")}`);
			const foreignBin = path.join(work, `bin-${label.replace(/\W+/g, "_")}`);
			await mkdir(foreignDir, { recursive: true });
			await setup(foreignDir);
			await createStatefulFakeLftp(foreignBin, foreignDir, stateFile);
			const refused = runUpload(
				["--dist", distDir, "--work-dir", path.join(work, "wf"), "--portal-id", "wahlen", "--full"],
				{ PATH: `${foreignBin}:${process.env.PATH ?? ""}` },
			);
			assert.notEqual(refused.status, 0, `${label} must still be refused with --full`);
		}
	} finally {
		await rm(work, { recursive: true, force: true });
	}
});

test("L2: failed download of existing ./.portal-id is reported as a download failure, not another portal's folder", async () => {
	const work = await mkdtemp(path.join(tmpdir(), "deploy-l2-test-"));
	try {
		const binDir = path.join(work, "bin");
		const remoteDir = path.join(work, "remote");
		const stateFile = path.join(work, "state.json");
		const distDir = path.join(work, "dist");
		await mkdir(path.join(remoteDir, "_astro"), { recursive: true });
		await writeFile(path.join(remoteDir, "index.html"), "existing\n", "utf8");
		await writeFile(path.join(remoteDir, ".portal-id"), "wahlen\n", "utf8");
		await makeSampleDist(distDir, "wahlen");
		await createStatefulFakeLftp(binDir, remoteDir, stateFile);
		await writeFile(stateFile, JSON.stringify({ fail_portal_id_get: true }), "utf8");

		const res = runUpload(["--dist", distDir, "--work-dir", path.join(work, "w-l2"), "--portal-id", "wahlen"], {
			PATH: `${binDir}:${process.env.PATH ?? ""}`,
		});
		assert.notEqual(res.status, 0, "Failed .portal-id download must abort upload");
		assert.match(res.stderr, /failed to download.*\.portal-id/i);
		assert.doesNotMatch(res.stderr, /another portal's webspace/i);
	} finally {
		await rm(work, { recursive: true, force: true });
	}
});
