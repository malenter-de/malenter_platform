// Pure domain extraction and presentation preparation for annual-accounts
// single-account breakdowns (both income kinds and expense kinds: Reqs 1, 2,
// 3, 4, 5, 6, 8). Keeps all catalogue/formatter/chart-of-accounts logic out
// of Svelte components.

import type { ExplorerRow, ExplorerSegment, OuterRingProps } from "../components/LevelExplorer.svelte";
import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import {
	accountsKindItemsCsvFileName,
	expenseKindRoute,
	incomeKindAnchorId,
	incomeKindRoute,
	incomeRoute,
	type KindRouteRef,
	tableCsvDataHref,
	yearRoute,
} from "../i18n/routes.ts";
import {
	type AccountCashEffect,
	type CashEffectDominanceSummary,
	formatApiAccountLabel,
	formatApiCashEffectDominance,
	resolveApiCashEffectNote,
} from "./accounts-chart.ts";
import type { AccountsKindFigures, AnnualAccounts, RowBlock } from "./api/index.ts";
import { countIndividualByAmounts, escapeCsvCell, PICTURE_ANCHOR, sumAmounts } from "./budget.ts";
import { type ChartSlot, incomeColour, MAX_SHADED_SEGMENTS, type ShadeStep, shadeForRank } from "./colours.ts";
import { sortIncomeKinds } from "./flow.ts";
import {
	formatEuroExact,
	formatEuroShort,
	formatShare,
	formatShareRounded,
	formatSignedChangeExact,
} from "./format.ts";
import {
	type PreparedItemsCourse,
	prepareItemsCourseModel,
	type RawItemCourseSeries,
	type RawItemCourseYear,
} from "./items-course.ts";
import { type RowMetaLike, requireRowBlock, rowPlainName } from "./row-blocks.ts";
import { sumSentence } from "./sum-sentence.ts";
import { fill, normalizePrintedLabel } from "./text.ts";
import { assignEllipsisFreeRingLabels, type PreparedLevelExplorer } from "./view-helpers.ts";

export type AccountsKindSide = "income" | "expenses";

const TYPO_MINUS = "\u2212";

export interface AccountsBreakdownItem {
	item: string;
	printedLabel: string;
	label: string;
	labelLang?: string;
	isUnnamed: boolean;
	isTruncatedInPlan: boolean;
	cashEffect: AccountCashEffect | null;
	cashEffectNote: string | null;
	actual: number | null;
	updatedPlan: number | null;
	diff: number | null;
	page: number;
}

export interface AccountsNettedBreakdownItem extends AccountsBreakdownItem {
	/** Printed account codes combined into this matter (single element when not paired with a correction). */
	mergedItems: string[];
}

export interface ExtractedAccountsKindBreakdown {
	side: AccountsKindSide;
	row: number;
	kindRef: KindRouteRef;
	printedRowLabel: string;
	plainLabel: string;
	plainLabelLang?: string;
	officialLabel?: string;
	/** Every printed account row verbatim (used by the exact table and CSV download). */
	items: AccountsBreakdownItem[];
	/** Per-matter items with correction pairs netted (used by dominance, overview preview, ring, and ranked list). */
	nettedItems: AccountsNettedBreakdownItem[];
	rowActual: number | null;
	rowUpdatedPlan: number | null;
	rowDiff: number | null;
	hasUpdatedPlan: boolean;
	itemsActualSum: number | null;
	itemsUpdatedPlanSum: number | null;
	roundingDiffActual: number;
	roundingDiffPlan: number;
	dominance: CashEffectDominanceSummary | null;
	topPreviewLine: string | null;
	topPreviewLang?: string;
	/** True when any account listed in `topPreviewLine` is cut off at the 50-char plan field limit ("…"). */
	hasTruncatedTopPreview: boolean;
	pages: number[];
}

export interface AccountsItemsTableRowView {
	id: string;
	item: string;
	label: string;
	labelLang?: string;
	cashEffect: AccountCashEffect | null;
	cashEffectNote: string | null;
	truncatedNote: string | null;
	actualExact: string | null;
	updatedPlanExact: string | null;
	diffExact: string | null;
	pageText: string;
	pageNumber: number;
	notReportedLabel: string;
}

export interface PreparedAccountsItemsTable {
	heading: string;
	caption: string;
	regionLabel: string;
	colAccount: string;
	colLabel: string;
	colActual: string;
	colUpdatedPlan: string;
	colDiff: string;
	colPage: string;
	hasUpdatedPlan: boolean;
	rows: AccountsItemsTableRowView[];
	totalLabel: string;
	totalActualExact: string | null;
	totalUpdatedPlanExact: string | null;
	totalDiffExact: string | null;
	notReportedLabel: string;
	roundingNote: string | null;
	truncatedLabelNote: string | null;
	csvHref: string;
	csvFileName: string;
	csvLabel: string;
	csvMeta: string;
}

function findColumnIndices(accounts: AnnualAccounts): { actualIdx: number; updatedPlanIdx: number } {
	const actualIdx = accounts.columns.findIndex((c) => c.fiscal_year === accounts.fiscal_year && c.role === "actual");
	const updatedPlanIdx = accounts.columns.findIndex(
		(c) => c.fiscal_year === accounts.fiscal_year && c.role === "updated_plan",
	);
	return { actualIdx, updatedPlanIdx };
}

function getKindRowsForSide(accounts: AnnualAccounts, side: AccountsKindSide): AccountsKindFigures[] {
	const targetBlock: RowBlock = side === "income" ? "ordinary_income" : "ordinary_expenses";
	const targetSign = side === "income" ? 1 : -1;
	return accounts.result
		.filter(
			(r) =>
				requireRowBlock(r, `accounts ${accounts.fiscal_year} row ${r.row}`) === targetBlock && r.sign === targetSign,
		)
		.sort((a, b) => a.row - b.row);
}

/** Resolve plain display label and optional official printed label for an accounts kind row. */
export function resolveAccountsKindLabels(
	kind: RowMetaLike & { row: number; label: string },
	side: AccountsKindSide,
	locale: Locale,
): { plainLabel: string; plainLabelLang?: string; officialLabel?: string } {
	const dataLang = locale === "de" ? undefined : "de";
	const plain = rowPlainName(kind, locale);
	const trimmedPrinted = normalizePrintedLabel(kind.label).trim();
	if (plain) {
		const officialLabel =
			trimmedPrinted && trimmedPrinted.toLowerCase() !== plain.toLowerCase() ? trimmedPrinted : undefined;
		return { plainLabel: plain, plainLabelLang: undefined, officialLabel };
	}
	if (trimmedPrinted) {
		return { plainLabel: trimmedPrinted, plainLabelLang: dataLang, officialLabel: undefined };
	}
	const fallback =
		side === "income"
			? fill(copy[locale].income.kindFallbackLabel, { row: kind.row })
			: fill(copy[locale].expenseKind.kindFallbackLabel, { row: kind.row });
	return { plainLabel: fallback, plainLabelLang: undefined, officialLabel: undefined };
}

/**
 * Return the row numbers of an annual-accounts result statement that carry
 * single-account breakdowns (`items.length > 0`) and a non-zero closing-year
 * figure (or non-zero closing-year items).
 */
export function collectAccountsDrilldownRows(accounts: AnnualAccounts, side: AccountsKindSide): number[] {
	const { actualIdx } = findColumnIndices(accounts);
	if (actualIdx === -1) return [];
	const rows: number[] = [];
	for (const kind of getKindRowsForSide(accounts, side)) {
		if (!kind.items || kind.items.length === 0) continue;
		const rowActual = actualIdx < kind.amounts.length ? (kind.amounts[actualIdx] ?? null) : null;
		const hasNonZeroItem = kind.items.some((it) => {
			const val = actualIdx < it.amounts.length ? (it.amounts[actualIdx] ?? null) : null;
			return val !== null && val !== 0;
		});
		if ((rowActual !== null && rowActual !== 0) || hasNonZeroItem) {
			rows.push(kind.row);
		}
	}
	return rows;
}

/** Select the top-N largest positive accounts with distinct display labels (without summing separate accounts). */
export function selectTopAccountsPreview<T extends { label: string; amount: number }>(
	entries: readonly T[],
	maxItems = 3,
): T[] {
	const positive = entries.filter((e) => e.amount > 0 && e.label.trim().length > 0).sort((a, b) => b.amount - a.amount);
	if (positive.length === 0) return [];
	const seen = new Set<string>();
	const top: T[] = [];
	for (const entry of positive) {
		const key = entry.label.trim().toLowerCase();
		if (seen.has(key)) continue;
		seen.add(key);
		top.push(entry);
		if (top.length >= maxItems) break;
	}
	return top;
}

/** Format the top-N largest positive accounts into one concise at-a-glance preview line. */
export function formatTopAccountsPreview(
	entries: readonly { label: string; amount: number }[],
	locale: Locale,
	maxItems = 3,
): string | null {
	const top = selectTopAccountsPreview(entries, maxItems);
	if (top.length === 0) return null;
	return top
		.map((item) => `${item.label.trim()} ${formatEuroShort(item.amount, locale).replaceAll("-", TYPO_MINUS)}`)
		.join(", ");
}

/** Extract every single account, chart-of-accounts flags, sums, rounding diff and overview preview for one row. */
export function extractAccountsKindBreakdown(
	accounts: AnnualAccounts,
	row: number,
	side: AccountsKindSide,
	locale: Locale,
): ExtractedAccountsKindBreakdown | null {
	const { actualIdx, updatedPlanIdx } = findColumnIndices(accounts);
	if (actualIdx === -1) return null;
	const kindRow = getKindRowsForSide(accounts, side).find((r) => r.row === row);
	if (!kindRow?.items || kindRow.items.length === 0) return null;

	const { plainLabel, plainLabelLang, officialLabel } = resolveAccountsKindLabels(kindRow, side, locale);
	const rowActual = actualIdx < kindRow.amounts.length ? (kindRow.amounts[actualIdx] ?? null) : null;
	const rowUpdatedPlan =
		updatedPlanIdx !== -1 && updatedPlanIdx < kindRow.amounts.length ? (kindRow.amounts[updatedPlanIdx] ?? null) : null;
	const rowDiff = rowActual !== null && rowUpdatedPlan !== null ? rowActual - rowUpdatedPlan : null;

	const items: AccountsBreakdownItem[] = kindRow.items.map((it) => {
		const actual = actualIdx < it.amounts.length ? (it.amounts[actualIdx] ?? null) : null;
		const updatedPlan =
			updatedPlanIdx !== -1 && updatedPlanIdx < it.amounts.length ? (it.amounts[updatedPlanIdx] ?? null) : null;
		const diff = actual !== null && updatedPlan !== null ? actual - updatedPlan : null;
		const formatted = formatApiAccountLabel(it, locale);
		const { note: cashEffectNote } = resolveApiCashEffectNote(it.cash_effect_code, locale);
		return {
			item: it.item,
			printedLabel: it.label,
			label: formatted.label,
			labelLang: formatted.labelLang,
			isUnnamed: formatted.isUnnamed,
			isTruncatedInPlan: formatted.isTruncatedInPlan,
			cashEffect: it.cash_effect ?? null,
			cashEffectNote,
			actual,
			updatedPlan,
			diff,
			page: it.page,
		};
	});

	// Sort largest actual first, then by updated plan, then by account code.
	items.sort((a, b) => {
		const av = a.actual ?? Number.NEGATIVE_INFINITY;
		const bv = b.actual ?? Number.NEGATIVE_INFINITY;
		if (bv !== av) return bv - av;
		const ap = a.updatedPlan ?? Number.NEGATIVE_INFINITY;
		const bp = b.updatedPlan ?? Number.NEGATIVE_INFINITY;
		if (bp !== ap) return bp - ap;
		return a.item.localeCompare(b.item, "de-DE");
	});

	const itemsActualSum = kindRow.items_actual_sum_eur ?? null;
	const itemsUpdatedPlanSum = kindRow.items_updated_plan_sum_eur ?? null;
	const roundingDiffActual = rowActual !== null && itemsActualSum !== null ? rowActual - itemsActualSum : 0;
	const roundingDiffPlan =
		rowUpdatedPlan !== null && itemsUpdatedPlanSum !== null ? rowUpdatedPlan - itemsUpdatedPlanSum : 0;

	const hasUpdatedPlan =
		updatedPlanIdx !== -1 && (rowUpdatedPlan !== null || items.some((it) => it.updatedPlan !== null));

	// Per-matter netted items and dominance verdict come pre-computed from the backend
	// (`AccountsKindFigures.netted_items`, `cash_effect_dominance`); `items` stays untouched
	// so the printed table and CSV preserve every printed row.
	const itemsByCode = new Map<string, AccountsBreakdownItem>();
	for (const it of items) {
		if (!itemsByCode.has(it.item)) itemsByCode.set(it.item, it);
	}
	const rawNetted = kindRow.netted_items ?? [];
	const nettedItems: AccountsNettedBreakdownItem[] = rawNetted.map((entry) => {
		const matched = itemsByCode.get(entry.item);
		const formatted = formatApiAccountLabel(entry, locale);
		const { note: cashEffectNote } = resolveApiCashEffectNote(entry.cash_effect_code, locale);
		return {
			item: entry.item,
			printedLabel: entry.label,
			label: formatted.label,
			labelLang: formatted.labelLang,
			isUnnamed: formatted.isUnnamed,
			isTruncatedInPlan: formatted.isTruncatedInPlan,
			cashEffect: entry.cash_effect ?? null,
			cashEffectNote,
			actual: entry.amount_eur,
			updatedPlan: matched?.updatedPlan ?? null,
			diff: matched?.diff ?? null,
			page: matched?.page ?? 0,
			mergedItems: [...entry.merged_items],
		};
	});

	const dominance = formatApiCashEffectDominance(kindRow.cash_effect_dominance, side, locale);
	const previewCandidates = nettedItems
		.filter((it) => it.actual !== null && it.actual > 0)
		.map((it) => ({ label: it.label, amount: it.actual as number, isTruncatedInPlan: it.isTruncatedInPlan }));
	const selectedPreview = selectTopAccountsPreview(previewCandidates, 3);
	const topPreviewLine = formatTopAccountsPreview(selectedPreview, locale, 3);
	const hasTruncatedTopPreview = selectedPreview.some((it) => it.isTruncatedInPlan);
	const pages = [...new Set(items.map((it) => it.page).filter((p) => p > 0))].sort((a, b) => a - b);

	return {
		side,
		row,
		kindRef: kindRow,
		printedRowLabel: kindRow.label,
		plainLabel,
		plainLabelLang,
		officialLabel,
		items,
		nettedItems,
		rowActual,
		rowUpdatedPlan,
		rowDiff,
		hasUpdatedPlan,
		itemsActualSum,
		itemsUpdatedPlanSum,
		roundingDiffActual,
		roundingDiffPlan,
		dominance,
		topPreviewLine,
		topPreviewLang: locale === "de" ? undefined : "de",
		hasTruncatedTopPreview,
		pages,
	};
}

/** Build the pre-formatted table + CSV model for `AccountsItemsTable.svelte` (Reqs 1, 4, 5, 8). */
export function prepareAccountsItemsTableModel(
	breakdown: ExtractedAccountsKindBreakdown,
	fiscalYear: number,
	locale: Locale,
): PreparedAccountsItemsTable {
	const t = copy[locale];
	const ai = t.accountsItems;
	const notReported = t.lensView.notReported;

	const formatAmt = (val: number | null) =>
		val !== null ? formatEuroExact(val, locale).replaceAll("-", TYPO_MINUS) : null;
	const formatSigned = (val: number | null) =>
		val !== null ? formatSignedChangeExact(val, locale).replaceAll("-", TYPO_MINUS) : null;

	const rows: AccountsItemsTableRowView[] = breakdown.items.map((it, idx) => ({
		id: `acc-${breakdown.row}-${it.item}-${idx}`,
		item: it.item,
		label: it.label,
		labelLang: it.labelLang,
		cashEffect: it.cashEffect,
		cashEffectNote: it.cashEffectNote,
		truncatedNote: it.isTruncatedInPlan ? ai.truncatedInPlanRowNote : null,
		actualExact: formatAmt(it.actual),
		updatedPlanExact: formatAmt(it.updatedPlan),
		diffExact: formatSigned(it.diff),
		pageText: fill(ai.pagePrefix, { page: it.page }),
		pageNumber: it.page,
		notReportedLabel: notReported,
	}));

	const actualColLabel = fill(ai.colActual, { year: fiscalYear });
	const planColLabel = fill(ai.colUpdatedPlan, { year: fiscalYear });
	const absActualDiff = Math.abs(breakdown.roundingDiffActual);
	const absPlanDiff = breakdown.hasUpdatedPlan ? Math.abs(breakdown.roundingDiffPlan) : 0;
	let roundingNote: string | null = null;
	if (absActualDiff > 0 && absPlanDiff > 0) {
		roundingNote = fill(ai.roundingNoteBoth, {
			actualCol: actualColLabel,
			actualDiff: formatEuroExact(absActualDiff, locale),
			planCol: planColLabel,
			planDiff: formatEuroExact(absPlanDiff, locale),
		});
	} else if (absActualDiff > 0) {
		roundingNote = fill(ai.roundingNoteActual, {
			col: actualColLabel,
			diff: formatEuroExact(absActualDiff, locale),
		});
	} else if (absPlanDiff > 0) {
		roundingNote = fill(ai.roundingNotePlan, {
			col: planColLabel,
			actualCol: actualColLabel,
			diff: formatEuroExact(absPlanDiff, locale),
		});
	}

	// Build CSV with UTF-8 BOM and ASCII minus for spreadsheets (Rule 7).
	const csvHeader = [
		ai.csvColAccount,
		ai.csvColLabel,
		ai.csvColNote,
		fill(ai.csvColActual, { year: fiscalYear }),
		...(breakdown.hasUpdatedPlan ? [fill(ai.csvColUpdatedPlan, { year: fiscalYear }), ai.csvColDiff] : []),
		ai.csvColPage,
	];
	const csvLines: string[] = [csvHeader.map(escapeCsvCell).join(",")];
	for (const it of breakdown.items) {
		const rowCells = [
			it.item,
			it.label,
			it.cashEffectNote ?? "",
			it.actual === null ? "" : String(it.actual),
			...(breakdown.hasUpdatedPlan
				? [it.updatedPlan === null ? "" : String(it.updatedPlan), it.diff === null ? "" : String(it.diff)]
				: []),
			String(it.page),
		];
		csvLines.push(rowCells.map(escapeCsvCell).join(","));
	}
	const totalLabel = fill(ai.totalLabel, { row: breakdown.row });
	const totalCells = [
		"",
		totalLabel,
		"",
		breakdown.rowActual === null ? "" : String(breakdown.rowActual),
		...(breakdown.hasUpdatedPlan
			? [
					breakdown.rowUpdatedPlan === null ? "" : String(breakdown.rowUpdatedPlan),
					breakdown.rowDiff === null ? "" : String(breakdown.rowDiff),
				]
			: []),
		"",
	];
	csvLines.push(totalCells.map(escapeCsvCell).join(","));
	const csvText = `\uFEFF${csvLines.join("\n")}\n`;

	return {
		heading: fill(ai.tableHeading, { year: fiscalYear }),
		caption: fill(ai.tableCaption, { kindName: breakdown.plainLabel, year: fiscalYear }),
		regionLabel: fill(ai.tableRegionLabel, { kindName: breakdown.plainLabel, year: fiscalYear }),
		colAccount: ai.colAccount,
		colLabel: ai.colLabel,
		colActual: fill(ai.colActual, { year: fiscalYear }),
		colUpdatedPlan: fill(ai.colUpdatedPlan, { year: fiscalYear }),
		colDiff: ai.colDiff,
		colPage: ai.colPage,
		hasUpdatedPlan: breakdown.hasUpdatedPlan,
		rows,
		totalLabel,
		totalActualExact: formatAmt(breakdown.rowActual),
		totalUpdatedPlanExact: formatAmt(breakdown.rowUpdatedPlan),
		totalDiffExact: formatSigned(breakdown.rowDiff),
		notReportedLabel: notReported,
		roundingNote,
		truncatedLabelNote: breakdown.items.some((it) => it.isTruncatedInPlan) ? ai.truncatedInPlanNote : null,
		csvHref: tableCsvDataHref(csvText),
		csvFileName: accountsKindItemsCsvFileName(locale, fiscalYear, breakdown.side, breakdown.kindRef),
		csvLabel: ai.csvLabel,
		csvMeta: ai.csvMeta,
	};
}

/**
 * Prepare LevelExplorer props for an annual-accounts income-kind or expense-kind
 * drill-down page. The centre figure is ALWAYS the exact printed row total so
 * it equals the overview / flow figure to the euro.
 */
export function prepareAccountsKindExplorer(params: {
	accounts: AnnualAccounts;
	breakdown: ExtractedAccountsKindBreakdown;
	drilldownRows: ReadonlySet<number>;
	locale: Locale;
}): PreparedLevelExplorer {
	const { accounts, breakdown, drilldownRows, locale } = params;
	const t = copy[locale];
	const fiscalYear = accounts.fiscal_year;
	const isIncome = breakdown.side === "income";

	// Keep per-matter netted items with non-zero actual amount in the ranked explorer list and ring
	// (zero-netted correction pairs and zero-only rows stay in the exact printed table below).
	const activeItems = breakdown.nettedItems.filter((it) => it.actual !== null && it.actual !== 0);
	const positiveItems = activeItems.filter((it) => (it.actual ?? 0) > 0);
	const positiveTotal = sumAmounts(positiveItems.map((it) => it.actual as number)) ?? 0;
	const hasNegative = activeItems.some((it) => (it.actual ?? 0) < 0);

	const headCount = countIndividualByAmounts(
		positiveItems.map((it) => it.actual as number),
		positiveTotal,
		MAX_SHADED_SEGMENTS,
	);
	const otherCount = positiveItems.length - headCount;
	const overflow = otherCount > 0;

	const formatAmtShort = (val: number) => formatEuroShort(val, locale).replaceAll("-", TYPO_MINUS);
	const formatAmtExact = (val: number) => formatEuroExact(val, locale).replaceAll("-", TYPO_MINUS);
	const formatPct = (fraction: number) => formatShare(fraction, locale).replaceAll("-", TYPO_MINUS);

	const totalDisplay = breakdown.rowActual ?? breakdown.itemsActualSum;
	// When an unpaired negative account remains, divide shares by positiveTotal (at least totalDisplay)
	// so ring and list shares stay aligned with the positive slices and never exceed 100 %.
	const shareDenom =
		hasNegative || totalDisplay === null || totalDisplay <= 0
			? Math.max(positiveTotal, totalDisplay ?? 0)
			: totalDisplay;

	const slotForIndex = (idx: number): { slot: ChartSlot; shade?: ShadeStep } => {
		if (isIncome) return incomeColour(idx);
		return { slot: "neutral", shade: shadeForRank(idx) };
	};

	let positiveIdx = 0;
	const rows: ExplorerRow[] = activeItems.map((it, idx) => {
		const amt = it.actual as number;
		const isPositive = amt > 0;
		const share = isPositive && shareDenom > 0 ? Math.min(1, amt / shareDenom) : 0;
		let colorSlot: ChartSlot | undefined;
		let colorShade: ShadeStep | undefined;
		let segmentKey = "negative";
		if (isPositive) {
			const posIdx = positiveIdx;
			positiveIdx += 1;
			const inOther = overflow && posIdx >= headCount;
			if (inOther) {
				colorSlot = "other";
				colorShade = undefined;
			} else {
				const c = slotForIndex(posIdx);
				colorSlot = c.slot;
				colorShade = c.shade;
			}
			segmentKey = inOther ? "other" : String(posIdx);
		}
		const itemCodeDisplay = it.mergedItems.length > 1 ? it.mergedItems.join(" + ") : it.item;
		const acctPrefix = fill(t.income.accountSubLabel, { item: itemCodeDisplay });
		const pageSuffix = fill(t.accountsItems.pagePrefix, { page: it.page });
		const subLabel = `${acctPrefix} · ${pageSuffix}`;

		const noteParts = [it.cashEffectNote, it.isTruncatedInPlan ? t.accountsItems.truncatedInPlanRowNote : null].filter(
			(part): part is string => Boolean(part),
		);

		return {
			id: `acc-${breakdown.row}-${it.item}-${idx}`,
			label: it.label,
			labelLang: it.labelLang,
			amountShort: formatAmtShort(amt),
			amountExact: formatAmtExact(amt),
			shareLabel: shareDenom > 0 ? formatPct(amt > 0 ? Math.min(1, amt / shareDenom) : amt / shareDenom) : "–",
			share,
			colorSlot,
			colorShade,
			segmentKey,
			href: undefined,
			subLabel,
			note: noteParts.length > 0 ? noteParts.join(" · ") : undefined,
			ringSubLabel: segmentKey === "other" ? t.explorer.otherRowTag : undefined,
			reported: true,
		};
	});

	const maxShare = rows.reduce((max, r) => Math.max(max, r.share), 0);
	for (const r of rows) {
		r.maxShare = maxShare;
	}

	const segSources = positiveItems.slice(0, headCount).map((it) => it.label);
	const segShortLabels = assignEllipsisFreeRingLabels(segSources);

	const segments: ExplorerSegment[] = [];
	for (let i = 0; i < headCount; i++) {
		const it = positiveItems[i];
		const amt = it.actual as number;
		const share = shareDenom > 0 ? amt / shareDenom : 0;
		const c = slotForIndex(i);
		const ringLabel = segShortLabels[i];
		segments.push({
			key: String(i),
			label: it.label,
			shortLabel: ringLabel ?? undefined,
			preferNumberKey: ringLabel === null,
			labelLang: it.labelLang,
			isOther: false,
			amountShort: formatAmtShort(amt),
			amountExact: formatAmtExact(amt),
			shareLabel: formatPct(share),
			shareDirectLabel: formatShareRounded(share, locale),
			share,
			value: amt,
			colorSlot: c.slot,
			colorShade: c.shade,
			href: undefined,
		});
	}

	if (overflow) {
		const tail = positiveItems.slice(headCount);
		const tailAmt = sumAmounts(tail.map((it) => it.actual as number));
		if (tailAmt !== null) {
			const tailShare = shareDenom > 0 ? tailAmt / shareDenom : 0;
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

	// Outer context ring showing this kind's share of total ordinary income/expenses.
	const { actualIdx } = findColumnIndices(accounts);
	const siblingRaw = getKindRowsForSide(accounts, breakdown.side)
		.map((k) => {
			const amt = actualIdx !== -1 && actualIdx < k.amounts.length ? (k.amounts[actualIdx] ?? null) : null;
			const labels = resolveAccountsKindLabels(k, breakdown.side, locale);
			return {
				row: k.row,
				label: labels.plainLabel,
				labelLang: labels.plainLabelLang,
				block: k.block,
				plain_de: k.plain_de,
				plain_en: k.plain_en,
				slug_de: k.slug_de,
				slug_en: k.slug_en,
				amount: amt ?? 0,
			};
		})
		.filter((k) => k.amount > 0);
	const siblings = isIncome
		? sortIncomeKinds(siblingRaw)
		: [...siblingRaw].sort((a, b) => b.amount - a.amount || a.row - b.row);
	const siblingsTotal = sumAmounts(siblings.map((k) => k.amount));

	const parentHref = isIncome
		? `${incomeRoute(locale, fiscalYear, "default")}#${PICTURE_ANCHOR}`
		: `${yearRoute(locale, fiscalYear, "default")}#${t.flow.sectionId}`;

	let outerRing: OuterRingProps | null = null;
	if (siblingsTotal !== null && siblingsTotal > 0) {
		let angleCursor = 0;
		const slices: OuterRingProps["slices"] = [];
		let highlight: OuterRingProps["highlight"] | null = null;
		let shareOfWhole = 0;
		for (const sib of siblings) {
			const frac = sib.amount / siblingsTotal;
			const startAngle = angleCursor;
			const endAngle = angleCursor + frac * Math.PI * 2;
			angleCursor = endAngle;
			const sibLang = rowPlainName(sib, locale) ? undefined : locale === "de" ? undefined : "de";
			const title = `${sib.label}: ${formatAmtExact(sib.amount)} (${formatPct(frac)})`;
			const isCurrent = sib.row === breakdown.row;
			const sliceHref = isCurrent
				? undefined
				: drilldownRows.has(sib.row)
					? isIncome
						? `${incomeKindRoute(locale, fiscalYear, sib, "default")}#${PICTURE_ANCHOR}`
						: `${expenseKindRoute(locale, fiscalYear, sib)}#${PICTURE_ANCHOR}`
					: isIncome
						? `${incomeRoute(locale, fiscalYear, "default")}#${incomeKindAnchorId(sib, locale)}`
						: undefined;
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
				colorSlot: isIncome ? incomeColour().slot : "neutral",
				nodeName: breakdown.plainLabel,
				nodeNameLang: breakdown.plainLabelLang,
				shareNoteAfter: fill(isIncome ? t.income.outerRingNote : t.expenseKind.outerRingNote, {
					share: formatPct(shareOfWhole),
				}),
			};
		}
	}

	const shortAmount = totalDisplay !== null ? formatAmtShort(totalDisplay) : t.lensView.notReported;
	const exactAmount = totalDisplay !== null ? formatAmtExact(totalDisplay) : t.lensView.notReported;
	const hasAnyTableRoundingDiff =
		breakdown.roundingDiffActual !== 0 || (breakdown.hasUpdatedPlan && breakdown.roundingDiffPlan !== 0);
	const sumSummaryDetail = sumSentence(
		activeItems.map((it) => it.actual as number),
		totalDisplay,
		locale,
		{
			accountsTable: {
				roundingDiffActual: breakdown.roundingDiffActual,
				hasAnyTableRoundingDiff,
			},
		},
	);

	return {
		rows,
		segments,
		outerRing,
		otherNote,
		ringNote: hasNegative
			? isIncome
				? t.income.negativeAccountRingNote
				: t.expenseKind.negativeAccountRingNote
			: undefined,
		centreAmountShort: shortAmount,
		centreAmountExact: exactAmount,
		centreLabel: breakdown.plainLabel,
		centreLabelLang: breakdown.plainLabelLang,
		maxSvgWidth: 620,
		parentHref,
		parentLabel: isIncome ? t.income.ringParentShortLabel : t.expenseKind.ringParentShortLabel,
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

/** Build the multi-year per-account course for an annual-accounts expense kind across all released accounts years. */
export function prepareExpenseKindItemsCourse(params: {
	row: number;
	kindRef?: KindRouteRef;
	kindLabel: string;
	fiscalYear: number;
	accountsByYear: ReadonlyMap<number, AnnualAccounts>;
	locale: Locale;
	/** Suppress the course-level cut-off label note when already rendered in the breakdown above. */
	suppressTruncatedLabelNote?: boolean;
}): PreparedItemsCourse {
	const { row, kindRef, kindLabel, fiscalYear, accountsByYear, locale, suppressTruncatedLabelNote = false } = params;
	const resolvedKindRef: KindRouteRef = kindRef ??
		accountsByYear.get(fiscalYear)?.result.find((r) => r.row === row) ??
		[...accountsByYear.values()].flatMap((a) => a.result).find((r) => r.row === row) ?? {
			row,
			label: kindLabel,
		};
	const t = copy[locale];
	const ek = t.expenseKind;

	const yearsAsc = [...accountsByYear.keys()].sort((a, b) => a - b);
	const rawYears: RawItemCourseYear[] = [];
	const itemMeta = new Map<
		string,
		{
			itemCode: string;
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

	for (const yr of yearsAsc) {
		const acc = accountsByYear.get(yr);
		if (!acc) continue;
		const bd = extractAccountsKindBreakdown(acc, row, "expenses", locale);
		if (!bd || bd.items.length === 0) continue;
		rawYears.push({ year: yr, basis: "actual", isCurrentYear: yr === fiscalYear });

		for (const it of bd.items) {
			if (it.actual === null) continue;
			const key = `item:${it.item}`;
			let yearMap = amountsByKey.get(key);
			if (!yearMap) {
				yearMap = new Map();
				amountsByKey.set(key, yearMap);
			}
			const prev = yearMap.get(yr);
			yearMap.set(yr, prev === undefined || prev === null ? it.actual : prev + it.actual);
			const existing = itemMeta.get(key);
			const incomingHasLabel = !it.isUnnamed && it.label.trim().length > 0;
			if (!existing) {
				itemMeta.set(key, {
					itemCode: it.item,
					label: it.label,
					labelLang: it.labelLang,
					isTruncatedInPlan: it.isTruncatedInPlan,
					hasNonEmptyLabel: incomingHasLabel,
					labelYear: yr,
					latestAmount: yearMap.get(yr) ?? it.actual,
					latestYear: yr,
				});
			} else {
				const useIncomingLabel =
					(incomingHasLabel && (!existing.hasNonEmptyLabel || yr >= existing.labelYear)) ||
					(!existing.hasNonEmptyLabel && yr >= existing.labelYear);
				itemMeta.set(key, {
					itemCode: it.item,
					label: useIncomingLabel ? it.label : existing.label,
					labelLang: useIncomingLabel ? it.labelLang : existing.labelLang,
					isTruncatedInPlan: useIncomingLabel ? it.isTruncatedInPlan : existing.isTruncatedInPlan,
					hasNonEmptyLabel: existing.hasNonEmptyLabel || incomingHasLabel,
					labelYear: useIncomingLabel ? yr : existing.labelYear,
					latestAmount: yr >= existing.latestYear ? (yearMap.get(yr) ?? it.actual) : existing.latestAmount,
					latestYear: Math.max(yr, existing.latestYear),
				});
			}
		}
	}

	const rawSeries: RawItemCourseSeries[] = [...itemMeta.entries()]
		.filter(([key]) => {
			const ym = amountsByKey.get(key);
			return ym ? [...ym.values()].some((v) => v !== null && v !== 0) : false;
		})
		.sort((a, b) => b[1].latestAmount - a[1].latestAmount || a[1].itemCode.localeCompare(b[1].itemCode, "de-DE"))
		.map(([key, meta], idx) => {
			const ym = amountsByKey.get(key) ?? new Map<number, number | null>();
			return {
				id: key.replace(/[^a-z0-9_-]+/gi, "-"),
				itemCode: meta.itemCode,
				label: meta.label,
				labelLang: meta.labelLang,
				isTruncatedInPlan: meta.isTruncatedInPlan,
				colorSlot: "neutral",
				colorShade: shadeForRank(idx),
				amountsByYear: ym,
			};
		});

	return prepareItemsCourseModel({
		years: rawYears,
		series: rawSeries,
		locale,
		heading: ek.itemsCourseHeading,
		lead: ek.itemsCourseLead,
		tableSummary: ek.itemsCourseTableSummary,
		tableCaption: fill(ek.itemsCourseTableCaption, { kindName: kindLabel }),
		tableRegionLabel: fill(ek.itemsCourseTableRegionLabel, { kindName: kindLabel }),
		csvFileName: accountsKindItemsCsvFileName(locale, fiscalYear, "expenses", resolvedKindRef).replace(
			/\.csv$/,
			"-verlauf.csv",
		),
		csvLabel: ek.itemsCourseCsvLabel,
		includeTruncatedLabelNote: !suppressTruncatedLabelNote,
	});
}
