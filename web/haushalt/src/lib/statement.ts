// Neutral statement and shared UI shapes for the portal.
//
// Components under `src/components/` consume only this module, pure neutral
// helpers (`colours.ts`, `text.ts`, `label-rows.ts`, `licences.ts`,
// `search-core.js`, `i18n/locales.ts`) and other components — never API types
// and never dataset adapters (`budget`, `income`, `investments`, `supplements`,
// `cash`, `development`, `compare`, `finance-stats`, `years-overview`, …).
// Each dataset adapter turns its read-API answers into these shapes.

import type { LicenceInfo } from "web-shared/licences";
import type { ChartSlot, ShadeStep } from "./colours.ts";

// ---------------------------------------------------------------------------
// Terms, inline text runs, and navigation primitives
// ---------------------------------------------------------------------------

export interface TermPopoverData {
	/** Unique DOM id for the native popover element. */
	id: string;
	/** Stable glossary term id (anchor target on /glossar/ or /en/glossary/). */
	termId: string;
	/** Visible surface text rendered inside the dotted-underlined trigger button. */
	label: string;
	/** Glossary term title shown at the top of the popover. */
	term: string;
	/** One-sentence definition from the glossary catalogue. */
	definition: string;
	/** Anchor URL targeting the term on the glossary page. */
	href: string;
	/** Visible link text inside the popover ("im Glossar" / "in the glossary"). */
	linkLabel: string;
	/** Accessible name disambiguating links to different term anchors (WCAG 2.4.4 & 2.5.3). */
	linkAriaLabel: string;
	/** Optional language tag on the visible trigger text. */
	lang?: string;
	/** Immediately preceding opening punctuation kept on the same line as the trigger (e.g. "("). */
	leadingPunct?: string;
	/** Immediately following closing/sentence punctuation kept on the same line as the trigger (e.g. ").", "."). */
	trailingPunct?: string;
}

export type TermTextSegment = { kind: "text"; value: string } | { kind: "term"; term: TermPopoverData };

/** Append literal trailing punctuation (such as ":" or "\u00A0·") to a segment list without splitting it from a trailing Term. */
export function appendSegmentTrailingPunct(segments: readonly TermTextSegment[], punct: string): TermTextSegment[] {
	if (!punct || segments.length === 0) return [...segments];
	const out = segments.map((s) => (s.kind === "term" ? { kind: "term" as const, term: { ...s.term } } : { ...s }));
	const last = out[out.length - 1];
	if (last.kind === "term") {
		last.term.trailingPunct = `${last.term.trailingPunct ?? ""}${punct}`;
	} else {
		last.value = `${last.value}${punct}`;
	}
	return out;
}

export interface TermNoteItem {
	id: string;
	term: string;
	definition: string;
	href: string;
}

export interface RingAnswerRun {
	text: string;
	lang?: string;
	term?: TermPopoverData;
}

export interface RingAnswerSentence {
	text: string;
	runs: readonly RingAnswerRun[];
}

export interface TrailStep {
	href: string;
	label: string;
	labelLang?: string;
	printedLabel?: string;
	printedLabelLang?: string;
	ariaLabel?: string;
}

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
	basis?: string;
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

// ---------------------------------------------------------------------------
// Totals strip
// ---------------------------------------------------------------------------

export interface ResultBridgeLine {
	amount: number;
	shortText: string;
	exactText: string;
}

export interface TotalsStripItem {
	kind: "income" | "expenses" | "result";
	label: string;
	labelSegments?: TermTextSegment[];
	amountShort: string | null;
	amountExact: string | null;
	missingLabel: string;
	/** Word naming the sign of the result ("Überschuss" / "Fehlbetrag" / "ausgeglichen"). */
	resultWord?: string | null;
	resultWordSegments?: TermTextSegment[];
	/** Short supplement label when an applied supplementary budget sets this figure (e.g. "inkl. 1. Nachtrag"). */
	supplementTag?: string | null;
	supplementTagSegments?: TermTextSegment[];
	/** Original first-decided amount before the supplementary budget (e.g. "ursprünglich −2.695.800 €"). */
	originalLabel?: string | null;
	/** Exact tooltip text for the original amount. */
	originalExact?: string | null;
	/** Per-resident figure shown below the main amount when >= 1 EUR per resident. */
	perCapita?: {
		roundedLabel: string;
		exactLabel: string;
	} | null;
	/** Quiet bridging line below the result when income minus expenses differs from result. */
	bridge?: ResultBridgeLine | null;
	/** Marks the headline expenses figure for automated checks. */
	isHeadline?: boolean;
}

// ---------------------------------------------------------------------------
// Ring / bar explorer (parts of a statement)
// ---------------------------------------------------------------------------

export interface ExplorerRow {
	id: string;
	/** Optional HTML anchor id for jumping directly to this row (e.g. from a flow band). */
	anchorId?: string;
	label: string;
	ariaLabel?: string;
	labelLang?: string;
	printedLabel?: string;
	printedLabelLang?: string;
	amountShort: string;
	amountExact: string;
	shareLabel: string;
	share: number;
	maxShare?: number;
	colorSlot?: ChartSlot;
	colorShade?: ShadeStep;
	segmentKey: string;
	href?: string;
	subLabel?: string;
	subLabelSegments?: readonly TermTextSegment[];
	ringSubLabel?: string;
	subLabelLang?: string;
	note?: string;
	reported?: boolean;
}

export interface ExplorerSegment {
	key: string;
	label: string;
	shortLabel?: string;
	/** When true, show the ranked number key on the ring instead of a long truncated text label. */
	preferNumberKey?: boolean;
	labelLang?: string;
	isOther: boolean;
	amountShort: string;
	amountExact: string;
	shareLabel: string;
	shareDirectLabel: string;
	share: number;
	value: number;
	colorSlot: ChartSlot;
	colorShade?: ShadeStep;
	href?: string;
}

export interface ExplorerOtherSliceGroup {
	values: readonly number[];
	shareDenom: number;
	count: number;
	label: string;
	shortLabel: string;
	href?: string;
	formatShort: (val: number) => string;
	formatExact: (val: number) => string;
	formatPct: (frac: number) => string;
	formatRounded: (frac: number) => string;
	formatNote: (shareLabel: string) => string;
}

export interface OuterRingSliceProps {
	startAngle: number;
	endAngle: number;
	title?: string;
	titleLang?: string;
	href?: string;
}

export interface OuterRingProps {
	slices: OuterRingSliceProps[];
	highlight: OuterRingSliceProps;
	colorSlot: ChartSlot;
	nodeName: string;
	nodeNameLang?: string;
	shareNoteAfter: string;
}

export interface RingCentreSecondary {
	label: string;
	amountShort: string;
	amountExact: string;
}

export interface StatementPartsView {
	/** Anchor id placed on the picture block so drill-down links land directly here. */
	blockId?: string;
	/** Unique radio group name for the ring/bars switch. */
	radioName?: string;
	/** Render the built-in picture switch directly above the picture (true everywhere). */
	showPictureSwitch?: boolean;
	pictureSwitchLegend: string;
	pictureRingLabel: string;
	pictureBarsLabel: string;
	/** Factual read-off sentence directly above the ring answering its question. */
	answerSentence?: RingAnswerSentence | null;
	centreAmountShort: string;
	centreAmountExact: string;
	centreLabel: string;
	centreLabelLang?: string;
	/** Retained for caller compatibility; desktop ring width stays fixed regardless of label lengths. */
	maxSvgWidth?: number;
	/** Optional second total shown in the ring centre when split and totals come from different bases. */
	centreSecondary?: RingCentreSecondary | null;
	/** Optional link in the ring's centre back up to the parent level ("↑ {parent}"). */
	parentHref?: string;
	parentLabel?: string;
	parentLabelLang?: string;
	sumSummaryPrefix: string;
	sumSummaryAmount: string;
	sumSummaryDetail: string;
	exactSumToggleLabel?: string;
	rows: readonly ExplorerRow[];
	segments: readonly ExplorerSegment[];
	/** Optional visual tail-slice group folded into a single striped "other" ring wedge. */
	otherSliceGroup?: ExplorerOtherSliceGroup | null;
	outerRing?: OuterRingProps | null;
	/** Optional visible note naming the combined "Other" segment when > 7 children exist. */
	otherNote?: string;
	/** Optional ring-only note shown inside .pics (e.g. negative expense kinds omitted from ring), hidden in bars mode. */
	ringNote?: string;
	/** Optional per-resident line directly below the ring (above the list) on pages without a totals strip. */
	belowRingPerResident?: { roundedLabel: string; exactLabel: string } | null;
	/** Optional disclosure summary and note explaining that shares exclude internal charges. */
	expensesBasisSummary?: string;
	expensesBasisNote?: string;
	/** Optional plain-language lens explanation and glossary link shown in the closed fold below the list. */
	lensExplainer?: string;
	lensGlossaryHref?: string;
	lensGlossaryLabel?: string;
}

// ---------------------------------------------------------------------------
// Statement tables, comparisons, accounts breakdowns, and money flow
// ---------------------------------------------------------------------------

export interface TableColumnHeader {
	roleLabel: string;
	yearLabel: string | null;
	isActive: boolean;
}

export interface TableRowData {
	row: number | null;
	/** The number as printed when it carries a letter ("35a"). */
	rowText?: string;
	item: string | null;
	breakdown?: boolean | null;
	page?: number;
	isTotal: boolean;
	block?: string;
	groups: string[];
	label: string;
	labelLang?: string;
	amounts: (string | null)[];
}

export interface StatementTableView {
	id: string;
	captionTitle: string;
	captionExplainer: string;
	captionExplainerSegments?: TermTextSegment[];
	captionMeta: string;
	glossaryHref?: string;
	glossaryLinkLabel?: string;
	rowHeader: string;
	itemHeader?: string;
	groupsHeader: string;
	labelHeader: string;
	pageHeader?: string;
	showPageColumn?: boolean;
	notSummedLabel?: string;
	showEmptyRowsTemplate?: string;
	truncatedLabelNote?: string;
	columns: TableColumnHeader[];
	rows: TableRowData[];
	totalSrPrefix: string;
	checkVerdict?: string | null;
	checkKind?: "exact" | "rounding" | "sums_only" | "unchecked" | null;
	csvHref: string;
	csvFileName: string;
	csvLabel: string;
	csvMeta: string;
}

export type CompareCell =
	| {
			comparable: true;
			amountShort: string;
			amountExact: string;
			amountHeldBack: boolean;
			amountCorrected?: boolean;
			/** True when the comparison amount comes from a budget plan's preliminary result column. */
			isProvisional?: boolean;
			/** Basis word shown when year-before has only the other basis (no diff). */
			basisWord: string | null;
			diffShort: string | null;
			diffExact: string | null;
			diffPct: string | null;
			diffHeldBack: boolean;
			diffCorrected?: boolean;
	  }
	| {
			comparable: false;
			notComparableLabel: string;
			reasonText: string | null;
	  };

export interface CompareRow {
	id: string;
	label: string;
	ariaLabel?: string;
	labelLang?: string;
	printedLabel?: string;
	printedLabelLang?: string;
	href?: string;
	currentAmountShort: string | null;
	currentAmountExact: string | null;
	currentHeldBack: boolean;
	currentCorrected?: boolean;
	currentMissingLabel: string;
	currentMissingReason: string | null;
	otherBasis: CompareCell | null;
	prevYear: CompareCell;
}

export interface StatementCompareTableView {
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
	heldBackNotes: readonly string[];
	correctedAlt?: string;
	correctedNotes?: readonly string[];
	supplementTag?: string | null;
	rows: readonly CompareRow[];
	csvHref?: string;
	csvFileName?: string;
	csvLabel?: string;
	csvMeta?: string;
}

export interface LeadCompareEntryProp {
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

export type ColumnRole = "actual" | "previous_plan" | "plan" | "planning" | "commitment" | "updated_plan" | "carryover";

export interface UnitColumnBar {
	fiscalYear: number;
	role: ColumnRole;
	roleLabel: string;
	income: number | null;
	incomeShort: string | null;
	expenses: number | null;
	expensesShort: string | null;
	isActive?: boolean;
}

export type CashEffectKind = "non_cash" | "internal";

export interface AccountsItemsTableRowView {
	id: string;
	item: string;
	label: string;
	labelLang?: string;
	cashEffect: CashEffectKind | null;
	cashEffectNote: string | null;
	truncatedNote: string | null;
	actualExact: string | null;
	updatedPlanExact: string | null;
	diffExact: string | null;
	pageText: string;
	pageNumber: number | null;
	notReportedLabel: string;
}

export interface PreparedAccountsItemsTable {
	heading: string;
	caption: string;
	regionLabel: string;
	colAccount: string;
	colLabel: string;
	colActual: string;
	colUpdatedPlan: string;
	colDiff: string;
	colPage: string;
	hasUpdatedPlan: boolean;
	rows: AccountsItemsTableRowView[];
	totalLabel: string;
	totalActualExact: string | null;
	totalUpdatedPlanExact: string | null;
	totalDiffExact: string | null;
	notReportedLabel: string;
	roundingSummary: string;
	roundingNote: string | null;
	truncatedLabelNote: string | null;
	csvHref: string;
	csvFileName: string;
	csvLabel: string;
	csvMeta: string;
}

export interface AccountsKindRowView {
	row: number;
	label: string;
	labelLang?: string;
	href?: string;
	amountPlain: string | null;
	amountExact: string | null;
	notReportedLabel: string;
	isTotal?: boolean;
	isResult?: boolean;
}

export interface AccountsKindGroupView {
	id: string;
	heading: string;
	rows: AccountsKindRowView[];
	totalLabel: string;
	totalPlain: string | null;
	totalExact: string | null;
	notReportedLabel: string;
}

export interface PreparedAccountsKinds {
	sectionId: string;
	heading: string;
	intro: string;
	sourcePrefix?: string;
	sourceLinkLabel?: string;
	sourceLinkHref?: string;
	regionLabel: string;
	caption: string;
	colRow: string;
	colLabel: string;
	colAmount: string;
	groups: AccountsKindGroupView[];
	resultLabel: string;
	resultPlain: string | null;
	resultExact: string | null;
	roundingNote?: string | null;
	notReportedLabel: string;
	csvHref: string;
	csvFileName: string;
	csvLabel: string;
	csvMeta: string;
}

export type FlowBandKind = "income" | "shortfall" | "expense" | "surplus";

export interface FlowBandView {
	id: string;
	key: string;
	kind: FlowBandKind;
	label: string;
	labelLang?: string;
	amount: number;
	amountShort: string;
	amountExact: string;
	share: number;
	shareLabel: string;
	title: string;
	detailText: string;
	fundingNote?: string;
	href?: string;
	colorSlot?: ChartSlot;
}

export interface FlowZeroRowView {
	label: string;
	labelLang?: string;
	amountShort: string;
	amountExact: string;
	shareLabel: string;
}

export interface FlowUnreportedRowView {
	label: string;
	labelLang?: string;
	missingLabel: string;
	shareLabel: string;
}

export interface FlowMiddleView {
	id: "middle";
	label: string;
	amount: number;
	amountShort: string;
	amountExact: string;
	title: string;
	detailText: string;
}

export interface FlowFootnoteModel {
	beforeResult: string;
	resultShort: string | null;
	resultExact: string | null;
	afterResult: string;
	bridgeHref: string | null;
	bridgeLinkLabel: string;
}

export type FlowModel =
	| {
			available: false;
			sectionId: string;
			heading: string;
			heldBackShortAlt: string;
			heldBackDetail: string | null;
			unavailableSentence: string;
			tableSummary?: string;
			statementTable?: PreparedAccountsKinds | null;
	  }
	| {
			available: true;
			sectionId: string;
			heading: string;
			idPrefix: string;
			svgTitle: string;
			svgDesc: string;
			sideFromLabel: string;
			sideToLabel: string;
			legendIncome: string;
			legendExpenses: string;
			expensesAreTasks?: boolean;
			legendShortfall: string | null;
			legendSurplus: string | null;
			heldBackShortAlt: string;
			heldBackDetail: string | null;
			accountsNote?: string | null;
			roundingSummary?: string;
			roundingNote?: string | null;
			sideTotal: number;
			sideTotalShort: string;
			sideTotalExact: string;
			totalShareLabel: string;
			middle: FlowMiddleView;
			leftBands: FlowBandView[];
			rightBands: FlowBandView[];
			zeroIncomeRows: FlowZeroRowView[];
			unreportedIncomeRows: FlowUnreportedRowView[];
			zeroAreaRows: FlowZeroRowView[];
			unreportedAreaRows: FlowUnreportedRowView[];
			zeroRowNote: string;
			tableFromCaption: string;
			tableToCaption: string;
			tableColItem: string;
			tableColArea: string;
			tableColAmount: string;
			tableColShare: string;
			tableTotalLabel: string;
			tableSummary?: string;
			statementTable?: PreparedAccountsKinds | null;
			footnote: FlowFootnoteModel;
	  };

export interface DroppedOriginalItemRowView {
	id: string;
	itemCode: string;
	label: string;
	labelLang?: string;
	rowLabel?: string;
	rowLabelLang?: string;
	amountExact: string;
}

export interface DroppedOriginalItemsTableModel {
	heading: string;
	regionLabel: string;
	colItem: string;
	colNumber: string;
	colAmount: string;
	showNumberCol: boolean;
	rows: DroppedOriginalItemRowView[];
	totalLabel: string;
	totalExact: string | null;
	csvHref: string;
	csvFileName: string;
	csvLabel: string;
	csvMeta: string;
}

// ---------------------------------------------------------------------------
// Course over the years & multi-year charts
// ---------------------------------------------------------------------------

/** Pre-formatted y-axis reference tick shared across build-time SVG charts. */
export interface ChartYTick {
	value: number;
	label: string;
}

/** One axis break marker positioned between `year - 1` and `year` on a chart. */
export interface ChartBreakMarker {
	year: number;
	label: string;
	kind?: string;
}

/** One documented series break carrying both its axis marker label and verbatim explanation text. */
export interface DocumentedSeriesBreak extends ChartBreakMarker {
	kind: string;
	text: string;
}

/** One deduplicated break sentence displayed below a chart or table. */
export interface ChartBreakNote {
	year: number;
	kind: string;
	text: string;
}

export interface OverviewChartSlotInput {
	year: number;
	present: boolean;
	href?: string;
	actualExpenses: number | null;
	actualShort: string | null;
	plannedExpenses: number | null;
	plannedShort: string | null;
	planningExpenses?: number | null;
	planningShort?: string | null;
	bestIncome?: number | null;
	bestIncomeShort?: string | null;
	bestResult?: number | null;
	bestResultShort?: string | null;
	bestBasis?: "actual" | "plan" | "planning" | null;
	hasHeldBack: boolean;
	heldBackText: string | null;
	hasCorrected?: boolean;
	correctedText?: string | null;
	compositionChanged?: boolean;
	compositionText?: string | null;
	missingNote?: string | null;
	markAlt: string;
}

export interface ResultAnswerClause {
	short: string;
	exact: string;
	heldBack: boolean;
	heldBackAlt: string;
}

export interface ResultAnswerText {
	short: string;
	exact: string;
	clauses: readonly ResultAnswerClause[];
}

export type ResultLeadPart =
	| { kind: "segments"; segments: readonly TermTextSegment[] }
	| { kind: "year"; value: number }
	| { kind: "amount"; short: string; exact: string; heldBack: boolean; heldBackAlt: string };

export type ResultPerCapitaPart =
	| { kind: "text"; value: string }
	| { kind: "year"; value: number }
	| { kind: "perCapita"; roundedLabel: string; exactLabel: string };

export type TasksSentencePart =
	| { kind: "text"; value: string }
	| { kind: "amount"; short: string; exact?: string; heldBack: boolean; heldBackAlt: string };

export interface CourseTableSourceEntry {
	label: string;
	href?: string;
	/** Optional split when a source label ends with a supplement parenthetical. */
	splitBase?: string;
	splitParenSegments?: readonly TermTextSegment[];
	/** Pre-annotated segments when rendered without a link. */
	plainSegments?: readonly TermTextSegment[];
	heldBackDetail: string | null;
}

export interface CourseTableRow {
	year: number;
	isPlanning: boolean;
	href?: string;
	planningTag: string | null;
	actualShort: string | null;
	actualExact: string | null;
	actualHeldBack: boolean;
	actualIsProvisional: boolean;
	plannedShort: string | null;
	plannedExact: string | null;
	plannedHeldBack: boolean;
	planningShort: string | null;
	planningExact: string | null;
	planningHeldBack: boolean;
	bestIncomeShort: string | null;
	bestIncomeExact: string | null;
	bestResultShort: string | null;
	bestResultExact: string | null;
	diffShort: string | null;
	diffExact: string | null;
	diffPct: string | null;
	diffHeldBack: boolean;
	hasHeldBack: boolean;
	hasCorrected: boolean;
	perCapitaShort: string | null;
	perCapitaTitle: string | null;
	perCapitaIsPlanned: boolean;
	perCapitaIsPlanning: boolean;
	perCapitaPlanningAlt: string | null;
	perCapitaHeldBack: boolean;
	perCapitaFallbackDate: string | null;
	perCapitaAbsentLabel: string | null;
	sources: readonly CourseTableSourceEntry[];
}

export interface CourseTableModel {
	summary: string;
	captionSegments: readonly TermTextSegment[];
	regionLabel: string;
	showIncomeAndResult: boolean;
	hasAnyPlanning: boolean;
	hasPerCapita: boolean;
	showMixedProvisionalTag: boolean;
	colYear: string;
	colIncome: string;
	colActual: string;
	colPlanned: string;
	colPlanning: string;
	colResult: string;
	colDiff: string;
	colPerCapita: string;
	colSources: string;
	provisionalCellTag: string;
	perCapitaPlannedTag: string;
	notReportedLabel: string;
	heldBackShortAlt: string;
	heldBackDiffAlt: string;
	rows: readonly CourseTableRow[];
	planningPopLegend: string | null;
	planningPopLegendSegments?: readonly TermTextSegment[];
	csvHref: string;
	csvFileName: string;
	csvLabel: string;
}

export interface StatementCourseView {
	idPrefix: string;
	captionTitle: string;
	altSentence: string;
	/** Optional one-sentence description rendered below the caption. */
	description?: string;
	legendActual: string;
	/** Optional legend entry for planned bars (omitted on actual-only series). */
	legendPlanned?: string;
	legendPlanning?: string;
	hasAnyPlanning?: boolean;
	legendHeldBack?: string;
	hasAnyHeldBack?: boolean;
	legendCorrected?: string;
	hasAnyCorrected?: boolean;
	legendComposition?: string;
	hasAnyCompositionChange?: boolean;
	/** Optional plain-text summary below the SVG listing years with changed composition (e.g. Neu-M4). */
	compositionNote?: string;
	/** Optional plain-text summary below the SVG explaining empty bars for missing years (e.g. Neu-M3). */
	emptyBarsNote?: string;
	/** Optional census-break vertical dividers positioned between `year - 1` and `year`. */
	censusBreaks?: readonly ChartBreakMarker[];
	legendCensusBreak?: string;
	/** Optional verbatim break sentences rendered directly below the chart. */
	breakNotes?: readonly ChartBreakNote[];
	/** Optional pre-formatted y-axis reference ticks (left axis + light gridlines). */
	yTicks?: readonly ChartYTick[];
	/** Shorter layout for compact multi-chart grids. */
	compact?: boolean;
	/** Colour slot for the chart's bars and legend ("neutral" for root, area slot below). */
	colorSlot?: ChartSlot;
	/** Two-panel mode on root trend page: income + expenses above, signed result below. */
	showIncomeAndResult?: boolean;
	panelIncomeExpensesLabel?: string;
	panelResultLabel?: string;
	legendIncome?: string;
	legendExpenses?: string;
	legendSurplus?: string;
	legendDeficit?: string;
	slots: readonly OverviewChartSlotInput[];
}

export interface TrendPartSparkPoint {
	fiscalYear: number;
	role: string;
	isActual: boolean;
	x: number;
	y: number;
}

export interface TrendPartItem {
	id: string;
	label: string;
	labelLang?: string;
	printedLabel?: string;
	printedLabelLang?: string;
	href: string;
	colorSlot?: ChartSlot;
	actualLabel: string | null;
	actualYear?: number | null;
	actualAmountEur?: number | null;
	actualIsProvisional?: boolean;
	actualShort: string | null;
	actualExact: string | null;
	actualHeldBack: boolean;
	plannedLabel: string | null;
	plannedYear?: number | null;
	plannedAmountEur?: number | null;
	plannedShort: string | null;
	plannedExact: string | null;
	plannedHeldBack: boolean;
	notReportedLabel?: string;
	heldBackShortAlt: string;
	sparkPaths: readonly string[];
	sparkPoints: readonly TrendPartSparkPoint[];
	sparkAlt: string;
}

export type HistorySeriesKind = "stat" | "stat-alt" | "accounts" | "overview-result" | "plan";

export interface HistoryPoint {
	year: number;
	value: number | null;
	display: string | null;
	exact: string | null;
	markAlt: string;
	isPlan?: boolean;
	isGap?: boolean;
}

export interface HistorySeries {
	id: string;
	label: string;
	unitLabel: string;
	colorSlot: ChartSlot;
	colorShade: ShadeStep;
	lineStyle: "solid" | "dashed" | "dotted";
	markerShape: "circle" | "square" | "diamond" | "triangle";
	seriesKind: HistorySeriesKind;
	/** Standalone points (e.g. planned year) are never connected by a line to results. */
	connectLine: boolean;
	breakYears: readonly number[];
	gapYears: readonly number[];
	points: readonly HistoryPoint[];
}

export interface HistoryGapRange {
	fromYear: number;
	toYear: number;
	label: string;
}

export interface HistoryChartPanel {
	id: string;
	title?: string;
	unitLabel: string;
	yTicks: readonly ChartYTick[];
	series: readonly HistorySeries[];
	breaks: readonly ChartBreakMarker[];
	gapYears: readonly number[];
	gapRange?: HistoryGapRange | null;
}

export interface HistoryChartModel {
	captionTitle: string;
	description: string;
	altSentence: string;
	years: readonly number[];
	panels: readonly HistoryChartPanel[];
	breakNotes: readonly ChartBreakNote[];
	gapNote?: string | null;
	hasPlanMarkers: boolean;
	hasAccountsSeries: boolean;
	hasGapLabels: boolean;
}

/** Formatted figure paired with its exact form and unit label. */
export interface FormattedStatValue {
	display: string;
	exact: string;
	unitLabel: string;
}

/** Cell state distinguishing a real value, a mid-series missing gap ("fehlt"), and before/after coverage ("–"). */
export type HistoryCell =
	| { state: "value"; formatted: FormattedStatValue }
	| { state: "missing" }
	| { state: "not_collected"; alt?: string };

export interface DebtHistoryTableColumn {
	key: string;
	label: string;
	labelLang?: string;
	/** True when this column stands clearly apart from the core-budget total (e.g. enterprises, never added). */
	apart?: boolean;
	/** True when this column holds the main core-budget total (rendered bold). */
	isTotal?: boolean;
}

export interface DebtHistoryColumnGroup {
	label: string;
	span: number;
	apart?: boolean;
}

export interface DebtHistoryTableRow {
	year: number;
	/** Optional status / source cell shown beside the year when schedule data combines multiple sources. */
	statusLabel?: string;
	statusHref?: string;
	cells: readonly HistoryCell[];
	breakNotes: readonly string[];
	/** Compact numbered break references ("Bruch 1" / "Break 1") pointing to the chart's break list below. */
	breakRefs?: readonly { num: number; label: string }[];
}

export interface DebtMaturityBucket {
	key: "lt_1y" | "1_5y" | "gt_5y";
	label: string;
	amountEur: number;
	amountShort: string;
	amountExact: string;
	/** Share in [0, 1] used to scale the bar segment, or null when printed parts and sum disagree. */
	share: number | null;
	shareLabel: string | null;
}

export interface DebtMaturityModel {
	fiscalYear: number;
	heading: string;
	sentence: string;
	/** Concise lead above the visual bar & list naming scope and total without repeating bucket amounts. */
	barLead?: string;
	totalEur: number;
	totalShort: string;
	totalExact: string;
	barAriaLabel: string;
	buckets: readonly DebtMaturityBucket[];
	/** Optional printed-sum discrepancy disclosure using the known whole-diff notice pattern. */
	diffDisclosure?: FoldableCorrectionDisclosure | null;
	sourceLabel?: string;
	sourceHref?: string;
}

export interface DebtScheduleSourceLink {
	label: string;
	href: string;
	sha256?: string;
}

export interface DebtHistorySection {
	heading: string;
	sentence: string;
	chart: HistoryChartModel;
	sharedYearDiffNote?: string | null;
	nonPublicNote?: string | null;
	columns: readonly DebtHistoryTableColumn[];
	/** Optional grouped header row separating core budget from municipal enterprises (never added). */
	columnGroups?: readonly DebtHistoryColumnGroup[];
	/** Optional column label for per-row status/source when schedules combine statistics, accounts and plans. */
	statusColLabel?: string;
	/** Optional printed footnotes for separated enterprise rows (e.g. dissolved enterprise). */
	enterpriseFootnotes?: readonly string[];
	/** Optional maturity breakdown for the newest audited accounts (investment loans by remaining term). */
	maturity?: DebtMaturityModel | null;
	/** Optional document links for budget schedules alongside external finance-statistics publishers. */
	scheduleSources?: readonly DebtScheduleSourceLink[];
	/** Optional source line naming the documents municipal enterprise columns come from (S4). */
	enterpriseSourcesPrefix?: string;
	enterpriseSources?: readonly DebtScheduleSourceLink[];
	tableTitle: string;
	tableRegionLabel: string;
	tableCaption: string;
	tableRows: readonly DebtHistoryTableRow[];
	hasAnyBreaks: boolean;
	sourceKeys: readonly string[];
	csvHref: string;
	csvFileName: string;
}

export interface ReservesTableColumn {
	key: string;
	label: string;
	labelLang?: string;
	isTotal?: boolean;
}

export interface ReservesTableRow {
	year: number;
	cells: readonly HistoryCell[];
}

export interface ReservesHistorySection {
	sectionId: string;
	heading: string;
	answerSentence: string;
	explainerSentence: string;
	provisionsSentence: string | null;
	chart: HistoryChartModel;
	columns: readonly ReservesTableColumn[];
	tableTitle: string;
	tableSummary: string;
	tableRegionLabel: string;
	tableCaption: string;
	tableRows: readonly ReservesTableRow[];
	sources: readonly CashSourceItem[];
	csvHref: string;
	csvFileName: string;
	csvLabel: string;
	csvMeta: string;
}

/** One data point on a step-chart series (null leaves a gap, never zero). */
export interface StepSeriesPoint {
	year: number;
	value: number | null;
	display: string | null;
	exact: string | null;
	markAlt: string;
	sourceKind?: "statistics" | "bylaw";
	sourceLabel?: string;
	page?: number;
}

/** One line series on a step chart. */
export interface StepChartSeries {
	code: string;
	label: string;
	unitLabel: string;
	colorSlot: ChartSlot;
	colorShade: ShadeStep;
	lineStyle: "solid" | "dashed" | "dotted";
	markerShape: "circle" | "square" | "diamond";
	breakYears?: readonly number[];
	points: readonly StepSeriesPoint[];
}

/** Source transition marker on a step chart crossing between two sources. */
export interface StepSourceTransition {
	year: number;
	label: string;
	/** What the hollow marks after the change of source stand for. */
	markerLegend: string;
	note: string;
	statSource: string;
	bylawSource: string;
	statLastYear: number;
	bylawFirstYear: number;
	overlapYears: readonly number[];
	verifiedExact: boolean;
}

export type CashSeriesKind = "accounts" | "provisional" | "plan" | "original_plan";

export interface CashPoint {
	year: number;
	value: number;
	displayShort: string;
	displayExact: string;
	seriesKind: CashSeriesKind;
	statusLabel: string;
	docSha256: string;
	docLabel: string;
	markAlt: string;
	breakBefore: boolean;
}

export interface CashTableRow {
	year: number;
	seriesKind: CashSeriesKind;
	statusLabel: string;
	docSha256: string;
	docHref: string;
	docLabel: string;
	change: number | null;
	openingBalance: number | null;
	otherOutflows: number | null;
	otherInflows: number | null;
	closingBalance: number | null;
	changeText: string | null;
	openingBalanceText: string | null;
	otherOutflowsText: string | null;
	otherInflowsText: string | null;
	closingBalanceText: string | null;
	note: string | null;
}

export interface CashNonComparableNote {
	docSha256: string;
	docLabel: string;
	docHref: string;
	text: string;
}

export interface CashBreakNote {
	number: number;
	fromYear: number;
	toYear: number;
	kind: string;
	docSha256: string;
	text: string;
}

export interface CashChartSeries {
	id: CashSeriesKind;
	label: string;
	points: CashPoint[];
}

export interface CashChartModel {
	captionTitle: string;
	altSentence: string;
	years: number[];
	yMin: number;
	yMax: number;
	yTicks: ChartYTick[];
	hasZeroBaseline: boolean;
	hasNegativeValues: boolean;
	series: CashChartSeries[];
	breakYears: number[];
	breaks: CashBreakNote[];
	legendAccounts: string;
	legendProvisional: string;
	legendPlanInForce: string;
	legendOriginalPlan: string;
	legendZeroLine: string;
}

export interface CashSourceItem {
	label: string;
	href: string;
	sha256: string;
}

export interface CashHistoryModel {
	heading: string;
	answerSentence: string;
	/** Optional one-sentence note on third-party funds held in the till (`third_party_closing`), omitted when absent. */
	thirdPartyNote?: string | null;
	latestAccountsPoint: CashPoint | null;
	latestPlanPoint: CashPoint | null;
	hasNegativePlannedBalance: boolean;
	negativePlanNote: string | null;
	hasOriginalPlanStretch: boolean;
	hasAccountsMissingDetailRows: boolean;
	chart: CashChartModel;
	tableSummary: string;
	tableCaption: string;
	tableRegionLabel: string;
	rows: CashTableRow[];
	breaks: CashBreakNote[];
	nonComparableNotes: CashNonComparableNote[];
	sources: CashSourceItem[];
	csvHref: string;
	csvFileName: string;
}

export interface InvestmentsTableRow {
	key: "investing_in" | "investing_out" | "investing" | "borrowing" | "repayment";
	label: string;
	amount: number | null;
	amountShort: string | null;
	amountExact: string | null;
	originalLabel?: string | null;
	missingLabel: string;
	isBalance: boolean;
}

export interface InvestmentsChartBar {
	key: "investing_in" | "investing_out" | "borrowing" | "repayment";
	group: "investments" | "loans";
	label: string;
	fullLabel: string;
	amount: number | null;
	amountShort: string | null;
	amountExact: string | null;
	originalLabel?: string | null;
	missingLabel: string;
	colorKind: "in" | "out";
}

export interface InvestmentsSummaryModel {
	sectionId: string;
	heading: string;
	supplementTag?: string | null;
	explanationText: string;
	glossaryHref: string;
	glossaryLabel: string;
	textureClass: "is-actual" | "is-plan";
	textureLegend: string;
	chartCaption: string;
	chartAlt: string;
	chartLegendIn: string;
	chartLegendOut: string;
	groupInvestmentsLabel: string;
	groupLoansLabel: string;
	bars: InvestmentsChartBar[];
	balanceLabel: string;
	balanceShort: string | null;
	balanceExact: string | null;
	balanceOriginalLabel?: string | null;
	missingLabel: string;
	hasAnyFigure: boolean;
	tableSummary: string;
	tableRegionLabel: string;
	tableCaption: string;
	tableColItem: string;
	tableColAmount: string;
	rows: InvestmentsTableRow[];
	csvHref: string;
	csvFileName: string;
	csvLabel: string;
	csvMeta: string;
	pageHref: string | null;
	pageLinkLabel: string | null;
	accountsHeldBackNote: string | null;
	accountsHeldBackPlanHref: string | null;
	accountsHeldBackPlanLabel: string | null;
}

export interface TrendInvestmentsChartSlot {
	year: number;
	status: "actual" | "plan" | "planning";
	href?: string;
	investingIn: number | null;
	investingInShort: string | null;
	investingOut: number | null;
	investingOutShort: string | null;
	borrowing: number | null;
	borrowingShort: string | null;
	repayment: number | null;
	repaymentShort: string | null;
	markAlt: string;
}

export interface TrendInvestmentsRow {
	year: number;
	isPlanning: boolean;
	href?: string;
	yearLinkAriaLabel?: string;
	statusLabel: string | null;
	statusText: string;
	investingInExact: string | null;
	investingOutExact: string | null;
	investingBalanceExact: string | null;
	borrowingExact: string | null;
	repaymentExact: string | null;
	sourceLabel: string;
	sourceHref?: string;
}

export interface PreparedTrendInvestments {
	hasAnyData: boolean;
	hasAnyPlanning: boolean;
	sectionId: string;
	heading: string;
	explanationText: string;
	glossaryHref: string;
	glossaryLabel: string;
	chartCaption: string;
	chartInvestmentsPanel: string;
	chartLoansPanel: string;
	chartAlt: string;
	chartLegendIn: string;
	chartLegendOut: string;
	legendActual: string;
	legendPlanned: string;
	legendPlanning: string;
	slots: TrendInvestmentsChartSlot[];
	tableSummary: string;
	tableRegionLabel: string;
	tableCaption: string;
	colYear: string;
	colInvestingIn: string;
	colInvestingOut: string;
	colInvestingBalance: string;
	colBorrowing: string;
	colRepayment: string;
	colSource: string;
	missingLabel: string;
	rows: TrendInvestmentsRow[];
	csvHref: string;
	csvFileName: string;
	csvLabel: string;
	csvMeta: string;
	noDataNote: string;
}

export interface InvestmentUnitItem {
	id: string;
	label: string;
	labelLang?: string;
	areaLabel: string | null;
	areaLabelLang?: string;
	areaPrintedLabel?: string;
	areaPrintedLabelLang?: string;
	colorSlot: ChartSlot;
	amount: number;
	amountShort: string;
	amountExact: string;
	share: number;
	shareLabel: string;
	href?: string;
}

export interface PreparedInvestmentUnits {
	heading: string;
	lead: string;
	diffNote: string | null;
	colUnit: string;
	colAmount: string;
	colShare: string;
	totalLabel: string;
	totalAmount: number;
	totalShort: string;
	totalExact: string;
	major: InvestmentUnitItem[];
	minor: InvestmentUnitItem[];
	minorSummary: string | null;
	minorNote: string | null;
	emptyNote: string;
}

export type ItemCourseBasis = "actual" | "plan" | "planning" | "original";

export interface ItemsCourseYearView {
	year: number;
	basis: ItemCourseBasis;
	basisLabel: string;
	basisShort: string;
	isCurrentYear: boolean;
	precisionEur: number;
	isRounded: boolean;
	roundedShort?: string;
}

export interface ItemsCourseSparkPoint {
	fiscalYear: number;
	basis: ItemCourseBasis;
	x: number;
	y: number;
}

export interface ItemsCourseCellView {
	year: number;
	basis: ItemCourseBasis;
	amount: number | null;
	amountShort: string | null;
	amountExact: string | null;
}

export interface ItemsCourseSummaryEntry {
	year: number;
	basis: ItemCourseBasis;
	label: string;
	amountShort: string;
	amountExact: string;
	isOriginal?: boolean;
}

export interface ItemsCourseSeriesView {
	id: string;
	itemCode: string | null;
	label: string;
	labelLang?: string;
	isOtherGroup: boolean;
	colorSlot: ChartSlot;
	colorShade?: ShadeStep;
	summaryEntries: ItemsCourseSummaryEntry[];
	cells: ItemsCourseCellView[];
	sparkPaths: string[];
	sparkPoints: ItemsCourseSparkPoint[];
	sparkAlt: string;
}

export interface PreparedItemsCourse {
	show: boolean;
	heading: string;
	lead: string;
	/** Plain-language note naming any year whose single accounts were dropped by a supplement. */
	droppedYearsNote: string | null;
	/** Plain-language note explaining trailing "…" on labels cut off in the source plan (when not already shown above). */
	truncatedLabelNote: string | null;
	tableSummary: string;
	tableCaption: string;
	tableRegionLabel: string;
	colPosition: string;
	colAccount: string;
	showAccountCol: boolean;
	legendActual: string;
	legendPlan: string;
	legendPlanning: string;
	hasAnyPlan: boolean;
	hasAnyPlanning: boolean;
	years: ItemsCourseYearView[];
	items: ItemsCourseSeriesView[];
	csvHref: string;
	csvFileName: string;
	csvLabel: string;
	csvMeta: string;
}

// ---------------------------------------------------------------------------
// Explanation section ("What is behind this figure?")
// ---------------------------------------------------------------------------

export interface ExplainAmount {
	short: string;
	exact: string;
}

export type InlineSegment =
	| { kind: "text"; value: string }
	| { kind: "amount"; short: string; exact: string }
	| { kind: "term"; term: TermPopoverData };

export interface ExplainCompositionItem {
	everydayName: string;
	everydayLang?: string;
	printedLabel?: string;
	printedLabelLang?: string;
	amount: ExplainAmount;
	shareLabel?: string;
}

export interface ExplainCoverageItem {
	everydayName: string;
	everydayLang?: string;
	everydaySegments?: TermTextSegment[];
	printedLabel?: string;
	printedLabelLang?: string;
	amount: ExplainAmount;
	isGeneralFunds: boolean;
}

export interface ExplainKindMover {
	everydayName: string;
	everydayLang?: string;
	printedLabel?: string;
	printedLabelLang?: string;
	amount: ExplainAmount;
	isOther: boolean;
}

export interface ExplainChildMover {
	label: string;
	labelLang?: string;
	href?: string;
	amount: ExplainAmount;
}

export interface ExplainChildShift {
	label: string;
	labelLang?: string;
	href?: string;
	detailSegments: InlineSegment[];
}

export interface ExplainBridgeSubRow {
	kind: "interest_received" | "interest_paid";
	label: string;
	amount: ExplainAmount;
}

export interface ExplainBridgeRow {
	kind: string;
	label: string;
	labelSegments?: TermTextSegment[];
	noteSegments: InlineSegment[];
	amount: ExplainAmount;
	isSubtotal: boolean;
	isTotal: boolean;
	subRows?: ExplainBridgeSubRow[];
}

export interface ExplainBridgeChartStep {
	kind: "ordinary_income" | "ordinary_expenses" | "financial_result" | "internal_charges" | "result";
	label: string;
	amount: number;
	amountShort: string;
	amountExact: string;
	start: number;
	end: number;
	isTotal: boolean;
}

export interface ExplainBridgeChart {
	idPrefix: string;
	caption: string;
	altSentence: string;
	legendPositive: string;
	legendNegative: string;
	textureClass: "is-actual" | "is-plan";
	textureLegend: string;
	expensesColorSlot: ChartSlot;
	steps: ExplainBridgeChartStep[];
}

export interface ExplainChange {
	heading: string;
	available: boolean;
	unavailableNote: string | null;
	unavailableSegments?: TermTextSegment[] | null;
	summarySegments: InlineSegment[];
	kindsLead: string;
	kindMovers: ExplainKindMover[];
	childrenLead: string;
	childMovers: ExplainChildMover[];
	shiftsLead: string;
	childShifts: ExplainChildShift[];
}

export interface ExplainProps {
	headingId: string;
	heading: string;
	composition: {
		heading: string;
		introSegments: InlineSegment[] | null;
		emptyNote: string | null;
		items: ExplainCompositionItem[];
		zeroOmittedSummary?: string | null;
		zeroOmittedNote: string | null;
		roundingDiffSummary?: string | null;
		roundingDiffNote?: string | null;
	} | null;
	coverage: {
		heading: string;
		summarySegments: InlineSegment[];
		items: ExplainCoverageItem[];
	} | null;
	change: ExplainChange | null;
	bridge: {
		sectionId: string;
		heading: string;
		regionLabel: string;
		caption: string;
		tableSummary: string;
		colStep: string;
		colAmount: string;
		totalSrPrefix: string;
		chart: ExplainBridgeChart;
		rows: ExplainBridgeRow[];
		roundingDiffNote?: string | null;
		investmentsHref?: string;
		investmentsLinkLabel?: string;
	};
}

// ---------------------------------------------------------------------------
// Notices (corrections, supplements, refiles, census breaks)
// ---------------------------------------------------------------------------

export type CorrectionKind = "amend" | "refile" | "zero_table";

export interface CorrectionNoticeLine {
	kind?: CorrectionKind;
	contextUnitName?: string;
	contextUnitLang?: string;
	contextStatement?: string;
	beforePage: string;
	pageLabel: string;
	pageHref: string;
	pageAriaLabel: string;
	afterPageBeforeQuote: string;
	quotedText?: string;
	quotedLang?: string;
	afterQuote: string;
	note: string;
	noteLang?: string;
}

export interface SummaryUnitLink {
	/** The unit the link leads to, so that a cause names only the units it touches. */
	unit?: { slug: string; level: string; key: string | null };
	label: string;
	labelLang?: string;
	href: string;
	ariaLabel?: string;
}

export interface CorrectionDataLink {
	href: string;
	label: string;
	ariaLabel: string;
}

export interface MovedRefileLine {
	beforePage: string;
	pageLabel: string;
	pageHref: string;
	pageAriaLabel: string;
	betweenPageAndUnit: string;
	unitLabel: string;
	unitLabelLang?: string;
	unitHref: string;
	afterUnit: string;
}

export interface CorrectionTableRow {
	kind: CorrectionKind;
	rowLabel: string;
	rowLabelLang?: string;
	printedText: string;
	printedLang?: string;
	shownText: string;
	shownLang?: string;
	pageLabel: string;
	pageHref: string;
	pageAriaLabel: string;
}

export interface FoldableCorrectionGroupEntry {
	id: string;
	domKey?: string;
	year?: number;
	years?: readonly number[];
	docPlanYear?: number;
	docLabel: string;
	title?: string;
	titleLang?: string;
	explanation: string;
	explanationLang?: string;
	impactSuffix?: string;
	unitLinks?: readonly SummaryUnitLink[];
	rows: readonly CorrectionTableRow[];
}

export interface FoldableCorrectionDisclosure {
	summary: string;
	placement: "above" | "below";
	isWholeDiff?: boolean;
	groups: readonly FoldableCorrectionGroupEntry[];
	plainNotes: readonly string[];
	dataLinks: readonly CorrectionDataLink[];
	tableHeaders: {
		row: string;
		printed: string;
		shown: string;
		page: string;
	};
	tableAriaLabel: string;
	affectedUnitsPrefix: string;
}

export interface SupplementNoticeLink {
	href: string;
	label: string;
	compactLabel?: string;
	external: boolean;
	kind: "supplement-page" | "supplement-doc" | "original-doc";
}

export interface SupplementChangeItem {
	label: string;
	labelLang?: string;
	/** Locale-independent semantic identity for cross-section dedup. */
	dedupKey?: string;
	inForceText: string;
	originalText: string;
	diffText: string | null;
	isDropped?: boolean;
	isDerived?: boolean;
	isTaxOverviewRounded?: boolean;
	absDelta: number;
	formattedLine: string;
	compactLine?: string;
}

export interface SupplementFoldRow {
	label: string;
	labelLang?: string;
	originalText: string;
	inForceText: string;
	diffText: string;
	isDerived?: boolean;
	isDropped?: boolean;
	noteSuffix?: string;
}

export interface SupplementFoldGroup {
	heading: string;
	rows: SupplementFoldRow[];
}

export interface SupplementNoticeData {
	planYear: number;
	supplementNumber: number;
	lead: string;
	leadSegments?: TermTextSegment[];
	entryLead?: string;
	entryFoldSummary?: string;
	foldSummary?: string;
	foldTableCaption?: string;
	foldTableHeaders?: {
		name: string;
		original: string;
		inForce: string;
		diff: string;
	};
	groups?: SupplementFoldGroup[];
	multiYearLabel?: string;
	compactLead?: string;
	compactText?: string;
	originallySummary?: string;
	derivedNote?: string;
	derivedNoteSegments?: TermTextSegment[];
	droppedItemsNote?: string;
	topChanges: SupplementChangeItem[];
	allChanges: SupplementChangeItem[];
	allChangesSummary?: string;
	compactAllChangesSummary?: string;
	links: SupplementNoticeLink[];
}

/** Pre-formatted census-break note parts when a per-resident series crosses a census transition. */
export interface PerCapitaCensusBreakProps {
	summary: string;
	beforeBases: string;
	bases: string;
	basesLang: string | undefined;
	afterBases: string;
}

function normalizeNoticeCompareText(text: string): string {
	return text.replaceAll("\u00a0", " ").replace(/\s+/g, " ").trim();
}

const COMPARE_CONJUNCTION_RE = /\b(?:statt(?:\s+ursprünglich)?|instead of(?:\s+originally)?)\b/gi;
const TRAILING_AMOUNT_RE =
	/([+−-]?€?\s*\d[\d.,]*(?:\s*(?:Mrd\.|Mio\.|Tsd\.|billion|million|thousand|B|M|k))?(?:\s*€)?)\s*$/;
const LEADING_AMOUNT_RE =
	/^\s*([+−-]?€?\s*\d[\d.,]*(?:\s*(?:Mrd\.|Mio\.|Tsd\.|billion|million|thousand|B|M|k))?(?:\s*€)?)/;

/**
 * Detect any equal before/after strings around "statt" / "instead of" inside a
 * supplement notice text. Returns all offending pairs (empty when valid).
 */
export function findEqualSupplementNoticePairs(text: string): { left: string; right: string; snippet: string }[] {
	const clean = normalizeNoticeCompareText(text);
	const violations: { left: string; right: string; snippet: string }[] = [];
	COMPARE_CONJUNCTION_RE.lastIndex = 0;
	for (const match of clean.matchAll(COMPARE_CONJUNCTION_RE)) {
		const idx = match.index ?? 0;
		const before = clean.slice(0, idx).trimEnd();
		const after = clean.slice(idx + match[0].length).trimStart();
		const leftAmt = before.match(TRAILING_AMOUNT_RE)?.[1];
		const rightAmt = after.match(LEADING_AMOUNT_RE)?.[1];
		if (leftAmt && rightAmt) {
			const normLeft = normalizeNoticeCompareText(leftAmt);
			const normRight = normalizeNoticeCompareText(rightAmt);
			if (normLeft === normRight) {
				violations.push({ left: normLeft, right: normRight, snippet: `${normLeft} ${match[0]} ${normRight}` });
			}
			continue;
		}
		const leftClause =
			before
				.split(/[:;,.]/)
				.pop()
				?.trim() ?? "";
		const rightClause = after.split(/[;(,.]/)[0]?.trim() ?? "";
		if (leftClause && rightClause && leftClause === rightClause) {
			violations.push({ left: leftClause, right: rightClause, snippet: `${leftClause} ${match[0]} ${rightClause}` });
		}
	}
	return violations;
}

/**
 * Build-time guard: fail immediately if any supplement notice prints two equal
 * strings around "statt" / "instead of" or carries identical before/after text.
 */
export function assertNoEqualSupplementNoticeStrings(notice: SupplementNoticeData, context?: string): void {
	const where = context ? ` (${context}, year ${notice.planYear})` : ` (year ${notice.planYear})`;
	const checkText = (field: string, value: string | undefined) => {
		if (!value) return;
		const bad = findEqualSupplementNoticePairs(value);
		if (bad.length > 0) {
			throw new Error(`Supplement notice${where} printed equal strings in ${field}: "${bad[0].snippet}" ("${value}")`);
		}
	};
	checkText("lead", notice.lead);
	checkText("compactText", notice.compactText);
	checkText("originallySummary", notice.originallySummary);
	const seenItems = new Set<SupplementChangeItem>([...notice.topChanges, ...notice.allChanges]);
	for (const item of seenItems) {
		if (
			!item.isDropped &&
			normalizeNoticeCompareText(item.inForceText) === normalizeNoticeCompareText(item.originalText)
		) {
			throw new Error(
				`Supplement notice${where} has identical before/after for "${item.label}": "${item.inForceText}"`,
			);
		}
		checkText(`item "${item.label}" formattedLine`, item.formattedLine);
		checkText(`item "${item.label}" compactLine`, item.compactLine);
	}
}

// ---------------------------------------------------------------------------
// Sources
// ---------------------------------------------------------------------------

/** One publisher dataset file link on a source card. */
export interface SourceFileLink {
	url: string;
	label: string;
	host: string;
}

/** Prepared source attribution entry shared across overview and appendix pages. */
export interface SourceCard {
	key: string;
	title: string;
	publisher: string;
	address: string;
	host: string;
	licence: string;
	licenceInfo: LicenceInfo;
	isCc0: boolean;
	linkLabel: string;
	licenceTemplate: string;
	licenceNote: string;
	files: readonly SourceFileLink[];
	filesSummary: string | null;
	changeNote: string;
}

export interface SupplementSourceItem {
	label: string;
	labelSegments?: TermTextSegment[];
	shortTag?: string;
	shortTagSegments?: TermTextSegment[];
	officialUrl: string;
	linkLabel: string;
	pageHref: string;
	pageLinkLabel: string;
}

/** Inline official-document link carried on section source lines. */
export interface OfficialDocumentLink {
	href: string;
	label: string;
	leavingNotice: string;
}

// ---------------------------------------------------------------------------
// Neutral statement shape (one organisation's or municipality's statement)
// ---------------------------------------------------------------------------

export type StatementBasis = "plan" | "actual" | "provisional";

export interface StatementSubject {
	name: string;
	nameLang?: string;
}

export interface StatementNoticesView {
	correctionsAbove?: FoldableCorrectionDisclosure | null;
	correctionsBelow?: FoldableCorrectionDisclosure | null;
	supplement?: SupplementNoticeData | null;
	censusBreak?: PerCapitaCensusBreakProps | null;
}

/**
 * Neutral statement view shared across datasets (municipal budget, municipal
 * enterprises, associations). Adapters turn read-API answers into this shape;
 * components render its sections without knowing which dataset produced it.
 */
export interface StatementView {
	subject: StatementSubject;
	year: number;
	basis: StatementBasis;
	totals?: readonly TotalsStripItem[];
	parts?: StatementPartsView;
	course?: StatementCourseView;
	courseTable?: CourseTableModel;
	compare?: StatementCompareTableView;
	tables?: readonly StatementTableView[];
	notices?: StatementNoticesView;
	sources?: readonly SourceCard[];
}
