// Pure budget dataset adapter into the neutral `StatementView` shape (`./statement.ts`).
//
// Touches no filesystem and makes no network calls. Each function takes
// prepared budget answers and returns a `StatementView` whose populated
// sections pass directly to the shared components under `src/components/`:
// - `adaptBudgetYearsStatement`: `subject`, `year`, `basis`, `course`,
//   `courseTable`, `notices`, `sources`.
// - `adaptBudgetLevelStatement`: `subject`, `year`, `basis`, `totals`,
//   `parts`, optional `compare`, `notices`, and optional `sources`.
// - `adaptBudgetUnitStatement`: `subject`, `year`, `basis`, `totals`,
//   optional `parts`/`compare` (redirected department units), `tables` (the
//   plan's statement tables; on a whole-budget accounts year `basis` reflects
//   the hero accounts totals while the annual accounts tables render above
//   the plan tables), `notices`, and optional `sources`.
//
// An author adding the next dataset (such as municipal enterprises) can follow
// this module as the template: one pure adapter per dataset producing
// `StatementView`, while Astro views only fetch data and render.

import type { Locale } from "web-shared/locales";
import { fill, tokenize } from "web-shared/text";
import { copy } from "../copy/index.ts";
import { glossaryAnchor, tableCsvDataHref, tableCsvFileName } from "../i18n/routes.ts";
import { formatApiAccountLabel } from "./accounts-chart.ts";
import type { Budget, LensId, SupplementPlanSummary, SupplementUnitDetail, UnitDetail } from "./api/index.ts";
import { type ColumnRef, PICTURE_ANCHOR, serializeTableCsv } from "./budget.ts";
import type { PreparedPartsCompare, PreparedTrendPage, TrendYearRow } from "./compare.ts";
import { formatEuroPlain } from "./format.ts";
import { requireRowBlock } from "./row-blocks.ts";
import type {
	CourseTableModel,
	FoldableCorrectionDisclosure,
	PerCapitaCensusBreakProps,
	SourceCard,
	StatementBasis,
	StatementCompareTableView,
	StatementCourseView,
	StatementPartsView,
	StatementTableView,
	StatementView,
	SupplementNoticeData,
	TermTextSegment,
	TotalsStripItem,
} from "./statement.ts";
import {
	findTableSupplementChanges,
	formatPagesOrDerived,
	formatSupplementShortTag,
	formatUnitTableSupplementNotice,
} from "./supplements.ts";
import { annotateTextWithTerms, createSectionTermTracker, type SectionTermTracker } from "./terms.ts";
import { buildCsvHeaders, formatPages, type PreparedLevelExplorer } from "./view-helpers.ts";
import { annotateTrendSupplementOnly, splitSourceSupplementLabel } from "./years-overview.ts";

/**
 * Derive the statement basis (`"plan"`, `"provisional"`, or `"actual"`) from
 * the row of `year` itself rather than a flag spanning the whole multi-year
 * series. A planned year without an actual figure is always `"plan"`.
 */
export function resolveBudgetCourseBasis(rows: readonly TrendYearRow[], year: number): StatementBasis {
	const row = rows.find((entry) => entry.year === year);
	if (row && (row.actualExpenses !== null || row.actualShort !== null)) {
		return row.actualIsProvisional ? "provisional" : "actual";
	}
	return "plan";
}

function buildCompareTableView(
	partsCompare: PreparedPartsCompare,
	supplementNumber: number | null | undefined,
	locale: Locale,
): StatementCompareTableView | undefined {
	if (!partsCompare.hasComparable) return undefined;
	const {
		hasComparable: _hasComparable,
		correctionSources: _correctionSources,
		unavailableSentence: _unavailableSentence,
		...compareBase
	} = partsCompare;
	return {
		...compareBase,
		supplementTag: supplementNumber != null ? formatSupplementShortTag(supplementNumber, locale) : null,
	};
}

export interface BudgetYearsStatementInput {
	budget: Budget;
	trend: PreparedTrendPage;
	locale: Locale;
	displayNodeName: string;
	tableRegionLabel: string;
	yearsTermTracker?: SectionTermTracker;
	trendSuppTracker?: SectionTermTracker;
	planningPopLegendSegments?: TermTextSegment[];
	pageSupplementNotice?: SupplementNoticeData | null;
	sources?: readonly SourceCard[];
}

/**
 * Adapt prepared multi-year budget answers (`prepareTrendPage` + optional
 * external source cards) into a complete `StatementView` for the overview
 * over the years.
 */
export function adaptBudgetYearsStatement(input: BudgetYearsStatementInput): StatementView {
	const { budget, trend, locale, displayNodeName, tableRegionLabel } = input;
	const t = copy[locale];
	const ov = t.overview;
	const tr = t.trend;
	const dataLang = locale === "de" ? undefined : "de";
	const yearsTermTracker = input.yearsTermTracker ?? createSectionTermTracker(locale, "years-result");
	const trendSuppTracker = input.trendSuppTracker ?? createSectionTermTracker(locale, "years-supp");
	const planningPopLegendSegments =
		input.planningPopLegendSegments ??
		(trend.planningPopLegend ? annotateTextWithTerms(trend.planningPopLegend, yearsTermTracker) : undefined);

	const course: StatementCourseView | undefined = trend.showChart
		? {
				idPrefix: `trend-years-${locale}-root`,
				captionTitle: trend.showIncomeAndResult ? tr.chartCaptionWithResult : tr.chartCaptionTitle,
				altSentence: trend.chartAltSentence,
				legendActual: trend.actualLegendLabel,
				legendPlanned: t.chartTextures.plan,
				legendPlanning: t.chartTextures.planning,
				hasAnyPlanning: trend.hasAnyPlanning,
				legendHeldBack: ov.chartLegendHeldBack,
				hasAnyHeldBack: trend.hasAnyHeldBack,
				colorSlot: trend.meta.colorSlot,
				showIncomeAndResult: trend.showIncomeAndResult,
				panelIncomeExpensesLabel: tr.chartPanelIncomeExpenses,
				panelResultLabel: tr.chartPanelResult,
				legendIncome: tr.chartLegendIncome,
				legendExpenses: tr.chartLegendExpenses,
				legendSurplus: tr.chartLegendSurplus,
				legendDeficit: tr.chartLegendDeficit,
				slots: trend.slots,
			}
		: undefined;

	const tableCaptionTemplate = trend.showIncomeAndResult
		? trend.actualColHeader === ov.tableColProvisional
			? tr.tableCaptionRootWithResultProvisional
			: trend.actualColHeader === ov.tableColActualMixed
				? tr.tableCaptionRootWithResultMixed
				: tr.tableCaptionRootWithResult
		: trend.actualColHeader === ov.tableColProvisional
			? tr.tableCaptionProvisional
			: trend.actualColHeader === ov.tableColActualMixed
				? tr.tableCaptionMixed
				: tr.tableCaption;

	const captionSegments: TermTextSegment[] = tokenize(tableCaptionTemplate).flatMap((part) =>
		part.kind === "text"
			? annotateTextWithTerms(part.value, yearsTermTracker)
			: part.key === "nodeName"
				? [{ kind: "text" as const, value: displayNodeName }]
				: [],
	);

	const courseTable: CourseTableModel = {
		summary: tr.resultTableSummary,
		captionSegments,
		regionLabel: tableRegionLabel,
		showIncomeAndResult: trend.showIncomeAndResult,
		hasAnyPlanning: trend.hasAnyPlanning,
		hasPerCapita: trend.hasPerCapita,
		showMixedProvisionalTag: trend.actualColHeader === ov.tableColActualMixed,
		colYear: ov.tableColYear,
		colIncome: tr.tableColIncome,
		colActual: trend.actualColHeader,
		colPlanned: ov.tableColPlanned,
		colPlanning: tr.tableColPlanning,
		colResult: tr.tableColResult,
		colDiff: ov.tableColDiff,
		colPerCapita: t.perCapita.tableColPerCapita,
		colSources: ov.tableColSources,
		provisionalCellTag: ov.tableCellProvisionalTag,
		perCapitaPlannedTag: t.perCapita.trendCellPlannedTag,
		notReportedLabel: t.lensView.notReported,
		heldBackShortAlt: ov.heldBackShortAlt,
		heldBackDiffAlt: ov.heldBackDiffAlt,
		rows: trend.rows.map((row) => ({
			...row,
			sources: row.sources.map((src) => {
				const splitSupp = splitSourceSupplementLabel(src.label, trendSuppTracker);
				return {
					...src,
					splitBase: splitSupp?.base,
					splitParenSegments: splitSupp?.parenSegments,
					plainSegments: src.href ? undefined : annotateTrendSupplementOnly(src.label, trendSuppTracker),
				};
			}),
		})),
		planningPopLegend: trend.planningPopLegend,
		planningPopLegendSegments,
		csvHref: trend.csvHref,
		csvFileName: trend.csvFileName,
		csvLabel: ov.sourceLineCsvLink,
	};

	return {
		subject: { name: budget.area.name, nameLang: dataLang },
		year: trend.newestLevelYear,
		basis: resolveBudgetCourseBasis(trend.rows, trend.newestLevelYear),
		...(course !== undefined ? { course } : {}),
		courseTable,
		notices: {
			correctionsAbove: trend.corrections.above,
			correctionsBelow: trend.corrections.below,
			supplement: input.pageSupplementNotice ?? null,
			censusBreak: trend.perCapitaNote?.censusBreak ?? null,
		},
		sources: input.sources ?? [],
	};
}

export interface BudgetLevelStatementInput {
	areaName: string;
	nodeLabel: string;
	nodeLabelLang?: string;
	isRoot: boolean;
	fiscalYear: number;
	lens: LensId;
	nodeId: string;
	locale: Locale;
	isActual: boolean;
	isProvisional: boolean;
	totals: readonly TotalsStripItem[];
	explorer: PreparedLevelExplorer;
	hasInternalCharges: boolean;
	hasMultipleLenses: boolean;
	partsCompare: PreparedPartsCompare;
	pictureSupplementNumber?: number | null;
	correctionsAbove?: FoldableCorrectionDisclosure | null;
	correctionsBelow?: FoldableCorrectionDisclosure | null;
	supplementNotice?: SupplementNoticeData | null;
	censusBreak?: PerCapitaCensusBreakProps | null;
	sources?: readonly SourceCard[];
}

/**
 * Adapt prepared budget level answers (`totals`, `explorer`, `partsCompare`,
 * notices, optional sources) into a `StatementView` for a lens node page.
 */
export function adaptBudgetLevelStatement(input: BudgetLevelStatementInput): StatementView {
	const {
		areaName,
		nodeLabel,
		nodeLabelLang,
		isRoot,
		fiscalYear,
		lens,
		nodeId,
		locale,
		isActual,
		isProvisional,
		totals,
		explorer,
		hasInternalCharges,
		hasMultipleLenses,
		partsCompare,
		pictureSupplementNumber,
	} = input;
	const t = copy[locale];
	const dataLang = locale === "de" ? undefined : "de";

	const parts: StatementPartsView = {
		...explorer,
		showPictureSwitch: true,
		radioName: `picture-${locale}-${fiscalYear}-${lens}-${nodeId}`,
		exactSumToggleLabel: t.explorer.exactSumToggleLabel,
		expensesBasisNote: hasInternalCharges ? t.lensView.ringOrdinaryExpensesNote : undefined,
		lensExplainer: isRoot && hasMultipleLenses ? t.lenses[lens].explainer : undefined,
		lensGlossaryHref:
			isRoot && hasMultipleLenses && lens === "task"
				? glossaryAnchor(locale, "produktbereich-produktgruppe")
				: undefined,
		lensGlossaryLabel: isRoot && hasMultipleLenses && lens === "task" ? t.ui.glossaryLink : undefined,
	};

	const compare = buildCompareTableView(partsCompare, pictureSupplementNumber, locale);

	return {
		subject: {
			name: isRoot ? areaName : nodeLabel,
			nameLang: isRoot ? dataLang : nodeLabelLang,
		},
		year: fiscalYear,
		basis: isActual ? (isProvisional ? "provisional" : "actual") : "plan",
		totals,
		parts,
		...(compare !== undefined ? { compare } : {}),
		notices: {
			correctionsAbove: input.correctionsAbove ?? null,
			correctionsBelow: input.correctionsBelow ?? null,
			supplement: input.supplementNotice ?? null,
			censusBreak: input.censusBreak ?? null,
		},
		...(input.sources !== undefined ? { sources: input.sources } : {}),
	};
}

function unitTableCaptionTitle(table: UnitDetail["tables"][number], isWholeBudget: boolean, locale: Locale): string {
	const t = copy[locale];
	const partText = table.detailed
		? fill(t.unitView.tableCaptionDetailed, { part: table.part })
		: fill(t.unitView.tableCaptionPart, { part: table.part });
	const statementName = isWholeBudget ? t.overallStatements[table.statement] : t.statements[table.statement];
	return isWholeBudget && !table.detailed && table.part === 1 ? statementName : `${statementName} (${partText})`;
}

/**
 * Collect per-table supplement notices paired with their caption titles so a
 * unit view can include them in its page-level supplement disclosure without
 * rebuilding the statement tables twice.
 */
export function collectUnitTableSupplementSections(
	detail: UnitDetail,
	isWholeBudget: boolean,
	unitSuppPlan: SupplementPlanSummary | null | undefined,
	unitSuppDetail: SupplementUnitDetail | null | undefined,
	locale: Locale,
): { heading: string; notice: SupplementNoticeData | null }[] {
	return detail.tables.map((table) => {
		const tableSuppChanges = findTableSupplementChanges(unitSuppDetail ?? null, table.statement, table.part);
		return {
			heading: unitTableCaptionTitle(table, isWholeBudget, locale),
			notice: formatUnitTableSupplementNotice({
				planSummary: unitSuppPlan ?? null,
				tableChanges: tableSuppChanges,
				locale,
			}),
		};
	});
}

export interface BudgetUnitStatementInput {
	areaName: string;
	detail: UnitDetail;
	isWholeBudget: boolean;
	fiscalYear: number;
	sourcePlanYear: number;
	slug: string;
	column: ColumnRef;
	locale: Locale;
	isActual: boolean;
	isProvisional: boolean;
	totals: readonly TotalsStripItem[];
	unitSuppPlan?: SupplementPlanSummary | null;
	unitSuppDetail?: SupplementUnitDetail | null;
	tablesTermTracker?: SectionTermTracker;
	deptPartsExplorer?: PreparedLevelExplorer | null;
	deptPartsCompare?: PreparedPartsCompare | null;
	deptPartsSupplementNumber?: number | null;
	hasInternalCharges?: boolean;
	correctionsAbove?: FoldableCorrectionDisclosure | null;
	correctionsBelow?: FoldableCorrectionDisclosure | null;
	supplementNotice?: SupplementNoticeData | null;
	censusBreak?: PerCapitaCensusBreakProps | null;
	sources?: readonly SourceCard[];
}

/**
 * Adapt a budget unit's prepared answers (`UnitDetail` tables, totals,
 * optional department-level parts/compare, notices, optional sources) into a
 * `StatementView`.
 */
export function adaptBudgetUnitStatement(input: BudgetUnitStatementInput): StatementView {
	const {
		areaName,
		detail,
		isWholeBudget,
		fiscalYear,
		sourcePlanYear,
		slug,
		column,
		locale,
		isActual,
		isProvisional,
		totals,
		unitSuppPlan,
		unitSuppDetail,
		deptPartsExplorer,
		deptPartsCompare,
		deptPartsSupplementNumber,
		hasInternalCharges,
	} = input;
	const t = copy[locale];
	const dataLang = locale === "de" ? undefined : "de";
	const tablesTermTracker =
		input.tablesTermTracker ?? createSectionTermTracker(locale, `unit-tbl-${fiscalYear}-${slug}`);

	const tables: StatementTableView[] = detail.tables.map((table) => {
		const tableSuppChanges = findTableSupplementChanges(unitSuppDetail ?? null, table.statement, table.part);
		const tableHasDerived = Boolean(tableSuppChanges?.any_derived);
		const pagesText = formatPagesOrDerived(table.pages, locale, formatPages, tableHasDerived);
		const statementName = isWholeBudget ? t.overallStatements[table.statement] : t.statements[table.statement];
		const captionTitle = unitTableCaptionTitle(table, isWholeBudget, locale);
		// Accounts a budget portal's data adds stand on none of the PDF pages the caption names.
		const hasPortalAccounts =
			table.pages.length > 0 && table.lines.some((line) => line.item !== null && line.source_line != null);
		const captionMeta = [
			pagesText,
			hasPortalAccounts ? t.unitView.tableAccountsFromPortal : null,
			t.unitView.tableAmountsUnit,
		]
			.filter(Boolean)
			.join(" · ");
		const glossaryId = table.statement === "result" ? "ergebnisplan" : "finanzplan";
		const glossaryTerm = t.pages.glossary.terms.find((entry) => entry.id === glossaryId)?.term ?? statementName;
		const validPages = table.pages.filter((p): p is number => typeof p === "number" && p > 0);
		let hasTruncatedLabel = false;
		const rows = table.lines.map((line) => {
			const block = requireRowBlock(line, `unit ${slug} row ${line.row}`);
			if (line.item !== null) {
				const formatted = formatApiAccountLabel(line, locale);
				if (formatted.isTruncatedInPlan) hasTruncatedLabel = true;
				return {
					row: line.row,
					item: line.item,
					breakdown: line.breakdown,
					page: line.page ?? undefined,
					isTotal: line.total,
					block,
					groups: line.groups,
					label: formatted.label,
					labelLang: formatted.labelLang,
					amounts: line.amounts.map((amt) => (amt === null ? null : formatEuroPlain(amt, locale))),
				};
			}
			const itemlessFormatted = line.label.trim().length > 0 ? formatApiAccountLabel(line, locale) : null;
			if (itemlessFormatted?.isTruncatedInPlan) hasTruncatedLabel = true;
			return {
				row: line.row,
				item: line.item,
				breakdown: line.breakdown,
				page: line.page ?? undefined,
				isTotal: line.total,
				block,
				groups: line.groups,
				label: itemlessFormatted?.isTruncatedInPlan ? itemlessFormatted.label : line.label,
				labelLang: dataLang,
				amounts: line.amounts.map((amt) => (amt === null ? null : formatEuroPlain(amt, locale))),
			};
		});

		const tableSuppNotice = formatUnitTableSupplementNotice({
			planSummary: unitSuppPlan ?? null,
			tableChanges: tableSuppChanges,
			locale,
		});
		const tableSuppTag = tableSuppNotice ? formatSupplementShortTag(tableSuppNotice.supplementNumber, locale) : null;
		const captionMetaWithSupp = tableSuppTag ? `${captionMeta} · ${tableSuppTag}` : captionMeta;

		return {
			id: `table-${table.statement}-${table.part}`,
			captionTitle,
			captionExplainer: t.statementExplainers[table.statement],
			captionExplainerSegments: annotateTextWithTerms(t.statementExplainers[table.statement], tablesTermTracker),
			captionMeta: captionMetaWithSupp,
			glossaryHref: glossaryAnchor(locale, glossaryId),
			glossaryLinkLabel: fill(t.ui.glossaryTermLink, { term: glossaryTerm }),
			rowHeader: t.unitView.tableRowHeader,
			itemHeader: t.unitView.tableItemHeader,
			groupsHeader: t.unitView.tableGroupsHeader,
			labelHeader: t.unitView.tableLabelHeader,
			pageHeader: t.unitView.tablePageHeader,
			showPageColumn: new Set(validPages).size > 1,
			notSummedLabel: t.unitView.tableNotSummedTag,
			showEmptyRowsTemplate: t.unitView.showEmptyRows,
			truncatedLabelNote: hasTruncatedLabel ? t.accountsItems.truncatedInPlanNote : undefined,
			columns: table.columns.map((col) => ({
				roleLabel: t.rolesHead[col.role],
				yearLabel: col.fiscal_year !== null ? String(col.fiscal_year) : null,
				isActive: col.fiscal_year === column.fiscalYear && col.role === column.role,
			})),
			rows,
			totalSrPrefix: t.unitView.tableTotalSrPrefix,
			checkVerdict: t.unitView.checks[table.check],
			checkKind: table.check,
			csvHref: tableCsvDataHref(serializeTableCsv(table, buildCsvHeaders(table, locale))),
			csvFileName: tableCsvFileName(sourcePlanYear, slug, table.statement, table.part),
			csvLabel: fill(t.unitView.csvLabelTable, { caption: captionTitle }),
			csvMeta: t.unitView.csvMeta,
		};
	});

	const parts: StatementPartsView | undefined = deptPartsExplorer
		? {
				...deptPartsExplorer,
				blockId: PICTURE_ANCHOR,
				showPictureSwitch: true,
				radioName: `picture-unit-parts-${locale}-${fiscalYear}-${slug}`,
				exactSumToggleLabel: t.explorer.exactSumToggleLabel,
				expensesBasisNote: hasInternalCharges ? t.lensView.ringOrdinaryExpensesNote : undefined,
			}
		: undefined;

	const compare = deptPartsCompare
		? buildCompareTableView(deptPartsCompare, deptPartsSupplementNumber, locale)
		: undefined;

	return {
		subject: {
			name: isWholeBudget ? areaName : detail.unit.name,
			nameLang: dataLang,
		},
		year: fiscalYear,
		basis: isActual ? (isProvisional ? "provisional" : "actual") : "plan",
		totals,
		...(parts !== undefined ? { parts } : {}),
		...(compare !== undefined ? { compare } : {}),
		tables,
		notices: {
			correctionsAbove: input.correctionsAbove ?? null,
			correctionsBelow: input.correctionsBelow ?? null,
			supplement: input.supplementNotice ?? null,
			censusBreak: input.censusBreak ?? null,
		},
		...(input.sources !== undefined ? { sources: input.sources } : {}),
	};
}
