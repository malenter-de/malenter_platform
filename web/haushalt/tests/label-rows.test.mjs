import assert from "node:assert/strict";
import { test } from "node:test";
import { placeInRow } from "../src/lib/label-rows.ts";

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
