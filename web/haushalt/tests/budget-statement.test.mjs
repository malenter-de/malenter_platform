// Unit tests for the pure budget-to-StatementView adapter (`src/lib/budget-statement.ts`)
// and semantic cash-flow output (`src/lib/cash.ts`).
//
// Runs directly on the checked-in fixture JSON answers in the `unit` tier
// (no Astro build, no source-text regex checks): verifies that the budget
// adapter produces complete, accurate `StatementView` objects whose sections
// render cleanly through the shared Svelte components.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { compile } from "svelte/compiler";
import { render } from "svelte/server";
import ts from "typescript";
import { getColumnFigure, indexLensTree, isPreliminaryFigureKind, resolveYearContext } from "../src/lib/budget.ts";
import {
	adaptBudgetLevelStatement,
	adaptBudgetUnitStatement,
	adaptBudgetYearsStatement,
	resolveBudgetCourseBasis,
} from "../src/lib/budget-statement.ts";
import { prepareCashHistoryModel } from "../src/lib/cash.ts";
import { findNodeSeries, preparePartsCompare, prepareTrendPage, selectComparisonView } from "../src/lib/compare.ts";
import { prepareDevelopmentPageModel } from "../src/lib/development.ts";
import { formatEuroPlain } from "../src/lib/format.ts";
import {
	CASH_SLUG_CHANGE,
	CASH_SLUG_CLOSING,
	CASH_SLUG_OPENING,
	CASH_SLUG_OTHER_IN,
	CASH_SLUG_OTHER_OUT,
} from "../src/lib/row-blocks.ts";
import { buildTotalsStripItems, displayNodeLabel, prepareLevelExplorer } from "../src/lib/view-helpers.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture");
const componentsDir = path.join(pkgRoot, "src/components");
const FIXTURE_ARS = "999990000000";

async function readJson(relPath) {
	return JSON.parse(await readFile(path.join(fixtureRoot, relPath), "utf8"));
}

async function loadFixtureAnswers() {
	const [
		budget,
		series,
		supplements,
		caveats,
		population,
		financeStats,
		plan2025,
		plan2026,
		task2025,
		task2026,
		comparisons2024,
		comparisons2026,
		unit11101,
	] = await Promise.all([
		readJson(`api/v1/budget/${FIXTURE_ARS}.json`),
		readJson(`api/v1/budget/${FIXTURE_ARS}/series.json`),
		readJson(`api/v1/budget/${FIXTURE_ARS}/supplements.json`),
		readJson(`api/v1/budget/${FIXTURE_ARS}/caveats.json`),
		readJson(`population/api/v1/population/${FIXTURE_ARS}.json`),
		readJson(`finanzstatistik/api/v1/finance-stats/${FIXTURE_ARS}.json`),
		readJson(`api/v1/budget/${FIXTURE_ARS}/plans/2025.json`),
		readJson(`api/v1/budget/${FIXTURE_ARS}/plans/2026.json`),
		readJson(`api/v1/budget/${FIXTURE_ARS}/plans/2025/lenses/task.json`),
		readJson(`api/v1/budget/${FIXTURE_ARS}/plans/2026/lenses/task.json`),
		readJson(`api/v1/budget/${FIXTURE_ARS}/comparisons/2024.json`),
		readJson(`api/v1/budget/${FIXTURE_ARS}/comparisons/2026.json`),
		readJson(`api/v1/budget/${FIXTURE_ARS}/plans/2026/units/produktbudget-11101.json`),
	]);

	const snapshots = new Map([
		[
			2025,
			{
				planYear: 2025,
				columns: plan2025.columns,
				heldBack: plan2025.document.held_back,
				document: plan2025.document,
				supplements: plan2025.supplements,
				taskIndex: indexLensTree(task2025),
			},
		],
		[
			2026,
			{
				planYear: 2026,
				columns: plan2026.columns,
				heldBack: plan2026.document.held_back,
				document: plan2026.document,
				supplements: plan2026.supplements,
				taskIndex: indexLensTree(task2026),
			},
		],
	]);

	return {
		budget,
		series,
		supplements,
		caveats,
		population,
		financeStats,
		plan2025,
		plan2026,
		task2025,
		task2026,
		comparisons2024,
		comparisons2026,
		unit11101,
		snapshots,
		accountsDocsByYear: new Map(),
	};
}

async function compileSvelteToDataUrl(filePath, cache = new Map()) {
	if (cache.has(filePath)) return cache.get(filePath);
	const source = await readFile(filePath, "utf8");
	const compiled = compile(source, {
		filename: filePath,
		generate: "server",
		css: "injected",
	});
	let code = compiled.js.code;

	for (const match of [...code.matchAll(/from\s+["'](\.[^"']+\.svelte)["']/g)]) {
		const relSpec = match[1];
		const targetPath = path.resolve(path.dirname(filePath), relSpec);
		const targetUrl = await compileSvelteToDataUrl(targetPath, cache);
		code = code
			.replaceAll(`'${relSpec}'`, JSON.stringify(targetUrl))
			.replaceAll(`"${relSpec}"`, JSON.stringify(targetUrl));
	}

	code = code.replace(/(from\s+)["'](\.[^"']+\.ts)["']/g, (_, from, relSpec) => {
		const target = path.resolve(path.dirname(filePath), relSpec);
		return `${from}${JSON.stringify(pathToFileURL(target).href)}`;
	});

	for (const specifier of ["svelte/internal/server", "d3-scale", "d3-shape"]) {
		const resolved = import.meta.resolve(specifier);
		code = code
			.replaceAll(`'${specifier}'`, JSON.stringify(resolved))
			.replaceAll(`"${specifier}"`, JSON.stringify(resolved));
	}

	const url = `data:text/javascript;base64,${Buffer.from(code, "utf8").toString("base64")}`;
	cache.set(filePath, url);
	return url;
}

async function loadSvelteComponent(filename) {
	const url = await compileSvelteToDataUrl(path.join(componentsDir, filename));
	const mod = await import(url);
	return mod.default;
}

test("F2 & F3: adaptBudgetYearsStatement derives basis from the subject year's own row on the fixture", async () => {
	const fixture = await loadFixtureAnswers();
	const YearsOverviewChart = await loadSvelteComponent("YearsOverviewChart.svelte");
	const rootSeries = findNodeSeries(fixture.series, "root");
	assert.ok(rootSeries, "fixture must contain root series");

	for (const locale of /** @type {const} */ (["de", "en"])) {
		const trend = prepareTrendPage(
			rootSeries,
			fixture.budget,
			fixture.snapshots,
			locale,
			fixture.population,
			fixture.accountsDocsByYear,
			new Map(),
			fixture.caveats,
		);
		const devModel = prepareDevelopmentPageModel({
			financeStats: fixture.financeStats,
			population: fixture.population,
			budget: fixture.budget,
			series: fixture.series,
			accountingSwitch: null,
			locale,
			hasIncomeLevies: false,
		});

		const statement = adaptBudgetYearsStatement({
			budget: fixture.budget,
			trend,
			locale,
			displayNodeName: locale === "de" ? "Gesamthaushalt" : "Whole budget",
			tableRegionLabel: locale === "de" ? "Jahrestabelle Gesamthaushalt" : "Yearly table whole budget",
			sources: devModel.sources,
		});

		// F2: 2026 in the fixture has only a plan figure (20.0M EUR), no actual figure.
		assert.deepEqual(
			{ year: statement.year, basis: statement.basis },
			{ year: 2026, basis: "plan" },
			`years statement basis must follow year 2026's own row (${locale})`,
		);
		assert.equal(statement.subject.name, "Musterstadt");
		assert.equal(statement.subject.nameLang, locale === "de" ? undefined : "de");

		// Also verify provisional and final actual rows via resolveBudgetCourseBasis.
		assert.equal(
			resolveBudgetCourseBasis(trend.rows, 2024),
			"provisional",
			"2024 preliminary result row must classify as provisional",
		);
		const finalActualRow = {
			...trend.rows.find((r) => r.year === 2024),
			year: 2022,
			actualIsProvisional: false,
		};
		assert.equal(
			resolveBudgetCourseBasis([...trend.rows, finalActualRow], 2022),
			"actual",
			"non-provisional actual row must classify as actual",
		);

		assert.ok(statement.course, "years statement must populate course");
		assert.ok(statement.courseTable, "years statement must populate courseTable");
		assert.ok(statement.sources && statement.sources.length > 0, "years statement must carry sources");
		assert.equal(Object.hasOwn(statement, "table"), false, "StatementView must not carry duplicate table field");
		assert.equal(Object.hasOwn(statement.subject, "kind"), false, "StatementSubject must not carry unread kind field");

		const row2026 = statement.courseTable.rows.find((row) => row.year === 2026);
		assert.ok(row2026, "courseTable must contain 2026 row");
		assert.equal(row2026.actualShort, null, "2026 fixture row has no actual amount");
		assert.ok(
			row2026.plannedExact?.includes(formatEuroPlain(20_000_000, locale)),
			`expected 2026 planned amount ${formatEuroPlain(20_000_000, locale)} in courseTable (${locale})`,
		);

		const chartHtml = render(YearsOverviewChart, { props: statement.course }).body;
		assert.ok(chartHtml.includes("2026"), `YearsOverviewChart must render 2026 from statement.course (${locale})`);
		assert.ok(chartHtml.includes("2024"), `YearsOverviewChart must render 2024 from statement.course (${locale})`);
	}
});

test("F3: adaptBudgetLevelStatement produces complete StatementView for planned and provisional years", async () => {
	const fixture = await loadFixtureAnswers();
	const [LevelExplorer, CompareTable] = await Promise.all([
		loadSvelteComponent("LevelExplorer.svelte"),
		loadSvelteComponent("CompareTable.svelte"),
	]);

	for (const locale of /** @type {const} */ (["de", "en"])) {
		for (const { fiscalYear, plan, tree, comparisons, expectedBasis, expectedExpenses } of [
			{
				fiscalYear: 2026,
				plan: fixture.plan2026,
				tree: fixture.task2026,
				comparisons: fixture.comparisons2026,
				expectedBasis: "plan",
				expectedExpenses: 20_000_000,
			},
			{
				fiscalYear: 2024,
				plan: fixture.plan2026,
				tree: fixture.task2026,
				comparisons: fixture.comparisons2024,
				expectedBasis: "provisional",
				expectedExpenses: 18_400_000,
			},
		]) {
			const ctx = resolveYearContext(fixture.budget, fiscalYear, "default");
			const index = indexLensTree(tree);
			const currentNode = index.root;
			const disp = displayNodeLabel(currentNode, locale, index, new Map());
			const fig = getColumnFigure(currentNode.figures, ctx.column);
			const isActual = ctx.isPartsActual;
			const isProvisional =
				ctx.entry.figure_kind !== undefined ? isPreliminaryFigureKind(ctx.entry.figure_kind) : isActual;
			const totals = buildTotalsStripItems({
				income: fig?.income ?? null,
				expenses: fig?.expenses ?? null,
				result: fig?.result ?? null,
				fiscalYear,
				isActual,
				isProvisional,
				locale,
			});
			const compView = selectComparisonView(comparisons, ctx.view);
			const partsCompare = preparePartsCompare(
				compView,
				index,
				currentNode,
				ctx,
				"task",
				fixture.snapshots,
				locale,
				fixture.accountsDocsByYear,
				new Map(),
				fixture.caveats,
				index,
			);
			const explorer = prepareLevelExplorer(
				index,
				currentNode,
				locale,
				fiscalYear,
				"task",
				ctx.column,
				ctx.subpageView,
				isActual,
				partsCompare.hasComparable ? partsCompare.rows : null,
				ctx.view,
				null,
				new Map(),
				index,
				isActual,
				!isProvisional,
				null,
			);

			const statement = adaptBudgetLevelStatement({
				areaName: fixture.budget.area.name,
				nodeLabel: disp.label,
				nodeLabelLang: disp.labelLang,
				isRoot: true,
				fiscalYear,
				lens: "task",
				nodeId: currentNode.id,
				locale,
				isActual,
				isProvisional,
				totals: totals.items,
				explorer,
				hasInternalCharges: false,
				hasMultipleLenses: plan.lenses.length > 1,
				partsCompare,
			});

			assert.deepEqual(
				{ year: statement.year, basis: statement.basis },
				{ year: fiscalYear, basis: expectedBasis },
				`level statement year/basis mismatch for ${fiscalYear} (${locale})`,
			);
			assert.equal(statement.subject.name, "Musterstadt");
			assert.equal(statement.totals?.length, 3);
			assert.ok(statement.parts, "level statement must include parts");

			const partsHtml = render(LevelExplorer, { props: statement.parts }).body;
			assert.ok(
				partsHtml.includes(formatEuroPlain(expectedExpenses, locale)),
				`LevelExplorer must render ${formatEuroPlain(expectedExpenses, locale)} from statement.parts (${fiscalYear}, ${locale})`,
			);

			if (partsCompare.hasComparable) {
				assert.ok(statement.compare, "level statement must include compare when comparable");
				const compareHtml = render(CompareTable, { props: statement.compare }).body;
				assert.ok(compareHtml.includes(statement.compare.heading), "CompareTable must render statement.compare");
			}
		}
	}
});

test("F3: adaptBudgetUnitStatement builds StatementTableView tables from UnitDetail and renders via BudgetTable", async () => {
	const fixture = await loadFixtureAnswers();
	const BudgetTable = await loadSvelteComponent("BudgetTable.svelte");
	const ctx = resolveYearContext(fixture.budget, 2026, "default");
	const index = indexLensTree(fixture.task2026);
	const unitNode = index.unitNodeBySlug.get("produktbudget-11101");
	assert.ok(unitNode, "fixture task lens must include produktbudget-11101");
	const fig = getColumnFigure(unitNode.figures, ctx.column);

	for (const locale of /** @type {const} */ (["de", "en"])) {
		const totals = buildTotalsStripItems({
			income: fig?.income ?? null,
			expenses: fig?.expenses ?? null,
			result: fig?.result ?? null,
			fiscalYear: 2026,
			isActual: false,
			isProvisional: false,
			locale,
		});

		const statement = adaptBudgetUnitStatement({
			areaName: fixture.budget.area.name,
			detail: fixture.unit11101,
			isWholeBudget: false,
			fiscalYear: 2026,
			sourcePlanYear: ctx.source.plan_year,
			slug: "produktbudget-11101",
			column: ctx.column,
			locale,
			isActual: false,
			isProvisional: false,
			totals: totals.items,
		});

		assert.deepEqual({ year: statement.year, basis: statement.basis }, { year: 2026, basis: "plan" });
		assert.equal(statement.subject.name, fixture.unit11101.unit.name);
		assert.equal(Object.hasOwn(statement, "table"), false);
		assert.ok(statement.tables && statement.tables.length >= 2, "unit statement must include its statement tables");

		const tableHtml = render(BudgetTable, { props: statement.tables[0] }).body;
		assert.ok(
			tableHtml.includes(formatEuroPlain(600_000, locale)),
			`BudgetTable must render fixture amount ${formatEuroPlain(600_000, locale)} from statement.tables[0] (${locale})`,
		);
	}
});

test("a table with accounts from a budget portal says that the PDF does not print them", async () => {
	const fixture = await loadFixtureAnswers();
	const ctx = resolveYearContext(fixture.budget, 2026, "default");
	const [table] = fixture.unit11101.tables;
	const row = table.lines.find((line) => line.item === null);
	const account = { ...row, item: "5211000", item_kind: "account", breakdown: true, page: null, source_line: 12 };
	const captionOf = (lines, locale) =>
		adaptBudgetUnitStatement({
			areaName: fixture.budget.area.name,
			detail: { ...fixture.unit11101, tables: [{ ...table, lines }] },
			isWholeBudget: false,
			fiscalYear: 2026,
			sourcePlanYear: ctx.source.plan_year,
			slug: "produktbudget-11101",
			column: ctx.column,
			locale,
			isActual: false,
			isProvisional: false,
			totals: [],
		}).tables[0].captionMeta;

	assert.match(captionOf([row, account], "de"), /PDF-Seite.* · einzelne Konten aus den Daten des Haushaltsportals/);
	assert.match(captionOf([row, account], "en"), /single accounts from the budget portal's data, not in the PDF/);
	assert.doesNotMatch(captionOf([row], "de"), /Haushaltsportal/);
});

test("L1: adaptBudgetUnitStatement handles provisional 2024, non-empty notices, and optional sources", async () => {
	const fixture = await loadFixtureAnswers();
	const ctx2024 = resolveYearContext(fixture.budget, 2024, "default");
	const index = indexLensTree(fixture.task2026);
	const unitNode = index.unitNodeBySlug.get("produktbudget-11101");
	assert.ok(unitNode);
	const fig = getColumnFigure(unitNode.figures, ctx2024.column);

	const sampleDisclosure = {
		summary: "Korrekturhinweis",
		placement: "above",
		groups: [],
		plainNotes: ["Gedruckter Wert weicht ab."],
		dataLinks: [],
		tableHeaders: { row: "Zeile", printed: "Gedruckt", shown: "Gezeigt", page: "Seite" },
		tableAriaLabel: "Korrekturen",
		affectedUnitsPrefix: "Betroffen:",
	};
	const sampleBelowDisclosure = { ...sampleDisclosure, placement: "below" };
	const sampleSupplement = {
		planYear: 2026,
		supplementNumber: 1,
		lead: "1. Nachtrag 2026 berücksichtigt.",
		topChanges: [],
		allChanges: [],
		links: [],
	};
	const sampleCensusBreak = {
		summary: "Zensusbruch 2022",
		beforeBases: "Basiswechsel ",
		bases: "Zensus 2011 / 2022",
		basesLang: undefined,
		afterBases: ".",
	};
	const sampleSource = {
		key: "budget-2026",
		title: "Haushaltsplan 2026",
		publisher: "Stadt Musterstadt",
		address: "https://example.invalid/musterstadt/haushalt-2026.pdf",
		host: "example.invalid",
		licence: "CC-BY-4.0",
		licenceInfo: {
			id: "CC-BY-4.0",
			name: "CC BY 4.0",
			url: "https://creativecommons.org/licenses/by/4.0/",
			isCc0: false,
		},
		isCc0: false,
		linkLabel: "Haushaltsplan 2026 (example.invalid)",
		licenceTemplate: "Lizenz: {licence}",
		licenceNote: "CC BY 4.0",
		files: [],
		filesSummary: null,
		changeNote: "",
	};

	const totals2024 = buildTotalsStripItems({
		income: fig?.income ?? null,
		expenses: fig?.expenses ?? null,
		result: fig?.result ?? null,
		fiscalYear: 2024,
		isActual: true,
		isProvisional: true,
		locale: "de",
	});

	const provisionalUnit = adaptBudgetUnitStatement({
		areaName: fixture.budget.area.name,
		detail: fixture.unit11101,
		isWholeBudget: false,
		fiscalYear: 2024,
		sourcePlanYear: ctx2024.source.plan_year,
		slug: "produktbudget-11101",
		column: ctx2024.column,
		locale: "de",
		isActual: true,
		isProvisional: true,
		totals: totals2024.items,
		correctionsAbove: sampleDisclosure,
		correctionsBelow: sampleBelowDisclosure,
		supplementNotice: sampleSupplement,
		censusBreak: sampleCensusBreak,
		sources: [sampleSource],
	});

	assert.deepEqual({ year: provisionalUnit.year, basis: provisionalUnit.basis }, { year: 2024, basis: "provisional" });
	assert.equal(provisionalUnit.notices?.correctionsAbove?.summary, "Korrekturhinweis");
	assert.equal(provisionalUnit.notices?.correctionsBelow?.placement, "below");
	assert.equal(provisionalUnit.notices?.supplement?.supplementNumber, 1);
	assert.equal(provisionalUnit.notices?.censusBreak?.summary, "Zensusbruch 2022");
	assert.equal(provisionalUnit.sources?.[0]?.key, "budget-2026");

	const actualUnit = adaptBudgetUnitStatement({
		areaName: fixture.budget.area.name,
		detail: fixture.unit11101,
		isWholeBudget: true,
		fiscalYear: 2024,
		sourcePlanYear: ctx2024.source.plan_year,
		slug: "produktbudget-11101",
		column: ctx2024.column,
		locale: "de",
		isActual: true,
		isProvisional: false,
		totals: totals2024.items,
	});
	assert.equal(actualUnit.basis, "actual");
	assert.equal(actualUnit.subject.name, fixture.budget.area.name);

	const compView = selectComparisonView(fixture.comparisons2024, ctx2024.view);
	const partsCompare = preparePartsCompare(
		compView,
		index,
		index.root,
		ctx2024,
		"task",
		fixture.snapshots,
		"de",
		fixture.accountsDocsByYear,
		new Map(),
		fixture.caveats,
		index,
	);
	const explorer = prepareLevelExplorer(
		index,
		index.root,
		"de",
		2024,
		"task",
		ctx2024.column,
		ctx2024.subpageView,
		true,
		partsCompare.hasComparable ? partsCompare.rows : null,
		ctx2024.view,
		null,
		new Map(),
		index,
		true,
		false,
		null,
	);
	const levelWithSources = adaptBudgetLevelStatement({
		areaName: fixture.budget.area.name,
		nodeLabel: "Gesamthaushalt",
		isRoot: true,
		fiscalYear: 2024,
		lens: "task",
		nodeId: index.root.id,
		locale: "de",
		isActual: true,
		isProvisional: true,
		totals: totals2024.items,
		explorer,
		hasInternalCharges: false,
		hasMultipleLenses: true,
		partsCompare,
		sources: [sampleSource],
	});
	assert.equal(levelWithSources.sources?.[0]?.key, "budget-2026");
});

test("F5: prepareCashHistoryModel emits semantic cash-flow row fields, never municipal row44..row48 keys", () => {
	const model = prepareCashHistoryModel(
		{
			budget: {
				release: { label: "2026-01-15.1", released_at: "2026-01-15T10:00:00Z", licence: "CC-BY-4.0" },
				area: { ars: FIXTURE_ARS, name: "Musterstadt" },
				plans: [],
				years: [
					{
						fiscal_year: 2024,
						status: "actual",
						best: null,
						planned: null,
						accounts: {
							fiscal_year: 2024,
							sha256: "a".repeat(64),
							document_title: "Jahresabschluss 2024",
							official_url: "https://example.invalid/ja-2024.pdf",
							totals: { income: 10_000_000, expenses: 9_500_000, result: 500_000 },
							financial: null,
							cash: null,
						},
					},
				],
			},
			accountsByYear: new Map([
				[
					2024,
					{
						release: { label: "2026-01-15.1", released_at: "2026-01-15T10:00:00Z", licence: "CC-BY-4.0" },
						area: { ars: FIXTURE_ARS, name: "Musterstadt" },
						fiscal_year: 2024,
						document: {
							plan_year: 2024,
							kind: "annual_accounts",
							title: "Jahresabschluss 2024",
							official_url: "https://example.invalid/ja-2024.pdf",
							sha256: "a".repeat(64),
							pages: 10,
							fetched_at: "2025-06-01T00:00:00Z",
							tables: 2,
							held_back: 0,
							corrections: [],
						},
						columns: [{ column: 1, fiscal_year: 2024, role: "actual", unfilled: false }],
						checks: { column_checks: [{ column: 1, fiscal_year: 2024, role: "actual", filled: true }] },
						result: [],
						financial: [
							{
								row: 44,
								item: null,
								label: "Änderung des Finanzmittelbestandes",
								amounts: [250_000],
								block: "cash",
								total: false,
								slug_en: CASH_SLUG_CHANGE,
							},
							{
								row: 45,
								item: null,
								label: "Anfangsbestand an Finanzmitteln",
								amounts: [1_000_000],
								block: "cash",
								total: false,
								slug_en: CASH_SLUG_OPENING,
							},
							{
								row: 46,
								item: null,
								label: "Weitere Auszahlungen",
								amounts: [-50_000],
								block: "cash",
								total: false,
								slug_en: CASH_SLUG_OTHER_OUT,
							},
							{
								row: 47,
								item: null,
								label: "Weitere Einzahlungen",
								amounts: [100_000],
								block: "cash",
								total: false,
								slug_en: CASH_SLUG_OTHER_IN,
							},
							{
								row: 48,
								item: null,
								label: "Endbestand an Finanzmitteln",
								amounts: [1_300_000],
								block: "cash",
								total: true,
								slug_en: CASH_SLUG_CLOSING,
							},
						],
						cash_check: {
							status: "ok",
							columns: [
								{
									column: 1,
									fiscal_year: 2024,
									role: "actual",
									basis: "accounts",
									comparable: true,
									opening_eur: 1_000_000,
									closing_eur: 1_300_000,
								},
							],
							breaks: [],
						},
					},
				],
			]),
			plansByYear: new Map(),
			wholeBudgetUnitsByPlanYear: new Map(),
		},
		"de",
	);

	assert.ok(model, "cash history model must build from valid accounts cash rows");
	const row = model.rows.find((entry) => entry.year === 2024);
	assert.ok(row, "cash history table must include 2024 row");
	assert.equal(row.change, 250_000);
	assert.equal(row.openingBalance, 1_000_000);
	assert.equal(row.otherOutflows, -50_000);
	assert.equal(row.otherInflows, 100_000);
	assert.equal(row.closingBalance, 1_300_000);
	assert.ok(row.closingBalanceText?.includes(formatEuroPlain(1_300_000, "de")));
	for (const forbidden of ["row44", "row45", "row46", "row47", "row48", "row44Text", "row48Text"]) {
		assert.equal(Object.hasOwn(row, forbidden), false, `CashTableRow must not expose legacy key ${forbidden}`);
	}
});

test("L2 & L3: neutral statement.ts interfaces carry neither municipal source names nor unused notice fields", () => {
	const statementPath = path.join(pkgRoot, "src/lib/statement.ts");
	const program = ts.createProgram([statementPath], {
		noEmit: true,
		skipLibCheck: true,
		moduleResolution: ts.ModuleResolutionKind.Bundler,
	});
	const checker = program.getTypeChecker();
	const sourceFile = program.getSourceFile(statementPath);
	assert.ok(sourceFile, "TypeScript program must load src/lib/statement.ts");

	const propsOf = (interfaceName) => {
		for (const stmt of sourceFile.statements) {
			if (ts.isInterfaceDeclaration(stmt) && stmt.name.text === interfaceName) {
				return new Set(
					checker
						.getTypeAtLocation(stmt)
						.getProperties()
						.map((sym) => sym.name),
				);
			}
		}
		assert.fail(`interface ${interfaceName} not found in src/lib/statement.ts`);
	};

	// L2: neutral debt columns, never municipal source names (Wegweiser / StatOffice).
	const debtSectionProps = propsOf("DebtHistorySection");
	assert.ok(debtSectionProps.has("columns"), "DebtHistorySection must expose a neutral columns list");
	for (const forbidden of ["colWegweiserLabel", "colStatPerResLabel"]) {
		assert.equal(
			debtSectionProps.has(forbidden),
			false,
			`DebtHistorySection must not name municipal source field ${forbidden}`,
		);
	}
	const debtRowProps = propsOf("DebtHistoryTableRow");
	assert.ok(debtRowProps.has("cells"), "DebtHistoryTableRow must expose a neutral cells list");
	for (const forbidden of ["wegweiserPerResident", "statOfficePerResident"]) {
		assert.equal(
			debtRowProps.has(forbidden),
			false,
			`DebtHistoryTableRow must not name municipal source field ${forbidden}`,
		);
	}

	// L3: no unused notice fields on StatementNoticesView.
	const noticeProps = propsOf("StatementNoticesView");
	for (const forbidden of ["correctionLines", "movedRefiles"]) {
		assert.equal(noticeProps.has(forbidden), false, `StatementNoticesView must not expose unused field ${forbidden}`);
	}
});
