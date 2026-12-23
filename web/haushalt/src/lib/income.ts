// Pure presentation preparation for the income overview and income-kind
// drill-down pages (/{year}/einnahmen/, /{year}/einnahmen/{kind}/, and /en/
// equivalents) and "Was an Kreis und Land geht" / "What goes to the district
// and the state".
//
// All domain extraction (general-finance unit lookup, per-unit row matching,
// account chart annotations, district levy identification by account 5372*,
// supplement fallbacks, and accounts-sum vs printed-row checks) happens in the
// backend (`packages/haushalt/src/haushalt/income.py`, `getIncome`).
// This module only formats and prepares view models from `Income` API answers.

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
import {
	formatApiAccountLabel,
	netAccountCorrectionPairs,
	resolveApiCashEffectNote,
	summarizeCashEffectDominance,
} from "./accounts-chart.ts";
import { formatTopAccountsPreview, selectTopAccountsPreview } from "./accounts-items.ts";
import {
	type Budget,
	type DistrictStateLevies,
	getIncome,
	type Income,
	type IncomeAccount,
	type IncomeDroppedAccount,
	type IncomeKind,
	type IncomeView,
	type LevyBlock,
} from "./api/index.ts";
import {
	countIndividualByAmounts,
	escapeCsvCell,
	getNavigableYears,
	getPlanningYears,
	PICTURE_ANCHOR,
	sumAmounts,
} from "./budget.ts";
import { type ChartSlot, incomeColour, MAX_SHADED_SEGMENTS, type ShadeStep } from "./colours.ts";
import { isOtherIncomeKind } from "./flow.ts";
import { formatEuroExact, formatEuroShort, formatOrdinal, formatShare, formatShareRounded } from "./format.ts";
import {
	type ItemCourseBasis,
	type PreparedItemsCourse,
	prepareItemsCourseModel,
	type RawItemCourseSeries,
	type RawItemCourseYear,
} from "./items-course.ts";
import { rowPlainName } from "./row-blocks.ts";
import { normalizeSearchText } from "./search.ts";
import { sumSentence } from "./sum-sentence.ts";
import {
	type DroppedOriginalItemRowView,
	type DroppedOriginalItemsTableModel,
	formatPagesOrDerived,
} from "./supplements.ts";
import { fill, normalizePrintedLabel } from "./text.ts";
import {
	assignEllipsisFreeRingLabels,
	assignRingShortLabels,
	formatPages,
	type PreparedLevelExplorer,
} from "./view-helpers.ts";

const TYPO_MINUS = "\u2212";

export { isOtherIncomeKind };

/** Pick the active `IncomeView` (`default` or `planned`) for a page's `YearViewMode`. */
export function selectIncomeView(income: Income, view: YearViewMode): IncomeView {
	if (view === "plan" && income.planned) {
		return income.planned;
	}
	return income.default;
}

/** Load frozen `getIncome` answers for all given fiscal years in parallel. */
export async function loadIncomeByYear(ars: string, years: readonly number[]): Promise<Map<number, Income>> {
	const unique = [...new Set(years)];
	const pairs = await Promise.all(unique.map(async (year) => [year, await getIncome(ars, year)] as const));
	return new Map<number, Income>(pairs);
}

/** Return positive ordinary income kinds from an `IncomeView` (preserving API order). */
export function positiveIncomeKinds(incomeView: IncomeView): IncomeKind[] {
	return incomeView.kinds.filter((k) => k.amount_eur !== null && k.amount_eur > 0);
}

/** Whether an `IncomeView` carries at least one reported ordinary income kind. */
export function hasReportedIncomeKinds(incomeView: IncomeView | null | undefined): boolean {
	if (!incomeView) return false;
	return incomeView.kinds.some((k) => k.amount_eur !== null);
}

/** Find an `IncomeKind` in `incomeView` by its canonical English address slug (`slug_en`). */
export function findIncomeKindBySlug(incomeView: IncomeView, slugEn: string): IncomeKind | undefined {
	return incomeView.kinds.find((k) => k.slug_en === slugEn);
}

/** Find an `IncomeKind` in `incomeView` by its form row number. */
export function findIncomeKindByRow(incomeView: IncomeView, row: number): IncomeKind | undefined {
	return incomeView.kinds.find((k) => k.row === row);
}

export interface IncomeOverviewRowPreview {
	topLine?: string;
	topLineLang?: string;
	dominanceNote?: string;
	/** True when any previewed account label was cut off in the source document ("…"). */
	hasTruncatedLabel?: boolean;
}

/**
 * Build at-a-glance top-account / top-unit preview lines and non-cash/internal
 * dominance notes for every positive income kind in an `IncomeView`.
 */
export function buildIncomeOverviewPreviews(
	incomeView: IncomeView,
	locale: Locale,
): Map<number, IncomeOverviewRowPreview> {
	const map = new Map<number, IncomeOverviewRowPreview>();
	const dataLang = locale === "de" ? undefined : "de";

	for (const kind of positiveIncomeKinds(incomeView)) {
		if (kind.breakdown_source === "accounts") {
			const formattedItems = kind.accounts.map((acc) => {
				const fmt = formatApiAccountLabel(acc, locale);
				return {
					item: acc.item,
					label: fmt.label,
					amount: acc.amount_eur,
					isTruncatedInPlan: fmt.isTruncatedInPlan,
					cashEffect: acc.cash_effect,
					cashEffectCode: acc.cash_effect_code,
				};
			});
			const netted = netAccountCorrectionPairs(formattedItems);
			const previewCandidates = netted
				.filter((e) => e.amount !== null && e.amount > 0)
				.map((e) => ({
					label: e.base.label,
					amount: e.amount as number,
					isTruncatedInPlan: e.base.isTruncatedInPlan,
				}));
			const selected = selectTopAccountsPreview(previewCandidates, 3);
			const topLine = formatTopAccountsPreview(selected, locale, 3) ?? undefined;
			const dominance = summarizeCashEffectDominance({
				items: formattedItems,
				rowTotal: kind.amount_eur,
				side: "income",
				locale,
			});
			if (topLine || dominance) {
				map.set(kind.row, {
					topLine,
					topLineLang: topLine ? dataLang : undefined,
					dominanceNote: dominance?.line,
					hasTruncatedLabel: selected.some((e) => e.isTruncatedInPlan),
				});
			}
			continue;
		}

		const entries: { label: string; amount: number; isTruncatedInPlan: boolean }[] = [];
		for (const acc of kind.accounts) {
			if (acc.amount_eur <= 0) continue;
			if (acc.is_row_fallback) {
				if (!kind.tax_overview_source && acc.unit_name) {
					entries.push({
						label: normalizePrintedLabel(acc.unit_name),
						amount: acc.amount_eur,
						isTruncatedInPlan: false,
					});
				}
				continue;
			}
			const formatted = formatApiAccountLabel(acc, locale);
			entries.push({
				label: formatted.label,
				amount: acc.amount_eur,
				isTruncatedInPlan: formatted.isTruncatedInPlan,
			});
		}
		for (const u of kind.other_units) {
			if (u.amount_eur > 0) {
				entries.push({
					label: normalizePrintedLabel(u.unit_name),
					amount: u.amount_eur,
					isTruncatedInPlan: false,
				});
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

/** Build the map of row -> target href for clickable left income bands in BudgetFlow. */
export function buildIncomeBandHrefs(
	incomeView: IncomeView | null,
	locale: Locale,
	fiscalYear: number,
	rootView: YearViewMode,
	subpageView: YearViewMode,
): Map<number, string> {
	const hrefs = new Map<number, string>();
	if (!incomeView) return hrefs;
	const baseIncomeRoute = incomeRoute(locale, fiscalYear, rootView);
	for (const kind of positiveIncomeKinds(incomeView)) {
		if (kind.has_drilldown) {
			hrefs.set(kind.row, `${incomeKindRoute(locale, fiscalYear, kind, subpageView)}#${PICTURE_ANCHOR}`);
		} else {
			hrefs.set(kind.row, `${baseIncomeRoute}#${incomeKindAnchorId(kind, locale)}`);
		}
	}
	return hrefs;
}

/**
 * Prepare LevelExplorer props for the income overview page (/{year}/einnahmen/):
 * parts are the ordinary income kinds sorted by the backend, rendered in shades
 * of --hh-income (slot 8), linking rows with `has_drilldown` to their drill-down pages.
 */
export function prepareIncomeOverviewExplorer(params: {
	incomeView: IncomeView;
	locale: Locale;
	fiscalYear: number;
	isActual: boolean;
	subpageView: YearViewMode;
	rowPreviews?: ReadonlyMap<number, IncomeOverviewRowPreview>;
}): PreparedLevelExplorer {
	const { incomeView, locale, fiscalYear, isActual, subpageView, rowPreviews } = params;
	const t = copy[locale];
	const inc = t.income;
	const mode: FigureMode = isActual ? "actual" : "planned";
	const dataLang = locale === "de" ? undefined : "de";

	// Overview excludes zero-amount kinds from the ranked list (matching previous organizeIncomeKinds).
	const visibleKinds = incomeView.kinds.filter((k) => k.amount_eur === null || k.amount_eur !== 0);
	const positiveItems = positiveIncomeKinds(incomeView);
	const positiveTotal = sumAmounts(positiveItems.map((item) => item.amount_eur as number));
	const headCount =
		positiveTotal !== null
			? countIndividualByAmounts(
					positiveItems.map((item) => item.amount_eur as number),
					positiveTotal,
					MAX_SHADED_SEGMENTS,
				)
			: 0;
	const otherCount = positiveItems.length - headCount;
	const overflow = otherCount > 0;

	const formatAmtShort = (val: number) => formatEuroShort(val, locale).replaceAll("-", TYPO_MINUS);
	const formatAmtExact = (val: number) => formatEuroExact(val, locale).replaceAll("-", TYPO_MINUS);
	const formatPct = (fraction: number) => formatShare(fraction, locale).replaceAll("-", TYPO_MINUS);

	const totalDisplay = incomeView.printed_total_eur ?? incomeView.total_reported_eur;
	const shareDenom = positiveTotal !== null && positiveTotal > 0 ? positiveTotal : totalDisplay;

	const displayForKind = (entry: IncomeKind) => {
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
	const rows: ExplorerRow[] = visibleKinds.map((item) => {
		const reported = item.amount_eur !== null;
		const amt = item.amount_eur ?? 0;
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
			reported && item.has_drilldown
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
		const amount = item.amount_eur as number;
		const disp = segDisplayItems[i];
		const share = shareDenom !== null && shareDenom > 0 ? amount / shareDenom : 0;
		const c = incomeColour(i);
		segments.push({
			key: String(i),
			label: disp.label,
			shortLabel: segShortLabels[i],
			labelLang: disp.labelLang,
			isOther: false,
			amountShort: formatAmtShort(amount),
			amountExact: formatAmtExact(amount),
			shareLabel: formatPct(share),
			shareDirectLabel: formatShareRounded(share, locale),
			share,
			value: amount,
			colorSlot: c.slot,
			colorShade: c.shade,
			href: item.has_drilldown
				? `${incomeKindRoute(locale, fiscalYear, item, subpageView)}#${PICTURE_ANCHOR}`
				: undefined,
		});
	}

	if (overflow) {
		const tail = positiveItems.slice(headCount);
		const tailAmt = sumAmounts(tail.map((item) => item.amount_eur as number));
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
	const hasNegative = visibleKinds.some((i) => i.amount_eur !== null && i.amount_eur < 0);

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
			visibleKinds.map((item) => item.amount_eur ?? 0),
			totalDisplay,
			locale,
		),
		expensesBasisSummary: t.explorer.ringBasisSummary,
	};
}

/**
 * Prepare LevelExplorer props for an income-kind account drill-down page
 * (e.g. /{year}/einnahmen/steuern/) purely from the backend's `IncomeKind`
 * and parent `IncomeView` (no summing over accounts).
 */
export function prepareIncomeKindExplorer(params: {
	kind: IncomeKind;
	kindLabel: string;
	kindLabelLang?: string;
	incomeView: IncomeView;
	locale: Locale;
	fiscalYear: number;
	rootView: YearViewMode;
	subpageView: YearViewMode;
}): PreparedLevelExplorer {
	const { kind, kindLabel, kindLabelLang, incomeView, locale, fiscalYear, rootView, subpageView } = params;
	const t = copy[locale];
	const inc = t.income;
	const dataLang = locale === "de" ? undefined : "de";
	const effectiveKindLang = kindLabelLang ?? (rowPlainName(kind, locale) ? undefined : dataLang);

	interface KindExplorerPart {
		id: string;
		label: string;
		labelLang?: string;
		amount: number;
		href?: string;
		subLabel?: string;
		note?: string;
	}

	const multiUnit = kind.sources.length > 1 || kind.other_units.length > 0;
	const parts: KindExplorerPart[] = [];

	for (const acc of kind.accounts) {
		const isRowFallback = acc.is_row_fallback;
		const isPartialTaxOverviewRemainder = isRowFallback && Boolean(kind.tax_overview_source);
		const formatted = isPartialTaxOverviewRemainder
			? { label: inc.partialRemainderLabel, labelLang: undefined, isTruncatedInPlan: false }
			: isRowFallback
				? { label: acc.display_label ?? acc.label, labelLang: dataLang, isTruncatedInPlan: false }
				: formatApiAccountLabel(acc, locale);
		const { note: cashEffectNote } =
			!isRowFallback && acc.cash_effect_code ? resolveApiCashEffectNote(acc.cash_effect_code, locale) : { note: null };
		const unitName = acc.unit_name ?? "";
		const subLabel = isPartialTaxOverviewRemainder
			? multiUnit
				? acc.unit_code
					? fill(inc.partialRemainderWithUnitSubLabel, { unitName, code: acc.unit_code })
					: fill(inc.partialRemainderWithUnitNameOnlySubLabel, { unitName })
				: inc.partialRemainderSubLabel
			: isRowFallback
				? multiUnit
					? acc.unit_code
						? fill(inc.rowFallbackWithUnitSubLabel, { unitName, code: acc.unit_code })
						: fill(inc.rowFallbackWithUnitNameOnlySubLabel, { unitName })
					: inc.rowFallbackSubLabel
				: multiUnit
					? acc.unit_code
						? fill(inc.accountWithUnitSubLabel, { item: acc.item, unitName, code: acc.unit_code })
						: fill(inc.accountWithUnitNameOnlySubLabel, { item: acc.item, unitName })
					: fill(inc.accountSubLabel, { item: acc.item });
		const noteParts = [
			cashEffectNote,
			formatted.isTruncatedInPlan ? t.accountsItems.truncatedInPlanRowNote : null,
		].filter((part): part is string => Boolean(part));
		parts.push({
			id: `acc-${acc.unit_slug ?? "accounts"}-${acc.item || `row-${acc.row}`}`,
			label: formatted.label,
			labelLang: formatted.labelLang,
			amount: acc.amount_eur,
			subLabel,
			note: noteParts.length > 0 ? noteParts.join(" · ") : undefined,
		});
	}

	// Disambiguate duplicate other-unit labels so link names and ring short labels stay pairwise distinct.
	const otherUnitLabelCounts = new Map<string, number>();
	for (const u of kind.other_units) {
		const norm = normalizePrintedLabel(u.unit_name);
		otherUnitLabelCounts.set(norm, (otherUnitLabelCounts.get(norm) ?? 0) + 1);
	}
	for (const u of kind.other_units) {
		const baseLabel = normalizePrintedLabel(u.unit_name);
		const disambiguated =
			(otherUnitLabelCounts.get(baseLabel) ?? 0) > 1 ? `${baseLabel} (${u.unit_code ?? u.unit_slug})` : baseLabel;
		parts.push({
			id: `unit-${u.unit_slug}`,
			label: disambiguated,
			labelLang: dataLang,
			amount: u.amount_eur,
			href: `${unitRoute(locale, fiscalYear, u.unit_slug, subpageView)}#${PICTURE_ANCHOR}`,
			subLabel: u.unit_code
				? fill(inc.unitContributionSubLabel, { code: u.unit_code })
				: inc.unitContributionNameOnlySubLabel,
		});
	}

	parts.sort((a, b) => b.amount - a.amount || a.label.localeCompare(b.label, "de-DE"));

	// Residual amount precomputed by the backend when the whole-budget total exceeds
	// central printed accounts plus other contributing leaf units.
	if (kind.unallocated_amount_eur !== null && kind.unallocated_amount_eur > 0) {
		parts.push({
			id: `residual-${kind.row}`,
			label: inc.unallocatedUnitsLabel,
			labelLang: undefined,
			amount: kind.unallocated_amount_eur,
		});
	}

	const hasExactPrintedOverviewTotal = Boolean(kind.tax_overview_source && kind.check.printed_row_eur !== null);
	const effectiveWhole = kind.plan_amount_eur ?? kind.amount_eur;
	const displayTotal =
		effectiveWhole ?? (hasExactPrintedOverviewTotal ? kind.check.printed_row_eur : kind.check.accounts_sum_eur);
	const hasCalculatedRemainder = Boolean(kind.tax_overview_source && kind.accounts.some((acc) => acc.is_row_fallback));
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

	const parentPositive = positiveIncomeKinds(incomeView);
	const parentTotal = sumAmounts(parentPositive.map((k) => k.amount_eur as number));
	const incomeRootHref = `${incomeRoute(locale, fiscalYear, rootView)}#${PICTURE_ANCHOR}`;
	let outerRing: OuterRingProps | null = null;
	if (parentTotal !== null && parentTotal > 0) {
		let angleCursor = 0;
		const slices: OuterRingProps["slices"] = [];
		let highlight: OuterRingProps["highlight"] | null = null;
		let shareOfWhole = 0;
		for (const item of parentPositive) {
			const amt = item.amount_eur as number;
			const frac = amt / parentTotal;
			const startAngle = angleCursor;
			const endAngle = angleCursor + frac * Math.PI * 2;
			angleCursor = endAngle;
			const plainSib = rowPlainName(item, locale);
			const sibLabel = plainSib ?? item.label;
			const sibLang = plainSib ? undefined : dataLang;
			const title = `${sibLabel}: ${formatAmtExact(amt)} (${formatPct(frac)})`;
			const isCurrent = item.slug_en === kind.slug_en;
			const sliceHref = isCurrent
				? undefined
				: item.has_drilldown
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
		kind.tax_overview_source
			? {
					roundedParts: {
						totalIsExactPrinted: hasExactPrintedOverviewTotal || effectiveWhole !== null,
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

/** Prepare pre-formatted props for DistrictStateLevies.svelte purely from API `DistrictStateLevies`. */
export function prepareDistrictStateLeviesView(params: {
	levies: DistrictStateLevies;
	locale: Locale;
	fiscalYear: number;
	subpageView: YearViewMode;
	municipality?: string;
}): PreparedDistrictStateLevies {
	const { levies, locale, fiscalYear, subpageView, municipality } = params;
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
		block: LevyBlock,
		heading: string,
		totalLabel: string,
		scopeNote: string | null = null,
		anchorId?: string,
	): LevyGroupView | null => {
		if (block.accounts.length === 0 || block.total_eur === null) return null;
		const displayTotal = block.total_eur;
		const totalShare =
			levies.year_taxes_eur !== null && levies.year_taxes_eur > 0 ? displayTotal / levies.year_taxes_eur : null;
		const taxOverviewNote = block.tax_overview_source
			? fill(lv.taxOverviewSourceNote, {
					year: fiscalYear,
					ordinal: formatOrdinal(block.tax_overview_source.supplement, locale),
					sourcePlanYear: block.tax_overview_source.source_plan_year,
					page: block.tax_overview_source.page,
				})
			: null;
		const gapNote =
			block.check.status === "mismatch" &&
			block.check.accounts_sum_eur !== null &&
			block.check.printed_row_eur !== null &&
			block.check.gap_eur !== null &&
			block.row !== null
				? fill(inc.unitGapNote, {
						row: block.row,
						accountsExact: formatAmtExact(block.check.accounts_sum_eur),
						unitRowExact: formatAmtExact(block.check.printed_row_eur),
						gapExact: formatAmtExact(Math.abs(block.check.gap_eur)),
					})
				: null;
		const unreportedNote =
			block.check.unreported_count > 0
				? fill(block.check.unreported_count === 1 ? inc.unreportedAccountsOne : inc.unreportedAccountsMany, {
						count: block.check.unreported_count,
					})
				: null;
		const rowIdPrefix = block.row ?? 0;
		return {
			anchorId,
			heading,
			rows: block.accounts.map((acc) => {
				if (acc.is_other_units_summary) {
					const label =
						acc.other_unit_single_name && acc.other_unit_count === 1
							? fill(lv.interestOtherUnitOne, { unitName: acc.other_unit_single_name })
							: acc.other_unit_count && acc.other_unit_count > 1
								? fill(lv.interestOtherUnitsMany, { count: acc.other_unit_count })
								: lv.interestOtherUnitsGeneric;
					return {
						id: `${rowIdPrefix}-other-units`,
						item: "",
						label,
						labelLang: undefined,
						amountShort: formatAmtShort(acc.amount_eur),
						amountExact: formatAmtExact(acc.amount_eur),
						taxShareLabel: formatShareCell(acc.share_of_taxes),
					};
				}
				const formatted = formatApiAccountLabel(acc, locale);
				return {
					id: `${rowIdPrefix}-${acc.unit_slug}-${acc.item || "row"}`,
					item: acc.item,
					label: formatted.label,
					labelLang: formatted.labelLang,
					amountShort: formatAmtShort(acc.amount_eur),
					amountExact: formatAmtExact(acc.amount_eur),
					taxShareLabel: formatShareCell(acc.share_of_taxes),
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

	const bySlug = new Map<string, { code: string | null; name: string; pages: Set<number>; hasNullPage: boolean }>();
	for (const src of [...levies.transfers.sources, ...levies.interest.sources]) {
		const existing = bySlug.get(src.slug);
		if (existing) {
			for (const p of src.pages) existing.pages.add(p);
			if (src.has_null_page) existing.hasNullPage = true;
		} else {
			bySlug.set(src.slug, {
				code: src.code,
				name: src.name,
				pages: new Set(src.pages),
				hasNullPage: Boolean(src.has_null_page),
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
		levies.year_taxes_eur !== null && levies.year_taxes_eur > 0
			? fill(lv.intro, { taxesShort: formatAmtShort(levies.year_taxes_eur) })
			: lv.introNoTaxes;

	const provisionalSourcePlanYear = levies.provisional_source_plan_year;
	const basisNote =
		provisionalSourcePlanYear !== null
			? fill(lv.provisionalPlanNote, { sourcePlanYear: provisionalSourcePlanYear, year: fiscalYear })
			: null;
	const sourcePrefix =
		provisionalSourcePlanYear !== null
			? fill(lv.sourcePlanPrefix, { sourcePlanYear: provisionalSourcePlanYear })
			: lv.sourcePrefix;

	const interestIsWhole = levies.interest.whole_budget_included === true;
	const interestScopeNote =
		levies.interest.accounts.length === 0 || levies.interest.total_eur === null
			? null
			: interestIsWhole
				? fill(lv.interestWholeNote, { wholeExact: formatAmtExact(levies.interest.total_eur) })
				: fill(lv.interestPartialOnlyNote, { shownExact: formatAmtExact(levies.interest.total_eur) });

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
 * Resolve the display label (and optional `lang` tag) for an income-kind drill-down page
 * from an API `IncomeKind`.
 */
export function resolveIncomeKindLabel(
	kind: Pick<IncomeKind, "row" | "label" | "plain_de" | "plain_en"> | undefined,
	row: number,
	locale: Locale,
): { label: string; labelLang?: string; printedLabel?: string } {
	const printed = kind?.label;
	if (!printed) {
		return {
			label: fill(copy[locale].income.kindFallbackLabel, { row }),
			labelLang: undefined,
		};
	}
	const plain = rowPlainName(kind, locale);
	if (plain) {
		return {
			label: plain,
			labelLang: undefined,
			printedLabel: printed !== plain ? printed : undefined,
		};
	}
	return { label: printed, labelLang: locale === "de" ? undefined : "de" };
}

/**
 * Build the multi-year per-account course for an income-kind drill-down page
 * (such as `/{year}/einnahmen/steuern/`) directly from `getIncome` answers across
 * all fiscal years of the budget (no unit-table loading or re-extraction).
 */
export function prepareIncomeKindItemsCourse(params: {
	slugEn: string;
	kindRef: KindRouteRef;
	kindLabel: string;
	fiscalYear: number;
	budget: Budget;
	incomeByYear: ReadonlyMap<number, Income>;
	locale: Locale;
	/** Suppress the course-level cut-off label note when already rendered in the breakdown above. */
	suppressTruncatedLabelNote?: boolean;
}): PreparedItemsCourse {
	const {
		slugEn,
		kindRef,
		kindLabel,
		fiscalYear,
		budget,
		incomeByYear,
		locale,
		suppressTruncatedLabelNote = false,
	} = params;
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

	interface CourseAccountEntry {
		item: string;
		label: string;
		labelLang?: string;
		isUnnamed: boolean;
		isTruncatedInPlan: boolean;
		amount: number;
	}

	const formatAccounts = (list: readonly IncomeAccount[]): CourseAccountEntry[] =>
		list
			.filter((a) => !a.is_row_fallback)
			.map((a) => {
				const fmt = formatApiAccountLabel(a, locale);
				return {
					item: a.item,
					label: fmt.label,
					labelLang: fmt.labelLang,
					isUnnamed: fmt.isUnnamed,
					isTruncatedInPlan: fmt.isTruncatedInPlan,
					amount: a.amount_eur,
				};
			});

	const formatDropped = (list: readonly IncomeDroppedAccount[]): CourseAccountEntry[] =>
		list.map((a) => {
			const fmt = formatApiAccountLabel(a, locale);
			return {
				item: a.item,
				label: fmt.label,
				labelLang: fmt.labelLang,
				isUnnamed: fmt.isUnnamed,
				isTruncatedInPlan: fmt.isTruncatedInPlan,
				amount: a.original_amount_eur,
			};
		});

	const viewBasisForCourse = (view: IncomeView, fyStatus: string): ItemCourseBasis => {
		if (fyStatus === "planning" || view.column_role === "planning") return "planning";
		if (view.source_basis === "accounts" || view.column_role === "actual") return "actual";
		return "plan";
	};

	const resolveFromView = (
		view: IncomeView | null | undefined,
		fyStatus: string,
	): {
		entries: CourseAccountEntry[];
		basis: ItemCourseBasis;
		droppedSupplementNumber?: number | null;
		taxOverviewSource?: IncomeKind["tax_overview_source"];
		partialOriginalEntries?: CourseAccountEntry[];
	} | null => {
		if (!view) return null;
		const kind = findIncomeKindBySlug(view, slugEn);
		if (!kind) return null;
		const inForceEntries = formatAccounts(kind.accounts);
		if (inForceEntries.length > 0) {
			const partialOrig =
				kind.tax_overview_source && kind.dropped_original_accounts.length > 0
					? formatDropped(
							kind.all_dropped_original_accounts.length > 0
								? kind.all_dropped_original_accounts
								: kind.dropped_original_accounts,
						)
					: undefined;
			return {
				entries: inForceEntries,
				basis: viewBasisForCourse(view, fyStatus),
				droppedSupplementNumber: kind.dropped_supplement_number,
				taxOverviewSource: kind.tax_overview_source,
				partialOriginalEntries: partialOrig,
			};
		}
		if (kind.dropped_original_accounts.length > 0) {
			return {
				entries: formatDropped(kind.dropped_original_accounts),
				basis: "original",
				droppedSupplementNumber: kind.dropped_supplement_number,
			};
		}
		return null;
	};

	const recordAccountAmount = (
		entry: CourseAccountEntry,
		year: number,
		target: Map<string, Map<number, number | null>> = amountsByKey,
	) => {
		const cleanLabel = normalizePrintedLabel(entry.label);
		const key = entry.item ? `item:${entry.item}` : `lbl:${normalizeSearchText(cleanLabel)}`;
		let yearMap = target.get(key);
		if (!yearMap) {
			yearMap = new Map();
			target.set(key, yearMap);
		}
		const prev = yearMap.get(year);
		yearMap.set(year, prev === undefined || prev === null ? entry.amount : prev + entry.amount);

		const existing = itemMeta.get(key);
		const incomingHasLabel = !entry.isUnnamed && cleanLabel.length > 0;
		if (!existing) {
			itemMeta.set(key, {
				itemCode: entry.item || null,
				label: cleanLabel,
				labelLang: entry.labelLang ?? dataLang,
				isTruncatedInPlan: entry.isTruncatedInPlan,
				hasNonEmptyLabel: incomingHasLabel,
				labelYear: year,
				latestAmount: yearMap.get(year) ?? entry.amount,
				latestYear: year,
			});
			return;
		}
		const useIncomingLabel =
			(incomingHasLabel && (!existing.hasNonEmptyLabel || year >= existing.labelYear)) ||
			(!existing.hasNonEmptyLabel && year >= existing.labelYear);
		itemMeta.set(key, {
			itemCode: entry.item || existing.itemCode || null,
			label: useIncomingLabel ? cleanLabel : existing.label,
			labelLang: useIncomingLabel ? (entry.labelLang ?? dataLang) : existing.labelLang,
			isTruncatedInPlan: useIncomingLabel ? entry.isTruncatedInPlan : existing.isTruncatedInPlan,
			hasNonEmptyLabel: existing.hasNonEmptyLabel || incomingHasLabel,
			labelYear: useIncomingLabel ? year : existing.labelYear,
			latestAmount: year >= existing.latestYear ? (yearMap.get(year) ?? entry.amount) : existing.latestAmount,
			latestYear: Math.max(year, existing.latestYear),
		});
	};

	for (const fy of allFy) {
		const income = incomeByYear.get(fy.fiscal_year);
		if (!income) continue;
		const hit =
			resolveFromView(income.default, fy.status) ??
			(fy.status !== "planning" ? resolveFromView(income.planned, fy.status) : null);
		if (!hit) continue;

		if (hit.basis === "original") {
			rawYears.push({
				year: fy.fiscal_year,
				basis: hit.basis,
				isCurrentYear: fy.fiscal_year === fiscalYear,
				droppedSupplementNumber: hit.droppedSupplementNumber,
			});
			for (const acc of hit.entries) {
				recordAccountAmount(acc, fy.fiscal_year, originalAmountsByKey);
			}
			continue;
		}

		if (hit.partialOriginalEntries && hit.partialOriginalEntries.length > 0) {
			rawYears.push({
				year: fy.fiscal_year,
				basis: "original",
				isCurrentYear: false,
				droppedSupplementNumber: hit.droppedSupplementNumber,
			});
			for (const acc of hit.partialOriginalEntries) {
				recordAccountAmount(acc, fy.fiscal_year, originalAmountsByKey);
			}
		}

		rawYears.push({
			year: fy.fiscal_year,
			basis: hit.basis,
			isCurrentYear: fy.fiscal_year === fiscalYear,
			...(hit.taxOverviewSource ? { precisionEur: hit.taxOverviewSource.precision_eur } : {}),
		});

		for (const acc of hit.entries) {
			recordAccountAmount(acc, fy.fiscal_year, amountsByKey);
		}
	}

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
		csvFileName: incomeKindYearsCsvFileName(locale, kindRef),
		years: rawYears,
		series,
		includeTruncatedLabelNote: !suppressTruncatedLabelNote,
	});
}

/** Build the original single accounts table model for an income-kind page whose items were dropped by a supplement. */
export function prepareIncomeDroppedOriginalTable(params: {
	kind: IncomeKind;
	kindLabel: string;
	fiscalYear: number;
	locale: Locale;
}): DroppedOriginalItemsTableModel | null {
	const { kind, kindLabel, fiscalYear, locale } = params;
	if (kind.dropped_original_accounts.length === 0) return null;
	const t = copy[locale];
	const tp = t.topics;
	const inc = t.income;
	const showNumberCol = kind.dropped_original_accounts.some((a) => a.item.length > 0);

	const rows: DroppedOriginalItemRowView[] = kind.dropped_original_accounts.map((acc) => {
		const formatted = formatApiAccountLabel(acc, locale);
		return {
			id: `orig-${acc.unit_slug}-${acc.item || acc.row}`,
			itemCode: acc.item,
			label: formatted.label,
			labelLang: formatted.labelLang,
			amountExact: formatEuroExact(acc.original_amount_eur, locale),
		};
	});

	const isPartialTaxOverview = Boolean(kind.tax_overview_source && kind.accounts.some((acc) => !acc.is_row_fallback));
	const origSum = isPartialTaxOverview
		? null
		: sumAmounts(kind.dropped_original_accounts.map((a) => a.original_amount_eur));
	const csvHeader = [
		tp.droppedOriginalColItem,
		...(showNumberCol ? [tp.droppedOriginalColNumber] : []),
		fill(tp.droppedOriginalCsvColAmount, { year: fiscalYear }),
	];
	const csvLines = [
		csvHeader.map(escapeCsvCell).join(","),
		...kind.dropped_original_accounts.map((acc) => {
			const formattedLabel = formatApiAccountLabel(acc, locale).label;
			return [formattedLabel, ...(showNumberCol ? [acc.item] : []), String(acc.original_amount_eur)]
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
		csvFileName: incomeKindOriginalItemsCsvFileName(locale, fiscalYear, kind),
		csvLabel: inc.droppedOriginalCsvLabel,
		csvMeta: t.compare.csvMeta,
	};
}
