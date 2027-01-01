// Shared isolated Astro build runner for portal test suites.

import { spawnSync } from "node:child_process";
import {
	copyFileSync,
	existsSync,
	constants as fsConstants,
	mkdirSync,
	readdirSync,
	realpathSync,
	rmSync,
} from "node:fs";
import path from "node:path";

/** Return true when `pid` is a currently live OS process. */
export function isPidAlive(pid) {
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
