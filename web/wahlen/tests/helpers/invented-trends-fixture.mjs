// Synthetic 20-election (1953–2025) fixture builder for ux-trends-browser.test.mjs.
// Mutates a temporary copy of the fixture API dir without touching tests/fixture/.
// Exercises: 20 elections from 1953 with irregular intervals, comparability breaks
// (at different years for own vs reference), late-starting parties, ended parties
// (> 10 cap moving ended parties to table, <= 10 keeping ended party as panel),
// two neutral grey voter groups, 2-election kind (few-elections sentence),
// < 3 comparisons (Change view hidden), reference_series with CDU/CSU alias,
// and reference leader differences in findings.

import { readFile, writeFile } from "node:fs/promises";
import path from "node:path";

const TWENTY_ELECTIONS = [
	{ slug: "bundestagswahl-1953", date: "1953-09-06", year: 1953 },
	{ slug: "bundestagswahl-1957", date: "1957-09-15", year: 1957 },
	{ slug: "bundestagswahl-1961", date: "1961-09-17", year: 1961 },
	{ slug: "bundestagswahl-1965", date: "1965-09-19", year: 1965 },
	{ slug: "bundestagswahl-1969", date: "1969-09-28", year: 1969 },
	{ slug: "bundestagswahl-1972", date: "1972-11-19", year: 1972 },
	{ slug: "bundestagswahl-1976", date: "1976-10-03", year: 1976 },
	{ slug: "bundestagswahl-1980", date: "1980-10-05", year: 1980 },
	{ slug: "bundestagswahl-1983", date: "1983-03-06", year: 1983 },
	{ slug: "bundestagswahl-1987", date: "1987-01-25", year: 1987 },
	{ slug: "bundestagswahl-1990", date: "1990-12-02", year: 1990 },
	{ slug: "bundestagswahl-1994", date: "1994-10-16", year: 1994 },
	{ slug: "bundestagswahl-1998", date: "1998-09-27", year: 1998 },
	{ slug: "bundestagswahl-2002", date: "2002-09-22", year: 2002 },
	{ slug: "bundestagswahl-2005", date: "2005-09-18", year: 2005 },
	{ slug: "bundestagswahl-2009", date: "2009-09-27", year: 2009 },
	{ slug: "bundestagswahl-2013", date: "2013-09-22", year: 2013 },
	{ slug: "bundestagswahl-2017", date: "2017-09-24", year: 2017 },
	{ slug: "bundestagswahl-2021", date: "2021-09-26", year: 2021 },
	{ slug: "bundestagswahl-2025", date: "2025-02-23", year: 2025 },
];

function makePoints(shares, opts = {}) {
	const { breakIdx = -1, breakReason = null, basis = "all", printedName = null, withVotes = true } = opts;
	return TWENTY_ELECTIONS.map((el, idx) => {
		const share = shares[idx] ?? null;
		const prev = idx > 0 ? (shares[idx - 1] ?? null) : null;
		const isBreak = idx === breakIdx;
		const joined = idx > 0 && !isBreak && share !== null && prev !== null;
		const votes = withVotes && share !== null ? Math.round(share * 45) : null;
		const points = joined && share !== null && prev !== null ? Math.round((share - prev) * 10) / 10 : null;
		const comparison =
			idx === 0
				? {
						with: null,
						points: null,
						previous_share_percent: null,
						votes: null,
						reason: null,
					}
				: isBreak
					? {
							with: TWENTY_ELECTIONS[idx - 1].slug,
							points: null,
							previous_share_percent: null,
							votes: null,
							reason: breakReason,
						}
					: share !== null && prev !== null
						? {
								with: TWENTY_ELECTIONS[idx - 1].slug,
								points,
								previous_share_percent: prev,
								votes: withVotes ? Math.round((share - prev) * 45) : null,
								reason: null,
							}
						: {
								with: TWENTY_ELECTIONS[idx - 1].slug,
								points: null,
								previous_share_percent: null,
								votes: null,
								reason:
									share !== null && prev === null
										? { de: "Trat bei der vorigen Wahl nicht an.", en: "Did not stand in the previous election." }
										: null,
							};
		return {
			election: el.slug,
			date: el.date,
			basis,
			printed_name: printedName,
			votes,
			share_percent: share,
			joined: isBreak ? false : idx > 0,
			break_reason: isBreak ? breakReason : null,
			comparison,
		};
	});
}

export async function prepareInventedTrendsApi(apiDir) {
	const arsDir = path.join(apiDir, "v1/elections/039990001001");
	const catPath = path.join(apiDir, "v1/elections/039990001001.json");
	const cat = JSON.parse(await readFile(catPath, "utf8"));

	const extraParties = [
		{ key: "wg-nord", name: "Wählergruppe Nord", short_name: "WG Nord", kind: "voter_group" },
		{ key: "wg-sued", name: "Wählergruppe Süd", short_name: "WG Süd", kind: "voter_group" },
		{ key: "wg-ost", name: "Bürgerliste Ost", short_name: "BL Ost", kind: "voter_group" },
		{ key: "wg-west", name: "Freie Liste West", short_name: "FL West", kind: "voter_group" },
		{ key: "ended-alt", name: "Frühere Liste Alt", short_name: "Altliste", kind: "voter_group" },
		{ key: "ended-mitte", name: "Frühere Mitte-Liste", short_name: "Mitteliste", kind: "voter_group" },
	];
	for (const p of extraParties) {
		if (!cat.parties.some((x) => x.key === p.key)) cat.parties.push(p);
	}
	await writeFile(catPath, JSON.stringify(cat, null, 2), "utf8");

	// 1. Federal 20-election history (1953–2025)
	const fedPath = path.join(arsDir, "history/federal.json");
	const fed = JSON.parse(await readFile(fedPath, "utf8"));
	const ownBreak = {
		de: "Wahlkreisgrenzen wurden 1990 neu zugeschnitten.",
		en: "Constituency boundaries were redrawn in 1990.",
	};
	const refBreak = {
		de: "Bundesweite Zählgrundlage 2002 angepasst.",
		en: "National counting basis adjusted in 2002.",
	};

	fed.turnout.points = TWENTY_ELECTIONS.map((el, idx) => {
		const voters = 3900 + (idx % 4) * 80;
		const pct = Math.round((voters / 5000) * 1000) / 10;
		const of100 = Math.round((voters / 5000) * 100);
		return {
			election: el.slug,
			date: el.date,
			turnout: {
				basis: "all",
				entitled: 5000,
				voters,
				turnout_percent: pct,
				turnout_of_100: of100,
				ballot_box_percent: null,
				with_card: 600 + idx * 35,
				with_card_percent: Math.round(((600 + idx * 35) / voters) * 1000) / 10,
				valid: 3850 + (idx % 4) * 80,
				invalid: 50,
			},
			turnout_of_100: of100,
			joined: idx > 0 && idx !== 10,
			break_reason: idx === 10 ? ownBreak : null,
		};
	});

	const cduShares = [44, 48, 43, 45, 42, 39, 44, 40, 46, 41, 42, 40, 35, 37, 36, 33, 40, 34, 24, 30.2];
	const spdShares = [28, 31, 35, 38, 41, 45, 42, 43, 37, 36, 33, 36, 40, 38, 34, 23, 25, 22, 27, 17.5];
	const afdShares = [
		null,
		null,
		null,
		null,
		null,
		null,
		null,
		null,
		null,
		null,
		null,
		null,
		null,
		null,
		null,
		null,
		5.2,
		8.8,
		9.1,
		18.4,
	];
	const grnShares = [
		null,
		null,
		null,
		null,
		null,
		null,
		null,
		2.1,
		5.4,
		7.8,
		5.1,
		7.2,
		6.8,
		8.5,
		8.2,
		10.6,
		8.9,
		10.4,
		15.2,
		12.1,
	];
	const fdpShares = [
		9.5, 7.7, 12.8, 9.5, 5.8, 8.4, 7.9, 10.6, 7.0, 9.1, 11.0, 6.9, 6.2, 7.4, 9.8, 14.6, 5.1, 11.2, 11.8, 5.3,
	];
	const linkeShares = [
		null,
		null,
		null,
		null,
		null,
		null,
		null,
		null,
		null,
		null,
		2.4,
		4.4,
		5.1,
		4.0,
		8.7,
		11.9,
		8.6,
		6.2,
		4.1,
		6.8,
	];
	const wgNordShares = TWENTY_ELECTIONS.map((_, i) => (i >= 12 ? 6.2 + (i % 3) * 0.4 : null));
	const wgSuedShares = TWENTY_ELECTIONS.map((_, i) => (i >= 14 ? 5.6 + (i % 2) * 0.5 : null));
	const wgOstShares = TWENTY_ELECTIONS.map((_, i) => (i >= 16 ? 5.4 : null));
	const wgWestShares = TWENTY_ELECTIONS.map((_, i) => (i >= 17 ? 5.1 : null));
	const endedAltShares = TWENTY_ELECTIONS.map((_, i) => (i < 10 ? 7.2 : null));
	const endedMitteShares = TWENTY_ELECTIONS.map((_, i) => (i >= 4 && i < 12 ? 5.8 : null));
	const smallFoldedShares = TWENTY_ELECTIONS.map((_, i) => (i >= 15 ? 1.4 : null));

	const pMeta = (key) => {
		const found = cat.parties.find((p) => p.key === key);
		return { key: found.key, name: found.name, short_name: found.short_name, kind: found.kind ?? "party" };
	};

	const secondVoteSeries = [
		{ party: pMeta("cdu"), folded: false, shares: cduShares },
		{ party: pMeta("spd"), folded: false, shares: spdShares },
		{ party: pMeta("afd"), folded: false, shares: afdShares },
		{ party: pMeta("gruene"), folded: false, shares: grnShares },
		{ party: pMeta("fdp"), folded: false, shares: fdpShares },
		{ party: pMeta("die-linke"), folded: false, shares: linkeShares },
		{ party: pMeta("wg-nord"), folded: false, shares: wgNordShares },
		{ party: pMeta("wg-sued"), folded: false, shares: wgSuedShares },
		{ party: pMeta("wg-ost"), folded: false, shares: wgOstShares },
		{ party: pMeta("wg-west"), folded: false, shares: wgWestShares },
		{ party: pMeta("ended-alt"), folded: false, shares: endedAltShares },
		{ party: pMeta("ended-mitte"), folded: false, shares: endedMitteShares },
		{ party: pMeta("oedp"), folded: true, shares: smallFoldedShares },
	].map((item) => ({
		contest: "second_vote",
		party: item.party,
		folded: item.folded,
		latest_presence: item.shares.at(-1) !== null ? "stood" : "ended_or_absent",
		points: makePoints(item.shares, { breakIdx: 10, breakReason: ownBreak }),
	}));

	// Keep first_vote from original or mirror minimal 20-election series so first-vote route builds cleanly.
	const firstVoteSeries = [
		{ party: pMeta("cdu"), folded: false, shares: cduShares },
		{ party: pMeta("spd"), folded: false, shares: spdShares },
		{ party: pMeta("gruene"), folded: false, shares: grnShares },
	].map((item) => ({
		contest: "first_vote",
		party: item.party,
		folded: item.folded,
		latest_presence: item.shares.at(-1) !== null ? "stood" : "ended_or_absent",
		points: makePoints(item.shares, { breakIdx: 10, breakReason: ownBreak }),
	}));

	fed.series = [...secondVoteSeries, ...firstVoteSeries];
	fed.findings = [
		{
			contest: "second_vote",
			basis: "all",
			elections_count: 20,
			compared_elections_count: 18,
			led: [
				{
					party: pMeta("cdu"),
					printed_name: null,
					count: 15,
					basis: "all",
					elections: TWENTY_ELECTIONS.filter((_, i) => ![5, 7, 12, 13, 18].includes(i)).map((e) => ({
						election: e.slug,
						date: e.date,
						year: e.year,
						tied: false,
						basis: "all",
					})),
				},
				{
					party: pMeta("spd"),
					printed_name: null,
					count: 5,
					basis: "all",
					elections: [5, 7, 12, 13, 18].map((i) => ({
						election: TWENTY_ELECTIONS[i].slug,
						date: TWENTY_ELECTIONS[i].date,
						year: TWENTY_ELECTIONS[i].year,
						tied: false,
						basis: "all",
					})),
				},
			],
			first: {
				election: "bundestagswahl-1953",
				date: "1953-09-06",
				year: 1953,
				basis: "all",
				top_two: [
					{ party: pMeta("cdu"), printed_name: null, share_percent: 44.0, votes: 1980 },
					{ party: pMeta("spd"), printed_name: null, share_percent: 28.0, votes: 1260 },
				],
			},
			last: {
				election: "bundestagswahl-2025",
				date: "2025-02-23",
				year: 2025,
				basis: "all",
				top_two: [
					{ party: pMeta("cdu"), printed_name: null, share_percent: 30.2, votes: 1359 },
					{ party: pMeta("afd"), printed_name: null, share_percent: 18.4, votes: 828 },
				],
			},
		},
	];

	const gerCduShares = cduShares.map((v) => (v !== null ? Math.round((v - 1.5) * 10) / 10 : null));
	const gerSpdShares = spdShares.map((v) => (v !== null ? Math.round((v + 0.8) * 10) / 10 : null));
	const gerRef = {
		area: { key: "germany", level: "country", name: { de: "Deutschland", en: "Germany" } },
		series: [
			{
				contest: "second_vote",
				party: pMeta("cdu"),
				folded: false,
				latest_presence: "stood",
				points: makePoints(gerCduShares, {
					breakIdx: 13,
					breakReason: refBreak,
					printedName: "CDU/CSU",
					withVotes: false,
				}),
			},
			{
				contest: "second_vote",
				party: pMeta("spd"),
				folded: false,
				latest_presence: "stood",
				points: makePoints(gerSpdShares, { breakIdx: 13, breakReason: refBreak, withVotes: false }),
			},
		],
		findings: [
			{
				contest: "second_vote",
				basis: "all",
				elections_count: 20,
				compared_elections_count: 18,
				led: [
					{
						party: pMeta("cdu"),
						printed_name: "CDU/CSU",
						count: 16,
						basis: "all",
						elections: TWENTY_ELECTIONS.filter((_, i) => ![5, 12, 13, 18].includes(i)).map((e) => ({
							election: e.slug,
							date: e.date,
							year: e.year,
							tied: false,
							basis: "all",
						})),
					},
					{
						party: pMeta("spd"),
						printed_name: null,
						count: 4,
						basis: "all",
						elections: [5, 12, 13, 18].map((i) => ({
							election: TWENTY_ELECTIONS[i].slug,
							date: TWENTY_ELECTIONS[i].date,
							year: TWENTY_ELECTIONS[i].year,
							tied: false,
							basis: "all",
						})),
					},
				],
				first: {
					election: "bundestagswahl-1953",
					date: "1953-09-06",
					year: 1953,
					basis: "all",
					top_two: [
						{ party: pMeta("cdu"), printed_name: "CDU/CSU", share_percent: 42.5, votes: null },
						{ party: pMeta("spd"), printed_name: null, share_percent: 28.8, votes: null },
					],
				},
				last: {
					election: "bundestagswahl-2025",
					date: "2025-02-23",
					year: 2025,
					basis: "all",
					top_two: [
						{ party: pMeta("cdu"), printed_name: "CDU/CSU", share_percent: 28.7, votes: null },
						{ party: pMeta("spd"), printed_name: null, share_percent: 18.3, votes: null },
					],
				},
			},
		],
	};
	fed.reference_series = [gerRef];
	await writeFile(fedPath, JSON.stringify(fed, null, 2), "utf8");

	// 2. European history: exactly 2 elections -> few-elections sentence, zero panels.
	const euPath = path.join(arsDir, "history/european.json");
	const eu = JSON.parse(await readFile(euPath, "utf8"));
	const euBasePt = eu.turnout.points[0];
	eu.turnout.points = [
		{ ...structuredClone(euBasePt), election: "europawahl-2019", date: "2019-05-26" },
		{ ...structuredClone(euBasePt), election: "europawahl-2024", date: "2024-06-09" },
	];
	for (const s of eu.series) {
		const p0 = s.points[0];
		s.points = [
			{ ...structuredClone(p0), election: "europawahl-2019", date: "2019-05-26" },
			{ ...structuredClone(p0), election: "europawahl-2024", date: "2024-06-09" },
		];
	}
	await writeFile(euPath, JSON.stringify(eu, null, 2), "utf8");

	// 3. Municipal history: 4 elections, only 2 comparisons (< 3 -> no Change view),
	//    <= 10 unfolded including an ended party (stays as panel!).
	const munPath = path.join(arsDir, "history/municipal_council.json");
	const mun = JSON.parse(await readFile(munPath, "utf8"));
	const munDates = [
		{ slug: "gemeindewahl-2008", date: "2008-05-25", year: 2008 },
		{ slug: "gemeindewahl-2013", date: "2013-05-26", year: 2013 },
		{ slug: "gemeindewahl-2018", date: "2018-05-06", year: 2018 },
		{ slug: "gemeindewahl-2023", date: "2023-05-14", year: 2023 },
	];
	const munSampleTp = mun.turnout.points[0];
	mun.turnout.points = munDates.map((d, idx) => ({
		...structuredClone(munSampleTp),
		election: d.slug,
		date: d.date,
		joined: idx === 1 || idx === 3,
		break_reason: idx === 2 ? { de: "Wahlrecht 2018 geändert.", en: "Electoral rules changed in 2018." } : null,
	}));
	for (const s of mun.series) {
		const baseVal = s.points[0]?.share_percent ?? 12.0;
		s.points = munDates.map((d, idx) => ({
			election: d.slug,
			date: d.date,
			basis: "all",
			printed_name: null,
			votes: Math.round(baseVal * 25),
			share_percent: baseVal,
			joined: idx === 1 || idx === 3,
			break_reason: idx === 2 ? { de: "Wahlrecht 2018 geändert.", en: "Electoral rules changed in 2018." } : null,
			comparison:
				idx === 1 || idx === 3
					? { with: munDates[idx - 1].slug, points: 0.5, previous_share_percent: baseVal, votes: 12, reason: null }
					: {
							with: idx > 0 ? munDates[idx - 1].slug : null,
							points: null,
							previous_share_percent: null,
							votes: null,
							reason: null,
						},
		}));
	}
	// Add 1 ended unfolded party (total unfolded <= 10 -> must remain a panel!).
	mun.series.push({
		contest: "single",
		party: pMeta("ended-alt"),
		folded: false,
		latest_presence: "ended_or_absent",
		points: munDates.map((d, idx) => ({
			election: d.slug,
			date: d.date,
			basis: "all",
			printed_name: null,
			votes: idx < 2 ? 210 : null,
			share_percent: idx < 2 ? 8.4 : null,
			joined: idx === 1,
			break_reason: null,
			comparison:
				idx === 1
					? { with: munDates[0].slug, points: 0.2, previous_share_percent: 8.2, votes: 5, reason: null }
					: { with: null, points: null, previous_share_percent: null, votes: null, reason: null },
		})),
	});
	mun.findings = [
		{
			contest: "single",
			basis: "all",
			elections_count: 4,
			compared_elections_count: 2,
			led: [
				{
					party: pMeta("cdu"),
					printed_name: null,
					count: 4,
					basis: "all",
					elections: munDates.map((d) => ({
						election: d.slug,
						date: d.date,
						year: d.year,
						tied: false,
						basis: "all",
					})),
				},
			],
			first: {
				election: "gemeindewahl-2008",
				date: "2008-05-25",
				year: 2008,
				basis: "all",
				top_two: [
					{ party: pMeta("cdu"), printed_name: null, share_percent: 38.0, votes: 950 },
					{ party: pMeta("spd"), printed_name: null, share_percent: 29.0, votes: 725 },
				],
			},
			last: {
				election: "gemeindewahl-2023",
				date: "2023-05-14",
				year: 2023,
				basis: "all",
				top_two: [
					{ party: pMeta("cdu"), printed_name: null, share_percent: 36.0, votes: 900 },
					{ party: pMeta("spd"), printed_name: null, share_percent: 24.0, votes: 600 },
				],
			},
		},
	];
	await writeFile(munPath, JSON.stringify(mun, null, 2), "utf8");

	// 4. Oberdorf place: 20-election federal series (ballot box + municipality + Germany ref),
	//    plus 2-election municipal series (few-elections sentence on Place page!).
	const obPath = path.join(arsDir, "places/oberdorf.json");
	const ob = JSON.parse(await readFile(obPath, "utf8"));
	const obFed = ob.kinds.find((k) => k.kind === "federal");
	obFed.turnout.points = TWENTY_ELECTIONS.map((el, idx) => ({
		election: el.slug,
		date: el.date,
		turnout: {
			basis: "ballot_box",
			entitled: 1000,
			voters: 620,
			turnout_percent: null,
			turnout_of_100: null,
			ballot_box_percent: 62.0,
			with_card: 200,
			with_card_percent: 20.0,
			valid: 610,
			invalid: 10,
		},
		turnout_of_100: null,
		joined: idx > 0 && idx !== 10,
		break_reason: idx === 10 ? ownBreak : null,
	}));
	obFed.series = [
		{ party: pMeta("cdu"), folded: false, shares: cduShares.map((v) => (v !== null ? v + 2 : null)) },
		{ party: pMeta("spd"), folded: false, shares: spdShares.map((v) => (v !== null ? v - 1 : null)) },
		{ party: pMeta("afd"), folded: false, shares: afdShares },
		{ party: pMeta("gruene"), folded: false, shares: grnShares },
		{ party: pMeta("fdp"), folded: false, shares: fdpShares },
		{ party: pMeta("die-linke"), folded: false, shares: linkeShares },
		{ party: pMeta("oedp"), folded: true, shares: smallFoldedShares },
	].map((item) => ({
		contest: "second_vote",
		party: item.party,
		folded: item.folded,
		latest_presence: item.shares.at(-1) !== null ? "stood" : "ended_or_absent",
		points: makePoints(item.shares, { breakIdx: 10, breakReason: ownBreak, basis: "ballot_box" }),
	}));
	obFed.municipality_series = [
		{ party: pMeta("cdu"), folded: false, shares: cduShares },
		{ party: pMeta("spd"), folded: false, shares: spdShares },
		{ party: pMeta("afd"), folded: false, shares: afdShares },
		{ party: pMeta("gruene"), folded: false, shares: grnShares },
		{ party: pMeta("fdp"), folded: false, shares: fdpShares },
		{ party: pMeta("die-linke"), folded: false, shares: linkeShares },
		{ party: pMeta("oedp"), folded: true, shares: smallFoldedShares },
	].map((item) => ({
		contest: "second_vote",
		party: item.party,
		folded: item.folded,
		latest_presence: item.shares.at(-1) !== null ? "stood" : "ended_or_absent",
		points: makePoints(item.shares, { breakIdx: -1, basis: "ballot_box" }),
	}));
	obFed.reference_series = [gerRef];
	obFed.findings = structuredClone(fed.findings);

	const obMun = ob.kinds.find((k) => k.kind === "municipal_council");
	if (obMun) {
		const tp0 = obMun.turnout.points[0];
		obMun.turnout.points = [
			{ ...structuredClone(tp0), election: "gemeindewahl-2018", date: "2018-05-06" },
			{ ...structuredClone(tp0), election: "gemeindewahl-2023", date: "2023-05-14" },
		];
		for (const list of [obMun.series, obMun.municipality_series]) {
			for (const s of list) {
				const p0 = s.points[0];
				s.points = [
					{ ...structuredClone(p0), election: "gemeindewahl-2018", date: "2018-05-06" },
					{ ...structuredClone(p0), election: "gemeindewahl-2023", date: "2023-05-14" },
				];
			}
		}
	}
	await writeFile(obPath, JSON.stringify(ob, null, 2), "utf8");

	// 5. Erlenhagen-Mitte place: 6-election federal series (2005–2025, 5 comparisons)
	//    so <= 8 desktop bar labels (.tp-clabel) render on screen and under print emulation (M4, M7).
	const emPath = path.join(arsDir, "places/erlenhagen-mitte.json");
	const em = JSON.parse(await readFile(emPath, "utf8"));
	const emFed = em.kinds.find((k) => k.kind === "federal");
	const sixSlice = (arr) => arr.slice(14);
	emFed.turnout.points = sixSlice(obFed.turnout.points).map((tp, idx) => ({
		...structuredClone(tp),
		joined: idx > 0,
		break_reason: null,
	}));
	const trimSeries = (list) =>
		list.map((s) => ({
			...structuredClone(s),
			points: sixSlice(s.points).map((pt, idx) => ({
				...structuredClone(pt),
				joined: idx > 0 && pt.share_percent !== null,
				break_reason: null,
				comparison:
					idx === 0
						? { with: null, points: null, previous_share_percent: null, votes: null, reason: null }
						: pt.comparison,
			})),
		}));
	emFed.series = trimSeries(obFed.series);
	emFed.municipality_series = trimSeries(obFed.municipality_series);
	emFed.reference_series = [
		{
			...structuredClone(gerRef),
			series: trimSeries(gerRef.series),
		},
	];
	emFed.findings = [];
	await writeFile(emPath, JSON.stringify(em, null, 2), "utf8");
}

export const TWENTY_SLUGS = TWENTY_ELECTIONS.map((e) => e.slug);
