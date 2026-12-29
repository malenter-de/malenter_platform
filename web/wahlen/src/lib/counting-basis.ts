// Pure zero-arithmetic model builder for the unified CountingBasis component
// (Concept 3.8 & 3.9). Produces one of the three fixed reader-facing counting
// basis texts, names larger reference areas in the pooled-postal explanation
// without hardcoding any area name, and attaches alliance explanations (such
// as CDU/CSU) from the API wherever that name appears in the card.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { Basis } from "./api/client.ts";
import { joinList } from "./finding-sentences.ts";
import { annotateTextWithTerms, type PageTermTracker, type TermTextSegment } from "./terms.ts";

export type CountingBasisKind = "all" | "ballot_box" | "unknown" | "mixed";

export interface CountingBasisModel {
	readonly basis: Basis;
	readonly kind: CountingBasisKind;
	readonly prefix: string;
	readonly shortLabel: string;
	readonly toggleLabel: string;
	readonly explanation: string;
	readonly explanationSegments?: readonly TermTextSegment[];
	readonly extraNotes: readonly {
		readonly text: string;
		readonly segments?: readonly TermTextSegment[];
	}[];
}

export function buildCountingBasisModel(params: {
	readonly basis: Basis;
	readonly hasMixedBases?: boolean;
	readonly scope?: "places" | "elections";
	readonly municipalityName: string;
	readonly referenceAreaNames?: readonly string[];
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
		allianceNotes = [],
		locale,
		termTracker,
	} = params;
	const b = copy[locale].findings.basis;

	let kind: CountingBasisKind;
	let shortLabel: string;
	let explanation: string;

	if (hasMixedBases) {
		kind = "mixed";
		shortLabel = b.labelMixed;
		explanation = scope === "elections" ? b.textMixedElections : b.textMixed;
	} else if (basis === "all") {
		kind = "all";
		shortLabel = b.labelAll;
		explanation = b.textAll;
	} else if (basis === "ballot_box") {
		kind = "ballot_box";
		shortLabel = b.labelBallotBox;
		explanation =
			referenceAreaNames.length > 0
				? fill(b.textBallotBoxWithRefs, {
						municipality: municipalityName,
						references: joinList(referenceAreaNames, locale),
					})
				: fill(b.textBallotBox, { municipality: municipalityName });
	} else if (basis === "without_postal") {
		kind = "ballot_box";
		shortLabel = b.labelBallotBox;
		explanation = b.textWithoutPostal;
	} else {
		kind = "unknown";
		shortLabel = b.labelUnknown;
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
		prefix: b.prefix,
		shortLabel,
		toggleLabel: b.whatDoesItMean,
		explanation,
		explanationSegments: termTracker ? annotateTextWithTerms(explanation, termTracker) : undefined,
		extraNotes,
	};
}
