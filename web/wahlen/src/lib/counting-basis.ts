// Pure zero-arithmetic model builder for the unified CountingBasis component
// (Concept §5 & P1 Req 5). Silent when all votes are counted normally; surfaces
// an exception at most once per page with the municipality's strongest party
// pair from the API answers (polling-station vs. total share) when available.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { Basis, ContestResult, ElectionDetail, ElectionReference, OptionResult } from "./api/client.ts";
import { joinList } from "./finding-sentences.ts";
import { formatSharePercent } from "./format.ts";
import { annotateTextWithTerms, type PageTermTracker, type TermTextSegment } from "./terms.ts";

export type CountingBasisKind = "all" | "ballot_box" | "unknown" | "mixed";

export interface CountingBasisExamplePair {
	readonly party: string;
	readonly partyKey?: string | null;
	readonly ballotBoxShare: string;
	readonly totalShare: string;
}

export interface CountingBasisModel {
	readonly basis: Basis;
	readonly kind: CountingBasisKind;
	readonly visible: boolean;
	readonly summaryText: string;
	readonly toggleLabel: string;
	readonly explanation: string;
	readonly explanationSegments?: readonly TermTextSegment[];
	readonly extraNotes: readonly {
		readonly text: string;
		readonly segments?: readonly TermTextSegment[];
	}[];
}

/**
 * Derive the municipality's strongest party's polling-station vs. total share pair
 * directly from the validated ElectionDetail answers (zero arithmetic).
 */
export function extractBallotBoxExamplePair(
	detail: ElectionDetail | undefined,
	activeContest: Pick<ContestResult, "kind"> | null | undefined,
	locale: Locale,
): CountingBasisExamplePair | undefined {
	if (!detail || detail.result.length === 0 || detail.ballot_box_result.length === 0) return undefined;
	const targetKind = activeContest?.kind;
	const totalContest =
		(targetKind ? detail.result.find((c) => c.kind === targetKind) : undefined) ??
		detail.result.find((c) => c.leads) ??
		detail.result[0];
	if (!totalContest) return undefined;
	const ballotBoxContest = detail.ballot_box_result.find((c) => c.kind === totalContest.kind);
	if (!ballotBoxContest) return undefined;
	const strongest = totalContest.options[0];
	if (!strongest || strongest.share_percent === null) return undefined;
	const bbOpt = ballotBoxContest.options.find((opt) =>
		strongest.party_key ? opt.party_key === strongest.party_key : opt.printed_name === strongest.printed_name,
	);
	if (!bbOpt || bbOpt.share_percent === null || bbOpt.share_percent === strongest.share_percent) return undefined;
	return {
		party: strongest.printed_short ?? strongest.printed_name,
		partyKey: strongest.party_key,
		ballotBoxShare: formatSharePercent(bbOpt.share_percent, bbOpt.votes, locale),
		totalShare: formatSharePercent(strongest.share_percent, strongest.votes, locale),
	};
}

/**
 * Build the hoisted CountingBasisModel for a single contest when its basis
 * departs from normal (`basis !== "all"`), so it renders above the first
 * finding sentence or figure it governs. Returns null when normal.
 */
export function buildHoistedContestBasis(params: {
	readonly contest: ContestResult | null | undefined;
	readonly detail: ElectionDetail;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): CountingBasisModel | null {
	const { contest, detail, locale, termTracker } = params;
	if (!contest || contest.turnout.basis === "all") return null;
	const referenceAreaNames = detail.references
		.filter((ref) =>
			contest.options.some((o) => o.against?.some((a) => a.area_key === ref.area.key && a.share_percent !== null)),
		)
		.map((ref) => ref.area.name[locale]);
	return buildCountingBasisModel({
		basis: contest.turnout.basis,
		municipalityName: detail.area.name,
		referenceAreaNames,
		examplePair: extractBallotBoxExamplePair(detail, contest, locale),
		locale,
		termTracker,
	});
}

/** Cut a printed reason into its sentences; the one place on this site that does. */
function splitSentences(text: string): string[] {
	return text
		.split(/(?<=[.!?])\s+/u)
		.map((s) => s.trim())
		.filter((s) => s !== "");
}

/**
 * Drop the sentences of `text` that `printed` already states; a text printed in full stays whole.
 * This only removes repetition: no meaning is read out of a sentence.
 */
export function withoutRepeatedSentences(text: string, printed: string): string {
	const kept = splitSentences(text).filter((s) => !printed.includes(s));
	return kept.length > 0 ? kept.join(" ") : text;
}

/** Merge bilingual reason strings sentence by sentence without duplicating overlapping clauses. */
export function mergeReasonTexts(texts: readonly string[]): string | null {
	const seen = new Set<string>();
	const parts: string[] = [];
	for (const raw of texts) {
		for (const sentence of splitSentences(raw)) {
			if (!seen.has(sentence)) {
				seen.add(sentence);
				parts.push(sentence);
			}
		}
	}
	return parts.length > 0 ? parts.join(" ") : null;
}

export function buildCountingBasisModel(params: {
	readonly basis: Basis;
	readonly hasMixedBases?: boolean;
	readonly scope?: "places" | "elections";
	readonly municipalityName: string;
	readonly referenceAreaNames?: readonly string[];
	readonly examplePair?: CountingBasisExamplePair;
	readonly allianceNotes?: readonly string[];
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): CountingBasisModel {
	const {
		basis,
		hasMixedBases = false,
		scope = "places",
		municipalityName,
		referenceAreaNames = [],
		examplePair,
		allianceNotes = [],
		locale,
		termTracker,
	} = params;
	const b = copy[locale].findings.basis;

	let kind: CountingBasisKind;
	let visible: boolean;
	let summaryText: string;
	let explanation: string;

	if (hasMixedBases) {
		kind = "mixed";
		visible = true;
		summaryText = scope === "elections" ? b.summaryMixedElections : b.summaryMixedPlaces;
		explanation = scope === "elections" ? b.textMixedElections : b.textMixed;
	} else if (basis === "all") {
		kind = "all";
		visible = false;
		summaryText = "";
		explanation = "";
	} else if (basis === "ballot_box") {
		kind = "ballot_box";
		visible = true;
		summaryText = b.summaryBallotBox;
		const lead = fill(b.textBallotBoxLead, { municipality: municipalityName });
		const tail =
			referenceAreaNames.length > 0
				? fill(b.textBallotBoxTailWithRefs, {
						areas: joinList([municipalityName, ...referenceAreaNames], locale),
					})
				: fill(b.textBallotBoxTail, { areas: municipalityName });
		explanation = examplePair
			? `${lead} ${tail} ${fill(b.textBallotBoxExample, {
					municipality: municipalityName,
					party: examplePair.party,
					ballotBoxShare: examplePair.ballotBoxShare,
					totalShare: examplePair.totalShare,
				})}`
			: `${lead} ${tail}`;
	} else if (basis === "without_postal") {
		kind = "ballot_box";
		visible = true;
		summaryText = b.summaryWithoutPostal;
		explanation = b.textWithoutPostal;
	} else {
		kind = "unknown";
		visible = true;
		summaryText = b.summaryUnknown;
		explanation = b.textUnknown;
	}

	const seen = new Set<string>();
	const extraNotes: { text: string; segments?: readonly TermTextSegment[] }[] = [];
	for (const note of allianceNotes) {
		const trimmed = note.trim();
		if (!trimmed || seen.has(trimmed)) continue;
		seen.add(trimmed);
		extraNotes.push({
			text: trimmed,
			segments: termTracker ? annotateTextWithTerms(trimmed, termTracker) : undefined,
		});
	}

	return {
		basis,
		kind,
		visible,
		summaryText,
		toggleLabel: b.whyLabel,
		explanation,
		explanationSegments: visible && termTracker ? annotateTextWithTerms(explanation, termTracker) : undefined,
		extraNotes,
	};
}

/**
 * Resolve the reader-facing note under a reference-area column.
 * On same-basis columns (carrying percentage-point differences), keeps the first
 * option reason (or `ref.reason` if none); on share-only different-basis columns
 * (`points === null`), merges all option reasons and `ref.reason` so neither the
 * counting-basis reason nor an alliance note such as CDU/CSU is lost.
 */
export function resolveReferenceAllianceNote(
	options: readonly OptionResult[],
	ref: ElectionReference,
	locale: Locale,
): string | null {
	const hasPoints = options.some((o) => o.against?.some((a) => a.area_key === ref.area.key && a.points !== null));
	if (hasPoints) {
		for (const opt of options) {
			const ag = opt.against?.find((a) => a.area_key === ref.area.key);
			if (ag?.reason) return ag.reason[locale];
		}
		return ref.reason ? ref.reason[locale] : null;
	}
	const reasonTexts: string[] = [];
	for (const opt of options) {
		const ag = opt.against?.find((a) => a.area_key === ref.area.key);
		if (ag && ag.share_percent !== null && ag.reason) reasonTexts.push(ag.reason[locale]);
	}
	if (ref.reason) reasonTexts.push(ref.reason[locale]);
	return mergeReasonTexts(reasonTexts);
}
