// Parity test (Finding 4) ensuring live-build.mjs, .github/workflows/termine.yml,
// and Python termine.upload.is_owned_feed_path agree on every candidate path.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import YAML from "yaml";
import { isForeignFeedPath } from "../scripts/live-build.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "../../..");
const termineWfPath = path.join(repoRoot, ".github/workflows/termine.yml");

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
