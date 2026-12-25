// Built-HTML, built-CSS, source-invariant, unit, and synthetic-fixture
// verification for hh-web-compare (requirements 1–12):
// Req 1: same-plan column read (actual; plan/previous_plan, never planning), else Budget.years matched by node id under task for root/area/group only; never by label/key/code/slug
// Req 2: "year before" is fiscal_year - 1 on same basis; if only other basis exists, shown with its word and no difference
// Req 3: level & unit pages hold <dl> after lead with up to two entries (same-year other basis, year before), absent when rule 1 cannot fill
// Req 4: level page with >=1 comparable part holds <section id="vergleich|comparison"> + <table> with caption, scoped headers, conditional other-basis col, "nicht vergleichbar" + reason (never "0"), jump link above ranked list; none comparable -> no table + catalogue sentence
// Req 5: exact amounts in title and sr-only at every rounded amount of rules 3 & 4
// Req 6: held_back > 0 mark + text alt on every affected figure & difference (and no %) of rules 3 & 4
// Req 7: below 48 rem table rows & cells display: block, and no rule of the section sets width > 20 rem
// Req 8: /verlauf/aufgabe/[{id}/] & /en/trend/task/[{id}/] for every root/area/group under task: h1, lead (newest result & plan, no diff), figure (overview rule 3), table (id="jahr-{year}", year link, actual/planned/diff/sources), parts list (<=10 newest years sparkline + alt + link) or units sentence, source line (overview rule 7)
// Req 9: task level pages with trend page hold 2 links directly before picture (current aria-current="page" + "Über die Jahre"/"Over the years" -> #jahr-{year}); trend pages hold counterpart; / links /verlauf/aufgabe/ (/en/ -> /en/trend/task/)
// Req 10: department lens pages & unit pages hold unlinked-years sentence + link to same year by task
// Req 11: no period selects, PeriodScript, picture radios, or PictureSwitchScript in any source file or built page; no built page holds <select>
// Req 12: docs/ideas/haushalt-portal.md rules 3, 6 and views table updated

import assert from "node:assert/strict";
import { access, cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { computeFiscalYears } from "../scripts/gen-fixture-years.mjs";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { routes, trendRoute } from "../src/i18n/routes.ts";
import { indexLensTree } from "../src/lib/budget.ts";
import {
	findNodeComparison,
	findNodeSeries,
	prepareLeadCompare,
	preparePartsCompare,
	prepareTrendPage,
} from "../src/lib/compare.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { enrichApiDir } from "./helpers/row-meta.mjs";
import { buildSyntheticComparisons, buildSyntheticSeries } from "./helpers/series.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");

async function collectFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const fullPath = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectFiles(fullPath, baseDir)));
		} else if (entry.isFile()) {
			files.push(path.relative(baseDir, fullPath).split(path.sep).join("/"));
		}
	}
	return files.sort();
}

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&#39;", "'")
		.replaceAll("&apos;", "'")
		.replaceAll("&quot;", '"')
		.replaceAll("&amp;", "&")
		.replace(/\s+/g, " ")
		.trim();
}

function parseAnchors(fragmentHtml) {
	return [...fragmentHtml.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)].map((m) => ({
		attrs: m[1],
		href: m[1].match(/\bhref="([^"]+)"/i)?.[1] ?? null,
		ariaCurrent: m[1].match(/\baria-current="([^"]+)"/i)?.[1] ?? null,
		download: m[1].match(/\bdownload="([^"]+)"/i)?.[1] ?? null,
		text: stripTags(m[2]),
	}));
}

function extractCssRules(css) {
	const rules = [];
	let i = 0;
	while (i < css.length) {
		const openIdx = css.indexOf("{", i);
		if (openIdx === -1) break;
		const header = css.slice(i, openIdx).trim();
		let depth = 1;
		let j = openIdx + 1;
		while (j < css.length && depth > 0) {
			if (css[j] === "{") depth += 1;
			else if (css[j] === "}") depth -= 1;
			j += 1;
		}
		const body = css.slice(openIdx + 1, j - 1);
		i = j;
		if (header.startsWith("@media")) {
			for (const inner of extractCssRules(body)) {
				rules.push({ media: header, selector: inner.selector, body: inner.body });
			}
		} else if (!header.startsWith("@")) {
			rules.push({ media: null, selector: header, body });
		}
	}
	return rules;
}

function runAstroBuild(apiDir, outDir) {
	buildSiteToOutDir(apiDir, outDir);
}

/** Assert every rounded amount span inside `fragment` carries exact whole-euro text in both `title` and `.sr-only`. */
function assertExactTitlesAndSrOnly(fragment, contextLabel) {
	const titledSpans = [...fragment.matchAll(/<span\b([^>]*\btitle="([^"]+)"[^>]*)>([\s\S]*?)<\/span>\s*(?=<|$|\s)/gi)];
	// Match inner spans carefully: find each element with class="cmp-amt" or class="cmp-diff"
	const amountSpans = [
		...fragment.matchAll(
			/<span\b[^>]*class="[^"]*\b(?:cmp-amt|cmp-diff)\b[^"]*"[^>]*>([\s\S]*?)<\/span>(?:\s*<\/span>)?/gi,
		),
	];
	// More direct: match the exact wrapper pattern <span class="cmp-amt|cmp-diff..." ... title="EXACT">...</span>
	const wrappers = [
		...fragment.matchAll(
			/<span\b[^>]*class="[^"]*\b(?:cmp-amt|cmp-diff)\b[^"]*"[^>]*title="([^"]+)"[^>]*>[\s\S]*?<span\b[^>]*aria-hidden="true"[^>]*>([^<]+)<\/span>\s*<span\b[^>]*class="sr-only"[^>]*>([^<]+)<\/span>\s*<\/span>/gi,
		),
	];
	const allAmtAndDiffCount = (fragment.match(/\bclass="[^"]*\b(?:cmp-amt|cmp-diff)\b/gi) ?? []).length;
	assert.equal(
		wrappers.length,
		allAmtAndDiffCount,
		`${contextLabel}: every .cmp-amt and .cmp-diff (${allAmtAndDiffCount}) must hold title + aria-hidden short + sr-only exact (matched ${wrappers.length}, titled=${titledSpans.length}, amt=${amountSpans.length})`,
	);
	for (const m of wrappers) {
		const titleVal = m[1].trim();
		const srVal = m[3].trim();
		assert.equal(titleVal, srVal, `${contextLabel}: title "${titleVal}" must match sr-only "${srVal}"`);
		assert.match(titleVal, /€/, `${contextLabel}: exact amount "${titleVal}" must include euro sign`);
		assert.doesNotMatch(
			titleVal,
			/\b(?:Mio\.|Tsd\.|Mrd\.|million|thousand|billion)\b/i,
			`${contextLabel}: exact amount "${titleVal}" must not be rounded`,
		);
	}
}

test("Requirements 1 & 2 (unit): resolveNodeFigure and resolveYearBefore strictly follow own-plan, Budget.years task node-id matching, no planning, no label/key/code/slug matching, and other-basis-only year-before", () => {
	const area = { ars: "999990000099", name: "Testort" };
	const release = { label: "2026-12-17.1", released_at: "2026-12-17T00:00:00Z", licence: "CC-BY-4.0" };

	// Plan 2026 prints 2024 actual, 2025 previous_plan, 2026 plan, 2027 planning (held_back = 1).
	const cols2026 = [
		{ column: 1, kind: "result", role: "actual", fiscal_year: 2024 },
		{ column: 2, kind: "plan", role: "previous_plan", fiscal_year: 2025 },
		{ column: 3, kind: "plan", role: "plan", fiscal_year: 2026 },
		{ column: 4, kind: "plan", role: "planning", fiscal_year: 2027 },
	];
	// Plan 2025 prints 2023 actual, 2024 previous_plan, 2025 plan (held_back = 0).
	const cols2025 = [
		{ column: 1, kind: "result", role: "actual", fiscal_year: 2023 },
		{ column: 2, kind: "plan", role: "previous_plan", fiscal_year: 2024 },
		{ column: 3, kind: "plan", role: "plan", fiscal_year: 2025 },
	];
	// Plan 2022 prints 2022 plan only (held_back = 0) — tests actual year 2023 with plan-only year before 2022!
	const cols2022 = [{ column: 1, kind: "plan", role: "plan", fiscal_year: 2022 }];

	const mkFigs = (pairs) =>
		pairs.map(([fy, role, exp]) => ({ fiscal_year: fy, role, income: exp, expenses: exp, result: 0 }));

	const tree2026 = indexLensTree({
		release,
		area,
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
				figures: mkFigs([
					[2024, "actual", 18_400_000],
					[2025, "previous_plan", 19_300_000],
					[2026, "plan", 20_000_000],
					[2027, "planning", 20_800_000],
				]),
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Innere Verwaltung",
				code: "1",
				unit: null,
				figures: mkFigs([
					[2024, "actual", 6_400_000],
					[2025, "previous_plan", 6_800_000],
					[2026, "plan", 7_000_000],
					[2027, "planning", 7_300_000],
				]),
			},
			// Same label/code/slug as a node in plan 2025, but kind="unit": must NEVER match across plans!
			{
				id: "unit-produktbudget-11101",
				parent: "area-1",
				kind: "unit",
				label: "Gremien",
				code: "1.1.1",
				unit: { slug: "produktbudget-11101", level: "Produktbudget", key: "11101", code: "1.1.1", name: "Gremien" },
				figures: mkFigs([
					[2024, "actual", 2_800_000],
					[2025, "previous_plan", 2_900_000],
					[2026, "plan", 3_000_000],
					[2027, "planning", 3_100_000],
				]),
			},
			// Area with DIFFERENT id from plan 2025's "area-old" even though label & code are identical!
			{
				id: "area-renamed-id",
				parent: "root",
				kind: "area",
				label: "Sonderbereich",
				code: "9",
				unit: null,
				figures: mkFigs([
					[2024, "actual", 1_000_000],
					[2025, "previous_plan", 1_100_000],
					[2026, "plan", 1_200_000],
					[2027, "planning", 1_300_000],
				]),
			},
			{
				id: "unassigned",
				parent: "root",
				kind: "unassigned",
				label: "Ohne Zuordnung",
				code: null,
				unit: null,
				figures: mkFigs([
					[2024, "actual", 500_000],
					[2025, "previous_plan", 500_000],
					[2026, "plan", 500_000],
					[2027, "planning", 500_000],
				]),
			},
		],
	});

	const tree2025 = indexLensTree({
		release,
		area,
		plan_year: 2025,
		lens: "task",
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: mkFigs([
					[2023, "actual", 14_700_000],
					[2024, "previous_plan", 15_300_000],
					[2025, "plan", 16_000_000],
				]),
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Innere Verwaltung",
				code: "1",
				unit: null,
				figures: mkFigs([
					[2023, "actual", 5_750_000],
					[2024, "previous_plan", 6_000_000],
					[2025, "plan", 6_300_000],
				]),
			},
			{
				id: "unit-produktbudget-11101",
				parent: "area-1",
				kind: "unit",
				label: "Gremien",
				code: "1.1.1",
				unit: { slug: "produktbudget-11101", level: "Produktbudget", key: "11101", code: "1.1.1", name: "Gremien" },
				figures: mkFigs([
					[2023, "actual", 2_700_000],
					[2024, "previous_plan", 2_800_000],
					[2025, "plan", 2_900_000],
				]),
			},
			{
				id: "area-old",
				parent: "root",
				kind: "area",
				label: "Sonderbereich",
				code: "9",
				unit: null,
				figures: mkFigs([
					[2023, "actual", 900_000],
					[2024, "previous_plan", 950_000],
					[2025, "plan", 980_000],
				]),
			},
			{
				id: "unassigned",
				parent: "root",
				kind: "unassigned",
				label: "Ohne Zuordnung",
				code: null,
				unit: null,
				figures: mkFigs([
					[2023, "actual", 400_000],
					[2024, "previous_plan", 450_000],
					[2025, "plan", 480_000],
				]),
			},
		],
	});

	const tree2022 = indexLensTree({
		release,
		area,
		plan_year: 2022,
		lens: "task",
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: mkFigs([[2022, "plan", 13_500_000]]),
			},
			{
				id: "area-1",
				parent: "root",
				kind: "area",
				label: "Innere Verwaltung",
				code: "1",
				unit: null,
				figures: mkFigs([[2022, "plan", 5_200_000]]),
			},
		],
	});

	const snap2026 = { planYear: 2026, columns: cols2026, heldBack: 1, taskIndex: tree2026 };
	const snap2025 = { planYear: 2025, columns: cols2025, heldBack: 0, taskIndex: tree2025 };
	const snap2022 = { planYear: 2022, columns: cols2022, heldBack: 0, taskIndex: tree2022 };
	const plansByYear = new Map([
		[2026, snap2026],
		[2025, snap2025],
		[2022, snap2022],
	]);

	const budget = {
		release,
		area,
		plans: [],
		years: [
			{
				fiscal_year: 2022,
				status: "plan",
				best: {
					plan_year: 2022,
					role: "plan",
					totals: { fiscal_year: 2022, role: "plan", income: 13_500_000, expenses: 13_500_000, result: 0 },
				},
				planned: {
					plan_year: 2022,
					role: "plan",
					totals: { fiscal_year: 2022, role: "plan", income: 13_500_000, expenses: 13_500_000, result: 0 },
				},
			},
			{
				fiscal_year: 2023,
				status: "actual",
				best: {
					plan_year: 2025,
					role: "actual",
					totals: { fiscal_year: 2023, role: "actual", income: 14_700_000, expenses: 14_700_000, result: 0 },
				},
				planned: null,
			},
			{
				fiscal_year: 2024,
				status: "actual",
				best: {
					plan_year: 2026,
					role: "actual",
					totals: { fiscal_year: 2024, role: "actual", income: 18_400_000, expenses: 18_400_000, result: 0 },
				},
				planned: {
					plan_year: 2025,
					role: "previous_plan",
					totals: { fiscal_year: 2024, role: "previous_plan", income: 15_300_000, expenses: 15_300_000, result: 0 },
				},
			},
			{
				fiscal_year: 2025,
				status: "plan",
				best: {
					plan_year: 2025,
					role: "plan",
					totals: { fiscal_year: 2025, role: "plan", income: 16_000_000, expenses: 16_000_000, result: 0 },
				},
				planned: {
					plan_year: 2025,
					role: "plan",
					totals: { fiscal_year: 2025, role: "plan", income: 16_000_000, expenses: 16_000_000, result: 0 },
				},
			},
			{
				fiscal_year: 2026,
				status: "plan",
				best: {
					plan_year: 2026,
					role: "plan",
					totals: { fiscal_year: 2026, role: "plan", income: 20_000_000, expenses: 20_000_000, result: 0 },
				},
				planned: {
					plan_year: 2026,
					role: "plan",
					totals: { fiscal_year: 2026, role: "plan", income: 20_000_000, expenses: 20_000_000, result: 0 },
				},
			},
		],
	};

	// 1. Own plan column beats Budget.years (2025 previous_plan in plan 2026 = 19.3M, NOT plan 2025's 16.0M).
	const comp2026 = buildSyntheticComparisons({ fiscalYear: 2026, budget, snapshots: plansByYear });
	const root2026Comp = findNodeComparison(comp2026.default, "task", "root");
	assert.equal(root2026Comp.prev_year.comparable, true);
	assert.equal(root2026Comp.prev_year.amount_eur, 19_300_000);
	assert.equal(root2026Comp.prev_year.source_plan_year, 2026);
	assert.equal(root2026Comp.prev_year.from_own_plan, true);

	// 2. Own plan also works for kind="unit" (plan 2026 prints 2025 previous_plan for unit-11101).
	const unit2026Comp = findNodeComparison(comp2026.default, "task", "unit-produktbudget-11101");
	assert.equal(unit2026Comp.prev_year.comparable, true);
	assert.equal(unit2026Comp.prev_year.amount_eur, 2_900_000);

	// 3. Planning column (2027) NEVER counts as a plan (neither for 2026 nor as prev_year of a 2028 plan).
	assert.equal(root2026Comp.same_year_other_basis.comparable, false);
	const tree2028 = indexLensTree({
		release,
		area,
		plan_year: 2028,
		lens: "task",
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: mkFigs([
					[2027, "planning", 20_500_000],
					[2028, "plan", 21_000_000],
				]),
			},
		],
	});
	const comp2028 = buildSyntheticComparisons({
		fiscalYear: 2028,
		budget: {
			...budget,
			years: [
				...budget.years,
				{
					fiscal_year: 2028,
					status: "plan",
					best: {
						plan_year: 2028,
						role: "plan",
						totals: { fiscal_year: 2028, role: "plan", income: 21_000_000, expenses: 21_000_000, result: 0 },
					},
					planned: {
						plan_year: 2028,
						role: "plan",
						totals: { fiscal_year: 2028, role: "plan", income: 21_000_000, expenses: 21_000_000, result: 0 },
					},
				},
			],
		},
		snapshots: new Map([
			...plansByYear,
			[
				2028,
				{
					planYear: 2028,
					columns: [
						{ column: 1, kind: "plan", role: "planning", fiscal_year: 2027 },
						{ column: 2, kind: "plan", role: "plan", fiscal_year: 2028 },
					],
					heldBack: 0,
					taskIndex: tree2028,
				},
			],
		]),
	});
	const root2028Comp = findNodeComparison(comp2028.default, "task", "root");
	assert.equal(root2028Comp.prev_year.comparable, false, "L4: 2027 planning column must never count as a plan");

	// 4. Cross-plan via Budget.years matches root/area/group by exact node id under task lens
	//    (2024 default = actual in plan 2026; same_year_other_basis = 2024 plan from plan 2025).
	const comp2024 = buildSyntheticComparisons({ fiscalYear: 2024, budget, snapshots: plansByYear });
	const area2024Comp = findNodeComparison(comp2024.default, "task", "area-1");
	assert.equal(area2024Comp.same_year_other_basis.comparable, true);
	assert.equal(area2024Comp.same_year_other_basis.amount_eur, 6_000_000);
	assert.equal(area2024Comp.same_year_other_basis.source_plan_year, 2025);
	assert.equal(area2024Comp.same_year_other_basis.from_own_plan, false);

	// 5. NEVER matches by label, code, key, or slug across plans!
	const renamedArea = tree2026.byId.get("area-renamed-id");
	const renamedComp = findNodeComparison(comp2024.default, "task", "area-renamed-id");
	assert.equal(renamedComp.same_year_other_basis.comparable, false);
	assert.equal(renamedComp.same_year_other_basis.reason, "missing_in_plan");

	// 6. Units and unassigned NEVER match across plans, even with identical id/slug/code/key!
	const unit2024Comp = findNodeComparison(comp2024.default, "task", "unit-produktbudget-11101");
	assert.equal(unit2024Comp.same_year_other_basis.comparable, false);
	assert.equal(unit2024Comp.same_year_other_basis.reason, "not_linked");

	const unassigned2026 = tree2026.byId.get("unassigned");
	const unassigned2024Comp = findNodeComparison(comp2024.default, "task", "unassigned");
	assert.equal(unassigned2024Comp.same_year_other_basis.comparable, false);
	assert.equal(unassigned2024Comp.same_year_other_basis.reason, "unassigned");

	// 7. Rule 2 (year before has only the other basis):
	//    a) 2024 plan (in plan 2025) -> 2023 has ONLY actual -> returns 2023 actual with same_basis=false.
	const area2024PlannedComp = findNodeComparison(comp2024.planned, "task", "area-1");
	assert.equal(area2024PlannedComp.prev_year.comparable, true);
	assert.equal(area2024PlannedComp.prev_year.basis, "actual");
	assert.equal(area2024PlannedComp.prev_year.same_basis, false);
	assert.equal(area2024PlannedComp.prev_year.amount_eur, 5_750_000);

	//    b) 2023 actual (in plan 2025) -> 2022 has ONLY plan (in plan 2022 via Budget.years) -> returns 2022 plan with same_basis=false.
	const comp2023 = buildSyntheticComparisons({ fiscalYear: 2023, budget, snapshots: plansByYear });
	const area2023Comp = findNodeComparison(comp2023.default, "task", "area-1");
	assert.equal(area2023Comp.prev_year.comparable, true);
	assert.equal(area2023Comp.prev_year.basis, "plan");
	assert.equal(area2023Comp.prev_year.same_basis, false);
	assert.equal(area2023Comp.prev_year.amount_eur, 5_200_000);

	// 8. Compare L1: preparePartsCompare distinguishes unmatched areas/groups (unavailableNotMatched) from units (unavailableUnits).
	const unmatchedIndex = indexLensTree({
		release,
		area,
		plan_year: 2026,
		lens: "task",
		nodes: [tree2026.root, { ...renamedArea, parent: "root" }, { ...unassigned2026, parent: "root" }],
	});
	const unmatchedPlans = new Map([...plansByYear, [2026, { ...snap2026, taskIndex: unmatchedIndex }]]);
	const unmatchedComp2024 = buildSyntheticComparisons({ fiscalYear: 2024, budget, snapshots: unmatchedPlans });
	const ctx2024Actual = {
		fiscalYear: 2024,
		viewMode: "default",
		isActual: true,
		hasBothViews: true,
		source: { plan_year: 2026, role: "actual", totals: tree2026.root.figures[0] },
		column: { fiscalYear: 2024, role: "actual" },
	};
	const unmatchedParts = preparePartsCompare(
		unmatchedComp2024.default,
		unmatchedIndex,
		unmatchedIndex.root,
		ctx2024Actual,
		"task",
		unmatchedPlans,
		"de",
	);
	assert.equal(unmatchedParts.hasComparable, false);
	assert.equal(unmatchedParts.unavailableSentence, de.compare.unavailableNotMatched);

	// 9. Compare L2: zero difference renders "unverändert" / "unchanged" with null diffExact/diffPct (never "0 €").
	const zeroNode = {
		id: "group-same",
		parent: "root",
		kind: "group",
		label: "Gleichbleibend",
		code: "1.9",
		unit: null,
		figures: mkFigs([
			[2025, "previous_plan", 500_000],
			[2026, "plan", 500_000],
		]),
	};
	const zeroIndex = indexLensTree({
		release,
		area,
		plan_year: 2026,
		lens: "task",
		nodes: [tree2026.root, zeroNode],
	});
	const zeroSnap = {
		planYear: 2026,
		columns: [
			{ column: 1, kind: "plan", role: "previous_plan", fiscal_year: 2025 },
			{ column: 2, kind: "plan", role: "plan", fiscal_year: 2026 },
		],
		heldBack: 0,
		taskIndex: zeroIndex,
	};
	const zeroPlans = new Map([[2026, zeroSnap]]);
	const zeroComp2026 = buildSyntheticComparisons({ fiscalYear: 2026, budget, snapshots: zeroPlans });
	const ctx2026Plan = {
		fiscalYear: 2026,
		viewMode: "default",
		isActual: false,
		hasBothViews: false,
		source: { plan_year: 2026, role: "plan", totals: tree2026.root.figures[2] },
		column: { fiscalYear: 2026, role: "plan" },
	};
	const zeroLeadDe = prepareLeadCompare(
		findNodeComparison(zeroComp2026.default, "task", "group-same"),
		2026,
		2026,
		zeroPlans,
		"de",
	);
	assert.equal(zeroLeadDe.length, 1);
	assert.equal(zeroLeadDe[0].diffText, de.compare.diffSame);
	assert.equal(zeroLeadDe[0].diffExact, null);
	assert.equal(zeroLeadDe[0].diffPct, null);
	const zeroPartsEn = preparePartsCompare(
		zeroComp2026.default,
		zeroIndex,
		zeroIndex.root,
		ctx2026Plan,
		"task",
		zeroPlans,
		"en",
	);
	assert.equal(zeroPartsEn.rows[0].prevYear.comparable, true);
	assert.equal(zeroPartsEn.rows[0].prevYear.diffShort, en.compare.diffSame);
	assert.equal(zeroPartsEn.rows[0].prevYear.diffExact, null);
	assert.equal(zeroPartsEn.rows[0].prevYear.diffPct, null);

	// 10. Review 2 M1: unavailableSentence must name the reason the rows actually have
	// (not_reported or unassigned), never falsely claiming an id mismatch (unavailableNotMatched).
	const unreportedGroup = {
		id: "group-finonly",
		parent: "root",
		kind: "group",
		label: "Nur Finanzplan",
		code: "1.8",
		unit: null,
		figures: [],
	};
	const unreportedChild = {
		id: "unit-finonly-1",
		parent: "group-finonly",
		kind: "unit",
		label: "Einheit ohne Ergebnisplan",
		code: "18101",
		unit: { slug: "produktbudget-18101", level: "Produkt", key: "18101", code: "18101" },
		figures: [],
	};
	const finOnlyIndex = indexLensTree({
		release,
		area,
		plan_year: 2026,
		lens: "task",
		nodes: [tree2026.root, unreportedGroup, unreportedChild],
	});
	const finOnlyPlans = new Map([[2026, { ...zeroSnap, taskIndex: finOnlyIndex }]]);
	const finOnlyComp2026 = buildSyntheticComparisons({ fiscalYear: 2026, budget, snapshots: finOnlyPlans });
	for (const locale of ["de", "en"]) {
		const res = preparePartsCompare(
			finOnlyComp2026.default,
			finOnlyIndex,
			unreportedGroup,
			ctx2026Plan,
			"task",
			finOnlyPlans,
			locale,
		);
		assert.equal(res.hasComparable, false);
		assert.notEqual(
			res.unavailableSentence,
			(locale === "de" ? de : en).compare.unavailableNotMatched,
			`${locale} M1: not_reported rows must not claim an id mismatch`,
		);
		assert.match(
			res.unavailableSentence,
			locale === "de" ? /nicht ausgewiesen|keine Zahlen/i : /not reported|no figures/i,
			`${locale} M1: unavailableSentence must name unreported figures (got "${res.unavailableSentence}")`,
		);
	}

	const unassignedOnlyIndex = indexLensTree({
		release,
		area,
		plan_year: 2026,
		lens: "task",
		nodes: [tree2026.root, { ...unassigned2026, parent: "root" }],
	});
	const unassignedPlans = new Map([
		[2026, { ...zeroSnap, taskIndex: unassignedOnlyIndex }],
		[2025, plansByYear.get(2025)],
		[2024, plansByYear.get(2024)],
	]);
	const unassignedComp2024 = buildSyntheticComparisons({ fiscalYear: 2024, budget, snapshots: unassignedPlans });
	for (const locale of ["de", "en"]) {
		const res = preparePartsCompare(
			unassignedComp2024.default,
			unassignedOnlyIndex,
			unassignedOnlyIndex.root,
			ctx2024Actual,
			"task",
			unassignedPlans,
			locale,
		);
		assert.equal(res.hasComparable, false);
		assert.notEqual(
			res.unavailableSentence,
			(locale === "de" ? de : en).compare.unavailableNotMatched,
			`${locale} M1: unassigned-only level must not claim an id mismatch`,
		);
		assert.match(
			res.unavailableSentence,
			locale === "de" ? /ohne Zuordnung/i : /unassigned|not assigned/i,
			`${locale} M1: unavailableSentence must name unassigned (got "${res.unavailableSentence}")`,
		);
	}
});

test("Requirements 1–12: fixture build verifies lead comparisons, parts comparison table, exact amounts, held-back marks, mobile CSS, trend pages, view switches, unlinked-years notes, and complete removal of old switch/period code", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-compare-"));

	try {
		runAstroBuild(fixtureApiRoot, distDir);

		const allDistFiles = await collectFiles(distDir);
		const htmlFiles = allDistFiles.filter((f) => f.endsWith(".html"));
		const cssFiles = allDistFiles.filter((f) => f.endsWith(".css"));
		const fileCss = (await Promise.all(cssFiles.map((f) => readFile(path.join(distDir, f), "utf8")))).join("\n");
		// Astro inlines a small style sheet into the pages that use it, so the
		// rules of a component are in the CSS files or in a page's <style>.
		const pagesWithStyles = await Promise.all(
			allDistFiles.filter((f) => f.endsWith(".html")).map((f) => readFile(path.join(distDir, f), "utf8")),
		);
		const inlineCss = [
			...new Set(
				pagesWithStyles.flatMap((html) => [...html.matchAll(/<style\b[^>]*>([\s\S]*?)<\/style>/gi)].map((m) => m[1])),
			),
		].join("\n");
		const allCss = `${fileCss}\n${inlineCss}`;
		const cssRules = extractCssRules(allCss);

		// --- Requirement 7: CSS below 48 rem sets comparison table rows & cells to display: block, and no rule of the section sets width > 20 rem ---
		const compareBlockRulesBelow48 = cssRules.filter((r) => {
			if (!r.media || !/\.compare-table\b/.test(r.selector) || !/display\s*:\s*block\b/i.test(r.body)) {
				return false;
			}
			const m = r.media.match(/(?:max-width\s*:\s*|width\s*<=\s*)([\d.]+)rem/i);
			return m !== null && Number.parseFloat(m[1]) <= 48;
		});
		const combinedBlockSelectors = compareBlockRulesBelow48.map((r) => r.selector).join(", ");
		assert.match(
			combinedBlockSelectors,
			/\.compare-table\b[^,]*\btr\b/,
			"Req 7: below 48rem .compare-table tr must be display: block",
		);
		assert.match(
			combinedBlockSelectors,
			/\.compare-table\b[^,]*\btd\b/,
			"Req 7: below 48rem .compare-table td must be display: block",
		);
		assert.match(
			combinedBlockSelectors,
			/\.compare-table\b[^,]*\bth\b/,
			"Req 7: below 48rem .compare-table th must be display: block",
		);

		// Compare L3: check every rule belonging to CompareTable across all CSS length units against 20 rem (320 px).
		const compareTableSrc = await readFile(path.join(pkgRoot, "src/components/CompareTable.svelte"), "utf8");
		const compareClasses = [
			...new Set([...compareTableSrc.matchAll(/class="([^"]+)"/g)].flatMap((m) => m[1].split(/\s+/))),
		].filter((c) => c && !c.startsWith("{") && c !== "tnum" && c !== "sr-only" && c !== "link");
		const compareClassRe = new RegExp(
			`\\.(?:${compareClasses.map((c) => c.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})(?![\\w-])`,
		);
		const checkCompareWidthViolation = (selector, body) => {
			for (const wm of body.matchAll(/(?:^|;)\s*(?:min-|max-)?width\s*:\s*([^;]+)/gi)) {
				const val = wm[1].trim();
				if (/^(?:auto|0|none|fit-content|max-content|min-content|inherit|initial|unset)$/i.test(val)) continue;
				const unitMatch = val.match(/^([\d.]+)(%|rem|em|ch|px|vw|dvw|svw|lvw|cqi|cqw|cm|mm|in|pt|pc)$/i);
				if (!unitMatch) {
					return `rule "${selector}" uses unverified width expression "${val}" (must be a safe keyword or plain length <= 320px / 100%)`;
				}
				const n = Number.parseFloat(unitMatch[1]);
				const unit = unitMatch[2].toLowerCase();
				const pxEquiv =
					unit === "rem" || unit === "em"
						? n * 16
						: unit === "ch"
							? n * 8
							: unit === "px"
								? n
								: unit === "%" ||
										unit === "vw" ||
										unit === "dvw" ||
										unit === "svw" ||
										unit === "lvw" ||
										unit === "cqi" ||
										unit === "cqw"
									? (n / 100) * 320
									: unit === "cm"
										? (n * 96) / 2.54
										: unit === "mm"
											? (n * 96) / 25.4
											: unit === "in"
												? n * 96
												: unit === "pt"
													? (n * 96) / 72
													: n * 16;
				if (pxEquiv > 320) {
					return `rule "${selector}" sets width "${val}" (${Math.round(pxEquiv)}px > 320px / 20rem)`;
				}
			}
			return null;
		};
		// Self-test the width guard against every unit family and CSS math expressions so none can pass silently (L3, Review 1 L6).
		for (const bad of [
			"min-width: 24rem",
			"width: 24em",
			"min-width: 45ch",
			"width: 350px",
			"min-width: 110vw",
			"min-width: 120%",
			"min-width: calc(30rem + 1px)",
			"min-width: max(25rem, 100%)",
			"width: clamp(18rem, 60vw, 40rem)",
		]) {
			assert.ok(checkCompareWidthViolation(".compare-table", bad), `L3/L6 self-test must catch "${bad}"`);
		}
		const compareSectionRules = cssRules.filter((r) => compareClassRe.test(r.selector));
		assert.ok(compareSectionRules.length >= 4, "Req 7: expected comparison section CSS rules in built bundle");
		for (const rule of compareSectionRules) {
			const violation = checkCompareWidthViolation(rule.selector, rule.body);
			assert.equal(violation, null, `Req 7 & L3: ${violation}`);
		}

		// --- Requirement 11: source files & all built HTML contain NO period selects, PeriodScript, PictureSwitchScript, or <select> ---
		const srcFiles = await collectFiles(path.join(pkgRoot, "src"));
		for (const rel of srcFiles) {
			assert.doesNotMatch(rel, /PeriodScript|PictureSwitchScript/i, `Req 11: ${rel} must not exist`);
			if (!/\.(astro|svelte|ts|js|mjs|css)$/.test(rel)) continue;
			const content = await readFile(path.join(pkgRoot, "src", rel), "utf8");
			assert.doesNotMatch(
				content,
				/PeriodScript|PictureSwitchScript|data-pic-choice|data-period-from|data-period-to|haushalt-picture|<select\b/i,
				`Req 11: src/${rel} must not contain removed switch or period code`,
			);
			// Rule check: no component imports a catalogue or a formatter.
			if (rel.startsWith("components/")) {
				assert.doesNotMatch(
					content,
					/from\s+["'][^"']*(?:copy|format)/,
					`Component boundary: src/${rel} must not import catalogue or formatter`,
				);
			}
		}

		for (const rel of htmlFiles) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			assert.doesNotMatch(html, /<select\b/i, `Req 11: ${rel} must hold no <select>`);
			assert.doesNotMatch(
				html,
				/data-pic-choice|data-period-from|data-period-to|haushalt-picture/i,
				`Req 11: ${rel} must hold no PeriodScript or PictureSwitchScript markers`,
			);
		}

		// --- Requirement 9: `/` links `/verlauf/aufgabe/` and `/en/` links `/en/trend/task/` ---
		for (const [locale, homeRoute, expectedTrend] of [
			["de", "/", "/verlauf/aufgabe/"],
			["en", "/en/", "/en/trend/task/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, homeRoute), "utf8");
			assert.ok(html.includes(`href="${expectedTrend}"`), `Req 9 (${locale}): ${homeRoute} must link ${expectedTrend}`);
		}

		// --- Requirements 1, 2, 3, 4, 5, 6: Concrete fixture pages ---
		// 1) /2024/ (actual from plan 2026 held_back=1; has both bases; parts: area-1, area-2, unassigned)
		for (const [locale, route, sectionId, notComparableText, plannedWord, actualWord] of [
			["de", "/2024/", "vergleich", "nicht vergleichbar", "geplant", "vorläufiges ergebnis"],
			["en", "/en/2024/", "comparison", "not comparable", "planned", "provisional result"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");

			// hh-web-totals Req 2: <dl data-lead-compare> stands after the ranked list and before the flow picture.
			const idxListEnd = html.indexOf('class="rank-sum');
			const dlMatch = html.match(/<dl\b[^>]*data-lead-compare[^>]*>([\s\S]*?)<\/dl>/i);
			assert.ok(dlMatch, `${route}: Req 3 — missing <dl data-lead-compare>`);
			assert.ok(
				idxListEnd > 0 && html.indexOf("data-lead-compare") > idxListEnd,
				`${route}: hh-web-totals Req 2 — <dl> must stand after ranked list`,
			);
			assert.match(dlMatch[1], /data-compare-entry="other-basis"/, `${route}: Req 3 — missing other-basis entry`);
			assert.match(dlMatch[1], /data-compare-entry="prev-year"/, `${route}: Req 3 — missing prev-year entry`);
			assert.ok(dlMatch[1].toLowerCase().includes(plannedWord), `${route}: Req 3 — other-basis names "${plannedWord}"`);
			assert.ok(dlMatch[1].toLowerCase().includes(actualWord), `${route}: Req 3 — year-before names "${actualWord}"`);
			// Req 5: exact amounts in title and sr-only on all rounded amounts in <dl>.
			assertExactTitlesAndSrOnly(dlMatch[1], `${route} lead-compare`);
			// Req 6: plan 2026 has held_back=1 -> diffs carry warning mark and NO %.
			assert.ok(dlMatch[1].includes("⚠"), `${route}: Req 6 — held_back=1 diffs must carry warning mark`);
			assert.equal(dlMatch[1].includes("%"), false, `${route}: Req 6 — held_back=1 diffs must carry no %`);

			// Req 4 + hh-web-order Req 4: comparison table sits inside a closed <details> directly below the
			// list (no jump link above the ranked list), with caption, scoped headers, CSV link with exact values,
			// other-basis col present, and unassigned saying "nicht vergleichbar" + reason (never "0").
			assert.doesNotMatch(html, /data-compare-jump/, `${route}: hh-web-order Req 4 — no compare jump link`);
			const detailsMatch = html.match(/<details\b([^>]*data-compare-details[^>]*)>([\s\S]*?)<\/details>/i);
			assert.ok(detailsMatch, `${route}: hh-web-order Req 4 — comparison table must sit in <details>`);
			assert.doesNotMatch(
				detailsMatch[1],
				/\bopen\b/i,
				`${route}: hh-web-order Req 4 — comparison <details> must start closed`,
			);
			const tableMatch = detailsMatch[2].match(/<table\b[^>]*data-compare-table[^>]*>([\s\S]*?)<\/table>/i);
			assert.ok(html.includes(`id="${sectionId}"`), `${route}: Req 4 — missing container #${sectionId}`);
			assert.ok(tableMatch, `${route}: Req 4 — missing comparison table`);
			assert.match(
				detailsMatch[2],
				/data-compare-csv/,
				`${route}: hh-web-order Req 4 — CSV link inside comparison fold`,
			);
			assert.match(tableMatch[1], /<caption\b[^>]*>[\s\S]+?<\/caption>/i, `${route}: Req 4 — table needs caption`);
			const colHeaders = [...tableMatch[1].matchAll(/<th\b[^>]*scope="col"[^>]*>([\s\S]*?)<\/th>/gi)].map((m) =>
				stripTags(m[1]),
			);
			assert.equal(
				colHeaders.length,
				4,
				`${route}: Req 4 — 2024 has both bases so table has 4 columns (part, current, other basis, year before)`,
			);
			assertExactTitlesAndSrOnly(tableMatch[1], `${route} compare-table`);
			// Unassigned row must say "nicht vergleichbar"/"not comparable" + reason, never bare "0" / "0 €" / "€0".
			const unassignedRow = tableMatch[1].match(/<tr\b[^>]*data-compare-row="unassigned"[^>]*>([\s\S]*?)<\/tr>/i);
			assert.ok(unassignedRow, `${route}: Req 4 — missing unassigned row`);
			assert.ok(
				unassignedRow[1].includes(notComparableText),
				`${route}: Req 4 — unassigned must say "${notComparableText}"`,
			);
			// Compare L2: check stripped cell text on every other-basis/prev-year cell so nested spans cannot hide bare zero.
			for (const cm of tableMatch[1].matchAll(
				/<td\b[^>]*data-compare-cell="(?:other-basis|prev-year)"[^>]*>([\s\S]*?)<\/td>/gi,
			)) {
				const cellText = stripTags(cm[1]);
				assert.doesNotMatch(
					cellText,
					/(?:^|\s)[+−-]?0(?:\s*€|\b)|€\s*0\b/,
					`${route}: Req 4 & L2 — compare cell must never render bare zero ("${cellText}")`,
				);
			}

			// Req 9 + hh-web-yearnav Req 7: "Über die Jahre" / "Over the years" is a link at the picture's caption
			// linking to #jahr-2024 (replaces the old ViewSwitch pill bar).
			const trendLinkMatch = html.match(/<a\b([^>]*data-picture-trend-link[^>]*)>([\s\S]*?)<\/a>/i);
			assert.ok(trendLinkMatch, `${route}: Req 9 — missing picture caption link to Over the years`);
			const trendLinkHref = trendLinkMatch[1].match(/\bhref="([^"]+)"/i)?.[1];
			assert.equal(
				stripTags(trendLinkMatch[2]).replace(/\s*→$/, ""),
				locale === "de" ? "Über die Jahre" : "Over the years",
			);
			assert.equal(trendLinkHref, `${trendRoute(locale)}#jahr-2024`);
		}

		// 2) /2025/ (plan only, source plan 2025 held_back=0 -> NO other-basis col, clean year-before 2024 WITH % and NO ⚠!)
		for (const route of ["/2025/", "/en/2025/"]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const dlMatch = html.match(/<dl\b[^>]*data-lead-compare[^>]*>([\s\S]*?)<\/dl>/i);
			assert.ok(dlMatch, `${route}: Req 3 — missing <dl> for 2024 year-before`);
			assert.doesNotMatch(
				dlMatch[1],
				/data-compare-entry="other-basis"/,
				`${route}: Req 3 — 2025 has no actual so other-basis entry is absent`,
			);
			assert.match(dlMatch[1], /data-compare-entry="prev-year"/, `${route}: Req 3 — 2025 has 2024 year-before`);
			assert.equal(dlMatch[1].includes("⚠"), false, `${route}: Req 6 — clean plan 2025 (held_back=0) carries no ⚠`);
			assert.ok(dlMatch[1].includes("%"), `${route}: Req 3 — clean diff includes per cent`);
			assertExactTitlesAndSrOnly(dlMatch[1], `${route} lead-compare`);

			const tableMatch = html.match(/<table\b[^>]*data-compare-table[^>]*>([\s\S]*?)<\/table>/i);
			assert.ok(tableMatch, `${route}: Req 4 — missing comparison table`);
			const colHeaders = [...tableMatch[1].matchAll(/<th\b[^>]*scope="col"[^>]*>([\s\S]*?)<\/th>/gi)].map((m) =>
				stripTags(m[1]),
			);
			assert.equal(colHeaders.length, 3, `${route}: Req 4 — plan-only year 2025 omits other-basis column (3 columns)`);
			assert.ok(tableMatch[1].includes("%"), `${route}: Req 6 — clean 2025 comparison table shows percentages`);
			assert.equal(tableMatch[1].includes("⚠"), false, `${route}: Req 6 — clean 2025 comparison table has no ⚠`);
		}

		// 3) /2024/plan/ (Rule 2 + hh-ui-notices Req 5 + Review 4 L2: year before 2023 has ONLY provisional actual -> shown with "vorläufig" / "provisional", no nested brackets, and NO difference!)
		for (const [route, actualWord, cellBasisWord] of [
			["/2024/plan/", "vorläufiges ergebnis", "vorläufig"],
			["/en/2024/plan/", "provisional result", "provisional"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const prevEntry = html.match(/<div\b[^>]*data-compare-entry="prev-year"[^>]*>([\s\S]*?)<\/div>/i);
			assert.ok(prevEntry, `${route}: Req 2 — 2023 actual-only year-before must appear`);
			assert.ok(
				prevEntry[1].toLowerCase().includes(actualWord),
				`${route}: Req 2 — must carry basis word "${actualWord}"`,
			);
			assert.doesNotMatch(
				prevEntry[1],
				/data-compare-diff/,
				`${route}: Req 2 — other-basis year-before must show NO difference`,
			);

			const prevCells = [...html.matchAll(/<td\b[^>]*data-compare-cell="prev-year"[^>]*>([\s\S]*?)<\/td>/gi)];
			assert.ok(prevCells.length >= 2, `${route}: Req 2 — expected prev-year cells`);
			for (const cell of prevCells) {
				assert.ok(cell[1].includes(cellBasisWord), `${route}: Req 2 — prev-year cell must carry "${cellBasisWord}"`);
				assert.doesNotMatch(cell[1], /data-compare-diff/, `${route}: Req 2 — prev-year cell must show NO difference`);
			}
		}

		// 4) Level pages whose parts are NOT comparable: /2024/aufgabe/group-1-1/ (units not linked -> Stage 3 reason moved to /methode/#units-across-years), /2023/ (no plan, no 2022)
		for (const [route, expectedSentence] of [
			["/2024/aufgabe/group-1-1/", null],
			["/en/2024/task/group-1-1/", null],
			["/2023/", de.compare.unavailableNoData],
			["/en/2023/", en.compare.unavailableNoData],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.doesNotMatch(
				html,
				/data-compare-table/,
				`${route}: Req 4 — no comparison table when no part is comparable`,
			);
			assert.doesNotMatch(html, /data-compare-jump/, `${route}: Req 4 — no jump link when no comparison table`);
			if (expectedSentence) {
				assert.ok(
					html.includes(expectedSentence),
					`${route}: Req 4 — must show catalogue sentence "${expectedSentence}"`,
				);
			} else {
				assert.doesNotMatch(
					html,
					/data-compare-unavailable/,
					`${route}: hh-ui-notices Req 9 — unit-unlinked reason moved to /methode/#units-across-years`,
				);
			}
		}

		// 5) Unit pages: keep link to same year by task; Stage 3 reason why units are not linked moved to /methode/#units-across-years.
		for (const [route, expectDl, expectedTaskHref] of [
			["/2025/einheit/produktbudget-11101/", true, "/2025/"],
			["/en/2025/unit/produktbudget-11101/", true, "/en/2025/"],
			["/2024/einheit/produktbudget-11101/", false, "/2024/"],
			["/en/2024/unit/produktbudget-11101/", false, "/en/2024/"],
			["/2024/plan/einheit/produktbudget-11101/", true, "/2024/plan/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			if (expectDl) {
				const dl = html.match(/<dl\b[^>]*data-lead-compare[^>]*>([\s\S]*?)<\/dl>/i);
				assert.ok(dl, `${route}: Req 3 — unit page must render lead-compare <dl> from own plan`);
				assertExactTitlesAndSrOnly(dl[1], `${route} unit lead-compare`);
			} else {
				assert.doesNotMatch(
					html,
					/data-lead-compare/,
					`${route}: Req 3 — unit page with no own-plan comparison omits <dl>`,
				);
			}
			const noteMatch = html.match(/<p\b[^>]*data-years-unlinked-note[^>]*>([\s\S]*?)<\/p>/i);
			assert.ok(noteMatch, `${route}: Req 10 — unit page must hold task-lens link`);
			assert.ok(
				noteMatch[1].includes(`href="${expectedTaskHref}"`),
				`${route}: Req 10 — must link same year by task (${expectedTaskHref})`,
			);
		}

		// 6) Department lens pages: keep link to same year by task (Stage 3 unlinked reason moved to /methode/), and NO view switch.
		for (const [route, expectedTaskHref] of [
			["/2026/amt/", "/2026/"],
			["/en/2026/department/", "/en/2026/"],
			["/2024/amt/", "/2024/"],
			["/en/2024/plan/department/", "/en/2024/plan/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.doesNotMatch(
				html,
				/data-picture-trend-link|data-view-switch/,
				`${route}: Req 9 — department page has no trend view link`,
			);
			const noteMatch = html.match(/<p\b[^>]*data-years-unlinked-note[^>]*>([\s\S]*?)<\/p>/i);
			assert.ok(noteMatch, `${route}: Req 10 — department page must hold task-lens link`);
			assert.ok(
				noteMatch[1].includes(`href="${expectedTaskHref}"`),
				`${route}: Req 10 — must link same year by task (${expectedTaskHref})`,
			);
		}

		// 7) Task-lens unit & unassigned level pages have NO trend page and NO view switch.
		for (const route of [
			"/2026/aufgabe/unassigned/",
			"/2026/aufgabe/unit-produktbudget-11201/",
			"/en/2026/task/unassigned/",
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			assert.doesNotMatch(
				html,
				/data-picture-trend-link|data-view-switch/,
				`${route}: Req 9 — unassigned/unit level has no trend view link`,
			);
		}
		for (const forbidden of [
			"/verlauf/aufgabe/unassigned/",
			"/verlauf/aufgabe/unit-produktbudget-11201/",
			"/en/trend/task/unassigned/",
			"/en/trend/task/unit-produktbudget-11201/",
		]) {
			await assert.rejects(() => access(routeToDistFile(distDir, forbidden)), `Req 8: ${forbidden} must not be built`);
		}

		// Compare L2: on /2024/aufgabe/area-1/ (where group-1-2 has identical 2024 actual and 2024 plan), zero diff renders "unverändert" / "unchanged" with no "0 €".
		for (const [route, sameWord] of [
			["/2024/aufgabe/area-1/", de.compare.diffSame],
			["/en/2024/task/area-1/", en.compare.diffSame],
		]) {
			const html = await readFile(routeToDistFile(distDir, route), "utf8");
			const tableMatch = html.match(/<table\b[^>]*data-compare-table[^>]*>([\s\S]*?)<\/table>/i);
			assert.ok(tableMatch, `${route}: L2 — missing comparison table`);
			assert.ok(
				tableMatch[1].includes(sameWord),
				`${route}: L2 — zero difference on group-1-2 must render "${sameWord}"`,
			);
			for (const dm of tableMatch[1].matchAll(/<span\b[^>]*data-compare-diff[^>]*>([\s\S]*?)<\/span>/gi)) {
				assert.doesNotMatch(
					stripTags(dm[1]),
					/(?:^|\s)[+−-]?0\s*€|€\s*0\b/,
					`${route}: L2 — diff span must never show 0 €`,
				);
			}
		}

		// Compare L5: every #jahr-YYYY fragment link in the entire built site must resolve to an id="jahr-YYYY" on its target page.
		for (const rel of htmlFiles) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			for (const a of parseAnchors(html)) {
				if (!a.href?.includes("#jahr-")) continue;
				const [targetPath, fragment] = a.href.split("#");
				const targetHtml = await readFile(routeToDistFile(distDir, targetPath), "utf8");
				assert.ok(
					targetHtml.includes(`id="${fragment}"`),
					`${rel}: L5 — link ${a.href} targets missing #${fragment} on ${targetPath}`,
				);
			}
		}

		// --- Requirements 8 & 9: Trend pages (/verlauf/aufgabe/[{id}/] and /en/trend/task/[{id}/]) ---
		const trendNodeSpecs = [
			{ id: "root", hasGroupParts: true, expectedChildIds: ["area-2", "area-1"] },
			{ id: "area-1", hasGroupParts: true, expectedChildIds: ["group-1-1", "group-1-2"] },
			{ id: "area-2", hasGroupParts: true, expectedChildIds: ["group-2-1"] },
			{ id: "group-1-1", hasGroupParts: false, expectedChildIds: [] },
			{ id: "group-1-2", hasGroupParts: false, expectedChildIds: [] },
			{ id: "group-2-1", hasGroupParts: false, expectedChildIds: [] },
		];

		for (const locale of ["de", "en"]) {
			const actualWord = locale === "de" ? "vorläufiges ergebnis" : "provisional result";
			const partActualWord = locale === "de" ? "tatsächlich" : "actual";
			const plannedWord = locale === "de" ? "geplant" : "planned";
			const inflationPhrase = locale === "de" ? "nicht preisbereinigt" : "not adjusted for inflation";

			for (const spec of trendNodeSpecs) {
				const route = trendRoute(locale, spec.id === "root" ? undefined : spec.id);
				const html = await readFile(routeToDistFile(distDir, route), "utf8");

				// 1 h1
				assert.equal([...html.matchAll(/<h1\b[^>]*>[\s\S]*?<\/h1>/gi)].length, 1, `${route}: Req 8 — exactly one <h1>`);

				// Lead naming newest result & newest plan, each with its word, and NO difference between them.
				const leadMatch = html.match(/<p\b[^>]*data-trend-lead[^>]*>([\s\S]*?)<\/p>/i);
				assert.ok(leadMatch, `${route}: Req 8 — missing trend lead`);
				const leadText = stripTags(leadMatch[1]);
				assert.ok(leadText.toLowerCase().includes(actualWord), `${route}: Req 8 — lead names "${actualWord}"`);
				assert.ok(leadText.toLowerCase().includes(plannedWord), `${route}: Req 8 — lead names "${plannedWord}"`);
				assert.ok(
					leadText.includes("2024") && leadText.includes("2026"),
					`${route}: Req 8 — lead names newest actual (2024) and newest plan (2026)`,
				);
				assert.doesNotMatch(
					leadText,
					/(?:%|mehr|weniger|more|less|[+−]\s*\d)/i,
					`${route}: Req 8 — lead must hold NO difference between newest result and newest plan: "${leadText}"`,
				);

				// Req 9 + hh-web-yearnav Req 7: trend page carries "Verteilung {year}" / "Distribution {year}" link at the picture's caption.
				const distLinkMatch = html.match(/<a\b([^>]*data-picture-distribution-link[^>]*)>([\s\S]*?)<\/a>/i);
				assert.ok(distLinkMatch, `${route}: Req 9 — trend page missing distribution link at picture caption`);
				const distLinkHref = distLinkMatch[1].match(/\bhref="([^"]+)"/i)?.[1];
				const expectedLevelHref =
					spec.id === "root"
						? locale === "de"
							? "/2026/"
							: "/en/2026/"
						: locale === "de"
							? `/2026/aufgabe/${spec.id}/`
							: `/en/2026/task/${spec.id}/`;
				assert.equal(distLinkHref, expectedLevelHref, `${route}: Req 9 — links to node level in newest year`);
				assert.equal(
					stripTags(distLinkMatch[2]).replace(/\s*→$/, ""),
					locale === "de" ? "Verteilung 2026" : "Distribution 2026",
					`${route}: Req 9 — distribution link text`,
				);

				// Figure as in hh-web-overview rule 3 + hh-web-picture req 11 (clickable year columns linking to level in that year)
				const figMatch = html.match(/<figure\b[^>]*data-years-chart[^>]*>([\s\S]*?)<\/figure>/i);
				assert.ok(figMatch, `${route}: Req 8 — missing years chart figure`);
				const desktopSvgHtml =
					figMatch[1].match(/<svg\b[^>]*years-svg-desktop[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? figMatch[1];
				const figAnchors = parseAnchors(desktopSvgHtml);
				assert.equal(figAnchors.length, 4, `${route}: Req 11 — every present year column in figure must be a link`);
				for (const yr of [2023, 2024, 2025, 2026]) {
					const expectedYrHref =
						spec.id === "root"
							? locale === "de"
								? `/${yr}/`
								: `/en/${yr}/`
							: locale === "de"
								? `/${yr}/aufgabe/${spec.id}/`
								: `/en/${yr}/task/${spec.id}/`;
					assert.ok(
						figAnchors.some((a) => a.href === expectedYrHref),
						`${route}: Req 11 — year column ${yr} must link to ${expectedYrHref}`,
					);
				}
				assert.ok(figMatch[1].includes(inflationPhrase), `${route}: Req 8 — figure caption includes inflation phrase`);
				assert.match(figMatch[1], /year-bar is-actual/, `${route}: Req 8 — figure has actual bar class`);
				assert.match(figMatch[1], /year-bar is-plan/, `${route}: Req 8 — figure has plan bar class`);

				// Table with one row per fiscal year (2026, 2025, 2024, 2023), id="jahr-{year}", link to level, actual/planned/diff/sources
				const tableMatch = html.match(/<table\b[^>]*data-trend-years-table[^>]*>([\s\S]*?)<\/table>/i);
				assert.ok(tableMatch, `${route}: Req 8 — missing trend years table`);
				for (const yr of [2026, 2025, 2024, 2023]) {
					const rowMatch = tableMatch[1].match(new RegExp(`<tr\\b[^>]*id="jahr-${yr}"[^>]*>([\\s\\S]*?)<\\/tr>`, "i"));
					assert.ok(rowMatch, `${route}: Req 8 — missing row id="jahr-${yr}"`);
					const expectedYrHref =
						spec.id === "root"
							? locale === "de"
								? `/${yr}/`
								: `/en/${yr}/`
							: locale === "de"
								? `/${yr}/aufgabe/${spec.id}/`
								: `/en/${yr}/task/${spec.id}/`;
					assert.ok(
						rowMatch[1].includes(`href="${expectedYrHref}"`),
						`${route}: Req 8 — row ${yr} links to ${expectedYrHref}`,
					);
				}

				// Parts list vs units sentence
				if (spec.hasGroupParts) {
					const partsUl = html.match(/<ul\b[^>]*data-trend-parts[^>]*>([\s\S]*?)<\/ul>/i);
					assert.ok(partsUl, `${route}: Req 8 — node with area/group parts must render parts list`);
					assert.doesNotMatch(html, /data-trend-units-note/, `${route}: Req 8 — must not show units note`);
					for (const childId of spec.expectedChildIds) {
						const childLi = partsUl[1].match(
							new RegExp(`<li\\b[^>]*data-trend-part="${childId}"[^>]*>([\\s\\S]*?)<\\/li>`, "i"),
						);
						assert.ok(childLi, `${route}: Req 8 — missing part ${childId}`);
						assert.ok(
							childLi[1].includes(`href="${trendRoute(locale, childId)}"`),
							`${route}: Req 8 — part ${childId} links to its own trend page`,
						);
						const partText = stripTags(childLi[1]).toLowerCase();
						assert.ok(
							partText.includes(actualWord),
							`${route}: Req 8 / M6 — preliminary trend part must use provisional label "${actualWord}"`,
						);
						assert.ok(
							!partText.includes(partActualWord),
							`${route}: Req 8 / M6 — preliminary trend part must not use "${partActualWord}"`,
						);
						assert.ok(partText.includes(plannedWord), `${route}: Req 8 — part names newest plan`);
						const spark = childLi[1].match(/<svg\b[^>]*data-trend-spark[^>]*>([\s\S]*?)<\/svg>/i);
						assert.ok(spark, `${route}: Req 8 — part ${childId} missing sparkline SVG`);
						const sparkTitleMatch = spark[1].match(/<title\b[^>]*>([\s\S]+?)<\/title>/i);
						assert.ok(sparkTitleMatch, `${route}: Req 8 — sparkline needs text alt`);
						assert.ok(
							!sparkTitleMatch[1].toLowerCase().includes(partActualWord),
							`${route}: Req 8 / M6 — preliminary sparkline alt must not use "${partActualWord}": "${sparkTitleMatch[1]}"`,
						);
					}
				} else {
					assert.doesNotMatch(
						html,
						/data-trend-parts/,
						`${route}: Req 8 — group whose parts are units holds no parts list`,
					);
					assert.doesNotMatch(
						html,
						/data-trend-units-note/,
						`${route}: hh-ui-notices Req 9 — Stage 3 units-unlinked sentence moved to /methode/#units-across-years`,
					);
				}

				// Source line (hh-web-overview rule 7 & hh-ui-notices L7: one visible line + "Für Fachleute" fold with data/CSV links)
				const srcLine = html.match(/<aside\b[^>]*data-trend-source[^>]*>([\s\S]*?)<\/aside>/i);
				assert.ok(srcLine, `${route}: Req 8 — missing source line`);
				assert.ok(
					srcLine[1].includes("2025") && srcLine[1].includes("2026"),
					`${route}: Req 8 — source line names all plans`,
				);
				const srcAnchors = parseAnchors(srcLine[1]);
				assert.ok(
					srcAnchors.some((a) => a.href === routes.data[locale]),
					`${route}: Req 8 — source line links data page`,
				);
				const csvAnchor = srcAnchors.find(
					(a) => a.href?.startsWith("data:text/csv;charset=utf-8,") && a.download?.endsWith(".csv"),
				);
				assert.ok(csvAnchor, `${route}: Req 8 — source line offers CSV download`);
			}
		}
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});

test("Requirements 2, 6, 8: 12-year synthetic fixture caps trend-part sparklines at 10 newest years and verifies clean vs held_back and reverse other-basis year-before", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-compare-12y-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");

	try {
		const ars = "999990000012";
		const area = { ars, name: "Langdorf" };
		const release = { label: "2026-12-17.1", released_at: "2026-12-17T10:00:00Z", licence: "CC-BY-4.0" };
		const budgetDir = path.join(apiDir, "v1/budget");
		const arsDir = path.join(budgetDir, ars);
		await mkdir(arsDir, { recursive: true });

		// 12 fiscal years: 2015..2026, via 12 plans (2015..2026).
		// Plan 2026 has held_back=0 (clean), plan 2024 has held_back=4.
		// Fiscal year 2015 is plan-only, 2016..2024 are actual (each printed in plan y+2) + planned, 2025..2026 are plan-only.
		const planYears = Array.from({ length: 12 }, (_, i) => 2015 + i).reverse();
		await writeFile(
			path.join(apiDir, "v1/budget.json"),
			JSON.stringify({ release, budgets: [{ area, plan_years: planYears }] }),
			"utf8",
		);

		const plans = [];
		const documents = [];
		for (const py of planYears) {
			const heldBack = py === 2024 ? 4 : 0;
			const doc = {
				plan_year: py,
				kind: "budget_plan",
				title: `Haushaltsplan ${py} der Gemeinde Langdorf`,
				official_url: `https://example.invalid/langdorf/haushalt-${py}.pdf`,
				sha256: String(py).padStart(64, "0"),
				pages: 50,
				fetched_at: `${py}-01-10T08:00:00Z`,
				tables: 8,
				held_back: heldBack,
			};
			documents.push(doc);

			// Each plan prints (py - 2) actual (for py >= 2018) and py plan.
			// Make fiscal year 2021 (actual printed in plan 2023) match its 2021 plan exactly (zero diff) for Review 2 L1.
			const colSpecs = [];
			if (py >= 2018) {
				const actualExpenses = py === 2023 ? 8_250_000 + (2021 - 2015) * 100_000 : 8_000_000 + (py - 2015) * 100_000;
				colSpecs.push({ fiscalYear: py - 2, role: "actual", expenses: actualExpenses });
			}
			colSpecs.push({ fiscalYear: py, role: "plan", expenses: 8_250_000 + (py - 2015) * 100_000 });

			const cols = colSpecs.map((c, idx) => ({
				column: idx + 1,
				kind: c.role === "actual" ? "result" : "plan",
				role: c.role,
				fiscal_year: c.fiscalYear,
			}));
			const totals = colSpecs.map((c) => ({
				fiscal_year: c.fiscalYear,
				role: c.role,
				income: c.expenses + 200_000,
				expenses: c.expenses,
				result: 200_000,
			}));
			plans.push({ plan_year: py, document: doc, units: 1, totals });

			const planDir = path.join(arsDir, "plans", String(py));
			await mkdir(path.join(planDir, "lenses"), { recursive: true });
			await mkdir(path.join(planDir, "units"), { recursive: true });
			await writeFile(
				path.join(arsDir, "plans", `${py}.json`),
				JSON.stringify({
					release,
					area,
					plan_year: py,
					document: doc,
					units: 1,
					columns: cols,
					totals,
					lenses: ["task"],
				}),
				"utf8",
			);

			const unitRef = {
				slug: "produktbudget-11101",
				level: "Produktbudget",
				key: "11101",
				code: "1.1.1",
				name: "Verwaltung",
			};
			const nodes = [
				{ id: "root", parent: null, kind: "root", label: "Gesamthaushalt", code: null, unit: null, figures: totals },
				{
					id: "area-1",
					parent: "root",
					kind: "area",
					label: "Innere Verwaltung",
					code: "1",
					unit: null,
					figures: totals,
				},
				{
					id: "group-1-1",
					parent: "area-1",
					kind: "group",
					label: "Steuerung",
					code: "1.1",
					unit: null,
					figures: totals,
				},
				{
					id: "unit-produktbudget-11101",
					parent: "group-1-1",
					kind: "unit",
					label: "Verwaltung",
					code: "1.1.1",
					unit: unitRef,
					figures: totals,
				},
			];
			await writeFile(
				path.join(planDir, "lenses/task.json"),
				JSON.stringify({ release, area, plan_year: py, lens: "task", nodes }),
				"utf8",
			);
			await writeFile(
				path.join(planDir, "units/produktbudget-11101.json"),
				JSON.stringify({
					release,
					area,
					plan_year: py,
					document: doc,
					unit: unitRef,
					trails: {
						task: [
							{ id: "root", kind: "root", label: "Gesamthaushalt" },
							{ id: "area-1", kind: "area", label: "Innere Verwaltung" },
							{ id: "group-1-1", kind: "group", label: "Steuerung" },
							{ id: "unit-produktbudget-11101", kind: "unit", label: "Verwaltung" },
						],
						department: [
							{ id: "root", kind: "root", label: "Gesamthaushalt" },
							{ id: "unit-produktbudget-11101", kind: "unit", label: "Verwaltung" },
						],
					},
					children: [],
					tables: [
						{
							statement: "result",
							part: 1,
							detailed: false,
							pages: [5],
							check: "exact",
							columns: cols,
							lines: [
								{
									row: 18,
									item: null,
									breakdown: null,
									total: true,
									groups: [],
									label: "Summe der Aufwendungen",
									page: 5,
									amounts: totals.map((t) => t.expenses),
								},
							],
						},
					],
				}),
				"utf8",
			);
		}

		const years = computeFiscalYears(plans);
		await writeFile(path.join(budgetDir, `${ars}.json`), JSON.stringify({ release, area, plans, years }), "utf8");
		await writeFile(path.join(arsDir, "documents.json"), JSON.stringify({ release, area, documents }), "utf8");

		await enrichApiDir(apiDir);
		runAstroBuild(apiDir, outDir);

		// Req 8 & L6: trend page /verlauf/aufgabe/ has 12 rows in table, clean CSV diffPct is plain numeric, and part sparkline has AT MOST 10 points (2017..2026)!
		const trendRootDe = await readFile(routeToDistFile(outDir, "/verlauf/aufgabe/"), "utf8");
		const trendSrcLine = trendRootDe.match(/<aside\b[^>]*data-trend-source[^>]*>([\s\S]*?)<\/aside>/i)?.[1] ?? "";
		const trendCsvAnchor = parseAnchors(trendSrcLine).find(
			(a) => a.href?.startsWith("data:text/csv;charset=utf-8,") && a.download?.endsWith(".csv"),
		);
		assert.ok(trendCsvAnchor, "L6: missing trend CSV download");
		const trendCsvRaw = decodeURIComponent(trendCsvAnchor.href.split(",").slice(1).join(",").replaceAll("&amp;", "&"));
		assert.equal(trendCsvRaw.startsWith("\uFEFF"), true, "Req 12: trend CSV must start with UTF-8 BOM");
		const trendCsvLines = trendCsvRaw.slice(1).trimEnd().split("\n");
		const csv2023 = trendCsvLines.find((line) => line.startsWith("2023,"));
		assert.ok(csv2023, "L6: missing 2023 row in trend CSV");
		const pctCol = csv2023.split(",")[4];
		assert.match(pctCol, /^-?\d+(?:\.\d+)?$/, `L6: trend CSV diffPct must be plain numeric, got "${pctCol}"`);
		const trendRows = [...trendRootDe.matchAll(/<tr\b[^>]*id="jahr-(\d{4})"/g)];
		assert.equal(trendRows.length, 12, "Req 8: trend table must have all 12 fiscal years");

		// Review 2 L1: a zero-diff year in the trend table must say "unverändert" / "unchanged", never bare "0 €" or "€0".
		const trendRootEn = await readFile(routeToDistFile(outDir, "/en/trend/task/"), "utf8");
		for (const [locale, html, expectedWord] of [
			["de", trendRootDe, "unverändert"],
			["en", trendRootEn, "unchanged"],
		]) {
			const row2021 = html.match(/<tr\b[^>]*id="jahr-2021"[^>]*>([\s\S]*?)<\/tr>/i)?.[1] ?? "";
			const diffCell = row2021.match(/<td\b[^>]*data-trend-diff[^>]*>([\s\S]*?)<\/td>/i)?.[1] ?? "";
			const plain = diffCell
				.replace(/<[^>]+>/g, " ")
				.replace(/\s+/g, " ")
				.trim();
			assert.ok(
				plain.includes(expectedWord),
				`${locale} L1: zero-diff trend row must say "${expectedWord}" (got "${plain}")`,
			);
			assert.doesNotMatch(
				plain,
				/(?:0\s*€|€\s*0|0,0\s*%|0\.0\s*%)/,
				`${locale} L1: zero-diff trend row must not print 0 € or 0%`,
			);
		}
		const sparkMatch = trendRootDe.match(/<svg\b[^>]*data-trend-spark="area-1"[^>]*>([\s\S]*?)<\/svg>/i);
		assert.ok(sparkMatch, "Req 8: missing area-1 sparkline on /verlauf/aufgabe/");
		const sparkYears = [...sparkMatch[1].matchAll(/data-point-year="(\d{4})"/g)].map((m) => Number.parseInt(m[1], 10));
		assert.equal(sparkYears.length, 10, "Req 8: part sparkline must plot at most the 10 newest years");
		assert.deepEqual(sparkYears, [2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026]);

		// Req 2 (reverse direction): /2016/ is actual (from plan 2018), while 2015 is plan-only!
		// So on /2016/, year before (2015) is shown with "geplant" and NO difference.
		const de2016 = await readFile(routeToDistFile(outDir, "/2016/"), "utf8");
		const prev2015 = de2016.match(/<div\b[^>]*data-compare-entry="prev-year"[^>]*>([\s\S]*?)<\/div>/i);
		assert.ok(prev2015, "Req 2: /2016/ must show 2015 plan-only year-before");
		assert.ok(prev2015[1].toLowerCase().includes("geplant"), "Req 2: 2015 must carry word 'geplant'");
		assert.doesNotMatch(prev2015[1], /data-compare-diff/, "Req 2: 2015 plan-only year-before must show NO difference");

		// Req 6: /2022/ (actual from plan 2024 held_back=4) carries ⚠ and NO %, while /2023/ (actual from plan 2025 held_back=0, vs 2023 plan held_back=0) has NO ⚠ and HAS % on other-basis!
		const de2022 = await readFile(routeToDistFile(outDir, "/2022/"), "utf8");
		const dl2022 = de2022.match(/<dl\b[^>]*data-lead-compare[^>]*>([\s\S]*?)<\/dl>/i);
		assert.ok(dl2022?.[1].includes("⚠") && dl2022[1].includes("4 Tabellen zurückgehalten"));
		assert.equal(dl2022[1].includes("%"), false, "Req 6: held_back=4 diff carries no %");

		const de2023 = await readFile(routeToDistFile(outDir, "/2023/"), "utf8");
		const ob2023 = de2023.match(/<div\b[^>]*data-compare-entry="other-basis"[^>]*>([\s\S]*?)<\/div>/i);
		assert.ok(ob2023, "Req 3: /2023/ has 2023 planned");
		assert.equal(ob2023[1].includes("⚠"), false, "Req 6: clean 2023 other-basis has no ⚠");
		assert.ok(ob2023[1].includes("%"), "Req 6: clean 2023 other-basis shows %");
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Requirement 12: docs/ideas/haushalt-portal.md updates rule 3, rule 6 and views table for comparison & Over the years", async () => {
	const doc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	const norm = (s) => s.replace(/\s+/g, " ");

	const rule3 = norm(doc.split("\n3. ")[1]?.split("\n4. ")[0] ?? "");
	assert.match(rule3, /Verteilung/i, "Req 12: rule 3 must name Verteilung");
	assert.match(rule3, /Über die Jahre/i, "Req 12: rule 3 must name Über die Jahre");
	assert.match(
		rule3,
		/one unified control bar|picture's caption/i,
		"Req 12: rule 3 describes control bar and caption link",
	);

	const rule6 = norm(doc.split("\n6. ")[1]?.split("\n7. ")[0] ?? "");
	assert.doesNotMatch(rule6, /period the reader chooses/i, "Req 12: rule 6 must replace chosen-period paragraph");
	assert.match(rule6, /same year's other basis/i, "Req 12: rule 6 names same year's other basis");
	assert.match(rule6, /year before on the same basis/i, "Req 12: rule 6 names year before on the same basis");
	assert.match(rule6, /course over all years is a page of its own/i, "Req 12: rule 6 names course over all years page");
	assert.match(rule6, /free period is not offered/i, "Req 12: rule 6 states no free period");
	assert.match(
		rule6,
		/difference is drawn only between figures of the same kind/i,
		"Req 12: rule 6 states same-kind differences only",
	);

	const viewsSection = doc.split("## The views")[1]?.split("## ")[0] ?? "";
	assert.match(
		viewsSection,
		/\*\*Over the years\*\*[\s\S]*\/verlauf\/aufgabe\//,
		"Req 12: views table has Over the years at /verlauf/aufgabe/…",
	);
});

test("Review 1 L1: trend correction link for an accounts-only year without later plan points to canonical unit page, not redirect", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-review1-l1-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");

	try {
		// fixture-accounts has 2025 with annual accounts + own 2025 plan (no later plan printing 2025 actual).
		// Add a result correction to plan 2025 for unit produktbudget-11201 so /verlauf/aufgabe/ links it.
		await cp(path.join(pkgRoot, "tests/fixture-accounts/api"), apiDir, { recursive: true });
		const budgetPath = path.join(apiDir, "v1/budget/999990000000.json");
		const plan2025Path = path.join(apiDir, "v1/budget/999990000000/plans/2025.json");
		const budget = JSON.parse(await readFile(budgetPath, "utf8"));
		const plan2025 = JSON.parse(await readFile(plan2025Path, "utf8"));

		const corr = {
			kind: "amend",
			statement: "result",
			part: 1,
			unit: {
				slug: "produktbudget-11101",
				level: "Produktbudget",
				key: "11101",
				name: "Steuerung und Gemeinderat",
				is_whole_budget: false,
			},
			printed_unit: null,
			fiscal_year: 2025,
			column: 3,
			column_kind: "plan",
			row: 11,
			item: null,
			label: "Personalaufwendungen",
			block: "ordinary_expenses",
			total: false,
			printed_eur: 1_500_000,
			corrected_eur: 1_600_000,
			page: 12,
			note: "Druckfehler im Haushaltsplan 2025 berichtigt.",
			note_en: "Corrected printing error in 2025 budget plan.",
		};
		plan2025.document.corrections = [...(plan2025.document.corrections ?? []), corr];
		const planSum2025 = budget.plans.find((p) => p.plan_year === 2025);
		planSum2025.document.corrections = [...(planSum2025.document.corrections ?? []), corr];
		await writeFile(budgetPath, JSON.stringify(budget, null, 2));
		await writeFile(plan2025Path, JSON.stringify(plan2025, null, 2));
		await enrichApiDir(apiDir);

		runAstroBuild(apiDir, outDir);
		const trendHtml = await readFile(routeToDistFile(outDir, "/verlauf/aufgabe/"), "utf8");
		assert.equal(
			trendHtml.includes("/2025/plan/einheit/produktbudget-11101/"),
			false,
			"L1: trend page must not point to redirect /2025/plan/einheit/produktbudget-11101/",
		);
		// hh-ui-notices Req 3: a unit-only correction that does not change the whole-budget total
		// does not appear on /verlauf/aufgabe/; it stands as a folded disclosure on the canonical unit page.
		assert.doesNotMatch(
			trendHtml,
			/data-correction-disclosure/,
			"Req 3: unit-only correction not changing whole-budget total must stay off /verlauf/aufgabe/",
		);
		const unitHtml = await readFile(routeToDistFile(outDir, "/2025/einheit/produktbudget-11101/"), "utf8");
		assert.match(
			unitHtml,
			/data-correction-disclosure/,
			"canonical /2025/einheit/produktbudget-11101/ must show folded correction disclosure",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 1 L3: prepareTrendPage collects correction glossary IDs newest-year-first", async () => {
	const loadFixture = async (rel) => JSON.parse(await readFile(path.join(fixtureApiRoot, rel), "utf8"));
	const budget = await loadFixture("v1/budget/999990000000.json");
	const plan2025 = await loadFixture("v1/budget/999990000000/plans/2025.json");
	const plan2026 = await loadFixture("v1/budget/999990000000/plans/2026.json");
	const task2025 = await loadFixture("v1/budget/999990000000/plans/2025/lenses/task.json");
	const task2026 = await loadFixture("v1/budget/999990000000/plans/2026/lenses/task.json");

	// Give 2025 a refile correction (adds glossary term "ergebnisplan" or "produkt") and 2026 an amend on row 11
	// whose note mentions "interne Leistungsbeziehungen" while 2025 note mentions "Haushaltsplan" -> distinct IDs.
	const olderCorr = {
		kind: "amend",
		statement: "result",
		part: 1,
		unit: {
			slug: "produktbudget-11101",
			level: "Produktbudget",
			key: "11101",
			name: "Steuerung und Gemeinderat",
			is_whole_budget: false,
		},
		printed_unit: null,
		fiscal_year: 2025,
		column: 3,
		column_kind: "plan",
		row: 11,
		item: null,
		label: "Personalaufwendungen",
		block: "ordinary_expenses",
		total: false,
		printed_eur: 100,
		corrected_eur: 200,
		page: 10,
		note: "Betrifft Verpflichtungsermächtigung im Plan 2025.",
		note_en: null,
	};
	const newerCorr = {
		kind: "amend",
		statement: "result",
		part: 1,
		unit: {
			slug: "produktbudget-11101",
			level: "Produktbudget",
			key: "11101",
			name: "Steuerung und Gemeinderat",
			is_whole_budget: false,
		},
		printed_unit: null,
		fiscal_year: 2026,
		column: 3,
		column_kind: "plan",
		row: 11,
		item: null,
		label: "Personalaufwendungen",
		block: "ordinary_expenses",
		total: false,
		printed_eur: 100,
		corrected_eur: 200,
		page: 12,
		note: "Betrifft interne Leistungsbeziehungen im Plan 2026.",
		note_en: null,
	};
	plan2025.document.corrections = [olderCorr];
	plan2026.document.corrections = [newerCorr];
	const b = structuredClone(budget);
	b.plans.find((p) => p.plan_year === 2025).document.corrections = [olderCorr];
	b.plans.find((p) => p.plan_year === 2026).document.corrections = [newerCorr];

	const snapshots = new Map([
		[
			2025,
			{
				planYear: 2025,
				columns: plan2025.columns,
				heldBack: plan2025.document.held_back,
				document: plan2025.document,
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
				taskIndex: indexLensTree(task2026),
			},
		],
	]);
	const series = buildSyntheticSeries({ budget: b, snapshots });
	const trend = prepareTrendPage(findNodeSeries(series, "root"), b, snapshots, "de");
	const idxInternal = trend.correctionGlossaryIds.indexOf("interne-leistungsbeziehungen");
	const idxCommit = trend.correctionGlossaryIds.indexOf("verpflichtungsermaechtigung");
	assert.ok(idxInternal >= 0 && idxCommit >= 0, `Expected both glossary IDs, got ${trend.correctionGlossaryIds}`);
	assert.ok(
		idxInternal < idxCommit,
		`L3: newer-year glossary term must precede older-year term (got ${JSON.stringify(trend.correctionGlossaryIds)})`,
	);
});

test("Review 1 M1: /2026/ headline and start page obey API held_back_count rather than recomputing from document", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-review1-m1-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiRoot, apiDir, { recursive: true });
		// Set API held_back_count = 0 in comparisons/2026.json, flow/2026.json, and series.json for 2026
		// while leaving plan 2026 document.held_back = 1 unchanged. Headline and start page must follow the API!
		const compPath = path.join(apiDir, "v1/budget/999990000000/comparisons/2026.json");
		const comp = JSON.parse(await readFile(compPath, "utf8"));
		for (const lens of Object.values(comp.default.lenses)) {
			for (const node of lens.nodes) {
				if (node.id === "root") node.current_held_back_count = 0;
			}
		}
		await writeFile(compPath, JSON.stringify(comp, null, 2));

		const flowPath = path.join(apiDir, "v1/budget/999990000000/flow/2026.json");
		const flow = JSON.parse(await readFile(flowPath, "utf8"));
		flow.default.held_back_count = 0;
		await writeFile(flowPath, JSON.stringify(flow, null, 2));

		const seriesPath = path.join(apiDir, "v1/budget/999990000000/series.json");
		const series = JSON.parse(await readFile(seriesPath, "utf8"));
		const rootSeries = series.nodes.find((n) => n.id === "root");
		const yr2026 = rootSeries.years.find((y) => y.fiscal_year === 2026);
		yr2026.planned.held_back_count = 0;
		yr2026.has_held_back = false;
		await writeFile(seriesPath, JSON.stringify(series, null, 2));

		runAstroBuild(apiDir, outDir);
		const html2026 = await readFile(routeToDistFile(outDir, "/2026/"), "utf8");
		const stripHtml = html2026.match(/<dl\b[^>]*data-totals-strip[\s\S]*?<\/dl>/i)?.[0] ?? "";
		assert.ok(stripHtml.length > 0, "M1: expected TotalsStrip <dl> on /2026/");
		assert.doesNotMatch(
			stripHtml,
			/data-held-back-mark/,
			"M1: /2026/ TotalsStrip headline must read held_back_count from getComparisons (0), not recompute from document",
		);
		const homeHtml = await readFile(routeToDistFile(outDir, "/"), "utf8");
		const planCard = homeHtml.match(/<article\b[^>]*data-overview-card="plan"[\s\S]*?<\/article>/i)?.[0] ?? "";
		assert.doesNotMatch(
			planCard,
			/data-held-back-mark/,
			"M1: start page plan card must read held_back_count from API (0), not recompute from document",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
