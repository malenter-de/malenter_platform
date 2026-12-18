// Shared Astro getStaticPaths() generators for fiscal-year start, lens and unit
// routes in both the default (`best`) and explicit `/plan/` views. Reads frozen
// answers solely through src/lib/api/ and Budget.years.

import type { Locale } from "../i18n/locales.ts";
import { incomeKindSlug, type YearViewMode } from "../i18n/routes.ts";
import {
	type FiscalYear,
	getAccounts,
	getBudget,
	getLens,
	getPlan,
	type LensId,
	resolveMunicipality,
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
	findGeneralFinanceUnits,
	loadGeneralFinanceUnitDetails,
} from "./income.ts";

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
export async function getLensNodePaths(lens: LensId, view: YearViewMode = "default") {
	const selected = await resolveMunicipality();
	const budget = await getBudget(selected.area.ars);
	const paths: {
		params: { year: string; node: string };
		props: { fiscalYear: number; nodeId: string; view: YearViewMode; isDistinct: boolean };
	}[] = [];

	for (const entry of collectViewEntries(budget, view)) {
		const plan = await getPlan(budget.area.ars, entry.sourcePlanYear);
		if (!plan.lenses.includes(lens)) continue;
		const isDistinct = view === "plan" ? hasDistinctPlanSubpages(entry.fy) : true;
		const tree = await getLens(budget.area.ars, entry.sourcePlanYear, lens);
		const index = indexLensTree(tree);
		for (const node of getBranchNodes(index)) {
			if (node.kind === "root") continue;
			paths.push({
				params: { year: String(entry.fiscalYear), node: node.id },
				props: { fiscalYear: entry.fiscalYear, nodeId: node.id, view: entry.view, isDistinct },
			});
		}
	}
	return paths;
}

/** Collect every unique unit slug in a plan across its lenses. */
async function collectUnitSlugs(ars: string, planYear: number, lenses: readonly LensId[]): Promise<string[]> {
	const slugs = new Set<string>();
	for (const lens of lenses) {
		const tree = await getLens(ars, planYear, lens);
		for (const node of tree.nodes) {
			if (node.kind === "unit" && node.unit) {
				slugs.add(node.unit.slug);
			}
		}
	}
	return [...slugs].sort();
}

/** Static paths for unit detail pages: /{year}/einheit/{slug}/ (and /plan/ variants). */
export async function getUnitPaths(view: YearViewMode = "default") {
	const selected = await resolveMunicipality();
	const budget = await getBudget(selected.area.ars);
	const paths: {
		params: { year: string; slug: string };
		props: { fiscalYear: number; slug: string; view: YearViewMode; isDistinct: boolean };
	}[] = [];

	for (const entry of collectViewEntries(budget, view)) {
		const plan = await getPlan(budget.area.ars, entry.sourcePlanYear);
		const isDistinct = view === "plan" ? hasDistinctPlanSubpages(entry.fy) : true;
		const slugs = await collectUnitSlugs(budget.area.ars, entry.sourcePlanYear, plan.lenses);
		for (const slug of slugs) {
			paths.push({
				params: { year: String(entry.fiscalYear), slug },
				props: { fiscalYear: entry.fiscalYear, slug, view: entry.view, isDistinct },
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
		props: { fiscalYear: number; row: number; view: YearViewMode; isDistinct: boolean };
	}[] = [];

	for (const entry of collectViewEntries(budget, view)) {
		// On accounts-only actual years, no plan actual column exists for default view —
		// never pass off planned accounts as actual (Req 4).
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
		const rows = collectDrilldownIncomeRows(incomeKinds, gfUnits, details, col);
		// When default view omits the subpage (accounts-only year), the /plan/ subpage is distinct content.
		const isDistinct = view === "plan" ? isAccountsOnlyActual(entry.fy) || hasDistinctPlanSubpages(entry.fy) : true;
		for (const row of rows) {
			paths.push({
				params: { year: String(entry.fiscalYear), kind: incomeKindSlug(row, locale) },
				props: { fiscalYear: entry.fiscalYear, row, view: entry.view, isDistinct },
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
