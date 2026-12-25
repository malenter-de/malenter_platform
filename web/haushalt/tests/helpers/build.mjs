// Content-addressed, multi-process-safe, crash-safe cache for Astro site builds
// under web/haushalt/tests/.
//
// Each cache entry lives under `.astro/test-build-cache/<sha256>/`:
//   - `dist/`      pure untouched `astro build` output (never mutated by callers)
//   - `ready.json` written only after `astro build` exits 0, right before atomic rename
//
// Concurrent test files requesting the same cold key coordinate through an atomic
// `<sha256>.lock` directory. If a builder crashes mid-build, the lock holder PID is
// gone (ESRCH) and any `.tmp-<pid>-*` staging directory is never visible at the final
// key path; the next caller cleans up the stale lock/staging dir and builds cleanly.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import {
	appendFileSync,
	copyFileSync,
	existsSync,
	constants as fsConstants,
	mkdirSync,
	readdirSync,
	readFileSync,
	realpathSync,
	renameSync,
	rmSync,
	statSync,
	utimesSync,
	writeFileSync,
} from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
export const pkgRoot = path.resolve(__dirname, "../..");
const realPkgRoot = realpathSync(pkgRoot);
export const repoRoot = path.resolve(pkgRoot, "../..");
export const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");

const CACHE_SCHEMA_VERSION = "v2";
/** An entry nobody read for this long belongs to sources that are gone. */
const ENTRY_UNUSED_MS = 2 * 24 * 60 * 60 * 1000;
const LOCK_STALE_MS = 180_000;
const LOCK_NO_OWNER_STALE_MS = 5_000;
const POLL_MS = 100;
const WAIT_TIMEOUT_MS = 240_000;

const CONTROLLED_ENV_KEYS = [
	"HAUSHALT_API_DIR",
	"HAUSHALT_ARS",
	"BEVOELKERUNG_API_DIR",
	"FINANZSTATISTIK_API_DIR",
	"HAUSHALT_TOPICS_FILE",
	"HAUSHALT_INSTANCE_FILE",
];

const DIR_ENV_KEYS = ["HAUSHALT_API_DIR", "BEVOELKERUNG_API_DIR", "FINANZSTATISTIK_API_DIR"];

function getDefaultSourcePaths(targetPkgRoot, targetRepoRoot) {
	return [
		path.join(targetPkgRoot, "src"),
		path.join(targetPkgRoot, "public"),
		path.join(targetPkgRoot, "astro.config.mjs"),
		path.join(targetPkgRoot, "package.json"),
		path.join(targetPkgRoot, "tsconfig.json"),
		path.join(targetPkgRoot, "scripts/live-build.mjs"),
		path.join(targetPkgRoot, "scripts/gen-fixture-income.py"),
		path.join(targetPkgRoot, "../pnpm-lock.yaml"),
		path.join(targetRepoRoot, "instances"),
		path.join(targetRepoRoot, "spec/api"),
		path.join(targetRepoRoot, "packages/haushalt/src/haushalt/topics.py"),
		path.join(targetRepoRoot, "packages/haushalt/src/haushalt/income.py"),
		path.join(targetRepoRoot, "packages/haushalt/src/haushalt/series.py"),
		path.join(targetRepoRoot, "packages/haushalt/src/haushalt/instance.py"),
	];
}

const sleepBuf = new Int32Array(new SharedArrayBuffer(4));

function sleepMs(ms) {
	Atomics.wait(sleepBuf, 0, 0, ms);
}

function isPidAlive(pid) {
	if (!Number.isInteger(pid) || pid <= 0) return false;
	try {
		process.kill(pid, 0);
		return true;
	} catch (err) {
		if (err && typeof err === "object" && "code" in err && err.code === "EPERM") {
			return true;
		}
		return false;
	}
}

function hashFileOrDir(hash, targetPath, label) {
	hash.update(`PATH:${label}\0`);
	if (!existsSync(targetPath)) {
		hash.update("MISSING\0");
		return;
	}
	const st = statSync(targetPath);
	if (st.isFile()) {
		hash.update("FILE\0");
		hash.update(readFileSync(targetPath));
		hash.update("\0");
		return;
	}
	if (!st.isDirectory()) {
		hash.update("OTHER\0");
		return;
	}
	hash.update("DIR\0");
	const stack = [""];
	while (stack.length > 0) {
		const relDir = stack.pop();
		const fullDir = relDir ? path.join(targetPath, relDir) : targetPath;
		const entries = readdirSync(fullDir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name));
		const subdirs = [];
		for (const ent of entries) {
			const rel = relDir ? `${relDir}/${ent.name}` : ent.name;
			const full = path.join(fullDir, ent.name);
			if (ent.isDirectory()) {
				subdirs.push(rel);
			} else if (ent.isFile()) {
				hash.update(`F:${rel}\0`);
				hash.update(readFileSync(full));
				hash.update("\0");
			}
		}
		for (let i = subdirs.length - 1; i >= 0; i -= 1) {
			stack.push(subdirs[i]);
		}
	}
}

let cachedDefaultSourcesHash = null;

function hashSourcePaths(sourcePaths, targetPkgRoot = pkgRoot, targetRepoRoot = repoRoot) {
	if (!sourcePaths) {
		const isDefaultRoot = targetPkgRoot === pkgRoot && targetRepoRoot === repoRoot;
		if (isDefaultRoot && cachedDefaultSourcesHash !== null) {
			return cachedDefaultSourcesHash;
		}
		const h = createHash("sha256");
		for (const p of getDefaultSourcePaths(targetPkgRoot, targetRepoRoot)) {
			hashFileOrDir(h, p, path.relative(targetRepoRoot, p));
		}
		const digest = h.digest("hex");
		if (isDefaultRoot) cachedDefaultSourcesHash = digest;
		return digest;
	}
	const h = createHash("sha256");
	for (const p of [...sourcePaths].sort()) {
		hashFileOrDir(h, p, path.basename(p));
	}
	return h.digest("hex");
}

let cachedFixtureInstanceSections = null;

function readFixtureInstanceSections() {
	if (cachedFixtureInstanceSections !== null) return cachedFixtureInstanceSections;
	const fixtureInst = readFileSync(path.join(pkgRoot, "tests/fixture/instance.toml"), "utf8");
	const levelIdx = fixtureInst.indexOf("[framework.level_names.de]");
	const areasIdx = fixtureInst.indexOf("[framework.areas_en]");
	const portalIdx = fixtureInst.indexOf("[portal]");
	if (levelIdx === -1 || portalIdx === -1) {
		throw new Error("tests/fixture/instance.toml is missing [framework.level_names.de] or [portal]");
	}
	const frameworkLevels = fixtureInst.slice(levelIdx, areasIdx === -1 ? portalIdx : areasIdx).trimEnd();
	const portalSection = fixtureInst.slice(portalIdx).trimEnd();
	cachedFixtureInstanceSections = `${frameworkLevels}\n\n${portalSection}`;
	return cachedFixtureInstanceSections;
}

/**
 * For synthetic test fixtures (ARS starting with "99999") built through this
 * helper without a sibling `instance.toml` or explicit `HAUSHALT_INSTANCE_FILE`,
 * provide a matching fixture `instance.toml` carrying `[area]`, the framework
 * level names / department headings and `[portal]` so production
 * `loadPortalConfigSync` and `loadLevelConfig` stay strictly ARS-matched with
 * zero foreign-instance fallback.
 */
function attachSyntheticFixtureInstance(env) {
	if (!env.HAUSHALT_API_DIR || env.HAUSHALT_INSTANCE_FILE) return;
	const siblingInstance = path.join(path.dirname(env.HAUSHALT_API_DIR), "instance.toml");
	if (existsSync(siblingInstance)) return;

	let budgets;
	try {
		const raw = readFileSync(path.join(env.HAUSHALT_API_DIR, "v1/budget.json"), "utf8");
		budgets = JSON.parse(raw)?.budgets;
	} catch {
		return;
	}
	if (!Array.isArray(budgets) || budgets.length === 0) return;

	const requestedArs = env.HAUSHALT_ARS?.trim() || (budgets.length === 1 ? budgets[0]?.area?.ars?.trim() : null);
	if (!requestedArs || !/^99999\d{7}$/.test(requestedArs)) return;
	const matched = budgets.find((b) => b?.area?.ars?.trim() === requestedArs);
	if (!matched) return;

	const areaName =
		typeof matched.area?.name === "string" && matched.area.name.trim() ? matched.area.name.trim() : "Test";
	const instDir = path.join(realPkgRoot, ".astro/.fixture-instances");
	mkdirSync(instDir, { recursive: true });
	const instPath = path.join(instDir, `${requestedArs}.toml`);
	const content = `state = "SH"\nroot_levels = ["Gesamtbudget"]\n\n[area]\nars = "${requestedArs}"\nname = ${JSON.stringify(areaName)}\n\n${readFixtureInstanceSections()}\n`;
	if (!existsSync(instPath) || readFileSync(instPath, "utf8") !== content) {
		writeFileSync(instPath, content, "utf8");
	}
	env.HAUSHALT_INSTANCE_FILE = instPath;
}

function normalizeBuildEnv(apiDir, extraEnv = {}) {
	const env = { ...process.env, ASTRO_TELEMETRY_DISABLED: "1" };
	for (const key of CONTROLLED_ENV_KEYS) {
		delete env[key];
	}
	if (apiDir !== undefined && apiDir !== null) {
		env.HAUSHALT_API_DIR = apiDir;
	}
	for (const [key, val] of Object.entries(extraEnv)) {
		if (val === undefined || val === null) {
			delete env[key];
		} else {
			env[key] = String(val);
		}
	}
	attachSyntheticFixtureInstance(env);
	return env;
}

/**
 * Compute the content-addressed SHA-256 build key for a given API dir, extra
 * build env, and source tree.
 */
export function computeBuildCacheKey(
	apiDir,
	extraEnv = {},
	{ sourcePaths, pkgRoot: customPkgRoot = pkgRoot, repoRoot: customRepoRoot = repoRoot } = {},
) {
	const env = normalizeBuildEnv(apiDir, extraEnv);
	const hash = createHash("sha256");
	hash.update(`SCHEMA:${CACHE_SCHEMA_VERSION}\0`);
	hash.update(`SRC:${hashSourcePaths(sourcePaths, customPkgRoot, customRepoRoot)}\0`);

	for (const key of CONTROLLED_ENV_KEYS) {
		const val = env[key];
		hash.update(`ENV:${key}=${val === undefined ? "<unset>" : "set"}\0`);
		if (val === undefined) continue;
		if (DIR_ENV_KEYS.includes(key)) {
			hashFileOrDir(hash, val, `${key}:dir`);
			// Sibling manifest.json beside each API directory is read by src/lib/api/*.ts.
			const siblingManifest = path.join(path.dirname(val), "manifest.json");
			hashFileOrDir(hash, siblingManifest, `${key}:sibling-manifest`);
			if (key === "HAUSHALT_API_DIR") {
				// Sibling topics.toml and instance.toml beside HAUSHALT_API_DIR are read by src/lib/api/*.ts.
				const siblingTopics = path.join(path.dirname(val), "topics.toml");
				hashFileOrDir(hash, siblingTopics, `${key}:sibling-topics`);
				const siblingInstance = path.join(path.dirname(val), "instance.toml");
				hashFileOrDir(hash, siblingInstance, `${key}:sibling-instance`);
			}
		} else if (key === "HAUSHALT_TOPICS_FILE" || key === "HAUSHALT_INSTANCE_FILE") {
			hashFileOrDir(hash, val, `${key}:file`);
		} else {
			hash.update(`VAL:${val}\0`);
		}
	}

	// Include any non-standard extra env keys explicitly passed by the caller.
	for (const key of Object.keys(extraEnv).sort()) {
		if (CONTROLLED_ENV_KEYS.includes(key)) continue;
		const val = extraEnv[key];
		hash.update(`EXTRA:${key}=${val === undefined || val === null ? "<unset>" : String(val)}\0`);
	}

	return hash.digest("hex").slice(0, 32);
}

function resolvePathWithRealAncestor(targetPath) {
	const abs = path.resolve(targetPath);
	const tail = [];
	let cur = abs;
	while (!existsSync(cur)) {
		const parent = path.dirname(cur);
		if (parent === cur) break;
		tail.unshift(path.basename(cur));
		cur = parent;
	}
	const realBase = existsSync(cur) ? realpathSync(cur) : cur;
	return tail.length > 0 ? path.join(realBase, ...tail) : realBase;
}

function sweepDeadWorkDirs(workRoot) {
	try {
		for (const name of readdirSync(workRoot)) {
			const pid = Number.parseInt(name.split("-")[0], 10);
			if (!isPidAlive(pid)) {
				rmSync(path.join(workRoot, name), { recursive: true, force: true });
			}
		}
	} catch {}
}

const GEN_FIXTURE_SCRIPT = path.join(realPkgRoot, "scripts/gen-fixture-income.py");
const VENV_PYTHON = path.join(repoRoot, ".venv/bin/python");

/**
 * When a test passes `HAUSHALT_TOPICS_FILE` or places a sibling `topics.toml`
 * beside `HAUSHALT_API_DIR`, stage a copy of the API directory and generate
 * `v1/budget/{ars}/topics.json` with the real Python backend before invoking
 * Astro (the portal itself never reads `topics.toml`).
 */
function prepareTopicsStagedEnv(env) {
	const apiDir = env.HAUSHALT_API_DIR;
	if (!apiDir || !existsSync(apiDir)) return { env, cleanup: null, error: null };
	const explicitTopics = env.HAUSHALT_TOPICS_FILE?.trim();
	const siblingTopics = path.join(path.dirname(apiDir), "topics.toml");
	const topicsPath = explicitTopics || (existsSync(siblingTopics) ? siblingTopics : null);
	if (!topicsPath) return { env, cleanup: null, error: null };

	const workRoot = path.join(realPkgRoot, ".astro/.build-work");
	mkdirSync(workRoot, { recursive: true });
	const stageRoot = path.join(
		workRoot,
		`${process.pid}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}-topics`,
	);
	const stagedApi = path.join(stageRoot, "api");
	copyTreeReflink(apiDir, stagedApi);
	for (const sibling of ["manifest.json", "instance.toml"]) {
		const src = path.join(path.dirname(apiDir), sibling);
		if (existsSync(src)) {
			copyFileSync(src, path.join(stageRoot, sibling), fsConstants.COPYFILE_FICLONE);
		}
	}
	const pythonBin = existsSync(VENV_PYTHON) ? VENV_PYTHON : "python3";
	const genArgs = [GEN_FIXTURE_SCRIPT, "--topics-file", topicsPath];
	if (env.HAUSHALT_INSTANCE_FILE?.trim()) {
		genArgs.push("--instance-file", env.HAUSHALT_INSTANCE_FILE.trim());
	} else if (!existsSync(path.join(stageRoot, "instance.toml"))) {
		genArgs.push("--state", "SH");
	}
	genArgs.push(stagedApi);
	const genRes = spawnSync(pythonBin, genArgs, {
		cwd: repoRoot,
		encoding: "utf8",
	});
	if ((genRes.status ?? 1) !== 0) {
		rmSync(stageRoot, { recursive: true, force: true });
		return {
			env,
			cleanup: null,
			error: {
				status: genRes.status ?? 1,
				stdout: genRes.stdout ?? "",
				stderr: genRes.stderr ?? "",
			},
		};
	}
	const nextEnv = { ...env, HAUSHALT_API_DIR: stagedApi };
	delete nextEnv.HAUSHALT_TOPICS_FILE;
	return {
		env: nextEnv,
		cleanup: () => rmSync(stageRoot, { recursive: true, force: true }),
		error: null,
	};
}

/**
 * Run `astro build` with an `--outDir` guaranteed to lie strictly inside
 * `realPkgRoot`. Astro's `getOutDirWithinCwd` places `.prerender/` inside
 * `outDir` only when `outDir` starts with `process.cwd()`; otherwise it falls
 * back to `<cwd>/.astro/.prerender/`, where concurrent builds corrupt each
 * other (and cross-device renames fail with EXDEV).
 */
function runAstroBuildIsolated(rawEnv, targetOutDir) {
	const staged = prepareTopicsStagedEnv(rawEnv);
	if (staged.error) return staged.error;
	const env = staged.env;
	try {
		if (targetOutDir) {
			const resolvedTarget = resolvePathWithRealAncestor(targetOutDir);
			if (resolvedTarget.startsWith(realPkgRoot + path.sep)) {
				mkdirSync(path.dirname(resolvedTarget), { recursive: true });
				const relOut = path.relative(realPkgRoot, resolvedTarget);
				const res = spawnSync(astroBin, ["build", "--outDir", relOut], {
					cwd: realPkgRoot,
					env,
					encoding: "utf8",
				});
				return {
					status: res.status ?? 1,
					stdout: res.stdout ?? "",
					stderr: res.stderr ?? "",
				};
			}
		}

		const workRoot = path.join(realPkgRoot, ".astro/.build-work");
		mkdirSync(workRoot, { recursive: true });
		sweepDeadWorkDirs(workRoot);
		const workDir = path.join(workRoot, `${process.pid}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`);
		mkdirSync(workDir, { recursive: true });
		try {
			const relWork = path.relative(realPkgRoot, workDir);
			const res = spawnSync(astroBin, ["build", "--outDir", relWork], {
				cwd: realPkgRoot,
				env,
				encoding: "utf8",
			});
			const result = {
				status: res.status ?? 1,
				stdout: res.stdout ?? "",
				stderr: res.stderr ?? "",
			};
			if (result.status === 0 && targetOutDir) {
				rmSync(targetOutDir, { recursive: true, force: true });
				copyTreeReflink(workDir, targetOutDir);
			}
			return result;
		} finally {
			rmSync(workDir, { recursive: true, force: true });
		}
	} finally {
		staged.cleanup?.();
	}
}

/** Run an uncached Astro build directly (for expected-failure tests). */
export function runAstroBuildRaw(apiDir, outDir, extraEnv = {}) {
	const env = normalizeBuildEnv(apiDir, extraEnv);
	return runAstroBuildIsolated(env, outDir);
}

function readReadyEntry(entryRoot) {
	const readyPath = path.join(entryRoot, "ready.json");
	const distDir = path.join(entryRoot, "dist");
	if (!existsSync(readyPath) || !existsSync(distDir)) return null;
	try {
		const meta = JSON.parse(readFileSync(readyPath, "utf8"));
		if (meta && meta.status === 0) {
			return {
				distDir,
				key: meta.key,
				cached: true,
				status: 0,
				stdout: meta.stdout ?? "",
				stderr: meta.stderr ?? "",
			};
		}
	} catch {
		return null;
	}
	return null;
}

/** Whether the lock's owner is gone. An owner file half written counts by its age, not as abandoned. */
function isLockStale(lockDir) {
	const ownerPath = path.join(lockDir, "owner.json");
	try {
		const owner = JSON.parse(readFileSync(ownerPath, "utf8"));
		return !isPidAlive(owner.pid) || Date.now() - Number(owner.startedAt || 0) > LOCK_STALE_MS;
	} catch {
		try {
			return Date.now() - statSync(lockDir).mtimeMs > LOCK_NO_OWNER_STALE_MS;
		} catch {
			return false; // released meanwhile
		}
	}
}

/**
 * Remove a lock whose owner is gone. Only the holder of the sweep guard may do
 * so, and it judges the lock again: of two processes that saw the same stale
 * lock, the later one would otherwise remove the lock the first has just taken.
 */
function trySweepStaleLock(lockDir) {
	if (!isLockStale(lockDir)) return;
	const guard = `${lockDir}.sweep`;
	try {
		mkdirSync(guard);
	} catch {
		// Another process sweeps; a guard this old was left by one that crashed.
		try {
			if (Date.now() - statSync(guard).mtimeMs > LOCK_NO_OWNER_STALE_MS)
				rmSync(guard, { recursive: true, force: true });
		} catch {
			// Released meanwhile.
		}
		return;
	}
	try {
		if (isLockStale(lockDir)) rmSync(lockDir, { recursive: true, force: true });
	} finally {
		rmSync(guard, { recursive: true, force: true });
	}
}

function sweepDeadStagingDirs(cacheDir, key) {
	const prefix = `${key}.tmp-`;
	try {
		for (const name of readdirSync(cacheDir)) {
			if (!name.startsWith(prefix)) continue;
			const rest = name.slice(prefix.length);
			const pid = Number.parseInt(rest.split("-")[0], 10);
			if (!isPidAlive(pid)) {
				rmSync(path.join(cacheDir, name), { recursive: true, force: true });
			}
		}
	} catch {}
}

/** Mark an entry as used now, so that the sweep keeps it. */
function touchEntry(entryRoot) {
	const now = new Date();
	try {
		utimesSync(path.join(entryRoot, "ready.json"), now, now);
	} catch {}
}

/**
 * Delete entries unused for ENTRY_UNUSED_MS. Every source edit changes every
 * key, so without this the cache grows by a gigabyte per edited run.
 */
function sweepUnusedEntries(cacheDir) {
	const oldest = Date.now() - ENTRY_UNUSED_MS;
	for (const name of readdirSync(cacheDir)) {
		if (!/^[0-9a-f]{32}$/.test(name)) continue;
		const entryRoot = path.join(cacheDir, name);
		try {
			if (statSync(path.join(entryRoot, "ready.json")).mtimeMs < oldest) {
				rmSync(entryRoot, { recursive: true, force: true });
			}
		} catch {}
	}
}

function recordBuildEvent(kind, key) {
	const logPath = process.env.HAUSHALT_TEST_BUILD_LOG;
	if (!logPath) return;
	try {
		appendFileSync(logPath, `${kind}\t${key}\t${process.pid}\n`, "utf8");
	} catch {}
}

function defaultBuildRunner(env, outDir) {
	return runAstroBuildIsolated(env, outDir);
}

/**
 * Build the Astro site for `(apiDir, extraEnv)` or return the shared cached
 * `distDir` when an identical build already exists.
 *
 * Callers must treat the returned `distDir` as read-only and must not delete it.
 */
export function buildSiteCached(
	apiDir,
	extraEnv = {},
	{
		cacheDir = process.env.HAUSHALT_TEST_BUILD_CACHE || path.join(pkgRoot, ".astro/test-build-cache"),
		sourcePaths,
		buildRunner = defaultBuildRunner,
		allowFailure = false,
	} = {},
) {
	const resolvedCacheDir = path.resolve(cacheDir);
	const key = computeBuildCacheKey(apiDir, extraEnv, { sourcePaths });
	const entryRoot = path.join(resolvedCacheDir, key);

	// Fast path: already published and valid.
	const existing = readReadyEntry(entryRoot);
	if (existing) {
		touchEntry(entryRoot);
		recordBuildEvent("hit", key);
		return existing;
	}

	mkdirSync(resolvedCacheDir, { recursive: true });
	const lockDir = path.join(resolvedCacheDir, `${key}.lock`);
	const deadline = Date.now() + WAIT_TIMEOUT_MS;
	let acquired = false;

	while (!acquired) {
		const hit = readReadyEntry(entryRoot);
		if (hit) {
			recordBuildEvent("hit", key);
			return hit;
		}
		try {
			mkdirSync(lockDir);
			writeFileSync(
				path.join(lockDir, "owner.json"),
				JSON.stringify({ pid: process.pid, startedAt: Date.now() }),
				"utf8",
			);
			acquired = true;
		} catch (err) {
			if (!err || typeof err !== "object" || !("code" in err) || err.code !== "EEXIST") {
				throw err;
			}
			trySweepStaleLock(lockDir);
			if (Date.now() > deadline) {
				throw new Error(`Timed out waiting for build cache lock ${lockDir}`);
			}
			sleepMs(POLL_MS);
		}
	}

	const env = normalizeBuildEnv(apiDir, extraEnv);
	const stagingDir = path.join(
		resolvedCacheDir,
		`${key}.tmp-${process.pid}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
	);
	const stagingDist = path.join(stagingDir, "dist");

	try {
		// Re-check after acquiring lock in case the previous holder just published.
		const hitAfterLock = readReadyEntry(entryRoot);
		if (hitAfterLock) {
			recordBuildEvent("hit", key);
			return hitAfterLock;
		}

		sweepDeadStagingDirs(resolvedCacheDir, key);
		sweepUnusedEntries(resolvedCacheDir);
		mkdirSync(stagingDist, { recursive: true });

		const res = buildRunner(env, stagingDist);
		if (res.status !== 0) {
			rmSync(stagingDir, { recursive: true, force: true });
			recordBuildEvent("fail", key);
			if (allowFailure) {
				return {
					distDir: null,
					key,
					cached: false,
					status: res.status,
					stdout: res.stdout ?? "",
					stderr: res.stderr ?? "",
				};
			}
			assert.equal(res.status, 0, `astro build failed:\n${res.stdout}\n${res.stderr}`);
		}

		writeFileSync(
			path.join(stagingDir, "ready.json"),
			JSON.stringify({
				key,
				builtAt: new Date().toISOString(),
				pid: process.pid,
				status: 0,
				stdout: res.stdout ?? "",
				stderr: res.stderr ?? "",
			}),
			"utf8",
		);

		try {
			renameSync(stagingDir, entryRoot);
		} catch (err) {
			// If another process raced and published first, reuse the valid published entry.
			const raced = readReadyEntry(entryRoot);
			rmSync(stagingDir, { recursive: true, force: true });
			if (raced) {
				recordBuildEvent("hit", key);
				return raced;
			}
			throw err;
		}

		recordBuildEvent("build", key);
		return {
			distDir: path.join(entryRoot, "dist"),
			key,
			cached: false,
			status: 0,
			stdout: res.stdout ?? "",
			stderr: res.stderr ?? "",
		};
	} finally {
		rmSync(lockDir, { recursive: true, force: true });
	}
}

function copyTreeReflink(srcDir, dstDir) {
	mkdirSync(dstDir, { recursive: true });
	for (const ent of readdirSync(srcDir, { withFileTypes: true })) {
		const src = path.join(srcDir, ent.name);
		const dst = path.join(dstDir, ent.name);
		if (ent.isDirectory()) {
			copyTreeReflink(src, dst);
		} else if (ent.isFile()) {
			copyFileSync(src, dst, fsConstants.COPYFILE_FICLONE);
		}
	}
}

/**
 * Populate `outDir` from the shared build cache (building once on miss and
 * copying into `outDir` via reflink copy-on-write so callers can freely mutate
 * or delete `outDir` without affecting other tests).
 */
export function buildSiteToOutDir(apiDir, outDir, extraEnv = {}, options = {}) {
	if (apiDir === undefined || apiDir === null) {
		return runAstroBuildRaw(apiDir, outDir, extraEnv);
	}
	const res = buildSiteCached(apiDir, extraEnv, options);
	if (res.status === 0 && outDir && res.distDir) {
		rmSync(outDir, { recursive: true, force: true });
		copyTreeReflink(res.distDir, outDir);
	}
	return res;
}
