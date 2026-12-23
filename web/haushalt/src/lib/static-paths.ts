// Shared Astro getStaticPaths() generators for fiscal-year start, lens and unit
// routes in both the default (`best`) and explicit `/plan/` views. Reads frozen
// answers solely through src/lib/api/ and Budget.years.

import type { Locale } from "../i18n/locales.ts";
import {
	expenseKindSlug,
	incomeKindSlug,
	type KindRouteRef,
	legacyIncomeKindSlugs,
	type YearViewMode,
} from "../i18n/routes.ts";
import { collectAccountsDrilldownRows, resolveAccountsKindLabels } from "./accounts-items.ts";
import {
	type FiscalYear,
	getAccounts,
	getBudget,
	getLens,
	getPlan,
	getTaxOverview,
	getUnit,
	type LensId,
	loadAreaEnglishNames,
	loadTopics,
	resolveMunicipality,
	type UnitDetail,
} from "./api/index.ts";
import {
	getBranchNodes,
	getNavigableYears,
	hasAccountsResult,
	hasDistinctInvestmentsPlan,
	hasDistinctPlanRoot,
	hasDistinctPlanSubpages,
	hasPlanView,
	indexLensTree,
	isAccountsOnlyActual,
} from "./budget.ts";
import { collectTrendNodes, loadPlanSnapshots } from "./compare.ts";
import {
	collectDrilldownIncomeRows,
	extractIncomeKindsFromAccounts,
	extractIncomeKindsFromNode,
	extractRowAccounts,
	findGeneralFinanceUnits,
	loadGeneralFinanceUnitDetails,
	resolveIncomeKindLabel,
} from "./income.ts";
import {
	collectTopicLeafUnits,
	isTopicItemsMode,
	resolveTopicParts,
	validateTopicItemsAgainstDetails,
	validateTopicsAgainstTrees,
} from "./topics.ts";
import { displayNodeLabel } from "./view-helpers.ts";

interface ViewEntry {
	fiscalYear: number;
	fy: FiscalYear;
	sourcePlanYear: number;
	view: YearViewMode;
}

function collectViewEntries(budget: Awaited<ReturnType<typeof getBudget>>, view: YearViewMode): ViewEntry[] {
	const navigable = getNavigableYears(budget);
	const entries: ViewEntry[] = [];
	for (const fy of navigable) {
		if (view === "plan") {
			if (!hasPlanView(fy) || !fy.planned) continue;
			entries.push({ fiscalYear: fy.fiscal_year, fy, sourcePlanYear: fy.planned.plan_year, view });
		} else {
			entries.push({ fiscalYear: fy.fiscal_year, fy, sourcePlanYear: fy.best.plan_year, view });
		}
	}
	return entries;
}

/** Static paths for per-year start pages: /{year}/ and /{year}/plan/ (and /en/...). */
export async function getYearPaths(view: YearViewMode = "default") {
	const selected = await resolveMunicipality();
	const budget = await getBudget(selected.area.ars);
	return collectViewEntries(budget, view).map((entry) => ({
		params: { year: String(entry.fiscalYear) },
		props: {
			fiscalYear: entry.fiscalYear,
			view: entry.view,
			isDistinct: view === "plan" ? hasDistinctPlanRoot(entry.fy) : true,
		},
	}));
}

/** Static paths for lens root pages: /{year}/aufgabe/, /{year}/amt/ (and /plan/ variants). */
export async function getLensRootPaths(lens: LensId, view: YearViewMode = "default") {
	const selected = await resolveMunicipality();
	const budget = await getBudget(selected.area.ars);
	const paths: {
		params: { year: string };
		props: { fiscalYear: number; view: YearViewMode; isDistinct: boolean };
	}[] = [];

	for (const entry of collectViewEntries(budget, view)) {
		const plan = await getPlan(budget.area.ars, entry.sourcePlanYear);
		if (plan.lenses.includes(lens)) {
			const isDistinct =
				view === "plan" ? (lens === "task" ? hasDistinctPlanRoot(entry.fy) : hasDistinctPlanSubpages(entry.fy)) : true;
			paths.push({
				params: { year: String(entry.fiscalYear) },
				props: { fiscalYear: entry.fiscalYear, view: entry.view, isDistinct },
			});
		}
	}
	return paths;
}

/** Static paths for non-root lens nodes that have children. */
export async function getLensNodePaths(lens: LensId, view: YearViewMode = "default", locale: Locale = "de") {
	const selected = await resolveMunicipality();
	const [budget, areasEn] = await Promise.all([getBudget(selected.area.ars), loadAreaEnglishNames(selected.area.ars)]);
	const paths: {
		params: { year: string; node: string };
		props: {
			fiscalYear: number;
			nodeId: string;
			nodeLabel: string;
			nodeLabelLang?: string;
			view: YearViewMode;
			isDistinct: boolean;
		};
	}[] = [];

	for (const entry of collectViewEntries(budget, view)) {
		const plan = await getPlan(budget.area.ars, entry.sourcePlanYear);
		if (!plan.lenses.includes(lens)) continue;
		const isDistinct = view === "plan" ? hasDistinctPlanSubpages(entry.fy) : true;
		const tree = await getLens(budget.area.ars, entry.sourcePlanYear, lens);
		const index = indexLensTree(tree);
		for (const node of getBranchNodes(index)) {
			if (node.kind === "root") continue;
			const disp = displayNodeLabel(node, locale, index, areasEn);
			paths.push({
				params: { year: String(entry.fiscalYear), node: node.id },
				props: {
					fiscalYear: entry.fiscalYear,
					nodeId: node.id,
					nodeLabel: disp.label,
					nodeLabelLang: disp.labelLang,
					view: entry.view,
					isDistinct,
				},
			});
		}
	}
	return paths;
}

/** Collect every unique unit slug and printed name in a plan across its lenses. */
async function collectUnitsBySlug(
	ars: string,
	planYear: number,
	lenses: readonly LensId[],
): Promise<Map<string, string>> {
	const units = new Map<string, string>();
	for (const lens of lenses) {
		const tree = await getLens(ars, planYear, lens);
		for (const node of tree.nodes) {
			if (node.kind === "unit" && node.unit && !units.has(node.unit.slug)) {
				units.set(node.unit.slug, node.unit.name);
			}
		}
	}
	return new Map([...units.entries()].sort(([a], [b]) => a.localeCompare(b)));
}

/** Static paths for unit detail pages: /{year}/einheit/{slug}/ (and /plan/ variants). */
export async function getUnitPaths(view: YearViewMode = "default") {
	const selected = await resolveMunicipality();
	const budget = await getBudget(selected.area.ars);
	const paths: {
		params: { year: string; slug: string };
		props: { fiscalYear: number; slug: string; unitName: string; view: YearViewMode; isDistinct: boolean };
	}[] = [];

	for (const entry of collectViewEntries(budget, view)) {
		const plan = await getPlan(budget.area.ars, entry.sourcePlanYear);
		const isDistinct = view === "plan" ? hasDistinctPlanSubpages(entry.fy) : true;
		const units = await collectUnitsBySlug(budget.area.ars, entry.sourcePlanYear, plan.lenses);
		for (const [slug, unitName] of units) {
			paths.push({
				params: { year: String(entry.fiscalYear), slug },
				props: { fiscalYear: entry.fiscalYear, slug, unitName, view: entry.view, isDistinct },
			});
		}
	}
	return paths;
}

/** Static paths for non-root trend pages under the lens by task: /verlauf/aufgabe/{id}/ and /en/trend/task/{id}/. */
export async function getTrendNodePaths() {
	const selected = await resolveMunicipality();
	const budget = await getBudget(selected.area.ars);
	const snapshots = await loadPlanSnapshots(budget.area.ars, budget);
	return collectTrendNodes(budget, snapshots)
		.filter((node) => node.kind !== "root")
		.map((node) => ({
			params: { node: node.id },
			props: { nodeId: node.id },
		}));
}

/** Static paths for per-year income overview pages: /{year}/einnahmen/, /{year}/plan/einnahmen/ (and /en/...). */
export async function getIncomePaths(view: YearViewMode = "default") {
	const selected = await resolveMunicipality();
	const budget = await getBudget(selected.area.ars);
	const paths: {
		params: { year: string };
		props: { fiscalYear: number; view: YearViewMode; isDistinct: boolean };
	}[] = [];

	for (const entry of collectViewEntries(budget, view)) {
		let hasIncome = false;
		if (view === "default" && hasAccountsResult(entry.fy) && entry.fy.accounts) {
			const accounts = await getAccounts(budget.area.ars, entry.fiscalYear);
			hasIncome = extractIncomeKindsFromAccounts(accounts, entry.fy.accounts.totals.income) !== null;
		} else {
			const plan = await getPlan(budget.area.ars, entry.sourcePlanYear);
			if (plan.lenses.includes("task")) {
				const tree = await getLens(budget.area.ars, entry.sourcePlanYear, "task");
				const index = indexLensTree(tree);
				const role = view === "plan" && entry.fy.planned ? entry.fy.planned.role : entry.fy.best.role;
				hasIncome = extractIncomeKindsFromNode(index.root, { fiscalYear: entry.fiscalYear, role }) !== null;
			}
		}
		if (!hasIncome) continue;
		const isDistinct = view === "plan" ? hasDistinctPlanRoot(entry.fy) : true;
		paths.push({
			params: { year: String(entry.fiscalYear) },
			props: { fiscalYear: entry.fiscalYear, view: entry.view, isDistinct },
		});
	}
	return paths;
}

/** Static paths for income-kind account drill-down pages: /{year}/einnahmen/{kind}/ (and /plan/, /en/...). */
export async function getIncomeKindPaths(locale: Locale, view: YearViewMode = "default") {
	const selected = await resolveMunicipality();
	const budget = await getBudget(selected.area.ars);
	const paths: {
		params: { year: string; kind: string };
		props: {
			fiscalYear: number;
			row: number;
			kindRef: KindRouteRef;
			kindLabel: string;
			kindLabelLang?: string;
			view: YearViewMode;
			isDistinct: boolean;
			isLegacySlug: boolean;
			canonicalView: YearViewMode;
		};
	}[] = [];

	const taxOverview = await getTaxOverview(budget.area.ars);

	for (const entry of collectViewEntries(budget, view)) {
		// On default view of an annual-accounts year whose accounts carry single-account
		// items, build every income kind directly from the annual accounts (Req 1).
		const accountsRowSet = new Set<number>();
		if (view === "default" && hasAccountsResult(entry.fy) && entry.fy.accounts) {
			const accounts = await getAccounts(budget.area.ars, entry.fiscalYear);
			const accountsRows = collectAccountsDrilldownRows(accounts, "income");
			for (const row of accountsRows) {
				accountsRowSet.add(row);
				const rowObj = accounts.result.find((r) => r.row === row);
				if (!rowObj) continue;
				const resolved = resolveAccountsKindLabels(rowObj, "income", locale);
				const slug = incomeKindSlug(rowObj, locale);
				paths.push({
					params: { year: String(entry.fiscalYear), kind: slug },
					props: {
						fiscalYear: entry.fiscalYear,
						row,
						kindRef: rowObj,
						kindLabel: resolved.plainLabel,
						kindLabelLang: resolved.plainLabelLang,
						view: entry.view,
						isDistinct: true,
						isLegacySlug: false,
						canonicalView: "default",
					},
				});
				for (const legacySlug of legacyIncomeKindSlugs(rowObj, locale)) {
					if (legacySlug === slug) continue;
					paths.push({
						params: { year: String(entry.fiscalYear), kind: legacySlug },
						props: {
							fiscalYear: entry.fiscalYear,
							row,
							kindRef: rowObj,
							kindLabel: resolved.plainLabel,
							kindLabelLang: resolved.plainLabelLang,
							view: entry.view,
							isDistinct: false,
							isLegacySlug: true,
							canonicalView: "default",
						},
					});
				}
			}
		}
		// On accounts-only actual years, no plan actual column exists for default view —
		// never pass off planned accounts as actual for rows missing from annual accounts.
		if (view === "default" && isAccountsOnlyActual(entry.fy)) continue;
		const plan = await getPlan(budget.area.ars, entry.sourcePlanYear);
		if (!plan.lenses.includes("task")) continue;
		const tree = await getLens(budget.area.ars, entry.sourcePlanYear, "task");
		const index = indexLensTree(tree);
		const role = view === "plan" && entry.fy.planned ? entry.fy.planned.role : entry.fy.best.role;
		const col = { fiscalYear: entry.fiscalYear, role };
		const incomeKinds = extractIncomeKindsFromNode(index.root, col);
		if (!incomeKinds) continue;
		const gfUnits = findGeneralFinanceUnits(index);
		if (gfUnits.allUnits.length === 0) continue;
		const details = await loadGeneralFinanceUnitDetails(budget.area.ars, entry.sourcePlanYear, gfUnits.allUnits);
		const rows = collectDrilldownIncomeRows(incomeKinds, gfUnits, details, col, taxOverview);
		// When default view reads annual accounts or omits the subpage, the /plan/ subpage is distinct content.
		const isDistinct =
			view === "plan"
				? hasAccountsResult(entry.fy) || isAccountsOnlyActual(entry.fy) || hasDistinctPlanSubpages(entry.fy)
				: true;
		const canonicalView: YearViewMode = isDistinct ? view : "default";
		for (const row of rows) {
			if (accountsRowSet.has(row)) continue;
			const kindEntry = incomeKinds.items.find((k) => k.row === row);
			const extracted = extractRowAccounts(gfUnits.allUnits, details, row, col, taxOverview);
			const resolved = resolveIncomeKindLabel(kindEntry, extracted, row, locale);
			const kindRef: KindRouteRef = kindEntry ?? { row, label: resolved.label };
			const slug = incomeKindSlug(kindRef, locale);
			paths.push({
				params: { year: String(entry.fiscalYear), kind: slug },
				props: {
					fiscalYear: entry.fiscalYear,
					row,
					kindRef,
					kindLabel: resolved.label,
					kindLabelLang: resolved.labelLang,
					view: entry.view,
					isDistinct,
					isLegacySlug: false,
					canonicalView,
				},
			});
			// Keep retired `zeile-{row}` / `row-{row}` and previously published slugs as minimal noindex
			// redirect stubs pointing to the current canonical slug whenever that row has a drill-down page.
			for (const legacySlug of legacyIncomeKindSlugs(kindRef, locale)) {
				if (legacySlug === slug) continue;
				paths.push({
					params: { year: String(entry.fiscalYear), kind: legacySlug },
					props: {
						fiscalYear: entry.fiscalYear,
						row,
						kindRef,
						kindLabel: resolved.label,
						kindLabelLang: resolved.labelLang,
						view: entry.view,
						isDistinct: false,
						isLegacySlug: true,
						canonicalView,
					},
				});
			}
		}
	}
	return paths;
}

/** Static paths for annual-accounts expense-kind drill-down pages: /{year}/ausgaben/{kind}/ and /en/{year}/expenses/{kind}/. */
export async function getExpenseKindPaths(locale: Locale) {
	const selected = await resolveMunicipality();
	const budget = await getBudget(selected.area.ars);
	const paths: {
		params: { year: string; kind: string };
		props: {
			fiscalYear: number;
			row: number;
			kindLabel: string;
			kindLabelLang?: string;
		};
	}[] = [];

	for (const entry of collectViewEntries(budget, "default")) {
		if (!hasAccountsResult(entry.fy) || !entry.fy.accounts) continue;
		const accounts = await getAccounts(budget.area.ars, entry.fiscalYear);
		const expenseRows = collectAccountsDrilldownRows(accounts, "expenses");
		for (const row of expenseRows) {
			const rowObj = accounts.result.find((r) => r.row === row);
			if (!rowObj) continue;
			const resolved = resolveAccountsKindLabels(rowObj, "expenses", locale);
			const slug = expenseKindSlug(rowObj, locale);
			paths.push({
				params: { year: String(entry.fiscalYear), kind: slug },
				props: {
					fiscalYear: entry.fiscalYear,
					row,
					kindLabel: resolved.plainLabel,
					kindLabelLang: resolved.plainLabelLang,
				},
			});
		}
	}
	return paths;
}

/** Static paths for per-year investments and loans pages: /{year}/investitionen/, /{year}/plan/investitionen/ (and /en/...). */
export async function getInvestmentsPaths(view: YearViewMode = "default") {
	const selected = await resolveMunicipality();
	const budget = await getBudget(selected.area.ars);
	return collectViewEntries(budget, view).map((entry) => ({
		params: { year: String(entry.fiscalYear) },
		props: {
			fiscalYear: entry.fiscalYear,
			view: entry.view,
			isDistinct: view === "plan" ? hasDistinctInvestmentsPlan(entry.fy) : true,
		},
	}));
}

/** Static paths for per-year supplementary budget pages: /{year}/nachtrag/ and /en/{year}/supplement/. */
export async function getSupplementPaths() {
	const selected = await resolveMunicipality();
	const budget = await getBudget(selected.area.ars);
	const navigableYears = new Set(getNavigableYears(budget).map((fy) => fy.fiscal_year));
	const paths: {
		params: { year: string };
		props: { fiscalYear: number };
	}[] = [];
	for (const summary of budget.plans) {
		if (!navigableYears.has(summary.plan_year)) continue;
		const hasSupp =
			(summary.supplements?.length ?? 0) > 0 ||
			((await getPlan(budget.area.ars, summary.plan_year)).supplements?.length ?? 0) > 0;
		if (!hasSupp) continue;
		paths.push({
			params: { year: String(summary.plan_year) },
			props: { fiscalYear: summary.plan_year },
		});
	}
	return paths;
}

/** Static paths for per-year alphabetical A–Z directory pages: /{year}/verzeichnis/ and /en/{year}/index/. */
export async function getDirectoryPaths() {
	const selected = await resolveMunicipality();
	const budget = await getBudget(selected.area.ars);
	return collectViewEntries(budget, "default").map((entry) => ({
		params: { year: String(entry.fiscalYear) },
		props: {
			fiscalYear: entry.fiscalYear,
		},
	}));
}

/** Static paths for per-year curated topic pages: /{year}/themen/{topic}/ and /en/{year}/topics/{topic}/. */
export async function getTopicPaths() {
	const selected = await resolveMunicipality();
	const [budget, topics] = await Promise.all([getBudget(selected.area.ars), loadTopics(selected.area.ars)]);
	if (topics.length === 0) return [];

	// Load every released plan's task lens once and validate that no configured
	// code or unit_name in topics.toml is dead across the release (review_3 M2).
	const taskIndexByPlanYear = new Map<number, ReturnType<typeof indexLensTree>>();
	for (const planSummary of budget.plans) {
		const plan = await getPlan(budget.area.ars, planSummary.plan_year);
		if (!plan.lenses.includes("task")) continue;
		const tree = await getLens(budget.area.ars, planSummary.plan_year, "task");
		taskIndexByPlanYear.set(planSummary.plan_year, indexLensTree(tree));
	}
	validateTopicsAgainstTrees(topics, taskIndexByPlanYear);

	// Validate configured `items` selectors against detailed unit tables across all released plans (review_1 F1).
	const itemsTopics = topics.filter(isTopicItemsMode);
	if (itemsTopics.length > 0) {
		const detailsByPlanYear = new Map<number, Map<string, UnitDetail>>();
		await Promise.all(
			[...taskIndexByPlanYear.entries()].map(async ([planYear, tree]) => {
				const slugs = new Set<string>();
				for (const topic of itemsTopics) {
					for (const col of tree.root.figures) {
						const res = resolveTopicParts(topic, tree, { fiscalYear: col.fiscal_year, role: col.role });
						for (const leaf of collectTopicLeafUnits(res, tree)) {
							if (leaf.unit?.slug) slugs.add(leaf.unit.slug);
						}
					}
				}
				if (slugs.size === 0) return;
				const loaded = await Promise.all([...slugs].map((slug) => getUnit(budget.area.ars, planYear, slug)));
				const bySlug = new Map<string, UnitDetail>();
				for (const detail of loaded) {
					bySlug.set(detail.unit.slug, detail);
				}
				detailsByPlanYear.set(planYear, bySlug);
			}),
		);
		validateTopicItemsAgainstDetails(itemsTopics, taskIndexByPlanYear, detailsByPlanYear);
	}

	const paths: {
		params: { year: string; topic: string };
		props: { fiscalYear: number; topicId: string };
	}[] = [];

	for (const entry of collectViewEntries(budget, "default")) {
		const taskIndex = taskIndexByPlanYear.get(entry.sourcePlanYear);
		if (!taskIndex) continue;
		const col = { fiscalYear: entry.fiscalYear, role: entry.fy.best.role };
		for (const topic of topics) {
			const resolved = resolveTopicParts(topic, taskIndex, col);
			if (resolved.parts.length === 0) continue;
			paths.push({
				params: { year: String(entry.fiscalYear), topic: topic.id },
				props: { fiscalYear: entry.fiscalYear, topicId: topic.id },
			});
		}
	}
	return paths;
}
