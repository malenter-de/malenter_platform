// Pure presentation helpers for chart-of-accounts annotations delivered by the
// read API (`display_label`, `label_truncated`, `cash_effect`,
// `cash_effect_code`, `chart_source`).
//
// The Schleswig-Holstein chart-of-accounts table itself lives in the backend
// (`packages/budget_pdf/src/budget_pdf/account_chart.py`), never in the portal.
// This module only maps the API's machine-readable `cash_effect_code` values to
// localized prose in `src/copy/de.ts` and `src/copy/en.ts`, formats unnamed
// account fallbacks, nets paired correction accounts, and summarises cash-effect
// dominance from API-supplied flags.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import type { AccountCashEffect, CashEffectDominance } from "./api/index.ts";
import { formatEuroShort } from "./format.ts";
import { fill, normalizePrintedLabel } from "./text.ts";

export type { AccountCashEffect };

export type AccountCashEffectNoteKey = keyof typeof copy.de.accountsChart.notes;

/** Maps backend snake_case `cash_effect_code` identifiers to localized copy keys. */
const CASH_EFFECT_CODE_TO_NOTE_KEY: Readonly<Record<string, AccountCashEffectNoteKey>> = {
	release_special_grants: "releaseSpecialGrants",
	release_special_contributions: "releaseSpecialContributions",
	internal_rent_income: "internalRentIncome",
	release_special_other: "releaseSpecialOther",
	write_up_assets: "writeUpAssets",
	release_provisions: "releaseProvisions",
	release_allowances: "releaseAllowances",
	capitalised_own_work: "capitalisedOwnWork",
	inventory_change: "inventoryChange",
	internal_general: "internalGeneral",
	alloc_pension_provisions: "allocPensionProvisions",
	alloc_medical_provisions: "allocMedicalProvisions",
	alloc_retirement_provisions: "allocRetirementProvisions",
	internal_rent_expense: "internalRentExpense",
	asset_value_adjustment: "assetValueAdjustment",
	alloc_provisions: "allocProvisions",
	alloc_special_items: "allocSpecialItems",
	depreciation: "depreciation",
};

export interface ResolvedApiCashEffectNote {
	noteKey: AccountCashEffectNoteKey | null;
	note: string | null;
}

/** Resolve the localized plain-language note for an API `cash_effect_code`. */
export function resolveApiCashEffectNote(
	cashEffectCode: string | null | undefined,
	locale: Locale,
): ResolvedApiCashEffectNote {
	if (!cashEffectCode) return { noteKey: null, note: null };
	const noteKey = CASH_EFFECT_CODE_TO_NOTE_KEY[cashEffectCode] ?? null;
	if (!noteKey) return { noteKey: null, note: null };
	return { noteKey, note: copy[locale].accountsChart.notes[noteKey] };
}

export interface ApiLabeledAccount {
	item?: string | null;
	label: string;
	display_label?: string | null;
	label_truncated?: boolean;
}

export interface FormattedAccountLabel {
	label: string;
	/** `"de"` for printed German labels on English pages; `undefined` for localized fallback labels. */
	labelLang?: string;
	isUnnamed: boolean;
	wasExpanded: boolean;
	/** True when the printed label was cut off in the original document and ends with "…". */
	isTruncatedInPlan: boolean;
}

/**
 * Format an account's display label purely from API-provided fields:
 * - Unnamed accounts (`display_label === null` and blank `label`) render as
 *   `"Konto {item} (im Plan ohne Namen)"` (DE) or `"Account {item} (unnamed in plan)"` (EN).
 * - Otherwise renders the API's written-out `display_label` (falling back to
 *   normalized `label` for synthetic objects without `display_label`) and
 *   propagates `label_truncated`.
 */
export function formatApiAccountLabel(entry: ApiLabeledAccount, locale: Locale): FormattedAccountLabel {
	const code = (entry.item ?? "").trim();
	const rawTrimmed = entry.label.trim();
	const apiDisplay = typeof entry.display_label === "string" ? entry.display_label.trim() : null;
	const chartCopy = copy[locale].accountsChart;

	if (!apiDisplay && !rawTrimmed) {
		const fallback = code ? fill(chartCopy.unnamedWithCode, { code }) : chartCopy.unnamedPlain;
		return {
			label: fallback,
			labelLang: undefined,
			isUnnamed: true,
			wasExpanded: false,
			isTruncatedInPlan: false,
		};
	}

	const normalizedPrinted = normalizePrintedLabel(rawTrimmed);
	const isTruncatedInPlan = Boolean(entry.label_truncated);
	let finalLabel = apiDisplay ?? normalizedPrinted;
	if (isTruncatedInPlan && !finalLabel.endsWith("…")) {
		finalLabel = `${finalLabel}…`;
	}

	return {
		label: finalLabel,
		labelLang: locale === "de" ? undefined : "de",
		isUnnamed: false,
		wasExpanded: Boolean(apiDisplay && apiDisplay !== normalizedPrinted),
		isTruncatedInPlan,
	};
}

export interface CashEffectDominanceSummary {
	kind: "internal" | "non_cash" | "mixed";
	internalAmount: number;
	nonCashAmount: number;
	totalAffectedAmount: number;
	line: string;
}

/**
 * Pure presentation formatter for the backend-computed `CashEffectDominance`
 * verdict returned on `IncomeKind.cash_effect_dominance` (no netting, no
 * summing, no threshold calculation in the portal).
 */
export function formatApiCashEffectDominance(
	dominance: CashEffectDominance | null | undefined,
	side: "income" | "expenses",
	locale: Locale,
): CashEffectDominanceSummary | null {
	if (!dominance) return null;
	const dom = copy[locale].accountsChart.dominance;
	const reasonLabels = copy[locale].accountsChart.reasonLabels;
	const fmt = (val: number) => formatEuroShort(val, locale);

	const orderedReasons: string[] = [];
	const seenReasons = new Set<string>();
	for (const code of dominance.reason_codes) {
		const { noteKey } = resolveApiCashEffectNote(code, locale);
		if (!noteKey) continue;
		const lbl = reasonLabels[noteKey];
		if (!lbl || seenReasons.has(lbl)) continue;
		seenReasons.add(lbl);
		orderedReasons.push(lbl);
	}
	const reasons =
		orderedReasons.length <= 1
			? (orderedReasons[0] ?? "")
			: orderedReasons.length === 2
				? `${orderedReasons[0]}${dom.reasonAnd}${orderedReasons[1]}`
				: `${orderedReasons.slice(0, -1).join(", ")}${dom.reasonAnd}${orderedReasons[orderedReasons.length - 1]}`;

	let line: string;
	if (dominance.kind === "internal") {
		const amount = fmt(dominance.internal_amount_eur);
		line = fill(side === "income" ? dom.internalIncome : dom.internalExpenses, { amount });
	} else if (dominance.kind === "non_cash") {
		const amount = fmt(dominance.non_cash_amount_eur);
		const template =
			side === "income"
				? dominance.is_all_non_cash
					? dom.nonCashIncomeAll
					: dom.nonCashIncomePart
				: dominance.is_all_non_cash
					? dom.nonCashExpensesAll
					: dom.nonCashExpensesPart;
		line = fill(template, { amount, reasons });
	} else {
		const amount = fmt(dominance.total_affected_amount_eur);
		line = fill(side === "income" ? dom.mixedIncome : dom.mixedExpenses, { amount });
	}

	return {
		kind: dominance.kind,
		internalAmount: dominance.internal_amount_eur,
		nonCashAmount: dominance.non_cash_amount_eur,
		totalAffectedAmount: dominance.total_affected_amount_eur,
		line,
	};
}

const CORRECTION_LABEL_SUFFIX_RE =
	/\s*(?:[–—-]\s*)?(?:EÖB[\s-]+Korrektur|Eröffnungsbilanz[\s-]+Korrektur|Korrektur|Berichtigung|Storno)\s*$/i;

export interface NettableAccountItem {
	item: string;
	label: string;
	amount: number | null;
}

export interface NettedAccountEntry<T extends NettableAccountItem> {
	/** Representative (base) item carrying the netted amount. */
	base: T;
	/** Netted amount across the base account and any paired correction accounts. */
	amount: number | null;
	/** Account numbers folded into this matter (single element when unmerged). */
	mergedItems: string[];
}

function commonPrefixLength(a: string, b: string): number {
	const len = Math.min(a.length, b.length);
	let i = 0;
	while (i < len && a[i] === b[i]) i += 1;
	return i;
}

function normalizedMatterLabel(label: string): string {
	return normalizePrintedLabel(label).trim().toLowerCase();
}

/**
 * Net an account together with its explicitly marked correction account into one
 * matter by a general rule on account numbers and labels (never by a fixed list
 * of municipal account numbers).
 */
export function netAccountCorrectionPairs<T extends NettableAccountItem>(items: readonly T[]): NettedAccountEntry<T>[] {
	const entries: NettedAccountEntry<T>[] = items.map((it) => ({
		base: it,
		amount: it.amount,
		mergedItems: [it.item],
	}));
	const consumed = new Set<number>();

	for (let j = 0; j < entries.length; j += 1) {
		if (consumed.has(j)) continue;
		const corr = entries[j];
		if (corr.amount === null) continue;
		const corrCode = corr.base.item.trim();
		if (!/^\d{4,}$/.test(corrCode)) continue;
		const corrLabel = corr.base.label.trim();
		if (!CORRECTION_LABEL_SUFFIX_RE.test(corrLabel)) continue;
		const strippedBase = normalizedMatterLabel(corrLabel.replace(CORRECTION_LABEL_SUFFIX_RE, ""));
		if (!strippedBase) continue;
		const kontenart = corrCode.slice(0, 4);

		let bestIdx = -1;
		let bestPrefix = -1;
		for (let i = 0; i < entries.length; i += 1) {
			if (i === j || consumed.has(i)) continue;
			const cand = entries[i];
			if (cand.amount === null) continue;
			const candCode = cand.base.item.trim();
			if (!/^\d{4,}$/.test(candCode) || candCode.slice(0, 4) !== kontenart) continue;
			const candLabel = cand.base.label.trim();
			if (CORRECTION_LABEL_SUFFIX_RE.test(candLabel)) continue;
			if (normalizedMatterLabel(candLabel) !== strippedBase) continue;
			const prefLen = commonPrefixLength(candCode, corrCode);
			if (prefLen > bestPrefix) {
				bestPrefix = prefLen;
				bestIdx = i;
			}
		}
		if (bestIdx !== -1) {
			entries[bestIdx].amount = (entries[bestIdx].amount ?? 0) + corr.amount;
			entries[bestIdx].mergedItems.push(corrCode);
			consumed.add(j);
		}
	}

	return entries.filter((_, idx) => !consumed.has(idx));
}

export interface CashEffectDominanceItem {
	item: string;
	label?: string;
	amount: number | null;
	cashEffect?: AccountCashEffect | null;
	cashEffectCode?: string | null;
}

/**
 * Check whether internal charges or non-cash accounts make up more than half
 * of a kind's total (`> 50 %`) using signed/netted per-matter amounts and the
 * API's `cash_effect` / `cash_effect_code` fields, returning a one-line
 * plain-language explanation for the overview and kind page.
 */
export function summarizeCashEffectDominance(params: {
	items: readonly CashEffectDominanceItem[];
	rowTotal: number | null;
	side: "income" | "expenses";
	locale: Locale;
}): CashEffectDominanceSummary | null {
	const { items, rowTotal, side, locale } = params;
	if (rowTotal === null || rowTotal <= 0 || items.length === 0) return null;

	const netted = netAccountCorrectionPairs(
		items.map((it) => ({
			item: it.item,
			label: it.label ?? "",
			amount: it.amount,
			cashEffect: it.cashEffect ?? null,
			cashEffectCode: it.cashEffectCode ?? null,
		})),
	);

	const reasonAmounts = new Map<string, number>();
	const reasonLabels = copy[locale].accountsChart.reasonLabels;
	let internalSigned = 0;
	let nonCashSigned = 0;
	let hasCashItem = false;
	for (const entry of netted) {
		if (entry.amount === null || entry.amount === 0) continue;
		const effect = entry.base.cashEffect;
		if (effect === "internal") {
			internalSigned += entry.amount;
		} else if (effect === "non_cash") {
			nonCashSigned += entry.amount;
			const { noteKey } = resolveApiCashEffectNote(entry.base.cashEffectCode, locale);
			if (noteKey) {
				const lbl = reasonLabels[noteKey];
				reasonAmounts.set(lbl, (reasonAmounts.get(lbl) ?? 0) + entry.amount);
			}
		} else {
			hasCashItem = true;
		}
	}

	const internalAmount = Math.max(0, internalSigned);
	const nonCashAmount = Math.max(0, nonCashSigned);
	const totalAffectedAmount = internalAmount + nonCashAmount;
	if (totalAffectedAmount <= rowTotal * 0.5) return null;

	const dom = copy[locale].accountsChart.dominance;
	const fmt = (val: number) => formatEuroShort(val, locale);
	const formatReasons = (amounts: Map<string, number>): string => {
		const ordered = [...amounts.entries()]
			.filter(([, amt]) => amt > 0)
			.sort((a, b) => b[1] - a[1])
			.map(([lbl]) => lbl);
		if (ordered.length <= 1) return ordered[0] ?? "";
		if (ordered.length === 2) return `${ordered[0]}${dom.reasonAnd}${ordered[1]}`;
		return `${ordered.slice(0, -1).join(", ")}${dom.reasonAnd}${ordered[ordered.length - 1]}`;
	};

	if (internalAmount > rowTotal * 0.5) {
		const amount = fmt(internalAmount);
		const line = fill(side === "income" ? dom.internalIncome : dom.internalExpenses, { amount });
		return { kind: "internal", internalAmount, nonCashAmount, totalAffectedAmount, line };
	}

	if (nonCashAmount > rowTotal * 0.5) {
		const amount = fmt(nonCashAmount);
		const reasons = formatReasons(reasonAmounts);
		const isAll = !hasCashItem && nonCashAmount >= rowTotal - netted.length;
		const template =
			side === "income"
				? isAll
					? dom.nonCashIncomeAll
					: dom.nonCashIncomePart
				: isAll
					? dom.nonCashExpensesAll
					: dom.nonCashExpensesPart;
		const line = fill(template, { amount, reasons });
		return { kind: "non_cash", internalAmount, nonCashAmount, totalAffectedAmount, line };
	}

	const amount = fmt(totalAffectedAmount);
	const line = fill(side === "income" ? dom.mixedIncome : dom.mixedExpenses, { amount });
	return { kind: "mixed", internalAmount, nonCashAmount, totalAffectedAmount, line };
}
