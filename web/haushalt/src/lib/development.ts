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
import { fill } from "./text.ts";

/** Shared SVG geometry constants so every chart on `/entwicklung/` aligns every year directly below itself. */
export const SHARED_CHART_WIDTH = 760;
export const SHARED_PAD_LEFT = 76;
export const SHARED_PAD_RIGHT = 36;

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

export interface HistoryChartPanel {
	id: string;
	title?: string;
	unitLabel: string;
	yTicks: readonly ChartYTick[];
	series: readonly HistorySeries[];
	breaks: readonly HistoryBreakMarker[];
	gapYears: readonly number[];
}

export interface HistoryChartModel {
	captionTitle: string;
	description: string;
	altSentence: string;
	years: readonly number[];
	panels: readonly HistoryChartPanel[];
	breakNotes: readonly BreakNoteEntry[];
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

function seriesLabel(series: FinanceIndicatorSeries, locale: Locale): string {
	return locale === "de" ? series.label_de : series.label_en;
}

function taxOverviewLabel(line: TaxOverviewLine, locale: Locale): string {
	return locale === "de" ? line.label_de : line.label_en;
}

/** Extract one 7-digit account's closing actual EUR amount from an AnnualAccounts payload. */
export function extractAccountClosingAmount(accounts: AnnualAccounts, accountCode: string): number | null {
	const closingIdx = accounts.columns.findIndex(
		(col) => col.fiscal_year === accounts.fiscal_year && col.role === "actual",
	);
	if (closingIdx < 0) return null;
	for (const row of accounts.result) {
		for (const item of row.items ?? []) {
			if (item.item === accountCode) {
				const val = closingIdx < item.amounts.length ? (item.amounts[closingIdx] ?? null) : null;
				if (val !== null) return val;
			}
		}
	}
	return null;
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
					: formatEuroShort(val, locale)
				: formatEuroExact(Math.round(val), locale);
		ticks.push({ value: val, label });
	}
	return ticks;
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
}

/** Prepare the complete build-time view model for `/entwicklung/` and `/en/development/`. */
export function prepareDevelopmentPageModel(input: PrepareDevelopmentInput): DevelopmentPageModel {
	const { financeStats, population, budget, taxOverview, accountsByYear, accountingSwitch, locale, sourceFilesByKey } =
		input;
	const t = copy[locale];
	const dev = t.development;
	const fsCopy = t.financeStats;

	resolveLicence(financeStats.release.licence);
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
	const incomeTaxesHref =
		newestNavYear !== null
			? incomeKindRoute(locale, newestNavYear.fiscal_year, 1, canonicalIncomeKindView(newestNavYear, "default"))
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
		if (debtWegweiser && wegMap.size > 0) {
			const wLabel = seriesLabel(debtWegweiser, locale);
			const wUnit = fsCopy.units.EUR_per_resident;
			for (const v of wegMap.values()) perResValues.push(v);
			perResSeries.push({
				id: debtWegweiser.code,
				label: `${wLabel} (${sourcesByKey.get(debtWegweiser.source_key)?.publisher ?? debtWegweiser.source_key})`,
				unitLabel: wUnit,
				colorSlot: "neutral",
				colorShade: shadeForRank(0),
				lineStyle: "solid",
				markerShape: "circle",
				seriesKind: "stat",
				connectLine: true,
				breakYears: [...new Set(wegBreaks.map((b) => b.year))],
				gapYears: [],
				points: yearsAsc.map((year) => {
					const val = wegMap.get(year);
					if (val !== undefined) {
						const fmt = formatStatValue(val, "EUR_per_resident", locale);
						return {
							year,
							value: val,
							display: fmt.display,
							exact: fmt.exact,
							markAlt: `${wLabel}, ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
						};
					}
					return {
						year,
						value: null,
						display: null,
						exact: null,
						markAlt: `${wLabel}, ${fill(fsCopy.slotMissingAlt, { year })}`,
					};
				}),
			});
		}
		if (debtStatPerRes && statPerResMap.size > 0) {
			const sLabel = seriesLabel(debtStatPerRes, locale);
			const sUnit = fsCopy.units.EUR_per_resident;
			const gapSet = new Set(statPerResGaps);
			for (const v of statPerResMap.values()) perResValues.push(v);
			perResSeries.push({
				id: debtStatPerRes.code,
				label: `${sLabel} (${sourcesByKey.get(debtStatPerRes.source_key)?.publisher ?? debtStatPerRes.source_key})`,
				unitLabel: sUnit,
				colorSlot: "neutral",
				colorShade: shadeForRank(3),
				lineStyle: "dashed",
				markerShape: "square",
				seriesKind: "stat-alt",
				connectLine: true,
				breakYears: [...new Set(statPerResBreaks.map((b) => b.year))],
				gapYears: statPerResGaps,
				points: yearsAsc.map((year) => {
					const val = statPerResMap.get(year);
					if (val !== undefined) {
						const fmt = formatStatValue(val, "EUR_per_resident", locale);
						return {
							year,
							value: val,
							display: fmt.display,
							exact: fmt.exact,
							markAlt: `${sLabel}, ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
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
							? `${sLabel}, ${fill(dev.missingYearAlt, { year })}`
							: `${sLabel}, ${fill(fsCopy.slotMissingAlt, { year })}`,
					};
				}),
			});
		}
		if (perResSeries.length > 0) {
			panels.push({
				id: "debt-per-resident",
				title: dev.q1PanelPerResident,
				unitLabel: fsCopy.units.EUR_per_resident,
				yTicks: buildZeroBaselineTicks(perResValues, "EUR_per_resident", locale),
				breaks: dedupBreakMarkers([...wegBreaks, ...statPerResBreaks], firstYear, lastYear),
				gapYears: statPerResGaps,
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
		const primaryForSentence = debtTotal && totalMap.size > 0 ? debtTotal : debtWegweiser;
		const primaryBreaks = primaryForSentence === debtTotal ? totalBreaks : wegBreaks;
		const primaryUnit = primaryForSentence?.unit === "EUR" ? "EUR" : "EUR_per_resident";
		const tail = primaryForSentence
			? computeUnbrokenTail(
					primaryForSentence.values.map((v) => ({ year: v.fiscal_year, value: v.value })),
					primaryBreaks.map((b) => b.year),
				)
			: { from: null, to: null, breakYear: null, hasSpan: false };

		let sentence = "";
		if (tail.from && tail.to && tail.hasSpan) {
			const fromAmt = formatStatValue(tail.from.value, primaryUnit, locale, {
				shortEur: primaryUnit === "EUR",
			}).display;
			const toAmt = formatStatValue(tail.to.value, primaryUnit, locale, { shortEur: primaryUnit === "EUR" }).display;
			if (tail.breakYear !== null) {
				const tpl =
					tail.to.value > tail.from.value
						? dev.q1SentenceBreakTail
						: tail.to.value < tail.from.value
							? dev.q1SentenceBreakTailFall
							: dev.q1SentenceBreakTailFlat;
				sentence = fill(tpl, {
					breakYear: tail.breakYear,
					fromYear: tail.from.year,
					toYear: tail.to.year,
					fromAmount: fromAmt,
					toAmount: toAmt,
				});
			} else {
				const tpl =
					tail.to.value > tail.from.value
						? dev.q1SentenceNoBreakRise
						: tail.to.value < tail.from.value
							? dev.q1SentenceNoBreakFall
							: dev.q1SentenceNoBreakFlat;
				sentence = fill(tpl, {
					fromYear: tail.from.year,
					toYear: tail.to.year,
					fromAmount: fromAmt,
					toAmount: toAmt,
				});
			}
		} else if (tail.to) {
			const toAmt = formatStatValue(tail.to.value, primaryUnit, locale, { shortEur: primaryUnit === "EUR" }).display;
			sentence = fill(dev.q1SentenceLatestOnly, { toYear: tail.to.year, toAmount: toAmt });
		}
		if (totalGaps.length > 0) {
			sentence += fill(dev.q1SentenceMissingAddendum, { years: totalGaps.join(", ") });
		}
		if (debtWegweiser && wegMap.size > 0 && primaryForSentence !== debtWegweiser) {
			const newestWegYear = Math.max(...wegMap.keys());
			const newestWegVal = wegMap.get(newestWegYear);
			if (newestWegVal !== undefined) {
				sentence += fill(dev.q1SentencePerResidentAddendum, {
					year: newestWegYear,
					amount: formatStatValue(newestWegVal, "EUR_per_resident", locale).display,
				});
			}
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
				breakNotes: allDebtBreakNotes,
				hasPlanMarkers: false,
				hasAccountsSeries: false,
				hasGapLabels: totalGaps.length > 0 || statPerResGaps.length > 0,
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
		accountCode: string;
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
			accountCode: "4012000",
			fallbackKey: "propertyTaxB",
			shadeRank: 0,
			lineStyle: "solid",
			markerShape: "circle",
		},
		{
			id: "trade_tax",
			statCode: "trade_tax_revenue",
			overviewCode: "gewerbesteuer",
			accountCode: "4013000",
			fallbackKey: "tradeTax",
			shadeRank: 2,
			lineStyle: "dashed",
			markerShape: "square",
		},
		{
			id: "income_tax",
			statCode: "income_tax_share",
			overviewCode: "einkommensteuer_anteil",
			accountCode: "4021000",
			fallbackKey: "incomeTax",
			shadeRank: 4,
			lineStyle: "solid",
			markerShape: "diamond",
		},
		{
			id: "turnover_tax",
			statCode: "turnover_tax_share",
			overviewCode: "umsatzsteuer_anteil",
			accountCode: "4022000",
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
		const statMap = new Map((statSeries?.values ?? []).map((v) => [v.fiscal_year, v.value]));
		const accMap = new Map<number, number>();
		for (const [yr, acc] of accountsByYear.entries()) {
			const val = extractAccountClosingAmount(acc, spec.accountCode);
			if (val !== null) accMap.set(yr, val);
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
		const taxBreakLists: ResolvedSeriesBreak[][] = [];
		if (overviewBreaks.length > 0 && resolvedTaxSpecs.some((r) => r.ovResultMap.size > 0 || r.ovPlanMap.size > 0)) {
			taxBreakLists.push(overviewBreaks);
		}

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
		const sharedPreSplitLastYear = sharedPreSplitMap.size > 0 ? Math.max(...sharedPreSplitMap.keys()) : null;
		const sharedCombinedLabel =
			sharedPreSplitLastYear !== null ? fill(dev.q2SharedTaxesLabel, { year: sharedPreSplitLastYear }) : null;

		let hasAccountsSeries = false;
		let hasPlanMarkers = false;

		for (const item of resolvedTaxSpecs) {
			const statBreaks = extractSeriesBreaks(item.statSeries, locale);
			if (statBreaks.length > 0) taxBreakLists.push(statBreaks);
			const color = incomeColour(item.spec.shadeRank);
			const shade = color.shade ?? shadeForRank(item.spec.shadeRank);

			// 1. State statistics series (solid + filled).
			if (item.statMap.size > 0) {
				for (const v of item.statMap.values()) allTaxEurVals.push(v);
				const gaps = findMidSeriesGaps([...item.statMap.keys()]);
				const gapSet = new Set(gaps);
				taxSeriesList.push({
					id: `${item.spec.id}-stat`,
					label: item.label,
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
								markAlt: `${item.label} (${dev.kindStat}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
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
								? `${item.label}, ${fill(dev.missingYearAlt, { year })}`
								: `${item.label}, ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}

			// 2. Annual accounts series (SECOND, differently marked dashed + hollow neutral series; NEVER joined to stat!).
			if (item.accMap.size > 0) {
				hasAccountsSeries = true;
				for (const v of item.accMap.values()) allTaxEurVals.push(v);
				taxSeriesList.push({
					id: `${item.spec.id}-accounts`,
					label: `${item.label} (${dev.kindAccounts})`,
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
						const val = item.accMap.get(year);
						if (val !== undefined) {
							const fmt = formatStatValue(val, "EUR", locale, { shortEur: true });
							return {
								year,
								value: val,
								display: fmt.display,
								exact: fmt.exact,
								markAlt: `${item.label} (${dev.kindAccounts}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${item.label} (${dev.kindAccounts}), ${fill(fsCopy.slotMissingAlt, { year })}`,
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
					label: `${item.label} (${dev.kindPlan})`,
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
								markAlt: `${item.label} (${dev.kindPlan}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${item.label} (${dev.kindPlan}), ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}
		}

		if (sharedPreSplitMap.size > 0 && sharedCombinedLabel) {
			for (const v of sharedPreSplitMap.values()) allTaxEurVals.push(v);
			const sharedColor = incomeColour(4);
			taxSeriesList.push({
				id: "shared_taxes_share",
				label: sharedCombinedLabel,
				unitLabel: fsCopy.units.EUR,
				colorSlot: sharedColor.slot,
				colorShade: sharedColor.shade ?? 5,
				lineStyle: "dotted",
				markerShape: "triangle",
				seriesKind: "stat",
				connectLine: true,
				breakYears: [],
				gapYears: [],
				points: yearsAsc.map((year) => {
					const val = sharedPreSplitMap.get(year);
					if (val !== undefined) {
						const fmt = formatStatValue(val, "EUR", locale, { shortEur: true });
						return {
							year,
							value: val,
							display: fmt.display,
							exact: fmt.exact,
							markAlt: `${sharedCombinedLabel}, ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
						};
					}
					return {
						year,
						value: null,
						display: null,
						exact: null,
						markAlt: `${sharedCombinedLabel}, ${fill(fsCopy.slotMissingAlt, { year })}`,
					};
				}),
			});
		}

		const taxBreakNotes = mergeBreakNotes(taxBreakLists);
		const taxBreaksByYear = new Map<number, string[]>();
		for (const bn of taxBreakNotes) {
			const arr = taxBreaksByYear.get(bn.year) ?? [];
			arr.push(bn.text);
			taxBreaksByYear.set(bn.year, arr);
		}

		// Shared-year difference between state statistics and annual accounts.
		let sharedYearDiffNote: string | null = null;
		const overlapCandidates = new Set<number>();
		for (const item of resolvedTaxSpecs) {
			for (const yr of item.statMap.keys()) {
				if (item.accMap.has(yr)) overlapCandidates.add(yr);
			}
		}
		if (overlapCandidates.size > 0) {
			const sharedYear = Math.max(...overlapCandidates);
			const diffItems: string[] = [];
			for (const item of resolvedTaxSpecs) {
				const sv = item.statMap.get(sharedYear);
				const av = item.accMap.get(sharedYear);
				if (sv === undefined || av === undefined) continue;
				diffItems.push(
					fill(dev.q2SharedYearDiffItem, {
						label: item.label,
						statVal: formatEuroExact(sv, locale),
						accVal: formatEuroExact(av, locale),
						diff: formatEuroExact(Math.abs(sv - av), locale),
					}),
				);
			}
			if (diffItems.length > 0) {
				sharedYearDiffNote = fill(dev.q2SharedYearDiffIntro, {
					year: sharedYear,
					items: diffItems.join("; "),
				});
			}
		}

		// Computed sentence (single newest year per source — NEVER across a break).
		const allStatYears = resolvedTaxSpecs.flatMap((r) => [...r.statMap.keys()]);
		const newestStatYear = allStatYears.length > 0 ? Math.max(...allStatYears) : null;
		const allAccYears = resolvedTaxSpecs.flatMap((r) => [...r.accMap.keys()]);
		const newestAccYear = allAccYears.length > 0 ? Math.max(...allAccYears) : null;
		const allPlanYears = resolvedTaxSpecs.flatMap((r) => [...r.ovPlanMap.keys()]);
		const newestPlanYear = allPlanYears.length > 0 ? Math.max(...allPlanYears) : null;

		const proseTaxLabel = (label: string): string => label.split(/\s+[–—-]\s+/)[0]?.trim() || label;

		let sentence = "";
		if (newestStatYear !== null) {
			const ranked = resolvedTaxSpecs
				.map((r) => ({ label: proseTaxLabel(r.label), val: r.statMap.get(newestStatYear) ?? null }))
				.filter((e): e is { label: string; val: number } => e.val !== null)
				.sort((a, b) => b.val - a.val);
			if (ranked.length >= 3) {
				sentence = fill(dev.q2SentenceCombined, {
					statYear: newestStatYear,
					topLabel: ranked[0].label,
					topAmount: formatEuroShort(ranked[0].val, locale),
					secondLabel: ranked[1].label,
					secondAmount: formatEuroShort(ranked[1].val, locale),
					thirdLabel: ranked[2].label,
					thirdAmount: formatEuroShort(ranked[2].val, locale),
				});
			}
		}
		if (newestAccYear !== null) {
			const accParts = resolvedTaxSpecs
				.map((r) => {
					const val = r.accMap.get(newestAccYear);
					return val !== undefined ? `${proseTaxLabel(r.label)} ${formatEuroShort(val, locale)}` : null;
				})
				.filter((s): s is string => s !== null);
			if (accParts.length > 0) {
				sentence += fill(dev.q2SentenceAccountsTail, {
					accYear: newestAccYear,
					accSummary: accParts.join(", "),
				});
			}
		}
		if (newestPlanYear !== null) {
			const planParts = resolvedTaxSpecs
				.map((r) => {
					const val = r.ovPlanMap.get(newestPlanYear);
					return val !== undefined ? `${proseTaxLabel(r.label)} ${formatEuroShort(val, locale)}` : null;
				})
				.filter((s): s is string => s !== null);
			if (planParts.length > 0) {
				sentence += fill(dev.q2SentencePlanTail, {
					planYear: newestPlanYear,
					planSummary: planParts.join(", "),
				});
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
						breaks: dedupBreakMarkers(taxBreakLists.flat(), firstYear, lastYear),
						gapYears: [],
					},
				],
				breakNotes: taxBreakNotes,
				hasPlanMarkers,
				hasAccountsSeries,
				hasGapLabels: false,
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

	const kgAccMap = new Map<number, number>();
	const dlAccMap = new Map<number, number>();
	for (const [yr, acc] of accountsByYear.entries()) {
		const kg = extractAccountClosingAmount(acc, "4111000");
		if (kg !== null) kgAccMap.set(yr, kg);
		const dl = extractAccountClosingAmount(acc, "5372000");
		if (dl !== null) dlAccMap.set(yr, dl);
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

		// Top panel: EUR (tax-overview 2016–2025 interrupted at 2019 break + 2026 plan standalone + accounts 2019–2025)
		if (hasOverviewEurQ4 || hasAccountsEurQ4) {
			const eurSeries: HistorySeries[] = [];
			const eurVals: number[] = [];
			const ovBreakYears = [...new Set(overviewBreaks.map((b) => b.year))];

			const kgLabel = keyGrantsOvLine ? taxOverviewLabel(keyGrantsOvLine, locale) : dev.fallbackLabels.keyGrants;
			const dlLabel = districtLevyOvLine
				? taxOverviewLabel(districtLevyOvLine, locale)
				: dev.fallbackLabels.districtLevy;
			const tlLabel = tradeLevyOvLine ? taxOverviewLabel(tradeLevyOvLine, locale) : dev.fallbackLabels.tradeLevy;

			if (kgOv.res.size > 0) {
				for (const v of kgOv.res.values()) eurVals.push(v);
				eurSeries.push({
					id: "q4-kg-overview",
					label: `${kgLabel} (${dev.kindResult})`,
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
						const val = kgOv.res.get(year);
						if (val !== undefined) {
							const fmt = formatStatValue(val, "EUR", locale, { shortEur: true });
							return {
								year,
								value: val,
								display: fmt.display,
								exact: fmt.exact,
								markAlt: `${kgLabel} (${dev.kindResult}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${kgLabel}, ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}
			if (dlOv.res.size > 0) {
				for (const v of dlOv.res.values()) eurVals.push(v);
				eurSeries.push({
					id: "q4-dl-overview",
					label: `${dlLabel} (${dev.kindResult})`,
					unitLabel: fsCopy.units.EUR,
					colorSlot: "neutral",
					colorShade: shadeForRank(0),
					lineStyle: "solid",
					markerShape: "square",
					seriesKind: "overview-result",
					connectLine: true,
					breakYears: ovBreakYears,
					gapYears: [],
					points: yearsAsc.map((year) => {
						const val = dlOv.res.get(year);
						if (val !== undefined) {
							const fmt = formatStatValue(val, "EUR", locale, { shortEur: true });
							return {
								year,
								value: val,
								display: fmt.display,
								exact: fmt.exact,
								markAlt: `${dlLabel} (${dev.kindResult}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${dlLabel}, ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}
			if (tlOv.res.size > 0) {
				for (const v of tlOv.res.values()) eurVals.push(v);
				eurSeries.push({
					id: "q4-tl-overview",
					label: `${tlLabel} (${dev.kindResult})`,
					unitLabel: fsCopy.units.EUR,
					colorSlot: "neutral",
					colorShade: shadeForRank(2),
					lineStyle: "dotted",
					markerShape: "diamond",
					seriesKind: "overview-result",
					connectLine: true,
					breakYears: ovBreakYears,
					gapYears: [],
					points: yearsAsc.map((year) => {
						const val = tlOv.res.get(year);
						if (val !== undefined) {
							const fmt = formatStatValue(val, "EUR", locale, { shortEur: true });
							return {
								year,
								value: val,
								display: fmt.display,
								exact: fmt.exact,
								markAlt: `${tlLabel} (${dev.kindResult}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${tlLabel}, ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}

			// Second separate series: annual accounts (2019–2025, exact).
			if (kgAccMap.size > 0) {
				hasAccountsSeries = true;
				for (const v of kgAccMap.values()) eurVals.push(v);
				eurSeries.push({
					id: "q4-kg-accounts",
					label: `${kgLabel} (${dev.kindAccounts})`,
					unitLabel: fsCopy.units.EUR,
					colorSlot: INCOME_SLOT,
					colorShade: incomeColour(2).shade ?? 3,
					lineStyle: "dashed",
					markerShape: "circle",
					seriesKind: "accounts",
					connectLine: true,
					breakYears: [],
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
								markAlt: `${kgLabel} (${dev.kindAccounts}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${kgLabel} (${dev.kindAccounts}), ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}
			if (dlAccMap.size > 0) {
				hasAccountsSeries = true;
				for (const v of dlAccMap.values()) eurVals.push(v);
				eurSeries.push({
					id: "q4-dl-accounts",
					label: `${dlLabel} (${dev.kindAccounts})`,
					unitLabel: fsCopy.units.EUR,
					colorSlot: "neutral",
					colorShade: shadeForRank(3),
					lineStyle: "dashed",
					markerShape: "square",
					seriesKind: "accounts",
					connectLine: true,
					breakYears: [],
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
								markAlt: `${dlLabel} (${dev.kindAccounts}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${dlLabel} (${dev.kindAccounts}), ${fill(fsCopy.slotMissingAlt, { year })}`,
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
					label: `${kgLabel} (${dev.kindPlan})`,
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
								markAlt: `${kgLabel} (${dev.kindPlan}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${kgLabel} (${dev.kindPlan}), ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}
			if (dlOv.plan.size > 0) {
				hasPlanMarkers = true;
				for (const v of dlOv.plan.values()) eurVals.push(v);
				eurSeries.push({
					id: "q4-dl-plan",
					label: `${dlLabel} (${dev.kindPlan})`,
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
								markAlt: `${dlLabel} (${dev.kindPlan}), ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${dlLabel} (${dev.kindPlan}), ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}

			panels.push({
				id: "q4-eur",
				title: dev.q4PanelEur,
				unitLabel: fsCopy.units.EUR,
				yTicks: buildZeroBaselineTicks(eurVals, "EUR", locale),
				series: eurSeries,
				breaks: dedupBreakMarkers(overviewBreaks, firstYear, lastYear),
				gapYears: [],
			});
		}

		// Bottom panel: EUR per resident (Wegweiser 2006–2024, breaks 2013 & 2022)
		if (hasPerResidentQ4) {
			const prSeries: HistorySeries[] = [];
			const prVals: number[] = [];
			if (keyGrantsPerResSeries && keyGrantsPerResMap.size > 0) {
				const label = seriesLabel(keyGrantsPerResSeries, locale);
				for (const v of keyGrantsPerResMap.values()) prVals.push(v);
				prSeries.push({
					id: keyGrantsPerResSeries.code,
					label,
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
								markAlt: `${label}, ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${label}, ${fill(fsCopy.slotMissingAlt, { year })}`,
						};
					}),
				});
			}
			if (levyPerResSeries && levyPerResMap.size > 0) {
				const label = seriesLabel(levyPerResSeries, locale);
				for (const v of levyPerResMap.values()) prVals.push(v);
				prSeries.push({
					id: levyPerResSeries.code,
					label,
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
								markAlt: `${label}, ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
							};
						}
						return {
							year,
							value: null,
							display: null,
							exact: null,
							markAlt: `${label}, ${fill(fsCopy.slotMissingAlt, { year })}`,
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

		// Shared-year difference between overview (rounded to 1,000 EUR) and exact annual accounts.
		let sharedYearDiffNote: string | null = null;
		const q4SharedYears = [...kgOv.res.keys()]
			.filter((yr) => kgAccMap.has(yr) && dlOv.res.has(yr) && dlAccMap.has(yr))
			.sort((a, b) => b - a);
		if (q4SharedYears.length > 0) {
			const yr = q4SharedYears[0];
			const kgOvVal = kgOv.res.get(yr);
			const dlOvVal = dlOv.res.get(yr);
			const kgAccVal = kgAccMap.get(yr);
			const dlAccVal = dlAccMap.get(yr);
			if (kgOvVal !== undefined && dlOvVal !== undefined && kgAccVal !== undefined && dlAccVal !== undefined) {
				const kgLbl = keyGrantsOvLine ? taxOverviewLabel(keyGrantsOvLine, locale) : dev.fallbackLabels.keyGrants;
				const dlLbl = districtLevyOvLine
					? taxOverviewLabel(districtLevyOvLine, locale)
					: dev.fallbackLabels.districtLevy;
				sharedYearDiffNote = fill(dev.q4SharedYearDiff, {
					year: yr,
					overviewSummary: `${kgLbl} ${formatEuroExact(kgOvVal, locale)}, ${dlLbl} ${formatEuroExact(dlOvVal, locale)}`,
					accountsSummary: `${kgLbl} ${formatEuroExact(kgAccVal, locale)}, ${dlLbl} ${formatEuroExact(dlAccVal, locale)}`,
				});
			}
		}

		// Computed sentence strictly inside the unbroken post-2019 Doppik span (NEVER across 2019 break).
		const ovBreakYears = overviewBreaks.map((b) => b.year);
		const kgTail = computeUnbrokenTail(
			[...kgOv.res.entries()].map(([year, value]) => ({ year, value })),
			ovBreakYears,
		);
		const dlTail = computeUnbrokenTail(
			[...dlOv.res.entries()].map(([year, value]) => ({ year, value })),
			ovBreakYears,
		);

		let sentence = "";
		if (
			kgTail.from &&
			kgTail.to &&
			dlTail.from &&
			dlTail.to &&
			kgTail.hasSpan &&
			kgTail.from.year === dlTail.from.year &&
			kgTail.to.year === dlTail.to.year &&
			kgTail.breakYear !== null
		) {
			sentence = fill(dev.q4SentencePostBreak, {
				breakYear: kgTail.breakYear,
				fromYear: kgTail.from.year,
				toYear: kgTail.to.year,
				grantsFrom: formatEuroShort(kgTail.from.value, locale),
				grantsTo: formatEuroShort(kgTail.to.value, locale),
				levyFrom: formatEuroShort(dlTail.from.value, locale),
				levyTo: formatEuroShort(dlTail.to.value, locale),
			});
		} else if (kgTail.to && dlTail.to) {
			sentence = fill(dev.q4SentenceLatestOnly, {
				toYear: kgTail.to.year,
				grantsTo: formatEuroShort(kgTail.to.value, locale),
				levyTo: formatEuroShort(dlTail.to.value, locale),
			});
		}
		if (kgOv.plan.size > 0 && dlOv.plan.size > 0) {
			const planYear = Math.max(...kgOv.plan.keys());
			const gp = kgOv.plan.get(planYear);
			const dp = dlOv.plan.get(planYear);
			if (gp !== undefined && dp !== undefined) {
				sentence += fill(dev.q4SentencePlanAddendum, {
					planYear,
					grantsPlan: formatEuroShort(gp, locale),
					levyPlan: formatEuroShort(dp, locale),
				});
			}
		}
		if (keyGrantsPerResMap.size > 0 && levyPerResMap.size > 0) {
			const prYears = [...keyGrantsPerResMap.keys()].filter((y) => levyPerResMap.has(y)).sort((a, b) => b - a);
			if (prYears.length > 0) {
				const yr = prYears[0];
				const kgPr = keyGrantsPerResMap.get(yr);
				const lvPr = levyPerResMap.get(yr);
				if (kgPr !== undefined && lvPr !== undefined) {
					sentence += fill(dev.q4SentencePerResAddendum, {
						year: yr,
						grantsPerRes: formatStatValue(kgPr, "EUR_per_resident", locale).display,
						levyPerRes: formatStatValue(lvPr, "EUR_per_resident", locale).display,
					});
				}
			}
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
			csvHeaders.push(`${dev.q4ColKeyGrantsOverview} (EUR)`);
			csvHeaders.push(`${dev.q4ColDistrictLevyOverview} (EUR)`);
			csvHeaders.push(`${dev.q4ColTradeLevyOverview} (EUR)`);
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

		districtStateSection = {
			heading: dev.q4Heading,
			sentence,
			chart: {
				captionTitle: fill(dev.q4ChartTitle, { firstYear: q4Min, lastYear: q4Max }),
				description: sentence,
				altSentence: sentence,
				years: yearsAsc,
				panels,
				breakNotes: q4BreakNotes,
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
