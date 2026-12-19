// Pure domain matching and view-model preparation for:
// - same-plan and cross-plan node figure resolution (rules 1 & 2),
// - hero lead comparison entries on level and unit pages (rules 3, 5, 6),
// - parts comparison table on level pages (rules 4, 5, 6),
// - per-node multi-year trend pages at /verlauf/aufgabe/[{id}/] (rules 8 & 9).
// Reads frozen API answers solely through src/lib/api/ and Budget.years.

import type { CompareCell, CompareRow } from "../components/CompareTable.svelte";
import type { TrendPartItem } from "../components/TrendPartsList.svelte";
import type { OverviewChartSlotInput } from "../components/YearsOverviewChart.svelte";
import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import {
	comparePartsCsvFileName,
	dataDocumentRoute,
	lensRoute,
	routes,
	tableCsvDataHref,
	trendRoute,
	trendYearsCsvFileName,
	yearRoute,
} from "../i18n/routes.ts";
import {
	type Budget,
	type Column,
	type Document,
	type FiscalYear,
	getAccounts,
	getLens,
	getPlan,
	type LensId,
	type Node,
	type NodeKind,
	type Population,
	resolveApiDir,
} from "./api/index.ts";
import {
	canonicalYearView,
	computeSparklineGeometry,
	getChildTargetHref,
	getColumnExpenses,
	getColumnFigure,
	getNavigableYears,
	getPlanningYears,
	getTrail,
	hasAccountsResult,
	hasChildren,
	hasPlanActualColumn,
	indexLensTree,
	type LensIndex,
	type OverviewYearCsvRow,
	serializeOverviewYearsCsv,
	sortChildrenByExpenses,
	type YearContext,
} from "./budget.ts";
import { type ChartSlot, nodeColour } from "./colours.ts";
import {
	accountsResultCorrections,
	buildAncestorSummaryLinks,
	descendantCorrectedUnits,
	formatCorrectionDetail,
	getDocumentCorrections,
	nodeResultTotalCorrections,
	type SummaryUnitLink,
	type TrendCorrectionNoticeRow,
} from "./corrections.ts";
import {
	formatDate,
	formatEuroExact,
	formatEuroShort,
	formatInteger,
	formatSignedChange,
	formatSignedChangeExact,
	formatSignedShareRounded,
} from "./format.ts";
import { nodeResultHeldBackCount, wholeResultHeldBackCount } from "./held-back.ts";
import {
	buildPerCapitaMultiYearNote,
	computePerCapitaAmount,
	type PerCapitaNoteProps,
	type ResolvedDenominator,
	resolvePopulationDenominator,
} from "./population.ts";
import { fill } from "./text.ts";
import {
	displayNodeLabel,
	formatHeldBackDetail,
	OVERVIEW_CHART_MIN_YEARS,
	type OverviewSourceEntry,
	type TrailStep,
} from "./view-helpers.ts";

export type BasisKind = "actual" | "plan";

export type IncomparableReason =
	| "no_year_in_release"
	| "no_basis_in_release"
	| "not_linked"
	| "unassigned"
	| "missing_in_plan"
	| "not_reported";

export interface PlanSnapshot {
	planYear: number;
	columns: readonly Column[];
	heldBack: number;
	document?: Document;
	taskIndex: LensIndex | null;
}

function snapshotNodeHeldBack(
	plan: PlanSnapshot | undefined,
	nodeId: string,
	indexOverride?: LensIndex | null,
): number {
	if (!plan) return 0;
	if (plan.document) {
		return nodeResultHeldBackCount(plan.document, indexOverride ?? plan.taskIndex, nodeId);
	}
	return plan.heldBack;
}

export type FigureMatchResult =
	| {
			comparable: true;
			amount: number;
			sourcePlanYear: number;
			basis: BasisKind;
			fromOwnPlan: boolean;
			heldBackCount: number;
			correctedCount: number;
			correctedDoc?: Document;
			sourceKind?: "accounts" | "plan";
			sourceSha256?: string;
	  }
	| {
			comparable: false;
			reason: IncomparableReason;
	  };

export type YearBeforeResult = FigureMatchResult & {
	/** True when the matched figure uses the same basis as the page; false when the year before has only the other basis (rule 2). */
	sameBasis: boolean;
};

export interface LeadCompareEntry {
	kind: "other-basis" | "prev-year";
	term: string;
	amountShort: string;
	amountExact: string;
	amountHeldBack: boolean;
	amountHeldBackAlt: string;
	amountCorrected?: boolean;
	amountCorrectedAlt?: string;
	diffText: string | null;
	diffExact: string | null;
	diffPct: string | null;
	diffHeldBack: boolean;
	diffHeldBackAlt: string;
	diffCorrected?: boolean;
	noDiffNote: string | null;
	heldBackNote: string | null;
	correctedNote?: string | null;
	sourceLabel?: string | null;
	sourceHref?: string | null;
}

export interface PreparedPartsCompare {
	hasComparable: boolean;
	sectionId: string;
	heading: string;
	caption: string;
	regionLabel: string;
	colPart: string;
	colCurrent: string;
	colOtherBasis: string | null;
	colPrevYear: string;
	heldBackShortAlt: string;
	heldBackDiffAlt: string;
	heldBackNotes: string[];
	correctedAlt: string;
	correctedNotes: string[];
	rows: CompareRow[];
	unavailableSentence: string;
	csvHref: string;
	csvFileName: string;
	csvLabel: string;
	csvMeta: string;
}

export interface TrendNodeMeta {
	id: string;
	kind: "root" | "area" | "group";
	label: string;
	code: string | null;
	colorSlot: ChartSlot;
	/** Trail of root/area/group ancestors from root down to this node (inclusive) in the newest plan holding it. */
	trail: { id: string; kind: "root" | "area" | "group"; label: string }[];
}

export interface TrendYearRow {
	year: number;
	isPlanning: boolean;
	href?: string;
	planningTag: string | null;
	actualExpenses: number | null;
	actualShort: string | null;
	actualExact: string | null;
	actualHeldBack: boolean;
	actualCorrected: boolean;
	plannedExpenses: number | null;
	plannedShort: string | null;
	plannedExact: string | null;
	plannedHeldBack: boolean;
	plannedCorrected: boolean;
	planningExpenses: number | null;
	planningShort: string | null;
	planningExact: string | null;
	planningHeldBack: boolean;
	planningCorrected: boolean;
	diffShort: string | null;
	diffExact: string | null;
	diffPct: string | null;
	diffHeldBack: boolean;
	diffCorrected: boolean;
	hasHeldBack: boolean;
	perCapitaShort: string | null;
	perCapitaExact: string | null;
	perCapitaTitle: string | null;
	perCapitaIsPlanned: boolean;
	perCapitaIsPlanning: boolean;
	perCapitaPlanningAlt: string | null;
	perCapitaHeldBack: boolean;
	perCapitaFallbackDate: string | null;
	perCapitaAbsentLabel: string | null;
	hasCorrected: boolean;
	sources: OverviewSourceEntry[];
}

export interface TrendLeadFigure {
	year: number;
	amountShort: string;
	amountExact: string;
	heldBack: boolean;
	heldBackAlt: string;
	corrected?: boolean;
	correctedAlt?: string;
}

export interface TrendNewestYearNote {
	kind:
		| "zero-held-back"
		| "zero-refile"
		| "zero-printed"
		| "missing-held-back"
		| "missing-unreported"
		| "missing-from"
		| "missing-in-plan";
	text: string;
}

export interface PreparedTrendPage {
	meta: TrendNodeMeta;
	trailSteps: TrailStep[];
	newestActual: TrendLeadFigure | null;
	newestPlan: TrendLeadFigure | null;
	newestYearNote: TrendNewestYearNote | null;
	newestLevelYear: number;
	newestLevelHref: string;
	showChart: boolean;
	hasAnyPlanning: boolean;
	hasAnyHeldBack: boolean;
	hasPerCapita: boolean;
	perCapitaNote: PerCapitaNoteProps | null;
	planningPopLegend: string | null;
	hasAnyCorrected: boolean;
	correctionRows: TrendCorrectionNoticeRow[];
	slots: OverviewChartSlotInput[];
	chartAltSentence: string;
	rows: TrendYearRow[];
	parts: TrendPartItem[];
	partsAreUnits: boolean;
	sourcePlanNames: string[];
	csvHref: string;
	csvFileName: string;
}

/** Maximum number of recent fiscal years plotted in a part's sparkline on a trend page (rule 8). */
export const TREND_PART_SPARKLINE_MAX_YEARS = 10;

/** Whether a node kind participates in cross-plan matching by node id under the task lens (rules 1 & 8). */
export function isTaskTrackableKind(kind: NodeKind): kind is "root" | "area" | "group" {
	return kind === "root" || kind === "area" || kind === "group";
}

/** Find the column in a plan that prints `targetYear` of the wanted basis (`plan` and `previous_plan` both count for plan; `planning` never does). */
export function findPlanBasisColumn(columns: readonly Column[], targetYear: number, basis: BasisKind): Column | null {
	if (basis === "actual") {
		return columns.find((col) => col.fiscal_year === targetYear && col.role === "actual") ?? null;
	}
	return (
		columns.find((col) => col.fiscal_year === targetYear && col.role === "plan") ??
		columns.find((col) => col.fiscal_year === targetYear && col.role === "previous_plan") ??
		null
	);
}

function findBudgetYearEntry(budget: Budget, fiscalYear: number): FiscalYear | undefined {
	return budget.years?.find(
		(entry) => entry.fiscal_year === fiscalYear && (entry.status === "actual" || entry.status === "plan"),
	);
}

/**
 * Rule 1: Resolve a figure of another year or basis for a node.
 * Reads from the page's own source plan if that plan prints a column for
 * `targetYear` of `wantedBasis` (`actual`; or `plan`/`previous_plan` for plan);
 * otherwise from the source `Budget.years` names for that year and basis,
 * matched strictly by `node.id` under the lens by task for nodes of kind
 * `root`, `area`, and `group`; in every other case returns not comparable.
 * Never matches by label, key, code, or slug.
 */
export function resolveNodeFigure(
	node: Node,
	pagePlan: PlanSnapshot,
	targetYear: number,
	wantedBasis: BasisKind,
	budget: Budget,
	plansByYear: ReadonlyMap<number, PlanSnapshot>,
	accountsDocsByYear?: ReadonlyMap<number, Document>,
	pageIndexOverride?: LensIndex | null,
): FigureMatchResult {
	// Whole budget's actual result comes from annual accounts whenever released,
	// taking precedence over any plan's provisional actual column (Requirement 2).
	if (node.kind === "root" && wantedBasis === "actual") {
		const fy = findBudgetYearEntry(budget, targetYear);
		if (fy && hasAccountsResult(fy) && fy.accounts && fy.accounts.totals.expenses !== null) {
			const accountsDoc = accountsDocsByYear?.get(targetYear);
			const accountsCorr = accountsResultCorrections(accountsDoc, targetYear, "expenses");
			return {
				comparable: true,
				amount: fy.accounts.totals.expenses,
				sourcePlanYear: targetYear,
				basis: "actual",
				fromOwnPlan: false,
				heldBackCount: 0,
				correctedCount: accountsCorr.length,
				correctedDoc: accountsCorr.length > 0 ? accountsDoc : undefined,
				sourceKind: "accounts",
				sourceSha256: fy.accounts.sha256,
			};
		}
	}

	const ownCol = findPlanBasisColumn(pagePlan.columns, targetYear, wantedBasis);
	if (ownCol) {
		const fig = getColumnFigure(node.figures, { fiscalYear: targetYear, role: ownCol.role });
		if (fig && fig.expenses !== null) {
			const ownCorr = nodeResultTotalCorrections(
				pagePlan.document,
				pageIndexOverride ?? pagePlan.taskIndex,
				node.id,
				{ fiscalYear: targetYear, role: ownCol.role },
				"expenses",
			);
			return {
				comparable: true,
				amount: fig.expenses,
				sourcePlanYear: pagePlan.planYear,
				basis: wantedBasis,
				fromOwnPlan: true,
				heldBackCount: snapshotNodeHeldBack(pagePlan, node.id, pageIndexOverride),
				correctedCount: ownCorr.length,
				correctedDoc: ownCorr.length > 0 ? pagePlan.document : undefined,
			};
		}
		return { comparable: false, reason: "not_reported" };
	}

	const fy = findBudgetYearEntry(budget, targetYear);
	if (!fy) {
		return { comparable: false, reason: "no_year_in_release" };
	}
	// Below root, an actual figure exists only where a plan prints an actual-result
	// column; an accounts-only actual year has only planned figures for its parts (Req 1).
	const targetSource = wantedBasis === "actual" ? (hasPlanActualColumn(fy) ? fy.best : null) : fy.planned;
	if (!targetSource) {
		return { comparable: false, reason: "no_basis_in_release" };
	}

	if (node.kind === "unassigned") {
		return { comparable: false, reason: "unassigned" };
	}
	if (!isTaskTrackableKind(node.kind)) {
		return { comparable: false, reason: "not_linked" };
	}

	const targetPlan = plansByYear.get(targetSource.plan_year);
	const targetNode = targetPlan?.taskIndex?.byId.get(node.id);
	if (!targetNode || targetNode.kind !== node.kind) {
		return { comparable: false, reason: "missing_in_plan" };
	}

	const fig = getColumnFigure(targetNode.figures, { fiscalYear: targetYear, role: targetSource.role });
	if (fig && fig.expenses !== null) {
		const targetCorr = nodeResultTotalCorrections(
			targetPlan?.document,
			targetPlan?.taskIndex ?? null,
			node.id,
			{ fiscalYear: targetYear, role: targetSource.role },
			"expenses",
		);
		return {
			comparable: true,
			amount: fig.expenses,
			sourcePlanYear: targetSource.plan_year,
			basis: wantedBasis,
			fromOwnPlan: false,
			heldBackCount: snapshotNodeHeldBack(targetPlan, node.id),
			correctedCount: targetCorr.length,
			correctedDoc: targetCorr.length > 0 ? targetPlan?.document : undefined,
		};
	}
	return { comparable: false, reason: "not_reported" };
}

/** Whether `targetYear` has a figure on `basis` anywhere (page's own source plan or `Budget.years`). */
function yearHasBasis(
	budget: Budget,
	pagePlan: PlanSnapshot,
	targetYear: number,
	basis: BasisKind,
	isRoot = false,
): boolean {
	if (isRoot && basis === "actual") {
		const fy = findBudgetYearEntry(budget, targetYear);
		if (fy && hasAccountsResult(fy)) return true;
	}
	if (findPlanBasisColumn(pagePlan.columns, targetYear, basis) !== null) {
		return true;
	}
	const fy = findBudgetYearEntry(budget, targetYear);
	if (!fy) return false;
	return basis === "actual" ? (isRoot ? fy.status === "actual" : hasPlanActualColumn(fy)) : fy.planned !== null;
}

/**
 * Rule 2: Resolve "the year before" (`fiscalYear - 1`) on `currentBasis`.
 * If `fiscalYear - 1` has only the other basis (no figure on `currentBasis` in
 * either the page's source plan or `Budget.years`), returns the other-basis
 * figure with `sameBasis: false` so callers display it with its word and no
 * difference.
 */
export function resolveYearBefore(
	node: Node,
	pagePlan: PlanSnapshot,
	fiscalYear: number,
	currentBasis: BasisKind,
	budget: Budget,
	plansByYear: ReadonlyMap<number, PlanSnapshot>,
	accountsDocsByYear?: ReadonlyMap<number, Document>,
	pageIndexOverride?: LensIndex | null,
): YearBeforeResult {
	const prevYear = fiscalYear - 1;
	const same = resolveNodeFigure(
		node,
		pagePlan,
		prevYear,
		currentBasis,
		budget,
		plansByYear,
		accountsDocsByYear,
		pageIndexOverride,
	);
	if (same.comparable) {
		return { ...same, sameBasis: true };
	}

	if (!yearHasBasis(budget, pagePlan, prevYear, currentBasis, node.kind === "root")) {
		const otherBasis: BasisKind = currentBasis === "actual" ? "plan" : "actual";
		const other = resolveNodeFigure(
			node,
			pagePlan,
			prevYear,
			otherBasis,
			budget,
			plansByYear,
			accountsDocsByYear,
			pageIndexOverride,
		);
		if (other.comparable) {
			return { ...other, sameBasis: false };
		}
	}

	return { ...same, sameBasis: true };
}

// Build-scoped cache of loaded PlanSnapshots and annual accounts Documents keyed by (apiDir, ars).
let cachedSnapshotApiDir: string | null = null;
const snapshotCacheByArs = new Map<string, Promise<Map<number, PlanSnapshot>>>();
const accountsDocsCacheByArs = new Map<string, Promise<Map<number, Document>>>();

/** Load and cache annual-accounts Documents for every fiscal year in `budget.years` that has annual accounts. */
export function loadAccountsDocuments(ars: string, budget: Budget): Promise<Map<number, Document>> {
	const apiDir = resolveApiDir();
	if (apiDir !== cachedSnapshotApiDir) {
		snapshotCacheByArs.clear();
		accountsDocsCacheByArs.clear();
		cachedSnapshotApiDir = apiDir;
	}
	let pending = accountsDocsCacheByArs.get(ars);
	if (!pending) {
		pending = (async () => {
			const accountYears = getNavigableYears(budget)
				.filter((fy) => hasAccountsResult(fy))
				.map((fy) => fy.fiscal_year);
			const entries = await Promise.all(
				accountYears.map(async (fiscalYear): Promise<[number, Document]> => {
					const accounts = await getAccounts(ars, fiscalYear);
					return [fiscalYear, accounts.document];
				}),
			);
			return new Map(entries);
		})().catch((error) => {
			accountsDocsCacheByArs.delete(ars);
			throw error;
		});
		accountsDocsCacheByArs.set(ars, pending);
	}
	return pending;
}

/** Load and cache PlanSnapshots for every released plan in `budget.plans`. */
export function loadPlanSnapshots(ars: string, budget: Budget): Promise<Map<number, PlanSnapshot>> {
	const apiDir = resolveApiDir();
	if (apiDir !== cachedSnapshotApiDir) {
		snapshotCacheByArs.clear();
		accountsDocsCacheByArs.clear();
		cachedSnapshotApiDir = apiDir;
	}
	let pending = snapshotCacheByArs.get(ars);
	if (!pending) {
		pending = (async () => {
			const entries = await Promise.all(
				budget.plans.map(async (planSummary): Promise<[number, PlanSnapshot]> => {
					const py = planSummary.plan_year;
					const plan = await getPlan(ars, py);
					const taskTree = plan.lenses.includes("task") ? await getLens(ars, py, "task") : null;
					return [
						py,
						{
							planYear: py,
							columns: plan.columns,
							heldBack: wholeResultHeldBackCount(plan.document),
							document: plan.document,
							taskIndex: taskTree ? indexLensTree(taskTree) : null,
						},
					];
				}),
			);
			return new Map(entries);
		})().catch((error) => {
			snapshotCacheByArs.delete(ars);
			throw error;
		});
		snapshotCacheByArs.set(ars, pending);
	}
	return pending;
}

function collectHeldBackNote(entries: readonly { planYear: number; count: number }[], locale: Locale): string | null {
	const seen = new Set<number>();
	const parts: string[] = [];
	for (const entry of entries) {
		if (entry.count <= 0 || seen.has(entry.planYear)) continue;
		seen.add(entry.planYear);
		parts.push(formatHeldBackDetail(entry.planYear, entry.count, locale));
	}
	return parts.length > 0 ? parts.join("; ") : null;
}

function collectCorrectedNote(
	entries: readonly { doc: Document | undefined; count: number }[],
	locale: Locale,
): string | null {
	const byKey = new Map<string, { doc: Document; count: number }>();
	for (const entry of entries) {
		if (!entry.doc || entry.count <= 0) continue;
		const key = `${entry.doc.sha256}:${entry.doc.kind}:${entry.doc.plan_year}`;
		const prev = byKey.get(key);
		if (!prev || entry.count > prev.count) {
			byKey.set(key, { doc: entry.doc, count: entry.count });
		}
	}
	const parts = [...byKey.values()].map(({ doc, count }) => formatCorrectionDetail(doc, count, locale));
	return parts.length > 0 ? parts.join("; ") : null;
}

function formatLeadDiffText(diff: number, locale: Locale): string {
	const cmp = copy[locale].compare;
	if (diff === 0) return cmp.diffSame;
	const absShort = formatEuroShort(Math.abs(diff), locale);
	return diff > 0 ? fill(cmp.diffMore, { amount: absShort }) : fill(cmp.diffLess, { amount: absShort });
}

function leadCompareSource(
	match: Extract<FigureMatchResult, { comparable: true }>,
	targetYear: number,
	locale: Locale,
): { sourceLabel: string | null; sourceHref: string | null } {
	if (match.basis !== "actual") {
		return { sourceLabel: null, sourceHref: null };
	}
	const src = copy[locale].source;
	if (match.sourceKind === "accounts" && match.sourceSha256) {
		return {
			sourceLabel: fill(src.fromAccounts, { year: targetYear }),
			sourceHref: dataDocumentRoute(locale, match.sourceSha256),
		};
	}
	return {
		sourceLabel: fill(src.fromPlanProvisional, { planYear: match.sourcePlanYear }),
		sourceHref: null,
	};
}

export interface LeadCompareOptions {
	currentExpensesOverride?: number | null;
	currentHeldBackOverride?: number;
	currentCorrectedOverride?: { count: number; doc?: Document };
	currentBasisOverride?: BasisKind;
	pageIndex?: LensIndex | null;
	accountsDocsByYear?: ReadonlyMap<number, Document>;
}

/**
 * Prepare up to two lead comparison entries (same year's other basis and the
 * year before) for a level or unit page (rules 1, 2, 3, 5, 6).
 * Entries that rule 1 cannot fill are omitted.
 */
export function prepareLeadCompare(
	node: Node | null,
	ctx: YearContext,
	budget: Budget,
	plansByYear: ReadonlyMap<number, PlanSnapshot>,
	locale: Locale,
	options?: LeadCompareOptions,
): LeadCompareEntry[] {
	if (!node) return [];
	const pagePlan = plansByYear.get(ctx.source.plan_year);
	if (!pagePlan) return [];

	const t = copy[locale];
	const cmp = t.compare;
	const ov = t.overview;
	const currentBasis: BasisKind =
		options?.currentBasisOverride ??
		(node.kind === "root" && ctx.hasAccounts ? "actual" : (ctx.isPartsActual ?? ctx.isActual) ? "actual" : "plan");
	const otherBasis: BasisKind = currentBasis === "actual" ? "plan" : "actual";
	const currentExpenses =
		options?.currentExpensesOverride !== undefined
			? options.currentExpensesOverride
			: (getColumnFigure(node.figures, ctx.column)?.expenses ?? null);
	const currentHeldBackCount =
		options?.currentHeldBackOverride !== undefined
			? options.currentHeldBackOverride
			: snapshotNodeHeldBack(pagePlan, node.id, options?.pageIndex);
	const currentCorrectedCount =
		options?.currentCorrectedOverride !== undefined
			? options.currentCorrectedOverride.count
			: nodeResultTotalCorrections(
					pagePlan.document,
					options?.pageIndex ?? pagePlan.taskIndex,
					node.id,
					ctx.column,
					"expenses",
				).length;
	const currentCorrectedDoc =
		options?.currentCorrectedOverride !== undefined
			? options.currentCorrectedOverride.doc
			: currentCorrectedCount > 0
				? pagePlan.document
				: undefined;

	const entries: LeadCompareEntry[] = [];

	// Entry 1: Same year's other basis.
	const sameYearOther = resolveNodeFigure(
		node,
		pagePlan,
		ctx.fiscalYear,
		otherBasis,
		budget,
		plansByYear,
		options?.accountsDocsByYear,
		options?.pageIndex,
	);
	if (sameYearOther.comparable) {
		const diff = currentExpenses !== null ? currentExpenses - sameYearOther.amount : null;
		const amountHeldBack = sameYearOther.heldBackCount > 0;
		const diffHeldBack = diff !== null && (currentHeldBackCount > 0 || sameYearOther.heldBackCount > 0);
		const amountCorrected = sameYearOther.correctedCount > 0;
		const diffCorrected = diff !== null && (currentCorrectedCount > 0 || sameYearOther.correctedCount > 0);
		const diffPct =
			diff !== null && diff !== 0 && !diffHeldBack && sameYearOther.amount > 0
				? formatSignedShareRounded(diff / sameYearOther.amount, locale)
				: null;
		const term =
			otherBasis === "plan"
				? fill(cmp.leadOtherBasisPlanned, { year: ctx.fiscalYear })
				: fill(cmp.leadOtherBasisActual, { year: ctx.fiscalYear });
		const heldBackNote = collectHeldBackNote(
			[
				{ planYear: sameYearOther.sourcePlanYear, count: sameYearOther.heldBackCount },
				...(diff !== null ? [{ planYear: pagePlan.planYear, count: currentHeldBackCount }] : []),
			],
			locale,
		);
		const correctedNote = collectCorrectedNote(
			[
				{ doc: sameYearOther.correctedDoc, count: sameYearOther.correctedCount },
				...(diff !== null ? [{ doc: currentCorrectedDoc, count: currentCorrectedCount }] : []),
			],
			locale,
		);

		const sourceMeta = leadCompareSource(sameYearOther, ctx.fiscalYear, locale);

		entries.push({
			kind: "other-basis",
			term,
			amountShort: formatEuroShort(sameYearOther.amount, locale),
			amountExact: formatEuroExact(sameYearOther.amount, locale),
			amountHeldBack,
			amountHeldBackAlt: ov.heldBackShortAlt,
			amountCorrected,
			amountCorrectedAlt: t.corrections.markAlt,
			diffText: diff !== null ? formatLeadDiffText(diff, locale) : null,
			diffExact: diff !== null && diff !== 0 ? formatSignedChangeExact(diff, locale) : null,
			diffPct,
			diffHeldBack,
			diffHeldBackAlt: ov.heldBackDiffAlt,
			diffCorrected,
			noDiffNote: null,
			heldBackNote,
			correctedNote,
			sourceLabel: sourceMeta.sourceLabel,
			sourceHref: sourceMeta.sourceHref,
		});
	}

	// Entry 2: The year before (fiscal_year - 1).
	const prevYear = ctx.fiscalYear - 1;
	const prevMatch = resolveYearBefore(
		node,
		pagePlan,
		ctx.fiscalYear,
		currentBasis,
		budget,
		plansByYear,
		options?.accountsDocsByYear,
		options?.pageIndex,
	);
	if (prevMatch.comparable) {
		const allowDiff = currentExpenses !== null && prevMatch.sameBasis;
		const diff = allowDiff ? currentExpenses - prevMatch.amount : null;
		const amountHeldBack = prevMatch.heldBackCount > 0;
		const diffHeldBack = diff !== null && (currentHeldBackCount > 0 || prevMatch.heldBackCount > 0);
		const amountCorrected = prevMatch.correctedCount > 0;
		const diffCorrected = diff !== null && (currentCorrectedCount > 0 || prevMatch.correctedCount > 0);
		const diffPct =
			diff !== null && diff !== 0 && !diffHeldBack && prevMatch.amount > 0
				? formatSignedShareRounded(diff / prevMatch.amount, locale)
				: null;
		const term =
			prevMatch.basis === "actual"
				? fill(cmp.leadPrevYearActual, { year: prevYear })
				: fill(cmp.leadPrevYearPlanned, { year: prevYear });
		const heldBackNote = collectHeldBackNote(
			[
				{ planYear: prevMatch.sourcePlanYear, count: prevMatch.heldBackCount },
				...(diff !== null ? [{ planYear: pagePlan.planYear, count: currentHeldBackCount }] : []),
			],
			locale,
		);
		const correctedNote = collectCorrectedNote(
			[
				{ doc: prevMatch.correctedDoc, count: prevMatch.correctedCount },
				...(diff !== null ? [{ doc: currentCorrectedDoc, count: currentCorrectedCount }] : []),
			],
			locale,
		);
		const sourceMeta = leadCompareSource(prevMatch, prevYear, locale);

		entries.push({
			kind: "prev-year",
			term,
			amountShort: formatEuroShort(prevMatch.amount, locale),
			amountExact: formatEuroExact(prevMatch.amount, locale),
			amountHeldBack,
			amountHeldBackAlt: ov.heldBackShortAlt,
			amountCorrected,
			amountCorrectedAlt: t.corrections.markAlt,
			diffText: diff !== null ? formatLeadDiffText(diff, locale) : null,
			diffExact: diff !== null && diff !== 0 ? formatSignedChangeExact(diff, locale) : null,
			diffPct,
			diffHeldBack,
			diffHeldBackAlt: ov.heldBackDiffAlt,
			diffCorrected,
			noDiffNote: !prevMatch.sameBasis ? cmp.leadNoDiffOtherBasis : null,
			heldBackNote,
			correctedNote,
			sourceLabel: sourceMeta.sourceLabel,
			sourceHref: sourceMeta.sourceHref,
		});
	}

	return entries;
}

function buildCompareCell(
	currentExpenses: number | null,
	currentHeldBack: number,
	currentCorrected: number,
	match: FigureMatchResult,
	sameBasis: boolean,
	locale: Locale,
	heldBackTracker: { planYear: number; count: number }[],
	correctedTracker: { doc: Document; count: number }[],
): CompareCell {
	const t = copy[locale];
	const cmp = t.compare;
	if (!match.comparable) {
		return {
			comparable: false,
			notComparableLabel: cmp.notComparable,
			reasonText: cmp.reasons[match.reason],
		};
	}

	if (match.heldBackCount > 0) {
		heldBackTracker.push({ planYear: match.sourcePlanYear, count: match.heldBackCount });
	}
	if (match.correctedCount > 0 && match.correctedDoc) {
		correctedTracker.push({ doc: match.correctedDoc, count: match.correctedCount });
	}

	const allowDiff = currentExpenses !== null && sameBasis;
	const diff = allowDiff ? currentExpenses - match.amount : null;
	const isZeroDiff = diff === 0;
	const amountHeldBack = match.heldBackCount > 0;
	const diffHeldBack = diff !== null && (currentHeldBack > 0 || match.heldBackCount > 0);
	const amountCorrected = match.correctedCount > 0;
	const diffCorrected = diff !== null && (currentCorrected > 0 || match.correctedCount > 0);
	const diffPct =
		diff !== null && !isZeroDiff && !diffHeldBack && match.amount > 0
			? formatSignedShareRounded(diff / match.amount, locale)
			: null;

	return {
		comparable: true,
		amountShort: formatEuroShort(match.amount, locale),
		amountExact: formatEuroExact(match.amount, locale),
		amountHeldBack,
		amountCorrected,
		basisWord: !sameBasis ? (match.basis === "actual" ? t.ui.yearStatusActual : t.ui.yearStatusPlanned) : null,
		diffShort: diff !== null ? (isZeroDiff ? cmp.diffSame : formatSignedChange(diff, locale)) : null,
		diffExact: diff !== null && !isZeroDiff ? formatSignedChangeExact(diff, locale) : null,
		diffPct,
		diffHeldBack,
		diffCorrected,
	};
}

/**
 * Prepare the parts comparison section and table for a level page (rules 1, 2,
 * 4, 5, 6). When no part has a comparable figure, `hasComparable` is false and
 * `unavailableSentence` carries the catalogue's explanation.
 */
export function preparePartsCompare(
	index: LensIndex,
	currentNode: Node,
	ctx: YearContext,
	lens: LensId,
	budget: Budget,
	plansByYear: ReadonlyMap<number, PlanSnapshot>,
	locale: Locale,
	accountsDocsByYear?: ReadonlyMap<number, Document>,
): PreparedPartsCompare {
	const t = copy[locale];
	const cmp = t.compare;
	const ov = t.overview;

	const pagePlan = plansByYear.get(ctx.source.plan_year);
	const children = sortChildrenByExpenses(index.childrenByParent.get(currentNode.id) ?? [], ctx.column);

	const currentBasis: BasisKind = (ctx.isPartsActual ?? ctx.isActual) ? "actual" : "plan";
	const otherBasis: BasisKind = currentBasis === "actual" ? "plan" : "actual";
	const prevYear = ctx.fiscalYear - 1;

	const colCurrent =
		currentBasis === "actual"
			? fill(cmp.tableColActual, { year: ctx.fiscalYear })
			: fill(cmp.tableColPlanned, { year: ctx.fiscalYear });

	// Rule 4: the same year's other-basis column exists only if the year's parts have both bases.
	const showOtherBasisCol = ctx.entry ? hasPlanActualColumn(ctx.entry) && ctx.entry.planned !== null : ctx.hasBothViews;
	const colOtherBasis = showOtherBasisCol
		? otherBasis === "plan"
			? fill(cmp.tableColPlanned, { year: ctx.fiscalYear })
			: fill(cmp.tableColActual, { year: ctx.fiscalYear })
		: null;

	const prevHasSame = pagePlan ? yearHasBasis(budget, pagePlan, prevYear, currentBasis, false) : false;
	const prevHasOther = pagePlan ? yearHasBasis(budget, pagePlan, prevYear, otherBasis, false) : false;
	const prevHeaderBasis: BasisKind = prevHasSame ? currentBasis : prevHasOther ? otherBasis : currentBasis;
	const colPrevYear =
		prevHeaderBasis === "actual"
			? fill(cmp.tableColActual, { year: prevYear })
			: fill(cmp.tableColPlanned, { year: prevYear });

	const heldBackTracker: { planYear: number; count: number }[] = [];
	const correctedTracker: { doc: Document; count: number }[] = [];

	const escapeCsvCell = (value: string): string => {
		if (/[",\r\n]/.test(value)) {
			return `"${value.replaceAll('"', '""')}"`;
		}
		return value;
	};

	const csvHeader: string[] = [cmp.tableColPart, fill(cmp.csvColAmountEur, { col: colCurrent })];
	if (colOtherBasis !== null) {
		csvHeader.push(
			fill(cmp.csvColAmountEur, { col: colOtherBasis }),
			fill(cmp.csvColDiffEur, { col: colOtherBasis }),
			fill(cmp.csvColDiffPct, { col: colOtherBasis }),
		);
	}
	csvHeader.push(
		fill(cmp.csvColAmountEur, { col: colPrevYear }),
		fill(cmp.csvColDiffEur, { col: colPrevYear }),
		fill(cmp.csvColDiffPct, { col: colPrevYear }),
		cmp.csvColNote,
	);
	const csvLines: string[] = [csvHeader.map(escapeCsvCell).join(",")];

	const reasonsSeen = new Set<IncomparableReason>();
	const rows: CompareRow[] = children.map((child) => {
		const currentFig = getColumnFigure(child.figures, ctx.column);
		const partExpenses = currentFig?.expenses ?? null;
		if (partExpenses === null) reasonsSeen.add("not_reported");
		const childHeldBackCount = snapshotNodeHeldBack(pagePlan, child.id, index);
		if (pagePlan && childHeldBackCount > 0) {
			heldBackTracker.push({ planYear: pagePlan.planYear, count: childHeldBackCount });
		}
		const currentHeldBack = childHeldBackCount > 0;
		const childCorrectedCount = pagePlan?.document
			? nodeResultTotalCorrections(pagePlan.document, index, child.id, ctx.column, "expenses").length
			: 0;
		if (pagePlan?.document && childCorrectedCount > 0) {
			correctedTracker.push({ doc: pagePlan.document, count: childCorrectedCount });
		}
		const currentCorrected = childCorrectedCount > 0;

		let otherBasisCell: CompareCell | null = null;
		let otherMatchForCsv: FigureMatchResult | null = null;
		if (showOtherBasisCol && pagePlan) {
			const otherMatch = resolveNodeFigure(
				child,
				pagePlan,
				ctx.fiscalYear,
				otherBasis,
				budget,
				plansByYear,
				accountsDocsByYear,
				index,
			);
			otherMatchForCsv = otherMatch;
			if (!otherMatch.comparable) reasonsSeen.add(otherMatch.reason);
			otherBasisCell = buildCompareCell(
				partExpenses,
				childHeldBackCount,
				childCorrectedCount,
				otherMatch,
				true,
				locale,
				heldBackTracker,
				correctedTracker,
			);
		}

		let prevMatchForCsv: YearBeforeResult | null = null;
		const prevYearCell: CompareCell = pagePlan
			? (() => {
					const prevMatch = resolveYearBefore(
						child,
						pagePlan,
						ctx.fiscalYear,
						currentBasis,
						budget,
						plansByYear,
						accountsDocsByYear,
						index,
					);
					prevMatchForCsv = prevMatch;
					if (!prevMatch.comparable) reasonsSeen.add(prevMatch.reason);
					return buildCompareCell(
						partExpenses,
						childHeldBackCount,
						childCorrectedCount,
						prevMatch,
						prevMatch.sameBasis,
						locale,
						heldBackTracker,
						correctedTracker,
					);
				})()
			: {
					comparable: false,
					notComparableLabel: cmp.notComparable,
					reasonText: cmp.reasons.no_year_in_release,
				};

		const childDisp = displayNodeLabel(child, locale, index);

		const formatCsvComparisonCols = (
			match: FigureMatchResult | null,
			sameBasis: boolean,
			cell: CompareCell | null,
		): [string, string, string] => {
			if (!match?.comparable || !cell?.comparable) return ["", "", ""];
			const amtStr = String(match.amount);
			const allowDiff = partExpenses !== null && sameBasis;
			const diff = allowDiff ? partExpenses - match.amount : null;
			const diffStr = diff !== null ? String(diff) : "";
			const pctStr =
				diff !== null && !cell.diffHeldBack && match.amount > 0
					? String(Math.round((diff / match.amount) * 1000) / 10)
					: "";
			return [amtStr, diffStr, pctStr];
		};

		const csvRowValues: string[] = [childDisp.label, partExpenses !== null ? String(partExpenses) : ""];
		if (colOtherBasis !== null) {
			csvRowValues.push(...formatCsvComparisonCols(otherMatchForCsv, true, otherBasisCell));
		}
		csvRowValues.push(
			...formatCsvComparisonCols(prevMatchForCsv, prevMatchForCsv ? prevMatchForCsv.sameBasis : false, prevYearCell),
		);
		// Review 2 M2: mark every row whose page cells carry held-back or correction marks so downloaded
		// CSV figures never lose their incomplete or corrected status.
		const heldBackCols: string[] = [];
		const rowHeldBackDetails: string[] = [];
		const seenRowPlans = new Set<number>();
		const pushRowPlanDetail = (planYear: number | undefined, count: number) => {
			if (planYear === undefined || count <= 0 || seenRowPlans.has(planYear)) return;
			seenRowPlans.add(planYear);
			rowHeldBackDetails.push(formatHeldBackDetail(planYear, count, locale));
		};
		const correctedCols: string[] = [];
		const rowCorrectedDocs: { doc: Document | undefined; count: number }[] = [];
		if (currentHeldBack && partExpenses !== null) {
			heldBackCols.push(colCurrent);
			pushRowPlanDetail(pagePlan?.planYear, childHeldBackCount);
		}
		if (currentCorrected && partExpenses !== null) {
			correctedCols.push(colCurrent);
			rowCorrectedDocs.push({ doc: pagePlan?.document, count: childCorrectedCount });
		}
		if (
			colOtherBasis !== null &&
			otherBasisCell?.comparable &&
			(otherBasisCell.amountHeldBack || otherBasisCell.diffHeldBack)
		) {
			heldBackCols.push(colOtherBasis);
			if (otherMatchForCsv?.comparable) {
				pushRowPlanDetail(otherMatchForCsv.sourcePlanYear, otherMatchForCsv.heldBackCount);
			}
		}
		if (
			colOtherBasis !== null &&
			otherBasisCell?.comparable &&
			(otherBasisCell.amountCorrected || otherBasisCell.diffCorrected)
		) {
			correctedCols.push(colOtherBasis);
			if (otherMatchForCsv?.comparable) {
				rowCorrectedDocs.push({ doc: otherMatchForCsv.correctedDoc, count: otherMatchForCsv.correctedCount });
			}
		}
		if (prevYearCell.comparable && (prevYearCell.amountHeldBack || prevYearCell.diffHeldBack)) {
			heldBackCols.push(colPrevYear);
			if (prevMatchForCsv?.comparable) {
				pushRowPlanDetail(prevMatchForCsv.sourcePlanYear, prevMatchForCsv.heldBackCount);
			}
		}
		if (prevYearCell.comparable && (prevYearCell.amountCorrected || prevYearCell.diffCorrected)) {
			correctedCols.push(colPrevYear);
			if (prevMatchForCsv?.comparable) {
				rowCorrectedDocs.push({ doc: prevMatchForCsv.correctedDoc, count: prevMatchForCsv.correctedCount });
			}
		}
		const csvNoteParts: string[] = [];
		if (heldBackCols.length > 0) {
			csvNoteParts.push(
				fill(cmp.csvHeldBackNote, {
					cols:
						rowHeldBackDetails.length > 0
							? `${heldBackCols.join(", ")} – ${rowHeldBackDetails.join("; ")}`
							: heldBackCols.join(", "),
				}),
			);
		}
		if (correctedCols.length > 0) {
			const corrDetail = collectCorrectedNote(rowCorrectedDocs, locale);
			csvNoteParts.push(
				corrDetail
					? `${t.corrections.markAlt} (${correctedCols.join(", ")} – ${corrDetail})`
					: `${t.corrections.markAlt} (${correctedCols.join(", ")})`,
			);
		}
		csvRowValues.push(csvNoteParts.join("; "));
		csvLines.push(csvRowValues.map(escapeCsvCell).join(","));

		return {
			id: child.id,
			label: childDisp.label,
			labelLang: childDisp.labelLang,
			href: getChildTargetHref(child, index, locale, ctx.fiscalYear, lens, ctx.subpageView ?? ctx.view),
			currentAmountShort: partExpenses !== null ? formatEuroShort(partExpenses, locale) : null,
			currentAmountExact: partExpenses !== null ? formatEuroExact(partExpenses, locale) : null,
			currentHeldBack,
			currentCorrected,
			currentMissingLabel: t.lensView.notReported,
			currentMissingReason: null,
			otherBasis: otherBasisCell,
			prevYear: prevYearCell,
		};
	});

	const hasComparable = rows.some((row) => (row.otherBasis?.comparable ?? false) || row.prevYear.comparable);

	const seenHeldBackPlans = new Set<number>();
	const heldBackNotes: string[] = [];
	for (const item of heldBackTracker) {
		if (item.count <= 0 || seenHeldBackPlans.has(item.planYear)) continue;
		seenHeldBackPlans.add(item.planYear);
		heldBackNotes.push(formatHeldBackDetail(item.planYear, item.count, locale));
	}
	const correctedNoteCombined = collectCorrectedNote(correctedTracker, locale);
	const correctedNotes = correctedNoteCombined ? correctedNoteCombined.split("; ") : [];

	const hasComparisonTargetInRelease = showOtherBasisCol || prevHasSame || prevHasOther;
	const unavailableSentence = !hasComparisonTargetInRelease
		? cmp.unavailableNoData
		: reasonsSeen.has("not_linked")
			? cmp.unavailableUnits
			: reasonsSeen.has("missing_in_plan")
				? cmp.unavailableNotMatched
				: reasonsSeen.has("unassigned")
					? cmp.unavailableUnassigned
					: reasonsSeen.has("not_reported")
						? cmp.unavailableNotReported
						: cmp.unavailableNoData;

	const csvText = `\uFEFF${csvLines.join("\n")}\n`;

	return {
		hasComparable,
		sectionId: cmp.sectionId,
		heading: cmp.sectionHeading,
		caption: cmp.tableCaption,
		regionLabel: cmp.tableRegionLabel,
		colPart: cmp.tableColPart,
		colCurrent,
		colOtherBasis,
		colPrevYear,
		heldBackShortAlt: ov.heldBackShortAlt,
		heldBackDiffAlt: ov.heldBackDiffAlt,
		heldBackNotes,
		correctedAlt: t.corrections.markAlt,
		correctedNotes,
		rows,
		unavailableSentence,
		csvHref: tableCsvDataHref(csvText),
		csvFileName: comparePartsCsvFileName(locale, ctx.fiscalYear, currentNode.id),
		csvLabel: cmp.csvLabel,
		csvMeta: cmp.csvMeta,
	};
}

/**
 * Collect every unique node id of kind `root`, `area`, or `group` held by any
 * released plan under the lens by task (rule 8). Newest plan wins metadata.
 */
export function collectTrendNodes(budget: Budget, plansByYear: ReadonlyMap<number, PlanSnapshot>): TrendNodeMeta[] {
	const seen = new Map<string, TrendNodeMeta>();
	// budget.plans is ordered newest first; enforce descending sort defensively.
	const planYearsDesc = [...budget.plans].map((p) => p.plan_year).sort((a, b) => b - a);

	for (const py of planYearsDesc) {
		const taskIndex = plansByYear.get(py)?.taskIndex;
		if (!taskIndex) continue;
		for (const node of taskIndex.byId.values()) {
			if (!isTaskTrackableKind(node.kind)) continue;
			if (seen.has(node.id)) continue;
			const trail = getTrail(taskIndex, node.id)
				.filter((step): step is Node & { kind: "root" | "area" | "group" } => isTaskTrackableKind(step.kind))
				.map((step) => ({ id: step.id, kind: step.kind, label: step.label }));
			seen.set(node.id, {
				id: node.id,
				kind: node.kind,
				label: node.label,
				code: node.code,
				colorSlot: nodeColour(taskIndex, node.id).slot,
				trail,
			});
		}
	}

	return [...seen.values()];
}

function readTaskNodeExpenses(
	plansByYear: ReadonlyMap<number, PlanSnapshot>,
	planYear: number,
	nodeId: string,
	nodeKind: "root" | "area" | "group",
	fiscalYear: number,
	role: FiscalYear["best"]["role"],
): number | null {
	const taskIndex = plansByYear.get(planYear)?.taskIndex;
	const node = taskIndex?.byId.get(nodeId);
	if (!node || node.kind !== nodeKind) return null;
	return getColumnFigure(node.figures, { fiscalYear, role })?.expenses ?? null;
}

function resolveTrendYearLevelHref(
	plansByYear: ReadonlyMap<number, PlanSnapshot>,
	fy: FiscalYear,
	nodeId: string,
	locale: Locale,
): string {
	const bestIndex = plansByYear.get(fy.best.plan_year)?.taskIndex;
	if (bestIndex?.byId.has(nodeId) && (nodeId === "root" || hasChildren(bestIndex, nodeId))) {
		return lensRoute(locale, fy.fiscal_year, "task", nodeId === "root" ? undefined : nodeId, "default");
	}
	if (fy.planned) {
		const planIndex = plansByYear.get(fy.planned.plan_year)?.taskIndex;
		if (planIndex?.byId.has(nodeId) && (nodeId === "root" || hasChildren(planIndex, nodeId))) {
			const planView = canonicalYearView(fy, "plan", nodeId === "root" ? "root" : "subpage");
			return lensRoute(locale, fy.fiscal_year, "task", nodeId === "root" ? undefined : nodeId, planView);
		}
	}
	return yearRoute(locale, fy.fiscal_year, "default");
}

function collectNodeDescendantUnits(
	index: LensIndex | null | undefined,
	nodeId: string,
): { slug: string; level: string; key: string | null; name: string }[] {
	if (!index?.byId.has(nodeId)) return [];
	const out: { slug: string; level: string; key: string | null; name: string }[] = [];
	const stack = [nodeId];
	while (stack.length > 0) {
		const id = stack.pop();
		if (!id) continue;
		const node = index.byId.get(id);
		if (!node) continue;
		if (node.kind === "unit" && node.unit) {
			out.push({
				slug: node.unit.slug,
				level: node.unit.level,
				key: node.unit.key,
				name: node.unit.name,
			});
		}
		for (const child of index.childrenByParent.get(id) ?? []) {
			stack.push(child.id);
		}
	}
	return out;
}

/**
 * Explain in one sentence why a trend page's newest navigable fiscal year is
 * 0 € or absent, grounded strictly in what the frozen answers hold (Req 4).
 * Returns null whenever the newest navigable year has a non-zero reported amount.
 */
function computeTrendNewestYearNote(params: {
	meta: TrendNodeMeta;
	navigable: readonly FiscalYear[];
	rows: readonly TrendYearRow[];
	plansByYear: ReadonlyMap<number, PlanSnapshot>;
	locale: Locale;
}): TrendNewestYearNote | null {
	const { meta, navigable, rows, plansByYear, locale } = params;
	if (navigable.length === 0) return null;
	const tr = copy[locale].trend;
	const newestFy = navigable[0];
	const newestYear = newestFy.fiscal_year;
	const newestRow = rows.find((r) => !r.isPlanning && r.year === newestYear) ?? null;

	// Collect units that ever belonged to this node across all released plans so we can match held-back/refiled tables.
	const knownUnits = new Map<string, { slug: string; level: string; key: string | null; name: string }>();
	for (const snap of plansByYear.values()) {
		for (const u of collectNodeDescendantUnits(snap.taskIndex, meta.id)) {
			if (!knownUnits.has(u.slug)) knownUnits.set(u.slug, u);
		}
	}

	if (newestRow !== null) {
		const primary = newestRow.actualExpenses ?? newestRow.plannedExpenses;
		if (primary !== 0) return null;

		const sourcePlanYear =
			newestRow.actualExpenses === 0
				? newestFy.best.plan_year
				: (newestFy.planned?.plan_year ?? newestFy.best.plan_year);
		const snap = plansByYear.get(sourcePlanYear);
		const heldBackCount = snapshotNodeHeldBack(snap, meta.id);
		if (heldBackCount > 0) {
			return {
				kind: "zero-held-back",
				text: fill(heldBackCount === 1 ? tr.newestYearZeroHeldBackOne : tr.newestYearZeroHeldBackMany, {
					year: newestYear,
					planYear: sourcePlanYear,
					count: heldBackCount,
				}),
			};
		}

		if (snap?.document) {
			const movedRefile = getDocumentCorrections(snap.document).find(
				(c) =>
					c.kind === "refile" &&
					c.statement === "result" &&
					c.printed_unit !== null &&
					[...knownUnits.values()].some(
						(u) =>
							u.slug !== c.unit.slug &&
							u.level === c.printed_unit?.level &&
							(u.key !== null && c.printed_unit?.key !== null
								? u.key === c.printed_unit.key
								: u.name === c.printed_unit?.name),
					),
			);
			if (movedRefile) {
				return {
					kind: "zero-refile",
					text: fill(tr.newestYearZeroRefile, {
						year: newestYear,
						planYear: sourcePlanYear,
						target: movedRefile.unit.name,
					}),
				};
			}
		}

		return {
			kind: "zero-printed",
			text: fill(tr.newestYearZeroPrinted, {
				year: newestYear,
				planYear: sourcePlanYear,
			}),
		};
	}

	// Newest navigable fiscal year is absent from this node's trend rows.
	const newestPlanYear = newestFy.best.plan_year;
	const newestSnap = plansByYear.get(newestPlanYear);
	const matchingHeldBack =
		newestSnap?.document?.held_back_tables?.some((hb) => hb.statement === "result" && knownUnits.has(hb.unit.slug)) ??
		false;
	const nodeInNewestPlan = Boolean(newestSnap?.taskIndex?.byId.has(meta.id));

	if (matchingHeldBack || (nodeInNewestPlan && snapshotNodeHeldBack(newestSnap, meta.id) > 0)) {
		return {
			kind: "missing-held-back",
			text: fill(tr.newestYearMissingHeldBack, {
				year: newestYear,
				planYear: newestPlanYear,
			}),
		};
	}

	if (nodeInNewestPlan) {
		return {
			kind: "missing-unreported",
			text: fill(tr.newestYearMissingUnreported, {
				year: newestYear,
				planYear: newestPlanYear,
			}),
		};
	}

	const lastShownRow = rows.find((r) => !r.isPlanning) ?? null;
	if (lastShownRow) {
		const missingYears = navigable
			.map((fy) => fy.fiscal_year)
			.filter((y) => y > lastShownRow.year)
			.sort((a, b) => a - b);
		const fromYear = missingYears[0] ?? newestYear;
		if (fromYear < newestYear) {
			return {
				kind: "missing-from",
				text: fill(tr.newestYearMissingFrom, {
					fromYear,
					lastYear: lastShownRow.year,
				}),
			};
		}
	}

	return {
		kind: "missing-in-plan",
		text: fill(tr.newestYearMissingInPlan, {
			year: newestYear,
			planYear: newestPlanYear,
		}),
	};
}

/** Whether a trend page for `(nodeId, nodeKind)` emits a `#jahr-{fiscalYear}` row (rule 9 / L5). */
export function hasTrendRowForYear(
	budget: Budget,
	plansByYear: ReadonlyMap<number, PlanSnapshot>,
	nodeId: string,
	nodeKind: "root" | "area" | "group",
	fiscalYear: number,
): boolean {
	const fy = getNavigableYears(budget).find((entry) => entry.fiscal_year === fiscalYear);
	if (!fy) return false;
	const actualExpenses =
		nodeKind === "root" && hasAccountsResult(fy)
			? (fy.accounts?.totals.expenses ?? null)
			: hasPlanActualColumn(fy)
				? readTaskNodeExpenses(plansByYear, fy.best.plan_year, nodeId, nodeKind, fy.fiscal_year, fy.best.role)
				: null;
	const plannedExpenses = fy.planned
		? readTaskNodeExpenses(plansByYear, fy.planned.plan_year, nodeId, nodeKind, fy.fiscal_year, fy.planned.role)
		: null;
	return actualExpenses !== null || plannedExpenses !== null;
}

/**
 * Prepare the full view model for a node's trend page at
 * `/verlauf/aufgabe/[{id}/]` or `/en/trend/task/[{id}/]` (rules 8 & 9).
 */
export function prepareTrendPage(
	budget: Budget,
	plansByYear: ReadonlyMap<number, PlanSnapshot>,
	nodeId: string,
	locale: Locale,
	population: Population | null = null,
	accountsDocsByYear?: ReadonlyMap<number, Document>,
): PreparedTrendPage {
	const t = copy[locale];
	const ov = t.overview;
	const tr = t.trend;
	const pc = t.perCapita;
	const dataLang = locale === "de" ? undefined : "de";

	const allMeta = collectTrendNodes(budget, plansByYear);
	const meta = allMeta.find((item) => item.id === nodeId);
	if (!meta) {
		throw new Error(`Trend node "${nodeId}" not found in any released plan's task lens.`);
	}

	const navigable = getNavigableYears(budget);
	const planningYears = getPlanningYears(budget);
	const heldBackFor = (planYear: number, targetNodeId: string): number =>
		snapshotNodeHeldBack(plansByYear.get(planYear), targetNodeId);

	// Pre-check whether any planning year carries an expense figure for this node so CSV columns align.
	const planningEntries = planningYears
		.map((fy) => {
			const val = readTaskNodeExpenses(
				plansByYear,
				fy.best.plan_year,
				meta.id,
				meta.kind,
				fy.fiscal_year,
				fy.best.role,
			);
			return val !== null ? { fy, planningExpenses: val } : null;
		})
		.filter((e): e is { fy: FiscalYear; planningExpenses: number } => e !== null);
	const hasAnyPlanning = planningEntries.length > 0;

	const rows: TrendYearRow[] = [];
	const correctionRows: TrendCorrectionNoticeRow[] = [];
	const csvRows: OverviewYearCsvRow[] = [];
	const slotByYear = new Map<number, OverviewChartSlotInput>();
	const usedDenominators: ResolvedDenominator[] = [];

	for (const fy of navigable) {
		const rootAccountsActual = meta.kind === "root" && hasAccountsResult(fy);
		const planActual = hasPlanActualColumn(fy);
		const actualExpenses = rootAccountsActual
			? (fy.accounts?.totals.expenses ?? null)
			: planActual
				? readTaskNodeExpenses(plansByYear, fy.best.plan_year, meta.id, meta.kind, fy.fiscal_year, fy.best.role)
				: null;
		const plannedExpenses = fy.planned
			? readTaskNodeExpenses(plansByYear, fy.planned.plan_year, meta.id, meta.kind, fy.fiscal_year, fy.planned.role)
			: null;

		if (actualExpenses === null && plannedExpenses === null) {
			continue;
		}

		const actualFromAccounts = rootAccountsActual && actualExpenses !== null && fy.accounts !== null;
		const actualPlanYear = !actualFromAccounts && actualExpenses !== null ? fy.best.plan_year : null;
		const plannedPlanYear = plannedExpenses !== null && fy.planned ? fy.planned.plan_year : null;
		const actualHeldBackCount = actualPlanYear !== null ? heldBackFor(actualPlanYear, meta.id) : 0;
		const plannedHeldBackCount = plannedPlanYear !== null ? heldBackFor(plannedPlanYear, meta.id) : 0;
		const actualHeldBack = actualHeldBackCount > 0;
		const plannedHeldBack = plannedHeldBackCount > 0;
		const hasHeldBack = actualHeldBack || plannedHeldBack;

		const actualSnap = actualPlanYear !== null ? plansByYear.get(actualPlanYear) : undefined;
		const plannedSnap = plannedPlanYear !== null ? plansByYear.get(plannedPlanYear) : undefined;
		const actualAccountsDoc = actualFromAccounts ? accountsDocsByYear?.get(fy.fiscal_year) : undefined;
		const actualCol = { fiscalYear: fy.fiscal_year, role: fy.best.role };
		const plannedCol = fy.planned ? { fiscalYear: fy.fiscal_year, role: fy.planned.role } : null;
		const actualCorr = actualFromAccounts
			? accountsResultCorrections(actualAccountsDoc, fy.fiscal_year, "expenses")
			: actualSnap?.document
				? nodeResultTotalCorrections(actualSnap.document, actualSnap.taskIndex, meta.id, actualCol, "expenses")
				: [];
		const plannedCorr =
			plannedSnap?.document && plannedCol
				? nodeResultTotalCorrections(plannedSnap.document, plannedSnap.taskIndex, meta.id, plannedCol, "expenses")
				: [];
		const actualCorrected = actualCorr.length > 0;
		const plannedCorrected = plannedCorr.length > 0;
		const hasCorrected = actualCorrected || plannedCorrected;

		const diffVal = actualExpenses !== null && plannedExpenses !== null ? actualExpenses - plannedExpenses : null;
		const diffHeldBack = diffVal !== null && hasHeldBack;
		const diffCorrected = diffVal !== null && hasCorrected;
		const diffIsZero = diffVal === 0;
		const diffPct =
			diffVal !== null && !diffIsZero && !diffHeldBack && plannedExpenses !== null && plannedExpenses > 0
				? formatSignedShareRounded(diffVal / plannedExpenses, locale)
				: null;

		const sources: OverviewSourceEntry[] = [];
		const seenPlans = new Set<number>();
		if (actualFromAccounts && fy.accounts) {
			const corrCount = actualCorr.length;
			sources.push({
				planYear: fy.fiscal_year,
				label: fill(ov.sourceAccounts, { year: fy.fiscal_year }),
				href: dataDocumentRoute(locale, fy.accounts.sha256),
				heldBackCount: 0,
				heldBackDetail: null,
				correctedCount: corrCount,
				correctedDetail:
					corrCount > 0 && actualAccountsDoc ? formatCorrectionDetail(actualAccountsDoc, corrCount, locale) : null,
			});
		} else if (actualPlanYear !== null) {
			seenPlans.add(actualPlanYear);
			const corrCount = actualCorr.length;
			sources.push({
				planYear: actualPlanYear,
				label: fill(ov.sourcePlanActual, { planYear: actualPlanYear }),
				heldBackCount: actualHeldBackCount,
				heldBackDetail:
					actualHeldBackCount > 0 ? formatHeldBackDetail(actualPlanYear, actualHeldBackCount, locale) : null,
				correctedCount: corrCount,
				correctedDetail:
					corrCount > 0 && actualSnap?.document ? formatCorrectionDetail(actualSnap.document, corrCount, locale) : null,
			});
		}
		if (plannedPlanYear !== null && !seenPlans.has(plannedPlanYear)) {
			seenPlans.add(plannedPlanYear);
			const corrCount = plannedCorr.length;
			sources.push({
				planYear: plannedPlanYear,
				label: fill(ov.sourcePlanPlanned, { planYear: plannedPlanYear }),
				heldBackCount: plannedHeldBackCount,
				heldBackDetail:
					plannedHeldBackCount > 0 ? formatHeldBackDetail(plannedPlanYear, plannedHeldBackCount, locale) : null,
				correctedCount: corrCount,
				correctedDetail:
					corrCount > 0 && plannedSnap?.document
						? formatCorrectionDetail(plannedSnap.document, corrCount, locale)
						: null,
			});
		}

		if (hasCorrected) {
			const seenUnitSlugs = new Set<string>();
			const yearLinks: SummaryUnitLink[] = [];
			if (actualCorrected && actualFromAccounts && actualAccountsDoc && fy.accounts) {
				const bestIndex = plansByYear.get(fy.best.plan_year)?.taskIndex ?? null;
				const accountsCol = { fiscalYear: fy.fiscal_year, role: "actual" as const };
				const units = bestIndex ? descendantCorrectedUnits(actualAccountsDoc, bestIndex, meta.id, accountsCol) : [];
				if (units.length > 0 && bestIndex) {
					const links = buildAncestorSummaryLinks(units, bestIndex, locale, fy.fiscal_year, "task", "default", {
						includeYearInAria: true,
					});
					for (let idx = 0; idx < units.length; idx++) {
						const slug = units[idx].unit?.slug ?? units[idx].id;
						if (seenUnitSlugs.has(slug)) continue;
						seenUnitSlugs.add(slug);
						yearLinks.push(links[idx]);
					}
				} else {
					yearLinks.push({
						label: fill(ov.sourceAccounts, { year: fy.fiscal_year }),
						href: dataDocumentRoute(locale, fy.accounts.sha256),
					});
				}
			} else if (actualCorrected && actualSnap?.document && actualSnap.taskIndex) {
				const units = descendantCorrectedUnits(actualSnap.document, actualSnap.taskIndex, meta.id, actualCol);
				const links = buildAncestorSummaryLinks(
					units,
					actualSnap.taskIndex,
					locale,
					fy.fiscal_year,
					"task",
					"default",
					{ includeYearInAria: true },
				);
				for (let idx = 0; idx < units.length; idx++) {
					const slug = units[idx].unit?.slug ?? units[idx].id;
					if (seenUnitSlugs.has(slug)) continue;
					seenUnitSlugs.add(slug);
					yearLinks.push(links[idx]);
				}
			}
			if (plannedCorrected && plannedSnap?.document && plannedSnap.taskIndex && plannedCol) {
				const units = descendantCorrectedUnits(plannedSnap.document, plannedSnap.taskIndex, meta.id, plannedCol);
				const viewForPlanned = canonicalYearView(fy, "plan", "subpage");
				const links = buildAncestorSummaryLinks(
					units,
					plannedSnap.taskIndex,
					locale,
					fy.fiscal_year,
					"task",
					viewForPlanned,
					{ includeYearInAria: true },
				);
				for (let idx = 0; idx < units.length; idx++) {
					const slug = units[idx].unit?.slug ?? units[idx].id;
					if (seenUnitSlugs.has(slug)) continue;
					seenUnitSlugs.add(slug);
					yearLinks.push(links[idx]);
				}
			}
			if (yearLinks.length > 0) {
				correctionRows.push({
					year: fy.fiscal_year,
					prefix: t.corrections.ancestorPrefix,
					links: yearLinks,
				});
			}
		}

		const heldBackDetails = sources.map((s) => s.heldBackDetail).filter((d): d is string => d !== null);
		const heldBackText = heldBackDetails.length > 0 ? heldBackDetails.join("; ") : null;
		const correctedDetails = sources.map((s) => s.correctedDetail ?? null).filter((d): d is string => d !== null);
		const correctedText = correctedDetails.length > 0 ? correctedDetails.join("; ") : null;

		const bestForPerCapita = actualExpenses !== null ? actualExpenses : plannedExpenses;
		const bestPerCapitaIsPlanned = actualExpenses === null && plannedExpenses !== null;
		const bestPerCapitaHeldBack = actualExpenses !== null ? actualHeldBack : plannedHeldBack;
		const denom = resolvePopulationDenominator(population, fy.fiscal_year, fy.status);
		if (denom && bestForPerCapita !== null) {
			usedDenominators.push(denom);
		}
		const pcAmount = computePerCapitaAmount(bestForPerCapita, denom, locale, false);
		const pcDateFormatted = denom ? formatDate(denom.referenceDate, locale) : null;
		const pcBasisWord = bestPerCapitaIsPlanned ? t.ui.yearStatusPlanned : t.ui.yearStatusActual;

		const yearHref = resolveTrendYearLevelHref(plansByYear, fy, meta.id, locale);
		rows.push({
			year: fy.fiscal_year,
			isPlanning: false,
			href: yearHref,
			planningTag: null,
			actualExpenses,
			actualShort: actualExpenses !== null ? formatEuroShort(actualExpenses, locale) : null,
			actualExact: actualExpenses !== null ? formatEuroExact(actualExpenses, locale) : null,
			actualHeldBack,
			actualCorrected,
			plannedExpenses,
			plannedShort: plannedExpenses !== null ? formatEuroShort(plannedExpenses, locale) : null,
			plannedExact: plannedExpenses !== null ? formatEuroExact(plannedExpenses, locale) : null,
			plannedHeldBack,
			plannedCorrected,
			planningExpenses: null,
			planningShort: null,
			planningExact: null,
			planningHeldBack: false,
			planningCorrected: false,
			diffShort: diffVal === null ? null : diffIsZero ? t.compare.diffSame : formatSignedChange(diffVal, locale),
			diffExact: diffVal === null || diffIsZero ? null : formatSignedChangeExact(diffVal, locale),
			diffPct,
			diffHeldBack,
			diffCorrected,
			hasHeldBack,
			perCapitaShort: pcAmount ? pcAmount.roundedFormatted : null,
			perCapitaExact: pcAmount ? pcAmount.exactLabel : null,
			perCapitaTitle:
				pcAmount && pcDateFormatted
					? fill(pc.trendCellTitle, {
							exact: pcAmount.exactLabel,
							basis: pcBasisWord,
							date: pcDateFormatted,
						})
					: null,
			perCapitaIsPlanned: pcAmount !== null && bestPerCapitaIsPlanned,
			perCapitaIsPlanning: false,
			perCapitaPlanningAlt: null,
			perCapitaHeldBack: pcAmount !== null && bestPerCapitaHeldBack,
			perCapitaFallbackDate:
				pcAmount && denom?.isFallbackDate && pcDateFormatted
					? fill(pc.fallbackDateTag, { date: pcDateFormatted })
					: null,
			perCapitaAbsentLabel: population && !denom ? pc.noPopulationForYear : null,
			hasCorrected,
			sources,
		});

		const diffPctCsv =
			diffVal !== null && !diffHeldBack && plannedExpenses !== null && plannedExpenses > 0
				? String(Math.round((diffVal / plannedExpenses) * 1000) / 10)
				: null;

		csvRows.push({
			year: fy.fiscal_year,
			actual: actualExpenses,
			planned: plannedExpenses,
			diffEur: diffVal,
			diffPct: diffPctCsv,
			sources: sources.map((s) => (s.heldBackDetail ? `${s.label} (${s.heldBackDetail})` : s.label)).join(" · "),
			extraValues: [
				...(hasAnyPlanning ? [null] : []),
				...(population
					? [pcAmount ? pcAmount.roundedEur : null, denom ? denom.residents : null, denom ? denom.referenceDate : null]
					: []),
			],
		});

		const markParts: string[] = [];
		if (actualExpenses !== null) {
			markParts.push(fill(ov.chartPointActual, { amount: formatEuroShort(actualExpenses, locale) }));
		}
		if (plannedExpenses !== null) {
			markParts.push(fill(ov.chartPointPlanned, { amount: formatEuroShort(plannedExpenses, locale) }));
		}
		if (heldBackText) {
			markParts.push(`${ov.heldBackShortAlt} (${heldBackText})`);
		}
		if (correctedText) {
			markParts.push(`${t.corrections.markAlt} (${correctedText})`);
		}

		slotByYear.set(fy.fiscal_year, {
			year: fy.fiscal_year,
			present: true,
			href: yearHref,
			actualExpenses,
			actualShort: actualExpenses !== null ? formatEuroShort(actualExpenses, locale) : null,
			plannedExpenses,
			plannedShort: plannedExpenses !== null ? formatEuroShort(plannedExpenses, locale) : null,
			hasHeldBack,
			heldBackText,
			hasCorrected,
			correctedText,
			markAlt: `${fy.fiscal_year}: ${markParts.join(", ")}`,
		});
	}

	let newestPlanningPopDenom: ResolvedDenominator | null = null;
	for (const { fy, planningExpenses } of planningEntries) {
		const planYear = fy.best.plan_year;
		const heldBackCount = heldBackFor(planYear, meta.id);
		const planningHeldBack = heldBackCount > 0;
		const snap = plansByYear.get(planYear);
		const col = { fiscalYear: fy.fiscal_year, role: fy.best.role };
		const corr = snap?.document
			? nodeResultTotalCorrections(snap.document, snap.taskIndex, meta.id, col, "expenses")
			: [];
		const planningCorrected = corr.length > 0;
		const heldBackDetail = heldBackCount > 0 ? formatHeldBackDetail(planYear, heldBackCount, locale) : null;
		const correctedDetail =
			planningCorrected && snap?.document ? formatCorrectionDetail(snap.document, corr.length, locale) : null;
		const sources: OverviewSourceEntry[] = [
			{
				planYear,
				label: fill(ov.sourcePlanPlanning, { planYear }),
				heldBackCount,
				heldBackDetail,
				correctedCount: corr.length,
				correctedDetail,
			},
		];

		const denom = resolvePopulationDenominator(population, fy.fiscal_year, "planning");
		if (denom) {
			usedDenominators.push(denom);
			newestPlanningPopDenom = denom;
		}
		const pcAmount = computePerCapitaAmount(planningExpenses, denom, locale, false);
		const pcDateFormatted = denom ? formatDate(denom.referenceDate, locale) : null;

		rows.push({
			year: fy.fiscal_year,
			isPlanning: true,
			href: undefined,
			planningTag: tr.planningRowTag,
			actualExpenses: null,
			actualShort: null,
			actualExact: null,
			actualHeldBack: false,
			actualCorrected: false,
			plannedExpenses: null,
			plannedShort: null,
			plannedExact: null,
			plannedHeldBack: false,
			plannedCorrected: false,
			planningExpenses,
			planningShort: formatEuroShort(planningExpenses, locale),
			planningExact: formatEuroExact(planningExpenses, locale),
			planningHeldBack,
			planningCorrected,
			diffShort: null,
			diffExact: null,
			diffPct: null,
			diffHeldBack: false,
			diffCorrected: false,
			hasHeldBack: planningHeldBack,
			perCapitaShort: pcAmount ? pcAmount.roundedFormatted : null,
			perCapitaExact: pcAmount ? pcAmount.exactLabel : null,
			perCapitaTitle:
				pcAmount && pcDateFormatted
					? fill(pc.trendCellTitle, {
							exact: pcAmount.exactLabel,
							basis: tr.planningRowTag,
							date: pcDateFormatted,
						})
					: null,
			perCapitaIsPlanned: false,
			perCapitaIsPlanning: pcAmount !== null,
			perCapitaPlanningAlt: pcAmount && pcDateFormatted ? fill(pc.planningMarkAlt, { date: pcDateFormatted }) : null,
			perCapitaHeldBack: pcAmount !== null && planningHeldBack,
			perCapitaFallbackDate: null,
			perCapitaAbsentLabel: population && !denom ? pc.noPopulationForYear : null,
			hasCorrected: planningCorrected,
			sources,
		});

		csvRows.push({
			year: fy.fiscal_year,
			actual: null,
			planned: null,
			diffEur: null,
			diffPct: null,
			sources: sources.map((s) => (s.heldBackDetail ? `${s.label} (${s.heldBackDetail})` : s.label)).join(" · "),
			extraValues: [
				planningExpenses,
				...(population
					? [pcAmount ? pcAmount.roundedEur : null, denom ? denom.residents : null, denom ? denom.referenceDate : null]
					: []),
			],
		});

		const markParts = [fill(ov.chartPointPlanning, { amount: formatEuroShort(planningExpenses, locale) })];
		if (heldBackDetail) markParts.push(`${ov.heldBackShortAlt} (${heldBackDetail})`);
		if (correctedDetail) markParts.push(`${t.corrections.markAlt} (${correctedDetail})`);

		slotByYear.set(fy.fiscal_year, {
			year: fy.fiscal_year,
			present: true,
			href: undefined,
			actualExpenses: null,
			actualShort: null,
			plannedExpenses: null,
			plannedShort: null,
			planningExpenses,
			planningShort: formatEuroShort(planningExpenses, locale),
			hasHeldBack: planningHeldBack,
			heldBackText: heldBackDetail,
			hasCorrected: planningCorrected,
			correctedText: correctedDetail,
			markAlt: `${fy.fiscal_year}: ${markParts.join(", ")}`,
		});
	}

	const navigableRowCount = rows.filter((r) => !r.isPlanning).length;
	const showChart = navigableRowCount >= OVERVIEW_CHART_MIN_YEARS;
	const slots: OverviewChartSlotInput[] = [];
	if (rows.length > 0) {
		const minYear = Math.min(...rows.map((r) => r.year));
		const maxYear = Math.max(...rows.map((r) => r.year));
		for (let year = minYear; year <= maxYear; year++) {
			const existing = slotByYear.get(year);
			if (existing) {
				slots.push(existing);
			} else {
				slots.push({
					year,
					present: false,
					actualExpenses: null,
					actualShort: null,
					plannedExpenses: null,
					plannedShort: null,
					planningExpenses: null,
					planningShort: null,
					hasHeldBack: false,
					heldBackText: null,
					markAlt: String(year),
				});
			}
		}
	}

	const chartAltSentence = `${ov.chartAltPrefix} ${slots
		.filter((s) => s.present)
		.map((s) => s.markAlt)
		.join("; ")}.`;

	const newestActualRow = rows.find((r) => r.actualExpenses !== null) ?? null;
	const newestPlanRow = rows.find((r) => r.plannedExpenses !== null) ?? null;
	const newestActual: TrendLeadFigure | null =
		newestActualRow?.actualShort && newestActualRow.actualExact
			? {
					year: newestActualRow.year,
					amountShort: newestActualRow.actualShort,
					amountExact: newestActualRow.actualExact,
					heldBack: newestActualRow.actualHeldBack,
					heldBackAlt: ov.heldBackShortAlt,
					corrected: newestActualRow.actualCorrected,
					correctedAlt: t.corrections.markAlt,
				}
			: null;
	const newestPlan: TrendLeadFigure | null =
		newestPlanRow?.plannedShort && newestPlanRow.plannedExact
			? {
					year: newestPlanRow.year,
					amountShort: newestPlanRow.plannedShort,
					amountExact: newestPlanRow.plannedExact,
					heldBack: newestPlanRow.plannedHeldBack,
					heldBackAlt: ov.heldBackShortAlt,
					corrected: newestPlanRow.plannedCorrected,
					correctedAlt: t.corrections.markAlt,
				}
			: null;

	const firstNavigableRow = rows.find((r) => !r.isPlanning && r.href);
	const newestLevelYear = firstNavigableRow?.year ?? navigable[0].fiscal_year;
	const newestLevelHref = firstNavigableRow?.href ?? yearRoute(locale, newestLevelYear, "default");

	// Collect child parts of kind area or group across released plans (newest plan first for labels and ordering).
	const planYearsDesc = [...budget.plans].map((p) => p.plan_year).sort((a, b) => b - a);
	const childMetaMap = new Map<
		string,
		{ id: string; kind: "area" | "group"; label: string; sortAmount: number; colorSlot: ChartSlot }
	>();
	let hasUnitChild = false;
	for (const py of planYearsDesc) {
		const taskIndex = plansByYear.get(py)?.taskIndex;
		if (!taskIndex) continue;
		const children = taskIndex.childrenByParent.get(meta.id) ?? [];
		for (const child of children) {
			if (child.kind === "unit") {
				hasUnitChild = true;
				continue;
			}
			if (child.kind !== "area" && child.kind !== "group") continue;
			if (childMetaMap.has(child.id)) continue;
			const newestCol = child.figures.find((f) => f.role === "plan") ?? child.figures[0];
			const sortAmount = newestCol
				? getColumnExpenses(child, { fiscalYear: newestCol.fiscal_year, role: newestCol.role })
				: 0;
			childMetaMap.set(child.id, {
				id: child.id,
				kind: child.kind,
				label: child.label,
				sortAmount,
				colorSlot: nodeColour(taskIndex, child.id).slot,
			});
		}
	}

	const navigableOldestFirst = [...navigable].sort((a, b) => a.fiscal_year - b.fiscal_year);
	const windowTenNewest = navigableOldestFirst.slice(-TREND_PART_SPARKLINE_MAX_YEARS);

	const parts: TrendPartItem[] = [...childMetaMap.values()]
		.sort((a, b) => b.sortAmount - a.sortAmount || a.label.localeCompare(b.label, "de-DE"))
		.map((part) => {
			let partNewestActual: { year: number; amount: number; heldBack: boolean } | null = null;
			let partNewestPlan: { year: number; amount: number; heldBack: boolean } | null = null;

			for (const fy of navigable) {
				if (!partNewestActual && hasPlanActualColumn(fy)) {
					const val = readTaskNodeExpenses(
						plansByYear,
						fy.best.plan_year,
						part.id,
						part.kind,
						fy.fiscal_year,
						fy.best.role,
					);
					if (val !== null) {
						partNewestActual = {
							year: fy.fiscal_year,
							amount: val,
							heldBack: heldBackFor(fy.best.plan_year, part.id) > 0,
						};
					}
				}
				if (!partNewestPlan && fy.planned) {
					const val = readTaskNodeExpenses(
						plansByYear,
						fy.planned.plan_year,
						part.id,
						part.kind,
						fy.fiscal_year,
						fy.planned.role,
					);
					if (val !== null) {
						partNewestPlan = {
							year: fy.fiscal_year,
							amount: val,
							heldBack: heldBackFor(fy.planned.plan_year, part.id) > 0,
						};
					}
				}
				if (partNewestActual && partNewestPlan) break;
			}

			// Build sparkline over at most the ten newest years (best figure per year).
			const readBestForPart = (fy: FiscalYear): { value: number | null; isActual: boolean } => {
				if (hasPlanActualColumn(fy)) {
					const act = readTaskNodeExpenses(
						plansByYear,
						fy.best.plan_year,
						part.id,
						part.kind,
						fy.fiscal_year,
						fy.best.role,
					);
					if (act !== null) return { value: act, isActual: true };
				}
				if (fy.planned) {
					const pl = readTaskNodeExpenses(
						plansByYear,
						fy.planned.plan_year,
						part.id,
						part.kind,
						fy.fiscal_year,
						fy.planned.role,
					);
					if (pl !== null) return { value: pl, isActual: false };
				}
				return { value: null, isActual: hasPlanActualColumn(fy) };
			};

			let sparkYears = windowTenNewest;
			const windowPoints = windowTenNewest.map((fy) => ({ fy, ...readBestForPart(fy) }));
			if (windowPoints.every((p) => p.value === null)) {
				const ownPresent = navigableOldestFirst
					.map((fy) => ({ fy, ...readBestForPart(fy) }))
					.filter((p) => p.value !== null)
					.slice(-TREND_PART_SPARKLINE_MAX_YEARS);
				sparkYears = ownPresent.map((p) => p.fy);
			}

			const series = sparkYears.map((fy) => ({ fy, ...readBestForPart(fy) }));
			const spark = computeSparklineGeometry(
				series.map((s) => s.value),
				series.map((s) => ({ fiscalYear: s.fy.fiscal_year, role: s.isActual ? "actual" : "plan" })),
			);
			const pointTexts = series.map((s) => {
				if (s.value === null) {
					return fill(tr.sparkMissing, { year: s.fy.fiscal_year, notReported: t.lensView.notReported });
				}
				const tpl = s.isActual ? tr.sparkPointActual : tr.sparkPointPlanned;
				return fill(tpl, { year: s.fy.fiscal_year, amount: formatEuroShort(s.value, locale) });
			});

			return {
				id: part.id,
				label: part.label,
				labelLang: dataLang,
				href: trendRoute(locale, part.id),
				colorSlot: part.colorSlot,
				actualLabel: partNewestActual ? fill(tr.partActualLabel, { year: partNewestActual.year }) : null,
				actualShort: partNewestActual ? formatEuroShort(partNewestActual.amount, locale) : null,
				actualExact: partNewestActual ? formatEuroExact(partNewestActual.amount, locale) : null,
				actualHeldBack: partNewestActual?.heldBack ?? false,
				plannedLabel: partNewestPlan ? fill(tr.partPlannedLabel, { year: partNewestPlan.year }) : null,
				plannedShort: partNewestPlan ? formatEuroShort(partNewestPlan.amount, locale) : null,
				plannedExact: partNewestPlan ? formatEuroExact(partNewestPlan.amount, locale) : null,
				plannedHeldBack: partNewestPlan?.heldBack ?? false,
				notReportedLabel: t.lensView.notReported,
				heldBackShortAlt: ov.heldBackShortAlt,
				sparkPaths: spark.paths,
				sparkPoints: spark.points,
				sparkAlt: fill(tr.sparkAlt, { points: pointTexts.join(", ") }),
			};
		});

	// Build breadcrumb trail: Start (/) -> Over the years (/verlauf/aufgabe/) -> ancestors -> node.
	const trailSteps: TrailStep[] = [
		{ label: t.nav.home, href: routes.home[locale] },
		{ label: tr.breadcrumbRoot, href: trendRoute(locale) },
	];
	for (const step of meta.trail) {
		if (step.kind === "root") continue;
		trailSteps.push({
			label: step.label,
			labelLang: dataLang,
			href: trendRoute(locale, step.id),
		});
	}

	const extraCsvColumns: string[] = [
		...(hasAnyPlanning ? [tr.csvColPlanning] : []),
		...(population ? [pc.csvColBestPerCapita, pc.csvColResidents, pc.csvColReferenceDate] : []),
	];
	const csvText = serializeOverviewYearsCsv(csvRows, {
		year: ov.csvColYear,
		actual: ov.csvColActual,
		planned: ov.csvColPlanned,
		diffEur: ov.csvColDiffEur,
		diffPct: ov.csvColDiffPct,
		sources: ov.csvColSources,
		extraColumns: extraCsvColumns.length > 0 ? extraCsvColumns : undefined,
	});

	const perCapitaNote = population ? buildPerCapitaMultiYearNote(population, usedDenominators, locale) : null;
	const hasPerCapita = population !== null && perCapitaNote !== null;
	const planningPopLegend =
		hasPerCapita && newestPlanningPopDenom
			? fill(pc.planningMarkLegend, {
					date: formatDate(newestPlanningPopDenom.referenceDate, locale),
					residents: formatInteger(newestPlanningPopDenom.residents, locale),
				})
			: null;

	const sourceAccountsNames =
		meta.kind === "root"
			? navigable
					.filter((fy) => hasAccountsResult(fy))
					.sort((a, b) => a.fiscal_year - b.fiscal_year)
					.map((fy) => fill(ov.sourceLineAccounts, { year: fy.fiscal_year }))
			: [];
	const sourcePlanNames = [
		...[...budget.plans]
			.sort((a, b) => a.plan_year - b.plan_year)
			.map((plan) => fill(ov.sourceLinePlan, { planYear: plan.plan_year })),
		...sourceAccountsNames,
	];

	const newestYearNote = computeTrendNewestYearNote({
		meta,
		navigable,
		rows,
		plansByYear,
		locale,
	});

	return {
		meta,
		trailSteps,
		newestActual,
		newestPlan,
		newestYearNote,
		newestLevelYear,
		newestLevelHref,
		showChart,
		hasAnyPlanning,
		hasAnyHeldBack: rows.some((r) => r.hasHeldBack),
		hasPerCapita,
		perCapitaNote,
		planningPopLegend,
		hasAnyCorrected: rows.some((r) => r.hasCorrected),
		correctionRows,
		slots,
		chartAltSentence,
		rows,
		parts,
		partsAreUnits: parts.length === 0 && hasUnitChild,
		sourcePlanNames,
		csvHref: tableCsvDataHref(csvText),
		csvFileName: trendYearsCsvFileName(locale, meta.id),
	};
}
