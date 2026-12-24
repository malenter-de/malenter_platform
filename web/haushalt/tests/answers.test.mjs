// Comprehensive unit, built-site, and live Chromium CDP tests for hh-web-answers
// covering all 7 requirements:
// 1. Planned deficit of financial-planning years (/verlauf/aufgabe/ + / plan card)
// 2. What is invested in (/{year}/investitionen/ unit breakdown summing to exact euro)
// 3. Start-page (/) comparison wording and visible remainder arithmetic
// 4. Held-back complete totals (confirmed totals unflagged + uniform count wording + correction count match)
// 5. Interest (Zinsen netto + gross sub-rows, whole-budget interest on income) & district levy link
// 6. Glossary entries ("Fehlbetrag und Überschuss", "Ordentlicher Haushalt ...") in DE & EN with Term popovers
// 7. Rounding consistency and explicit "Rundungsdifferenz" / "Rounding difference" notes

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { prepareAccountsKindsModel } from "../src/lib/accounts-kinds.ts";
import { indexLensTree } from "../src/lib/budget.ts";
import { buildPlanningDeficitSummary, formatResultSequence } from "../src/lib/compare.ts";
import { computeBridge, computeComposition } from "../src/lib/explain.ts";
import { prepareExplainProps } from "../src/lib/explain-props.ts";
import { heldBackBreakdownFromSummary } from "../src/lib/held-back.ts";
import { prepareDistrictStateLeviesView } from "../src/lib/income.ts";
import { prepareInvestmentUnits } from "../src/lib/investments.ts";
import {
	buildTermNotes,
	formatHeldBackCount,
	formatHeldBackDetail,
	formatSourceHeldBackNote,
} from "../src/lib/view-helpers.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";
import { enrichAccountsPayload, enrichApiDir, enrichKind, enrichNode } from "./helpers/row-meta.mjs";
import { buildSyntheticComparisons, buildSyntheticInvestments } from "./helpers/series.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const taxesApiRoot = path.join(pkgRoot, "tests/fixture-taxes/api");
const popApiRoot = path.join(pkgRoot, "tests/fixture/population/api");

function runAstroBuild(apiDir, outDir) {
	buildSiteToOutDir(apiDir, outDir, { BEVOELKERUNG_API_DIR: popApiRoot });
}

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

function stripTags(html) {
	return html
		.replace(/<!--[\s\S]*?-->/g, "")
		.replace(/<[^>]+>/g, " ")
		.replace(/\s+/g, " ")
		.trim();
}

function parseExactEuro(text) {
	const cleaned = text.replace(/\u2212/g, "-").replace(/[^0-9-]/g, "");
	return Number.parseInt(cleaned, 10);
}

async function collectHtmlFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectHtmlFiles(full, baseDir)));
		} else if (entry.isFile() && entry.name.endsWith(".html")) {
			files.push(path.relative(baseDir, full).split(path.sep).join("/"));
		}
	}
	return files.sort();
}

// ---------------------------------------------------------------------------
// 1. Unit tests: dynamic deficit summary, held-back breakdown & confirmation,
//    and rounding drift detection
// ---------------------------------------------------------------------------

test("Req 1 (unit): buildPlanningDeficitSummary derives trajectory sentences dynamically from data", () => {
	const growingDe = buildPlanningDeficitSummary(
		[
			{ year: 2026, result: -2_710_000 },
			{ year: 2027, result: -4_620_000 },
			{ year: 2028, result: -5_390_000 },
			{ year: 2029, result: -6_110_000 },
		],
		"de",
	);
	assert.ok(growingDe);
	assert.match(growingDe, /wächst von 2026 bis 2029/);
	assert.ok(growingDe.includes("−2,7 → −4,6 → −5,4 → −6,1 Mio. €"), `got: ${growingDe}`);
	assert.ok(growingDe.includes("Finanzplanung – noch nicht beschlossen"));

	const shrinkingEn = buildPlanningDeficitSummary(
		[
			{ year: 2026, result: -3_200_000 },
			{ year: 2027, result: -1_500_000 },
		],
		"en",
	);
	assert.ok(shrinkingEn);
	assert.match(shrinkingEn, /shrinks from 2026 to 2027/);
	assert.ok(shrinkingEn.includes("−€3.2 → −€1.5 million"), `got: ${shrinkingEn}`);
	assert.ok(shrinkingEn.includes("financial planning – not yet adopted"));

	const surplusDe = buildPlanningDeficitSummary(
		[
			{ year: 2026, result: 1_200_000 },
			{ year: 2027, result: 2_400_000 },
		],
		"de",
	);
	assert.ok(surplusDe);
	assert.match(surplusDe, /Überschuss wächst/);

	const turningNegDe = buildPlanningDeficitSummary(
		[
			{ year: 2026, result: 500_000 },
			{ year: 2027, result: -800_000 },
		],
		"de",
	);
	assert.ok(turningNegDe);
	assert.match(turningNegDe, /kippt.*ins Minus/);
	assert.equal(formatResultSequence([500_000, -800_000], "de"), "+500\u00A0Tsd.\u00A0€ → −800\u00A0Tsd.\u00A0€");
});

test("Req 4 (unit): held-back breakdown wording and confirmed-complete column check", () => {
	const docWith4 = {
		plan_year: 2025,
		kind: "budget_plan",
		title: "Haushaltsplan 2025",
		official_url: "https://example.invalid/2025.pdf",
		sha256: "a".repeat(64),
		pages: 100,
		tables: 80,
		held_back: 4,
		held_back_tables: [
			{ statement: "result", unit: { slug: "u1", level: "Produkt", key: "1", name: "Unit 1" } },
			{ statement: "financial", unit: { slug: "u1", level: "Produkt", key: "1", name: "Unit 1" } },
			{ statement: "result", unit: { slug: "u2", level: "Produkt", key: "2", name: "Unit 2" } },
			{ statement: "financial", unit: { slug: "u2", level: "Produkt", key: "2", name: "Unit 2" } },
		],
		fetched_at: "2026-01-01T00:00:00Z",
	};
	const hbSummary4 = {
		total_count: 4,
		result_count: 2,
		financial_count: 2,
		tables: docWith4.held_back_tables,
	};
	assert.deepEqual(heldBackBreakdownFromSummary(hbSummary4, 4), {
		total: 4,
		result: 2,
		financial: 2,
		hasBreakdown: true,
	});
	assert.equal(formatHeldBackCount(hbSummary4, 4, "de"), "4 Tabellen: 2 Teilergebnispläne, 2 Teilfinanzpläne");
	assert.equal(formatHeldBackCount(hbSummary4, 4, "en"), "4 tables: 2 partial result plans, 2 partial financial plans");

	const cleanDoc2026 = {
		...docWith4,
		plan_year: 2026,
		sha256: "b".repeat(64),
		held_back: 0,
		held_back_tables: [],
	};
	const budget = {
		release: { label: "2026-12-19", released_at: "2026-12-19T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plans: [
			{
				plan_year: 2026,
				document: cleanDoc2026,
				columns: [
					{ fiscal_year: 2025, role: "previous_plan" },
					{ fiscal_year: 2026, role: "plan" },
				],
				totals: [
					{ fiscal_year: 2025, role: "previous_plan", income: 29_664_150, expenses: 31_354_100, result: -2_137_350 },
					{ fiscal_year: 2026, role: "plan", income: 29_800_000, expenses: 31_700_000, result: -2_700_000 },
				],
				lenses: ["task"],
			},
			{
				plan_year: 2025,
				document: docWith4,
				columns: [{ fiscal_year: 2025, role: "plan" }],
				totals: [{ fiscal_year: 2025, role: "plan", income: 29_664_150, expenses: 31_354_100, result: -2_137_350 }],
				lenses: ["task"],
			},
		],
		years: [
			{
				fiscal_year: 2025,
				status: "plan",
				best: {
					plan_year: 2025,
					role: "plan",
					totals: { fiscal_year: 2025, role: "plan", income: 29_664_150, expenses: 31_354_100, result: -2_137_350 },
				},
				planned: {
					plan_year: 2025,
					role: "plan",
					totals: { fiscal_year: 2025, role: "plan", income: 29_664_150, expenses: 31_354_100, result: -2_137_350 },
				},
				accounts: null,
			},
		],
	};
	const rootTaskTree2025 = {
		lens: "task",
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Musterstadt",
				code: null,
				unit: null,
				figures: [{ fiscal_year: 2025, role: "plan", income: 29_664_150, expenses: 31_354_100, result: -2_137_350 }],
			},
		],
	};
	const plansMap = { 2025: budget.plans[1], 2026: budget.plans[0] };

	// Plan 2025's 2025 plan total is confirmed exact by clean Plan 2026's 2025 previous_plan -> 0 held-back mark.
	const compConfirmed = buildSyntheticComparisons({
		fiscalYear: 2025,
		budget,
		plansByYear: plansMap,
		taskTreesByPlanYear: { 2025: rootTaskTree2025 },
	});
	assert.equal(
		compConfirmed.default.lenses.task.nodes.find((n) => n.id === "root")?.current_held_back_count,
		0,
		"confirmed overall total must not be marked incomplete",
	);
	// Without confirmation (different total), it remains marked incomplete (2 result tables).
	budget.plans[0].totals[0].expenses = 31_000_000;
	const compUnconfirmed = buildSyntheticComparisons({
		fiscalYear: 2025,
		budget,
		plansByYear: plansMap,
		taskTreesByPlanYear: { 2025: rootTaskTree2025 },
	});
	assert.equal(
		compUnconfirmed.default.lenses.task.nodes.find((n) => n.id === "root")?.current_held_back_count,
		2,
		"unconfirmed overall total must stay marked incomplete",
	);
});

test("Req 7 (unit): computeBridge and computeComposition surface roundingDiff and align ordinary totals", () => {
	const kinds = [
		{ row: 1, label: "Steuern", sign: 1, feeds: 10, amounts: [31_825_449] },
		{ row: 11, label: "Personal", sign: -1, feeds: 18, amounts: [29_000_000] },
		{ row: 20, label: "Zinserträge", sign: 1, feeds: 22, amounts: [100_000] },
		{ row: 21, label: "Zinsaufwendungen", sign: -1, feeds: 22, amounts: [500_000] },
	].map((k) => enrichKind(k));
	const planFig = { fiscal_year: 2025, role: "actual", income: 31_825_448, expenses: 29_000_000, result: 2_425_449 };
	const bridge = computeBridge(kinds, 0, planFig);
	assert.equal(bridge.ordinaryIncome, 31_825_448, "bridge ordinary income matches printed TotalsStrip figure");
	assert.equal(bridge.roundingDiff, 1, "1 EUR rounding diff between computedResult and result is surfaced");

	const comp = computeComposition(kinds, 0, 2025, 29_000_002);
	assert.equal(comp.totalExpenses, 29_000_000);
	assert.equal(comp.nodeExpenses, 29_000_002);
	assert.equal(comp.roundingDiff, 2);
});

const reviewSmallDriftNode = enrichNode({
	id: "area-1",
	parent: "root",
	kind: "area",
	label: "Bereich 1",
	code: "1",
	unit: null,
	figures: [{ fiscal_year: 2026, role: "plan", income: 100_000, expenses: 7_000_002, result: -6_900_002 }],
	kinds: [
		{ row: 1, label: "Steuern", sign: 1, feeds: 10, amounts: [100_000] },
		{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [5_000_000] },
		{ row: 13, label: "Sachleistungen", sign: -1, feeds: 18, amounts: [2_000_000] },
	],
});

test("Review 1 F1 (unit): German composition rounding note fills all placeholders cleanly", () => {
	const smallDe = prepareExplainProps(reviewSmallDriftNode, null, "de", 2026, "task", "exp", {
		fiscalYear: 2026,
		role: "plan",
	});
	assert.ok(smallDe?.composition?.roundingDiffNote, "genuine 2 EUR rounding diff across 2 rows must show note");
	assert.doesNotMatch(
		smallDe.composition.roundingDiffNote,
		/\{\w+\}/,
		`F1: German rounding note must not contain raw placeholder (got "${smallDe.composition.roundingDiffNote}")`,
	);
	assert.match(smallDe.composition.roundingDiffNote, /7\.000\.000\s*€/);
	assert.match(smallDe.composition.roundingDiffNote, /7\.000\.002\s*€/);
});

test("Review 1 F2 (unit): Rundungsdifferenz notes respect rounding bounds and never fire on missing kinds or structural gaps", () => {
	// Unprinted (null) expense kind with 300,000 EUR gap MUST NOT be called a rounding difference.
	const missingKindNode = enrichNode({
		...reviewSmallDriftNode,
		figures: [{ fiscal_year: 2026, role: "plan", income: 100_000, expenses: 1_000_000, result: -900_000 }],
		kinds: [
			{ row: 1, label: "Steuern", sign: 1, feeds: 10, amounts: [100_000] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [700_000] },
			{ row: 13, label: "Sachleistungen", sign: -1, feeds: 18, amounts: [null] },
		],
	});
	const missingProps = prepareExplainProps(missingKindNode, null, "de", 2026, "task", "exp", {
		fiscalYear: 2026,
		role: "plan",
	});
	assert.equal(
		missingProps?.composition?.roundingDiffNote ?? null,
		null,
		"F2: missing/unprinted expense kind (300,000 EUR gap) must NOT emit a Rundungsdifferenz note",
	);

	// Large gap (300,000 EUR) across printed kinds without nulls MUST NOT be called a rounding difference.
	const largeGapNode = enrichNode({
		...reviewSmallDriftNode,
		figures: [{ fiscal_year: 2026, role: "plan", income: 100_000, expenses: 1_000_000, result: -900_000 }],
		kinds: [
			{ row: 1, label: "Steuern", sign: 1, feeds: 10, amounts: [100_000] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [500_000] },
			{ row: 13, label: "Sachleistungen", sign: -1, feeds: 18, amounts: [200_000] },
		],
	});
	const largeGapProps = prepareExplainProps(largeGapNode, null, "de", 2026, "task", "exp", {
		fiscalYear: 2026,
		role: "plan",
	});
	assert.equal(
		largeGapProps?.composition?.roundingDiffNote ?? null,
		null,
		"F2: 300,000 EUR structural gap must NOT emit a Rundungsdifferenz note",
	);

	// Large gap in bridge (e.g. unprinted internal charges of 50,000 EUR) MUST NOT emit a rounding note.
	const bridgeGapNode = enrichNode({
		...reviewSmallDriftNode,
		figures: [{ fiscal_year: 2026, role: "plan", income: 1_000_000, expenses: 900_000, result: 50_000 }],
		kinds: [
			{ row: 1, label: "Steuern", sign: 1, feeds: 10, amounts: [1_000_000] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [900_000] },
		],
	});
	const bridgeGapProps = prepareExplainProps(bridgeGapNode, null, "de", 2026, "task", "exp", {
		fiscalYear: 2026,
		role: "plan",
	});
	assert.equal(
		bridgeGapProps?.bridge?.roundingDiffNote ?? null,
		null,
		"F2: 50,000 EUR bridge gap must NOT emit a Rundungsdifferenz note",
	);

	// 50,000 EUR gap in annual accounts-kinds must NOT emit a Rundungsdifferenz note.
	const accGapModel = prepareAccountsKindsModel(
		enrichAccountsPayload({
			release: { label: "r", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
			area: { ars: "999990000000", name: "Musterstadt" },
			fiscal_year: 2025,
			document: {
				plan_year: 2025,
				kind: "annual_accounts",
				title: "JA 2025",
				official_url: "https://example.invalid/ja2025.pdf",
				sha256: "a".repeat(64),
				pages: 20,
				tables: 2,
				held_back: 0,
				fetched_at: "2026-01-01T00:00:00Z",
			},
			columns: [{ fiscal_year: 2025, role: "actual" }],
			result: [
				{ row: 1, label: "Steuern", sign: 1, feeds: 10, amounts: [950_000] },
				{ row: 11, label: "Personal", sign: -1, feeds: 17, amounts: [900_000] },
			],
			financial: [],
			checks: { previous_year: null, plan_comparisons: [] },
		}),
		{
			sha256: "a".repeat(64),
			totals: { fiscal_year: 2025, role: "actual", income: 1_000_000, expenses: 900_000, result: 100_000 },
			financial: null,
		},
		"de",
	);
	assert.equal(
		accGapModel?.roundingNote ?? null,
		null,
		"F2: 50,000 EUR gap in accounts-kinds must NOT emit a Rundungsdifferenz note",
	);
});

test("Review 1 F7.1 (unit): computeBridge only aligns ordinary totals within rounding bounds, never overwriting structural gaps", () => {
	const bigIncomeGapBridge = computeBridge(
		[
			{ row: 1, label: "Steuern", sign: 1, feeds: 10, amounts: [950_000] },
			{ row: 11, label: "Personal", sign: -1, feeds: 18, amounts: [900_000] },
		].map((k) => enrichKind(k)),
		0,
		{ fiscal_year: 2026, role: "plan", income: 1_000_000, expenses: 900_000, result: 100_000 },
	);
	assert.equal(
		bigIncomeGapBridge.ordinaryIncome,
		950_000,
		"F7.1: computeBridge must not silently overwrite a 50,000 EUR non-rounding kinds gap",
	);
});

test("Review 1 F4 (unit): prepareInvestmentUnits handles both pageTotal > unitsSum (undistributed row) and pageTotal < unitsSum (diffNote)", () => {
	const tree = {
		release: { label: "r", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plan_year: 2026,
		lens: "task",
		nodes: [
			{ id: "root", parent: null, kind: "root", label: "Musterstadt", code: null, unit: null, figures: [] },
			{ id: "area-1", parent: "root", kind: "area", label: "Bereich 1", code: "1", unit: null, figures: [] },
			{
				id: "unit-a",
				parent: "area-1",
				kind: "unit",
				label: "Vorhaben A",
				code: "1.1",
				unit: { slug: "u-a", level: "Produkt", key: "11", name: "Vorhaben A" },
				figures: [],
				financial: [
					{
						fiscal_year: 2026,
						role: "plan",
						operating_in: null,
						operating_out: null,
						operating: null,
						investing_in: 0,
						investing_out: 1_500_000,
						investing: -1_500_000,
						balance: null,
						borrowing: 0,
						repayment: 0,
					},
				],
			},
			{
				id: "unit-b",
				parent: "area-1",
				kind: "unit",
				label: "Vorhaben B",
				code: "1.2",
				unit: { slug: "u-b", level: "Produkt", key: "12", name: "Vorhaben B" },
				figures: [],
				financial: [
					{
						fiscal_year: 2026,
						role: "plan",
						operating_in: null,
						operating_out: null,
						operating: null,
						investing_in: 0,
						investing_out: 1_000_000,
						investing: -1_000_000,
						balance: null,
						borrowing: 0,
						repayment: 0,
					},
				],
			},
		],
	};
	const idx = indexLensTree(tree);
	const mkRootTree = (rootInvOut) => ({
		...tree,
		nodes: [
			{
				...tree.nodes[0],
				financial: [
					{
						fiscal_year: 2026,
						role: "plan",
						operating_in: null,
						operating_out: null,
						operating: null,
						investing_in: 0,
						investing_out: rootInvOut,
						investing: -rootInvOut,
						balance: null,
						borrowing: 0,
						repayment: 0,
					},
				],
			},
			...tree.nodes.slice(1),
		],
	});
	const fy2026 = {
		fiscal_year: 2026,
		status: "plan",
		best: {
			plan_year: 2026,
			role: "plan",
			totals: { fiscal_year: 2026, role: "plan", income: 0, expenses: 0, result: 0 },
		},
		planned: {
			plan_year: 2026,
			role: "plan",
			totals: { fiscal_year: 2026, role: "plan", income: 0, expenses: 0, result: 0 },
		},
		accounts: null,
	};

	// Case A: pageTotal (3.0M) > unitsSum (2.5M) -> explicit undistributed row (500k) makes list sum 3.0M.
	const invAbove = buildSyntheticInvestments({
		fiscalYear: 2026,
		fyEntry: fy2026,
		taskTreesByPlanYear: { 2026: mkRootTree(3_000_000) },
	});
	assert.equal(invAbove.default.check.status, "undistributed");
	const above = prepareInvestmentUnits({
		view: invAbove.default,
		index: idx,
		fiscalYear: 2026,
		unitView: "default",
		locale: "de",
	});
	const plugRow = above.major.find((r) => r.id === "undistributed");
	assert.ok(plugRow, "F4: pageTotal > unitsSum must show explicit undistributed row");
	assert.equal(plugRow.amount, 500_000);
	assert.equal(above.totalAmount, 3_000_000);

	// Case B: pageTotal (2.0M) < unitsSum (2.5M) on a plan year -> must emit an explicit diffNote explaining the mismatch.
	const invBelow = buildSyntheticInvestments({
		fiscalYear: 2026,
		fyEntry: fy2026,
		taskTreesByPlanYear: { 2026: mkRootTree(2_000_000) },
	});
	assert.equal(invBelow.default.check.status, "exceeds_root");
	const below = prepareInvestmentUnits({
		view: invBelow.default,
		index: idx,
		fiscalYear: 2026,
		unitView: "default",
		locale: "de",
	});
	assert.ok(below.diffNote, "F4: pageTotal < unitsSum on plan year must emit diffNote instead of silently differing");
	assert.match(below.diffNote, /2\.500\.000\s*€/);
	assert.match(below.diffNote, /2\.000\.000\s*€/);
});

test("Review 1 F7.2 (unit): buildTermNotes returns strictly the requested term IDs without hidden additions", () => {
	const items = buildTermNotes(["interne-leistungsbeziehungen"], "de");
	assert.deepEqual(
		items.map((i) => i.id),
		["interne-leistungsbeziehungen"],
		"F7.2: buildTermNotes must not silently append unrequested glossary terms",
	);
	const resItems = buildTermNotes(["ergebnis"], "de");
	assert.deepEqual(
		resItems.map((i) => i.id),
		["ergebnis"],
		"F7.2: buildTermNotes must not silently append unrequested glossary terms",
	);
});

test("Req 6 (unit): glossary entries for Fehlbetrag/Überschuss and Ordentlicher Haushalt exist in DE and EN with 1-sentence short", () => {
	for (const [locale, cat] of [
		["de", de],
		["en", en],
	]) {
		const fEntry = cat.pages.glossary.terms.find((e) => e.id === "fehlbetrag-ueberschuss");
		const oEntry = cat.pages.glossary.terms.find((e) => e.id === "ordentlicher-haushalt");
		assert.ok(fEntry, `${locale}: missing fehlbetrag-ueberschuss glossary entry`);
		assert.ok(oEntry, `${locale}: missing ordentlicher-haushalt glossary entry`);
		if (locale === "de") {
			assert.equal(fEntry.term, "Fehlbetrag und Überschuss");
			assert.equal(oEntry.term, "Ordentlicher Haushalt (ordentliche Erträge und Aufwendungen)");
		}
		for (const entry of [fEntry, oEntry]) {
			const sentences = entry.short.split(/[.!?]+/).filter((s) => s.trim().length > 0);
			assert.equal(sentences.length, 1, `${locale}:${entry.id} short must be strictly one sentence`);
		}
	}
});

// ---------------------------------------------------------------------------
// 2. Built-site + Chromium CDP verification across all 7 requirements
// ---------------------------------------------------------------------------

test("Requirements 1–7 (built enriched fixture + live Chromium CDP at 1280 px and 375 px)", async (t) => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-answers-"));
	const apiDir = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");

	try {
		await cp(taxesApiRoot, apiDir, { recursive: true });
		const ars = "999990000000";
		const budgetPath = path.join(apiDir, `v1/budget/${ars}.json`);
		const docsPath = path.join(apiDir, `v1/budget/${ars}/documents.json`);
		const plan2026Path = path.join(apiDir, `v1/budget/${ars}/plans/2026.json`);
		const plan2025Path = path.join(apiDir, `v1/budget/${ars}/plans/2025.json`);
		const task2026Path = path.join(apiDir, `v1/budget/${ars}/plans/2026/lenses/task.json`);
		const task2025Path = path.join(apiDir, `v1/budget/${ars}/plans/2025/lenses/task.json`);
		const acc2025Path = path.join(apiDir, `v1/budget/${ars}/accounts/2025.json`);

		const budget = JSON.parse(await readFile(budgetPath, "utf8"));
		const docs = JSON.parse(await readFile(docsPath, "utf8"));
		const plan2026 = JSON.parse(await readFile(plan2026Path, "utf8"));
		const plan2025 = JSON.parse(await readFile(plan2025Path, "utf8"));
		const task2026 = JSON.parse(await readFile(task2026Path, "utf8"));
		const task2025 = JSON.parse(await readFile(task2025Path, "utf8"));
		const acc2025 = JSON.parse(await readFile(acc2025Path, "utf8"));

		// --- Setup Req 1 & Req 3: Plan 2026 clean (0 held back), non-zero interest remainder, planning years 2027..2029 ---
		// Plan 2026 totals: 2026 plan income=29_800_000, expenses=31_700_000, interest=-800_000 -> result=-2_700_000
		// Planning years: 2027 result=-4_600_000, 2028 result=-5_400_000, 2029 result=-6_100_000
		const cleanHeldBack = [];
		const plan2026Summary = budget.plans.find((p) => p.plan_year === 2026);
		plan2026Summary.document.held_back = 0;
		plan2026Summary.document.held_back_tables = cleanHeldBack;
		plan2026.document.held_back = 0;
		plan2026.document.held_back_tables = cleanHeldBack;
		const doc2026Entry = docs.documents.find((d) => d.kind === "budget_plan" && d.plan_year === 2026);
		doc2026Entry.held_back = 0;
		doc2026Entry.held_back_tables = cleanHeldBack;

		// Add or replace planning columns 2027, 2028, 2029 on plan 2026 + root + budget.years
		const upsertByYearRole = (arr, entry) => {
			const idx = arr.findIndex((x) => x.fiscal_year === entry.fiscal_year && x.role === entry.role);
			if (idx >= 0) arr[idx] = entry;
			else arr.push(entry);
		};
		const planningCols = [
			{ fiscal_year: 2027, role: "planning", income: 30_100_000, expenses: 33_900_000, result: -4_600_000 },
			{ fiscal_year: 2028, role: "planning", income: 30_400_000, expenses: 35_000_000, result: -5_400_000 },
			{ fiscal_year: 2029, role: "planning", income: 30_700_000, expenses: 36_000_000, result: -6_100_000 },
		];
		for (const pc of planningCols) {
			if (plan2026Summary.columns) {
				upsertByYearRole(plan2026Summary.columns, { fiscal_year: pc.fiscal_year, role: pc.role });
			}
			upsertByYearRole(plan2026Summary.totals, {
				fiscal_year: pc.fiscal_year,
				role: pc.role,
				income: pc.income,
				expenses: pc.expenses,
				result: pc.result,
			});
			upsertByYearRole(plan2026.columns, { fiscal_year: pc.fiscal_year, role: pc.role });
			upsertByYearRole(plan2026.totals, {
				fiscal_year: pc.fiscal_year,
				role: pc.role,
				income: pc.income,
				expenses: pc.expenses,
				result: pc.result,
			});
			const yIdx = budget.years.findIndex((y) => y.fiscal_year === pc.fiscal_year);
			const yObj = {
				fiscal_year: pc.fiscal_year,
				status: "planning",
				best: {
					plan_year: 2026,
					role: "planning",
					totals: { income: pc.income, expenses: pc.expenses, result: pc.result },
				},
				planned: null,
			};
			if (yIdx >= 0) budget.years[yIdx] = yObj;
			else budget.years.push(yObj);
		}

		// Update 2026 plan figures on budget + plan2026 + task2026 root so income - expenses + interest = result
		const y2026 = budget.years.find((y) => y.fiscal_year === 2026);
		y2026.best.totals = { income: 29_800_000, expenses: 31_700_000, result: -2_700_000 };
		y2026.planned.totals = { income: 29_800_000, expenses: 31_700_000, result: -2_700_000 };
		const p2026Total = plan2026Summary.totals.find((x) => x.fiscal_year === 2026 && x.role === "plan");
		p2026Total.income = 29_800_000;
		p2026Total.expenses = 31_700_000;
		p2026Total.result = -2_700_000;
		const p2026OwnTotal = plan2026.totals.find((x) => x.fiscal_year === 2026 && x.role === "plan");
		p2026OwnTotal.income = 29_800_000;
		p2026OwnTotal.expenses = 31_700_000;
		p2026OwnTotal.result = -2_700_000;

		const root2026 = task2026.nodes.find((n) => n.id === "root");
		const r2026FigIdx = root2026.figures.findIndex((f) => f.fiscal_year === 2026 && f.role === "plan");
		root2026.figures[r2026FigIdx] = {
			fiscal_year: 2026,
			role: "plan",
			income: 29_800_000,
			expenses: 31_700_000,
			result: -2_700_000,
		};
		for (const pc of planningCols) {
			const existingIdx = root2026.figures.findIndex((f) => f.fiscal_year === pc.fiscal_year && f.role === pc.role);
			if (existingIdx >= 0) {
				root2026.figures[existingIdx] = {
					fiscal_year: pc.fiscal_year,
					role: pc.role,
					income: pc.income,
					expenses: pc.expenses,
					result: pc.result,
				};
			} else {
				root2026.figures.push({
					fiscal_year: pc.fiscal_year,
					role: pc.role,
					income: pc.income,
					expenses: pc.expenses,
					result: pc.result,
				});
				for (const k of root2026.kinds ?? []) {
					k.amounts.push(null);
				}
			}
		}

		// --- Setup Req 5: Whole-budget interest row 21 = 908_200 € (> 6.1.2's 380_000 €) + interest received 108_200 € ---
		// So net financial result = 108_200 - 908_200 = -800_000 €!
		const ensureKind = (node, row, label, sign, feeds, amt) => {
			if (!node.kinds) node.kinds = [];
			let k = node.kinds.find((x) => x.row === row);
			if (!k) {
				k = { row, label, sign, feeds, amounts: node.figures.map(() => null) };
				node.kinds.push(k);
			}
			k.amounts[r2026FigIdx] = amt;
		};
		ensureKind(root2026, 20, "Zinsen und sonstige Finanzerträge", 1, 22, 108_200);
		ensureKind(root2026, 21, "Zinsen und sonstige Finanzaufwendungen", -1, 22, 908_200);

		// Give another unit (produktbudget-11101) row 21 interest = 708_200 € (908_200 root - 200_000 in 6.1.2)
		// so the unit breakdown sums cleanly to whole-budget gross interest.
		const otherUnit2026 = task2026.nodes.find((n) => n.unit?.slug === "produktbudget-11101");
		const u2026Idx = otherUnit2026.figures.findIndex((f) => f.fiscal_year === 2026 && f.role === "plan");
		if (otherUnit2026.kinds) {
			let uk21 = otherUnit2026.kinds.find((x) => x.row === 21);
			if (!uk21) {
				uk21 = {
					row: 21,
					label: "Zinsen und sonstige Finanzaufwendungen",
					sign: -1,
					feeds: 22,
					amounts: otherUnit2026.figures.map(() => null),
				};
				otherUnit2026.kinds.push(uk21);
			}
			uk21.amounts[u2026Idx] = 708_200;
		}

		// --- Setup Req 2: Investment payments on 2026 leaf units (2 major >= 1%, 2 minor < 1%, summing to exact 2_500_000) ---
		const leafUnits2026 = task2026.nodes.filter(
			(n) => n.kind === "unit" && !task2026.nodes.some((other) => other.parent === n.id),
		);
		assert.ok(leafUnits2026.length >= 4, "fixture-taxes must have >= 4 leaf units");
		const invAlloc = [1_800_000, 675_000, 15_000, 10_000]; // 72.0%, 27.0%, 0.6%, 0.4% -> sum = 2_500_000
		for (let i = 0; i < leafUnits2026.length; i++) {
			const u = leafUnits2026[i];
			const amt = i < invAlloc.length ? invAlloc[i] : 0;
			u.financial = [
				{
					fiscal_year: 2026,
					role: "plan",
					operating_in: null,
					operating_out: null,
					operating: null,
					investing_in: 0,
					investing_out: amt,
					investing: -amt,
					balance: null,
					borrowing: 0,
					repayment: 0,
				},
			];
		}
		root2026.financial = [
			{
				fiscal_year: 2026,
				role: "plan",
				operating_in: null,
				operating_out: null,
				operating: null,
				investing_in: 500_000,
				investing_out: 2_500_000,
				investing: -2_000_000,
				balance: null,
				borrowing: 1_000_000,
				repayment: 400_000,
			},
		];

		// --- Setup Req 3, Req 4 & Req 7 on 2025:
		// Plan 2025 has 4 held-back tables (2 Teilergebnispläne, 2 Teilfinanzpläne) AND 2 corrections (1 on expenses, 1 on financial),
		// AND its 2025 plan total is confirmed exact by clean Plan 2026's 2025 previous_plan!
		// Meanwhile annual accounts 2025 has actual result +2_600_000 vs planned -2_100_000 (4_700_000 better),
		// with a 1 EUR rounding diff in its income kinds (31_825_449 vs printed 31_825_448)!
		const heldBack4 = [
			{
				statement: "result",
				unit: { slug: "produktbudget-11101", level: "Produktbudget", key: "11101", name: "Verwaltungssteuerung" },
			},
			{
				statement: "financial",
				unit: { slug: "produktbudget-11101", level: "Produktbudget", key: "11101", name: "Verwaltungssteuerung" },
			},
			{
				statement: "result",
				unit: { slug: "produktbudget-11201", level: "Produktbudget", key: "11201", name: "Zentrale Dienste" },
			},
			{
				statement: "financial",
				unit: { slug: "produktbudget-11201", level: "Produktbudget", key: "11201", name: "Zentrale Dienste" },
			},
		];
		const plan2025Corr = [
			{
				kind: "amend",
				statement: "result",
				part: 1,
				page: 14,
				row: 11,
				item: null,
				label: "Personalaufwendungen",
				fiscal_year: 2025,
				column_kind: "plan",
				printed: 100_000,
				corrected: 120_000,
				note: "Druckfehler korrigiert.",
				unit: {
					slug: "produktbudget-11101",
					level: "Produktbudget",
					key: "11101",
					name: "Verwaltungssteuerung",
					is_whole_budget: false,
				},
			},
			{
				kind: "amend",
				statement: "financial",
				part: 1,
				page: 15,
				row: 30,
				item: null,
				label: "Auszahlungen für Investitionen",
				fiscal_year: 2025,
				column_kind: "plan",
				printed: 50_000,
				corrected: 60_000,
				note: "Finanzplan korrigiert.",
				unit: {
					slug: "produktbudget-11101",
					level: "Produktbudget",
					key: "11101",
					name: "Verwaltungssteuerung",
					is_whole_budget: false,
				},
			},
		];

		const plan2025Summary = budget.plans.find((p) => p.plan_year === 2025);
		for (const docObj of [
			plan2025Summary.document,
			plan2025.document,
			docs.documents.find((d) => d.kind === "budget_plan" && d.plan_year === 2025),
		]) {
			docObj.held_back = 4;
			docObj.held_back_tables = heldBack4;
			docObj.corrections = plan2025Corr;
		}
		// Match 2025 plan total in Plan 2025 and 2025 previous_plan total in clean Plan 2026:
		const planned2025Totals = { income: 29_600_000, expenses: 31_300_000, result: -2_100_000 };
		const p2025PlanTot = plan2025Summary.totals.find((x) => x.fiscal_year === 2025 && x.role === "plan");
		Object.assign(p2025PlanTot, planned2025Totals);
		const p2025OwnTot = plan2025.totals.find((x) => x.fiscal_year === 2025 && x.role === "plan");
		Object.assign(p2025OwnTot, planned2025Totals);
		const p2026PrevTot = plan2026Summary.totals.find((x) => x.fiscal_year === 2025 && x.role === "previous_plan");
		Object.assign(p2026PrevTot, planned2025Totals);
		const p2026OwnPrevTot = plan2026.totals.find((x) => x.fiscal_year === 2025 && x.role === "previous_plan");
		Object.assign(p2026OwnPrevTot, planned2025Totals);
		const root2025 = task2025.nodes.find((n) => n.id === "root");
		const r2025Fig = root2025.figures.find((f) => f.fiscal_year === 2025 && f.role === "plan");
		Object.assign(r2025Fig, planned2025Totals);

		// Annual accounts 2025: income=31_825_448, expenses=28_725_448, financial=-500_000 -> result=+2_600_000 (4.7M better than -2.1M)
		// And set accounts income kinds to sum to 31_825_449 (+1 EUR rounding drift)!
		const y2025 = budget.years.find((y) => y.fiscal_year === 2025);
		y2025.planned.totals = { ...planned2025Totals };
		y2025.accounts.totals = { income: 31_825_448, expenses: 28_725_448, result: 2_600_000 };
		const accColIdx = acc2025.columns.findIndex((c) => c.fiscal_year === 2025 && c.role === "actual");
		let incAccSum = 0;
		const accIncRows = acc2025.result.filter((r) => r.feeds === 10);
		for (let i = 0; i < accIncRows.length; i++) {
			const val = i === 0 ? 31_825_449 - (accIncRows.length - 1) * 100_000 : 100_000;
			accIncRows[i].amounts[accColIdx] = val;
			incAccSum += val;
		}
		assert.equal(incAccSum, 31_825_449);
		const accExpRows = acc2025.result.filter((r) => r.feeds === 17);
		for (let i = 0; i < accExpRows.length; i++) {
			accExpRows[i].amounts[accColIdx] = i === 0 ? 28_725_448 - (accExpRows.length - 1) * 100_000 : 100_000;
		}
		const accFinRows = acc2025.result.filter((r) => r.feeds === 21);
		for (const row of accFinRows) {
			row.amounts[accColIdx] = row.sign === -1 ? 600_000 : 100_000; // net -500_000
		}

		// --- Setup Req 7 on area-1 in 2026: composition kinds differ by 2 EUR from area-1 expenses ---
		const area1_2026 = task2026.nodes.find((n) => n.id === "area-1");
		const a1Idx = area1_2026.figures.findIndex((f) => f.fiscal_year === 2026 && f.role === "plan");
		const a1ExpKindsSum = (area1_2026.kinds ?? [])
			.filter((k) => k.feeds === 18)
			.reduce((s, k) => s + (k.amounts[a1Idx] ?? 0), 0);
		if (a1ExpKindsSum > 0) {
			area1_2026.figures[a1Idx].expenses = a1ExpKindsSum + 2;
		}

		await Promise.all([
			writeFile(budgetPath, JSON.stringify(budget, null, "\t")),
			writeFile(docsPath, JSON.stringify(docs, null, "\t")),
			writeFile(plan2026Path, JSON.stringify(plan2026, null, "\t")),
			writeFile(plan2025Path, JSON.stringify(plan2025, null, "\t")),
			writeFile(task2026Path, JSON.stringify(task2026, null, "\t")),
			writeFile(task2025Path, JSON.stringify(task2025, null, "\t")),
			writeFile(acc2025Path, JSON.stringify(acc2025, null, "\t")),
		]);

		await enrichApiDir(apiDir);
		runAstroBuild(apiDir, distDir);

		// ---- Verify Req 1: /verlauf/aufgabe/ (DE & EN) & / plan card ----
		for (const [locale, trendPath, homePath] of [
			["de", "/verlauf/aufgabe/", "/"],
			["en", "/en/trend/task/", "/en/"],
		]) {
			const htmlTrend = await readFile(routeToDistFile(distDir, trendPath), "utf8");
			const summaryMatch = htmlTrend.match(/<p\b[^>]*data-trend-planning-summary[^>]*>([\s\S]*?)<\/p>/i);
			assert.ok(summaryMatch, `${trendPath}: missing data-derived planning deficit summary above chart`);
			const summaryText = stripTags(summaryMatch[1]);
			assert.ok(
				summaryText.includes(
					locale === "de" ? "−2,7 → −4,6 → −5,4 → −6,1 Mio. €" : "−€2.7 → −€4.6 → −€5.4 → −€6.1 million",
				),
				`${trendPath}: planning summary must show exact sequence (got "${summaryText}")`,
			);
			assert.ok(
				htmlTrend.indexOf("data-trend-planning-summary") < htmlTrend.indexOf("data-years-chart"),
				`${trendPath}: planning deficit summary must sit above the chart`,
			);

			// Chart has result axis and planning years with income, expenses, result bars and .is-planning texture.
			assert.match(htmlTrend, /data-result-axis/, `${trendPath}: root trend chart must show signed result panel`);
			for (const py of [2027, 2028, 2029]) {
				const slot = htmlTrend.match(new RegExp(`<g\\b[^>]*data-year-slot="${py}"[^>]*>([\\s\\S]*?)<\\/g>`, "i"));
				assert.ok(slot, `${trendPath}: missing chart slot ${py}`);
				assert.match(
					slot[1],
					/data-bar-kind="income"[^>]*|is-income-series is-planning/,
					`${trendPath}: ${py} income bar`,
				);
				assert.match(slot[1], /data-bar-kind="planning"/, `${trendPath}: ${py} planning expenses bar`);
				assert.match(slot[1], /data-bar-kind="result"/, `${trendPath}: ${py} result bar`);

				const row = htmlTrend.match(new RegExp(`<tr\\b[^>]*data-trend-year="${py}"[^>]*>([\\s\\S]*?)<\\/tr>`, "i"));
				assert.ok(row, `${trendPath}: missing table row ${py}`);
				assert.match(row[1], /data-trend-income-cell/, `${trendPath}: ${py} table row missing income cell`);
				assert.match(row[1], /data-trend-result-cell/, `${trendPath}: ${py} table row missing result cell`);
				assert.ok(
					stripTags(row[1]).includes(
						locale === "de" ? "Finanzplanung – noch nicht beschlossen" : "financial planning – not yet adopted",
					),
					`${trendPath}: ${py} must be labelled "Finanzplanung – noch nicht beschlossen"`,
				);
			}

			// Start page newest plan card carries planning link to /verlauf/aufgabe/ (/en/trend/task/).
			const htmlHome = await readFile(routeToDistFile(distDir, homePath), "utf8");
			const planCard =
				htmlHome.match(/<article\b[^>]*data-overview-card="plan"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
			const planLink = planCard.match(/<p\b[^>]*data-card-planning-link[^>]*>([\s\S]*?)<\/p>/i);
			assert.ok(planLink, `${homePath}: plan card missing planning link line`);
			assert.ok(planLink[1].includes(`href="${trendPath}"`), `${homePath}: planning line must link to ${trendPath}`);
			assert.ok(
				stripTags(planLink[1]).includes(
					locale === "de" ? "Planung bis 2029: Fehlbetrag −6,1 Mio. €" : "Planning to 2029: deficit −€6.1 million",
				),
				`${homePath}: unexpected planning line text "${stripTags(planLink[1])}"`,
			);
		}

		// ---- Verify Req 2: /2026/investitionen/ unit breakdown sums to exact euro ----
		for (const [invPath, expectedHeading, expectedFold] of [
			["/2026/investitionen/", "Wofür wird investiert?", "weitere 2 Vorhaben"],
			["/en/2026/investments/", "What is invested in?", "2 other projects"],
		]) {
			const html = await readFile(routeToDistFile(distDir, invPath), "utf8");
			const sec = html.match(/<section\b[^>]*data-investments-units[^>]*>([\s\S]*?)<\/section>/i)?.[1];
			assert.ok(sec, `${invPath}: missing unit investments section`);
			assert.ok(sec.includes(expectedHeading), `${invPath}: missing heading "${expectedHeading}"`);

			const majorList = sec.match(/<ul\b[^>]*data-investments-units-major[^>]*>([\s\S]*?)<\/ul>/i)?.[1] ?? "";
			const majorRows = [...majorList.matchAll(/<li\b[^>]*data-investment-eur="(\d+)"[^>]*>([\s\S]*?)<\/li>/gi)];
			assert.equal(majorRows.length, 2, `${invPath}: expected 2 major units (>= 1%)`);
			assert.ok(Number(majorRows[0][1]) >= Number(majorRows[1][1]), `${invPath}: major units sorted descending`);
			for (const row of majorRows) {
				assert.match(row[2], /inv-unit-swatch slot-/, `${invPath}: unit row missing area colour swatch`);
				assert.match(row[2], /<a\b[^>]*class="inv-unit-link\b[^"]*"[^>]*href="/, `${invPath}: unit row missing link`);
			}

			const minorDetails = sec.match(/<details\b([^>]*data-investments-units-minor[^>]*)>([\s\S]*?)<\/details>/i);
			assert.ok(minorDetails, `${invPath}: missing closed <details> for units < 1%`);
			assert.doesNotMatch(minorDetails[1], /\bopen\b/i, `${invPath}: minor fold must start closed`);
			assert.ok(minorDetails[2].includes(expectedFold), `${invPath}: minor fold must say "${expectedFold}"`);

			const allRowAmounts = [...sec.matchAll(/data-investment-eur="(\d+)"/g)].map((m) => Number(m[1]));
			const listSum = allRowAmounts.reduce((s, a) => s + a, 0);
			assert.equal(
				listSum,
				2_500_000,
				`${invPath}: sum of all listed investment units must equal page total (2,500,000) to the euro`,
			);
			assert.match(
				sec,
				/data-investments-units-sum="2500000"/,
				`${invPath}: printed total sum must match 2,500,000 to the euro`,
			);
		}

		// ---- Verify Req 3: / cards name comparisons and three figures + remainder add up ----
		for (const [locale, homePath] of [
			["de", "/"],
			["en", "/en/"],
		]) {
			const htmlHome = await readFile(routeToDistFile(distDir, homePath), "utf8");
			for (const kind of ["plan", "actual"]) {
				const card =
					htmlHome.match(
						new RegExp(`<article\\b[^>]*data-overview-card="${kind}"[^>]*>([\\s\\S]*?)<\\/article>`, "i"),
					)?.[1] ?? "";
				const itemVal = (item) => {
					const m = card.match(
						new RegExp(
							`<div\\b[^>]*data-card-item="${item}"[^>]*>[\\s\\S]*?<span\\b[^>]*class="sr-only"[^>]*>([^<]+)<\\/span>`,
							"i",
						),
					);
					assert.ok(m, `${homePath}:${kind}: missing ${item}`);
					return parseExactEuro(m[1]);
				};
				const inc = itemVal("income");
				const exp = itemVal("expenses");
				const res = itemVal("result");
				// Review 1 F5: parse remainder from the visible/sr-only rendered text inside data-card-remainder,
				// not only from a synthetic data-* attribute.
				const remBlock = card.match(/<p\b[^>]*data-card-remainder[^>]*>([\s\S]*?)<\/p>/i);
				assert.ok(remBlock, `${homePath}:${kind}: must render visible remainder line`);
				const remSr = remBlock[1].match(/<span\b[^>]*class="sr-only"[^>]*>([^<]+)<\/span>/i)?.[1] ?? "";
				const remVis = remBlock[1].match(/<span\b[^>]*aria-hidden="true"[^>]*>([^<]+)<\/span>/i)?.[1] ?? "";
				assert.ok(remVis.trim().length > 0, `${homePath}:${kind}: remainder must have visible text`);
				const rem = parseExactEuro(remSr);
				assert.equal(
					inc - exp + rem,
					res,
					`${homePath}:${kind}: income (${inc}) - expenses (${exp}) + visible remainder (${rem}) must equal result (${res})`,
				);
				assert.ok(rem !== 0, `${homePath}:${kind}: expected non-zero remainder line in enriched fixture`);
			}

			const actualCard =
				htmlHome.match(/<article\b[^>]*data-overview-card="actual"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
			const expDiff = stripTags(actualCard.match(/<p\b[^>]*data-card-diff[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "");
			const resDiff = stripTags(actualCard.match(/<p\b[^>]*data-card-result-diff[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "");
			assert.ok(
				expDiff.includes(locale === "de" ? "Ausgaben geplant:" : "Planned expenses:"),
				`${homePath}: actual card must name expenses comparison explicitly (got "${expDiff}")`,
			);
			assert.ok(
				resDiff.includes(
					locale === "de"
						? "Geplant war ein Fehlbetrag von −2,1 Mio. € – das Ergebnis ist 4,7 Mio. € besser."
						: "A deficit of −€2.1 million was planned – the result is €4.7 million better.",
				),
				`${homePath}: actual card result comparison mismatch (got "${resDiff}")`,
			);
		}

		// ---- Verify Req 4: Confirmed-complete 2025 total unflagged + uniform "4 Tabellen: 2 Teilergebnispläne, 2 Teilfinanzpläne" + correction count match ----
		const homeDe = await readFile(routeToDistFile(distDir, "/"), "utf8");
		const actualCardDe =
			homeDe.match(/<article\b[^>]*data-overview-card="actual"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
		assert.doesNotMatch(
			actualCardDe,
			/data-held-back-mark/,
			"/: 2025 confirmed-complete plan total must NOT carry held-back mark on actual card",
		);
		assert.match(
			actualCardDe,
			/class="card-pct"/,
			"/: 2025 confirmed-complete plan total must keep percentage on actual card",
		);

		const trendDe = await readFile(routeToDistFile(distDir, "/verlauf/aufgabe/"), "utf8");
		const trend2025Row = trendDe.match(/<tr\b[^>]*data-trend-year="2025"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
		assert.doesNotMatch(
			trend2025Row,
			/data-held-back-mark/,
			"/verlauf/aufgabe/: confirmed-complete 2025 whole-budget row must NOT carry held-back mark",
		);
		assert.match(
			trend2025Row,
			/class="diff-pct"/,
			"/verlauf/aufgabe/: confirmed-complete 2025 whole-budget row must keep percentage",
		);
		// Correction count in the notice directly above /verlauf/aufgabe/ table agrees with /daten/ (both show 2 Korrekturen for plan 2025, not 1!).
		const trendNoticeDe = trendDe.match(/<div\b[^>]*data-trend-corrections[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
		assert.ok(
			trendNoticeDe.includes("Haushaltsplan 2025: 2 Korrekturen"),
			`/verlauf/aufgabe/: correction count for plan 2025 must match /daten/ (2 Korrekturen), got: ${stripTags(trendNoticeDe)}`,
		);

		// Dependent area-1 in 2025 plan STILL carries held-back mark and suppresses %!
		const area1TrendDe = await readFile(routeToDistFile(distDir, "/verlauf/aufgabe/area-1/"), "utf8");
		const area1Row2025 = area1TrendDe.match(/<tr\b[^>]*data-trend-year="2025"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
		assert.match(
			area1Row2025,
			/data-held-back-mark/,
			"/verlauf/aufgabe/area-1/: dependent area-1 2025 row MUST stay marked incomplete",
		);
		assert.doesNotMatch(
			area1Row2025,
			/class="diff-pct"/,
			"/verlauf/aufgabe/area-1/: dependent area-1 2025 row MUST suppress %",
		);

		// Uniform held-back count wording across /daten/, /methode/, /verlauf/aufgabe/area-1/, and unit source notice.
		const expectedHeldBackPhrase = "4 Tabellen: 2 Teilergebnispläne, 2 Teilfinanzpläne";
		const dataDe = await readFile(routeToDistFile(distDir, "/daten/"), "utf8");
		const methodDe = await readFile(routeToDistFile(distDir, "/methode/"), "utf8");
		const unit2025De = await readFile(routeToDistFile(distDir, "/2025/aufgabe/area-1/"), "utf8");
		assert.ok(dataDe.includes(expectedHeldBackPhrase), "/daten/ must use uniform held-back count wording");
		assert.ok(dataDe.includes("2 Korrekturen"), "/daten/ must show 2 Korrekturen for plan 2025");
		assert.ok(methodDe.includes(expectedHeldBackPhrase), "/methode/ must use uniform held-back count wording");
		assert.ok(
			area1Row2025.includes(expectedHeldBackPhrase),
			"/verlauf/aufgabe/area-1/ must use uniform held-back count wording",
		);
		assert.ok(
			unit2025De.includes(expectedHeldBackPhrase),
			"/2025/aufgabe/area-1/ source notice must use uniform held-back count wording",
		);

		// ---- Verify Req 5: Zinsen (netto) + gross sub-rows, Kreisumlage link, whole-budget interest ----
		const year2026De = await readFile(routeToDistFile(distDir, "/2026/"), "utf8");
		assert.ok(year2026De.includes("Zinsen (netto)"), "/2026/: bridge must label financial_result as 'Zinsen (netto)'");
		assert.match(
			year2026De,
			/data-bridge-subrow="interest_received"/,
			"/2026/: bridge table must show gross interest received",
		);
		assert.match(
			year2026De,
			/data-bridge-subrow="interest_paid"/,
			"/2026/: bridge table must show gross interest paid",
		);
		assert.match(year2026De, /108\.200\s*€/, "/2026/: bridge table must show exact interest received");
		assert.match(year2026De, /908\.200\s*€/, "/2026/: bridge table must show exact interest paid");

		const kreisLink = year2026De.match(/<p\b[^>]*data-district-levy-link[^>]*>([\s\S]*?)<\/p>/i);
		assert.ok(kreisLink, "/2026/: year root key figures must link Kreisumlage");
		assert.ok(kreisLink[1].includes("Kreisumlage"), "/2026/: district levy link must say Kreisumlage");
		assert.ok(
			kreisLink[1].includes('href="/2026/einnahmen/#kreis-und-land"'),
			"/2026/: district levy link must target /2026/einnahmen/#kreis-und-land",
		);

		const inc2026De = await readFile(routeToDistFile(distDir, "/2026/einnahmen/"), "utf8");
		assert.ok(
			inc2026De.includes("Was Musterstadt an Kreis und Land abgibt"),
			"/2026/einnahmen/: levy heading must name outgoing money",
		);
		const intGroup = inc2026De.match(/<tbody\b[^>]*data-levies-group="interest"[^>]*>([\s\S]*?)<\/tbody>/i)?.[1] ?? "";
		assert.match(
			intGroup,
			/908\.200\s*€/,
			"/2026/einnahmen/: Zinsen für Kredite total must show whole-budget 908.200 €",
		);
		assert.match(intGroup, /708\.200\s*€/, "/2026/einnahmen/: must break out remaining units' interest (708.200 €)");

		// ---- Verify Req 6: Glossary entries & first-occurrence Term popovers ----
		const glossDe = await readFile(routeToDistFile(distDir, "/glossar/"), "utf8");
		const glossEn = await readFile(routeToDistFile(distDir, "/en/glossary/"), "utf8");
		assert.ok(glossDe.includes('id="fehlbetrag-ueberschuss"') && glossDe.includes("Fehlbetrag und Überschuss"));
		assert.ok(
			glossDe.includes('id="ordentlicher-haushalt"') &&
				glossDe.includes("Ordentlicher Haushalt (ordentliche Erträge und Aufwendungen)"),
		);
		assert.ok(glossEn.includes('id="fehlbetrag-ueberschuss"') && glossEn.includes("Deficit and surplus"));
		assert.ok(
			glossEn.includes('id="ordentlicher-haushalt"') &&
				glossEn.includes("Ordinary budget (ordinary income and expenses)"),
		);
		assert.match(
			year2026De,
			/data-term-trigger="ordentlicher-haushalt"/,
			"/2026/: inline Term popover for ordentlicher-haushalt",
		);
		assert.match(
			year2026De,
			/data-term-trigger="fehlbetrag-ueberschuss"/,
			"/2026/: inline Term popover for fehlbetrag-ueberschuss",
		);

		// ---- Verify Req 7: Rounding consistency & Rundungsdifferenz notes ----
		const year2025De = await readFile(routeToDistFile(distDir, "/2025/"), "utf8");
		assert.match(year2025De, /data-rounding-diff-note/, "/2025/: annual accounts 1 EUR rounding diff must emit note");
		assert.ok(year2025De.includes("Rundungsdifferenz"), "/2025/: rounding note must say Rundungsdifferenz");
		// Bridge ordinary_income row on /2025/ matches TotalsStrip (31.825.448 €, not 31.825.449 €).
		const bridgeInc2025 =
			year2025De.match(/<tr\b[^>]*data-bridge-row="ordinary_income"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
		assert.match(
			bridgeInc2025,
			/31\.825\.448\s*€/,
			"/2025/: bridge ordinary_income must match TotalsStrip (31.825.448 €)",
		);

		const area1De = await readFile(routeToDistFile(distDir, "/2026/aufgabe/area-1/"), "utf8");
		assert.match(
			area1De,
			/data-rounding-diff-note/,
			"/2026/aufgabe/area-1/: 2 EUR composition rounding diff must emit note",
		);
		assert.ok(area1De.includes("Rundungsdifferenz"), "/2026/aufgabe/area-1/: note must say Rundungsdifferenz");
		// Review 1 F1 & F5: verify NO built HTML page anywhere in distDir leaks an unresolved {placeholder} token.
		const builtHtmlFiles = await collectHtmlFiles(distDir);
		for (const rel of builtHtmlFiles) {
			const pageHtml = await readFile(path.join(distDir, rel), "utf8");
			const visibleMain = stripTags(
				(pageHtml.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? "").replace(/<script\b[\s\S]*?<\/script>/gi, ""),
			);
			assert.doesNotMatch(
				visibleMain,
				/\{\w+\}/,
				`F1: built page ${rel} contains unresolved placeholder token in main text`,
			);
		}

		// ---- Live Chromium CDP verification at 1280 px and 375 px ----
		const chromeBin = findHeadlessChrome();
		await t.test(
			"Chromium CDP layout check across enriched pages (1280 px and 375 px)",
			{ skip: !chromeBin ? "no headless Chrome/Chromium available" : false },
			async (st) => {
				const server = await startDistServer(distDir);
				const browser = await launchCdpBrowser(chromeBin);
				try {
					for (const [w, h] of [
						[1280, 900],
						[375, 812],
					]) {
						await browser.setViewport(w, h);
						for (const route of [
							"/",
							"/2026/",
							"/2026/investitionen/",
							"/2026/einnahmen/",
							"/verlauf/aufgabe/",
							"/daten/",
							"/glossar/",
						]) {
							await browser.goto(`${server.origin}${route}`);
							const m = await browser.eval(`(() => ({
								sw: document.documentElement.scrollWidth,
								vw: document.documentElement.clientWidth,
								cardsH: (() => {
									const el = document.querySelector("[data-overview-cards]");
									return el ? Math.round(el.getBoundingClientRect().height) : null;
								})(),
								ringTop: (() => {
									const el = document.querySelector("[data-picture-section] .ring-wrap");
									return el ? Math.round(el.getBoundingClientRect().top) : null;
								})(),
							}))()`);
							st.diagnostic(`${w}px ${route}: sw=${m.sw}/${m.vw} cardsH=${m.cardsH} ringTop=${m.ringTop}`);
							assert.ok(m.sw <= m.vw, `${w}px ${route}: horizontal overflow ${m.sw} > ${m.vw}`);
							if (route === "/2026/" && m.ringTop !== null) {
								// At 375x812 with >= 0.5 rem breathing room, the picture starts within 1.5 screens (1,218 px).
								const maxRing = w === 375 ? 1218 : 640;
								assert.ok(m.ringTop <= maxRing, `${w}px /2026/: ringTop=${m.ringTop} > ${maxRing}`);
							}
						}
					}

					// Click-toggle test on /2026/investitionen/ minor projects <details> at 375 px.
					await browser.setViewport(375, 812);
					await browser.goto(`${server.origin}/2026/investitionen/`);
					const foldRes = await browser.eval(`(() => {
						const d = document.querySelector("details[data-investments-units-minor]");
						const before = d.open;
						d.querySelector("summary").click();
						const after = d.open;
						return { before, after, sw: document.documentElement.scrollWidth, vw: document.documentElement.clientWidth };
					})()`);
					assert.equal(foldRes.before, false);
					assert.equal(foldRes.after, true);
					assert.ok(foldRes.sw <= foldRes.vw);
				} finally {
					await browser.close();
					await server.close();
				}
			},
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 1 F5 & F7.3 (built): committed fixture card arithmetic adds up via visible text, and missing root kinds never falsely labels remainder as interest-only", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-answers-f7-"));
	const distStd = path.join(tmpBase, "dist-std");
	const apiNoKinds = path.join(tmpBase, "api-no-kinds");
	const distNoKinds = path.join(tmpBase, "dist-no-kinds");

	try {
		// F5: verify committed standard fixture start-page cards add up using visible/sr-only text only.
		runAstroBuild(fixtureApiRoot, distStd);
		for (const homePath of ["/", "/en/"]) {
			const htmlHome = await readFile(routeToDistFile(distStd, homePath), "utf8");
			for (const kind of ["plan", "actual"]) {
				const card =
					htmlHome.match(
						new RegExp(`<article\\b[^>]*data-overview-card="${kind}"[^>]*>([\\s\\S]*?)<\\/article>`, "i"),
					)?.[1] ?? "";
				const itemVal = (item) => {
					const m = card.match(
						new RegExp(
							`<div\\b[^>]*data-card-item="${item}"[^>]*>[\\s\\S]*?<span\\b[^>]*class="sr-only"[^>]*>([^<]+)<\\/span>`,
							"i",
						),
					);
					assert.ok(m, `std ${homePath}:${kind}: missing ${item}`);
					return parseExactEuro(m[1]);
				};
				const inc = itemVal("income");
				const exp = itemVal("expenses");
				const res = itemVal("result");
				const remBlock = card.match(/<p\b[^>]*data-card-remainder[^>]*>([\s\S]*?)<\/p>/i);
				const rem = remBlock
					? parseExactEuro(remBlock[1].match(/<span\b[^>]*class="sr-only"[^>]*>([^<]+)<\/span>/i)?.[1] ?? "0")
					: 0;
				assert.equal(
					inc - exp + rem,
					res,
					`std ${homePath}:${kind}: income (${inc}) - expenses (${exp}) + visible remainder (${rem}) must equal result (${res})`,
				);
			}
		}

		// F7.3: when a plan has a non-zero remainder (result != income - expenses) AND root.kinds is absent,
		// the card must NOT falsely claim "dazu Zinsen:" alone (it must use "dazu Zinsen und Verrechnungen:").
		await cp(fixtureApiRoot, apiNoKinds, { recursive: true });
		const ars = "999990000000";
		const budgetPath = path.join(apiNoKinds, `v1/budget/${ars}.json`);
		const task2026Path = path.join(apiNoKinds, `v1/budget/${ars}/plans/2026/lenses/task.json`);
		const budget = JSON.parse(await readFile(budgetPath, "utf8"));
		const task2026 = JSON.parse(await readFile(task2026Path, "utf8"));
		const y2026 = budget.years.find((y) => y.fiscal_year === 2026);
		y2026.best.totals.result = y2026.best.totals.income - y2026.best.totals.expenses - 500_000;
		const root2026 = task2026.nodes.find((n) => n.id === "root");
		delete root2026.kinds;
		await Promise.all([
			writeFile(budgetPath, JSON.stringify(budget, null, "\t")),
			writeFile(task2026Path, JSON.stringify(task2026, null, "\t")),
		]);
		runAstroBuild(apiNoKinds, distNoKinds);

		const htmlDe = await readFile(routeToDistFile(distNoKinds, "/"), "utf8");
		const planCardDe = htmlDe.match(/<article\b[^>]*data-overview-card="plan"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
		const remTextDe = stripTags(planCardDe.match(/<p\b[^>]*data-card-remainder[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "");
		assert.ok(
			remTextDe.includes("dazu Zinsen und Verrechnungen:"),
			`F7.3: without root kinds proving interest-only, remainder must say "dazu Zinsen und Verrechnungen:" (got "${remTextDe}")`,
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 2 L2 (unit): residual interest row names a single other unit only when that unit owns the residual amount", () => {
	const makeLeviesPayload = (otherUnitCount, otherUnitSingleName) => ({
		year_taxes_eur: 10_000_000,
		provisional_source_plan_year: null,
		district_levy: null,
		transfers: {
			row: null,
			row_label: null,
			block: "ordinary_expenses",
			slug_en: "grants-and-levies",
			accounts: [],
			total_eur: null,
			check: {
				status: "unverified",
				accounts_sum_eur: null,
				printed_row_eur: null,
				gap_eur: null,
				unreported_count: 0,
			},
			sources: [],
			from_row_line_only: false,
			whole_budget_included: null,
			tax_overview_source: null,
		},
		interest: {
			row: 21,
			row_label: "Zinsen und sonstige Finanzaufwendungen",
			block: "financial",
			slug_en: "interest-paid",
			accounts: [
				{
					unit_slug: "produktbudget-61200",
					unit_code: "6.1.2",
					unit_name: "Allgemeine Finanzwirtschaft",
					row: 21,
					item: "5517000",
					label: "Zinsaufwendungen an Kreditinstitute",
					display_label: "Zinsaufwendungen an Kreditinstitute",
					label_truncated: false,
					cash_effect: null,
					cash_effect_code: null,
					chart_source: null,
					amount_eur: 200_000,
					share_of_taxes: 0.02,
					is_district_levy: false,
					page: 10,
					is_other_units_summary: false,
				},
				{
					unit_slug: "__other-units__",
					unit_code: null,
					unit_name: "",
					row: 21,
					item: "",
					label: "",
					display_label: null,
					label_truncated: false,
					cash_effect: null,
					cash_effect_code: null,
					chart_source: null,
					amount_eur: 708_200,
					share_of_taxes: 0.07082,
					is_district_levy: false,
					page: 0,
					is_other_units_summary: true,
					other_unit_count: otherUnitCount,
					...(otherUnitSingleName ? { other_unit_single_name: otherUnitSingleName } : {}),
				},
			],
			total_eur: 908_200,
			check: {
				status: "exact",
				accounts_sum_eur: 200_000,
				printed_row_eur: 200_000,
				gap_eur: 0,
				unreported_count: 0,
			},
			sources: [{ slug: "produktbudget-61200", code: "6.1.2", name: "Allgemeine Finanzwirtschaft", pages: [10] }],
			from_row_line_only: false,
			whole_budget_included: true,
			tax_overview_source: null,
		},
	});

	// Exact match: single unit owns 708,200 EUR (= 908,200 - 200,000) -> names the unit.
	const exactView = prepareDistrictStateLeviesView({
		levies: makeLeviesPayload(1, "Gremien und Verwaltung"),
		locale: "de",
		fiscalYear: 2026,
		subpageView: "default",
		municipality: "Musterstadt",
	});
	const exactOtherRow = exactView.interest.rows.find((r) => r.id.endsWith("-other-units"));
	assert.ok(
		exactOtherRow.label.includes("Gremien und Verwaltung"),
		`L2: exact residual match must name the single owning unit (got "${exactOtherRow.label}")`,
	);

	// Mismatch: single unit owns only 528,200 EUR while residual is 708,200 EUR (180,000 EUR unattributed)
	// -> backend clears other_unit_count=0 -> renderer must use generic label.
	const gapView = prepareDistrictStateLeviesView({
		levies: makeLeviesPayload(0, undefined),
		locale: "de",
		fiscalYear: 2026,
		subpageView: "default",
		municipality: "Musterstadt",
	});
	const gapOtherRow = gapView.interest.rows.find((r) => r.id.endsWith("-other-units"));
	assert.ok(
		!gapOtherRow.label.includes("Gremien und Verwaltung"),
		`L2: mismatched residual must NOT misattribute 708,200 EUR to Gremien und Verwaltung (got "${gapOtherRow.label}")`,
	);
	assert.equal(
		gapOtherRow.label,
		de.income.levies.interestOtherUnitsGeneric,
		"L2: mismatched residual must fall back to generic label",
	);
});

test("Review 2 L1 (built): held-back wording is uniform across /daten/, /methode/, /, /verlauf/aufgabe/ and year pages on committed fixture-taxes, including 0 tables", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-answers-r2-l1-"));
	const distTaxes = path.join(tmpBase, "dist-taxes");

	try {
		runAstroBuild(taxesApiRoot, distTaxes);
		for (const [locale, dataRoute, methodRoute, expectedZero] of [
			["de", "/daten/", "/methode/", "0 Tabellen zurückgehalten"],
			["en", "/en/data/", "/en/method/", "0 tables held back"],
		]) {
			const dataHtml = await readFile(routeToDistFile(distTaxes, dataRoute), "utf8");
			const methodHtml = await readFile(routeToDistFile(distTaxes, methodRoute), "utf8");
			assert.ok(
				dataHtml.includes(expectedZero),
				`L1 (${locale}): ${dataRoute} must use "${expectedZero}" matching ${methodRoute}`,
			);
			assert.ok(methodHtml.includes(expectedZero), `L1 (${locale}): ${methodRoute} must use "${expectedZero}"`);
		}
		// Collect every "Haushaltsplan YYYY: … zurückgehalten" mention across all DE pages on committed fixture-taxes
		// and verify each plan year has at most one distinct wording.
		const wordingsByYear = new Map();
		for (const route of ["/", "/verlauf/aufgabe/", "/daten/", "/methode/", "/2025/", "/2026/"]) {
			const text = stripTags(await readFile(routeToDistFile(distTaxes, route), "utf8"));
			for (const m of text.matchAll(/Haushaltsplan (\d{4}):\s*([^.,;()]+?zurückgehalten)/g)) {
				const yr = m[1];
				const phrase = m[2].replace(/\s+/g, " ").trim();
				if (!wordingsByYear.has(yr)) wordingsByYear.set(yr, new Set());
				wordingsByYear.get(yr).add(phrase);
			}
		}
		assert.ok(wordingsByYear.size >= 1, "L1: expected held-back mentions on committed fixture-taxes");
		for (const [yr, set] of wordingsByYear) {
			assert.equal(
				set.size,
				1,
				`L1: plan ${yr} must have one uniform held-back wording across all pages (got: ${[...set].join(" | ")})`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 2 L3 (built): accounts card remainder uses neutral label when non-interest items account for the gap", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-answers-r2-l3-"));
	const apiExtra = path.join(tmpBase, "api-extra");
	const distExtra = path.join(tmpBase, "dist-extra");

	try {
		// Annual accounts where result - (income - expenses) does NOT match the accounts' interest rows
		// (e.g. extraordinary result of +300,000 EUR) must NOT falsely label the remainder "dazu Zinsen:" / "plus interest:".
		await cp(taxesApiRoot, apiExtra, { recursive: true });
		const ars = "999990000000";
		const budgetPath = path.join(apiExtra, `v1/budget/${ars}.json`);
		const acc2025Path = path.join(apiExtra, `v1/budget/${ars}/accounts/2025.json`);
		const budget = JSON.parse(await readFile(budgetPath, "utf8"));
		const acc2025 = JSON.parse(await readFile(acc2025Path, "utf8"));
		const y2025 = budget.years.find((y) => y.fiscal_year === 2025);
		// income=20_000_000, expenses=19_000_000, interest=-500_000, extraordinary=+300_000 -> result=+800_000 (diff = -200_000 != -500_000)
		y2025.accounts.totals = {
			fiscal_year: 2025,
			role: "actual",
			income: 20_000_000,
			expenses: 19_000_000,
			result: 800_000,
		};
		const closingIdx = acc2025.columns.findIndex((c) => c.fiscal_year === 2025 && c.role === "actual");
		for (const row of acc2025.result) {
			if (row.feeds === 21) {
				row.amounts[closingIdx] = row.sign === 1 ? 100_000 : 600_000;
			}
		}
		await Promise.all([
			writeFile(budgetPath, JSON.stringify(budget, null, "\t")),
			writeFile(acc2025Path, JSON.stringify(acc2025, null, "\t")),
		]);
		runAstroBuild(apiExtra, distExtra);

		for (const [locale, homeRoute, forbidden, expected] of [
			["de", "/", "dazu Zinsen:", "dazu Zinsen und weitere Posten:"],
			["en", "/en/", "plus interest:", "plus interest and other items:"],
		]) {
			const htmlHome = await readFile(routeToDistFile(distExtra, homeRoute), "utf8");
			const actualCard =
				htmlHome.match(/<article\b[^>]*data-overview-card="actual"[^>]*>([\s\S]*?)<\/article>/i)?.[1] ?? "";
			const remText = stripTags(actualCard.match(/<p\b[^>]*data-card-remainder[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "");
			assert.ok(
				!remText.includes(forbidden),
				`L3 (${locale}): accounts card with non-interest gap must NOT say "${forbidden}" (got "${remText}")`,
			);
			assert.ok(
				remText.includes(expected),
				`L3 (${locale}): accounts card with non-interest gap must say "${expected}" (got "${remText}")`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 1 L2: formatHeldBackDetail and formatSourceHeldBackNote keep detailed wording when only financial tables are held back", () => {
	const doc = {
		plan_year: 2026,
		kind: "budget_plan",
		title: "Haushaltsplan 2026",
		official_url: "https://example.invalid/plan-2026.pdf",
		sha256: "a".repeat(64),
		pages: 100,
		fetched_at: "2026-01-15T10:00:00Z",
		tables: 17,
		held_back: 1,
	};
	const financialOnlySummary = {
		result_count: 0,
		financial_count: 1,
		total_count: 1,
		tables: [
			{
				unit: { slug: "produktbudget-11203", level: "Produktbudget", key: "11203", name: "Wahlen und Statistik" },
				statement: "financial",
				part: 1,
				reason: "check incomplete",
			},
		],
	};

	assert.equal(
		formatHeldBackDetail(2026, 1, "de", doc, financialOnlySummary),
		"Haushaltsplan 2026: 1 Tabelle: 1 Teilfinanzplan zurückgehalten",
	);
	assert.equal(
		formatHeldBackDetail(2026, 1, "en", doc, financialOnlySummary),
		"Budget plan 2026: 1 table: 1 partial financial plan held back",
	);
	assert.equal(
		formatSourceHeldBackNote(doc, 1, "de", financialOnlySummary),
		"Hinweis: Aus diesem Dokument ist 1 Tabelle: 1 Teilfinanzplan zurückgehalten.",
	);
	assert.equal(
		formatSourceHeldBackNote(doc, 1, "en", financialOnlySummary),
		"Note: 1 table: 1 partial financial plan from this document is held back.",
	);
});
