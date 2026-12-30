// Regression tests reproducing Review 1 turnout & start findings (H1, M1, M2, M3).

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildHomeTurnoutSummary, buildTurnoutViewModel } from "../src/lib/history-view-models.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApi = path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001");

async function loadFixture() {
	const catalogue = JSON.parse(await readFile(path.join(fixtureApi, "../039990001001.json"), "utf8"));
	const turnoutHistory = JSON.parse(await readFile(path.join(fixtureApi, "turnout.json"), "utf8"));
	const detailsBySlug = new Map();
	for (const ref of catalogue.elections) {
		detailsBySlug.set(
			ref.slug,
			JSON.parse(await readFile(path.join(fixtureApi, `elections/${ref.slug}.json`), "utf8")),
		);
	}
	return { catalogue, turnoutHistory, detailsBySlug };
}

function withGermanyRef(detail, turnoutPercent, withCardPercent) {
	return {
		...detail,
		references: [
			{
				area: { key: "germany", name: { de: "Deutschland", en: "Germany" } },
				result: [
					{
						kind: "second_vote",
						options: [],
						turnout: {
							basis: "all",
							entitled: 60000000,
							voters: 48000000,
							turnout_percent: turnoutPercent,
							ballot_box_percent: null,
							with_card: null,
							with_card_percent: withCardPercent,
							valid: null,
							invalid: null,
						},
					},
				],
			},
		],
	};
}

test("H1: turnout stepper never captions an election that took place as 'keine Wahl' / 'no election'", async () => {
	const { catalogue, turnoutHistory } = await loadFixture();
	const cat = structuredClone(catalogue);
	cat.gaps.push({
		kind: "municipal_council",
		from: "2013-05-26",
		to: "2013-05-26",
		missing: "votes",
		note: {
			de: "Gemeindewahl 2013: nur Gewählte veröffentlicht.",
			en: "2013 municipal council election: elected members only.",
		},
	});
	const th = {
		...turnoutHistory,
		series: [
			{
				kind: "federal",
				points: [
					{
						election: "bundestagswahl-2013",
						date: "2013-09-22",
						turnout: {
							basis: "all",
							entitled: 9000,
							voters: 6500,
							turnout_percent: 72.2,
							ballot_box_percent: null,
							with_card: 1200,
							with_card_percent: 13.3,
							valid: 6400,
							invalid: 100,
						},
						joined: true,
						break_reason: null,
					},
				],
			},
			{
				kind: "district_council",
				points: [
					{
						election: "kreiswahl-2008",
						date: "2008-05-25",
						turnout: {
							basis: "all",
							entitled: 9157,
							voters: 4652,
							turnout_percent: 50.8,
							ballot_box_percent: null,
							with_card: 527,
							with_card_percent: 5.8,
							valid: 4530,
							invalid: 122,
						},
						joined: false,
						break_reason: null,
					},
					{
						election: "kreiswahl-2013",
						date: "2013-05-26",
						turnout: {
							basis: "unknown",
							entitled: 9163,
							voters: 4285,
							turnout_percent: null,
							ballot_box_percent: null,
							with_card: null,
							with_card_percent: null,
							valid: 4198,
							invalid: null,
						},
						joined: false,
						break_reason: {
							de: "Quelle nennt Briefwahlbasis nicht.",
							en: "Source does not state postal basis.",
						},
					},
					{
						election: "kreiswahl-2018",
						date: "2018-05-06",
						turnout: {
							basis: "all",
							entitled: 9237,
							voters: 4306,
							turnout_percent: 46.6,
							ballot_box_percent: null,
							with_card: 866,
							with_card_percent: 9.4,
							valid: 4241,
							invalid: 65,
						},
						joined: false,
						break_reason: null,
					},
				],
			},
			{
				kind: "municipal_council",
				points: [
					{
						election: "gemeindewahl-2008",
						date: "2008-05-25",
						turnout: {
							basis: "unknown",
							entitled: 9134,
							voters: 4644,
							turnout_percent: null,
							ballot_box_percent: null,
							with_card: null,
							with_card_percent: null,
							valid: 4548,
							invalid: 96,
						},
						joined: false,
						break_reason: null,
					},
					{
						election: "gemeindewahl-2018",
						date: "2018-05-06",
						turnout: {
							basis: "all",
							entitled: 9228,
							voters: 4307,
							turnout_percent: 46.7,
							ballot_box_percent: null,
							with_card: 866,
							with_card_percent: 9.4,
							valid: 4246,
							invalid: 61,
						},
						joined: false,
						break_reason: {
							de: "Gemeindewahl 2013: nur Gewählte veröffentlicht.",
							en: "2013 municipal council election: elected members only.",
						},
					},
				],
			},
		],
	};

	for (const [locale, forbidden] of [
		["de", "keine Wahl"],
		["en", "no election"],
	]) {
		const vm = buildTurnoutViewModel(th, cat, locale);
		for (const panelGroup of [vm.turnoutPanels, vm.postalPanels]) {
			assert.ok(panelGroup);
			const muni = panelGroup.panels.find((p) => p.partyKey === "municipal_council");
			const dist = panelGroup.panels.find((p) => p.partyKey === "district_council");
			assert.ok(muni && dist);

			// 2008-05-25: municipal_council voted on the exact same date with unknown basis.
			const muni2008 = muni.captions.find((c) => c.key === "2008-05-25");
			assert.ok(muni2008);
			assert.notEqual(
				muni2008.shareText,
				forbidden,
				`${locale} ${panelGroup.mode}: 2008 municipal election must not say '${forbidden}'`,
			);

			// 2013-05-26 is its own step: both municipal (in gaps) and district (in turnout.json) voted on 2013-05-26.
			const muni2013 = muni.captions.find((c) => c.key === "2013-05-26");
			const dist2013 = dist.captions.find((c) => c.key === "2013-05-26");
			assert.ok(muni2013 && dist2013);
			assert.notEqual(
				muni2013.shareText,
				forbidden,
				`${locale} ${panelGroup.mode}: 2013 municipal election must not say '${forbidden}'`,
			);
			assert.notEqual(
				dist2013.shareText,
				forbidden,
				`${locale} ${panelGroup.mode}: 2013 district election must not say '${forbidden}'`,
			);

			// Control: federal did NOT hold an election in 2008 -> 'keine Wahl' / 'no election' stays true there.
			const fed = panelGroup.panels.find((p) => p.partyKey === "federal");
			assert.equal(fed?.captions.find((c) => c.key === "2008-05-25")?.shareText, forbidden);
		}
	}
});

test("M1: buildTurnoutViewModel exposes reference turnout and polling-card shares in rows and CSV", async () => {
	const { catalogue, turnoutHistory, detailsBySlug } = await loadFixture();
	detailsBySlug.set("bundestagswahl-2025", withGermanyRef(detailsBySlug.get("bundestagswahl-2025"), 82.5, 36.8));
	detailsBySlug.set("bundestagswahl-2021", withGermanyRef(detailsBySlug.get("bundestagswahl-2021"), 76.4, 47.3));

	for (const [locale, areaName, turnout2021, card2021] of [
		["de", "Deutschland", "76,4", "47,3"],
		["en", "Germany", "76.4", "47.3"],
	]) {
		const vm = buildTurnoutViewModel(turnoutHistory, catalogue, locale, detailsBySlug);
		const row2021 = vm.rows.find((r) => r.slug === "bundestagswahl-2021");
		assert.ok(row2021, `${locale}: missing bundestagswahl-2021 row`);
		assert.ok(
			Array.isArray(row2021.references) && row2021.references.length === 1,
			`${locale}: missing references on 2021 row`,
		);
		assert.equal(row2021.references[0].areaName, areaName);
		assert.ok(row2021.references[0].turnoutPercentText.includes(turnout2021));
		assert.ok(row2021.references[0].withCardPercentText.includes(card2021));

		const csv = decodeURIComponent(vm.csvHref.slice("data:text/csv;charset=utf-8,".length));
		assert.ok(
			csv.includes(areaName) && csv.includes("76.4") && csv.includes("47.3"),
			`${locale}: CSV missing 2021 reference`,
		);
	}
});

test("M2: buildHomeTurnoutSummary omits reference when latest election has no reference (never falls back to older election)", async () => {
	const { catalogue, turnoutHistory, detailsBySlug } = await loadFixture();
	detailsBySlug.set("bundestagswahl-2021", withGermanyRef(detailsBySlug.get("bundestagswahl-2021"), 76.4, 47.3));
	detailsBySlug.set("bundestagswahl-2025", { ...detailsBySlug.get("bundestagswahl-2025"), references: [] });

	const summary = buildHomeTurnoutSummary(turnoutHistory, "de", { catalogue, detailsBySlug });
	const fedRow = summary.rows.find((r) => r.kind === "federal");
	assert.ok(fedRow);
	assert.equal(fedRow.lastYear, "2025");
	assert.equal(fedRow.refText, null, `2025 has no reference, got "${fedRow.refText}"`);
});

test("Decisions #7: turnout break note is emitted ONLY when a point is drawn on BOTH sides of the break", async () => {
	const { catalogue, turnoutHistory } = await loadFixture();
	const mkPt = (slug, date, basis, pct, cardPct, joined, reason) => ({
		election: slug,
		date,
		turnout: {
			basis,
			entitled: 9200,
			voters: 4300,
			turnout_percent: pct,
			ballot_box_percent: null,
			with_card: cardPct !== null ? 860 : null,
			with_card_percent: cardPct,
			valid: 4200,
			invalid: 100,
		},
		joined,
		break_reason: reason,
	});

	// Leading null (2008) before first drawn point (2018): NO drawn point on the left -> NO break note.
	const leadingOnly = {
		...turnoutHistory,
		series: [
			{
				kind: "municipal_council",
				points: [
					mkPt("gemeindewahl-2008", "2008-05-25", "unknown", null, null, false, null),
					mkPt("gemeindewahl-2018", "2018-05-06", "all", 46.7, 9.4, false, {
						de: "Gemeindewahl 2013: Die archivierte Bekanntmachung nennt nur die Gewählten.",
						en: "2013 municipal council election: archived notice lists elected members only.",
					}),
				],
			},
		],
	};
	const vmLeading = buildTurnoutViewModel(leadingOnly, catalogue, "de");
	assert.deepEqual(
		vmLeading.turnoutPanels?.breakReasons ?? [],
		[],
		"No break note when series has no drawn point before the gap",
	);
	assert.deepEqual(
		vmLeading.postalPanels?.breakReasons ?? [],
		[],
		"No postal break note when series has no drawn point before the gap",
	);

	// Trailing null (2023) after last drawn point (2018): NO drawn point on the right -> NO break note.
	const trailingOnly = {
		...turnoutHistory,
		series: [
			{
				kind: "municipal_council",
				points: [
					mkPt("gemeindewahl-2018", "2018-05-06", "all", 46.7, 9.4, false, null),
					mkPt("gemeindewahl-2023", "2023-05-14", "unknown", null, null, false, {
						de: "Briefwahlbasis unklar.",
						en: "Postal basis unstated.",
					}),
				],
			},
		],
	};
	const vmTrailing = buildTurnoutViewModel(trailingOnly, catalogue, "de");
	assert.deepEqual(
		vmTrailing.turnoutPanels?.breakReasons ?? [],
		[],
		"No break note when series has no drawn point after the gap",
	);

	// Drawn points on BOTH sides (2008 and 2018, with null 2013 between): break note MUST be shown.
	const bothSides = {
		...turnoutHistory,
		series: [
			{
				kind: "district_council",
				points: [
					mkPt("kreiswahl-2008", "2008-05-25", "all", 50.8, 5.8, false, null),
					mkPt("kreiswahl-2013", "2013-05-26", "unknown", null, null, false, {
						de: "Quelle nennt Briefwahlbasis nicht.",
						en: "Source does not state postal basis.",
					}),
					mkPt("kreiswahl-2018", "2018-05-06", "all", 46.6, 9.4, false, {
						de: "Die Quelle der vorherigen Wahl gibt nicht an, ob Briefwahlstimmen enthalten sind.",
						en: "The previous election's source does not state whether postal votes are included.",
					}),
				],
			},
		],
	};
	const vmBoth = buildTurnoutViewModel(bothSides, catalogue, "de");
	assert.equal(vmBoth.turnoutPanels?.breakReasons.length, 1, "Break with drawn points on both sides must be reported");
	assert.equal(vmBoth.turnoutPanels?.breakReasons[0]?.period, "2008–2018");
});

test("Review 2 L3: a later election counted only at the ballot box is reported on Start and in Turnout sentences", async () => {
	const { catalogue, turnoutHistory } = await loadFixture();
	const th = {
		...turnoutHistory,
		series: [
			{
				kind: "municipal_council",
				points: [
					{
						election: "gemeindewahl-2018",
						date: "2018-05-06",
						turnout: {
							basis: "all",
							entitled: 9000,
							voters: 4203,
							turnout_percent: 46.7,
							ballot_box_percent: null,
							with_card: null,
							with_card_percent: null,
							valid: 4100,
							invalid: 103,
						},
						joined: false,
						break_reason: null,
					},
					{
						election: "gemeindewahl-2023",
						date: "2023-05-14",
						turnout: {
							basis: "ballot_box",
							entitled: 9000,
							voters: 2808,
							turnout_percent: null,
							ballot_box_percent: 31.2,
							with_card: null,
							with_card_percent: null,
							valid: 2750,
							invalid: 58,
						},
						joined: false,
						break_reason: null,
					},
				],
			},
		],
	};

	for (const [locale, pctText, bbPhrase] of [
		["de", "31,2", "im Wahllokal"],
		["en", "31.2", "polling station"],
	]) {
		const home = buildHomeTurnoutSummary(th, locale, { catalogue });
		assert.ok(
			home.ballotBoxLines.some((l) => l.includes("2023") && l.includes(pctText) && l.includes(bbPhrase)),
			`${locale}: Start must report later 2023 ballot-box election, got ${JSON.stringify(home.ballotBoxLines)}`,
		);

		const turnoutVm = buildTurnoutViewModel(th, catalogue, locale);
		assert.ok(
			turnoutVm.sentences.some((s) => s.includes("2023") && s.includes(pctText) && s.includes(bbPhrase)),
			`${locale}: Turnout sentences must report later 2023 ballot-box election, got ${JSON.stringify(turnoutVm.sentences)}`,
		);
	}
});

test("Review 2 M1: full / unknown / full names the middle election's year and own reason, adds it as a step, and explains every 'keine Angabe'", async () => {
	const { catalogue, turnoutHistory } = await loadFixture();
	const cat = structuredClone(catalogue);
	cat.gaps.push({
		kind: "municipal_council",
		from: "2013-05-26",
		to: "2013-05-26",
		missing: "votes",
		note: {
			de: "Gemeindewahl 2013: Die archivierte Bekanntmachung nennt nur die Gewählten.",
			en: "2013 municipal council election: archived notice lists elected members only.",
		},
	});
	const mkPt = (slug, date, basis, pct, cardPct, joined, reason) => ({
		election: slug,
		date,
		turnout: {
			basis,
			entitled: 9000,
			voters: 5500,
			turnout_percent: pct,
			ballot_box_percent: null,
			with_card: cardPct !== null ? 1000 : null,
			with_card_percent: cardPct,
			valid: 5400,
			invalid: 100,
		},
		joined,
		break_reason: reason,
	});

	const th = {
		...turnoutHistory,
		series: [
			{
				kind: "state",
				points: [
					mkPt("landtagswahl-2009", "2009-09-27", "all", 73.4, 12.7, false, null),
					mkPt("landtagswahl-2012", "2012-05-06", "unknown", null, null, false, {
						de: "Die Quelle dieser Wahl gibt nicht an, ob Briefwahlstimmen enthalten sind.",
						en: "This election's source does not state whether postal votes are included.",
					}),
					mkPt("landtagswahl-2017", "2017-05-07", "all", 63.7, 12.1, false, {
						de: "Die Quelle der vorherigen Wahl gibt nicht an, ob Briefwahlstimmen enthalten sind.",
						en: "The previous election's source does not state whether postal votes are included.",
					}),
				],
			},
			{
				kind: "district_council",
				points: [
					mkPt("kreiswahl-2008", "2008-05-25", "all", 50.8, 5.8, false, null),
					mkPt("kreiswahl-2013", "2013-05-26", "unknown", null, null, false, {
						de: "Die Quelle dieser Wahl gibt nicht an, ob Briefwahlstimmen enthalten sind.",
						en: "This election's source does not state whether postal votes are included.",
					}),
					mkPt("kreiswahl-2018", "2018-05-06", "all", 46.6, 9.4, false, {
						de: "Die Quelle der vorherigen Wahl gibt nicht an, ob Briefwahlstimmen enthalten sind.",
						en: "The previous election's source does not state whether postal votes are included.",
					}),
				],
			},
			{
				kind: "municipal_council",
				points: [
					mkPt("gemeindewahl-2008", "2008-05-25", "unknown", null, null, false, null),
					mkPt("gemeindewahl-2018", "2018-05-06", "all", 46.7, 9.4, false, {
						de: "Gemeindewahl 2013: Die archivierte Bekanntmachung nennt nur die Gewählten.",
						en: "2013 municipal council election: archived notice lists elected members only.",
					}),
				],
			},
		],
	};

	for (const [locale, notStatedWord, prevPhrase, ownPhrase] of [
		["de", "keine Angabe", "vorherigen Wahl", "dieser Wahl"],
		["en", "not stated", "previous election", "This election"],
	]) {
		const vm = buildTurnoutViewModel(th, cat, locale);
		const tp = vm.turnoutPanels;
		assert.ok(tp, `${locale}: turnoutPanels must exist`);

		// 1. Middle unplotted election 2012-05-06 and 2013-05-26 MUST be selectable steps.
		const stepKeys = tp.steps.map((s) => s.key);
		assert.ok(stepKeys.includes("2012-05-06"), `${locale}: 2012-05-06 must be a step, got ${JSON.stringify(stepKeys)}`);
		assert.ok(stepKeys.includes("2013-05-26"), `${locale}: 2013-05-26 must be a step, got ${JSON.stringify(stepKeys)}`);

		// 2. Break note for state (2009..2017) names 2012 and uses its own reason (never "previous election" about 2009).
		const stateBreak = tp.breakReasons.find((b) => b.period.includes("2009") || b.reason.includes("2012"));
		assert.ok(stateBreak, `${locale}: missing state break reason`);
		assert.ok(
			`${stateBreak.period} ${stateBreak.reason}`.includes("2012"),
			`${locale}: state break must name 2012, got "${stateBreak.period}: ${stateBreak.reason}"`,
		);
		assert.equal(
			stateBreak.reason.includes(prevPhrase),
			false,
			`${locale}: state break must use 2012's own reason, not "${prevPhrase}": "${stateBreak.reason}"`,
		);
		assert.ok(
			stateBreak.reason.includes(ownPhrase),
			`${locale}: state break should include 2012's own reason ("${ownPhrase}"), got "${stateBreak.reason}"`,
		);

		// 3. Decision #7 still holds: municipal_council (starts 2018) emits NO break note.
		assert.equal(
			tp.breakReasons.some((b) => b.labels.some((l) => /Gemeinde|Municipal/i.test(l))),
			false,
			`${locale}: municipal_council has no drawn point before 2018, must not appear in breakReasons`,
		);

		// 4. Every "keine Angabe" / "not stated" across all panels and steps has a named reason on the page
		// (either in breakReasons or in omittedTurnoutNotes).
		const allReasonsText = [
			...tp.breakReasons.map((b) => `${b.period} (${b.labels.join(", ")}): ${b.reason}`),
			...vm.omittedTurnoutNotes,
		].join("\n");
		for (const panel of tp.panels) {
			for (const cap of panel.captions) {
				if (cap.shareText !== notStatedWord) continue;
				const year = cap.key.slice(0, 4);
				assert.ok(
					allReasonsText.includes(year),
					`${locale}: panel ${panel.shortName} shows '${notStatedWord}' at ${cap.key} without any reason naming ${year} on the page. Reasons:\n${allReasonsText}`,
				);
			}
		}
		// Specifically verify 2008 municipal and 2013 municipal are explained in omittedTurnoutNotes.
		assert.ok(
			vm.omittedTurnoutNotes.some((n) => n.includes("2008")),
			`${locale}: omittedTurnoutNotes must explain 2008 municipal council, got ${JSON.stringify(vm.omittedTurnoutNotes)}`,
		);
		assert.ok(
			vm.omittedTurnoutNotes.some((n) => n.includes("2013")),
			`${locale}: omittedTurnoutNotes must explain 2013 municipal council, got ${JSON.stringify(vm.omittedTurnoutNotes)}`,
		);
	}
});

function turnoutPoint(year, turnout) {
	const empty = { entitled: null, voters: null, with_card: null, with_card_percent: null, valid: null, invalid: null };
	return {
		election: `europawahl-${year}`,
		date: `${year}-06-10`,
		turnout: { ...empty, basis: "all", turnout_percent: null, ballot_box_percent: null, ...turnout },
		joined: true,
		break_reason: null,
	};
}

test("a ballot-box figure between two full ones is a gap, in the turnout panel and in the row on Start", async () => {
	const { catalogue } = await loadFixture();
	const points = [
		turnoutPoint(2009, { turnout_percent: 70 }),
		turnoutPoint(2014, { basis: "ballot_box", ballot_box_percent: 41 }),
		turnoutPoint(2019, { turnout_percent: 72 }),
	];
	const history = { series: [{ kind: "european", points }] };
	const panel = buildTurnoutViewModel(history, catalogue, "de").turnoutPanels.panels[0];
	assert.deepEqual(
		panel.shareGeometry.ownPoints.map((p) => p.value),
		[70, null, 72],
	);
	const [row] = buildHomeTurnoutSummary(history, "de", { catalogue }).rows;
	assert.equal(row.sparkline.ownPoints.length, 2, "Start must draw the two full figures only");
});

test("an election without a figure for the larger area interrupts that area's line", async () => {
	const { catalogue, detailsBySlug } = await loadFixture();
	const [anyDetail] = detailsBySlug.values();
	const points = [2009, 2014, 2019].map((year) => turnoutPoint(year, { turnout_percent: 70 }));
	const history = { series: [{ kind: "european", points }] };
	const details = new Map([
		["europawahl-2009", withGermanyRef(anyDetail, 60, null)],
		["europawahl-2014", { ...anyDetail, references: [] }],
		["europawahl-2019", withGermanyRef(anyDetail, 62, null)],
	]);
	const panel = buildTurnoutViewModel(history, catalogue, "de", details).turnoutPanels.panels[0];
	assert.deepEqual(
		panel.shareGeometry.referenceLines.map((line) => line.points.map((p) => p.value)),
		[[60, null, 62]],
		"the panel must not bridge 2014",
	);
	const [row] = buildHomeTurnoutSummary(history, "de", { catalogue, detailsBySlug: details }).rows;
	assert.deepEqual(row.sparkline.refSegments, [], "Start must not bridge 2014");
	assert.equal(row.sparkline.refIsolatedPoints.length, 2);
});

test("the legend on Start names every larger area whose line is drawn", async () => {
	const { catalogue, detailsBySlug } = await loadFixture();
	const [anyDetail] = detailsBySlug.values();
	const inState = structuredClone(withGermanyRef(anyDetail, 60, null));
	inState.references[0].area = { key: "state-91", name: { de: "Musterland", en: "Sampleland" } };
	const history = {
		series: [
			{ kind: "federal", points: [turnoutPoint(2009, { turnout_percent: 70 })] },
			{ kind: "state", points: [turnoutPoint(2014, { turnout_percent: 60 })] },
		],
	};
	const details = new Map([
		["europawahl-2009", withGermanyRef(anyDetail, 60, null)],
		["europawahl-2014", inState],
	]);
	const summary = buildHomeTurnoutSummary(history, "de", { catalogue, detailsBySlug: details });
	assert.deepEqual(summary.referenceAreaNames, ["Deutschland", "Musterland"]);
});
