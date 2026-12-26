// End-to-end tests for Requirement 1 (two uploads, one folder):
// - --foreign <regex> in deploy-sync.mjs and scripts/deploy-upload.sh
// - Every mode (first, resumed after break, incremental no-op, incremental diff, full, 0-event full)
//   against web/wahlen/tests/helpers/fake-lftp.mjs comparing the whole remote folder before & after
// - Target-folder guard accepting feeds-only folders while refusing any unknown file
// - Real lftp with file:// folders where lftp is installed.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "../../..");
const uploadScript = path.join(repoRoot, "scripts/deploy-upload.sh");
const plannerScript = path.join(repoRoot, "web/haushalt/scripts/deploy-sync.mjs");
const fakeLftpMod = await import(pathToFileURL(path.join(repoRoot, "web/wahlen/tests/helpers/fake-lftp.mjs")).href);
const plannerMod = await import(pathToFileURL(plannerScript).href);

const { createStatefulFakeLftp } = fakeLftpMod;
const { buildManifest, renderLftpScript, selectDeployPlan } = plannerMod;

const FEED_PATTERNS = [
	"^abo/[a-z0-9][a-z0-9-]*\\.(ics|xml)$",
	"^api/v1/(dates|feeds|sources)\\.json$",
	"^termin/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\\.ics$",
];
const FOREIGN_CLI_ARGS = FEED_PATTERNS.flatMap((rx) => ["--foreign", rx]);

const UUID_KEEP = "10000000-0000-4000-8000-000000000001";
const UUID_OLD = "10000000-0000-4000-8000-000000000002";
const UUID_NEW = "10000000-0000-4000-8000-000000000003";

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
		if (entry.isDirectory()) {
			Object.assign(out, await snapshotTree(root, full, rel));
		} else if (entry.isFile()) {
			out[rel] = await readFile(full, "utf8");
		}
	}
	return out;
}

function runUpload(args, binDir, envOverrides = {}) {
	return spawnSync("bash", [uploadScript, ...args], {
		cwd: repoRoot,
		env: {
			...process.env,
			PATH: `${binDir}:${process.env.PATH ?? ""}`,
			FTP_HOST: "ftp.seedorf.invalid",
			FTP_USER: "u-termine",
			FTP_PASSWORD: "secret-password",
			FORCE_FULL: "false",
			...envOverrides,
		},
		encoding: "utf8",
	});
}

function makePageDistFiles({ version = "v1", includeOld = false, includeNew = false, includeTermin = true } = {}) {
	const files = {
		".htaccess": `Options -Indexes\n# ${version}\n`,
		".portal-id": "termine\n",
		[`_astro/app.${version}.css`]: `body{content:"${version}"}\n`,
		[`_data/dates.${version}.json`]: `{"v":"${version}"}\n`,
		"index.html": `<html><body>home ${version}</body></html>\n`,
		"404.html": `<html><body>404 ${version}</body></html>\n`,
		"robots.txt": "User-agent: *\nAllow: /\n",
		"sitemap.xml": `<?xml version="1.0"?><urlset><!-- ${version} --></urlset>\n`,
	};
	if (includeTermin) {
		files[`termin/${UUID_KEEP}/index.html`] = `<html><body>event keep ${version}</body></html>\n`;
	}
	if (includeOld) {
		files[`termin/${UUID_OLD}/index.html`] = `<html><body>event old ${version}</body></html>\n`;
		files["retired/index.html"] = `<html><body>retired ${version}</body></html>\n`;
	}
	if (includeNew) {
		files[`termin/${UUID_NEW}/index.html`] = `<html><body>event new ${version}</body></html>\n`;
	}
	return files;
}

function assertNoForeignInManifest(manifestJson) {
	const compiled = FEED_PATTERNS.map((rx) => new RegExp(rx));
	for (const rel of Object.keys(manifestJson.files)) {
		assert.equal(
			compiled.some((rx) => rx.test(rel)),
			false,
			`Manifest must never contain foreign path: ${rel}`,
		);
	}
}

test("deploy-sync.mjs refuses foreign files in dist/, ignores foreign paths in stale remote manifests, and stays byte-identical without --foreign", async () => {
	const work = await mkdtemp(path.join(tmpdir(), "termine-sync-unit-"));
	try {
		const distDir = path.join(work, "dist");
		await writeTree(distDir, makePageDistFiles({ version: "v1" }));
		const localManifest = await buildManifest(distDir, { foreignPatterns: FEED_PATTERNS });
		assertNoForeignInManifest(localManifest);

		// Finding 6: without --foreign, rendered scripts match the exact checked-in base output byte-for-byte.
		const plainFullPlan = selectDeployPlan(localManifest, null);
		const plainFullScript = renderLftpScript(plainFullPlan, {
			distDir: "/dist",
			stageDir: "/stage",
			manifestPath: "/tmp/manifest.json",
		});
		const EXPECTED_BASE_FULL_SCRIPT = [
			"# Full upload (reason: missing)",
			"# Remove remote file list before pages go up so an aborted run never lies",
			"set cmd:fail-exit false",
			"rm -f './.deploy-manifest.json'",
			"set cmd:fail-exit true",
			"# 2. Hashed assets under _astro/ without deleting (unconditional transfer)",
			"mirror --reverse --transfer-all --parallel=8 --verbose '/dist/_astro/' ./_astro/",
			"# 3. Pages and root files including daten/index.html, excluding .htaccess (unconditional transfer, no --delete)",
			"mirror --reverse --transfer-all --parallel=8 --verbose --exclude '^daten/[^/]+/' --exclude '^_astro/' --exclude '^\\.htaccess$' '/dist/' ./",
			"# 4. .htaccess after pages (switches /daten/.../aktuell/ rewrites only once release folders and pages are live)",
			"put '/dist/.htaccess' -o './.htaccess'",
			"echo deploy-sync:deletions",
			"# 5. Deletions last (removes retired pages and obsolete _astro/ assets; keeps daten/*/)",
			"mirror --reverse --delete --ignore-time --ignore-size --parallel=8 --verbose --exclude '^daten/[^/]+/' '/dist/' ./",
			"# Write the new file list last, after all deletions succeeded",
			"put '/tmp/manifest.json' -o './.deploy-manifest.json'",
			"",
		].join("\n");
		assert.equal(plainFullScript, EXPECTED_BASE_FULL_SCRIPT);

		const plainIncRemote = {
			version: 1,
			files: { ...localManifest.files, "index.html": "0".repeat(64), "old/index.html": "1".repeat(64) },
		};
		const plainIncScript = renderLftpScript(selectDeployPlan(localManifest, plainIncRemote), {
			distDir: "/dist",
			stageDir: "/stage",
			manifestPath: "/tmp/manifest.json",
		});
		const EXPECTED_BASE_INC_SCRIPT = [
			"# Incremental upload (1 sent, 8 kept, 1 deleted)",
			"# Remove remote file list before pages go up so an aborted run never lies",
			"rm './.deploy-manifest.json'",
			"# 3. New or changed pages and root files including daten/index.html, excluding .htaccess (unconditional transfer, no --delete)",
			"mirror --reverse --transfer-all --parallel=8 --verbose '/stage/pages/' ./",
			"# 5. Deletions last (retired pages and obsolete _astro/ assets; keeps daten/*/)",
			"rm './old/index.html'",
			"set cmd:fail-exit false",
			"rmdir -f './old'",
			"set cmd:fail-exit true",
			"# Write the new file list last, after all deletions succeeded",
			"put '/tmp/manifest.json' -o './.deploy-manifest.json'",
			"",
		].join("\n");
		assert.equal(plainIncScript, EXPECTED_BASE_INC_SCRIPT);

		// Corrupt remote manifest mentioning foreign paths must never schedule them for deletion or rmdir.
		const corruptRemote = {
			version: 1,
			files: {
				...localManifest.files,
				"abo/alles.ics": "a".repeat(64),
				"api/v1/dates.json": "b".repeat(64),
				[`termin/${UUID_KEEP}.ics`]: "c".repeat(64),
				"retired/index.html": "d".repeat(64),
			},
		};
		const incPlan = selectDeployPlan(localManifest, corruptRemote, { foreignPatterns: FEED_PATTERNS });
		assert.deepEqual(incPlan.deletions, ["retired/index.html"]);
		assert.deepEqual(incPlan.emptyDirs, ["retired"]);

		// A dist/ holding any foreign path is rejected by both buildManifest and selectDeployPlan.
		for (const badPath of ["abo/alles.ics", "api/v1/dates.json", `termin/${UUID_KEEP}.ics`]) {
			const badDist = path.join(work, `bad-${badPath.replace(/\W+/g, "_")}`);
			await writeTree(badDist, { ...makePageDistFiles({ version: "v1" }), [badPath]: "bad\n" });
			await assert.rejects(() => buildManifest(badDist, { foreignPatterns: FEED_PATTERNS }), /foreign/i);
			const rawManifest = await buildManifest(badDist);
			assert.throws(() => selectDeployPlan(rawManifest, null, { foreignPatterns: FEED_PATTERNS }), /foreign/i);
		}
	} finally {
		await rm(work, { recursive: true, force: true });
	}
});

test("every upload mode (first, interrupted+resumed, incremental no-op, incremental diff, full, 0-event full) preserves every feed byte-for-byte", async () => {
	const work = await mkdtemp(path.join(tmpdir(), "termine-upload-modes-"));
	try {
		const binDir = path.join(work, "bin");
		const remoteDir = path.join(work, "remote");
		const stateFile = path.join(work, "state.json");
		await mkdir(remoteDir, { recursive: true });
		await createStatefulFakeLftp(binDir, remoteDir, stateFile);

		const upload = (distDir, id, extra = []) =>
			runUpload(
				[
					"--dist",
					distDir,
					"--work-dir",
					path.join(work, `w-${id}`),
					"--github-output",
					path.join(work, `gh-${id}.out`),
					"--secret-prefix",
					"KALENDER_FTP",
					"--portal-id",
					"termine",
					...FOREIGN_CLI_ARGS,
					...extra,
				],
				binDir,
			);

		// 1. First upload over feeds + All-Inkl placeholder index.htm (interrupted before plan and after _astro, then resumed).
		const distV1 = path.join(work, "dist-v1");
		const v1Files = makePageDistFiles({ version: "v1", includeOld: true });
		await writeTree(distV1, v1Files);
		await writeTree(remoteDir, { ...FEED_FILES, "index.htm": "placeholder\n" });

		await writeFile(stateFile, JSON.stringify({ abort_before_plan: true, list_dotfiles: false }), "utf8");
		assert.notEqual(upload(distV1, "first-broken-early").status, 0, "simulated break right after .portal-id must fail");

		await writeFile(stateFile, JSON.stringify({ abort_after_astro: true, list_dotfiles: true }), "utf8");
		assert.notEqual(upload(distV1, "first-broken-astro").status, 0, "simulated break after _astro must fail");

		await writeFile(stateFile, JSON.stringify({ list_dotfiles: true }), "utf8");
		const firstResumed = upload(distV1, "first-resumed");
		assert.equal(
			firstResumed.status,
			0,
			`resumed first upload failed:\n${firstResumed.stdout}\n${firstResumed.stderr}`,
		);

		const snapV1 = await snapshotTree(remoteDir);
		const manifestV1 = JSON.parse(snapV1[".deploy-manifest.json"]);
		assertNoForeignInManifest(manifestV1);
		delete snapV1[".deploy-manifest.json"];
		assert.deepEqual(snapV1, { ...FEED_FILES, ...v1Files });

		// 2. Incremental no-op: identical distV1 transfers nothing and leaves remote tree untouched.
		const noopRes = upload(distV1, "noop");
		assert.equal(noopRes.status, 0, noopRes.stderr);
		const ghNoop = await readFile(path.join(work, "gh-noop.out"), "utf8");
		assert.match(ghNoop, /^no_op=true$/m);
		assert.doesNotMatch(ghNoop, /^started=true$/m);

		// 3. Incremental diff: updates page, adds UUID_NEW, retires UUID_OLD & retired/ & old _astro/ asset.
		const distV2 = path.join(work, "dist-v2");
		const v2Files = makePageDistFiles({ version: "v2", includeOld: false, includeNew: true });
		await writeTree(distV2, v2Files);
		const incRes = upload(distV2, "inc");
		assert.equal(incRes.status, 0, `incremental upload failed:\n${incRes.stdout}\n${incRes.stderr}`);
		assert.match(await readFile(path.join(work, "gh-inc.out"), "utf8"), /^mode=incremental$/m);

		const snapV2 = await snapshotTree(remoteDir);
		const manifestV2 = JSON.parse(snapV2[".deploy-manifest.json"]);
		assertNoForeignInManifest(manifestV2);
		delete snapV2[".deploy-manifest.json"];
		assert.deepEqual(snapV2, { ...FEED_FILES, ...v2Files });

		// 4. Full upload (--full) with stray old page files alongside feeds & termin/<uuid>.ics.
		await writeTree(remoteDir, {
			"stale-page/index.html": "old stale page\n",
			[`termin/${UUID_OLD}/index.html`]: "old stale event page\n",
			"_astro/stale.old.css": "stale{}\n",
		});
		const distV3 = path.join(work, "dist-v3");
		const v3Files = makePageDistFiles({ version: "v3", includeOld: false, includeNew: true });
		await writeTree(distV3, v3Files);
		const fullRes = upload(distV3, "full", ["--full"]);
		assert.equal(fullRes.status, 0, `full upload failed:\n${fullRes.stdout}\n${fullRes.stderr}`);
		assert.match(await readFile(path.join(work, "gh-full.out"), "utf8"), /^mode=full$/m);

		const snapV3 = await snapshotTree(remoteDir);
		const manifestV3 = JSON.parse(snapV3[".deploy-manifest.json"]);
		assertNoForeignInManifest(manifestV3);
		delete snapV3[".deploy-manifest.json"];
		assert.deepEqual(snapV3, { ...FEED_FILES, ...v3Files });

		// 5. Full upload when dist/ has zero upcoming event pages (no termin/ directory in dist/):
		//    must delete every old termin/<uuid>/index.html while keeping every feed byte-for-byte (Finding 5).
		const distEmpty = path.join(work, "dist-empty-termin");
		const emptyFiles = makePageDistFiles({ version: "v4", includeTermin: false });
		await writeTree(distEmpty, emptyFiles);
		const emptyFull = upload(distEmpty, "empty-full", ["--full"]);
		assert.equal(emptyFull.status, 0, `0-event full upload failed:\n${emptyFull.stdout}\n${emptyFull.stderr}`);
		const snapV4 = await snapshotTree(remoteDir);
		const manifestV4 = JSON.parse(snapV4[".deploy-manifest.json"]);
		assertNoForeignInManifest(manifestV4);
		delete snapV4[".deploy-manifest.json"];
		assert.deepEqual(snapV4, { ...FEED_FILES, ...emptyFiles });
	} finally {
		await rm(work, { recursive: true, force: true });
	}
});

test("Finding 1: first start over feeds-only folder succeeds when lftp cls -1 prefixes subdir entries (./dir/file or dir/file)", async () => {
	for (const clsSubdirPrefix of ["dot", "rel", ""]) {
		const work = await mkdtemp(path.join(tmpdir(), `termine-cls-prefix-${clsSubdirPrefix || "bare"}-`));
		try {
			const binDir = path.join(work, "bin");
			const remoteDir = path.join(work, "remote");
			const distDir = path.join(work, "dist");
			const stateFile = path.join(work, "state.json");
			const pageFiles = makePageDistFiles({ version: "v1" });
			await writeTree(distDir, pageFiles);
			await writeTree(remoteDir, FEED_FILES);
			await writeFile(stateFile, JSON.stringify({ list_dotfiles: false, cls_subdir_prefix: clsSubdirPrefix }), "utf8");
			await createStatefulFakeLftp(binDir, remoteDir, stateFile);

			const res = runUpload(
				[
					"--dist",
					distDir,
					"--work-dir",
					path.join(work, "w"),
					"--secret-prefix",
					"KALENDER_FTP",
					"--portal-id",
					"termine",
					...FOREIGN_CLI_ARGS,
				],
				binDir,
			);
			assert.equal(
				res.status,
				0,
				`cls_subdir_prefix=${JSON.stringify(clsSubdirPrefix)} must allow first start over feeds:\n${res.stdout}\n${res.stderr}`,
			);
			const snap = await snapshotTree(remoteDir);
			delete snap[".deploy-manifest.json"];
			assert.deepEqual(snap, { ...FEED_FILES, ...pageFiles });
		} finally {
			await rm(work, { recursive: true, force: true });
		}
	}
});

test("target-folder guard refuses any unknown file beside feeds (at root, under api/, under termin/, or wrong .portal-id)", async () => {
	const work = await mkdtemp(path.join(tmpdir(), "termine-guard-"));
	try {
		const distDir = path.join(work, "dist");
		await writeTree(distDir, makePageDistFiles({ version: "v1" }));
		const stateFile = path.join(work, "state.json");
		await writeFile(stateFile, JSON.stringify({ list_dotfiles: true }), "utf8");

		const badCases = [
			["unknown file at root", { ...FEED_FILES, "stranger.txt": "keep\n" }],
			["unknown folder at root", { ...FEED_FILES, "other/file.txt": "keep\n" }],
			["unknown file under abo/", { ...FEED_FILES, "abo/stranger.txt": "keep\n" }],
			["unknown file under api/", { ...FEED_FILES, "api/secret.txt": "keep\n" }],
			["unknown file under api/v1/", { ...FEED_FILES, "api/v1/other.json": "keep\n" }],
			["unknown file under termin/", { ...FEED_FILES, "termin/stranger.html": "keep\n" }],
			["event page under termin/ without _astro/", { ...FEED_FILES, [`termin/${UUID_KEEP}/index.html`]: "keep\n" }],
			["another portal's .portal-id", { ...FEED_FILES, ".portal-id": "haushalt\n" }],
		];

		for (const [label, files] of badCases) {
			const slug = label.replace(/\W+/g, "_");
			const remoteDir = path.join(work, `remote-${slug}`);
			const binDir = path.join(work, `bin-${slug}`);
			await writeTree(remoteDir, files);
			await createStatefulFakeLftp(binDir, remoteDir, stateFile);
			const before = await snapshotTree(remoteDir);

			const res = runUpload(
				[
					"--dist",
					distDir,
					"--work-dir",
					path.join(work, `w-${slug}`),
					"--portal-id",
					"termine",
					...FOREIGN_CLI_ARGS,
					"--full",
				],
				binDir,
			);
			assert.notEqual(res.status, 0, `${label}: must be refused`);
			const after = await snapshotTree(remoteDir);
			assert.deepEqual(after, before, `${label}: refused upload must not alter remote folder`);
		}
	} finally {
		await rm(work, { recursive: true, force: true });
	}
});

test("real lftp with file:// folders preserves foreign feeds during mirror --reverse --delete", async (t) => {
	const probe = spawnSync("lftp", ["--version"], { encoding: "utf8" });
	if (probe.error?.code === "ENOENT") {
		t.skip("lftp not installed on PATH");
		return;
	}
	const work = await mkdtemp(path.join(tmpdir(), "termine-real-lftp-"));
	try {
		const distDir = path.join(work, "dist");
		const remoteDir = path.join(work, "remote");
		const v2Files = makePageDistFiles({ version: "v2", includeNew: true });
		await writeTree(distDir, v2Files);
		await writeTree(remoteDir, {
			...FEED_FILES,
			...makePageDistFiles({ version: "v1", includeOld: true }),
		});

		const localManifest = await buildManifest(distDir, { foreignPatterns: FEED_PATTERNS });
		const plan = selectDeployPlan(localManifest, null, { foreignPatterns: FEED_PATTERNS });
		const excludeArgs = [
			"--exclude",
			"^daten/[^/]+/",
			...plan.foreignPatterns.flatMap((rx) => ["--exclude", rx]),
			...plan.missingForeignAncestorDirs.flatMap((d) => ["--exclude", `^${d.replaceAll(".", "\\.")}$`]),
		];
		const cmd = `mirror --reverse --delete --ignore-time --ignore-size ${excludeArgs.map((a) => `'${a}'`).join(" ")} '${distDir}/' 'file://${remoteDir}/'; bye`;
		const res = spawnSync("lftp", ["-e", cmd], { encoding: "utf8" });
		assert.equal(res.status, 0, `real lftp failed:\n${res.stdout}\n${res.stderr}`);

		const snap = await snapshotTree(remoteDir);
		assert.deepEqual(snap, { ...FEED_FILES, ...v2Files });
	} finally {
		await rm(work, { recursive: true, force: true });
	}
});
