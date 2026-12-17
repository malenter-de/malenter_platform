// Unit tests for src/lib/explain.ts covering every arithmetic rule on small
// hand-made nodes: absence without kinds, composition with zero omission and
// negative amounts, coverage (root, deficit, surplus, balanced, empty), change
// thresholds, four-fifths / max-four kind contributions, child movers / new /
// ended children, and the six-row result bridge.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { compile } from "svelte/compiler";
import { render } from "svelte/server";
import { indexLensTree } from "../src/lib/budget.ts";
import { classifyChangeDirection, explainNode } from "../src/lib/explain.ts";
import { prepareExplainProps } from "../src/lib/explain-props.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

async function loadExplainComponent() {
	const filePath = path.join(pkgRoot, "src/components/Explain.svelte");
	const source = await readFile(filePath, "utf8");
	const compiled = compile(source, { filename: filePath, generate: "server", css: "injected" });
	let code = compiled.js.code;
	const resolved = import.meta.resolve("svelte/internal/server");
	code = code
		.replaceAll("'svelte/internal/server'", JSON.stringify(resolved))
		.replaceAll('"svelte/internal/server"', JSON.stringify(resolved));
	const url = `data:text/javascript;base64,${Buffer.from(code, "utf8").toString("base64")}`;
	return (await import(url)).default;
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
	assert.equal(exp.composition.omittedZeroCount, 2);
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
	const tree = {
		release: { label: "2026-01-15.1", released_at: "2026-01-15T10:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plan_year: 2026,
		lens: "task",
		nodes: [root],
	};
	const index = indexLensTree(tree);

	for (const locale of ["de", "en"]) {
		const props = prepareExplainProps(root, index, locale, 2026, "task");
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
