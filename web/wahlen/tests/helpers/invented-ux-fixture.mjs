// Shared invented-fixture mutator for ux-rows-browser.test.mjs.
// Clones tests/fixture/ into a temp dir (never mutating tests/fixture/) and
// adds invented larger areas (Nordland + Republik/Republic with CDU/CSU),
// a zero-reference election with references_reason, a 54-char party name,
// vanished parties, and desktop sparkline reference_series.

import { readFile, writeFile } from "node:fs/promises";
import path from "node:path";

export const ARS = "039990001001";
export const LONG_PARTY_NAME = "Bündnis Sahra Wagenknecht – Vernunft und Gerechtigkeit";
export const STATE_KEY = "990000000000";
export const COUNTRY_KEY = "000000000000";

function buildInventedReferences(contest, allianceReason, isBallotBox) {
	const makeOpts = (withAlliance) =>
		contest.options.map((opt) => ({
			party_key: withAlliance && opt.party_key === "cdu" ? null : opt.party_key,
			alliance_key: withAlliance && opt.party_key === "cdu" ? "cdu_csu" : null,
			printed_short: withAlliance && opt.party_key === "cdu" ? "CDU/CSU" : (opt.printed_short ?? opt.printed_name),
			votes: opt.votes !== null ? opt.votes * 100 : null,
			share_percent:
				opt.share_percent !== null
					? Number(Math.max(0.5, opt.share_percent - (withAlliance ? 2.2 : 1.1)).toFixed(1))
					: null,
		}));

	const makeRefContest = (withAlliance, turnoutPct, basis) => ({
		kind: contest.kind,
		turnout: {
			basis,
			entitled: 100000,
			voters: 62000,
			turnout_percent: basis === "all" ? turnoutPct : null,
			turnout_of_100: basis === "all" ? Math.round(turnoutPct) : null,
			ballot_box_percent: basis === "ballot_box" ? turnoutPct : null,
			with_card: null,
			with_card_percent: null,
			valid: 61500,
			invalid: 500,
		},
		options: makeOpts(withAlliance),
	});

	return [
		{
			area: { level: "state", key: STATE_KEY, name: { de: "Nordland", en: "Nordland" } },
			result: isBallotBox ? [] : [makeRefContest(false, 80.5, "all")],
			ballot_box_result: [makeRefContest(false, 56.2, "ballot_box")],
			reason: null,
			source_id: "src-nordland",
		},
		{
			area: { level: "country", key: COUNTRY_KEY, name: { de: "Republik", en: "Republic" } },
			result: isBallotBox ? [] : [makeRefContest(true, 79.4, "all")],
			ballot_box_result: [makeRefContest(true, 55.1, "ballot_box")],
			reason: allianceReason,
			source_id: "src-republic",
		},
	];
}

export async function prepareInventedApi(apiDir) {
	const allianceReason = {
		de: "CDU und CSU treten nie im selben Bundesland an; im übergeordneten Vergleich werden ihre Stimmen zusammen als CDU/CSU gezählt.",
		en: "CDU and CSU never stand in the same state; their votes are counted together as CDU/CSU.",
	};

	const btwPath = path.join(apiDir, `v1/elections/${ARS}/elections/bundestagswahl-2025.json`);
	const btw = JSON.parse(await readFile(btwPath, "utf8"));
	const secondVote = btw.result[0];
	const bbSecond = btw.ballot_box_result[0];

	const bswOpt = secondVote.options.find((o) => o.party_key === "bsw");
	if (bswOpt) {
		bswOpt.printed_name = LONG_PARTY_NAME;
		bswOpt.printed_short = LONG_PARTY_NAME;
	}
	const bbBsw = bbSecond?.options.find((o) => o.party_key === "bsw");
	if (bbBsw) {
		bbBsw.printed_name = LONG_PARTY_NAME;
		bbBsw.printed_short = LONG_PARTY_NAME;
	}

	btw.references = buildInventedReferences(secondVote, allianceReason, false);
	for (const opt of secondVote.options) {
		const base = opt.share_percent ?? 0;
		opt.against = [
			{
				area_key: STATE_KEY,
				name: opt.printed_short ?? opt.printed_name,
				share_percent: Number(Math.max(0.5, base - 1.1).toFixed(1)),
				points: 1.1,
				reason: null,
			},
			{
				area_key: COUNTRY_KEY,
				name: opt.party_key === "cdu" ? "CDU/CSU" : (opt.printed_short ?? opt.printed_name),
				share_percent: Number(Math.max(0.5, base - 2.2).toFixed(1)),
				points: 2.2,
				reason: opt.party_key === "cdu" ? allianceReason : null,
			},
		];
	}
	if (bbSecond) {
		for (const opt of bbSecond.options) {
			const base = opt.share_percent ?? 0;
			opt.against = [
				{
					area_key: STATE_KEY,
					name: opt.printed_short ?? opt.printed_name,
					share_percent: Number(Math.max(0.5, base - 1.0).toFixed(1)),
					points: 1.0,
					reason: null,
				},
				{
					area_key: COUNTRY_KEY,
					name: opt.party_key === "cdu" ? "CDU/CSU" : (opt.printed_short ?? opt.printed_name),
					share_percent: Number(Math.max(0.5, base - 2.0).toFixed(1)),
					points: 2.0,
					reason: opt.party_key === "cdu" ? allianceReason : null,
				},
			];
		}
	}

	secondVote.findings = {
		...secondVote.findings,
		gone: [
			{
				party_key: "piraten",
				printed_name: "PIRATEN",
				printed_short: "PIRATEN",
				share_percent: 1.2,
				votes: 48,
			},
		],
		against: [
			{
				area_key: STATE_KEY,
				most_above: [
					{
						option: {
							party_key: "cdu",
							printed_name: "CDU",
							printed_short: "CDU",
							share_percent: secondVote.options[0].share_percent,
							votes: secondVote.options[0].votes,
						},
						points: 1.1,
						against_name: "CDU",
						against_share_percent: Number((secondVote.options[0].share_percent - 1.1).toFixed(1)),
					},
				],
				most_below: [
					{
						option: {
							party_key: "spd",
							printed_name: "SPD",
							printed_short: "SPD",
							share_percent: secondVote.options[1].share_percent,
							votes: secondVote.options[1].votes,
						},
						points: -1.4,
						against_name: "SPD",
						against_share_percent: Number((secondVote.options[1].share_percent + 1.4).toFixed(1)),
					},
				],
			},
			{
				area_key: COUNTRY_KEY,
				most_above: [
					{
						option: {
							party_key: "cdu",
							printed_name: "CDU",
							printed_short: "CDU",
							share_percent: secondVote.options[0].share_percent,
							votes: secondVote.options[0].votes,
						},
						points: 2.2,
						against_name: "CDU/CSU",
						against_share_percent: Number((secondVote.options[0].share_percent - 2.2).toFixed(1)),
					},
				],
				most_below: [],
			},
		],
	};

	for (const place of btw.places) {
		const pc = place.contests.find((c) => c.kind === secondVote.kind);
		if (!pc) continue;
		const pBsw = pc.options.find((o) => o.party_key === "bsw");
		if (pBsw) {
			pBsw.printed_name = LONG_PARTY_NAME;
			pBsw.printed_short = LONG_PARTY_NAME;
		}
		for (const opt of pc.options) {
			const base = opt.share_percent ?? 0;
			opt.against = [
				{
					area_key: btw.area.ars,
					name: opt.printed_short ?? opt.printed_name,
					share_percent: Number(Math.max(0.5, base - 0.8).toFixed(1)),
					points: 0.8,
					reason: null,
				},
				{
					area_key: STATE_KEY,
					name: opt.printed_short ?? opt.printed_name,
					share_percent: Number(Math.max(0.5, base - 1.5).toFixed(1)),
					points: 1.5,
					reason: null,
				},
				{
					area_key: COUNTRY_KEY,
					name: opt.party_key === "cdu" ? "CDU/CSU" : (opt.printed_short ?? opt.printed_name),
					share_percent: Number(Math.max(0.5, base - 2.5).toFixed(1)),
					points: 2.5,
					reason: opt.party_key === "cdu" ? allianceReason : null,
				},
			];
		}
		pc.findings = {
			...pc.findings,
			against: [
				{
					area_key: btw.area.ars,
					most_above: [
						{
							option: {
								party_key: "cdu",
								printed_name: "CDU",
								printed_short: "CDU",
								share_percent: pc.options[0].share_percent,
								votes: pc.options[0].votes,
							},
							points: 2.8,
							against_name: "CDU",
							against_share_percent: 29.2,
						},
					],
					most_below: [],
				},
			],
		};
	}

	if (btw.places_findings?.[0]) {
		for (const p of btw.places_findings[0].parties) {
			if (p.party_key === "bsw") {
				p.printed_name = LONG_PARTY_NAME;
				p.printed_short = LONG_PARTY_NAME;
			}
			const muniShare = p.municipality?.share_percent ?? 10;
			p.references = [
				{
					area_key: STATE_KEY,
					name: p.printed_short ?? p.printed_name,
					share_percent: Number(Math.max(0.5, muniShare - 1.0).toFixed(1)),
					votes: 50000,
				},
				{
					area_key: COUNTRY_KEY,
					name: p.party_key === "cdu" ? "CDU/CSU" : (p.printed_short ?? p.printed_name),
					share_percent: Number(Math.max(0.5, muniShare - 2.0).toFixed(1)),
					votes: 200000,
				},
			];
		}
	}
	await writeFile(btwPath, JSON.stringify(btw, null, 2), "utf8");

	const euPath = path.join(apiDir, `v1/elections/${ARS}/elections/europawahl-2024.json`);
	const eu = JSON.parse(await readFile(euPath, "utf8"));
	eu.references = [];
	eu.references_reason = {
		de: "Für diese Wahl liegt kein übergeordnetes Vergleichsergebnis in derselben Zählgrundlage vor.",
		en: "No larger-area comparison on the same counting basis is published for this election.",
	};
	await writeFile(euPath, JSON.stringify(eu, null, 2), "utf8");

	const histPath = path.join(apiDir, `v1/elections/${ARS}/history/federal.json`);
	const hist = JSON.parse(await readFile(histPath, "utf8"));
	const secondSeries = hist.series.filter((s) => s.contest === "second_vote");
	hist.reference_series = [
		{
			area: { level: "country", key: COUNTRY_KEY, name: { de: "Republik", en: "Republic" } },
			series: secondSeries.map((s) => ({
				...structuredClone(s),
				points: s.points.map((pt) => ({
					...pt,
					share_percent: pt.share_percent !== null ? Number(Math.max(0.5, pt.share_percent - 2.0).toFixed(1)) : null,
					printed_name: s.party.key === "cdu" ? "CDU/CSU" : null,
				})),
			})),
		},
	];
	await writeFile(histPath, JSON.stringify(hist, null, 2), "utf8");
}
