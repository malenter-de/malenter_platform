// Pure domain helpers and view-model builders for the standalone official
// finance-statistics dataset (`finanzstatistik`). Primary series selection,
// source transitions, breaks, spans, extrema, comparisons and exact amounts
// come directly from the API answer (`FinanceStats.history` and
// `FinanceIndicatorSeries`), never from portal lists or regexes.
// Uses only `--hh-whole` ("neutral") for debt/spending and `--hh-income`
// (`INCOME_SLOT` / `incomeColour`) for revenue and tax rates.
// Touches no filesystem or network.

import type { OverviewChartSlotInput } from "../components/YearsOverviewChart.svelte";
import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { financeStatsCsvFileName, tableCsvDataHref, urlHost } from "../i18n/routes.ts";
import {
	FINANCE_STATS_REFREEZE_HINT,
	type FinanceIndicatorSeries,
	type FinanceIndicatorUnit,
	type FinanceSeriesBreak,
	type FinanceStats,
	type FinanceStatsHistory,
	type FinanceStatsSource,
	type FiscalYearValue,
	type Population,
} from "./api/index.ts";
import { type ChartSlot, INCOME_SLOT, incomeColour, type ShadeStep } from "./colours.ts";
import {
	formatEuroCents,
	formatEuroExact,
	formatEuroShort,
	formatPercentExact,
	formatPercentValue,
	formatSignedPercentExact,
	formatSignedPercentValue,
} from "./format.ts";
import { fileNameFromUrl, isNoAttributionLicence, type LicenceInfo, resolveLicence } from "./licences.ts";
import { fill } from "./text.ts";

/** Formatted value derived from an indicator's exact figure and unit. */
export interface FormattedStatValue {
	display: string;
	exact: string;
	unitLabel: string;
}

/** One census-break marker positioned at the start of `year`. */
export interface CensusBreakMark {
	year: number;
	label: string;
	kind?: FinanceSeriesBreak["kind"];
	text?: string;
}

/** One documented series break resolved verbatim from the API payload. */
export interface ResolvedSeriesBreak {
	year: number;
	kind: FinanceSeriesBreak["kind"];
	label: string;
	text: string;
}

/** One deduplicated break sentence displayed below a chart or table. */
export interface BreakNoteEntry {
	year: number;
	kind: FinanceSeriesBreak["kind"];
	text: string;
}

/** Pre-formatted y-axis reference tick for build-time SVG charts. */
export interface ChartYTick {
	value: number;
	label: string;
}

/** One publisher dataset file link for a finance-statistics source. */
export interface FinanceStatsSourceFileLink {
	url: string;
	label: string;
	host: string;
}

/** Prepared source attribution entry for the statistics page. */
export interface FinanceStatsSourceCard {
	key: string;
	title: string;
	publisher: string;
	address: string;
	host: string;
	licence: string;
	licenceInfo: LicenceInfo;
	isCc0: boolean;
	linkLabel: string;
	licenceTemplate: string;
	licenceNote: string;
	files: readonly FinanceStatsSourceFileLink[];
	filesSummary: string | null;
	changeNote: string;
}

/** Single-year debt-per-resident highlight for the start page card and year root line. */
export interface DebtHighlight {
	fiscalYear: number;
	value: number;
	formatted: string;
	exact: string;
	formattedWithUnit: string;
	exactWithUnit: string;
	totalFormatted: string | null;
	totalExact: string | null;
	totalSourcePublisher: string | null;
	indicatorLabel: string;
	unitLabel: string;
	sourcePublisher: string;
	sourceTitle: string;
	firstYear: number;
	lastYear: number;
	/** Earlier year from the API-declared unbroken tail (never crossing a break), when a span exists. */
	earlierYear: number | null;
	earlierFormatted: string | null;
	earlierExact: string | null;
	/** Direction from `earlierYear` to `fiscalYear` strictly within the unbroken tail. */
	direction: "up" | "down" | "same" | null;
}

/** Row of the folded debt table under the per-resident debt bar chart. */
export interface DebtTableRow {
	fiscalYear: number;
	wegweiserPerResident: FormattedStatValue | null;
	statOfficePerResident: FormattedStatValue | null;
	totalEur: FormattedStatValue | null;
	nonPublicEur: FormattedStatValue | null;
	breakNotes: readonly string[];
}

/** Bar chart + folded table model for core-budget debt per resident. */
export interface DebtChartModel {
	code: string;
	label: string;
	unitLabel: string;
	firstYear: number;
	lastYear: number;
	sentence: string;
	altSentence: string;
	colorSlot: ChartSlot;
	slots: readonly OverviewChartSlotInput[];
	censusBreaks: readonly CensusBreakMark[];
	breakNotes: readonly BreakNoteEntry[];
	tableBreakNotes: readonly BreakNoteEntry[];
	hasAnyBreaks: boolean;
	censusBreakNote: string | null;
	yTicks: readonly ChartYTick[];
	colWegweiserLabel: string | null;
	colStatOfficePerResidentLabel: string | null;
	colTotalEurLabel: string | null;
	colNonPublicEurLabel: string | null;
	perResidentDiffNote: string | null;
	tableRows: readonly DebtTableRow[];
	csvHref: string;
	csvFileName: string;
}

/** Row for core-budget total debt in euros from the statistical office. */
export interface EuroDebtTotalRow {
	fiscalYear: number;
	totalShort: string;
	totalExact: string;
	perResidentFormatted: string | null;
	perResidentExact: string | null;
	yoyFormatted: string | null;
	yoyExact: string | null;
	hasBreak: boolean;
}

/** Row for a year that reports non-public-sector debt only, never total debt. */
export interface EuroDebtNonPublicRow {
	fiscalYear: number;
	seriesLabel: string;
	amountShort: string;
	amountExact: string;
	note: string;
}

/** Model for the statistical office's debt-in-euros panel beside the per-resident series. */
export interface EuroDebtPanelModel {
	totalSeriesLabel: string | null;
	perResidentSeriesLabel: string | null;
	sourcePublisher: string;
	sourceTitle: string;
	sourceLicence: string;
	comparisonNote: string | null;
	nonPublicHeading: string | null;
	totalRows: readonly EuroDebtTotalRow[];
	nonPublicOnlyRows: readonly EuroDebtNonPublicRow[];
	breakNotes: readonly BreakNoteEntry[];
}

/** Model for one of the small per-resident key indicator bar charts. */
export interface SmallIndicatorChartModel {
	code: string;
	label: string;
	unitLabel: string;
	sentence: string;
	altSentence: string;
	colorSlot: ChartSlot;
	slots: readonly OverviewChartSlotInput[];
	censusBreaks: readonly CensusBreakMark[];
	breakNotes: readonly BreakNoteEntry[];
	yTicks: readonly ChartYTick[];
	latestYear: number;
	latestDisplay: string;
	latestExact: string;
	latestTag: string;
	sourcePublisher: string;
}

/** One data point on a step-chart series (null leaves a gap, never zero). */
export interface StepSeriesPoint {
	year: number;
	value: number | null;
	display: string | null;
	exact: string | null;
	markAlt: string;
	sourceKind?: "statistics" | "bylaw";
	sourceLabel?: string;
	page?: number;
}

/** One line series on the tax-rates step chart. */
export interface StepChartSeries {
	code: string;
	label: string;
	unitLabel: string;
	colorSlot: ChartSlot;
	colorShade: ShadeStep;
	lineStyle: "solid" | "dashed" | "dotted";
	markerShape: "circle" | "square" | "diamond";
	breakYears?: readonly number[];
	points: readonly StepSeriesPoint[];
}

/** Source transition marker on a combined statistics -> bylaw tax-rates chart. */
export interface TaxRatesSourceTransition {
	year: number;
	label: string;
	/** What the hollow marks after the change of source stand for. */
	markerLegend: string;
	note: string;
	statSource: string;
	bylawSource: string;
	statLastYear: number;
	bylawFirstYear: number;
	overlapYears: readonly number[];
	verifiedExact: boolean;
}

/** One row in the per-year tax-rates table naming the source for every year. */
export interface TaxRatesTableRow {
	year: number;
	values: readonly (FormattedStatValue | null)[];
	sourceLabel: string;
	sourceKind: "statistics" | "bylaw";
	breakNotes: readonly string[];
}

/** Model for the tax-rates (Hebesätze) step chart. */
export interface TaxRatesChartModel {
	firstYear: number;
	lastYear: number;
	captionTitle: string;
	leadBreakSentence: string | null;
	sentence: string;
	altSentence: string;
	years: readonly number[];
	yTicks: readonly ChartYTick[];
	series: readonly StepChartSeries[];
	breaks: readonly ResolvedSeriesBreak[];
	breakNotes: readonly BreakNoteEntry[];
	sourceTransition: TaxRatesSourceTransition | null;
	tableRows: readonly TaxRatesTableRow[];
}

/** One row in the folded complete table of all indicators and years. */
export interface AllIndicatorsTableRow {
	code: string;
	label: string;
	unitLabel: string;
	sourcePublisher: string;
	cells: readonly (FormattedStatValue | null)[];
	cellBreaks: readonly (string | null)[];
	breaksText: string | null;
}

/** Model for the folded full table of every indicator and year with CSV download. */
export interface AllIndicatorsTableModel {
	yearsAsc: readonly number[];
	rows: readonly AllIndicatorsTableRow[];
	hasAnyBreaks: boolean;
	csvHref: string;
	csvFileName: string;
}

/** One sentence for a key indicator whose reported values are all zero (no chart). */
export interface ZeroIndicatorNoteModel {
	code: string;
	label: string;
	firstYear: number;
	lastYear: number;
	sentence: string;
	sourcePublisher: string;
}

/** Complete build-time model for `/statistik/` and `/en/statistics/`. */
export interface FinanceStatsPageModel {
	firstYear: number;
	lastYear: number;
	indicatorsFirstYear: number;
	indicatorsLastYear: number;
	yearsAsc: readonly number[];
	yearsDesc: readonly number[];
	sources: readonly FinanceStatsSourceCard[];
	debtChart: DebtChartModel | null;
	debtZeroNote: ZeroIndicatorNoteModel | null;
	euroDebt: EuroDebtPanelModel | null;
	indicatorCharts: readonly SmallIndicatorChartModel[];
	zeroIndicators: readonly ZeroIndicatorNoteModel[];
	taxRatesChart: TaxRatesChartModel | null;
	allTable: AllIndicatorsTableModel;
}

const TAX_RATE_STYLE_BY_SUBJECT = {
	property_tax_b_rate: { lineStyle: "solid" as const, markerShape: "circle" as const, shadeRank: 1 },
	property_tax_a_rate: { lineStyle: "dotted" as const, markerShape: "diamond" as const, shadeRank: 3 },
	trade_tax_rate: { lineStyle: "dashed" as const, markerShape: "square" as const, shadeRank: 4 },
};

function requireHistory(stats: FinanceStats): FinanceStatsHistory {
	if (!stats.history) {
		throw new Error(
			`Finance-statistics answer for ${stats.area.ars} is missing history. ${FINANCE_STATS_REFREEZE_HINT}`,
		);
	}
	return stats.history;
}

/** Parse an exact fixed-point decimal string or integer cents into a number for chart geometry and formatting. */
export function parseExactDecimal(valueExact: string | null | undefined, valueCents?: number | null): number {
	if (typeof valueCents === "number") return valueCents / 100;
	if (typeof valueExact === "string") return Number(valueExact);
	return 0;
}

/** Read the exact numeric figure from a `FiscalYearValue` (`value_cents` / `value_exact`). */
export function readPointExactNumber(pt: Pick<FiscalYearValue, "value" | "value_exact" | "value_cents">): number {
	if (typeof pt.value_cents === "number") return pt.value_cents / 100;
	if (typeof pt.value_exact === "string") return Number(pt.value_exact);
	return pt.value;
}

/** Format an exact fixed-point string for CSV cells (omitting redundant `.00` / trailing decimal zeros). */
export function formatExactCsvValue(pt: Pick<FiscalYearValue, "value" | "value_exact" | "value_cents">): string {
	if (typeof pt.value_exact === "string") {
		return pt.value_exact.includes(".") ? pt.value_exact.replace(/\.?0+$/, "") : pt.value_exact;
	}
	return String(readPointExactNumber(pt));
}

function roundHalfAwayFromZero(value: number): number {
	const roundedAbs = Math.floor(Math.abs(value) + 0.5);
	return roundedAbs === 0 ? 0 : value < 0 ? -roundedAbs : roundedAbs;
}

/** Return the answer's own display label for `series` in `locale`. */
function seriesLabel(series: FinanceIndicatorSeries, locale: Locale): string {
	return locale === "de" ? series.label_de : series.label_en;
}

/** Map an indicator's API-declared `side` to its portal colour slot: revenue in `--hh-income`, all others in `--hh-whole`. */
export function indicatorColourSlot(
	seriesOrSide: Pick<FinanceIndicatorSeries, "side"> | FinanceIndicatorSeries["side"] | null | undefined,
): ChartSlot {
	const side = typeof seriesOrSide === "string" || seriesOrSide == null ? seriesOrSide : seriesOrSide.side;
	return side === "revenue" ? INCOME_SLOT : "neutral";
}

/**
 * Format one numeric value according to the API answer's `unit`:
 * - `EUR_per_resident`: whole euros on screen, exact cents in `exact` (for `title`).
 * - `percent`: whole percent for integers / 1 decimal otherwise, exact up to 2 decimals in `exact`
 *   (carries an explicit `+` on positive values when `signed` is true, e.g. year-on-year changes).
 * - `EUR`: exact euros (or compact short euros when `shortEur` is true), exact in `exact`.
 */
export function formatStatValue(
	value: number,
	unit: FinanceIndicatorUnit,
	locale: Locale,
	options?: { shortEur?: boolean; signed?: boolean },
): FormattedStatValue {
	const unitLabel = copy[locale].financeStats.units[unit];
	if (unit === "EUR_per_resident") {
		return {
			display: formatEuroExact(roundHalfAwayFromZero(value), locale),
			exact: formatEuroCents(value, locale),
			unitLabel,
		};
	}
	if (unit === "percent") {
		return {
			display: options?.signed ? formatSignedPercentValue(value, locale) : formatPercentValue(value, locale),
			exact: options?.signed ? formatSignedPercentExact(value, locale) : formatPercentExact(value, locale),
			unitLabel,
		};
	}
	const exact = Number.isInteger(value) ? formatEuroExact(value, locale) : formatEuroCents(value, locale);
	return {
		display: options?.shortEur ? formatEuroShort(value, locale) : exact,
		exact,
		unitLabel,
	};
}

/**
 * Resolve census break markers for a per-resident series strictly from the
 * `bevoelkerung` population answer's declared `censuses` list.
 * Always returns `[]` for non-per-resident units (`EUR`, `percent`).
 */
export function populationCensusBreakMarks(
	years: readonly number[],
	unit: FinanceIndicatorUnit,
	population: Population | null,
	locale: Locale,
): CensusBreakMark[] {
	if (unit !== "EUR_per_resident" || years.length < 2 || !population?.censuses?.length) {
		return [];
	}
	const minYear = Math.min(...years);
	const maxYear = Math.max(...years);
	const fsCopy = copy[locale].financeStats;
	const seen = new Set<number>();
	const out: CensusBreakMark[] = [];
	for (const census of population.censuses) {
		const year = census.census_year ?? census.transition_year;
		if (year === null || year <= minYear || year > maxYear || seen.has(year)) continue;
		seen.add(year);
		out.push({
			year,
			label: (locale === "de" ? census.label_de : census.label_en) || fill(fsCopy.censusBreakYearFallback, { year }),
		});
	}
	return out.sort((a, b) => a.year - b.year);
}

/**
 * Extract documented breaks strictly from a series's own `breaks` array in the
 * API payload, filtered to `(minYear, maxYear]` of the covered years. Never
 * fabricates or rewrites a break sentence.
 */
export function extractSeriesBreaks(
	series: Pick<FinanceIndicatorSeries, "breaks" | "values"> | null | undefined,
	locale: Locale,
	spanOverride?: { minYear: number; maxYear: number },
): ResolvedSeriesBreak[] {
	if (!series?.breaks || series.breaks.length === 0) return [];
	const years = series.values.map((v) => v.fiscal_year);
	const minYear = spanOverride?.minYear ?? (years.length > 0 ? Math.min(...years) : Number.POSITIVE_INFINITY);
	const maxYear = spanOverride?.maxYear ?? (years.length > 0 ? Math.max(...years) : Number.NEGATIVE_INFINITY);
	const fsCopy = copy[locale].financeStats;
	const out: ResolvedSeriesBreak[] = [];
	const seen = new Set<string>();
	for (const brk of [...series.breaks].sort((a, b) => a.fiscal_year - b.fiscal_year || a.kind.localeCompare(b.kind))) {
		if (brk.fiscal_year <= minYear || brk.fiscal_year > maxYear) continue;
		const text = (locale === "de" ? brk.text_de : brk.text_en).trim();
		const key = `${brk.fiscal_year}:${brk.kind}:${text}`;
		if (seen.has(key)) continue;
		seen.add(key);
		out.push({
			year: brk.fiscal_year,
			kind: brk.kind,
			label: brk.kind === "source" ? fsCopy.breakSourceMark : fsCopy.breakShortMark,
			text,
		});
	}
	return out;
}

/**
 * Deduplicate break entries by `(year, text)` across one or more series,
 * ordered chronologically by `year`.
 */
export function mergeBreakNotes(lists: readonly (readonly ResolvedSeriesBreak[])[]): BreakNoteEntry[] {
	const seen = new Set<string>();
	const out: BreakNoteEntry[] = [];
	for (const list of lists) {
		for (const item of list) {
			const key = `${item.year}:${item.text}`;
			if (seen.has(key)) continue;
			seen.add(key);
			out.push({ year: item.year, kind: item.kind, text: item.text });
		}
	}
	return out.sort((a, b) => a.year - b.year || a.kind.localeCompare(b.kind));
}

/** One documented series break grouped across all indicators that carry the exact same break text. */
export interface GroupedDocumentedBreak {
	year: number;
	kind: string;
	text: string;
	series: string[];
}

/**
 * Group every documented break across `financeStats` indicators (and optional
 * `taxOverview` breaks) by `(year, kind, text)` while collecting **all**
 * affected series labels so no break is misattributed to only the first series.
 */
export function groupDocumentedSeriesBreaks(
	financeStats: FinanceStats | null | undefined,
	taxOverview:
		| { breaks?: readonly { fiscal_year: number; kind: string; text_de: string; text_en: string }[] }
		| null
		| undefined,
	locale: Locale,
): GroupedDocumentedBreak[] {
	const byKey = new Map<string, GroupedDocumentedBreak>();
	const addEntry = (year: number, kind: string, text: string, seriesName: string) => {
		const trimmed = text.trim();
		if (!trimmed) return;
		const key = `${year}:${kind}:${trimmed}`;
		const existing = byKey.get(key);
		if (existing) {
			if (!existing.series.includes(seriesName)) {
				existing.series.push(seriesName);
			}
		} else {
			byKey.set(key, { year, kind, text: trimmed, series: [seriesName] });
		}
	};

	if (financeStats) {
		for (const ind of financeStats.indicators) {
			const label = locale === "de" ? ind.label_de : ind.label_en;
			for (const brk of ind.breaks ?? []) {
				addEntry(brk.fiscal_year, brk.kind, locale === "de" ? brk.text_de : brk.text_en, label);
			}
		}
	}
	if (taxOverview?.breaks?.length) {
		const overviewSeries = copy[locale].development.overviewResultLegend;
		for (const brk of taxOverview.breaks) {
			addEntry(brk.fiscal_year, brk.kind, locale === "de" ? brk.text_de : brk.text_en, overviewSeries);
		}
	}

	return [...byKey.values()].sort(
		(a, b) => a.year - b.year || a.kind.localeCompare(b.kind) || (a.series[0] ?? "").localeCompare(b.series[0] ?? ""),
	);
}

/**
 * Resolve chart break markers for one series: prefers documented `series.breaks`
 * verbatim from the API payload and uses `population.censuses` for per-resident
 * series when the indicator carries no explicit breaks of its own.
 */
function resolveSeriesChartBreaks(
	series: FinanceIndicatorSeries,
	population: Population | null,
	locale: Locale,
): { marks: CensusBreakMark[]; notes: BreakNoteEntry[] } {
	const documented = extractSeriesBreaks(series, locale);
	if (documented.length > 0) {
		const byYear = new Map<number, CensusBreakMark>();
		for (const b of documented) {
			if (!byYear.has(b.year)) {
				byYear.set(b.year, { year: b.year, label: b.label, kind: b.kind, text: b.text });
			}
		}
		return {
			marks: [...byYear.values()].sort((a, b) => a.year - b.year),
			notes: mergeBreakNotes([documented]),
		};
	}
	const censusMarks = populationCensusBreakMarks(
		series.values.map((v) => v.fiscal_year),
		series.unit,
		population,
		locale,
	);
	return { marks: censusMarks, notes: [] };
}

/**
 * Render the combined local tax assessment rates step chart directly from
 * `stats.history.tax_rates` (already merged, overlap-verified and break-annotated
 * by `finanzstatistik`).
 */
export function buildCombinedTaxRates(
	stats: FinanceStats,
	locale: Locale,
	sharedYearsAsc?: readonly number[],
): TaxRatesChartModel | null {
	const history = requireHistory(stats);
	const taxRatesHistory = history.tax_rates;
	if (!taxRatesHistory || taxRatesHistory.series.length === 0) return null;

	const fsCopy = copy[locale].financeStats;
	const sourcesByKey = new Map(stats.sources.map((s) => [s.key, s]));
	const ownFirst = taxRatesHistory.first_year;
	const ownLast = taxRatesHistory.last_year;
	const ownYearsAsc: number[] = [];
	for (let y = ownFirst; y <= ownLast; y++) ownYearsAsc.push(y);
	const yearsAsc = sharedYearsAsc && sharedYearsAsc.length > 0 ? [...sharedYearsAsc] : ownYearsAsc;

	const allRateValues: number[] = [];
	const allBreaks: ResolvedSeriesBreak[] = [];
	const seriesModels: StepChartSeries[] = [];
	const perYearSource = new Map<number, { kind: "statistics" | "bylaw"; label: string }>();
	const perYearValues = new Map<number, (FormattedStatValue | null)[]>();
	for (const yr of ownYearsAsc) {
		perYearValues.set(
			yr,
			taxRatesHistory.series.map(() => null),
		);
	}

	let statSourceName = "";
	let bylawSourceName = "";

	taxRatesHistory.series.forEach((entry, pairIdx) => {
		const style = TAX_RATE_STYLE_BY_SUBJECT[entry.subject];
		const label = locale === "de" ? entry.label_de : entry.label_en;
		const unitLabel = fsCopy.units[entry.unit];
		for (const pt of entry.points) {
			const srcObj = sourcesByKey.get(pt.source_key);
			if (pt.source_kind === "statistics" && srcObj && !statSourceName) statSourceName = srcObj.publisher;
			if (pt.source_kind === "bylaw" && srcObj && !bylawSourceName) bylawSourceName = srcObj.title;
		}

		const pointByYear = new Map(entry.points.map((pt) => [pt.fiscal_year, pt]));

		const pairBreaks: ResolvedSeriesBreak[] = [];
		const seenPairBreak = new Set<string>();
		for (const brk of entry.breaks) {
			if (brk.fiscal_year <= ownFirst || brk.fiscal_year > ownLast) continue;
			const text = (locale === "de" ? brk.text_de : brk.text_en).trim();
			const key = `${brk.fiscal_year}:${brk.kind}:${text}`;
			if (seenPairBreak.has(key)) continue;
			seenPairBreak.add(key);
			pairBreaks.push({
				year: brk.fiscal_year,
				kind: brk.kind,
				label: brk.kind === "source" ? fsCopy.breakSourceMark : fsCopy.taxRatesBreakShortMark,
				text,
			});
		}
		allBreaks.push(...pairBreaks);
		const seriesBreakYears = [...new Set(pairBreaks.map((b) => b.year))].sort((a, b) => a - b);

		const points: StepSeriesPoint[] = yearsAsc.map((year) => {
			const pt = pointByYear.get(year);
			if (!pt) {
				return {
					year,
					value: null,
					display: null,
					exact: null,
					markAlt: `${label}, ${fill(fsCopy.slotMissingAlt, { year })}`,
				};
			}
			const sourceKind: "statistics" | "bylaw" = pt.source_kind;
			const srcObj = sourcesByKey.get(pt.source_key);
			const srcLabel =
				sourceKind === "statistics" ? (srcObj?.publisher ?? pt.source_key) : (srcObj?.title ?? pt.source_key);
			const numericValue = parseExactDecimal(pt.value_exact);
			allRateValues.push(numericValue);
			const fmt = formatStatValue(numericValue, entry.unit, locale);
			const rowVals = perYearValues.get(year);
			if (rowVals) rowVals[pairIdx] = fmt;
			if (!perYearSource.has(year) || sourceKind === "bylaw") {
				perYearSource.set(year, { kind: sourceKind, label: srcLabel });
			}
			return {
				year,
				value: numericValue,
				display: fmt.display,
				exact: fmt.exact,
				markAlt: `${label}, ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}${srcLabel ? ` (${srcLabel})` : ""}`,
				sourceKind,
				sourceLabel: srcLabel,
				page: pt.page ?? undefined,
			};
		});

		seriesModels.push({
			code: entry.primary_code,
			label,
			unitLabel,
			colorSlot: INCOME_SLOT,
			colorShade: incomeColour(style.shadeRank).shade ?? 2,
			lineStyle: style.lineStyle,
			markerShape: style.markerShape,
			breakYears: seriesBreakYears,
			points,
		});
	});

	const breakNotes = mergeBreakNotes([allBreaks]);
	const dedupBreaks: ResolvedSeriesBreak[] = [];
	const seenBreakYear = new Set<number>();
	for (const b of allBreaks.sort((a, b) => a.year - b.year)) {
		if (seenBreakYear.has(b.year)) continue;
		seenBreakYear.add(b.year);
		dedupBreaks.push(b);
	}

	let sourceTransition: TaxRatesSourceTransition | null = null;
	const tr = taxRatesHistory.source_transition;
	if (tr) {
		const trStatSrc = sourcesByKey.get(tr.from_source_key);
		const trBylawSrc = sourcesByKey.get(tr.to_source_key);
		const resolvedStatName = trStatSrc?.publisher ?? statSourceName;
		const resolvedBylawName = trBylawSrc?.title ?? bylawSourceName;
		const verifiedExact = Boolean(tr.verified_exact) && tr.overlap_years.length > 0;
		sourceTransition = {
			year: tr.to_first_year,
			label: fsCopy.breakSourceMark,
			markerLegend: fill(fsCopy.taxRatesBylawLegend, { year: tr.to_first_year }),
			note: fill(verifiedExact ? fsCopy.taxRatesSourceNote : fsCopy.taxRatesSourceNoteNoOverlap, {
				statLastYear: tr.from_last_year,
				statSource: resolvedStatName,
				bylawFirstYear: tr.to_first_year,
				bylawSource: resolvedBylawName,
			}),
			statSource: resolvedStatName,
			bylawSource: resolvedBylawName,
			statLastYear: tr.from_last_year,
			bylawFirstYear: tr.to_first_year,
			overlapYears: tr.overlap_years,
			verifiedExact,
		};
	}

	const breaksByYear = new Map<number, string[]>();
	for (const note of breakNotes) {
		const arr = breaksByYear.get(note.year) ?? [];
		arr.push(note.text);
		breaksByYear.set(note.year, arr);
	}

	const tableRows: TaxRatesTableRow[] = ownYearsAsc.map((year) => {
		const srcInfo = perYearSource.get(year) ?? { kind: "statistics" as const, label: statSourceName };
		return {
			year,
			values: perYearValues.get(year) ?? taxRatesHistory.series.map(() => null),
			sourceLabel: srcInfo.label,
			sourceKind: srcInfo.kind,
			breakNotes: breaksByYear.get(year) ?? [],
		};
	});

	const latestBreak = breakNotes.length > 0 ? breakNotes[breakNotes.length - 1] : null;
	const seriesNames = seriesModels.map((s) => s.label).join(", ");
	const altSummaries = taxRatesHistory.series.map((entry, idx) => {
		const s = seriesModels[idx];
		const sum = entry.summary;
		const firstDisp = formatStatValue(parseExactDecimal(sum.first.value_exact), entry.unit, locale).display;
		const lastDisp = formatStatValue(parseExactDecimal(sum.newest.value_exact), entry.unit, locale).display;
		return `${s.label}: ${sum.first.fiscal_year} ${firstDisp}, ${sum.newest.fiscal_year} ${lastDisp}`;
	});

	return {
		firstYear: ownFirst,
		lastYear: ownLast,
		captionTitle: fill(fsCopy.taxRatesChartCaption, {
			firstYear: ownFirst,
			lastYear: ownLast,
		}),
		leadBreakSentence: latestBreak ? latestBreak.text : null,
		sentence: fill(fsCopy.taxRatesChartSentence, {
			series: seriesNames,
			firstYear: ownFirst,
			lastYear: ownLast,
		}),
		altSentence: `${fill(fsCopy.taxRatesChartAltPrefix, { firstYear: ownFirst, lastYear: ownLast })} ${altSummaries.join("; ")}.`,
		years: yearsAsc,
		yTicks: buildRateYTicks(allRateValues, locale),
		series: seriesModels,
		breaks: dedupBreaks,
		breakNotes,
		sourceTransition,
		tableRows,
	};
}

function collectSeriesYearSpan(seriesList: readonly FinanceIndicatorSeries[]): {
	firstYear: number;
	lastYear: number;
	yearsAsc: number[];
} {
	let minYear = Number.POSITIVE_INFINITY;
	let maxYear = Number.NEGATIVE_INFINITY;
	for (const ind of seriesList) {
		const fy = ind.summary?.first.fiscal_year ?? ind.values[0]?.fiscal_year;
		const ly = ind.summary?.newest.fiscal_year ?? ind.values[ind.values.length - 1]?.fiscal_year;
		if (typeof fy === "number" && fy < minYear) minYear = fy;
		if (typeof ly === "number" && ly > maxYear) maxYear = ly;
	}
	if (!Number.isFinite(minYear) || !Number.isFinite(maxYear)) {
		return { firstYear: 0, lastYear: 0, yearsAsc: [] };
	}
	const yearsAsc: number[] = [];
	for (let y = minYear; y <= maxYear; y++) {
		yearsAsc.push(y);
	}
	return { firstYear: minYear, lastYear: maxYear, yearsAsc };
}

function pointMap(series: FinanceIndicatorSeries | undefined): Map<number, FiscalYearValue> {
	const map = new Map<number, FiscalYearValue>();
	if (!series) return map;
	for (const pt of series.values) {
		map.set(pt.fiscal_year, pt);
	}
	return map;
}

function niceCeil(maxVal: number): number {
	if (maxVal <= 0) return 1;
	const exp = Math.floor(Math.log10(maxVal));
	const mag = 10 ** exp;
	const norm = maxVal / mag;
	let nice = 10;
	if (norm <= 1) nice = 1;
	else if (norm <= 1.2) nice = 1.2;
	else if (norm <= 1.5) nice = 1.5;
	else if (norm <= 2) nice = 2;
	else if (norm <= 2.5) nice = 2.5;
	else if (norm <= 3) nice = 3;
	else if (norm <= 4) nice = 4;
	else if (norm <= 5) nice = 5;
	else if (norm <= 6) nice = 6;
	else if (norm <= 8) nice = 8;
	return Math.round(nice * mag * 100) / 100;
}

/**
 * Remove any axis tick whose formatted label duplicates an earlier tick so a
 * chart axis never prints two identical labels (such as "0 € / 1 € / 1 €").
 * Keeps the baseline (0) and the outermost tick when a middle tick collides.
 */
export function deduplicateAxisTicks(ticks: readonly ChartYTick[]): ChartYTick[] {
	if (ticks.length <= 1) return [...ticks];
	const kept: ChartYTick[] = [];
	const seen = new Set<string>();
	for (let i = 0; i < ticks.length; i++) {
		const tick = ticks[i];
		const isLast = i === ticks.length - 1;
		if (!seen.has(tick.label)) {
			seen.add(tick.label);
			kept.push(tick);
		} else if (isLast && kept.length > 0 && kept[kept.length - 1].value !== 0) {
			kept[kept.length - 1] = tick;
		}
	}
	return kept;
}

export function buildBarYTicks(values: readonly number[], unit: FinanceIndicatorUnit, locale: Locale): ChartYTick[] {
	const maxPos = Math.max(0, ...values);
	const minNeg = Math.min(0, ...values);
	let top = niceCeil(maxPos);
	if (unit === "EUR_per_resident" && maxPos > 0 && top < 2) {
		top = 2;
	}
	const ticks: number[] = [];
	if (minNeg < 0) {
		ticks.push(-niceCeil(Math.abs(minNeg)));
	}
	ticks.push(0);
	if (top > 0) {
		ticks.push(Math.round((top / 2) * 100) / 100, top);
	}
	return deduplicateAxisTicks(
		ticks.map((v) => ({
			value: v,
			label: formatStatValue(v, unit, locale, { shortEur: true }).display,
		})),
	);
}

function buildRateYTicks(values: readonly number[], locale: Locale): ChartYTick[] {
	if (values.length === 0) return [];
	const maxVal = Math.max(...values);
	const hi = Math.max(100, Math.ceil((maxVal + 20) / 100) * 100);
	const mid = Math.round(hi / 2);
	return deduplicateAxisTicks(
		[0, mid, hi].map((v) => ({
			value: v,
			label: formatPercentValue(v, locale),
		})),
	);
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

function buildSeriesBarSlots(
	series: FinanceIndicatorSeries,
	yearsAsc: readonly number[],
	locale: Locale,
): OverviewChartSlotInput[] {
	const fsCopy = copy[locale].financeStats;
	const byYear = pointMap(series);
	return yearsAsc.map((year) => {
		const pt = byYear.get(year);
		if (pt === undefined) {
			return {
				year,
				present: false,
				actualExpenses: null,
				actualShort: null,
				plannedExpenses: null,
				plannedShort: null,
				hasHeldBack: false,
				heldBackText: null,
				markAlt: fill(fsCopy.slotMissingAlt, { year }),
			};
		}
		const raw = readPointExactNumber(pt);
		const formatted = formatStatValue(raw, series.unit, locale);
		return {
			year,
			present: true,
			actualExpenses: raw,
			actualShort: formatted.display,
			plannedExpenses: null,
			plannedShort: null,
			hasHeldBack: false,
			heldBackText: null,
			markAlt: fill(fsCopy.slotPointAlt, { year, display: formatted.display, exact: formatted.exact }),
		};
	});
}

function resolveDebtDirectionSpan(
	sentenceSeries: FinanceIndicatorSeries | null,
	highlightYear: number,
	hasTotalAtHighlightYear: boolean,
	population: Population | null | undefined,
	locale: Locale,
): {
	earlierYear: number | null;
	earlierFormatted: string | null;
	earlierExact: string | null;
	direction: "up" | "down" | "same" | null;
} {
	const tail = sentenceSeries?.summary?.unbroken_tail ?? null;
	if (!sentenceSeries || !tail?.has_span || tail.to.fiscal_year !== highlightYear) {
		return { earlierYear: null, earlierFormatted: null, earlierExact: null, direction: null };
	}
	const unit = sentenceSeries.unit === "EUR" ? "EUR" : "EUR_per_resident";
	if (unit === "EUR" && !hasTotalAtHighlightYear) {
		return { earlierYear: null, earlierFormatted: null, earlierExact: null, direction: null };
	}
	let fromPt: { fiscal_year: number; value_exact: string; value_cents?: number | null } = tail.from;
	const toPt = tail.to;

	if (unit === "EUR_per_resident" && population) {
		const docBreaks = extractSeriesBreaks(sentenceSeries, locale);
		const perResBreaks =
			docBreaks.length > 0
				? docBreaks.map((b) => b.year)
				: populationCensusBreakMarks(
						sentenceSeries.values.map((v) => v.fiscal_year),
						sentenceSeries.unit,
						population,
						locale,
					).map((b) => b.year);
		const crossing = perResBreaks.filter((y) => y > tail.from.fiscal_year && y <= tail.to.fiscal_year);
		if (crossing.length > 0) {
			const latestBreak = Math.max(...crossing);
			const afterBreak = [...sentenceSeries.values]
				.sort((a, b) => a.fiscal_year - b.fiscal_year)
				.find((pt) => pt.fiscal_year >= latestBreak);
			if (!afterBreak || afterBreak.fiscal_year >= tail.to.fiscal_year) {
				return { earlierYear: null, earlierFormatted: null, earlierExact: null, direction: null };
			}
			fromPt = {
				fiscal_year: afterBreak.fiscal_year,
				value_exact: afterBreak.value_exact ?? String(readPointExactNumber(afterBreak)),
				value_cents: afterBreak.value_cents,
			};
		}
	}

	const fromNum = parseExactDecimal(fromPt.value_exact, fromPt.value_cents);
	const toNum = parseExactDecimal(toPt.value_exact, toPt.value_cents);
	const fmt = formatStatValue(fromNum, unit, locale, { shortEur: unit === "EUR" });
	const diff = toNum - fromNum;
	const direction: "up" | "down" | "same" = diff > 0 ? "up" : diff < 0 ? "down" : "same";
	return {
		earlierYear: fromPt.fiscal_year,
		earlierFormatted: fmt.display,
		earlierExact: fmt.exact,
		direction,
	};
}

function buildDebtHighlightFromSeries(
	series: FinanceIndicatorSeries,
	fiscalYear: number,
	value: number,
	sourcesByKey: ReadonlyMap<string, FinanceStatsSource>,
	firstYear: number,
	lastYear: number,
	locale: Locale,
	totalSeries?: FinanceIndicatorSeries | null,
	directionSpan?: {
		earlierYear: number | null;
		earlierFormatted: string | null;
		earlierExact: string | null;
		direction: "up" | "down" | "same" | null;
	},
): DebtHighlight {
	const formatted = formatStatValue(value, series.unit, locale);
	const pc = copy[locale].perCapita;
	const src = sourcesByKey.get(series.source_key);
	const totalPt = totalSeries?.values.find((v) => v.fiscal_year === fiscalYear);
	const totalFmt =
		totalSeries && totalPt !== undefined
			? formatStatValue(readPointExactNumber(totalPt), totalSeries.unit, locale, { shortEur: true })
			: null;
	const totalSrc = totalSeries && totalPt !== undefined ? sourcesByKey.get(totalSeries.source_key) : undefined;
	return {
		fiscalYear,
		value,
		formatted: formatted.display,
		exact: formatted.exact,
		formattedWithUnit: fill(pc.amountLine, { amount: formatted.display }),
		exactWithUnit: fill(pc.amountLine, { amount: formatted.exact }),
		totalFormatted: totalFmt?.display ?? null,
		totalExact: totalFmt?.exact ?? null,
		totalSourcePublisher: totalSrc?.publisher ?? null,
		indicatorLabel: seriesLabel(series, locale),
		unitLabel: formatted.unitLabel,
		sourcePublisher: src?.publisher ?? "",
		sourceTitle: src?.title ?? "",
		firstYear,
		lastYear,
		earlierYear: directionSpan?.earlierYear ?? null,
		earlierFormatted: directionSpan?.earlierFormatted ?? null,
		earlierExact: directionSpan?.earlierExact ?? null,
		direction: directionSpan?.direction ?? null,
	};
}

/**
 * Return the newest available per-resident core-budget debt highlight directly
 * from `stats.history.debt.highlight`, plus the unbroken-tail direction and
 * earlier year from `stats.history.debt.sentence_series_code`.
 */
export function selectNewestDebtPerResident(
	stats: FinanceStats | null,
	locale: Locale,
	population?: Population | null,
): DebtHighlight | null {
	if (!stats || stats.indicators.length === 0) return null;
	const history = requireHistory(stats);
	const hl = history.debt.highlight;
	if (!hl) return null;
	const primary = stats.indicators.find((i) => i.code === hl.code) ?? null;
	if (!primary) return null;
	const totalSeries = hl.total_code ? (stats.indicators.find((i) => i.code === hl.total_code) ?? null) : null;
	const sentenceSeries = history.debt.sentence_series_code
		? (stats.indicators.find((i) => i.code === history.debt.sentence_series_code) ?? null)
		: (totalSeries ?? primary);
	const hasTotalAtHighlightYear = Boolean(totalSeries?.values.some((v) => v.fiscal_year === hl.fiscal_year));
	const directionSpan = resolveDebtDirectionSpan(
		sentenceSeries,
		hl.fiscal_year,
		hasTotalAtHighlightYear,
		population,
		locale,
	);
	const sourcesByKey = new Map(stats.sources.map((s) => [s.key, s]));
	return buildDebtHighlightFromSeries(
		primary,
		hl.fiscal_year,
		parseExactDecimal(hl.value_exact, hl.value_cents),
		sourcesByKey,
		history.year_span.first_year,
		history.year_span.last_year,
		locale,
		totalSeries,
		directionSpan,
	);
}

/**
 * Look up per-resident core-budget debt for a specific `fiscalYear` from the
 * API-declared primary per-resident debt series (`stats.history.debt.per_resident_code`).
 * Returns null when the series does not cover `fiscalYear`.
 */
export function selectDebtPerResidentForYear(
	stats: FinanceStats | null,
	fiscalYear: number,
	locale: Locale,
): DebtHighlight | null {
	if (!stats || stats.indicators.length === 0) return null;
	const history = requireHistory(stats);
	const primaryCode = history.debt.per_resident_code;
	if (!primaryCode) return null;
	const primary = stats.indicators.find((i) => i.code === primaryCode) ?? null;
	if (!primary) return null;
	const pt = primary.values.find((v) => v.fiscal_year === fiscalYear);
	if (pt === undefined) return null;

	const sourcesByKey = new Map(stats.sources.map((s) => [s.key, s]));
	const totalCode = history.debt.total_code;
	const totalSeries = totalCode ? (stats.indicators.find((i) => i.code === totalCode) ?? null) : null;
	return buildDebtHighlightFromSeries(
		primary,
		fiscalYear,
		readPointExactNumber(pt),
		sourcesByKey,
		history.year_span.first_year,
		history.year_span.last_year,
		locale,
		totalSeries,
	);
}

/**
 * Build dataset file link entries for a finance-statistics source strictly from
 * `src.files` delivered inside `getFinanceStats` (never reading `indicators.csv`
 * and never falling back to the publisher front-page address).
 */
export function buildFinanceStatsSourceFiles(
	src: FinanceStatsSource,
	locale: Locale,
): { files: FinanceStatsSourceFileLink[]; summary: string | null } {
	const fsCopy = copy[locale].financeStats;
	const sourceFiles = src.files ?? [];
	if (sourceFiles.length === 0) {
		return { files: [], summary: null };
	}
	if (sourceFiles.length === 1) {
		const only = sourceFiles[0];
		const host = urlHost(only.official_url);
		return {
			files: [{ url: only.official_url, label: fill(fsCopy.sourceLinkLabel, { title: src.title, host }), host }],
			summary: null,
		};
	}
	const files: FinanceStatsSourceFileLink[] = sourceFiles.map((entry) => {
		const host = urlHost(entry.official_url);
		const file = fileNameFromUrl(entry.official_url);
		const years =
			entry.years.length === 0
				? ""
				: entry.years.length === 1
					? String(entry.years[0])
					: `${entry.years[0]}–${entry.years[entry.years.length - 1]}`;
		return {
			url: entry.official_url,
			label: years
				? fill(fsCopy.sourceFileLinkLabel, { years, file, host })
				: fill(fsCopy.sourceFileLinkNoYear, { file, host }),
			host,
		};
	});
	return {
		files,
		summary: fill(fsCopy.sourceFilesSummary, { count: files.length }),
	};
}

/** Prepare the complete build-time view model for `/statistik/` and `/en/statistics/`. */
export function prepareFinanceStatsPageModel(
	stats: FinanceStats,
	population: Population | null,
	locale: Locale,
): FinanceStatsPageModel {
	const history = requireHistory(stats);
	const fsCopy = copy[locale].financeStats;
	// Validate the release licence upfront so an unknown SPDX id fails the build.
	resolveLicence(stats.release.licence);
	const firstYear = history.year_span.first_year;
	const lastYear = history.year_span.last_year;
	const yearsAsc = [...history.year_span.years];
	const yearsDesc = [...yearsAsc].reverse();
	const sourcesByKey = new Map(stats.sources.map((s) => [s.key, s]));
	const byCode = new Map(stats.indicators.map((ind) => [ind.code, ind]));

	const sources: FinanceStatsSourceCard[] = stats.sources.map((src) => {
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

	// --- Section (a): Debt per resident bar chart + folded debt table ---
	const debtHist = history.debt;
	const debtTotalEur = debtHist.total_code ? byCode.get(debtHist.total_code) : undefined;
	const debtNonPublicEur = debtHist.non_public_code ? byCode.get(debtHist.non_public_code) : undefined;
	const debtYoyPct = debtHist.yoy_code ? byCode.get(debtHist.yoy_code) : undefined;
	const primaryDebtSeries = debtHist.per_resident_code ? (byCode.get(debtHist.per_resident_code) ?? null) : null;
	const altDebtPerRes = debtHist.per_resident_alt_code ? byCode.get(debtHist.per_resident_alt_code) : undefined;
	const hasBothPerResidentSources = Boolean(primaryDebtSeries && altDebtPerRes);
	const statOfficeDebtPerRes = debtHist.per_resident_total_source_code
		? byCode.get(debtHist.per_resident_total_source_code)
		: undefined;
	const wegweiserDebt = debtHist.per_resident_other_source_code
		? byCode.get(debtHist.per_resident_other_source_code)
		: undefined;

	const debtSpan = collectSeriesYearSpan(
		[primaryDebtSeries, wegweiserDebt, statOfficeDebtPerRes, debtTotalEur, debtNonPublicEur].filter(
			(s): s is FinanceIndicatorSeries => s !== null && s !== undefined,
		),
	);
	let debtChart: DebtChartModel | null = null;
	let debtZeroNote: ZeroIndicatorNoteModel | null = null;
	if (primaryDebtSeries && debtSpan.yearsAsc.length > 0 && primaryDebtSeries.all_zero) {
		const label = seriesLabel(primaryDebtSeries, locale);
		const src = sourcesByKey.get(primaryDebtSeries.source_key);
		const sourcePublisher = src?.publisher ?? primaryDebtSeries.source_key;
		const seriesFirst = primaryDebtSeries.summary?.first.fiscal_year ?? debtSpan.firstYear;
		const seriesLast = primaryDebtSeries.summary?.newest.fiscal_year ?? debtSpan.lastYear;
		debtZeroNote = {
			code: primaryDebtSeries.code,
			label,
			firstYear: seriesFirst,
			lastYear: seriesLast,
			sentence: fill(fsCopy.zeroSeriesSentence, {
				label,
				firstYear: seriesFirst,
				lastYear: seriesLast,
				zero: formatStatValue(0, primaryDebtSeries.unit, locale).display,
				source: sourcePublisher,
			}),
			sourcePublisher,
		};
	} else if (primaryDebtSeries && debtSpan.yearsAsc.length > 0) {
		const label = seriesLabel(primaryDebtSeries, locale);
		const unitLabel = fsCopy.units[primaryDebtSeries.unit];
		const slots = buildSeriesBarSlots(primaryDebtSeries, debtSpan.yearsAsc, locale);
		const presentValues = primaryDebtSeries.values.map((v) => readPointExactNumber(v));
		const resolvedDebtBreaks = resolveSeriesChartBreaks(primaryDebtSeries, population, locale);
		const censusBreaks = resolvedDebtBreaks.marks;
		const debtBreakNotes = resolvedDebtBreaks.notes;
		const tableBreakNotes = mergeBreakNotes([
			extractSeriesBreaks(wegweiserDebt, locale),
			extractSeriesBreaks(statOfficeDebtPerRes, locale),
			extractSeriesBreaks(debtTotalEur, locale),
			extractSeriesBreaks(debtNonPublicEur, locale),
		]);
		const debtBreaksByYear = new Map<number, string[]>();
		for (const bn of tableBreakNotes) {
			const arr = debtBreaksByYear.get(bn.year) ?? [];
			arr.push(bn.text);
			debtBreaksByYear.set(bn.year, arr);
		}
		const hasAnyDebtBreaks = tableBreakNotes.length > 0;
		const wegMap = pointMap(wegweiserDebt);
		const statPerResMap = pointMap(statOfficeDebtPerRes);
		const totalEurMap = pointMap(debtTotalEur);
		const nonPublicMap = pointMap(debtNonPublicEur);

		const tableRows: DebtTableRow[] = debtSpan.yearsAsc.map((year) => {
			const wp = wegMap.get(year);
			const sp = statPerResMap.get(year);
			const tp = totalEurMap.get(year);
			const npp = nonPublicMap.get(year);
			return {
				fiscalYear: year,
				wegweiserPerResident:
					wegweiserDebt && wp !== undefined
						? formatStatValue(readPointExactNumber(wp), wegweiserDebt.unit, locale)
						: null,
				statOfficePerResident:
					statOfficeDebtPerRes && sp !== undefined
						? formatStatValue(readPointExactNumber(sp), statOfficeDebtPerRes.unit, locale)
						: null,
				totalEur:
					debtTotalEur && tp !== undefined
						? formatStatValue(readPointExactNumber(tp), debtTotalEur.unit, locale)
						: null,
				nonPublicEur:
					debtNonPublicEur && npp !== undefined
						? formatStatValue(readPointExactNumber(npp), debtNonPublicEur.unit, locale)
						: null,
				breakNotes: debtBreaksByYear.get(year) ?? [],
			};
		});

		const csvHeaders = [fsCopy.debtTableColYear];
		if (wegweiserDebt) {
			const pub = sourcesByKey.get(wegweiserDebt.source_key)?.publisher ?? wegweiserDebt.source_key;
			csvHeaders.push(`${seriesLabel(wegweiserDebt, locale)} (${pub}, ${fsCopy.units[wegweiserDebt.unit]})`);
		}
		if (statOfficeDebtPerRes) {
			const pub = sourcesByKey.get(statOfficeDebtPerRes.source_key)?.publisher ?? statOfficeDebtPerRes.source_key;
			csvHeaders.push(
				`${seriesLabel(statOfficeDebtPerRes, locale)} (${pub}, ${fsCopy.units[statOfficeDebtPerRes.unit]})`,
			);
		}
		if (debtTotalEur) csvHeaders.push(`${seriesLabel(debtTotalEur, locale)} (${fsCopy.units[debtTotalEur.unit]})`);
		if (debtNonPublicEur) {
			csvHeaders.push(`${seriesLabel(debtNonPublicEur, locale)} (${fsCopy.units[debtNonPublicEur.unit]})`);
		}
		if (hasAnyDebtBreaks) csvHeaders.push(fsCopy.breaksColHeader);

		const csvRows = debtSpan.yearsAsc.map((year) => {
			const row = [String(year)];
			if (wegweiserDebt) {
				const pt = wegMap.get(year);
				row.push(pt ? formatExactCsvValue(pt) : "");
			}
			if (statOfficeDebtPerRes) {
				const pt = statPerResMap.get(year);
				row.push(pt ? formatExactCsvValue(pt) : "");
			}
			if (debtTotalEur) {
				const pt = totalEurMap.get(year);
				row.push(pt ? formatExactCsvValue(pt) : "");
			}
			if (debtNonPublicEur) {
				const pt = nonPublicMap.get(year);
				row.push(pt ? formatExactCsvValue(pt) : "");
			}
			if (hasAnyDebtBreaks) row.push((debtBreaksByYear.get(year) ?? []).join(" | "));
			return row;
		});

		const sum = primaryDebtSeries.summary;
		const altParts = [
			fill(fsCopy.debtChartAltPrefix, { label, firstYear: debtSpan.firstYear, lastYear: debtSpan.lastYear }),
		];
		if (sum) {
			const fFmt = formatStatValue(
				parseExactDecimal(sum.first.value_exact, sum.first.value_cents),
				primaryDebtSeries.unit,
				locale,
			);
			const lFmt = formatStatValue(
				parseExactDecimal(sum.newest.value_exact, sum.newest.value_cents),
				primaryDebtSeries.unit,
				locale,
			);
			altParts.push(
				`${fill(fsCopy.slotPointAlt, { year: sum.first.fiscal_year, display: fFmt.display, exact: fFmt.exact })}; ${fill(fsCopy.slotPointAlt, { year: sum.newest.fiscal_year, display: lFmt.display, exact: lFmt.exact })}.`,
			);
		}

		debtChart = {
			code: primaryDebtSeries.code,
			label,
			unitLabel,
			firstYear: debtSpan.firstYear,
			lastYear: debtSpan.lastYear,
			sentence: fill(fsCopy.debtChartSentence, {
				label,
				firstYear: debtSpan.firstYear,
				lastYear: debtSpan.lastYear,
				unit: unitLabel,
			}),
			altSentence: altParts.join(" "),
			colorSlot: indicatorColourSlot(primaryDebtSeries),
			slots,
			censusBreaks,
			breakNotes: debtBreakNotes,
			tableBreakNotes,
			hasAnyBreaks: hasAnyDebtBreaks,
			censusBreakNote:
				debtBreakNotes.length === 0 && censusBreaks.length > 0
					? fill(fsCopy.censusBreakChartNote, { breaks: censusBreaks.map((b) => b.label).join(", ") })
					: null,
			yTicks: buildBarYTicks(presentValues, primaryDebtSeries.unit, locale),
			colWegweiserLabel: wegweiserDebt ? seriesLabel(wegweiserDebt, locale) : null,
			colStatOfficePerResidentLabel: statOfficeDebtPerRes ? seriesLabel(statOfficeDebtPerRes, locale) : null,
			colTotalEurLabel: debtTotalEur ? seriesLabel(debtTotalEur, locale) : null,
			colNonPublicEurLabel: debtNonPublicEur ? seriesLabel(debtNonPublicEur, locale) : null,
			perResidentDiffNote: hasBothPerResidentSources ? fsCopy.debtPerResidentDiffNote : null,
			tableRows,
			csvHref: buildCsvHref(csvHeaders, csvRows),
			csvFileName: financeStatsCsvFileName(locale, "debt"),
		};
	}

	// --- Debt in euros beside the per-resident series ---
	let euroDebt: EuroDebtPanelModel | null = null;
	if (debtTotalEur || debtNonPublicEur) {
		const refSeries = debtTotalEur ?? debtNonPublicEur;
		const src = refSeries ? sourcesByKey.get(refSeries.source_key) : undefined;
		const statPerResMap = pointMap(statOfficeDebtPerRes);
		const yoyMap = pointMap(debtYoyPct);
		const nonPublicOnlySet = new Set(debtHist.non_public_only_years);
		const yoyBlockedSet = new Set(debtHist.yoy_blocked_years);
		const euroDebtBreakNotes = mergeBreakNotes([
			extractSeriesBreaks(debtTotalEur, locale),
			extractSeriesBreaks(debtNonPublicEur, locale),
		]);
		const euroDebtBreakYears = new Set(euroDebtBreakNotes.map((b) => b.year));

		const totalRows: EuroDebtTotalRow[] = [...(debtTotalEur?.values ?? [])]
			.sort((a, b) => b.fiscal_year - a.fiscal_year)
			.map((pt) => {
				const eurFmt = formatStatValue(readPointExactNumber(pt), debtTotalEur?.unit ?? "EUR", locale, {
					shortEur: true,
				});
				const prPt = statPerResMap.get(pt.fiscal_year);
				const prFmt =
					statOfficeDebtPerRes && prPt !== undefined
						? formatStatValue(readPointExactNumber(prPt), statOfficeDebtPerRes.unit, locale)
						: null;
				const yoyPt = yoyMap.get(pt.fiscal_year);
				// A change against the year before is omitted where the API marks it blocked by a break.
				const yoyBlocked = yoyBlockedSet.has(pt.fiscal_year) || yoyPt?.yoy_blocked_by_break === true;
				const yoyFmt =
					debtYoyPct && yoyPt !== undefined && !yoyBlocked
						? formatStatValue(readPointExactNumber(yoyPt), debtYoyPct.unit, locale, { signed: true })
						: null;
				return {
					fiscalYear: pt.fiscal_year,
					totalShort: eurFmt.display,
					totalExact: eurFmt.exact,
					perResidentFormatted: prFmt ? fill(fsCopy.euroDebtPerResidentTag, { amount: prFmt.display }) : null,
					perResidentExact: prFmt ? fill(fsCopy.euroDebtPerResidentTag, { amount: prFmt.exact }) : null,
					yoyFormatted: yoyFmt ? fill(fsCopy.euroDebtYoyTag, { pct: yoyFmt.display }) : null,
					yoyExact: yoyFmt ? fill(fsCopy.euroDebtYoyTag, { pct: yoyFmt.exact }) : null,
					hasBreak: euroDebtBreakYears.has(pt.fiscal_year),
				};
			});

		// Years present ONLY in non-public debt — NEVER placed in totalRows!
		const nonPublicOnlyRows: EuroDebtNonPublicRow[] = debtNonPublicEur
			? [...debtNonPublicEur.values]
					.filter((pt) => nonPublicOnlySet.has(pt.fiscal_year))
					.sort((a, b) => b.fiscal_year - a.fiscal_year)
					.map((pt) => {
						const eurFmt = formatStatValue(readPointExactNumber(pt), debtNonPublicEur.unit, locale, {
							shortEur: true,
						});
						return {
							fiscalYear: pt.fiscal_year,
							seriesLabel: seriesLabel(debtNonPublicEur, locale),
							amountShort: eurFmt.display,
							amountExact: eurFmt.exact,
							note: fill(fsCopy.euroDebtNonPublicNote, { year: pt.fiscal_year }),
						};
					})
			: [];

		if (totalRows.length > 0 || nonPublicOnlyRows.length > 0) {
			euroDebt = {
				totalSeriesLabel: debtTotalEur ? seriesLabel(debtTotalEur, locale) : null,
				perResidentSeriesLabel: statOfficeDebtPerRes ? seriesLabel(statOfficeDebtPerRes, locale) : null,
				sourcePublisher: src?.publisher ?? "",
				sourceTitle: src?.title ?? "",
				sourceLicence: src?.licence ?? stats.release.licence,
				comparisonNote: hasBothPerResidentSources ? fsCopy.euroDebtComparisonNote : null,
				nonPublicHeading:
					nonPublicOnlyRows.length > 0
						? fill(fsCopy.euroDebtNonPublicHeading, {
								years: nonPublicOnlyRows.map((r) => String(r.fiscalYear)).join(", "),
							})
						: null,
				totalRows,
				nonPublicOnlyRows,
				breakNotes: euroDebtBreakNotes,
			};
		}
	}

	// --- Section (b): Key per-resident indicators (declared in API history.key_indicators) ---
	const keyIndicatorSeriesList = history.key_indicators
		.map((code) => byCode.get(code))
		.filter((s): s is FinanceIndicatorSeries => s !== undefined && s.values.length > 0);
	const keyIndicatorsSpan = collectSeriesYearSpan(keyIndicatorSeriesList);
	const indicatorCharts: SmallIndicatorChartModel[] = [];
	const zeroIndicators: ZeroIndicatorNoteModel[] = [];
	for (const series of keyIndicatorSeriesList) {
		const label = seriesLabel(series, locale);
		const src = sourcesByKey.get(series.source_key);
		const sourcePublisher = src?.publisher ?? series.source_key;
		const sum = series.summary;
		if (series.all_zero) {
			const seriesFirst = sum?.first.fiscal_year ?? keyIndicatorsSpan.firstYear;
			const seriesLast = sum?.newest.fiscal_year ?? keyIndicatorsSpan.lastYear;
			zeroIndicators.push({
				code: series.code,
				label,
				firstYear: seriesFirst,
				lastYear: seriesLast,
				sentence: fill(fsCopy.zeroSeriesSentence, {
					label,
					firstYear: seriesFirst,
					lastYear: seriesLast,
					zero: formatStatValue(0, series.unit, locale).display,
					source: sourcePublisher,
				}),
				sourcePublisher,
			});
			continue;
		}
		const unitLabel = fsCopy.units[series.unit];
		const slots = buildSeriesBarSlots(series, keyIndicatorsSpan.yearsAsc, locale);
		const presentValues = series.values.map((v) => readPointExactNumber(v));
		const resolvedBreaks = resolveSeriesChartBreaks(series, population, locale);
		const censusBreaks = resolvedBreaks.marks;
		const latestYear = sum?.newest.fiscal_year ?? series.values[series.values.length - 1].fiscal_year;
		const latestVal = sum
			? parseExactDecimal(sum.newest.value_exact, sum.newest.value_cents)
			: readPointExactNumber(series.values[series.values.length - 1]);
		const latestFmt = formatStatValue(latestVal, series.unit, locale);

		const firstYr = sum?.first.fiscal_year ?? series.values[0].fiscal_year;
		const firstVal = sum
			? parseExactDecimal(sum.first.value_exact, sum.first.value_cents)
			: readPointExactNumber(series.values[0]);
		const firstFmt = formatStatValue(firstVal, series.unit, locale);
		const altSentence = `${fill(fsCopy.indicatorChartAltPrefix, { label, firstYear: keyIndicatorsSpan.firstYear, lastYear: keyIndicatorsSpan.lastYear })} ${fill(fsCopy.slotPointAlt, { year: firstYr, display: firstFmt.display, exact: firstFmt.exact })}; ${fill(fsCopy.slotPointAlt, { year: latestYear, display: latestFmt.display, exact: latestFmt.exact })}.`;

		indicatorCharts.push({
			code: series.code,
			label,
			unitLabel,
			sentence: fill(fsCopy.indicatorChartSentence, {
				label,
				firstYear: keyIndicatorsSpan.firstYear,
				lastYear: keyIndicatorsSpan.lastYear,
				unit: unitLabel,
			}),
			altSentence,
			colorSlot: indicatorColourSlot(series),
			slots,
			censusBreaks,
			breakNotes: resolvedBreaks.notes,
			yTicks: buildBarYTicks(presentValues, series.unit, locale),
			latestYear,
			latestDisplay: latestFmt.display,
			latestExact: latestFmt.exact,
			latestTag: fill(fsCopy.indicatorLatestTag, { year: latestYear, amount: latestFmt.display }),
			sourcePublisher,
		});
	}

	// --- Section (c): Tax rates (Hebesätze) step chart ---
	const taxRatesChart = buildCombinedTaxRates(stats, locale);

	// --- Section (d): Folded complete table of every indicator and year + CSV ---
	const allRows: AllIndicatorsTableRow[] = stats.indicators.map((series) => {
		const map = pointMap(series);
		const src = sourcesByKey.get(series.source_key);
		const isChange = series.is_change === true;
		const seriesBreaks = extractSeriesBreaks(series, locale);
		const breaksByYear = new Map<number, string>();
		for (const b of seriesBreaks) {
			const existing = breaksByYear.get(b.year);
			breaksByYear.set(b.year, existing ? `${existing} · ${b.text}` : b.text);
		}
		const breaksText =
			seriesBreaks.length > 0
				? seriesBreaks
						.map((b) => (new RegExp(`^${b.year}\\b`).test(b.text) ? b.text : `${b.year}: ${b.text}`))
						.join(" | ")
				: null;
		return {
			code: series.code,
			label: seriesLabel(series, locale),
			unitLabel: fsCopy.units[series.unit],
			sourcePublisher: src?.publisher ?? series.source_key,
			cells: yearsAsc.map((year) => {
				const pt = map.get(year);
				if (pt === undefined) return null;
				if (isChange && pt.yoy_blocked_by_break === true) {
					return { display: fsCopy.notComparable, exact: fsCopy.notComparable, unitLabel: fsCopy.notComparable };
				}
				return formatStatValue(readPointExactNumber(pt), series.unit, locale, { signed: isChange });
			}),
			cellBreaks: yearsAsc.map((year) => (map.has(year) ? (breaksByYear.get(year) ?? null) : null)),
			breaksText,
		};
	});
	const hasAnyAllBreaks = allRows.some((r) => r.breaksText !== null);

	const allCsvHeaders = [
		fsCopy.csvColCode,
		fsCopy.csvColIndicator,
		fsCopy.csvColUnit,
		fsCopy.csvColSource,
		...yearsAsc.map(String),
		...(hasAnyAllBreaks ? [fsCopy.breaksColHeader] : []),
	];
	const allCsvRows = stats.indicators.map((series, idx) => {
		const map = pointMap(series);
		const src = sourcesByKey.get(series.source_key);
		return [
			series.code,
			seriesLabel(series, locale),
			series.unit,
			src?.publisher ?? series.source_key,
			...yearsAsc.map((year) => {
				const pt = map.get(year);
				return pt ? formatExactCsvValue(pt) : "";
			}),
			...(hasAnyAllBreaks ? [allRows[idx]?.breaksText ?? ""] : []),
		];
	});

	return {
		firstYear,
		lastYear,
		indicatorsFirstYear: keyIndicatorsSpan.firstYear,
		indicatorsLastYear: keyIndicatorsSpan.lastYear,
		yearsAsc,
		yearsDesc,
		sources,
		debtChart,
		debtZeroNote,
		euroDebt,
		indicatorCharts,
		zeroIndicators,
		taxRatesChart,
		allTable: {
			yearsAsc,
			rows: allRows,
			hasAnyBreaks: hasAnyAllBreaks,
			csvHref: buildCsvHref(allCsvHeaders, allCsvRows),
			csvFileName: financeStatsCsvFileName(locale, "all"),
		},
	};
}

function joinList(items: readonly string[], locale: Locale): string {
	if (items.length <= 1) return items[0] ?? "";
	const conj = copy[locale].ui.listConjunction;
	if (items.length === 2) return `${items[0]}${conj}${items[1]}`;
	return `${items.slice(0, -1).join(", ")}${conj}${items[items.length - 1]}`;
}

/**
 * Build the Method page's official finance-statistics body text from the
 * released finance-statistics and population answers so source names, census
 * reset years and non-public-only debt years come straight from API data.
 */
export function buildFinanceStatsMethodBody(
	stats: FinanceStats,
	population: Population | null,
	locale: Locale,
): string {
	const history = requireHistory(stats);
	const sec = copy[locale].pages.method.financeStatsSection;
	const sourceCount = stats.sources.length;
	const sourceNames = joinList(
		stats.sources.map((s) => s.title),
		locale,
	);
	let baseBody: string;
	if (sourceCount === 1) {
		const singleSentence = fill(sec.sourcesSentenceOne, { sources: sourceNames });
		baseBody = sec.body.replace(/[^.\s][^.]*\{sourceCount\}[^.]*\./, singleSentence);
	} else {
		baseBody = fill(sec.body, { sourceCount, sources: sourceNames });
	}

	const parts = [baseBody];

	// Census reset years come strictly from the bevoelkerung population answer,
	// intersected with the per-resident indicators' year span.
	const perResYears: number[] = [];
	for (const ind of stats.indicators) {
		if (ind.unit === "EUR_per_resident") {
			for (const pt of ind.values) {
				perResYears.push(pt.fiscal_year);
			}
		}
	}
	const censusBreaks = populationCensusBreakMarks(perResYears, "EUR_per_resident", population, locale);
	if (censusBreaks.length > 0) {
		const yearsText = joinList(
			censusBreaks.map((b) => String(b.year)),
			locale,
		);
		parts.push(
			fill(censusBreaks.length === 1 ? sec.censusClauseOne : sec.censusClauseMany, {
				years: yearsText,
			}),
		);
	}

	// Non-public-only debt years come straight from stats.history.debt.non_public_only_years.
	const nonPublicOnlyYears = history.debt.non_public_only_years;
	if (nonPublicOnlyYears.length > 0) {
		const yearsText = joinList(nonPublicOnlyYears.map(String), locale);
		parts.push(
			fill(nonPublicOnlyYears.length === 1 ? sec.nonPublicDebtClauseOne : sec.nonPublicDebtClauseMany, {
				years: yearsText,
			}),
		);
	}

	return parts.join(" ");
}

/** Whether `financeStats` supplies any tax or tax-rate series that renders `#steuern` on `/verlauf/`. */
export function hasFinanceStatsTaxesSection(stats: FinanceStats): boolean {
	const byCode = new Map(stats.indicators.map((ind) => [ind.code, ind]));
	const history = requireHistory(stats);
	const hasTaxSeries =
		history.taxes.series.some((s) => (byCode.get(s.code)?.values.length ?? 0) > 0) ||
		Boolean(history.taxes.shared_taxes_code && (byCode.get(history.taxes.shared_taxes_code)?.values.length ?? 0) > 0);
	const hasTaxRates = Boolean(history.tax_rates?.series.some((s) => s.points.length > 0));
	return hasTaxSeries || hasTaxRates;
}

/** Whether `financeStats` supplies any district/state series that renders `#kreis-und-land` on `/verlauf/`. */
export function hasFinanceStatsDistrictSection(stats: FinanceStats): boolean {
	const byCode = new Map(stats.indicators.map((ind) => [ind.code, ind]));
	const ds = requireHistory(stats).district_state;
	return Boolean(
		(ds.key_grants_per_resident_code && (byCode.get(ds.key_grants_per_resident_code)?.values.length ?? 0) > 0) ||
			(ds.levy_per_resident_code && (byCode.get(ds.levy_per_resident_code)?.values.length ?? 0) > 0),
	);
}
