// Content-addressed, multi-process-safe, crash-safe cache for Astro site builds
// under web/haushalt/tests/, delegating shared cache & isolation mechanics to
// web-shared/testing/build.

import { spawnSync } from "node:child_process";
import {
	copyFileSync,
	existsSync,
	constants as fsConstants,
	mkdirSync,
	readFileSync,
	realpathSync,
	rmSync,
	writeFileSync,
} from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { copyTreeReflink, createBuildCache } from "web-shared/testing/build";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
export const pkgRoot = path.resolve(__dirname, "../..");
const realPkgRoot = realpathSync(pkgRoot);
export const repoRoot = path.resolve(pkgRoot, "../..");
export const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");

const CONTROLLED_ENV_KEYS = [
	"HAUSHALT_API_DIR",
	"HAUSHALT_ARS",
	"BEVOELKERUNG_API_DIR",
	"FINANZSTATISTIK_API_DIR",
	"HAUSHALT_TOPICS_FILE",
	"HAUSHALT_INSTANCE_FILE",
];

const DIR_ENV_KEYS = ["HAUSHALT_API_DIR", "BEVOELKERUNG_API_DIR", "FINANZSTATISTIK_API_DIR"];
const FILE_ENV_KEYS = ["HAUSHALT_TOPICS_FILE", "HAUSHALT_INSTANCE_FILE"];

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

const cache = createBuildCache({
	pkgRoot,
	repoRoot,
	astroBin,
	primaryApiEnvVar: "HAUSHALT_API_DIR",
	controlledEnvKeys: CONTROLLED_ENV_KEYS,
	dirEnvKeys: DIR_ENV_KEYS,
	fileEnvKeys: FILE_ENV_KEYS,
	siblingFilesByDirKey: {
		HAUSHALT_API_DIR: ["manifest.json", "topics.toml", "instance.toml"],
		BEVOELKERUNG_API_DIR: ["manifest.json"],
		FINANZSTATISTIK_API_DIR: ["manifest.json"],
	},
	getDefaultSourcePaths,
	cacheDirEnvVar: "HAUSHALT_TEST_BUILD_CACHE",
	buildLogEnvVar: "HAUSHALT_TEST_BUILD_LOG",
	prepareEnv: attachSyntheticFixtureInstance,
	stageEnv: prepareTopicsStagedEnv,
});

export const { computeBuildCacheKey, runAstroBuildRaw, buildSiteCached, buildSiteToOutDir } = cache;
