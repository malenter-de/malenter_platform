// Pure domain helpers for joining budget figures with the separate
// `bevoelkerung` population dataset by fiscal year and official reference date.
// Touches no filesystem or network; reads wording from src/copy/ only.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import type { FiscalYear, Population, PopulationFigure } from "./api/index.ts";
import {
	formatDate,
	formatEuroCents,
	formatEuroExact,
	formatInteger,
	formatSignedChangeExact,
	formatSignedEuroCents,
} from "./format.ts";
import { fill, tokenize } from "./text.ts";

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

/** Pre-formatted one-sentence attribution parts (keeping publisher separable for `lang="de"` on English pages). */
export interface PerCapitaNoteProps {
	beforePublisher: string;
	publisher: string;
	publisherLang: string | undefined;
	afterPublisher: string;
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
	const roundedAbs =
		Number.isInteger(amountEur) && Number.isInteger(denominator.residents)
			? Math.floor((Math.abs(amountEur) * 2 + denominator.residents) / (denominator.residents * 2))
			: Math.floor(Math.abs(quotient) + 0.5);
	const roundedEur = roundedAbs === 0 ? 0 : amountEur < 0 ? -roundedAbs : roundedAbs;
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

/** Whether a sequence of population figures crosses a census continuation break (distinct non-null `basis` values). */
export function hasCensusBreak(figures: readonly PopulationFigure[]): boolean {
	const bases = new Set(figures.map((f) => f.basis).filter((b): b is string => b !== null && b.trim() !== ""));
	return bases.size > 1;
}

function splitPublisherSentence(
	template: string,
	values: Record<string, string | number>,
	publisher: string,
	locale: Locale,
): PerCapitaNoteProps {
	let beforePublisher = "";
	let afterPublisher = "";
	let seenPublisher = false;
	for (const part of tokenize(template)) {
		if (part.kind === "text") {
			if (seenPublisher) afterPublisher += part.value;
			else beforePublisher += part.value;
		} else if (part.key === "publisher") {
			seenPublisher = true;
		} else {
			const val = String(values[part.key] ?? "");
			if (seenPublisher) afterPublisher += val;
			else beforePublisher += val;
		}
	}
	return {
		beforePublisher,
		publisher,
		publisherLang: locale === "de" ? undefined : "de",
		afterPublisher,
	};
}

/** Build the one-sentence attribution for a single-year page (names day, count, publisher and licence). */
export function buildPerCapitaSourceNote(
	population: Population,
	denominator: ResolvedDenominator,
	locale: Locale,
): PerCapitaNoteProps {
	const pc = copy[locale].perCapita;
	const template = denominator.isFallbackDate ? pc.sourceSentenceFallback : pc.sourceSentenceExact;
	return splitPublisherSentence(
		template,
		{
			date: formatDate(denominator.referenceDate, locale),
			residents: formatInteger(denominator.residents, locale),
			licence: population.source.licence,
		},
		population.source.publisher,
		locale,
	);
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
	const anyFallback = usedDenominators.some((d) => d.isFallbackDate);
	const pc = copy[locale].perCapita;
	const template = anyFallback ? pc.sourceSentenceMultiYearFallback : pc.sourceSentenceMultiYear;
	return splitPublisherSentence(
		template,
		{
			date: formatDate(newest.referenceDate, locale),
			residents: formatInteger(newest.residents, locale),
			licence: population.source.licence,
		},
		population.source.publisher,
		locale,
	);
}
