// Single module turning read-API `findings` into neutral headline sentences in
// German and English from copy templates. Zero arithmetic, zero sorting, and
// zero hardcoded municipality, party, year, or reference-area names.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill, tokenize } from "../shared/text.ts";
import type {
	Basis,
	ContestFindings,
	ElectionRef,
	ElectionReference,
	FindingAgainstArea,
	FindingChange,
	FindingOption,
	PlacesContestFindings,
	Turnout,
} from "./api/client.ts";
import { formatCount, formatPercent, formatSharePercent, formatSignedDecimal } from "./format.ts";
import {
	buildCouncilSentence,
	formatSpreadEndpoints,
	joinList,
	joinSentences,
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

export interface ContestSentences {
	readonly headline: SentenceModel | null;
	readonly turnout: SentenceModel | null;
	readonly against: readonly SentenceModel[];
}

export interface PlaceResultSentences {
	readonly lead: SentenceModel | null;
	readonly change: SentenceModel | null;
	readonly against: readonly SentenceModel[];
}

const optionLabel = (opt: Pick<FindingOption, "printed_short" | "printed_name">): string =>
	opt.printed_short ?? opt.printed_name;

type AgainstEntryItem = FindingAgainstArea["most_above"][number];

const againstItemLabel = (item: AgainstEntryItem, locale: Locale): string => {
	const own = optionLabel(item.option);
	if (item.against_name && item.against_name !== own) {
		return fill(copy[locale].findings.sentences.againstAlias, { own, ref: item.against_name });
	}
	return own;
};

const isBallotBoxOnly = (basis: Basis): boolean => basis === "ballot_box" || basis === "without_postal";

function buildMostVotesClause(
	mostVotes: readonly FindingOption[],
	basis: Basis,
	locale: Locale,
	termTracker?: PageTermTracker,
): SentenceModel | null {
	if (mostVotes.length === 0) return null;
	const s = copy[locale].findings.sentences;
	const dataLang = locale === "de" ? undefined : "de";
	const bb = isBallotBoxOnly(basis);
	const first = mostVotes[0];
	const names = joinList(mostVotes.map(optionLabel), locale);
	const isTie = mostVotes.length > 1;

	if (first.share_percent !== null) {
		const share = formatSharePercent(first.share_percent, first.votes, locale);
		const tpl = isTie ? (bb ? s.mostVotesTieBallotBox : s.mostVotesTie) : bb ? s.mostVotesBallotBox : s.mostVotes;
		return renderTemplate(
			tpl,
			{
				party: { text: names, strong: true, lang: dataLang },
				parties: { text: names, strong: true, lang: dataLang },
				share: { text: share, strong: true },
			},
			termTracker,
		);
	}

	if (first.votes !== null) {
		const te = copy[locale].election;
		const votes = `${formatCount(first.votes, locale)}\u00A0${first.votes === 1 ? te.voteSingular : te.votesUnit}`;
		const tpl = isTie
			? bb
				? s.mostVotesTieBallotBoxVotesOnly
				: s.mostVotesTieVotesOnly
			: bb
				? s.mostVotesBallotBoxVotesOnly
				: s.mostVotesVotesOnly;
		return renderTemplate(
			tpl,
			{
				party: { text: names, strong: true, lang: dataLang },
				parties: { text: names, strong: true, lang: dataLang },
				votes: { text: votes, strong: true },
			},
			termTracker,
		);
	}

	return null;
}

function buildChangeClauses(
	findings: ContestFindings,
	refLabel: string | null,
	locale: Locale,
	termTracker?: PageTermTracker,
): readonly SentenceModel[] {
	if (findings.change_state === "not_compared") return [];
	const s = copy[locale].findings.sentences;
	const dataLang = locale === "de" ? undefined : "de";
	const namesOf = (items: readonly FindingChange[]) =>
		joinList(
			items.map((i) => optionLabel(i.option)),
			locale,
		);
	const parts: SentenceModel[] = [];

	if (findings.largest_gain.length > 0) {
		parts.push(
			renderTemplate(
				refLabel ? s.largestGainSince : s.largestGainPlain,
				{
					ref: { text: refLabel ?? "" },
					party: { text: namesOf(findings.largest_gain), strong: true, lang: dataLang },
					points: { text: formatSignedDecimal(findings.largest_gain[0].points, locale) },
				},
				termTracker,
			),
		);
	} else {
		parts.push(
			renderTemplate(refLabel ? s.noGainSince : s.noGainPlain, { ref: { text: refLabel ?? "" } }, termTracker),
		);
	}

	if (findings.largest_loss.length > 0) {
		parts.push(
			renderTemplate(
				s.largestLoss,
				{
					party: { text: namesOf(findings.largest_loss), strong: true, lang: dataLang },
					points: { text: formatSignedDecimal(findings.largest_loss[0].points, locale) },
				},
				termTracker,
			),
		);
	} else {
		parts.push(renderTemplate(s.noLoss, {}, termTracker));
	}

	return parts;
}

function buildAgainstSentences(
	findings: ContestFindings,
	basis: Basis,
	references: readonly ElectionReference[],
	locale: Locale,
	termTracker?: PageTermTracker,
	keyPrefix?: string,
): readonly SentenceModel[] {
	if (references.length === 0 || findings.against.length === 0) return [];
	const s = copy[locale].findings.sentences;
	const dataLang = locale === "de" ? undefined : "de";
	const bb = isBallotBoxOnly(basis);
	const againstByKey = new Map(findings.against.map((entry) => [entry.area_key, entry]));
	const out: SentenceModel[] = [];

	for (const ref of references) {
		const entry = againstByKey.get(ref.area.key);
		if (!entry || (entry.most_above.length === 0 && entry.most_below.length === 0)) continue;
		const areaName = ref.area.name[locale];
		const clauses: SentenceModel[] = [];

		if (entry.most_above.length > 0) {
			clauses.push(
				renderTemplate(
					bb ? s.againstAboveBallotBox : s.againstAboveAll,
					{
						area: { text: areaName },
						party: {
							text: joinList(
								entry.most_above.map((i) => againstItemLabel(i, locale)),
								locale,
							),
							strong: true,
							lang: dataLang,
						},
						points: { text: formatSignedDecimal(entry.most_above[0].points, locale) },
					},
					termTracker,
				),
			);
		} else {
			clauses.push(
				renderTemplate(bb ? s.againstNoAboveBallotBox : s.againstNoAboveAll, { area: { text: areaName } }, termTracker),
			);
		}

		if (entry.most_below.length > 0) {
			clauses.push(
				renderTemplate(
					s.againstBelow,
					{
						party: {
							text: joinList(
								entry.most_below.map((i) => againstItemLabel(i, locale)),
								locale,
							),
							strong: true,
							lang: dataLang,
						},
						points: { text: formatSignedDecimal(entry.most_below[0].points, locale) },
					},
					termTracker,
				),
			);
		} else {
			clauses.push(renderTemplate(s.againstNoBelow, {}, termTracker));
		}

		const joined = joinSentences(clauses);
		if (joined) {
			out.push(keyPrefix ? (withFindingKey(joined, `${keyPrefix}:against:${ref.area.key}`) ?? joined) : joined);
		}
	}

	return out;
}

/** Build headline, turnout-of-100, and larger-area comparison sentences for a municipality contest. */
export function buildContestSentences(params: {
	readonly findings: ContestFindings | null | undefined;
	readonly basis: Basis;
	readonly currentDate: string;
	readonly elections: readonly ElectionRef[];
	readonly references: readonly ElectionReference[];
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
	readonly includeAgainst?: boolean;
	readonly omitBasisPhrase?: boolean;
	readonly areaKey?: string;
	readonly electionSlug?: string;
	readonly contestKind?: string;
}): ContestSentences {
	const {
		findings,
		basis,
		currentDate,
		elections,
		references,
		locale,
		termTracker,
		includeAgainst = true,
		omitBasisPhrase = false,
		areaKey = "municipality",
		electionSlug = currentDate,
		contestKind = "contest",
	} = params;
	if (!findings) return { headline: null, turnout: null, against: [] };

	const phraseBasis: Basis = omitBasisPhrase ? "all" : basis;
	const keyPrefix = `finding:${areaKey}:${electionSlug}:${contestKind}`;
	const s = copy[locale].findings.sentences;
	const refLabel = resolveComparisonRefLabel(findings.compared_with, currentDate, elections, locale);
	const leadClauses: SentenceModel[] = [];
	const mostClause = buildMostVotesClause(findings.most_votes, phraseBasis, locale, termTracker);
	if (mostClause) leadClauses.push(mostClause);
	for (const clause of buildChangeClauses(findings, refLabel, locale, termTracker)) leadClauses.push(clause);

	const turnout =
		findings.turnout_of_100 !== null
			? withFindingKey(
					renderTemplate(
						s.turnoutOf100,
						{ count: { text: formatCount(findings.turnout_of_100, locale) } },
						termTracker,
					),
					`${keyPrefix}:turnout`,
				)
			: null;

	return {
		headline: withFindingKey(joinSentences(leadClauses), `${keyPrefix}:most_votes`),
		turnout,
		against: includeAgainst
			? buildAgainstSentences(findings, phraseBasis, references, locale, termTracker, keyPrefix)
			: [],
	};
}

/** Build headline sentences for a place's latest result beside the municipality and larger areas. */
export function buildPlaceResultSentences(params: {
	readonly electionTitle: string;
	readonly findings: ContestFindings | null | undefined;
	readonly basis: Basis;
	readonly municipalityName: string;
	readonly municipalityFindings: ContestFindings | null | undefined;
	readonly currentDate: string;
	readonly elections: readonly ElectionRef[];
	readonly references: readonly ElectionReference[];
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
	readonly omitBasisPhrase?: boolean;
	readonly placeSlug?: string;
	readonly electionSlug?: string;
	readonly contestKind?: string;
}): PlaceResultSentences {
	const {
		electionTitle,
		findings,
		basis,
		municipalityName,
		municipalityFindings,
		currentDate,
		elections,
		references,
		locale,
		termTracker,
		omitBasisPhrase = false,
		placeSlug = "place",
		electionSlug = currentDate,
		contestKind = "contest",
	} = params;
	if (!findings) return { lead: null, change: null, against: [] };

	const phraseBasis: Basis = omitBasisPhrase ? "all" : basis;
	const keyPrefix = `finding:${placeSlug}:${electionSlug}:${contestKind}`;
	const s = copy[locale].findings.sentences;
	const dataLang = locale === "de" ? undefined : "de";
	const bb = isBallotBoxOnly(phraseBasis);
	const leadParts: SentenceModel[] = [];

	if (findings.most_votes.length > 0 && findings.most_votes[0].share_percent !== null) {
		const first = findings.most_votes[0];
		const names = joinList(findings.most_votes.map(optionLabel), locale);
		const isTie = findings.most_votes.length > 1;
		const tpl = isTie
			? bb
				? s.placeMostVotesTieBallotBox
				: s.placeMostVotesTie
			: bb
				? s.placeMostVotesBallotBox
				: s.placeMostVotes;
		leadParts.push(
			renderTemplate(
				tpl,
				{
					election: { text: electionTitle },
					party: { text: names, strong: true, lang: dataLang },
					parties: { text: names, strong: true, lang: dataLang },
					share: { text: formatSharePercent(first.share_percent, first.votes, locale), strong: true },
				},
				termTracker,
			),
		);
	} else {
		const fallback = buildMostVotesClause(findings.most_votes, phraseBasis, locale, termTracker);
		if (fallback) leadParts.push(fallback);
	}

	if (municipalityFindings && municipalityFindings.most_votes.length > 0) {
		const mFirst = municipalityFindings.most_votes[0];
		if (mFirst.share_percent !== null) {
			const mNames = joinList(municipalityFindings.most_votes.map(optionLabel), locale);
			const mTie = municipalityFindings.most_votes.length > 1;
			const mTpl = mTie
				? bb
					? s.placeMunicipalityTieBallotBox
					: s.placeMunicipalityTieAll
				: bb
					? s.placeMunicipalityBallotBox
					: s.placeMunicipalityAll;
			leadParts.push(
				renderTemplate(
					mTpl,
					{
						municipality: { text: municipalityName, lang: dataLang },
						party: { text: mNames, lang: dataLang },
						parties: { text: mNames, lang: dataLang },
						share: { text: formatSharePercent(mFirst.share_percent, mFirst.votes, locale) },
					},
					termTracker,
				),
			);
		}
	}

	const refLabel = resolveComparisonRefLabel(findings.compared_with, currentDate, elections, locale);
	return {
		lead: withFindingKey(joinSentences(leadParts), `${keyPrefix}:most_votes`),
		change: withFindingKey(
			joinSentences(buildChangeClauses(findings, refLabel, locale, termTracker)),
			`${keyPrefix}:change`,
		),
		against: buildAgainstSentences(findings, phraseBasis, references, locale, termTracker, keyPrefix),
	};
}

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
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): SentenceModel | null {
	const { oneVoteMatters, validVotes, locale, termTracker } = params;
	if (!oneVoteMatters || validVotes === null) return null;
	return renderTemplate(
		copy[locale].findings.sentences.oneVoteMatters,
		{ valid: { text: formatCount(validVotes, locale) } },
		termTracker,
	);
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

/** Build the single turnout + small-numbers paragraph for a place's latest result card. */
export function buildPlaceTurnoutParagraph(params: {
	readonly turnout: Turnout;
	readonly oneVoteMatters: boolean;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
	readonly omitBasisPhrase?: boolean;
}): SentenceModel | null {
	const { turnout, oneVoteMatters, locale, termTracker, omitBasisPhrase = false } = params;
	const s = copy[locale].findings.sentences;
	const parts: SentenceModel[] = [];

	if (turnout.basis === "all" && turnout.turnout_percent !== null) {
		parts.push(
			renderTemplate(
				s.placeTurnoutAll,
				{ percent: { text: formatPercent(turnout.turnout_percent, locale) } },
				termTracker,
			),
		);
	} else if (turnout.basis === "all" && turnout.turnout_percent === null && turnout.turnout_reason) {
		parts.push(renderTemplate(turnout.turnout_reason[locale], {}, termTracker));
	} else if (isBallotBoxOnly(turnout.basis) && turnout.ballot_box_percent !== null) {
		parts.push(
			renderTemplate(
				omitBasisPhrase ? s.placeTurnoutAll : s.placeTurnoutBallotBox,
				{ percent: { text: formatPercent(turnout.ballot_box_percent, locale) } },
				termTracker,
			),
		);
	}
	if (turnout.with_card_percent !== null) {
		parts.push(
			renderTemplate(
				s.placeTurnoutWithCard,
				{ percent: { text: formatPercent(turnout.with_card_percent, locale) } },
				termTracker,
			),
		);
	}
	const oneVote = buildOneVoteSentence({ oneVoteMatters, validVotes: turnout.valid, locale, termTracker });
	if (oneVote) parts.push(oneVote);
	return joinSentences(parts);
}
