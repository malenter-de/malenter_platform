// Pure domain helpers and view-model builders for the standalone official
// finance-statistics dataset (`finanzstatistik`). Every indicator's label and
// unit come strictly from the API answer (`FinanceIndicatorSeries`), never
// from a portal list. Uses only `--hh-whole` ("neutral") for debt/spending and
// `--hh-income` (`INCOME_SLOT` / `incomeColour`) for revenue and tax rates.
// Touches no filesystem or network.

import type { OverviewChartSlotInput } from "../components/YearsOverviewChart.svelte";
import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { financeStatsCsvFileName, tableCsvDataHref, urlHost } from "../i18n/routes.ts";
import type {
	FinanceIndicatorSeries,
	FinanceIndicatorUnit,
	FinanceSeriesBreak,
	FinanceStats,
	FinanceStatsSource,
	FinanceStatsSourceFile,
	Population,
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

/** Formatted value derived from an indicator's numeric figure and unit. */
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

/** Bar chart + folded table model for core-budget debt per resident (2006–2024). */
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

/** Row for core-budget total debt in euros (2022–2024) from the statistical office. */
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

/** Row for a year that reports non-public-sector debt only (2021), never total debt. */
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

/** Model for one of the seven small per-resident indicator bar charts. */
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

/** One sentence for a key indicator whose reported values are all zero (M3: no chart). */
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

/** Revenue-side indicator codes drawn in `--hh-income` (`INCOME_SLOT`); all others use `--hh-whole` ("neutral"). */
const REVENUE_INDICATOR_CODES = new Set<string>([
	"tax_revenue_4y_avg_per_resident",
	"grundsteuer_b_per_resident",
	"gewerbesteuer_net_per_resident",
	"key_grants_per_resident",
	"income_tax_share_per_resident",
	"general_revenue_per_resident",
	"available_revenue_per_resident",
	"current_receipts_per_resident",
	"financial_receipts_per_resident",
	"state_investment_grants_per_resident",
	"social_cost_reimbursement_per_resident",
	"hebesatz_grundsteuer_b",
	"hebesatz_gewerbesteuer",
	"property_tax_a_revenue",
	"property_tax_a_rate",
	"property_tax_b_revenue",
	"property_tax_b_rate",
	"property_tax_b_per_resident",
	"trade_tax_revenue",
	"trade_tax_rate",
	"shared_taxes_share",
	"income_tax_share",
	"turnover_tax_share",
	"tax_strength_total",
	"tax_strength_per_resident",
	"bylaw_property_tax_a_rate",
	"bylaw_property_tax_b_rate",
	"bylaw_trade_tax_rate",
]);

/** The seven key per-resident indicators shown as small charts (Requirement 2b). */
const KEY_INDICATOR_CODES = [
	"tax_revenue_4y_avg_per_resident",
	"grundsteuer_b_per_resident",
	"gewerbesteuer_net_per_resident",
	"key_grants_per_resident",
	"personnel_payments_per_resident",
	"social_benefits_per_resident",
	"capital_expenditure_per_resident",
] as const;

function roundHalfAwayFromZero(value: number): number {
	const roundedAbs = Math.floor(Math.abs(value) + 0.5);
	return roundedAbs === 0 ? 0 : value < 0 ? -roundedAbs : roundedAbs;
}

/** Return the answer's own display label for `series` in `locale`. */
function seriesLabel(series: FinanceIndicatorSeries, locale: Locale): string {
	return locale === "de" ? series.label_de : series.label_en;
}

/** Map an indicator code to its portal colour slot: revenue in `--hh-income`, debt and spending in `--hh-whole`. */
export function indicatorColourSlot(code: string): ChartSlot {
	return REVENUE_INDICATOR_CODES.has(code) ? INCOME_SLOT : "neutral";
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

const CENSUS_YEAR_PATTERNS = [
	/\b(?:zensus|volkszählung|census)\b[^0-9]{0,20}(\d{4})/gi,
	/\b(\d{4})\s+(?:census)\b/gi,
] as const;

function extractCensusYears(text: string): number[] {
	const years: number[] = [];
	for (const pattern of CENSUS_YEAR_PATTERNS) {
		pattern.lastIndex = 0;
		for (const match of text.matchAll(pattern)) {
			const year = Number.parseInt(match[1], 10);
			if (Number.isFinite(year) && !years.includes(year)) {
				years.push(year);
			}
		}
	}
	return years;
}

/**
 * Detect census breaks strictly where the source data states one:
 *   1. A change in `PopulationFigure.basis` in chronological order inside the
 *      per-resident series' year span, or a census year explicitly named in
 *      `PopulationFigure.basis` (e.g. "Zensus 2011", "Zensus 2022") that falls
 *      strictly inside `(minYear, maxYear]`.
 *   2. An explicit census year named in `sourceWording` (e.g. "Zensus 2011",
 *      "Volkszählung 2022", "2022 census").
 *
 * Never fabricates fixed break years when neither source states a census
 * transition. Always returns `[]` for non-per-resident units (`EUR`, `percent`).
 */
export function detectFinanceStatsCensusBreaks(
	years: readonly number[],
	unit: FinanceIndicatorUnit,
	population: Population | null,
	locale: Locale,
	sourceWording?: string | null,
): CensusBreakMark[] {
	if (unit !== "EUR_per_resident" || years.length < 2) {
		return [];
	}
	const minYear = Math.min(...years);
	const maxYear = Math.max(...years);
	const fsCopy = copy[locale].financeStats;
	const byYear = new Map<number, string>();

	const formatCensusYearLabel = (year: number): string => {
		if (year === 2011) return fsCopy.censusBreak2011;
		if (year === 2022) return fsCopy.censusBreak2022;
		return fill(fsCopy.censusBreakYearFallback, { year });
	};

	const recordBreak = (year: number, label: string): void => {
		if (Number.isFinite(year) && year > minYear && year <= maxYear && !byYear.has(year)) {
			byYear.set(year, label);
		}
	};

	// 1. Inspect explicit census-basis transitions and named census years in the standalone population dataset.
	if (population && population.figures.length > 0) {
		const sorted = [...population.figures].sort((a, b) => a.reference_date.localeCompare(b.reference_date));
		let prevBasis = sorted[0]?.basis?.trim() ?? "";
		for (let i = 1; i < sorted.length; i++) {
			const fig = sorted[i];
			const currBasis = fig.basis?.trim() ?? "";
			if (!currBasis) continue;
			if (prevBasis && currBasis !== prevBasis) {
				const year = Number.parseInt(fig.reference_date.slice(0, 4), 10);
				const namedYears = extractCensusYears(currBasis);
				const label = namedYears.includes(year) ? formatCensusYearLabel(year) : currBasis;
				recordBreak(year, label);
			}
			prevBasis = currBasis;
		}
		for (const fig of sorted) {
			const basis = fig.basis?.trim() ?? "";
			if (!basis) continue;
			for (const censusYear of extractCensusYears(basis)) {
				recordBreak(censusYear, formatCensusYearLabel(censusYear));
			}
		}
	}

	// 2. Inspect explicit census years stated in the indicator's own source_wording.
	const wording = sourceWording?.trim() ?? "";
	if (wording) {
		for (const year of extractCensusYears(wording)) {
			recordBreak(year, formatCensusYearLabel(year));
		}
	}

	return [...byYear.entries()].sort((a, b) => a[0] - b[0]).map(([year, label]) => ({ year, label }));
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
 * verbatim from the API payload and falls back to `detectFinanceStatsCensusBreaks`
 * only when the payload carries no `breaks` array (legacy fixtures).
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
	const fallback = detectFinanceStatsCensusBreaks(
		series.values.map((v) => v.fiscal_year),
		series.unit,
		population,
		locale,
		series.source_wording,
	);
	return { marks: fallback, notes: [] };
}

interface TaxRatePairSpec {
	id: string;
	statCode: string;
	bylawCode: string;
	lineStyle: "solid" | "dashed" | "dotted";
	markerShape: "circle" | "square" | "diamond";
	shadeRank: number;
}

const STAT_TAX_RATE_PAIRS: readonly TaxRatePairSpec[] = [
	{
		id: "property_tax_b_rate",
		statCode: "property_tax_b_rate",
		bylawCode: "bylaw_property_tax_b_rate",
		lineStyle: "solid",
		markerShape: "circle",
		shadeRank: 1,
	},
	{
		id: "property_tax_a_rate",
		statCode: "property_tax_a_rate",
		bylawCode: "bylaw_property_tax_a_rate",
		lineStyle: "dotted",
		markerShape: "diamond",
		shadeRank: 3,
	},
	{
		id: "trade_tax_rate",
		statCode: "trade_tax_rate",
		bylawCode: "bylaw_trade_tax_rate",
		lineStyle: "dashed",
		markerShape: "square",
		shadeRank: 4,
	},
];

const WEGWEISER_TAX_RATE_PAIRS: readonly TaxRatePairSpec[] = [
	{
		id: "hebesatz_grundsteuer_b",
		statCode: "hebesatz_grundsteuer_b",
		bylawCode: "bylaw_property_tax_b_rate",
		lineStyle: "solid",
		markerShape: "circle",
		shadeRank: 1,
	},
	{
		id: "hebesatz_gewerbesteuer",
		statCode: "hebesatz_gewerbesteuer",
		bylawCode: "bylaw_trade_tax_rate",
		lineStyle: "dashed",
		markerShape: "square",
		shadeRank: 4,
	},
];

/**
 * Build combined local tax assessment rates ("one line per tax: statistics as
 * far as they reach, then the bylaws, the source named for each year and the
 * change of source marked"). Verifies that overlapping years agree identically
 * and throws loudly on any disagreement.
 */
export function buildCombinedTaxRates(
	stats: FinanceStats,
	locale: Locale,
	sharedYearsAsc?: readonly number[],
): TaxRatesChartModel | null {
	const fsCopy = copy[locale].financeStats;
	const byCode = new Map(stats.indicators.map((ind) => [ind.code, ind]));
	const sourcesByKey = new Map(stats.sources.map((s) => [s.key, s]));

	const hasRealTaxStats = STAT_TAX_RATE_PAIRS.some((p) => (byCode.get(p.statCode)?.values.length ?? 0) > 0);
	const activeSpecs = hasRealTaxStats ? STAT_TAX_RATE_PAIRS : WEGWEISER_TAX_RATE_PAIRS;

	const resolvedPairs = activeSpecs
		.map((spec) => {
			const statSeries = byCode.get(spec.statCode) ?? null;
			const bylawSeries = byCode.get(spec.bylawCode) ?? null;
			if (!statSeries?.values.length && !bylawSeries?.values.length) return null;
			return { spec, statSeries, bylawSeries };
		})
		.filter(
			(
				entry,
			): entry is {
				spec: TaxRatePairSpec;
				statSeries: FinanceIndicatorSeries | null;
				bylawSeries: FinanceIndicatorSeries | null;
			} => entry !== null,
		);

	if (resolvedPairs.length === 0) return null;

	const involvedSeries: FinanceIndicatorSeries[] = [];
	for (const p of resolvedPairs) {
		if (p.statSeries) involvedSeries.push(p.statSeries);
		if (p.bylawSeries) involvedSeries.push(p.bylawSeries);
	}
	const ownSpan = collectSeriesYearSpan(involvedSeries);
	if (ownSpan.yearsAsc.length === 0) return null;
	const yearsAsc = sharedYearsAsc && sharedYearsAsc.length > 0 ? [...sharedYearsAsc] : ownSpan.yearsAsc;

	const allRateValues: number[] = [];
	const allBreaks: ResolvedSeriesBreak[] = [];
	const overlapYearsSet = new Set<number>();
	let statLastYear: number | null = null;
	let bylawFirstContinuationYear: number | null = null;
	let statSourceName = "";
	let bylawSourceName = "";

	const seriesModels: StepChartSeries[] = [];
	const perYearSource = new Map<number, { kind: "statistics" | "bylaw"; label: string }>();
	const perYearValues = new Map<number, (FormattedStatValue | null)[]>();

	for (const yr of ownSpan.yearsAsc) {
		perYearValues.set(
			yr,
			resolvedPairs.map(() => null),
		);
	}

	resolvedPairs.forEach((pair, pairIdx) => {
		const { spec, statSeries, bylawSeries } = pair;
		const primarySeries = statSeries ?? (bylawSeries as FinanceIndicatorSeries);
		const label = seriesLabel(primarySeries, locale);
		const unitLabel = fsCopy.units[primarySeries.unit];
		const statSrc = statSeries ? sourcesByKey.get(statSeries.source_key) : undefined;
		const bylawSrc = bylawSeries ? sourcesByKey.get(bylawSeries.source_key) : undefined;
		if (statSrc && !statSourceName) statSourceName = statSrc.publisher;
		if (bylawSrc && !bylawSourceName) bylawSourceName = bylawSrc.title;

		const statMap = new Map((statSeries?.values ?? []).map((v) => [v.fiscal_year, v]));
		const bylawMap = new Map((bylawSeries?.values ?? []).map((v) => [v.fiscal_year, v]));

		// Verify overlapping years agree identically between statistics and bylaws.
		for (const [yr, statPt] of statMap.entries()) {
			const bylawPt = bylawMap.get(yr);
			if (bylawPt !== undefined) {
				if (statPt.value !== bylawPt.value) {
					throw new Error(
						`Tax rate mismatch for ${spec.id} in ${yr}: statistics=${statPt.value}, bylaw=${bylawPt.value}`,
					);
				}
				overlapYearsSet.add(yr);
			}
			if (statLastYear === null || yr > statLastYear) statLastYear = yr;
		}

		const pairBreaks = [
			...extractSeriesBreaks(statSeries, locale, { minYear: ownSpan.firstYear, maxYear: ownSpan.lastYear }),
			...extractSeriesBreaks(bylawSeries, locale, { minYear: ownSpan.firstYear, maxYear: ownSpan.lastYear }),
		].map((b) => ({
			...b,
			label: b.kind === "source" ? fsCopy.breakSourceMark : fsCopy.taxRatesBreakShortMark,
		}));
		allBreaks.push(...pairBreaks);
		const seriesBreakYears = [...new Set(pairBreaks.map((b) => b.year))].sort((a, b) => a - b);

		const points: StepSeriesPoint[] = yearsAsc.map((year) => {
			const statPt = statMap.get(year);
			const bylawPt = bylawMap.get(year);
			const chosen = statPt ?? bylawPt;
			if (!chosen) {
				return {
					year,
					value: null,
					display: null,
					exact: null,
					markAlt: `${label}, ${fill(fsCopy.slotMissingAlt, { year })}`,
				};
			}
			const sourceKind: "statistics" | "bylaw" = statPt ? "statistics" : "bylaw";
			if (sourceKind === "bylaw" && (bylawFirstContinuationYear === null || year < bylawFirstContinuationYear)) {
				bylawFirstContinuationYear = year;
			}
			const srcLabel =
				sourceKind === "statistics"
					? (statSrc?.publisher ?? statSeries?.source_key ?? "")
					: (bylawSrc?.title ?? bylawSeries?.source_key ?? "");
			allRateValues.push(chosen.value);
			const fmt = formatStatValue(chosen.value, primarySeries.unit, locale);
			const rowVals = perYearValues.get(year);
			if (rowVals) rowVals[pairIdx] = fmt;
			if (!perYearSource.has(year) || sourceKind === "bylaw") {
				perYearSource.set(year, { kind: sourceKind, label: srcLabel });
			}
			return {
				year,
				value: chosen.value,
				display: fmt.display,
				exact: fmt.exact,
				markAlt: `${label}, ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}${srcLabel ? ` (${srcLabel})` : ""}`,
				sourceKind,
				sourceLabel: srcLabel,
				page: chosen.page,
			};
		});

		seriesModels.push({
			code: primarySeries.code,
			label,
			unitLabel,
			colorSlot: indicatorColourSlot(primarySeries.code),
			colorShade: incomeColour(spec.shadeRank).shade ?? 2,
			lineStyle: spec.lineStyle,
			markerShape: spec.markerShape,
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
	if (statLastYear !== null && bylawFirstContinuationYear !== null && bylawFirstContinuationYear > statLastYear) {
		const overlapYears = [...overlapYearsSet].sort((a, b) => a - b);
		sourceTransition = {
			year: bylawFirstContinuationYear,
			label: fsCopy.breakSourceMark,
			markerLegend: fill(fsCopy.taxRatesBylawLegend, { year: bylawFirstContinuationYear }),
			note: fill(fsCopy.taxRatesSourceNote, {
				statLastYear,
				statSource: statSourceName,
				bylawFirstYear: bylawFirstContinuationYear,
				bylawSource: bylawSourceName,
			}),
			statSource: statSourceName,
			bylawSource: bylawSourceName,
			statLastYear,
			bylawFirstYear: bylawFirstContinuationYear,
			overlapYears,
		};
	}

	const breaksByYear = new Map<number, string[]>();
	for (const note of breakNotes) {
		const arr = breaksByYear.get(note.year) ?? [];
		arr.push(note.text);
		breaksByYear.set(note.year, arr);
	}

	const tableRows: TaxRatesTableRow[] = ownSpan.yearsAsc.map((year) => {
		const srcInfo = perYearSource.get(year) ?? { kind: "statistics" as const, label: statSourceName };
		return {
			year,
			values: perYearValues.get(year) ?? resolvedPairs.map(() => null),
			sourceLabel: srcInfo.label,
			sourceKind: srcInfo.kind,
			breakNotes: breaksByYear.get(year) ?? [],
		};
	});

	const latestBreak = breakNotes.length > 0 ? breakNotes[breakNotes.length - 1] : null;
	const seriesNames = seriesModels.map((s) => s.label).join(", ");
	const altSummaries = seriesModels.map((s) => {
		const present = s.points.filter((p) => p.value !== null && p.display !== null);
		const first = present[0];
		const last = present[present.length - 1];
		if (!first || !last) return s.label;
		return `${s.label}: ${first.year} ${first.display}, ${last.year} ${last.display}`;
	});

	return {
		firstYear: ownSpan.firstYear,
		lastYear: ownSpan.lastYear,
		captionTitle: fill(fsCopy.taxRatesChartCaption, {
			firstYear: ownSpan.firstYear,
			lastYear: ownSpan.lastYear,
		}),
		leadBreakSentence: latestBreak ? latestBreak.text : null,
		sentence: fill(fsCopy.taxRatesChartSentence, {
			series: seriesNames,
			firstYear: ownSpan.firstYear,
			lastYear: ownSpan.lastYear,
		}),
		altSentence: `${fill(fsCopy.taxRatesChartAltPrefix, { firstYear: ownSpan.firstYear, lastYear: ownSpan.lastYear })} ${altSummaries.join("; ")}.`,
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
		for (const pt of ind.values) {
			if (pt.fiscal_year < minYear) minYear = pt.fiscal_year;
			if (pt.fiscal_year > maxYear) maxYear = pt.fiscal_year;
		}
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

function collectYearSpan(stats: FinanceStats): { firstYear: number; lastYear: number; yearsAsc: number[] } {
	return collectSeriesYearSpan(stats.indicators);
}

function valueMap(series: FinanceIndicatorSeries | undefined): Map<number, number> {
	const map = new Map<number, number>();
	if (!series) return map;
	for (const pt of series.values) {
		map.set(pt.fiscal_year, pt.value);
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

/** Return true when an indicator has at least one reported value and every value is 0. */
export function isSeriesAllZero(series: Pick<FinanceIndicatorSeries, "values">): boolean {
	return series.values.length > 0 && series.values.every((v) => v.value === 0);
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
	const byYear = valueMap(series);
	return yearsAsc.map((year) => {
		const raw = byYear.get(year);
		if (raw === undefined) {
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

function buildDebtHighlightFromSeries(
	series: FinanceIndicatorSeries,
	fiscalYear: number,
	value: number,
	sourcesByKey: ReadonlyMap<string, FinanceStatsSource>,
	firstYear: number,
	lastYear: number,
	locale: Locale,
	totalSeries?: FinanceIndicatorSeries | null,
): DebtHighlight {
	const formatted = formatStatValue(value, series.unit, locale);
	const pc = copy[locale].perCapita;
	const src = sourcesByKey.get(series.source_key);
	const totalPt = totalSeries?.values.find((v) => v.fiscal_year === fiscalYear);
	const totalFmt =
		totalSeries && totalPt !== undefined
			? formatStatValue(totalPt.value, totalSeries.unit, locale, { shortEur: true })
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
	};
}

/**
 * Select the single primary per-resident core-budget debt series shared across
 * the start-page card, covered year-root lines, and the `/statistik/` headline
 * bar chart so every entry point matches the chart without silent publisher
 * switches between years. Prefers Wegweiser Kommune (full multi-year series
 * back to 2006) and falls back to the statistical office's per-resident series
 * when Wegweiser is absent.
 */
function selectPrimaryDebtPerResidentSeries(stats: FinanceStats): FinanceIndicatorSeries | null {
	return (
		stats.indicators.find((i) => i.code === "wegweiser_debt_core_per_resident") ??
		stats.indicators.find((i) => i.code === "debt_core_per_resident") ??
		null
	);
}

/**
 * Select the newest available per-resident core-budget debt figure for the start
 * page card from the same primary series plotted in the headline debt chart.
 */
export function selectNewestDebtPerResident(stats: FinanceStats | null, locale: Locale): DebtHighlight | null {
	if (!stats || stats.indicators.length === 0) return null;
	const primary = selectPrimaryDebtPerResidentSeries(stats);
	if (!primary || primary.values.length === 0) return null;

	const { firstYear, lastYear } = collectYearSpan(stats);
	const newest = primary.values.reduce(
		(best, pt) => (pt.fiscal_year > best.fiscal_year ? pt : best),
		primary.values[0],
	);
	const sourcesByKey = new Map(stats.sources.map((s) => [s.key, s]));
	const totalSeries = stats.indicators.find((i) => i.code === "debt_core_total") ?? null;
	return buildDebtHighlightFromSeries(
		primary,
		newest.fiscal_year,
		newest.value,
		sourcesByKey,
		firstYear,
		lastYear,
		locale,
		totalSeries,
	);
}

/**
 * Look up per-resident core-budget debt for a specific `fiscalYear` (used for
 * the quiet line on covered year root pages) from the same primary series
 * plotted in the headline debt chart. Returns null when the series does not
 * cover `fiscalYear`.
 */
export function selectDebtPerResidentForYear(
	stats: FinanceStats | null,
	fiscalYear: number,
	locale: Locale,
): DebtHighlight | null {
	if (!stats || stats.indicators.length === 0) return null;
	const primary = selectPrimaryDebtPerResidentSeries(stats);
	if (!primary) return null;
	const pt = primary.values.find((v) => v.fiscal_year === fiscalYear);
	if (pt === undefined) return null;

	const sourcesByKey = new Map(stats.sources.map((s) => [s.key, s]));
	const { firstYear, lastYear } = collectYearSpan(stats);
	const totalSeries = stats.indicators.find((i) => i.code === "debt_core_total") ?? null;
	return buildDebtHighlightFromSeries(
		primary,
		fiscalYear,
		pt.value,
		sourcesByKey,
		firstYear,
		lastYear,
		locale,
		totalSeries,
	);
}

/**
 * Build dataset file link entries for a finance-statistics source strictly from
 * the publisher's `official_url` values in `indicators.csv`. Never falls back
 * to linking the publisher front-page address (`src.address`).
 */
export function buildFinanceStatsSourceFiles(
	src: FinanceStatsSource,
	sourceFiles: readonly FinanceStatsSourceFile[] | undefined,
	locale: Locale,
): { files: FinanceStatsSourceFileLink[]; summary: string | null } {
	const fsCopy = copy[locale].financeStats;
	if (!sourceFiles || sourceFiles.length === 0) {
		return { files: [], summary: null };
	}
	if (sourceFiles.length === 1) {
		const only = sourceFiles[0];
		const host = urlHost(only.url);
		return {
			files: [{ url: only.url, label: fill(fsCopy.sourceLinkLabel, { title: src.title, host }), host }],
			summary: null,
		};
	}
	const files: FinanceStatsSourceFileLink[] = sourceFiles.map((entry) => {
		const host = urlHost(entry.url);
		const file = fileNameFromUrl(entry.url);
		const years =
			entry.years.length === 0
				? ""
				: entry.years.length === 1
					? String(entry.years[0])
					: `${entry.years[0]}–${entry.years[entry.years.length - 1]}`;
		return {
			url: entry.url,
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
	sourceFilesByKey?: ReadonlyMap<string, readonly FinanceStatsSourceFile[]>,
): FinanceStatsPageModel {
	const fsCopy = copy[locale].financeStats;
	// Validate the release licence upfront so an unknown SPDX id fails the build.
	resolveLicence(stats.release.licence);
	const { firstYear, lastYear, yearsAsc } = collectYearSpan(stats);
	const yearsDesc = [...yearsAsc].reverse();
	const sourcesByKey = new Map(stats.sources.map((s) => [s.key, s]));
	const byCode = new Map(stats.indicators.map((ind) => [ind.code, ind]));

	const sources: FinanceStatsSourceCard[] = stats.sources.map((src) => {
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

	// --- Section (a): Debt per resident bar chart + folded debt table ---
	const wegweiserDebt = byCode.get("wegweiser_debt_core_per_resident");
	const statOfficeDebtPerRes = byCode.get("debt_core_per_resident");
	const debtTotalEur = byCode.get("debt_core_total");
	const debtNonPublicEur = byCode.get("debt_non_public_total");
	const debtYoyPct = byCode.get("debt_core_yoy_pct");

	const primaryDebtSeries = selectPrimaryDebtPerResidentSeries(stats);
	const debtSpan = collectSeriesYearSpan(
		[primaryDebtSeries, wegweiserDebt, statOfficeDebtPerRes, debtTotalEur, debtNonPublicEur].filter(
			(s): s is FinanceIndicatorSeries => s !== null && s !== undefined,
		),
	);
	let debtChart: DebtChartModel | null = null;
	let debtZeroNote: ZeroIndicatorNoteModel | null = null;
	if (primaryDebtSeries && debtSpan.yearsAsc.length > 0 && isSeriesAllZero(primaryDebtSeries)) {
		const label = seriesLabel(primaryDebtSeries, locale);
		const src = sourcesByKey.get(primaryDebtSeries.source_key);
		const sourcePublisher = src?.publisher ?? primaryDebtSeries.source_key;
		const seriesFirst = Math.min(...primaryDebtSeries.values.map((v) => v.fiscal_year));
		const seriesLast = Math.max(...primaryDebtSeries.values.map((v) => v.fiscal_year));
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
		const presentValues = primaryDebtSeries.values.map((v) => v.value);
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
		const wegMap = valueMap(wegweiserDebt);
		const statPerResMap = valueMap(statOfficeDebtPerRes);
		const totalEurMap = valueMap(debtTotalEur);
		const nonPublicMap = valueMap(debtNonPublicEur);

		const tableRows: DebtTableRow[] = debtSpan.yearsAsc.map((year) => {
			const wv = wegMap.get(year);
			const sv = statPerResMap.get(year);
			const tv = totalEurMap.get(year);
			const npv = nonPublicMap.get(year);
			return {
				fiscalYear: year,
				wegweiserPerResident:
					wegweiserDebt && wv !== undefined ? formatStatValue(wv, wegweiserDebt.unit, locale) : null,
				statOfficePerResident:
					statOfficeDebtPerRes && sv !== undefined ? formatStatValue(sv, statOfficeDebtPerRes.unit, locale) : null,
				totalEur: debtTotalEur && tv !== undefined ? formatStatValue(tv, debtTotalEur.unit, locale) : null,
				nonPublicEur:
					debtNonPublicEur && npv !== undefined ? formatStatValue(npv, debtNonPublicEur.unit, locale) : null,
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
			if (wegweiserDebt) row.push(wegMap.has(year) ? String(wegMap.get(year)) : "");
			if (statOfficeDebtPerRes) row.push(statPerResMap.has(year) ? String(statPerResMap.get(year)) : "");
			if (debtTotalEur) row.push(totalEurMap.has(year) ? String(totalEurMap.get(year)) : "");
			if (debtNonPublicEur) row.push(nonPublicMap.has(year) ? String(nonPublicMap.get(year)) : "");
			if (hasAnyDebtBreaks) row.push((debtBreaksByYear.get(year) ?? []).join(" | "));
			return row;
		});

		const firstPresent = primaryDebtSeries.values[0];
		const lastPresent = primaryDebtSeries.values[primaryDebtSeries.values.length - 1];
		const altParts = [
			fill(fsCopy.debtChartAltPrefix, { label, firstYear: debtSpan.firstYear, lastYear: debtSpan.lastYear }),
		];
		if (firstPresent && lastPresent) {
			const fFmt = formatStatValue(firstPresent.value, primaryDebtSeries.unit, locale);
			const lFmt = formatStatValue(lastPresent.value, primaryDebtSeries.unit, locale);
			altParts.push(
				`${fill(fsCopy.slotPointAlt, { year: firstPresent.fiscal_year, display: fFmt.display, exact: fFmt.exact })}; ${fill(fsCopy.slotPointAlt, { year: lastPresent.fiscal_year, display: lFmt.display, exact: lFmt.exact })}.`,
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
			colorSlot: indicatorColourSlot(primaryDebtSeries.code),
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
			perResidentDiffNote: wegweiserDebt && statOfficeDebtPerRes ? fsCopy.debtPerResidentDiffNote : null,
			tableRows,
			csvHref: buildCsvHref(csvHeaders, csvRows),
			csvFileName: financeStatsCsvFileName(locale, "debt"),
		};
	}

	// --- Requirement 3: Debt in euros beside the per-resident series ---
	let euroDebt: EuroDebtPanelModel | null = null;
	if (debtTotalEur || debtNonPublicEur) {
		const refSeries = debtTotalEur ?? debtNonPublicEur;
		const src = refSeries ? sourcesByKey.get(refSeries.source_key) : undefined;
		const totalYears = new Set((debtTotalEur?.values ?? []).map((v) => v.fiscal_year));
		const statPerResMap = valueMap(statOfficeDebtPerRes);
		const yoyMap = valueMap(debtYoyPct);
		const yoyBreakYears = new Set(extractSeriesBreaks(debtYoyPct, locale).map((b) => b.year));
		const euroDebtBreakNotes = mergeBreakNotes([
			extractSeriesBreaks(debtTotalEur, locale),
			extractSeriesBreaks(debtNonPublicEur, locale),
		]);
		const euroDebtBreakYears = new Set(euroDebtBreakNotes.map((b) => b.year));

		const totalRows: EuroDebtTotalRow[] = [...(debtTotalEur?.values ?? [])]
			.sort((a, b) => b.fiscal_year - a.fiscal_year)
			.map((pt) => {
				const eurFmt = formatStatValue(pt.value, debtTotalEur?.unit ?? "EUR", locale, { shortEur: true });
				const prVal = statPerResMap.get(pt.fiscal_year);
				const prFmt =
					statOfficeDebtPerRes && prVal !== undefined
						? formatStatValue(prVal, statOfficeDebtPerRes.unit, locale)
						: null;
				const yoyVal = yoyMap.get(pt.fiscal_year);
				// A change against the year before is no figure where the counting changed in between.
				const yoyAcrossBreak = euroDebtBreakYears.has(pt.fiscal_year) || yoyBreakYears.has(pt.fiscal_year);
				const yoyFmt =
					debtYoyPct && yoyVal !== undefined && !yoyAcrossBreak
						? formatStatValue(yoyVal, debtYoyPct.unit, locale, { signed: true })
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

		// Years present ONLY in debt_non_public_total (specifically 2021) — NEVER placed in totalRows!
		const nonPublicOnlyRows: EuroDebtNonPublicRow[] = debtNonPublicEur
			? [...debtNonPublicEur.values]
					.filter((pt) => !totalYears.has(pt.fiscal_year))
					.sort((a, b) => b.fiscal_year - a.fiscal_year)
					.map((pt) => {
						const eurFmt = formatStatValue(pt.value, debtNonPublicEur.unit, locale, { shortEur: true });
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
			const hasBothPerResidentSeries = Boolean(wegweiserDebt && statOfficeDebtPerRes);
			euroDebt = {
				totalSeriesLabel: debtTotalEur ? seriesLabel(debtTotalEur, locale) : null,
				perResidentSeriesLabel: statOfficeDebtPerRes ? seriesLabel(statOfficeDebtPerRes, locale) : null,
				sourcePublisher: src?.publisher ?? "",
				sourceTitle: src?.title ?? "",
				sourceLicence: src?.licence ?? stats.release.licence,
				comparisonNote: hasBothPerResidentSeries ? fsCopy.euroDebtComparisonNote : null,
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

	// --- Section (b): Key per-resident indicators (M3: zero-throughout series become one sentence, no chart) ---
	const keyIndicatorSeriesList = KEY_INDICATOR_CODES.map((code) => byCode.get(code)).filter(
		(s): s is FinanceIndicatorSeries => s !== undefined && s.values.length > 0,
	);
	const keyIndicatorsSpan = collectSeriesYearSpan(keyIndicatorSeriesList);
	const indicatorCharts: SmallIndicatorChartModel[] = [];
	const zeroIndicators: ZeroIndicatorNoteModel[] = [];
	for (const series of keyIndicatorSeriesList) {
		const label = seriesLabel(series, locale);
		const src = sourcesByKey.get(series.source_key);
		const sourcePublisher = src?.publisher ?? series.source_key;
		if (isSeriesAllZero(series)) {
			const seriesFirst = Math.min(...series.values.map((v) => v.fiscal_year));
			const seriesLast = Math.max(...series.values.map((v) => v.fiscal_year));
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
		const presentValues = series.values.map((v) => v.value);
		const resolvedBreaks = resolveSeriesChartBreaks(series, population, locale);
		const censusBreaks = resolvedBreaks.marks;
		const latest = series.values[series.values.length - 1];
		const latestFmt = formatStatValue(latest.value, series.unit, locale);

		const firstPt = series.values[0];
		const firstFmt = formatStatValue(firstPt.value, series.unit, locale);
		const altSentence = `${fill(fsCopy.indicatorChartAltPrefix, { label, firstYear: keyIndicatorsSpan.firstYear, lastYear: keyIndicatorsSpan.lastYear })} ${fill(fsCopy.slotPointAlt, { year: firstPt.fiscal_year, display: firstFmt.display, exact: firstFmt.exact })}; ${fill(fsCopy.slotPointAlt, { year: latest.fiscal_year, display: latestFmt.display, exact: latestFmt.exact })}.`;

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
			colorSlot: indicatorColourSlot(series.code),
			slots,
			censusBreaks,
			breakNotes: resolvedBreaks.notes,
			yTicks: buildBarYTicks(presentValues, series.unit, locale),
			latestYear: latest.fiscal_year,
			latestDisplay: latestFmt.display,
			latestExact: latestFmt.exact,
			latestTag: fill(fsCopy.indicatorLatestTag, { year: latest.fiscal_year, amount: latestFmt.display }),
			sourcePublisher,
		});
	}

	// --- Section (c): Tax rates (Hebesätze) step chart (statistics + budget bylaws) ---
	const taxRatesChart = buildCombinedTaxRates(stats, locale);

	// --- Section (d): Folded complete table of every indicator and year + CSV ---
	const allRows: AllIndicatorsTableRow[] = stats.indicators.map((series) => {
		const map = valueMap(series);
		const src = sourcesByKey.get(series.source_key);
		const isYoyPercent = series.unit === "percent" && /(?:^|_)yoy(?:_|$)/.test(series.code);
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
				const raw = map.get(year);
				if (raw !== undefined && isYoyPercent && breaksByYear.has(year)) {
					return { display: fsCopy.notComparable, exact: fsCopy.notComparable, unitLabel: fsCopy.notComparable };
				}
				return raw !== undefined ? formatStatValue(raw, series.unit, locale, { signed: isYoyPercent }) : null;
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
		const map = valueMap(series);
		const src = sourcesByKey.get(series.source_key);
		return [
			series.code,
			seriesLabel(series, locale),
			series.unit,
			src?.publisher ?? series.source_key,
			...yearsAsc.map((year) => (map.has(year) ? String(map.get(year)) : "")),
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
 * released finance-statistics and population payloads so the source count,
 * source names, census reset years and non-public-only debt years never go
 * stale in copy.
 */
export function buildFinanceStatsMethodBody(
	stats: FinanceStats,
	population: Population | null,
	locale: Locale,
): string {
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

	// Derive census reset years from per-resident indicators + population basis.
	const perResYears: number[] = [];
	const wordings: string[] = [];
	for (const ind of stats.indicators) {
		if (ind.unit === "EUR_per_resident") {
			for (const pt of ind.values) {
				perResYears.push(pt.fiscal_year);
			}
			if (ind.source_wording) wordings.push(ind.source_wording);
		}
	}
	const censusBreaks = detectFinanceStatsCensusBreaks(
		perResYears,
		"EUR_per_resident",
		population,
		locale,
		wordings.join(" "),
	);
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

	// Derive years where only non-public debt (never total core debt) was published.
	const totalDebtYears = new Set(
		stats.indicators.find((ind) => ind.code === "debt_core_total")?.values.map((v) => v.fiscal_year) ?? [],
	);
	const nonPublicOnlyYears = [
		...new Set(
			(stats.indicators.find((ind) => ind.code === "debt_non_public_total")?.values ?? [])
				.map((v) => v.fiscal_year)
				.filter((y) => !totalDebtYears.has(y)),
		),
	].sort((a, b) => a - b);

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
