import assert from "node:assert/strict";
import { test } from "node:test";
import { placeInRow } from "../src/lib/label-rows.ts";

test("labels share the first row with room and otherwise take the row they cover least", () => {
	const rows = [[], []];
	assert.equal(placeInRow(rows, { left: 50, right: 200 }), 0);
	assert.equal(placeInRow(rows, { left: 100, right: 250 }), 1, "no room beside the first label");
	// Three breaks of one series on a phone: the last one barely touches the first row, but covers the second.
	assert.equal(placeInRow(rows, { left: 198, right: 348 }), 0);
	assert.equal(placeInRow(rows, { left: 400, right: 500 }), 0, "room in both rows: the first");
});
