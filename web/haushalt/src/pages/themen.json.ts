// Serves the machine-readable curated everyday topics list at `/themen.json`,
// generated at build time from the active instance's `topics.toml` and frozen
// task-lens trees. Emits an empty `topics: []` list when no topics are configured.

import type { APIRoute } from "astro";
import { getBudget, getLens, getPlan, loadTopics, resolveMunicipality } from "../lib/api/index.ts";
import { indexLensTree, type LensIndex } from "../lib/budget.ts";
import { buildTopicsJson } from "../lib/machine-data.ts";
import { validateTopicsAgainstTrees } from "../lib/topics.ts";

export const GET: APIRoute = async ({ site }) => {
	const selected = await resolveMunicipality();
	const [budget, topics] = await Promise.all([getBudget(selected.area.ars), loadTopics(selected.area.ars)]);

	const taskIndexByPlanYear = new Map<number, LensIndex>();
	if (topics.length > 0) {
		for (const planSummary of budget.plans) {
			const plan = await getPlan(budget.area.ars, planSummary.plan_year);
			if (!plan.lenses.includes("task")) continue;
			const tree = await getLens(budget.area.ars, planSummary.plan_year, "task");
			taskIndexByPlanYear.set(planSummary.plan_year, indexLensTree(tree));
		}
		validateTopicsAgainstTrees(topics, taskIndexByPlanYear);
	}

	const payload = buildTopicsJson(selected.release, selected.area, topics, budget, taskIndexByPlanYear, site);
	return new Response(`${JSON.stringify(payload, null, 2)}\n`, {
		headers: { "Content-Type": "application/json; charset=utf-8" },
	});
};
