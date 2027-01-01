import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import { formatEuroExact } from "./format.ts";

export interface SumSentenceOptions {
	/**
	 * Set when individual rows come from a rounded preliminary-report overview
	 * (e.g. rounded to 1,000 €) rather than exact euro account lines.
	 */
	roundedParts?: {
		/** True when `total` itself is an exact printed partial-plan total rather than a rounded sum. */
		totalIsExactPrinted: boolean;
		/** True when a calculated remainder row fills the gap between rounded rows and the printed total. */
		hasCalculatedRemainder?: boolean;
	};
	/**
	 * Set on hierarchy/lens node explorers where the listed child rows (`rowsTotal`)
	 * are compared against the parent node's own printed total (`parentNodeTotal`),
	 * e.g. when part of a group's budget stays undistributed at the parent level.
	 */
	parentNodeTotal?: number;
	/**
	 * Set on annual-accounts kind explorers that render a detailed accounts table
	 * below the picture explaining any 1 € rounding gap once.
	 */
	accountsTable?: {
		roundingDiffActual: number;
		hasAnyTableRoundingDiff: boolean;
	};
}

/**
 * The single place formatting the words after "Zusammen" under a picture:
 * whether the listed rows add up to the total the document prints.
 * - Unreported totals (`total === null`) produce no sum claim (`""`).
 * - Preliminary-report rows rounded to 1,000 € never claim "exact" on a rounded
 *   sum and name the listed sum whenever it differs from the exact partial-plan total.
 * - Parent-node explorers compare the child rows' sum against `parentNodeTotal`.
 * - Annual-accounts kind explorers defer rounding-gap wording to the table below.
 * - Otherwise accounts are rounded line by line to whole euros, so exact-plan
 *   rows may miss the printed total by up to one euro each; more than that is
 *   no rounding, and both sums are named.
 */
export function sumSentence(
	rowAmounts: readonly number[],
	total: number | null,
	locale: Locale,
	options?: SumSentenceOptions,
): string {
	if (total === null) return "";
	const t = copy[locale].explorer;
	const rowsTotal = rowAmounts.reduce((sum, amount) => sum + amount, 0);
	const exactAmount = formatEuroExact(total, locale);

	if (options?.roundedParts) {
		const { totalIsExactPrinted, hasCalculatedRemainder = false } = options.roundedParts;
		if (!totalIsExactPrinted) {
			return fill(t.sumDetailRounded, { exactAmount });
		}
		if (rowsTotal !== total) {
			return fill(t.sumDetailPrintedWithRoundedParts, {
				exactAmount,
				partsExact: formatEuroExact(rowsTotal, locale),
			});
		}
		if (hasCalculatedRemainder) {
			return fill(t.sumDetailPrintedWithRoundedPartsAndRemainder, { exactAmount });
		}
		return fill(t.sumDetailPrintedWithRoundedPartsEqual, { exactAmount });
	}

	if (options?.parentNodeTotal !== undefined) {
		const nodeTotal = options.parentNodeTotal;
		const diff = nodeTotal - rowsTotal;
		if (nodeTotal > 0 && diff !== 0) {
			return fill(diff > 0 ? t.sumDetailUndistributed : t.sumDetailMismatch, {
				rowsExact: exactAmount,
				nodeExact: formatEuroExact(nodeTotal, locale),
				diffExact: formatEuroExact(Math.abs(diff), locale),
			});
		}
		return fill(t.sumDetail, { exactAmount });
	}

	if (options?.accountsTable) {
		const { roundingDiffActual, hasAnyTableRoundingDiff } = options.accountsTable;
		if (roundingDiffActual !== 0) {
			return fill(copy[locale].accountsItems.explorerSumExactOnly, { exactAmount });
		}
		if (hasAnyTableRoundingDiff) {
			return fill(copy[locale].accountsItems.explorerSumExactNoRounding, { exactAmount });
		}
		return fill(t.sumDetail, { exactAmount });
	}

	const diff = Math.abs(total - rowsTotal);
	if (diff === 0) return fill(t.sumDetail, { exactAmount });
	if (diff <= rowAmounts.length) {
		return fill(t.sumDetailRounding, { exactAmount, diff: formatEuroExact(diff, locale) });
	}
	return fill(t.sumDetailRowsDiffer, { exactAmount, rowsExact: formatEuroExact(rowsTotal, locale) });
}

export interface UnitGapCheck {
	status: string;
	accounts_sum_eur: number | null;
	printed_row_eur: number | null;
	gap_eur: number | null;
}

/**
 * Format the accuracy note when individual account items do not add up to the
 * printed row total in their source units (hh-tax-home L-1: single owner beside `sumSentence`).
 * Suppresses 1,000 € rounding gaps on preliminary-report tax-overview rows.
 */
export function unitGapSentence(
	check: UnitGapCheck,
	{
		row,
		hasTaxOverviewSource,
		locale,
	}: {
		row: number | null;
		hasTaxOverviewSource: boolean;
		locale: Locale;
	},
): string | null {
	if (
		row === null ||
		(hasTaxOverviewSource && check.status === "rounding") ||
		check.accounts_sum_eur === null ||
		check.printed_row_eur === null ||
		check.gap_eur === null ||
		check.gap_eur === 0
	) {
		return null;
	}
	return fill(copy[locale].income.unitGapNote, {
		row,
		accountsExact: formatEuroExact(check.accounts_sum_eur, locale),
		unitRowExact: formatEuroExact(check.printed_row_eur, locale),
		gapExact: formatEuroExact(Math.abs(check.gap_eur), locale),
	});
}
