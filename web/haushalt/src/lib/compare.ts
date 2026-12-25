// Presentation renderer for cross-year comparisons and multi-year node trend
// pages: reads pre-computed matches, series, gaps, breaks and newest-year
// diagnoses from `getComparisons` (`/v1/budget/{ars}/comparisons/{fiscal_year}`)
// and `getSeries` (`/v1/budget/{ars}/series`), formatting copy, links, CSVs,
// sparkline geometry, and per-resident figures (joining `Population`).
// Never matches nodes across plans on the client.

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
	type YearViewMode,
	yearRoute,
} from "../i18n/routes.ts";
import {
	type Budget,
	type Caveats,
	type Column,
	type ComparisonMatch,
	type Correction,
	type Document,
	getAccounts,
	getLens,
	getPlan,
	type IncomparableReason,
	type LensId,
	type Node,
	type NodeComparison,
	type NodeKind,
	type NodeNewestYearStatus,
	type NodeSeries,
	type Population,
	resolveApiDir,
	type SeriesList,
	type SupplementRef,
	type YearComparisons,
	type YearComparisonView,
} from "./api/index.ts";
import {
	canonicalYearView,
	computeSparklineGeometry,
	getChildTargetHref,
	getNavigableYears,
	hasAccountsResult,
	indexLensTree,
	isPreliminaryFigureKind,
	type LensIndex,
	type OverviewYearCsvRow,
	serializeOverviewYearsCsv,
	sortChildrenByExpenses,
	type YearContext,
} from "./budget.ts";
import { type ChartSlot, nodeColour } from "./colours.ts";
import {
	buildAncestorSummaryLinks,
	buildCompactCorrectionNotices,
	buildFoldableCorrectionDisclosure,
	type CompactCorrectionNotice,
	collectCorrectionGlossaryIds,
	type FoldableCorrectionDisclosure,
	findCaveatAccounts,
	findCaveatSeriesNode,
	findCaveatSeriesPoint,
	formatCompactCorrectionNotice,
	formatCorrectionDetail,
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
import { findDocumentHeldBack } from "./held-back.ts";
import type { AreaEnglishNames } from "./instance-config.ts";
import { formatNodeIdentifier } from "./page-meta.ts";
import {
	buildPerCapitaMultiYearNote,
	computePerCapitaAmount,
	computePerCapitaCsvEur,
	formatPerCapitaBelowThreshold,
	type PerCapitaAmount,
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
export type { IncomparableReason };

export interface PlanSnapshot {
	planYear: number;
	columns: readonly Column[];
	heldBack: number;
	document?: Document;
	supplements?: readonly SupplementRef[];
	taskIndex: LensIndex | null;
}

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
	actualIsProvisional: boolean;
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
	perCapita: PerCapitaAmount | null;
	heldBack: boolean;
	heldBackAlt: string;
	isProvisional?: boolean;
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
	actualLegendLabel: string;
	actualColHeader: string;
	hasAnyProvisionalActual: boolean;
	hasPerCapita: boolean;
	perCapitaNote: PerCapitaNoteProps | null;
	planningPopLegend: string | null;
	hasAnyCorrected: boolean;
	correctionRows: TrendCorrectionNoticeRow[];
	correctionDisclosure: FoldableCorrectionDisclosure | null;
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

/** Whether a node kind has a multi-year trend page under the task lens. */
export function isTaskTrackableKind(kind: NodeKind): kind is "root" | "area" | "group" {
	return kind === "root" || kind === "area" || kind === "group";
}

/** Pick the active view (`default` or `planned`) from a `getComparisons` answer. */
export function selectComparisonView(comparisons: YearComparisons, view: YearViewMode): YearComparisonView {
	if (view === "plan" && comparisons.planned) {
		return comparisons.planned;
	}
	return comparisons.default;
}

/** Look up one node's pre-computed comparisons in a `YearComparisonView`. */
export function findNodeComparison(compView: YearComparisonView, lens: LensId, nodeId: string): NodeComparison | null {
	const lensBucket = compView.lenses[lens];
	if (!lensBucket) return null;
	return lensBucket.nodes.find((n) => n.id === nodeId) ?? null;
}

/** Look up one node's multi-year series in a `SeriesList`. */
export function findNodeSeries(series: SeriesList, nodeId: string): NodeSeries | null {
	return series.nodes.find((n) => n.id === nodeId) ?? null;
}

function formatLeadDiffText(diff: number, locale: Locale): string {
	const cmp = copy[locale].compare;
	if (diff === 0) return cmp.diffSame;
	const absShort = formatEuroShort(Math.abs(diff), locale);
	return diff > 0 ? fill(cmp.diffMore, { amount: absShort }) : fill(cmp.diffLess, { amount: absShort });
}

function collectHeldBackNote(
	sources: readonly { planYear: number; count: number; doc?: Document }[],
	locale: Locale,
	caveats?: Caveats | null,
): string | null {
	const seen = new Set<number>();
	const parts: string[] = [];
	for (const src of sources) {
		if (src.count <= 0 || seen.has(src.planYear)) continue;
		seen.add(src.planYear);
		const summary = src.doc ? findDocumentHeldBack(caveats, src.doc.sha256) : null;
		parts.push(formatHeldBackDetail(src.planYear, src.count, locale, src.doc, summary));
	}
	return parts.length > 0 ? parts.join("; ") : null;
}

function collectCorrectedNote(sources: readonly { doc?: Document; count: number }[], locale: Locale): string | null {
	const seen = new Set<string>();
	const parts: string[] = [];
	for (const src of sources) {
		if (src.count <= 0 || !src.doc || seen.has(src.doc.sha256)) continue;
		seen.add(src.doc.sha256);
		parts.push(formatCorrectionDetail(src.doc, src.count, locale));
	}
	return parts.length > 0 ? parts.join("; ") : null;
}

function resolveDocBySha(
	sha: string | null,
	planYear: number | null,
	sourceKind: "accounts" | "plan" | null,
	plansByYear: ReadonlyMap<number, PlanSnapshot>,
	accountsDocsByYear?: ReadonlyMap<number, Document>,
): Document | undefined {
	if (sourceKind === "accounts" && planYear !== null) {
		const acc = accountsDocsByYear?.get(planYear);
		if (acc && (!sha || acc.sha256 === sha)) return acc;
	}
	if (planYear !== null) {
		const planDoc = plansByYear.get(planYear)?.document;
		if (planDoc && (!sha || planDoc.sha256 === sha)) return planDoc;
	}
	if (sha) {
		for (const doc of accountsDocsByYear?.values() ?? []) {
			if (doc.sha256 === sha) return doc;
		}
		for (const snap of plansByYear.values()) {
			if (snap.document?.sha256 === sha) return snap.document;
		}
	}
	return undefined;
}

function leadCompareSource(
	match: ComparisonMatch,
	targetYear: number,
	locale: Locale,
): { sourceLabel: string | null; sourceHref: string | null } {
	if (match.basis === "plan") {
		if (match.supplement_changed && match.supplement_number !== null && match.source_plan_year !== null) {
			return {
				sourceLabel: formatPlanWithSupplementLabel(match.source_plan_year, match.supplement_number, locale),
				sourceHref: supplementRoute(locale, match.source_plan_year),
			};
		}
		return { sourceLabel: null, sourceHref: null };
	}
	const src = copy[locale].source;
	if (match.source_kind === "accounts" && match.source_sha256) {
		return {
			sourceLabel: fill(src.fromAccounts, { year: targetYear }),
			sourceHref: dataDocumentRoute(locale, match.source_sha256),
		};
	}
	if (match.source_plan_year === null) {
		return { sourceLabel: null, sourceHref: null };
	}
	return {
		sourceLabel: fill(src.fromPlanProvisional, { planYear: match.source_plan_year }),
		sourceHref: null,
	};
}

export interface LeadCompareRenderOptions {
	pageIndex?: LensIndex | null;
	accountsDocsByYear?: ReadonlyMap<number, Document>;
	caveats?: Caveats | null;
}

/**
 * Render up to two lead comparison entries (same year's other basis and the
 * year before) for a level or unit page directly from a backend `NodeComparison`.
 */
export function prepareLeadCompare(
	nodeComp: NodeComparison | null,
	fiscalYear: number,
	sourcePlanYear: number,
	plansByYear: ReadonlyMap<number, PlanSnapshot>,
	locale: Locale,
	options?: LeadCompareRenderOptions,
): LeadCompareEntry[] {
	if (!nodeComp) return [];
	const t = copy[locale];
	const cmp = t.compare;
	const ov = t.overview;
	const pagePlan = plansByYear.get(sourcePlanYear);
	const currentBasis = nodeComp.current_basis;
	const otherBasis: BasisKind = currentBasis === "actual" ? "plan" : "actual";
	const currentHeldBackCount = nodeComp.current_held_back_count;
	const currentCorrectedCount = nodeComp.current_corrected_count;
	const currentCorrectedDoc = resolveDocBySha(
		nodeComp.current_corrected_doc_sha256,
		sourcePlanYear,
		null,
		plansByYear,
		options?.accountsDocsByYear,
	);
	const currentCorrections = nodeComp.current_corrections;

	const renderMatch = (
		kind: "other-basis" | "prev-year",
		match: ComparisonMatch,
		targetYear: number,
		term: string,
	): LeadCompareEntry | null => {
		if (!match.comparable || match.amount_eur === null) return null;
		const diff = match.diff_eur;
		const amountHeldBack = match.held_back_count > 0;
		const diffHeldBack = diff !== null && (currentHeldBackCount > 0 || match.held_back_count > 0);
		const amountCorrected = match.corrected_count > 0;
		const diffCorrected = diff !== null && (currentCorrectedCount > 0 || match.corrected_count > 0);
		const diffPct =
			diff !== null && diff !== 0 && !diffHeldBack && match.amount_eur > 0
				? formatSignedShareRounded(diff / match.amount_eur, locale)
				: null;

		const matchPlanYear = match.source_plan_year;
		const heldBackNote = collectHeldBackNote(
			[
				...(matchPlanYear !== null
					? [
							{
								planYear: matchPlanYear,
								count: match.held_back_count,
								doc: plansByYear.get(matchPlanYear)?.document,
							},
						]
					: []),
				...(diff !== null && pagePlan
					? [{ planYear: pagePlan.planYear, count: currentHeldBackCount, doc: pagePlan.document }]
					: []),
			],
			locale,
			options?.caveats,
		);

		const matchCorrectedDoc = resolveDocBySha(
			match.corrected_doc_sha256,
			matchPlanYear,
			match.source_kind,
			plansByYear,
			options?.accountsDocsByYear,
		);
		const correctedNote = collectCorrectedNote(
			[
				{ doc: matchCorrectedDoc, count: match.corrected_count },
				...(diff !== null ? [{ doc: currentCorrectedDoc, count: currentCorrectedCount }] : []),
			],
			locale,
		);

		const noticeGroups: { doc: Document; corrections: readonly Correction[]; unitNodes?: Iterable<Node> }[] = [];
		if (matchCorrectedDoc && match.corrections.length > 0) {
			const matchSnap = matchPlanYear !== null ? plansByYear.get(matchPlanYear) : undefined;
			noticeGroups.push({
				doc: matchCorrectedDoc,
				corrections: match.corrections,
				unitNodes: matchSnap?.taskIndex?.unitNodeBySlug.values(),
			});
		}
		if (diff !== null && currentCorrectedDoc && currentCorrections.length > 0) {
			noticeGroups.push({
				doc: currentCorrectedDoc,
				corrections: currentCorrections,
				unitNodes: (options?.pageIndex ?? pagePlan?.taskIndex)?.unitNodeBySlug.values(),
			});
		}
		const correctionNotices = buildCompactCorrectionNotices(noticeGroups, locale);
		const sourceMeta = leadCompareSource(match, targetYear, locale);

		return {
			kind,
			term,
			amountShort: formatEuroShort(match.amount_eur, locale),
			amountExact: formatEuroExact(match.amount_eur, locale),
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
			noDiffNote: kind === "prev-year" && !match.same_basis ? cmp.leadNoDiffOtherBasis : null,
			heldBackNote,
			correctedNote,
			correctionNotices,
			sourceLabel: sourceMeta.sourceLabel,
			sourceHref: sourceMeta.sourceHref,
		};
	};

	const entries: LeadCompareEntry[] = [];
	const otherIsProvisional =
		otherBasis === "actual" &&
		(nodeComp.same_year_other_basis.figure_kind === "preliminary_result" ||
			nodeComp.same_year_other_basis.source_kind === "plan");
	const otherTerm =
		otherBasis === "plan"
			? fill(cmp.leadOtherBasisPlanned, { year: fiscalYear })
			: otherIsProvisional
				? fill(cmp.leadOtherBasisProvisional, { year: fiscalYear })
				: fill(cmp.leadOtherBasisActual, { year: fiscalYear });
	const otherEntry = renderMatch("other-basis", nodeComp.same_year_other_basis, fiscalYear, otherTerm);
	if (otherEntry) entries.push(otherEntry);

	const prevYear = fiscalYear - 1;
	const prevIsProvisional =
		nodeComp.prev_year.basis === "actual" &&
		(nodeComp.prev_year.figure_kind === "preliminary_result" || nodeComp.prev_year.source_kind === "plan");
	const prevTerm =
		nodeComp.prev_year.basis === "actual"
			? prevIsProvisional
				? fill(cmp.leadPrevYearProvisional, { year: prevYear })
				: fill(cmp.leadPrevYearActual, { year: prevYear })
			: fill(cmp.leadPrevYearPlanned, { year: prevYear });
	const prevEntry = renderMatch("prev-year", nodeComp.prev_year, prevYear, prevTerm);
	if (prevEntry) entries.push(prevEntry);

	return entries;
}

function buildCompareCell(
	currentHeldBack: number,
	currentCorrected: number,
	match: ComparisonMatch,
	locale: Locale,
	heldBackTracker: { planYear: number; count: number }[],
	correctedTracker: { doc: Document; count: number; corrections?: readonly Correction[] }[],
	plansByYear: ReadonlyMap<number, PlanSnapshot>,
	accountsDocsByYear?: ReadonlyMap<number, Document>,
): CompareCell {
	const t = copy[locale];
	const cmp = t.compare;
	if (!match.comparable || match.amount_eur === null) {
		const reason: IncomparableReason = match.reason ?? "no_year_in_release";
		return {
			comparable: false,
			notComparableLabel: cmp.notComparable,
			reasonText: reason === "not_linked" ? null : cmp.reasons[reason],
		};
	}

	if (match.held_back_count > 0 && match.source_plan_year !== null) {
		heldBackTracker.push({ planYear: match.source_plan_year, count: match.held_back_count });
	}
	const corrDoc = resolveDocBySha(
		match.corrected_doc_sha256,
		match.source_plan_year,
		match.source_kind,
		plansByYear,
		accountsDocsByYear,
	);
	if (match.corrected_count > 0 && corrDoc) {
		correctedTracker.push({ doc: corrDoc, count: match.corrected_count, corrections: match.corrections });
	}

	const diff = match.diff_eur;
	const isZeroDiff = diff === 0;
	const amountHeldBack = match.held_back_count > 0;
	const diffHeldBack = diff !== null && (currentHeldBack > 0 || match.held_back_count > 0);
	const amountCorrected = match.corrected_count > 0;
	const diffCorrected = diff !== null && (currentCorrected > 0 || match.corrected_count > 0);
	const diffPct =
		diff !== null && !isZeroDiff && !diffHeldBack && match.amount_eur > 0
			? formatSignedShareRounded(diff / match.amount_eur, locale)
			: null;

	const isProvisional =
		match.basis === "actual" && (match.figure_kind === "preliminary_result" || match.source_kind === "plan");
	return {
		comparable: true,
		amountShort: formatEuroShort(match.amount_eur, locale),
		amountExact: formatEuroExact(match.amount_eur, locale),
		amountHeldBack,
		amountCorrected,
		isProvisional,
		basisWord: !match.same_basis
			? match.basis === "actual"
				? isProvisional
					? t.ui.yearStatusActualProvisional
					: t.ui.yearStatusActual
				: t.ui.yearStatusPlanned
			: null,
		diffShort: diff !== null ? (isZeroDiff ? cmp.diffSame : formatSignedChange(diff, locale)) : null,
		diffExact: diff !== null && !isZeroDiff ? formatSignedChangeExact(diff, locale) : null,
		diffPct,
		diffHeldBack,
		diffCorrected,
	};
}

/**
 * Render the parts comparison section and table for a level page directly from
 * a backend `YearComparisonView`.
 */
export function preparePartsCompare(
	compView: YearComparisonView,
	index: LensIndex,
	currentNode: Node,
	ctx: YearContext,
	lens: LensId,
	plansByYear: ReadonlyMap<number, PlanSnapshot>,
	locale: Locale,
	accountsDocsByYear?: ReadonlyMap<number, Document>,
	areasEn?: AreaEnglishNames | null,
	caveats?: Caveats | null,
	taskIndex?: LensIndex | null,
): PreparedPartsCompare {
	const t = copy[locale];
	const cmp = t.compare;
	const ov = t.overview;

	const pagePlan = plansByYear.get(ctx.source.plan_year);
	const children = sortChildrenByExpenses(index.childrenByParent.get(currentNode.id) ?? [], ctx.column);
	const nodeCompById = new Map<string, NodeComparison>(
		(compView.lenses[lens]?.nodes ?? []).map((entry) => [entry.id, entry]),
	);

	const currentBasis: BasisKind = compView.parts_basis;
	const otherBasis: BasisKind = currentBasis === "actual" ? "plan" : "actual";
	const prevYear = ctx.fiscalYear - 1;

	const colCurrent =
		currentBasis === "actual"
			? fill(cmp.tableColProvisional, { year: ctx.fiscalYear })
			: fill(cmp.tableColPlanned, { year: ctx.fiscalYear });

	const showOtherBasisCol = compView.show_other_basis_col;
	const colOtherBasis = showOtherBasisCol
		? otherBasis === "plan"
			? fill(cmp.tableColPlanned, { year: ctx.fiscalYear })
			: fill(cmp.tableColProvisional, { year: ctx.fiscalYear })
		: null;

	const colPrevYear =
		compView.prev_header_basis === "actual"
			? fill(cmp.tableColProvisional, { year: prevYear })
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
		const nc = nodeCompById.get(child.id) ?? null;
		const partExpenses = nc?.current_expenses_eur ?? null;
		if (partExpenses === null) reasonsSeen.add("not_reported");
		const childHeldBackCount = nc?.current_held_back_count ?? 0;
		if (pagePlan && childHeldBackCount > 0) {
			heldBackTracker.push({ planYear: pagePlan.planYear, count: childHeldBackCount });
		}
		const currentHeldBack = childHeldBackCount > 0;
		const childCorrectedCount = nc?.current_corrected_count ?? 0;
		const childCorrDoc = nc
			? resolveDocBySha(nc.current_corrected_doc_sha256, ctx.source.plan_year, null, plansByYear, accountsDocsByYear)
			: undefined;
		if (childCorrDoc && childCorrectedCount > 0 && nc) {
			correctedTracker.push({
				doc: childCorrDoc,
				count: childCorrectedCount,
				corrections: nc.current_corrections,
			});
		}
		const currentCorrected = childCorrectedCount > 0;

		const otherMatch = showOtherBasisCol ? (nc?.same_year_other_basis ?? null) : null;
		let otherBasisCell: CompareCell | null = null;
		if (showOtherBasisCol) {
			if (otherMatch) {
				if (!otherMatch.comparable && otherMatch.reason) reasonsSeen.add(otherMatch.reason);
				otherBasisCell = buildCompareCell(
					childHeldBackCount,
					childCorrectedCount,
					otherMatch,
					locale,
					heldBackTracker,
					correctedTracker,
					plansByYear,
					accountsDocsByYear,
				);
			} else {
				reasonsSeen.add("no_year_in_release");
				otherBasisCell = {
					comparable: false,
					notComparableLabel: cmp.notComparable,
					reasonText: cmp.reasons.no_year_in_release,
				};
			}
		}

		const prevMatch = nc?.prev_year ?? null;
		let prevYearCell: CompareCell;
		if (prevMatch) {
			if (!prevMatch.comparable && prevMatch.reason) reasonsSeen.add(prevMatch.reason);
			prevYearCell = buildCompareCell(
				childHeldBackCount,
				childCorrectedCount,
				prevMatch,
				locale,
				heldBackTracker,
				correctedTracker,
				plansByYear,
				accountsDocsByYear,
			);
		} else {
			reasonsSeen.add("no_year_in_release");
			prevYearCell = {
				comparable: false,
				notComparableLabel: cmp.notComparable,
				reasonText: cmp.reasons.no_year_in_release,
			};
		}

		const childDisp = displayNodeLabel(child, locale, index, areasEn);

		const formatCsvComparisonCols = (
			match: ComparisonMatch | null,
			cell: CompareCell | null,
		): [string, string, string] => {
			if (!match?.comparable || match.amount_eur === null || !cell?.comparable) return ["", "", ""];
			const amtStr = String(match.amount_eur);
			const diff = match.diff_eur;
			const diffStr = diff !== null ? String(diff) : "";
			const pctStr =
				diff !== null && !cell.diffHeldBack && match.amount_eur > 0
					? String(Math.round((diff / match.amount_eur) * 1000) / 10)
					: "";
			return [amtStr, diffStr, pctStr];
		};

		const csvRowValues: string[] = [childDisp.label, partExpenses !== null ? String(partExpenses) : ""];
		if (colOtherBasis !== null) {
			csvRowValues.push(...formatCsvComparisonCols(otherMatch, otherBasisCell));
		}
		csvRowValues.push(...formatCsvComparisonCols(prevMatch, prevYearCell));

		const heldBackCols: string[] = [];
		const rowHeldBackDetails: string[] = [];
		const seenRowPlans = new Set<number>();
		const pushRowPlanDetail = (planYear: number | null | undefined, count: number) => {
			if (planYear === null || planYear === undefined || count <= 0 || seenRowPlans.has(planYear)) return;
			seenRowPlans.add(planYear);
			const planDoc = plansByYear.get(planYear)?.document;
			rowHeldBackDetails.push(
				formatHeldBackDetail(
					planYear,
					count,
					locale,
					planDoc,
					planDoc ? findDocumentHeldBack(caveats, planDoc.sha256) : null,
				),
			);
		};
		const correctedCols: string[] = [];
		const rowCorrectedDocs: { doc: Document | undefined; count: number }[] = [];
		if (currentHeldBack && partExpenses !== null) {
			heldBackCols.push(colCurrent);
			pushRowPlanDetail(pagePlan?.planYear, childHeldBackCount);
		}
		if (currentCorrected && partExpenses !== null) {
			correctedCols.push(colCurrent);
			rowCorrectedDocs.push({ doc: childCorrDoc, count: childCorrectedCount });
		}
		if (
			colOtherBasis !== null &&
			otherBasisCell?.comparable &&
			(otherBasisCell.amountHeldBack || otherBasisCell.diffHeldBack)
		) {
			heldBackCols.push(colOtherBasis);
			if (otherMatch?.comparable) {
				pushRowPlanDetail(otherMatch.source_plan_year, otherMatch.held_back_count);
			}
		}
		if (
			colOtherBasis !== null &&
			otherBasisCell?.comparable &&
			(otherBasisCell.amountCorrected || otherBasisCell.diffCorrected)
		) {
			correctedCols.push(colOtherBasis);
			if (otherMatch?.comparable) {
				rowCorrectedDocs.push({
					doc: resolveDocBySha(
						otherMatch.corrected_doc_sha256,
						otherMatch.source_plan_year,
						otherMatch.source_kind,
						plansByYear,
						accountsDocsByYear,
					),
					count: otherMatch.corrected_count,
				});
			}
		}
		if (prevYearCell.comparable && (prevYearCell.amountHeldBack || prevYearCell.diffHeldBack)) {
			heldBackCols.push(colPrevYear);
			if (prevMatch?.comparable) {
				pushRowPlanDetail(prevMatch.source_plan_year, prevMatch.held_back_count);
			}
		}
		if (prevYearCell.comparable && (prevYearCell.amountCorrected || prevYearCell.diffCorrected)) {
			correctedCols.push(colPrevYear);
			if (prevMatch?.comparable) {
				rowCorrectedDocs.push({
					doc: resolveDocBySha(
						prevMatch.corrected_doc_sha256,
						prevMatch.source_plan_year,
						prevMatch.source_kind,
						plansByYear,
						accountsDocsByYear,
					),
					count: prevMatch.corrected_count,
				});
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
			href: getChildTargetHref(child, index, locale, ctx.fiscalYear, lens, ctx.subpageView ?? ctx.view, {
				taskIndex,
				col: ctx.column,
			}),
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
		const planDoc = plansByYear.get(item.planYear)?.document;
		heldBackNotes.push(
			formatHeldBackDetail(
				item.planYear,
				item.count,
				locale,
				planDoc,
				planDoc ? findDocumentHeldBack(caveats, planDoc.sha256) : null,
			),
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

	const unavailableSentence = !compView.has_comparison_target_in_release
		? cmp.unavailableNoData
		: reasonsSeen.has("not_linked")
			? ""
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

function formatNewestYearNote(status: NodeNewestYearStatus | null, locale: Locale): TrendNewestYearNote | null {
	if (!status) return null;
	const tr = copy[locale].trend;
	switch (status.kind) {
		case "zero_held_back": {
			const count = status.held_back_count ?? 1;
			return {
				kind: "zero-held-back",
				text: fill(count === 1 ? tr.newestYearZeroHeldBackOne : tr.newestYearZeroHeldBackMany, {
					year: status.fiscal_year,
					planYear: status.source_plan_year,
					count,
				}),
			};
		}
		case "zero_refile":
			return {
				kind: "zero-refile",
				text: fill(tr.newestYearZeroRefile, {
					year: status.fiscal_year,
					planYear: status.source_plan_year,
					target: normalizePrintedLabel(status.target_unit_name ?? ""),
				}),
			};
		case "zero_printed":
			return {
				kind: "zero-printed",
				text: fill(tr.newestYearZeroPrinted, {
					year: status.fiscal_year,
					planYear: status.source_plan_year,
				}),
			};
		case "missing_held_back":
			return {
				kind: "missing-held-back",
				text: fill(tr.newestYearMissingHeldBack, {
					year: status.fiscal_year,
					planYear: status.source_plan_year,
				}),
			};
		case "missing_unreported":
			return {
				kind: "missing-unreported",
				text: fill(tr.newestYearMissingUnreported, {
					year: status.fiscal_year,
					planYear: status.source_plan_year,
				}),
			};
		case "missing_from":
			return {
				kind: "missing-from",
				text: fill(tr.newestYearMissingFrom, {
					fromYear: status.from_year ?? status.fiscal_year,
					lastYear: status.last_year ?? status.fiscal_year,
				}),
			};
		case "missing_in_plan":
			return {
				kind: "missing-in-plan",
				text: fill(tr.newestYearMissingInPlan, {
					year: status.fiscal_year,
					planYear: status.source_plan_year,
				}),
			};
	}
}

function resolveNodeColorSlot(
	nodeId: string,
	newestPlanYear: number,
	plansByYear: ReadonlyMap<number, PlanSnapshot>,
): ChartSlot {
	const newestIdx = plansByYear.get(newestPlanYear)?.taskIndex;
	if (newestIdx?.byId.has(nodeId)) {
		return nodeColour(newestIdx, nodeId).slot;
	}
	for (const snap of plansByYear.values()) {
		if (snap.taskIndex?.byId.has(nodeId)) {
			return nodeColour(snap.taskIndex, nodeId).slot;
		}
	}
	return "neutral";
}

/** Resolve unit slug list returned by the API into lens nodes in order. */
export function resolveUnitNodesBySlugs(
	index: LensIndex | null | undefined,
	slugs: readonly string[] | undefined,
): Node[] {
	if (!index || !slugs || slugs.length === 0) return [];
	const out: Node[] = [];
	for (const slug of slugs) {
		const node = index.unitNodeBySlug.get(slug);
		if (node) out.push(node);
	}
	return out;
}

/**
 * Render the full view model for a node's trend page at
 * `/verlauf/aufgabe/[{id}/]` or `/en/trend/task/[{id}/]` directly from a
 * backend `NodeSeries` (joining `Population` for per-capita figures).
 */
export function prepareTrendPage(
	nodeSeries: NodeSeries,
	budget: Budget,
	plansByYear: ReadonlyMap<number, PlanSnapshot>,
	locale: Locale,
	population: Population | null = null,
	accountsDocsByYear?: ReadonlyMap<number, Document>,
	areasEn?: AreaEnglishNames | null,
	caveats?: Caveats | null,
): PreparedTrendPage {
	const t = copy[locale];
	const ov = t.overview;
	const tr = t.trend;
	const pc = t.perCapita;

	const rawMeta: TrendNodeMeta = {
		id: nodeSeries.id,
		kind: nodeSeries.kind,
		label: normalizePrintedLabel(nodeSeries.label),
		code: nodeSeries.code,
		colorSlot: resolveNodeColorSlot(nodeSeries.id, nodeSeries.newest_plan_year, plansByYear),
		trail: nodeSeries.trail.map((step) => ({
			id: step.id,
			kind: step.kind,
			label: normalizePrintedLabel(step.label),
			code: step.code,
		})),
	};
	const metaDisp = displayNodeLabel(rawMeta, locale, null, areasEn);
	const meta: TrendNodeMeta = {
		...rawMeta,
		label: metaDisp.baseLabel ?? metaDisp.label,
		labelLang: metaDisp.baseLabel ? metaDisp.baseLabelLang : metaDisp.labelLang,
		printedLabel: metaDisp.note,
		printedLabelLang: metaDisp.noteLang,
	};

	const navigable = getNavigableYears(budget);
	const hasAnyPlanning = nodeSeries.has_any_planning;
	const showIncomeAndResult = meta.kind === "root";
	const supplementedResultPlanYears = new Set<number>(nodeSeries.supplemented_result_plan_years);

	const rows: TrendYearRow[] = [];
	const correctionRows: TrendCorrectionNoticeRow[] = [];
	const disclosureEntries: {
		doc: Document;
		corrections: readonly Correction[];
		year: number;
		unitLinks?: readonly SummaryUnitLink[];
		unitNodes?: Iterable<Node>;
	}[] = [];
	const navShownCorrectionsByYear: { year: number; corrections: Correction[] }[] = [];
	const planningShownCorrections: Correction[] = [];
	const csvRows: OverviewYearCsvRow[] = [];
	const slotByYear = new Map<number, OverviewChartSlotInput>();
	const usedDenominators: ResolvedDenominator[] = [];
	let newestPlanningPopDenom: ResolvedDenominator | null = null;
	const seriesCaveat = findCaveatSeriesNode(caveats, nodeSeries.id);

	for (const yr of nodeSeries.years) {
		if (!yr.is_planning) {
			const act = yr.actual;
			const pln = yr.planned;
			const actualExpenses = act?.expenses_eur ?? null;
			const plannedExpenses = pln?.expenses_eur ?? null;
			const actualHeldBackCount = act?.held_back_count ?? 0;
			const plannedHeldBackCount = pln?.held_back_count ?? 0;
			const actualHeldBack = actualHeldBackCount > 0;
			const plannedHeldBack = plannedHeldBackCount > 0;
			const hasHeldBack = yr.has_held_back;

			const actPoint = findCaveatSeriesPoint(seriesCaveat, yr.fiscal_year, "actual");
			const plnPoint = findCaveatSeriesPoint(seriesCaveat, yr.fiscal_year, "planned");
			const accDirectResultAmends =
				meta.kind === "root" && act?.source_kind === "accounts" && caveats
					? (findCaveatAccounts(caveats, yr.fiscal_year)?.direct_corrections ?? []).filter(
							(c) => c.statement === "result" && c.kind === "amend",
						)
					: [];
			const actCorr = caveats
				? [...(actPoint?.total_changing_corrections ?? []), ...accDirectResultAmends]
				: (act?.corrections ?? []);
			const plnCorr = caveats ? (plnPoint?.total_changing_corrections ?? []) : (pln?.corrections ?? []);
			const actualCorrected = actCorr.length > 0;
			const plannedCorrected = plnCorr.length > 0;
			const hasCorrected = actualCorrected || plannedCorrected;

			const diffVal = yr.diff_eur;
			const diffHeldBack = diffVal !== null && hasHeldBack;
			const diffCorrected = diffVal !== null && hasCorrected;
			const diffIsZero = diffVal === 0;
			const diffPct =
				diffVal !== null && !diffIsZero && !diffHeldBack && plannedExpenses !== null && plannedExpenses > 0
					? formatSignedShareRounded(diffVal / plannedExpenses, locale)
					: null;

			const actDoc = act
				? resolveDocBySha(act.source_sha256, act.source_plan_year, act.source_kind, plansByYear, accountsDocsByYear)
				: undefined;
			const plnDoc = pln
				? resolveDocBySha(pln.source_sha256, pln.source_plan_year, pln.source_kind, plansByYear, accountsDocsByYear)
				: undefined;
			const actSnap = act && act.source_kind === "plan" ? plansByYear.get(act.source_plan_year) : undefined;
			const plnSnap = pln ? plansByYear.get(pln.source_plan_year) : undefined;

			const sources: OverviewSourceEntry[] = [];
			const seenPlans = new Set<number>();
			if (act && actualExpenses !== null) {
				if (act.source_kind === "accounts" && act.source_sha256) {
					const baseLabel = fill(ov.sourceAccounts, { year: yr.fiscal_year });
					sources.push({
						planYear: yr.fiscal_year,
						label: actualCorrected ? fill(t.corrections.sourceCorrectedSuffix, { source: baseLabel }) : baseLabel,
						href: dataDocumentRoute(locale, act.source_sha256),
						heldBackCount: 0,
						heldBackDetail: null,
						correctedCount: actCorr.length,
						correctedDetail: null,
					});
				} else {
					seenPlans.add(act.source_plan_year);
					const baseLabel = fill(ov.sourcePlanActual, { planYear: act.source_plan_year });
					sources.push({
						planYear: act.source_plan_year,
						label: actualCorrected ? fill(t.corrections.sourceCorrectedSuffix, { source: baseLabel }) : baseLabel,
						heldBackCount: actualHeldBackCount,
						heldBackDetail:
							actualHeldBackCount > 0
								? formatHeldBackDetail(
										act.source_plan_year,
										actualHeldBackCount,
										locale,
										actDoc,
										actDoc ? findDocumentHeldBack(caveats, actDoc.sha256) : null,
									)
								: null,
						correctedCount: actCorr.length,
						correctedDetail: null,
					});
				}
			}
			if (pln && plannedExpenses !== null && !seenPlans.has(pln.source_plan_year)) {
				seenPlans.add(pln.source_plan_year);
				const suppNum = pln.supplement_changed ? pln.supplement_number : null;
				const baseLabel =
					suppNum !== null
						? formatPlanWithSupplementLabel(pln.source_plan_year, suppNum, locale)
						: fill(ov.sourcePlanPlanned, { planYear: pln.source_plan_year });
				sources.push({
					planYear: pln.source_plan_year,
					label: plannedCorrected ? fill(t.corrections.sourceCorrectedSuffix, { source: baseLabel }) : baseLabel,
					href: suppNum !== null ? supplementRoute(locale, pln.source_plan_year) : undefined,
					heldBackCount: plannedHeldBackCount,
					heldBackDetail:
						plannedHeldBackCount > 0
							? formatHeldBackDetail(
									pln.source_plan_year,
									plannedHeldBackCount,
									locale,
									plnDoc,
									plnDoc ? findDocumentHeldBack(caveats, plnDoc.sha256) : null,
								)
							: null,
					correctedCount: plnCorr.length,
					correctedDetail: null,
				});
			}

			if (hasCorrected) {
				const yearShown: Correction[] = [...actCorr, ...plnCorr];
				if (yearShown.length > 0) {
					navShownCorrectionsByYear.push({ year: yr.fiscal_year, corrections: yearShown });
				}
				const pushYearDocNotice = (
					doc: Document,
					corrections: readonly Correction[],
					unitLinks: readonly SummaryUnitLink[],
					unitNodes?: Iterable<Node>,
				) => {
					disclosureEntries.push({
						doc,
						corrections,
						year: yr.fiscal_year,
						unitLinks,
						unitNodes,
					});
					const notice = formatCompactCorrectionNotice(doc, corrections, locale, {
						prefixOverride: unitLinks.length > 0 ? t.corrections.ancestorPrefix : undefined,
						includeDocTotalCount: false,
						unitLinks,
						unitNodes,
					});
					if (!notice) return;
					correctionRows.push({
						year: yr.fiscal_year,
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
				if (actualCorrected && act && actDoc) {
					seenDocShas.add(actDoc.sha256);
					const bestPlanYear =
						act.source_kind === "accounts"
							? (navigable.find((f) => f.fiscal_year === yr.fiscal_year)?.best.plan_year ?? act.source_plan_year)
							: act.source_plan_year;
					const bestIndex = plansByYear.get(bestPlanYear)?.taskIndex ?? actSnap?.taskIndex ?? null;
					const units = resolveUnitNodesBySlugs(bestIndex, act.descendant_corrected_unit_slugs);
					const links =
						units.length > 0 && bestIndex
							? buildAncestorSummaryLinks(units, bestIndex, locale, yr.fiscal_year, "task", "default", {
									includeYearInAria: true,
								})
							: [];
					pushYearDocNotice(actDoc, actCorr, links, bestIndex?.unitNodeBySlug.values());
				}
				if (plannedCorrected && pln && plnDoc) {
					const combinedCorr =
						seenDocShas.has(plnDoc.sha256) && act && actDoc?.sha256 === plnDoc.sha256
							? [...actCorr, ...plnCorr]
							: plnCorr;
					const units = resolveUnitNodesBySlugs(plnSnap?.taskIndex, pln.descendant_corrected_unit_slugs);
					const fyEntry = navigable.find((f) => f.fiscal_year === yr.fiscal_year);
					const viewForPlanned: YearViewMode = fyEntry ? canonicalYearView(fyEntry, "plan", "subpage") : "default";
					const links =
						units.length > 0 && plnSnap?.taskIndex
							? buildAncestorSummaryLinks(units, plnSnap.taskIndex, locale, yr.fiscal_year, "task", viewForPlanned, {
									includeYearInAria: true,
								})
							: [];
					if (seenDocShas.has(plnDoc.sha256)) {
						disclosureEntries.push({
							doc: plnDoc,
							corrections: plnCorr,
							year: yr.fiscal_year,
							unitLinks: links,
							unitNodes: plnSnap?.taskIndex?.unitNodeBySlug.values(),
						});
						const existingIdx = correctionRows.findIndex(
							(r) => r.year === yr.fiscal_year && r.dataHref === dataDocumentRoute(locale, plnDoc.sha256),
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
							const mergedNotice = formatCompactCorrectionNotice(plnDoc, combinedCorr, locale, {
								prefixOverride: mergedLinks.length > 0 ? t.corrections.ancestorPrefix : undefined,
								includeDocTotalCount: false,
								unitLinks: mergedLinks,
								unitNodes: plnSnap?.taskIndex?.unitNodeBySlug.values(),
							});
							if (mergedNotice) {
								correctionRows[existingIdx] = {
									year: yr.fiscal_year,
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
						seenDocShas.add(plnDoc.sha256);
						pushYearDocNotice(plnDoc, plnCorr, links, plnSnap?.taskIndex?.unitNodeBySlug.values());
					}
				}
			}

			const heldBackDetails = sources.map((s) => s.heldBackDetail).filter((d): d is string => d !== null);
			const heldBackText = heldBackDetails.length > 0 ? heldBackDetails.join("; ") : null;
			const correctedDetails = sources.map((s) => s.correctedDetail ?? null).filter((d): d is string => d !== null);
			const correctedText = correctedDetails.length > 0 ? correctedDetails.join("; ") : null;

			const bestIncome = yr.best_income_eur;
			const bestResult = yr.best_result_eur;
			const bestIsActual = yr.best_basis === "actual";
			const bestForPerCapita = actualExpenses !== null ? actualExpenses : plannedExpenses;
			const bestPerCapitaIsPlanned = actualExpenses === null && plannedExpenses !== null;
			const bestPerCapitaHeldBack = actualExpenses !== null ? actualHeldBack : plannedHeldBack;
			const denom = resolvePopulationDenominator(population, yr.fiscal_year, yr.status);
			const pcAmount = computePerCapitaAmount(bestForPerCapita, denom, locale, false);
			// The column, the note and the CSV belong to a year with an expense, even one below the display limit.
			if (denom && bestForPerCapita !== null) {
				usedDenominators.push(denom);
			}
			const pcDateFormatted = denom ? formatDate(denom.referenceDate, locale) : null;
			const actualIsProvisional =
				yr.actual !== null && (yr.actual.figure_kind === "preliminary_result" || yr.actual.source_kind === "plan");
			const pcBasisWord = bestPerCapitaIsPlanned
				? t.ui.yearStatusPlanned
				: actualIsProvisional
					? t.ui.yearStatusActualProvisional
					: t.ui.yearStatusActual;

			const lt = yr.level_target;
			const yearHref = lt
				? lt.is_root_fallback
					? yearRoute(locale, lt.fiscal_year, "default")
					: lensRoute(locale, lt.fiscal_year, "task", meta.id === "root" ? undefined : meta.id, lt.view)
				: yearRoute(locale, yr.fiscal_year, "default");

			rows.push({
				year: yr.fiscal_year,
				isPlanning: false,
				href: yearHref,
				planningTag: null,
				actualExpenses,
				actualShort: actualExpenses !== null ? formatEuroShort(actualExpenses, locale) : null,
				actualExact: actualExpenses !== null ? formatEuroExact(actualExpenses, locale) : null,
				actualHeldBack,
				actualCorrected,
				actualIsProvisional,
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
				perCapitaAbsentLabel: !population
					? null
					: !denom
						? pc.noPopulationForYear
						: bestForPerCapita !== null && !pcAmount
							? formatPerCapitaBelowThreshold(locale)
							: null,
				hasCorrected,
				sources,
			});

			const diffPctCsv =
				diffVal !== null && !diffHeldBack && plannedExpenses !== null && plannedExpenses > 0
					? String(Math.round((diffVal / plannedExpenses) * 1000) / 10)
					: null;

			csvRows.push({
				year: yr.fiscal_year,
				actual: actualExpenses,
				planned: plannedExpenses,
				diffEur: diffVal,
				diffPct: diffPctCsv,
				sources: sources.map((s) => (s.heldBackDetail ? `${s.label} (${s.heldBackDetail})` : s.label)).join(" · "),
				extraValues: [
					...(hasAnyPlanning ? [null] : []),
					...(showIncomeAndResult ? [bestIncome, bestResult] : []),
					...(population
						? [
								computePerCapitaCsvEur(bestForPerCapita, denom),
								denom ? denom.residents : null,
								denom ? denom.referenceDate : null,
							]
						: []),
				],
			});

			const markParts: string[] = [];
			if (showIncomeAndResult && bestIncome !== null) {
				markParts.push(fill(tr.chartPointIncome, { amount: formatEuroShort(bestIncome, locale) }));
			}
			if (actualExpenses !== null) {
				markParts.push(
					fill(actualIsProvisional ? ov.chartPointProvisional : ov.chartPointActual, {
						amount: formatEuroShort(actualExpenses, locale),
					}),
				);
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

			slotByYear.set(yr.fiscal_year, {
				year: yr.fiscal_year,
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
				markAlt: `${yr.fiscal_year}: ${markParts.join(", ")}`,
			});
		} else {
			const planning = yr.planning;
			if (!planning || planning.expenses_eur === null) continue;
			const planningExpenses = planning.expenses_eur;
			const planningIncome = planning.income_eur;
			const planningResult = planning.result_eur;
			const planYear = planning.source_plan_year;
			const heldBackCount = planning.held_back_count;
			const planningHeldBack = heldBackCount > 0;
			const snap = plansByYear.get(planYear);
			const planDoc = resolveDocBySha(planning.source_sha256, planYear, "plan", plansByYear, accountsDocsByYear);
			const planningPoint = findCaveatSeriesPoint(seriesCaveat, yr.fiscal_year, "planning");
			const planningCorr = caveats ? (planningPoint?.total_changing_corrections ?? []) : planning.corrections;
			const planningCorrected = planningCorr.length > 0;

			if (planningCorrected && planDoc) {
				planningShownCorrections.push(...planningCorr);
				disclosureEntries.push({
					doc: planDoc,
					corrections: planningCorr,
					year: yr.fiscal_year,
					unitNodes: snap?.taskIndex?.unitNodeBySlug.values(),
				});
				const notice = formatCompactCorrectionNotice(planDoc, planningCorr, locale, {
					includeDocTotalCount: false,
					unitNodes: snap?.taskIndex?.unitNodeBySlug.values(),
				});
				if (notice) {
					correctionRows.push({
						year: yr.fiscal_year,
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
				heldBackCount > 0
					? formatHeldBackDetail(
							planYear,
							heldBackCount,
							locale,
							planDoc,
							planDoc ? findDocumentHeldBack(caveats, planDoc.sha256) : null,
						)
					: null;
			const correctedDetail = null;
			const basePlanningLabel = fill(ov.sourcePlanPlanning, { planYear });
			const sources: OverviewSourceEntry[] = [
				{
					planYear,
					label: planningCorrected
						? fill(t.corrections.sourceCorrectedSuffix, { source: basePlanningLabel })
						: basePlanningLabel,
					heldBackCount,
					heldBackDetail,
					correctedCount: planningCorr.length,
					correctedDetail,
				},
			];

			const denom = resolvePopulationDenominator(population, yr.fiscal_year, "planning");
			const pcAmount = computePerCapitaAmount(planningExpenses, denom, locale, false);
			if (denom && planningExpenses !== null) {
				usedDenominators.push(denom);
				if (pcAmount !== null) newestPlanningPopDenom = denom;
			}
			const pcDateFormatted = denom ? formatDate(denom.referenceDate, locale) : null;

			rows.push({
				year: yr.fiscal_year,
				isPlanning: true,
				href: undefined,
				planningTag: tr.planningRowTag,
				actualExpenses: null,
				actualShort: null,
				actualExact: null,
				actualHeldBack: false,
				actualCorrected: false,
				actualIsProvisional: false,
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
				perCapitaAbsentLabel: !population
					? null
					: !denom
						? pc.noPopulationForYear
						: planningExpenses !== null && !pcAmount
							? formatPerCapitaBelowThreshold(locale)
							: null,
				hasCorrected: planningCorrected,
				sources,
			});

			csvRows.push({
				year: yr.fiscal_year,
				actual: null,
				planned: null,
				diffEur: null,
				diffPct: null,
				sources: sources.map((s) => (s.heldBackDetail ? `${s.label} (${s.heldBackDetail})` : s.label)).join(" · "),
				extraValues: [
					planningExpenses,
					...(showIncomeAndResult ? [planningIncome, planningResult] : []),
					...(population
						? [
								computePerCapitaCsvEur(planningExpenses, denom),
								denom ? denom.residents : null,
								denom ? denom.referenceDate : null,
							]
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

			slotByYear.set(yr.fiscal_year, {
				year: yr.fiscal_year,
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
				markAlt: `${yr.fiscal_year}: ${markParts.join(", ")}`,
			});
		}
	}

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

	const newestActualDenom = nodeSeries.newest_actual
		? resolvePopulationDenominator(population, nodeSeries.newest_actual.fiscal_year, "actual")
		: null;
	const newestActualPc = nodeSeries.newest_actual
		? computePerCapitaAmount(nodeSeries.newest_actual.amount_eur, newestActualDenom, locale, false)
		: null;
	if (newestActualDenom && newestActualPc) {
		usedDenominators.push(newestActualDenom);
	}
	const newestActualRow = nodeSeries.newest_actual
		? rows.find((r) => r.year === nodeSeries.newest_actual?.fiscal_year)
		: undefined;
	const newestActual: TrendLeadFigure | null = nodeSeries.newest_actual
		? {
				year: nodeSeries.newest_actual.fiscal_year,
				amountShort: formatEuroShort(nodeSeries.newest_actual.amount_eur, locale),
				amountExact: formatEuroExact(nodeSeries.newest_actual.amount_eur, locale),
				perCapita: newestActualPc,
				heldBack: nodeSeries.newest_actual.held_back,
				heldBackAlt: ov.heldBackShortAlt,
				isProvisional: newestActualRow?.actualIsProvisional ?? meta.kind !== "root",
				corrected: nodeSeries.newest_actual.corrected,
				correctedAlt: t.corrections.markAlt,
			}
		: null;
	const newestPlanDenom = nodeSeries.newest_plan
		? resolvePopulationDenominator(population, nodeSeries.newest_plan.fiscal_year, "plan")
		: null;
	const newestPlanPc = nodeSeries.newest_plan
		? computePerCapitaAmount(nodeSeries.newest_plan.amount_eur, newestPlanDenom, locale, false)
		: null;
	if (newestPlanDenom && newestPlanPc) {
		usedDenominators.push(newestPlanDenom);
	}
	const newestPlan: TrendLeadFigure | null = nodeSeries.newest_plan
		? {
				year: nodeSeries.newest_plan.fiscal_year,
				amountShort: formatEuroShort(nodeSeries.newest_plan.amount_eur, locale),
				amountExact: formatEuroExact(nodeSeries.newest_plan.amount_eur, locale),
				perCapita: newestPlanPc,
				heldBack: nodeSeries.newest_plan.held_back,
				heldBackAlt: ov.heldBackShortAlt,
				corrected: nodeSeries.newest_plan.corrected,
				correctedAlt: t.corrections.markAlt,
			}
		: null;

	const rowsNewestFirst = [...rows].reverse();
	const firstNavigableRow = rowsNewestFirst.find((r) => !r.isPlanning && r.href);
	const newestLevelYear = firstNavigableRow?.year ?? navigable[0]?.fiscal_year ?? nodeSeries.newest_plan_year;
	const newestLevelHref = firstNavigableRow?.href ?? yearRoute(locale, newestLevelYear, "default");

	const parts: TrendPartItem[] = nodeSeries.parts.map((part) => {
		const spark = computeSparklineGeometry(
			part.sparkline_points.map((p) => p.amount_eur),
			part.sparkline_points.map((p) => ({ fiscalYear: p.fiscal_year, role: p.is_actual ? "actual" : "plan" })),
		);
		const pointTexts = part.sparkline_points.map((p) => {
			if (p.amount_eur === null) {
				return fill(tr.sparkMissing, { year: p.fiscal_year, notReported: t.lensView.notReported });
			}
			const isProv = p.figure_kind !== undefined ? isPreliminaryFigureKind(p.figure_kind) : p.is_actual;
			const tpl = !p.is_actual ? tr.sparkPointPlanned : isProv ? tr.sparkPointProvisional : tr.sparkPointActual;
			return fill(tpl, { year: p.fiscal_year, amount: formatEuroShort(p.amount_eur, locale) });
		});

		const newestActualProvisional = part.newest_actual
			? part.newest_actual.figure_kind !== undefined
				? isPreliminaryFigureKind(part.newest_actual.figure_kind)
				: true
			: false;
		const partDisp = displayNodeLabel(part, locale, null, areasEn);
		return {
			id: part.id,
			label: partDisp.baseLabel ?? partDisp.label,
			labelLang: partDisp.baseLabel ? partDisp.baseLabelLang : partDisp.labelLang,
			printedLabel: partDisp.note,
			printedLabelLang: partDisp.noteLang,
			href: trendRoute(locale, part.id),
			colorSlot: resolveNodeColorSlot(part.id, part.newest_plan_year, plansByYear),
			actualLabel: part.newest_actual
				? fill(newestActualProvisional ? tr.partProvisionalLabel : tr.partActualLabel, {
						year: part.newest_actual.fiscal_year,
					})
				: null,
			actualShort: part.newest_actual ? formatEuroShort(part.newest_actual.amount_eur, locale) : null,
			actualExact: part.newest_actual ? formatEuroExact(part.newest_actual.amount_eur, locale) : null,
			actualHeldBack: part.newest_actual?.held_back ?? false,
			plannedLabel: part.newest_plan ? fill(tr.partPlannedLabel, { year: part.newest_plan.fiscal_year }) : null,
			plannedShort: part.newest_plan ? formatEuroShort(part.newest_plan.amount_eur, locale) : null,
			plannedExact: part.newest_plan ? formatEuroExact(part.newest_plan.amount_eur, locale) : null,
			plannedHeldBack: part.newest_plan?.held_back ?? false,
			notReportedLabel: t.lensView.notReported,
			heldBackShortAlt: ov.heldBackShortAlt,
			sparkPaths: spark.paths,
			sparkPoints: spark.points,
			sparkAlt: fill(tr.sparkAlt, { points: pointTexts.join(", ") }),
		};
	});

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
			.map((p) => {
				if (supplementedResultPlanYears.has(p.plan_year)) {
					const latestSupp = getLatestSupplement(p.supplements);
					if (latestSupp) {
						return formatPlanWithSupplementLabel(p.plan_year, latestSupp.number, locale);
					}
				}
				return fill(ov.sourceLinePlan, { planYear: p.plan_year });
			}),
		...sourceAccountsNames,
	];

	const planningSummarySentence = showIncomeAndResult
		? buildPlanningDeficitSummary(
				nodeSeries.planning_trajectory.map((pt) => ({ year: pt.fiscal_year, result: pt.result_eur })),
				locale,
			)
		: null;

	const newestYearNote = formatNewestYearNote(nodeSeries.newest_year_status, locale);

	const allShownCorrections: Correction[] = [
		...navShownCorrectionsByYear.sort((a, b) => b.year - a.year).flatMap((entry) => entry.corrections),
		...planningShownCorrections,
	];

	const actualRows = rows.filter((r) => r.actualExpenses !== null);
	const provisionalActualCount = actualRows.filter((r) => r.actualIsProvisional).length;
	const hasAnyProvisionalActual = provisionalActualCount > 0;
	const allActualProvisional = actualRows.length > 0 && provisionalActualCount === actualRows.length;
	const actualLegendLabel = allActualProvisional
		? t.chartTextures.provisional
		: hasAnyProvisionalActual
			? t.chartTextures.actualMixed
			: t.chartTextures.actual;
	const actualColHeader = allActualProvisional
		? ov.tableColProvisional
		: hasAnyProvisionalActual
			? ov.tableColActualMixed
			: ov.tableColActual;

	const correctedYears = [...new Set(disclosureEntries.map((e) => e.year))].sort((a, b) => a - b);
	disclosureEntries.sort((a, b) => a.year - b.year);
	const correctionDisclosure = buildFoldableCorrectionDisclosure({
		entries: disclosureEntries,
		caveats,
		anyShortFormChanged: false,
		locale,
		summaryOverride:
			correctedYears.length > 0
				? fill(t.corrections.foldYearsSummary, { years: correctedYears.join(", ") })
				: undefined,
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
		hasAnyHeldBack: rows.some((row) => row.hasHeldBack),
		actualLegendLabel,
		actualColHeader,
		hasAnyProvisionalActual,
		hasPerCapita,
		perCapitaNote,
		planningPopLegend,
		hasAnyCorrected: rows.some((row) => row.hasCorrected),
		correctionRows,
		correctionDisclosure,
		correctionGlossaryIds: collectCorrectionGlossaryIds(allShownCorrections),
		slots,
		chartAltSentence,
		rows,
		parts,
		partsAreUnits: parts.length === 0 && nodeSeries.has_unit_children,
		sourcePlanNames,
		csvHref: tableCsvDataHref(csvText),
		csvFileName: trendYearsCsvFileName(locale, meta.id),
	};
}

// Per-build cache keyed by (apiDir, ars, releaseLabel) so all static pages share one load of plan snapshots.
const planSnapshotCache = new Map<string, Promise<Map<number, PlanSnapshot>>>();
const accountsDocCache = new Map<string, Promise<Map<number, Document>>>();

/** Load and cache annual accounts documents for every released accounts year in `budget`. */
export function loadAccountsDocuments(ars: string, budget: Budget): Promise<Map<number, Document>> {
	const cacheKey = `${resolveApiDir()}::${ars}::${budget.release.label}`;
	const cached = accountsDocCache.get(cacheKey);
	if (cached) return cached;

	const promise = (async () => {
		const map = new Map<number, Document>();
		const years = (budget.years ?? []).filter((y) => y.accounts != null).map((y) => y.fiscal_year);
		await Promise.all(
			years.map(async (fy) => {
				const acc = await getAccounts(ars, fy);
				map.set(fy, acc.document);
			}),
		);
		return map;
	})();

	accountsDocCache.set(cacheKey, promise);
	return promise;
}

/** Load and cache plan snapshots (columns, document, supplements, task lens index) for every released plan in `budget`. */
export function loadPlanSnapshots(ars: string, budget: Budget): Promise<Map<number, PlanSnapshot>> {
	const cacheKey = `${resolveApiDir()}::${ars}::${budget.release.label}`;
	const cached = planSnapshotCache.get(cacheKey);
	if (cached) return cached;

	const promise = (async () => {
		const map = new Map<number, PlanSnapshot>();
		await Promise.all(
			budget.plans.map(async (summary) => {
				const plan = await getPlan(ars, summary.plan_year);
				const taskTree = plan.lenses.includes("task") ? await getLens(ars, summary.plan_year, "task") : null;
				map.set(summary.plan_year, {
					planYear: summary.plan_year,
					columns: plan.columns,
					heldBack: plan.document.held_back,
					document: plan.document,
					supplements: plan.supplements,
					taskIndex: taskTree ? indexLensTree(taskTree) : null,
				});
			}),
		);
		return map;
	})();

	planSnapshotCache.set(cacheKey, promise);
	return promise;
}
