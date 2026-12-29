// Unit tests for Decisions 1–9 (2026-12-29):
// - Decision 7: next full ten >= 20 scale, <= 3 round grid lines, tall panel aspect ratio
// - Decision 8: first-value label avoids every point, own line, municipality line, and ref line, else omitted
// - Decision 9: break note omits party list when break holds for all spanning lines, never prints area names

import assert from "node:assert/strict";
import { test } from "node:test";
import { computeTrendShareLayout } from "../src/lib/trend-panels-layout.ts";
import { collectSeriesBreaks } from "../src/lib/trend-table-models.ts";

const TIMELINE_1983 = [
	{ key: "bw-1983", date: "1983-03-06", year: "1983" },
	{ key: "bw-1987", date: "1987-01-25", year: "1987" },
	{ key: "bw-1994", date: "1994-10-16", year: "1994" },
	{ key: "bw-2025", date: "2025-02-23", year: "2025" },
];

function mkPts(vals, joinedFrom = [false, true, true, true]) {
	return TIMELINE_1983.map((slot, i) => ({
		key: slot.key,
		date: slot.date,
		value: vals[i],
		valueText: vals[i] !== null ? vals[i].toFixed(1).replace(".", ",") : "",
		joined: joinedFrom[i],
	}));
}

test("Decision 7: share scale ends at next full ten >= 20 with <= 3 round grid lines and tall plot aspect", () => {
	const cases = [
		{ max: 12.4, expected: 20 },
		{ max: 20.0, expected: 20 },
		{ max: 20.1, expected: 30 },
		{ max: 42.0, expected: 50 },
		{ max: 52.7, expected: 60 },
		{ max: 58.7, expected: 60 },
		{ max: 71.2, expected: 80 },
	];
	for (const c of cases) {
		const layout = computeTrendShareLayout(
			[
				{
					id: "p1",
					markerShape: "circle",
					ownPoints: mkPts([c.max, 10, 10, 10]),
					referenceLines: [],
				},
			],
			TIMELINE_1983,
		);
		assert.equal(layout.scaleMax, c.expected, `max=${c.max} must map to scale ${c.expected} (got ${layout.scaleMax})`);
		assert.ok(
			layout.gridYs.length <= 3 && layout.gridYs.length >= 2,
			`Expected 2..3 grid lines, got ${layout.gridYs.length}`,
		);
		for (const g of layout.gridYs) {
			assert.equal(typeof g.value, "number", "Grid line must carry its round numeric value");
			assert.equal(g.value % 5, 0, `Grid line value ${g.value} must be a round value`);
		}
		assert.ok(
			layout.viewBoxHeight / layout.viewBoxWidth >= 0.72,
			`Expected tall plot aspect >= 0.72, got ${(layout.viewBoxHeight / layout.viewBoxWidth).toFixed(2)}`,
		);
	}
});

test("Decision 8: first-value label avoids all points and lines or is omitted when boxed in", () => {
	// Case A (like Timmdorf CDU): 58.7 on 0-60 scale with municipality 52.7->46 and Germany 48.8->44.3 right underneath.
	// Neither above (outside top) nor below (collides with ref/muni lines) is free -> must omit firstLabel.
	const timmdorfCdu = computeTrendShareLayout(
		[
			{
				id: "cdu",
				markerShape: "circle",
				ownPoints: mkPts([58.7, 51.0, 47.0, 30.5]),
				municipalityPoints: mkPts([52.7, 46.2, 45.9, 28.8]),
				referenceLines: [
					{
						areaKey: "germany",
						style: "dotted",
						points: mkPts([48.8, 44.3, 41.4, 25.7]),
					},
				],
			},
		],
		TIMELINE_1983,
	);
	assert.equal(timmdorfCdu.scaleMax, 60);
	assert.equal(
		timmdorfCdu.panels[0].firstLabel,
		null,
		`Expected crowded Timmdorf CDU firstLabel to be omitted, got ${JSON.stringify(timmdorfCdu.panels[0].firstLabel)}`,
	);

	// Case B (like Timmdorf SPD): 26.9 on 0-60 scale, with Malente 35.5 and Germany 38.2 above it -> placed BELOW dot.
	const timmdorfSpd = computeTrendShareLayout(
		[
			{
				id: "cdu-scale",
				markerShape: "circle",
				ownPoints: mkPts([58.7, 51.0, 47.0, 30.5]),
				referenceLines: [],
			},
			{
				id: "spd",
				markerShape: "diamond",
				ownPoints: mkPts([26.9, 27.5, 29.0, 10.6]),
				municipalityPoints: mkPts([35.5, 34.0, 35.1, 17.5]),
				referenceLines: [
					{
						areaKey: "germany",
						style: "dotted",
						points: mkPts([38.2, 37.0, 36.4, 15.8]),
					},
				],
			},
		],
		TIMELINE_1983,
	);
	const spdLabel = timmdorfSpd.panels[1].firstLabel;
	assert.ok(spdLabel, "Timmdorf SPD has free space below the line -> firstLabel should be placed");
	assert.ok(spdLabel.topPct !== null && spdLabel.bottomPct === null, "Timmdorf SPD label must sit below the dot");
});

test("Decision 9: break note omits party list when break spans all lines and never names areas", () => {
	const breakReason = { de: "Wahlbezirke 1990 nicht zuzuordnen.", en: "1990 districts not assignable." };
	const mkSeriesPts = (vals, breakAt2) =>
		TIMELINE_1983.map((slot, i) => ({
			election: slot.key,
			date: slot.date,
			basis: "ballot_box",
			votes: vals[i] !== null ? 100 : null,
			share_percent: vals[i],
			joined: i > 0 && !(breakAt2 && i === 2),
			break_reason: breakAt2 && i === 2 ? breakReason : null,
		}));

	// All lines spanning 1987->1994 break (CDU, SPD own + muni + ref), while AfD starts only in 2025.
	const allSpanning = collectSeriesBreaks(
		[
			{ label: "CDU", points: mkSeriesPts([58.7, 51, 47, 30.5], true) },
			{ label: "CDU", points: mkSeriesPts([52.7, 46, 45, 28.8], true) },
			{ label: "CDU", points: mkSeriesPts([48.8, 44, 41, 25.7], true) },
			{ label: "SPD", points: mkSeriesPts([26.9, 27, 29, 10.6], true) },
			{ label: "SPD", points: mkSeriesPts([35.5, 34, 35, 17.5], true) },
			{ label: "AfD", points: mkSeriesPts([null, null, null, 19.9], false) },
		],
		"de",
	);
	assert.equal(allSpanning.length, 1);
	assert.equal(allSpanning[0].isShared, true, "Break spanning all lines active across 1987–1994 must be marked shared");

	// Only CDU broke (across own + muni + ref), while SPD stayed continuous across 1987->1994.
	const partial = collectSeriesBreaks(
		[
			{ label: "CDU", points: mkSeriesPts([58.7, 51, 47, 30.5], true) },
			{ label: "CDU", points: mkSeriesPts([52.7, 46, 45, 28.8], true) },
			{ label: "SPD", points: mkSeriesPts([26.9, 27, 29, 10.6], false) },
		],
		"de",
	);
	assert.equal(partial.length, 1);
	assert.equal(partial[0].isShared, false);
	assert.deepEqual(partial[0].labels, ["CDU"], "Affected parties must be listed once each without area names");
});
