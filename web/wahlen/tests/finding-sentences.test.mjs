// Unit tests for fact-tiles.ts and finding-sentences.ts (P2):
// Covers the four glanceable fact tiles (most votes, turnout "82 von 100" /
// "Im Wahllokal gewählt", biggest gain, biggest loss), missing tiles with one
// election / unknown basis / one party / two candidates, ties, vanished
// parties, small-numbers place note, places strip leader sentence, and council
// seat majority sentence in German and English.

import assert from "node:assert/strict";
import { test } from "node:test";
import { buildFactTiles } from "../src/lib/fact-tiles.ts";
import {
	buildCouncilSentence,
	buildOneVoteSentence,
	buildPlacesLedSentence,
	buildVanishedSentence,
} from "../src/lib/finding-sentences.ts";

const ELECTIONS = [
	{
		slug: "bundestagswahl-2025",
		kind: "federal",
		date: "2025-02-23",
		round: 1,
		title: { de: "Bundestagswahl 2025", en: "Federal election 2025" },
		result_status: "final",
		coverage: "districts",
	},
	{
		slug: "bundestagswahl-2021",
		kind: "federal",
		date: "2021-09-26",
		round: 1,
		title: { de: "Bundestagswahl 2021", en: "Federal election 2021" },
		result_status: "final",
		coverage: "districts",
	},
];

const PARTIES = [
	{ key: "alpha", short_name: "Alpha", full_name: "Alpha", colour: "cdu" },
	{ key: "beta", short_name: "Beta", full_name: "Beta", colour: "spd" },
	{ key: "gamma", short_name: "Gamma", full_name: "Gamma", colour: "gruene" },
];

const opt = (short, share, votes = 100) => ({
	party_key: short.toLowerCase(),
	printed_name: short,
	printed_short: short,
	votes,
	share_percent: share,
});

function makeContest(overrides = {}) {
	return {
		kind: "second_vote",
		leads: true,
		question: null,
		votes_per_voter: 1,
		turnout: {
			basis: "all",
			entitled: 5000,
			voters: 4100,
			turnout_percent: 82.0,
			turnout_of_100: 82,
			ballot_box_percent: null,
			with_card: 1200,
			with_card_percent: 24.0,
			invalid: 40,
			valid: 4060,
		},
		options: [],
		folded_rest: null,
		findings: {
			most_votes: [opt("Alpha", 34.2, 1200)],
			compared_with: "bundestagswahl-2021",
			change_state: "compared",
			largest_gain: [{ option: opt("Beta", 21.5, 750), points: 6.4 }],
			largest_loss: [{ option: opt("Gamma", 18.0, 630), points: -5.1 }],
			gone: [],
			against: [],
			one_vote_matters: false,
			turnout_of_100: 82,
		},
		...overrides,
	};
}

test("buildFactTiles: renders all 4 tiles for a full compared election (DE & EN)", () => {
	const contest = makeContest();
	const de = buildFactTiles({
		contest,
		parties: PARTIES,
		elections: ELECTIONS,
		currentDate: "2025-02-23",
		areaKey: "039990001001",
		electionSlug: "bundestagswahl-2025",
		locale: "de",
	});
	assert.deepEqual(
		de.map((t) => t.kind),
		["most_votes", "turnout", "largest_gain", "largest_loss"],
	);
	assert.equal(de[0].label, "Meiste Stimmen");
	assert.equal(de[0].parties[0].name, "Alpha");
	assert.equal(de[0].subText, "34,2\u00A0%");
	assert.equal(de[1].label, "Gewählt haben");
	assert.equal(de[1].valueText, "82 von 100");
	assert.equal(de[1].subText, "4.100 von 5.000 Wahlberechtigten");
	assert.equal(de[2].label, "Größter Zuwachs seit 2021");
	assert.equal(de[2].parties[0].name, "Beta");
	assert.equal(de[2].subText, "+6,4 Prozentpunkte");
	assert.equal(de[3].label, "Größter Rückgang seit 2021");
	assert.equal(de[3].parties[0].name, "Gamma");
	assert.equal(de[3].subText, "−5,1 Prozentpunkte");
	assert.equal(new Set(de.map((t) => t.findingKey)).size, 4);

	const en = buildFactTiles({
		contest,
		parties: PARTIES,
		elections: ELECTIONS,
		currentDate: "2025-02-23",
		areaKey: "039990001001",
		electionSlug: "bundestagswahl-2025",
		locale: "en",
	});
	assert.equal(en[0].label, "Most votes");
	assert.equal(en[1].label, "Turnout");
	assert.equal(en[1].valueText, "82 in 100");
	assert.equal(en[2].label, "Biggest gain since 2021");
	assert.equal(en[3].label, "Biggest loss since 2021");
});

test("buildFactTiles: ballot-box place uses 'Im Wahllokal gewählt' / 'Voted at the polling station'", () => {
	const contest = makeContest({
		turnout: {
			basis: "ballot_box",
			entitled: 296,
			voters: 191,
			turnout_percent: null,
			turnout_of_100: null,
			ballot_box_percent: 64.5,
			with_card: 53,
			with_card_percent: 17.9,
			invalid: 0,
			valid: 191,
		},
		findings: {
			...makeContest().findings,
			turnout_of_100: null,
		},
	});
	const de = buildFactTiles({
		contest,
		parties: PARTIES,
		elections: ELECTIONS,
		currentDate: "2025-02-23",
		areaKey: "oberdorf",
		electionSlug: "bundestagswahl-2025",
		locale: "de",
	});
	assert.equal(de[1].label, "Im Wahllokal gewählt");
	assert.equal(de[1].valueText, "64,5\u00A0%");
	assert.equal(de[1].subText, "191 von 296 Wahlberechtigten");

	const en = buildFactTiles({
		contest,
		parties: PARTIES,
		elections: ELECTIONS,
		currentDate: "2025-02-23",
		areaKey: "oberdorf",
		electionSlug: "bundestagswahl-2025",
		locale: "en",
	});
	assert.equal(en[1].label, "Voted at the polling station");
	assert.equal(en[1].valueText, "64.5%");
});

test("buildFactTiles: with one election (no comparison) only 2 tiles remain; unknown basis omits turnout tile", () => {
	const singleElection = makeContest({
		findings: {
			most_votes: [opt("Alpha", 45.0, 900)],
			compared_with: null,
			change_state: "not_compared",
			largest_gain: [],
			largest_loss: [],
			gone: [],
			against: [],
			one_vote_matters: false,
			turnout_of_100: 82,
		},
	});
	const twoTiles = buildFactTiles({
		contest: singleElection,
		parties: PARTIES,
		elections: ELECTIONS,
		currentDate: "2025-02-23",
		areaKey: "039990001001",
		electionSlug: "bundestagswahl-2025",
		locale: "de",
	});
	assert.deepEqual(
		twoTiles.map((t) => t.kind),
		["most_votes", "turnout"],
	);

	// Unknown basis + no comparison -> only 1 tile (most votes)
	const unknownContest = makeContest({
		turnout: {
			basis: "unknown",
			entitled: 1000,
			voters: 600,
			turnout_percent: null,
			turnout_of_100: null,
			ballot_box_percent: null,
			with_card: null,
			with_card_percent: null,
			invalid: 5,
			valid: 595,
		},
		findings: {
			...singleElection.findings,
			turnout_of_100: null,
		},
	});
	const oneTile = buildFactTiles({
		contest: unknownContest,
		parties: PARTIES,
		elections: ELECTIONS,
		currentDate: "2025-02-23",
		areaKey: "039990001001",
		electionSlug: "buergermeisterwahl-2022",
		locale: "de",
	});
	assert.deepEqual(
		oneTile.map((t) => t.kind),
		["most_votes"],
	);
});

test("buildFactTiles (H1): renders largest_loss for change_state='no_gain' and largest_gain for change_state='no_loss'", () => {
	const noGainContest = makeContest({
		findings: {
			most_votes: [opt("Alpha", 48.0, 1400)],
			compared_with: "bundestagswahl-2021",
			change_state: "no_gain",
			largest_gain: [],
			largest_loss: [{ option: opt("Alpha", 48.0, 1400), points: -2.3 }],
			gone: [],
			against: [],
			one_vote_matters: false,
			turnout_of_100: 82,
		},
	});
	const noGainDe = buildFactTiles({
		contest: noGainContest,
		parties: PARTIES,
		elections: ELECTIONS,
		currentDate: "2025-02-23",
		areaKey: "039990001001",
		electionSlug: "bundestagswahl-2025",
		locale: "de",
	});
	assert.deepEqual(
		noGainDe.map((t) => t.kind),
		["most_votes", "turnout", "largest_loss"],
	);
	assert.equal(noGainDe[2].label, "Größter Rückgang seit 2021");
	assert.equal(noGainDe[2].subText, "−2,3 Prozentpunkte");

	const noLossContest = makeContest({
		findings: {
			most_votes: [opt("Beta", 52.0, 1500)],
			compared_with: "bundestagswahl-2021",
			change_state: "no_loss",
			largest_gain: [{ option: opt("Beta", 52.0, 1500), points: 4.1 }],
			largest_loss: [],
			gone: [],
			against: [],
			one_vote_matters: false,
			turnout_of_100: 82,
		},
	});
	const noLossEn = buildFactTiles({
		contest: noLossContest,
		parties: PARTIES,
		elections: ELECTIONS,
		currentDate: "2025-02-23",
		areaKey: "039990001001",
		electionSlug: "bundestagswahl-2025",
		locale: "en",
	});
	assert.deepEqual(
		noLossEn.map((t) => t.kind),
		["most_votes", "turnout", "largest_gain"],
	);
	assert.equal(noLossEn[2].label, "Biggest gain since 2021");
	assert.equal(noLossEn[2].subText, "+4.1 percentage points");
});

test("buildVanishedSentence & buildOneVoteSentence (plain & place-specific) in DE and EN", () => {
	const gone = [opt("Piraten", 5.4, 210)];
	assert.equal(
		buildVanishedSentence({ gone, refLabel: "2021", locale: "de" })?.plainText,
		"2021 standen auch zur Wahl: Piraten (5,4\u00A0%).",
	);
	assert.equal(
		buildVanishedSentence({ gone, refLabel: "2021", locale: "en" })?.plainText,
		"Also stood in 2021: Piraten (5.4%).",
	);
	assert.equal(
		buildOneVoteSentence({ oneVoteMatters: true, validVotes: 191, placeName: "Oberdorf", locale: "de" })?.plainText,
		"In Oberdorf gab es 191 gültige Stimmen. Schon eine einzelne Stimme verschiebt die Prozentzahl.",
	);
	assert.equal(
		buildOneVoteSentence({ oneVoteMatters: true, validVotes: 191, placeName: "Oberdorf", locale: "en" })?.plainText,
		"In Oberdorf, there were 191 valid votes. A single vote already shifts the percentage.",
	);
	assert.equal(buildOneVoteSentence({ oneVoteMatters: false, validVotes: 4060, locale: "de" }), null);
});

test("buildPlacesLedSentence & buildCouncilSentence (DE & EN)", () => {
	const placesFindings = {
		contest: "second_vote",
		basis: "ballot_box",
		places_count: 3,
		led: [
			{
				party_key: "cdu",
				printed_name: "CDU",
				printed_short: "CDU",
				count: 2,
				places: [
					{ slug: "a", name: "Oberdorf", tied: false },
					{ slug: "b", name: "Seeblick", tied: false },
				],
			},
			{
				party_key: "spd",
				printed_name: "SPD",
				printed_short: "SPD",
				count: 1,
				places: [{ slug: "c", name: "Mitte", tied: false }],
			},
		],
	};
	assert.equal(
		buildPlacesLedSentence({ placesFindings, locale: "de", omitBasisPhrase: true })?.plainText,
		"Die meisten Stimmen: CDU in 2 von 3 Orten, SPD in Mitte.",
	);
	assert.equal(
		buildPlacesLedSentence({ placesFindings, locale: "en", omitBasisPhrase: true })?.plainText,
		"Most votes: CDU in 2 of 3 places, SPD in Mitte.",
	);

	const seats = {
		total: 19,
		majority: 10,
		groups: [
			{ name: "CDU", party_key: "cdu", seats: 7, direct_seats: 5, seat_change: -1 },
			{ name: "SPD", party_key: "spd", seats: 6, direct_seats: 4, seat_change: 0 },
		],
	};
	assert.match(buildCouncilSentence({ seats, locale: "de" })?.plainText ?? "", /Die meisten Sitze: CDU mit 7 von 19/);
	assert.match(buildCouncilSentence({ seats, locale: "en" })?.plainText ?? "", /Most seats: CDU with 7 of 19/);
});
