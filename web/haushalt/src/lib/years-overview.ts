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

export type YearsCopy = (typeof copy)[Locale];

export interface ResultAnswerClause {
	short: string;
	exact: string;
	heldBack: boolean;
	heldBackAlt: string;
}

export interface ResultAnswerText {
	short: string;
	exact: string;
	clauses: readonly ResultAnswerClause[];
}

function escapeCsvCell(value: string): string {
	return /[",\r\n]/.test(value) ? `"${value.replaceAll('"', '""')}"` : value;
}

/** Build the numeric CSV data-URI for the tasks overview table on `/verlauf/`. */
export function buildTasksCsvHref(parts: readonly TrendPartItem[], locale: Locale): string {
	const tr = copy[locale].trend;
	const strip = copy[locale].totalsStrip;
	const headers = [
		tr.tasksColArea,
		tr.tasksCsvColActualYear,
		tr.tasksCsvColActualEur,
		tr.tasksCsvColActualStatus,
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
			? p.actualIsProvisional
				? strip.basisProvisional
				: strip.basisActual
			: "",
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

function stripLeadingSign(amount: string): string {
	return amount.replace(/^[+−-]\u2060?\s*/, "");
}

/** Build whole Ja/Nein (Yes/No) answer sentences for the result section ("Was more spent than taken in?"). */
export function buildResultAnswerSentence(trend: PreparedTrendPage, locale: Locale): ResultAnswerText | null {
	const t = copy[locale];
	const tr = t.trend;
	const ov = t.overview;
	const { newestActual, newestPlan } = trend;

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

	const clauses: ResultAnswerClause[] = [];

	const actualRes =
		newestActualResultRow?.actualResult !== undefined
			? newestActualResultRow.actualResult
			: (newestActualResultRow?.bestResult ?? null);
	const actualResShort =
		newestActualResultRow?.actualResult !== undefined
			? (newestActualResultRow.actualResultShort ?? null)
			: (newestActualResultRow?.bestResultShort ?? null);
	const actualResExact =
		newestActualResultRow?.actualResult !== undefined
			? (newestActualResultRow.actualResultExact ?? actualResShort)
			: (newestActualResultRow?.bestResultExact ?? actualResShort);

	if (newestActual && newestActualResultRow && actualRes !== null && actualResShort) {
		const val = actualRes;
		const absShort = stripLeadingSign(actualResShort);
		const absExact = stripLeadingSign(actualResExact ?? actualResShort);
		const tpl =
			val > 0
				? newestActual.isProvisional
					? tr.resultActualSurplusProvisional
					: tr.resultActualSurplus
				: val < 0
					? newestActual.isProvisional
						? tr.resultActualDeficitProvisional
						: tr.resultActualDeficit
					: newestActual.isProvisional
						? tr.resultActualZeroProvisional
						: tr.resultActualZero;
		clauses.push({
			short: fill(tpl, { year: newestActual.year, amount: absShort }),
			exact: fill(tpl, { year: newestActual.year, amount: absExact }),
			heldBack: Boolean(newestActualResultRow.actualHeldBack || newestActual.heldBack),
			heldBackAlt: ov.heldBackShortAlt,
		});
	}

	const sameYearAsActual = newestPlan !== null && newestActual !== null && newestPlan.year === newestActual.year;
	const planRes =
		newestPlanResultRow?.plannedResult !== undefined
			? newestPlanResultRow.plannedResult
			: sameYearAsActual
				? null
				: (newestPlanResultRow?.bestResult ?? null);
	const planResShort =
		newestPlanResultRow?.plannedResult !== undefined
			? (newestPlanResultRow.plannedResultShort ?? null)
			: sameYearAsActual
				? null
				: (newestPlanResultRow?.bestResultShort ?? null);
	const planResExact =
		newestPlanResultRow?.plannedResult !== undefined
			? (newestPlanResultRow.plannedResultExact ?? planResShort)
			: sameYearAsActual
				? null
				: (newestPlanResultRow?.bestResultExact ?? planResShort);

	if (newestPlan && newestPlanResultRow && planRes !== null && planResShort) {
		const val = planRes;
		const absShort = stripLeadingSign(planResShort);
		const absExact = stripLeadingSign(planResExact ?? planResShort);
		const hasActual = clauses.length > 0;
		const tpl = hasActual
			? val > 0
				? tr.resultPlanFollowSurplus
				: val < 0
					? tr.resultPlanFollowDeficit
					: tr.resultPlanFollowZero
			: val > 0
				? tr.resultPlanOnlySurplus
				: val < 0
					? tr.resultPlanOnlyDeficit
					: tr.resultPlanOnlyZero;
		clauses.push({
			short: fill(tpl, { year: newestPlan.year, amount: absShort }),
			exact: fill(tpl, { year: newestPlan.year, amount: absExact }),
			heldBack: Boolean(newestPlanResultRow.plannedHeldBack || newestPlan.heldBack),
			heldBackAlt: ov.heldBackShortAlt,
		});
	}

	if (clauses.length === 0) return null;
	return {
		short: clauses.map((c) => c.short).join(" "),
		exact: clauses.map((c) => c.exact).join(" "),
		clauses,
	};
}

/** Collect deduplicated glossary term ids referenced on `/verlauf/`. */
export function buildYearsOverviewTermIds(params: {
	hasAnyPlanning: boolean;
	hasAnyProvisionalActual: boolean;
	hasAccountingSwitch: boolean;
	hasDevModel: boolean;
	hasPerCapita: boolean;
	hasAnyTrendSupplement: boolean;
	hasCash?: boolean;
	hasNegativePlannedCash?: boolean;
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
		"kassenbestand",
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
	if (params.hasCash && !ids.includes("kassenbestand")) {
		ids.push("kassenbestand");
	}
	if (params.hasNegativePlannedCash && !ids.includes("kassenkredit")) {
		ids.push("kassenkredit");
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

interface ParsedBudgetSource {
	kind: "plan" | "accounts";
	year: number;
	supplement: string | null;
}

function parseBudgetSourceName(raw: string, locale: Locale): ParsedBudgetSource | null {
	const text = raw.trim();
	const planWithSuppRe =
		locale === "de"
			? /^(?:Haushaltsplan|Plan)\s+(\d{4})\s+\((?:inkl\.|mit)\s+([^)]+)\)$/i
			: /^(?:Budget plan|Plan)\s+(\d{4})\s+\(incl\.\s+([^)]+)\)$/i;
	const planWithSupp = text.match(planWithSuppRe);
	if (planWithSupp) {
		return { kind: "plan", year: Number(planWithSupp[1]), supplement: planWithSupp[2].trim() };
	}
	const planPlainRe = locale === "de" ? /^(?:Haushaltsplan|Plan)\s+(\d{4})$/i : /^(?:Budget plan|Plan)\s+(\d{4})$/i;
	const planPlain = text.match(planPlainRe);
	if (planPlain) {
		return { kind: "plan", year: Number(planPlain[1]), supplement: null };
	}
	const accountsRe = locale === "de" ? /^Jahresabschluss\s+(\d{4})$/i : /^Annual accounts\s+(\d{4})$/i;
	const accounts = text.match(accountsRe);
	if (accounts) {
		return { kind: "accounts", year: Number(accounts[1]), supplement: null };
	}
	return null;
}

/**
 * Join consecutive budget document names of the same kind into year runs
 * (e.g. "Haushaltspläne 2020 bis 2026 (2026 mit 1. Nachtrag), Jahresabschlüsse 2019 bis 2025"),
 * splitting a run whenever a year is missing. Unrecognised labels pass through verbatim.
 */
export function formatGroupedBudgetSources(names: readonly string[], locale: Locale): string {
	const tr = copy[locale].trend;
	const plansByYear = new Map<number, ParsedBudgetSource>();
	const accountsByYear = new Map<number, ParsedBudgetSource>();
	const other: string[] = [];

	for (const name of names) {
		const parsed = parseBudgetSourceName(name, locale);
		if (!parsed) {
			other.push(name);
			continue;
		}
		const target = parsed.kind === "plan" ? plansByYear : accountsByYear;
		const existing = target.get(parsed.year);
		if (!existing || (!existing.supplement && parsed.supplement)) {
			target.set(parsed.year, parsed);
		}
	}

	const formatRuns = (entries: ParsedBudgetSource[], kind: "plan" | "accounts"): string[] => {
		if (entries.length === 0) return [];
		entries.sort((a, b) => a.year - b.year);
		const runs: ParsedBudgetSource[][] = [];
		for (const item of entries) {
			const prevRun = runs[runs.length - 1];
			if (prevRun && prevRun[prevRun.length - 1].year + 1 === item.year) {
				prevRun.push(item);
			} else {
				runs.push([item]);
			}
		}
		return runs.map((run) => {
			const first = run[0];
			const last = run[run.length - 1];
			const supps = run.filter((e) => e.supplement);
			if (first.year === last.year) {
				const base = fill(kind === "plan" ? tr.sourcePlanSingle : tr.sourceAccountsSingle, { year: first.year });
				if (supps.length > 0 && supps[0].supplement) {
					return `${base} (${fill(tr.sourceSupplementSingle, { supplement: supps[0].supplement })})`;
				}
				return base;
			}
			const base = fill(kind === "plan" ? tr.sourcePlansRun : tr.sourceAccountsRun, {
				firstYear: first.year,
				lastYear: last.year,
			});
			if (supps.length > 0) {
				const suppText = supps
					.map((s) => fill(tr.sourceSupplementYear, { year: s.year, supplement: s.supplement ?? "" }))
					.join(", ");
				return `${base} (${suppText})`;
			}
			return base;
		});
	};

	return [
		...formatRuns([...plansByYear.values()], "plan"),
		...formatRuns([...accountsByYear.values()], "accounts"),
		...other,
	].join(", ");
}

/** Build the hero lead sentence naming only the sections actually present on `/verlauf/`. */
export function buildYearsHeroLead(
	sections: {
		hasDebt: boolean;
		hasCash?: boolean;
		hasTaxes: boolean;
		hasTaxRates: boolean;
		hasDistrictState: boolean;
		hasTasks: boolean;
	},
	locale: Locale,
): string {
	const tr = copy[locale].trend;
	const hasAnyStats = sections.hasDebt || sections.hasTaxes || sections.hasTaxRates || sections.hasDistrictState;
	if (!hasAnyStats) {
		return sections.hasCash ? tr.unifiedLeadBudgetOnlyWithCash : tr.unifiedLeadBudgetOnly;
	}

	const items: string[] = [tr.unifiedLeadResult];
	if (sections.hasDebt) items.push(tr.unifiedLeadDebt);
	if (sections.hasCash) items.push(tr.unifiedLeadCash);
	if (sections.hasTaxes && sections.hasTaxRates) items.push(tr.unifiedLeadTaxesBoth);
	else if (sections.hasTaxes) items.push(tr.unifiedLeadTaxesOnly);
	else if (sections.hasTaxRates) items.push(tr.unifiedLeadTaxRatesOnly);
	if (sections.hasDistrictState) items.push(tr.unifiedLeadDistrictState);
	if (sections.hasTasks) items.push(tr.unifiedLeadTasks);

	const joined =
		items.length === 1
			? items[0]
			: items.length === 2
				? `${items[0]}${tr.unifiedLeadJoinPair}${items[1]}`
				: `${items.slice(0, -1).join(", ")}${tr.unifiedLeadJoinLast}${items[items.length - 1]}`;
	return fill(tr.unifiedLeadTemplate, { items: joined });
}
