// Pure view-model helpers for the unified "Über die Jahre" / "Over the years"
// page (`YearsOverview.astro` and `src/components/years/*.astro`).
// Touches no filesystem or network.

import type { TrendPartItem } from "../components/TrendPartsList.svelte";
import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { type GlossaryTermId, tableCsvDataHref } from "../i18n/routes.ts";
import type { PreparedTrendPage } from "./compare.ts";
import type { FinanceStatsSourceCard } from "./finance-stats.ts";
import type { TrendInvestmentsRow } from "./investments.ts";
import { annotateTextWithTerms, type SectionTermTracker, type TermTextSegment } from "./terms.ts";
import { fill } from "./text.ts";

export interface ResultAnswerText {
	short: string;
	exact: string;
}

function escapeCsvCell(value: string): string {
	return /[",\r\n]/.test(value) ? `"${value.replaceAll('"', '""')}"` : value;
}

/** Build the numeric CSV data-URI for the tasks overview table on `/verlauf/`. */
export function buildTasksCsvHref(parts: readonly TrendPartItem[], locale: Locale): string {
	const tr = copy[locale].trend;
	const headers = [
		tr.tasksColArea,
		tr.tasksCsvColActualYear,
		tr.tasksCsvColActualEur,
		tr.tasksCsvColActualHeldBack,
		tr.tasksCsvColPlannedYear,
		tr.tasksCsvColPlannedEur,
		tr.tasksCsvColPlannedHeldBack,
	];
	const rows = parts.map((p) => [
		p.label,
		p.actualYear !== null && p.actualYear !== undefined ? String(p.actualYear) : "",
		p.actualAmountEur !== null && p.actualAmountEur !== undefined ? String(p.actualAmountEur) : "",
		p.actualAmountEur !== null && p.actualAmountEur !== undefined
			? p.actualHeldBack
				? tr.tasksCsvYes
				: tr.tasksCsvNo
			: "",
		p.plannedYear !== null && p.plannedYear !== undefined ? String(p.plannedYear) : "",
		p.plannedAmountEur !== null && p.plannedAmountEur !== undefined ? String(p.plannedAmountEur) : "",
		p.plannedAmountEur !== null && p.plannedAmountEur !== undefined
			? p.plannedHeldBack
				? tr.tasksCsvYes
				: tr.tasksCsvNo
			: "",
	]);
	const lines = [headers.map(escapeCsvCell).join(","), ...rows.map((r) => r.map(escapeCsvCell).join(","))];
	return tableCsvDataHref(`\uFEFF${lines.join("\r\n")}\r\n`);
}

/** Build the answer sentence for the investments & loans section from the newest non-planning row. */
export function buildInvestmentsAnswerSentence(rows: readonly TrendInvestmentsRow[], locale: Locale): string | null {
	const tr = copy[locale].trend;
	const rowsNewestFirst = [...rows].reverse();
	const newestInv =
		rowsNewestFirst.find((r) => !r.isPlanning && r.investingOutExact !== null) ??
		rowsNewestFirst.find((r) => r.investingOutExact !== null) ??
		null;
	if (!newestInv?.investingOutExact) return null;
	const status = newestInv.statusText;
	if (newestInv.borrowingExact) {
		return fill(tr.investmentsSentenceBoth, {
			year: newestInv.year,
			status,
			outAmount: newestInv.investingOutExact,
			borrowAmount: newestInv.borrowingExact,
		});
	}
	return fill(tr.investmentsSentenceOutOnly, {
		year: newestInv.year,
		status,
		outAmount: newestInv.investingOutExact,
	});
}

/** Build the headline answer sentence for the result section ("Was more spent than taken in?"). */
export function buildResultAnswerSentence(trend: PreparedTrendPage, locale: Locale): ResultAnswerText | null {
	const t = copy[locale];
	const tr = t.trend;
	const { newestActual, newestPlan } = trend;
	const resultWordFor = (value: number): string =>
		value > 0 ? t.totalsStrip.resultSurplus : value < 0 ? t.totalsStrip.resultDeficit : t.totalsStrip.resultBalanced;

	const newestActualResultRow =
		newestActual !== null
			? (trend.rows.find(
					(r) => !r.isPlanning && r.year === newestActual.year && r.bestResult !== null && r.bestResultShort !== null,
				) ?? null)
			: null;
	const newestPlanResultRow =
		newestPlan !== null
			? (trend.rows.find(
					(r) => !r.isPlanning && r.year === newestPlan.year && r.bestResult !== null && r.bestResultShort !== null,
				) ?? null)
			: null;

	const actualRes =
		newestActual &&
		newestActualResultRow &&
		newestActualResultRow.bestResult !== null &&
		newestActualResultRow.bestResultShort
			? {
					year: newestActual.year,
					status: newestActual.isProvisional ? t.totalsStrip.basisProvisional : t.totalsStrip.basisActual,
					word: resultWordFor(newestActualResultRow.bestResult),
					short: newestActualResultRow.bestResultShort,
					exact: newestActualResultRow.bestResultExact ?? newestActualResultRow.bestResultShort,
				}
			: null;
	const planRes =
		newestPlan && newestPlanResultRow && newestPlanResultRow.bestResult !== null && newestPlanResultRow.bestResultShort
			? {
					year: newestPlan.year,
					word: resultWordFor(newestPlanResultRow.bestResult),
					short: newestPlanResultRow.bestResultShort,
					exact: newestPlanResultRow.bestResultExact ?? newestPlanResultRow.bestResultShort,
				}
			: null;

	if (actualRes && planRes) {
		return {
			short: fill(tr.resultAnswerBoth, {
				actualYear: actualRes.year,
				actualStatus: actualRes.status,
				actualWord: actualRes.word,
				actualAmount: actualRes.short,
				planYear: planRes.year,
				planWord: planRes.word,
				planAmount: planRes.short,
			}),
			exact: fill(tr.resultAnswerBoth, {
				actualYear: actualRes.year,
				actualStatus: actualRes.status,
				actualWord: actualRes.word,
				actualAmount: actualRes.exact,
				planYear: planRes.year,
				planWord: planRes.word,
				planAmount: planRes.exact,
			}),
		};
	}
	if (actualRes) {
		return {
			short: fill(tr.resultAnswerActualOnly, {
				actualYear: actualRes.year,
				actualStatus: actualRes.status,
				actualWord: actualRes.word,
				actualAmount: actualRes.short,
			}),
			exact: fill(tr.resultAnswerActualOnly, {
				actualYear: actualRes.year,
				actualStatus: actualRes.status,
				actualWord: actualRes.word,
				actualAmount: actualRes.exact,
			}),
		};
	}
	if (planRes) {
		return {
			short: fill(tr.resultAnswerPlanOnly, {
				planYear: planRes.year,
				planWord: planRes.word,
				planAmount: planRes.short,
			}),
			exact: fill(tr.resultAnswerPlanOnly, {
				planYear: planRes.year,
				planWord: planRes.word,
				planAmount: planRes.exact,
			}),
		};
	}
	return null;
}

/** Collect deduplicated glossary term ids referenced on `/verlauf/`. */
export function buildYearsOverviewTermIds(params: {
	hasAnyPlanning: boolean;
	hasAnyProvisionalActual: boolean;
	hasAccountingSwitch: boolean;
	hasDevModel: boolean;
	hasPerCapita: boolean;
	hasAnyTrendSupplement: boolean;
	correctionGlossaryIds: readonly GlossaryTermId[];
}): GlossaryTermId[] {
	const ids: GlossaryTermId[] = [
		"haushaltsplan",
		"ertraege",
		"aufwendungen",
		"ordentlicher-haushalt",
		"ergebnis",
		"fehlbetrag-ueberschuss",
		"ist-ergebnis",
		"ansatz",
		"produktbereich-produktgruppe",
		"produkt",
		"ergebnisplan",
		"finanzplan",
	];
	if (params.hasAnyPlanning) ids.push("finanzplanung");
	if (params.hasAnyProvisionalActual) ids.push("vorlaeufiges-ergebnis");
	if (params.hasAccountingSwitch || params.hasDevModel) {
		for (const id of ["kameralistik", "doppik"] as const) {
			if (!ids.includes(id)) ids.push(id);
		}
	}
	if (params.hasDevModel) {
		for (const id of ["bruch-zeitreihe", "kernhaushalt", "hebesatz", "umlage", "zuweisung"] as const) {
			if (!ids.includes(id)) ids.push(id);
		}
	}
	if (params.hasPerCapita || params.hasDevModel) {
		if (!ids.includes("einwohner-amtlich")) ids.push("einwohner-amtlich");
	}
	if (params.hasAnyTrendSupplement && !ids.includes("nachtragshaushalt")) {
		ids.push("nachtragshaushalt");
	}
	for (const id of params.correctionGlossaryIds) {
		if (!ids.includes(id)) ids.push(id);
	}
	return ids;
}

/** Resolve finance-statistics source cards for one section's source keys. */
export function resolveSectionSources(
	sources: readonly FinanceStatsSourceCard[] | undefined,
	keys: readonly string[],
): FinanceStatsSourceCard[] {
	if (!sources || keys.length === 0) return [];
	const byKey = new Map<string, FinanceStatsSourceCard>(sources.map((s) => [s.key, s]));
	return keys.map((k) => byKey.get(k)).filter((s): s is FinanceStatsSourceCard => Boolean(s));
}

/** Split a source label ending in "(… Nachtrag …)" so only the supplement term is annotated. */
export function splitSourceSupplementLabel(
	label: string,
	tracker: SectionTermTracker,
): { base: string; parenSegments: TermTextSegment[] } | null {
	const match = label.match(/^(.+?)\s+(\([^)]*(?:Nachtrag|supplement)[^)]*\))$/i);
	if (!match) return null;
	const segments = annotateTextWithTerms(match[2], tracker).map((seg) =>
		seg.kind === "term" && seg.term.termId !== "nachtragshaushalt"
			? { kind: "text" as const, value: seg.term.label }
			: seg,
	);
	return { base: match[1], parenSegments: segments };
}

/** Annotate only `nachtragshaushalt` occurrences in a supplement tag or source label. */
export function annotateTrendSupplementOnly(text: string, tracker: SectionTermTracker): TermTextSegment[] {
	return annotateTextWithTerms(text, tracker).map((seg) =>
		seg.kind === "term" && seg.term.termId !== "nachtragshaushalt"
			? { kind: "text" as const, value: seg.term.label }
			: seg,
	);
}
