// Unit tests for content-based FTPS deploy planning, input validation, lftp
// script generation, and .github/workflows/haushalt.yml guards and summary.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import YAML from "yaml";
import {
	buildManifest,
	formatDeploySummary,
	MANIFEST_FILENAME,
	MANIFEST_VERSION,
	parseManifest,
	quoteLftpArg,
	renderLftpScript,
	selectDeployPlan,
	stageUploads,
	validateDatasetInputs,
} from "../scripts/deploy-sync.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(__dirname, "..");
const repoRoot = path.resolve(pkgRoot, "..", "..");
const deploySyncScript = path.join(pkgRoot, "scripts", "deploy-sync.mjs");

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
		const rmManifestIdx = lines.indexOf(`rm -f './${MANIFEST_FILENAME}'`);
		const rmOldAssetIdx = lines.indexOf("rm -f './_astro/Layout.old.css'");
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
			assert.ok(lftp.includes(`rm -f ${quoteLftpArg(`./${retired}`)}`));
			assert.ok(lftp.includes("rm -f './alt/könig'\\''s rücklage.html'"));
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
		const rmManifestIdx = lines.indexOf(`rm -f './${MANIFEST_FILENAME}'`);
		const pagesIdx = lines.findIndex((l) => l.includes("/pages/' ./"));
		const putManifestIdx = lines.indexOf(`put '/tmp/manifest.json' -o './${MANIFEST_FILENAME}'`);

		assert.ok(datenIdx >= 0, "new release files must be uploaded in step 1");
		assert.ok(rmManifestIdx > datenIdx && rmManifestIdx < pagesIdx, "manifest removed between step 1/2 and step 3");
		assert.equal(putManifestIdx, lines.length - 1, "manifest written last");
		assert.doesNotMatch(lftp, /2026-12-20\.1/, "earlier release label must never appear in delete commands");
	});

	it("remote manifest removal tolerates missing file only when missing/forced, and enforces fail-exit when known present", () => {
		const local = { version: MANIFEST_VERSION, files: { ...baseFiles } };
		const paths = { distDir: "/dist", stageDir: "/stage", manifestPath: "/tmp/manifest.json" };

		for (const remote of [null, undefined]) {
			const lftp = renderLftpScript(selectDeployPlan(local, remote), paths);
			assert.match(lftp, /set cmd:fail-exit false\nrm -f '\.\/\.deploy-manifest\.json'\nset cmd:fail-exit true/);
		}
		const forcedLftp = renderLftpScript(selectDeployPlan(local, local, { forceFull: true }), paths);
		assert.match(forcedLftp, /set cmd:fail-exit false\nrm -f '\.\/\.deploy-manifest\.json'\nset cmd:fail-exit true/);

		const brokenLftp = renderLftpScript(selectDeployPlan(local, "{broken"), paths);
		assert.doesNotMatch(brokenLftp, /set cmd:fail-exit false/);
		assert.match(brokenLftp, /\nrm -f '\.\/\.deploy-manifest\.json'\n/);

		const changed = { version: MANIFEST_VERSION, files: { ...baseFiles, "index.html": fakeHash("f") } };
		const incLftp = renderLftpScript(selectDeployPlan(changed, local), paths);
		assert.doesNotMatch(incLftp, /set cmd:fail-exit false\nrm -f '\.\/\.deploy-manifest\.json'/);
		assert.match(incLftp, /\nrm -f '\.\/\.deploy-manifest\.json'\n/);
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
		const failCheck = spawnSync(process.execPath, [deploySyncScript, "check-inputs"], {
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

		const okCheck = spawnSync(process.execPath, [deploySyncScript, "check-inputs"], {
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

			await writeFile(
				lftpLog,
				[
					"Transferring file `index.html'",
					"Removing old file `2024/retired/index.html'",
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
			assert.match(finishRes.stdout, /4 sent, 0 kept, 3 deleted/);
			const ghAfter = await readFile(ghOut, "utf8");
			assert.match(ghAfter, /^deleted=3$/m);
			assert.match(ghAfter, /^counts=4 sent, 0 kept, 3 deleted$/m);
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
		} finally {
			await rm(tmp, { recursive: true, force: true });
		}

		// Verify docs/development/deploy.md documents the new behaviour.
		const deployDoc = await readFile(path.join(repoRoot, "docs", "development", "deploy.md"), "utf8");
		assert.match(deployDoc, /`without`/);
		assert.match(deployDoc, /`full`/);
		assert.match(deployDoc, /\.deploy-manifest\.json/);
	});
});
