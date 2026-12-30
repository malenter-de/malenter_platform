// Pure zero-arithmetic view-model builder for the four glanceable fact tiles
// shown at the top of Start, Election, and Place result cards:
// 1. Most votes, 2. Turnout ("82 von 100" / "Im Wahllokal gewählt"),
// 3. Biggest gain since the compared election, 4. Biggest loss.
// A tile without a figure is absent; with one election only two remain.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { ContestResult, ElectionRef, FindingOption, Party } from "./api/client.ts";
import { resolveComparisonRefLabel } from "./finding-sentences.ts";
import { formatCount, formatPercent, formatSharePercent, formatSignedDecimal } from "./format.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";
import { annotateTextWithTerms, type PageTermTracker, type TermTextSegment } from "./terms.ts";

export type FactTileKind = "most_votes" | "turnout" | "largest_gain" | "largest_loss";

export interface FactTileParty {
	readonly name: string;
	readonly colourClass: string;
	readonly lang?: string;
}

export interface FactTileItem {
	readonly kind: FactTileKind;
	readonly findingKey: string;
	readonly label: string;
	readonly labelSegments?: readonly TermTextSegment[];
	readonly valueText: string | null;
	readonly parties: readonly FactTileParty[];
	readonly subText: string | null;
	readonly subSegments?: readonly TermTextSegment[];
}

const optionLabel = (opt: Pick<FindingOption, "printed_short" | "printed_name">): string =>
	opt.printed_short ?? opt.printed_name;

function mapTileParties(
	options: readonly Pick<FindingOption, "party_key" | "printed_short" | "printed_name">[],
	partyMap: ReadonlyMap<string, Party>,
	locale: Locale,
): readonly FactTileParty[] {
	const dataLang = locale === "de" ? undefined : "de";
	return options.map((opt) => ({
		name: optionLabel(opt),
		colourClass: resolvePartyColourClass(opt.party_key, partyMap),
		lang: dataLang,
	}));
}

/** Build the 0–4 glanceable fact tiles for a municipality or place contest. */
export function buildFactTiles(params: {
	readonly contest: ContestResult;
	readonly parties: readonly Party[];
	readonly elections: readonly ElectionRef[];
	readonly currentDate: string;
	readonly areaKey: string;
	readonly electionSlug: string;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): readonly FactTileItem[] {
	const { contest, parties, elections, currentDate, areaKey, electionSlug, locale, termTracker } = params;
	const t = copy[locale];
	const ft = t.findings.tiles;
	const partyMap = indexParties(parties);
	const findings = contest.findings;
	const keyPrefix = `finding:${areaKey}:${electionSlug}:${contest.kind}`;
	const tiles: FactTileItem[] = [];

	// 1. Most votes
	if (findings && findings.most_votes.length > 0) {
		const first = findings.most_votes[0];
		const isTie = findings.most_votes.length > 1;
		let subText: string | null = null;
		if (first.share_percent !== null) {
			const share = formatSharePercent(first.share_percent, first.votes, locale);
			subText = isTie ? fill(ft.eachValue, { value: share }) : share;
		} else if (first.votes !== null) {
			const unit = first.votes === 1 ? t.election.voteSingular : t.election.votesUnit;
			const votes = `${formatCount(first.votes, locale)}\u00A0${unit}`;
			subText = isTie ? fill(ft.eachValue, { value: votes }) : votes;
		}
		tiles.push({
			kind: "most_votes",
			findingKey: `${keyPrefix}:most_votes`,
			label: ft.mostVotes,
			labelSegments: termTracker ? annotateTextWithTerms(ft.mostVotes, termTracker) : undefined,
			valueText: null,
			parties: mapTileParties(findings.most_votes, partyMap, locale),
			subText,
		});
	}

	// 2. Turnout ("82 von 100" for full basis; "Im Wahllokal gewählt" for ballot-box / without-postal)
	const to = contest.turnout;
	const votersSub =
		to.voters !== null && to.entitled !== null
			? fill(ft.votersOfEntitled, {
					voters: formatCount(to.voters, locale),
					entitled: formatCount(to.entitled, locale),
				})
			: null;
	const of100 = to.turnout_of_100 ?? findings?.turnout_of_100 ?? null;

	if (to.basis === "all" && of100 !== null) {
		const sub = votersSub ?? (to.turnout_percent !== null ? formatPercent(to.turnout_percent, locale) : null);
		tiles.push({
			kind: "turnout",
			findingKey: `${keyPrefix}:turnout`,
			label: ft.turnoutAll,
			labelSegments: termTracker ? annotateTextWithTerms(ft.turnoutAll, termTracker) : undefined,
			valueText: fill(ft.of100, { count: formatCount(of100, locale) }),
			parties: [],
			subText: sub,
			subSegments: sub && termTracker ? annotateTextWithTerms(sub, termTracker) : undefined,
		});
	} else if (to.basis === "all" && to.turnout_percent !== null) {
		tiles.push({
			kind: "turnout",
			findingKey: `${keyPrefix}:turnout`,
			label: ft.turnoutAll,
			labelSegments: termTracker ? annotateTextWithTerms(ft.turnoutAll, termTracker) : undefined,
			valueText: formatPercent(to.turnout_percent, locale),
			parties: [],
			subText: votersSub,
			subSegments: votersSub && termTracker ? annotateTextWithTerms(votersSub, termTracker) : undefined,
		});
	} else if ((to.basis === "ballot_box" || to.basis === "without_postal") && to.ballot_box_percent !== null) {
		tiles.push({
			kind: "turnout",
			findingKey: `${keyPrefix}:turnout`,
			label: ft.turnoutBallotBox,
			labelSegments: termTracker ? annotateTextWithTerms(ft.turnoutBallotBox, termTracker) : undefined,
			valueText: formatPercent(to.ballot_box_percent, locale),
			parties: [],
			subText: votersSub,
			subSegments: votersSub && termTracker ? annotateTextWithTerms(votersSub, termTracker) : undefined,
		});
	}

	// 3 & 4. Biggest gain & biggest loss (whenever compared, including no_gain and no_loss)
	if (findings && findings.change_state !== "not_compared") {
		const refLabel = resolveComparisonRefLabel(findings.compared_with, currentDate, elections, locale);

		if (findings.largest_gain.length > 0) {
			const label = refLabel ? fill(ft.gainSince, { ref: refLabel }) : ft.gainPlain;
			const subText = fill(ft.pointsValue, {
				points: formatSignedDecimal(findings.largest_gain[0].points, locale),
			});
			tiles.push({
				kind: "largest_gain",
				findingKey: `${keyPrefix}:largest_gain`,
				label,
				labelSegments: termTracker ? annotateTextWithTerms(label, termTracker) : undefined,
				valueText: null,
				parties: mapTileParties(
					findings.largest_gain.map((entry) => entry.option),
					partyMap,
					locale,
				),
				subText,
				subSegments: termTracker ? annotateTextWithTerms(subText, termTracker) : undefined,
			});
		}

		if (findings.largest_loss.length > 0) {
			const label = refLabel ? fill(ft.lossSince, { ref: refLabel }) : ft.lossPlain;
			const subText = fill(ft.pointsValue, {
				points: formatSignedDecimal(findings.largest_loss[0].points, locale),
			});
			tiles.push({
				kind: "largest_loss",
				findingKey: `${keyPrefix}:largest_loss`,
				label,
				labelSegments: termTracker ? annotateTextWithTerms(label, termTracker) : undefined,
				valueText: null,
				parties: mapTileParties(
					findings.largest_loss.map((entry) => entry.option),
					partyMap,
					locale,
				),
				subText,
				subSegments: termTracker ? annotateTextWithTerms(subText, termTracker) : undefined,
			});
		}
	}

	return tiles;
}
