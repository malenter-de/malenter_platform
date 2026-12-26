// Unit tests for src/lib/chart-layout.ts (Requirement 5 & 7):
// - Straight segments only (M/L), never smoothed curves
// - Proportional date spacing on X (not equal steps)
// - Non-overlapping end labels even when series finish at identical values
// - Breaks split segments and deduplicate shared break reasons
// - Distinct stroke dash patterns and marker shapes across series.

import assert from "node:assert/strict";
import { test } from "node:test";
import { computeLineChartLayout } from "../src/lib/chart-layout.ts";

const BASE_OPTS = {
	width: 680,
	height: 280,
	padLeft: 34,
	padRight: 180,
	padTop: 24,
	padBottom: 28,
	minLabelGap: 18,
	minTickGap: 36,
};

test("points are placed proportionally by date, not at equal steps, with straight M/L segments only", () => {
	const layout = computeLineChartLayout(
		[
			{
				id: "cdu",
				label: "CDU",
				colourClass: "party-cdu",
				points: [
					{
						election: "btw-2017",
						date: "2017-09-24",
						value: 35.4,
						valueText: "35,4 %",
						joined: false,
						breakReason: null,
					},
					{
						election: "btw-2021",
						date: "2021-09-26",
						value: 28.0,
						valueText: "28,0 %",
						joined: true,
						breakReason: null,
					},
					{
						election: "btw-2025",
						date: "2025-02-23",
						value: 31.0,
						valueText: "31,0 %",
						joined: true,
						breakReason: null,
					},
				],
			},
		],
		BASE_OPTS,
	);

	const s = layout.series[0];
	assert.equal(s.points.length, 3);
	const dx1 = s.points[1].x - s.points[0].x; // 4.01 years (2017-09-24 -> 2021-09-26)
	const dx2 = s.points[2].x - s.points[1].x; // 3.41 years (2021-09-26 -> 2025-02-23)
	assert.ok(dx1 > dx2 * 1.1, `Expected 4.01-year span (${dx1}) > 3.41-year span (${dx2}) proportionally`);

	assert.equal(s.segments.length, 1);
	assert.match(s.segments[0], /^M [\d.]+ [\d.]+ L [\d.]+ [\d.]+ L [\d.]+ [\d.]+$/);
	assert.doesNotMatch(s.segments[0], /[CQST]/i, "Line segments must never be smoothed curves");
});

test("breaks stop the line, split segments, and deduplicate shared break reasons", () => {
	const reason = "Polling district boundaries redrawn.";
	const layout = computeLineChartLayout(
		[
			{
				id: "cdu",
				label: "CDU",
				colourClass: "party-cdu",
				points: [
					{
						election: "btw-2017",
						date: "2017-09-24",
						value: 36.1,
						valueText: "36,1 %",
						joined: false,
						breakReason: null,
					},
					{
						election: "btw-2021",
						date: "2021-09-26",
						value: 28.7,
						valueText: "28,7 %",
						joined: false,
						breakReason: reason,
					},
					{
						election: "btw-2025",
						date: "2025-02-23",
						value: 32.0,
						valueText: "32,0 %",
						joined: true,
						breakReason: null,
					},
				],
			},
			{
				id: "spd",
				label: "SPD",
				colourClass: "party-spd",
				points: [
					{
						election: "btw-2017",
						date: "2017-09-24",
						value: 25.1,
						valueText: "25,1 %",
						joined: false,
						breakReason: null,
					},
					{
						election: "btw-2021",
						date: "2021-09-26",
						value: 29.7,
						valueText: "29,7 %",
						joined: false,
						breakReason: reason,
					},
					{
						election: "btw-2025",
						date: "2025-02-23",
						value: 21.0,
						valueText: "21,0 %",
						joined: true,
						breakReason: null,
					},
				],
			},
		],
		BASE_OPTS,
	);

	// 2017 is isolated (not joined to 2021); 2021->2025 is 1 joined segment of 2 points.
	assert.equal(layout.series[0].segments.length, 1);
	assert.equal(layout.series[0].points.length, 3);
	// Shared break is deduplicated into a single numbered break entry.
	assert.equal(layout.breaks.length, 1);
	assert.equal(layout.breaks[0].number, 1);
	assert.equal(layout.breaks[0].isShared, true);
	assert.equal(layout.breaks[0].reason, reason);
	assert.deepEqual(layout.breaks[0].seriesLabels, ["CDU", "SPD"]);
});

test("end labels never overlap even when multiple series finish at identical percentages", () => {
	const series = ["CDU", "SPD", "AfD", "GRÜNE", "FDP", "Die Linke"].map((name, idx) => ({
		id: `p-${idx}`,
		label: name,
		colourClass: "party-neutral",
		points: [
			{ election: "btw-2021", date: "2021-09-26", value: 15.0, valueText: "15,0 %", joined: false, breakReason: null },
			{ election: "btw-2025", date: "2025-02-23", value: 15.0, valueText: "15,0 %", joined: true, breakReason: null },
		],
	}));

	const layout = computeLineChartLayout(series, BASE_OPTS);
	const ys = layout.series
		.map((s) => s.endLabel?.labelY)
		.filter((y) => y !== undefined)
		.sort((a, b) => a - b);

	assert.equal(ys.length, 6);
	for (let i = 1; i < ys.length; i++) {
		assert.ok(
			ys[i] - ys[i - 1] >= BASE_OPTS.minLabelGap - 0.1,
			`Expected label gap >= ${BASE_OPTS.minLabelGap}, got ${ys[i] - ys[i - 1]}`,
		);
	}

	// Distinct dash patterns and marker shapes differentiate series beyond colour.
	const styles = new Set(layout.series.map((s) => `${s.dashArray ?? "solid"}|${s.markerShape}`));
	assert.equal(styles.size, 6, "Each series must receive a distinct dash + marker combination");
});

test("a series ending before the latest date keeps its year suffix and a leader line to the right column", () => {
	const layout = computeLineChartLayout(
		[
			{
				id: "cdu",
				label: "CDU",
				colourClass: "party-cdu",
				points: [
					{
						election: "btw-2017",
						date: "2017-09-24",
						value: 35.0,
						valueText: "35,0 %",
						joined: false,
						breakReason: null,
					},
					{
						election: "btw-2025",
						date: "2025-02-23",
						value: 31.0,
						valueText: "31,0 %",
						joined: true,
						breakReason: null,
					},
				],
			},
			{
				id: "piraten",
				label: "PIRATEN",
				colourClass: "party-piraten",
				points: [
					{
						election: "btw-2017",
						date: "2017-09-24",
						value: 2.0,
						valueText: "2,0 %",
						joined: false,
						breakReason: null,
					},
					{ election: "btw-2021", date: "2021-09-26", value: 0.5, valueText: "0,5 %", joined: true, breakReason: null },
				],
			},
		],
		BASE_OPTS,
	);

	const piraten = layout.series[1];
	assert.equal(piraten.endLabel?.yearSuffix, "(2021)");
	assert.equal(piraten.endLabel?.needsLeader, true);
	assert.ok(piraten.endLabel?.leaderPath.startsWith("M "));
});

test("F6: narrow split charts preserve canonical break numbers and dash/marker styles from the full layout", () => {
	const mkSeries = (idx, breakAt) => ({
		id: `p-${idx}`,
		label: `P${idx}`,
		colourClass: "party-neutral",
		points: [
			{
				election: "btw-2017",
				date: "2017-09-24",
				value: 10 + idx,
				valueText: `${10 + idx}%`,
				joined: false,
				breakReason: null,
			},
			{
				election: "btw-2021",
				date: "2021-09-26",
				value: 11 + idx,
				valueText: `${11 + idx}%`,
				joined: breakAt !== 2021,
				breakReason: breakAt === 2021 ? "Early break on P7" : null,
			},
			{
				election: "btw-2025",
				date: "2025-02-23",
				value: 12 + idx,
				valueText: `${12 + idx}%`,
				joined: breakAt !== 2025,
				breakReason: breakAt === 2025 ? "Later break on P1" : null,
			},
		],
	});

	const allSeven = [
		mkSeries(1, 2025),
		mkSeries(2, null),
		mkSeries(3, null),
		mkSeries(4, null),
		mkSeries(5, null),
		mkSeries(6, null),
		mkSeries(7, 2021),
	];

	const wide = computeLineChartLayout(allSeven, BASE_OPTS);
	assert.equal(wide.breaks.length, 2);
	assert.equal(wide.breaks[0].number, 1);
	assert.equal(wide.breaks[0].reason, "Early break on P7");
	assert.equal(wide.breaks[1].number, 2);
	assert.equal(wide.breaks[1].reason, "Later break on P1");

	const narrowPrimary = computeLineChartLayout(allSeven.slice(0, 6), {
		...BASE_OPTS,
		width: 320,
		padRight: 142,
		canonicalBreaks: wide.breaks,
	});
	assert.equal(narrowPrimary.breaks.length, 1);
	assert.equal(narrowPrimary.breaks[0].number, 2, "P1's break badge on phone must stay #2 to match the reason list");

	const narrowExtra = computeLineChartLayout(allSeven.slice(6), {
		...BASE_OPTS,
		width: 320,
		padRight: 142,
		canonicalBreaks: wide.breaks,
		styleOffset: 6,
	});
	assert.equal(narrowExtra.breaks.length, 1);
	assert.equal(narrowExtra.breaks[0].number, 1, "P7's break badge in extra chart must stay #1");
	assert.equal(narrowExtra.series[0].styleIndex, wide.series[6].styleIndex, "Extra chart must not restart styles at 0");
	assert.equal(narrowExtra.series[0].dashArray, wide.series[6].dashArray);
	assert.equal(narrowExtra.series[0].markerShape, wide.series[6].markerShape);
});

test("R2-F3: a break on a point without a figure keeps its mark and reason at the next drawn point", () => {
	const pt = (year, value, joined, breakReason) => ({
		election: `e-${year}`,
		date: `${year}-09-01`,
		value,
		valueText: value === null ? "–" : `${value}`,
		joined,
		breakReason,
	});
	const layout = computeLineChartLayout(
		[
			{
				id: "turnout",
				label: "T",
				colourClass: "x",
				points: [pt(2017, 60, false, null), pt(2021, null, false, "counted another way"), pt(2025, 62, true, null)],
			},
		],
		BASE_OPTS,
	);
	assert.equal(layout.series[0].segments.length, 0, "line stops across the null point");
	assert.equal(layout.breaks.length, 1, "the break reason on the null point must be listed at the next drawn point");
	assert.equal(layout.breaks[0].reason, "counted another way");
	assert.equal(layout.breaks[0].fromYear, "2017");
	assert.equal(layout.breaks[0].toYear, "2025");
});

test("R2-F7: wrapped end labels break at hyphen or space instead of cutting and separate stacked labels", () => {
	const pts = [
		{ election: "e-2021", date: "2021-09-26", value: 30, valueText: "30,0 %", joined: false, breakReason: null },
		{ election: "e-2025", date: "2025-02-23", value: 30, valueText: "30,0 %", joined: true, breakReason: null },
	];
	const hyphenLayout = computeLineChartLayout(
		[
			{ id: "place", label: "Erlenhagen-Mitte", colourClass: "x", points: pts },
			{ id: "muni", label: "Erlenhagen", colourClass: "y", points: pts },
		],
		{ ...BASE_OPTS, width: 266, padRight: 144, maxLabelChars: 13, wrapLabels: true },
	);
	assert.deepEqual(hyphenLayout.series[0].endLabel?.nameLines, ["Erlenhagen-", "Mitte"]);
	const yGap = (hyphenLayout.series[1].endLabel?.labelY ?? 0) - (hyphenLayout.series[0].endLabel?.labelY ?? 0);
	assert.ok(yGap >= BASE_OPTS.minLabelGap + 10, `Expected extra vertical gap after 2-line label, got ${yGap}`);

	const spaceLayout = computeLineChartLayout(
		[{ id: "centre", label: "Bad Malente-Gremsmühlen und Neversfelde", colourClass: "x", points: pts }],
		{ ...BASE_OPTS, width: 480, padRight: 198, maxLabelChars: 24, wrapLabels: true },
	);
	assert.deepEqual(spaceLayout.series[0].endLabel?.nameLines, ["Bad Malente-Gremsmühlen", "und Neversfelde"]);

	const unbreakableLayout = computeLineChartLayout(
		[{ id: "long", label: "Donaudampfschifffahrtsgesellschaft", colourClass: "x", points: pts }],
		{ ...BASE_OPTS, width: 266, padRight: 144, maxLabelChars: 13, wrapLabels: true },
	);
	assert.equal(unbreakableLayout.series[0].endLabel?.nameLines.length, 1);
	assert.ok(unbreakableLayout.series[0].endLabel?.nameLines[0].endsWith("…"));

	const narrowPairedLayout = computeLineChartLayout(
		[
			{ id: "place", label: "Bad Malente-Gremsmühlen und Neversfelde", colourClass: "x", points: pts },
			{ id: "muni", label: "Malente", colourClass: "y", points: pts },
		],
		{
			...BASE_OPTS,
			width: 266,
			padRight: 152,
			minLabelGap: 20,
			maxLabelChars: 17,
			maxLabelSecondLineChars: 12,
			wrapLabels: true,
		},
	);
	assert.deepEqual(narrowPairedLayout.series[0].endLabel?.nameLines, [
		"Bad Malente-",
		"Gremsmühlen und",
		"Neversfelde",
	]);
	assert.equal(narrowPairedLayout.series[0].endLabel?.name.includes("…"), false);
	assert.deepEqual(narrowPairedLayout.series[1].endLabel?.nameLines, ["Malente"]);
});

test("L1: kind and party end labels with year suffixes do not truncate when they fit or wrap", () => {
	const oldPts = [
		{ election: "e-2020", date: "2020-05-10", value: 60, valueText: "60.0%", joined: false, breakReason: null },
		{ election: "e-2023", date: "2023-05-14", value: 61, valueText: "61.0%", joined: true, breakReason: null },
	];
	const newPts = [
		{ election: "e-2021", date: "2021-09-26", value: 75, valueText: "75.0%", joined: false, breakReason: null },
		{ election: "e-2025", date: "2025-02-23", value: 80, valueText: "80.0%", joined: true, breakReason: null },
	];
	const narrowTurnout = computeLineChartLayout(
		[
			{ id: "federal", label: "Federal", colourClass: "a", points: newPts },
			{ id: "european", label: "European", colourClass: "b", points: oldPts },
			{ id: "municipal", label: "Municipal council", colourClass: "c", points: oldPts },
		],
		{
			...BASE_OPTS,
			width: 266,
			padRight: 152,
			minLabelGap: 18,
			maxLabelChars: 16,
			maxLabelSecondLineChars: 12,
			wrapLabels: true,
		},
	);
	for (const s of narrowTurnout.series) {
		assert.equal(
			s.endLabel?.name.includes("…"),
			false,
			`Kind label "${s.label}" must not truncate: got "${s.endLabel?.name}"`,
		);
	}
});

test("L3: a break on the last null point is kept with its mark and reason", () => {
	const pt = (year, value, joined, breakReason) => ({
		election: `e-${year}`,
		date: `${year}-09-01`,
		value,
		valueText: value === null ? "–" : `${value}`,
		joined,
		breakReason,
	});
	const layout = computeLineChartLayout(
		[
			{
				id: "turnout",
				label: "T",
				colourClass: "x",
				points: [pt(2017, 60, false, null), pt(2021, 62, true, null), pt(2025, null, false, "counted another way")],
			},
		],
		BASE_OPTS,
	);
	assert.equal(layout.breaks.length, 1, "trailing null point with breakReason must still emit a break");
	assert.equal(layout.breaks[0].reason, "counted another way");
	assert.equal(layout.breaks[0].fromYear, "2021");
	assert.equal(layout.breaks[0].toYear, "2025");
});

test("L5: multiple break badges near the right edge stay separated instead of stacking", () => {
	const pt = (date, value, joined, breakReason) => ({
		election: `e-${date}`,
		date,
		value,
		valueText: `${value}`,
		joined,
		breakReason,
	});
	const layout = computeLineChartLayout(
		[
			{
				id: "s1",
				label: "A",
				colourClass: "x",
				points: [
					pt("2002-09-22", 20, false, null),
					pt("2021-09-26", 22, true, null),
					pt("2022-05-08", 24, false, "Break 1"),
					pt("2023-05-14", 25, false, "Break 2"),
					pt("2025-02-23", 26, false, "Break 3"),
				],
			},
		],
		{ ...BASE_OPTS, width: 266, padLeft: 28, padRight: 144 },
	);
	assert.equal(layout.breaks.length, 3);
	for (let i = 1; i < layout.breaks.length; i++) {
		const gap = layout.breaks[i].badgeX - layout.breaks[i - 1].badgeX;
		assert.ok(
			gap >= 16,
			`Break badges #${i} and #${i + 1} must not stack (got ${layout.breaks.map((b) => b.badgeX).join(", ")})`,
		);
	}
	assert.ok(layout.breaks[0].badgeX >= layout.plotLeft + 8);
	assert.ok(layout.breaks[2].badgeX <= layout.plotRight - 8);
});
