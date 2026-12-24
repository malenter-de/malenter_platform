import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { expenseKindSlug, incomeKindSlug } from "../src/i18n/routes.ts";
import { preparePlanKindsModel } from "../src/lib/accounts-kinds.ts";
import {
	getAccounts,
	getBudget,
	getComparisons,
	getFlow,
	getInvestments,
	getLens,
	getSeries,
	getSupplements,
	getUnit,
	listDocuments,
} from "../src/lib/api/index.ts";
import { indexLensTree } from "../src/lib/budget.ts";
import { renderCompactBriefs } from "../src/lib/compact-brief.ts";
import { loadPlanSnapshots } from "../src/lib/compare.ts";
import { formatCompactCorrectionNotice } from "../src/lib/corrections.ts";
import { computeComposition, explainNode } from "../src/lib/explain.ts";
import { prepareAccountsExplainProps, prepareExplainProps } from "../src/lib/explain-props.ts";
import { isOtherIncomeKind } from "../src/lib/flow.ts";
import { validateQuestionsConfig } from "../src/lib/questions.ts";
import {
	validateComparisonsPayload,
	validateFlowPayload,
	validateInvestmentsPayload,
	validateSeriesPayload,
	validateSupplementsPayload,
	validateTopicsPayload,
} from "../src/lib/row-blocks.ts";
import { prepareUnitKindExplorer } from "../src/lib/view-helpers.ts";
import { astroBin, buildSiteToOutDir } from "./helpers/build.mjs";
import {
	enrichAccountsPayload,
	enrichCorrection,
	enrichKind,
	enrichLine,
	enrichUnitDetail,
	PARTIAL_RESULT_27_META,
} from "./helpers/row-meta.mjs";
import { formatSyntheticUnitTableSupplementNotice } from "./helpers/topics.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(__dirname, "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const accountsFixtureApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const popFixtureApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const fsFixtureApiRoot = path.join(pkgRoot, "tests/fixture/finanzstatistik/api");

async function makeTempDir(prefix) {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	return mkdtemp(path.join(astroCache, prefix));
}

test("hh-arch-blocks: old frozen release without row block fails client reads and Astro portal build loudly", async () => {
	const tmpBase = await makeTempDir("test-missing-block-");
	const apiCopy = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");
	const prevDir = process.env.HAUSHALT_API_DIR;

	try {
		await cp(fixtureApiRoot, apiCopy, { recursive: true });

		// 1. Strip `block` from one lens kind in 2026 task.json.
		const taskPath = path.join(apiCopy, "v1/budget/999990000000/plans/2026/lenses/task.json");
		const taskJson = JSON.parse(await readFile(taskPath, "utf8"));
		delete taskJson.nodes[0].kinds[0].block;
		await writeFile(taskPath, JSON.stringify(taskJson, null, 2), "utf8");

		process.env.HAUSHALT_API_DIR = apiCopy;
		await assert.rejects(
			() => getLens("999990000000", 2026, "task"),
			/Missing or invalid row block[\s\S]*haushalt release[\s\S]*haushalt freeze/i,
			"getLens must fail with a clear release-and-freeze-again message when block is missing",
		);

		// 2. Real Astro build against the old release must fail loudly with the same instruction.
		const res = spawnSync(astroBin, ["build", "--outDir", distDir], {
			cwd: pkgRoot,
			encoding: "utf8",
			env: {
				...process.env,
				ASTRO_TELEMETRY_DISABLED: "1",
				HAUSHALT_API_DIR: apiCopy,
				HAUSHALT_INSTANCE_FILE: path.join(pkgRoot, "tests/fixture/instance.toml"),
				BEVOELKERUNG_API_DIR: popFixtureApiRoot,
				FINANZSTATISTIK_API_DIR: fsFixtureApiRoot,
			},
		});
		assert.notEqual(res.status, 0, "Astro build must fail on an old frozen release lacking row block metadata");
		const output = `${res.stdout}\n${res.stderr}`;
		assert.match(
			output,
			/haushalt release.*haushalt freeze/i,
			`Astro build error must tell the operator to release and freeze again, got:\n${output}`,
		);

		// 3. Unit table line lacking `block` also fails getUnit loudly.
		const unitPath = path.join(apiCopy, "v1/budget/999990000000/plans/2026/units/produktbudget-11101.json");
		const unitJson = JSON.parse(await readFile(unitPath, "utf8"));
		delete unitJson.tables[0].lines[0].block;
		await writeFile(unitPath, JSON.stringify(unitJson, null, 2), "utf8");
		await assert.rejects(
			() => getUnit("999990000000", 2026, "produktbudget-11101"),
			/Missing or invalid row block[\s\S]*haushalt release[\s\S]*haushalt freeze/i,
		);

		// 4. Amend correction lacking `block` fails listDocuments loudly.
		const docsPath = path.join(apiCopy, "v1/budget/999990000000/documents.json");
		const docsJson = JSON.parse(await readFile(docsPath, "utf8"));
		docsJson.documents[0].corrections = [
			{
				kind: "amend",
				unit: {
					slug: "produktbudget-11101",
					level: "Produktbudget",
					key: "11101",
					name: "Verwaltung",
					code: "1.1.1.01",
					is_whole_budget: false,
				},
				statement: "result",
				part: 1,
				page: 10,
				row: 11,
				item: null,
				label: "Personalaufwendungen",
				column: 1,
				column_kind: "plan",
				fiscal_year: 2026,
				printed_eur: 1000,
				corrected_eur: 2000,
				printed_unit: null,
				note: "Korrektur",
				note_en: "Correction",
			},
		];
		await writeFile(docsPath, JSON.stringify(docsJson, null, 2), "utf8");
		await assert.rejects(
			() => listDocuments("999990000000"),
			/Missing or invalid row block[\s\S]*haushalt release[\s\S]*haushalt freeze/i,
		);

		// 5. Annual accounts kind lacking `block` fails getAccounts loudly.
		const accCopy = path.join(tmpBase, "acc-api");
		await cp(accountsFixtureApiRoot, accCopy, { recursive: true });
		const accPath = path.join(accCopy, "v1/budget/999990000000/accounts/2025.json");
		const accJson = JSON.parse(await readFile(accPath, "utf8"));
		delete accJson.result[0].block;
		await writeFile(accPath, JSON.stringify(accJson, null, 2), "utf8");
		process.env.HAUSHALT_API_DIR = accCopy;
		await assert.rejects(
			() => getAccounts("999990000000", 2025),
			/Missing or invalid row block[\s\S]*haushalt release[\s\S]*haushalt freeze/i,
		);
	} finally {
		if (prevDir === undefined) delete process.env.HAUSHALT_API_DIR;
		else process.env.HAUSHALT_API_DIR = prevDir;
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("hh-arch-blocks: prepareAccountsExplainProps reads financial rows 19/20 directly from block without renumbering", () => {
	const accounts = enrichAccountsPayload({
		release: { label: "2026-01-15.1", released_at: "2026-01-15T10:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterdorf" },
		fiscal_year: 2025,
		document: {
			kind: "annual_accounts",
			plan_year: 2025,
			sha256: "a".repeat(64),
			official_url: "https://example.invalid/ja2025.pdf",
			fetched_at: "2026-01-10T00:00:00Z",
			title: "Jahresabschluss 2025",
			publisher: "Musterdorf",
			held_back: 0,
		},
		columns: [
			{ column: 1, kind: "result", role: "actual", fiscal_year: 2024 },
			{ column: 2, kind: "result", role: "actual", fiscal_year: 2025 },
		],
		result: [
			{ row: 1, label: "Steuern", sign: 1, feeds: 10, amounts: [1_000_000, 1_100_000], items: [] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 17, amounts: [900_000, 950_000], items: [] },
			{ row: 19, label: "Finanzerträge", sign: 1, feeds: 21, amounts: [20_000, 30_000], items: [] },
			{ row: 20, label: "Zinsen und ähnliche Aufwendungen", sign: -1, feeds: 21, amounts: [80_000, 70_000], items: [] },
		],
		financial: [],
	});
	const summary = {
		sha256: "a".repeat(64),
		totals: { fiscal_year: 2025, role: "actual", income: 1_100_000, expenses: 950_000, result: 110_000 },
		updated_plan: null,
		financial: null,
	};

	const propsDe = prepareAccountsExplainProps(accounts, summary, "de");
	assert.ok(propsDe, "prepareAccountsExplainProps must succeed");
	const finRow = propsDe.bridge.rows.find((r) => r.kind === "financial_result");
	assert.ok(finRow, "financial_result bridge row must be present");
	assert.equal(finRow.amount.exact, "−40.000\u00a0€");
	assert.equal(finRow.subRows?.length, 2);
	assert.equal(finRow.subRows?.[0]?.amount.exact, "+30.000\u00a0€");
	assert.equal(finRow.subRows?.[1]?.amount.exact, "−70.000\u00a0€");
});

test("hh-arch-blocks: isOtherIncomeKind relies strictly on block and slug_en, ignoring printed label wording", () => {
	assert.equal(isOtherIncomeKind({ block: "ordinary_income", slug_en: "other-income" }), true);
	// Printed wording alone without block+slug_en does NOT trigger regex matching:
	assert.equal(isOtherIncomeKind({ block: "ordinary_income", slug_en: "other-transfers" }), false);
	assert.equal(isOtherIncomeKind({ block: "ordinary_expenses", slug_en: "other-income" }), false);
});

test("hh-arch-series: old frozen release missing series, comparisons, flow, or investments (or their check fields) aborts client and Astro build loudly", async () => {
	const tmpBase = await makeTempDir("test-missing-series-");
	const apiCopy = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");
	const prevDir = process.env.HAUSHALT_API_DIR;

	try {
		await cp(fixtureApiRoot, apiCopy, { recursive: true });
		process.env.HAUSHALT_API_DIR = apiCopy;

		// 1. Missing check field on flow/2026.json aborts getFlow and Astro build with release-and-freeze-again hint.
		const flowPath = path.join(apiCopy, "v1/budget/999990000000/flow/2026.json");
		const origFlow = await readFile(flowPath, "utf8");
		const brokenFlow = JSON.parse(origFlow);
		delete brokenFlow.default.check;
		await writeFile(flowPath, JSON.stringify(brokenFlow, null, 2), "utf8");
		await assert.rejects(
			() => getFlow("999990000000", 2026),
			/haushalt release[\s\S]*haushalt freeze/i,
			"getFlow must fail loudly when check is missing",
		);
		const buildBadFlow = spawnSync(astroBin, ["build", "--outDir", distDir], {
			cwd: pkgRoot,
			encoding: "utf8",
			env: {
				...process.env,
				ASTRO_TELEMETRY_DISABLED: "1",
				HAUSHALT_API_DIR: apiCopy,
				HAUSHALT_INSTANCE_FILE: path.join(pkgRoot, "tests/fixture/instance.toml"),
				BEVOELKERUNG_API_DIR: popFixtureApiRoot,
				FINANZSTATISTIK_API_DIR: fsFixtureApiRoot,
			},
		});
		assert.notEqual(buildBadFlow.status, 0, "Astro build must fail when flow check is missing");
		assert.match(`${buildBadFlow.stdout}\n${buildBadFlow.stderr}`, /haushalt release.*haushalt freeze/i);
		await writeFile(flowPath, origFlow, "utf8");

		// 2. Missing check field on investments/2026.json aborts getInvestments loudly.
		const invPath = path.join(apiCopy, "v1/budget/999990000000/investments/2026.json");
		const origInv = await readFile(invPath, "utf8");
		const brokenInv = JSON.parse(origInv);
		delete brokenInv.default.check;
		await writeFile(invPath, JSON.stringify(brokenInv, null, 2), "utf8");
		await assert.rejects(
			() => getInvestments("999990000000", 2026),
			/haushalt release[\s\S]*haushalt freeze/i,
			"getInvestments must fail loudly when check is missing",
		);
		await writeFile(invPath, origInv, "utf8");

		// 3. Missing series.json / comparisons/2026.json / flow/2026.json / investments/2026.json abort client reads loudly.
		await rm(path.join(apiCopy, "v1/budget/999990000000/series.json"));
		await assert.rejects(() => getSeries("999990000000"), /haushalt release[\s\S]*haushalt freeze/i);

		await rm(path.join(apiCopy, "v1/budget/999990000000/comparisons/2026.json"));
		await assert.rejects(() => getComparisons("999990000000", 2026), /haushalt release[\s\S]*haushalt freeze/i);

		await rm(flowPath);
		await assert.rejects(() => getFlow("999990000000", 2026), /haushalt release[\s\S]*haushalt freeze/i);

		await rm(invPath);
		await assert.rejects(() => getInvestments("999990000000", 2026), /haushalt release[\s\S]*haushalt freeze/i);
	} finally {
		if (prevDir === undefined) delete process.env.HAUSHALT_API_DIR;
		else process.env.HAUSHALT_API_DIR = prevDir;
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 1 M3: formatUnitTableSupplementNotice signs balance blocks (result 19 & 26, financial 17) and leaves sums unsigned (result 10 & 18, financial 26 & 34)", () => {
	const origSha = "a".repeat(64);
	const suppSha = "b".repeat(64);
	const originalDoc = {
		plan_year: 2026,
		kind: "budget_plan",
		title: "Haushaltsplan 2026",
		official_url: "https://example.invalid/plan-2026.pdf",
		sha256: origSha,
		pages: 100,
		fetched_at: "2026-01-15T10:00:00Z",
		tables: 10,
		held_back: 0,
		held_back_tables: [],
	};
	const supplements = [
		{
			number: 1,
			title: "1. Nachtragshaushalt 2026",
			official_url: "https://example.invalid/nachtrag-1-2026.pdf",
			sha256: suppSha,
			pages: 20,
			source_date: "2026-07-15",
		},
	];
	const columns = [{ column: 1, kind: "plan", role: "plan", fiscal_year: 2026 }];
	const makeLine = (statement, row, label, inForce, original) =>
		enrichLine(
			{
				row,
				item: null,
				breakdown: null,
				total: true,
				groups: [],
				label,
				page: 12,
				amounts: [inForce],
				replaced: [
					{
						amount_eur: original,
						document_sha256: origSha,
						page: 12,
						supplement: 1,
						supplement_document_sha256: suppSha,
						supplement_page: 5,
					},
				],
			},
			statement,
		);

	const resultTable = {
		statement: "result",
		part: 1,
		detailed: false,
		pages: [12],
		check: "exact",
		columns,
		lines: [
			makeLine("result", 10, "Summe ordentliche Erträge", 1_500_000, 1_200_000),
			makeLine("result", 18, "Summe ordentliche Aufwendungen", 981_400, 1_105_900),
			makeLine("result", 19, "Ergebnis der laufenden Verwaltungstätigkeit", 518_600, 94_100),
			makeLine("result", 26, "Jahresergebnis", 480_000, 80_000),
		],
	};
	const resNotice = formatSyntheticUnitTableSupplementNotice({
		table: resultTable,
		planYear: 2026,
		originalDoc,
		supplements,
		locale: "de",
	});
	assert.ok(resNotice);
	const resByLabel = new Map([...resNotice.topChanges, ...resNotice.allChanges].map((c) => [c.label, c]));
	// Balance rows (19 ordinary_result, 26 result) carry explicit + sign:
	assert.equal(resByLabel.get("Ergebnis der laufenden Verwaltungstätigkeit")?.inForceText, "+518.600\u00a0€");
	assert.equal(resByLabel.get("Ergebnis der laufenden Verwaltungstätigkeit")?.originalText, "+94.100\u00a0€");
	assert.equal(resByLabel.get("Jahresergebnis")?.inForceText, "+480.000\u00a0€");
	assert.equal(resByLabel.get("Jahresergebnis")?.originalText, "+80.000\u00a0€");
	// Sum rows (10 ordinary_income, 18 ordinary_expenses) stay unsigned:
	assert.equal(resByLabel.get("Summe ordentliche Erträge")?.inForceText, "1.500.000\u00a0€");
	assert.equal(resByLabel.get("Summe ordentliche Aufwendungen")?.inForceText, "981.400\u00a0€");

	const financialTable = {
		statement: "financial",
		part: 1,
		detailed: false,
		pages: [13],
		check: "exact",
		columns,
		lines: [
			makeLine("financial", 17, "Saldo aus laufender Verwaltungstätigkeit", 320_000, 110_000),
			makeLine("financial", 26, "Summe der investiven Einzahlungen", 410_000, 290_000),
			makeLine("financial", 34, "Summe der investiven Auszahlungen", 165_900, 233_500),
		],
	};
	const finNotice = formatSyntheticUnitTableSupplementNotice({
		table: financialTable,
		planYear: 2026,
		originalDoc,
		supplements,
		locale: "de",
	});
	assert.ok(finNotice);
	const finByLabel = new Map([...finNotice.topChanges, ...finNotice.allChanges].map((c) => [c.label, c]));
	// Operating cash balance (17 operating) carries explicit + sign:
	assert.equal(finByLabel.get("Saldo aus laufender Verwaltungstätigkeit")?.inForceText, "+320.000\u00a0€");
	assert.equal(finByLabel.get("Saldo aus laufender Verwaltungstätigkeit")?.originalText, "+110.000\u00a0€");
	// Investing inflow/outflow sums (26 investing_in, 34 investing_out) stay unsigned:
	assert.equal(finByLabel.get("Summe der investiven Einzahlungen")?.inForceText, "410.000\u00a0€");
	assert.equal(finByLabel.get("Summe der investiven Auszahlungen")?.inForceText, "165.900\u00a0€");
	assert.equal(finByLabel.get("Summe der investiven Auszahlungen")?.originalText, "233.500\u00a0€");
});

test("Review 1 L2: formatCompactCorrectionNotice prioritizes API total=true rows across result and financial statements", () => {
	const doc = {
		plan_year: 2026,
		kind: "budget_plan",
		title: "Haushaltsplan 2026",
		official_url: "https://example.invalid/plan-2026.pdf",
		sha256: "c".repeat(64),
		pages: 100,
		fetched_at: "2026-01-15T10:00:00Z",
		tables: 10,
		held_back: 0,
		held_back_tables: [],
	};
	const makeAmend = (statement, row, label, printed, corrected) =>
		enrichCorrection({
			kind: "amend",
			unit: {
				slug: "produktbudget-11101",
				level: "Produktbudget",
				key: "11101",
				name: "Verwaltung",
				code: "1.1.1.01",
				is_whole_budget: false,
			},
			statement,
			part: 1,
			page: 10,
			printed_unit: null,
			row,
			item: null,
			label,
			column: 1,
			column_kind: "plan",
			fiscal_year: 2026,
			printed_eur: printed,
			corrected_eur: corrected,
			note: `Korrektur ${label}.`,
		});

	// Place three non-total rows (including financial row 10 staff, previously misclassified as a total)
	// before three genuine total rows (financial rows 9 & 36, result row 26).
	const corrections = [
		makeAmend("financial", 10, "Personalauszahlungen", 100_000, 900_000),
		makeAmend("result", 11, "Personalaufwendungen", 200_000, 800_000),
		makeAmend("result", 1, "Steuern und ähnliche Abgaben", 300_000, 700_000),
		makeAmend("financial", 9, "Summe laufende Einzahlungen", 500_000, 510_000),
		makeAmend("financial", 36, "Finanzmittelsaldo", 50_000, 55_000),
		makeAmend("result", 26, "Jahresergebnis", 10_000, 12_000),
	];

	const notice = formatCompactCorrectionNotice(doc, corrections, "de", { maxChanges: 4 });
	assert.ok(notice);
	assert.deepEqual(
		notice.changes.map((c) => c.label),
		["Summe laufende Einzahlungen", "Finanzmittelsaldo", "Jahresergebnis", "Personalauszahlungen"],
	);
	assert.ok(notice.moreText, "remaining 2 non-total corrections must be folded into moreText");
});

test("Review 1 L2 (built site): Unit.astro detects internal table lines strictly from block='internal', not printed label text", async () => {
	const tmpBase = await makeTempDir("test-unit-internal-block-");
	const apiCopy = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiRoot, apiCopy, { recursive: true });
		const taskPath = path.join(apiCopy, "v1/budget/999990000000/plans/2026/lenses/task.json");
		const deptPath = path.join(apiCopy, "v1/budget/999990000000/plans/2026/lenses/department.json");

		// Blank figures and kinds on two leaf units so rawInternalCharges === null and explainProps === null,
		// making Unit.astro's hasInternalTableLine the sole trigger for the internal-charges glossary note.
		const targetSlugs = new Set(["produktbudget-11202", "produktbudget-11203"]);
		for (const lensPath of [taskPath, deptPath]) {
			const lensJson = JSON.parse(await readFile(lensPath, "utf8"));
			for (const node of lensJson.nodes) {
				if (node.unit && targetSlugs.has(node.unit.slug)) {
					node.figures = node.figures.map((f) => ({ ...f, income: null, expenses: null, result: null }));
					node.kinds = [];
				}
			}
			await writeFile(lensPath, JSON.stringify(lensJson, null, "\t"), "utf8");
		}

		// Unit A (11202): block="internal" with a neutral printed label that omits "interne Leistungsbeziehungen".
		const unitAPath = path.join(apiCopy, "v1/budget/999990000000/plans/2026/units/produktbudget-11202.json");
		const unitA = JSON.parse(await readFile(unitAPath, "utf8"));
		unitA.tables[0].lines = [
			enrichLine(
				{
					row: 24,
					item: null,
					breakdown: null,
					total: false,
					groups: ["48"],
					label: "Verrechnung Bauhof",
					page: 21,
					amounts: [1000, 1000, 1000, 1000],
				},
				"result",
			),
		];
		await writeFile(unitAPath, JSON.stringify(unitA, null, "\t"), "utf8");

		// Unit B (11203): printed label says "Erträge aus internen Leistungsbeziehungen", but block="ordinary_income".
		const unitBPath = path.join(apiCopy, "v1/budget/999990000000/plans/2026/units/produktbudget-11203.json");
		const unitB = JSON.parse(await readFile(unitBPath, "utf8"));
		unitB.tables[0].lines = [
			{
				...enrichLine(
					{
						row: 7,
						item: null,
						breakdown: null,
						total: false,
						groups: ["45"],
						label: "Erträge aus internen Leistungsbeziehungen",
						page: 22,
						amounts: [1000, 1000, 1000, 1000],
					},
					"result",
				),
			},
		];
		await writeFile(unitBPath, JSON.stringify(unitB, null, "\t"), "utf8");

		buildSiteToOutDir(apiCopy, distDir, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			FINANZSTATISTIK_API_DIR: fsFixtureApiRoot,
		});

		const htmlA = await readFile(path.join(distDir, "2026/einheit/produktbudget-11202/index.html"), "utf8");
		const htmlB = await readFile(path.join(distDir, "2026/einheit/produktbudget-11203/index.html"), "utf8");
		assert.ok(
			htmlA.includes('href="/glossar/#interne-leistungsbeziehungen"'),
			"Unit with block='internal' line must link #interne-leistungsbeziehungen even when printed label omits those words",
		);
		assert.equal(
			htmlB.includes('href="/glossar/#interne-leistungsbeziehungen"'),
			false,
			"Unit without any block='internal' line must NOT link #interne-leistungsbeziehungen just from printed label wording",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 2 L1: computeComposition and computeResultBridge subtract a positive global expense cut (sign=+1) instead of showing it as spending", () => {
	// 27-row partial unit: staff 400,000 (sign=-1) minus global expense cut 50,000 (sign=+1) = 350,000 printed expenses.
	const kinds = [
		{
			row: 1,
			label: "Steuern und ähnliche Abgaben",
			sign: 1,
			feeds: 10,
			...PARTIAL_RESULT_27_META[1],
			amounts: [500_000],
		},
		{
			row: 11,
			label: "Personalaufwendungen",
			sign: -1,
			feeds: 19,
			...PARTIAL_RESULT_27_META[11],
			amounts: [400_000],
		},
		{
			row: 18,
			label: "Globale Minderaufwendungen",
			sign: 1,
			feeds: 19,
			...PARTIAL_RESULT_27_META[18],
			amounts: [50_000],
		},
	];
	const comp = computeComposition(kinds, 0, 2026, 350_000);
	const cutItem = comp.items.find((item) => item.row === 18);
	assert.ok(cutItem, "global expense cut (sign=+1) must be named in composition as a negative reduction");
	assert.equal(cutItem.amount, -50_000, "global expense cut must carry a negative amount, not positive spending");
	assert.ok(cutItem.share !== null && cutItem.share < 0, "negative global expense cut carries a negative share");
	assert.equal(comp.totalExpenses, 350_000, "net composition total must equal printed expenses (400k - 50k = 350k)");
	assert.equal(comp.roundingDiff, 0);

	const explained = explainNode({
		id: "unit-27",
		parent: "root",
		kind: "unit",
		label: "Unit 27",
		code: "1.1.1",
		unit: null,
		figures: [{ fiscal_year: 2026, role: "plan", income: 500_000, expenses: 350_000, result: 150_000 }],
		kinds,
	});
	assert.ok(explained);
	const expRow = explained.bridge.rows.find((r) => r.kind === "ordinary_expenses");
	assert.equal(expRow?.amount, -350_000);
	assert.equal(explained.bridge.roundingDiff, 0);
});

test("Review 2 L5: incomeKindSlug and expenseKindSlug throw when API slug is missing instead of inventing a fallback", () => {
	assert.throws(
		() => incomeKindSlug({ row: 1, label: "Steuern und ähnliche Abgaben" }, "de"),
		/slug_de.*haushalt release.*haushalt freeze/i,
		"incomeKindSlug must fail loudly when slug_de is missing",
	);
	assert.throws(
		() => incomeKindSlug({ row: 1, label: "Steuern", slug_de: "steuern" }, "en"),
		/slug_en.*haushalt release.*haushalt freeze/i,
		"incomeKindSlug must fail loudly when slug_en is missing",
	);
	assert.throws(
		() => expenseKindSlug({ row: 11, label: "Personalaufwendungen" }, "de"),
		/slug_de.*haushalt release.*haushalt freeze/i,
		"expenseKindSlug must fail loudly when slug_de is missing",
	);
	assert.throws(
		() => expenseKindSlug({ row: 11, label: "Personalaufwendungen", slug_de: "personal" }, "en"),
		/slug_en.*haushalt release.*haushalt freeze/i,
		"expenseKindSlug must fail loudly when slug_en is missing",
	);
});

test("Review 3 L2: preparePlanKindsModel shows global expense cut (sign=+1) as subtracted on screen and in CSV", () => {
	const root = {
		id: "root",
		parent: null,
		kind: "root",
		label: "Gesamtbudget",
		code: null,
		unit: null,
		figures: [{ fiscal_year: 2026, role: "plan", income: 500_000, expenses: 350_000, result: 150_000 }],
		kinds: [
			{
				row: 1,
				label: "Steuern und ähnliche Abgaben",
				sign: 1,
				feeds: 10,
				...PARTIAL_RESULT_27_META[1],
				amounts: [500_000],
			},
			{
				row: 11,
				label: "Personalaufwendungen",
				sign: -1,
				feeds: 19,
				...PARTIAL_RESULT_27_META[11],
				amounts: [400_000],
			},
			{
				row: 18,
				label: "Globale Minderaufwendungen",
				sign: 1,
				feeds: 19,
				...PARTIAL_RESULT_27_META[18],
				amounts: [50_000],
			},
		],
	};
	const model = preparePlanKindsModel(root, { fiscalYear: 2026, role: "plan" }, 2026, "de");
	assert.ok(model);
	const expGroup = model.groups.find((g) => g.id === "expenses");
	assert.ok(expGroup);
	const cutRow = expGroup.rows.find((r) => r.row === 18);
	assert.ok(cutRow);
	assert.match(
		cutRow.amountExact ?? "",
		/^\u221250\.000\s*€$/,
		`global expense cut exact amount must carry a minus sign, got ${cutRow.amountExact}`,
	);
	assert.match(
		cutRow.amountPlain ?? "",
		/^\u2212/,
		`global expense cut plain amount must carry a minus sign, got ${cutRow.amountPlain}`,
	);
	const csvBody = decodeURIComponent(model.csvHref.replace(/^data:text\/csv;charset=utf-8,/, ""));
	const csvCutLine = csvBody.split("\n").find((ln) => ln.includes("Globale Minderaufwendungen"));
	assert.ok(csvCutLine, "CSV must contain row 18");
	assert.ok(
		csvCutLine.endsWith(",-50000"),
		`CSV row for global expense cut must be negative (-50000), got: ${csvCutLine}`,
	);
});

test("Review 3 L7: row-meta helper throws on unknown rows and uses partial form for Gesamtbudget", () => {
	assert.throws(
		() => enrichKind({ row: 51, label: "Unbekannte Zeile", sign: -1, feeds: 18, amounts: [100] }),
		/unknown.*row 51|row 51/i,
		"enrichKind must throw for a row missing in row-meta.json instead of fabricating metadata",
	);
	assert.throws(
		() => enrichLine({ row: 51, item: null, label: "Unbekannte Zeile", total: false, amounts: [100] }, "financial"),
		/unknown.*row 51|row 51/i,
		"enrichLine must throw for an unknown financial row instead of inventing zeile-51",
	);
	const corr = enrichCorrection({
		kind: "amend",
		unit: {
			slug: "gesamtbudget",
			level: "Gesamtbudget",
			key: null,
			code: null,
			name: "Gesamtbudget",
			is_whole_budget: true,
		},
		statement: "result",
		row: 24,
		label: "Erträge aus internen Leistungsbeziehungen",
	});
	assert.equal(corr.block, "internal", "Gesamtbudget is a partial form (row 24 is internal, not overall closing)");
	const detail = enrichUnitDetail({
		unit: {
			slug: "gesamtbudget",
			level: "Gesamtbudget",
			key: null,
			code: null,
			name: "Gesamtbudget",
			is_whole_budget: true,
		},
		tables: [
			{
				statement: "result",
				lines: [
					{ row: 24, item: null, label: "Erträge aus internen Leistungsbeziehungen", total: false, amounts: [0] },
				],
			},
		],
	});
	assert.equal(detail.tables[0].lines[0].block, "internal");
});

test("Review income_final L4: unit page picture names a global expense cut instead of leaving it out", () => {
	// 27-row partial unit: staff 400,000 (sign=-1) minus global expense cut 50,000 (sign=+1) = 350,000 printed expenses.
	const kinds = [
		{
			row: 1,
			label: "Steuern und ähnliche Abgaben",
			sign: 1,
			feeds: 10,
			...PARTIAL_RESULT_27_META[1],
			amounts: [500_000],
		},
		{
			row: 11,
			label: "Personalaufwendungen",
			sign: -1,
			feeds: 19,
			...PARTIAL_RESULT_27_META[11],
			amounts: [400_000],
		},
		{
			row: 18,
			label: "Globale Minderaufwendungen",
			sign: 1,
			feeds: 19,
			...PARTIAL_RESULT_27_META[18],
			amounts: [50_000],
		},
	];
	const unitNode = {
		id: "unit-27",
		parent: "root",
		kind: "unit",
		label: "Unit 27",
		code: "1.1.1",
		unit: {
			slug: "produktbudget-11100",
			level: "Produktbudget",
			key: "11100",
			name: "Unit 27",
			code: "1.1.1",
			is_whole_budget: false,
		},
		figures: [{ fiscal_year: 2026, role: "plan", income: 500_000, expenses: 350_000, result: 150_000 }],
		kinds,
	};
	const col = { fiscalYear: 2026, role: "plan" };

	const explorerDe = prepareUnitKindExplorer(unitNode, null, "Unit 27", "de", 2026, "task", col);
	assert.ok(explorerDe, "unit kind explorer must render");
	const cutRowDe = explorerDe.rows.find((r) => r.id === "kind-18");
	assert.ok(cutRowDe, "L4: unit page picture must include a row naming the global expense cut (row 18)");
	assert.match(cutRowDe.amountExact, /50\.000/, "L4: global expense cut row must show 50.000 €");
	assert.match(cutRowDe.amountExact, /−|-/, "L4: global expense cut row must show a minus sign");
	assert.ok(explorerDe.ringNote, "L4: ring note must explain negative/subtracted expense rows");
	assert.equal(
		explorerDe.segments.some((s) => s.label === cutRowDe.label),
		false,
		"L4: global expense cut must not become a positive spending wedge in the ring",
	);

	const explorerEn = prepareUnitKindExplorer(unitNode, null, "Unit 27", "en", 2026, "task", col);
	assert.ok(explorerEn);
	const cutRowEn = explorerEn.rows.find((r) => r.id === "kind-18");
	assert.ok(cutRowEn, "L4 (EN): unit page picture must include the global expense cut row");
	assert.match(cutRowEn.amountExact, /50,000/);

	// Also verify Explain composition props keep the cut signed (not positive) and pin shares explicitly (L2).
	const comp = computeComposition(kinds, 0, 2026, 350_000);
	const staffComp = comp.items.find((i) => i.row === 11);
	const cutComp = comp.items.find((i) => i.row === 18);
	assert.ok(staffComp && cutComp);
	assert.ok(
		Math.abs((staffComp.share ?? 0) - 400_000 / 350_000) < 1e-12,
		"L2: positive kind share uses net expenses denominator (matching explain.test.mjs negative-kind invariant)",
	);
	assert.ok(Math.abs((cutComp.share ?? 0) - -50_000 / 350_000) < 1e-12);
	assert.ok(Math.abs((staffComp.share ?? 0) + (cutComp.share ?? 0) - 1) < 1e-12);

	const explainDe = prepareExplainProps(unitNode, null, "de", 2026, "task", "explain-heading", col);
	const cutExplainDe = explainDe?.composition?.items.find((i) => /Minderaufwendung|Global/i.test(i.everydayName));
	assert.ok(cutExplainDe, "L4: Explain composition must also name the global expense cut");
	assert.match(cutExplainDe.amount.exact, /−|-/);
});

test("review_1 L1: every exported function in supplements.ts and topics.ts is reachable from non-test src/", async () => {
	const srcRoot = path.join(pkgRoot, "src");
	async function walk(dir) {
		const out = [];
		for (const ent of await readdir(dir, { withFileTypes: true })) {
			const full = path.join(dir, ent.name);
			if (ent.isDirectory()) out.push(...(await walk(full)));
			else if (/\.(ts|js|astro|svelte)$/.test(ent.name)) out.push(full);
		}
		return out;
	}
	const srcFiles = await walk(srcRoot);
	const contents = new Map();
	for (const f of srcFiles) contents.set(f, await readFile(f, "utf8"));

	for (const rel of ["lib/supplements.ts", "lib/topics.ts"]) {
		const target = path.join(srcRoot, rel);
		const targetText = contents.get(target) ?? "";
		const exportedNames = [...targetText.matchAll(/^export function (\w+)\s*\(/gm)].map((m) => m[1]);
		// Compute reachability from all non-target src/ files through internal calls inside target.
		const externallyReferenced = new Set();
		for (const name of exportedNames) {
			const rx = new RegExp(`\\b${name}\\b`);
			for (const [f, text] of contents) {
				if (f !== target && rx.test(text)) {
					externallyReferenced.add(name);
					break;
				}
			}
		}
		// Any exported function with 0 external callers AND not called by any reachable function inside target is dead.
		const dead = [];
		for (const name of exportedNames) {
			if (externallyReferenced.has(name)) continue;
			// Check whether any externally-referenced function body calls `name` (approximate: count occurrences outside its own def).
			const stripped = targetText
				.replace(new RegExp(`export function ${name}\\b`), "")
				.replace(/buildInterestTopicSupplementNotice[\s\S]*?\n\}/, "");
			// Strictly: every exported function in these modules must have at least one non-self caller in src/
			// (either another file in src/ or a live function in the same file).
			const selfCallMatches = [...stripped.matchAll(new RegExp(`\\b${name}\\s*\\(`, "g"))].length;
			if (selfCallMatches === 0) dead.push(`${rel}:${name}`);
		}
		assert.deepEqual(dead, [], `L1: dead exported function(s) without callers in src/: ${dead.join(", ")}`);
	}
});

test("review_2 M1 & M2: no duplicate account-lines supplement builder or question code-node aggregator in portal src/", async () => {
	const suppText = await readFile(path.join(pkgRoot, "src/lib/supplements.ts"), "utf8");
	assert.doesNotMatch(
		suppText,
		/\bbuildAccountLinesSupplementNotice\b/,
		"M1: buildAccountLinesSupplementNotice must live once in Python haushalt.income, not duplicated in supplements.ts",
	);
	const qText = await readFile(path.join(pkgRoot, "src/lib/questions.ts"), "utf8");
	assert.doesNotMatch(
		qText,
		/\bresolveQuestionCodeNodes\b/,
		"M2: resolveQuestionCodeNodes must not aggregate code-targeted topics in questions.ts",
	);
	assert.doesNotMatch(
		qText,
		/\bfindTopNodeByCodes\b/,
		"M2: findTopNodeByCodes must not walk task trees by code in questions.ts",
	);
});

test("review_2 L6: validateTopicsPayload rejects topics.json missing whole_budget_interest or year amount_eur", () => {
	const baseTopic = {
		id: "steuern",
		name_de: "Steuern",
		name_en: "Taxes",
		years: [{ fiscal_year: 2026, amount_eur: 100_000 }],
	};
	// Missing whole_budget_interest must fail loudly with the refreeze hint.
	assert.throws(
		() => validateTopicsPayload({ topics: [baseTopic] }, "test topics"),
		/whole_budget_interest.*haushalt release.*haushalt freeze/i,
		"L6: validateTopicsPayload must refuse topics.json lacking whole_budget_interest",
	);
	// Missing amount_eur on a topic year must also fail loudly.
	assert.throws(
		() =>
			validateTopicsPayload(
				{
					topics: [{ ...baseTopic, years: [{ fiscal_year: 2026 }] }],
					whole_budget_interest: [],
					question_targets: [],
				},
				"test topics",
			),
		/amount_eur.*haushalt release.*haushalt freeze/i,
		"L6: validateTopicsPayload must refuse topic years lacking amount_eur",
	);
});

test("review_3 M2: validateTopicsPayload rejects topics.json missing question_targets", () => {
	assert.throws(
		() =>
			validateTopicsPayload(
				{
					topics: [],
					whole_budget_interest: [],
				},
				"test topics",
			),
		/question_targets.*haushalt release.*haushalt freeze/i,
		"M2: validateTopicsPayload must refuse topics.json lacking question_targets",
	);
});

test("review_topics_final L4: changed [questions] code gets its own message, not 'predates getTopics'", () => {
	const fakeTree = {
		byId: new Map([
			["root", { id: "root", kind: "root", code: null, unit: null }],
			["u1", { id: "u1", kind: "unit", code: "5.7.5", unit: { code: "5.7.5" } }],
		]),
	};
	assert.throws(
		() =>
			validateQuestionsConfig({ sport: { codes: ["5.7.5"] } }, [], new Map([[2026, fakeTree]]), [
				{ slot: "sport", codes: ["4.2.1", "4.2.4"], years: [] },
			]),
		(err) => {
			assert.ok(err instanceof Error);
			assert.match(err.message, /\[questions\]\.sport/i);
			assert.match(err.message, /instance\.toml/i);
			assert.match(err.message, /haushalt release.*haushalt freeze/i);
			assert.doesNotMatch(
				err.message,
				/predates `getTopics` answers/i,
				"L4: a changed [questions] code must NOT say the release predates getTopics answers",
			);
			return true;
		},
	);
});

test("review_series L3: compact-brief tasks table reads getSeries and never pairs unassigned across plans", async () => {
	process.env.HAUSHALT_API_DIR = fixtureApiRoot;
	const ars = "999990000000";
	const [origBudget, docList, origSeries, inv2026, task2026, task2025] = await Promise.all([
		getBudget(ars),
		listDocuments(ars),
		getSeries(ars),
		getInvestments(ars, 2026),
		getLens(ars, 2026, "task"),
		getLens(ars, 2025, "task"),
	]);
	const snapshots = await loadPlanSnapshots(ars, origBudget);

	// Scenario from review_series L3:
	// - Newest plan 2026 has NO actual column (2024 comes from plan 2025 instead).
	// - Both plans 2026 and 2025 have an `unassigned` node with distinct figures.
	// - `getSeries` gives area-1's 2024 actual figure (e.g. 6_400_000 / 1_200_000) and omits `unassigned`.
	const budget = structuredClone(origBudget);
	const fy2024 = budget.years.find((y) => y.fiscal_year === 2024);
	assert.ok(fy2024);
	fy2024.best = { ...fy2024.best, plan_year: 2025, role: "actual" };

	const strippedTask2026 = structuredClone(task2026);
	for (const node of strippedTask2026.nodes) {
		node.figures = node.figures.filter((f) => f.fiscal_year !== 2024);
	}
	const task2025WithUnassigned = structuredClone(task2025);
	task2025WithUnassigned.nodes.push({
		id: "unassigned",
		kind: "unassigned",
		parent: "root",
		code: null,
		label: "Allgemeine Finanzwirtschaft (im Plan ohne Zuordnung)",
		unit: null,
		figures: [{ fiscal_year: 2024, role: "actual", income: 99_999_999, expenses: 88_888_888, result: 11_111_111 }],
		kinds: [],
	});

	const modSnapshots = new Map(snapshots);
	const snap2026 = modSnapshots.get(2026);
	const snap2025 = modSnapshots.get(2025);
	assert.ok(snap2026 && snap2025);
	modSnapshots.set(2026, { ...snap2026, taskIndex: indexLensTree(strippedTask2026) });
	modSnapshots.set(2025, { ...snap2025, taskIndex: indexLensTree(task2025WithUnassigned) });

	const files = renderCompactBriefs({
		locale: "de",
		site: new URL("https://example.invalid"),
		budget,
		documents: docList.documents,
		snapshots: modSnapshots,
		accountsByYear: new Map(),
		incomeByYear: new Map(),
		series: origSeries,
		planTargetInvestments: inv2026,
		supplements: null,
		population: null,
		financeStats: null,
		topics: [],
		wholeBudgetInterest: [],
		taxOverview: null,
	});
	const tasksFile = files.find((f) => f.topic === "tasks");
	assert.ok(tasksFile, "expected tasks brief file");

	// Trackable area-1 still gets its 2024 actual figures from getSeries (not stripped 2026 tree).
	assert.match(
		tasksFile.text,
		/\*\*Innere Verwaltung\*\*\|7\.000\.000 €\|1\.400\.000 €\|\+5\.600\.000 €\|6\.400\.000 €\|1\.200\.000 €\|\+5\.200\.000 €/,
	);
	// Unassigned from plan 2025 (88.888.888 € / 99.999.999 €) must NEVER be paired onto plan 2026's unassigned row.
	assert.doesNotMatch(
		tasksFile.text,
		/88\.888\.888|99\.999\.999/,
		"L3: unassigned from plan 2025 must never be paired with plan 2026's unassigned row",
	);
	assert.match(
		tasksFile.text,
		/Allgemeine Finanzwirtschaft[^|]*\|3\.000\.000 €\|17\.100\.000 €\|−14\.100\.000 €\|–\|–\|–\|/,
		"L3: unassigned row across different plans must show dashes for actual columns",
	);
});

test("review_series L5: portal validators refuse frozen answers missing required check, diff, correction or root fields", async () => {
	process.env.HAUSHALT_API_DIR = fixtureApiRoot;
	const ars = "999990000000";
	const [series, comparisons, flow, investments] = await Promise.all([
		getSeries(ars),
		getComparisons(ars, 2026),
		getFlow(ars, 2026),
		getInvestments(ars, 2026),
	]);

	// 1. series.json missing root node
	const seriesNoRoot = structuredClone(series);
	seriesNoRoot.nodes = seriesNoRoot.nodes.filter((n) => n.kind !== "root");
	assert.throws(() => validateSeriesPayload(seriesNoRoot, "test series"), /root.*haushalt release.*haushalt freeze/i);

	// 2. series.json missing expenses_corrections on a basis point
	const seriesNoExpCorr = structuredClone(series);
	const bp = seriesNoExpCorr.nodes[0].years.find((y) => y.planned)?.planned;
	assert.ok(bp);
	delete bp.expenses_corrections;
	assert.throws(
		() => validateSeriesPayload(seriesNoExpCorr, "test series"),
		/expenses_corrections.*haushalt release.*haushalt freeze/i,
	);

	// 3. comparisons missing whole_budget_result_diffs
	const cmpNoDiffs = structuredClone(comparisons);
	delete cmpNoDiffs.default.whole_budget_result_diffs;
	assert.throws(
		() => validateComparisonsPayload(cmpNoDiffs, "test comparisons"),
		/whole_budget_result_diffs.*haushalt release.*haushalt freeze/i,
	);

	// 4. comparisons missing each of the 7 correction fields on a node
	for (const field of [
		"current_plan_all_result_corrections",
		"current_plan_descendant_corrected_unit_slugs",
		"current_accounts_all_result_corrections",
		"current_accounts_descendant_corrected_unit_slugs",
		"current_income_corrected",
		"current_expenses_corrected",
		"current_result_corrected",
	]) {
		const cmpNoField = structuredClone(comparisons);
		delete cmpNoField.default.lenses.task.nodes[0][field];
		assert.throws(
			() => validateComparisonsPayload(cmpNoField, "test comparisons"),
			/correction fields.*haushalt release.*haushalt freeze/i,
			`L5: comparisons missing ${field} must be refused`,
		);
	}

	// 5. flow missing held_back_count
	const flowNoHb = structuredClone(flow);
	delete flowNoHb.default.held_back_count;
	assert.throws(
		() => validateFlowPayload(flowNoHb, "test flow"),
		/held_back_count.*haushalt release.*haushalt freeze/i,
	);

	// 6. investments missing whole_budget_financial_diffs
	const invNoDiffs = structuredClone(investments);
	delete invNoDiffs.default.whole_budget_financial_diffs;
	assert.throws(
		() => validateInvestmentsPayload(invNoDiffs, "test investments"),
		/whole_budget_financial_diffs.*haushalt release.*haushalt freeze/i,
	);
});

test("hh-arch-supplements: getSupplements and validateSupplementsPayload refuse missing supplements.json or missing check fields", async () => {
	process.env.HAUSHALT_API_DIR = fixtureApiRoot;
	const ars = "999990000000";
	const supplements = await getSupplements(ars);
	assert.ok(Array.isArray(supplements.checks) && supplements.checks.length > 0);
	assert.ok(Array.isArray(supplements.plans) && supplements.plans.length === 1);

	// 1. Missing checks array
	const noChecks = structuredClone(supplements);
	delete noChecks.checks;
	assert.throws(() => validateSupplementsPayload(noChecks, "test supplements"), /haushalt release.*haushalt freeze/i);

	// 2. Invalid check status on plan entry
	const badCheck = structuredClone(supplements);
	badCheck.plans[0].check.status = "unknown_status";
	assert.throws(() => validateSupplementsPayload(badCheck, "test supplements"), /haushalt release.*haushalt freeze/i);

	// 3. Missing supplements.json in a frozen folder aborts getSupplements and Astro build
	const tmpRoot = await mkdtemp(path.join(pkgRoot, ".tmp-supp-missing-"));
	const apiDir = path.join(tmpRoot, "api");
	const outDir = path.join(tmpRoot, "dist");
	const prevApiDir = process.env.HAUSHALT_API_DIR;
	try {
		await cp(fixtureApiRoot, apiDir, { recursive: true });
		await rm(path.join(apiDir, `v1/budget/${ars}/supplements.json`));
		process.env.HAUSHALT_API_DIR = apiDir;
		await assert.rejects(() => getSupplements(ars), /haushalt release.*haushalt freeze/i);

		const res = spawnSync(astroBin, ["build", "--outDir", outDir], {
			cwd: pkgRoot,
			env: {
				...process.env,
				ASTRO_TELEMETRY_DISABLED: "1",
				HAUSHALT_API_DIR: apiDir,
				HAUSHALT_INSTANCE_FILE: path.join(pkgRoot, "tests/fixture/instance.toml"),
				BEVOELKERUNG_API_DIR: path.join(pkgRoot, "tests/fixture/population/api"),
				FINANZSTATISTIK_API_DIR: path.join(pkgRoot, "tests/fixture/finanzstatistik/api"),
			},
			encoding: "utf8",
		});
		assert.notEqual(res.status, 0, "Astro build must fail when supplements.json is missing");
		assert.match(res.stderr + res.stdout, /haushalt release.*haushalt freeze/i);
	} finally {
		process.env.HAUSHALT_API_DIR = prevApiDir;
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("Review 1 L1: validateSupplementsPayload refuses missing check/plan fields and validateComparisonsPayload refuses missing root", async () => {
	process.env.HAUSHALT_API_DIR = fixtureApiRoot;
	const ars = "999990000000";
	const supplements = await getSupplements(ars);
	const comparisons = await getComparisons(ars, 2026);

	// Empty checks list must be refused
	assert.throws(
		() => validateSupplementsPayload({ ...structuredClone(supplements), checks: [] }, "test empty checks"),
		/haushalt release.*haushalt freeze/i,
	);

	// Deleting any of the 12 check fields on checks[0] or plans[0].check must be refused
	const checkFields = [
		"plan_year",
		"supplement_count",
		"status",
		"result_overall_status",
		"financial_overall_status",
		"commitment_status",
		"changed_units_count",
		"derived_units_count",
		"changed_tables_count",
		"dropped_items_count",
		"tax_overview_changed_count",
		"tax_overview_unchanged_count",
	];
	for (const field of checkFields) {
		const brokenTop = structuredClone(supplements);
		delete brokenTop.checks[0][field];
		assert.throws(
			() => validateSupplementsPayload(brokenTop, `checks[0] missing ${field}`),
			/haushalt release.*haushalt freeze/i,
			`L1: checks[0] missing ${field} must be refused`,
		);
		const brokenPlan = structuredClone(supplements);
		delete brokenPlan.plans[0].check[field];
		assert.throws(
			() => validateSupplementsPayload(brokenPlan, `plans[0].check missing ${field}`),
			/haushalt release.*haushalt freeze/i,
			`L1: plans[0].check missing ${field} must be refused`,
		);
	}

	// Deleting required plan fields must be refused
	for (const field of [
		"supplements",
		"latest_supplement",
		"original_document",
		"result_changed",
		"financial_changed",
		"investments_changed",
		"loans_changed",
		"commitments_changed",
		"result_totals",
	]) {
		const broken = structuredClone(supplements);
		delete broken.plans[0][field];
		assert.throws(
			() => validateSupplementsPayload(broken, `plans[0] missing ${field}`),
			/haushalt release.*haushalt freeze/i,
			`L1: plans[0] missing ${field} must be refused`,
		);
	}

	// Deleting comparisons.default.lenses.task root node must be refused
	const cmpNoRoot = structuredClone(comparisons);
	cmpNoRoot.default.lenses.task.nodes = cmpNoRoot.default.lenses.task.nodes.filter((n) => n.id !== "root");
	assert.throws(
		() => validateComparisonsPayload(cmpNoRoot, "comparisons missing root"),
		/haushalt release.*haushalt freeze/i,
		"L1: comparisons missing root node must be refused",
	);
});
