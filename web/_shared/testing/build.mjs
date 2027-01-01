// Shared isolated Astro build runner and content-addressed, multi-process-safe
// build cache for portal test suites.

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

const CACHE_SCHEMA_VERSION = "v2";
/** An entry nobody read for this long belongs to sources that are gone. */
const ENTRY_UNUSED_MS = 2 * 24 * 60 * 60 * 1000;
const LOCK_STALE_MS = 180_000;
const LOCK_NO_OWNER_STALE_MS = 5_000;
const POLL_MS = 100;
const WAIT_TIMEOUT_MS = 240_000;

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

/** Recursively copy a directory tree using copy-on-write reflinks when supported. */
export function copyTreeReflink(srcDir, dstDir) {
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

/** Resolve `targetPath` through the deepest existing ancestor's `realpathSync`. */
export function resolvePathWithRealAncestor(targetPath) {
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

/**
 * Run `astro build` with an `--outDir` guaranteed to lie strictly inside
 * `realPkgRoot`. Astro's `getOutDirWithinCwd` places `.prerender/` inside
 * `outDir` only when `outDir` starts with `process.cwd()`; otherwise it falls
 * back to `<cwd>/.astro/.prerender/`, where concurrent builds corrupt each
 * other (and cross-device renames fail with EXDEV).
 */
export function runAstroBuildIsolated({ pkgRoot, astroBin, env, outDir }) {
	const realPkgRoot = realpathSync(pkgRoot);
	const bin = astroBin ?? path.join(realPkgRoot, "node_modules/.bin/astro");

	if (outDir) {
		const resolvedTarget = resolvePathWithRealAncestor(outDir);
		if (resolvedTarget.startsWith(realPkgRoot + path.sep)) {
			mkdirSync(path.dirname(resolvedTarget), { recursive: true });
			const relOut = path.relative(realPkgRoot, resolvedTarget);
			const res = spawnSync(bin, ["build", "--outDir", relOut], {
				cwd: realPkgRoot,
				env,
				encoding: "utf8",
			});
			return {
				status: res.status ?? 1,
				stdout: res.stdout ?? "",
				stderr: res.stderr ?? "",
				distDir: outDir,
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
		const res = spawnSync(bin, ["build", "--outDir", relWork], {
			cwd: realPkgRoot,
			env,
			encoding: "utf8",
		});
		const result = {
			status: res.status ?? 1,
			stdout: res.stdout ?? "",
			stderr: res.stderr ?? "",
			distDir: outDir,
		};
		if (result.status === 0 && outDir) {
			rmSync(outDir, { recursive: true, force: true });
			copyTreeReflink(workDir, outDir);
		}
		return result;
	} finally {
		rmSync(workDir, { recursive: true, force: true });
	}
}

/** Shared source inputs that invalidate every portal's build cache when changed. */
export function defaultSharedSourcePaths(repoRoot) {
	return [
		path.join(repoRoot, "web/_shared/src"),
		path.join(repoRoot, "web/_shared/scripts"),
		path.join(repoRoot, "web/_shared/package.json"),
		path.join(repoRoot, "web/pnpm-lock.yaml"),
	];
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

function isLockStale(lockDir) {
	const ownerPath = path.join(lockDir, "owner.json");
	try {
		const owner = JSON.parse(readFileSync(ownerPath, "utf8"));
		return !isPidAlive(owner.pid) || Date.now() - Number(owner.startedAt || 0) > LOCK_STALE_MS;
	} catch {
		try {
			return Date.now() - statSync(lockDir).mtimeMs > LOCK_NO_OWNER_STALE_MS;
		} catch {
			return false;
		}
	}
}

function trySweepStaleLock(lockDir) {
	if (!isLockStale(lockDir)) return;
	const guard = `${lockDir}.sweep`;
	try {
		mkdirSync(guard);
	} catch {
		try {
			if (Date.now() - statSync(guard).mtimeMs > LOCK_NO_OWNER_STALE_MS) {
				rmSync(guard, { recursive: true, force: true });
			}
		} catch {}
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

function touchEntry(entryRoot) {
	const now = new Date();
	try {
		utimesSync(path.join(entryRoot, "ready.json"), now, now);
	} catch {}
}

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

/**
 * Create a content-addressed, multi-process-safe, crash-safe Astro build cache
 * configured for one portal package. All portal-specific env keys, extra source
 * paths and staging hooks are supplied as parameters.
 */
export function createBuildCache({
	pkgRoot,
	repoRoot,
	astroBin = path.join(pkgRoot, "node_modules/.bin/astro"),
	primaryApiEnvVar,
	controlledEnvKeys,
	dirEnvKeys = [primaryApiEnvVar],
	fileEnvKeys = [],
	siblingFilesByDirKey = {},
	getDefaultSourcePaths,
	cacheDirEnvVar,
	buildLogEnvVar,
	prepareEnv,
	stageEnv,
}) {
	let cachedDefaultSourcesHash = null;

	function hashSourcePaths(sourcePaths, targetPkgRoot = pkgRoot, targetRepoRoot = repoRoot) {
		if (!sourcePaths) {
			const isDefaultRoot = targetPkgRoot === pkgRoot && targetRepoRoot === repoRoot;
			if (isDefaultRoot && cachedDefaultSourcesHash !== null) {
				return cachedDefaultSourcesHash;
			}
			const h = createHash("sha256");
			const paths = [
				...getDefaultSourcePaths(targetPkgRoot, targetRepoRoot),
				...defaultSharedSourcePaths(targetRepoRoot),
			];
			const unique = [...new Set(paths)];
			for (const p of unique) {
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

	function normalizeBuildEnv(apiDir, extraEnv = {}) {
		const env = { ...process.env, ASTRO_TELEMETRY_DISABLED: "1" };
		for (const key of controlledEnvKeys) {
			delete env[key];
		}
		if (apiDir !== undefined && apiDir !== null && primaryApiEnvVar) {
			env[primaryApiEnvVar] = apiDir;
		}
		for (const [key, val] of Object.entries(extraEnv)) {
			if (val === undefined || val === null) {
				delete env[key];
			} else {
				env[key] = String(val);
			}
		}
		if (typeof prepareEnv === "function") {
			prepareEnv(env);
		}
		return env;
	}

	function computeBuildCacheKey(
		apiDir,
		extraEnv = {},
		{ sourcePaths, pkgRoot: customPkgRoot = pkgRoot, repoRoot: customRepoRoot = repoRoot } = {},
	) {
		const env = normalizeBuildEnv(apiDir, extraEnv);
		const hash = createHash("sha256");
		hash.update(`SCHEMA:${CACHE_SCHEMA_VERSION}\0`);
		hash.update(`SRC:${hashSourcePaths(sourcePaths, customPkgRoot, customRepoRoot)}\0`);

		for (const key of controlledEnvKeys) {
			const val = env[key];
			hash.update(`ENV:${key}=${val === undefined ? "<unset>" : "set"}\0`);
			if (val === undefined) continue;
			if (dirEnvKeys.includes(key)) {
				hashFileOrDir(hash, val, `${key}:dir`);
				const siblings = siblingFilesByDirKey[key] ?? ["manifest.json"];
				for (const sibling of siblings) {
					hashFileOrDir(hash, path.join(path.dirname(val), sibling), `${key}:sibling-${sibling}`);
				}
			} else if (fileEnvKeys.includes(key)) {
				hashFileOrDir(hash, val, `${key}:file`);
			} else {
				hash.update(`VAL:${val}\0`);
			}
		}

		for (const key of Object.keys(extraEnv).sort()) {
			if (controlledEnvKeys.includes(key)) continue;
			const val = extraEnv[key];
			hash.update(`EXTRA:${key}=${val === undefined || val === null ? "<unset>" : String(val)}\0`);
		}

		return hash.digest("hex").slice(0, 32);
	}

	function recordBuildEvent(kind, key) {
		if (!buildLogEnvVar) return;
		const logPath = process.env[buildLogEnvVar];
		if (!logPath) return;
		try {
			appendFileSync(logPath, `${kind}\t${key}\t${process.pid}\n`, "utf8");
		} catch {}
	}

	function defaultBuildRunner(rawEnv, outDir) {
		const staged = typeof stageEnv === "function" ? stageEnv(rawEnv) : { env: rawEnv, cleanup: null, error: null };
		if (staged.error) return staged.error;
		try {
			return runAstroBuildIsolated({ pkgRoot, astroBin, env: staged.env, outDir });
		} finally {
			staged.cleanup?.();
		}
	}

	function runAstroBuildRaw(apiDir, outDir, extraEnv = {}) {
		const env = normalizeBuildEnv(apiDir, extraEnv);
		return defaultBuildRunner(env, outDir);
	}

	function buildSiteCached(
		apiDir,
		extraEnv = {},
		{
			cacheDir = (cacheDirEnvVar && process.env[cacheDirEnvVar]) || path.join(pkgRoot, ".astro/test-build-cache"),
			sourcePaths,
			buildRunner = defaultBuildRunner,
			allowFailure = false,
		} = {},
	) {
		const resolvedCacheDir = path.resolve(cacheDir);
		const key = computeBuildCacheKey(apiDir, extraEnv, { sourcePaths });
		const entryRoot = path.join(resolvedCacheDir, key);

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

	function buildSiteToOutDir(apiDir, outDir, extraEnv = {}, options = {}) {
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

	return {
		computeBuildCacheKey,
		runAstroBuildRaw,
		buildSiteCached,
		buildSiteToOutDir,
	};
}
