// Builds the header's fiscal-year navigation (neighbours + closed <details>
// list of all navigable years + basis word) for every page of the portal, and
// the on-page basis control (switch group or explanatory note) for year pages.
// Reads frozen answers solely through src/lib/api/.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import {
	directoryRoute,
	expenseKindRoute,
	incomeKindRoute,
	incomeRoute,
	investmentsRoute,
	type KindRouteRef,
	lensRoute,
	supplementRoute,
	topicRoute,
	unitRoute,
	type YearViewMode,
	yearRoute,
} from "../i18n/routes.ts";
import { collectAccountsDrilldownRows } from "./accounts-items.ts";
import {
	type Budget,
	fingerprintPlanFiles,
	getAccounts,
	getIncome,
	getLens,
	getPlan,
	type LensId,
	type Node,
	type NodeRef,
	resolveApiDir,
	type Topic,
} from "./api/index.ts";
import {
	type ColumnRef,
	canonicalIncomeKindView,
	canonicalInvestmentsView,
	canonicalYearView,
	getNavigableYears,
	getPlanningYears,
	hasAccountsResult,
	indexLensTree,
	isAccountsOnlyActual,
	isPreliminaryFigureKind,
	type LensIndex,
	type PageBasis,
	type ResolvedPlaceTarget,
	resolveIncomePageBasis,
	resolveInvestmentsPageBasis,
	resolveLensTarget,
	resolvePageBasis,
	resolvePageBasisForHref,
	resolveUnitTarget,
	selectTargetYearView,
	type YearContext,
} from "./budget.ts";
import { formatEuroExact } from "./format.ts";
import { findIncomeKindByRow, hasReportedIncomeKinds, resolveIncomeKindLabel, selectIncomeView } from "./income.ts";
import { fill, normalizePrintedLabel } from "./text.ts";
import { findTopicYear } from "./topics.ts";

/** Threshold above which the year list groups entries under one heading per decade. */
export const DECADE_GROUP_THRESHOLD = 12;

export interface FallbackParts {
	before: string;
	target?: string;
	targetLang?: string;
	after: string;
}

export interface YearNeighborLink {
	year: number;
	href: string;
	isFallback: boolean;
	statusLabel: string;
	fallbackText?: string;
	/** Always set so screen readers hear year, target status word, and any fallback target. */
	ariaLabel: string;
}

export interface YearMenuItem {
	year: number;
	basis: PageBasis;
	status: "actual" | "plan";
	statusLabel: string;
	href: string;
	isCurrent: boolean;
	isFallback: boolean;
	fallbackText?: string;
	fallbackParts?: FallbackParts;
	/** Set on fallback links so assistive tech reads year, status and the named fallback target. */
	ariaLabel?: string;
}

export interface YearMenuGroup {
	decade: number;
	heading: string;
	items: YearMenuItem[];
}

export interface YearPlanningMenuItem {
	year: number;
	statusLabel: string;
}

export interface PlanHeaderData {
	/** Active fiscal year on year/level/unit pages; null on pages without a current year. */
	fiscalYear: number | null;
	view: YearViewMode | null;
	basis: PageBasis | null;
	/** Status word matching `<main data-basis>` on year pages; null on pages without a current year. */
	basisLabel: string | null;
	/** Summary text shown when `fiscalYear === null` ("Jahr wählen" / "Choose a year"). */
	chooseYearLabel: string;
	prevNeighbor: YearNeighborLink | null;
	nextNeighbor: YearNeighborLink | null;
	/** Flat list of navigable years newest first when <= 12 years; empty when grouped by decade. */
	items: YearMenuItem[];
	/** Decade groups newest first when > 12 navigable years; empty otherwise. */
	decadeGroups: YearMenuGroup[];
	/** Planning-only years shown as plain text (no links) under a separator in the year menu. */
	planningSeparatorLabel: string;
	planningItems: YearPlanningMenuItem[];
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

/** Localized status word for a page's display basis (used in year menu, header, neighbour aria-labels, and `<main data-basis>`). */
export function basisStatusWord(basis: PageBasis, locale: Locale): string {
	const t = copy[locale].ui;
	switch (basis) {
		case "plan":
			return t.yearStatusPlanned;
		case "actual":
			return t.yearStatusActual;
		case "actual-provisional":
			return t.yearStatusActualProvisional;
		case "actual-plan-split":
			return t.yearStatusActualPlanSplit;
	}
}

function buildFallbackDisplay(
	fallbackTargetLabel: string | null,
	locale: Locale,
	labelIsLocalized = false,
): { text: string; parts: FallbackParts } {
	const t = copy[locale].ui;
	if (fallbackTargetLabel === null) {
		return {
			text: t.yearFallbackRoot,
			parts: { before: t.yearFallbackRoot, after: "" },
		};
	}
	const target = normalizePrintedLabel(fallbackTargetLabel);
	const [before, after = ""] = t.yearFallbackNamed.split("{target}");
	return {
		text: fill(t.yearFallbackNamed, { target }),
		parts: {
			before,
			target,
			targetLang: !labelIsLocalized && locale !== "de" ? "de" : undefined,
			after,
		},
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

function buildMenuItem(
	fiscalYear: number,
	basis: PageBasis,
	href: string,
	isCurrent: boolean,
	isFallback: boolean,
	fallbackTargetLabel: string | null,
	locale: Locale,
	fallbackLabelIsLocalized = false,
): YearMenuItem {
	const t = copy[locale].ui;
	const status: "actual" | "plan" = basis === "plan" ? "plan" : "actual";
	const statusLabel = basisStatusWord(basis, locale);
	const fallback = isFallback ? buildFallbackDisplay(fallbackTargetLabel, locale, fallbackLabelIsLocalized) : null;
	return {
		year: fiscalYear,
		basis,
		status,
		statusLabel,
		href,
		isCurrent,
		isFallback,
		fallbackText: fallback?.text,
		fallbackParts: fallback?.parts,
		ariaLabel: fallback
			? fill(t.yearFallbackWithStatusAria, {
					year: fiscalYear,
					status: statusLabel,
					fallback: fallback.text,
				})
			: undefined,
	};
}

function buildPlanningMenuItems(budget: Budget, locale: Locale): YearPlanningMenuItem[] {
	const statusLabel = copy[locale].ui.yearStatusPlanning;
	return getPlanningYears(budget).map((entry) => ({
		year: entry.fiscal_year,
		statusLabel,
	}));
}

function assemblePlanHeader(
	fiscalYear: number | null,
	view: YearViewMode | null,
	currentBasis: PageBasis | null,
	resolvedItems: readonly YearMenuItem[],
	planningItems: readonly YearPlanningMenuItem[],
	locale: Locale,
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
			statusLabel: match.statusLabel,
			fallbackText: match.fallbackText,
			ariaLabel:
				match.isFallback && match.fallbackText
					? fill(t.yearFallbackAria, {
							year: match.year,
							status: match.statusLabel,
							fallback: match.fallbackText,
						})
					: fill(t.yearNeighborAria, {
							year: match.year,
							status: match.statusLabel,
						}),
		};
	};

	const prevNeighbor = fiscalYear !== null ? toNeighbor(fiscalYear - 1) : null;
	const nextNeighbor = fiscalYear !== null ? toNeighbor(fiscalYear + 1) : null;
	const useDecades = resolvedItems.length > DECADE_GROUP_THRESHOLD;

	return {
		fiscalYear,
		view,
		basis: currentBasis,
		basisLabel: currentBasis !== null ? basisStatusWord(currentBasis, locale) : null,
		chooseYearLabel: t.chooseYear,
		prevNeighbor,
		nextNeighbor,
		items: useDecades ? [] : [...resolvedItems],
		decadeGroups: useDecades ? groupByDecade(resolvedItems, locale) : [],
		planningSeparatorLabel: t.planningMenuSeparator,
		planningItems: [...planningItems],
		hasNeighborFallback: Boolean(prevNeighbor?.isFallback || nextNeighbor?.isFallback),
		hasMenuFallback: resolvedItems.some((item) => item.isFallback),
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
	defaultPageBasis: PageBasis,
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
		const isProvisionalActual =
			defaultPageBasis === "actual-provisional" ||
			(placeKind === "unit"
				? isPreliminaryFigureKind(ctx.entry.parts_figure_kind)
				: isPreliminaryFigureKind(ctx.entry.figure_kind));
		return {
			kind: "note",
			reason: "actual-only",
			textBefore: fill(isProvisionalActual ? t.ui.basisNoteProvisionalOnly : t.ui.basisNoteActualOnly, {
				year: ctx.fiscalYear,
			}),
		};
	}

	if (otherTarget && !otherTarget.isFallback) {
		const actualHref = ctx.view === "default" ? currentHref : otherTarget.href;
		const plannedHref = ctx.view === "plan" ? currentHref : otherTarget.href;
		const actualLabel = defaultPageBasis === "actual-plan-split" ? t.ui.yearStatusActualPlanSplit : t.ui.viewActual;
		return {
			kind: "switch",
			ariaLabel: t.ui.basisSwitchLabel,
			prefix: t.ui.controlGroupBasis,
			items: [
				{ kind: "actual", label: actualLabel, href: actualHref, isCurrent: ctx.view === "default" },
				{ kind: "planned", label: t.ui.viewPlanned, href: plannedHref, isCurrent: ctx.view === "plan" },
			],
		};
	}

	const fallback = otherTarget ?? {
		href: yearRoute(locale, ctx.fiscalYear, ctx.view === "default" ? "plan" : "default"),
		isFallback: true,
		fallbackTargetLabel: null,
	};
	const actualSideProvisional =
		defaultPageBasis === "actual-provisional" ||
		(placeKind === "unit"
			? isPreliminaryFigureKind(ctx.entry.parts_figure_kind)
			: isPreliminaryFigureKind(ctx.entry.figure_kind));
	const template =
		placeKind === "unit"
			? ctx.isActual
				? actualSideProvisional
					? t.ui.basisNoteUnitMissingInPlanProvisional
					: t.ui.basisNoteUnitMissingInPlan
				: actualSideProvisional
					? t.ui.basisNoteUnitMissingInActualProvisional
					: t.ui.basisNoteUnitMissingInActual
			: ctx.isActual
				? actualSideProvisional
					? t.ui.basisNoteLevelMissingInPlanProvisional
					: t.ui.basisNoteLevelMissingInPlan
				: actualSideProvisional
					? t.ui.basisNoteLevelMissingInActualProvisional
					: t.ui.basisNoteLevelMissingInActual;
	const [beforeRaw, afterRaw = ""] = template.split("{link}");
	const otherStatusWord = ctx.isActual
		? t.ui.yearStatusPlanned
		: actualSideProvisional
			? t.ui.yearStatusActualProvisional
			: t.ui.yearStatusActual;
	const hasApiLabel = fallback.fallbackTargetLabel !== null;
	const linkLabel = fallback.fallbackTargetLabel
		? normalizePrintedLabel(fallback.fallbackTargetLabel)
		: t.nodeKinds.root;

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

/** Neutral header year navigation for pages without a current year (/, /daten/, /methode/, /glossar/, 404, /verlauf/aufgabe/). */
export function buildNeutralPlanHeader(budget: Budget, locale: Locale): PlanHeaderData {
	const navigable = getNavigableYears(budget);
	const items: YearMenuItem[] = navigable.map((entry) => {
		const href = yearRoute(locale, entry.fiscal_year, "default");
		const targetBasis = resolvePageBasis(entry, "default", true, true);
		return buildMenuItem(entry.fiscal_year, targetBasis, href, false, false, null, locale);
	});
	return assemblePlanHeader(null, null, null, items, buildPlanningMenuItems(budget, locale), locale);
}

/** Header year navigation for trend pages: no current year, keeps the task node in each target year's best view where it exists. */
export async function buildTrendPlanHeader(
	ars: string,
	budget: Budget,
	nodeId: string,
	nodeKind: Node["kind"],
	nodeTrail: readonly Pick<NodeRef, "id" | "label">[],
	locale: Locale,
): Promise<PlanHeaderData> {
	if (nodeKind === "root" || nodeId === "root") {
		return buildNeutralPlanHeader(budget, locale);
	}
	const navigable = getNavigableYears(budget);
	const cache = getPlanCache(ars);
	const syntheticNode: Node = {
		id: nodeId,
		parent: null,
		kind: nodeKind,
		label: nodeTrail[nodeTrail.length - 1]?.label ?? nodeId,
		code: null,
		unit: null,
		figures: [],
	};
	const items: YearMenuItem[] = await Promise.all(
		navigable.map(async (entry) => {
			const targetLoaded = await cache.get(entry.best.plan_year);
			const resolved = resolveLensTarget(
				syntheticNode,
				"task",
				nodeTrail,
				targetLoaded.task,
				targetLoaded.task,
				locale,
				entry.fiscal_year,
				"default",
				targetLoaded.unitSlugs,
				"default",
			);
			const targetBasis = resolvePageBasisForHref(entry, resolved.href, locale);
			return buildMenuItem(
				entry.fiscal_year,
				targetBasis,
				resolved.href,
				false,
				resolved.isFallback,
				resolved.fallbackTargetLabel,
				locale,
			);
		}),
	);
	return assemblePlanHeader(null, null, null, items, buildPlanningMenuItems(budget, locale), locale);
}

/** Header year navigation and on-page basis control for a year start page (/{year}/, /{year}/plan/). */
export function buildYearHomeContext(budget: Budget, ctx: YearContext, locale: Locale): YearPageContext {
	const navigable = getNavigableYears(budget);
	const planningItems = buildPlanningMenuItems(budget, locale);
	const stayInPlanView = ctx.view === "plan" && ctx.hasBothViews;
	const currentHref = yearRoute(locale, ctx.fiscalYear, ctx.view);
	const currentBasis = resolvePageBasis(ctx.entry, ctx.view, true, true);
	const defaultBasis = resolvePageBasis(ctx.entry, "default", true, true);

	const items: YearMenuItem[] = navigable.map((entry) => {
		if (entry.fiscal_year === ctx.fiscalYear) {
			return buildMenuItem(entry.fiscal_year, currentBasis, currentHref, true, false, null, locale);
		}
		const { view: wantedView } = selectTargetYearView(stayInPlanView, entry);
		const targetView = canonicalYearView(entry, wantedView, "root");
		const href = yearRoute(locale, entry.fiscal_year, targetView);
		const targetBasis = resolvePageBasis(entry, targetView, true, true);
		return buildMenuItem(entry.fiscal_year, targetBasis, href, false, false, null, locale);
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
		planHeader: assemblePlanHeader(ctx.fiscalYear, ctx.view, currentBasis, items, planningItems, locale),
		basisControl: buildBasisControl(ctx, "level", currentHref, otherTarget, defaultBasis, locale),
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
	const isRoot = currentNode.kind === "root";
	const isTaskRoot = lens === "task" && isRoot;
	const accountsOnlySubpage = !isTaskRoot && isAccountsOnlyActual(ctx.entry);
	const stayInPlanView = ctx.view === "plan" && ctx.hasBothViews;
	const currentBasis = resolvePageBasis(ctx.entry, ctx.view, isRoot, lens === "task");
	const defaultBasis = resolvePageBasis(ctx.entry, "default", isRoot, lens === "task");
	const currentHref = lensRoute(locale, ctx.fiscalYear, lens, isRoot ? undefined : currentNode.id, ctx.view);
	const cache = getPlanCache(ars);

	const items: YearMenuItem[] = await Promise.all(
		navigable.map(async (entry) => {
			if (entry.fiscal_year === ctx.fiscalYear) {
				return buildMenuItem(entry.fiscal_year, currentBasis, currentHref, true, false, null, locale);
			}
			const { view: wantedView, source: targetSource } = selectTargetYearView(stayInPlanView, entry);
			const targetRootView = canonicalYearView(entry, wantedView, "root");
			const targetSubpageView = canonicalYearView(entry, wantedView, "subpage");
			const targetLoaded = await cache.get(targetSource.plan_year);
			const targetLensIndex = lens === "task" ? targetLoaded.task : targetLoaded.department;
			const targetCol: ColumnRef = { fiscalYear: entry.fiscal_year, role: targetSource.role };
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
				targetCol,
			);
			const targetBasis = resolvePageBasisForHref(entry, resolved.href, locale);
			return buildMenuItem(
				entry.fiscal_year,
				targetBasis,
				resolved.href,
				false,
				resolved.isFallback,
				resolved.fallbackTargetLabel,
				locale,
			);
		}),
	);

	const planningItems = buildPlanningMenuItems(budget, locale);
	if (accountsOnlySubpage) {
		return {
			planHeader: assemblePlanHeader(ctx.fiscalYear, ctx.view, currentBasis, items, planningItems, locale),
			basisControl: buildAccountsRootOnlyBasisControl(ctx, locale),
		};
	}

	let otherTarget: ResolvedPlaceTarget | null = null;
	if (ctx.hasBothViews && ctx.entry.planned) {
		const otherView: YearViewMode = ctx.view === "default" ? "plan" : "default";
		const otherRootView = canonicalYearView(ctx.entry, otherView, "root");
		const otherSubpageView = canonicalYearView(ctx.entry, otherView, "subpage");
		const otherSource = otherView === "default" ? ctx.entry.best : ctx.entry.planned;
		const otherPlanYear = otherSource.plan_year;
		const otherCol: ColumnRef = { fiscalYear: ctx.fiscalYear, role: otherSource.role };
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
			otherCol,
		);
	}

	return {
		planHeader: assemblePlanHeader(ctx.fiscalYear, ctx.view, currentBasis, items, planningItems, locale),
		basisControl: buildBasisControl(ctx, "level", currentHref, otherTarget, defaultBasis, locale),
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
	isWholeBudget = false,
): Promise<YearPageContext> {
	const navigable = getNavigableYears(budget);
	const accountsOnlySubpage = !isWholeBudget && isAccountsOnlyActual(ctx.entry);
	const stayInPlanView = ctx.view === "plan" && ctx.hasBothViews;
	const currentBasis = resolvePageBasis(ctx.entry, ctx.view, isWholeBudget, true);
	const defaultBasis = resolvePageBasis(ctx.entry, "default", isWholeBudget, true);
	const currentHref = unitRoute(locale, ctx.fiscalYear, slug, ctx.view);
	const cache = getPlanCache(ars);

	const items: YearMenuItem[] = await Promise.all(
		navigable.map(async (entry) => {
			if (entry.fiscal_year === ctx.fiscalYear) {
				return buildMenuItem(entry.fiscal_year, currentBasis, currentHref, true, false, null, locale);
			}
			const { view: wantedView, source: primarySource } = selectTargetYearView(stayInPlanView, entry);
			const targetRootView = canonicalYearView(entry, wantedView, "root");
			const targetSubpageView = canonicalYearView(entry, wantedView, "subpage");
			const primaryLoaded = await cache.get(primarySource.plan_year);

			let resolved: ResolvedPlaceTarget;
			let resolvedWholeBudgetView: YearViewMode | null = null;
			const targetUnitView = isWholeBudget ? targetRootView : targetSubpageView;
			if (primaryLoaded.unitSlugs.has(slug)) {
				resolved = {
					href: unitRoute(locale, entry.fiscal_year, slug, targetUnitView),
					isFallback: false,
					fallbackTargetLabel: null,
				};
				if (isWholeBudget) resolvedWholeBudgetView = targetUnitView;
			} else {
				// Requirement 4: try the unit in the target year's alternate view before falling back to an ancestor.
				let altResolved: ResolvedPlaceTarget | null = null;
				if (wantedView === "default" && entry.planned && entry.planned.plan_year !== entry.best.plan_year) {
					const planLoaded = await cache.get(entry.planned.plan_year);
					if (planLoaded.unitSlugs.has(slug)) {
						const altView = canonicalYearView(entry, "plan", isWholeBudget ? "root" : "subpage");
						altResolved = {
							href: unitRoute(locale, entry.fiscal_year, slug, altView),
							isFallback: false,
							fallbackTargetLabel: null,
						};
						if (isWholeBudget) resolvedWholeBudgetView = altView;
					}
				} else if (wantedView === "plan" && entry.best.plan_year !== primarySource.plan_year) {
					const bestLoaded = await cache.get(entry.best.plan_year);
					if (bestLoaded.unitSlugs.has(slug)) {
						altResolved = {
							href: unitRoute(locale, entry.fiscal_year, slug, "default"),
							isFallback: false,
							fallbackTargetLabel: null,
						};
						if (isWholeBudget) resolvedWholeBudgetView = "default";
					}
				}
				resolved =
					altResolved ??
					resolveUnitTarget(
						slug,
						unitTaskTrail,
						false,
						primaryLoaded.task,
						locale,
						entry.fiscal_year,
						targetRootView,
						targetSubpageView,
					);
			}

			const targetBasis =
				resolvedWholeBudgetView !== null
					? resolvePageBasis(entry, resolvedWholeBudgetView, true, true)
					: resolvePageBasisForHref(entry, resolved.href, locale);
			return buildMenuItem(
				entry.fiscal_year,
				targetBasis,
				resolved.href,
				false,
				resolved.isFallback,
				resolved.fallbackTargetLabel,
				locale,
			);
		}),
	);

	const planningItems = buildPlanningMenuItems(budget, locale);
	if (accountsOnlySubpage) {
		return {
			planHeader: assemblePlanHeader(ctx.fiscalYear, ctx.view, currentBasis, items, planningItems, locale),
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
		if (isWholeBudget && otherLoaded.unitSlugs.has(slug)) {
			otherTarget = {
				href: unitRoute(locale, ctx.fiscalYear, slug, otherRootView),
				isFallback: false,
				fallbackTargetLabel: null,
			};
		} else {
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
	}

	return {
		planHeader: assemblePlanHeader(ctx.fiscalYear, ctx.view, currentBasis, items, planningItems, locale),
		basisControl: buildBasisControl(
			ctx,
			isWholeBudget ? "level" : "unit",
			currentHref,
			otherTarget,
			defaultBasis,
			locale,
		),
	};
}

/** Check whether a fiscal year + view has an income overview page (at least one ordinary income kind). */
async function entryHasIncomePage(
	ars: string,
	_cache: PlanCache,
	entry: Budget["years"] extends (infer T)[] | undefined ? T : never,
	view: YearViewMode,
): Promise<boolean> {
	const income = await getIncome(ars, entry.fiscal_year);
	const incomeView = selectIncomeView(income, view);
	return hasReportedIncomeKinds(incomeView);
}

/** Resolve the display label and accounts-source flag for a fiscal year + view income-kind drill-down page, or null if none exists. */
async function resolveEntryIncomeKindTarget(
	ars: string,
	_cache: PlanCache,
	entry: Budget["years"] extends (infer T)[] | undefined ? T : never,
	view: YearViewMode,
	row: number,
	locale: Locale,
): Promise<{ kindRef: KindRouteRef; label: string; fromAccounts: boolean } | null> {
	const income = await getIncome(ars, entry.fiscal_year);
	const incomeView = selectIncomeView(income, view);
	const kind = findIncomeKindByRow(incomeView, row);
	if (!kind?.has_drilldown) return null;
	return {
		kindRef: kind,
		label: resolveIncomeKindLabel(kind, row, locale).label,
		fromAccounts: kind.breakdown_source === "accounts",
	};
}

/** Header year navigation and on-page basis control for income overview and income-kind drill-down pages. */
export async function buildIncomeContext(
	ars: string,
	budget: Budget,
	ctx: YearContext,
	kindRef: KindRouteRef | null,
	locale: Locale,
	fromAccounts = false,
): Promise<YearPageContext> {
	const t = copy[locale];
	const navigable = getNavigableYears(budget);
	const kindRow = kindRef?.row ?? null;
	const isIncomeRoot = kindRow === null;
	const stayInPlanView = ctx.view === "plan" && ctx.hasBothViews;
	const currentBasis = resolveIncomePageBasis(ctx.entry, ctx.view, isIncomeRoot, fromAccounts);
	const defaultBasis = resolveIncomePageBasis(ctx.entry, "default", isIncomeRoot, fromAccounts);
	const currentHref =
		isIncomeRoot || !kindRef
			? incomeRoute(locale, ctx.fiscalYear, ctx.view)
			: incomeKindRoute(locale, ctx.fiscalYear, kindRef, ctx.view);
	const cache = getPlanCache(ars);

	const items: YearMenuItem[] = await Promise.all(
		navigable.map(async (entry) => {
			if (entry.fiscal_year === ctx.fiscalYear) {
				return buildMenuItem(entry.fiscal_year, currentBasis, currentHref, true, false, null, locale);
			}
			const { view: wantedView } = selectTargetYearView(stayInPlanView, entry);
			const targetRootView = canonicalYearView(entry, wantedView, "root");
			const targetKindView = canonicalIncomeKindView(entry, wantedView);

			let href: string;
			let isFallback = false;
			let fallbackTargetLabel: string | null = null;
			let fallbackLocalized = false;
			let targetFromAccounts = false;

			if (!isIncomeRoot) {
				const targetKind = await resolveEntryIncomeKindTarget(ars, cache, entry, targetKindView, kindRow, locale);
				if (targetKind !== null) {
					href = incomeKindRoute(locale, entry.fiscal_year, targetKind.kindRef, targetKindView);
					targetFromAccounts = targetKind.fromAccounts;
				} else if (await entryHasIncomePage(ars, cache, entry, targetRootView)) {
					href = incomeRoute(locale, entry.fiscal_year, targetRootView);
					isFallback = true;
					fallbackTargetLabel = t.income.breadcrumb;
					fallbackLocalized = true;
				} else {
					href = yearRoute(locale, entry.fiscal_year, targetRootView);
					isFallback = true;
				}
			} else if (await entryHasIncomePage(ars, cache, entry, targetRootView)) {
				href = incomeRoute(locale, entry.fiscal_year, targetRootView);
			} else {
				href = yearRoute(locale, entry.fiscal_year, targetRootView);
				isFallback = true;
			}

			const targetBasis = resolvePageBasisForHref(entry, href, locale, targetFromAccounts);
			return buildMenuItem(
				entry.fiscal_year,
				targetBasis,
				href,
				false,
				isFallback,
				fallbackTargetLabel,
				locale,
				fallbackLocalized,
			);
		}),
	);

	const planningItems = buildPlanningMenuItems(budget, locale);

	let otherTarget: ResolvedPlaceTarget | null = null;
	let otherFromAccounts = false;
	if (ctx.hasBothViews && ctx.entry.planned) {
		const otherView: YearViewMode = ctx.view === "default" ? "plan" : "default";
		const otherRootView = canonicalYearView(ctx.entry, otherView, "root");
		const otherKindView = canonicalIncomeKindView(ctx.entry, otherView);
		if (isIncomeRoot) {
			if (await entryHasIncomePage(ars, cache, ctx.entry, otherRootView)) {
				otherTarget = {
					href: incomeRoute(locale, ctx.fiscalYear, otherRootView),
					isFallback: false,
					fallbackTargetLabel: null,
				};
			} else {
				otherTarget = {
					href: yearRoute(locale, ctx.fiscalYear, otherRootView),
					isFallback: true,
					fallbackTargetLabel: null,
				};
			}
		} else {
			const otherKind = await resolveEntryIncomeKindTarget(ars, cache, ctx.entry, otherKindView, kindRow, locale);
			if (otherKind !== null) {
				otherFromAccounts = otherKind.fromAccounts;
				otherTarget = {
					href: incomeKindRoute(locale, ctx.fiscalYear, otherKind.kindRef, otherKindView),
					isFallback: false,
					fallbackTargetLabel: null,
				};
			} else if (isAccountsOnlyActual(ctx.entry) && ctx.view === "plan") {
				// Legacy accounts-only year whose accounts JSON carries no items: link to /year/einnahmen/.
				const incomeActualHref = incomeRoute(locale, ctx.fiscalYear, "default");
				return {
					planHeader: assemblePlanHeader(ctx.fiscalYear, ctx.view, currentBasis, items, planningItems, locale),
					basisControl: {
						kind: "note",
						reason: "fallback",
						textBefore: `${fill(t.income.basisNoteAccountsOnly, { year: ctx.fiscalYear })} `,
						link: {
							href: incomeActualHref,
							label: t.income.breadcrumb,
							suffix: fill(t.ui.basisNoteFallbackSuffix, { status: t.ui.yearStatusActual }),
						},
						textAfter: ".",
					},
				};
			} else if (fromAccounts && ctx.view === "default") {
				// Annual-accounts kind page carries the updated plan column in its own table even when the
				// budget plan has no separate single-account drill-down page for this kind.
				const hasPlanOverview = await entryHasIncomePage(ars, cache, ctx.entry, otherRootView);
				const fallbackHref = hasPlanOverview
					? incomeRoute(locale, ctx.fiscalYear, otherRootView)
					: yearRoute(locale, ctx.fiscalYear, otherRootView);
				return {
					planHeader: assemblePlanHeader(ctx.fiscalYear, ctx.view, currentBasis, items, planningItems, locale),
					basisControl: {
						kind: "note",
						reason: "fallback",
						textBefore: `${fill(t.income.basisNoteAccountsKindNoPlanSubpage, { year: ctx.fiscalYear })} `,
						link: {
							href: fallbackHref,
							label: hasPlanOverview ? t.income.breadcrumb : t.nav.home,
							suffix: fill(t.ui.basisNoteFallbackSuffix, { status: t.ui.yearStatusPlanned }),
						},
						textAfter: ".",
					},
				};
			} else if (await entryHasIncomePage(ars, cache, ctx.entry, otherRootView)) {
				otherTarget = {
					href: incomeRoute(locale, ctx.fiscalYear, otherRootView),
					isFallback: true,
					fallbackTargetLabel: t.income.breadcrumb,
				};
			} else {
				otherTarget = {
					href: yearRoute(locale, ctx.fiscalYear, otherRootView),
					isFallback: true,
					fallbackTargetLabel: null,
				};
			}
		}
	}

	const resolvedDefaultBasis =
		ctx.view === "plan" && !isIncomeRoot
			? resolveIncomePageBasis(ctx.entry, "default", false, otherFromAccounts)
			: defaultBasis;

	return {
		planHeader: assemblePlanHeader(ctx.fiscalYear, ctx.view, currentBasis, items, planningItems, locale),
		basisControl: buildBasisControl(ctx, "level", currentHref, otherTarget, resolvedDefaultBasis, locale),
	};
}

/** Header year navigation for annual-accounts expense-kind drill-down pages (`/{year}/ausgaben/{kind}/`). */
export async function buildExpenseKindContext(
	ars: string,
	budget: Budget,
	ctx: YearContext,
	kindRef: KindRouteRef,
	locale: Locale,
): Promise<PlanHeaderData> {
	const navigable = getNavigableYears(budget);
	const kindRow = kindRef.row;
	const currentHref = expenseKindRoute(locale, ctx.fiscalYear, kindRef);

	const items: YearMenuItem[] = await Promise.all(
		navigable.map(async (entry) => {
			if (entry.fiscal_year === ctx.fiscalYear) {
				return buildMenuItem(entry.fiscal_year, "actual", currentHref, true, false, null, locale);
			}
			const targetRootView = canonicalYearView(entry, "default", "root");
			let href = yearRoute(locale, entry.fiscal_year, targetRootView);
			let isFallback = true;
			if (kindRow !== undefined && hasAccountsResult(entry) && entry.accounts) {
				const accounts = await getAccounts(ars, entry.fiscal_year);
				if (collectAccountsDrilldownRows(accounts, "expenses").includes(kindRow)) {
					const rowObj = accounts.result.find((r) => r.row === kindRow);
					if (rowObj) {
						href = expenseKindRoute(locale, entry.fiscal_year, rowObj);
						isFallback = false;
					}
				}
			}
			const targetBasis = resolvePageBasisForHref(entry, href, locale, !isFallback);
			return buildMenuItem(entry.fiscal_year, targetBasis, href, false, isFallback, null, locale);
		}),
	);

	return assemblePlanHeader(ctx.fiscalYear, "default", "actual", items, buildPlanningMenuItems(budget, locale), locale);
}

/** Header year navigation and on-page basis control for investments and loans pages (/{year}/investitionen/). */
export function buildInvestmentsContext(budget: Budget, ctx: YearContext, locale: Locale): YearPageContext {
	const navigable = getNavigableYears(budget);
	const planningItems = buildPlanningMenuItems(budget, locale);
	const stayInPlanView = ctx.view === "plan" && ctx.hasBothViews;
	const currentHref = investmentsRoute(locale, ctx.fiscalYear, ctx.view);
	const currentBasis = resolveInvestmentsPageBasis(ctx.entry, ctx.view);
	const defaultBasis = resolveInvestmentsPageBasis(ctx.entry, "default");

	const items: YearMenuItem[] = navigable.map((entry) => {
		if (entry.fiscal_year === ctx.fiscalYear) {
			return buildMenuItem(entry.fiscal_year, currentBasis, currentHref, true, false, null, locale);
		}
		const { view: wantedView } = selectTargetYearView(stayInPlanView, entry);
		const targetView = canonicalInvestmentsView(entry, wantedView);
		const href = investmentsRoute(locale, entry.fiscal_year, targetView);
		const targetBasis = resolveInvestmentsPageBasis(entry, targetView);
		return buildMenuItem(entry.fiscal_year, targetBasis, href, false, false, null, locale);
	});

	const otherView = canonicalInvestmentsView(ctx.entry, ctx.view === "default" ? "plan" : "default");
	const otherTarget: ResolvedPlaceTarget | null =
		ctx.hasBothViews && otherView !== ctx.view
			? {
					href: investmentsRoute(locale, ctx.fiscalYear, otherView),
					isFallback: false,
					fallbackTargetLabel: null,
				}
			: null;

	return {
		planHeader: assemblePlanHeader(ctx.fiscalYear, ctx.view, currentBasis, items, planningItems, locale),
		basisControl: buildBasisControl(ctx, "level", currentHref, otherTarget, defaultBasis, locale),
	};
}

/** Header year navigation for a supplementary budget page (/{year}/nachtrag/ and /en/{year}/supplement/). */
export function buildSupplementContext(budget: Budget, ctx: YearContext, locale: Locale): YearPageContext {
	const navigable = getNavigableYears(budget);
	const planningItems = buildPlanningMenuItems(budget, locale);
	const supplementedYears = new Set(
		budget.plans.filter((p) => (p.supplements?.length ?? 0) > 0).map((p) => p.plan_year),
	);
	const currentHref = supplementRoute(locale, ctx.fiscalYear);
	const currentBasis: PageBasis = "plan";

	const items: YearMenuItem[] = navigable.map((entry) => {
		if (entry.fiscal_year === ctx.fiscalYear) {
			return buildMenuItem(entry.fiscal_year, currentBasis, currentHref, true, false, null, locale);
		}
		if (supplementedYears.has(entry.fiscal_year)) {
			return buildMenuItem(
				entry.fiscal_year,
				"plan",
				supplementRoute(locale, entry.fiscal_year),
				false,
				false,
				null,
				locale,
			);
		}
		const fallbackHref = yearRoute(locale, entry.fiscal_year, "default");
		const targetBasis = resolvePageBasis(entry, "default", true, true);
		return buildMenuItem(entry.fiscal_year, targetBasis, fallbackHref, false, true, null, locale);
	});

	// The page always shows the plan, whichever basis the year itself defaults to.
	const suppActualIsProvisional = isPreliminaryFigureKind(ctx.entry.figure_kind) || !hasAccountsResult(ctx.entry);
	const basisControl: BasisControlData = ctx.hasBothViews
		? buildSupplementBasisNote(ctx.fiscalYear, locale, suppActualIsProvisional)
		: buildBasisControl(ctx, "level", currentHref, null, currentBasis, locale);

	return {
		planHeader: assemblePlanHeader(ctx.fiscalYear, "default", currentBasis, items, planningItems, locale),
		basisControl,
	};
}

function buildSupplementBasisNote(fiscalYear: number, locale: Locale, isProvisional = false): BasisControlData {
	const t = copy[locale];
	const [before, after = ""] = (
		isProvisional ? t.ui.basisNoteSupplementPlanProvisional : t.ui.basisNoteSupplementPlan
	).split("{link}");
	return {
		kind: "note",
		reason: "fallback",
		textBefore: fill(before, { year: fiscalYear }),
		link: {
			href: yearRoute(locale, fiscalYear, "default"),
			label: t.nodeKinds.root,
			suffix: fill(t.ui.basisNoteFallbackSuffix, {
				status: isProvisional ? t.ui.yearStatusActualProvisional : t.ui.yearStatusActual,
			}),
		},
		textAfter: after,
	};
}

/** Header year navigation and basis note for the alphabetical A–Z directory page (/{year}/verzeichnis/ and /en/{year}/index/). */
export function buildDirectoryContext(budget: Budget, ctx: YearContext, locale: Locale): YearPageContext {
	const navigable = getNavigableYears(budget);
	const planningItems = buildPlanningMenuItems(budget, locale);
	const currentHref = directoryRoute(locale, ctx.fiscalYear);
	const currentBasis = resolvePageBasis(ctx.entry, "default", false, true);

	const items: YearMenuItem[] = navigable.map((entry) => {
		const isCurrent = entry.fiscal_year === ctx.fiscalYear;
		const href = directoryRoute(locale, entry.fiscal_year);
		const targetBasis = resolvePageBasis(entry, "default", false, true);
		return buildMenuItem(entry.fiscal_year, targetBasis, href, isCurrent, false, null, locale);
	});

	const otherTarget: ResolvedPlaceTarget | null = ctx.hasBothViews
		? {
				href: yearRoute(locale, ctx.fiscalYear, "plan"),
				isFallback: true,
				fallbackTargetLabel: null,
			}
		: null;

	return {
		planHeader: assemblePlanHeader(ctx.fiscalYear, "default", currentBasis, items, planningItems, locale),
		basisControl: buildBasisControl(ctx, "level", currentHref, otherTarget, currentBasis, locale),
	};
}

/** Header year navigation and basis note for a curated topic page (/{year}/themen/{topic}/ and /en/{year}/topics/{topic}/). */
export function buildTopicContext(budget: Budget, ctx: YearContext, topic: Topic, locale: Locale): YearPageContext {
	const navigable = getNavigableYears(budget);
	const planningItems = buildPlanningMenuItems(budget, locale);
	const currentHref = topicRoute(locale, ctx.fiscalYear, topic.id);
	const currentBasis = resolvePageBasis(ctx.entry, "default", false, true);

	const items: YearMenuItem[] = navigable.map((entry) => {
		if (entry.fiscal_year === ctx.fiscalYear) {
			return buildMenuItem(entry.fiscal_year, currentBasis, currentHref, true, false, null, locale);
		}
		const yearData = findTopicYear(topic, entry.fiscal_year);
		if (yearData?.has_page && yearData.parts.length > 0) {
			const href = topicRoute(locale, entry.fiscal_year, topic.id);
			const targetBasis = resolvePageBasis(entry, "default", false, true);
			return buildMenuItem(entry.fiscal_year, targetBasis, href, false, false, null, locale);
		}
		const fallbackHref = yearRoute(locale, entry.fiscal_year, "default");
		const targetBasis = resolvePageBasisForHref(entry, fallbackHref, locale);
		return buildMenuItem(entry.fiscal_year, targetBasis, fallbackHref, false, true, null, locale);
	});

	const yearData = findTopicYear(topic, ctx.fiscalYear);
	const showingActual = ctx.isPartsActual;
	const accountsOnlySubpage = isAccountsOnlyActual(ctx.entry);

	if (ctx.hasBothViews) {
		const otherAmount = showingActual ? (yearData?.planned_eur ?? null) : (yearData?.actual_eur ?? null);
		if (otherAmount !== null) {
			const t = copy[locale];
			const topicActualIsProvisional =
				currentBasis === "actual-provisional" || isPreliminaryFigureKind(ctx.entry.parts_figure_kind);
			const template = showingActual
				? topicActualIsProvisional
					? t.ui.basisNoteTopicHasPlanProvisional
					: t.ui.basisNoteTopicHasPlan
				: topicActualIsProvisional
					? t.ui.basisNoteTopicHasActualProvisional
					: t.ui.basisNoteTopicHasActual;
			const [beforeRaw, afterRaw = ""] = template.split("{link}");
			const otherView: YearViewMode = showingActual ? "plan" : "default";
			const otherStatusWord = showingActual
				? t.ui.yearStatusPlanned
				: topicActualIsProvisional
					? t.ui.yearStatusActualProvisional
					: t.ui.yearStatusActual;
			const slots = {
				year: ctx.fiscalYear,
				amount: formatEuroExact(otherAmount, locale),
				measure: t.ui.basisNoteTopicMeasure[topic.measure],
			};
			return {
				planHeader: assemblePlanHeader(ctx.fiscalYear, "default", currentBasis, items, planningItems, locale),
				basisControl: {
					kind: "note",
					reason: "fallback",
					textBefore: fill(beforeRaw, slots),
					link: {
						href: yearRoute(locale, ctx.fiscalYear, otherView),
						label: t.nodeKinds.root,
						suffix: fill(t.ui.basisNoteFallbackSuffix, { status: otherStatusWord }),
					},
					textAfter: fill(afterRaw, slots),
				},
			};
		}
	}

	if (accountsOnlySubpage) {
		return {
			planHeader: assemblePlanHeader(ctx.fiscalYear, "default", currentBasis, items, planningItems, locale),
			basisControl: buildAccountsRootOnlyBasisControl(ctx, locale),
		};
	}

	const otherTarget: ResolvedPlaceTarget | null = ctx.hasBothViews
		? {
				href: yearRoute(locale, ctx.fiscalYear, showingActual ? "plan" : "default"),
				isFallback: true,
				fallbackTargetLabel: null,
			}
		: null;

	return {
		planHeader: assemblePlanHeader(ctx.fiscalYear, "default", currentBasis, items, planningItems, locale),
		basisControl: buildBasisControl(ctx, "level", currentHref, otherTarget, currentBasis, locale),
	};
}
