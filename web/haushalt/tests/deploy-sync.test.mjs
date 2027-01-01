// Unit tests for content-based FTPS deploy planning, input validation, lftp
// script generation, and .github/workflows/haushalt.yml guards and summary.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmod, copyFile, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import {
	buildManifest,
	countLftpDeletions,
	DELETION_MARKER,
	formatDeploySummary,
	MANIFEST_FILENAME,
	MANIFEST_VERSION,
	parseManifest,
	quoteLftpArg,
	renderLftpScript,
	selectDeployPlan,
	stageUploads,
} from "web-shared/scripts/deploy-sync";
import YAML from "yaml";
import { validateDatasetInputs } from "../scripts/check-deploy-inputs.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(__dirname, "..");
const repoRoot = path.resolve(pkgRoot, "..", "..");
const deploySyncScript = path.join(repoRoot, "web", "_shared", "scripts", "deploy-sync.mjs");
const checkInputsScript = path.join(pkgRoot, "scripts", "check-deploy-inputs.mjs");

/** @param {string} ch */
const fakeHash = (ch) => ch.repeat(64);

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

describe("selectDeployPlan (pure content selection)", () => {
	const baseFiles = {
		".htaccess": fakeHash("0"),
		"_astro/Layout.aaa.css": fakeHash("1"),
		"daten/2026-12-20.1/api/v1/budget.json": fakeHash("2"),
		"daten/2026-12-20.1/manifest.json": fakeHash("3"),
		"daten/index.html": fakeHash("4"),
		"index.html": fakeHash("5"),
		"2026/plan/index.html": fakeHash("6"),
	};

	it("nothing changed: sends 0, keeps all, deletes 0, and emits a no-op script", () => {
		const local = { version: MANIFEST_VERSION, files: { ...baseFiles } };
		const remote = { version: MANIFEST_VERSION, files: { ...baseFiles } };
		const plan = selectDeployPlan(local, remote);

		assert.equal(plan.mode, "incremental");
		assert.equal(plan.reason, "manifest");
		assert.equal(plan.noOp, true);
		assert.deepEqual(plan.releaseUploads, []);
		assert.deepEqual(plan.assetUploads, []);
		assert.deepEqual(plan.pageUploads, []);
		assert.deepEqual(plan.deletions, []);
		assert.deepEqual(plan.emptyDirs, []);
		assert.equal(plan.counts.sent, 0);
		assert.equal(plan.counts.kept, Object.keys(baseFiles).length);
		assert.equal(plan.counts.deleted, 0);

		const lftp = renderLftpScript(plan, {
			distDir: "/dist",
			stageDir: "/stage",
			manifestPath: "/tmp/manifest.json",
		});
		const commands = lftp
			.split("\n")
			.map((l) => l.trim())
			.filter((l) => l && !l.startsWith("#"));
		assert.deepEqual(commands, []);
	});

	it("one page changed: uploads only that page and keeps everything else", () => {
		const local = {
			version: MANIFEST_VERSION,
			files: { ...baseFiles, "2026/plan/index.html": fakeHash("a") },
		};
		const remote = { version: MANIFEST_VERSION, files: { ...baseFiles } };
		const plan = selectDeployPlan(local, remote);

		assert.equal(plan.mode, "incremental");
		assert.equal(plan.noOp, false);
		assert.deepEqual(plan.releaseUploads, []);
		assert.deepEqual(plan.assetUploads, []);
		assert.deepEqual(plan.pageUploads, ["2026/plan/index.html"]);
		assert.deepEqual(plan.deletions, []);
		assert.equal(plan.counts.sent, 1);
		assert.equal(plan.counts.kept, Object.keys(baseFiles).length - 1);
		assert.equal(plan.counts.deleted, 0);

		const summary = formatDeploySummary(plan);
		assert.match(summary, /1 sent/);
		assert.match(summary, /6 kept/);
		assert.match(summary, /0 deleted/);
	});

	it("same size but other content: detected via SHA-256 from real dist/ files", async () => {
		const tmp = await mkdtemp(path.join(os.tmpdir(), "deploy-sync-samesize-"));
		try {
			const prevDist = path.join(tmp, "prev");
			const nextDist = path.join(tmp, "next");
			await writeTree(prevDist, {
				".htaccess": "ErrorDocument 404 /404.html\n",
				"_astro/app.abc.css": "body{color:#111}\n",
				"2026/plan/index.html": "<p>Summe: 100 EUR</p>\n",
				"index.html": "<h1>Haushalt</h1>\n",
			});
			await writeTree(nextDist, {
				".htaccess": "ErrorDocument 404 /404.html\n",
				"_astro/app.abc.css": "body{color:#111}\n",
				// Exact same byte length as prevDist ("200" vs "100"), different content:
				"2026/plan/index.html": "<p>Summe: 200 EUR</p>\n",
				"index.html": "<h1>Haushalt</h1>\n",
			});
			const prevBuf = await readFile(path.join(prevDist, "2026/plan/index.html"));
			const nextBuf = await readFile(path.join(nextDist, "2026/plan/index.html"));
			assert.equal(prevBuf.length, nextBuf.length, "fixture files must have identical byte size");

			const remoteManifest = await buildManifest(prevDist);
			const localManifest = await buildManifest(nextDist);
			assert.notEqual(localManifest.files["2026/plan/index.html"], remoteManifest.files["2026/plan/index.html"]);

			const plan = selectDeployPlan(localManifest, remoteManifest);
			assert.equal(plan.mode, "incremental");
			assert.deepEqual(plan.pageUploads, ["2026/plan/index.html"]);
			assert.equal(plan.counts.sent, 1);
			assert.equal(plan.counts.kept, 3);
			assert.equal(plan.counts.deleted, 0);

			// F2: incremental lftp upload steps must transfer unconditionally (--transfer-all)
			// so lftp never skips a hash-selected equal-size file when remote mtime is newer or skewed.
			const lftp = renderLftpScript(plan, {
				distDir: nextDist,
				stageDir: path.join(tmp, "stage"),
				manifestPath: path.join(tmp, "manifest.json"),
			});
			const mirrorLines = lftp
				.split("\n")
				.map((l) => l.trim())
				.filter((l) => l.startsWith("mirror "));
			assert.equal(mirrorLines.length, 1);
			assert.match(mirrorLines[0], /--transfer-all\b/);
			assert.doesNotMatch(mirrorLines[0], /--ignore-time\b/);
		} finally {
			await rm(tmp, { recursive: true, force: true });
		}
	});

	it("a page retired (and obsolete _astro/ asset): deleted last, empty dirs removed, live dirs kept", () => {
		const remote = {
			version: MANIFEST_VERSION,
			files: {
				...baseFiles,
				"_astro/Layout.old.css": fakeHash("b"),
				"2025/retired/sub/index.html": fakeHash("c"),
				"2026/retired-sibling/index.html": fakeHash("d"),
			},
		};
		const local = {
			version: MANIFEST_VERSION,
			files: {
				...baseFiles,
				"_astro/Layout.new.css": fakeHash("e"),
			},
		};
		const plan = selectDeployPlan(local, remote);

		assert.equal(plan.mode, "incremental");
		assert.deepEqual(plan.assetUploads, ["_astro/Layout.new.css"]);
		assert.deepEqual(plan.pageUploads, []);
		assert.deepEqual(plan.deletions, [
			"2025/retired/sub/index.html",
			"2026/retired-sibling/index.html",
			"_astro/Layout.old.css",
		]);
		// Deepest directories first; 2026/ still has 2026/plan/index.html so 2026 is NOT removed; _astro is never removed.
		assert.deepEqual(plan.emptyDirs, ["2025/retired/sub", "2025/retired", "2026/retired-sibling", "2025"]);
		assert.equal(plan.counts.sent, 1);
		assert.equal(plan.counts.kept, Object.keys(baseFiles).length);
		assert.equal(plan.counts.deleted, 3);

		const lftp = renderLftpScript(plan, {
			distDir: "/dist",
			stageDir: "/stage",
			manifestPath: "/tmp/manifest.json",
		});
		const lines = lftp
			.split("\n")
			.map((l) => l.trim())
			.filter((l) => l && !l.startsWith("#"));
		const astroUploadIdx = lines.findIndex((l) => l.includes("/astro/' ./_astro/"));
		const rmManifestIdx = lines.indexOf(`rm './${MANIFEST_FILENAME}'`);
		const rmOldAssetIdx = lines.indexOf("rm './_astro/Layout.old.css'");
		const rmdirDeepIdx = lines.indexOf("rmdir -f './2025/retired/sub'");
		const rmdirTopIdx = lines.indexOf("rmdir -f './2025'");
		const putManifestIdx = lines.indexOf(`put '/tmp/manifest.json' -o './${MANIFEST_FILENAME}'`);

		assert.ok(astroUploadIdx >= 0);
		assert.ok(rmManifestIdx > astroUploadIdx, "remote manifest removed after _astro/ upload");
		assert.ok(rmOldAssetIdx > rmManifestIdx, "deletions run after remote manifest removal");
		assert.ok(rmdirDeepIdx > rmOldAssetIdx && rmdirTopIdx > rmdirDeepIdx, "empty dirs removed deepest-first");
		assert.equal(putManifestIdx, lines.length - 1, "new manifest uploaded last");
	});

	it("no list (null/undefined): falls back to full upload", () => {
		const local = { version: MANIFEST_VERSION, files: { ...baseFiles } };
		for (const missing of [null, undefined]) {
			const plan = selectDeployPlan(local, missing);
			assert.equal(plan.mode, "full");
			assert.equal(plan.reason, "missing");
			assert.equal(plan.noOp, false);
			assert.equal(plan.counts.sent, Object.keys(baseFiles).length);
			assert.equal(plan.counts.kept, 0);
			assert.equal(plan.counts.deleted, null);
			assert.doesNotMatch(formatDeploySummary(plan), /\b0 deleted\b/);
		}
	});

	it("broken list or wrong format version: falls back to full upload", () => {
		const local = { version: MANIFEST_VERSION, files: { ...baseFiles } };
		const brokenInputs = [
			["empty string", "", "unreadable"],
			["invalid JSON", "{not valid json", "unreadable"],
			["JSON array", "[]", "unreadable"],
			["missing version", JSON.stringify({ files: baseFiles }), "unreadable"],
			["float version", JSON.stringify({ version: 1.5, files: baseFiles }), "unreadable"],
			["wrong version 2", JSON.stringify({ version: 2, files: baseFiles }), "version_mismatch"],
			["wrong version 0", JSON.stringify({ version: 0, files: baseFiles }), "version_mismatch"],
			["files is array", JSON.stringify({ version: 1, files: [] }), "unreadable"],
			["short hash", JSON.stringify({ version: 1, files: { "index.html": "abc" } }), "unreadable"],
			["uppercase hash", JSON.stringify({ version: 1, files: { "index.html": "A".repeat(64) } }), "unreadable"],
			["traversal path", JSON.stringify({ version: 1, files: { "../escape.html": fakeHash("a") } }), "unreadable"],
			["newline in path", JSON.stringify({ version: 1, files: { "a\nb.html": fakeHash("a") } }), "unreadable"],
			[
				"manifest lists itself",
				JSON.stringify({ version: 1, files: { [MANIFEST_FILENAME]: fakeHash("a") } }),
				"unreadable",
			],
		];

		for (const [label, raw, expectedReason] of brokenInputs) {
			const parsed = parseManifest(raw);
			assert.equal(parsed.ok, false, `${label}: parseManifest must reject`);
			assert.equal(parsed.reason, expectedReason, `${label}: unexpected reason`);

			const plan = selectDeployPlan(local, raw);
			assert.equal(plan.mode, "full", `${label}: must fall back to full upload`);
			assert.equal(plan.reason, expectedReason, `${label}: unexpected plan reason`);
			assert.equal(plan.counts.sent, Object.keys(baseFiles).length);
			assert.equal(plan.counts.kept, 0);
		}
	});

	it("forceFull: forces a full upload even when remote manifest is valid and identical", () => {
		const local = { version: MANIFEST_VERSION, files: { ...baseFiles } };
		const remote = { version: MANIFEST_VERSION, files: { ...baseFiles } };
		const plan = selectDeployPlan(local, remote, { forceFull: true });

		assert.equal(plan.mode, "full");
		assert.equal(plan.reason, "forced");
		assert.equal(plan.counts.sent, Object.keys(baseFiles).length);
		assert.equal(plan.counts.kept, 0);

		// F1: full-mode upload steps (daten/, _astro/, pages) must transfer unconditionally
		// (--transfer-all, no --ignore-time) so the manifest never vouches for unsent equal-size files.
		const fullLftp = renderLftpScript(plan, {
			distDir: "/dist",
			stageDir: "/stage",
			manifestPath: "/tmp/manifest.json",
		});
		const mirrorLines = fullLftp
			.split("\n")
			.map((l) => l.trim())
			.filter((l) => l.startsWith("mirror "));
		assert.equal(mirrorLines.length, 4);
		const uploadMirrors = mirrorLines.filter((l) => !l.includes("--delete"));
		assert.equal(uploadMirrors.length, 3);
		for (const cmd of uploadMirrors) {
			assert.match(cmd, /--transfer-all\b/, `full upload step must use --transfer-all: ${cmd}`);
			assert.doesNotMatch(cmd, /--ignore-time\b/, `full upload step must not use --ignore-time: ${cmd}`);
		}
		const deleteMirror = mirrorLines.find((l) => l.includes("--delete"));
		assert.ok(deleteMirror);
		assert.doesNotMatch(deleteMirror, /--transfer-all\b/, "deletion pass must not re-upload every file");
		assert.match(deleteMirror, /--ignore-time\b/);
		assert.match(deleteMirror, /--ignore-size\b/);
	});

	it("a forced full run removes a known list before it overwrites anything", () => {
		const list = { version: MANIFEST_VERSION, files: { ...baseFiles } };
		const plan = selectDeployPlan(list, list, { forceFull: true, remoteManifestExists: true });
		const lines = renderLftpScript(plan, { distDir: "/dist", stageDir: "/stage", manifestPath: "/tmp/m.json" })
			.split("\n")
			.filter((l) => l && !l.startsWith("#"));
		assert.equal(lines[0], `rm './${MANIFEST_FILENAME}'`, "an abort in step 1 must not leave a list of whole files");
	});

	it("counts only what the deletion step removes, not files replaced by an upload", async () => {
		const plan = selectDeployPlan({ version: MANIFEST_VERSION, files: { ...baseFiles } }, null);
		const script = renderLftpScript(plan, { distDir: "/dist", stageDir: "/stage", manifestPath: "/tmp/m.json" });
		assert.ok(script.indexOf(`echo ${DELETION_MARKER}`) < script.indexOf("mirror --reverse --delete"));
		// The wording is that of the deploy of 2026-12-22: lftp removes a file before it sends the new one.
		const log = [
			"Removing old file `404.html'",
			"Transferring file `404.html'",
			"Removing old file `_astro/a.css'",
			"Transferring file `_astro/a.css'",
			DELETION_MARKER,
			"Removing old file `_astro/Topic.D372c5QL.css'",
		].join("\n");
		assert.deepEqual(countLftpDeletions(log), { files: 1, directories: 0 });
	});

	it("F2: every incremental upload phase uses --transfer-all (release, _astro, and pages)", () => {
		const remote = {
			version: MANIFEST_VERSION,
			files: {
				"_astro/Layout.aaa.css": fakeHash("1"),
				"daten/2026-12-20.1/manifest.json": fakeHash("2"),
				"index.html": fakeHash("3"),
			},
		};
		const local = {
			version: MANIFEST_VERSION,
			files: {
				"_astro/Layout.bbb.css": fakeHash("4"),
				"daten/2026-12-20.1/manifest.json": fakeHash("5"),
				"index.html": fakeHash("6"),
			},
		};
		const plan = selectDeployPlan(local, remote);
		const lftp = renderLftpScript(plan, {
			distDir: "/dist",
			stageDir: "/stage",
			manifestPath: "/tmp/manifest.json",
		});
		const mirrorLines = lftp
			.split("\n")
			.map((l) => l.trim())
			.filter((l) => l.startsWith("mirror "));
		assert.equal(mirrorLines.length, 3);
		for (const cmd of mirrorLines) {
			assert.match(cmd, /--transfer-all\b/, `incremental upload step must use --transfer-all: ${cmd}`);
			assert.doesNotMatch(cmd, /--ignore-time\b/, `incremental upload step must not use --ignore-time: ${cmd}`);
		}
	});

	it("names with spaces, umlauts, and quotes: hashed, selected, staged, and lftp-quoted safely", async () => {
		const tmp = await mkdtemp(path.join(os.tmpdir(), "deploy-sync-unicode-"));
		try {
			const prevDist = path.join(tmp, "prev");
			const nextDist = path.join(tmp, "next");
			const stageDir = path.join(tmp, "stage");

			const unchanged = "über uns/städte & gemeinden.html";
			const changed = "straße/haushalt 2026 (entwurf).html";
			const retired = "alt/könig's rücklage.html";
			const newRelease = "daten/2026-12-22.1/übersicht plan.csv";

			await writeTree(prevDist, {
				[unchanged]: "<p>gleich</p>",
				[changed]: "<p>alt</p>",
				[retired]: "<p>weg</p>",
			});
			await writeTree(nextDist, {
				[unchanged]: "<p>gleich</p>",
				[changed]: "<p>neu</p>",
				[newRelease]: "a,b\n1,2\n",
			});

			const remote = await buildManifest(prevDist);
			const local = await buildManifest(nextDist);
			const plan = selectDeployPlan(local, remote);

			assert.equal(plan.mode, "incremental");
			assert.deepEqual(plan.releaseUploads, [newRelease]);
			assert.deepEqual(plan.pageUploads, [changed]);
			assert.deepEqual(plan.kept, [unchanged]);
			assert.deepEqual(plan.deletions, [retired]);
			assert.deepEqual(plan.emptyDirs, ["alt"]);

			await stageUploads(plan, nextDist, stageDir);
			assert.equal(
				await readFile(path.join(stageDir, "daten", "2026-12-22.1", "übersicht plan.csv"), "utf8"),
				"a,b\n1,2\n",
			);
			assert.equal(
				await readFile(path.join(stageDir, "pages", "straße", "haushalt 2026 (entwurf).html"), "utf8"),
				"<p>neu</p>",
			);

			const lftp = renderLftpScript(plan, {
				distDir: nextDist,
				stageDir,
				manifestPath: path.join(tmp, "manifest.json"),
			});
			assert.ok(lftp.includes(`rm ${quoteLftpArg(`./${retired}`)}`));
			assert.ok(lftp.includes("rm './alt/könig'\\''s rücklage.html'"));
		} finally {
			await rm(tmp, { recursive: true, force: true });
		}
	});

	it("a new release label beside an old one: uploads new release first, updates daten/index.html, never deletes earlier releases", () => {
		const remote = {
			version: MANIFEST_VERSION,
			files: {
				".htaccess": fakeHash("0"),
				"_astro/Layout.aaa.css": fakeHash("1"),
				"daten/2026-12-20.1/manifest.json": fakeHash("2"),
				"daten/2026-12-20.1/api/v1/budget.json": fakeHash("3"),
				"daten/bevoelkerung/2026-12-20.1/manifest.json": fakeHash("4"),
				"daten/finanzstatistik/2026-12-20.1/manifest.json": fakeHash("5"),
				"daten/index.html": fakeHash("6"),
				"index.html": fakeHash("7"),
			},
		};
		const local = {
			version: MANIFEST_VERSION,
			files: {
				".htaccess": fakeHash("0"),
				"_astro/Layout.aaa.css": fakeHash("1"),
				"daten/2026-12-21.1/manifest.json": fakeHash("8"),
				"daten/2026-12-21.1/api/v1/budget.json": fakeHash("9"),
				"daten/bevoelkerung/2026-12-21.1/manifest.json": fakeHash("a"),
				"daten/finanzstatistik/2026-12-21.1/manifest.json": fakeHash("b"),
				"daten/index.html": fakeHash("c"),
				"index.html": fakeHash("d"),
			},
		};

		const plan = selectDeployPlan(local, remote);
		assert.equal(plan.mode, "incremental");
		assert.deepEqual(plan.releaseUploads, [
			"daten/2026-12-21.1/api/v1/budget.json",
			"daten/2026-12-21.1/manifest.json",
			"daten/bevoelkerung/2026-12-21.1/manifest.json",
			"daten/finanzstatistik/2026-12-21.1/manifest.json",
		]);
		assert.deepEqual(plan.assetUploads, []);
		assert.deepEqual(plan.pageUploads, ["daten/index.html", "index.html"]);
		assert.deepEqual(plan.deletions, []);
		assert.deepEqual(plan.emptyDirs, []);
		assert.deepEqual(plan.preservedReleases, [
			"daten/2026-12-20.1/api/v1/budget.json",
			"daten/2026-12-20.1/manifest.json",
			"daten/bevoelkerung/2026-12-20.1/manifest.json",
			"daten/finanzstatistik/2026-12-20.1/manifest.json",
		]);
		assert.equal(plan.counts.sent, 6);
		assert.equal(plan.counts.kept, 2);
		assert.equal(plan.counts.deleted, 0);
		assert.equal(plan.counts.preservedReleases, 4);

		const lftp = renderLftpScript(plan, {
			distDir: "/dist",
			stageDir: "/stage",
			manifestPath: "/tmp/manifest.json",
		});
		const lines = lftp
			.split("\n")
			.map((l) => l.trim())
			.filter((l) => l && !l.startsWith("#"));
		const datenIdx = lines.findIndex((l) => l.includes("/daten/' ./daten/"));
		const rmManifestIdx = lines.indexOf(`rm './${MANIFEST_FILENAME}'`);
		const pagesIdx = lines.findIndex((l) => l.includes("/pages/' ./"));
		const putManifestIdx = lines.indexOf(`put '/tmp/manifest.json' -o './${MANIFEST_FILENAME}'`);

		assert.ok(datenIdx >= 0, "new release files must be uploaded in step 1");
		assert.ok(rmManifestIdx > datenIdx && rmManifestIdx < pagesIdx, "manifest removed between step 1/2 and step 3");
		assert.equal(putManifestIdx, lines.length - 1, "manifest written last");
		assert.doesNotMatch(lftp, /2026-12-20\.1/, "earlier release label must never appear in delete commands");
	});

	it("hh-web-latest Req 5: when .htaccess switches /aktuell/ alongside a new release, stages it separately and uploads it strictly after release folders and pages", async () => {
		const tmp = await mkdtemp(path.join(os.tmpdir(), "deploy-sync-htaccess-order-"));
		try {
			const prevDist = path.join(tmp, "prev");
			const nextDist = path.join(tmp, "next");
			const stageDir = path.join(tmp, "stage");

			await writeTree(prevDist, {
				".htaccess": "RewriteRule ^daten/aktuell/(.+)$ /daten/2026-12-20.1/$1 [L]\n",
				"_astro/Layout.aaa.css": "body{}\n",
				"daten/2026-12-20.1/manifest.json": '{"release":"2026-12-20.1"}\n',
				"daten/index.html": "<p>2026-12-20.1</p>\n",
				"index.html": "<p>same</p>\n",
			});
			await writeTree(nextDist, {
				".htaccess": "RewriteRule ^daten/aktuell/(.+)$ /daten/2026-12-21.1/$1 [L]\n",
				"_astro/Layout.aaa.css": "body{}\n",
				"daten/2026-12-21.1/manifest.json": '{"release":"2026-12-21.1"}\n',
				"daten/index.html": "<p>2026-12-21.1</p>\n",
				"index.html": "<p>same</p>\n",
			});

			const remote = await buildManifest(prevDist);
			const local = await buildManifest(nextDist);
			const plan = selectDeployPlan(local, remote);
			assert.equal(plan.mode, "incremental");
			assert.equal(
				plan.overwritesExistingReleaseOrAsset,
				false,
				"changing .htaccess alone must not trigger early manifest removal before new release uploads",
			);
			assert.deepEqual(plan.releaseUploads, ["daten/2026-12-21.1/manifest.json"]);
			assert.deepEqual(plan.pageUploads, ["daten/index.html"]);
			assert.deepEqual(plan.htaccessUploads, [".htaccess"]);
			assert.deepEqual(plan.preservedReleases, ["daten/2026-12-20.1/manifest.json"]);
			assert.deepEqual(plan.deletions, []);

			await stageUploads(plan, nextDist, stageDir);
			assert.match(await readFile(path.join(stageDir, "htaccess", ".htaccess"), "utf8"), /2026-12-21\.1/);
			await assert.rejects(readFile(path.join(stageDir, "pages", ".htaccess"), "utf8"));

			const lines = renderLftpScript(plan, {
				distDir: nextDist,
				stageDir,
				manifestPath: path.join(tmp, "manifest.json"),
			})
				.split("\n")
				.map((l) => l.trim())
				.filter((l) => l && !l.startsWith("#"));
			const datenIdx = lines.findIndex((l) => l.includes("/daten/' ./daten/"));
			const rmManifestIdx = lines.indexOf(`rm './${MANIFEST_FILENAME}'`);
			const pagesIdx = lines.findIndex((l) => l.includes("/pages/' ./"));
			const htaccessIdx = lines.findIndex((l) => l.startsWith("put ") && l.endsWith("-o './.htaccess'"));
			const putManifestIdx = lines.indexOf(`put '${path.join(tmp, "manifest.json")}' -o './${MANIFEST_FILENAME}'`);

			assert.ok(datenIdx >= 0 && rmManifestIdx > datenIdx, "release folder uploads before manifest removal");
			assert.ok(pagesIdx > rmManifestIdx, "pages upload after manifest removal");
			assert.ok(htaccessIdx > pagesIdx, ".htaccess uploads strictly after pages");
			assert.equal(putManifestIdx, lines.length - 1, "new manifest uploads last");
		} finally {
			await rm(tmp, { recursive: true, force: true });
		}
	});

	it("F3 (review_2): removes remote manifest before step 1 when overwriting an existing release or asset file", () => {
		const remote = {
			version: MANIFEST_VERSION,
			files: {
				"_astro/Layout.aaa.css": fakeHash("1"),
				"daten/2026-12-20.1/budget.csv": fakeHash("2"),
				"index.html": fakeHash("3"),
			},
		};
		const local = {
			version: MANIFEST_VERSION,
			files: {
				"_astro/Layout.aaa.css": fakeHash("1"),
				// Replaced in place under the same label:
				"daten/2026-12-20.1/budget.csv": fakeHash("9"),
				"index.html": fakeHash("3"),
			},
		};
		const plan = selectDeployPlan(local, remote);
		const lftp = renderLftpScript(plan, {
			distDir: "/dist",
			stageDir: "/stage",
			manifestPath: "/tmp/manifest.json",
		});
		const lines = lftp
			.split("\n")
			.map((l) => l.trim())
			.filter((l) => l && !l.startsWith("#"));
		const rmIdx = lines.indexOf(`rm './${MANIFEST_FILENAME}'`);
		const datenIdx = lines.findIndex((l) => l.includes("/daten/' ./daten/"));
		const putIdx = lines.indexOf(`put '/tmp/manifest.json' -o './${MANIFEST_FILENAME}'`);

		assert.ok(rmIdx >= 0 && datenIdx >= 0);
		assert.ok(
			rmIdx < datenIdx,
			"remote manifest must be removed BEFORE overwriting an existing release file so an abort cannot leave a stale hash",
		);
		assert.equal(putIdx, lines.length - 1);
	});
	it("removes remote manifest before step 1 when overwriting an existing asset file", () => {
		const remote = {
			version: MANIFEST_VERSION,
			files: {
				"_astro/Layout.aaa.css": fakeHash("1"),
				"daten/2026-12-20.1/budget.csv": fakeHash("2"),
				"index.html": fakeHash("3"),
			},
		};
		const local = {
			version: MANIFEST_VERSION,
			files: {
				"_astro/Layout.aaa.css": fakeHash("8"),
				"daten/2026-12-20.1/budget.csv": fakeHash("2"),
				"index.html": fakeHash("3"),
			},
		};
		const plan = selectDeployPlan(local, remote);
		const lftp = renderLftpScript(plan, {
			distDir: "/dist",
			stageDir: "/stage",
			manifestPath: "/tmp/manifest.json",
		});
		const lines = lftp
			.split("\n")
			.map((l) => l.trim())
			.filter((l) => l && !l.startsWith("#"));
		const rmIdx = lines.indexOf(`rm './${MANIFEST_FILENAME}'`);
		const astroIdx = lines.findIndex((l) => l.endsWith("./_astro/"));
		const putIdx = lines.indexOf(`put '/tmp/manifest.json' -o './${MANIFEST_FILENAME}'`);

		assert.ok(rmIdx >= 0 && astroIdx >= 0);
		assert.ok(
			rmIdx < astroIdx,
			"remote manifest must be removed BEFORE overwriting an existing asset so an abort cannot leave a stale hash",
		);
		assert.equal(putIdx, lines.length - 1);
	});

	it("remote manifest removal tolerates missing file only when missing/forced, and enforces fail-exit when known present", () => {
		const local = { version: MANIFEST_VERSION, files: { ...baseFiles } };
		const paths = { distDir: "/dist", stageDir: "/stage", manifestPath: "/tmp/manifest.json" };

		for (const remote of [null, undefined]) {
			const lftp = renderLftpScript(selectDeployPlan(local, remote), paths);
			assert.match(lftp, /set cmd:fail-exit false\nrm -f '\.\/\.deploy-manifest\.json'\nset cmd:fail-exit true/);
		}
		const forcedMissingLftp = renderLftpScript(selectDeployPlan(local, null, { forceFull: true }), paths);
		assert.match(
			forcedMissingLftp,
			/set cmd:fail-exit false\nrm -f '\.\/\.deploy-manifest\.json'\nset cmd:fail-exit true/,
		);

		const forcedPresentLftp = renderLftpScript(selectDeployPlan(local, local, { forceFull: true }), paths);
		assert.doesNotMatch(forcedPresentLftp, /set cmd:fail-exit false/);
		assert.match(forcedPresentLftp, /\nrm '\.\/\.deploy-manifest\.json'\n/);

		const brokenLftp = renderLftpScript(selectDeployPlan(local, "{broken"), paths);
		assert.doesNotMatch(brokenLftp, /set cmd:fail-exit false/);
		assert.match(brokenLftp, /\nrm '\.\/\.deploy-manifest\.json'\n/);

		const changed = { version: MANIFEST_VERSION, files: { ...baseFiles, "index.html": fakeHash("f") } };
		const incLftp = renderLftpScript(selectDeployPlan(changed, local), paths);
		assert.doesNotMatch(incLftp, /set cmd:fail-exit false\nrm(?:\s+-f)? '\.\/\.deploy-manifest\.json'/);
		assert.match(incLftp, /\nrm '\.\/\.deploy-manifest\.json'\n/);
	});

	it("handles Object.prototype property names safely as filenames", () => {
		const remote = {
			version: MANIFEST_VERSION,
			files: { "constructor/index.html": fakeHash("1"), toString: fakeHash("2") },
		};
		const local = {
			version: MANIFEST_VERSION,
			files: { "constructor/index.html": fakeHash("1"), hasOwnProperty: fakeHash("3") },
		};
		const plan = selectDeployPlan(local, remote);
		assert.equal(plan.mode, "incremental");
		assert.deepEqual(plan.kept, ["constructor/index.html"]);
		assert.deepEqual(plan.pageUploads, ["hasOwnProperty"]);
		assert.deepEqual(plan.deletions, ["toString"]);
	});
});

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
			assert.deepEqual(countLftpDeletions(await readFile(dirsOnlyLog, "utf8")), {
				files: 0,
				directories: 2,
			});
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
			assert.deepEqual(countLftpDeletions(await readFile(lftpLog, "utf8")), {
				files: 2,
				directories: 1,
			});
			const finishRes = spawnSync(
				process.execPath,
				[deploySyncScript, "finish-full", "--sent", "4", "--lftp-log", lftpLog, "--github-output", ghOut],
				{ encoding: "utf8" },
			);
			assert.equal(finishRes.status, 0, finishRes.stderr);
			assert.match(finishRes.stdout, /4 sent, 0 kept, 2 files and 1 folder deleted/);
			const ghAfter = await readFile(ghOut, "utf8");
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
