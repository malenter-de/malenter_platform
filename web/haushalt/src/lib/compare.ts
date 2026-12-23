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
	type GlossaryTermId,
	lensRoute,
	routes,
	supplementRoute,
	tableCsvDataHref,
	trendRoute,
	trendYearsCsvFileName,
	yearRoute,
} from "../i18n/routes.ts";
import {
	type Budget,
	type Column,
	type Correction,
	type Document,
	type FiscalYear,
	getAccounts,
	getLens,
	getPlan,
	type LensId,
	type Node,
	type NodeKind,
	type Population,
	type Role,
	resolveApiDir,
	type SupplementRef,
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
	buildCompactCorrectionNotices,
	type CompactCorrectionNotice,
	collectCorrectionGlossaryIds,
	descendantCorrectedUnits,
	formatCompactCorrectionNotice,
	formatCorrectionDetail,
	getDocumentCorrections,
	nodeResultCorrections,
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
import { nodeColumnResultHeldBackCount, nodeResultHeldBackCount, wholeResultHeldBackCount } from "./held-back.ts";
import type { AreaEnglishNames } from "./instance-config.ts";
import { formatNodeIdentifier } from "./page-meta.ts";
import {
	buildPerCapitaMultiYearNote,
	computePerCapitaAmount,
	type PerCapitaNoteProps,
	type ResolvedDenominator,
	resolvePopulationDenominator,
} from "./population.ts";
import { formatPlanWithSupplementLabel, getLatestSupplement } from "./supplements.ts";
import { fill, normalizePrintedLabel } from "./text.ts";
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
	supplements?: readonly SupplementRef[];
	taskIndex: LensIndex | null;
}

function snapshotNodeHeldBack(
	plan: PlanSnapshot | undefined,
	nodeId: string,
	budget: Budget,
	col?: { fiscalYear: number; role: Role },
	indexOverride?: LensIndex | null,
): number {
	if (!plan) return 0;
	if (plan.document) {
		const idx = indexOverride ?? plan.taskIndex;
		return col
			? nodeColumnResultHeldBackCount(plan.document, idx, nodeId, budget, plan.planYear, col)
			: nodeResultHeldBackCount(plan.document, idx, nodeId);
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
			corrections?: readonly Correction[];
			sourceKind?: "accounts" | "plan";
			sourceSha256?: string;
			/** True when the matched figure was changed by an applied supplementary budget. */
			supplementChanged?: boolean;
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
	correctionNotices?: readonly CompactCorrectionNotice[];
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
	correctedNotices: CompactCorrectionNotice[];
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
	labelLang?: string;
	printedLabel?: string;
	printedLabelLang?: string;
	code: string | null;
	colorSlot: ChartSlot;
	/** Trail of root/area/group ancestors from root down to this node (inclusive) in the newest plan holding it. */
	trail: { id: string; kind: "root" | "area" | "group"; label: string; code: string | null }[];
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
	bestIncome: number | null;
	bestIncomeShort: string | null;
	bestIncomeExact: string | null;
	bestResult: number | null;
	bestResultShort: string | null;
	bestResultExact: string | null;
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
	showIncomeAndResult: boolean;
	planningSummarySentence: string | null;
	hasAnyPlanning: boolean;
	hasAnyHeldBack: boolean;
	hasPerCapita: boolean;
	perCapitaNote: PerCapitaNoteProps | null;
	planningPopLegend: string | null;
	hasAnyCorrected: boolean;
	correctionRows: TrendCorrectionNoticeRow[];
	correctionGlossaryIds: GlossaryTermId[];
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
				corrections: accountsCorr,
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
				heldBackCount: snapshotNodeHeldBack(
					pagePlan,
					node.id,
					budget,
					{ fiscalYear: targetYear, role: ownCol.role },
					pageIndexOverride,
				),
				correctedCount: ownCorr.length,
				correctedDoc: ownCorr.length > 0 ? pagePlan.document : undefined,
				corrections: ownCorr,
				supplementChanged: Boolean(fig.replaced && fig.expenses !== fig.replaced.expenses),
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
			heldBackCount: snapshotNodeHeldBack(targetPlan, node.id, budget, {
				fiscalYear: targetYear,
				role: targetSource.role,
			}),
			correctedCount: targetCorr.length,
			correctedDoc: targetCorr.length > 0 ? targetPlan?.document : undefined,
			corrections: targetCorr,
			supplementChanged: Boolean(fig.replaced && fig.expenses !== fig.replaced.expenses),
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
							supplements: plan.supplements ?? planSummary.supplements,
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

function collectHeldBackNote(
	entries: readonly { planYear: number; count: number; doc?: Document | null }[],
	locale: Locale,
): string | null {
	const seen = new Set<number>();
	const parts: string[] = [];
	for (const entry of entries) {
		if (entry.count <= 0 || seen.has(entry.planYear)) continue;
		seen.add(entry.planYear);
		parts.push(formatHeldBackDetail(entry.planYear, entry.count, locale, entry.doc));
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
	plansByYear?: ReadonlyMap<number, PlanSnapshot>,
): { sourceLabel: string | null; sourceHref: string | null } {
	if (match.basis === "plan") {
		const latestSupp = match.supplementChanged
			? getLatestSupplement(plansByYear?.get(match.sourcePlanYear)?.supplements)
			: null;
		if (latestSupp) {
			return {
				sourceLabel: formatPlanWithSupplementLabel(match.sourcePlanYear, latestSupp.number, locale),
				sourceHref: supplementRoute(locale, match.sourcePlanYear),
			};
		}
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
	currentCorrectedOverride?: { count: number; doc?: Document; corrections?: readonly Correction[] };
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
			: snapshotNodeHeldBack(pagePlan, node.id, budget, ctx.column, options?.pageIndex);
	const currentCorrections =
		options?.currentCorrectedOverride !== undefined
			? (options.currentCorrectedOverride.corrections ?? [])
			: nodeResultTotalCorrections(
					pagePlan.document,
					options?.pageIndex ?? pagePlan.taskIndex,
					node.id,
					ctx.column,
					"expenses",
				);
	const currentCorrectedCount =
		options?.currentCorrectedOverride !== undefined
			? options.currentCorrectedOverride.count
			: currentCorrections.length;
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
				{
					planYear: sameYearOther.sourcePlanYear,
					count: sameYearOther.heldBackCount,
					doc: plansByYear.get(sameYearOther.sourcePlanYear)?.document,
				},
				...(diff !== null
					? [{ planYear: pagePlan.planYear, count: currentHeldBackCount, doc: pagePlan.document }]
					: []),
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
		const leadNoticeGroups: { doc: Document; corrections: readonly Correction[]; unitNodes?: Iterable<Node> }[] = [];
		if (sameYearOther.correctedDoc && sameYearOther.corrections && sameYearOther.corrections.length > 0) {
			const otherSnap = plansByYear.get(sameYearOther.sourcePlanYear);
			leadNoticeGroups.push({
				doc: sameYearOther.correctedDoc,
				corrections: sameYearOther.corrections,
				unitNodes: otherSnap?.taskIndex?.unitNodeBySlug.values(),
			});
		}
		if (diff !== null && currentCorrectedDoc && currentCorrections.length > 0) {
			leadNoticeGroups.push({
				doc: currentCorrectedDoc,
				corrections: currentCorrections,
				unitNodes: (options?.pageIndex ?? pagePlan.taskIndex)?.unitNodeBySlug.values(),
			});
		}
		const correctionNotices = buildCompactCorrectionNotices(leadNoticeGroups, locale);

		const sourceMeta = leadCompareSource(sameYearOther, ctx.fiscalYear, locale, plansByYear);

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
			correctionNotices,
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
				{
					planYear: prevMatch.sourcePlanYear,
					count: prevMatch.heldBackCount,
					doc: plansByYear.get(prevMatch.sourcePlanYear)?.document,
				},
				...(diff !== null
					? [{ planYear: pagePlan.planYear, count: currentHeldBackCount, doc: pagePlan.document }]
					: []),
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
		const prevNoticeGroups: { doc: Document; corrections: readonly Correction[]; unitNodes?: Iterable<Node> }[] = [];
		if (prevMatch.correctedDoc && prevMatch.corrections && prevMatch.corrections.length > 0) {
			const prevSnap = plansByYear.get(prevMatch.sourcePlanYear);
			prevNoticeGroups.push({
				doc: prevMatch.correctedDoc,
				corrections: prevMatch.corrections,
				unitNodes: prevSnap?.taskIndex?.unitNodeBySlug.values(),
			});
		}
		if (diff !== null && currentCorrectedDoc && currentCorrections.length > 0) {
			prevNoticeGroups.push({
				doc: currentCorrectedDoc,
				corrections: currentCorrections,
				unitNodes: (options?.pageIndex ?? pagePlan.taskIndex)?.unitNodeBySlug.values(),
			});
		}
		const correctionNotices = buildCompactCorrectionNotices(prevNoticeGroups, locale);
		const sourceMeta = leadCompareSource(prevMatch, prevYear, locale, plansByYear);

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
			correctionNotices,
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
	correctedTracker: { doc: Document; count: number; corrections?: readonly Correction[] }[],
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
		correctedTracker.push({ doc: match.correctedDoc, count: match.correctedCount, corrections: match.corrections });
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
	areasEn?: AreaEnglishNames | null,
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
	const correctedTracker: { doc: Document; count: number; corrections?: readonly Correction[] }[] = [];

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
		const childHeldBackCount = snapshotNodeHeldBack(pagePlan, child.id, budget, ctx.column, index);
		if (pagePlan && childHeldBackCount > 0) {
			heldBackTracker.push({ planYear: pagePlan.planYear, count: childHeldBackCount });
		}
		const currentHeldBack = childHeldBackCount > 0;
		const childCorrections = pagePlan?.document
			? nodeResultTotalCorrections(pagePlan.document, index, child.id, ctx.column, "expenses")
			: [];
		const childCorrectedCount = childCorrections.length;
		if (pagePlan?.document && childCorrectedCount > 0) {
			correctedTracker.push({ doc: pagePlan.document, count: childCorrectedCount, corrections: childCorrections });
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

		const childDisp = displayNodeLabel(child, locale, index, areasEn);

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
			rowHeldBackDetails.push(formatHeldBackDetail(planYear, count, locale, plansByYear.get(planYear)?.document));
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
			label: childDisp.baseLabel ?? childDisp.label,
			labelLang: childDisp.baseLabel ? childDisp.baseLabelLang : childDisp.labelLang,
			printedLabel: childDisp.note,
			printedLabelLang: childDisp.noteLang,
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

	// Disambiguate accessible link names when sibling rows share a visible label.
	const hrefsByCompareLabel = new Map<string, Set<string>>();
	for (const row of rows) {
		if (!row.href) continue;
		const set = hrefsByCompareLabel.get(row.label) ?? new Set<string>();
		set.add(row.href);
		hrefsByCompareLabel.set(row.label, set);
	}
	for (let i = 0; i < rows.length; i++) {
		const row = rows[i];
		if (!row.href || (hrefsByCompareLabel.get(row.label)?.size ?? 0) <= 1) continue;
		const child = children[i];
		const disambig = child ? (formatNodeIdentifier(child, locale) ?? child.id) : row.id;
		row.ariaLabel = `${row.label} (${disambig})`;
	}

	const hasComparable = rows.some((row) => (row.otherBasis?.comparable ?? false) || row.prevYear.comparable);

	const seenHeldBackPlans = new Set<number>();
	const heldBackNotes: string[] = [];
	for (const item of heldBackTracker) {
		if (item.count <= 0 || seenHeldBackPlans.has(item.planYear)) continue;
		seenHeldBackPlans.add(item.planYear);
		heldBackNotes.push(
			formatHeldBackDetail(item.planYear, item.count, locale, plansByYear.get(item.planYear)?.document),
		);
	}
	const correctedNoteCombined = collectCorrectedNote(correctedTracker, locale);
	const correctedNotes = correctedNoteCombined ? correctedNoteCombined.split("; ") : [];
	const allUnitNodes = [...plansByYear.values()].flatMap((s) =>
		s?.taskIndex ? [...s.taskIndex.unitNodeBySlug.values()] : [],
	);
	const correctedNotices = buildCompactCorrectionNotices(
		correctedTracker
			.filter((item): item is { doc: Document; count: number; corrections: readonly Correction[] } =>
				Boolean(item.corrections && item.corrections.length > 0),
			)
			.map((item) => ({
				doc: item.doc,
				corrections: item.corrections,
				unitNodes: allUnitNodes,
			})),
		locale,
	);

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
		correctedNotices,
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
				.map((step) => ({ id: step.id, kind: step.kind, label: normalizePrintedLabel(step.label), code: step.code }));
			seen.set(node.id, {
				id: node.id,
				kind: node.kind,
				label: normalizePrintedLabel(node.label),
				code: node.code,
				colorSlot: nodeColour(taskIndex, node.id).slot,
				trail,
			});
		}
	}

	return [...seen.values()];
}

function readTaskNodeFigure(
	plansByYear: ReadonlyMap<number, PlanSnapshot>,
	planYear: number,
	nodeId: string,
	nodeKind: "root" | "area" | "group",
	fiscalYear: number,
	role: FiscalYear["best"]["role"],
): {
	income: number | null;
	expenses: number | null;
	result: number | null;
	replaced: Node["figures"][number]["replaced"] | null;
} | null {
	const taskIndex = plansByYear.get(planYear)?.taskIndex;
	const node = taskIndex?.byId.get(nodeId);
	if (!node || node.kind !== nodeKind) return null;
	const fig = getColumnFigure(node.figures, { fiscalYear, role });
	if (!fig) return null;
	return { income: fig.income, expenses: fig.expenses, result: fig.result, replaced: fig.replaced ?? null };
}

function readTaskNodeExpenses(
	plansByYear: ReadonlyMap<number, PlanSnapshot>,
	planYear: number,
	nodeId: string,
	nodeKind: "root" | "area" | "group",
	fiscalYear: number,
	role: FiscalYear["best"]["role"],
): number | null {
	return readTaskNodeFigure(plansByYear, planYear, nodeId, nodeKind, fiscalYear, role)?.expenses ?? null;
}

/**
 * Format a compact sequence of signed results with a shared unit where all
 * values are in millions (e.g. "−2,7 → −4,6 → −5,4 → −6,1 Mio. €"), using true
 * minus (U+2212) and never hardcoding any numbers.
 */
export function formatResultSequence(values: readonly number[], locale: Locale): string {
	if (values.length === 0) return "";
	const MINUS = "\u2212";
	const allMillions = values.every((v) => Math.abs(v) >= 1_000_000);
	const hasMixedSigns = values.some((v) => v > 0) && values.some((v) => v < 0);
	if (allMillions) {
		const dec = locale === "de" ? "," : ".";
		const parts = values.map((v) => {
			const sign = v < 0 ? MINUS : hasMixedSigns && v > 0 ? "+" : "";
			const scaled = (Math.abs(v) / 1_000_000).toFixed(1).replace(".", dec);
			return locale === "en" ? `${sign}€${scaled}` : `${sign}${scaled}`;
		});
		const suffix = locale === "de" ? ` ${copy.de.format.million} €` : ` ${copy.en.format.million}`;
		return `${parts.join(" → ")}${suffix}`;
	}
	return values.map((v) => formatSignedChange(v, locale)).join(" → ");
}

/**
 * Derive a one-sentence summary answering "Wird das Defizit größer?" purely
 * from the trajectory of planned + financial-planning results.
 */
export function buildPlanningDeficitSummary(
	points: readonly { year: number; result: number }[],
	locale: Locale,
): string | null {
	if (points.length < 2) return null;
	const sorted = [...points].sort((a, b) => a.year - b.year);
	const first = sorted[0];
	const last = sorted[sorted.length - 1];
	const sequence = formatResultSequence(
		sorted.map((p) => p.result),
		locale,
	);
	const tr = copy[locale].trend;
	const slots = { firstYear: first.year, lastYear: last.year, sequence };

	if (sorted.every((p) => p.result === 0)) {
		return fill(tr.resultBalanced, slots);
	}
	if (first.result < 0 && last.result < first.result) {
		return fill(tr.deficitGrowing, slots);
	}
	if (first.result >= 0 && last.result < 0) {
		return fill(tr.deficitTurningNegative, slots);
	}
	if (first.result < 0 && last.result < 0 && last.result > first.result) {
		return fill(tr.deficitShrinking, slots);
	}
	if (first.result < 0 && last.result === first.result) {
		return fill(tr.deficitUnchanged, slots);
	}
	if (first.result > 0 && last.result > first.result) {
		return fill(tr.surplusGrowing, slots);
	}
	if (first.result > 0 && last.result > 0 && last.result < first.result) {
		return fill(tr.surplusShrinking, slots);
	}
	if (first.result > 0 && last.result === first.result) {
		return fill(tr.surplusUnchanged, slots);
	}
	return fill(tr.resultTrajectory, slots);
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
	budget: Budget;
	meta: TrendNodeMeta;
	navigable: readonly FiscalYear[];
	rows: readonly TrendYearRow[];
	plansByYear: ReadonlyMap<number, PlanSnapshot>;
	locale: Locale;
}): TrendNewestYearNote | null {
	const { budget, meta, navigable, rows, plansByYear, locale } = params;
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
		const heldBackCount = snapshotNodeHeldBack(snap, meta.id, budget, {
			fiscalYear: newestYear,
			role: newestRow.actualExpenses === 0 ? newestFy.best.role : (newestFy.planned?.role ?? newestFy.best.role),
		});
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
						target: normalizePrintedLabel(movedRefile.unit.name),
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

	if (
		matchingHeldBack ||
		(nodeInNewestPlan &&
			snapshotNodeHeldBack(newestSnap, meta.id, budget, { fiscalYear: newestYear, role: newestFy.best.role }) > 0)
	) {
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
	areasEn?: AreaEnglishNames | null,
): PreparedTrendPage {
	const t = copy[locale];
	const ov = t.overview;
	const tr = t.trend;
	const pc = t.perCapita;

	const allMeta = collectTrendNodes(budget, plansByYear);
	const rawMeta = allMeta.find((item) => item.id === nodeId);
	if (!rawMeta) {
		throw new Error(`Trend node "${nodeId}" not found in any released plan's task lens.`);
	}
	const metaDisp = displayNodeLabel(rawMeta, locale, null, areasEn);
	const meta: TrendNodeMeta = {
		...rawMeta,
		label: metaDisp.baseLabel ?? metaDisp.label,
		labelLang: metaDisp.baseLabel ? metaDisp.baseLabelLang : metaDisp.labelLang,
		printedLabel: metaDisp.note,
		printedLabelLang: metaDisp.noteLang,
	};

	const navigable = getNavigableYears(budget);
	const planningYears = getPlanningYears(budget);
	const heldBackFor = (planYear: number, targetNodeId: string, col?: { fiscalYear: number; role: Role }): number =>
		snapshotNodeHeldBack(plansByYear.get(planYear), targetNodeId, budget, col);

	// Pre-check whether any planning year carries a figure for this node so CSV columns align.
	const planningEntries = planningYears
		.map((fy) => {
			const fig = readTaskNodeFigure(plansByYear, fy.best.plan_year, meta.id, meta.kind, fy.fiscal_year, fy.best.role);
			const planningExpenses = fig?.expenses ?? (meta.kind === "root" ? fy.best.totals.expenses : null);
			const planningIncome = fig?.income ?? (meta.kind === "root" ? fy.best.totals.income : null);
			const planningResult = fig?.result ?? (meta.kind === "root" ? fy.best.totals.result : null);
			return planningExpenses !== null ? { fy, planningExpenses, planningIncome, planningResult } : null;
		})
		.filter(
			(
				e,
			): e is {
				fy: FiscalYear;
				planningExpenses: number;
				planningIncome: number | null;
				planningResult: number | null;
			} => e !== null,
		);
	const hasAnyPlanning = planningEntries.length > 0;
	const showIncomeAndResult = meta.kind === "root";

	const rows: TrendYearRow[] = [];
	const correctionRows: TrendCorrectionNoticeRow[] = [];
	const allShownCorrections: Correction[] = [];
	const csvRows: OverviewYearCsvRow[] = [];
	const slotByYear = new Map<number, OverviewChartSlotInput>();
	const usedDenominators: ResolvedDenominator[] = [];
	const plannedResultByYear = new Map<number, number>();
	const supplementedResultPlanYears = new Set<number>();

	for (const fy of navigable) {
		const rootAccountsActual = meta.kind === "root" && hasAccountsResult(fy);
		const planActual = hasPlanActualColumn(fy);
		const actualFig =
			!rootAccountsActual && planActual
				? readTaskNodeFigure(plansByYear, fy.best.plan_year, meta.id, meta.kind, fy.fiscal_year, fy.best.role)
				: null;
		const plannedFig = fy.planned
			? readTaskNodeFigure(plansByYear, fy.planned.plan_year, meta.id, meta.kind, fy.fiscal_year, fy.planned.role)
			: null;
		const actualExpenses = rootAccountsActual ? (fy.accounts?.totals.expenses ?? null) : (actualFig?.expenses ?? null);
		const plannedExpenses = plannedFig?.expenses ?? null;

		if (actualExpenses === null && plannedExpenses === null) {
			continue;
		}

		const plannedResult = plannedFig?.result ?? (meta.kind === "root" ? (fy.planned?.totals.result ?? null) : null);
		if (plannedResult !== null) {
			plannedResultByYear.set(fy.fiscal_year, plannedResult);
		}

		const bestIsActual = actualExpenses !== null;
		const bestIncome = rootAccountsActual
			? (fy.accounts?.totals.income ?? null)
			: bestIsActual
				? (actualFig?.income ?? (meta.kind === "root" ? fy.best.totals.income : null))
				: (plannedFig?.income ?? (meta.kind === "root" ? (fy.planned?.totals.income ?? null) : null));
		const bestResult = rootAccountsActual
			? (fy.accounts?.totals.result ?? null)
			: bestIsActual
				? (actualFig?.result ?? (meta.kind === "root" ? fy.best.totals.result : null))
				: plannedResult;

		const actualFromAccounts = rootAccountsActual && actualExpenses !== null && fy.accounts !== null;
		const actualPlanYear = !actualFromAccounts && actualExpenses !== null ? fy.best.plan_year : null;
		const plannedPlanYear = plannedExpenses !== null && fy.planned ? fy.planned.plan_year : null;
		const actualCol = { fiscalYear: fy.fiscal_year, role: fy.best.role };
		const plannedCol = fy.planned ? { fiscalYear: fy.fiscal_year, role: fy.planned.role } : null;
		const actualHeldBackCount = actualPlanYear !== null ? heldBackFor(actualPlanYear, meta.id, actualCol) : 0;
		const plannedHeldBackCount =
			plannedPlanYear !== null && plannedCol ? heldBackFor(plannedPlanYear, meta.id, plannedCol) : 0;
		const actualHeldBack = actualHeldBackCount > 0;
		const plannedHeldBack = plannedHeldBackCount > 0;
		const hasHeldBack = actualHeldBack || plannedHeldBack;

		const actualSnap = actualPlanYear !== null ? plansByYear.get(actualPlanYear) : undefined;
		const plannedSnap = plannedPlanYear !== null ? plansByYear.get(plannedPlanYear) : undefined;
		const actualAccountsDoc = actualFromAccounts ? accountsDocsByYear?.get(fy.fiscal_year) : undefined;
		const actualCorr = actualFromAccounts
			? showIncomeAndResult
				? accountsResultCorrections(actualAccountsDoc, fy.fiscal_year)
				: accountsResultCorrections(actualAccountsDoc, fy.fiscal_year, "expenses")
			: actualSnap?.document
				? showIncomeAndResult
					? nodeResultCorrections(actualSnap.document, actualSnap.taskIndex, meta.id, actualCol)
					: nodeResultTotalCorrections(actualSnap.document, actualSnap.taskIndex, meta.id, actualCol, "expenses")
				: [];
		const plannedCorr =
			plannedSnap?.document && plannedCol
				? showIncomeAndResult
					? nodeResultCorrections(plannedSnap.document, plannedSnap.taskIndex, meta.id, plannedCol)
					: nodeResultTotalCorrections(plannedSnap.document, plannedSnap.taskIndex, meta.id, plannedCol, "expenses")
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

		const displayCorrCount = (doc: Document | undefined, nodeCount: number): number =>
			meta.kind === "root" && doc ? Math.max(nodeCount, getDocumentCorrections(doc).length) : nodeCount;

		const sources: OverviewSourceEntry[] = [];
		const seenPlans = new Set<number>();
		if (actualFromAccounts && fy.accounts) {
			const corrCount = displayCorrCount(actualAccountsDoc, actualCorr.length);
			sources.push({
				planYear: fy.fiscal_year,
				label: fill(ov.sourceAccounts, { year: fy.fiscal_year }),
				href: dataDocumentRoute(locale, fy.accounts.sha256),
				heldBackCount: 0,
				heldBackDetail: null,
				correctedCount: actualCorr.length > 0 ? corrCount : 0,
				correctedDetail:
					actualCorr.length > 0 && actualAccountsDoc
						? formatCorrectionDetail(actualAccountsDoc, corrCount, locale)
						: null,
			});
		} else if (actualPlanYear !== null) {
			seenPlans.add(actualPlanYear);
			const corrCount = displayCorrCount(actualSnap?.document, actualCorr.length);
			sources.push({
				planYear: actualPlanYear,
				label: fill(ov.sourcePlanActual, { planYear: actualPlanYear }),
				heldBackCount: actualHeldBackCount,
				heldBackDetail:
					actualHeldBackCount > 0
						? formatHeldBackDetail(actualPlanYear, actualHeldBackCount, locale, actualSnap?.document)
						: null,
				correctedCount: actualCorr.length > 0 ? corrCount : 0,
				correctedDetail:
					actualCorr.length > 0 && actualSnap?.document
						? formatCorrectionDetail(actualSnap.document, corrCount, locale)
						: null,
			});
		}
		if (plannedPlanYear !== null && !seenPlans.has(plannedPlanYear)) {
			seenPlans.add(plannedPlanYear);
			const corrCount = displayCorrCount(plannedSnap?.document, plannedCorr.length);
			const plannedResultChanged = Boolean(
				plannedFig?.replaced &&
					(plannedFig.expenses !== plannedFig.replaced.expenses ||
						(showIncomeAndResult &&
							(plannedFig.income !== plannedFig.replaced.income || plannedFig.result !== plannedFig.replaced.result))),
			);
			const latestPlannedSupp = plannedResultChanged ? getLatestSupplement(plannedSnap?.supplements) : null;
			if (latestPlannedSupp) {
				supplementedResultPlanYears.add(plannedPlanYear);
			}
			sources.push({
				planYear: plannedPlanYear,
				label: latestPlannedSupp
					? formatPlanWithSupplementLabel(plannedPlanYear, latestPlannedSupp.number, locale)
					: fill(ov.sourcePlanPlanned, { planYear: plannedPlanYear }),
				href: latestPlannedSupp ? supplementRoute(locale, plannedPlanYear) : undefined,
				heldBackCount: plannedHeldBackCount,
				heldBackDetail:
					plannedHeldBackCount > 0
						? formatHeldBackDetail(plannedPlanYear, plannedHeldBackCount, locale, plannedSnap?.document)
						: null,
				correctedCount: plannedCorr.length > 0 ? corrCount : 0,
				correctedDetail:
					plannedCorr.length > 0 && plannedSnap?.document
						? formatCorrectionDetail(plannedSnap.document, corrCount, locale)
						: null,
			});
		}

		if (hasCorrected) {
			allShownCorrections.push(...actualCorr, ...plannedCorr);
			const pushYearDocNotice = (
				doc: Document,
				corrections: readonly Correction[],
				unitLinks: readonly SummaryUnitLink[],
				unitNodes?: Iterable<Node>,
			) => {
				const notice = formatCompactCorrectionNotice(doc, corrections, locale, {
					prefixOverride: unitLinks.length > 0 ? t.corrections.ancestorPrefix : undefined,
					includeDocTotalCount: meta.kind === "root",
					unitLinks,
					unitNodes,
				});
				if (!notice) return;
				correctionRows.push({
					year: fy.fiscal_year,
					prefix: notice.prefix,
					links: notice.unitLinks ?? [],
					changes: notice.changes,
					moreText: notice.moreText,
					dataHref: notice.dataHref,
					dataLinkLabel: notice.dataLinkLabel,
					dataLinkAriaLabel: notice.dataLinkAriaLabel,
				});
			};

			const seenDocShas = new Set<string>();
			if (actualCorrected && actualFromAccounts && actualAccountsDoc && fy.accounts) {
				seenDocShas.add(actualAccountsDoc.sha256);
				const bestIndex = plansByYear.get(fy.best.plan_year)?.taskIndex ?? null;
				const accountsCol = { fiscalYear: fy.fiscal_year, role: "actual" as const };
				const units = bestIndex ? descendantCorrectedUnits(actualAccountsDoc, bestIndex, meta.id, accountsCol) : [];
				const links =
					units.length > 0 && bestIndex
						? buildAncestorSummaryLinks(units, bestIndex, locale, fy.fiscal_year, "task", "default", {
								includeYearInAria: true,
							})
						: [];
				pushYearDocNotice(actualAccountsDoc, actualCorr, links, bestIndex?.unitNodeBySlug.values());
			} else if (actualCorrected && actualSnap?.document) {
				seenDocShas.add(actualSnap.document.sha256);
				const units = actualSnap.taskIndex
					? descendantCorrectedUnits(actualSnap.document, actualSnap.taskIndex, meta.id, actualCol)
					: [];
				const links =
					units.length > 0 && actualSnap.taskIndex
						? buildAncestorSummaryLinks(units, actualSnap.taskIndex, locale, fy.fiscal_year, "task", "default", {
								includeYearInAria: true,
							})
						: [];
				pushYearDocNotice(actualSnap.document, actualCorr, links, actualSnap.taskIndex?.unitNodeBySlug.values());
			}
			if (plannedCorrected && plannedSnap?.document && plannedCol) {
				const plannedDoc = plannedSnap.document;
				const combinedCorr =
					seenDocShas.has(plannedDoc.sha256) && actualSnap?.document?.sha256 === plannedDoc.sha256
						? [...actualCorr, ...plannedCorr]
						: plannedCorr;
				const units = plannedSnap.taskIndex
					? descendantCorrectedUnits(plannedDoc, plannedSnap.taskIndex, meta.id, plannedCol)
					: [];
				const viewForPlanned = canonicalYearView(fy, "plan", "subpage");
				const links =
					units.length > 0 && plannedSnap.taskIndex
						? buildAncestorSummaryLinks(units, plannedSnap.taskIndex, locale, fy.fiscal_year, "task", viewForPlanned, {
								includeYearInAria: true,
							})
						: [];
				if (seenDocShas.has(plannedDoc.sha256)) {
					// Merge into the existing row for the same (year, doc) so one document never emits two lines for one year.
					const existingIdx = correctionRows.findIndex(
						(r) => r.year === fy.fiscal_year && r.dataHref === dataDocumentRoute(locale, plannedDoc.sha256),
					);
					if (existingIdx >= 0) {
						const prev = correctionRows[existingIdx];
						const mergedLinks = [...prev.links];
						const seenHrefs = new Set(mergedLinks.map((l) => l.href));
						for (const l of links) {
							if (!seenHrefs.has(l.href)) {
								seenHrefs.add(l.href);
								mergedLinks.push(l);
							}
						}
						const mergedNotice = formatCompactCorrectionNotice(plannedDoc, combinedCorr, locale, {
							prefixOverride: mergedLinks.length > 0 ? t.corrections.ancestorPrefix : undefined,
							includeDocTotalCount: meta.kind === "root",
							unitLinks: mergedLinks,
							unitNodes: plannedSnap.taskIndex?.unitNodeBySlug.values(),
						});
						if (mergedNotice) {
							correctionRows[existingIdx] = {
								year: fy.fiscal_year,
								prefix: mergedNotice.prefix,
								links: mergedNotice.unitLinks ?? [],
								changes: mergedNotice.changes,
								moreText: mergedNotice.moreText,
								dataHref: mergedNotice.dataHref,
								dataLinkLabel: mergedNotice.dataLinkLabel,
								dataLinkAriaLabel: mergedNotice.dataLinkAriaLabel,
							};
						}
					}
				} else {
					seenDocShas.add(plannedDoc.sha256);
					pushYearDocNotice(plannedDoc, plannedCorr, links, plannedSnap.taskIndex?.unitNodeBySlug.values());
				}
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
			bestIncome,
			bestIncomeShort: bestIncome !== null ? formatEuroShort(bestIncome, locale) : null,
			bestIncomeExact: bestIncome !== null ? formatEuroExact(bestIncome, locale) : null,
			bestResult,
			bestResultShort: bestResult !== null ? formatSignedChange(bestResult, locale) : null,
			bestResultExact: bestResult !== null ? formatSignedChangeExact(bestResult, locale) : null,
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
				...(showIncomeAndResult ? [bestIncome, bestResult] : []),
				...(population
					? [pcAmount ? pcAmount.roundedEur : null, denom ? denom.residents : null, denom ? denom.referenceDate : null]
					: []),
			],
		});

		const markParts: string[] = [];
		if (showIncomeAndResult && bestIncome !== null) {
			markParts.push(fill(tr.chartPointIncome, { amount: formatEuroShort(bestIncome, locale) }));
		}
		if (actualExpenses !== null) {
			markParts.push(fill(ov.chartPointActual, { amount: formatEuroShort(actualExpenses, locale) }));
		}
		if (plannedExpenses !== null) {
			markParts.push(fill(ov.chartPointPlanned, { amount: formatEuroShort(plannedExpenses, locale) }));
		}
		if (showIncomeAndResult && bestResult !== null) {
			markParts.push(fill(tr.chartPointResult, { amount: formatSignedChange(bestResult, locale) }));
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
			bestIncome,
			bestIncomeShort: bestIncome !== null ? formatEuroShort(bestIncome, locale) : null,
			bestResult,
			bestResultShort: bestResult !== null ? formatSignedChange(bestResult, locale) : null,
			bestBasis: bestIsActual ? "actual" : "plan",
			hasHeldBack,
			heldBackText,
			hasCorrected,
			correctedText,
			markAlt: `${fy.fiscal_year}: ${markParts.join(", ")}`,
		});
	}

	let newestPlanningPopDenom: ResolvedDenominator | null = null;
	for (const { fy, planningExpenses, planningIncome, planningResult } of planningEntries) {
		const planYear = fy.best.plan_year;
		const col = { fiscalYear: fy.fiscal_year, role: fy.best.role };
		const heldBackCount = heldBackFor(planYear, meta.id, col);
		const planningHeldBack = heldBackCount > 0;
		const snap = plansByYear.get(planYear);
		const corr = snap?.document
			? showIncomeAndResult
				? nodeResultCorrections(snap.document, snap.taskIndex, meta.id, col)
				: nodeResultTotalCorrections(snap.document, snap.taskIndex, meta.id, col, "expenses")
			: [];
		const planningCorrected = corr.length > 0;
		if (planningCorrected && snap?.document) {
			allShownCorrections.push(...corr);
			const notice = formatCompactCorrectionNotice(snap.document, corr, locale, {
				includeDocTotalCount: meta.kind === "root",
				unitNodes: snap.taskIndex?.unitNodeBySlug.values(),
			});
			if (notice) {
				correctionRows.push({
					year: fy.fiscal_year,
					prefix: notice.prefix,
					links: [],
					changes: notice.changes,
					moreText: notice.moreText,
					dataHref: notice.dataHref,
					dataLinkLabel: notice.dataLinkLabel,
					dataLinkAriaLabel: notice.dataLinkAriaLabel,
				});
			}
		}
		const heldBackDetail =
			heldBackCount > 0 ? formatHeldBackDetail(planYear, heldBackCount, locale, snap?.document) : null;
		const planningDisplayCorrCount =
			meta.kind === "root" && snap?.document
				? Math.max(corr.length, getDocumentCorrections(snap.document).length)
				: corr.length;
		const correctedDetail =
			planningCorrected && snap?.document
				? formatCorrectionDetail(snap.document, planningDisplayCorrCount, locale)
				: null;
		const sources: OverviewSourceEntry[] = [
			{
				planYear,
				label: fill(ov.sourcePlanPlanning, { planYear }),
				heldBackCount,
				heldBackDetail,
				correctedCount: planningCorrected ? planningDisplayCorrCount : 0,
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
			bestIncome: planningIncome,
			bestIncomeShort: planningIncome !== null ? formatEuroShort(planningIncome, locale) : null,
			bestIncomeExact: planningIncome !== null ? formatEuroExact(planningIncome, locale) : null,
			bestResult: planningResult,
			bestResultShort: planningResult !== null ? formatSignedChange(planningResult, locale) : null,
			bestResultExact: planningResult !== null ? formatSignedChangeExact(planningResult, locale) : null,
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
				...(showIncomeAndResult ? [planningIncome, planningResult] : []),
				...(population
					? [pcAmount ? pcAmount.roundedEur : null, denom ? denom.residents : null, denom ? denom.referenceDate : null]
					: []),
			],
		});

		const markParts: string[] = [];
		if (showIncomeAndResult && planningIncome !== null) {
			markParts.push(fill(tr.chartPointIncome, { amount: formatEuroShort(planningIncome, locale) }));
		}
		markParts.push(fill(ov.chartPointPlanning, { amount: formatEuroShort(planningExpenses, locale) }));
		if (showIncomeAndResult && planningResult !== null) {
			markParts.push(fill(tr.chartPointResult, { amount: formatSignedChange(planningResult, locale) }));
		}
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
			bestIncome: planningIncome,
			bestIncomeShort: planningIncome !== null ? formatEuroShort(planningIncome, locale) : null,
			bestResult: planningResult,
			bestResultShort: planningResult !== null ? formatSignedChange(planningResult, locale) : null,
			bestBasis: "planning",
			hasHeldBack: planningHeldBack,
			heldBackText: heldBackDetail,
			hasCorrected: planningCorrected,
			correctedText: correctedDetail,
			markAlt: `${fy.fiscal_year}: ${markParts.join(", ")}`,
		});
	}

	// Single chronological order everywhere (chart, table, CSV, and correction lines: oldest -> newest).
	rows.sort((a, b) => a.year - b.year);
	csvRows.sort((a, b) => a.year - b.year);
	correctionRows.sort((a, b) => a.year - b.year);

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

	const rowsNewestFirst = [...rows].reverse();
	const newestActualRow = rowsNewestFirst.find((r) => r.actualExpenses !== null) ?? null;
	const newestPlanRow = rowsNewestFirst.find((r) => r.plannedExpenses !== null) ?? null;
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

	const firstNavigableRow = rowsNewestFirst.find((r) => !r.isPlanning && r.href);
	const newestLevelYear = firstNavigableRow?.year ?? navigable[0].fiscal_year;
	const newestLevelHref = firstNavigableRow?.href ?? yearRoute(locale, newestLevelYear, "default");

	// Collect child parts of kind area or group across released plans (newest plan first for labels and ordering).
	const planYearsDesc = [...budget.plans].map((p) => p.plan_year).sort((a, b) => b - a);
	const childMetaMap = new Map<
		string,
		{
			id: string;
			kind: "area" | "group";
			label: string;
			code: string | null;
			sortAmount: number;
			colorSlot: ChartSlot;
		}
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
				label: normalizePrintedLabel(child.label),
				code: child.code,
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

			const partDisp = displayNodeLabel(part, locale, null, areasEn);
			return {
				id: part.id,
				label: partDisp.baseLabel ?? partDisp.label,
				labelLang: partDisp.baseLabel ? partDisp.baseLabelLang : partDisp.labelLang,
				printedLabel: partDisp.note,
				printedLabelLang: partDisp.noteLang,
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
		const stepDisp = displayNodeLabel(step, locale, null, areasEn);
		trailSteps.push({
			label: stepDisp.baseLabel ?? stepDisp.label,
			labelLang: stepDisp.baseLabel ? stepDisp.baseLabelLang : stepDisp.labelLang,
			printedLabel: stepDisp.note,
			printedLabelLang: stepDisp.noteLang,
			href: trendRoute(locale, step.id),
		});
	}

	const extraCsvColumns: string[] = [
		...(hasAnyPlanning ? [tr.csvColPlanning] : []),
		...(showIncomeAndResult ? [tr.csvColIncome, tr.csvColResult] : []),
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
			.map((plan) => {
				const latestSupp = supplementedResultPlanYears.has(plan.plan_year)
					? getLatestSupplement(plan.supplements)
					: null;
				return latestSupp
					? formatPlanWithSupplementLabel(plan.plan_year, latestSupp.number, locale)
					: fill(ov.sourceLinePlan, { planYear: plan.plan_year });
			}),
		...sourceAccountsNames,
	];

	const planningSummarySentence = (() => {
		if (!showIncomeAndResult || planningEntries.length === 0) return null;
		const pointsByYear = new Map<number, number>();
		const sourcePlanYear = planningEntries[0].fy.best.plan_year;
		const adoptedPlanResult = plannedResultByYear.get(sourcePlanYear);
		if (adoptedPlanResult !== undefined) {
			pointsByYear.set(sourcePlanYear, adoptedPlanResult);
		}
		for (const entry of planningEntries) {
			if (entry.planningResult !== null) {
				pointsByYear.set(entry.fy.fiscal_year, entry.planningResult);
			}
		}
		const points = [...pointsByYear.entries()].sort((a, b) => a[0] - b[0]).map(([year, result]) => ({ year, result }));
		return buildPlanningDeficitSummary(points, locale);
	})();

	const newestYearNote = computeTrendNewestYearNote({
		budget,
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
		showIncomeAndResult,
		planningSummarySentence,
		hasAnyPlanning,
		hasAnyHeldBack: rows.some((r) => r.hasHeldBack),
		hasPerCapita,
		perCapitaNote,
		planningPopLegend,
		hasAnyCorrected: rows.some((r) => r.hasCorrected),
		correctionRows,
		correctionGlossaryIds: collectCorrectionGlossaryIds(allShownCorrections),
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
