// Pure presentation helpers for chart-of-accounts annotations delivered by the
// read API (`display_label`, `label_truncated`, `cash_effect`,
// `cash_effect_code`, `chart_source`).
//
// The Schleswig-Holstein chart-of-accounts table and correction-pair netting
// / cash-effect dominance calculations live in the backend
// (`packages/haushaltsrecht/src/haushaltsrecht/account_chart.py`,
// `packages/haushalt/src/haushalt/income.py`), never in the portal.
// This module only maps the API's machine-readable `cash_effect_code` and
// `cash_effect_dominance` values to localized prose in `src/copy/de.ts` and
// `src/copy/en.ts`, and formats unnamed account fallbacks.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import type { AccountCashEffect, CashEffectDominance } from "./api/index.ts";
import { formatEuroShort } from "./format.ts";
import { normalizePrintedLabel } from "./text.ts";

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
