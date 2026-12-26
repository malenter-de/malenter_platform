// Presentation renderer for investments and loans (`getInvestments` and
// `SeriesList.investments_years`): reads pre-resolved financial figures, leaf
// investment units, and the release-time units-vs-root check directly from the
// read API and formats view models for year root sections, lower-level summary
// lines, `/{year}/investitionen/` (`/en/{year}/investments/`), and the root
// trend page's multi-year investments chart and table. Never sums units on the
// client or resolves root financial precedence in JavaScript.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import {
	dataDocumentRoute,
	glossaryAnchor,
	investmentsCsvFileName,
	investmentsRoute,
	supplementRoute,
	tableCsvDataHref,
	trendInvestmentsCsvFileName,
	unitRoute,
	type YearViewMode,
} from "../i18n/routes.ts";
import type {
	AnnualAccounts,
	FinancialFigures,
	Investments,
	InvestmentsTrendYear,
	InvestmentsView,
	KindFigures,
	Node,
} from "./api/index.ts";
import { type ColumnRef, escapeCsvCell, isPreliminaryFigureKind, type LensIndex, PICTURE_ANCHOR } from "./budget.ts";
import { type ChartSlot, nodeColour } from "./colours.ts";
import {
	formatEuroExact,
	formatEuroShort,
	formatOrdinal,
	formatShare,
	formatSignedChange,
	formatSignedChangeExact,
} from "./format.ts";
import { type AreaEnglishNames, resolveAreaEnglishName } from "./instance-config.ts";
import { requireRowBlock } from "./row-blocks.ts";
import { formatPlanWithSupplementLabel } from "./supplements.ts";
import { fill, normalizePrintedLabel } from "./text.ts";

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

/** Pick the active view (`default` or `planned`) from a `getInvestments` answer. */
export function selectInvestmentsView(inv: Investments, view: YearViewMode): InvestmentsView {
	if (view === "plan" && inv.planned) {
		return inv.planned;
	}
	return inv.default;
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

/** Build the pre-formatted view model for InvestmentsSummary.svelte (single fiscal year, root or dedicated page). */
export function prepareInvestmentsSummaryModel(params: {
	figures: FinancialFigures | null;
	fiscalYear: number;
	isActual: boolean;
	isProvisional?: boolean;
	locale: Locale;
	includePageLink?: boolean;
	pageHref?: string;
	accountsHeldBack?: boolean;
	plannedPageHref?: string | null;
	supplementNumber?: number | null;
}): InvestmentsSummaryModel {
	const {
		figures,
		fiscalYear,
		isActual,
		isProvisional = isActual && figures?.figure_kind === "preliminary_result",
		locale,
		includePageLink = false,
		pageHref,
		accountsHeldBack = false,
		plannedPageHref = null,
		supplementNumber = null,
	} = params;
	const t = copy[locale];
	const inv = t.investments;
	const missing = t.lensView.notReported;
	const basisWord = !isActual
		? t.totalsStrip.basisPlanned
		: isProvisional
			? t.totalsStrip.basisProvisional
			: t.totalsStrip.basisActual;
	const textureClass: "is-actual" | "is-plan" = isActual ? "is-actual" : "is-plan";
	const textureLegend = !isActual
		? t.chartTextures.plan
		: isProvisional
			? t.chartTextures.provisional
			: t.chartTextures.actual;

	const investingIn = figures?.investing_in ?? null;
	const investingOut = figures?.investing_out ?? null;
	const investing = figures?.investing ?? null;
	const borrowing = figures?.borrowing ?? null;
	const repayment = figures?.repayment ?? null;
	const rep = !isActual ? (figures?.replaced ?? null) : null;
	const origLabelFor = (cur: number | null, old: number | null | undefined, signed: boolean): string | null => {
		if (!rep || old === undefined || old === null || old === cur) return null;
		const exactAmt = fmtExact(old, locale, signed);
		return exactAmt ? fill(t.supplements.originally, { amount: exactAmt }) : null;
	};
	const anyFinancialChanged =
		rep !== null &&
		(origLabelFor(investingIn, rep.investing_in, false) !== null ||
			origLabelFor(investingOut, rep.investing_out, false) !== null ||
			origLabelFor(investing, rep.investing, true) !== null ||
			origLabelFor(borrowing, rep.borrowing, false) !== null ||
			origLabelFor(repayment, rep.repayment, false) !== null);
	const effectiveSuppNum = anyFinancialChanged ? (rep.supplement ?? supplementNumber ?? null) : null;
	const supplementTag =
		effectiveSuppNum !== null && effectiveSuppNum >= 1
			? fill(t.supplements.shortTag, { ordinal: formatOrdinal(effectiveSuppNum, locale) })
			: null;

	const rows: InvestmentsTableRow[] = [
		{
			key: "investing_in",
			label: inv.labelInvestingIn,
			amount: investingIn,
			amountShort: fmtShort(investingIn, locale, false),
			amountExact: fmtExact(investingIn, locale, false),
			originalLabel: origLabelFor(investingIn, rep?.investing_in, false),
			missingLabel: missing,
			isBalance: false,
		},
		{
			key: "investing_out",
			label: inv.labelInvestingOut,
			amount: investingOut,
			amountShort: fmtShort(investingOut, locale, false),
			amountExact: fmtExact(investingOut, locale, false),
			originalLabel: origLabelFor(investingOut, rep?.investing_out, false),
			missingLabel: missing,
			isBalance: false,
		},
		{
			key: "investing",
			label: inv.labelInvestingBalance,
			amount: investing,
			amountShort: fmtShort(investing, locale, true),
			amountExact: fmtExact(investing, locale, true),
			originalLabel: origLabelFor(investing, rep?.investing, true),
			missingLabel: missing,
			isBalance: true,
		},
		{
			key: "borrowing",
			label: inv.labelBorrowing,
			amount: borrowing,
			amountShort: fmtShort(borrowing, locale, false),
			amountExact: fmtExact(borrowing, locale, false),
			originalLabel: origLabelFor(borrowing, rep?.borrowing, false),
			missingLabel: missing,
			isBalance: false,
		},
		{
			key: "repayment",
			label: inv.labelRepayment,
			amount: repayment,
			amountShort: fmtShort(repayment, locale, false),
			amountExact: fmtExact(repayment, locale, false),
			originalLabel: origLabelFor(repayment, rep?.repayment, false),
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
			originalLabel: origLabelFor(investingIn, rep?.investing_in, false),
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
			originalLabel: origLabelFor(investingOut, rep?.investing_out, false),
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
			originalLabel: origLabelFor(borrowing, rep?.borrowing, false),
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
			originalLabel: origLabelFor(repayment, rep?.repayment, false),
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
		supplementTag,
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
		balanceOriginalLabel: origLabelFor(investing, rep?.investing, true),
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
		const block = requireRowBlock(kind, `financial kind row ${kind.row}`);
		if (block === "investing_in") {
			inRows.push(item);
		} else if (block === "investing_out") {
			outRows.push(item);
		} else if (block === "financing") {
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
	isProvisional?: boolean;
	locale: Locale;
	investmentsHref: string;
}): LowerLevelInvestmentsLine {
	const { node, col, fiscalYear, isActual, isProvisional = isActual, locale, investmentsHref } = params;
	const t = copy[locale];
	const inv = t.investments;
	const missing = t.lensView.notReported;
	const basisWord = !isActual
		? t.totalsStrip.basisPlanned
		: isProvisional
			? t.totalsStrip.basisProvisional
			: t.totalsStrip.basisActual;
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

/**
 * Render the multi-year whole-budget investments & loans chart, closed exact
 * table, and CSV download for the root trend page directly from
 * `SeriesList.investments_years`.
 */
export function prepareTrendInvestments(
	investmentsYears: readonly InvestmentsTrendYear[],
	locale: Locale,
): PreparedTrendInvestments {
	const t = copy[locale];
	const ov = t.overview;
	const tr = t.trend;
	const inv = t.investments;
	const missing = t.lensView.notReported;

	const ordered = [...investmentsYears].sort((a, b) => a.fiscal_year - b.fiscal_year);

	const formatSource = (rec: InvestmentsTrendYear): { label: string; href?: string } => {
		if (rec.status === "planning") {
			return { label: fill(ov.sourcePlanPlanning, { planYear: rec.source_plan_year }) };
		}
		if ((rec.source_kind === "accounts" || rec.source_kind === "accounts_held_back") && rec.source_sha256) {
			return {
				label: fill(ov.sourceAccounts, { year: rec.fiscal_year }),
				href: dataDocumentRoute(locale, rec.source_sha256),
			};
		}
		if (rec.is_actual) {
			return { label: fill(ov.sourcePlanActual, { planYear: rec.source_plan_year }) };
		}
		if (rec.supplement_number !== null) {
			return {
				label: formatPlanWithSupplementLabel(rec.source_plan_year, rec.supplement_number, locale),
				href: supplementRoute(locale, rec.source_plan_year),
			};
		}
		return { label: fill(ov.sourcePlanPlanned, { planYear: rec.source_plan_year }) };
	};

	const hasAnyData = ordered.some((r) => hasAnyInvestmentFigure(r.figures));
	const hasAnyPlanning = ordered.some((r) => r.status === "planning");

	const slots: TrendInvestmentsChartSlot[] = ordered.map((rec) => {
		const f = rec.figures;
		const recIsProvisional =
			rec.figure_kind !== undefined ? isPreliminaryFigureKind(rec.figure_kind) : rec.source_kind === "plan";
		const statusText =
			rec.status === "planning"
				? tr.planningRowTag
				: rec.status === "actual"
					? recIsProvisional
						? t.totalsStrip.basisProvisional
						: t.totalsStrip.basisActual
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
			year: rec.fiscal_year,
			status: rec.status,
			href: rec.status === "planning" ? undefined : investmentsRoute(locale, rec.fiscal_year, "default"),
			investingIn: f?.investing_in ?? null,
			investingInShort: invInShort,
			investingOut: f?.investing_out ?? null,
			investingOutShort: invOutShort,
			borrowing: f?.borrowing ?? null,
			borrowingShort: borShort,
			repayment: f?.repayment ?? null,
			repaymentShort: repShort,
			markAlt: `${rec.fiscal_year} (${statusText}): ${altParts.join(", ")}`,
		};
	});

	const rows: TrendInvestmentsRow[] = ordered.map((rec) => {
		const f = rec.figures;
		const src = formatSource(rec);
		const recIsProvisional =
			rec.figure_kind !== undefined ? isPreliminaryFigureKind(rec.figure_kind) : rec.source_kind === "plan";
		const statusText =
			rec.status === "planning"
				? tr.planningRowTag
				: rec.status === "actual"
					? recIsProvisional
						? t.totalsStrip.basisProvisional
						: t.totalsStrip.basisActual
					: t.totalsStrip.basisPlanned;
		return {
			year: rec.fiscal_year,
			isPlanning: rec.status === "planning",
			href: rec.status === "planning" ? undefined : investmentsRoute(locale, rec.fiscal_year, "default"),
			statusLabel: rec.status === "planning" ? tr.planningRowTag : null,
			statusText,
			investingInExact: fmtExact(f?.investing_in ?? null, locale, false),
			investingOutExact: fmtExact(f?.investing_out ?? null, locale, false),
			investingBalanceExact: fmtExact(f?.investing ?? null, locale, true),
			borrowingExact: fmtExact(f?.borrowing ?? null, locale, false),
			repaymentExact: fmtExact(f?.repayment ?? null, locale, false),
			sourceLabel: src.label,
			sourceHref: src.href,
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
	const csvBody = ordered.map((rec) => {
		const f = rec.figures;
		const src = formatSource(rec);
		return [
			String(rec.fiscal_year),
			f?.investing_in != null ? String(f.investing_in) : "",
			f?.investing_out != null ? String(f.investing_out) : "",
			f?.investing != null ? String(f.investing) : "",
			f?.borrowing != null ? String(f.borrowing) : "",
			f?.repayment != null ? String(f.repayment) : "",
			src.label,
		]
			.map(escapeCsvCell)
			.join(",");
	});
	const csvText = `\uFEFF${[csvHeader, ...csvBody].join("\n")}\n`;

	const chartAlt = `${inv.trendChartAltPrefix} ${slots.map((s) => s.markAlt).join("; ")}.`;

	const actualTrendRecs = ordered.filter((rec) => rec.status === "actual");
	const provisionalTrendCount = actualTrendRecs.filter(
		(rec) => rec.figures?.figure_kind === "preliminary_result" || rec.source_kind === "plan",
	).length;
	const legendActual =
		actualTrendRecs.length > 0 && provisionalTrendCount === actualTrendRecs.length
			? t.chartTextures.provisional
			: provisionalTrendCount > 0
				? t.chartTextures.actualMixed
				: t.chartTextures.actual;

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
		legendActual,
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

/**
 * Render the per-unit investment breakdown below the totals on
 * `/{year}/investitionen/` directly from a backend `InvestmentsView` and its
 * release-time `check` (`published.haushalt_investment_check`).
 * Only applies presentation formatting (localized labels, colours, links, and
 * the 1 % fold threshold); never sums units or recomputes the root check.
 */
export function prepareInvestmentUnits(params: {
	view: InvestmentsView;
	index: LensIndex | null;
	fiscalYear: number;
	unitView: YearViewMode;
	locale: Locale;
	areasEn?: AreaEnglishNames;
}): PreparedInvestmentUnits {
	const { view, index, fiscalYear, unitView, locale, areasEn } = params;
	const inv = copy[locale].investments;
	const dataLang = locale === "de" ? undefined : "de";

	const items: InvestmentUnitItem[] = view.units.map((entry) => {
		const shareLabel = entry.share < 0.001 ? inv.unitsShareBelowMin : formatShare(entry.share, locale);
		if (entry.is_undistributed) {
			return {
				id: entry.id,
				label: inv.unitsUndistributedLabel,
				labelLang: undefined,
				areaLabel: null,
				colorSlot: "unassigned",
				amount: entry.amount_eur,
				amountShort: formatEuroShort(entry.amount_eur, locale),
				amountExact: formatEuroExact(entry.amount_eur, locale),
				share: entry.share,
				shareLabel,
			};
		}

		const areaNode = entry.area_id && index ? index.byId.get(entry.area_id) : undefined;
		const printedArea = entry.area_label ? normalizePrintedLabel(entry.area_label) : null;
		const areaLike =
			areaNode ??
			(entry.area_id
				? { id: entry.area_id, kind: "area" as const, code: entry.area_code, label: entry.area_label ?? "" }
				: null);
		const englishArea = locale === "en" && areaLike ? resolveAreaEnglishName(areaLike, areasEn) : null;
		const colorSlot: ChartSlot =
			index && index.byId.has(entry.id)
				? nodeColour(index, entry.id).slot
				: areaNode && index
					? nodeColour(index, areaNode.id).slot
					: "unassigned";

		return {
			id: entry.id,
			label: normalizePrintedLabel(entry.label ?? entry.id),
			labelLang: dataLang,
			areaLabel: englishArea ?? printedArea,
			areaLabelLang: englishArea ? undefined : entry.area_id ? dataLang : undefined,
			areaPrintedLabel: englishArea && printedArea ? printedArea : undefined,
			areaPrintedLabelLang: englishArea && printedArea ? "de" : undefined,
			colorSlot,
			amount: entry.amount_eur,
			amountShort: formatEuroShort(entry.amount_eur, locale),
			amountExact: formatEuroExact(entry.amount_eur, locale),
			share: entry.share,
			shareLabel,
			href: entry.slug ? `${unitRoute(locale, fiscalYear, entry.slug, unitView)}#${PICTURE_ANCHOR}` : undefined,
		};
	});

	const major = items.filter((item) => item.share >= 0.01);
	const minor = items.filter((item) => item.share < 0.01);
	const minorAmount = minor.reduce((acc, item) => acc + item.amount, 0);
	const minorShare = minor.reduce((acc, item) => acc + item.share, 0);

	const sourcePlanYear = view.source_plan_year ?? fiscalYear;
	const lead = view.is_accounts_fallback
		? fill(inv.unitsLeadAccountsFallback, { year: fiscalYear, sourcePlanYear })
		: view.is_provisional_plan
			? fill(inv.unitsLeadProvisional, { sourcePlanYear })
			: fill(inv.unitsLead, { sourcePlanYear });

	const chk = view.check;
	const diffNote =
		chk.status === "accounts_diff" && chk.units_sum_eur !== null && chk.root_total_eur !== null && chk.gap_eur !== null
			? fill(inv.unitsAccountsDiffNote, {
					year: fiscalYear,
					unitsExact: formatEuroExact(chk.units_sum_eur, locale),
					totalExact: formatEuroExact(chk.root_total_eur, locale),
					diffExact: formatSignedChangeExact(chk.gap_eur, locale),
				})
			: chk.status === "exceeds_root" &&
					chk.units_sum_eur !== null &&
					chk.root_total_eur !== null &&
					chk.gap_eur !== null
				? fill(inv.unitsPlanDiffNote, {
						unitsExact: formatEuroExact(chk.units_sum_eur, locale),
						totalExact: formatEuroExact(chk.root_total_eur, locale),
						diffExact: formatSignedChangeExact(chk.gap_eur, locale),
					})
				: null;

	return {
		heading: inv.unitsHeading,
		lead,
		diffNote,
		colUnit: inv.unitsColUnit,
		colAmount: inv.unitsColAmount,
		colShare: inv.unitsColShare,
		totalLabel: inv.unitsTotalLabel,
		totalAmount: view.display_sum_eur,
		totalShort: formatEuroShort(view.display_sum_eur, locale),
		totalExact: formatEuroExact(view.display_sum_eur, locale),
		major,
		minor,
		minorSummary:
			minor.length === 0
				? null
				: minor.length === 1
					? inv.unitsFoldOne
					: fill(inv.unitsFoldMany, { count: minor.length }),
		minorNote:
			minor.length === 0
				? null
				: fill(inv.unitsFoldNote, {
						amount: formatEuroShort(minorAmount, locale),
						share: minorShare < 0.001 ? inv.unitsShareBelowMin : formatShare(minorShare, locale),
					}),
		emptyNote: fill(inv.unitsEmptyNote, { year: fiscalYear }),
	};
}
