// Builds the header's fixed-year context and year-switch links (concept rule 6)
// for every page that belongs to a budget plan (start, way down, unit).
// Reads frozen answers solely through src/lib/api/.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { lensRoute, planRoute, routes, unitRoute } from "../i18n/routes.ts";
import { type Budget, getLens, getPlan, type LensId, type Node } from "./api/index.ts";
import { indexLensTree, resolveLensYearSwitchHref, resolveUnitYearSwitchHref } from "./budget.ts";

export interface PlanYearLink {
	year: number;
	href: string;
	isCurrent: boolean;
}

export interface PlanHeaderData {
	planYear: number;
	statusLabel: string;
	items: PlanYearLink[];
}

/** Header year bar for a start page (/ or /{plan}/). */
export function buildHomePlanHeader(
	budget: Budget,
	planYear: number,
	isRootHome: boolean,
	locale: Locale,
): PlanHeaderData {
	return {
		planYear,
		statusLabel: copy[locale].ui.planStatusPlanned,
		items: budget.plans.map((item) => ({
			year: item.plan_year,
			href: isRootHome && item.plan_year === planYear ? routes.home[locale] : planRoute(locale, item.plan_year),
			isCurrent: item.plan_year === planYear,
		})),
	};
}

/** Header year bar for a way-down page (/{plan}/{lens}/ or /{plan}/{lens}/{node}/). */
export async function buildLensPlanHeader(
	ars: string,
	budget: Budget,
	planYear: number,
	lens: LensId,
	currentNode: Node,
	locale: Locale,
): Promise<PlanHeaderData> {
	const items: PlanYearLink[] = await Promise.all(
		budget.plans.map(async (item) => {
			if (item.plan_year === planYear) {
				return {
					year: item.plan_year,
					href: lensRoute(locale, planYear, lens, currentNode.kind === "root" ? undefined : currentNode.id),
					isCurrent: true,
				};
			}
			const otherPlan = await getPlan(ars, item.plan_year);
			const otherIndex = otherPlan.lenses.includes(lens)
				? indexLensTree(await getLens(ars, item.plan_year, lens))
				: null;
			return {
				year: item.plan_year,
				href: resolveLensYearSwitchHref(currentNode, lens, otherIndex, locale, item.plan_year),
				isCurrent: false,
			};
		}),
	);

	return {
		planYear,
		statusLabel: copy[locale].ui.planStatusPlanned,
		items,
	};
}

/** Header year bar for a unit detail page (/{plan}/einheit/{slug}/). */
export async function buildUnitPlanHeader(
	ars: string,
	budget: Budget,
	planYear: number,
	slug: string,
	locale: Locale,
): Promise<PlanHeaderData> {
	const items: PlanYearLink[] = await Promise.all(
		budget.plans.map(async (item) => {
			if (item.plan_year === planYear) {
				return {
					year: item.plan_year,
					href: unitRoute(locale, planYear, slug),
					isCurrent: true,
				};
			}
			const otherPlan = await getPlan(ars, item.plan_year);
			let hasUnit = false;
			for (const candidateLens of otherPlan.lenses) {
				const tree = await getLens(ars, item.plan_year, candidateLens);
				if (tree.nodes.some((n) => n.kind === "unit" && n.unit?.slug === slug)) {
					hasUnit = true;
					break;
				}
			}
			return {
				year: item.plan_year,
				href: resolveUnitYearSwitchHref(slug, hasUnit, locale, item.plan_year),
				isCurrent: false,
			};
		}),
	);

	return {
		planYear,
		statusLabel: copy[locale].ui.planStatusPlanned,
		items,
	};
}
