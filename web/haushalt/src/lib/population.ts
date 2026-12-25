// Pure domain helpers for joining budget figures with the separate
// `bevoelkerung` population dataset by fiscal year and official reference date.
// Touches no filesystem or network; reads wording from src/copy/ only.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { urlHost } from "../i18n/routes.ts";
import type { FiscalYear, Population, PopulationFigure } from "./api/index.ts";
import {
	formatDate,
	formatEuroCents,
	formatEuroExact,
	formatInteger,
	formatSignedChangeExact,
	formatSignedEuroCents,
} from "./format.ts";
import { fileNameFromUrl, resolveLicence } from "./licences.ts";
import { fill, tokenize } from "./text.ts";

/**
 * Minimum absolute amount per resident (in euros) required to display a
 * per-resident figure. Below 1 € per resident, a whole-euro figure would either
 * round to 0 € or exaggerate cents to 1 € and say nothing to a resident; omit
 * it instead (Kyell, 2026-12-24).
 */
export const MIN_PER_CAPITA_EUR = 1;

/** Format the screen-reader label for an omitted sub-limit per-resident cell from `MIN_PER_CAPITA_EUR`. */
export function formatPerCapitaBelowThreshold(locale: Locale): string {
	return fill(copy[locale].perCapita.belowThreshold, {
		limit: formatEuroExact(MIN_PER_CAPITA_EUR, locale),
	});
}

/** Resolved official population denominator for a single fiscal year. */
export interface ResolvedDenominator {
	figure: PopulationFigure;
	referenceDate: string;
	residents: number;
	/** True when no figure exists for 31 December of `fiscalYear - 1` and an earlier date was used. */
	isFallbackDate: boolean;
	/** True when the fiscal year has status `planning` (uses the newest official count with a mark). */
	isPlanning: boolean;
}

/** Pre-formatted per-resident figure with rounded whole euros and exact cents quotient for `title`. */
export interface PerCapitaAmount {
	quotient: number;
	roundedEur: number;
	roundedFormatted: string;
	exactFormatted: string;
	roundedLabel: string;
	exactLabel: string;
}

/** Pre-formatted census-break note parts when a per-resident series crosses a census transition. */
export interface PerCapitaCensusBreakProps {
	summary: string;
	beforeBases: string;
	bases: string;
	basesLang: string | undefined;
	afterBases: string;
}

/** Pre-formatted one-sentence attribution parts (keeping publisher separable for `lang="de"` on English pages and linking the licence text). */
export interface PerCapitaNoteProps {
	beforePublisher: string;
	publisher: string;
	publisherLang: string | undefined;
	afterPublisher: string;
	afterPublisherBeforeLicence: string;
	licenceId: string;
	afterLicence: string;
	locale: Locale;
	fallbackDateLine?: string;
	censusBreak?: PerCapitaCensusBreakProps | null;
}

/** One publisher file link extracted from `population.figures[].official_url`. */
export interface PopulationSourceFileLink {
	url: string;
	label: string;
	host: string;
}

/**
 * Select the official population denominator for `fiscalYear`.
 *
 * - Rule (Req 2): 31 December of the year before (`${fiscalYear - 1}-12-31`), or
 *   where absent, the newest official figure strictly before the year's start.
 *   Never returns a figure from after the year's start, and never estimates.
 * - Planning years (`status === "planning"`, Req 5): use the newest official
 *   figure (still never from after the year's start) and set `isPlanning: true`.
 */
export function resolvePopulationDenominator(
	population: Population | null,
	fiscalYear: number,
	status: FiscalYear["status"] = "plan",
): ResolvedDenominator | null {
	if (!population || population.figures.length === 0) return null;

	const cutoffDate = `${fiscalYear - 1}-12-31`;
	const eligible = [...population.figures]
		.filter((fig) => fig.residents > 0 && fig.reference_date <= cutoffDate)
		.sort((a, b) => a.reference_date.localeCompare(b.reference_date));

	if (eligible.length === 0) return null;

	const chosen = eligible[eligible.length - 1];
	return {
		figure: chosen,
		referenceDate: chosen.reference_date,
		residents: chosen.residents,
		isFallbackDate: chosen.reference_date !== cutoffDate,
		isPlanning: status === "planning",
	};
}

function roundHalfAwayFromZero(amountEur: number, residents: number): number {
	const roundedAbs =
		Number.isInteger(amountEur) && Number.isInteger(residents)
			? Math.floor((Math.abs(amountEur) * 2 + residents) / (residents * 2))
			: Math.floor(Math.abs(amountEur / residents) + 0.5);
	return roundedAbs === 0 ? 0 : amountEur < 0 ? -roundedAbs : roundedAbs;
}

/**
 * Compute the rounded whole-euro per-resident value for CSV exports.
 * The 1 EUR display limit applies to screen views only, never to data files:
 * 0 EUR exports 0, any other amount with a population denominator exports its
 * symmetrically rounded whole-euro quotient, and missing amount or missing
 * population exports null (empty CSV cell).
 */
export function computePerCapitaCsvEur(
	amountEur: number | null,
	denominator: ResolvedDenominator | null,
): number | null {
	if (amountEur === null || denominator === null || denominator.residents <= 0) {
		return null;
	}
	return roundHalfAwayFromZero(amountEur, denominator.residents);
}

/** Compute rounded whole-euro and exact-cents per-resident strings for one euro amount. */
export function computePerCapitaAmount(
	amountEur: number | null,
	denominator: ResolvedDenominator | null,
	locale: Locale,
	signed = false,
): PerCapitaAmount | null {
	if (amountEur === null || denominator === null || denominator.residents <= 0) {
		return null;
	}
	const quotient = amountEur / denominator.residents;
	const belowMin =
		Number.isInteger(amountEur) && Number.isInteger(denominator.residents)
			? Math.abs(amountEur) < denominator.residents * MIN_PER_CAPITA_EUR
			: Math.abs(quotient) < MIN_PER_CAPITA_EUR;
	if (belowMin) {
		return null;
	}
	const roundedEur = roundHalfAwayFromZero(amountEur, denominator.residents);
	const roundedFormatted = signed ? formatSignedChangeExact(roundedEur, locale) : formatEuroExact(roundedEur, locale);
	const exactFormatted = signed ? formatSignedEuroCents(quotient, locale) : formatEuroCents(quotient, locale);
	const pc = copy[locale].perCapita;
	return {
		quotient,
		roundedEur,
		roundedFormatted,
		exactFormatted,
		roundedLabel: fill(pc.amountLine, { amount: roundedFormatted }),
		exactLabel: fill(pc.amountLine, { amount: exactFormatted }),
	};
}

function splitPublisherSentence(
	template: string,
	values: Record<string, string | number>,
	publisher: string,
	licenceId: string,
	locale: Locale,
): PerCapitaNoteProps {
	const licenceInfo = resolveLicence(licenceId);
	let beforePublisher = "";
	let afterPublisherBeforeLicence = "";
	let afterLicence = "";
	let stage: "before" | "between" | "after" = "before";
	for (const part of tokenize(template)) {
		if (part.kind === "text") {
			if (stage === "before") beforePublisher += part.value;
			else if (stage === "between") afterPublisherBeforeLicence += part.value;
			else afterLicence += part.value;
		} else if (part.key === "publisher") {
			stage = "between";
		} else if (part.key === "licence") {
			stage = "after";
		} else {
			const val = String(values[part.key] ?? "");
			if (stage === "before") beforePublisher += val;
			else if (stage === "between") afterPublisherBeforeLicence += val;
			else afterLicence += val;
		}
	}
	return {
		beforePublisher,
		publisher,
		publisherLang: locale === "de" ? undefined : "de",
		afterPublisher: `${afterPublisherBeforeLicence}${licenceInfo.name[locale]}${afterLicence}`,
		afterPublisherBeforeLicence,
		licenceId,
		afterLicence,
		locale,
	};
}

/** Collect unique publisher file links (`official_url`) from population figures, newest first. */
export function collectPopulationSourceFiles(
	population: Population,
	locale: Locale,
): { files: PopulationSourceFileLink[]; summary: string | null } {
	const popCopy = copy[locale].pages.data.population;
	const byUrl = new Map<string, string[]>();
	for (const fig of [...population.figures].sort((a, b) => b.reference_date.localeCompare(a.reference_date))) {
		const url = fig.official_url?.trim();
		if (!url) continue;
		const dates = byUrl.get(url) ?? [];
		dates.push(fig.reference_date);
		byUrl.set(url, dates);
	}
	const entries = [...byUrl.entries()];
	if (entries.length === 0) {
		const host = urlHost(population.source.address);
		return {
			files: [
				{
					url: population.source.address,
					label: fill(popCopy.sourceLinkLabel, { title: population.source.title, host }),
					host,
				},
			],
			summary: null,
		};
	}
	if (entries.length === 1) {
		const [url] = entries[0];
		const host = urlHost(url);
		return {
			files: [
				{
					url,
					label: fill(popCopy.sourceLinkLabel, { title: population.source.title, host }),
					host,
				},
			],
			summary: null,
		};
	}
	const files: PopulationSourceFileLink[] = entries.map(([url, dates]) => {
		const host = urlHost(url);
		const file = fileNameFromUrl(url);
		const dateText = dates.map((d) => formatDate(d, locale)).join(", ");
		return {
			url,
			label: fill(popCopy.sourceFileLinkLabel, { date: dateText, file, host }),
			host,
		};
	});
	return {
		files,
		summary: fill(popCopy.sourceFilesSummary, { count: files.length }),
	};
}

/** Build the one-sentence attribution for a single-year page (names day, count, publisher and licence). */
export function buildPerCapitaSourceNote(
	population: Population,
	denominator: ResolvedDenominator,
	locale: Locale,
): PerCapitaNoteProps {
	const pc = copy[locale].perCapita;
	const dateText = formatDate(denominator.referenceDate, locale);
	const template = denominator.isFallbackDate ? pc.sourceSentenceFallback : pc.sourceSentenceExact;
	const base = splitPublisherSentence(
		template,
		{
			date: dateText,
			residents: formatInteger(denominator.residents, locale),
		},
		population.source.publisher,
		population.source.licence,
		locale,
	);
	if (denominator.isFallbackDate) {
		return {
			...base,
			fallbackDateLine: fill(pc.fallbackDateLine, { date: dateText }),
		};
	}
	return base;
}

/**
 * Detect whether a multi-year series of resolved denominators crosses a census
 * break (`PopulationFigure.basis` changes in chronological order). Returns the
 * ordered sequence of distinct non-empty census bases when at least two exist,
 * otherwise null.
 */
function detectCensusBreak(usedDenominators: readonly ResolvedDenominator[]): string[] | null {
	const sorted = [...usedDenominators].sort((a, b) => a.referenceDate.localeCompare(b.referenceDate));
	const bases: string[] = [];
	for (const denom of sorted) {
		const basis = denom.figure.basis?.trim();
		if (!basis) continue;
		if (bases.length === 0 || bases[bases.length - 1] !== basis) {
			bases.push(basis);
		}
	}
	return bases.length >= 2 ? bases : null;
}

/** Build the one-line census-break note when `usedDenominators` spans a change in `basis`. */
function buildPerCapitaCensusBreakNote(
	usedDenominators: readonly ResolvedDenominator[],
	locale: Locale,
): PerCapitaCensusBreakProps | null {
	const bases = detectCensusBreak(usedDenominators);
	if (!bases) return null;
	const template = copy[locale].perCapita.censusBreakNote;
	let beforeBases = "";
	let afterBases = "";
	let seenBases = false;
	for (const part of tokenize(template)) {
		if (part.kind === "text") {
			if (seenBases) afterBases += part.value;
			else beforeBases += part.value;
		} else if (part.key === "bases") {
			seenBases = true;
		}
	}
	return {
		summary: copy[locale].perCapita.censusBreakSummary,
		beforeBases,
		bases: bases.join(" → "),
		basesLang: locale === "de" ? undefined : "de",
		afterBases,
	};
}

/** Build the one-sentence attribution for a multi-year view (names newest used day, count, publisher and licence). */
export function buildPerCapitaMultiYearNote(
	population: Population,
	usedDenominators: readonly ResolvedDenominator[],
	locale: Locale,
): PerCapitaNoteProps | null {
	if (usedDenominators.length === 0) return null;
	const newest = [...usedDenominators].sort((a, b) => a.referenceDate.localeCompare(b.referenceDate))[
		usedDenominators.length - 1
	];
	// Exclude planning-year denominators (already explained by the `*` legend) so
	// "fehlt dieser Tag" / "where that day is absent" appears only when a non-planning
	// year genuinely lacked its 31 December prior-year count.
	const anyFallback = usedDenominators.some((d) => d.isFallbackDate && !d.isPlanning);
	const pc = copy[locale].perCapita;
	const template = anyFallback ? pc.sourceSentenceMultiYearFallback : pc.sourceSentenceMultiYear;
	const base = splitPublisherSentence(
		template,
		{
			date: formatDate(newest.referenceDate, locale),
			residents: formatInteger(newest.residents, locale),
		},
		population.source.publisher,
		population.source.licence,
		locale,
	);
	const censusBreak = buildPerCapitaCensusBreakNote(usedDenominators, locale);
	return censusBreak ? { ...base, censusBreak } : base;
}

function formatBasisForLocale(basis: string, locale: Locale): string {
	if (locale === "de") return basis;
	const match = /^(?:Zensus|Volkszählung)\s+(\d{4})$/i.exec(basis.trim());
	if (match) return fill(copy[locale].financeStats.censusBreakYearFallback, { year: match[1] });
	return basis;
}

function joinNaturalList(items: readonly string[], locale: Locale): string {
	if (items.length <= 1) return items[0] ?? "";
	const conj = copy[locale].ui.listConjunction;
	if (items.length === 2) return `${items[0]}${conj}${items[1]}`;
	return `${items.slice(0, -1).join(", ")}${conj}${items[items.length - 1]}`;
}

/**
 * Build the Method page's per-capita body text from the released population
 * figures so census bases and switchover years come from data rather than
 * hard-coded copy.
 */
export function buildPerCapitaMethodBody(population: Population, locale: Locale): string {
	const sec = copy[locale].pages.method.perCapitaSection;
	const sorted = [...population.figures].sort((a, b) => a.reference_date.localeCompare(b.reference_date));
	const segments: Array<{ basis: string; firstYear: number }> = [];
	for (const fig of sorted) {
		const basis = fig.basis?.trim();
		if (!basis) continue;
		const year = Number.parseInt(fig.reference_date.slice(0, 4), 10);
		if (segments.length === 0 || segments[segments.length - 1].basis !== basis) {
			segments.push({ basis, firstYear: year });
		}
	}

	const parts = [fill(sec.body, { limit: formatEuroExact(MIN_PER_CAPITA_EUR, locale) })];
	if (segments.length >= 2) {
		const bases = segments.map((s) => formatBasisForLocale(s.basis, locale)).join(" → ");
		const switchYears = segments
			.slice(1)
			.map((s) => String(s.firstYear))
			.filter((y) => y !== "NaN");
		parts.push(
			fill(sec.censusBreakClause, {
				bases,
				years: joinNaturalList(switchYears, locale),
			}),
		);
	}
	parts.push(sec.spaNote);
	return parts.join(" ");
}
