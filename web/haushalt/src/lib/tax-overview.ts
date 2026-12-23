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
	lines: { line: TaxOverviewLine; obs: SupplementTaxOverviewObservation }[];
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

export interface AcceptedTaxOverviewPartialRow {
	row: number;
	rowLabel: string | null;
	/** Account-mapped overview lines (`line.account !== null`) whose accounts appear in `details`. */
	lines: { line: TaxOverviewLine; obs: SupplementTaxOverviewObservation }[];
	accountsByCode: Map<string, AcceptedTaxOverviewAccountMatch>;
	matchedSum: number;
	printedUnitsRowSum: number;
	/** Remaining amount of the unit row not printed singly in the overview (0 if within rounding). */
	remainderAmount: number;
	unitRowPages: number[];
	meta: AcceptedTaxOverviewRow["meta"];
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

export type SupplementTaxOverviewObservation = TaxOverviewObservation & {
	source_kind: "supplementary_budget";
	supplement: number;
	document_sha256: string;
	page: number;
};

/**
 * Find the newest `supplementary_budget` plan observation for `targetPlanYear`
 * in a `TaxOverviewYearValue`, checking the selected top-level observation and
 * `val.others`. Requires `kind === "plan"` and `source_plan_year === targetPlanYear`
 * so a later supplement printing a result for the same fiscal year never hides
 * or replaces this plan's in-force figure (M4).
 */
export function findSupplementTaxOverviewObservation(
	val: TaxOverviewYearValue | undefined,
	targetPlanYear?: number,
): SupplementTaxOverviewObservation | null {
	if (!val) return null;
	const expectedPlanYear = targetPlanYear ?? val.fiscal_year;
	let best: SupplementTaxOverviewObservation | null = null;
	const consider = (obs: TaxOverviewObservation) => {
		if (
			obs.source_kind !== "supplementary_budget" ||
			obs.supplement === null ||
			obs.kind !== "plan" ||
			obs.source_plan_year !== expectedPlanYear ||
			obs.document_sha256 === null ||
			obs.page === null
		) {
			return;
		}
		const narrowed: SupplementTaxOverviewObservation = {
			...obs,
			source_kind: "supplementary_budget",
			supplement: obs.supplement,
			document_sha256: obs.document_sha256,
			page: obs.page,
		};
		if (!best || narrowed.supplement > best.supplement) {
			best = narrowed;
		}
	};
	consider(val);
	for (const other of val.others ?? []) {
		consider(other);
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
 * Return the highest supplement number that modified `(row, col)` across all
 * result-table lines (row header and item lines) of `details`, or `null` when
 * no `replaced` metadata is present on that row.
 */
function maxRowReplacedSupplement(details: readonly UnitDetail[], row: number, col: ColumnRef): number | null {
	let maxSupp: number | null = null;
	for (const detail of details) {
		for (const table of detail.tables) {
			if (table.statement !== "result") continue;
			const colIdx = findTableColumnIndex(table, col);
			if (colIdx === -1) continue;
			for (const line of table.lines) {
				if (line.row !== row) continue;
				const rep = line.replaced && colIdx < line.replaced.length ? (line.replaced[colIdx] ?? null) : null;
				if (rep && rep.supplement !== null && (maxSupp === null || rep.supplement > maxSupp)) {
					maxSupp = rep.supplement;
				}
			}
		}
	}
	return maxSupp;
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
	options?: { section?: "revenue" | "levy"; planYear?: number },
): AcceptedTaxOverviewRow | null {
	if (!taxOverview || col.role !== "plan") return null;

	const targetPlanYear = options?.planYear ?? col.fiscalYear;
	const matching: { line: TaxOverviewLine; obs: SupplementTaxOverviewObservation }[] = [];
	for (const line of taxOverview.lines) {
		if (line.total || line.budget_row !== row) continue;
		if (options?.section && line.section !== options.section) continue;
		const val = line.values.find((v) => v.fiscal_year === col.fiscalYear);
		const obs = findSupplementTaxOverviewObservation(val, targetPlanYear);
		if (!obs || obs.supplement === null) continue;
		matching.push({ line, obs });
	}
	if (matching.length === 0) return null;

	// Never use an overview from an earlier supplement once a newer supplement changed this row (R1 F1).
	const maxSupp = maxRowReplacedSupplement(details, row, col);
	if (maxSupp !== null && matching.some((m) => m.obs.supplement !== null && m.obs.supplement < maxSupp)) {
		return null;
	}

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

	const nonZeroLines = matching.filter((m) => m.obs.amount_eur !== 0);

	return {
		row,
		rowLabel,
		lines: nonZeroLines,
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
 * Partial-row fallback for kinds (such as grants and general allocations) where the overview's
 * whole-row sum exceeds the unit's printed row total because an unmapped catch-all
 * line (`account === null`) covers more than one unit, while specific account-mapped
 * lines (`line.account !== null`, e.g. 4111000 / 4112000) match dropped item lines
 * of `details` and stay within the unit's printed row total (M3).
 */
export function resolveTaxOverviewPartialRow(
	taxOverview: TaxOverview | null | undefined,
	row: number,
	col: ColumnRef,
	details: readonly UnitDetail[],
	options?: { section?: "revenue" | "levy"; planYear?: number },
): AcceptedTaxOverviewPartialRow | null {
	if (!taxOverview || col.role !== "plan") return null;

	// Collect account numbers that actually appear as item lines of `row` in `details`.
	const unitItemCodes = new Set<string>();
	for (const detail of details) {
		for (const table of detail.tables) {
			if (table.statement !== "result") continue;
			const colIdx = findTableColumnIndex(table, col);
			if (colIdx === -1) continue;
			for (const line of table.lines) {
				if (line.row === row && line.item !== null && line.breakdown !== false) {
					const code = line.item.trim();
					if (code) unitItemCodes.add(code);
				}
			}
		}
	}
	if (unitItemCodes.size === 0) return null;

	const targetPlanYear = options?.planYear ?? col.fiscalYear;
	const maxSupp = maxRowReplacedSupplement(details, row, col);

	// R1 F1: accept a partial row ONLY when the overview itself carries an unmapped
	// catch-all line (account === null, e.g. sonstige_finanzzuweisungen in grants) for
	// this row and supplement, AND the overview comes from the newest supplement that
	// changed the row — never turning a stale or misread tax/levy row into a remainder.
	let hasUnmappedOverviewLine = false;
	const matching: { line: TaxOverviewLine; obs: SupplementTaxOverviewObservation }[] = [];
	for (const line of taxOverview.lines) {
		if (line.total || line.budget_row !== row) continue;
		if (options?.section && line.section !== options.section) continue;
		const val = line.values.find((v) => v.fiscal_year === col.fiscalYear);
		const obs = findSupplementTaxOverviewObservation(val, targetPlanYear);
		if (!obs || obs.supplement === null) continue;
		if (maxSupp !== null && obs.supplement < maxSupp) continue;
		if (!line.account) {
			if (obs.amount_eur !== 0) hasUnmappedOverviewLine = true;
			continue;
		}
		if (!unitItemCodes.has(line.account.trim())) continue;
		matching.push({ line, obs });
	}
	if (!hasUnmappedOverviewLine || matching.length === 0) return null;

	const { sum: printedUnitsRowSum, rowLabel, pages: unitRowPages } = sumPrintedUnitRowTotal(details, row, col);
	if (printedUnitsRowSum === null) return null;

	const matchedSum = matching.reduce((sum, m) => sum + m.obs.amount_eur, 0);
	const firstObs = matching[0].obs;
	const precisionEur = firstObs.precision_eur;
	// Never accept if the matched single accounts themselves exceed the unit's printed row total beyond rounding.
	if (matchedSum > printedUnitsRowSum + matching.length * precisionEur) {
		return null;
	}

	const rawRemainder = printedUnitsRowSum - matchedSum;
	const remainderAmount = rawRemainder > matching.length * precisionEur ? rawRemainder : 0;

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

	const nonZeroLines = matching.filter((m) => m.obs.amount_eur !== 0);

	return {
		row,
		rowLabel,
		lines: nonZeroLines,
		accountsByCode,
		matchedSum,
		printedUnitsRowSum,
		remainderAmount,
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
	options?: { planYear?: number },
): Map<string, AcceptedTaxOverviewAccountMatch> {
	return resolveAcceptedTaxOverviewRow(taxOverview, row, col, details, options)?.accountsByCode ?? new Map();
}

/**
 * Return every account-mapped preliminary-report figure known for `(row, col)`:
 * uses the full accepted row when available (e.g. taxes, levies), else the
 * verified partial-row accounts present in `details` (e.g. key grants
 * 4111000 / 4112000) so no notice falsely claims those accounts were omitted (M3).
 */
export function resolveTaxOverviewKnownAccountsForRow(
	taxOverview: TaxOverview | null | undefined,
	row: number,
	col: ColumnRef,
	details: readonly UnitDetail[],
	options?: { section?: "revenue" | "levy"; planYear?: number },
): Map<string, AcceptedTaxOverviewAccountMatch> {
	const full = resolveAcceptedTaxOverviewRow(taxOverview, row, col, details, options);
	if (full) return full.accountsByCode;
	const partial = resolveTaxOverviewPartialRow(taxOverview, row, col, details, options);
	return partial?.accountsByCode ?? new Map();
}

/**
 * Return true when the difference between a rounded preliminary-report figure
 * (`inForceEur`, precision `precisionEur`) and the exact original-plan figure
 * (`originalEur`) lies within the overview's rounding precision (R2 M2): a
 * rounding difference of up to `precisionEur` (e.g. 623,000 vs 623,100 EUR)
 * is not a budget change.
 */
export function isWithinTaxOverviewPrecision(inForceEur: number, originalEur: number, precisionEur: number): boolean {
	return Math.abs(inForceEur - originalEur) <= precisionEur;
}

/**
 * Look up the unit's own non-empty printed account label for `(row, accountCode)`
 * so preliminary-report figures use the exact same account name in the ring,
 * ranked list, supplement notice, and multi-year course (and match prior years),
 * falling back to `fallbackLabel` only when the unit table has no label.
 */
export function resolveUnitAccountLabel(
	unitDetails: readonly UnitDetail[],
	row: number,
	accountCode: string | null | undefined,
	fallbackLabel: string,
): string {
	const code = accountCode?.trim() ?? "";
	if (!code) return fallbackLabel;
	for (const detail of unitDetails) {
		for (const table of detail.tables) {
			if (table.statement !== "result") continue;
			for (const line of table.lines) {
				if (line.row !== row || line.item?.trim() !== code) continue;
				const trimmed = line.label.trim();
				if (trimmed.length > 0) return trimmed;
			}
		}
	}
	return fallbackLabel;
}
