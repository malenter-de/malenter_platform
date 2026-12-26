// Parity test (Finding 4) ensuring live-build.mjs, .github/workflows/termine.yml,
// and Python termine.upload.is_owned_feed_path agree on every candidate path, plus
// real-lftp verification (Finding 3) executing scripts/deploy-upload.sh and the
// rendered deploy-sync.mjs lftp script against local file:// folders.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmod, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import process from "node:process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import YAML from "yaml";
import { isForeignFeedPath } from "../scripts/live-build.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "../../..");
const termineWfPath = path.join(repoRoot, ".github/workflows/termine.yml");
const uploadScript = path.join(repoRoot, "scripts/deploy-upload.sh");
const ciSetupPath = path.join(repoRoot, "scripts/ci-setup.sh");

const FEED_PATTERNS = [
	"^abo/[a-z0-9][a-z0-9-]*\\.(ics|xml)$",
	"^api/v1/(dates|feeds|sources)\\.json$",
	"^termin/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\\.ics$",
];
const FOREIGN_CLI_ARGS = FEED_PATTERNS.flatMap((rx) => ["--foreign", rx]);
const UUID_KEEP = "10000000-0000-4000-8000-000000000001";
const UUID_OLD = "10000000-0000-4000-8000-000000000002";

const FEED_FILES = {
	"abo/alles.ics": "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n",
	"abo/alles.xml": '<?xml version="1.0"?><rss version="2.0"><channel><title>Alles</title></channel></rss>\n',
	"api/v1/dates.json": '{"written_at":"2026-05-15T10:00:00+02:00","licence":"CC-BY-4.0","dates":[]}\n',
	"api/v1/feeds.json": '{"written_at":"2026-05-15T10:00:00+02:00","feeds":[]}\n',
	"api/v1/sources.json": '{"written_at":"2026-05-15T10:00:00+02:00","sources":[]}\n',
	[`termin/${UUID_KEEP}.ics`]: "BEGIN:VCALENDAR\r\nUID:keep\r\nEND:VCALENDAR\r\n",
	[`termin/${UUID_OLD}.ics`]: "BEGIN:VCALENDAR\r\nUID:old\r\nEND:VCALENDAR\r\n",
};

async function writeTree(root, files) {
	for (const [rel, body] of Object.entries(files)) {
		const target = path.join(root, ...rel.split("/"));
		await mkdir(path.dirname(target), { recursive: true });
		await writeFile(target, body, "utf8");
	}
}

async function snapshotTree(root, current = root, prefix = "") {
	const out = {};
	const entries = await readdir(current, { withFileTypes: true });
	for (const entry of entries.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0))) {
		const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
		const full = path.join(current, entry.name);
		if (entry.isDirectory()) Object.assign(out, await snapshotTree(root, full, rel));
		else if (entry.isFile()) out[rel] = await readFile(full, "utf8");
	}
	return out;
}

const TEST_PATHS = [
	"abo/alles.ics",
	"abo/alles.xml",
	"abo/bad-malente.ics",
	"abo/stranger.txt",
	"abo/UPPER.ics",
	"abo/-leading.ics",
	"abo/sub/alles.ics",
	"api/v1/dates.json",
	"api/v1/feeds.json",
	"api/v1/sources.json",
	"api/v1/other.json",
	"api/v2/dates.json",
	"api/secret.txt",
	"termin/10000000-0000-4000-8000-000000000001.ics",
	"termin/10000000-0000-4000-8000-000000000001/index.html",
	"termin/not-a-uuid.ics",
	"termin/stranger.html",
	"index.html",
	".htaccess",
	"_data/dates.abcdef12.json",
];

function extractForeignFlags(runScript) {
	return [...runScript.matchAll(/--foreign\s+'([^']+)'/g)].map((m) => m[1]);
}

test("Finding 4: live-build.mjs and termine.yml --foreign patterns match Python termine.upload.is_owned_feed_path identically", async () => {
	const pyBin = path.join(repoRoot, ".venv/bin/python");
	const pyRes = spawnSync(
		pyBin,
		[
			"-c",
			"import json, sys; from termine.upload import is_owned_feed_path; print(json.dumps({p: is_owned_feed_path(p) for p in json.loads(sys.argv[1])}))",
			JSON.stringify(TEST_PATHS),
		],
		{ cwd: repoRoot, encoding: "utf8" },
	);
	assert.equal(pyRes.status, 0, `Python is_owned_feed_path probe failed:\n${pyRes.stderr}`);
	const expected = JSON.parse(pyRes.stdout);

	const wf = YAML.parse(await readFile(termineWfPath, "utf8"));
	const steps = wf.jobs.deploy.steps;
	const manifestStep = steps.find((s) => s.name === "Write dist/ manifest");
	const uploadStep = steps.find((s) => s.id === "upload");
	const manifestPatterns = extractForeignFlags(manifestStep.run);
	const uploadPatterns = extractForeignFlags(uploadStep.run);
	assert.deepEqual(manifestPatterns, uploadPatterns, "manifest and upload steps must pass identical --foreign lists");
	assert.equal(manifestPatterns.length, 3);
	const wfRegexes = manifestPatterns.map((rx) => new RegExp(rx));

	for (const candidate of TEST_PATHS) {
		const pyOwn = expected[candidate];
		assert.equal(
			isForeignFeedPath(candidate),
			pyOwn,
			`live-build.mjs disagrees with is_owned_feed_path on ${candidate}`,
		);
		assert.equal(
			wfRegexes.some((rx) => rx.test(candidate)),
			pyOwn,
			`termine.yml --foreign disagrees with is_owned_feed_path on ${candidate}`,
		);
	}
});

test("Finding 3: scripts/ci-setup.sh installs lftp and sets REQUIRE_LFTP=1 for CI runners", async () => {
	const ciSetup = await readFile(ciSetupPath, "utf8");
	assert.match(
		ciSetup,
		/REQUIRE_LFTP=1/,
		"ci-setup.sh must export REQUIRE_LFTP=1 so CI never silently skips real lftp",
	);
	assert.match(ciSetup, /\blftp\b/, "ci-setup.sh must install lftp");
});

test("Finding 3: real lftp executes deploy-upload.sh and the rendered deploy-sync.mjs script against file:// folders", async (t) => {
	const whichRes = spawnSync("bash", ["-c", "command -v lftp"], { encoding: "utf8" });
	const realLftp = whichRes.status === 0 ? whichRes.stdout.trim() : "";
	if (!realLftp) {
		if (process.env.REQUIRE_LFTP === "1") {
			assert.fail("REQUIRE_LFTP=1 is set, but lftp is not installed on PATH");
		}
		t.skip("lftp not installed on PATH (enforced on CI via REQUIRE_LFTP=1)");
		return;
	}

	const work = await mkdtemp(path.join(tmpdir(), "termine-real-lftp-"));
	try {
		const binDir = path.join(work, "bin");
		const remoteDir = path.join(work, "remote");
		await mkdir(binDir, { recursive: true });
		await mkdir(remoteDir, { recursive: true });

		// Thin adapter routing deploy-upload.sh's FTPS host invocation to the REAL lftp binary
		// opened on file://<remoteDir>, executing cls/get/put/source(renderedScript) unmodified.
		const lftpShim = `#!/usr/bin/env bash
set -euo pipefail
cmd=""
while [ "$#" -gt 0 ]; do
	if [ "$1" = "-e" ]; then
		cmd="$2"
		shift 2
	else
		shift
	fi
done
exec "${realLftp}" -e "open file://${remoteDir}; \${cmd}"
`;
		const getentShim = `#!/usr/bin/env bash
printf '127.0.0.1 %s\\n' "$2"
`;
		await writeFile(path.join(binDir, "lftp"), lftpShim, "utf8");
		await writeFile(path.join(binDir, "getent"), getentShim, "utf8");
		await chmod(path.join(binDir, "lftp"), 0o755);
		await chmod(path.join(binDir, "getent"), 0o755);

		const runReal = (distDir, id, extra = []) =>
			spawnSync(
				"bash",
				[
					uploadScript,
					"--dist",
					distDir,
					"--work-dir",
					path.join(work, `w-${id}`),
					"--portal-id",
					"termine",
					...FOREIGN_CLI_ARGS,
					...extra,
				],
				{
					cwd: repoRoot,
					env: {
						...process.env,
						PATH: `${binDir}:${process.env.PATH ?? ""}`,
						FTP_HOST: "ftp.seedorf.invalid",
						FTP_USER: "u-termine",
						FTP_PASSWORD: "secret-password",
						FORCE_FULL: "false",
					},
					encoding: "utf8",
				},
			);

		// 1. First start over feeds-only folder (exercises real lftp cls -1 on subdirs + full rendered script).
		const distV1 = path.join(work, "dist-v1");
		const v1Files = {
			".htaccess": "Options -Indexes\n# v1\n",
			".portal-id": "termine\n",
			"_astro/app.v1.css": "body{color:#111}\n",
			"index.html": "<html><body>v1</body></html>\n",
			[`termin/${UUID_KEEP}/index.html`]: "<html><body>keep v1</body></html>\n",
			[`termin/${UUID_OLD}/index.html`]: "<html><body>old v1</body></html>\n",
		};
		await writeTree(distV1, v1Files);
		await writeTree(remoteDir, FEED_FILES);

		const res1 = runReal(distV1, "first");
		assert.equal(res1.status, 0, `Real lftp first start failed:\n${res1.stdout}\n${res1.stderr}`);
		const snap1 = await snapshotTree(remoteDir);
		delete snap1[".deploy-manifest.json"];
		assert.deepEqual(snap1, { ...FEED_FILES, ...v1Files });

		// 2. Full upload with 0 upcoming events (no termin/ in dist/): old event pages deleted, feeds intact.
		const distEmpty = path.join(work, "dist-empty");
		const emptyFiles = {
			".htaccess": "Options -Indexes\n# v2\n",
			".portal-id": "termine\n",
			"_astro/app.v2.css": "body{color:#222}\n",
			"index.html": "<html><body>v2</body></html>\n",
		};
		await writeTree(distEmpty, emptyFiles);

		const res2 = runReal(distEmpty, "empty-full", ["--full"]);
		assert.equal(res2.status, 0, `Real lftp 0-event full upload failed:\n${res2.stdout}\n${res2.stderr}`);
		const snap2 = await snapshotTree(remoteDir);
		delete snap2[".deploy-manifest.json"];
		assert.deepEqual(snap2, { ...FEED_FILES, ...emptyFiles });
	} finally {
		await rm(work, { recursive: true, force: true });
	}
});
