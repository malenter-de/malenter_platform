// Builds the header's fixed-year context, fiscal-year bar, and actual/planned
// view switch (concept rule 6) for every page belonging to a fiscal year
// (start, way down, unit). Reads frozen answers solely through src/lib/api/.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { lensRoute, routes, unitRoute, type YearViewMode, yearRoute } from "../i18n/routes.ts";
import { type Budget, type FiscalYear, getLens, getPlan, type LensId, type Node } from "./api/index.ts";
import {
	getNavigableYears,
	indexLensTree,
	resolveLensYearSwitchHref,
	resolveUnitYearSwitchHref,
	resolveViewSwitchLensHref,
	resolveViewSwitchUnitHref,
	type YearContext,
} from "./budget.ts";

export interface PlanYearLink {
	year: number;
	status: "actual" | "plan";
	shortStatus: string;
	statusLabel: string;
	href: string;
	isCurrent: boolean;
}

export interface ViewSwitchItem {
	kind: "actual" | "planned";
	label: string;
	href: string;
	isCurrent: boolean;
}

export interface PlanHeaderData {
	fiscalYear: number;
	view: YearViewMode;
	statusLabel: string;
	items: PlanYearLink[];
	viewSwitch?: readonly ViewSwitchItem[];
}

function yearBarLabels(
	entry: FiscalYear,
	locale: Locale,
): {
	status: "actual" | "plan";
	shortStatus: string;
	statusLabel: string;
} {
	const t = copy[locale].ui;
	const status = entry.status === "actual" ? "actual" : "plan";
	return {
		status,
		shortStatus: status === "actual" ? t.yearBarShortActual : t.yearBarShortPlan,
		statusLabel: status === "actual" ? t.yearStatusActual : t.yearStatusPlanned,
	};
}

function makeViewSwitch(
	ctx: YearContext,
	currentHref: string,
	otherHref: string,
	locale: Locale,
): readonly ViewSwitchItem[] {
	const t = copy[locale].ui;
	const actualHref = ctx.view === "default" ? currentHref : otherHref;
	const plannedHref = ctx.view === "plan" ? currentHref : otherHref;
	return [
		{ kind: "actual", label: t.viewActual, href: actualHref, isCurrent: ctx.view === "default" },
		{ kind: "planned", label: t.viewPlanned, href: plannedHref, isCurrent: ctx.view === "plan" },
	];
}

async function planHasUnit(ars: string, planYear: number, slug: string): Promise<boolean> {
	const plan = await getPlan(ars, planYear);
	for (const candidateLens of plan.lenses) {
		const tree = await getLens(ars, planYear, candidateLens);
		if (tree.nodes.some((n) => n.kind === "unit" && n.unit?.slug === slug)) {
			return true;
		}
	}
	return false;
}

/** Header year bar (and view switch where available) for a start page (/, /{year}/, /{year}/plan/). */
export function buildHomePlanHeader(
	budget: Budget,
	ctx: YearContext,
	isRootHome: boolean,
	locale: Locale,
): PlanHeaderData {
	const t = copy[locale].ui;
	const navigable = getNavigableYears(budget);
	const currentHref = isRootHome ? routes.home[locale] : yearRoute(locale, ctx.fiscalYear, ctx.view);

	const items: PlanYearLink[] = navigable.map((entry) => {
		const isCurrent = entry.fiscal_year === ctx.fiscalYear;
		return {
			year: entry.fiscal_year,
			...yearBarLabels(entry, locale),
			href: isCurrent ? currentHref : yearRoute(locale, entry.fiscal_year, "default"),
			isCurrent,
		};
	});

	let viewSwitch: readonly ViewSwitchItem[] | undefined;
	if (ctx.hasBothViews) {
		const otherView: YearViewMode = ctx.view === "default" ? "plan" : "default";
		const otherHref =
			otherView === "default" && isRootHome ? routes.home[locale] : yearRoute(locale, ctx.fiscalYear, otherView);
		viewSwitch = makeViewSwitch(ctx, currentHref, otherHref, locale);
	}

	return {
		fiscalYear: ctx.fiscalYear,
		view: ctx.view,
		statusLabel: ctx.isActual ? t.yearStatusActual : t.yearStatusPlanned,
		items,
		viewSwitch,
	};
}

/** Header year bar (and view switch where available) for a way-down lens page. */
export async function buildLensPlanHeader(
	ars: string,
	budget: Budget,
	ctx: YearContext,
	lens: LensId,
	currentNode: Node,
	locale: Locale,
): Promise<PlanHeaderData> {
	const t = copy[locale].ui;
	const navigable = getNavigableYears(budget);
	const currentHref = lensRoute(
		locale,
		ctx.fiscalYear,
		lens,
		currentNode.kind === "root" ? undefined : currentNode.id,
		ctx.view,
	);

	const items: PlanYearLink[] = await Promise.all(
		navigable.map(async (entry) => {
			if (entry.fiscal_year === ctx.fiscalYear) {
				return {
					year: entry.fiscal_year,
					...yearBarLabels(entry, locale),
					href: currentHref,
					isCurrent: true,
				};
			}
			const otherPlan = await getPlan(ars, entry.best.plan_year);
			const otherIndex = otherPlan.lenses.includes(lens)
				? indexLensTree(await getLens(ars, entry.best.plan_year, lens))
				: null;
			return {
				year: entry.fiscal_year,
				...yearBarLabels(entry, locale),
				href: resolveLensYearSwitchHref(currentNode, lens, otherIndex, locale, entry.fiscal_year, "default"),
				isCurrent: false,
			};
		}),
	);

	let viewSwitch: readonly ViewSwitchItem[] | undefined;
	if (ctx.hasBothViews && ctx.entry.planned) {
		const otherView: YearViewMode = ctx.view === "default" ? "plan" : "default";
		const otherPlanYear = otherView === "default" ? ctx.entry.best.plan_year : ctx.entry.planned.plan_year;
		const otherPlan = await getPlan(ars, otherPlanYear);
		const otherIndex = otherPlan.lenses.includes(lens) ? indexLensTree(await getLens(ars, otherPlanYear, lens)) : null;
		const otherHref = resolveViewSwitchLensHref(currentNode, lens, otherIndex, locale, ctx.fiscalYear, otherView);
		viewSwitch = makeViewSwitch(ctx, currentHref, otherHref, locale);
	}

	return {
		fiscalYear: ctx.fiscalYear,
		view: ctx.view,
		statusLabel: ctx.isActual ? t.yearStatusActual : t.yearStatusPlanned,
		items,
		viewSwitch,
	};
}

/** Header year bar (and view switch where available) for a unit detail page. */
export async function buildUnitPlanHeader(
	ars: string,
	budget: Budget,
	ctx: YearContext,
	slug: string,
	locale: Locale,
): Promise<PlanHeaderData> {
	const t = copy[locale].ui;
	const navigable = getNavigableYears(budget);
	const currentHref = unitRoute(locale, ctx.fiscalYear, slug, ctx.view);

	const items: PlanYearLink[] = await Promise.all(
		navigable.map(async (entry) => {
			if (entry.fiscal_year === ctx.fiscalYear) {
				return {
					year: entry.fiscal_year,
					...yearBarLabels(entry, locale),
					href: currentHref,
					isCurrent: true,
				};
			}
			const hasUnit = await planHasUnit(ars, entry.best.plan_year, slug);
			return {
				year: entry.fiscal_year,
				...yearBarLabels(entry, locale),
				href: resolveUnitYearSwitchHref(slug, hasUnit, locale, entry.fiscal_year, "default"),
				isCurrent: false,
			};
		}),
	);

	let viewSwitch: readonly ViewSwitchItem[] | undefined;
	if (ctx.hasBothViews && ctx.entry.planned) {
		const otherView: YearViewMode = ctx.view === "default" ? "plan" : "default";
		const otherPlanYear = otherView === "default" ? ctx.entry.best.plan_year : ctx.entry.planned.plan_year;
		const otherHasUnit = await planHasUnit(ars, otherPlanYear, slug);
		const otherHref = resolveViewSwitchUnitHref(slug, otherHasUnit, locale, ctx.fiscalYear, otherView);
		viewSwitch = makeViewSwitch(ctx, currentHref, otherHref, locale);
	}

	return {
		fiscalYear: ctx.fiscalYear,
		view: ctx.view,
		statusLabel: ctx.isActual ? t.yearStatusActual : t.yearStatusPlanned,
		items,
		viewSwitch,
	};
}
