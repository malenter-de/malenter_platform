import assert from "node:assert/strict";
import { test } from "node:test";
import { pointsWithContest } from "../src/lib/routes.ts";

const point = (election, votes) => ({ election, votes, share_percent: null });

test("an election of one vote has no place on the pages of the first votes", () => {
	const timeline = [{ election: "a-1996" }, { election: "b-2000" }, { election: "c-2005" }];
	const series = [
		{ contest: "second_vote", points: [point("a-1996", 10), point("b-2000", 11), point("c-2005", null)] },
		{ contest: "first_vote", points: [point("b-2000", 12)] },
	];
	const elections = (contest) => pointsWithContest(timeline, series, contest).map((p) => p.election);

	assert.deepEqual(elections("first_vote"), ["b-2000", "c-2005"], "without any figure an election stays as a gap");
	assert.deepEqual(elections("second_vote"), ["a-1996", "b-2000", "c-2005"]);
});
