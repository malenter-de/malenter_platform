// Single module turning read-API `findings` into neutral sentences in German
// and English from copy templates (vanished parties, small-numbers note,
// places-led headline, and re-exported council/spread helpers).
// Zero arithmetic, zero sorting, and zero hardcoded names.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { tokenize } from "../shared/text.ts";
import type { Basis, FindingOption, PlacesContestFindings } from "./api/client.ts";
import { formatCount, formatSharePercent } from "./format.ts";
import {
	buildCouncilSentence,
	formatSpreadEndpoints,
	joinList,
	renderTemplate,
	resolveComparisonRefLabel,
	type SentenceModel,
	type SentenceRun,
	withFindingKey,
} from "./sentence-format.ts";
import { annotateTextWithTerms, type PageTermTracker } from "./terms.ts";

export {
	buildCouncilSentence,
	formatSpreadEndpoints,
	joinList,
	resolveComparisonRefLabel,
	type SentenceModel,
	type SentenceRun,
};

const optionLabel = (opt: Pick<FindingOption, "printed_short" | "printed_name">): string =>
	opt.printed_short ?? opt.printed_name;

const isBallotBoxOnly = (basis: Basis): boolean => basis === "ballot_box" || basis === "without_postal";

/** Build the sentence naming parties of >= 5% in the previous election that did not stand this time. */
export function buildVanishedSentence(params: {
	readonly gone: readonly FindingOption[];
	readonly refLabel: string | null;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): SentenceModel | null {
	const { gone, refLabel, locale, termTracker } = params;
	if (gone.length === 0) return null;
	const s = copy[locale].findings.sentences;
	const list = joinList(
		gone.map((opt) =>
			opt.share_percent === null
				? optionLabel(opt)
				: `${optionLabel(opt)} (${formatSharePercent(opt.share_percent, opt.votes, locale)})`,
		),
		locale,
	);
	// The compared election is named by its year, or by its title when both fall into one year.
	const since = refLabel !== null && /^\d{4}$/.test(refLabel) ? s.vanishedSince : s.vanishedSinceTitled;
	return renderTemplate(
		refLabel ? since : s.vanishedPlain,
		{ ref: { text: refLabel ?? "" }, list: { text: list } },
		termTracker,
	);
}

/** Build the small-numbers note when < 1,000 valid votes mean a single vote shifts the printed decimal. */
export function buildOneVoteSentence(params: {
	readonly oneVoteMatters: boolean;
	readonly validVotes: number | null;
	readonly placeName?: string | null;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): SentenceModel | null {
	const { oneVoteMatters, validVotes, placeName = null, locale, termTracker } = params;
	if (!oneVoteMatters || validVotes === null) return null;
	const s = copy[locale].findings.sentences;
	const dataLang = locale === "de" ? undefined : "de";
	if (placeName) {
		return renderTemplate(
			s.oneVoteMattersPlace,
			{
				place: { text: placeName, lang: dataLang },
				valid: { text: formatCount(validVotes, locale) },
			},
			termTracker,
		);
	}
	return renderTemplate(s.oneVoteMatters, { valid: { text: formatCount(validVotes, locale) } }, termTracker);
}

/** Build the headline sentence across all places for PlacesStripChart from `places_findings`. */
export function buildPlacesLedSentence(params: {
	readonly placesFindings: PlacesContestFindings | null | undefined;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
	readonly omitBasisPhrase?: boolean;
	readonly electionSlug?: string;
}): SentenceModel | null {
	const { placesFindings, locale, termTracker, omitBasisPhrase = false, electionSlug = "latest" } = params;
	if (!placesFindings || placesFindings.led.length === 0 || placesFindings.places_count === 0) return null;

	const s = copy[locale].findings.sentences;
	const dataLang = locale === "de" ? undefined : "de";
	const bb = !omitBasisPhrase && isBallotBoxOnly(placesFindings.basis);
	const { led, places_count: total } = placesFindings;
	const findingKey = `finding:places:${electionSlug}:${placesFindings.contest}:led`;

	if (led.length === 1 && led[0].count === total && !led[0].places.some((p) => p.tied)) {
		return withFindingKey(
			renderTemplate(
				bb ? s.placesLedAllBallotBox : s.placesLedAll,
				{
					party: { text: optionLabel(led[0]), strong: true, lang: dataLang },
					count: { text: formatCount(total, locale) },
				},
				termTracker,
			),
			findingKey,
		);
	}

	const runs: SentenceRun[] = [];
	const plainParts: string[] = [];
	const appendText = (text: string) => {
		plainParts.push(text);
		runs.push(termTracker ? { text, segments: annotateTextWithTerms(text, termTracker) } : { text });
	};

	for (const token of tokenize(bb ? s.placesLedPrefixBallotBox : s.placesLedPrefix)) {
		if (token.kind === "text") {
			appendText(token.value);
		} else if (token.key === "parts") {
			for (const [idx, entry] of led.entries()) {
				if (idx > 0) appendText(s.listComma);
				const placeNames = entry.places.map((p) => (p.tied ? `${p.name}${s.placesLedTiedSuffix}` : p.name));
				const entryTpl =
					idx === 0 && entry.count > 1
						? s.placesLedOfTotal
						: entry.places.length <= 2
							? s.placesLedInPlaces
							: s.placesLedInCount;
				const rendered = renderTemplate(
					entryTpl,
					{
						party: { text: optionLabel(entry), strong: true, lang: dataLang },
						count: { text: formatCount(entry.count, locale) },
						total: { text: formatCount(total, locale) },
						places: { text: joinList(placeNames, locale), lang: dataLang },
					},
					termTracker,
				);
				for (const r of rendered.runs) runs.push(r);
				plainParts.push(rendered.plainText);
			}
		}
	}

	return { runs, plainText: plainParts.join(""), findingKey };
}
