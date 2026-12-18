// Unit tests for src/lib/explain.ts covering every arithmetic rule on small
// hand-made nodes: absence without kinds, composition with zero omission and
// negative amounts, coverage (root, deficit, surplus, balanced, empty), change
// thresholds, four-fifths / max-four kind contributions, child movers / new /
// ended children, and the six-row result bridge.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { compile } from "svelte/compiler";
import { render } from "svelte/server";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { indexLensTree } from "../src/lib/budget.ts";
import { classifyChangeDirection, explainNode, roundPercentDisplay } from "../src/lib/explain.ts";
import { prepareExplainProps } from "../src/lib/explain-props.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");

async function compileSvelteToDataUrl(filePath, extraRewrites = {}) {
	const source = await readFile(filePath, "utf8");
	const compiled = compile(source, { filename: filePath, generate: "server", css: "injected" });
	let code = compiled.js.code;
	const replacements = {
		"svelte/internal/server": import.meta.resolve("svelte/internal/server"),
		"d3-scale": import.meta.resolve("d3-scale"),
		...extraRewrites,
	};
	for (const [spec, resolved] of Object.entries(replacements)) {
		code = code.replaceAll(`'${spec}'`, JSON.stringify(resolved)).replaceAll(`"${spec}"`, JSON.stringify(resolved));
	}
	return `data:text/javascript;base64,${Buffer.from(code, "utf8").toString("base64")}`;
}

async function loadExplainComponent() {
	const termUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/Term.svelte"));
	const explainUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/Explain.svelte"), {
		"./Term.svelte": termUrl,
	});
	return (await import(explainUrl)).default;
}

function makeNode(overrides = {}) {
	return {
		id: "unit-test",
		parent: "group-1",
		kind: "unit",
		label: "Testeinheit",
		code: "1.1.1",
		unit: {
			slug: "produktbudget-test",
			level: "Produktbudget",
			key: "11100",
			code: "1.1.1",
			name: "Testeinheit",
		},
		figures: [
			{ fiscal_year: 2025, role: "previous_plan", income: 200_000, expenses: 1_000_000, result: -800_000 },
			{ fiscal_year: 2026, role: "plan", income: 250_000, expenses: 1_200_000, result: -950_000 },
		],
		kinds: [
			{ row: 4, label: "Öffentlich-rechtliche Leistungsentgelte", sign: 1, feeds: 10, amounts: [200_000, 250_000] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [600_000, 750_000] },
			{
				row: 13,
				label: "Aufwendungen für Sach- und Dienstleistungen",
				sign: -1,
				feeds: 18,
				amounts: [400_000, 450_000],
			},
		],
		...overrides,
	};
}

test("explainNode returns null when kinds are missing, empty, or plan figures are absent", () => {
	assert.equal(explainNode(makeNode({ kinds: undefined })), null);
	assert.equal(explainNode(makeNode({ kinds: [] })), null);
	assert.equal(
		explainNode(
			makeNode({
				figures: [{ fiscal_year: 2025, role: "previous_plan", income: 100, expenses: 200, result: -100 }],
			}),
		),
		null,
	);
	assert.equal(
		explainNode(
			makeNode({
				figures: [{ fiscal_year: 2026, role: "plan", income: null, expenses: null, result: null }],
				kinds: [{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [null] }],
			}),
		),
		null,
	);
});

test("composition sorts largest first, omits zeros with count, and keeps negative kinds so shares sum to 100%", () => {
	const node = makeNode({
		figures: [
			{ fiscal_year: 2025, role: "previous_plan", income: 100_000, expenses: 1_000_000, result: -900_000 },
			{ fiscal_year: 2026, role: "plan", income: 100_000, expenses: 1_000_000, result: -900_000 },
		],
		kinds: [
			{ row: 4, label: "Öffentlich-rechtliche Leistungsentgelte", sign: 1, feeds: 10, amounts: [100_000, 100_000] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [600_000, 600_000] },
			{ row: 12, label: "Versorgungsaufwendungen", sign: -1, feeds: 18, amounts: [0, 0] },
			{
				row: 13,
				label: "Aufwendungen für Sach- und Dienstleistungen",
				sign: -1,
				feeds: 18,
				amounts: [300_000, 450_000],
			},
			{ row: 14, label: "Bilanzielle Abschreibungen", sign: -1, feeds: 18, amounts: [100_000, null] },
			{ row: 16, label: "Sonstige ordentliche Aufwendungen", sign: -1, feeds: 18, amounts: [0, -50_000] },
		],
	});

	const exp = explainNode(node);
	assert.ok(exp);
	assert.equal(exp.composition.totalExpenses, 1_000_000);
	assert.equal(exp.composition.omittedZeroCount, 1);
	assert.equal(exp.composition.omittedUnprintedCount, 1);
	assert.deepEqual(
		exp.composition.items.map((item) => [item.row, item.amount]),
		[
			[11, 600_000],
			[13, 450_000],
			[16, -50_000],
		],
	);
	const amountSum = exp.composition.items.reduce((s, i) => s + i.amount, 0);
	const shareSum = exp.composition.items.reduce((s, i) => s + (i.share ?? 0), 0);
	assert.equal(amountSum, 1_000_000);
	assert.ok(Math.abs(shareSum - 1) < 1e-12, `Expected shares to sum to 1, got ${shareSum}`);
	assert.equal(exp.composition.items[2].share, -0.05);
});

test("coverage handles deficit, surplus, balanced, empty, root, and non-zero bridge adjustments", () => {
	// Deficit non-root with internal charges (-40k) so result (-840k) != income - expenses (-800k).
	const deficitNode = makeNode({
		figures: [{ fiscal_year: 2026, role: "plan", income: 200_000, expenses: 1_000_000, result: -840_000 }],
		kinds: [
			{ row: 4, label: "Öffentlich-rechtliche Leistungsentgelte", sign: 1, feeds: 10, amounts: [150_000] },
			{ row: 6, label: "Kostenerstattungen und Kostenumlagen", sign: 1, feeds: 10, amounts: [50_000] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [1_000_000] },
			{ row: 25, label: "Aufwendungen aus internen Leistungsbeziehungen", sign: -1, feeds: 26, amounts: [40_000] },
		],
	});
	const deficitExp = explainNode(deficitNode);
	assert.ok(deficitExp);
	assert.equal(deficitExp.coverage.status, "deficit");
	assert.equal(deficitExp.coverage.isRoot, false);
	assert.equal(deficitExp.coverage.generalFundsNeeded, 840_000);
	assert.equal(deficitExp.coverage.coverageShare, 0.2);
	assert.deepEqual(
		deficitExp.coverage.incomeItems.map((i) => i.row),
		[4, 6],
	);

	// Surplus non-root (income exceeds expenses).
	const surplusNode = makeNode({
		figures: [{ fiscal_year: 2026, role: "plan", income: 5_000_000, expenses: 1_000_000, result: 4_000_000 }],
		kinds: [
			{ row: 1, label: "Steuern und ähnliche Abgaben", sign: 1, feeds: 10, amounts: [5_000_000] },
			{ row: 15, label: "Transferaufwendungen", sign: -1, feeds: 18, amounts: [1_000_000] },
		],
	});
	const surplusExp = explainNode(surplusNode);
	assert.ok(surplusExp);
	assert.equal(surplusExp.coverage.status, "surplus");
	assert.equal(surplusExp.coverage.surplusAmount, 4_000_000);
	assert.equal(surplusExp.coverage.generalFundsNeeded, 0);

	// Balanced non-root.
	const balancedNode = makeNode({
		figures: [{ fiscal_year: 2026, role: "plan", income: 500_000, expenses: 500_000, result: 0 }],
		kinds: [
			{ row: 4, label: "Öffentlich-rechtliche Leistungsentgelte", sign: 1, feeds: 10, amounts: [500_000] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [500_000] },
		],
	});
	assert.equal(explainNode(balancedNode)?.coverage.status, "balanced");

	// Empty non-root (0 income, 0 expenses, 0 result).
	const emptyNode = makeNode({
		figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 0, result: 0 }],
		kinds: [{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [0] }],
	});
	const emptyExp = explainNode(emptyNode);
	assert.ok(emptyExp);
	assert.equal(emptyExp.coverage.status, "empty");
	assert.equal(emptyExp.composition.items.length, 0);
	assert.equal(emptyExp.composition.omittedZeroCount, 1);

	// Root surplus, deficit and balanced.
	const rootSurplus = explainNode(
		makeNode({
			id: "root",
			parent: null,
			kind: "root",
			figures: [{ fiscal_year: 2026, role: "plan", income: 2_000_000, expenses: 1_900_000, result: 100_000 }],
			kinds: [
				{ row: 1, label: "Steuern", sign: 1, feeds: 10, amounts: [2_000_000] },
				{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [1_900_000] },
			],
		}),
	);
	assert.equal(rootSurplus?.coverage.isRoot, true);
	assert.equal(rootSurplus?.coverage.status, "root_surplus");

	const rootDeficit = explainNode(
		makeNode({
			id: "root",
			parent: null,
			kind: "root",
			figures: [{ fiscal_year: 2026, role: "plan", income: 1_800_000, expenses: 1_900_000, result: -100_000 }],
			kinds: [
				{ row: 1, label: "Steuern", sign: 1, feeds: 10, amounts: [1_800_000] },
				{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [1_900_000] },
			],
		}),
	);
	assert.equal(rootDeficit?.coverage.status, "root_deficit");
	assert.equal(rootDeficit?.coverage.deficitAmount, 100_000);
});

test("change direction threshold calls below 1% AND below 1,000 EUR flat and everything else up/down", () => {
	assert.equal(classifyChangeDirection(0, 0), "flat");
	assert.equal(classifyChangeDirection(0, null), "flat");
	// Below 1,000 EUR AND below 1%: flat.
	assert.equal(classifyChangeDirection(999, 999 / 1_000_000), "flat");
	assert.equal(classifyChangeDirection(-999, -999 / 1_000_000), "flat");
	assert.equal(classifyChangeDirection(500, 500 / 50_001), "flat");
	// At or above 1,000 EUR even when below 1%: up/down.
	assert.equal(classifyChangeDirection(1_000, 1_000 / 1_000_000), "up");
	assert.equal(classifyChangeDirection(-1_000, -1_000 / 1_000_000), "down");
	// At or above 1% even when below 1,000 EUR: up/down.
	assert.equal(classifyChangeDirection(500, 500 / 50_000), "up");
	assert.equal(classifyChangeDirection(-500, -500 / 50_000), "down");
	// No previous base (percentChange === null) with non-zero delta: up/down.
	assert.equal(classifyChangeDirection(500, null), "up");
	assert.equal(classifyChangeDirection(-500, null), "down");
});

test("change is unavailable when previous_plan column or its expenses figure is missing", () => {
	const noPrevCol = explainNode(
		makeNode({
			figures: [{ fiscal_year: 2026, role: "plan", income: 100_000, expenses: 500_000, result: -400_000 }],
			kinds: [
				{ row: 4, label: "Gebühren", sign: 1, feeds: 10, amounts: [100_000] },
				{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [500_000] },
			],
		}),
	);
	assert.ok(noPrevCol);
	assert.equal(noPrevCol.change.available, false);
	assert.equal(noPrevCol.change.previousYear, null);

	const nullPrevExp = explainNode(
		makeNode({
			figures: [
				{ fiscal_year: 2025, role: "previous_plan", income: null, expenses: null, result: null },
				{ fiscal_year: 2026, role: "plan", income: 100_000, expenses: 500_000, result: -400_000 },
			],
			kinds: [
				{ row: 4, label: "Gebühren", sign: 1, feeds: 10, amounts: [null, 100_000] },
				{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [null, 500_000] },
			],
		}),
	);
	assert.ok(nullPrevExp);
	assert.equal(nullPrevExp.change.available, false);
	assert.equal(nullPrevExp.change.previousYear, 2025);
});

test("kind movers follow four-fifths rule, cap at four, include decreases, and sum with rest to total change", () => {
	// Case 1: 5 movers where top 2 explain exactly 4/5 (80%) of total absolute movement:
	// |+600k| + |-200k| = 800k out of 1,000k total abs movement -> stops at 2, rest = 3 (+100k + 60k + 40k = +200k).
	const nodeFourFifths = makeNode({
		figures: [
			{ fiscal_year: 2025, role: "previous_plan", income: 0, expenses: 2_000_000, result: -2_000_000 },
			{ fiscal_year: 2026, role: "plan", income: 0, expenses: 2_600_000, result: -2_600_000 },
		],
		kinds: [
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [800_000, 1_400_000] }, // +600k
			{ row: 12, label: "Versorgungsaufwendungen", sign: -1, feeds: 18, amounts: [100_000, 140_000] }, // +40k
			{ row: 13, label: "Sach- und Dienstleistungen", sign: -1, feeds: 18, amounts: [600_000, 400_000] }, // -200k
			{ row: 14, label: "Bilanzielle Abschreibungen", sign: -1, feeds: 18, amounts: [200_000, 300_000] }, // +100k
			{ row: 15, label: "Transferaufwendungen", sign: -1, feeds: 18, amounts: [300_000, 360_000] }, // +60k
		],
	});
	const exp1 = explainNode(nodeFourFifths);
	assert.ok(exp1?.change.available);
	assert.equal(exp1.change.delta, 600_000);
	assert.deepEqual(
		exp1.change.kindMovers.map((k) => [k.row, k.delta]),
		[
			[11, 600_000],
			[13, -200_000],
		],
	);
	assert.deepEqual(exp1.change.otherKinds, { amount: 200_000, count: 3 });
	assert.equal(
		exp1.change.kindMovers.reduce((s, k) => s + k.delta, 0) + exp1.change.otherKinds.amount,
		exp1.change.delta,
	);

	// Case 2: 6 equal-ish movers -> capped at 4 even though 4/6 < 4/5; remaining 2 go to otherKinds.
	const nodeMaxFour = makeNode({
		figures: [
			{ fiscal_year: 2025, role: "previous_plan", income: 0, expenses: 600_000, result: -600_000 },
			{ fiscal_year: 2026, role: "plan", income: 0, expenses: 1_200_000, result: -1_200_000 },
		],
		kinds: [
			{ row: 11, label: "K11", sign: -1, feeds: 18, amounts: [100_000, 200_000] },
			{ row: 12, label: "K12", sign: -1, feeds: 18, amounts: [100_000, 200_000] },
			{ row: 13, label: "K13", sign: -1, feeds: 18, amounts: [100_000, 200_000] },
			{ row: 14, label: "K14", sign: -1, feeds: 18, amounts: [100_000, 200_000] },
			{ row: 15, label: "K15", sign: -1, feeds: 18, amounts: [100_000, 200_000] },
			{ row: 16, label: "K16", sign: -1, feeds: 18, amounts: [100_000, 200_000] },
		],
	});
	const exp2 = explainNode(nodeMaxFour);
	assert.ok(exp2?.change.available);
	assert.equal(exp2.change.kindMovers.length, 4);
	assert.deepEqual(exp2.change.otherKinds, { amount: 200_000, count: 2 });
	assert.equal(
		exp2.change.kindMovers.reduce((s, k) => s + k.delta, 0) + exp2.change.otherKinds.amount,
		exp2.change.delta,
	);

	// Case 3: offsetting movers summing to 0 net change still list both offsetting kinds.
	const nodeOffset = makeNode({
		figures: [
			{ fiscal_year: 2025, role: "previous_plan", income: 0, expenses: 1_000_000, result: -1_000_000 },
			{ fiscal_year: 2026, role: "plan", income: 0, expenses: 1_000_000, result: -1_000_000 },
		],
		kinds: [
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [500_000, 700_000] }, // +200k
			{ row: 13, label: "Sach- und Dienstleistungen", sign: -1, feeds: 18, amounts: [500_000, 300_000] }, // -200k
		],
	});
	const exp3 = explainNode(nodeOffset);
	assert.ok(exp3?.change.available);
	assert.equal(exp3.change.direction, "flat");
	assert.equal(exp3.change.kindMovers.length, 2);
	assert.equal(exp3.change.otherKinds, null);
});

test("children movers pick top three continuing movers and separate new and ended children", () => {
	const makeChild = (id, label, prevExp, planExp) => ({
		id,
		parent: "parent-1",
		kind: "unit",
		label,
		code: null,
		unit: { slug: id, level: "Produktbudget", key: null, code: null, name: label },
		figures: [
			{
				fiscal_year: 2025,
				role: "previous_plan",
				income: 0,
				expenses: prevExp,
				result: prevExp === null ? null : -prevExp,
			},
			{ fiscal_year: 2026, role: "plan", income: 0, expenses: planExp, result: planExp === null ? null : -planExp },
		],
	});

	const children = [
		makeChild("c1", "Einheit Eins", 100_000, 120_000), // +20k
		makeChild("c2", "Einheit Zwei", 500_000, 350_000), // -150k
		makeChild("c3", "Einheit Drei", 200_000, 450_000), // +250k
		makeChild("c4", "Einheit Vier", 300_000, 380_000), // +80k
		makeChild("c5", "Einheit Neu Null", null, 300_000), // new (null prev)
		makeChild("c6", "Einheit Neu Zero", 0, 50_000), // new (0 prev)
		makeChild("c7", "Einheit Weg", 400_000, 0), // ended (0 plan)
		makeChild("c8", "Einheit Weg Null", 90_000, null), // ended (null plan)
		makeChild("c9", "Einheit Gleich", 100_000, 100_000), // unchanged
	];

	const parent = makeNode({ id: "parent-1", kind: "group", unit: null });
	const exp = explainNode(parent, children);
	assert.ok(exp?.change.available);
	assert.equal(exp.change.hasChildren, true);
	assert.deepEqual(
		exp.change.childMovers.map((c) => [c.id, c.delta]),
		[
			["c3", 250_000],
			["c2", -150_000],
			["c4", 80_000],
		],
	);
	assert.deepEqual(
		exp.change.newChildren.map((c) => [c.id, c.planAmount]),
		[
			["c5", 300_000],
			["c6", 50_000],
		],
	);
	assert.deepEqual(
		exp.change.endedChildren.map((c) => [c.id, c.previousAmount]),
		[
			["c7", 400_000],
			["c8", 90_000],
		],
	);
});

test("bridge keeps all six rows even when financial and internal blocks are zero and sums to the result", () => {
	// Zero financial & internal blocks stay in the table as 0.
	const simpleExp = explainNode(makeNode());
	assert.ok(simpleExp);
	assert.deepEqual(
		simpleExp.bridge.rows.map((r) => [r.kind, r.amount]),
		[
			["ordinary_income", 250_000],
			["ordinary_expenses", -1_200_000],
			["ordinary_balance", -950_000],
			["financial_result", 0],
			["internal_charges", 0],
			["result", -950_000],
		],
	);

	// Non-zero interest (20, 21) and internal charges (24, 25).
	const richNode = makeNode({
		figures: [{ fiscal_year: 2026, role: "plan", income: 1_000_000, expenses: 900_000, result: 75_000 }],
		kinds: [
			{ row: 1, label: "Steuern", sign: 1, feeds: 10, amounts: [1_000_000] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [900_000] },
			{ row: 20, label: "Finanzerträge", sign: 1, feeds: 22, amounts: [30_000] },
			{ row: 21, label: "Zinsen und sonstige Finanzaufwendungen", sign: -1, feeds: 22, amounts: [80_000] },
			{ row: 24, label: "Erträge aus internen Leistungsbeziehungen", sign: 1, feeds: 26, amounts: [60_000] },
			{ row: 25, label: "Aufwendungen aus internen Leistungsbeziehungen", sign: -1, feeds: 26, amounts: [35_000] },
		],
	});
	const richExp = explainNode(richNode);
	assert.ok(richExp);
	assert.equal(richExp.bridge.interestReceived, 30_000);
	assert.equal(richExp.bridge.interestPaid, 80_000);
	assert.equal(richExp.bridge.financialResult, -50_000);
	assert.equal(richExp.bridge.internalReceived, 60_000);
	assert.equal(richExp.bridge.internalCharged, 35_000);
	assert.equal(richExp.bridge.internalResult, 25_000);
	assert.equal(
		richExp.bridge.ordinaryBalance + richExp.bridge.financialResult + richExp.bridge.internalResult,
		richExp.bridge.result,
	);
	assert.deepEqual(
		richExp.bridge.rows.map((r) => [r.kind, r.amount]),
		[
			["ordinary_income", 1_000_000],
			["ordinary_expenses", -900_000],
			["ordinary_balance", 100_000],
			["financial_result", -50_000],
			["internal_charges", 25_000],
			["result", 75_000],
		],
	);
});

test("prepareExplainProps falls back to printed label for unknown row numbers and renders accessible Explain.svelte in both languages", async () => {
	const Explain = await loadExplainComponent();
	const root = makeNode({
		id: "root",
		parent: null,
		kind: "root",
		label: "Gesamthaushalt",
		code: null,
		unit: null,
		figures: [
			{ fiscal_year: 2025, role: "previous_plan", income: 1_000_000, expenses: 900_000, result: 100_000 },
			{ fiscal_year: 2026, role: "plan", income: 1_100_000, expenses: 1_000_000, result: 75_000 },
		],
		kinds: [
			{ row: 1, label: "Steuern und ähnliche Abgaben", sign: 1, feeds: 10, amounts: [1_000_000, 1_100_000] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [700_000, 750_000] },
			{ row: 99, label: "Sonderzeile unbekannt", sign: -1, feeds: 18, amounts: [200_000, 250_000] },
			{ row: 20, label: "Finanzerträge", sign: 1, feeds: 22, amounts: [0, 30_000] },
			{ row: 21, label: "Zinsen", sign: -1, feeds: 22, amounts: [0, 80_000] },
			{ row: 24, label: "Interne Erträge", sign: 1, feeds: 26, amounts: [0, 60_000] },
			{ row: 25, label: "Interne Aufwendungen", sign: -1, feeds: 26, amounts: [0, 35_000] },
		],
	});
	const area = makeNode({
		id: "area-1",
		parent: "root",
		kind: "area",
		label: "Schule und Kultur",
		code: "2",
		unit: null,
		figures: root.figures,
		kinds: root.kinds,
	});
	const tree = {
		release: { label: "2026-01-15.1", released_at: "2026-01-15T10:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plan_year: 2026,
		lens: "task",
		nodes: [root, area],
	};
	const index = indexLensTree(tree);

	for (const locale of ["de", "en"]) {
		// On the task lens root (where the flow picture and statement table stand above Explain),
		// Explain omits composition and coverage (hh-web-order Req 3): h2 + change + bridge.
		const rootProps = prepareExplainProps(root, index, locale, 2026, "task");
		assert.ok(rootProps);
		assert.equal(rootProps.composition, null, `${locale}: task root Explain omits composition`);
		assert.equal(rootProps.coverage, null, `${locale}: task root Explain omits coverage`);
		const { body: rootBody } = render(Explain, { props: rootProps });
		const rootHeadings = [...rootBody.matchAll(/<(h[1-6])\b[^>]*>/gi)].map((m) => m[1].toLowerCase());
		assert.deepEqual(rootHeadings, ["h2", "h3", "h3"], `${locale}: task root expected h2 then two h3 headings`);

		// Review 1 L1: on the department lens root (which has no flow picture or statement table),
		// Explain keeps composition and coverage so the by-kind breakdown is not lost.
		const deptRootProps = prepareExplainProps(root, index, locale, 2026, "department");
		assert.ok(deptRootProps);
		assert.ok(deptRootProps.composition !== null, `${locale}: department root Explain must keep composition`);
		assert.ok(deptRootProps.coverage !== null, `${locale}: department root Explain must keep coverage`);

		// On a non-root node, Explain renders all four parts: h2 followed by four h3s.
		const props = prepareExplainProps(area, index, locale, 2026, "task");
		assert.ok(props);
		const { body } = render(Explain, { props });

		// No script tags shipped.
		assert.doesNotMatch(body, /<script\b/i, `${locale}: Explain.svelte must ship no script`);
		// Headings in order: one h2 followed by four h3s.
		const headings = [...body.matchAll(/<(h[1-6])\b[^>]*>/gi)].map((m) => m[1].toLowerCase());
		assert.deepEqual(headings, ["h2", "h3", "h3", "h3", "h3"], `${locale}: expected h2 then four h3 headings`);
		// Bridge table has focusable labelled region, caption, and th scope.
		assert.match(body, /<section\b[^>]*tabindex="0"[^>]*aria-label="[^"]+"/);
		assert.match(body, /<caption\b[^>]*>[\s\S]+?<\/caption>/);
		assert.match(body, /<th\b[^>]*scope="col"/);
		assert.match(body, /<th\b[^>]*scope="row"/);
		// Unknown row 99 falls back to printed label without repeating it in brackets.
		assert.ok(body.includes("Sonderzeile unbekannt"));
		assert.equal(body.includes("(Sonderzeile unbekannt)"), false);
		if (locale === "en") {
			assert.match(body, /<span\b[^>]*lang="de"[^>]*>Personalaufwendungen<\/span>/);
			assert.match(body, /<span\b[^>]*lang="de"[^>]*>Sonderzeile unbekannt<\/span>/);
			assert.ok(body.includes("What is behind this figure?"));
			assert.ok(body.includes("/en/method/"));
		} else {
			assert.ok(body.includes("Was steckt dahinter?"));
			assert.ok(body.includes("/methode/"));
		}
	}
});

function parseExactEuro(text) {
	const normalized = text.replace(/\u2212/g, "-").replace(/[^\d-]/g, "");
	const value = Number.parseInt(normalized, 10);
	assert.ok(!Number.isNaN(value), `Failed to parse exact euro amount "${text}"`);
	return value;
}

function parseSharePercent(text) {
	const normalized = text
		.replace(/\u2212/g, "-")
		.replace(",", ".")
		.replace(/[^\d.-]/g, "");
	const value = Number.parseFloat(normalized);
	assert.ok(!Number.isNaN(value), `Failed to parse share percentage "${text}"`);
	return value;
}

function extractHeadingLevels(html) {
	return [...html.matchAll(/<h([1-6])\b[^>]*>/gi)].map((m) => Number.parseInt(m[1], 10));
}

function assertHeadingsInOrder(html, label) {
	const levels = extractHeadingLevels(html);
	assert.equal(levels[0], 1, `${label}: first heading must be h1`);
	for (let i = 1; i < levels.length; i++) {
		assert.ok(
			levels[i] <= levels[i - 1] + 1,
			`${label}: heading level jumped from h${levels[i - 1]} to h${levels[i]} (${levels.join(",")})`,
		);
	}
}

function routeToFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

test("fixture kinds satisfy the OpenAPI arithmetic identity on every node of both lenses", async () => {
	const planDir = path.join(fixtureApiRoot, "v1/budget/999990000000/plans/2026");
	for (const lens of ["task", "department"]) {
		const tree = JSON.parse(await readFile(path.join(planDir, `lenses/${lens}.json`), "utf8"));
		for (const node of tree.nodes) {
			assert.ok(Array.isArray(node.kinds) && node.kinds.length > 0, `${lens}/${node.id}: missing kinds`);
			for (let colIdx = 0; colIdx < node.figures.length; colIdx++) {
				const fig = node.figures[colIdx];
				let incSum = 0;
				let expSum = 0;
				let resSum = 0;
				let hasAny = false;
				for (const kind of node.kinds) {
					assert.equal(kind.amounts.length, node.figures.length);
					const amt = kind.amounts[colIdx];
					if (amt === null) continue;
					hasAny = true;
					resSum += kind.sign * amt;
					if (kind.feeds === 10) incSum += amt;
					if (kind.feeds === 18) expSum += amt;
				}
				if (fig.income !== null) assert.equal(incSum, fig.income, `${lens}/${node.id} col ${colIdx} income`);
				if (fig.expenses !== null) assert.equal(expSum, fig.expenses, `${lens}/${node.id} col ${colIdx} expenses`);
				if (fig.result !== null) assert.equal(resSum, fig.result, `${lens}/${node.id} col ${colIdx} result`);
				if (!hasAny) {
					assert.equal(fig.income, null);
					assert.equal(fig.expenses, null);
					assert.equal(fig.result, null);
				}
			}
		}
	}
});

test("built fixture pages verify Explain content, arithmetic invariants, headings, languages and zero JS", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-explain-"));
	try {
		const build = spawnSync(astroBin, ["build", "--outDir", distDir], {
			cwd: pkgRoot,
			env: { ...process.env, ASTRO_TELEMETRY_DISABLED: "1", HAUSHALT_API_DIR: fixtureApiRoot },
			encoding: "utf8",
		});
		assert.equal(build.status, 0, `astro build failed:\n${build.stdout}\n${build.stderr}`);

		const taskTree = JSON.parse(
			await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
		);
		const byId = new Map(taskTree.nodes.map((n) => [n.id, n]));

		const pagesToVerify = [
			{
				nodeId: "root",
				de: "/2026/",
				en: "/en/2026/",
				pictureMarker: "data-level-explorer",
				hasOtherKinds: true,
				expectChildMoverLinks: 3,
			},
			{
				nodeId: "group-2-1",
				de: "/2026/aufgabe/group-2-1/",
				en: "/en/2026/task/group-2-1/",
				pictureMarker: "data-level-explorer",
				expectNewChild: "Kulturförderung",
				expectChildMoverLinks: 3,
			},
			{
				nodeId: "unit-produktbudget-11201",
				de: "/2026/aufgabe/unit-produktbudget-11201/",
				en: "/en/2026/task/unit-produktbudget-11201/",
				pictureMarker: "data-level-explorer",
				expectEndedChild: "Wahlen und Statistik",
				expectFlat: true,
				expectChildMoverLinks: 1,
			},
			{
				nodeId: "unit-produktbudget-11101",
				de: "/2026/einheit/produktbudget-11101/",
				en: "/en/2026/unit/produktbudget-11101/",
				pictureMarker: "data-unit-chart",
			},
			{
				nodeId: "unit-produktbudget-11203",
				de: "/2026/einheit/produktbudget-11203/",
				en: "/en/2026/unit/produktbudget-11203/",
				pictureMarker: "data-unit-chart",
				expectEmptyComposition: true,
				expectZeroNoteNoOther: true,
				expectDirection: "down",
			},
			{
				nodeId: "unit-produktbudget-12101",
				de: "/2026/einheit/produktbudget-12101/",
				en: "/en/2026/unit/produktbudget-12101/",
				pictureMarker: "data-unit-chart",
				expectZeroNote: true,
			},
			{
				nodeId: "unit-produktbudget-21103",
				de: "/2026/einheit/produktbudget-21103/",
				en: "/en/2026/unit/produktbudget-21103/",
				pictureMarker: "data-unit-chart",
				expectNegativeKind: true,
			},
			{
				nodeId: "unit-produktbudget-21109",
				de: "/2026/einheit/produktbudget-21109/",
				en: "/en/2026/unit/produktbudget-21109/",
				pictureMarker: "data-unit-chart",
				expectUnavailableChange: true,
			},
			{
				nodeId: "unit-produktbudget-90001",
				de: "/2026/einheit/produktbudget-90001/",
				en: "/en/2026/unit/produktbudget-90001/",
				pictureMarker: "data-unit-chart",
				expectSurplusUnit: true,
			},
		];

		const observedDirections = new Set();

		for (const spec of pagesToVerify) {
			const node = byId.get(spec.nodeId);
			assert.ok(node, `Missing node ${spec.nodeId}`);
			const planFig = node.figures.find((f) => f.role === "plan");
			const prevFig = node.figures.find((f) => f.role === "previous_plan");

			for (const locale of ["de", "en"]) {
				const route = spec[locale];
				const html = await readFile(routeToFile(distDir, route), "utf8");
				const label = `${locale}:${route}`;

				// No external .js loaded, headings in order, Explain present below picture and above glossary notes.
				assert.doesNotMatch(html, /\b(?:src|href)\s*=\s*["'][^"']+\.m?js(?:[?#][^"']*)?["']/i, `${label}: no .js`);
				assertHeadingsInOrder(html, label);

				const explainMatch = html.match(/<section\b[^>]*data-explain\b[^>]*>([\s\S]*?)<\/section>\s*(?!<\/table>)/i);
				assert.ok(explainMatch, `${label}: missing Explain section`);
				const picIdx = html.indexOf(spec.pictureMarker);
				const expIdx = explainMatch.index ?? -1;
				const lastTermsIdx = html.lastIndexOf('class="term-notes');
				assert.ok(picIdx >= 0 && expIdx > picIdx, `${label}: Explain must sit below picture`);
				assert.ok(lastTermsIdx > expIdx, `${label}: Explain must sit above glossary notes`);

				// Language-specific section heading, part headings & footnote.
				const t = locale === "de" ? de.explain : en.explain;
				assert.ok(html.includes(t.heading), `${label}: missing localized heading "${t.heading}"`);
				if (node.kind === "root") {
					// hh-web-order Req 3: on a year's root, Explain omits composition and coverage.
					assert.doesNotMatch(html, /data-explain-part="composition"/, `${label}: root omits composition`);
					assert.doesNotMatch(html, /data-explain-part="coverage"/, `${label}: root omits coverage`);
				} else {
					assert.ok(
						html.includes(t.coverage.modes.planned.heading),
						`${label}: missing coverage heading "${t.coverage.modes.planned.heading}"`,
					);
				}
				assert.ok(
					html.includes(t.change.modes.planned.heading),
					`${label}: missing change heading "${t.change.modes.planned.heading}"`,
				);
				assert.ok(html.includes(t.footnoteText), `${label}: missing localized footnote`);

				// Part 1: Composition amounts sum to node expenses, rounded shares sum to exact 100.0%.
				// On root pages (hh-web-order), Explain omits composition. On unit pages (hh-web-picture req 9),
				// composition moves into the unit's picture block (data-unit-picture-section) so it is never duplicated.
				const isUnitPage = node.kind === "unit" && (route.includes("/einheit/") || route.includes("/unit/"));
				if (node.kind === "root") {
					assert.doesNotMatch(html, /data-explain-composition/, `${label}: root omits composition list`);
				} else if (isUnitPage) {
					assert.doesNotMatch(
						explainMatch[1],
						/data-explain-part="composition"|data-explain-composition/,
						`${label}: unit page Explain must not duplicate composition`,
					);
					const unitPicSection =
						html.match(/<section\b[^>]*data-unit-picture-section[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
					assert.ok(unitPicSection.length > 0, `${label}: unit page missing data-unit-picture-section`);
					if (spec.expectEmptyComposition) {
						assert.doesNotMatch(
							unitPicSection,
							/data-level-explorer/,
							`${label}: empty unit must not render LevelExplorer`,
						);
						assert.match(unitPicSection, /data-unit-picture-empty/, `${label}: empty unit must show empty note`);
						if (spec.expectZeroNoteNoOther) {
							const zeroMatch = unitPicSection.match(/<p\b[^>]*data-explain-zero-note[^>]*>([\s\S]*?)<\/p>/i);
							assert.ok(zeroMatch, `${label}: expected omitted-zero note on empty unit`);
							const forbidden = locale === "de" ? "weitere" : "other";
							assert.equal(
								zeroMatch[1].includes(forbidden),
								false,
								`${label}: empty-list zero note must not say "${forbidden}": ${zeroMatch[1]}`,
							);
						}
					} else {
						assert.match(
							unitPicSection,
							/data-level-explorer/,
							`${label}: unit picture section must render LevelExplorer`,
						);
						const compExactAmounts = [
							...unitPicSection.matchAll(/<span class="bar-amount[^"]*"[^>]*title="([^"]+)"[^>]*>/gi),
						].map((m) => parseExactEuro(m[1]));
						const compSum = compExactAmounts.reduce((a, b) => a + b, 0);
						assert.equal(compSum, planFig.expenses, `${label}: unit picture kind amounts must sum to node expenses`);

						const compShares = [...unitPicSection.matchAll(/<span class="bar-share[^"]*">([^<]+)<\/span>/gi)].map((m) =>
							parseSharePercent(m[1]),
						);
						const shareSum = compShares.reduce((a, b) => a + b, 0);
						assert.ok(
							Math.abs(shareSum - 100) < 0.05,
							`${label}: unit picture kind shares must sum to 100.0% (got ${shareSum})`,
						);
						if (spec.expectNegativeKind) {
							assert.ok(
								compExactAmounts.some((v) => v < 0),
								`${label}: expected negative kind amount in unit picture list`,
							);
						}
						if (spec.expectZeroNote) {
							assert.match(unitPicSection, /data-explain-zero-note/, `${label}: expected omitted-zero sentence`);
						}
					}
				} else if (spec.expectEmptyComposition) {
					assert.doesNotMatch(html, /data-explain-composition/, `${label}: empty unit must not list expense kinds`);
					if (spec.expectZeroNoteNoOther) {
						const zeroMatch = html.match(/<p\b[^>]*data-explain-zero-note[^>]*>([\s\S]*?)<\/p>/i);
						assert.ok(zeroMatch, `${label}: expected omitted-zero note on empty unit`);
						const forbidden = locale === "de" ? "weitere" : "other";
						assert.equal(
							zeroMatch[1].includes(forbidden),
							false,
							`${label}: empty-list zero note must not say "${forbidden}": ${zeroMatch[1]}`,
						);
					}
				} else {
					const compMatch = html.match(/<ol\b[^>]*data-explain-composition[^>]*>([\s\S]*?)<\/ol>/i);
					assert.ok(compMatch, `${label}: missing composition list`);
					const compExactAmounts = [
						...compMatch[1].matchAll(/<span class="amt[^"]*"[^>]*>[\s\S]*?<span class="sr-only">([^<]+)<\/span>/gi),
					].map((m) => parseExactEuro(m[1]));
					const compSum = compExactAmounts.reduce((a, b) => a + b, 0);
					assert.equal(compSum, planFig.expenses, `${label}: composition amounts must sum to node expenses`);

					const compShares = [...compMatch[1].matchAll(/<span class="explain-share[^"]*">([^<]+)<\/span>/gi)].map((m) =>
						parseSharePercent(m[1]),
					);
					const shareSum = compShares.reduce((a, b) => a + b, 0);
					assert.ok(
						Math.abs(shareSum - 100) < 0.05,
						`${label}: composition shares must sum to 100.0% (got ${shareSum})`,
					);
					if (spec.expectNegativeKind) {
						assert.ok(
							compExactAmounts.some((v) => v < 0),
							`${label}: expected negative kind amount in composition`,
						);
					}
					if (spec.expectZeroNote) {
						assert.match(html, /data-explain-zero-note/, `${label}: expected omitted-zero sentence`);
					}
				}

				// Part 2: Coverage list reconciles to expenses for non-root deficit/balanced nodes with expenses; surplus unit wording.
				if (node.kind !== "root" && planFig.result <= 0 && planFig.expenses > 0) {
					const covListMatch = html.match(/<ul\b[^>]*data-explain-coverage[^>]*>([\s\S]*?)<\/ul>/i);
					assert.ok(covListMatch, `${label}: missing coverage list`);
					const covAmts = [
						...covListMatch[1].matchAll(/<span class="amt[^"]*"[^>]*>[\s\S]*?<span class="sr-only">([^<]+)<\/span>/gi),
					].map((m) => parseExactEuro(m[1]));
					assert.equal(
						covAmts.reduce((a, b) => a + b, 0),
						planFig.expenses,
						`${label}: coverage list entries must sum to expenses`,
					);
				}
				if (spec.expectSurplusUnit) {
					const covMatch = html.match(/<p\b[^>]*data-explain-coverage-summary[^>]*>([\s\S]*?)<\/p>/i);
					assert.ok(covMatch);
					const phrase =
						locale === "de"
							? node.kind === "unit"
								? "mehr ein, als sie kostet"
								: "mehr ein, als er kostet"
							: "brings in more than it costs";
					assert.ok(covMatch[1].includes(phrase), `${label}: surplus unit must say "${phrase}"`);
				}

				// Part 3: Change sentence direction word AND signed figure match plan - previous; kind contributions + rest equal change.
				if (spec.expectUnavailableChange) {
					assert.match(html, /data-explain-change-unavailable/, `${label}: expected unavailable change note`);
					assert.doesNotMatch(html, /data-explain-kind-movers/, `${label}: must not list kind movers when unavailable`);
				} else {
					const expectedDelta = planFig.expenses - prevFig.expenses;
					const expectedDir = classifyChangeDirection(
						expectedDelta,
						prevFig.expenses > 0 ? expectedDelta / prevFig.expenses : null,
					);
					if (spec.expectDirection) {
						assert.equal(expectedDir, spec.expectDirection, `${label}: fixture direction mismatch`);
					}
					observedDirections.add(expectedDir);

					const summaryMatch = html.match(/<p\b[^>]*data-explain-change-summary[^>]*>([\s\S]*?)<\/p>/i);
					assert.ok(summaryMatch, `${label}: missing change summary`);
					const summaryText = summaryMatch[1].replace(/<!--[\s\S]*?-->/g, "");
					const summaryPlain = summaryText
						.replace(/<[^>]+>/g, " ")
						.replace(/\s+/g, " ")
						.trim();

					const upPhrase = locale === "de" ? "steigen die geplanten Ausgaben" : "rise by";
					const downPhrase = locale === "de" ? "sinken die geplanten Ausgaben" : "fall by";
					const flatPhrase = locale === "de" ? "bleiben die geplanten Ausgaben" : "stay nearly unchanged";
					const unchangedPhrase = locale === "de" ? "unverändert" : "stay unchanged";

					if (expectedDelta === 0) {
						assert.ok(
							summaryPlain.includes(unchangedPhrase),
							`${label}: exact zero diff must say "${unchangedPhrase}": ${summaryPlain}`,
						);
						assert.doesNotMatch(
							summaryPlain,
							/(?:0\s*€|€\s*0|0,0\s*%|0\.0\s*%|nahezu gleich|nearly unchanged)/i,
							`${label}: exact zero diff must not print 0 €, 0%, or nearly unchanged: ${summaryPlain}`,
						);
					} else {
						const summaryExact = summaryText.match(
							/<span class="amt[^"]*"[^>]*>[\s\S]*?<span class="sr-only">([^<]+)<\/span>/i,
						);
						assert.ok(summaryExact, `${label}: missing exact amount in change summary`);
						const parsedSummaryAmt = parseExactEuro(summaryExact[1]);

						if (expectedDir === "up") {
							assert.ok(summaryText.includes(upPhrase), `${label}: rising node must say "${upPhrase}": ${summaryText}`);
							assert.equal(
								summaryText.includes(downPhrase),
								false,
								`${label}: rising node must not say "${downPhrase}"`,
							);
							assert.equal(parsedSummaryAmt, expectedDelta, `${label}: rising amount must equal +delta`);
							assert.match(summaryText, /\([+]\d/, `${label}: rising percent must carry leading "+"`);
						} else if (expectedDir === "down") {
							assert.ok(
								summaryText.includes(downPhrase),
								`${label}: falling node must say "${downPhrase}": ${summaryText}`,
							);
							assert.equal(summaryText.includes(upPhrase), false, `${label}: falling node must not say "${upPhrase}"`);
							assert.equal(-parsedSummaryAmt, expectedDelta, `${label}: falling direction + amount must equal delta`);
							assert.match(summaryText, /\(\u2212\d/, `${label}: falling percent must carry leading minus`);
						} else {
							assert.ok(summaryText.includes(flatPhrase), `${label}: expected flat phrase "${flatPhrase}"`);
							assert.equal(parsedSummaryAmt, expectedDelta, `${label}: flat signed amount must equal delta`);
						}
					}
					if (spec.expectFlat) {
						assert.equal(expectedDir, "flat", `${label}: expected flat direction`);
					}

					const moversMatch = html.match(/<ul\b[^>]*data-explain-kind-movers[^>]*>([\s\S]*?)<\/ul>/i);
					if (moversMatch) {
						const moverAmts = [
							...moversMatch[1].matchAll(/<span class="amt[^"]*"[^>]*>[\s\S]*?<span class="sr-only">([^<]+)<\/span>/gi),
						].map((m) => parseExactEuro(m[1]));
						const moverSum = moverAmts.reduce((a, b) => a + b, 0);
						assert.equal(moverSum, expectedDelta, `${label}: kind contributions + rest must equal change`);
						if (spec.hasOtherKinds) {
							assert.match(moversMatch[1], /data-kind-mover="other"/, `${label}: expected combined rest item`);
							assert.ok(
								moversMatch[1].includes(t.change.otherKindsLabel),
								`${label}: expected "${t.change.otherKindsLabel}"`,
							);
						}
					} else {
						assert.equal(expectedDelta, 0, `${label}: kind movers may only be omitted when no kind changed`);
					}

					if (spec.expectChildMoverLinks) {
						const childMoversMatch = html.match(/<ul\b[^>]*data-explain-child-movers[^>]*>([\s\S]*?)<\/ul>/i);
						assert.ok(childMoversMatch, `${label}: missing child movers list (L1)`);
						const links = [...childMoversMatch[1].matchAll(/<a\b[^>]*href="(\/[^"]+)"[^>]*>/gi)];
						assert.equal(
							links.length,
							spec.expectChildMoverLinks,
							`${label}: expected ${spec.expectChildMoverLinks} child mover links (L1)`,
						);
					}
					if (spec.expectNewChild) {
						const shiftsMatch = html.match(/<ul\b[^>]*data-explain-child-shifts[^>]*>([\s\S]*?)<\/ul>/i);
						assert.ok(shiftsMatch, `${label}: missing child shifts list`);
						assert.match(shiftsMatch[1], /<a\b[^>]*href="\/[^"]+"[^>]*>/i, `${label}: new child must be a link (L1)`);
						assert.ok(shiftsMatch[1].includes(spec.expectNewChild), `${label}: missing new child name`);
						const newWord = locale === "de" ? "neu eingeplant" : "newly planned";
						assert.ok(shiftsMatch[1].includes(newWord), `${label}: new child must be labelled "${newWord}"`);
					}
					if (spec.expectEndedChild) {
						const shiftsMatch = html.match(/<ul\b[^>]*data-explain-child-shifts[^>]*>([\s\S]*?)<\/ul>/i);
						assert.ok(shiftsMatch, `${label}: missing child shifts list`);
						assert.match(shiftsMatch[1], /<a\b[^>]*href="\/[^"]+"[^>]*>/i, `${label}: ended child must be a link (L1)`);
						assert.ok(shiftsMatch[1].includes(spec.expectEndedChild), `${label}: missing ended child name`);
						const endedWord = locale === "de" ? "nicht mehr eingeplant" : "no longer planned";
						assert.ok(shiftsMatch[1].includes(endedWord), `${label}: ended child must be labelled "${endedWord}"`);
					}
				}

				// Part 4: Bridge rows all present and add up to the result.
				const bridgeMatch = html.match(/<table\b[^>]*data-explain-bridge[^>]*>([\s\S]*?)<\/table>/i);
				assert.ok(bridgeMatch, `${label}: missing bridge table`);
				assert.match(bridgeMatch[1], /<caption\b[^>]*>[\s\S]+?<\/caption>/, `${label}: bridge table needs caption`);
				const bridgeValues = new Map();
				for (const rowMatch of bridgeMatch[1].matchAll(/<tr\b[^>]*data-bridge-row="([^"]+)"[^>]*>([\s\S]*?)<\/tr>/gi)) {
					const tdMatch = rowMatch[2].match(/<td\b[^>]*>[\s\S]*?<span class="sr-only">([^<]+)<\/span>[\s\S]*?<\/td>/i);
					assert.ok(tdMatch, `${label}: missing exact amount cell on bridge row ${rowMatch[1]}`);
					bridgeValues.set(rowMatch[1], parseExactEuro(tdMatch[1]));
				}
				assert.equal(bridgeValues.size, 6, `${label}: bridge table must keep all 6 rows`);
				assert.equal(
					bridgeValues.get("ordinary_income") + bridgeValues.get("ordinary_expenses"),
					bridgeValues.get("ordinary_balance"),
					`${label}: ordinary_income + ordinary_expenses === ordinary_balance`,
				);
				assert.equal(
					bridgeValues.get("ordinary_balance") +
						bridgeValues.get("financial_result") +
						bridgeValues.get("internal_charges"),
					bridgeValues.get("result"),
					`${label}: bridge rows must add up to result`,
				);
				assert.equal(bridgeValues.get("result"), planFig.result, `${label}: bridge result must match node result`);
			}
		}

		// Built-page verification must exercise all three change directions (M1).
		assert.deepEqual(
			[...observedDirections].sort(),
			["down", "flat", "up"],
			"built-page tests must cover rising, falling, and flat change sentences",
		);

		// Method page includes the new explanation paragraph in both languages.
		const deMethod = await readFile(routeToFile(distDir, "/methode/"), "utf8");
		assert.ok(deMethod.includes("Was steckt dahinter? – automatisch berechnet"));
		const enMethod = await readFile(routeToFile(distDir, "/en/method/"), "utf8");
		assert.ok(enMethod.includes("What is behind this figure? – computed by arithmetic"));
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});

test("built pages omit the Explain section for nodes without kinds in both languages", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-no-kinds-"));
	const tmpApi = path.join(tmpBase, "api");
	const tmpOut = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiRoot, tmpApi, { recursive: true });
		for (const lens of ["task", "department"]) {
			const lensPath = path.join(tmpApi, `v1/budget/999990000000/plans/2026/lenses/${lens}.json`);
			const tree = JSON.parse(await readFile(lensPath, "utf8"));
			const groupNode = tree.nodes.find((n) => n.id === "group-1-2");
			if (groupNode) delete groupNode.kinds;
			const unitNode = tree.nodes.find((n) => n.id === "unit-produktbudget-11101");
			if (unitNode) unitNode.kinds = [];
			await writeFile(lensPath, JSON.stringify(tree, null, 2), "utf8");
		}

		const build = spawnSync(astroBin, ["build", "--outDir", tmpOut], {
			cwd: pkgRoot,
			env: { ...process.env, ASTRO_TELEMETRY_DISABLED: "1", HAUSHALT_API_DIR: tmpApi },
			encoding: "utf8",
		});
		assert.equal(build.status, 0, `Build without kinds failed:\n${build.stdout}\n${build.stderr}`);

		for (const route of [
			"/2026/aufgabe/group-1-2/",
			"/en/2026/task/group-1-2/",
			"/2026/einheit/produktbudget-11101/",
			"/en/2026/unit/produktbudget-11101/",
		]) {
			const html = await readFile(routeToFile(tmpOut, route), "utf8");
			assert.doesNotMatch(html, /data-explain\b/, `${route}: node without kinds must omit Explain section`);
			assertHeadingsInOrder(html, route);
		}
		// Nodes that still carry kinds keep the section (root level lives at /{year}/).
		for (const route of ["/2026/", "/en/2026/"]) {
			const html = await readFile(routeToFile(tmpOut, route), "utf8");
			assert.match(html, /data-explain\b/, `${route}: root with kinds must keep Explain section`);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("coverage status, sentences and list stay truthful when interest or internal charges shift the result (H1)", async () => {
	const makeTreeIndex = (node) =>
		indexLensTree({
			release: { label: "2026-01-15.1", released_at: "2026-01-15T10:00:00Z", licence: "CC-BY-4.0" },
			area: { ars: "999990000000", name: "Musterstadt" },
			plan_year: 2026,
			lens: "task",
			nodes: [
				node.kind === "root"
					? node
					: makeNode({ id: "root", parent: null, kind: "root", label: "Gesamthaushalt", code: null, unit: null }),
				...(node.kind === "root" ? [] : [{ ...node, parent: "root" }]),
			],
		});

	const joinSegments = (segments) => segments.map((s) => (s.kind === "text" ? s.value : s.short)).join("");

	// Case 1: works yard financed by internal charges (fees 50k, expenses 1M, internal +950k, result 0).
	const worksYard = makeNode({
		id: "unit-yard",
		figures: [{ fiscal_year: 2026, role: "plan", income: 50_000, expenses: 1_000_000, result: 0 }],
		kinds: [
			{ row: 4, label: "Öffentlich-rechtliche Leistungsentgelte", sign: 1, feeds: 10, amounts: [50_000] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [1_000_000] },
			{ row: 24, label: "Erträge aus internen Leistungsbeziehungen", sign: 1, feeds: 26, amounts: [950_000] },
		],
	});
	const yardExp = explainNode(worksYard);
	assert.ok(yardExp);
	assert.equal(yardExp.coverage.ordinaryStatus, "deficit");
	assert.equal(yardExp.coverage.resultStatus, "balanced");
	assert.equal(
		yardExp.coverage.entries.reduce((s, e) => s + e.amount, 0),
		1_000_000,
		"works yard coverage list must add up to expenses",
	);
	const yardDe = joinSegments(
		prepareExplainProps(worksYard, makeTreeIndex(worksYard), "de", 2026, "task").coverage.summarySegments,
	);
	const yardEn = joinSegments(
		prepareExplainProps(worksYard, makeTreeIndex(worksYard), "en", 2026, "task").coverage.summarySegments,
	);
	assert.equal(
		yardDe.includes("vollständig"),
		false,
		`works yard DE must not claim own income covers in full: ${yardDe}`,
	);
	assert.equal(yardEn.includes("in full"), false, `works yard EN must not claim own income covers in full: ${yardEn}`);

	// Case 2: internal charges push result above zero (income 100k, expenses 1M, internal +1M, result +100k).
	const internalSurplus = makeNode({
		id: "unit-int-surplus",
		figures: [{ fiscal_year: 2026, role: "plan", income: 100_000, expenses: 1_000_000, result: 100_000 }],
		kinds: [
			{ row: 4, label: "Öffentlich-rechtliche Leistungsentgelte", sign: 1, feeds: 10, amounts: [100_000] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [1_000_000] },
			{ row: 24, label: "Erträge aus internen Leistungsbeziehungen", sign: 1, feeds: 26, amounts: [1_000_000] },
		],
	});
	const intSurpExp = explainNode(internalSurplus);
	assert.ok(intSurpExp);
	assert.equal(intSurpExp.coverage.ordinaryStatus, "deficit");
	assert.equal(intSurpExp.coverage.resultStatus, "surplus");
	const intSurpDe = joinSegments(
		prepareExplainProps(internalSurplus, makeTreeIndex(internalSurplus), "de", 2026, "task").coverage.summarySegments,
	);
	assert.ok(intSurpDe.includes("10,0"), `internal surplus DE must show 10,0 % ordinary coverage: ${intSurpDe}`);

	// Case 3: area/budget with ordinary surplus turned into deficit by interest (explainNode computes
	// truthful coverage on root; prepareExplainProps renders coverage on non-root levels).
	const rootInterestDeficit = makeNode({
		id: "root",
		parent: null,
		kind: "root",
		label: "Gesamthaushalt",
		code: null,
		unit: null,
		figures: [{ fiscal_year: 2026, role: "plan", income: 20_500_000, expenses: 20_000_000, result: -200_000 }],
		kinds: [
			{ row: 1, label: "Steuern", sign: 1, feeds: 10, amounts: [20_500_000] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [20_000_000] },
			{ row: 21, label: "Zinsen", sign: -1, feeds: 22, amounts: [700_000] },
		],
	});
	const rootDefExp = explainNode(rootInterestDeficit);
	assert.ok(rootDefExp);
	assert.equal(rootDefExp.coverage.ordinaryStatus, "surplus");
	assert.equal(rootDefExp.coverage.resultStatus, "deficit");
	const areaInterestDeficit = { ...rootInterestDeficit, id: "area-int-def", parent: "root", kind: "area" };
	const rootDefDe = joinSegments(
		prepareExplainProps(areaInterestDeficit, makeTreeIndex(areaInterestDeficit), "de", 2026, "task").coverage
			.summarySegments,
	);
	const rootDefEn = joinSegments(
		prepareExplainProps(areaInterestDeficit, makeTreeIndex(areaInterestDeficit), "en", 2026, "task").coverage
			.summarySegments,
	);
	assert.equal(
		rootDefDe.includes("nicht aus"),
		false,
		`node with ordinary surplus must not say income falls short of expenses (DE): ${rootDefDe}`,
	);
	assert.equal(
		rootDefEn.includes("falls short"),
		false,
		`node with ordinary surplus must not say income falls short of expenses (EN): ${rootDefEn}`,
	);

	// Case 4a & 4b: deficit units with internal charges paid — list sums to expenses and never says 120 % coverage.
	const paidInternal = makeNode({
		id: "unit-paid-int",
		figures: [{ fiscal_year: 2026, role: "plan", income: 200_000, expenses: 1_000_000, result: -840_000 }],
		kinds: [
			{ row: 4, label: "Gebühren", sign: 1, feeds: 10, amounts: [200_000] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [1_000_000] },
			{ row: 25, label: "Interne Aufwendungen", sign: -1, feeds: 26, amounts: [40_000] },
		],
	});
	const paidIntExp = explainNode(paidInternal);
	assert.ok(paidIntExp);
	assert.equal(
		paidIntExp.coverage.entries.reduce((s, e) => s + e.amount, 0),
		1_000_000,
		"deficit unit with internal charges paid: coverage list must add up to expenses",
	);

	const flippedDeficit = makeNode({
		id: "unit-flipped",
		figures: [{ fiscal_year: 2026, role: "plan", income: 1_200_000, expenses: 1_000_000, result: -100_000 }],
		kinds: [
			{ row: 4, label: "Gebühren", sign: 1, feeds: 10, amounts: [1_200_000] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [1_000_000] },
			{ row: 25, label: "Interne Aufwendungen", sign: -1, feeds: 26, amounts: [300_000] },
		],
	});
	const flippedExp = explainNode(flippedDeficit);
	assert.ok(flippedExp);
	assert.equal(flippedExp.coverage.ordinaryStatus, "surplus");
	assert.equal(flippedExp.coverage.resultStatus, "deficit");
	assert.equal(flippedExp.coverage.coverageShare, null);
	assert.equal(
		flippedExp.coverage.entries.reduce((s, e) => s + e.amount, 0),
		1_000_000,
		"flipped deficit unit coverage list must add up to expenses",
	);
	const flippedDe = joinSegments(
		prepareExplainProps(flippedDeficit, makeTreeIndex(flippedDeficit), "de", 2026, "task").coverage.summarySegments,
	);
	assert.equal(flippedDe.includes("120"), false, `must not claim 120% coverage: ${flippedDe}`);
});

test("composition omits unprinted null kinds without counting them as 0 EUR (L2)", () => {
	const node = makeNode({
		figures: [{ fiscal_year: 2026, role: "plan", income: 100_000, expenses: 1_000_000, result: -900_000 }],
		kinds: [
			{ row: 4, label: "Gebühren", sign: 1, feeds: 10, amounts: [100_000] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [600_000] },
			{ row: 12, label: "Versorgungsaufwendungen", sign: -1, feeds: 18, amounts: [0] },
			{ row: 13, label: "Sach- und Dienstleistungen", sign: -1, feeds: 18, amounts: [400_000] },
			{ row: 14, label: "Bilanzielle Abschreibungen", sign: -1, feeds: 18, amounts: [null] },
		],
	});
	const exp = explainNode(node);
	assert.ok(exp);
	assert.equal(exp.composition.omittedZeroCount, 1, "only explicit 0 counts as omitted zero");
	assert.equal(exp.composition.omittedUnprintedCount, 1, "null kind counts separately as unprinted");
});

test("explain.ts decides percentage rounding: 100.0% shares and non-zero tiny change never prints 0,0 % (L3)", () => {
	const node = makeNode({
		figures: [
			{ fiscal_year: 2025, role: "previous_plan", income: 20_000_000, expenses: 20_000_000, result: 0 },
			{ fiscal_year: 2026, role: "plan", income: 20_001_500, expenses: 20_001_500, result: 0 },
		],
		kinds: [
			{ row: 1, label: "Steuern", sign: 1, feeds: 10, amounts: [20_000_000, 20_001_500] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [9_875_000, 9_875_000] },
			{ row: 12, label: "Versorgungsaufwendungen", sign: -1, feeds: 18, amounts: [120_000, 120_000] },
			{ row: 13, label: "Sach- und Dienstleistungen", sign: -1, feeds: 18, amounts: [5_450_000, 5_451_500] },
			{ row: 14, label: "Bilanzielle Abschreibungen", sign: -1, feeds: 18, amounts: [1_230_000, 1_230_000] },
			{ row: 15, label: "Transferaufwendungen", sign: -1, feeds: 18, amounts: [3_005_000, 3_005_000] },
			{ row: 16, label: "Sonstiges", sign: -1, feeds: 18, amounts: [320_000, 320_000] },
		],
	});
	const exp = explainNode(node);
	assert.ok(exp?.change.available);

	// Composition rounded shares add up to exactly 100.0% (1000 tenths of a percent).
	const roundedTenthsSum = exp.composition.items.reduce(
		(s, item) => s + Math.round((item.shareRounded ?? 0) * 1000),
		0,
	);
	assert.equal(roundedTenthsSum, 1000, "composition rounded shares must sum to exactly 100.0%");

	// Change of +1,500 EUR on 20,000,000 EUR (+0.0075%) is "up" and must not round to 0,0 % / 0.0%.
	assert.equal(exp.change.direction, "up");
	assert.deepEqual(exp.change.percentDisplay, { kind: "below_min", minFraction: 0.001 });

	const idx = indexLensTree({
		release: { label: "2026-01-15.1", released_at: "2026-01-15T10:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plan_year: 2026,
		lens: "task",
		nodes: [{ ...node, id: "root", parent: null, kind: "root" }],
	});
	for (const locale of ["de", "en"]) {
		const props = prepareExplainProps(idx.root, idx, locale, 2026, "task");
		const text = props.change.summarySegments.map((s) => (s.kind === "text" ? s.value : s.short)).join("");
		assert.doesNotMatch(text, /[+-]?0[.,]0\s*%/, `${locale}: non-zero up change must not render 0.0%: ${text}`);
	}
});

test("Explain.svelte renders no visible space between short amount and sr-only exact amount (L6)", async () => {
	const Explain = await loadExplainComponent();
	const root = makeNode({ id: "root", parent: null, kind: "root", label: "Gesamthaushalt", code: null, unit: null });
	const idx = indexLensTree({
		release: { label: "2026-01-15.1", released_at: "2026-01-15T10:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plan_year: 2026,
		lens: "task",
		nodes: [root],
	});
	const props = prepareExplainProps(root, idx, "de", 2026, "task");
	const { body } = render(Explain, { props });
	assert.doesNotMatch(
		body,
		/<span\b[^>]*aria-hidden="true"[^>]*>[^<]+<\/span>\s+<span\b[^>]*class="sr-only"/,
		"Explain.svelte must not put whitespace between aria-hidden short amount and sr-only exact amount",
	);
});

test("roundPercentDisplay rounds symmetrically half away from zero for rises and falls (L1)", () => {
	const pos = roundPercentDisplay(125, 10_000);
	const neg = roundPercentDisplay(-125, 10_000);
	assert.deepEqual(pos, { kind: "exact", fraction: 0.013 });
	assert.deepEqual(neg, { kind: "exact", fraction: -0.013 });
});

test("children with income in one year and expenses in the other are continuing movers, not new or ended (L3)", () => {
	const parent = makeNode({ id: "parent-l3", kind: "group", unit: null });
	const makeChild = (id, label, prevInc, prevExp, planInc, planExp) => ({
		id,
		parent: "parent-l3",
		kind: "unit",
		label,
		code: null,
		unit: { slug: id, level: "Produktbudget", key: null, code: null, name: label },
		figures: [
			{
				fiscal_year: 2025,
				role: "previous_plan",
				income: prevInc,
				expenses: prevExp,
				result: (prevInc ?? 0) - (prevExp ?? 0),
			},
			{
				fiscal_year: 2026,
				role: "plan",
				income: planInc,
				expenses: planExp,
				result: (planInc ?? 0) - (planExp ?? 0),
			},
		],
	});

	const children = [
		// Had income (50k) and 0 expenses in 2025, 100k expenses in 2026 -> NOT new!
		makeChild("c-had-income", "Einheit mit Vorjahresertrag", 50_000, 0, 50_000, 100_000),
		// Keeps income (50k) in 2026 while expenses drop from 100k to 0 -> NOT ended!
		makeChild("c-keeps-income", "Einheit behält Ertrag", 50_000, 100_000, 50_000, 0),
		// Truly new (nothing in 2025, expenses in 2026).
		makeChild("c-truly-new", "Einheit echt neu", null, null, 0, 80_000),
		// Truly ended (expenses in 2025, 0 income and 0 expenses in 2026).
		makeChild("c-truly-ended", "Einheit echt weg", 20_000, 70_000, 0, 0),
	];

	const exp = explainNode(parent, children);
	assert.ok(exp?.change.available);
	assert.deepEqual(
		exp.change.newChildren.map((c) => c.id),
		["c-truly-new"],
		"child with previous income must not be classified as new",
	);
	assert.deepEqual(
		exp.change.endedChildren.map((c) => c.id),
		["c-truly-ended"],
		"child keeping income must not be classified as ended",
	);
	assert.deepEqual(
		exp.change.childMovers.map((c) => [c.id, c.delta]),
		[
			["c-had-income", 100_000],
			["c-keeps-income", -100_000],
		],
	);
});

test("zero-omitted note drops 'weitere'/'other' when no expense kinds were listed above it (L4)", () => {
	const root = makeNode({ id: "root", parent: null, kind: "root", code: null, unit: null });
	const node = makeNode({
		id: "area-zero",
		parent: "root",
		kind: "area",
		figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 0, result: 0 }],
		kinds: [
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [0] },
			{ row: 13, label: "Sach- und Dienstleistungen", sign: -1, feeds: 18, amounts: [0] },
		],
	});
	const idx = indexLensTree({
		release: { label: "2026-01-15.1", released_at: "2026-01-15T10:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plan_year: 2026,
		lens: "task",
		nodes: [root, node],
	});
	const deNote = prepareExplainProps(node, idx, "de", 2026, "task")?.composition.zeroOmittedNote ?? "";
	const enNote = prepareExplainProps(node, idx, "en", 2026, "task")?.composition.zeroOmittedNote ?? "";
	assert.equal(deNote.includes("weitere"), false, `DE note without preceding list must not say "weitere": ${deNote}`);
	assert.equal(enNote.includes("other"), false, `EN note without preceding list must not say "other": ${enNote}`);
});

test("composition sets share and shareRounded to null when totalExpenses <= 0 (L5)", () => {
	const negTotalNode = makeNode({
		figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: -50_000, result: 50_000 }],
		kinds: [{ row: 16, label: "Sonstige ordentliche Aufwendungen", sign: -1, feeds: 18, amounts: [-50_000] }],
	});
	const exp = explainNode(negTotalNode);
	assert.ok(exp);
	assert.equal(exp.composition.totalExpenses, -50_000);
	assert.equal(exp.composition.items.length, 1);
	assert.equal(exp.composition.items[0].share, null);
	assert.equal(exp.composition.items[0].shareRounded, null);
});

test("prepareExplainProps renders direction words and signed percentages for rise, fall and flat (M1)", () => {
	const joinSegments = (segments) => segments.map((s) => (s.kind === "text" ? s.value : s.short)).join("");
	const makeCaseNode = (prevExp, planExp) =>
		makeNode({
			id: "root",
			parent: null,
			kind: "root",
			figures: [
				{ fiscal_year: 2025, role: "previous_plan", income: 1_000_000, expenses: prevExp, result: 1_000_000 - prevExp },
				{ fiscal_year: 2026, role: "plan", income: 1_000_000, expenses: planExp, result: 1_000_000 - planExp },
			],
			kinds: [
				{ row: 1, label: "Steuern", sign: 1, feeds: 10, amounts: [1_000_000, 1_000_000] },
				{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [prevExp, planExp] },
			],
		});

	const buildIdx = (node) =>
		indexLensTree({
			release: { label: "2026-01-15.1", released_at: "2026-01-15T10:00:00Z", licence: "CC-BY-4.0" },
			area: { ars: "999990000000", name: "Musterstadt" },
			plan_year: 2026,
			lens: "task",
			nodes: [node],
		});

	const cases = [
		{
			name: "rise",
			node: makeCaseNode(1_000_000, 1_125_000),
			deMust: ["steigen die geplanten Ausgaben", "+12,5"],
			deMustNot: ["sinken die geplanten Ausgaben"],
			enMust: ["rise by", "+12.5%"],
			enMustNot: ["fall by"],
		},
		{
			name: "fall",
			node: makeCaseNode(1_000_000, 875_000),
			deMust: ["sinken die geplanten Ausgaben", "\u221212,5"],
			deMustNot: ["steigen die geplanten Ausgaben"],
			enMust: ["fall by", "\u221212.5%"],
			enMustNot: ["rise by"],
		},
		{
			name: "flat",
			node: makeCaseNode(1_000_000, 999_500),
			deMust: ["bleiben die geplanten Ausgaben", "\u2212500"],
			deMustNot: ["steigen die geplanten Ausgaben", "sinken die geplanten Ausgaben"],
			enMust: ["stay nearly unchanged", "\u2212€500"],
			enMustNot: ["rise by", "fall by"],
		},
	];

	for (const c of cases) {
		const idx = buildIdx(c.node);
		const deText = joinSegments(prepareExplainProps(c.node, idx, "de", 2026, "task").change.summarySegments);
		const enText = joinSegments(prepareExplainProps(c.node, idx, "en", 2026, "task").change.summarySegments);
		for (const needle of c.deMust) {
			assert.ok(deText.includes(needle), `${c.name} DE must include "${needle}": ${deText}`);
		}
		for (const bad of c.deMustNot) {
			assert.equal(deText.includes(bad), false, `${c.name} DE must not include "${bad}": ${deText}`);
		}
		for (const needle of c.enMust) {
			assert.ok(enText.includes(needle), `${c.name} EN must include "${needle}": ${enText}`);
		}
		for (const bad of c.enMustNot) {
			assert.equal(enText.includes(bad), false, `${c.name} EN must not include "${bad}": ${enText}`);
		}
	}
});

test("explainNode and prepareExplainProps on an actual column omit change when no earlier column exists and use past tense", async () => {
	const node = makeNode({
		id: "root",
		parent: null,
		kind: "root",
		figures: [
			{ fiscal_year: 2024, role: "actual", income: 900_000, expenses: 1_000_000, result: -100_000 },
			{ fiscal_year: 2025, role: "previous_plan", income: 950_000, expenses: 1_050_000, result: -100_000 },
			{ fiscal_year: 2026, role: "plan", income: 1_000_000, expenses: 1_100_000, result: -100_000 },
		],
		kinds: [
			{ row: 1, label: "Steuern", sign: 1, feeds: 10, amounts: [900_000, 950_000, 1_000_000] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [1_000_000, 1_050_000, 1_100_000] },
		],
	});
	const idx = indexLensTree({
		release: { label: "2026-01-15.1", released_at: "2026-01-15T10:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plan_year: 2026,
		lens: "task",
		nodes: [node],
	});
	const actualCol = { fiscalYear: 2024, role: "actual" };

	const data = explainNode(node, idx, actualCol);
	assert.ok(data);
	assert.equal(data.planYear, 2024);
	assert.equal(data.composition.totalExpenses, 1_000_000);
	assert.equal(data.coverage.income, 900_000);
	assert.equal(data.change.available, false);
	assert.equal(data.change.previousYear, null);

	const deProps = prepareExplainProps(node, idx, "de", 2024, "task", "explain-heading", actualCol, "default", true);
	assert.ok(deProps);
	assert.equal(deProps.change, null, "DE actual col 0 must omit change block");
	const enProps = prepareExplainProps(node, idx, "en", 2024, "task", "explain-heading", actualCol, "default", true);
	assert.ok(enProps);
	assert.equal(enProps.change, null, "EN actual col 0 must omit change block");

	const Explain = await loadExplainComponent();
	const deHtml = render(Explain, { props: deProps }).body;
	const enHtml = render(Explain, { props: enProps }).body;
	assert.doesNotMatch(deHtml, /data-explain-change/, "DE rendered Explain must omit change block when null");
	assert.doesNotMatch(enHtml, /data-explain-change/, "EN rendered Explain must omit change block when null");
	assert.match(deHtml, /entstand|gekostet hat|fielen/, "DE actual Explain uses past tense");
	assert.doesNotMatch(deHtml, /\bgeplant|\bplant\b/i, "DE actual Explain never says geplant/plant");
	assert.match(enHtml, /was built|brought in|figure was/, "EN actual Explain uses past tense");
	assert.doesNotMatch(enHtml, /\bplanned\b/i, "EN actual Explain never says planned");
});

test("Requirement 8, Explain L1-L6 & Actual L1: single bracketed terms, mode words in all h3, no cross-basis change, distinct missing-target copy, verbal nonOrdinary sign, unit wording, and non-zero German method copy", async () => {
	const Explain = await loadExplainComponent();
	// Explain L3: German method text says non-zero expense kinds ("ungleich 0 €").
	assert.ok(
		de.pages.method.sections.some((s) => s.body.includes("ungleich 0 €")),
		"Explain L3: German method text must say non-zero expense kinds",
	);
	// F14 & F18 copy checks.
	assert.equal(en.nodeKinds.unassigned, "Not assigned");
	assert.equal(en.roles.plan, "Estimate (planned)");
	assert.equal(en.overview.planCardBalanced, "balanced plan");
	assert.equal(en.lensView.lensControlLabel, "Group by");
	assert.equal(de.lensView.lensControlLabel, "Gliederung wählen");
	assert.equal(en.unitView.chartSectionHeading, "Income and expenses over time");
	assert.equal(de.unitView.chartSectionHeading, "Einnahmen und Ausgaben nach Jahren");
	assert.equal(en.unitView.tableLabelHeader, "Description");
	assert.equal(de.source.linkLabel.includes("beim Herausgeber"), false, "F18: no generic masculine beim Herausgeber");

	// Node with actual 2024, previous_plan 2025, plan 2026 + interest & internal charges.
	const unitNode = makeNode({
		id: "unit-l6",
		kind: "unit",
		figures: [
			{ fiscal_year: 2024, role: "actual", income: 0, expenses: 900_000, result: -950_000 },
			{ fiscal_year: 2025, role: "previous_plan", income: 0, expenses: 950_000, result: -1_000_000 },
			{ fiscal_year: 2026, role: "plan", income: 0, expenses: 1_000_000, result: -1_050_000 },
		],
		kinds: [
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [900_000, 950_000, 1_000_000] },
			{ row: 21, label: "Zinsen", sign: -1, feeds: 22, amounts: [50_000, 50_000, 50_000] },
		],
	});
	const idx = indexLensTree({
		release: { label: "2026-01-15.1", released_at: "2026-01-15T10:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plan_year: 2026,
		lens: "task",
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: unitNode.figures,
			},
			{ ...unitNode, parent: "root" },
		],
	});

	// Actual L1: previous_plan (2025) sits right after actual (2024) -> MUST NOT compare planned against actual!
	const prevPlanCol = { fiscalYear: 2025, role: "previous_plan" };
	const crossBasisExp = explainNode(unitNode, [], prevPlanCol);
	assert.equal(crossBasisExp?.change.available, false);
	assert.equal(crossBasisExp?.change.reason, "different_basis", "Actual L1: never compare plan against actual");
	const crossBasisProps = prepareExplainProps(unitNode, idx, "de", 2025, "task", "exp", prevPlanCol, "plan", false);
	assert.equal(crossBasisProps?.change, null, "Actual L1: change section omitted across bases");

	// Plan 2026 vs previous_plan 2025: same basis!
	const planCol = { fiscalYear: 2026, role: "plan" };
	for (const [locale, modeWord, unitPhrase, planPrevPhrase, bracketTerms] of [
		[
			"de",
			"geplant",
			"Diese Einheit",
			"Gegenüber dem Plan 2025",
			["(Ergebnisplan)", "(ordentliche Aufwendungen)", "(Finanzergebnis)"],
		],
		[
			"en",
			"planned",
			"This unit",
			"Compared with the 2025 plan",
			["(result plan)", "(ordinary expenses)", "(financial result)"],
		],
	]) {
		const props = prepareExplainProps(unitNode, idx, locale, 2026, "task", "exp", planCol, "default", false);
		assert.ok(props);
		const html = render(Explain, { props }).body;
		const plainText = html
			.replace(/<!--[\s\S]*?-->/g, "")
			.replace(/<[^>]+>/g, " ")
			.replace(/\s+/g, " ");

		// L1: each bracketed technical term appears at most once in the whole Explain section.
		for (const term of bracketTerms) {
			const count = plainText.split(term).length - 1;
			assert.ok(count <= 1, `${locale} L1: bracketed term ${term} appeared ${count} times (max 1)`);
		}

		// L2: every <h3> carries the mode word ("geplant"/"planned").
		const h3s = [...html.matchAll(/<h3\b[^>]*>([\s\S]*?)<\/h3>/gi)].map((m) =>
			m[1]
				.replace(/<!--[\s\S]*?-->/g, "")
				.replace(/<[^>]+>/g, "")
				.trim(),
		);
		assert.equal(h3s.length, 4, `${locale} L2: expected 4 h3 subheadings`);
		for (const h3 of h3s) {
			assert.ok(h3.toLowerCase().includes(modeWord), `${locale} L2: h3 "${h3}" must include "${modeWord}"`);
		}

		// Actual L1: names the previous figure as a plan.
		assert.ok(
			plainText.includes(planPrevPhrase),
			`${locale} Actual L1: must say "${planPrevPhrase}" (got "${plainText}")`,
		);

		// L5: nonOrdinary sign expressed in words ("minus ..."), not bare "(−50 Tsd. €)".
		assert.match(plainText, /\(minus\s+/i, `${locale} L5: negative nonOrdinary must say "minus ..." in words`);

		// L6: unit page uses unit wording ("Diese Einheit"/"This unit"), not "Dieser Bereich"/"This area".
		assert.ok(plainText.includes(unitPhrase), `${locale} L6: unit Explain must say "${unitPhrase}"`);
		assert.equal(
			plainText.includes(locale === "de" ? "Dieser Bereich" : "This area"),
			false,
			`${locale} L6: unit Explain must not say area`,
		);
	}

	// L4: distinguish missing target expenses from missing previous-year expenses.
	const missingTargetNode = makeNode({
		figures: [
			{ fiscal_year: 2025, role: "previous_plan", income: 100_000, expenses: 200_000, result: -100_000 },
			{ fiscal_year: 2026, role: "plan", income: 100_000, expenses: null, result: null },
		],
		kinds: [{ row: 4, label: "Gebühren", sign: 1, feeds: 10, amounts: [100_000, 100_000] }],
	});
	const mtExp = explainNode(missingTargetNode);
	assert.equal(mtExp?.change.available, false);
	assert.equal(mtExp?.change.reason, "missing_target", "L4: missing target must report reason=missing_target");
	const mtPropsDe = prepareExplainProps(missingTargetNode, idx, "de", 2026, "task");
	assert.ok(mtPropsDe?.change?.unavailableNote?.includes("2026"), "L4 DE: missing target note names 2026");
	assert.equal(mtPropsDe?.change?.unavailableNote?.includes("Vorjahr"), false, "L4 DE: must not blame previous year");
});

test("Review 1 M1: exact zero change in Explain reads 'unverändert'/'unchanged' without 0 € or 0,0 %", async () => {
	const Explain = await loadExplainComponent();
	const zeroNode = makeNode({
		id: "unit-zero-diff",
		label: "Gleichbleibende Einheit",
		figures: [
			{ fiscal_year: 2023, role: "actual", income: 200_000, expenses: 1_500_000, result: -1_300_000 },
			{ fiscal_year: 2024, role: "actual", income: 200_000, expenses: 1_500_000, result: -1_300_000 },
			{ fiscal_year: 2025, role: "previous_plan", income: 200_000, expenses: 1_500_000, result: -1_300_000 },
			{ fiscal_year: 2026, role: "plan", income: 200_000, expenses: 1_500_000, result: -1_300_000 },
		],
		kinds: [
			{ row: 4, label: "Gebühren", sign: 1, feeds: 10, amounts: [200_000, 200_000, 200_000, 200_000] },
			{
				row: 11,
				label: "Personalaufwendungen",
				sign: -1,
				feeds: 18,
				amounts: [1_500_000, 1_500_000, 1_500_000, 1_500_000],
			},
		],
	});
	const idx = indexLensTree({
		release: { label: "2026-01-15.1", released_at: "2026-01-15T10:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plan_year: 2026,
		lens: "task",
		nodes: [
			makeNode({ id: "root", parent: null, kind: "root", label: "Gesamthaushalt", code: null, unit: null }),
			{ ...zeroNode, parent: "root" },
		],
	});

	for (const [locale, expectedWord, forbiddenNearly] of [
		["de", "unverändert", "nahezu gleich"],
		["en", "unchanged", "nearly unchanged"],
	]) {
		for (const [year, col, isActual] of [
			[2026, { fiscalYear: 2026, role: "plan" }, false],
			[2024, { fiscalYear: 2024, role: "actual" }, true],
		]) {
			const props = prepareExplainProps(zeroNode, idx, locale, year, "task", "exp", col, "default", isActual);
			assert.ok(props?.change?.available, `${locale} ${year}: change must be available for exact zero diff`);
			const html = render(Explain, { props }).body;
			const summaryMatch = html.match(/<p\b[^>]*data-explain-change-summary[^>]*>([\s\S]*?)<\/p>/i);
			assert.ok(summaryMatch, `${locale} ${year}: missing data-explain-change-summary`);
			const plain = summaryMatch[1]
				.replace(/<!--[\s\S]*?-->/g, "")
				.replace(/<[^>]+>/g, " ")
				.replace(/\s+/g, " ")
				.trim();
			assert.ok(
				plain.includes(expectedWord),
				`${locale} ${year} M1: zero diff must say "${expectedWord}" (got "${plain}")`,
			);
			assert.equal(
				plain.includes(forbiddenNearly),
				false,
				`${locale} ${year} M1: zero diff must not say "${forbiddenNearly}" (got "${plain}")`,
			);
			assert.doesNotMatch(
				plain,
				/(?:0\s*€|€\s*0|0,0\s*%|0\.0\s*%)/,
				`${locale} ${year} M1: zero diff must not print 0 € or 0% (got "${plain}")`,
			);
		}
	}
});
