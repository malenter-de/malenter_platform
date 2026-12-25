import assert from "node:assert/strict";
import { test } from "node:test";
import * as labelRows from "../src/lib/label-rows.ts";

const { placeInRow } = labelRows;

test("labels share the first row with room and otherwise open or pick the row with least overlap", () => {
	const rows = [[], []];
	assert.equal(placeInRow(rows, { left: 50, right: 200 }), 0);
	assert.equal(placeInRow(rows, { left: 100, right: 250 }), 1, "no room beside the first label");
	// Three breaks of one series on a phone: the third overlaps row 0 by 8 units and row 1 by 58 -> row 0 when capped at 2 rows.
	assert.equal(placeInRow(rows, { left: 198, right: 348 }), 0);
	assert.equal(placeInRow(rows, { left: 400, right: 500 }), 0, "room in both rows: the first");
});

test("three mutually overlapping break labels take three distinct rows without collision when three rows exist", () => {
	const rows = [[], [], []];
	const r0 = placeInRow(rows, { left: 40, right: 160 });
	const r1 = placeInRow(rows, { left: 95, right: 215 });
	const r2 = placeInRow(rows, { left: 130, right: 250 });
	assert.deepEqual([r0, r1, r2], [0, 1, 2], "three overlapping breaks must sit on three distinct rows");
	assert.equal(rows[0].length, 1);
	assert.equal(rows[1].length, 1);
	assert.equal(rows[2].length, 1);
	// A fourth label far to the right reuses row 0.
	assert.equal(placeInRow(rows, { left: 260, right: 360 }), 0);
});

test("Review 2 L3: two one-year gaps two years apart are never silently dropped at narrow width", () => {
	assert.equal(
		typeof labelRows.buildGapLabelGroups,
		"function",
		"L3: buildGapLabelGroups must be exported from label-rows.ts",
	);
	// 2004..2024 on a 390-unit narrow SVG (padLeft 84, padRight 24 -> 282 units over 20 years = 14.1 u/yr)
	const narrowX = (yr) => 84 + ((yr - 2004) / 20) * 282;
	const narrowGroups = labelRows.buildGapLabelGroups([2010, 2012], narrowX, 42, 84 + 42, 390 - 24 - 42);
	const coveredNarrow = narrowGroups.flatMap((g) => g.years).sort((a, b) => a - b);
	assert.deepEqual(
		coveredNarrow,
		[2010, 2012],
		"L3 narrow: every missing year must belong to a rendered gap label group (never silently skipped)",
	);
	assert.equal(narrowGroups.length, 1, "L3 narrow: adjacent colliding gaps merge into one shared 'fehlt' label");
	assert.equal(narrowGroups[0].isMultiTick, true, "L3 narrow: merged group marks multi-tick connector");
	assert.ok(narrowGroups[0].spanLeft < narrowGroups[0].spanRight, "L3 narrow: shared label spans both ticks");

	// On desktop width (760 units, padLeft 66, padRight 22 -> 672 units over 20 years = 33.6 u/yr), they fit separately
	const deskX = (yr) => 66 + ((yr - 2004) / 20) * 672;
	const deskGroups = labelRows.buildGapLabelGroups([2010, 2012], deskX, 24, 66 + 24, 760 - 22 - 24);
	assert.equal(deskGroups.length, 2, "L3 desktop: two separated gaps keep separate labels when there is room");
	assert.deepEqual(
		deskGroups.flatMap((g) => g.years),
		[2010, 2012],
	);
});
