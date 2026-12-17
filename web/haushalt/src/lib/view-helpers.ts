// Presentation helpers shared by Astro views and CSV endpoints: prepare props
// for LevelExplorer, format page ranges, build column headers and breadcrumb
// trails. Pure transformation only; touches no filesystem or network.

import type { ExplorerRow, ExplorerSegment, OuterRingProps, PeriodColumn } from "../components/LevelExplorer.svelte";
import type { FigureMode } from "../copy/explain-de.ts";
import { copy } from "../copy/index.ts";

export interface TrailStep {
	label: string;
	labelLang?: string;
	href: string;
}

export interface TermNoteItem {
	id: string;
	term: string;
	definition: string;
	href: string;
}

import { type Locale, localeInfo } from "../i18n/locales.ts";
import {
	type GlossaryTermId,
	glossaryAnchor,
	lensRoute,
	overviewYearsCsvFileName,
	routes,
	tableCsvDataHref,
	unitRoute,
	type YearViewMode,
	yearRoute,
} from "../i18n/routes.ts";
import type { Budget, Column, FiscalYear, LensId, Node, NodeRef, Role, Table } from "./api/index.ts";
import {
	type ColumnRef,
	type CsvHeaders,
	computeOuterRingContext,
	computeSparklineGeometry,
	getColumnExpenses,
	getColumnFigure,
	getNavigableYears,
	groupLevelChildren,
	hasChildren,
	type LensIndex,
	MAX_INDIVIDUAL_SEGMENTS,
	type OverviewYearCsvRow,
	serializeOverviewYearsCsv,
} from "./budget.ts";
import {
	formatEuroExact,
	formatEuroShort,
	formatShare,
	formatShareRounded,
	formatSignedChange,
	formatSignedChangeExact,
	formatSignedShareRounded,
} from "./format.ts";
import { fill } from "./text.ts";

/** Map a budget column role to its corresponding glossary term id. */
export function roleToGlossaryId(role: Role): GlossaryTermId {
	switch (role) {
		case "actual":
			return "ist-ergebnis";
		case "previous_plan":
		case "plan":
			return "ansatz";
		case "planning":
			return "finanzplanung";
		case "commitment":
			return "verpflichtungsermaechtigung";
	}
}

/** Collect unique glossary term ids for a list of column roles, preserving first-seen order. */
export function collectRoleGlossaryIds(roles: readonly Role[]): GlossaryTermId[] {
	const seen = new Set<GlossaryTermId>();
	const ids: GlossaryTermId[] = [];
	for (const role of roles) {
		const id = roleToGlossaryId(role);
		if (!seen.has(id)) {
			seen.add(id);
			ids.push(id);
		}
	}
	return ids;
}

/** Resolve glossary term ids into pre-formatted TermNoteItems (one sentence + glossary anchor link). */
export function buildTermNotes(ids: readonly GlossaryTermId[], locale: Locale): TermNoteItem[] {
	const entries = new Map(copy[locale].pages.glossary.terms.map((entry) => [entry.id, entry]));
	const seen = new Set<GlossaryTermId>();
	const items: TermNoteItem[] = [];
	for (const id of ids) {
		if (seen.has(id)) continue;
		seen.add(id);
		const entry = entries.get(id);
		if (!entry) continue;
		items.push({
			id: entry.id,
			term: entry.term,
			definition: entry.definition,
			href: glossaryAnchor(locale, entry.id),
		});
	}
	return items;
}

/** Format a list of PDF page numbers into a concise locale string. */
export function formatPages(pages: readonly number[], locale: Locale): string {
	const t = copy[locale];
	const unique = [...new Set(pages)].sort((a, b) => a - b);
	if (unique.length === 0) return "";
	if (unique.length === 1) {
		return fill(t.source.pagesSingle, { page: unique[0] });
	}
	const isContiguous = unique.every((page, idx) => idx === 0 || page === unique[idx - 1] + 1);
	if (isContiguous) {
		return fill(t.source.pagesRange, { from: unique[0], to: unique[unique.length - 1] });
	}
	return fill(t.source.pagesList, { pages: unique.join(", ") });
}

/** Format a table column header string for CSV export. */
export function formatColumnHeading(col: Column, locale: Locale): string {
	const roleLabel = copy[locale].roles[col.role];
	return col.fiscal_year === null ? roleLabel : `${roleLabel} ${col.fiscal_year}`;
}

/** Build localized CSV headers for a budget table. */
export function buildCsvHeaders(table: Table, locale: Locale): CsvHeaders {
	const t = copy[locale];
	return {
		row: t.unitView.tableRowHeader,
		item: t.unitView.tableItemHeader,
		groups: t.unitView.tableGroupsHeader,
		label: t.unitView.tableLabelHeader,
		page: t.unitView.tablePageHeader,
		columns: table.columns.map((col) => formatColumnHeading(col, locale)),
	};
}

/** Build breadcrumb TrailSteps for a lens node page: Start (/) -> Year (/{year}/) -> [By department ->] nodes. */
export function buildLensTrail(
	trailNodes: readonly Node[],
	locale: Locale,
	fiscalYear: number,
	lens: LensId,
	view: YearViewMode = "default",
): TrailStep[] {
	const t = copy[locale];
	const dataLang = locale === "de" ? undefined : "de";
	const steps: TrailStep[] = [
		{
			label: t.nav.home,
			href: routes.home[locale],
		},
		{
			label: String(fiscalYear),
			href: yearRoute(locale, fiscalYear, view),
		},
	];
	if (lens === "department") {
		steps.push({
			label: t.lenses.department.name,
			href: lensRoute(locale, fiscalYear, "department", undefined, view),
		});
	}
	for (const node of trailNodes) {
		if (node.kind === "root") continue;
		steps.push({
			label: node.label,
			labelLang: dataLang,
			href: lensRoute(locale, fiscalYear, lens, node.id, view),
		});
	}
	return steps;
}

/** Build breadcrumb TrailSteps for one lens trail on a unit detail page: Start (/) -> Year -> [By department ->] path -> unit. */
export function buildUnitTrail(
	trailRefs: readonly NodeRef[],
	index: LensIndex,
	locale: Locale,
	fiscalYear: number,
	lens: LensId,
	unitSlug: string,
	view: YearViewMode = "default",
): TrailStep[] {
	const t = copy[locale];
	const dataLang = locale === "de" ? undefined : "de";
	const steps: TrailStep[] = [
		{
			label: t.nav.home,
			href: routes.home[locale],
		},
		{
			label: String(fiscalYear),
			href: yearRoute(locale, fiscalYear, view),
		},
	];
	if (lens === "department") {
		steps.push({
			label: t.lenses.department.name,
			href: lensRoute(locale, fiscalYear, "department", undefined, view),
		});
	}
	for (let idx = 0; idx < trailRefs.length; idx++) {
		const step = trailRefs[idx];
		if (step.kind === "root") continue;
		const isLast = idx === trailRefs.length - 1;
		if (isLast) {
			steps.push({
				label: step.label,
				labelLang: dataLang,
				href: unitRoute(locale, fiscalYear, unitSlug, view),
			});
		} else {
			const href = hasChildren(index, step.id)
				? lensRoute(locale, fiscalYear, lens, step.id, view)
				: lensRoute(locale, fiscalYear, lens, undefined, view);
			steps.push({
				label: step.label,
				labelLang: dataLang,
				href,
			});
		}
	}
	return steps;
}

export interface PreparedLevelExplorer {
	rows: ExplorerRow[];
	segments: ExplorerSegment[];
	outerRing: OuterRingProps | null;
	otherNote: string | undefined;
	centreAmountShort: string;
	centreAmountExact: string;
	centreLabel: string;
	centreLabelLang: string | undefined;
	periodColumns: PeriodColumn[];
	defaultFromIdx: number;
	defaultToIdx: number;
	changeCaption: string;
	periodDataJson: string;
	sumSummaryPrefix: string;
	sumSummaryAmount: string;
	sumSummaryDetail: string;
}

/** Build all pre-formatted props for LevelExplorer from a lens node, its children, and the active view column. */
export function prepareLevelExplorer(
	index: LensIndex,
	node: Node,
	locale: Locale,
	fiscalYear: number,
	lens: LensId,
	col: ColumnRef,
	view: YearViewMode = "default",
	isActual = false,
): PreparedLevelExplorer {
	const t = copy[locale];
	const mode: FigureMode = isActual ? "actual" : "planned";
	const dataLang = locale === "de" ? undefined : "de";
	const children = index.childrenByParent.get(node.id) ?? [];
	const rootExpenses = getColumnExpenses(index.root, col);
	const nodeExpenses = getColumnExpenses(node, col);
	const isRoot = node.kind === "root";

	// Normalize row and segment shares to the sum of listed children so the
	// printed percentages always add up to 100% and match the ring arcs.
	const grouped = groupLevelChildren(children, index, locale, fiscalYear, lens, t.explorer.otherSegment, col, view);
	const otherCount = Math.max(0, grouped.rows.length - MAX_INDIVIDUAL_SEGMENTS);

	const rows: ExplorerRow[] = grouped.rows.map((item) => {
		const wholeShare = !isRoot && rootExpenses > 0 ? Math.max(0, item.expenses) / rootExpenses : null;
		const subParts: string[] = [];
		if (wholeShare !== null) {
			subParts.push(fill(t.explorer.shareOfWholeSub, { share: formatShare(wholeShare, locale) }));
		}
		if (item.colorSlot === "other") {
			subParts.push(t.explorer.otherRowTag);
		}
		// A unit without a figure in this column has no expenses to show: saying "0 €"
		// would put a number where the document prints none.
		const colFigure = getColumnFigure(item.node.figures, col);
		const reported = colFigure !== undefined && colFigure.expenses !== null;
		return {
			id: item.node.id,
			label: item.node.label,
			labelLang: dataLang,
			amountShort: reported ? formatEuroShort(item.expenses, locale) : t.lensView.notReported,
			amountExact: reported ? formatEuroExact(item.expenses, locale) : t.lensView.notReported,
			shareLabel: reported ? formatShare(item.share, locale) : "–",
			share: item.share,
			colorSlot: item.colorSlot,
			segmentKey: item.segmentKey,
			href: item.href,
			subLabel: subParts.length > 0 ? subParts.join(" · ") : undefined,
		};
	});

	// Determine the plan's fiscal-year columns in printed order and the default period:
	// - actual view: from the view's column to the newest column of the same plan;
	// - planned view: stays as previous_plan -> plan.
	const firstFigures =
		node.figures.length > 0 ? node.figures : (grouped.segments.find((s) => s.figures.length > 0)?.figures ?? []);
	const periodColumns: PeriodColumn[] = firstFigures.map((fig) => ({
		fiscalYear: fig.fiscal_year,
		role: fig.role,
		heading: `${t.columnRolePrefix[fig.role]} ${fig.fiscal_year}`,
		isActual: fig.role === "actual",
	}));

	let defaultFromIdx: number;
	let defaultToIdx: number;
	if (isActual) {
		const viewColIdx = periodColumns.findIndex((c) => c.fiscalYear === col.fiscalYear && c.role === col.role);
		defaultFromIdx = Math.max(viewColIdx, 0);
		defaultToIdx = Math.max(defaultFromIdx, periodColumns.length - 1);
	} else {
		const planColIdx = periodColumns.findIndex((c) => c.role === "plan");
		const prevColIdx = periodColumns.findIndex((c) => c.role === "previous_plan");
		defaultToIdx = planColIdx >= 0 ? planColIdx : Math.max(0, periodColumns.length - 1);
		defaultFromIdx = prevColIdx >= 0 && prevColIdx <= defaultToIdx ? prevColIdx : Math.max(0, defaultToIdx - 1);
	}

	const defaultPeriodCols = periodColumns.slice(defaultFromIdx, defaultToIdx + 1);
	const fromCol = periodColumns[defaultFromIdx];
	const toCol = periodColumns[defaultToIdx];

	const periodRowsPayload: { key: string; values: (number | null)[] }[] = [];

	const segments: ExplorerSegment[] = grouped.segments.map((seg) => {
		const yearValues = periodColumns.map((pCol) => {
			const match = seg.figures.find((fig) => fig.fiscal_year === pCol.fiscalYear && fig.role === pCol.role);
			return {
				fiscalYear: pCol.fiscalYear,
				role: pCol.role,
				value: match?.expenses ?? null,
			};
		});
		const allValues = yearValues.map((yv) => yv.value);
		const label = seg.isOther
			? fill(t.explorer.otherSegmentWithCount, { label: seg.label, count: otherCount })
			: seg.label;
		periodRowsPayload.push({ key: seg.key, values: allValues });

		const fromExpenses = allValues[defaultFromIdx] ?? null;
		const toExpenses = allValues[defaultToIdx] ?? null;
		const change = fromExpenses !== null && toExpenses !== null ? toExpenses - fromExpenses : null;
		let deltaLabel: string | undefined;
		if (change !== null && fromExpenses !== null && fromExpenses > 0) {
			deltaLabel = formatSignedShareRounded(change / fromExpenses, locale);
		}

		const periodSliceValues = allValues.slice(defaultFromIdx, defaultToIdx + 1);
		const spark = computeSparklineGeometry(periodSliceValues, defaultPeriodCols);
		const pointDescriptions = defaultPeriodCols.map((pCol, idx) => {
			const val = periodSliceValues[idx] ?? null;
			return val !== null
				? fill(t.explorer.sparkPoint, { col: pCol.heading, amount: formatEuroShort(val, locale) })
				: fill(t.explorer.sparkMissing, { col: pCol.heading, notReported: t.lensView.notReported });
		});
		const sparkAlt = fill(t.explorer.sparkRowAlt, { points: pointDescriptions.join(", ") });

		return {
			key: seg.key,
			label,
			labelLang: seg.isOther ? undefined : dataLang,
			isOther: seg.isOther,
			amountShort: formatEuroShort(seg.expenses, locale),
			amountExact: formatEuroExact(seg.expenses, locale),
			shareLabel: formatShare(seg.share, locale),
			shareDirectLabel: formatShareRounded(seg.share, locale),
			share: seg.share,
			value: seg.expenses,
			colorSlot: seg.colorSlot,
			href: seg.href,
			yearValues,
			deltaLabel,
			fromAmountShort: fromExpenses !== null ? formatEuroShort(fromExpenses, locale) : undefined,
			fromAmountExact: fromExpenses !== null ? formatEuroExact(fromExpenses, locale) : undefined,
			toAmountShort: toExpenses !== null ? formatEuroShort(toExpenses, locale) : undefined,
			toAmountExact: toExpenses !== null ? formatEuroExact(toExpenses, locale) : undefined,
			changeShort: change !== null ? formatSignedChange(change, locale) : undefined,
			changeExact: change !== null ? formatSignedChangeExact(change, locale) : undefined,
			change,
			sparkPaths: spark.paths,
			sparkPoints: spark.points,
			sparkAlt,
		};
	});

	const otherSeg = grouped.segments.find((s) => s.isOther);
	const otherNote =
		otherSeg && otherCount > 0
			? fill(t.explorer.otherRingNote, {
					label: t.explorer.otherSegment,
					count: otherCount,
					share: formatShare(otherSeg.share, locale),
				})
			: undefined;

	const outerCtx = computeOuterRingContext(index, node.id, col);
	const outerRing: OuterRingProps | null = outerCtx
		? {
				slices: outerCtx.slices,
				highlight: outerCtx.highlight,
				colorSlot: outerCtx.colorSlot,
				nodeName: node.label,
				nodeNameLang: dataLang,
				shareNoteAfter: fill(t.explorer.outerRingNote, {
					share: formatShare(outerCtx.shareOfWhole, locale),
				}),
			}
		: null;

	const changeCaption = fill(t.explorer.changeCaption, {
		from: fromCol?.heading ?? String(fiscalYear - 1),
		to: toCol?.heading ?? String(fiscalYear),
	});

	const periodDataJson = JSON.stringify({
		intlLocale: localeInfo[locale].intlLocale,
		units: t.format,
		fromIdx: defaultFromIdx,
		toIdx: defaultToIdx,
		columns: periodColumns,
		rows: periodRowsPayload,
		text: {
			captionTemplate: t.explorer.changeCaption,
			noFigure: t.explorer.changeNone,
			notReported: t.lensView.notReported,
			sparkTemplate: t.explorer.sparkRowAlt,
			sparkPointTemplate: t.explorer.sparkPoint,
			sparkMissingTemplate: t.explorer.sparkMissing,
		},
	});

	const levelTotal = grouped.totalExpenses;
	const exactAmount = formatEuroExact(levelTotal, locale);
	const shortAmount = formatEuroShort(levelTotal, locale);
	const diff = nodeExpenses - levelTotal;
	const sumSummaryDetail =
		nodeExpenses > 0 && diff !== 0
			? fill(diff > 0 ? t.explorer.sumDetailUndistributed : t.explorer.sumDetailMismatch, {
					rowsExact: exactAmount,
					nodeExact: formatEuroExact(nodeExpenses, locale),
					diffExact: formatEuroExact(Math.abs(diff), locale),
				})
			: fill(t.explorer.sumDetail, { exactAmount });

	return {
		rows,
		segments,
		outerRing,
		otherNote,
		centreAmountShort: shortAmount,
		centreAmountExact: exactAmount,
		centreLabel: isRoot ? fill(t.explorer.ringRootLabel[mode], { year: fiscalYear }) : node.label,
		centreLabelLang: isRoot ? undefined : dataLang,
		periodColumns,
		defaultFromIdx,
		defaultToIdx,
		changeCaption,
		periodDataJson,
		sumSummaryPrefix: t.explorer.sumPrefix,
		sumSummaryAmount: shortAmount,
		sumSummaryDetail,
	};
}

/** Threshold above which overview table rows after the newest four collapse into closed decade <details>. */
export const OVERVIEW_TABLE_FOLD_THRESHOLD = 8;
export const OVERVIEW_TABLE_OPEN_COUNT = 4;
/** Minimum number of navigable years required to render the overview chart <figure>. */
export const OVERVIEW_CHART_MIN_YEARS = 3;

export interface OverviewChartSlot {
	year: number;
	present: boolean;
	actualExpenses: number | null;
	actualShort: string | null;
	plannedExpenses: number | null;
	plannedShort: string | null;
	hasHeldBack: boolean;
	heldBackText: string | null;
	markAlt: string;
}

export interface OverviewSourceEntry {
	planYear: number;
	label: string;
	heldBackCount: number;
	heldBackDetail: string | null;
}

export interface OverviewYearTableRow {
	year: number;
	href: string;
	status: "actual" | "plan";
	actualShort: string | null;
	actualExact: string | null;
	actualHeldBack: boolean;
	plannedShort: string | null;
	plannedExact: string | null;
	plannedHeldBack: boolean;
	diffShort: string | null;
	diffExact: string | null;
	diffPct: string | null;
	diffHeldBack: boolean;
	hasHeldBack: boolean;
	sources: OverviewSourceEntry[];
}

export interface OverviewDecadeGroup {
	decade: number;
	summary: string;
	caption: string;
	rows: OverviewYearTableRow[];
}

export interface PreparedOverviewYears {
	showChart: boolean;
	hasAnyHeldBack: boolean;
	slots: OverviewChartSlot[];
	chartAltSentence: string;
	allRows: OverviewYearTableRow[];
	openRows: OverviewYearTableRow[];
	decadeGroups: OverviewDecadeGroup[];
	csvHref: string;
	csvFileName: string;
	sourcePlanNames: string[];
	heldBackByPlanYear: Map<number, number>;
}

/** Format the held-back count description for one plan document. */
export function formatHeldBackDetail(planYear: number, count: number, locale: Locale): string {
	const t = copy[locale].overview;
	return count === 1 ? fill(t.heldBackDetailOne, { planYear }) : fill(t.heldBackDetailMany, { planYear, count });
}

/**
 * Prepare all pre-formatted view models for the `/` overview page's years
 * chart, years table (with decade folding above 8 years), held-back flags,
 * source plan list, and RFC 4180 CSV download.
 */
export function prepareOverviewYears(budget: Budget, locale: Locale): PreparedOverviewYears {
	const t = copy[locale];
	const ov = t.overview;
	const navigable = getNavigableYears(budget);
	const heldBackByPlanYear = new Map<number, number>(
		budget.plans.map((plan) => [plan.plan_year, plan.document.held_back]),
	);

	const heldBackCountFor = (planYear: number): number => heldBackByPlanYear.get(planYear) ?? 0;

	const buildRowAndSlotData = (fy: FiscalYear) => {
		const isActual = fy.status === "actual";
		const actualVal = isActual ? fy.best.totals.expenses : null;
		const plannedVal = fy.planned ? fy.planned.totals.expenses : null;
		const actualPlanYear = isActual ? fy.best.plan_year : null;
		const plannedPlanYear = fy.planned ? fy.planned.plan_year : null;

		const actualHeldBackCount = actualPlanYear !== null ? heldBackCountFor(actualPlanYear) : 0;
		const plannedHeldBackCount = plannedPlanYear !== null ? heldBackCountFor(plannedPlanYear) : 0;
		const actualHeldBack = actualHeldBackCount > 0;
		const plannedHeldBack = plannedHeldBackCount > 0;
		const hasHeldBack = actualHeldBack || plannedHeldBack;

		const diffVal = actualVal !== null && plannedVal !== null ? actualVal - plannedVal : null;
		const diffHeldBack = diffVal !== null && hasHeldBack;
		// Req 5: a difference with a held-back side carries the mark and NO per cent.
		const diffPct =
			diffVal !== null && !diffHeldBack && plannedVal !== null && plannedVal > 0
				? formatSignedShareRounded(diffVal / plannedVal, locale)
				: null;

		const sources: OverviewSourceEntry[] = [];
		const seenPlanYears = new Set<number>();
		if (actualPlanYear !== null) {
			seenPlanYears.add(actualPlanYear);
			sources.push({
				planYear: actualPlanYear,
				label: fill(ov.sourcePlanActual, { planYear: actualPlanYear }),
				heldBackCount: actualHeldBackCount,
				heldBackDetail:
					actualHeldBackCount > 0 ? formatHeldBackDetail(actualPlanYear, actualHeldBackCount, locale) : null,
			});
		}
		if (plannedPlanYear !== null && !seenPlanYears.has(plannedPlanYear)) {
			seenPlanYears.add(plannedPlanYear);
			sources.push({
				planYear: plannedPlanYear,
				label: fill(ov.sourcePlanPlanned, { planYear: plannedPlanYear }),
				heldBackCount: plannedHeldBackCount,
				heldBackDetail:
					plannedHeldBackCount > 0 ? formatHeldBackDetail(plannedPlanYear, plannedHeldBackCount, locale) : null,
			});
		}

		const heldBackDetails = sources.map((s) => s.heldBackDetail).filter((d): d is string => d !== null);
		const heldBackText = heldBackDetails.length > 0 ? heldBackDetails.join("; ") : null;

		const row: OverviewYearTableRow = {
			year: fy.fiscal_year,
			href: yearRoute(locale, fy.fiscal_year, "default"),
			status: isActual ? "actual" : "plan",
			actualShort: actualVal !== null ? formatEuroShort(actualVal, locale) : null,
			actualExact: actualVal !== null ? formatEuroExact(actualVal, locale) : null,
			actualHeldBack,
			plannedShort: plannedVal !== null ? formatEuroShort(plannedVal, locale) : null,
			plannedExact: plannedVal !== null ? formatEuroExact(plannedVal, locale) : null,
			plannedHeldBack,
			diffShort: diffVal !== null ? formatSignedChange(diffVal, locale) : null,
			diffExact: diffVal !== null ? formatSignedChangeExact(diffVal, locale) : null,
			diffPct,
			diffHeldBack,
			hasHeldBack,
			sources,
		};

		const csvRow: OverviewYearCsvRow = {
			year: fy.fiscal_year,
			actual: actualVal,
			planned: plannedVal,
			diffEur: diffVal,
			diffPct,
			sources: sources.map((s) => (s.heldBackDetail ? `${s.label} (${s.heldBackDetail})` : s.label)).join(" · "),
		};

		const markParts: string[] = [];
		if (actualVal !== null) {
			markParts.push(fill(ov.chartPointActual, { amount: formatEuroShort(actualVal, locale) }));
		}
		if (plannedVal !== null) {
			markParts.push(fill(ov.chartPointPlanned, { amount: formatEuroShort(plannedVal, locale) }));
		}
		if (heldBackText) {
			markParts.push(`${ov.heldBackShortAlt} (${heldBackText})`);
		}

		const slot: OverviewChartSlot = {
			year: fy.fiscal_year,
			present: true,
			actualExpenses: actualVal,
			actualShort: actualVal !== null ? formatEuroShort(actualVal, locale) : null,
			plannedExpenses: plannedVal,
			plannedShort: plannedVal !== null ? formatEuroShort(plannedVal, locale) : null,
			hasHeldBack,
			heldBackText,
			markAlt: `${fy.fiscal_year}: ${markParts.join(", ")}`,
		};

		return { row, csvRow, slot };
	};

	const built = navigable.map(buildRowAndSlotData);
	const allRows = built.map((b) => b.row);
	const csvRows = built.map((b) => b.csvRow);
	const slotByYear = new Map(built.map((b) => [b.slot.year, b.slot]));

	const showChart = navigable.length >= OVERVIEW_CHART_MIN_YEARS;
	const slots: OverviewChartSlot[] = [];
	if (navigable.length > 0) {
		const minYear = Math.min(...navigable.map((y) => y.fiscal_year));
		const maxYear = Math.max(...navigable.map((y) => y.fiscal_year));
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

	const foldTable = allRows.length > OVERVIEW_TABLE_FOLD_THRESHOLD;
	const openRows = foldTable ? allRows.slice(0, OVERVIEW_TABLE_OPEN_COUNT) : allRows;
	const decadeGroups: OverviewDecadeGroup[] = [];
	if (foldTable) {
		const byDecade = new Map<number, OverviewYearTableRow[]>();
		for (const row of allRows.slice(OVERVIEW_TABLE_OPEN_COUNT)) {
			const decade = Math.floor(row.year / 10) * 10;
			const list = byDecade.get(decade) ?? [];
			list.push(row);
			byDecade.set(decade, list);
		}
		for (const [decade, rows] of byDecade) {
			decadeGroups.push({
				decade,
				summary: fill(ov.tableDecadeSummary, { decade, count: rows.length }),
				caption: fill(ov.tableDecadeCaption, { decade }),
				rows,
			});
		}
	}

	const csvText = serializeOverviewYearsCsv(csvRows, {
		year: ov.csvColYear,
		actual: ov.csvColActual,
		planned: ov.csvColPlanned,
		diffEur: ov.csvColDiffEur,
		diffPct: ov.csvColDiffPct,
		sources: ov.csvColSources,
	});

	const sourcePlanNames = [...budget.plans]
		.sort((a, b) => a.plan_year - b.plan_year)
		.map((plan) => fill(ov.sourceLinePlan, { planYear: plan.plan_year }));

	return {
		showChart,
		hasAnyHeldBack: allRows.some((r) => r.hasHeldBack),
		slots,
		chartAltSentence,
		allRows,
		openRows,
		decadeGroups,
		csvHref: tableCsvDataHref(csvText),
		csvFileName: overviewYearsCsvFileName(locale),
		sourcePlanNames,
		heldBackByPlanYear,
	};
}
