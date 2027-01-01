// Integration-tier (`test:built`) check verifying that `web/_shared` runs
// `astro check` and catches type errors planted in shared `.astro` components.
// Lives under tests/built/ so `test:unit` stays well under a second.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cp, mkdtemp, readFile, rm, symlink, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

test("web/_shared check script runs astro check and catches type errors in shared .astro components", async () => {
	const pkg = JSON.parse(await readFile(path.join(pkgRoot, "package.json"), "utf8"));
	assert.match(pkg.scripts?.check ?? "", /\bastro check\b/, "web/_shared check must run astro check");
	assert.ok(pkg.devDependencies?.["@astrojs/check"], "web/_shared devDependencies must declare @astrojs/check");

	const tmpDir = await mkdtemp(path.join(os.tmpdir(), "web-shared-astro-check-"));
	try {
		await cp(path.join(pkgRoot, "src"), path.join(tmpDir, "src"), { recursive: true });
		await cp(path.join(pkgRoot, "tsconfig.json"), path.join(tmpDir, "tsconfig.json"));
		await cp(path.join(pkgRoot, "package.json"), path.join(tmpDir, "package.json"));
		await symlink(path.join(pkgRoot, "node_modules"), path.join(tmpDir, "node_modules"));

		const trailPath = path.join(tmpDir, "src/components/Trail.astro");
		const trailSrc = await readFile(trailPath, "utf8");
		const injected = trailSrc.replace(
			"---\n",
			'---\nconst plantedTypeError: number = "not a number";\nvoid plantedTypeError;\n',
		);
		assert.notEqual(injected, trailSrc, "Trail.astro must have frontmatter fence");
		await writeFile(trailPath, injected, "utf8");

		const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");
		const run = spawnSync(astroBin, ["check", "--root", tmpDir], {
			cwd: tmpDir,
			encoding: "utf8",
			env: { ...process.env, ASTRO_TELEMETRY_DISABLED: "1" },
		});
		const combined = `${run.stdout ?? ""}\n${run.stderr ?? ""}`;
		assert.notEqual(run.status, 0, "astro check must fail on a planted type error in Trail.astro");
		assert.match(combined, /Trail\.astro/, `expected Trail.astro diagnostic, got:\n${combined}`);
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});
