// Shared Astro getStaticPaths() generators for fiscal-year start, lens and unit
// routes in both the default (`best`) and explicit `/plan/` views. Reads frozen
// answers solely through src/lib/api/ and Budget.years.

import type { YearViewMode } from "../i18n/routes.ts";
import { type FiscalYear, getBudget, getLens, getPlan, type LensId, resolveMunicipality } from "./api/index.ts";
import {
	getBranchNodes,
	getNavigableYears,
	hasDistinctPlanRoot,
	hasDistinctPlanSubpages,
	hasPlanView,
	indexLensTree,
} from "./budget.ts";
import { collectTrendNodes, loadPlanSnapshots } from "./compare.ts";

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
