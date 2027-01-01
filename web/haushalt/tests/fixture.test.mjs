// Validates every frozen API fixture file against spec/api/haushalt.openapi.yaml
// using AJV (JSON Schema Draft 2020-12) and verifies tree summation invariants.

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readdir, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import YAML from "yaml";
import { computeFiscalYears } from "../scripts/gen-fixture-years.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture/api");
const populationFixtureRoot = path.join(pkgRoot, "tests/fixture/population/api");
const financeStatsFixtureRoot = path.join(pkgRoot, "tests/fixture/finanzstatistik/api");
const multiFixtureRoot = path.join(pkgRoot, "tests/fixture-multi/api");
const accountsFixtureRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const taxesFixtureRoot = path.join(pkgRoot, "tests/fixture-taxes/api");
const specPath = path.resolve(pkgRoot, "../../spec/api/haushalt.openapi.yaml");
const populationSpecPath = path.resolve(pkgRoot, "../../spec/api/bevoelkerung.openapi.yaml");
const financeStatsSpecPath = path.resolve(pkgRoot, "../../spec/api/finanzstatistik.openapi.yaml");

const OPENAPI_DOC_ID = "https://malenter.de/spec/haushalt.openapi.json";
const POPULATION_OPENAPI_DOC_ID = "https://malenter.de/spec/bevoelkerung.openapi.json";
const FINANCE_STATS_OPENAPI_DOC_ID = "https://malenter.de/spec/finanzstatistik.openapi.json";

const POPULATION_ROUTE_SCHEMAS = [
	{ pattern: /^v1\/population\.json$/, schema: "PopulationAreaList" },
	{ pattern: /^v1\/population\/[0-9]{12}\.json$/, schema: "Population" },
];

const FINANCE_STATS_ROUTE_SCHEMAS = [
	{ pattern: /^v1\/finance-stats\.json$/, schema: "FinanceStatsAreaList" },
	{ pattern: /^v1\/finance-stats\/[0-9]{12}\.json$/, schema: "FinanceStats" },
];

const ROUTE_SCHEMAS = [
	{ pattern: /^v1\/budget\.json$/, schema: "BudgetList" },
	{ pattern: /^v1\/budget\/[0-9]{12}\.json$/, schema: "Budget" },
	{ pattern: /^v1\/budget\/[0-9]{12}\/documents\.json$/, schema: "DocumentList" },
	{ pattern: /^v1\/budget\/[0-9]{12}\/tax-overview\.json$/, schema: "TaxOverview" },
	{ pattern: /^v1\/budget\/[0-9]{12}\/schedules\.json$/, schema: "StatutorySchedules" },
	{ pattern: /^v1\/budget\/[0-9]{12}\/topics\.json$/, schema: "TopicList" },
	{ pattern: /^v1\/budget\/[0-9]{12}\/series\.json$/, schema: "SeriesList" },
	{ pattern: /^v1\/budget\/[0-9]{12}\/supplements\.json$/, schema: "Supplements" },
	{ pattern: /^v1\/budget\/[0-9]{12}\/caveats\.json$/, schema: "Caveats" },
	{ pattern: /^v1\/budget\/[0-9]{12}\/comparisons\/[0-9]{4}\.json$/, schema: "YearComparisons" },
	{ pattern: /^v1\/budget\/[0-9]{12}\/flow\/[0-9]{4}\.json$/, schema: "MoneyFlow" },
	{ pattern: /^v1\/budget\/[0-9]{12}\/investments\/[0-9]{4}\.json$/, schema: "Investments" },
	{ pattern: /^v1\/budget\/[0-9]{12}\/accounts\/[0-9]{4}\.json$/, schema: "AnnualAccounts" },
	{ pattern: /^v1\/budget\/[0-9]{12}\/income\/[0-9]{4}\.json$/, schema: "Income" },
	{ pattern: /^v1\/budget\/[0-9]{12}\/plans\/[0-9]{4}\.json$/, schema: "Plan" },
	{ pattern: /^v1\/budget\/[0-9]{12}\/plans\/[0-9]{4}\/original\.json$/, schema: "Plan" },
	{ pattern: /^v1\/budget\/[0-9]{12}\/plans\/[0-9]{4}\/lenses\/(task|department)\.json$/, schema: "LensTree" },
	{
		pattern: /^v1\/budget\/[0-9]{12}\/plans\/[0-9]{4}\/original\/lenses\/(task|department)\.json$/,
		schema: "LensTree",
	},
	{ pattern: /^v1\/budget\/[0-9]{12}\/plans\/[0-9]{4}\/units\/[a-z0-9]+(-[a-z0-9]+)*\.json$/, schema: "UnitDetail" },
];

async function collectJsonFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const fullPath = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectJsonFiles(fullPath, baseDir)));
		} else if (entry.isFile() && entry.name.endsWith(".json")) {
			files.push(path.relative(baseDir, fullPath).split(path.sep).join("/"));
		}
	}
	return files.sort();
}

async function buildValidator(yamlPath = specPath, docId = OPENAPI_DOC_ID) {
	const specText = await readFile(yamlPath, "utf8");
	const spec = YAML.parse(specText);
	const ajv = new Ajv2020({ allErrors: true, strict: true });
	addFormats(ajv);
	ajv.addKeyword("components");
	ajv.addSchema({
		$id: docId,
		components: { schemas: spec.components.schemas },
	});
	return (schemaName) => {
		const validate = ajv.getSchema(`${docId}#/components/schemas/${schemaName}`);
		assert.ok(validate, `Expected OpenAPI schema "${schemaName}" to compile`);
		return validate;
	};
}

test("every fixture file matches its OpenAPI schema (draft 2020-12)", async () => {
	const getValidator = await buildValidator();
	for (const root of [fixtureRoot, multiFixtureRoot, accountsFixtureRoot, taxesFixtureRoot]) {
		const files = await collectJsonFiles(root);
		assert.ok(files.length > 0, `Fixture directory must not be empty: ${root}`);

		for (const relPath of files) {
			const match = ROUTE_SCHEMAS.find((route) => route.pattern.test(relPath));
			assert.ok(match, `Unexpected fixture file path without matching frozen OpenAPI route: ${relPath}`);
			const payload = JSON.parse(await readFile(path.join(root, relPath), "utf8"));
			const validate = getValidator(match.schema);
			const valid = validate(payload);
			assert.equal(
				valid,
				true,
				`Schema validation failed for ${relPath} (${match.schema}): ${JSON.stringify(validate.errors, null, 2)}`,
			);
		}
	}

	// Confirm additionalProperties: false from the OpenAPI contract is enforced.
	const budgetList = JSON.parse(await readFile(path.join(fixtureRoot, "v1/budget.json"), "utf8"));
	const validateBudgetList = getValidator("BudgetList");
	assert.equal(validateBudgetList({ ...budgetList, unexpected_extra_field: true }), false);
});

test("multi-municipality fixture holds two distinct invented municipalities with consistent lens sums", async () => {
	const budgetList = JSON.parse(await readFile(path.join(multiFixtureRoot, "v1/budget.json"), "utf8"));
	assert.equal(budgetList.budgets.length, 2);
	const arsList = budgetList.budgets.map((entry) => entry.area.ars);
	assert.deepEqual(arsList, ["999990000000", "999990000002"]);

	for (const entry of budgetList.budgets) {
		const ars = entry.area.ars;
		const budget = JSON.parse(await readFile(path.join(multiFixtureRoot, `v1/budget/${ars}.json`), "utf8"));
		assert.deepEqual(
			budget.years,
			computeFiscalYears(budget.plans),
			`multi-fixture ${ars}: budget.years must match computeFiscalYears(budget.plans)`,
		);
		const plan = JSON.parse(await readFile(path.join(multiFixtureRoot, `v1/budget/${ars}/plans/2026.json`), "utf8"));
		for (const lens of plan.lenses) {
			const tree = JSON.parse(
				await readFile(path.join(multiFixtureRoot, `v1/budget/${ars}/plans/2026/lenses/${lens}.json`), "utf8"),
			);
			assert.deepEqual(tree.nodes[0].figures, plan.totals, `${ars}/${lens}: root must match plan.totals`);
			assert.deepEqual(tree.nodes[0].figures, budget.plans[0].totals, `${ars}/${lens}: root must match budget`);
		}
	}
});

test("fixture meets structural requirements and every lens tree sums to its parents", async () => {
	const budgetList = JSON.parse(await readFile(path.join(fixtureRoot, "v1/budget.json"), "utf8"));
	assert.equal(budgetList.budgets.length, 1);
	const { area, plan_years: planYears } = budgetList.budgets[0];
	assert.equal(area.ars, "999990000000");
	assert.equal(area.name, "Musterstadt");
	assert.deepEqual(planYears, [2026, 2025]);

	const budget = JSON.parse(await readFile(path.join(fixtureRoot, `v1/budget/${area.ars}.json`), "utf8"));
	assert.deepEqual(
		budget.plans.map((p) => p.plan_year),
		[2026, 2025],
	);
	assert.ok(Array.isArray(budget.years) && budget.years.length > 0, "fixture budget must hold years");
	assert.deepEqual(
		budget.years,
		computeFiscalYears(budget.plans),
		"fixture budget.years must match computeFiscalYears(budget.plans)",
	);
	assert.deepEqual(
		budget.years.map((y) => [y.fiscal_year, y.status]),
		[
			[2023, "actual"],
			[2024, "actual"],
			[2025, "plan"],
			[2026, "plan"],
			[2027, "planning"],
		],
	);

	for (const [planIdx, planYear] of planYears.entries()) {
		const plan = JSON.parse(
			await readFile(path.join(fixtureRoot, `v1/budget/${area.ars}/plans/${planYear}.json`), "utf8"),
		);
		assert.deepEqual(plan.lenses, ["task", "department"]);

		for (const lens of plan.lenses) {
			const tree = JSON.parse(
				await readFile(path.join(fixtureRoot, `v1/budget/${area.ars}/plans/${planYear}/lenses/${lens}.json`), "utf8"),
			);
			assert.ok(tree.nodes.length > 0);
			assert.equal(tree.nodes[0].kind, "root");
			assert.equal(tree.nodes[0].parent, null);

			const byId = new Map();
			const childrenByParent = new Map();
			for (const node of tree.nodes) {
				if (node.parent !== null) {
					assert.ok(
						byId.has(node.parent),
						`${planYear}/${lens}: parent "${node.parent}" must appear before "${node.id}"`,
					);
					const siblings = childrenByParent.get(node.parent) ?? [];
					siblings.push(node);
					childrenByParent.set(node.parent, siblings);
				}
				byId.set(node.id, node);
			}

			// Every parent node's figures must equal the sum of its direct children's figures.
			for (const [parentId, children] of childrenByParent.entries()) {
				const parent = byId.get(parentId);
				for (let colIdx = 0; colIdx < parent.figures.length; colIdx++) {
					const expected = parent.figures[colIdx];
					let incomeSum = 0;
					let expensesSum = 0;
					let resultSum = 0;
					for (const child of children) {
						const fig = child.figures[colIdx];
						assert.equal(fig.fiscal_year, expected.fiscal_year);
						assert.equal(fig.role, expected.role);
						incomeSum += fig.income ?? 0;
						expensesSum += fig.expenses ?? 0;
						resultSum += fig.result ?? 0;
					}
					assert.equal(
						expected.income,
						incomeSum,
						`${planYear}/${lens}: node "${parentId}" income mismatch for ${expected.fiscal_year}`,
					);
					assert.equal(
						expected.expenses,
						expensesSum,
						`${planYear}/${lens}: node "${parentId}" expenses mismatch for ${expected.fiscal_year}`,
					);
					assert.equal(
						expected.result,
						resultSum,
						`${planYear}/${lens}: node "${parentId}" result mismatch for ${expected.fiscal_year}`,
					);
					assert.equal(
						expected.result,
						expected.income - expected.expenses,
						`${planYear}/${lens}: node "${parentId}" result != income - expenses for ${expected.fiscal_year}`,
					);
				}
			}

			assert.deepEqual(tree.nodes[0].figures, plan.totals, `${planYear}/${lens}: root figures must match plan.totals`);
			assert.deepEqual(
				tree.nodes[0].figures,
				budget.plans[planIdx].totals,
				`${planYear}/${lens}: root figures must match budget totals`,
			);

			if (lens === "task" && planYear === 2026) {
				const areas = tree.nodes.filter((n) => n.kind === "area");
				const groups = tree.nodes.filter((n) => n.kind === "group");
				const units = tree.nodes.filter((n) => n.kind === "unit");
				const unassigned = tree.nodes.filter((n) => n.kind === "unassigned");
				assert.ok(areas.length >= 2, "task lens must have at least 2 product areas");
				assert.ok(groups.length >= 3, "task lens must have at least 3 product groups");
				assert.ok(units.length >= 5, "task lens must have at least 5 units");
				assert.equal(unassigned.length, 1, "task lens must have an unassigned node");

				let unitWithBothTables = 0;
				let unitWithDetailedItems = 0;
				let unitWithChildren = 0;
				for (const unitNode of units) {
					assert.ok(unitNode.unit, `unit node "${unitNode.id}" must carry unit metadata`);
					const detail = JSON.parse(
						await readFile(
							path.join(fixtureRoot, `v1/budget/${area.ars}/plans/${planYear}/units/${unitNode.unit.slug}.json`),
							"utf8",
						),
					);
					const statements = new Set(detail.tables.map((t) => t.statement));
					if (statements.has("result") && statements.has("financial")) {
						unitWithBothTables += 1;
					}
					if (detail.tables.some((t) => t.detailed && t.lines.some((line) => line.item !== null))) {
						unitWithDetailedItems += 1;
					}
					if (detail.children.length > 0) {
						unitWithChildren += 1;
					}
				}
				assert.ok(unitWithBothTables >= 1, "at least one unit must carry both result and financial tables");
				assert.ok(unitWithDetailedItems >= 1, "at least one unit must carry a detailed table with items");
				assert.ok(unitWithChildren >= 1, "at least one unit must have units below it");
				const maxSiblings = Math.max(...[...childrenByParent.values()].map((list) => list.length));
				assert.ok(maxSiblings > 7, "task lens must include a level with more than seven children");
			}
		}
	}
});

test("population fixture validates against bevoelkerung.openapi.yaml and has generated types", async () => {
	const getPopValidator = await buildValidator(populationSpecPath, POPULATION_OPENAPI_DOC_ID);
	const files = await collectJsonFiles(populationFixtureRoot);
	assert.deepEqual(files, ["v1/population.json", "v1/population/999990000000.json"]);

	for (const relPath of files) {
		const match = POPULATION_ROUTE_SCHEMAS.find((route) => route.pattern.test(relPath));
		assert.ok(match, `Unexpected population fixture file: ${relPath}`);
		const payload = JSON.parse(await readFile(path.join(populationFixtureRoot, relPath), "utf8"));
		const validate = getPopValidator(match.schema);
		assert.equal(
			validate(payload),
			true,
			`Population schema validation failed for ${relPath} (${match.schema}): ${JSON.stringify(validate.errors, null, 2)}`,
		);
	}

	const popList = JSON.parse(await readFile(path.join(populationFixtureRoot, "v1/population.json"), "utf8"));
	assert.equal(getPopValidator("PopulationAreaList")({ ...popList, unexpected_extra: true }), false);
	assert.equal(popList.areas[0].ars, "999990000000");
	assert.equal(popList.areas[0].name, "Musterstadt");

	const pop = JSON.parse(await readFile(path.join(populationFixtureRoot, "v1/population/999990000000.json"), "utf8"));
	assert.ok(pop.figures.length >= 4, "population fixture should span multiple years");
	const bases = new Set(pop.figures.map((f) => f.basis));
	assert.ok(
		bases.has("Zensus 2011") && bases.has("Zensus 2022"),
		"population fixture must include the 2011/2022 census break",
	);

	// Generated TypeScript contract for bevoelkerung.openapi.yaml must exist and declare getPopulation.
	const schemaText = await readFile(path.join(pkgRoot, "src/lib/api/population-schema.d.ts"), "utf8");
	assert.match(schemaText, /\bgetPopulation\b/);
	assert.match(schemaText, /\blistPopulationAreas\b/);
});

test("finance-statistics fixture validates against finanzstatistik.openapi.yaml, has generated types, check script and workflow wiring", async () => {
	const getStatsValidator = await buildValidator(financeStatsSpecPath, FINANCE_STATS_OPENAPI_DOC_ID);
	const files = await collectJsonFiles(financeStatsFixtureRoot);
	assert.deepEqual(files, ["v1/finance-stats.json", "v1/finance-stats/999990000000.json"]);

	for (const relPath of files) {
		const match = FINANCE_STATS_ROUTE_SCHEMAS.find((route) => route.pattern.test(relPath));
		assert.ok(match, `Unexpected finance-statistics fixture file: ${relPath}`);
		const payload = JSON.parse(await readFile(path.join(financeStatsFixtureRoot, relPath), "utf8"));
		const validate = getStatsValidator(match.schema);
		assert.equal(
			validate(payload),
			true,
			`FinanceStats schema validation failed for ${relPath} (${match.schema}): ${JSON.stringify(validate.errors, null, 2)}`,
		);
	}

	const statsList = JSON.parse(await readFile(path.join(financeStatsFixtureRoot, "v1/finance-stats.json"), "utf8"));
	assert.equal(getStatsValidator("FinanceStatsAreaList")({ ...statsList, unexpected_extra: true }), false);
	assert.equal(statsList.areas[0].ars, "999990000000");
	assert.equal(statsList.areas[0].name, "Musterstadt");

	const stats = JSON.parse(
		await readFile(path.join(financeStatsFixtureRoot, "v1/finance-stats/999990000000.json"), "utf8"),
	);
	const byCode = new Map(stats.indicators.map((ind) => [ind.code, ind]));
	const debtCoreTotal = byCode.get("debt_core_total");
	const debtNonPublic = byCode.get("debt_non_public_total");
	assert.ok(debtCoreTotal, "fixture must include debt_core_total for 2022–2024");
	assert.deepEqual(
		debtCoreTotal.values.map((v) => v.fiscal_year),
		[2022, 2023, 2024],
		"debt_core_total must cover 2022–2024 and exclude 2021",
	);
	assert.ok(debtNonPublic, "fixture must include debt_non_public_total including 2021");
	assert.ok(
		debtNonPublic.values.some((v) => v.fiscal_year === 2021),
		"debt_non_public_total must cover 2021",
	);

	// Generated TypeScript contract for finanzstatistik.openapi.yaml must exist.
	const schemaText = await readFile(path.join(pkgRoot, "src/lib/api/finance-stats-schema.d.ts"), "utf8");
	assert.match(schemaText, /\bgetFinanceStats\b/);
	assert.match(schemaText, /\blistFinanceStatsAreas\b/);

	// package.json check script passes FINANZSTATISTIK_API_DIR to the fixture build.
	const pkg = JSON.parse(await readFile(path.join(pkgRoot, "package.json"), "utf8"));
	assert.match(
		pkg.scripts.check,
		/FINANZSTATISTIK_API_DIR=tests\/fixture\/finanzstatistik\/api/,
		"package.json check script must set FINANZSTATISTIK_API_DIR to fixture",
	);

	// F3: parse .github/workflows/haushalt.yml as YAML and verify finance_stats input, step guards,
	// env wiring, ordering (fetch < check < build < upload < smoke), copy path, and smoke check.
	const workflowRaw = await readFile(path.join(repoRoot, ".github/workflows/haushalt.yml"), "utf8");
	const workflowDoc = YAML.parse(workflowRaw);
	const fsInput = workflowDoc?.on?.workflow_dispatch?.inputs?.finance_stats;
	assert.ok(fsInput, "workflow must define on.workflow_dispatch.inputs.finance_stats");
	assert.equal(fsInput.type, "string", "finance_stats input must have type string");
	assert.equal(fsInput.required, false, "finance_stats input must be optional");
	assert.equal(fsInput.default, "", "finance_stats input default must be empty string");

	const steps = workflowDoc?.jobs?.deploy?.steps ?? [];
	const fetchIdx = steps.findIndex(
		(s) => typeof s.run === "string" && s.run.includes("finanzstatistik-release.tar.gz"),
	);
	const checkIdx = steps.findIndex(
		(s) =>
			typeof s.run === "string" &&
			s.run.includes("pnpm --dir web/_shared run check") &&
			s.run.includes("pnpm --dir web/haushalt run check"),
	);
	const buildIdx = steps.findIndex((s) => s.name === "Build from the release");
	const uploadIdx = steps.findIndex((s) => s.name === "Upload dist/");
	const smokeIdx = steps.findIndex((s) => s.name === "Smoke test");

	assert.ok(fetchIdx >= 0, "workflow must include finance-statistics fetch step");
	assert.ok(checkIdx > fetchIdx, "finance-statistics fetch step must run before package check");
	assert.ok(buildIdx > checkIdx, "Build from the release must run after package check");
	assert.ok(uploadIdx > buildIdx, "Upload dist/ must run after Build from the release");
	assert.ok(smokeIdx > uploadIdx, "Smoke test must run after Upload dist/");

	const fetchStep = steps[fetchIdx];
	assert.match(
		String(fetchStep.if ?? ""),
		/inputs\.finance_stats\s*!=\s*''/,
		"fetch step must guard on inputs.finance_stats",
	);
	assert.match(
		String(fetchStep.env?.TAG ?? ""),
		/^\$\{\{\s*inputs\.finance_stats\s*\}\}$/,
		"fetch step TAG env must bind inputs.finance_stats",
	);
	assert.match(fetchStep.run, /finanzstatistik-data-/, "fetch step must validate finanzstatistik-data-<label> tag");
	assert.match(fetchStep.run, /FINANCE_STATS_LABEL=.*GITHUB_ENV/, "fetch step must export FINANCE_STATS_LABEL");
	assert.match(fetchStep.run, /FINANZSTATISTIK_API_DIR=.*GITHUB_ENV/, "fetch step must export FINANZSTATISTIK_API_DIR");

	const buildStep = steps[buildIdx];
	assert.match(
		buildStep.run,
		/if \[ -n "\$\{FINANCE_STATS_LABEL:-\}" \]; then[\s\S]*?web\/haushalt\/dist\/daten\/finanzstatistik\/\$FINANCE_STATS_LABEL/,
		"build step must copy release files and answers into dist/daten/finanzstatistik/$FINANCE_STATS_LABEL when set",
	);

	const smokeStep = steps[smokeIdx];
	assert.match(
		smokeStep.run,
		/if \[ -n "\$\{FINANCE_STATS_LABEL:-\}" \]; then[\s\S]*?--finance-stats "\$FINANCE_STATS_LABEL"[\s\S]*?scripts\/check-live\.sh/,
		"smoke step must forward FINANCE_STATS_LABEL to scripts/check-live.sh when set",
	);
	const checkLiveScript = await readFile(path.join(repoRoot, "scripts/check-live.sh"), "utf8");
	assert.match(
		checkLiveScript,
		/daten\/finanzstatistik\/\$\{FS_LABEL\}\/api\/v1\/finance-stats\.json/,
		"scripts/check-live.sh must verify frozen finance-stats.json answer",
	);
});

test("gen-fixture-accounts.mjs generates schema-valid accounts JSON carrying items matching fixture-accounts", async () => {
	const getValidator = await buildValidator();
	const validateAccounts = getValidator("AnnualAccounts");
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(astroCache, "test-gen-accounts-"));

	try {
		await mkdir(path.join(tmpRoot, "scripts"), { recursive: true });
		await mkdir(path.join(tmpRoot, "tests/fixture"), { recursive: true });
		await mkdir(path.join(tmpRoot, "tests/helpers"), { recursive: true });
		await cp(
			path.join(pkgRoot, "scripts/gen-fixture-accounts.mjs"),
			path.join(tmpRoot, "scripts/gen-fixture-accounts.mjs"),
		);
		await cp(path.join(pkgRoot, "scripts/gen-fixture-years.mjs"), path.join(tmpRoot, "scripts/gen-fixture-years.mjs"));
		await cp(path.join(pkgRoot, "tests/helpers/row-meta.mjs"), path.join(tmpRoot, "tests/helpers/row-meta.mjs"));
		await cp(path.join(pkgRoot, "tests/helpers/row-meta.json"), path.join(tmpRoot, "tests/helpers/row-meta.json"));
		await cp(fixtureRoot, path.join(tmpRoot, "tests/fixture/api"), { recursive: true });

		execFileSync("node", [path.join(tmpRoot, "scripts/gen-fixture-accounts.mjs")], { cwd: tmpRoot });

		for (const year of [2024, 2025]) {
			const genPath = path.join(tmpRoot, `tests/fixture-accounts/api/v1/budget/999990000000/accounts/${year}.json`);
			const refPath = path.join(accountsFixtureRoot, `v1/budget/999990000000/accounts/${year}.json`);
			const generated = JSON.parse(await readFile(genPath, "utf8"));
			const checkedIn = JSON.parse(await readFile(refPath, "utf8"));
			assert.equal(
				validateAccounts(generated),
				true,
				`gen-fixture-accounts.mjs output for ${year} failed AnnualAccounts schema: ${JSON.stringify(validateAccounts.errors)}`,
			);
			assert.deepEqual(
				generated,
				checkedIn,
				`gen-fixture-accounts.mjs output for ${year} drifted from fixture-accounts`,
			);
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("review_2 M2: every amount carrying a year across all frozen fixture answers carries figure_kind", async () => {
	const VALID_FIGURE_KINDS = new Set(["annual_accounts", "preliminary_result", "planned", "financial_planning"]);
	const AMOUNT_KEYS = new Set([
		"income",
		"expenses",
		"result",
		"investing_in",
		"investing_out",
		"investing",
		"borrowing",
		"repayment",
	]);

	function carriesAmount(obj) {
		for (const [k, v] of Object.entries(obj)) {
			if (k.endsWith("_eur") && typeof v === "number") return true;
			if (AMOUNT_KEYS.has(k) && typeof v === "number") return true;
		}
		return false;
	}

	const missing = [];
	const invalid = [];

	for (const root of [fixtureRoot, multiFixtureRoot, accountsFixtureRoot, taxesFixtureRoot]) {
		const fixtureName = path.basename(path.dirname(root));
		const files = await collectJsonFiles(root);
		for (const relPath of files) {
			const payload = JSON.parse(await readFile(path.join(root, relPath), "utf8"));
			const visit = (val, jsonPath) => {
				if (Array.isArray(val)) {
					for (let i = 0; i < val.length; i++) {
						visit(val[i], `${jsonPath}[${i}]`);
					}
					return;
				}
				if (!val || typeof val !== "object") return;
				// CashCheckColumn (OpenAPI additionalProperties: false) carries opening/closing
				// amounts with role/basis/comparable rather than figure_kind (which lives on Column).
				if (/\.cash_check\.columns\[\d+\]$/.test(jsonPath)) return;
				const hasYear = typeof val.fiscal_year === "number" || typeof val.year === "number";
				if (hasYear && carriesAmount(val)) {
					if (!("figure_kind" in val)) {
						missing.push(`${fixtureName}/${relPath} :: ${jsonPath}`);
					} else if (val.figure_kind === null || !VALID_FIGURE_KINDS.has(val.figure_kind)) {
						invalid.push(`${fixtureName}/${relPath} :: ${jsonPath} = ${JSON.stringify(val.figure_kind)}`);
					}
				}
				for (const [k, v] of Object.entries(val)) {
					visit(v, jsonPath ? `${jsonPath}.${k}` : k);
				}
			};
			visit(payload, "$");
		}
	}

	assert.deepEqual(missing, [], `Objects carrying a year and an amount without figure_kind:\n${missing.join("\n")}`);
	assert.deepEqual(invalid, [], `Objects carrying an invalid figure_kind:\n${invalid.join("\n")}`);
});
