// Neutral headline leader sentence for time-series views (History, Place, Start)
// built strictly from read-API `SeriesContestFindings` (spec 0.3.5, using
// `findings.basis` so a basis is named only when every election shares it).
// Zero arithmetic, zero sorting, and zero hardcoded names.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import type { ElectionKind, ReferenceSeries, SeriesBasis, SeriesContestFindings, SeriesLeader } from "./api/client.ts";
import { formatCount } from "./format.ts";
import { joinList, joinSentences, renderTemplate, type SentenceModel, withFindingKey } from "./sentence-format.ts";
import type { PageTermTracker } from "./terms.ts";

export interface SeriesFindingSentences {
	readonly led: SentenceModel | null;
}

const isBallotBoxOnly = (basis: SeriesBasis): boolean => basis === "ballot_box" || basis === "without_postal";

function leaderDisplayName(leader: Pick<SeriesLeader, "party" | "printed_name">): string {
	return leader.printed_name ?? leader.party?.short_name ?? leader.party?.name ?? "";
}

function formatYearTokens(
	elections: readonly { readonly year: number; readonly tied: boolean }[],
	locale: Locale,
): string {
	const suffix = copy[locale].findings.sentences.seriesLedTiedSuffix;
	return joinList(
		elections.map((el) => `${el.year}${el.tied ? suffix : ""}`),
		locale,
	);
}

function buildLedSentence(
	findings: SeriesContestFindings,
	basis: SeriesBasis,
	locale: Locale,
	termTracker?: PageTermTracker,
): SentenceModel | null {
	if (findings.led.length === 0 || findings.elections_count === 0) return null;
	const s = copy[locale].findings.sentences;
	const dataLang = locale === "de" ? undefined : "de";
	const bb = isBallotBoxOnly(basis);
	const { led, elections_count: total } = findings;

	if (led.length === 1 && led[0].count === total && !led[0].elections.some((e) => e.tied)) {
		return renderTemplate(
			bb ? s.seriesLedAllBallotBox : s.seriesLedAll,
			{
				party: { text: leaderDisplayName(led[0]), strong: true, lang: dataLang },
				total: { text: formatCount(total, locale) },
			},
			termTracker,
		);
	}

	const parts: SentenceModel[] = [];
	for (const [idx, entry] of led.entries()) {
		const name = leaderDisplayName(entry);
		if (idx === 0) {
			const tpl =
				entry.count > 1
					? bb
						? s.seriesLedFirstBallotBox
						: s.seriesLedFirst
					: bb
						? s.seriesLedFirstSingleBallotBox
						: s.seriesLedFirstSingle;
			parts.push(
				renderTemplate(
					tpl,
					{
						party: { text: name, strong: true, lang: dataLang },
						count: { text: formatCount(entry.count, locale) },
						total: { text: formatCount(total, locale) },
						years: { text: formatYearTokens(entry.elections, locale) },
					},
					termTracker,
				),
			);
		} else {
			const tpl = entry.elections.length <= 3 ? s.seriesLedOtherYears : s.seriesLedOtherCount;
			parts.push(
				renderTemplate(
					tpl,
					{
						party: { text: name, strong: true, lang: dataLang },
						count: { text: formatCount(entry.count, locale) },
						years: { text: formatYearTokens(entry.elections, locale) },
					},
					termTracker,
				),
			);
		}
	}

	return joinSentences(parts);
}

/** Build the single neutral leader sentence for a contest series (never names a basis on mixed series). */
export function buildSeriesFindingsSentences(params: {
	readonly findings: SeriesContestFindings | null | undefined;
	readonly referenceSeries?: readonly ReferenceSeries[];
	readonly contest: SeriesContestFindings["contest"];
	readonly orderedSlugs: readonly string[];
	readonly basis: SeriesBasis;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
	readonly omitBasisPhrase?: boolean;
	readonly areaKey?: string;
	readonly kind?: ElectionKind;
}): SeriesFindingSentences {
	const {
		findings,
		contest,
		basis,
		locale,
		termTracker,
		omitBasisPhrase = false,
		areaKey = "municipality",
		kind = "federal",
	} = params;
	if (!findings) return { led: null };

	const phraseBasis: SeriesBasis = omitBasisPhrase ? "all" : basis;
	const span = `${findings.first.election}..${findings.last.election}`;
	const keyPrefix = `finding:${areaKey}:${kind}:${contest}:${span}`;
	const led = withFindingKey(buildLedSentence(findings, phraseBasis, locale, termTracker), `${keyPrefix}:led`);
	return { led };
}
