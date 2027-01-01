// Tests for hh-web-flow (rules 1–11 and picture invariants, plus Review 1 M1–M3 & L1–L6):
// - Picture sums to the euro (left = root.income + shortfall, right = root.expenses + surplus, both equal)
// - Order: left by row number (feeds 10, sign 1), right by expenses descending; zeros & nulls omitted from SVG & named in table
// - Mismatch or missing kinds -> no SVG drawn, catalogue sentence says why
// - Rule 1: static build-time SVG complete without script, every band & middle node has <title> (name, exact amount, share)
// - Rule 2 & 4: hover/focus raising, dimming, middle node raises all bands, area detail sentence with own income & general funds (>= 0), table<->band pairing
// - Rule 3: Tab order left-to-right top-to-bottom, focus visible in both themes, Escape clears, touch pointerdown->focusin->click two-tap on area links
// - Rule 5: table below picture with Woher/Where from & Wohin/Where to, caption, scoped headers, rounded+exact amounts, shares, gap/surplus, zero & unreported rows
// - Rule 6: one inline script <= 80 lines, no dependency, no request, no DOM text injection outside tip, static HTML holds all data without script
// - Rule 7: phone (< 48 rem) vertical flow (top->middle->bottom), labels beside wide bars & number keys for narrow bars, >= 11.5 px rendered text at 320 px, CSS rules bound inside @media (max-width: 47.99rem)
// - Rule 8: contrast >= 4.5:1 text & >= 3:1 bands (including hatched shortfall/surplus effective fill contrast) in both themes
// - Rule 9: on /{year}/, /{year}/plan/ and /en/ equivalents only, after LeadCompare and before breakdown, footnote names result
// - Rule 10: held-back mark & plan/table count when source plan held tables back
// - Rule 11: docs/ideas/haushalt-portal.md carries rule for the picture (one middle node, no direct income-to-task band)

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";
import { compile } from "svelte/compiler";
import { render } from "svelte/server";
import { fill } from "web-shared/text";
import { computeFiscalYears } from "../scripts/gen-fixture-years.mjs";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { indexLensTree, resolveYearContext } from "../src/lib/budget.ts";
import { prepareFlowModel, selectFlowView } from "../src/lib/flow.ts";
import { formatEuroExact, formatEuroShort, formatShare } from "../src/lib/format.ts";
import { rowPlainName } from "../src/lib/row-blocks.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { enrichApiDir, enrichKind } from "./helpers/row-meta.mjs";
import { buildSyntheticFlow } from "./helpers/series.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");

async function loadJson(relPath) {
	return JSON.parse(await readFile(path.join(fixtureApiRoot, relPath), "utf8"));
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
	// Recursively compile relative .svelte imports (e.g. AccountsKinds.svelte inside BudgetFlow.svelte).
	for (const match of [...code.matchAll(/from\s+["'](\.[^"']+\.svelte)["']/g)]) {
		const relSpec = match[1];
		const targetPath = path.resolve(path.dirname(filePath), relSpec);
		const targetUrl = await compileSvelteToDataUrl(targetPath, cache);
		code = code
			.replaceAll(`'${relSpec}'`, JSON.stringify(targetUrl))
			.replaceAll(`"${relSpec}"`, JSON.stringify(targetUrl));
	}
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
	const url = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components", filename));
	const mod = await import(url);
	return mod.default;
}

function runAstroBuild(apiDir, outDir) {
	buildSiteToOutDir(apiDir, outDir);
}

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

function oklchToLinearRgb(L, C, hDeg) {
	const h = (hDeg * Math.PI) / 180;
	const a = C * Math.cos(h);
	const b = C * Math.sin(h);
	const l_ = L + 0.3963377774 * a + 0.2158037573 * b;
	const m_ = L - 0.1055613458 * a - 0.0638541728 * b;
	const s_ = L - 0.0894841775 * a - 1.291485548 * b;
	const l = l_ ** 3;
	const m = m_ ** 3;
	const s = s_ ** 3;
	const clamp01 = (v) => Math.min(1, Math.max(0, v));
	return [
		clamp01(+4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s),
		clamp01(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s),
		clamp01(-0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s),
	];
}

function luminance([r, g, b]) {
	return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrastRatioLum(l1, l2) {
	return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}

function contrastRatio(c1, c2) {
	return contrastRatioLum(luminance(c1), luminance(c2));
}

function parseOklchTokens(cssBlock) {
	const tokens = new Map();
	for (const m of cssBlock.matchAll(/(--[a-z0-9-]+)\s*:\s*oklch\(\s*([\d.]+)%?\s+([\d.]+)\s+([\d.]+)\s*\)/gi)) {
		const rawL = Number.parseFloat(m[2]);
		const L = m[0].includes("%") ? rawL / 100 : rawL;
		tokens.set(m[1], oklchToLinearRgb(L, Number.parseFloat(m[3]), Number.parseFloat(m[4])));
	}
	return tokens;
}

/** Extract the body of a @media block matching `mediaPattern` using brace depth. */
function extractMediaBlock(css, mediaPattern) {
	const match = css.match(mediaPattern);
	if (!match || match.index === undefined) return null;
	const openIdx = css.indexOf("{", match.index);
	if (openIdx === -1) return null;
	let depth = 1;
	let i = openIdx + 1;
	while (i < css.length && depth > 0) {
		if (css[i] === "{") depth += 1;
		else if (css[i] === "}") depth -= 1;
		i += 1;
	}
	return {
		fullStart: match.index,
		fullEnd: i,
		body: css.slice(openIdx + 1, i - 1),
	};
}

test("Fixture sums to the euro: left side adds up to root income (+ shortfall), right side to root expenses (+ surplus), both sides equal", async () => {
	const budget = await loadJson("v1/budget/999990000000.json");
	const tree2026 = await loadJson("v1/budget/999990000000/plans/2026/lenses/task.json");
	const index2026 = indexLensTree(tree2026);
	const root2026 = index2026.root;

	for (const [fiscalYear, view] of [
		[2026, "default"],
		[2026, "plan"],
		[2024, "default"],
	]) {
		const ctx = resolveYearContext(budget, fiscalYear, view);
		const rootFig = root2026.figures.find((f) => f.fiscal_year === ctx.column.fiscalYear && f.role === ctx.column.role);
		assert.ok(rootFig, `Missing root figure for ${fiscalYear}/${view}`);

		const flowPayload = await loadJson(`v1/budget/999990000000/flow/${fiscalYear}.json`);
		const d = selectFlowView(flowPayload, view);
		assert.equal(d.available, true, `Expected flow extraction to succeed for ${fiscalYear}/${view}`);
		assert.equal(d.check.status, "ok");

		const leftIncomeSum = d.left_items.reduce((s, item) => s + item.amount_eur, 0);
		const rightAreaSum = d.right_areas.reduce((s, item) => s + item.amount_eur, 0);
		assert.equal(
			leftIncomeSum,
			rootFig.income,
			`${fiscalYear}/${view}: left income kinds must equal root.income to the euro`,
		);
		assert.equal(
			rightAreaSum,
			rootFig.expenses,
			`${fiscalYear}/${view}: right areas must equal root.expenses to the euro`,
		);
		assert.equal(
			leftIncomeSum + d.shortfall_eur,
			d.side_total_eur,
			`${fiscalYear}/${view}: left + shortfall === sideTotal`,
		);
		assert.equal(
			rightAreaSum + d.surplus_eur,
			d.side_total_eur,
			`${fiscalYear}/${view}: right + surplus === sideTotal`,
		);
		assert.equal(d.left_items.length > 0, true);
		assert.equal(d.right_areas.length > 0, true);

		// Left side is ordered largest first with "sonstige Erträge" last (hh-web-totals Req 6).
		const nonOtherLeft = d.left_items.filter((item) => !/sonstige/i.test(item.label));
		for (let i = 1; i < nonOtherLeft.length; i++) {
			assert.ok(
				nonOtherLeft[i].amount_eur <= nonOtherLeft[i - 1].amount_eur,
				`${fiscalYear}/${view}: non-other left bands must be ordered largest first`,
			);
		}
		if (d.left_items.some((item) => /sonstige/i.test(item.label))) {
			assert.match(
				d.left_items[d.left_items.length - 1].label,
				/sonstige/i,
				`${fiscalYear}/${view}: "sonstige Erträge" must stand last`,
			);
		}
		// Right side is ordered strictly by expenses descending.
		for (let i = 1; i < d.right_areas.length; i++) {
			assert.ok(
				d.right_areas[i].amount_eur <= d.right_areas[i - 1].amount_eur,
				`${fiscalYear}/${view}: right areas must be ordered largest first`,
			);
		}
		// General funds for every area is expenses minus own income, never below 0.
		for (const area of d.right_areas) {
			if (area.own_income_eur !== null) {
				assert.equal(area.general_funds_eur, Math.max(0, area.amount_eur - area.own_income_eur));
				assert.ok(area.general_funds_eur >= 0, "generalFunds must never be negative");
			}
		}
	}
});

test("backend getFlow (derived from fixture, L3 & L6): handles shortfall, balanced, zero/null income rows, row ordering, and refuses 1-euro mismatches", async () => {
	const budget = await loadJson("v1/budget/999990000000.json");
	const baseTree = await loadJson("v1/budget/999990000000/plans/2026/lenses/task.json");
	const fy2026 = budget.years.find((y) => y.fiscal_year === 2026);
	const fy2024 = budget.years.find((y) => y.fiscal_year === 2024);
	const planColIdx = baseTree.nodes[0].figures.findIndex((f) => f.fiscal_year === 2026 && f.role === "plan");
	assert.ok(planColIdx >= 0, "Expected 2026 plan column in fixture");

	// 1. Shortfall derived directly from fixture: drop the second income kind (Zuwendungen) so expenses > income,
	//    mark row 3 as 0 and row 8 as null (L6), and reverse kind order to verify sorting by row number.
	const shortfallTree = structuredClone(baseTree);
	const sfRoot = shortfallTree.nodes.find((n) => n.kind === "root");
	const droppedAmount = sfRoot.kinds[1].amounts[planColIdx];
	sfRoot.kinds[1].amounts[planColIdx] = 0;
	sfRoot.figures[planColIdx].income -= droppedAmount;
	const expectedShortfall = sfRoot.figures[planColIdx].expenses - sfRoot.figures[planColIdx].income;
	assert.ok(expectedShortfall > 0, "Dropping fixture row 2 must produce a shortfall");
	sfRoot.kinds.push(
		enrichKind({
			row: 8,
			label: "Aktivierte Eigenleistungen",
			sign: 1,
			feeds: 10,
			amounts: [null, null, null, null],
		}),
	);
	sfRoot.kinds.reverse();

	const sf = buildSyntheticFlow({
		fiscalYear: 2026,
		fyEntry: fy2026,
		taskTreesByPlanYear: { 2026: shortfallTree },
	}).default;
	assert.equal(sf.available, true);
	assert.deepEqual(
		sf.left_items.map((i) => i.row),
		[1, 4, 5, 6, 7],
		"zero and null rows omitted from bands, remaining sorted by amount descending with sonstige Erträge last",
	);
	assert.deepEqual(
		sf.zero_income_items.map((i) => i.label),
		[baseTree.nodes[0].kinds[1].label],
		"zero row kept for table",
	);
	assert.deepEqual(
		sf.unreported_income_items.map((i) => i.label),
		["Aktivierte Eigenleistungen"],
		"L6: null kind amount recorded for table naming",
	);
	assert.equal(sf.shortfall_eur, expectedShortfall);
	assert.equal(sf.surplus_eur, 0);
	assert.equal(sf.side_total_eur, sfRoot.figures[planColIdx].expenses);
	// Unassigned in fixture has ownIncome > expenses -> generalFunds clamped to 0.
	const unassigned = sf.right_areas.find((a) => a.id === "unassigned");
	assert.equal(unassigned.general_funds_eur, 0);

	// 2. Balanced case derived from fixture: subtract exact surplus from row 1 so income === expenses.
	const balancedTree = structuredClone(baseTree);
	const balRoot = balancedTree.nodes.find((n) => n.kind === "root");
	const fixtureSurplus = balRoot.figures[planColIdx].income - balRoot.figures[planColIdx].expenses;
	balRoot.kinds[0].amounts[planColIdx] -= fixtureSurplus;
	balRoot.figures[planColIdx].income -= fixtureSurplus;
	const bal = buildSyntheticFlow({
		fiscalYear: 2026,
		fyEntry: fy2026,
		taskTreesByPlanYear: { 2026: balancedTree },
	}).default;
	assert.equal(bal.available, true);
	assert.equal(bal.shortfall_eur, 0);
	assert.equal(bal.surplus_eur, 0);
	assert.equal(bal.side_total_eur, balRoot.figures[planColIdx].expenses);

	// 3. Mismatch on left by 1 euro -> refused.
	const badLeftTree = structuredClone(baseTree);
	badLeftTree.nodes.find((n) => n.kind === "root").kinds[0].amounts[planColIdx] += 1;
	const resBadLeft = buildSyntheticFlow({
		fiscalYear: 2026,
		fyEntry: fy2026,
		taskTreesByPlanYear: { 2026: badLeftTree },
	}).default;
	assert.equal(resBadLeft.available, false);
	assert.equal(resBadLeft.check.status, "mismatch");

	// 4. Mismatch on right by 1 euro -> refused.
	const badRightTree = structuredClone(baseTree);
	badRightTree.nodes.find((n) => n.id === "area-1").figures[planColIdx].expenses -= 1;
	const resBadRight = buildSyntheticFlow({
		fiscalYear: 2026,
		fyEntry: fy2026,
		taskTreesByPlanYear: { 2026: badRightTree },
	}).default;
	assert.equal(resBadRight.available, false);
	assert.equal(resBadRight.check.status, "mismatch");

	// 5. Review 3 L2: a column whose income kinds are all null (unprinted) returns "no_kinds", never "mismatch".
	const allNullTree = structuredClone(baseTree);
	const allNullRoot = allNullTree.nodes.find((n) => n.kind === "root");
	for (const k of allNullRoot.kinds) k.amounts[0] = null;
	const resAllNull = buildSyntheticFlow({
		fiscalYear: 2024,
		fyEntry: fy2024,
		taskTreesByPlanYear: { 2026: allNullTree },
	}).default;
	assert.equal(resAllNull.available, false);
	assert.equal(
		resAllNull.check.status,
		"no_kinds",
		`L2: all-null kinds column must yield no_kinds, got ${resAllNull.check.status}`,
	);
});

test("BudgetFlow SSR (Rules 1, 2, 3, 4, 5, 7, 8 & Review 1 M3, L2, L4, L5, L6): titles, area detail sentences, tab order, table, mobile labels & font size, bound media query, hatched contrast", async () => {
	const budget = await loadJson("v1/budget/999990000000.json");
	const tree2026 = await loadJson("v1/budget/999990000000/plans/2026/lenses/task.json");
	const flow2026 = await loadJson("v1/budget/999990000000/flow/2026.json");
	const index2026 = indexLensTree(tree2026);
	const ctx = resolveYearContext(budget, 2026, "default");
	const modelDe = prepareFlowModel(flow2026.default, index2026, ctx, 2026, 1, "de");
	const modelEn = prepareFlowModel(flow2026.default, index2026, ctx, 2026, 1, "en");

	assert.equal(modelDe.available, true);
	assert.equal(modelEn.available, true);

	// L5: assert exact area box sentences on the real fixture model (catches swapping ownIncomeShort and generalFundsShort).
	const area2Node = index2026.byId.get("area-2");
	const area2Fig = area2Node.figures.find((f) => f.fiscal_year === 2026 && f.role === "plan");
	const sideTotal = Math.max(
		index2026.root.figures.find((f) => f.fiscal_year === 2026 && f.role === "plan").income,
		index2026.root.figures.find((f) => f.fiscal_year === 2026 && f.role === "plan").expenses,
	);
	const area2ShareDe = formatShare(area2Fig.expenses / sideTotal, "de");
	const area2ShareEn = formatShare(area2Fig.expenses / sideTotal, "en");
	const area2General = Math.max(0, area2Fig.expenses - area2Fig.income);
	assert.equal(
		modelDe.rightBands.find((b) => b.id === "area-2").detailText,
		fill(de.flow.detailAreaPartial, {
			label: area2Node.label,
			expensesShort: formatEuroShort(area2Fig.expenses, "de"),
			share: area2ShareDe,
			ownIncomeShort: formatEuroShort(area2Fig.income, "de"),
			generalFundsShort: formatEuroShort(area2General, "de"),
		}),
		"L5: German area detail sentence must pair own income and general funds in order",
	);
	assert.equal(
		modelEn.rightBands.find((b) => b.id === "area-2").detailText,
		fill(en.flow.detailAreaPartial, {
			label: area2Node.label,
			expensesShort: formatEuroShort(area2Fig.expenses, "en"),
			share: area2ShareEn,
			ownIncomeShort: formatEuroShort(area2Fig.income, "en"),
			generalFundsShort: formatEuroShort(area2General, "en"),
		}),
		"L5: English area detail sentence must pair own income and general funds in order",
	);
	// Unassigned has ownIncome > expenses -> covered sentence with 0 € general funds.
	// Single-child unassigned shows its child's name with "(im Plan ohne Zuordnung)".
	const unNode = index2026.byId.get("unassigned");
	const unFig = unNode.figures.find((f) => f.fiscal_year === 2026 && f.role === "plan");
	const unChild = index2026.childrenByParent.get("unassigned")?.[0];
	const unDisplayLabel = unChild ? `${unChild.label} (${de.lensView.unassignedSingleNote})` : unNode.label;
	assert.equal(
		modelDe.rightBands.find((b) => b.id === "unassigned").detailText,
		fill(de.flow.detailAreaCovered, {
			label: unDisplayLabel,
			expensesShort: formatEuroShort(unFig.expenses, "de"),
			share: formatShare(unFig.expenses / sideTotal, "de"),
			ownIncomeShort: formatEuroShort(unFig.income, "de"),
			generalFundsShort: formatEuroShort(0, "de"),
		}),
		"L5: area with ownIncome >= expenses uses covered sentence with 0 € general funds",
	);

	const BudgetFlow = await loadSvelteComponent("BudgetFlow.svelte");
	const { body, head } = render(BudgetFlow, { props: { model: modelDe } });

	// Rule 1: desktop & mobile SVGs rendered statically at build time.
	const deskMatch = body.match(/<svg\b[^>]*data-flow-svg="desktop"[^>]*>([\s\S]*?)<\/svg>/i);
	const mobMatch = body.match(/<svg\b[^>]*data-flow-svg="mobile"[^>]*>([\s\S]*?)<\/svg>/i);
	assert.ok(deskMatch, "Desktop SVG must render at build time");
	assert.ok(mobMatch, "Mobile SVG must render at build time");

	// Rule 1: every band and middle node carries <title> with name, exact amount and share.
	const deskSvg = deskMatch[1];
	const interactiveEls = [...deskSvg.matchAll(/<(?:g|a)\b([^>]*data-flow-(?:band|node)[^>]*)>([\s\S]*?)<\/(?:g|a)>/gi)];
	const expectedIds = [...modelDe.leftBands.map((b) => b.id), "middle", ...modelDe.rightBands.map((b) => b.id)];
	assert.equal(interactiveEls.length, expectedIds.length, "Every left band, middle node, and right band rendered");

	// Rule 3: Tab order is strictly left-to-right, top-to-bottom.
	const actualOrder = interactiveEls.map((m) => m[1].match(/\bdata-flow-id="([^"]+)"/)?.[1]);
	assert.deepEqual(actualOrder, expectedIds, "Rule 3: Tab order must be left bands -> middle node -> right bands");

	for (const m of interactiveEls) {
		const isLink = m[0].startsWith("<a");
		const attrs = m[1];
		const inner = m[2];
		if (isLink) {
			assert.match(attrs, /\btabindex="0"/, "Linked flow band <a> must carry tabindex='0'");
			assert.match(attrs, /\baria-label="/, "Linked flow band <a> must carry aria-label");
		} else {
			assert.doesNotMatch(attrs, /\btabindex=/, "Non-linked <g> must not carry tabindex (hh-web-terms Req 2)");
			assert.doesNotMatch(
				attrs,
				/\baria-label=/,
				"Non-linked <g> without a role must not carry aria-label (hh-web-terms Req 2)",
			);
		}
		const titleMatch = inner.match(/<title\b[^>]*>([\s\S]*?)<\/title>/i);
		assert.ok(titleMatch, "Rule 1: Every band and node must have a <title>");
		assert.match(titleMatch[1], /€/, "Rule 1: <title> must hold exact euro amount");
		assert.match(titleMatch[1], /%/, "Rule 1: <title> must hold share of its side");
	}

	// Proportional band widths AND middle bar on ONE scale across the picture (Review 2 L1).
	// Derive scale from the bands themselves (never from the middle bar), then verify every band
	// AND the middle expenses bar follow that single scale. When there is a surplus (income > expenses),
	// the middle expenses bar height must equal rootExpenses * scale (NOT sideTotal * scale), and a
	// separate hatched surplus segment closes the remaining height on the middle column.
	const allBands = [...modelDe.leftBands, ...modelDe.rightBands];
	const bandHeights = allBands.map((band) => {
		const barRe = new RegExp(
			`data-flow-id="${band.id}"[^>]*>[\\s\\S]*?<rect\\b[^>]*class="flow-bar[^"]*"[^>]*\\bheight="([\\d.]+)"`,
			"i",
		);
		const m = deskSvg.match(barRe);
		assert.ok(m, `Desktop bar height missing for ${band.id}`);
		return { band, actualH: Number.parseFloat(m[1]) };
	});
	const refBand = bandHeights.reduce((best, cur) => (cur.band.amount > best.band.amount ? cur : best));
	const deskScale = refBand.actualH / refBand.band.amount;
	for (const { band, actualH } of bandHeights) {
		const expectedH = band.amount * deskScale;
		assert.ok(
			Math.abs(actualH - expectedH) <= 0.15,
			`Desktop band ${band.id}: height ${actualH} not proportional to amount (expected ${expectedH.toFixed(2)})`,
		);
	}
	const deskMidHMatch = deskSvg.match(/<rect\b[^>]*class="flow-middle-bar[^"]*"[^>]*\bheight="([\d.]+)"/i);
	assert.ok(deskMidHMatch, "Desktop middle bar height missing");
	const actualMidH = Number.parseFloat(deskMidHMatch[1]);
	const expectedMidH = modelDe.middle.amount * deskScale;
	assert.ok(
		Math.abs(actualMidH - expectedMidH) <= 0.2,
		`L1: Desktop middle bar height ${actualMidH} must match rootExpenses * scale (${expectedMidH.toFixed(2)}), not sideTotal`,
	);
	assert.match(
		deskSvg,
		/<rect\b[^>]*class="flow-middle-surplus[^"]*"[^>]*\bheight="([\d.]+)"/i,
		"L1: Desktop middle column must render a distinct surplus pass-through segment when income > expenses",
	);

	// Review 2 L2: desktop SVG labels must remain readable (>= 12 px) even just above the 48 rem breakpoint
	// (768 px viewport -> ~696 px inner SVG width after 2rem .wrap gutter and 2.5rem figure padding).
	const deskVbMatch = deskMatch[0].match(/viewBox="0 0 ([\d.]+) ([\d.]+)"/i);
	assert.ok(deskVbMatch, "Desktop SVG viewBox missing");
	const deskVbW = Number.parseFloat(deskVbMatch[1]);
	const deskRenderScaleAt48Rem = 696 / deskVbW;
	for (const cls of ["flow-lbl", "flow-lbl-amt", "col-hdr", "mid-lbl", "mid-amt"]) {
		const sizeMatch = head.match(new RegExp(`\\.${cls}[^{]*\\{[^}]*font-size\\s*:\\s*([\\d.]+)px`, "s"));
		assert.ok(sizeMatch, `L2: missing font-size rule for .${cls}`);
		const renderedPx = Number.parseFloat(sizeMatch[1]) * deskRenderScaleAt48Rem;
		assert.ok(
			renderedPx >= 12.0,
			`L2: .${cls} renders at ${renderedPx.toFixed(1)}px at the 48rem breakpoint (must be >= 12px)`,
		);
	}

	// Rule 7 & Review 1 M3: mobile SVG shows readable labels beside wide bars, number keys for narrow bars,
	// no overlaps, and rendered font size >= 12 px at a 320 px screen (~260 px SVG width).
	const mobVbMatch = mobMatch[0].match(/viewBox="0 0 ([\d.]+) ([\d.]+)"/i);
	assert.ok(mobVbMatch, "Mobile SVG viewBox missing");
	const mobVbW = Number.parseFloat(mobVbMatch[1]);
	assert.ok(mobVbW <= 320, `Mobile viewBox width ${mobVbW} must be <= 320`);
	const mobSvg = mobMatch[1];
	const mobRenderScaleAt320 = 260 / mobVbW;

	// Review 2 L1 & Review 3 M1 on mobile: vertical bars beside right-hand labels, middle bar on the same scale.
	const mobBandHeights = allBands.map((band) => {
		const barRe = new RegExp(
			`data-flow-id="${band.id}"[^>]*>[\\s\\S]*?<rect\\b[^>]*class="flow-bar[^"]*"[^>]*\\bheight="([\\d.]+)"`,
			"i",
		);
		const m = mobSvg.match(barRe);
		assert.ok(m, `Mobile bar height missing for ${band.id}`);
		return { band, actualH: Number.parseFloat(m[1]) };
	});
	const mobRef = mobBandHeights.reduce((best, cur) => (cur.band.amount > best.band.amount ? cur : best));
	const mobScale = mobRef.actualH / mobRef.band.amount;
	for (const { band, actualH } of mobBandHeights) {
		const expectedH = band.amount * mobScale;
		assert.ok(
			Math.abs(actualH - expectedH) <= 0.2,
			`Mobile band ${band.id}: height ${actualH} not proportional to amount (expected ${expectedH.toFixed(2)})`,
		);
	}
	const mobMidWMatch = mobSvg.match(/<rect\b[^>]*class="flow-middle-bar[^"]*"[^>]*\bwidth="([\d.]+)"/i);
	assert.ok(mobMidWMatch, "L1: Mobile middle expenses bar missing");
	const actualMobMidW = Number.parseFloat(mobMidWMatch[1]);
	const expectedMobMidW = modelDe.middle.amount * mobScale;
	assert.ok(
		Math.abs(actualMobMidW - expectedMobMidW) <= 0.25,
		`L1: Mobile middle bar width ${actualMobMidW} must match rootExpenses * scale (${expectedMobMidW.toFixed(2)})`,
	);

	// Wide bars (e.g. Steuern 60%, Schule und Kultur 48.8%, Innere Verwaltung 34.1%) must carry direct text labels beside the bars.
	assert.match(
		mobSvg,
		/data-flow-id="inc-1"[^>]*>[\s\S]*?<text\b[^>]*class="mob-lbl[^"]*"[^>]*>[\s\S]*Steuern/,
		"M1/M3: wide top bar (Steuern) must show its label directly beside the bar in mobile SVG",
	);
	assert.match(
		mobSvg,
		/data-flow-id="area-2"[^>]*>[\s\S]*?<text\b[^>]*class="mob-lbl[^"]*"[^>]*>[\s\S]*Schule/,
		"M1/M3: wide bottom bar (Schule und Kultur) must show its label directly beside the bar in mobile SVG",
	);
	// Narrow unlinked bars (e.g. Sonstige ordentliche Erträge 0.5% without href, Überschuss 2.4%) fall back to plain number keys in the mobile SVG.
	assert.match(
		mobSvg,
		/data-flow-id="inc-7"[^>]*>[\s\S]*?<text\b[^>]*class="mob-key tnum[^"]*"[^>]*>\s*6\s*<\/text>/,
		"M1/M3: narrow unlinked bar must fall back to its plain number key in mobile SVG",
	);
	assert.match(
		mobSvg,
		/data-flow-id="surplus"[^>]*>[\s\S]*?<text\b[^>]*class="mob-key tnum[^"]*"[^>]*>\s*10\s*<\/text>/,
		"M1/M3: unlinked narrow surplus bar must fall back to plain number key in mobile SVG",
	);

	// Check rendered font sizes of mobile SVG text classes at a 320 px viewport (~260 px inner SVG width).
	for (const cls of ["mob-lbl", "mob-key", "mob-mid-lbl", "mob-mid-amt"]) {
		const sizeMatch = head.match(new RegExp(`\\.${cls}[^{]*\\{[^}]*font-size\\s*:\\s*([\\d.]+)px`, "s"));
		assert.ok(sizeMatch, `M3: missing font-size rule for .${cls}`);
		const renderedPx = Number.parseFloat(sizeMatch[1]) * mobRenderScaleAt320;
		assert.ok(
			renderedPx >= 12.0,
			`M3: .${cls} renders at ${renderedPx.toFixed(1)}px on a 320px phone (must be >= 12px)`,
		);
	}

	// Footnote names result with its word (Überschuss/Fehlbetrag/ausgeglichen) and links to the bridge (hh-web-totals Req 6).
	assert.match(
		modelDe.footnote.beforeResult,
		/(?:Überschuss|Fehlbetrag|ausgeglichen)/,
		"Footnote beforeResult must name result word",
	);
	assert.equal(modelDe.footnote.bridgeHref, "#ueberleitung", "Footnote must link to #ueberleitung");
	assert.ok(modelDe.footnote.bridgeLinkLabel.length > 0, "Footnote must carry bridge link label");

	// Rule 5 + hh-web-order Req 3: below the picture sits exactly one closed <details> holding
	// one full statement-by-kind table (caption, scoped headers, exact sr-only amounts, CSV link).
	const taxExactDe = formatEuroExact(tree2026.nodes[0].kinds[0].amounts[2], "de");
	const detailsMatches = [...body.matchAll(/<details\b([^>]*data-flow-table-details[^>]*)>([\s\S]*?)<\/details>/gi)];
	assert.equal(detailsMatches.length, 1, "hh-web-order Req 3: exactly one <details> below flow picture");
	assert.doesNotMatch(detailsMatches[0][1], /\bopen\b/i, "hh-web-order Req 3: flow table <details> must start closed");
	assert.ok(
		body.indexOf("data-flow-table-details") > body.indexOf('data-flow-svg="desktop"'),
		"Statement table fold must stand below picture",
	);
	const tablesInFold = [...detailsMatches[0][2].matchAll(/<table\b[^>]*>([\s\S]*?)<\/table>/gi)];
	assert.equal(tablesInFold.length, 1, "hh-web-order Req 3: exactly one <table> inside flow fold");
	assert.match(detailsMatches[0][2], /<caption\b[^>]*>[\s\S]+?<\/caption>/);
	assert.match(detailsMatches[0][2], /<th\b[^>]*scope="col"/);
	assert.match(detailsMatches[0][2], /<th\b[^>]*scope="row"/);
	assert.match(detailsMatches[0][2], /class="ak-csv-link[^"]*"[^>]*download="/, "CSV download link inside fold");
	assert.ok(
		detailsMatches[0][2].includes(`title="${taxExactDe}"`) &&
			detailsMatches[0][2].includes(`<span class="sr-only">${taxExactDe}</span>`),
		"Rule 5: rounded/plain amount carries exact euro amount in title and sr-only",
	);

	// Rule 7 & Review 1 L2: desktop/mobile SVG switch rules MUST live strictly inside @media (max-width: 47.99rem),
	// and outside the media query .flow-svg-mobile must stay display:none.
	const phoneMedia = extractMediaBlock(head, /@media\s*\(\s*max-width\s*:\s*47\.99rem\s*\)/);
	assert.ok(phoneMedia, "Rule 7 / L2: missing @media (max-width: 47.99rem) block");
	assert.match(
		phoneMedia.body,
		/\.flow-svg-desktop[^{]*\{[^}]*display\s*:\s*none/s,
		"L2: .flow-svg-desktop display:none must live inside @media (max-width: 47.99rem)",
	);
	assert.match(
		phoneMedia.body,
		/\.flow-svg-mobile[^{]*\{[^}]*display\s*:\s*block/s,
		"L2: .flow-svg-mobile display:block must live inside @media (max-width: 47.99rem)",
	);
	const outsidePhoneCss = head.slice(0, phoneMedia.fullStart) + head.slice(phoneMedia.fullEnd);
	assert.match(
		outsidePhoneCss,
		/\.flow-svg-mobile[^{]*\{[^}]*display\s*:\s*none/s,
		"L2: .flow-svg-mobile must default to display:none outside phone media query",
	);
	assert.doesNotMatch(
		outsidePhoneCss,
		/\.flow-svg-mobile[^{]*\{[^}]*display\s*:\s*block/s,
		"L2: .flow-svg-mobile must not be display:block outside phone media query",
	);

	// Rule 8 & Review 1 L4: verify solid band tokens, text tokens, AND effective hatched fill contrast (>= 3:1) in both themes.
	const tokensCss = await readFile(path.join(pkgRoot, "../_shared/src/styles/arbo/tokens.css"), "utf8");
	const chartColoursCss = await readFile(path.join(pkgRoot, "src/styles/chart-colours.css"), "utf8");
	const chartDarkIdx = chartColoursCss.indexOf('[data-theme$="dark"]');
	const chartLightTok = parseOklchTokens(chartColoursCss.slice(0, chartDarkIdx));
	const chartDarkTok = parseOklchTokens(chartColoursCss.slice(chartDarkIdx));
	const lightIdx = tokensCss.indexOf('[data-theme$="light"]');
	const mediaDarkIdx = tokensCss.indexOf("@media (prefers-color-scheme: dark)");
	const darkIdx = tokensCss.indexOf('[data-theme$="dark"]');
	const sharedIdx = tokensCss.indexOf("[data-theme] {");
	const lightTok = new Map([...parseOklchTokens(tokensCss.slice(lightIdx, mediaDarkIdx)), ...chartLightTok]);
	const darkTok = new Map([...parseOklchTokens(tokensCss.slice(darkIdx, sharedIdx)), ...chartDarkTok]);

	// Read actual hatch pattern geometry (tile width & stripe stroke-width) and token classes from rendered SVG/CSS.
	const sfPatMatch = deskSvg.match(/<pattern\b[^>]*flow-hatch-shortfall[^>]*width="([\d.]+)"/i);
	const spPatMatch = deskSvg.match(/<pattern\b[^>]*flow-hatch-surplus[^>]*width="([\d.]+)"/i);
	assert.ok(sfPatMatch && spPatMatch, "Rule 8 / L4: shortfall and surplus hatch patterns must exist");
	const sfTileW = Number.parseFloat(sfPatMatch[1]);
	const spTileW = Number.parseFloat(spPatMatch[1]);
	const sfBgTok = head.match(/\.pat-shortfall-bg[^{]*\{[^}]*fill\s*:\s*var\((--[a-z0-9-]+)\)/s)?.[1];
	const sfLineTok = head.match(/\.pat-shortfall-line[^{]*\{[^}]*stroke\s*:\s*var\((--[a-z0-9-]+)\)/s)?.[1];
	const sfLineW = Number.parseFloat(
		head.match(/\.pat-shortfall-line[^{]*\{[^}]*stroke-width\s*:\s*([\d.]+)/s)?.[1] ?? "0",
	);
	const spBgTok = head.match(/\.pat-surplus-bg[^{]*\{[^}]*fill\s*:\s*var\((--[a-z0-9-]+)\)/s)?.[1];
	const spLineTok = head.match(/\.pat-surplus-line[^{]*\{[^}]*stroke\s*:\s*var\((--[a-z0-9-]+)\)/s)?.[1];
	const spLineW = Number.parseFloat(
		head.match(/\.pat-surplus-line[^{]*\{[^}]*stroke-width\s*:\s*([\d.]+)/s)?.[1] ?? "0",
	);
	assert.ok(sfBgTok && sfLineTok && sfLineW > 0, "L4: shortfall hatch CSS tokens/width missing");
	assert.ok(spBgTok && spLineTok && spLineW > 0, "L4: surplus hatch CSS tokens/width missing");
	const resolveAlias = (name) => {
		if (name === "--surface") return "--arbo-surface";
		if (name === "--hh-held-back") return "--arbo-warning-text";
		if (name === "--hh-income") return "--arbo-chart-8";
		if (name === "--hh-whole") return "--arbo-cat-slate";
		return name;
	};

	// hh-web-colours Req 5: income uses --hh-income, middle node uses --hh-whole, task bands use their area slots.
	const legIncTok = head.match(/\.leg-income[^{]*\{[^}]*background\s*:\s*var\((--[a-z0-9-]+)\)/s)?.[1];
	const legExpTok = head.match(/\.leg-expense[^{]*\{[^}]*background\s*:\s*var\((--[a-z0-9-]+)\)/s)?.[1];
	const midBarTok = head.match(/\.flow-middle-bar[^{]*\{[^}]*fill\s*:\s*var\((--[a-z0-9-]+)\)/s)?.[1];
	const midBoxTok = head.match(/\.flow-middle-box[^{]*\{[^}]*stroke\s*:\s*var\((--[a-z0-9-]+)\)/s)?.[1];
	assert.equal(legIncTok, "--hh-income", "income legend swatch must use --hh-income");
	assert.equal(legExpTok, "--hh-whole", "by-kind expenses legend swatch must use --hh-whole");
	assert.equal(midBarTok, "--hh-whole", `.flow-middle-bar fill must use --hh-whole, got ${midBarTok}`);
	assert.equal(midBoxTok, "--hh-whole", `.flow-middle-box stroke must use --hh-whole, got ${midBoxTok}`);
	assert.match(body, /class="leg-swatch leg-expense-tasks/, "task flow legend must mark task-coloured expenses");
	assert.ok(
		body.includes("Ausgaben in den Farben der Aufgaben"),
		"task flow legend must say Ausgaben in den Farben der Aufgaben",
	);

	for (const [themeName, tok] of [
		["light", lightTok],
		["dark", darkTok],
	]) {
		for (const bandToken of ["--arbo-chart-8", "--arbo-cat-slate", "--arbo-warning-text"]) {
			for (const ground of ["--arbo-bg", "--arbo-surface"]) {
				const ratio = contrastRatio(tok.get(bandToken), tok.get(ground));
				assert.ok(ratio >= 3.0, `Rule 8 (${themeName}): ${bandToken} vs ${ground} = ${ratio.toFixed(2)}:1 < 3:1`);
			}
		}
		for (const textToken of ["--arbo-text", "--arbo-text-muted", "--arbo-warning-text", "--arbo-primary"]) {
			for (const ground of ["--arbo-bg", "--arbo-surface", "--arbo-surface-2"]) {
				const ratio = contrastRatio(tok.get(textToken), tok.get(ground));
				assert.ok(ratio >= 4.5, `Rule 8 (${themeName}): ${textToken} vs ${ground} = ${ratio.toFixed(2)}:1 < 4.5:1`);
			}
		}
		// L4: check hatched shortfall & surplus area-weighted luminance contrast against bg & surface AND stripe contrast.
		for (const [label, bgTok, lineTok, tileW, lineW] of [
			["shortfall hatch", resolveAlias(sfBgTok), resolveAlias(sfLineTok), sfTileW, sfLineW],
			["surplus hatch", resolveAlias(spBgTok), resolveAlias(spLineTok), spTileW, spLineW],
		]) {
			const bgC = tok.get(bgTok);
			const lineC = tok.get(lineTok);
			assert.ok(bgC && lineC, `L4 (${themeName}): missing token for ${label} (${bgTok}, ${lineTok})`);
			const stripeContrast = contrastRatio(bgC, lineC);
			assert.ok(
				stripeContrast >= 3.0,
				`L4 (${themeName}): ${label} stripe contrast ${stripeContrast.toFixed(2)}:1 must be >= 3:1`,
			);
			const stripeFrac = Math.min(1, lineW / tileW);
			const effLum = (1 - stripeFrac) * luminance(bgC) + stripeFrac * luminance(lineC);
			for (const ground of ["--arbo-bg", "--arbo-surface"]) {
				const effRatio = contrastRatioLum(effLum, luminance(tok.get(ground)));
				assert.ok(
					effRatio >= 3.0,
					`L4 (${themeName}): ${label} effective fill vs ${ground} = ${effRatio.toFixed(2)}:1 < 3:1`,
				);
			}
		}
	}

	// Rule 2 & 3 / Review 2 L3: assert actual dimming CSS and visible focus ring rules + token contrast in both themes.
	const dimRuleMatch = head.match(/\.flow-wrap\.has-active[^{]*\.flow-band[^{]*:not\(\.is-active\)[^{]*\{([^}]*)\}/s);
	assert.ok(dimRuleMatch, "Rule 2 / L3: missing CSS rule dimming non-active bands when .flow-wrap.has-active is set");
	const dimOpacity = Number.parseFloat(dimRuleMatch[1].match(/opacity\s*:\s*([\d.]+)/)?.[1] ?? "NaN");
	assert.ok(
		Number.isFinite(dimOpacity) && dimOpacity > 0 && dimOpacity < 0.5,
		`Rule 2 / L3: dimmed band opacity must be in (0, 0.5), got ${dimOpacity}`,
	);
	const activeRuleMatch = head.match(/\.flow-wrap\.has-active[^{]*\.flow-band[^{:(]*\.is-active[^{]*\{([^}]*)\}/s);
	assert.ok(activeRuleMatch, "Rule 2 / L3: missing CSS rule keeping active band opaque");
	assert.equal(
		Number.parseFloat(activeRuleMatch[1].match(/opacity\s*:\s*([\d.]+)/)?.[1] ?? "NaN"),
		1,
		"Rule 2 / L3: active band opacity must be 1",
	);

	const themeCss = await readFile(path.join(pkgRoot, "../_shared/src/styles/theme.css"), "utf8");
	const focusWidthPx = Number.parseFloat(tokensCss.match(/--arbo-focus-width\s*:\s*([\d.]+)px/)?.[1] ?? "0");
	assert.ok(focusWidthPx >= 2, `Rule 3 / L3: --arbo-focus-width must be >= 2px, got ${focusWidthPx}`);
	assert.match(themeCss, /--focus\s*:\s*var\(--arbo-focus\)/, "Rule 3 / L3: --focus must alias --arbo-focus");
	// hh-web-terms Req 2: only linked <a> bands are focusable (.flow-band:focus-visible); non-linked <g> (.flow-node) is not focusable.
	for (const sel of [/\.flow-band[^{]*:focus-visible[^{]*\{([^}]*)\}/s]) {
		const fm = head.match(sel);
		assert.ok(fm, `Rule 3 / L3: missing :focus-visible rule matching ${sel}`);
		assert.match(
			fm[1],
			/outline\s*:\s*var\(--arbo-focus-width\)\s+solid\s+var\(--focus\)/,
			"Rule 3 / L3: :focus-visible must draw a visible solid outline using --arbo-focus-width and --focus",
		);
		assert.doesNotMatch(fm[1], /outline\s*:\s*(?:none|0)\b/, "Rule 3 / L3: :focus-visible must not hide outline");
	}
	for (const [themeName, tok] of [
		["light", lightTok],
		["dark", darkTok],
	]) {
		for (const ground of ["--arbo-bg", "--arbo-surface"]) {
			const ratio = contrastRatio(tok.get("--arbo-focus"), tok.get(ground));
			assert.ok(ratio >= 3.0, `Rule 3 / L3 (${themeName}): --arbo-focus vs ${ground} = ${ratio.toFixed(2)}:1 < 3:1`);
		}
	}

	// L6: SSR with a null-amount kind names it in the statement table as "nicht ausgewiesen" / "not reported" (never 0 €).
	const nullKindTree = structuredClone(tree2026);
	nullKindTree.nodes
		.find((n) => n.kind === "root")
		.kinds.push(
			enrichKind({
				row: 8,
				label: "Aktivierte Eigenleistungen",
				sign: 1,
				feeds: 10,
				amounts: [null, null, null, null],
			}),
		);
	const nullFlow = buildSyntheticFlow({
		fiscalYear: 2026,
		fyEntry: budget.years.find((y) => y.fiscal_year === 2026),
		taskTreesByPlanYear: { 2026: nullKindTree },
	});
	const modelWithNullDe = prepareFlowModel(nullFlow.default, indexLensTree(nullKindTree), ctx, 2026, 1, "de");
	const { body: nullBody } = render(BudgetFlow, { props: { model: modelWithNullDe } });
	assert.match(
		nullBody,
		/<tr\b[^>]*>[\s\S]*Aktivierte Eigenleistungen[\s\S]*nicht ausgewiesen/,
		"L6: null-amount kind must be named in table as nicht ausgewiesen",
	);

	// English render uses English headings/labels and marks German API labels lang="de".
	const { body: enBody } = render(BudgetFlow, { props: { model: modelEn } });
	assert.match(enBody, new RegExp(`<summary\\b[^>]*>${en.flow.tableSummary}<\\/summary>`));
	assert.match(enBody, /<caption\b[^>]*>[\s\S]*2026[\s\S]*<\/caption>/);
	assert.match(enBody, /Operating expenses 2026/);
	assert.match(enBody, /lang="de"[^>]*>Steuern und ähnliche Abgaben</);
});

test("Review 3 M1: phone layout labels every >= 5% band beside its bar on a realistic 7+7 multi-band budget", async () => {
	const budget = await loadJson("v1/budget/999990000000.json");
	const tree = await loadJson("v1/budget/999990000000/plans/2026/lenses/task.json");
	const ctx = resolveYearContext(budget, 2026, "default");
	const ci = tree.nodes[0].figures.findIndex((f) => f.fiscal_year === 2026 && f.role === "plan");
	const root = tree.nodes.find((n) => n.kind === "root");
	const totalExp = root.figures[ci].expenses;

	// Build a realistic 7-left (6 income kinds + shortfall) and 7-right (7 task areas) distribution derived
	// arithmetically from the fixture's total expenses so no non-fixture monetary figures are hardcoded.
	const incSpec = [
		[1, "Steuern und ähnliche Abgaben", 0.4106],
		[2, "Zuwendungen und allgemeine Umlagen", 0.3524],
		[3, "sonstige Transfererträge", 0],
		[4, "öffentlich-rechtliche Leistungsentgelte", 0.0647],
		[5, "privatrechtliche Leistungsentgelte", 0.0875],
		[6, "Kostenerstattungen und Kostenumlagen", 0.0017],
		[7, "sonstige Erträge", 0.0271],
		[8, "aktivierte Eigenleistungen", 0],
		[9, "Bestandsveränderungen", 0],
	];
	const incRows = incSpec.map(([row, label, share]) =>
		enrichKind({
			row,
			label,
			sign: 1,
			feeds: 10,
			amounts: [null, null, Math.round(totalExp * share), null],
		}),
	);
	const incSum = incRows.reduce((s, r) => s + r.amounts[ci], 0);
	assert.ok(totalExp > incSum && (totalExp - incSum) / totalExp >= 0.05, "Derived shortfall must be >= 5%");

	const areaShares = [
		["Soziales und Jugend", 0.2479],
		["Zentrale Verwaltung", 0.2377],
		["Gestaltung der Umwelt", 0.2014],
		["Zentrale Finanzleistungen", 0.1523],
		["Schule und Kultur", 0.1043],
		["Nicht zugeordnet", 0.0284],
	];
	let areaAcc = 0;
	const areaRows = areaShares.map(([label, share]) => {
		const exp = Math.round(totalExp * share);
		areaAcc += exp;
		return [label, exp];
	});
	areaRows.push(["Gesundheit und Sport", totalExp - areaAcc]);

	root.kinds = incRows;
	root.figures[ci] = { ...root.figures[ci], income: incSum, expenses: totalExp };
	const tmpl = tree.nodes.find((n) => n.parent === root.id);
	tree.nodes = [
		root,
		...areaRows.map(([label, exp], k) => ({
			...structuredClone(tmpl),
			id: `a${k}`,
			label,
			figures: tmpl.figures.map((f, j) =>
				j === ci ? { ...f, income: Math.round(exp * 0.4), expenses: exp } : { ...f, income: null, expenses: null },
			),
		})),
	];

	const synthFlow = buildSyntheticFlow({
		fiscalYear: 2026,
		fyEntry: budget.years.find((y) => y.fiscal_year === 2026),
		taskTreesByPlanYear: { 2026: tree },
	});
	const model = prepareFlowModel(synthFlow.default, indexLensTree(tree), ctx, 2026, 0, "de");
	assert.equal(model.available, true);
	const BudgetFlow = await loadSvelteComponent("BudgetFlow.svelte");
	const { body, head } = render(BudgetFlow, { props: { model } });
	const mobMatch = body.match(/<svg\b[^>]*data-flow-svg="mobile"[^>]*>([\s\S]*?)<\/svg>/i);
	assert.ok(mobMatch, "M1: mobile SVG must render");
	const mobVbMatch = mobMatch[0].match(/viewBox="0 0 ([\d.]+) ([\d.]+)"/i);
	assert.ok(mobVbMatch, "M1: mobile SVG viewBox missing");
	const mobVbW = Number.parseFloat(mobVbMatch[1]);
	const mobSvg = mobMatch[1];

	// At 320 px (~260 px SVG width) and 390 px (~330 px SVG width), mobile label font must render >= 12 px.
	const mobLblSize = Number.parseFloat(head.match(/\.mob-lbl[^{]*\{[^}]*font-size\s*:\s*([\d.]+)px/s)?.[1] ?? "0");
	assert.ok(mobLblSize * (260 / mobVbW) >= 12.0, `M1: .mob-lbl must render >= 12px at 320px`);
	assert.ok(mobLblSize * (330 / mobVbW) >= 12.0, `M1: .mob-lbl must render >= 12px at 390px`);

	// Every band >= 5% of its side (5 of 7 on left, 5 of 7 on right) MUST carry its full name beside its bar (up to 3 lines);
	// thinner bands (< 5%) fall back to number keys.
	const allBands = [...model.leftBands, ...model.rightBands];
	const midYMatch = mobSvg.match(/<rect\b[^>]*class="flow-middle-box[^"]*"[^>]*\by="([\d.]+)"/i);
	assert.ok(midYMatch, "M1: mobile middle box y missing");
	const midY = Number.parseFloat(midYMatch[1]);

	for (const band of allBands) {
		const gRe = new RegExp(`<(?:g|a)\\b[^>]*data-flow-id="${band.id}"[^>]*>([\\s\\S]*?)<\\/(?:g|a)>`, "i");
		const gm = mobSvg.match(gRe);
		assert.ok(gm, `M1: missing mobile band element for ${band.id}`);
		const inner = gm[1];
		const barMatch = inner.match(/<rect\b[^>]*class="flow-bar[^"]*"[^>]*\bx="([\d.]+)"[^>]*\bwidth="([\d.]+)"/i);
		assert.ok(barMatch, `M1: missing mobile bar rect for ${band.id}`);
		const barRightX = Number.parseFloat(barMatch[1]) + Number.parseFloat(barMatch[2]);

		if (band.share >= 0.05) {
			const textMatch = inner.match(
				/<text\b[^>]*class="mob-lbl[^"]*"[^>]*\bx="([\d.]+)"[^>]*\by="([\d.]+)"[^>]*>([\s\S]*?)<\/text>/i,
			);
			assert.ok(
				textMatch,
				`M1: band ${band.id} (${band.label}, ${(band.share * 100).toFixed(1)}%) must show full label beside its bar on phone`,
			);
			const lblX = Number.parseFloat(textMatch[1]);
			const lblY = Number.parseFloat(textMatch[2]);
			assert.ok(
				lblX > barRightX,
				`M1: label for ${band.id} must stand beside its bar (x=${lblX} > barRight=${barRightX})`,
			);
			if (model.leftBands.some((b) => b.id === band.id)) {
				assert.ok(lblY < midY, `M1: top label for ${band.id} (y=${lblY}) must clear middle node (midY=${midY})`);
			}
			const nameTspans = [...textMatch[3].matchAll(/<tspan(?![^>]*mob-lbl-amt)[^>]*>([^<]*)<\/tspan>/gi)].map((m) =>
				m[1].trim(),
			);
			assert.ok(
				nameTspans.length >= 1 && nameTspans.length <= 3,
				`M1: ${band.id} name must wrap in 1–3 lines, got ${nameTspans.length}`,
			);
			const renderedName = nameTspans.join(" ").replace(/\s+/g, " ");
			assert.equal(
				renderedName,
				band.label,
				`M1: ${band.id} must render full name "${band.label}", got "${renderedName}"`,
			);
		} else if (band.href) {
			assert.match(
				inner,
				new RegExp(
					`<text\\b[^>]*class="mob-key mob-key-link[^"]*"[^>]*>\\s*${band.key}<tspan[^>]*>\\s*→\\s*<\\/tspan>\\s*<\\/text>`,
				),
				`M1/Req 7: linked thin band ${band.id} (${(band.share * 100).toFixed(1)}%) should render underlined key ${band.key} with arrow`,
			);
		} else {
			assert.match(
				inner,
				new RegExp(`<text\\b[^>]*class="mob-key[^"]*"[^>]*>\\s*${band.key}\\s*<\\/text>`),
				`M1: unlinked thin band ${band.id} (${(band.share * 100).toFixed(1)}%) should fall back to plain key ${band.key}`,
			);
		}
	}
});

test("BudgetFlowScript (Rules 2, 3, 4, 6 & Review 1 M1, M2): <= 80 lines, no dependency/request/DOM injection, hover/focus/Escape, and pointerdown->focusin->click two-tap work", async () => {
	const src = await readFile(path.join(pkgRoot, "src/components/BudgetFlowScript.astro"), "utf8");
	const scriptMatch = src.match(/<script\b([^>]*)>([\s\S]*?)<\/script>/i);
	assert.ok(scriptMatch, "BudgetFlowScript.astro must contain an inline <script>");
	assert.match(scriptMatch[1], /\bis:inline\b/, "BudgetFlowScript must be inline");
	const code = scriptMatch[2].trim();
	const lineCount = code.split("\n").length;
	assert.ok(lineCount <= 80, `Rule 6: script must be at most 80 lines, got ${lineCount}`);
	assert.doesNotMatch(
		code,
		/\b(?:fetch|XMLHttpRequest|import\s*\(|import\s+)/,
		"Rule 6: no dependency or network request",
	);

	// M2: verify script never injects DOM content outside tip.textContent.
	assert.doesNotMatch(
		code,
		/\b(?:innerHTML|outerHTML|insertAdjacentHTML|insertAdjacentText|createElement|appendChild)\b/,
		"Rule 6 / M2: script must only toggle classes and fill the tip box",
	);
	const textWrites = [...code.matchAll(/([a-zA-Z0-9_$.]+)\.textContent\s*=/g)].map((m) => m[1]);
	assert.ok(textWrites.length > 0, "Expected tip.textContent write");
	for (const target of textWrites) {
		assert.equal(target, "tip", `Rule 6 / M2: textContent write must only target tip, got ${target}`);
	}

	// Simulate minimal DOM in vm to verify interactive rules 2, 3, 4 and M1.
	function makeClassList() {
		const set = new Set();
		return {
			add: (...cs) => {
				for (const c of cs) set.add(c);
			},
			remove: (...cs) => {
				for (const c of cs) set.delete(c);
			},
			toggle: (c, force) => (force ? set.add(c) : set.delete(c)),
			contains: (c) => set.has(c),
		};
	}

	function makeEl(tag, dataset = {}, { isBand = false, isLink = false } = {}) {
		return {
			tagName: tag.toUpperCase(),
			nodeType: 1,
			dataset,
			classList: makeClassList(),
			hidden: tag === "div",
			textContent: "",
			style: {},
			isBand,
			isLink,
			getBoundingClientRect: () => ({ left: 100, top: 100, width: 80, height: 24, right: 180, bottom: 124 }),
			closest(sel) {
				if (sel === "[data-flow-id]" && this.dataset.flowId) return this;
				if (sel === "a[data-flow-link]" && this.isLink) return this;
				return null;
			},
		};
	}

	const bandInc = makeEl("g", { flowId: "inc-1", flowDetail: "Steuern" }, { isBand: true });
	const bandArea = makeEl(
		"a",
		{ flowId: "area-2", flowDetail: "Schule", flowLink: "true" },
		{ isBand: true, isLink: true },
	);
	const nodeMid = makeEl("g", { flowId: "middle", flowNode: "middle", flowDetail: "Mitte" });
	const rowInc = makeEl("tr", { flowId: "inc-1", flowDetail: "Steuern" });
	const rowArea = makeEl("tr", { flowId: "area-2", flowDetail: "Schule" });
	const tip = makeEl("div", { flowTip: "" });
	const allFlowEls = [bandInc, bandArea, nodeMid, rowInc, rowArea];
	const wrapListeners = new Map();
	const docListeners = new Map();

	const stage = {
		getBoundingClientRect: () => ({ left: 0, top: 0, width: 800, height: 400 }),
	};
	const wrap = {
		classList: makeClassList(),
		contains: (node) => allFlowEls.includes(node),
		querySelector: (sel) => {
			if (sel === "[data-flow-tip]") return tip;
			if (sel === "[data-flow-stage]") return stage;
			return null;
		},
		querySelectorAll: (sel) => {
			if (sel === ".is-active") return allFlowEls.filter((e) => e.classList.contains("is-active"));
			if (sel === "[data-flow-band]") return allFlowEls.filter((e) => e.isBand);
			const idMatch = sel.match(/^\[data-flow-id="([^"]+)"\]$/);
			if (idMatch) return allFlowEls.filter((e) => e.dataset.flowId === idMatch[1]);
			return [];
		},
		addEventListener(type, fn) {
			const list = wrapListeners.get(type) ?? [];
			list.push(fn);
			wrapListeners.set(type, list);
		},
	};
	const documentObj = {
		querySelectorAll: (sel) => (sel === "[data-flow-wrap]" ? [wrap] : []),
		addEventListener(type, fn) {
			const list = docListeners.get(type) ?? [];
			list.push(fn);
			docListeners.set(type, list);
		},
	};
	const fire = (map, type, ev) => {
		for (const fn of map.get(type) ?? []) fn(ev);
	};

	vm.runInNewContext(code, {
		document: documentObj,
		window: { document: documentObj },
		setTimeout,
		clearTimeout,
	});

	// Rule 2 & 4: hovering income band raises band + table row and fills tip.
	fire(wrapListeners, "pointerover", { target: bandInc, pointerType: "mouse", clientX: 200, clientY: 150 });
	assert.equal(wrap.classList.contains("has-active"), true);
	assert.equal(bandInc.classList.contains("is-active"), true);
	assert.equal(rowInc.classList.contains("is-active"), true);
	assert.equal(bandArea.classList.contains("is-active"), false);
	assert.equal(tip.hidden, false);
	assert.equal(tip.textContent, "Steuern");

	// Rule 2: hovering middle node raises ALL bands.
	fire(wrapListeners, "pointerover", { target: nodeMid, pointerType: "mouse", clientX: 400, clientY: 150 });
	assert.equal(nodeMid.classList.contains("is-active"), true);
	assert.equal(bandInc.classList.contains("is-active"), true);
	assert.equal(bandArea.classList.contains("is-active"), true);
	assert.equal(tip.textContent, "Mitte");

	// Rule 3: Escape clears everything.
	fire(docListeners, "keydown", { key: "Escape" });
	assert.equal(wrap.classList.contains("has-active"), false);
	assert.equal(bandInc.classList.contains("is-active"), false);
	assert.equal(tip.hidden, true);

	// Rule 4: focusing table row raises its band.
	fire(wrapListeners, "focusin", { target: rowArea });
	assert.equal(bandArea.classList.contains("is-active"), true);
	assert.equal(rowArea.classList.contains("is-active"), true);
	assert.equal(tip.textContent, "Schule");
	fire(docListeners, "keydown", { key: "Escape" });

	// Rule 3 & Review 1 M1 + Review 2 M1: full W3C Pointer Events touch sequence on <a tabindex="0">
	// (pointerdown -> pointerup -> pointerout -> pointerleave -> focusin -> click).
	// On non-hovering touch devices, pointerleave fires on wrap before click and must NOT clear armedId or active state.
	fire(wrapListeners, "pointerdown", { target: bandArea, pointerType: "touch" });
	fire(wrapListeners, "pointerup", { target: bandArea, pointerType: "touch" });
	fire(wrapListeners, "pointerout", { target: bandArea, pointerType: "touch" });
	fire(wrapListeners, "pointerleave", { target: wrap, pointerType: "touch" });
	fire(wrapListeners, "focusin", { target: bandArea });
	let prevented1 = false;
	fire(wrapListeners, "click", {
		target: bandArea,
		preventDefault: () => {
			prevented1 = true;
		},
	});
	assert.equal(prevented1, true, "M1: first touch tap on area link must show box instead of following link");
	assert.equal(bandArea.classList.contains("is-active"), true);
	assert.equal(tip.hidden, false);

	// Second touch tap on the already-shown area link (including pointerup -> pointerout -> pointerleave before click)
	// MUST follow its link (not call preventDefault).
	fire(wrapListeners, "pointerdown", { target: bandArea, pointerType: "touch" });
	fire(wrapListeners, "pointerup", { target: bandArea, pointerType: "touch" });
	fire(wrapListeners, "pointerout", { target: bandArea, pointerType: "touch" });
	fire(wrapListeners, "pointerleave", { target: wrap, pointerType: "touch" });
	fire(wrapListeners, "focusin", { target: bandArea });
	let prevented2 = false;
	fire(wrapListeners, "click", {
		target: bandArea,
		preventDefault: () => {
			prevented2 = true;
		},
	});
	assert.equal(
		prevented2,
		false,
		"Review 2 M1: second touch tap on already-shown area link must follow its link even after touch pointerleave",
	);

	// Mouse pointerleave MUST still clear active state.
	fire(wrapListeners, "pointerover", { target: bandInc, pointerType: "mouse", clientX: 100, clientY: 100 });
	assert.equal(wrap.classList.contains("has-active"), true);
	fire(wrapListeners, "pointerleave", { target: wrap, pointerType: "mouse" });
	assert.equal(wrap.classList.contains("has-active"), false, "Mouse pointerleave must still clear highlight");
	assert.equal(tip.hidden, true);

	// Review 3 L1: moving the mouse onto any element inside wrap that is not a band or node (e.g. gap, legend, footnote)
	// must clear the highlight and hide the box immediately.
	const nonBandEl = makeEl("div");
	fire(wrapListeners, "pointerover", { target: bandArea, pointerType: "mouse", clientX: 250, clientY: 160 });
	assert.equal(wrap.classList.contains("has-active"), true);
	assert.equal(tip.hidden, false);
	fire(wrapListeners, "pointerover", { target: nonBandEl, pointerType: "mouse", clientX: 50, clientY: 20 });
	assert.equal(
		wrap.classList.contains("has-active"),
		false,
		"L1: pointerover on non-band inside wrap must clear highlight",
	);
	assert.equal(bandArea.classList.contains("is-active"), false, "L1: previously active band must be cleared");
	assert.equal(tip.hidden, true, "L1: tip box must hide when pointer leaves bands/nodes");
	assert.equal(tip.textContent, "", "L1: tip box text must clear when pointer leaves bands/nodes");
});

test("Built site (Rules 1, 5, 6, 9, 10 & Review 1 M2, L3): fixture build and synthetic shortfall/zero/mismatch/no-held-back builds", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-flow-"));
	const distFixture = path.join(tmpBase, "dist-fixture");
	const fixtureTask2026 = await loadJson("v1/budget/999990000000/plans/2026/lenses/task.json");
	const fixtureRootNode = fixtureTask2026.nodes.find((n) => n.kind === "root");
	const fixtureChildren = fixtureTask2026.nodes.filter((n) => n.parent === fixtureRootNode.id);

	try {
		runAstroBuild(fixtureApiRoot, distFixture);

		// Rule 9 & 10: present on /{year}/ (plan 2026 roots) and /en/ equivalents; /2026/plan/ redirects to /2026/.
		for (const [route, locale, expectedHeading, expectedAreaHref, expectedHeldBack, colIdx] of [
			[
				"/2026/",
				"de",
				de.flow.heading,
				"/2026/aufgabe/area-2/",
				"Haushaltsplan 2026: 1 Tabelle: 1 Teilfinanzplan zurückgehalten",
				2,
			],
			[
				"/2024/",
				"de",
				de.flow.heading,
				"/2024/aufgabe/area-2/",
				"Haushaltsplan 2026: 1 Tabelle: 1 Teilfinanzplan zurückgehalten",
				0,
			],
			[
				"/en/2026/",
				"en",
				en.flow.heading,
				"/en/2026/task/area-2/",
				"Budget plan 2026: 1 table: 1 partial financial plan held back",
				2,
			],
			[
				"/en/2024/",
				"en",
				en.flow.heading,
				"/en/2024/task/area-2/",
				"Budget plan 2026: 1 table: 1 partial financial plan held back",
				0,
			],
		]) {
			const html = await readFile(routeToDistFile(distFixture, route), "utf8");
			assert.match(html, /data-flow-section/, `${route}: missing flow section`);
			assert.ok(html.includes(expectedHeading), `${route}: missing flow heading`);

			// hh-web-totals Req 1 & 2: totals strip -> control bar -> picture -> LeadCompare -> flow -> Explain.
			const idxStrip = html.indexOf("data-totals-strip");
			const idxPicture = html.indexOf("data-picture-section");
			const idxCompare = html.indexOf("data-lead-compare");
			const idxFlow = html.indexOf("data-flow-section");
			const idxExplain = html.indexOf("data-explain-section");
			assert.ok(
				idxStrip > 0 && idxPicture > idxStrip && idxFlow > idxPicture && idxExplain > idxFlow,
				`${route}: flow must stand after totals strip & picture and before Explain`,
			);
			if (idxCompare > 0) {
				assert.ok(
					idxCompare > idxPicture && idxFlow > idxCompare,
					`${route}: LeadCompare must sit between list and flow`,
				);
			}

			// Rule 9 + hh-web-totals Req 6: footnote under picture names result with its word and links to the bridge.
			const footnote = html.match(/<p\b[^>]*data-flow-footnote[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			assert.ok(footnote.length > 0, `${route}: missing footnote sentence`);
			if (locale === "de") {
				assert.match(footnote, /Zinsen/);
				assert.match(footnote, /interne[n]? Verrechnungen/i);
				assert.match(footnote, /Überschuss|Fehlbetrag|ausgeglichen/);
				assert.match(footnote, /href="#ueberleitung"/);
			} else {
				assert.match(footnote, /interest/i);
				assert.match(footnote, /internal charges/i);
				assert.match(footnote, /surplus|deficit|balanced/i);
				assert.match(footnote, /href="#bridge"/);
			}
			assert.match(footnote, /€/, `${route}: footnote must name result amount`);

			// Area band links to area page of same year & basis (landing at #bild).
			assert.match(
				html,
				new RegExp(`<a\\b[^>]*href="${expectedAreaHref.replaceAll("/", "\\/")}#bild"[^>]*data-flow-band`),
				`${route}: area band must link to ${expectedAreaHref}#bild`,
			);

			// Rule 10 + hh-web-order Req 3: held-back mark, single closed statement table fold with CSV,
			// and static HTML without script holding every income kind and area.
			const staticHtml = html.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "");
			const flowStart = staticHtml.indexOf("data-flow-section");
			const explainStart = staticHtml.indexOf("data-explain-section");
			const flowSection = staticHtml.slice(flowStart, explainStart);
			assert.match(flowSection, /data-held-back-mark/, `${route}: missing held-back mark`);
			assert.ok(flowSection.includes(expectedHeldBack), `${route}: missing held-back plan detail`);

			// Rule 6 / M2 (non-vacuous): static HTML WITHOUT any <script> contains every income kind, every area,
			// exact whole-euro amounts in SVG and the closed statement table, and an empty hidden tip box.
			const tipMatch = flowSection.match(/<div\b([^>]*data-flow-tip[^>]*)>([\s\S]*?)<\/div>/i);
			assert.ok(tipMatch, `${route}: missing tip container`);
			assert.match(tipMatch[1], /\bhidden\b/, `${route}: M2 — tip must start hidden without script`);
			assert.equal(tipMatch[2].trim(), "", `${route}: M2 — tip must start empty without script`);

			const foldMatches = [
				...flowSection.matchAll(/<details\b([^>]*data-flow-table-details[^>]*)>([\s\S]*?)<\/details>/gi),
			];
			assert.equal(foldMatches.length, 1, `${route}: Req 3 — exactly one closed <details> below flow picture`);
			assert.doesNotMatch(foldMatches[0][1], /\bopen\b/i, `${route}: Req 3 — flow table fold must start closed`);
			const statementTables = [...foldMatches[0][2].matchAll(/<table\b[^>]*>([\s\S]*?)<\/table>/gi)];
			assert.equal(statementTables.length, 1, `${route}: Req 3 — exactly one <table> inside flow fold`);
			const statementTableHtml = statementTables[0][1];
			assert.match(foldMatches[0][2], /class="ak-csv-link[^"]*"[^>]*download="/, `${route}: Req 3 — CSV link in fold`);

			const deskSvg = flowSection.match(/<svg\b[^>]*data-flow-svg="desktop"[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? "";
			for (const kind of fixtureRootNode.kinds.filter((k) => k.feeds === 10 && k.sign === 1)) {
				const exact = formatEuroExact(kind.amounts[colIdx], locale);
				// hh-ui-notices Req 13 & 15: money flow SVG carries everyday income names; official printed names stay in the table.
				const plainName = rowPlainName(kind, locale) ?? kind.label;
				assert.ok(deskSvg.includes(plainName) && deskSvg.includes(exact), `${route}: M2 — SVG missing ${plainName}`);
				assert.ok(
					statementTableHtml.includes(kind.label) && statementTableHtml.includes(exact),
					`${route}: M2 — statement table missing ${kind.label}`,
				);
			}
			for (const child of fixtureChildren) {
				const exact = formatEuroExact(child.figures[colIdx].expenses, locale);
				const unassignedSub =
					child.kind === "unassigned" ? fixtureTask2026.nodes.filter((n) => n.parent === child.id) : [];
				const label =
					child.kind === "unassigned" && unassignedSub.length === 1
						? `${unassignedSub[0].label} (${locale === "en" ? en.lensView.unassignedSingleNote : de.lensView.unassignedSingleNote})`
						: child.kind === "unassigned" && locale === "en"
							? en.nodeKinds.unassigned
							: child.label;
				assert.ok(deskSvg.includes(label) && deskSvg.includes(exact), `${route}: M2 — SVG missing ${label}`);

				// Review 3 L3: each area's own income and general-funds share must stand in static SVG <title>.
				const ownIncome = child.figures[colIdx].income;
				const generalFunds = Math.max(0, child.figures[colIdx].expenses - ownIncome);
				const ownShort = formatEuroShort(ownIncome, locale);
				const genShort = formatEuroShort(generalFunds, locale);
				const bandTitleMatch = deskSvg.match(
					new RegExp(`data-flow-id="${child.id}"[^>]*>[\\s\\S]*?<title\\b[^>]*>([\\s\\S]*?)<\\/title>`, "i"),
				);
				assert.ok(bandTitleMatch, `${route}: L3 — missing SVG <title> for ${child.id}`);
				assert.ok(
					bandTitleMatch[1].includes(ownShort) && bandTitleMatch[1].includes(genShort),
					`${route}: L3 — SVG <title> for ${child.id} must name own income (${ownShort}) and general funds (${genShort})`,
				);
			}
		}

		// Plan 2025 lacks kinds -> section renders unavailable sentence, no SVG, no flow script.
		const html2025 = await readFile(routeToDistFile(distFixture, "/2025/"), "utf8");
		assert.match(html2025, /data-flow-section/);
		assert.match(html2025, /data-flow-unavailable/);
		assert.doesNotMatch(html2025, /data-flow-svg=/);
		assert.ok(html2025.includes(de.flow.unavailableNoKinds));

		// Out of scope: NOT present on start page, non-root levels, department root, trend page, or unit page.
		for (const excluded of [
			"/",
			"/en/",
			"/2026/aufgabe/area-1/",
			"/2026/amt/",
			"/verlauf/aufgabe/",
			"/2026/einheit/produktbudget-11101/",
		]) {
			const html = await readFile(routeToDistFile(distFixture, excluded), "utf8");
			assert.doesNotMatch(html, /data-flow-section/, `${excluded}: out-of-scope page must not render flow section`);
		}

		// Synthetic build 1 (L3: derived from fixture values only): drop fixture row 2 (Zuwendungen) to 0 so expenses > income,
		// set held_back = 0 -> shortfall band + zero row in table, NO held-back mark.
		const apiShortfall = path.join(tmpBase, "api-shortfall");
		const distShortfall = path.join(tmpBase, "dist-shortfall");
		await cp(fixtureApiRoot, apiShortfall, { recursive: true });
		const budgetPath = path.join(apiShortfall, "v1/budget/999990000000.json");
		const plan2026Path = path.join(apiShortfall, "v1/budget/999990000000/plans/2026.json");
		const task2026Path = path.join(apiShortfall, "v1/budget/999990000000/plans/2026/lenses/task.json");
		const bData = JSON.parse(await readFile(budgetPath, "utf8"));
		const pData = JSON.parse(await readFile(plan2026Path, "utf8"));
		const tData = JSON.parse(await readFile(task2026Path, "utf8"));

		pData.document.held_back = 0;
		bData.plans[0].document.held_back = 0;
		const root = tData.nodes.find((n) => n.kind === "root");
		const zeroedKind = root.kinds[1];
		const droppedAmt = zeroedKind.amounts[2];
		zeroedKind.amounts[2] = 0;
		root.figures[2].income -= droppedAmt;
		root.figures[2].result -= droppedAmt;
		pData.totals[2].income -= droppedAmt;
		pData.totals[2].result -= droppedAmt;
		bData.plans[0].totals[2].income -= droppedAmt;
		bData.plans[0].totals[2].result -= droppedAmt;
		bData.years = computeFiscalYears(bData.plans);

		await writeFile(budgetPath, JSON.stringify(bData, null, 2));
		await writeFile(plan2026Path, JSON.stringify(pData, null, 2));
		await writeFile(task2026Path, JSON.stringify(tData, null, 2));

		await enrichApiDir(apiShortfall);
		runAstroBuild(apiShortfall, distShortfall);
		const deSf = await readFile(routeToDistFile(distShortfall, "/2026/"), "utf8");
		const enSf = await readFile(routeToDistFile(distShortfall, "/en/2026/"), "utf8");
		const deSfSec = deSf.slice(deSf.indexOf("data-flow-section"), deSf.indexOf("data-explain-section"));
		const enSfSec = enSf.slice(enSf.indexOf("data-flow-section"), enSf.indexOf("data-explain-section"));

		assert.match(deSfSec, /data-flow-id="shortfall"/, "Shortfall band rendered in DE");
		assert.ok(deSfSec.includes("Nicht gedeckt"), "Shortfall labelled Nicht gedeckt");
		assert.ok(enSfSec.includes("Not covered"), "Shortfall labelled Not covered");
		assert.doesNotMatch(deSfSec, /data-held-back-mark/, "No held-back mark when held_back === 0");
		// Zero row is omitted from SVG bands and named in the closed statement table.
		const deSfSvg = deSfSec.match(/<svg\b[^>]*data-flow-svg="desktop"[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? "";
		assert.equal(deSfSvg.includes(zeroedKind.label), false, "Zero income row omitted from SVG");
		assert.ok(
			deSfSec.includes(zeroedKind.label) && deSfSec.includes(`title="${formatEuroExact(0, "de")}"`),
			"Zero row named in closed statement table",
		);

		// Synthetic build 2: sum mismatch (off by 1 €) -> no SVG drawn, catalogue mismatch sentence shown.
		const apiMismatch = path.join(tmpBase, "api-mismatch");
		const distMismatch = path.join(tmpBase, "dist-mismatch");
		await cp(fixtureApiRoot, apiMismatch, { recursive: true });
		const taskMmPath = path.join(apiMismatch, "v1/budget/999990000000/plans/2026/lenses/task.json");
		const mmData = JSON.parse(await readFile(taskMmPath, "utf8"));
		mmData.nodes.find((n) => n.kind === "root").kinds[0].amounts[2] += 1;
		await writeFile(taskMmPath, JSON.stringify(mmData, null, 2));

		await enrichApiDir(apiMismatch);
		runAstroBuild(apiMismatch, distMismatch);
		const deMm = await readFile(routeToDistFile(distMismatch, "/2026/"), "utf8");
		assert.match(deMm, /data-flow-unavailable/);
		assert.doesNotMatch(deMm, /data-flow-svg=/);
		assert.ok(deMm.includes(de.flow.unavailableMismatch));
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Rule 11: docs/ideas/haushalt-portal.md adds a rule for the flow picture (one middle node, income not tied to a task, no direct band)", async () => {
	const doc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	const rawRule15 = doc.split("\n15. ")[1]?.split("\n## ")[0] ?? "";
	const rule15 = rawRule15.replace(/\s+/g, " ");
	assert.ok(rule15.length > 0, "Rule 11: docs/ideas/haushalt-portal.md must contain rule 15");
	assert.match(rule15, /one node in the middle|single middle node/i);
	assert.match(rule15, /not tied to a(?: single)? task/i);
	assert.match(rule15, /no band/i);
});
