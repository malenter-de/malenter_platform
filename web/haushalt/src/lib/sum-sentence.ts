import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { formatEuroExact } from "./format.ts";
import { fill } from "./text.ts";

/**
 * The words after "Zusammen" under a picture: whether the listed rows add up
 * to the total the document prints. Accounts are rounded line by line to whole
 * euros, so the rows may miss the printed total by up to one euro each; more
 * than that is no rounding, and both sums are named.
 */
export function sumSentence(rowAmounts: readonly number[], total: number, locale: Locale): string {
	const t = copy[locale].explorer;
	const rowsTotal = rowAmounts.reduce((sum, amount) => sum + amount, 0);
	const exactAmount = formatEuroExact(total, locale);
	const diff = Math.abs(total - rowsTotal);
	if (diff === 0) return fill(t.sumDetail, { exactAmount });
	if (diff <= rowAmounts.length) {
		return fill(t.sumDetailRounding, { exactAmount, diff: formatEuroExact(diff, locale) });
	}
	return fill(t.sumDetailRowsDiffer, { exactAmount, rowsExact: formatEuroExact(rowsTotal, locale) });
}
