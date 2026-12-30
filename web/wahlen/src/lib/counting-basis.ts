// Pure zero-arithmetic model builder for the unified CountingBasis component
// (Concept §5 & P1 Req 5). Silent when all votes are counted normally; surfaces
// an exception at most once per page with the municipality's strongest party
// pair from the API answers (polling-station vs. total share) when available.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { Basis, ContestResult, ElectionDetail } from "./api/client.ts";
import { joinList } from "./finding-sentences.ts";
import { formatSharePercent } from "./format.ts";
import { annotateTextWithTerms, type PageTermTracker, type TermTextSegment } from "./terms.ts";

export type CountingBasisKind = "all" | "ballot_box" | "unknown" | "mixed";

export interface CountingBasisExamplePair {
	readonly party: string;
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
		ballotBoxShare: formatSharePercent(bbOpt.share_percent, bbOpt.votes, locale),
		totalShare: formatSharePercent(strongest.share_percent, strongest.votes, locale),
	};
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
		const example = examplePair
			? fill(b.textBallotBoxExample, {
					municipality: municipalityName,
					party: examplePair.party,
					ballotBoxShare: examplePair.ballotBoxShare,
					totalShare: examplePair.totalShare,
				})
			: b.textBallotBoxDiffFallback;
		const tail =
			referenceAreaNames.length > 0
				? fill(b.textBallotBoxTailWithRefs, {
						municipality: municipalityName,
						references: joinList(referenceAreaNames, locale),
					})
				: fill(b.textBallotBoxTail, { municipality: municipalityName });
		explanation = `${lead} ${example} ${tail}`;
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
