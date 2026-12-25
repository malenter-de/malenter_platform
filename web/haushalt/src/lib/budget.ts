// Pure domain helpers for resolving fiscal years and views from Budget.years,
// navigating budget trees, grouping ranked levels into chart segments (max 7
// individual segments + "other"), computing outer-ring whole-budget context
// arcs, resolving lens/year/view switch targets, and serializing unit tables to
// UTF-8 CSV. Imports no catalogue and touches no filesystem.

import type { Locale } from "../i18n/locales.ts";
import {
	directoryRoute,
	expensesPathSegment,
	incomeRoute,
	investmentsRoute,
	lensRoute,
	supplementRoute,
	topicPathSegment,
	unitRoute,
	type YearViewMode,
	yearRoute,
} from "../i18n/routes.ts";
import type {
	Budget,
	FiscalYear,
	LensId,
	LensTree,
	Node,
	NodeRef,
	ResultFigures,
	Role,
	Table,
	YearSource,
} from "./api/index.ts";

import { type ChartSlot, MAX_SHADED_SEGMENTS, nodeColour, type ShadeStep } from "./colours.ts";

export { CHART_SLOTS, type ChartSlot, MAX_SHADED_SEGMENTS, type ShadeStep } from "./colours.ts";

export const MAX_INDIVIDUAL_SEGMENTS = 7;
export const MIN_SEGMENT_SHARE = 0.02;
export const PICTURE_ANCHOR = "bild";

/** Sum a list of euro amounts, returning `null` (never `0`) when the list is empty. */
export function sumAmounts(values: readonly number[]): number | null {
	if (values.length === 0) return null;
	let total = 0;
	for (const value of values) {
		total += value;
	}
	return total;
}

/** Identifies one column inside a plan's figures or tables. */
export interface ColumnRef {
	fiscalYear: number;
	role: Role;
}

/** Resolved context for one fiscal year and view (`default` best or `plan`). */
export interface YearContext {
	fiscalYear: number;
	entry: FiscalYear;
	view: YearViewMode;
	/** Canonical view for subpage links (`"plan"` only when the year's `/plan/` subpages differ from default). */
	subpageView: YearViewMode;
	source: YearSource;
	column: ColumnRef;
	/** Whether the year's default view carries an actual result (either from annual accounts or a plan's actual column). */
	isActual: boolean;
	/** Whether the active view reads the whole budget's actual result from released annual accounts. */
	hasAccounts: boolean;
	/** Whether the active view's plan parts (`best` column) hold actual results rather than a plan. */
	isPartsActual: boolean;
	/** Whether this year has an actual result at the root from annual accounts while its parts below root come from a plan. */
	isAccountsOnlyActual: boolean;
	hasBothViews: boolean;
}

export interface LensIndex {
	lens: LensId;
	root: Node;
	byId: Map<string, Node>;
	childrenByParent: Map<string, Node[]>;
	unitNodeBySlug: Map<string, Node>;
}

/**
 * Return all fiscal years from `Budget.years` that have a page of their own
 * (`status` is `actual` or `plan`), ordered newest first. Planning-only years
 * are excluded; the selection rule lives in `Budget.years`, never recomputed here.
 */
export function getNavigableYears(budget: Budget): FiscalYear[] {
	if (!budget.years || budget.years.length === 0) {
		throw new Error(`Budget for ARS ${budget.area.ars} has no "years" entries.`);
	}
	return budget.years
		.filter((entry) => entry.status === "actual" || entry.status === "plan")
		.sort((a, b) => b.fiscal_year - a.fiscal_year);
}

/**
 * Return all planning-only fiscal years from `Budget.years` (`status === "planning"`),
 * ordered chronologically oldest first (the years ahead after the newest plan year).
 * Planning years have no page of their own; they appear in charts, tables and as
 * plain text under a separator in the year menu.
 */
export function getPlanningYears(budget: Budget): FiscalYear[] {
	if (!budget.years || budget.years.length === 0) return [];
	return budget.years.filter((entry) => entry.status === "planning").sort((a, b) => a.fiscal_year - b.fiscal_year);
}

/** Return the newest fiscal year whose status is `actual` or `plan` (the portal's `/` start year). */
export function selectStartYear(budget: Budget): FiscalYear {
	const navigable = getNavigableYears(budget);
	if (navigable.length === 0) {
		throw new Error(`No navigable fiscal years (status "actual" or "plan") found for ARS ${budget.area.ars}.`);
	}
	return navigable[0];
}

/** Whether a fiscal year has released annual accounts with a result statement. */
export function hasAccountsResult(entry: FiscalYear): boolean {
	const totals = entry.accounts?.totals;
	if (!totals) return false;
	return totals.income !== null || totals.expenses !== null || totals.result !== null;
}

/** Whether a fiscal year has a released plan printing an actual-result column for its parts. */
export function hasPlanActualColumn(entry: FiscalYear): boolean {
	return entry.best.role === "actual";
}

/** Whether a fiscal year's actual result comes solely from annual accounts (no plan actual column for parts). */
export function isAccountsOnlyActual(entry: FiscalYear): boolean {
	return hasAccountsResult(entry) && !hasPlanActualColumn(entry);
}

/** Return the whole budget's actual expenses for a fiscal year (annual accounts first, else plan actual column). */
export function getYearActualExpenses(entry: FiscalYear): number | null {
	if (hasAccountsResult(entry)) {
		return entry.accounts?.totals.expenses ?? null;
	}
	if (hasPlanActualColumn(entry)) {
		return entry.best.totals.expenses;
	}
	return null;
}

/** Whether a fiscal year has both an actual result and a planned source. */
export function hasBothYearViews(entry: FiscalYear): boolean {
	return entry.status === "actual" && entry.planned !== null;
}

/** Whether a fiscal year gets `/{year}/plan/…` routes (content or redirect; every year with non-null `planned`). */
export function hasPlanView(entry: FiscalYear): boolean {
	return entry.planned !== null;
}

/**
 * Whether a fiscal year's explicit `/plan/` root (`/{year}/plan/`) shows
 * different content from its default root (`/{year}/`). True when `planned`
 * exists and the default root reads either annual accounts or another plan/column.
 */
export function hasDistinctPlanRoot(entry: FiscalYear): boolean {
	if (entry.planned === null) return false;
	if (hasAccountsResult(entry)) return true;
	return entry.best.plan_year !== entry.planned.plan_year || entry.best.role !== entry.planned.role;
}

/**
 * Whether a fiscal year's explicit `/plan/` subpages (department root, non-root
 * lens nodes, and unit pages) show different content from their default addresses.
 */
export function hasDistinctPlanSubpages(entry: FiscalYear): boolean {
	if (entry.planned === null) return false;
	return entry.best.plan_year !== entry.planned.plan_year || entry.best.role !== entry.planned.role;
}

/** Canonical view (`"plan"` or `"default"`) for a fiscal year's task root or subpage so no link targets a redirect. */
export function canonicalYearView(
	entry: FiscalYear,
	wantedView: YearViewMode,
	targetKind: "root" | "subpage",
): YearViewMode {
	if (wantedView !== "plan") return "default";
	const distinct = targetKind === "root" ? hasDistinctPlanRoot(entry) : hasDistinctPlanSubpages(entry);
	return distinct ? "plan" : "default";
}

/**
 * Canonical view (`"plan"` or `"default"`) for an income-kind account drill-down
 * page (`/{year}/[plan/]einnahmen/{kind}/`). On accounts-only actual years the
 * default view omits kind drill-downs (never passing off planned accounts as
 * actual), so `/plan/einnahmen/{kind}/` is distinct content.
 */
export function canonicalIncomeKindView(entry: FiscalYear, wantedView: YearViewMode): YearViewMode {
	if (wantedView !== "plan") return "default";
	return isAccountsOnlyActual(entry) || hasDistinctPlanSubpages(entry) ? "plan" : "default";
}

/** Whether an API `FigureKind` represents a preliminary result from a budget plan (not annual accounts). */
export function isPreliminaryFigureKind(figureKind: string | null | undefined): boolean {
	return figureKind === "preliminary_result";
}

/** Exact display basis for a fiscal-year page and its year-menu entry. */
export type PageBasis = "plan" | "actual" | "actual-provisional" | "actual-plan-split";

/** Resolve the exact display basis of a page for `entry` in `view` at root or below. */
export function resolvePageBasis(entry: FiscalYear, view: YearViewMode, isRoot: boolean, isTaskLens = true): PageBasis {
	if (view === "plan" || entry.status !== "actual") return "plan";
	if (isRoot) {
		if (hasAccountsResult(entry)) {
			if (hasPlanActualColumn(entry)) return "actual";
			return isTaskLens ? "actual-plan-split" : "plan";
		}
		return "actual-provisional";
	}
	return hasPlanActualColumn(entry) ? "actual-provisional" : "plan";
}

/** Resolve the exact display basis of an income page (income root vs kind account drill-down). */
export function resolveIncomePageBasis(
	entry: FiscalYear,
	view: YearViewMode,
	isIncomeRoot: boolean,
	fromAccounts = false,
): PageBasis {
	if (view === "plan" || entry.status !== "actual") return "plan";
	if (isIncomeRoot || fromAccounts) {
		if (hasAccountsResult(entry)) return "actual";
		return "actual-provisional";
	}
	return hasPlanActualColumn(entry) ? "actual-provisional" : "plan";
}

/**
 * Whether a fiscal year's explicit `/plan/investitionen/` page shows different
 * content from its default `/{year}/investitionen/` page. True whenever `planned`
 * exists and the default view either reads annual accounts or another plan/column.
 */
export function hasDistinctInvestmentsPlan(entry: FiscalYear): boolean {
	if (entry.planned === null) return false;
	if (hasAccountsResult(entry) || entry.accounts?.financial != null) return true;
	return entry.best.plan_year !== entry.planned.plan_year || entry.best.role !== entry.planned.role;
}

/** Canonical view (`"plan"` or `"default"`) for a fiscal year's investments page so no link targets a redirect. */
export function canonicalInvestmentsView(entry: FiscalYear, wantedView: YearViewMode): YearViewMode {
	if (wantedView !== "plan") return "default";
	return hasDistinctInvestmentsPlan(entry) ? "plan" : "default";
}

/** Resolve the exact display basis of a fiscal year's investments and loans page. */
export function resolveInvestmentsPageBasis(entry: FiscalYear, view: YearViewMode): PageBasis {
	if (view === "plan" || entry.status !== "actual") return "plan";
	if (entry.accounts?.financial != null) return "actual";
	if (hasPlanActualColumn(entry)) return "actual-provisional";
	// Accounts-only actual year where the financial statement of annual accounts is absent:
	// the default page stays on actual basis and marks figures "not reported" rather than passing off a plan as actual.
	if (hasAccountsResult(entry)) return "actual";
	return "plan";
}

/** Resolve the exact display basis of a linked internal `href` for `entry`. */
export function resolvePageBasisForHref(
	entry: FiscalYear,
	href: string,
	locale: Locale,
	accountsKindFromAccounts = false,
): PageBasis {
	const cleanHref = href.split("#")[0];
	const defaultRoot = yearRoute(locale, entry.fiscal_year, "default");
	const planRoot = yearRoute(locale, entry.fiscal_year, "plan");
	const defaultDeptRoot = lensRoute(locale, entry.fiscal_year, "department", undefined, "default");
	const planDeptRoot = lensRoute(locale, entry.fiscal_year, "department", undefined, "plan");
	const defaultIncomeRoot = incomeRoute(locale, entry.fiscal_year, "default");
	const planIncomeRoot = incomeRoute(locale, entry.fiscal_year, "plan");
	const defaultExpensesPrefix = `${defaultRoot}${expensesPathSegment[locale]}/`;
	const defaultInvestments = investmentsRoute(locale, entry.fiscal_year, "default");
	const planInvestments = investmentsRoute(locale, entry.fiscal_year, "plan");
	const defaultDirectory = directoryRoute(locale, entry.fiscal_year);
	const defaultSupplement = supplementRoute(locale, entry.fiscal_year);
	const defaultTopicsPrefix = `${defaultRoot}${topicPathSegment[locale]}/`;
	const isPlan = cleanHref === planRoot || cleanHref.startsWith(planRoot);
	const viewMode: YearViewMode = isPlan ? "plan" : "default";
	if (cleanHref === defaultSupplement) {
		return "plan";
	}
	if (cleanHref.startsWith(defaultExpensesPrefix)) {
		return "actual";
	}
	if (cleanHref === defaultDirectory || cleanHref.startsWith(defaultTopicsPrefix)) {
		return resolvePageBasis(entry, "default", false, true);
	}
	if (cleanHref === defaultInvestments || cleanHref === planInvestments) {
		return resolveInvestmentsPageBasis(entry, viewMode);
	}
	if (cleanHref === defaultIncomeRoot || cleanHref === planIncomeRoot) {
		return resolveIncomePageBasis(entry, viewMode, true);
	}
	if (cleanHref.startsWith(defaultIncomeRoot) || cleanHref.startsWith(planIncomeRoot)) {
		return resolveIncomePageBasis(entry, viewMode, false, !isPlan && accountsKindFromAccounts);
	}
	const isTaskRoot = cleanHref === defaultRoot || cleanHref === planRoot;
	const isDeptRoot = cleanHref === defaultDeptRoot || cleanHref === planDeptRoot;
	return resolvePageBasis(entry, viewMode, isTaskRoot || isDeptRoot, !isDeptRoot);
}

/** Whether a linked page for `entry` in `view` displays actual figures (`true`) or planned figures (`false`). */
export function targetPageIsActual(entry: FiscalYear, view: YearViewMode, targetKind: "root" | "subpage"): boolean {
	return resolvePageBasis(entry, view, targetKind === "root", true) !== "plan";
}

/** Whether a resolved internal `href` for `entry` displays actual figures (`true`) or planned figures (`false`). */
export function targetPageIsActualForHref(entry: FiscalYear, href: string, locale: Locale): boolean {
	return resolvePageBasisForHref(entry, href, locale) !== "plan";
}

export interface OverviewHighlights {
	/** All navigable fiscal years (`actual` or `plan`), newest first. */
	navigable: FiscalYear[];
	/** Newest fiscal year of status `plan`, or null when none exists. */
	newestPlan: FiscalYear | null;
	/** Newest fiscal year of status `actual`, or null when none exists. */
	newestActual: FiscalYear | null;
	/** Year whose first level under the task lens stands on `/` (newest plan year, else newest actual). */
	featuredYear: FiscalYear;
}

/** Select the years highlighted on the `/` overview page solely from `Budget.years`. */
export function selectOverviewHighlights(budget: Budget): OverviewHighlights {
	const navigable = getNavigableYears(budget);
	if (navigable.length === 0) {
		throw new Error(`No navigable fiscal years (status "actual" or "plan") found for ARS ${budget.area.ars}.`);
	}
	const newestPlan = navigable.find((entry) => entry.status === "plan") ?? null;
	const newestActual = navigable.find((entry) => entry.status === "actual") ?? null;
	const featuredYear = newestPlan ?? newestActual ?? navigable[0];
	return { navigable, newestPlan, newestActual, featuredYear };
}

/** Resolve the source plan, column, and actual/planned mode for a fiscal year and view. */
export function resolveYearContext(budget: Budget, fiscalYear?: number, view: YearViewMode = "default"): YearContext {
	const navigable = getNavigableYears(budget);
	const entry =
		fiscalYear === undefined ? selectStartYear(budget) : navigable.find((item) => item.fiscal_year === fiscalYear);
	if (!entry) {
		throw new Error(`Fiscal year ${String(fiscalYear)} is not navigable for ARS ${budget.area.ars}.`);
	}
	const hasBoth = hasBothYearViews(entry);
	if (view === "plan") {
		if (!entry.planned) {
			throw new Error(`Fiscal year ${entry.fiscal_year} has no planned view for ARS ${budget.area.ars}.`);
		}
		return {
			fiscalYear: entry.fiscal_year,
			entry,
			view: "plan",
			subpageView: canonicalYearView(entry, "plan", "subpage"),
			source: entry.planned,
			column: { fiscalYear: entry.fiscal_year, role: entry.planned.role },
			isActual: false,
			hasAccounts: false,
			isPartsActual: false,
			isAccountsOnlyActual: false,
			hasBothViews: hasBoth,
		};
	}
	const accountsActual = hasAccountsResult(entry);
	const partsActual = hasPlanActualColumn(entry);
	return {
		fiscalYear: entry.fiscal_year,
		entry,
		view: "default",
		subpageView: "default",
		source: entry.best,
		column: { fiscalYear: entry.fiscal_year, role: entry.best.role },
		isActual: entry.status === "actual",
		hasAccounts: accountsActual,
		isPartsActual: partsActual,
		isAccountsOnlyActual: accountsActual && !partsActual,
		hasBothViews: hasBoth,
	};
}

/** Index a flat LensTree for O(1) lookups by node id, parent id, and unit slug. */
export function indexLensTree(tree: LensTree): LensIndex {
	const byId = new Map<string, Node>();
	const childrenByParent = new Map<string, Node[]>();
	const unitNodeBySlug = new Map<string, Node>();
	let root: Node | undefined;

	for (const node of tree.nodes) {
		byId.set(node.id, node);
		if (node.kind === "root" && node.parent === null) {
			root = node;
		}
		if (node.parent !== null) {
			const list = childrenByParent.get(node.parent) ?? [];
			list.push(node);
			childrenByParent.set(node.parent, list);
		}
		if (node.kind === "unit" && node.unit) {
			unitNodeBySlug.set(node.unit.slug, node);
		}
	}

	if (!root) {
		throw new Error(`Lens "${tree.lens}" for ${tree.area.ars}/${tree.plan_year} has no root node.`);
	}

	return {
		lens: tree.lens,
		root,
		byId,
		childrenByParent,
		unitNodeBySlug,
	};
}

/** Return the result figures entry matching a specific `(fiscalYear, role)` column. */
export function getColumnFigure(figures: readonly ResultFigures[], col: ColumnRef): ResultFigures | undefined {
	return figures.find((entry) => entry.fiscal_year === col.fiscalYear && entry.role === col.role);
}

/** Return the index of the result figures entry matching a specific `(fiscalYear, role)` column (-1 if absent). */
export function getColumnFigureIndex(figures: readonly ResultFigures[], col: ColumnRef): number {
	return figures.findIndex((entry) => entry.fiscal_year === col.fiscalYear && entry.role === col.role);
}

/** Return a node's expenses in whole euros for a specific column, or null if absent/unreported. */
export function getColumnExpensesOrNull(node: Node, col: ColumnRef): number | null {
	return getColumnFigure(node.figures, col)?.expenses ?? null;
}

/** Return a node's expenses in whole euros for a specific column (0 if absent). */
export function getColumnExpenses(node: Node, col: ColumnRef): number {
	return getColumnExpensesOrNull(node, col) ?? 0;
}

/** Sort sibling nodes by the given column's expenses descending (unreported last), then German label order. */
export function sortChildrenByExpenses(children: readonly Node[], col: ColumnRef): Node[] {
	return [...children].sort((a, b) => {
		const expA = getColumnExpensesOrNull(a, col);
		const expB = getColumnExpensesOrNull(b, col);
		if (expA === null && expB !== null) return 1;
		if (expA !== null && expB === null) return -1;
		if (expA !== null && expB !== null && expB !== expA) return expB - expA;
		return a.label.localeCompare(b.label, "de-DE");
	});
}

/** Whether a node has at least one child in the given lens tree. */
export function hasChildren(index: LensIndex, nodeId: string): boolean {
	return (index.childrenByParent.get(nodeId)?.length ?? 0) > 0;
}

/** All nodes in the lens tree that have children (root first). */
export function getBranchNodes(index: LensIndex): Node[] {
	const result: Node[] = [];
	for (const node of index.byId.values()) {
		if (hasChildren(index, node.id)) {
			result.push(node);
		}
	}
	return result;
}

/** Ancestor chain from root down to nodeId inclusive. */
export function getTrail(index: LensIndex, nodeId: string): Node[] {
	const chain: Node[] = [];
	let current = index.byId.get(nodeId);
	while (current) {
		chain.unshift(current);
		current = current.parent !== null ? index.byId.get(current.parent) : undefined;
	}
	return chain;
}

/**
 * When an `unassigned` bucket holds strictly one child node, return that sole
 * child so ring, list, direct links, and the bucket's H1 show the child's name
 * with "(im Plan ohne Zuordnung)" and link straight to the unit.
 */
export function getSingleUnassignedChild(index: LensIndex, node: Pick<Node, "id" | "kind">): Node | null {
	if (node.kind !== "unassigned") return null;
	const children = index.childrenByParent.get(node.id) ?? [];
	return children.length === 1 ? children[0] : null;
}

/** Optional context for deciding whether a department branch node redirects to its unit page. */
export interface DeptRedirectContext {
	taskIndex?: LensIndex | null;
	col?: ColumnRef | null;
}

/**
 * Whether a non-root branch node under the `department` lens represents a unit
 * that also has a `/{year}/[plan/]einheit/{slug}/` page showing the exact same
 * main amounts (`income`, `expenses`, `result`) in `col`. Returns the target
 * unit slug when it should redirect, or `null` when it must stay as its own
 * department page (for example, non-unit nodes or differing main amounts).
 */
export function resolveDepartmentUnitRedirectSlug(
	node: Node,
	deptIndex: LensIndex,
	taskIndex?: LensIndex | null,
	col?: ColumnRef | null,
): string | null {
	if (node.kind !== "unit" || !node.unit) return null;
	const slug = node.unit.slug;
	const primaryIndex = taskIndex?.unitNodeBySlug.has(slug) ? taskIndex : deptIndex;
	const unitNode = primaryIndex.unitNodeBySlug.get(slug);
	if (!unitNode) return null;
	if (col) {
		const deptFig = getColumnFigure(node.figures, col);
		const unitFig = getColumnFigure(unitNode.figures, col);
		if (
			(deptFig?.income ?? null) !== (unitFig?.income ?? null) ||
			(deptFig?.expenses ?? null) !== (unitFig?.expenses ?? null) ||
			(deptFig?.result ?? null) !== (unitFig?.result ?? null)
		) {
			return null;
		}
	}
	return slug;
}

/** Target address for a child row in the current lens and view (branch -> lens page or canonical unit page when a department unit redirects, leaf unit -> unit page, single-child unassigned -> straight to unit), landing at `#bild`. */
export function getChildTargetHref(
	child: Node,
	index: LensIndex,
	locale: Locale,
	fiscalYear: number,
	lens: LensId,
	view: YearViewMode = "default",
	deptRedirect?: DeptRedirectContext,
): string | undefined {
	const soleUnassigned = getSingleUnassignedChild(index, child);
	if (soleUnassigned) {
		if (hasChildren(index, soleUnassigned.id)) {
			if (lens === "department") {
				const redirectSlug = resolveDepartmentUnitRedirectSlug(
					soleUnassigned,
					index,
					deptRedirect?.taskIndex,
					deptRedirect?.col,
				);
				if (redirectSlug) {
					return `${unitRoute(locale, fiscalYear, redirectSlug, view)}#${PICTURE_ANCHOR}`;
				}
			}
			return `${lensRoute(locale, fiscalYear, lens, soleUnassigned.id, view)}#${PICTURE_ANCHOR}`;
		}
		if (soleUnassigned.kind === "unit" && soleUnassigned.unit) {
			return `${unitRoute(locale, fiscalYear, soleUnassigned.unit.slug, view)}#${PICTURE_ANCHOR}`;
		}
	}
	if (hasChildren(index, child.id)) {
		if (lens === "department") {
			const redirectSlug = resolveDepartmentUnitRedirectSlug(child, index, deptRedirect?.taskIndex, deptRedirect?.col);
			if (redirectSlug) {
				return `${unitRoute(locale, fiscalYear, redirectSlug, view)}#${PICTURE_ANCHOR}`;
			}
		}
		return `${lensRoute(locale, fiscalYear, lens, child.id, view)}#${PICTURE_ANCHOR}`;
	}
	if (child.kind === "unit" && child.unit) {
		return `${unitRoute(locale, fiscalYear, child.unit.slug, view)}#${PICTURE_ANCHOR}`;
	}
	return undefined;
}

/**
 * Target address when switching from `currentNode` to `targetLens`:
 * if `currentNode` is a unit, keep the reader on that same unit (its branch page
 * in `targetLens` when it has children there and does not redirect to its unit
 * page, otherwise its unit detail page); otherwise go to `targetLens`'s root.
 */
export function resolveLensSwitchHref(
	currentNode: Node,
	targetLens: LensId,
	targetIndex: LensIndex,
	locale: Locale,
	fiscalYear: number,
	view: YearViewMode = "default",
	deptRedirect?: DeptRedirectContext,
): string {
	if (currentNode.kind === "unit" && currentNode.unit) {
		const match = targetIndex.unitNodeBySlug.get(currentNode.unit.slug);
		if (match) {
			if (hasChildren(targetIndex, match.id)) {
				if (targetLens === "department") {
					const redirectSlug = resolveDepartmentUnitRedirectSlug(
						match,
						targetIndex,
						deptRedirect?.taskIndex,
						deptRedirect?.col,
					);
					if (redirectSlug) {
						return unitRoute(locale, fiscalYear, redirectSlug, view);
					}
				}
				return lensRoute(locale, fiscalYear, targetLens, match.id, view);
			}
			return unitRoute(locale, fiscalYear, currentNode.unit.slug, view);
		}
	}
	return lensRoute(locale, fiscalYear, targetLens, undefined, view);
}

/** Result of resolving a place (lens node or unit) in another year or basis by rule 3. */
export interface ResolvedPlaceTarget {
	href: string;
	isFallback: boolean;
	/** Printed label of the resolved ancestor node when falling back, or null when falling back to the year's root. */
	fallbackTargetLabel: string | null;
}

/**
 * Choose the target view (`default` or `plan`) and its source for a target fiscal
 * year: always link to the target year's best view (`target.best`), keeping `/plan/`
 * only when the current page is an explicit `/plan/` page of a year that has both
 * views (`stayInPlanView === true`) and the target year also has both views.
 */
export function selectTargetYearView(
	stayInPlanView: boolean,
	target: FiscalYear,
): { view: YearViewMode; source: YearSource } {
	if (stayInPlanView && hasBothYearViews(target) && target.planned) {
		return { view: "plan", source: target.planned };
	}
	return { view: "default", source: target.best };
}

/**
 * Walk a task-lens ancestor chain (nearest ancestor first, excluding the page's
 * own node and root) to find the nearest level held by `targetTaskIndex`,
 * falling back to the year's root when none matches.
 */
function resolveTaskAncestorFallback(
	taskAncestorsNearestFirst: readonly Pick<NodeRef, "id" | "label">[],
	targetTaskIndex: LensIndex | null,
	locale: Locale,
	targetYear: number,
	targetView: YearViewMode,
	targetSubpageView: YearViewMode = targetView,
): ResolvedPlaceTarget {
	if (targetTaskIndex) {
		for (const ancestor of taskAncestorsNearestFirst) {
			if (ancestor.id === "root") continue;
			const match = targetTaskIndex.byId.get(ancestor.id);
			if (!match || match.kind === "root") continue;
			if (hasChildren(targetTaskIndex, match.id)) {
				return {
					href: lensRoute(locale, targetYear, "task", match.id, targetSubpageView),
					isFallback: true,
					fallbackTargetLabel: match.label,
				};
			}
			if (match.kind === "unit" && match.unit) {
				return {
					href: unitRoute(locale, targetYear, match.unit.slug, targetSubpageView),
					isFallback: true,
					fallbackTargetLabel: match.label,
				};
			}
		}
	}
	return {
		href: yearRoute(locale, targetYear, targetView),
		isFallback: true,
		fallbackTargetLabel: null,
	};
}

/**
 * Resolve a lens page (`/{year}/{lens}/[{node}/]`) in a target year and view:
 * keep the same node id under the same lens if the target view holds a branch
 * page for it; or, for a unit node held as a leaf in the target view, keep the
 * same unit slug at its unit page without fallback; otherwise walk the node's
 * trail by task to the nearest ancestor held by the target view; otherwise fall
 * back to the year's root.
 */
export function resolveLensTarget(
	currentNode: Node,
	lens: LensId,
	currentTaskTrail: readonly Pick<NodeRef, "id" | "label">[],
	targetLensIndex: LensIndex | null,
	targetTaskIndex: LensIndex | null,
	locale: Locale,
	targetYear: number,
	targetView: YearViewMode = "default",
	targetUnitSlugs?: ReadonlySet<string>,
	targetSubpageView: YearViewMode = targetView,
	targetCol?: ColumnRef | null,
): ResolvedPlaceTarget {
	if (currentNode.kind === "root") {
		if (targetLensIndex) {
			const rootOrDeptView = lens === "task" ? targetView : targetSubpageView;
			return {
				href: lensRoute(locale, targetYear, lens, undefined, rootOrDeptView),
				isFallback: false,
				fallbackTargetLabel: null,
			};
		}
		return {
			href: yearRoute(locale, targetYear, targetView),
			isFallback: true,
			fallbackTargetLabel: null,
		};
	}
	if (targetLensIndex?.byId.has(currentNode.id) && hasChildren(targetLensIndex, currentNode.id)) {
		const matched = targetLensIndex.byId.get(currentNode.id);
		if (lens === "department" && matched) {
			const redirectSlug = resolveDepartmentUnitRedirectSlug(matched, targetLensIndex, targetTaskIndex, targetCol);
			if (redirectSlug) {
				return {
					href: unitRoute(locale, targetYear, redirectSlug, targetSubpageView),
					isFallback: false,
					fallbackTargetLabel: null,
				};
			}
		}
		return {
			href: lensRoute(locale, targetYear, lens, currentNode.id, targetSubpageView),
			isFallback: false,
			fallbackTargetLabel: null,
		};
	}
	if (currentNode.kind === "unit" && currentNode.unit) {
		const slug = currentNode.unit.slug;
		const targetHoldsUnit =
			targetUnitSlugs !== undefined
				? targetUnitSlugs.has(slug)
				: Boolean(targetLensIndex?.unitNodeBySlug.has(slug) || targetTaskIndex?.unitNodeBySlug.has(slug));
		if (targetHoldsUnit) {
			return {
				href: unitRoute(locale, targetYear, slug, targetSubpageView),
				isFallback: false,
				fallbackTargetLabel: null,
			};
		}
	}
	const ancestorsNearestFirst = currentTaskTrail
		.filter((step) => step.id !== currentNode.id && step.id !== "root")
		.reverse();
	return resolveTaskAncestorFallback(
		ancestorsNearestFirst,
		targetTaskIndex,
		locale,
		targetYear,
		targetView,
		targetSubpageView,
	);
}

/**
 * Resolve a unit detail page (`/{year}/einheit/{slug}/`) in a target year and
 * view: keep the same unit slug if the target view holds it; otherwise walk
 * `unitTaskTrail` (root first, unit last) to the nearest ancestor held by the
 * target view; otherwise fall back to the year's root.
 */
export function resolveUnitTarget(
	slug: string,
	unitTaskTrail: readonly Pick<NodeRef, "id" | "label">[],
	targetHasUnit: boolean,
	targetTaskIndex: LensIndex | null,
	locale: Locale,
	targetYear: number,
	targetView: YearViewMode = "default",
	targetSubpageView: YearViewMode = targetView,
): ResolvedPlaceTarget {
	if (targetHasUnit) {
		return {
			href: unitRoute(locale, targetYear, slug, targetSubpageView),
			isFallback: false,
			fallbackTargetLabel: null,
		};
	}
	const ancestorsNearestFirst = unitTaskTrail.slice(0, -1).reverse();
	return resolveTaskAncestorFallback(
		ancestorsNearestFirst,
		targetTaskIndex,
		locale,
		targetYear,
		targetView,
		targetSubpageView,
	);
}

export interface RankedChildItem {
	node: Node;
	reported: boolean;
	expenses: number;
	share: number;
	colorSlot: ChartSlot | undefined;
	colorShade: ShadeStep | undefined;
	segmentKey: string;
	href: string | undefined;
}

export interface ChartSegmentData {
	key: string;
	label: string;
	isOther: boolean;
	expenses: number;
	share: number;
	colorSlot: ChartSlot;
	colorShade: ShadeStep | undefined;
	href: string | undefined;
	figures: ResultFigures[];
}

export interface GroupedLevel {
	rows: RankedChildItem[];
	segments: ChartSegmentData[];
	totalExpenses: number;
	otherCount: number;
}

function sumNodeFigures(nodes: readonly Node[]): ResultFigures[] {
	const template = nodes.find((n) => n.figures.length > 0)?.figures;
	if (!template) return [];
	return template.map((col) => {
		const ref: ColumnRef = { fiscalYear: col.fiscal_year, role: col.role };
		let income = 0;
		let expenses = 0;
		let result = 0;
		let allIncome = true;
		let allExpenses = true;
		let allResult = true;
		for (const node of nodes) {
			const fig = getColumnFigure(node.figures, ref);
			if (!fig || fig.income === null) {
				allIncome = false;
			} else {
				income += fig.income;
			}
			if (!fig || fig.expenses === null) {
				allExpenses = false;
			} else {
				expenses += fig.expenses;
			}
			if (!fig || fig.result === null) {
				allResult = false;
			} else {
				result += fig.result;
			}
		}
		return {
			fiscal_year: col.fiscal_year,
			role: col.role,
			income: allIncome ? income : null,
			expenses: allExpenses ? expenses : null,
			result: allResult ? result : null,
		};
	});
}

/**
 * Determine how many leading non-negative amounts receive their own ring segment:
 * an entry qualifies if it is among the first `maxIndividual` (7 for top-level
 * task areas with distinct hues, 5 for shaded rings so no two named segments
 * share a shade) AND at least 2 % of `totalExpenses`; the remaining entries
 * form "Übrige (n)" with n >= 2 (never a rest of one).
 */
export function countIndividualByAmounts(
	amounts: readonly number[],
	totalExpenses: number,
	maxIndividual = MAX_INDIVIDUAL_SEGMENTS,
): number {
	const n = amounts.length;
	if (n <= 1) return n;

	const cap = Math.min(n, maxIndividual);
	let qualifying = 0;
	if (totalExpenses > 0) {
		for (let i = 0; i < cap; i++) {
			const share = Math.max(0, amounts[i]) / totalExpenses;
			if (share >= MIN_SEGMENT_SHARE) {
				qualifying += 1;
			} else {
				break;
			}
		}
	} else {
		qualifying = cap;
	}

	const restCount = n - qualifying;
	if (restCount === 0) return n;
	if (restCount === 1) {
		return n <= maxIndividual ? n : maxIndividual - 1;
	}
	return qualifying;
}

/**
 * Determine how many leading reported entries receive their own ring segment:
 * an entry qualifies if it is among the first `maxIndividual` AND at least 2 %
 * of the level; the remaining entries form "Übrige (n)" with n >= 2 (never a
 * rest of one).
 */
export function countIndividualSegments(
	reportedNodes: readonly Node[],
	col: ColumnRef,
	totalExpenses: number,
	maxIndividual = MAX_INDIVIDUAL_SEGMENTS,
): number {
	return countIndividualByAmounts(
		reportedNodes.map((node) => Math.max(0, getColumnExpenses(node, col))),
		totalExpenses,
		maxIndividual,
	);
}

/**
 * Rank children by the view column's expenses descending, resolve each entry's
 * colour slot and shade step through `nodeColour`, and combine entries outside
 * the leading individual segments into a single "other" segment (always >= 2
 * entries) while keeping every row. Children without reported expenses stay in
 * `rows` without a ring segment or colour slot.
 */
export function groupLevelChildren(
	children: readonly Node[],
	index: LensIndex,
	locale: Locale,
	fiscalYear: number,
	lens: LensId,
	otherLabel: string,
	col: ColumnRef,
	view: YearViewMode = "default",
	levelTotalExpenses?: number,
	taskIndex?: LensIndex | null,
): GroupedLevel {
	const sorted = sortChildrenByExpenses(children, col);
	const reportedNodes = sorted.filter((node) => getColumnExpensesOrNull(node, col) !== null);
	const childrenSum = reportedNodes.reduce((sum, node) => sum + Math.max(0, getColumnExpenses(node, col)), 0);
	const totalExpenses = levelTotalExpenses ?? childrenSum;
	// Top-level task areas each carry a distinct hue slot (up to 7); every shaded level
	// (departments, task descendants) caps at 5 so no two named segments share a shade.
	const isTopLevelTaskLevel = index.lens === "task" && reportedNodes.every((node) => node.parent === index.root.id);
	const maxIndividual = isTopLevelTaskLevel ? MAX_INDIVIDUAL_SEGMENTS : MAX_SHADED_SEGMENTS;
	const headCount = countIndividualSegments(reportedNodes, col, totalExpenses, maxIndividual);
	const otherCount = reportedNodes.length - headCount;
	const overflow = otherCount > 0;
	const deptRedirect: DeptRedirectContext | undefined = lens === "department" ? { taskIndex, col } : undefined;

	let reportedIndex = 0;
	const rows: RankedChildItem[] = sorted.map((node) => {
		const rawExpenses = getColumnExpensesOrNull(node, col);
		const reported = rawExpenses !== null;
		const expenses = rawExpenses ?? 0;
		const share = reported && totalExpenses > 0 ? Math.max(0, expenses) / totalExpenses : 0;
		if (!reported) {
			return {
				node,
				reported: false,
				expenses: 0,
				share: 0,
				colorSlot: undefined,
				colorShade: undefined,
				segmentKey: "unreported",
				href: getChildTargetHref(node, index, locale, fiscalYear, lens, view, deptRedirect),
			};
		}
		const idx = reportedIndex;
		reportedIndex += 1;
		const inOther = overflow && idx >= headCount;
		// Top-level task areas keep their fixed framework-code slot on their own list
		// swatch and bar even when folded into the combined "Übrige" ring segment,
		// so an area never changes colour across years or diverges from its flow band.
		const isTopLevelTask = index.lens === "task" && node.parent === index.root.id;
		const colour =
			inOther && !isTopLevelTask ? { slot: "other" as ChartSlot, shade: undefined } : nodeColour(index, node.id, idx);
		const segmentKey = inOther ? "other" : String(idx);
		return {
			node,
			reported: true,
			expenses,
			share,
			colorSlot: colour.slot,
			colorShade: colour.shade,
			segmentKey,
			href: getChildTargetHref(node, index, locale, fiscalYear, lens, view, deptRedirect),
		};
	});

	const reportedRows = rows.filter((r) => r.reported);
	const segments: ChartSegmentData[] = [];
	for (let i = 0; i < headCount; i++) {
		const row = reportedRows[i];
		segments.push({
			key: String(i),
			label: row.node.label,
			isOther: false,
			expenses: row.expenses,
			share: row.share,
			colorSlot: row.colorSlot ?? "other",
			colorShade: row.colorShade,
			href: row.href,
			figures: row.node.figures,
		});
	}

	if (overflow) {
		const tailNodes = reportedNodes.slice(headCount);
		const tailExpenses = tailNodes.reduce((sum, node) => sum + Math.max(0, getColumnExpenses(node, col)), 0);
		segments.push({
			key: "other",
			label: otherLabel,
			isOther: true,
			expenses: tailExpenses,
			share: totalExpenses > 0 ? tailExpenses / totalExpenses : 0,
			colorSlot: "other",
			colorShade: undefined,
			href: "#rest",
			figures: sumNodeFigures(tailNodes),
		});
	}

	return { rows, segments, totalExpenses, otherCount };
}

export interface OuterRingArc {
	startAngle: number;
	endAngle: number;
	node?: Node;
	isOther?: boolean;
	otherCount?: number;
	expenses: number;
	share: number;
}

export interface OuterRingContext {
	/** Top-level slices of the whole budget (muted outer ring). */
	slices: OuterRingArc[];
	/** Highlighted arc representing the current node's share inside the whole budget. */
	highlight: OuterRingArc;
	/** Colour slot inherited from the node's top-level ancestor (or "other"). */
	colorSlot: ChartSlot;
	/** Share of the whole budget in [0, 1]. */
	shareOfWhole: number;
}

const TAU = Math.PI * 2;

/**
 * Compute the outer context ring for a non-root node in the given column: the
 * muted ring shows the whole budget's top-level slices, and the highlighted arc
 * marks where this node sits within its ancestor chain. Returns null for the
 * root node or when the root has zero expenses in that column.
 */
export function computeOuterRingContext(index: LensIndex, nodeId: string, col: ColumnRef): OuterRingContext | null {
	if (nodeId === index.root.id) return null;
	const rootExpenses = getColumnExpenses(index.root, col);
	if (rootExpenses <= 0) return null;

	const trail = getTrail(index, nodeId);
	if (trail.length < 2) return null;

	const topChildren = sortChildrenByExpenses(index.childrenByParent.get(index.root.id) ?? [], col);
	const topMaxIndividual = index.lens === "task" ? MAX_INDIVIDUAL_SEGMENTS : MAX_SHADED_SEGMENTS;
	const headCount = countIndividualSegments(topChildren, col, rootExpenses, topMaxIndividual);
	const overflow = topChildren.length > headCount;

	const slices: OuterRingArc[] = [];
	const sliceBounds = new Map<string, { start: number; end: number }>();
	let cursor = 0;

	for (let i = 0; i < headCount; i++) {
		const child = topChildren[i];
		const exp = Math.max(0, getColumnExpenses(child, col));
		const share = exp / rootExpenses;
		const span = share * TAU;
		const start = cursor;
		const end = cursor + span;
		slices.push({ startAngle: start, endAngle: end, node: child, expenses: exp, share });
		sliceBounds.set(child.id, { start, end });
		cursor = end;
	}

	if (overflow) {
		const tailStart = cursor;
		let tailCursor = tailStart;
		let tailExpenses = 0;
		for (let i = headCount; i < topChildren.length; i++) {
			const child = topChildren[i];
			const exp = Math.max(0, getColumnExpenses(child, col));
			tailExpenses += exp;
			const span = (exp / rootExpenses) * TAU;
			sliceBounds.set(child.id, { start: tailCursor, end: tailCursor + span });
			tailCursor += span;
		}
		slices.push({
			startAngle: tailStart,
			endAngle: Math.min(TAU, tailCursor),
			isOther: true,
			otherCount: topChildren.length - headCount,
			expenses: tailExpenses,
			share: tailExpenses / rootExpenses,
		});
	}

	const topAncestor = trail[1];
	const topInfo = sliceBounds.get(topAncestor.id);
	if (!topInfo) return null;

	// Narrow the angular interval step-by-step down the trail so deeper nodes sit inside their parent's slice.
	let hlStart = topInfo.start;
	let hlEnd = topInfo.end;

	for (let depth = 2; depth < trail.length; depth++) {
		const parent = trail[depth - 1];
		const target = trail[depth];
		const parentExp = Math.max(0, getColumnExpenses(parent, col));
		if (parentExp <= 0) break;
		const siblings = sortChildrenByExpenses(index.childrenByParent.get(parent.id) ?? [], col);
		const parentSpan = hlEnd - hlStart;
		let subCursor = hlStart;
		for (const sib of siblings) {
			const sibSpan = (Math.max(0, getColumnExpenses(sib, col)) / parentExp) * parentSpan;
			if (sib.id === target.id) {
				hlStart = subCursor;
				hlEnd = subCursor + sibSpan;
				break;
			}
			subCursor += sibSpan;
		}
	}

	const current = trail[trail.length - 1];
	const currentExpenses = getColumnExpensesOrNull(current, col);
	if (currentExpenses === null) return null;
	const shareOfWhole = Math.max(0, currentExpenses) / rootExpenses;

	return {
		slices,
		highlight: {
			startAngle: hlStart,
			endAngle: hlEnd,
			node: current,
			expenses: Math.max(0, currentExpenses),
			share: shareOfWhole,
		},
		colorSlot: nodeColour(index, nodeId).slot,
		shareOfWhole,
	};
}

export interface CsvHeaders {
	row: string;
	item: string;
	groups: string;
	label: string;
	page: string;
	columns: readonly string[];
}

export function escapeCsvCell(value: string): string {
	if (/[",\r\n]/.test(value)) {
		return `"${value.replaceAll('"', '""')}"`;
	}
	return value;
}

/**
 * Serialize one budget table to RFC 4180 UTF-8 CSV:
 * one header line plus one line per table line, exact integer amounts, blank for null.
 */
export function serializeTableCsv(table: Table, headers: CsvHeaders): string {
	const headerRow = [headers.row, headers.item, headers.groups, headers.label, headers.page, ...headers.columns]
		.map(escapeCsvCell)
		.join(",");

	const dataRows = table.lines.map((line) => {
		const cells = [
			String(line.row),
			line.item ?? "",
			line.groups.join(" "),
			line.label,
			line.page == null ? "" : String(line.page),
			...line.amounts.map((amount) => (amount === null ? "" : String(amount))),
		];
		return cells.map(escapeCsvCell).join(",");
	});

	return `\uFEFF${[headerRow, ...dataRows].join("\n")}\n`;
}

export interface OverviewYearsCsvHeaders {
	year: string;
	actual: string;
	planned: string;
	diffEur: string;
	diffPct: string;
	sources: string;
	extraColumns?: readonly string[];
}

export interface OverviewYearCsvRow {
	year: number;
	actual: number | null;
	planned: number | null;
	diffEur: number | null;
	diffPct: string | null;
	sources: string;
	extraValues?: readonly (string | number | null)[];
}

/**
 * Serialize the overview fiscal-years table to RFC 4180 UTF-8 CSV:
 * one header line plus one line per navigable fiscal year (exact integer euros,
 * blank where absent or withheld due to held-back tables).
 */
export function serializeOverviewYearsCsv(
	rows: readonly OverviewYearCsvRow[],
	headers: OverviewYearsCsvHeaders,
): string {
	const extraCols = headers.extraColumns ?? [];
	const headerRow = [
		headers.year,
		headers.actual,
		headers.planned,
		headers.diffEur,
		headers.diffPct,
		headers.sources,
		...extraCols,
	]
		.map(escapeCsvCell)
		.join(",");

	const dataRows = rows.map((row) => {
		const extraCells = extraCols.map((_, idx) => {
			const val = row.extraValues?.[idx];
			return val === null || val === undefined ? "" : String(val);
		});
		return [
			String(row.year),
			row.actual === null ? "" : String(row.actual),
			row.planned === null ? "" : String(row.planned),
			row.diffEur === null ? "" : String(row.diffEur),
			row.diffPct ?? "",
			row.sources,
			...extraCells,
		]
			.map(escapeCsvCell)
			.join(",");
	});

	return `\uFEFF${[headerRow, ...dataRows].join("\n")}\n`;
}

export const SPARK_W = 96;
export const SPARK_H = 28;
const SPARK_PAD_X = 8;
const SPARK_PAD_Y = 6;

export interface SparklinePointGeometry {
	fiscalYear: number;
	role: Role;
	isActual: boolean;
	x: number;
	y: number;
}

export interface SparklineGeometry {
	paths: string[];
	points: SparklinePointGeometry[];
}

/**
 * Compute build-time SVG path segments and point coordinates for a period sparkline.
 * Null values break the line and omit a point; actual results are marked filled (isActual: true).
 */
export function computeSparklineGeometry(
	values: readonly (number | null)[],
	columns: readonly { fiscalYear: number; role: Role }[],
): SparklineGeometry {
	const nonNull = values.filter((v): v is number => v !== null);
	if (nonNull.length === 0 || columns.length === 0) {
		return { paths: [], points: [] };
	}
	const min = Math.min(...nonNull);
	const max = Math.max(...nonNull);
	const count = columns.length;
	const round1 = (n: number) => Math.round(n * 10) / 10;

	const points: SparklinePointGeometry[] = [];
	const paths: string[] = [];
	let currentSeg: { x: number; y: number }[] = [];

	const flush = () => {
		if (currentSeg.length >= 2) {
			const cmds = currentSeg.map((pt, idx) => `${idx === 0 ? "M" : "L"}${pt.x} ${pt.y}`);
			paths.push(cmds.join(" "));
		}
		currentSeg = [];
	};

	for (let i = 0; i < count; i++) {
		const val = values[i] ?? null;
		const col = columns[i];
		if (val === null) {
			flush();
			continue;
		}
		const x = round1(count === 1 ? SPARK_W / 2 : SPARK_PAD_X + (i / (count - 1)) * (SPARK_W - 2 * SPARK_PAD_X));
		const y = round1(
			max === min ? SPARK_H / 2 : SPARK_PAD_Y + (1 - (val - min) / (max - min)) * (SPARK_H - 2 * SPARK_PAD_Y),
		);
		points.push({
			fiscalYear: col.fiscalYear,
			role: col.role,
			isActual: col.role === "actual",
			x,
			y,
		});
		currentSeg.push({ x, y });
	}
	flush();

	return { paths, points };
}
