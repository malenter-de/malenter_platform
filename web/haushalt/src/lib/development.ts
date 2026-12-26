// Pure domain helpers and view-model builder for the official-statistics
// sections of `/verlauf/` and `/en/trend/`: four long series on
// one shared year axis with documented breaks, explicit gaps (never 0),
// zero baselines for amounts, separate markers for distinct sources and
// planned values, and computed sentences that never compare across a break.
//
// Reads all series selections, source transitions, breaks, gaps, unbroken tails
// and same-dataset diffs directly from `FinanceStats.history` (`finanzstatistik`)
// and `SeriesList.tax_and_levy_history` (`haushalt`), joining the two separate
// datasets here solely by regional key, canonical subject and fiscal year.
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
import {
	type AccountingSwitchConfig,
	type Budget,
	type BudgetTaxLevyLine,
	FINANCE_STATS_REFREEZE_HINT,
	type FinanceIndicatorSeries,
	type FinanceStats,
	type FiscalYearValue,
	type Population,
	type SeriesBreak,
	type SeriesList,
} from "./api/index.ts";
import { canonicalIncomeKindView, canonicalYearView, getNavigableYears } from "./budget.ts";
import { type ChartSlot, INCOME_SLOT, incomeColour, type ShadeStep, shadeForRank } from "./colours.ts";
import {
	type BreakNoteEntry,
	buildCombinedTaxRates,
	buildFinanceStatsSourceFiles,
	type ChartYTick,
	deduplicateAxisTicks,
	extractSeriesBreaks,
	type FinanceStatsSourceCard,
	type FormattedStatValue,
	formatExactCsvValue,
	formatStatValue,
	mergeBreakNotes,
	parseExactDecimal,
	populationCensusBreakMarks,
	type ResolvedSeriesBreak,
	readPointExactNumber,
	type TaxRatesChartModel,
} from "./finance-stats.ts";
import { formatDate, formatEuroExact, formatEuroShort } from "./format.ts";
import { isNoAttributionLicence, resolveLicence } from "./licences.ts";
import { fill } from "./text.ts";

/** Shared SVG geometry constants so every long-series chart on `/verlauf/` aligns every year directly below itself. */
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
	sourceKeys: readonly string[];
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
	sourceKeys: readonly string[];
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
	sourceKeys: readonly string[];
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
	sourceKeys: readonly string[];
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

function formatSignedEuroDiff(diff: number, locale: Locale): string {
	if (diff > 0) return `+${formatEuroExact(diff, locale)}`;
	return formatEuroExact(diff, locale);
}

function seriesLabel(series: FinanceIndicatorSeries, locale: Locale): string {
	return locale === "de" ? series.label_de : series.label_en;
}

function budgetLineLabel(line: BudgetTaxLevyLine, locale: Locale): string {
	return locale === "de" ? line.label_de : line.label_en;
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

function extractBudgetHistoryBreaks(breaks: readonly SeriesBreak[] | undefined, locale: Locale): ResolvedSeriesBreak[] {
	if (!breaks || breaks.length === 0) return [];
	const dev = copy[locale].development;
	const out: ResolvedSeriesBreak[] = [];
	const seen = new Set<string>();
	for (const brk of [...breaks].sort((a, b) => a.fiscal_year - b.fiscal_year)) {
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

function resolvePerResidentBreaks(
	series: FinanceIndicatorSeries | null,
	population: Population | null,
	locale: Locale,
): ResolvedSeriesBreak[] {
	if (!series) return [];
	const docBreaks = extractSeriesBreaks(series, locale);
	if (docBreaks.length > 0) return docBreaks;
	return populationCensusBreakMarks(
		series.values.map((v) => v.fiscal_year),
		series.unit,
		population,
		locale,
	).map((m) => ({ year: m.year, kind: "population_basis" as const, label: m.label, text: m.label }));
}

function pointMap(series: FinanceIndicatorSeries | null | undefined): Map<number, FiscalYearValue> {
	const map = new Map<number, FiscalYearValue>();
	if (!series) return map;
	for (const pt of series.values) map.set(pt.fiscal_year, pt);
	return map;
}

export interface PrepareDevelopmentInput {
	financeStats: FinanceStats;
	population: Population | null;
	budget: Budget;
	series: SeriesList | null;
	accountingSwitch: AccountingSwitchConfig | null;
	locale: Locale;
	/** Whether the newest navigable year's income page renders the levies section (`#kreis-und-land` / `#district-and-state`). */
	hasIncomeLevies?: boolean;
}

interface TaxDisplayStyle {
	subject: "property_tax_b" | "trade_tax" | "income_tax" | "turnover_tax";
	fallbackKey: "propertyTaxB" | "tradeTax" | "incomeTax" | "turnoverTax";
	shadeRank: number;
	lineStyle: "solid" | "dashed" | "dotted";
	markerShape: "circle" | "square" | "diamond" | "triangle";
}

const TAX_DISPLAY_STYLES: readonly TaxDisplayStyle[] = [
	{
		subject: "property_tax_b",
		fallbackKey: "propertyTaxB",
		shadeRank: 0,
		lineStyle: "solid",
		markerShape: "circle",
	},
	{
		subject: "trade_tax",
		fallbackKey: "tradeTax",
		shadeRank: 2,
		lineStyle: "dashed",
		markerShape: "square",
	},
	{
		subject: "income_tax",
		fallbackKey: "incomeTax",
		shadeRank: 4,
		lineStyle: "solid",
		markerShape: "diamond",
	},
	{
		subject: "turnover_tax",
		fallbackKey: "turnoverTax",
		shadeRank: 1,
		lineStyle: "dotted",
		markerShape: "triangle",
	},
];

/** Prepare the build-time official-statistics view model for `/verlauf/` and `/en/trend/`. */
export function prepareDevelopmentPageModel(input: PrepareDevelopmentInput): DevelopmentPageModel {
	const { financeStats, population, budget, series, accountingSwitch, locale } = input;
	if (!financeStats.history) {
		throw new Error(
			`Finance-statistics answer for ${financeStats.area.ars} is missing history. ${FINANCE_STATS_REFREEZE_HINT}`,
		);
	}
	const history = financeStats.history;
	const t = copy[locale];
	const dev = t.development;
	const fsCopy = t.financeStats;

	resolveLicence(financeStats.release.licence);
	const municipality = financeStats.area.name;
	const byCode = new Map(financeStats.indicators.map((ind) => [ind.code, ind]));
	const sourcesByKey = new Map(financeStats.sources.map((s) => [s.key, s]));
	const budgetHistory = series?.tax_and_levy_history ?? null;
	const budgetLineBySubject = new Map<string, BudgetTaxLevyLine>();
	for (const ln of budgetHistory?.lines ?? []) {
		if (ln.subject) budgetLineBySubject.set(ln.subject, ln);
	}
	const overviewBreaks = extractBudgetHistoryBreaks(budgetHistory?.breaks, locale);

	// 1. Collect one shared continuous year axis spanning both datasets shown on the page.
	const allYears: number[] = [];
	if (history.year_span.years.length > 0) {
		allYears.push(history.year_span.first_year, history.year_span.last_year);
	}
	for (const ln of budgetHistory?.lines ?? []) {
		for (const pt of ln.overview_results) allYears.push(pt.fiscal_year);
		for (const pt of ln.overview_plans) allYears.push(pt.fiscal_year);
		for (const pt of ln.accounts_results) allYears.push(pt.fiscal_year);
	}

	const budgetYears = (budget.years ?? []).map((fy) => fy.fiscal_year);
	const fallbackYear = budgetYears.length > 0 ? Math.min(...budgetYears) : 0;
	const firstYear = allYears.length > 0 ? Math.min(...allYears) : fallbackYear;
	const lastYear = allYears.length > 0 ? Math.max(...allYears) : firstYear;
	const yearsAsc: number[] = [];
	if (allYears.length > 0) {
		for (let y = firstYear; y <= lastYear; y++) yearsAsc.push(y);
	}

	// Build sources cards for `#quelle` straight from `financeStats.sources[].files`.
	const sources: FinanceStatsSourceCard[] = financeStats.sources.map((src) => {
		const licenceInfo = resolveLicence(src.licence);
		const isCc0 = isNoAttributionLicence(src.licence);
		const licenceTemplate = isCc0 ? fsCopy.sourceCc0Note : fsCopy.sourceLicenceLabel;
		const resolvedFiles = buildFinanceStatsSourceFiles(src, locale);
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
	const resolvedTaxesKind: KindRouteRef | null = budgetHistory?.taxes_kind ?? null;
	const incomeTaxesHref =
		newestNavYear !== null && resolvedTaxesKind !== null
			? incomeKindRoute(
					locale,
					newestNavYear.fiscal_year,
					resolvedTaxesKind,
					canonicalIncomeKindView(newestNavYear, "default"),
				)
			: null;
	const incomeLeviesHref = incomeOverviewHref
		? input.hasIncomeLevies === false
			? incomeOverviewHref
			: `${incomeOverviewHref}#${t.income.levies.sectionId}`
		: null;

	// =========================================================================
	// Question 1: Debts (driven by `financeStats.history.debt`)
	// =========================================================================
	const debtHist = history.debt;
	const debtTotal = debtHist.total_code ? (byCode.get(debtHist.total_code) ?? null) : null;
	const debtNonPublic = debtHist.non_public_code ? (byCode.get(debtHist.non_public_code) ?? null) : null;
	const primaryDebtPerRes = debtHist.per_resident_code ? (byCode.get(debtHist.per_resident_code) ?? null) : null;
	const debtStatPerRes = debtHist.per_resident_total_source_code
		? (byCode.get(debtHist.per_resident_total_source_code) ?? null)
		: null;
	const debtWegweiser = debtHist.per_resident_other_source_code
		? (byCode.get(debtHist.per_resident_other_source_code) ?? null)
		: null;
	// Draw the single primary per-resident series chosen by `finanzstatistik`.
	const drawnPerResSeries = primaryDebtPerRes;

	let debtSection: DebtHistorySection | null = null;
	if (debtTotal || debtWegweiser || debtStatPerRes) {
		const totalPtMap = pointMap(debtTotal);
		const nonPublicPtMap = pointMap(debtNonPublic);
		const wegPtMap = pointMap(debtWegweiser);
		const statPerResPtMap = pointMap(debtStatPerRes);
		const drawnPerResPtMap = pointMap(drawnPerResSeries);

		const totalSpan = seriesSpan([...totalPtMap.keys()]);
		const nonPublicSpan = seriesSpan([...nonPublicPtMap.keys()]);
		const wegSpan = seriesSpan([...wegPtMap.keys()]);
		const statPerResSpan = seriesSpan([...statPerResPtMap.keys()]);

		const totalGaps = debtTotal?.summary?.gap_years ?? [];
		const drawnPerResGaps = drawnPerResSeries?.summary?.gap_years ?? [];

		const totalBreaks = extractSeriesBreaks(debtTotal, locale);
		const nonPublicBreaks = extractSeriesBreaks(debtNonPublic, locale);
		const wegBreaks = resolvePerResidentBreaks(debtWegweiser, population, locale);
		const statPerResBreaks = extractSeriesBreaks(debtStatPerRes, locale);
		const drawnPerResBreaks =
			drawnPerResSeries === debtWegweiser ? wegBreaks : resolvePerResidentBreaks(drawnPerResSeries, population, locale);

		const allDebtBreakNotes = mergeBreakNotes([totalBreaks, nonPublicBreaks, wegBreaks, statPerResBreaks]);
		const debtBreaksByYear = new Map<number, string[]>();
		for (const bn of allDebtBreakNotes) {
			const list = debtBreaksByYear.get(bn.year) ?? [];
			list.push(bn.text);
			debtBreaksByYear.set(bn.year, list);
		}

		// Chart break notes cover ONLY drawn panels and carry ONE note per year.
		const drawnDebtBreakNotesRaw = mergeBreakNotes([totalBreaks, drawnPerResBreaks]);
		const seenDebtChartBreakYear = new Set<number>();
		const drawnDebtBreakNotes = drawnDebtBreakNotesRaw.filter((bn) => {
			if (seenDebtChartBreakYear.has(bn.year)) return false;
			seenDebtChartBreakYear.add(bn.year);
			return true;
		});

		const panels: HistoryChartPanel[] = [];
		if (debtTotal && totalPtMap.size > 0) {
			const totalLabel = seriesLabel(debtTotal, locale);
			const totalUnit = fsCopy.units.EUR;
			const gapSet = new Set(totalGaps);
			panels.push({
				id: "debt-eur",
				title: dev.q1PanelTotal,
				unitLabel: totalUnit,
				yTicks: buildZeroBaselineTicks(
					[...totalPtMap.values()].map((p) => readPointExactNumber(p)),
					"EUR",
					locale,
				),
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
							const pt = totalPtMap.get(year);
							if (pt !== undefined) {
								const val = readPointExactNumber(pt);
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

		if (drawnPerResSeries && drawnPerResPtMap.size > 0) {
			const pLabel = seriesLabel(drawnPerResSeries, locale);
			const pUnit = fsCopy.units.EUR_per_resident;
			const gapSet = new Set(drawnPerResGaps);
			const perResValues = [...drawnPerResPtMap.values()].map((p) => readPointExactNumber(p));
			panels.push({
				id: "debt-per-resident",
				title: dev.q1PanelPerResident,
				unitLabel: pUnit,
				yTicks: buildZeroBaselineTicks(perResValues, "EUR_per_resident", locale),
				breaks: dedupBreakMarkers(drawnPerResBreaks, firstYear, lastYear),
				gapYears: drawnPerResGaps,
				series: [
					{
						id: drawnPerResSeries.code,
						label: dev.q1PanelPerResident,
						unitLabel: pUnit,
						colorSlot: "neutral",
						colorShade: shadeForRank(0),
						lineStyle: "solid",
						markerShape: "circle",
						seriesKind: "stat",
						connectLine: true,
						breakYears: [...new Set(drawnPerResBreaks.map((b) => b.year))],
						gapYears: drawnPerResGaps,
						points: yearsAsc.map((year) => {
							const pt = drawnPerResPtMap.get(year);
							if (pt !== undefined) {
								const val = readPointExactNumber(pt);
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
					},
				],
			});
		}

		// Shared-year difference between primary and secondary per-resident debt straight from the API.
		let sharedYearDiffNote: string | null = null;
		const prDiff = debtHist.shared_year_diff;
		if (prDiff) {
			const wFmt = formatStatValue(
				parseExactDecimal(prDiff.value_a_exact, prDiff.value_a_cents),
				"EUR_per_resident",
				locale,
			);
			const sFmt = formatStatValue(
				parseExactDecimal(prDiff.value_b_exact, prDiff.value_b_cents),
				"EUR_per_resident",
				locale,
			);
			const diffFmt = formatStatValue(
				parseExactDecimal(prDiff.abs_diff_exact, prDiff.abs_diff_cents),
				"EUR_per_resident",
				locale,
			);
			const pubA = sourcesByKey.get(prDiff.series_a_source_key)?.publisher ?? prDiff.series_a_source_key;
			const pubB = sourcesByKey.get(prDiff.series_b_source_key)?.publisher ?? prDiff.series_b_source_key;
			sharedYearDiffNote = fill(dev.q1SharedYearDiff, {
				year: prDiff.fiscal_year,
				seriesA: pubA,
				valA: wFmt.exact,
				seriesB: pubB,
				valB: sFmt.exact,
				diff: diffFmt.exact,
			});
		}

		// Non-public-only years straight from `financeStats.history.debt.non_public_only_years`.
		const npOnlyYears = debtHist.non_public_only_years;
		const nonPublicNote =
			npOnlyYears.length > 0
				? fill(dev.q1NonPublicNote, {
						years: npOnlyYears.join(", "),
						details: npOnlyYears
							.map((y) => {
								const pt = nonPublicPtMap.get(y);
								return `${y}: ${formatEuroShort(pt ? readPointExactNumber(pt) : 0, locale)}`;
							})
							.join(", "),
					})
				: null;

		// Sentence strictly from `sentenceSeries.summary.unbroken_tail`, further bounded
		// by cross-dataset `population.censuses` breaks marked on the per-resident chart
		// so the lead sentence never compares across a break shown on the chart.
		const sentenceSeries = debtHist.sentence_series_code ? (byCode.get(debtHist.sentence_series_code) ?? null) : null;
		const primaryUnit = sentenceSeries?.unit === "EUR" ? "EUR" : "EUR_per_resident";
		const tail = sentenceSeries?.summary?.unbroken_tail ?? null;
		let sentenceFrom: { fiscal_year: number; value_exact: string; value_cents?: number | null } | null =
			tail?.from ?? null;
		const sentenceTo = tail?.to ?? null;
		let sentenceHasSpan = Boolean(tail?.has_span);
		if (tail && sentenceSeries && primaryUnit === "EUR_per_resident" && drawnPerResBreaks.length > 0) {
			const crossingBreaks = drawnPerResBreaks
				.map((b) => b.year)
				.filter((y) => y > tail.from.fiscal_year && y <= tail.to.fiscal_year);
			if (crossingBreaks.length > 0) {
				const latestBreak = Math.max(...crossingBreaks);
				const afterBreak = [...sentenceSeries.values]
					.sort((a, b) => a.fiscal_year - b.fiscal_year)
					.find((pt) => pt.fiscal_year >= latestBreak);
				if (afterBreak && afterBreak.fiscal_year < tail.to.fiscal_year) {
					sentenceFrom = {
						fiscal_year: afterBreak.fiscal_year,
						value_exact: afterBreak.value_exact ?? String(readPointExactNumber(afterBreak)),
						value_cents: afterBreak.value_cents,
					};
					sentenceHasSpan = true;
				} else {
					sentenceHasSpan = false;
				}
			}
		}
		const perResDisplay =
			debtHist.sentence_per_resident_exact !== null
				? formatStatValue(
						parseExactDecimal(debtHist.sentence_per_resident_exact, debtHist.sentence_per_resident_cents),
						"EUR_per_resident",
						locale,
					).display
				: null;

		let sentence = "";
		if (sentenceHasSpan && sentenceFrom && sentenceTo) {
			const fromAmt = formatStatValue(
				parseExactDecimal(sentenceFrom.value_exact, sentenceFrom.value_cents),
				primaryUnit,
				locale,
				{ shortEur: primaryUnit === "EUR" },
			).display;
			const toAmt = formatStatValue(
				parseExactDecimal(sentenceTo.value_exact, sentenceTo.value_cents),
				primaryUnit,
				locale,
				{
					shortEur: primaryUnit === "EUR",
				},
			).display;
			sentence = perResDisplay
				? fill(dev.q1SentenceWithPerRes, {
						municipality,
						toYear: sentenceTo.fiscal_year,
						toAmount: toAmt,
						perResAmount: perResDisplay,
						fromYear: sentenceFrom.fiscal_year,
						fromAmount: fromAmt,
					})
				: fill(dev.q1SentenceSpanOnly, {
						municipality,
						toYear: sentenceTo.fiscal_year,
						toAmount: toAmt,
						fromYear: sentenceFrom.fiscal_year,
						fromAmount: fromAmt,
					});
		} else if (sentenceTo) {
			const toAmt = formatStatValue(
				parseExactDecimal(sentenceTo.value_exact, sentenceTo.value_cents),
				primaryUnit,
				locale,
				{
					shortEur: primaryUnit === "EUR",
				},
			).display;
			sentence = perResDisplay
				? fill(dev.q1SentenceLatestWithPerRes, {
						municipality,
						toYear: sentenceTo.fiscal_year,
						toAmount: toAmt,
						perResAmount: perResDisplay,
					})
				: fill(dev.q1SentenceLatestOnly, { municipality, toYear: sentenceTo.fiscal_year, toAmount: toAmt });
		}

		// Table + CSV spanning only years with any debt data.
		const debtYearsAll = [
			...totalPtMap.keys(),
			...nonPublicPtMap.keys(),
			...wegPtMap.keys(),
			...statPerResPtMap.keys(),
		];
		const debtMin = Math.min(...debtYearsAll);
		const debtMax = Math.max(...debtYearsAll);
		const debtYearsAsc: number[] = [];
		for (let y = debtMin; y <= debtMax; y++) debtYearsAsc.push(y);

		const tableRows: DebtHistoryTableRow[] = debtYearsAsc.map((year) => {
			const tp = totalPtMap.get(year);
			const npp = nonPublicPtMap.get(year);
			const wp = wegPtMap.get(year);
			const sp = statPerResPtMap.get(year);
			return {
				year,
				totalEur: buildHistoryCell(year, tp ? readPointExactNumber(tp) : undefined, "EUR", locale, totalSpan),
				nonPublicEur: buildHistoryCell(year, npp ? readPointExactNumber(npp) : undefined, "EUR", locale, nonPublicSpan),
				wegweiserPerResident: buildHistoryCell(
					year,
					wp ? readPointExactNumber(wp) : undefined,
					"EUR_per_resident",
					locale,
					wegSpan,
				),
				statOfficePerResident: buildHistoryCell(
					year,
					sp ? readPointExactNumber(sp) : undefined,
					"EUR_per_resident",
					locale,
					statPerResSpan,
				),
				breakNotes: debtBreaksByYear.get(year) ?? [],
			};
		});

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
			if (debtTotal) {
				const pt = totalPtMap.get(year);
				row.push(pt ? formatExactCsvValue(pt) : "");
			}
			if (debtNonPublic) {
				const pt = nonPublicPtMap.get(year);
				row.push(pt ? formatExactCsvValue(pt) : "");
			}
			if (debtWegweiser) {
				const pt = wegPtMap.get(year);
				row.push(pt ? formatExactCsvValue(pt) : "");
			}
			if (debtStatPerRes) {
				const pt = statPerResPtMap.get(year);
				row.push(pt ? formatExactCsvValue(pt) : "");
			}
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
				hasGapLabels: totalGaps.length > 0 || drawnPerResGaps.length > 0,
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
			sourceKeys: [
				...new Set(
					[debtTotal, debtNonPublic, debtWegweiser, debtStatPerRes]
						.filter((s): s is FinanceIndicatorSeries => Boolean(s))
						.map((s) => s.source_key),
				),
			],
			csvHref: buildCsvHref(csvHeaders, csvRows),
			csvFileName: developmentCsvFileName(locale, "debt"),
		};
	}

	// =========================================================================
	// Question 2: Taxes (joining `financeStats.history.taxes` with `series.tax_and_levy_history` by subject & year)
	// =========================================================================
	const taxesHist = history.taxes;
	const taxStatCodeBySubject = new Map(taxesHist.series.map((s) => [s.subject, s.code]));
	const sharedTaxesSeries = taxesHist.shared_taxes_code ? (byCode.get(taxesHist.shared_taxes_code) ?? null) : null;
	const fallbackLabelBySubject: Record<string, string> = {
		property_tax_b: dev.fallbackLabels.propertyTaxB,
		trade_tax: dev.fallbackLabels.tradeTax,
		income_tax: dev.fallbackLabels.incomeTax,
		turnover_tax: dev.fallbackLabels.turnoverTax,
	};

	const resolvedTaxSpecs = TAX_DISPLAY_STYLES.map((style) => {
		const statCode = taxStatCodeBySubject.get(style.subject);
		const statSeries = statCode ? (byCode.get(statCode) ?? null) : null;
		const budgetLine = budgetLineBySubject.get(style.subject) ?? null;
		const statPtMap = pointMap(statSeries);
		const accMap = new Map((budgetLine?.accounts_results ?? []).map((p) => [p.fiscal_year, p.amount_eur]));
		const ovResultMap = new Map((budgetLine?.overview_results ?? []).map((p) => [p.fiscal_year, p.amount_eur]));
		const ovPlanMap = new Map((budgetLine?.overview_plans ?? []).map((p) => [p.fiscal_year, p.amount_eur]));
		const label = statSeries
			? seriesLabel(statSeries, locale)
			: budgetLine
				? budgetLineLabel(budgetLine, locale)
				: dev.fallbackLabels[style.fallbackKey];
		return { style, statSeries, budgetLine, statPtMap, accMap, ovResultMap, ovPlanMap, label };
	});

	const hasAnyTaxEurData = resolvedTaxSpecs.some(
		(r) => r.statPtMap.size > 0 || r.accMap.size > 0 || r.ovResultMap.size > 0 || r.ovPlanMap.size > 0,
	);

	let taxesSection: TaxHistorySection | null = null;
	if (hasAnyTaxEurData) {
		const taxSeriesList: HistorySeries[] = [];
		const allTaxEurVals: number[] = [];
		const taxChartBreakLists: ResolvedSeriesBreak[][] = [];
		const taxTableBreakLists: ResolvedSeriesBreak[][] = [];
		if (overviewBreaks.length > 0 && resolvedTaxSpecs.some((r) => r.ovResultMap.size > 0 || r.ovPlanMap.size > 0)) {
			taxTableBreakLists.push(overviewBreaks);
		}

		// Cross-dataset join boundary: annual accounts are drawn from the last year shared with state statistics onward.
		const sharedTaxYears: number[] = [];
		for (const item of resolvedTaxSpecs) {
			for (const yr of item.statPtMap.keys()) {
				if (item.accMap.has(yr)) sharedTaxYears.push(yr);
			}
		}
		const lastSharedTaxYear = sharedTaxYears.length > 0 ? Math.max(...sharedTaxYears) : null;

		const preSplitInfo = taxesHist.shared_taxes_pre_split;
		const firstSplitYear = preSplitInfo?.split_year ?? null;
		const preSplitYearSet = new Set(preSplitInfo?.years ?? []);
		const sharedPreSplitPtMap = new Map<number, FiscalYearValue>();
		if (sharedTaxesSeries) {
			for (const pt of sharedTaxesSeries.values) {
				if (preSplitYearSet.has(pt.fiscal_year)) {
					sharedPreSplitPtMap.set(pt.fiscal_year, pt);
				}
			}
		}
		const sharedPreSplitFirstYear = preSplitInfo ? preSplitInfo.first_year : null;
		const sharedPreSplitLastYear = preSplitInfo ? preSplitInfo.last_year : null;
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
			const shortTaxName = dev.fallbackLabels[item.style.fallbackKey];
			const color = incomeColour(item.style.shadeRank);
			const shade = color.shade ?? shadeForRank(item.style.shadeRank);

			// 1. State statistics series (solid + filled).
			if (item.statPtMap.size > 0) {
				for (const pt of item.statPtMap.values()) allTaxEurVals.push(readPointExactNumber(pt));
				const gaps = item.statSeries?.summary?.gap_years ?? [];
				const gapSet = new Set(gaps);
				taxSeriesList.push({
					id: `${item.style.subject}-stat`,
					label: shortTaxName,
					unitLabel: fsCopy.units.EUR,
					colorSlot: color.slot,
					colorShade: shade,
					lineStyle: item.style.lineStyle,
					markerShape: item.style.markerShape,
					seriesKind: "stat",
					connectLine: true,
					breakYears: [...new Set(statBreaks.map((b) => b.year))],
					gapYears: gaps,
					points: yearsAsc.map((year) => {
						const pt = item.statPtMap.get(year);
						if (pt !== undefined) {
							const val = readPointExactNumber(pt);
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

			// 2. Annual accounts continuation (from lastSharedTaxYear onward).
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
					id: `${item.style.subject}-accounts`,
					label: `${shortTaxName} (${dev.kindAccounts})`,
					unitLabel: fsCopy.units.EUR,
					colorSlot: "neutral",
					colorShade: shadeForRank(item.style.shadeRank),
					lineStyle: "dashed",
					markerShape: item.style.markerShape,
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

			// 3. Planned values from `getSeries` (standalone outline mark, NEVER joined to results).
			if (item.ovPlanMap.size > 0) {
				hasPlanMarkers = true;
				for (const v of item.ovPlanMap.values()) allTaxEurVals.push(v);
				taxSeriesList.push({
					id: `${item.style.subject}-plan`,
					label: `${shortTaxName} (${dev.kindPlan})`,
					unitLabel: fsCopy.units.EUR,
					colorSlot: color.slot,
					colorShade: shade,
					lineStyle: "dotted",
					markerShape: item.style.markerShape,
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

		// Cross-dataset shared-year difference between state statistics (`finanzstatistik`)
		// and annual accounts (`haushalt`), joined by subject & fiscal year.
		let sharedYearDiffNote: string | null = null;
		if (lastSharedTaxYear !== null) {
			const parts: string[] = [];
			for (const item of resolvedTaxSpecs) {
				const statPt = item.statPtMap.get(lastSharedTaxYear);
				const accVal = item.accMap.get(lastSharedTaxYear);
				if (statPt !== undefined && accVal !== undefined) {
					const diffEur = accVal - Math.round(readPointExactNumber(statPt));
					parts.push(`${dev.fallbackLabels[item.style.fallbackKey]} ${formatSignedEuroDiff(diffEur, locale)}`);
				}
			}
			if (parts.length > 0) {
				sharedYearDiffNote = fill(dev.q2SharedYearDiffShort, {
					year: lastSharedTaxYear,
					details: parts.join(", "),
				});
			}
		}

		// Sentence uses pre-ranked lists from `haushalt` (`newest_accounts_tax_ranking`) and
		// `finanzstatistik` (`newest_stat_tax_ranking`), picking solely the newer fiscal year.
		const accRank = budgetHistory?.newest_accounts_tax_ranking ?? null;
		const statRank = taxesHist.newest_year_ranking ?? null;
		const newestPlanYear = budgetHistory?.newest_plan_tax_year ?? null;

		const useAccRanking =
			accRank !== null &&
			accRank.items.length >= 3 &&
			(statRank === null || accRank.fiscal_year >= statRank.fiscal_year);
		const sentenceYear = useAccRanking ? accRank.fiscal_year : (statRank?.fiscal_year ?? null);
		const sentenceItems = useAccRanking
			? accRank.items.map((item) => ({
					label: fallbackLabelBySubject[item.subject] ?? item.subject,
					amountShort: formatEuroShort(item.amount_eur, locale),
				}))
			: (statRank?.items ?? []).map((item) => ({
					label: fallbackLabelBySubject[item.subject] ?? item.subject,
					amountShort: formatEuroShort(parseExactDecimal(item.value_exact, item.value_cents), locale),
				}));

		let sentence = "";
		if (sentenceYear !== null && sentenceItems.length >= 3) {
			sentence = fill(dev.q2SentenceCombined, {
				year: sentenceYear,
				topLabel: sentenceItems[0].label,
				topAmount: sentenceItems[0].amountShort,
				secondLabel: sentenceItems[1].label,
				secondAmount: sentenceItems[1].amountShort,
				thirdLabel: sentenceItems[2].label,
				thirdAmount: sentenceItems[2].amountShort,
			});
			if (newestPlanYear !== null && newestPlanYear > sentenceYear) {
				sentence += fill(dev.q2SentencePlanHint, { planYear: newestPlanYear });
			}
		}
		sentence = sentence.trim();

		// Per-source table rows (keeps every source explicitly separated, never merged).
		const taxAllYears = [
			...resolvedTaxSpecs.flatMap((r) => [
				...r.statPtMap.keys(),
				...r.accMap.keys(),
				...r.ovResultMap.keys(),
				...r.ovPlanMap.keys(),
			]),
			...sharedPreSplitPtMap.keys(),
		];
		const taxMin = Math.min(...taxAllYears);
		const taxMax = Math.max(...taxAllYears);
		const firstStatSourceKey = resolvedTaxSpecs.find((r) => r.statSeries)?.statSeries?.source_key ?? "";
		const statSourcePub = firstStatSourceKey
			? (sourcesByKey.get(firstStatSourceKey)?.publisher ?? dev.statSourceLegend)
			: dev.statSourceLegend;

		const tableRows: TaxHistoryTableRow[] = [];
		const csvRows: string[][] = [];
		const hasAnyBreaks = taxBreakNotes.length > 0;
		const hasSharedCol = sharedPreSplitPtMap.size > 0 && sharedCombinedLabel !== null;

		const taxYearsAsc: number[] = [];
		for (let y = taxMin; y <= taxMax; y++) taxYearsAsc.push(y);

		for (const yr of taxYearsAsc) {
			const yearBreaks = taxBreaksByYear.get(yr) ?? [];

			// Row A: State statistics
			const hasStatInYear = resolvedTaxSpecs.some((r) => r.statPtMap.has(yr)) || sharedPreSplitPtMap.has(yr);
			if (hasStatInYear) {
				const vals: HistoryCell[] = resolvedTaxSpecs.map((r) => {
					const pt = r.statPtMap.get(yr);
					return buildHistoryCell(
						yr,
						pt ? readPointExactNumber(pt) : undefined,
						"EUR",
						locale,
						seriesSpan([...r.statPtMap.keys()]),
					);
				});
				const sharedPt = sharedPreSplitPtMap.get(yr);
				const sharedCell = buildHistoryCell(
					yr,
					sharedPt ? readPointExactNumber(sharedPt) : undefined,
					"EUR",
					locale,
					seriesSpan([...sharedPreSplitPtMap.keys()]),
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
					...resolvedTaxSpecs.map((r) => {
						const pt = r.statPtMap.get(yr);
						return pt ? formatExactCsvValue(pt) : "";
					}),
				];
				if (hasSharedCol) csvRow.push(sharedPt ? formatExactCsvValue(sharedPt) : "");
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

			// Row C: Tax overview result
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

			// Row D: Tax overview plan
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
			sourceKeys: [
				...new Set(
					[...resolvedTaxSpecs.map((r) => r.statSeries?.source_key), sharedTaxesSeries?.source_key].filter(
						(k): k is string => Boolean(k),
					),
				),
			],
			csvHref: buildCsvHref(csvHeaders, csvRows),
			csvFileName: developmentCsvFileName(locale, "taxes"),
			incomeTaxesHref,
			incomeOverviewHref,
			incomeLinkYear,
			budgetFirstYear,
		};
	}

	// =========================================================================
	// Question 3: Tax rates (combined statistics + bylaws from `financeStats.history.tax_rates`)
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
			sourceKeys: [...new Set((history.tax_rates?.series ?? []).flatMap((s) => s.points.map((pt) => pt.source_key)))],
			csvHref: buildCsvHref(rateCsvHeaders, rateCsvRows),
			csvFileName: developmentCsvFileName(locale, "tax-rates"),
		};
	}

	// =========================================================================
	// Question 4: District and state (per resident from `financeStats.history.district_state`; EUR from `getSeries`)
	// =========================================================================
	const dsHist = history.district_state;
	const keyGrantsPerResSeries = dsHist.key_grants_per_resident_code
		? (byCode.get(dsHist.key_grants_per_resident_code) ?? null)
		: null;
	const levyPerResSeries = dsHist.levy_per_resident_code ? (byCode.get(dsHist.levy_per_resident_code) ?? null) : null;
	const kgLine = budgetLineBySubject.get("key_grants") ?? null;
	const dlLine = budgetLineBySubject.get("district_levy") ?? null;
	const tlLine = budgetLineBySubject.get("trade_tax_levy") ?? null;

	const keyGrantsPerResPtMap = pointMap(keyGrantsPerResSeries);
	const levyPerResPtMap = pointMap(levyPerResSeries);

	const kgOvResMap = new Map((kgLine?.overview_results ?? []).map((p) => [p.fiscal_year, p.amount_eur]));
	const kgOvPlanMap = new Map((kgLine?.overview_plans ?? []).map((p) => [p.fiscal_year, p.amount_eur]));
	const kgOvOnlyMap = new Map((kgLine?.overview_only_results ?? []).map((p) => [p.fiscal_year, p.amount_eur]));
	const kgAccMap = new Map((kgLine?.accounts_results ?? []).map((p) => [p.fiscal_year, p.amount_eur]));

	const dlOvResMap = new Map((dlLine?.overview_results ?? []).map((p) => [p.fiscal_year, p.amount_eur]));
	const dlOvPlanMap = new Map((dlLine?.overview_plans ?? []).map((p) => [p.fiscal_year, p.amount_eur]));
	const dlOvOnlyMap = new Map((dlLine?.overview_only_results ?? []).map((p) => [p.fiscal_year, p.amount_eur]));
	const dlAccMap = new Map((dlLine?.accounts_results ?? []).map((p) => [p.fiscal_year, p.amount_eur]));

	const tlOvResMap = new Map((tlLine?.overview_results ?? []).map((p) => [p.fiscal_year, p.amount_eur]));
	const tlOvPlanMap = new Map((tlLine?.overview_plans ?? []).map((p) => [p.fiscal_year, p.amount_eur]));

	const hasPerResidentQ4 = keyGrantsPerResPtMap.size > 0 || levyPerResPtMap.size > 0;
	const hasOverviewEurQ4 = kgOvResMap.size > 0 || kgOvPlanMap.size > 0 || dlOvResMap.size > 0 || dlOvPlanMap.size > 0;
	const hasAccountsEurQ4 = kgAccMap.size > 0 || dlAccMap.size > 0;

	let districtStateSection: DistrictStateSection | null = null;
	if (hasPerResidentQ4 || hasOverviewEurQ4 || hasAccountsEurQ4) {
		const kgPerResBreaks = resolvePerResidentBreaks(keyGrantsPerResSeries, population, locale);
		const levyPerResBreaks = resolvePerResidentBreaks(levyPerResSeries, population, locale);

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

		if (hasOverviewEurQ4 || hasAccountsEurQ4) {
			const eurSeries: HistorySeries[] = [];
			const eurVals: number[] = [];
			const ovBreakYears = [...new Set(overviewBreaks.map((b) => b.year))];

			const kgShortLabel = dev.fallbackLabels.keyGrants;
			const dlShortLabel = dev.fallbackLabels.districtLevy;

			if (kgOvOnlyMap.size > 0) {
				for (const v of kgOvOnlyMap.values()) eurVals.push(v);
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
						const val = kgOvOnlyMap.get(year);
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
			if (dlOvOnlyMap.size > 0) {
				for (const v of dlOvOnlyMap.values()) eurVals.push(v);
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
						const val = dlOvOnlyMap.get(year);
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

			if (kgOvPlanMap.size > 0) {
				hasPlanMarkers = true;
				for (const v of kgOvPlanMap.values()) eurVals.push(v);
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
						const val = kgOvPlanMap.get(year);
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
			if (dlOvPlanMap.size > 0) {
				hasPlanMarkers = true;
				for (const v of dlOvPlanMap.values()) eurVals.push(v);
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
						const val = dlOvPlanMap.get(year);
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

		if (hasPerResidentQ4) {
			const prSeries: HistorySeries[] = [];
			const prVals: number[] = [];
			if (keyGrantsPerResSeries && keyGrantsPerResPtMap.size > 0) {
				const altName = seriesLabel(keyGrantsPerResSeries, locale);
				for (const pt of keyGrantsPerResPtMap.values()) prVals.push(readPointExactNumber(pt));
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
						const pt = keyGrantsPerResPtMap.get(year);
						if (pt !== undefined) {
							const val = readPointExactNumber(pt);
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
			if (levyPerResSeries && levyPerResPtMap.size > 0) {
				const altName = seriesLabel(levyPerResSeries, locale);
				for (const pt of levyPerResPtMap.values()) prVals.push(readPointExactNumber(pt));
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
						const pt = levyPerResPtMap.get(year);
						if (pt !== undefined) {
							const val = readPointExactNumber(pt);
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

		// Shared-year difference between overview and exact annual accounts straight from `getSeries`.
		let sharedYearDiffNote: string | null = null;
		const dsDiff = budgetHistory?.district_state_shared_year_diff ?? null;
		if (dsDiff && dsDiff.items.length > 0) {
			const dsLabelBySubject: Record<string, string> = {
				key_grants: dev.fallbackLabels.keyGrants,
				district_levy: dev.fallbackLabels.districtLevy,
			};
			const parts = dsDiff.items.map(
				(item) => `${dsLabelBySubject[item.subject] ?? item.subject} ${formatSignedEuroDiff(item.diff_eur, locale)}`,
			);
			sharedYearDiffNote = fill(dev.q4SharedYearDiff, { year: dsDiff.fiscal_year, details: parts.join(", ") });
		}

		// Sentence straight from `budgetHistory.district_state_summary` (precomputed post-break span).
		const dsSummary = budgetHistory?.district_state_summary ?? null;
		let sentence = "";
		if (
			dsSummary &&
			dsSummary.has_span &&
			dsSummary.from_year !== null &&
			dsSummary.to_year !== null &&
			dsSummary.key_grants_from_eur !== null &&
			dsSummary.key_grants_to_eur !== null &&
			dsSummary.district_levy_to_eur !== null
		) {
			sentence = fill(dev.q4SentencePostBreak, {
				municipality,
				fromYear: dsSummary.from_year,
				toYear: dsSummary.to_year,
				grantsFrom: formatEuroShort(dsSummary.key_grants_from_eur, locale),
				grantsTo: formatEuroShort(dsSummary.key_grants_to_eur, locale),
				levyTo: formatEuroShort(dsSummary.district_levy_to_eur, locale),
			});
		} else if (
			dsSummary &&
			dsSummary.to_year !== null &&
			dsSummary.key_grants_to_eur !== null &&
			dsSummary.district_levy_to_eur !== null
		) {
			sentence = fill(dev.q4SentenceLatestOnly, {
				municipality,
				toYear: dsSummary.to_year,
				grantsTo: formatEuroShort(dsSummary.key_grants_to_eur, locale),
				levyTo: formatEuroShort(dsSummary.district_levy_to_eur, locale),
			});
		} else {
			// Fallback to the newest official-statistics per-resident values already plotted in the chart & table.
			const latestKgYear = keyGrantsPerResPtMap.size > 0 ? Math.max(...keyGrantsPerResPtMap.keys()) : null;
			const latestLvYear = levyPerResPtMap.size > 0 ? Math.max(...levyPerResPtMap.keys()) : null;
			const sharedYear = latestKgYear !== null && latestLvYear !== null ? Math.min(latestKgYear, latestLvYear) : null;
			const sharedKg = sharedYear !== null ? keyGrantsPerResPtMap.get(sharedYear) : undefined;
			const sharedLv = sharedYear !== null ? levyPerResPtMap.get(sharedYear) : undefined;
			if (sharedYear !== null && sharedKg !== undefined && sharedLv !== undefined) {
				sentence = fill(dev.q4SentencePerResidentBoth, {
					year: sharedYear,
					municipality,
					grantsPerRes: formatStatValue(readPointExactNumber(sharedKg), "EUR_per_resident", locale).display,
					levyPerRes: formatStatValue(readPointExactNumber(sharedLv), "EUR_per_resident", locale).display,
				});
			} else if (latestKgYear !== null) {
				const pt = keyGrantsPerResPtMap.get(latestKgYear);
				if (pt !== undefined) {
					sentence = fill(dev.q4SentencePerResidentGrantsOnly, {
						year: latestKgYear,
						municipality,
						grantsPerRes: formatStatValue(readPointExactNumber(pt), "EUR_per_resident", locale).display,
					});
				}
			} else if (latestLvYear !== null) {
				const pt = levyPerResPtMap.get(latestLvYear);
				if (pt !== undefined) {
					sentence = fill(dev.q4SentencePerResidentLevyOnly, {
						year: latestLvYear,
						municipality,
						levyPerRes: formatStatValue(readPointExactNumber(pt), "EUR_per_resident", locale).display,
					});
				}
			}
		}
		sentence = sentence.trim();

		const q4AllYears = [
			...keyGrantsPerResPtMap.keys(),
			...levyPerResPtMap.keys(),
			...kgOvResMap.keys(),
			...kgOvPlanMap.keys(),
			...dlOvResMap.keys(),
			...dlOvPlanMap.keys(),
			...kgAccMap.keys(),
			...dlAccMap.keys(),
		];
		const q4Min = Math.min(...q4AllYears);
		const q4Max = Math.max(...q4AllYears);
		const q4YearsAsc: number[] = [];
		for (let y = q4Min; y <= q4Max; y++) q4YearsAsc.push(y);

		const kgOvAllMap = new Map([...kgOvResMap.entries(), ...kgOvPlanMap.entries()]);
		const dlOvAllMap = new Map([...dlOvResMap.entries(), ...dlOvPlanMap.entries()]);
		const tlOvAllMap = new Map([...tlOvResMap.entries(), ...tlOvPlanMap.entries()]);

		const kgPrSpan = seriesSpan([...keyGrantsPerResPtMap.keys()]);
		const lvPrSpan = seriesSpan([...levyPerResPtMap.keys()]);
		const kgOvSpan = seriesSpan([...kgOvAllMap.keys()]);
		const dlOvSpan = seriesSpan([...dlOvAllMap.keys()]);
		const tlOvSpan = seriesSpan([...tlOvAllMap.keys()]);
		const kgAccSpan = seriesSpan([...kgAccMap.keys()]);
		const dlAccSpan = seriesSpan([...dlAccMap.keys()]);

		const tableRows: DistrictStateTableRow[] = q4YearsAsc.map((year) => {
			const isPlan = kgOvPlanMap.has(year) || dlOvPlanMap.has(year) || tlOvPlanMap.has(year);
			const isRes = kgOvResMap.has(year) || dlOvResMap.has(year) || tlOvResMap.has(year);
			const kgPrPt = keyGrantsPerResPtMap.get(year);
			const lvPrPt = levyPerResPtMap.get(year);
			return {
				year,
				keyGrantsPerRes: buildHistoryCell(
					year,
					kgPrPt ? readPointExactNumber(kgPrPt) : undefined,
					"EUR_per_resident",
					locale,
					kgPrSpan,
				),
				levyPerRes: buildHistoryCell(
					year,
					lvPrPt ? readPointExactNumber(lvPrPt) : undefined,
					"EUR_per_resident",
					locale,
					lvPrSpan,
				),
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
				const kgPrPt = keyGrantsPerResPtMap.get(year);
				const lvPrPt = levyPerResPtMap.get(year);
				row.push(kgPrPt ? formatExactCsvValue(kgPrPt) : "");
				row.push(lvPrPt ? formatExactCsvValue(lvPrPt) : "");
			}
			if (hasOverviewEurQ4) {
				row.push(kgOvAllMap.has(year) ? String(kgOvAllMap.get(year)) : "");
				row.push(dlOvAllMap.has(year) ? String(dlOvAllMap.get(year)) : "");
				row.push(tlOvAllMap.has(year) ? String(tlOvAllMap.get(year)) : "");
				const isPlan = kgOvPlanMap.has(year) || dlOvPlanMap.has(year) || tlOvPlanMap.has(year);
				const isRes = kgOvResMap.has(year) || dlOvResMap.has(year) || tlOvResMap.has(year);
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
			sourceKeys: [
				...new Set(
					[keyGrantsPerResSeries, levyPerResSeries]
						.filter((s): s is FinanceIndicatorSeries => Boolean(s))
						.map((s) => s.source_key),
				),
			],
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
	const switchSource = accountingSwitch
		? ((locale === "de" ? accountingSwitch.sourceDe : accountingSwitch.sourceEn)?.trim() ?? "")
		: "";
	const whyNotBody = accountingSwitch?.doppikSince
		? switchSource
			? fill(dev.whyNotBodyWithSource, {
					year: sinceYear,
					date: formatDate(accountingSwitch.doppikSince, locale),
					source: switchSource,
				})
			: fill(dev.whyNotBody, {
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
