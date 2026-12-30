// Unit tests for finding-sentences.ts (Requirement 3):
// Covers every sentence case of the concept in German and English:
// standard winner + gain + loss + turnout-of-100, ties, no gain, no loss,
// no comparison, ballot box only, above and below larger reference areas
// (one area, two areas, none, state name), place + municipality sentences,
// vanished parties, small-numbers one-vote note, places strip leader sentence,
// and council seat majority sentence.

import assert from "node:assert/strict";
import { test } from "node:test";
import {
	buildContestSentences,
	buildCouncilSentence,
	buildOneVoteSentence,
	buildPlaceResultSentences,
	buildPlacesLedSentence,
	buildPlaceTurnoutParagraph,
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

const REFS_TWO = [
	{
		area: { level: "state", key: "030000000000", name: { de: "Niedersachsen", en: "Lower Saxony" } },
		result: [],
		ballot_box_result: [],
		reason: null,
		source_id: "s-state",
	},
	{
		area: { level: "country", key: "000000000000", name: { de: "Deutschland", en: "Germany" } },
		result: [],
		ballot_box_result: [],
		reason: null,
		source_id: "s-country",
	},
];

const opt = (short, share, votes = 100) => ({
	party_key: short.toLowerCase(),
	printed_name: short,
	printed_short: short,
	votes,
	share_percent: share,
});

test("buildContestSentences: normal compared result with gain, loss, turnout-of-100, and reference areas (DE & EN)", () => {
	const findings = {
		most_votes: [opt("Alpha", 34.2, 1200)],
		compared_with: "bundestagswahl-2021",
		change_state: "compared",
		largest_gain: [{ option: opt("Beta", 21.5, 750), points: 6.4 }],
		largest_loss: [{ option: opt("Gamma", 18.0, 630), points: -5.1 }],
		gone: [],
		against: [
			{
				area_key: "030000000000",
				most_above: [{ option: opt("Alpha", 34.2), against_name: "Alpha", against_share_percent: 30.0, points: 4.2 }],
				most_below: [{ option: opt("Gamma", 18.0), against_name: "Gamma", against_share_percent: 21.0, points: -3.0 }],
			},
			{
				area_key: "000000000000",
				most_above: [{ option: opt("Beta", 21.5), against_name: "Beta", against_share_percent: 16.0, points: 5.5 }],
				most_below: [{ option: opt("Gamma", 18.0), against_name: "Gamma", against_share_percent: 20.5, points: -2.5 }],
			},
		],
		one_vote_matters: false,
		turnout_of_100: 82,
	};

	const de = buildContestSentences({
		findings,
		basis: "all",
		currentDate: "2025-02-23",
		elections: ELECTIONS,
		references: REFS_TWO,
		locale: "de",
	});
	assert.equal(
		de.headline?.plainText,
		"Die meisten Stimmen: Alpha mit 34,2\u00A0%. Größter Zuwachs seit 2021: Beta (+6,4 Prozentpunkte). Größter Rückgang: Gamma (−5,1 Prozentpunkte).",
	);
	assert.equal(de.turnout?.plainText, "82 von 100 Wahlberechtigten haben gewählt.");
	assert.equal(de.against.length, 2);
	assert.equal(
		de.against[0].plainText,
		"Verglichen mit Niedersachsen am stärksten darüber: Alpha (+4,2 Prozentpunkte). Am stärksten darunter: Gamma (−3,0 Prozentpunkte).",
	);
	assert.equal(
		de.against[1].plainText,
		"Verglichen mit Deutschland am stärksten darüber: Beta (+5,5 Prozentpunkte). Am stärksten darunter: Gamma (−2,5 Prozentpunkte).",
	);

	const en = buildContestSentences({
		findings,
		basis: "all",
		currentDate: "2025-02-23",
		elections: ELECTIONS,
		references: REFS_TWO,
		locale: "en",
	});
	assert.equal(
		en.headline?.plainText,
		"Most votes: Alpha with 34.2%. Largest gain since 2021: Beta (+6.4 percentage points). Largest loss: Gamma (−5.1 percentage points).",
	);
	assert.equal(en.turnout?.plainText, "82 in 100 entitled voters voted.");
	assert.equal(
		en.against[0].plainText,
		"Compared with Lower Saxony, furthest above: Alpha (+4.2 percentage points). Furthest below: Gamma (−3.0 percentage points).",
	);
});

test("buildContestSentences: ties, no gain, no loss, no comparison, and ballot box only", () => {
	// Ties in winner, gain, loss
	const tiedFindings = {
		most_votes: [opt("Alpha", 28.0), opt("Beta", 28.0)],
		compared_with: "bundestagswahl-2021",
		change_state: "compared",
		largest_gain: [
			{ option: opt("Alpha", 28.0), points: 3.0 },
			{ option: opt("Delta", 12.0), points: 3.0 },
		],
		largest_loss: [
			{ option: opt("Gamma", 15.0), points: -2.0 },
			{ option: opt("Epsilon", 9.0), points: -2.0 },
		],
		gone: [],
		against: [],
		one_vote_matters: false,
		turnout_of_100: null,
	};
	const tieDe = buildContestSentences({
		findings: tiedFindings,
		basis: "ballot_box",
		currentDate: "2025-02-23",
		elections: ELECTIONS,
		references: [],
		locale: "de",
	});
	assert.equal(
		tieDe.headline?.plainText,
		"Die meisten Stimmen im Wahllokal: Alpha und Beta mit je 28,0\u00A0%. Größter Zuwachs seit 2021: Alpha und Delta (+3,0 Prozentpunkte). Größter Rückgang: Gamma und Epsilon (−2,0 Prozentpunkte).",
	);
	assert.equal(tieDe.turnout, null);

	const tieEn = buildContestSentences({
		findings: tiedFindings,
		basis: "ballot_box",
		currentDate: "2025-02-23",
		elections: ELECTIONS,
		references: [],
		locale: "en",
	});
	assert.equal(
		tieEn.headline?.plainText,
		"Most votes at polling stations: Alpha and Beta with 28.0% each. Largest gain since 2021: Alpha and Delta (+3.0 percentage points). Largest loss: Gamma and Epsilon (−2.0 percentage points).",
	);

	// No gain
	const noGain = buildContestSentences({
		findings: { ...tiedFindings, most_votes: [opt("Alpha", 40.0)], change_state: "no_gain", largest_gain: [] },
		basis: "all",
		currentDate: "2025-02-23",
		elections: ELECTIONS,
		references: [],
		locale: "de",
	});
	assert.match(noGain.headline?.plainText ?? "", /Keine Partei hat seit 2021 zugelegt\./);

	// No loss
	const noLoss = buildContestSentences({
		findings: { ...tiedFindings, most_votes: [opt("Alpha", 40.0)], change_state: "no_loss", largest_loss: [] },
		basis: "all",
		currentDate: "2025-02-23",
		elections: ELECTIONS,
		references: [],
		locale: "en",
	});
	assert.match(noLoss.headline?.plainText ?? "", /No party lost\./);

	// No comparison at all -> first sentence only
	const noCmp = buildContestSentences({
		findings: {
			...tiedFindings,
			most_votes: [opt("Alpha", 35.0)],
			compared_with: null,
			change_state: "not_compared",
			largest_gain: [],
			largest_loss: [],
		},
		basis: "all",
		currentDate: "2025-02-23",
		elections: ELECTIONS,
		references: [],
		locale: "de",
	});
	assert.equal(noCmp.headline?.plainText, "Die meisten Stimmen: Alpha mit 35,0\u00A0%.");
});

test("buildPlaceResultSentences: ballot-box place beside municipality and reference area (DE & EN)", () => {
	const placeFindings = {
		most_votes: [opt("Alpha", 30.5, 75)],
		compared_with: "bundestagswahl-2021",
		change_state: "compared",
		largest_gain: [{ option: opt("Beta", 19.9, 49), points: 13.6 }],
		largest_loss: [{ option: opt("Gamma", 5.7, 14), points: -9.1 }],
		gone: [],
		against: [
			{
				area_key: "000000000000",
				most_above: [{ option: opt("Delta", 17.1), against_name: "Delta", against_share_percent: 10.3, points: 6.8 }],
				most_below: [{ option: opt("Beta", 19.9), against_name: "Beta", against_share_percent: 25.3, points: -5.4 }],
			},
		],
		one_vote_matters: true,
		turnout_of_100: null,
	};
	const muniFindings = { ...placeFindings, most_votes: [opt("Alpha", 28.8, 1525)] };

	const de = buildPlaceResultSentences({
		electionTitle: "Bundestagswahl 2025",
		findings: placeFindings,
		basis: "ballot_box",
		municipalityName: "Erlenhagen",
		municipalityFindings: muniFindings,
		currentDate: "2025-02-23",
		elections: ELECTIONS,
		references: [REFS_TWO[1]],
		locale: "de",
	});
	assert.equal(
		de.lead?.plainText,
		"Bundestagswahl 2025, die meisten Stimmen im Wahllokal: Alpha mit 30,5\u00A0%. In ganz Erlenhagen im Wahllokal: Alpha 28,8\u00A0%.",
	);
	assert.equal(
		de.change?.plainText,
		"Größter Zuwachs seit 2021: Beta (+13,6 Prozentpunkte). Größter Rückgang: Gamma (−9,1 Prozentpunkte).",
	);
	assert.equal(
		de.against[0]?.plainText,
		"Verglichen mit Deutschland im Wahllokal am stärksten darüber: Delta (+6,8 Prozentpunkte). Am stärksten darunter: Beta (−5,4 Prozentpunkte).",
	);

	const en = buildPlaceResultSentences({
		electionTitle: "Federal election 2025",
		findings: placeFindings,
		basis: "ballot_box",
		municipalityName: "Erlenhagen",
		municipalityFindings: muniFindings,
		currentDate: "2025-02-23",
		elections: ELECTIONS,
		references: [REFS_TWO[1]],
		locale: "en",
	});
	assert.equal(
		en.lead?.plainText,
		"Federal election 2025, most votes at polling stations: Alpha with 30.5%. Across Erlenhagen at polling stations: Alpha 28.8%.",
	);
	assert.equal(
		en.against[0]?.plainText,
		"Compared with Germany at polling stations, furthest above: Delta (+6.8 percentage points). Furthest below: Beta (−5.4 percentage points).",
	);
});

test("buildVanishedSentence, buildOneVoteSentence, buildPlaceTurnoutParagraph, buildPlacesLedSentence, buildCouncilSentence", () => {
	const vanishedDe = buildVanishedSentence({
		gone: [opt("Delta", 12.2, 400), opt("Liste Nord", 9.1, 300)],
		refLabel: "2018",
		locale: "de",
	});
	assert.equal(vanishedDe?.plainText, "2018 standen auch zur Wahl: Delta (12,2\u00A0%) und Liste Nord (9,1\u00A0%).");
	const vanishedEn = buildVanishedSentence({
		gone: [opt("Delta", 12.2, 400), opt("Liste Nord", 9.1, 300)],
		refLabel: "2018",
		locale: "en",
	});
	assert.equal(vanishedEn?.plainText, "Also stood in 2018: Delta (12.2%) and Liste Nord (9.1%).");
	// A runoff is compared with an election of the same year, named by its title.
	const titled = (locale, refLabel) =>
		buildVanishedSentence({ gone: [opt("Delta", 12.2, 400)], refLabel, locale })?.plainText;
	assert.equal(
		titled("de", "Bürgermeisterwahl 2022"),
		"Bei der Wahl davor (Bürgermeisterwahl 2022) standen auch zur Wahl: Delta (12,2\u00A0%).",
	);
	assert.equal(
		titled("en", "Mayoral election 2022"),
		"Also stood in the previous election (Mayoral election 2022): Delta (12.2%).",
	);

	const oneVoteDe = buildOneVoteSentence({ oneVoteMatters: true, validVotes: 246, locale: "de" });
	assert.equal(oneVoteDe?.plainText, "Bei 246 gültigen Stimmen verschiebt schon eine einzelne Stimme die Prozentzahl.");
	assert.equal(buildOneVoteSentence({ oneVoteMatters: false, validVotes: 5000, locale: "de" }), null);

	const turnoutPara = buildPlaceTurnoutParagraph({
		turnout: {
			basis: "ballot_box",
			entitled: 392,
			voters: 248,
			turnout_percent: null,
			ballot_box_percent: 63.3,
			with_card: 111,
			with_card_percent: 28.3,
			invalid: 2,
			valid: 246,
		},
		oneVoteMatters: true,
		locale: "de",
	});
	assert.equal(
		turnoutPara?.plainText,
		"63,3\u00A0% der Wahlberechtigten haben im Wahllokal gewählt. 28,3\u00A0% hatten einen Wahlschein, meist für die Briefwahl. Bei 246 gültigen Stimmen verschiebt schon eine einzelne Stimme die Prozentzahl.",
	);

	// Places led: all places vs split
	const allLed = buildPlacesLedSentence({
		placesFindings: {
			contest: "single",
			basis: "all",
			places_count: 3,
			led: [
				{
					party_key: "alpha",
					printed_name: "Alpha",
					printed_short: "Alpha",
					count: 3,
					places: [
						{ slug: "a", name: "Oberdorf", tied: false },
						{ slug: "b", name: "Seefeld", tied: false },
						{ slug: "c", name: "Mitte", tied: false },
					],
				},
			],
			parties: [],
		},
		locale: "de",
	});
	assert.equal(allLed?.plainText, "Die meisten Stimmen: Alpha in allen 3 Orten.");

	const splitLed = buildPlacesLedSentence({
		placesFindings: {
			contest: "second_vote",
			basis: "ballot_box",
			places_count: 3,
			led: [
				{
					party_key: "alpha",
					printed_name: "Alpha",
					printed_short: "Alpha",
					count: 2,
					places: [
						{ slug: "a", name: "Oberdorf", tied: false },
						{ slug: "b", name: "Seefeld", tied: false },
					],
				},
				{
					party_key: "beta",
					printed_name: "Beta",
					printed_short: "Beta",
					count: 1,
					places: [{ slug: "c", name: "Mitte", tied: false }],
				},
			],
			parties: [],
		},
		locale: "en",
	});
	assert.equal(splitLed?.plainText, "Most votes at polling stations: Alpha in 2 of 3 places, Beta in Mitte.");

	// Council sentence: no single majority vs single majority
	const councilNoMaj = buildCouncilSentence({
		seats: {
			total: 25,
			majority: 13,
			groups: [
				{ name: "Alpha", party_key: "alpha", seats: 11, direct_seats: 6 },
				{ name: "Beta", party_key: "beta", seats: 8, direct_seats: 4 },
			],
		},
		locale: "de",
	});
	assert.equal(
		councilNoMaj?.plainText,
		"Die meisten Sitze: Alpha mit 11 von 25. Für eine Mehrheit der Sitze braucht es 13. Keine Partei hat allein die Mehrheit.",
	);

	const councilSingleMaj = buildCouncilSentence({
		seats: {
			total: 25,
			majority: 13,
			groups: [
				{ name: "Alpha", party_key: "alpha", seats: 14, direct_seats: 10 },
				{ name: "Beta", party_key: "beta", seats: 11, direct_seats: 2 },
			],
		},
		locale: "en",
	});
	assert.equal(
		councilSingleMaj?.plainText,
		"Most seats: Alpha with 14 of 25. A majority of seats requires 13. Alpha holds a majority alone.",
	);

	// L4: Council tie in DE and EN
	const tieSeats = {
		total: 20,
		majority: 11,
		groups: [
			{ name: "Alpha", party_key: "alpha", seats: 8, direct_seats: 4 },
			{ name: "Beta", party_key: "beta", seats: 8, direct_seats: 4 },
		],
	};
	assert.equal(
		buildCouncilSentence({ seats: tieSeats, locale: "de" })?.plainText,
		"Die meisten Sitze: Alpha und Beta mit je 8 von 20. Für eine Mehrheit der Sitze braucht es 11. Keine Partei hat allein die Mehrheit.",
	);
	assert.equal(
		buildCouncilSentence({ seats: tieSeats, locale: "en" })?.plainText,
		"Most seats: Alpha and Beta with 8 of 20 each. A majority of seats requires 11. No group holds a majority alone.",
	);

	// M2: Seats.groups carries no guaranteed order — largest group & ties must be found by comparing seats.
	const unsortedMajority = {
		total: 25,
		majority: 13,
		groups: [
			{ name: "Alpha", party_key: "a", seats: 5, direct_seats: 0 },
			{ name: "Beta", party_key: "b", seats: 14, direct_seats: 10 },
			{ name: "Gamma", party_key: "c", seats: 6, direct_seats: 0 },
		],
	};
	assert.equal(
		buildCouncilSentence({ seats: unsortedMajority, locale: "de" })?.plainText,
		"Die meisten Sitze: Beta mit 14 von 25. Für eine Mehrheit der Sitze braucht es 13. Beta hat allein die Mehrheit.",
	);
	assert.equal(
		buildCouncilSentence({ seats: unsortedMajority, locale: "en" })?.plainText,
		"Most seats: Beta with 14 of 25. A majority of seats requires 13. Beta holds a majority alone.",
	);

	const unsortedTie = {
		total: 25,
		majority: 13,
		groups: [
			{ name: "Alpha", party_key: "a", seats: 5, direct_seats: 0 },
			{ name: "Beta", party_key: "b", seats: 10, direct_seats: 4 },
			{ name: "Gamma", party_key: "c", seats: 10, direct_seats: 3 },
		],
	};
	assert.equal(
		buildCouncilSentence({ seats: unsortedTie, locale: "de" })?.plainText,
		"Die meisten Sitze: Beta und Gamma mit je 10 von 25. Für eine Mehrheit der Sitze braucht es 13. Keine Partei hat allein die Mehrheit.",
	);
	assert.equal(
		buildCouncilSentence({ seats: unsortedTie, locale: "en" })?.plainText,
		"Most seats: Beta and Gamma with 10 of 25 each. A majority of seats requires 13. No group holds a majority alone.",
	);
});

test("H1 & L4: against-area sentences name alliance aliases (above & below) and cover one-sided above/below in DE and EN", () => {
	const refs = [
		{
			area: { level: "country", key: "000000000000", name: { de: "Republik", en: "Republic" } },
			result: [],
			ballot_box_result: [],
			reason: null,
			source_id: "s-country",
		},
	];
	const opt = (key, name, share, votes) => ({
		party_key: key,
		printed_name: name,
		printed_short: name,
		votes,
		share_percent: share,
	});
	const makeFindings = (against) => ({
		most_votes: [opt("cdu", "CDU", 30.7, 2243)],
		compared_with: null,
		change_state: "not_compared",
		largest_gain: [],
		largest_loss: [],
		gone: [],
		against,
		one_vote_matters: false,
		turnout_of_100: null,
	});
	const run = (against, basis, locale) =>
		buildContestSentences({
			findings: makeFindings(against),
			basis,
			currentDate: "2025-02-23",
			elections: [],
			references: refs,
			locale,
		}).against[0]?.plainText ?? "";

	// H1: Alliance alias in most_above and most_below (DE & EN)
	const aliasAgainst = [
		{
			area_key: "000000000000",
			most_above: [
				{ option: opt("cdu", "CDU", 30.7, 2243), against_name: "CDU/CSU", against_share_percent: 28.5, points: 2.2 },
			],
			most_below: [
				{ option: opt("spd", "SPD", 16.4, 1200), against_name: "SPD-Bund", against_share_percent: 19.1, points: -2.7 },
			],
		},
	];
	for (const loc of ["de", "en"]) {
		const text = run(aliasAgainst, "all", loc);
		assert.match(text, /CDU\/CSU/, `${loc} above must name against_name CDU/CSU`);
		assert.match(text, /SPD-Bund/, `${loc} below must name against_name SPD-Bund`);
	}

	// M1 & L4: One-sided — only above (no party >= 5% below), DE & EN
	const onlyAbove = [
		{
			area_key: "000000000000",
			most_above: [
				{ option: opt("alpha", "Alpha", 30.0, 500), against_name: "Alpha", against_share_percent: 25.0, points: 5.0 },
			],
			most_below: [],
		},
	];
	assert.match(run(onlyAbove, "all", "de"), /Keine Partei ab 5 % lag darunter\./);
	assert.match(run(onlyAbove, "all", "en"), /No party with 5% or more was below\./);

	// M1 & L4: One-sided — only below (no party >= 5% above), DE & EN
	const onlyBelow = [
		{
			area_key: "000000000000",
			most_above: [],
			most_below: [
				{ option: opt("beta", "Beta", 15.0, 300), against_name: "Beta", against_share_percent: 20.0, points: -5.0 },
			],
		},
	];
	assert.match(
		run(onlyBelow, "ballot_box", "de"),
		/Verglichen mit Republik im Wahllokal lag keine Partei ab 5 % darüber\./,
	);
	assert.match(
		run(onlyBelow, "ballot_box", "en"),
		/Compared with Republic at polling stations, no party with 5% or more was above\./,
	);
	assert.match(run(onlyBelow, "all", "de"), /Verglichen mit Republik lag keine Partei ab 5 % darüber\./);
	assert.match(run(onlyBelow, "all", "en"), /Compared with Republic, no party with 5% or more was above\./);

	// without_postal says "im Wahllokal" / "at polling stations" when no box covers it.
	const wpFindings = makeFindings(onlyAbove);
	const ledSample = {
		contest: "single",
		basis: "without_postal",
		places_count: 2,
		led: [{ ...opt("a", "Alpha", 32.0, 320), count: 2, places: [{ slug: "a", name: "A", tied: false }] }],
		parties: [],
	};
	for (const [locale, expected] of [
		["de", /im Wahllokal/],
		["en", /at polling stations/],
	]) {
		const base = { basis: "without_postal", currentDate: "2024-06-09", elections: [], references: refs, locale };
		const c = buildContestSentences({ findings: wpFindings, ...base });
		assert.match(c.headline?.plainText ?? "", expected);
		assert.match(c.against[0]?.plainText ?? "", expected);
		const p = buildPlaceResultSentences({
			electionTitle: "Wahl 2024",
			municipalityName: "Erlenhagen",
			findings: wpFindings,
			municipalityFindings: wpFindings,
			...base,
		});
		assert.match(p.lead?.plainText ?? "", expected);
		assert.match(buildPlacesLedSentence({ placesFindings: ledSample, locale })?.plainText ?? "", expected);
	}
});
