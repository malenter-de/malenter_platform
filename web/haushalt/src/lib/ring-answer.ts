// Factual read-off sentence above every ring picture (hh-ui-ring Req 4):
// reads off total, largest part and its share from the exact figures shown in
// LevelExplorer, names planned or actual, never judges, and handles one part,
// tied top parts, negative total, zero total, and no figure at all cleanly.
// Uses structured runs so German unit names keep lang="de" on English pages.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import type { GlossaryTermId } from "../i18n/routes.ts";
import { formatEuroShort, formatPartShare } from "./format.ts";
import { annotateTextWithTerms, createSectionTermTracker, type TermPopoverData } from "./terms.ts";
import { fill, tokenize } from "./text.ts";

export type RingAnswerMeasure = "expenses" | "income" | "interest";
export type RingAnswerMode = "planned" | "actual" | "provisional";

export interface RingAnswerRun {
	text: string;
	lang?: string;
	term?: TermPopoverData;
}

export interface RingAnswerSentence {
	text: string;
	runs: readonly RingAnswerRun[];
}

export interface RingAnswerPart {
	label: string;
	labelLang?: string;
	amount: number | null;
	shareLabel?: string;
	share?: number;
	reported?: boolean;
	/** A computed rest of several lines: no line of the document, so it can never be named the largest one. */
	isRest?: boolean;
}

export interface BuildRingAnswerInput {
	locale: Locale;
	fiscalYear: number;
	isActual: boolean;
	/** True when the actual figures come from a budget plan's preliminary result column, not annual accounts. */
	isProvisional?: boolean;
	measure: RingAnswerMeasure;
	total: number | null;
	parts: readonly RingAnswerPart[];
	/** Optional section prefix for annotating "vorläufiges Ergebnis" / "provisional result" as a Term popover. */
	termSectionPrefix?: string;
}

/** Fill a template and keep the language of each value, so a German name on an English page stays marked. */
export function buildRuns(
	template: string,
	values: Readonly<Record<string, string | number>>,
	langs: Readonly<Record<string, string | undefined>> = {},
): RingAnswerSentence {
	const runs: RingAnswerRun[] = [];
	const push = (text: string, lang?: string) => {
		if (!text) return;
		const prev = runs[runs.length - 1];
		if (prev && prev.lang === lang) {
			prev.text += text;
		} else {
			runs.push(lang ? { text, lang } : { text });
		}
	};
	for (const token of tokenize(template)) {
		if (token.kind === "text") {
			push(token.value);
		} else {
			const val = values[token.key];
			if (val !== undefined) {
				push(String(val), langs[token.key]);
			}
		}
	}
	return {
		text: runs.map((r) => r.text).join(""),
		runs,
	};
}

const PROVISIONAL_TERM_ONLY: ReadonlySet<GlossaryTermId> = new Set<GlossaryTermId>(["vorlaeufiges-ergebnis"]);

function annotateProvisionalRuns(
	sentence: RingAnswerSentence,
	locale: Locale,
	sectionPrefix: string | undefined,
): RingAnswerSentence {
	if (!sectionPrefix) return sentence;
	const tracker = createSectionTermTracker(locale, sectionPrefix);
	const out: RingAnswerRun[] = [];
	for (const run of sentence.runs) {
		if (run.lang || run.term) {
			out.push(run);
			continue;
		}
		const segs = annotateTextWithTerms(run.text, tracker, PROVISIONAL_TERM_ONLY);
		for (const seg of segs) {
			if (seg.kind === "text") {
				out.push({ text: seg.value });
			} else {
				out.push({
					text: `${seg.term.leadingPunct ?? ""}${seg.term.label}${seg.term.trailingPunct ?? ""}`,
					term: seg.term,
				});
			}
		}
	}
	return { text: sentence.text, runs: out };
}

/**
 * Build the factual one-sentence answer standing directly above a ring picture.
 * Every number comes strictly from the figures already shown in the ring/list
 * and uses `formatPartShare` so its percentage always matches both ring and list.
 */
export function buildRingAnswerSentence(input: BuildRingAnswerInput): RingAnswerSentence {
	const { locale, fiscalYear, isActual, isProvisional = false, measure, total, parts, termSectionPrefix } = input;
	const a = copy[locale].explorer.answer;
	const provisional = isActual && isProvisional;
	const mode: RingAnswerMode = !isActual ? "planned" : provisional ? "provisional" : "actual";
	const basisWord = !isActual ? a.basisPlanned : provisional ? a.basisProvisional : a.basisActual;
	const basisAdj = !isActual ? a.basisAdjPlanned : provisional ? a.basisAdjProvisional : a.basisAdjActual;
	const wrap = (sentence: RingAnswerSentence): RingAnswerSentence =>
		provisional ? annotateProvisionalRuns(sentence, locale, termSectionPrefix) : sentence;
	const reportedParts = parts.filter((p): p is RingAnswerPart & { amount: number } => {
		return p.reported !== false && p.amount !== null && Number.isFinite(p.amount);
	});

	// 1. No figure at all.
	if (total === null || !Number.isFinite(total) || (parts.length > 0 && reportedParts.length === 0)) {
		return wrap(
			buildRuns(a.noFigure, {
				year: fiscalYear,
				basisAdj,
			}),
		);
	}

	const totalStr = formatEuroShort(total, locale);

	// 2. Negative total: pure factual read-off without a misleading share percentage.
	if (total < 0) {
		if (reportedParts.length === 1) {
			const only = reportedParts[0];
			return wrap(
				buildRuns(
					a.negativeSingle,
					{
						year: fiscalYear,
						basis: basisWord,
						total: totalStr,
						part: only.label,
					},
					{ part: only.labelLang },
				),
			);
		}
		if (reportedParts.length > 1) {
			return wrap(
				buildRuns(a.negativeMany, {
					year: fiscalYear,
					basis: basisWord,
					total: totalStr,
					count: reportedParts.length,
				}),
			);
		}
		return wrap(
			buildRuns(a.negativePlain, {
				year: fiscalYear,
				basis: basisWord,
				total: totalStr,
			}),
		);
	}

	// 3. Zero total (and no positive parts).
	const positiveParts = reportedParts.filter((p) => p.amount > 0).sort((x, y) => y.amount - x.amount);
	const hasNegativePart = reportedParts.some((p) => p.amount < 0);
	if (total === 0 && positiveParts.length === 0) {
		return wrap(
			buildRuns(a.zero[measure], {
				year: fiscalYear,
				basisAdj,
				total: totalStr,
			}),
		);
	}

	// 4. Single reported part with positive total (no negative offset).
	if (parts.length === 1 && positiveParts.length === 1) {
		const only = positiveParts[0];
		const shareStr = only.shareLabel ?? formatPartShare(only.share ?? 1, locale);
		return wrap(
			buildRuns(
				a.single[measure][mode],
				{
					year: fiscalYear,
					total: totalStr,
					part: only.label,
					share: shareStr,
				},
				{ part: only.labelLang },
			),
		);
	}

	// 5. Multiple parts with at least one positive part.
	const namedParts = positiveParts.filter((p) => !p.isRest);
	const restIsLargest = positiveParts.some((p) => p.isRest && p.amount > (namedParts[0]?.amount ?? 0));
	if (namedParts.length >= 1 && !restIsLargest) {
		const top = namedParts[0];
		const tiedTop = namedParts.filter((p) => p.amount === top.amount);

		// When negative rows exist (e.g. reimbursements or prior-year corrections),
		// positive-base shares do not apply to the net total, so state the largest
		// item's euro amount alongside the net total instead of "X % of net total".
		if (hasNegativePart) {
			const amountStr = formatEuroShort(top.amount, locale);
			if (tiedTop.length >= 3) {
				return wrap(
					buildRuns(
						a.tiedManyWithNegative[measure][mode],
						{
							year: fiscalYear,
							total: totalStr,
							count: tiedTop.length,
							partA: top.label,
							amount: amountStr,
						},
						{ partA: top.labelLang },
					),
				);
			}
			if (tiedTop.length === 2) {
				const second = tiedTop[1];
				return wrap(
					buildRuns(
						a.tiedWithNegative[measure][mode],
						{
							year: fiscalYear,
							total: totalStr,
							partA: top.label,
							partB: second.label,
							amount: amountStr,
						},
						{ partA: top.labelLang, partB: second.labelLang },
					),
				);
			}
			return wrap(
				buildRuns(
					a.largestWithNegative[measure][mode],
					{
						year: fiscalYear,
						total: totalStr,
						part: top.label,
						amount: amountStr,
					},
					{ part: top.labelLang },
				),
			);
		}

		const shareStr = top.shareLabel ?? formatPartShare(top.share ?? (total > 0 ? top.amount / total : 0), locale);

		// Three or more equal top parts.
		if (tiedTop.length >= 3) {
			return wrap(
				buildRuns(
					a.tiedMany[measure][mode],
					{
						year: fiscalYear,
						total: totalStr,
						count: tiedTop.length,
						partA: top.label,
						share: shareStr,
					},
					{ partA: top.labelLang },
				),
			);
		}

		// Exact two-way euro tie at the top.
		if (tiedTop.length === 2) {
			const second = tiedTop[1];
			return wrap(
				buildRuns(
					a.tied[measure][mode],
					{
						year: fiscalYear,
						total: totalStr,
						partA: top.label,
						partB: second.label,
						share: shareStr,
					},
					{ partA: top.labelLang, partB: second.labelLang },
				),
			);
		}

		return wrap(
			buildRuns(
				a.largest[measure][mode],
				{
					year: fiscalYear,
					total: totalStr,
					part: top.label,
					share: shareStr,
				},
				{ part: top.labelLang },
			),
		);
	}

	// No part to name: none is printed, or the computed rest is larger than every printed one.
	return wrap(
		buildRuns(fill(a.totalOnly[measure][mode], {}), {
			year: fiscalYear,
			total: totalStr,
		}),
	);
}
