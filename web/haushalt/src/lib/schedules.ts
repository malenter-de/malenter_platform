// Pure dataset adapter turning `getSchedules` (`/v1/budget/{ars}/schedules`)
// into neutral statement shapes (`src/lib/statement.ts`) for `#schulden`,
// `#kasse`, `#ruecklagen`, `/fragen/`, and compact assistant briefs.
//
// Rules enforced here:
// - The single allowed sum is `core_loans` + `cash_loans` of the same year,
//   both winning non-withdrawn points (`sumCoreBudgetDebt`). A missing part
//   produces `null` (no sum shown).
// - Enterprise debts (`public_institutions_gt50`, `municipal_enterprises`) are
//   kept clearly apart and never added to the core-budget total.
// - "Audited" is a point's `status === "actual"`; "planned" is any year after
//   the newest audited year. No year, municipality name, or unit is hardcoded.
// - `cash_flow_memo` `redemption_*` rows are intentionally never rendered.
// - Row names come from portal copy keyed by `row_key`; municipality-named
//   rows fall back to `printed_label`. No raw `row_key` is ever visible.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import {
	dataDocumentRoute,
	dataDocumentsRoute,
	developmentCsvFileName,
	reservesHistoryCsvFileName,
	tableCsvDataHref,
} from "../i18n/routes.ts";
import type {
	Document,
	FinanceIndicatorSeries,
	FinanceStats,
	FiscalYearValue,
	ScheduleSeries,
	ScheduleSeriesPoint,
	StatutorySchedule,
	StatutorySchedules,
} from "./api/index.ts";
import { shadeForRank } from "./colours.ts";
import {
	deduplicateAxisTicks,
	extractSeriesBreaks,
	formatExactCsvValue,
	formatStatValue,
	mergeBreakNotes,
	readPointExactNumber,
} from "./finance-stats.ts";
import { formatEuroExact, formatEuroPlain, formatEuroShort, formatOrdinal, formatPartShare } from "./format.ts";
import type {
	CashSourceItem,
	ChartBreakMarker,
	ChartBreakNote,
	ChartYTick,
	DebtHistoryColumnGroup,
	DebtHistorySection,
	DebtHistoryTableColumn,
	DebtHistoryTableRow,
	DebtMaturityBucket,
	DebtMaturityModel,
	DebtScheduleSourceLink,
	DocumentedSeriesBreak,
	FoldableCorrectionDisclosure,
	HistoryCell,
	HistorySeries,
	ReservesHistorySection,
	ReservesTableColumn,
	ReservesTableRow,
} from "./statement.ts";
import { normalizePrintedLabel } from "./text.ts";

/**
 * The single allowed sum in the portal: core-budget investment loans plus
 * cash loans of the same fiscal year, both winning non-withdrawn points.
 * Returns `null` whenever either part is absent, withdrawn, or from a
 * different year (never treats a missing part as 0).
 */
export function sumCoreBudgetDebt(
	coreLoansPoint: ScheduleSeriesPoint | null | undefined,
	cashLoansPoint: ScheduleSeriesPoint | null | undefined,
): number | null {
	if (!coreLoansPoint || !cashLoansPoint) return null;
	if (coreLoansPoint.fiscal_year === null || cashLoansPoint.fiscal_year === null) return null;
	if (coreLoansPoint.fiscal_year !== cashLoansPoint.fiscal_year) return null;
	if (coreLoansPoint.status === "withdrawn" || cashLoansPoint.status === "withdrawn") return null;
	if (coreLoansPoint.amount_eur === null || cashLoansPoint.amount_eur === null) return null;
	if (!Number.isFinite(coreLoansPoint.amount_eur) || !Number.isFinite(cashLoansPoint.amount_eur)) return null;
	return coreLoansPoint.amount_eur + cashLoansPoint.amount_eur;
}

/**
 * Resolve the human-readable row label for a statutory schedule `row_key`.
 * Known statutory form keys come from portal copy (DE & EN); custom rows named
 * by a municipality use their `printed_label`. Never exposes a raw `row_key`.
 */
export function resolveScheduleRowLabel(
	rowKey: string,
	printedLabel: string | null | undefined,
	locale: Locale,
): { label: string; lang?: "de" } {
	const labels = copy[locale].schedules.rowLabels as Record<string, string | undefined>;
	const known = labels[rowKey];
	if (known) return { label: known };
	const printed = printedLabel?.trim();
	if (printed) {
		return locale === "en"
			? { label: normalizePrintedLabel(printed), lang: "de" }
			: { label: normalizePrintedLabel(printed) };
	}
	throw new Error(`No portal copy label or printed_label available for schedule row_key "${rowKey}".`);
}

function findSchedule(schedules: StatutorySchedules | null | undefined, key: string): StatutorySchedule | null {
	if (!schedules?.schedules?.length) return null;
	return schedules.schedules.find((s) => s.key === key) ?? null;
}

function findSeries(
	schedule: StatutorySchedule | null,
	rowKey: string,
	columnMeaning?: ScheduleSeries["column_meaning"],
): ScheduleSeries | null {
	if (!schedule) return null;
	return (
		schedule.series.find(
			(ser) => ser.row_key === rowKey && (columnMeaning === undefined || ser.column_meaning === columnMeaning),
		) ?? null
	);
}

function isUsablePoint(pt: ScheduleSeriesPoint | null | undefined): pt is ScheduleSeriesPoint & {
	fiscal_year: number;
	amount_eur: number;
} {
	return Boolean(
		pt &&
			pt.fiscal_year !== null &&
			pt.status !== "withdrawn" &&
			pt.amount_eur !== null &&
			Number.isFinite(pt.amount_eur),
	);
}

function pointsByFiscalYear(series: ScheduleSeries | null): Map<number, ScheduleSeriesPoint> {
	const map = new Map<number, ScheduleSeriesPoint>();
	if (!series) return map;
	for (const pt of series.points) {
		if (pt.fiscal_year === null) continue;
		map.set(pt.fiscal_year, pt);
	}
	return map;
}

function formatScheduleDocLabel(
	pt: Pick<ScheduleSeriesPoint, "source_kind" | "source_plan_year" | "supplement">,
	locale: Locale,
): string {
	const t = copy[locale];
	if (pt.source_kind === "annual_accounts") {
		return `${t.documentKinds.annual_accounts} ${pt.source_plan_year}`;
	}
	if (pt.source_kind === "supplementary_budget") {
		const ord = formatOrdinal(pt.supplement ?? 1, locale);
		return fill(t.schedules.debt.docSupplementLabel, { ordinal: ord, year: pt.source_plan_year });
	}
	return `${t.documentKinds.budget_plan} ${pt.source_plan_year}`;
}

function escapeCsvCell(value: string): string {
	return /[",\r\n]/.test(value) ? `"${value.replaceAll('"', '""')}"` : value;
}

function buildCsvHref(headers: readonly string[], rows: readonly (readonly string[])[]): string {
	const lines = [headers.map(escapeCsvCell).join(","), ...rows.map((r) => r.map(escapeCsvCell).join(","))];
	return tableCsvDataHref(`\uFEFF${lines.join("\r\n")}\r\n`);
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

function buildEuroTicks(values: readonly number[], locale: Locale): ChartYTick[] {
	const finite = values.filter((v) => Number.isFinite(v));
	const maxVal = finite.length > 0 ? Math.max(0, ...finite) : 100;
	const minVal = finite.length > 0 ? Math.min(0, ...finite) : 0;
	const span = maxVal - minVal || 100;
	const step = niceStep(span / 4);
	const top = maxVal > 0 ? Math.ceil(maxVal / step) * step : 0;
	const bottom = minVal < 0 ? Math.floor(minVal / step) * step : 0;
	const ticks: ChartYTick[] = [];
	const stepsDown = Math.round(Math.abs(bottom) / step);
	const stepsUp = Math.round(top / step);
	for (let i = -stepsDown; i <= stepsUp; i++) {
		const val = i * step;
		const label = val === 0 ? formatEuroExact(0, locale) : formatEuroShort(val, locale).replace(/[,.]0(?=\s)/, "");
		ticks.push({ value: val, label });
	}
	return deduplicateAxisTicks(ticks);
}

function normalizeFootnoteText(raw: string): string {
	return raw
		.replace(/^(?:\*+|\d+\))\s*/, "")
		.replace(/\s+/g, " ")
		.trim();
}

export interface ScheduleDebtYearRecord {
	year: number;
	kind: "audited" | "planned";
	coreLoansPt: ScheduleSeriesPoint | null;
	cashLoansPt: ScheduleSeriesPoint | null;
	coreLoansEur: number | null;
	cashLoansEur: number | null;
	coreSumEur: number | null;
	publicInstPt: ScheduleSeriesPoint | null;
	publicInstEur: number | null;
	municipalEntPt: ScheduleSeriesPoint | null;
	municipalEntEur: number | null;
}

export interface ScheduleDebtEnterpriseRecord {
	year: number;
	publicInstPt: ScheduleSeriesPoint | null;
	publicInstEur: number | null;
	municipalEntPt: ScheduleSeriesPoint | null;
	municipalEntEur: number | null;
}

export interface ScheduleEnterpriseFootnote {
	target: "public_institutions_gt50" | "municipal_enterprises";
	text: string;
	years: readonly number[];
}

function formatFootnoteYears(years: readonly number[]): string {
	const sorted = [...new Set(years)].sort((a, b) => a - b);
	if (sorted.length === 0) return "";
	const spans: string[] = [];
	let start = sorted[0];
	let end = sorted[0];
	for (let i = 1; i < sorted.length; i += 1) {
		if (sorted[i] === end + 1) {
			end = sorted[i];
		} else {
			spans.push(start === end ? `${start}` : `${start}–${end}`);
			start = end = sorted[i];
		}
	}
	spans.push(start === end ? `${start}` : `${start}–${end}`);
	return spans.join(", ");
}

export interface RawScheduleBreak {
	year: number;
	kind: string;
	note: string;
	noteEn: string;
}

export interface ExtractedScheduleDebt {
	firstAuditedYear: number;
	lastAuditedYear: number;
	firstPlannedYear: number | null;
	lastPlannedYear: number | null;
	years: readonly ScheduleDebtYearRecord[];
	/** Enterprise figures printed for years before `firstAuditedYear` (M1). */
	preAuditedEnterprises: readonly ScheduleDebtEnterpriseRecord[];
	/** Documented breaks and `definition_change` markers on `core_loans` / `cash_loans` (M2). */
	rawScheduleBreaks: readonly RawScheduleBreak[];
	hasPublicInst: boolean;
	hasMunicipalEnt: boolean;
	hasPublicInstFootnote: boolean;
	hasMunicipalEntFootnote: boolean;
	publicInstPrintedLabel: string | null;
	municipalEntPrintedLabel: string | null;
	coreLoansPrintedLabel: string | null;
	cashLoansPrintedLabel: string | null;
	enterpriseFootnotes: readonly string[];
	enterpriseFootnoteEntries: readonly ScheduleEnterpriseFootnote[];
}

function collectRawSeriesBreaks(seriesList: readonly (ScheduleSeries | null)[]): RawScheduleBreak[] {
	const out: RawScheduleBreak[] = [];
	const seen = new Set<string>();
	for (const ser of seriesList) {
		if (!ser) continue;
		for (const brk of ser.breaks ?? []) {
			if (brk.fiscal_year === null) continue;
			const note = brk.note.trim();
			const noteEn = brk.note_en.trim();
			if (!note && !noteEn) continue;
			const key = `${brk.fiscal_year}:${brk.kind}:${note}`;
			if (seen.has(key)) continue;
			seen.add(key);
			out.push({ year: brk.fiscal_year, kind: brk.kind, note, noteEn });
		}
		for (const pt of ser.points) {
			if (pt.fiscal_year === null || !pt.definition_change) continue;
			const note = pt.definition_change.note.trim();
			const noteEn = pt.definition_change.note_en.trim();
			if (!note && !noteEn) continue;
			const key = `${pt.fiscal_year}:${pt.definition_change.kind}:${note}`;
			if (seen.has(key)) continue;
			seen.add(key);
			out.push({ year: pt.fiscal_year, kind: pt.definition_change.kind, note, noteEn });
		}
	}
	return out.sort((a, b) => a.year - b.year);
}

/** Extract audited and planned core-budget debt rows and separated enterprise rows from `total_debt_nr17`. */
export function extractScheduleDebtData(
	schedules: StatutorySchedules | null | undefined,
): ExtractedScheduleDebt | null {
	const sched = findSchedule(schedules, "total_debt_nr17");
	if (!sched) return null;

	const coreSeries = findSeries(sched, "core_loans", "stock_at_date");
	const cashSeries = findSeries(sched, "cash_loans", "stock_at_date");
	const pubInstSeries = findSeries(sched, "public_institutions_gt50", "stock_at_date");
	const munEntSeries = findSeries(sched, "municipal_enterprises", "stock_at_date");

	const coreMap = pointsByFiscalYear(coreSeries);
	const cashMap = pointsByFiscalYear(cashSeries);
	const pubInstMap = pointsByFiscalYear(pubInstSeries);
	const munEntMap = pointsByFiscalYear(munEntSeries);

	// "Audited" is strictly a point's status ("actual"). No year is hardcoded.
	const auditedYears: number[] = [];
	for (const [yr, pt] of coreMap) {
		if (pt.status === "actual" && isUsablePoint(pt)) auditedYears.push(yr);
	}
	for (const [yr, pt] of cashMap) {
		if (pt.status === "actual" && isUsablePoint(pt)) auditedYears.push(yr);
	}
	if (auditedYears.length === 0) return null;

	const firstAuditedYear = Math.min(...auditedYears);
	const lastAuditedYear = Math.max(...auditedYears);

	const allYearsSet = new Set<number>();
	for (const map of [coreMap, cashMap, pubInstMap, munEntMap]) {
		for (const yr of map.keys()) {
			if (yr >= firstAuditedYear) allYearsSet.add(yr);
		}
	}
	const sortedYears = [...allYearsSet].sort((a, b) => a - b);

	const preAuditedYearsSet = new Set<number>();
	for (const map of [pubInstMap, munEntMap]) {
		for (const yr of map.keys()) {
			if (yr < firstAuditedYear) preAuditedYearsSet.add(yr);
		}
	}
	const sortedPreAuditedYears = [...preAuditedYearsSet].sort((a, b) => a - b);

	const years: ScheduleDebtYearRecord[] = [];
	const preAuditedEnterprises: ScheduleDebtEnterpriseRecord[] = [];
	const footnoteSeen = new Set<string>();
	const footnoteEntryMap = new Map<
		string,
		{ target: "public_institutions_gt50" | "municipal_enterprises"; text: string; years: Set<number> }
	>();
	const enterpriseFootnotes: string[] = [];
	let hasPublicInstFootnote = false;
	let hasMunicipalEntFootnote = false;

	const collectFootnote = (
		raw: string | null | undefined,
		target: "public_institutions_gt50" | "municipal_enterprises",
		year: number,
	) => {
		if (!raw?.trim()) return;
		const norm = normalizeFootnoteText(raw);
		if (!norm) return;
		if (target === "public_institutions_gt50") hasPublicInstFootnote = true;
		else hasMunicipalEntFootnote = true;
		const entryKey = `${target}:${norm}`;
		const existing = footnoteEntryMap.get(entryKey);
		if (existing) {
			existing.years.add(year);
		} else {
			footnoteEntryMap.set(entryKey, { target, text: norm, years: new Set([year]) });
		}
		if (footnoteSeen.has(norm)) return;
		footnoteSeen.add(norm);
		enterpriseFootnotes.push(norm);
	};

	for (const yr of sortedPreAuditedYears) {
		const pubPt = pubInstMap.get(yr) ?? null;
		const munPt = munEntMap.get(yr) ?? null;
		const publicInstEur = isUsablePoint(pubPt) ? pubPt.amount_eur : null;
		const municipalEntEur = isUsablePoint(munPt) ? munPt.amount_eur : null;
		collectFootnote(munPt?.footnote, "municipal_enterprises", yr);
		collectFootnote(pubPt?.footnote, "public_institutions_gt50", yr);
		if (
			publicInstEur !== null ||
			municipalEntEur !== null ||
			pubPt?.status === "withdrawn" ||
			munPt?.status === "withdrawn"
		) {
			preAuditedEnterprises.push({
				year: yr,
				publicInstPt: pubPt,
				publicInstEur,
				municipalEntPt: munPt,
				municipalEntEur,
			});
		}
	}

	for (const yr of sortedYears) {
		const isPlanned = yr > lastAuditedYear;
		const corePt = coreMap.get(yr) ?? null;
		const cashPt = cashMap.get(yr) ?? null;
		const pubPt = pubInstMap.get(yr) ?? null;
		const munPt = munEntMap.get(yr) ?? null;

		const coreValid = isUsablePoint(corePt ?? undefined) && (isPlanned || corePt?.status === "actual");
		const cashValid = isUsablePoint(cashPt ?? undefined) && (isPlanned || cashPt?.status === "actual");

		const coreLoansEur = coreValid && corePt ? corePt.amount_eur : null;
		const cashLoansEur = cashValid && cashPt ? cashPt.amount_eur : null;
		const coreSumEur = coreValid && cashValid ? sumCoreBudgetDebt(corePt, cashPt) : null;

		const publicInstEur = isUsablePoint(pubPt) ? pubPt.amount_eur : null;
		const municipalEntEur = isUsablePoint(munPt) ? munPt.amount_eur : null;

		collectFootnote(munPt?.footnote, "municipal_enterprises", yr);
		collectFootnote(pubPt?.footnote, "public_institutions_gt50", yr);

		if (
			coreLoansEur !== null ||
			cashLoansEur !== null ||
			publicInstEur !== null ||
			municipalEntEur !== null ||
			munPt?.status === "withdrawn"
		) {
			years.push({
				year: yr,
				kind: isPlanned ? "planned" : "audited",
				coreLoansPt: coreValid ? corePt : null,
				cashLoansPt: cashValid ? cashPt : null,
				coreLoansEur,
				cashLoansEur,
				coreSumEur,
				publicInstPt: pubPt,
				publicInstEur,
				municipalEntPt: munPt,
				municipalEntEur,
			});
		}
	}

	const enterpriseFootnoteEntries: ScheduleEnterpriseFootnote[] = [...footnoteEntryMap.values()].map((e) => ({
		target: e.target,
		text: e.text,
		years: [...e.years].sort((a, b) => a - b),
	}));

	const plannedYears = years.filter((r) => r.kind === "planned" && r.coreSumEur !== null).map((r) => r.year);
	const rawScheduleBreaks = collectRawSeriesBreaks([coreSeries, cashSeries]);
	return {
		firstAuditedYear,
		lastAuditedYear,
		firstPlannedYear: plannedYears.length > 0 ? Math.min(...plannedYears) : null,
		lastPlannedYear: plannedYears.length > 0 ? Math.max(...plannedYears) : null,
		years,
		preAuditedEnterprises,
		rawScheduleBreaks,
		hasPublicInst:
			years.some((r) => r.publicInstEur !== null) || preAuditedEnterprises.some((r) => r.publicInstEur !== null),
		hasMunicipalEnt:
			years.some((r) => r.municipalEntEur !== null || r.municipalEntPt?.status === "withdrawn") ||
			preAuditedEnterprises.some((r) => r.municipalEntEur !== null || r.municipalEntPt?.status === "withdrawn"),
		hasPublicInstFootnote,
		hasMunicipalEntFootnote,
		publicInstPrintedLabel: pubInstSeries?.printed_label ?? null,
		municipalEntPrintedLabel: munEntSeries?.printed_label ?? null,
		coreLoansPrintedLabel: coreSeries?.printed_label ?? null,
		cashLoansPrintedLabel: cashSeries?.printed_label ?? null,
		enterpriseFootnotes,
		enterpriseFootnoteEntries,
	};
}

/** Format enterprise footnotes with prefix, target column name, and exact year span (L8, F1). */
export function formatEnterpriseFootnotes(
	extracted: ExtractedScheduleDebt,
	locale: Locale,
	includedYears?: ReadonlySet<number>,
): string[] {
	if (extracted.enterpriseFootnoteEntries.length === 0) return [];
	const dc = copy[locale].schedules.debt;
	const pubLabel = resolveScheduleRowLabel("public_institutions_gt50", extracted.publicInstPrintedLabel, locale).label;
	const munLabel = resolveScheduleRowLabel("municipal_enterprises", extracted.municipalEntPrintedLabel, locale).label;
	const out: string[] = [];
	for (const entry of extracted.enterpriseFootnoteEntries) {
		const matchedYears = includedYears ? entry.years.filter((yr) => includedYears.has(yr)) : entry.years;
		if (matchedYears.length === 0) continue;
		const column = entry.target === "public_institutions_gt50" ? pubLabel : munLabel;
		const yearsText = formatFootnoteYears(matchedYears);
		out.push(
			yearsText
				? fill(dc.enterpriseFootnoteWithColumnAndYears, { column, years: yearsText, note: entry.text })
				: fill(dc.enterpriseFootnoteWithColumn, { column, note: entry.text }),
		);
	}
	return out;
}

export interface CoreDebtPerResidentMatch {
	roundedEur: number;
	formatted: string;
	exact: string;
}

export interface CoreDebtSummary {
	auditedYear: number;
	auditedCoreLoansEur: number;
	auditedCashLoansEur: number;
	auditedTotalEur: number;
	auditedShort: string;
	auditedExact: string;
	perResident: CoreDebtPerResidentMatch | null;
	plannedYear: number | null;
	plannedCoreLoansEur: number | null;
	plannedCashLoansEur: number | null;
	plannedTotalEur: number | null;
	plannedShort: string | null;
	plannedExact: string | null;
	plannedCashShort: string | null;
	plannedCashExact: string | null;
	/** Plain-language sentence for `#schulden` (Req 2) and compact assistant briefs (Req 8). */
	sentence: string;
	/** Compact headline figure for `/fragen/` Q2 (Req 8), derived from the same fields. */
	questionFigure: string;
	questionFigureTitle: string;
	/** Concise 1–2 sentence body (< 20 words each) for `/fragen/` Q2 (Req 8), from the same fields. */
	questionBody: string;
}

/**
 * Single shared summary function for Requirement 2 (`#schulden`), Requirement 8
 * (`/fragen/` Q2 and compact assistant briefs). Never performs a second
 * calculation elsewhere.
 */
export function buildCoreDebtSummary(
	schedules: StatutorySchedules | null | undefined,
	locale: Locale,
	municipality: string,
): CoreDebtSummary | null {
	const extracted = extractScheduleDebtData(schedules);
	if (!extracted) return null;

	const auditedRowsWithSum = extracted.years.filter(
		(r) => r.kind === "audited" && r.coreSumEur !== null && r.coreLoansEur !== null && r.cashLoansEur !== null,
	);
	const newestAudited = auditedRowsWithSum[auditedRowsWithSum.length - 1] ?? null;
	if (
		!newestAudited ||
		newestAudited.coreSumEur === null ||
		newestAudited.coreLoansEur === null ||
		newestAudited.cashLoansEur === null
	) {
		return null;
	}

	// Same-scope per-resident check: only use `debt_per_resident` when the API
	// provides an audited figure for the exact same core-budget scope
	// (`investment_loans` matches `core_loans + cash_loans` iff `cash_loans === 0`
	// and `debt_eur` agrees within 1 EUR). Never use `total_debt_i` (includes enterprises)
	// and never compute per-resident in the portal.
	let perResident: CoreDebtPerResidentMatch | null = null;
	const invPerResSeries = schedules?.debt_per_resident?.series?.find((s) => s.key === "investment_loans") ?? null;
	const perResPt =
		invPerResSeries?.points.find((p) => p.fiscal_year === newestAudited.year && p.status === "actual") ?? null;
	if (perResPt && newestAudited.cashLoansEur === 0 && Math.abs(perResPt.debt_eur - newestAudited.coreSumEur) <= 1) {
		perResident = {
			roundedEur: perResPt.debt_per_resident_eur,
			formatted: formatEuroExact(perResPt.debt_per_resident_eur, locale),
			exact: formatStatValue(Number(perResPt.debt_per_resident_exact), "EUR_per_resident", locale).exact,
		};
	}

	// L5: check the actual last planned year; if it lacks a core part (`coreSumEur === null`),
	// omit the plan half rather than silently naming an earlier year as the end of the plan.
	// M2: never compare audited and planned figures across a documented break between them.
	const allPlannedRows = extracted.years.filter(
		(r) => r.kind === "planned" && (r.coreLoansEur !== null || r.cashLoansEur !== null),
	);
	const finalPlannedRow = allPlannedRows[allPlannedRows.length - 1] ?? null;
	const hasCrossingBreak =
		finalPlannedRow !== null &&
		extracted.rawScheduleBreaks.some((b) => b.year > newestAudited.year && b.year <= finalPlannedRow.year);
	const lastPlanned =
		finalPlannedRow !== null &&
		!hasCrossingBreak &&
		finalPlannedRow.coreSumEur !== null &&
		finalPlannedRow.coreLoansEur !== null &&
		finalPlannedRow.cashLoansEur !== null
			? finalPlannedRow
			: null;

	const auditedShort = formatEuroShort(newestAudited.coreSumEur, locale);
	const auditedExact = formatEuroExact(newestAudited.coreSumEur, locale);
	const plannedTotalEur = lastPlanned?.coreSumEur ?? null;
	const plannedCashLoansEur = lastPlanned?.cashLoansEur ?? null;
	const plannedShort = plannedTotalEur !== null ? formatEuroShort(plannedTotalEur, locale) : null;
	const plannedExact = plannedTotalEur !== null ? formatEuroExact(plannedTotalEur, locale) : null;
	const plannedCashShort = plannedCashLoansEur !== null ? formatEuroShort(plannedCashLoansEur, locale) : null;
	const plannedCashExact = plannedCashLoansEur !== null ? formatEuroExact(plannedCashLoansEur, locale) : null;

	const dc = copy[locale].schedules.debt;
	const vars = {
		municipality,
		auditedYear: newestAudited.year,
		auditedAmount: auditedShort,
		perResidentAmount: perResident?.formatted ?? "",
		plannedYear: lastPlanned?.year ?? "",
		plannedAmount: plannedShort ?? "",
		plannedCashAmount: plannedCashShort ?? "",
	};
	const exactVars = {
		...vars,
		auditedAmount: auditedExact,
		perResidentAmount: perResident?.exact ?? "",
		plannedAmount: plannedExact ?? "",
		plannedCashAmount: plannedCashExact ?? "",
	};

	let sentence: string;
	let questionFigure: string;
	let questionFigureTitle: string;
	let questionBody: string;

	if (lastPlanned && plannedTotalEur !== null && plannedCashLoansEur !== null) {
		const hasCash = plannedCashLoansEur > 0;
		sentence = perResident
			? fill(hasCash ? dc.sentenceAuditedPerResPlannedCash : dc.sentenceAuditedPerResPlannedNoCash, vars)
			: fill(hasCash ? dc.sentenceAuditedNoPerResPlannedCash : dc.sentenceAuditedNoPerResPlannedNoCash, vars);
		questionFigure = fill(
			perResident ? dc.questionFigureAuditedPerResPlanned : dc.questionFigureAuditedNoPerResPlanned,
			vars,
		);
		questionFigureTitle = fill(
			perResident ? dc.questionFigureAuditedPerResPlanned : dc.questionFigureAuditedNoPerResPlanned,
			exactVars,
		);
		questionBody = fill(hasCash ? dc.questionBodyPlannedCash : dc.questionBodyPlannedNoCash, vars);
	} else {
		sentence = fill(perResident ? dc.sentenceAuditedPerResOnly : dc.sentenceAuditedOnly, vars);
		questionFigure = fill(perResident ? dc.questionFigureAuditedPerResOnly : dc.questionFigureAuditedOnly, vars);
		questionFigureTitle = fill(
			perResident ? dc.questionFigureAuditedPerResOnly : dc.questionFigureAuditedOnly,
			exactVars,
		);
		questionBody = dc.questionBodyAuditedOnly;
	}

	return {
		auditedYear: newestAudited.year,
		auditedCoreLoansEur: newestAudited.coreLoansEur,
		auditedCashLoansEur: newestAudited.cashLoansEur,
		auditedTotalEur: newestAudited.coreSumEur,
		auditedShort,
		auditedExact,
		perResident,
		plannedYear: lastPlanned?.year ?? null,
		plannedCoreLoansEur: lastPlanned?.coreLoansEur ?? null,
		plannedCashLoansEur,
		plannedTotalEur,
		plannedShort,
		plannedExact,
		plannedCashShort,
		plannedCashExact,
		sentence,
		questionFigure,
		questionFigureTitle,
		questionBody,
	};
}

/**
 * Build the investment-loan maturity breakdown for the newest audited annual
 * accounts (`liabilities_maturity`, `investment_loans`: <1y, 1–5y, >5y).
 * Uses the known whole-diff notice pattern when the API's `printed_sum` check
 * reports a discrepancy between printed parts and printed sum; never invents values.
 */
export function prepareDebtMaturityModel(
	schedules: StatutorySchedules | null | undefined,
	documents: readonly Document[],
	locale: Locale,
): DebtMaturityModel | null {
	const sched = findSchedule(schedules, "liabilities_maturity");
	if (!sched) return null;

	const closingMap = pointsByFiscalYear(findSeries(sched, "investment_loans", "closing_stock"));
	const lt1Map = pointsByFiscalYear(findSeries(sched, "investment_loans", "maturity_lt_1y"));
	const y15Map = pointsByFiscalYear(findSeries(sched, "investment_loans", "maturity_1_5y"));
	const gt5Map = pointsByFiscalYear(findSeries(sched, "investment_loans", "maturity_gt_5y"));

	const candidateYears = [...closingMap.keys()]
		.filter((yr) => {
			const c = closingMap.get(yr);
			const a = lt1Map.get(yr);
			const b = y15Map.get(yr);
			const d = gt5Map.get(yr);
			return isUsablePoint(c) && c.status === "actual" && isUsablePoint(a) && isUsablePoint(b) && isUsablePoint(d);
		})
		.sort((a, b) => b - a);

	const year = candidateYears[0];
	if (year === undefined) return null;

	const closingPt = closingMap.get(year);
	const lt1Pt = lt1Map.get(year);
	const y15Pt = y15Map.get(year);
	const gt5Pt = gt5Map.get(year);
	if (!isUsablePoint(closingPt) || !isUsablePoint(lt1Pt) || !isUsablePoint(y15Pt) || !isUsablePoint(gt5Pt)) {
		return null;
	}

	const totalEur = closingPt.amount_eur;
	const lt1Eur = lt1Pt.amount_eur;
	const y15Eur = y15Pt.amount_eur;
	const gt5Eur = gt5Pt.amount_eur;

	// Read printed-sum discrepancy strictly from the API's `schedules.checks`
	// for the exact `investment_loans` horizontal maturity row (never sub-rows
	// like `investment_loans_private` or vertical sub-row checks).
	const matchesExactRowHorizontalSum = (subject: string, rowKey: string): boolean => {
		const parts = subject.split(":");
		return parts[0] === "horizontal_sum" && parts[1] === rowKey;
	};
	const failedChecks = (schedules?.checks ?? []).filter(
		(chk) =>
			chk.schedule === "liabilities_maturity" &&
			chk.check_kind === "printed_sum" &&
			chk.status === "failed" &&
			chk.fiscal_year === year &&
			matchesExactRowHorizontalSum(chk.subject, "investment_loans"),
	);

	const dc = copy[locale].schedules.debt;
	const cCopy = copy[locale].corrections;
	let diffDisclosure: FoldableCorrectionDisclosure | null = null;
	const hasHorizontalFailed = failedChecks.some((chk) => chk.subject.startsWith("horizontal_sum:"));

	if (failedChecks.length > 0) {
		const firstChk = failedChecks[0];
		const doc = documents.find((d) => d.sha256 === (firstChk.document_sha256 ?? closingPt.document_sha256));
		const pageNum = firstChk.page ?? closingPt.page ?? 0;
		const plainNotes = failedChecks.map((chk) => {
			const msg = (locale === "en" ? chk.note_en : chk.note) ?? chk.note ?? chk.note_en ?? "";
			return msg.trim();
		});
		const intro = fill(dc.maturityDiffIntro, { year, page: pageNum });
		diffDisclosure = {
			placement: "below",
			isWholeDiff: true,
			summary: fill(dc.maturityDiffSummary, { year }),
			groups: [],
			plainNotes: [intro, ...plainNotes.filter(Boolean)],
			dataLinks: doc
				? [
						{
							href: dataDocumentRoute(locale, doc.sha256),
							label: copy[locale].source.dataLinkLabel,
							ariaLabel: `${copy[locale].source.dataLinkLabel} (${doc.title})`,
						},
					]
				: [
						{
							href: dataDocumentsRoute(locale),
							label: copy[locale].source.dataLinkLabel,
							ariaLabel: copy[locale].source.dataLinkLabel,
						},
					],
			tableHeaders: {
				row: cCopy.tableColRow,
				printed: cCopy.tableColPrinted,
				shown: cCopy.tableColShown,
				page: cCopy.tableColPage,
			},
			tableAriaLabel: dc.maturityDiffTableLabel,
			affectedUnitsPrefix: cCopy.affectedUnitsPrefix,
		};
	}

	const denom = !hasHorizontalFailed && totalEur > 0 ? totalEur : null;
	const makeBucket = (key: DebtMaturityBucket["key"], label: string, amountEur: number): DebtMaturityBucket => {
		const share = denom !== null ? Math.max(0, amountEur / denom) : null;
		return {
			key,
			label,
			amountEur,
			amountShort: formatEuroShort(amountEur, locale),
			amountExact: formatEuroExact(amountEur, locale),
			share,
			shareLabel: share !== null ? formatPartShare(share, locale) : null,
		};
	};

	const buckets: DebtMaturityBucket[] = [
		makeBucket("lt_1y", dc.maturityLt1y, lt1Eur),
		makeBucket("1_5y", dc.maturity1to5y, y15Eur),
		makeBucket("gt_5y", dc.maturityGt5y, gt5Eur),
	];

	const totalShort = formatEuroShort(totalEur, locale);
	const totalExact = formatEuroExact(totalEur, locale);
	const barLead = fill(dc.maturityBarLead, { year, total: totalShort });
	const sentence = fill(dc.maturitySentence, {
		year,
		total: totalShort,
		lt1y: buckets[0].amountShort,
		y1to5: buckets[1].amountShort,
		gt5y: buckets[2].amountShort,
	});
	const barAriaLabel = fill(dc.maturityBarAria, {
		year,
		total: totalShort,
		lt1y: buckets[0].amountShort,
		y1to5: buckets[1].amountShort,
		gt5y: buckets[2].amountShort,
	});

	const docLabel = formatScheduleDocLabel(closingPt, locale);
	const sourceLabel =
		closingPt.page !== null
			? `${docLabel}, ${fill(copy[locale].source.pagesSingle, { page: closingPt.page })}`
			: docLabel;

	return {
		fiscalYear: year,
		heading: dc.maturityHeading,
		sentence,
		barLead,
		totalEur,
		totalShort,
		totalExact,
		barAriaLabel,
		buckets,
		diffDisclosure,
		sourceLabel,
		sourceHref: dataDocumentRoute(locale, closingPt.document_sha256),
	};
}

/**
 * Build the new `#ruecklagen` ("Wie viel hat die Gemeinde zurückgelegt?")
 * section from `equity_reserves_5yr` and `reserves_provisions_nr4`
 * (`provisions_total`). Returns `null` when no equity data exists (no empty heading).
 */
export function prepareReservesSectionModel(
	schedules: StatutorySchedules | null | undefined,
	documents: readonly Document[],
	locale: Locale,
): ReservesHistorySection | null {
	const eqSched = findSchedule(schedules, "equity_reserves_5yr");
	if (!eqSched) return null;

	const eqTotalSeries = findSeries(eqSched, "equity_total", "stock_at_date");
	const eqTotalMap = pointsByFiscalYear(eqTotalSeries);
	const usableTotalYears = [...eqTotalMap.entries()]
		.filter(([, pt]) => isUsablePoint(pt))
		.map(([yr]) => yr)
		.sort((a, b) => a - b);
	if (usableTotalYears.length === 0) return null;

	// Standard component columns in fixed order, plus any custom municipality-named stock_at_date rows.
	const knownKeys = ["general_reserve", "result_reserve", "carried_forward_deficit", "annual_result"] as const;
	const extraSeries = eqSched.series.filter(
		(ser) =>
			ser.column_meaning === "stock_at_date" &&
			ser.row_key !== "equity_total" &&
			!(knownKeys as readonly string[]).includes(ser.row_key) &&
			ser.points.some((p) => isUsablePoint(p)),
	);

	const colSpecs: {
		key: string;
		series: ScheduleSeries | null;
		map: Map<number, ScheduleSeriesPoint>;
		isTotal?: boolean;
	}[] = [];
	for (const k of knownKeys) {
		const ser = findSeries(eqSched, k, "stock_at_date");
		if (ser?.points.some((p) => isUsablePoint(p))) {
			colSpecs.push({ key: k, series: ser, map: pointsByFiscalYear(ser) });
		}
	}
	for (const ser of extraSeries) {
		colSpecs.push({ key: ser.row_key, series: ser, map: pointsByFiscalYear(ser) });
	}
	colSpecs.push({ key: "equity_total", series: eqTotalSeries, map: eqTotalMap, isTotal: true });

	const columns: ReservesTableColumn[] = colSpecs.map((spec) => {
		const resolved = resolveScheduleRowLabel(spec.key, spec.series?.printed_label, locale);
		return {
			key: spec.key,
			label: resolved.label,
			...(resolved.lang ? { labelLang: resolved.lang } : {}),
			...(spec.isTotal ? { isTotal: true } : {}),
		};
	});

	const firstYear = usableTotalYears[0];
	const lastYear = usableTotalYears[usableTotalYears.length - 1];
	const yearsAsc: number[] = [];
	for (let y = firstYear; y <= lastYear; y++) yearsAsc.push(y);

	const rc = copy[locale].schedules.reserves;
	const fsCopy = copy[locale].financeStats;
	const dev = copy[locale].development;
	const firstPt = eqTotalMap.get(firstYear);
	const lastPt = eqTotalMap.get(lastYear);
	if (!isUsablePoint(firstPt) || !isUsablePoint(lastPt)) return null;

	// Extract API-documented breaks from `eqTotalSeries.breaks` and point `definition_change`.
	const eqBreakMap = new Map<number, DocumentedSeriesBreak>();
	for (const brk of eqTotalSeries?.breaks ?? []) {
		if (brk.fiscal_year === null || brk.fiscal_year <= firstYear || brk.fiscal_year > lastYear) continue;
		const text = (locale === "en" ? brk.note_en : brk.note).trim();
		if (!text || eqBreakMap.has(brk.fiscal_year)) continue;
		eqBreakMap.set(brk.fiscal_year, {
			year: brk.fiscal_year,
			kind: brk.kind,
			label: dev.breakShortLabel,
			text,
		});
	}
	for (const pt of eqTotalSeries?.points ?? []) {
		if (pt.fiscal_year === null || !pt.definition_change) continue;
		if (pt.fiscal_year <= firstYear || pt.fiscal_year > lastYear) continue;
		const text = (locale === "en" ? pt.definition_change.note_en : pt.definition_change.note).trim();
		if (!text || eqBreakMap.has(pt.fiscal_year)) continue;
		eqBreakMap.set(pt.fiscal_year, {
			year: pt.fiscal_year,
			kind: pt.definition_change.kind,
			label: dev.breakShortLabel,
			text,
		});
	}
	const eqBreaks = [...eqBreakMap.values()].sort((a, b) => a.year - b.year);
	const eqBreakYears = eqBreaks.map((b) => b.year);
	const lastBreakYear = eqBreakYears.length > 0 ? eqBreakYears[eqBreakYears.length - 1] : null;

	// Never compare across a documented break, and never label non-actual equity as annual accounts.
	const isAuditedEqPt = (pt: ScheduleSeriesPoint): boolean =>
		pt.status === "actual" && pt.source_kind === "annual_accounts";
	const isLastAudited = isAuditedEqPt(lastPt);
	const lastShort = formatEuroShort(lastPt.amount_eur, locale);
	const lastDocLabel = formatScheduleDocLabel(lastPt, locale);
	const unbrokenYears =
		lastBreakYear !== null ? usableTotalYears.filter((yr) => yr >= lastBreakYear) : usableTotalYears;
	const compareFromYear = unbrokenYears[0] ?? lastYear;
	const compareFromPt = eqTotalMap.get(compareFromYear);
	const canCompare =
		isLastAudited && compareFromYear < lastYear && isUsablePoint(compareFromPt) && isAuditedEqPt(compareFromPt);

	const answerSentence = canCompare
		? fill(rc.answerSpan, {
				toYear: lastYear,
				toAmount: lastShort,
				fromYear: compareFromYear,
				fromAmount: formatEuroShort(compareFromPt.amount_eur, locale),
			})
		: isLastAudited
			? fill(rc.answerSingle, { year: lastYear, amount: lastShort })
			: fill(rc.answerSinglePlanned, { year: lastYear, doc: lastDocLabel, amount: lastShort });

	const eqVals = usableTotalYears
		.map((y) => eqTotalMap.get(y)?.amount_eur)
		.filter((v): v is number => typeof v === "number");
	const eqLabel = resolveScheduleRowLabel("equity_total", eqTotalSeries?.printed_label, locale).label;

	// L7: when audited and planned equity appear in one series, split them into a solid audited
	// series and a separate dashed plan series so planned points are never drawn as audited accounts.
	const auditedEqYears = usableTotalYears.filter((y) => {
		const pt = eqTotalMap.get(y);
		return pt !== undefined && isAuditedEqPt(pt);
	});
	const plannedEqYears = usableTotalYears.filter((y) => {
		const pt = eqTotalMap.get(y);
		return pt !== undefined && !isAuditedEqPt(pt);
	});
	const hasAuditedEq = auditedEqYears.length > 0;
	const hasPlannedEq = plannedEqYears.length > 0;
	const allGapYears = yearsAsc.filter((y) => !isUsablePoint(eqTotalMap.get(y)));
	const panelSeries: HistorySeries[] = [];

	if (hasAuditedEq) {
		panelSeries.push({
			id: hasPlannedEq ? "equity_total_audited" : "equity_total",
			label: hasPlannedEq ? dev.accountsLegend : eqLabel,
			unitLabel: fsCopy.units.EUR,
			colorSlot: "neutral",
			colorShade: shadeForRank(0),
			lineStyle: "solid",
			markerShape: "circle",
			seriesKind: "accounts",
			connectLine: true,
			breakYears: eqBreakYears,
			gapYears: allGapYears,
			points: yearsAsc.map((year) => {
				const pt = eqTotalMap.get(year);
				if (isUsablePoint(pt) && isAuditedEqPt(pt)) {
					const fmt = formatStatValue(pt.amount_eur, "EUR", locale, { shortEur: true });
					return {
						year,
						value: pt.amount_eur,
						display: fmt.display,
						exact: fmt.exact,
						markAlt: `${eqLabel}, ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
					};
				}
				const isGap = !isUsablePoint(pt);
				return {
					year,
					value: null,
					display: null,
					exact: null,
					...(isGap ? { isGap: true } : {}),
					markAlt: isGap
						? `${eqLabel}, ${fill(copy[locale].development.missingYearAlt, { year })}`
						: `${eqLabel}, ${fill(fsCopy.slotMissingAlt, { year })}`,
				};
			}),
		});
	}

	if (hasPlannedEq) {
		panelSeries.push({
			id: hasAuditedEq ? "equity_total_planned" : "equity_total",
			label: hasAuditedEq ? dev.planLegend : eqLabel,
			unitLabel: fsCopy.units.EUR,
			colorSlot: "neutral",
			colorShade: shadeForRank(0),
			lineStyle: "dashed",
			markerShape: "circle",
			seriesKind: "plan",
			connectLine: true,
			breakYears: eqBreakYears,
			gapYears: hasAuditedEq ? [] : allGapYears,
			points: yearsAsc.map((year) => {
				const pt = eqTotalMap.get(year);
				if (isUsablePoint(pt) && !isAuditedEqPt(pt)) {
					const fmt = formatStatValue(pt.amount_eur, "EUR", locale, { shortEur: true });
					return {
						year,
						value: pt.amount_eur,
						display: fmt.display,
						exact: fmt.exact,
						isPlan: true,
						markAlt: `${eqLabel}, ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
					};
				}
				const isGap = !hasAuditedEq && !isUsablePoint(pt);
				return {
					year,
					value: null,
					display: null,
					exact: null,
					...(isGap ? { isGap: true } : {}),
					markAlt: isGap
						? `${eqLabel}, ${fill(copy[locale].development.missingYearAlt, { year })}`
						: `${eqLabel}, ${fill(fsCopy.slotMissingAlt, { year })}`,
				};
			}),
		});
	}

	const chartAlt = canCompare
		? fill(rc.chartAlt, {
				firstYear: compareFromYear,
				lastYear,
				firstAmount: formatEuroShort(compareFromPt.amount_eur, locale),
				lastAmount: lastShort,
			})
		: isLastAudited
			? fill(rc.chartAltSingle, { year: lastYear, amount: lastShort })
			: fill(rc.chartAltSinglePlanned, { year: lastYear, doc: lastDocLabel, amount: lastShort });

	const tableRows: ReservesTableRow[] = yearsAsc.map((year) => ({
		year,
		cells: colSpecs.map((spec): HistoryCell => {
			const pt = spec.map.get(year);
			if (isUsablePoint(pt)) {
				return {
					state: "value",
					formatted: {
						display: formatEuroPlain(pt.amount_eur, locale),
						exact: formatEuroExact(pt.amount_eur, locale),
						unitLabel: fsCopy.units.EUR,
					},
				};
			}
			return { state: "not_collected" };
		}),
	}));

	const csvHeaders = [copy[locale].development.colYear, ...columns.map((c) => `${c.label} (${fsCopy.units.EUR})`)];
	const csvRows = yearsAsc.map((year) => [
		String(year),
		...colSpecs.map((spec) => {
			const pt = spec.map.get(year);
			return isUsablePoint(pt) ? String(pt.amount_eur) : "";
		}),
	]);

	// Sources: deduplicated by document SHA-256 across winning equity points + provisions point.
	const sourcesBySha = new Map<string, CashSourceItem>();
	const addPointSource = (pt: ScheduleSeriesPoint) => {
		if (!pt.document_sha256 || sourcesBySha.has(pt.document_sha256)) return;
		const doc = documents.find((d) => d.sha256 === pt.document_sha256);
		const label = doc ? formatScheduleDocLabel(pt, locale) : formatScheduleDocLabel(pt, locale);
		sourcesBySha.set(pt.document_sha256, {
			sha256: pt.document_sha256,
			label,
			href: dataDocumentRoute(locale, pt.document_sha256),
		});
	};
	for (const yr of usableTotalYears) {
		const pt = eqTotalMap.get(yr);
		if (pt) addPointSource(pt);
	}

	// Provisions sentence from `reserves_provisions_nr4` (`provisions_total` closing_stock).
	// Prefer audited annual-accounts figures; any non-actual or post-audited plan figure is worded as planned.
	let provisionsSentence: string | null = null;
	const provSched = findSchedule(schedules, "reserves_provisions_nr4");
	const provTotalMap = pointsByFiscalYear(findSeries(provSched, "provisions_total", "closing_stock"));
	const provPensionsMap = pointsByFiscalYear(findSeries(provSched, "provisions_pensions", "closing_stock"));
	const auditedEquityYears = usableTotalYears.filter((yr) => eqTotalMap.get(yr)?.status === "actual");
	const lastAuditedEqYear =
		auditedEquityYears.length > 0 ? auditedEquityYears[auditedEquityYears.length - 1] : Number.NEGATIVE_INFINITY;
	const usableProvEntries = [...provTotalMap.entries()].filter(([, pt]) => isUsablePoint(pt));
	const auditedProvYears = usableProvEntries
		.filter(([yr, pt]) => pt.status === "actual" && pt.source_kind === "annual_accounts" && yr <= lastAuditedEqYear)
		.map(([yr]) => yr)
		.sort((a, b) => b - a);
	const allProvYears = usableProvEntries.map(([yr]) => yr).sort((a, b) => b - a);
	const chosenProvYear = auditedProvYears[0] ?? allProvYears[0];
	if (chosenProvYear !== undefined) {
		const totalPt = provTotalMap.get(chosenProvYear);
		if (isUsablePoint(totalPt)) {
			addPointSource(totalPt);
			const isAuditedProv =
				totalPt.status === "actual" && totalPt.source_kind === "annual_accounts" && chosenProvYear <= lastAuditedEqYear;
			const pensionsPt = provPensionsMap.get(chosenProvYear);
			const pensionsAmt = isUsablePoint(pensionsPt) && pensionsPt.amount_eur > 0 ? pensionsPt.amount_eur : null;
			const docLabel = formatScheduleDocLabel(totalPt, locale);
			if (isAuditedProv) {
				provisionsSentence =
					pensionsAmt !== null
						? fill(rc.provisionsWithPensions, {
								year: chosenProvYear,
								totalAmount: formatEuroShort(totalPt.amount_eur, locale),
								pensionsAmount: formatEuroShort(pensionsAmt, locale),
							})
						: fill(rc.provisionsTotalOnly, {
								year: chosenProvYear,
								totalAmount: formatEuroShort(totalPt.amount_eur, locale),
							});
			} else {
				provisionsSentence =
					pensionsAmt !== null
						? fill(rc.provisionsPlannedWithPensions, {
								year: chosenProvYear,
								doc: docLabel,
								totalAmount: formatEuroShort(totalPt.amount_eur, locale),
								pensionsAmount: formatEuroShort(pensionsAmt, locale),
							})
						: fill(rc.provisionsPlannedTotalOnly, {
								year: chosenProvYear,
								doc: docLabel,
								totalAmount: formatEuroShort(totalPt.amount_eur, locale),
							});
			}
		}
	}

	const reservesTableCaption =
		hasAuditedEq && hasPlannedEq ? rc.tableCaptionMixed : hasPlannedEq ? rc.tableCaptionPlanned : rc.tableCaption;

	return {
		sectionId: "ruecklagen",
		heading: rc.heading,
		answerSentence,
		explainerSentence: rc.explainer,
		provisionsSentence,
		chart: {
			captionTitle: fill(rc.chartTitle, { firstYear, lastYear }),
			description: answerSentence,
			altSentence: chartAlt,
			years: yearsAsc,
			panels: [
				{
					id: "equity-eur",
					unitLabel: fsCopy.units.EUR,
					yTicks: buildEuroTicks(eqVals, locale),
					breaks: dedupBreakMarkers(eqBreaks, firstYear, lastYear),
					gapYears: allGapYears,
					series: panelSeries,
				},
			],
			breakNotes: eqBreaks,
			hasPlanMarkers: hasPlannedEq,
			hasAccountsSeries: hasAuditedEq,
			hasGapLabels: allGapYears.length > 0,
		},
		columns,
		tableTitle: rc.tableTitle,
		tableSummary: rc.tableSummary,
		tableRegionLabel: rc.tableRegionLabel,
		tableCaption: reservesTableCaption,
		tableRows,
		sources: [...sourcesBySha.values()],
		csvHref: buildCsvHref(csvHeaders, csvRows),
		csvFileName: reservesHistoryCsvFileName(locale),
		csvLabel: rc.csvLabel,
		csvMeta: rc.csvMeta,
	};
}

/**
 * Build the one-sentence third-party funds note for `#kasse` from
 * `third_party_funds_memo` (`third_party_closing`), or `null` when absent.
 */
export function prepareThirdPartyCashNote(
	schedules: StatutorySchedules | null | undefined,
	locale: Locale,
): string | null {
	const sched = findSchedule(schedules, "third_party_funds_memo");
	if (!sched) return null;
	const closingSeries = findSeries(sched, "third_party_closing", "closing_stock");
	if (!closingSeries) return null;

	const usable = closingSeries.points.filter((pt) => isUsablePoint(pt));
	if (usable.length === 0) return null;
	const audited = usable.filter((pt) => pt.status === "actual" && pt.source_kind === "annual_accounts");
	const isAudited = audited.length > 0;
	const pool = isAudited ? audited : usable;
	const newest = [...pool].sort((a, b) => b.fiscal_year - a.fiscal_year)[0];
	if (!newest || newest.amount_eur <= 0) return null;

	return fill(isAudited ? copy[locale].cash.thirdPartyNote : copy[locale].cash.thirdPartyNotePlanned, {
		year: newest.fiscal_year,
		amount: formatEuroShort(newest.amount_eur, locale),
	});
}

function dedupBreakMarkers(breaks: readonly ChartBreakMarker[], minYear: number, maxYear: number): ChartBreakMarker[] {
	const byYear = new Map<number, ChartBreakMarker>();
	for (const b of [...breaks].sort((a, b) => a.year - b.year)) {
		if (b.year <= minYear || b.year > maxYear) continue;
		if (!byYear.has(b.year)) {
			byYear.set(b.year, { year: b.year, label: b.label, kind: b.kind });
		}
	}
	return [...byYear.values()].sort((a, b) => a.year - b.year);
}

/**
 * Build the schedule-backed `#schulden` section (`DebtHistorySection`), joining
 * official finance statistics up to `firstAuditedYear - 1` (with a marked
 * source-change break) to audited schedule core debt (`core_loans` +
 * `cash_loans`) and planned schedule core debt up to the last planned year.
 * Returns `null` when `schedules` carries no audited core-budget debt.
 */
export function prepareScheduleDebtSection(params: {
	schedules: StatutorySchedules | null | undefined;
	financeStats?: FinanceStats | null;
	debtTotalSeries?: FinanceIndicatorSeries | null;
	documents?: readonly Document[];
	municipality: string;
	yearsAsc: readonly number[];
	locale: Locale;
}): DebtHistorySection | null {
	const {
		schedules,
		financeStats = null,
		debtTotalSeries = null,
		documents = [],
		municipality,
		yearsAsc,
		locale,
	} = params;
	const extracted = extractScheduleDebtData(schedules);
	if (!extracted) return null;
	const summary = buildCoreDebtSummary(schedules, locale, municipality);
	if (!summary) return null;

	const t = copy[locale];
	const dev = t.development;
	const fsCopy = t.financeStats;
	const dc = t.schedules.debt;

	// 1. Official statistics segment strictly before `firstAuditedYear`.
	const statPtMap = new Map<number, FiscalYearValue>();
	if (debtTotalSeries) {
		for (const pt of debtTotalSeries.values) {
			if (pt.fiscal_year < extracted.firstAuditedYear) {
				statPtMap.set(pt.fiscal_year, pt);
			}
		}
	}
	const statYears = [...statPtMap.keys()].sort((a, b) => a - b);
	const hasStatSegment = statYears.length > 0;
	const statFirstYear = hasStatSegment ? statYears[0] : null;
	const statLastYear = hasStatSegment ? statYears[statYears.length - 1] : null;

	const statGaps = (debtTotalSeries?.summary?.gap_years ?? []).filter(
		(yr) => statFirstYear !== null && yr >= statFirstYear && yr < extracted.firstAuditedYear,
	);
	const statBreaks = extractSeriesBreaks(debtTotalSeries ?? null, locale).filter(
		(b) => statFirstYear !== null && b.year > statFirstYear && b.year < extracted.firstAuditedYear,
	);

	const preEntByYear = new Map(extracted.preAuditedEnterprises.map((r) => [r.year, r]));
	const preEntFirstYear = extracted.preAuditedEnterprises.length > 0 ? extracted.preAuditedEnterprises[0].year : null;
	const plottedAuditedRows = extracted.years.filter((r) => r.kind === "audited" && r.coreSumEur !== null);
	const firstPlottedAuditedYear = plottedAuditedRows[0]?.year ?? extracted.firstAuditedYear;
	const plottedPlannedRows = extracted.years.filter((r) => r.kind === "planned" && r.coreSumEur !== null);
	const firstPlottedPlanned = plottedPlannedRows[0] ?? null;
	const lastPlottedPlanned = plottedPlannedRows[plottedPlannedRows.length - 1] ?? null;

	const tableFirstYear = Math.min(
		statFirstYear ?? extracted.firstAuditedYear,
		preEntFirstYear ?? extracted.firstAuditedYear,
	);
	const chartFirstYear = statFirstYear ?? firstPlottedAuditedYear;
	const chartLastYear = lastPlottedPlanned?.year ?? extracted.lastAuditedYear;
	const tableLastYear = Math.max(chartLastYear, ...extracted.years.map((r) => r.year));

	// 2. Source-change break at `firstAuditedYear` + API-documented schedule breaks / definition changes (M2).
	const sourceChangeBreaks: DocumentedSeriesBreak[] =
		hasStatSegment && statLastYear !== null
			? [
					{
						year: extracted.firstAuditedYear,
						kind: "source",
						label: dev.breakShortLabel,
						text: fill(dc.sourceBreakNote, {
							statLastYear,
							firstAuditedYear: extracted.firstAuditedYear,
						}),
					},
				]
			: [];

	const scheduleBreaks: DocumentedSeriesBreak[] = extracted.rawScheduleBreaks
		.filter((b) => b.year >= extracted.firstAuditedYear && b.year > chartFirstYear && b.year <= chartLastYear)
		.map((b) => ({
			year: b.year,
			kind: b.kind,
			label: dev.breakShortLabel,
			text: (locale === "en" ? b.noteEn || b.note : b.note || b.noteEn).trim(),
		}))
		.filter((b) => b.text.length > 0);
	const scheduleBreakYears = [...new Set(scheduleBreaks.map((b) => b.year))];

	const allBreaks = mergeBreakNotes([statBreaks, sourceChangeBreaks, scheduleBreaks]);
	const breaksByYear = new Map<number, string[]>();
	for (const bn of allBreaks) {
		const list = breaksByYear.get(bn.year) ?? [];
		list.push(bn.text);
		breaksByYear.set(bn.year, list);
	}
	const seenBreakYear = new Set<number>();
	const chartBreakNotes: ChartBreakNote[] = allBreaks.filter((bn) => {
		if (seenBreakYear.has(bn.year)) return false;
		seenBreakYear.add(bn.year);
		return true;
	});
	// 1-based break numbers matching `HistoryChart.svelte`'s `<li id="${idPrefix}-break-${num}">` (S2).
	const breakNumByYear = new Map<number, number>();
	chartBreakNotes.forEach((bn, idx) => {
		breakNumByYear.set(bn.year, idx + 1);
	});

	// 3. Build the single core-budget debt chart panel (stats -> break -> audited -> planned).
	const schedByYear = new Map(extracted.years.map((r) => [r.year, r]));
	const allPlottedVals: number[] = [];
	for (const pt of statPtMap.values()) allPlottedVals.push(readPointExactNumber(pt));
	for (const r of extracted.years) {
		if (r.coreSumEur !== null) allPlottedVals.push(r.coreSumEur);
	}

	const tableYearsAsc: number[] = [];
	for (let y = tableFirstYear; y <= tableLastYear; y++) tableYearsAsc.push(y);
	const chartYearsAsc: number[] = [];
	for (let y = chartFirstYear; y <= chartLastYear; y++) chartYearsAsc.push(y);
	const axisYears = yearsAsc.length > 0 ? yearsAsc : chartYearsAsc;

	const axisMinYear = axisYears[0] ?? chartFirstYear;
	const axisMaxYear = axisYears[axisYears.length - 1] ?? chartLastYear;
	const panelSeries: HistorySeries[] = [];

	if (hasStatSegment && debtTotalSeries) {
		const gapSet = new Set(statGaps);
		panelSeries.push({
			id: debtTotalSeries.code,
			label: dev.statSourceLegend,
			unitLabel: fsCopy.units.EUR,
			colorSlot: "neutral",
			colorShade: shadeForRank(0),
			lineStyle: "solid",
			markerShape: "circle",
			seriesKind: "stat",
			connectLine: true,
			breakYears: [...new Set(statBreaks.map((b) => b.year))],
			gapYears: statGaps,
			points: axisYears.map((year) => {
				const pt = statPtMap.get(year);
				if (pt !== undefined) {
					const val = readPointExactNumber(pt);
					const fmt = formatStatValue(val, "EUR", locale, { shortEur: true });
					return {
						year,
						value: val,
						display: fmt.display,
						exact: fmt.exact,
						markAlt: `${dev.statSourceLegend}, ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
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
						? `${dev.statSourceLegend}, ${fill(dev.missingYearAlt, { year })}`
						: `${dev.statSourceLegend}, ${fill(fsCopy.slotMissingAlt, { year })}`,
				};
			}),
		});
	}

	const auditedSeriesPoints = axisYears.map((year) => {
		const row = schedByYear.get(year);
		if (row && row.kind === "audited" && row.coreSumEur !== null) {
			const fmt = formatStatValue(row.coreSumEur, "EUR", locale, { shortEur: true });
			return {
				year,
				value: row.coreSumEur,
				display: fmt.display,
				exact: fmt.exact,
				markAlt: `${dev.accountsLegend}, ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
			};
		}
		return {
			year,
			value: null,
			display: null,
			exact: null,
			markAlt: `${dev.accountsLegend}, ${fill(fsCopy.slotMissingAlt, { year })}`,
		};
	});
	panelSeries.push({
		id: "core-debt-audited",
		label: dev.accountsLegend,
		unitLabel: fsCopy.units.EUR,
		colorSlot: "neutral",
		colorShade: shadeForRank(0),
		lineStyle: "solid",
		markerShape: "circle",
		seriesKind: "accounts",
		connectLine: true,
		breakYears: scheduleBreakYears,
		gapYears: [],
		points: auditedSeriesPoints,
	});

	const hasPlanned = firstPlottedPlanned !== null && lastPlottedPlanned !== null;
	if (hasPlanned) {
		panelSeries.push({
			id: "core-debt-planned",
			label: dev.planLegend,
			unitLabel: fsCopy.units.EUR,
			colorSlot: "neutral",
			colorShade: shadeForRank(0),
			lineStyle: "dashed",
			markerShape: "circle",
			seriesKind: "plan",
			connectLine: true,
			breakYears: scheduleBreakYears,
			gapYears: [],
			points: axisYears.map((year) => {
				const row = schedByYear.get(year);
				if (row && row.kind === "planned" && row.coreSumEur !== null) {
					const fmt = formatStatValue(row.coreSumEur, "EUR", locale, { shortEur: true });
					return {
						year,
						value: row.coreSumEur,
						display: fmt.display,
						exact: fmt.exact,
						isPlan: true,
						markAlt: `${dev.kindPlan}, ${fill(fsCopy.slotPointAlt, { year, display: fmt.display, exact: fmt.exact })}`,
					};
				}
				return {
					year,
					value: null,
					display: null,
					exact: null,
					markAlt: `${dev.kindPlan}, ${fill(fsCopy.slotMissingAlt, { year })}`,
				};
			}),
		});
	}

	const altParts = [fill(dc.chartAltBase, { firstYear: chartFirstYear, lastYear: chartLastYear })];
	if (hasStatSegment && statLastYear !== null) {
		altParts.push(fill(dc.chartAltBreak, { firstAuditedYear: extracted.firstAuditedYear, statLastYear }));
	}
	altParts.push(fill(dc.chartAltAudited, { auditedYear: summary.auditedYear, auditedAmount: summary.auditedShort }));
	if (firstPlottedPlanned && lastPlottedPlanned && lastPlottedPlanned.coreSumEur !== null) {
		const plannedAmount = formatEuroShort(lastPlottedPlanned.coreSumEur, locale);
		altParts.push(
			firstPlottedPlanned.year === lastPlottedPlanned.year
				? fill(dc.chartAltPlannedSingle, {
						plannedYear: lastPlottedPlanned.year,
						plannedAmount,
					})
				: fill(dc.chartAltPlanned, {
						plannedFirstYear: firstPlottedPlanned.year,
						plannedLastYear: lastPlottedPlanned.year,
						plannedAmount,
					}),
		);
	}
	const chartAltSentence = altParts.join("");

	// 4. Table columns: core budget (investment loans, cash loans, sum) + clearly apart enterprises (never added).
	const coreLoansLabel = resolveScheduleRowLabel("core_loans", extracted.coreLoansPrintedLabel, locale);
	const cashLoansLabel = resolveScheduleRowLabel("cash_loans", extracted.cashLoansPrintedLabel, locale);
	const columns: DebtHistoryTableColumn[] = [
		{
			key: "core_loans",
			label: coreLoansLabel.label,
			...(coreLoansLabel.lang ? { labelLang: coreLoansLabel.lang } : {}),
		},
		{
			key: "cash_loans",
			label: cashLoansLabel.label,
			...(cashLoansLabel.lang ? { labelLang: cashLoansLabel.lang } : {}),
		},
		{ key: "core_sum", label: dc.colCoreSum, isTotal: true },
	];
	let enterpriseColCount = 0;
	if (extracted.hasPublicInst) {
		const pubLabel = resolveScheduleRowLabel("public_institutions_gt50", extracted.publicInstPrintedLabel, locale);
		const labelWithMark = extracted.hasPublicInstFootnote ? `${pubLabel.label}\u00A0*` : pubLabel.label;
		columns.push({
			key: "public_institutions_gt50",
			label: labelWithMark,
			...(pubLabel.lang ? { labelLang: pubLabel.lang } : {}),
			apart: true,
		});
		enterpriseColCount += 1;
	}
	if (extracted.hasMunicipalEnt) {
		const munLabel = resolveScheduleRowLabel("municipal_enterprises", extracted.municipalEntPrintedLabel, locale);
		const labelWithMark = extracted.hasMunicipalEntFootnote ? `${munLabel.label}\u00A0*` : munLabel.label;
		columns.push({
			key: "municipal_enterprises",
			label: labelWithMark,
			...(munLabel.lang ? { labelLang: munLabel.lang } : {}),
			apart: true,
		});
		enterpriseColCount += 1;
	}

	const columnGroups: DebtHistoryColumnGroup[] = [
		{ label: dc.colGroupCore, span: 3 },
		...(enterpriseColCount > 0 ? [{ label: dc.colGroupEnterprises, span: enterpriseColCount, apart: true }] : []),
	];

	const statGapSet = new Set(statGaps);
	const eurCell = (val: number | null): HistoryCell =>
		val !== null
			? {
					state: "value",
					formatted: {
						display: formatEuroPlain(val, locale),
						exact: formatEuroExact(val, locale),
						unitLabel: fsCopy.units.EUR,
					},
				}
			: { state: "not_collected" };

	const scheduleSourcesBySha = new Map<string, { sortKey: number; item: DebtScheduleSourceLink }>();
	const enterpriseSourcesBySha = new Map<string, { sortKey: number; item: DebtScheduleSourceLink }>();
	const addSourceToMap = (
		map: Map<string, { sortKey: number; item: DebtScheduleSourceLink }>,
		pt: ScheduleSeriesPoint | null,
	) => {
		if (!pt?.document_sha256 || map.has(pt.document_sha256)) return;
		const kindOrder = pt.source_kind === "annual_accounts" ? 0 : pt.source_kind === "budget_plan" ? 1 : 2;
		map.set(pt.document_sha256, {
			sortKey: pt.source_plan_year * 10 + kindOrder,
			item: {
				sha256: pt.document_sha256,
				label: formatScheduleDocLabel(pt, locale),
				href: dataDocumentRoute(locale, pt.document_sha256),
			},
		});
	};
	const addSchedSource = (pt: ScheduleSeriesPoint | null) => addSourceToMap(scheduleSourcesBySha, pt);
	const addEnterpriseSource = (pt: ScheduleSeriesPoint | null) => {
		addSourceToMap(scheduleSourcesBySha, pt);
		addSourceToMap(enterpriseSourcesBySha, pt);
	};

	const entCell = (val: number | null, pt: ScheduleSeriesPoint | null | undefined): HistoryCell => {
		if (val !== null) return eurCell(val);
		if (pt?.status === "withdrawn") return { state: "not_collected", alt: dc.withdrawnAlt };
		return { state: "not_collected" };
	};

	const buildRowBreakRefs = (year: number): { num: number; label: string }[] => {
		const num = breakNumByYear.get(year);
		if (num === undefined) return [];
		return [{ num, label: fill(dc.tableBreakRef, { num }) }];
	};

	const tableRows: DebtHistoryTableRow[] = tableYearsAsc.map((year) => {
		const isStatYear = year < extracted.firstAuditedYear;
		if (isStatYear) {
			const stPt = statPtMap.get(year);
			const preEnt = preEntByYear.get(year);
			if (preEnt?.publicInstPt && (preEnt.publicInstEur !== null || preEnt.publicInstPt.status === "withdrawn")) {
				addEnterpriseSource(preEnt.publicInstPt);
			}
			if (preEnt?.municipalEntPt && (preEnt.municipalEntEur !== null || preEnt.municipalEntPt.status === "withdrawn")) {
				addEnterpriseSource(preEnt.municipalEntPt);
			}
			const sumCell: HistoryCell =
				stPt !== undefined
					? eurCell(Math.round(readPointExactNumber(stPt)))
					: statGapSet.has(year)
						? { state: "missing" }
						: { state: "not_collected" };
			const cells: HistoryCell[] = [{ state: "not_collected" }, { state: "not_collected" }, sumCell];
			if (extracted.hasPublicInst) cells.push(entCell(preEnt?.publicInstEur ?? null, preEnt?.publicInstPt));
			if (extracted.hasMunicipalEnt) cells.push(entCell(preEnt?.municipalEntEur ?? null, preEnt?.municipalEntPt));
			const breakRefs = buildRowBreakRefs(year);
			return {
				year,
				statusLabel: stPt !== undefined || statGapSet.has(year) ? dc.statusStats : "",
				cells,
				breakNotes: breaksByYear.get(year) ?? [],
				...(breakRefs.length > 0 ? { breakRefs } : {}),
			};
		}

		const rec = schedByYear.get(year);
		const refPt = rec?.coreLoansPt ?? rec?.cashLoansPt ?? rec?.publicInstPt ?? rec?.municipalEntPt ?? null;
		if (rec?.coreLoansPt) addSchedSource(rec.coreLoansPt);
		if (rec?.cashLoansPt) addSchedSource(rec.cashLoansPt);
		if (rec?.publicInstPt && (rec.publicInstEur !== null || rec.publicInstPt.status === "withdrawn")) {
			addEnterpriseSource(rec.publicInstPt);
		}
		if (rec?.municipalEntPt && (rec.municipalEntEur !== null || rec.municipalEntPt.status === "withdrawn")) {
			addEnterpriseSource(rec.municipalEntPt);
		}

		const statusLabel = refPt
			? rec?.kind === "audited"
				? fill(dc.statusAccounts, { year: refPt.source_plan_year })
				: fill(dc.statusPlan, { doc: formatScheduleDocLabel(refPt, locale) })
			: "";
		const statusHref = refPt?.document_sha256 ? dataDocumentRoute(locale, refPt.document_sha256) : undefined;

		const cells: HistoryCell[] = [
			eurCell(rec?.coreLoansEur ?? null),
			eurCell(rec?.cashLoansEur ?? null),
			eurCell(rec?.coreSumEur ?? null),
		];
		if (extracted.hasPublicInst) cells.push(entCell(rec?.publicInstEur ?? null, rec?.publicInstPt));
		if (extracted.hasMunicipalEnt) cells.push(entCell(rec?.municipalEntEur ?? null, rec?.municipalEntPt));
		const breakRefs = buildRowBreakRefs(year);

		return {
			year,
			statusLabel,
			...(statusHref ? { statusHref } : {}),
			cells,
			breakNotes: breaksByYear.get(year) ?? [],
			...(breakRefs.length > 0 ? { breakRefs } : {}),
		};
	});

	// 5. CSV export (exact whole euros, same columns as the table, plus explicit enterprise source column).
	const hasAnyBreaks = allBreaks.length > 0;
	const statusHeaderLabel = enterpriseColCount > 0 ? dc.colStatusCore : dc.colStatus;
	const csvHeaders = [
		dev.colYear,
		statusHeaderLabel,
		...columns.map((c) => `${c.label.replace(/\s*\*$/, "")} (${fsCopy.units.EUR})`),
		...(enterpriseColCount > 0 ? [dc.csvColEnterpriseSource] : []),
		...(hasAnyBreaks ? [dev.colBreak] : []),
	];
	const csvRows = tableYearsAsc.map((year) => {
		const isStatYear = year < extracted.firstAuditedYear;
		if (isStatYear) {
			const stPt = statPtMap.get(year);
			const preEnt = preEntByYear.get(year);
			const row = [
				String(year),
				stPt !== undefined || statGapSet.has(year) ? dc.statusStats : "",
				"",
				"",
				stPt ? formatExactCsvValue(stPt) : "",
			];
			if (extracted.hasPublicInst) {
				row.push(
					preEnt?.publicInstEur !== null && preEnt?.publicInstEur !== undefined ? String(preEnt.publicInstEur) : "",
				);
			}
			if (extracted.hasMunicipalEnt) {
				row.push(
					preEnt?.municipalEntEur !== null && preEnt?.municipalEntEur !== undefined
						? String(preEnt.municipalEntEur)
						: "",
				);
			}
			if (enterpriseColCount > 0) {
				const entDocs = new Set<string>();
				if (preEnt?.publicInstPt && (preEnt.publicInstEur !== null || preEnt.publicInstPt.status === "withdrawn")) {
					entDocs.add(formatScheduleDocLabel(preEnt.publicInstPt, locale));
				}
				if (
					preEnt?.municipalEntPt &&
					(preEnt.municipalEntEur !== null || preEnt.municipalEntPt.status === "withdrawn")
				) {
					entDocs.add(formatScheduleDocLabel(preEnt.municipalEntPt, locale));
				}
				row.push([...entDocs].join("; "));
			}
			if (hasAnyBreaks) row.push((breaksByYear.get(year) ?? []).join(" | "));
			return row;
		}
		const rec = schedByYear.get(year);
		const refPt = rec?.coreLoansPt ?? rec?.cashLoansPt ?? rec?.publicInstPt ?? rec?.municipalEntPt ?? null;
		const statusLabel = refPt
			? rec?.kind === "audited"
				? fill(dc.statusAccounts, { year: refPt.source_plan_year })
				: fill(dc.statusPlan, { doc: formatScheduleDocLabel(refPt, locale) })
			: "";
		const row = [
			String(year),
			statusLabel,
			rec?.coreLoansEur !== null && rec?.coreLoansEur !== undefined ? String(rec.coreLoansEur) : "",
			rec?.cashLoansEur !== null && rec?.cashLoansEur !== undefined ? String(rec.cashLoansEur) : "",
			rec?.coreSumEur !== null && rec?.coreSumEur !== undefined ? String(rec.coreSumEur) : "",
		];
		if (extracted.hasPublicInst) {
			row.push(rec?.publicInstEur !== null && rec?.publicInstEur !== undefined ? String(rec.publicInstEur) : "");
		}
		if (extracted.hasMunicipalEnt) {
			row.push(rec?.municipalEntEur !== null && rec?.municipalEntEur !== undefined ? String(rec.municipalEntEur) : "");
		}
		if (enterpriseColCount > 0) {
			const entDocs = new Set<string>();
			if (rec?.publicInstPt && (rec.publicInstEur !== null || rec.publicInstPt.status === "withdrawn")) {
				entDocs.add(formatScheduleDocLabel(rec.publicInstPt, locale));
			}
			if (rec?.municipalEntPt && (rec.municipalEntEur !== null || rec.municipalEntPt.status === "withdrawn")) {
				entDocs.add(formatScheduleDocLabel(rec.municipalEntPt, locale));
			}
			row.push([...entDocs].join("; "));
		}
		if (hasAnyBreaks) row.push((breaksByYear.get(year) ?? []).join(" | "));
		return row;
	});

	// 6. Maturity breakdown for the newest audited annual accounts (Req 4).
	const maturity = prepareDebtMaturityModel(schedules, documents, locale);

	const sourceKeys = hasStatSegment && debtTotalSeries && financeStats ? [debtTotalSeries.source_key] : [];

	const enterpriseSources = [...enterpriseSourcesBySha.values()]
		.sort((a, b) => a.sortKey - b.sortKey)
		.map((e) => e.item);

	return {
		heading: dev.q1Heading,
		sentence: summary.sentence,
		chart: {
			captionTitle: fill(dc.chartTitle, { firstYear: chartFirstYear, lastYear: chartLastYear }),
			description: summary.sentence,
			altSentence: chartAltSentence,
			years: axisYears,
			panels: [
				{
					id: "debt-eur",
					unitLabel: fsCopy.units.EUR,
					yTicks: buildEuroTicks(allPlottedVals, locale),
					breaks: dedupBreakMarkers(
						[...statBreaks, ...sourceChangeBreaks, ...scheduleBreaks],
						axisMinYear,
						axisMaxYear,
					),
					gapYears: statGaps,
					series: panelSeries,
				},
			],
			breakNotes: chartBreakNotes,
			hasPlanMarkers: hasPlanned,
			hasAccountsSeries: true,
			hasGapLabels: statGaps.length > 0,
		},
		sharedYearDiffNote: null,
		nonPublicNote: null,
		columns,
		columnGroups,
		statusColLabel: statusHeaderLabel,
		enterpriseFootnotes: formatEnterpriseFootnotes(extracted, locale, new Set(tableYearsAsc)),
		maturity,
		scheduleSources: [...scheduleSourcesBySha.values()].sort((a, b) => a.sortKey - b.sortKey).map((e) => e.item),
		...(enterpriseSources.length > 0 ? { enterpriseSourcesPrefix: dc.enterpriseSourcesPrefix, enterpriseSources } : {}),
		tableTitle: dev.q1TableTitle,
		tableRegionLabel: dev.q1TableRegion,
		tableCaption: enterpriseColCount > 0 ? dc.tableCaption : dc.tableCaptionNoEnterprises,
		tableRows,
		hasAnyBreaks,
		sourceKeys,
		csvHref: buildCsvHref(csvHeaders, csvRows),
		csvFileName: developmentCsvFileName(locale, "debt"),
	};
}
