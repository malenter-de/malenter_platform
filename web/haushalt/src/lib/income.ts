// Pure domain extraction and presentation preparation for the income drill-down
// pages (/{year}/einnahmen/, /{year}/einnahmen/{kind}/, and /en/ equivalents)
// and "Was an Kreis und Land geht" / "What goes to the district and the state".
//
// Rules:
// - Req 1: units are located strictly by product-framework code under 6.1.1
//   (taxes & general transfers) and 6.1.2 (general financial management),
//   never by unit name or key.
// - Req 3: transfer expense accounts in 6.1.1 / 6.1.2 with share of
//   the year's taxes, plus interest paid of 6.1.2.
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
	incomeKindOriginalItemsCsvFileName,
	incomeKindRoute,
	incomeKindYearsCsvFileName,
	incomeRoute,
	type KindRouteRef,
	tableCsvDataHref,
	unitRoute,
	type YearViewMode,
} from "../i18n/routes.ts";
import { formatChartAccountLabel, lookupAccountChart } from "./accounts-chart.ts";
import { extractAccountsKindBreakdown, formatTopAccountsPreview, selectTopAccountsPreview } from "./accounts-items.ts";
import {
	type AnnualAccounts,
	type Budget,
	getUnit,
	type KindFigures,
	type Node,
	type RowBlock,
	type Table,
	type TaxOverview,
	type UnitDetail,
} from "./api/index.ts";
import {
	type ColumnRef,
	countIndividualByAmounts,
	escapeCsvCell,
	getColumnFigureIndex,
	getNavigableYears,
	getPlanningYears,
	hasPlanActualColumn,
	type LensIndex,
	PICTURE_ANCHOR,
	sumAmounts,
} from "./budget.ts";
import { type ChartSlot, incomeColour, MAX_SHADED_SEGMENTS, type ShadeStep } from "./colours.ts";
import type { PlanSnapshot } from "./compare.ts";
import { isOtherIncomeKind, sortIncomeKinds } from "./flow.ts";
import { formatEuroExact, formatEuroShort, formatOrdinal, formatShare, formatShareRounded } from "./format.ts";
import {
	type ItemCourseBasis,
	type PreparedItemsCourse,
	prepareItemsCourseModel,
	type RawItemCourseSeries,
	type RawItemCourseYear,
} from "./items-course.ts";
import {
	findKindBySlugEn,
	findResultRowNumberInDetails,
	KIND_SLUG_INTEREST_PAID,
	KIND_SLUG_TRANSFER_EXPENSES,
	requireRowBlock,
	rowPlainName,
} from "./row-blocks.ts";
import { normalizeSearchText } from "./search.ts";
import { sumSentence } from "./sum-sentence.ts";
import {
	type DroppedOriginalItemRowView,
	type DroppedOriginalItemsTableModel,
	formatPagesOrDerived,
} from "./supplements.ts";
import {
	resolveAcceptedTaxOverviewRow,
	resolveTaxOverviewPartialRow,
	resolveUnitAccountLabel,
} from "./tax-overview.ts";
import { fill, normalizePrintedLabel } from "./text.ts";
import {
	assignEllipsisFreeRingLabels,
	assignRingShortLabels,
	formatPages,
	type PreparedLevelExplorer,
} from "./view-helpers.ts";

export const TAX_TRANSFER_CODE_PREFIX = "6.1.1";
export const GENERAL_FINANCE_CODE_PREFIX = "6.1.2";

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
	block?: RowBlock | null;
	plain_de?: string | null;
	plain_en?: string | null;
	slug_de?: string | null;
	slug_en?: string | null;
}

export interface IncomeKindPositiveItem extends Omit<IncomeKindEntry, "amount"> {
	amount: number;
}

export interface ExtractedIncomeKinds {
	items: IncomeKindEntry[];
	positiveItems: IncomeKindPositiveItem[];
	zeroItems: IncomeKindPositiveItem[];
	unreportedItems: Omit<IncomeKindEntry, "amount">[];
	/** Sum of all reported kind amounts, or `null` when none are reported (never `0` over an empty set). */
	totalReported: number | null;
	printedTotal: number | null;
}

function organizeIncomeKinds(raw: readonly IncomeKindEntry[], printedTotal: number | null): ExtractedIncomeKinds {
	const positive: IncomeKindPositiveItem[] = [];
	const negative: IncomeKindPositiveItem[] = [];
	const zeroItems: IncomeKindPositiveItem[] = [];
	const unreportedItems: Omit<IncomeKindEntry, "amount">[] = [];
	const reportedAmounts: number[] = [];

	for (const entry of raw) {
		const meta: Omit<IncomeKindEntry, "amount"> = {
			row: entry.row,
			label: entry.label,
			block: entry.block,
			plain_de: entry.plain_de,
			plain_en: entry.plain_en,
			slug_de: entry.slug_de,
			slug_en: entry.slug_en,
		};
		if (entry.amount === null) {
			unreportedItems.push(meta);
			continue;
		}
		reportedAmounts.push(entry.amount);
		if (entry.amount > 0) {
			positive.push({ ...meta, amount: entry.amount });
		} else if (entry.amount < 0) {
			negative.push({ ...meta, amount: entry.amount });
		} else {
			zeroItems.push({ ...meta, amount: 0 });
		}
	}

	const sortedPositive = sortIncomeKinds(positive);
	negative.sort((a, b) => a.amount - b.amount || a.row - b.row);
	const items: IncomeKindEntry[] = [
		...sortedPositive,
		...negative,
		...unreportedItems.map((u) => ({ ...u, amount: null })),
	];

	return {
		items,
		positiveItems: sortedPositive,
		zeroItems,
		unreportedItems,
		totalReported: sumAmounts(reportedAmounts),
		printedTotal,
	};
}

/** Extract ordinary income kinds (`block === "ordinary_income"`, `sign === 1`) from a budget plan's root node for `col`. */
export function extractIncomeKindsFromNode(root: Node, col: ColumnRef): ExtractedIncomeKinds | null {
	const colIdx = getColumnFigureIndex(root.figures, col);
	if (colIdx === -1) return null;
	const kinds = root.kinds;
	if (!kinds || kinds.length === 0) return null;
	const incomeKinds = kinds
		.filter((k) => requireRowBlock(k, `root kind row ${k.row}`) === "ordinary_income" && k.sign === 1)
		.sort((a, b) => a.row - b.row);
	if (incomeKinds.length === 0) return null;

	const raw: IncomeKindEntry[] = incomeKinds.map((k) => ({
		row: k.row,
		label: k.label,
		block: k.block,
		plain_de: k.plain_de,
		plain_en: k.plain_en,
		slug_de: k.slug_de,
		slug_en: k.slug_en,
		amount: colIdx < k.amounts.length ? (k.amounts[colIdx] ?? null) : null,
	}));
	const organized = organizeIncomeKinds(raw, root.figures[colIdx]?.income ?? null);
	if (organized.positiveItems.length === 0 && organized.items.every((i) => i.amount === null)) {
		return null;
	}
	return organized;
}

/** Extract ordinary income kinds (`block === "ordinary_income"`, `sign === 1`) from released annual accounts. */
export function extractIncomeKindsFromAccounts(
	accounts: AnnualAccounts,
	printedIncome: number | null,
): ExtractedIncomeKinds | null {
	const colIdx = accounts.columns.findIndex((c) => c.fiscal_year === accounts.fiscal_year && c.role === "actual");
	if (colIdx === -1 || accounts.result.length === 0) return null;
	const incomeKinds = accounts.result
		.filter(
			(k) => requireRowBlock(k, `accounts ${accounts.fiscal_year} row ${k.row}`) === "ordinary_income" && k.sign === 1,
		)
		.sort((a, b) => a.row - b.row);
	if (incomeKinds.length === 0) return null;

	const raw: IncomeKindEntry[] = incomeKinds.map((k) => ({
		row: k.row,
		label: k.label,
		block: k.block,
		plain_de: k.plain_de,
		plain_en: k.plain_en,
		slug_de: k.slug_de,
		slug_en: k.slug_en,
		amount: colIdx < k.amounts.length ? (k.amounts[colIdx] ?? null) : null,
	}));
	const organized = organizeIncomeKinds(raw, printedIncome);
	if (organized.positiveItems.length === 0 && organized.items.every((i) => i.amount === null)) {
		return null;
	}
	return organized;
}

/** Return the root node's amount for a given result-form row in `col`, or null. */
export function getRootKindAmount(root: Node, row: number, col: ColumnRef): number | null {
	const colIdx = getColumnFigureIndex(root.figures, col);
	if (colIdx === -1 || !root.kinds) return null;
	const match = root.kinds.find((k) => k.row === row);
	if (!match || colIdx >= match.amounts.length) return null;
	return match.amounts[colIdx] ?? null;
}

/** Locate a kind on `root` by its canonical English address slug (`slug_en`) and optional `block`. */
export function getRootKindBySlug(root: Node, slugEn: string, block?: RowBlock): KindFigures | null {
	return findKindBySlugEn(root.kinds, slugEn, block);
}

/** Return the root node's amount for a kind identified by its semantic `slug_en` in `col`, or null. */
export function getRootKindAmountBySlug(root: Node, slugEn: string, col: ColumnRef, block?: RowBlock): number | null {
	const colIdx = getColumnFigureIndex(root.figures, col);
	if (colIdx === -1) return null;
	const match = getRootKindBySlug(root, slugEn, block);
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

export interface DroppedOriginalAccountLine {
	unitSlug: string;
	unitCode: string | null;
	unitName: string;
	row: number;
	item: string;
	label: string;
	originalAmount: number;
	page: number | null;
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
	/** Row-level entries used when a supplement dropped all single accounts of `row` that made up the row in full. */
	rowFallbackEntries: PrintedAccountLine[];
	/** Original non-zero single accounts dropped by a supplement, sorted largest first. */
	droppedOriginalAccounts: DroppedOriginalAccountLine[];
	/** Complete set of dropped original single accounts before partial-overview filtering (used in multi-year course). */
	allDroppedOriginalAccounts?: DroppedOriginalAccountLine[];
	/** Highest supplement number that dropped items in this row, if any. */
	droppedSupplementNumber: number | null;
	/** Sum of reported accounts (or row-fallback entries), or `null` when empty (never `0` over an empty set). */
	accountsSum: number | null;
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

/** Locate the row header line (`item === null`) for `row` in `col`, preferring tables with a non-null amount. */
function findIncomeRowHeaderForCol(
	detail: UnitDetail,
	preferredTable: Table,
	row: number,
	col: ColumnRef,
): { line: Table["lines"][number]; table: Table; colIdx: number } | null {
	const resultTables = [
		preferredTable,
		...detail.tables.filter((t) => t !== preferredTable && t.statement === "result"),
	];
	let fallback: { line: Table["lines"][number]; table: Table; colIdx: number } | null = null;
	for (const tbl of resultTables) {
		const colIdx = findTableColumnIndex(tbl, col);
		if (colIdx === -1) continue;
		const line = tbl.lines.find((l) => l.row === row && l.item === null);
		if (!line) continue;
		if (colIdx < line.amounts.length && line.amounts[colIdx] != null) {
			return { line, table: tbl, colIdx };
		}
		if (!fallback) fallback = { line, table: tbl, colIdx };
	}
	return fallback;
}

/**
 * Extract single taxes/levies for `row` from a supplementary budget's
 * preliminary-report tax overview (`getTaxOverview`, § 6 Abs. 1 Nr. 1 GemHVO)
 * when a supplemented year drops the unit's printed item breakdown.
 * Returns null unless `col.role === "plan"`, at least one non-total
 * `supplementary_budget` line exists for `(row, col.fiscalYear)` (either as the
 * selected value or in `others`), AND the overview row sum agrees with the
 * unit(s)' printed row header total within rounding (`lineCount * precisionEur`).
 */
export function extractTaxOverviewRowAccounts(
	taxOverview: TaxOverview | null | undefined,
	row: number,
	col: ColumnRef,
	units: readonly Node[],
	detailsBySlug: ReadonlyMap<string, UnitDetail>,
): ExtractedRowAccounts | null {
	const firstUnit = units[0];
	const firstSlug = firstUnit?.unit?.slug ?? "";
	const firstDetail = firstSlug ? detailsBySlug.get(firstSlug) : undefined;
	const unitDetails: UnitDetail[] = [];
	for (const unitNode of units) {
		const slug = unitNode.unit?.slug;
		if (!slug) continue;
		const detail = detailsBySlug.get(slug);
		if (detail) unitDetails.push(detail);
	}
	const accepted = resolveAcceptedTaxOverviewRow(taxOverview, row, col, unitDetails);
	if (!accepted) return null;

	const accounts: PrintedAccountLine[] = accepted.lines
		.map(({ line, obs }) => ({
			unitSlug: firstDetail?.unit.slug ?? firstSlug,
			unitCode: firstDetail?.unit.code ?? firstUnit?.code ?? null,
			unitName: firstDetail?.unit.name ?? firstUnit?.label ?? "",
			row,
			item: line.account ?? "",
			label: resolveUnitAccountLabel(unitDetails, row, line.account, line.label_de),
			amount: obs.amount_eur,
			page: obs.page,
		}))
		.sort((a, b) => b.amount - a.amount || a.label.localeCompare(b.label, "de-DE"));

	const unitRowGap = accepted.printedUnitsRowSum - accepted.accountsSum;
	// L3: cite the unit's own partial-plan page(s) on the unit source entry, never preliminary-report
	// page 12 (which is already cited explicitly via `taxOverviewSource.page`).
	const sources: AccountUnitSource[] = firstDetail
		? [
				{
					slug: firstDetail.unit.slug,
					code: firstDetail.unit.code ?? firstUnit?.code ?? null,
					name: firstDetail.unit.name,
					pages: accepted.unitRowPages,
				},
			]
		: [];

	return {
		row,
		rowLabel: accepted.rowLabel,
		accounts,
		rowFallbackEntries: [],
		droppedOriginalAccounts: [],
		droppedSupplementNumber: null,
		accountsSum: accepted.accountsSum,
		printedUnitsRowSum: accepted.printedUnitsRowSum,
		unitRowGap,
		unreportedCount: 0,
		sources,
		taxOverviewSource: accepted.meta,
	};
}

/**
 * Extract printed account lines below `row` across the matched general-finance
 * units for `col`, largest first. Enforces Req 4 (never turns null into 0) and
 * Req 5 (tracks exact unit row totals and computes any gap). When a
 * supplementary budget dropped the unit's item breakdown and `taxOverview`
 * carries `supplementary_budget` figures for `(row, col.fiscalYear)`, falls
 * back to those rounded preliminary-report figures with explicit source meta;
 * otherwise, where original items made up the dropped row in full (difference
 * 0 after zero items), populates `rowFallbackEntries` with the row's amount in
 * force and `droppedOriginalAccounts` with the original single accounts.
 */
export function extractRowAccounts(
	units: readonly Node[],
	detailsBySlug: ReadonlyMap<string, UnitDetail>,
	row: number,
	col: ColumnRef,
	taxOverview?: TaxOverview | null,
): ExtractedRowAccounts {
	const accounts: PrintedAccountLine[] = [];
	const rowFallbackEntries: PrintedAccountLine[] = [];
	const droppedOriginalAccounts: DroppedOriginalAccountLine[] = [];
	const sources: AccountUnitSource[] = [];
	const printedRowValues: number[] = [];
	let allContributingUnitsHavePrintedRow = true;
	let unreportedCount = 0;
	let droppedSupplementNumber: number | null = null;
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

		const rowHeader = findIncomeRowHeaderForCol(detail, table, row, col);
		const rowHeaderLine = rowHeader?.line ?? null;
		if (rowHeaderLine && !rowLabel) {
			rowLabel = rowHeaderLine.label;
		}

		const hasAnyReportedItem = itemLines.some(
			(l) => (colIdx < l.amounts.length ? (l.amounts[colIdx] ?? null) : null) !== null,
		);

		if (!hasAnyReportedItem) {
			const droppedLines = itemLines.filter(
				(l) => (l.replaced && colIdx < l.replaced.length ? (l.replaced[colIdx] ?? null) : null) !== null,
			);
			if (droppedLines.length === 0) {
				unreportedCount += itemLines.length;
				continue;
			}

			// Supplement dropped all single accounts of this row.
			const rowInForce =
				rowHeader && rowHeader.colIdx < rowHeader.line.amounts.length
					? (rowHeader.line.amounts[rowHeader.colIdx] ?? null)
					: null;
			const rowRep =
				rowHeader?.line.replaced && rowHeader.colIdx < rowHeader.line.replaced.length
					? (rowHeader.line.replaced[rowHeader.colIdx] ?? null)
					: null;
			const rowOriginal = rowRep ? rowRep.amount_eur : rowInForce;

			const origNonZero: DroppedOriginalAccountLine[] = [];
			let rowSuppNum: number | null = rowRep?.supplement ?? null;
			for (const line of itemLines) {
				const rep = line.replaced && colIdx < line.replaced.length ? (line.replaced[colIdx] ?? null) : null;
				if (rep && (rowSuppNum === null || rep.supplement > rowSuppNum)) {
					rowSuppNum = rep.supplement;
				}
				const origAmt = rep?.amount_eur ?? null;
				if (origAmt !== null && origAmt !== 0) {
					origNonZero.push({
						unitSlug: detail.unit.slug,
						unitCode: detail.unit.code ?? unitNode.code,
						unitName: detail.unit.name,
						row,
						item: line.item ?? "",
						label: line.label,
						originalAmount: origAmt,
						page: rep?.page ?? line.page ?? null,
					});
				}
			}

			const origSum = sumAmounts(origNonZero.map((item) => item.originalAmount));
			const coversRowInFull =
				origSum !== null && rowOriginal !== null && origSum === rowOriginal && rowInForce !== null;

			if (coversRowInFull && rowHeaderLine) {
				if (rowSuppNum !== null && (droppedSupplementNumber === null || rowSuppNum > droppedSupplementNumber)) {
					droppedSupplementNumber = rowSuppNum;
				}
				const rowPage = rowHeaderLine.page ?? 0;
				rowFallbackEntries.push({
					unitSlug: detail.unit.slug,
					unitCode: detail.unit.code ?? unitNode.code,
					unitName: detail.unit.name,
					row,
					item: "",
					label: rowHeaderLine.label,
					amount: rowInForce,
					page: rowPage,
				});
				droppedOriginalAccounts.push(...origNonZero);
				printedRowValues.push(rowInForce);
				sources.push({
					slug: detail.unit.slug,
					code: detail.unit.code ?? unitNode.code,
					name: detail.unit.name,
					pages: rowPage > 0 ? [rowPage] : [],
					...(rowHeaderLine.page === null ? { hasNullPage: true } : {}),
				});
			}
			continue;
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
			if (rowHeader && rowHeader.colIdx < rowHeader.line.amounts.length) {
				unitRowAmt = rowHeader.line.amounts[rowHeader.colIdx] ?? null;
			}
			if (unitRowAmt !== null) {
				printedRowValues.push(unitRowAmt);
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

		const unitDetails: UnitDetail[] = [];
		for (const unitNode of units) {
			const slug = unitNode.unit?.slug;
			if (!slug) continue;
			const detail = detailsBySlug.get(slug);
			if (detail) unitDetails.push(detail);
		}
		const partial = resolveTaxOverviewPartialRow(taxOverview, row, col, unitDetails);
		if (partial) {
			const firstUnit = units[0];
			const firstSlug = firstUnit?.unit?.slug ?? "";
			const firstDetail = firstSlug ? detailsBySlug.get(firstSlug) : undefined;
			const partialAccounts: PrintedAccountLine[] = partial.lines
				.map(({ line, obs }) => ({
					unitSlug: firstDetail?.unit.slug ?? firstSlug,
					unitCode: firstDetail?.unit.code ?? firstUnit?.code ?? null,
					unitName: firstDetail?.unit.name ?? firstUnit?.label ?? "",
					row,
					item: line.account ?? "",
					label: resolveUnitAccountLabel(unitDetails, row, line.account, line.label_de),
					amount: obs.amount_eur,
					page: obs.page,
				}))
				.sort((a, b) => b.amount - a.amount || a.label.localeCompare(b.label, "de-DE"));
			const partialFallbacks: PrintedAccountLine[] =
				partial.remainderAmount > 0
					? [
							{
								unitSlug: firstDetail?.unit.slug ?? firstSlug,
								unitCode: firstDetail?.unit.code ?? firstUnit?.code ?? null,
								unitName: firstDetail?.unit.name ?? firstUnit?.label ?? "",
								row,
								item: "",
								label: partial.rowLabel ?? "",
								amount: partial.remainderAmount,
								page: partial.unitRowPages[0] ?? 0,
							},
						]
					: [];
			const remainingDropped = droppedOriginalAccounts
				.filter((acc) => !partial.accountsByCode.has(acc.item.trim()))
				.sort((a, b) => b.originalAmount - a.originalAmount || a.item.localeCompare(b.item, "de-DE"));
			const allDroppedSorted = [...droppedOriginalAccounts].sort(
				(a, b) => b.originalAmount - a.originalAmount || a.item.localeCompare(b.item, "de-DE"),
			);
			const partialEffective = [...partialAccounts, ...partialFallbacks];
			const partialSum = sumAmounts(partialEffective.map((a) => a.amount));
			const partialSources: AccountUnitSource[] = firstDetail
				? [
						{
							slug: firstDetail.unit.slug,
							code: firstDetail.unit.code ?? firstUnit?.code ?? null,
							name: firstDetail.unit.name,
							pages: partial.unitRowPages,
						},
					]
				: [];
			return {
				row,
				rowLabel: partial.rowLabel ?? rowLabel,
				accounts: partialAccounts,
				rowFallbackEntries: partialFallbacks,
				droppedOriginalAccounts: remainingDropped,
				allDroppedOriginalAccounts: allDroppedSorted,
				droppedSupplementNumber,
				accountsSum: partialSum,
				printedUnitsRowSum: partial.printedUnitsRowSum,
				unitRowGap: partialSum !== null ? partial.printedUnitsRowSum - partialSum : null,
				unreportedCount: 0,
				sources: partialSources,
				taxOverviewSource: partial.meta,
			};
		}
	}
	rowFallbackEntries.sort((a, b) => b.amount - a.amount || a.unitSlug.localeCompare(b.unitSlug, "de-DE"));
	droppedOriginalAccounts.sort((a, b) => b.originalAmount - a.originalAmount || a.item.localeCompare(b.item, "de-DE"));

	const effectiveEntries = [...accounts, ...rowFallbackEntries];
	const accountsSum = sumAmounts(effectiveEntries.map((a) => a.amount));
	const printedUnitsRowSum =
		printedRowValues.length > 0 && allContributingUnitsHavePrintedRow ? sumAmounts(printedRowValues) : null;
	const unitRowGap = printedUnitsRowSum !== null && accountsSum !== null ? printedUnitsRowSum - accountsSum : null;

	return {
		row,
		rowLabel,
		accounts,
		rowFallbackEntries,
		droppedOriginalAccounts,
		droppedSupplementNumber,
		accountsSum,
		printedUnitsRowSum,
		unitRowGap,
		unreportedCount,
		sources,
	};
}

export interface ContributingUnitIncomeEntry {
	unitSlug: string;
	unitCode: string | null;
	unitName: string;
	amount: number;
}

/**
 * Find leaf units outside `excludeUnits` (e.g. outside 6.1.1 / 6.1.2) that
 * report a non-zero amount for ordinary income `row` in `col`, sorted largest first.
 * Never double-counts parent/child units because only leaf units are included.
 */
export function extractOtherContributingUnits(
	index: LensIndex,
	excludeUnits: readonly Node[],
	row: number,
	col: ColumnRef,
): ContributingUnitIncomeEntry[] {
	const excludeIds = new Set(excludeUnits.map((u) => u.id));
	const entries: ContributingUnitIncomeEntry[] = [];
	for (const node of index.byId.values()) {
		if (node.kind !== "unit" || !node.unit) continue;
		if (excludeIds.has(node.id)) continue;
		if ((index.childrenByParent.get(node.id)?.length ?? 0) > 0) continue;
		const amt = getRootKindAmount(node, row, col);
		if (amt === null || amt === 0) continue;
		entries.push({
			unitSlug: node.unit.slug,
			unitCode: node.unit.code ?? node.code ?? null,
			unitName: node.unit.name,
			amount: amt,
		});
	}
	entries.sort((a, b) => b.amount - a.amount || a.unitName.localeCompare(b.unitName, "de-DE"));
	return entries;
}

/**
 * Return the list of ordinary income rows that open as drill-down pages in a
 * budget plan: positive rows with reported account lines (or supplement row
 * fallbacks) in the central general-finance units (`6.1.1` / `6.1.2`).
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
		if (extracted.accounts.length > 0 || extracted.rowFallbackEntries.length > 0) {
			rows.push(kind.row);
		}
	}
	return rows;
}

export interface IncomeOverviewRowPreview {
	topLine?: string;
	topLineLang?: string;
	dominanceNote?: string;
	/** True when any previewed account label was cut off in the source plan ("…"). */
	hasTruncatedLabel?: boolean;
}

/**
 * Build at-a-glance top-account / top-unit preview lines (Req 2) for a budget
 * plan's income overview page by combining central-unit accounts and other
 * contributing leaf units for each positive income kind.
 */
export function buildPlanIncomeOverviewPreviews(params: {
	incomeKinds: ExtractedIncomeKinds;
	index: LensIndex;
	generalFinanceUnits: GeneralFinanceUnits;
	detailsBySlug: ReadonlyMap<string, UnitDetail>;
	col: ColumnRef;
	locale: Locale;
	taxOverview?: TaxOverview | null;
}): Map<number, IncomeOverviewRowPreview> {
	const { incomeKinds, index, generalFinanceUnits, detailsBySlug, col, locale, taxOverview } = params;
	const map = new Map<number, IncomeOverviewRowPreview>();
	const dataLang = locale === "de" ? undefined : "de";

	for (const kind of incomeKinds.positiveItems) {
		const entries: { label: string; amount: number; isTruncatedInPlan: boolean }[] = [];
		if (generalFinanceUnits.allUnits.length > 0) {
			const extracted = extractRowAccounts(generalFinanceUnits.allUnits, detailsBySlug, kind.row, col, taxOverview);
			for (const acc of extracted.accounts) {
				if (acc.amount > 0) {
					const formatted = formatChartAccountLabel(acc.item, acc.label, locale);
					entries.push({
						label: formatted.label,
						amount: acc.amount,
						isTruncatedInPlan: formatted.isTruncatedInPlan,
					});
				}
			}
			if (!extracted.taxOverviewSource) {
				for (const fb of extracted.rowFallbackEntries) {
					if (fb.amount > 0) {
						entries.push({ label: normalizePrintedLabel(fb.unitName), amount: fb.amount, isTruncatedInPlan: false });
					}
				}
			}
		}
		const otherUnits = extractOtherContributingUnits(index, generalFinanceUnits.allUnits, kind.row, col);
		for (const u of otherUnits) {
			if (u.amount > 0) {
				entries.push({ label: normalizePrintedLabel(u.unitName), amount: u.amount, isTruncatedInPlan: false });
			}
		}
		const selected = selectTopAccountsPreview(entries, 3);
		const topLine = formatTopAccountsPreview(selected, locale, 3);
		if (topLine) {
			map.set(kind.row, {
				topLine,
				topLineLang: dataLang,
				hasTruncatedLabel: selected.some((e) => e.isTruncatedInPlan),
			});
		}
	}
	return map;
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
	rowLabel?: string | null;
	accounts: LevyAccountEntry[];
	accountsSum: number | null;
	printedUnitsRowSum: number | null;
	unitRowGap: number | null;
	unreportedCount: number;
	sources: AccountUnitSource[];
	/** True when interest came from a printed interest-paid summary line (no sub-accounts printed). */
	fromRowLineOnly?: boolean;
	/** True when interest includes the whole budget (interest paid of root); false when finance-unit only. */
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

function getNodeInterestPaidAmount(node: Node, col: ColumnRef): number | null {
	const colIdx = getColumnFigureIndex(node.figures, col);
	if (colIdx === -1 || !node.kinds) return null;
	const match =
		findKindBySlugEn(node.kinds, KIND_SLUG_INTEREST_PAID, "financial") ??
		node.kinds.find((k) => requireRowBlock(k, `node kind row ${k.row}`) === "financial" && k.sign === -1);
	if (!match || colIdx >= match.amounts.length) return null;
	return match.amounts[colIdx] ?? null;
}

/**
 * Read whole-budget gross interest paid (`block === "financial"`, `sign === -1` on root)
 * and identify leaf units outside `financeUnits` that report interest paid in `col`.
 */
export function extractWholeBudgetInterest(
	index: LensIndex,
	financeUnits: readonly Node[],
	col: ColumnRef,
): WholeBudgetInterestContext | null {
	const rootInterest = getNodeInterestPaidAmount(index.root, col);
	if (rootInterest === null || rootInterest <= 0) return null;
	const financeIds = new Set(financeUnits.map((u) => u.id));
	const otherUnits: { name: string; amount: number }[] = [];
	for (const node of index.byId.values()) {
		if (node.kind !== "unit" || financeIds.has(node.id)) continue;
		if ((index.childrenByParent.get(node.id)?.length ?? 0) > 0) continue;
		const amt = getNodeInterestPaidAmount(node, col);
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
 * - Transfer expense accounts (`grants-and-levies`, block `ordinary_expenses`) in
 *   units under 6.1.1 and 6.1.2, with share of the year's taxes.
 * - Interest (`interest-paid`, block `financial`) of units under 6.1.2 plus any
 *   remaining interest paid by other units so the total equals the whole budget's
 *   gross interest paid (or explicitly marks finance-only scope when absent).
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

	const allDetails = allUnits
		.map((u) => (u.unit?.slug ? detailsBySlug.get(u.unit.slug) : undefined))
		.filter((d): d is UnitDetail => Boolean(d));
	const financeDetails = financeUnits
		.map((u) => (u.unit?.slug ? detailsBySlug.get(u.unit.slug) : undefined))
		.filter((d): d is UnitDetail => Boolean(d));

	const transferRow = findResultRowNumberInDetails(allDetails, KIND_SLUG_TRANSFER_EXPENSES, "ordinary_expenses");
	const rawTransfers =
		transferRow !== null
			? extractRowAccounts(allUnits, detailsBySlug, transferRow, col, taxOverview)
			: {
					row: 0,
					rowLabel: null,
					accounts: [],
					rowFallbackEntries: [],
					droppedOriginalAccounts: [],
					droppedSupplementNumber: null,
					accountsSum: null,
					printedUnitsRowSum: null,
					unitRowGap: null,
					unreportedCount: 0,
					sources: [],
				};
	const effectiveTransfers = [...rawTransfers.accounts, ...rawTransfers.rowFallbackEntries];
	const transfers: ExtractedLevyBlock = {
		row: transferRow ?? 0,
		rowLabel: rawTransfers.rowLabel,
		accounts: effectiveTransfers.map((a) => ({ ...a, shareOfTaxes: shareOf(a.amount) })),
		accountsSum: rawTransfers.accountsSum,
		printedUnitsRowSum: rawTransfers.printedUnitsRowSum,
		unitRowGap: rawTransfers.unitRowGap,
		unreportedCount: rawTransfers.unreportedCount,
		sources: rawTransfers.sources,
		...(rawTransfers.taxOverviewSource ? { taxOverviewSource: rawTransfers.taxOverviewSource } : {}),
	};

	const interestRow = findResultRowNumberInDetails(financeDetails, KIND_SLUG_INTEREST_PAID, "financial");
	const rawInterest =
		interestRow !== null
			? extractRowAccounts(financeUnits, detailsBySlug, interestRow, col)
			: {
					row: 0,
					rowLabel: null,
					accounts: [],
					rowFallbackEntries: [],
					droppedOriginalAccounts: [],
					droppedSupplementNumber: null,
					accountsSum: null,
					printedUnitsRowSum: null,
					unitRowGap: null,
					unreportedCount: 0,
					sources: [],
				};
	const effectiveInterest = [...rawInterest.accounts, ...rawInterest.rowFallbackEntries];
	let interest: ExtractedLevyBlock = {
		row: interestRow ?? 0,
		accounts: effectiveInterest.map((a) => ({ ...a, shareOfTaxes: shareOf(a.amount) })),
		accountsSum: rawInterest.accountsSum,
		printedUnitsRowSum: rawInterest.printedUnitsRowSum,
		unitRowGap: rawInterest.unitRowGap,
		unreportedCount: rawInterest.unreportedCount,
		sources: rawInterest.sources,
	};

	// Fallback for 6.1.2 interest when the unit prints its interest row as a single line without sub-accounts
	// (only if no sub-account items exist at all — never override a column where items exist as null!).
	if (
		interestRow !== null &&
		interest.accounts.length === 0 &&
		rawInterest.unreportedCount === 0 &&
		financeUnits.length > 0
	) {
		const rowOnlyEntries: LevyAccountEntry[] = [];
		const rowOnlySources: AccountUnitSource[] = [];
		for (const unitNode of financeUnits) {
			const slug = unitNode.unit?.slug;
			if (!slug) continue;
			const detail = detailsBySlug.get(slug);
			if (!detail) continue;
			const table = pickRowResultTable(detail, interestRow);
			if (!table) continue;
			const colIdx = findTableColumnIndex(table, col);
			if (colIdx === -1) continue;
			const rowLine = table.lines.find((l) => l.row === interestRow && l.item === null);
			if (!rowLine || colIdx >= rowLine.amounts.length) continue;
			const amt = rowLine.amounts[colIdx] ?? null;
			if (amt === null || amt === 0) continue;
			const rowPage = rowLine.page ?? 0;
			rowOnlyEntries.push({
				unitSlug: detail.unit.slug,
				unitCode: detail.unit.code ?? unitNode.code,
				unitName: detail.unit.name,
				row: interestRow,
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
		const sum = sumAmounts(rowOnlyEntries.map((e) => e.amount));
		if (rowOnlyEntries.length > 0 && sum !== null) {
			rowOnlyEntries.sort((a, b) => b.amount - a.amount);
			interest = {
				row: interestRow,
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

	if (
		interest.accounts.length > 0 &&
		interest.accountsSum !== null &&
		wholeBudgetInterest &&
		wholeBudgetInterest.total > 0
	) {
		const diff = wholeBudgetInterest.total - interest.accountsSum;
		if (diff > 0) {
			const otherUnits = wholeBudgetInterest.otherUnits ?? [];
			const otherUnitsSum = sumAmounts(otherUnits.map((u) => u.amount));
			const otherUnitsMatchDiff =
				otherUnitsSum !== null &&
				otherUnits.length > 0 &&
				Math.abs(otherUnitsSum - diff) <= Math.max(1, otherUnits.length);
			interest = {
				...interest,
				accounts: [
					...interest.accounts,
					{
						unitSlug: "__other-units__",
						unitCode: null,
						unitName: "",
						row: interest.row,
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
			hrefs.set(item.row, `${incomeKindRoute(locale, fiscalYear, item, subpageView)}#${PICTURE_ANCHOR}`);
		} else {
			hrefs.set(item.row, `${baseIncomeRoute}#${incomeKindAnchorId(item, locale)}`);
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
	rowPreviews?: ReadonlyMap<number, IncomeOverviewRowPreview>;
}): PreparedLevelExplorer {
	const { incomeKinds, drilldownRows, locale, fiscalYear, isActual, subpageView, rowPreviews } = params;
	const t = copy[locale];
	const inc = t.income;
	const mode: FigureMode = isActual ? "actual" : "planned";
	const dataLang = locale === "de" ? undefined : "de";

	const positiveItems = incomeKinds.positiveItems;
	const positiveTotal = sumAmounts(positiveItems.map((item) => item.amount));
	const headCount =
		positiveTotal !== null
			? countIndividualByAmounts(
					positiveItems.map((item) => item.amount),
					positiveTotal,
					MAX_SHADED_SEGMENTS,
				)
			: 0;
	const otherCount = positiveItems.length - headCount;
	const overflow = otherCount > 0;

	const formatAmtShort = (val: number) => formatEuroShort(val, locale).replaceAll("-", TYPO_MINUS);
	const formatAmtExact = (val: number) => formatEuroExact(val, locale).replaceAll("-", TYPO_MINUS);
	const formatPct = (fraction: number) => formatShare(fraction, locale).replaceAll("-", TYPO_MINUS);

	const totalDisplay = incomeKinds.printedTotal ?? incomeKinds.totalReported;
	const shareDenom = positiveTotal !== null && positiveTotal > 0 ? positiveTotal : totalDisplay;

	const displayForKind = (entry: IncomeKindEntry | IncomeKindPositiveItem) => {
		const normalized = normalizePrintedLabel(entry.label).trim();
		const plain = rowPlainName(entry, locale);
		if (plain) {
			const official = normalized && normalized.toLowerCase() !== plain.toLowerCase() ? normalized : undefined;
			return {
				label: plain,
				labelLang: undefined as string | undefined,
				printedLabel: official,
				printedLabelLang: official ? dataLang : undefined,
			};
		}
		return {
			label: normalized,
			labelLang: dataLang,
			printedLabel: undefined as string | undefined,
			printedLabelLang: undefined as string | undefined,
		};
	};

	let positiveIdx = 0;
	const rows: ExplorerRow[] = incomeKinds.items.map((item) => {
		const reported = item.amount !== null;
		const amt = item.amount ?? 0;
		const isPositive = reported && amt > 0;
		const share = isPositive && shareDenom !== null && shareDenom > 0 ? amt / shareDenom : 0;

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
		const disp = displayForKind(item);
		const href =
			reported && drilldownRows.has(item.row)
				? `${incomeKindRoute(locale, fiscalYear, item, subpageView)}#${PICTURE_ANCHOR}`
				: undefined;
		const preview = rowPreviews?.get(item.row);
		return {
			id: `income-kind-${item.row}`,
			anchorId: incomeKindAnchorId(item, locale),
			label: disp.label,
			labelLang: disp.labelLang,
			printedLabel: disp.printedLabel,
			printedLabelLang: disp.printedLabelLang,
			amountShort: reported ? formatAmtShort(amt) : t.lensView.notReported,
			amountExact: reported ? formatAmtExact(amt) : t.lensView.notReported,
			shareLabel: reported && shareDenom !== null && shareDenom > 0 ? formatPct(amt / shareDenom) : "–",
			share,
			colorSlot,
			colorShade,
			segmentKey,
			href,
			subLabel: preview?.topLine,
			subLabelLang: preview?.topLineLang,
			note: preview?.dominanceNote,
			ringSubLabel: segmentKey === "other" ? t.explorer.otherRowTag : undefined,
			reported,
		};
	});

	const maxShare = rows.reduce((max, r) => (r.reported !== false ? Math.max(max, r.share) : max), 0);
	for (const row of rows) {
		row.maxShare = maxShare;
	}

	const segDisplayItems = positiveItems.slice(0, headCount).map((item) => displayForKind(item));
	const segSources = segDisplayItems.map((d) => d.label);
	if (overflow) segSources.push(t.explorer.otherSegment);
	const segShortLabels = assignRingShortLabels(segSources);

	const segments: ExplorerSegment[] = [];
	for (let i = 0; i < headCount; i++) {
		const item = positiveItems[i];
		const disp = segDisplayItems[i];
		const share = shareDenom !== null && shareDenom > 0 ? item.amount / shareDenom : 0;
		const c = incomeColour(i);
		segments.push({
			key: String(i),
			label: disp.label,
			shortLabel: segShortLabels[i],
			labelLang: disp.labelLang,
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
				? `${incomeKindRoute(locale, fiscalYear, item, subpageView)}#${PICTURE_ANCHOR}`
				: undefined,
		});
	}

	if (overflow) {
		const tail = positiveItems.slice(headCount);
		const tailAmt = sumAmounts(tail.map((item) => item.amount));
		if (tailAmt !== null) {
			const tailShare = shareDenom !== null && shareDenom > 0 ? tailAmt / shareDenom : 0;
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

	const shortAmount = totalDisplay !== null ? formatAmtShort(totalDisplay) : t.lensView.notReported;
	const exactAmount = totalDisplay !== null ? formatAmtExact(totalDisplay) : t.lensView.notReported;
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
		sumSummaryDetail: sumSentence(
			incomeKinds.items.map((item) => item.amount ?? 0),
			totalDisplay,
			locale,
		),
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
	wholeRowAmount?: number | null;
	otherUnits?: readonly ContributingUnitIncomeEntry[];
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
		wholeRowAmount = null,
		otherUnits = [],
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
	const currentKindEntry = parentIncomeKinds.items.find((item) => item.row === row);
	const effectiveKindLang = kindLabelLang ?? (rowPlainName(currentKindEntry, locale) ? undefined : dataLang);

	interface KindExplorerPart {
		id: string;
		label: string;
		labelLang?: string;
		amount: number;
		href?: string;
		subLabel?: string;
		note?: string;
	}

	const multiUnit = extracted.sources.length > 1 || otherUnits.length > 0;
	const parts: KindExplorerPart[] = [];

	for (const acc of [...extracted.accounts, ...(extracted.rowFallbackEntries ?? [])]) {
		const isRowFallback = acc.item === "";
		const isPartialTaxOverviewRemainder = isRowFallback && Boolean(extracted.taxOverviewSource);
		const formatted = isPartialTaxOverviewRemainder
			? { label: inc.partialRemainderLabel, labelLang: undefined, isTruncatedInPlan: false }
			: isRowFallback
				? { label: acc.label, labelLang: dataLang, isTruncatedInPlan: false }
				: formatChartAccountLabel(acc.item, acc.label, locale);
		const chart = !isRowFallback && acc.item ? lookupAccountChart(acc.item, locale) : null;
		const subLabel = isPartialTaxOverviewRemainder
			? multiUnit
				? acc.unitCode
					? fill(inc.partialRemainderWithUnitSubLabel, { unitName: acc.unitName, code: acc.unitCode })
					: fill(inc.partialRemainderWithUnitNameOnlySubLabel, { unitName: acc.unitName })
				: inc.partialRemainderSubLabel
			: isRowFallback
				? multiUnit
					? acc.unitCode
						? fill(inc.rowFallbackWithUnitSubLabel, { unitName: acc.unitName, code: acc.unitCode })
						: fill(inc.rowFallbackWithUnitNameOnlySubLabel, { unitName: acc.unitName })
					: inc.rowFallbackSubLabel
				: multiUnit
					? acc.unitCode
						? fill(inc.accountWithUnitSubLabel, { item: acc.item, unitName: acc.unitName, code: acc.unitCode })
						: fill(inc.accountWithUnitNameOnlySubLabel, { item: acc.item, unitName: acc.unitName })
					: fill(inc.accountSubLabel, { item: acc.item });
		const noteParts = [
			chart?.cashEffectNote ?? null,
			formatted.isTruncatedInPlan ? t.accountsItems.truncatedInPlanRowNote : null,
		].filter((part): part is string => Boolean(part));
		parts.push({
			id: `acc-${acc.unitSlug}-${acc.item || `row-${acc.row}`}`,
			label: formatted.label,
			labelLang: formatted.labelLang,
			amount: acc.amount,
			subLabel,
			note: noteParts.length > 0 ? noteParts.join(" · ") : undefined,
		});
	}

	// Disambiguate duplicate other-unit labels so link names and ring short labels stay pairwise distinct.
	const otherUnitLabelCounts = new Map<string, number>();
	for (const u of otherUnits) {
		const norm = normalizePrintedLabel(u.unitName);
		otherUnitLabelCounts.set(norm, (otherUnitLabelCounts.get(norm) ?? 0) + 1);
	}
	for (const u of otherUnits) {
		const baseLabel = normalizePrintedLabel(u.unitName);
		const disambiguated =
			(otherUnitLabelCounts.get(baseLabel) ?? 0) > 1 ? `${baseLabel} (${u.unitCode ?? u.unitSlug})` : baseLabel;
		parts.push({
			id: `unit-${u.unitSlug}`,
			label: disambiguated,
			labelLang: dataLang,
			amount: u.amount,
			href: `${unitRoute(locale, fiscalYear, u.unitSlug, subpageView)}#${PICTURE_ANCHOR}`,
			subLabel: u.unitCode
				? fill(inc.unitContributionSubLabel, { code: u.unitCode })
				: inc.unitContributionNameOnlySubLabel,
		});
	}

	// Sort combined central-unit accounts and other contributing units largest first.
	parts.sort((a, b) => b.amount - a.amount || a.label.localeCompare(b.label, "de-DE"));

	const otherUnitsSum = otherUnits.reduce((sum, u) => sum + u.amount, 0);
	const hasExactPrintedOverviewTotal = Boolean(extracted.taxOverviewSource && extracted.printedUnitsRowSum !== null);
	const centralPrintedSum = hasExactPrintedOverviewTotal
		? (extracted.printedUnitsRowSum as number)
		: (extracted.accountsSum ?? 0);
	const expectedAllocatedSum = centralPrintedSum + otherUnitsSum;
	// When whole-budget total exceeds the central printed total plus other contributing leaf units
	// (e.g. a simplified plan tree where leaf units lack kinds), keep one residual row so the listed
	// parts visibly add up to the whole-budget total — without turning a 1,000-EUR tax-overview
	// rounding difference on the central unit into a fake "other units" row.
	if (wholeRowAmount !== null && wholeRowAmount > expectedAllocatedSum) {
		parts.push({
			id: `residual-${row}`,
			label: inc.unallocatedUnitsLabel,
			labelLang: undefined,
			amount: wholeRowAmount - expectedAllocatedSum,
		});
	}

	const combinedSum = sumAmounts(parts.map((p) => p.amount));
	const displayTotal = wholeRowAmount ?? (hasExactPrintedOverviewTotal ? extracted.printedUnitsRowSum : combinedSum);
	const hasCalculatedRemainder = Boolean(
		extracted.taxOverviewSource && (extracted.rowFallbackEntries?.length ?? 0) > 0,
	);
	const positiveParts = parts.filter((p) => p.amount > 0);
	const positiveTotal = sumAmounts(positiveParts.map((p) => p.amount));
	const headCount =
		positiveTotal !== null
			? countIndividualByAmounts(
					positiveParts.map((p) => p.amount),
					positiveTotal,
					MAX_SHADED_SEGMENTS,
				)
			: 0;
	const otherCount = positiveParts.length - headCount;
	const overflow = otherCount > 0;

	const formatAmtShort = (val: number) => formatEuroShort(val, locale).replaceAll("-", TYPO_MINUS);
	const formatAmtExact = (val: number) => formatEuroExact(val, locale).replaceAll("-", TYPO_MINUS);
	const formatPct = (fraction: number) => formatShare(fraction, locale).replaceAll("-", TYPO_MINUS);

	const shareDenom = displayTotal !== null && displayTotal > 0 ? displayTotal : positiveTotal;

	let positiveIdx = 0;
	const rows: ExplorerRow[] = parts.map((part) => {
		const isPositive = part.amount > 0;
		const share = isPositive && shareDenom !== null && shareDenom > 0 ? part.amount / shareDenom : 0;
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
		return {
			id: part.id,
			label: part.label,
			labelLang: part.labelLang,
			amountShort: formatAmtShort(part.amount),
			amountExact: formatAmtExact(part.amount),
			shareLabel: shareDenom !== null && shareDenom > 0 ? formatPct(part.amount / shareDenom) : "–",
			share,
			colorSlot,
			colorShade,
			segmentKey,
			href: part.href,
			subLabel: part.subLabel,
			note: part.note,
			ringSubLabel: segmentKey === "other" ? t.explorer.otherRowTag : undefined,
			reported: true,
		};
	});

	const maxShare = rows.reduce((max, r) => Math.max(max, r.share), 0);
	for (const r of rows) {
		r.maxShare = maxShare;
	}

	const segSources = positiveParts.slice(0, headCount).map((p) => p.label);
	const segShortLabels = assignEllipsisFreeRingLabels(segSources);

	const segments: ExplorerSegment[] = [];
	for (let i = 0; i < headCount; i++) {
		const part = positiveParts[i];
		const share = shareDenom !== null && shareDenom > 0 ? part.amount / shareDenom : 0;
		const c = incomeColour(i);
		const ringLabel = segShortLabels[i];
		segments.push({
			key: String(i),
			label: part.label,
			shortLabel: ringLabel ?? undefined,
			preferNumberKey: ringLabel === null,
			labelLang: part.labelLang,
			isOther: false,
			amountShort: formatAmtShort(part.amount),
			amountExact: formatAmtExact(part.amount),
			shareLabel: formatPct(share),
			shareDirectLabel: formatShareRounded(share, locale),
			share,
			value: part.amount,
			colorSlot: c.slot,
			colorShade: c.shade,
			href: part.href,
		});
	}

	if (overflow) {
		const tail = positiveParts.slice(headCount);
		const tailAmt = sumAmounts(tail.map((p) => p.amount));
		if (tailAmt !== null) {
			const tailShare = shareDenom !== null && shareDenom > 0 ? tailAmt / shareDenom : 0;
			segments.push({
				key: "other",
				label: fill(t.explorer.otherSegmentWithCount, { label: t.explorer.otherSegment, count: otherCount }),
				shortLabel: t.explorer.otherSegment,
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
	const parentTotal = sumAmounts(parentPositive.map((k) => k.amount));
	const incomeRootHref = `${incomeRoute(locale, fiscalYear, rootView)}#${PICTURE_ANCHOR}`;
	let outerRing: OuterRingProps | null = null;
	if (parentTotal !== null && parentTotal > 0) {
		let angleCursor = 0;
		const slices: OuterRingProps["slices"] = [];
		let highlight: OuterRingProps["highlight"] | null = null;
		let shareOfWhole = 0;
		for (const item of parentPositive) {
			const frac = item.amount / parentTotal;
			const startAngle = angleCursor;
			const endAngle = angleCursor + frac * Math.PI * 2;
			angleCursor = endAngle;
			const plainSib = rowPlainName(item, locale);
			const sibLabel = plainSib ?? item.label;
			const sibLang = plainSib ? undefined : dataLang;
			const title = `${sibLabel}: ${formatAmtExact(item.amount)} (${formatPct(frac)})`;
			const isCurrent = item.row === row;
			const sliceHref = isCurrent
				? undefined
				: drilldownRows.has(item.row)
					? `${incomeKindRoute(locale, fiscalYear, item, subpageView)}#${PICTURE_ANCHOR}`
					: `${incomeRoute(locale, fiscalYear, rootView)}#${incomeKindAnchorId(item, locale)}`;
			slices.push({ startAngle, endAngle, title, titleLang: sibLang, href: sliceHref });
			if (isCurrent) {
				highlight = { startAngle, endAngle, title, titleLang: sibLang };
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

	const hasNegative = parts.some((p) => p.amount < 0);
	const shortAmount = displayTotal !== null ? formatAmtShort(displayTotal) : t.lensView.notReported;
	const exactAmount = displayTotal !== null ? formatAmtExact(displayTotal) : t.lensView.notReported;

	const sumSummaryDetail = sumSentence(
		parts.map((p) => p.amount),
		displayTotal,
		locale,
		extracted.taxOverviewSource
			? {
					roundedParts: {
						totalIsExactPrinted: hasExactPrintedOverviewTotal || wholeRowAmount !== null,
						hasCalculatedRemainder,
					},
				}
			: undefined,
	);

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
		maxSvgWidth: 620,
		parentHref: incomeRootHref,
		parentLabel: inc.ringParentShortLabel,
		parentLabelLang: undefined,
		pictureSwitchLegend: t.explorer.pictureSwitchLegend,
		pictureRingLabel: t.explorer.pictureRing,
		pictureBarsLabel: t.explorer.pictureBars,
		sumSummaryPrefix: t.explorer.sumPrefix,
		sumSummaryAmount: shortAmount,
		sumSummaryDetail,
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
		if (block.accounts.length === 0 || block.accountsSum === null) return null;
		const displayTotal =
			block.taxOverviewSource && block.printedUnitsRowSum !== null ? block.printedUnitsRowSum : block.accountsSum;
		const totalShare = levies.yearTaxes !== null && levies.yearTaxes > 0 ? displayTotal / levies.yearTaxes : null;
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
				const formatted =
					acc.item || acc.label.trim().length > 0
						? formatChartAccountLabel(acc.item, acc.label, locale)
						: { label: normalizePrintedLabel(acc.label), labelLang: dataLang };
				return {
					id: `${block.row}-${acc.unitSlug}-${acc.item || "row"}`,
					item: acc.item,
					label: formatted.label,
					labelLang: formatted.labelLang,
					amountShort: formatAmtShort(acc.amount),
					amountExact: formatAmtExact(acc.amount),
					taxShareLabel: formatShareCell(acc.shareOfTaxes),
				};
			}),
			totalLabel,
			totalShort: formatAmtShort(displayTotal),
			totalExact: formatAmtExact(displayTotal),
			totalTaxShareLabel: formatShareCell(totalShare),
			scopeNote,
			taxOverviewNote,
			gapNote,
			unreportedNote,
		};
	};

	// Merge provenance sources across transfer expenses and interest paid, preserving unit order and deduplicating pages.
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
		levies.interest.accounts.length === 0 || levies.interest.accountsSum === null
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
	kindEntry: Pick<IncomeKindEntry, "label" | "plain_de" | "plain_en"> | undefined,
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
	const plain = rowPlainName(kindEntry, locale);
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
	kindRef?: KindRouteRef;
	kindLabel: string;
	fiscalYear: number;
	budget: Budget;
	snapshots: ReadonlyMap<number, PlanSnapshot>;
	detailsByPlanYear: ReadonlyMap<number, ReadonlyMap<string, UnitDetail>>;
	accountsByYear?: ReadonlyMap<number, AnnualAccounts>;
	locale: Locale;
	/** Suppress the course-level cut-off label note when already rendered in the breakdown above. */
	suppressTruncatedLabelNote?: boolean;
	taxOverview?: TaxOverview | null;
}): PreparedItemsCourse {
	const {
		row,
		kindRef,
		kindLabel,
		fiscalYear,
		budget,
		snapshots,
		detailsByPlanYear,
		accountsByYear,
		locale,
		suppressTruncatedLabelNote = false,
		taxOverview,
	} = params;
	const detailLineRef = (() => {
		for (const details of detailsByPlanYear.values()) {
			for (const detail of details.values()) {
				for (const tbl of detail.tables) {
					if (tbl.statement !== "result") continue;
					const match = tbl.lines.find((l) => l.row === row && l.item === null && (l.slug_de || l.slug_en));
					if (match) return match;
				}
			}
		}
		return undefined;
	})();
	const resolvedKindRef: KindRouteRef = kindRef ??
		accountsByYear?.get(fiscalYear)?.result.find((r) => r.row === row) ??
		[...snapshots.values()].flatMap((s) => s.taskIndex?.root.kinds ?? []).find((k) => k.row === row) ??
		detailLineRef ?? {
			row,
			label: kindLabel,
		};
	const t = copy[locale];
	const inc = t.income;
	const dataLang = locale === "de" ? undefined : "de";

	const navigable = getNavigableYears(budget);
	const planning = getPlanningYears(budget);
	const allFy = [...navigable, ...planning].sort((a, b) => a.fiscal_year - b.fiscal_year);

	const rawYears: RawItemCourseYear[] = [];
	const itemMeta = new Map<
		string,
		{
			itemCode: string | null;
			label: string;
			labelLang?: string;
			isTruncatedInPlan: boolean;
			hasNonEmptyLabel: boolean;
			labelYear: number;
			latestAmount: number;
			latestYear: number;
		}
	>();
	const amountsByKey = new Map<string, Map<number, number | null>>();
	const originalAmountsByKey = new Map<string, Map<number, number | null>>();
	const planYearsDesc = [...snapshots.keys()].sort((a, b) => b - a);

	type RowCourseHit =
		| { kind: "in-force"; extracted: ExtractedRowAccounts }
		| { kind: "dropped-original"; extracted: ExtractedRowAccounts };

	const tryExtractRowForPlan = (planYear: number, col: ColumnRef): RowCourseHit | null => {
		const snap = snapshots.get(planYear);
		const details = detailsByPlanYear.get(planYear);
		if (!snap?.taskIndex || !details) return null;
		const gf = findGeneralFinanceUnits(snap.taskIndex);
		if (gf.allUnits.length === 0) return null;
		const extracted = extractRowAccounts(gf.allUnits, details, row, col, taxOverview);
		if (extracted.accounts.length > 0) return { kind: "in-force", extracted };
		if (extracted.droppedOriginalAccounts.length > 0) return { kind: "dropped-original", extracted };
		return null;
	};

	interface CourseAccountEntry {
		item: string;
		label: string;
		labelLang?: string;
		isUnnamed: boolean;
		isTruncatedInPlan: boolean;
		amount: number;
	}

	const formatInForceEntries = (extracted: ExtractedRowAccounts): CourseAccountEntry[] =>
		extracted.accounts.map((a) => {
			const fmt = formatChartAccountLabel(a.item, a.label, locale);
			return {
				item: a.item,
				label: fmt.label,
				labelLang: fmt.labelLang,
				isUnnamed: fmt.isUnnamed,
				isTruncatedInPlan: fmt.isTruncatedInPlan,
				amount: a.amount,
			};
		});

	const formatDroppedEntries = (list: readonly DroppedOriginalAccountLine[]): CourseAccountEntry[] =>
		list.map((a) => {
			const fmt = formatChartAccountLabel(a.item, a.label, locale);
			return {
				item: a.item,
				label: fmt.label,
				labelLang: fmt.labelLang,
				isUnnamed: fmt.isUnnamed,
				isTruncatedInPlan: fmt.isTruncatedInPlan,
				amount: a.originalAmount,
			};
		});

	const formatDroppedOriginalEntries = (extracted: ExtractedRowAccounts): CourseAccountEntry[] =>
		formatDroppedEntries(extracted.droppedOriginalAccounts);

	const resolveDetailedForFiscalYear = (
		fy: (typeof allFy)[number],
	): {
		entries: CourseAccountEntry[];
		basis: ItemCourseBasis;
		droppedSupplementNumber?: number | null;
		taxOverviewSource?: ExtractedRowAccounts["taxOverviewSource"];
		partialOriginalEntries?: CourseAccountEntry[];
	} | null => {
		const buildInForceResult = (extracted: ExtractedRowAccounts, basis: ItemCourseBasis) => {
			const partialOrig =
				extracted.taxOverviewSource && extracted.droppedOriginalAccounts.length > 0
					? formatDroppedEntries(extracted.allDroppedOriginalAccounts ?? extracted.droppedOriginalAccounts)
					: undefined;
			return {
				entries: formatInForceEntries(extracted),
				basis,
				droppedSupplementNumber: extracted.droppedSupplementNumber,
				taxOverviewSource: extracted.taxOverviewSource,
				partialOriginalEntries: partialOrig,
			};
		};

		if (fy.status === "planning") {
			const direct = tryExtractRowForPlan(fy.best.plan_year, { fiscalYear: fy.fiscal_year, role: fy.best.role });
			if (direct?.kind === "in-force") {
				return buildInForceResult(direct.extracted, "planning");
			}
			if (direct?.kind === "dropped-original") {
				return {
					entries: formatDroppedOriginalEntries(direct.extracted),
					basis: "original",
					droppedSupplementNumber: direct.extracted.droppedSupplementNumber,
				};
			}
			for (const py of planYearsDesc) {
				if (py === fy.best.plan_year) continue;
				const alt = tryExtractRowForPlan(py, { fiscalYear: fy.fiscal_year, role: "planning" });
				if (alt?.kind === "in-force") {
					return buildInForceResult(alt.extracted, "planning");
				}
			}
			return null;
		}

		// Priority 0: released annual accounts with single-account items for this fiscal year.
		const acc = accountsByYear?.get(fy.fiscal_year);
		if (acc) {
			const bd = extractAccountsKindBreakdown(acc, row, "income", locale);
			if (bd?.items.some((it) => it.actual !== null)) {
				return {
					entries: bd.items
						.filter((it) => it.actual !== null)
						.map((it) => ({
							item: it.item,
							label: it.label,
							labelLang: it.labelLang,
							isUnnamed: it.isUnnamed,
							isTruncatedInPlan: it.isTruncatedInPlan,
							amount: it.actual as number,
						})),
					basis: "actual",
				};
			}
		}

		// Priority 1: actual column from primary plan or any other detailed plan carrying an actual column for this year.
		if (hasPlanActualColumn(fy)) {
			const directActual = tryExtractRowForPlan(fy.best.plan_year, { fiscalYear: fy.fiscal_year, role: "actual" });
			if (directActual?.kind === "in-force") {
				return buildInForceResult(directActual.extracted, "actual");
			}
		}
		for (const py of planYearsDesc) {
			if (hasPlanActualColumn(fy) && py === fy.best.plan_year) continue;
			const altActual = tryExtractRowForPlan(py, { fiscalYear: fy.fiscal_year, role: "actual" });
			if (altActual?.kind === "in-force") {
				return buildInForceResult(altActual.extracted, "actual");
			}
		}

		// Priority 2: planned column from fy.planned (including supplement-dropped years marked as original)
		// or any detailed plan carrying plan / previous_plan for this year.
		if (fy.planned) {
			const directPlan = tryExtractRowForPlan(fy.planned.plan_year, {
				fiscalYear: fy.fiscal_year,
				role: fy.planned.role,
			});
			if (directPlan?.kind === "in-force") {
				return buildInForceResult(directPlan.extracted, "plan");
			}
			if (directPlan?.kind === "dropped-original") {
				return {
					entries: formatDroppedOriginalEntries(directPlan.extracted),
					basis: "original",
					droppedSupplementNumber: directPlan.extracted.droppedSupplementNumber,
				};
			}
		}
		for (const role of ["plan", "previous_plan"] as const) {
			for (const py of planYearsDesc) {
				const altPlan = tryExtractRowForPlan(py, { fiscalYear: fy.fiscal_year, role });
				if (altPlan?.kind === "in-force") {
					return buildInForceResult(altPlan.extracted, "plan");
				}
			}
		}
		return null;
	};

	const recordAccountAmount = (
		item: string,
		label: string,
		labelLang: string | undefined,
		isUnnamed: boolean,
		isTruncatedInPlan: boolean,
		year: number,
		amount: number,
		target: Map<string, Map<number, number | null>> = amountsByKey,
	) => {
		const cleanLabel =
			!isUnnamed && label.trim().length > 0
				? formatChartAccountLabel(item, label, locale).label
				: normalizePrintedLabel(label);
		const key = item ? `item:${item}` : `lbl:${normalizeSearchText(cleanLabel)}`;
		let yearMap = target.get(key);
		if (!yearMap) {
			yearMap = new Map();
			target.set(key, yearMap);
		}
		const prev = yearMap.get(year);
		yearMap.set(year, prev === undefined || prev === null ? amount : prev + amount);

		const existing = itemMeta.get(key);
		const incomingHasLabel = !isUnnamed && cleanLabel.length > 0;
		if (!existing) {
			itemMeta.set(key, {
				itemCode: item || null,
				label: cleanLabel,
				labelLang: labelLang ?? dataLang,
				isTruncatedInPlan,
				hasNonEmptyLabel: incomingHasLabel,
				labelYear: year,
				latestAmount: yearMap.get(year) ?? amount,
				latestYear: year,
			});
			return;
		}
		const useIncomingLabel =
			(incomingHasLabel && (!existing.hasNonEmptyLabel || year >= existing.labelYear)) ||
			(!existing.hasNonEmptyLabel && year >= existing.labelYear);
		itemMeta.set(key, {
			itemCode: item || existing.itemCode || null,
			label: useIncomingLabel ? cleanLabel : existing.label,
			labelLang: useIncomingLabel ? (labelLang ?? dataLang) : existing.labelLang,
			isTruncatedInPlan: useIncomingLabel ? isTruncatedInPlan : existing.isTruncatedInPlan,
			hasNonEmptyLabel: existing.hasNonEmptyLabel || incomingHasLabel,
			labelYear: useIncomingLabel ? year : existing.labelYear,
			latestAmount: year >= existing.latestYear ? (yearMap.get(year) ?? amount) : existing.latestAmount,
			latestYear: Math.max(year, existing.latestYear),
		});
	};

	for (const fy of allFy) {
		const hit = resolveDetailedForFiscalYear(fy);
		if (!hit) continue;
		const { entries, basis, droppedSupplementNumber, taxOverviewSource, partialOriginalEntries } = hit;

		if (basis === "original") {
			rawYears.push({
				year: fy.fiscal_year,
				basis,
				isCurrentYear: fy.fiscal_year === fiscalYear,
				droppedSupplementNumber,
			});
			for (const acc of entries) {
				recordAccountAmount(
					acc.item,
					acc.label,
					acc.labelLang,
					acc.isUnnamed,
					acc.isTruncatedInPlan,
					fy.fiscal_year,
					acc.amount,
					originalAmountsByKey,
				);
			}
			continue;
		}

		// When a partial preliminary-report overview covers some items of this row while
		// other items remain dropped (R1 F3), keep an explicit `original` column alongside
		// the rounded `plan` column so no non-overview grant loses its original-plan figure.
		if (partialOriginalEntries && partialOriginalEntries.length > 0) {
			rawYears.push({
				year: fy.fiscal_year,
				basis: "original",
				isCurrentYear: false,
				droppedSupplementNumber,
			});
			for (const acc of partialOriginalEntries) {
				recordAccountAmount(
					acc.item,
					acc.label,
					acc.labelLang,
					acc.isUnnamed,
					acc.isTruncatedInPlan,
					fy.fiscal_year,
					acc.amount,
					originalAmountsByKey,
				);
			}
		}

		rawYears.push({
			year: fy.fiscal_year,
			basis,
			isCurrentYear: fy.fiscal_year === fiscalYear,
			...(taxOverviewSource ? { precisionEur: taxOverviewSource.precisionEur } : {}),
		});

		for (const acc of entries) {
			recordAccountAmount(
				acc.item,
				acc.label,
				acc.labelLang,
				acc.isUnnamed,
				acc.isTruncatedInPlan,
				fy.fiscal_year,
				acc.amount,
				amountsByKey,
			);
		}
	}

	// Sort items by active-year amount (fallback: latest-year amount) descending.
	const sortedKeys = [...itemMeta.keys()].sort((a, b) => {
		const aCur =
			amountsByKey.get(a)?.get(fiscalYear) ??
			originalAmountsByKey.get(a)?.get(fiscalYear) ??
			itemMeta.get(a)?.latestAmount ??
			0;
		const bCur =
			amountsByKey.get(b)?.get(fiscalYear) ??
			originalAmountsByKey.get(b)?.get(fiscalYear) ??
			itemMeta.get(b)?.latestAmount ??
			0;
		if (bCur !== aCur) return bCur - aCur;
		return (itemMeta.get(a)?.label ?? "").localeCompare(itemMeta.get(b)?.label ?? "", "de-DE");
	});

	const series: RawItemCourseSeries[] = [];
	for (const [idx, key] of sortedKeys.entries()) {
		const meta = itemMeta.get(key);
		if (!meta) continue;
		const ym = amountsByKey.get(key) ?? new Map();
		const origMap = originalAmountsByKey.get(key);
		const hasInForce = [...ym.values()].some((v) => v !== null && v !== 0);
		const hasOrig = origMap ? [...origMap.values()].some((v) => v !== null && v !== 0) : false;
		if (!hasInForce && !hasOrig) continue;
		const c = incomeColour(idx);
		series.push({
			id: key.replace(/[^a-z0-9_-]+/gi, "-"),
			itemCode: meta.itemCode,
			label: meta.label,
			labelLang: meta.labelLang,
			isTruncatedInPlan: meta.isTruncatedInPlan,
			colorSlot: c.slot,
			colorShade: c.shade,
			amountsByYear: ym,
			...(origMap ? { originalAmountsByYear: origMap } : {}),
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
		csvFileName: incomeKindYearsCsvFileName(locale, resolvedKindRef),
		years: rawYears,
		series,
		includeTruncatedLabelNote: !suppressTruncatedLabelNote,
	});
}

/** Build the original single accounts table model for an income-kind page whose items were dropped by a supplement. */
export function prepareIncomeDroppedOriginalTable(params: {
	row: number;
	kindRef?: KindRouteRef;
	kindLabel: string;
	extracted: ExtractedRowAccounts;
	fiscalYear: number;
	locale: Locale;
}): DroppedOriginalItemsTableModel | null {
	const { row, kindRef, kindLabel, extracted, fiscalYear, locale } = params;
	if (extracted.droppedOriginalAccounts.length === 0) return null;
	const t = copy[locale];
	const tp = t.topics;
	const inc = t.income;
	const dataLang = locale === "de" ? undefined : "de";
	const showNumberCol = extracted.droppedOriginalAccounts.some((a) => a.item.length > 0);

	const rows: DroppedOriginalItemRowView[] = extracted.droppedOriginalAccounts.map((acc) => {
		const formatted =
			acc.item || acc.label.trim().length > 0
				? formatChartAccountLabel(acc.item, acc.label, locale)
				: { label: normalizePrintedLabel(acc.label), labelLang: dataLang };
		return {
			id: `orig-${acc.unitSlug}-${acc.item || acc.row}`,
			itemCode: acc.item,
			label: formatted.label,
			labelLang: formatted.labelLang,
			amountExact: formatEuroExact(acc.originalAmount, locale),
		};
	});

	const isPartialTaxOverview = Boolean(extracted.taxOverviewSource && extracted.accounts.length > 0);
	const origSum = isPartialTaxOverview
		? null
		: sumAmounts(extracted.droppedOriginalAccounts.map((a) => a.originalAmount));
	const csvHeader = [
		tp.droppedOriginalColItem,
		...(showNumberCol ? [tp.droppedOriginalColNumber] : []),
		fill(tp.droppedOriginalCsvColAmount, { year: fiscalYear }),
	];
	const csvLines = [
		csvHeader.map(escapeCsvCell).join(","),
		...extracted.droppedOriginalAccounts.map((acc) => {
			const formattedLabel =
				acc.item || acc.label.trim().length > 0
					? formatChartAccountLabel(acc.item, acc.label, locale).label
					: normalizePrintedLabel(acc.label);
			return [formattedLabel, ...(showNumberCol ? [acc.item] : []), String(acc.originalAmount)]
				.map(escapeCsvCell)
				.join(",");
		}),
	];
	const csvText = `\uFEFF${csvLines.join("\r\n")}\r\n`;

	return {
		heading: isPartialTaxOverview ? tp.droppedOriginalPartialHeading : tp.droppedOriginalHeading,
		regionLabel: fill(inc.droppedOriginalRegionLabel, { kindName: kindLabel, year: fiscalYear }),
		colItem: tp.droppedOriginalColItem,
		colNumber: tp.droppedOriginalColNumber,
		colAmount: fill(tp.droppedOriginalColAmount, { year: fiscalYear }),
		showNumberCol,
		rows,
		totalLabel: tp.droppedOriginalTotalLabel,
		totalExact: origSum !== null ? formatEuroExact(origSum, locale) : null,
		csvHref: tableCsvDataHref(csvText),
		csvFileName: incomeKindOriginalItemsCsvFileName(locale, fiscalYear, kindRef ?? { row, label: kindLabel }),
		csvLabel: inc.droppedOriginalCsvLabel,
		csvMeta: t.compare.csvMeta,
	};
}
