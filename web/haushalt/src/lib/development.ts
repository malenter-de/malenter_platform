// Pure domain helpers and view-model builder for `/entwicklung/` and
// `/en/development/` ("<Municipality> since <firstYear>"): four long series on
// one shared year axis with documented breaks, explicit gaps (never 0),
// zero baselines for amounts, separate markers for distinct sources and
// planned values, and computed sentences that never compare across a break.
// Touches no filesystem or network.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import {
	developmentCsvFileName,
	incomeKindRoute,
	incomeRoute,
	type KindRouteRef,
	statisticsRoute,
	tableCsvDataHref,
	trendRoute,
	urlHost,
} from "../i18n/routes.ts";
import type {
	AccountingSwitchConfig,
	AnnualAccounts,
	Budget,
	FinanceIndicatorSeries,
	FinanceStats,
	FinanceStatsSourceFile,
	Population,
	TaxOverview,
	TaxOverviewLine,
} from "./api/index.ts";
import { canonicalIncomeKindView, canonicalYearView, getNavigableYears } from "./budget.ts";
import { type ChartSlot, INCOME_SLOT, incomeColour, type ShadeStep, shadeForRank } from "./colours.ts";
import {
	type BreakNoteEntry,
	buildCombinedTaxRates,
	buildFinanceStatsSourceFiles,
	type ChartYTick,
	deduplicateAxisTicks,
	detectFinanceStatsCensusBreaks,
	extractSeriesBreaks,
	type FinanceStatsSourceCard,
	type FormattedStatValue,
	formatStatValue,
	mergeBreakNotes,
	type ResolvedSeriesBreak,
	type TaxRatesChartModel,
} from "./finance-stats.ts";
import { formatDate, formatEuroExact, formatEuroShort } from "./format.ts";
import { isNoAttributionLicence, resolveLicence } from "./licences.ts";
import { findKindBySlugEn, KIND_SLUG_TAXES } from "./row-blocks.ts";
import { fill } from "./text.ts";

/** Shared SVG geometry constants so every chart on `/entwicklung/` aligns every year directly below itself. */
export const SHARED_CHART_WIDTH = 620;
export const SHARED_PAD_LEFT = 118;
export const SHARED_PAD_RIGHT = 32;

export type HistorySeriesKind = "stat" | "stat-alt" | "accounts" | "overview-result" | "plan";

export interface HistoryPoint {
	year: number;
	value: number | null;
	display: string | null;
	exact: string | null;
	markAlt: string;
	isPlan?: boolean;
	isGap?: boolean;
}

export interface HistorySeries {
	id: string;
	label: string;
	unitLabel: string;
	colorSlot: ChartSlot;
	colorShade: ShadeStep;
	lineStyle: "solid" | "dashed" | "dotted";
	markerShape: "circle" | "square" | "diamond" | "triangle";
	seriesKind: HistorySeriesKind;
	/** Standalone points (e.g. planned budget year) are never connected by a line to results. */
	connectLine: boolean;
	breakYears: readonly number[];
	gapYears: readonly number[];
	points: readonly HistoryPoint[];
}

export interface HistoryBreakMarker {
	year: number;
	label: string;
	kind: string;
}

export interface HistoryGapRange {
	fromYear: number;
	toYear: number;
	label: string;
}

export interface HistoryChartPanel {
	id: string;
	title?: string;
	unitLabel: string;
	yTicks: readonly ChartYTick[];
	series: readonly HistorySeries[];
	breaks: readonly HistoryBreakMarker[];
	gapYears: readonly number[];
	gapRange?: HistoryGapRange | null;
}

export interface HistoryChartModel {
	captionTitle: string;
	description: string;
	altSentence: string;
	years: readonly number[];
	panels: readonly HistoryChartPanel[];
	breakNotes: readonly BreakNoteEntry[];
	gapNote?: string | null;
	hasPlanMarkers: boolean;
	hasAccountsSeries: boolean;
	hasGapLabels: boolean;
}

/** Cell state distinguishing a real value, a mid-series missing gap ("fehlt"), and before/after coverage ("–"). */
export type HistoryCell =
	| { state: "value"; formatted: FormattedStatValue }
	| { state: "missing" }
	| { state: "not_collected" };

export interface DebtHistoryTableRow {
	year: number;
	totalEur: HistoryCell;
	nonPublicEur: HistoryCell;
	wegweiserPerResident: HistoryCell;
	statOfficePerResident: HistoryCell;
	breakNotes: readonly string[];
}

export interface DebtHistorySection {
	heading: string;
	sentence: string;
	chart: HistoryChartModel;
	sharedYearDiffNote: string | null;
	nonPublicNote: string | null;
	colTotalLabel: string | null;
	colNonPublicLabel: string | null;
	colWegweiserLabel: string | null;
	colStatPerResLabel: string | null;
	tableTitle: string;
	tableRegionLabel: string;
	tableCaption: string;
	tableRows: readonly DebtHistoryTableRow[];
	hasAnyBreaks: boolean;
	csvHref: string;
	csvFileName: string;
}

export interface TaxHistoryTableRow {
	year: number;
	sourceLabel: string;
	sourceKind: "stat" | "accounts" | "overview-result" | "plan";
	kindLabel: string;
	values: readonly HistoryCell[];
	sharedCombined: HistoryCell;
	breakNotes: readonly string[];
}

export interface TaxHistorySection {
	heading: string;
	sentence: string;
	chart: HistoryChartModel;
	sharedYearDiffNote: string | null;
	taxColumnLabels: readonly string[];
	sharedCombinedColLabel: string | null;
	tableTitle: string;
	tableRegionLabel: string;
	tableCaption: string;
	tableRows: readonly TaxHistoryTableRow[];
	hasAnyBreaks: boolean;
	csvHref: string;
	csvFileName: string;
	incomeTaxesHref: string | null;
	incomeOverviewHref: string | null;
	incomeLinkYear: number | null;
	budgetFirstYear: number;
}

export interface TaxRatesHistorySection {
	heading: string;
	leadBreakSentence: string | null;
	sentence: string;
	chart: TaxRatesChartModel;
	tableTitle: string;
	tableRegionLabel: string;
	tableCaption: string;
	csvHref: string;
	csvFileName: string;
}

export interface DistrictStateTableRow {
	year: number;
	keyGrantsPerRes: HistoryCell;
	levyPerRes: HistoryCell;
	keyGrantsOverview: HistoryCell;
	districtLevyOverview: HistoryCell;
	tradeLevyOverview: HistoryCell;
	overviewKindLabel: string | null;
	keyGrantsAccounts: HistoryCell;
	districtLevyAccounts: HistoryCell;
	breakNotes: readonly string[];
}

export interface DistrictStateSection {
	heading: string;
	sentence: string;
	chart: HistoryChartModel;
	sharedYearDiffNote: string | null;
	hasPerResident: boolean;
	hasOverviewEur: boolean;
	hasAccountsEur: boolean;
	tableTitle: string;
	tableRegionLabel: string;
	tableCaption: string;
	tableRows: readonly DistrictStateTableRow[];
	hasAnyBreaks: boolean;
	csvHref: string;
	csvFileName: string;
	incomeLeviesHref: string | null;
	incomeLinkYear: number | null;
}

export interface WhyNotFurtherSection {
	heading: string;
	body: string;
	sinceYear: number;
	trendHref: string;
	trendLinkLabel: string;
	statsHref: string;
	statsLinkLabel: string;
}

export interface DevelopmentPageModel {
	municipality: string;
	firstYear: number;
	lastYear: number;
	yearsAsc: readonly number[];
	chartWidth: number;
	chartPadLeft: number;
	chartPadRight: number;
	sources: readonly FinanceStatsSourceCard[];
	debt: DebtHistorySection | null;
	taxes: TaxHistorySection | null;
	taxRates: TaxRatesHistorySection | null;
	districtState: DistrictStateSection | null;
	whyNotFurther: WhyNotFurtherSection;
}

export interface UnbrokenTailResult {
	from: { year: number; value: number } | null;
	to: { year: number; value: number } | null;
	breakYear: number | null;
	hasSpan: boolean;
}

/**
 * Return the contiguous unbroken tail of a numeric series strictly after its
 * latest documented break (`year >= lastBreak`). Guarantees that computed
 * prose never compares values on two sides of a break.
 */
export function computeUnbrokenTail(
	points: readonly { year: number; value: number }[],
	breakYears: readonly number[],
): UnbrokenTailResult {
	if (points.length === 0) {
		return { from: null, to: null, breakYear: null, hasSpan: false };
	}
	const sorted = [...points].sort((a, b) => a.year - b.year);
	const newestYear = sorted[sorted.length - 1].year;
	const firstYear = sorted[0].year;
	const relevantBreaks = [...new Set(breakYears)].filter((y) => y > firstYear && y <= newestYear).sort((a, b) => a - b);
	const lastBreak = relevantBreaks.length > 0 ? relevantBreaks[relevantBreaks.length - 1] : null;
	const tail = lastBreak !== null ? sorted.filter((p) => p.year >= lastBreak) : sorted;
	if (tail.length === 0) {
		return { from: null, to: sorted[sorted.length - 1], breakYear: lastBreak, hasSpan: false };
	}
	const from = tail[0];
	const to = tail[tail.length - 1];
	return {
		from,
		to,
		breakYear: lastBreak,
		hasSpan: tail.length >= 2 && from.year < to.year,
	};
}

/** Find integer years strictly between `minYear` and `maxYear` missing from `presentYears`. */
export function findMidSeriesGaps(presentYears: readonly number[]): number[] {
	if (presentYears.length < 2) return [];
	const set = new Set(presentYears);
	const minY = Math.min(...presentYears);
	const maxY = Math.max(...presentYears);
	const gaps: number[] = [];
	for (let y = minY + 1; y < maxY; y++) {
		if (!set.has(y)) gaps.push(y);
	}
	return gaps;
}

function formatSignedEuroDiff(diff: number, locale: Locale): string {
	if (diff > 0) return `+${formatEuroExact(diff, locale)}`;
	return formatEuroExact(diff, locale);
}

function seriesLabel(series: FinanceIndicatorSeries, locale: Locale): string {
	return locale === "de" ? series.label_de : series.label_en;
}

function taxOverviewLabel(line: TaxOverviewLine, locale: Locale): string {
	return locale === "de" ? line.label_de : line.label_en;
}

/**
 * Extract the closing actual EUR amount for an account selector (exact code
 * or shorter prefix such as `"411"`) from an AnnualAccounts payload.
 */
export function extractAccountClosingAmount(accounts: AnnualAccounts, accountSelector: string): number | null {
	const closingIdx = accounts.columns.findIndex(
		(col) => col.fiscal_year === accounts.fiscal_year && col.role === "actual",
	);
	if (closingIdx < 0) return null;
	const isPrefix = accountSelector.length > 0 && accountSelector.length < 7;
	let sum = 0;
	let matched = false;
	for (const row of accounts.result) {
		for (const item of row.items ?? []) {
			const matches = isPrefix ? item.item.startsWith(accountSelector) : item.item === accountSelector;
			if (!matches) continue;
			const val = closingIdx < item.amounts.length ? (item.amounts[closingIdx] ?? null) : null;
			if (val !== null) {
				if (!isPrefix) return val;
				sum += val;
				matched = true;
			}
		}
	}
	return matched ? sum : null;
}

function niceStep(rawStep: number): number {
	if (rawStep <= 0 || !Number.isFinite(rawStep)) return 1;
	const exp = Math.floor(Math.log10(rawStep));
	const base = 10 ** exp;
	const frac = rawStep / base;
	if (frac <= 1) return base;
	if (frac <= 2) return 2 * base;
	if (frac <= 2.5) return 2.5 * base;
	if (frac <= 5) return 5 * base;
	return 10 * base;
}

/** Build zero-baseline Y ticks for amount panels (EUR or EUR/resident). */
function buildZeroBaselineTicks(
	values: readonly number[],
	unit: "EUR" | "EUR_per_resident",
	locale: Locale,
): ChartYTick[] {
	const positives = values.filter((v) => Number.isFinite(v) && v > 0);
	const maxVal = positives.length > 0 ? Math.max(...positives) : 100;
	const step = niceStep(maxVal / 4);
	const top = Math.ceil(maxVal / step) * step;
	const ticks: ChartYTick[] = [];
	const count = Math.max(1, Math.round(top / step));
	for (let i = 0; i <= count; i++) {
		const val = i * step;
		const label =
			unit === "EUR"
				? val === 0
					? formatEuroExact(0, locale)
					: formatEuroShort(val, locale).replace(/[,.]0(?=\s)/, "")
				: formatEuroExact(Math.round(val), locale);
		ticks.push({ value: val, label });
	}
	return deduplicateAxisTicks(ticks);
}

function buildHistoryCell(
	year: number,
	val: number | undefined,
	unit: "EUR" | "EUR_per_resident",
	locale: Locale,
	span: { minYear: number; maxYear: number } | null,
): HistoryCell {
	if (val !== undefined) {
		return { state: "value", formatted: formatStatValue(val, unit, locale) };
	}
	if (span && year >= span.minYear && year <= span.maxYear) {
		return { state: "missing" };
	}
	return { state: "not_collected" };
}

function seriesSpan(years: readonly number[]): { minYear: number; maxYear: number } | null {
	if (years.length === 0) return null;
	return { minYear: Math.min(...years), maxYear: Math.max(...years) };
}

function escapeCsvCell(value: string): string {
	if (/[",\r\n]/.test(value)) {
		return `"${value.replaceAll('"', '""')}"`;
	}
	return value;
}

function buildCsvHref(headers: readonly string[], rows: readonly (readonly string[])[]): string {
	const lines = [headers.map(escapeCsvCell).join(","), ...rows.map((r) => r.map(escapeCsvCell).join(","))];
	return tableCsvDataHref(`\uFEFF${lines.join("\r\n")}\r\n`);
}

function extractTaxOverviewBreaks(taxOverview: TaxOverview | null, locale: Locale): ResolvedSeriesBreak[] {
	if (!taxOverview?.breaks || taxOverview.breaks.length === 0) return [];
	const dev = copy[locale].development;
	const out: ResolvedSeriesBreak[] = [];
	const seen = new Set<string>();
	for (const brk of [...taxOverview.breaks].sort((a, b) => a.fiscal_year - b.fiscal_year)) {
		const text = (locale === "de" ? brk.text_de : brk.text_en).trim();
		const key = `${brk.fiscal_year}:${brk.kind}:${text}`;
		if (seen.has(key)) continue;
		seen.add(key);
		out.push({
			year: brk.fiscal_year,
			kind: "definition",
			label: dev.breakShortLabel,
			text,
		});
	}
	return out;
}

function dedupBreakMarkers(
	breaks: readonly ResolvedSeriesBreak[],
	minYear: number,
	maxYear: number,
): HistoryBreakMarker[] {
	const byYear = new Map<number, HistoryBreakMarker>();
	for (const b of [...breaks].sort((a, b) => a.year - b.year)) {
		if (b.year <= minYear || b.year > maxYear) continue;
		if (!byYear.has(b.year)) {
			byYear.set(b.year, { year: b.year, label: b.label, kind: b.kind });
		}
	}
	return [...byYear.values()].sort((a, b) => a.year - b.year);
}

interface PrepareDevelopmentInput {
	financeStats: FinanceStats;
	population: Population | null;
	budget: Budget;
	taxOverview: TaxOverview | null;
	accountsByYear: ReadonlyMap<number, AnnualAccounts>;
	accountingSwitch: AccountingSwitchConfig | null;
	locale: Locale;
	sourceFilesByKey?: ReadonlyMap<string, readonly FinanceStatsSourceFile[]>;
	newestTaxesKind?: KindRouteRef | null;
}

/** Prepare the complete build-time view model for `/entwicklung/` and `/en/development/`. */
export function prepareDevelopmentPageModel(input: PrepareDevelopmentInput): DevelopmentPageModel {
	const {
		financeStats,
		population,
		budget,
		taxOverview,
		accountsByYear,
		accountingSwitch,
		locale,
		sourceFilesByKey,
		newestTaxesKind,
	} = input;
	const t = copy[locale];
	const dev = t.development;
	const fsCopy = t.financeStats;

	resolveLicence(financeStats.release.licence);
	const municipality = financeStats.area.name;
	const byCode = new Map(financeStats.indicators.map((ind) => [ind.code, ind]));
	const sourcesByKey = new Map(financeStats.sources.map((s) => [s.key, s]));
	const overviewByCode = new Map((taxOverview?.lines ?? []).map((line) => [line.code, line]));
	const overviewBreaks = extractTaxOverviewBreaks(taxOverview, locale);

	// 1. Collect one shared continuous year axis spanning all sources shown on the page.
	const allYears: number[] = [];
	for (const ind of financeStats.indicators) {
		for (const pt of ind.values) allYears.push(pt.fiscal_year);
	}
	for (const line of taxOverview?.lines ?? []) {
		for (const v of line.values) allYears.push(v.fiscal_year);
	}
	for (const yr of accountsByYear.keys()) allYears.push(yr);

	const budgetYears = (budget.years ?? []).map((fy) => fy.fiscal_year);
	const fallbackYear = budgetYears.length > 0 ? Math.min(...budgetYears) : 0;
	const firstYear = allYears.length > 0 ? Math.min(...allYears) : fallbackYear;
	const lastYear = allYears.length > 0 ? Math.max(...allYears) : firstYear;
	const yearsAsc: number[] = [];
	if (allYears.length > 0) {
		for (let y = firstYear; y <= lastYear; y++) yearsAsc.push(y);
	}

	// Build sources cards for `#quelle`.
	const sources: FinanceStatsSourceCard[] = financeStats.sources.map((src) => {
		const licenceInfo = resolveLicence(src.licence);
		const isCc0 = isNoAttributionLicence(src.licence);
		const licenceTemplate = isCc0 ? fsCopy.sourceCc0Note : fsCopy.sourceLicenceLabel;
		const resolvedFiles = buildFinanceStatsSourceFiles(src, sourceFilesByKey?.get(src.key), locale);
		const primaryUrl = resolvedFiles.files[0]?.url ?? src.address;
		const host = urlHost(primaryUrl);
		return {
			key: src.key,
			title: src.title,
			publisher: src.publisher,
			address: primaryUrl,
			host,
			licence: src.licence,
			licenceInfo,
			isCc0,
			linkLabel: resolvedFiles.files[0]?.label ?? fill(fsCopy.sourceLinkLabel, { title: src.title, host }),
			licenceTemplate,
			licenceNote: fill(licenceTemplate, { licence: licenceInfo.name[locale] }),
			files: resolvedFiles.files,
			filesSummary: resolvedFiles.summary,
			changeNote: fsCopy.sourceChangeNote,
		};
	});

	// Determine newest navigable year for cross-links to income pages.
	const navigableYears = getNavigableYears(budget);
	const newestNavYear = navigableYears[0] ?? null;
	const budgetFirstYear =
		budgetYears.length > 0 ? Math.min(...budgetYears) : (accountingSwitch?.doppikSinceYear ?? firstYear);
	const incomeLinkYear = newestNavYear?.fiscal_year ?? null;
	const incomeOverviewHref =
		newestNavYear !== null
			? incomeRoute(locale, newestNavYear.fiscal_year, canonicalYearView(newestNavYear, "default", "subpage"))
			: null;
	const resolvedTaxesKind: KindRouteRef | null =
		newestTaxesKind ??
		(newestNavYear !== null
			? findKindBySlugEn(accountsByYear.get(newestNavYear.fiscal_year)?.result, KIND_SLUG_TAXES, "ordinary_income")
			: null) ??
		[...accountsByYear.values()]
			.map((acc) => findKindBySlugEn(acc.result, KIND_SLUG_TAXES, "ordinary_income"))
			.find((k) => k !== null) ??
		null;
	const incomeTaxesHref =
		newestNavYear !== null && resolvedTaxesKind !== null
			? incomeKindRoute(
					locale,
					newestNavYear.fiscal_year,
					resolvedTaxesKind,
					canonicalIncomeKindView(newestNavYear, "default"),
				)
			: null;
	const incomeLeviesHref = incomeOverviewHref ? `${incomeOverviewHref}#umlagen` : null;

	// =========================================================================
	// Question 1: Debts (2009 on in EUR; per resident 2006 on)
	// =========================================================================
	const debtTotal = byCode.get("debt_core_total") ?? null;
	const debtNonPublic = byCode.get("debt_non_public_total") ?? null;
	const debtWegweiser = byCode.get("wegweiser_debt_core_per_resident") ?? null;
	const debtStatPerRes = byCode.get("debt_core_per_resident") ?? null;

	let debtSection: DebtHistorySection | null = null;
	if (debtTotal || debtWegweiser || debtStatPerRes) {
		const totalMap = new Map((debtTotal?.values ?? []).map((v) => [v.fiscal_year, v.value]));
		const nonPublicMap = new Map((debtNonPublic?.values ?? []).map((v) => [v.fiscal_year, v.value]));
		const wegMap = new Map((debtWegweiser?.values ?? []).map((v) => [v.fiscal_year, v.value]));
		const statPerResMap = new Map((debtStatPerRes?.values ?? []).map((v) => [v.fiscal_year, v.value]));

		const totalSpan = seriesSpan([...totalMap.keys()]);
		const nonPublicSpan = seriesSpan([...nonPublicMap.keys()]);
		const wegSpan = seriesSpan([...wegMap.keys()]);
		const statPerResSpan = seriesSpan([...statPerResMap.keys()]);

		const totalGaps = findMidSeriesGaps([...totalMap.keys()]);
		const statPerResGaps = findMidSeriesGaps([...statPerResMap.keys()]);

		const totalBreaks = extractSeriesBreaks(debtTotal, locale);
		const nonPublicBreaks = extractSeriesBreaks(debtNonPublic, locale);
		const wegBreaks =
			extractSeriesBreaks(debtWegweiser, locale).length > 0
				? extractSeriesBreaks(debtWegweiser, locale)
				: debtWegweiser
					? detectFinanceStatsCensusBreaks(
							debtWegweiser.values.map((v) => v.fiscal_year),
							debtWegweiser.unit,
							population,
							locale,
							debtWegweiser.source_wording,
						).map((m) => ({ year: m.year, kind: "population_basis" as const, label: m.label, text: m.label }))
					: [];
		const statPerResBreaks = extractSeriesBreaks(debtStatPerRes, locale);

		const allDebtBreakNotes = mergeBreakNotes([totalBreaks, nonPublicBreaks, wegBreaks, statPerResBreaks]);
		const debtBreaksByYear = new Map<number, string[]>();
		for (const bn of allDebtBreakNotes) {
			const list = debtBreaksByYear.get(bn.year) ?? [];
			list.push(bn.text);
			debtBreaksByYear.set(bn.year, list);
		}

		// Director 1: draw only ONE per-resident series — whichever reaches furthest back in the data (no source name in code).
		const perResCandidates = [
			debtWegweiser && wegMap.size > 0
				? { series: debtWegweiser, map: wegMap, breaks: wegBreaks, gaps: [] as number[] }
				: null,
			debtStatPerRes && statPerResMap.size > 0
				? { series: debtStatPerRes, map: statPerResMap, breaks: statPerResBreaks, gaps: statPerResGaps }
				: null,
		].filter((c): c is NonNullable<typeof c> => c !== null);
		perResCandidates.sort((a, b) => Math.min(...a.map.keys()) - Math.min(...b.map.keys()));
		const drawnPerRes = perResCandidates[0] ?? null;

		// Chart break notes cover ONLY drawn panels and carry ONE note per year.
		const drawnDebtBreakNotesRaw = mergeBreakNotes([totalBreaks, drawnPerRes?.breaks ?? []]);
		const seenDebtChartBreakYear = new Set<number>();
		const drawnDebtBreakNotes = drawnDebtBreakNotesRaw.filter((bn) => {
			if (seenDebtChartBreakYear.has(bn.year)) return false;
			seenDebtChartBreakYear.add(bn.year);
			return true;
		});

		const panels: HistoryChartPanel[] = [];
		if (debtTotal && totalMap.size > 0) {
			const totalLabel = seriesLabel(debtTotal, locale);
			const totalUnit = fsCopy.units.EUR;
			const gapSet = new Set(totalGaps);
			panels.push({
				id: "debt-eur",
				title: dev.q1PanelTotal,
				unitLabel: totalUnit,
				yTicks: buildZeroBaselineTicks([...totalMap.values()], "EUR", locale),
				breaks: dedupBreakMarkers(totalBreaks, firstYear, lastYear),
				gapYears: totalGaps,
				series: [
					{
						id: debtTotal.code,
						label: totalLabel,
						unitLabel: totalUnit,
						colorSlot: "neutral",
						colorShade: shadeForRank(0),
						lineStyle: "solid",
						markerShape: "circle",
						seriesKind: "stat",
						connectLine: true,
						breakYears: [...new Set(totalBreaks.map((b) => b.year))],
						gapYears: totalGaps,
						points: yearsAsc.map((year) => {
							const val = totalMap.get(year);
							if (val !== undefined) {
								const fmt = formatStatValue(val, "EUR", locale, { shortEur: true });
								return {
									year,
									value: val,
									display: fmt.display,
									exact: fmt.exact,
									markAlt: `${totalLabel}, ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
								};
							}
							const isGap = gapSet.has(year);
							return {
								year,
								value: null,
								display: null,
								exact: null,
								isGap,
								markAlt: isGap
									? `${totalLabel}, ${fill(dev.missingYearAlt, { year })}`
									: `${totalLabel}, ${fill(fsCopy.slotMissingAlt, { year })}`,
							};
						}),
					},
				],
			});
		}

		const perResSeries: HistorySeries[] = [];
		const perResValues: number[] = [];
		if (drawnPerRes) {
			const pLabel = seriesLabel(drawnPerRes.series, locale);
			const pUnit = fsCopy.units.EUR_per_resident;
			const gapSet = new Set(drawnPerRes.gaps);
			for (const v of drawnPerRes.map.values()) perResValues.push(v);
			perResSeries.push({
				id: drawnPerRes.series.code,
				label: dev.q1PanelPerResident,
				unitLabel: pUnit,
				colorSlot: "neutral",
				colorShade: shadeForRank(0),
				lineStyle: "solid",
				markerShape: "circle",
				seriesKind: "stat",
				connectLine: true,
				breakYears: [...new Set(drawnPerRes.breaks.map((b) => b.year))],
				gapYears: drawnPerRes.gaps,
				points: yearsAsc.map((year) => {
					const val = drawnPerRes.map.get(year);
					if (val !== undefined) {
						const fmt = formatStatValue(val, "EUR_per_resident", locale);
						return {
							year,
							value: val,
							display: fmt.display,
							exact: fmt.exact,
							markAlt: `${pLabel}, ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
						};
					}
					const isGap = gapSet.has(year);
					return {
						year,
						value: null,
						display: null,
						exact: null,
						isGap,
						markAlt: isGap
							? `${pLabel}, ${fill(dev.missingYearAlt, { year })}`
							: `${pLabel}, ${fill(fsCopy.slotMissingAlt, { year })}`,
					};
				}),
			});
		}
		if (perResSeries.length > 0 && drawnPerRes) {
			panels.push({
				id: "debt-per-resident",
				title: dev.q1PanelPerResident,
				unitLabel: fsCopy.units.EUR_per_resident,
				yTicks: buildZeroBaselineTicks(perResValues, "EUR_per_resident", locale),
				breaks: dedupBreakMarkers(drawnPerRes.breaks, firstYear, lastYear),
				gapYears: drawnPerRes.gaps,
				series: perResSeries,
			});
		}

		// Shared-year difference between Wegweiser and Statistical Office per-resident debt.
		let sharedYearDiffNote: string | null = null;
		if (debtWegweiser && debtStatPerRes) {
			const sharedYears = [...wegMap.keys()].filter((y) => statPerResMap.has(y)).sort((a, b) => b - a);
			if (sharedYears.length > 0) {
				const yr = sharedYears[0];
				const wv = wegMap.get(yr);
				const sv = statPerResMap.get(yr);
				if (wv !== undefined && sv !== undefined) {
					const wFmt = formatStatValue(wv, "EUR_per_resident", locale);
					const sFmt = formatStatValue(sv, "EUR_per_resident", locale);
					const diffFmt = formatStatValue(Math.abs(wv - sv), "EUR_per_resident", locale);
					const pubA = sourcesByKey.get(debtWegweiser.source_key)?.publisher ?? debtWegweiser.source_key;
					const pubB = sourcesByKey.get(debtStatPerRes.source_key)?.publisher ?? debtStatPerRes.source_key;
					sharedYearDiffNote = fill(dev.q1SharedYearDiff, {
						year: yr,
						seriesA: pubA,
						valA: wFmt.exact,
						seriesB: pubB,
						valB: sFmt.exact,
						diff: diffFmt.exact,
					});
				}
			}
		}

		// Non-public-only years (e.g. 2021).
		const npOnlyYears = [...nonPublicMap.keys()].filter((y) => !totalMap.has(y)).sort((a, b) => a - b);
		const nonPublicNote =
			npOnlyYears.length > 0
				? fill(dev.q1NonPublicNote, {
						years: npOnlyYears.join(", "),
						details: npOnlyYears.map((y) => `${y}: ${formatEuroShort(nonPublicMap.get(y) ?? 0, locale)}`).join(", "),
					})
				: null;

		// Computed sentence strictly within unbroken tail after last break (NEVER across a break).
		// Director 7: at most 2 sentences, at most 3 amounts, newest year first, calm resident tone.
		const primaryForSentence = debtTotal && totalMap.size > 0 ? debtTotal : (drawnPerRes?.series ?? null);
		const primaryBreaks = primaryForSentence === debtTotal ? totalBreaks : (drawnPerRes?.breaks ?? []);
		const primaryUnit = primaryForSentence?.unit === "EUR" ? "EUR" : "EUR_per_resident";
		const tail = primaryForSentence
			? computeUnbrokenTail(
					primaryForSentence.values.map((v) => ({ year: v.fiscal_year, value: v.value })),
					primaryBreaks.map((b) => b.year),
				)
			: { from: null, to: null, breakYear: null, hasSpan: false };

		const perResAtToYear =
			tail.to && primaryForSentence === debtTotal && drawnPerRes ? drawnPerRes.map.get(tail.to.year) : undefined;
		const perResDisplay =
			perResAtToYear !== undefined ? formatStatValue(perResAtToYear, "EUR_per_resident", locale).display : null;

		let sentence = "";
		if (tail.from && tail.to && tail.hasSpan) {
			const fromAmt = formatStatValue(tail.from.value, primaryUnit, locale, {
				shortEur: primaryUnit === "EUR",
			}).display;
			const toAmt = formatStatValue(tail.to.value, primaryUnit, locale, { shortEur: primaryUnit === "EUR" }).display;
			sentence = perResDisplay
				? fill(dev.q1SentenceWithPerRes, {
						municipality,
						toYear: tail.to.year,
						toAmount: toAmt,
						perResAmount: perResDisplay,
						fromYear: tail.from.year,
						fromAmount: fromAmt,
					})
				: fill(dev.q1SentenceSpanOnly, {
						municipality,
						toYear: tail.to.year,
						toAmount: toAmt,
						fromYear: tail.from.year,
						fromAmount: fromAmt,
					});
		} else if (tail.to) {
			const toAmt = formatStatValue(tail.to.value, primaryUnit, locale, { shortEur: primaryUnit === "EUR" }).display;
			sentence = perResDisplay
				? fill(dev.q1SentenceLatestWithPerRes, {
						municipality,
						toYear: tail.to.year,
						toAmount: toAmt,
						perResAmount: perResDisplay,
					})
				: fill(dev.q1SentenceLatestOnly, { municipality, toYear: tail.to.year, toAmount: toAmt });
		}

		// Table + CSV spanning only years with any debt data.
		const debtYearsAll = [...totalMap.keys(), ...nonPublicMap.keys(), ...wegMap.keys(), ...statPerResMap.keys()];
		const debtMin = Math.min(...debtYearsAll);
		const debtMax = Math.max(...debtYearsAll);
		const debtYearsAsc: number[] = [];
		for (let y = debtMin; y <= debtMax; y++) debtYearsAsc.push(y);

		const tableRows: DebtHistoryTableRow[] = debtYearsAsc.map((year) => ({
			year,
			totalEur: buildHistoryCell(year, totalMap.get(year), "EUR", locale, totalSpan),
			nonPublicEur: buildHistoryCell(year, nonPublicMap.get(year), "EUR", locale, nonPublicSpan),
			wegweiserPerResident: buildHistoryCell(year, wegMap.get(year), "EUR_per_resident", locale, wegSpan),
			statOfficePerResident: buildHistoryCell(
				year,
				statPerResMap.get(year),
				"EUR_per_resident",
				locale,
				statPerResSpan,
			),
			breakNotes: debtBreaksByYear.get(year) ?? [],
		}));

		const hasAnyBreaks = allDebtBreakNotes.length > 0;
		const csvHeaders = [dev.colYear];
		if (debtTotal) csvHeaders.push(`${seriesLabel(debtTotal, locale)} (${fsCopy.units.EUR})`);
		if (debtNonPublic) csvHeaders.push(`${seriesLabel(debtNonPublic, locale)} (${fsCopy.units.EUR})`);
		if (debtWegweiser) {
			const pub = sourcesByKey.get(debtWegweiser.source_key)?.publisher ?? debtWegweiser.source_key;
			csvHeaders.push(`${seriesLabel(debtWegweiser, locale)} (${pub}, ${fsCopy.units.EUR_per_resident})`);
		}
		if (debtStatPerRes) {
			const pub = sourcesByKey.get(debtStatPerRes.source_key)?.publisher ?? debtStatPerRes.source_key;
			csvHeaders.push(`${seriesLabel(debtStatPerRes, locale)} (${pub}, ${fsCopy.units.EUR_per_resident})`);
		}
		if (hasAnyBreaks) csvHeaders.push(dev.colBreak);

		const csvRows = debtYearsAsc.map((year) => {
			const row = [String(year)];
			if (debtTotal) row.push(totalMap.has(year) ? String(totalMap.get(year)) : "");
			if (debtNonPublic) row.push(nonPublicMap.has(year) ? String(nonPublicMap.get(year)) : "");
			if (debtWegweiser) row.push(wegMap.has(year) ? String(wegMap.get(year)) : "");
			if (debtStatPerRes) row.push(statPerResMap.has(year) ? String(statPerResMap.get(year)) : "");
			if (hasAnyBreaks) row.push((debtBreaksByYear.get(year) ?? []).join(" | "));
			return row;
		});

		debtSection = {
			heading: dev.q1Heading,
			sentence,
			chart: {
				captionTitle: fill(dev.q1ChartTitle, { firstYear: debtMin, lastYear: debtMax }),
				description: sentence,
				altSentence: sentence,
				years: yearsAsc,
				panels,
				breakNotes: drawnDebtBreakNotes,
				hasPlanMarkers: false,
				hasAccountsSeries: false,
				hasGapLabels: totalGaps.length > 0 || (drawnPerRes?.gaps.length ?? 0) > 0,
			},
			sharedYearDiffNote,
			nonPublicNote,
			colTotalLabel: debtTotal ? seriesLabel(debtTotal, locale) : null,
			colNonPublicLabel: debtNonPublic ? seriesLabel(debtNonPublic, locale) : null,
			colWegweiserLabel: debtWegweiser
				? `${seriesLabel(debtWegweiser, locale)} (${sourcesByKey.get(debtWegweiser.source_key)?.publisher ?? ""})`
				: null,
			colStatPerResLabel: debtStatPerRes
				? `${seriesLabel(debtStatPerRes, locale)} (${sourcesByKey.get(debtStatPerRes.source_key)?.publisher ?? ""})`
				: null,
			tableTitle: dev.q1TableTitle,
			tableRegionLabel: dev.q1TableRegion,
			tableCaption: dev.q1TableCaption,
			tableRows,
			hasAnyBreaks,
			csvHref: buildCsvHref(csvHeaders, csvRows),
			csvFileName: developmentCsvFileName(locale, "debt"),
		};
	}

	// =========================================================================
	// Question 2: Taxes (2004 on: property tax B, trade tax, income & turnover)
	// =========================================================================
	interface TaxSpec {
		id: string;
		statCode: string;
		overviewCode: string;
		fallbackKey: "propertyTaxB" | "tradeTax" | "incomeTax" | "turnoverTax";
		shadeRank: number;
		lineStyle: "solid" | "dashed" | "dotted";
		markerShape: "circle" | "square" | "diamond" | "triangle";
	}
	const TAX_SPECS: readonly TaxSpec[] = [
		{
			id: "property_tax_b",
			statCode: "property_tax_b_revenue",
			overviewCode: "grundsteuer_b",
			fallbackKey: "propertyTaxB",
			shadeRank: 0,
			lineStyle: "solid",
			markerShape: "circle",
		},
		{
			id: "trade_tax",
			statCode: "trade_tax_revenue",
			overviewCode: "gewerbesteuer",
			fallbackKey: "tradeTax",
			shadeRank: 2,
			lineStyle: "dashed",
			markerShape: "square",
		},
		{
			id: "income_tax",
			statCode: "income_tax_share",
			overviewCode: "einkommensteuer_anteil",
			fallbackKey: "incomeTax",
			shadeRank: 4,
			lineStyle: "solid",
			markerShape: "diamond",
		},
		{
			id: "turnover_tax",
			statCode: "turnover_tax_share",
			overviewCode: "umsatzsteuer_anteil",
			fallbackKey: "turnoverTax",
			shadeRank: 1,
			lineStyle: "dotted",
			markerShape: "triangle",
		},
	];

	const sharedTaxesSeries = byCode.get("shared_taxes_share") ?? null;
	const resolvedTaxSpecs = TAX_SPECS.map((spec) => {
		const statSeries = byCode.get(spec.statCode) ?? null;
		const ovLine = overviewByCode.get(spec.overviewCode) ?? null;
		const accountSelector = ovLine?.account ?? null;
		const statMap = new Map((statSeries?.values ?? []).map((v) => [v.fiscal_year, v.value]));
		const accMap = new Map<number, number>();
		if (accountSelector) {
			for (const [yr, acc] of accountsByYear.entries()) {
				const val = extractAccountClosingAmount(acc, accountSelector);
				if (val !== null) accMap.set(yr, val);
			}
		}
		const ovResultMap = new Map<number, number>();
		const ovPlanMap = new Map<number, number>();
		for (const v of ovLine?.values ?? []) {
			if (v.kind === "plan") ovPlanMap.set(v.fiscal_year, v.amount_eur);
			else ovResultMap.set(v.fiscal_year, v.amount_eur);
		}
		const label = statSeries
			? seriesLabel(statSeries, locale)
			: ovLine
				? taxOverviewLabel(ovLine, locale)
				: dev.fallbackLabels[spec.fallbackKey];
		return { spec, statSeries, ovLine, statMap, accMap, ovResultMap, ovPlanMap, label };
	});

	const hasAnyTaxEurData = resolvedTaxSpecs.some(
		(r) => r.statMap.size > 0 || r.accMap.size > 0 || r.ovResultMap.size > 0 || r.ovPlanMap.size > 0,
	);

	let taxesSection: TaxHistorySection | null = null;
	if (hasAnyTaxEurData) {
		const taxSeriesList: HistorySeries[] = [];
		const allTaxEurVals: number[] = [];
		// L2: chart break lists carry ONLY breaks of plotted series (overview 2019 break stays in the table/CSV only).
		const taxChartBreakLists: ResolvedSeriesBreak[][] = [];
		const taxTableBreakLists: ResolvedSeriesBreak[][] = [];
		if (overviewBreaks.length > 0 && resolvedTaxSpecs.some((r) => r.ovResultMap.size > 0 || r.ovPlanMap.size > 0)) {
			taxTableBreakLists.push(overviewBreaks);
		}

		// Director 2: annual accounts are plotted ONLY from the last shared year with state statistics onward.
		const sharedTaxYears: number[] = [];
		for (const item of resolvedTaxSpecs) {
			for (const yr of item.statMap.keys()) {
				if (item.accMap.has(yr)) sharedTaxYears.push(yr);
			}
		}
		const lastSharedTaxYear = sharedTaxYears.length > 0 ? Math.max(...sharedTaxYears) : null;

		const firstSplitYear = (() => {
			const splitYears: number[] = [];
			for (const r of resolvedTaxSpecs) {
				if (r.spec.id === "income_tax" || r.spec.id === "turnover_tax") {
					for (const yr of r.statMap.keys()) splitYears.push(yr);
				}
			}
			return splitYears.length > 0 ? Math.min(...splitYears) : null;
		})();

		const sharedPreSplitMap = new Map<number, number>();
		if (sharedTaxesSeries) {
			for (const pt of sharedTaxesSeries.values) {
				if (firstSplitYear === null || pt.fiscal_year < firstSplitYear) {
					sharedPreSplitMap.set(pt.fiscal_year, pt.value);
				}
			}
		}
		const sharedPreSplitFirstYear = sharedPreSplitMap.size > 0 ? Math.min(...sharedPreSplitMap.keys()) : null;
		const sharedPreSplitLastYear = sharedPreSplitMap.size > 0 ? Math.max(...sharedPreSplitMap.keys()) : null;
		const sharedCombinedLabel =
			sharedPreSplitLastYear !== null ? fill(dev.q2SharedTaxesLabel, { year: sharedPreSplitLastYear }) : null;
		const preSplitGapRange: HistoryGapRange | null =
			sharedPreSplitFirstYear !== null && sharedPreSplitLastYear !== null && firstSplitYear !== null
				? { fromYear: sharedPreSplitFirstYear, toYear: sharedPreSplitLastYear, label: dev.q2PreSplitGapWord }
				: null;
		const preSplitGapNote =
			preSplitGapRange !== null && firstSplitYear !== null
				? fill(dev.q2PreSplitGapNote, {
						fromYear: preSplitGapRange.fromYear,
						toYear: preSplitGapRange.toYear,
						splitYear: firstSplitYear,
					})
				: null;

		let hasAccountsSeries = false;
		let hasPlanMarkers = false;

		for (const item of resolvedTaxSpecs) {
			const statBreaks = extractSeriesBreaks(item.statSeries, locale);
			if (statBreaks.length > 0) {
				taxChartBreakLists.push(statBreaks);
				taxTableBreakLists.push(statBreaks);
			}
			const shortTaxName = dev.fallbackLabels[item.spec.fallbackKey];
			const color = incomeColour(item.spec.shadeRank);
			const shade = color.shade ?? shadeForRank(item.spec.shadeRank);

			// 1. State statistics series (solid + filled).
			if (item.statMap.size > 0) {
				for (const v of item.statMap.values()) allTaxEurVals.push(v);
				const gaps = findMidSeriesGaps([...item.statMap.keys()]);
				const gapSet = new Set(gaps);
				taxSeriesList.push({
					id: `${item.spec.id}-stat`,
					label: shortTaxName,
					unitLabel: fsCopy.units.EUR,
					colorSlot: color.slot,
					colorShade: shade,
					lineStyle: item.spec.lineStyle,
					markerShape: item.spec.markerShape,
					seriesKind: "stat",
					connectLine: true,
					breakYears: [...new Set(statBreaks.map((b) => b.year))],
					gapYears: gaps,
					points: yearsAsc.map((year) => {
						const val = item.statMap.get(year);
						if (val !== undefined) {
							const fmt = formatStatValue(val, "EUR", locale, { shortEur: true });
							return {
								year,
								value: val,
								display: fmt.display,
								exact: fmt.exact,
								markAlt: `${shortTaxName} (${dev.kindStat}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						const isGap = gapSet.has(year);
						return {
							year,
							value: null,
							display: null,
							exact: null,
							isGap,
							markAlt: isGap
								? `${shortTaxName}, ${fill(dev.missingYearAlt, { year })}`
								: `${shortTaxName}, ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}

			// 2. Annual accounts continuation (ONLY from lastSharedTaxYear onward so overlapping years are not drawn twice).
			const accTailYears = [...item.accMap.keys()].filter(
				(yr) => lastSharedTaxYear === null || yr >= lastSharedTaxYear,
			);
			if (accTailYears.length > 0) {
				const accTailSet = new Set(accTailYears);
				hasAccountsSeries = true;
				for (const yr of accTailYears) {
					const v = item.accMap.get(yr);
					if (v !== undefined) allTaxEurVals.push(v);
				}
				taxSeriesList.push({
					id: `${item.spec.id}-accounts`,
					label: `${shortTaxName} (${dev.kindAccounts})`,
					unitLabel: fsCopy.units.EUR,
					colorSlot: "neutral",
					colorShade: shadeForRank(item.spec.shadeRank),
					lineStyle: "dashed",
					markerShape: item.spec.markerShape,
					seriesKind: "accounts",
					connectLine: true,
					breakYears: [],
					gapYears: [],
					points: yearsAsc.map((year) => {
						const val = accTailSet.has(year) ? item.accMap.get(year) : undefined;
						if (val !== undefined) {
							const fmt = formatStatValue(val, "EUR", locale, { shortEur: true });
							return {
								year,
								value: val,
								display: fmt.display,
								exact: fmt.exact,
								markAlt: `${shortTaxName} (${dev.kindAccounts}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${shortTaxName} (${dev.kindAccounts}), ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}

			// 3. Planned values from tax-overview.json (standalone outline mark, NEVER joined to results).
			if (item.ovPlanMap.size > 0) {
				hasPlanMarkers = true;
				for (const v of item.ovPlanMap.values()) allTaxEurVals.push(v);
				taxSeriesList.push({
					id: `${item.spec.id}-plan`,
					label: `${shortTaxName} (${dev.kindPlan})`,
					unitLabel: fsCopy.units.EUR,
					colorSlot: color.slot,
					colorShade: shade,
					lineStyle: "dotted",
					markerShape: item.spec.markerShape,
					seriesKind: "plan",
					connectLine: false,
					breakYears: [],
					gapYears: [],
					points: yearsAsc.map((year) => {
						const val = item.ovPlanMap.get(year);
						if (val !== undefined) {
							const fmt = formatStatValue(val, "EUR", locale, { shortEur: true });
							return {
								year,
								value: val,
								display: fmt.display,
								exact: fmt.exact,
								isPlan: true,
								markAlt: `${shortTaxName} (${dev.kindPlan}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${shortTaxName} (${dev.kindPlan}), ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}
		}

		const taxChartBreakNotes = mergeBreakNotes(taxChartBreakLists);
		const taxBreakNotes = mergeBreakNotes(taxTableBreakLists);
		const taxBreaksByYear = new Map<number, string[]>();
		for (const bn of taxBreakNotes) {
			const arr = taxBreaksByYear.get(bn.year) ?? [];
			arr.push(bn.text);
			taxBreaksByYear.set(bn.year, arr);
		}

		// Shared-year difference between state statistics and annual accounts (one short sentence inside table fold,
		// naming the computed difference per series — never hand-written prose).
		let sharedYearDiffNote: string | null = null;
		const overlapCandidates = new Set<number>();
		for (const item of resolvedTaxSpecs) {
			for (const yr of item.statMap.keys()) {
				if (item.accMap.has(yr)) overlapCandidates.add(yr);
			}
		}
		if (overlapCandidates.size > 0) {
			const sharedYear = Math.max(...overlapCandidates);
			const parts: string[] = [];
			for (const item of resolvedTaxSpecs) {
				const statVal = item.statMap.get(sharedYear);
				const accVal = item.accMap.get(sharedYear);
				if (statVal !== undefined && accVal !== undefined) {
					parts.push(`${dev.fallbackLabels[item.spec.fallbackKey]} ${formatSignedEuroDiff(accVal - statVal, locale)}`);
				}
			}
			if (parts.length > 0) {
				sharedYearDiffNote = fill(dev.q2SharedYearDiffShort, { year: sharedYear, details: parts.join(", ") });
			}
		}

		// Computed sentence (Director 7: newest actual year first, <= 2 sentences, <= 3 amounts, short everyday names).
		const allStatYears = resolvedTaxSpecs.flatMap((r) => [...r.statMap.keys()]);
		const newestStatYear = allStatYears.length > 0 ? Math.max(...allStatYears) : null;
		const allAccYears = resolvedTaxSpecs.flatMap((r) => [...r.accMap.keys()]);
		const newestAccYear = allAccYears.length > 0 ? Math.max(...allAccYears) : null;
		const allPlanYears = resolvedTaxSpecs.flatMap((r) => [...r.ovPlanMap.keys()]);
		const newestPlanYear = allPlanYears.length > 0 ? Math.max(...allPlanYears) : null;

		const rankedFromAcc =
			newestAccYear !== null
				? resolvedTaxSpecs
						.map((r) => ({ label: dev.fallbackLabels[r.spec.fallbackKey], val: r.accMap.get(newestAccYear) ?? null }))
						.filter((e): e is { label: string; val: number } => e.val !== null)
						.sort((a, b) => b.val - a.val)
				: [];
		const rankedFromStat =
			newestStatYear !== null
				? resolvedTaxSpecs
						.map((r) => ({ label: dev.fallbackLabels[r.spec.fallbackKey], val: r.statMap.get(newestStatYear) ?? null }))
						.filter((e): e is { label: string; val: number } => e.val !== null)
						.sort((a, b) => b.val - a.val)
				: [];
		const useAccForSentence =
			newestAccYear !== null &&
			rankedFromAcc.length >= 3 &&
			(newestStatYear === null || newestAccYear >= newestStatYear);
		const sentenceYear = useAccForSentence ? newestAccYear : newestStatYear;
		const sentenceRanked = useAccForSentence ? rankedFromAcc : rankedFromStat;

		let sentence = "";
		if (sentenceYear !== null && sentenceRanked.length >= 3) {
			sentence = fill(dev.q2SentenceCombined, {
				year: sentenceYear,
				topLabel: sentenceRanked[0].label,
				topAmount: formatEuroShort(sentenceRanked[0].val, locale),
				secondLabel: sentenceRanked[1].label,
				secondAmount: formatEuroShort(sentenceRanked[1].val, locale),
				thirdLabel: sentenceRanked[2].label,
				thirdAmount: formatEuroShort(sentenceRanked[2].val, locale),
			});
			if (newestPlanYear !== null && newestPlanYear > sentenceYear) {
				sentence += fill(dev.q2SentencePlanHint, { planYear: newestPlanYear });
			}
		}
		sentence = sentence.trim();

		// Build per-source table rows (keeps every source explicitly separated, never merged).
		const taxAllYears = [
			...allStatYears,
			...allAccYears,
			...allPlanYears,
			...resolvedTaxSpecs.flatMap((r) => [...r.ovResultMap.keys()]),
			...sharedPreSplitMap.keys(),
		];
		const taxMin = Math.min(...taxAllYears);
		const taxMax = Math.max(...taxAllYears);
		const statSourcePub = resolvedTaxSpecs.find((r) => r.statSeries)?.statSeries?.source_key
			? (sourcesByKey.get(resolvedTaxSpecs.find((r) => r.statSeries)?.statSeries?.source_key ?? "")?.publisher ??
				dev.statSourceLegend)
			: dev.statSourceLegend;

		const tableRows: TaxHistoryTableRow[] = [];
		const csvRows: string[][] = [];
		const hasAnyBreaks = taxBreakNotes.length > 0;
		const hasSharedCol = sharedPreSplitMap.size > 0 && sharedCombinedLabel !== null;

		const taxYearsAsc: number[] = [];
		for (let y = taxMin; y <= taxMax; y++) taxYearsAsc.push(y);

		for (const yr of taxYearsAsc) {
			const yearBreaks = taxBreaksByYear.get(yr) ?? [];

			// Row A: State statistics
			const hasStatInYear = resolvedTaxSpecs.some((r) => r.statMap.has(yr)) || sharedPreSplitMap.has(yr);
			if (hasStatInYear) {
				const vals: HistoryCell[] = resolvedTaxSpecs.map((r) =>
					buildHistoryCell(yr, r.statMap.get(yr), "EUR", locale, seriesSpan([...r.statMap.keys()])),
				);
				const sharedCell = buildHistoryCell(
					yr,
					sharedPreSplitMap.get(yr),
					"EUR",
					locale,
					seriesSpan([...sharedPreSplitMap.keys()]),
				);
				tableRows.push({
					year: yr,
					sourceLabel: statSourcePub,
					sourceKind: "stat",
					kindLabel: dev.kindStat,
					values: vals,
					sharedCombined: sharedCell,
					breakNotes: [],
				});
				const csvRow = [
					String(yr),
					statSourcePub,
					dev.kindStat,
					...resolvedTaxSpecs.map((r) => (r.statMap.has(yr) ? String(r.statMap.get(yr)) : "")),
				];
				if (hasSharedCol) csvRow.push(sharedPreSplitMap.has(yr) ? String(sharedPreSplitMap.get(yr)) : "");
				if (hasAnyBreaks) csvRow.push("");
				csvRows.push(csvRow);
			}

			// Row B: Annual accounts (exact)
			if (resolvedTaxSpecs.some((r) => r.accMap.has(yr))) {
				const vals: HistoryCell[] = resolvedTaxSpecs.map((r) =>
					buildHistoryCell(yr, r.accMap.get(yr), "EUR", locale, seriesSpan([...r.accMap.keys()])),
				);
				tableRows.push({
					year: yr,
					sourceLabel: dev.kindAccounts,
					sourceKind: "accounts",
					kindLabel: dev.kindAccounts,
					values: vals,
					sharedCombined: { state: "not_collected" },
					breakNotes: [],
				});
				const csvRow = [
					String(yr),
					dev.kindAccounts,
					dev.kindAccounts,
					...resolvedTaxSpecs.map((r) => (r.accMap.has(yr) ? String(r.accMap.get(yr)) : "")),
				];
				if (hasSharedCol) csvRow.push("");
				if (hasAnyBreaks) csvRow.push("");
				csvRows.push(csvRow);
			}

			// Row C: Tax overview result (2016–2025, 1,000 EUR precision, with 2019 break)
			if (resolvedTaxSpecs.some((r) => r.ovResultMap.has(yr))) {
				const vals: HistoryCell[] = resolvedTaxSpecs.map((r) =>
					buildHistoryCell(yr, r.ovResultMap.get(yr), "EUR", locale, seriesSpan([...r.ovResultMap.keys()])),
				);
				tableRows.push({
					year: yr,
					sourceLabel: dev.overviewResultLegend,
					sourceKind: "overview-result",
					kindLabel: dev.kindResult,
					values: vals,
					sharedCombined: { state: "not_collected" },
					breakNotes: yearBreaks,
				});
				const csvRow = [
					String(yr),
					dev.overviewResultLegend,
					dev.kindResult,
					...resolvedTaxSpecs.map((r) => (r.ovResultMap.has(yr) ? String(r.ovResultMap.get(yr)) : "")),
				];
				if (hasSharedCol) csvRow.push("");
				if (hasAnyBreaks) csvRow.push(yearBreaks.join(" | "));
				csvRows.push(csvRow);
			}

			// Row D: Tax overview plan (e.g. 2026, separately marked)
			if (resolvedTaxSpecs.some((r) => r.ovPlanMap.has(yr))) {
				const vals: HistoryCell[] = resolvedTaxSpecs.map((r) =>
					buildHistoryCell(yr, r.ovPlanMap.get(yr), "EUR", locale, seriesSpan([...r.ovPlanMap.keys()])),
				);
				tableRows.push({
					year: yr,
					sourceLabel: dev.overviewPlanLegend,
					sourceKind: "plan",
					kindLabel: dev.kindPlan,
					values: vals,
					sharedCombined: { state: "not_collected" },
					breakNotes: [],
				});
				const csvRow = [
					String(yr),
					dev.overviewPlanLegend,
					dev.kindPlan,
					...resolvedTaxSpecs.map((r) => (r.ovPlanMap.has(yr) ? String(r.ovPlanMap.get(yr)) : "")),
				];
				if (hasSharedCol) csvRow.push("");
				if (hasAnyBreaks) csvRow.push("");
				csvRows.push(csvRow);
			}
		}

		const csvHeaders = [dev.colYear, dev.colSource, dev.colKind, ...resolvedTaxSpecs.map((r) => `${r.label} (EUR)`)];
		if (hasSharedCol && sharedCombinedLabel) csvHeaders.push(`${sharedCombinedLabel} (EUR)`);
		if (hasAnyBreaks) csvHeaders.push(dev.colBreak);

		taxesSection = {
			heading: dev.q2Heading,
			sentence,
			chart: {
				captionTitle: fill(dev.q2ChartTitle, { firstYear: taxMin, lastYear: taxMax }),
				description: sentence,
				altSentence: sentence,
				years: yearsAsc,
				panels: [
					{
						id: "taxes-eur",
						unitLabel: fsCopy.units.EUR,
						yTicks: buildZeroBaselineTicks(allTaxEurVals, "EUR", locale),
						series: taxSeriesList,
						breaks: dedupBreakMarkers(taxChartBreakLists.flat(), firstYear, lastYear),
						gapYears: [],
						gapRange: preSplitGapRange,
					},
				],
				breakNotes: taxChartBreakNotes,
				gapNote: preSplitGapNote,
				hasPlanMarkers,
				hasAccountsSeries,
				hasGapLabels: preSplitGapRange !== null,
			},
			sharedYearDiffNote,
			taxColumnLabels: resolvedTaxSpecs.map((r) => r.label),
			sharedCombinedColLabel: hasSharedCol ? sharedCombinedLabel : null,
			tableTitle: dev.q2TableTitle,
			tableRegionLabel: dev.q2TableRegion,
			tableCaption: dev.q2TableCaption,
			tableRows,
			hasAnyBreaks,
			csvHref: buildCsvHref(csvHeaders, csvRows),
			csvFileName: developmentCsvFileName(locale, "taxes"),
			incomeTaxesHref,
			incomeOverviewHref,
			incomeLinkYear,
			budgetFirstYear,
		};
	}

	// =========================================================================
	// Question 3: Tax rates (2004 on, in steps, combined statistics + bylaws)
	// =========================================================================
	const combinedTaxRates = buildCombinedTaxRates(financeStats, locale, yearsAsc);
	let taxRatesSection: TaxRatesHistorySection | null = null;
	if (combinedTaxRates) {
		const hasRateBreaks = combinedTaxRates.breakNotes.length > 0;
		const rateCsvHeaders = [
			dev.colYear,
			...combinedTaxRates.series.map((s) => `${s.label} (%)`),
			dev.colSource,
			...(hasRateBreaks ? [dev.colBreak] : []),
		];
		const rateCsvRows = combinedTaxRates.tableRows.map((row) => {
			const rawVals = combinedTaxRates.series.map((s) => {
				const pt = s.points.find((p) => p.year === row.year);
				return pt && pt.value !== null ? String(pt.value) : "";
			});
			return [String(row.year), ...rawVals, row.sourceLabel, ...(hasRateBreaks ? [row.breakNotes.join(" | ")] : [])];
		});
		const lastRow = combinedTaxRates.tableRows[combinedTaxRates.tableRows.length - 1];
		const fallbackSummary = lastRow
			? combinedTaxRates.series
					.map((s, idx) => {
						const v = lastRow.values[idx];
						return v ? `${s.label} ${v.display}` : null;
					})
					.filter((x): x is string => x !== null)
					.join(", ")
			: "";
		const sentence =
			combinedTaxRates.leadBreakSentence ??
			fill(dev.q3SentenceFallback, { lastYear: combinedTaxRates.lastYear, summary: fallbackSummary });
		const statLast = combinedTaxRates.sourceTransition?.statLastYear ?? combinedTaxRates.lastYear;
		taxRatesSection = {
			heading: dev.q3Heading,
			leadBreakSentence: combinedTaxRates.leadBreakSentence,
			sentence,
			chart: {
				...combinedTaxRates,
				captionTitle: fill(dev.q3ChartTitle, {
					firstYear: combinedTaxRates.firstYear,
					lastYear: combinedTaxRates.lastYear,
				}),
			},
			tableTitle: dev.q3TableTitle,
			tableRegionLabel: dev.q3TableRegion,
			tableCaption: fill(dev.q3TableCaption, { statLastYear: statLast }),
			csvHref: buildCsvHref(rateCsvHeaders, rateCsvRows),
			csvFileName: developmentCsvFileName(locale, "tax-rates"),
		};
	}

	// =========================================================================
	// Question 4: District and state (per resident 2006 on; EUR from 2016 on)
	// =========================================================================
	const keyGrantsPerResSeries = byCode.get("key_grants_per_resident") ?? null;
	const levyPerResSeries = byCode.get("municipal_association_levy_per_resident") ?? null;
	const keyGrantsOvLine = overviewByCode.get("schluesselzuweisungen") ?? null;
	const districtLevyOvLine = overviewByCode.get("kreisumlage") ?? null;
	const tradeLevyOvLine = overviewByCode.get("gewerbesteuerumlage") ?? null;

	const keyGrantsPerResMap = new Map((keyGrantsPerResSeries?.values ?? []).map((v) => [v.fiscal_year, v.value]));
	const levyPerResMap = new Map((levyPerResSeries?.values ?? []).map((v) => [v.fiscal_year, v.value]));

	const splitOverview = (line: TaxOverviewLine | null) => {
		const res = new Map<number, number>();
		const plan = new Map<number, number>();
		for (const v of line?.values ?? []) {
			if (v.kind === "plan") plan.set(v.fiscal_year, v.amount_eur);
			else res.set(v.fiscal_year, v.amount_eur);
		}
		return { res, plan };
	};
	const kgOv = splitOverview(keyGrantsOvLine);
	const dlOv = splitOverview(districtLevyOvLine);
	const tlOv = splitOverview(tradeLevyOvLine);

	const kgAccountSelector = keyGrantsOvLine?.account ?? null;
	const dlAccountSelector = districtLevyOvLine?.account ?? null;
	const kgAccMap = new Map<number, number>();
	const dlAccMap = new Map<number, number>();
	for (const [yr, acc] of accountsByYear.entries()) {
		if (kgAccountSelector) {
			const kg = extractAccountClosingAmount(acc, kgAccountSelector);
			if (kg !== null) kgAccMap.set(yr, kg);
		}
		if (dlAccountSelector) {
			const dl = extractAccountClosingAmount(acc, dlAccountSelector);
			if (dl !== null) dlAccMap.set(yr, dl);
		}
	}

	const hasPerResidentQ4 = keyGrantsPerResMap.size > 0 || levyPerResMap.size > 0;
	const hasOverviewEurQ4 = kgOv.res.size > 0 || kgOv.plan.size > 0 || dlOv.res.size > 0 || dlOv.plan.size > 0;
	const hasAccountsEurQ4 = kgAccMap.size > 0 || dlAccMap.size > 0;

	let districtStateSection: DistrictStateSection | null = null;
	if (hasPerResidentQ4 || hasOverviewEurQ4 || hasAccountsEurQ4) {
		const kgPerResBreaks =
			extractSeriesBreaks(keyGrantsPerResSeries, locale).length > 0
				? extractSeriesBreaks(keyGrantsPerResSeries, locale)
				: keyGrantsPerResSeries
					? detectFinanceStatsCensusBreaks(
							keyGrantsPerResSeries.values.map((v) => v.fiscal_year),
							keyGrantsPerResSeries.unit,
							population,
							locale,
							keyGrantsPerResSeries.source_wording,
						).map((m) => ({ year: m.year, kind: "population_basis" as const, label: m.label, text: m.label }))
					: [];
		const levyPerResBreaks =
			extractSeriesBreaks(levyPerResSeries, locale).length > 0
				? extractSeriesBreaks(levyPerResSeries, locale)
				: levyPerResSeries
					? detectFinanceStatsCensusBreaks(
							levyPerResSeries.values.map((v) => v.fiscal_year),
							levyPerResSeries.unit,
							population,
							locale,
							levyPerResSeries.source_wording,
						).map((m) => ({ year: m.year, kind: "population_basis" as const, label: m.label, text: m.label }))
					: [];

		const q4BreakNotes = mergeBreakNotes([hasOverviewEurQ4 ? overviewBreaks : [], kgPerResBreaks, levyPerResBreaks]);
		const q4BreaksByYear = new Map<number, string[]>();
		for (const bn of q4BreakNotes) {
			const arr = q4BreaksByYear.get(bn.year) ?? [];
			arr.push(bn.text);
			q4BreaksByYear.set(bn.year, arr);
		}

		const panels: HistoryChartPanel[] = [];
		let hasPlanMarkers = false;
		let hasAccountsSeries = false;

		// Top panel: EUR (Director 3: keep key grants and district levy only — trade-tax levy stays in the table;
		// overview draws ONLY years not already in annual accounts so no year is ever drawn twice).
		if (hasOverviewEurQ4 || hasAccountsEurQ4) {
			const eurSeries: HistorySeries[] = [];
			const eurVals: number[] = [];
			const ovBreakYears = [...new Set(overviewBreaks.map((b) => b.year))];

			const kgShortLabel = dev.fallbackLabels.keyGrants;
			const dlShortLabel = dev.fallbackLabels.districtLevy;

			const kgOvOnlyYears = [...kgOv.res.keys()].filter((yr) => !kgAccMap.has(yr));
			const dlOvOnlyYears = [...dlOv.res.keys()].filter((yr) => !dlAccMap.has(yr));
			const kgOvOnlySet = new Set(kgOvOnlyYears);
			const dlOvOnlySet = new Set(dlOvOnlyYears);

			if (kgOvOnlyYears.length > 0) {
				for (const yr of kgOvOnlyYears) {
					const v = kgOv.res.get(yr);
					if (v !== undefined) eurVals.push(v);
				}
				eurSeries.push({
					id: "q4-kg-overview",
					label: kgShortLabel,
					unitLabel: fsCopy.units.EUR,
					colorSlot: INCOME_SLOT,
					colorShade: incomeColour(0).shade ?? 1,
					lineStyle: "solid",
					markerShape: "circle",
					seriesKind: "overview-result",
					connectLine: true,
					breakYears: ovBreakYears,
					gapYears: [],
					points: yearsAsc.map((year) => {
						const val = kgOvOnlySet.has(year) ? kgOv.res.get(year) : undefined;
						if (val !== undefined) {
							const fmt = formatStatValue(val, "EUR", locale, { shortEur: true });
							return {
								year,
								value: val,
								display: fmt.display,
								exact: fmt.exact,
								markAlt: `${kgShortLabel} (${dev.kindResult}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${kgShortLabel}, ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}
			if (dlOvOnlyYears.length > 0) {
				for (const yr of dlOvOnlyYears) {
					const v = dlOv.res.get(yr);
					if (v !== undefined) eurVals.push(v);
				}
				eurSeries.push({
					id: "q4-dl-overview",
					label: dlShortLabel,
					unitLabel: fsCopy.units.EUR,
					colorSlot: "neutral",
					colorShade: shadeForRank(0),
					lineStyle: "dashed",
					markerShape: "square",
					seriesKind: "overview-result",
					connectLine: true,
					breakYears: ovBreakYears,
					gapYears: [],
					points: yearsAsc.map((year) => {
						const val = dlOvOnlySet.has(year) ? dlOv.res.get(year) : undefined;
						if (val !== undefined) {
							const fmt = formatStatValue(val, "EUR", locale, { shortEur: true });
							return {
								year,
								value: val,
								display: fmt.display,
								exact: fmt.exact,
								markAlt: `${dlShortLabel} (${dev.kindResult}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${dlShortLabel}, ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}

			// Exact annual accounts (2019–2025, after the 2019 break; never drawn on top of overview).
			if (kgAccMap.size > 0) {
				hasAccountsSeries = true;
				for (const v of kgAccMap.values()) eurVals.push(v);
				eurSeries.push({
					id: "q4-kg-accounts",
					label: kgShortLabel,
					unitLabel: fsCopy.units.EUR,
					colorSlot: INCOME_SLOT,
					colorShade: incomeColour(0).shade ?? 1,
					lineStyle: "solid",
					markerShape: "circle",
					seriesKind: "accounts",
					connectLine: true,
					breakYears: ovBreakYears,
					gapYears: [],
					points: yearsAsc.map((year) => {
						const val = kgAccMap.get(year);
						if (val !== undefined) {
							const fmt = formatStatValue(val, "EUR", locale, { shortEur: true });
							return {
								year,
								value: val,
								display: fmt.display,
								exact: fmt.exact,
								markAlt: `${kgShortLabel} (${dev.kindAccounts}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${kgShortLabel} (${dev.kindAccounts}), ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}
			if (dlAccMap.size > 0) {
				hasAccountsSeries = true;
				for (const v of dlAccMap.values()) eurVals.push(v);
				eurSeries.push({
					id: "q4-dl-accounts",
					label: dlShortLabel,
					unitLabel: fsCopy.units.EUR,
					colorSlot: "neutral",
					colorShade: shadeForRank(0),
					lineStyle: "dashed",
					markerShape: "square",
					seriesKind: "accounts",
					connectLine: true,
					breakYears: ovBreakYears,
					gapYears: [],
					points: yearsAsc.map((year) => {
						const val = dlAccMap.get(year);
						if (val !== undefined) {
							const fmt = formatStatValue(val, "EUR", locale, { shortEur: true });
							return {
								year,
								value: val,
								display: fmt.display,
								exact: fmt.exact,
								markAlt: `${dlShortLabel} (${dev.kindAccounts}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${dlShortLabel} (${dev.kindAccounts}), ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}

			// Standalone planned values (NEVER connected by a line to results).
			if (kgOv.plan.size > 0) {
				hasPlanMarkers = true;
				for (const v of kgOv.plan.values()) eurVals.push(v);
				eurSeries.push({
					id: "q4-kg-plan",
					label: `${kgShortLabel} (${dev.kindPlan})`,
					unitLabel: fsCopy.units.EUR,
					colorSlot: INCOME_SLOT,
					colorShade: incomeColour(0).shade ?? 1,
					lineStyle: "dotted",
					markerShape: "circle",
					seriesKind: "plan",
					connectLine: false,
					breakYears: [],
					gapYears: [],
					points: yearsAsc.map((year) => {
						const val = kgOv.plan.get(year);
						if (val !== undefined) {
							const fmt = formatStatValue(val, "EUR", locale, { shortEur: true });
							return {
								year,
								value: val,
								display: fmt.display,
								exact: fmt.exact,
								isPlan: true,
								markAlt: `${kgShortLabel} (${dev.kindPlan}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${kgShortLabel} (${dev.kindPlan}), ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}
			if (dlOv.plan.size > 0) {
				hasPlanMarkers = true;
				for (const v of dlOv.plan.values()) eurVals.push(v);
				eurSeries.push({
					id: "q4-dl-plan",
					label: `${dlShortLabel} (${dev.kindPlan})`,
					unitLabel: fsCopy.units.EUR,
					colorSlot: "neutral",
					colorShade: shadeForRank(0),
					lineStyle: "dotted",
					markerShape: "square",
					seriesKind: "plan",
					connectLine: false,
					breakYears: [],
					gapYears: [],
					points: yearsAsc.map((year) => {
						const val = dlOv.plan.get(year);
						if (val !== undefined) {
							const fmt = formatStatValue(val, "EUR", locale, { shortEur: true });
							return {
								year,
								value: val,
								display: fmt.display,
								exact: fmt.exact,
								isPlan: true,
								markAlt: `${dlShortLabel} (${dev.kindPlan}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${dlShortLabel} (${dev.kindPlan}), ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}

			// Include 2019 break only if the EUR panel has plotted values on BOTH sides of the break.
			const eurPlottedYears = eurSeries
				.filter((s) => s.seriesKind !== "plan")
				.flatMap((s) => s.points.filter((p) => p.value !== null).map((p) => p.year));
			const eurMinY = eurPlottedYears.length > 0 ? Math.min(...eurPlottedYears) : Number.POSITIVE_INFINITY;
			const eurMaxY = eurPlottedYears.length > 0 ? Math.max(...eurPlottedYears) : Number.NEGATIVE_INFINITY;
			const activeEurBreaks = overviewBreaks.filter((b) => b.year > eurMinY && b.year <= eurMaxY);

			panels.push({
				id: "q4-eur",
				title: dev.q4PanelEur,
				unitLabel: fsCopy.units.EUR,
				yTicks: buildZeroBaselineTicks(eurVals, "EUR", locale),
				series: eurSeries,
				breaks: dedupBreakMarkers(activeEurBreaks, firstYear, lastYear),
				gapYears: [],
			});
		}

		// Bottom panel: EUR per resident (Wegweiser 2006–2024, breaks 2013 & 2022)
		if (hasPerResidentQ4) {
			const prSeries: HistorySeries[] = [];
			const prVals: number[] = [];
			if (keyGrantsPerResSeries && keyGrantsPerResMap.size > 0) {
				const altName = seriesLabel(keyGrantsPerResSeries, locale);
				for (const v of keyGrantsPerResMap.values()) prVals.push(v);
				prSeries.push({
					id: keyGrantsPerResSeries.code,
					label: dev.fallbackLabels.keyGrants,
					unitLabel: fsCopy.units.EUR_per_resident,
					colorSlot: INCOME_SLOT,
					colorShade: incomeColour(0).shade ?? 1,
					lineStyle: "solid",
					markerShape: "circle",
					seriesKind: "stat",
					connectLine: true,
					breakYears: [...new Set(kgPerResBreaks.map((b) => b.year))],
					gapYears: [],
					points: yearsAsc.map((year) => {
						const val = keyGrantsPerResMap.get(year);
						if (val !== undefined) {
							const fmt = formatStatValue(val, "EUR_per_resident", locale);
							return {
								year,
								value: val,
								display: fmt.display,
								exact: fmt.exact,
								markAlt: `${altName}, ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${altName}, ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}
			if (levyPerResSeries && levyPerResMap.size > 0) {
				const altName = seriesLabel(levyPerResSeries, locale);
				for (const v of levyPerResMap.values()) prVals.push(v);
				prSeries.push({
					id: levyPerResSeries.code,
					label: dev.fallbackLabels.districtLevy,
					unitLabel: fsCopy.units.EUR_per_resident,
					colorSlot: "neutral",
					colorShade: shadeForRank(0),
					lineStyle: "dashed",
					markerShape: "square",
					seriesKind: "stat",
					connectLine: true,
					breakYears: [...new Set(levyPerResBreaks.map((b) => b.year))],
					gapYears: [],
					points: yearsAsc.map((year) => {
						const val = levyPerResMap.get(year);
						if (val !== undefined) {
							const fmt = formatStatValue(val, "EUR_per_resident", locale);
							return {
								year,
								value: val,
								display: fmt.display,
								exact: fmt.exact,
								markAlt: `${altName}, ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${altName}, ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}
			panels.push({
				id: "q4-per-resident",
				title: dev.q4PanelPerResident,
				unitLabel: fsCopy.units.EUR_per_resident,
				yTicks: buildZeroBaselineTicks(prVals, "EUR_per_resident", locale),
				series: prSeries,
				breaks: dedupBreakMarkers([...kgPerResBreaks, ...levyPerResBreaks], firstYear, lastYear),
				gapYears: [],
			});
		}

		// Shared-year difference between overview (rounded to 1,000 EUR) and exact annual accounts (short sentence inside table fold).
		let sharedYearDiffNote: string | null = null;
		const q4SharedYears = [...kgOv.res.keys()]
			.filter((yr) => kgAccMap.has(yr) && dlOv.res.has(yr) && dlAccMap.has(yr))
			.sort((a, b) => b - a);
		if (q4SharedYears.length > 0) {
			const sharedYear = q4SharedYears[0];
			const kgOvVal = kgOv.res.get(sharedYear);
			const kgAccVal = kgAccMap.get(sharedYear);
			const dlOvVal = dlOv.res.get(sharedYear);
			const dlAccVal = dlAccMap.get(sharedYear);
			const parts: string[] = [];
			if (kgOvVal !== undefined && kgAccVal !== undefined) {
				parts.push(`${dev.fallbackLabels.keyGrants} ${formatSignedEuroDiff(kgAccVal - kgOvVal, locale)}`);
			}
			if (dlOvVal !== undefined && dlAccVal !== undefined) {
				parts.push(`${dev.fallbackLabels.districtLevy} ${formatSignedEuroDiff(dlAccVal - dlOvVal, locale)}`);
			}
			if (parts.length > 0) {
				sharedYearDiffNote = fill(dev.q4SharedYearDiff, { year: sharedYear, details: parts.join(", ") });
			}
		}

		// Computed sentence strictly inside the unbroken post-break span (Director 7: <= 2 sentences, <= 3 amounts, newest year first).
		const ovBreakYears = overviewBreaks.map((b) => b.year);
		const kgCombined = new Map([...kgOv.res.entries(), ...kgAccMap.entries()]);
		const dlCombined = new Map([...dlOv.res.entries(), ...dlAccMap.entries()]);
		const kgTail = computeUnbrokenTail(
			[...kgCombined.entries()].map(([year, value]) => ({ year, value })),
			ovBreakYears,
		);
		const dlTail = computeUnbrokenTail(
			[...dlCombined.entries()].map(([year, value]) => ({ year, value })),
			ovBreakYears,
		);

		let sentence = "";
		if (kgTail.from && kgTail.to && dlTail.to && kgTail.hasSpan && kgTail.to.year === dlTail.to.year) {
			sentence = fill(dev.q4SentencePostBreak, {
				municipality,
				fromYear: kgTail.from.year,
				toYear: kgTail.to.year,
				grantsFrom: formatEuroShort(kgTail.from.value, locale),
				grantsTo: formatEuroShort(kgTail.to.value, locale),
				levyTo: formatEuroShort(dlTail.to.value, locale),
			});
		} else if (kgTail.to && dlTail.to) {
			sentence = fill(dev.q4SentenceLatestOnly, {
				municipality,
				toYear: kgTail.to.year,
				grantsTo: formatEuroShort(kgTail.to.value, locale),
				levyTo: formatEuroShort(dlTail.to.value, locale),
			});
		}
		sentence = sentence.trim();

		const q4AllYears = [
			...keyGrantsPerResMap.keys(),
			...levyPerResMap.keys(),
			...kgOv.res.keys(),
			...kgOv.plan.keys(),
			...dlOv.res.keys(),
			...dlOv.plan.keys(),
			...kgAccMap.keys(),
			...dlAccMap.keys(),
		];
		const q4Min = Math.min(...q4AllYears);
		const q4Max = Math.max(...q4AllYears);
		const q4YearsAsc: number[] = [];
		for (let y = q4Min; y <= q4Max; y++) q4YearsAsc.push(y);

		const kgOvAllMap = new Map([...kgOv.res.entries(), ...kgOv.plan.entries()]);
		const dlOvAllMap = new Map([...dlOv.res.entries(), ...dlOv.plan.entries()]);
		const tlOvAllMap = new Map([...tlOv.res.entries(), ...tlOv.plan.entries()]);

		const kgPrSpan = seriesSpan([...keyGrantsPerResMap.keys()]);
		const lvPrSpan = seriesSpan([...levyPerResMap.keys()]);
		const kgOvSpan = seriesSpan([...kgOvAllMap.keys()]);
		const dlOvSpan = seriesSpan([...dlOvAllMap.keys()]);
		const tlOvSpan = seriesSpan([...tlOvAllMap.keys()]);
		const kgAccSpan = seriesSpan([...kgAccMap.keys()]);
		const dlAccSpan = seriesSpan([...dlAccMap.keys()]);

		const tableRows: DistrictStateTableRow[] = q4YearsAsc.map((year) => {
			const isPlan = kgOv.plan.has(year) || dlOv.plan.has(year) || tlOv.plan.has(year);
			const isRes = kgOv.res.has(year) || dlOv.res.has(year) || tlOv.res.has(year);
			return {
				year,
				keyGrantsPerRes: buildHistoryCell(year, keyGrantsPerResMap.get(year), "EUR_per_resident", locale, kgPrSpan),
				levyPerRes: buildHistoryCell(year, levyPerResMap.get(year), "EUR_per_resident", locale, lvPrSpan),
				keyGrantsOverview: buildHistoryCell(year, kgOvAllMap.get(year), "EUR", locale, kgOvSpan),
				districtLevyOverview: buildHistoryCell(year, dlOvAllMap.get(year), "EUR", locale, dlOvSpan),
				tradeLevyOverview: buildHistoryCell(year, tlOvAllMap.get(year), "EUR", locale, tlOvSpan),
				overviewKindLabel: isPlan ? dev.kindPlan : isRes ? dev.kindResult : null,
				keyGrantsAccounts: buildHistoryCell(year, kgAccMap.get(year), "EUR", locale, kgAccSpan),
				districtLevyAccounts: buildHistoryCell(year, dlAccMap.get(year), "EUR", locale, dlAccSpan),
				breakNotes: q4BreaksByYear.get(year) ?? [],
			};
		});

		const hasAnyBreaks = q4BreakNotes.length > 0;
		const csvHeaders = [dev.colYear];
		if (hasPerResidentQ4) {
			csvHeaders.push(`${dev.q4ColKeyGrantsPerRes} (${fsCopy.units.EUR_per_resident})`);
			csvHeaders.push(`${dev.q4ColLevyPerRes} (${fsCopy.units.EUR_per_resident})`);
		}
		if (hasOverviewEurQ4) {
			csvHeaders.push(dev.q4ColKeyGrantsOverview);
			csvHeaders.push(dev.q4ColDistrictLevyOverview);
			csvHeaders.push(dev.q4ColTradeLevyOverview);
			csvHeaders.push(dev.colKind);
		}
		if (hasAccountsEurQ4) {
			csvHeaders.push(`${dev.q4ColKeyGrantsAccounts} (EUR)`);
			csvHeaders.push(`${dev.q4ColDistrictLevyAccounts} (EUR)`);
		}
		if (hasAnyBreaks) csvHeaders.push(dev.colBreak);

		const csvRows = q4YearsAsc.map((year) => {
			const row = [String(year)];
			if (hasPerResidentQ4) {
				row.push(keyGrantsPerResMap.has(year) ? String(keyGrantsPerResMap.get(year)) : "");
				row.push(levyPerResMap.has(year) ? String(levyPerResMap.get(year)) : "");
			}
			if (hasOverviewEurQ4) {
				row.push(kgOvAllMap.has(year) ? String(kgOvAllMap.get(year)) : "");
				row.push(dlOvAllMap.has(year) ? String(dlOvAllMap.get(year)) : "");
				row.push(tlOvAllMap.has(year) ? String(tlOvAllMap.get(year)) : "");
				const isPlan = kgOv.plan.has(year) || dlOv.plan.has(year) || tlOv.plan.has(year);
				const isRes = kgOv.res.has(year) || dlOv.res.has(year) || tlOv.res.has(year);
				row.push(isPlan ? dev.kindPlan : isRes ? dev.kindResult : "");
			}
			if (hasAccountsEurQ4) {
				row.push(kgAccMap.has(year) ? String(kgAccMap.get(year)) : "");
				row.push(dlAccMap.has(year) ? String(dlAccMap.get(year)) : "");
			}
			if (hasAnyBreaks) row.push((q4BreaksByYear.get(year) ?? []).join(" | "));
			return row;
		});

		const q4PlottedBreakYears = new Set(panels.flatMap((p) => p.breaks.map((b) => b.year)));
		const seenQ4ChartYear = new Set<number>();
		const q4ChartBreakNotes = q4BreakNotes.filter((bn) => {
			if (!q4PlottedBreakYears.has(bn.year) || seenQ4ChartYear.has(bn.year)) return false;
			seenQ4ChartYear.add(bn.year);
			return true;
		});

		districtStateSection = {
			heading: dev.q4Heading,
			sentence,
			chart: {
				captionTitle: fill(dev.q4ChartTitle, { firstYear: q4Min, lastYear: q4Max }),
				description: sentence,
				altSentence: sentence,
				years: yearsAsc,
				panels,
				breakNotes: q4ChartBreakNotes,
				hasPlanMarkers,
				hasAccountsSeries,
				hasGapLabels: false,
			},
			sharedYearDiffNote,
			hasPerResident: hasPerResidentQ4,
			hasOverviewEur: hasOverviewEurQ4,
			hasAccountsEur: hasAccountsEurQ4,
			tableTitle: dev.q4TableTitle,
			tableRegionLabel: dev.q4TableRegion,
			tableCaption: dev.q4TableCaption,
			tableRows,
			hasAnyBreaks,
			csvHref: buildCsvHref(csvHeaders, csvRows),
			csvFileName: developmentCsvFileName(locale, "district-state"),
			incomeLeviesHref,
			incomeLinkYear,
		};
	}

	// =========================================================================
	// Why not further?
	// =========================================================================
	const sinceYear = accountingSwitch?.doppikSinceYear ?? budgetFirstYear;
	const whyNotBody = accountingSwitch?.doppikSince
		? fill(dev.whyNotBody, {
				year: sinceYear,
				date: formatDate(accountingSwitch.doppikSince, locale),
			})
		: fill(dev.whyNotBodyFallback, { year: sinceYear });

	return {
		municipality: financeStats.area.name,
		firstYear,
		lastYear,
		yearsAsc,
		chartWidth: SHARED_CHART_WIDTH,
		chartPadLeft: SHARED_PAD_LEFT,
		chartPadRight: SHARED_PAD_RIGHT,
		sources,
		debt: debtSection,
		taxes: taxesSection,
		taxRates: taxRatesSection,
		districtState: districtStateSection,
		whyNotFurther: {
			heading: dev.whyNotHeading,
			body: whyNotBody,
			sinceYear,
			trendHref: trendRoute(locale),
			trendLinkLabel: fill(dev.whyNotTrendLink, { year: sinceYear }),
			statsHref: statisticsRoute(locale),
			statsLinkLabel: dev.whyNotStatsLink,
		},
	};
}
