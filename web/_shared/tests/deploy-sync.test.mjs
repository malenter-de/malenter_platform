// Unit tests for web/_shared/scripts/deploy-sync.mjs pure planning, manifest
// parsing, staging, lftp quoting/script rendering, and deletion counting.

import assert from "node:assert/strict";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { describe, it } from "node:test";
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
} from "../scripts/_deploy-sync-core.mjs";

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
