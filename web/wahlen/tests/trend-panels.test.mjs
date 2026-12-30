// Unit tests for TrendPanels pure geometry, zero-arithmetic models,
// series finding sentences, >10 cap, distinct neutral shapes, and reference
// rows in folded tables & CSV (Concept 3.2, 3.3, 3.4, 3.9, 5).

import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildFewElectionsSentence, buildSeriesFindingsSentences } from "../src/lib/series-finding-sentences.ts";
import { computeTrendChangeLayout, computeTrendShareLayout } from "../src/lib/trend-panels-layout.ts";
import { buildHistoryTrendModel, buildPlaceTrendModel } from "../src/lib/trend-panels-models.ts";
import { buildTrendTableNote } from "../src/lib/trend-table-models.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApi = path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001");

async function loadFixture() {
	const catalogue = JSON.parse(
		await readFile(path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001.json"), "utf8"),
	);
	const federalHistory = JSON.parse(await readFile(path.join(fixtureApi, "history/federal.json"), "utf8"));
	const oberdorf = JSON.parse(await readFile(path.join(fixtureApi, "places/oberdorf.json"), "utf8"));
	const detailsBySlug = new Map();
	for (const ref of catalogue.elections) {
		detailsBySlug.set(
			ref.slug,
			JSON.parse(await readFile(path.join(fixtureApi, `elections/${ref.slug}.json`), "utf8")),
		);
	}
	return { catalogue, federalHistory, oberdorf, detailsBySlug };
}

test("buildSeriesFindingsSentences covers single leader, multi-leader, ties, top two, and reference leaders (DE & EN)", () => {
	const findings = {
		contest: "second_vote",
		elections_count: 6,
		led: [
			{
				party: { key: "cdu", name: "CDU", short_name: "CDU" },
				printed_name: null,
				count: 4,
				elections: [
					{ election: "bw-2002", year: 2002, tied: false },
					{ election: "bw-2009", year: 2009, tied: false },
					{ election: "bw-2013", year: 2013, tied: false },
					{ election: "bw-2025", year: 2025, tied: false },
				],
			},
			{
				party: { key: "spd", name: "SPD", short_name: "SPD" },
				printed_name: null,
				count: 2,
				elections: [
					{ election: "bw-2005", year: 2005, tied: true },
					{ election: "bw-2021", year: 2021, tied: false },
				],
			},
		],
		first: {
			election: "bw-2002",
			year: 2002,
			top_two: [
				{ party: { key: "cdu", name: "CDU", short_name: "CDU" }, printed_name: null, share_percent: 38.0, votes: 1900 },
				{ party: { key: "spd", name: "SPD", short_name: "SPD" }, printed_name: null, share_percent: 37.5, votes: 1875 },
			],
		},
		last: {
			election: "bw-2025",
			year: 2025,
			top_two: [
				{ party: { key: "cdu", name: "CDU", short_name: "CDU" }, printed_name: null, share_percent: 30.2, votes: 1510 },
				{ party: { key: "afd", name: "AfD", short_name: "AfD" }, printed_name: null, share_percent: 18.1, votes: 905 },
			],
		},
	};
	const referenceSeries = [
		{
			area: { key: "germany", name: { de: "Deutschland", en: "Germany" } },
			series: [],
			findings: [
				{
					contest: "second_vote",
					elections_count: 6,
					led: [
						{
							party: { key: "spd", name: "SPD", short_name: "SPD" },
							printed_name: null,
							count: 2,
							elections: [
								{ election: "bw-2002", year: 2002, tied: false },
								{ election: "bw-2021", year: 2021, tied: false },
							],
						},
						{
							party: { key: "cdu", name: "CDU/CSU", short_name: "CDU/CSU" },
							printed_name: "CDU/CSU",
							count: 4,
							elections: [
								{ election: "bw-2005", year: 2005, tied: false },
								{ election: "bw-2009", year: 2009, tied: false },
								{ election: "bw-2013", year: 2013, tied: false },
								{ election: "bw-2025", year: 2025, tied: false },
							],
						},
					],
					first: null,
					last: null,
				},
			],
		},
		{
			area: { key: "state", name: { de: "Schleswig-Holstein", en: "Schleswig-Holstein" } },
			series: [],
			findings: [findings],
		},
	];
	const orderedSlugs = ["bw-2002", "bw-2005", "bw-2009", "bw-2013", "bw-2021", "bw-2025"];

	const de = buildSeriesFindingsSentences({
		findings,
		referenceSeries,
		contest: "second_vote",
		orderedSlugs,
		basis: "all",
		locale: "de",
	});
	assert.ok(de.led && de.snapshots);
	assert.match(de.led.plainText, /CDU.*4 von 6 Wahlen/);
	assert.match(de.led.plainText, /2005.*gleichauf/);
	assert.match(de.snapshots.plainText, /2002.*CDU.*38,0.*SPD.*37,5/);
	assert.match(de.snapshots.plainText, /2025.*CDU.*30,2.*AfD.*18,1/);
	// Germany differed in 2002 (SPD vs CDU) and 2005 (CDU/CSU vs tied SPD); State matched so is omitted.
	assert.equal(de.referenceDifferences.length, 1);
	assert.match(de.referenceDifferences[0].plainText, /Deutschland/);
	assert.match(de.referenceDifferences[0].plainText, /SPD 2002/);
	assert.match(de.referenceDifferences[0].plainText, /CDU\/CSU 2005/);

	const en = buildSeriesFindingsSentences({
		findings,
		referenceSeries,
		contest: "second_vote",
		orderedSlugs,
		basis: "ballot_box",
		locale: "en",
	});
	assert.ok(en.led && en.snapshots);
	assert.match(en.led.plainText, /polling stations/i);
	assert.match(en.led.plainText, /CDU.*4 of 6/);
	assert.match(en.led.plainText, /2005.*tied/);
	assert.equal(en.referenceDifferences.length, 1);
	assert.match(en.referenceDifferences[0].plainText, /Germany/);
	assert.match(en.referenceDifferences[0].plainText, /2002/);
});

test("buildFewElectionsSentence renders 1- and 2-election sentences in DE & EN", () => {
	const oneDe = buildFewElectionsSentence({ areaName: "Erlenhagen", kind: "mayor", years: ["2022"], locale: "de" });
	const twoDe = buildFewElectionsSentence({
		areaName: "Erlenhagen",
		kind: "mayor",
		years: ["2016", "2022"],
		locale: "de",
	});
	const oneEn = buildFewElectionsSentence({ areaName: "Erlenhagen", kind: "mayor", years: ["2022"], locale: "en" });
	const twoEn = buildFewElectionsSentence({
		areaName: "Erlenhagen",
		kind: "mayor",
		years: ["2016", "2022"],
		locale: "en",
	});
	assert.ok(oneDe && twoDe && oneEn && twoEn);
	assert.match(oneDe.plainText, /2022/);
	assert.match(twoDe.plainText, /2016 und 2022/);
	assert.match(oneEn.plainText, /2022/);
	assert.match(twoEn.plainText, /2016 and 2022/);
	assert.equal(buildFewElectionsSentence({ areaName: "Erlenhagen", kind: "mayor", years: [], locale: "de" }), null);
});

test("computeTrendShareLayout uses true proportional years, shared 0-based scale, and independent breaks per line", () => {
	const timeline = [
		{ key: "e1", date: "2002-09-22", year: "2002" },
		{ key: "e2", date: "2005-09-18", year: "2005" },
		{ key: "e3", date: "2013-09-22", year: "2013" },
		{ key: "e4", date: "2025-02-23", year: "2025" },
	];
	const layout = computeTrendShareLayout(
		[
			{
				id: "cdu",
				markerShape: "circle",
				ownPoints: [
					{ key: "e1", date: "2002-09-22", value: 38.0, valueText: "38,0 %", joined: false },
					{ key: "e2", date: "2005-09-18", value: 36.0, valueText: "36,0 %", joined: true },
					{ key: "e3", date: "2013-09-22", value: 42.0, valueText: "42,0 %", joined: false },
					{ key: "e4", date: "2025-02-23", value: 31.0, valueText: "31,0 %", joined: true },
				],
				municipalityPoints: [
					{ key: "e1", date: "2002-09-22", value: 35.0, valueText: "35,0 %", joined: false },
					{ key: "e2", date: "2005-09-18", value: 34.0, valueText: "34,0 %", joined: true },
					{ key: "e3", date: "2013-09-22", value: 40.0, valueText: "40,0 %", joined: true },
					{ key: "e4", date: "2025-02-23", value: 29.0, valueText: "29,0 %", joined: true },
				],
				referenceLines: [
					{
						areaKey: "germany",
						style: "dotted",
						points: [
							{ key: "e1", date: "2002-09-22", value: 38.5, valueText: "38,5 %", joined: false },
							{ key: "e2", date: "2005-09-18", value: 35.2, valueText: "35,2 %", joined: true },
							{ key: "e3", date: "2013-09-22", value: 41.5, valueText: "41,5 %", joined: true },
							{ key: "e4", date: "2025-02-23", value: 28.5, valueText: "28,5 %", joined: true },
						],
					},
				],
			},
		],
		timeline,
	);

	// Shared y-scale from 0 to 50% (since max is 42%).
	assert.equal(layout.scaleMax, 50);
	assert.equal(layout.isMany, false);
	// Gap 2005->2013 (8 years) must be strictly wider than 2002->2005 (3 years).
	const gap01 = layout.cursors[1].x - layout.cursors[0].x;
	const gap12 = layout.cursors[2].x - layout.cursors[1].x;
	assert.ok(gap12 > gap01 * 2, `Expected 8y gap (${gap12}) > 2x 3y gap (${gap01})`);

	const panel = layout.panels[0];
	// Own line breaks at 2013 => 2 separate SVG segments.
	assert.equal(panel.own.segments.length, 2);
	// Municipality and reference lines stayed joined across 2013 => 1 continuous SVG segment each.
	assert.equal(panel.municipality?.segments.length, 1);
	assert.equal(panel.references[0].segments.length, 1);

	// M2: high first value (47.7% on 50% scale) must be placed below the first dot (topPct),
	// never pushed above the plot into .tp-refs; lower first value stays above dot <= 64%.
	const highLayout = computeTrendShareLayout(
		[
			{
				id: "high",
				markerShape: "circle",
				ownPoints: [
					{ key: "e1", date: "2002-09-22", value: 47.7, valueText: "47,7 %", joined: false },
					{ key: "e2", date: "2025-02-23", value: 30.0, valueText: "30,0 %", joined: true },
				],
				referenceLines: [],
			},
			{
				id: "low",
				markerShape: "circle",
				ownPoints: [
					{ key: "e1", date: "2002-09-22", value: 18.0, valueText: "18,0 %", joined: false },
					{ key: "e2", date: "2025-02-23", value: 22.0, valueText: "22,0 %", joined: true },
				],
				referenceLines: [],
			},
		],
		[timeline[0], timeline[3]],
	);
	const highLabel = highLayout.panels[0].firstLabel;
	const lowLabel = highLayout.panels[1].firstLabel;
	assert.ok(highLabel && lowLabel);
	assert.equal(highLabel.bottomPct, null, "High first label must not use bottomPct near top of plot");
	assert.ok(
		typeof highLabel.topPct === "number" && highLabel.topPct >= 15 && highLabel.topPct <= 62,
		`Expected high first label topPct in [15, 62], got ${highLabel.topPct}`,
	);
	assert.equal(lowLabel.topPct, null);
	assert.ok(
		typeof lowLabel.bottomPct === "number" && lowLabel.bottomPct <= 64,
		`Expected low first label bottomPct <= 64, got ${lowLabel.bottomPct}`,
	);
});

test("computeTrendChangeLayout builds symmetric positive/negative bars and toggles desktop labels at > 8 elections", () => {
	const timelineShort = Array.from({ length: 6 }, (_, i) => ({
		key: `e${i}`,
		date: `${2000 + i * 4}-09-22`,
		year: String(2000 + i * 4),
	}));
	const shortLayout = computeTrendChangeLayout(
		[
			{
				id: "cdu",
				bars: [
					{ key: "e0", date: "2000-09-22", value: null, status: "not_stated", valueText: "" },
					{ key: "e1", date: "2004-09-22", value: 4.5, status: "value", valueText: "+4,5" },
					{ key: "e2", date: "2008-09-22", value: -8.2, status: "value", valueText: "−8,2" },
					{ key: "e3", date: "2012-09-22", value: 0.0, status: "value", valueText: "0,0" },
					{ key: "e4", date: "2016-09-22", value: null, status: "new", valueText: "" },
					{ key: "e5", date: "2020-09-22", value: 2.1, status: "value", valueText: "+2,1" },
				],
			},
		],
		timelineShort,
	);
	assert.equal(shortLayout.showDesktopBarLabels, true);
	assert.equal(shortLayout.scaleMax, 10);
	const bars = shortLayout.panels[0].bars;
	assert.equal(bars[0].status, "not_stated");
	assert.equal(bars[1].direction, "up");
	assert.equal(bars[2].direction, "down");
	assert.equal(bars[3].direction, "zero");
	assert.ok(bars[3].heightPct > 0, "Zero change should keep a subtle visible bar height");
	assert.equal(bars[4].status, "new");
	assert.equal(bars[4].direction, "none");

	const timelineLong = Array.from({ length: 12 }, (_, i) => ({
		key: `e${i}`,
		date: `${1980 + i * 4}-09-22`,
		year: String(1980 + i * 4),
	}));
	const longLayout = computeTrendChangeLayout(
		[
			{
				id: "cdu",
				bars: timelineLong.map((slot, i) => ({
					key: slot.key,
					date: slot.date,
					value: i === 0 ? null : 2.0,
					status: i === 0 ? "not_stated" : "value",
					valueText: i === 0 ? "" : "+2,0",
				})),
			},
		],
		timelineLong,
	);
	assert.equal(longLayout.showDesktopBarLabels, false);
});

test("buildHistoryTrendModel orders panels by latest result, moves ended parties when > 10, gives neutral groups distinct shapes, and includes reference rows in table/CSV", async () => {
	const { catalogue, federalHistory, detailsBySlug } = await loadFixture();
	const synthetic = structuredClone(federalHistory);
	// Reverse API series order so it disagrees with the latest election ranking.
	synthetic.series.reverse();
	// Add 2 neutral voter groups and enough ended parties to exceed 10 unfolded panels.
	const basePts = synthetic.turnout.points.map((tp) => ({
		election: tp.election,
		date: tp.date,
		basis: tp.turnout.basis,
		votes: 300,
		share_percent: 6.5,
		change_pp: 0.5,
		joined: true,
		break_reason: null,
	}));
	const endedPts = synthetic.turnout.points.map((tp, idx) => ({
		election: tp.election,
		date: tp.date,
		basis: tp.turnout.basis,
		votes: idx < 2 ? 250 : null,
		share_percent: idx < 2 ? 6.0 : null,
		change_pp: null,
		joined: idx === 1,
		break_reason: null,
	}));
	const extraActive = ["wg-alpha", "wg-beta", "wg-gamma", "wg-delta", "wg-epsilon", "wg-zeta"];
	for (const key of extraActive) {
		catalogue.parties.push({
			key,
			name: `Wählergruppe ${key}`,
			short_name: key.toUpperCase(),
			party_type: "voter_group",
		});
		synthetic.series.push({
			contest: "second_vote",
			party: { key, name: `Wählergruppe ${key}`, short_name: key.toUpperCase() },
			folded: false,
			points: structuredClone(basePts),
		});
	}
	catalogue.parties.push({ key: "ended-list", name: "Ehemalige Liste", short_name: "EL", party_type: "voter_group" });
	synthetic.series.push({
		contest: "second_vote",
		party: { key: "ended-list", name: "Ehemalige Liste", short_name: "EL" },
		folded: false,
		points: endedPts,
	});
	// Add Germany reference series with CDU/CSU alias.
	synthetic.reference_series = [
		{
			area: { key: "germany", name: { de: "Deutschland", en: "Germany" } },
			series: [
				{
					contest: "second_vote",
					party: { key: "cdu", name: "CDU", short_name: "CDU" },
					points: synthetic.turnout.points.map((tp, idx) => ({
						election: tp.election,
						date: tp.date,
						basis: "all",
						printed_name: "CDU/CSU",
						votes: null,
						share_percent: [32.9, 24.1, 28.5][idx],
						change_pp: null,
						joined: idx > 0,
						break_reason: null,
					})),
				},
			],
		},
	];

	const model = buildHistoryTrendModel({
		history: synthetic,
		activeContest: "second_vote",
		catalogue,
		detailsBySlug,
		locale: "de",
	});

	// Panel 0 must be CDU (winner in latest bundestagswahl-2025 detail), despite reversed history.series.
	assert.equal(model.panels[0].partyKey, "cdu");
	// Because > 10 unfolded panels existed, ended-list must have moved out of panels into the table.
	assert.equal(
		model.panels.some((p) => p.partyKey === "ended-list"),
		false,
		"Ended party must move to table when > 10 unfolded panels would appear",
	);
	assert.ok(
		model.table.rows.some((r) => r.partyKey === "ended-list"),
		"Ended party remains in folded full table",
	);
	assert.ok(model.tableNote && /früher angetretene/.test(model.tableNote));

	// Two neutral grey voter groups must get distinct marker shapes in panels and allInOneChips.
	const alpha = model.panels.find((p) => p.partyKey === "wg-alpha");
	const beta = model.panels.find((p) => p.partyKey === "wg-beta");
	assert.ok(alpha && beta);
	assert.equal(alpha.colourClass, "party-neutral");
	assert.equal(beta.colourClass, "party-neutral");
	assert.notEqual(alpha.markerShape, beta.markerShape, "Two neutral voter groups must have distinct marker shapes");
	const chipAlpha = model.allInOneChips.find((c) => c.key === "wg-alpha");
	const chipBeta = model.allInOneChips.find((c) => c.key === "wg-beta");
	assert.notEqual(chipAlpha?.markerShape, chipBeta?.markerShape);

	// CDU caption for 2025 must include Germany reference value, and legend notes the CDU/CSU alias.
	const cduCap2025 = model.panels[0].captions.find((c) => c.key === "bundestagswahl-2025");
	assert.ok(cduCap2025);
	assert.ok(
		cduCap2025.refs.some((r) => r.text.includes("Deutschland") && r.text.includes("28,5")),
		`Expected Germany reference in caption, got: ${JSON.stringify(cduCap2025.refs)}`,
	);
	assert.ok(
		model.referenceLegendItems.some((l) => l.text.includes("Deutschland") && l.text.includes("CDU/CSU")),
		`Expected Germany legend item with CDU/CSU alias, got: ${JSON.stringify(model.referenceLegendItems)}`,
	);
	assert.equal(model.ownLegendText, "Erlenhagen", "M3: legend model must name the own area for the solid line");

	// Folded table & CSV must include reference_series row named as the answer names it (with alias) + counting basis.
	const refRow = model.table.rows.find((r) => r.partyKey === "cdu" && r.level === "reference");
	assert.ok(refRow, "Folded table must include reference_series row");
	assert.match(refRow.areaLabel, /Deutschland/);
	assert.match(refRow.areaLabel, /CDU\/CSU/);
	assert.equal(refRow.basisLabel, "Wahllokal und Brief");
	const csv = decodeURIComponent(model.table.csvHref.slice("data:text/csv;charset=utf-8,".length));
	assert.match(csv, /Deutschland \(CDU\/CSU\).*32\.9,,24\.1,,28\.5,,Wahllokal und Brief/);

	// Start mode suppresses controls and all-in-one; Change view requires >= 3 comparisons.
	const startModel = buildHistoryTrendModel({
		history: synthetic,
		activeContest: "second_vote",
		mode: "start",
		catalogue,
		detailsBySlug,
		locale: "de",
	});
	assert.equal(startModel.showControls, false);
	assert.equal(startModel.hasAllInOneView, false);
	// Fixture federal has 3 elections -> 2 comparisons -> Change view hidden (< 3).
	assert.equal(model.hasChangeView, false);
});

test("buildPlaceTrendModel caps lines per panel at 3 (place + municipality + at most 1 reference) and keeps <= 10 ended panels", async () => {
	const { catalogue, detailsBySlug, oberdorf } = await loadFixture();
	const synthetic = structuredClone(oberdorf);
	const fed = synthetic.kinds.find((k) => k.kind === "federal");
	fed.reference_series = [
		{
			area: { key: "germany", name: { de: "Deutschland", en: "Germany" } },
			series: [
				{
					contest: "second_vote",
					party: { key: "cdu", name: "CDU", short_name: "CDU" },
					points: fed.turnout.points.map((tp, idx) => ({
						election: tp.election,
						date: tp.date,
						basis: "all",
						printed_name: "CDU/CSU",
						votes: null,
						share_percent: [32.9, 24.1, 28.5][idx],
						change_pp: null,
						joined: idx > 0,
						break_reason: null,
					})),
				},
			],
		},
		{
			area: { key: "state", name: { de: "Schleswig-Holstein", en: "Schleswig-Holstein" } },
			series: [
				{
					contest: "second_vote",
					party: { key: "cdu", name: "CDU", short_name: "CDU" },
					area_party_short_name: null,
					points: fed.turnout.points.map((tp, idx) => ({
						election: tp.election,
						date: tp.date,
						basis: "all",
						votes: null,
						share_percent: [34.0, 22.0, 27.6][idx],
						change_pp: null,
						joined: idx > 0,
						break_reason: null,
					})),
				},
			],
		},
	];

	const model = buildPlaceTrendModel({
		placeDetail: synthetic,
		activeKind: "federal",
		activeContest: "second_vote",
		catalogue,
		detailsBySlug,
		locale: "de",
	});
	assert.ok(model);
	assert.equal(model.ownLegendText, "Oberdorf", "M3: place legend model must name the place for the solid line");
	assert.equal(model.hasAllInOneView, false, "Place page has no All-in-one view");
	assert.equal(model.hasMunicipalityLine, true);
	// Max 3 lines per panel: place + municipality + at most 1 reference area in the chart.
	assert.equal(model.referenceLegendItems.length, 1);
	const cdu = model.panels.find((p) => p.partyKey === "cdu");
	assert.ok(cdu);
	assert.equal(cdu.shareGeometry.referenceLines.length, 1);
	// Yet ALL reference areas remain in the folded full table!
	const cduRefsInTable = model.table.rows.filter((r) => r.partyKey === "cdu" && r.level === "reference");
	assert.equal(cduRefsInTable.length, 2, "Folded table keeps every reference area even when chart caps at 3 lines");
});

test("Review 1 L2: buildTrendTableNote uses grammatically singular wording when ended or folded count is 1 (DE & EN)", () => {
	assert.match(buildTrendTableNote(1, 3, "de") ?? "", /^1 früher angetretener Wahlvorschlag und 3 weitere/);
	assert.match(buildTrendTableNote(1, 1, "de") ?? "", /^1 früher angetretener Wahlvorschlag und 1 weiterer/);
	assert.match(buildTrendTableNote(2, 1, "de") ?? "", /^2 früher angetretene Wahlvorschläge und 1 weiterer/);
	assert.match(buildTrendTableNote(1, 3, "en") ?? "", /^1 earlier option that no longer stood and 3 further options/);
	assert.match(buildTrendTableNote(1, 1, "en") ?? "", /^1 earlier option that no longer stood and 1 further option/);
	assert.match(buildTrendTableNote(2, 1, "en") ?? "", /^2 earlier options that no longer stood and 1 further option/);
});

test("Review 1 L1: zero leftover dead chart selectors/props and zero unused copy keys in charts/findings", async () => {
	const srcRoot = path.join(pkgRoot, "src");
	const files = [];
	async function walk(dir) {
		for (const entry of await readdir(dir, { withFileTypes: true })) {
			const full = path.join(dir, entry.name);
			if (entry.isDirectory()) await walk(full);
			else if (/\.(ts|svelte|astro|css)$/.test(entry.name)) files.push(full);
		}
	}
	await walk(srcRoot);
	const forbidden = [
		"data-gl-party",
		"data-chart-unit-btn",
		"data-chart-unit-panel",
		"data-narrow-extra-series",
		"hasVotesSwitch",
		"narrowMoreToggleLabel",
		".folded-box",
		".chip-bar",
		"chart-svg-narrow-extra",
	];
	const hits = [];
	const nonCopyContents = [];
	for (const file of files) {
		const txt = await readFile(file, "utf8");
		const rel = path.relative(pkgRoot, file);
		if (!rel.startsWith(`src${path.sep}copy${path.sep}`)) nonCopyContents.push(txt);
		for (const token of forbidden) {
			if (txt.includes(token)) hits.push(`${rel}: ${token}`);
		}
	}
	assert.deepEqual(hits, [], `Dead chart code/selectors remain:\n${hits.join("\n")}`);

	const joinedSrc = nonCopyContents.join("\n");
	const unusedCopy = [];
	for (const copyRel of ["src/copy/charts-de.ts", "src/copy/findings-de.ts"]) {
		const txt = await readFile(path.join(pkgRoot, copyRel), "utf8");
		const keys = [...txt.matchAll(/^\t+([a-zA-Z0-9_]+):/gm)]
			.map((m) => m[1])
			.filter((k) => !["basis", "sentences", "trends", "rows"].includes(k));
		for (const key of keys) {
			if (!new RegExp(`\\b${key}\\b`).test(joinedSrc)) unusedCopy.push(`${copyRel}: ${key}`);
		}
	}
	assert.deepEqual(unusedCopy, [], `Unused copy keys:\n${unusedCopy.join("\n")}`);
});
