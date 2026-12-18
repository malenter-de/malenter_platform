// Builds the header's fiscal-year navigation (neighbours + closed <details>
// list of all navigable years + desktop basis word) and the on-page basis
// control (two-link switch or explanatory note right after <h1>) for every
// page under /{year}/. Reads frozen answers solely through src/lib/api/.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { lensRoute, unitRoute, type YearViewMode, yearRoute } from "../i18n/routes.ts";
import {
	type Budget,
	fingerprintPlanFiles,
	getLens,
	getPlan,
	type LensId,
	type Node,
	type NodeRef,
	resolveApiDir,
} from "./api/index.ts";
import {
	canonicalYearView,
	getNavigableYears,
	indexLensTree,
	isAccountsOnlyActual,
	type LensIndex,
	type ResolvedPlaceTarget,
	resolveLensTarget,
	resolveUnitTarget,
	selectTargetYearView,
	targetPageIsActual,
	targetPageIsActualForHref,
	type YearContext,
} from "./budget.ts";
import { fill } from "./text.ts";

/** Threshold above which the year list groups entries under one heading per decade. */
export const DECADE_GROUP_THRESHOLD = 12;

export interface YearNeighborLink {
	year: number;
	href: string;
	isFallback: boolean;
	/** Set on fallback links to carry the catalogue fallback phrase; omitted otherwise so link text is the year. */
	ariaLabel?: string;
}

export interface YearMenuItem {
	year: number;
	status: "actual" | "plan";
	statusLabel: string;
	href: string;
	isCurrent: boolean;
	isFallback: boolean;
	/** Set on fallback links so assistive tech reads year, status and the fallback phrase. */
	ariaLabel?: string;
}

export interface YearMenuGroup {
	decade: number;
	heading: string;
	items: YearMenuItem[];
}

export interface PlanHeaderData {
	fiscalYear: number;
	view: YearViewMode;
	/** Word for the basis shown ("tatsächlich"/"geplant" or "actual"/"planned"), shown in header from 48 rem. */
	basisLabel: string;
	prevNeighbor: YearNeighborLink | null;
	nextNeighbor: YearNeighborLink | null;
	/** Flat list of navigable years newest first when <= 12 years; empty when grouped by decade. */
	items: YearMenuItem[];
	/** Decade groups newest first when > 12 navigable years; empty otherwise. */
	decadeGroups: YearMenuGroup[];
	/** True when at least one neighbour link falls back to a parent level or year root. */
	hasNeighborFallback: boolean;
	/** True when at least one year link in <details> falls back. */
	hasMenuFallback: boolean;
}

export interface BasisSwitchItem {
	kind: "actual" | "planned";
	label: string;
	href: string;
	isCurrent: boolean;
}

export interface BasisNoteLink {
	href: string;
	label: string;
	labelLang?: string;
	suffix: string;
}

export type BasisControlData =
	| {
			kind: "switch";
			ariaLabel: string;
			prefix: string;
			items: readonly [BasisSwitchItem, BasisSwitchItem];
	  }
	| {
			kind: "note";
			reason: "plan-only" | "actual-only" | "fallback";
			textBefore: string;
			link?: BasisNoteLink;
			textAfter?: string;
	  };

export interface YearPageContext {
	planHeader: PlanHeaderData;
	basisControl: BasisControlData;
}

interface LoadedPlanIndices {
	lenses: readonly LensId[];
	task: LensIndex | null;
	department: LensIndex | null;
	unitSlugs: Set<string>;
}

interface CachedPlanEntry {
	fingerprint: string;
	lenses: LensId[];
	promise: Promise<LoadedPlanIndices>;
}

/** Build-scoped cache of loaded plans and lens trees; invalidates automatically if any file is rewritten on disk. */
class PlanCache {
	private readonly ars: string;
	private readonly cache = new Map<number, CachedPlanEntry>();

	constructor(ars: string) {
		this.ars = ars;
	}

	async get(planYear: number): Promise<LoadedPlanIndices> {
		const existing = this.cache.get(planYear);
		if (existing) {
			const currentFp = await fingerprintPlanFiles(this.ars, planYear, existing.lenses);
			// Reuse when files are unchanged (or removed during an in-process build reuse check);
			// invalidate immediately when any file's mtime or size changed on disk.
			if (currentFp === null || currentFp === existing.fingerprint) {
				return existing.promise;
			}
			this.cache.delete(planYear);
		}
		const lenses: LensId[] = [];
		const entry: CachedPlanEntry = {
			fingerprint: "",
			lenses,
			promise: this.load(planYear, lenses)
				.then(async (loaded) => {
					entry.fingerprint = (await fingerprintPlanFiles(this.ars, planYear, entry.lenses)) ?? "";
					return loaded;
				})
				.catch((error) => {
					this.cache.delete(planYear);
					throw error;
				}),
		};
		this.cache.set(planYear, entry);
		return entry.promise;
	}

	private async load(planYear: number, lensesOut: LensId[]): Promise<LoadedPlanIndices> {
		const plan = await getPlan(this.ars, planYear);
		for (const lens of plan.lenses) {
			lensesOut.push(lens);
		}
		const [taskTree, deptTree] = await Promise.all([
			plan.lenses.includes("task") ? getLens(this.ars, planYear, "task") : Promise.resolve(null),
			plan.lenses.includes("department") ? getLens(this.ars, planYear, "department") : Promise.resolve(null),
		]);
		const task = taskTree ? indexLensTree(taskTree) : null;
		const department = deptTree ? indexLensTree(deptTree) : null;
		const unitSlugs = new Set<string>();
		if (task) {
			for (const slug of task.unitNodeBySlug.keys()) unitSlugs.add(slug);
		}
		if (department) {
			for (const slug of department.unitNodeBySlug.keys()) unitSlugs.add(slug);
		}
		return { lenses: plan.lenses, task, department, unitSlugs };
	}
}

let cachedApiDir: string | null = null;
const planCachesByArs = new Map<string, PlanCache>();

function getPlanCache(ars: string): PlanCache {
	const apiDir = resolveApiDir();
	if (apiDir !== cachedApiDir) {
		planCachesByArs.clear();
		cachedApiDir = apiDir;
	}
	let cache = planCachesByArs.get(ars);
	if (!cache) {
		cache = new PlanCache(ars);
		planCachesByArs.set(ars, cache);
	}
	return cache;
}

function basisStatus(isActual: boolean, locale: Locale): { status: "actual" | "plan"; statusLabel: string } {
	const t = copy[locale].ui;
	const status = isActual ? "actual" : "plan";
	return {
		status,
		statusLabel: isActual ? t.yearStatusActual : t.yearStatusPlanned,
	};
}

function groupByDecade(items: readonly YearMenuItem[], locale: Locale): YearMenuGroup[] {
	const t = copy[locale].ui;
	const groups: YearMenuGroup[] = [];
	const byDecade = new Map<number, YearMenuGroup>();
	for (const item of items) {
		const decade = Math.floor(item.year / 10) * 10;
		let group = byDecade.get(decade);
		if (!group) {
			group = {
				decade,
				heading: fill(t.yearDecadeHeading, { decade }),
				items: [],
			};
			byDecade.set(decade, group);
			groups.push(group);
		}
		group.items.push(item);
	}
	return groups;
}

function assemblePlanHeader(
	ctx: YearContext,
	resolvedItems: readonly YearMenuItem[],
	locale: Locale,
	pageIsActual: boolean = ctx.isActual,
): PlanHeaderData {
	const t = copy[locale].ui;
	const byYear = new Map(resolvedItems.map((item) => [item.year, item]));

	const toNeighbor = (year: number): YearNeighborLink | null => {
		const match = byYear.get(year);
		if (!match) return null;
		return {
			year: match.year,
			href: match.href,
			isFallback: match.isFallback,
			ariaLabel: match.isFallback
				? fill(t.yearFallbackAria, { year: match.year, fallback: t.yearFallbackLabel })
				: undefined,
		};
	};

	const prevNeighbor = toNeighbor(ctx.fiscalYear - 1);
	const nextNeighbor = toNeighbor(ctx.fiscalYear + 1);
	const useDecades = resolvedItems.length > DECADE_GROUP_THRESHOLD;

	return {
		fiscalYear: ctx.fiscalYear,
		view: ctx.view,
		basisLabel: pageIsActual ? t.yearStatusActual : t.yearStatusPlanned,
		prevNeighbor,
		nextNeighbor,
		items: useDecades ? [] : [...resolvedItems],
		decadeGroups: useDecades ? groupByDecade(resolvedItems, locale) : [],
		hasNeighborFallback: Boolean(prevNeighbor?.isFallback || nextNeighbor?.isFallback),
		hasMenuFallback: resolvedItems.some((item) => item.isFallback),
	};
}

function buildMenuItem(
	fiscalYear: number,
	targetIsActual: boolean,
	href: string,
	isCurrent: boolean,
	isFallback: boolean,
	locale: Locale,
): YearMenuItem {
	const t = copy[locale].ui;
	const { status, statusLabel } = basisStatus(targetIsActual, locale);
	return {
		year: fiscalYear,
		status,
		statusLabel,
		href,
		isCurrent,
		isFallback,
		ariaLabel: isFallback
			? fill(t.yearFallbackWithStatusAria, {
					year: fiscalYear,
					status: statusLabel,
					fallback: t.yearFallbackLabel,
				})
			: undefined,
	};
}

function buildAccountsRootOnlyBasisControl(ctx: YearContext, locale: Locale): BasisControlData {
	const t = copy[locale];
	const [beforeRaw, afterRaw = ""] = t.ui.basisNoteAccountsRootOnly.split("{link}");
	return {
		kind: "note",
		reason: "fallback",
		textBefore: fill(beforeRaw, { year: ctx.fiscalYear }),
		link: {
			href: yearRoute(locale, ctx.fiscalYear, "default"),
			label: t.nodeKinds.root,
			suffix: fill(t.ui.basisNoteFallbackSuffix, { status: t.ui.yearStatusActual }),
		},
		textAfter: fill(afterRaw, { year: ctx.fiscalYear }),
	};
}

function buildBasisControl(
	ctx: YearContext,
	placeKind: "level" | "unit",
	currentHref: string,
	otherTarget: ResolvedPlaceTarget | null,
	locale: Locale,
): BasisControlData {
	const t = copy[locale];
	if (!ctx.hasBothViews) {
		if (ctx.entry.status === "plan") {
			return {
				kind: "note",
				reason: "plan-only",
				textBefore: fill(t.ui.basisNotePlanOnly, { year: ctx.fiscalYear }),
			};
		}
		return {
			kind: "note",
			reason: "actual-only",
			textBefore: fill(t.ui.basisNoteActualOnly, { year: ctx.fiscalYear }),
		};
	}

	if (otherTarget && !otherTarget.isFallback) {
		const actualHref = ctx.view === "default" ? currentHref : otherTarget.href;
		const plannedHref = ctx.view === "plan" ? currentHref : otherTarget.href;
		return {
			kind: "switch",
			ariaLabel: t.ui.basisSwitchLabel,
			prefix: t.ui.basisSwitchPrefix,
			items: [
				{ kind: "actual", label: t.ui.viewActual, href: actualHref, isCurrent: ctx.view === "default" },
				{ kind: "planned", label: t.ui.viewPlanned, href: plannedHref, isCurrent: ctx.view === "plan" },
			],
		};
	}

	const fallback = otherTarget ?? {
		href: yearRoute(locale, ctx.fiscalYear, ctx.view === "default" ? "plan" : "default"),
		isFallback: true,
		fallbackTargetLabel: null,
	};
	const template =
		placeKind === "unit"
			? ctx.isActual
				? t.ui.basisNoteUnitMissingInPlan
				: t.ui.basisNoteUnitMissingInActual
			: ctx.isActual
				? t.ui.basisNoteLevelMissingInPlan
				: t.ui.basisNoteLevelMissingInActual;
	const [beforeRaw, afterRaw = ""] = template.split("{link}");
	const otherStatusWord = ctx.isActual ? t.ui.yearStatusPlanned : t.ui.yearStatusActual;
	const hasApiLabel = fallback.fallbackTargetLabel !== null;
	const linkLabel = fallback.fallbackTargetLabel ?? t.nodeKinds.root;

	return {
		kind: "note",
		reason: "fallback",
		textBefore: fill(beforeRaw, { year: ctx.fiscalYear }),
		link: {
			href: fallback.href,
			label: linkLabel,
			labelLang: hasApiLabel && locale !== "de" ? "de" : undefined,
			suffix: fill(t.ui.basisNoteFallbackSuffix, { status: otherStatusWord }),
		},
		textAfter: fill(afterRaw, { year: ctx.fiscalYear }),
	};
}

/** Header year navigation and on-page basis control for a year start page (/{year}/, /{year}/plan/). */
export function buildYearHomeContext(budget: Budget, ctx: YearContext, locale: Locale): YearPageContext {
	const navigable = getNavigableYears(budget);
	const currentHref = yearRoute(locale, ctx.fiscalYear, ctx.view);

	const items: YearMenuItem[] = navigable.map((entry) => {
		if (entry.fiscal_year === ctx.fiscalYear) {
			return buildMenuItem(entry.fiscal_year, ctx.isActual, currentHref, true, false, locale);
		}
		const { view: wantedView } = selectTargetYearView(ctx.isActual, entry);
		const targetView = canonicalYearView(entry, wantedView, "root");
		const href = yearRoute(locale, entry.fiscal_year, targetView);
		const targetIsActual = targetPageIsActual(entry, targetView, "root");
		return buildMenuItem(entry.fiscal_year, targetIsActual, href, false, false, locale);
	});

	const otherView = canonicalYearView(ctx.entry, ctx.view === "default" ? "plan" : "default", "root");
	const otherTarget: ResolvedPlaceTarget | null = ctx.hasBothViews
		? {
				href: yearRoute(locale, ctx.fiscalYear, otherView),
				isFallback: false,
				fallbackTargetLabel: null,
			}
		: null;

	return {
		planHeader: assemblePlanHeader(ctx, items, locale),
		basisControl: buildBasisControl(ctx, "level", currentHref, otherTarget, locale),
	};
}

/** Header year navigation and on-page basis control for a lens node page. */
export async function buildLensContext(
	ars: string,
	budget: Budget,
	ctx: YearContext,
	lens: LensId,
	currentNode: Node,
	currentTaskTrail: readonly Pick<NodeRef, "id" | "label">[],
	locale: Locale,
): Promise<YearPageContext> {
	const navigable = getNavigableYears(budget);
	const isTaskRoot = lens === "task" && currentNode.kind === "root";
	const accountsOnlySubpage = !isTaskRoot && isAccountsOnlyActual(ctx.entry);
	const pageIsActual = isTaskRoot ? ctx.isActual : ctx.isPartsActual;
	const currentHref = lensRoute(
		locale,
		ctx.fiscalYear,
		lens,
		currentNode.kind === "root" ? undefined : currentNode.id,
		ctx.view,
	);
	const cache = getPlanCache(ars);

	const items: YearMenuItem[] = await Promise.all(
		navigable.map(async (entry) => {
			if (entry.fiscal_year === ctx.fiscalYear) {
				return buildMenuItem(entry.fiscal_year, pageIsActual, currentHref, true, false, locale);
			}
			const { view: wantedView, source: targetSource } = selectTargetYearView(pageIsActual, entry);
			const targetRootView = canonicalYearView(entry, wantedView, "root");
			const targetSubpageView = canonicalYearView(entry, wantedView, "subpage");
			const targetLoaded = await cache.get(targetSource.plan_year);
			const targetLensIndex = lens === "task" ? targetLoaded.task : targetLoaded.department;
			const resolved = resolveLensTarget(
				currentNode,
				lens,
				currentTaskTrail,
				targetLensIndex,
				targetLoaded.task,
				locale,
				entry.fiscal_year,
				targetRootView,
				targetLoaded.unitSlugs,
				targetSubpageView,
			);
			const targetIsActual = targetPageIsActualForHref(entry, resolved.href, locale);
			return buildMenuItem(entry.fiscal_year, targetIsActual, resolved.href, false, resolved.isFallback, locale);
		}),
	);

	if (accountsOnlySubpage) {
		return {
			planHeader: assemblePlanHeader(ctx, items, locale, false),
			basisControl: buildAccountsRootOnlyBasisControl(ctx, locale),
		};
	}

	let otherTarget: ResolvedPlaceTarget | null = null;
	if (ctx.hasBothViews && ctx.entry.planned) {
		const otherView: YearViewMode = ctx.view === "default" ? "plan" : "default";
		const otherRootView = canonicalYearView(ctx.entry, otherView, "root");
		const otherSubpageView = canonicalYearView(ctx.entry, otherView, "subpage");
		const otherPlanYear = otherView === "default" ? ctx.entry.best.plan_year : ctx.entry.planned.plan_year;
		const otherLoaded = await cache.get(otherPlanYear);
		const otherLensIndex = lens === "task" ? otherLoaded.task : otherLoaded.department;
		otherTarget = resolveLensTarget(
			currentNode,
			lens,
			currentTaskTrail,
			otherLensIndex,
			otherLoaded.task,
			locale,
			ctx.fiscalYear,
			otherRootView,
			otherLoaded.unitSlugs,
			otherSubpageView,
		);
	}

	return {
		planHeader: assemblePlanHeader(ctx, items, locale, pageIsActual),
		basisControl: buildBasisControl(ctx, "level", currentHref, otherTarget, locale),
	};
}

/** Header year navigation and on-page basis control for a unit detail page. */
export async function buildUnitContext(
	ars: string,
	budget: Budget,
	ctx: YearContext,
	slug: string,
	unitTaskTrail: readonly Pick<NodeRef, "id" | "label">[],
	locale: Locale,
): Promise<YearPageContext> {
	const navigable = getNavigableYears(budget);
	const accountsOnlySubpage = isAccountsOnlyActual(ctx.entry);
	const pageIsActual = ctx.isPartsActual;
	const currentHref = unitRoute(locale, ctx.fiscalYear, slug, ctx.view);
	const cache = getPlanCache(ars);

	const items: YearMenuItem[] = await Promise.all(
		navigable.map(async (entry) => {
			if (entry.fiscal_year === ctx.fiscalYear) {
				return buildMenuItem(entry.fiscal_year, pageIsActual, currentHref, true, false, locale);
			}
			const { view: wantedView, source: targetSource } = selectTargetYearView(pageIsActual, entry);
			const targetRootView = canonicalYearView(entry, wantedView, "root");
			const targetSubpageView = canonicalYearView(entry, wantedView, "subpage");
			const targetLoaded = await cache.get(targetSource.plan_year);
			const resolved = resolveUnitTarget(
				slug,
				unitTaskTrail,
				targetLoaded.unitSlugs.has(slug),
				targetLoaded.task,
				locale,
				entry.fiscal_year,
				targetRootView,
				targetSubpageView,
			);
			const targetIsActual = targetPageIsActualForHref(entry, resolved.href, locale);
			return buildMenuItem(entry.fiscal_year, targetIsActual, resolved.href, false, resolved.isFallback, locale);
		}),
	);

	if (accountsOnlySubpage) {
		return {
			planHeader: assemblePlanHeader(ctx, items, locale, false),
			basisControl: buildAccountsRootOnlyBasisControl(ctx, locale),
		};
	}

	let otherTarget: ResolvedPlaceTarget | null = null;
	if (ctx.hasBothViews && ctx.entry.planned) {
		const otherView: YearViewMode = ctx.view === "default" ? "plan" : "default";
		const otherRootView = canonicalYearView(ctx.entry, otherView, "root");
		const otherSubpageView = canonicalYearView(ctx.entry, otherView, "subpage");
		const otherPlanYear = otherView === "default" ? ctx.entry.best.plan_year : ctx.entry.planned.plan_year;
		const otherLoaded = await cache.get(otherPlanYear);
		otherTarget = resolveUnitTarget(
			slug,
			unitTaskTrail,
			otherLoaded.unitSlugs.has(slug),
			otherLoaded.task,
			locale,
			ctx.fiscalYear,
			otherRootView,
			otherSubpageView,
		);
	}

	return {
		planHeader: assemblePlanHeader(ctx, items, locale, pageIsActual),
		basisControl: buildBasisControl(ctx, "unit", currentHref, otherTarget, locale),
	};
}
