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
	getIncome,
	getLens,
	getPlan,
	getSeries,
	getTopics,
	type LensId,
	loadAreaEnglishNames,
	resolveMunicipality,
} from "./api/index.ts";
import {
	type ColumnRef,
	getBranchNodes,
	getNavigableYears,
	hasAccountsResult,
	hasDistinctInvestmentsPlan,
	hasDistinctPlanRoot,
	hasDistinctPlanSubpages,
	hasPlanView,
	indexLensTree,
	isAccountsOnlyActual,
	resolveDepartmentUnitRedirectSlug,
} from "./budget.ts";
import { hasReportedIncomeKinds, resolveIncomeKindLabel, selectIncomeView } from "./income.ts";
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
			redirectUnitSlug: string | null;
		};
	}[] = [];

	for (const entry of collectViewEntries(budget, view)) {
		const plan = await getPlan(budget.area.ars, entry.sourcePlanYear);
		if (!plan.lenses.includes(lens)) continue;
		const isDistinct = view === "plan" ? hasDistinctPlanSubpages(entry.fy) : true;
		const tree = await getLens(budget.area.ars, entry.sourcePlanYear, lens);
		const index = indexLensTree(tree);
		const taskIndex =
			lens === "department" && plan.lenses.includes("task")
				? indexLensTree(await getLens(budget.area.ars, entry.sourcePlanYear, "task"))
				: null;
		const col: ColumnRef =
			view === "plan" && entry.fy.planned
				? { fiscalYear: entry.fiscalYear, role: entry.fy.planned.role }
				: { fiscalYear: entry.fiscalYear, role: entry.fy.best.role };
		for (const node of getBranchNodes(index)) {
			if (node.kind === "root") continue;
			const disp = displayNodeLabel(node, locale, index, areasEn);
			const redirectUnitSlug =
				lens === "department" ? resolveDepartmentUnitRedirectSlug(node, index, taskIndex, col) : null;
			paths.push({
				params: { year: String(entry.fiscalYear), node: node.id },
				props: {
					fiscalYear: entry.fiscalYear,
					nodeId: node.id,
					nodeLabel: disp.label,
					nodeLabelLang: disp.labelLang,
					view: entry.view,
					isDistinct,
					redirectUnitSlug,
				},
			});
		}
	}
	return paths;
}

/** Collect every unique unit slug, printed name and whole-budget flag in a plan across its lenses. */
async function collectUnitsBySlug(
	ars: string,
	planYear: number,
	lenses: readonly LensId[],
): Promise<Map<string, { name: string; isWholeBudget: boolean }>> {
	const units = new Map<string, { name: string; isWholeBudget: boolean }>();
	for (const lens of lenses) {
		const tree = await getLens(ars, planYear, lens);
		for (const node of tree.nodes) {
			if (node.kind === "unit" && node.unit && !units.has(node.unit.slug)) {
				units.set(node.unit.slug, {
					name: node.unit.name,
					isWholeBudget: Boolean(node.unit.is_whole_budget),
				});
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
		const subpageDistinct = view === "plan" ? hasDistinctPlanSubpages(entry.fy) : true;
		const rootDistinct = view === "plan" ? hasDistinctPlanRoot(entry.fy) : true;
		const units = await collectUnitsBySlug(budget.area.ars, entry.sourcePlanYear, plan.lenses);
		for (const [slug, info] of units) {
			const isDistinct = info.isWholeBudget ? rootDistinct : subpageDistinct;
			paths.push({
				params: { year: String(entry.fiscalYear), slug },
				props: { fiscalYear: entry.fiscalYear, slug, unitName: info.name, view: entry.view, isDistinct },
			});
		}
	}
	return paths;
}

/** Static paths for non-root trend pages under the lens by task: /verlauf/aufgabe/{id}/ and /en/trend/task/{id}/. */
export async function getTrendNodePaths() {
	const selected = await resolveMunicipality();
	const series = await getSeries(selected.area.ars);
	return series.nodes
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
		const income = await getIncome(budget.area.ars, entry.fiscalYear);
		const incomeView = selectIncomeView(income, view);
		if (!hasReportedIncomeKinds(incomeView)) continue;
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

	for (const entry of collectViewEntries(budget, view)) {
		const income = await getIncome(budget.area.ars, entry.fiscalYear);
		const incomeView = selectIncomeView(income, view);
		const isDistinct =
			view === "plan"
				? hasAccountsResult(entry.fy) || isAccountsOnlyActual(entry.fy) || hasDistinctPlanSubpages(entry.fy)
				: true;
		const canonicalView: YearViewMode = isDistinct ? view : "default";
		for (const kind of incomeView.kinds) {
			if (!kind.has_drilldown) continue;
			const resolved = resolveIncomeKindLabel(kind, kind.row, locale);
			const slug = incomeKindSlug(kind, locale);
			paths.push({
				params: { year: String(entry.fiscalYear), kind: slug },
				props: {
					fiscalYear: entry.fiscalYear,
					row: kind.row,
					kindRef: kind,
					kindLabel: resolved.label,
					kindLabelLang: resolved.labelLang,
					view: entry.view,
					isDistinct,
					isLegacySlug: false,
					canonicalView,
				},
			});
			for (const legacySlug of legacyIncomeKindSlugs(kind, locale)) {
				if (legacySlug === slug) continue;
				paths.push({
					params: { year: String(entry.fiscalYear), kind: legacySlug },
					props: {
						fiscalYear: entry.fiscalYear,
						row: kind.row,
						kindRef: kind,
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
	const topicsList = await getTopics(selected.area.ars);
	if (topicsList.topics.length === 0) return [];

	const paths: {
		params: { year: string; topic: string };
		props: { fiscalYear: number; topicId: string };
	}[] = [];

	for (const topic of topicsList.topics) {
		for (const y of topic.years) {
			if (!y.has_page || y.parts.length === 0) continue;
			paths.push({
				params: { year: String(y.fiscal_year), topic: topic.id },
				props: { fiscalYear: y.fiscal_year, topicId: topic.id },
			});
		}
	}
	return paths;
}
