// Pure domain extraction and presentation preparation for the income drill-down
// pages (/{year}/einnahmen/, /{year}/einnahmen/{kind}/, and /en/ equivalents)
// and "Was an Kreis und Land geht" / "What goes to the district and the state".
//
// Rules:
// - Req 1: units are located strictly by product-framework code under 6.1.1
//   (taxes & general transfers) and 6.1.2 (general financial management),
//   never by unit name or key.
// - Req 3: transfer expense accounts (row 15) in 6.1.1 / 6.1.2 with share of
//   the year's taxes (row 1), plus interest (row 21) of 6.1.2.
// - Req 4: follows the active column (actual or plan); null cells are never
//   turned into 0 EUR.
// - Req 5: every amount comes from a printed line; accounts sum is checked
//   against the unit's printed row total and any gap is named, as is any
//   difference to the whole-budget row when other units also book that kind.
// - Review B: income parts use shades of --hh-income (incomeColour, slot 8),
//   never slots 1–6; income kinds are sorted by amount descending with
//   "sonstige Erträge" last.

import type { ExplorerRow, ExplorerSegment, OuterRingProps } from "../components/LevelExplorer.svelte";
import type { FigureMode } from "../copy/explain-de.ts";
import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import {
	incomeKindAnchorId,
	incomeKindRoute,
	incomeKindYearsCsvFileName,
	incomeRoute,
	plainIncomeKindLabel,
	unitRoute,
	type YearViewMode,
} from "../i18n/routes.ts";
import { ACCOUNTS_FEEDS_INCOME } from "./accounts-kinds.ts";
import {
	type AnnualAccounts,
	type Budget,
	getUnit,
	type Node,
	type Table,
	type TaxOverview,
	type UnitDetail,
} from "./api/index.ts";
import {
	type ColumnRef,
	countIndividualByAmounts,
	getColumnFigureIndex,
	getNavigableYears,
	getPlanningYears,
	hasPlanActualColumn,
	type LensIndex,
	PICTURE_ANCHOR,
} from "./budget.ts";
import { type ChartSlot, incomeColour, MAX_SHADED_SEGMENTS, type ShadeStep } from "./colours.ts";
import type { PlanSnapshot } from "./compare.ts";
import { FEEDS_ORDINARY_INCOME } from "./explain.ts";
import { isOtherIncomeKind, sortIncomeKinds } from "./flow.ts";
import { formatEuroExact, formatEuroShort, formatOrdinal, formatShare, formatShareRounded } from "./format.ts";
import {
	type ItemCourseBasis,
	type PreparedItemsCourse,
	prepareItemsCourseModel,
	type RawItemCourseSeries,
	type RawItemCourseYear,
} from "./items-course.ts";
import { normalizeSearchText } from "./search.ts";
import { formatPagesOrDerived } from "./supplements.ts";
import { fill, normalizeAccountLabel } from "./text.ts";
import { assignRingShortLabels, formatPages, type PreparedLevelExplorer } from "./view-helpers.ts";

export const TAX_TRANSFER_CODE_PREFIX = "6.1.1";
export const GENERAL_FINANCE_CODE_PREFIX = "6.1.2";

export const TRANSFER_EXPENSES_ROW = 15;
export const INTEREST_EXPENSES_ROW = 21;
export const TAXES_INCOME_ROW = 1;

const TYPO_MINUS = "\u2212";

/** Whether a framework code equals `prefix` or lies beneath it on a dot boundary (e.g. "6.1.1.00" under "6.1.1", never "6.1.10"). */
export function isCodeUnderPrefix(code: string | null | undefined, prefix: string): boolean {
	if (!code) return false;
	const trimmed = code.trim();
	return trimmed === prefix || trimmed.startsWith(`${prefix}.`);
}

export interface GeneralFinanceUnits {
	taxTransferUnits: Node[];
	financeUnits: Node[];
	allUnits: Node[];
}

function selectPreferredPrefixUnits(index: LensIndex, matched: readonly Node[]): Node[] {
	if (matched.length <= 1) return [...matched];
	const matchedIds = new Set(matched.map((n) => n.id));
	// Avoid ancestor/descendant double-counting if both a parent unit and its child units match the same prefix.
	const hasMatchedDescendant = (nodeId: string): boolean => {
		const children = index.childrenByParent.get(nodeId) ?? [];
		for (const child of children) {
			if (matchedIds.has(child.id) || hasMatchedDescendant(child.id)) return true;
		}
		return false;
	};
	return matched.filter((node) => !hasMatchedDescendant(node.id));
}

/**
 * Find the budget units of a plan's task-lens tree whose product-framework
 * code lies under 6.1.1 (taxes & general transfers) and 6.1.2 (general
 * financial management). Never matches by unit name or key.
 */
export function findGeneralFinanceUnits(index: LensIndex): GeneralFinanceUnits {
	const rawTaxTransfer: Node[] = [];
	const rawFinance: Node[] = [];
	for (const node of index.byId.values()) {
		if (node.kind !== "unit" || !node.unit) continue;
		const code = node.unit.code ?? node.code;
		if (isCodeUnderPrefix(code, TAX_TRANSFER_CODE_PREFIX)) {
			rawTaxTransfer.push(node);
		} else if (isCodeUnderPrefix(code, GENERAL_FINANCE_CODE_PREFIX)) {
			rawFinance.push(node);
		}
	}
	const taxTransferUnits = selectPreferredPrefixUnits(index, rawTaxTransfer);
	const financeUnits = selectPreferredPrefixUnits(index, rawFinance);
	const seen = new Set<string>();
	const allUnits: Node[] = [];
	for (const unit of [...taxTransferUnits, ...financeUnits]) {
		if (!seen.has(unit.id)) {
			seen.add(unit.id);
			allUnits.push(unit);
		}
	}
	return { taxTransferUnits, financeUnits, allUnits };
}

/** Load UnitDetail JSONs for the matched general-finance units of one plan. */
export async function loadGeneralFinanceUnitDetails(
	ars: string,
	planYear: number,
	units: readonly Node[],
): Promise<Map<string, UnitDetail>> {
	const map = new Map<string, UnitDetail>();
	const slugs = units
		.map((n) => n.unit?.slug)
		.filter((slug): slug is string => typeof slug === "string" && slug.length > 0);
	const uniqueSlugs = [...new Set(slugs)];
	const loaded = await Promise.all(uniqueSlugs.map((slug) => getUnit(ars, planYear, slug)));
	for (const detail of loaded) {
		map.set(detail.unit.slug, detail);
	}
	return map;
}

export interface IncomeKindEntry {
	row: number;
	label: string;
	amount: number | null;
}

export interface ExtractedIncomeKinds {
	items: IncomeKindEntry[];
	positiveItems: { row: number; label: string; amount: number }[];
	zeroItems: { row: number; label: string; amount: number }[];
	unreportedItems: { row: number; label: string }[];
	totalReported: number;
	printedTotal: number | null;
}

function organizeIncomeKinds(raw: readonly IncomeKindEntry[], printedTotal: number | null): ExtractedIncomeKinds {
	const positive: { row: number; label: string; amount: number }[] = [];
	const negative: { row: number; label: string; amount: number }[] = [];
	const zeroItems: { row: number; label: string; amount: number }[] = [];
	const unreportedItems: { row: number; label: string }[] = [];
	let totalReported = 0;

	for (const entry of raw) {
		if (entry.amount === null) {
			unreportedItems.push({ row: entry.row, label: entry.label });
			continue;
		}
		totalReported += entry.amount;
		if (entry.amount > 0) {
			positive.push({ row: entry.row, label: entry.label, amount: entry.amount });
		} else if (entry.amount < 0) {
			negative.push({ row: entry.row, label: entry.label, amount: entry.amount });
		} else {
			zeroItems.push({ row: entry.row, label: entry.label, amount: 0 });
		}
	}

	const sortedPositive = sortIncomeKinds(positive);
	negative.sort((a, b) => a.amount - b.amount || a.row - b.row);
	const items: IncomeKindEntry[] = [
		...sortedPositive,
		...negative,
		...unreportedItems.map((u) => ({ row: u.row, label: u.label, amount: null })),
	];

	return {
		items,
		positiveItems: sortedPositive,
		zeroItems,
		unreportedItems,
		totalReported,
		printedTotal,
	};
}

/** Extract ordinary income kinds (feeds === 10, sign === 1) from a budget plan's root node for `col`. */
export function extractIncomeKindsFromNode(root: Node, col: ColumnRef): ExtractedIncomeKinds | null {
	const colIdx = getColumnFigureIndex(root.figures, col);
	if (colIdx === -1) return null;
	const kinds = root.kinds;
	if (!kinds || kinds.length === 0) return null;
	const incomeKinds = kinds
		.filter((k) => k.feeds === FEEDS_ORDINARY_INCOME && k.sign === 1)
		.sort((a, b) => a.row - b.row);
	if (incomeKinds.length === 0) return null;

	const raw: IncomeKindEntry[] = incomeKinds.map((k) => ({
		row: k.row,
		label: k.label,
		amount: colIdx < k.amounts.length ? (k.amounts[colIdx] ?? null) : null,
	}));
	const organized = organizeIncomeKinds(raw, root.figures[colIdx]?.income ?? null);
	if (organized.positiveItems.length === 0 && organized.items.every((i) => i.amount === null)) {
		return null;
	}
	return organized;
}

/** Extract ordinary income kinds (feeds === 10, sign === 1) from released annual accounts. */
export function extractIncomeKindsFromAccounts(
	accounts: AnnualAccounts,
	printedIncome: number | null,
): ExtractedIncomeKinds | null {
	const colIdx = accounts.columns.findIndex((c) => c.fiscal_year === accounts.fiscal_year && c.role === "actual");
	if (colIdx === -1 || accounts.result.length === 0) return null;
	const incomeKinds = accounts.result
		.filter((k) => k.feeds === ACCOUNTS_FEEDS_INCOME && k.sign === 1)
		.sort((a, b) => a.row - b.row);
	if (incomeKinds.length === 0) return null;

	const raw: IncomeKindEntry[] = incomeKinds.map((k) => ({
		row: k.row,
		label: k.label,
		amount: colIdx < k.amounts.length ? (k.amounts[colIdx] ?? null) : null,
	}));
	const organized = organizeIncomeKinds(raw, printedIncome);
	if (organized.positiveItems.length === 0 && organized.items.every((i) => i.amount === null)) {
		return null;
	}
	return organized;
}

/** Return the root node's amount for a given result-form row (e.g. row 1 taxes) in `col`, or null. */
export function getRootKindAmount(root: Node, row: number, col: ColumnRef): number | null {
	const colIdx = getColumnFigureIndex(root.figures, col);
	if (colIdx === -1 || !root.kinds) return null;
	const match = root.kinds.find((k) => k.row === row);
	if (!match || colIdx >= match.amounts.length) return null;
	return match.amounts[colIdx] ?? null;
}

export interface PrintedAccountLine {
	unitSlug: string;
	unitCode: string | null;
	unitName: string;
	row: number;
	item: string;
	label: string;
	amount: number;
	page: number;
}

export interface AccountUnitSource {
	slug: string;
	code: string | null;
	name: string;
	pages: number[];
	hasNullPage?: boolean;
}

export interface TaxOverviewFallbackMeta {
	supplement: number;
	sourcePlanYear: number;
	page: number;
	precisionEur: number;
	documentSha256: string;
}

export interface ExtractedRowAccounts {
	row: number;
	rowLabel: string | null;
	accounts: PrintedAccountLine[];
	accountsSum: number;
	printedUnitsRowSum: number | null;
	unitRowGap: number | null;
	unreportedCount: number;
	sources: AccountUnitSource[];
	/** Set when single accounts come from a supplementary budget's preliminary-report tax overview (rounded to 1,000 EUR). */
	taxOverviewSource?: TaxOverviewFallbackMeta;
}

function findTableColumnIndex(table: Table, col: ColumnRef): number {
	return table.columns.findIndex((c) => c.fiscal_year === col.fiscalYear && c.role === col.role);
}

/** Pick the result table(s) of a unit that hold account lines for `row` (preferring detailed tables). */
function pickRowResultTable(detail: UnitDetail, row: number): Table | null {
	const resultTables = detail.tables.filter((t) => t.statement === "result");
	const withItems = resultTables.find((t) =>
		t.lines.some((l) => l.row === row && l.item !== null && l.breakdown !== false),
	);
	if (withItems) return withItems;
	const detailed = resultTables.find((t) => t.detailed && t.lines.some((l) => l.row === row));
	if (detailed) return detailed;
	return resultTables.find((t) => t.lines.some((l) => l.row === row)) ?? null;
}

/**
 * Extract single taxes/levies for `row` from a supplementary budget's
 * preliminary-report tax overview (`getTaxOverview`, § 6 Abs. 1 Nr. 1 GemHVO)
 * when a supplemented year drops the unit's printed item breakdown.
 * Returns null unless `col.role === "plan"` and at least one non-total
 * `supplementary_budget` line exists for `(row, col.fiscalYear)`.
 */
export function extractTaxOverviewRowAccounts(
	taxOverview: TaxOverview | null | undefined,
	row: number,
	col: ColumnRef,
	units: readonly Node[],
	detailsBySlug: ReadonlyMap<string, UnitDetail>,
): ExtractedRowAccounts | null {
	if (!taxOverview || col.role !== "plan") return null;
	const matching: {
		line: TaxOverview["lines"][number];
		value: TaxOverview["lines"][number]["values"][number];
	}[] = [];
	for (const line of taxOverview.lines) {
		if (line.total || line.budget_row !== row) continue;
		const val = line.values.find((v) => v.fiscal_year === col.fiscalYear);
		if (val?.source_kind !== "supplementary_budget" || val.supplement === null) continue;
		if (val.amount_eur === 0) continue;
		matching.push({ line, value: val });
	}
	if (matching.length === 0) return null;

	const firstUnit = units[0];
	const firstSlug = firstUnit?.unit?.slug ?? "";
	const firstDetail = firstSlug ? detailsBySlug.get(firstSlug) : undefined;
	let rowLabel: string | null = null;
	let printedRowSum = 0;
	let hasPrintedRow = false;
	for (const unitNode of units) {
		const slug = unitNode.unit?.slug;
		if (!slug) continue;
		const detail = detailsBySlug.get(slug);
		if (!detail) continue;
		const table = pickRowResultTable(detail, row);
		if (!table) continue;
		const rowHeaderLine =
			table.lines.find((l) => l.row === row && l.item === null) ??
			detail.tables
				.filter((t) => t.statement === "result")
				.flatMap((t) => t.lines)
				.find((l) => l.row === row && l.item === null);
		if (rowHeaderLine) {
			if (!rowLabel) rowLabel = rowHeaderLine.label;
			const hdrTable = detail.tables.find((t) => t.lines.includes(rowHeaderLine)) ?? table;
			const hdrColIdx = findTableColumnIndex(hdrTable, col);
			if (hdrColIdx !== -1 && hdrColIdx < rowHeaderLine.amounts.length) {
				const unitRowAmt = rowHeaderLine.amounts[hdrColIdx] ?? null;
				if (unitRowAmt !== null) {
					hasPrintedRow = true;
					printedRowSum += unitRowAmt;
				}
			}
		}
	}

	const firstVal = matching[0].value;
	const accounts: PrintedAccountLine[] = matching
		.map(({ line, value }) => ({
			unitSlug: firstDetail?.unit.slug ?? firstSlug,
			unitCode: firstDetail?.unit.code ?? firstUnit?.code ?? null,
			unitName: firstDetail?.unit.name ?? firstUnit?.label ?? "",
			row,
			item: line.account ?? "",
			label: line.label_de,
			amount: value.amount_eur,
			page: value.page,
		}))
		.sort((a, b) => b.amount - a.amount || a.label.localeCompare(b.label, "de-DE"));

	const accountsSum = accounts.reduce((sum, a) => sum + a.amount, 0);
	const printedUnitsRowSum = hasPrintedRow ? printedRowSum : null;
	const unitRowGap = printedUnitsRowSum !== null ? printedUnitsRowSum - accountsSum : null;
	const pages = [...new Set(matching.map((m) => m.value.page))].sort((a, b) => a - b);
	const sources: AccountUnitSource[] = firstDetail
		? [
				{
					slug: firstDetail.unit.slug,
					code: firstDetail.unit.code ?? firstUnit?.code ?? null,
					name: firstDetail.unit.name,
					pages,
				},
			]
		: [];

	return {
		row,
		rowLabel,
		accounts,
		accountsSum,
		printedUnitsRowSum,
		unitRowGap,
		unreportedCount: 0,
		sources,
		taxOverviewSource: {
			supplement: firstVal.supplement ?? 1,
			sourcePlanYear: firstVal.source_plan_year,
			page: firstVal.page,
			precisionEur: firstVal.precision_eur,
			documentSha256: firstVal.document_sha256,
		},
	};
}

/**
 * Extract printed account lines below `row` across the matched general-finance
 * units for `col`, largest first. Enforces Req 4 (never turns null into 0) and
 * Req 5 (tracks exact unit row totals and computes any gap). When a
 * supplementary budget dropped the unit's item breakdown and `taxOverview`
 * carries `supplementary_budget` figures for `(row, col.fiscalYear)`, falls
 * back to those rounded preliminary-report figures with explicit source meta.
 */
export function extractRowAccounts(
	units: readonly Node[],
	detailsBySlug: ReadonlyMap<string, UnitDetail>,
	row: number,
	col: ColumnRef,
	taxOverview?: TaxOverview | null,
): ExtractedRowAccounts {
	const accounts: PrintedAccountLine[] = [];
	const sources: AccountUnitSource[] = [];
	let accountsSum = 0;
	let printedRowSum = 0;
	let hasPrintedRow = false;
	let allContributingUnitsHavePrintedRow = true;
	let unreportedCount = 0;
	let rowLabel: string | null = null;

	for (const unitNode of units) {
		const slug = unitNode.unit?.slug;
		if (!slug) continue;
		const detail = detailsBySlug.get(slug);
		if (!detail) continue;

		const table = pickRowResultTable(detail, row);
		if (!table) continue;
		const colIdx = findTableColumnIndex(table, col);
		if (colIdx === -1) continue;

		const itemLines = table.lines.filter((l) => l.row === row && l.item !== null && l.breakdown !== false);
		if (itemLines.length === 0) continue;

		const rowHeaderLine =
			table.lines.find((l) => l.row === row && l.item === null) ??
			detail.tables
				.filter((t) => t.statement === "result")
				.flatMap((t) => t.lines)
				.find((l) => l.row === row && l.item === null);
		if (rowHeaderLine && !rowLabel) {
			rowLabel = rowHeaderLine.label;
		}

		const unitPages = new Set<number>();
		let unitHasReportedAccount = false;
		let unitHasNullPage = false;

		for (const line of itemLines) {
			const amt = colIdx < line.amounts.length ? (line.amounts[colIdx] ?? null) : null;
			if (amt === null) {
				unreportedCount += 1;
				continue;
			}
			unitHasReportedAccount = true;
			accountsSum += amt;
			if (line.page === null) unitHasNullPage = true;
			const linePage = line.page ?? 0;
			if (linePage > 0) unitPages.add(linePage);
			accounts.push({
				unitSlug: detail.unit.slug,
				unitCode: detail.unit.code ?? unitNode.code,
				unitName: detail.unit.name,
				row,
				item: line.item ?? "",
				label: line.label,
				amount: amt,
				page: linePage,
			});
		}

		if (unitHasReportedAccount) {
			// Locate the printed row total in the same column for exactness check (Req 5).
			let unitRowAmt: number | null = null;
			if (rowHeaderLine) {
				const hdrTable = detail.tables.find((t) => t.lines.includes(rowHeaderLine)) ?? table;
				const hdrColIdx = findTableColumnIndex(hdrTable, col);
				if (hdrColIdx !== -1 && hdrColIdx < rowHeaderLine.amounts.length) {
					unitRowAmt = rowHeaderLine.amounts[hdrColIdx] ?? null;
				}
			}
			if (unitRowAmt !== null) {
				hasPrintedRow = true;
				printedRowSum += unitRowAmt;
			} else {
				allContributingUnitsHavePrintedRow = false;
			}
			sources.push({
				slug: detail.unit.slug,
				code: detail.unit.code ?? unitNode.code,
				name: detail.unit.name,
				pages: [...unitPages].sort((a, b) => a - b),
				...(unitHasNullPage ? { hasNullPage: true } : {}),
			});
		}
	}

	accounts.sort((a, b) => b.amount - a.amount || a.item.localeCompare(b.item, "de-DE"));
	if (accounts.length === 0 && taxOverview) {
		const fallback = extractTaxOverviewRowAccounts(taxOverview, row, col, units, detailsBySlug);
		if (fallback) return fallback;
	}
	const printedUnitsRowSum = hasPrintedRow && allContributingUnitsHavePrintedRow ? printedRowSum : null;
	const unitRowGap = printedUnitsRowSum !== null ? printedUnitsRowSum - accountsSum : null;

	return {
		row,
		rowLabel,
		accounts,
		accountsSum,
		printedUnitsRowSum,
		unitRowGap,
		unreportedCount,
		sources,
	};
}

/**
 * Return the list of ordinary income rows (e.g. row 1 Steuern, row 2 Zuwendungen)
 * that carry at least one reported account line in units 6.1.1 / 6.1.2 for `col`.
 */
export function collectDrilldownIncomeRows(
	incomeKinds: ExtractedIncomeKinds,
	generalFinanceUnits: GeneralFinanceUnits,
	detailsBySlug: ReadonlyMap<string, UnitDetail>,
	col: ColumnRef,
	taxOverview?: TaxOverview | null,
): number[] {
	if (generalFinanceUnits.allUnits.length === 0) return [];
	const rows: number[] = [];
	for (const kind of incomeKinds.positiveItems) {
		const extracted = extractRowAccounts(generalFinanceUnits.allUnits, detailsBySlug, kind.row, col, taxOverview);
		if (extracted.accounts.length > 0) {
			rows.push(kind.row);
		}
	}
	return rows;
}

export interface LevyAccountEntry extends PrintedAccountLine {
	shareOfTaxes: number | null;
	/** True for the synthetic residual row aggregating interest of units outside general finance. */
	isOtherUnitsSummary?: boolean;
	otherUnitCount?: number;
	otherUnitSingleName?: string;
}

export interface ExtractedLevyBlock {
	row: number;
	accounts: LevyAccountEntry[];
	accountsSum: number;
	printedUnitsRowSum: number | null;
	unitRowGap: number | null;
	unreportedCount: number;
	sources: AccountUnitSource[];
	/** True when interest came from a printed row-21 summary line (no sub-accounts printed). */
	fromRowLineOnly?: boolean;
	/** True when interest includes the whole budget (row 21 of root); false when finance-unit only. */
	wholeBudgetIncluded?: boolean;
	/** Set when levies come from a supplementary budget's preliminary-report tax overview (rounded to 1,000 EUR). */
	taxOverviewSource?: TaxOverviewFallbackMeta;
}

export interface WholeBudgetInterestContext {
	total: number;
	otherUnits?: readonly { name: string; amount: number }[];
}

export interface ExtractedDistrictStateLevies {
	yearTaxes: number | null;
	transfers: ExtractedLevyBlock;
	interest: ExtractedLevyBlock;
}

/**
 * Read whole-budget gross interest paid (row 21 on root) and identify leaf units
 * outside `financeUnits` that report row-21 interest in `col`.
 */
export function extractWholeBudgetInterest(
	index: LensIndex,
	financeUnits: readonly Node[],
	col: ColumnRef,
): WholeBudgetInterestContext | null {
	const rootInterest = getRootKindAmount(index.root, INTEREST_EXPENSES_ROW, col);
	if (rootInterest === null || rootInterest <= 0) return null;
	const financeIds = new Set(financeUnits.map((u) => u.id));
	const otherUnits: { name: string; amount: number }[] = [];
	for (const node of index.byId.values()) {
		if (node.kind !== "unit" || financeIds.has(node.id)) continue;
		if ((index.childrenByParent.get(node.id)?.length ?? 0) > 0) continue;
		const amt = getRootKindAmount(node, INTEREST_EXPENSES_ROW, col);
		if (amt !== null && amt > 0) {
			otherUnits.push({ name: node.label, amount: amt });
		}
	}
	otherUnits.sort((a, b) => b.amount - a.amount || a.name.localeCompare(b.name, "de-DE"));
	return { total: rootInterest, otherUnits };
}

/** Find the district levy ("Kreisumlage") row inside extracted transfer accounts, if present. */
export function findDistrictLevyAccount(levies: ExtractedDistrictStateLevies | null): LevyAccountEntry | null {
	if (!levies) return null;
	return levies.transfers.accounts.find((acc) => /kreisumlage/i.test(acc.label)) ?? null;
}

/**
 * Extract Requirement 3 ("Was {municipality} an Kreis und Land abgibt" / "What
 * {municipality} pays out to the district and the state"):
 * - Transfer expense accounts (row 15) in units under 6.1.1 and 6.1.2, with
 *   share of the year's taxes (row 1).
 * - Interest (row 21) of units under 6.1.2 plus any remaining interest paid by
 *   other units so the total equals the whole budget's gross interest paid
 *   (or explicitly marks finance-only scope when whole-budget interest is absent).
 * Returns null when neither transfers nor interest have reported lines in `col`.
 */
export function extractDistrictStateLevies(
	taxTransferUnits: readonly Node[],
	financeUnits: readonly Node[],
	detailsBySlug: ReadonlyMap<string, UnitDetail>,
	col: ColumnRef,
	yearTaxes: number | null,
	wholeBudgetInterest?: WholeBudgetInterestContext | null,
	taxOverview?: TaxOverview | null,
): ExtractedDistrictStateLevies | null {
	const allUnits: Node[] = [];
	const seen = new Set<string>();
	for (const u of [...taxTransferUnits, ...financeUnits]) {
		if (!seen.has(u.id)) {
			seen.add(u.id);
			allUnits.push(u);
		}
	}
	if (allUnits.length === 0) return null;

	const shareOf = (amt: number) => (yearTaxes !== null && yearTaxes > 0 ? amt / yearTaxes : null);

	const rawTransfers = extractRowAccounts(allUnits, detailsBySlug, TRANSFER_EXPENSES_ROW, col, taxOverview);
	const transfers: ExtractedLevyBlock = {
		row: TRANSFER_EXPENSES_ROW,
		accounts: rawTransfers.accounts.map((a) => ({ ...a, shareOfTaxes: shareOf(a.amount) })),
		accountsSum: rawTransfers.accountsSum,
		printedUnitsRowSum: rawTransfers.printedUnitsRowSum,
		unitRowGap: rawTransfers.unitRowGap,
		unreportedCount: rawTransfers.unreportedCount,
		sources: rawTransfers.sources,
		...(rawTransfers.taxOverviewSource ? { taxOverviewSource: rawTransfers.taxOverviewSource } : {}),
	};

	const rawInterest = extractRowAccounts(financeUnits, detailsBySlug, INTEREST_EXPENSES_ROW, col);
	let interest: ExtractedLevyBlock = {
		row: INTEREST_EXPENSES_ROW,
		accounts: rawInterest.accounts.map((a) => ({ ...a, shareOfTaxes: shareOf(a.amount) })),
		accountsSum: rawInterest.accountsSum,
		printedUnitsRowSum: rawInterest.printedUnitsRowSum,
		unitRowGap: rawInterest.unitRowGap,
		unreportedCount: rawInterest.unreportedCount,
		sources: rawInterest.sources,
	};

	// Fallback for 6.1.2 interest when the unit prints row 21 as a single line without sub-accounts
	// (only if no sub-account items exist at all — never override a column where items exist as null!).
	if (interest.accounts.length === 0 && rawInterest.unreportedCount === 0 && financeUnits.length > 0) {
		const rowOnlyEntries: LevyAccountEntry[] = [];
		const rowOnlySources: AccountUnitSource[] = [];
		let sum = 0;
		for (const unitNode of financeUnits) {
			const slug = unitNode.unit?.slug;
			if (!slug) continue;
			const detail = detailsBySlug.get(slug);
			if (!detail) continue;
			const table = pickRowResultTable(detail, INTEREST_EXPENSES_ROW);
			if (!table) continue;
			const colIdx = findTableColumnIndex(table, col);
			if (colIdx === -1) continue;
			const rowLine = table.lines.find((l) => l.row === INTEREST_EXPENSES_ROW && l.item === null);
			if (!rowLine || colIdx >= rowLine.amounts.length) continue;
			const amt = rowLine.amounts[colIdx] ?? null;
			if (amt === null || amt === 0) continue;
			sum += amt;
			const rowPage = rowLine.page ?? 0;
			rowOnlyEntries.push({
				unitSlug: detail.unit.slug,
				unitCode: detail.unit.code ?? unitNode.code,
				unitName: detail.unit.name,
				row: INTEREST_EXPENSES_ROW,
				item: "",
				label: rowLine.label,
				amount: amt,
				page: rowPage,
				shareOfTaxes: shareOf(amt),
			});
			rowOnlySources.push({
				slug: detail.unit.slug,
				code: detail.unit.code ?? unitNode.code,
				name: detail.unit.name,
				pages: rowPage > 0 ? [rowPage] : [],
				...(rowLine.page === null ? { hasNullPage: true } : {}),
			});
		}
		if (rowOnlyEntries.length > 0) {
			rowOnlyEntries.sort((a, b) => b.amount - a.amount);
			interest = {
				row: INTEREST_EXPENSES_ROW,
				accounts: rowOnlyEntries,
				accountsSum: sum,
				printedUnitsRowSum: sum,
				unitRowGap: 0,
				unreportedCount: 0,
				sources: rowOnlySources,
				fromRowLineOnly: true,
			};
		}
	}

	if (interest.accounts.length > 0 && wholeBudgetInterest && wholeBudgetInterest.total > 0) {
		const diff = wholeBudgetInterest.total - interest.accountsSum;
		if (diff > 0) {
			const otherUnits = wholeBudgetInterest.otherUnits ?? [];
			const otherUnitsSum = otherUnits.reduce((sum, u) => sum + u.amount, 0);
			const otherUnitsMatchDiff =
				otherUnits.length > 0 && Math.abs(otherUnitsSum - diff) <= Math.max(1, otherUnits.length);
			interest = {
				...interest,
				accounts: [
					...interest.accounts,
					{
						unitSlug: "__other-units__",
						unitCode: null,
						unitName: "",
						row: INTEREST_EXPENSES_ROW,
						item: "",
						label: "",
						amount: diff,
						page: 0,
						shareOfTaxes: shareOf(diff),
						isOtherUnitsSummary: true,
						otherUnitCount: otherUnitsMatchDiff ? otherUnits.length : 0,
						otherUnitSingleName: otherUnitsMatchDiff && otherUnits.length === 1 ? otherUnits[0].name : undefined,
					},
				],
				accountsSum: wholeBudgetInterest.total,
				wholeBudgetIncluded: true,
			};
		} else if (diff === 0 && interest.accountsSum > 0) {
			interest = { ...interest, wholeBudgetIncluded: true };
		}
	} else if (interest.accounts.length > 0) {
		interest = { ...interest, wholeBudgetIncluded: false };
	}

	if (transfers.accounts.length === 0 && interest.accounts.length === 0) {
		return null;
	}

	return {
		yearTaxes,
		transfers,
		interest,
	};
}

/** Build the map of row -> target href for clickable left income bands in BudgetFlow. */
export function buildIncomeBandHrefs(
	incomeKinds: ExtractedIncomeKinds | null,
	drilldownRows: ReadonlySet<number>,
	locale: Locale,
	fiscalYear: number,
	rootView: YearViewMode,
	subpageView: YearViewMode,
): Map<number, string> {
	const hrefs = new Map<number, string>();
	if (!incomeKinds) return hrefs;
	const baseIncomeRoute = incomeRoute(locale, fiscalYear, rootView);
	for (const item of incomeKinds.positiveItems) {
		if (drilldownRows.has(item.row)) {
			hrefs.set(
				item.row,
				`${incomeKindRoute(locale, fiscalYear, item.row, subpageView, item.label)}#${PICTURE_ANCHOR}`,
			);
		} else {
			hrefs.set(item.row, `${baseIncomeRoute}#${incomeKindAnchorId(item.row, locale, item.label)}`);
		}
	}
	return hrefs;
}

/**
 * Prepare LevelExplorer props for the income overview page (/{year}/einnahmen/):
 * parts are the ordinary income kinds sorted descending with "sonstige Erträge"
 * last, rendered in shades of --hh-income (slot 8), linking rows with account
 * lines to their drill-down pages.
 */
export function prepareIncomeOverviewExplorer(params: {
	incomeKinds: ExtractedIncomeKinds;
	drilldownRows: ReadonlySet<number>;
	locale: Locale;
	fiscalYear: number;
	isActual: boolean;
	subpageView: YearViewMode;
}): PreparedLevelExplorer {
	const { incomeKinds, drilldownRows, locale, fiscalYear, isActual, subpageView } = params;
	const t = copy[locale];
	const inc = t.income;
	const mode: FigureMode = isActual ? "actual" : "planned";
	const dataLang = locale === "de" ? undefined : "de";

	const positiveItems = incomeKinds.positiveItems;
	const positiveTotal = positiveItems.reduce((sum, item) => sum + item.amount, 0);
	const headCount = countIndividualByAmounts(
		positiveItems.map((item) => item.amount),
		positiveTotal,
		MAX_SHADED_SEGMENTS,
	);
	const otherCount = positiveItems.length - headCount;
	const overflow = otherCount > 0;

	const formatAmtShort = (val: number) => formatEuroShort(val, locale).replaceAll("-", TYPO_MINUS);
	const formatAmtExact = (val: number) => formatEuroExact(val, locale).replaceAll("-", TYPO_MINUS);
	const formatPct = (fraction: number) => formatShare(fraction, locale).replaceAll("-", TYPO_MINUS);

	const totalDisplay = incomeKinds.printedTotal ?? incomeKinds.totalReported;
	const shareDenom = positiveTotal > 0 ? positiveTotal : totalDisplay;

	let positiveIdx = 0;
	const rows: ExplorerRow[] = incomeKinds.items.map((item) => {
		const reported = item.amount !== null;
		const amt = item.amount ?? 0;
		const isPositive = reported && amt > 0;
		const share = isPositive && shareDenom > 0 ? amt / shareDenom : 0;

		let colorSlot: ChartSlot | undefined;
		let colorShade: ShadeStep | undefined;
		let segmentKey = reported ? "negative" : "unreported";
		if (isPositive) {
			const idx = positiveIdx;
			positiveIdx += 1;
			const inOther = overflow && idx >= headCount;
			if (inOther) {
				colorSlot = "other";
				colorShade = undefined;
			} else {
				const c = incomeColour(idx);
				colorSlot = c.slot;
				colorShade = c.shade;
			}
			segmentKey = inOther ? "other" : String(idx);
		}
		const href =
			reported && drilldownRows.has(item.row)
				? `${incomeKindRoute(locale, fiscalYear, item.row, subpageView, item.label)}#${PICTURE_ANCHOR}`
				: undefined;
		return {
			id: `income-kind-${item.row}`,
			anchorId: incomeKindAnchorId(item.row, locale, item.label),
			label: item.label,
			labelLang: dataLang,
			amountShort: reported ? formatAmtShort(amt) : t.lensView.notReported,
			amountExact: reported ? formatAmtExact(amt) : t.lensView.notReported,
			shareLabel: reported && shareDenom > 0 ? formatPct(amt / shareDenom) : "–",
			share,
			colorSlot,
			colorShade,
			segmentKey,
			href,
			ringSubLabel: segmentKey === "other" ? t.explorer.otherRowTag : undefined,
			reported,
		};
	});

	const maxShare = rows.reduce((max, r) => (r.reported !== false ? Math.max(max, r.share) : max), 0);
	for (const row of rows) {
		row.maxShare = maxShare;
	}

	const segSources = positiveItems.slice(0, headCount).map((item) => item.label);
	if (overflow) segSources.push(t.explorer.otherSegment);
	const segShortLabels = assignRingShortLabels(segSources);

	const segments: ExplorerSegment[] = [];
	for (let i = 0; i < headCount; i++) {
		const item = positiveItems[i];
		const share = shareDenom > 0 ? item.amount / shareDenom : 0;
		const c = incomeColour(i);
		segments.push({
			key: String(i),
			label: item.label,
			shortLabel: segShortLabels[i],
			labelLang: dataLang,
			isOther: false,
			amountShort: formatAmtShort(item.amount),
			amountExact: formatAmtExact(item.amount),
			shareLabel: formatPct(share),
			shareDirectLabel: formatShareRounded(share, locale),
			share,
			value: item.amount,
			colorSlot: c.slot,
			colorShade: c.shade,
			href: drilldownRows.has(item.row)
				? `${incomeKindRoute(locale, fiscalYear, item.row, subpageView, item.label)}#${PICTURE_ANCHOR}`
				: undefined,
		});
	}

	if (overflow) {
		const tail = positiveItems.slice(headCount);
		const tailAmt = tail.reduce((sum, item) => sum + item.amount, 0);
		const tailShare = shareDenom > 0 ? tailAmt / shareDenom : 0;
		segments.push({
			key: "other",
			label: fill(t.explorer.otherSegmentWithCount, { label: t.explorer.otherSegment, count: otherCount }),
			shortLabel: segShortLabels[headCount],
			labelLang: undefined,
			isOther: true,
			amountShort: formatAmtShort(tailAmt),
			amountExact: formatAmtExact(tailAmt),
			shareLabel: formatPct(tailShare),
			shareDirectLabel: formatShareRounded(tailShare, locale),
			share: tailShare,
			value: tailAmt,
			colorSlot: "other",
			href: "#rest",
		});
	}

	const otherSeg = segments.find((s) => s.isOther);
	const otherNote =
		otherSeg && otherCount > 0
			? fill(t.explorer.otherRingNote, {
					label: t.explorer.otherSegment,
					count: otherCount,
					share: otherSeg.shareLabel,
				})
			: undefined;

	const shortAmount = formatAmtShort(totalDisplay);
	const exactAmount = formatAmtExact(totalDisplay);
	const hasNegative = incomeKinds.items.some((i) => i.amount !== null && i.amount < 0);

	return {
		rows,
		segments,
		outerRing: null,
		otherNote,
		ringNote: hasNegative ? inc.negativeAccountRingNote : undefined,
		expensesBasisNote: inc.ringOrdinaryIncomeNote,
		centreAmountShort: shortAmount,
		centreAmountExact: exactAmount,
		centreLabel: fill(inc.ringRootLabel[mode], { year: fiscalYear }),
		centreLabelLang: undefined,
		parentHref: undefined,
		parentLabel: undefined,
		parentLabelLang: undefined,
		pictureSwitchLegend: t.explorer.pictureSwitchLegend,
		pictureRingLabel: t.explorer.pictureRing,
		pictureBarsLabel: t.explorer.pictureBars,
		sumSummaryPrefix: t.explorer.sumPrefix,
		sumSummaryAmount: shortAmount,
		sumSummaryDetail: fill(t.explorer.sumDetail, { exactAmount }),
		expensesBasisSummary: t.explorer.ringBasisSummary,
	};
}

/**
 * Prepare LevelExplorer props for an income-kind account drill-down page
 * (e.g. /{year}/einnahmen/steuern/): parts are individual printed accounts
 * from units under 6.1.1 / 6.1.2, largest first, in shades of --hh-income,
 * with an outer context ring of all income kinds and a centre link back up.
 */
export function prepareIncomeKindExplorer(params: {
	row: number;
	kindLabel: string;
	kindLabelLang?: string;
	extracted: ExtractedRowAccounts;
	parentIncomeKinds: ExtractedIncomeKinds;
	drilldownRows: ReadonlySet<number>;
	locale: Locale;
	fiscalYear: number;
	rootView: YearViewMode;
	subpageView: YearViewMode;
}): PreparedLevelExplorer {
	const {
		row,
		kindLabel,
		kindLabelLang,
		extracted,
		parentIncomeKinds,
		drilldownRows,
		locale,
		fiscalYear,
		rootView,
		subpageView,
	} = params;
	const t = copy[locale];
	const inc = t.income;
	const dataLang = locale === "de" ? undefined : "de";
	const effectiveKindLang = kindLabelLang ?? (plainIncomeKindLabel(row, locale) ? undefined : dataLang);

	const accounts = extracted.accounts;
	const positiveAccounts = accounts.filter((a) => a.amount > 0);
	const positiveTotal = positiveAccounts.reduce((sum, a) => sum + a.amount, 0);
	const headCount = countIndividualByAmounts(
		positiveAccounts.map((a) => a.amount),
		positiveTotal,
		MAX_SHADED_SEGMENTS,
	);
	const otherCount = positiveAccounts.length - headCount;
	const overflow = otherCount > 0;

	const formatAmtShort = (val: number) => formatEuroShort(val, locale).replaceAll("-", TYPO_MINUS);
	const formatAmtExact = (val: number) => formatEuroExact(val, locale).replaceAll("-", TYPO_MINUS);
	const formatPct = (fraction: number) => formatShare(fraction, locale).replaceAll("-", TYPO_MINUS);

	const multiUnit = extracted.sources.length > 1;
	const shareDenom = extracted.accountsSum > 0 ? extracted.accountsSum : positiveTotal;

	let positiveIdx = 0;
	const rows: ExplorerRow[] = accounts.map((acc) => {
		const isPositive = acc.amount > 0;
		const share = isPositive && shareDenom > 0 ? acc.amount / shareDenom : 0;
		let colorSlot: ChartSlot | undefined;
		let colorShade: ShadeStep | undefined;
		let segmentKey = "negative";
		if (isPositive) {
			const idx = positiveIdx;
			positiveIdx += 1;
			const inOther = overflow && idx >= headCount;
			if (inOther) {
				colorSlot = "other";
				colorShade = undefined;
			} else {
				const c = incomeColour(idx);
				colorSlot = c.slot;
				colorShade = c.shade;
			}
			segmentKey = inOther ? "other" : String(idx);
		}
		const subLabel = multiUnit
			? acc.unitCode
				? fill(inc.accountWithUnitSubLabel, { item: acc.item, unitName: acc.unitName, code: acc.unitCode })
				: fill(inc.accountWithUnitNameOnlySubLabel, { item: acc.item, unitName: acc.unitName })
			: fill(inc.accountSubLabel, { item: acc.item });
		return {
			id: `acc-${acc.unitSlug}-${acc.item}`,
			label: acc.label,
			labelLang: dataLang,
			amountShort: formatAmtShort(acc.amount),
			amountExact: formatAmtExact(acc.amount),
			shareLabel: shareDenom > 0 ? formatPct(acc.amount / shareDenom) : "–",
			share,
			colorSlot,
			colorShade,
			segmentKey,
			href: undefined,
			subLabel,
			ringSubLabel: segmentKey === "other" ? t.explorer.otherRowTag : undefined,
			reported: true,
		};
	});

	const maxShare = rows.reduce((max, r) => Math.max(max, r.share), 0);
	for (const r of rows) {
		r.maxShare = maxShare;
	}

	const segSources = positiveAccounts.slice(0, headCount).map((a) => a.label);
	if (overflow) segSources.push(t.explorer.otherSegment);
	const segShortLabels = assignRingShortLabels(segSources);

	const segments: ExplorerSegment[] = [];
	for (let i = 0; i < headCount; i++) {
		const acc = positiveAccounts[i];
		const share = shareDenom > 0 ? acc.amount / shareDenom : 0;
		const c = incomeColour(i);
		segments.push({
			key: String(i),
			label: acc.label,
			shortLabel: segShortLabels[i],
			labelLang: dataLang,
			isOther: false,
			amountShort: formatAmtShort(acc.amount),
			amountExact: formatAmtExact(acc.amount),
			shareLabel: formatPct(share),
			shareDirectLabel: formatShareRounded(share, locale),
			share,
			value: acc.amount,
			colorSlot: c.slot,
			colorShade: c.shade,
			href: undefined,
		});
	}

	if (overflow) {
		const tail = positiveAccounts.slice(headCount);
		const tailAmt = tail.reduce((sum, a) => sum + a.amount, 0);
		const tailShare = shareDenom > 0 ? tailAmt / shareDenom : 0;
		segments.push({
			key: "other",
			label: fill(t.explorer.otherSegmentWithCount, { label: t.explorer.otherSegment, count: otherCount }),
			shortLabel: segShortLabels[headCount],
			labelLang: undefined,
			isOther: true,
			amountShort: formatAmtShort(tailAmt),
			amountExact: formatAmtExact(tailAmt),
			shareLabel: formatPct(tailShare),
			shareDirectLabel: formatShareRounded(tailShare, locale),
			share: tailShare,
			value: tailAmt,
			colorSlot: "other",
			href: "#rest",
		});
	}

	const otherSeg = segments.find((s) => s.isOther);
	const otherNote =
		otherSeg && otherCount > 0
			? fill(t.explorer.otherRingNote, {
					label: t.explorer.otherSegment,
					count: otherCount,
					share: otherSeg.shareLabel,
				})
			: undefined;

	// Outer context ring showing this kind's share of total ordinary income,
	// with clickable sibling slices for other income kinds.
	const parentPositive = parentIncomeKinds.positiveItems;
	const parentTotal = parentPositive.reduce((sum, k) => sum + k.amount, 0);
	const incomeRootHref = `${incomeRoute(locale, fiscalYear, rootView)}#${PICTURE_ANCHOR}`;
	let outerRing: OuterRingProps | null = null;
	if (parentTotal > 0) {
		let angleCursor = 0;
		const slices: OuterRingProps["slices"] = [];
		let highlight: OuterRingProps["highlight"] | null = null;
		let shareOfWhole = 0;
		for (const item of parentPositive) {
			const frac = item.amount / parentTotal;
			const startAngle = angleCursor;
			const endAngle = angleCursor + frac * Math.PI * 2;
			angleCursor = endAngle;
			const title = `${item.label}: ${formatAmtExact(item.amount)} (${formatPct(frac)})`;
			const isCurrent = item.row === row;
			const sliceHref = isCurrent
				? undefined
				: drilldownRows.has(item.row)
					? `${incomeKindRoute(locale, fiscalYear, item.row, subpageView, item.label)}#${PICTURE_ANCHOR}`
					: `${incomeRoute(locale, fiscalYear, rootView)}#${incomeKindAnchorId(item.row, locale, item.label)}`;
			slices.push({ startAngle, endAngle, title, titleLang: dataLang, href: sliceHref });
			if (isCurrent) {
				highlight = { startAngle, endAngle, title, titleLang: dataLang };
				shareOfWhole = frac;
			}
		}
		if (highlight) {
			outerRing = {
				slices,
				highlight,
				colorSlot: incomeColour().slot,
				nodeName: kindLabel,
				nodeNameLang: effectiveKindLang,
				shareNoteAfter: fill(inc.outerRingNote, { share: formatPct(shareOfWhole) }),
			};
		}
	}

	const hasNegative = accounts.some((a) => a.amount < 0);
	const shortAmount = formatAmtShort(extracted.accountsSum);
	const exactAmount = formatAmtExact(extracted.accountsSum);

	return {
		rows,
		segments,
		outerRing,
		otherNote,
		ringNote: hasNegative ? inc.negativeAccountRingNote : undefined,
		centreAmountShort: shortAmount,
		centreAmountExact: exactAmount,
		centreLabel: kindLabel,
		centreLabelLang: effectiveKindLang,
		parentHref: incomeRootHref,
		parentLabel: fill(inc.ringParentLabel, { year: fiscalYear }),
		parentLabelLang: undefined,
		pictureSwitchLegend: t.explorer.pictureSwitchLegend,
		pictureRingLabel: t.explorer.pictureRing,
		pictureBarsLabel: t.explorer.pictureBars,
		sumSummaryPrefix: t.explorer.sumPrefix,
		sumSummaryAmount: shortAmount,
		sumSummaryDetail: fill(t.explorer.sumDetail, { exactAmount }),
		expensesBasisSummary: t.explorer.ringBasisSummary,
	};
}

export interface LevyRowView {
	id: string;
	item: string;
	label: string;
	labelLang?: string;
	amountShort: string;
	amountExact: string;
	taxShareLabel: string;
}

export interface LevySourceLinkView {
	label: string;
	labelLang?: string;
	href: string;
	pagesText: string;
}

export interface LevyGroupView {
	anchorId?: string;
	heading: string;
	rows: LevyRowView[];
	totalLabel: string;
	totalShort: string;
	totalExact: string;
	totalTaxShareLabel: string;
	scopeNote?: string | null;
	taxOverviewNote?: string | null;
	gapNote: string | null;
	unreportedNote: string | null;
}

export interface PreparedDistrictStateLevies {
	sectionId: string;
	heading: string;
	intro: string;
	basisNote: string | null;
	tableRegionLabel: string;
	colPosition: string;
	colAmount: string;
	colTaxShare: string;
	transfers: LevyGroupView | null;
	interest: LevyGroupView | null;
	sourcePrefix: string;
	sources: LevySourceLinkView[];
}

/** Prepare pre-formatted props for DistrictStateLevies.svelte (no catalogue imports in component). */
export function prepareDistrictStateLeviesView(params: {
	levies: ExtractedDistrictStateLevies;
	locale: Locale;
	fiscalYear: number;
	subpageView: YearViewMode;
	municipality?: string;
	/** Set when the surrounding income overview shows annual accounts while levies come from a provisional plan column. */
	provisionalSourcePlanYear?: number | null;
}): PreparedDistrictStateLevies {
	const { levies, locale, fiscalYear, subpageView, municipality, provisionalSourcePlanYear = null } = params;
	const t = copy[locale];
	const inc = t.income;
	const lv = inc.levies;
	const dataLang = locale === "de" ? undefined : "de";
	const municipalityLabel = municipality ?? lv.defaultMunicipality;

	const formatAmtShort = (val: number) => formatEuroShort(val, locale).replaceAll("-", TYPO_MINUS);
	const formatAmtExact = (val: number) => formatEuroExact(val, locale).replaceAll("-", TYPO_MINUS);
	const formatShareCell = (frac: number | null) =>
		frac !== null ? formatShare(frac, locale).replaceAll("-", TYPO_MINUS) : "–";

	const buildGroup = (
		block: ExtractedLevyBlock,
		heading: string,
		totalLabel: string,
		scopeNote: string | null = null,
		anchorId?: string,
	): LevyGroupView | null => {
		if (block.accounts.length === 0) return null;
		const totalShare = levies.yearTaxes !== null && levies.yearTaxes > 0 ? block.accountsSum / levies.yearTaxes : null;
		const taxOverviewNote = block.taxOverviewSource
			? fill(lv.taxOverviewSourceNote, {
					year: fiscalYear,
					ordinal: formatOrdinal(block.taxOverviewSource.supplement, locale),
					sourcePlanYear: block.taxOverviewSource.sourcePlanYear,
					page: block.taxOverviewSource.page,
				})
			: null;
		const isRoundingOnlyGap =
			block.taxOverviewSource !== undefined &&
			block.unitRowGap !== null &&
			Math.abs(block.unitRowGap) <= block.accounts.length * block.taxOverviewSource.precisionEur;
		const gapNote =
			!isRoundingOnlyGap && block.unitRowGap !== null && block.unitRowGap !== 0 && block.printedUnitsRowSum !== null
				? fill(inc.unitGapNote, {
						row: block.row,
						accountsExact: formatAmtExact(block.accountsSum),
						unitRowExact: formatAmtExact(block.printedUnitsRowSum),
						gapExact: formatAmtExact(Math.abs(block.unitRowGap)),
					})
				: null;
		const unreportedNote =
			block.unreportedCount > 0
				? fill(block.unreportedCount === 1 ? inc.unreportedAccountsOne : inc.unreportedAccountsMany, {
						count: block.unreportedCount,
					})
				: null;
		return {
			anchorId,
			heading,
			rows: block.accounts.map((acc) => {
				if (acc.isOtherUnitsSummary) {
					const label =
						acc.otherUnitSingleName && acc.otherUnitCount === 1
							? fill(lv.interestOtherUnitOne, { unitName: acc.otherUnitSingleName })
							: acc.otherUnitCount && acc.otherUnitCount > 1
								? fill(lv.interestOtherUnitsMany, { count: acc.otherUnitCount })
								: lv.interestOtherUnitsGeneric;
					return {
						id: `${block.row}-other-units`,
						item: "",
						label,
						labelLang: undefined,
						amountShort: formatAmtShort(acc.amount),
						amountExact: formatAmtExact(acc.amount),
						taxShareLabel: formatShareCell(acc.shareOfTaxes),
					};
				}
				return {
					id: `${block.row}-${acc.unitSlug}-${acc.item || "row"}`,
					item: acc.item,
					label: normalizeAccountLabel(acc.label),
					labelLang: dataLang,
					amountShort: formatAmtShort(acc.amount),
					amountExact: formatAmtExact(acc.amount),
					taxShareLabel: formatShareCell(acc.shareOfTaxes),
				};
			}),
			totalLabel,
			totalShort: formatAmtShort(block.accountsSum),
			totalExact: formatAmtExact(block.accountsSum),
			totalTaxShareLabel: formatShareCell(totalShare),
			scopeNote,
			taxOverviewNote,
			gapNote,
			unreportedNote,
		};
	};

	// Merge provenance sources across row 15 and row 21, preserving unit order and deduplicating pages.
	const bySlug = new Map<string, { code: string | null; name: string; pages: Set<number>; hasNullPage: boolean }>();
	for (const src of [...levies.transfers.sources, ...levies.interest.sources]) {
		const existing = bySlug.get(src.slug);
		if (existing) {
			for (const p of src.pages) existing.pages.add(p);
			if (src.hasNullPage) existing.hasNullPage = true;
		} else {
			bySlug.set(src.slug, {
				code: src.code,
				name: src.name,
				pages: new Set(src.pages),
				hasNullPage: Boolean(src.hasNullPage),
			});
		}
	}
	const sources: LevySourceLinkView[] = [...bySlug.entries()].map(([slug, info]) => {
		const display = info.code ? `${info.code} ${info.name}` : info.name;
		return {
			label: display,
			labelLang: dataLang,
			href: `${unitRoute(locale, fiscalYear, slug, subpageView)}#${PICTURE_ANCHOR}`,
			pagesText: formatPagesOrDerived([...info.pages], locale, formatPages, info.hasNullPage),
		};
	});

	const intro =
		levies.yearTaxes !== null && levies.yearTaxes > 0
			? fill(lv.intro, { taxesShort: formatAmtShort(levies.yearTaxes) })
			: lv.introNoTaxes;

	const basisNote =
		provisionalSourcePlanYear !== null
			? fill(lv.provisionalPlanNote, { sourcePlanYear: provisionalSourcePlanYear, year: fiscalYear })
			: null;
	const sourcePrefix =
		provisionalSourcePlanYear !== null
			? fill(lv.sourcePlanPrefix, { sourcePlanYear: provisionalSourcePlanYear })
			: lv.sourcePrefix;

	const interestIsWhole = levies.interest.wholeBudgetIncluded === true;
	const interestScopeNote =
		levies.interest.accounts.length === 0
			? null
			: interestIsWhole
				? fill(lv.interestWholeNote, { wholeExact: formatAmtExact(levies.interest.accountsSum) })
				: fill(lv.interestPartialOnlyNote, { shownExact: formatAmtExact(levies.interest.accountsSum) });

	return {
		sectionId: lv.sectionId,
		heading: fill(lv.heading, { municipality: municipalityLabel }),
		intro,
		basisNote,
		tableRegionLabel: fill(lv.tableRegionLabel, { year: fiscalYear }),
		colPosition: lv.colPosition,
		colAmount: lv.colAmount,
		colTaxShare: lv.colTaxShare,
		transfers: buildGroup(levies.transfers, lv.transfersHeading, lv.totalTransfers),
		interest: buildGroup(
			levies.interest,
			lv.interestHeading,
			interestIsWhole ? lv.totalInterest : lv.totalInterestFinanceOnly,
			interestScopeNote,
			lv.interestSectionId,
		),
		sourcePrefix,
		sources,
	};
}

/**
 * Resolve the display label (and optional `lang` tag) for an income-kind drill-down page.
 * Official printed German labels stay German (`lang="de"` on English pages); the fallback
 * when neither root kind nor unit row prints a label comes strictly from the locale catalogue.
 */
export function resolveIncomeKindLabel(
	kindEntry: Pick<IncomeKindEntry, "label"> | undefined,
	extracted: Pick<ExtractedRowAccounts, "rowLabel">,
	row: number,
	locale: Locale,
): { label: string; labelLang?: string; printedLabel?: string } {
	const printed = kindEntry?.label ?? extracted.rowLabel;
	if (!printed) {
		return {
			label: fill(copy[locale].income.kindFallbackLabel, { row }),
			labelLang: undefined,
		};
	}
	const plain = plainIncomeKindLabel(row, locale);
	if (plain) {
		return {
			label: plain,
			labelLang: undefined,
			printedLabel: printed !== plain ? printed : undefined,
		};
	}
	return { label: printed, labelLang: locale === "de" ? undefined : "de" };
}

export { isOtherIncomeKind };

/** Load 6.1.1 / 6.1.2 UnitDetail maps across all released plans in `snapshots` (cached per plan year). */
export async function loadGeneralFinanceDetailsByPlanYear(
	ars: string,
	snapshots: ReadonlyMap<number, PlanSnapshot>,
): Promise<Map<number, Map<string, UnitDetail>>> {
	const result = new Map<number, Map<string, UnitDetail>>();
	await Promise.all(
		[...snapshots.entries()].map(async ([planYear, snap]) => {
			if (!snap.taskIndex) return;
			const gf = findGeneralFinanceUnits(snap.taskIndex);
			if (gf.allUnits.length === 0) return;
			const details = await loadGeneralFinanceUnitDetails(ars, planYear, gf.allUnits);
			result.set(planYear, details);
		}),
	);
	return result;
}

/**
 * Build the multi-year per-account course for an income-kind drill-down page
 * (such as `/{year}/einnahmen/steuern/`), covering every released fiscal year
 * from the earliest actual result through adopted plans and financial planning.
 * Plan and planning years are explicitly marked by basis; null cells stay null.
 */
export function prepareIncomeKindItemsCourse(params: {
	row: number;
	kindLabel: string;
	fiscalYear: number;
	budget: Budget;
	snapshots: ReadonlyMap<number, PlanSnapshot>;
	detailsByPlanYear: ReadonlyMap<number, ReadonlyMap<string, UnitDetail>>;
	locale: Locale;
	taxOverview?: TaxOverview | null;
}): PreparedItemsCourse {
	const { row, kindLabel, fiscalYear, budget, snapshots, detailsByPlanYear, locale, taxOverview } = params;
	const t = copy[locale];
	const inc = t.income;
	const dataLang = locale === "de" ? undefined : "de";

	const navigable = getNavigableYears(budget);
	const planning = getPlanningYears(budget);
	const allFy = [...navigable, ...planning].sort((a, b) => a.fiscal_year - b.fiscal_year);

	const rawYears: RawItemCourseYear[] = [];
	const itemMeta = new Map<
		string,
		{ itemCode: string | null; label: string; latestAmount: number; latestYear: number }
	>();
	const amountsByKey = new Map<string, Map<number, number | null>>();
	const planYearsDesc = [...snapshots.keys()].sort((a, b) => b - a);

	const tryExtractRowForPlan = (planYear: number, col: ColumnRef): ExtractedRowAccounts | null => {
		const snap = snapshots.get(planYear);
		const details = detailsByPlanYear.get(planYear);
		if (!snap?.taskIndex || !details) return null;
		const gf = findGeneralFinanceUnits(snap.taskIndex);
		if (gf.allUnits.length === 0) return null;
		const extracted = extractRowAccounts(gf.allUnits, details, row, col, taxOverview);
		return extracted.accounts.length > 0 ? extracted : null;
	};

	const resolveDetailedForFiscalYear = (
		fy: (typeof allFy)[number],
	): { extracted: ExtractedRowAccounts; basis: ItemCourseBasis } | null => {
		if (fy.status === "planning") {
			const direct = tryExtractRowForPlan(fy.best.plan_year, { fiscalYear: fy.fiscal_year, role: fy.best.role });
			if (direct) return { extracted: direct, basis: "planning" };
			for (const py of planYearsDesc) {
				if (py === fy.best.plan_year) continue;
				const alt = tryExtractRowForPlan(py, { fiscalYear: fy.fiscal_year, role: "planning" });
				if (alt) return { extracted: alt, basis: "planning" };
			}
			return null;
		}

		// Priority 1: actual column from primary plan or any other detailed plan carrying an actual column for this year.
		if (hasPlanActualColumn(fy)) {
			const directActual = tryExtractRowForPlan(fy.best.plan_year, { fiscalYear: fy.fiscal_year, role: "actual" });
			if (directActual) return { extracted: directActual, basis: "actual" };
		}
		for (const py of planYearsDesc) {
			if (hasPlanActualColumn(fy) && py === fy.best.plan_year) continue;
			const altActual = tryExtractRowForPlan(py, { fiscalYear: fy.fiscal_year, role: "actual" });
			if (altActual) return { extracted: altActual, basis: "actual" };
		}

		// Priority 2: planned column from fy.planned or any detailed plan carrying plan / previous_plan for this year
		// (marked honestly as "plan", never passed off as actual).
		if (fy.planned) {
			const directPlan = tryExtractRowForPlan(fy.planned.plan_year, {
				fiscalYear: fy.fiscal_year,
				role: fy.planned.role,
			});
			if (directPlan) return { extracted: directPlan, basis: "plan" };
		}
		for (const role of ["plan", "previous_plan"] as const) {
			for (const py of planYearsDesc) {
				const altPlan = tryExtractRowForPlan(py, { fiscalYear: fy.fiscal_year, role });
				if (altPlan) return { extracted: altPlan, basis: "plan" };
			}
		}
		return null;
	};

	for (const fy of allFy) {
		const hit = resolveDetailedForFiscalYear(fy);
		if (!hit) continue;
		const { extracted, basis } = hit;

		rawYears.push({ year: fy.fiscal_year, basis, isCurrentYear: fy.fiscal_year === fiscalYear });

		for (const acc of extracted.accounts) {
			const cleanLabel = normalizeAccountLabel(acc.label);
			const key = acc.item ? `item:${acc.item}` : `lbl:${normalizeSearchText(cleanLabel)}`;
			let yearMap = amountsByKey.get(key);
			if (!yearMap) {
				yearMap = new Map();
				amountsByKey.set(key, yearMap);
			}
			const prev = yearMap.get(fy.fiscal_year);
			yearMap.set(fy.fiscal_year, (prev ?? 0) + acc.amount);

			const existing = itemMeta.get(key);
			if (!existing || fy.fiscal_year >= existing.latestYear) {
				itemMeta.set(key, {
					itemCode: acc.item || existing?.itemCode || null,
					label: cleanLabel,
					latestAmount: yearMap.get(fy.fiscal_year) ?? acc.amount,
					latestYear: fy.fiscal_year,
				});
			}
		}
	}

	// Sort items by active-year amount (fallback: latest-year amount) descending.
	const sortedKeys = [...itemMeta.keys()].sort((a, b) => {
		const aCur = amountsByKey.get(a)?.get(fiscalYear) ?? itemMeta.get(a)?.latestAmount ?? 0;
		const bCur = amountsByKey.get(b)?.get(fiscalYear) ?? itemMeta.get(b)?.latestAmount ?? 0;
		if (bCur !== aCur) return bCur - aCur;
		return (itemMeta.get(a)?.label ?? "").localeCompare(itemMeta.get(b)?.label ?? "", "de-DE");
	});

	const series: RawItemCourseSeries[] = [];
	for (const [idx, key] of sortedKeys.entries()) {
		const meta = itemMeta.get(key);
		if (!meta) continue;
		const c = incomeColour(idx);
		series.push({
			id: key.replace(/[^a-z0-9_-]+/gi, "-"),
			itemCode: meta.itemCode,
			label: meta.label,
			labelLang: dataLang,
			colorSlot: c.slot,
			colorShade: c.shade,
			amountsByYear: amountsByKey.get(key) ?? new Map(),
		});
	}

	return prepareItemsCourseModel({
		locale,
		heading: inc.itemsCourseHeading,
		lead: inc.itemsCourseLead,
		tableSummary: inc.itemsCourseTableSummary,
		tableCaption: fill(inc.itemsCourseTableCaption, { kindName: kindLabel }),
		tableRegionLabel: fill(inc.itemsCourseTableRegionLabel, { kindName: kindLabel }),
		csvLabel: inc.itemsCourseCsvLabel,
		csvFileName: incomeKindYearsCsvFileName(locale, row, kindLabel),
		years: rawYears,
		series,
	});
}
