// Pure helpers for preliminary-report tax overview fallback (§ 6 Abs. 1 Nr. 1 GemHVO).
// Leaf module with no imports from income.ts, topics.ts, or supplements.ts so all callers
// share the exact same supplement-lookup and printed-row rounding guard cleanly.

import type {
	Table,
	TaxOverview,
	TaxOverviewLine,
	TaxOverviewObservation,
	TaxOverviewYearValue,
	UnitDetail,
} from "./api/index.ts";
import type { ColumnRef } from "./budget.ts";

export interface AcceptedTaxOverviewAccountMatch {
	amountEur: number;
	precisionEur: number;
	supplement: number;
	sourcePlanYear: number;
	page: number;
	documentSha256: string;
}

export interface AcceptedTaxOverviewRow {
	row: number;
	rowLabel: string | null;
	lines: { line: TaxOverviewLine; obs: TaxOverviewObservation }[];
	accountsByCode: Map<string, AcceptedTaxOverviewAccountMatch>;
	accountsSum: number;
	printedUnitsRowSum: number;
	unitRowPages: number[];
	meta: {
		supplement: number;
		sourcePlanYear: number;
		page: number;
		precisionEur: number;
		documentSha256: string;
	};
}

function findTableColumnIndex(table: Table, col: ColumnRef): number {
	return table.columns.findIndex((c) => c.fiscal_year === col.fiscalYear && c.role === col.role);
}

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
 * Find the newest `supplementary_budget` observation for a fiscal year in a
 * `TaxOverviewYearValue`, checking the selected top-level observation first and
 * falling back to `val.others` so later budget plans selecting the same fiscal
 * year never hide an applied supplement's preliminary-report breakdown.
 */
export function findSupplementTaxOverviewObservation(
	val: TaxOverviewYearValue | undefined,
): TaxOverviewObservation | null {
	if (!val) return null;
	if (val.source_kind === "supplementary_budget" && val.supplement !== null) {
		return val;
	}
	let best: TaxOverviewObservation | null = null;
	for (const other of val.others ?? []) {
		if (other.source_kind !== "supplementary_budget" || other.supplement === null) continue;
		if (
			!best ||
			other.source_plan_year > best.source_plan_year ||
			(other.source_plan_year === best.source_plan_year && (other.supplement ?? 0) > (best.supplement ?? 0))
		) {
			best = other;
		}
	}
	return best;
}

/**
 * Sum the unit(s)' printed row header total (`line.row === row && line.item === null`)
 * for `(row, col)` and collect the unit partial-plan PDF page(s) where that row appears.
 * Returns `sum: null` when no unit prints a non-null row header amount.
 */
export function sumPrintedUnitRowTotal(
	details: readonly UnitDetail[],
	row: number,
	col: ColumnRef,
): { sum: number | null; rowLabel: string | null; pages: number[] } {
	let rowLabel: string | null = null;
	let printedRowSum = 0;
	let hasPrintedRow = false;
	const pageSet = new Set<number>();
	for (const detail of details) {
		const table = pickRowResultTable(detail, row);
		if (!table) continue;
		const rowHeaderLine =
			table.lines.find((l) => l.row === row && l.item === null) ??
			detail.tables
				.filter((t) => t.statement === "result")
				.flatMap((t) => t.lines)
				.find((l) => l.row === row && l.item === null);
		if (!rowHeaderLine) continue;
		if (!rowLabel) rowLabel = rowHeaderLine.label;
		const hdrTable = detail.tables.find((t) => t.lines.includes(rowHeaderLine)) ?? table;
		const hdrColIdx = findTableColumnIndex(hdrTable, col);
		if (hdrColIdx !== -1 && hdrColIdx < rowHeaderLine.amounts.length) {
			const unitRowAmt = rowHeaderLine.amounts[hdrColIdx] ?? null;
			if (unitRowAmt !== null) {
				hasPrintedRow = true;
				printedRowSum += unitRowAmt;
				if (rowHeaderLine.page !== null && rowHeaderLine.page > 0) {
					pageSet.add(rowHeaderLine.page);
				}
			}
		}
	}
	return {
		sum: hasPrintedRow ? printedRowSum : null,
		rowLabel,
		pages: [...pageSet].sort((a, b) => a - b),
	};
}

/**
 * Single canonical acceptance check for preliminary-report tax overview fallback
 * on one form row `(row, col)`:
 * 1. Requires `col.role === "plan"` and at least one non-total `supplementary_budget`
 *    line (in `val` or `val.others`) matching `row` (and optional `section`).
 * 2. Requires a non-null printed row header total across `details` whose difference
 *    from the overview row sum lies within rounding (`lineCount * precisionEur`).
 * Returns `null` when the row is absent or fails the rounding guard.
 */
export function resolveAcceptedTaxOverviewRow(
	taxOverview: TaxOverview | null | undefined,
	row: number,
	col: ColumnRef,
	details: readonly UnitDetail[],
	options?: { section?: "revenue" | "levy" },
): AcceptedTaxOverviewRow | null {
	if (!taxOverview || col.role !== "plan") return null;

	const matching: { line: TaxOverviewLine; obs: TaxOverviewObservation }[] = [];
	for (const line of taxOverview.lines) {
		if (line.total || line.budget_row !== row) continue;
		if (options?.section && line.section !== options.section) continue;
		const val = line.values.find((v) => v.fiscal_year === col.fiscalYear);
		const obs = findSupplementTaxOverviewObservation(val);
		if (!obs || obs.supplement === null || obs.amount_eur === 0) continue;
		matching.push({ line, obs });
	}
	if (matching.length === 0) return null;

	const { sum: printedUnitsRowSum, rowLabel, pages: unitRowPages } = sumPrintedUnitRowTotal(details, row, col);
	const accountsSum = matching.reduce((sum, m) => sum + m.obs.amount_eur, 0);
	const firstObs = matching[0].obs;
	const precisionEur = firstObs.precision_eur;
	if (printedUnitsRowSum === null || Math.abs(printedUnitsRowSum - accountsSum) > matching.length * precisionEur) {
		return null;
	}

	const accountsByCode = new Map<string, AcceptedTaxOverviewAccountMatch>();
	for (const { line, obs } of matching) {
		if (!line.account) continue;
		accountsByCode.set(line.account.trim(), {
			amountEur: obs.amount_eur,
			precisionEur: obs.precision_eur,
			supplement: obs.supplement ?? 1,
			sourcePlanYear: obs.source_plan_year,
			page: obs.page,
			documentSha256: obs.document_sha256,
		});
	}

	return {
		row,
		rowLabel,
		lines: matching,
		accountsByCode,
		accountsSum,
		printedUnitsRowSum,
		unitRowPages,
		meta: {
			supplement: firstObs.supplement ?? 1,
			sourcePlanYear: firstObs.source_plan_year,
			page: firstObs.page,
			precisionEur: firstObs.precision_eur,
			documentSha256: firstObs.document_sha256,
		},
	};
}

/**
 * Convenience wrapper returning only the account-keyed map for an accepted row
 * (empty map when the row is absent or declined by the rounding guard).
 */
export function resolveAcceptedTaxOverviewRowAccounts(
	taxOverview: TaxOverview | null | undefined,
	row: number,
	col: ColumnRef,
	details: readonly UnitDetail[],
): Map<string, AcceptedTaxOverviewAccountMatch> {
	return resolveAcceptedTaxOverviewRow(taxOverview, row, col, details)?.accountsByCode ?? new Map();
}
