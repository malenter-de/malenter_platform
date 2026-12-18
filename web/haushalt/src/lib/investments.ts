// Pure domain and presentation helpers for investments and loans (FinancialFigures
// and financial_kinds): reads exact amounts straight from frozen API answers
// (annual accounts' `accounts.financial` or a node's `financial` / `financial_kinds`),
// never sums across nodes, and formats view models for year root sections,
// lower-level summary lines, the dedicated /{year}/investitionen/ (/en/{year}/investments/)
// page, and the root trend page's multi-year investments chart & table.
// Touches no filesystem or network.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import {
	dataDocumentRoute,
	glossaryAnchor,
	investmentsCsvFileName,
	investmentsRoute,
	tableCsvDataHref,
	trendInvestmentsCsvFileName,
	type YearViewMode,
} from "../i18n/routes.ts";
import type { AnnualAccounts, Budget, FinancialFigures, FiscalYear, KindFigures, Node } from "./api/index.ts";
import {
	type ColumnRef,
	escapeCsvCell,
	getNavigableYears,
	getPlanningYears,
	hasAccountsResult,
	hasPlanActualColumn,
	type PageBasis,
	resolveInvestmentsPageBasis,
} from "./budget.ts";
import type { PlanSnapshot } from "./compare.ts";
import { formatEuroExact, formatEuroShort, formatSignedChange, formatSignedChangeExact } from "./format.ts";
import { fill } from "./text.ts";

const MINUS = "\u2212";

function typographicMinus(text: string): string {
	return text.replaceAll("-", MINUS);
}

function fmtExact(val: number | null, locale: Locale, signed = false): string | null {
	if (val === null) return null;
	return typographicMinus(signed ? formatSignedChangeExact(val, locale) : formatEuroExact(val, locale));
}

function fmtShort(val: number | null, locale: Locale, signed = false): string | null {
	if (val === null) return null;
	return typographicMinus(signed ? formatSignedChange(val, locale) : formatEuroShort(val, locale));
}

/** Return the FinancialFigures entry matching `(fiscalYear, role)`, or null if absent. */
export function getColumnFinancial(
	financial: readonly FinancialFigures[] | undefined,
	col: ColumnRef,
): FinancialFigures | null {
	if (!financial || financial.length === 0) return null;
	return financial.find((entry) => entry.fiscal_year === col.fiscalYear && entry.role === col.role) ?? null;
}

/** Whether a FinancialFigures record carries at least one non-null investment or loan figure. */
export function hasAnyInvestmentFigure(fig: FinancialFigures | null | undefined): boolean {
	if (!fig) return false;
	return (
		fig.investing_in !== null ||
		fig.investing_out !== null ||
		fig.investing !== null ||
		fig.borrowing !== null ||
		fig.repayment !== null
	);
}

export interface ResolvedRootFinancial {
	figures: FinancialFigures | null;
	sourceKind: "accounts" | "plan" | "accounts-held-back";
	isActual: boolean;
	basis: PageBasis;
}

/**
 * Resolve the whole budget's (root) FinancialFigures for a fiscal year and view:
 * - On default view of an actual year with released `accounts.financial`, reads annual accounts verbatim.
 * - On default view of an accounts-only actual year whose `accounts.financial` is null, NEVER passes off
 *   planned figures as actual (`figures: null`, `sourceKind: "accounts-held-back"`).
 * - Otherwise reads `rootNode.financial` at `col` verbatim (never sums across children).
 */
export function resolveRootFinancial(
	entry: FiscalYear,
	view: YearViewMode,
	rootNode: Node | null,
	col: ColumnRef,
): ResolvedRootFinancial {
	const basis = resolveInvestmentsPageBasis(entry, view);
	if (view === "default" && entry.status === "actual") {
		if (entry.accounts?.financial != null) {
			return {
				figures: entry.accounts.financial,
				sourceKind: "accounts",
				isActual: true,
				basis,
			};
		}
		if (hasPlanActualColumn(entry)) {
			return {
				figures: getColumnFinancial(rootNode?.financial, col),
				sourceKind: "plan",
				isActual: true,
				basis,
			};
		}
		if (hasAccountsResult(entry)) {
			// Annual accounts released result statement only (financial statement held back):
			// never pass off planned figures as actual.
			return {
				figures: null,
				sourceKind: "accounts-held-back",
				isActual: true,
				basis,
			};
		}
	}
	return {
		figures: getColumnFinancial(rootNode?.financial, col),
		sourceKind: "plan",
		isActual: false,
		basis,
	};
}

export interface InvestmentsTableRow {
	key: "investing_in" | "investing_out" | "investing" | "borrowing" | "repayment";
	label: string;
	amount: number | null;
	amountShort: string | null;
	amountExact: string | null;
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
	missingLabel: string;
	colorKind: "in" | "out";
}

export interface InvestmentsSummaryModel {
	sectionId: string;
	heading: string;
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

/** Build the pre-formatted view model for InvestmentsSummary.svelte (single fiscal year, root or dedicated page). */
export function prepareInvestmentsSummaryModel(params: {
	figures: FinancialFigures | null;
	fiscalYear: number;
	isActual: boolean;
	locale: Locale;
	includePageLink?: boolean;
	pageHref?: string;
	accountsHeldBack?: boolean;
	plannedPageHref?: string | null;
}): InvestmentsSummaryModel {
	const {
		figures,
		fiscalYear,
		isActual,
		locale,
		includePageLink = false,
		pageHref,
		accountsHeldBack = false,
		plannedPageHref = null,
	} = params;
	const t = copy[locale];
	const inv = t.investments;
	const missing = t.lensView.notReported;
	const basisWord = isActual ? t.totalsStrip.basisActual : t.totalsStrip.basisPlanned;
	const textureClass: "is-actual" | "is-plan" = isActual ? "is-actual" : "is-plan";
	const textureLegend = isActual ? t.chartTextures.actual : t.chartTextures.plan;

	const investingIn = figures?.investing_in ?? null;
	const investingOut = figures?.investing_out ?? null;
	const investing = figures?.investing ?? null;
	const borrowing = figures?.borrowing ?? null;
	const repayment = figures?.repayment ?? null;

	const rows: InvestmentsTableRow[] = [
		{
			key: "investing_in",
			label: inv.labelInvestingIn,
			amount: investingIn,
			amountShort: fmtShort(investingIn, locale, false),
			amountExact: fmtExact(investingIn, locale, false),
			missingLabel: missing,
			isBalance: false,
		},
		{
			key: "investing_out",
			label: inv.labelInvestingOut,
			amount: investingOut,
			amountShort: fmtShort(investingOut, locale, false),
			amountExact: fmtExact(investingOut, locale, false),
			missingLabel: missing,
			isBalance: false,
		},
		{
			key: "investing",
			label: inv.labelInvestingBalance,
			amount: investing,
			amountShort: fmtShort(investing, locale, true),
			amountExact: fmtExact(investing, locale, true),
			missingLabel: missing,
			isBalance: true,
		},
		{
			key: "borrowing",
			label: inv.labelBorrowing,
			amount: borrowing,
			amountShort: fmtShort(borrowing, locale, false),
			amountExact: fmtExact(borrowing, locale, false),
			missingLabel: missing,
			isBalance: false,
		},
		{
			key: "repayment",
			label: inv.labelRepayment,
			amount: repayment,
			amountShort: fmtShort(repayment, locale, false),
			amountExact: fmtExact(repayment, locale, false),
			missingLabel: missing,
			isBalance: false,
		},
	];

	const bars: InvestmentsChartBar[] = [
		{
			key: "investing_in",
			group: "investments",
			label: inv.shortInvestingIn,
			fullLabel: inv.labelInvestingIn,
			amount: investingIn,
			amountShort: fmtShort(investingIn, locale, false),
			amountExact: fmtExact(investingIn, locale, false),
			missingLabel: missing,
			colorKind: "in",
		},
		{
			key: "investing_out",
			group: "investments",
			label: inv.shortInvestingOut,
			fullLabel: inv.labelInvestingOut,
			amount: investingOut,
			amountShort: fmtShort(investingOut, locale, false),
			amountExact: fmtExact(investingOut, locale, false),
			missingLabel: missing,
			colorKind: "out",
		},
		{
			key: "borrowing",
			group: "loans",
			label: inv.shortBorrowing,
			fullLabel: inv.labelBorrowing,
			amount: borrowing,
			amountShort: fmtShort(borrowing, locale, false),
			amountExact: fmtExact(borrowing, locale, false),
			missingLabel: missing,
			colorKind: "in",
		},
		{
			key: "repayment",
			group: "loans",
			label: inv.shortRepayment,
			fullLabel: inv.labelRepayment,
			amount: repayment,
			amountShort: fmtShort(repayment, locale, false),
			amountExact: fmtExact(repayment, locale, false),
			missingLabel: missing,
			colorKind: "out",
		},
	];

	const altParts = rows.map((r) => `${r.label} ${r.amountShort ?? r.missingLabel}`);
	const chartAlt = `${fill(inv.chartAltPrefix, { year: fiscalYear })} ${altParts.join("; ")}.`;

	const csvLines = [
		[inv.csvColItem, inv.csvColAmountEur].map(escapeCsvCell).join(","),
		...rows.map((r) => [r.label, r.amount !== null ? String(r.amount) : ""].map(escapeCsvCell).join(",")),
	];
	const csvText = `\uFEFF${csvLines.join("\n")}\n`;

	return {
		sectionId: inv.sectionId,
		heading: fill(inv.sectionHeading, { year: fiscalYear }),
		explanationText: inv.resultVsFinancialNote,
		glossaryHref: glossaryAnchor(locale, "finanzplan"),
		glossaryLabel: fill(t.ui.glossaryTermLink, { term: inv.financialPlanGlossaryTerm }),
		textureClass,
		textureLegend,
		chartCaption: fill(inv.chartCaption, { year: fiscalYear, basis: basisWord }),
		chartAlt,
		chartLegendIn: inv.chartLegendIn,
		chartLegendOut: inv.chartLegendOut,
		groupInvestmentsLabel: inv.groupInvestments,
		groupLoansLabel: inv.groupLoans,
		bars,
		balanceLabel: inv.labelInvestingBalance,
		balanceShort: fmtShort(investing, locale, true),
		balanceExact: fmtExact(investing, locale, true),
		missingLabel: missing,
		hasAnyFigure: hasAnyInvestmentFigure(figures),
		tableSummary: inv.tableSummary,
		tableRegionLabel: fill(inv.tableRegionLabel, { year: fiscalYear }),
		tableCaption: fill(inv.tableCaption, { year: fiscalYear }),
		tableColItem: inv.tableColItem,
		tableColAmount: inv.tableColAmount,
		rows,
		csvHref: tableCsvDataHref(csvText),
		csvFileName: investmentsCsvFileName(locale, fiscalYear),
		csvLabel: fill(inv.csvLabel, { year: fiscalYear }),
		csvMeta: inv.csvMeta,
		pageHref: includePageLink && pageHref ? pageHref : null,
		pageLinkLabel: includePageLink && pageHref ? fill(inv.sectionPageLink, { year: fiscalYear }) : null,
		accountsHeldBackNote: accountsHeldBack ? fill(inv.accountsHeldBackNote, { year: fiscalYear }) : null,
		accountsHeldBackPlanHref: accountsHeldBack && plannedPageHref ? plannedPageHref : null,
		accountsHeldBackPlanLabel:
			accountsHeldBack && plannedPageHref ? fill(inv.accountsHeldBackPlanLink, { year: fiscalYear }) : null,
	};
}

export interface FinancialKindDetailRow {
	row: number;
	label: string;
	labelLang?: string;
	amount: number;
	amountExact: string;
}

export interface FinancialKindDetailGroup {
	id: "investing_in" | "investing_out" | "loans";
	heading: string;
	rows: FinancialKindDetailRow[];
}

const FEEDS_INVESTING_IN = 26;
const FEEDS_INVESTING_OUT = 34;
const FEEDS_LOANS = 43;

function buildFinancialKindGroups(
	kinds: readonly KindFigures[] | undefined,
	colIdx: number,
	locale: Locale,
): FinancialKindDetailGroup[] {
	if (!kinds || kinds.length === 0 || colIdx < 0) return [];
	const inv = copy[locale].investments;
	const dataLang = locale === "de" ? undefined : "de";

	const inRows: FinancialKindDetailRow[] = [];
	const outRows: FinancialKindDetailRow[] = [];
	const loanRows: FinancialKindDetailRow[] = [];

	for (const kind of kinds) {
		const amount = kind.amounts[colIdx] ?? null;
		if (amount === null) continue;
		const exact = fmtExact(amount, locale, false);
		if (exact === null) continue;
		const item: FinancialKindDetailRow = {
			row: kind.row,
			label: kind.label,
			labelLang: dataLang,
			amount,
			amountExact: exact,
		};
		if (kind.feeds === FEEDS_INVESTING_IN) {
			inRows.push(item);
		} else if (kind.feeds === FEEDS_INVESTING_OUT) {
			outRows.push(item);
		} else if (kind.feeds === FEEDS_LOANS) {
			loanRows.push(item);
		}
	}

	const groups: FinancialKindDetailGroup[] = [];
	if (inRows.length > 0) groups.push({ id: "investing_in", heading: inv.kindsGroupInvestingIn, rows: inRows });
	if (outRows.length > 0) groups.push({ id: "investing_out", heading: inv.kindsGroupInvestingOut, rows: outRows });
	if (loanRows.length > 0) groups.push({ id: "loans", heading: inv.kindsGroupLoans, rows: loanRows });
	return groups;
}

/** Extract investing and loan payment-kind rows from a plan node's `financial_kinds` for `col`. */
export function extractNodeInvestmentKinds(
	node: Node | null,
	col: ColumnRef,
	locale: Locale,
): FinancialKindDetailGroup[] {
	if (!node?.financial || !node.financial_kinds) return [];
	const idx = node.financial.findIndex((f) => f.fiscal_year === col.fiscalYear && f.role === col.role);
	return buildFinancialKindGroups(node.financial_kinds, idx, locale);
}

/** Extract investing and loan payment-kind rows from annual accounts' `financial` statement for the closing year. */
export function extractAccountsInvestmentKinds(
	accounts: AnnualAccounts | null,
	locale: Locale,
): FinancialKindDetailGroup[] {
	if (!accounts?.financial || accounts.financial.length === 0) return [];
	const idx = accounts.columns.findIndex((c) => c.fiscal_year === accounts.fiscal_year && c.role === "actual");
	return buildFinancialKindGroups(accounts.financial, idx, locale);
}

export interface LowerLevelInvestmentsLine {
	prefix: string;
	summaryText: string;
	linkHref: string;
	linkLabel: string;
}

/**
 * Build the compact one-line investments & loans summary for lower-level pages
 * (areas, groups, units, department root) after "Was steckt dahinter?".
 * Reads the node's own `financial` entry verbatim (never sums children).
 */
export function prepareLowerLevelInvestmentsLine(params: {
	node: Node;
	col: ColumnRef;
	fiscalYear: number;
	isActual: boolean;
	locale: Locale;
	investmentsHref: string;
}): LowerLevelInvestmentsLine {
	const { node, col, fiscalYear, isActual, locale, investmentsHref } = params;
	const t = copy[locale];
	const inv = t.investments;
	const missing = t.lensView.notReported;
	const basisWord = isActual ? t.totalsStrip.basisActual : t.totalsStrip.basisPlanned;
	const fig = getColumnFinancial(node.financial, col);

	const prefix = fill(inv.lowerLevelPrefix, { year: fiscalYear, basis: basisWord });
	const summaryText = hasAnyInvestmentFigure(fig)
		? fill(inv.lowerLevelSummary, {
				investingIn: fmtExact(fig?.investing_in ?? null, locale, false) ?? missing,
				investingOut: fmtExact(fig?.investing_out ?? null, locale, false) ?? missing,
				investing: fmtExact(fig?.investing ?? null, locale, true) ?? missing,
				borrowing: fmtExact(fig?.borrowing ?? null, locale, false) ?? missing,
				repayment: fmtExact(fig?.repayment ?? null, locale, false) ?? missing,
			})
		: inv.lowerLevelAllMissing;

	return {
		prefix,
		summaryText,
		linkHref: investmentsHref,
		linkLabel: fill(inv.lowerLevelLinkLabel, { year: fiscalYear }),
	};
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
	statusLabel: string | null;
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

/**
 * Prepare the multi-year whole-budget investments & loans chart, closed exact table
 * and CSV download for the root trend page (/verlauf/aufgabe/ and /en/trend/task/).
 * Includes both navigable years and planning years (after plan years), reading
 * accounts.financial or rootNode.financial verbatim with zero cross-node summing.
 */
export function prepareTrendInvestments(
	budget: Budget,
	plansByYear: ReadonlyMap<number, PlanSnapshot>,
	locale: Locale,
): PreparedTrendInvestments {
	const t = copy[locale];
	const ov = t.overview;
	const tr = t.trend;
	const inv = t.investments;
	const missing = t.lensView.notReported;

	const navigable = getNavigableYears(budget); // newest first
	const planning = getPlanningYears(budget); // oldest first

	interface YearRecord {
		year: number;
		status: "actual" | "plan" | "planning";
		href?: string;
		figures: FinancialFigures | null;
		sourceLabel: string;
		sourceHref?: string;
	}

	const buildRecord = (fy: FiscalYear): YearRecord => {
		const isPlanning = fy.status === "planning";
		const snap = plansByYear.get(fy.best.plan_year);
		const rootNode = snap?.taskIndex?.root ?? null;
		const col: ColumnRef = { fiscalYear: fy.fiscal_year, role: fy.best.role };

		if (isPlanning) {
			return {
				year: fy.fiscal_year,
				status: "planning",
				href: undefined,
				figures: getColumnFinancial(rootNode?.financial, col),
				sourceLabel: fill(ov.sourcePlanPlanning, { planYear: fy.best.plan_year }),
			};
		}

		const resolved = resolveRootFinancial(fy, "default", rootNode, col);
		const href = investmentsRoute(locale, fy.fiscal_year, "default");
		if (resolved.sourceKind === "accounts" && fy.accounts) {
			return {
				year: fy.fiscal_year,
				status: "actual",
				href,
				figures: resolved.figures,
				sourceLabel: fill(ov.sourceAccounts, { year: fy.fiscal_year }),
				sourceHref: dataDocumentRoute(locale, fy.accounts.sha256),
			};
		}
		if (resolved.sourceKind === "accounts-held-back" && fy.accounts) {
			return {
				year: fy.fiscal_year,
				status: "actual",
				href,
				figures: null,
				sourceLabel: fill(ov.sourceAccounts, { year: fy.fiscal_year }),
				sourceHref: dataDocumentRoute(locale, fy.accounts.sha256),
			};
		}
		return {
			year: fy.fiscal_year,
			status: resolved.isActual ? "actual" : "plan",
			href,
			figures: resolved.figures,
			sourceLabel: resolved.isActual
				? fill(ov.sourcePlanActual, { planYear: fy.best.plan_year })
				: fill(ov.sourcePlanPlanned, { planYear: fy.best.plan_year }),
		};
	};

	const navigableRecords = navigable.map(buildRecord);
	const planningRecords = planning.map(buildRecord);
	// Table order: navigable newest first, then planning years after plan years (oldest first).
	const tableRecords = [...navigableRecords, ...planningRecords];
	// Chart order: chronological oldest -> newest (navigable then planning).
	const chartRecords = [...[...navigableRecords].reverse(), ...planningRecords];

	const hasAnyData = tableRecords.some((r) => hasAnyInvestmentFigure(r.figures));
	const hasAnyPlanning = planningRecords.length > 0;

	const slots: TrendInvestmentsChartSlot[] = chartRecords.map((rec) => {
		const f = rec.figures;
		const statusText =
			rec.status === "planning"
				? tr.planningRowTag
				: rec.status === "actual"
					? t.totalsStrip.basisActual
					: t.totalsStrip.basisPlanned;
		const invInShort = fmtShort(f?.investing_in ?? null, locale, false);
		const invOutShort = fmtShort(f?.investing_out ?? null, locale, false);
		const borShort = fmtShort(f?.borrowing ?? null, locale, false);
		const repShort = fmtShort(f?.repayment ?? null, locale, false);
		const altParts = [
			`${inv.shortInvestingIn} ${invInShort ?? missing}`,
			`${inv.shortInvestingOut} ${invOutShort ?? missing}`,
			`${inv.shortBorrowing} ${borShort ?? missing}`,
			`${inv.shortRepayment} ${repShort ?? missing}`,
		];
		return {
			year: rec.year,
			status: rec.status,
			href: rec.href,
			investingIn: f?.investing_in ?? null,
			investingInShort: invInShort,
			investingOut: f?.investing_out ?? null,
			investingOutShort: invOutShort,
			borrowing: f?.borrowing ?? null,
			borrowingShort: borShort,
			repayment: f?.repayment ?? null,
			repaymentShort: repShort,
			markAlt: `${rec.year} (${statusText}): ${altParts.join(", ")}`,
		};
	});

	const rows: TrendInvestmentsRow[] = tableRecords.map((rec) => {
		const f = rec.figures;
		return {
			year: rec.year,
			isPlanning: rec.status === "planning",
			href: rec.href,
			statusLabel: rec.status === "planning" ? tr.planningRowTag : null,
			investingInExact: fmtExact(f?.investing_in ?? null, locale, false),
			investingOutExact: fmtExact(f?.investing_out ?? null, locale, false),
			investingBalanceExact: fmtExact(f?.investing ?? null, locale, true),
			borrowingExact: fmtExact(f?.borrowing ?? null, locale, false),
			repaymentExact: fmtExact(f?.repayment ?? null, locale, false),
			sourceLabel: rec.sourceLabel,
			sourceHref: rec.sourceHref,
		};
	});

	const csvHeader = [
		ov.csvColYear,
		inv.trendCsvColInvestingIn,
		inv.trendCsvColInvestingOut,
		inv.trendCsvColInvestingBalance,
		inv.trendCsvColBorrowing,
		inv.trendCsvColRepayment,
		ov.csvColSources,
	]
		.map(escapeCsvCell)
		.join(",");
	const csvBody = tableRecords.map((rec) => {
		const f = rec.figures;
		return [
			String(rec.year),
			f?.investing_in != null ? String(f.investing_in) : "",
			f?.investing_out != null ? String(f.investing_out) : "",
			f?.investing != null ? String(f.investing) : "",
			f?.borrowing != null ? String(f.borrowing) : "",
			f?.repayment != null ? String(f.repayment) : "",
			rec.sourceLabel,
		]
			.map(escapeCsvCell)
			.join(",");
	});
	const csvText = `\uFEFF${[csvHeader, ...csvBody].join("\n")}\n`;

	const chartAlt = `${inv.trendChartAltPrefix} ${slots.map((s) => s.markAlt).join("; ")}.`;

	return {
		hasAnyData,
		hasAnyPlanning,
		sectionId: inv.sectionId,
		heading: inv.trendHeading,
		explanationText: inv.resultVsFinancialNote,
		glossaryHref: glossaryAnchor(locale, "finanzplan"),
		glossaryLabel: fill(t.ui.glossaryTermLink, { term: inv.financialPlanGlossaryTerm }),
		chartCaption: inv.trendChartCaption,
		chartInvestmentsPanel: inv.trendChartInvestmentsPanel,
		chartLoansPanel: inv.trendChartLoansPanel,
		chartAlt,
		chartLegendIn: inv.chartLegendIn,
		chartLegendOut: inv.chartLegendOut,
		legendActual: t.chartTextures.actual,
		legendPlanned: t.chartTextures.plan,
		legendPlanning: t.chartTextures.planning,
		slots,
		tableSummary: inv.trendTableSummary,
		tableRegionLabel: inv.trendTableRegionLabel,
		tableCaption: inv.trendTableCaption,
		colYear: ov.tableColYear,
		colInvestingIn: inv.trendColInvestingIn,
		colInvestingOut: inv.trendColInvestingOut,
		colInvestingBalance: inv.trendColInvestingBalance,
		colBorrowing: inv.trendColBorrowing,
		colRepayment: inv.trendColRepayment,
		colSource: ov.tableColSources,
		missingLabel: missing,
		rows,
		csvHref: tableCsvDataHref(csvText),
		csvFileName: trendInvestmentsCsvFileName(locale),
		csvLabel: inv.trendCsvLabel,
		csvMeta: inv.csvMeta,
		noDataNote: inv.trendNoDataNote,
	};
}
