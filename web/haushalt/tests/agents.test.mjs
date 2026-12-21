// Verification for hh-web-agents (Requirements 1–5):
// 1. `/llms.txt`: frozen API prefix of each dataset with concrete fetchable example
//    URLs for every `x-frozen: true` endpoint (`budget.json`, `{ars}.json`,
//    `documents.json`, `accounts/{year}.json`, `plans/{year}.json`,
//    `plans/{year}/lenses/{lens}.json`, `plans/{year}/units/{slug}.json`), three
//    worked question-to-address examples (total, unit over the years, tax line),
//    population <-> budget join rule (31 December of the year before), links to
//    `/glossar/`, `/methode/`, `/daten/`, `/verlauf/aufgabe/`, directory and topic
//    pages, and licences — generated from the frozen answers at build time.
// 2. OpenAPI documents of `bevoelkerung` (`/bevoelkerung.openapi.yaml`) and
//    `finanzstatistik` (`/finanzstatistik.openapi.yaml`) published beside
//    `/openapi.yaml` and linked from `llms.txt`; each document's `servers` names
//    the active release's frozen prefix so paths resolve.
// 3. Machine-readable glossary (`/glossar.json`, both languages) and topics list
//    (`/themen.json`, with framework codes) linked from `llms.txt`.
// 4. Explain deviations (audit section 5, M13): `/statistik/` says in one sentence
//    why the two per-resident debt series differ (different population base);
//    `/methode/` explains rounding (sums of rounded rows).
// 5. Script `scripts/check-llms-urls.mjs` walks `/llms.txt` and fetches every URL
//    it names from the built fixture over HTTP; none is missing.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { access, cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import YAML from "yaml";
import astroConfig from "../astro.config.mjs";
import { startStaticServer, verifyLlmsUrls } from "../scripts/check-llms-urls.mjs";
import { glossaryTermIds } from "../src/i18n/routes.ts";
import { prepareFinanceStatsPageModel } from "../src/lib/finance-stats.ts";
import { buildGlossaryJson } from "../src/lib/machine-data.ts";
import * as openapi from "../src/lib/openapi.ts";

const { bindOpenApiFrozenServer, isOperationFrozen } = openapi;

const here = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(here, "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");
const astroCache = path.join(pkgRoot, ".astro");
const siteOrigin = new URL(astroConfig.site).origin;

const fixturePlainRoot = path.join(here, "fixture");
const fixtureAccountsRoot = path.join(here, "fixture-accounts");
const fixtureTaxesRoot = path.join(here, "fixture-taxes");
const popFixtureRoot = path.join(here, "fixture/population");
const statsFixtureRoot = path.join(here, "fixture/finanzstatistik");

function runAstroBuild(outDir, extraEnv) {
	const env = { ...process.env, ASTRO_TELEMETRY_DISABLED: "1", ...extraEnv };
	for (const key of ["BEVOELKERUNG_API_DIR", "FINANZSTATISTIK_API_DIR", "HAUSHALT_TOPICS_FILE"]) {
		if (!(key in extraEnv)) {
			delete env[key];
		}
	}
	const res = spawnSync(astroBin, ["build", "--outDir", outDir], {
		cwd: pkgRoot,
		env,
		encoding: "utf8",
	});
	assert.equal(res.status, 0, `astro build failed:\n${res.stdout}\n${res.stderr}`);
}

/**
 * Copy release files and frozen `api/` trees into `dist/daten/...` matching
 * `.github/workflows/haushalt.yml` so every URL in `llms.txt` can be fetched
 * from the built directory over HTTP.
 */
async function stageReleaseIntoDist(distDir, relTarget, releaseDir) {
	const targetDir = path.join(distDir, relTarget);
	await mkdir(targetDir, { recursive: true });
	await cp(path.join(releaseDir, "api"), path.join(targetDir, "api"), { recursive: true });
	const manifestRaw = await readFile(path.join(releaseDir, "manifest.json"), "utf8");
	await writeFile(path.join(targetDir, "manifest.json"), manifestRaw, "utf8");
	const manifest = JSON.parse(manifestRaw);
	for (const entry of manifest.files ?? []) {
		if (typeof entry.path !== "string" || entry.path.includes("/")) continue;
		const srcPath = path.join(releaseDir, entry.path);
		const dstPath = path.join(targetDir, entry.path);
		try {
			await cp(srcPath, dstPath);
		} catch {
			// Fixture manifests like fixture-accounts/manifest.json declare CSV/TXT names
			// without checking large generated files into git; stage a non-empty file stub.
			await writeFile(dstPath, `stub,${entry.path}\n`, "utf8");
		}
	}
}

test("Unit: bindOpenApiFrozenServer rewrites servers while preserving spec content", async () => {
	const specYaml = await readFile(path.join(repoRoot, "spec/api/bevoelkerung.openapi.yaml"), "utf8");
	const bound = bindOpenApiFrozenServer(
		specYaml,
		"https://haushalt.malenter.de/daten/bevoelkerung/2026-01-20.1/api",
		"2026-01-20.1",
	);
	const origDoc = YAML.parse(specYaml);
	const boundDoc = YAML.parse(bound);
	assert.equal(boundDoc.servers[0].url, "https://haushalt.malenter.de/daten/bevoelkerung/2026-01-20.1/api");
	assert.equal(boundDoc.servers[1].url, "/");
	const { servers: _os, ...origRest } = origDoc;
	const { servers: _bs, ...boundRest } = boundDoc;
	assert.deepEqual(boundRest, origRest);
});

test("Unit (hh-web-supp Req 10): isOperationFrozen handles true and when-supplemented", () => {
	assert.equal(isOperationFrozen(true), true);
	assert.equal(isOperationFrozen(true, { hasSupplements: false }), true);
	assert.equal(isOperationFrozen("when-supplemented", { hasSupplements: true }), true);
	assert.equal(isOperationFrozen("when-supplemented", { hasSupplements: false }), false);
	assert.equal(isOperationFrozen("when-supplemented"), false);
	assert.equal(isOperationFrozen(false, { hasSupplements: true }), false);
	assert.equal(isOperationFrozen(undefined, { hasSupplements: true }), false);
});

test("Unit (hh-web-supp review_2 F4): llms.txt and Data.astro derive when-supplemented endpoints from the OpenAPI spec", async () => {
	assert.equal(
		typeof openapi.resolveSupplementedFrozenPaths,
		"function",
		"openapi.ts must export resolveSupplementedFrozenPaths",
	);
	const specYaml = await readFile(path.join(repoRoot, "spec/api/haushalt.openapi.yaml"), "utf8");
	const syntheticSpec = specYaml.replace(
		"\ncomponents:\n",
		`\n  /v1/budget/{ars}/plans/{plan_year}/supplement-diff:\n    get:\n      operationId: getSupplementDiff\n      summary: Machine-readable diff of a supplemented plan.\n      x-frozen: when-supplemented\n      responses:\n        "200":\n          description: OK\n\ncomponents:\n`,
	);
	const none = openapi.resolveSupplementedFrozenPaths(syntheticSpec, {
		ars: "999990000000",
		planYear: 2025,
		lenses: ["task", "department"],
		hasSupplements: false,
	});
	assert.deepEqual(none, [], "unsupplemented plan year must resolve zero when-supplemented operations");

	const resolved = openapi.resolveSupplementedFrozenPaths(syntheticSpec, {
		ars: "999990000000",
		planYear: 2026,
		lenses: ["task", "department"],
		hasSupplements: true,
	});
	assert.deepEqual(
		resolved.map((entry) => entry.resolvedPath),
		[
			"/v1/budget/999990000000/plans/2026/original",
			"/v1/budget/999990000000/plans/2026/original/lenses/task",
			"/v1/budget/999990000000/plans/2026/original/lenses/department",
			"/v1/budget/999990000000/plans/2026/supplement-diff",
		],
		"a third x-frozen: when-supplemented operation in the spec must be emitted automatically",
	);
	const diffEntry = resolved.find((entry) => entry.operationId === "getSupplementDiff");
	assert.equal(diffEntry?.summary, "Machine-readable diff of a supplemented plan.");

	// Both llms.txt.ts and Data.astro must derive when-supplemented paths via openapi.ts rather than hard-coding them.
	const llmsSrc = await readFile(path.join(pkgRoot, "src/pages/llms.txt.ts"), "utf8");
	const dataSrc = await readFile(path.join(pkgRoot, "src/views/Data.astro"), "utf8");
	assert.match(llmsSrc, /resolveSupplementedFrozenPaths/, "llms.txt.ts must use resolveSupplementedFrozenPaths");
	assert.match(dataSrc, /resolveSupplementedFrozenPaths/, "Data.astro must use resolveSupplementedFrozenPaths");
});

test("Unit: buildGlossaryJson exports every glossary term in both German and English", () => {
	const doc = buildGlossaryJson(
		{ label: "2026-01-15.1", released_at: "2026-01-15T10:00:00Z", licence: "CC-BY-4.0" },
		new URL(siteOrigin),
	);
	assert.equal(doc.pages.de, `${siteOrigin}/glossar/`);
	assert.equal(doc.pages.en, `${siteOrigin}/en/glossary/`);
	assert.deepEqual(
		doc.terms.map((item) => item.id),
		[...glossaryTermIds],
		"glossar.json must cover every glossaryTermId in canonical order",
	);
	for (const term of doc.terms) {
		assert.ok(term.de.term.length > 0 && term.de.definition.length > 0, `DE term ${term.id}`);
		assert.ok(term.en.term.length > 0 && term.en.definition.length > 0, `EN term ${term.id}`);
		assert.equal(term.de.url, `${siteOrigin}/glossar/#${term.id}`);
		assert.equal(term.en.url, `${siteOrigin}/en/glossary/#${term.id}`);
	}
});

test("Unit (Req 4 / M13): prepareFinanceStatsPageModel emits perResidentDiffNote only when both per-resident debt series exist", async () => {
	const stats = JSON.parse(
		await readFile(path.join(statsFixtureRoot, "api/v1/finance-stats/999990000000.json"), "utf8"),
	);
	const pop = JSON.parse(await readFile(path.join(popFixtureRoot, "api/v1/population/999990000000.json"), "utf8"));

	const modelDe = prepareFinanceStatsPageModel(stats, pop, "de");
	const modelEn = prepareFinanceStatsPageModel(stats, pop, "en");
	assert.match(
		modelDe.debtChart?.perResidentDiffNote ?? "",
		/Einwohnerbasis|Einwohner/i,
		"DE debt table diff note must explain different population base",
	);
	assert.match(
		modelEn.debtChart?.perResidentDiffNote ?? "",
		/population base/i,
		"EN debt table diff note must explain different population base",
	);
	// Single-sentence check: no two sentences separated by ". ".
	assert.doesNotMatch(modelDe.debtChart?.perResidentDiffNote ?? "", /\.\s+\S/, "DE diff note must be one sentence");
	assert.doesNotMatch(modelEn.debtChart?.perResidentDiffNote ?? "", /\.\s+\S/, "EN diff note must be one sentence");

	const singleSeriesStats = {
		...stats,
		indicators: stats.indicators.filter((ind) => ind.code !== "wegweiser_debt_core_per_resident"),
	};
	const singleModel = prepareFinanceStatsPageModel(singleSeriesStats, pop, "de");
	assert.equal(
		singleModel.debtChart?.perResidentDiffNote,
		null,
		"diff note must be omitted when only one per-resident debt series exists",
	);
});

test("Reqs 1–5 (full build + HTTP URL walk): llms.txt, OpenAPI servers, glossar.json, themen.json, and deviation explanations", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "agents-full-"));
	try {
		const distDir = path.join(tmpRoot, "dist");
		const topicsFile = path.join(tmpRoot, "topics.toml");
		await writeFile(
			topicsFile,
			[
				"[[topics]]",
				'id = "verwaltung"',
				'name_de = "Verwaltung"',
				'name_en = "Administration"',
				'description_de = "Steuerung und Bürgerservice."',
				'description_en = "Management and citizen services."',
				'measure = "expenses"',
				'synonyms_de = ["Rathaus", "Bürgerbüro"]',
				'synonyms_en = ["town hall", "citizen office"]',
				'codes = ["1.1"]',
				"unit_names = []",
				"",
				"[[topics]]",
				'id = "schulen"',
				'name_de = "Schulen"',
				'name_en = "Schools"',
				'description_de = "Grundschulen und Schulverwaltung."',
				'description_en = "Primary schools and school administration."',
				'measure = "expenses"',
				'synonyms_de = ["Grundschule", "Bildung"]',
				'synonyms_en = ["primary school", "education"]',
				'codes = ["2.1"]',
				"unit_names = []",
				"",
			].join("\n"),
			"utf8",
		);

		runAstroBuild(distDir, {
			HAUSHALT_API_DIR: path.join(fixtureAccountsRoot, "api"),
			BEVOELKERUNG_API_DIR: path.join(popFixtureRoot, "api"),
			FINANZSTATISTIK_API_DIR: path.join(statsFixtureRoot, "api"),
			HAUSHALT_TOPICS_FILE: topicsFile,
		});

		const budgetLabel = JSON.parse(await readFile(path.join(fixtureAccountsRoot, "manifest.json"), "utf8")).release;
		const popLabel = JSON.parse(await readFile(path.join(popFixtureRoot, "manifest.json"), "utf8")).release;
		const fsLabel = JSON.parse(await readFile(path.join(statsFixtureRoot, "manifest.json"), "utf8")).release;

		// Stage release folders into dist/daten/... exactly as .github/workflows/haushalt.yml does.
		await stageReleaseIntoDist(distDir, `daten/${budgetLabel}`, fixtureAccountsRoot);
		await stageReleaseIntoDist(distDir, `daten/bevoelkerung/${popLabel}`, popFixtureRoot);
		await stageReleaseIntoDist(distDir, `daten/finanzstatistik/${fsLabel}`, statsFixtureRoot);

		// Requirement 5: walk llms.txt over HTTP and fetch EVERY URL it names; none may be missing.
		const report = await verifyLlmsUrls({ distDir, siteOrigin });
		assert.deepEqual(
			report.failures,
			[],
			`Every URL named in llms.txt must fetch HTTP 200 without errors:\n${report.failures.join("\n")}`,
		);
		assert.ok(
			report.checkedUrls.length >= 30,
			`Expected >= 30 internal URLs fetched from full llms.txt (got ${report.checkedUrls.length})`,
		);

		// Also run the standalone CLI script as a subprocess and confirm exit code 0.
		const cliRes = spawnSync(
			process.execPath,
			[path.join(pkgRoot, "scripts/check-llms-urls.mjs"), distDir, siteOrigin],
			{ cwd: pkgRoot, encoding: "utf8" },
		);
		assert.equal(cliRes.status, 0, `check-llms-urls.mjs CLI failed:\n${cliRes.stdout}\n${cliRes.stderr}`);

		const llms = report.llmsTxt;
		const ars = "999990000000";

		// Requirement 1: frozen API prefix of each dataset + full example URL for every x-frozen: true endpoint.
		assert.ok(llms.includes(`/daten/${budgetLabel}/api`), "llms.txt must name budget frozen API prefix");
		assert.ok(llms.includes(`/daten/bevoelkerung/${popLabel}/api`), "llms.txt must name population frozen API prefix");
		assert.ok(
			llms.includes(`/daten/finanzstatistik/${fsLabel}/api`),
			"llms.txt must name finance-stats frozen API prefix",
		);
		for (const expectedEndpoint of [
			`${siteOrigin}/daten/${budgetLabel}/api/v1/budget.json`,
			`${siteOrigin}/daten/${budgetLabel}/api/v1/budget/${ars}.json`,
			`${siteOrigin}/daten/${budgetLabel}/api/v1/budget/${ars}/documents.json`,
			`${siteOrigin}/daten/${budgetLabel}/api/v1/budget/${ars}/accounts/2025.json`,
			`${siteOrigin}/daten/${budgetLabel}/api/v1/budget/${ars}/plans/2026.json`,
			`${siteOrigin}/daten/${budgetLabel}/api/v1/budget/${ars}/plans/2026/lenses/task.json`,
			`${siteOrigin}/daten/${budgetLabel}/api/v1/budget/${ars}/plans/2026/units/`,
			`${siteOrigin}/daten/bevoelkerung/${popLabel}/api/v1/population.json`,
			`${siteOrigin}/daten/bevoelkerung/${popLabel}/api/v1/population/${ars}.json`,
			`${siteOrigin}/daten/finanzstatistik/${fsLabel}/api/v1/finance-stats.json`,
			`${siteOrigin}/daten/finanzstatistik/${fsLabel}/api/v1/finance-stats/${ars}.json`,
		]) {
			assert.ok(llms.includes(expectedEndpoint), `llms.txt must include frozen endpoint URL ${expectedEndpoint}`);
		}

		// Requirement 1: three worked examples (a total, a unit over the years, a tax line).
		assert.match(llms, /1\.\s+A total/i, "llms.txt must include worked example 1 (a total)");
		assert.match(llms, /2\.\s+A unit/i, "llms.txt must include worked example 2 (a unit over the years)");
		assert.match(llms, /3\.\s+A single tax/i, "llms.txt must include worked example 3 (a tax line)");
		assert.match(llms, /6\.1\.1/, "worked example 3 must mention general finance code 6.1.1");

		// Requirement 1: population <-> budget join rule (31 December of the year before).
		assert.match(llms, /31 December of the year before/i, "llms.txt must state the 31 December join rule");

		// Requirement 1 & 3: links to /glossar/, /methode/, /daten/, /verlauf/aufgabe/, directory, topics, glossar.json, themen.json, licences.
		for (const expectedLink of [
			`${siteOrigin}/glossar/`,
			`${siteOrigin}/en/glossary/`,
			`${siteOrigin}/glossar.json`,
			`${siteOrigin}/methode/`,
			`${siteOrigin}/en/method/`,
			`${siteOrigin}/daten/`,
			`${siteOrigin}/en/data/`,
			`${siteOrigin}/verlauf/aufgabe/`,
			`${siteOrigin}/en/trend/task/`,
			`${siteOrigin}/2026/verzeichnis/`,
			`${siteOrigin}/en/2026/index/`,
			`${siteOrigin}/themen.json`,
			`${siteOrigin}/2026/themen/verwaltung/`,
			`${siteOrigin}/en/2026/topics/verwaltung/`,
			`${siteOrigin}/2026/themen/schulen/`,
			`${siteOrigin}/en/2026/topics/schulen/`,
			`${siteOrigin}/openapi.yaml`,
			`${siteOrigin}/bevoelkerung.openapi.yaml`,
			`${siteOrigin}/finanzstatistik.openapi.yaml`,
		]) {
			assert.ok(llms.includes(expectedLink), `llms.txt must link ${expectedLink}`);
		}
		assert.match(llms, /MIT/, "llms.txt must state code licence MIT");
		assert.match(llms, /CC-BY-4\.0/, "llms.txt must state budget data licence");
		assert.match(llms, /DL-DE-BY-2\.0/, "llms.txt must state population/finance-stats data licence");

		// Requirement 2 & 3 over HTTP: resolve every x-frozen: true path from every published OpenAPI spec,
		// and validate /glossar.json & /themen.json + every page URL inside them.
		const srv = await startStaticServer(distDir);
		try {
			const openApiSpecs = [
				{
					route: "/openapi.yaml",
					repoFile: "spec/api/haushalt.openapi.yaml",
					expectedServer: `${siteOrigin}/daten/${budgetLabel}/api`,
					params: { ars, fiscal_year: "2025", plan_year: "2026", lens: "task", slug: "produktbudget-11101" },
				},
				{
					route: "/bevoelkerung.openapi.yaml",
					repoFile: "spec/api/bevoelkerung.openapi.yaml",
					expectedServer: `${siteOrigin}/daten/bevoelkerung/${popLabel}/api`,
					params: { ars },
				},
				{
					route: "/finanzstatistik.openapi.yaml",
					repoFile: "spec/api/finanzstatistik.openapi.yaml",
					expectedServer: `${siteOrigin}/daten/finanzstatistik/${fsLabel}/api`,
					params: { ars },
				},
			];

			for (const specCfg of openApiSpecs) {
				const res = await fetch(`${srv.baseUrl}${specCfg.route}`);
				assert.equal(res.status, 200, `${specCfg.route} must return HTTP 200`);
				const doc = YAML.parse(await res.text());
				const repoDoc = YAML.parse(await readFile(path.join(repoRoot, specCfg.repoFile), "utf8"));
				assert.equal(doc.servers?.[0]?.url, specCfg.expectedServer, `${specCfg.route} servers[0].url`);
				const { servers: _ds, ...docRest } = doc;
				const { servers: _rs, ...repoRest } = repoDoc;
				assert.deepEqual(docRest, repoRest, `${specCfg.route} must match ${specCfg.repoFile} outside servers`);

				const serverPrefixPath = new URL(doc.servers[0].url).pathname;
				for (const [apiPath, pathItem] of Object.entries(doc.paths ?? {})) {
					if (!isOperationFrozen(pathItem?.get?.["x-frozen"], { hasSupplements: false })) continue;
					const resolvedApiPath = apiPath.replace(/\{([^}]+)\}/g, (_, key) => {
						assert.ok(key in specCfg.params, `Missing sample param "${key}" for ${specCfg.route} ${apiPath}`);
						return specCfg.params[key];
					});
					const frozenPath = `${serverPrefixPath}${resolvedApiPath}.json`;
					const answerRes = await fetch(`${srv.baseUrl}${frozenPath}`);
					assert.equal(
						answerRes.status,
						200,
						`${specCfg.route}: servers[0].url + ${apiPath} + .json -> ${frozenPath} must return HTTP 200`,
					);
					const answerJson = await answerRes.json();
					assert.ok(answerJson && typeof answerJson === "object", `${frozenPath} must return JSON object`);
				}
			}

			// Verify /glossar.json over HTTP and fetch every linked page.
			const glossRes = await fetch(`${srv.baseUrl}/glossar.json`);
			assert.equal(glossRes.status, 200, "/glossar.json must return HTTP 200");
			const glossDoc = await glossRes.json();
			assert.equal(glossDoc.release.label, budgetLabel);
			assert.equal(glossDoc.terms.length, glossaryTermIds.length);
			for (const pageUrl of [glossDoc.pages.de, glossDoc.pages.en]) {
				const p = new URL(pageUrl).pathname;
				const pageRes = await fetch(`${srv.baseUrl}${p}`);
				assert.equal(pageRes.status, 200, `glossar.json page ${pageUrl} must return HTTP 200`);
			}

			// Verify /themen.json over HTTP and fetch every linked topic page.
			const themenRes = await fetch(`${srv.baseUrl}/themen.json`);
			assert.equal(themenRes.status, 200, "/themen.json must return HTTP 200");
			const themenDoc = await themenRes.json();
			assert.equal(themenDoc.release.label, budgetLabel);
			assert.equal(themenDoc.area.ars, ars);
			assert.equal(themenDoc.topics.length, 2);
			const adminTopic = themenDoc.topics.find((item) => item.id === "verwaltung");
			assert.ok(adminTopic, "themen.json must include verwaltung topic");
			assert.deepEqual(adminTopic.codes, ["1.1"]);
			assert.ok(adminTopic.pages.length >= 1, "verwaltung topic must have matching year pages");
			for (const topic of themenDoc.topics) {
				for (const page of topic.pages) {
					for (const rawPageUrl of [page.de, page.en]) {
						const p = new URL(rawPageUrl).pathname;
						const pageRes = await fetch(`${srv.baseUrl}${p}`);
						assert.equal(pageRes.status, 200, `themen.json page ${rawPageUrl} must return HTTP 200`);
					}
				}
			}
		} finally {
			await srv.close();
		}

		// Requirement 4: /statistik/ & /en/statistics/ (M13) and /methode/ & /en/method/ (rounding).
		for (const [locale, statsRoute] of [
			["de", "statistik/index.html"],
			["en", "en/statistics/index.html"],
		]) {
			const html = await readFile(path.join(distDir, statsRoute), "utf8");
			const tableBlock = html.match(/<details\b[^>]*data-debt-table-details[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "";
			assert.match(
				tableBlock,
				/data-debt-series-diff-note/,
				`${statsRoute}: debt table must include one-sentence note explaining why the two per-resident debt series differ`,
			);
			assert.match(
				tableBlock,
				locale === "de" ? /Einwohnerbasis/i : /population base/i,
				`${statsRoute}: debt table note must name different population base`,
			);
		}

		for (const [locale, methodRoute] of [
			["de", "methode/index.html"],
			["en", "en/method/index.html"],
		]) {
			const html = await readFile(path.join(distDir, methodRoute), "utf8");
			const roundingSec =
				html.match(/<section\b[^>]*data-method-section="rounding"[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
			assert.ok(roundingSec.length > 0, `${methodRoute}: must include a rounding explanation section`);
			assert.match(
				roundingSec,
				locale === "de" ? /gerundeter Zeilen[\s\S]*Gesamtsumme/i : /rounded rows[\s\S]*printed total/i,
				`${methodRoute}: rounding section must explain sums of individually rounded rows vs printed totals`,
			);
		}

		// Data pages link population and finance-statistics OpenAPI documents when those datasets exist.
		for (const dataRoute of ["daten/index.html", "en/data/index.html"]) {
			const html = await readFile(path.join(distDir, dataRoute), "utf8");
			assert.match(html, /href="\/bevoelkerung\.openapi\.yaml"/, `${dataRoute}: must link /bevoelkerung.openapi.yaml`);
			assert.match(
				html,
				/href="\/finanzstatistik\.openapi\.yaml"/,
				`${dataRoute}: must link /finanzstatistik.openapi.yaml`,
			);
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("Req 1 & 2 (minimal & taxes fixtures): optional OpenAPI docs omitted when unset, tax example picks 6.1.1 unit, and every llms.txt URL fetches 200", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "agents-taxes-"));
	try {
		const distDir = path.join(tmpRoot, "dist");
		runAstroBuild(distDir, {
			HAUSHALT_API_DIR: path.join(fixtureTaxesRoot, "api"),
		});

		const taxLabel = JSON.parse(await readFile(path.join(fixtureTaxesRoot, "manifest.json"), "utf8")).release;
		await stageReleaseIntoDist(distDir, `daten/${taxLabel}`, fixtureTaxesRoot);

		// Optional OpenAPI specs must not be emitted when population / finance-stats are unset.
		await assert.rejects(access(path.join(distDir, "bevoelkerung.openapi.yaml")));
		await assert.rejects(access(path.join(distDir, "finanzstatistik.openapi.yaml")));

		// /themen.json still exists with an empty topics array when no topics.toml is configured.
		const themenDoc = JSON.parse(await readFile(path.join(distDir, "themen.json"), "utf8"));
		assert.deepEqual(themenDoc.topics, []);

		// Walk every URL in llms.txt over HTTP.
		const report = await verifyLlmsUrls({ distDir, siteOrigin });
		assert.deepEqual(report.failures, [], `Minimal/taxes llms.txt failures:\n${report.failures.join("\n")}`);

		// Worked example 3 must point directly at the 6.1.1 tax unit in fixture-taxes.
		assert.ok(
			report.llmsTxt.includes(
				`/daten/${taxLabel}/api/v1/budget/999990000000/plans/2026/units/produktbudget-61100.json`,
			),
			"Worked example 3 should pick the 6.1.1 general-finance unit when present",
		);
		assert.equal(report.llmsTxt.includes("/bevoelkerung.openapi.yaml"), false);
		assert.equal(report.llmsTxt.includes("/finanzstatistik.openapi.yaml"), false);
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("hh-web-supp Req 7 & 10 (supplemented fixture): llms.txt lists supplement pages & frozen original answers, and every x-frozen: when-supplemented path resolves HTTP 200", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "agents-supp-"));
	try {
		const distDir = path.join(tmpRoot, "dist");
		runAstroBuild(distDir, {
			HAUSHALT_API_DIR: path.join(fixturePlainRoot, "api"),
		});

		const budgetLabel = JSON.parse(await readFile(path.join(fixturePlainRoot, "manifest.json"), "utf8")).release;
		await stageReleaseIntoDist(distDir, `daten/${budgetLabel}`, fixturePlainRoot);

		// Walk every URL in llms.txt over HTTP — includes /2026/nachtrag/, /en/2026/supplement/,
		// plans/2026/original.json, and plans/2026/original/lenses/{task,department}.json.
		const report = await verifyLlmsUrls({ distDir, siteOrigin });
		assert.deepEqual(report.failures, [], `Supplemented llms.txt failures:\n${report.failures.join("\n")}`);

		const llms = report.llmsTxt;
		const ars = "999990000000";
		assert.match(llms, /figures in force/i, "llms.txt must state that answers carry figures in force");
		for (const expected of [
			`${siteOrigin}/2026/nachtrag/`,
			`${siteOrigin}/en/2026/supplement/`,
			`${siteOrigin}/daten/${budgetLabel}/api/v1/budget/${ars}/plans/2026/original.json`,
			`${siteOrigin}/daten/${budgetLabel}/api/v1/budget/${ars}/plans/2026/original/lenses/task.json`,
			`${siteOrigin}/daten/${budgetLabel}/api/v1/budget/${ars}/plans/2026/original/lenses/department.json`,
		]) {
			assert.ok(llms.includes(expected), `llms.txt must list ${expected} for supplemented plan year 2026`);
		}
		// Plan year 2025 has no supplement: must NOT advertise original answers or /2025/nachtrag/.
		assert.equal(llms.includes("/2025/nachtrag/"), false);
		assert.equal(llms.includes("/plans/2025/original.json"), false);

		// Verify every x-frozen: true AND x-frozen: when-supplemented path resolves HTTP 200 for 2026,
		// and that /glossar.json carries the new "nachtragshaushalt" term in DE and EN.
		const srv = await startStaticServer(distDir);
		try {
			const openApiRes = await fetch(`${srv.baseUrl}/openapi.yaml`);
			assert.equal(openApiRes.status, 200);
			const doc = YAML.parse(await openApiRes.text());
			const serverPrefixPath = new URL(doc.servers[0].url).pathname;
			const params = { ars, plan_year: "2026", lens: "task", slug: "produktbudget-11101" };
			let checkedWhenSupplemented = 0;

			for (const [apiPath, pathItem] of Object.entries(doc.paths ?? {})) {
				const xFrozen = pathItem?.get?.["x-frozen"];
				if (!isOperationFrozen(xFrozen, { hasSupplements: true })) continue;
				if (apiPath.includes("{fiscal_year}")) continue; // plain fixture has no annual accounts
				if (xFrozen === "when-supplemented") checkedWhenSupplemented += 1;
				const resolvedApiPath = apiPath.replace(/\{([^}]+)\}/g, (_, key) => params[key]);
				const frozenPath = `${serverPrefixPath}${resolvedApiPath}.json`;
				const answerRes = await fetch(`${srv.baseUrl}${frozenPath}`);
				assert.equal(
					answerRes.status,
					200,
					`OpenAPI x-frozen (${String(xFrozen)}) path ${frozenPath} must return HTTP 200`,
				);
			}
			assert.equal(checkedWhenSupplemented, 2, "Must verify both getOriginalPlan and getOriginalLens");

			const glossRes = await fetch(`${srv.baseUrl}/glossar.json`);
			assert.equal(glossRes.status, 200);
			const glossDoc = await glossRes.json();
			const suppTerm = glossDoc.terms.find((item) => item.id === "nachtragshaushalt");
			assert.ok(suppTerm, "/glossar.json must include nachtragshaushalt term");
			assert.match(suppTerm.de.term, /Nachtragshaushalt/i);
			assert.match(suppTerm.en.term, /Supplementary budget/i);
		} finally {
			await srv.close();
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("Docs: docs/ideas/haushalt-portal.md documents machine discovery endpoints and deviation notes", async () => {
	const doc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	for (const needle of [
		"/bevoelkerung.openapi.yaml",
		"/finanzstatistik.openapi.yaml",
		"/glossar.json",
		"/themen.json",
		"31 December of the year before",
		"different population bases",
		"individually rounded whole-euro rows",
	]) {
		assert.ok(doc.includes(needle), `docs/ideas/haushalt-portal.md must document "${needle}"`);
	}
});
