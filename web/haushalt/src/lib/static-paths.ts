// Shared Astro getStaticPaths() generators for dynamic lens, unit, and CSV
// routes. Reads frozen answers solely through src/lib/api/.

import { getBudget, getLens, getPlan, getUnit, type LensId, resolveMunicipality, type Statement } from "./api/index.ts";
import { getBranchNodes, indexLensTree } from "./budget.ts";

/** Static paths for lens root pages: /{plan}/aufgabe/ and /{plan}/amt/. */
export async function getLensRootPaths(lens: LensId) {
	const selected = await resolveMunicipality();
	const budget = await getBudget(selected.area.ars);
	const paths: { params: { plan: string }; props: { planYear: number } }[] = [];

	for (const planSummary of budget.plans) {
		const plan = await getPlan(budget.area.ars, planSummary.plan_year);
		if (plan.lenses.includes(lens)) {
			paths.push({
				params: { plan: String(plan.plan_year) },
				props: { planYear: plan.plan_year },
			});
		}
	}
	return paths;
}

/** Static paths for non-root lens nodes that have children. */
export async function getLensNodePaths(lens: LensId) {
	const selected = await resolveMunicipality();
	const budget = await getBudget(selected.area.ars);
	const paths: { params: { plan: string; node: string }; props: { planYear: number; nodeId: string } }[] = [];

	for (const planSummary of budget.plans) {
		const plan = await getPlan(budget.area.ars, planSummary.plan_year);
		if (!plan.lenses.includes(lens)) continue;
		const tree = await getLens(budget.area.ars, plan.plan_year, lens);
		const index = indexLensTree(tree);
		for (const node of getBranchNodes(index)) {
			if (node.kind === "root") continue;
			paths.push({
				params: { plan: String(plan.plan_year), node: node.id },
				props: { planYear: plan.plan_year, nodeId: node.id },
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

/** Static paths for unit detail pages: /{plan}/einheit/{slug}/. */
export async function getUnitPaths() {
	const selected = await resolveMunicipality();
	const budget = await getBudget(selected.area.ars);
	const paths: { params: { plan: string; slug: string }; props: { planYear: number; slug: string } }[] = [];

	for (const planSummary of budget.plans) {
		const plan = await getPlan(budget.area.ars, planSummary.plan_year);
		const slugs = await collectUnitSlugs(budget.area.ars, plan.plan_year, plan.lenses);
		for (const slug of slugs) {
			paths.push({
				params: { plan: String(plan.plan_year), slug },
				props: { planYear: plan.plan_year, slug },
			});
		}
	}
	return paths;
}

/** Static paths for unit table CSV endpoints: /{plan}/einheit/{slug}/{statement}-{part}.csv. */
export async function getTableCsvPaths() {
	const selected = await resolveMunicipality();
	const budget = await getBudget(selected.area.ars);
	const paths: {
		params: { plan: string; slug: string; table: string };
		props: { ars: string; planYear: number; slug: string; statement: Statement; part: number };
	}[] = [];

	for (const planSummary of budget.plans) {
		const plan = await getPlan(budget.area.ars, planSummary.plan_year);
		const slugs = await collectUnitSlugs(budget.area.ars, plan.plan_year, plan.lenses);
		for (const slug of slugs) {
			const detail = await getUnit(budget.area.ars, plan.plan_year, slug);
			for (const table of detail.tables) {
				paths.push({
					params: {
						plan: String(plan.plan_year),
						slug,
						table: `${table.statement}-${table.part}`,
					},
					props: {
						ars: budget.area.ars,
						planYear: plan.plan_year,
						slug,
						statement: table.statement,
						part: table.part,
					},
				});
			}
		}
	}
	return paths;
}
