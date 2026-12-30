import assert from "node:assert/strict";
import { test } from "node:test";
import { summarizeSeriesBases } from "../src/lib/trend-table-models.ts";

const series = (...bases) => [{ points: bases.map((basis) => ({ basis })) }];

test("a mixed series is not summed up as counted at the ballot box", () => {
	assert.deepEqual(summarizeSeriesBases(series("without_postal", "without_postal", "all"), []), {
		basis: "all",
		hasMixed: true,
	});
	assert.deepEqual(summarizeSeriesBases(series("ballot_box", "unknown"), []), { basis: "unknown", hasMixed: true });
	assert.deepEqual(summarizeSeriesBases(series("ballot_box", "ballot_box"), []), {
		basis: "ballot_box",
		hasMixed: false,
	});
	assert.equal(summarizeSeriesBases(series("ballot_box", "without_postal"), []).basis, "ballot_box");
});
