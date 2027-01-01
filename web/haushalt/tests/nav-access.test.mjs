import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { realpathSync } from "node:fs";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { parseInstanceArs } from "web-shared/portal-config";
import { loadAxeCoreSource } from "web-shared/testing/axe";
import { copy } from "../src/copy/index.ts";
import { loadAreaEnglishNames, loadLevelConfig, loadPortalConfigSync } from "../src/lib/api/instance.ts";
import {
	parseInstanceAreaNamesEn,
	parseLevelConfig,
	parsePortalConfig,
	resolveAreaEnglishName,
} from "../src/lib/instance-config.ts";
import { computePerCapitaAmount } from "../src/lib/population.ts";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(__dirname, "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");
const fixtureApiRoot = path.join(__dirname, "fixture/api");
const popFixtureApiRoot = path.join(__dirname, "fixture/population/api");
const statsFixtureApiRoot = path.join(__dirname, "fixture/finanzstatistik/api");

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replace(/&nbsp;/g, "\u00a0")
		.replace(/&amp;/g, "&")
		.replace(/&lt;/g, "<")
		.replace(/&gt;/g, ">")
		.replace(/&quot;/g, '"')
		.replace(/&#39;/g, "'")
		.replace(/\s+/g, " ")
		.trim();
}

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed ? path.join(distDir, trimmed, "index.html") : path.join(distDir, "index.html");
}

function runAstroBuild(apiDir, outDir, extraEnv = {}) {
	execFileSync(astroBin, ["build", "--outDir", outDir], {
		cwd: pkgRoot,
		env: {
			...process.env,
			ASTRO_TELEMETRY_DISABLED: "1",
			HAUSHALT_API_DIR: apiDir,
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			FINANZSTATISTIK_API_DIR: statsFixtureApiRoot,
			...extraEnv,
		},
		stdio: "pipe",
	});
}

async function collectHtmlFiles(dir, prefix = "") {
	const out = [];
	for (const entry of await readdir(dir, { withFileTypes: true })) {
		const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
		if (entry.isDirectory()) {
			out.push(...(await collectHtmlFiles(path.join(dir, entry.name), rel)));
		} else if (entry.name.endsWith(".html")) {
			out.push(rel);
		}
	}
	return out.sort();
}

async function createRealisticStartFixture(baseDir) {
	await cp(fixtureApiRoot, baseDir, { recursive: true });
	const taskPath = path.join(baseDir, "v1/budget/999990000000/plans/2026/lenses/task.json");
	const task = JSON.parse(await readFile(taskPath, "utf8"));
	// Expand to 6 Malente-like areas plus 1 moved forwarding unit in area 1 for directory testing.
	const extraAreas = [
		["area-3", "3", "Soziales und Jugend", 3_100_000],
		["area-4", "4", "Gesundheit und Sport", 1_400_000],
		["area-5", "5", "Räumliche Planung, Bau und Verkehr", 4_200_000],
		["area-6", "6", "Zentrale Finanzwirtschaft", 2_300_000],
	];
	for (const [id, code, label, exp] of extraAreas) {
		task.nodes.push({
			id,
			parent: "root",
			kind: "area",
			label,
			code,
			unit: null,
			figures: [
				{
					fiscal_year: 2026,
					role: "plan",
					income: Math.round(exp * 0.4),
					expenses: exp,
					result: -Math.round(exp * 0.6),
				},
			],
		});
		task.nodes.push({
			id: `group-${code}-1`,
			parent: id,
			kind: "group",
			label: `${label} – Bereich`,
			code: `${code}1`,
			unit: null,
			figures: [
				{
					fiscal_year: 2026,
					role: "plan",
					income: Math.round(exp * 0.4),
					expenses: exp,
					result: -Math.round(exp * 0.6),
				},
			],
		});
	}
	// Add a moved 0 EUR forwarding unit pointing to 11101 to verify no "( 11101)" space regression.
	task.nodes.push({
		id: "unit-produktbudget-332001",
		parent: "group-1-1",
		kind: "unit",
		label: "Alte Stelle ab 2026: 11101",
		code: "1.1.1",
		unit: {
			slug: "produktbudget-332001",
			level: "Produktbudget",
			key: "332001",
			name: "Alte Stelle ab 2026: 11101",
			code: "1.1.1",
			moved_to: { year: 2026, key: "11101" },
		},
		figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 0, result: 0 }],
	});
	await writeFile(taskPath, JSON.stringify(task, null, 2), "utf8");

	// Also create a unit JSON file for the moved unit so Astro builds cleanly.
	const sampleUnitPath = path.join(baseDir, "v1/budget/999990000000/plans/2026/units/produktbudget-11101.json");
	const sampleUnit = JSON.parse(await readFile(sampleUnitPath, "utf8"));
	sampleUnit.unit = {
		slug: "produktbudget-332001",
		level: "Produktbudget",
		key: "332001",
		name: "Alte Stelle ab 2026: 11101",
		code: "1.1.1",
		moved_to: { year: 2026, key: "11101" },
	};
	await writeFile(
		path.join(baseDir, "v1/budget/999990000000/plans/2026/units/produktbudget-332001.json"),
		JSON.stringify(sampleUnit, null, 2),
		"utf8",
	);

	// 8 curated topics matching Malente's start-page topic bar.
	const topicsToml = [
		["verwaltung", "Verwaltung", "Administration", "1.1"],
		["schule", "Schulen", "Schools", "2.1"],
		["soziales", "Soziales", "Social services", "3"],
		["sport", "Sport und Bäder", "Sports", "4"],
		["bauen", "Bauen und Straßen", "Building", "5"],
		["finanzen", "Finanzen", "Finance", "6"],
		["gremien", "Gremien", "Council", "1.1.1"],
		["buergerservice", "Bürgerservice", "Citizen services", "1.2"],
	]
		.map(
			([id, nameDe, nameEn, code]) =>
				`[[topic]]\nid = "${id}"\nname_de = "${nameDe}"\nname_en = "${nameEn}"\ndescription_de = "Beschreibung ${nameDe}"\ndescription_en = "Description ${nameEn}"\nfeatured = true\ncodes = ["${code}"]\n`,
		)
		.join("\n");
	const topicsPath = path.join(baseDir, "topics.toml");
	await writeFile(topicsPath, topicsToml, "utf8");
	return topicsPath;
}

test("Requirement 3 (unit): instance.toml [framework.areas_en] parser and area lookup", async () => {
	const malenteToml = await readFile(path.join(repoRoot, "instances/malente/instance.toml"), "utf8");
	assert.equal(parseInstanceArs(malenteToml), "010550028028");
	const malenteAreas = parseInstanceAreaNamesEn(malenteToml);
	assert.equal(
		Object.keys(malenteAreas).length,
		6,
		"instances/malente/instance.toml must define all 6 English area names",
	);
	assert.equal(malenteAreas["1"], "Central administration");
	assert.equal(malenteAreas["2"], "Schools and culture");
	assert.equal(malenteAreas["3"], "Social affairs and youth");
	assert.equal(malenteAreas["4"], "Health and sport");
	assert.equal(malenteAreas["5"], "Shaping the environment");
	assert.equal(malenteAreas["6"], "Central finance");

	assert.equal(resolveAreaEnglishName({ id: "area-2", kind: "area", code: "2" }, malenteAreas), "Schools and culture");
	// NodeRef without .code still resolves via canonical area-N id.
	assert.equal(resolveAreaEnglishName({ id: "area-1", kind: "area" }, malenteAreas), "Central administration");
	// Groups and units stay untouched.
	assert.equal(resolveAreaEnglishName({ id: "group-2-1", kind: "group", code: "21" }, malenteAreas), null);
	assert.equal(resolveAreaEnglishName({ id: "unit-x", kind: "unit", code: "2.1.1" }, malenteAreas), null);
	assert.equal(
		Object.keys(parseInstanceAreaNamesEn('root_levels = ["Gesamtbudget"]\n[area]\nars = "999990000000"\n')).length,
		0,
	);
});

test("Requirement 3 / F4 (unit): loadAreaEnglishNames warns when instances/ or matching ARS is missing", async () => {
	const prevApiDir = process.env.HAUSHALT_API_DIR;
	const prevInstFile = process.env.HAUSHALT_INSTANCE_FILE;
	delete process.env.HAUSHALT_API_DIR;
	delete process.env.HAUSHALT_INSTANCE_FILE;
	try {
		const missingDirWarnings = [];
		const resMissing = await loadAreaEnglishNames("999999999999", {
			cwd: "/tmp",
			searchModuleDir: false,
			warn: (msg) => missingDirWarnings.push(msg),
		});
		assert.deepEqual(resMissing, {});
		assert.equal(missingDirWarnings.length, 1, "expected warning when instances/ cannot be located");
		assert.match(missingDirWarnings[0], /instances\//);
		assert.match(missingDirWarnings[0], /HAUSHALT_INSTANCE_FILE/);

		const unmatchedWarnings = [];
		const resUnmatched = await loadAreaEnglishNames("999999999999", {
			cwd: repoRoot,
			searchModuleDir: false,
			warn: (msg) => unmatchedWarnings.push(msg),
		});
		assert.deepEqual(resUnmatched, {});
		assert.equal(unmatchedWarnings.length, 1, "expected warning when no instance.toml matches [area].ars");
		assert.match(unmatchedWarnings[0], /999999999999/);
		assert.match(unmatchedWarnings[0], /HAUSHALT_INSTANCE_FILE/);

		// Finding 3: a sibling instance.toml belonging to another municipality must be refused.
		await mkdir(path.join(pkgRoot, ".astro"), { recursive: true });
		const tmpForeign = await mkdtemp(path.join(pkgRoot, ".astro/test-foreign-inst-"));
		try {
			const foreignApiDir = path.join(tmpForeign, "api");
			await mkdir(foreignApiDir, { recursive: true });
			await writeFile(
				path.join(tmpForeign, "instance.toml"),
				'root_levels = ["Gesamtbudget"]\n\n[area]\nars = "000000000001"\n\n[framework.areas_en]\n"1" = "Foreign Administration"\n',
				"utf8",
			);
			process.env.HAUSHALT_API_DIR = foreignApiDir;
			const foreignWarnings = [];
			const resForeign = await loadAreaEnglishNames("999990000000", {
				cwd: tmpForeign,
				searchModuleDir: false,
				warn: (msg) => foreignWarnings.push(msg),
			});
			assert.deepEqual(resForeign, {}, "sibling instance.toml of another municipality must be refused");
			assert.equal(foreignWarnings.length, 1, "expected ARS mismatch warning for foreign sibling instance.toml");
			assert.match(foreignWarnings[0], /000000000001/);
			assert.match(foreignWarnings[0], /999990000000/);

			// Review 1 Finding 7: a stale sibling instance.toml of another municipality must warn AND fall
			// through to matching instances/<dir>/instance.toml rather than disabling English area names.
			const fallthroughWarnings = [];
			const resFallthrough = await loadAreaEnglishNames("010550028028", {
				cwd: repoRoot,
				searchModuleDir: false,
				warn: (msg) => fallthroughWarnings.push(msg),
			});
			assert.equal(
				fallthroughWarnings.length,
				1,
				"expected ARS mismatch warning for stale sibling instance.toml before fallthrough",
			);
			assert.match(fallthroughWarnings[0], /000000000001/);
			assert.equal(
				resFallthrough["1"],
				"Central administration",
				"stale sibling instance.toml must fall through to matching instances/malente/instance.toml",
			);

			// Explicit HAUSHALT_INSTANCE_FILE with another municipality's ARS must also be refused.
			process.env.HAUSHALT_INSTANCE_FILE = path.join(tmpForeign, "instance.toml");
			await assert.rejects(
				() => loadAreaEnglishNames("999990000000", { cwd: tmpForeign, searchModuleDir: false }),
				/000000000001/,
				"HAUSHALT_INSTANCE_FILE of another municipality must be refused",
			);
		} finally {
			delete process.env.HAUSHALT_API_DIR;
			delete process.env.HAUSHALT_INSTANCE_FILE;
			await rm(tmpForeign, { recursive: true, force: true });
		}
	} finally {
		if (prevApiDir !== undefined) process.env.HAUSHALT_API_DIR = prevApiDir;
		if (prevInstFile !== undefined) process.env.HAUSHALT_INSTANCE_FILE = prevInstFile;
	}
});

test("hh-arch-portal Req 1: parsePortalConfig validates every required [portal] entry and missing entries end the build with their name", async () => {
	const malenteToml = await readFile(path.join(repoRoot, "instances/malente/instance.toml"), "utf8");
	const parsed = parsePortalConfig(malenteToml, "instances/malente/instance.toml");
	assert.equal(parsed.projectName, "Malenter");
	assert.ok(parsed.site.startsWith("https://"));
	assert.ok(parsed.sourceCode.startsWith("https://"));
	for (const key of ["project", "imprint", "privacy", "accessibility", "feedback"]) {
		assert.ok(parsed[key].de.startsWith("https://"), `portal.${key}.de must be parsed`);
		assert.ok(parsed[key].en.startsWith("https://"), `portal.${key}.en must be parsed`);
	}

	assert.throws(() => parsePortalConfig('[area]\nars = "999990000000"\n', "test.toml"), /\[portal\]/);

	const baseEntries = {
		site: '"https://budget.example.invalid"',
		project_name: '"TestProjekt"',
		source_code: '"https://code.example.invalid/org/repo"',
		project: { de: '"https://example.invalid/"', en: '"https://example.invalid/en/"' },
		imprint: { de: '"https://example.invalid/impressum/"', en: '"https://example.invalid/en/legal/"' },
		privacy: { de: '"https://example.invalid/datenschutz/"', en: '"https://example.invalid/en/privacy/"' },
		accessibility: {
			de: '"https://example.invalid/barrierefreiheit/"',
			en: '"https://example.invalid/en/accessibility/"',
		},
		feedback: { de: '"https://example.invalid/#budget"', en: '"https://example.invalid/en/#budget"' },
	};
	const renderToml = (omitPath) => {
		const lines = [
			'root_levels = ["Gesamtbudget"]',
			"[area]",
			'ars = "999990000000"',
			'name = "Musterstadt"',
			"",
			"[portal]",
		];
		for (const scalar of ["site", "project_name", "source_code"]) {
			if (omitPath !== `portal.${scalar}`) lines.push(`${scalar} = ${baseEntries[scalar]}`);
		}
		for (const section of ["project", "imprint", "privacy", "accessibility", "feedback"]) {
			if (omitPath === `portal.${section}`) continue;
			lines.push("", `[portal.${section}]`);
			for (const loc of ["de", "en"]) {
				if (omitPath !== `portal.${section}.${loc}`) lines.push(`${loc} = ${baseEntries[section][loc]}`);
			}
		}
		return `${lines.join("\n")}\n`;
	};

	const requiredPaths = [
		"portal.site",
		"portal.project_name",
		"portal.source_code",
		"portal.project",
		"portal.project.de",
		"portal.project.en",
		"portal.imprint.de",
		"portal.imprint.en",
		"portal.privacy.de",
		"portal.privacy.en",
		"portal.accessibility.de",
		"portal.accessibility.en",
		"portal.feedback.de",
		"portal.feedback.en",
	];
	for (const missingPath of requiredPaths) {
		assert.throws(
			() => parsePortalConfig(renderToml(missingPath), "missing.toml"),
			new RegExp(missingPath.replaceAll(".", "\\.")),
			`missing ${missingPath} must throw naming "${missingPath}"`,
		);
	}

	// Build-level proof: an Astro build with a missing [portal] entry exits non-zero naming the field.
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpDir = await mkdtemp(path.join(astroCache, "test-portal-cfg-"));
	try {
		const brokenInst = path.join(tmpDir, "broken-instance.toml");
		await writeFile(brokenInst, renderToml("portal.imprint.de"), "utf8");
		const outDir = path.join(tmpDir, "dist-broken");
		const res = spawnSync(path.join(pkgRoot, "node_modules/.bin/astro"), ["build", "--outDir", outDir], {
			cwd: pkgRoot,
			encoding: "utf8",
			env: {
				...process.env,
				ASTRO_TELEMETRY_DISABLED: "1",
				HAUSHALT_API_DIR: path.join(pkgRoot, "tests/fixture/api"),
				HAUSHALT_INSTANCE_FILE: brokenInst,
			},
		});
		assert.notEqual(res.status, 0, "astro build must fail when a [portal] entry is missing");
		assert.match(
			`${res.stdout}\n${res.stderr}`,
			/portal\.imprint\.de/,
			"failed build output must name the missing [portal] entry",
		);

		// loadPortalConfigSync reads custom [portal] values from HAUSHALT_INSTANCE_FILE.
		const customInst = path.join(tmpDir, "custom-instance.toml");
		await writeFile(customInst, renderToml(null), "utf8");
		const prevInstFile = process.env.HAUSHALT_INSTANCE_FILE;
		const prevApiDir = process.env.HAUSHALT_API_DIR;
		try {
			process.env.HAUSHALT_INSTANCE_FILE = customInst;
			const loaded = loadPortalConfigSync();
			assert.equal(loaded.site, "https://budget.example.invalid");
			assert.equal(loaded.projectName, "TestProjekt");
			assert.equal(loaded.imprint.de, "https://example.invalid/impressum/");

			// M2: explicit HAUSHALT_INSTANCE_FILE belonging to another ARS must be refused.
			assert.throws(
				() => loadPortalConfigSync({ ars: "111111111111" }),
				/999990000000/,
				"HAUSHALT_INSTANCE_FILE with mismatched [area].ars must throw",
			);

			// M2: loadPortalConfigSync must throw when no instance declares the requested ARS
			// instead of silently falling back to another municipality's instance.toml.
			delete process.env.HAUSHALT_INSTANCE_FILE;
			delete process.env.HAUSHALT_API_DIR;
			assert.throws(
				() => loadPortalConfigSync({ ars: "111111111111" }),
				/111111111111/,
				"loadPortalConfigSync must refuse foreign instance fallback when no instance declares the ARS",
			);
		} finally {
			if (prevInstFile === undefined) delete process.env.HAUSHALT_INSTANCE_FILE;
			else process.env.HAUSHALT_INSTANCE_FILE = prevInstFile;
			if (prevApiDir === undefined) delete process.env.HAUSHALT_API_DIR;
			else process.env.HAUSHALT_API_DIR = prevApiDir;
		}
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});

test("hh-arch-units Req 3: parseLevelConfig and loadLevelConfig read level_names and department_heading from instance.toml and reject missing entries", async () => {
	const malenteToml = await readFile(path.join(repoRoot, "instances/malente/instance.toml"), "utf8");
	const parsed = parseLevelConfig(malenteToml, "instances/malente/instance.toml");
	assert.equal(parsed.levelNames.de.Produktbudget, "Produkt");
	assert.equal(parsed.levelNames.en.Produktbudget, "Product");
	assert.equal(parsed.departmentHeading.de.planned, "Welcher Sachbereich verantwortet {year} wie viel?");
	assert.equal(parsed.departmentHeading.en.actual, "Which department was responsible for how much in {year}?");

	// Missing [framework], level_names or department_heading fail naming the missing table/key.
	assert.throws(() => parseLevelConfig('[area]\nars = "999990000000"\n', "test.toml"), /\[framework\]/);
	assert.throws(
		() => parseLevelConfig('[framework]\nkey_levels = ["Produkt"]\n', "test.toml"),
		/framework\.level_names/,
	);
	assert.throws(
		() =>
			parseLevelConfig(
				'[framework.level_names.de]\nProdukt = "Produkt"\n[framework.level_names.en]\nProdukt = "Product"\n',
				"test.toml",
			),
		/framework\.department_heading/,
	);
	assert.throws(
		() =>
			parseLevelConfig(
				`[framework.level_names.de]\nProdukt = "Produkt"\n[framework.level_names.en]\nProdukt = "Product"\n[framework.department_heading.de]\nactual = "Ohne Jahr"\nplanned = "Welcher {year}?"\n[framework.department_heading.en]\nactual = "Which {year}?"\nplanned = "Which {year}?"\n`,
				"test.toml",
			),
		/\{year\}/,
	);

	// loadLevelConfig reads the instance matching ARS and rejects unknown ARS.
	const prevApiDir = process.env.HAUSHALT_API_DIR;
	const prevInstFile = process.env.HAUSHALT_INSTANCE_FILE;
	try {
		process.env.HAUSHALT_API_DIR = fixtureApiRoot;
		delete process.env.HAUSHALT_INSTANCE_FILE;
		const fixtureLevels = await loadLevelConfig("999990000000");
		assert.equal(fixtureLevels.levelNames.de.Budgetgruppe, "Bereich");
		assert.equal(fixtureLevels.departmentHeading.de.actual, "Welcher Sachbereich verantwortete {year} wie viel?");
		await assert.rejects(() => loadLevelConfig("111111111111"), /111111111111/);
	} finally {
		if (prevApiDir === undefined) delete process.env.HAUSHALT_API_DIR;
		else process.env.HAUSHALT_API_DIR = prevApiDir;
		if (prevInstFile === undefined) delete process.env.HAUSHALT_INSTANCE_FILE;
		else process.env.HAUSHALT_INSTANCE_FILE = prevInstFile;
	}
});

test("Requirement 2b (unit): no dead amountLineShort/shortLabel per-capita short form", () => {
	assert.equal("amountLineShort" in copy.de.perCapita, false, "de.perCapita must not keep dead amountLineShort");
	assert.equal("amountLineShort" in copy.en.perCapita, false, "en.perCapita must not keep dead amountLineShort");
	const denom = {
		figure: { reference_date: "2025-12-31", residents: 10_000, basis: null, official_url: null },
		referenceDate: "2025-12-31",
		residents: 10_000,
		isFallbackDate: false,
		isPlanning: false,
	};
	for (const [locale, unit] of [
		["de", "je Einwohnerin und Einwohner"],
		["en", "per resident"],
	]) {
		const pc = computePerCapitaAmount(1_000_000, denom, locale, false);
		assert.ok(pc, `${locale}: expected per-capita amount`);
		assert.equal("shortLabel" in pc, false, `${locale}: PerCapitaAmount must not keep dead shortLabel`);
		assert.ok(pc.roundedLabel.endsWith(unit), `${locale}: roundedLabel "${pc.roundedLabel}" must end with "${unit}"`);
	}
});

async function renderAstroComponent(componentPath, props) {
	const astroDir = path.dirname(realpathSync(path.join(pkgRoot, "node_modules/astro/package.json")));
	const serverUrl = pathToFileURL(path.join(astroDir, "dist/runtime/server/index.js")).href;
	const { transform } = await import(
		pathToFileURL(path.join(path.dirname(astroDir), "@astrojs/compiler-rs/dist/index.mjs")).href
	);
	const { experimental_AstroContainer } = await import(
		pathToFileURL(path.join(astroDir, "dist/container/index.js")).href
	);
	const src = await readFile(componentPath, "utf8");
	const compiled = transform(src, {
		filename: path.basename(componentPath),
		internalURL: serverUrl,
		resultScopedSlot: true,
	});
	const componentDir = path.dirname(componentPath);
	const code = compiled.code
		.replace(/,\s*createMetadata as \$\$createMetadata/g, "")
		.replace(/export const \$\$metadata = \$\$createMetadata\([\s\S]*?\);\n/, "")
		.replace(/import\s+"[^"]*\?astro&type=style[^"]*";/g, "")
		.replace(/import\s+"[^"]*\.css";/g, "")
		.replace(/import\s+\*\s+as\s+[$\w]+\s+from\s+["']\.\/TermText\.astro["'];?/g, "")
		.replace(
			/import\s+([$\w]+)\s+from\s+["']\.\/TermText\.astro["'];?/g,
			"const $1 = (_r, { segments = [] }) => segments.map((s) => (s.kind === 'term' ? s.term.label : s.value)).join('');",
		)
		.replace(/import\s+type\s+[^;]+;/g, "")
		.replace(/interface\s+Props\s*\{[\s\S]*?\n\}/, "")
		.replace(
			/(from\s+)(["'])(\.\.?\/[^"']+)\2/g,
			(_, prefix, quote, rel) => `${prefix}${quote}${pathToFileURL(path.resolve(componentDir, rel)).href}${quote}`,
		);
	const mod = await import(`data:text/javascript;base64,${Buffer.from(code, "utf8").toString("base64")}`);
	const container = await experimental_AstroContainer.create();
	return container.renderToString(mod.default, { props });
}

test("Requirement 2c (unit): SupplementNotice oneLine preserves bracketed lead text and honours explicit oneLineLead", async () => {
	const componentPath = path.join(pkgRoot, "src/components/SupplementNotice.astro");
	const baseNotice = {
		planYear: 2026,
		supplementNumber: 1,
		lead: "Stand (Nachtrag 1) 2026:",
		compactLead: "Stand (Nachtrag 1) 2026:",
		entryLead: "Stand (Nachtrag 1) 2026:",
		topChanges: [],
		allChanges: [],
		links: [
			{
				href: "/2026/nachtrag/",
				label: "Alle Änderungen im 1. Nachtrag 2026",
				compactLabel: "Änderungen 2026",
				external: false,
				kind: "supplement-page",
			},
		],
	};

	// Without explicit oneLineLead, substantive brackets in compactLead / entryLead must never be stripped.
	const htmlCompact = await renderAstroComponent(componentPath, { oneLine: true, notice: baseNotice });
	assert.match(
		stripTags(htmlCompact),
		/Stand \(Nachtrag 1\) 2026:/,
		"oneLine must not strip substantive bracketed text from compactLead",
	);

	const htmlEntry = await renderAstroComponent(componentPath, {
		oneLine: true,
		notice: { ...baseNotice, compactLead: undefined, entryLead: "1st supplement (amended) 2026:" },
	});
	assert.match(
		stripTags(htmlEntry),
		/1st supplement \(amended\) 2026:/,
		"oneLine must not strip substantive bracketed text from entryLead",
	);

	// Explicit oneLineLead overrides compactLead cleanly (used by Home.astro for the date-free lead).
	const htmlExplicit = await renderAstroComponent(componentPath, {
		oneLine: true,
		oneLineLead: "Stand 1. Nachtrag 2026:",
		notice: { ...baseNotice, compactLead: "Stand 1. Nachtrag 2026 (28.05.2026):" },
	});
	const explicitText = stripTags(htmlExplicit);
	assert.match(explicitText, /Stand 1\. Nachtrag 2026:/, "explicit oneLineLead must be rendered");
	assert.doesNotMatch(explicitText, /28\.05\.2026/, "explicit oneLineLead must override dated compactLead");
});

test("Requirements 1–7 (built fixture + realistic 6-area/8-topic fixture + live Chromium CDP)", async (t) => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-nav-access-"));
	const distFixture = path.join(tmpBase, "dist-fixture");
	const realisticApi = path.join(tmpBase, "realistic-api");
	const distRealistic = path.join(tmpBase, "dist-realistic");

	let srvFixture = null;
	let srvRealistic = null;
	let browser = null;

	try {
		const realisticTopics = await createRealisticStartFixture(realisticApi);
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		runAstroBuild(fixtureApiRoot, distFixture);
		runAstroBuild(realisticApi, distRealistic, { HAUSHALT_TOPICS_FILE: realisticTopics });

		// ------------------------------------------------------------------
		// Requirement 1: One canonical name per target across header, H1,
		// breadcrumb, footer, and start page (DE & EN).
		// ------------------------------------------------------------------
		await t.test(
			"Req 1 (static): one name per target across header, H1, breadcrumb, footer, and start page",
			async () => {
				const targets = {
					de: {
						glossary: { route: "/glossar/", name: "Glossar", inHeader: false, onHome: false },
						data: { route: "/daten/", name: "Quellen und Daten", inHeader: false, onHome: true },
						statistics: { route: "/statistik/", name: "Amtliche Statistik", inHeader: false, onHome: false },
						directory: { route: "/2026/verzeichnis/", name: "Aufgaben A–Z", inHeader: true, onHome: true },
						trend: { route: "/verlauf/", name: "Über die Jahre", inHeader: true, onHome: true },
					},
					en: {
						glossary: { route: "/en/glossary/", name: "Glossary", inHeader: false, onHome: false },
						data: { route: "/en/data/", name: "Sources and data", inHeader: false, onHome: true },
						statistics: { route: "/en/statistics/", name: "Official statistics", inHeader: false, onHome: false },
						directory: { route: "/en/2026/index/", name: "Tasks A–Z", inHeader: true, onHome: true },
						trend: { route: "/en/trend/", name: "Over the years", inHeader: true, onHome: true },
					},
				};

				for (const locale of ["de", "en"]) {
					const homeRoute = locale === "de" ? "/" : "/en/";
					const yearRoute = locale === "de" ? "/2026/" : "/en/2026/";
					const homeHtml = await readFile(routeToDistFile(distFixture, homeRoute), "utf8");
					const yearHtml = await readFile(routeToDistFile(distFixture, yearRoute), "utf8");

					const headerLinksYear = new Map();
					const navHtml = yearHtml.match(/<nav\b[^>]*class="nav-links[^"]*"[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "";
					for (const m of navHtml.matchAll(/<a\b[^>]*href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/gi)) {
						headerLinksYear.set(m[1], stripTags(m[2]));
					}

					const footerLinksYear = new Map();
					const footHtml = yearHtml.match(/<nav\b[^>]*id="footer-nav"[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "";
					for (const m of footHtml.matchAll(/<a\b[^>]*href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/gi)) {
						footerLinksYear.set(m[1], stripTags(m[2]));
					}

					const homeMain = homeHtml.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? "";
					const homeLinks = new Map();
					for (const m of homeMain.matchAll(/<a\b[^>]*href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/gi)) {
						const txt = stripTags(m[2]);
						if (!homeLinks.has(m[1])) homeLinks.set(m[1], new Set());
						homeLinks.get(m[1]).add(txt);
					}

					for (const [key, { route, name, inHeader, onHome }] of Object.entries(targets[locale])) {
						if (inHeader) {
							assert.equal(headerLinksYear.get(route), name, `${locale} header name for ${key}`);
						} else {
							assert.equal(headerLinksYear.has(route), false, `${locale} header must not hold ${key}`);
						}
						assert.equal(footerLinksYear.get(route), name, `${locale} footer name for ${key}`);

						const pageHtml = await readFile(routeToDistFile(distFixture, route), "utf8");
						const h1 = stripTags(pageHtml.match(/<h1\b[^>]*>([\s\S]*?)<\/h1>/i)?.[1] ?? "");
						assert.ok(
							h1 === name || h1.startsWith(`${name}:`),
							`${locale} ${route}: H1 "${h1}" must equal "${name}" or start with "${name}:"`,
						);
						const trailCurrent = stripTags(
							pageHtml.match(
								/<span\b[^>]*class="trail-current[^"]*"[^>]*aria-current="page"[^>]*>([\s\S]*?)<\/span>/i,
							)?.[1] ?? "",
						);
						assert.equal(trailCurrent, name, `${locale} ${route}: breadcrumb current text must be "${name}"`);

						// Start page links to trend, directory, statistics, data must exist and carry exact canonical name.
						if (onHome) {
							assert.ok(homeLinks.has(route), `${locale} start page <main> must contain a link to ${route}`);
							assert.ok(
								homeLinks.get(route).has(name),
								`${locale} start page link to ${route} must include "${name}", got ${JSON.stringify([...homeLinks.get(route)])}`,
							);
						}
					}

					// "Weiterführende Seiten" block is gone on start page; no "pro Kopf" on start page.
					assert.doesNotMatch(
						homeMain,
						/data-overview-links/,
						`${locale}: Weiterführende Seiten block must be removed`,
					);
					assert.doesNotMatch(homeMain, /\bpro\s+Kopf\b/i, `${locale}: start page must not use "pro Kopf"`);

					// Req 2b: both start cards and the debt card use the exact same per-resident unit wording.
					const expectedPerCapitaUnit = locale === "de" ? "je Einwohnerin und Einwohner" : "per resident";
					const planCardHtml =
						homeMain.match(/<article\b[^>]*data-overview-card="plan"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
					const actualCardHtml =
						homeMain.match(/<article\b[^>]*data-overview-card="actual"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
					const debtCardHtml =
						homeMain.match(/<div\b[^>]*data-finance-stats-card[^>]*>([\s\S]*?)<\/div>\s*<\/div>\s*<\/section>/i)?.[1] ??
						homeMain.match(/<section\b[^>]*class="[^"]*stats-home-section[^"]*"[^>]*>([\s\S]*?)<\/section>/i)?.[1] ??
						"";
					const extractUnits = (fragment, label) => {
						const matches = [...fragment.matchAll(/<dd\b[^>]*data-per-capita[^>]*>([\s\S]*?)<\/dd>/gi)].map((m) =>
							stripTags(m[1]),
						);
						assert.ok(matches.length >= 1, `${locale} ${label}: expected per-capita lines`);
						return matches.map((line) => {
							const suffix = line.replace(/^[+\-−]?\u2060?(?:€\s*)?[\d.,\u00a0\s]+(?:€\s*)?/, "").trim();
							assert.equal(
								suffix,
								expectedPerCapitaUnit,
								`${locale} ${label}: per-capita line "${line}" must end with "${expectedPerCapitaUnit}"`,
							);
							return suffix;
						});
					};
					const planUnits = extractUnits(planCardHtml, "plan card");
					const actualUnits = extractUnits(actualCardHtml, "actual card");
					assert.equal(
						planUnits[0],
						actualUnits[0],
						`${locale}: plan and actual start cards must share identical wording`,
					);
					const debtPerCapitaText = stripTags(
						debtCardHtml.match(/<[^>]*data-finance-stats-value[^>]*>([\s\S]*?)<\/[^>]+>/i)?.[1] ?? debtCardHtml,
					);
					assert.ok(
						debtPerCapitaText.includes(expectedPerCapitaUnit),
						`${locale}: debt card must use "${expectedPerCapitaUnit}", got "${debtPerCapitaText}"`,
					);
				}
			},
		);

		// ------------------------------------------------------------------
		// Requirement 3: English area names with German in brackets on ring,
		// lists, tables, breadcrumbs; lower levels remain German as printed.
		// ------------------------------------------------------------------
		await t.test(
			"Req 3 (static): English area names with German in brackets across ring, lists, tables, breadcrumbs",
			async () => {
				for (const route of ["/en/", "/en/2026/"]) {
					const html = await readFile(routeToDistFile(distFixture, route), "utf8");
					assert.match(html, /Schools and culture/, `${route}: missing English area name`);
					assert.match(html, /Central administration/, `${route}: missing English area name`);
					assert.match(
						html,
						/<span\b[^>]*lang="de"[^>]*>Schule und Kultur<\/span>/,
						`${route}: missing German in brackets`,
					);
					assert.match(
						html,
						/<span\b[^>]*lang="de"[^>]*>Innere Verwaltung<\/span>/,
						`${route}: missing German in brackets`,
					);
					// Ring SVG contains both English name and German name in brackets.
					const ringSvg = html.match(/<svg\b[^>]*class="[^"]*\bring-svg\b[^"]*"[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? "";
					assert.match(ringSvg, /Schools/, `${route}: ring SVG missing English area name`);
					assert.match(ringSvg, /Schule/, `${route}: ring SVG missing German area name in brackets`);
				}

				// Area page breadcrumb + H1 + lower group stays German.
				const areaHtml = await readFile(routeToDistFile(distFixture, "/en/2026/task/area-1/"), "utf8");
				assert.match(areaHtml, /Central administration \(<span\b[^>]*lang="de"[^>]*>Innere Verwaltung<\/span>\)/);
				assert.match(
					areaHtml,
					/<a\b[^>]*class="bar-link[^"]*"[^>]*lang="de"[^>]*>Steuerung und Service<\/a>/,
					"Product groups below area stay German as printed",
				);

				// Unit page breadcrumb & eyebrow show English area with German in brackets; unit stays German.
				const unitHtml = await readFile(routeToDistFile(distFixture, "/en/2026/unit/produktbudget-11101/"), "utf8");
				const eyebrow = unitHtml.match(/<p\b[^>]*data-unit-eyebrow[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
				assert.match(eyebrow, /Central administration\s+\(<span\b[^>]*lang="de"[^>]*>Innere Verwaltung<\/span>\)/);

				// Directory & trend pages show English area with German in brackets.
				const dirHtml = await readFile(routeToDistFile(distFixture, "/en/2026/index/"), "utf8");
				assert.match(dirHtml, /Central administration/);
				assert.match(dirHtml, /<span\b[^>]*lang="de"[^>]*>Innere Verwaltung<\/span>/);
				const trendHtml = await readFile(routeToDistFile(distFixture, "/en/trend/"), "utf8");
				assert.match(trendHtml, /Schools and culture/);
				assert.match(trendHtml, /<span\b[^>]*lang="de"[^>]*>Schule und Kultur<\/span>/);
				const trendAreaHtml = await readFile(routeToDistFile(distFixture, "/en/trend/task/area-1/"), "utf8");
				assert.match(trendAreaHtml, /Central administration \(<span\b[^>]*lang="de"[^>]*>Innere Verwaltung<\/span>\)/);

				// Redirect page generated via static-paths.ts also carries English area name with German in brackets (F4).
				const planRedirectHtml = await readFile(routeToDistFile(distFixture, "/en/2026/plan/task/area-1/"), "utf8");
				assert.match(
					planRedirectHtml,
					/Central administration \(Innere Verwaltung\)/,
					"/en/2026/plan/task/area-1/ redirect must use English area name with German in brackets",
				);

				// Finding 2: English investments pages carry English area name with German in brackets.
				for (const invRoute of ["/en/2026/investments/", "/en/2024/investments/"]) {
					const invHtml = await readFile(routeToDistFile(distFixture, invRoute), "utf8");
					assert.match(
						invHtml,
						/Central administration\s*\(<span\b[^>]*lang="de"[^>]*>Innere Verwaltung<\/span>\)/,
						`${invRoute}: investments unit list must show English area name with German in brackets`,
					);
				}

				// Finding 2 sweep over all built /en/ pages: no configured German area name appears
				// without its English area name directly before it (excluding fenced supplement-derived lines).
				const areaPairs = [
					["Central administration", "Innere Verwaltung"],
					["Schools and culture", "Schule und Kultur"],
				];
				const allEnHtmlFiles = (await collectHtmlFiles(distFixture)).filter((rel) => rel.startsWith("en/"));
				const unpairedHits = [];
				for (const rel of allEnHtmlFiles) {
					const rawHtml = await readFile(path.join(distFixture, rel), "utf8");
					// Strip script/style/meta/title/supplement notices (fenced by brief) before plain-text scan.
					const cleaned = rawHtml
						.replace(/<script\b[\s\S]*?<\/script>/gi, " ")
						.replace(/<style\b[\s\S]*?<\/style>/gi, " ")
						.replace(/<details\b[^>]*data-supplement-notice[\s\S]*?<\/details>/gi, " ")
						.replace(/<div\b[^>]*data-supplement-notice[\s\S]*?<\/div>/gi, " ")
						.replace(/<section\b[^>]*data-supplement-units[\s\S]*?<\/section>/gi, " ");
					const text = stripTags(cleaned);
					for (const [enName, deName] of areaPairs) {
						const re = new RegExp(deName.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "g");
						for (const m of text.matchAll(re)) {
							const before = text.slice(Math.max(0, (m.index ?? 0) - enName.length - 6), m.index ?? 0);
							if (!before.includes(enName)) {
								unpairedHits.push(`${rel}: "${deName}" without "${enName}" (context: "${before}${deName}")`);
							}
						}
					}
				}
				assert.deepEqual(
					unpairedHits,
					[],
					"Every built /en/ page must show configured English area name directly before its German name",
				);
			},
		);

		// ------------------------------------------------------------------
		// Requirement 4: Unique accessible link names across all built pages,
		// disambiguated supplement evidence links, bundled /daten/ licences.
		// ------------------------------------------------------------------
		await t.test(
			"Req 4 (static): unique link names across all built pages, disambiguated evidence links, bundled licences",
			async () => {
				const htmlFiles = await collectHtmlFiles(distFixture);
				for (const rel of htmlFiles) {
					const html = await readFile(path.join(distFixture, rel), "utf8");
					if (/http-equiv="refresh"/i.test(html)) continue;
					const seen = new Map();
					for (const m of html.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)) {
						if (/\baria-hidden="true"/i.test(m[1])) continue;
						const href = m[1].match(/\bhref="([^"]+)"/i)?.[1];
						if (!href) continue;
						const ariaLabel = m[1].match(/\baria-label="([^"]+)"/i)?.[1]?.trim();
						const download = m[1].match(/\bdownload(?:="([^"]*)")?/i)?.[1] ?? (/\bdownload\b/i.test(m[1]) ? "" : null);
						const title = m[1].match(/\btitle="([^"]+)"/i)?.[1]?.trim() ?? null;
						const name = (ariaLabel ?? stripTags(m[2])).trim();
						if (!name) continue;
						// Finding 1 (WCAG 2.5.3 Label in Name): when an anchor sets aria-label, its accessible
						// name must contain its visible text (excluding .sr-only / aria-hidden spans,
						// ignoring punctuation/whitespace differences as WCAG 2.5.3 / axe-core specify).
						if (ariaLabel) {
							const norm253 = (s) =>
								s
									.replace(/[^\p{L}\p{N}]+/gu, " ")
									.trim()
									.toLowerCase();
							const visibleOnly = stripTags(
								m[2]
									.replace(/<title\b[^>]*>[\s\S]*?<\/title>/gi, " ")
									.replace(/<span\b[^>]*class="[^"]*\bsr-only\b[^"]*"[^>]*>[\s\S]*?<\/span>/gi, " ")
									.replace(/<[^>]*\baria-hidden="true"[^>]*>[\s\S]*?<\/[^>]+>/gi, " "),
							);
							const normVisible = norm253(visibleOnly);
							if (normVisible) {
								assert.ok(
									norm253(ariaLabel).includes(normVisible),
									`${rel}: WCAG 2.5.3 label-content-name-mismatch on <a href="${href}">: aria-label="${ariaLabel}" must contain visible text "${visibleOnly}"`,
								);
							}
						}
						const prev = seen.get(name);
						if (prev !== undefined) {
							assert.equal(
								prev.href,
								href,
								`${rel}: duplicate link name "${name}" pointing to "${prev.href}" vs "${href}"`,
							);
							assert.equal(
								prev.download,
								download,
								`${rel}: duplicate link name "${name}" with different download purpose ("${prev.download}" vs "${download}")`,
							);
							if (prev.title && title) {
								assert.equal(
									prev.title,
									title,
									`${rel}: duplicate link name "${name}" with different title purpose ("${prev.title}" vs "${title}")`,
								);
							}
						} else {
							seen.set(name, { href, download, title });
						}
					}
				}

				// Supplement evidence links carry visually hidden "für <unit>" / "for <unit>".
				for (const [route, suffixWord] of [
					["/2026/nachtrag/", "für"],
					["/en/2026/supplement/", "for"],
				]) {
					const html = await readFile(routeToDistFile(distFixture, route), "utf8");
					const unitsTable =
						html.match(/<table\b[^>]*data-supplement-units-table[^>]*>([\s\S]*?)<\/table>/i)?.[1] ?? "";
					const evidenceLinks = [
						...unitsTable.matchAll(/<a\b[^>]*data-supplement-link="supplement-doc"[^>]*>([\s\S]*?)<\/a>/gi),
					];
					assert.ok(evidenceLinks.length >= 1, `${route}: expected unit evidence links`);
					for (const link of evidenceLinks) {
						assert.match(
							link[1],
							new RegExp(`<span\\b[^>]*class="sr-only"[^>]*>\\s*${suffixWord}\\s+[^<]+<\\/span>`),
							`${route}: unit evidence link must carry visually hidden "${suffixWord} <unit>"`,
						);
					}
				}

				// /daten/ and /en/data/: licence links are bundled in intro, NOT repeated inside per-file ul.dataset-list li.
				for (const route of ["/daten/", "/en/data/"]) {
					const html = await readFile(routeToDistFile(distFixture, route), "utf8");
					const lists = [...html.matchAll(/<ul\b[^>]*class="dataset-list[^"]*"[^>]*>([\s\S]*?)<\/ul>/gi)];
					assert.ok(lists.length >= 3, `${route}: expected dataset lists`);
					for (const list of lists) {
						assert.doesNotMatch(
							list[1],
							/creativecommons\.org|govdata\.de/i,
							`${route}: dataset file list must not repeat per-file licence links`,
						);
					}
					const intros = [...html.matchAll(/<p\b[^>]*class="downloads-intro[^"]*"[^>]*>([\s\S]*?)<\/p>/gi)];
					assert.ok(intros.length >= 3, `${route}: expected bundled licence intros`);
					for (const intro of intros) {
						assert.match(intro[1], /<a\b[^>]*href="https?:\/\//i, `${route}: downloads-intro must link the licence`);
					}
				}
			},
		);

		// ------------------------------------------------------------------
		// Requirement 7 (static): leftovers — no space before ":" on /statistik/,
		// no "( 11101)" in directory, no "↑ Gesam…".
		// ------------------------------------------------------------------
		await t.test("Req 7 (static): typography leftovers fixed on statistics, directory, and ring centre", async () => {
			for (const route of ["/statistik/", "/en/statistics/"]) {
				const html = await readFile(routeToDistFile(distFixture, route), "utf8");
				const sources = html.match(/<div\b[^>]*data-stats-sources[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
				const rawText = sources.replace(/<[^>]+>/g, "");
				assert.doesNotMatch(
					rawText,
					/Statistisches Landesamt Musterland\s+:|Muster-Stiftung\s+:/,
					`${route}: must have no space before ":"`,
				);
				assert.match(
					rawText,
					/Statistisches Landesamt Musterland:/,
					`${route}: colon must sit directly after publisher name`,
				);
			}

			const dirHtml = await readFile(routeToDistFile(distRealistic, "/2026/verzeichnis/"), "utf8");
			const movedBlock = dirHtml.match(/data-directory-moved[^>]*>([\s\S]*?)<\/span>\s*<\/div>/i)?.[1] ?? "";
			assert.ok(movedBlock.length > 0, "realistic directory must contain a moved unit row");
			assert.doesNotMatch(movedBlock, /\(\s+11101\)/, "directory moved target must not render '( 11101)'");
			assert.match(movedBlock, /\(11101\)/, "directory moved target must render '(11101)' without space");

			const areaHtml = await readFile(routeToDistFile(distFixture, "/2026/aufgabe/area-1/"), "utf8");
			const rcParentHtml = areaHtml.match(/<a\b[^>]*class="[^"]*\brc-parent\b[^"]*"[^>]*>([\s\S]*?)<\/a>/i)?.[1] ?? "";
			const rcParentText = stripTags(rcParentHtml);
			assert.doesNotMatch(rcParentText, /↑\s*Gesam/, "ring centre must never render '↑ Gesam…'");
			assert.match(
				rcParentText,
				/↑\s*Alle Aufgaben/,
				`ring centre must render '↑ Alle Aufgaben', got "${rcParentText}"`,
			);
		});

		// ------------------------------------------------------------------
		// Live Chromium CDP checks covering Reqs 1, 2, 3, 5, 6, 7 & a11y
		// ------------------------------------------------------------------
		const chromeBin = findHeadlessChrome();
		if (!chromeBin) {
			if (process.env.REQUIRE_CHROMIUM === "1") {
				assert.fail("REQUIRE_CHROMIUM=1 set, but no headless Chromium binary was found");
			}
			t.skip("No headless Chromium binary found");
			return;
		}

		srvFixture = await startDistServer(distFixture);
		srvRealistic = await startDistServer(distRealistic);
		browser = await launchCdpBrowser(chromeBin);

		await t.test(
			"Req 1 (Chromium 1280px): header stays one line with trial 'Fragen' / 'Questions' (+ 'KI fragen')",
			async () => {
				await browser.setViewport(1280, 900);
				for (const [route, trialLabels] of [
					["/2026/", ["Fragen"]],
					["/2026/", ["KI fragen", "Fragen"]],
					["/en/2026/", ["Questions"]],
					["/en/2026/", ["Ask AI", "Questions"]],
				]) {
					await browser.goto(`${srvFixture.origin}${route}`);
					const res = await browser.eval(`(() => {
					const nav = document.querySelector("nav.nav-links");
					const template = nav.querySelector("a:not([aria-current])") ?? nav.querySelector("a");
					for (const label of ${JSON.stringify(trialLabels)}) {
						const a = template.cloneNode(true);
						a.href = "#trial";
						a.removeAttribute("aria-current");
						a.textContent = label;
						nav.appendChild(a);
					}
					const header = document.querySelector("header.site-nav") ?? document.querySelector("header");
					const links = [...nav.querySelectorAll("a")];
					const tops = links.map((a) => Math.round(a.getBoundingClientRect().top));
					const heights = links.map((a) => Math.round(a.getBoundingClientRect().height));
					return {
						headerH: Math.round(header.getBoundingClientRect().height),
						maxTopSpread: Math.max(...tops) - Math.min(...tops),
						maxLinkH: Math.max(...heights),
						overflow: document.documentElement.scrollWidth > window.innerWidth,
					};
				})()`);
					assert.ok(res.headerH <= 72, `${route} with ${trialLabels.join("+")}: header height ${res.headerH}px > 72px`);
					assert.ok(
						res.maxTopSpread <= 4,
						`${route} with ${trialLabels.join("+")}: nav links wrapped (spread=${res.maxTopSpread}px)`,
					);
					assert.equal(res.overflow, false, `${route} with ${trialLabels.join("+")}: horizontal overflow`);
				}
			},
		);

		await t.test(
			"Req 2 (Chromium 375px & 320px): visible EN/DE beside Menü (>=44px), 1-line supplement notice, debt card < 1840, ring below totals",
			async () => {
				for (const [label, srv] of [
					["fixture", srvFixture],
					["realistic-6-areas-8-topics", srvRealistic],
				]) {
					for (const [route, expectedText, expectedFullName] of [
						["/", "EN", "English"],
						["/en/", "DE", "Deutsch"],
					]) {
						await browser.setViewport(375, 812);
						await browser.goto(`${srv.origin}${route}`);
						const m = await browser.eval(`(() => {
						const lang = document.querySelector("[data-phone-lang-link]");
						const menu = document.querySelector("details.phone-menu > summary");
						const header = document.querySelector("header");
						const langRect = lang?.getBoundingClientRect();
						const menuRect = menu?.getBoundingClientRect();
						const cards = document.querySelector("[data-overview-cards]")?.getBoundingClientRect();
						const ringEl = [...document.querySelectorAll(".ring-svg")].find((s) => s.getBoundingClientRect().width > 0);
						const ring = ringEl?.getBoundingClientRect();
						const supp = document.querySelector('[data-supplement-scope="home-areas"]')?.getBoundingClientRect();
						const debt = document.querySelector("[data-finance-stats-card]")?.getBoundingClientRect();
						const rows = new Set(
							[...header.querySelectorAll("a, summary, button")]
								.filter((el) => {
									const r = el.getBoundingClientRect();
									const s = getComputedStyle(el);
									return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && !el.closest("details:not([open]) > :not(summary)");
								})
								.map((el) => Math.round(el.getBoundingClientRect().top / 16)),
						);
						return {
							langText: lang?.textContent?.trim(),
							langAria: lang?.getAttribute("aria-label"),
							langW: langRect ? Math.round(langRect.width) : 0,
							langH: langRect ? Math.round(langRect.height) : 0,
							sameRowAsMenu: langRect && menuRect ? Math.abs(langRect.top - menuRect.top) <= 4 : false,
							headerRowCount: rows.size,
							cardsTop: cards ? Math.round(cards.top + window.scrollY) : null,
							cardsBottom: cards ? Math.round(cards.bottom + window.scrollY) : null,
							ringTop: ring ? Math.round(ring.top + window.scrollY) : null,
							ringBottom: ring ? Math.round(ring.bottom + window.scrollY) : null,
							suppH: supp ? Math.round(supp.height) : null,
							debtTop: debt ? Math.round(debt.top + window.scrollY) : null,
							overflow: document.documentElement.scrollWidth > window.innerWidth,
						};
					})()`);
						assert.equal(m.langText, expectedText, `${label} ${route}: phone language button text`);
						assert.ok(
							m.langAria?.includes(expectedFullName),
							`${label} ${route}: phone language aria-label must name "${expectedFullName}", got "${m.langAria}"`,
						);
						assert.ok(
							m.langW >= 44 && m.langH >= 44,
							`${label} ${route}: EN/DE touch target ${m.langW}x${m.langH} < 44px`,
						);
						assert.equal(m.sameRowAsMenu, true, `${label} ${route}: EN/DE must sit beside Menü on row 1`);
						assert.ok(m.headerRowCount <= 2, `${label} ${route}: header must have <= 2 rows, got ${m.headerRowCount}`);
						assert.ok(
							m.suppH !== null && m.suppH <= 110,
							`${label} ${route}: folded supplement disclosure height ${m.suppH}px > 110px`,
						);
						assert.ok(
							m.ringTop < m.cardsTop && m.cardsBottom < m.debtTop,
							`${label} ${route}: ring must stand first, followed by overview cards and then debt card`,
						);
						assert.ok(
							m.ringTop !== null && m.ringTop < 812,
							`${label} ${route}: ring must start inside the first screen (< 812 px), got y=${m.ringTop}`,
						);
						assert.equal(m.overflow, false, `${label} ${route}: horizontal overflow at 375px`);
					}
				}

				// 320 px narrow phone check.
				await browser.setViewport(320, 568);
				await browser.goto(`${srvFixture.origin}/`);
				const m320 = await browser.eval(`(() => {
				const lang = document.querySelector("[data-phone-lang-link]")?.getBoundingClientRect();
				return {
					w: lang ? Math.round(lang.width) : 0,
					h: lang ? Math.round(lang.height) : 0,
					overflow: document.documentElement.scrollWidth > window.innerWidth,
				};
			})()`);
				assert.ok(m320.w >= 44 && m320.h >= 44, `320px /: EN button ${m320.w}x${m320.h} < 44px`);
				assert.equal(m320.overflow, false, "320px /: horizontal overflow");
			},
		);

		await t.test(
			"Req 5 (Chromium print): closed <details> tables and supplement page tables print unclipped via CSS ::details-content and beforeprint fallback",
			async () => {
				await browser.setViewport(1280, 900);
				for (const route of ["/2026/", "/2026/einheit/produktbudget-11101/", "/statistik/"]) {
					await browser.goto(`${srvFixture.origin}${route}`);
					await browser.send("Emulation.setEmulatedMedia", { media: "print" });
					const printRes = await browser.eval(`(() => {
					const ds = [...document.querySelectorAll("main details")].filter((d) => d.querySelector("table"));
					const scrollers = [...document.querySelectorAll("main .table-wrap, main .table-scroll, main .stats-table-wrap")];
					return {
						details: ds.map((d) => ({
							open: d.open,
							detailsH: Math.round(d.getBoundingClientRect().height),
							visible: d.querySelector("table").checkVisibility({ contentVisibilityAuto: true }),
						})),
						scrollers: scrollers.map((el) => ({
							cls: el.className,
							overflowX: getComputedStyle(el).overflowX,
						})),
					};
				})()`);
					await browser.send("Emulation.setEmulatedMedia", { media: "screen" });
					assert.ok(printRes.details.length >= 1, `${route}: expected closed <details> containing tables`);
					for (const item of printRes.details) {
						assert.equal(item.open, false, `${route}: CSS ::details-content keeps DOM open=false`);
						assert.equal(item.visible, true, `${route}: table inside closed <details> must be visible in print`);
						assert.ok(item.detailsH > 100, `${route}: expanded print details height ${item.detailsH}px`);
					}
					for (const sc of printRes.scrollers) {
						assert.equal(sc.overflowX, "visible", `${route}: "${sc.cls}" must not clip overflow in print`);
					}
				}

				// Supplement pages (DE & EN): verify all supplement tables print unclipped (overflow-x: visible)
				// and that a closed <details> holding a table on the supplement page expands in print via both
				// CSS ::details-content and the beforeprint/afterprint fallback.
				for (const route of ["/2026/nachtrag/", "/en/2026/supplement/"]) {
					await browser.goto(`${srvFixture.origin}${route}`);
					const suppRes = await browser.eval(`(() => {
						const main = document.querySelector("main");
						const probe = document.createElement("details");
						probe.setAttribute("data-print-probe", "1");
						probe.innerHTML = "<summary>Supplement details</summary><table><tr><th>Row</th><td>1.234 €</td></tr><tr><th>Row 2</th><td>5.678 €</td></tr></table>";
						main.appendChild(probe);
						return {
							probeClosedInScreen: !probe.open,
							probeHiddenInScreen: !probe.querySelector("table").checkVisibility({ contentVisibilityAuto: true }),
						};
					})()`);
					assert.equal(suppRes.probeClosedInScreen, true, `${route}: probe <details> starts closed`);
					assert.equal(suppRes.probeHiddenInScreen, true, `${route}: probe table is hidden on screen`);

					await browser.send("Emulation.setEmulatedMedia", { media: "print" });
					const suppPrint = await browser.eval(`(() => {
						const scrollers = [...document.querySelectorAll("main .table-scroll")];
						const probe = document.querySelector("[data-print-probe]");
						return {
							tableCount: document.querySelectorAll("main .table-scroll table").length,
							scrollers: scrollers.map((el) => ({
								aria: el.getAttribute("aria-label"),
								overflowX: getComputedStyle(el).overflowX,
							})),
							probeOpen: probe.open,
							probeTableVisible: probe.querySelector("table").checkVisibility({ contentVisibilityAuto: true }),
							probeHeight: Math.round(probe.getBoundingClientRect().height),
						};
					})()`);
					await browser.send("Emulation.setEmulatedMedia", { media: "screen" });

					assert.ok(suppPrint.tableCount >= 3, `${route}: expected >= 3 supplement tables`);
					for (const sc of suppPrint.scrollers) {
						assert.equal(
							sc.overflowX,
							"visible",
							`${route}: .table-scroll ("${sc.aria}") must have overflow-x: visible in print, got "${sc.overflowX}"`,
						);
					}
					assert.equal(suppPrint.probeOpen, false, `${route}: CSS ::details-content keeps DOM open=false`);
					assert.equal(suppPrint.probeTableVisible, true, `${route}: folded table on supplement page must print`);
					assert.ok(suppPrint.probeHeight > 50, `${route}: expanded probe height ${suppPrint.probeHeight}px`);

					// Also verify beforeprint/afterprint fallback on the supplement page itself.
					const suppFallback = await browser.eval(`(() => {
						const origSupports = CSS.supports.bind(CSS);
						CSS.supports = () => false;
						const probe = document.querySelector("[data-print-probe]");
						window.dispatchEvent(new Event("beforeprint"));
						const openDuringPrint = probe.open;
						window.dispatchEvent(new Event("afterprint"));
						const closedAfterPrint = !probe.open;
						CSS.supports = origSupports;
						probe.remove();
						return { openDuringPrint, closedAfterPrint };
					})()`);
					assert.equal(suppFallback.openDuringPrint, true, `${route}: beforeprint fallback must open folded table`);
					assert.equal(suppFallback.closedAfterPrint, true, `${route}: afterprint fallback must restore closed state`);
				}

				// Verify beforeprint/afterprint JS fallback on /2026/ preserves user-opened <details>
				// AND restores state even when beforeprint fires twice before afterprint (Review 2 F2).
				await browser.goto(`${srvFixture.origin}/2026/`);
				const fallbackRes = await browser.eval(`(() => {
				const origSupports = CSS.supports.bind(CSS);
				CSS.supports = () => false;
				const tableDetails = [...document.querySelectorAll("main details")].filter((d) => d.querySelector("table"));
				const printNoteDetails = [...document.querySelectorAll("main details[data-print-expand]")].filter(
					(d) => d !== tableDetails[0],
				);
				const otherDetails = [...document.querySelectorAll("main details")].filter(
					(d) => !d.querySelector("table") && !d.hasAttribute("data-print-expand"),
				);
				// Manually open the first table <details> before print to verify it stays open after print.
				tableDetails[0].open = true;
				window.dispatchEvent(new Event("beforeprint"));
				// Fire beforeprint a second time before afterprint (e.g. print preview re-render).
				window.dispatchEvent(new Event("beforeprint"));
				const duringPrint = {
					allTableOpen: tableDetails.every((d) => d.open),
					allPrintNotesOpen: printNoteDetails.every((d) => d.open),
					otherStayClosed: otherDetails.every((d) => !d.open),
				};
				window.dispatchEvent(new Event("afterprint"));
				const afterPrint = {
					firstRemainsOpen: tableDetails[0].open,
					othersRestoredClosed: tableDetails.slice(1).every((d) => !d.open) && printNoteDetails.every((d) => !d.open),
				};
				CSS.supports = origSupports;
				return { duringPrint, afterPrint };
			})()`);
				assert.equal(
					fallbackRes.duringPrint.allTableOpen,
					true,
					"beforeprint fallback must open closed table <details>",
				);
				assert.equal(
					fallbackRes.duringPrint.allPrintNotesOpen,
					true,
					"beforeprint fallback must open closed [data-print-expand] note <details>",
				);
				assert.equal(
					fallbackRes.duringPrint.otherStayClosed,
					true,
					"beforeprint must leave glossary/other <details> closed",
				);
				assert.equal(fallbackRes.afterPrint.firstRemainsOpen, true, "afterprint must keep user-opened <details> open");
				assert.equal(
					fallbackRes.afterPrint.othersRestoredClosed,
					true,
					"afterprint must close fallback-opened <details> even after repeated beforeprint",
				);
			},
		);

		await t.test("Req 6 (Chromium keyboard): directory skip link jumps over A–Z letters to #dir-entries", async () => {
			await browser.setViewport(1280, 900);
			for (const route of ["/2026/verzeichnis/", "/en/2026/index/"]) {
				await browser.goto(`${srvFixture.origin}${route}`);
				const res = await browser.eval(`(() => {
					const skip = document.querySelector("[data-directory-skip-alpha]");
					const alpha = document.querySelector("[data-directory-alpha]");
					if (!skip || !alpha) return { ok: false };
					skip.focus();
					const focusedRect = skip.getBoundingClientRect();
					skip.click();
					return {
						ok: true,
						href: skip.getAttribute("href"),
						focusedW: Math.round(focusedRect.width),
						focusedH: Math.round(focusedRect.height),
						onScreen: focusedRect.left >= 0 && focusedRect.top >= 0,
						beforeAlphaInDom: Boolean(skip.compareDocumentPosition(alpha) & Node.DOCUMENT_POSITION_FOLLOWING),
						activeId: document.activeElement?.id,
						hash: window.location.hash,
					};
				})()`);
				assert.equal(res.ok, true, `${route}: missing directory skip link`);
				assert.equal(res.href, "#dir-entries");
				assert.equal(res.beforeAlphaInDom, true, `${route}: skip link must precede A–Z nav in DOM`);
				assert.ok(res.focusedH >= 44 && res.onScreen, `${route}: focused skip link must be visible >= 44px`);
				assert.equal(res.hash, "#dir-entries", `${route}: clicking skip link must navigate to #dir-entries`);
				assert.equal(
					res.activeId,
					"dir-entries",
					`${route}: clicking skip link must genuinely move focus to #dir-entries without manual target.focus()`,
				);
			}
		});

		await t.test(
			"Req 7 & a11y (Chromium 375px & 1280px, light & dark): zero standalone '…' lines on income ring, live AXTree names/roles, full-page WCAG contrast, DOM a11y invariants, and zero overflow",
			async (st) => {
				for (const route of ["/2026/einnahmen/", "/en/2026/income/"]) {
					await browser.setViewport(1280, 900);
					await browser.goto(`${srvFixture.origin}${route}`);
					const standaloneEllipses = await browser.eval(`(() => {
					return [...document.querySelectorAll(".ring-svg text tspan")]
						.map((el) => el.textContent.trim())
						.filter((txt) => txt === "…" || txt === "...");
				})()`);
					assert.deepEqual(standaloneEllipses, [], `${route}: ring SVG must have no standalone "…" line`);
				}

				// Broad viewport & theme sweep (375 & 1280, light & dark) across 10 routes:
				// overflow, duplicate IDs, ARIA IDREFs, aria-hidden focusables, valid lang,
				// landmark structure & unique nav labels, heading hierarchy, target sizes,
				// live Chromium Accessibility.getFullAXTree names/roles (including nested lang spans),
				// and full-page computed WCAG 2.1 AA contrast across visible text & controls.
				const auditRoutes = [
					"/",
					"/en/",
					"/2026/",
					"/2026/nachtrag/",
					"/daten/",
					"/statistik/",
					"/2026/verzeichnis/",
					"/en/2026/index/",
					"/en/2026/task/area-1/",
					"/en/2026/unit/produktbudget-11101/",
				];
				const axe = await loadAxeCoreSource();
				const axeSource = axe?.source ?? null;
				if (!axeSource) {
					await st.test("axe-core sweep (skipped: bundle not installed)", (axeSub) => {
						axeSub.skip(
							"axe-core bundle not installed; install axe-core or set AXE_CORE_PATH (set REQUIRE_AXE=1 to fail)",
						);
					});
				}
				for (const [vw, vh] of [
					[375, 812],
					[1280, 900],
				]) {
					await browser.setViewport(vw, vh);
					for (const route of auditRoutes) {
						await browser.goto(`${srvFixture.origin}${route}`);
						const isEn = route.startsWith("/en/");
						for (const theme of ["light", "dark"]) {
							await browser.send("Emulation.setEmulatedMedia", {
								features: [{ name: "prefers-color-scheme", value: theme }],
							});
							if (axeSource) {
								await browser.eval(`(() => {
									document.documentElement.dataset.theme = ${JSON.stringify(theme)};
									if (!window.axe) {
										const s = document.createElement("script");
										s.textContent = ${JSON.stringify(axeSource)};
										document.head.appendChild(s);
									}
								})()`);
								const axeViolations = await browser.eval(`(async () => {
									const res = await window.axe.run(document, {
										runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"] },
									});
									return res.violations.map((v) => ({
										id: v.id,
										impact: v.impact,
										nodes: v.nodes.slice(0, 3).map((n) => n.html.slice(0, 120)),
									}));
								})()`);
								assert.deepEqual(axeViolations, [], `${route}@${vw} (${theme}): axe-core violations`);
							}
							const check = await browser.eval(`(() => {
							document.documentElement.dataset.theme = ${JSON.stringify(theme)};
							const domIssues = [];

							// 1. Duplicate IDs (WCAG 4.1.1 / duplicate-id)
							const idCounts = new Map();
							for (const el of document.querySelectorAll("[id]")) {
								idCounts.set(el.id, (idCounts.get(el.id) ?? 0) + 1);
							}
							for (const [id, count] of idCounts) {
								if (count > 1) domIssues.push("duplicate-id:" + id + "(" + count + ")");
							}

							// 2. Valid ARIA IDREFs
							for (const attr of ["aria-labelledby", "aria-describedby", "aria-controls"]) {
								for (const el of document.querySelectorAll("[" + attr + "]")) {
									for (const ref of el.getAttribute(attr).trim().split(/\\s+/)) {
										if (ref && !document.getElementById(ref)) domIssues.push("broken-" + attr + ":" + ref);
									}
								}
							}

							// 3. No focusable descendants inside aria-hidden="true" (aria-hidden-focus)
							for (const el of document.querySelectorAll("[aria-hidden=true]")) {
								for (const desc of el.querySelectorAll("a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]")) {
									if (desc.tabIndex >= 0) domIssues.push("aria-hidden-focus:" + desc.tagName);
								}
							}

							// 4. Valid BCP-47 lang attributes on <html> and descendants
							const htmlLang = document.documentElement.getAttribute("lang");
							if (!htmlLang || !/^(de|en)(-[A-Z]{2})?$/i.test(htmlLang)) domIssues.push("html-lang:" + htmlLang);
							for (const el of document.querySelectorAll("[lang]")) {
								const l = el.getAttribute("lang");
								if (!l || !/^(de|en)(-[A-Z]{2})?$/i.test(l)) domIssues.push("invalid-lang:" + l);
							}

							// 5. Landmark structure & unique accessible names for visible <nav>
							const mains = [...document.querySelectorAll("main")];
							if (mains.length !== 1) domIssues.push("main-count:" + mains.length);
							if (mains[0]?.closest("header, nav, footer, aside")) domIssues.push("main-nested");
							const navLabels = new Map();
							for (const nav of document.querySelectorAll("nav")) {
								const r = nav.getBoundingClientRect();
								const s = getComputedStyle(nav);
								if (r.width === 0 || r.height === 0 || s.display === "none") continue;
								const lbl = (nav.getAttribute("aria-label") || nav.getAttribute("aria-labelledby") || "").trim();
								if (!lbl) domIssues.push("unnamed-nav:" + nav.className);
								else navLabels.set(lbl, (navLabels.get(lbl) ?? 0) + 1);
							}
							for (const [lbl, count] of navLabels) {
								if (count > 1) domIssues.push("dup-nav-label:" + lbl + "(" + count + ")");
							}

							// 6. Heading hierarchy: no empty headings, no skipped levels
							const headings = [...document.querySelectorAll("h1,h2,h3,h4,h5,h6")].filter((h) => {
								const r = h.getBoundingClientRect();
								return r.width > 0 && r.height > 0 && getComputedStyle(h).display !== "none";
							});
							let prevLvl = 0;
							for (const h of headings) {
								const lvl = Number(h.tagName[1]);
								if (!h.textContent.trim()) domIssues.push("empty-heading:" + h.tagName);
								if (prevLvl > 0 && lvl > prevLvl + 1) domIssues.push("heading-skip:h" + prevLvl + "->h" + lvl);
								prevLvl = lvl;
							}

							// 7. Full-page computed WCAG 2.1 AA contrast across ALL visible text & controls
							const canvas = document.createElement("canvas");
							canvas.width = 1;
							canvas.height = 1;
							const ctx = canvas.getContext("2d", { willReadFrequently: true });
							const parseRgba = (cssColor) => {
								ctx.clearRect(0, 0, 1, 1);
								ctx.fillStyle = cssColor;
								ctx.fillRect(0, 0, 1, 1);
								const [r, g, b, a] = ctx.getImageData(0, 0, 1, 1).data;
								return [r, g, b, a / 255];
							};
							const blendOver = (fg, bg) => {
								const a = fg[3];
								return [
									Math.round(fg[0] * a + bg[0] * (1 - a)),
									Math.round(fg[1] * a + bg[1] * (1 - a)),
									Math.round(fg[2] * a + bg[2] * (1 - a)),
									1,
								];
							};
							const effectiveBg = (el) => {
								const layers = [];
								let cur = el;
								while (cur && cur.nodeType === 1) {
									const rgba = parseRgba(getComputedStyle(cur).backgroundColor);
									if (rgba[3] > 0) layers.push(rgba);
									if (rgba[3] >= 0.999) break;
									cur = cur.parentElement;
								}
								let acc = ${JSON.stringify(theme)} === "dark" ? [15, 23, 42, 1] : [255, 255, 255, 1];
								for (let i = layers.length - 1; i >= 0; i--) acc = blendOver(layers[i], acc);
								return acc;
							};
							const relLum = ([r, g, b]) => {
								const lin = [r, g, b].map((c) => {
									const s = c / 255;
									return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
								});
								return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
							};
							const contrastOf = (el) => {
								const bg = effectiveBg(el);
								const fg = blendOver(parseRgba(getComputedStyle(el).color), bg);
								const l1 = relLum(fg);
								const l2 = relLum(bg);
								return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
							};

							const contrastFailures = [];
							const textNodes = document.querySelectorAll(
								"header a, header button, header summary, main a, main button, main summary, main h1, main h2, main h3, main p, main dt, main dd, main th, main td, main li, main label, [role=note], footer a, footer p",
							);
							for (const el of textNodes) {
								if (el.closest(".sr-only, [aria-hidden=true], details:not([open]) > :not(summary), svg")) continue;
								const s = getComputedStyle(el);
								const r = el.getBoundingClientRect();
								if (r.width < 2 || r.height < 2 || s.visibility === "hidden" || s.display === "none" || parseFloat(s.opacity) === 0) continue;
								const hasDirectText = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim().length > 0);
								if (!hasDirectText) continue;
								const ratio = contrastOf(el);
								const fontSize = parseFloat(s.fontSize);
								const fontWeight = Number.parseInt(s.fontWeight, 10) || 400;
								const minReq = fontSize >= 24 || (fontSize >= 18.67 && fontWeight >= 700) ? 3.0 : 4.5;
								if (ratio < minReq) {
									contrastFailures.push({
										el: el.tagName + "." + String(el.className || "").slice(0, 32),
										text: el.textContent?.trim().slice(0, 40),
										ratio: Number(ratio.toFixed(2)),
										minReq,
									});
								}
							}
							const dirSkip = document.querySelector("[data-directory-skip-alpha]");
							if (dirSkip) {
								dirSkip.focus();
								const ratio = contrastOf(dirSkip);
								if (ratio < 4.5) {
									contrastFailures.push({
										el: "[data-directory-skip-alpha]:focus",
										text: dirSkip.textContent?.trim(),
										ratio: Number(ratio.toFixed(2)),
										minReq: 4.5,
									});
								}
								dirSkip.blur();
								window.scrollTo(0, 0);
							}

							return {
								overflow: document.documentElement.scrollWidth > window.innerWidth,
								h1Count: document.querySelectorAll("h1").length,
								mainCount: mains.length,
								domIssues,
								contrastFailures,
							};
						})()`);
							assert.equal(check.overflow, false, `${route}@${vw} (${theme}): horizontal overflow`);
							assert.equal(check.h1Count, 1, `${route}@${vw} (${theme}): expected exactly 1 H1`);
							assert.equal(check.mainCount, 1, `${route}@${vw} (${theme}): expected exactly 1 <main>`);
							assert.deepEqual(check.domIssues, [], `${route}@${vw} (${theme}): DOM accessibility invariant failures`);
							assert.deepEqual(
								check.contrastFailures,
								[],
								`${route}@${vw} (${theme}): full-page WCAG AA contrast failures`,
							);

							const ax = await browser.send("Accessibility.getFullAXTree");
							const liveNodes = ax.nodes.filter((n) => !n.ignored);
							const interactiveRoles = new Set(["link", "button", "textbox", "combobox", "radio", "checkbox"]);
							const unnamedInteractive = liveNodes
								.filter((n) => interactiveRoles.has(n.role?.value) && !(n.name?.value ?? "").trim())
								.map((n) => ({ role: n.role?.value, nodeId: n.nodeId }));
							assert.deepEqual(
								unnamedInteractive,
								[],
								`${route}@${vw} (${theme}): unnamed interactive controls in Chromium AXTree`,
							);

							const linkNames = new Set(
								liveNodes.filter((n) => n.role?.value === "link").map((n) => (n.name?.value ?? "").trim()),
							);
							if (vw === 375) {
								const expectedLangName = isEn ? "DE (Deutsch)" : "EN (English)";
								assert.ok(
									linkNames.has(expectedLangName),
									`${route}@375 (${theme}): AXTree must expose phone language link "${expectedLangName}"`,
								);
							}
							if (route === "/" || route === "/en/") {
								// hh-ui-notices Req 4: supplement notice on / is a closed <details data-supplement-notice> below the ring.
								const hasSuppDisclosure = liveNodes.some(
									(n) =>
										n.role?.value === "DisclosureTriangle" &&
										(isEn ? /supplement/i : /nachtrag/i).test(n.name?.value ?? ""),
								);
								assert.equal(
									hasSuppDisclosure,
									true,
									`${route}@${vw} (${theme}): AXTree must expose folded supplement disclosure summary`,
								);
							}
							if (route === "/2026/verzeichnis/" || route === "/en/2026/index/") {
								const hasSkipLink = [...linkNames].some((name) =>
									isEn ? /skip/i.test(name) && /a–z|letters|index/i.test(name) : /überspringen/i.test(name),
								);
								assert.equal(hasSkipLink, true, `${route}@${vw} (${theme}): AXTree must expose directory skip link`);
							}
							if (route === "/en/" && vw === 1280) {
								assert.ok(
									linkNames.has("Central administration"),
									`${route}@1280 (${theme}): AXTree must expose English area link "Central administration"`,
								);
							}
							if (route === "/en/2026/unit/produktbudget-11101/" && vw === 1280) {
								assert.ok(
									linkNames.has("Central administration (Innere Verwaltung) (By task)"),
									`${route}@1280 (${theme}): AXTree breadcrumb link with nested <span lang="de"> must expose full concatenated name`,
								);
							}
						}
					}
				}
				await browser.send("Emulation.setEmulatedMedia", { features: [] });
			},
		);
	} finally {
		if (browser) await browser.close();
		if (srvFixture) await srvFixture.close();
		if (srvRealistic) await srvRealistic.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});
