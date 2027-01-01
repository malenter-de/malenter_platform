// Requirement 4 (hh-ci-green): shared content-addressed build cache for Astro test builds.
// Verifies:
// - Identical sources + fixture + env produce one build and reuse the cached distDir.
// - Changing any source file, fixture file, sibling manifest.json, or build env invalidates the key.
// - Four concurrent child processes requesting the same cold key execute exactly one build.
// - Crash leftovers (stale lock owned by a dead PID + orphaned staging dir) are cleaned up and rebuilt,
//   while an already-published cache entry stays valid.

import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdir, mkdtemp, readFile, rm, utimes, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const helperPath = path.join(pkgRoot, "tests/helpers/build.mjs");

async function loadBuildHelper() {
	assert.equal(existsSync(helperPath), true, "tests/helpers/build.mjs must exist");
	return import(pathToFileURL(helperPath).href);
}

test("Requirement 4 (cache hit & invalidation): reuses identical inputs and invalidates on any source, fixture, manifest, or env change", async () => {
	const { buildSiteCached, computeBuildCacheKey } = await loadBuildHelper();

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "test-build-cache-unit-"));
	try {
		const cacheDir = path.join(tmpRoot, "cache");
		const srcDir = path.join(tmpRoot, "src");
		const releaseDir = path.join(tmpRoot, "release");
		const apiDir = path.join(releaseDir, "api");
		await mkdir(srcDir, { recursive: true });
		await mkdir(apiDir, { recursive: true });
		await writeFile(path.join(srcDir, "page.astro"), "<h1>v1</h1>", "utf8");
		await writeFile(path.join(apiDir, "budget.json"), '{"v":1}', "utf8");
		await writeFile(path.join(releaseDir, "manifest.json"), '{"files":["a.csv"]}', "utf8");

		let buildCount = 0;
		const fsSync = await import("node:fs");
		const realMockRunner = (env, outDir) => {
			buildCount += 1;
			fsSync.mkdirSync(outDir, { recursive: true });
			fsSync.writeFileSync(path.join(outDir, "index.html"), `ok:${buildCount}:${env.HAUSHALT_ARS ?? ""}`, "utf8");
			return { status: 0, stdout: `built ${buildCount}`, stderr: "" };
		};

		const r1 = buildSiteCached(apiDir, {}, { cacheDir, sourcePaths: [srcDir], buildRunner: realMockRunner });
		const r2 = buildSiteCached(apiDir, {}, { cacheDir, sourcePaths: [srcDir], buildRunner: realMockRunner });
		assert.equal(buildCount, 1, "second call with identical inputs must hit cache without rebuilding");
		assert.equal(r1.cached, false);
		assert.equal(r2.cached, true);
		assert.equal(r1.distDir, r2.distDir);
		assert.equal(await readFile(path.join(r2.distDir, "index.html"), "utf8"), "ok:1:");

		// 1. Source file change invalidates key.
		const keyBefore = computeBuildCacheKey(apiDir, {}, { sourcePaths: [srcDir] });
		await writeFile(path.join(srcDir, "page.astro"), "<h1>v2</h1>", "utf8");
		const keyAfterSrc = computeBuildCacheKey(apiDir, {}, { sourcePaths: [srcDir] });
		assert.notEqual(keyAfterSrc, keyBefore, "editing a source file must change the cache key");
		const r3 = buildSiteCached(apiDir, {}, { cacheDir, sourcePaths: [srcDir], buildRunner: realMockRunner });
		assert.equal(r3.cached, false);
		assert.equal(buildCount, 2);

		// 2. Fixture file change invalidates key.
		await writeFile(path.join(apiDir, "budget.json"), '{"v":2}', "utf8");
		const keyAfterFix = computeBuildCacheKey(apiDir, {}, { sourcePaths: [srcDir] });
		assert.notEqual(keyAfterFix, keyAfterSrc, "editing a fixture file must change the cache key");

		// 3. Sibling manifest.json change (or removal) invalidates key.
		await writeFile(path.join(releaseDir, "manifest.json"), '{"files":["b.csv"]}', "utf8");
		const keyAfterManifest = computeBuildCacheKey(apiDir, {}, { sourcePaths: [srcDir] });
		assert.notEqual(keyAfterManifest, keyAfterFix, "editing sibling manifest.json must change the cache key");
		await rm(path.join(releaseDir, "manifest.json"));
		const keyNoManifest = computeBuildCacheKey(apiDir, {}, { sourcePaths: [srcDir] });
		assert.notEqual(keyNoManifest, keyAfterManifest, "removing sibling manifest.json must change the cache key");

		// 4. Env var change invalidates key.
		const keyWithArs = computeBuildCacheKey(apiDir, { HAUSHALT_ARS: "999990000002" }, { sourcePaths: [srcDir] });
		assert.notEqual(keyWithArs, keyNoManifest, "changing HAUSHALT_ARS must change the cache key");

		// 5. Failed builds are never cached.
		let failCalls = 0;
		const failRunner = () => {
			failCalls += 1;
			return { status: 1, stdout: "", stderr: "boom" };
		};
		const f1 = buildSiteCached(
			apiDir,
			{ HAUSHALT_ARS: "999990000999" },
			{ cacheDir, sourcePaths: [srcDir], buildRunner: failRunner, allowFailure: true },
		);
		const f2 = buildSiteCached(
			apiDir,
			{ HAUSHALT_ARS: "999990000999" },
			{ cacheDir, sourcePaths: [srcDir], buildRunner: failRunner, allowFailure: true },
		);
		assert.equal(f1.status, 1);
		assert.equal(f2.status, 1);
		assert.equal(failCalls, 2, "failed builds must never be cached");
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("a miss deletes entries nobody read for two days, and a hit keeps an entry", async () => {
	const { buildSiteCached } = await loadBuildHelper();
	const tmpRoot = await mkdtemp(path.join(os.tmpdir(), "build-cache-sweep-"));
	try {
		const cacheDir = path.join(tmpRoot, "cache");
		const srcDir = path.join(tmpRoot, "src");
		const apiDir = path.join(tmpRoot, "release/api");
		await mkdir(srcDir, { recursive: true });
		await mkdir(apiDir, { recursive: true });
		await writeFile(path.join(apiDir, "budget.json"), "{}", "utf8");
		const page = path.join(srcDir, "page.astro");
		const build = async (text) => {
			await writeFile(page, text, "utf8");
			return buildSiteCached(
				apiDir,
				{},
				{ cacheDir, sourcePaths: [srcDir], buildRunner: () => ({ status: 0, stdout: "", stderr: "" }) },
			);
		};
		const threeDaysAgo = new Date(Date.now() - 3 * 24 * 60 * 60 * 1000);
		const age = (entry) => utimes(path.join(entry.distDir, "../ready.json"), threeDaysAgo, threeDaysAgo);

		const unused = await build("one");
		const used = await build("two");
		await age(unused);
		await age(used);
		assert.equal((await build("two")).cached, true);
		await build("three");
		assert.equal(existsSync(unused.distDir), false, "the unused entry is deleted");
		assert.equal(existsSync(used.distDir), true, "the entry read again stays");
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("Requirement 4 (concurrency & crash recovery): 4 parallel processes build once and stale dead-PID locks recover cleanly", async () => {
	const { buildSiteCached, computeBuildCacheKey } = await loadBuildHelper();

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "test-build-cache-conc-"));
	try {
		const cacheDir = path.join(tmpRoot, "cache");
		const srcDir = path.join(tmpRoot, "src");
		const apiDir = path.join(tmpRoot, "api");
		const countLog = path.join(tmpRoot, "builds.log");
		await mkdir(srcDir, { recursive: true });
		await mkdir(apiDir, { recursive: true });
		await writeFile(path.join(srcDir, "index.astro"), "<p>conc</p>", "utf8");
		await writeFile(path.join(apiDir, "data.json"), '{"ok":true}', "utf8");

		// Pre-seed crash leftovers: a stale lock owned by a non-existent PID and an orphaned staging directory.
		const key = computeBuildCacheKey(apiDir, {}, { sourcePaths: [srcDir] });
		await mkdir(path.join(cacheDir, `${key}.lock`), { recursive: true });
		await writeFile(
			path.join(cacheDir, `${key}.lock`, "owner.json"),
			JSON.stringify({ pid: 999999999, startedAt: Date.now() - 60000 }),
			"utf8",
		);
		await mkdir(path.join(cacheDir, `${key}.tmp-999999999-stale`, "dist"), { recursive: true });
		await writeFile(path.join(cacheDir, `${key}.tmp-999999999-stale`, "dist", "partial.html"), "corrupt", "utf8");

		// Launch 4 separate Node processes simultaneously asking for the exact same cold cache key.
		const workerScript = `
			import fs from "node:fs";
			import path from "node:path";
			import { buildSiteCached } from ${JSON.stringify(pathToFileURL(helperPath).href)};
			const res = buildSiteCached(${JSON.stringify(apiDir)}, {}, {
				cacheDir: ${JSON.stringify(cacheDir)},
				sourcePaths: [${JSON.stringify(srcDir)}],
				buildRunner: (_env, outDir) => {
					fs.appendFileSync(${JSON.stringify(countLog)}, process.pid + "\\n", "utf8");
					Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 250);
					fs.mkdirSync(outDir, { recursive: true });
					fs.writeFileSync(path.join(outDir, "index.html"), "shared-build-ok", "utf8");
					return { status: 0, stdout: "ok", stderr: "" };
				},
			});
			const html = fs.readFileSync(path.join(res.distDir, "index.html"), "utf8");
			process.stdout.write(JSON.stringify({ cached: res.cached, html, distDir: res.distDir }));
		`;

		const spawnWorker = () =>
			new Promise((resolve, reject) => {
				const child = spawn(process.execPath, ["--input-type=module", "-e", workerScript], {
					stdio: ["ignore", "pipe", "pipe"],
				});
				let out = "";
				let err = "";
				child.stdout.on("data", (d) => {
					out += d.toString("utf8");
				});
				child.stderr.on("data", (d) => {
					err += d.toString("utf8");
				});
				child.once("exit", (code) => {
					if (code !== 0) reject(new Error(`worker exited ${code}:\n${err}`));
					else resolve(JSON.parse(out));
				});
			});

		const results = await Promise.all([spawnWorker(), spawnWorker(), spawnWorker(), spawnWorker()]);
		for (const r of results) {
			assert.equal(r.html, "shared-build-ok");
			assert.equal(r.distDir, results[0].distDir);
		}
		const buildLines = (await readFile(countLog, "utf8")).trim().split(/\r?\n/).filter(Boolean);
		assert.equal(
			buildLines.length,
			1,
			`expected exactly 1 build across 4 concurrent workers, got ${buildLines.length}`,
		);
		assert.equal(results.filter((r) => !r.cached).length, 1, "exactly one worker should report cached=false");
		assert.equal(
			existsSync(path.join(cacheDir, `${key}.tmp-999999999-stale`)),
			false,
			"orphaned dead-PID staging dir must be swept",
		);

		// Sanity: published entry remains valid on a fresh call even without buildRunner running.
		const after = buildSiteCached(
			apiDir,
			{},
			{
				cacheDir,
				sourcePaths: [srcDir],
				buildRunner: () => {
					throw new Error("must not rebuild");
				},
			},
		);
		assert.equal(after.cached, true);
		assert.equal(await readFile(path.join(after.distDir, "index.html"), "utf8"), "shared-build-ok");

		// buildSiteToOutDir gives each caller an isolated writable copy without mutating the cache.
		const { buildSiteToOutDir } = await loadBuildHelper();
		const isolatedOut = path.join(tmpRoot, "isolated-out");
		const isoRes = buildSiteToOutDir(
			apiDir,
			isolatedOut,
			{},
			{
				cacheDir,
				sourcePaths: [srcDir],
				buildRunner: () => {
					throw new Error("must not rebuild");
				},
			},
		);
		assert.equal(isoRes.cached, true);
		assert.equal(await readFile(path.join(isolatedOut, "index.html"), "utf8"), "shared-build-ok");
		await writeFile(path.join(isolatedOut, "index.html"), "mutated-by-caller", "utf8");
		assert.equal(
			await readFile(path.join(after.distDir, "index.html"), "utf8"),
			"shared-build-ok",
			"mutating isolated outDir must never mutate the shared cache entry",
		);
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("Requirement 4 (H1 different-key concurrency): simultaneous real Astro builds with out-of-package cacheDir never collide on .astro/.prerender", async () => {
	await loadBuildHelper();

	const tmpBase = path.join(repoRoot, ".tmp");
	await mkdir(tmpBase, { recursive: true });
	const tmpCacheRoot = await mkdtemp(path.join(tmpBase, "haushalt-h1-conc-"));
	const crossDevRoot = await mkdtemp(path.join(os.tmpdir(), "haushalt-h1-xdev-"));
	try {
		const cacheDir = path.join(tmpCacheRoot, "cache");
		const fixtures = [
			path.join(pkgRoot, "tests/fixture/api"),
			path.join(pkgRoot, "tests/fixture-accounts/api"),
			path.join(pkgRoot, "tests/fixture-taxes/api"),
		];

		const spawnRealBuild = (apiDir, targetCacheDir) =>
			new Promise((resolve, reject) => {
				const script = `
					import fs from "node:fs";
					import path from "node:path";
					import { buildSiteCached } from ${JSON.stringify(pathToFileURL(helperPath).href)};
					const res = buildSiteCached(${JSON.stringify(apiDir)}, {}, {
						cacheDir: ${JSON.stringify(targetCacheDir)},
					});
					const ok = fs.existsSync(path.join(res.distDir, "index.html"));
					process.stdout.write(JSON.stringify({ status: res.status, ok, key: res.key }));
				`;
				const child = spawn(process.execPath, ["--input-type=module", "-e", script], {
					stdio: ["ignore", "pipe", "pipe"],
				});
				let out = "";
				let err = "";
				child.stdout.on("data", (d) => {
					out += d.toString("utf8");
				});
				child.stderr.on("data", (d) => {
					err += d.toString("utf8");
				});
				child.once("exit", (code) => {
					if (code !== 0) reject(new Error(`build for ${apiDir} exited ${code}:\n${err}`));
					else resolve(JSON.parse(out));
				});
			});

		const settled = await Promise.allSettled(fixtures.map((f) => spawnRealBuild(f, cacheDir)));
		const failures = settled.filter((s) => s.status === "rejected").map((s) => String(s.reason));
		assert.deepEqual(failures, [], `concurrent out-of-package builds failed:\n${failures.join("\n")}`);
		const results = settled.map((s) => s.value);
		assert.equal(
			new Set(results.map((r) => r.key)).size,
			3,
			"three distinct fixtures must produce three distinct keys",
		);
		for (const r of results) {
			assert.equal(r.status, 0);
			assert.equal(r.ok, true, "each concurrent build must write a valid dist/index.html");
		}

		// Also verify an os.tmpdir() cacheDir (potentially another filesystem) succeeds cleanly.
		const crossDev = await spawnRealBuild(fixtures[0], path.join(crossDevRoot, "cache"));
		assert.equal(crossDev.status, 0);
		assert.equal(crossDev.ok, true);
	} finally {
		await rm(tmpCacheRoot, { recursive: true, force: true });
		await rm(crossDevRoot, { recursive: true, force: true });
	}
});

test("Requirement 4 (M1 default inputs): cache key invalidates when spec/api/*.openapi.yaml or sibling topics.toml changes", async () => {
	const { computeBuildCacheKey } = await loadBuildHelper();

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "test-build-cache-m1-"));
	try {
		const fakeRepo = path.join(tmpRoot, "repo");
		const fakePkg = path.join(fakeRepo, "web/haushalt");
		const specApiDir = path.join(fakeRepo, "spec/api");
		const releaseDir = path.join(tmpRoot, "release");
		const apiDir = path.join(releaseDir, "api");

		await mkdir(path.join(fakePkg, "src"), { recursive: true });
		await mkdir(path.join(fakePkg, "public"), { recursive: true });
		await mkdir(path.join(fakeRepo, "instances"), { recursive: true });
		await mkdir(specApiDir, { recursive: true });
		await mkdir(apiDir, { recursive: true });

		await writeFile(path.join(fakePkg, "src/index.astro"), "<h1>ok</h1>", "utf8");
		await writeFile(path.join(fakePkg, "astro.config.mjs"), "export default {};", "utf8");
		await writeFile(path.join(fakePkg, "package.json"), '{"name":"haushalt"}', "utf8");
		await writeFile(path.join(fakePkg, "tsconfig.json"), "{}", "utf8");
		await writeFile(path.join(fakeRepo, "web/pnpm-lock.yaml"), "lockfileVersion: '9.0'\n", "utf8");
		await writeFile(path.join(specApiDir, "haushalt.openapi.yaml"), "openapi: 3.1.0\ninfo:\n  version: '1'\n", "utf8");
		await writeFile(path.join(apiDir, "budget.json"), '{"v":1}', "utf8");

		const k1 = computeBuildCacheKey(apiDir, {}, { pkgRoot: fakePkg, repoRoot: fakeRepo });

		// 1. Editing spec/api/haushalt.openapi.yaml must invalidate the default-source key.
		await writeFile(path.join(specApiDir, "haushalt.openapi.yaml"), "openapi: 3.1.0\ninfo:\n  version: '2'\n", "utf8");
		const k2 = computeBuildCacheKey(apiDir, {}, { pkgRoot: fakePkg, repoRoot: fakeRepo });
		assert.notEqual(k2, k1, "editing spec/api/haushalt.openapi.yaml must change the default cache key");

		// 2. Adding, editing, and removing sibling topics.toml beside HAUSHALT_API_DIR must invalidate the key.
		const siblingTopics = path.join(releaseDir, "topics.toml");
		await writeFile(siblingTopics, '[[topic]]\nid = "a"\n', "utf8");
		const k3 = computeBuildCacheKey(apiDir, {}, { pkgRoot: fakePkg, repoRoot: fakeRepo });
		assert.notEqual(k3, k2, "adding sibling topics.toml must change the cache key");

		await writeFile(siblingTopics, '[[topic]]\nid = "b"\n', "utf8");
		const k4 = computeBuildCacheKey(apiDir, {}, { pkgRoot: fakePkg, repoRoot: fakeRepo });
		assert.notEqual(k4, k3, "editing sibling topics.toml must change the cache key");

		await rm(siblingTopics);
		const k5 = computeBuildCacheKey(apiDir, {}, { pkgRoot: fakePkg, repoRoot: fakeRepo });
		assert.notEqual(k5, k4, "removing sibling topics.toml must change the cache key");

		// 3. Review 1 L6: editing Python topics.py or gen-fixture-income.py must invalidate the default cache key.
		const pyTopics = path.join(fakeRepo, "packages/haushalt/src/haushalt/topics.py");
		const genScript = path.join(fakePkg, "scripts/gen-fixture-income.py");
		await mkdir(path.dirname(pyTopics), { recursive: true });
		await mkdir(path.dirname(genScript), { recursive: true });
		await writeFile(pyTopics, "# v1\n", "utf8");
		await writeFile(genScript, "# gen v1\n", "utf8");
		const kPy1 = computeBuildCacheKey(apiDir, {}, { pkgRoot: fakePkg, repoRoot: fakeRepo });
		await writeFile(pyTopics, "# v2\n", "utf8");
		const kPy2 = computeBuildCacheKey(apiDir, {}, { pkgRoot: fakePkg, repoRoot: fakeRepo });
		assert.notEqual(kPy2, kPy1, "L6: editing packages/haushalt/src/haushalt/topics.py must change the cache key");
		await writeFile(genScript, "# gen v2\n", "utf8");
		const kGen2 = computeBuildCacheKey(apiDir, {}, { pkgRoot: fakePkg, repoRoot: fakeRepo });
		assert.notEqual(kGen2, kPy2, "L6: editing web/haushalt/scripts/gen-fixture-income.py must change the cache key");

		// 4. Editing a file in web/_shared/src must also invalidate the default cache key.
		const sharedToken = path.join(fakeRepo, "web/_shared/src/styles/theme.css");
		await mkdir(path.dirname(sharedToken), { recursive: true });
		await writeFile(sharedToken, ":root { --a: 1; }\n", "utf8");
		const kShared1 = computeBuildCacheKey(apiDir, {}, { pkgRoot: fakePkg, repoRoot: fakeRepo });
		await writeFile(sharedToken, ":root { --a: 2; }\n", "utf8");
		const kShared2 = computeBuildCacheKey(apiDir, {}, { pkgRoot: fakePkg, repoRoot: fakeRepo });
		assert.notEqual(kShared2, kShared1, "editing web/_shared/src must invalidate the build cache key");
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});
